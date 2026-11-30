"""Yarn Spinner の最小サブセットを実行する小さなインタプリタ（外部ライブラリ不要）。

対応している書き方:
  title: / --- / ===          ノード
  名前: 本文                   台詞（名前なしの行は地の文）
  -> 選択肢 [<<if 条件>>]      選択肢。本文は 1 段深いインデントで書く
  <<declare $x = 1>> <<set $x to $x - 1>> <<jump ノード>> <<stop>>
  <<if>> / <<elseif>> / <<else>> / <<endif>>
  // コメント（行頭、または空白のあと。「...//」のように空白なしで続く // は本文として残す）
  {$x} の埋め込み
それ以外のコマンドは Command としてゲーム側へ渡す。

書き間違い（=== の閉じ忘れ、存在しないノードへの <<jump>> など）は読み込み時に SyntaxError にする。
"""
from __future__ import annotations  # Python 3.9 でも `str | None` と書けるように

import re
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple


# ---------------------------------------------------------------- ゲーム側へ渡すイベント
@dataclass
class Line:
    speaker: str | None
    text: str


@dataclass
class Options:
    texts: list[str]


@dataclass
class Command:
    name: str
    args: str


# ---------------------------------------------------------------- 読み込み結果
# 1 つの文は先頭が種類のタプル:
#   ("line", 話者 or None, 本文)  ("options", [Choice, ...])  ("if", [(条件 or None, 文のリスト), ...])
#   ("set", 変数名, 式)           ("cmd", コマンド名, 引数)   ※ jump / stop も cmd
class Choice(NamedTuple):
    label: str
    cond: str | None  # <<if>> 付きの選択肢の条件
    body: list


COMMENT = re.compile(r"(^|\s)//.*$")
COMMAND = re.compile(r"^<<\s*(\w+)\s*(.*?)\s*>>$")
BRANCH = re.compile(r"^<<\s*(elseif|else|endif)\b\s*(.*?)\s*>>$")
OPTION_IF = re.compile(r"<<\s*if\s+(.*?)\s*>>\s*$")
SPEAKER = re.compile(r"^([^\s:{}\[\]<>]{1,16})\s*:\s?(.*)$")
ASSIGN = re.compile(r"^\$(\w+)\s*(?:=|to)\s*(.+)$")
TOKEN = re.compile(r'\s*(?:(\$\w+)|(\d+(?:\.\d+)?)|("[^"]*")|(<=|>=|==|!=|&&|\|\||[-+*/%()<>!])|([A-Za-z_]\w*))')
WORDS = {"true": "True", "false": "False", "and": "and", "or": "or", "not": "not",
         "is": "==", "eq": "==", "neq": "!=", "gt": ">", "lt": "<", "gte": ">=", "lte": "<=", "xor": "!="}
SYMBOLS = {"&&": "and", "||": "or", "!": "not"}


def evaluate(expr, variables):
    """Yarn の式を Python の式に置き換えて評価する。"""
    expr, pos, out = expr.strip(), 0, []
    while pos < len(expr):
        m = TOKEN.match(expr, pos)
        if not m or m.end() == pos:
            raise SyntaxError(f"式を解釈できません: {expr}")
        var, num, string, sym, word = m.groups()
        pos = m.end()
        if var:
            if var[1:] not in variables:
                raise NameError(f"変数 {var} が <<declare>> されていません（{expr}）")
            out.append(f"v[{var[1:]!r}]")
        elif num or string:
            out.append(num or string)
        elif sym:
            out.append(SYMBOLS.get(sym, sym))
        elif word in WORDS:
            out.append(WORDS[word])
        else:
            raise SyntaxError(f"未対応の語です: {word}（{expr}）")
    return eval(" ".join(out), {"__builtins__": {}}, {"v": variables})


def parse_assign(arg):
    """「$x to 式」「$x = 式」を (変数名, 式) にする。"""
    m = ASSIGN.match(arg)
    if not m:
        raise SyntaxError(f"代入を解釈できません: {arg}")
    return m.groups()


def jump_targets(stmts):
    """文のリスト（入れ子を含む）に出てくる <<jump>> の飛び先をすべて返す。"""
    for kind, *args in stmts:
        if kind == "cmd" and args[0] == "jump":
            yield args[1]
        elif kind == "options":
            for choice in args[0]:
                yield from jump_targets(choice.body)
        elif kind == "if":
            for _, body in args[0]:
                yield from jump_targets(body)


