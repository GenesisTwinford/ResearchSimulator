"""わくわく！教養演習 — 研究発表の質疑応答バトル。

実行: python main.py
シナリオはこのフォルダの *.yarn、画像は assets/*.webp。
"""
import glob
import math
import os
import random
import traceback
from dataclasses import dataclass
from functools import lru_cache

import pygame

from yarn_runner import Command, Dialogue, Line, Options, Story

ROOT = os.path.dirname(os.path.abspath(__file__))
W, H, SCENE_W = 1920, 1080, 1140


@dataclass
class Stage:
    start_node: str   # Yarn の開始ノード
    label: str        # タイトルのボタンに出す名前（「VS」は画像側）
    enemy_image: str  # assets/ の敵画像
    enemy_san: str    # 敵SANの変数名（$ なし）


STAGES = [
    Stage("vsBUM", "浮浪者", "enemy_bum", "bum_san"),
    Stage("vsBBA", "ウェルネスなおばちゃん", "enemy_bba", "bba_san"),
]
# タイトルのボタンの中心位置（ステージのない枠は「？？？」、枠より多いステージは出ない）
TITLE_SLOTS = [(1440, 158), (1440, 405), (1440, 653), (1440, 900)]
LABEL_CENTER, LABEL_MAX_W = (503, 102), 600  # btn_stage.webp 上でステージ名を置く位置と最大幅

PLAYER_SAN = "san"
SHUFFLE_OPTIONS = True  # 選択肢の並びを毎回シャッフルする（説明・煽り…の順番がバレないように）
TEXT_SPEED = 45         # 文字送りの速さ（文字/秒）
HIT_TIME = 0.45         # SAN が減ったときの揺れの長さ（秒）

# SAN → 照明の色。黄緑(5,4) 黄(3) オレンジ(2) 赤(1) 消灯(0)
LIGHT = {5: (150, 235, 90), 4: (150, 235, 90), 3: (250, 220, 70), 2: (255, 145, 45), 1: (240, 50, 45), 0: (45, 12, 22)}

# battle_bg.webp / audience_*.webp と対応する配置
ENEMY_FEET, ENEMY_MAX = (735, 678), (345, 420)  # 敵は客席の中ほど（後ろ2列と前4列の間）に立つ
LOG_RECT = pygame.Rect(1182, 36, 696, 513)                      # 会話ログの文字の範囲
CHOICE_X, CHOICE_Y, CHOICE_H, CHOICE_W = 1158, 603, 117, 744    # 選択肢の行の x, 最初の y, 間隔, 幅
CHOICE_ROW_H, CHOICE_COUNT = 108, 4                              # 行の高さ、選択肢は 4 つまで

TEXT, DIM, NAVY = (238, 235, 226), (150, 150, 166), (22, 23, 38)
NAME_COLOR = {None: (170, 176, 200), "あなた": (150, 235, 90), "司会": (150, 160, 185)}
ENEMY_COLOR = (255, 150, 110)
NO_LINE_START = "、。，．,.」』）)！？!?…ーっゃゅょッャュョ"


def image(name, alpha=True):
    surface = pygame.image.load(os.path.join(ROOT, "assets", name + ".webp"))
    return surface.convert_alpha() if alpha else surface.convert()


def font(size, bold=False):
    for custom in ("font.ttf", "font.otf"):  # assets/ に置けば差し替え可能
        if os.path.exists(path := os.path.join(ROOT, "assets", custom)):
            return pygame.font.Font(path, size)
    names = ["ヒラキノ角コシックw4", "hiraginosans", "yugothic", "meiryo", "msgothic",
             "notosanscjkjp", "notosansjp", "takaoexgothic", "ipagothic", "arialunicode"]
    return pygame.font.Font(pygame.font.match_font(["ヒラキノ角コシックw7"] * bold + names), size)


@lru_cache(maxsize=32)
def _tinted(surface, color):
    copy = surface.copy()
    copy.fill(color, special_flags=pygame.BLEND_RGB_MULT)
    return copy


def tinted(surface, color):
    """画像に照明の色を乗算する（色が変わらない間はキャッシュを使う）。"""
    return _tinted(surface, tuple(round(c) for c in color))


def mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


@lru_cache(maxsize=1024)
def wrap(fnt, text, width):
    lines, cur = [], ""
    for ch in text:
        if cur and ch not in NO_LINE_START and fnt.size(cur + ch)[0] > width:
            lines.append(cur)
            cur = ""
        cur += ch
    return tuple(lines + [cur])