class Story:
    """.yarn ファイル群を読み込み、ノード名 → 文のリスト に変換したもの。"""

    def __init__(self, paths):
        self.nodes, self.defaults = {}, {}
        for path in paths:
            self._load(Path(path).read_text(encoding="utf-8-sig"), Path(path).name)
        missing = {t for stmts in self.nodes.values() for t in jump_targets(stmts)} - self.nodes.keys()
        if missing:
            raise SyntaxError(f"存在しないノードへの <<jump>> があります: {', '.join(sorted(missing))}")

    def _load(self, source, filename):
        title, body = None, None  # body が None の間はノードのヘッダー部分
        for raw in source.splitlines():
            raw = COMMENT.sub("", raw.expandtabs(4)).rstrip()
            text = raw.strip()
            if body is None:
                if text.startswith("title:"):
                    title = text[6:].strip()
                elif text == "---":
                    body = []
            elif text == "===":
                self._add_node(title, body, filename)
                title, body = None, None
            elif text:
                body.append((len(raw) - len(raw.lstrip()), text))
        if body is not None:
            raise SyntaxError(f"{filename}: ノード「{title}」の最後に === がありません")

    def _add_node(self, title, body, filename):
        if not title:
            raise SyntaxError(f"{filename}: title: のないノードがあります")
        if title in self.nodes:
            raise SyntaxError(f"{filename}: ノード「{title}」が重複しています")
        stmts, i = self._parse(body, 0, -1)
        if i < len(body):
            raise SyntaxError(f"{filename}: ノード「{title}」に対応する <<if>> のない {body[i][1]} があります")
        self.nodes[title] = stmts

    def _parse(self, lines, i, parent_indent):
        """lines[i:] のうちインデントが parent_indent より深い行を文にする。(文のリスト, 次の行番号) を返す。"""
        stmts = []
        while i < len(lines):
            indent, text = lines[i]
            if indent <= parent_indent or BRANCH.match(text):  # <<elseif>> などは呼び出し元の <<if>> が扱う
                break
            if text.startswith("->"):
                stmt, i = self._parse_options(lines, i)
            elif m := COMMAND.match(text):
                stmt, i = self._parse_command(m.group(1), m.group(2), lines, i + 1, parent_indent)
            else:
                speaker = SPEAKER.match(text)
                stmt = ("line", *speaker.groups()) if speaker else ("line", None, text)
                i += 1
            if stmt:
                stmts.append(stmt)
        return stmts, i

    def _parse_options(self, lines, i):
        indent, choices = lines[i][0], []
        while i < len(lines) and lines[i][0] == indent and lines[i][1].startswith("->"):
            label, cond = lines[i][1][2:].strip(), None
            if m := OPTION_IF.search(label):
                label, cond = label[:m.start()].strip(), m.group(1)
            body, i = self._parse(lines, i + 1, indent)
            choices.append(Choice(label, cond, body))
        return ("options", choices), i

    def _parse_command(self, name, arg, lines, i, parent_indent):
        if name == "declare":  # 宣言は読み込み時に初期値として登録するだけ
            var, expr = parse_assign(arg)
            self.defaults[var] = evaluate(expr, {})
            return None, i
        if name == "set":
            return ("set", *parse_assign(arg)), i
        if name == "if":
            return self._parse_if(arg, lines, i, parent_indent)
        return ("cmd", name, arg), i

    def _parse_if(self, first_cond, lines, i, parent_indent):
        branches, cond = [], first_cond
        while True:
            body, i = self._parse(lines, i, parent_indent)
            branches.append((cond, body))
            m = BRANCH.match(lines[i][1]) if i < len(lines) else None
            if not m:
                raise SyntaxError(f"<<if {first_cond}>> に対応する <<endif>> がありません")
            i += 1
            if m.group(1) == "endif":
                return ("if", branches), i
            cond = m.group(2) if m.group(1) == "elseif" else None


class Dialogue:
    """1 回分の会話の進行。advance() で Line / Options / Command を 1 つずつ返し、終わると None。"""

    def __init__(self, story, start_node):
        self.story = story
        self.vars = dict(story.defaults)
        self._gen = self._run(start_node)

    def advance(self, choice=None):
        """次のイベントを返す。直前が Options なら choice に選んだ番号を渡す。"""
        try:
            return self._gen.send(choice)
        except StopIteration:
            return None

    def eval(self, expr):
        return evaluate(expr, self.vars)

    def _text(self, text):
        return re.sub(r"\{\$(\w+)\}", lambda m: str(self.vars.get(m.group(1), "")), text)

    def _run(self, node):
        while node:
            if node not in self.story.nodes:
                raise KeyError(f"ノード「{node}」が見つかりません")
            node = yield from self._exec(self.story.nodes[node])

    def _exec(self, stmts):
        """文を順に実行する。<<jump>> なら飛び先のノード名、<<stop>> なら "" を返す。"""
        for kind, *args in stmts:
            branch = None  # このあと実行する入れ子の文（選んだ選択肢・成り立った if の中身）
            if kind == "line":
                yield Line(args[0], self._text(args[1]))
            elif kind == "options":
                shown = [c for c in args[0] if c.cond is None or self.eval(c.cond)]
                if shown:  # 条件で全部消えたら、選択肢ごと飛ばす
                    picked = yield Options([self._text(c.label) for c in shown])
                    branch = shown[picked].body
            elif kind == "if":
                branch = next((body for cond, body in args[0] if cond is None or self.eval(cond)), None)
            elif kind == "set":
                self.vars[args[0]] = self.eval(args[1])
            elif args[0] == "jump":
                return args[1]
            elif args[0] == "stop":
                return ""
            else:
                yield Command(*args)
            if branch is not None and (result := (yield from self._exec(branch))) is not None:
                return result
        return None