class Title:
    def __init__(self, game, message=""):
        self.game, self.message = game, message
        self.bg, self.logo = image("title_bg"), image("title_logo")
        frame, frame_on, locked = image("btn_stage"), image("btn_stage_hover"), image("btn_locked")
        self.stages = STAGES[:len(TITLE_SLOTS)]
        self.buttons = []  # (通常, 選択中, 位置の矩形) を枠の順に
        for i, center in enumerate(TITLE_SLOTS):
            if i < len(self.stages):
                img = self.labeled(frame, self.stages[i].label, TEXT)
                img_on = self.labeled(frame_on, self.stages[i].label, NAVY)
            else:
                img = img_on = locked
            self.buttons.append((img, img_on, img.get_rect(center=center)))
        self.cursor = None

    def labeled(self, frame, label, color):
        button = frame.copy()
        text = self.game.label.render(label, True, color)
        if text.get_width() > LABEL_MAX_W:  # 長い名前は枠に収まるよう縮める
            text = pygame.transform.smoothscale_by(text, LABEL_MAX_W / text.get_width())
        button.blit(text, text.get_rect(center=LABEL_CENTER))
        return button

    def button_at(self, pos):
        for i, (img, _, rect) in enumerate(self.buttons[:len(self.stages)]):
            if rect.collidepoint(pos) and img.get_at((pos[0] - rect.x, pos[1] - rect.y)).a > 0:
                return i
        return None

    def handle(self, e):
        if e.type == pygame.MOUSEMOTION:
            self.cursor = self.button_at(e.pos)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            if (index := self.button_at(e.pos)) is not None:
                return self.start(index)
        elif e.type == pygame.KEYDOWN:
            if e.key in (pygame.K_UP, pygame.K_DOWN):
                step = -1 if e.key == pygame.K_UP else 1
                self.cursor = 0 if self.cursor is None else (self.cursor + step) % len(self.stages)
            elif e.key in (pygame.K_RETURN, pygame.K_SPACE, pygame.K_z) and self.cursor is not None:
                return self.start(self.cursor)
            elif e.key == pygame.K_ESCAPE:
                pygame.event.post(pygame.event.Event(pygame.QUIT))

    def start(self, index):
        # 毎回読み直すので、.yarn を編集したらタイトルに戻るだけで反映される。
        # 台本の誤りは Game.run が受け止めてタイトルに表示する。
        story = Story(sorted(glob.glob(os.path.join(ROOT, "*.yarn"))))
        return Battle(self.game, self.stages[index], story)

    def update(self, dt):
        pass

    def draw(self, screen):
        screen.blit(self.bg, (0, 0))
        screen.blit(self.logo, self.logo.get_rect(center=(495, 450)))
        hint = self.game.small.render("クリック / ↑↓ + Enter で選択", True, DIM)
        screen.blit(hint, hint.get_rect(center=(495, 878)))
        for i, (img, img_on, rect) in enumerate(self.buttons):
            if i == self.cursor:
                screen.blit(img_on, rect.move(-21, 0))
            else:
                screen.blit(img, rect)
        if self.message:
            screen.blit(self.game.small.render(self.message, True, (200, 40, 40)), (60, H - 60))


class Battle:
    def __init__(self, game, stage, story):
        self.game, self.stage = game, stage
        self.dialogue = Dialogue(story, stage.start_node)
        self.bg, self.player = image("battle_bg"), image("player")
        self.seats_back, self.seats_front = image("audience_back"), image("audience_front")
        self.light_stage, self.light_enemy = image("light_stage", False), image("light_enemy", False)
        self.choice_on = image("choice_hover")
        enemy = image(stage.enemy_image)
        k = min(ENEMY_MAX[0] / enemy.get_width(), ENEMY_MAX[1] / enemy.get_height())
        self.enemy = pygame.transform.smoothscale(enemy, (int(enemy.get_width() * k), int(enemy.get_height() * k)))
        self.scene = pygame.Surface((SCENE_W, H))

        self.log = []           # (話者, 本文)
        self.event = None       # 今の Line / Options / None(終了)
        self.reveal = 0.0       # 文字送りで表示済みの文字数
        self.order, self.cursor = [], 0
        self.ending = None
        self.wait = self.shake = self.enemy_hit = 0.0
        self.fade = 1.0
        self.san_seen = self.enemy_seen = None  # 直前に見た SAN（変化を検出する用）
        self.enemy_max = 1                      # 敵SANの最大値（照明の段階の基準）
        self.stage_color = self.enemy_color = LIGHT[5]
        self.next_event()

    def var(self, name):
        return self.dialogue.vars.get(name, 0)

    # ---------------------------------------------------------------- 進行
    def next_event(self, choice=None):
        event = self.dialogue.advance(choice)
        while isinstance(event, Command):  # 独自コマンドは今は使っていないので読み飛ばす
            event = self.dialogue.advance()
        self.event = event
        self.react_to_san()
        if isinstance(event, Line):
            self.log.append((event.speaker, event.text))
            self.reveal = 0.0
            if event.speaker is None and event.text.startswith("【"):
                self.ending = event.text
        elif isinstance(event, Options):
            if len(event.texts) > CHOICE_COUNT:
                raise ValueError(f"選択肢は {CHOICE_COUNT} つまでです: {event.texts}")
            self.order = list(range(len(event.texts)))
            if SHUFFLE_OPTIONS:
                random.shuffle(self.order)
            self.cursor = 0

    def react_to_san(self):
        """SAN の増減に合わせて揺れと間を入れる。開始直後は今の値を覚えるだけ。"""
        san, enemy = self.var(PLAYER_SAN), self.var(self.stage.enemy_san)
        self.enemy_max = max(self.enemy_max, enemy)
        if self.san_seen is not None:
            if san < self.san_seen:
                self.shake = HIT_TIME
            if enemy < self.enemy_seen:
                self.enemy_hit = HIT_TIME
            if (san, enemy) != (self.san_seen, self.enemy_seen):
                self.wait = 0.6  # 照明が変わるのを見せてから次の文字送り
        self.san_seen, self.enemy_seen = san, enemy

    def choose(self, index):
        if 0 <= index < len(self.order):
            self.log.append(("あなた", self.event.texts[self.order[index]]))
            self.next_event(self.order[index])

    def proceed(self):
        if self.event is None:
            return Title(self.game)
        if isinstance(self.event, Line):
            if self.wait > 0 or self.reveal < len(self.event.text):
                self.wait, self.reveal = 0, len(self.event.text)
            else:
                self.next_event()

    def choice_at(self, pos):
        x, y = pos
        if isinstance(self.event, Options) and CHOICE_X <= x < CHOICE_X + CHOICE_W and y >= CHOICE_Y:
            i, inside = divmod(y - CHOICE_Y, CHOICE_H)
            return i if i < len(self.order) and inside < CHOICE_ROW_H else None
        return None

    def handle(self, e):
        options = isinstance(self.event, Options)
        if e.type == pygame.MOUSEMOTION and self.choice_at(e.pos) is not None:
            self.cursor = self.choice_at(e.pos)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            if options:
                if self.choice_at(e.pos) is not None:
                    self.choose(self.choice_at(e.pos))
            else:
                return self.proceed()
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_ESCAPE:
                return Title(self.game)
            if options and e.key in (pygame.K_UP, pygame.K_DOWN):
                self.cursor = (self.cursor + (1 if e.key == pygame.K_DOWN else -1)) % len(self.order)
            elif e.key in (pygame.K_RETURN, pygame.K_SPACE, pygame.K_z):
                if options:
                    self.choose(self.cursor)
                else:
                    return self.proceed()

    def update(self, dt):
        self.fade = max(0.0, self.fade - dt * 2)
        self.shake = max(0.0, self.shake - dt)
        self.enemy_hit = max(0.0, self.enemy_hit - dt)
        if self.wait > 0:
            self.wait -= dt
        elif isinstance(self.event, Line):
            self.reveal = min(len(self.event.text), self.reveal + dt * TEXT_SPEED)
        # 照明：主人公SAN → ステージ側、敵SAN → 敵側
        san = max(0, min(5, self.var(PLAYER_SAN)))
        enemy = max(0, min(5, math.ceil(self.var(self.stage.enemy_san) / self.enemy_max * 5)))
        t = min(1.0, dt * 3)
        self.stage_color = mix(self.stage_color, LIGHT[san], t)
        self.enemy_color = mix(self.enemy_color, LIGHT[enemy], t)

    # ---------------------------------------------------------------- 描画
    def draw(self, screen):
        screen.fill((0, 0, 0))
        self.draw_scene()
        shake = self.shake / HIT_TIME * 14
        screen.blit(self.scene, (random.uniform(-shake, shake), random.uniform(-shake, shake)))
        screen.blit(self.bg, (SCENE_W, 0), pygame.Rect(SCENE_W, 0, W - SCENE_W, H))
        self.draw_log(screen)
        self.draw_choices(screen)
        if self.event is None:
            self.draw_ending(screen)
        if self.fade > 0:
            veil = pygame.Surface((W, H))
            veil.set_alpha(int(self.fade * 255))
            screen.blit(veil, (0, 0))

    def draw_scene(self):
        # 照明（光の部分だけ色が変わる）を先に描き、人や席はその手前に元の色のまま描く
        s = self.scene
        s.blit(self.bg, (0, 0))
        s.blit(tinted(self.light_enemy, self.enemy_color), (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        s.blit(tinted(self.light_stage, self.stage_color), (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        s.blit(self.seats_back, (0, 0))
        hit = math.sin(self.enemy_hit * 70) * 15 * (self.enemy_hit / HIT_TIME)
        s.blit(self.enemy, self.enemy.get_rect(midbottom=(ENEMY_FEET[0] + hit, ENEMY_FEET[1])))
        s.blit(self.seats_front, (0, 0))
        s.blit(self.player, (30, H - self.player.get_height()))

    def draw_log(self, screen):
        f, lh = self.game.font, 40
        y = LOG_RECT.bottom - 39
        screen.set_clip(LOG_RECT)
        # 新しい発言から順に、下から上へ積む
        for age, (speaker, text) in enumerate(reversed(self.log)):
            prefix = f"{speaker}：" if speaker else ""
            lines = wrap(f, prefix + text, LOG_RECT.w)
            y -= lh * len(lines)
            if y < LOG_RECT.top and age > 0:  # 入りきらない古い発言は出さない
                break
            typing = age == 0 and isinstance(self.event, Line)  # 文字送り中の最新の発言
            shown = len(prefix) + ((0 if self.wait > 0 else int(self.reveal)) if typing else len(text))
            brightness = 1.0 if age == 0 else 0.62
            name_color = mix((0, 0, 0), NAME_COLOR.get(speaker, ENEMY_COLOR), brightness)
            body_color = mix((0, 0, 0), NAME_COLOR[None] if speaker is None else TEXT, brightness)
            for i, row in enumerate(lines):
                part, shown = row[:max(0, shown)], shown - len(row)
                x, ry = LOG_RECT.x, y + i * lh
                if i == 0 and prefix:  # 名前だけ色を変える
                    screen.blit(f.render(prefix, True, name_color), (x, ry))
                    x += f.size(prefix)[0]
                    part = part[len(prefix):]
                screen.blit(f.render(part, True, body_color), (x, ry))
            y -= 18  # 発言どうしの間隔
        screen.set_clip(None)
        line_done = isinstance(self.event, Line) and self.wait <= 0 and self.reveal >= len(self.event.text)
        if line_done and pygame.time.get_ticks() // 400 % 2:
            screen.blit(f.render("▼", True, TEXT), (LOG_RECT.right - 33, LOG_RECT.bottom - 3))

    def draw_choices(self, screen):
        options = self.event.texts if isinstance(self.event, Options) else []
        for i, index in enumerate(self.order if options else []):
            y, on = CHOICE_Y + i * CHOICE_H, i == self.cursor
            color = TEXT if on else DIM
            if on:
                screen.blit(self.choice_on, (CHOICE_X, y))
            middle = y + CHOICE_ROW_H // 2
            lines = wrap(self.game.small, options[index], CHOICE_W - 54)
            for j, row in enumerate(lines):
                text = self.game.small.render(row, True, color)
                screen.blit(text, text.get_rect(midleft=(CHOICE_X + 27, middle + 32 * (j - (len(lines) - 1) / 2))))

    def draw_ending(self, screen):
        veil = pygame.Surface((SCENE_W, H), pygame.SRCALPHA)
        veil.fill((0, 0, 0, 150))
        screen.blit(veil, (0, 0))
        title, _, sub = (self.ending or "【END】").partition("】")
        for text, fnt, color, y in [(title.strip("【"), self.game.big, TEXT, 435), (sub, self.game.font, TEXT, 540),
                                    ("クリックでタイトルへ", self.game.small, DIM, 630)]:
            surf = fnt.render(text, True, color)
            screen.blit(surf, (SCENE_W // 2 - surf.get_width() // 2, y))


class Game:
    def __init__(self):
        pygame.init()
        # W×H の窓が画面に収まらないときはフルスクリーン（SCALED が縮小して黒帯を付ける）
        desk_w, desk_h = pygame.display.get_desktop_sizes()[0]
        fullscreen = pygame.FULLSCREEN if desk_w < W or desk_h < H else 0
        self.screen = pygame.display.set_mode((W, H), pygame.SCALED | pygame.RESIZABLE | fullscreen)
        pygame.display.set_caption("わくわく！教養演習")
        self.font, self.small, self.big, self.label = font(28), font(26), font(69), font(60, bold=True)
        self.scene = Title(self)

    def run(self):
        clock = pygame.time.Clock()
        while True:
            dt = clock.tick(60) / 1000
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    pygame.quit()
                    return
                try:
                    self.scene = self.scene.handle(e) or self.scene
                except Exception as err:  # 台本の誤りなどでゲームごと落ちないよう、タイトルに戻して表示する
                    traceback.print_exc()
                    self.scene = Title(self, f"シナリオエラー: {err}")
            self.scene.update(dt)
            self.scene.draw(self.screen)
            pygame.display.flip()


if __name__ == "__main__":
    Game().run()
