#!/usr/bin/env python3
# logic gate sandbox
import atexit
import base64
import colorsys
import functools
import hashlib
import io
import random
import shutil
import re
import heapq
import math
import json
import os
import queue
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zlib
from collections import deque
import pygame
try:
    import guard       # signature + credit checks, compiled into the exe
except ImportError:
    guard = None
try:
    import numpy as np          # only kiwi utopia needs it
    import pygame.surfarray     # noqa
except ImportError:
    np = None

C = 24              # cell size
PAL_W = 144         # palette width (multiple of C so the grid lines up)
HDR = 14            # part header height
GLOW = 0.07         # lamps/displays stay lit this long (s) so fast blinks are visible
MAX_RATE = 4000
SAVE_EVERY = 0.5    # min seconds between autosaves
MAX_LABEL = 20
MAX_DESC = 60
MAX_DEPTH = 5       # chips inside chips, this many levels
MIN_ZOOM, MAX_ZOOM = 0.25, 3.0
CAMX = CAMY = 0.0   # world pixel under the top-left of the work area
ZOOM = 1.0
DPER = [1, 2, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000]   # delay / extender lengths
RU = 12             # wire router grid, half a cell
MARGIN = 15         # wires keep this far from parts when they can
PERIODS = [5, 10, 25, 50, 100, 250, 500, 1000]   # clock half-periods in ticks
STATH = 26          # status line under the workspace
BRAND_W = 1100      # narrower windows leave the logo out of the top bar
TOPH = 44           # top bar height (circuit screen)
RPW = 268           # parts panel width, on the right
VX0, VY0 = 0, TOPH  # where the work area starts on screen
FONT = None         # set by App, used to size LABEL parts
ICON_MODE = False   # drawing a tiny part preview: no text


def w2s(x, y):
    # world pixels -> screen pixels
    return VX0 + (x - CAMX) * ZOOM, VY0 + (y - CAMY) * ZOOM


def s2w(x, y):
    return (x - VX0) / ZOOM + CAMX, (y - VY0) / ZOOM + CAMY


def sc(v, lo=1):
    # scale a size with the zoom
    return max(lo, int(v * ZOOM))


class Font(pygame.font.Font):
    # the fonts come with the game (G_PACK at the end of the file), so every pc gets the same text sizes
    def __init__(self, face, px):
        super().__init__(io.BytesIO(unpack(face)), px)
        self.face, self.px = face, px

    def fit(self, text, color, w, lo=0.75):
        # text that is never wider than w: a bit smaller first, then cut off with ...
        f, low = self, max(6, int(self.px * lo))
        while f.px > low and f.size(text)[0] > w:
            f = font(self.face, f.px - 1)
        if f.size(text)[0] > w:
            a, b = 0, len(text)
            while a < b:
                m = (a + b + 1) // 2
                a, b = (m, b) if f.size(text[:m].rstrip() + '…')[0] <= w else (a, m - 1)
            text = text[:a].rstrip() + '…' if a else ''
        return f.render(text, True, color)

    def tail(self, text, w):
        # the end of what is being typed
        while text and self.size(text)[0] > w:
            text = text[1:]
        return text


@functools.lru_cache(None)
def unpack(name):
    return zlib.decompress(base64.b85decode(G_PACK[name]))


@functools.lru_cache(None)
def font(face, px):
    return Font(face, px)


@functools.lru_cache(None)
def logo(h, color):
    # the lambda logo in any size and color
    w0, h0 = G_LOGO
    a = pygame.image.frombuffer(b''.join(b'\xff\xff\xff' + bytes((v,)) for v in unpack('logo')), (w0, h0), 'RGBA')
    a = pygame.transform.smoothscale(a, (max(1, round(w0 * h / h0)), h))
    a.fill((*color, 255), special_flags=pygame.BLEND_RGBA_MULT)
    return a


def zpx(px):
    # font size that follows the zoom
    return max(5, round(px * ZOOM))


@functools.lru_cache(4096)
def disc_img(rad, color, width):
    # drawn 8x too big and scaled down
    d = max(1, int(rad * 2 + 1))
    a = pygame.Surface((d * 8, d * 8), pygame.SRCALPHA)
    a.fill((*color[:3], 0))
    pygame.draw.circle(a, color, (d * 4, d * 4), int(rad * 8 + 2), int(width * 8))
    return pygame.transform.smoothscale(a, (d, d))


def disc(surf, color, center, rad, width=0):
    im = disc_img(rad, tuple(color), width)
    surf.blit(im, (round(center[0]) - im.get_width() // 2, round(center[1]) - im.get_height() // 2))


@functools.lru_cache(1024)
def corner_img(rad, color, width):
    a = pygame.Surface((rad * 16, rad * 16), pygame.SRCALPHA)
    a.fill((*color[:3], 0))
    pygame.draw.circle(a, color, (rad * 8, rad * 8), rad * 8, width * 8)
    return pygame.transform.smoothscale(a, (rad * 2, rad * 2))


def rrect(surf, color, rect, width=0, border_radius=0, top=False):
    # rounded rect with smooth corners. top = only the upper two are round
    rc, color = pygame.Rect(rect), tuple(color)
    q = min(border_radius, rc.w // 2, rc.h // 2)
    if q < 2:
        return pygame.draw.rect(surf, color, rc, width)
    im = corner_img(q, color, width)
    x, y, w, h = rc
    surf.blit(im, (x, y), (0, 0, q, q))
    surf.blit(im, (x + w - q, y), (q, 0, q, q))
    if not top:
        surf.blit(im, (x, y + h - q), (0, q, q, q))
        surf.blit(im, (x + w - q, y + h - q), (q, q, q, q))
    low = h - q if top else h - 2 * q
    if width:
        surf.fill(color, (x + q, y, w - 2 * q, width))
        surf.fill(color, (x + q, y + h - width, w - 2 * q, width))
        surf.fill(color, (x, y + q, width, low))
        surf.fill(color, (x + w - width, y + q, width, low))
    else:
        surf.fill(color, (x + q, y, w - 2 * q, h))
        surf.fill(color, (x, y + q, q, low))
        surf.fill(color, (x + w - q, y + q, q, low))
    return rc


class Pen:
    # vector drawing in small coordinates: painted 6x too big, scaled down at the end so every edge is smooth
    def __init__(self, w, h, k=1.0):
        self.size = max(1, round(w * k)), max(1, round(h * k))
        self.z = 6 * k
        self.a = pygame.Surface((self.size[0] * 6, self.size[1] * 6), pygame.SRCALPHA)
        self.a.fill((128, 128, 128, 0))

    def line(self, col, w, *pts):
        z = self.z
        q, wd = [(x * z, y * z) for x, y in pts], max(1, round(w * z))
        for (x0, y0), (x1, y1) in zip(q, q[1:]):
            n = math.hypot(x1 - x0, y1 - y0) or 1
            dx, dy = (y0 - y1) / n * wd / 2, (x1 - x0) / n * wd / 2
            pygame.draw.polygon(self.a, col, [(x0 + dx, y0 + dy), (x1 + dx, y1 + dy), (x1 - dx, y1 - dy), (x0 - dx, y0 - dy)])
        for c in q:
            pygame.draw.circle(self.a, col, c, wd / 2)

    def poly(self, col, *pts):
        pygame.draw.polygon(self.a, col, [(x * self.z, y * self.z) for x, y in pts])

    def circ(self, col, x, y, rad, w=0):
        pygame.draw.circle(self.a, col, (x * self.z, y * self.z), rad * self.z, max(1, round(w * self.z)) if w else 0)

    def rect(self, col, x, y, w, h, rad=0, lw=0):
        z = self.z
        pygame.draw.rect(self.a, col, (round(x * z), round(y * z), round(w * z), round(h * z)), max(1, round(lw * z)) if lw else 0, border_radius=round(rad * z))

    def done(self):
        return pygame.transform.smoothscale(self.a, self.size)


def arc_pts(cx, cy, rad, a0, a1, n=14):
    # degrees, 0 = right, clockwise
    return [(cx + rad * math.cos(math.radians(a0 + (a1 - a0) * i / n)), cy + rad * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


def bez(a, b, c, n=12):
    return [((1 - t) ** 2 * a[0] + 2 * t * (1 - t) * b[0] + t * t * c[0], (1 - t) ** 2 * a[1] + 2 * t * (1 - t) * b[1] + t * t * c[1])
            for t in (i / n for i in range(n + 1))]


@functools.lru_cache(512)
def glow_img(rad, color, power):
    # soft light around things that are on
    n = 24
    a = pygame.Surface((n, n), pygame.SRCALPHA)
    for x in range(n):
        for y in range(n):
            d = min(1.0, math.hypot(x - n / 2 + 0.5, y - n / 2 + 0.5) / (n / 2))
            a.set_at((x, y), (*color, int(power * (1 - d) ** 2)))
    return pygame.transform.smoothscale(a, (rad * 2, rad * 2))


def glow(surf, color, center, rad, power=110):
    im = glow_img(max(2, int(rad)), tuple(color), power)
    surf.blit(im, im.get_rect(center=center))


@functools.lru_cache(512)
def shade_img(w, h, a, b):
    # vertical fade from color a to b
    im = pygame.Surface((1, 2))
    im.set_at((0, 0), a)
    im.set_at((0, 1), b)
    return pygame.transform.smoothscale(im, (w, h))


@functools.lru_cache(2048)
def gate_img(kind, k, col, fill):
    # the real logic symbols. two inputs: 96 x 96 with leads that run to the pins, one input: 72 x 48
    lw = 1.7
    if kind in ('NOT', 'BUF'):
        q = Pen(72, 48, k)
        q.line(col, lw, (3, 24), (24, 24))
        q.line(col, lw, (45, 24), (69, 24))
        q.poly(fill, (24, 15.5), (45, 24), (24, 32.5))
        q.line(col, lw, (24, 15.5), (45, 24), (24, 32.5), (24, 15.5))
        if kind == 'NOT':
            q.circ(fill, 48, 24, 3.4)
            q.circ(col, 48, 24, 3.4, 1.5)
        return q.done()
    q = Pen(96, 96, k)
    base = {'NAND': 'AND', 'NOR': 'OR', 'XNOR': 'XOR'}.get(kind, kind)
    if base == 'AND':
        out = [(31, 32), (47, 32)] + arc_pts(47, 48, 16, -90, 90) + [(31, 64), (31, 32)]
        xi, tip = 31, 63
    else:
        out = bez((29, 32), (52, 31), (66, 48)) + bez((66, 48), (52, 65), (29, 64)) + bez((29, 64), (38, 48), (29, 32))
        xi, tip = (32 if base == 'OR' else 27), 66
    for y0, y1 in ((24, 40), (72, 56)):
        q.line(col, lw, (3, y0), (17, y0), (17, y1), (xi, y1))
    q.line(col, lw, (tip, 48), (93, 48))
    q.poly(fill, *out)
    q.line(col, lw, *out)
    if base == 'XOR':
        q.line(col, lw, *bez((23, 32), (32, 48), (23, 64)))
    if base != kind:
        q.circ(fill, tip + 3.6, 48, 3.6)
        q.circ(col, tip + 3.6, 48, 3.6, 1.5)
    return q.done()


@functools.lru_cache(1024)
def part_img(kind, k, col, on):
    # little pictures inside the smaller parts, 72 x 34 (the space under the header)
    q = Pen(72, 34, k)
    lw = 1.6
    if kind == 'SOURCE':
        q.line(col, lw, (36, 27), (36, 10))
        q.line(col, lw, (30, 15), (36, 8.5), (42, 15))
        q.line(col, lw, (28, 27), (44, 27))
        q.line(col, lw, (36, 10), (36, 10))
    elif kind == 'SWITCH':
        q.rect(col, 21, 9, 30, 16, 8) if on else q.rect(col, 21, 9, 30, 16, 8, 1.5)
        q.circ(INK if on else col, 43 if on else 29, 17, 5)
    elif kind == 'BUTTON':
        q.circ(col, 36, 17, 11, 1.5)
        q.circ(col if on else (*col, 120), 36, 17, 7.5)
    elif kind == 'GATE':
        q.line(col, lw, (3, 10), (26, 10))
        q.line(col, lw, (46, 10), (69, 10))
        q.line(col, lw, (26, 10), (46, 10) if on else (43, 20))
        q.circ(col, 26, 10, 2.6)
        q.circ(col, 46, 10, 2.6)
    elif kind == 'CLOCK':
        q.line(col, lw, (18, 14), (24, 14), (24, 6), (32, 6), (32, 14), (40, 14), (40, 6), (48, 6), (48, 14), (54, 14))
    elif kind == 'DELAY':
        q.line((*col, 110), lw, (16, 14), (22, 14), (22, 6), (30, 6), (30, 14), (36, 14))
        q.line(col, lw, (36, 14), (42, 14), (42, 6), (50, 6), (50, 14), (56, 14))
    elif kind == 'EXTENDER':
        q.line((*col, 110), lw, (16, 14), (22, 14), (22, 6), (28, 6), (28, 14))
        q.line(col, lw, (22, 6), (50, 6), (50, 14), (56, 14))
    elif kind in ('GAS IN', 'GAS OUT'):
        d = 1 if kind == 'GAS IN' else 0
        for x, y, w in ((22 if d else 32, 10, 3.6), (28 if d else 38, 7.5, 4.4), (34 if d else 44, 10.5, 3.6)):
            q.circ(col, x, y, w)
        x = 42 if d else 18
        q.line(col, lw, (x, 9), (x + 9, 9))
        q.line(col, lw, (x + 6, 6), (x + 9, 9), (x + 6, 12))
    return q.done()


def ink(color):
    # black or white text, whatever reads better on this color
    return INK if color[0] * 0.3 + color[1] * 0.6 + color[2] * 0.1 > 120 else TEXT


@functools.lru_cache(256)
def icon_img(name, color):
    # 20 px icons, drawn 6x and scaled down so the slanted edges are smooth
    z = 6
    a = pygame.Surface((20 * z, 20 * z), pygame.SRCALPHA)
    a.fill((*color, 0))
    P = lambda *q: pygame.draw.polygon(a, color, [(x * z, y * z) for x, y in q])
    R = lambda x, y, w, h, b=0.6: pygame.draw.rect(a, color, (x * z, y * z, w * z, h * z), border_radius=int(b * z))

    def L(w, *q):
        q = [(x * z, y * z) for x, y in q]
        pygame.draw.lines(a, color, False, q, int(w * z))
        for c in q:
            pygame.draw.circle(a, color, c, int(w * z / 2))
    if name == 'play':
        P((6, 4.5), (15.5, 10), (6, 15.5))
    elif name == 'stop':
        R(5, 5, 10, 10, 1.5)
    elif name == 'pause':
        R(5.5, 5, 3, 10)
        R(11.5, 5, 3, 10)
    elif name == 'step':
        P((5, 5), (12, 10), (5, 15))
        R(13, 5, 2.2, 10)
    elif name == 'minus':
        R(5.5, 9.2, 9, 1.6)
    elif name == 'plus':
        R(5.5, 9.2, 9, 1.6)
        R(9.2, 5.5, 1.6, 9)
    elif name == 'script':
        L(1.5, (7, 5.5), (2.5, 10), (7, 14.5))
        L(1.5, (13, 5.5), (17.5, 10), (13, 14.5))
    elif name == 'search':
        pygame.draw.circle(a, color, (int(8.8 * z), int(8.8 * z)), int(4.6 * z), int(1.4 * z))
        L(1.5, (12.4, 12.4), (15.6, 15.6))
    elif name == 'brush':
        L(2.2, (15.5, 4.5), (9.5, 10.5))
        P((8, 9.5), (10.8, 12.2), (8.5, 15), (3.8, 16.2), (5.2, 12))
    elif name == 'line':
        L(1.6, (4.5, 15.5), (15.5, 4.5))
        for c in ((4.5, 15.5), (15.5, 4.5)):
            pygame.draw.circle(a, color, (c[0] * z, c[1] * z), 2.3 * z)
    elif name == 'rect':
        pygame.draw.rect(a, color, (3.5 * z, 5 * z, 13 * z, 10 * z), int(1.6 * z), border_radius=z)
    elif name == 'fill':
        P((4, 10), (10, 4), (16, 10), (10, 16))
        L(1.5, (10, 4), (7.5, 1.8))
        P((17.2, 11.5), (19, 15), (17.2, 16.6), (15.4, 15))
    elif name == 'erase':
        P((7, 15.5), (3.2, 11.7), (11.2, 3.7), (16.3, 8.8), (9.6, 15.5))
        pygame.draw.line(a, (0, 0, 0, 0), (7.2 * z, 7.4 * z), (12.6 * z, 12.8 * z), int(1.3 * z))
        L(1.4, (5, 16.6), (16.5, 16.6))
    elif name == 'select':
        for x0, y0, dx, dy in ((4, 4, 1, 1), (16, 4, -1, 1), (4, 16, 1, -1), (16, 16, -1, -1)):
            L(1.6, (x0 + 4 * dx, y0), (x0, y0), (x0, y0 + 4 * dy))
    elif name in ('left', 'right'):
        L(1.7, *[(x if name == 'right' else 20 - x, y) for x, y in ((7.5, 5), (12.5, 10), (7.5, 15))])
    elif name in ('open', 'shut'):
        L(1.5, *(((6.5, 8.2), (10, 11.8), (13.5, 8.2)) if name == 'open' else ((8.2, 6.5), (11.8, 10), (8.2, 13.5))))
    return pygame.transform.smoothscale(a, (20, 20))


def draw_brand(surf, top):
    lg = logo(28, TEXT)
    surf.blit(lg, lg.get_rect(midleft=(16, top.centery)))
    t = font('sansb', 19).render('LAMBDA', True, TEXT)
    surf.blit(t, t.get_rect(midleft=(48, top.centery)))


def label_w(text):
    # width in cells for a LABEL part
    return max(1, -(-(FONT.size(text)[0] + 8) // C))


# auto update: set this to "owner/repo" to turn it on, e.g. "max/logicsim"
GITHUB_REPO = "microphonicwire-blip/lambda-game"
GITHUB_BRANCH = "main"
# current.py in the repo is the game itself: it replaces whatever file is running
REPO_MAIN = "current.py"
# other repo files that get synced too (text ones are compared ignoring CRLF)
TEXT_EXT = ('.py', '.txt', '.json')
SYNC_EXT = TEXT_EXT + ('.png', '.jpg', '.wav', '.ogg', '.ttf')
SKIP = ('launcher.py', 'guard.py', 'entry.py')     # only used to build the exe
UPDATE_IMG = 'update.png'       # shown on the update notice
CHECK_FILE = 'check.txt'        # signature of current.py
AUTHOR = 'Max, Keaton Technologies'
_CR_A = 'logic sandbox by Max, Keaton Technologies'
_CR_B = 'Max, Keaton Technologies'
BRAND = 'PolarityC'         # the name people see. the three above only feed the check in guard.py, which older exes have built in


def local_path(path):
    if path == REPO_MAIN:
        return MAIN_LOCAL
    return os.path.join(APP_DIR, *path.split('/'))


def save_path():
    return base_save_path()


def adopt_hard():
    # hard mode is gone. whoever only ever played hard keeps their stuff (copied, the old folder stays)
    d = os.path.dirname(base_save_path())
    old = os.path.join(d, 'hard')
    if os.path.isdir(old) and not os.path.exists(base_save_path()) and not os.path.exists(os.path.join(d, 'gas.npz')):
        try:
            shutil.copytree(old, d, dirs_exist_ok=True)
        except (OSError, shutil.Error):
            pass


def base_save_path():
    p = os.environ.get('LOGICSIM_SAVE')
    if p:
        return p
    if os.name == 'nt':
        base = os.environ.get('APPDATA') or os.path.expanduser('~')
    else:
        base = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
    return os.path.join(base, 'logicsim', 'save.json')


def version_path():
    return os.path.join(os.path.dirname(base_save_path()), 'version.txt')


FROZEN = getattr(sys, 'frozen', False)      # running as the packaged exe
if FROZEN:
    # the exe can't overwrite itself, so updates live next to the save and the launcher runs them
    APP_DIR = os.path.join(os.path.dirname(base_save_path()), 'code')
    MAIN_LOCAL = os.path.join(APP_DIR, REPO_MAIN)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    MAIN_LOCAL = os.path.abspath(__file__)


def read_local(path):
    try:
        with open(local_path(path), 'rb') as f:
            return f.read()
    except OSError:
        if FROZEN and path == REPO_MAIN:    # no downloaded copy yet, use the one inside the exe
            try:
                with open(os.path.join(sys._MEIPASS, REPO_MAIN), 'rb') as f:
                    return f.read()
            except OSError:
                pass
        return None


def github_token():
    # only needed for a private repo: env var or a token.txt next to the game
    t = os.environ.get('LOGICSIM_TOKEN')
    if t:
        return t.strip()
    for d in (APP_DIR, os.path.dirname(base_save_path())):
        try:
            with open(os.path.join(d, 'token.txt')) as f:
                return f.read().strip()
        except OSError:
            pass
    return ''


# ---------------------------------------------------------------- colors
# black and white. color is kept for things that mean something: amber = selected / attention, red = error or stop,
# and whatever the gases, materials and displays look like
BG, GRID, GRID2 = (10, 10, 11), (32, 32, 34), (58, 58, 61)
PANEL, PANEL_LINE = (17, 17, 18), (40, 40, 43)
CARD, CARD_HI, ACTIVE = (25, 25, 27), (38, 38, 41), (52, 52, 56)
PART_BG, PART_LINE = (22, 22, 24), (84, 84, 89)
TEXT, TEXT_DIM, INK = (240, 240, 242), (140, 140, 146), (12, 12, 13)
ON, OFF, FLOAT, SHORT = (250, 250, 252), (92, 92, 98), (128, 128, 134), (240, 78, 72)
SEL, LAMP_ON, PREVIEW = (245, 190, 80), (255, 244, 214), (200, 200, 205)
SEG_OFF, SEG_DEFAULT, DIM = (34, 34, 37), (248, 248, 250), (0, 0, 0)
HDR_INPUT, HDR_OUTPUT, HDR_CHIP, HDR_MEM, HDR_LOGIC = (226, 226, 230), (158, 158, 164), (112, 112, 118), (80, 80, 86), (54, 54, 58)

# ---------------------------------------------------------------- parts
GATES = {
    'AND':  lambda v: all(v),
    'OR':   lambda v: any(v),
    'NAND': lambda v: not all(v),
    'NOR':  lambda v: not any(v),
    'XOR':  lambda v: sum(v) % 2 == 1,
    'XNOR': lambda v: sum(v) % 2 == 0,
    'NOT':  lambda v: not v[0],
    'BUF':  lambda v: bool(v[0]),
}

TWO_IN = dict(w=4, h=4, pins=[(0, 1, 'in'), (0, 3, 'in'), (4, 2, 'out')])
ONE_IN = dict(w=3, h=2, pins=[(0, 1, 'in'), (3, 1, 'out')])

DEFS = {
    'SOURCE':  dict(w=3, h=2, pins=[(3, 1, 'out')]),    # always on
    'SWITCH':  ONE_IN,                                  # passes signal while on
    'BUTTON':  ONE_IN,                                  # passes signal for 1 tick
    'GATE':    dict(w=3, h=2, pins=[(0, 1, 'in'), (3, 1, 'out'), (1, 0, 'in')]),  # EN on top
    'CLOCK':   dict(w=3, h=2, pins=[(3, 1, 'out')]),    # blinks, click to change speed
    'GAS IN':  dict(w=3, h=2, pins=[(3, 1, 'out')]),    # signal from a kiwi utopia link, click for its id
    'GAS OUT': dict(w=3, h=2, pins=[(0, 1, 'in')]),     # sends its input to the kiwi utopia link with the same id
    'DELAY':   dict(w=3, h=2, pins=[(0, 1, 'in'), (3, 1, 'out')]),    # same signal, N ticks late
    'EXTENDER': dict(w=3, h=2, pins=[(0, 1, 'in'), (3, 1, 'out')]),   # keeps it high N ticks longer
    'LAMP':    dict(w=2, h=2, pins=[(0, 1, 'in')]),
    'LABEL':   dict(w=1, h=1, pins=[]),                 # just text, no ports
    # touch display: a display you can click, pulses OUT when clicked
    'TOUCH':   dict(w=1, h=1, pins=[(0, 0, 'in'), (1, 0, 'in'), (0, 1, 'in'), (1, 1, 'out')]),
    'DISPLAY': dict(w=1, h=1, pins=[(0, 0, 'in'), (1, 0, 'in'), (0, 1, 'in')]),
    # 7 segments on the left, then red green blue along the bottom
    'SCOPE':   dict(w=7, h=4, pins=[(0, 2, 'in')]),     # draws what its input did lately
    '7SEG':    dict(w=5, h=8, pins=[(0, k, 'in') for k in range(1, 8)]
                    + [(1, 8, 'in'), (2, 8, 'in'), (3, 8, 'in')]),
    # PIN = the port of a chip. PIN_O is the same part flipped (chip output)
    'PIN':     dict(w=3, h=2, pins=[(3, 1, 'io')]),
    'PIN_O':   dict(w=3, h=2, pins=[(0, 1, 'io')]),
    'CHIP':    dict(w=4, h=2, pins=[]),         # real size/pins come from its circuit
    'NOT': ONE_IN, 'BUF': ONE_IN,
    'TOGGLE': ONE_IN,                          # flips its output on every rising edge of IN
    'SR LATCH': TWO_IN, 'NV LATCH': TWO_IN,    # NV keeps its state in the save file
    'AND': TWO_IN, 'NAND': TWO_IN, 'OR': TWO_IN,
    'NOR': TWO_IN, 'XOR': TWO_IN, 'XNOR': TWO_IN,
}
NAMES = {'DISPLAY': ['R', 'G', 'B'], 'TOUCH': ['R', 'G', 'B', 'OUT'], 'GATE': ['IN', 'OUT', 'EN'],
         'SR LATCH': ['S', 'R', 'Q'], 'NV LATCH': ['S', 'R', 'Q'],
         '7SEG': ['SEG A', 'SEG B', 'SEG C', 'SEG D', 'SEG E', 'SEG F', 'SEG G',
                  'RED', 'GREEN', 'BLUE']}

PAL_ITEMS = ['SOURCE', 'SWITCH', 'BUTTON', 'CLOCK', 'GATE', 'LAMP', 'DISPLAY', 'TOUCH', '7SEG', 'SCOPE',
             'NOT', 'BUF', 'TOGGLE', 'DELAY', 'EXTENDER', 'AND', 'NAND', 'OR', 'NOR', 'XOR', 'XNOR',
             'SR LATCH', 'NV LATCH', 'GAS IN', 'GAS OUT', 'PIN', 'LABEL']

PAL_CATS = [('INPUT', ['SOURCE', 'SWITCH', 'BUTTON', 'CLOCK', 'GAS IN']),
            ('OUTPUT', ['LAMP', 'DISPLAY', 'TOUCH', '7SEG', 'SCOPE', 'GAS OUT']),
            ('LOGIC', ['GATE', 'NOT', 'BUF', 'AND', 'NAND', 'OR', 'NOR', 'XOR', 'XNOR']),
            ('MEMORY', ['SR LATCH', 'NV LATCH', 'TOGGLE', 'DELAY', 'EXTENDER']),
            ('CHIPS', ['PIN']),
            ('OTHER', ['LABEL'])]
PAL_NICE = {'7SEG': '7-segment', 'GAS IN': 'Gas in', 'GAS OUT': 'Gas out', 'SR LATCH': 'SR latch',
            'NV LATCH': 'NV latch', 'PIN': 'Chip pin', 'GATE': 'Pass gate'}
S_ALIAS = {'BTN': 'BUTTON', 'SW': 'SWITCH', 'LED': 'LAMP', 'SEG': '7SEG', 'CLK': 'CLOCK'}
HELP2 = [('enter', 'compile / build'), ('drag from panel', 'add a part'), ('pin to pin', 'draw a wire'),
         ('drag background', 'box select'), ('ctrl+click', 'add to selection'), ('ctrl+c x v a', 'copy cut paste all'),
         ('del', 'delete'), ('g', 'make a chip'), ('u', 'open a chip'), ('ctrl+s', 'save chip (asks a name)'),
         ('drag chip to panel', 'save it as a chip'),
         ('wheel', 'zoom'), ('rmb drag', 'pan'), ('home', 'reset view'), ('esc', 'back to the menu'), ('rmb click', 'delete'),
         ('double-click', 'rename'), ('space / n', 'pause / step'), ('up / down', 'speed'),
         ('tab', 'kiwi utopia'), ('` (backtick)', 'script panel'),
         ('ctrl+enter', 'run script'), ('ctrl+f', 'search parts'), ('f5', 'check for update')]
S_HELP = [('on NAME', 'switch on'), ('off NAME', 'switch off'), ('toggle NAME', 'flip a switch'),
          ('press NAME', 'press a button'), ('wait 10', 'ticks (or 0.5s, 200ms)'),
          ('', ''), ('NAME', 'a label you gave a part'), ('', 'or KIND#n, like SWITCH#1'),
          ('# comment', 'NAMES tab lists them all'), ('', ''),
          ('one step per line, top to bottom,', ''), ('a wait pauses the macro.', '')]
RUN_KEYS = {pygame.K_SPACE, pygame.K_UP, pygame.K_DOWN, pygame.K_t,
            pygame.K_n, pygame.K_HOME, pygame.K_TAB, pygame.K_RETURN, pygame.K_KP_ENTER}
SEG_NAMES = 'abcdefg'
# kinds with an editable description in the body (double-click the empty space)
DESC_KINDS = set(GATES) | {'SOURCE', 'SWITCH', 'BUTTON', 'GATE', 'LAMP', 'SR LATCH', 'NV LATCH', 'TOGGLE'}
DEFAULT_DESC = {'AND': 'both high', 'OR': 'any high', 'NAND': 'not both', 'NOR': 'none high',
                'XOR': 'odd count', 'XNOR': 'even count', 'NOT': 'inverts', 'BUF': 'copies',
                'SOURCE': 'always on', 'LAMP': 'glows', 'GATE': 'EN opens it',
                'SR LATCH': 'S sets, R resets', 'NV LATCH': 'remembers', 'BUTTON': '1 pulse',
                'TOGGLE': 'flips each pulse'}
IND_KINDS = ('LAMP', 'DISPLAY', 'TOUCH', '7SEG')
SCOPE_LEN = 160


def cat_color(kind):
    if kind in ('SOURCE', 'SWITCH', 'BUTTON', 'CLOCK', 'GAS IN'):
        return HDR_INPUT
    if kind in ('LAMP', 'DISPLAY', 'TOUCH', '7SEG', 'GAS OUT', 'SCOPE'):
        return HDR_OUTPUT
    if kind in ('SR LATCH', 'NV LATCH'):
        return HDR_MEM
    if kind == 'LABEL':
        return TEXT_DIM
    if kind in ('CHIP', 'PIN') or kind.startswith('CHIP:'):
        return HDR_CHIP
    return HDR_LOGIC


def pin_name(p, i):
    kind = p.kind
    if kind == 'CHIP':
        return p.pnames[i]
    if kind == 'PIN':
        return 'PORT'
    if kind in NAMES:
        return NAMES[kind][i]
    pins = DEFS[kind]['pins']
    if pins[i][2] == 'out':
        return 'OUT'
    ins = [j for j, p in enumerate(pins) if p[2] == 'in']
    return 'IN' if len(ins) == 1 else 'AB'[ins.index(i)]


class Part:
    _n = 0

    def __init__(self, kind, gx=0, gy=0):
        Part._n += 1
        self.uid = Part._n
        self.kind = kind
        self.d = DEFS[kind]
        self.gx, self.gy = gx, gy
        self.out = 0            # gate/switch/button output
        self.on = False         # switch state
        self.drive = False      # gate is actually driving its output
        self.pulse = False      # button pressed, passes on next tick
        self.flash = 0.0        # button click visual
        self.glow = 0.0         # lamp/display lit timer
        self.seg_glow = [0.0] * 7   # 7seg lit timers
        self.rgb = None         # display / 7seg color, None = default
        self.label = None       # custom text, None = default
        self.pidx = 0 if kind in ('GAS IN', 'GAS OUT') else 4    # clock speed (index into PERIODS) / link id - 1
        self.counter = 0        # clock ticks since last flip
        self.label_on = None    # switch names, one per state
        self.label_off = None
        self.buf = None         # delay: the signals still on their way
        self.trace = None       # scope: the last few ticks of its input, oldest first
        self.inds = []          # chip: lamps/displays inside that it shows
        self.lw = self.rw = 0   # chip: widest pin names, left and right
        self.desc = None        # body text, None = default
        self.desc_on = None     # switch: one per state
        self.desc_off = None
        self.defn = None        # chip: the saved circuit
        self.inner = None       # chip: this copy's own parts
        self.inner_wires = None
        self.pinmap = None      # chip: the PIN part behind each chip pin
        self.pnames = None

    def rect(self):
        w = self.d['w'] * C
        if self.kind == 'LABEL':
            w = label_w(self.label if self.label is not None else 'LABEL') * C
        x, y = w2s(self.gx * C, self.gy * C)
        return pygame.Rect(round(x), round(y), round(w * ZOOM), round(self.d['h'] * C * ZOOM))

    def pin_world(self, i):
        dx, dy, _ = self.d['pins'][i]
        return ((self.gx + dx) * C, (self.gy + dy) * C)

    def exit_dir(self, i):
        # which way a wire should leave this pin
        dx, dy, _ = self.d['pins'][i]
        if dx == 0:
            return (-1, 0)
        if dx == self.d['w']:
            return (1, 0)
        return (0, -1) if dy == 0 else (0, 1)

    def pin_pos(self, i):
        dx, dy, _ = self.d['pins'][i]
        x, y = w2s((self.gx + dx) * C, (self.gy + dy) * C)
        return (round(x), round(y))


def wire_pts(a, b):
    if a[0] == b[0] or a[1] == b[1]:
        return [a, b]
    wx = s2w((a[0] + b[0]) / 2, 0)[0]
    mx = round(w2s(round(wx / C) * C, 0)[0])
    return [a, (mx, a[1]), (mx, b[1]), b]


def round_pts(pts):
    # orthogonal polyline with its corners rounded off
    if len(pts) < 3:
        return pts
    R = max(3.0, 7 * ZOOM)
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        a, b, c = pts[i - 1], pts[i], pts[i + 1]
        d1, d2 = math.hypot(b[0] - a[0], b[1] - a[1]), math.hypot(c[0] - b[0], c[1] - b[1])
        if d1 == 0 or d2 == 0 or abs((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])) < 1e-6:
            out.append(b)
            continue
        r = min(R, d1 / 2, d2 / 2)
        p1 = (b[0] + (a[0] - b[0]) * r / d1, b[1] + (a[1] - b[1]) * r / d1)
        p2 = (b[0] + (c[0] - b[0]) * r / d2, b[1] + (c[1] - b[1]) * r / d2)
        for t in (0, 0.25, 0.5, 0.75, 1.0):
            u = 1 - t
            out.append((u * u * p1[0] + 2 * u * t * b[0] + t * t * p2[0],
                        u * u * p1[1] + 2 * u * t * b[1] + t * t * p2[1]))
    out.append(pts[-1])
    return out


def draw_wire(surf, pts, color, w):
    pts = round_pts(pts)
    if len(pts) < 2:
        return
    pygame.draw.lines(surf, color, False, pts, w)
    if w > 2:
        r = w // 2
        for q in pts[1:-1]:
            pygame.draw.circle(surf, color, (int(q[0]), int(q[1])), r)


def poly_len(pts):
    return sum(abs(b[0] - a[0]) + abs(b[1] - a[1]) for a, b in zip(pts, pts[1:]))


def point_at(pts, d):
    # point d pixels along an orthogonal polyline
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        seg = abs(b[0] - a[0]) + abs(b[1] - a[1])
        if d <= seg or i == len(pts) - 2:
            t = 0 if seg == 0 else min(1.0, d / seg)
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        d -= seg
    return pts[-1]


def seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    t = 0 if l2 == 0 else max(0, min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / l2))
    cx, cy = ax + t * dx, ay + t * dy
    return ((p[0] - cx) ** 2 + (p[1] - cy) ** 2) ** 0.5


# ---------------------------------------------------------------- updater
def git_blob_sha(data):
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def safe_repo_path(path):
    parts = path.split('/')
    return all(p and p not in ('.', '..') and not p.startswith('.') for p in parts)


def ssl_context():
    # packaged builds can't always find the system certs: certifi first (bundled in the exe), then the usual spots
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass
    for f in ('/etc/ssl/certs/ca-certificates.crt', '/etc/pki/tls/certs/ca-bundle.crt',
              '/etc/ssl/cert.pem', '/etc/ca-certificates/extracted/tls-ca-bundle.pem'):
        if os.path.exists(f):
            try:
                return ssl.create_default_context(cafile=f)
            except (ssl.SSLError, OSError):
                pass
    return ssl.create_default_context()


def log_update(msg):
    try:
        os.makedirs(os.path.dirname(base_save_path()), exist_ok=True)
        with open(os.path.join(os.path.dirname(base_save_path()), 'update.log'), 'a') as f:
            f.write(time.strftime('%H:%M:%S ') + msg + '\n')
    except OSError:
        pass


def credits_ok():
    # the credit lives in a few places, and the compiled guard knows what it should say
    if guard is None:
        return True
    try:
        return guard.seal('a', AUTHOR) and guard.seal('b', _CR_B) and _CR_A.endswith(AUTHOR)
    except Exception:
        return False


def locked_screen(surf):
    surf.fill((12, 12, 18))
    f = font('sansb', 22)
    for i, t in enumerate(['this copy has been changed', 'it is not an official logic sandbox build',
                           'get the real one from ' + BRAND]):
        r = f.render(t, True, (230, 90, 90) if i == 0 else (200, 205, 220))
        surf.blit(r, r.get_rect(center=(surf.get_width() // 2, surf.get_height() // 2 - 30 + i * 34)))
    pygame.display.flip()


def news_path(ext):
    return os.path.join(os.path.dirname(base_save_path()), 'whatsnew.' + ext)


class Updater:
    # checks github on boot (and on F5) and installs whatever changed right away, then the next start says what was new
    def __init__(self, start=True, manual=False):
        self.state = 'off'      # off idle checking installing failed restart
        self.message = ''
        self.body = ''          # rest of the commit message
        self.image = None       # update.png bytes
        self.surf = None
        self.scaled = None
        self.sha = ''
        self.todo = []
        self.raw = {}           # files already downloaded by the fallback check
        self.note = ''          # one-line status for the toast
        self.manual = manual
        self.news = False       # show "what was updated" after a restart
        if os.path.exists(news_path('json')):
            try:
                with open(news_path('json'), encoding='utf-8') as f:
                    d = json.load(f)
                self.message, self.body = d.get('message', ''), d.get('body', '')
                try:
                    with open(news_path('png'), 'rb') as f:
                        self.image = f.read()
                except OSError:
                    pass
                self.news = True
            except Exception:
                self.close_news()
        if os.environ.get('LOGICSIM_TEST'):
            self.note = 'test build, no updates'
        elif GITHUB_REPO:
            self.state = 'checking'
            if start:
                threading.Thread(target=self._check, daemon=True).start()

    def modal(self):
        return self.news or self.state in ('installing', 'failed')

    def close_news(self):
        self.news = False
        self.surf = self.scaled = self.image = None
        for e in ('json', 'png'):
            try:
                os.remove(news_path(e))
            except OSError:
                pass

    def picture(self):
        # update.png as a surface (made on the main thread)
        if self.surf is None and self.image:
            try:
                self.surf = pygame.image.load(io.BytesIO(self.image)).convert_alpha()
            except Exception:
                self.image = None
        return self.surf

    def _get(self, url, raw=False, tries=2):
        err = None
        for _ in range(tries):
            req = urllib.request.Request(url, headers={
                'User-Agent': 'logicsim', 'Cache-Control': 'no-cache',
                'Accept': 'application/vnd.github.raw' if raw else 'application/vnd.github+json'})
            tok = github_token()
            if tok and ('api.github.com' in url or 'raw.githubusercontent.com' in url):
                req.add_header('Authorization', 'Bearer ' + tok)
            try:
                with urllib.request.urlopen(req, timeout=10, context=ssl_context()) as r:
                    return r.read()
            except Exception as e:
                err = e
                time.sleep(0.5)
        raise err

    def _write_version(self, sha):
        try:
            os.makedirs(os.path.dirname(version_path()), exist_ok=True)
            with open(version_path(), 'w') as f:
                f.write(sha)
        except OSError:
            pass

    def _check(self):
        try:
            self._check_api()
        except Exception as err:
            log_update(f'api check failed: {err!r}, trying raw file')
            try:
                self._check_raw()
            except Exception as err2:
                log_update(f'raw check failed: {err2!r}')
                self.note = f'update check failed ({type(err2).__name__}), f5 to retry'
                self.state = 'idle'
                return
        if self.manual and self.state == 'idle' and not self.note:
            self.note = 'up to date'

    def _check_api(self):
        api = f'https://api.github.com/repos/{GITHUB_REPO}'
        head = json.loads(self._get(f'{api}/commits/{GITHUB_BRANCH}'))
        sha = head['sha']
        try:
            with open(version_path()) as f:
                cur = f.read().strip()
        except OSError:
            cur = ''
        if cur == sha and read_local(REPO_MAIN) is not None:
            self.state = 'idle'
            return
        tree = json.loads(self._get(f"{api}/git/trees/{head['commit']['tree']['sha']}?recursive=1"))
        todo = []
        has_main = any(t['path'] == REPO_MAIN for t in tree['tree'])
        paths = {t['path'] for t in tree['tree']}
        for t in tree['tree']:
            path = t['path']
            ext = os.path.splitext(path)[1].lower()
            if t['type'] != 'blob' or ext not in SYNC_EXT or not safe_repo_path(path) \
                    or os.path.basename(path) in SKIP or path.startswith('tools/'):
                continue
            if has_main and path != REPO_MAIN and local_path(path) == MAIN_LOCAL:
                continue        # same file as current.py, current.py wins
            local = read_local(path)
            if local is not None and ext in TEXT_EXT:
                local = local.replace(b'\r\n', b'\n')
            if local is None or git_blob_sha(local) != t['sha']:
                todo.append(path)
        if not todo:
            self._write_version(sha)     # already matches, nothing to say
            self.state = 'idle'
            return
        # the commit message that goes with the game file (not the bot commit that signs it)
        full = head['commit']['message']
        try:
            last = json.loads(self._get(f'{api}/commits?path={REPO_MAIN}&sha={GITHUB_BRANCH}&per_page=1'))
            full = last[0]['commit']['message']
        except Exception:
            pass
        full = full.strip().replace('\r\n', '\n')
        msg, _, body = full.partition('\n')
        self.sha, self.message, self.body, self.todo = sha, msg.strip(), body.strip(), todo
        if CHECK_FILE in paths and CHECK_FILE not in todo:
            self.todo.append(CHECK_FILE)
        self._fetch_image(UPDATE_IMG in paths)
        self._install()

    def _check_raw(self):
        # api down or rate limited (60 checks an hour): just compare the main file straight from github
        base = f'https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/'
        data = self._get(base + f'{REPO_MAIN}?t={int(time.time())}', raw=True)
        local = read_local(REPO_MAIN)
        if local is not None and local.replace(b'\r\n', b'\n') == data.replace(b'\r\n', b'\n'):
            self.state = 'idle'
            return
        self.sha, self.message, self.body, self.todo = '', 'new version of the game', '', [REPO_MAIN, CHECK_FILE]
        self.raw = {REPO_MAIN: data}
        self._fetch_image(True)
        self._install()

    def _fetch_image(self, exists):
        if not exists:
            return
        try:
            self.image = self._fetch(UPDATE_IMG)
        except Exception as err:
            log_update(f'no update image: {err!r}')
            self.image = None

    def _fetch(self, path):
        if path in self.raw:
            return self.raw[path]
        q = urllib.parse.quote(path)
        try:
            if not self.sha:
                raise OSError('no commit yet')
            return self._get(f'https://api.github.com/repos/{GITHUB_REPO}/contents/{q}?ref={self.sha}', raw=True)
        except Exception as err:
            log_update(f'api download of {path} failed: {err!r}, trying raw')
            return self._get(f'https://raw.githubusercontent.com/{GITHUB_REPO}/{self.sha or GITHUB_BRANCH}/{q}', raw=True)

    def _install(self):
        self.state = 'installing'
        try:
            files = []
            for path in self.todo:
                try:
                    data = self._fetch(path)
                except Exception:
                    if path == CHECK_FILE:
                        continue        # no signature in the repo yet, handled below
                    raise
                if path.endswith('.py'):
                    compile(data, path, 'exec')      # don't install something that can't even parse
                files.append((path, data))
            main = dict(files).get(REPO_MAIN)
            if guard is not None and main is not None:
                # only games signed with the owner's key are installed
                chk = dict(files).get(CHECK_FILE)
                if chk is None:
                    try:
                        chk = self._fetch(CHECK_FILE)
                        files.append((CHECK_FILE, chk))
                    except Exception:
                        chk = None
                if chk is None or not guard.check_ok(main, chk.decode('utf-8', 'replace')):
                    log_update('update not signed (yet), skipped')
                    self.note = 'update is not signed yet, will try again next launch'
                    self.state = 'idle'
                    return
            for path, data in files:
                dst = local_path(path)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst + '.new', 'wb') as f:
                    f.write(data)
                os.replace(dst + '.new', dst)
                log_update(f'installed {path} -> {dst}')
            if self.sha:
                self._write_version(self.sha)
            else:
                try:
                    os.remove(version_path())   # unknown commit, let the next api check sort it out
                except OSError:
                    pass
            if main is not None:
                try:
                    os.makedirs(os.path.dirname(news_path('json')), exist_ok=True)
                    with open(news_path('json'), 'w', encoding='utf-8') as f:
                        json.dump(dict(message=self.message, body=self.body), f)
                    if self.image:
                        with open(news_path('png'), 'wb') as f:
                            f.write(self.image)
                    elif os.path.exists(news_path('png')):
                        os.remove(news_path('png'))
                except OSError:
                    pass
            self.state = 'restart'
        except Exception as err:
            log_update(f'install failed: {err!r}')
            self.message = f'{type(err).__name__}: {err}'[:80]
            self.state = 'failed'

    def dismiss(self):
        self.state = 'idle'


def wrap(font, text, width):
    lines, cur = [], ''
    for word in text.split():
        t = (cur + ' ' + word).strip()
        if font.size(t)[0] <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


# ---------------------------------------------------------------- script (macro) panel
S_CMDS = ('on', 'off', 'toggle', 'press', 'click', 'wait')
S_TOK = re.compile(r'(#.*|//.*)|("[^"]*")|(\b\d+(?:\.\d+)?(?:ms|s)?\b)|(\S+)|(\s+)')
S_EXAMPLES = [
    ('load', '# flip a switch, press a few buttons, one after another\non SWITCH#1\nwait 10\npress BUTTON#1\nwait 5\npress BUTTON#2\nwait 5\noff SWITCH#1\n'),
    ('blink', '# flip the first switch on and off\non SWITCH#1\nwait 20\noff SWITCH#1\nwait 20\non SWITCH#1\nwait 20\noff SWITCH#1\n'),
    ('seconds', '# waits can be in seconds too\ntoggle SWITCH#1\nwait 0.5s\ntoggle SWITCH#1\nwait 200ms\npress BUTTON#1\n'),
]


def s_tokens(s):
    # split a script line into words, "quoted names" stay in one piece
    out = []
    for m in re.finditer(r'"([^"]*)"|(\S+)', s):
        out.append(m.group(1) if m.group(1) is not None else m.group(2))
    return out


def s_strip(raw):
    # drop # and // comments (only where a word starts, so SWITCH#1 survives)
    q = False
    for i, ch in enumerate(raw):
        if ch == '"':
            q = not q
        elif not q and (ch == '#' or raw[i:i + 2] == '//') and (i == 0 or raw[i - 1] in ' \t'):
            return raw[:i]
    return raw


def s_dur(tok):
    # '10' ticks, '0.5s' seconds, '200ms' -> (number, unit)
    m = re.fullmatch(r'(\d+(?:\.\d+)?)(ms|s)?', tok.lower())
    if not m:
        raise ValueError(f'"{tok}" is not a time (try 10, 0.5s or 200ms)')
    return float(m.group(1)), (m.group(2) or 't')


def s_parse(text):
    # -> (program, {row: error}); a program is a list of on / off / toggle / press / wait steps
    prog, errs = [], {}
    for ln, raw in enumerate(text.split('\n')):
        s = s_strip(raw).strip()
        toks = s_tokens(s) if s else []
        if not toks:
            continue
        cmd, args = toks[0].lower(), toks[1:]
        if cmd not in S_CMDS:
            errs[ln] = f'unknown command "{toks[0]}" (on off toggle press wait)'
        elif cmd == 'wait':
            if len(args) != 1:
                errs[ln] = 'usage: wait 10   (ticks, or 0.5s, 200ms)'
                continue
            try:
                prog.append(dict(op='wait', dur=s_dur(args[0]), ln=ln))
            except ValueError as ex:
                errs[ln] = str(ex)
        elif not args:
            errs[ln] = f'usage: {cmd} NAME'
        else:
            prog.append(dict(op=cmd, names=args, ln=ln))
    return prog, errs


class Runner:
    # runs a script one sim tick at a time, so "wait 10" means ten ticks of the circuit
    def __init__(self, app):
        self.app = app
        self.active = False
        self.prog = []
        self.pc = 0
        self.wait = 0
        self.ticks = 0

    def log(self, text, kind='info'):
        self.app.log_add(f't{self.ticks} · {text}', kind)

    def start(self, text):
        app = self.app
        prog, errs = s_parse(text)
        ed = app.ed
        ed.err = dict(errs)
        for ins in prog:
            for nm in ins.get('names', ()):
                ps = app.find_parts(nm)
                if not ps:
                    ed.err[ins['ln']] = f'no part named "{nm}"'
                elif ins['op'] in ('on', 'off', 'toggle') and any(p.kind != 'SWITCH' for p in ps):
                    ed.err[ins['ln']] = f'"{nm}" is not a switch'
                elif ins['op'] in ('press', 'click') and any(p.kind not in ('BUTTON', 'TOUCH', 'SWITCH') for p in ps):
                    ed.err[ins['ln']] = f'"{nm}" is not a button'
        if ed.err:
            for ln in sorted(ed.err):
                app.log_add(f'line {ln + 1}: {ed.err[ln]}', 'err')
            app.say('fix the script first (see the log)')
            return False
        if not prog:
            app.log_add('nothing to run', 'err')
            return False
        self.prog, self.pc, self.wait, self.ticks = prog, 0, 0, 0
        self.active = True
        app.log_add('script started', 'info')
        return True

    def stop(self, why='stopped', kind='info'):
        if self.active:
            self.app.log_add(f't{self.ticks} · {why}', kind)
        self.active = False
        self.app.ed.run_row = -1

    def ticks_of(self, dur):
        v, u = dur
        if u == 's':
            v *= self.app.rate
        elif u == 'ms':
            v *= self.app.rate / 1000.0
        return max(1, int(round(v)))

    def before_tick(self):
        if not self.active:
            return
        app = self.app
        self.ticks += 1
        if self.wait > 0:
            self.wait -= 1
            if self.wait > 0:
                return
        while self.pc < len(self.prog):
            ins = self.prog[self.pc]
            self.pc += 1
            app.ed.run_row = ins['ln']
            op = ins['op']
            if op == 'wait':
                self.wait = self.ticks_of(ins['dur'])
                return
            for nm in ins['names']:
                for p in app.find_parts(nm):
                    if op == 'on':
                        p.on = True
                    elif op == 'off':
                        p.on = False
                    elif op == 'toggle' and p.kind == 'SWITCH':
                        p.on = not p.on
                    else:
                        app.run_click(p)
            self.log(f'{op} {" ".join(ins["names"])}', 'ok')
        self.stop('done', 'ok')


class Editor:
    # small multi-line text box for the script panel
    LH = 18

    def __init__(self):
        self.lines = ['']
        self.cx = self.cy = 0
        self.anchor = None
        self.scroll = 0
        self.focus = False
        self.undo, self.redo = [], []
        self.last_edit = 0
        self.last_kind = ''
        self.err = {}
        self.run_row = -1
        self.clip = ''
        self.font = None
        self.gutter = 40

    def text(self):
        return '\n'.join(self.lines)

    def set_text(self, t):
        self.lines = str(t).replace('\r', '').split('\n') or ['']
        self.cx = self.cy = 0
        self.anchor = None
        self.scroll = 0
        self.undo, self.redo = [], []
        self.err = {}

    # -- selection / editing helpers
    def sel_range(self):
        if self.anchor is None or self.anchor == (self.cx, self.cy):
            return None
        a, b = self.anchor, (self.cx, self.cy)
        if (a[1], a[0]) > (b[1], b[0]):
            a, b = b, a
        return a, b

    def selected(self):
        r = self.sel_range()
        if not r:
            return ''
        (x0, y0), (x1, y1) = r
        if y0 == y1:
            return self.lines[y0][x0:x1]
        return '\n'.join([self.lines[y0][x0:]] + self.lines[y0 + 1:y1] + [self.lines[y1][:x1]])

    def snap(self, kind):
        now = pygame.time.get_ticks()
        if kind != self.last_kind or now - self.last_edit > 700:
            self.undo.append((list(self.lines), self.cx, self.cy))
            del self.undo[:-200]
        self.redo.clear()
        self.last_kind, self.last_edit = kind, now

    def del_sel(self):
        r = self.sel_range()
        if not r:
            return False
        (x0, y0), (x1, y1) = r
        self.lines[y0:y1 + 1] = [self.lines[y0][:x0] + self.lines[y1][x1:]]
        self.cx, self.cy = x0, y0
        self.anchor = None
        return True

    def insert(self, s):
        self.del_sel()
        parts = s.replace('\r', '').split('\n')
        line = self.lines[self.cy]
        head, tail = line[:self.cx], line[self.cx:]
        if len(parts) == 1:
            self.lines[self.cy] = head + parts[0] + tail
            self.cx += len(parts[0])
        else:
            self.lines[self.cy:self.cy + 1] = [head + parts[0]] + parts[1:-1] + [parts[-1] + tail]
            self.cy += len(parts) - 1
            self.cx = len(parts[-1])
        self.anchor = None

    def move(self, dx, dy, shift):
        if shift and self.anchor is None:
            self.anchor = (self.cx, self.cy)
        elif not shift:
            self.anchor = None
        self.cy = max(0, min(len(self.lines) - 1, self.cy + dy))
        self.cx = max(0, min(len(self.lines[self.cy]), self.cx))
        if dx:
            self.cx += dx
            if self.cx < 0:
                if self.cy > 0:
                    self.cy -= 1
                    self.cx = len(self.lines[self.cy])
                else:
                    self.cx = 0
            elif self.cx > len(self.lines[self.cy]):
                if self.cy < len(self.lines) - 1:
                    self.cy += 1
                    self.cx = 0
                else:
                    self.cx = len(self.lines[self.cy])

    def get_clip(self):
        try:
            if pygame.scrap.get_init():
                t = pygame.scrap.get_text()
                if t:
                    return t
        except Exception:
            pass
        return self.clip

    def put_clip(self, t):
        self.clip = t
        try:
            if not pygame.scrap.get_init():
                pygame.scrap.init()
            pygame.scrap.put_text(t)
        except Exception:
            pass

    def key(self, e):
        k, mod = e.key, e.mod
        ctrl, shift = bool(mod & pygame.KMOD_CTRL), bool(mod & pygame.KMOD_SHIFT)
        if ctrl:
            if k == pygame.K_a:
                self.anchor = (0, 0)
                self.cy = len(self.lines) - 1
                self.cx = len(self.lines[self.cy])
            elif k == pygame.K_c:
                if self.selected():
                    self.put_clip(self.selected())
            elif k == pygame.K_x:
                if self.selected():
                    self.put_clip(self.selected())
                    self.snap('cut')
                    self.del_sel()
            elif k == pygame.K_v:
                t = self.get_clip()
                if t:
                    self.snap('paste')
                    self.insert(t)
            elif k == pygame.K_z:
                if self.undo:
                    self.redo.append((list(self.lines), self.cx, self.cy))
                    self.lines, self.cx, self.cy = self.undo.pop()
                    self.anchor = None
            elif k == pygame.K_y:
                if self.redo:
                    self.undo.append((list(self.lines), self.cx, self.cy))
                    self.lines, self.cx, self.cy = self.redo.pop()
                    self.anchor = None
            elif k in (pygame.K_LEFT, pygame.K_RIGHT):
                if shift and self.anchor is None:
                    self.anchor = (self.cx, self.cy)
                elif not shift:
                    self.anchor = None
                line = self.lines[self.cy]
                if k == pygame.K_LEFT:
                    i = self.cx
                    while i > 0 and line[i - 1] == ' ':
                        i -= 1
                    while i > 0 and line[i - 1] != ' ':
                        i -= 1
                    self.cx = i
                else:
                    i = self.cx
                    while i < len(line) and line[i] == ' ':
                        i += 1
                    while i < len(line) and line[i] != ' ':
                        i += 1
                    self.cx = i
            return
        if k == pygame.K_LEFT:
            if self.sel_range() and not shift:
                a, b = self.sel_range()
                self.cx, self.cy = a
                self.anchor = None
            else:
                self.move(-1, 0, shift)
        elif k == pygame.K_RIGHT:
            if self.sel_range() and not shift:
                a, b = self.sel_range()
                self.cx, self.cy = b
                self.anchor = None
            else:
                self.move(1, 0, shift)
        elif k == pygame.K_UP:
            self.move(0, -1, shift)
        elif k == pygame.K_DOWN:
            self.move(0, 1, shift)
        elif k == pygame.K_HOME:
            self.move(-len(self.lines[self.cy]), 0, shift)
        elif k == pygame.K_END:
            self.move(len(self.lines[self.cy]), 0, shift)
        elif k == pygame.K_PAGEUP:
            self.move(0, -10, shift)
        elif k == pygame.K_PAGEDOWN:
            self.move(0, 10, shift)
        elif k in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.snap('enter')
            self.del_sel()
            line = self.lines[self.cy]
            ind = len(line) - len(line.lstrip(' '))
            word = line.strip().split(' ')[0].lower() if line.strip() else ''
            if word in ('repeat', 'forever', 'if', 'else'):
                ind += 2
            self.insert('\n' + ' ' * ind)
        elif k == pygame.K_BACKSPACE:
            self.snap('del')
            if not self.del_sel():
                if self.cx > 0:
                    line = self.lines[self.cy]
                    n = 1
                    if line[:self.cx].strip() == '' and self.cx >= 2:
                        n = 2 if self.cx % 2 == 0 else 1
                    self.lines[self.cy] = line[:self.cx - n] + line[self.cx:]
                    self.cx -= n
                elif self.cy > 0:
                    prev = self.lines[self.cy - 1]
                    self.lines[self.cy - 1] = prev + self.lines[self.cy]
                    del self.lines[self.cy]
                    self.cy -= 1
                    self.cx = len(prev)
        elif k == pygame.K_DELETE:
            self.snap('del')
            if not self.del_sel():
                line = self.lines[self.cy]
                if self.cx < len(line):
                    self.lines[self.cy] = line[:self.cx] + line[self.cx + 1:]
                elif self.cy < len(self.lines) - 1:
                    self.lines[self.cy] = line + self.lines[self.cy + 1]
                    del self.lines[self.cy + 1]
        elif k == pygame.K_TAB:
            self.snap('tab')
            self.insert('  ')
        elif e.unicode and e.unicode.isprintable():
            self.snap('type')
            self.insert(e.unicode)

    # -- mouse
    def pos_at(self, pos, rect):
        row = max(0, min(len(self.lines) - 1, self.scroll + (pos[1] - rect.y - 4) // self.LH))
        x = pos[0] - rect.x - self.gutter - 6
        line = self.lines[row]
        col = 0
        for i in range(len(line) + 1):
            if self.font.size(line[:i])[0] > x + 3:
                break
            col = i
        return col, row

    def click(self, pos, rect, shift=False):
        self.focus = True
        col, row = self.pos_at(pos, rect)
        if shift and self.anchor is None:
            self.anchor = (self.cx, self.cy)
        elif not shift:
            self.anchor = (col, row)
        self.cx, self.cy = col, row

    def drag(self, pos, rect):
        self.cx, self.cy = self.pos_at(pos, rect)

    def wheel(self, dy, rect):
        vis = max(1, (rect.h - 8) // self.LH)
        self.scroll = max(0, min(max(0, len(self.lines) - vis), self.scroll - dy * 3))

    def draw(self, surf, rect, col):
        # col: dict of colors
        f = self.font
        vis = max(1, (rect.h - 8) // self.LH)
        if self.cy < self.scroll:
            self.scroll = self.cy
        elif self.cy >= self.scroll + vis:
            self.scroll = self.cy - vis + 1
        self.scroll = max(0, min(max(0, len(self.lines) - vis), self.scroll))
        rrect(surf, col['bg'], rect, border_radius=3)
        old = surf.get_clip()
        surf.set_clip(rect.inflate(-2, -2).clip(old))
        gx = rect.x + self.gutter
        rrect(surf, col['gut'], (rect.x, rect.y, self.gutter, rect.h), border_radius=3)
        sel = self.sel_range()
        for r in range(self.scroll, min(len(self.lines), self.scroll + vis + 1)):
            y = rect.y + 4 + (r - self.scroll) * self.LH
            line = self.lines[r]
            if r == self.run_row:
                rrect(surf, col['run'], (rect.x + 2, y - 1, rect.w - 4, self.LH), border_radius=4)
            elif r in self.err:
                rrect(surf, col['errbg'], (rect.x + 2, y - 1, rect.w - 4, self.LH), border_radius=4)
            elif r == self.cy and self.focus and not sel:
                rrect(surf, col['cur'], (gx, y - 1, rect.w - self.gutter - 2, self.LH), border_radius=4)
            if sel:
                (x0, y0), (x1, y1) = sel
                if y0 <= r <= y1:
                    a = x0 if r == y0 else 0
                    b = x1 if r == y1 else len(line) + 1
                    xa = gx + 6 + f.size(line[:a])[0]
                    xb = gx + 6 + f.size(line[:b])[0] + (4 if b > len(line) else 0)
                    pygame.draw.rect(surf, col['sel'], (xa, y - 1, max(3, xb - xa), self.LH))
            num = f.render(str(r + 1), True, col['err'] if r in self.err else col['dim'])
            surf.blit(num, (rect.x + self.gutter - 8 - num.get_width(), y + (self.LH - num.get_height()) // 2 - 1))
            first = True
            for m in S_TOK.finditer(line):
                t = m.group(0)
                if m.group(5):
                    continue
                if m.group(1):
                    c = col['cmt']
                elif first:
                    c = col['cmd'] if t.lower() in S_CMDS else col['err']
                    first = False
                elif m.group(2):
                    c = col['str']
                elif m.group(3):
                    c = col['num']
                elif t.lower() in ('on', 'off'):
                    c = col['kw']
                else:
                    c = col['name']
                img = f.render(t, True, c)
                surf.blit(img, (gx + 6 + f.size(line[:m.start()])[0], y + (self.LH - img.get_height()) // 2 - 1))
            if r in self.err:
                pygame.draw.circle(surf, col['err'], (rect.x + 7, y + self.LH // 2 - 1), 3)
        if self.focus and (pygame.time.get_ticks() // 500) % 2 == 0:
            y = rect.y + 4 + (self.cy - self.scroll) * self.LH
            x = gx + 6 + f.size(self.lines[self.cy][:self.cx])[0]
            pygame.draw.line(surf, col['caret'], (x, y), (x, y + self.LH - 3), 2)
        surf.set_clip(old)
        if len(self.lines) > vis:
            th = max(18, int(rect.h * vis / len(self.lines)))
            ty = rect.y + int((rect.h - th) * self.scroll / max(1, len(self.lines) - vis))
            rrect(surf, col['dim'], (rect.right - 5, ty, 3, th), border_radius=2)


# ---------------------------------------------------------------- compiled circuit
_TBL = None


def _gate_table():
    # rows: AND OR NAND NOR XOR XNOR NOT BUF, columns: a*2+b
    return np.array([[0, 0, 0, 1], [0, 1, 1, 1], [1, 1, 1, 0], [1, 0, 0, 0],
                     [0, 1, 1, 0], [1, 0, 0, 1], [1, 1, 0, 0], [0, 0, 1, 1]], np.int8)


GATE_CODE = {'AND': 0, 'OR': 1, 'NAND': 2, 'NOR': 3, 'XOR': 4, 'XNOR': 5, 'NOT': 6, 'BUF': 7}


class Compiled:
    # the whole circuit as flat numpy arrays, one vectorised pass per tick
    def __init__(self, app):
        global _TBL
        if _TBL is None:
            _TBL = _gate_table()
        if app.topo_key != app.topo_sig():
            app.build_topo()
        self.app = app
        parts = self.parts = list(app.sim_parts)
        P = len(parts)
        gid = app.gid

        def nid(p, i):
            return gid[(p.uid, i)]

        kinds = [p.kind for p in parts]

        def of(*ks):
            return [i for i, k in enumerate(kinds) if k in ks]

        def arr(x, dt=np.int64):
            return np.array(x, dt)

        self.out = np.zeros(P, np.int8)
        self.drive = np.ones(P, bool)
        self.cnt = np.zeros(P, np.int32)
        for i, p in enumerate(parts):
            self.out[i] = 1 if p.kind == 'SOURCE' else int(p.out)
            self.cnt[i] = p.counter
            if p.kind == 'GATE':
                self.drive[i] = p.drive
        dp, dn = [], []
        for i, p in enumerate(parts):
            for j, (_, _, role) in enumerate(p.d['pins']):
                if role == 'out':
                    dp.append(i)
                    dn.append(nid(p, j))
        self.dp, self.dn = arr(dp), arr(dn)
        self.N = max(1, app.ngroups)
        ein = app.edges_in
        es = [s_ for d_, ss in ein.items() for s_ in ss]
        ed = [d_ for d_, ss in ein.items() for _ in ss]
        self.es, self.ed = arr(es), arr(ed)
        self.rt = arr([t for t, _ in app.relays])
        self.rs = arr([r for _, r in app.relays])
        self.rdepth = app.relay_depth
        # gates
        self.ci = arr(of(*GATES))
        self.ctype = arr([GATE_CODE[kinds[i]] for i in self.ci])
        self.ca = arr([nid(parts[i], 0) for i in self.ci])
        self.cb = arr([nid(parts[i], 1) if len(parts[i].d['pins']) > 2 else nid(parts[i], 0) for i in self.ci])
        self.gi = arr(of('GATE'))
        self.gst = arr([nid(parts[i], 0) for i in self.gi])
        self.gen = arr([nid(parts[i], 2) for i in self.gi])
        # inputs
        self.si = arr(of('SWITCH'))
        self.s_net = arr([nid(parts[i], 0) for i in self.si])
        self.bi = arr(of('BUTTON'))
        self.b_net = arr([nid(parts[i], 0) for i in self.bi])
        self.ti = arr(of('TOUCH'))
        self.ki = arr(of('CLOCK'))
        self.kper = arr([PERIODS[parts[i].pidx] for i in self.ki])
        # delay as a ring buffer
        self.di = arr(of('DELAY'))
        self.d_net = arr([nid(parts[i], 0) for i in self.di])
        self.d_n = arr([DPER[parts[i].pidx] - 1 for i in self.di])
        self.d_rows = np.flatnonzero(self.d_n > 0)
        mx = int(self.d_n.max()) if self.di.size and self.d_n.max() > 0 else 1
        self.d_buf = np.zeros((len(self.di), mx), np.int8)
        self.d_ptr = np.zeros(len(self.di), np.int64)
        for r, i in enumerate(self.di):
            p = parts[i]
            n = int(self.d_n[r])
            if n > 0 and p.buf is not None and len(p.buf) == n:
                self.d_buf[r, :n] = list(p.buf)
        self.ei = arr(of('EXTENDER'))
        self.e_net = arr([nid(parts[i], 0) for i in self.ei])
        self.e_len = arr([DPER[parts[i].pidx] - 1 for i in self.ei], np.int32)
        self.tgi = arr(of('TOGGLE'))
        self.tg_net = arr([nid(parts[i], 0) for i in self.tgi])
        self.li = arr(of('SR LATCH', 'NV LATCH'))
        self.l_s = arr([nid(parts[i], 0) for i in self.li])
        self.l_r = arr([nid(parts[i], 1) for i in self.li])
        self.xi = arr(of('GAS IN'))
        self.x_id = arr([parts[i].pidx + 1 for i in self.xi])
        self.oi = arr(of('GAS OUT'))
        self.o_net = arr([nid(parts[i], 0) for i in self.oi])
        self.o_id = arr([parts[i].pidx + 1 for i in self.oi])
        self.go_last = np.zeros(len(self.oi), bool)
        # things that light up
        self.sci = arr(of('SCOPE'))
        self.sc_net = arr([nid(parts[i], 0) for i in self.sci])
        self.sc_hist = np.zeros((len(self.sci), SCOPE_LEN), np.int8)
        for r, i in enumerate(self.sci):
            if parts[i].trace is not None:
                t_ = np.asarray(parts[i].trace, np.int8)[-SCOPE_LEN:]
                self.sc_hist[r, SCOPE_LEN - len(t_):] = t_
        self.sc_ptr = 0
        self.mi = arr(of('LAMP'))
        self.m_net = arr([nid(parts[i], 0) for i in self.mi])
        self.m_lit = np.zeros(len(self.mi), bool)
        self.pi = arr(of('DISPLAY', 'TOUCH'))
        self.p_nets = arr([[nid(parts[i], j) for j in range(3)] for i in self.pi]).reshape(-1, 3)
        self.p_lit = np.zeros((len(self.pi), 3), bool)
        self.zi = arr(of('7SEG'))
        self.z_seg = arr([[nid(parts[i], j) for j in range(7)] for i in self.zi]).reshape(-1, 7)
        self.z_col = arr([[nid(parts[i], j) for j in (7, 8, 9)] for i in self.zi]).reshape(-1, 3)
        self.z_slit = np.zeros((len(self.zi), 7), bool)
        self.z_clit = np.zeros((len(self.zi), 3), bool)
        self.sw_on = np.zeros(len(self.si), bool)
        self.b_pulse = np.zeros(len(self.bi), bool)
        self.t_pulse = np.zeros(len(self.ti), bool)
        self.tx = np.zeros(17, np.int8)
        self.last_out = self.out.copy()
        self.last_drive = self.drive.copy()
        self.nparts = P

    def nets(self):
        val = self.out[self.dp]
        act = self.drive[self.dp]
        N = self.N
        bh = np.bincount(self.dn[act & (val == 1)], minlength=N) > 0
        bl = np.bincount(self.dn[act & (val == 0)], minlength=N) > 0
        hi, lo = bh, bl & ~bh
        es, ed = self.es, self.ed

        def pull(hi, lo):
            ih = np.bincount(ed[hi[es]], minlength=N) > 0
            il = np.bincount(ed[lo[es]], minlength=N) > 0
            return hi | ih, lo | (il & ~ih)

        for _ in range(self.rdepth):
            hi, lo = pull(hi, lo)
            rh = np.bincount(self.rt[hi[self.rs]], minlength=N) > 0
            rl = np.bincount(self.rt[lo[self.rs]], minlength=N) > 0
            hi = bh | rh
            lo = (bl | rl) & ~hi
        return pull(hi, lo) if es.size else (hi, lo)

    def settle(self):
        # instant logic: gates resolve completely inside the tick
        out, drive = self.out, self.drive
        for _ in range(64):
            hi, lo = self.nets()
            h8 = hi.view(np.int8)
            ch = False
            if self.ci.size:
                new = _TBL[self.ctype, h8[self.ca] * 2 + h8[self.cb]]
                if (new != out[self.ci]).any():
                    out[self.ci] = new
                    ch = True
            if self.gi.size:
                st1 = hi[self.gst]
                dr = hi[self.gen] & (st1 | lo[self.gst])
                v = st1.astype(np.int8)
                if (dr != drive[self.gi]).any() or (v != out[self.gi]).any():
                    drive[self.gi] = dr
                    out[self.gi] = v
                    ch = True
            if not ch:
                return hi, lo
        return self.nets()

    def tick(self):
        app = self.app
        hi, lo = self.settle() if app.instant else self.nets()
        out, cnt, drive = self.out, self.cnt, self.drive
        h8 = hi.view(np.int8)
        if self.ci.size:
            out[self.ci] = _TBL[self.ctype, h8[self.ca] * 2 + h8[self.cb]]
        if self.gi.size:
            st1 = hi[self.gst]
            drive[self.gi] = hi[self.gen] & (st1 | lo[self.gst])
            out[self.gi] = st1
        if self.si.size:
            out[self.si] = hi[self.s_net] & self.sw_on
        if self.bi.size:
            out[self.bi] = hi[self.b_net] & self.b_pulse
        if self.ti.size:
            out[self.ti] = self.t_pulse
        if self.ki.size:
            cnt[self.ki] += 1
            m = self.ki[cnt[self.ki] >= self.kper]
            cnt[m] = 0
            out[m] = 1 - out[m]
        if self.di.size:
            v = hi[self.d_net].astype(np.int8)
            res = v.copy()
            r = self.d_rows
            if r.size:
                pt = self.d_ptr[r]
                res[r] = self.d_buf[r, pt]
                self.d_buf[r, pt] = v[r]
                self.d_ptr[r] = (pt + 1) % self.d_n[r]
            out[self.di] = res
        if self.ei.size:
            h = hi[self.e_net]
            c = cnt[self.ei]
            out[self.ei] = h | (c > 0)
            cnt[self.ei] = np.where(h, self.e_len, np.maximum(c - 1, 0))
        if self.tgi.size:
            v = hi[self.tg_net].astype(np.int8)
            c, o = cnt[self.tgi], out[self.tgi]
            out[self.tgi] = np.where((v == 1) & (c == 0), 1 - o, o)
            cnt[self.tgi] = v
        if self.li.size:
            out[self.li] = np.where(hi[self.l_r], 0, np.where(hi[self.l_s], 1, out[self.li]))
        if self.xi.size:
            out[self.xi] = self.tx[self.x_id]
        if self.oi.size:
            self.go_last = hi[self.o_net]
        if self.sci.size:
            self.sc_hist[:, self.sc_ptr] = hi[self.sc_net]
            self.sc_ptr = (self.sc_ptr + 1) % SCOPE_LEN
        if self.mi.size:
            self.m_lit |= hi[self.m_net]
        if self.pi.size:
            self.p_lit |= hi[self.p_nets]
        if self.zi.size:
            self.z_slit |= hi[self.z_seg]
            self.z_clit |= hi[self.z_col]
        self.b_pulse[:] = False
        self.t_pulse[:] = False

    def run(self, n):
        if n <= 0:
            return
        parts = self.parts
        for r, i in enumerate(self.si):
            self.sw_on[r] = parts[i].on
        for r, i in enumerate(self.bi):
            self.b_pulse[r] = parts[i].pulse
        for r, i in enumerate(self.ti):
            self.t_pulse[r] = parts[i].pulse
        if self.xi.size:
            self.tx[:] = [GAS_TX.get(i, 0) for i in range(17)]
        for _ in range(n):
            self.tick()
        self.sync()

    def sync(self):
        app, parts, out, drive = self.app, self.parts, self.out, self.drive
        for i in np.flatnonzero((out != self.last_out) | (drive != self.last_drive)):
            p = parts[i]
            if p.kind == 'SOURCE':
                continue
            p.out = int(out[i])
            if p.kind == 'GATE':
                p.drive = bool(drive[i])
            elif p.kind == 'NV LATCH':
                app.dirty = True
        self.last_out[:] = out
        self.last_drive[:] = drive
        for i in self.bi:
            parts[i].pulse = False
        for i in self.ti:
            parts[i].pulse = False
        for r, i in enumerate(self.sci):
            parts[i].trace = np.roll(self.sc_hist[r], -self.sc_ptr)
        for r in np.flatnonzero(self.m_lit):
            parts[self.mi[r]].glow = GLOW
        self.m_lit[:] = False
        for r in np.flatnonzero(self.p_lit.any(axis=1)):
            p = parts[self.pi[r]]
            p.rgb = tuple(255 if x else 0 for x in self.p_lit[r])
            p.glow = GLOW
        self.p_lit[:] = False
        for r in range(len(self.zi)):
            p = parts[self.zi[r]]
            col = tuple(255 if x else 0 for x in self.z_clit[r])
            p.rgb = col if any(col) else None
            for j in np.flatnonzero(self.z_slit[r]):
                p.seg_glow[j] = GLOW
        self.z_slit[:] = False
        self.z_clit[:] = False
        if self.oi.size or GAS_RX:
            GAS_RX.clear()
            GAS_RX.update({int(i): 1 for i in self.o_id[self.go_last]})

    def stop(self):
        # hand the state back to the parts (so build mode and saves see it)
        parts = self.parts
        for i, p in enumerate(parts):
            if p.kind != 'SOURCE':
                p.out = int(self.out[i])
            if p.kind == 'GATE':
                p.drive = bool(self.drive[i])
            if p.kind in ('CLOCK', 'EXTENDER', 'TOGGLE'):
                p.counter = int(self.cnt[i])
            if p.kind in ('BUTTON', 'TOUCH'):
                p.pulse = False
        for r, i in enumerate(self.sci):
            parts[i].trace = np.roll(self.sc_hist[r], -self.sc_ptr)
        for r, i in enumerate(self.di):
            n = int(self.d_n[r])
            if n > 0:
                pt = int(self.d_ptr[r])
                parts[i].buf = deque(int(self.d_buf[r, (pt + k) % n]) for k in range(n))


# ---------------------------------------------------------------- app
class App:
    def __init__(self):
        self.gas_opts = dict(vol=0.7, mute=0, smoke=1, gpu=0, big=0, outline=0)      # kiwi utopia settings
        self.parts = []
        self.wires = []     # (partA, pinA, partB, pinB)
        self.drag = None
        self.paused = False
        self.rate = 500     # ticks per second
        self.acc = 0.0
        self.anim = 0.0
        self.dirty = False
        self.last_save = 0.0
        self.path = save_path()
        self.font = font('monob', 16)
        self.small = font('mono', 13)
        self.tiny = font('monob', 11)
        self.descf = font('mono', 11)
        self.ui = font('sansm', 13)
        self.ui_b = font('sansb', 13)
        self.ui_s = font('sans', 12)
        self.ui_h = font('sansb', 16)
        self.edf = font('mono', 13)
        self.edit_field = 'title'
        global FONT
        FONT = self.font
        self.instant = True     # gates always settle inside one tick (no race glitches)
        self.running = False    # False = build mode (frozen, editable), True = compiled and running
        self.cmp = None
        self.updater = None
        self.modal_img = None
        self.editing = None     # part being renamed
        self.namebox = None     # chip name prompt: dict(part, text, fresh)
        self.edit_on = False
        self.edit_text = ''
        self.edit_fresh = False
        self.last_click = (None, 0)
        self.sel = set()        # selected parts
        self.clip = None        # copied parts + the wires between them
        self.pal_scroll = 0
        self.search, self.search_focus, self.cat_open, self.icons = '', False, {}, {}
        self.dock_open, self.dock_h, self.dock_tab, self.dock_drag = False, 260, 'SCRIPT', None
        self.ed = Editor()
        self.ed.font = self.edf
        self.ed.set_text('# macro: on / off / toggle / press / wait\n# example:  on SWITCH#1   then   wait 10   then   press BUTTON#1\n# ctrl+enter runs it, the ? button lists the commands\n')
        self.runner = Runner(self)
        self.script_log, self.log_scroll, self.names_scroll, self.ex_i = [], 0, 0, 0
        self.help_open = False
        self.topo_key = None    # cached net layout, rebuilt when parts/wires change
        self.root = {}
        self.out_pins = []
        self.grid_cache = None
        self.gid = {}
        self.wsrc = []
        self.obs_ver = None     # wire routes are redone when parts move
        self.blocked = None
        self.routes = {}
        self.occ = None         # cells used by routed wires, so new wires lay next to them
        self.occ_key = None
        self.occ_ver = 0
        self.route_budget = 12
        self.tint_cache = {}
        self.sim_parts = []     # every real part, chip insides included
        self.chip_defs = {}     # chips saved as files, name -> circuit
        self.toast = ('', 0.0)
        self.mode = 'circuit'   # or 'gas'
        self.view_moved = False

    # ------------------------------------------------------------ sim
    def topo_sig(self):
        return (id(self.parts), len(self.parts), id(self.wires), len(self.wires))

    @staticmethod
    def k(p, i):
        # net key of a pin; a chip's pin is really the PIN part inside it
        if p.kind == 'CHIP':
            return (p.pinmap[i].uid, 0)
        return (p.uid, i)

    @staticmethod
    def flatten(p, parts, wires):
        if p.kind == 'CHIP':
            for q in p.inner:
                App.flatten(q, parts, wires)
            wires.extend(p.inner_wires)
        else:
            parts.append(p)

    def end_info(self, p, i):
        # (key, role) of a wire end. A chip pin seen from outside, or the PIN part seen from
        # inside, are the two faces of the same relay.
        if p.kind == 'CHIP':
            q = p.pinmap[i]
            return (q.uid, 'o'), ('out' if q.on else 'in')
        if p.kind == 'PIN':
            return (p.uid, 'i'), ('in' if p.on else 'out')
        return (p.uid, i), p.d['pins'][i][2]

    def build_topo(self):
        parent = {}
        sim, all_wires = [], list(self.wires)
        for p in self.parts:
            self.flatten(p, sim, all_wires)
        self.sim_parts = sim
        for p in sim:
            for i in range(len(p.d['pins'])):
                k = (p.uid, i)
                parent[k] = k

        def find(a):
            parent.setdefault(a, a)
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for pa, ia, pb, ib in all_wires:
            ra, rb = find(self.k(pa, ia)), find(self.k(pb, ib))
            if ra != rb:
                parent[ra] = rb
        self.root = {k: find(k) for k in list(parent)}       # plain connectivity, for routing

        # directed model: outputs only ever push into inputs
        par, role = {}, {}

        def f2(a):
            par.setdefault(a, a)
            while par[a] != a:
                par[a] = par[par[a]]
                a = par[a]
            return a

        def reg(key, r):
            role[key] = r
            f2(key)

        for p in sim:
            if p.kind == 'PIN':
                reg((p.uid, 'i'), 'in' if p.on else 'out')
                reg((p.uid, 'o'), 'out' if p.on else 'in')
            else:
                for i, (_, _, r) in enumerate(p.d['pins']):
                    reg((p.uid, i), r)
        edges = []
        for pa, ia, pb, ib in all_wires:
            (ka, ra), (kb, rb) = self.end_info(pa, ia), self.end_info(pb, ib)
            reg(ka, ra)
            reg(kb, rb)
            if ra == rb:
                x, y = f2(ka), f2(kb)
                if x != y:
                    par[x] = y
            elif ra == 'out':
                edges.append((ka, kb))
            else:
                edges.append((kb, ka))
        ids = {}

        def gid(key):
            r = f2(key)
            g = ids.get(r)
            if g is None:
                g = ids[r] = len(ids)
            return g

        for key in list(role):
            gid(key)
        self.ngroups = len(ids)
        self.gid = {}
        for p in sim:
            if p.kind == 'PIN':
                self.gid[(p.uid, 0)] = gid((p.uid, 'o'))
            else:
                for i in range(len(p.d['pins'])):
                    self.gid[(p.uid, i)] = gid((p.uid, i))
        self.out_pins = []
        for p in sim:
            if p.kind != 'PIN':
                for i, (_, _, r) in enumerate(p.d['pins']):
                    if r == 'out':
                        self.out_pins.append((p, i, gid((p.uid, i))))
        ein = {}
        for ko, ki in set((gid(a), gid(b)) for a, b in edges):
            ein.setdefault(ki, []).append(ko)
        self.edges_in = {k: tuple(v) for k, v in ein.items()}
        self.relays = []
        for p in sim:
            if p.kind == 'PIN':
                if p.on:
                    self.relays.append((gid((p.uid, 'o')), gid((p.uid, 'i'))))
                else:
                    self.relays.append((gid((p.uid, 'i')), gid((p.uid, 'o'))))
        # how many relay hops deep the longest chain goes
        by_tg = {}
        for tg, src in self.relays:
            by_tg.setdefault(tg, []).append(src)
        memo, busy = {}, set()

        def depth(src):
            if src in memo:
                return memo[src]
            if src in busy:
                return 0
            busy.add(src)
            d = 0
            for og in self.edges_in.get(src, ()):
                for s2 in by_tg.get(og, ()):
                    d = max(d, 1 + depth(s2))
            busy.discard(src)
            memo[src] = d
            return d

        self.relay_depth = max([1 + depth(src) for _, src in self.relays] or [0])
        # wires show the value of the end that drives them
        self.wsrc = []
        for pa, ia, pb, ib in self.wires:
            (ka, ra), (kb, rb) = self.end_info(pa, ia), self.end_info(pb, ib)
            self.wsrc.append(gid(kb if (ra == 'in' and rb == 'out') else ka))
        self.topo_key = self.topo_sig()

    def netstate(self):
        if self.topo_key != self.topo_sig():
            self.build_topo()
        drv = {}
        for p, i, og in self.out_pins:
            k = p.kind
            if k == 'GATE' and not p.drive:
                continue        # open gate puts nothing on the wire
            v = 1 if k == 'SOURCE' else p.out
            if v:
                drv[og] = {1}           # outputs sharing a wire act like an OR
            elif og not in drv:
                drv[og] = {0}
        ein = self.edges_in

        def pull():
            for ig, srcs in ein.items():
                lo = False
                for sg in srcs:
                    d = drv.get(sg)
                    if d is None:
                        continue
                    if 1 in d:
                        drv[ig] = {1}
                        break
                    lo = True
                else:
                    if lo:
                        drv[ig] = {0}

        if self.relay_depth:
            base = dict(drv)
            for _ in range(self.relay_depth):
                pull()
                cur = dict(base)
                for tg, src in self.relays:
                    d = drv.get(src)
                    if d is None:
                        continue
                    if 1 in d:
                        cur[tg] = {1}
                    elif tg not in cur:
                        cur[tg] = {0}
                drv.clear()
                drv.update(cur)
        pull()
        return self.gid.get, drv

    def settle(self):
        # instant logic: gates (and the send gate) resolve fully inside the tick, only
        # delays, latches, clocks etc. still cost a tick. Capped so loops can't hang.
        comb = [p for p in self.sim_parts if p.kind in GATES or p.kind == 'GATE']
        find, drv = self.netstate()
        for _ in range(64):
            ch = []
            for p in comb:
                if p.kind == 'GATE':
                    st = drv.get(find((p.uid, 0)))
                    en = drv.get(find((p.uid, 2))) == {1}
                    dr, v = en and st in ({0}, {1}), 1 if st == {1} else 0
                    if dr != p.drive or v != p.out:
                        ch.append((p, dr, v))
                else:
                    ins = [drv.get(find((p.uid, i))) == {1}
                           for i, (_, _, r) in enumerate(p.d['pins']) if r == 'in']
                    v = int(GATES[p.kind](ins))
                    if v != p.out:
                        ch.append((p, p.drive, v))
            if not ch:
                break
            for p, dr, v in ch:
                p.drive, p.out = dr, v
            find, drv = self.netstate()
        return find, drv

    def step(self):
        find, drv = self.settle() if self.instant else self.netstate()

        def hi(p, i):
            return drv.get(find((p.uid, i))) == {1}

        new = []
        passes = []
        gas_rx = set()
        for p in self.sim_parts:
            k = p.kind
            if k == 'GATE':
                st = drv.get(find((p.uid, 0)))
                passes.append((p, hi(p, 2) and st in ({0}, {1}), 1 if st == {1} else 0))
            elif k in GATES or k in ('SWITCH', 'BUTTON'):
                ins = [hi(p, i) for i, (_, _, r) in enumerate(p.d['pins']) if r == 'in']
                if k in GATES:
                    v = int(GATES[k](ins))
                elif k == 'SWITCH':
                    v = int(ins[0] and p.on)
                else:
                    v = int(ins[0] and p.pulse)
                new.append((p, v))
            elif k == 'CLOCK':
                p.counter += 1
                if p.counter >= PERIODS[p.pidx]:
                    p.counter = 0
                    new.append((p, 1 - p.out))
            elif k == 'DELAY':
                n = DPER[p.pidx] - 1
                v = int(hi(p, 0))
                if n <= 0:
                    new.append((p, v))
                else:
                    if p.buf is None or len(p.buf) != n:
                        p.buf = deque([0] * n)
                    p.buf.append(v)
                    new.append((p, p.buf.popleft()))
            elif k == 'EXTENDER':
                if hi(p, 0):
                    p.counter = DPER[p.pidx] - 1
                    new.append((p, 1))
                elif p.counter > 0:
                    p.counter -= 1
                    new.append((p, 1))
                else:
                    new.append((p, 0))
            elif k == 'TOGGLE':
                v = int(hi(p, 0))
                new.append((p, 1 - p.out if v and not p.counter else p.out))
                p.counter = v       # last input, to catch the rising edge
            elif k in ('SR LATCH', 'NV LATCH'):
                # reset wins if both are high
                new.append((p, 0 if hi(p, 1) else (1 if hi(p, 0) else p.out)))
            elif k == 'GAS IN':
                new.append((p, int(GAS_TX.get(p.pidx + 1, 0))))
            elif k == 'GAS OUT':
                if hi(p, 0):
                    gas_rx.add(p.pidx + 1)
            elif k == 'LAMP':
                if hi(p, 0):
                    p.glow = GLOW
            elif k in ('DISPLAY', 'TOUCH'):
                rgb = tuple(255 if hi(p, i) else 0 for i in range(3))
                if any(rgb):
                    p.rgb = rgb
                    p.glow = GLOW
                if k == 'TOUCH':
                    new.append((p, int(p.pulse)))
            elif k == 'SCOPE':
                p.trace = ((list(p.trace) if p.trace is not None else [])[-(SCOPE_LEN - 1):]) + [int(hi(p, 0))]
            elif k == '7SEG':
                col = tuple(255 if hi(p, i) else 0 for i in (7, 8, 9))
                p.rgb = col if any(col) else None
                for i in range(7):
                    if hi(p, i):
                        p.seg_glow[i] = GLOW
        if any(p.kind == 'GAS OUT' for p in self.sim_parts) or GAS_RX:
            GAS_RX.clear()
            GAS_RX.update({i: 1 for i in gas_rx})
        for p, drive, v in passes:
            p.drive, p.out = drive, v
        for p, v in new:
            if p.kind == 'NV LATCH' and p.out != v:
                self.dirty = True
            p.out = v
            if p.kind in ('BUTTON', 'TOUCH'):
                p.pulse = False

    def update(self, dt):
        self.route_budget = 12
        self.update_obstacles()
        if len(self.routes) > 2 * len(self.wires) + 50:
            self.routes.clear()
        for p in self.parts:
            p.flash = max(0.0, p.flash - dt)
        if self.paused or not self.running:
            return
        self.anim += dt
        for p in self.sim_parts:
            if p.glow > 0:
                p.glow = max(0.0, p.glow - dt)
            if p.kind == '7SEG':
                p.seg_glow = [max(0.0, g - dt) for g in p.seg_glow]
        self.acc += dt
        tick = 1.0 / self.rate
        n = 0
        while self.acc >= tick and n < 400:
            self.acc -= tick
            n += 1
        if n == 400:
            self.acc = 0.0
        self.advance(n)

    def advance(self, n):
        r = self.runner
        i = 0
        while i < n:
            if r.active:
                r.before_tick()     # the script gets a go before every tick
                k = 1
            else:
                k = n - i
            if self.cmp:
                self.cmp.run(k)
            else:
                for _ in range(k):
                    self.step()
            i += k

    def toggle_run(self):
        if self.running:
            if self.runner.active:
                self.runner.stop('stopped (build mode)')
            if self.cmp:
                self.cmp.stop()
                self.cmp = None
            self.running = False
            self.drag = None
            self.say('build mode, enter to compile and run')
            return
        self.drag = None
        self.sel.clear()
        self.build_topo()
        if np is not None:
            try:
                self.cmp = Compiled(self)
                self.say(f'compiled: {self.cmp.nparts} parts, {self.cmp.N} nets')
            except Exception as ex:
                self.cmp = None
                self.say(f'compile failed ({type(ex).__name__}), running slow engine')
        else:
            self.say('running (no numpy, slow engine)')
        self.running = True
        self.acc = 0.0

    def run_click(self, p):
        if p.kind == 'SWITCH':
            p.on = not p.on
        elif p.kind in ('BUTTON', 'TOUCH'):
            p.pulse = True
            p.flash = 0.15

    # ------------------------------------------------------------ wire routing
    def update_obstacles(self):
        ver = hash(tuple((p.uid, p.gx, p.gy) for p in self.parts if p.kind != 'LABEL'))
        if ver != self.obs_ver:
            self.obs_ver = ver
            self.blocked = None

    def blocked_set(self):
        # hard = inside a part (never routed through), soft = its 15px margin (costs extra)
        if self.blocked is None:
            hard, soft = set(), set()
            for p in self.parts:
                if p.kind == 'LABEL':
                    continue
                x0, y0 = p.gx * C, p.gy * C
                x1, y1 = (p.gx + p.d['w']) * C, (p.gy + p.d['h']) * C
                for ix in range(math.floor((x0 - MARGIN) / RU) + 1, math.ceil((x1 + MARGIN) / RU)):
                    for iy in range(math.floor((y0 - MARGIN) / RU) + 1, math.ceil((y1 + MARGIN) / RU)):
                        if x0 <= ix * RU <= x1 and y0 <= iy * RU <= y1:
                            hard.add((ix, iy))
                        else:
                            soft.add((ix, iy))
            self.blocked = (hard, soft - hard)
        return self.blocked

    def occupancy(self):
        key = (self.occ_ver, len(self.wires), self.obs_ver)
        if self.occ is not None and self.occ_key == key:
            return self.occ
        occ = {}
        for w in self.wires:
            ent = self.routes.get(w)
            if not ent or not ent[2] or ent[0] != self.obs_ver:
                continue
            net = self.root.get(self.k(w[0], w[1]))
            pts = ent[2]
            for p, q in zip(pts, pts[1:]):
                if p[1] == q[1]:
                    cy = round(p[1] / RU)
                    for cx in range(round(min(p[0], q[0]) / RU), round(max(p[0], q[0]) / RU) + 1):
                        occ.setdefault((cx, cy, 0), set()).add((net, w))
                elif p[0] == q[0]:
                    cx = round(p[0] / RU)
                    for cy in range(round(min(p[1], q[1]) / RU), round(max(p[1], q[1]) / RU) + 1):
                        occ.setdefault((cx, cy, 1), set()).add((net, w))
        self.occ, self.occ_key = occ, key
        return occ

    def route_world(self, w):
        # orthogonal path around parts (world px), or None if there's no room
        pa, ia, pb, ib = w
        a, b = pa.pin_world(ia), pb.pin_world(ib)
        da, db = pa.exit_dir(ia), pb.exit_dir(ib)
        sa = ((a[0] + da[0] * C) // RU, (a[1] + da[1] * C) // RU)
        sb = ((b[0] + db[0] * C) // RU, (b[1] + db[1] * C) // RU)
        blocked, soft = self.blocked_set()
        if sa in blocked or sb in blocked:
            return None
        lo = (min(sa[0], sb[0]) - 14, min(sa[1], sb[1]) - 14)
        hi = (max(sa[0], sb[0]) + 14, max(sa[1], sb[1]) + 14)
        dirs = ((1, 0), (-1, 0), (0, 1), (0, -1))
        occ = self.occupancy()
        mynet = self.root.get(self.k(pa, ia))

        def others(key):
            # nets other than mine that sit on this cell and axis
            v = occ.get(key)
            return bool(v) and any(n != mynet for n, _ in v)

        start = (sa[0], sa[1], dirs.index(da))
        heap = [(abs(sa[0] - sb[0]) + abs(sa[1] - sb[1]), 0, start)]
        best, parent, n, end = {start: 0}, {}, 0, None
        while heap:
            f, g, st = heapq.heappop(heap)
            if g > best.get(st, 1e9):
                continue
            x, y, d = st
            if (x, y) == sb:
                end = st
                break
            n += 1
            if n > 5000:
                return None
            for nd, (dx, dy) in enumerate(dirs):
                if nd == d ^ 1:
                    continue
                nx, ny = x + dx, y + dy
                if nx < lo[0] or nx > hi[0] or ny < lo[1] or ny > hi[1] or (nx, ny) in blocked:
                    continue
                ax = nd >> 1
                step = 1.0
                if others((nx, ny, ax)):
                    step += 5.0                 # never ride on top of another net's wire
                elif ax == 0 and (others((nx, ny - 1, 0)) or others((nx, ny + 1, 0))) \
                        or ax == 1 and (others((nx - 1, ny, 1)) or others((nx + 1, ny, 1))):
                    step = 0.4                  # next to a wire going the same way: lay alongside it
                elif others((nx, ny, 1 - ax)):
                    step += 1.0                 # crossing
                ng = g + step + (0 if nd == d else 2) + (4 if (nx, ny) in soft else 0)
                ns = (nx, ny, nd)
                if ng < best.get(ns, 1e9):
                    best[ns] = ng
                    parent[ns] = st
                    heapq.heappush(heap, (ng + abs(nx - sb[0]) + abs(ny - sb[1]), ng, ns))
        if end is None:
            return None
        cells = []
        st = end
        while st is not None:
            cells.append((st[0] * RU, st[1] * RU))
            st = parent.get(st)
        cells.reverse()
        pts = [a] + cells + [b]
        out = [pts[0]]
        for q in pts[1:]:       # drop points in the middle of straight runs
            while len(out) >= 2 and ((out[-2][0] == out[-1][0] == q[0]) or (out[-2][1] == out[-1][1] == q[1])):
                out.pop()
            if q != out[-1]:
                out.append(q)
        return out

    def wire_screen(self, w):
        pa, ia, pb, ib = w
        pins = (pa.pin_world(ia), pb.pin_world(ib))
        ent = self.routes.get(w)
        fresh = ent is not None and ent[0] == self.obs_ver and ent[1] == pins
        if not fresh:
            dragging = self.drag is not None and self.drag['kind'] == 'part' and self.drag['moved']
            same_pins = ent is not None and ent[1] == pins
            if dragging and same_pins:
                pass            # wires nobody is touching keep their path while you drag
            elif self.route_budget > 0:
                self.route_budget -= 1
                ent = (self.obs_ver, pins, self.route_world(w))
                self.routes[w] = ent
                self.occ_ver += 1
            elif not same_pins:
                ent = None      # no time left this frame, plain route for now
        pts = ent[2] if ent else None
        if pts:
            return [(round(x), round(y)) for x, y in (w2s(*q) for q in pts)]
        return wire_pts(pa.pin_pos(ia), pb.pin_pos(ib))

    def tint(self, w, state):
        # every wire gets a faint hue of its own, so they can be told apart. brightness still says on / off / floating
        pa, ia, pb, ib = w
        key = (pa.gx, pa.gy, ia, pb.gx, pb.gy, ib)
        ck = (key, state)
        c = self.tint_cache.get(ck)
        if c is None:
            hue = (zlib.crc32(repr(key).encode()) % 997) / 997
            l, sat = {'on': (0.88, 0.55), 'off': (0.36, 0.14), 'float': (0.52, 0.12)}[state]
            c = tuple(int(v * 255) for v in colorsys.hls_to_rgb(hue, l, sat))
            if len(self.tint_cache) > 20000:
                self.tint_cache.clear()
            self.tint_cache[ck] = c
        return c

    # ------------------------------------------------------------ saving
    @staticmethod
    def prims(p):
        out = []
        App.flatten(p, out, [])
        return out

    def part_to_dict(self, p, dx=0, dy=0):
        d = dict(kind=p.kind, gx=p.gx - dx, gy=p.gy - dy, on=p.on, label=p.label, pidx=p.pidx,
                 label_on=p.label_on, label_off=p.label_off,
                 desc=p.desc, desc_on=p.desc_on, desc_off=p.desc_off,
                 q=p.out if p.kind == 'NV LATCH' else 0)
        if p.kind == 'CHIP':
            d['defn'] = p.defn
            d['st'] = [[int(q.on), q.out] for q in self.prims(p)]
        return d

    def part_from_dict(self, d, level=0):
        if d['kind'] not in DEFS:
            return None
        if d['kind'] == 'CHIP':
            p = self.build_chip(d['defn'], int(d['gx']), int(d['gy']), level)
            st = d.get('st')
            prims = self.prims(p)
            if isinstance(st, list) and len(st) == len(prims):
                for q, (on, out) in zip(prims, st):
                    if q.kind == 'SWITCH':
                        q.on = bool(on)
                    elif q.kind == 'NV LATCH':
                        q.out = int(bool(out))
        else:
            p = Part(d['kind'], int(d['gx']), int(d['gy']))
        p.on = bool(d.get('on'))
        p.pidx = max(0, min((16 if p.kind in ('GAS IN', 'GAS OUT') else len(DPER) if p.kind in ('DELAY', 'EXTENDER') else len(PERIODS)) - 1, int(d.get('pidx', 3 if p.kind in ('DELAY', 'EXTENDER') else 4))))
        if p.kind == 'PIN':
            self.set_pin_dir(p, p.on)
            if d.get('label') in ('IN', 'OUT'):     # old saves pinned the default name
                d = dict(d, label=None)
        if isinstance(d.get('label'), str):
            p.label = d['label'][:MAX_LABEL]
            if p.kind == 'SWITCH':      # old saves: one name for both states
                p.label_on = p.label_off = p.label
                p.label = None
        if isinstance(d.get('label_on'), str):
            p.label_on = d['label_on'][:MAX_LABEL]
        if isinstance(d.get('label_off'), str):
            p.label_off = d['label_off'][:MAX_LABEL]
        for f in ('desc', 'desc_on', 'desc_off'):
            if isinstance(d.get(f), str):
                setattr(p, f, d[f][:MAX_DESC])
        if p.kind == 'NV LATCH':
            p.out = int(bool(d.get('q')))
        return p

    def set_pin_dir(self, p, out):
        p.on = bool(out)
        p.d = DEFS['PIN_O' if out else 'PIN']

    def build_chip(self, defn, gx, gy, level=0):
        if level > MAX_DEPTH:
            raise ValueError('chips nested too deep')
        clones = [self.part_from_dict(d, level + 1) for d in defn['parts']]
        if None in clones:
            raise ValueError('bad chip')
        p = Part('CHIP', gx, gy)
        p.defn = defn
        p.inner = clones
        p.inner_wires = [(clones[a], ia, clones[b], ib) for a, ia, b, ib in defn['wires']]
        pins = sorted((c for c in clones if c.kind == 'PIN'), key=lambda c: (c.gy, c.gx))
        ins = [c for c in pins if not c.on]
        outs = [c for c in pins if c.on]
        p.pinmap = ins + outs
        p.pnames = [self.base_label(c) for c in p.pinmap]
        nl = len(ins)
        lw = max([len(n) for n in p.pnames[:nl]] or [0])
        rw = max([len(n) for n in p.pnames[nl:]] or [0])
        # lamps, displays and 7seg digits inside show up in the chip body
        inds = []
        for q in sorted(clones, key=lambda c: (c.gy, c.gx)):
            if q.kind in IND_KINDS:
                inds.append(q)
            elif q.kind == 'CHIP':
                inds.extend(q.inds)
        p.inds, p.lw, p.rw = inds, lw, rw
        w = max(4, -(-((lw + rw) * 7 + 24) // C))
        h = max(len(ins), len(outs), 1) + 1
        if inds:
            cols = min(len(inds), 5)
            w = max(4, -(-((lw + rw) * 7 + 24) // C) + cols * 2)
            h = max(h, -(-len(inds) // cols) * 3 + 1)
        p.d = dict(w=w, h=h, pins=[(0, i + 1, 'in') for i in range(len(ins))]
                   + [(w, j + 1, 'out') for j in range(len(outs))])
        p.label = defn.get('name', 'CHIP')
        return p

    def save(self):
        idx = {p.uid: i for i, p in enumerate(self.parts)}
        data = dict(
            version=2, made_by=BRAND, rate=self.rate,
            view=[CAMX, CAMY, ZOOM], script=self.ed.text(), dock=self.dock_open, dock_h=self.dock_h,
            gas=self.gas_opts,
            parts=[self.part_to_dict(p) for p in self.parts],
            wires=[[idx[a.uid], ia, idx[b.uid], ib] for a, ia, b, ib in self.wires])
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + '.tmp'
            with open(tmp, 'w') as f:
                json.dump(data, f)
            os.replace(tmp, self.path)
        except OSError as err:
            print('save failed:', err)
        self.dirty = False
        self.last_save = time.time()

    def autosave(self):
        if self.dirty and time.time() - self.last_save >= SAVE_EVERY:
            self.save()

    def load(self):
        global CAMX, CAMY, ZOOM
        try:
            with open(self.path) as f:
                data = json.load(f)
        except FileNotFoundError:
            return
        except (ValueError, OSError):
            data = None
        try:
            if data is None:
                raise ValueError
            parts = [self.part_from_dict(d) for d in data['parts']]
            wires = []
            for a, ia, b, ib in data['wires']:
                pa, pb = parts[a], parts[b]
                if pa and pb and 0 <= ia < len(pa.d['pins']) and 0 <= ib < len(pb.d['pins']):
                    wires.append((pa, ia, pb, ib))
            self.parts = [p for p in parts if p]
            self.wires = wires
            self.topo_key = None
            self.rate = max(1, min(MAX_RATE, int(data.get('rate', self.rate))))
            v = data.get('view')
            if isinstance(v, list) and len(v) == 3:
                CAMX, CAMY = float(v[0]), float(v[1])
                ZOOM = max(MIN_ZOOM, min(MAX_ZOOM, float(v[2])))
            if isinstance(data.get('script'), str):
                self.ed.set_text(data['script'][:20000])
            if isinstance(data.get('gas'), dict):
                self.gas_opts.update({k: v for k, v in data['gas'].items() if k in self.gas_opts and isinstance(v, (int, float))})
            self.dock_open = bool(data.get('dock'))
            self.dock_h = max(130, min(600, int(data.get('dock_h', 260))))
            self.reset_caches()
        except (KeyError, TypeError, ValueError, IndexError):
            try:
                os.replace(self.path, self.path + '.bad')   # keep the broken file
            except OSError:
                pass

    def reset_caches(self):
        self.grid_cache = None
        self.icons = {}

    # ------------------------------------------------------------ helpers
    def pal_items(self):
        return PAL_ITEMS + ['CHIP: ' + n for n in self.chip_defs]

    def chips_dir(self):
        return os.path.join(os.path.dirname(self.path), 'chips')

    def scan_chips(self):
        self.chip_defs = {}
        try:
            names = sorted(os.listdir(self.chips_dir()))
        except OSError:
            return
        for fn in names:
            if not fn.endswith('.chip.json'):
                continue
            try:
                with open(os.path.join(self.chips_dir(), fn)) as f:
                    d = json.load(f)
                if isinstance(d, dict) and 'parts' in d and 'wires' in d:
                    self.chip_defs[str(d.get('name') or fn[:-10])[:MAX_LABEL]] = d
            except (OSError, ValueError):
                pass

    def save_chip(self):
        # ctrl+s / button: ask for a name for the selected chip
        chips = [p for p in self.parts if p in self.sel and p.kind == 'CHIP']
        if len(chips) != 1:
            self.say('select a chip (or drag one onto the CHIPS panel)')
            return
        self.ask_chip_name(chips[0])

    def ask_chip_name(self, p):
        self.finish_edit(False) if self.editing else None
        self.namebox = dict(part=p, text=(p.label or 'CHIP')[:MAX_LABEL], fresh=True)
        pygame.key.set_repeat(400, 35)

    def namebox_key(self, e):
        nb = self.namebox
        k = e.key
        if k in (pygame.K_RETURN, pygame.K_KP_ENTER):
            name = nb['text'].strip()
            if not name:
                self.say('give it a name first')
                return
            self.namebox = None
            pygame.key.set_repeat()
            self.write_chip(nb['part'], name[:MAX_LABEL])
        elif k == pygame.K_ESCAPE:
            self.namebox = None
            pygame.key.set_repeat()
        elif k == pygame.K_BACKSPACE:
            nb['text'] = '' if nb['fresh'] else nb['text'][:-1]
            nb['fresh'] = False
        elif e.unicode and e.unicode.isprintable():
            if nb['fresh']:
                nb['text'], nb['fresh'] = '', False
            if len(nb['text']) < MAX_LABEL:
                nb['text'] += e.unicode

    def namebox_rects(self, W, H):
        box = pygame.Rect(0, 0, 380, 150)
        box.center = (W // 2, H // 2)
        field = pygame.Rect(box.x + 24, box.y + 54, box.w - 48, 36)
        ok = pygame.Rect(0, 0, 90, 30)
        ok.bottomright = (box.right - 24, box.bottom - 16)
        cancel = pygame.Rect(0, 0, 90, 30)
        cancel.bottomright = (ok.x - 10, box.bottom - 16)
        return box, field, ok, cancel

    def namebox_mouse(self, e):
        if e.type != pygame.MOUSEBUTTONDOWN or e.button != 1:
            return
        _, _, ok, cancel = self.namebox_rects(*pygame.display.get_surface().get_size())
        if ok.collidepoint(e.pos):
            self.namebox_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, unicode=''))
        elif cancel.collidepoint(e.pos):
            self.namebox_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, unicode=''))

    def draw_namebox(self, surf):
        W, H = surf.get_size()
        nb = self.namebox
        dim = pygame.Surface((W, H), pygame.SRCALPHA)
        dim.fill((*DIM, 150))
        surf.blit(dim, (0, 0))
        box, field, ok, cancel = self.namebox_rects(W, H)
        rrect(surf, PANEL, box, border_radius=4)
        rrect(surf, PART_LINE, box, 1, border_radius=4)
        self.label(surf, 'Name your chip', TEXT, (box.centerx, box.y + 26), f=self.ui_h)
        rrect(surf, BG, field, border_radius=3)
        rrect(surf, SEL, field, 1, border_radius=3)
        caret = '_' if (pygame.time.get_ticks() // 400) % 2 == 0 else ' '
        t = self.font.render(self.font.tail(nb['text'] + caret, field.w - 20), True, SEL if nb['fresh'] else TEXT)
        surf.blit(t, (field.x + 10, field.centery - t.get_height() // 2))
        mp = pygame.mouse.get_pos()
        for r, lab, hot in ((cancel, 'Cancel', False), (ok, 'Save', True)):
            rrect(surf, ON if hot else CARD_HI if r.collidepoint(mp) else CARD, r, border_radius=3)
            self.label(surf, lab, INK if hot else TEXT, r.center, r.w - 12, self.ui_b)

    def write_chip(self, p, name):
        safe = ''.join(ch if ch.isalnum() or ch in '-_' else '_' for ch in name).strip('_') or 'chip'
        d = json.loads(json.dumps(p.defn))
        d['name'] = name
        p.label = name
        self.dirty = True
        d['made_by'] = BRAND
        try:
            os.makedirs(self.chips_dir(), exist_ok=True)
            tmp = os.path.join(self.chips_dir(), safe + '.tmp')
            with open(tmp, 'w') as f:
                json.dump(d, f)
            os.replace(tmp, os.path.join(self.chips_dir(), safe + '.chip.json'))
        except OSError as err:
            self.say(f'could not save chip ({err.__class__.__name__})')
            return
        self.scan_chips()
        self.say(f'saved "{name}", it is in the CHIPS list now')

    def new_part(self, k):
        if k.startswith('CHIP: '):
            d = self.chip_defs.get(k[6:])
            if d is None:
                return None
            try:
                return self.build_chip(json.loads(json.dumps(d)), 0, 0)
            except (ValueError, KeyError, TypeError):
                self.say("that chip file is broken")
                return None
        return Part(k)

    def pin_at(self, pos, r=6):
        best, bd = None, r + 1
        for p in reversed(self.parts):
            for i in range(len(p.d['pins'])):
                q = p.pin_pos(i)
                d = max(abs(q[0] - pos[0]), abs(q[1] - pos[1]))
                if d <= r and d < bd:
                    best, bd = (p, i), d
        return best

    def part_at(self, pos):
        for p in reversed(self.parts):
            if p.rect().collidepoint(pos):
                return p
        return None

    def wire_at(self, pos):
        for w in reversed(self.wires):
            pts = self.wire_screen(w)
            if any(seg_dist(pos, a, b) <= 6 for a, b in zip(pts, pts[1:])):
                return w
        return None

    def remove_part(self, p):
        if p is self.editing:
            self.finish_edit(False)
        self.parts.remove(p)
        self.sel.discard(p)
        self.wires = [w for w in self.wires if w[0] is not p and w[2] is not p]
        self.topo_key = None

    def add_wire(self, pa, ia, pb, ib):
        for w in self.wires:
            if (w[0] is pa and w[1] == ia and w[2] is pb and w[3] == ib) or \
                    (w[0] is pb and w[1] == ib and w[2] is pa and w[3] == ia):
                return False
        self.wires.append((pa, ia, pb, ib))
        self.topo_key = None
        return True

    def clear_all(self):
        self.parts.clear()
        self.wires.clear()
        self.sel.clear()
        self.topo_key = None
        self.dirty = True

    # overlap
    def group_collides(self, group):
        gs = set(group)
        orects = [q.rect() for q in self.parts if q not in gs]
        return any(p.rect().collidelist(orects) != -1 for p in group)

    def label_fits(self, p, text):
        r0 = p.rect()
        r = pygame.Rect(r0.x, r0.y, round(label_w(text + '_') * C * ZOOM), r0.h)
        return not any(q is not p and r.colliderect(q.rect()) for q in self.parts)

    # ------------------------------------------------------------ selection and clipboard
    def delete_sel(self):
        for p in [q for q in self.parts if q in self.sel]:
            self.remove_part(p)
        self.sel.clear()
        self.dirty = True

    def copy_sel(self):
        group = [p for p in self.parts if p in self.sel]
        if not group:
            return
        minx, miny = min(p.gx for p in group), min(p.gy for p in group)
        idx = {p.uid: i for i, p in enumerate(group)}
        self.clip = dict(
            parts=[self.part_to_dict(p, minx, miny) for p in group],
            wires=[[idx[a.uid], ia, idx[b.uid], ib] for a, ia, b, ib in self.wires
                   if a.uid in idx and b.uid in idx])

    def paste(self):
        if not self.clip:
            return
        if self.drag and self.drag.get('carry'):
            self.cancel_carry()
        try:
            clones = [self.part_from_dict(d) for d in self.clip['parts']]
        except (ValueError, KeyError):
            return
        self.parts.extend(clones)
        for a, ia, b, ib in self.clip['wires']:
            self.wires.append((clones[a], ia, clones[b], ib))
        self.topo_key = None
        self.sel = set(clones)
        bw = max(p.gx + p.d['w'] for p in clones) * C * ZOOM
        bh = max(p.gy + p.d['h'] for p in clones) * C * ZOOM
        d = dict(kind='part', parts=clones, rel=[(p.gx, p.gy) for p in clones],
                 ox=bw // 2, oy=bh // 2, start=pygame.mouse.get_pos(), moved=True,
                 new=True, carry=True, hit=None, orig=None)
        self.place_group(d, *pygame.mouse.get_pos())
        self.drag = d       # follows the mouse until you click to drop it

    # chips
    def say(self, text):
        self.toast = (text, time.time() + 2.8)

    def find_free(self, group):
        # nudge a group to the nearest spot where it doesn't overlap anything
        base = [(p.gx, p.gy) for p in group]
        for r in range(0, 80):
            for dx in range(-r, r + 1):
                rest = r - abs(dx)
                for dy in ({rest, -rest}):
                    for p, (gx, gy) in zip(group, base):
                        p.gx, p.gy = gx + dx, gy + dy
                    if not self.group_collides(group):
                        return
        for p, (gx, gy) in zip(group, base):
            p.gx, p.gy = gx, gy

    def chipify(self):
        group = [p for p in self.parts if p in self.sel and p.kind != 'LABEL']
        if not group:
            self.say('select some parts first')
            return
        depth = 1 + max([p.defn.get('depth', 1) for p in group if p.kind == 'CHIP'] or [0])
        if depth > MAX_DEPTH:
            self.say(f'chips can only nest {MAX_DEPTH} deep')
            return
        minx, miny = min(p.gx for p in group), min(p.gy for p in group)
        idx = {p.uid: i for i, p in enumerate(group)}
        defn = dict(name='CHIP', depth=depth,
                    parts=[self.part_to_dict(p, minx, miny) for p in group],
                    wires=[[idx[a.uid], ia, idx[b.uid], ib] for a, ia, b, ib in self.wires
                           if a.uid in idx and b.uid in idx])
        try:
            chip = self.build_chip(defn, minx, miny)
        except (ValueError, KeyError):
            self.say("couldn't make that chip")
            return
        for p in group:
            self.remove_part(p)
        self.parts.append(chip)
        self.find_free([chip])
        self.topo_key = None
        self.sel = {chip}
        self.dirty = True
        self.say('chip made, drag it onto the parts panel to name + save it')

    def unpack(self):
        chips = [p for p in self.parts if p in self.sel and p.kind == 'CHIP']
        if not chips:
            self.say('select a chip first')
            return
        chip = chips[0]
        self.parts.remove(chip)
        self.wires = [w for w in self.wires if w[0] is not chip and w[2] is not chip]
        for q in chip.inner:
            q.gx += chip.gx
            q.gy += chip.gy
        self.parts.extend(chip.inner)
        self.wires.extend(chip.inner_wires)
        self.find_free(chip.inner)
        self.sel = set(chip.inner)
        self.topo_key = None
        self.dirty = True

    def cancel_carry(self):
        d, self.drag = self.drag, None
        for p in d['parts']:
            if p in self.parts:
                self.remove_part(p)

    def on_escape(self):
        # True if esc did something (so the game doesn't quit)
        if self.namebox:
            self.namebox = None
            pygame.key.set_repeat()
            return True
        if self.help_open:
            self.help_open = False
            return True
        if self.ed.focus or self.search_focus:
            self.set_focus(None)
            return True
        if self.drag and self.drag.get('carry'):
            self.cancel_carry()
            return True
        if self.sel:
            self.sel.clear()
            return True
        return False

    def place_group(self, d, mx, my):
        wx, wy = s2w(mx - d['ox'], my - d['oy'])
        gx0, gy0 = round(wx / C), round(wy / C)
        for p, (rx, ry) in zip(d['parts'], d['rel']):
            p.gx, p.gy = gx0 + rx, gy0 + ry

    def begin_part_drag(self, group, pos, hit):
        minx, miny = min(p.gx for p in group), min(p.gy for p in group)
        sx, sy = w2s(minx * C, miny * C)
        self.drag = dict(kind='part', parts=group,
                         rel=[(p.gx - minx, p.gy - miny) for p in group],
                         ox=pos[0] - sx, oy=pos[1] - sy,
                         start=pos, moved=False, new=False, carry=False, hit=hit,
                         orig=[(p.gx, p.gy) for p in group])

    def finish_part_drag(self, d, pos):
        group = d['parts']
        self.dirty = True
        if d['moved']:
            self.last_click = (None, 0)     # a drag isn't half a double-click
        lay_ = self.layout()
        if (d['moved'] and not d['new'] and len(group) == 1 and group[0].kind == 'CHIP'
                and lay_['right'].collidepoint(pos)):
            for p, (gx, gy) in zip(group, d['orig']):
                p.gx, p.gy = gx, gy
            self.sel = {group[0]}
            self.ask_chip_name(group[0])
            return
        if self.group_collides(group):
            if d['new']:
                for p in group:
                    if p in self.parts:
                        self.remove_part(p)
            else:
                for p, (gx, gy) in zip(group, d['orig']):
                    p.gx, p.gy = gx, gy
        elif not self.in_work(pos) and d['moved']:
            for p in group:             # dropped back on the panel
                if p in self.parts:
                    self.remove_part(p)
        elif not d['moved'] and d['hit'] is not None:
            h = d['hit']
            if h.kind == 'SWITCH':
                h.on = not h.on
            elif h.kind in ('BUTTON', 'TOUCH'):
                h.pulse = True
                h.flash = 0.15
            elif h.kind == 'CLOCK':
                h.pidx = (h.pidx + 1) % len(PERIODS)
                h.counter = 0
            elif h.kind in ('DELAY', 'EXTENDER'):
                h.pidx = (h.pidx + 1) % len(DPER)
                h.counter, h.buf = 0, None
            elif h.kind in ('GAS IN', 'GAS OUT'):
                h.pidx = (h.pidx + 1) % 16
                self.dirty = True
            elif h.kind == 'PIN':
                self.set_pin_dir(h, not h.on)

    # ------------------------------------------------------------ renaming
    def base_label(self, p):
        if p.kind == 'SWITCH':
            t = p.label_on if p.on else p.label_off
            return t if t is not None else ('ON' if p.on else 'OFF')
        if p.label is not None:
            return p.label
        k = p.kind
        if k == 'SOURCE':
            return 'ON'
        if k == 'BUTTON':
            return 'BTN'
        if k == 'CLOCK':
            return f'CLK {PERIODS[p.pidx]}'
        if k in ('DISPLAY', 'TOUCH'):
            return ''
        if k == 'PIN':
            return 'OUT' if p.on else 'IN'
        if k == 'CHIP':
            return 'CHIP'
        return k

    def base_desc(self, p):
        if p.kind == 'SWITCH':
            t = p.desc_on if p.on else p.desc_off
            return t if t is not None else ('passes' if p.on else 'blocks')
        if p.desc is not None:
            return p.desc
        return DEFAULT_DESC.get(p.kind, '')

    def desc_text(self, p):
        if p is self.editing and self.edit_field == 'desc':
            return self.edit_text + ('_' if (pygame.time.get_ticks() // 400) % 2 == 0 else ' ')
        return self.base_desc(p)

    def label_text(self, p):
        if p is self.editing and self.edit_field == 'title':
            return self.edit_text + ('_' if (pygame.time.get_ticks() // 400) % 2 == 0 else ' ')
        return self.base_label(p)

    def start_edit(self, p, field='title'):
        self.editing = p
        self.edit_field = field
        self.edit_text = self.base_desc(p) if field == 'desc' else self.base_label(p)
        self.edit_on = p.on
        self.edit_fresh = True      # first key replaces everything
        pygame.key.set_repeat(400, 35)

    def finish_edit(self, commit):
        p = self.editing
        self.editing = None
        pygame.key.set_repeat()
        if p and commit and p in self.parts and self.edit_field == 'desc':
            if p.kind == 'SWITCH':
                if self.edit_on:
                    p.desc_on = self.edit_text
                else:
                    p.desc_off = self.edit_text
            else:
                p.desc = self.edit_text
            self.dirty = True
        elif p and commit and p in self.parts:
            if p.kind == 'SWITCH':
                if self.edit_on:
                    p.label_on = self.edit_text
                else:
                    p.label_off = self.edit_text
            else:
                p.label = None
                if self.edit_text != self.base_label(p):    # untouched text stays default
                    p.label = self.edit_text
            self.dirty = True

    def edit_key(self, e):
        k = e.key
        if k in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.finish_edit(True)
        elif k == pygame.K_ESCAPE:
            self.finish_edit(False)
        elif k == pygame.K_BACKSPACE:
            self.edit_text = '' if self.edit_fresh else self.edit_text[:-1]
            self.edit_fresh = False
        elif e.unicode and e.unicode.isprintable():
            if self.edit_fresh:
                self.edit_text = ''
                self.edit_fresh = False
            if self.edit_field == 'desc':
                if len(self.edit_text) < MAX_DESC:
                    self.edit_text += e.unicode
            elif len(self.edit_text) < MAX_LABEL:
                cand = self.edit_text + e.unicode
                if self.editing.kind != 'LABEL' or self.label_fits(self.editing, cand):
                    self.edit_text = cand

    # ------------------------------------------------------------ input
    def update_text(self, width):
        # (text, is_title) lines of the update notice: commit title then the description under it
        u = self.updater
        out = [(l, True) for l in wrap(self.ui_b, u.message or 'new version of the game', width)[:3]]
        for para in (u.body or '').split('\n'):
            para = para.strip()
            if para:
                out += [(l, False) for l in wrap(self.ui, para, width)]
        return out[:10]

    def modal_rects(self, W, H):
        u = self.updater
        w, h, img = 560, 190, None
        if u and u.news and u.state != 'installing':
            lines = self.update_text(w - 40)
            pic = u.picture()
            ih = 0
            if pic:
                k = min((w - 40) / pic.get_width(), 230 / pic.get_height())
                ih = max(1, int(pic.get_height() * k))
                img = pygame.Rect(0, 0, max(1, int(pic.get_width() * k)), ih)
            h = min(100 + len(lines) * 20 + (ih + 14 if ih else 0) + 40, H - 20)
        box = pygame.Rect(0, 0, w, h)
        box.center = (W // 2, H // 2)
        btn = pygame.Rect(0, 0, 90, 32)
        btn.midbottom = (box.centerx, box.bottom - 16)
        if img:
            img.midtop = (box.centerx, box.y + 52)
        self.modal_img = img
        return box, btn

    def handle(self, e):
        u = self.updater
        if u and u.modal():
            if u.state != 'installing':
                _, btn = self.modal_rects(*pygame.display.get_surface().get_size())
                ok = (e.type == pygame.KEYDOWN and e.key in (pygame.K_RETURN, pygame.K_KP_ENTER)) \
                    or (e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and btn.collidepoint(e.pos))
                if ok:
                    u.close_news() if u.state != 'failed' else u.dismiss()
            return
        if self.namebox:
            if e.type == pygame.KEYDOWN:
                self.namebox_key(e)
            else:
                self.namebox_mouse(e)
            return
        if self.ui_event(e):
            return
        if self.running:
            # run mode: nothing can be edited, only clicked
            if e.type == pygame.KEYDOWN:
                if e.key in RUN_KEYS and not (e.mod & pygame.KMOD_CTRL):
                    self.on_key(e)
                return
            if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                if self.in_work(e.pos):
                    p = self.part_at(e.pos)
                    if p:
                        self.run_click(p)
                return
            if e.type == pygame.MOUSEBUTTONUP and e.button == 1:
                return
        if e.type == pygame.KEYDOWN and self.editing:
            self.edit_key(e)
            return
        if e.type == pygame.MOUSEBUTTONDOWN and self.editing:
            self.finish_edit(True)
        if e.type == pygame.KEYDOWN:
            self.on_key(e)
        elif e.type == pygame.MOUSEWHEEL:
            mp = pygame.mouse.get_pos()
            if self.in_work(mp):
                self.zoom_at(mp, 1.12 ** e.y)
        elif e.type == pygame.MOUSEBUTTONDOWN:
            self.on_down(e)
        elif e.type == pygame.MOUSEMOTION:
            self.on_motion(e)
        elif e.type == pygame.MOUSEBUTTONUP:
            if e.button == 1:
                self.on_up(e)
            elif e.button in (2, 3):
                self.end_pan(e)

    def zoom_at(self, mp, f):
        # zoom toward whatever the mouse is pointing at
        global CAMX, CAMY, ZOOM
        wx, wy = s2w(*mp)
        ZOOM = max(MIN_ZOOM, min(MAX_ZOOM, ZOOM * f))
        CAMX = wx - (mp[0] - VX0) / ZOOM
        CAMY = wy - (mp[1] - VY0) / ZOOM
        self.dirty = True
        d = self.drag
        if d and d['kind'] == 'part' and d.get('carry'):
            self.place_group(d, *mp)

    def end_pan(self, e):
        d = self.drag
        if not d or d['kind'] != 'pan':
            return
        self.drag = None
        if d['moved'] or d['button'] != 3 or self.running:
            return
        p = self.part_at(d['start'])        # rmb click without moving = delete
        if p:
            self.remove_part(p)
            self.dirty = True
        else:
            w = self.wire_at(d['start'])
            if w:
                self.wires.remove(w)
                self.topo_key = None
                self.dirty = True

    def on_key(self, e):
        k = e.key
        ctrl = bool(e.mod & pygame.KMOD_CTRL)
        shift = bool(e.mod & pygame.KMOD_SHIFT)
        if ctrl and k == pygame.K_c:
            self.copy_sel()
        elif ctrl and k == pygame.K_x:
            self.copy_sel()
            self.delete_sel()
        elif ctrl and k == pygame.K_v:
            self.paste()
        elif ctrl and k == pygame.K_s:
            self.save_chip()
        elif ctrl and k == pygame.K_a:
            self.sel = set(self.parts)
        elif ctrl and shift and k == pygame.K_DELETE:
            self.clear_all()
        elif k in (pygame.K_DELETE, pygame.K_BACKSPACE):
            self.delete_sel()
        elif k == pygame.K_TAB:
            if np is None:
                self.say('kiwi utopia needs numpy (pip install numpy)')
            else:
                self.mode = 'gas'
        elif k == pygame.K_g and not ctrl:
            self.chipify()
        elif k == pygame.K_u and not ctrl:
            self.unpack()
        elif k == pygame.K_HOME:
            global CAMX, CAMY, ZOOM
            CAMX = CAMY = 0.0
            ZOOM = 1.0
            self.dirty = True
        elif k == pygame.K_SPACE:
            self.paused = not self.paused
        elif k in (pygame.K_RETURN, pygame.K_KP_ENTER) and not ctrl:
            self.toggle_run()
        elif k == pygame.K_UP:
            self.rate = min(MAX_RATE, self.rate * 2)
            self.dirty = True
        elif k == pygame.K_DOWN:
            self.rate = max(1, self.rate // 2)
            self.dirty = True
        elif k == pygame.K_n and self.paused and self.running:
            for p in self.sim_parts:
                p.glow = 0.0
                p.seg_glow = [0.0] * 7
            self.advance(1)

    def on_down(self, e):
        mx, my = e.pos
        if e.button in (2, 3):
            if self.drag and self.drag.get('carry'):
                if e.button == 3:
                    self.cancel_carry()
                return
            if self.drag is None and self.in_work(e.pos):
                self.drag = dict(kind='pan', start=e.pos, cam=(CAMX, CAMY), moved=False,
                                 button=e.button)
            return
        if e.button != 1:
            return
        if self.drag and self.drag.get('carry'):
            d, self.drag = self.drag, None
            self.finish_part_drag(d, e.pos)
            return
        if not self.in_work(e.pos):
            return
        mods = pygame.key.get_mods()
        ctrl = bool(mods & pygame.KMOD_CTRL)
        hit = self.pin_at(e.pos)
        if hit:
            self.drag = dict(kind='wire', a=hit)
            return
        p = self.part_at(e.pos)
        if p:
            if ctrl:                    # ctrl+click adds/removes from the selection
                if p in self.sel:
                    self.sel.discard(p)
                else:
                    self.sel.add(p)
                return
            now = pygame.time.get_ticks()
            if p is self.last_click[0] and now - self.last_click[1] < 400 \
                    and p.kind not in ('DISPLAY', 'TOUCH'):
                self.last_click = (None, 0)
                if p.kind == 'SWITCH':
                    p.on = not p.on     # undo the first click's toggle
                elif p.kind == 'CLOCK':
                    p.pidx = (p.pidx - 1) % len(PERIODS)
                elif p.kind in ('DELAY', 'EXTENDER'):
                    p.pidx = (p.pidx - 1) % len(DPER)
                    p.counter, p.buf = 0, None
                elif p.kind in ('GAS IN', 'GAS OUT'):
                    p.pidx = (p.pidx - 1) % 16
                elif p.kind == 'PIN':
                    self.set_pin_dir(p, not p.on)
                body = p.kind in DESC_KINDS and e.pos[1] >= p.rect().y + sc(HDR)
                self.start_edit(p, 'desc' if body else 'title')
                return
            self.last_click = (p, now)
            if p in self.sel and len(self.sel) > 1:
                group = [q for q in self.parts if q in self.sel]
            else:
                if p not in self.sel:
                    self.sel.clear()
                group = [p]
            self.begin_part_drag(group, e.pos, p)
        else:
            self.drag = dict(kind='box', start=e.pos, cur=e.pos, moved=False,
                             add=bool(mods & (pygame.KMOD_CTRL | pygame.KMOD_SHIFT)))

    def on_motion(self, e):
        d = self.drag
        if not d:
            return
        if d['kind'] == 'pan':
            global CAMX, CAMY
            dx, dy = e.pos[0] - d['start'][0], e.pos[1] - d['start'][1]
            if abs(dx) + abs(dy) > 4:
                d['moved'] = True
            if d['moved']:
                CAMX = d['cam'][0] - dx / ZOOM
                CAMY = d['cam'][1] - dy / ZOOM
                self.dirty = True
            return
        if d['kind'] == 'part':
            if abs(e.pos[0] - d['start'][0]) + abs(e.pos[1] - d['start'][1]) > 4:
                d['moved'] = True
            if d['moved']:
                self.place_group(d, e.pos[0], e.pos[1])
        elif d['kind'] == 'box':
            d['cur'] = e.pos
            if abs(e.pos[0] - d['start'][0]) + abs(e.pos[1] - d['start'][1]) > 4:
                d['moved'] = True

    def on_up(self, e):
        d = self.drag
        if not d or d.get('carry') or d['kind'] == 'pan':
            return
        self.drag = None
        if d['kind'] == 'wire':
            hit = self.pin_at(e.pos)
            if hit and hit != d['a']:
                (pa, ia), (pb, ib) = d['a'], hit
                if self.add_wire(pa, ia, pb, ib):
                    self.dirty = True
        elif d['kind'] == 'box':
            if d['moved']:
                r = self.box_rect(d)
                hits = {p for p in self.parts if p.rect().colliderect(r)}
                self.sel = (self.sel | hits) if d['add'] else hits
            elif not d['add']:
                self.sel.clear()
        else:
            self.finish_part_drag(d, e.pos)

    def box_rect(self, d):
        (x0, y0), (x1, y1) = d['start'], d['cur']
        w = self.layout()['work']
        x0, x1 = max(w.x, min(x0, x1)), min(w.right, max(x0, x1))
        y0, y1 = max(w.y, min(y0, y1)), min(w.bottom, max(y0, y1))
        return pygame.Rect(x0, y0, max(0, x1 - x0), max(0, y1 - y0))

    # ------------------------------------------------------------ draw
    def label(self, surf, text, color, center, w=9999, f=None):
        t = (f or self.font).fit(text, color, w)
        surf.blit(t, t.get_rect(center=center))

    def draw_toast(self, surf, cx, y, maxw):
        f = self.ui_b
        ts = [f.fit(l, TEXT, maxw - 28) for l in wrap(f, self.toast[0], min(560, maxw - 28))]
        lh = f.get_linesize()
        tr = pygame.Rect(0, 0, max(t.get_width() for t in ts) + 28 if ts else 0, len(ts) * lh + 16)
        tr.midtop = (cx, y)
        rrect(surf, PANEL, tr, border_radius=3)
        rrect(surf, PART_LINE, tr, 1, border_radius=3)
        for i, t in enumerate(ts):
            surf.blit(t, t.get_rect(midtop=(cx, tr.y + 8 + i * lh)))

    def draw_grid(self, surf, lay):
        work = lay['work']
        surf.fill(PANEL)
        pygame.draw.rect(surf, BG, work)
        old = surf.get_clip()
        surf.set_clip(work)
        step = C * ZOOM
        i0 = int(CAMX // C)
        i1 = int((CAMX + work.w / ZOOM) // C) + 1
        j0 = int(CAMY // C)
        j1 = int((CAMY + work.h / ZOOM) // C) + 1
        xs = [(i % 4 == 0, round(VX0 + (i * C - CAMX) * ZOOM)) for i in range(i0, i1 + 1)]
        d = 2 if step >= 20 else 1
        for j in range(j0, j1 + 1):
            y, mj = round(VY0 + (j * C - CAMY) * ZOOM), j % 4 == 0
            if step < 9 and not mj:
                continue
            for mi, x in xs:
                if mi and mj:
                    surf.fill(GRID2, (x, y, d, d))
                elif step >= 9:
                    surf.fill(GRID, (x, y, d, d))
        surf.set_clip(old)

    def net_color(self, s):
        if not s:
            return FLOAT
        if len(s) == 2:
            return SHORT
        return ON if 1 in s else OFF

    @staticmethod
    def seg_rects(x0, y0, dw, dh, t):
        vl = (dh - 3 * t) // 2
        return [(x0 + t, y0, dw - 2 * t, t),                     # a
                (x0 + dw - t, y0 + t, t, vl),                    # b
                (x0 + dw - t, y0 + 2 * t + vl, t, vl),           # c
                (x0 + t, y0 + dh - t, dw - 2 * t, t),            # d
                (x0, y0 + 2 * t + vl, t, vl),                    # e
                (x0, y0 + t, t, vl),                             # f
                (x0 + t, y0 + t + vl, dw - 2 * t, t)]            # g

    def draw_7seg(self, surf, p, r):
        hdr = sc(HDR)
        x0, y0 = r.x + sc(34), r.y + hdr + sc(10)
        segs = self.seg_rects(x0, y0, sc(68), r.h - hdr - sc(10) - sc(28), sc(9))
        color = p.rgb or SEG_DEFAULT
        rrect(surf, (8, 8, 9), (x0 - sc(8), y0 - sc(6), sc(84), r.h - hdr - sc(26)), border_radius=max(2, sc(2)))
        for i, rect in enumerate(segs):
            pygame.draw.rect(surf, color if p.seg_glow[i] > 0 else SEG_OFF, rect)

    def draw_ind(self, surf, q, cell):
        # one lamp / display / digit shown inside a chip
        k = q.kind
        if k == '7SEG':
            w = int(min(cell.w - 4, (cell.h - 4) / 1.7))
            if w < 6:
                return
            h = int(w * 1.7)
            t = max(2, w // 5)
            segs = self.seg_rects(cell.centerx - w // 2, cell.centery - h // 2, w, h, t)
            color = q.rgb or SEG_DEFAULT
            for i, rect in enumerate(segs):
                pygame.draw.rect(surf, color if q.seg_glow[i] > 0 else SEG_OFF, rect)
            return
        side = min(cell.w, cell.h) - 4
        if side < 4:
            return
        box = pygame.Rect(0, 0, side, side)
        box.center = cell.center
        if k == 'LAMP':
            lit = q.glow > 0
            pygame.draw.rect(surf, LAMP_ON if lit else SEG_OFF, box)
        else:
            lit = q.glow > 0 and q.rgb
            pygame.draw.rect(surf, q.rgb if lit else SEG_OFF, box)
        pygame.draw.rect(surf, PART_LINE, box, 1)

    def draw_chip_body(self, surf, p, r, hdrh):
        n = len(p.inds)
        lp, rp = sc(p.lw * 7 + 10, 4), sc(p.rw * 7 + 10, 4)
        area = pygame.Rect(r.x + lp, r.y + hdrh + 3, r.w - lp - rp, r.h - hdrh - 6)
        if n == 0 or area.w < 8 or area.h < 8:
            return
        best, bc = -1, 1
        for cols in range(1, n + 1):
            rows = -(-n // cols)
            score = min(area.w / cols, area.h / rows / 1.7)
            if score > best:
                best, bc = score, cols
        cols, rows = bc, -(-n // bc)
        cw, ch = area.w / cols, area.h / rows
        for i, q in enumerate(p.inds):
            cx, cy = i % cols, i // cols
            self.draw_ind(surf, q, pygame.Rect(int(area.x + cx * cw), int(area.y + cy * ch),
                                               int(cw), int(ch)))

    def draw_part(self, surf, p, pcol):
        r = p.rect()
        k = p.kind
        editing = p is self.editing
        txt = ZOOM >= 0.55 and not ICON_MODE          # skip text when zoomed way out
        if k == 'LABEL':
            text = self.label_text(p)
            r = pygame.Rect(r.x, r.y, round(label_w(text) * C * ZOOM), r.h)
            if editing or not text.strip():
                pygame.draw.rect(surf, SEL if editing else FLOAT, r, 1)
            if txt:
                self.label(surf, text, SEL if editing and self.edit_fresh else TEXT, r.center, r.w, font('monob', zpx(16)))
            return
        hdrh = sc(HDR)
        tiny, desc = font('monob', zpx(11)), font('mono', zpx(11))      # text grows and shrinks with the part
        rad = max(2, sc(2))
        if k in ('DISPLAY', 'TOUCH'):
            rrect(surf, p.rgb if p.glow > 0 and p.rgb else PART_BG, r, border_radius=rad)
            rrect(surf, SEL if editing else (ON if p.flash > 0 else PART_LINE), r, 1, border_radius=rad)
        else:
            lit = (k == 'LAMP' and p.glow > 0) or k == 'SOURCE' or (k == 'SWITCH' and p.on) or (k == 'BUTTON' and p.flash > 0) \
                or (k in ('CLOCK', 'SR LATCH', 'NV LATCH', 'GATE', 'TOGGLE') and (p.out and (k != 'GATE' or p.drive))) \
                or (k in GATE_CODE and p.out)
            lit = bool(lit) and not ICON_MODE
            if k == 'LAMP' and lit:
                glow(surf, LAMP_ON, (r.centerx, r.y + hdrh + (r.h - hdrh) // 2), r.w * 1.25, 120)
            surf.blit(shade_img(r.w, r.h, (36, 36, 40) if lit else (29, 29, 32), (20, 20, 22)), r)
            hdr = pygame.Rect(r.x, r.y, r.w, hdrh)
            pygame.draw.rect(surf, (46, 46, 50), hdr)
            pygame.draw.rect(surf, cat_color(k), (r.x, r.y, sc(4, 2), hdrh))      # shade = kind of part
            if txt:
                text = self.label_text(p)
                if text.strip():
                    dx = sc(9) if k == 'GATE' else 0       # its third pin sits on the header
                    t = tiny.fit(text, SEL if editing and self.edit_fresh else TEXT, r.w - sc(12) - 2 * dx, 0.6)
                    surf.blit(t, t.get_rect(center=(hdr.centerx + sc(2) + dx, hdr.centery)))
            rrect(surf, SEL if editing else (150, 150, 156) if lit else PART_LINE, r, 1, border_radius=rad)
            cx, cy = r.centerx, r.y + hdrh + (r.h - hdrh) // 2
            col = ON if lit else (150, 150, 156)
            # a picture of what it does. a description you wrote yourself goes with it, or in its place if there's no room
            own = p.desc is not None or (k == 'SWITCH' and (p.desc_on if p.on else p.desc_off) is not None) or (editing and self.edit_field == 'desc')
            text = self.desc_text(p) if k in DESC_KINDS and txt and own else ''
            two, one = k in GATE_CODE and k not in ('NOT', 'BUF'), k in ('NOT', 'BUF')
            if two or one:
                im = gate_img(k, ZOOM, col, (24, 24, 26))
                surf.blit(im, im.get_rect(center=r.center))
            elif k == 'LAMP':
                q = max(3, sc(8 if text.strip() else 12))
                cy = r.bottom - q - sc(3) if text.strip() else cy
                disc(surf, LAMP_ON if lit else (40, 40, 43), (cx, cy), q)
                disc(surf, (255, 255, 255) if lit else (104, 104, 110), (cx, cy), q, max(1, sc(1.5)))
                if q > 5:
                    disc(surf, (255, 255, 255) if lit else (120, 120, 126), (cx - q // 3, cy - q // 3), max(1, q // 5))
            elif k in ('SR LATCH', 'NV LATCH') or (k == 'TOGGLE' and not text.strip()):
                b = pygame.Rect(0, 0, sc(26 if k != 'TOGGLE' else 20), sc(26 if k != 'TOGGLE' else 20))
                b.center = (cx, r.y + r.h // 2 if k != 'TOGGLE' else cy)
                rrect(surf, ON if lit else BG, b, border_radius=rad)
                rrect(surf, col, b, 1, border_radius=rad)
                if k == 'NV LATCH':
                    rrect(surf, col, b.inflate(sc(6), sc(6)), 1, border_radius=rad)       # second frame = remembers
                if b.w > 9:
                    t = font('monob', zpx(15 if k != 'TOGGLE' else 13)).render('1' if p.out and not ICON_MODE else '0', True, INK if lit else col)
                    surf.blit(t, t.get_rect(center=b.center))
                if txt:
                    for nm, i in (('S', 0), ('R', 1), ('Q', 2)) if k != 'TOGGLE' else (('T', 0), ('Q', 1)):
                        q = p.pin_pos(i)
                        t = tiny.render(nm, True, TEXT_DIM)
                        surf.blit(t, t.get_rect(center=(q[0] + sc(12) * (1 if i < len(p.d['pins']) - 1 else -1), q[1])))
            elif k in ('SOURCE', 'SWITCH', 'BUTTON', 'GATE', 'CLOCK', 'DELAY', 'EXTENDER', 'GAS IN', 'GAS OUT') and not (text.strip() and k in ('SOURCE', 'GATE')):
                im = part_img(k, ZOOM * (0.62 if text.strip() else 1), col, lit)
                y = r.bottom - im.get_height() if text.strip() else r.y + hdrh
                surf.blit(im, im.get_rect(midtop=(cx, y)))
                if txt and k not in ('SOURCE', 'SWITCH', 'BUTTON', 'GATE'):
                    n = f'link {p.pidx + 1}' if k.startswith('GAS') else f"{(PERIODS if k == 'CLOCK' else DPER)[p.pidx]} ticks"
                    t = tiny.fit(n, TEXT_DIM, r.w - sc(12))
                    surf.blit(t, t.get_rect(center=(cx, r.bottom - sc(9))))
            if text.strip():
                lh = sc(12)
                if two or one or k in ('SWITCH', 'BUTTON', 'LAMP', 'SR LATCH', 'NV LATCH'):
                    lines = [text]
                else:
                    lines = wrap(desc, text, r.w - sc(10))[:max(1, (r.h - hdrh - sc(4)) // lh)]
                y = r.bottom - sc(15) if two or one or 'LATCH' in k else r.y + hdrh + sc(2)
                for li, line in enumerate(lines):
                    t = desc.fit(line, SEL if editing and self.edit_fresh else TEXT_DIM, r.w - sc(8 if r.h > sc(60) else 15), 0.7)
                    surf.blit(t, t.get_rect(midtop=(cx, y + li * lh)))
            if k == 'PIN':
                a = sc(7)       # little arrow, signals always go left to right through a pin
                pygame.draw.polygon(surf, ON if p.on else TEXT_DIM,
                                    [(cx - a, cy - a), (cx + a, cy), (cx - a, cy + a)])
            elif k == '7SEG':
                self.draw_7seg(surf, p, r)
            elif k == 'SCOPE':
                scr = pygame.Rect(r.x + 4, r.y + hdrh + 3, r.w - 8, r.h - hdrh - 7)
                pygame.draw.rect(surf, (6, 6, 7), scr)
                if not ICON_MODE:
                    for i in range(1, 8):
                        x_ = scr.x + scr.w * i // 8
                        pygame.draw.line(surf, (26, 26, 28), (x_, scr.y), (x_, scr.bottom - 1))
                    for i in range(1, 4):
                        y_ = scr.y + scr.h * i // 4
                        pygame.draw.line(surf, (26, 26, 28), (scr.x, y_), (scr.right - 1, y_))
                tr = p.trace
                if tr is not None and len(tr) > 1 and scr.h > 6:
                    n_ = len(tr)
                    hi_y, lo_y = scr.y + 3, scr.bottom - 4
                    pts, last = [], None
                    for j in range(n_):
                        x_ = scr.x + 1 + j * (scr.w - 2) / (n_ - 1)
                        y_ = hi_y if tr[j] else lo_y
                        if last is not None and y_ != last:
                            pts.append((x_, last))
                        pts.append((x_, y_))
                        last = y_
                    pygame.draw.lines(surf, (70, 70, 75), False, pts, 3)
                    pygame.draw.lines(surf, ON, False, pts, 1)
                pygame.draw.rect(surf, PANEL_LINE, scr, 1)
            elif k == 'CHIP' and p.inds:
                self.draw_chip_body(surf, p, r, hdrh)
        # pins
        small = k in ('DISPLAY', 'TOUCH')
        o, i_ = (sc(7, 3), sc(3, 2)) if small else (sc(9, 4), sc(5, 2))
        for i in range(len(p.d['pins'])):
            q = p.pin_pos(i)
            c_ = pcol(p, i)
            if small:
                disc(surf, BG, q, o // 2 + 1)
            else:
                dx = p.d['pins'][i][0]
                side = dx in (0, p.d['w'])
                pad = pygame.Rect(0, 0, sc(11, 4) if side else sc(7, 3), sc(7, 3) if side else sc(11, 4))
                pad.center = q
                pygame.draw.rect(surf, BG, pad.inflate(2, 2))
                pygame.draw.rect(surf, (98, 98, 104), pad)
                pygame.draw.line(surf, (150, 150, 156), pad.topleft, (pad.right - 1, pad.y))
                if c_ == ON and not ICON_MODE:
                    glow(surf, (255, 255, 255), q, sc(13, 5), 120)
                disc(surf, BG, q, i_ // 2 + 2 if ZOOM > 0.6 else 1)
            disc(surf, c_, q, max(1 if ZOOM < 0.6 else 2, i_ // 2 + 1))
            if not txt:
                continue
            if k == '7SEG':
                if i < 7:
                    t = tiny.render(SEG_NAMES[i], True, TEXT_DIM)
                    surf.blit(t, t.get_rect(center=(q[0] + sc(11), q[1])))
                else:
                    t = tiny.render('RGB'[i - 7], True, TEXT_DIM)
                    surf.blit(t, t.get_rect(center=(q[0], q[1] - sc(10))))
            elif k == 'CHIP':
                t = tiny.fit(p.pnames[i], TEXT_DIM, r.w // 2 - sc(8))
                if p.d['pins'][i][2] == 'in':
                    surf.blit(t, t.get_rect(midleft=(q[0] + sc(7), q[1])))
                else:
                    surf.blit(t, t.get_rect(midright=(q[0] - sc(7), q[1])))

    # ------------------------------------------------------------ chrome: top bar, parts panel, script dock
    def layout(self):
        W, H = pygame.display.get_surface().get_size()
        rp = min(RPW, max(170, W // 3))
        dh = 0
        if self.dock_open:
            dh = max(130, min(self.dock_h, H - TOPH - STATH - 150))
        return dict(W=W, H=H, rp=rp, top=pygame.Rect(0, 0, W, TOPH),
                    right=pygame.Rect(W - rp, TOPH, rp, H - TOPH),
                    work=pygame.Rect(0, TOPH, W - rp, H - TOPH - STATH - dh), stat=pygame.Rect(0, H - STATH, W - rp, STATH),
                    dock=pygame.Rect(0, H - STATH - dh, W - rp, dh) if dh else None)

    def in_work(self, pos):
        return self.layout()['work'].collidepoint(pos)

    @staticmethod
    def nice(k):
        if k.startswith('CHIP: '):
            return k[6:]
        return PAL_NICE.get(k) or (k if k in GATES else k.capitalize())

    def pal_cats(self):
        out = []
        for name, kinds in PAL_CATS:
            ks = list(kinds)
            if name == 'CHIPS':
                ks += ['CHIP: ' + n for n in self.chip_defs]
            out.append((name, ks))
        return out

    def pal_layout(self, rp):
        q = self.search.strip().lower()
        pad, gap = 10, 6
        tw = (rp.w - 2 * pad - gap) // 2
        th = 86
        rows, y = [], 0
        for name, ks in self.pal_cats():
            if q:
                ks = [k for k in ks if q in self.nice(k).lower() or q in k.lower()]
                if not ks:
                    continue
            op = True if q else self.cat_open.get(name, True)
            rows.append(dict(t='hdr', cat=name, n=len(ks), open=op, rect=pygame.Rect(pad, y, rp.w - 2 * pad, 28)))
            y += 30
            if op:
                for i, k in enumerate(ks):
                    rows.append(dict(t='tile', kind=k, rect=pygame.Rect(pad + (i % 2) * (tw + gap), y + (i // 2) * (th + gap), tw, th)))
                y += -(-len(ks) // 2) * (th + gap)
            y += 4
        return rows, y

    def pal_geom(self, lay):
        rp = lay['right']
        search = pygame.Rect(rp.x + 10, rp.y + 38, rp.w - 20, 28)
        area = pygame.Rect(rp.x, rp.y + 74, rp.w, rp.h - 74 - 24)
        return search, area

    def pal_clamp(self, lay):
        rows, total = self.pal_layout(lay['right'])
        _, area = self.pal_geom(lay)
        self.pal_scroll = max(0, min(max(0, total - area.h), self.pal_scroll))
        return rows, total

    def part_icon(self, k, w, h):
        cd = self.chip_defs.get(k[6:]) if k.startswith('CHIP: ') else None
        key = (k, w, h, id(cd))
        s = self.icons.get(key)
        if s is not None:
            return s
        global CAMX, CAMY, ZOOM, VX0, VY0, ICON_MODE
        s = pygame.Surface((w, h), pygame.SRCALPHA)
        p = self.new_part(k)
        if p is not None:
            pw = (label_w(p.label or 'LABEL') if p.kind == 'LABEL' else p.d['w']) * C
            ph = p.d['h'] * C
            z = min((w - 12) / pw, (h - 10) / ph, 0.9)
            keep = (CAMX, CAMY, ZOOM, VX0, VY0)
            ZOOM, CAMX, CAMY = z, 0.0, 0.0
            VX0, VY0 = (w - pw * z) / 2, (h - ph * z) / 2
            ICON_MODE = True
            try:
                self.draw_part(s, p, lambda a, b: FLOAT)
            finally:
                ICON_MODE = False
                CAMX, CAMY, ZOOM, VX0, VY0 = keep
            tx = 'Aa' if k == 'LABEL' else ''
            if k.startswith('CHIP: '):
                tx = ''
            if tx:
                t = self.tiny.fit(tx, TEXT_DIM, w - 24)
                s.blit(t, t.get_rect(center=(w // 2, h // 2 + 5)))
        self.icons[key] = s
        return s

    # -- naming parts for the script
    def part_names(self):
        counts, out = {}, []
        for p in sorted(self.parts, key=lambda q: (q.gy, q.gx)):
            if p.kind == 'LABEL':
                continue
            counts[p.kind] = counts.get(p.kind, 0) + 1
            out.append((f'{p.kind}#{counts[p.kind]}', p))
        return out

    def find_parts(self, name):
        nm = name.strip().lower()
        m = re.fullmatch(r'(.+?)#(\d+)', nm)
        if m:
            kind = S_ALIAS.get(m.group(1).upper(), m.group(1).upper())
            want = f'{kind}#{int(m.group(2))}'.lower()
            return [p for d, p in self.part_names() if d.lower() == want]
        return [p for p in self.parts
                if nm in {x.lower() for x in (p.label, p.label_on, p.label_off) if x}]

    def part_value(self, p):
        find, drv = self.netstate()
        if p.kind == 'SOURCE':
            return True
        pins = p.d['pins']
        outs = [i for i, q in enumerate(pins) if q[2] == 'out']
        ins = [i for i, q in enumerate(pins) if q[2] == 'in']
        i = outs[0] if outs else (ins[0] if ins else None)
        if i is None:
            return False
        return drv.get(find(self.k(p, i))) == {1}

    def log_add(self, text, kind='info'):
        self.script_log.append((text, kind))
        del self.script_log[:-400]
        self.log_scroll = 0

    def script_run(self):
        if self.runner.active:
            self.runner.stop('restarted')
        self.ed.err = {}
        if not self.running:
            self.toggle_run()
        self.paused = False
        self.runner.start(self.ed.text())

    def script_stop(self):
        if self.runner.active:
            self.runner.stop('stopped')
        else:
            self.say('no script is running')

    def set_focus(self, what):
        # what: 'ed', 'search' or None
        self.ed.focus = what == 'ed'
        self.search_focus = what == 'search'
        if what:
            pygame.key.set_repeat(400, 35)
        elif not self.editing:
            pygame.key.set_repeat()

    # -- top bar
    def top_buttons(self, lay):
        W = lay['W']
        y, h = 7, 30
        compact = W < 940
        x0 = 10 if W < BRAND_W else 160
        b = [(pygame.Rect(x0, y, 84, h), 'noop', 'Circuits', 'seg_on'),
             (pygame.Rect(x0 + 88, y, 104, h), 'gas', 'Kiwi Utopia', 'seg')]
        cw = lay['work'].w
        x = x0 + 206 if W < BRAND_W else max(x0 + 214, (cw - 330) // 2 + 100)
        b.append((pygame.Rect(x, y, 92, h), 'run', 'Stop' if self.running else 'Run', 'primary'))
        x += 98
        b.append((pygame.Rect(x, y, 34, h), 'pause', '', 'pause'))
        x += 40
        b.append((pygame.Rect(x, y, 34, h), 'step', '', 'step'))
        x += 50
        b.append((pygame.Rect(x, y, 28, h), 'rate-', '', 'minus'))
        b.append((pygame.Rect(x + 28, y, 82, h), 'noop', f'{self.rate} Hz', 'label'))
        b.append((pygame.Rect(x + 110, y, 28, h), 'rate+', '', 'plus'))
        rx = W - 14
        for act, lab, kind, w in (('help', '', 'help', 34), ('script', '' if compact else 'Script', 'toggle', 34 if compact else 88)):
            rx -= w
            b.append((pygame.Rect(rx, y, w, h), act, lab, kind))
            rx -= 6
        return b

    def do_action(self, act):
        if act == 'run':
            self.toggle_run()
        elif act == 'pause':
            self.paused = not self.paused
        elif act == 'step':
            if not self.running:
                self.say('press Run first')
            else:
                self.paused = True
                for p in self.sim_parts:
                    p.glow = 0.0
                    p.seg_glow = [0.0] * 7
                if self.runner.active:
                    self.runner.before_tick()
                self.advance(1)
        elif act == 'rate-':
            self.rate = max(1, self.rate // 2)
            self.dirty = True
        elif act == 'rate+':
            self.rate = min(MAX_RATE, self.rate * 2)
            self.dirty = True
        elif act == 'script':
            self.dock_open = not self.dock_open
            if not self.dock_open:
                self.set_focus(None)
            self.dirty = True
        elif act == 'help':
            self.help_open = not self.help_open
        elif act == 'gas':
            if np is None:
                self.say('kiwi utopia needs numpy (pip install numpy)')
            else:
                self.mode = 'gas'
        elif act == 'chipsave':
            self.save_chip()
        elif act == 'script_run':
            self.script_run()
        elif act == 'script_stop':
            self.script_stop()
        elif act == 'script_example':
            name, text = S_EXAMPLES[self.ex_i % len(S_EXAMPLES)]
            self.ex_i += 1
            self.ed.snap('example')
            self.ed.set_text(text)
            self.ed.undo = []
            self.say(f'example: {name}')
            self.dirty = True
        elif act == 'log_clear':
            self.script_log = []

    # -- dock
    def dock_geom(self, dock):
        head = pygame.Rect(dock.x, dock.y, dock.w, 38)
        body = pygame.Rect(dock.x + 10, dock.y + 44, dock.w - 20, dock.h - 52)
        tabs = [(pygame.Rect(dock.x + 12 + i * 92, dock.y + 6, 86, 28), t) for i, t in enumerate(('SCRIPT', 'NAMES'))]
        btns, rx = [], dock.right - 12
        for act, lab, w in (('log_clear', 'Clear log', 84), ('script_example', 'Example', 80), ('script_stop', 'Stop', 64), ('script_run', 'Run script', 116)):
            if dock.w < 620 and act in ('log_clear', 'script_example'):
                continue
            rx -= w
            btns.append((pygame.Rect(rx, dock.y + 6, w, 28), act, lab))
            rx -= 6
        lw = max(180, int(body.w * 0.36))
        ed = pygame.Rect(body.x, body.y, body.w - lw - 10, body.h)
        lg = pygame.Rect(ed.right + 10, body.y, lw, body.h)
        return head, body, tabs, btns, ed, lg

    def names_layout(self, body):
        rows, x, y, rh = [], 0, 0, 28
        for d, p in self.part_names():
            shown = p.label or p.label_on or p.label_off or d
            tag = d if shown != d else ''
            t = (shown + ('   ' + tag if tag else ''))
            w = min(body.w, self.ui_s.size(t)[0] + 22)
            if x + w > body.w and x:
                x, y = 0, y + rh + 6
            rows.append((pygame.Rect(body.x + x, body.y + y, w, rh), d, p, t))
            x += w + 6
        return rows, y + rh

    def log_lines(self, w):
        out = []
        for text, kind in self.script_log:
            for i, ln in enumerate(wrap(self.ui_s, text, w - 16) or ['']):
                out.append((('   ' if i else '') + ln, kind))
        return out

    def ed_colors(self):
        return dict(bg=BG, gut=PANEL, run=(58, 58, 62), errbg=(62, 24, 24), cur=(22, 22, 24), sel=(66, 66, 72), dim=(96, 96, 102),
                    err=SHORT, cmt=(108, 108, 114), cmd=(255, 255, 255), str=(190, 190, 196), num=(205, 205, 210),
                    kw=(230, 230, 234), name=(178, 178, 184), caret=(255, 255, 255))

    # -- events for all the chrome. True = used up
    def ui_event(self, e):
        lay = self.layout()
        ed = self.ed
        if self.help_open:
            if e.type in (pygame.MOUSEBUTTONDOWN, pygame.KEYDOWN):
                self.help_open = False
            return e.type != pygame.MOUSEMOTION
        if e.type == pygame.KEYDOWN:
            if self.editing:
                return False
            ctrl = bool(e.mod & pygame.KMOD_CTRL)
            if ed.focus:
                if ctrl and e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.script_run()
                else:
                    ed.key(e)
                    self.dirty = True
                return True
            if self.search_focus:
                if e.key == pygame.K_BACKSPACE:
                    self.search = self.search[:-1]
                elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.set_focus(None)
                elif e.unicode and e.unicode.isprintable():
                    self.search = (self.search + e.unicode)[:24]
                self.pal_scroll = 0
                return True
            if ctrl and e.key == pygame.K_f:
                self.set_focus('search')
                return True
            if e.key == pygame.K_F1:
                self.help_open = True
                return True
            if e.key == pygame.K_BACKQUOTE:
                self.do_action('script')
                return True
            if ctrl and e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.dock_open = True
                self.script_run()
                return True
            return False
        pos = getattr(e, 'pos', None)
        if e.type == pygame.MOUSEWHEEL:
            pos = pygame.mouse.get_pos()
            if lay['right'].collidepoint(pos):
                rows, total = self.pal_layout(lay['right'])
                _, area = self.pal_geom(lay)
                self.pal_scroll = max(0, min(max(0, total - area.h), self.pal_scroll - e.y * 40))
                return True
            if lay['dock'] and lay['dock'].collidepoint(pos):
                head, body, tabs, btns, edr, lg = self.dock_geom(lay['dock'])
                if self.dock_tab == 'SCRIPT' and edr.collidepoint(pos):
                    ed.wheel(e.y, edr)
                elif self.dock_tab == 'SCRIPT' and lg.collidepoint(pos):
                    self.log_scroll = max(0, self.log_scroll + e.y * 2)
                elif self.dock_tab == 'NAMES':
                    self.names_scroll = max(0, self.names_scroll - e.y * 30)
                return True
            return lay['top'].collidepoint(pos)
        if e.type == pygame.MOUSEMOTION:
            if self.dock_drag == 'resize':
                self.dock_h = lay['H'] - STATH - e.pos[1]
                return True
            if self.dock_drag == 'ed' and lay['dock']:
                ed.drag(e.pos, self.dock_geom(lay['dock'])[4])
                return True
            return False
        if e.type == pygame.MOUSEBUTTONUP and e.button == 1:
            if self.dock_drag:
                self.dock_drag = None
                return True
            return False
        if e.type != pygame.MOUSEBUTTONDOWN or e.button != 1:
            if e.type == pygame.MOUSEBUTTONDOWN and (lay['right'].collidepoint(pos) or lay['top'].collidepoint(pos)
                                                    or (lay['dock'] and lay['dock'].collidepoint(pos))):
                return True
            return False
        if self.drag and self.drag.get('carry'):
            return False
        pos = e.pos
        if lay['top'].collidepoint(pos):
            self.set_focus(None)
            for r, act, _, _ in self.top_buttons(lay):
                if r.collidepoint(pos):
                    self.do_action(act)
                    break
            return True
        dock = lay['dock']
        if dock and (dock.collidepoint(pos) or abs(pos[1] - dock.y) <= 3 and pos[0] < dock.right):
            if abs(pos[1] - dock.y) <= 3:
                self.dock_drag = 'resize'
                return True
            head, body, tabs, btns, edr, lg = self.dock_geom(dock)
            for r, t in tabs:
                if r.collidepoint(pos):
                    self.dock_tab = t
                    self.set_focus(None)
                    return True
            for r, act, _ in btns:
                if r.collidepoint(pos) and (act != 'log_clear' or self.dock_tab == 'SCRIPT'):
                    self.do_action(act)
                    return True
            if self.dock_tab == 'SCRIPT':
                if edr.collidepoint(pos):
                    self.set_focus('ed')
                    ed.click(pos, edr, bool(pygame.key.get_mods() & pygame.KMOD_SHIFT))
                    self.dock_drag = 'ed'
                else:
                    self.set_focus(None)
            else:
                self.set_focus(None)
                rows, total = self.names_layout(body)
                for r, d, p, t in rows:
                    if r.move(0, -self.names_scroll).collidepoint(pos):
                        name = p.label or p.label_on or p.label_off or d
                        ins = f'"{name}"' if ' ' in name else name
                        self.dock_tab = 'SCRIPT'
                        self.set_focus('ed')
                        ed.snap('name')
                        ed.insert(ins)
                        self.dirty = True
                        break
            return True
        rp = lay['right']
        if rp.collidepoint(pos):
            search, area = self.pal_geom(lay)
            if search.collidepoint(pos):
                self.set_focus('search')
                return True
            self.set_focus(None)
            if area.collidepoint(pos):
                rows, total = self.pal_clamp(lay)
                for row in rows:
                    r = row['rect'].move(area.x, area.y - self.pal_scroll)
                    if not r.collidepoint(pos):
                        continue
                    if row['t'] == 'hdr':
                        if row['cat'] == 'CHIPS' and pos[0] > r.right - 78:
                            self.save_chip()
                        else:
                            self.cat_open[row['cat']] = not row['open']
                        return True
                    if self.running:
                        self.say('stop the run to add parts')
                        return True
                    p = self.new_part(row['kind'])
                    if p is None:
                        return True
                    d = dict(kind='part', parts=[p], rel=[(0, 0)],
                             ox=p.d['w'] * C * ZOOM // 2, oy=p.d['h'] * C * ZOOM // 2, start=pos,
                             moved=True, new=True, carry=False, hit=None, orig=None)
                    self.place_group(d, *pos)
                    self.parts.append(p)
                    self.topo_key = None
                    self.sel.clear()
                    self.drag = d
                    return True
            return True
        if lay['work'].collidepoint(pos):
            self.set_focus(None)
        return False

    # -- drawing
    def draw_icon(self, surf, name, r, color):
        if name == 'help':
            t = self.ui_b.render('?', True, color)
        else:
            t = icon_img(name, tuple(color))
        surf.blit(t, t.get_rect(center=r.center))

    def draw_btn(self, surf, r, label, kind, mp, active=False, icon=None):
        hov = r.collidepoint(mp)
        if kind == 'primary':
            fill = SHORT if self.running else ON
            if hov:
                fill = tuple(int(c * 0.86) for c in fill)
            rrect(surf, fill, r, border_radius=3)
            t = self.ui_b.fit(label, INK, r.w - 42)
            x = r.centerx - (t.get_width() + 20) // 2
            self.draw_icon(surf, 'stop' if self.running else 'play', pygame.Rect(x - 3, r.y, 20, r.h), INK)
            surf.blit(t, t.get_rect(midleft=(x + 20, r.centery)))
            return
        if kind == 'label':
            t = self.ui.fit(label, TEXT, r.w - 4)
            surf.blit(t, t.get_rect(center=r.center))
            return
        on = active or kind == 'seg_on'
        if on or hov:
            rrect(surf, ACTIVE if on else CARD_HI, r, border_radius=3)
        if kind == 'toggle' and not on:
            rrect(surf, PANEL_LINE, r, 1, border_radius=3)
        col = TEXT if on or hov or (icon and not label) else TEXT_DIM
        if icon:
            self.draw_icon(surf, icon, pygame.Rect(r.x + 4, r.y, 24, r.h) if label else r, col)
        if label:
            t = self.ui.fit(label, col, r.w - (36 if icon else 12))
            surf.blit(t, t.get_rect(center=(r.centerx + (11 if icon else 0), r.centery)))

    def draw_groups(self, surf, btns):
        # a shared frame behind buttons that belong together: the two tabs, - speed +
        for a, b in (('noop', 'gas'), ('tab_circuit', 'noop'), ('rate-', 'rate+'), ('speed-', 'speed+')):
            u = [q for q, act, _, kd in btns if act in (a, b) and (kd.startswith('seg') or kd in ('minus', 'plus'))]
            if len(u) == 2:
                rrect(surf, CARD, u[0].union(u[1]).inflate(4, 4) if a in ('noop', 'tab_circuit') else u[0].union(u[1]), border_radius=4)

    def draw_status(self, surf, rc, left, right):
        # thin line of facts under the workspace. left and right: [(text, color)]
        pygame.draw.rect(surf, PANEL, rc)
        pygame.draw.line(surf, PANEL_LINE, rc.topleft, (rc.right - 1, rc.y))
        x, end = rc.x + 12, rc.right - 12
        for t, col in reversed(right):
            if end - x < 60:
                break
            t = self.ui_s.fit(t, col, min(end - x, rc.w * 2 // 3))
            end -= t.get_width()
            surf.blit(t, t.get_rect(midleft=(end, rc.centery)))
            end -= 18
        for t, col in left:
            if end - x < 40:
                break
            t = self.ui_s.fit(t, col, end - x)
            surf.blit(t, t.get_rect(midleft=(x, rc.centery)))
            x += t.get_width() + 18

    def draw_top(self, surf, lay, mp):
        top = lay['top']
        pygame.draw.rect(surf, PANEL, top)
        pygame.draw.line(surf, PANEL_LINE, (0, top.bottom - 1), (top.right, top.bottom - 1))
        if lay['W'] >= BRAND_W:
            draw_brand(surf, top)
        btns = self.top_buttons(lay)
        self.draw_groups(surf, btns)
        for r, act, label, kind in btns:
            icon = {'pause': 'pause', 'step': 'step', 'minus': 'minus', 'plus': 'plus', 'help': 'help',
                    'toggle': 'script'}.get(kind)
            active = (kind == 'pause' and self.paused) or (kind == 'toggle' and self.dock_open) \
                or (kind == 'help' and self.help_open)
            self.draw_btn(surf, r, label, kind, mp, active, icon)
        if self.runner.active:
            st, col = 'Script running', SEL
        elif self.running:
            st, col = ('Running, compiled' if self.cmp else 'Running'), TEXT
        else:
            st, col = 'Editing', TEXT_DIM
        if self.paused and self.running:
            st, col = 'Paused', SEL
        n, m = len(self.parts), len(self.wires)
        left = [(st, col), (f'{n} part{"s" * (n != 1)}', TEXT_DIM), (f'{m} wire{"s" * (m != 1)}', TEXT_DIM)]
        if self.sel:
            left.append((f'{len(self.sel)} selected', SEL))
        self.draw_status(surf, lay['stat'], left, [(f'{ZOOM * 100:.0f}%', TEXT_DIM)])

    def draw_right(self, surf, lay, mp):
        rp = lay['right']
        pygame.draw.rect(surf, PANEL, rp)
        pygame.draw.line(surf, PANEL_LINE, (rp.x, rp.y), (rp.x, rp.bottom))
        t = self.ui_h.render('Parts', True, TEXT)
        surf.blit(t, (rp.x + 14, rp.y + 8))
        search, area = self.pal_geom(lay)
        rrect(surf, BG, search, border_radius=3)
        rrect(surf, ON if self.search_focus else PANEL_LINE, search, 1, border_radius=3)
        if self.search or self.search_focus:
            s = self.ui.render(self.ui.tail(self.search, search.w - 42) + ('|' if self.search_focus and (pygame.time.get_ticks() // 450) % 2 == 0 else ''), True, TEXT)
        else:
            s = self.ui.fit('Search parts', TEXT_DIM, search.w - 36)
        self.draw_icon(surf, 'search', pygame.Rect(search.x + 5, search.y, 20, search.h), TEXT_DIM)
        surf.blit(s, (search.x + 28, search.centery - s.get_height() // 2))
        rows, total = self.pal_clamp(lay)
        old = surf.get_clip()
        surf.set_clip(area.clip(old))
        for row in rows:
            r = row['rect'].move(area.x, area.y - self.pal_scroll)
            if r.bottom < area.y or r.top > area.bottom:
                continue
            if row['t'] == 'hdr':
                col = TEXT_DIM
                self.draw_icon(surf, 'open' if row['open'] else 'shut', pygame.Rect(r.x - 3, r.y, 20, r.h), col)
                s = self.ui_s.fit(row['cat'], col, r.w - (130 if row['cat'] == 'CHIPS' else 56))
                surf.blit(s, (r.x + 18, r.centery - s.get_height() // 2))
                n = self.ui_s.render(str(row['n']), True, col)
                if row['cat'] == 'CHIPS':
                    b = pygame.Rect(r.right - 74, r.y + 2, 74, r.h - 4)
                    rrect(surf, CARD_HI if b.collidepoint(mp) else CARD, b, border_radius=3)
                    rrect(surf, PANEL_LINE, b, 1, border_radius=3)
                    s2 = self.ui_s.fit('save chip', TEXT, b.w - 10)
                    surf.blit(s2, s2.get_rect(center=b.center))
                    surf.blit(n, (b.x - n.get_width() - 8, r.centery - n.get_height() // 2))
                else:
                    surf.blit(n, (r.right - n.get_width() - 4, r.centery - n.get_height() // 2))
                continue
            hov = r.collidepoint(mp) and area.collidepoint(mp)
            rrect(surf, CARD_HI if hov else CARD, r, border_radius=3)
            if hov:
                rrect(surf, PART_LINE, r, 1, border_radius=3)
            ic = self.part_icon(row['kind'], r.w - 8, 54)
            surf.blit(ic, (r.x + 4, r.y + 4))
            nm = self.nice(row['kind'])
            s = self.ui_s.fit(nm, TEXT if hov else (196, 196, 202), r.w - 10)
            surf.blit(s, s.get_rect(midtop=(r.centerx, r.y + 62)))
        surf.set_clip(old)
        if total > area.h:
            th = max(24, int(area.h * area.h / total))
            ty = area.y + int((area.h - th) * self.pal_scroll / max(1, total - area.h))
            rrect(surf, PANEL_LINE, (rp.right - 5, ty, 3, th), border_radius=2)
        ct = self.ui_s.fit(BRAND, TEXT_DIM, rp.w - 28, 0.6)
        surf.blit(ct, (rp.x + 14, rp.bottom - 20))

    def draw_dock(self, surf, lay, mp):
        dock = lay['dock']
        if not dock:
            return
        pygame.draw.rect(surf, PANEL, dock)
        pygame.draw.line(surf, PANEL_LINE, (dock.x, dock.y), (dock.right, dock.y))
        pygame.draw.line(surf, ON if self.dock_drag == 'resize' else PANEL_LINE, (dock.centerx - 18, dock.y + 1), (dock.centerx + 18, dock.y + 1), 3)
        head, body, tabs, btns, edr, lg = self.dock_geom(dock)
        for r, t in tabs:
            on = t == self.dock_tab
            s = self.ui_b.fit(t.title(), ON if on else TEXT_DIM, r.w - 10)
            surf.blit(s, s.get_rect(center=r.center))
            if on:
                pygame.draw.line(surf, ON, (r.x + 14, r.bottom + 2), (r.right - 14, r.bottom + 2), 2)
        for r, act, lab in btns:
            if act == 'log_clear' and self.dock_tab != 'SCRIPT':
                continue
            if act == 'script_run':
                fill = ON if not self.runner.active else SEL
                if r.collidepoint(mp):
                    fill = tuple(int(c * 0.86) for c in fill)
                rrect(surf, fill, r, border_radius=3)
                self.draw_icon(surf, 'play', pygame.Rect(r.x + 4, r.y, 24, r.h), INK)
                s = self.ui_b.fit('Restart' if self.runner.active else lab, INK, r.w - 38)
                surf.blit(s, s.get_rect(midleft=(r.x + 30, r.centery)))
            else:
                rrect(surf, CARD_HI if r.collidepoint(mp) else CARD, r, border_radius=3)
                rrect(surf, PANEL_LINE, r, 1, border_radius=3)
                s = self.ui.fit(lab, TEXT, r.w - 12)
                surf.blit(s, s.get_rect(center=r.center))
        if self.dock_tab == 'SCRIPT':
            self.ed.font = self.edf
            self.ed.draw(surf, edr, self.ed_colors())
            rrect(surf, PANEL_LINE, edr, 1, border_radius=3)
            rrect(surf, BG, lg, border_radius=3)
            rrect(surf, PANEL_LINE, lg, 1, border_radius=3)
            old = surf.get_clip()
            surf.set_clip(lg.inflate(-2, -2).clip(old))
            lines = self.log_lines(lg.w)
            lh = 16
            vis = max(1, (lg.h - 12) // lh)
            self.log_scroll = max(0, min(max(0, len(lines) - vis), self.log_scroll))
            end = len(lines) - self.log_scroll
            show = lines[max(0, end - vis):end]
            cols = {'info': TEXT_DIM, 'ok': OFF, 'fail': SHORT, 'err': SHORT, 'print': TEXT}
            if not lines:
                s = self.ui_s.fit('Output shows up here', TEXT_DIM, lg.w - 20)
                surf.blit(s, (lg.x + 10, lg.y + 8))
            for i, (txt, kind) in enumerate(show):
                s = self.ui_s.fit(txt, cols.get(kind, TEXT), lg.w - 16)
                surf.blit(s, (lg.x + 8, lg.y + 6 + i * lh))
            surf.set_clip(old)
        else:
            rows, total = self.names_layout(body)
            self.names_scroll = max(0, min(max(0, total - body.h), self.names_scroll))
            old = surf.get_clip()
            surf.set_clip(body.clip(old))
            if not rows:
                s = self.ui.fit('no parts yet, add some and their names show up here', TEXT_DIM, body.w - 8)
                surf.blit(s, (body.x + 4, body.y + 6))
            for r, d, p, t in rows:
                r = r.move(0, -self.names_scroll)
                if r.bottom < body.y or r.y > body.bottom:
                    continue
                hov = r.collidepoint(mp)
                rrect(surf, CARD_HI if hov else CARD, r, border_radius=3)
                rrect(surf, PART_LINE if hov else PANEL_LINE, r, 1, border_radius=3)
                s = self.ui_s.fit(t, TEXT, r.w - 12)
                surf.blit(s, s.get_rect(center=r.center))
            surf.set_clip(old)

    def draw_help(self, surf, lay):
        W, H = lay['W'], lay['H']
        dim = pygame.Surface((W, H), pygame.SRCALPHA)
        dim.fill((*DIM, 150))
        surf.blit(dim, (0, 0))
        box = pygame.Rect(0, 0, min(W - 40, 860), min(H - 40, 590))
        box.center = (W // 2, H // 2)
        rrect(surf, PANEL, box, border_radius=4)
        rrect(surf, PART_LINE, box, 1, border_radius=4)
        half = box.w // 2
        s = self.ui_h.render('Controls', True, TEXT)
        surf.blit(s, (box.x + 24, box.y + 18))
        s = self.ui_h.render('Script commands', True, TEXT)
        surf.blit(s, (box.x + half + 10, box.y + 18))
        lh = min(20, (box.h - 96) / max(len(HELP2), len(S_HELP)))
        for i, (a, b) in enumerate(HELP2):
            y = box.y + 54 + int(i * lh)
            surf.blit(self.ui_s.fit(a, ON, 122), (box.x + 24, y))
            surf.blit(self.ui_s.fit(b, TEXT_DIM, half - 24 - 128 - 6), (box.x + 24 + 128, y))
        y = box.y + 54
        for i, (a, b) in enumerate(S_HELP):
            surf.blit(self.edf.fit(a, ON, 140 if b else half - 30), (box.x + half + 10, y + int(i * lh)))
            surf.blit(self.ui_s.fit(b, TEXT_DIM, half - 30 - 150), (box.x + half + 10 + 150, y + int(i * lh)))
        s = self.ui_s.render('click anywhere to close', True, TEXT_DIM)
        surf.blit(s, s.get_rect(midbottom=(box.centerx, box.bottom - 12)))

    def draw(self, surf):
        W, H = surf.get_size()
        lay = self.layout()
        work = lay['work']
        self.draw_grid(surf, lay)
        surf.set_clip(work)
        find, drv = self.netstate()
        mp = pygame.mouse.get_pos()

        k_ = self.k

        def pcol(p, i):
            return self.net_color(drv.get(find(k_(p, i))))

        # wires
        hot = []
        for wi, (pa, ia, pb, ib) in enumerate(self.wires):
            pts = self.wire_screen(self.wires[wi])
            s = drv.get(self.wsrc[wi]) if wi < len(self.wsrc) else None
            color = self.net_color(s)
            if len(s or ()) < 2:
                color = self.tint(self.wires[wi], 'float' if not s else ('on' if 1 in s else 'off'))
            w = 1 if not s else (2 if s == {0} else 3)
            if w == 3 and ZOOM >= 0.5:
                draw_wire(surf, pts, tuple(int(c * 0.2) for c in color), 7)
                hot.append(pts)
            draw_wire(surf, pts, color, w)
        if self.running and len(hot) < 200:
            for pts in hot:
                n = poly_len(pts)
                d = self.anim * 90 % 80
                while d < n:
                    q = point_at(pts, d)
                    if work.collidepoint(q):
                        disc(surf, (255, 255, 255), q, 3)
                    d += 80

        if self.drag and self.drag['kind'] == 'wire':
            pa, ia = self.drag['a']
            draw_wire(surf, wire_pts(pa.pin_pos(ia), mp), PREVIEW, 2)

        view = work
        for p in self.parts:
            if p.rect().colliderect(view):
                self.draw_part(surf, p, pcol)

        for p in self.sel:
            rrect(surf, SEL, p.rect().inflate(6, 6), 2, border_radius=max(2, sc(3)))

        # red tint on dragged parts that are over something (can't be placed there)
        d = self.drag
        if d and d['kind'] == 'part':
            gs = set(d['parts'])
            orects = [q.rect() for q in self.parts if q not in gs]
            for p in d['parts']:
                r = p.rect()
                if r.collidelist(orects) != -1:
                    tint = pygame.Surface(r.size, pygame.SRCALPHA)
                    tint.fill((220, 40, 40, 120))
                    surf.blit(tint, r.topleft)
        elif d and d['kind'] == 'box' and d['moved']:
            r = self.box_rect(d)
            tint = pygame.Surface(r.size, pygame.SRCALPHA)
            tint.fill((*SEL, 36))
            surf.blit(tint, r.topleft)
            pygame.draw.rect(surf, SEL, r, 1)

        surf.set_clip(None)
        self.draw_right(surf, lay, mp)
        self.draw_dock(surf, lay, mp)
        self.draw_top(surf, lay, mp)

        # pin label on hover
        if work.collidepoint(mp) and not (d and d['kind'] in ('part', 'box')) and not self.help_open:
            hit = self.pin_at(mp)
            if hit:
                p, i = hit
                t = self.small.fit(f"{p.label if p.kind == 'CHIP' else p.kind} {pin_name(p, i)}", TEXT, 420)
                w, h = t.get_width() + 10, t.get_height() + 6
                x, y = mp[0] + 14, mp[1] + 14
                if x + w > W:
                    x = mp[0] - w - 6
                if y + h > H:
                    y = mp[1] - h - 6
                rrect(surf, PANEL, (x, y, w, h), border_radius=3)
                rrect(surf, PART_LINE, (x, y, w, h), 1, border_radius=3)
                surf.blit(t, (x + 5, y + 3))

        if self.toast[0] and time.time() < self.toast[1]:
            self.draw_toast(surf, work.centerx, work.y + 12, work.w - 24)

        if self.help_open:
            self.draw_help(surf, lay)
        if self.namebox:
            self.draw_namebox(surf)

        u = self.updater
        if u and u.modal():
            dim = pygame.Surface((W, H), pygame.SRCALPHA)
            dim.fill((*DIM, 170))
            surf.blit(dim, (0, 0))
            box, btn = self.modal_rects(W, H)
            rrect(surf, PANEL, box, border_radius=4)
            rrect(surf, PANEL_LINE, box, 1, border_radius=4)
            self.label(surf, 'Updating' if u.state == 'installing' else 'Updated' if u.news else 'Update', TEXT, (box.centerx, box.y + 26), f=self.ui_h)
            if u.state == 'installing':
                self.label(surf, 'getting the new version...', TEXT, (box.centerx, box.centery), box.w - 40, self.ui)
            elif u.news:
                y = box.y + 56
                if self.modal_img:
                    if u.scaled is None or u.scaled.get_size() != self.modal_img.size:
                        u.scaled = pygame.transform.smoothscale(u.picture(), self.modal_img.size)
                    surf.blit(u.scaled, self.modal_img)
                    pygame.draw.rect(surf, PART_LINE, self.modal_img.inflate(2, 2), 1)
                    y = self.modal_img.bottom + 22
                else:
                    self.label(surf, 'What changed', TEXT_DIM, (box.centerx, y + 6), f=self.ui_s)
                    y += 32
                for i, (line, title) in enumerate(self.update_text(box.w - 40)):
                    self.label(surf, line, ON if title else TEXT_DIM, (box.centerx, y + i * 20), box.w - 40, self.ui_b if title else self.ui)
            else:
                self.label(surf, 'Update failed, keeping this version', TEXT, (box.centerx, box.y + 70), f=self.ui_b)
                for i, line in enumerate(wrap(self.font, u.message, box.w - 40)[:2]):
                    self.label(surf, line, TEXT_DIM, (box.centerx, box.y + 96 + i * 20), box.w - 40, self.ui)
            if u.state != 'installing':
                rrect(surf, ON, btn, border_radius=3)
                self.label(surf, 'OK', INK, btn.center, f=self.ui_b)


# ---------------------------------------------------------------- kiwi utopia (gas lab)
GW, GH = 224, 152           # gas grid size in cells
G_SPECIES = ['N2', 'O2', 'H2', 'C3H8', 'CH4', 'CO2', 'H2O', 'He',
             'Ar', 'Ne', 'NH3', 'CO', 'C4H10', 'C2H2', 'C2H5OH', 'Cl2', 'SF6', 'C12H26', 'PLASMA']
G_IDX = {s: i for i, s in enumerate(G_SPECIES)}
G_MASS = [28, 32, 2, 44, 16, 44, 18, 4, 40, 20, 17, 28, 58, 26, 46, 71, 146, 170, 2]                 # g/mol
G_CV = [2.5, 2.5, 2.5, 8.0, 3.3, 3.5, 3.0, 1.5, 1.5, 1.5, 3.4, 2.5, 10.5, 4.0, 8.0, 3.1, 10.0, 14.0, 1.5]         # heat capacity, in units of R
G_COLOR = [(34, 35, 38), (84, 87, 94), (130, 70, 190), (170, 145, 40), (60, 140, 85),
           (110, 110, 110), (90, 150, 180), (180, 100, 150),
           (120, 90, 200), (230, 90, 110), (200, 215, 110), (150, 120, 90), (205, 130, 60),
           (240, 190, 90), (190, 120, 170), (150, 200, 60), (90, 205, 190), (200, 150, 40), (190, 70, 255)]
G_NICE = {'N2': 'N2', 'O2': 'O2', 'H2': 'H2', 'C3H8': 'propane', 'CH4': 'methane',
          'CO2': 'CO2', 'H2O': 'steam', 'He': 'He', 'Ar': 'argon', 'Ne': 'neon', 'NH3': 'ammonia',
          'CO': 'CO', 'C4H10': 'butane', 'C2H2': 'acetylene', 'C2H5OH': 'ethanol', 'Cl2': 'chlorine',
          'SF6': 'SF6', 'C12H26': 'diesel', 'PLASMA': 'plasma'}
# fuel: (O2 needed per fuel, products, heat released / R per mol, activation temp K)
G_FUELS = {'H2': (0.5, {'H2O': 1}, 29100, 7000),
           'C3H8': (5, {'CO2': 3, 'H2O': 4}, 245800, 8500),
           'CH4': (2, {'CO2': 1, 'H2O': 2}, 96460, 9500),
           'CO': (0.5, {'CO2': 1}, 34000, 8500),
           'C4H10': (6.5, {'CO2': 4, 'H2O': 5}, 346000, 8500),
           'C2H2': (2.5, {'CO2': 2, 'H2O': 1}, 156000, 7000),
           'C2H5OH': (3, {'CO2': 2, 'H2O': 3}, 153600, 9000),
           'NH3': (0.75, {'N2': 0.5, 'H2O': 1.5}, 38000, 11000),
           'C12H26': (18.5, {'CO2': 12, 'H2O': 13}, 854000, 4500)}      # diesel: low activation, lights from compression heat alone
G_AIR = {'N2': 0.79, 'O2': 0.21}
# solid kinds: (name, strength in atm per cell of thickness (0 = never breaks), color)
G_SOLIDS = [None, ('WALL', 60, (164, 164, 170)), ('STEEL', 0, (108, 109, 115)),
            ('GLASS', 4, (150, 210, 225)), ('IGNITER', 60, (235, 125, 30)),
            ('VALVE', 0, (200, 60, 60)), ('SENSOR', 60, (150, 90, 200)),
            ('FILTER', 0, (120, 200, 190)), ('CHECK VALVE', 0, (205, 175, 60)),
            ('HEATER', 60, (240, 90, 40)), ('COOLER', 60, (80, 170, 240)),
            ('PUMP', 0, (90, 200, 90)), ('SOURCE', 60, (230, 230, 110)),
            ('VENT', 60, (70, 70, 80)), ('LINK', 60, (235, 235, 245)),
            ('RELIEF VALVE', 0, (215, 110, 170)), ('EXCHANGER', 60, (150, 152, 168)),
            ('TURBINE', 60, (215, 205, 90)), ('URANIUM', 60, (110, 190, 70)),
            ('CONTROL ROD', 60, (70, 72, 92)), ('MAGNET', 60, (176, 62, 84))]
G_WALL, G_STEEL, G_GLASS, G_IGNITER, G_VALVE, G_SENSOR = 1, 2, 3, 4, 5, 6
G_FILTER, G_CHECK, G_HEATER, G_COOLER, G_PUMP, G_SOURCE, G_VENT, G_LINK = 7, 8, 9, 10, 11, 12, 13, 14
G_RELIEF, G_EXCH, G_TURB = 15, 16, 17
G_TOUGH = (G_VALVE, G_FILTER, G_CHECK, G_PUMP, G_RELIEF)      # these never break
G_URAN, G_CTRL, G_MAGNET = 18, 19, 20
G_LINKABLE = (G_VALVE, G_IGNITER, G_CTRL, G_MAGNET)     # parts a sensor / circuit link can drive
G_LINK_MATS = ('VALVE', 'IGNITER', 'CONTROL ROD', 'MAGNET')
G_THERM = (G_EXCH, G_URAN, G_CTRL)      # solid parts that keep their own temperature and trade heat with the gas
G_THERM_C = np.zeros(256, np.float32)
G_THERM_C[G_EXCH], G_THERM_C[G_URAN], G_THERM_C[G_CTRL] = 3.0, 6.0, 3.0
G_LIQ_C = 9.0           # heat capacity of liquid water per unit
G_REACT = dict(D=0.22, LOSS=0.012, ABS_W=0.01, ROD=0.9, K=3.4, GAIN=0.3, F0=0.38, DOPP=5000.0, PHI_MAX=12.0,
               SRC=0.003, POWER=6.0, DECAY_K=0.9, DECAY_T=0.0007, MELT=1300.0)
G_PASS = (G_FILTER, G_CHECK, G_PUMP, G_TURB)    # gas flows through these cells
G_LAT = 4896.0          # latent heat of water / R, in K (boils at 373K at 1 atm)
G_MOL_C = 30.0          # heat capacity of a molten fuel cell
G_MOL_K = 0.05          # how well it hands heat to the gas around it
G_MOL_COOL = 0.0008     # radiates away slowly
G_MOL_BURN = 1000.0     # K, molten fuel hotter than this eats through walls
G_MOL_FREEZE = 950.0    # K, below this the puddle sets solid again
G_LIQ_CAP = 4.0         # liquid water a cell can hold
G_LIQ_ITERS = 5       # quick water moves per sim step
G_PHASE = 0.3           # how fast steam condenses / water evaporates toward equilibrium
G_EXCH_C = 3.0          # heat capacity of an exchanger wall cell
G_EXCH_K = 0.2          # how well exchanger walls conduct heat
G_TURB_P = 0.4          # pressure across the blades turns the rotor
G_TURB_D = 0.1          # gas drag on the blades (what limits the spin)
G_TURB_COUPLE = 0.3     # how hard the rotor drags the gas along (and the gas drags it)
G_HEAT_LEVELS = [400, 600, 900, 1400, 2200]     # K
G_COOL_LEVELS = [270, 230, 180, 120, 77, 20, 4]        # K
G_RATE = 0.12       # source emit rate per step
G_PUMP_PMAX = 0      # pumps stall when what's ahead of them gets this thick (atm), 0 = never
G_CELL_M = 0.05      # one cell is 5 cm wide and 1 m deep, so 1 atm on one cell face = 5066 N
G_DEPTH_M = 1.0
G_STEP_S = 0.005     # seconds per sim step, for impulse
G_PUMP_V = 0.45     # pump face speed
# signals shared with the circuit side (GAS IN / GAS OUT parts): link id -> 0/1
GAS_TX = {}         # kiwi utopia -> circuits
GAS_RX = {}         # circuits -> kiwi utopia
# sensors: palette name -> type. block sensors look 5 cells ahead, temp/pressure check the cells touching them
G_SENSOR_TYPES = {'BLK SENSOR': 'block', 'TEMP SENSOR': 'temp', 'PRES SENSOR': 'press', 'HINGE SENSOR': 'hinge', 'TIMER': 'timer'}
G_SENSOR_KINDS = ['block', 'temp', 'press', 'hinge', 'timer']
G_SENSOR_COLOR = {'block': (160, 95, 220), 'temp': (225, 85, 55), 'press': (70, 140, 235), 'hinge': (230, 200, 70), 'timer': (110, 210, 120)}
G_TIMER_PERIODS = [20, 40, 80, 160, 320]      # sim steps
G_TIMER_DUTY = [0.1, 0.25, 0.5, 0.75]
G_STARTER_T = 3.0       # starter motor torque
G_STARTER_MAX = 0.04    # ...stops pushing above this spin (rad / step)
G_SHAFT_DENS = 0.25     # shaft mass per cell of area (inertia = half m r^2)
G_SHAFT_DAMP = 0.9995   # bearing friction
G_MECH = ('SHAFT', 'COG', 'HINGE', 'ROD', 'CHAIN', 'WHEEL')
G_SLAB = 32             # the world scrolls in slabs this wide (the sim window is 7 slabs)
G_WHEEL_T = 1.5         # tire thickness on top of the shaft radius
G_RB_KINDS = (1, 2, 3)  # wall, steel, glass: plain solids that can spin freely
G_RB_E = 0.12           # bounce of spinning bodies
G_RB_MU = 0.6           # friction of spinning bodies
G_GRIP = 1.6            # tire grip, friction limit = grip x weight
G_SHAFT_MASS = 0.1      # shaft weight per cell of area when it rides on a physics object
G_FRAME_DAMP = 0.999
G_COG_DENS = 0.05       # cogs weigh much less than shafts, so gas can actually turn them
G_COG_FRICTION = 0.995  # extra bearing friction on cogs
G_COG_PUSH = 1.0        # pressure on the teeth
G_COG_DAMP = 0.005       # gas drag on spinning cogs (keeps them from spinning themselves up)
G_COG_FLOW = 0.05       # how hard moving gas turns cogs (and how hard they feel it back)
G_TEMP_LEVELS = [100, 200, 400, 700, 1000]        # C
G_PRES_LEVELS = [1.5, 2, 3, 5, 10]                # atm
G_DIRS = [(1, 0), (0, 1), (-1, 0), (0, -1)]
G_DIR_NAMES = ['right', 'down', 'left', 'up']
G_SENSE_RANGE = 5
G_VALVE_OPEN = (70, 200, 100)
G_BLOCK_COLOR, G_BLOCK_EDGE = (124, 124, 129), (178, 178, 184)
G_METAL_COLOR, G_METAL_EDGE = (84, 106, 140), (150, 174, 210)
# atmosphere + wind tunnel
G_ATM_MIN, G_ATM_MAX = 0.001, 10.0      # atm
G_MACH_MAX = 1.6
G_FAN_RAMP = 0.002      # how fast the fan spins up (cells / step, per step)
# magnets: one of 4 settings, sign = pull (+) or push (-)
G_MAG_LEVELS = [('pull', 1.0), ('strong pull', 2.5), ('push', -1.0), ('strong push', -2.5)]
G_MAG_A = 0.3           # field of one magnet cell
G_MAG_R = 4.0           # reach (cells) where it starts to fall off
G_MAG_FMAX = 1.6        # strongest field anywhere
G_MAG_BLOCK = 0.1       # pull on metal blocks (block gravity is 0.0015), never more than G_MAG_BMAX
G_MAG_BMAX = 0.02
# plasma = hydrogen stripped by heat. it can get way hotter than normal gas.
# readouts show it x10,000 (15,000 in here = 150 million C), the real thing would blow the grid apart
G_PL_T = 5000.0         # what the brush / a plasma source makes
G_PL_MAX = 20000.0
G_PL_ION, G_PL_REC = 4200.0, 2500.0     # H2 turns to plasma above, back to H2 below
G_PL_LAT = 1500.0       # heat it takes to do that
G_PL_RF = 260.0         # igniters next to plasma work as heating antennas (K per spark step)
G_PL_RF_R = 14
G_PL_RAD = 6e-4         # plasma glows its heat away faster than normal gas
G_PL_QUENCH = 0.12      # ...and touching a wall kills it, so it needs push magnets around it
# cold liquids: gas -> (boils at K for 1 atm, critical K: no liquid above that at any pressure, heat to boil it / R in K)
G_CRYO = {'He': (4.2, 5.2, 10), 'H2': (20.3, 33.1, 109), 'Ne': (27.1, 44.5, 206), 'N2': (77.4, 126.2, 670),
          'CO': (81.6, 132.9, 726), 'Ar': (87.3, 150.7, 773), 'O2': (90.2, 154.6, 820), 'CH4': (111.7, 190.6, 983),
          'C2H2': (189.0, 308.3, 2003), 'CO2': (194.7, 304.1, 2350), 'SF6': (209.0, 318.7, 2219), 'C3H8': (231.0, 369.8, 2285),
          'Cl2': (239.1, 416.9, 2454), 'NH3': (239.8, 405.4, 2808), 'C4H10': (272.7, 425.1, 2694)}
G_CRYO_IX = [G_IDX[k] for k in G_CRYO]
G_CRYO_C = {'He': 2.5, 'H2': 2.4}       # heat capacity of the liquid / R per unit, 7 for the rest
G_CRYO_CAP = 40.0       # liquid a cell can hold: boils off into 40x the gas
G_CRYO_TRIPLE = 5.1     # atm, CO2 stays solid (dry ice) below this: it falls and piles up but doesn't run
G_TMIN = 2.0            # K, coldest anything gets
G_LIQ_MATS = {'LIQUID HELIUM': 'He', 'LIQUID HYDROGEN': 'H2', 'LIQUID NEON': 'Ne', 'LIQUID NITROGEN': 'N2', 'LIQUID ARGON': 'Ar',
              'LIQUID OXYGEN': 'O2', 'LIQUID METHANE': 'CH4', 'DRY ICE': 'CO2', 'LIQUID PROPANE': 'C3H8', 'LIQUID AMMONIA': 'NH3',
              'LIQUID CHLORINE': 'Cl2'}
G_LIQ_COL = np.array([[min(255, int(c * 0.8 + 105)) for c in col] for col in G_COLOR], np.float32) if np is not None else None
G_LIFT = 4e-4           # sealed boxes of light gas float (balloons)
G_FUS = dict(K=3e-4, TA=12000.0, HEAT=4e5)   # 2 plasma -> He + a lot of heat
G_MATS = [('WALL', None), ('STEEL', None), ('GLASS', None), ('BLOCK', None), ('IGNITER', None),
          ('VALVE', None), ('FILTER', None), ('CHECK VALVE', None), ('HEATER', None),
          ('COOLER', None), ('PUMP', None), ('SOURCE', None), ('VENT', None), ('LINK', None),
          ('RELIEF VALVE', None), ('EXCHANGER', None), ('TURBINE', None), ('URANIUM', None), ('CONTROL ROD', None),
          *[(m, None) for m in G_LIQ_MATS],
          ('MAGNET', None), ('METAL BLOCK', None), ('PLASMA', {'PLASMA': 1}),
          ('SHAFT', None), ('COG', None), ('HINGE', None), ('ROD', None), ('CHAIN', None), ('WHEEL', None),
          ('BLK SENSOR', None), ('TEMP SENSOR', None), ('PRES SENSOR', None), ('HINGE SENSOR', None), ('TIMER', None), ('THRUST PROBE', None),
          ('AIR', G_AIR), ('HYDROGEN', {'H2': 1}),
          ('PROPANE', {'C3H8': 1}), ('METHANE', {'CH4': 1}), ('OXYGEN', {'O2': 1}),
          ('HELIUM', {'He': 1}), ('CO2', {'CO2': 1}),
          ('NITROGEN', {'N2': 1}), ('STEAM', {'H2O': 1}), ('ARGON', {'Ar': 1}), ('NEON', {'Ne': 1}),
          ('AMMONIA', {'NH3': 1}), ('CO', {'CO': 1}), ('BUTANE', {'C4H10': 1}),
          ('ACETYLENE', {'C2H2': 1}), ('ETHANOL', {'C2H5OH': 1}), ('CHLORINE', {'Cl2': 1}),
          ('SF6', {'SF6': 1}), ('DIESEL', {'C12H26': 1}), ('WATER', None),
          ('H2+O2 2:1', {'H2': 2 / 3, 'O2': 1 / 3}), ('CH4+O2 1:2', {'CH4': 1 / 3, 'O2': 2 / 3}),
          ('C3H8+O2 1:5', {'C3H8': 1 / 6, 'O2': 5 / 6}), ('CO+O2 2:1', {'CO': 2 / 3, 'O2': 1 / 3}), ('DIESEL+AIR', {'C12H26': 0.011, 'N2': 0.78, 'O2': 0.209}),
          ('VACUUM', None), ('HEAT BRUSH', None), ('COOL BRUSH', None)]
G_SOLID_MATS = {'WALL': G_WALL, 'STEEL': G_STEEL, 'GLASS': G_GLASS, 'IGNITER': G_IGNITER,
                'VALVE': G_VALVE, 'FILTER': G_FILTER, 'CHECK VALVE': G_CHECK, 'HEATER': G_HEATER,
                'COOLER': G_COOLER, 'PUMP': G_PUMP, 'SOURCE': G_SOURCE, 'VENT': G_VENT,
                'RELIEF VALVE': G_RELIEF, 'EXCHANGER': G_EXCH, 'TURBINE': G_TURB,
                'URANIUM': G_URAN, 'CONTROL ROD': G_CTRL, 'MAGNET': G_MAGNET}
G_DEFAULT_AUX = {G_FILTER: G_IDX['H2'], G_CHECK: 0, G_HEATER: 2, G_COOLER: 2, G_PUMP: 0, G_SOURCE: G_IDX['H2'],
                 G_RELIEF: 2, G_TURB: 0, G_CTRL: 4, G_MAGNET: 0}
G_TOOLS = ['BRUSH', 'LINE', 'RECT', 'FILL', 'ERASE', 'SELECT']
G_K = 0.24          # how hard pressure pushes
G_DAMP = 0.998      # flow friction
G_DIFF = 0.02       # gases mixing
G_HEAT = 0.05       # heat conduction
G_BURN = 0.35       # burn speed once lit
G_EFF = 0.6         # share of the reaction heat that stays (real flames lose some)
G_COMP = {'C12H26': 0.3}       # diesel lights from compression: squeezed gas counts as hotter, T * density^0.3
G_BURN_A = {f: 0.25 / math.exp(-v[3] / 1500) for f, v in G_FUELS.items()}   # 0.25/step at 1500K
G_BUOY = 4e-4       # how fast light / hot gas rises and heavy gas sinks
G_PDV = 0.35         # compression heating / expansion cooling
G_PUSH = 0.01       # how hard pressure shoves blocks
G_BODY_DENSITY = 1.0
G_BODY_G = 0.0015   # block gravity
G_COOL = 0.0004     # hot gas slowly radiating heat away
G_WALLCOOL = 0.01   # walls soak up heat from gas touching them
G_VISC = 0.02
G_NUMBA = True      # use the compiled kernels when numba is installed
G_CROP = True       # only simulate columns where something is going on
G_CROP_M = 6
G_SUB = 1           # flow sub-steps per step: gas moves, jets and shocks run this much faster
G_UMAX = 0.95        # fastest flow on a cell face (cells / step)
G_COLL = 5.0         # how much fast flow ignores sideways pressure (keeps jets narrow), 0 = off
G_ADV = 0.8         # flow carries its own momentum: speeds up in narrow pipes, pressure drops there (bernoulli)
G_CATS = [('WALLS', ['WALL', 'STEEL', 'GLASS', 'BLOCK']),
          ('FLOW', ['VALVE', 'FILTER', 'CHECK VALVE', 'PUMP', 'VENT', 'RELIEF VALVE', 'TURBINE']),
          ('HEAT & POWER', ['HEAT BRUSH', 'COOL BRUSH', 'IGNITER', 'HEATER', 'COOLER', 'EXCHANGER', 'SOURCE', 'URANIUM', 'CONTROL ROD']),
          ('MECHANICS', ['SHAFT', 'COG', 'HINGE', 'ROD', 'CHAIN', 'WHEEL']),
          ('MAGNETS & PLASMA', ['MAGNET', 'METAL BLOCK', 'PLASMA']),
          ('SENSORS', ['BLK SENSOR', 'TEMP SENSOR', 'PRES SENSOR', 'HINGE SENSOR', 'TIMER', 'LINK', 'THRUST PROBE']),
          ('GASES', ['AIR', 'HYDROGEN', 'PROPANE', 'METHANE', 'OXYGEN', 'HELIUM', 'CO2', 'NITROGEN', 'STEAM', 'ARGON', 'NEON',
                     'AMMONIA', 'CO', 'BUTANE', 'ACETYLENE', 'ETHANOL', 'CHLORINE', 'SF6', 'DIESEL', 'WATER']),
          ('LIQUIDS', list(G_LIQ_MATS)),
          ('MIXES', ['H2+O2 2:1', 'CH4+O2 1:2', 'C3H8+O2 1:5', 'CO+O2 2:1', 'DIESEL+AIR', 'VACUUM'])]
G_HELP = ['tab = circuits', 'esc = menu', 'lmb = tool, rmb = erase', 'wheel = size / scroll', 'e = ignite',
          'space = pause, . = step', 'up/dn = speed', 'o = air / closed / void / tunnel', 'g = gravity',
          'hold p = valves', 'hold k = starter', 'hold f = magnets, shift+f = keep on', 'n = sound on / off', 'i = pin readout', 'select + ctrl+c/v = copy, paste',
          'm = symmetry, rmb = erase with tool', 'ctrl+wheel = zoom, mmb = pan', 'v = smooth gas', 't = overlay views',
          'click block = cycle it', 'a = reset air', 'ctrl+shift+del = clear all',
          'select + r = physics (moves, spins)', 'shift+r = no spin, box only', 'del = delete selection', 'ctrl+f = search parts',
          'left/right = scroll the world', 'wheel tool = goes on a shaft, chain joins two']


def ramp(v, stops):
    # v in 0..1 -> colors, stops = [(pos, (r, g, b)), ...]
    xs = [a for a, _ in stops]
    out = np.empty(v.shape + (3,), np.float32)
    for ch in range(3):
        out[..., ch] = np.interp(v, xs, [c[ch] for _, c in stops])
    return out


G_RAMP_P = [(0, (20, 30, 110)), (0.2, (40, 110, 220)), (0.33, (200, 230, 245)), (0.5, (250, 220, 90)),
            (0.7, (240, 110, 40)), (0.88, (210, 30, 60)), (1, (255, 120, 255))]
G_RAMP_T = [(0, (10, 10, 40)), (0.2, (60, 20, 120)), (0.45, (200, 40, 50)), (0.7, (255, 150, 30)),
            (0.9, (255, 235, 130)), (1, (255, 255, 255))]
G_RAMP_S = [(0, (8, 10, 30)), (0.3, (30, 70, 200)), (0.6, (40, 200, 230)), (0.85, (230, 250, 120)), (1, (255, 255, 255))]
G_EDGES = [('air', 'open to the air outside'), ('closed', 'closed box'), ('void', 'open to space, gas that leaves is gone'),
           ('tunnel', 'wind tunnel, air blows in on the left and leaves on the right')]
G_VIEWS = ['normal', 'pressure', 'temperature', 'speed']


# fast gas kernels (numba, runs on all cores). without numba the plain numpy path below is used
try:
    if os.environ.get('LOGICSIM_NONUMBA'):
        raise ImportError
    try:
        os.environ.setdefault('NUMBA_CACHE_DIR', os.path.join(os.path.dirname(base_save_path()), 'jit'))
    except Exception:
        pass
    import numba
    from numba import njit, prange
    HAVE_NUMBA = True
except Exception:
    HAVE_NUMBA = False


def _kernels_from(text):
    # the exe is compiled to native code, but numba needs the python version of the kernels. tools/strip.py packs them as text,
    # and this turns that back into python. the file is only there so numba can cache its work
    path = os.path.join(os.environ.get('NUMBA_CACHE_DIR') or '.', 'kernels.py')
    try:
        old = ''
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                old = f.read()
        if old != text:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
    except (OSError, ValueError):
        pass
    env = dict(np=np, prange=prange, __name__='kernels', __file__=path)
    exec(compile(text, path, 'exec'), env)
    return env['_build_kernels']


def _build_kernels(jit):
    @jit
    def k_force(n, idx, cvv, Mv, T, sol, u, v, p, C, rho, uo, vo, gravity, K, coll, visc, adv, damp, buoy):
        # stage 1: pressure, buoyancy, viscosity, advection, friction. reads u,v and writes uo,vo
        W, H = T.shape
        S = idx.shape[0]
        for i in prange(W):
            for j in range(H):
                c = 0.0
                t = 0.0
                r = 0.0
                for k in range(S):
                    x = n[idx[k], i, j]
                    c += cvv[k] * x
                    t += x
                    r += Mv[k] * x
                C[i, j] = c
                p[i, j] = t * T[i, j] / 293.0
                rho[i, j] = r / 29.0 + 0.02
        # after pressure push (and buoyancy), kept in uo, vo
        for i in prange(W - 1):
            for j in range(H):
                ku = min(K / (0.5 * (rho[i, j] + rho[i + 1, j])), 0.25 / (max(p[i, j], p[i + 1, j]) + 1e-3))
                if coll != 0.0 and j >= 1 and j <= H - 2:
                    vb = 0.25 * (v[i, j - 1] + v[i, j] + v[i + 1, j - 1] + v[i + 1, j])
                    ku = ku / (1.0 + coll * vb * vb / 0.08)
                uo[i, j] = u[i, j] + ku * (p[i, j] - p[i + 1, j])
        for i in prange(W):
            for j in range(H - 1):
                kv = min(K / (0.5 * (rho[i, j] + rho[i, j + 1])), 0.25 / (max(p[i, j], p[i, j + 1]) + 1e-3))
                if coll != 0.0 and i >= 1 and i <= W - 2:
                    ub = 0.25 * (u[i - 1, j] + u[i, j] + u[i - 1, j + 1] + u[i, j + 1])
                    kv = kv / (1.0 + coll * ub * ub / 0.08)
                x = v[i, j] + kv * (p[i, j] - p[i, j + 1])
                if gravity:
                    rf = 0.5 * (rho[i, j] + rho[i, j + 1])
                    pf = 0.5 * (p[i, j] + p[i, j + 1])
                    if pf > 0.05:
                        q = (rf - 0.02 - pf) / rf
                        x += buoy * min(max(q, -3.0), 3.0)
                vo[i, j] = x
        # viscosity (into u, v as scratch), then advection and friction (into uo, vo)
        for i in prange(W - 1):
            for j in range(H):
                x = uo[i, j]
                if i >= 1 and i <= W - 3:
                    x += visc * (uo[i - 1, j] + uo[i + 1, j] - 2.0 * uo[i, j])
                if j >= 1 and j <= H - 2:
                    x += visc * (uo[i, j - 1] + uo[i, j + 1] - 2.0 * uo[i, j])
                u[i, j] = x
        for i in prange(W):
            for j in range(H - 1):
                x = vo[i, j]
                if i >= 1 and i <= W - 2:
                    x += visc * (vo[i - 1, j] + vo[i + 1, j] - 2.0 * vo[i, j])
                if j >= 1 and j <= H - 3:
                    x += visc * (vo[i, j - 1] + vo[i, j + 1] - 2.0 * vo[i, j])
                v[i, j] = x
        # u, v now hold the smoothed flow; advect from them and write the result back into uo, vo
        for i in prange(W - 1):
            for j in range(H):
                x = u[i, j]
                if adv != 0.0:
                    if i >= 1 and i <= W - 3:
                        d = (x - u[i - 1, j]) if x > 0 else (u[i + 1, j] - x)
                        x -= adv * u[i, j] * d
                    if j >= 1 and j <= H - 2:
                        vbar = 0.25 * (v[i, j - 1] + v[i, j] + v[i + 1, j - 1] + v[i + 1, j])
                        d = (u[i, j] - u[i, j - 1]) if vbar > 0 else (u[i, j + 1] - u[i, j])
                        x -= adv * vbar * d
                if sol[i, j] or sol[i + 1, j]:
                    x = 0.0
                uo[i, j] = x * damp
        for i in prange(W):
            for j in range(H - 1):
                x = v[i, j]
                if adv != 0.0:
                    if j >= 1 and j <= H - 3:
                        d = (x - v[i, j - 1]) if x > 0 else (v[i, j + 1] - x)
                        x -= adv * v[i, j] * d
                    if i >= 1 and i <= W - 2:
                        ubar = 0.25 * (u[i - 1, j] + u[i, j] + u[i - 1, j + 1] + u[i, j + 1])
                        d = (v[i, j] - v[i - 1, j]) if ubar > 0 else (v[i + 1, j] - v[i, j])
                        x -= adv * ubar * d
                if sol[i, j] or sol[i, j + 1]:
                    x = 0.0
                vo[i, j] = x * damp

    @jit
    def k_active(n, idx, amb, T, sol, u, v, kind, liq, mol, cog, spark, col):
        # which columns have something going on
        W, H = T.shape
        S = idx.shape[0]
        for i in prange(W):
            a = False
            for j in range(H):
                if not sol[i, j]:
                    if abs(T[i, j] - 293.0) > 0.5:
                        a = True
                    for k in range(S):
                        if abs(n[idx[k], i, j] - amb[k, j]) > 3e-3:
                            a = True
                if kind[i, j] > 3 or liq[i, j] > 0 or mol[i, j] > 0 or cog[i, j] or spark[i, j] > 0:
                    a = True
                if i < W - 1 and abs(u[i, j]) > 0.01:
                    a = True
                if i > 0 and abs(u[i - 1, j]) > 0.01:
                    a = True
                if j < H - 1 and abs(v[i, j]) > 0.01:
                    a = True
            col[i] = a

    @jit
    def k_move(n, idx, cvv, T, sol, chk, u, v, C, Eo, nn, Tn, up, un, vp, vn, s, umax, diff, heat, pdv):
        # stage 2: limit flow, move gas and heat between cells. u, v are final here
        W, H = T.shape
        S = idx.shape[0]
        for i in prange(W - 1):
            for j in range(H):
                x = min(max(u[i, j], -umax), umax)
                u[i, j] = x
                up[i, j] = max(x, 0.0)
                un[i, j] = min(x, 0.0)
        for i in prange(W):
            for j in range(H - 1):
                x = min(max(v[i, j], -umax), umax)
                v[i, j] = x
                vp[i, j] = max(x, 0.0)
                vn[i, j] = min(x, 0.0)
        for i in prange(W):
            for j in range(H):
                o = 0.0
                if i < W - 1:
                    o += up[i, j]
                if i > 0:
                    o -= un[i - 1, j]
                if j < H - 1:
                    o += vp[i, j]
                if j > 0:
                    o -= vn[i, j - 1]
                s[i, j] = min(1.0, 0.95 / (o + 1e-9))
        for i in prange(W):
            for j in range(H):
                # net flow out of the cell, for compression heating
                div = 0.0
                if i < W - 1:
                    div += up[i, j] * s[i, j] + un[i, j] * s[i + 1, j]
                if i > 0:
                    div -= up[i - 1, j] * s[i - 1, j] + un[i - 1, j] * s[i, j]
                if j < H - 1:
                    div += vp[i, j] * s[i, j] + vn[i, j] * s[i, j + 1]
                if j > 0:
                    div -= vp[i, j - 1] * s[i, j - 1] + vn[i, j - 1] * s[i, j]
                tot = 0.0
                for k in range(S):
                    tot += n[idx[k], i, j]
                e = C[i, j] * T[i, j] - pdv * tot * T[i, j] * div
                Eo[i, j] = max(e, 0.0)
        for i in prange(W):
            for j in range(H):
                alr = 0.0
                arr = 0.0
                all_ = 0.0
                arl = 0.0
                blr = 0.0
                brr = 0.0
                bll = 0.0
                brl = 0.0
                hr = 0.0
                hl = 0.0
                hb = 0.0
                ha = 0.0
                if i < W - 1:
                    op = not (sol[i, j] or sol[i + 1, j])
                    d = diff if (op and not (chk[i, j] or chk[i + 1, j])) else 0.0
                    alr = up[i, j] * s[i, j] + d
                    arr = un[i, j] * s[i + 1, j] - d
                    if op:
                        hr = heat * min(C[i, j], C[i + 1, j]) * (T[i, j] - T[i + 1, j])
                if i > 0:
                    op = not (sol[i - 1, j] or sol[i, j])
                    d = diff if (op and not (chk[i - 1, j] or chk[i, j])) else 0.0
                    all_ = up[i - 1, j] * s[i - 1, j] + d
                    arl = un[i - 1, j] * s[i, j] - d
                    if op:
                        hl = heat * min(C[i - 1, j], C[i, j]) * (T[i - 1, j] - T[i, j])
                if j < H - 1:
                    op = not (sol[i, j] or sol[i, j + 1])
                    d = diff if (op and not (chk[i, j] or chk[i, j + 1])) else 0.0
                    blr = vp[i, j] * s[i, j] + d
                    brr = vn[i, j] * s[i, j + 1] - d
                    if op:
                        hb = heat * min(C[i, j], C[i, j + 1]) * (T[i, j] - T[i, j + 1])
                if j > 0:
                    op = not (sol[i, j - 1] or sol[i, j])
                    d = diff if (op and not (chk[i, j - 1] or chk[i, j])) else 0.0
                    bll = vp[i, j - 1] * s[i, j - 1] + d
                    brl = vn[i, j - 1] * s[i, j] - d
                    if op:
                        ha = heat * min(C[i, j - 1], C[i, j]) * (T[i, j - 1] - T[i, j])
                cn = 0.0
                for k in range(S):
                    q = idx[k]
                    x0 = n[q, i, j]
                    dn = 0.0
                    if i < W - 1:
                        dn -= x0 * alr + n[q, i + 1, j] * arr
                    if i > 0:
                        dn += n[q, i - 1, j] * all_ + x0 * arl
                    if j < H - 1:
                        dn -= x0 * blr + n[q, i, j + 1] * brr
                    if j > 0:
                        dn += n[q, i, j - 1] * bll + x0 * brl
                    x1 = max(x0 + dn, 0.0)
                    nn[k, i, j] = x1
                    cn += cvv[k] * x1
                e0 = Eo[i, j]
                de = 0.0
                if i < W - 1:
                    de -= e0 * alr + Eo[i + 1, j] * arr + hr
                if i > 0:
                    de += Eo[i - 1, j] * all_ + e0 * arl + hl
                if j < H - 1:
                    de -= e0 * blr + Eo[i, j + 1] * brr + hb
                if j > 0:
                    de += Eo[i, j - 1] * bll + e0 * brl + ha
                en = max(e0 + de, 0.0)
                Tn[i, j] = en / max(cn, 1e-5) if cn > 1e-5 else 293.0
    return k_force, k_active, k_move


if HAVE_NUMBA:
    try:
        try:
            k_force, k_active, k_move = _build_kernels(lambda f: njit(parallel=True, fastmath=True, cache=True)(f))
        except Exception:
            # no cache possible (running from inside a bundle), compile each launch instead
            k_force, k_active, k_move = _build_kernels(lambda f: njit(parallel=True, fastmath=True)(f))
    except Exception:
        HAVE_NUMBA = False


NB_READY = threading.Event()


def warm_numba():
    # compile (or load from cache) the gas kernels in the background so the game opens right away
    if not HAVE_NUMBA:
        return

    def run():
        global HAVE_NUMBA
        try:
            S, W, H = 3, 12, 10
            idx = np.arange(S)
            f = np.float32
            n = np.ones((S, W, H), f)
            T = np.full((W, H), 293, f)
            sol = np.zeros((W, H), bool)
            u, v = np.zeros((W - 1, H), f), np.zeros((W, H - 1), f)
            cv = np.ones(S, f)
            sc = lambda *sh: np.zeros(sh, f)
            for nn_ in (n, np.ones((S + 2, W, H), f)[:, :, :]):
                pass
            k_force(n, idx, cv, cv, T, sol, u, v, sc(W, H), sc(W, H), sc(W, H), sc(W - 1, H), sc(W, H - 1), False, 0.2, 5.0, 0.02, 0.8, 0.99, 4e-4)
            k_move(n, idx, cv, T, sol, np.zeros((W, H), bool), u, v, sc(W, H), sc(W, H), sc(S, W, H), sc(W, H),
                   sc(W - 1, H), sc(W - 1, H), sc(W, H - 1), sc(W, H - 1), sc(W, H), 0.95, 0.02, 0.05, 0.35)
            big = np.ones((S + 3, W + 4, H), f)[:, 2:-2, :]
            for nn_ in (n, big):
                k_active(nn_, idx, np.ones((S, H), f), T, sol, u, v, np.zeros((W, H), np.uint8), sc(W, H), sc(W, H),
                         np.zeros((W, H), bool), np.zeros((W, H), np.int16), np.zeros(W, bool))
            k_force(big, idx, cv, cv, T, sol, u, v, sc(W, H), sc(W, H), sc(W, H), sc(W - 1, H), sc(W, H - 1), True, 0.2, 5.0, 0.02, 0.8, 0.99, 4e-4)
            k_move(big, idx, cv, T, sol, np.zeros((W, H), bool), u, v, sc(W, H), sc(W, H), sc(S, W, H), sc(W, H),
                   sc(W - 1, H), sc(W - 1, H), sc(W, H - 1), sc(W, H - 1), sc(W, H), 0.95, 0.02, 0.05, 0.35)
        except Exception as err:
            HAVE_NUMBA = False      # broken here, numpy still works
            log_update(f'numba: {err!r}'[:300])
        NB_READY.set()
    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- gpu
# only the plain per-cell math runs here (flow, pressure, heat, burning, pumps, heaters). everything with parts that move or
# talk to each other stays on the cpu. the shaders do the same steps as the kernels above, see k_force / k_move
G_GLSL_HEAD = """
#version 430
layout(local_size_x = 8, local_size_y = 8) in;
BUFFERS
uniform int W, H, S, edge, k;       // edge: 0 leave alone, 1 closed, 2 air, 3 void, 4 tunnel
uniform float cv[NSP], Mv[NSP], amb[NSP];
uniform int slot[NSP];
uniform float atm, wind, mach, snd, grav, pmax;
int at(int i, int j) { return i * H + j; }
int nq(int q, int i, int j) { return (q * W + i) * H + j; }
"""
G_GLSL_MASK = """
bool sol(int i, int j) { return (M[at(i, j)] & 1u) != 0u; }
int kind(int i, int j) { return int((M[at(i, j)] >> 8) & 255u); }
int aux(int i, int j) { return int((M[at(i, j)] >> 16) & 255u); }
"""
# A: heat capacity, pressure, density, amount. M: 1 solid, 2 near wall, 4 ring, kind << 8, aux << 16, spark << 24. Q: outflow limit, heat
G_GLSL_BUF = dict(n='float n[]', nn='float nn[]', T='float T[]', Tn='float Tn[]', A='vec4 A[]', V='vec2 V[]', Vo='vec2 Vo[]',
                  M='uint M[]', Q='vec2 Q[]', burnt='uint burnt')
G_GLSL = {
    'edge': """
void cell(int i, int j) {
    if (edge > 0 && (M[at(i, j)] & 4u) != 0u) {
        for (int q = 0; q < S; q++) n[nq(q, i, j)] = (edge == 1 || edge == 3 || sol(i, j)) ? 0.0 : amb[q];
        if (edge > 1) T[at(i, j)] = 293.0;
        if (edge == 4 && i == W - 1 && !sol(i, j) && !sol(i - 1, j)) {
            float t = 0.0, Tl = T[at(i - 1, j)];
            for (int q = 0; q < S; q++) t += n[nq(q, i - 1, j)];
            float pr = t * Tl / 293.0;
            if (pr > 1e-6) {
                float f = V[at(W - 2, j)].x < snd ? atm / pr : 1.0;
                for (int q = 0; q < S; q++) n[nq(q, i, j)] = n[nq(q, i - 1, j)] * f;
                T[at(i, j)] = Tl;
            }
        }
    }
    float c = 0.0, t = 0.0, r = 0.0;
    for (int q = 0; q < S; q++) { float x = n[nq(q, i, j)]; c += cv[q] * x; t += x; r += Mv[q] * x; }
    A[at(i, j)] = vec4(c, t * T[at(i, j)] / 293.0, r / 29.0 + 0.02, t);
}""",
    'force': """
void cell(int i, int j) {
    vec4 a = A[at(i, j)];
    vec2 o = V[at(i, j)];
    if (i < W - 1) {
        vec4 b = A[at(i + 1, j)];
        float ku = min(G_K / (0.5 * (a.z + b.z)), 0.25 / (max(a.y, b.y) + 1e-3));
        if (j >= 1 && j <= H - 2) {
            float vb = 0.25 * (V[at(i, j - 1)].y + V[at(i, j)].y + V[at(i + 1, j - 1)].y + V[at(i + 1, j)].y);
            ku /= 1.0 + G_COLL * vb * vb / 0.08;
        }
        o.x += ku * (a.y - b.y);
    }
    if (j < H - 1) {
        vec4 b = A[at(i, j + 1)];
        float kv = min(G_K / (0.5 * (a.z + b.z)), 0.25 / (max(a.y, b.y) + 1e-3));
        if (i >= 1 && i <= W - 2) {
            float ub = 0.25 * (V[at(i - 1, j)].x + V[at(i, j)].x + V[at(i - 1, j + 1)].x + V[at(i, j + 1)].x);
            kv /= 1.0 + G_COLL * ub * ub / 0.08;
        }
        o.y += kv * (a.y - b.y);
        float rf = 0.5 * (a.z + b.z), pf = 0.5 * (a.y + b.y);
        if (grav > 0.0 && pf > 0.05) o.y += G_BUOY * clamp((rf - 0.02 - pf) / rf, -3.0, 3.0);
    }
    Vo[at(i, j)] = o;
}""",
    'visc': """
void cell(int i, int j) {
    vec2 c = V[at(i, j)], o = c;
    if (i < W - 1) {
        if (i >= 1 && i <= W - 3) o.x += G_VISC * (V[at(i - 1, j)].x + V[at(i + 1, j)].x - 2.0 * c.x);
        if (j >= 1 && j <= H - 2) o.x += G_VISC * (V[at(i, j - 1)].x + V[at(i, j + 1)].x - 2.0 * c.x);
    }
    if (j < H - 1) {
        if (i >= 1 && i <= W - 2) o.y += G_VISC * (V[at(i - 1, j)].y + V[at(i + 1, j)].y - 2.0 * c.y);
        if (j >= 1 && j <= H - 3) o.y += G_VISC * (V[at(i, j - 1)].y + V[at(i, j + 1)].y - 2.0 * c.y);
    }
    Vo[at(i, j)] = o;
}""",
    'adv': """
// one-way valves and pumps set the flow on their own faces. d: 0 right 1 down 2 left 3 up
float dev(float x, int i, int j, int ax) {
    int kd = kind(i, j);
    if (kd != CHECK && kd != PUMP) return x;
    int d = aux(i, j) & 3;
    if ((d & 1) != ax) return 0.0;
    float f = 0.0;
    if (kd == PUMP) {
        f = PUMPV;
        if (pmax > 0.0) {
            int a = clamp(i + (d == 0 ? 1 : d == 2 ? -1 : 0), 0, W - 1), b = clamp(j + (d == 1 ? 1 : d == 3 ? -1 : 0), 0, H - 1);
            f *= clamp((pmax - max(A[at(a, b)].y, A[at(i, j)].y)) / (0.3 * pmax), 0.0, 1.0);
        }
    }
    return d < 2 ? max(x, f) : min(x, -f);
}
void cell(int i, int j) {
    vec2 c = V[at(i, j)], o = vec2(0.0);
    if (i < W - 1 && !sol(i, j) && !sol(i + 1, j)) {
        float x = c.x;
        if (i >= 1 && i <= W - 3) x -= G_ADV * c.x * (x > 0.0 ? x - V[at(i - 1, j)].x : V[at(i + 1, j)].x - x);
        if (j >= 1 && j <= H - 2) {
            float b = 0.25 * (V[at(i, j - 1)].y + V[at(i, j)].y + V[at(i + 1, j - 1)].y + V[at(i + 1, j)].y);
            x -= G_ADV * b * (b > 0.0 ? c.x - V[at(i, j - 1)].x : V[at(i, j + 1)].x - c.x);
        }
        x = dev(dev(x * G_DAMP, i, j, 0), i + 1, j, 0);
        if (edge == 4 || wind > 0.0) {
            if (i == 0) {
                float lo = atm * (1.3 + mach * mach), f = clamp((2.0 * lo - A[at(1, j)].y) / lo, 0.0, 1.0);
                x = f * wind + (1.0 - f) * min(x, 0.0);
            }
            if (i == W - 2) x = max(x, 0.0);
            if (x > 0.3 * wind) x += (1.0 - G_DAMP) * wind;
        }
        o.x = clamp(x, -G_UMAX, G_UMAX);
    }
    if (j < H - 1 && !sol(i, j) && !sol(i, j + 1)) {
        float x = c.y;
        if (j >= 1 && j <= H - 3) x -= G_ADV * c.y * (x > 0.0 ? x - V[at(i, j - 1)].y : V[at(i, j + 1)].y - x);
        if (i >= 1 && i <= W - 2) {
            float b = 0.25 * (V[at(i - 1, j)].x + V[at(i, j)].x + V[at(i - 1, j + 1)].x + V[at(i, j + 1)].x);
            x -= G_ADV * b * (b > 0.0 ? c.y - V[at(i - 1, j)].y : V[at(i + 1, j)].y - c.y);
        }
        x = dev(dev(x * G_DAMP, i, j, 1), i, j + 1, 1);
        o.y = clamp(x, -G_UMAX, G_UMAX);
    }
    Vo[at(i, j)] = o;
}""",
    'limit': """
void cell(int i, int j) {
    float o = 0.0;
    if (i < W - 1) o += max(V[at(i, j)].x, 0.0);
    if (i > 0) o -= min(V[at(i - 1, j)].x, 0.0);
    if (j < H - 1) o += max(V[at(i, j)].y, 0.0);
    if (j > 0) o -= min(V[at(i, j - 1)].y, 0.0);
    Q[at(i, j)].x = min(1.0, 0.95 / (o + 1e-9));
}""",
    'heat': """
void cell(int i, int j) {
    float s = Q[at(i, j)].x, d = 0.0;
    vec2 v = V[at(i, j)];
    if (i < W - 1) d += max(v.x, 0.0) * s + min(v.x, 0.0) * Q[at(i + 1, j)].x;
    if (i > 0) { float x = V[at(i - 1, j)].x; d -= max(x, 0.0) * Q[at(i - 1, j)].x + min(x, 0.0) * s; }
    if (j < H - 1) d += max(v.y, 0.0) * s + min(v.y, 0.0) * Q[at(i, j + 1)].x;
    if (j > 0) { float x = V[at(i, j - 1)].y; d -= max(x, 0.0) * Q[at(i, j - 1)].x + min(x, 0.0) * s; }
    vec4 a = A[at(i, j)];
    Q[at(i, j)].y = max(a.x * T[at(i, j)] - G_PDV * a.w * T[at(i, j)] * d, 0.0);
}""",
    'move': """
// what crosses a face: x = share of the left/top cell that leaves, y = share of the right/bottom one, z = heat conducted
vec3 face(int i, int j, int a, int b, float v) {
    bool op = !(sol(i, j) || sol(a, b));
    float d = op && kind(i, j) != CHECK && kind(a, b) != CHECK ? G_DIFF : 0.0;
    float h = op ? G_HEAT * min(A[at(i, j)].x, A[at(a, b)].x) * (T[at(i, j)] - T[at(a, b)]) : 0.0;
    return vec3(max(v, 0.0) * Q[at(i, j)].x + d, min(v, 0.0) * Q[at(a, b)].x - d, h);
}
void cell(int i, int j) {
    vec3 r = vec3(0.0), l = r, b = r, t = r;
    if (i < W - 1) r = face(i, j, i + 1, j, V[at(i, j)].x);
    if (i > 0) l = face(i - 1, j, i, j, V[at(i - 1, j)].x);
    if (j < H - 1) b = face(i, j, i, j + 1, V[at(i, j)].y);
    if (j > 0) t = face(i, j - 1, i, j, V[at(i, j - 1)].y);
    float keep = 1.0 - r.x + l.y - b.x + t.y, c = 0.0;
    int ir = min(i + 1, W - 1), il = max(i - 1, 0), jb = min(j + 1, H - 1), jt = max(j - 1, 0);
    for (int q = 0; q < S; q++) {
        float x = max(n[nq(q, i, j)] * keep - n[nq(q, ir, j)] * r.y + n[nq(q, il, j)] * l.x
                      - n[nq(q, i, jb)] * b.y + n[nq(q, i, jt)] * t.x, 0.0);
        nn[nq(q, i, j)] = x;
        c += cv[q] * x;
    }
    float e = Q[at(i, j)].y * keep - Q[at(ir, j)].y * r.y + Q[at(il, j)].y * l.x - Q[at(i, jb)].y * b.y + Q[at(i, jt)].y * t.x
              - r.z + l.z - b.z + t.z;
    Tn[at(i, j)] = c > 1e-5 ? max(e, 0.0) / c : 293.0;
}""",
    'post': """
const float HOTK[5] = float[5](HOTLV);
const float COLDK[7] = float[7](COLDLV);
void cell(int i, int j) {
    int c = at(i, j);
    uint m = M[c];
    if ((m & 1u) != 0u) {
        for (int q = 0; q < S; q++) n[nq(q, i, j)] = 0.0;
        T[c] = 293.0;
        return;
    }
    float t = T[c], tot = 0.0;
    for (int q = 0; q < S; q++) tot += n[nq(q, i, j)];
    float p0 = tot * t / 293.0, acc = 0.0, cnt = 0.0;
    bool vent = false;
    ivec2 D[4] = ivec2[4](ivec2(1, 0), ivec2(0, 1), ivec2(-1, 0), ivec2(0, -1));
    for (int d = 0; d < 4; d++) {
        int a = i + D[d].x, b = j + D[d].y;
        if (a < 0 || b < 0 || a >= W || b >= H) continue;
        int kd = kind(a, b), ax = aux(a, b);
        if (kd == HEATER) { acc += HOTK[min(ax, 4)]; cnt += 1.0; }
        if (kd == COOLER) { acc += COLDK[min(ax, 6)]; cnt += 1.0; }
        if (kd == VENT) vent = true;
        if (kd == SOURCE && p0 < 4.0 && slot[ax] >= 0) {
            bool again = false;     // two sources of the same gas only count once
            for (int g = 0; g < d; g++) {
                int a2 = i + D[g].x, b2 = j + D[g].y;
                if (a2 >= 0 && b2 >= 0 && a2 < W && b2 < H && kind(a2, b2) == SOURCE && aux(a2, b2) == ax) again = true;
            }
            if (!again) n[nq(slot[ax], i, j)] += RATE;
        }
    }
    if (cnt > 0.0 && tot > 1e-3) t += 0.25 * (acc / cnt - t);
    if (vent) for (int q = 0; q < S; q++) n[nq(q, i, j)] *= 0.85;
    if (int(m >> 24) > k) t = max(t, 1900.0);
    BURN
    t += (293.0 - t) * G_COOL;
    if ((m & 2u) != 0u) t += (293.0 - t) * G_WALLCOOL;
    T[c] = clamp(t, TMIN, 5000.0);
}"""}


class GasGPU:
    # one instance per map size. raises if there is no usable gpu
    fine = False        # passed check() once since the start
    SOFT = ('llvmpipe', 'softpipe', 'swiftshader', 'gdi generic', 'basic render')

    def __init__(self, W, H):
        # opengl remembers the active context per thread. the window may be drawn with opengl too, so on the main thread this
        # one would take its place and the screen would flip between two old frames. in here it can't touch the window
        self.jobs = queue.Queue()
        threading.Thread(target=self.work, daemon=True).start()
        try:
            self.do(self.open, W, H)
        except Exception:
            self.jobs.put(None)
            raise

    def work(self):
        for job in iter(self.jobs.get, None):
            fn, args, out = job
            try:
                out.put((fn(*args), None))
            except Exception as err:
                out.put((None, err))

    def do(self, fn, *args):
        out = queue.SimpleQueue()
        self.jobs.put((fn, args, out))
        res, err = out.get()
        if err is not None:
            raise err
        return res

    def open(self, W, H):
        import moderngl
        self.gl = moderngl
        try:
            self.ctx = moderngl.create_context(standalone=True, require=430)
        except Exception:
            self.ctx = moderngl.create_context(standalone=True, require=430, backend='egl', libgl='libGL.so.1', libegl='libEGL.so.1')
        self.name = str(self.ctx.info.get('GL_RENDERER', 'gpu'))
        if any(q in self.name.lower() for q in self.SOFT) and not os.environ.get('LOGICSIM_SOFTGPU'):
            self.ctx.release()
            raise RuntimeError('only a software renderer')
        self.W, self.H = W, H
        N = len(G_SPECIES)
        # burning, one block per fuel
        burn = ['float tb, b, e, c1; int o2 = slot[%d];' % G_IDX['O2'], 'if (o2 >= 0) {']
        for f, (nu, prods, dh, ta) in G_FUELS.items():
            te = f't * pow(clamp(tot, 1.0, 60.0), {G_COMP[f]})' if f in G_COMP else 't'
            burn.append(f"""{{ int fi = slot[{G_IDX[f]}]; tb = {te};
    if (fi >= 0 && tb > 650.0 && n[nq(fi, i, j)] > 1e-5 && n[nq(o2, i, j)] > 1e-5) {{
        b = min({G_BURN}, {G_BURN_A[f]:.9e} * exp(-{float(ta)} / tb)) * min(n[nq(fi, i, j)], n[nq(o2, i, j)] / {float(nu)});
        c1 = 0.0; for (int q = 0; q < S; q++) c1 += cv[q] * n[nq(q, i, j)];
        e = c1 * t + b * {dh * G_EFF:.6e};
        atomicAdd(burnt, uint(b * {dh * G_EFF:.6e}));
        n[nq(fi, i, j)] -= b; n[nq(o2, i, j)] -= {float(nu)} * b;
        {' '.join(f'n[nq(slot[{G_IDX[q]}], i, j)] += {float(v)} * b;' for q, v in prods.items())}
        c1 = 0.0; for (int q = 0; q < S; q++) c1 += cv[q] * n[nq(q, i, j)];
        t = c1 > 1e-5 ? e / c1 : 293.0;
    }} }}""")
        burn.append('}')
        defs = dict(NSP=N, CHECK=G_CHECK, PUMP=G_PUMP, HEATER=G_HEATER, COOLER=G_COOLER, SOURCE=G_SOURCE, VENT=G_VENT)
        flt = dict(G_K=G_K, G_COLL=G_COLL, G_BUOY=G_BUOY, G_VISC=G_VISC, G_ADV=G_ADV, G_DAMP=G_DAMP, G_UMAX=G_UMAX, G_PDV=G_PDV,
                   G_DIFF=G_DIFF, G_HEAT=G_HEAT, G_COOL=G_COOL, G_WALLCOOL=G_WALLCOOL, PUMPV=G_PUMP_V, RATE=G_RATE, TMIN=G_TMIN)
        lv = lambda a: ', '.join(f'{float(v)}' for v in a)
        head, rest = G_GLSL_HEAD.strip().split('\n', 1)
        head += ''.join(f'\n#define {a} {b}' for a, b in defs.items()) + ''.join(f'\n#define {a} {float(b):.9e}' for a, b in flt.items())
        self.prog, self.uses, self.src = {}, {}, {}
        for nm, src in G_GLSL.items():
            src = src.replace('BURN', '\n'.join(burn)).replace('HOTLV', lv(G_HEAT_LEVELS)).replace('COLDLV', lv(G_COOL_LEVELS))
            main = 'void main() { ivec2 q = ivec2(gl_GlobalInvocationID.xy); if (q.x < W && q.y < H) cell(q.x, q.y); }'
            if re.search(r'\b(sol|kind|aux)\(', src):
                src = G_GLSL_MASK + src
            # each shader only gets the buffers it uses: 8 is all that opengl promises, some drivers stop there
            use = [q for q in G_GLSL_BUF if re.search(rf'\b{q}\b' + ('' if q == 'burnt' else r'\['), src)]
            bufs = '\n'.join(f'layout(std430, binding = {i}) buffer B{i} {{ {G_GLSL_BUF[q]}; }};' for i, q in enumerate(use))
            self.uses[nm] = use
            self.src[nm] = f'{head}\n{rest}\n{src}\n{main}'.replace('BUFFERS', bufs)
            self.prog[nm] = self.ctx.compute_shader(self.src[nm])
        c = W * H * 4
        mk = lambda size: self.ctx.buffer(reserve=size, dynamic=True)
        self.b = dict(n=mk(c * N), nn=mk(c * N), T=mk(c), Tn=mk(c), A=mk(c * 4), V=mk(c * 2), Vo=mk(c * 2), M=mk(c), Q=mk(c * 2), burnt=mk(16))
        self.back = mk(c * N)       # results get copied here first. nvidia moves a buffer to slow memory once the cpu reads it
        self.VV = np.zeros((W, H, 2), np.float32)

    def free(self):
        try:
            self.do(self.ctx.release)
        except Exception:
            pass
        self.jobs.put(None)

    def put(self, nm, **kw):
        pr = self.prog[nm]
        for a, v in kw.items():
            if a in pr:
                if isinstance(v, tuple):        # drivers may cut an array down to the part that is used
                    ln = pr[a].array_length
                    v = v[:ln] if ln > 1 else v[0]
                pr[a].value = v

    def go(self, *names):
        gx, gy = -(-self.W // 8), -(-self.H // 8)
        for nm in names:
            for i, q in enumerate(self.uses[nm]):
                self.b[q].bind_to_storage_buffer(i)
            self.prog[nm].run(gx, gy)
            self.ctx.memory_barrier(self.gl.SHADER_STORAGE_BARRIER_BIT)

    def read(self, nm, out):
        self.ctx.copy_buffer(self.back, self.b[nm], out.nbytes)
        self.back.read_into(out, size=out.nbytes)

    def check(self):
        # same little scene on the cpu and on this gpu. a driver that gets it wrong is not used
        res = []
        for on in (0, 1):
            sim = GasSim()
            sim.set_edges('void')
            q = np.zeros(sim.solid.shape, bool)
            q[60:90, 50:80] = True
            sim.add_gas(q, {'CH4': 1, 'O2': 2}, 3)
            q[:] = False
            q[100:104, 40:90] = True
            sim.set_solid(q, G_STEEL)
            sim.T[70:80, 60:70] = 1500
            if on:
                sim.gpu = self
                sim.step_batch(8)
                sim.gpu = None
            else:
                for _ in range(8):
                    sim.step()
            res.append((sim.n.sum(0) * sim.T / 293, sim.burn_e))
        (a, ea), (b, eb) = res
        off = float(np.abs(a - b).max())
        if not off < 0.02 * float(a.max()) or not abs(ea - eb) <= 0.02 * ea + 1000:
            raise RuntimeError(f'wrong results, off by {off:.3g} atm, burn {ea:.4g} {eb:.4g}')
        return off

    def swap(self, *pairs):
        b = self.b
        for x, y in pairs:
            b[x], b[y] = b[y], b[x]

    def run(self, sim, idx, steps=1, full=True):
        self.do(self.run_steps, sim, idx, steps, full)

    def run_steps(self, sim, idx, steps, full):
        # full = whole sim steps (edges, burning, devices), else only the flow part of one step
        n, T, W, H, S = sim.n, sim.T, self.W, self.H, len(idx)
        b = self.b
        b['n'].write(np.ascontiguousarray(n[idx], np.float32))
        b['T'].write(np.ascontiguousarray(T, np.float32))
        self.VV[:-1, :, 0] = sim.u
        self.VV[:, :-1, 1] = sim.v
        b['V'].write(self.VV)
        M = sim.solid.astype(np.uint32) | (sim.ring.astype(np.uint32) << 2) | (sim.kind.astype(np.uint32) << 8) \
            | ((sim.aux.astype(np.uint32) & 255) << 16)
        if full:
            M |= (sim.walls_near().astype(np.uint32) << 1) | (np.clip(sim.spark_t, 0, 255).astype(np.uint32) << 24)
        b['M'].write(M)
        b['burnt'].write(np.zeros(4, np.uint32))
        N = len(G_SPECIES)
        pad = lambda a: tuple(float(x) for x in a) + (0.0,) * (N - S)
        slot = [-1] * N
        for i, q in enumerate(idx.tolist()):
            slot[q] = i
        edge = {'closed': 1, 'air': 2, 'void': 3, 'tunnel': 4}[sim.edges()] if full else 0
        kw = dict(W=W, H=H, S=S, edge=edge, cv=pad(sim.cvv[idx]), Mv=pad(sim.Mv[idx]), amb=pad(sim.amb[idx] * sim.atm), slot=tuple(slot),
                  atm=float(sim.atm), mach=float(sim.mach), snd=float(sim.snd_speed()), grav=float(sim.gravity), pmax=float(G_PUMP_PMAX),
                  wind=float(sim.fan_v) if sim.tunnel else 0.0, k=0)
        for nm in self.prog:
            self.put(nm, **kw)
        for k in range(steps):
            if full and sim.tunnel:
                sim.spin_fan()
                self.put('adv', wind=float(sim.fan_v))
            self.go('edge', 'force')
            self.swap(('V', 'Vo'))
            self.go('visc')
            self.swap(('V', 'Vo'))
            self.go('adv')
            self.swap(('V', 'Vo'))
            self.go('limit', 'heat', 'move')
            self.swap(('n', 'nn'), ('T', 'Tn'))
            if full:
                self.put('post', k=k)
                self.go('post')
        self.ctx.memory_barrier()
        out = np.empty((S, W, H), np.float32)
        self.read('n', out)
        n[idx] = out
        self.read('T', T)
        self.read('V', self.VV)
        sim.u[:] = self.VV[:-1, :, 0]
        sim.v[:] = self.VV[:, :-1, 1]
        sim.burn_e += float(np.frombuffer(b['burnt'].read(4), np.uint32)[0])


class GasSim:
    # 2d gas grid: each cell has amounts of each gas, a temperature, and flow on its faces.
    # walls are static cells, BLOCKs are rigid boxes that get shoved around by the gas
    def __init__(self):
        S = len(G_SPECIES)
        self.W2, self.H2 = GW + 2, GH + 2       # one ghost cell around the edge
        shape = (self.W2, self.H2)
        self.n = np.zeros((S,) + shape, np.float32)     # 1.0 = 1 atm worth at 20C
        self.T = np.full(shape, 293.0, np.float32)
        self.kind = np.zeros(shape, np.uint8)           # 0 gas, else index into G_SOLIDS
        self.strength = np.zeros(shape, np.float32)     # atm per cell of thickness, 0 = never breaks
        self.solid = np.zeros(shape, bool)              # walls + blocks, what the gas sees
        self.u = np.zeros((self.W2 - 1, self.H2), np.float32)
        self.v = np.zeros((self.W2, self.H2 - 1), np.float32)
        self.ring = np.ones(shape, bool)
        self.ring[1:-1, 1:-1] = False
        self.open = True                        # edges open to the outside
        self.void = False                       # ...and the outside is empty space (gas that gets out is gone)
        self.gpu = None                         # GasGPU when the switch is on and it is worth it
        self.tunnel = False                     # ...or wind blows in on the left and leaves on the right
        self.atm = 1.0                          # outside pressure
        self.mach = 0.5                         # wind tunnel speed
        self.fan_v = 0.0                        # what the fan does right now (spins up slowly)
        self.mag_key = False                    # F held: magnets that aren't linked to a sensor
        self.mag_dirty = True
        self.mag_src = None                     # pull (+) / push (-) of every magnet cell that is on
        self.mag_f = None                       # (fx, fy) field they make, None = all off
        self.burn_e = self.burst_e = self.fus_e = 0.0       # heat released / walls burst since the ui last looked
        self.burst_x, self.shards = 0.0, 0
        self.probes = {}                        # (x, y) -> thrust probe on a wall cell
        self.gravity = True
        self.starter = False                    # hold k: motor spins the shafts up
        self.manual_valves = False              # P held: opens valves that aren't linked to a sensor
        self.valve_open = np.zeros(shape, bool)
        self.relief_open = np.zeros(shape, bool)    # relief valves that popped open
        self.liq = np.zeros(shape, np.float32)      # liquid water in each cell
        self.cry = np.zeros((S,) + shape, np.float32)       # cold liquids, per gas
        self.cryT = np.full(shape, 77, np.float32)          # their temperature
        self.cry_on = False                     # any of it around?
        self.phi = np.zeros(shape, np.float32)      # neutron flux
        self.mol = np.zeros(shape, np.float32)      # molten fuel in each cell
        self.molT = np.full(shape, 293, np.float32)  # and how hot it is
        self.mol_pw = 0.0                           # decay heat the puddles keep making
        self.meltd = np.zeros(shape, np.float32)    # how far a wall has melted under molten fuel
        self.decay = np.zeros(shape, np.float32)    # decay heat stored in fuel
        self.scram = np.zeros(shape, bool)          # control rods slammed in by a sensor / circuit
        self.news = []                              # messages for the ui (meltdowns)
        self.link = np.full(shape, -1, np.int32)    # valve/igniter -> sensor key (x * H2 + y), -1 = manual
        self.sensors = {}                       # (x, y) -> dict(type, dir, level, on)
        self.spark_t = np.zeros(shape, np.int16)
        self.aux = np.zeros(shape, np.int8)        # filter gas / direction / level / source gas
        self.glinks = {}                        # (x, y) -> dict(id, tgt, role, on) circuit links
        self.shafts = []                        # dict(x, y, R, th, om)
        self.hinges = []                        # dict(kind, ref, ox, oy, cx, cy)
        self.rods = []                          # dict(a, b, L) between two hinges
        self.meshes = []                        # dict(a, b, k): two cogs whose teeth touch turn together
        self.chains = []                        # dict(a, b, k): two shafts joined by a chain (same direction, radius = ratio)
        self.wx = 0                             # world column of the left edge of the window (the world scrolls past it)
        self.slabs = {}                         # world slab index -> what was built there while it is out of the window
        self.rbs = []                           # free spinning bodies (plain solids), see make_rbody
        self.frames = []                        # physics objects: dict(x0, y0, w, h, fx, fy, vx, vy), a box of the world that moves as one
        self.cogmask = np.zeros(shape, bool)    # cells covered by cog bases and teeth right now
        self.comp_cache = {}
        self.has = set()
        self.passable = np.zeros(256, bool)
        self.passable[list(G_PASS)] = True
        self.near_wall = None
        self.active = {0, 1}                    # which gases exist (index into G_SPECIES)
        self.age = 0
        self.bodies = []                        # moving blocks
        self.debris = []                        # [x, y, vx, vy, life, color] bits of broken walls
        self.cvv = np.array(G_CV, np.float32)
        self.Mv = np.array(G_MASS, np.float32)
        self.cry_c = np.array([G_CRYO_C.get(g, 7.0) for g in G_SPECIES], np.float32)
        self.amb = self.mix(G_AIR)
        X, Y = np.meshgrid(np.arange(self.W2), np.arange(self.H2), indexing='ij')
        self.X, self.Y = X.astype(np.float32), Y.astype(np.float32)
        self.update_ambient()
        self.reset_air()

    def heat_cap(self, n):
        return self.weigh(n, self.cvv)

    def weigh(self, n, w):
        # sum of amount x w over the gases. not a matrix product on purpose: numpy would start its own threads, and those fight with the numba ones (10x slower)
        ix = [i for i in range(len(n)) if i in self.active]
        out = np.zeros(n.shape[1:], np.float32)
        for i in ix:
            out += w[i] * n[i]
        return out

    def mix(self, comp):
        v = np.zeros(len(G_SPECIES), np.float32)
        for k, f in comp.items():
            v[G_IDX[k]] = f
        return v

    def update_ambient(self):
        # the air outside, at whatever pressure is set
        self.amb_field = self.amb[:, None, None] * np.full((1, 1, self.H2), self.atm, np.float32)
        self.amb_ring = np.broadcast_to(self.amb_field, self.n.shape)[:, self.ring].copy()

    def edges(self):
        return 'tunnel' if self.tunnel else 'void' if self.void else 'air' if self.open else 'closed'

    def set_edges(self, mode):
        self.open, self.void, self.tunnel = mode != 'closed', mode == 'void', mode == 'tunnel'
        self.fan_v = 0.0
        self.rebuild()

    def ring_walls(self, sol):
        sol[self.ring] = not self.open
        if self.tunnel:
            sol[:, 0] = sol[:, -1] = True

    def snd_speed(self):
        # speed of sound in the outside air (cells / step)
        P = self.atm
        return math.sqrt(1.14 * P * min(G_K / (P + 0.02), 0.25 / (P + 0.001)))

    def walls_near(self):
        # gas cells touching a wall
        sol = self.solid
        if self.near_wall is None:
            w = np.zeros_like(sol)
            w[1:] |= sol[:-1]
            w[:-1] |= sol[1:]
            w[:, 1:] |= sol[:, :-1]
            w[:, :-1] |= sol[:, 1:]
            if G_COOLER in self.has:        # a cooler isn't a warm wall, or nothing could get down to 4K
                cl = self.kind == G_COOLER
                for dx, dy in G_DIRS:
                    w &= ~self.shift(cl, dx, dy)
            self.near_wall = w & ~sol
        return self.near_wall

    def spin_fan(self):
        self.fan_v += max(-G_FAN_RAMP, min(G_FAN_RAMP, self.wind() - self.fan_v))

    def wind(self):
        return min(0.9 * G_UMAX, self.mach * self.snd_speed())

    def outside(self):
        # gas cells connected to the edge of the world. fills whole straight runs at a time, so it only takes a few passes
        sol = self.solid.copy()
        sol[self.ring] = True
        m = np.zeros(sol.shape, bool)
        m[1, :] = m[-2, :] = m[:, 1] = m[:, -2] = True
        m &= ~sol
        idy = np.cumsum(sol.ravel())
        idx = np.cumsum(sol.T.ravel())
        while True:
            had = m.sum()
            m = (np.bincount(idy, m.ravel())[idy] > 0).reshape(m.shape) & ~sol
            m = (np.bincount(idx, m.T.ravel())[idx] > 0).reshape(m.shape[::-1]).T & ~sol
            if m.sum() == had:
                return m

    def set_atm(self, P):
        # new outside pressure: the free air follows right away, anything sealed off keeps what it has
        P = max(G_ATM_MIN, min(G_ATM_MAX, P))
        d = P - self.atm
        old, self.atm = self.atm, P
        self.update_ambient()
        if self.void or not d:
            return
        m = self.outside()
        n, T = self.n[:, m], self.T[m]
        if d < 0:
            p = np.maximum(n.sum(0) * T / 293, 1e-9)
            self.n[:, m] = n * np.maximum((p + d) / p, P / old)
        else:
            c, ca = self.cvv @ n, float(self.cvv @ self.amb) * d
            self.n[:, m] = n + self.amb[:, None] * d
            self.T[m] = (c * T + ca * 293) / (c + ca)
            self.active |= {0, 1}

    def reset_air(self):
        self.n[:] = 0 if self.void else self.amb_field
        self.T[:] = 293
        self.liq[:] = 0
        self.cry[:] = 0
        self.phi[:] = 0
        self.mol[:] = 0
        self.meltd[:] = 0
        self.mol_pw = 0.0
        self.decay[:] = 0
        self.n[:, self.solid] = 0
        self.u[:] = 0
        self.v[:] = 0
        self.active = {0, 1}

    def clear(self):
        self.probes = {}
        self.shafts, self.hinges, self.rods, self.meshes = [], [], [], []
        self.chains, self.frames, self.rbs = [], [], []
        self.slabs = {}
        self.cogmask[:] = False
        self.sensors = {}
        self.glinks = {}
        self.aux[:] = 0
        self.comp_cache = {}
        self.link[:] = -1
        self.valve_open[:] = False
        self.relief_open[:] = False
        self.mag_src = self.mag_f = None
        self.spark_t[:] = 0
        self.kind[:] = 0
        self.strength[:] = 0
        self.bodies = []
        self.debris = []
        self.rebuild()
        self.reset_air()

    def rebuild(self):
        sol = (self.kind > 0) & ~self.valve_open & ~self.relief_open & ~self.passable[self.kind]
        self.has = set(np.unique(self.kind).tolist())
        for b in self.bodies:
            sol[b['x']:b['x'] + b['w'], b['y']:b['y'] + b['h']] = True
        sol |= self.cogmask
        self.ring_walls(sol)
        self.solid = sol
        self.mag_dirty = True
        self.near_wall = None

    def body_mask(self, skip=None):
        m = np.zeros(self.solid.shape, bool)
        for b in self.bodies:
            if b is not skip:
                m[b['x']:b['x'] + b['w'], b['y']:b['y'] + b['h']] = True
        return m

    # editing
    def add_gas(self, mask, comp, amount):
        T_new = G_PL_T if 'PLASMA' in comp else 293
        mask = mask & ~self.solid
        if not mask.any():
            return
        vec = self.mix(comp) * amount
        self.active |= set(np.nonzero(vec)[0].tolist())
        c_old = (self.n[:, mask] * self.cvv[:, None]).sum(0)
        add_c = float((vec * self.cvv).sum())
        e = c_old * self.T[mask] + add_c * T_new
        self.n[:, mask] += vec[:, None]
        self.T[mask] = e / np.maximum(c_old + add_c, 1e-6)

    def drain(self, mask, keep):
        mask = mask & ~self.solid
        self.n[:, mask] *= keep
        self.liq[mask] *= keep
        self.cry[:, mask] *= keep

    def component(self, x, y):
        # all cells touching (x, y) with the same kind (so one click changes a whole filter / pump)
        k = self.kind[x, y]
        m = np.zeros(self.kind.shape, bool)
        if k == 0:
            return m
        todo = [(x, y)]
        m[x, y] = True
        while todo and m.sum() < 4000:
            cx, cy = todo.pop()
            for dx, dy in G_DIRS:
                nx, ny = cx + dx, cy + dy
                if 0 <= nx < self.W2 and 0 <= ny < self.H2 and not m[nx, ny] and self.kind[nx, ny] == k:
                    m[nx, ny] = True
                    todo.append((nx, ny))
        return m

    def comp_mask(self, key):
        m = self.comp_cache.get(key)
        if m is None:
            m = self.component(*key)
            self.comp_cache[key] = m
        return m

    def cycle(self, x, y):
        # click a placed filter / pump / heater ... to change its setting
        k = int(self.kind[x, y])
        m = self.component(x, y)
        a = int(self.aux[x, y])
        if k in (G_FILTER, G_SOURCE):
            a = (a + 1) % len(G_SPECIES)
        elif k in (G_CHECK, G_PUMP):
            a = (a + 1) % 4
        elif k in (G_HEATER, G_RELIEF):
            a = (a + 1) % 5
        elif k == G_COOLER:
            a = (a + 1) % len(G_COOL_LEVELS)
        elif k == G_CTRL:
            a = (a + 1) % 5
        elif k == G_MAGNET:
            a = (a + 1) % 4
            self.mag_dirty = True
        self.aux[m] = a
        return self.describe(x, y)

    def describe(self, x, y):
        k = int(self.kind[x, y])
        a = int(self.aux[x, y])
        if k == G_FILTER:
            return f'filter, only lets {G_NICE[G_SPECIES[a]]} through (click to change)'
        if k == G_SOURCE:
            return f'source of {G_NICE[G_SPECIES[a]]} (click to change)'
        if k == G_CHECK:
            return f'one-way valve, flows {G_DIR_NAMES[a]}'
        if k == G_PUMP:
            return f'pump, pushes {G_DIR_NAMES[a]}'
        if k == G_HEATER:
            return f'heater, {G_HEAT_LEVELS[a] - 273}C'
        if k == G_COOLER:
            return f'cooler, {G_COOL_LEVELS[a] - 273}C'
        if k == G_VENT:
            return 'vent, eats gas next to it'
        if k == G_RELIEF:
            return f'relief valve, pops open above {G_PRES_LEVELS[a]} atm, shuts again below 90% (click to change)'
        if k == G_EXCH:
            return f'heat exchanger wall, {float(self.T[x, y]) - 273:.0f}C, passes heat but no gas'
        if k == G_TURB:
            return f'turbine, flow {G_DIR_NAMES[a]} (click to turn), touch a shaft to drive it, or spin the shaft to push gas'
        if k == G_URAN:
            return (f'uranium fuel, {float(self.T[x, y]) - 273:.0f}C, flux {float(self.phi[x, y]):.1f}, '
                    f'decay heat {float(self.decay[x, y]):.2f}. needs water around it to go critical')
        if k == G_CTRL:
            sc = ', SCRAMMED' if self.scram[x, y] else ''
            return f'control rod, {a * 25}% in{sc} (click to change, link a sensor to scram it)'
        if k == G_MAGNET:
            on = self.mag_src is not None and self.mag_src[x, y] != 0
            how = 'linked to a sensor' if self.link[x, y] >= 0 else 'hold f to fire'
            return f"magnet, {G_MAG_LEVELS[a & 3][0]}, {'ON' if on else 'off, ' + how} (click to change)"
        if k == G_LINK:
            lk = self.glinks.get((x, y))
            if lk:
                what = 'sensor reading' if lk['role'] == 'tx' else G_SOLIDS[int(self.kind[lk['tgt']])][0].lower() if lk['tgt'] and self.kind[lk['tgt']] else 'nothing'
                return f"link {lk['id']} ({what}), {'ON' if lk.get('on') else 'off'}"
            return 'link'
        return ''

    def add_link(self, x, y, lid, tgt):
        if self.kind[x, y] or self.solid[x, y] or self.ring[x, y]:
            return False
        role = 'tx' if tgt in self.sensors else 'rx'
        self.kind[x, y] = G_LINK
        self.strength[x, y] = G_SOLIDS[G_LINK][1]
        self.n[:, x, y] = 0
        self.glinks[(x, y)] = dict(id=lid, tgt=tgt, role=role, on=False)
        self.rebuild()
        return True

    def links_tick(self):
        tx = {}
        changed = False
        for key, lk in self.glinks.items():
            tgt = lk['tgt']
            if lk['role'] == 'tx':
                sn = self.sensors.get(tgt)
                tx[lk['id']] = tx.get(lk['id'], 0) | int(bool(sn and sn['on']))
            else:
                st = bool(GAS_RX.get(lk['id'], 0))
                if st != lk['on']:
                    lk['on'] = st
                    changed = True
                    if st and self.kind[tgt] == G_IGNITER:
                        self.ignite(self.comp_mask(tgt))
        GAS_TX.clear()
        GAS_TX.update(tx)
        if changed:
            self.update_valves()

    def set_solid(self, mask, kind, link=-1):
        mask = mask & ~self.ring & ~self.body_mask() & (self.kind != G_SENSOR) & (self.kind != G_LINK)
        self.comp_cache = {}
        self.kind[mask] = kind
        self.aux[mask] = G_DEFAULT_AUX.get(kind, 0)
        self.strength[mask] = G_SOLIDS[kind][1]
        self.link[mask] = link if kind in G_LINKABLE else -1
        self.valve_open[mask] = False
        self.relief_open[mask] = False
        self.liq[mask] = 0
        self.cry[:, mask] = 0
        self.mol[mask] = 0
        self.phi[mask] = 0
        self.decay[mask] = 0
        self.n[:, mask] = 0
        self.T[mask] = 293
        self.rebuild()
        self.update_valves()

    def add_sensor(self, x, y, typ):
        if self.solid[x, y] or self.ring[x, y] or self.kind[x, y]:
            return False
        self.kind[x, y] = G_SENSOR
        self.strength[x, y] = G_SOLIDS[G_SENSOR][1]
        self.n[:, x, y] = 0
        self.sensors[(x, y)] = dict(type=typ, dir=0, level=2, on=False)
        self.rebuild()
        return True

    def remove_sensors(self, mask):
        for key in [k for k in self.glinks if mask[k]]:
            del self.glinks[key]
        for key in [k for k in self.sensors if mask[k]]:
            del self.sensors[key]
            self.link[self.link == key[0] * self.H2 + key[1]] = -1

    def sense(self, p):
        # check every sensor; linked igniters fire when it turns on, linked valves follow it
        bm = self.body_mask() if any(v['type'] == 'block' for v in self.sensors.values()) else None
        changed = False
        for (x, y), sn in self.sensors.items():
            t = sn['type']
            if t == 'block':
                dx, dy = G_DIRS[sn['dir']]
                on = False
                for k in range(1, G_SENSE_RANGE + 1):
                    cx, cy = x + dx * k, y + dy * k
                    if not (0 <= cx < self.W2 and 0 <= cy < self.H2):
                        break
                    if bm[cx, cy]:
                        on = True
                        break
                    if self.kind[cx, cy] and not self.valve_open[cx, cy]:
                        break       # can't see through walls
            elif t == 'timer':
                per = G_TIMER_PERIODS[sn['level']]
                on = (self.age % per) < max(1, int(per * G_TIMER_DUTY[sn['dir'] % 4]))
            elif t == 'hinge':
                dx, dy = G_DIRS[sn['dir']]
                on = False
                for h in self.hinges:
                    hx, hy = self.hinge_pos(h)[:2]
                    tt = (hx - x - 0.5) * dx + (hy - y - 0.5) * dy
                    pp = abs((hx - x - 0.5) * dy - (hy - y - 0.5) * dx)
                    if 0.4 <= tt <= G_SENSE_RANGE + 0.6 and pp <= 0.8:
                        on = True
                        break
            else:
                vals = []
                for dx, dy in G_DIRS:
                    cx, cy = x + dx, y + dy
                    if not self.solid[cx, cy]:
                        vals.append(float(self.T[cx, cy]) - 273 if t == 'temp' else float(p[cx, cy]))
                lim = G_TEMP_LEVELS[sn['level']] if t == 'temp' else G_PRES_LEVELS[sn['level']]
                on = bool(vals) and max(vals) > lim
            if on != sn['on']:
                sn['on'] = on
                changed = True
                if on:
                    self.ignite(self.link == x * self.H2 + y)
        if changed:
            self.update_valves()

    def update_valves(self):
        self.mag_dirty = True
        valve = self.kind == G_VALVE
        on_keys = [x * self.H2 + y for (x, y), sn in self.sensors.items() if sn['on']]
        if G_CTRL in self.has:
            sc = (self.kind == G_CTRL) & np.isin(self.link, on_keys)
            for lk in self.glinks.values():
                if lk['role'] == 'rx' and lk['on'] and lk['tgt'] and self.kind[lk['tgt']] == G_CTRL:
                    sc |= self.comp_mask(lk['tgt'])
            self.scram = sc
        want = valve & (((self.link < 0) & self.manual_valves) | np.isin(self.link, on_keys))
        for lk in self.glinks.values():
            if lk['role'] == 'rx' and lk['on'] and self.kind[lk['tgt']] == G_VALVE:
                want |= self.comp_mask(lk['tgt'])
        if (want == self.valve_open).all():
            return
        closing = self.valve_open & ~want
        self.valve_open = want
        self.rebuild()
        if closing.any():
            # closing squeezes whatever gas was in the valve into the open cells next to it
            xs, ys = np.nonzero(closing)
            for dx, dy in G_DIRS:
                nx, ny = xs + dx, ys + dy
                ok = ~self.solid[nx, ny]
                if ok.any():
                    self.merge_gas(xs[ok], ys[ok], nx[ok], ny[ok])
            self.n[:, closing] = 0
            self.T[closing] = 293

    def new_probe(self):
        return dict(hist=deque(maxlen=240), imp=[0.0, 0.0], peak=0.0, f=(0.0, 0.0))

    def add_probe(self, x, y):
        if not (self.kind[x, y] and self.solid[x, y]) or self.kind[x, y] in (G_SENSOR, G_LINK):
            return 'put the thrust probe on a wall of the engine'
        if (x, y) in self.probes:
            self.probes[(x, y)] = self.new_probe()
            return 'probe reset'
        if len(self.probes) >= 4:
            return 'up to 4 probes'
        self.probes[(x, y)] = self.new_probe()
        return 'thrust probe placed, it adds up the gas pressure on everything this wall is attached to'

    def probe_mask(self, x, y):
        key = ('thrust', x, y, int(self.solid.sum()))
        m = self.comp_cache.get(key)
        if m is None:
            m = np.zeros(self.kind.shape, bool)
            if self.solid[x, y]:
                m[x, y] = True
                todo = [(x, y)]
                while todo and m.sum() < 6000:
                    cx, cy = todo.pop()
                    for dx, dy in G_DIRS:
                        nx, ny = cx + dx, cy + dy
                        if 0 <= nx < self.W2 and 0 <= ny < self.H2 and not m[nx, ny] and self.solid[nx, ny] \
                                and self.kind[nx, ny] and not self.ring[nx, ny]:
                            m[nx, ny] = True
                            todo.append((nx, ny))
            self.comp_cache[key] = m
        return m

    def probe_tick(self, k=1):
        # net force of the gas pressure on the whole piece of structure the probe sits on (= thrust of an engine)
        p = self.n.sum(0) * self.T / 293
        gas = ~self.solid
        for (x, y), pr in self.probes.items():
            M = self.probe_mask(x, y)
            fx = float(p[:-1][M[1:] & gas[:-1]].sum()) - float(p[1:][M[:-1] & gas[1:]].sum())
            fy = float(p[:, :-1][M[:, 1:] & gas[:, :-1]].sum()) - float(p[:, 1:][M[:, :-1] & gas[:, 1:]].sum())
            pr['f'] = (fx, fy)
            pr['imp'][0] += fx * k
            pr['imp'][1] += fy * k
            mag = math.hypot(fx, fy)
            pr['peak'] = max(pr['peak'], mag)
            if self.age % 2 == 0 or k > 1:
                pr['hist'].append((fx, fy))

    def erase(self, mask):
        mask = mask & ~self.ring
        for key in [k for k in self.probes if mask[k]]:
            del self.probes[key]
        hit = mask & (self.kind > 0)
        self.comp_cache = {}
        self.remove_sensors(hit)
        self.aux[hit] = 0
        self.kind[hit] = 0
        self.strength[hit] = 0
        self.link[hit] = -1
        self.valve_open[hit] = False
        self.relief_open[hit] = False
        self.liq[mask] = 0
        self.cry[:, mask] = 0
        self.mol[mask] = 0
        self.T[hit] = 293      # the hole starts empty and gas rushes in
        self.bodies = [b for b in self.bodies
                       if not mask[b['x']:b['x'] + b['w'], b['y']:b['y'] + b['h']].any()]
        if self.rbs:
            self.rbs = [rb for rb in self.rbs if not mask[rb['cx'], rb['cy']].any()]
        if self.shafts or self.hinges:
            self.erase_mech(mask & ~self.ring)
        self.rebuild()

    def add_body(self, x0, y0, x1, y1, metal=False):
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        w, h = x1 - x0 + 1, y1 - y0 + 1
        if self.solid[x0:x1 + 1, y0:y1 + 1].any() or w * h < 1:
            return False
        self.n[:, x0:x1 + 1, y0:y1 + 1] = 0
        self.bodies.append(dict(x=x0, y=y0, w=w, h=h, vx=0.0, vy=0.0, fx=0.0, fy=0.0, metal=metal))
        self.rebuild()
        return True

    def set_magnets(self, on):
        self.mag_key = on
        self.mag_dirty = True

    def update_magnets(self):
        # which magnets are on, and the field they make together (only redone when something changed)
        self.mag_dirty = False
        mg = self.kind == G_MAGNET
        on_keys = [x * self.H2 + y for (x, y), sn in self.sensors.items() if sn['on']]
        on = mg & (((self.link < 0) & self.mag_key) | np.isin(self.link, on_keys))
        for lk in self.glinks.values():
            if lk['role'] == 'rx' and lk['on'] and lk['tgt'] and self.kind[lk['tgt']] == G_MAGNET:
                on |= self.comp_mask(lk['tgt'])
        src = np.where(on, np.array([v for _, v in G_MAG_LEVELS], np.float32)[self.aux & 3], 0)
        if self.mag_src is not None and (src == self.mag_src).all():
            return
        self.mag_src = src
        if not on.any():
            self.mag_f = None
            return
        W, H = 2 * self.W2, 2 * self.H2
        if getattr(self, '_mag_k', None) is None:
            dx = np.fft.fftfreq(W, 1 / W)[:, None]
            dy = np.fft.fftfreq(H, 1 / H)[None, :]
            self._mag_k = np.fft.rfft2(G_MAG_A / (1 + (dx * dx + dy * dy) / G_MAG_R ** 2) ** 1.5)
        pot = np.fft.irfft2(np.fft.rfft2(src, (W, H)) * self._mag_k, (W, H))[:self.W2, :self.H2]
        lim = lambda f: (G_MAG_FMAX * np.tanh(f / G_MAG_FMAX)).astype(np.float32)
        self.mag_f = lim(pot[1:] - pot[:-1]), lim(pot[:, 1:] - pot[:, :-1])      # on the cell faces, toward pull magnets

    def set_valves(self, on):
        self.manual_valves = on
        self.update_valves()

    def ignite(self, which=None):
        # which = mask of igniters to fire; default = every igniter not linked to a sensor
        ign = (self.kind == G_IGNITER) & ((self.link < 0) if which is None else which)
        if not ign.any():
            return
        m = ign.copy()
        for _ in range(2):
            g = m.copy()
            g[1:] |= m[:-1]
            g[:-1] |= m[1:]
            g[:, 1:] |= m[:, :-1]
            g[:, :-1] |= m[:, 1:]
            m = g
        self.spark_t[m & ~self.solid] = 8
        self.rf_heat(ign)

    def rf_heat(self, ign):
        # igniters near plasma pump heat into it from a distance
        pl = self.n[G_IDX['PLASMA']]
        if pl.max() < 1e-3:
            return
        near = np.zeros(ign.shape, bool)
        xs, ys = np.nonzero(ign)
        for x, y in zip(xs[::max(1, len(xs) // 40)].tolist(), ys[::max(1, len(ys) // 40)].tolist()):
            near |= (self.X - x) ** 2 + (self.Y - y) ** 2 <= G_PL_RF_R ** 2
        frac = pl / np.maximum(self.n.sum(0), 1e-6)
        m = near & (frac > 0.3) & ~self.solid
        self.T[m] = np.minimum(G_PL_MAX, self.T[m] + 8 * G_PL_RF * frac[m])

    # moving blocks
    def merge_gas(self, sx, sy, dx, dy):
        # pour the gas of cells (sx, sy) into cells (dx, dy), keeping the heat right
        if len(sx) == 0:
            return
        cs = self.cvv @ self.n[:, sx, sy]
        cd = self.cvv @ self.n[:, dx, dy]
        e = cs * self.T[sx, sy] + cd * self.T[dx, dy]
        self.n[:, dx, dy] += self.n[:, sx, sy]
        self.n[:, sx, sy] = 0
        self.T[dx, dy] = np.where(cs + cd > 1e-6, e / np.maximum(cs + cd, 1e-6), 293)

    def body_blocked(self, b, dx, dy):
        x, y, w, h = b['x'], b['y'], b['w'], b['h']
        if dx:
            lx, ly = x + w if dx > 0 else x - 1, np.arange(y, y + h)
        else:
            lx, ly = np.arange(x, x + w), y + h if dy > 0 else y - 1
        return bool((self.solid[lx, ly] | self.ring[lx, ly] | (self.kind[lx, ly] > 0)).any())

    def try_move(self, b, dx, dy):
        x, y, w, h = b['x'], b['y'], b['w'], b['h']
        if dx:
            lead = x + w if dx > 0 else x - 1
            trail = x if dx > 0 else x + w - 1
            rows = np.arange(y, y + h)
            lx, ly = np.full(h, lead), rows
            tx, ty = np.full(h, trail), rows
            bx, by = np.full(h, lead + dx), rows
        else:
            lead = y + h if dy > 0 else y - 1
            trail = y if dy > 0 else y + h - 1
            cols = np.arange(x, x + w)
            lx, ly = cols, np.full(w, lead)
            tx, ty = cols, np.full(w, trail)
            bx, by = cols, np.full(w, lead + dy)
        if (self.solid[lx, ly] | self.ring[lx, ly] | (self.kind[lx, ly] > 0)).any():
            return False
        # free the trailing edge, push the gas in front ahead (or behind if it's boxed in)
        self.solid[tx, ty] = False
        ok = ~(self.solid[bx, by] | self.ring[bx, by])
        self.merge_gas(lx[ok], ly[ok], bx[ok], by[ok])
        self.merge_gas(lx[~ok], ly[~ok], tx[~ok], ty[~ok])
        self.solid[lx, ly] = True
        self.T[lx, ly] = 293
        b['x'] += dx
        b['y'] += dy
        self.near_wall = None
        return True

    # ---- copy / paste of a region (cells, gas, blocks, sensors, links, shafts, hinges, rods)
    def copy_region(self, x0, y0, x1, y1, gas=True):
        x0, x1 = sorted((max(1, x0), min(self.W2 - 2, x1)))
        y0, y1 = sorted((max(1, y0), min(self.H2 - 2, y1)))
        sl = (slice(x0, x1 + 1), slice(y0, y1 + 1))
        inside = lambda x, y: x0 <= x <= x1 and y0 <= y <= y1
        clip = dict(w=x1 - x0 + 1, h=y1 - y0 + 1, x0=x0, y0=y0,
                    n=self.n[(slice(None),) + sl].copy() if gas else None, T=self.T[sl].copy() if gas else None, kind=self.kind[sl].copy(),
                    strength=self.strength[sl].copy(), aux=self.aux[sl].copy(), link=self.link[sl].copy())
        clip['sensors'] = {k: dict(v) for k, v in self.sensors.items() if inside(*k)}
        clip['glinks'] = {k: dict(v) for k, v in self.glinks.items() if inside(*k)}
        bodies = [b for b in self.bodies if inside(b['x'], b['y']) and inside(b['x'] + b['w'] - 1, b['y'] + b['h'] - 1)]
        shafts = [q for q in self.shafts if inside(q['x'] - q['R'] - q.get('tl', 0), q['y'] - q['R'] - q.get('tl', 0))
                  and inside(q['x'] + q['R'] + q.get('tl', 0), q['y'] + q['R'] + q.get('tl', 0))]
        clip['bodies'], clip['shafts'] = bodies, shafts
        hs = [h for h in self.hinges if any(h['ref'] is o for o in (bodies if h['kind'] == 'body' else shafts))]
        clip['hinges'] = hs
        clip['rods'] = [r for r in self.rods if any(r['a'] is h for h in hs) and any(r['b'] is h for h in hs)]
        clip['meshes'] = [m for m in self.meshes if any(m['a'] is q for q in shafts) and any(m['b'] is q for q in shafts)]
        clip['chains'] = [m for m in self.chains if any(m['a'] is q for q in shafts) and any(m['b'] is q for q in shafts)]
        return clip

    def paste(self, clip, ox, oy):
        # ox, oy = where the top-left corner of the copy lands
        dx, dy = ox - clip['x0'], oy - clip['y0']
        w, h = clip['w'], clip['h']
        if ox < 1 or oy < 1 or ox + w > self.W2 - 1 or oy + h > self.H2 - 1:
            return False
        sl = (slice(ox, ox + w), slice(oy, oy + h))
        mask = np.zeros(self.kind.shape, bool)
        mask[sl] = True
        self.erase(mask)
        for b in [b for b in self.bodies if mask[b['x']:b['x'] + b['w'], b['y']:b['y'] + b['h']].any()]:
            self.bodies.remove(b)
        if clip['n'] is not None:
            self.n[(slice(None),) + sl] = clip['n']
            self.T[sl] = clip['T']
        self.kind[sl] = clip['kind']
        self.strength[sl] = clip['strength']
        self.aux[sl] = clip['aux']
        old_h2 = self.H2
        lk = clip['link'].copy()
        # valve / igniter -> sensor links point at cells, so shift them with the copy
        for ix in range(w):
            for iy in range(h):
                v = lk[ix, iy]
                if v >= 0:
                    sx, sy = divmod(int(v), self.H2)
                    lk[ix, iy] = (sx + dx) * self.H2 + (sy + dy) if (sx, sy) in clip['sensors'] else -1
        self.link[sl] = lk
        self.valve_open[sl] = False
        for (x, y), v in clip['sensors'].items():
            v = dict(v)
            v['on'] = False
            self.sensors[(x + dx, y + dy)] = v
        for (x, y), v in clip['glinks'].items():
            v = dict(v)
            v['on'] = False
            t = v['tgt']
            v['tgt'] = (t[0] + dx, t[1] + dy) if t and clip['x0'] <= t[0] < clip['x0'] + w and clip['y0'] <= t[1] < clip['y0'] + h else None
            if v['tgt']:
                self.glinks[(x + dx, y + dy)] = v
            else:
                self.kind[x + dx, y + dy] = 0
        newb, news = {}, {}
        for b in clip['bodies']:
            nb = dict(b)
            nb['x'] += dx
            nb['y'] += dy
            nb['vx'] = nb['vy'] = 0.0
            nb['fx'] = nb['fy'] = 0.0
            self.bodies.append(nb)
            newb[id(b)] = nb
        for q in clip['shafts']:
            nq = dict(q)
            nq['x'] += dx
            nq['y'] += dy
            nq['om'] = 0.0
            nq['grace'] = 200
            self.shafts.append(nq)
            news[id(q)] = nq
        newh = {}
        for h_ in clip['hinges']:
            nh = dict(h_)
            nh['ref'] = (newb if h_['kind'] == 'body' else news)[id(h_['ref'])]
            self.hinges.append(nh)
            newh[id(h_)] = nh
        for r in clip['rods']:
            self.rods.append(dict(a=newh[id(r['a'])], b=newh[id(r['b'])], L=r['L']))
        for m in clip['meshes']:
            self.meshes.append(dict(a=news[id(m['a'])], b=news[id(m['b'])], k=m['k']))
        for m in clip.get('chains', []):
            self.chains.append(dict(a=news[id(m['a'])], b=news[id(m['b'])], k=m['k']))
        self.comp_cache = {}
        self.rebuild()
        self.update_valves()
        if clip['n'] is not None:
            self.active |= set(np.nonzero(clip['n'].reshape(clip['n'].shape[0], -1).max(1) > 1e-7)[0].tolist())
        return True

    # ---- crankshafts: shafts spin, hinges sit on blocks / shafts, rods hold two hinges a fixed distance apart
    def shaft_inertia(self, sh):
        R = sh['R']
        n = sh.get('teeth', 0)
        dens = G_COG_DENS if n else G_SHAFT_DENS      # cogs are light, shafts are the flywheels
        I = 0.5 * dens * math.pi * R ** 4
        if n:
            tl = sh['tl']
            I += dens * n * tl * (math.pi * R / n) * (R + tl / 2) ** 2     # the teeth
        return I

    def cog_cells(self, sh):
        # (x0, y0, mask) of the cells a cog covers: base disk plus teeth (half of each tooth period)
        R, tl, n = sh['R'], sh['tl'], sh['teeth']
        Ro = R + tl
        x0, x1 = max(1, int(sh['x'] - Ro) - 1), min(self.W2 - 2, int(sh['x'] + Ro) + 2)
        y0, y1 = max(1, int(sh['y'] - Ro) - 1), min(self.H2 - 2, int(sh['y'] + Ro) + 2)
        if x1 < x0 or y1 < y0:
            return x0, y0, np.zeros((0, 0), bool)
        rx = np.arange(x0, x1 + 1)[:, None] + 0.5 - sh['x']
        ry = np.arange(y0, y1 + 1)[None, :] + 0.5 - sh['y']
        r = np.hypot(rx, ry)
        P = 2 * math.pi / n
        ph = np.mod(np.arctan2(ry, rx) - sh['th'], P)
        return x0, y0, (r <= R) | ((r <= Ro) & (ph < P / 2))

    def update_cogs(self):
        # rotating cogs are solid: cells they sweep over push their gas out of the way, cells they leave are empty
        cogs = [sh for sh in self.shafts if sh.get('teeth')]
        cm = np.zeros(self.kind.shape, bool)
        for sh in cogs:
            x0, y0, m = self.cog_cells(sh)
            cm[x0:x0 + m.shape[0], y0:y0 + m.shape[1]] |= m
        for rb in self.rbs:
            cm[rb['cx'], rb['cy']] = True
        if (cm == self.cogmask).all():
            return
        new = cm & ~self.cogmask & ~self.solid
        self.cogmask = cm
        self.rebuild()
        if new.any():
            # squeeze the gas of newly covered cells evenly into the open cells around them (energy kept)
            xs, ys = np.nonzero(new)
            S = self.n.shape[0]
            amt = self.n[:, xs, ys].copy()
            es = (self.cvv @ amt) * self.T[xs, ys]
            oks = [~self.solid[xs + dx, ys + dy] for dx, dy in G_DIRS]
            cnt = np.maximum(sum(o.astype(np.int32) for o in oks), 1)
            e_before = (self.cvv @ self.n.reshape(S, -1)).reshape(self.T.shape) * self.T
            e_add = np.zeros(self.T.shape, np.float32)
            touched = np.zeros(self.T.shape, bool)
            for (dx, dy), ok in zip(G_DIRS, oks):
                if not ok.any():
                    continue
                tx, ty = xs[ok] + dx, ys[ok] + dy
                for sp in range(S):
                    if amt[sp, ok].any():
                        np.add.at(self.n[sp], (tx, ty), amt[sp, ok] / cnt[ok])
                np.add.at(e_add, (tx, ty), es[ok] / cnt[ok])
                touched[tx, ty] = True
            self.n[:, new] = 0
            c_new = (self.cvv @ self.n.reshape(S, -1)).reshape(self.T.shape)
            m = touched & ~self.solid & (c_new > 1e-6)
            self.T[m] = (e_before[m] + e_add[m]) / c_new[m]
        self.T[self.solid] = 293

    def cog_torque(self, p):
        # gas pushes on the teeth with its flow: force ~ density x (gas speed - surface speed) on every exposed face.
        # the surface speed part is solved implicitly, so it can only ever slow a cog down toward the gas speed
        ucell = np.zeros(self.kind.shape, np.float32)
        vcell = np.zeros(self.kind.shape, np.float32)
        ucell[1:-1, :] = 0.5 * (self.u[:-1] + self.u[1:])
        vcell[:, 1:-1] = 0.5 * (self.v[:, :-1] + self.v[:, 1:])
        rho = self.n.sum(0)
        for sh in self.shafts:
            if not sh.get('teeth'):
                continue
            x0, y0, m = self.cog_cells(sh)
            if not m.any():
                continue
            xs, ys = np.nonzero(m)
            gx, gy = xs + x0, ys + y0
            rx, ry = gx + 0.5 - sh['x'], gy + 0.5 - sh['y']
            tau = D = 0.0
            om = sh['om']
            for dx, dy in G_DIRS:
                nx, ny = gx + dx, gy + dy
                o = ~self.solid[nx, ny]
                if not o.any():
                    continue
                rfx, rfy = rx[o] + 0.5 * dx, ry[o] + 0.5 * dy
                q = rfx * dy - rfy * dx
                kr = G_COG_FLOW * np.minimum(rho[nx[o], ny[o]], 8.0)
                c_in = -(ucell[nx[o], ny[o]] * dx + vcell[nx[o], ny[o]] * dy) + om * q    # how fast the gas hits the face
                tau += float((-kr * c_in * np.abs(c_in) * q).sum())
                D += float((2 * kr * np.abs(c_in) * q * q).sum())
                # plain pressure on the face pushes it inwards, damped below so the wake can't spin it up by itself
                rf = np.minimum(rho[nx[o], ny[o]], 8.0)
                tau += float((-p[nx[o], ny[o]] * q).sum()) * G_PUSH * G_COG_PUSH
                D += float((G_COG_DAMP * rf * q * q).sum())
            I = self.shaft_inertia(sh)
            if sh.get('grace', 0) > 0:
                sh['grace'] -= 1
                tau = 0.0
            sh['om'] = (om + tau / (I + D)) * G_COG_FRICTION

    def mesh_phase(self, a, b):
        # turn b so its teeth fall into the gaps of a, along the line between them, then lock the pair
        phi = math.atan2(b['y'] - a['y'], b['x'] - a['x'])
        PA, PB = 2 * math.pi / a['teeth'], 2 * math.pi / b['teeth']
        fa = math.fmod(phi - a['th'], PA) / PA % 1.0
        fb = (fa + 0.5) % 1.0
        b['th'] = (phi + math.pi - fb * PB) % (2 * math.pi)

    def pitch(self, sh):
        return sh['R'] + sh['tl'] / 2

    def cpitch(self, sh):
        return sh['R'] + sh.get('tl', 0) / 2

    def add_chain(self, a, b):
        if a is b:
            return 'pick two different shafts'
        for m in self.chains:
            if (m['a'] is a and m['b'] is b) or (m['a'] is b and m['b'] is a):
                self.chains.remove(m)
                return 'chain removed'
        self.chains.append(dict(a=a, b=b, k=a['th'] * self.cpitch(a) - b['th'] * self.cpitch(b)))
        ra, rb = self.cpitch(a), self.cpitch(b)
        return f'chain on, ratio {ra / rb:.2f} : 1'

    def near_shaft(self, fx, fy):
        best, bd = None, 1e9
        for sh in self.shafts:
            d = math.hypot(sh['x'] - fx, sh['y'] - fy)
            if d <= sh['R'] + sh.get('tl', 0) and d < bd:
                best, bd = sh, d
        return best

    def toggle_wheel(self, fx, fy):
        sh = self.near_shaft(fx, fy)
        if sh is None:
            return 'wheels only go on shafts'
        if sh.get('teeth'):
            return 'cogs cannot be wheels, use a plain shaft'
        sh['wheel'] = not sh.get('wheel')
        return 'wheel on' if sh['wheel'] else 'wheel off'

    # ---- the world is wider than the window: it scrolls past in slabs, and what was built is kept in storage
    def pack_slab(self, lo, hi):
        k = (self.wx + lo - 1) // G_SLAB
        import copy
        clip = copy.deepcopy(self.copy_region(lo, 1, hi, self.H2 - 2, gas=False))      # a snapshot, not the live parts
        if (clip['kind'] > 0).any() or clip['bodies'] or clip['shafts'] or clip['sensors']:
            self.slabs[k] = clip
        else:
            self.slabs.pop(k, None)

    def scroll_world(self, d):
        # d = +1: the window moves right along the world, -1: left. returns an error text or None
        amt = G_SLAB * d
        W2, H2 = self.W2, self.H2
        gw = W2 - 2
        lo = 1 if d > 0 else gw - G_SLAB + 1
        hi = lo + G_SLAB - 1
        for f in self.frames:
            if not (f['x0'] + f['w'] - 1 < lo or f['x0'] > hi):
                return 'a physics object is in the way, move it first'
        for rb in self.rbs:
            if ((rb['cx'] >= lo) & (rb['cx'] <= hi)).any():
                return 'a spinning body is in the way, move it first'
        self.pack_slab(lo, hi)
        for arr in (self.T, self.kind, self.strength, self.valve_open, self.relief_open, self.liq, self.phi,
                    self.decay, self.scram, self.aux, self.link, self.spark_t, self.cogmask, self.u, self.v,
                    self.mol, self.molT, self.cryT):
            arr[:] = np.roll(arr, -amt, axis=0)
        self.n[:] = np.roll(self.n, -amt, axis=1)
        self.cry[:] = np.roll(self.cry, -amt, axis=1)
        e0 = gw - G_SLAB + 1 if d > 0 else 1         # the slab that comes in
        cols = slice(e0, e0 + G_SLAB)
        for c_ in (slice(0, 1), slice(W2 - 1, W2), cols):
            self.kind[c_] = 0
            self.strength[c_] = 0
            self.aux[c_] = 0
            self.link[c_] = -1
            self.valve_open[c_] = False
            self.relief_open[c_] = False
            self.scram[c_] = False
            self.cogmask[c_] = False
            for arr in (self.liq, self.phi, self.decay, self.spark_t, self.u, self.v, self.mol):
                arr[c_] = 0
            self.T[c_] = 293
            self.cry[:, c_] = 0
            self.n[:, c_] = 0 if self.void else self.amb_field
        if self.tunnel:
            self.u[cols] = self.fan_v
        self.wx += amt
        # everything that lives in the window moves with it
        for b in self.bodies:
            b['x'] -= amt
        for q in self.shafts:
            q['x'] -= amt
        for f in self.frames:
            f['x0'] -= amt
        for rb in self.rbs:
            rb['x'] -= amt
            rb['cx'] = rb['cx'] - amt
        for dbr in self.debris:
            dbr[0] -= amt
        self.sensors = {(k[0] - amt, k[1]): v for k, v in self.sensors.items()}
        self.probes = {(k[0] - amt, k[1]): v for k, v in self.probes.items()}
        gl = {}
        for k, v in self.glinks.items():
            t = v['tgt']
            if t:
                v['tgt'] = (t[0] - amt, t[1])
            gl[(k[0] - amt, k[1])] = v
        self.glinks = gl
        self.link[self.link >= 0] -= amt * H2
        gone = len([b for b in self.bodies if b['x'] < 1 or b['x'] + b['w'] > W2 - 1]) \
            + len([q for q in self.shafts if not (1 <= q['x'] < W2 - 1)])
        self.bodies = [b for b in self.bodies if not (b['x'] < 1 or b['x'] + b['w'] > W2 - 1)]
        self.shafts = [q for q in self.shafts if 1 <= q['x'] < W2 - 1]
        self.sensors = {k: v for k, v in self.sensors.items() if 1 <= k[0] < W2 - 1}
        self.probes = {k: v for k, v in self.probes.items() if 1 <= k[0] < W2 - 1}
        self.glinks = {k: v for k, v in self.glinks.items() if 1 <= k[0] < W2 - 1 and (v['tgt'] is None or 1 <= v['tgt'][0] < W2 - 1)}
        valid = [x * H2 + y for (x, y) in self.sensors]
        self.link[(self.link >= 0) & ~np.isin(self.link, valid)] = -1
        self.prune_mech()
        k = (self.wx + e0 - 1) // G_SLAB
        clip = self.slabs.get(k)
        self.comp_cache = {}
        self.cogmask[:] = False
        self.rebuild()
        if clip is not None:
            self.paste(clip, e0, 1)
        self.update_cogs()
        self.rebuild()
        self.u[:] = np.clip(self.u, -G_UMAX, G_UMAX)
        return None

    def follow_frame(self):
        # a driving physics object pulls the window along with it
        for f in self.frames:
            if not any(q.get('wheel') for q in self.frame_shafts(f)):
                continue
            cx = f['x0'] + f['w'] / 2.0
            if cx > self.W2 - 64:
                return 1 if self.scroll_world(1) is None else 0
            if cx < 64:
                return -1 if self.scroll_world(-1) is None else 0
        return 0

    def save_world(self, path):
        import pickle
        try:
            if self.slabs:
                tmp = path + '.tmp'
                with open(tmp, 'wb') as f_:
                    pickle.dump(self.slabs, f_, protocol=4)
                os.replace(tmp, path)
            elif os.path.exists(path):
                os.remove(path)
        except OSError:
            pass

    def load_world(self, path):
        import pickle
        self.slabs = {}
        try:
            if os.path.exists(path):
                with open(path, 'rb') as f_:
                    d_ = pickle.load(f_)
                if isinstance(d_, dict):
                    self.slabs = d_
        except Exception:
            self.slabs = {}

    # ---- spinning bodies: a pile of plain solid cells that turns into a free rigid body (it can rotate)
    def make_rbody(self, x0, y0, x1, y1):
        # None = this selection can't be a free body (it has parts / mechanisms in it)
        x0, x1 = sorted((max(1, x0), min(self.W2 - 2, x1)))
        y0, y1 = sorted((max(1, y0), min(self.H2 - 2, y1)))
        sl = (slice(x0, x1 + 1), slice(y0, y1 + 1))
        ins = lambda x, y: x0 <= x <= x1 and y0 <= y <= y1
        if any(x0 <= q['x'] <= x1 + 1 and y0 <= q['y'] <= y1 + 1 for q in self.shafts):
            return None
        if any(ins(*k) for k in list(self.sensors) + list(self.glinks) + list(self.probes)):
            return None
        kinds = self.kind[sl]
        if ((kinds > 0) & ~np.isin(kinds, G_RB_KINDS)).any():
            return None
        bods = []
        for b in self.bodies:
            inx = not (b['x'] + b['w'] - 1 < x0 or b['x'] > x1 or b['y'] + b['h'] - 1 < y0 or b['y'] > y1)
            if inx:
                if not (ins(b['x'], b['y']) and ins(b['x'] + b['w'] - 1, b['y'] + b['h'] - 1)):
                    return None
                bods.append(b)
        cells = []                      # (x, y, kind, strength)
        xs, ys = np.nonzero(kinds > 0)
        for a_, b_ in zip(xs.tolist(), ys.tolist()):
            cells.append((x0 + a_, y0 + b_, int(kinds[a_, b_]), float(self.strength[x0 + a_, y0 + b_])))
        for b in bods:
            for cx in range(b['x'], b['x'] + b['w']):
                for cy in range(b['y'], b['y'] + b['h']):
                    cells.append((cx, cy, 255, 0.0))
        if not cells:
            return None
        for x_, y_, k_, st_ in cells:
            if k_ != 255:
                self.kind[x_, y_] = 0
                self.strength[x_, y_] = 0
        for b in bods:
            self.bodies.remove(b)
        self.prune_mech()
        gx0 = min(c[0] for c in cells)
        gy0 = min(c[1] for c in cells)
        gw = max(c[0] for c in cells) - gx0 + 1
        gh = max(c[1] for c in cells) - gy0 + 1
        grid = np.full((gw, gh), -1, np.int32)
        for i, c in enumerate(cells):
            grid[c[0] - gx0, c[1] - gy0] = i
        N = len(cells)
        gi = np.array([c[0] - gx0 for c in cells], np.float64) + 0.5
        gj = np.array([c[1] - gy0 for c in cells], np.float64) + 0.5
        cmx, cmy = float(gi.mean()), float(gj.mean())
        rr = (gi - cmx) ** 2 + (gj - cmy) ** 2
        rb = dict(gw=gw, gh=gh, grid=grid, kind=np.array([c[2] for c in cells], np.uint8),
                  strength=np.array([c[3] for c in cells], np.float32),
                  cmx=cmx, cmy=cmy, x=gx0 + cmx, y=gy0 + cmy, th=0.0, vx=0.0, vy=0.0, om=0.0,
                  m=float(N), I=float(rr.sum() + N / 6.0), r=float(math.sqrt(rr.max()) + 1.0))
        rb['col'] = np.array([G_BLOCK_COLOR if c[2] == 255 else G_SOLIDS[c[2]][2] for c in cells], np.uint8)
        self.rb_pose(rb)
        self.rbs.append(rb)
        self.rebuild()
        return rb

    def rb_raster(self, rb, x, y, th):
        r = rb['r'] + 1.5
        ix0, ix1 = max(0, int(math.floor(x - r))), min(self.W2 - 1, int(math.ceil(x + r)))
        iy0, iy1 = max(0, int(math.floor(y - r))), min(self.H2 - 1, int(math.ceil(y + r)))
        if ix1 < ix0 or iy1 < iy0:
            e = np.zeros(0, np.int64)
            return e, e, e
        X = (np.arange(ix0, ix1 + 1)[:, None] + 0.5 - x)
        Y = (np.arange(iy0, iy1 + 1)[None, :] + 0.5 - y)
        c, s_ = math.cos(th), math.sin(th)
        gi = np.floor(c * X + s_ * Y + rb['cmx']).astype(np.int64)
        gj = np.floor(-s_ * X + c * Y + rb['cmy']).astype(np.int64)
        ok = (gi >= 0) & (gi < rb['gw']) & (gj >= 0) & (gj < rb['gh'])
        idx = np.full(gi.shape, -1, np.int64)
        idx[ok] = rb['grid'][gi[ok], gj[ok]]
        m = idx >= 0
        xs, ys = np.nonzero(m)
        return xs + ix0, ys + iy0, idx[m]

    def rb_pose(self, rb):
        rb['cx'], rb['cy'], rb['ci'] = self.rb_raster(rb, rb['x'], rb['y'], rb['th'])

    def rb_foreign(self, rb):
        fm = self.solid | self.ring
        fm[rb['cx'], rb['cy']] = False
        for f in self.frames:
            fm[f['x0']:f['x0'] + f['w'], f['y0']:f['y0'] + f['h']] = True
        return fm

    def move_rbodies(self, p):
        for rb in list(self.rbs):
            cx, cy = rb['cx'], rb['cy']
            if len(cx) == 0:
                self.rbs.remove(rb)
                continue
            Fx = Fy = tau = 0.0
            for dx, dy in G_DIRS:
                nx, ny = cx + dx, cy + dy
                g = ~self.solid[nx, ny]
                pp = p[nx, ny] * g
                fx_, fy_ = -dx * pp, -dy * pp
                Fx += float(fx_.sum())
                Fy += float(fy_.sum())
                rx = cx + 0.5 + 0.5 * dx - rb['x']
                ry = cy + 0.5 + 0.5 * dy - rb['y']
                tau += float((rx * fy_ - ry * fx_).sum())
            m, I = rb['m'], rb['I']
            rb['vx'] = (rb['vx'] + Fx * G_PUSH / m) * 0.999
            rb['vy'] = (rb['vy'] + Fy * G_PUSH / m + (G_BODY_G if self.gravity else 0)) * 0.999
            rb['om'] = (rb['om'] + tau * G_PUSH / I) * 0.998
            vmax = 0.45
            rb['vx'] = max(-vmax, min(vmax, rb['vx']))
            rb['vy'] = max(-vmax, min(vmax, rb['vy']))
            wmax = vmax / rb['r']
            rb['om'] = max(-wmax, min(wmax, rb['om']))
            self.rb_move(rb)
        self.update_cogs()

    def rb_move(self, rb):
        fm = self.rb_foreign(rb)
        x, y, th = rb['x'] + rb['vx'], rb['y'] + rb['vy'], rb['th'] + rb['om']
        old = (rb['x'], rb['y'], rb['th'])
        m, I = rb['m'], rb['I']
        ok = False
        for _ in range(4):
            wx, wy, _i = self.rb_raster(rb, x, y, th)
            hit = fm[wx, wy]
            if not hit.any():
                ok = True
                break
            hx, hy = wx[hit], wy[hit]
            Nx = Ny = 0.0
            for ddx in range(-2, 3):
                for ddy in range(-2, 3):
                    if ddx or ddy:
                        v = fm[np.clip(hx + ddx, 0, self.W2 - 1), np.clip(hy + ddy, 0, self.H2 - 1)]
                        Nx -= ddx * float(v.sum())
                        Ny -= ddy * float(v.sum())
            L = math.hypot(Nx, Ny)
            if L < 1e-6:
                Nx, Ny = x - float(hx.mean()) - 0.5, y - float(hy.mean()) - 0.5
                L = math.hypot(Nx, Ny) or 1.0
            Nx, Ny = Nx / L, Ny / L
            for _k in range(10):
                x += Nx * 0.2
                y += Ny * 0.2
                wx, wy, _i = self.rb_raster(rb, x, y, th)
                if not fm[wx, wy].any():
                    break
            rx, ry = float(hx.mean()) + 0.5 - x, float(hy.mean()) + 0.5 - y
            vcx, vcy = rb['vx'] - rb['om'] * ry, rb['vy'] + rb['om'] * rx
            vn = vcx * Nx + vcy * Ny
            if vn < 0:
                rn = rx * Ny - ry * Nx
                e = 0.0 if -vn < 0.03 else G_RB_E
                j = -(1 + e) * vn / (1.0 / m + rn * rn / I)
                rb['vx'] += j * Nx / m
                rb['vy'] += j * Ny / m
                rb['om'] += rn * j / I
                tx, ty = -Ny, Nx
                vt = vcx * tx + vcy * ty
                rt = rx * ty - ry * tx
                jt = -vt / (1.0 / m + rt * rt / I)
                jt = max(-G_RB_MU * j, min(G_RB_MU * j, jt))
                rb['vx'] += jt * tx / m
                rb['vy'] += jt * ty / m
                rb['om'] += rt * jt / I
        if not ok:
            x, y, th = old
            rb['vx'] *= 0.5
            rb['vy'] *= 0.5
            rb['om'] *= 0.5
        rb['x'], rb['y'], rb['th'] = x, y, th
        self.rb_pose(rb)

    def rb_rows(self, k, rb):
        ii, jj = np.nonzero(rb['grid'] >= 0)
        idx = rb['grid'][ii, jj]
        return [[k, int(a), int(b), int(rb['kind'][i]), int(rb['strength'][i])] for a, b, i in zip(ii.tolist(), jj.tolist(), idx.tolist())]

    def load_rbs(self, meta, cells):
        for k, row in enumerate(meta.tolist()):
            x, y, th, vx, vy, om, cmx, cmy, gw, gh = row
            gw, gh = int(gw), int(gh)
            mine = cells[cells[:, 0] == k]
            grid = np.full((gw, gh), -1, np.int32)
            kinds, stre, cols = [], [], []
            for i, (_k, gi, gj, kd, st) in enumerate(mine.tolist()):
                grid[gi, gj] = i
                kinds.append(kd)
                stre.append(st)
                cols.append(G_BLOCK_COLOR if kd == 255 else G_SOLIDS[kd][2])
            N = max(1, len(kinds))
            ii, jj = np.nonzero(grid >= 0)
            rr = (ii + 0.5 - cmx) ** 2 + (jj + 0.5 - cmy) ** 2
            rb = dict(gw=gw, gh=gh, grid=grid, kind=np.array(kinds, np.uint8), strength=np.array(stre, np.float32),
                      col=np.array(cols, np.uint8), cmx=cmx, cmy=cmy, x=x, y=y, th=th, vx=vx, vy=vy, om=om,
                      m=float(N), I=float(rr.sum() + N / 6.0), r=float(math.sqrt(rr.max() if len(rr) else 1.0) + 1.0))
            self.rb_pose(rb)
            self.rbs.append(rb)

    def freeze_rbody(self, rb):
        # turn it back into ordinary static cells where it is now
        for x, y, i in zip(rb['cx'].tolist(), rb['cy'].tolist(), rb['ci'].tolist()):
            k = int(rb['kind'][i])
            self.kind[x, y] = G_WALL if k == 255 else k
            self.strength[x, y] = rb['strength'][i]
        self.rbs.remove(rb)
        self.cogmask[:] = False
        self.update_cogs()
        self.rebuild()

    def release_rbodies(self, x0, y0, x1, y1):
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        gone = [rb for rb in self.rbs
                if ((rb['cx'] >= x0) & (rb['cx'] <= x1) & (rb['cy'] >= y0) & (rb['cy'] <= y1)).any()]
        for rb in gone:
            self.freeze_rbody(rb)
        return len(gone)

    # ---- physics objects: a box of the world (walls, gas inside, blocks, shafts, rods) that moves as one piece
    def frame_at(self, x, y, pad=0.01):
        for f in self.frames:
            if f['x0'] - pad <= x <= f['x0'] + f['w'] + pad and f['y0'] - pad <= y <= f['y0'] + f['h'] + pad:
                return f
        return None

    def foff(self, x, y):
        # how far (in cells) the physics object at this spot is shifted from its whole-cell position
        f = self.frame_at(x, y)
        return (f['fx'], f['fy']) if f else (0.0, 0.0)

    def hoff(self, h):
        r = h['ref']
        if h['kind'] == 'body':
            return self.foff(r['x'] + r['w'] / 2.0, r['y'] + r['h'] / 2.0)
        return self.foff(r['x'], r['y'])

    def make_frame(self, x0, y0, x1, y1):
        x0, x1 = sorted((max(1, x0), min(self.W2 - 2, x1)))
        y0, y1 = sorted((max(1, y0), min(self.H2 - 2, y1)))
        w, h = x1 - x0 + 1, y1 - y0 + 1
        for f in self.frames:
            if not (x1 < f['x0'] or x0 >= f['x0'] + f['w'] or y1 < f['y0'] or y0 >= f['y0'] + f['h']):
                return 'that overlaps another physics object'
        if any(((rb['cx'] >= x0) & (rb['cx'] <= x1) & (rb['cy'] >= y0) & (rb['cy'] <= y1)).any() for rb in self.rbs):
            return 'that overlaps a spinning body'
        sl = (slice(x0, x1 + 1), slice(y0, y1 + 1))
        has_sh = any(x0 <= q['x'] <= x1 + 1 and y0 <= q['y'] <= y1 + 1 for q in self.shafts)
        if not (self.solid[sl].any() or has_sh):
            return 'nothing solid in the selection'
        for b in self.bodies:
            inx = not (b['x'] + b['w'] - 1 < x0 or b['x'] > x1 or b['y'] + b['h'] - 1 < y0 or b['y'] > y1)
            full = x0 <= b['x'] and b['x'] + b['w'] - 1 <= x1 and y0 <= b['y'] and b['y'] + b['h'] - 1 <= y1
            if inx and not full:
                return 'the selection cuts a block in half'
        # shrink the box to what is actually in it, so empty air below the wheels doesn't hold the car off the ground
        occ = self.solid[sl] | (self.kind[sl] > 0)
        xs, ys = np.nonzero(occ)
        lo_x, hi_x, lo_y, hi_y = (xs.min(), xs.max(), ys.min(), ys.max()) if len(xs) else (w, -1, h, -1)
        for q in self.shafts:
            if x0 <= q['x'] <= x1 + 1 and y0 <= q['y'] <= y1 + 1:
                lo_x, hi_x = min(lo_x, int(q['x']) - x0), max(hi_x, int(q['x']) - x0)
                lo_y, hi_y = min(lo_y, int(q['y']) - y0), max(hi_y, int(q['y']) - y0)
        x0, x1, y0, y1 = x0 + lo_x, x0 + hi_x, y0 + lo_y, y0 + hi_y
        w, h = x1 - x0 + 1, y1 - y0 + 1
        self.frames.append(dict(x0=int(x0), y0=int(y0), w=int(w), h=int(h), fx=0.0, fy=0.0, vx=0.0, vy=0.0))
        return None

    def attach_frame(self, x0, y0, x1, y1):
        # grow the physics object next to the selection so the new parts ride along with it
        x0, x1 = sorted((max(1, x0), min(self.W2 - 2, x1)))
        y0, y1 = sorted((max(1, y0), min(self.H2 - 2, y1)))
        near = [f for f in self.frames
                if not (x1 < f['x0'] - 1 or x0 > f['x0'] + f['w'] or y1 < f['y0'] - 1 or y0 > f['y0'] + f['h'])]
        if len(near) != 1:
            return 'select the new parts so they touch one physics object' if not near else 'that touches more than one physics object'
        f = near[0]
        nx0, ny0 = min(x0, f['x0']), min(y0, f['y0'])
        nx1, ny1 = max(x1, f['x0'] + f['w'] - 1), max(y1, f['y0'] + f['h'] - 1)
        # only grow to what is actually solid / a shaft, so empty air doesn't count
        sl = (slice(x0, x1 + 1), slice(y0, y1 + 1))
        occ = self.solid[sl] | (self.kind[sl] > 0)
        xs, ys = np.nonzero(occ)
        if len(xs):
            gx0, gx1, gy0, gy1 = x0 + xs.min(), x0 + xs.max(), y0 + ys.min(), y0 + ys.max()
        else:
            gx0, gx1, gy0, gy1 = f['x0'], f['x0'], f['y0'], f['y0']
        nx0, ny0 = min(gx0, f['x0']), min(gy0, f['y0'])
        nx1, ny1 = max(gx1, f['x0'] + f['w'] - 1), max(gy1, f['y0'] + f['h'] - 1)
        for o in self.frames:
            if o is not f and not (nx1 < o['x0'] or nx0 >= o['x0'] + o['w'] or ny1 < o['y0'] or ny0 >= o['y0'] + o['h']):
                return 'that would run into another physics object'
        if any(((rb['cx'] >= nx0) & (rb['cx'] <= nx1) & (rb['cy'] >= ny0) & (rb['cy'] <= ny1)).any() for rb in self.rbs):
            return 'that would run into a spinning body'
        for b in self.bodies:
            inx = not (b['x'] + b['w'] - 1 < nx0 or b['x'] > nx1 or b['y'] + b['h'] - 1 < ny0 or b['y'] > ny1)
            full = nx0 <= b['x'] and b['x'] + b['w'] - 1 <= nx1 and ny0 <= b['y'] and b['y'] + b['h'] - 1 <= ny1
            if inx and not full:
                return 'that cuts a block in half'
        f['x0'], f['y0'], f['w'], f['h'] = int(nx0), int(ny0), int(nx1 - nx0 + 1), int(ny1 - ny0 + 1)
        return None

    def release_frames(self, x0, y0, x1, y1):
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        gone = [f for f in self.frames
                if not (x1 < f['x0'] or x0 >= f['x0'] + f['w'] or y1 < f['y0'] or y0 >= f['y0'] + f['h'])]
        for f in gone:
            self.frames.remove(f)
        return len(gone)

    def in_frame(self, f, x, y):
        return f['x0'] <= x < f['x0'] + f['w'] and f['y0'] <= y < f['y0'] + f['h']

    def frame_shafts(self, f):
        return [sh for sh in self.shafts if self.in_frame(f, sh['x'], sh['y'])]

    def frame_mass(self, f):
        sl = (slice(f['x0'], f['x0'] + f['w']), slice(f['y0'], f['y0'] + f['h']))
        m = float(np.count_nonzero(self.solid[sl])) * G_BODY_DENSITY
        for sh in self.frame_shafts(f):
            m += G_SHAFT_MASS * math.pi * sh['R'] ** 2
        return max(m, 4.0)

    def frame_cogs(self, f):
        cm = np.zeros(self.kind.shape, bool)
        for sh in self.frame_shafts(f):
            if sh.get('teeth'):
                x0, y0, m = self.cog_cells(sh)
                cm[x0:x0 + m.shape[0], y0:y0 + m.shape[1]] |= m
        return cm

    def rim_points(self, sh, n=16, lower=False):
        Rw = sh['R'] + G_WHEEL_T
        out = []
        for k in range(n):
            a = 2 * math.pi * k / n
            if lower and math.sin(a) < 0.3:
                continue
            out.append((sh['x'] + Rw * math.cos(a), sh['y'] + Rw * math.sin(a)))
        return out

    def foreign_cell(self, f, cx, cy, own):
        # is this cell something the physics object can't pass through?
        if not (0 <= cx < self.W2 and 0 <= cy < self.H2):
            return True
        if self.in_frame(f, cx, cy):
            return False
        if self.ring[cx, cy] or self.kind[cx, cy] > 0:
            return True
        if (self.solid[cx, cy] or self.cogmask[cx, cy]) and not own[cx, cy]:
            return True
        return any(o is not f and self.in_frame(o, cx, cy) for o in self.frames)

    def frame_blocked(self, f, dx, dy, own=None):
        x0, y0, w, h = f['x0'], f['y0'], f['w'], f['h']
        for o in self.frames:
            if o is not f and not (x0 + dx + w <= o['x0'] or x0 + dx >= o['x0'] + o['w']
                                   or y0 + dy + h <= o['y0'] or y0 + dy >= o['y0'] + o['h']):
                return True
        if dx:
            sx = x0 + w if dx > 0 else x0 - 1
            sl = (slice(sx, sx + 1), slice(y0, y0 + h))
        else:
            sy = y0 + h if dy > 0 else y0 - 1
            sl = (slice(x0, x0 + w), slice(sy, sy + 1))
        if own is None:
            own = self.frame_cogs(f)
        edge = self.solid[sl] | (self.kind[sl] > 0) | self.ring[sl]
        if edge.any() and (edge & ~own[sl]).any():
            return True
        for sh in self.frame_shafts(f):
            if sh.get('wheel'):
                for px, py in self.rim_points(sh):
                    if self.foreign_cell(f, int(math.floor(px)) + dx, int(math.floor(py)) + dy, own):
                        return True
        return False

    def wheel_grounded(self, f, sh, own):
        for px, py in self.rim_points(sh, 16, True):
            if self.foreign_cell(f, int(math.floor(px)), int(math.floor(py)) + 1, own):
                return True
        return False

    def roll_region(self, f, dx, dy):
        # shift the whole box one cell: everything in it moves, the air in the way flows round to the other side
        x0, y0, w, h = f['x0'], f['y0'], f['w'], f['h']
        x1, y1 = x0 + w - 1, y0 + h - 1
        if dx:
            ex0, ex1, ey0, ey1 = (x0, x1 + 1, y0, y1) if dx > 0 else (x0 - 1, x1, y0, y1)
            ax, sh_ = 0, dx
        else:
            ex0, ex1, ey0, ey1 = (x0, x1, y0, y1 + 1) if dy > 0 else (x0, x1, y0 - 1, y1)
            ax, sh_ = 1, dy
        sl = (slice(ex0, ex1 + 1), slice(ey0, ey1 + 1))
        for arr in (self.T, self.kind, self.strength, self.valve_open, self.relief_open, self.liq, self.phi,
                    self.decay, self.scram, self.aux, self.link, self.spark_t, self.cogmask, self.mol, self.molT, self.cryT):
            arr[sl] = np.roll(arr[sl], sh_, axis=ax)
        ns = (slice(None),) + sl
        self.n[ns] = np.roll(self.n[ns], sh_, axis=ax + 1)
        if self.cry_on:
            self.cry[ns] = np.roll(self.cry[ns], sh_, axis=ax + 1)
        su = (slice(ex0, ex1), slice(ey0, ey1 + 1))
        sv = (slice(ex0, ex1 + 1), slice(ey0, ey1))
        self.u[su] = np.roll(self.u[su], sh_, axis=ax)
        self.v[sv] = np.roll(self.v[sv], sh_, axis=ax)
        # everything that lives in the box follows it
        for b in self.bodies:
            if self.in_frame(f, b['x'], b['y']) and self.in_frame(f, b['x'] + b['w'] - 1, b['y'] + b['h'] - 1):
                b['x'] += dx
                b['y'] += dy
        for q in self.shafts:
            if self.in_frame(f, q['x'], q['y']):
                q['x'] += dx
                q['y'] += dy
        moved = {}
        for key in [k for k in self.sensors if self.in_frame(f, *k)]:
            moved[key] = (key[0] + dx, key[1] + dy)
        if moved:
            old = dict(self.sensors)
            for k in moved:
                del self.sensors[k]
            for k, nk in moved.items():
                self.sensors[nk] = old[k]
            src = self.link.copy()
            for k, nk in moved.items():
                self.link[src == k[0] * self.H2 + k[1]] = nk[0] * self.H2 + nk[1]
        if self.glinks:
            gl = {}
            for k, v in self.glinks.items():
                nk = (k[0] + dx, k[1] + dy) if self.in_frame(f, *k) else k
                t = v['tgt']
                if t and self.in_frame(f, *t):
                    v['tgt'] = (t[0] + dx, t[1] + dy)
                gl[nk] = v
            self.glinks = gl
        if self.probes:
            self.probes = {((k[0] + dx, k[1] + dy) if self.in_frame(f, *k) else k): v for k, v in self.probes.items()}
        f['x0'] += dx
        f['y0'] += dy
        self.near_wall = None
        self.comp_cache = {}
        self.rebuild()

    def move_frames(self, p):
        for f in self.frames:
            x0, y0, w, h = f['x0'], f['y0'], f['w'], f['h']
            sl = (slice(x0 - 1, x0 + w + 1), slice(y0 - 1, y0 + h + 1))
            sol = self.solid[sl]
            pe = p[sl]
            gas = ~sol
            inner = sol[1:-1, 1:-1]
            fxp = float((inner * (pe[:-2, 1:-1] * gas[:-2, 1:-1] - pe[2:, 1:-1] * gas[2:, 1:-1])).sum())
            fyp = float((inner * (pe[1:-1, :-2] * gas[1:-1, :-2] - pe[1:-1, 2:] * gas[1:-1, 2:])).sum())
            m = self.frame_mass(f)
            if self.gravity:
                # sealed gas lighter than the air outside lifts the box
                if self.age % 8 == 0 or 'lift' not in f:
                    out = self.outside()
                    ins = (slice(x0, x0 + w), slice(y0, y0 + h))
                    seal = ~self.solid[ins] & ~out[ins]
                    rho = self.weigh(self.n[:, x0:x0 + w, y0:y0 + h], self.Mv) / 29
                    air = 0.0 if self.void else self.atm * float(self.Mv @ self.amb) / 29
                    f['lift'] = G_LIFT * float((air - rho)[seal].sum())
                f['vy'] -= f['lift'] / m
            vx_old = f['vx']
            f['vx'] = (f['vx'] + fxp * G_PUSH / m) * G_FRAME_DAMP
            f['vy'] = (f['vy'] + fyp * G_PUSH / m + (G_BODY_G if self.gravity else 0)) * G_FRAME_DAMP
            own = self.frame_cogs(f)
            wheels = [sh for sh in self.frame_shafts(f) if sh.get('wheel')]
            grounded = False
            if wheels:
                gr = [sh for sh in wheels if self.wheel_grounded(f, sh, own)]
                grounded = bool(gr)
                for sh in gr:
                    Rw = sh['R'] + G_WHEEL_T
                    I = self.shaft_inertia(sh)
                    slip = f['vx'] - sh['om'] * Rw
                    j = -slip / (1.0 / m + Rw * Rw / I)
                    jm = G_GRIP * m * G_BODY_G / len(gr)
                    j = max(-jm, min(jm, j))
                    f['vx'] += j / m
                    sh['om'] -= Rw * j / I
            f['vx'] = max(-0.9, min(0.9, f['vx']))
            f['vy'] = max(-0.9, min(0.9, f['vy']))
            self.slosh(f, f['vx'] - vx_old)
            for axis in (0, 1):
                vk, fk = ('vx', 'fx') if axis == 0 else ('vy', 'fy')
                v = f[vk]
                if v == 0:
                    continue
                d = 1 if v > 0 else -1
                ddx, ddy = (d, 0) if axis == 0 else (0, d)

                def bonk():
                    f[vk] = 0.0 if abs(f[vk]) < 0.02 else f[vk] * -0.2
                    if f[fk] * d > 0:
                        f[fk] = 0.0
                    if axis == 1 and d > 0 and not grounded:
                        f['vx'] *= 0.92         # sliding on the floor
                if self.frame_blocked(f, ddx, ddy, own):
                    bonk()
                    continue
                f[fk] += v
                while abs(f[fk]) >= 1:
                    if self.frame_blocked(f, ddx, ddy, own):
                        bonk()
                        break
                    self.roll_region(f, ddx, ddy)
                    f[fk] -= d
                    own = self.frame_cogs(f)

    def slosh(self, f, dv):
        # speeding up makes the water lag behind: push it toward the back wall
        if not self.gravity or abs(dv) < 0.002:
            return
        x0, y0, w, h = f['x0'], f['y0'], f['w'], f['h']
        sl = (slice(x0, x0 + w), slice(y0, y0 + h))
        L = self.liq[sl]
        if not L.any():
            return
        F = ~self.solid[sl]
        q = min(0.45, abs(dv) * 30)
        if dv > 0:      # accelerating right, water slides left
            amt = np.minimum(L[1:] * q, np.maximum(G_LIQ_CAP - L[:-1], 0)) * (F[1:] & F[:-1])
            L[1:] -= amt
            L[:-1] += amt
        else:
            amt = np.minimum(L[:-1] * q, np.maximum(G_LIQ_CAP - L[1:], 0)) * (F[1:] & F[:-1])
            L[:-1] -= amt
            L[1:] += amt

    def add_cog(self, x, y, R, tl, n):
        for sh in self.shafts:
            if math.hypot(sh['x'] - x, sh['y'] - y) < 1:
                return False
        cog = dict(x=x, y=y, R=max(3.0, R), th=0.0, om=0.0, teeth=max(4, int(n)), tl=max(1.0, tl), grace=200)
        phased = False
        for o in self.shafts:
            if o.get('teeth'):
                d = math.hypot(o['x'] - x, o['y'] - y)
                if o['R'] + cog['R'] - 0.5 < d < o['R'] + o['tl'] + cog['R'] + cog['tl'] - 0.2:
                    if not phased:
                        self.mesh_phase(o, cog)
                        phased = True
                    self.meshes.append(dict(a=o, b=cog, k=0.0))
        self.shafts.append(cog)
        for m in self.meshes:
            if m['b'] is cog or m['a'] is cog:
                m['k'] = m['a']['th'] * self.pitch(m['a']) + m['b']['th'] * self.pitch(m['b'])
        return True

    def hinge_pos(self, h):
        # (x, y, vx, vy, rx, ry), r = lever arm from the shaft centre (None on blocks)
        r = h['ref']
        if h['kind'] == 'body':
            return (r['x'] + r['fx'] + h['cx'] * r['w'], r['y'] + r['fy'] + h['cy'] * r['h'],
                    r['vx'], r['vy'], None, None)
        c, sn = math.cos(r['th']), math.sin(r['th'])
        rx = h['ox'] * c - h['oy'] * sn
        ry = h['ox'] * sn + h['oy'] * c
        return (r['x'] + rx, r['y'] + ry, -r['om'] * ry, r['om'] * rx, rx, ry)

    def add_shaft(self, x, y, R):
        for sh in self.shafts:
            if math.hypot(sh['x'] - x, sh['y'] - y) < 1:
                return False
        self.shafts.append(dict(x=x, y=y, R=max(3.0, R), th=0.0, om=0.0))
        return True

    def mirror_pts(self, x, y, sym):
        W2, H2 = self.W2, self.H2
        out = [(x, y)]
        if sym in (1, 3): out.append((W2 - x, y))
        if sym in (2, 3): out.append((x, H2 - y))
        if sym == 3: out.append((W2 - x, H2 - y))
        return out

    def add_hinge(self, fx, fy):
        # on a block: snaps to the middle of the closest side. on a shaft: 4 spots on the rim and 4 halfway in
        for b in self.bodies:
            if b['x'] <= fx < b['x'] + b['w'] and b['y'] <= fy < b['y'] + b['h']:
                d = {'l': fx - b['x'], 'r': b['x'] + b['w'] - fx, 't': fy - b['y'], 'b': b['y'] + b['h'] - fy}
                side = min(d, key=d.get)
                cx, cy = {'l': (0, 0.5), 'r': (1, 0.5), 't': (0.5, 0), 'b': (0.5, 1)}[side]
                for h in self.hinges:
                    if h['kind'] == 'body' and h['ref'] is b and h['cx'] == cx and h['cy'] == cy:
                        return 'that side already has a hinge'
                self.hinges.append(dict(kind='body', ref=b, ox=0.0, oy=0.0, cx=cx, cy=cy))
                return 'hinge on block'
        for sh in self.shafts:
            dx, dy = fx - sh['x'], fy - sh['y']
            dist = math.hypot(dx, dy)
            if dist <= sh['R']:
                # direction in the shaft's own frame, snapped to the nearest of 4
                ang = math.atan2(dy, dx) - sh['th']
                ang = round(ang / (math.pi / 2)) * (math.pi / 2)
                rad = sh['R'] if dist > sh['R'] * 0.75 else sh['R'] * 0.5
                ox, oy = rad * math.cos(ang), rad * math.sin(ang)
                for h in self.hinges:
                    if h['kind'] == 'shaft' and h['ref'] is sh and abs(h['ox'] - ox) < 1e-6 and abs(h['oy'] - oy) < 1e-6:
                        return 'that spot already has a hinge'
                self.hinges.append(dict(kind='shaft', ref=sh, ox=ox, oy=oy, cx=0, cy=0))
                return 'hinge on shaft rim' if rad == sh['R'] else 'hinge on shaft, halfway in'
        return 'put hinges on a block or inside a shaft'

    def near_hinge(self, fx, fy, reach=3.0):
        best, bd = None, reach
        for h in self.hinges:
            hx, hy = self.hinge_pos(h)[:2]
            d = math.hypot(hx - fx, hy - fy)
            if d < bd:
                best, bd = h, d
        return best

    def add_rod(self, ha, hb):
        if ha is hb:
            return False
        for r in self.rods:
            if (r['a'] is ha and r['b'] is hb) or (r['a'] is hb and r['b'] is ha):
                return False
        pa, pb = self.hinge_pos(ha), self.hinge_pos(hb)
        self.rods.append(dict(a=ha, b=hb, L=max(1.0, math.hypot(pa[0] - pb[0], pa[1] - pb[1]))))
        return True

    def prune_mech(self):
        live_b = {id(b) for b in self.bodies}
        live_s = {id(sh) for sh in self.shafts}
        self.hinges = [h for h in self.hinges
                       if id(h['ref']) in (live_b if h['kind'] == 'body' else live_s)]
        ids = {id(h) for h in self.hinges}
        self.rods = [r for r in self.rods if id(r['a']) in ids and id(r['b']) in ids]
        self.meshes = [m for m in self.meshes if id(m['a']) in live_s and id(m['b']) in live_s]
        self.chains = [m for m in self.chains if id(m['a']) in live_s and id(m['b']) in live_s]

    def erase_mech(self, mask):
        keep = []
        for sh in self.shafts:
            Ro = sh['R'] + sh.get('tl', 0)
            x0, x1 = int(sh['x'] - Ro) - 1, int(sh['x'] + Ro) + 2
            y0, y1 = int(sh['y'] - Ro) - 1, int(sh['y'] + Ro) + 2
            sub = mask[max(0, x0):max(0, x1), max(0, y0):max(0, y1)]
            hit = False
            if sub.any():
                xs, ys = np.nonzero(sub)
                hit = bool((((xs + max(0, x0) + 0.5 - sh['x']) ** 2 + (ys + max(0, y0) + 0.5 - sh['y']) ** 2) <= Ro ** 2).any())
            if not hit:
                keep.append(sh)
        self.shafts = keep
        self.hinges = [h for h in self.hinges
                       if not mask[min(self.W2 - 1, max(0, int(self.hinge_pos(h)[0]))),
                                   min(self.H2 - 1, max(0, int(self.hinge_pos(h)[1])))]
                       or (h['kind'] == 'shaft' and h['ref'] in keep and False)]
        self.prune_mech()
        self.update_cogs()      # a deleted cog stops being a solid shape

    def solve_rods(self):
        # velocity-level distance constraints (impulses), with a little push-back so errors don't pile up
        for _ in range(10):
            for m in self.chains:
                a, b = m['a'], m['b']
                ra, rb = self.cpitch(a), self.cpitch(b)
                Ia, Ib = self.shaft_inertia(a), self.shaft_inertia(b)
                err = a['th'] * ra - b['th'] * rb - m['k']
                lam = -(ra * a['om'] - rb * b['om'] + 0.1 * err) / (ra * ra / Ia + rb * rb / Ib)
                a['om'] += lam * ra / Ia
                b['om'] -= lam * rb / Ib
            for m in self.meshes:
                a, b = m['a'], m['b']
                ra, rb = self.pitch(a), self.pitch(b)
                Ia, Ib = self.shaft_inertia(a), self.shaft_inertia(b)
                err = a['th'] * ra + b['th'] * rb - m['k']
                lam = -(ra * a['om'] + rb * b['om'] + 0.1 * err) / (ra * ra / Ia + rb * rb / Ib)
                a['om'] += lam * ra / Ia
                b['om'] += lam * rb / Ib
            for r in self.rods:
                A, B = self.hinge_pos(r['a']), self.hinge_pos(r['b'])
                dx, dy = A[0] - B[0], A[1] - B[1]
                dist = math.hypot(dx, dy)
                if dist < 1e-6:
                    continue
                dx, dy = dx / dist, dy / dist
                vrel = (A[2] - B[2]) * dx + (A[3] - B[3]) * dy
                inv = []
                for h, P in ((r['a'], A), (r['b'], B)):
                    if h['kind'] == 'body':
                        b = h['ref']
                        m = b['w'] * b['h'] * G_BODY_DENSITY
                        ix = 0.0 if b.get('lx', 0) > 0 else 1.0 / m
                        iy = 0.0 if b.get('ly', 0) > 0 else 1.0 / m
                        inv.append(dx * dx * ix + dy * dy * iy)
                    else:
                        cr = P[4] * dy - P[5] * dx
                        inv.append(cr * cr / self.shaft_inertia(h['ref']))
                tot = inv[0] + inv[1]
                if tot < 1e-9:
                    continue
                lam = -(vrel + 0.5 * (dist - r['L'])) / tot
                for h, P, sgn in ((r['a'], A, 1), (r['b'], B, -1)):
                    if h['kind'] == 'body':
                        b = h['ref']
                        m = b['w'] * b['h'] * G_BODY_DENSITY
                        if b.get('lx', 0) <= 0:
                            b['vx'] += sgn * lam * dx / m
                        if b.get('ly', 0) <= 0:
                            b['vy'] += sgn * lam * dy / m
                    else:
                        cr = P[4] * dy - P[5] * dx
                        h['ref']['om'] += sgn * lam * cr / self.shaft_inertia(h['ref'])

    def move_bodies(self, p):
        for b in self.bodies:
            x, y, w, h = b['x'], b['y'], b['w'], b['h']
            mass = w * h * G_BODY_DENSITY
            # pressure on each side (gas cells only)
            def side(xs, ys):
                return float((p[xs, ys] * ~self.solid[xs, ys]).sum())
            fx = side(x - 1, slice(y, y + h)) - side(x + w, slice(y, y + h))
            fy = side(slice(x, x + w), y - 1) - side(slice(x, x + w), y + h)
            b['vx'] = (b['vx'] + fx * G_PUSH / mass) * 0.998
            b['vy'] = (b['vy'] + fy * G_PUSH / mass + (G_BODY_G if self.gravity else 0)) * 0.998
            if self.mag_f is not None and b.get('metal'):
                ax = G_MAG_BLOCK * float(self.mag_f[0][x - 1:x + w, y:y + h].mean())
                ay = G_MAG_BLOCK * float(self.mag_f[1][x:x + w, y - 1:y + h].mean())
                q = min(1.0, G_MAG_BMAX / (math.hypot(ax, ay) + 1e-9))
                b['vx'] += ax * q
                b['vy'] += ay * q
            b['vx'] = max(-0.9, min(0.9, b['vx']))
            b['vy'] = max(-0.9, min(0.9, b['vy']))
        if any(sh.get('teeth') for sh in self.shafts):
            self.cog_torque(p)
        if self.rods or self.meshes or self.chains:
            self.solve_rods()
            for b in self.bodies:
                b['vx'] = max(-0.9, min(0.9, b['vx']))
                b['vy'] = max(-0.9, min(0.9, b['vy']))
        for b in self.bodies:
            b['lx'] = max(0, b.get('lx', 0) - 1)
            b['ly'] = max(0, b.get('ly', 0) - 1)
            for axis in ('x', 'y'):
                vk, fk = 'v' + axis, 'f' + axis
                b[fk] += b[vk]
                while abs(b[fk]) >= 1:
                    d = 1 if b[fk] > 0 else -1
                    moved = self.try_move(b, d, 0) if axis == 'x' else self.try_move(b, 0, d)
                    if not moved:
                        b[vk] *= -0.25          # bonk
                        b[fk] = 0.0
                        b['l' + axis] = 3       # rods can't push a block into a wall
                        if axis == 'y':
                            b['vx'] *= 0.9      # friction on the floor
                        break
                    b[fk] -= d
        for sh in self.shafts:
            if self.starter and not sh.get('teeth') and sh['om'] < G_STARTER_MAX:
                sh['om'] = min(G_STARTER_MAX, sh['om'] + G_STARTER_T / self.shaft_inertia(sh))
            sh['th'] += sh['om']        # not wrapped, meshing cogs compare total turns
            sh['om'] *= G_SHAFT_DAMP
        if any(sh.get('teeth') for sh in self.shafts) or self.cogmask.any():
            self.update_cogs()

    # walls cracking
    def check_breaks(self, p):
        brk_full = (self.strength > 0) & self.solid
        if not brk_full.any():
            return
        # only look at the area around breakable walls
        xs, ys = np.nonzero(brk_full)
        x0, x1 = max(0, xs.min() - 8), min(self.W2, xs.max() + 9)
        y0, y1 = max(0, ys.min() - 8), min(self.H2, ys.max() + 9)
        box = (slice(x0, x1), slice(y0, y1))
        p = p[box]
        brk = brk_full[box]
        gas = ~self.solid[box]
        wall = (self.kind[box] > 0) & self.solid[box]
        load = np.zeros_like(p)
        for d, axis in ((1, 0), (-1, 0), (1, 1), (-1, 1)):
            pg = np.roll(p, d, axis)            # pressure on the near side
            g_ok = np.roll(gas, d, axis)
            # how thick the wall is going away from that gas (up to 6)
            t = np.ones_like(p)
            cont = wall.copy()
            pb = np.ones_like(p)
            found = np.zeros(p.shape, bool)
            for k in range(1, 7):
                nxt_wall = np.roll(wall, -k * d, axis)
                nxt_gas = np.roll(gas, -k * d, axis)
                hit = cont & ~nxt_wall & ~found
                pb = np.where(hit & nxt_gas, np.roll(p, -k * d, axis), pb)
                found |= hit
                cont = cont & nxt_wall
                t += cont
            l = np.where(g_ok & wall, (pg - pb) / t, 0)
            np.maximum(load, l, out=load)
        broken = np.zeros_like(brk_full)
        broken[box] = brk & (load > self.strength[box])
        broken &= ~self.ring
        if broken.any():
            xs, ys = np.nonzero(broken)
            self.burst_e += float(load[broken[box]].sum())
            self.burst_x = float(xs.mean())
            self.shards += int((self.kind[broken] == G_GLASS).sum())
            for x, y in zip(xs.tolist(), ys.tolist()):
                if len(self.debris) < 600:
                    col = G_SOLIDS[int(self.kind[x, y])][2]
                    uu = float(self.u[min(x, self.W2 - 2), y] if x < self.W2 - 1 else 0)
                    vv = float(self.v[x, min(y, self.H2 - 2)])
                    self.debris.append([x + 0.5, y + 0.5, uu * 2 + random.uniform(-0.3, 0.3),
                                        vv * 2 + random.uniform(-0.3, 0.3), 2.0, col])
            self.kind[broken] = 0
            self.strength[broken] = 0
            self.rebuild()

    def move_debris(self, steps, dt):
        alive = []
        for d in self.debris:
            d[0] += d[2] * steps
            d[1] += d[3] * steps
            d[3] += 0.002 * steps if self.gravity else 0
            d[2] *= 0.995 ** steps
            d[4] -= dt
            if d[4] > 0 and 0 <= d[0] < self.W2 and 0 <= d[1] < self.H2:
                alive.append(d)
        self.debris = alive

    # physics
    def shift(self, m, dx, dy):
        # m moved so that out[x, y] = m[x + dx, y + dy] (False off the edge)
        o = np.zeros_like(m)
        xs = slice(max(0, -dx), m.shape[0] - max(0, dx))
        xd = slice(max(0, dx), m.shape[0] - max(0, -dx))
        ys = slice(max(0, -dy), m.shape[1] - max(0, dy))
        yd = slice(max(0, dy), m.shape[1] - max(0, -dy))
        o[xs, ys] = m[xd, yd]
        return o

    def update_relief(self, p0):
        r = self.kind == G_RELIEF
        thr = np.array(G_PRES_LEVELS, np.float32)[np.clip(self.aux, 0, 4)]
        mx = np.zeros_like(p0)
        for dx, dy in G_DIRS:
            mx = np.maximum(mx, self.shift(p0, dx, dy))
        new = r & ((mx > thr) | (self.relief_open & (mx > 0.9 * thr)))
        if (new == self.relief_open).all():
            return
        closing = self.relief_open & ~new
        self.relief_open = new
        self.rebuild()
        if closing.any():
            xs, ys = np.nonzero(closing)
            for dx, dy in G_DIRS:
                nx, ny = xs + dx, ys + dy
                ok = ~self.solid[nx, ny]
                if ok.any():
                    self.merge_gas(xs[ok], ys[ok], nx[ok], ny[ok])
            self.n[:, closing] = 0
            self.T[closing] = 293

    def thermal(self):
        return G_THERM_C[self.kind] > 0

    def exchange(self, n, T):
        # exchanger walls / fuel / rods pass heat between whatever touches them, but no gas
        S = n.shape[0]
        ex = self.thermal()
        Cg = self.heat_cap(n) + G_LIQ_C * self.liq
        if self.cry_on:
            Cg = Cg + self.cryo_mix(n, T)
        Cc = np.where(ex, G_THERM_C[self.kind], Cg)
        part = ~self.solid | ex
        E = Cc * T
        fu = self.kind == G_URAN
        Kc = np.where(fu, 0.004, G_EXCH_K)       # bare fuel sheds heat into gas badly, but wet fuel (boiling contact) well
        wet = np.clip(self.liq, 0, 1)
        Kx = np.minimum(Kc[:-1], Kc[1:]) + 0.3 * np.maximum(wet[:-1], wet[1:]) * (fu[:-1] | fu[1:])
        Ky = np.minimum(Kc[:, :-1], Kc[:, 1:]) + 0.3 * np.maximum(wet[:, :-1], wet[:, 1:]) * (fu[:, :-1] | fu[:, 1:])
        dx_ = Kx * np.minimum(Cc[:-1], Cc[1:]) * (T[:-1] - T[1:]) * (part[:-1] & part[1:] & (ex[:-1] | ex[1:]))
        E[:-1] -= dx_
        E[1:] += dx_
        dy_ = Ky * np.minimum(Cc[:, :-1], Cc[:, 1:]) * (T[:, :-1] - T[:, 1:]) * (part[:, :-1] & part[:, 1:] & (ex[:, :-1] | ex[:, 1:]))
        E[:, :-1] -= dy_
        E[:, 1:] += dy_
        m = part & (Cc > 1e-5)
        T[m] = E[m] / Cc[m]

    def mol_step(self, n, T):
        # molten fuel: runs downhill, spreads out, keeps its decay heat, gives heat to gas and water, sets solid again when cold
        mol, mT = self.mol, self.molT
        free = ~self.solid & ~self.ring      # the edge of the world holds it like a floor
        mol[~free] = 0
        if not mol.any():
            return
        if self.gravity:
            xs = np.flatnonzero(mol.any(1))
            ys = np.flatnonzero(mol.any(0))
            x0, x1 = max(0, xs[0] - 2), min(mol.shape[0], xs[-1] + 3)
            y0, y1 = max(0, ys[0] - 2), min(mol.shape[1], ys[-1] + 3)
            L = mol[x0:x1, y0:y1]
            E = L * mT[x0:x1, y0:y1]
            F = free[x0:x1, y0:y1]
            ff = F[:, :-1] & F[:, 1:]
            fx = F[:-1] & F[1:]
            fd1 = F[:-1, :-1] & F[1:, 1:]
            fd2 = F[1:, :-1] & F[:-1, 1:]

            def flow(a, b, amt):
                fr = amt / np.maximum(L[a], 1e-9)
                dE = fr * E[a]
                E[a] -= dE
                E[b] += dE
                L[a] -= amt
                L[b] += amt
            D = (slice(None), slice(None, -1))
            U = (slice(None), slice(1, None))
            for it in range(2):
                flow(D, U, np.minimum(L[D], np.maximum(1.0 - L[U], 0)) * ff)
                stuck = ~F[:, 1:] | (L[:, 1:] >= 0.95)
                if it % 2 == 0:
                    a, b = (slice(None, -1), slice(None, -1)), (slice(1, None), slice(1, None))
                    ok = fd1 & stuck[:-1]
                else:
                    a, b = (slice(1, None), slice(None, -1)), (slice(None, -1), slice(1, None))
                    ok = fd2 & stuck[1:]
                flow(a, b, np.minimum(L[a], np.maximum(1.0 - L[b], 0)) * 0.25 * ok)
                sup = np.ones(L.shape, bool)
                sup[:, :-1] = ~F[:, 1:] | (L[:, 1:] >= 0.95)
                diff = L[:-1] - L[1:]
                ok = fx & (((diff > 0.5) & sup[:-1]) | ((diff < -0.5) & sup[1:]))
                fl = 0.25 * diff * ok
                lo_, hi_ = (slice(None, -1),), (slice(1, None),)
                flow(lo_, hi_, np.maximum(fl, 0))
                flow(hi_, lo_, np.maximum(-fl, 0))
            np.clip(L, 0, 1, out=L)
            mT[x0:x1, y0:y1] = np.where(L > 1e-4, E / np.maximum(L, 1e-4), 293)
        m = mol > 1e-4
        S = n.shape[0]
        Cg = self.heat_cap(n) + G_LIQ_C * self.liq
        Cm = G_MOL_C * mol
        mT[m] += self.mol_pw * 6.0 / G_MOL_C
        q = np.where(m, G_MOL_K * (mT - T) * Cg * Cm / (Cg + Cm + 1e-9), 0)
        T += q / np.maximum(Cg, 1e-3) * (Cg > 1e-3)
        mT -= np.where(m, q / np.maximum(Cm, 1e-3), 0)
        mT += np.where(m, (293 - mT) * G_MOL_COOL, 0)
        np.clip(mT, 20, 5000, out=mT)
        self.mol_pw *= 0.9997
        if self.mol_pw < 1e-4:
            self.mol_pw = 0.0
        # hot puddles melt whatever they touch
        hot = np.where(m, np.maximum(mT - G_MOL_BURN, 0) * mol, 0)
        if hot.any():
            nb = np.zeros_like(hot)
            nb[1:] += hot[:-1]
            nb[:-1] += hot[1:]
            nb[:, 1:] += hot[:, :-1]
            nb[:, :-1] += hot[:, 1:]
            tgt = self.solid & (self.kind > 0) & (self.kind != G_URAN) & ~self.ring
            res = np.ones(len(G_SOLIDS), np.float32)
            res[G_GLASS], res[G_STEEL] = 0.4, 1.5
            self.meltd += np.where(tgt, nb * 5e-5 / res[self.kind], 0)
            gone = tgt & (self.meltd >= 1.0)
            if gone.any():
                self.meltd[gone] = 0
                near = gone.copy()
                near[1:] |= gone[:-1]
                near[:-1] |= gone[1:]
                near[:, 1:] |= gone[:, :-1]
                near[:, :-1] |= gone[:, 1:]
                mT[near & m] -= 60.0        # melting walls costs the puddle heat
                self.erase(gone)
                free = ~self.solid
                if self.age - getattr(self, 'burn_t', -999) > 60:
                    self.news.append('molten fuel is burning through the wall!')
                self.burn_t = self.age
        fz = m & (mT < G_MOL_FREEZE) & free & ~self.ring
        if fz.any():
            # cold puddle sets solid, whole cells only, so no fuel appears or vanishes
            xs, ys = np.nonzero(fz)
            vals = mol[xs, ys]
            tot = float(vals.sum())
            k = int(tot + 1e-3)
            if k >= 1:
                order = np.argsort(-vals)
                pick = order[:k]
                fm = np.zeros_like(fz)
                fm[xs[pick], ys[pick]] = True
                rest = np.ones(len(xs), bool)
                rest[pick] = False
                left = max(tot - k, 0.0)
                keepT = mT[fm].copy()
                self.set_solid(fm, G_URAN)
                self.T[fm] = keepT
                mol[fm] = 0
                if rest.any():
                    rs = vals[rest].sum()
                    mol[xs[rest], ys[rest]] = vals[rest] * (left / rs if rs > 0 else 0)
        np.clip(T, 20, 5000, out=T)

    def reactor(self, n, T):
        # neutron flux diffuses through everything, water slows neutrons so fuel can catch them, control rods soak them up.
        # hot fuel catches fewer (doppler), fuel makes heat and keeps making some after shutdown (decay heat)
        R = G_REACT
        kind = self.kind
        fuel = kind == G_URAN
        rod = kind == G_CTRL
        phi = self.phi
        h = G_IDX['H2O']
        md = np.clip(self.liq, 0, 2) * 0.5 + np.clip(n[h], 0, 3) * 0.05
        md[self.solid] = 0
        mb = md.copy()
        mb[1:-1, 1:-1] = (md[1:-1, 1:-1] * 2 + md[:-2, 1:-1] + md[2:, 1:-1] + md[1:-1, :-2] + md[1:-1, 2:]) / 6
        mb = np.clip(mb, 0, 1)
        ins = np.where(self.scram, 1.0, self.aux * 0.25).astype(np.float32) * rod
        ab = R['LOSS'] + R['ABS_W'] * mb + R['ROD'] * ins
        ab = np.minimum(ab, 0.9)
        keff = R['K'] * (R['F0'] + (1 - R['F0']) * mb) / (1 + np.maximum(T - 293, 0) / R['DOPP'])
        gain = np.where(fuel, R['GAIN'] * (keff - 1), 0)
        src = np.where(fuel, R['SRC'], 0)
        for _ in range(2):
            lap = np.zeros_like(phi)
            lap[1:-1, 1:-1] = phi[:-2, 1:-1] + phi[2:, 1:-1] + phi[1:-1, :-2] + phi[1:-1, 2:] - 4 * phi[1:-1, 1:-1]
            phi += R['D'] * lap
            phi *= (1 - ab * 0.5)
            phi *= (1 + gain * 0.5)
            phi += src * 0.5
        phi[self.ring] = 0
        np.clip(phi, 0, R['PHI_MAX'], out=phi)
        if fuel.any():
            pw = np.where(fuel, R['POWER'] * phi, 0)
            self.decay += np.where(fuel, (R['DECAY_K'] * pw - self.decay) * R['DECAY_T'], 0)
            T += (pw + self.decay) / G_THERM_C[kind].clip(1)  * fuel
            melt = fuel & (T > R['MELT'])
            if melt.any():
                self.mol[melt] = 1.0            # the fuel runs as a hot puddle instead of vanishing
                self.molT[melt] = T[melt]
                self.mol_pw = max(self.mol_pw, float(self.decay[melt].mean()))
                kind[melt] = 0
                self.strength[melt] = 0
                self.aux[melt] = 0
                self.comp_cache = {}
                self.decay[melt] = 0
                self.rebuild()
                self.melted = getattr(self, 'melted', 0) + int(melt.sum())
                if self.age - getattr(self, 'melt_t', -999) > 40:
                    self.news.append('MELTDOWN, the fuel is melting!')
                self.melt_t = self.age

    def turbines(self, u, v, p):
        # blades turn a shaft they touch from the pressure across them, and a spinning shaft drags the gas along
        if not self.shafts:
            return
        kx, ky = np.nonzero(self.kind == G_TURB)
        if not len(kx):
            return
        rho = self.n.sum(0)
        dirs = self.aux[kx, ky].astype(int) & 3
        dxs = np.array([g[0] for g in G_DIRS])[dirs]
        dys = np.array([g[1] for g in G_DIRS])[dirs]
        pg = p[kx - dxs, ky - dys] - p[kx + dxs, ky + dys]          # upstream minus downstream
        taken = np.zeros(len(kx), bool)
        for sh in self.shafts:
            if sh.get('teeth'):
                continue
            R = sh['R']
            m = (np.hypot(kx + 0.5 - sh['x'], ky + 0.5 - sh['y']) <= R + 1.5) & ~taken
            if not m.any():
                continue
            taken |= m
            Reff = 0.7 * R
            I = self.shaft_inertia(sh)
            rr = np.minimum(rho[kx[m], ky[m]], 8.0)
            A = G_TURB_P * R * float(pg[m].sum())
            B = G_TURB_D * R * Reff * float(rr.sum())
            om2 = (sh['om'] + A / I) / (1 + B / I)
            sh['om'] = om2
            vt = om2 * Reff
            for d, (dx, dy) in enumerate(G_DIRS):
                mm = m & (dirs == d)
                if not mm.any():
                    continue
                x, y = kx[mm], ky[mm]
                if dx:
                    for fx in (x - 1, x):
                        u[fx, y] += G_TURB_COUPLE * (dx * vt - u[fx, y])
                else:
                    for fy in (y - 1, y):
                        v[x, fy] += G_TURB_COUPLE * (dy * vt - v[x, fy])

    def mist_now(self, k):
        # same as mist, from the flow the gpu came back with
        up, un, vp, vn = np.maximum(self.u, 0), np.minimum(self.u, 0), np.maximum(self.v, 0), np.minimum(self.v, 0)
        o = np.zeros_like(self.T)
        o[:-1] += up
        o[1:] -= un
        o[:, :-1] += vp
        o[:, 1:] -= vn
        q = np.minimum(1.0, 0.95 / (o + 1e-9))
        for _ in range(k):
            self.mist(up, un, vp, vn, q)

    def mist(self, up, un, vp, vn, s):
        # thin liquid (spray, fog) rides along with the gas, thick pools stay put
        liq = self.liq
        m = liq * np.clip(1 - liq / 1.5, 0, 1)
        fx = m[:-1] * up * s[:-1] + m[1:] * un * s[1:]
        fy = m[:, :-1] * vp * s[:, :-1] + m[:, 1:] * vn * s[:, 1:]
        liq[:-1] -= fx
        liq[1:] += fx
        liq[:, :-1] -= fy
        liq[:, 1:] += fy
        np.clip(liq, 0, G_LIQ_CAP, out=liq)

    def cryo_mix(self, n, T):
        # liquid and the gas in the same cell share their heat. returns the heat capacity of the liquid
        C = self.weigh(self.cry, self.cry_c)
        m = C > 1e-6
        cg = self.cvv @ n[:, m]
        T[m] = (cg * T[m] + C[m] * self.cryT[m]) / (cg + C[m])
        self.cryT[m] = T[m]
        return C

    def has_heavy(self, n):
        # gases that can turn liquid at room temperature when squeezed
        return any(i in self.active and n[i].max() > 1 for i in G_CRYO_IX if G_CRYO[G_SPECIES[i]][1] > 293)

    def cryo_step(self, n, T, k=1):
        # gases turn liquid below the boiling point for their pressure (clausius-clapeyron) and take a lot of heat to boil again
        cry = self.cry
        free = ~self.solid & ~self.ring if self.cry_on or T.min() < 280 or self.has_heavy(n) else None
        if free is None:
            return
        if self.cry_on:
            self.cry_on = bool(cry.any())
        if self.cry_on:
            cry[:, ~free] = 0
            Cl = self.cryo_mix(n, T)
        else:
            Cl = 0.0
        np.maximum(T, G_TMIN, out=T)
        Tlo = float(T.min())
        rate = 1 - (1 - G_PHASE) ** k
        C = Lt = None
        for g, (tb, tc, lat) in G_CRYO.items():
            i = G_IDX[g]
            if i not in self.active and not (self.cry_on and cry[i].any()):
                continue
            has = self.cry_on and bool(cry[i].any())
            if not has and (Tlo > tc or n[i].max() < math.exp(min(60, lat * (1 / tb - 1 / Tlo))) * 293 / Tlo):
                continue
            if C is None:
                C = self.heat_cap(n) + G_LIQ_C * self.liq + Cl
                Lt = cry.sum(0)
            # what the cell can hold as vapor. nothing condenses above the critical temperature
            sat = np.where(T < tc, np.exp(np.minimum(lat * (1 / tb - 1 / T), 60)) * 293 / T, 1e9) * (1 - 0.5 * np.minimum(Lt / G_CRYO_CAP, 1))
            ez = rate / (1 + lat * lat * np.minimum(sat, 1e3) / (T * T * np.maximum(C, 1e-5)))      # condensing warms, boiling cools
            cond = np.where(free & (n[i] > 0.02) & (n[i] > (1.0 if has else 1.1) * sat), (n[i] - sat) * ez, 0)
            cond = np.minimum(cond, np.maximum(G_CRYO_CAP - Lt, 0))
            evap = np.where(free & (cry[i] > 0), np.minimum(cry[i], np.maximum(sat - n[i], 0) * ez), 0)
            evap = np.minimum(evap, 0.4 * C * np.maximum(T - G_TMIN, 0) / lat)
            d = cond - evap
            if not d.any():
                continue
            n[i] -= d
            cry[i] += d
            Lt += d
            E = C * T + d * lat
            C += d * (self.cry_c[i] - self.cvv[i])
            m = (d != 0) & (C > 1e-5)
            T[m] = np.maximum(E[m] / C[m], G_TMIN)
            self.cryT[m] = T[m]
            self.active.add(i)
            self.cry_on = True
        if not self.cry_on:
            return
        cry[cry < 1e-3] = 0
        if self.gravity:
            self.cryo_pour(n, T, free, k)

    def cryo_pour(self, n, T, free, k):
        # same falling / spreading as water, but every gas (and the cold) moves along with its share
        Lt = self.cry.sum(0)
        xs, ys = np.flatnonzero(Lt.any(1)), np.flatnonzero(Lt.any(0))
        if not len(xs):
            return
        r_ = G_LIQ_ITERS * k + 1
        x0, x1 = max(0, xs[0] - r_), min(Lt.shape[0], xs[-1] + r_ + 1)
        y0, y1 = max(0, ys[0] - 1), min(Lt.shape[1], ys[-1] + r_ + 1)
        sp = [i for i in G_CRYO_IX if self.cry[i].any()]
        L, F = Lt[x0:x1, y0:y1], free[x0:x1, y0:y1]
        A = self.cry[sp, x0:x1, y0:y1]
        Q = np.concatenate([A, ((self.cry_c[sp] @ A.reshape(len(sp), -1)).reshape(L.shape) * self.cryT[x0:x1, y0:y1])[None]])
        p = n[:, x0:x1, y0:y1].sum(0) * T[x0:x1, y0:y1] / 293
        ice = (self.cry[G_IDX['CO2'], x0:x1, y0:y1] > 0.5 * L) & (p < G_CRYO_TRIPLE)
        cap = G_CRYO_CAP

        def pour(a, b, amt):
            f = amt / np.maximum(L[a], 1e-9)
            d = Q[(slice(None),) + a] * f
            Q[(slice(None),) + a] -= d
            Q[(slice(None),) + b] += d
            L[a] -= amt
            L[b] += amt
        al, up, dn, lf, rt = slice(None), slice(None, -1), slice(1, None), slice(None, -1), slice(1, None)
        for it in range(G_LIQ_ITERS * k):
            pour((al, up), (al, dn), np.minimum(L[al, up], np.maximum(cap - L[al, dn], 0)) * (F[al, up] & F[al, dn]))
            full = ~F[al, dn] | (L[al, dn] >= cap - 0.5)
            for sa, sb in (((lf, rt), (rt, lf)) if it % 2 == 0 else ((rt, lf), (lf, rt))):
                ok = F[sa, up] & F[sb, dn] & full[sa]
                pour((sa, up), (sb, dn), np.minimum(L[sa, up], np.maximum(cap - L[sb, dn], 0)) * 0.5 * ok)
            sup = np.ones(L.shape, bool)
            sup[al, up] = ~F[al, dn] | (L[al, dn] >= cap - 0.5)
            df = L[lf] - L[rt]
            ok = F[lf] & F[rt] & ~ice[lf] & ~ice[rt]
            a2 = np.where(ok & (df > 0) & sup[lf], 0.5 * df, 0)
            b2 = np.where(ok & (df < 0) & sup[rt], -0.5 * df, 0)
            pour((lf, al), (rt, al), a2)
            pour((rt, al), (lf, al), b2)
        np.maximum(Q, 0, out=Q)
        self.cry[sp, x0:x1, y0:y1] = Q[:-1]
        c = (self.cry_c[sp] @ Q[:-1].reshape(len(sp), -1)).reshape(L.shape)
        m = c > 1e-6
        self.cryT[x0:x1, y0:y1][m] = Q[-1][m] / c[m]

    def add_cryo(self, mask, gas, amount):
        i = G_IDX[gas]
        mask = mask & ~self.solid & ~self.ring
        add = np.minimum(amount, np.maximum(G_CRYO_CAP - self.cry.sum(0)[mask], 0))
        c = self.cry_c @ self.cry[:, mask]
        self.cryT[mask] = (c * self.cryT[mask] + add * self.cry_c[i] * G_CRYO[gas][0]) / np.maximum(c + add * self.cry_c[i], 1e-6)
        self.cry[i][mask] += add
        self.cry_on = True
        self.active.add(i)

    def liquid_step(self, n, T, k=1):
        liq = self.liq
        h = G_IDX['H2O']
        free = ~self.solid
        liq[~free] = 0
        liq[self.ring] = 0
        if not liq.any() and n[h].max() < 1e-4:
            return
        self.active.add(h)
        Tc = np.maximum(T, 1.0)
        nsat = np.exp(G_LAT * (1 / 373.0 - 1 / Tc)) * 293 / Tc          # steam the cell can hold at this temperature
        nh = n[h]
        rate = 1 - (1 - G_PHASE) ** k
        C = self.heat_cap(n) + G_LIQ_C * liq
        E = C * T
        cond = np.where(free, np.maximum(nh - nsat, 0) * rate, 0)
        cond = np.minimum(cond, G_LIQ_CAP - liq).clip(0)
        evap = np.where(free & (liq > 0), np.minimum(liq, np.maximum(nsat - nh, 0) * rate), 0)
        evap = np.minimum(evap, 0.5 * E / G_LAT)          # boiling can't cool the gas below half its heat
        d = cond - evap
        if d.any():
            n[h] -= d
            liq += d
            E += d * G_LAT
            C2 = self.heat_cap(n) + G_LIQ_C * liq
            m = (d != 0) & (C2 > 1e-5)
            T[m] = E[m] / C2[m]
            self.active.add(h)
        np.maximum(n[h], 0, out=n[h])
        if self.gravity and liq.any():
            # water gets several quick moves per sim step: fall, slide down diagonals, then level out sideways.
            # only the part of the grid that has water in it is touched
            xs = np.flatnonzero(liq.any(1))
            ys = np.flatnonzero(liq.any(0))
            rch = 1 + k * (G_LIQ_ITERS if k > 1 else 1)
            x0, x1 = max(0, xs[0] - rch), min(liq.shape[0], xs[-1] + rch + 1)
            y0, y1 = max(0, ys[0] - rch), min(liq.shape[1], ys[-1] + rch + 1)
            L = liq[x0:x1, y0:y1]
            F = free[x0:x1, y0:y1]
            ff = F[:, :-1] & F[:, 1:]
            fx = F[:-1] & F[1:]
            fd1 = F[:-1, :-1] & F[1:, 1:]       # down-right
            fd2 = F[1:, :-1] & F[:-1, 1:]       # down-left
            for it in range(G_LIQ_ITERS * k):
                amt = np.minimum(L[:, :-1], np.maximum(G_LIQ_CAP - L[:, 1:], 0)) * ff
                L[:, :-1] -= amt
                L[:, 1:] += amt
                stuck = ~F[:, 1:] | (L[:, 1:] >= G_LIQ_CAP - 0.05)
                for sx in ((1, -1) if it % 2 == 0 else (-1, 1)):
                    if sx == 1:
                        src, dst, ok = L[:-1, :-1], L[1:, 1:], fd1 & stuck[:-1]
                    else:
                        src, dst, ok = L[1:, :-1], L[:-1, 1:], fd2 & stuck[1:]
                    a2 = np.minimum(src, np.maximum(G_LIQ_CAP - dst, 0)) * 0.5 * ok
                    src -= a2
                    dst += a2
                sup = np.ones(L.shape, bool)
                sup[:, :-1] = ~F[:, 1:] | (L[:, 1:] >= G_LIQ_CAP - 0.05)
                diff = L[:-1] - L[1:]
                ok = fx & (((diff > 0) & sup[:-1]) | ((diff < 0) & sup[1:]))
                fl = 0.5 * diff * ok
                L[:-1] -= fl
                L[1:] += fl
        np.clip(liq, 0, G_LIQ_CAP, out=liq)
        liq[liq < 1e-4] = 0

    def fan(self, u, p):
        # wind tunnel: the left edge blows, the right edge only lets gas out
        w = self.fan_v
        lo = self.atm * (1.3 + self.mach ** 2)
        f = np.clip((2 * lo - p[1]) / lo, 0, 1)         # stalls when something in there pushes back hard
        u[0] = f * w + (1 - f) * np.minimum(u[0], 0)
        u[-1] = np.maximum(u[-1], 0)
        u[u > 0.3 * w] += (1 - G_DAMP) * w              # friction is against the wind, not against standing air

    def plasma_push(self, u, v, p, rho):
        # field on the plasma share of the gas. scaled by its pressure, so a good bottle holds it at any temperature
        fx, fy = self.mag_f
        q = self.n[G_IDX['PLASMA']] * self.T / 293
        for vel, f, a, b in ((u, fx, (slice(None, -1),), (slice(1, None),)),
                             (v, fy, (slice(None), slice(None, -1)), (slice(None), slice(1, None)))):
            k = np.minimum(G_K / (0.5 * (rho[a] + rho[b])), 0.25 / (np.maximum(p[a], p[b]) + 1e-3))
            vel += k * 0.5 * (q[a] + q[b]) * f

    def extra_push(self, u, v, p, rho, sol):
        if self.tunnel:
            self.fan(u, p)
        if self.mag_f is not None and G_IDX['PLASMA'] in self.active:
            self.plasma_push(u, v, p, rho)
        elif not self.tunnel:
            return
        u *= ~sol[:-1] & ~sol[1:]
        v *= ~sol[:, :-1] & ~sol[:, 1:]

    def flow_devices(self, u, v, p=None):
        # one-way valves only let flow go their way, pumps push it
        for kd, push in ((G_CHECK, False), (G_PUMP, True)):
            if kd not in self.has:
                continue
            for d, (dx, dy) in enumerate(G_DIRS):
                m = (self.kind == kd) & (self.aux == d)
                if not m.any():
                    continue
                xs, ys = np.nonzero(m)
                fp = np.ones(len(xs))
                if push and p is not None and G_PUMP_PMAX:
                    # a pump stalls against a very high pressure instead of packing gas in without limit
                    xd, yd = np.clip(xs + dx, 0, p.shape[0] - 1), np.clip(ys + dy, 0, p.shape[1] - 1)
                    pd = np.maximum(p[xd, yd], p[xs, ys])
                    fp = np.clip((G_PUMP_PMAX - pd) / (0.3 * G_PUMP_PMAX), 0, 1)
                if dx:
                    for fx in (xs - 1, xs):
                        ok = (fx >= 0) & (fx < u.shape[0])
                        a, b = fx[ok], ys[ok]
                        fq = fp[ok]
                        u[a, b] = np.maximum(u[a, b], G_PUMP_V * fq if push else 0) if dx > 0 \
                            else np.minimum(u[a, b], -G_PUMP_V * fq if push else 0)
                    ok = (ys >= 0) & (ys < v.shape[1])
                    v[xs[ok], ys[ok]] = 0
                    ok = ys >= 1
                    v[xs[ok], ys[ok] - 1] = 0
                else:
                    for fy in (ys - 1, ys):
                        ok = (fy >= 0) & (fy < v.shape[1])
                        a, b = xs[ok], fy[ok]
                        fq = fp[ok]
                        v[a, b] = np.maximum(v[a, b], G_PUMP_V * fq if push else 0) if dy > 0 \
                            else np.minimum(v[a, b], -G_PUMP_V * fq if push else 0)
                    ok = (xs >= 0) & (xs < u.shape[0])
                    u[xs[ok], ys[ok]] = 0
                    ok = xs >= 1
                    u[xs[ok] - 1, ys[ok]] = 0

    def devices(self, n, T, sol):
        S = n.shape[0]
        ntot = n.sum(0)
        p = ntot * T / 293
        if G_FILTER in self.has:
            f = self.kind == G_FILTER
            # whatever isn't the allowed gas is pushed back out to the neighbour with the highest pressure
            best = np.full(T.shape, -1.0, np.float32)
            pick = np.full(T.shape, -1, np.int8)
            for d, (dx, dy) in enumerate(G_DIRS):
                pk = np.where(self.shift(~sol & ~f, dx, dy), self.shift(p, dx, dy), -1.0)
                better = pk > best
                best = np.where(better, pk, best)
                pick = np.where(better, d, pick).astype(np.int8)
            for d, (dx, dy) in enumerate(G_DIRS):
                m = f & (pick == d)
                if not m.any():
                    continue
                xs, ys = np.nonzero(m)
                blocked = n[:, xs, ys].copy()
                blocked[self.aux[xs, ys].astype(int), np.arange(len(xs))] = 0
                n[:, xs, ys] -= blocked
                n[:, xs + dx, ys + dy] += blocked
        if G_HEATER in self.has or G_COOLER in self.has:
            src = (self.kind == G_HEATER) | (self.kind == G_COOLER)
            tv = np.where(self.kind == G_HEATER, np.array(G_HEAT_LEVELS, np.float32)[np.clip(self.aux, 0, 4)],
                          np.array(G_COOL_LEVELS, np.float32)[np.clip(self.aux, 0, 6)])
            acc = np.zeros(T.shape, np.float32)
            cnt = np.zeros(T.shape, np.float32)
            for dx, dy in G_DIRS:
                sm = self.shift(src, dx, dy)
                acc += np.where(sm, self.shift(tv, dx, dy), 0)
                cnt += sm
            m = (cnt > 0) & ~sol & (ntot > 1e-3)
            T[m] += 0.25 * (acc[m] / cnt[m] - T[m])
        if G_SOURCE in self.has:
            for sp in np.unique(self.aux[self.kind == G_SOURCE]).tolist():
                src = (self.kind == G_SOURCE) & (self.aux == sp)
                adj = np.zeros(T.shape, bool)
                for dx, dy in G_DIRS:
                    adj |= self.shift(src, dx, dy)
                adj &= ~sol
                add = adj & (p < 4)
                n[sp][add] += G_RATE
                if sp == G_IDX['PLASMA']:
                    T[add] = np.maximum(T[add], G_PL_T)
                self.active.add(sp)
        if G_VENT in self.has:
            src = self.kind == G_VENT
            adj = np.zeros(T.shape, bool)
            for dx, dy in G_DIRS:
                adj |= self.shift(src, dx, dy)
            adj &= ~sol
            n[:, adj] *= 0.85

    def active_spans(self, n, T, sol, idx):
        # which column ranges actually have something going on (None = just simulate everything)
        if not self.open or self.void or self.tunnel or self.mag_f is not None or self.cry_on or self.gpu or G_TURB in self.has or not G_CROP:
            return None
        W2 = self.W2
        if HAVE_NUMBA and G_NUMBA and NB_READY.is_set():
            col = np.zeros(W2, bool)
            amb = np.ascontiguousarray(self.amb_field[idx][:, 0, :], dtype=np.float32)
            k_active(n, np.ascontiguousarray(idx, dtype=np.int64), amb, T, sol, self.u, self.v, self.kind,
                     self.liq, self.mol, self.cogmask, self.spark_t, col)
        else:
            d = np.abs(n[idx] - self.amb_field[idx]).max(0) > 3e-3
            d &= ~sol
            col = d.any(1)
            col |= (np.abs(T - 293) * ~sol > 0.5).any(1)
            um = (np.abs(self.u) > 0.01).any(1)
            col[:-1] |= um
            col[1:] |= um
            col |= (np.abs(self.v) > 0.01).any(1)
            col |= ((self.kind > 3) | (self.liq > 0) | (self.mol > 0)).any(1)
            col |= self.cogmask.any(1)
            col |= self.spark_t.any(1)
        for f in self.frames:
            col[max(0, f['x0'] - 2):f['x0'] + f['w'] + 3] = True
        for b in self.bodies:
            col[max(0, int(b['x']) - 2):int(b['x'] + b['w']) + 3] = True
        for rb in self.rbs:
            col[max(0, int(rb['cx'].min()) - 3):int(rb['cx'].max()) + 4] = True
        for sh in self.shafts:
            col[max(0, int(sh['x'] - sh['R']) - 3):int(sh['x'] + sh['R']) + 4] = True
        for (x, y) in list(self.sensors) + list(self.glinks) + list(self.probes):
            col[max(0, x - 3):x + 4] = True
        xs = np.flatnonzero(col)
        if not len(xs):
            return []
        M = G_CROP_M
        spans = []
        lo = hi = xs[0]
        for x in xs[1:]:
            if x - hi > 2 * M:
                spans.append((lo, hi))
                lo = x
            hi = x
        spans.append((lo, hi))
        out = [(max(0, a - M), min(W2, b + M + 1)) for a, b in spans]
        if out[0][1] - out[0][0] >= W2 - 4 and len(out) == 1:
            return None
        return out

    def flow_core_nb(self, full, T, sol, idx):
        W, H = T.shape
        S = len(idx)
        key = (W, H, S)
        if getattr(self, '_nbk', None) != key:
            f = np.float32
            self._nbk = key
            self._nb = dict(p=np.empty((W, H), f), C=np.empty((W, H), f), rho=np.empty((W, H), f),
                            uo=np.empty((W - 1, H), f), vo=np.empty((W, H - 1), f), Eo=np.empty((W, H), f),
                            nn=np.empty((S, W, H), f), Tn=np.empty((W, H), f),
                            up=np.empty((W - 1, H), f), un=np.empty((W - 1, H), f),
                            vp=np.empty((W, H - 1), f), vn=np.empty((W, H - 1), f), s=np.empty((W, H), f),
                            nochk=np.zeros((W, H), bool))
        b = self._nb
        idx = np.ascontiguousarray(idx, dtype=np.int64)
        cvv = np.ascontiguousarray(self.cvv[idx], dtype=np.float32)
        Mv = np.ascontiguousarray(self.Mv[idx], dtype=np.float32)
        for _sub in range(G_SUB):
            u, v = self.u, self.v
            k_force(full, idx, cvv, Mv, T, sol, u, v, b['p'], b['C'], b['rho'], b['uo'], b['vo'],
                    bool(self.gravity), G_K, G_COLL, G_VISC, G_ADV, G_DAMP, G_BUOY)
            u[:] = b['uo']
            v[:] = b['vo']
            chk = (self.kind == G_CHECK) if G_CHECK in self.has else None
            if G_PUMP in self.has or chk is not None:
                self.flow_devices(u, v, b['p'])
                u *= ~sol[:-1] & ~sol[1:]
                v *= ~sol[:, :-1] & ~sol[:, 1:]
            self.extra_push(u, v, b['p'], b['rho'], sol)
            if G_TURB in self.has and _sub == 0:
                self.turbines(u, v, b['p'])
            exm = self.thermal() if self.has & set(G_THERM) else None
            exT = T[exm].copy() if exm is not None else None
            k_move(full, idx, cvv, T, sol, chk if chk is not None else b['nochk'], u, v, b['C'], b['Eo'], b['nn'], b['Tn'],
                   b['up'], b['un'], b['vp'], b['vn'], b['s'], G_UMAX, G_DIFF, G_HEAT, G_PDV)
            if self.liq.any():
                self.mist(b['up'], b['un'], b['vp'], b['vn'], b['s'])
            full[idx] = b['nn']
            T[:] = b['Tn']
            if exm is not None:
                T[exm] = exT

    def flow_core(self, full, T, sol, idx):
        if self.gpu and self.flow_on_gpu():
            exm = self.thermal() if self.has & set(G_THERM) else None
            exT = T[exm].copy() if exm is not None else None
            self.gpu.run(self, idx, 1, False)
            if exm is not None:
                T[exm] = exT
            if self.liq.any():
                self.mist_now(1)
            return
        if HAVE_NUMBA and G_NUMBA and NB_READY.is_set():
            return self.flow_core_nb(full, T, sol, idx)
        n = full
        for _sub in range(G_SUB):
            n = full[idx]
            cvv, Mv = self.cvv[idx], self.Mv[idx]
            S = n.shape[0]
            flat = n.reshape(S, -1)
            C = (cvv @ flat).reshape(T.shape)
            p = flat.sum(0).reshape(T.shape) * T / 293
            rho = (Mv @ flat).reshape(T.shape) / 29 + 0.02
            ox = ~sol[:-1] & ~sol[1:]
            oy = ~sol[:, :-1] & ~sol[:, 1:]
            u, v = self.u, self.v
            # pressure pushes the flow (capped so it can't overshoot into a checkerboard)
            ku = np.minimum(G_K / (0.5 * (rho[:-1] + rho[1:])), 0.25 / (np.maximum(p[:-1], p[1:]) + 1e-3))
            kv = np.minimum(G_K / (0.5 * (rho[:, :-1] + rho[:, 1:])), 0.25 / (np.maximum(p[:, :-1], p[:, 1:]) + 1e-3))
            if G_COLL:
                # fast flow barely feels pressure sideways, so jets keep their shape instead of ballooning at the exit
                ub = np.zeros_like(v)
                ub[1:-1] = 0.25 * (u[:-1, :-1] + u[1:, :-1] + u[:-1, 1:] + u[1:, 1:])
                vb = np.zeros_like(u)
                vb[:, 1:-1] = 0.25 * (v[:-1, :-1] + v[:-1, 1:] + v[1:, :-1] + v[1:, 1:])
                ku = ku / (1 + G_COLL * vb * vb / 0.08)
                kv = kv / (1 + G_COLL * ub * ub / 0.08)
            u += ku * (p[:-1] - p[1:])
            v += kv * (p[:, :-1] - p[:, 1:])
            if self.gravity:
                # buoyancy: gas lighter than air would be at that pressure floats, heavier sinks
                rf = 0.5 * (rho[:, :-1] + rho[:, 1:])
                pf = 0.5 * (p[:, :-1] + p[:, 1:])
                v += G_BUOY * np.clip((rf - 0.02 - pf) / rf, -3, 3) * (pf > 0.05)
            # viscosity keeps jets smooth
            uu, vv = u.copy(), v.copy()
            u[1:-1] += G_VISC * (uu[:-2] + uu[2:] - 2 * uu[1:-1])
            u[:, 1:-1] += G_VISC * (uu[:, :-2] + uu[:, 2:] - 2 * uu[:, 1:-1])
            v[1:-1] += G_VISC * (vv[:-2] + vv[2:] - 2 * vv[1:-1])
            v[:, 1:-1] += G_VISC * (vv[:, :-2] + vv[:, 2:] - 2 * vv[:, 1:-1])
            if G_ADV:
                uu, vv = u.copy(), v.copy()
                du = np.where(uu[1:-1] > 0, uu[1:-1] - uu[:-2], uu[2:] - uu[1:-1])
                u[1:-1] -= G_ADV * uu[1:-1] * du
                dv = np.where(vv[:, 1:-1] > 0, vv[:, 1:-1] - vv[:, :-2], vv[:, 2:] - vv[:, 1:-1])
                v[:, 1:-1] -= G_ADV * vv[:, 1:-1] * dv
                vbar = 0.25 * (vv[:-1, :-1] + vv[:-1, 1:] + vv[1:, :-1] + vv[1:, 1:])      # (W2-1, H2-2), v seen from the u faces
                duy = np.where(vbar > 0, uu[:, 1:-1] - uu[:, :-2], uu[:, 2:] - uu[:, 1:-1])
                u[:, 1:-1] -= G_ADV * vbar * duy
                ubar = 0.25 * (uu[:-1, :-1] + uu[1:, :-1] + uu[:-1, 1:] + uu[1:, 1:])      # (W2-2, H2-1)
                dvx = np.where(ubar > 0, vv[1:-1] - vv[:-2], vv[2:] - vv[1:-1])
                v[1:-1] -= G_ADV * ubar * dvx
            u *= G_DAMP * ox
            v *= G_DAMP * oy
            chk = (self.kind == G_CHECK) if G_CHECK in self.has else None
            if G_PUMP in self.has or chk is not None:
                self.flow_devices(u, v, p)
                u *= ox         # a pump or valve pushing at a wall must not push gas into it
                v *= oy
            self.extra_push(u, v, p, rho, sol)
            if G_TURB in self.has and _sub == 0:
                self.turbines(u, v, p)
            np.clip(u, -G_UMAX, G_UMAX, out=u)
            np.clip(v, -G_UMAX, G_UMAX, out=v)
            # never move more than 70% of a cell out in one step
            up, un = np.maximum(u, 0), np.minimum(u, 0)
            vp, vn = np.maximum(v, 0), np.minimum(v, 0)
            out = np.zeros_like(T)
            out[:-1] += up
            out[1:] -= un
            out[:, :-1] += vp
            out[:, 1:] -= vn
            s = np.minimum(1.0, 0.95 / (out + 1e-9))
            # flux = (what leaves the left cell) - (what leaves the right cell), upwind + mixing
            if chk is not None:
                dx = G_DIFF * (ox & ~(chk[:-1] | chk[1:]))      # no backwards leaking through one-way valves
                dy = G_DIFF * (oy & ~(chk[:, :-1] | chk[:, 1:]))
            else:
                dx = G_DIFF * ox
                dy = G_DIFF * oy
            al = up * s[:-1] + dx
            ar = un * s[1:] - dx
            bl = vp * s[:, :-1] + dy
            br = vn * s[:, 1:] - dy
            exm = self.thermal() if self.has & set(G_THERM) else None
            exT = T[exm].copy() if exm is not None else None
            E = C * T
            # squeezing gas heats it, letting it expand cools it (p dV work)
            ue = up * s[:-1] + un * s[1:]
            ve = vp * s[:, :-1] + vn * s[:, 1:]
            div = np.zeros_like(T)
            div[:-1] += ue
            div[1:] -= ue
            div[:, :-1] += ve
            div[:, 1:] -= ve
            E -= G_PDV * flat.sum(0).reshape(T.shape) * T * div
            np.maximum(E, 0, out=E)
            fx = n[:, :-1] * al + n[:, 1:] * ar
            fy = n[:, :, :-1] * bl + n[:, :, 1:] * br
            hx = G_HEAT * np.minimum(C[:-1], C[1:]) * ox
            hy = G_HEAT * np.minimum(C[:, :-1], C[:, 1:]) * oy
            ex = E[:-1] * al + E[1:] * ar + hx * (T[:-1] - T[1:])
            ey = E[:, :-1] * bl + E[:, 1:] * br + hy * (T[:, :-1] - T[:, 1:])
            n[:, :-1] -= fx
            n[:, 1:] += fx
            n[:, :, :-1] -= fy
            n[:, :, 1:] += fy
            if self.liq.any():
                self.mist(up, un, vp, vn, s)
            E[:-1] -= ex
            E[1:] += ex
            E[:, :-1] -= ey
            E[:, 1:] += ey
            np.maximum(n, 0, out=n)
            C = (cvv @ n.reshape(S, -1)).reshape(T.shape)
            T[:] = np.where(C > 1e-5, E / np.maximum(C, 1e-5), 293)
            if exm is not None:
                T[exm] = exT
            full[idx] = n

    def flow_on_gpu(self):
        return not (G_TURB in self.has or self.mag_f is not None or self.cry_on or G_IDX['PLASMA'] in self.active)

    def can_batch(self):
        # nothing in the scene needs a look after every single step
        return self.flow_on_gpu() and not (self.bodies or self.shafts or self.frames or self.rbs or self.sensors or self.mol.any()
                                           or self.has & {G_RELIEF, G_FILTER, G_MAGNET, *G_THERM} or self.cogmask.any())

    def step_batch(self, k):
        # k steps in one go on the gpu, then the slower stuff (cracking walls, water, probes) once
        n, T, sol = self.n, self.T, self.solid
        self.ring_walls(sol)
        n[:, sol] = 0
        if self.glinks:
            self.links_tick()
            sol = self.solid
        a0, self.age = self.age, self.age + k
        if self.age // 120 != a0 // 120:
            live = n.reshape(n.shape[0], -1).max(1) > 1e-7
            self.active = set(np.nonzero(live)[0].tolist()) | ({0, 1} if self.open else set())
        if G_SOURCE in self.has:
            self.active |= set(self.aux[self.kind == G_SOURCE].tolist())
        for f, (_, prods, _, _) in G_FUELS.items():
            if G_IDX[f] in self.active:
                self.active |= {G_IDX[q] for q in prods}
        self.last_spans = None
        self.gpu.run(self, np.array(sorted(self.active) or [0]), k)
        self.spark_t[:] = np.maximum(self.spark_t - k, 0)
        if self.probes:
            self.probe_tick(k)
        if (T > G_PL_ION).any() and n[G_IDX['H2']].max() > 1e-3:
            self.plasma_step(n, T)
        if self.liq.any():
            self.mist_now(k)
        self.liquid_step(n, T, k)
        self.cryo_step(n, T, k)
        n[:, sol] = 0
        if self.strength.any():
            self.check_breaks(n.sum(0) * T / 293)

    def step(self):
        n, T, sol = self.n, self.T, self.solid
        ring = self.ring
        self.ring_walls(sol)
        if self.tunnel:
            self.spin_fan()
            n[:, ring] = self.amb_ring
            T[ring] = 293
            # right edge: whatever arrives just keeps going, at the outside pressure unless it leaves supersonic
            q = n[:, -2].sum(0) * T[-2] / 293
            ok = (q > 1e-6) & ~sol[-2]
            sub = ok & (self.u[-2] < self.snd_speed())
            n[:, -1, ok] = n[:, -2, ok]
            n[:, -1, sub] *= self.atm / q[sub]
            T[-1, ok] = T[-2, ok]
            n[:, sol] = 0
        elif self.open:
            n[:, ring] = 0 if self.void else self.amb_ring
            T[ring] = 293
        else:
            n[:, ring] = 0
        if self.mag_dirty and (G_MAGNET in self.has or self.mag_f is not None):
            self.update_magnets()
        self.age += 1
        # blocks and cracking walls work on the whole grid before the gas moves
        if self.bodies or self.shafts or self.frames or self.rbs or self.cogmask.any() or self.sensors or G_RELIEF in self.has \
                or (self.age % 4 == 0 and self.strength.any()):
            p0 = n.sum(0) * T / 293
            if self.bodies or self.shafts:
                self.move_bodies(p0)
            if self.frames:
                self.move_frames(p0)
            if self.rbs or self.cogmask.any():
                self.move_rbodies(p0)
            if self.sensors:
                self.sense(p0)
            if self.age % 4 == 0:
                self.check_breaks(p0)    # walls crack when the pressure across them is too much
            if G_RELIEF in self.has:
                self.update_relief(p0)
            sol = self.solid
            n[:, sol] = 0
        if self.glinks:
            self.links_tick()
        # only push around the gases that actually exist right now (much faster)
        if self.age % 120 == 0:
            live = n.reshape(n.shape[0], -1).max(1) > 1e-7
            self.active = set(np.nonzero(live)[0].tolist()) | ({0, 1} if self.open else set())
        idx = np.array(sorted(self.active) or [0])
        spans = self.active_spans(n, T, sol, idx)
        self.last_spans = spans
        if spans is None:
            self.flow_core(n, T, sol, idx)
        else:
            keep = (self.n, self.T, self.solid, self.kind, self.aux, self.liq, self.u, self.v)
            for (c0, c1) in spans:
                self.n, self.T, self.solid = keep[0][:, c0:c1], keep[1][c0:c1], keep[2][c0:c1]
                self.kind, self.aux, self.liq = keep[3][c0:c1], keep[4][c0:c1], keep[5][c0:c1]
                self.u, self.v = keep[6][c0:c1 - 1], keep[7][c0:c1]
                self.flow_core(self.n, self.T, self.solid, idx)
            self.n, self.T, self.solid, self.kind, self.aux, self.liq, self.u, self.v = keep
        n = self.n
        S = n.shape[0]
        if self.has & {G_FILTER, G_HEATER, G_COOLER, G_SOURCE, G_VENT}:
            self.devices(n, T, sol)
        if G_URAN in self.has:
            self.reactor(n, T)
        if self.mol.any():
            self.mol_step(n, T)
        if self.has & set(G_THERM):
            self.exchange(n, T)
            if self.cry_on:
                m = self.cry.sum(0) > 0
                self.cryT[m] = T[m]
        if self.probes:
            self.probe_tick()
        # sparks from igniters
        if self.spark_t.any():
            sm = (self.spark_t > 0) & ~sol
            T[sm] = np.maximum(T[sm], 1900)
            self.spark_t[self.spark_t > 0] -= 1
        # burning: reaction speed climbs steeply with temperature (arrhenius)
        if (T > 650).any() or n[G_IDX['C12H26']].max() > 1e-5:
            o2 = G_IDX['O2']
            for f, (nu, prods, dh, ta) in G_FUELS.items():
                fi = G_IDX[f]
                Te = T
                if f in G_COMP:
                    Te = T * np.clip(n.sum(0), 1, 60) ** G_COMP[f]
                m = (Te > 650) & (n[fi] > 1e-5) & (n[o2] > 1e-5)
                if not m.any():
                    continue
                k = np.minimum(G_BURN, G_BURN_A[f] * np.exp(-ta / np.maximum(Te, 1)))
                b = np.where(m, k * np.minimum(n[fi], n[o2] / nu), 0)
                self.burn_e += float(b.sum()) * dh * G_EFF
                e = self.heat_cap(n) * T + b * dh * G_EFF
                n[fi] -= b
                n[o2] -= nu * b
                for pr, kk in prods.items():
                    n[G_IDX[pr]] += kk * b
                    self.active.add(G_IDX[pr])
                C = self.heat_cap(n)
                T[:] = np.where(C > 1e-5, e / np.maximum(C, 1e-5), 293)
        if G_IDX['PLASMA'] in self.active or ((T > G_PL_ION).any() and n[G_IDX['H2']].max() > 1e-3):
            self.plasma_step(n, T)
        self.liquid_step(n, T)
        self.cryo_step(n, T)
        T += (293 - T) * G_COOL
        self.walls_near()
        T[self.near_wall] += (293 - T[self.near_wall]) * G_WALLCOOL
        np.clip(T, G_TMIN, np.where(n[G_IDX['PLASMA']] > 1e-3, G_PL_MAX, 5000) if G_IDX['PLASMA'] in self.active else 5000, out=T)
        n[:, sol] = 0
        if self.has & set(G_THERM):
            keep = sol & self.thermal()
            exT2 = T[keep].copy()
            T[sol] = 293
            T[keep] = exT2
        else:
            T[sol] = 293

    def plasma_step(self, n, T):
        # hot hydrogen <-> plasma, and plasma fusing to helium once it is hot and dense enough
        self.active |= {G_IDX['PLASMA'], G_IDX['H2'], G_IDX['He']}
        pl, h2, o2 = n[G_IDX['PLASMA']], n[G_IDX['H2']], n[G_IDX['O2']]
        C = np.maximum(self.heat_cap(n), 1e-5)
        E = C * T
        up = np.where((T > G_PL_ION) & (o2 < 0.05 * h2), np.minimum(0.1 * h2, C * (T - G_PL_ION) / (2 * G_PL_LAT)), 0)
        dn = np.where(T < G_PL_REC, 0.05 * pl, 0)
        d = up - dn
        E -= d * G_PL_LAT
        pl += d
        h2 -= d
        F = G_FUS
        hot = (T > 6000) & (pl > 1e-3)
        if hot.any():
            b = np.where(hot, np.minimum(F['K'] * pl * pl * np.minimum(np.exp(6 - 6 * F['TA'] / np.maximum(T, 1)), 2), 0.2 * pl), 0)
            pl -= 2 * b
            n[G_IDX['He']] += b
            e = b * F['HEAT']
            E += e
            self.fus_e += float(e.sum())
        C = self.heat_cap(n)
        T[:] = np.where(C > 1e-5, E / np.maximum(C, 1e-5), T)
        fr = pl / np.maximum(n.sum(0), 1e-6)
        loss = G_PL_RAD * fr
        if self.near_wall is not None:
            loss = loss + G_PL_QUENCH * fr * self.near_wall
        T += (293 - T) * loss

    def render(self, view=0):
        # pressure: dark = thin, normal = gas color, high = red. hot = flame glow
        n = self.n[:, 1:-1, 1:-1]
        T = self.T[1:-1, 1:-1]
        ntot = n.sum(0)
        p = ntot * T / 293
        frac = n / np.maximum(ntot, 1e-6)
        col = np.tensordot(frac, np.array(G_COLOR, np.float32), axes=(0, 0))
        col *= (0.2 + 0.8 * np.clip(p, 0, 1) ** 0.6)[..., None]
        red = np.clip((p - 1.15) / 5, 0, 1)[..., None]
        col = col * (1 - red) + np.array([235, 40, 30], np.float32) * red
        heat = np.clip((T - 500) / 1500, 0, 1)[..., None]
        hot = np.clip((T - 1500) / 1500, 0, 1)[..., None]
        flame = np.array([255, 120, 20], np.float32) * (1 - hot) + np.array([255, 235, 170], np.float32) * hot
        col = col * (1 - heat) + flame * heat
        if G_IDX['PLASMA'] in self.active:
            pf = np.clip(frac[G_IDX['PLASMA']] * 1.5, 0, 1)[..., None]
            th = np.clip((T - 3000) / 12000, 0, 1)[..., None]
            glow = np.array([150, 40, 235], np.float32) * (1 - th) + np.array([255, 215, 255], np.float32) * th
            col = col * (1 - pf) + glow * (0.35 + 0.65 * np.clip(p / 8, 0, 1) ** 0.5)[..., None] * pf
        col[ntot < 1e-3] = (5, 5, 6)
        wl = np.clip(self.liq[1:-1, 1:-1] / 1.5, 0, 0.9)[..., None]
        col = col * (1 - wl) + np.array([45, 115, 225], np.float32) * wl
        if self.cry_on:
            cr = self.cry[:, 1:-1, 1:-1]
            lt = cr.sum(0)
            fog = np.clip((230 - T) / 200, 0, 0.45)[..., None] * (ntot > 0.3)[..., None]
            col = col * (1 - fog) + np.array([205, 220, 240], np.float32) * fog
            cc = np.tensordot(cr / np.maximum(lt, 1e-6), G_LIQ_COL, axes=(0, 0))
            wl = np.clip(lt / 6, 0, 0.92)[..., None]
            col = col * (1 - wl) + cc * wl
        if self.mol.any():
            ml = np.clip(self.mol[1:-1, 1:-1] * 1.5, 0, 1)[..., None]
            gl = np.clip((self.molT[1:-1, 1:-1] - 900) / 1800, 0, 1)[..., None]
            hotc = np.array([255, 120, 30], np.float32) * (1 - gl) + np.array([255, 240, 190], np.float32) * gl
            col = col * (1 - ml) + hotc * ml
        kind = self.kind[1:-1, 1:-1]
        for i in range(1, len(G_SOLIDS)):
            col[kind == i] = G_SOLIDS[i][2]
        aux = self.aux[1:-1, 1:-1]
        gx = np.arange(kind.shape[0])[:, None]
        gy = np.arange(kind.shape[1])[None, :]
        for kd in (G_CHECK, G_PUMP, G_TURB):
            if kd in self.has:
                for d, (dx, dy) in enumerate(G_DIRS):
                    m = (kind == kd) & (aux == d) & (((gx * dx + gy * dy) % 3) == 0)
                    col[m] = np.minimum(255, col[m] * 1.5 + 30)
        if G_FILTER in self.has or G_SOURCE in self.has:
            gc = np.array(G_COLOR, np.float32)
            for kd in (G_FILTER, G_SOURCE):
                m = kind == kd
                if m.any():
                    col[m] = np.minimum(255, gc[aux[m].astype(int)] * 1.6 + 40)
        if G_HEATER in self.has or G_COOLER in self.has:
            for kd, base in ((G_HEATER, (255, 70, 20)), (G_COOLER, (30, 140, 255))):
                m = kind == kd
                if m.any():
                    col[m] = np.array(base, np.float32) * (0.45 + (0.14 if kd == G_HEATER else 0.09) * np.clip(aux[m], 0, 6))[:, None]
        col[self.valve_open[1:-1, 1:-1]] = G_VALVE_OPEN
        if G_MAGNET in self.has:
            m = kind == G_MAGNET
            c = np.where((aux[m] & 2)[:, None] > 0, np.array([70, 110, 220], np.float32), np.array([205, 60, 70], np.float32))
            on = self.mag_src[1:-1, 1:-1][m] != 0 if self.mag_src is not None else np.zeros(len(c), bool)
            col[m] = np.where(on[:, None], np.minimum(255, c * 1.25 + 45), c * 0.6)
        col[self.relief_open[1:-1, 1:-1]] = (240, 170, 210)
        if self.has & set(G_THERM):
            m = kind == G_EXCH
            tt = np.clip((self.T[1:-1, 1:-1][m] - 293) / 600, -1, 1)[:, None]
            base = np.array(G_SOLIDS[G_EXCH][2], np.float32)
            col[m] = np.where(tt > 0, base * (1 - tt) + np.array([255, 90, 40], np.float32) * tt,
                              base * (1 + tt) + np.array([40, 120, 255], np.float32) * -tt)
        if G_URAN in self.has:
            ph = np.clip(self.phi[1:-1, 1:-1] * 0.35, 0, 1)
            Ti = self.T[1:-1, 1:-1]
            lw = np.clip(self.liq[1:-1, 1:-1] / 1.0, 0, 1)
            col += np.array([20, 70, 255], np.float32) * (ph * lw * 0.9)[..., None]       # cherenkov glow in water
            m = kind == G_URAN
            if m.any():
                base = np.array(G_SOLIDS[G_URAN][2], np.float32)
                g = np.clip((Ti[m] - 600) / 1800, 0, 1)[:, None]
                glow = np.array([255, 150, 40], np.float32) * (1 - g) + np.array([255, 245, 200], np.float32) * g
                k = np.clip(ph[m] * 0.6 + g[:, 0], 0, 1)[:, None]
                col[m] = base * (1 - k) + glow * k + 25
        if G_CTRL in self.has:
            m = kind == G_CTRL
            if m.any():
                lv = np.where(self.scram[1:-1, 1:-1], 4, aux).astype(np.float32)[m]
                col[m] = np.array([200, 200, 90], np.float32) * (0.2 + 0.18 * lv)[:, None] * 0.6 + np.array([40, 42, 55], np.float32)
                hot = np.clip((self.T[1:-1, 1:-1][m] - 600) / 1500, 0, 1)[:, None]
                col[m] = col[m] * (1 - hot) + np.array([255, 120, 40], np.float32) * hot
        col[self.cogmask[1:-1, 1:-1]] = (70, 78, 100)      # cog body, the drawn outline goes on top
        for rb in self.rbs:
            col[rb['cx'] - 1, rb['cy'] - 1] = rb['col'][rb['ci']]
        for (x, y), sn in self.sensors.items():
            c = G_SENSOR_COLOR[sn['type']]
            col[x - 1, y - 1] = tuple(min(255, v + 90) for v in c) if sn['on'] else c
        for b in self.bodies:
            x, y, w, h = b['x'] - 1, b['y'] - 1, b['w'], b['h']
            col[x:x + w, y:y + h] = G_METAL_EDGE if b.get('metal') else G_BLOCK_EDGE
            if w > 2 and h > 2:
                col[x + 1:x + w - 1, y + 1:y + h - 1] = G_METAL_COLOR if b.get('metal') else G_BLOCK_COLOR
        if view:
            gm = ~self.solid[1:-1, 1:-1] & (kind == 0) & ~self.cogmask[1:-1, 1:-1]
            if view == 1:
                v = np.clip((np.log2(np.maximum(p, 1e-3)) + 3) / 9, 0, 1)         # 0.125 atm .. 64 atm
                col = np.where(gm[..., None], ramp(v, G_RAMP_P), col)
            elif view == 2:
                v = np.clip((T - 200) / 4800, 0, 1) ** 0.7
                col = np.where(gm[..., None], ramp(v, G_RAMP_T), col)
            else:
                uu, vv = self.u, self.v
                uc = 0.5 * (uu[:-1] + uu[1:])[:, 1:-1]
                vc = 0.5 * (vv[:, :-1] + vv[:, 1:])[1:-1]
                v = np.clip(np.hypot(uc, vc) / G_UMAX, 0, 1) ** 0.6
                col = np.where(gm[..., None], ramp(v, G_RAMP_S), col)
            col[gm & (ntot < 1e-3)] = (5, 5, 6)
        return np.clip(col, 0, 255).astype(np.uint8)

    def info(self, cx, cy):
        x, y = cx + 1, cy + 1
        if self.kind[x, y]:
            name, st, _ = G_SOLIDS[int(self.kind[x, y])]
            if self.kind[x, y] == G_SENSOR:
                sn = self.sensors.get((x, y))
                if sn:
                    st_ = 'ON' if sn['on'] else 'off'
                    if sn['type'] == 'timer':
                        per = G_TIMER_PERIODS[sn['level']]
                        return f"timer, on {int(per * G_TIMER_DUTY[sn['dir'] % 4])} of every {per} steps, {st_} (click = period, ctrl+click = on time)"
                    if sn['type'] == 'hinge':
                        return f"hinge sensor, looks {G_DIR_NAMES[sn['dir']]} {G_SENSE_RANGE} cells, {st_}"
                    if sn['type'] == 'block':
                        return f"block sensor, looks {G_DIR_NAMES[sn['dir']]} {G_SENSE_RANGE} cells, {st_}"
                    if sn['type'] == 'temp':
                        return f"temp sensor, on above {G_TEMP_LEVELS[sn['level']]}C, {st_}"
                    return f"pressure sensor, on above {G_PRES_LEVELS[sn['level']]} atm, {st_}"
            if self.kind[x, y] >= G_FILTER:
                return self.describe(x, y)
            linked = '  (linked to a sensor)' if self.link[x, y] >= 0 else ''
            if self.kind[x, y] == G_VALVE:
                return 'valve ' + ('open' if self.valve_open[x, y] else
                                   'closed' + (linked or ', hold p to open'))
            if self.kind[x, y] == G_IGNITER:
                return 'igniter' + (linked.strip() and ' ' + linked.strip() or ', e to spark')
            return name.lower() + (f'  holds {st:.0f} atm/cell' if st else '  unbreakable')
        if self.cogmask[x, y]:
            return 'cog'
        if self.solid[x, y]:
            return 'metal block' if any(b.get('metal') and b['x'] <= x < b['x'] + b['w'] and b['y'] <= y < b['y'] + b['h']
                                        for b in self.bodies) else 'block'
        n = self.n[:, x, y]
        tot = float(n.sum())
        wtxt = f'water {float(self.liq[x, y]):.1f}  ' if self.liq[x, y] > 0.05 else ''
        if self.cry_on and self.cry[:, x, y].sum() > 0.2:
            for i in np.argsort(-self.cry[:, x, y])[:2].tolist():
                q = float(self.cry[i, x, y])
                if q > 0.2:
                    wtxt += ('dry ice' if G_SPECIES[i] == 'CO2' and tot * float(self.T[x, y]) / 293 < G_CRYO_TRIPLE
                             else 'liquid ' + G_NICE[G_SPECIES[i]]) + f' {q:.0f}  '
        if self.mol[x, y] > 0.05:
            wtxt += f'molten fuel {float(self.molT[x, y]) - 273:.0f}C  '
        if tot < 1e-3:
            return wtxt + (f'{float(self.cryT[x, y]) - 273:.0f}C  ' if wtxt and self.cry_on else '') + 'vacuum'
        p = tot * float(self.T[x, y]) / 293
        parts = sorted(((float(a) / tot, G_NICE[s]) for s, a in zip(G_SPECIES, n)), reverse=True)
        mix = ' '.join(f'{name} {f * 100:.0f}%' for f, name in parts[:3] if f > 0.03)
        T = float(self.T[x, y])
        if float(n[G_IDX['PLASMA']]) > 0.3 * tot:
            return wtxt + f'{p:.2f} atm  {T / 100:.0f} million C  {mix}'
        return wtxt + (f'{p:.2f}' if p >= 0.1 else f'{p:.4f}') + f' atm  {T - 273:.0f}C  {mix}'

    def save(self, path):
        tmp = path + '.tmp'
        bodies = np.array([[b['x'], b['y'], b['w'], b['h'], b['vx'], b['vy']] for b in self.bodies],
                          np.float32).reshape(-1, 6)
        with open(tmp, 'wb') as f:
            sens = np.array([[x, y, G_SENSOR_KINDS.index(v['type']), v['dir'], v['level']]
                             for (x, y), v in self.sensors.items()], np.int32).reshape(-1, 5)
            np.savez_compressed(f, n=self.n, T=self.T, kind=self.kind, strength=self.strength,
                                made_by=np.array(BRAND), bodies=bodies, open=np.array(self.open), void=np.array(self.void),
                                tunnel=np.array(self.tunnel), atm=np.array(self.atm), mach=np.array(self.mach),
                                metal=np.array([bool(b.get('metal')) for b in self.bodies], bool),
                                probes=np.array(list(self.probes), np.int32).reshape(-1, 2), gravity=np.array(self.gravity),
                                sensors=sens, link=self.link, aux=self.aux, liq=self.liq, phi=self.phi, decay=self.decay, mol=self.mol, molT=self.molT,
                                cry=self.cry[G_CRYO_IX if self.cry_on else []], cryT=self.cryT,
                                shafts=np.array([[q['x'], q['y'], q['R'], q['th'], q['om'], q.get('teeth', 0), q.get('tl', 0),
                                                  int(bool(q.get('wheel')))]
                                                 for q in self.shafts], np.float64).reshape(-1, 8),
                                chains=np.array([[self.shafts.index(m['a']), self.shafts.index(m['b']), m['k']]
                                                 for m in self.chains if m['a'] in self.shafts and m['b'] in self.shafts],
                                                np.float64).reshape(-1, 3),
                                wx=np.array(self.wx),
                                frames=np.array([[f['x0'], f['y0'], f['w'], f['h'], f['fx'], f['fy'], f['vx'], f['vy']]
                                                 for f in self.frames], np.float64).reshape(-1, 8),
                                rb_meta=np.array([[rb['x'], rb['y'], rb['th'], rb['vx'], rb['vy'], rb['om'], rb['cmx'], rb['cmy'], rb['gw'], rb['gh']]
                                                  for rb in self.rbs], np.float64).reshape(-1, 10),
                                rb_cells=np.array([row for k, rb in enumerate(self.rbs) for row in self.rb_rows(k, rb)],
                                                  np.int32).reshape(-1, 5),
                                meshes=np.array([[self.shafts.index(m['a']), self.shafts.index(m['b']), m['k']]
                                                 for m in self.meshes], np.float64).reshape(-1, 3),
                                hinges=np.array([[int(h['kind'] == 'shaft'),
                                                  (self.shafts if h['kind'] == 'shaft' else self.bodies).index(h['ref']),
                                                  h['ox'], h['oy'], h['cx'], h['cy']] for h in self.hinges],
                                                np.float64).reshape(-1, 6),
                                rods=np.array([[self.hinges.index(r['a']), self.hinges.index(r['b']), r['L']]
                                               for r in self.rods], np.float64).reshape(-1, 3),
                                glinks=np.array([[x, y, v['id'], v['tgt'][0] if v['tgt'] else -1,
                                                  v['tgt'][1] if v['tgt'] else -1, int(v['role'] == 'rx')]
                                                 for (x, y), v in self.glinks.items()], np.int32).reshape(-1, 6))
        os.replace(tmp, path)

    def load(self, path):
        with np.load(path) as d:
            if d['n'].shape[1:] != self.n.shape[1:]:
                return
            self.n[:] = 0
            self.n[:d['n'].shape[0]] = d['n'][:self.n.shape[0]]      # older saves have fewer gases
            self.T[:] = d['T']
            if 'kind' in d:
                self.kind[:] = d['kind']
                self.strength[:] = d['strength']
                self.strength[np.isin(self.kind, G_TOUGH)] = 0
            else:       # first version: plain walls + igniters
                self.kind[:] = np.where(d['solid'], G_WALL, 0)
                self.kind[d['ign']] = G_IGNITER
                self.strength[:] = np.array([0] + [s[1] for s in G_SOLIDS[1:]], np.float32)[self.kind]
            self.bodies = []
            if 'bodies' in d:
                for x, y, w, h, vx, vy in d['bodies'].tolist():
                    self.bodies.append(dict(x=int(x), y=int(y), w=int(w), h=int(h), vx=vx, vy=vy,
                                            fx=0.0, fy=0.0))
            if 'metal' in d:
                for b, mt in zip(self.bodies, d['metal'].tolist()):
                    b['metal'] = mt
            self.sensors = {}
            if 'sensors' in d:
                for x, y, t, dr, lv in d['sensors'].tolist():
                    self.sensors[(x, y)] = dict(type=G_SENSOR_KINDS[t], dir=dr, level=lv, on=False)
                self.link[:] = d['link']
            self.shafts, self.hinges, self.rods, self.meshes = [], [], [], []
            self.chains, self.frames, self.rbs = [], [], []
            self.wx = int(d['wx']) if 'wx' in d else 0
            self.cogmask[:] = False
            if 'rb_meta' in d:
                self.load_rbs(d['rb_meta'], d['rb_cells'])
            if 'shafts' in d:
                for row in d['shafts'].tolist():
                    x, y, R, th, om = row[:5]
                    q = dict(x=x, y=y, R=R, th=th, om=om)
                    if len(row) > 5 and row[5]:
                        q['teeth'], q['tl'] = int(row[5]), row[6]
                    if len(row) > 7 and row[7]:
                        q['wheel'] = True
                    self.shafts.append(q)
                if 'chains' in d:
                    for ia, ib, k in d['chains'].tolist():
                        if int(ia) < len(self.shafts) and int(ib) < len(self.shafts):
                            self.chains.append(dict(a=self.shafts[int(ia)], b=self.shafts[int(ib)], k=k))
                if 'frames' in d:
                    for x0_, y0_, w_, h_, fx_, fy_, vx_, vy_ in d['frames'].tolist():
                        self.frames.append(dict(x0=int(x0_), y0=int(y0_), w=int(w_), h=int(h_), fx=fx_, fy=fy_, vx=vx_, vy=vy_))
                if 'meshes' in d:
                    for ia, ib, k in d['meshes'].tolist():
                        if int(ia) < len(self.shafts) and int(ib) < len(self.shafts):
                            self.meshes.append(dict(a=self.shafts[int(ia)], b=self.shafts[int(ib)], k=k))
                for kd, ri, ox, oy, cx, cy in d['hinges'].tolist():
                    lst = self.shafts if kd else self.bodies
                    if int(ri) < len(lst):
                        self.hinges.append(dict(kind='shaft' if kd else 'body', ref=lst[int(ri)],
                                                ox=ox, oy=oy, cx=float(cx), cy=float(cy)))
                    else:
                        self.hinges.append(None)
                for a_, b_, L in d['rods'].tolist():
                    ha, hb = self.hinges[int(a_)], self.hinges[int(b_)]
                    if ha and hb:
                        self.rods.append(dict(a=ha, b=hb, L=L))
                self.hinges = [h for h in self.hinges if h]
            self.aux[:] = d['aux'] if 'aux' in d else 0
            self.liq[:] = d['liq'] if 'liq' in d else 0
            self.cry[:] = 0
            if 'cry' in d and len(d['cry']) == len(G_CRYO_IX):
                self.cry[G_CRYO_IX] = d['cry']
                self.cryT[:] = d['cryT']
            self.cry_on = bool(self.cry.any())
            self.phi[:] = d['phi'] if 'phi' in d else 0
            self.mol[:] = d['mol'] if 'mol' in d else 0
            self.molT[:] = d['molT'] if 'molT' in d else 293
            self.mol_pw = 0.3 if self.mol.any() else 0.0
            self.decay[:] = d['decay'] if 'decay' in d else 0
            self.scram[:] = False
            self.relief_open[:] = False
            self.glinks = {}
            if 'glinks' in d:
                for x, y, lid, tx_, ty_, rx_ in d['glinks'].tolist():
                    self.glinks[(x, y)] = dict(id=lid, tgt=(tx_, ty_) if tx_ >= 0 else None,
                                               role='rx' if rx_ else 'tx', on=False)
            self.comp_cache = {}
            self.open = bool(d['open'])
            self.void = bool(d['void']) if 'void' in d else False
            self.tunnel = bool(d['tunnel']) if 'tunnel' in d else False
            self.atm = max(G_ATM_MIN, min(G_ATM_MAX, float(d['atm']))) if 'atm' in d else 1.0
            self.mach = max(0.0, min(G_MACH_MAX, float(d['mach']))) if 'mach' in d else 0.5
            self.fan_v = self.wind() if self.tunnel else 0.0        # it was already blowing
            self.probes = {}
            if 'probes' in d:
                for px_, py_ in d['probes'].tolist():
                    self.probes[(px_, py_)] = self.new_probe()
            if 'gravity' in d:
                self.gravity = bool(d['gravity'])
            self.update_ambient()
            self.rebuild()
            live = self.n.reshape(self.n.shape[0], -1).max(1) > 1e-7
            self.active = set(np.nonzero(live)[0].tolist()) | {0, 1}


class GasAudio:
    # every sound is made from what the gas is doing, no samples:
    # jets hiss (small hole = high, wide nozzle = low), flames roar, sudden heat or a burst wall booms, turbines whine
    RATE = 44100
    BLOCK = 512
    N = 1 << 17         # noise loop length, 3 s
    BANDS = 40.0 * 2.0 ** np.arange(9) if np is not None else None      # 40 Hz .. 10 kHz

    def __init__(self, play=True):
        rng = np.random.default_rng(7)
        f = np.maximum(np.fft.rfftfreq(self.N, 1 / self.RATE), 1e-3)
        self.loops = np.zeros((9, self.N), np.float32)
        for i, fc in enumerate(self.BANDS):
            w = np.clip(1 - np.abs(np.log2(f / fc)), 0, 1)          # one octave wide each
            x = np.fft.irfft(w * np.exp(2j * np.pi * rng.random(len(f))) / np.sqrt(f), self.N)
            self.loops[i] = x / x.std()
        self.rng = rng
        self.pos = 0
        self.g = np.zeros((2, 9))           # what each ear hears right now, per band
        self.want = (np.zeros((2, 9)), np.zeros(9), [], 0.0)        # jets, flame, whines, hum
        self.flame = np.zeros(9)
        self.wob = np.ones(9)
        self.tones = {}                     # shaft -> [phase, freq, loudness]
        self.hum = [0.0, 0.0]
        self.booms = deque()                # dict(E, t, ph, pan, air)
        self.pings = deque()                # broken glass: [freq, phase, loudness, fade]
        self.vol = 0.7
        self.e_avg = 0.0
        self.fed = -9.0
        self.chan = None
        if play:
            self.start()

    def start(self):
        try:
            pygame.mixer.quit()
            pygame.mixer.init(self.RATE, -16, 2, 512, allowedchanges=0)
            pygame.mixer.set_reserved(1)
            self.chan = pygame.mixer.Channel(0)
        except (pygame.error, AttributeError, NotImplementedError):
            self.chan = None        # no sound card, stay quiet
            return
        self.on = True
        atexit.register(self.stop)      # also when the game dies, before pygame closes the mixer
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def stop(self):
        # has to be done before pygame quits, the mixer must not vanish under the thread
        if self.chan:
            self.on = False
            self.thread.join(1)
            self.chan.stop()
            self.chan = None

    def run(self):
        while self.on:
            try:
                if self.chan.get_queue() is None and not self.silent():
                    b = np.concatenate([self.render() for _ in range(3)], 1)
                    self.chan.queue(pygame.mixer.Sound(buffer=(b.T * 32000).astype(np.int16).tobytes()))
                else:
                    time.sleep(0.004)
            except pygame.error:
                return

    def silent(self):
        return self.vol <= 0 or (time.perf_counter() - self.fed > 0.6 and not self.booms and not self.pings and self.g.max() < 1e-4)

    # ---- listening to the sim (main thread, once per frame)
    @staticmethod
    def runs(fast):
        # how wide the fast stretch around each cell is, along the last axis
        ix = np.arange(fast.shape[1])
        a = np.maximum.accumulate(np.where(fast, -1, ix), 1)
        b = np.minimum.accumulate(np.where(fast, fast.shape[1], ix)[:, ::-1], 1)[:, ::-1]
        return b - a - 1

    def jets(self, sim):
        # shear between fast gas and slow gas next to it is what makes noise
        P = np.zeros(9)
        px = 0.0
        gas = ~sim.solid
        rho = None
        for vel, ax in ((sim.u, 0), (sim.v, 1)):
            q = np.abs(vel)
            if q.max() < 0.16:
                continue
            if rho is None:
                rho = np.minimum(sim.weigh(sim.n, sim.Mv) / 29, 6)
            ok = gas[:-1] & gas[1:] if ax == 0 else gas[:, :-1] & gas[:, 1:]
            q = q * ok
            r_ = rho[:-1] if ax == 0 else rho[:, :-1]
            if ax:
                q, ok, r_ = q.T, ok.T, r_.T
            q, ok, r_ = q[1:-1, 1:-1], ok[1:-1, 1:-1], r_[1:-1, 1:-1]
            d = (np.abs(q[:, 1:] - q[:, :-1]) - 0.1) * (ok[:, 1:] & ok[:, :-1])
            i, j = np.nonzero(d > 0)
            if not len(i):
                continue
            w = self.runs(q > 0.2)
            top = np.maximum(q[i, j], q[i, j + 1])
            wd = np.maximum(np.maximum(w[i, j], w[i, j + 1]), 1)
            pw = r_[i, j] * d[i, j] ** 2 * top ** 2 * wd ** 0.8
            fc = 13000 * top / wd ** 0.8
            P += np.bincount(np.clip(np.round(np.log2(fc / 40)), 0, 8).astype(int), pw, 9)
            px += float((pw * (i if ax == 0 else j)).sum())
        return P, px / max(P.sum(), 1e-9) / GW

    def air(self, sim):
        # thin air carries less sound, and in space only a dull rumble through the structure is left
        if sim.void:
            return np.where(self.BANDS < 500, 0.3, 0.05)
        q = min(1.0, sim.atm) ** 0.3 if sim.open else 1.0
        return q ** (1 + 0.25 * np.arange(9))

    def ears(self, x):
        x = max(0.0, min(1.0, x))
        return np.array([1 - 0.6 * x, 0.4 + 0.6 * x])

    def feed(self, sim, steps):
        steps = max(1, steps)
        air = self.air(sim)
        P, px = self.jets(sim)
        k = np.arange(9)
        amp = np.zeros(9)
        for b in np.flatnonzero(P > 0):
            amp += P[b] * 10.0 ** (-np.where(k < b, 0.8 * (b - k), 0.35 * (k - b)))
        jet = 0.75 * np.tanh(0.22 * np.sqrt(amp)) * air
        # steady burning = roar, a sudden jump in heat = boom
        E, sim.burn_e = sim.burn_e, 0.0
        F, sim.fus_e = sim.fus_e, 0.0
        B, sim.burst_e = sim.burst_e, 0.0
        e = E / steps
        new = max(0.0, e - 2.5 * self.e_avg) * steps
        self.e_avg += (e - self.e_avg) * 0.06
        r_ = max(0.0, min(1.0, (math.log10(e + 1) - 1.8) / 4.0))
        flame = 0.75 * r_ ** 1.6 * np.exp(-0.5 * ((k - (3.6 - 2.2 * r_)) / 1.5) ** 2) * air
        if new + B * 1500 > 3e4:
            if E > B * 1500:
                hot = np.clip(sim.T - 900, 0, None).sum(1)          # where the fire is
                bx = float((hot * np.arange(len(hot))).sum() / max(hot.sum(), 1e-6)) / GW
            else:
                bx = sim.burst_x / GW
            last = self.booms[-1] if self.booms else None
            if last and last['t'] < 0.2:
                last['E'] += new + B * 1500
            else:
                self.booms.append(dict(E=new + B * 1500, t=0.0, ph=0.0, ears=self.ears(bx), air=air))
                while len(self.booms) > 6:
                    self.booms.popleft()
        if sim.shards:
            for _ in range(min(14, 3 + sim.shards)):
                self.pings.append([self.rng.uniform(2200, 7500), 0.0, self.rng.uniform(0.02, 0.07) * float(air[7]), self.rng.uniform(6, 22),
                                   self.rng.uniform(0, 0.12)])
            sim.shards = 0
        # turbine blades passing by
        whine = []
        if G_TURB in sim.has:
            kx, ky = np.nonzero(sim.kind == G_TURB)
            for sh in sim.shafts:
                if sh.get('teeth') or abs(sh['om']) < 0.004:
                    continue
                near = np.hypot(kx + 0.5 - sh['x'], ky + 0.5 - sh['y']) <= sh['R'] + 1.5
                if near.any():
                    tip = abs(sh['om']) * sh['R']
                    f = abs(sh['om']) * steps * 60 / (2 * math.pi) * max(9, int(3 * sh['R']))
                    whine.append((id(sh), max(50.0, min(6000.0, f)), 0.13 * min(1.0, tip / 0.4) ** 1.3 * float(air[4])))
        hum = 0.0
        if sim.mag_f is not None:
            hum += 0.05
        if F > 0:
            hum += 0.2 * max(0.0, min(1.0, (math.log10(F / steps + 1) - 1.5) / 3.5))
        wind = sim.fan_v * min(1.0, sim.atm) ** 0.5 if sim.tunnel else 0.0
        jet = jet + 0.16 * wind * np.exp(-0.5 * ((k - 2.0 - 2 * wind) / 1.4) ** 2)
        self.want = (self.ears(px if P.sum() > 0 else 0.5)[:, None] * jet, flame, whine[:4], hum)
        self.fed = time.perf_counter()

    # ---- making the wave
    def render(self, quiet=None):
        n, dt = self.BLOCK, self.BLOCK / self.RATE
        jet, flame, whine, hum = self.want
        if quiet if quiet is not None else time.perf_counter() - self.fed > 0.25:
            jet, flame, whine, hum = 0 * jet, 0 * flame, [], 0.0         # paused, or on another screen
        self.wob += (1 + 0.55 * self.rng.standard_normal(9) - self.wob) * 0.3
        self.flame += (flame - self.flame) * np.where(flame > self.flame, 0.35, 0.08)
        g = jet + self.flame * np.maximum(self.wob, 0.1)
        t = (np.arange(n) + 1) / self.RATE
        out = np.zeros((2, n))
        k = np.arange(9)
        for b in list(self.booms):
            a = max(0.06, min(1.0, (math.log10(b['E']) - 4.3) / 4.0))        # size
            tau = 0.05 + 0.75 * a ** 1.4
            b['t'] += dt
            env = math.exp(-b['t'] / tau)
            peak = 5.6 - 4.6 * a - 1.2 * min(1.0, b['t'] / tau)       # small pops are bright, big ones deep, all get duller
            sh = np.exp(-0.5 * ((k - peak) / 1.7) ** 2)
            crack = np.exp(-b['t'] / 0.03) * (k > 3) * 0.5
            g = g + b['ears'][:, None] * (1.15 * a ** 0.8 * (env * sh + crack * a ** 0.5) * b['air'])
            fr = (150 - 90 * a) * (0.35 + 0.65 * math.exp(-b['t'] / 0.09))
            ph = b['ph'] + 2 * math.pi * fr * t
            b['ph'] = float(ph[-1])
            out += 0.8 * a * math.exp(-b['t'] / (0.6 * tau)) * np.sin(ph) * float(b['air'][0]) * min(1.0, b['t'] / 0.015)
            if env < 0.004:
                self.booms.remove(b)
        old = self.g
        self.g = old + (g - old) * np.where(g > old, 0.6, 0.2)
        i = self.pos
        seg = self.loops[:, i:i + n]
        self.pos = (i + n) % self.N
        out += old @ seg + (self.g - old) @ (seg * (np.arange(n) / n))
        for key, f, a in whine:
            tn = self.tones.setdefault(key, [0.0, f, 0.0])
            tn[1] += (f - tn[1]) * 0.15
            tn.append(a)
        for key, tn in list(self.tones.items()):
            a = tn.pop() if len(tn) > 3 else 0.0
            a0, tn[2] = tn[2], tn[2] + (a - tn[2]) * 0.15
            ph = tn[0] + 2 * math.pi * tn[1] * t
            tn[0] = float(ph[-1]) % (2 * math.pi)
            out += (a0 + (tn[2] - a0) * np.arange(n) / n) * (np.sin(ph) + 0.35 * np.sin(2 * ph) + 0.2 * np.sin(3 * ph))
            if a == 0 and tn[2] < 1e-4:
                del self.tones[key]
        h0, self.hum[1] = self.hum[1], self.hum[1] + (hum - self.hum[1]) * 0.08
        if self.hum[1] > 1e-4:
            ph = self.hum[0] + 2 * math.pi * 60 * t
            self.hum[0] = float(ph[-1]) % (2 * math.pi)
            out += (h0 + (self.hum[1] - h0) * np.arange(n) / n) * (0.8 * np.sin(ph) + 0.5 * np.sin(2 * ph) + 0.3 * np.sin(4 * ph))
        for q in list(self.pings):
            if q[4] > 0:
                q[4] -= dt
                continue
            out += q[2] * np.sin(q[1] + 2 * math.pi * q[0] * t) * np.exp(-q[3] * t)
            q[1] += 2 * math.pi * q[0] * dt
            q[2] *= math.exp(-q[3] * dt)
            if q[2] < 1e-4:
                self.pings.remove(q)
        return np.tanh(out * 0.9) * self.vol


class GasMode:
    # the kiwi utopia screen: same window, tab flips between this and the circuits
    def __init__(self, app):
        if not credits_ok():
            raise SystemExit
        self.app = app
        self.view = 0               # 0 normal, 1 pressure, 2 temperature, 3 speed
        self.smooth = True          # blend the gas colors between cells (looks finer, walls stay sharp)
        self.zcs = None             # zoomed cell size in pixels, None = fit the window
        self.panx = self.pany = None
        self.pan_from = None
        self.fit = 1
        self.mag_lock = False       # shift+f keeps the magnets on
        self.hover = ''             # what is under the mouse, shown in the status line
        self.world_open = False     # the edges / pressure / wind / sound panel
        self.sliding = None
        self.world_rc = pygame.Rect(0, 0, 0, 0)
        self.smoke = np.zeros((0, 2), np.float32)       # smoke lines in the wind tunnel
        self.smoke_d = 0.0
        self.audio = GasAudio()
        self.gpu, self.gpu_note = None, ''
        self.cost, self.cost_t = {}, {}     # measured ms per step, (kind of scene, device) -> ms
        self.on_gpu = False
        if app.gas_opts['gpu'] and self.gpu_start(app.gas_opts['big']) and app.gas_opts['big']:
            self.map_size(True)
        self.sim = GasSim()
        self.map_paths()
        self.tool = 'BRUSH'
        self.mat = 'WALL'
        self.size = 2
        self.speed = 8          # sim steps per frame
        self.paused = False
        self.drag = None
        self.dirty = False
        self.last_save = time.time()
        self.cs, self.x0, self.y0 = 5, 0, TOPH
        self.view_rect = pygame.Rect(0, TOPH, 800, 600)
        self.right_rect = pygame.Rect(800, TOPH, RPW, 600)
        self.search, self.search_focus, self.pal_scroll, self.help_open = '', False, 0, False
        self.cat_open = {}
        self.icons = {}
        self.link_sensor = None     # sensor that new valves / igniters get hooked to
        self.link_target = None     # sensor / valve / igniter that the next LINK cell connects to
        self.link_id = 1
        self.rod_first = None       # first hinge of a rod being placed
        self.chain_first = None     # first shaft of a chain being placed
        self.rb_spr = {}            # pictures of spinning bodies
        self.slide, self.slide_dir, self.slide_img = 0.0, 0, None      # camera glide after the world scrolls
        self.sym = 0                # mirror drawing: 0 off, 1 left/right, 2 up/down, 3 both
        self.cog_prev = None        # cog being sized: base chosen, now picking tooth length
        self.sel = None             # SELECT tool rectangle (cell corners)
        self.clip = None
        self.pasting = False
        self.pins = []              # cells with a live readout
        self.hist = {}              # pinned cell -> recent (pressure, temp) for the graphs
        self.hist_n = 0
        self.sps, self._steps, self._t0 = 240.0, 0, time.time()
        self.mat_scroll = 0
        self.list_bottom = 560
        self.load()

    def load(self):
        try:
            if os.path.exists(self.path):
                self.sim.load(self.path)
                self.sim.load_world(self.world_path)
        except Exception:
            try:
                os.replace(self.path, self.path + '.bad')
            except OSError:
                pass

    # ---- gpu switch and the bigger map that comes with it
    def map_size(self, big):
        global GW, GH
        k = 2 if big else 1
        GW, GH = 224 * k, 152 * k

    def map_paths(self):
        d, q = os.path.dirname(save_path()), '_big' if GW > 224 else ''
        self.path = os.path.join(d, f'gas{q}.npz')
        self.world_path = os.path.join(d, f'gas_world{q}.bin')

    def gpu_start(self, big):
        k = 2 if big else 1
        self.gpu_stop()
        try:
            self.gpu = GasGPU(224 * k + 2, 152 * k + 2)
            if not GasGPU.fine:
                was = GW > 224
                self.map_size(big)
                try:
                    off = self.gpu.check()
                finally:
                    self.map_size(was)
                GasGPU.fine = True
                log_update(f"gpu: {self.gpu.name}, {self.gpu.ctx.info.get('GL_VERSION')}, checked, off by {off:.2g} atm")
            self.gpu_note = self.gpu.name.split('/')[0][:44]
            return True
        except ImportError:
            self.gpu_note = 'needs the newest exe' if FROZEN else 'needs moderngl (pip install moderngl)'
        except Exception as err:
            log_update(f'gpu: {err!r}')
            self.gpu_stop()
            self.gpu_note = 'no usable gpu found'
        return False

    def gpu_stop(self):
        if self.gpu:
            self.gpu.free()
        self.gpu, self.on_gpu = None, False
        self.cost, self.cost_t = {}, {}

    def switch_map(self, big):
        # both maps are their own world with their own save. the clipboard comes along, so builds can be copied over
        self.save()
        self.map_size(big)
        self.map_paths()
        self.sim = GasSim()
        self.zcs = self.panx = self.pany = self.pan_from = None
        self.drag = self.sel = self.cog_prev = self.link_sensor = self.link_target = self.rod_first = self.chain_first = None
        self.pasting, self.pins, self.hist, self.rb_spr = False, [], {}, {}
        self.slide, self.slide_img = 0.0, None
        self.smoke = self.smoke[:0]
        self.load()

    def set_gpu(self, on):
        op = self.app.gas_opts
        ok = on and self.gpu_start(False)
        if not ok:
            self.gpu_stop()
            if GW > 224:
                self.switch_map(False)
            op['big'] = 0
        op['gpu'] = int(ok)
        self.sim.gpu = None
        self.app.dirty = True
        self.app.say('gpu on, it is used whenever it beats the cpu' if ok else self.gpu_note if on else 'gpu off')

    def set_big(self, big):
        if not self.gpu:
            return
        if self.gpu_start(big):
            self.switch_map(big)
            self.app.gas_opts['big'] = int(big)
            self.app.say('big map, a world of its own. ctrl+c here and paste there works' if big else 'normal map')
        else:
            self.set_gpu(False)
        self.app.dirty = True

    def run_sim(self):
        # up to self.speed steps, on whatever is faster for this scene
        sim, t0, done, frame = self.sim, time.perf_counter(), 0, pygame.time.get_ticks()
        use, batch, key = False, False, None
        if self.gpu:
            sim.gpu = self.gpu
            batch = sim.can_batch()
            if batch or sim.flow_on_gpu():
                key = 'batch' if batch else 'flow'
                c, g = self.cost.get((key, 0)), self.cost.get((key, 1))
                use = c is not None and (g is None or g < c)
                old = frame - self.cost_t.get((key, not use), 0) > 8000        # look at the slower one again now and then
                if c is not None and g is not None and old:
                    use = not use
        sim.gpu = self.gpu if use else None
        while done < self.speed:
            if use and batch and sim.can_batch():
                k = min(8, self.speed - done)
            else:
                k = 1
            try:
                sim.step_batch(k) if use and batch and sim.can_batch() else sim.step()
            except Exception as err:
                if not use:
                    raise
                # driver reset or so: carry on with the cpu
                log_update(f'gpu stopped: {err!r}')
                self.gpu_stop()
                sim.gpu, use, key = None, False, None
                self.app.say('the gpu stopped working, back on the cpu')
                continue
            done += k
            if time.perf_counter() - t0 > 0.022:
                break       # slow pc: keep the frame rate, run the sim slower
        if key:
            ms = (time.perf_counter() - t0) * 1000 / done
            q = (key, int(use))
            old = self.cost.get(q)
            self.cost[q] = ms if old is None or frame - self.cost_t.get(q, 0) > 4000 else old + (ms - old) * 0.1
            self.cost_t[q] = frame
        self.on_gpu = use
        sim.gpu = None
        return done

    # layout
    def layout(self, W, H):
        rp = min(RPW, max(170, W // 3))
        self.view_rect = vr = pygame.Rect(0, TOPH, W - rp, H - TOPH - STATH)
        self.right_rect = pygame.Rect(W - rp, TOPH, rp, H - TOPH)
        fit = max(1, min(vr.w // GW, vr.h // GH))
        self.fit = fit
        if self.zcs is not None and self.zcs <= fit:
            self.zcs = None
        if self.zcs is None:
            self.cs = fit
            self.panx = self.pany = None
        else:
            self.cs = self.zcs
        gw, gh = GW * self.cs, GH * self.cs
        if self.panx is None:
            self.panx = vr.x + (vr.w - gw) // 2
            self.pany = vr.y + (vr.h - gh) // 2
        # the grid can't be dragged away from the view
        self.panx = max(vr.right - gw, min(vr.x, self.panx)) if gw > vr.w else vr.x + (vr.w - gw) // 2
        self.pany = max(vr.bottom - gh, min(vr.y, self.pany)) if gh > vr.h else vr.y + (vr.h - gh) // 2
        self.x0, self.y0 = self.panx, self.pany

    def zoom_at(self, pos, steps):
        # ctrl + wheel: zoom in on the cell under the mouse
        old = self.cs
        new = max(self.fit, min(40, old + steps * max(1, old // 5)))
        if new == old:
            return
        fx, fy = (pos[0] - self.x0) / old, (pos[1] - self.y0) / old
        self.zcs = None if new <= self.fit else new
        self.cs = new
        self.panx = int(pos[0] - fx * new)
        self.pany = int(pos[1] - fy * new)

    def cell(self, pos, clamp=True):
        cx = (pos[0] - self.x0) // self.cs
        cy = (pos[1] - self.y0) // self.cs
        if clamp:
            return (max(0, min(GW - 1, cx)), max(0, min(GH - 1, cy)))
        return (cx, cy) if 0 <= cx < GW and 0 <= cy < GH else None

    # ------------------------------------------------------------ chrome: top bar, tools + materials panel, selection bar
    def in_view(self, pos):
        return self.view_rect.collidepoint(pos) and not self.right_rect.collidepoint(pos) \
            and not (self.world_open and self.world_rc.collidepoint(pos))

    def mat_nice(self, m):
        if any(ch.isdigit() for ch in m) or m in ('CO', 'CO2', 'SF6', 'LINK'):
            return m
        return m.title()

    def mat_cats(self):
        q = self.search.strip().lower()
        out = []
        for name, ms in G_CATS:
            if q:
                ms = [m for m in ms if q in m.lower() or q in self.mat_nice(m).lower()]
                if not ms:
                    continue
            out.append((name, ms))
        return out

    def pal_rows(self, rp):
        q = self.search.strip()
        pad, gap = 10, 6
        tw = (rp.w - 2 * pad - gap) // 2
        th = 38
        rows, y = [], 0
        for name, ms in self.mat_cats():
            op = True if q else self.cat_open.get(name, True)
            rows.append(dict(t='hdr', cat=name, n=len(ms), open=op, rect=pygame.Rect(pad, y, rp.w - 2 * pad, 28)))
            y += 30
            if op:
                for i, m in enumerate(ms):
                    rows.append(dict(t='tile', mat=m, rect=pygame.Rect(pad + (i % 2) * (tw + gap), y + (i // 2) * (th + gap), tw, th)))
                y += -(-len(ms) // 2) * (th + gap)
            y += 4
        return rows, y

    def g_geom(self):
        rp = self.right_rect
        pad = 10
        tw = (rp.w - 2 * pad - 12) // 3
        tools = [(pygame.Rect(rp.x + pad + (i % 3) * (tw + 6), rp.y + 40 + (i // 3) * 36, tw, 30), t) for i, t in enumerate(G_TOOLS)]
        sy = rp.y + 40 + 2 * 36 + 4
        size = (pygame.Rect(rp.right - pad - 28 * 2 - 40, sy, 28, 26), pygame.Rect(rp.right - pad - 28 - 40, sy, 40, 26),
                pygame.Rect(rp.right - pad - 28, sy, 28, 26))
        search = pygame.Rect(rp.x + pad, sy + 34, rp.w - 2 * pad, 28)
        area = pygame.Rect(rp.x, search.bottom + 8, rp.w, rp.bottom - search.bottom - 8 - 24)
        return tools, size, search, area

    def pal_clamp(self):
        rows, total = self.pal_rows(self.right_rect)
        _, _, _, area = self.g_geom()
        self.pal_scroll = max(0, min(max(0, total - area.h), self.pal_scroll))
        return rows, total

    def g_top(self, W):
        y, h = 7, 30
        compact = W < 1230
        x0 = 10 if W < BRAND_W else 160
        b = [(pygame.Rect(x0, y, 84, h), 'tab_circuit', 'Circuits', 'seg'),
             (pygame.Rect(x0 + 88, y, 104, h), 'noop', 'Kiwi Utopia', 'seg_on')]
        x = x0 + 206
        b.append((pygame.Rect(x, y, 34, h), 'pause', '', 'pause'))
        x += 40
        b.append((pygame.Rect(x, y, 34, h), 'step', '', 'step'))
        x += 46
        b.append((pygame.Rect(x, y, 28, h), 'speed-', '', 'minus'))
        b.append((pygame.Rect(x + 28, y, 50, h), 'noop', f'x{self.speed}', 'label'))
        b.append((pygame.Rect(x + 78, y, 28, h), 'speed+', '', 'plus'))
        x += 118
        sim = self.sim
        edge = sim.edges()
        items = [('gravity', 'Gravity' if not compact else 'Grav', 78 if not compact else 56),
                 ('edges', f'World: {edge}' if not compact else edge.title(), 118 if not compact else 64),
                 ('smooth', 'Smooth', 70),
                 ('view', f'View: {G_VIEWS[self.view]}' if not compact else G_VIEWS[self.view].title(), 132 if not compact else 92),
                 ('sound', 'Sound', 62)]
        lim = W - 60
        for act, lab, w in items:
            if x + w > lim:
                break
            b.append((pygame.Rect(x, y, w, h), act, lab, 'toggle'))
            x += w + 6
        b.append((pygame.Rect(W - 14 - 34, y, 34, h), 'help', '', 'help'))
        return b

    def g_action(self, act):
        sim = self.sim
        if act == 'tab_circuit':
            self.save()
            self.app.mode = 'circuit'
        elif act == 'pause':
            self.paused = not self.paused
        elif act == 'step':
            if not self.paused:
                self.paused = True
            sim.step()
            sim.move_debris(1, 1 / 60)
        elif act == 'speed-':
            self.speed = max(1, self.speed // 2)
        elif act == 'speed+':
            self.speed = min(128 if self.gpu else 32, self.speed * 2)
        elif act == 'gravity':
            sim.gravity = not sim.gravity
            sim.update_ambient()
            self.dirty = True
        elif act == 'edges':
            self.world_open = not self.world_open
        elif act == 'sound':
            self.app.gas_opts['mute'] = int(not self.app.gas_opts['mute'])
            self.app.dirty = True
        elif act == 'smooth':
            self.smooth = not self.smooth
        elif act == 'view':
            self.view = (self.view + 1) % len(G_VIEWS)
        elif act == 'help':
            self.help_open = not self.help_open
        elif act == 'phys':
            self.toggle_physics()
        elif act == 'attach':
            self.attach_physics()
        elif act == 'copy':
            (ax, ay), (bx, by) = self.sel
            self.clip = sim.copy_region(ax + 1, ay + 1, bx + 1, by + 1)
            self.app.say(f"copied {self.clip['w']} x {self.clip['h']}, ctrl+v to paste")
        elif act == 'delete':
            self.delete_selection()

    # ---- the world panel: edges, outside pressure, wind, sound
    def set_edges(self, mode):
        self.sim.set_edges(mode)
        self.smoke = self.smoke[:0]
        self.app.say('edges: ' + dict(G_EDGES)[mode])
        self.dirty = True

    def world_rows(self):
        # [(kind, name, rect)]
        W = pygame.display.get_surface().get_width()
        bx = next((r.x for r, act, _, _ in self.g_top(W) if act == 'edges'), 10)
        w = 330
        x, y = max(6, min(bx, self.view_rect.right - w - 6)), TOPH + 6
        rows, top = [], y
        y += 10
        bw = (w - 20 - 18) // 4
        for i, (m, _) in enumerate(G_EDGES):
            rows.append(('edge', m, pygame.Rect(x + 10 + i * (bw + 6), y, bw, 28)))
        y += 40
        names = ['atm'] if not self.sim.void else []
        if self.sim.tunnel:
            names.append('mach')
        for nm in names + ['vol']:
            rows.append(('slide', nm, pygame.Rect(x + 14, y + 22, w - 28, 14)))
            y += 48
        bx = x + 10
        for nm, bw in ([('smoke', 70)] if self.sim.tunnel else []) + [('outline', 74), ('gpu', 54)] + ([('big', 80)] if self.gpu else []):
            rows.append(('btn', nm, pygame.Rect(bx, y, bw, 26)))
            bx += bw + 6
        y += 34
        rows.append(('note', self.gpu_text(), pygame.Rect(x + 14, y, w - 28, 16)))
        y += 22
        self.world_rc = pygame.Rect(x, top, w, y - top + 4)
        return rows

    def slider(self, nm, t=None):
        # position 0..1 of a slider, or move it
        sim, op = self.sim, self.app.gas_opts
        lg = math.log(G_ATM_MAX / G_ATM_MIN)
        if t is None:
            return {'atm': math.log(sim.atm / G_ATM_MIN) / lg, 'mach': sim.mach / G_MACH_MAX, 'vol': op['vol']}[nm]
        t = max(0.0, min(1.0, t))
        if nm == 'atm':
            P = G_ATM_MIN * math.exp(t * lg)
            sim.set_atm(1.0 if 0.94 < P < 1.06 else P)
            self.dirty = True
        elif nm == 'mach':
            sim.mach = round(t * G_MACH_MAX, 2)
            self.dirty = True
        else:
            op['vol'], op['mute'] = round(t, 2), 0
            self.app.dirty = True

    def slider_text(self, nm):
        sim = self.sim
        if nm == 'atm':
            P = sim.atm
            alt = 'sea level' if P == 1 else f'about {-7.4 * math.log(P):.0f} km up' if P < 0.93 else 'thicker than sea level' if P > 1 else 'near sea level'
            return 'Outside pressure' if sim.open else 'Pressure', (f'{P:.2f}' if P >= 0.1 else f'{P:.4f}') + f' atm, {alt}'
        if nm == 'mach':
            return 'Wind', f'mach {sim.mach:.2f}, {sim.mach * 343:.0f} m/s'
        return 'Sound', 'off' if self.app.gas_opts['mute'] else f"{self.app.gas_opts['vol'] * 100:.0f}%"

    def world_event(self, e):
        if e.type == pygame.MOUSEBUTTONUP and e.button == 1 and self.sliding:
            self.sliding = None
            return True
        if e.type == pygame.MOUSEMOTION and self.sliding:
            nm, rc = self.sliding
            self.slider(nm, (e.pos[0] - rc.x) / rc.w)
            return True
        if not self.world_open:
            return False
        if e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE:
            self.world_open = False
            return True
        if e.type == pygame.MOUSEBUTTONDOWN:
            rows = self.world_rows()
            if not self.world_rc.collidepoint(e.pos):
                return False
            for kd, nm, rc in rows if e.button == 1 else []:
                if kd == 'slide' and rc.inflate(12, 18).collidepoint(e.pos):
                    self.sliding = (nm, rc)
                    self.slider(nm, (e.pos[0] - rc.x) / rc.w)
                elif kd == 'edge' and rc.collidepoint(e.pos):
                    self.set_edges(nm)
                elif kd == 'btn' and rc.collidepoint(e.pos):
                    self.world_btn(nm)
            return True
        return False

    def world_note(self):
        sim = self.sim
        t = f'   mach {sim.mach:.2f} wind' if sim.tunnel else ''
        return t + (f'   {sim.atm:.3g} atm outside' if sim.open and not sim.void and sim.atm != 1 else '')

    def gpu_text(self):
        if self.gpu:
            return f"{'gpu' if self.on_gpu else 'cpu'} is faster right now, {self.gpu_note}" if self.cost else self.gpu_note
        return self.gpu_note or 'GPU: only turn it on if you have a decent one'

    def world_btn(self, nm):
        if nm == 'gpu':
            return self.set_gpu(not self.gpu)
        if nm == 'big':
            return self.set_big(GW == 224)
        op = self.app.gas_opts
        op[nm] = int(not op[nm])
        self.app.dirty = True

    def draw_world(self, surf):
        app, mp = self.app, pygame.mouse.get_pos()
        rows = self.world_rows()
        rrect(surf, PANEL, self.world_rc, border_radius=4)
        rrect(surf, PART_LINE, self.world_rc, 1, border_radius=4)
        for kd, nm, rc in rows:
            if kd == 'edge':
                app.draw_btn(surf, rc, nm.title(), 'seg', mp, nm == self.sim.edges())
            elif kd == 'btn':
                app.draw_btn(surf, rc, {'gpu': 'GPU', 'big': 'Big map'}.get(nm, nm.title()), 'toggle', mp, bool(app.gas_opts[nm]))
            elif kd == 'note':
                s_ = app.ui_s.fit(nm, TEXT_DIM, rc.w)
                surf.blit(s_, rc.topleft)
            else:
                a, b = self.slider_text(nm)
                s_ = app.ui_s.render(a, True, TEXT_DIM)
                surf.blit(s_, (rc.x, rc.y - 20))
                s_ = app.ui_s.fit(b, TEXT, rc.w - s_.get_width() - 12)
                surf.blit(s_, (rc.right - s_.get_width(), rc.y - 20))
                t = self.slider(nm)
                kx = rc.x + int(t * rc.w)
                rrect(surf, ACTIVE, (rc.x, rc.centery - 2, rc.w, 4), border_radius=2)
                rrect(surf, ON, (rc.x, rc.centery - 2, kx - rc.x, 4), border_radius=2)
                disc(surf, ON, (kx, rc.centery), 7 if self.sliding and self.sliding[0] == nm else 6)

    # ---- smoke lines, so the wind can be seen
    def move_smoke(self, steps):
        sim = self.sim
        if not sim.tunnel or not self.app.gas_opts['smoke']:
            self.smoke = self.smoke[:0]
            return
        uc = np.zeros(sim.T.shape, np.float32)
        vc = np.zeros(sim.T.shape, np.float32)
        uc[1:-1] = 0.5 * (sim.u[1:] + sim.u[:-1])
        vc[:, 1:-1] = 0.5 * (sim.v[:, 1:] + sim.v[:, :-1])
        q = self.smoke
        parts = max(1, int(math.ceil(steps * max(0.1, sim.fan_v))))
        dt = steps / parts
        for _ in range(parts):
            self.smoke_d += sim.fan_v * dt
            if self.smoke_d >= 1.2:
                self.smoke_d = 0.0
                y = np.arange(6, GH, 9, dtype=np.float32) + 1
                q = np.concatenate([q, np.stack([np.full(len(y), 1.5, np.float32), y], 1)])
            if not len(q):
                break
            gx, gy = q[:, 0] - 0.5, q[:, 1] - 0.5
            i, j = np.clip(gx.astype(int), 0, sim.W2 - 2), np.clip(gy.astype(int), 0, sim.H2 - 2)
            a, b = gx - i, gy - j
            mix = lambda f: (f[i, j] * (1 - a) + f[i + 1, j] * a) * (1 - b) + (f[i, j + 1] * (1 - a) + f[i + 1, j + 1] * a) * b
            q = q + dt * np.stack([mix(uc), mix(vc)], 1)
            ix, iy = q[:, 0].astype(int), q[:, 1].astype(int)
            ok = (q[:, 0] >= 1) & (ix < sim.W2 - 1) & (q[:, 1] >= 1) & (iy < sim.H2 - 1)
            q, ix, iy = q[ok], ix[ok], iy[ok]
            q = q[~sim.solid[ix, iy]]
        self.smoke = q[-6000:]

    def draw_outline(self, surf, x0, x1, y0, y1):
        # a see-through white line around every clump of the same gas (and around fire, liquids and vacuum)
        sim, cs = self.sim, self.cs
        n = sim.n[:, 1 + x0:1 + x1, 1 + y0:1 + y1]
        tot = n.sum(0)
        air = [G_IDX['N2'], G_IDX['O2']] if sim.edges() != 'void' else []
        cl = np.zeros(tot.shape, np.int8)
        best = 0.25 * tot
        for i in sorted(sim.active):
            if i not in air:
                m = n[i] > best
                cl[m] = i + 1
                best = np.maximum(best, n[i])
        T = sim.T[1 + x0:1 + x1, 1 + y0:1 + y1]
        cl[T > 1300] = 40
        cl[tot < 0.02] = 41
        liq = sim.liq[1 + x0:1 + x1, 1 + y0:1 + y1] > 0.5
        if sim.cry_on:
            liq = liq | (sim.cry[:, 1 + x0:1 + x1, 1 + y0:1 + y1].sum(0) > 2)
        cl[liq] = 42
        gas = ~(sim.solid[1 + x0:1 + x1, 1 + y0:1 + y1] | (sim.kind[1 + x0:1 + x1, 1 + y0:1 + y1] > 0))
        ex = (cl[1:] != cl[:-1]) & gas[1:] & gas[:-1]
        ey = (cl[:, 1:] != cl[:, :-1]) & gas[:, 1:] & gas[:, :-1]
        if not (ex.any() or ey.any()):
            return
        im = pygame.Surface((cl.shape[0] * cs, cl.shape[1] * cs), 0, 8)       # 8 bit, 0 = see-through
        im.set_palette([(0, 0, 0), (255, 255, 255)])
        px = pygame.surfarray.pixels2d(im)
        px[cs::cs] = np.repeat(ex, cs, 1)
        px[:, cs::cs] |= np.repeat(ey, cs, 0)
        del px
        im.set_colorkey(0)
        im.set_alpha(120)
        surf.blit(im, (self.x0 + x0 * cs, self.y0 + y0 * cs))

    def draw_smoke(self, surf):
        if not len(self.smoke):
            return
        cs = self.cs
        d = max(1, cs // 2)
        for x, y in ((self.smoke - 1) * cs + (self.x0, self.y0)).astype(int).tolist():
            surf.fill((226, 232, 240), (x, y, d, d))

    def start_slide(self, d):
        try:
            self.slide_img = pygame.display.get_surface().subsurface(self.view_rect).copy()
            self.slide, self.slide_dir = 1.0, d
        except (pygame.error, ValueError):
            self.slide_img = None

    def world_scroll(self, d):
        err = self.sim.scroll_world(d)
        if err:
            self.app.say(err)
            return False
        self.start_slide(d)
        amt = G_SLAB * d
        self.smoke = self.smoke - np.array([amt, 0], np.float32)
        self.sel = None
        self.drag = None
        self.pasting = False
        self.pins = [(x - amt, y) for (x, y) in self.pins if 0 <= x - amt < GW]
        self.hist = {}
        self.dirty = True
        return True

    def edge_buttons(self):
        vr = self.view_rect
        return [(pygame.Rect(vr.x + 6, vr.centery - 30, 26, 60), -1), (pygame.Rect(vr.right - 32, vr.centery - 30, 26, 60), 1)]

    def delete_selection(self):
        if not self.sel:
            return
        mask = self.rect_mask(self.sel[0], self.sel[1], False)
        self.sim.erase(mask)
        self.dirty = True

    def select_mat(self, m):
        self.mat = m
        if self.tool in ('SELECT', 'ERASE'):
            self.tool = 'BRUSH'
        if m not in G_LINK_MATS:
            self.link_sensor = None
        if m != 'LINK':
            self.link_target = None
        if m != 'ROD':
            self.rod_first = None
        if m != 'CHAIN':
            self.chain_first = None

    def sel_buttons(self):
        if not self.sel or self.pasting:
            return []
        (ax, ay), (bx, by) = self.sel
        cs = self.cs
        r = pygame.Rect(self.x0 + min(ax, bx) * cs, self.y0 + min(ay, by) * cs, (abs(bx - ax) + 1) * cs, (abs(by - ay) + 1) * cs)
        items = [('phys', 'Physics  R', 100), ('attach', 'Attach  J', 84), ('copy', 'Copy', 56), ('delete', 'Delete', 62)]
        tw = sum(w for _, _, w in items) + 6 * (len(items) - 1)
        vr = self.view_rect
        x = max(vr.x + 4, min(vr.right - tw - 4, r.centerx - tw // 2))
        y = r.y - 38
        if y < vr.y + 4:
            y = min(vr.bottom - 36, r.bottom + 8)
        out = []
        for act, lab, w in items:
            out.append((pygame.Rect(x, y, w, 28), act, lab))
            x += w + 6
        return out

    def chrome_event(self, e):
        W, H = pygame.display.get_surface().get_size()
        mp = getattr(e, 'pos', None) or pygame.mouse.get_pos()
        if not self.help_open and self.world_event(e):
            return True
        if e.type == pygame.KEYDOWN and self.search_focus:
            k = e.key
            if k in (pygame.K_ESCAPE, pygame.K_RETURN, pygame.K_KP_ENTER):
                self.search_focus = False
            elif k == pygame.K_BACKSPACE:
                self.search = self.search[:-1]
            elif e.unicode and e.unicode.isprintable() and len(self.search) < 24:
                self.search += e.unicode
            self.pal_scroll = 0
            return True
        if e.type == pygame.KEYDOWN and e.key == pygame.K_f and (e.mod & pygame.KMOD_CTRL):
            self.search_focus = True
            return True
        if e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE and self.help_open:
            self.help_open = False
            return True
        if self.help_open and e.type == pygame.MOUSEBUTTONDOWN:
            self.help_open = False
            return True
        if e.type == pygame.MOUSEWHEEL and self.right_rect.collidepoint(pygame.mouse.get_pos()):
            self.pal_scroll -= e.y * 48
            self.pal_clamp()
            return True
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            for r, act, lab, kind in self.g_top(W):
                if r.collidepoint(e.pos) and act != 'noop':
                    self.g_action(act)
                    return True
            if e.pos[1] < TOPH:
                return True
            for r, d_ in self.edge_buttons():
                if r.collidepoint(e.pos) and self.view_rect.collidepoint(e.pos):
                    self.world_scroll(d_)
                    return True
            for r, act, lab in self.sel_buttons():
                if r.collidepoint(e.pos):
                    self.g_action(act)
                    return True
            if self.right_rect.collidepoint(e.pos):
                tools, size, search, area = self.g_geom()
                self.search_focus = False
                for r, t in tools:
                    if r.collidepoint(e.pos):
                        self.tool = t
                        return True
                if size[0].collidepoint(e.pos):
                    self.size = max(0, self.size - 1)
                elif size[2].collidepoint(e.pos):
                    self.size = min(36, self.size + 1)
                elif search.collidepoint(e.pos):
                    self.search_focus = True
                elif area.collidepoint(e.pos):
                    rows, _ = self.pal_clamp()
                    for row in rows:
                        r = row['rect'].move(area.x, area.y - self.pal_scroll)
                        if r.collidepoint(e.pos):
                            if row['t'] == 'hdr':
                                self.cat_open[row['cat']] = not row['open']
                            else:
                                self.select_mat(row['mat'])
                            break
                return True
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 3 and self.right_rect.collidepoint(e.pos):
            return True
        if e.type == pygame.MOUSEBUTTONDOWN and self.right_rect.collidepoint(e.pos):
            return True
        return False

    def mat_color(self, m):
        comp = dict(G_MATS).get(m)
        if m in G_SENSOR_TYPES:
            return G_SENSOR_COLOR[G_SENSOR_TYPES[m]]
        if m == 'LINK':
            return G_SOLIDS[G_LINK][2]
        if m == 'THRUST PROBE':
            return (255, 170, 60)
        if m == 'WATER':
            return (60, 130, 230)
        if m in G_LIQ_MATS:
            return tuple(int(c) for c in G_LIQ_COL[G_IDX[G_LIQ_MATS[m]]])
        if m == 'METAL BLOCK':
            return G_METAL_COLOR
        if m in G_MECH:
            return (200, 204, 214)
        if comp:
            sw = tuple(int(sum(G_COLOR[G_IDX[s_]][ch] * f for s_, f in comp.items()) * 1.4) for ch in range(3))
            return tuple(min(255, x) for x in sw)
        if m in G_SOLID_MATS:
            return G_SOLIDS[G_SOLID_MATS[m]][2]
        return G_BLOCK_COLOR if m == 'BLOCK' else (90, 96, 120)

    def mat_icon(self, m):
        ic = self.icons.get(m)
        if ic is None:
            ic = self.icons[m] = self.draw_mat_icon(m)
        return ic

    def draw_mat_icon(self, m):
        # 28 x 28. walls look like what they are made of, flow parts use the symbols from plumbing plans, gases show their formula
        q = Pen(28, 28)
        col = self.mat_color(m)
        top = max(col) or 1
        c = tuple(int(v * 225 / top * 0.75 + 225 * 0.25) for v in col)         # bright version for lines
        tile = tuple(int(v * 0.20 + 16) for v in c)
        W = (236, 236, 240)
        comp = dict(G_MATS).get(m)

        def bg(f=tile, e=None):
            q.rect(e or tuple(int(v * 0.42 + 12) for v in c), 1, 1, 26, 26, 2.5)
            q.rect(f, 2, 2, 24, 24, 1.8)
        if m == 'WALL':
            bg((98, 98, 103), (70, 70, 74))
            for y, xs in ((2, (2, 15)), (8.2, (2, 8.5, 21.5)), (14.4, (2, 15)), (20.6, (2, 8.5, 21.5))):
                for x0, x1 in zip(xs, xs[1:] + (26.8,)):
                    q.rect((168, 168, 174), x0, y, x1 - x0 - 0.9, 5.3, 0.5)
        elif m == 'STEEL':
            bg((104, 106, 112), (146, 148, 155))
            q.poly((132, 134, 141), (2, 14), (14, 2), (20, 2), (2, 20))
            q.poly((122, 124, 131), (10, 26), (26, 10), (26, 13), (13, 26))
            for x, y in ((5, 5), (23, 5), (5, 23), (23, 23)):
                q.circ((62, 63, 68), x, y, 1.3)
        elif m == 'GLASS':
            bg((38, 58, 64), (150, 210, 225))
            q.line((200, 236, 244), 1.6, (7, 14), (14, 7))
            q.line((200, 236, 244), 1.6, (10, 20), (20, 10))
        elif m in ('BLOCK', 'METAL BLOCK'):
            f, e = (G_BLOCK_COLOR, G_BLOCK_EDGE) if m == 'BLOCK' else (G_METAL_COLOR, G_METAL_EDGE)
            dk, lt = tuple(int(v * 0.62) for v in f), tuple(int(v * 0.5 + w * 0.5) for v, w in zip(f, e))
            q.poly(lt, (14, 2.5), (25, 8.5), (14, 14.5), (3, 8.5))
            q.poly(f, (3, 8.5), (14, 14.5), (14, 26), (3, 20))
            q.poly(dk, (25, 8.5), (14, 14.5), (14, 26), (25, 20))
            q.line(e, 1, (3, 8.5), (14, 14.5), (25, 8.5))
            q.line(e, 1, (14, 14.5), (14, 26))
            if m == 'METAL BLOCK':
                for x, y in ((6, 13), (11, 15.8), (6, 18.5), (11, 21.2)):
                    q.circ(e, x, y, 0.9)
        elif m in ('VALVE', 'RELIEF VALVE'):
            bg()
            y = 17
            q.poly(c, (4.5, y - 5), (14, y), (4.5, y + 5))
            q.poly(c, (23.5, y - 5), (14, y), (23.5, y + 5))
            if m == 'VALVE':
                q.line(c, 1.7, (14, y), (14, 7))
                q.line(c, 2, (9, 7), (19, 7))
            else:
                q.line(c, 1.5, (14, y), (14, 12.5), (17, 11.2), (11, 9), (17, 6.8), (14, 5.4), (14, 4.5))
        elif m == 'CHECK VALVE':
            bg()
            q.line(c, 1.5, (4, 14), (24, 14))
            q.poly(c, (8, 7.5), (18, 14), (8, 20.5))
            q.line(c, 2.2, (19.3, 7.5), (19.3, 20.5))
        elif m == 'PUMP':
            bg()
            q.circ(c, 14, 14, 9, 1.7)
            q.poly(c, (10.5, 8.5), (21, 14), (10.5, 19.5))
        elif m == 'FILTER':
            bg()
            q.rect(c, 5, 6, 18, 16, 1, 1.5)
            for i in range(4):
                q.line(c, 1.3, (9.5 + i * 3, 8.8), (9.5 + i * 3, 10.8))
                q.line(c, 1.3, (9.5 + i * 3, 13), (9.5 + i * 3, 15))
                q.line(c, 1.3, (9.5 + i * 3, 17.2), (9.5 + i * 3, 19.2))
        elif m == 'VENT':
            bg((34, 34, 37), (86, 86, 92))
            for y in (8, 12, 16, 20):
                q.line((176, 176, 182), 1.6, (7, y + 0.8), (21, y - 0.8))
        elif m == 'TURBINE':
            bg()
            for i in range(6):
                an = math.radians(i * 60)
                p = lambda r_, d: (14 + r_ * math.cos(an + d), 14 + r_ * math.sin(an + d))
                q.poly(c, p(2.5, 0), p(9.8, -0.1), p(9.8, 0.42), p(3.2, 0.7))
            q.circ(tile, 14, 14, 3.2)
            q.circ(c, 14, 14, 2)
        elif m == 'HEAT BRUSH':
            bg((52, 26, 14), (150, 66, 26))
            q.poly((255, 132, 40), *bez((14, 3.5), (15, 9), (20, 12.5)), *bez((20, 12.5), (24, 22), (14, 24.5)), *bez((14, 24.5), (4, 22), (8, 12.5)), (11, 14), *bez((11, 14), (10, 7), (14, 3.5)))
            q.poly((255, 226, 130), *bez((14, 13.5), (19.5, 19), (14, 23)), *bez((14, 23), (8.5, 19), (14, 13.5)))
        elif m in ('COOL BRUSH', 'COOLER'):
            bg((16, 38, 56), (62, 128, 178))
            for i in range(3):
                an = math.radians(30 + i * 60)
                dx, dy = math.cos(an), math.sin(an)
                w = (170, 220, 255)
                q.line(w, 1.5, (14 - 9 * dx, 14 - 9 * dy), (14 + 9 * dx, 14 + 9 * dy))
                for sg in (-1, 1):
                    x, y = 14 + sg * 5.4 * dx, 14 + sg * 5.4 * dy
                    for t in (-0.9, 0.9):
                        q.line(w, 1.2, (x, y), (x + sg * 3 * math.cos(an + t), y + sg * 3 * math.sin(an + t)))
            if m == 'COOLER':
                q.rect((170, 220, 255), 1, 1, 26, 26, 2.5, 1.4)
        elif m == 'HEATER':
            bg((54, 22, 12), (240, 90, 40))
            q.line((255, 150, 84), 1.9, (4.5, 14), (7, 14), (9, 7.5), (12, 20.5), (15, 7.5), (18, 20.5), (20.5, 14), (23.5, 14))
        elif m == 'IGNITER':
            bg((50, 32, 8), (235, 125, 30))
            q.poly((255, 190, 70), (16.5, 3.5), (7, 15.5), (13, 15.5), (11, 24.5), (21, 12), (14.7, 12))
        elif m == 'EXCHANGER':
            bg()
            q.circ(c, 14, 14, 9.2, 1.6)
            q.line(c, 1.6, (2.5, 14), (9, 14), (11.5, 9), (16.5, 19), (19, 14), (25.5, 14))
        elif m == 'SOURCE':
            bg()
            q.circ(c, 14, 14, 2.4)
            for i in range(8):
                an = math.radians(i * 45)
                q.line(c, 1.6, (14 + 5.2 * math.cos(an), 14 + 5.2 * math.sin(an)), (14 + 9.6 * math.cos(an), 14 + 9.6 * math.sin(an)))
        elif m == 'URANIUM':
            bg((26, 44, 14), (110, 190, 70))
            for i in range(3):
                a0 = -120 + i * 120
                q.poly((158, 236, 96), *arc_pts(14, 14, 10, a0, a0 + 60), *arc_pts(14, 14, 3.4, a0 + 60, a0))
            q.circ((158, 236, 96), 14, 14, 2)
        elif m == 'CONTROL ROD':
            bg((34, 34, 40), (92, 94, 112))
            for i, y in enumerate((17, 21, 14, 19)):
                q.rect((168, 170, 190), 5.4 + i * 4.8, 3.5, 2.8, y - 3.5, 0.8)
            q.line((158, 236, 96, 150), 1.2, (4, 24), (24, 24))
        elif m == 'SHAFT':
            q.circ((120, 120, 126), 14, 14, 10.5)
            q.circ((52, 52, 56), 14, 14, 8.6)
            q.circ(W, 14, 14, 3.4)
            q.rect((52, 52, 56), 13.1, 9.8, 1.8, 3, 0.2)
        elif m == 'COG':
            pts = []
            for i in range(9):
                for d, r_ in ((-0.24, 9), (-0.15, 12), (0.15, 12), (0.24, 9)):
                    an = i * math.tau / 9 + d
                    pts.append((14 + r_ * math.cos(an), 14 + r_ * math.sin(an)))
            q.poly((196, 196, 202), *pts)
            q.circ((44, 44, 48), 14, 14, 5.6)
            q.circ((196, 196, 202), 14, 14, 2.4)
        elif m == 'WHEEL':
            q.circ((58, 58, 62), 14, 14, 12)
            q.circ((24, 24, 26), 14, 14, 9.2)
            for i in range(5):
                an = i * math.tau / 5 - 1.57
                q.line((190, 190, 196), 1.9, (14, 14), (14 + 7.6 * math.cos(an), 14 + 7.6 * math.sin(an)))
            q.circ((190, 190, 196), 14, 14, 8.6, 1.5)
            q.circ(W, 14, 14, 2.2)
        elif m == 'HINGE':
            q.line((112, 112, 118), 4.4, (4.5, 21), (14, 13))
            q.line((160, 160, 166), 4.4, (14, 13), (23.5, 21))
            q.circ((24, 24, 26), 14, 13, 5.4)
            q.circ(W, 14, 13, 3.8)
        elif m == 'ROD':
            q.line((176, 176, 182), 3, (6, 21), (22, 7))
            for x, y in ((6, 21), (22, 7)):
                q.circ((176, 176, 182), x, y, 4)
                q.circ((24, 24, 26), x, y, 1.9)
        elif m in ('CHAIN', 'LINK'):
            f = (186, 186, 192) if m == 'CHAIN' else (120, 206, 255)
            for x, y in ((10, 17.6), (18, 10.4)):
                e = [(x + (u * 0.74 + v * 0.67), y + (-u * 0.67 + v * 0.74)) for u, v in arc_pts(2.6, 0, 3.6, -90, 90) + arc_pts(-2.6, 0, 3.6, 90, 270)]
                q.line(f, 2.1, *e, e[0])
        elif m == 'MAGNET':
            f = (226, 62, 74)
            q.line(f, 5, (7.5, 17), (7.5, 11.5), *arc_pts(14, 11.5, 6.5, 180, 360), (20.5, 17))
            for x in (5, 18):
                q.rect((26, 26, 28), x - 0.4, 15.6, 5.8, 1)
                q.rect(W, x, 16.6, 5, 6)
        elif m == 'PLASMA':
            bg((36, 14, 54), (170, 80, 240))
            for rad, f in ((9.5, (120, 50, 190)), (6.6, (186, 96, 255)), (3.8, (255, 226, 255))):
                q.circ(f, 14, 14, rad)
            for a0 in (20, 140, 260):
                q.line((230, 180, 255), 1.1, *arc_pts(14, 14, 8.6, a0, a0 + 60))
        elif m == 'BLK SENSOR':
            bg()
            q.rect(c, 9.5, 9.5, 9, 9, 0.8)
            for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                x, y = 14 - 9 * sx, 14 - 9 * sy
                q.line(c, 1.5, (x + 4 * sx, y), (x, y), (x, y + 4 * sy))
        elif m == 'TEMP SENSOR':
            bg()
            q.line(c, 5.4, (12.5, 7), (12.5, 18))
            q.circ(c, 12.5, 19, 4.6)
            q.line(tile, 2.6, (12.5, 7), (12.5, 13))
            for y in (7, 10.5, 14):
                q.line(c, 1.3, (18, y), (21, y))
        elif m == 'PRES SENSOR':
            bg()
            q.line(c, 2, *arc_pts(14, 16, 9, 160, 380))
            q.line(W, 1.7, (14, 16), (18.8, 10.2))
            q.circ(W, 14, 16, 2)
        elif m == 'HINGE SENSOR':
            bg()
            q.line(c, 2, (21.5, 7), (6, 21), (23, 21))
            q.line(c, 1.5, *arc_pts(6, 21, 10, -42, 0))
        elif m == 'TIMER':
            bg()
            q.circ(c, 14, 15.2, 8, 1.8)
            q.line(c, 2, (11.5, 4.6), (16.5, 4.6))
            q.line(W, 1.6, (14, 10.8), (14, 15.2), (17.4, 17))
        elif m == 'THRUST PROBE':
            bg()
            q.line(c, 2.4, (5, 14), (20, 14))
            q.poly(c, (16, 7.5), (24, 14), (16, 20.5))
            q.line(c, 1.6, (5, 8.5), (5, 19.5))
        elif m == 'VACUUM':
            for i in range(10):
                q.line((150, 150, 156), 1.5, *arc_pts(14, 14, 10.5, i * 36, i * 36 + 18, 4))
        elif m == 'WATER' or m in G_LIQ_MATS:
            bg()
            if m == 'DRY ICE':
                q.poly(c, *[(14 + 8.6 * math.cos(math.radians(30 + i * 60)), 14 + 8.6 * math.sin(math.radians(30 + i * 60))) for i in range(6)])
                for i in range(3):
                    an = math.radians(30 + i * 120)
                    q.line(tile, 1.2, (14, 14), (14 + 8.6 * math.cos(an), 14 + 8.6 * math.sin(an)))
            else:
                q.poly(c, *bez((14, 4), (15.5, 9), (20, 14.4)), *arc_pts(14, 17, 6.6, -24, 204), *bez((8, 14.4), (12.5, 9), (14, 4)))
                q.line((255, 255, 255, 190), 1.4, *arc_pts(14, 17, 3.9, 95, 165, 6))
        elif comp and len(comp) == 1 or m == 'AIR':
            bg()
        elif comp:
            # mix: both gases, cut on the diagonal
            bright = lambda g_: tuple(int(v * 215 / max(G_COLOR[g_]) * 0.8 + 40) for v in G_COLOR[g_])
            two = [bright(G_IDX[g_]) for g_ in sorted(comp, key=lambda g_: g_ in ('N2', 'O2'))]
            bg()
            q.poly(two[0], (3, 3), (24, 3), (3, 24))
            q.poly(two[1], (25, 4), (25, 25), (4, 25))
        else:
            bg()
        ic = q.done()
        if m == 'AIR' or comp and len(comp) == 1 and m != 'PLASMA':
            # formula, digits lowered. long ones get smaller letters
            tx = re.findall(r'\d+|[A-Z][a-z]?', 'Air' if m == 'AIR' else next(iter(comp))) if m != 'AIR' else ['Air']
            rows = [tx]
            if len(tx) > 3:
                cut = next(i for i in range(2, len(tx)) if tx[i] in ('H', 'O') and (i > 2 or len(tx) == 4))
                rows = [tx[:cut], tx[cut:]]
            for ri, row in enumerate(rows):
                for px in (13, 12, 11, 10, 9, 8):
                    if px > 11 and len(rows) > 1:
                        continue
                    ts = [font('sansb', px if not t.isdigit() else max(7, int(px * 0.72))).render(t, True, c) for t in row]
                    w = sum(t.get_width() for t in ts)
                    if w <= 22:
                        break
                x, y = 14 - w / 2, 14 if len(rows) == 1 else (8.5, 18.5)[ri]
                for t, im in zip(row, ts):
                    ic.blit(im, (round(x), round(y - im.get_height() / 2) + (2 if t.isdigit() else 0)))
                    x += im.get_width()
        return ic

    def draw_chrome(self, surf):
        W, H = surf.get_size()
        mp = pygame.mouse.get_pos()
        app = self.app
        rp = self.right_rect
        # right panel
        pygame.draw.rect(surf, PANEL, rp)
        pygame.draw.line(surf, PANEL_LINE, (rp.x, rp.y), (rp.x, rp.bottom))
        surf.blit(app.ui_h.render('Tools', True, TEXT), (rp.x + 14, rp.y + 8))
        tools, size, search, area = self.g_geom()
        for r, t in tools:
            on = t == self.tool
            hov = r.collidepoint(mp)
            rrect(surf, ON if on else (CARD_HI if hov else CARD), r, border_radius=3)
            app.draw_icon(surf, t.lower(), pygame.Rect(r.x + 4, r.y, 20, r.h), INK if on else TEXT_DIM)
            s_ = (app.ui_b if on else app.ui).fit(t.title(), INK if on else TEXT, r.w - 32)
            surf.blit(s_, s_.get_rect(midleft=(r.x + 28, r.centery)))
        s_ = app.ui_s.render('Brush size', True, TEXT_DIM)
        surf.blit(s_, (rp.x + 14, size[1].centery - s_.get_height() // 2))
        for r, ic in ((size[0], 'minus'), (size[2], 'plus')):
            rrect(surf, CARD_HI if r.collidepoint(mp) else CARD, r, border_radius=3)
            rrect(surf, PANEL_LINE, r, 1, border_radius=3)
            app.draw_icon(surf, ic, r, TEXT)
        s_ = app.ui.render(str(self.size), True, TEXT)
        surf.blit(s_, s_.get_rect(center=size[1].center))
        rrect(surf, BG, search, border_radius=3)
        rrect(surf, ON if self.search_focus else PANEL_LINE, search, 1, border_radius=3)
        if self.search or self.search_focus:
            s_ = app.ui.render(app.ui.tail(self.search, search.w - 42) + ('|' if self.search_focus and (pygame.time.get_ticks() // 450) % 2 == 0 else ''), True, TEXT)
        else:
            s_ = app.ui.fit('Search materials', TEXT_DIM, search.w - 36)
        app.draw_icon(surf, 'search', pygame.Rect(search.x + 5, search.y, 20, search.h), TEXT_DIM)
        surf.blit(s_, (search.x + 28, search.centery - s_.get_height() // 2))
        rows, total = self.pal_clamp()
        old = surf.get_clip()
        surf.set_clip(area.clip(old))
        for row in rows:
            r = row['rect'].move(area.x, area.y - self.pal_scroll)
            if r.bottom < area.y or r.top > area.bottom:
                continue
            if row['t'] == 'hdr':
                app.draw_icon(surf, 'open' if row['open'] else 'shut', pygame.Rect(r.x - 3, r.y, 20, r.h), TEXT_DIM)
                s_ = app.ui_s.fit(row['cat'], TEXT_DIM, r.w - 56)
                surf.blit(s_, (r.x + 18, r.centery - s_.get_height() // 2))
                n_ = app.ui_s.render(str(row['n']), True, TEXT_DIM)
                surf.blit(n_, (r.right - n_.get_width() - 4, r.centery - n_.get_height() // 2))
                continue
            m = row['mat']
            on = m == self.mat
            hov = r.collidepoint(mp) and area.collidepoint(mp)
            rrect(surf, ACTIVE if on else (CARD_HI if hov else CARD), r, border_radius=3)
            if on or hov:
                rrect(surf, ON if on else PART_LINE, r, 1, border_radius=3)
            ic = self.mat_icon(m)
            surf.blit(ic, ic.get_rect(center=(r.x + 19, r.centery)))
            nm = self.mat_nice(m)
            s_ = app.ui_s.fit(nm, TEXT if on or hov else (196, 196, 202), r.w - 44)
            surf.blit(s_, s_.get_rect(midleft=(r.x + 38, r.centery)))
        surf.set_clip(old)
        if total > area.h:
            th = max(24, int(area.h * area.h / total))
            ty = area.y + int((area.h - th) * self.pal_scroll / max(1, total - area.h))
            rrect(surf, PANEL_LINE, (rp.right - 5, ty, 3, th), border_radius=2)
        ct = app.ui_s.fit(BRAND, TEXT_DIM, rp.w - 28, 0.6)
        surf.blit(ct, (rp.x + 14, rp.bottom - 20))
        # top bar
        top = pygame.Rect(0, 0, W, TOPH)
        pygame.draw.rect(surf, PANEL, top)
        pygame.draw.line(surf, PANEL_LINE, (0, top.bottom - 1), (top.right, top.bottom - 1))
        if W >= BRAND_W:
            draw_brand(surf, top)
        sim = self.sim
        app.draw_groups(surf, self.g_top(W))
        for r, act, label, kind in self.g_top(W):
            icon = {'pause': 'pause', 'step': 'step', 'minus': 'minus', 'plus': 'plus', 'help': 'help'}.get(kind)
            active = (kind == 'pause' and self.paused) or (act == 'gravity' and sim.gravity) or (act == 'smooth' and self.smooth) \
                or (act == 'view' and self.view) or (kind == 'help' and self.help_open) or (act == 'edges' and self.world_open) or (act == 'sound' and not app.gas_opts['mute'])
            app.draw_btn(surf, r, label, 'toggle' if kind == 'toggle' else kind, mp, active, icon)
        lo_x = sim.wx
        left = [('Paused', SEL) if self.paused else (f'{self.sps:.0f} steps/s', TEXT), (f'x {lo_x:,} to {lo_x + GW:,}', TEXT_DIM)]
        left += [(q, TEXT_DIM) for q in self.world_note().split('   ') if q]
        if self.gpu:
            left.append(('gpu' if self.on_gpu else 'cpu', TEXT_DIM))
        if self.sym:
            left.append(('mirror ' + 'xyb'[self.sym - 1], SEL))
        app.draw_status(surf, pygame.Rect(0, H - STATH, self.view_rect.w, STATH), left, [(self.hover, TEXT)] if self.hover else [])
        # world edges
        for r, d_ in self.edge_buttons():
            hov = r.collidepoint(mp)
            rrect(surf, CARD_HI if hov else PANEL, r, border_radius=3)
            rrect(surf, PART_LINE if hov else PANEL_LINE, r, 1, border_radius=3)
            sg = 1 if d_ > 0 else -1
            app.draw_icon(surf, 'right' if sg > 0 else 'left', r, TEXT if hov else TEXT_DIM)
        # selection actions
        for r, act, lab in self.sel_buttons():
            hov = r.collidepoint(mp)
            hot = act == 'phys'
            rrect(surf, ON if hot else (CARD_HI if hov else PANEL), r, border_radius=3)
            rrect(surf, ON if hot else PART_LINE, r, 1, border_radius=3)
            s_ = app.ui.fit(lab, INK if hot else TEXT, r.w - 10)
            surf.blit(s_, s_.get_rect(center=r.center))
        if self.world_open:
            self.draw_world(surf)
        # toast
        msg, until = app.toast
        if msg and time.time() < until:
            app.draw_toast(surf, self.view_rect.centerx, self.world_rc.bottom + 10 if self.world_open else TOPH + 12, self.view_rect.w - 24)
        if self.help_open:
            self.draw_ghelp(surf)

    def draw_ghelp(self, surf):
        W, H = surf.get_size()
        app = self.app
        dim = pygame.Surface((W, H), pygame.SRCALPHA)
        dim.fill((*DIM, 150))
        surf.blit(dim, (0, 0))
        lines = G_HELP
        half = (len(lines) + 1) // 2
        bw, bh = min(W - 24, 700), 62 + half * 22 + 40
        box = pygame.Rect(0, 0, bw, bh)
        box.center = (W // 2, H // 2)
        rrect(surf, PANEL, box, border_radius=4)
        rrect(surf, PART_LINE, box, 1, border_radius=4)
        t = app.ui_h.render('Keys', True, TEXT)
        surf.blit(t, (box.x + 24, box.y + 18))
        for i, ln in enumerate(lines):
            col, row = divmod(i, half)
            cw = (bw - 48) // 2
            key, _, what = ln.partition(' = ')
            x, y, kw = box.x + 24 + col * cw, box.y + 58 + row * 22, int(cw * 0.36)
            surf.blit(app.ui.fit(key, TEXT, kw - 8), (x, y))
            surf.blit(app.ui_s.fit(what, TEXT_DIM, cw - kw - 12), (x + kw, y + 1))
        t = app.ui_s.render('click anywhere to close', True, TEXT_DIM)
        surf.blit(t, (box.x + 24, box.bottom - 28))

    # masks over the padded grid
    def seg_mask(self, a, b, r):
        ax, ay, bx, by = a[0] + 1, a[1] + 1, b[0] + 1, b[1] + 1
        X, Y = self.sim.X, self.sim.Y
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        if l2 == 0:
            d2 = (X - ax) ** 2 + (Y - ay) ** 2
        else:
            t = np.clip(((X - ax) * dx + (Y - ay) * dy) / l2, 0, 1)
            d2 = (X - ax - t * dx) ** 2 + (Y - ay - t * dy) ** 2
        return (d2 <= r * r + 0.5) & ~self.sim.ring

    def rect_mask(self, a, b, outline):
        x0, x1 = sorted((a[0] + 1, b[0] + 1))
        y0, y1 = sorted((a[1] + 1, b[1] + 1))
        m = np.zeros(self.sim.solid.shape, bool)
        m[x0:x1 + 1, y0:y1 + 1] = True
        if outline:
            t = max(1, self.size)
            m[x0 + t:x1 + 1 - t, y0 + t:y1 + 1 - t] = False
        return m & ~self.sim.ring

    def flood(self, c):
        sol = self.sim.solid
        start = (c[0] + 1, c[1] + 1)
        m = np.zeros(sol.shape, bool)
        if sol[start]:
            return m
        q = deque([start])
        m[start] = True
        W2, H2 = sol.shape
        while q:
            x, y = q.popleft()
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 1 <= nx < W2 - 1 and 1 <= ny < H2 - 1 and not m[nx, ny] and not sol[nx, ny]:
                    m[nx, ny] = True
                    q.append((nx, ny))
        return m

    def mirror(self, m):
        if not self.sym:
            return m
        out = m.copy()
        if self.sym in (1, 3):
            out |= m[::-1, :]
        if self.sym in (2, 3):
            out |= m[:, ::-1]
        if self.sym == 3:
            out |= m[::-1, ::-1]
        return out & ~self.sim.ring

    def flood_erase(self, c):
        # erase tool + FILL: wipes the whole connected chunk under the cursor (all linked solids, or the gas pocket)
        sim = self.sim
        start = (c[0] + 1, c[1] + 1)
        solid_hit = sim.kind[start] > 0 or sim.cogmask[start]
        m = np.zeros(sim.kind.shape, bool)
        q = deque([start])
        m[start] = True
        while q:
            x, y = q.popleft()
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 1 <= nx < sim.W2 - 1 and 1 <= ny < sim.H2 - 1 and not m[nx, ny]:
                    here = sim.kind[nx, ny] > 0
                    if here == solid_hit and (here or not sim.solid[nx, ny]):
                        m[nx, ny] = True
                        q.append((nx, ny))
        if solid_hit:
            sim.erase(self.mirror(m))
        else:
            sim.drain(self.mirror(m), 0.0)
        self.dirty = True

    def apply(self, mask, amount, erase=False):
        mask = self.mirror(mask)
        sim = self.sim
        if erase or self.tool == 'ERASE':
            sim.erase(mask)
        elif self.mat in G_SOLID_MATS:
            link = -1
            if self.link_sensor and self.mat in G_LINK_MATS:
                link = self.link_sensor[0] * sim.H2 + self.link_sensor[1]
            sim.set_solid(mask, G_SOLID_MATS[self.mat], link)
        elif self.mat in G_SENSOR_TYPES or self.mat in ('LINK', 'THRUST PROBE') + G_MECH:
            pass        # sensors and links are placed one click at a time
        elif self.mat in ('BLOCK', 'METAL BLOCK'):
            self.app.say('draw blocks with RECT')
        elif self.mat in ('HEAT BRUSH', 'COOL BRUSH'):
            m = mask & ~sim.solid
            d = amount * 400 * (1 if self.mat == 'HEAT BRUSH' else -1)
            pl = sim.n[G_IDX['PLASMA']][m] > 1e-2
            if d > 0:       # plasma takes a lot more heat than normal gas
                sim.T[m] = np.minimum(sim.T[m] + np.where(pl, d * 4, d), np.where(pl, G_PL_MAX, 5000))
            else:           # gets finer the colder it is, so liquid helium temperatures are reachable
                sim.T[m] = np.maximum(sim.T[m] - np.minimum(-d, 0.15 * sim.T[m]), G_TMIN)
                sim.cryT[m] = np.minimum(sim.cryT[m], sim.T[m])
        elif self.mat == 'VACUUM':
            sim.drain(mask, 0.5 if amount < 1 else 0.0)
        elif self.mat in G_LIQ_MATS:
            sim.add_cryo(mask, G_LIQ_MATS[self.mat], amount * 60)
        elif self.mat == 'WATER':
            m = mask & ~sim.solid
            sim.liq[m] = np.minimum(G_LIQ_CAP, sim.liq[m] + amount * 6)
        else:
            sim.add_gas(mask, dict(G_MATS)[self.mat], amount)
        self.dirty = True

    # input
    def handle(self, e):
        # returns 'quit' when esc should close the game
        if self.chrome_event(e):
            return None
        if e.type == pygame.KEYDOWN:
            k = e.key
            ctrl = bool(e.mod & pygame.KMOD_CTRL)
            shift = bool(e.mod & pygame.KMOD_SHIFT)
            if k == pygame.K_ESCAPE:
                if self.drag:
                    self.drag = None
                elif self.cog_prev:
                    self.cog_prev = None
                elif self.pasting:
                    self.pasting = False
                elif self.sel:
                    self.sel = None
                elif self.link_sensor or self.link_target or self.rod_first or self.chain_first:
                    self.link_sensor = self.link_target = self.rod_first = self.chain_first = None
                    self.app.say('stopped linking')
                else:
                    return 'quit'
            elif k == pygame.K_TAB:
                self.save()
                self.app.mode = 'circuit'
            elif ctrl and shift and k == pygame.K_DELETE:
                self.sim.clear()
                self.dirty = True
            elif ctrl and k == pygame.K_c:
                if self.sel:
                    (ax, ay), (bx, by) = self.sel
                    self.clip = self.sim.copy_region(ax + 1, ay + 1, bx + 1, by + 1)
                    self.app.say(f"copied {self.clip['w']} x {self.clip['h']}, ctrl+v to paste")
                else:
                    self.app.say('use the SELECT tool first')
            elif ctrl and k == pygame.K_v:
                if self.clip:
                    self.pasting = True
                    self.app.say('click to paste, esc or rmb to stop')
                else:
                    self.app.say('nothing copied yet')
            elif k == pygame.K_r and not ctrl:
                self.toggle_physics(shift)
            elif k == pygame.K_j and not ctrl:
                self.attach_physics()
            elif k in (pygame.K_LEFT, pygame.K_RIGHT) and not ctrl:
                if self.slide < 0.35:
                    self.world_scroll(-1 if k == pygame.K_LEFT else 1)
            elif k == pygame.K_DELETE and self.sel and not (ctrl and shift):
                self.delete_selection()
            elif k == pygame.K_m:
                self.sym = (self.sym + 1) % 4
                self.app.say(['symmetry off', 'mirror left/right', 'mirror up/down', 'mirror both'][self.sym])
            elif k == pygame.K_k:
                self.sim.starter = True
            elif k == pygame.K_PERIOD:
                if self.paused:
                    self.sim.step()
                    self.sim.move_debris(1, 1 / 60)
            elif k == pygame.K_i:
                hv = self.cell(pygame.mouse.get_pos(), clamp=False)
                if hv:
                    if hv in self.pins:
                        self.pins.remove(hv)
                    elif len(self.pins) < 6:
                        self.pins.append(hv)
            elif k == pygame.K_e:
                self.sim.ignite()
            elif k == pygame.K_SPACE:
                self.paused = not self.paused
            elif k == pygame.K_UP:
                self.speed = min(128 if self.gpu else 32, self.speed * 2)
            elif k == pygame.K_DOWN:
                self.speed = max(1, self.speed // 2)
            elif k == pygame.K_o:
                # open air -> closed box -> empty space -> wind tunnel -> ...
                modes = [m_ for m_, _ in G_EDGES]
                self.set_edges(modes[(modes.index(self.sim.edges()) + 1) % 4])
            elif k == pygame.K_t and not ctrl:
                self.view = (self.view + 1) % len(G_VIEWS)
                self.app.say('view: ' + G_VIEWS[self.view])
            elif k == pygame.K_v and not ctrl:
                self.smooth = not self.smooth
                self.app.say('smooth gas on' if self.smooth else 'smooth gas off')
            elif k == pygame.K_p:
                self.sim.set_valves(True)
            elif k == pygame.K_f and not ctrl:
                self.mag_lock = shift and not self.mag_lock
                self.sim.set_magnets(True if not shift else self.mag_lock)
                if shift:
                    self.app.say('magnets stay on' if self.mag_lock else 'magnets off')
            elif k == pygame.K_n and not ctrl:
                self.g_action('sound')
                self.app.say('sound off' if self.app.gas_opts['mute'] else 'sound on')
            elif k == pygame.K_g:
                self.sim.gravity = not self.sim.gravity
                self.sim.update_ambient()
                self.dirty = True
            elif k == pygame.K_a:
                self.sim.reset_air()
                self.dirty = True
            elif k == pygame.K_RIGHTBRACKET:
                self.size = min(36, self.size + 1)
            elif k == pygame.K_LEFTBRACKET:
                self.size = max(0, self.size - 1)
        elif e.type == pygame.KEYUP and e.key == pygame.K_p:
            self.sim.set_valves(False)
        elif e.type == pygame.KEYUP and e.key == pygame.K_f:
            self.sim.set_magnets(self.mag_lock)
        elif e.type == pygame.KEYUP and e.key == pygame.K_k:
            self.sim.starter = False
        elif e.type == pygame.MOUSEWHEEL:
            if self.cog_prev:
                self.cog_prev['n'] = max(4, min(60, self.cog_prev['n'] + e.y))
            elif not self.in_view(pygame.mouse.get_pos()):
                pass
            elif pygame.key.get_mods() & pygame.KMOD_CTRL:
                self.zoom_at(pygame.mouse.get_pos(), e.y)
            else:
                self.size = max(0, min(36, self.size + e.y))
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 2:
            if self.in_view(e.pos) and self.zcs is not None:
                self.pan_from = (e.pos, self.panx, self.pany)
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 2:
            self.pan_from = None
        elif e.type == pygame.MOUSEMOTION and self.pan_from:
            (mx, my), px, py = self.pan_from
            self.panx = px + e.pos[0] - mx
            self.pany = py + e.pos[1] - my
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button in (1, 3):
            if not self.in_view(e.pos):
                return None
            c = self.cell(e.pos)
            if self.pasting:
                if e.button == 1:
                    if self.sim.paste(self.clip, c[0] + 1, c[1] + 1):
                        self.dirty = True
                    else:
                        self.app.say("doesn't fit there")
                else:
                    self.pasting = False
                return None
            erase = e.button == 3
            key = (c[0] + 1, c[1] + 1)
            sn = self.sim.sensors.get(key)
            kd = int(self.sim.kind[key])
            fx = (e.pos[0] - self.x0) / self.cs + 1
            fy = (e.pos[1] - self.y0) / self.cs + 1
            if self.cog_prev:
                cp_ = self.cog_prev
                if e.button == 1:
                    if any([self.sim.add_cog(px, py, cp_['R'], cp_['tl'], cp_['n']) for px, py in self.sim.mirror_pts(cp_['x'], cp_['y'], self.sym)]):
                        self.dirty = True
                        self.app.say(f"cog: {cp_['n']} teeth")
                    else:
                        self.app.say('a shaft is already there')
                self.cog_prev = None
                return None
            if self.mat == 'COG' and not erase and self.tool != 'SELECT':
                self.drag = dict(start=c, cur=c, last=c, erase=False, tool='COG')
                return None
            if self.tool == 'SELECT' and not erase:
                self.drag = dict(start=c, cur=c, last=c, erase=False, tool='SELECT')
                return None
            if not erase and self.tool != 'ERASE':
                if self.mat == 'SHAFT':
                    self.drag = dict(start=c, cur=c, last=c, erase=False, tool='SHAFT')
                    return None
                if self.mat == 'HINGE':
                    self.app.say(self.sim.add_hinge(fx, fy))
                    self.dirty = True
                    return None
                if self.mat == 'ROD':
                    h = self.sim.near_hinge(fx, fy)
                    if h is None:
                        self.app.say('click a hinge')
                    elif self.rod_first is None:
                        self.rod_first = h
                        self.app.say('now click the other hinge (esc to cancel)')
                    else:
                        if self.sim.add_rod(self.rod_first, h):
                            self.app.say('rod connected')
                            self.dirty = True
                        else:
                            self.app.say('pick a different hinge')
                        self.rod_first = None
                    return None
                if self.mat == 'WHEEL':
                    self.app.say(self.sim.toggle_wheel(fx, fy))
                    self.dirty = True
                    return None
                if self.mat == 'CHAIN':
                    sh_ = self.sim.near_shaft(fx, fy)
                    if sh_ is None:
                        self.app.say('click a shaft or cog')
                    elif self.chain_first is None:
                        self.chain_first = sh_
                        self.app.say('now click the other shaft (esc to cancel)')
                    else:
                        self.app.say(self.sim.add_chain(self.chain_first, sh_))
                        self.chain_first = None
                        self.dirty = True
                    return None
                if self.mat == 'LINK':
                    if kd == G_LINK:
                        lk = self.sim.glinks.get(key)
                        if lk:
                            lk['id'] = lk['id'] % 16 + 1
                            self.link_id = lk['id']
                            self.dirty = True
                            self.app.say(self.sim.describe(*key))
                    elif sn or kd in G_LINKABLE:
                        self.link_target = key
                        self.app.say('now place a link cell, it connects to this (esc to stop)')
                    elif self.link_target is None:
                        self.app.say('click a sensor, valve, igniter or magnet first, then place the link')
                    elif not self.sim.add_link(key[0], key[1], self.link_id, self.link_target):
                        self.app.say('links go on empty cells')
                    else:
                        self.dirty = True
                        self.app.say(f'link {self.link_id} placed (click it to change the id)')
                    return None
                if kd >= G_FILTER and kd != G_LINK and G_SOLID_MATS.get(self.mat) == kd and kd != G_VENT:
                    self.app.say(self.sim.cycle(key[0], key[1]))
                    self.dirty = True
                    return None
                if sn and self.mat in G_LINK_MATS:
                    # click a sensor first, then whatever valves / igniters you draw follow it
                    if self.link_sensor == key:
                        self.link_sensor = None
                        self.app.say('stopped linking')
                    else:
                        self.link_sensor = key
                        self.app.say(f'new {self.mat.lower()}s will follow this sensor (esc to stop)')
                    return None
                if sn and G_SENSOR_TYPES.get(self.mat) == sn['type']:
                    # clicking a sensor with its own type picked tweaks it
                    if sn['type'] == 'timer' and pygame.key.get_mods() & pygame.KMOD_CTRL:
                        sn['dir'] = (sn['dir'] + 1) % 4
                    elif sn['type'] == 'timer':
                        sn['level'] = (sn['level'] + 1) % 5
                    elif sn['type'] in ('block', 'hinge'):
                        sn['dir'] = (sn['dir'] + 1) % 4
                    else:
                        sn['level'] = (sn['level'] + 1) % 5
                    self.dirty = True
                    self.app.say(self.sim.info(*c))
                    return None
                if self.mat == 'THRUST PROBE':
                    self.app.say(self.sim.add_probe(key[0], key[1]))
                    self.dirty = True
                    return None
                if self.mat in G_SENSOR_TYPES:
                    if not self.sim.add_sensor(key[0], key[1], G_SENSOR_TYPES[self.mat]):
                        self.app.say('sensors go on empty cells')
                    self.dirty = True
                    return None
            if self.tool == 'FILL' and not erase:
                amount = 1.0
                self.apply(self.flood(c), amount)
                return None
            if erase and self.tool == 'FILL':
                self.flood_erase(c)
                return None
            # erasing (right click) uses the selected tool: line erases a line, rect a filled box
            self.drag = dict(start=c, cur=c, last=c, erase=erase,
                             tool=self.tool if erase and self.tool in ('LINE', 'RECT') else ('BRUSH' if erase else self.tool))
        elif e.type == pygame.MOUSEMOTION and self.cog_prev:
            cp_ = self.cog_prev
            fx = (e.pos[0] - self.x0) / self.cs + 1
            fy = (e.pos[1] - self.y0) / self.cs + 1
            cp_['tl'] = max(1.0, min(14.0, math.hypot(fx - cp_['x'], fy - cp_['y']) - cp_['R']))
        elif e.type == pygame.MOUSEMOTION and self.drag:
            self.drag['cur'] = self.cell(e.pos)
        elif e.type == pygame.MOUSEBUTTONUP and self.drag and e.button in (1, 3):
            d, self.drag = self.drag, None
            if d['tool'] == 'COG':
                (ax, ay), (bx, by) = d['start'], d['cur']
                R = max(3.0, math.hypot(bx - ax, by - ay))
                self.cog_prev = dict(x=ax + 1.5, y=ay + 1.5, R=R, tl=3.0, n=max(4, int(2 * math.pi * R / 4)))
                self.app.say('move out for tooth length, wheel = tooth count, click to place')
            elif d['tool'] == 'SHAFT':
                (ax, ay), (bx, by) = d['start'], d['cur']
                R = math.hypot(bx - ax, by - ay)
                if any([self.sim.add_shaft(px, py, R) for px, py in self.sim.mirror_pts(ax + 1.5, ay + 1.5, self.sym)]):
                    self.app.say(f'shaft, radius {max(3, R):.0f}: bigger = heavier flywheel')
                    self.dirty = True
            elif d['tool'] == 'SELECT':
                self.sel = (d['start'], d['cur'])
            elif d['tool'] == 'LINE':
                self.apply(self.seg_mask(d['start'], d['cur'], self.size), 1.0, erase=d['erase'])
            elif d['tool'] == 'RECT':
                if d['erase']:
                    self.apply(self.rect_mask(d['start'], d['cur'], False), 1.0, erase=True)
                elif self.mat in ('BLOCK', 'METAL BLOCK'):
                    mt = self.mat != 'BLOCK'
                    (ax, ay), (bx, by) = d['start'], d['cur']
                    if not self.sim.add_body(ax + 1, ay + 1, bx + 1, by + 1, mt):
                        self.app.say('block needs empty space')
                    W2, H2 = self.sim.W2, self.sim.H2
                    if self.sym in (1, 3):
                        self.sim.add_body(W2 - 1 - (ax + 1), ay + 1, W2 - 1 - (bx + 1), by + 1, mt)
                    if self.sym in (2, 3):
                        self.sim.add_body(ax + 1, H2 - 1 - (ay + 1), bx + 1, H2 - 1 - (by + 1), mt)
                    if self.sym == 3:
                        self.sim.add_body(W2 - 1 - (ax + 1), H2 - 1 - (ay + 1), W2 - 1 - (bx + 1), H2 - 1 - (by + 1), mt)
                    self.dirty = True
                else:
                    solid = self.mat in G_SOLID_MATS
                    self.apply(self.rect_mask(d['start'], d['cur'], solid), 1.0)
        return None

    def attach_physics(self):
        if not self.sel:
            self.app.say('select the new parts (touching the physics object), then J')
            return
        (ax, ay), (bx, by) = self.sel
        err = self.sim.attach_frame(ax + 1, ay + 1, bx + 1, by + 1)
        self.app.say(err or 'attached, it rides along now')
        if not err:
            self.sel = None
        self.dirty = True

    def toggle_physics(self, shift=False):
        if not self.sel:
            self.app.say('use the SELECT tool on something first, then R')
            return
        (ax, ay), (bx, by) = self.sel
        sim = self.sim
        n = sim.release_frames(ax + 1, ay + 1, bx + 1, by + 1) + sim.release_rbodies(ax + 1, ay + 1, bx + 1, by + 1)
        if n:
            self.app.say('physics off')
            self.sel = None
        else:
            rb = None if shift else sim.make_rbody(ax + 1, ay + 1, bx + 1, by + 1)
            if rb:
                self.app.say('free body: it falls, tumbles and spins (R again to freeze it)')
                self.sel = None
            else:
                err = sim.make_frame(ax + 1, ay + 1, bx + 1, by + 1)
                self.app.say(err or 'physics object: shafts, blocks and gas inside ride along (R again to turn it off)')
                if not err:
                    self.sel = None
        self.dirty = True

    def update(self, dt):
        if self.sel and self.tool != 'SELECT' and not self.pasting:
            self.sel = None         # the selection box goes away once you pick another tool
        d = self.drag
        if d and d['tool'] in ('BRUSH', 'ERASE'):
            # brush paints every frame it's held, so holding gas pumps pressure up
            self.apply(self.seg_mask(d['last'], d['cur'], self.size), 0.12, erase=d['erase'])
            d['last'] = d['cur']
        if not self.paused:
            done = self.run_sim()
            self.sim.move_debris(done, dt)
            self.move_smoke(done)
            op = self.app.gas_opts
            self.audio.vol = 0.0 if op['mute'] else op['vol'] ** 1.5
            if self.app.mode == 'gas':
                self.audio.feed(self.sim, done)
            fd = self.sim.follow_frame() if self.sim.frames else 0
            if fd:
                self.start_slide(fd)
                self.smoke = self.smoke - np.array([G_SLAB * fd, 0], np.float32)
                self.pins = [(x - G_SLAB * fd, y) for (x, y) in self.pins if 0 <= x - G_SLAB * fd < GW]
                self.hist = {}
                self.sel = None
            while self.sim.news:
                self.app.say(self.sim.news.pop(0))
            self.hist_n += 1
            if self.pins and self.hist_n % 4 == 0:
                for pc in self.pins:
                    x, y = pc[0] + 1, pc[1] + 1
                    tot = float(self.sim.n[:, x, y].sum())
                    T_ = float(self.sim.T[x, y])
                    h = self.hist.setdefault(pc, deque(maxlen=200))
                    h.append((tot * T_ / 293, T_ - 273))
            self._steps += done
            if time.time() - self._t0 >= 1.0:
                self.sps = self._steps / (time.time() - self._t0)
                self._steps, self._t0 = 0, time.time()
            self.dirty = True

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self.sim.save(self.path)
            self.sim.save_world(self.world_path)
        except OSError as err:
            print('gas save failed:', err)
        self.dirty = False
        self.last_save = time.time()

    def autosave(self):
        if self.dirty and time.time() - self.last_save >= 10:
            self.save()

    def smooth_img(self, arr, vx0, vx1, vy0, vy1):
        # gas colors are blended between cells (only with other gas cells, so nothing bleeds through a wall),
        # parts like walls, valves and blocks keep their sharp cell edges
        sim, cs = self.sim, self.cs
        w, h = vx1 - vx0, vy1 - vy0
        obj = (sim.kind[1 + vx0:1 + vx1, 1 + vy0:1 + vy1] > 0) | sim.solid[1 + vx0:1 + vx1, 1 + vy0:1 + vy1]
        gas = ~obj
        # parts get the average color of the gas next to them first, so the blend near them stays gas-colored
        f = arr.astype(np.float32)
        g = gas.astype(np.float32)
        acc = np.zeros_like(f)
        cnt = np.zeros(g.shape, np.float32)
        for sl_d, sl_s in (((slice(1, None), slice(None)), (slice(None, -1), slice(None))),
                           ((slice(None, -1), slice(None)), (slice(1, None), slice(None))),
                           ((slice(None), slice(1, None)), (slice(None), slice(None, -1))),
                           ((slice(None), slice(None, -1)), (slice(None), slice(1, None)))):
            acc[sl_d] += f[sl_s] * g[sl_s][..., None]
            cnt[sl_d] += g[sl_s]
        fill = acc / np.maximum(cnt, 1)[..., None]
        base = np.where(gas[..., None], f, fill).astype(np.uint8)
        img = pygame.transform.smoothscale(pygame.surfarray.make_surface(base), (w * cs, h * cs))
        if obj.any():
            key = (255, 0, 255)
            solid_arr = np.where(obj[..., None], arr, np.array(key, np.uint8))
            top = pygame.transform.scale(pygame.surfarray.make_surface(solid_arr), (w * cs, h * cs))
            top.set_colorkey(key)
            img.blit(top, (0, 0))
        return img

    def smooth_objects(self, surf):
        # blocks and physics objects move in whole cells inside the sim, but are drawn where they really are:
        # the picture of the object is lifted off the grid and put back shifted by its sub-cell offset
        sim, cs = self.sim, self.cs
        sw, sh_ = surf.get_size()
        objs = [(f['x0'], f['y0'], f['w'], f['h'], f['fx'], f['fy']) for f in sim.frames]
        for b in sim.bodies:
            if sim.frame_at(b['x'] + b['w'] / 2.0, b['y'] + b['h'] / 2.0, 0) is None:
                bx_, by_ = b['fx'], b['fy']
                if bx_ and sim.body_blocked(b, 1 if bx_ > 0 else -1, 0):
                    bx_ = 0.0       # never draw a block sunk into the wall it's pushing on
                if by_ and sim.body_blocked(b, 0, 1 if by_ > 0 else -1):
                    by_ = 0.0
                objs.append((b['x'], b['y'], b['w'], b['h'], bx_, by_))
        for cx, cy, w, h, fx, fy in objs:
            if abs(fx) < 0.02 and abs(fy) < 0.02:
                continue
            R = pygame.Rect(self.x0 + int((cx - 1) * cs), self.y0 + int((cy - 1) * cs), w * cs, h * cs)
            if not R.inflate(2 * cs, 2 * cs).colliderect((0, 0, sw, sh_)):
                continue
            spr = pygame.Surface(R.size)
            spr.blit(surf, (0, 0), R)
            ox, oy = int(round(fx * cs)), int(round(fy * cs))
            # the strip the object leaves behind gets the gas colors from just outside of it
            empty = (5, 5, 6)
            if ox:
                col_x = R.x - 1 if ox > 0 else R.right
                sx0 = R.x if ox > 0 else R.right - abs(ox)
                ncx = cx - 1 if ox > 0 else cx + w
                for r_ in range(h):
                    if not (0 <= col_x < sw):
                        continue
                    # a wall next door is not what's behind the block, so only copy gas colours
                    if 0 <= ncx < sim.W2 and 0 <= cy + r_ < sim.H2 and sim.solid[ncx, cy + r_]:
                        surf.fill(empty, (sx0, R.y + r_ * cs, abs(ox), cs))
                    else:
                        line = pygame.Surface((1, cs))
                        line.blit(surf, (0, 0), (col_x, R.y + r_ * cs, 1, cs))
                        surf.blit(pygame.transform.scale(line, (abs(ox), cs)), (sx0, R.y + r_ * cs))
            if oy:
                row_y = R.y - 1 if oy > 0 else R.bottom
                sy0 = R.y if oy > 0 else R.bottom - abs(oy)
                ncy = cy - 1 if oy > 0 else cy + h
                for c_ in range(w):
                    if not (0 <= row_y < sh_):
                        continue
                    if 0 <= cx + c_ < sim.W2 and 0 <= ncy < sim.H2 and sim.solid[cx + c_, ncy]:
                        surf.fill(empty, (R.x + c_ * cs, sy0, cs, abs(oy)))
                    else:
                        line = pygame.Surface((cs, 1))
                        line.blit(surf, (0, 0), (R.x + c_ * cs, row_y, cs, 1))
                        surf.blit(pygame.transform.scale(line, (cs, abs(oy))), (R.x + c_ * cs, sy0))
            surf.blit(spr, (R.x + ox, R.y + oy))

    def draw_rbodies(self, surf):
        sim, cs = self.sim, self.cs
        for rb in sim.rbs:
            key = (id(rb), cs)
            spr = self.rb_spr.get(key)
            if spr is None:
                S = int((rb['r'] + 2) * 2 * cs)
                spr = pygame.Surface((S, S), pygame.SRCALPHA)
                ii, jj = np.nonzero(rb['grid'] >= 0)
                for a, b, i in zip(ii.tolist(), jj.tolist(), rb['grid'][ii, jj].tolist()):
                    spr.fill(tuple(int(v) for v in rb['col'][i]),
                             (S // 2 + int(round((a - rb['cmx'] + 0.5 - 0.5) * cs)) - 0, S // 2 + int(round((b - rb['cmy'] + 0.5 - 0.5) * cs)), cs + 1, cs + 1))
                if len(self.rb_spr) > 64:
                    self.rb_spr.clear()
                self.rb_spr[key] = spr
            rot = pygame.transform.rotozoom(spr, -math.degrees(rb['th']), 1.0)
            c = (self.x0 + int((rb['x'] - 1) * cs), self.y0 + int((rb['y'] - 1) * cs))
            surf.blit(rot, rot.get_rect(center=c))

    def draw_chain(self, surf, ch, scr):
        sim, cs = self.sim, self.cs
        a, b = ch['a'], ch['b']
        oa, ob = sim.foff(a['x'], a['y']), sim.foff(b['x'], b['y'])
        A = scr(a['x'], a['y'], oa)
        B = scr(b['x'], b['y'], ob)
        ra, rb = (a['R'] + a.get('tl', 0) / 2 + 0.6) * cs, (b['R'] + b.get('tl', 0) / 2 + 0.6) * cs
        dx, dy = B[0] - A[0], B[1] - A[1]
        L = math.hypot(dx, dy)
        if L < abs(ra - rb) + 2:
            return
        phi = math.atan2(dy, dx)
        al = math.acos((ra - rb) / L)
        gap = max(5, cs + 2)
        for sgn in (1, -1):
            n = phi + sgn * al
            cn, sn = math.cos(n), math.sin(n)
            p1 = (A[0] + ra * cn, A[1] + ra * sn)
            p2 = (B[0] + rb * cn, B[1] + rb * sn)
            pygame.draw.line(surf, (24, 26, 32), p1, p2, max(4, cs))
            pygame.draw.line(surf, (150, 156, 170), p1, p2, 2)
            ln = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if ln < 2:
                continue
            ux, uy = (p2[0] - p1[0]) / ln, (p2[1] - p1[1]) / ln
            off = (a['th'] * sim.cpitch(a) * cs * sgn) % gap
            t = off
            while t < ln:
                q = (p1[0] + ux * t, p1[1] + uy * t)
                pygame.draw.circle(surf, (210, 214, 224), (int(q[0]), int(q[1])), 2)
                t += gap
        for sh, P, r_ in ((a, A, ra), (b, B, rb)):
            pygame.draw.circle(surf, (150, 156, 170), P, int(r_), 1)

    # drawing
    def draw(self, surf):
        W, H = surf.get_size()
        self.layout(W, H)
        surf.fill(BG)
        arr = self.sim.render(self.view)
        cs0 = self.cs
        vr = self.view_rect
        surf.set_clip(vr)
        vx0, vx1 = max(0, (vr.x - self.x0) // cs0), min(GW, -(-(vr.right - self.x0) // cs0))
        vy0, vy1 = max(0, (vr.y - self.y0) // cs0), min(GH, -(-(vr.bottom - self.y0) // cs0))
        arr = np.ascontiguousarray(arr[vx0:vx1, vy0:vy1])
        if self.smooth and cs0 >= 3:
            img = self.smooth_img(arr, vx0, vx1, vy0, vy1)
        else:
            img = pygame.surfarray.make_surface(arr)
            if cs0 != 1:
                img = pygame.transform.scale(img, ((vx1 - vx0) * cs0, (vy1 - vy0) * cs0))
        surf.blit(img, (self.x0 + vx0 * cs0, self.y0 + vy0 * cs0))
        if self.app.gas_opts['outline'] and cs0 >= 2:
            self.draw_outline(surf, vx0, vx1, vy0, vy1)
        self.draw_smoke(surf)
        self.smooth_objects(surf)
        self.draw_rbodies(surf)
        ds = max(2, self.cs)
        for d in self.sim.debris:
            surf.fill(d[5], (self.x0 + int((d[0] - 1) * self.cs), self.y0 + int((d[1] - 1) * self.cs), ds, ds))
        pygame.draw.rect(surf, PANEL_LINE if self.sim.open else SEL,
                         (self.x0 - 1, self.y0 - 1, GW * self.cs + 2, GH * self.cs + 2), 1)
        cs = self.cs
        mp = pygame.mouse.get_pos()
        d = self.drag
        if d and d['tool'] == 'LINE':
            a = (self.x0 + d['start'][0] * cs + cs // 2, self.y0 + d['start'][1] * cs + cs // 2)
            b = (self.x0 + d['cur'][0] * cs + cs // 2, self.y0 + d['cur'][1] * cs + cs // 2)
            pygame.draw.line(surf, SEL, a, b, max(1, (2 * self.size + 1) * cs))
        elif d and d['tool'] in ('RECT', 'SELECT'):
            (ax, ay), (bx, by) = d['start'], d['cur']
            r = pygame.Rect(self.x0 + min(ax, bx) * cs, self.y0 + min(ay, by) * cs,
                            (abs(bx - ax) + 1) * cs, (abs(by - ay) + 1) * cs)
            pygame.draw.rect(surf, SEL, r, 1)
        if self.sym:
            mx_ = self.x0 + GW * cs // 2
            my_ = self.y0 + GH * cs // 2
            if self.sym in (1, 3):
                pygame.draw.line(surf, (90, 120, 160), (mx_, self.y0), (mx_, self.y0 + GH * cs), 1)
            if self.sym in (2, 3):
                pygame.draw.line(surf, (90, 120, 160), (self.x0, my_), (self.x0 + GW * cs, my_), 1)
        # selection, paste ghost, pinned cells
        if self.sel:
            (ax, ay), (bx, by) = self.sel
            pygame.draw.rect(surf, (255, 255, 255), pygame.Rect(self.x0 + min(ax, bx) * cs, self.y0 + min(ay, by) * cs,
                                                                (abs(bx - ax) + 1) * cs, (abs(by - ay) + 1) * cs), 1)
        if self.pasting and self.clip:
            gc = self.cell(mp, clamp=False)
            if gc:
                pygame.draw.rect(surf, (120, 255, 160), pygame.Rect(self.x0 + gc[0] * cs, self.y0 + gc[1] * cs,
                                                                    self.clip['w'] * cs, self.clip['h'] * cs), 1)
        # shafts, rods and hinges
        sim = self.sim
        def scr(px, py, off=(0.0, 0.0)):
            return (int(self.x0 + (px + off[0] - 1) * cs), int(self.y0 + (py + off[1] - 1) * cs))
        def draw_teeth(sh):
            P = 2 * math.pi / sh['teeth']
            fo = sim.foff(sh['x'], sh['y'])
            for i in range(sh['teeth']):
                a0 = sh['th'] + i * P
                a1 = a0 + P / 2
                Ri, Ro = sh['R'] - 0.5, sh['R'] + sh['tl']
                pts = [scr(sh['x'] + Ri * math.cos(a), sh['y'] + Ri * math.sin(a), fo) for a in (a0, a1)] + \
                      [scr(sh['x'] + Ro * math.cos(a), sh['y'] + Ro * math.sin(a), fo) for a in (a1, a0)]
                pygame.draw.polygon(surf, (70, 78, 100), pts)
                pygame.draw.polygon(surf, (150, 160, 182), pts, 1)
        for sh in sim.shafts:
            so = sim.foff(sh['x'], sh['y'])
            c0 = scr(sh['x'], sh['y'], so)
            R = int(sh['R'] * cs)
            if sh.get('teeth'):
                draw_teeth(sh)
            if sh.get('wheel'):
                RT = int((sh['R'] + G_WHEEL_T) * cs)
                pygame.draw.circle(surf, (22, 22, 26), c0, RT)
                pygame.draw.circle(surf, (70, 70, 80), c0, RT, 1)
                for k in range(14):
                    a_ = sh['th'] + k * 2 * math.pi / 14
                    pygame.draw.line(surf, (60, 60, 70), (c0[0] + (R + 1) * math.cos(a_), c0[1] + (R + 1) * math.sin(a_)),
                                     (c0[0] + (RT - 1) * math.cos(a_), c0[1] + (RT - 1) * math.sin(a_)), max(2, cs // 2))
            pygame.draw.circle(surf, (52, 58, 76), c0, R)
            pygame.draw.circle(surf, (150, 160, 182), c0, R, 2)
            for k in range(4):
                a_ = sh['th'] + k * math.pi / 2
                pygame.draw.line(surf, (90, 98, 120), c0, (c0[0] + R * math.cos(a_), c0[1] + R * math.sin(a_)), 1)
            pygame.draw.circle(surf, (150, 160, 182), c0, 3)
            rpm = sh['om'] / (2 * math.pi) * self.sps * 60
            t = self.app.tiny.render(f'{rpm:.0f} rpm', True, (200, 205, 220))
            surf.blit(t, (c0[0] - t.get_width() // 2, c0[1] + R + 3 + (int(G_WHEEL_T * cs) if sh.get('wheel') else 0)))
        for ch in sim.chains:
            self.draw_chain(surf, ch, scr)
        for r in sim.rods:
            pa, pb = sim.hinge_pos(r['a']), sim.hinge_pos(r['b'])
            oa, ob = sim.hoff(r['a']), sim.hoff(r['b'])
            pygame.draw.line(surf, (30, 32, 40), scr(pa[0], pa[1], oa), scr(pb[0], pb[1], ob), max(4, cs + 1))
            pygame.draw.line(surf, (200, 204, 214), scr(pa[0], pa[1], oa), scr(pb[0], pb[1], ob), max(2, cs - 1))
        for h in sim.hinges:
            hp = scr(*sim.hinge_pos(h)[:2], sim.hoff(h))
            pygame.draw.circle(surf, (20, 22, 28), hp, max(4, cs))
            pygame.draw.circle(surf, SEL if h is self.rod_first else (235, 235, 245), hp, max(3, cs - 1))
        if self.cog_prev:
            q = dict(self.cog_prev, th=0.0, teeth=self.cog_prev['n'])
            draw_teeth(q)
            pygame.draw.circle(surf, SEL, scr(q['x'], q['y']), int(q['R'] * cs), 1)
        d_ = self.drag
        if d_ and d_['tool'] in ('SHAFT', 'COG'):
            (ax, ay), (bx, by) = d_['start'], d_['cur']
            pygame.draw.circle(surf, SEL, scr(ax + 1.5, ay + 1.5), int(max(3, math.hypot(bx - ax, by - ay)) * cs), 1)
        if self.chain_first:
            q = self.chain_first
            pygame.draw.circle(surf, SEL, scr(q['x'], q['y'], sim.foff(q['x'], q['y'])), int((q['R'] + 1) * cs), 2)
        # circuit links: line to whatever they're connected to, with their id
        for (x, y), lk in self.sim.glinks.items():
            if lk['tgt'] is None:
                continue
            a = (self.x0 + (x - 1) * cs + cs // 2, self.y0 + (y - 1) * cs + cs // 2)
            b = (self.x0 + (lk['tgt'][0] - 1) * cs + cs // 2, self.y0 + (lk['tgt'][1] - 1) * cs + cs // 2)
            colr = (90, 220, 255) if lk['role'] == 'tx' else (255, 120, 220)
            if lk['on'] or (lk['role'] == 'tx' and (self.sim.sensors.get(lk['tgt']) or {}).get('on')):
                colr = (255, 255, 120)
            pygame.draw.line(surf, colr, a, b, 1)
            t = self.app.tiny.render(str(lk['id']), True, colr)
            surf.blit(t, (a[0] + cs, a[1] - cs - 4))
        if self.link_target:
            tx_, ty_ = self.link_target
            pygame.draw.rect(surf, SEL, (self.x0 + (tx_ - 2) * cs, self.y0 + (ty_ - 2) * cs, cs * 3, cs * 3), 1)
        # sensor ranges and links
        hover = self.cell(mp, clamp=False)
        hkey = (hover[0] + 1, hover[1] + 1) if hover else None
        for (x, y), sn in self.sim.sensors.items():
            sx, sy = self.x0 + (x - 1) * cs + cs // 2, self.y0 + (y - 1) * cs + cs // 2
            if sn['type'] in ('block', 'hinge'):
                dx, dy = G_DIRS[sn['dir']]
                end = (sx + dx * G_SENSE_RANGE * cs, sy + dy * G_SENSE_RANGE * cs)
                pygame.draw.line(surf, G_SENSOR_COLOR['block'] if not sn['on'] else SEL, (sx, sy), end, 1)
            if (x, y) == self.link_sensor or (x, y) == hkey:
                pygame.draw.rect(surf, SEL, (sx - cs, sy - cs, cs * 2 + 1, cs * 2 + 1), 1)
                xs, ys = np.nonzero(self.sim.link == x * self.sim.H2 + y)
                for lx, ly in zip(xs.tolist(), ys.tolist()):
                    r = (self.x0 + (lx - 1) * cs, self.y0 + (ly - 1) * cs, cs, cs)
                    pygame.draw.rect(surf, SEL, r, 1)
        if self.in_view(mp) and self.tool != 'FILL' and not any(r_.collidepoint(mp) for r_, _, _ in self.sel_buttons()):
            rr = max(7, int((self.size + 0.5) * cs))
            pts = [mp]
            if self.sym:
                cx_, cy_ = self.x0 + GW * cs // 2, self.y0 + GH * cs // 2
                if self.sym in (1, 3): pts.append((2 * cx_ - mp[0], mp[1]))
                if self.sym in (2, 3): pts.append((mp[0], 2 * cy_ - mp[1]))
                if self.sym == 3: pts.append((2 * cx_ - mp[0], 2 * cy_ - mp[1]))
            for q in pts:
                pygame.draw.circle(surf, SEL, q, rr, 2)
                pygame.draw.line(surf, SEL, (q[0] - rr - 5, q[1]), (q[0] - rr + 2, q[1]), 2)
                pygame.draw.line(surf, SEL, (q[0] + rr - 2, q[1]), (q[0] + rr + 5, q[1]), 2)
                pygame.draw.line(surf, SEL, (q[0], q[1] - rr - 5), (q[0], q[1] - rr + 2), 2)
                pygame.draw.line(surf, SEL, (q[0], q[1] + rr - 2), (q[0], q[1] + rr + 5), 2)
        # hover readout
        c = self.cell(mp, clamp=False)
        self.hover = self.sim.info(*c) if c and self.in_view(mp) else ''
        if self.view:
            lw, lx, ly = 300, vr.centerx - 150, vr.bottom - 48
            rrect(surf, PANEL, (lx - 22, ly - 28, lw + 44, 66), border_radius=3)
            rrect(surf, PANEL_LINE, (lx - 22, ly - 28, lw + 44, 66), 1, border_radius=3)
            stops = (G_RAMP_P, G_RAMP_T, G_RAMP_S)[self.view - 1]
            strip = ramp(np.linspace(0, 1, lw)[:, None] * np.ones((1, 12)), stops).astype(np.uint8)
            surf.blit(pygame.surfarray.make_surface(strip), (lx, ly))
            pygame.draw.rect(surf, PANEL_LINE, (lx - 1, ly - 1, lw + 2, 14), 1)
            if self.view == 1:
                marks = [(2.0 ** k, f'{2.0 ** k:g}') for k in (-3, 0, 3, 6)]
                posf = lambda a: (math.log2(a) + 3) / 9
                unit = 'atm'
            elif self.view == 2:
                marks = [(t_, f'{t_ - 273}') for t_ in (293, 1000, 2000, 3500, 5000)]
                posf = lambda a: ((a - 200) / 4800) ** 0.7 if a > 200 else 0
                unit = 'C'
            else:
                marks = [(G_UMAX * f_, f'{G_UMAX * f_:.2f}') for f_ in (0, 0.25, 0.5, 1)]
                posf = lambda a: (a / G_UMAX) ** 0.6
                unit = 'cells/step'
            for a, lab in marks:
                mx_ = lx + int(posf(a) * (lw - 1))
                pygame.draw.line(surf, TEXT, (mx_, ly + 12), (mx_, ly + 16), 1)
                t_ = self.app.tiny.render(lab, True, TEXT)
                surf.blit(t_, (mx_ - t_.get_width() // 2, ly + 17))
            t_ = self.app.ui_s.render(f'{G_VIEWS[self.view].title()} ({unit})', True, TEXT)
            surf.blit(t_, (vr.centerx - t_.get_width() // 2, ly - 20))
        # thrust probes
        if self.sim.probes:
            by = vr.y + 10
            for i, ((px_, py_), pr) in enumerate(self.sim.probes.items()):
                fx, fy = pr['f']
                mag = math.hypot(fx, fy)
                sx, sy = self.x0 + (px_ - 1) * cs + cs // 2, self.y0 + (py_ - 1) * cs + cs // 2
                pygame.draw.circle(surf, (255, 170, 60), (sx, sy), max(3, cs // 2 + 1), 1)
                if mag > 0.05:
                    ln = min(110, 14 + mag * 0.6)
                    ex, ey = sx + fx / mag * ln, sy + fy / mag * ln
                    pygame.draw.line(surf, (255, 170, 60), (sx, sy), (ex, ey), 2)
                    ang = math.atan2(fy, fx)
                    for da in (2.6, -2.6):
                        pygame.draw.line(surf, (255, 170, 60), (ex, ey), (ex + 9 * math.cos(ang + da), ey + 9 * math.sin(ang + da)), 2)
                dirs = []
                if abs(fy) > 0.25 * mag:
                    dirs.append('down' if fy > 0 else 'up')
                if abs(fx) > 0.25 * mag:
                    dirs.append('right' if fx > 0 else 'left')
                imp = math.hypot(*pr['imp'])
                gx, gy, gw_, gh_ = vr.x + 10, by, 250, 74
                rrect(surf, PANEL, (gx, gy, gw_, gh_), border_radius=3)
                rrect(surf, PANEL_LINE, (gx, gy, gw_, gh_), 1, border_radius=3)
                surf.blit(self.app.small.fit(f'T{i + 1}  thrust {fmt_force(mag)}  {" + ".join(dirs) or "-"}', (255, 190, 90), gw_ - 12), (gx + 6, gy + 4))
                surf.blit(self.app.tiny.fit(f'peak {fmt_force(pr["peak"])}   impulse {fmt_force(imp * G_STEP_S).replace("N", "N·s")}   (click = reset)', TEXT_DIM, gw_ - 12), (gx + 6, gy + 22))
                h = pr['hist']
                if len(h) > 1:
                    vals = [math.hypot(a_, b_) for a_, b_ in h]
                    hi_ = max(max(vals), 1e-6)
                    pts = [(gx + 6 + k * (gw_ - 12) / (len(vals) - 1), gy + gh_ - 5 - v_ / hi_ * 28) for k, v_ in enumerate(vals)]
                    pygame.draw.lines(surf, (255, 170, 60), False, pts, 1)
                by += gh_ + 6
        # pinned readouts
        for i, pc in enumerate(self.pins):
            px, py = self.x0 + pc[0] * cs + cs // 2, self.y0 + pc[1] * cs + cs // 2
            pygame.draw.line(surf, SEL, (px - 4, py), (px + 4, py), 1)
            pygame.draw.line(surf, SEL, (px, py - 4), (px, py + 4), 1)
            surf.blit(self.app.tiny.render(str(i + 1), True, SEL), (px + 4, py - 14))
        if self.pins:
            lines = [f'{i + 1}: {self.sim.info(*pc)}' for i, pc in enumerate(self.pins)]
            rs = [self.app.small.fit(t, TEXT, vr.w - 40) for t in lines]
            bw = max(r_.get_width() for r_ in rs) + 16
            bh = len(rs) * 17 + 8
            box = pygame.Rect(vr.right - bw - 10, vr.y + 10, bw, bh)
            rrect(surf, PANEL, box, border_radius=3)
            rrect(surf, PANEL_LINE, box, 1, border_radius=3)
            for i, r_ in enumerate(rs):
                surf.blit(r_, (box.x + 8, box.y + 5 + i * 17))
            gy = box.bottom + 8
            for i, pc in enumerate(self.pins):
                h = self.hist.get(pc)
                if not h or len(h) < 2:
                    continue
                gw, gh = 240, 58
                gr = pygame.Rect(vr.right - gw - 10, gy, gw, gh)
                rrect(surf, PANEL, gr, border_radius=3)
                rrect(surf, PANEL_LINE, gr, 1, border_radius=3)
                for col_, idx, nm in (((110, 180, 255), 0, 'atm'), ((255, 140, 90), 1, 'C')):
                    vals = [q[idx] for q in h]
                    lo_, hi_ = min(vals), max(vals)
                    span = max(hi_ - lo_, 1e-6 if idx == 0 else 5.0)
                    pts = [(gr.x + 4 + k * (gw - 8) / (len(vals) - 1), gr.bottom - 4 - (v_ - lo_) / span * (gh - 18))
                           for k, v_ in enumerate(vals)]
                    pygame.draw.lines(surf, col_, False, pts, 1)
                    t_ = self.app.tiny.render(f'{vals[-1]:.2f} {nm}' if idx == 0 else f'{vals[-1]:.0f} {nm}', True, col_)
                    surf.blit(t_, (gr.x + 6 + idx * 110, gr.y + 3))
                surf.blit(self.app.tiny.render(str(i + 1), True, SEL), (gr.right - 12, gr.y + 3))
                gy += gh + 6
        if self.slide > 0.02 and self.slide_img is not None:
            S = G_SLAB * self.cs * self.slide_dir
            new = surf.subsurface(vr).copy()
            surf.set_clip(vr)
            surf.blit(self.slide_img, (vr.x + (self.slide - 1) * S, vr.y))
            surf.blit(new, (vr.x + self.slide * S, vr.y))
            self.slide = max(0.0, self.slide * 0.9 - 0.012)
        else:
            self.slide, self.slide_img = 0.0, None
        surf.set_clip(None)
        self.draw_chrome(surf)


def fmt_force(f):
    # raw thrust is atm x cell faces, turn that into real newtons
    n = abs(f) * 101325.0 * G_CELL_M * G_DEPTH_M
    sgn = '-' if f < 0 else ''
    if n >= 1e6:
        return f'{sgn}{n / 1e6:.2f} MN'
    if n >= 1e3:
        return f'{sgn}{n / 1e3:.1f} kN'
    return f'{sgn}{n:.0f} N'


def app_icon():
    ic = pygame.Surface((64, 64), pygame.SRCALPHA)
    rrect(ic, (14, 14, 15), (0, 0, 64, 64), border_radius=9)
    lg = logo(52, (255, 255, 255))
    ic.blit(lg, lg.get_rect(center=(32, 32)))
    return ic


# ---------------------------------------------------------------- the rust games
SIDE = {'polymer-fruit': 'Polymer Fruit', 'foodsafe-curium': 'Foodsafe Curium'}


def side_find(name):
    # ready to run, or packed as .xz inside the exe. None = this exe came without it
    exe = name + ('.exe' if os.name == 'nt' else '')
    dirs = [os.environ.get('LAMBDA_GAMES'), os.path.join(os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__)), 'games')]
    if getattr(sys, '_MEIPASS', None):
        dirs.append(os.path.join(sys._MEIPASS, 'games'))
    for d in dirs:
        for f in (exe, exe + '.xz'):
            if d and os.path.isfile(os.path.join(d, f)):
                return os.path.join(d, f)
    return None


class SideGame:
    # polymer fruit and foodsafe curium are programs of their own: unpack once, start, wait till they close
    def __init__(self):
        self.name, self.proc, self.state, self.msg = '', None, '', ''      # state: '' unpack start run

    def open(self, name):
        if self.state:
            return
        src = side_find(name)
        if src is None:
            self.msg = f'{SIDE[name]} is not in this copy, get the newest exe from github.com/{GITHUB_REPO}/releases'
            return
        self.name, self.state, self.msg = name, 'unpack', ''
        threading.Thread(target=self.run, args=(src,), daemon=True).start()

    def unpack(self, src):
        import lzma
        d = os.path.join(os.path.dirname(base_save_path()), 'games')
        with open(src, 'rb') as f:
            data = f.read()
        base = os.path.basename(src)[:-3]
        stem, ext = os.path.splitext(base)
        out = os.path.join(d, f'{stem}-{hashlib.sha256(data).hexdigest()[:10]}{ext}')
        if not os.path.exists(out):
            os.makedirs(d, exist_ok=True)
            for f in os.listdir(d):
                if f.startswith(stem + '-') and not f.endswith('.log'):      # older version
                    try:
                        os.remove(os.path.join(d, f))
                    except OSError:
                        pass
            with open(out + '.new', 'wb') as f:
                f.write(lzma.decompress(data))
            os.chmod(out + '.new', 0o755)
            os.replace(out + '.new', out)
        return out

    def run(self, src):
        try:
            exe = self.unpack(src) if src.endswith('.xz') else src
            env = dict(os.environ)
            k32 = None
            if getattr(sys, '_MEIPASS', None):
                # the exe points library loading at its own folder, other programs should not get that
                for k in ('LD_LIBRARY_PATH', 'DYLD_LIBRARY_PATH'):
                    old = env.pop(k + '_ORIG', None)
                    env.pop(k, None)
                    if old:
                        env[k] = old
                if os.name == 'nt':
                    import ctypes
                    k32 = ctypes.windll.kernel32
                    k32.SetDllDirectoryW(None)
            log = os.path.join(os.path.dirname(base_save_path()), self.name + '.log')
            os.makedirs(os.path.dirname(log), exist_ok=True)
            try:
                with open(log, 'wb') as f:
                    self.proc = subprocess.Popen([exe], env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=f, cwd=os.path.dirname(log))
            finally:
                if k32:
                    k32.SetDllDirectoryW(sys._MEIPASS)
            self.t0 = time.perf_counter()
            self.state = 'start'
        except Exception as err:
            self.proc, self.state = None, ''
            self.msg = f'{SIDE[self.name]} did not start: {err}'[:140]

    def closed(self):
        # True once, when the game is gone again
        if self.proc is None or self.proc.poll() is None:
            return False
        if self.proc.returncode:
            self.msg = f'{SIDE[self.name]} crashed (code {self.proc.returncode}), details are in {self.name}.log next to your saves'
        self.proc, self.state = None, ''
        return True


def show_window(on):
    # lambda gets out of the way while a rust game is open
    try:
        from pygame._sdl2.video import Window
        w = Window.from_display_module()
        if on:
            w.show()
            w.focus()
        else:
            w.hide()
    except Exception:
        if not on:
            pygame.display.iconify()


@functools.lru_cache(64)
def menu_icon(name, k, col):
    q = Pen(28, 28, k)
    if name == 'chem':
        q.line(col, 1.6, (10.5, 3.5), (17.5, 3.5))
        q.poly((*col, 90), (8.2, 17), (19.8, 17), (23, 23.5), (5, 23.5))
        q.line(col, 1.6, (11.8, 3.5), (11.8, 11), (4.6, 23), (6, 24.5), (22, 24.5), (23.4, 23), (16.2, 11), (16.2, 3.5))
        for x, y, w in ((12, 20.5, 1.3), (16.2, 19.3, 1), (14.4, 14.6, 0.9)):
            q.circ(col, x, y, w)
    elif name == 'elec':
        q.poly(col, (16.5, 2.5), (6, 16), (13, 16), (11, 25.5), (22, 11.5), (14.8, 11.5))
    elif name == 'gas':
        q.circ(col, 14, 14, 11, 1.6)
        q.circ((*col, 45), 14, 14, 9.4)
        q.circ(col, 14, 14, 2.8)
        for i in range(10):
            an = i * math.tau / 10
            q.line(col, 1.3, (14 + 5.2 * math.cos(an), 14 + 5.2 * math.sin(an)), (14 + 6.8 * math.cos(an), 14 + 6.8 * math.sin(an)))
    elif name == 'polymer-fruit':
        lf = [(14, 9), *bez((14, 9), (10, 5.4), (6.4, 7.8)), *bez((6.4, 7.8), (1.6, 11.4), (5, 18.6)), *bez((5, 18.6), (8, 26.4), (11.6, 25)), *bez((11.6, 25), (14, 23.8), (16.4, 25))]
        q.line(col, 1.7, *lf, *bez((16.4, 25), (20, 26.4), (23, 18.6)), *bez((23, 18.6), (26.4, 11.4), (21.6, 7.8)), *bez((21.6, 7.8), (18, 5.4), (14, 9)))
        q.line(col, 1.7, *bez((14, 9), (14, 5.6), (12.4, 3.4)))
        q.line(col, 1.4, *bez((14.4, 6.4), (15.4, 2.4), (20, 2.2)), *bez((20, 2.2), (19.2, 6.4), (14.4, 6.4)))
    elif name == 'foodsafe-curium':
        q.rect(col, 3, 3, 22, 22, 1.6, 1.6)
        q.rect(col, 10, 10, 8, 8, 0.8)
        for a in (((10, 12), (7, 12), (7, 7)), ((18, 16), (21, 16), (21, 21)), ((14, 18), (14, 21.4), (8, 21.4)), ((14, 10), (14, 6.6), (20.6, 6.6))):
            q.line(col, 1.2, *a)
            q.circ(col, *a[-1], 1.7)
    elif name == 'circuit':
        q.line(col, 1.6, (2.5, 10), (8, 10))
        q.line(col, 1.6, (2.5, 18), (8, 18))
        q.line(col, 1.6, (22, 14), (25.5, 14))
        q.line(col, 1.7, (8, 6), (14, 6), *arc_pts(14, 14, 8, -90, 90), (8, 22), (8, 6))
    return q.done()


class Menu:
    # start screen: the logo over a circuit board with signals running through it. pick a subject, then a game
    BG, LINE, DIMT, TXT, BLUE = (8, 8, 9), (36, 36, 39), (146, 146, 152), (246, 246, 248), (255, 255, 255)
    PAGES = {
        'home': [('chem', 'Chemistry', 'gases, heat and pressure', ['Kiwi Utopia']),
                 ('elec', 'Electricity', 'from logic gates to real boards', ['Polymer Fruit', 'Foodsafe Curium', 'Circuits'])],
        'chem': [('gas', 'Kiwi Utopia', '2d gas lab', ['every gas, liquid and part', 'engines, reactors, wind tunnel', 'things that go boom'])],
        'elec': [('polymer-fruit', 'Polymer Fruit', '3d breadboard', ['build it with real parts', 'esp32 and arduino', 'oscilloscope']),
                 ('foodsafe-curium', 'Foodsafe Curium', '3d pcb workbench', ['cut, drill, trace, solder', 'bare esp32 chip', 'exports real gerbers']),
                 ('circuit', 'Circuits', '2d logic sandbox', ['every gate, plus scripts', 'make your own chips', 'links to Kiwi Utopia'])]}
    TITLE = {'home': 'circuits, gases, and things that go boom', 'chem': 'Chemistry', 'elec': 'Electricity'}

    def __init__(self):
        self.rng = random.Random(4)
        self.size, self.hot, self.t = None, -1, 0.0
        self.glow = [0.0] * 4
        self.page, self.side = 'home', None

    def traces(self, W, H):
        # copper traces on a grid: long straight runs with 45 degree bends, drawn once
        self.size, self.paths = (W, H), []
        self.back = pygame.Surface((W, H))
        self.back.fill(self.BG)
        g = 40
        for x in range(0, W, g):
            for y in range(0, H, g):
                self.back.set_at((x, y), (38, 38, 41))
        for i in range(max(12, W // 60)):
            x, y = self.rng.randrange(0, W // g + 1) * g, self.rng.randrange(0, H // g + 1) * g
            d, pts = self.rng.randrange(8), [(x, y)]
            for _ in range(self.rng.randrange(3, 6)):
                n = self.rng.randrange(2, 7) * g if d % 2 == 0 else self.rng.randrange(1, 3) * g
                x, y = x + ((1, 1, 0, -1, -1, -1, 0, 1)[d]) * n, y + ((0, 1, 1, 1, 0, -1, -1, -1)[d]) * n
                pts.append((x, y))
                d = (d + self.rng.choice((-1, 1))) % 8
            pygame.draw.lines(self.back, self.LINE, False, pts, 2)
            for q in (pts[0], pts[-1]):
                disc(self.back, self.LINE, q, 6)
                disc(self.back, self.BG, q, 3)
            ln = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
            self.paths.append((pts, ln, sum(ln), self.rng.random(), self.rng.uniform(70, 150)))
        # darker towards the middle, so the text stays easy to read
        m = pygame.Surface((32, 32), pygame.SRCALPHA)
        for x in range(32):
            for y in range(32):
                q = max(0.0, 1 - math.hypot((x - 15.5) / 15, (y - 15.5) / 15.5))
                m.set_at((x, y), (*self.BG, int(255 * min(1, q * 2.2))))
        self.back.blit(pygame.transform.smoothscale(m, (W, H)), (0, 0))

    def spot(self, pts, ln, d):
        for a, b, l in zip(pts, pts[1:], ln):
            if d <= l:
                return a[0] + (b[0] - a[0]) * d / l, a[1] + (b[1] - a[1]) * d / l
            d -= l
        return pts[-1]

    def layout(self, W, H):
        # everything scales with the window
        k = max(0.5, min(1.35, W / 1280, H / 800))
        n = len(self.PAGES[self.page])
        cw, ch, gap = int((370 if n < 3 else 330) * k), int(252 * k), int(24 * k)
        lh, th = int(210 * k), int(84 * k)
        total = lh + int(18 * k) + th + int(34 * k) + int(44 * k) + ch
        y = max(8, (H - total) // 2 - int(14 * k))
        cy = y + total - ch
        cards = [pygame.Rect((W - n * cw - (n - 1) * gap) // 2 + i * (cw + gap), cy, cw, ch) for i in range(n)]
        return k, y, lh, th, cards

    def draw(self, surf, dt):
        W, H = surf.get_size()
        self.t += dt
        if self.size != (W, H):
            self.traces(W, H)
        surf.blit(self.back, (0, 0))
        for pts, ln, full, ph, v in self.paths:
            d = (self.t * v + ph * full * 2) % (full * 2)
            for i in range(7):
                if 0 < d - i * 7 < full:
                    f = 1 - i / 7
                    x, y = self.spot(pts, ln, d - i * 7)
                    mid = min(1.0, math.hypot((x - W / 2) / (W / 2), (y - H / 2) / (H / 2)) * 1.1)
                    if mid < 0.4:
                        continue        # not behind the text
                    disc(surf, tuple(int(a + (b - a) * f * mid) for a, b in zip(self.BG, self.BLUE)), (x, y), 3 if i < 2 else 2)
        k, y, lh, th, cards = self.layout(W, H)
        lg = logo(lh, self.TXT)
        surf.blit(lg, lg.get_rect(midtop=(W // 2, y + int(4 * k * math.sin(self.t * 1.3)))))
        # title, letters spread out
        f, sp = font('sansb', int(66 * k)), int(14 * k)
        ts = [f.render(c, True, self.TXT) for c in 'LAMBDA']
        x, y = W // 2 - (sum(t.get_width() for t in ts) + sp * 5) // 2, y + lh + int(18 * k)
        for t in ts:
            surf.blit(t, (x, y))
            x += t.get_width() + sp
        s = font('sans', max(12, int(18 * k))).fit(self.TITLE[self.page], self.DIMT if self.page == 'home' else self.TXT, W - 40)
        surf.blit(s, s.get_rect(midtop=(W // 2, y + th + int(6 * k))))
        mp = pygame.mouse.get_pos()
        for i, r in enumerate(cards):
            act, nm, sub, lines = self.PAGES[self.page][i]
            col = self.TXT
            if act in SIDE:
                if self.side and self.side.state and self.side.name == act:
                    sub = 'unpacking...' if self.side.state == 'unpack' else 'starting...'
                elif side_find(act) is None:
                    sub, col = 'not in this copy', self.DIMT
            on = r.collidepoint(mp) or self.hot == i
            self.glow[i] += ((1.0 if on else 0.0) - self.glow[i]) * min(1, dt * 12)
            q = self.glow[i]
            r = r.move(0, -int(6 * k * q))
            rad = int(6 * k)
            rrect(surf, tuple(int(a + (b - a) * 0.07 * q) for a, b in zip((16, 16, 17), col)), r, border_radius=rad)
            rrect(surf, tuple(int(a + (b - a) * 0.9 * q) for a, b in zip((48, 48, 52), col)), r, 1, border_radius=rad)
            p, w = int(22 * k), r.w - int(44 * k)
            # key hint
            key = pygame.Rect(0, 0, int(28 * k), int(28 * k))
            key.topright = (r.right - p, r.y + p)
            rrect(surf, (70, 70, 75), key, 1, border_radius=int(3 * k))
            t = font('monob', int(15 * k)).fit(str(i + 1), self.DIMT, key.w - 6)
            surf.blit(t, t.get_rect(center=key.center))
            ic = menu_icon(act, round(1.7 * k, 2), col)
            surf.blit(ic, (r.x + p - int(3 * k), r.y + int(18 * k)))
            t = font('sansb', int(28 * k)).fit(nm, col, w)
            surf.blit(t, (r.x + p, r.y + int(74 * k)))
            t = font('sans', max(11, int(16 * k))).fit(sub, col, w)
            surf.blit(t, (r.x + p, r.y + int(112 * k)))
            for j, ln in enumerate(lines):
                yy = r.y + int((148 + j * 30) * k)
                t = font('sans', max(11, int(15 * k))).fit(ln, self.DIMT, w - int(16 * k))
                disc(surf, col, (r.x + p + int(4 * k), yy + t.get_height() // 2), max(2, int(3 * k)))
                surf.blit(t, (r.x + p + int(16 * k), yy))
        if self.page != 'home':
            b = self.back_rect(k)
            on = b.collidepoint(mp)
            rrect(surf, (30, 30, 32) if on else (16, 16, 17), b, border_radius=3)
            rrect(surf, (110, 110, 116) if on else (48, 48, 52), b, 1, border_radius=3)
            ic = icon_img('left', self.TXT)
            surf.blit(ic, ic.get_rect(midleft=(b.x + 8, b.centery)))
            t = font('sansm', 14).render('Back', True, self.TXT)
            surf.blit(t, t.get_rect(midleft=(b.x + 30, b.centery)))
        if self.side and self.side.msg:
            t = font('sansm', 14).fit(self.side.msg, SEL, W - 60, 0.7)
            b = t.get_rect(midtop=(W // 2, 14)).inflate(24, 14)
            rrect(surf, (16, 16, 17), b, border_radius=3)
            rrect(surf, (70, 62, 40), b, 1, border_radius=3)
            surf.blit(t, t.get_rect(center=b.center))
        f = font('sans', 12)
        if H - cards[0].bottom > 34:
            t = f.fit('by ' + BRAND, self.DIMT, W // 2 - 20)
            surf.blit(t, (14, H - t.get_height() - 10))
            t = f.fit(('test build, ' if os.environ.get('LOGICSIM_TEST') else '') + ('esc to quit' if self.page == 'home' else 'esc to go back'), self.DIMT, W // 2 - 20)
            surf.blit(t, (W - t.get_width() - 14, H - t.get_height() - 10))
        return cards

    def back_rect(self, k):
        return pygame.Rect(14, 14 + (46 if self.side and self.side.msg else 0), 78, 32)

    def go(self, page):
        self.page, self.hot, self.glow = page, -1, [0.0] * 4

    def event(self, e, cards):
        # -> 'quit', 'gas', 'circuit', the name of a rust game, or None
        items = self.PAGES[self.page]
        pick = None
        if e.type == pygame.QUIT:
            return 'quit'
        if self.side and self.side.state:
            return None         # one thing at a time
        if e.type == pygame.MOUSEMOTION:
            self.hot = -1
        if e.type == pygame.KEYDOWN:
            n = e.key - pygame.K_1 if pygame.K_1 <= e.key <= pygame.K_9 else e.key - pygame.K_KP1 if pygame.K_KP1 <= e.key <= pygame.K_KP9 else -1
            if 0 <= n < len(items):
                pick = n
            elif e.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
                if self.page != 'home':
                    self.go('home')
                elif e.key == pygame.K_ESCAPE:
                    return 'quit'
            elif e.key in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_TAB):
                d = -1 if e.key == pygame.K_LEFT else 1
                self.hot = (self.hot + d) % len(items) if self.hot >= 0 else 0 if d > 0 else len(items) - 1
            elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE) and self.hot >= 0:
                pick = self.hot
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            if self.page != 'home' and self.back_rect(1).collidepoint(e.pos):
                self.go('home')
                return None
            pick = next((i for i, r in enumerate(cards) if r.collidepoint(e.pos)), None)
        if pick is None:
            return None
        act = items[pick][0]
        if act in self.PAGES:
            self.go(act)
            return None
        return act


def main():
    pygame.init()
    warm_numba()
    pygame.display.set_caption('LAMBDA  |  ' + BRAND)
    pygame.display.set_icon(app_icon())
    pygame.display.set_mode((1280, 800), pygame.RESIZABLE)
    adopt_hard()
    clock = pygame.time.Clock()
    app = App()
    app.load()
    app.scan_chips()
    app.updater = Updater()
    if not credits_ok():
        locked_screen(pygame.display.get_surface())
        pygame.time.wait(6000)
        pygame.quit()
        return
    running = True
    restart = False
    frame = 0
    gas = None
    menu, side = Menu(), SideGame()
    menu.side = side
    hidden = False
    in_menu = '--circuits' not in sys.argv and '--kiwi' not in sys.argv
    app.mode = 'gas' if '--kiwi' in sys.argv else 'circuit'

    def enter():
        # gas is loaded on the way in, so its circuit links keep working from the circuit screen
        if np is not None and gas is None and (app.mode == 'gas' or os.path.exists(os.path.join(os.path.dirname(save_path()), 'gas.npz'))):
            return GasMode(app)
        return gas

    def leave():
        # back to the menu, everything saved
        if app.editing:
            app.finish_edit(True)
        if gas is not None:
            gas.save()
        app.save()
        pygame.key.set_repeat()
        menu.t = 0.0

    if not in_menu:
        gas = enter()
    while running:
        dt = clock.tick(60) / 1000
        frame += 1
        if frame % 300 == 0 and not credits_ok():
            locked_screen(pygame.display.get_surface())
            pygame.time.wait(6000)
            break
        modal = app.updater.modal()
        if in_menu and (hidden or not modal):
            if side.closed() and hidden:
                hidden = False
                show_window(True)
            if side.state == 'start' and time.perf_counter() - side.t0 > 6:
                side.state = 'run'
            evs = pygame.event.get()
            if hidden:
                clock.tick(10)
                continue
            if side.state == 'run' or (side.state == 'start' and any(e.type == pygame.WINDOWFOCUSLOST for e in evs)):
                side.state, hidden = 'run', True
                show_window(False)
                continue
            cards = menu.draw(pygame.display.get_surface(), min(0.05, dt))
            pygame.display.flip()
            for e in evs:
                res = menu.event(e, cards)
                if res == 'quit':
                    running = False
                elif res in SIDE:
                    side.open(res)
                elif res:
                    app.mode, in_menu = res, False
                    side.msg = ''
                    gas = enter()
                    break
            if app.updater.state == 'restart' and not side.state:
                running, restart = False, True
            continue
        if app.mode == 'gas' and gas is None:
            gas = GasMode(app)
        in_gas = app.mode == 'gas' and not modal
        if app.updater.note:
            app.say(app.updater.note)
            app.updater.note = ''
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                running = False
            elif e.type == pygame.KEYDOWN and e.key == pygame.K_F5 and not modal:
                app.updater = Updater(manual=True)      # check for updates again
                app.say('checking for updates...')
            elif modal:
                app.handle(e)
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and pygame.display.get_surface().get_width() >= BRAND_W \
                    and pygame.Rect(8, 0, 140, TOPH).collidepoint(e.pos) and not app.namebox and not app.help_open:
                in_menu = True          # the logo goes to the menu
            elif in_gas:
                if gas.handle(e) == 'quit':
                    in_menu = True
            elif e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE and not app.editing:
                if not app.on_escape():
                    in_menu = True
            else:
                app.handle(e)
        if in_menu and not modal:
            leave()
            continue
        if in_gas and app.mode == 'gas':
            gas.update(dt)
            gas.autosave()
            if gas.sim.glinks:
                app.update(dt)      # circuits keep running so links work from here too
        else:
            app.update(dt)
            if gas is not None and gas.sim.glinks and not modal:
                gas.update(dt)      # ...and the gas keeps running behind the circuits
        app.autosave()
        if app.updater.state == 'restart':
            running = False
            restart = True
        if app.mode == 'gas' and gas is not None and not modal:
            gas.draw(pygame.display.get_surface())
        else:
            app.draw(pygame.display.get_surface())
        pygame.display.flip()
    if app.editing:
        app.finish_edit(True)
    if gas is not None:
        gas.audio.stop()
        gas.save()
    app.save()
    pygame.quit()
    if restart:     # run the freshly installed version
        try:
            args = [a for a in sys.argv[1:] if a not in ('--easy', '--hard', '--circuits', '--kiwi')]
            if not in_menu:
                args.append('--kiwi' if app.mode == 'gas' else '--circuits')
            if FROZEN:
                env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1')   # fresh unpack for the new process
                subprocess.Popen([sys.executable] + args, env=env)
            else:
                subprocess.Popen([sys.executable, os.path.abspath(__file__)] + args)
        except Exception as err:
            log_update(f'restart failed: {err!r}, start the game again by hand')


# ---------------------------------------------------------------- packed files
# fonts: Geist and Geist Mono (c) The Geist Project Authors, under the SIL Open Font License 1.1 (https://openfontlicense.org),
# cut down to the letters used here
G_LOGO = (329, 400)
G_PACK = {
    'sans':
        'c-qXpX<%E$wE%qPUg>JFylAt$Te57+i@eIRyj!unFS6{|j<>|S9cSNwu%#&_EP)cXhNVC$@YqUQIc#Amr7Z*~GzHoM1xj1m(&bS~d6dU1jr5(FdnHS@6KKEh$CqSu=gyp&IdjgLGw00Aod5v<E&j+L'
        'p{=>4Rk%dZ0bFxErn=jFz3X2|`Oy#X{pSEyU)%b@rsMxS{xQJA*_dC@yS}7+@O}B80mzN`J~^{}YFEKGetZppViy3PJ9G9vv-w^f)|Gq#=HE5HYhn9z3I8PkHNwYf7N+(h93)`<SK?E-u<hLWi_X0k'
        '+e`Zmz@D1Tb5pYw3m;#F^`~Ke<z`IKbgF-Z?*sUry?Oh-{ZBvMG>z|{0?7Ao+c`5e^KlywkYWblp4vXOe;4;;yaV(1BfNRX)b=^YSjz^0BUm5j+qHA=zTh{Y9NXVU^LOo;+a-JUMk7GdUHJYQP}-39'
        '=6~Q`d~hPZ?jI1({|Qsz5BJTlr_VpSXPypL1rt<RvMhWRfCKRlmgD~#_$7d9GFWx0S(PQ0TmC~fQ5gK)gS{UEIhHJd4e(XW`f8j8c|kzNwUDbZ2e`xBFs65jPb^bT8Y1gD2yiK-e&~Iu-_s3GgE>nl'
        ';vjPq0h6zzd7O?rL3;{ntSgVZ1q^2lw}PHN`Ij($FN|~FhoUvZBbX-!0}Epq|GePE@FbR98D7Bj7eGs&Bo4;;Uhzrdf&qNWFpOb{!$2@(VfvrBLGZ9}5X;igyeb&@?fCrTX~OTY-OmX!H$D#|>^2O)'
        '!uaj@j0^|CwJPL+CMqmJ&le6~N1T@+mj-SV#B=W8Kcj*f(xQS5>|Z4CH{f$U__!>5t`*i}I4V8sF_e9NAXh*g*N^d)p#|G%L0M}F{vAFBF9x3&*n1oXg7J^>X~5^(<OA>$S@5$^KpFATKw_lO5RMDT'
        'PoGr(>QFD?eult5CDB0)c5*(}D~4JOPELvWD?=CNUj{A=PI81jU0frU|DquY5_yLhxDF`clJOZG9Fc)s19{|59H(!gyw%{iqIKMW<NqM0ZAF^TK{>Yo8QdO>_hDRvFyoll2YGORu!=Y1``ai-aY)~f'
        'z(6pMbmOxV)bLN#12nt<b{a@Njxh{eEx!K(bs`3?1p8bf<yT?&4u*GvpOD{RJ<l=R>|8I>@(O$wVV(|(FvOEX_&kJ99OoF~$u4}y056JxGa`I4*hm+a8O5|?P{bd`^lgay06ufT#n<8Ud@Of8!YHvG'
        '3`{<;9_}op`wRv;4vMji5^?zipJ`GsBkpE=reKJ{ypJ*54|zN-|2(#3#yX@YQoz0<l&_I?x<KbO1BN^)To4hrqpr5Yr(z(p80uLWI!o}Z9M5JL1ITzColj9O%aAiAPz?v*0iq{`#6=oNJLw?@`1|-L'
        '%?5L_Io+IP&b3^Zr3(g`CNG5=xE;Pj5=k+sChJHi@geLJX1zJdoW@|UmSCTPRew%3ohtiH@VD~c1b_3F-{744YYSpjfElfD65b<z@+Ntoe8R~%b#ys4BOxeJ5Y)h=gw&H9VkJhzB9@dBo@fb2;)#sN'
        'NfoKYUZ_Ymf@>fa^k71)EszWO-~cDMpbqN613l1-nqdG&U?XgXMc4}4U>8Xy2_%Ko5d+G}KKK$&c9+0moXf6<o8T6>8}5T|fghIOQTPG;2%drG5${*wSMUz}27U{FASR??5~(4CC`l11MH-b6JF$@w'
        'k_Ue#nWUEFlW|f&s^Js_P*(p+a!Cx?2>*h=5HpUC|AWtnn$7H#GjdQt49?i;kOV1^ikvD$jut^8tb;aah8F08R#E|-Fb$h<MxKK0sP%pV=fYWV4qOQPQ9cg9SKw;60_Xax;G1w8d;__6IXnzcz;SpC'
        'z7LNRCvxg__!*AC*Wg|FA^aW`a30Fa*`S2;QEPq~v~V%#07n>Hgwk^<7~wL=fNLNPjzA_{3(0ULSm7vS!Pg)MZiH;O0VVS5V1t`cy6-}nxdY1JPAG<3k=y?T6>u+9!u?PM51=%C2j%bEPz&FM1{|4g'
        'cnBKdL1=<UpaZ@K?eHW}`=Sq?h4t_p^uq}lL=7<vFQEnVA`HQgVH{pTtL9}Gg`dI#ybZJPOPGM4!#unNGw=q?!JDuJehoX|cd!$7!+Wq7{)D#BA5nfANF#9rGSzPO!{Bhsh}qnA9OC-A{KERtVSh!c'
        'KW}7m-h6m)*w5umJ*GsW%*<G)Q!N%hjQGK0Z9ayQ=9z3N@)Nt?JUL(F=j>LC)l%f=?dI7Bd4my}Jbt~$JUQ94#2GwIOF6v9&v^#+oBbLqMm$rqewlCoF^=P~8oy;O%|cU;#TiLcni-?krek`d$2_Ya'
        'e8Y1i#}Wz08kE`ne4*dy8K&*|6FnXYAk{o;_CM|O%W_AL<&juV%S?-3Xc@Nn`J9pdv0(&GJv?mo`+S(>MreN(ja7||n3qIo#3&Dwq&Ks_l;)RG$fte7W~9d9DYIYg8=k}zGtE=eSS5{BPNq(djEtlr'
        'wfq{-j34@k{m?~$E%=_=<<Fq8jIOEU2{1z;j>}<sWMp<~#7_!GMx-8$m}jv+)~1mnzuay{3}iV|*e8X@H|$qfoBT>^6LJ8HOcwbCMsB2pd3H%L-DIYjw7aPy`t;W?pKO`&%L^=+=`kNRAI7$pO6567'
        'p}yfsU+Pr<$gp+9GGg|-*AHV}Dy55rN|9e-_p3aG$8b<Gsw?r;+GIs>u{KTlx#@X7nL$MSih?4)%5J9E#$mT)Fm0wa_}!Bu6lAiQVXL+uQ^kR&rK!LY7MvJ+v><83T1X+H;K8m>np+NArzleyu_2W*'
        '#BWYTBtuvtYpqkwViU2aDelk4Qjogbwa7wocGjT>V>Q6HU@NIs%SZtValCzr<68W)Q_V&G1UrJ7&Hi{#C#?V@$RU3Mee1`!1ja8dR+PYqVn!OwV9S23XVQFl((KnF*^2x+d)L75l5DnlB-<Z5XWd`q'
        '*W0`LhP&2_iK!M$*RynkeF=1)!QmyH&f_OjO@3`59damIO-u3gCjo!_BoTSR=lF(~DEY9zO^1=g*la?9#frs3@l-LN7QvBBQ%0~SZHRvxrbaXCG%Q>K&|8sS9zQf3LnY6+Wwhgjz_knv`*qePbBjL?'
        '#V^*1BG+V|d^9PEp!(E9Q&SVAfC2N!)RIA2=)a;cH4Dj=h<!8`7Wqx~B|@J`NN@T~wlDGYnPOj((PyfCNlu?>_9cNn)9p(N`pmE|Dd{uQzNDhhLc29Yf4?w^l(w3S{bVB@Ek%BNL}p?*bGMjT6p@)5'
        '&fFtrn(g3^FFb8Ou~QF=U8Vhu?4JeuXGXlTuz&Pv#s1M}HujG`bFhE(nT!3SPaF1+KJ&1D^qG(Sqt62DAAJ_v&2>y*OYGQe(xe%c9+~tomf|2RrZQV<_m>p<OK?1v;ZSHZpN5;(sVXZ~>}P~XrM)i?'
        'v3My?XrU74FDqD*6JyITDn;5$M+A9J2UB4;I~nFqtWAVzS=}ZM+cj~a>5%vkGl!ZRtW`@D#7O&EiS)n@tc^bomZ_>Dzsp{1sw?tWeI6(Z_6&koBa0w0$6Rb~qbdPO+j01Co3#yf$S_WPsC98hsv^W_'
        'KnmBO?n?BV5KM;ZG>3sLX`sm;<0+gwTx>O)>kea`wb5YaVzEBIU~LLPoBfkir?~ruAC#Hp=F|sex$=~eCaP)GsI;xDgtc|jFL+iC*Ga1F#92w^nVdzT#7PyiWuB>2j89Tcx3bI>qK5k4+KN23VhgQw'
        '#!`D&D_GwejaWsUDxeZUX2?<C<g04M8YvPv6bT-GB~7~A779XLh!$o{mFG&du+|}&>cd%nHOp_cw$Vl@7aPJPq@58d?T3NkVsjl%=oEV?(M<7@Sm76P@U0`#b`hDlmb6RUvQm+6jKIVbV%H=!a8`CX'
        '#9}w<k77#2R=>$J>`TQt)m%4Hyi`gIIBwTP<@TrgqH>$oEPJLB9=pG$@JtOh+x@kLhY>d_W7w(Ff+9nU{iRr<g>{+AXRb*3DKyZU#I92Twc_w8#*ru1-)dh{<6ILe@^6ZC+y7TmO#4LjSe+GBRfN1)'
        'MkGAjPyyEzhN#kxZ?%OMt3(&6H(?TVAPJ1(ut#eIN4UP&Ux}l<^EByQSRFCw{Vt4m+x^w}=%G|>L2{d0apDb8%WJ0s?eD>8ul*Q0d>HXzgwRNz{TN{>{TN{>>nThdMg}MhjSNy48X2N6G_t||AnHO7'
        '#)dIQSZu`pAQ96>F(#&sQ8+?l;}nj?Hc~hi+eG15Y=XAgf{{tuCXGzdHfdy<wn-y16s8>`vlNC#<|qt}%u^T|SzvfIV{9|Si^diiUNp9a;YDLx8D2EDjp0RO+ZkRowu9kCV>^+?bzuhXVsCyoMt6(R'
        'br{`4iO$}d@NF;7wGzxeF-l?1VlYI4IU5Vthig5Dy|EJe#V9Rtt{A1@=V3h(!1-d70$d<QDZqsY+Yqkr0DEKLUlOAf{Gb@6;9tg)62L`blmdK3j8cG$5w<a0-y!zKz%LP_6#P;#O2IF~k`ln>Vw3_L'
        '7NZp43j47bX4(3M)MGM^Z$YOC)!;}|p<g-Y=d*qLLz8t8pab}PKbn)|DxB*?wYh5v6itr+G?rN8P(WYYnr>OMtU{TqNK(kvQj(8r=jwzad8V8tX_}tWyS46Ex9VxZjqZF5rfHj=LMJ!$m!>^NmuH%n'
        'vdLwAIIb@nrth=OOL_GDxDvz!K+AZ^Mw1>_9t0wDUp6xk%AkMT8ZXz%RSJ3X6uCUE;5Z2$^2@%86M6H4@>v0zo8jO4GmL+I;G^sJoDLwkg?ladA(s*SIJgCp#J}8Y+=)<LC>B*NlzRe8o{-8m;omx_'
        'Bj(^O#1_0h^v<0i9_}Qm#g<#(5FCYj;5d5uZ^D1W{}LrhCTEk^xqfbj+s7T`uHo+Be#?EtbG(ip;OF?W`Ahj5`TO|C`4{=uWjfiNvWH~P%3hJZD^Hgf%Nyl0@}2U7@@wRG$RCtHBmaf`H}by=RYHew'
        'v2eBUr0^5rm%<-}PZVW}dBr)3%M{lu{!8(9WxsMpxlegWc~tpb<<rU+m2ayqRlTTAQr{cH#~5OAV#;Ekj(H{K-Ixzzf|?RdjiyU8q`6UZpXPDRi<-AJe~lGlO|f~g)v=wi=f@t8eIZUBR~6S0HyXD!'
        '?%ue^;(i?WR{VAG--y3I{^9ti<6n$_E&kp3590qX;dX6`c2>Jfd%pG(?KRq4btauv=hPk5{XzG?dZj*DU!bqk_vkn2e__ZlJZ^Z_@Ur1;!=H>L#&yPi<3{6`jaM3PFy3MOw(+>}gz**Q?~Q*;G$dvw'
        'jwfzTygBh(iH|1!F!5EB+jOJpF4K2SPnb?5Ig`#w`byGONjD|kmGn^3_mh5_^k&j~$sNhJCZ9@irnpnOQif8Fr974LLdwrmew{j+dUxuhX{l+sX&0tlo_2lOH`4A;dpPacw3pM~PWw~Z|D<Q7Po!^6'
        '|F85whC0KTVb0i?v6!(h<6y=gGR>J=GVjm)Kl7;hD)VQS>n(3)`Lf=$>aF)@S7eW7@5;U;`<Cn<<S28t<b0j|eJbZ~xg=MgYt5a{eZ=Opebe?`+t2gVc}Mc@%lm%bn|c4pPslIH_vLTTf3iSbU@zz^'
        'I9l-Sf?pSWP?%nrU)WQ4ZsCpgZ2R|$py>W$ckzjmxRTtG{*w1fx0JqHw!Q56vcHwbl-tU8m)}ypRQ{Yp=h*4E+VM!mu8OZ!JX`T6r@`6a+~~Z}d8_kL=iAOxm8F$?Du3tVT@9}Nu3uE?s>-YStEQ_C'
        'R^3wdK-H^N|EM}uEw7HPHdd#j^vda4Eayb|=Rp7!XdoVH-Bt0L7?n~XSMVI^Mj*oRz%2kz2)_Y%o=nIvMtWs3fVfzhAQP}OuN4GSp+jrY61`ro)jRZBV&U_+*g(O{KMi!flK)Dei+tm!+=){)+#P{;'
        'NLJdZ$B8xYE3Wm_Z6u4X`x@})GQ>myYUp`bO=Lj2yZj}-VYd-vz!4d@neKD;$Pp{zBHq-s(rbu!#2p8qQer&{tyU|jk_#QgL98~5Lhs-W1ojcw)E0QHZT7?c6q_Iam}HQR!Jybaf0)Z<yN?Re0;k|1'
        'P%d%A|B&BV7=}0!hUmbNe`bg_xM@v@^TQBL@C^}yi-uUnqZ#g7vySayh;F!LB}A~8`xa_31_27<BQK$D3!-Ze+@<^jfayV6vJ-x|X6sjl>+XV!BkLCV#9xPeipSdahz!cZWM0Mb3n)T@OeHKR(HejW'
        '#ukvt<P&NICzreA$g?j7S|dj`VnceJHUS%o*NT5)RO!e}i!uDyX;Ba>?=X-H$Y+7$q%QCb@dZW$A8sc59ZSFGP7M5^|BnMd{xNq};69YmaqJuFcZh>T$b^}Pl|;^kWGn;mlFK+biaEcG4w(>$By48_'
        'U{Z&(M`n7mDbb*f#};BO3Kbm>j`BpKK~N;pU&OS$(ph1(YS}Z_Y90UhzyVKf$NB^NPTb}lxZ}1H9lgCBC%6;iGj)A2>WwW^)8x8Z=gw2_)>TzCB1ejFZn}Yc4Km<sUH(i&I|n!(1z&y;apUE(19W&!'
        'p?SuTgDC--SP$M*v5(f3zyxs2@QYEPpAY2*FV5h40;wrUi3xG2D-@7HG8C%BLU~qhuCt=D5_@e@<mOtl1i@%XOvLWGOmQ69HgUDjclE@VuSy(?pB`ymsHs_K-Z&pS7TbMc!pPlw_ueyl(JrBTxaG^E'
        'qX(O()(buR)={Zty=EgKRveimnaLyx%ex41Bn;6G53hpArj!#Qa76UNj{w#v*|tVW3UPiI!b5bC5GWQ@uD*(Lr9@F}7fGEMAtfBgG^Qv<Yh{F#R(x!X3M)}q<PoA{wK>YQ2`DOW-?j9eZ(e!HXP;fd'
        'op|h9_a7f1aU=opW396u=%v12wT8a<D$@oOLLh@TD#U!n7syBU(-yL@e=#t;JXm-c9mLUNS0K_TKNA2O+t^#IE{2V2g({U!9N|$tPM!+fNX7$qkzLXVmU@}RWWXe8=l56eNrX5OhG>V&J_n-hG!W;9'
        'A(|vw67F;m9{9tWbu44r3^%R`u{{jY4Ogs$K>gjqIAW6Y_dMHDq$N|36DsHtIgz}Y&~hS^xn#(M)8y62kp6TKs6eG<Gi1s#`L!bPhXVH_=|AWXoCHbh97e5^4aXkNA~HGEnN<0p?DGQ82?x=3kjn(7'
        '8bjJgp>T;RNExMq^20?!S|wC;Re>|Y)-1z{>c~XEV$RG+PfIpw<6||blCnv*Dq1D2)Jc^ttJ9*j+5~}YnZ2s3`^fCzSuL@nv7=*sb0wwoy^Z7L<Ry~kmZk1bn7n7})_bQKwloPX8+>2s>HBhb^<-6l'
        ';HGoxx+EQOm`RpJvJ4(tLyJU0w85jRAQC8*MF`}%7wr!SmpngQ(nAbU`bU(C?QDF8wGROqPh<-mp<EZ_9M8LWrhQgt)bMMLM{3GBv{w8bA0l%@LxHbzCju`J*Qpv(8+aD+(qgNRF&WKeTBHBeDNrF+'
        '$AhORT9TY^XMN6<`s`ngIUHlwXQ_y}hKVT`(w57wOh>BO;Q(ICi~12UqZS++FCX$8)<gHrk#^vqr#D0l(0HX|F<;UemC;lW1~5H=;V4411z%mk7qoJTn$cf`XbQfuLMM!2n-4}nc%WoO9hAJsBJgMq'
        'zPkc~T3fM9Cx{T;!C$O^$O;z2FBrXP9|hw31bY~y=L@r$y(X6H3Vv?|jXfwoN~DbzdP6#cpfgIigE(B-ECf@s(3m?-9vx%ucmi}_$z`A=TDdf|Y%VsGoX8CWj-#BW`D!vu+SfIA3{}k~H16sU`iD0S'
        'k&}V)zH{8z3yRGGqqjq(H_2Z^ns+m4UguV+RRXH8uqO~lnB2;c*_?|*d?OQTI7Ct-3bIaz7$!3zLE|57M1>K>xN&>nFC>5QpW`UX-yl<gmjXLT|J+}hq~Pe=&8X{?M&Dn;8rO)}$e~t5K`YK?gm9Bc'
        'ClQMkX$+AV=3dFQTA3<I98MI285G#7Li3rCNrY={$qcnDLLf%1WD|rijZF8#^DNyE36JA(=>5M*<MD5luwq|$E%rqNO^?PXd48F$@gf<~;Nzt(MWwI~(J4a%8l6@rO&Jcoo+=35%4^5>|L)!WLoe=q'
        '5xaLIw;6rB+*5DTAW`rNHfJ?FqQuJnO=i+rD$GnmRT9yTpGPK!4hHVQ)~@DuVQaIeZjmT<1*2)bWG9xbLDMUk^wmo?!cSJsya^Or5rR?|{ZI&(yeeF>3y!ap+u#<~PdyB|V{|+xgLs0nD|OZ+(UVTj'
        'Jvg|y2^?ItwAT?iHIX?Y#r2@KSi=-2Y?xWCPCDeAAxiYMENnJs7BG5T!|gofSm*U+r75|YQ@5fCK<AG~aQ2ReRM;v`+@|G;8lC%y@gMTHr3p7WbFFmA7tkgUFc}k4wW&Dq#*=tq#l(wttY8y;o-8{1'
        'lHGIHc)i!m&C}oc9T#4>WBY|67hv?By?gH-8MxunOK-aA(o1iUX23@nUp*3E%_}Ti5#mS~q79y06XN_ZMAItIcV#Qh@Y0%fNDyGdG5afch~YDdkO?8kC4NPT?cqAR;rnaV$!2{I)9M?n5H5FBxLg<9'
        'v%(8U2$=%8ngRvzx?3GXWPB3A`CKy195`*s1sU2(DpklNlSB(+f}ogS23HJGDq%_;#r-nmvWh3F#c&m$TkwmNsfj2fN=;^3DuL{*)Pl4E6G{m6_2c81>6SuLG%LJGXQbE9go#R1*qS4|7Ow8@x@N(*'
        '-$rf^JVF`*KP3HuVcULR?`CJkVy}0zqhcXp(>>dF+%r*MHOIV)Sy%l)$Cn4zU)0rg(fWZecSxQb+7zIUoGp23Ly!e(aE7dCNnxEPkLj*>05n8nuqt)7MG)rz(V??yF-DgG#)IcveDOK=-S^FJ-p8HT'
        'Gq<oW@IKjm=~pB?s+gwM!?=h?I+X*oy=4pZL_9C&7Fc@%kxaWY<TDG;5EsiZ(#Pqk8qc<9m7-2HhR`zVtqig8p~L4KI&{uq{Bs9);^3b7`8`L;M}bc-zL?3~6PzFA&H#CEhg*}H#PKpcK}RDbdD$S7'
        '^EhoB6fl*$1mto_{uGD_OhcroWvzfEXx|h0Vie@(0*S(8Of&*ynNyODd5L+5ogvq%M54>lxVJ_tB84fZywYWJn4$!T%dSmwTj!5-cU?Wd`RdNrrs2Q`iCM7=<K5Ga1+RDB;aF(tR>#iVyRiA*+1YzH'
        'Pv2F(^K!ZH<yr5&y%+W3Kkr3ekT^GuoHIZ=j6AF&oGdimrAVul$RD{REJAoG^K_Za>`eejPc<27udFE+1!J3qF^w)PnM_t2_Jc{4w5mj6cU_cKX)bZe4I6YaSHsC4uIu)8KFXcgH<RxvRw?UTuRL!r'
        '2)s-7G}SkFq}gqnX*QpvVPS=y5+RO+A=+21IntSPn$4U($u9XTv!Gn4%Q{eEik8=`P)w1B=+|*LTn=ED`Ke`lbLE=V3SgcsOD#r$em+!q&B~mSmYS5vtk@z_q*!6aqCnV+xfSjr6%SJeN6Afm{pYm_'
        'qcKy1o$E6<4E9eIR&VL>?rKtwsy6tVyqUhPk;NkSu7rl|?LzNRwaeltG#bm>opoc5+WB?Dy7i3?OQA)dSnqQ*jFnMM&#1#FKOotGzg=OGh!97@5bbc`Du`@KVG)9@ZQTN}M#;A5lI+YeaA|DKy+I_m'
        'jyi^9f(=+%NVTj?WcozI94)%UF4|`3N*k@(KmUqL_!YNjVBpkM6a%S##9)NYZiBxMr!u@oq#jMI=#d6{6j`o!kxEhz_Ggw^SnDKgdBSG4C@W=UV#s%ikBd<Wa?lff$ai5*OQiQQ(tqx{p@|Jc6GQ9v'
        'C%Dh)qi)O4rm*`$ac4L%er=RSigE?+BE*p}L<fBHb0FH_t~DXf4?{G;{VROVm3TC-T5*ViVAjgBlC{##tQ83|Vg!pNwukHNmaLA*I?E^r!Vo?Zi$je;@R4;q5QgZ4SJuS*sxU+s99bci)RVas`7A)q'
        '!{|?i9fnxZQVzRa5$|D_O8`N~TrLZt{s|$*KycIBZ*2+$L#_#xq+Ilbt_XQT0*^CE*c0NgLFV{`)=Z*OnCMHMkX9$z<veW(|Dh+u|MrPZ*IqMy?KKlmY`gMGY|_v9SYRFz_MWxOc)uw5zt$DKN5g^Z'
        '4g0?e8TrrrUmY8kdWIXXN6g~?{Kxsn9-aN;f6qVh1eqn%sQxnow+C(}S%G&DmEb?I-Bz}WUH2%q%Kv+GSAtTf6J1@gN$o#An}7Q0`OioexhwDx=?;ts-U$Z9R+v<7ll0wBSFFg05J$ogZLoDsi1Wh`'
        'O|Uys#*l{e3q~39IlYevB*N!Rgs>(<1;I~*b=+DRVLgXFD7w9jpiW{zMMo^gG;%@U8uCiuVsgnamohMX>b(J~A6Uz*f4ijqJ-1>Ei4aG^5bZFtCdBz+2oF5HV#mQA{FpOv8DNG&_<NV%K$(=29;=Y?'
        'B#HWH-8g%iq7%_INR4=x;rqylSTvcgTufoN8+#OVMG*C-z%j)sRg=980L$5E(V?*t2}>z#iGr0)0d;sqNNFNYT??ir8it+`F=bf@SPHWWQ<F_bZM<3uW@1*N?lxsnd(P#mz{y!*V{^69XmB`;)YP-t'
        'L|4<PV20hV`=@*xo;=`kYewStj?QmOGinUQB?2)_JAA_rROUN1-ObJ31nZ%)Vnx@+y>o9_I=P$zdA_rAv?<rD&bQ>`BS%Df(;0Rjn_;Ogg>d>?Qo2AoHm#M~Hnp7kTsXC90an#4kmlXXsgH$IyJyAJ'
        'VjO@OVJv)PI0B1L!|9!HRYdxm;aa-7>GCP2@>@}M?BIX~xW=tD#4C9PsUk8(K{khG6AqPJW_c;ls#3_<4lOrDM|)#WjEZAiQcFB{7q0~c%P{EmsZ`4a(Cc$n5U6NyHk6kZ7v<$zGSkzN67^b*8tlZb'
        '33C_O%Zx9Pzb46gH(I34L}t|^r}Y*F#aD(I{@dR9lAgjRNnNw6Q9Y8dXT!x6nG^LbTWSMelJ~V#cw$G5XAQJ($w=M#eUc;e)YkU~)@^v8&RVVMXsc?<5|TSxD)SZH<Ky<ybr*~z4-S>(DcZ&wt6l3z'
        'OHX@O;0fN>k(Q_^Nw*bJd*6pNwxOoc(LGtZz9nvt7?{V#{9nns#j!=`mIYZkT%v(+WVj^Ah~csdrY0JOjur!2w<$^b3`2%Stq{<@)e)Uiv~+9=^z4kMS&H$vhD?0-fMLMZI$u>a-{tXo*LAG#*OV3d'
        'xDx@3v-yI-!3&ywTgJv07sto8pmwEl1t>wO^sLBfHlQ1OBKM04Bqt>rq`l%)lDhU@vC$A>F3IfNURSrhb9{g7u&T4NqrbnSvQsr2yI<3M;lRKJEfXVxvwCrSe6g-h7~T?+bztM@pfo~H!gBgsQo2Ce'
        'CFpG0gK%o^zO`W6B5HmvT(bu?I!HR04|6^tW-ZQ3q!4+<pN8`xdf`lTTFx)SoRRa=`pGiqm)B1mY@;iR^O}~q%F4MG=WyacH=j6aYwPN2YhAxyBXYbbKX9tXS6CM2yhMxp**?o9;+ixkgsCj<S6;$q'
        'tUkDvs6mCc<#D2BtIs06EZnO|tpaFp*TxXE)4P+COo@6OUH4I=+FEOQ(VU6qT6SiExj;N-uwrS^gu-oeF$d1%GKuFbqB@z`v7@eTM@L?BdSc=Jq;6-2p<z1bilpu3g%|JW=<Dl1+0r!Z>-FtzNJ(t9'
        '7r0ZCg-#(iz0954_}zssUFqAnsb_S2aBy7efgI)Dgng)SyNraLk3z?t7ajLyCPfH-dTMf#E+H-!u{RNuV&%eUght~<T}Cpyw%68f?TA)cf0LAzGyo!06H`kP59Hj>kq3t*%j0A)Ao3s>kapxmm|sdT'
        'bToV(MB8Z~o()4Z?P3tz=^)sMISnR157*Ls-r5k4h9SDQM?o-t6f=GlK?U@=y_6qz6d?<dK^BqAWZm@JR2+2+bX8I&p96&=l10i8iyUPo#ktw$42exeq)2soHYpt9JmV;rW+7&ZoQZjHnf!WvLPBhs'
        'At|OTrLZ(PQP6+)H0&(NnM=x!Pe_QXiit0>nVrcBp79rlMjcW?^nN#lRs_R~ta9d{)3YSis2&8tC9oC2)8^L*;tD0*UeM|-R;^a4N@GsE1G|Hk6dgQ9d}uFjZ*OiN@MdNnIz*oDEUoS6%*rU}3{;8q'
        '--K>Q1{=|jK9U^635t*g%nR)!s)ztQ5%@(UzHEwaax{vrIi-FrQ-%cyZ(j{Bmsj_&La?fgJAXAehnXDAMHf?0{g}F}LQ+#q#`svJAmgbjQA@L<wD{wUS}LR((;)E3^U9DaNgmv<9oE#>xA*7=Dm;s|'
        'H49BuBRb#tyPEq6H_+1B(|gB2tB_MzQ!`Xh-n6f)dv8;PeITIQxJcqA`uitn5G9+^jm|UIi&o>zTB&XG;Z#0RN>z{^cmkH8p9`mZ=y@iT61qC~4>l|LsPD{&93PXoMH!x*(VLaLxixdbJAOLQW$CS<'
        '{U@zxY-_DrYI_^Cz5(NaYiMj>r`wCR!vB>O?-~hwi`3uX?F>9au~duLAeJ|Y^Fr_{HZPFSynx=^-zg09c5ae(;Gc!tMQ`VJ(I4_69(S|8-pVNB$&z{scX7Jtvjf%9X9ucJe|Eq(!0AqXfVI<l{=qB<'
        'vG$hy5LP_nhM3y+EJ*wK??qrT{4R)l_lU`I4b8uxHGE8wWH!8*+WkC;Co|!>a1FVvF9PxXiI#X9OPH9wE|%!>(-Pj`7IHiH97L9|!98q$nw|zpqw)~^EVu<8VfEf4(x{yJ^fdJ$q)`lHy3>G;eqigk'
        'gzYf0r2@6yLfv+SGrSIFl^3R%2O8Rsb|zc6>{D;F)`;~JJ)?(Mf7>r49&nj#t)e5eS5HC`rweV0S4XT@tV}%Zp1neEwJD6g0mAKi<<0qTZ$|MdA?d#j{PfcuhbdKj!35ee;&Y$0+WbgJ{^5Vv4o-b&'
        'zdp1Yh}{No0o$*SN~@uMNh|@jDy$}I8R`W`mbg5Ky6|{$&48u2w1S&H^<S3Gki_uQ*!H)inKmD;6eadbQDW&R>}Ph;w?sP$z5^206g#mbQqfyMQw0%csXl?Me<wk#EkRt(z}on9)Uy^i_YoE9Jy}T0'
        'CJM|HWD8W)JxYa~7gsYv8xAy;f{-aX3>qUKPMb;BJlKu{wq~*Fv-H_kt%@GI)jC8c%(OxU;4@d$1wEX>>!|D3YJD|>qXRo#o`LdOS2L&ESXNczbk;0RqH6G5<7*52h}5_F=rgRZGQa@a!upDKP0yxi'
        'y3ka;tgDt)S@mgES@l|~Ow?s`|HKg1Wg(w3st3jmuKHfvfU~Z?m(xwSDk{gSs6y-P>FGptCC-Z4VoCBdUWMiKx1@BmtaeEJro9V8d*N6F^qXPmt`R1?IL0U~(%>?rg*?pWH0DZ)v|vXpqYe;=L@|q9'
        'r|e{1Uk$e=Nc4#V@f=thq~%z0t)X*ZVLF8m9;~8QUrXQmbZZpR?po*V%*iAz66GZ8S&O}+=MakA1rc0|H244QlLV4|-$DJwj*vl*Ruy_M=*J9P*zBWzA`OyFsb$=Ibd{H=W!!soh3BVbI#o<<+6AlX'
        'pqA_ERJz)Jh1dd#i)i7oaH;O?V(LejY8F#*<PRir;+`5O>JhQjo8eMjgHm1mwMa>+7jT$-6~wiOEu0P0sYkl`5pDEZ1YMF5MTq*3Z1v5}c86<u=4dk6i1JvYVMg2rgB~P5lbQu6A#?}Xv@9V8aaG3X'
        'ir|mWOOggFd*{l^=6WjzjYnI2zLu6g-%;+~zTy(^fsT#?UVHA_Z*JbWar4ad)NHsH^t_q{n%s>%k;xMXC*!)sspAYN>Tz~SP1afT7A&mI%?jaXT!miL)~|1<cyG^4Y3WQ)wJ+&vmnSpR<Em`V%xpf&'
        'kN<D4h+|&%Yj0MKl{?3(YsM<d#;Tb-Z$bZGr1sP!30wrV(-6zhT9~L}5o0%<dztlWM%ib?mexR5fuL<}(2JDT=UNjKsIcVL73QhS!AFpp;|Gj`6(X4{2a|~RFRi}579{r3w{z`c7fOoz0_C$)(=(LT'
        'lIHDYwm}PO8=hO9x9M;cMP+#la7AKxX&mQmOIB#!Hi@nSYKBfeb*93xpVLiG`z{JR9nyKdY=k@`+F5&PYAs8BE1cRMPg9+!HxajRs#gW#x)XUDDW1>Poz~t&ZtRKN^CggxmXe%kU>1Kq$yY>M{Ne51'
        '=-pm%vzKVM?-7QTjjffn`l`y#fvm;J){$cQu*|ity0X00J8a#pnez&z)mED^&8Utms4Hk2EAti#xi$7ITaG3+uePA0Pa3a?H|_cJlGgFVa{60RI`+L=TAQN145#*PS_`(VJ7j-lb1$Pkc-g}-gb$xJ'
        '$V879hd=Y8U@H8z!IVOf4jgp(%RUdRhA<xz&~*m+Vi+<qe?)X5ZD7l`WLpZdMJG}e(B-dQ#7To5ObA8T<WV`bZhA*eSxf)L``zx|!Qmmhy`i<Pp{|{L;+b~N_q%$v+NqXJ+k6e~hSpxUv!u3TT|muF'
        '6yVQ1cNIFX8^fM3#~+f@6=-yFIj)+XI)X_>$lg0cKC}Id1at|pni#c8$yQGFL{HbxEYt?1F0q5T!szomj6~Po;`I)E^{Zw}cT+2IcV2KoXW)m~Y1A%sig+Q9PBLxY_t-Pi3Cw4t6$^^_P24}w5i!99'
        'p%d|PdZYyf8B~OR^tM1xw#X)^Qb0VFN^Vje+Iahdu*|4V!+t=bK|E7MdnPl<P0Ry|K@W(y914D|?%6U1D%LM|k<0tZPfooN)lu<eLH2S_sf;#?_RGiQZ>Ujpu<K!Z$645x<JrQ4xFau*S_CyoS?p9K'
        '&6kIkK9_T9qH<8?v;^3Sp;BDr7Nkvs$lZL@mVw@h0atZn`+(1`*}91g27cJn(bq=mPJJ*mE!t)jTRJLVl}6=@u$=yul#br{>{_X93(Kj`g;SfhudW#_gmYG>QVZcS$wG*UX!o&jsqQUeYBB0TT^LIr'
        'aYR6W8cy$|>j2^OH^a4bwNTC^qVRFZnKgIRt5@voR-a}^UEJs9U;n}Q%{Pz#fYSw<$&;r(5Nk*OM0eWV^y*c+>D6CwH~sOu#xFQ9df>wGySAKtHn!MG9;e~d2jsfIcI>U#GUduUj0$b=2j&Hqu<vAa'
        'r{6=bUb%-}ea1a>I@?l*wB$#RO<!^8?4wUlUwa)vtK|9T1OEzq^xA8T#>^hjK?3Z3SdE${yz;_}8i#J|V8ya&x(HS)3+dqH?3(CobkXR6Hv$JGh=@$dp-F&vomOw5WHV9S>T+2{9-*nQP@k5n(5L@!'
        '{I(m$UyrYI9_`fX%Q+<@-?s|$sH}(>Q;GboGy<N4<@C3tbd>es<<#fGsZE<`ujwiN_psNe-)XNt-A;S;7u;!gklw%(<ePydvSEPi>l_GN$#js|GR6K6687JN<@C3tbevU3mQ$Y#LwneI0S9?xKiSK@'
        '23cT-R=3BdKua?-nFDHXas(#}*+Hd%rk#RbayW-rGb_VKyxCR)R(rNRJvAwjE*!_GAd6(FViF7Wq3!A1Rr}McH>hu^a936Aw4|q*<wL68#`aE~noo#HwaJO5Cf!!PJ|&6lFDWc?s1viYQj%oO>Nd}X'
        'Np*xvvhXQcwS_q*osgu>4fW)F>`4sHEd_3@fRl+UqLQQK<GryO0(z~+6l+q*A%?^VVQj?-JJPXw)jK}!?HM2M$+z3{3+#5Xf5PXRnC$gUtgEST)Yg?dYT378*z|X>RV(x9B;!1<N5J8YV{<~Oz+qm<'
        ')1@XWSdBSaZDOugrA$ZmI-*ZyI*b-)0~c;S(PS*SxS`#9_4Lfu-u8xz1OMabFWtX$$Ntj(@_~YDHtx7%bo7oL8?PxC7$BWr@_yyI>%QXsQYXFoT0B3LiylN06uS#eqEJ$yqp0OGp_^jrN5m@$k}Nrv'
        'Y(a^-N6$`DI;nlFPfTRSESiWsZ+I>(CMnHX($JLVk1?fMv+^r)^ouu>Q*Ei~osDgQrj(4%)Y?)K6WA&F@pK;4!zQ<yY8M^BA&lc9pZW&$FkJz4y9?={XY163%on%I#X(OkTiId+n3O4c=X%g*Y4zxx'
        'D^sa&6E)>ovus9RXwo~&VM8w~a@I3_lgdeX@I!9y|8L&|bPXM7X*n>of&Ok7pPd~ao1IM<y?f7|d&b7@-n-}S(SfgBe)#Co!<T;z+ss2=>e%U?CJ{jcyHuRO0^95eYns)`QF_J_KDkIK=+HiSeO+xy'
        'GZ)uc(kPx1t3z^?u&=Gp6X}#eI}C)U8^O$XW9#O!iO?sPA~tDZD2{%928&TJXUMJzEA|Y?NY2s~u=$Xlg$NCdkT#(wfAOEiSXXk+ma@9EwzjSfF{7Hx_U<?@d$4nIh9{SIox7td#a^E6YVo!Un=jZi'
        'UfJ7hb8OCMBZSI;1ACSSPduC@`3<y##en9oT#y|Me+GtTKM@@S#S|zMmCGA3%kp7gRZ0PJK_NN~M06S=zU%zr;Ned@sTXH5>Jp^An>>=Iit^+l-HS*vi5`eRiq1YL9}z}8#op3QJylhW>#u5UQ;e$5'
        '+p_I~^ILj7XD93&7S>fISC_Um4V2gKsw@$FGYcboa`jWq&6DMH)MQBaWT+t)2HomdoZnHhxX|Z4iS&{TdM`a}X2VDbaeJ){_606FP8#-gfL5#1QV$<zJ13#%@lj1$wB*vj4P<6~csOt$Avb%;JAu4`'
        'n?DfsTOD$b;$ntN9!?~@A~fX|(Qi9>(I@7qPpkl5rl8-=3i1i$;0osbJMir2j)@*K5I@w2(=bMuiCMMMrKa?^>Mcf#VtK5Ss$CZ=N0l2qUBer^Wj^hA3ArlpgOt?1;<jyd?md+Jb@hW?UBd;r<jBBl'
        '8JUec+uC+ENZKkNB{dxi;CgqACWhKr?DU!_v6&G^y~7_GtiJjno$ke89~VR5(LiU)mxM4ggFucoqad>Y6<ZvtwRDm$9kOs%G;qtOSQLsibR1K1#rrQ#U$?b)VzY5nQ(Nnsjv*;y^{rcK-MiacM+Q8l'
        '-S!O$cilLA^I4vaUCM&;3ocODD(bd(cz4$ijP!O6+1krGCPMR@Mm)XxFfu2+<Dy+Y!x;5xVnkZls;3sWfm!ubzfemnjx!#s+ua+OC!db&t=#d}$*}?N{Bu9sPq)qTkP8*ag;ezQ9dPs!qk<E!&Y&zX'
        'D~NbC#^UlcqFjRq8KLPS3?B`3MgWlusrh;7X=vUT<vH>lR!f>K-4-894-`dg*t??b3Xu_!Yi0V#iKn>x98YIsNmccHOUpu4RY_x~=j@)Q_SR-kTYFRQ#`Pn^0~-@cH?_1(Ch9w?tA-tp;i~Emed1(G'
        '%cfGYR9)?;t8-LW2ku<wY3S-|@T{Yj7*Z>f%^OT+)hMp$To5iSvnX8bYmdc<Pan`sSS7Q|vM7N^0-Y&elG){rZ*kk3Zh9-D#;eP@^81)Lj*mJcG`!O=rg2yJHmTA_t6H|yyLYvX?5<36FS<K64s~@5'
        '3?^)7Qe@|y^<|-`tYKFt3Tyv$vm-a`Y#?oe-JO%0I=kq9%n_`@pFRKCm)=(5AkUM(_yUR2*WOhAKV>_j|6;38pOO^14+p2nGlB1kXG8+ulTMLP*yq=P4U%g`SS}j&pWI1=4M?!v66`b4uyhPk4+85|'
        'fz@q}urs{O&gf;9rDSBpBp2$P3dzXWH<@HFDkGi%DKE+kTtKZE;vp5-Y6i7dR~i_;WdoyE=8donVp0nA?383><x0~)K^+T+F)y~jUXh-dos^v|cMEOqn&t|7en#rk#8c2vk(8c*b84D3o3CzZC@*!H'
        '5)<+bHLPE?q!_Wu1FyTw%1ndLvk835(?nlr$(0`1mF5UKS&M!~#2gW^6c~Xx8>`>+*70u6nwMkCElf^M%gQikS~$1RRMY6Tn#;5MNNqz2pOj%qOSe{ILmBA?nH>$ctX#FG!s2Sg@ux<LR!Vbqxw~X}'
        't`5(|^hyjbn~ND$BPL=>SEtqKVrybXo5T6kL&qB`EB!l&XVme@-)cs$KSEcckrTJV?r3Qy6H(GEzOFud;B*-6yLazq>)Erc76J9RJW7vC7k0RMq@DWI<+PemT6lFv{KVYkLYf*CC8dttb+_EId**)W'
        't7Z5J`6uKOu9WUnb5Keym(E{Y9=fFgv7j(EF_#F0FGbm1f(RJwFBgxP=F-I*2KgBCqB*jMdC~NLg}9TQ1BeH&wCo{^xY&vM`SOrizGe=y%yk+hoF-lq9~Vm(V2lFN%T>%dv18QY#W7@D&ntu>xq=_w'
        '{S)i-eBOKS<;_o9e}d#>w!$XFA{$8^5A$9ARPiPZv8jl~hFU&!>WKd56m&IgAu7+EyqwJQ+=fsl$M@2k3uQ7{yevLZn?St>JxYn59anZ_a7JVK?%i5Jf!$Qdx$NDizQwR(c(NT({NZt4NJGo*CUGjr'
        '4GnmtIu0w@fe6onUYMhhZqyNJn!O4-<U&NkegQCg2hWJxke&{ZZcaC6(mm%it1h2zn7Jw<{S9W>u)&E+g)-nTMHROExR(0PUgfCZ-qx{hrmB8jUi$p*7upBSNjdo$70uo4LeqRr#duv~Z$V0p^97MR'
        '^u!X+RUl?&*e%kZvPup-J3Ng44hSTqNM$l^S`m`{{L_PRoNOcnEaUn|(B76|pVCs2;^XKgwrtob>4LY>>eNdH0;)_0b_fj~L-=Z{!QI)|lLmKw+7NayFCIJSQ_v1_6}xwzDyZ04OFL6rv7(b~Y<vp0'
        'l0{y@#>S_h#F69wR6Mz1hZl*4+!Z>1gIpM4b2K{l1o{Yw%P>4n$*zcHm|L8+wa$vVx)<w9O6%)OOX_J&<N&z{^|BW1?tF2df^=#V;&JNl;3z%F296CYo>twfP1NdS=v3%!R4v$C^lU7Os!3t{T7_r-'
        'eosY{r=ofP{^kk~IgmB)p3mC4l|8l~r-GkgZNJ0OoC=w6Uzb0bp682GaYUo$5M5ZHdb6@8Udhpc!M+%&?n#K{Vq#n|AxX`p$rJ*I&F0l*!_Z#{uqK8|D|%q`ejmgtHH97<Mn^;&{-eq)bhxZ8F*p<~'
        'D6A}4T~>u2GqQ8mYX;22nvtCLoC6s8HS5hAG{fwz{DAquv#sB5eIEbd<Jo7QB{AQob93-o@(u0-x?e+;1%X49$Y)2Wa}ydTdBo-m{Bj3B{;#{D%4pqj^uK{Qgy3gu6FB-gGPPyCfxte5X7cebat`T2'
        '*bH|nP|?^BnmK^<Ml|C>1Km!#{?*&dN}b}YU%b@+p7MIdQvAdhF2y^fQo&<%B?>chmxS5oGnZTvpxMOQ{Dqg5E<#%HNDK8U`r&+QVDv+=cRARu>+vhD==zeoamOpadgtXgUfcRQ{kRL_gV(|zSPhZX'
        'G%{+Mtkn3iIZzZvyBghJ>bhdbw%515_QuQa{ED^xRdP0#v_QSPCW$S`Bcd{nm!Yo+^y<Gw`aj6YM?m`SNKQwjIg@&~bbNt@Sfu@8C)I{dx@OA`$L0z~st}FzT(BY0Wh4!~W6tt&=U8u5ucxWFWSysX'
        '?_~G-b#3e0-Rrw2y?lXlylZ_7Q4e*ER}|25ceGz$CBq@?RP3-1V#lGM!0u2$mtiqNUkH-ENJG&#Ac8y>!p>xMCNjKS&Rm8kH8dGs4r3O>v#rY4w63JMsmWL68?7uWs~p|y<q9gsyN1*xW_{PVvw-&^'
        'w(j=zZR-$Qc9Y4qq#JQlKo<JfqGP;3FYjg7f70ocM-8LZCdk;q1iECQb&&24KfL{R6zkSgr4rwQtd2Z-Ng=HT=Tlmo$_|@Pf$xp_hM0Y$fFb_&+dtgV%Dvo*!-?KFKwcmooHYfs=7t~9$f@p>94Q^O'
        '=BN<PD&zu>lO~-lQdu0hLsS!@sL~UDWRijTM%+e)0^5vL#L_KM(R!ly1n8-DbW*KBA77_N)a&$zdySe>G|*c)$YY4f3ABHBxSJb9dx~EFFbFzoD{+JLV_G6bsQi%^;5LSLGg^1cNXLo)In*pQ;~2t;'
        'bVrUmv^=mV4=Aot_MJWgH4!TjBW&YD7!y?(6Vcx2CVwVxGs+<sV(9@*PM~%sFU}Y|n=#mA)T`I&89#HZHcAJ%_#l}JS6;dB06CjIy6^0~^ZDoL54LT?+JBF=+lYmJ4F>|Te8x^`V0tENHP>xLxu$IB'
        'UQ27xjYXz!=w%E>h5dmCu#s+7zsUC|NfA<8hJI9`J5Na%<K?`Jmym`^;+4}8tdgs6xXM7LqXwhi=5+A**Qi)$7#7BbVFP*cabMsQqV_$`b}Yz~sD|i`PG)zyOstg)TcpG*-rK}5qg5Fd^$EiXv<fUv'
        '@4vW~--xB_pcA^?9oa-J%S+@0bsbT1JUSRMPzy5kVvLFtkgZCA+X71Zb!_<KgGz<Bp}xga-`UWalbvJ8$;q`@G&p_9B|kiDaIw82XXq0HcIL<A5<fn0L@p~i%3acJC{hBqfA+k+cW!W>bI0`Vd&f%$'
        'TzOThq=BO0P0k6oy(NLjJ1~?wYHq!D$K4xmx@y<h_sSbHD;tXH&1KC6gLmwnzxRC4@a@}u=d~1AW!YtOeV!fbtZBUa)x;`Y@wQD@9-aQqzAJCcySl6=-`QT$Q(Vz1tq={Pv}ZygIN^v}TUwH0N;K#d'
        'N*SNdj&F(5pB8aPAji3S#1pLYsD%%@2ZD|#TL@kW5tUgJkttmRQe;O7bQU>nIcceJ8ptG>AstSQ^xS15OJS;Xn$W2*(a)mz%BbZbmrY!-lg*!<Qt!;l-Pq?FYWCfcJwS5O2j_Cq=e*S=dD(gP<Pt}-'
        ')?ZodNthWcZfnXZ>MrTo(AQQy=KN{-ys~bWb)hKDLVjqi&&|#)$jz(@%q8jG$!RSquM>C9$fxWc-QMtdU7p^we30F-EbhjHkG7sJGkj2=-IANjw$Lrw(25SdpUbKxhL+7WHH*!^_cfF9vayDSv9eP&'
        '+<B)ip(j#;Pm>RjZ)MO3x4PAOqL395B81pgMnCS9%M=Fz4Niq{K!xt1Tp$NRr>?}WF6P7QSk(P+eNLJ1f-R2n5q1chRf5KQs-v7hO;vfLqmkazk!)fovdc)BdeuE0Hrhj%#Lg8*x1!ekLi>p%%`;mq'
        '-=J)DH#^t$&TrT>zGrN7cg&Eoy}G#G+2I|{87RoB+-NRwm3QUl)up$&OZpr_X?0#!W^qDdYxRcw{I<6BqduXyJTD{DYS7#3ih3=Ey5d4lE~zTCTJrV9=EOpjZ`2VV^YKViJ?h97SY&q7CJ+>;rBnw2'
        'Z3~r>-Ks06QY>dwS_Gwr$T+2JF@`X@#IP+jH6=`6exA`lplMxWeYMM3QC5=IlHZb<Zm=0`F)DgiDHf?iO)q&CJ<LWG2&F<CXDg?ETrp?OqOMK`=UROgW`qZHTlXdN)z$NtboU&h&qF=63%;Tv-$HHe'
        '=H8;B-p!4*;}sR-wdK9#GOtjR?`myz71Rq}xuZ`LS&G);E9zaWt6QYS#AkQqR71l=rLDC{o?F(_(9m01ATQ}GK%HF#4{}~cD=W%ib%<JaA}C3>M#0GiPLOj4!-F1Y1Eoxb<N`si6c*N?R(3X}R<*05'
        'Ji9ErthA)K$d;3yYOoru(bURWMXl&#p|;T7&8Q))Mrm)!N*bzXx(W)qW~!^F>2tc;J?U~yy4_PQ*HqC=&AP12p2n79N4mM*@n9hZ3xUsc6;{{I)YeYd)J)f6#6t>73p4G?3(h+0&SYZ&ov+EwWV5t0'
        'Tg~WD9I?Yn`x)M7#eS}}$4dL9Kf^xjj|<xi!~d*h<yl$f<>cmqwxXi;{QUN!qPBw0lAPSq(%hU9(GG+M&g}irOE`U^=fg$7E1<+}2Wp$GSVobvWfXdIyi6fO!543ir&BG~#IxFbK5_+_3EUb`(BII>'
        'abUX-S>Siam~}{mOzCdDOzHY@8QRVVL52oC&oqp{%eRQL3>q2}p>N{EWrsY`k2p=CNO*VAnxKGI)X2&LAoNP-A<;wC=?n&~iJpfvN&68loV&$gXT#ZseLJY&QDNx?;peLU3D<11vQ^nOt{GO8=UB>{'
        '>Br6^%A@7Q=6a82)_Bzx-??qFjgy-3ZXv%?9XOw_s}_d0jFa8%lR9#tYJpiy(8qbWc^pX&*y=WGV{pPqF(`5J<*n%)LHk6nQ>$dqnU;!HS%*kGy^QjRBXjJ73&g%L^mzyx(flGckO((IPfgNkn<ITA'
        '?zo)nqQY!Pj>D2!M6arL*~C8LQ~E|E^d+vsq!2IQvaLLHJy*3+r#EOfR&7kKvsmhqF`_l-bsMY3Q|NojIk|3|&7F(?a@~C{22`KC(KW8s>$T(fUe5}-#&vqV&LYB!zsMF>@NTYwHzOSikrG~am!8N;'
        '3gP9Yd8ycazATIFE6L~yAGEu9H1~M=akoqkba6>0yEuGnnH<f*f_!>*#h^_wu!Go6aT+o?*~wuST8I)`jpBGy7<qbp1uZv1&lejjD@pp?xyoTxTZ3;?{@&Tn;rW;mg{yr3MCEkj3r3ftwwbgWTorYm'
        '(H_mg38AS^{h6VxtzuxiY-D4?+3SV!j<~;==h~|V9r7-2A}u!~?j2cO;QUm3j`q)Tmv|nQ?atZY&W8z6DoA)-pw2{d`5?L<=s_x^g*9n;QK3*ysEAVOQid08Lhw}Hc}}(%Q7#ht3jx+B*-=gLc(7h;'
        '%+lv-O=?v}p~J}}!Dfv-0TeNVqnl%(M;ofD>N#%DRBVE4vaV~gLNOcLVy|wA(;U0IsFB><pEc8{GN?Ok&6!mr6=l8>MR{3Um8m|jb7Z@DL*#unNwD={b;OsD7F42i1(7405#bm$r&NJ*fiC_cQB*3I'
        'ihd4pW|$h4_}>%IvqPptt&Z*-Xf0Z5#-ltqY1hPac-R*O+eolF>yML1FMo+%iSyFskCNlZhmLq#h?fkqyK%ndB`w|~N7&hxDo)@MAqH&jZ1i+w^t>-!4U@~+XFAn#?~1FMUC!_sUgL+)Kkt41`6~M3'
        'eV*+t0r?HOG-qD(5m5a)Eyg@@oPd|DPUOJ=IZ6JB?FbL5cv4P%G`5C_<5`h+%Pp?Zzbhi*)C+(L@-dgf_5q~ZA<#9I(>uuJO1cd?M|UU14>;(zJ{nDE4ii`X#r06SnM)$pL*<B^BI2FIWn^V#U<mw+'
        'y!4(FC%0KsQ>`@I=Jmc5iqqX#xRrcN9{bN`C2U#FNb^#lg1khwdc7w_3YCKyt@kYI#6BnkN+D-Xj#F+dCtnF%NKTjszWwcim$rzsG^2$rLh=+6;c|?qU_J=ckP`^}74u75UP5?=E0B-43P!(a=_voQ'
        '5KwCy?IHOByHis|6bhFDh4qXOH3}5f#OQq$COYaBqC>m+-cwI`pL#0rG5PTp8u320rL&Xu;C=Et@*R}+?bIp}?*vMf(=`WF0@Nl0wh9l^D7yI8&rYiI$atzDWOT#rAcTRr5HN~@j9UGA0?1WeoJOru'
        '3XnvS6k!XEex6~?GFn9|pW6O(<(^Dh3o{HRZA@ivdrfXpN=mBU+1vhpYId?o*xEmj!l1{8Nc$$_S{)kM*=`FTx<3-g25DP}KyTzV%{fkX<n*Gz-Q=z&f9F5h2>KGai2EjT&&DjWG;t}1SwlR|iOd`d'
        'FVZmkOYfjZh4c1r+221lhQ+f2@4WsxZN(n^l>3A`DUA+#lH#>4e>y!tg|<H$uL>C~qL5MtVGEmqIChg=9BNa3DprVz`nt1XjWUs!g;e&$&<!_MT9}GOgT_q_nlDzYCb}3Z@<Mv@LL9J>r!Q6y-gs5?'
        'nNprONYsgo)0{Uw;n}dk(>yeERNU#$$3J-m1>`9yxjB@uV{C9}baZHNEO0G74nQ8LtE{Y}A<!MlX$U1r=TpDVZZ%7FC((~P(41C4Ctd$KTfDZ66B5y5CQd?(L`!M|9}yRE1wP_R0w3)pm4O#_lGsx}'
        'V>Q{i|KV=NBBkyk1>3G=_5)kVTuZF5Zo0B5Bp2q;qs;Uka?(R93s-F?as4DN@Iv5)C`^rRol-<q0UdO?JAt5zCJrrPNb#(d3XwRZz|TnRPK;LW415GpSQfZ#oOnYCT5X4@s=p*c<<ZrIUYxfQWCC6D'
        'BZU3GI^<`ey10^4KeLOJ=w~)KH%H33=a?2PXCuMJiR-K4<&bP$4#-+clnn~1W$4cL@X#<fH;sSjN+CA~7qdFQ;NF6s)j-R$(nIhPT0LL9w9R3<WOP##H+1mee^eeVcze^PQK@`6c@FMkCt8x-i7OTm'
        'L&a#3@{EBB@?0<oVw<Fad+XoPCN2m1p9=fvrqNc9hZ{O{Xk;Y1CJU=6kz=2AP@4tNU*XP1*7B-ku@3tEg2HOY3R*`uac_-`9AY($5f9c73uUZ^T%IsN2`|e?ekQel*g=k15-VT!F>Ma<0Fgrwj@Nhd'
        'HS)qNYk{nW@8rf>YqHGdteRF)Zrt#D?o)Ou{qud=RR`3U+gnp<TxN4RZ8YeTl5`k2xA<yvma}&ZQcoASH*x+t5;1?F9e^_to5g@lO!P~7Hh=Y@ip^qY3+250kO&8Bfw`?B1e;e@gRu#&Z$z5m^jbQ@'
        'VZS0~I8=r<@z9`EbeuvYC31b1R%?jYnb5L#<|SFR83w(9uiz`V>G;?<O>%ZkZ9-g9YEE^dC=I(w75CV`Gm_{oorc@p-Y%9OgFE>|l%_#i{$V10y`>R9x5pZG0rdbkg#M2M!ui;j94NP|GL|<kbYUqL'
        'w^r=+HLh%KtbcK8RQ#SZ0qzXG7;ZIm21X-&7DN9dh?ROZv|X}F;jY*&VOx>nkr=xxd$#_=snPyL)@C-*f*K5P7Nb;*hH$d*>AY0-CB2N^v9O13#}T?6x4aD}XWMY}YiR~T7h_KY6aGjoMvWXd5JO0k'
        'P3#yHy=FVtYGX?R^vF|bO^icZQkhnomg~+cD`|YY$YLnS(<f)t6?0{_f(nsZ#qev;A?6N-d7h4uORH4y?CPwQXA2VIXuJG!yX>PBQ{?SMmlu}j7&5A@dX02D(W}{6>Gf%Oy3&*kjV6v>LPT4>fYgzD'
        '$-#e5x-KAgQb+$IPXY!`&ppY_{CnjM+`XLM=VMkJ$s=*(UHX3%KFCoE8pX+&_a4b>+TX<TgCCMVa~YVQ$?9Kwt%^~B?be^$9=J4tD?arq>zkAOo_yu=cg4j%Z6;31Ln0<J&he2r<)E8TK}_AZcZ)c2'
        'XR+C(Sail$oOe_&;~0HDOhobj1_Fu%?!8kfp}AKk&An*HuGj)w(`^aOwt3QQOV6oDGq^yS#IKK~`A;CtE8bhAcTuMZbbgY)OQs`7U}OPiH#ae}UWM`7SQluVAk1x2oP#*HSBl4yEO<nU$06cxfCqM>'
        'UO5-`pe?!pn_(ZA(XT4SP=T=lOqs)H8~!fBUY6@a*qyKiQ)bxvIyeiTn=x$<LYUFsr?u?ETK7T?l;Gb5EK4EIf@vtmQafQgrk;&8?7_D=*v4Q&Efm2#LhQg;enh+d7+b&^w!svZqIfN`)><W4Gpxth'
        'JjTvp5EN?>VjDhbD?9LQ4rVdsER4^x*3AsBIaay@y7AeIcvINOn!BTFuw%*)E4>%fcQV*A>=zB@2+X3}4Pi5d{hq=&?Z-6!(wuW7`p{h3?mFmW@qI`?^D1iYlrRiYDY~6v#)pOfuoN!}Rqz&ensD_W'
        '9FHi4@$9xGjg-crolAh8QLw;e_<I=c#@~D4Px$-a_?M6(QiQ)Hqy&G<2>pL52s?dJ3T}`!w{{Oe%FMZYwn56mp1G}%vTbVL4xpFu1B7mNB3tM7?4X;t>=Xn271GjJ%k-paKc=-a_)NGN+rN3$-|I2l'
        'F8w`*_#J}>q`$}DIJ}9zwLp?cCF@5F_RNHKN;2Y*3TcoI8JJ3?U<5{C494M7xDLJz&%m>A0-l4Hi4yftGRY)n>?a4N;9ucn@O`Z7y5J}HTTg#U3eFkySB<}!!8h<X4eM3HW{fXl*n)w=pA7yTev08`'
        '46k62VXJCvSB)*Jv27gtm}0;b1Ev@-#en_EKze6T*x)lTieU`HI0nV4l+D4D*xpHO?<9kNA9LTw-1jl}ec%!|Q#vNTk@P0GPy;~l6M7O2Wb{d6!9OytoW#G62j9im`@wfH{z>pNjQ=T8R50faRu-h+'
        '_k$-_ic|3MaP03Q)N*O5%=^J-g1=|+KO;4`<@#2_p8g$Eo{7Nfli){KgMiQXAwG;7#r6%>-&a_FJ_!aGL}V?Wta!d3{AfixZ-k>7c25~jDwImJf2{6zX)D1$F{*t+TNP^ye!SeL<yI+-SZZbeBur`U'
        'Kj|H3Vj0%PJ7L;~`tuI<=UtZf{)$@8_#WM#;HPvg7oY!<Fpl6g@)c)$r0RQAPAKe|+d0#JB971>h;qf^A5zYtY#c>tyIbTU_Um1VkDmm86QUrMB`TGXvW2BqQtob6_U~beeYygxc$WHxME!RoxpIac'
        '#Gj!*p9J4S{QrVHKe>VqR1ThD5HE|;k5F%{MV;kdQOu(xa9Q5sMgCyghmkmnbd)6gU5SV9ucS+4$<O_xj?n!~9vH1?{i3vf5~h`K=89Hhac0>#os|B+`NL@bZt&+Aj#4_aF(c_B%<*GyPND{SgN@gB'
        '@cms$<GsI(fAFX{9@zM%a_L{jla0f_v++aq$)^}TU?cWjiEeL%cqr;iM#J}`De?alcP%kaRblu$o#{+loS6<x%P{X@m_gn!Je1c)UAPd`h>03aSdeJc#0^^?E5R+g&^TKr_@paMCM<k3k%(3x#*{=N'
        'R%DPgqk~dL1nYPHd+zONd)v-99k_qm-rmP~{NMjN=Rdvm>Y1|bLIpj|<<CkvS%Zqv6^)c5M`8_fMvF6rddjUGDP2;}&4Nr(ztZGPlAlRwyK{F3LPk#=zG;3;<PZDue!`Q|l6u6`o9II8DBC`hpY&QS'
        'mec4=*7Pw~?iajzCM)`dX;+)bi3D4#ZOFLxN{%e>Ob8Kvj^%GjZ>5*K=CJ7_`_J=P(TS$~IFJ0o?>Wzcq%ECsWJ`{TR0!|gw#l)S*n^~SHsj!4?lXP$CSA@)`jlzMT6;1zt>xC$evytF)$E&RWm2x)'
        'De=zJCKAX|e||7^Ojw$FN{(o*UCN&~{YhKCJyTkySL1{qVnsUPa5z!$?Yaid`?B7o=VT93`Ey23vVurLIJKX2P+J4(Ps)*ZiA_9RrA#CkH^chAzZAXvK^H$-gA2xoWec{%U?uYGSPqSlAE%0ODm`M`'
        'bZymHYLL9S;rU8q-x%XEVleik&xx)oSo|Wc`bc2T@vNS|xm38$^d~EPn{@n45tg}H@@;JaTTXQRQ(6w?p3#(JsfxCa8sB|<w;hRkJxO|TZ+f;~t4bZ|{P!l-I9H~@X|V?<MH1XdF;jwyjxf*JDAnX('
        '#Taj4w|e+(%Ufmh7m4x}@h%w;ALC8)M;t5b+8Ju5ZC$b@RwnJ8$;>w%^&8vFM>=pvw@My$c37EFVb<gBbiL%jKbk1FTC?L{6{I3|+$oV$rpW*3|9DHdaaFN(oiESJJb&a4%E94zNI}NaLD&Dg`lRD)'
        'Cz{Tf@k!FwKu=E-a~(%m7Bn*#TUbf!YL$^c&DV+BC)ah{s?Jk5V-0(r!rwN`&raMPf8!TPFG#(a1uZ>S7W3!o)w9wle_{Jjn3J1rJXR+;sH;z{K7Zh#W6vMdU%u+EKmJ~<u5ul~VkjKq-WwR_=P`VP'
        'qe$TjzDAZbi78yiWff3OxT+#5g6pb9wO~fIsdoIWVk(B4s#|sAmg-f#_*c)qBd?aLA*IwXsX^(CWuw}pcBvridt7p2O?v4an)Q=+&_dErid;f!(9fmk2q;EsK%AuiVW^*14oF685W~EC1glumYEl?$'
        'Fv|VS*uwp-*hVXQ5ANlC+exdi13S6D3-|Gw`=NjD`w*!adr1A*i-&pS5j@74_u&cdKZ&Q&j%V;JOM4E_vvn_!TJa)YLYri9mf|2@<|yuUy@H4wJA^L0N$SB{c$<BD2k)X0W8`Ll+&sqj_wYXZ^Z`EP'
        'T_2IU@G*{aKY>qp<(JS;{!ij7@*sup(23KeE}S8C;w*mT+4J}bAzUDJ;AdRq{;#;qG2?H<X@%g_M4YD3i{D8@_=B_!)1<AqO4@)wN$c?!X)~^oMv)_}BevJks~-u17%>W>TQw2sm>@kYNUtH%ZP=os'
        'DvANsPSiIF>YD`hm4f<8qTY`|H9+i_YwR(ivBzqSJ=RLDX-JK#UBo<qN7<uAY_Y~(3HA--e@vd88keU54@eGcSm(&uQYGkivM<|t-wx;}v+N|T5L^{;)xQ?rgT1oU%tcgLh_(u%Aq&xVL9|5>jT6yV'
        'h{UTTh1YO|ZPbV^7DNL?^eB&ylR5;^4nb5A(c^5jMlpy_@folDoD{?tBqg{81lJ%=QmX>^mZXUB8A_7IwOMct3$9B9*RbHaRB-LHaP1OY*9)$rg6k&1b&cS<T5#<WTsI1?s|43|f@@T8T_(6jRkPB6'
        'ITu!8^b5Kpg6@!@yHe0ytKuq-4TA2V>QOyJRAW4-`cxnHHPStTbgv*iAV?1j(sv8en+55Jn-wH?mB}K8*oQ5|>_K9+4^QC$&xF{IYektmrFPSnHmFYYsV=^DORg@eb9L-tMBeq&46o611@t@5rQ~}S'
        'fncYuDR>}wm3-`3h#1I;maXpzA0O&lt~+0Bjh>Tpi6{&HplEiYka<ZJ<tVD=UFI{|EzJ-Xasg((JL|U5X`5etMLifR$`>Uok2JhkD^<ZG{-2mUG;8TNU3TO|b)Hom(c0tLoX@OErdGajP9wjWTA4q8'
        'xpyL3E6ZAQq~XnQXXX?QMLap4WlYG(Zl*+r{xLc*=9{@o7IG=hOt`7FqxzW1x2&uiQ99aR$V3(JqUP1eL(OH(!oFo^IaiUhX2R^eQh<I>M{<xzE+YQDO*}wUBDr?)=^bM4W3=@Bh>Laa6zkq4*1cQD'
        'aL`ZgnZg5ltrtCKjJ~Xu-fJ;h+%+pDn_goQFsnuM)-3Ofg!heznxpMS_k`sYG};;R^yRLy(wn^2#OY&}NlO|SE3~s^)mzgjZE<wJRmyI&Mm|d|*<2*Apkz_Q(zX^k6D=#f+pMP<VWb+6^)#)rhNjb7'
        'Lt}0K0ZCZSUj',
    'sansm':
        'c-qXpd3;;NwK#s}Ug=)RmKRx@ZF!L_Te2;Am1WuTCR=vAZ;98$iFZ43c4r}wg%I`tEn6v2D3rFWZJ!+W0xhq!DU`NAUrXr*^tF$+(1rHVjn?w_%-kzkavYZT`Tg;WGrn`@o|!pw=FHh<?llkq(Bdxz'
        'B)2xVY!I#xQUGpF#ZrH3U+<>(uKMNkcs~M=dq?Z0!KNqPf8sp=nxL?EQ%U(yzw++@<W{_&nBG0Pukfz#+yEf%1K{n`hYwn;DLM`y?HE4)!rZ?3-BTs}#Q<>#pQxFiJb-YJjO}9r)%>mt=brzLO$5kz'
        '6X4)iw$Dz^RLsA36Skj$&nvfMfu<wwal9YE``qoj4<32>?gks){{ujIWY^y5$!`|ldpkh71%Uh7?#UzjxTlj!@c9vhx9pkRJ?pV<=m5CkdVIcZ-`)cUSMGvxfScZ>&-X3P?o)j0Rs%rl7x4a7ptK=x'
        '&8bG}E*?*+{VOE#zr_;xp9khP(d%#g)6cC`t!UIaihR5kfCK3t*5m&W`U!w~Vx?-iN}VIsTm472Q5gKah@&3{CDts&>vj0(x<n1m1px)uPu{~Pz@6rh`p_v|u}(Q@h;Hj7z?GEx;rpSDfi8F!EIBC>'
        '4hlaJu=pnWjMH;x=|~|C+sfybK>va1VbIbm|0~P~VTgMHT<fN1@R^j7S(?QBhow#DY45vO{$0?}D@lbRepb4Y)Rliq2?jAGVj`IGu<UJa9O_uQ9_!N7dQM8>FT(5Z&XfLx{eDPNbmH{}ggwCOxVZcA'
        '8l64?mFJ`?97l9|3|c>O3L@Q~2RlvNg^<W?TzNkxl|e>K@<8E7N&FY^I)U8e#_M`%0#i`Fc46{=cp`Uz7wKPkPU^*edO_fNSN@3X-j1nLN-KZBYa%8N^MA!_8eU)LGzgQi^6zj$KIx>1q|0e2l2`JF'
        'SljETE*bX^Nc@X39kyb^v69o+u9WI9dAT%vzBWza^V@O#(R8<T<vOtbM@^+*<m;q_^eN#A@EV=+!5y8*XCR+^3D@awkl*@o4bnC~2c_f|aBzpAhT9LN+##I%OE5o%c^$&+Lw?x?cDR3~iZ8+YKOrCG'
        'f*w{tPiCNijNo+u;^2Q#4$$-?lsuS7F|IL8+zj6T8p>$md^l#G{Jb6OK7{xD%KPMxxb9wsTyhWI_aQB>#cMIb<bVrPBDn^y*Wh&rwz&hZpTv7i@KY(VcKz7i7}nW=WnTpse<zk-jkqu1wF)YEA6`#l'
        'y*m&l1>3>I`11gkUy5sMFDAMU%8@?Fn0QRNm@Jrba9(oonuRGIY4{IJk3l|Pi1p86Us>3Oe5HD9O)6if?0o4UCOxKnIUS737m^DxadKL~)X3^kEy1&TJkv0GQ1B_NJqt?yI4FT?I00WGI^rZ=Qcv1Q'
        'H#xySz&~x#Thc6<mK=-SdQ(oy$_kU@rQn0R;VZ;Qib*wTBpsv=VV|<-EUA_Z27A2>`!zV{-*VG(*_$iBRKB_L=G$+g&V9p*7*QNI!1v)T5+pw*zbAj=6kJ?vJ*JTml!zpUB$5(RNAie`7!ZpDQcifH'
        'B^*g23Zf)cq!LG=Cb<Z%fdtTj39+^!hZcYvJm7^|sDl7>Lof8f0F1&`*bX~jC+vcKB#k7KbW%(7WHZwCVpMilz-iQFH^Xgk2iyw}z(Wv(C3qbE6P|-_!t;pt58xN@I=l(Lg#RHXq+u%Y5kgd?h?F9Y'
        '%7}|N$SBE&-;r!mLy!weA*qIC2$3!D2Vy7jWGnm|-X<1!AN~pdB5_Q!)0t6%8sbr7XF@8ZgBfSai5ye}MredqXoeQ(gbkzuI$#R6p+=sB-OvNygA3shTmZ-62pq$iy%es8Yf#sJ0zL<yg}ZR}u7*e9'
        'DR=^&gs;O_i3exu$M9dc>RyHahHv0X6yYM|mBXNdqmT%ffEF%;6u2Cc;1qJtm0*CYAPa7Q4EQ8u!;O#z*MbdhfgJc0<iV|w3!g@g{0uk%B^G=EdFCEm;h%?MxD#jli%<dgLnS;2Rq!R`rmrCXeHm)t'
        'KcF7YfFB-#26z~n;4x^2XP^z925MjQ!?$1)d>b~xSr~*DU<AI47R-w<1mA%%cm=k=%di<<f_eBk%)n1z9DWFM@H3c(*I*W<zyiDhd*D~F7xu$jZ~%Ubw$N{of9pvD@dHk(%Mygak(N=5rSl0$?C%T;'
        'n>LRGE6l<C(TO?B>A{g8mpA#O3W+j3ZJRP%tw9(KLcrF1201M-(Nq*9uApUNt|-X4Y*w4KD9F1kGY|8612hGKx`1V3qG^fK2bz}h_&|^g3>>ipH8#uyCTD_*z9VNij>Bex*4YdzEj^QHAWaz-%-WjH'
        '=!g!V*@DnFGCO+4NI2G^!WHD5K|^4K_7^k;0y2QvGGhro+ZR;WH=oHT34xaBmY~owVh!?nqZ_x3Ah7xLh$Yz9hedvb4pz}z)##{YNrFa<^07$1vjj`&^HK`=Y~P3lsd0MJ5{&B`nZObYeHKS^l{8m5'
        'VV)Qr9W^7hf||f|5H^kkp_2kz@!s4S%%Zuh&dDc|VVXibp@gZ?(V5B7AaRb4$|D%H%;0!zO`}CYrOSdCDDoz8Ok$vKBq-XNf+|}R&Hz@KC<+RU+(-$_%#t|OWT6k~aLp3>^mkA>(J~!W7FzLPz;fDh'
        '8v9x*Rpudu`bQ@E%##~OM{J|kQA^OjX#}5{DP3e#ih`mms17*K;G$$ySK+O#$%gD=YnlvlQ*%Kwjfe!r!lIzsWue$6;;<AjWuYwu{S%`UWTKg28|ONsPJ}>9Q=v7&IPtDnM$$;F5GSG#z@blAT29+0'
        '>7+7ZgPBf9&|*d;!&u_f+9sQ&E)vdDJ(!ENz`Q!N=t_w$HlT+SG{CoDFJ_x{v=Es%$+g6BEy0<|=AvM-3qdWGU{auiHh>wNp<pt-+lY6`Y`(PEP%<Nm1!*viJqNXc3CrmTOHhksD+;E#ItNCU6f@1E'
        'xxs{4+mWK6&ehpJ(z!`0G+VJ;$IA7tB}fSjjx4351cGF;DX4YQC5Nolw3I}DCF8FkG2&eCd3_^GlzceerqejX*llv5)rQr=d9(DKR>74_OGa@dt%!dsmc~xjd8Tj)KxadG1%gn228BGEErSac0@pGy'
        '5=^l*Sz3aL$bJbnWVt5G#N(-{1jVNgnwpv@1@!ogOfKnF&fqmpa}JWrh+{N3i-IQC5~0^rq&K~$xt4f(O?NFR=+*36QqpUNYe}HjOxKb~uUW1o6}@J=melm>blJl64+;}VX`7`uNVd||QWSJWJv2rh'
        '?w1}GMLo1f9xh4`EiMQqInO&z9Mq%IQ0X|M$7jXySrD%r93Q>faD4Qdi{qo$JRBdr+HrjJ>cH{QYd(&TUJG!1^je7Hqt{}WrIs;li3__;ov@(LBNG8OrML)-DbJR=f+fyi39iR7Tneq0^US7gvdTsU'
        '`v*dp>FCSDQ@oTYv`~%<mK823iJ@f#g(4lLJBmE#gQ;*?JPdOWwkE-}oZBZZ+jViF<zRe-nM2L>wyLEHVxVKKM0(%=*2f<g%Vbqi(CaET)fNS-J`5BYdm6#3af-m0XDPO{Qjvh9Z9jdw)z*qKWCRr-'
        'N?p`QRfHJyNMRq!E@RMyU<wqcc?@hx15LsBfOGbAvCU$sJ&kSF#DZChrS^h?ttkv`2~JR%;_n}MSYc6G%nvK<%Jk7DDrw_TXxmr~+lGmt5LmlhC#bZOw2~q)F@sErN);a~0+VLUPf$s>w$3D?hVtLG'
        '0q59;J#3&FD=xr#!S>ea#3sp90fh)oh7uW0c}}a?B1IyPBEjQtS(2{yg^W-eriBGdm3EmHwpt`pUF1<Pjy>OCYo(piS*(wckPb$obPxtciY>LM&?)wEp@rflPeoA3!@Krq+eMnh^|)Q0EgNO|hA2z|'
        ';pv*72F}_cho{(&@}rniaYN7)80j;kPPNpI7B7_&J+9lvn5P@feKAj))~)+NH3F`n&-p<eHoJl~&eMn+<uM%8c|mbPi-V<DqlFEb@~2&*{3IG^P14XQgW7QU6ywU1+TY+>ibGu!uJSQiy7m7nE~aCm'
        'a;(;dqAH4CtfMlXttfzf&M;Nl@UF&bwaIjmM-w4IJCeX4Eqk;^aE0rNgO#|-JI+(yiOmtcF6hO4mn&F}mu^bM79_W211jDywR&8Xp@ZF+?RA|&hYvG-m?1RN?>a+R$wthul1&t*6*B`AhGqsS49yHt'
        '7@8S&J&dw2fVmOO5tbWuJxrvs&6tzQwoo`ib7K^a<+f5dmfJ?*SZ<v5*@Bq~+9%CS(mrWsiuOq}(-fu+Gcy#1W@af2&CF34nwe*KHDhi&!;9v2FuZ7Pf#F4SI~iUyw~OILbGsQ{G`EN0MRR+R#<h_N'
        '+{f;Me$4KdvW=Ksq(o<TO?Y<zb*&6@P|8x6Lkxz<Fo&^nU8L0u*d42JM9R_{7fM+Qei61K100pI6yTVYr2xkfwm#C{33kW8FP5?t{G^nn;Fn-c8Q_$Zr2v;oSqg9&!Zt+OyPVxI@GGP&1;0|tQt+#='
        'rVMbkl%)Wtr7Q)w#&ss1S++sJd`7|XE$B3%7#wYK234~`KDX~kSXmbVI)Kk_M01jS0(G4vHuo)o*z_1cLy1)hh4jX+=~6T+DpYncRaC~wMSWZwS1S}Lvz4q!)ATi+U+YistDhD8=+4JunYQU`=;Vff'
        'XxWoAJkz|CORnn2b$!(cy`O1b%BS~Fs6Z+Jw2YS=wCJm<lRy;ytELCS59mL?ria_WRSNmabfq$}@CmYVc~Eg3D)Q!sl`{e~H^ayKw+Da5V2sA^IX%G20{805yPRd^y_E$>m43KaxwGMC;ap6;@YAzc'
        '^Q>IA8-JRhiC9+dAdZ!r!}r`-65zg1YOv=PxEyYQ```)m@_!2Nz~70Aq>;nq$6P-*#U0=-=C0>H$Gyq@nJ2uK-^9=GhxjY_PxJTlPx9a4UsY%oUsb%Q__^Y@ihn9Al+DUP<%P=2mA5GGQ$C@5LHSeV'
        'JIcQaqR=CZ3%3jR3O^8jCHzVFm#7h2#be@i;%CJN#ivw)YF>3jb+zht)kCUps(z$;Q}t){({UuOC+_ulUwmi$Sp4?*ziU*QG)<nSQZuL7uQ{c;PV<uHP0gPZxCC87ZbDr`Pr`V@zJyB>&LsRP5fW<?'
        '_a>f9ydm+P#5WS(O(IDtNv|ipo%GjaNRCf7CR>w>lB<)OlSA60+HYxJ(f(Zf8|`1Tp_HR3SEk&S@^@XEZnJKu?wIa6-Ceq%?mzW4`cnpr!D*;8G#PpfHyiFXJZ|`g;Vr|T4gWTZ#uQ_w(P^wSwi^eG'
        '7aA`!K5P80F=R?InN4<6rRfW%f2XQab*b5@g{ilt{w(!3seegbPE)0&rrFZmY4vFxY5$R~OrKA`C;iLmPozI*&Ne&EmF7lsm-$;6+KfFJKgjq+W<{nyvomujb24*R=CRBxGjGbgEAzq3pJW-ca<ay<'
        'zL>R?^>o&^vlZFN+2(9V_OsdlvTU$iVR_Z+weGaOma~}ixUI<ci0${em*(m6s`GmDX7i5b-JSQAeb#;p`+3s-w*B9ZL`Rlm(y^3Zntw<BgZVEN2nE*^e6irEf>#UvT&O8@7WNeGE_~9dbmlv|oi{ok'
        'aQ@8swkyq*=W2Hya@}0Cp=i0dvG|>mOG?Gk-qM|=pDweN-B)fdzt>IN`R;&w-2H(2hwk6GS1LLx?yGpd;*XyDJ>T;zS6V8&Di2qFs`AmwA635VHFzt%JG>87WmMHxT~M`DomAaby{r1#>N~2xTK#JE'
        'TRx4i#OL)j_*#9vzG38EC5^>$9^`)>1W<zplAy+4m86MRt3;*9bEFG_2*(3A4?H3KFz`GXS746xDii>T2?{|WU~OJ22qvdnYt<5+PN~(oby{NO^SOjj;ma?DI$tSxCDcjodWk!`?BnhUy-sp6mcL4D'
        'p<i$tmOo2!XxtZ9A9p8WB0?N=KN?3AK)O1EC4D1)11Nwa3T`{y=j>J@R>Vts%<Gl=NYAK05kRfNc0{dKE2z_)NJ3(BSVf(i*Auv!z=6il>;9=X_EBt}e3F<+^U8|UKYuM}XS<IgX@M0u1F9vC1kVIL'
        '&IrWy5r}rUb6toVA`q?cnROwKM<ANu4he#bg;>R-8G`G!u^55qf-kIvSaEUBq7-8gAd)`vD$2GM^mu{0oj(IuzD#R&z<1#hsrN_LA3-Nv8{M`vPyAPKo{~TZi_!$;V==Gh_<3X@L7^7rRcH;sIGYww'
        'D3s%IBBxY(l{jY~4b-Q^X~d3nDcWT0C`l{*i&tmjWLgc8ACFZeHr}l#$2eo?8R8ASKsrP1p}&li-K7uxj5|C1(!?v%Pd>@bg&sj39m264Ld+Av2-z_GsER1LFpp&+UP=Y0L^kJF(IMjkk(up-02tS$'
        '0Ay#TnT&dE684Z_71eY-xXX<Oy&xLtZ^X2`(o<oxY1!3ovkk4BJhh>|d+^keCvRx&`P2=M1v)zek8x+mX6pLY>ao_zDe~#cviaqIdp#9CoDmo5rhB+oArn5;8O%ns^MK=#@s%eLH(seYL6_$wnr93-'
        'm=tgl>!8OhjnTFim;kOBen$-GheP?H2Q|2kfH^(Yn4E~RLWE3`DXNW5WscqMsi>^PQJX}&-IgN=2EEaU!}Xd3f$W>Oaby3DQ<vRn+@Cns-#G5^Of(E_OW3dfO!DZx2Nv(!a`{1_ZJ_C*!NH6CTl$0x'
        'KS_C(jhU^71ZiCoBjZRC;dTk)h6qF(K3@xAp>&fVa6R<Gw*l6v*}6_m3UNFF5g>`t5Xcmit3HKXr9wt+lL&2$;t`Hx@={`=^&W&pR#HN|8XFO<$|%OMIo#!*WMq_I-}lJU7fu{`=ba<m*(V=*@QLXa'
        'TsDXw>z$22Cy)KgHL@UC!cT?}$lx7`((}ZR@Ej+f_CR+8<6&fVsqhNAgkx8(K;$+4K>%!J<7lzDc($fRwVA4o$eJD^-w%D3422#f3-bDvN9kfbV3K9?TWjV?g18|9(FUhJ1fumk5XU1BO<@S`d=LS6'
        'ecd)zF>OZca6O2{2t*g0UJHTJyO+&~NtWKTY(tUOwBbysp<9}Xv~vlqBnpLBfs=5aXFdhepDqG5sI^Q#rmvD;J4C)0x{LINmXP$XO@w{~vdp;^Wlk>q_oF#Pp`;Qs89R5NoDg_UIEj{nQXw$G7%h85'
        '6&DshR8l!V09+KkQXN%{yef!P35%d`)pII*Agpf{mdUPBzlng=lAV>Ak!I2+C1_B9<&s==tN>dp!79Brk5y}Ppd8yhdwo~W4Rga6wkGb^3=DK^D=HfA@C}r3Un6-PO7oHA@%wh|ynnKOSBuct-*K$7'
        '=c3l~p^7b`TlV`}Wtnm-vm>ms9r4&YQs-92t5%s;A2|m?LuW;TKpyGAS%yf><B^&HqK%PP5*Hn2>p3E=2q<`>nCA%P5<$uFyq9Ov>f8rDe%<v;4L`TmhQEh)k+xmCLQimKLobukWgn>seHZc4V6T!z'
        'VrNoj<3B_RD{*yI9A+c7%Oif^T)g2M%u+3t@YXP<=EAad^_EH0IChW#eJ)9wB3{(mW2@_3J`3BSd+bO#aMKfD5(Xrmt=s}x#<*i?zVc5j&t^DE5UndOtqXBH0?`zPh)9q@?DM%OhyXa(%q%7DH=^)p'
        'UitMJ2x^&`m;{j^x>kO?1|o081^>gSO~)vZzJK8eSKdbG;wbz(SDsx%<2vM?RHTg-dczWi@ElLLlek)$&Vorrc*&jT8C_!jBm#6<DHWh4TBW?O9A37NJUAPATt$Vg3pHd9X{xPn-c_@Z+<2f<=-o8b'
        'Pre(f=s(hkqoCMGJmHq;P3-IN@+rp4jed2UT0nsp@fs2d<5~sJah#V!e4`6|93rWa*f=ExF-&7jf{p^(lcE8c*m-H_U6OP0J449GUnZME-wEv_%@e<7oPulb6r-+3T6^gChvjnyVxxo_2?edB`v~DC'
        'kWLa7YswfR@yr!dYPAY=s<fCW2Ah##?+k0d48{@O^*J-#vjl+{Z6G5M#x%OT2hOtcq-c0tjYGfrGpMn>CszJU2`i0-&&9E5py}~=70<8IHAx~P8i%|*q?i&mAgW+Aph?lD$O^`-(^2uj+j#BJ&HwdZ'
        'H}CrTk+0+Mp5$85A5<;>lM|Q!Aye=srs3)zQ(<Etb26z;i%ce=0*Ppcu10zEiO@6H+cR7Md#hajj!dze7)|SBtJ1L!O>bh{S0`H(&z+;EH56M3g2`YmEJ<Q&cE(C?I?k0jHqI0n^2cj=P63Goc~>5+'
        'Nv0=N<=wcrxCvZbHFVTbPkhl&B#Ng%iq#gOIAP1oX7iv0=?N2}zir=4Z62e>*SMx-cc5>?r{X-zFH#Sj>W=47(<gx$c1l{?w5p|*BzpCSJ#$&x#y(uHT=p8Y$plP>WV6<cN;iol32T%t+Ps28@{V$-'
        '<|P-*-`v-C^ZfQt_4a;h`~0Cp^K*v|QE%bEeVaGmci_Oiqtl-}dGdxEPM-Xvto@#2vl@_RHEWGEEJ555foO%Vt_yKI0?`Cdt?|&;_R<V5t=onS0S;WTufZ9H&jLawhas2vH8mC^ZFa#o)@ze#`~Z{b'
        '!#S|dcsk*sHU2t6C=58O=}<_FlIa!~Pk53_K;XK}>_(kRRCqHgJ+^@Yl!8JzuO@W%sY<Qvj#qJlfL2{xj8*3jgMwNew&sv6$B`{DCkWy=v(@5>N(GZ~F}zcTJfh}_dPk&*53Tr7>iDAS$ktwVhM7Qa'
        'j=3<S(1Z*|g9=HB%<4-g>6$fet0y|Vz<7}|W5f_7hv#qZ?Y(Jx*FgsfhMp!>q320gsLgS(t7EFHbgHvsqO^1}dF;Nu`|jK7b#G=4%;xf{>6W9tJ;z#GkM{N+Z2{S9oJ0u_7p-e~AgEC1skIum*ky5d'
        'o@Y$*p)f}yHXfUb%e4wjgIFc!(WXT=k_H@xi2A~-ufFik+duWG+qtucwr{^6^f$8W_(fq%0!-5DU`)a!lX4PT`igma`kq&E^Q=dK$cEtuJZJWyJ~4seq)XIMHIQr7swA0gkiA-)L1!~i)P{Cla^aO%'
        'UU<n#T*KVilZ$h6i?@(py>s}GB#)lqo<YvlLq6Q&*O*f|UZF!7%Tqx~xi1$KN*>kDNdZf_D?q7~c~C@5U<#tyEoTiZLHB?tcf>$`D3Bz?3`PS$jwL<KkZ;UK?DTe<3dycS*T5Dl%0yFMd8OCkHpTD|'
        'S6H3em^*({PuER5cHY?4(zrSFD_wT{?0oZ3$wWu{L`msHpd(&0b>EKd4@^%#uzl+8^8L3cloxMqyA7R*&SM?z$2!6@w+ClV2N|%<AEzRm0@WfHRwL<hcoZi|Df5gFiJhMBA+w#60W#8!dTdx{OS6h>'
        '?yTWJmdRvu;8+-M$x$p~-hX*(d6`$K+pXm*YMx%IYi)17pF4YSs(v&{RqK7}Kb-}kcgT_2>gqaKKki}Du}`*V{<TKdNf0+gAll&5Yavkg?qRyOPqu9S$ZW7ml!qh8GexTrGGtVoMRW`~Trwwcy!_;<'
        '#kw{^wg#AIL9iV$pdStuiI7>cGR&z)W(OCMB5{o!j4a_O=GM5IltD~c9MywlXz+NOus3eBuca%qzh`i+sAf-h|G_5JUR8g4eQRcC%h;}x#)HZAd)md0zKZg!5{FLj?)27et*G4|5bAoWOS1E`lMQtn'
        'D;l<zQ*FVh!ze!>Q~tl#*fbKv4H1YoIB^byg;H38V6n8%1FTcCHMS-@;VeaxM5vd@okAT;GR~H)A}n0i7BY#VVXhht=u6fey5a_#_N||CmY;Id)6>g$g6w0u7*C8c4LSISNGZc>R36dznh|MmMA7wn'
        '_ft-4#qsQAtE*AQmS>7E)(Ki$81{aW664i^5_Cit_I{Y#6Yc+O89Wx)HPY8NvMX>bx$($G@?yx-KRnz|uN#jvQrsC1Y`(V2_6)ZMcM0P92t+&Fy)MKJ5r|g!?79%gBM?n+*BY;NEgsGA@Vaft5X|Cv'
        'TDEw4n8hPQMy+6}#$u$+F1YucHjC*DL?HSIJ!{S&xac;55r_`>!Md2Qj=mE<xrQt0j>jE1&jR=!MUO1vawJH$cEoXux{o+*0thM0X|odQ;Si!<fdj9+av-#V2KE`QXW2(N$&S9%=fl2~z@sjS_);8o'
        '8K~<Nj=98?FxHoSDQ${u+4Hm~{ExmA|KCp^IDLB0>8lStbK<hgu*;XYGM0Rtu>3xbp7qQ|zeDz*9cxCPh@;;b@t{Qo`M-J4DQsEl7;d}{F-!dY+ZX@GmrlI>hl_(jGDD_9e<6vXyF<5=ln@GPvhqIm'
        'JIbQwwU1-3{Kuoa3REd6lCvyzsr}!79((waWABqp@<8Z0QWqKy{c2@J>V<LTE?M5aye48JLEI35XvOP#5XU1BO|Uzf$B>2@2w`AeYtLf>iSk;F5RqgkAo%f!j9c$PM9!fXi;goRsE1fl&=IR4gX{_2'
        'P2LP$Pma!zmFbxfnWplA^~}b%Pafa%Yu1niaYF>64QAGbI39rrz_V+1I0{$Z<8nFrUW$u)5PBMWvx}U9%Sz(_y;fA7X3ES`84(m|=vwgTT11y9v1D{qs%@pF2U;trKnYXE4c+K|&={>!<d_VVn{=HE'
        '2&-V-Dneb7s5)}gc%3@RNmTq^xrQhSYV!xd`eI?JACYFuA&}#;xiZpIjWli?rvfXn(zvlHhnjs}Zv|>_(ZLkD0X4bXZJ;KhLvkcM9+4S<Z*H32H2nAhw=aHo(gowY_9rCi64Q!2qJFBVZQ~uKjuK5*'
        'OLLFbcC^?j_Kh9b{*o?ffX^%93o8aTHsoZf9a%YfboQlr`6<raL8ggY;5k?=e_bvYNc-e!=^K&K*74QS7bB%j6X&)pkmiG{rO!r6yXK`*7uUvFB3Sg1ZBbZ+BIO<QE!%bQ=<K6`S}f&{B9FPi4fXJt'
        'KShr-q9SUpiYV2EL=Y8S>}?G6I60ywocbh)N<k?KCvm+fMYVE1j?g)zE2*J7A)Yy_Dvit;{`!wn3s&oNCy@B~)doiWHcthCih56dd1-M`zCG7w&Cbk7HR`lUiJCZE7p}wz7a$ujOHSeglk5x_tdV_C'
        '$`OK~voa`B8R3gx_RSY}mpo3YYTZ6Hvc}k{D$6!s`|kSCC5o<wl6uWv!?BUJU6zc!uaHD#tGBv6^nPvM9Tm26O-E~GQ?6)kZYaw~mg%(@1Wt^adwQI9v2$~6rKgUxwl=qhp6A<J%tq0fVRKObp%Z7K'
        'l0~7i;C6q!iYR%~#p8nLl$L3x<XFoFa|3!+bnOu#X1Q6{0O3mV%8){MnXLoki-n<kGI}(a(^GX>`YcVHD4@xlLQ+(c@#GL~=scb$LNrh{Xym6C^aI|OIj?tasIINGF3{DfDRuRsO0-opA0He%-aIxl'
        'G%__cGBiUqGUY)%a+{f+b~(=$dP8^gjyHj{RHI(r?KTth`n%l*ePplO-nCd?zt}Z-GGVW(*-iKL-OZ}K2^VWxjt>kRZ<!qvD!kLfBU9BrVQhDJUFg}GJ1MW`@4;&M8*;fo+IC2#7CM4RY46eXU|V;r'
        'mcAHiIY6VpvRpT;&VM{n64I5t&iu>tkY<cO&-{mphAQs7^S=u7f%7j%XIAHbH9F&FJ8&`cuWFvDtek1~4jC7wdE;nC<Ax25{;n>KH1EX)%geq#SLxW)$mrzs@ZfBiBG0oupev+!IcJE_dYD<9S1?`J'
        '5BCv0sL^VDg6LUfT%uY5_XE_M`B3k#Q4{n4x@cTUn~Z43$DyEGFZh|2Nn=o%`C0j*5;91J9Qee6(QzS%JG{&>G<i+ZX_1&Q+7DfM<)OUB45RaCT9>=oTsLLEDs4wa@s)>~J35+?yEIoFK6I5KB~Vb@'
        'm}w9;3Aq{WCP%}6%$>S+%g|u!rory+AsKfg^1TUX9C1hG&2tL=B#q)IXcPzeHZnsI)kh%HoR(_Pr{MT-R!qdCS{t;D5^lUK*6cm|>+1G(we6`3ol<oAOX?E#7>>S$a;vSfx?NrbQ9_CdD0v2q+-o=k'
        'r)7)gdn+Mn23A6J1|l%OkYVVG_%Mjp^FX{1foNJ_5Zw77*s3`XCa*<WX+E(&#MdGaU5hagY))KkPKuxchW!IBWF9L~LJkp>d{<<KM4Ta!Mr%M&3bUY6MNgDEJW=kll45(VB`Y#nMWiV1{F5cRCB@?|'
        'm(>!pVLoUI6D<5-N^-KstWVQaWR$p5jY9HW=b6;fym_N73Gt|pPb$v0RHUjnHp{p?=&sWdCV7U#5ywa%SIOLedNQUOWrQGj1r~8U?{l9Z#X#xyhc?A((`r@f3>G4A)5YaB*m4X8{H?vDqobo|ysz%^'
        '%gHmtIZZvo4H?6s0GokrOdDiDAw1=eOG9fTo}ifPlEh$sc%M^^{wGfaeg}x6Vv=scG)Rs=Jy}r0Bw`^mTF-%3DyzF$B{-)J+MwrvbNG;h+1P3#6_RF4Hu{sf*@c!ubGpfpl%Nt6JY<n9d6vVWB~MH!'
        'l8Q~ez~h`(h6Rds{D^i>ytk^URX^YkZ1+{qHB}Gm<}Te|--+U^p|Q37o`DuI$6i(4T~OM1sH^KxQ-y0FWSm+crp>)Qo40iLY?1hz(vI4iH%qqWj@8mPBBibKky1WYE)_{Pd;?aYUyPIos2z)3(uvDM'
        '!MLRN5gx^Cr@TET?Vv`~G`h;NtGMnHU)1(kj?Na|9+RvIgVv^{HoHOFxnS5-F+8>~ThqdwT`6|%9}PW7eAl&a2t7}66eL^_$J->$uyP~Q3?!@>&{O;)g<+o5ZSwhmZ^CCKPwKOhuhoudJkCaXC!<Rs'
        'TOKDo%IRZIHdM!+Y^Xl}$%f7aPQUznY@N2V!Yl}>^%e)k>JQk3j?INs+WH*GrwslQg~<rp+2$A~t1UFYMqBtRJsH95eyOzUMGBj?;)0(<TClUR2&C^%w8raLBPXiQ&PQmC_LT+l9QPtb*Kojn@UArL'
        '#7Vhf<=-m{@L#Om`y?9G(0BnYeFbS0583_<plhF+FjF)tP{Z}GFhrcrN<#voClX_`DM~Z47h3vm8BWdN(w2YK?U&joB@8#I{nj_ayjITQAnoCk1SIUnr-ZlctD|BeYYWeFqCn>sbvB1+=v?^I6)(Sb'
        '(HFOIXG5(-d^7ajzs!7s&e@8F_KVm&Ajh$v3iCcuu>GOB@L7UzoDl~NC_&j-f|xQNbyN}vuy}JEiBq6VaOX&YN0ftK_cScz6;{@8gUgTR4omz(6#N4A{gA9{9dNzGuh&cbN+I?zJLw_GPNLXJSQBYA'
        'Jj7_&Q$<Ua63%ja0@?HnwbYtgij!b#d;yCiT=<w8WuAh_64od%Tabmms=HO9l9%En;e8BRN<pN($c8A0^FE}}6t<Cpy;*I#99^zWtER_?wQk8HGp$+wc(qG{V3O1Kl-KlYQ+lfhP#%=m&K6a=YdQUv'
        'Qm?PVQ@vvn1w-vMU4hW^q$<!wuMt^g0X^)ZQA9pGG#yjWG=x>XDyUZFSoL}3SoL~xOcG>z(A)G8K^Ar}V@6;Y^49bfER<ALw{ZHc-g3_tA7Wj(p|f*C=sO_IEaFR7`jYHzyacP|Z^-3nTkVwRn~p95'
        '-2;!V3*9-!cz0!i(INw`LRu&z)11K^Dv1{CuxMnjxF$jri!^jPoowjm!mSJ9iv}5$PN-!-MxNDf3!hMn&`CZNfihw(y$0GwIx}-(i1r14-zHlYsgfxt+t4{UI(kZ?$X^&WOVQ^3$3EvE`-{@=uu<P~'
        'Y;f>ci}V{EnBi&aG0IkD4x7El&+!!{x%>DU|1XD0RH?LS0nTZI+OFr8(m4K=QV%38s)uJIwYnCi(!XG7j#P>(f56B|yLED$el1>|o8`9n&mkq{QNU?(4M=f`1+Egysb9LwAIB4gQcE~R*dEKITb42#'
        'Q74j{#A)}l-RByfd7F$sV%*kPm{Gr8uLIfHq;>&v3EiPKt#XN83ey<8QFGKe!<hy>J+ozHvpwzs<7t0;yWii@aSQige{o6oiO$Xw-9?Vq-<ld3nc6lswoM+1n^`b9(ByBx#XzKyNXp{_P^9=}r0a6@'
        'IkET|&c!cgZ@F`qv8%Fsw!D0{yP_-gRC#?yMtyl%U1nz8E&SLYZFv%!dDfSIS20jhHdx^qEG^mOk@$LnGssk*^~WV6)lr~EsGfn?a+6fwHpt=@G51p~%&b@ot^-DNHjH&Z&_>tmB#P_owqy~7m(sSz'
        'O!d0?C~|X#1>=BQBDZJI#Lc{i#P%c6Z+YEOB#on_xIa`&X-#P^YfTj2kN_<xd3bJBgVUucvCQg5<C?-q06qZ{(2bBaIAsXxLohkPCpDD0-F2u8W-H3ZYa2pmWhscg(lzr<$?m#<meR9d(~Re((l#9}'
        '^`hoP3?rpI335D&{0V7az~WKsZ&){UNAE8a$jV4hGwPZBUqA}PSo=S+wH&*%ENv{4)Po0w-J;K5?n$X|_YCLm+1|dbRJogX*Ho03H1=<?AJ)wFDqR&8n?7BqPAaH#wQViyD;DgP`4*ckE}@{#*|||('
        '!H72<`SY?IIs>caZ^-31_8vKAMMoJa?VVo_wzVg0kJWK6qine9(KsTR3Uns3K>^ew-ob=G<V}i6QIJnIbOy^l49rKEM+tytl5$4`GWz+b<Wkzv*RtkX3vH51$;i3-I*+79=n05$hH=S>UE2@VR<sUY'
        'bsU+sr?0QrS>0G&RntO#x9jNKptmnMd9r2O!gzIcb^W&LQm41QA!Nc4m*cQ6;%)#PY>oKD9DlhIjT#Q!U5=|}0qO}cZ2f(}b7lz|2&5#_h?H8z!l^o<qk$VMwFs$m>}Fmu+oT|-uD1UEh3l@fSi4#}'
        'Nzw4}<HMn!<z);<;bn$>5?&70FY;l094D$koR2|4rBY9TTJ2RMh93#ir<UIJ!Vb)-Mw|SqmsX?Bc6t%Z2&ODCY-ymv<L+Y!Uv?RyJl)mye&-R2^pVaf#JZ((fl4%r`B%^|=D`HV!ka@%dZ-5%7pMt+'
        '#c-aU?NN+Vam7&LCgQ>yj~@}18U7haUoh&WgJqQB3X{^rytH`q(umhB^6QbkG;6{$wMu%f@W(%1el>OiaD|lPy1^O174m&)-Ly$o)_Y_HWnBvFdz5}rE@E-=EHuKr0u<rVv09V-h@C5?&z0c_?dlU>'
        '%oAJ(S^{)baVjYyFUb2G(We<~4&nX&Z42dYU*p0wacUMO$WZ88ZOxs{q-y#1!_&-yq}WnP@dH^>ydZlLwET6sTp;c9tEF#5N?T`FOJ9tXHbs^GG*a4p(YdA6jyWaUF@~sqpN-V&+AWp3&`!}uu<RpM'
        'QP81Cc?b3I*TJ)sssb<~^O<pG);&>By=G^-`aCBJq<wz=wQuad;fBTMIDKe@+`s&Lsde6gt)K5SLG?MO393KhX@V#2*}HgX=Fow?_gt`VANDvw?xtz^_vBdUG90bcGac>gj0&yr-^^Dn!SR+d-~2ph'
        '2&&hfA*lYqGX&HQpiXnie?EEm(u*&A{OgCWK26Xb`TEyG?}z^K;){&NXszh6&t%wy`hhS_pDnRC6E1WY3L92T&@f$%f_aMcOdo-hGDOrvi7d&Gl%myHDOpTZpnJVGX%5gx+0kfD7q!-B_uY8S{vRec'
        'RNXS1taEXS&^B_<@>hxrDKAJEQI7ki%;8VNYWW*-Ir8$zYUzuS(k6O1iM{9WHyqXZPZCt0?<7I>M?6X3CXJyN$WrKO(lt)D4UdQJVKPSQnPUGxGWO5FYWW*-IcoCJ)zTLu&;jZXqQuQ7N62yRRkU`U'
        'aHca@Ok-INdIlg{J}D4&E1fqsOZ!Z87k-hR0ic`t3YZP=$M-RfUM#(JC~eiB2g;ut*~?d;gceSyh(N)F7%;kvpKBvvbLKiT&C)J@yc%*yjym4x)P;BPQIoIP#b2|HZ_wXW+354^&NjQ_#?}2zU0rIm'
        'n%8O43k8iYJ-4L0gd8bx7MH~vE!I+nx2m=Ig2Z?~;Zk!*y0yL_SFerB$qiHNGNf2M>Zn4$0}Vcf6#JFk%09j)K|?^N)tC}Yq7vdsyb!@uvPPoa$XENeZR?}SUQl3n<YVjOeZ3PCy?x^wyyaz8)um-s'
        '?43UB`YG(y#ynWr4ax5oP)y(&A6JPeE}T3KtJ%P2$kS?#cCA{KiELzwJ>TjzSUvSzq<f>uP<*w&v+t&v*_--08?FxhwzRuw|Mt24MO`J+#PNyo?RSli-nD)F6Am&xO<Iq%AHDY4qwPmp$u!6(vFgxU'
        'N`+#-(<HG!Wp9dH0b}n;CdeerQX$ovXU!E<D8+Q_M5>4S5IUo5BG?@cUjMyRO<IPhp`j(?!T40Ot+b%hq2GEldEb|nHPqA^8py~V%BU@SCv>eGw_qAo2jl*DDyK+SiWGJ(pbii{msm*S3{EOuSWw={'
        'f)6gGBwncDuGkR;CO?$I5jxQ2XmvKNs4`PWE=GIWavX-vi2gim&qkjzT7hbAp}bPM@-Dak|8MVS^o^X_u;J9mDE&P;I5svoFgBLF`QF9F`?hSp@4(`{o2Re2>@sSnU4wl(kjw?_q*RlHpq_mWp1?fY'
        '+KEWDbBkkSnl*9?l#<Y`edd<BI`<%Xf4Dp#ow%z(a@8QEvfv_#PFZxoKzO<V&OB7MO`sSLzb-3blM#VJt%=%VM-0pdJf?5eN=hUPveI%=3Yl)DM?u1iBP>pkd?Nn08fr=p&Xv`q`~A(mar-o<FIYU0'
        'JJ2?^jVH(ZPVA~oD=e{=*S9x|yN(~+TG<n@mrdldH9~oy5l2=4Pd#dr{USQRVn7pLDbSNl@=JN>))2`75+^|vD_6IjR{6tqPAw6Xf+#sfL~@FvUb6k@;PRF}f$U8Bm4K9Fd8Z0JRdtM~y4HV+&`I*K'
        '1mZb*xpJ@2-%!}<9BQqpsqSjTf5P6li}x&^JlfI|xG;Hft5D}Ld7S>bZ6#IZo^q$KX@1A(qFp!M9GGz9T+tJ5Ei9Iv0E7Ox1hf{Aw<71{jr0R2^lu8lcD9g&@O-cLfW1GBuAzp#Z=uzuXlWz^b*qQa'
        'O(hhTZY?<#x}A((I6NGB;GLVt$g82!shj^s==U3HaP~GJCKkBjQ6u5SuzD||@7eN_&(BkzUj$wu(wCS8<v7mZn#ub(@a*)GiJq*G-h4^au!*n`i+XLyfRf*)vl^`8>RKlahp!a(s(R};^!K-xwkPi^'
        'MWgW9G;@DR+s@j+;pBZ=#42ykhL-+<9CGvYw=%ODc5mp|TQ5tiO5{{}PU2>Nye6LGxfG&|yu6Veb!<NJ+Qzvbt;j^O(J}4_gU14W&~upyS5IEh13W0!GDwCheEOoETRpuao=3!0oVX&pc~8&e9>Y$J'
        'x3X(XT<S<o>&}{{gPn~Vd+GzjeaZLTHgfxc#_?XYqxjH~+>)AIZ9V&ICpNYR`um!jhr_x}$M%<+9z_p5vbUsNJqa4~ifB|>#5bU?T<e%`P?6%L=3F9Y`0}OuLkGyp;O@#VlA24W$0ol1%0+a0(2msa'
        'K<b-O=DOjQ#|$E;j2Oulkw_mi*|DlVRO`?_E376W@Uc)I2q014T#%ocfi6N(zPrF}vt~Fl9Z3oF09Dl6_TE^VLYjf-NT4oyHmdrMwRAR?Rr_{zbnNm~mo;{_9P6(OG&VFe2I@LS`ZjLt8%ZwR*1TcD'
        'sOzYz9w{#$sjlkK87DS0Z!0B_xjn^IRmC26=*x9=z6~3Eb#=(Alv>3yweF|!CS{mZj<Bdx5hcnvC0k=m_seTcjG<Uwl=wwiDePFS77hGS;3WE`QR+!_GwS8FyGlKI?Rq`YVbrzMBl@uehTWQ)((WNu'
        '&0@>W+Q!9>)0cRUZ4M0fwgkF+l1JJ_Yu=uV$Z*}B_MXN1M?Q1piFwlB+txBVykWyey8B9v#(n>{ckgY)O`a#e9tdT~@88q!2MOG_!4ChXo;m!3(7#b5!ZLX=^o(>iCiIMadWNo=pREJCLOvtGaxt)c'
        'GWUIi4au-0GVIH-uyi%jGX~hM8f<<`l&#UjY>i%KU&@9?e410|5oJT;@Kl<sq=p3EBfjE-&@rr8Kmw!&d(EUa>slkDZ`H`?RnRswAu}yUTPVb*J9X@!sHFdLR;>e(p2%?<3KCsTx7lDxZBVxf?f!=5'
        'a+fnR^%)W<ZgiW>NvKoJO?*wWzr4h2GA7%!P12}ph!1hehbtqtK|0eeQEHnbi)&4TJ}KlwwM9Q=&JVREVk<E9LZi_p13eAPSTvvH%MMkPdRb4+%gg<~{sz92%gN2j%XOH|>6VP_jBLJBXl`g}wB?l9'
        '`$$c#n>S`;;iJ0LRAWZEL0MAkE3siO?wm?LwT|O(Cj7FNFZY+MYWav3r=LRUVOpHcMwAMt^Wm|1yi%ai;r4v}(MNhJDju09fkEGUe`p-M<qG+4KRg5{Vpjnfk68uM?YZYPJZ?kbB_~d>SpPI@ML<oU'
        'jL`)0hg!Vd@~H;%YMC!w7Ksu`9}6&fk*Ef-q}+Q+!<~1Y*!v~<{d4#+`4`v;=c4=i9Jt7F`K-!ud9@5778J%IJtYF+(J53fK@?0OwW1MII}IW+NGZzCk?WbaUxvRQW;!hidgKVBBI<KqG#;T0oAm2G'
        'VOD*L1_`H0(j+A&P!(qokY3(m&VvJ^)-tX=!$yTl+$E^_?WcZdo1D%6<uCJRCv87Oa#Ac-wjma|Na`e*lZ3W0Otz??NDUu8pG9NMG%7bA^UR;NTFmp@aQGp|_tNiGDin$&MUqjQOg#@Ba*2+e^mb=)'
        '21D7YQ;DKV(aNg@F89Rp6AU|sC)-!UU&+i4vcPQ;e)h1SK&s=?Qk;nLO6Z4@MEOff5>0c@feyPL(Xbx@jDCA*)UVIXL_uW9v}9+|EpnT-fNm{%D<Zy%=wL=s*jF*o3HWu9$L>h1uevmGpWxrywPC(0'
        '-Rp8>9=YU|&Vg)Wjy<EK?n<F)&ga=$<E(R=Q@!q2q}icoyOOyI#LNQwCHm8;LS@GeT;u-}0tpLXg@T(B!@OT`elU(xjD~>~+{RI~)D<|U40Bp?68&^BTXrfMcsJNQI$1MPS?fl5gGQ5d;xUmU)2E8V'
        'Ls=-Qh#DbRapJ^sVR$rE<sF03qhxF2U3iG>;YGGK-USt|oZ!3CIhO)>hFHm$!)KLn7Dg#UPI9=~p`U;h#^F(gd!xcQU#t!Usxdv&Tv5?X6O|R@2sy>Q3|esc3#5G<(xFXGA_{2dC_Tt9$CedOo9@*b'
        'wJ8d8M|2Jp3nqt`o+b7gY$nlhTb+M#(O*|rUrVpG_2fw2WEYvV&&}B<N!MiFEY1~s(}|urGD9{zAk9^NqM9R`I1Ukpc`7+8yOUHLT^b_&8c=n2asn40?~M=hs+|^72wXVZ&#fDQ{z!nnc*?I?0Q5^u'
        'bbBa0EtS2%uZ{duXFJ_qn^#J1ktNZ_lFe%qb@-sb(wo?qxhY}Ly3Kmnx-F+Sp+AG(ZM7V>mLAT$;HyLT41Ep%;pMAe{VGYm2Pv7iawB<|`y<^sqT+(U<&?~aqXfDM&6+%tKNtGR9)9fKUqFyttaFCd'
        '(fSkVpZ~cW!4GSbIr?fiwSvyfhki1T&`gv3m0U<RB5ao543s&B!@2`VZ&Wv4wDJo{?_alWWwrjsIX-%=<-d(def^D}{>ZiXYPr_R7dRz*XkQX$nm@Sak^s#n*5}X0SZx<Q9f`D1pRZ3euJnwI$p2n9'
        'TB)YTPM_X({P><9{QT!Xc<t36{e%)dapguFF>NK4MXZq9Wx<ZTu4jZb+0dYHxREJ#VeM_F_x$8XufB$DFdR;k<J_N-m+SmKBikZCgcTgGKpPwAryqCF6Kl#*wndB{i;}L*tjuI;!{9=LY?3YSs(U;Y'
        'HjmLG9VfO625Pn#j4U?nHK2(wK0Q4?=<8?*6qhtLbR3@U*>rN8oZQqiGtL*554LYobLxSPfpRCem5u5&5<<pH&5lPQUYvsG*jFux0==?TnIXtBgYv!}-FKb~<7GmWDk)B0kDX#@r$#Ep$!o}=7`7oo'
        'O{K-n4IMs);Nh*DvmDVtWHz-AmKXBlGl(Y{M?6_%X$a?R3sPHz9Q4g4r+S`#vYCDKl~SEY38U2}QwgKAYUvBuZn7oxFQUBrZe;7B<vwZ7h>o?APd`pc+d+*=8=xG(G%E1DF>iCTmpVLFZQ|W`6Xl*E'
        'E;xkiiCQI3k!jSM0@`yUk7<-tddf~&3bp4bE6s>X0ZrOUsxQne58UNc79zvZ6Om+sf%T304WfvBCWr}ib5^pS=r<d5BC2u^l^XPNe|goZhX19u6!$7Mrf8zySRoG~CTGzC;^7Id4J|61FRl$zsI|nk'
        '(bt-ZoS}S2o`SD1yqnR!TSYoi`lDbo)R1Ec8|mI4clqk_m;eda7z<Aqg_?wwgb{q1I~&179l=DhIJ!73`8lH;&O!n`&dLeY(&Qzb!84t~)KRZ4MaO0|&*q?XP)Zk4e(c(7k9~<;bNt$CkAJD_^Btdm'
        '{(1Tf`!2xNldyFMvBEFdo{)8gone74QqFp{`)$b8bQ-$WTl;j2lgS(UVGM&<_|QYxR~Kuaef0w^P`V4Cz;*BR=c@>tcqOmkWu&2!^eE}dRV&q^fN+WwYBK5^9ygCa2GOsd5=O;o19{?^e)`^V|1)gQ'
        'gFFGBU|;95_%jt!t6an;B|XwNxEN-%DT7#>Je5S7!0Pl{B%k2-W9=Gfhub@YMRY=QNu0t+gt!`_;^^zH(FHtDcef~*9hWr335vKK@oG-MIadkX0;uRq%(LiAN#Pd}`N0_hq~9{+HdAomRRX^bG@5aB'
        'warbn?RD*Wxp}(0JiEh6PfRG~K)|X6C+}NHFL%hNtk_#05noJx14RDPja<N8wQ%(C{i97s?wvjOrHS$ppR+nXb)aZ?Tg5iNt68fU)^du{vg$i;*>m64&wO(KwyziYGRvz9s<MhVxQ6aIF!#XGz{uUZ'
        'HXdy*$mMcNXE!zP@mn)|-#1pK6wPnB=B9}+Enf5Kf?JAO^UIr@ZO*dBaLnogTshg`1P^>i`WTV6v?SeR)a%f|<}-=3i5Oc(&(q0YE=paEXURv3l`)?y%82^tB*%GWAZ1Jlhi>Gc@5~}GYawDD`l24n'
        'ZwMQTT*zpiB99|4!<?vzRw2{^wXa%xqN&njLi^f8UuWYhV`5!i2b%(tu=^r&gU4o{9v#`Xq3=e^PR^b^da*TYF5q_MS@ZHuc}2C!pDQhFNS@wO+}dPwc9isP8E&l^bw5$GC9Y;q?m~WAHu-k8*JiOf'
        'a?I|~A${@-)`r5O%J3ebo_)u;H*(IJr(gO$$-eO|?I}f$B%kkL<n0Rfm1a9TRAAMHgHcwk4Sz^{(`=P*M>8Q)EyP{6rLKN+`Ld7Oy?hg0@0BZG=LpVvDb&NA{<st(Dhde^!eQbvP$)&ELOcl~eR21M'
        '8eLVTKu&~D$4T$X%tb!yLR}&6ht!D#p6RRo;ZOz#=t!8$%Lr6^%j(PPrJV~F%_t?MachI+4!hlpGb+Eo7kk1kCWIN@8YPaMCsez|Mqh2Yzh{1wkkOID)7vhH->GV>aC*y|dbSmAEOdCMoUY2^<{U?r'
        '+21(ZD;8DcWo0^(4ehm?@(VV!4{q5cxJvRevaDLIv!S@xs;_kwH9JUseomG>#hGPvq|ue+T6vF8M4IZr0WGkDS#aAx5K&&LPXhW8Y8CsgvyyVMl2K^~sOXt~m10LcVRVUSTZ3_wF#QGj20ekM#)i6T'
        'ucxA{B)_GgB|B5^FgW7X^juj2QimFW${c#=kP074hD6R$PJPN^&Xz;Ht}M=b?&np*ugs!1c4yZWbJf*zS9En>POq1D`{sIzihAaJzPVnPt9P!xW{casrKY^ETrr}o%qwqbD0g^;5v99d6J3k8GT`dj'
        'UQ;{Y<8t-P*Vb(Badmmd>*}|9@;4MI^NQPQYTC;Sl%?&3s6AY$Ne39MY)}T(VQRUEpdwuwky8qspyW<Q7C!1Fl|qf=0zs(~=GUQCZZ4%(wYQ=?w=B1;w4}Jmk(X)K+YGi?YUQ0nt=O}?j_}vRQApSf'
        '9{J<p#9uwz>2!9^R{N&AoX)OkU&Ex=JK4}MSyeSzw%}{BX0>l<EGWvz@)dpA*)>~TJww4}s;g(aoHe!6H8oT0|8#9Lah5x?U8<vti(fSA9n^9l*O5hehq;>3p*U)%n2s~DVT|KkZ?Bk+OZNf$#osUL'
        'D5C#6U9Qd|Ye|XKQd&Z;b9R;#(=ip7bUFu$a&wD|b90L%n-rdAKGlc#E_6eEXijp)=$Ek~^+YJ~qohMKa7}1O$wE8yZx|><1vU5C-!P!cADiM?b8~a#8ZsTaGbGaA;j{mGwohP%&-*pmDM*Yg9kt!N'
        'BHv@D#ypQ=Qi{RQPsB_52F;7eC$c5y+O`&0K0y!zDt$3O8Vb-c8(j+v%3k@k2lSIuOnR+}zV={}w^qEU^Q9H%KwZOL_7r)&Nhb(DR}arr?`RX-R9#c?dj+R8yQogwn{Z;Q>e|8Vs#?vI{`#GL7qu$J'
        '#uFxc1&2E>bd#dGQW)F4h3r3_N9N-un9T+~Tr2u7HgLmEzeT5wSEJZW*Q-!B^R`SgJ($CHrJ#%7kwHkibnHi`pmV~JS@wzyV%`vbp$E-)eg`$t2scU(i&B-%k$xOsUT%>y*PZ7^H0fv3y$)%Bc$MGk'
        '3BNrpnndYyY>u@j<Y%kLw0eEY*6OkJI%`f{`dIbW6un+MRy~$hpJT00JCa+MmsgjYOaJ#&jiuL9psiI>rK+vzbqJI`RyBr|Qe3&Ud3m+D(r=ul%9VS$Zr%bpXeF0Hr@zgSu0wrUY&WZM?n;mx$O}q^'
        'qKgKy&~`sbITL884yTY)PKUpq?Pt3MIgpd4*QV>~Oe#Incf(8`cC6cr2C6)v25Gzo9+eLodW0VRHdI!UoE=A1yHyQU{Zr1v+q<?d#O)H?uH#cjXPzkzRMe4@l(Le_+ReS1lapdyhvt9u<!zNidxYUF'
        'Nf!<Y#m$MYT4p<jcZ%KIHit|19Ytm6s?>aI(tjz-*;m$Z(wlJ|IN<Y-5~32rK2AQBk!Yx&M8^j`S5Xe?$)QbARE?{NO665W!bM?t`Zt7mPO&4ZUNrPa0`#faaaFeY<IrghIXb)66sOK|x;=~o95#=8'
        'J@sQk2a6ra@K)Dy+~Q<{wtCv%IpbAd6yK2VuGeZF_$(=|B{z>*w$-S0ab1o;R`uqJvQ2KWsMuegT5Ip>pU<3)`leAT?0hs%eg}+wA_0Xajb3tOyU5N$tJI*Hr-5fAihNZ1Ltr9@q*Ec)WYnh6T??%>'
        'a!8t<l9tXY;#fqsiDC0Jo;h>L^Yp7oFPu6<9)5V&RT~3jBN<|!M|yB032eOTDms_+@2SUe28aiTKNo#01wHdj<8VqPd!edY*|X+z-`=Q0+3!5}+}Lx^x#_R5=U8ihBftI7Xp<mCoASxCQnV=_I?2yS'
        '2zwD8R`aBs`i3leiK|%5zxCF}TW@Q`-?!a*?X9;q-F90OEx8q&%11Bs-<*~0K*-<nK$loazk07!5rtAQOLwBBmu%=eSsG1PV@dlBQY4mcrjn>gtP)WZqwYzH#csD?3jK}z@NGFyZnI})Ivkl<_IoyO'
        'ewkkBJw4F}*OPycZ~WhM5B98Ngn2nsN?s;&V`Hz5v3KgqA(On%IjHmeFbWZ*kS8zCqcoJ0{h?2i=QF48xo7%?Bhq|kl6PfDo<bsAo<XT3?}n<#^9Z~@^MxZXAUwmBp5v@z^qZ1juvldQYFnfAqnu~o'
        'R#g*G^in_d10j6WH#NrY=rG2KTf;bXn7@4T$+0J&4823Xf5Bs09({DnV;2k#vJw1&{EB=Td3`svK_qQqMxxQzRSC7gfW`k|iWBHL(2eY@K2LY;Q9dZ>R^Lg80CQnrWCaDa@pS}nR#Or+acY$SsU%g5'
        '*kkmi8C#CQCK>hA)TdhpWNVHyLuW{iD<5gE%`HkxOHC;oY5zl-)nrgkZJf=>&el$CnvrPVgtOL&CUvgg%7?!p8WXpS{?vD#haJj29(st}-}I$T^vmw~<YMv(?sGVM4rYI4NFgK^gQlCeEC?M54l!#>'
        '=cb3H^N$=pvSnlhtLKDXfB9wFOX12t&~W&^ygKMPkXNN|D7nzmM^jZ)zz$?m>JBWhL!i=^eiKoa@{<Wde9T+873<WA{;Er5cRbzdW3`3J1R@B2`r(F;R?Qb%4aK;Vo*R)CZ1mZYa~E%tI`%XyPuwKt'
        '^uu{h%0AyRI@;1QGIBFJo1n~dIP&bcs-I=WnDEAqg=Ej@@bD;2p&RJ|2C`J;@l??iY7IXLgo|Xa`gZnRJF`EPzIKDgvj`nD?si!Ea2+QY(L*L4LJUMpN<z!TOT3|F&KO!gPAWq$948z*=kEd+_ZRMV'
        'tWxSPl8y|acHk~&5!ChA3fra;RUyrpM-O|`Z`qT2+E}D%7vZ-PKJ-H9g&0f?{uGsjs>r@ja5$NufF^D&Vo32Ukt?CpI=lRP!X3wK<?+xm#9&$IcW~^LJ8G+4P6hoHQ6i5<4|-8+B`X9PYb1pI9VhZ;'
        'xGm1O{Ck%~iS5kN<|auW_ac*`<!mK5I4Q0xeIAs>1A(k3MA@RCQikriFZA!^CKvD@jZmT?aw}`|BkpO?Rtopf`mFW<yvF_XW7KxIO_y!n+rSN6amD|sJ{s+X4SP4s^~=dKY`2|<G{138;4)l|S^(u)'
        '(;o5+QHTBxQm;tIH$IL$@w(C96br}pjP*A)aRb*}GdddEl9jb&<k+h%)MkOpagGn;<nrn?sSWxLhiEIr2KvYLaBqx`Uc*`#CSBa?kN{<@1v^g|t3<*uvR_H<9~O5>APLG<pVHx$4m-I8;VFL)A5aun'
        't@(;(zK0ubYp`W!+Zx&=&hf+VxDY#0|KUFDIfv_4`&(CRT%GUr<`;Oq1t}&|iq>S}{FMc)sIrpXYg0^Yq$31}jT-EeQ5uZd`lC#b0aHy;8mu#z!_Gu1dFAC29IOY1J|lx*n&n(DS;fgZPN$_h4#yRx'
        '<4_zrq{EIj$zckUlnDBqlq6k(*2L8iuPZe-#f&yISIbv&<B5q0@u{}D#-t=;T5fH##0@)%pL_P>tR=cXXykUHikEl+9^_Mzn+9q9M~VCfTcY$~1Z-g+P|t5T{FgEa*T>#=LB2ib!RnStN`#B0O`XEp'
        '=E_`dc=P<WY3V&%4LrE=-AJ$D^EZj|n?uMQ``1d=@J7u!B6rP34ci2jj^h+o=I*I|Z`;)9JnPd!Ob`bKIK(IwpFlVTRSWC@avb~S0lif$Qa7K_ZNSL(AAJpv&}p|)5MDvUujhebFY3|v4>j>P;|5{~'
        'bFzs=E#+vxg9QSRr|&7Pi?2#9PR%eES@T*gWhH?(i)_YxeTpvC>T~gKdvOKB-34#c?@fT4;hvwu2&PquJp0Vq+LH~*iJ&KXezj-zI*lp%D^u4Mdu+Pwwj6C@vL-{9rm6U$JukD?T%a#X%}UTD(2qq?'
        '>K-JeBuI{aJpMXJYDuZ|4xXM9x#v;df2{g??h#JhyqQ^YB$qhI@95vfe3+wFG%}PSe}&|BAL(Y#SKcN6;OI${Y}Wqzrvw-kP}Sv=lYOC+$z193%WQ1<<ZW{5!=qZ#m=2TtFiuHi7pIEGDGyzRW|B1U'
        '#X$)t?o#y1c_^0L@inJ3<5qEuJ)I_@7}^@*lDW5*)5H2VQP#g`%dXjeTi11wHSV~5T++Dol#Hy!1=1wF7cT2Sfi$nVZ;|gMsUlDfCBHFF*N(u*0?c-9Vy3+s^Pgoypm~Cl_Oo)HgG6{t&L@x@_@<ms'
        'M8w~M0PID{av?0DJvtBD;UHMhw<^U{fw=)JnZ;`>{@wux*wa3Q-3tp?GR^KA;SgT8W7#4?SkUIDtsKNw4}cF!@Mj+DQiww^1;tovFYLzB!`Q+i-p#@;1{3a~2<8xC59SJD`t8R24Bj2W+8Z%HkGWki'
        'iEU6Ucd))U$Tcmn33GFpyMRH^F-Q=*@JjpKgLkw&3%0TcuM`&x!*Z6@Zig<s_TnfgY;?<AF)g^TWQf&1faQA`Y#EM{CQB4%vHgaznM5i~VxEp;3V+il7s%A2Pieo6(9iM*k(!osXuDU&Fif-9eu~+w'
        '%>N&2QEp=YR_>thj<53%*C+eyNrb&cEB)ip_9Z}1OjzM6{Cyhk#ozbCZ}Im#_(Mn$DZ<|+qy&GL5&AbwX#F_kIzK3yH*^g^`t*g1yC8jjads!9@0vWg2k75t0Ja7wEZI4`xQFfnvlA8cw~)D=^~^yW'
        '_gO6KV(?bD2X4f)_U8^v_md9!Cq(+l5dQv${1f67oSm!UHgYrEDK?IH9GwZ*R2t%8h78DrEF2-_g+3UC&9DW=;7Yg&9)K_7`uY}}g>S>lL`6&_jbsxGj+X<|%DeFW73#^{wDLFhx5fUBYvtt1U*Hl<'
        'r!ZZL=`u{0W4Z#<m6)!=bTy{an6ANeEvD=KUvbwK8`W`!|5<x|S$w6oF}ATyz!1olOOhrfFKr(xHR(moLqn+4he)MqrM~nbFTFfeEtRTX0&S_<2c#&7wv-@&97>baZB~ryZj3<|tSnQU#W>D#ys?eF'
        'cEB+G{{LL|oZa=>1{==kKRY|;%*;RY{g=6%Jq!9J=vSa$gMI^g4RiqXThQ-7zXu%zy#+c2`a9?}=pUfBLGOUx1^pA$1$qzE4f+qL2lQW145U;Oyd9sbgj)@6HMrH_R)bp&ZZ){o;8ufM4Q@5K)!<fx'
        'TMceCxYgiRgIf)5HMrH_R)bp&ZZ){o;8ufM4Q@5K)!<fxTMceCxYgiRgIf)5HMrH_R)bp&ZZ){o;8ugrHZzEG3vGlf>@{)vHs}=)_jxbca~9MGItMBSb`?Oc0{B$`!3qpsUPNnmgI)sd0UZX?M?kpO'
        'bklCoOQ1cVQlvzY5=BZBDN)oHLwzyS7nA!fT(xl3!c~hx4SQK88{&-v^c1WsnKXFfUlXM5m>CfX??pImt{`Tagy}IUa})7VzuK9kiA!E`&Pmgot(xYv7rSoX<$brDJeG+$by}$9cBZ`Sd;K-%)D!b!'
        'DYRn(C6wTEjH*4}EHemHxV`;o+qjuEbBLz`rKGbylV&2To<T1f5nEH{rkRgH)2QPDdgUY3HiXhgnRDsY=}eoDZn>qIS@}MgRm&J;h4W0~e8Wsh9GpU0$Xs^%DvmH9xj#UAhRpTsenL+a{4Qy6FE-2n'
        'lW2^&g)=6p=Bn?mKK>mC5WGquY0XTQ99%1mPS)KPzll(K<{DbcZ<`!9`%R~L-E_$v7feF#OPeXkp5@8cDM*S>!ti}RmlP=dbt!vX+LQ82lEYP{ls6zLLnwVpVsk;6%ju`e0_{ngtB|)*VBVY6--Afg'
        'B4y{zh^<>@AQuDHHZL}jC4m{qsOFsvTRPa+crui7$U<Kx7(<DV<mGjY7IQ=#vh#f6^p%Cck~n21xqsy-DqN5m%1N;ns+{YgWjugPKal7(|AVx|Sh~2ErGG=vpc6o+*L0aaGmMrEnB&sYAxPS2hJVBF'
        '$iHT5Dz2u@NsrHv=;4IO8zVgnN=iS8WTMu7TiPT?Kl<*vEsOqEn&F`4AXl~p9Pr88S=2brSh997k3gQKYtEJ<@IEBp)Ak)+&Z(eg;(I!y|4!PRD<>%VG&HfxM4_2c*p9eUQXQ3<sNB_q^nS6or_4|C'
        '_I;-(r5Ca;m3jBv78`g2JvU;@7uy%~VbVrP<c`}oo$D98GDhb03!+bA&qjc49Bt~e?TqOc4NZfS2tE&)TR^{?+r#$G>@#O1XE)kffmX0Slp6j|r4RAl={Ix5!zJQsE98i6_W;UFNLiykd(h9NqTk+T'
        'd1G`y=kv5Dk&`l*V-MgB&_g#}4=yq_30Y3E9k8VevOn$JJ(H`2o|Wm%@pEH#4RWmqHS~$zSOJf2nfE2-4CLgBw0g+VFU#>aiJ<@S)%b2cdl1kGkr;CV6m_+N``PgYH}d(gMcD(k27M0ygRsoUrKk3q'
        'Z<<%lNs+~Fv^IrnDH)qM_7&%Skf1}pvCBT>>dPwqRac*(jhDq%q<LK9+7i||2lup$6vnwFxMMh9KX{*0erumq<D^)h8O*^W;>V`#9CE&dc>+tR*aOTMLIo_om&<RF0)8$bp4xKkLn0%o(q3*SOW%m='
        'k8;OV^UJsI2xmOL+<VKHPf+J^QHE3B(YV0(Jign9rsaAp$n&s`iEFj)#v_?aq7ey{b}?wl#Uez-UdJJaDaZC@Ja>hQjh)k*+vdfm00(ipC&zO5ZJ)QY#3Lu+3p#B)oUx&8c@K!ai8~|81T@npHLjMJ'
        'PS=*W@{&icmpC5vk3W~8y%*@d9=5-~!@OhYkDG$jtZR!F9{=A(ecAn8u~^wIfK-J~-jdM7VQ(yE%ho~AQG0eNqsN(i_H2pmNN11wgI4&y$iXk}IA=<<Gl`x%CVCQg{6R|W+i}t3J{eVGJb)2nA~+(D'
        '&tnVJF|V~l4I}yIIt9xcoNoj<Z;p%X7w(;0FXK^gokC`Ifpv=fUfb31`{frFQ*Q3+(+bs_Skcnc*?ya6sLNFL#69XEdtB9>m0Y(%wI%19E3f?efsKxT{a_htyu8x-<IEA#i?y<MaD-?zDS1o%&*?Be'
        'k5G)>pk7K+4_OEwQi^71RE1OtO{$2B(2S~7l{BlWRV{s@>Qz0>sb<wox70edj&Ab~1{w8$+Mtx`KqyiVA{47_YL^P5KHh7MPzgWUNTvKXReobQxTxWG{85qYm$y<qLJ>6}w9*=C!=3H2TezM&kb4tt'
        'kzZ<V<zG3{cEoqkPQ;&}C#i~_qE92=(+FGW8Tt(3yXdpH=X3N$l=&P&DLs$SMqi>YBjqdfHPrk9eI4-^X%E%XH|Sd^Z7;n7?!JRiMc<|GQMK%et)cJJ4={`SDL<iw9{U+J(SC#$IzR`}wm;AxshIwR'
        '-VC8PkKp`g`U~3hS2~JZe?w@ZWArBC$Eg!{zDNAzZ<I9ppqI{KHq?jEMCTA1={)hTu`khOc!nW_I{JWy5x+{Kw3a>sP8$WM65y1gb@Va91{z0rk|q$Iph<+s=sLoqG=;E(rV+MN8sQOOJ45UEWiM0@'
        'jKb8cN`Q2|Al)HIKLn(!X{V}DHPo(Zf%@Zu`Zhs*v!K2isJGF2)eh_*VC-oVV^3QddwN**?KY_GY8NmM(O1!;Rp6MhSAu;J`oCV@&f6gGn{JnVv<`m$0Guj8w-If58u^|fc^4eQM!{79SN;w7^FWgy'
        '<#Q2LK18bo(J~*RwSs7+Ald*#e+VRggrMlh^cr|%L{|%<At3q&(hnol38Hm^r~;yIf@?-GOm9&a?)(=*nEs8R1lN$@8m4Y&Rfyh4P{8;cB#Ch?6<o^&*G~zq<$~)P!L`+gYm?ymsNlL?aNQ=jJ|wtq'
        '6<nJH*T)6dErRPKf@_W7x>j(lQKgFifU#VaQ=6c>NzmOO=x!EtA65;jfgTfd*Q*xQ0z?_(^{Q31BF;#+2-52W>2^W7Ly&$@klrCkN8BA&^saJtWXsTooxto1!0H9sO)uk08QL)&*!@)MS=iDd)kv+X'
        '3G^(>iK>AWS7>2{ocSG>)9_p&oTIoFlkXOV!i`*0_~q~<`mtpt#z3+f?O!!HnOXZPT&}ae<DWgBS<1}9S>sO!=Tp9&msntrqTs&E-OP4_t2(ms8(0D3^)zROkrdB6S$MU>9L($s+I?w`7G5I>j<kFu'
        'y*rtkl`UF2F6N}1DZF|!?~K+zpH1gkRT*4pzi~-3zuEcMZwtviYU=gPgRQ_!BR$`UQY0X;q|s2sljB9Mfnj7fYmB+%UvsqQKITx~ox5&tj6NeP`-4ucb%j?6@~x4$JCn}n>_lcKDzlFU&0Am}YH?#q'
        'uWi;M*D9u+*>=LgV%XX94ME~~Bu6rmi->=(77tJ(Be`1f>2+f7>tX5Js6niIqgeMQvF^=0h9iC_Q;I&%&(Xni*29-o!F#QSFU`Np$j|G9oF{MiD3$Xn>HA`;aZ+modCG;tj&_!LdYwDtF7dc&fR9-#'
        'oD^ZKPz%lqb5kt5*t%aOWmo%VK5Klkxk@O^|6<6m-XV9NxhALdX6M<YO&F<$<k_Suc^;|JdmhPm{2%T~+p7',
    'sansb':
        'c-qXpd3;;NwK#reu5_>DU6v);mKQCyWn1zp%d+Jq^6q%Iv)NhgIJV>LaTY>WX9Yr`G=!xzZD~sblmc?t(v3&A6uLkkrE~|{Qrgm%_LVNsN96CBxmU8}I1t|F_s7r4^_@HS%*>fHXU;Zr$3Or;hrd*i'
        ')Yjb6DxMOP0nTP%uD`9Xcgfp-f9)=OUJa0Qu5HP(#*6>C_z!@K@8J8w-X$gF%byh00OW3b9v<B~vZL_R-~AYXv;#oM8{NCxV%@J_50G{c-`_XBV`A(265$9y48kYGO^ob9I7q_!Q}C{t*mC{&_+;5u'
        'fQ;7wc0aOlY-B^l#6J+0FnlUEVn$p?%tQFR6rXc8Zr#1_wYzJU<1^x;-nV7@=*UZddTIn9-2y<L-a4{x2mNYdF}~l2@Rn^OTgN<mS|11a*lqZJ{f_OscF%qq$^mZw2YbI`YHWw<+jkoPQt!j(mx0lS'
        'yfJ?I9%*u2V(mX6QTPMq!0#R$U&8Lc_m6&OwrW<=+EmyEh(JO9!E(Z1f<FV$4$oFyc4=*Lxw#**mciifDeV1nP-DqLSOK@-t6LJ{a4ZO@=o&hRZ-Ac0J3yy=$1>%_A6eHlzzvN0q37iTO<nK|SZv8M'
        '4k|wpG5dD*jvDDD)>DYVy7K9_LI1wjbCAgH!vA9WDd?jwfpfv@Tlh}C;`lXz=?}UF@p>7{&c9y3{1-rCcVdG+;edQ6w%NDwdJEG%c*Wxdc;#c>n{*Pq{JIy*va92YD@Hhl_dj3d`d@7K11{Avyx)zm'
        '`|<iGrf2XTd7T5#6<0gNMqOWlhHJhU-Cu=VcG0sCPse88jk+4Z9CbB=<616Z2Jc&;^{Oyi@%pZEUxioi2Vdl2aMLZAo_`HtJ3~O}(CnKe9-8rLm9N=9;5{BMis^shJp=Er(n5r(n7tgj=x!{J7b#G#'
        'ZQ-;^ILPZ>_*$jl{yvxRQ-u!Wcwt}3$FW}ds>iE}7U28&*Y)`RAt>V4jC`ldu>7@N?O+hv<O};%OnrEdyu45zd6DzT-%sE?eH;00BhEoq$3swz?dH*AP(u%49mgS^-Uih;r;2Ghq|g(PLpMPVoS&@{'
        '>LEp-c-24(iNk9P6p%5zuZ0-+Gs*#W{TdwXBIP*8@S?Zk^V?9$F4}^9Zc*M3;q?GM=g-cP_rOMe2Nv>Kd>%krVi{V>>u}-~Pd<kCkKz3~tn)g&KZ?(I!5`#{u0!~Zhzs%vN@gc~6P!W-^FNQcPvgB4'
        'JVF)TPhh$G5GDib!He_fUd+D@=hgwd*gU92`lRBOgqI7i9DbGaJIV(di!^)>uWvxUP>$ulg>7YUnZ@r&0mr<ne1W{HU0d*Cx+`C~wnU^I<Sbrs%C#M@7G8#F34xarxQ0nVZcb+U6y>rCN2Ua-;V^uW'
        '=!uhfNj+&N-Q=+Fpzu{oiY3jGX|Y-Ithd{eXJ@%2F9jdm3y%;ZDJIpVfpm~Qg#C&|Z%MUeaM;@v*r(x&pUaJx%U+xPwfeQ$*WP>$b?&QH#HbKow8Hc71__X#lRuMxQ5B7eF2^+zf)a_?NCGJ#btISA'
        'i2<>QC*?#SIzmYzQ4uw%B9+(+Ey+RfIEV*5m=J3#<Us+r!2@2Xg*s@0Zs>(RSPDb11~$SZY(`q{AZa9tq?1~bLRP|VID*RV6r4s~b{0Mk=iod%2oFI3X5cCKI&#ss;911`MferG0<R(0{*IWChN;9y'
        '2+@!tQi?PxBQAp6O!DE6B%9Qb0<xMEl4`gNL9z<|Lh?u~Sp)CEo5TYDfp_75NetKQY-H4+g;><snUD(UV8)Shf(wek2o2B%&Cmj!C?P7K1J=V@)W{>S6?)(Ya6RmS>);UVgM&D-$Kf`(8Fl@w@EQ0N'
        'd>TjZCU^qA0vF*+@L%v{;=z&n3H%6tj26gm;2ZEdNU$GyWiM#p03^Us(7_2vhLey8$B=t&00Z0zS@1E)fR92poPjj>2-x9Hu)!UW3wNV5xC=S*6Ucq{Aa~z~Jo8y7gU>-Rd=f|d^H2c~KqY(us^E*r'
        'O^+b|Jq$JQDAdCR@WbP<2p)q*coG)F*PtD~3e3Lfhi}6Y_zn!fC0GW}!61AeEtv12HS=9q4gU?R;D@jhUVsVsC2WA7!8&*e#^Dz*3O|K0_&IEXS796c7PiAqcmsB!T$qC2BmdTuMa;elfXfnqWrHn4'
        '7E9+vNa*hjh)Y%u1}e;f{Gs7-%jso<0h&AVB@Gf~bkx4yY_$epC;(0N<_pMaO~Z{v0pbc+hR2Hn)MdBYtwjOBW!dnUkYa$wrhvZ5GCbTkLsOa>XL5z60Bu^j&k~5UW1?wfLqOHH?*gS1s|i@gGOR53'
        'LV|%bW>_$3Z@i!<dVFUOK;Pil&;=u*yg`*KAUFetra{(Tz}VEJ0GKTsEP-eG0;;@~7xGDbQ_E;eKx`Sb287(9fmMSDY(70`3H0@0mLH)5RV-CCG-R2Pp%J5e%u=2#fl~IqltDhzH)ug>oF1_RV)_P$'
        'F~`E*#jsQ*OH~e=hlhrS%t)<3T+?U(1_lGr$$+i+Z0-zXu~b&)$i*ZWWe^wDuzqN0!^lv8IERLm9t>GFV1Mk5Lq!3#%YqoFa!0UFQd8exK(aRmH1<Xu0W30H6c9PNkrI{-Gt&A-3wz1BYnIVxzXR&w'
        'meGK^(26gcET=7}v8|a>buLn<e{i_ZJTfpeXdki;SpxnggZR$O=%S!f6p&m2ZIkl?PD)O74L;f%?Z__n#*qMBKOP{Xh)6&xEDC5{7KUvCc1s28Ev$xse|U(23^#LZV_X-s3DDHiSZED1POK}Mk>cc9'
        'h!at0!mbZnT29+X*r0M^gP9FTz+y%uLs;U_+DDq@CgQJBJdlH>z&zKr$U+G&-l50h<3MP^R?K$mP$4pLqHBiImcWLQ=AuB73qdWGKw?t|s{j)?LV+aqG=NV@e7tm6Q4%ML1!*vfEeCW>!<N&-mVge)'
        'Ruo8fbuJy8QEg}*$_d1e+4mI%^sdhS!OkUerrC=5dY+%+nt|k|WrH)x$xQ(=(iqS=*_1=pYMe=Azmo7*fEaNsgxtQt8Ad+rZ{ukkVQe<3&}zqGp|n|k&x+toW;sLHlQzV^4RfOh>ncMy1E9Afy_y10'
        'e*uL&A1#9m6#{KpIv7Z{H(FW(3CMo&c4WCm%kWdFsRYHR9vT}P83j`C9T}NP(KrJ)JIyvEml6ADa25qjt{KAasYq{jPjk%(?4ItLQL($(HKS(t4A+dv?wPI`iQThYGa7c!cFkzn-RZK2=pPV=k<xZc'
        'ae%C0v!y8Dig;-ZzuYOmEQ)xU7k)V<zqGg@km$T>Ke1C!$X#XqjO?Ek`)5JCY}h|`w`2d<JqP>8?zz}McF)89vAYBN$L{&qKXxy`{;_)@_K)3*U6xwTuq7^RHg(v7LXQkL@gc=YSj>2~)D<Xk21;-~'
        'mf=)rvs`5~?ITroCfMH>!pwSK9vb4A1hIv2T%fFQMokPYgD4bPFWnL3xf)D`%i`gfd$2Ycrsc{uaoR433(E)N<J=r-uD4gsR1gE}YbDYHJFqbRI9W!jiUM9&v8lEwQ1wBe$k?L@UX4Qp##~FWrHzRM'
        'B<<qUr`zmpC_@HO@uAd3jZ{U5Aq6SyL)m2vm=H{b;xw0o&BQ@tAhyXlcDmSZvDBW%I%}fAEX8tt0ny$Vg0=*PnN0Eb4?d={s4eElRC((3p++WYV^C<@c?o;#a6oLDKV65Jw3D@xs%dxwG9@Zie64C4'
        'F=Kj|NxJ!EMi4cW|MpfKV>`Cc$~0C?6K@6UTc8oUEK@}kA~+aoWH|K|wPKA7iCl(+fWH+<I@cC5LT!i^7R*)WDYUTHBAM#KuL3dreXG5VHOfY@K1@Q^8JW@nSUOm2sYQj(uvaoI3@>FU0%9&cEsnHZ'
        '<Uw4B+m+F>GnQWzfk{(nxQ3a5Gr!BBA@-yEC}vb_4Van+`^>0QEww|%Go>U2=WRpO+W~W5)Z4}d%f4TUCRf1ce7^>pU4a_sX~d237<THapg5q#fl@5d!n@4)Gf$@c2pVXOa@QGy+Hv|6<II!mZ*|SY'
        'psooO`H(E#_Wu<Zvpz97R%=I56~QmoAqCGi6u>@bh$`*)RO7VT6}l+B36o$klE5HOd$dMyhU<$1l{m{gu9Dx0)sYl^z>DcFSD+ei-HeJYNN!6jD&7#adR&a51KpVHbzMM*4-<WuAS}`Ex<Gi&048|O'
        '5(d+TiKPsNC6+N5mRQbUSYn0iF_eW(m>R?s;i)0lV?@qdi77d66@w!zwVJ{4)EWlIQ)?L<PpxBZwqRnIwaF4AtWB0!&)Q^(Q3lhFi46>fCB_&GON=uZmYCppHDhWc$BU&VIbJNaiQ~mmn>k)AwT0uw'
        'Qd>D*EVYf}#Zudm#<k%A+`*p$eoXF^lMR@hVnpXpjrg<+b*%!kTTU{VJsgH8Fnh6ZUAWfk_!BR&PfoHD*UL!;z8~vR01n7W25?YLGJrz}TOY3PFn{9UN8}^}pO%vh{3w=G0FKE?25?+XGJq2ZyC_`W'
        'N&dvaPsvFJeuJE3;5TAP1>hz*$pB8vNd|DU>q0EIYy+bCf{F?)=ro}i9BOn1G-ClFr*B_KSr-91fX@z~IZ19sT_=mp9Wx*`J_)d>#Hxlu_TZ1}QZ=h8G<j00q>fRt`e-|?6^qo_YMvF>__W@y^T+$O'
        '&xn3>=VLKX*Z4F#xuJh7?@KH^(>#+yZtTZ-ed8c|-q1Xg&z>)8K+XWPjAtAy>&u#HAS(Zjqf0|C*pEN1hqls6F<+goRwoo*B(o<2s#{QzH$SG{AVPC9e7K*J_-`X@Wbu1y1eo1KU!MINwaxxxb`zw^'
        '|LDu~Qs`YM6;&?u_7ax7#LKQlpM3?iK^w8mo+FOgv!Q2ti8RsYNe#B#f;HR;_rpc>@_!D0f`1bYNh5p7&uAYVp;PoQ{V2VczC!;>XN5$eUsx~f5>5zr2<L^TglC19REesKs^?TcSG}S7x4K;2s9vJJ'
        'PJLW`R{eSPlj`rNf2#hY`X8cN>=M_AcZ>IlKNNp0{zZIOiji8R{nE|SIq3oEOB$7COtV*WgXV6{gPLz>ex!Lt^H=ScV`xlo%-gZOvBR-DV-Ll}#bw47$NAzq;||1~in}ZBvvIG-{WD&SH^t}2SH};;'
        'kH+tgKN){#{C5&m35JBegyRWk6F#5tWWqla#Y9tLe&XASvq>>Yh9papGpRDEF{vkMNSCC$Q}>$g&$@pn3&{z|>B;vde=+%KeTIIs{*eAw{ipQ-{WtV4>3^59CgnauxuMR`Zdhs<Hk>zHG(2Z`$?%R*'
        'FeVt&j5)><W1X?xxXL(gyxDlC@kQe+rX-WqRAj0$wVN)cCZwjP=BAdV)}}s~`lr-?r_r?dw6wH>w2HLmwBEE;Y0sn^(~qTpE&bW_AEm!y?l-S7Z#3^RA2$CxqbcLwOjTxL=GM&XGf!lGH1nR!&u2cK'
        '`Cpme%lt{^Z?be*Jy|QW&Sw28>yKIg$ePWr&2G<LlD#hbUzRe<LCaUIvDPitdu{Qy^R_?PhwZ=5$<BE!w;^{T_fYQbxew+(pJ&K>B=1%B&p{n-M~h>HW5V$T$A9v#&;MTj&+>x>o`U-do-TN);ID--'
        'g}H^zg%gFR3V-ahJ6oNboiom7o&RxZT~)4T*GAV_*JDLv#pdF5CF+t-l-f%-m)=nNSlOboZ<c$@f8s8454v}`KkEKjg{mU0qNHMf#mg1%c(Od-_x!aov$DQ&vhw!I3zaWc{@okzE%z?*p7K6hRb4ey'
        'b++pHYF%|#^_J?7RG+K<a`nsAZ}{STB|fijk+03y>sx``t7frS>OuY&Km;wsK_b-ns}kd4wHiq+36yjp5TOFl2@nVoR)8Robt+7eUX=<UAzme_L@X`nMA77Q>#RDW*Q<4Uw_ZoALOzWT7XI*sVCR1q'
        '{CBXEeEJ1?>9UW0Huws$WnBI;u?K%eTQ7f#Emu)=JAqz6OeBbb?k8f13P@LHprmimZvYigqM{qwI%l^Uu_9j5V_qoVM|y_*2>@CR)+6b3I#HYEbQ3qRJFJr4E$9h+n!t@U!Qa=6{9v46^S}edL|n78'
        'a{I!qG>@-7N~DEQ2!LjWl0YEfafTso3qvf1`xb;a8-{3uPb~;>Bn;6AAD1C$G{hVp&G6KMb?gm8bn!TE6vS)+mvS5eB+^HIjk0YPM;GWL!bQOR_gKjeco`m-TYr4v9(2Ol$hzfm5}w0xO2pKZJV5!F'
        'EoiAQfh;7dwBm#YtpQlahXqtB^|}~|s?}aKj@h+=`qVg#DFFIpT@p5wsFQzUwV61WRzvuo$0`xK;MS9av^@AtQWkuHv;?bzZ?7O5iqF49FYWx&j<4)|-~qZK_zd!BANK7iVxGXG?4wU;h?<6YEDP~c'
        'tEd{;T$n?LtP_dCZ0`raxh@&Nl9irnGUyVqg?Ou^<@2H3Xh;zyBm0e*mREWz^6Yk9DA7k^j@{7F*gtf`!7rZhx3@N)IA7P+R(GCWS~I$+Por72c>M@DS6W<J95j}fl~v%VI8i@6LSF_m+`;3M{#>8}'
        'GQWBn@e|al!)%I<pozv2gb@)3vJQI8azE|!feGNe5hkNRKN!jnJ*dTTHl?K+Q<4%;UPxdjW=U&ws%?3Bo{Gv!ce&9d<>lFJq9MhI{q>qek?bBhyL8~}h8yoR-59^TW96pJgS{)_ZZv#4Y3TF2r|w^M'
        '!}U^Y-$$<7chib4>CkPAV|j1+Y=~E8rJnO63G=!PaW)Lm4v$^|k-;b?L*Q)ah3^3@P_k`-k__TV7@~>9L_#1-FrNA(@{|VIv|T2#F@i%V<<e4Sp@m+A1Xf~vtQISgtZL3SZq7D#hr8TUfn4(EFFf`5'
        '{W~`O;umP1eCeStT-^CTZzFcRZH~WQ>G||LIS?mfr$C5g*}Vq&z2O?(<Djz^DzSI5FgQ0&1QnaU(X&=0%KUym06wd+uUK6ypU;xk%%(_qKKGGVg7=ZWV1R5;=C0DqO3nc$nFHX}d7~sloDD;?!+{Tg'
        'XuAr;kuXFf?3E$t)gYSSCkxgwhiNn1u^`0WFhm#JG#>&b_ewq@CPi|O@x??|(upIXg>HEy(yk=5ny6G>6%N8x-uYBWe>MfQpw)5Rm_A2-T_5>H@P5)3{1TG>8#{u(0!7xGM_H2tzj?w&RB9$Ildy3I'
        '$_G)P;xt+fYL&=^Vx-KGG&Cf1n1ph^54a?G<uaNmIaLrY5)wV3qE{4nUs&H9ESFhBeiH$!B|9rKBh92sjE_UXl|yp0(Sj=^xtQo;va8Z-_gHmy2THK*V`sX1&u(0Kpd<0d*q*ND70$w;W>1%kK1zz0'
        'istK*)}7zF`GJx8ZSB&c&elEc9lM)cU8Q5eGn=cL6p3=4+Yna8hPb$Z%sJ0_)vEC7g)1N=HYzd%@<<O+hvnIM&Y@OCTE$06E18Rq@cA5;RRmN5QB6?7xI|P_LGTJ(R$ckRCoDLBnbGIg+3|PZG2%RS'
        'Ecj!3Dfm;8f7wThf<HpMBy9CNoTu}+lo@zCNyaK^ZdM%OJ<d~l{Mjq<h8MY&S}Nlm$C;XjB<tKGm!~m&6M>);WLb)MF-wonuD=OBtcR_yBjvzNk~!tDeq!J=w?L6GrO`B>eH-&jIF2$z+wAw}LA-_e'
        '6`cAqMC0st=1GtqZ1YDE5KZ8iH?nMUz8HZ=^Xwb*Aeb<)atR_sbj|*39z_0Z0sM<ooApsd34%SGeG{RpBJl5={pLIxdy#wckv2N$4M`XxP=U~CoUL4A!H6m}<*xFMO)-BW0XD7FD$o&~TA5f5FP}&r'
        '9E}v5MWx-_Ysqm^@2#poR=+)|>AEhdr>D1@JQws1T;GVjVA!1E__}3!6Z-<Zd^_jm2ER5&E26*)dkhJLbFE6ClzJ)R8=2vwh-941#>vTuVH#%=bP~{(lnltk#(RSQBIY}O*@uk$Rni=MHaJB*tA5To'
        '1?S%FoVp%)?!jNe^4X5qsG&wiK_}}zLg+BkNycJc9!DgWyJ2dbPNhwiClkY<9~t(ckoL24j_@wbnW2_t2*jwB3_u9e$owAo7SE4~gvZ&q{5Nld7VEn>`!*x2+!ujq{WxfRDpn&1b97CV$%sawpmZrJ'
        'hj)naa2&)X>yi}(<JRk$co6J@uJ6%ree2O<j~#pryZ3XNhZ5q=po#o3XjCY8j%&F3CpB2vha60%)53#Em_Q=BzPm~Jv2#I`9GBmuM)W+T%kL@_JI85Sr`VKP3()i&=e|0{qWJO^dRk)G$`D)zLr9WD'
        'mF&cF^Z0glJ@02SEceIi1ge4rg1oDA)}+vrsq$`|Tyz*GR}JfR#2a7a8=2zCkZiSwDNgt_v)esrKYBuh80flweN}dt8WnB*!<8CF66Sp~-SI=z^oi(KY?igQX--S4N#yJgdF6_>jefaMzTz$Dk_ea#'
        'NoJiHm2M(Q6z3^jw0K2_>=<#UfgGB=yTAYL$xZC{rjadMM%HcJnzZusyLR2ba^?NIc71;3&Kvgczv-s^`)^RR-w*kyHYuZ;G0z&7A<l*&+7#V8AL2+Dq7fdO=bg`Qr5Rpaunq-+?`uN{j?Zp{ObS8H'
        '2=hwp4cFNPmlmp%Yy2iI(^ptwf&O$V{>z-Nju5IG9MyCvBu3eEi-{!yNhKiCE;D=3(o}-xTGx>L+72pEiz@Ymmax%hDz&mZRzpP*t-6>ftIiz)1+6w@%^_Q^L$<_}C`#+Ntrkl(8W@R*;+-<&5v@S9'
        'li?~pu;8_n@kNwTti9|EGl3kNxiF*9gbc<43W*8a>Psi-ar4|&Ph@C;^CDx$upvkeZoF$?;I57BJMzdkg3pkO;P**;urhB)d+REfYgKE@N>|a!q*dp4q9<Ec(#IW`-lFoIO}jff_B1!|=|Ec$6rXVm'
        'N`M&jy283v0D=m2f?2B}i(L_SS9!-JUm}2B7axmN#pGB;u0iC8gWax+2r}po-g3*qkKNqZ*4B74y|i!B=IdvH?DSPvRfq8D;qqP&t7UvL89$-DubN={?*%oT;O&Y;F%RG8J+~555>P0id96>-Gi8ut'
        ')oEnOY*0K~yFqU^Fz>eS*uDcd-E?5z-o1OL>80tN6BAQ+kRLxkF(FH(XXtm4fAwf7J@1c8Gg3j7OwhSu;xa~NSG6FhrbNu7r$DV%7*Rq*U_C^#YYqcNJvIFSu&n#Gd9Vci38J2ig8V=rg#!(S6aZ^>'
        'swu@`a9~gLc{U9Wl-eQMqh+6D$}RUg+@@%zqoq~lT^sN0@3~{k);qhK7p)Hd#GX7lRhyINT-nkx<a7=B+f2g`Y?^#vbo7DA(NC1^`i$mauVq6!`X23jT3hzCDI>feM_3OTu+|@=B~*n<l!lZ}x)Mmm'
        '!Bi_8CWfP|S9{4V?IeJVbYlwZmOafX@iDe4-7%U>c1K=bG$$5x@2GF97}qABNEAw|zVK;ZQ}d#a(@Pb@4gR5|#4SJgveOa#2RZDmsHjr3>3%Lt`xNWvpYtT63~@FL(GDM*4}qF`KiAZKiXHSfZn1e#'
        'dQKp370t!bkfCu1(T$`y!46}8g^@Y?c77af9<abeWs^~$9}E?aqgk>t%&A6hH5ZX0X`a=L{NO02^PE%09i}YGv?f_SIK5arp&jU0)RNw@cyLo`{Z!ww>zXvjrLLx`26OA8bvsI%u1l)l-l1vfC@C@*'
        '=IBz~-M;#Dp1MsfqOZN8ATuu`!B98gX;|lGx`k7RQ+}yJ`QOg7fMkfXVTg7(as@;Nqp%FY<8BWDEKss7x+IPb8pX7huLac0<W6R8C|Sqnt12Xf=4W!r6UQAp7W$WML3G>=cHM7(O3Qvim+jnn`5}gZ'
        'Qa@ra#P#X2e}!{7UPDTc*3IitEcPg}T<`UalNzu;^6Y9*uobx4jCPskXNG*G#DrL_s0KaJhkPaOBt?2lYgSCR9P8`o=s(taB&qTGCFI#)Rabw17rQUHzLDY1ap2>%Mj5a7=HV_w+!lsd44+;Q;%peA'
        '4enkL;z$^x5pJL7<IcyU`HJX86a=@AE-3cVQf?n9kP$OjF0nUUXBV8mqE4qW$7P5<2%^;E5Hzxm$HNdE@S_DWpX+@md~_aHhE}LV@I8V4Ti8K~mo4+Kn-}pMcJV|Ilevp$CCncpBqca|(|0c26bzy{'
        '{ypls>|>mii=Nk)L!Or?pdtx-UKAVTj#el_6P3eRU-7(j$%-E!u$J&YdS1eBpT6nX@#~KtJ^l1;2M=PCZ_#9a`N$i=bnHEEnfHED@wc7xdXKf!8^Zp!q$2+}e><5^OTFMWdEJ5@F^m7}U+(_=XYTs*'
        'U++49o@^lNXJ>==2Jaz4@G>GY`>tXuX`uEgY*YAfRM&teIazkBIWYv?|GabNf&0(AgBI{3!52w!a3J`H*;%<2&XZe|+4JJO=#C6=HVn}Q+ZKd45{76*N=9%PQqYVLdECPt@W-I^M|mKGb+8e_vJ6Fp'
        'ur4g+7J3nubm;Y>qs>X`AyyQ1#A+~;k>DfbZ^3h9#}4wlojZc&olHXT)_EUyD1Cf(-Yk+K&W0h{VZ(wDN5T+I@XWmR5XbC4sE69X3Qm&R8PKy>U7kc$G%Jk)dbx@*mc;YYxEqp1MAB&vXQ@M3Lql?T'
        'D>FaPVnHQJxI$jktr01U>Z&Em<)~7r>q<bF1MAih=EOvlQR2)Clu?hM^7kqwBw1LS-w)Oo4a@AlG`o#}&1rXLq^BBLq&Y?dR$^t5W|NKCeO_+`YH`WImAZi~lDQ4cCUnTIhsPr^3-H%V$CnSzOcYmY'
        'k0l)(o!XO_sMBRRYc(k&4u9uqXKq|qYfF#LKIP08m#*Hm`5T6$HL9F4QdqI3qb@5$YtLxFag#^o6&$zSTobpz*SRK^^Iuc)MY4FqT<+`P+_p7yxi5rs8wcTvnnlul-CXXaaBkOTIk$igQCk>`KC)pB'
        '3qcjm??An?5FVXNSy&fyh11AkPAEsk`lLTO1xG`Jeyo?MwFN|!R5+v3xPM9sTDsb4kkq1D5~p#ts3om>B8E-85jKw&b;rkY*H#m!aD~7AT1vrOneKQJ8#`CQkl$Y6Cg85Cs4FWeayfGCHfwffMygS-'
        'OH7E1!CB!<2y*~qfxIvem=sUIU}Z)hTP|hHAc}f7H}^<oh$W1_8JH~UEuX2VDDh~HB^_9Qq{g<os%vUd@TAb<TakL)cyvwsc5CLg-~LP0;I3#2{@vSly4dE5>uC2h=4dnPeZ{%REUmVj=INE0t!*8e'
        'o|Qg#MKxL6u&6QkW1-2PZj|yeEOwmFtvCj)JX)0nUzF!#jE11kMfhwEJ)kn^Ql@LB?2;?S^CEPw*c>Ec)U>nC1Hu{QRUpOCbXx$%7Y)N!b5hWFPEXZmrDVm$NFtig$s}1L8&VF*jt=KlVoPIHOO3+*'
        'X~Pn4%b3?Yw%*&=;H__Ii7R#X(o65<RJ0sgw(L;L#x(;=R<B+%z)S+pj}GKKGutC`l|}bO-H~hLA9{VfxNmPm!`{B}8{$rA78TbwH`kXel1{|l5Z7{e>C(e3o7PEg&*~*hR##Sw!#hKB#KGs^v@)}Q'
        '0CV}TEBPX6pOkYmSP#O`y>NU%=(fqZ+!w;oO)P?}$au#*o`@xCk`&?z`9WBKClngVqbOX3Cqjfo1$b4Sn1gv=o={>vb38E@>v8k-yeOVfHIG($N1Lja8K?IP#z9?8gTK~?Jkfk;`Le^!#f9%(_VqeT'
        'H?CT`Y~`APzI7oQ{hqHVosy&PG&fAqNiG3TaZT9|Gb9VNXw_aMSv<}z)3JiSh(38f)cb3+1m{r~i&E*55bf9)6od<fQnNByL@P5tD_>GW2FXyusMs;qFXVcMmphIouSwo_64l4zL#Iz4veui8&co@Q'
        'C4O7&h~rfHn78co!Mf(=I^?*xQ@eMc(k1%y%bT*2)vHCjxw1KbQDE%k&EvhD4c)yhExlnLuz?XW8SXgn0#ymqEE=R@(IDjI@Cb#~A_3HeI6BGLKO7Y!F>2<AfaiptpoqPqzP*0`o*r4ewN`WS_N#xZ'
        'QLr^Cvtmw)aS0aY++QN~Pb;?04`zch^=E^O`eB&gC@^e>d=Nz2RUm#4hG^WtA?Vd0_#C<lCUe*}!?CNtd@I~i*WM@yJ|YEtL|ov875=48WE~4pqsbwvg|6`UNH{(ci{*f*7RNxNi5w<vXqd`Ni;HsY'
        '*_q*?auHX|RfkG)%W5gCw77BeJ_DGLO;_j=lVa18&GFu>@~TvWCgGzC4ry8Lq`{h)7$4snn^;n4ai?ksA7h*tY+dkXE`?TvVwT~6u$l)3*#4Soln$ck6?x3^s_%WG97|=(D7s{;U8mD%GkEa8&8C&x'
        'V7D0z_*-|RtE+G6#=hE<C&^=@hV~_+ixNhI-JJSs(YCjtL@b1JicCx+k}8%6a-<y})bfKO6Z1n$s9GX|Kty2@BuO>G)^`@kQ3AGUp@B&~*Oj1Zb#*s~hxy<`ezPT;KweIEp{3BAZZagsYeba*StLst'
        '!cbJnBSwZGnM6zx1<bDu$%?|seaR<c$|`F7`lS_(6F%QqWA)OML#KCFw~!WJO+(XXmo{s&t)8l8M@hq;?(RKJ70xBWw24i`vaGXX`HIDhSIE4}Xv3_`v$B=BZ7%oqaBkbiaITQ9<VvI)o`X5)7sB~X'
        '@J$}YYem-Ab1vvZpPUI$WgSgkY7J{;^pX`naltpfh;=lZ-X2;<lZ^+1&aPvox<S`EZR{%_T0OnWQ%5iTyRcyA%HV^f>R59_@Oy|Om2p8FKQ7Ds**m$+Cn1?HuftQlFdc?zoBbx7lRc<&vX8~~zCXu%'
        '`bkcgrc9-uz;>ud?SQC`-T_g4^&Jqc)6{tRO{^X3Au-%ukZW(rWmx?Ib94Au$hmD_2W2<HYy>8QZ-CrO#AL39=3lTH{)IJ|c;DsRt``_=#%uw+8LlCZ_eCUq|70az#S%pkZFXK{C7Ne9kvHfI5Lv<j'
        '_rt&CQ71me4YQYLH^JX{z4yyBYG$zlmirf^Q7mNpGl0!)X0Gt1_8Qv50}wHKD+>omo^W){E_gDtraM;NIhtmp376km(k9nWIyr7~{cV2;@med7fGiH}I0*Awa%gG4IwA@(Kl3U(54>(kZ+A$B*6Ck-'
        '>c4+_+qtFmQgGe>yb^r&&qKE}nzYVJtX;(BK_!CyOo;c1fv+Rgh4vhTB8=E+059-82T^%GCLrPo@JMqEiBX|QaNFdNBg(l;H7(Qmj@m}re)-$^qYA$mgeh$MAw`qs;tb^cdRFFF2638OKo7|l5IhSC'
        ')(ktjB+{^_mgTD0c~zlY)MHD2Daf@6a*U*v?>%7ggG2rpfv7;MERHjgX%xAo#{*y0-5Lo!4;~{4tzxiT1|qLpE{cG->Pr?$;ma7<qSdaq>2vHlE!$?SbIbmiX`Tqcd!8%{b_*%p<u$#!<ld?!>!w!~'
        'S6r80R_vk1p;C{pqOxk^D9VP)6KxH_=Sg`(Tf0B_d{|!DKo47(yyDR;)-^p>z$}DSJtwQ?L|OG!MOpPiqD+=$Y*A)TmPK?V+yUb<&*0kWf{Kb-YFy<l<>IWkxxKwP_@X?rh%1}vGm3BVeR*Vg{_9FU'
        'T2327T&m~3#f-wG7Z-%?T+4ZPb`z(A8E$++Q1<#WI%IJ7Nu~qeR2p7Wt_c&wB6ph&CGYl?a0`O?B0+}aoor?>=UQ{^p`C0Y8Yz1xP(;k5)nMn^rc7%j!9MRFSZ&K7g)-H`R=thyq$u(iMvP9R5&xn0'
        'LKOF2*U)fXZ!hx?dqbwW?4&BLD)S53rC5s<eB_?G!Yi!cWAW5HKd*vIQ#rSB11wMnTBUGhK8xQUm)jsY5$`XBYwOx8=l&gYbL3o{_e+gbUZqpw^Ybz540%_=4AN4;0Zx<C+yiCY(~9}b1Kq;pgc@{&'
        'hUG*iTdGu;h&hLJ1P9&ESEp+P?nQF$h;m1xVTSxEDSA+xNM;n|+4%~#Da0dufLMIS;Efoi)&tbE)YCOq?jGxMFEJkWH8uHs%}saGFZLCcbROyMKHOE5|LWh@3=FIpT(M$M>B%B)zu2JBzX*Fm<etc?'
        '<9$$M_+_N)Z7H^B{0vv(7qy_=dd$$~?w+WqnCLETH|=p%rKeZ9`0qP~)xXQO$!OZLzWYvTx2w3Pq_n5V)m<uk7@N3<!Kl7Zv2l}#no=JAG4lt3M#h3Numg02Dd0tl?8VObnOd#^K1&6Gj|1=70w8FV'
        'r|9KD(C68cB$Q-o`#iJN>lPwLfI6m)OWa*!?((rN&r%aT5Ugox_Tf0(`D%Vq*WvE&Bb_BheZf{nel`ptJvxPULp-!Zt?MLnvsz}Oxkbl$nc+};JjA2ppy+hQB+P4IqGO+sR9{|JUROtr8!OAVdFz7T'
        'SL7nL%I49xWJ~M-%dN-U{d^wCx$P#FTZOt5F%0MS=tA)*isMlLo8-+qIT6dvl<bHIogvQa!$Fj*Ep$i2@nz|(jPx{P3ilrhNP!gXKZIAMqZg&+HEEK)f1h|<^7x8MbY&&|t8;g4?;drlj?q$2QAttl'
        'z;MBVxbYsbusAb2IW<|EP*7jov9_$gT+A!a$+Bd}#1$@bbuUpQ1LbsjR*_|ohvf|AlzLXCR9`5<MY$G|b9;9z1l!gZvgcONAEI=*@rf8TGeYB@jaCZtmM6Iw34gCKB8keLh|WOS2Z8wr_c#I2%u-K='
        'AtT=p$u4Iex@y)OYoT3sIXN}wJ{gkL5ZgNuN^qV!wP*YOdT+<zEk_&u&FvkFOA0D#Dk`d)$S-#t9Ut`eB_$0vubtfHcDt)KyPf&v?e#%+##j+{`&N28S_W&vJ~I_gs?i{#=nhj_%|qM6QpkFIpZDC7'
        'G!RHmVzDZ%h6i8uM9)GxR%TH$=h@A@X1=sRGWt4~E}g#R7OS;$aUV$^J#=U^`1ibw(FnZEutUbn!P`YnjE$j^2Be876f_#`Fle=2En;|0kUp*aJsH#YsYbi<Ihig_o9*->mSIf!#j#~k3{Po4NBHPb'
        'M0u*O^Pl}&8PZ$(`w;8JeXE&FWSD<bNI+-H1P4P)N@}(j2&WesugtWWU|WJz>zH)oDAD1V(4yrv!g9wU1L+IK6nO(1qqxeXHgPX67QH-zUWBj^*?pN?DtFG2p1OYXo69dn4*<@PqS*{K0ysmSm*-8t'
        'Y^D8!CZJ?YhQnN-KcOQ)NtYS#==+4Eyk6je6fQhe>Zq8mNqNP0v$FT<kPw=C<BNKOvjQ7oeT>n_(R@)^FNxe0VRwlC8dy7BRP6Rm@1ccpn}*3?@Y&}2mPX>f{N@Voxp3T>+;~xu8{bj<5|;m(k}s0Q'
        'lXJPRhjZIT=W<^N=Qgf^D{4j$_~4bfd8Fl_Y!ziiw0bFArfY|sTR_XXTz^qn5v!Yn<||?^Dl1~2goUu|<fCLjMs(vSEx0eCdfp0o^;PyI$h!rEpMLX(8*jYfo75QGOzyb+rd+##I9_#6LiH7U5~{Cp'
        'Pr{R*Ilgi8jx8IHf9AxdNo?@|ImxceZ<6ugJ=j~hW!BqQI2GF9Rqpo|b3fd8^_>XS^LHXtU&BrWhgAH`mu}v_@0N@Ib@P#Fl0?KOpA5bm{GVr@;WS3uCl}jHf+eUc2>))>Br`Y{G;I9}D^?A&_+5>P'
        'dz@@rAc1KGBI2b?mLy0_*6FQ`EG8!0y<WRK258@GX--d*5_A9S<f-YC|DD|6yK^*2pG!&bI&#zH3*|1x3o=HG-+ry|_t#)9|8*rFIeBO<_l0n7Bink#PV=N{?3EUJo)k&Mp8N2ogX*j8MyS5V-3aBx'
        '6Z{EzCipB_w23Sp-4uL^&n&rRhW+oNu$S{+SMpJ-56$Ji5Qc7oC%7MwPxg@;>C5Q57s7?kK=IsegH(C9LByjRdCinpqu4tB6x&6>wgaeOEVQEE$F+O0{H3G3*nbr$G`2#!0aPfh#lspRGB7a;EW8h('
        '&|a94&b|#s(XHkC0Ah_!eP|y5YIS)HIJ6Cbo9<=deE^1(&w86`yqh!AO0^rcOIkh|qt&Vn3281d&S$c^+FWE`iL<yY)|h1}R#jDfWGW%HiPBViy0tOSo}3h$Z4FWD7Nk}z>Z(G&15H14Mk(T}xTt+X'
        'PkbB!y)MoaZ<5pyOJc<^ma<h6>5~3p$?))!f#Kl+dv2~hCpVYuTi4e+Jlxy2uCt=F#N#O`t>E7fV$;uJt9I@UD-KP5w}>JF=l42|grdSJu<)E6?1o&O&X}juYBG_9Owrq8y#}kNo`#z@nhZs^HuMhM'
        'IX-b$e^0}$!B<^vg`0-gO%}Adb`tw7>o$C1aPSiw*4<(!J9pCN9WA>~o!Zs1qnYjmWiQt<^t)1_*zYvStRG_S0?yhaT!_h-r9!GT*P0`0P=e|Co>mWYJ@iJ!RLFBU1pQ0;`1DLqufHwxbMdL>oJECI'
        '1^R(o$-hdnvqziTgA;hmtSkS1@PSbLgK1Vh+mD+-1d>ctd{=V;bDP-4#zGdZa5BllgZxe&!*Ho($-*pn)no*i@=}g!=s|DO>Fqj6V`d&<l-ji09ER4g;=C@+h|X!G=2U+aS)zFMZ}iar-@XP}w(3NC'
        '`^lB7PPVt7SlzR9X;1gkrAaH#PfgvwYUTaArp~Y2dHnF<lP3=!K8|g&FA4p8uT`UrU<yBYp1=fO01C^qE3>1dnKitNlu^*Fd;0D=f8_-E{ivr+-mzDMeAJGV%7Xneow8Vmfe38LoV&GrtwFUe^l`3?'
        'O-2|B^(E?w$taljdCk7zmDNWUWTn}X3%OQhTS-DwBebCi$tU4|tD&ZJYNXVc?yIhA)0~RAb^qSuxl39H2L-Zo`O(ep^n7PlQB{jyv;D}Pb(K90xg{&Ce1<R{=*6Dp!&jcLDc%w5U@@SfuNK)ZDCHAC'
        'bZ&_321z3zNtJWUQFHv^x}uZ>YEhD1BO<#-5ufy4JGipsFT1Ktz$V0TcQv2nYv;SGkxo>YOtPaTlG-Du)hE>*zM6rahWdJUi?61(R(&$&)YQJ?2V1+F4<_whFIHDnR99C|INe3=Qirr+)23BB9Qrj)'
        '&BJacU(*$t5(DwD%pVhvRswR?+zvl>kP6!(0UP-=5<{cC&<p;pHoAv#{M!zlE?LKdAE;A3gsn@VpmgiV;ov#ad)KmM!3SQxbrX3$SiSSsS;82w8pm!qVv-G~o-h(Y3aRxX_D!!Kd;S9R{3Q@n68m6U'
        'RIkJFn>TbH2A)R@a2Rk5_*XW{Fl3YLD~AE8Z`WH5Rw+EuN$bIzG$%D})eVa~8j6|{Pn40zf=`>OM%y>nH1AKES|gR0w>8vvIxOU#oljKPZ*A_{Q4flwYC<k$dnnHOW8-3}K$BS*O5xV*h%NWw?>(+O'
        '79$gh#(Fpz0*?lIzxN6Q&h5%z8-7rvWsnR_XlF(}o!jjrT}8b4j^AW!-O;mQcgn#ycX`XQnAD}dwk<VH*Y(zRwpZ8nbtHY^o}s&^7OfwM$t~Ej-Quj-)YiMBW@~3-U1vvqeJ`7{=;G3JzCzXbgv2(O'
        'cFlc^s_Y?+`WQ7LFYFPpkGu8UBdAFBG9xa58Xi2dIe3(ceUlZRC*_BCZd&=&3kTT(V-8Y(7^$BIxljgoKB<?ee548^y+tDOktvgNszb8??XyBEA`Bl5^}YZy_05hvb2@<{XI`13%$l8^YtBuGgEW#B'
        '@m;?+Z_bQS=6qz}P#-xKjmwX=bv2gzPF{E2NuRs1yY1-ms`^@=ueQFbWl48uXZMn%(lsqDBL;n!clp+>%e|c`hT+zhHKpXsB_+=Ca%V|N@M3k9r=h`9RgGNA=v2$U!^?vQp3o9O9U_t=B;Yhejgn2x'
        '=N4D^%G{EoXq6iwbWuWzlXJx)fv*Klrd%5PKF($_=Vjy>^zpG0GB^7&Zf?#p$HWsEaGg&$lCf@Y>a=Njd#_ZzvvpH#<DTwYZm2oDs=ljzQC(|m(onC)Ke}DjU$<p(&#wB%KePYwQL?I|v7x`Wv7rmd'
        'Y!$NMw*T9={dVFe&yrULgEr;+e&m0_K)-`jevkhRf_I3Ety;om@?!97@_w1%*OVPKY_7bu0PHNePllyYu!4g=kFY@nc1(f&RWvM{gXo?75bM=~-EWDoE_%3i(aY^g#k7b`bLu@I)8hKE^rDhh()7p1'
        'lEUCYR#O3KV&}}ErbiofzFE;XXIAv8dLrzB*mS3!Z!N8yujxdI?bC4^3X@!}vb2<pw5)7(pV-;Z)LiOvWf;Fgn#!BYjcEyKCS!W0RaMv2;4VR-otPEh$@^79+7O$3`05jO#U99<)9h1><0zS$Zw>Ux'
        '(H*8D`olZ5iz3P_WJ1g<^uabqbb+fH1hO~t0S1909UflhS1qR&tHox^$;?d4O3zHsqASGKmc`9EIi&@Cq^71)Fr=B&QZpM&MnigPin_ekSDaIzjV-f#8gSOf;P`bY_CUG6WX>Ll()T@F-}5nyQ1)yT'
        'ku|(>SkmG4JoDttYPb912x;o~|NT#G{dXT?D*!m|UxJTB&mFQZYVOF7SMCb&xDAdoANdGhM_A8m5m9TXqqK%{e2lkS*+XHT%kzcu!f_<|2m_NBX=;#4E9%ZPe(F;nIrxb3RXqHLT!uVC3)n6KioCs3'
        '*%`A_nPYv31%q+OZ;42R0-Px`5CMbzrQ?Wc9t$&Z$e-|d03{Fect9!s{sz~7iO{1&AXO0ujIoG?I%N7U_=a2m$#F=yxWu@`gm|V74I<LZTTDIJF=kauc<)!mXpTuSs(ojEX&WBP|HUuz$A)dcL~=4L'
        'X4fJXIY{b681G~U*|XzR<fbCRCN+HLLIL+pxRp;PqTcz_=CTEWt_Z!PLN7Z(Q>9WRsuGR5B<7*$kxTS^N4YzT8Vsdp&cteBR4Y_563zL@<x3npjwfHo!(W-)X0pJ?<q4S=5-&(~oLZ{G5#9?szDZKf'
        'camwEa|LwBO^JlP1~7Ia)Q~?VGZP@wl4;4#LYy+}x&pS8>8%L+G?IfGP$8ejzy{#eB2R8!d{z0L_)}uTRBz|zsx+@FFZ1-7pLH+GOtIL~3%vWq#&KWeni^Manc3tn`<XmCY$sVJtw78yQ0MnCgAN3~'
        'j~o9V7D-5At5kG7au#i%JuL8^nPE;#N@NEk^C_fZA$Nn_qgNColeTUY9cV1c8zB=Y*?Gp>wW&J2vM4WOnq%vA?}<ZfchZWFeB^TB9A?oNb3Xqge2MH4B+lo51P#uDz#ruuG7fl@RFEe_yPS}sLyWmb'
        'D9&8yCm;uI1XSSOh``MwbsZgbwH+Ogc2@a1I($`3qC3bGIZ9sy9k~1j@(K>=&?O}j6)dKV4rB%8Q$%1@_v(zgWEDCgdIwH%lf%pQ7kdqMljJzpQoChKZA*1^OZ}ED^)1z8s$kV1SyebPQn-o?t|~yr'
        'r|j$+{`Hd?y%J@mBtJn*Nn8v?gkge7!OHGL4P|UDvGaziyOZK+Y^*nyof~*fpuSj~y;%V4cqg{jlb)8!zxvmOf3(?7x7Y5KFSo=m$<8mk*DmStMR7)FVs~0^Vt?lDtZiAlv$_&{()tnyGIwQe%PiiO'
        'y6w^NJ0~8;pNTuiAAR&uVz`s(YTN7?@+^Ietpl;?OyDFV-QEa+YeHkiM)D5_f4WUr{oZ{DV!<-s=4EvL1oj7mP9peTT@q!Vhcnye+lPWbJ&e$N)ZZcp$V!CG@|%GT_==Eh2htnSj2A6-2U+^omMwBA'
        '>b&MsR242IOk8s*!LO8>y@P7`%e)zJL-YHWoDref#4-KN=FOY=Nn>Y7F497KwKmaYO5tQgp7y%Y@H9Ps(@i@M9N6}wU;N@nKYjVfKVw9X$66#_ODc~%AqOjh7x_1Z6V_x$eeZB1R~(r-aA4}jZ9n_*'
        '%Rj|BI1Z=C3HlGPGP#h-gZzlFiV7;Unt>e_Im!O!pn8Ze_@eirX7kOG&AeSUdstXkSt9o^x#eNOTfTibPc$&Q!eHdzd3g<_edUId($bO*D{Gr;TZ&7XYn%5^^e<UdwW(^+lKzPuw4kJ?y<bvk2HLyJ'
        '3h6evZ>Pw32s<rXzh~G{l|cE47(|7B)|@mD6={%xb07r~6le%Llig$FczHc}98b0xQvUwTVB>f$u5GSsDk*NRYpz|jp#*<6?B7NU%evbKG%BgTy{Dvr?ufvapJ{W3Y(lzAU_*~vc9kdCanJm~SVn&V'
        '<%dp}#N>zCs$-vIyUC{D8zlYSdy&D%FYi!B&%tZSXNOv{dQkVV3K%bN-3LN%)c4)|GY*ec7k}@)Bz@aBy=@$476m7H7)SDDv`XS(@X0telZ}eQmCP(J##9?5wTKpLC9`VGJPq_DlXS>>Y^Nj{=3sq8'
        'euE@ooAFXSTXdBz9d?3)UP7ho@ml5E6BV^*8c6~(d+5uby7}P4?Bb`ikaOfX$~^~S|6S@s>xc1_50aT>Lw)R1XQCt+527XWHI8{R+G2BPC&+(NYy&g8ILb!0(nn9uO_gDgv5m6E^byF(Xvr918<)bE'
        'Xv3Ju)<GAoBERIc!*Pgb8(pc$tU^K72?Ey%T;25Qll6Q|bL|eaRVB52BQ0oHo_UCTir>0E*YUY$pJl(W?E<XbhqXJ175>Rrc&wD~Wq~fz!duPr+mW}~Ky)o62iSromp$yL41?r&=pk&Ri`UOj3?Yw^'
        'ZltyfWq{M4uOWQs)q+Y;kcLXqqh_;MtJdO_Re>s*nRj}J$1UJLgXA}Cm6l6e4dk(}4+Q^0^aEe#s~F@lxSOBvW$|aK<XUOiek48eDP9~iR+T~WC2mb*RbX*;j>*l!Ni1Cpi{YNmKoJ|z91^245-Qdb'
        '4Hde~Q5k~3)~Xm-9!_kC5mhmhv05tPm}^A32{i1}<}vhp<gki_{NM}&veOXhN(K&sMidr+Mw6?)uBEANasA@loLqfwZl1%+_Clx?KYz~JV#`pD&^H~*b}Rm|N7!u&eZ8g}mZR*#x_kS<{SU8dI`H7c'
        'br(h}R@WBS#*);ft`+Ml*48_lb?ObtR8>;u{nW>|-@o>gAM;I=e?8xmUR>s_bG8*P|J<&LFC1tZ{PdQk2bv4)G`DzcY0I`n+2+dcn%v3Gk-^iqt$lFkO?Rdk&J{G~mewt=EvZ#vQFri2d?8f8cjX;X'
        'x{~5Fqd}i6YE(jo@_AZx9#w_UK1!X7Qz;vb)lml?WkeiXNvT%>Qbz@7*xC&G#yrk4A0q0dFXCnBq!^bI8Lh%qk(XmmkB?<vY)Ij6yQ0EZCjPacWMW^i36)VnEU$wP2{G+C+|XxpOpc6<wf7#)Ktr#<'
        'vih#9?2X=Hhc(-pV=y}^5<lk5t4$hR-8@{8zqq7t-Rkzb!P3v<_r>|P<ZiW_GRXHcO0%;pIaz5%!IMb|k7rcp=9h-n^h)^|(7oZk*8)2we43vRF0T@Ww<%xkW%#2De!_De-ymSsg(6K>ogM!X!N0!J'
        'H`zimcejv=vX!;<tI99?=<wxx*=+aB{uedim={A0e9|A2Oe9qSAz~=_TLvn%q*h7OAhAz*4{On>REy+rXx|&vu=UUJ@If!kY4LtQnQ%B6+aC%A9ViS8`OT#z1iYS-n$nu=Omljwk%t|MNpZ~l0JtMB'
        '&x-@9e6csTan2ZCj*tUvp$J>q&g1B8)>c#$*Y#{%N$HYh2RE%h7&k4|7U!3h)b85cSD1HjsL)+dmz7uHYuL~)6_(mE%#Ng#uKGSlep~1AHA}_(V!JsbJHgc1-eWWPoNY@<Q(kt4J;{-oRm$|UbM_xX'
        'ymHo33runwZY_usN=fZBpnap&@N=NmjDOXfI+LJ@BPyy<O~w*Vk66CQ7sCkBUyyG|A<)>csIJ=UsVFPSZz*WW&SZxm#cJ6;v3R5kGXvE&wug|39JX&TfjY{W*H=vKHs(uZQSX(<vW7mGMIY;2*QxR9'
        '>hV)u-6z@oWOwygx69Q%R;}FYYKGkIp_=mka@BfusjaB0swk&Sy<X)Wh>I-6Y8iC)jQeWFyPeMN@fzQFkF%>{O>N!kiu|@>b&jj4s;a3tUtPMm5OszV?x#bXR(2=@Ux->RB5FuioJ7?k71eY)Jl#<n'
        'X;fMy7l>+&II#e=a&j28d{q_YIb}Izr6t8hj@(Rhirrw3rdIA1)QaBS>(GTngx$g7MoO5AH2TI^$HsiV@h+#cYur~qQdKolU$?%hYQ1M?byId$Yfo)1DM-uAOe?q_Dd3wc(Cw_R9j&QZ&;O6swh*V='
        'mF0@rw{6>by*@da*$iZwgw~6zIW3AK)_qxD!^^+e*M(MoS>N>Uv-<mDaZgD}PjN|i3I4Yf6=!D`7nA9tp3>5uBKh}Pr_Jtk*=+I|i)Y~b+_U-s4~DId_Z^fSGImZ@xSRwfeitxHab5sM%>yv(Zy%^6'
        '6;1;AZyzwVk5vi0x`PMF&15wA$)Lo3&wVk?&TO~B=lpTm$w-VWJynI5shGKo5>h}BDMw1!(ekpULBk?^ytW)Jvd;%rwgW_g$|vndLIG97(0o`>_s)F^k!(uQnb@ZgCa)6JKy5G2ItQv5u5%<I#iSR-'
        '-)UBDuG`wF>Cp6Uj5#6ZnzQmf(uvq(8>HhMndP3i;gs99_U~^~ty&j9J|O0l#RMNxSGvVDJLyWY^GGh~)2?K85n6+tbTiH(H*EG>^txCrTYpH=pjH;_nP#@ZM(9dLx4$EUkj0$=Guv*cVq-$d82@Aj'
        'F<%t=zz0ouVUihVgbuL{piEg)(vSVi%_(x`xO3gs>>_r+y4N9h5bw%YKA~@=C6grEJC6DL<~LNYPEJWlUR}M~TyL}0n^%XQ(-+xni_#C+s_ph_8~(RdcU8%m=G9d)P}Le4Xm!;p_FO5$%D-`xJhSKN'
        'D!~G5FLx>Q`nw!y=t33crE75LiY2N-R#2-{UCC&1cCzpkTJF<~JAnn&a2Tn2G<5p5pRWekz?Pn(OG{y+srK-b#7rK(S=)=&sWPSpzEfK=2&j8JqDW9P87eD@W9wn*Xwt}%4Mo>)?it-0b5vdASU%=F'
        'G#MzUF0LR3M}4VhWnbLUQE7+ig_QD+suerL<wJ=F2PNmC_^%skddr8lO1*ToJzw{vx-58ywZ!l>wTqv*hD^8==Rq#~=m|nJ(%gCCC?{3I6nZ@9xJpX+O^H8Bl4hNjXf$3;$Pmky!O8SBz?bmorUK9Y'
        'RIxx+lM&@2p|1(hr{TsLTRzQ&T)oa<OU~07W3*XLw}&ftyT`r22@fW8#Q1iM$~}}$jU?!N8=H1spYSoQH>ap7CHAv-(NZtDWxQ^uR<G@GG-mo%RcslM3Y^tNX|?vA#Utij5vL)g!saJp*dl@wskfqd'
        'WsyrtHcEUav_=b>2^L63dMF#EKL94YMLHEyO-5ZZTZPbB!&{`;GL^hLk*!DYMG3p7<%?h3e~F!^bm_pu4?leT=n6ksL6-A#mA<fo_*Wb~iesJ+#WaDYKrA@?Iqakmw%?h>@YHJlF;=y@XWo(G-iQs^'
        'Z#@0<rl+4SetPrQzP9;kUfZ9^-^hv&knExyo60B8{+UOY@}ZIZfwFVu#K*J(DQDgzk6+?!m-5e^?Y!e`*By6soxS6hvv+jzNBoUd<%1a|Q9fT!P)_|or&-NT)>mtYO061WYtZs1I_#USxVVsJlUEPq'
        'SS(viB@wY$HKHa(JQJg>u+WBA@NeXoZz*YVw$NfJWY_ue@gEgtvvhVL+r<aR$a~~_|2G|lEvq?UUJAO%OJrozrdN?bd?#o+d5^l7d;J(n8>EmYH`k*!l#_MA&yeq?Pu+Fb)VFU0PRn%icLh>lkO-G+'
        'P^-z`gO%jF2)r)++c$n2;W@5A{zF?i{njfVSIn^hv%k?&Qcv*nTeU=zyv&n*UkD%bUX9V~Gn{c^<}nWI<}V+AeADBP2Y*9eJn_iH!w*k9a$<Ox_uwt^Tk=IP!B%Fg$TG#OW?y6C+-KGrsD{{gi0i4y'
        '_I(cUefk1hwMW6AVheZE5C*0pU}Oaq^8@q*Sjah^{|zND5t9_Q-I(QXw;AlR;m_OwwrD_BTAb--LqgH|j(S^hs?n5GG}7@_YG!uA%7G2(ndYRGOGZKA;+IG(8s9m7s}MSLG%Cg!d6;;v$Lg`_$i85J'
        'e6jKVHNp3I9pnhPhkgb}&%y1q3^~ZeBi3yFmWQmv;UjL9>D_E|bpF0$`!+0FhQ)2cSDt&0wd0t5M~I=%^U*b-4tK)K%0XP{6`)xwsbCVBl(`O@_{LB9G~omkqQXeL7#sEVZp8v+BF}oM?2cs%cf7PX'
        '5>G_Y&kl9Cwqm~MVko|yxjAX6@`NpL<T!Jk*_o;KG`m5cWYU=;CvT!QdIzjP+(cl1mBoezd(_TYIq$jF)vH_ER;@b2_a(%)wziTt@Ug9R)v8wZux(KJ37%n_7RZwu@h8|A%57(liiiDie(s&wpUOV1'
        'L1S8i4i<siD<5n}MI(C4l82x|){&fdiI;faA;EWVCY8bGZhj}I;<dQw|Im97ywqPLZwNy9Pfzkl>O#ze^|HvSnC8r7dw(2m9I+CtD^#!RokQ;ip9?-0g`vTptdUWaU@=?5NFpeJiCgD25aKbBoI~%h'
        'GVjt$LDf4q2cILAH@^!}*cJL6=qs>zJKAd}nGin}A<kIzpcnN~l1gNeMnc@EMy=#8N>wBnRJmC1-#x@_ZMueRr7v*#Sk8IeLFK5fd|W7x1p-+}JaTqt@`J67AL=?p*G%CLi%!xt@I_wdHLh*2S{x@?'
        'd0x67en(&V5TzY%)6tbj>uCQixA5`<AF@1}?T)&mE9n4V-!CT@_^P-7X@29ppk=5S)9mG$yDG^Ak`nwg$gPr5`uc~F6ka!aoswhi^x8EI4RqklnW3TRnykDgBjq2dFk1vp;t21>p%t`gavkhz49V`m'
        '3f8QhrmqhTo#8bsA<O7%5D#U%hCG3AMhORD6wi{`H9YDPPvX^cUZum$BQIXJC_dfPFLbLM*_J$2x6n_QbT-<uvu%x?GUqIUx6oN)`{O^@i@jp2{9JnrZkIn@SY2IM=<^loj7D9O(MT8JV^vjQVRbEk'
        'PSP29PnVHBNUK!%sH~fq$7AM}{t(wtz?DvfZt4u!_&!Iqpgt+X!9rl@HF5~9HLe6xlo!`tMuT3L5ErAxex;JskoF>q_7Ww#Y}$rMN+g3#AD<kTXcU@Ab!lpjJ}o&Zg*MY_x;j2FHpXOK)RvH#VzT?&'
        'Wo{TF?VKC0c`mVaLMt5`8Ij8`ff*qkxoH_I{{-U%W(Oz8M<rklJNW0XD?)!~gU~+y-3s#U6))zNOOnG}%vLaP_SW`z>~zWcu~l2-Z*3)*nSDOoYG|KKg7OUza>vg3@-(zabA_Otw@AYmL*;EV4v&3b'
        '?YpbCjEwU(Ge{=HfB_b9N>wDqqc~)mfKtBpN7&lm+?t<CS@TOwh>OLsGY~^)4wyn)`4~4kxKoeZd0%;be4Wl^GN(IpY`t0K#jURw+tc$?l9NsLYNyJbS6;!fD1d(g`%=NpvB=l)t|w_EfgeydfB!*Z'
        'Jd0Neb1m~vTujp32~lUttF3zLGD~(+tXZEPSN)TM{LGs4LSv!J5Ff`*dcumfkQ{Q6?D=q9vIT`oPJh3=3-3SlCG;;oRQVM84EfL4m~1Cmh@bq8{awt*D6?|)XyoRTRAL$2H^|=4{*6kM`R>`g{)N~4'
        'IR(&Q$R{_h2<}Uw<(Hr5eM?6l=I94Ur{q4JAnEKhe1?-q4$-*zI4vXM+6UGsIDHJgYXOR7J8a%g%9uGEqxXVw6sa(N`En9{<8pdPi>4`B6s^s93up_v7K+}S$eED!CfmoN=wgvH%HM1&nouOo%JYEo'
        '+@d_ovO#2eM*f<c&j68=1-NzF$W3py)8JFQ3oK0_1E1tHg#`Grl8z@fcveX#AmVRA6KqHMa6L?+y*L3IVK-RN_bJ7z0#i#dXAJLc_<Is|@wa^lyB#)R&M1FwfIWEMh<Q^8VL_{$)v_CF-32}<!G9B2'
        'mO<=+^-zqZw!>D;-HSC$;nNsw;V_{VieMZewqdFus@)}+-il9+_;w3yfB}4-z&f|U2-d?eo#gGeDy3P8?O4}txQ;`xe#j78@Xp%ZhEHQylLc$phIfXKg=0F#OD~2ly!T>H7;I$CT~Rf-FlRY0y$kcV'
        'bJ#NMDZ4BYm_@f6!e#_1F@kB<kM;PQy}3@I7<<dwZGe8B-i;KsTtVOM3Wg!NMYmJTM`q&xSc-8J|Cv3<zB*js2j?jNOR9u_*((1~v|$Oboex&H5r3bC^Z5G#_yhj_6aFKlh!o-P5>kS{%Lw~hCaio6'
        'a-JVl&8=NaA$|1vsV$H`F*UXs(zlH4-UjS1FUWsYh{2N0V^iDMS}xxi!G4RG8+pqVV(6zZuZzQ5;j?fCulfJZ;q?INQ2qr;A6bsS-%<Vrsfy;&Dmp+n&||zGvDiBk+97F(hZ*NrCS+j`887s~5Uhk%'
        'uo`ZF+u=cY7`_GHhD-1r_#x2{6G<c4C_Rf1FVp`k?#hCrIL`3jD|D=Yl|&>Vbb<+B@X292w&5koL#h(zs5n(ICRKTGRfv<S<ROnvLN0@I5}P<qB@aAciX6n)511&#>DX&WRumy*Ol@RE-fSei$P=Lh'
        'tt4aUeE&Z^v$Ka*E0AEi{@I?MneM;)`>*a9jm!jf8wd40Wm4GhFf-7XJ!X`?1NtuLd!X-wegJwLv=_7w^aSXKpdW#L4EhP^r=XvK_Je*7dJ=R1^b63_pkIQX0lf%10s0fD9rS0=Nzh+FFM<9F(x6vB'
        '9iZ1iouGe!x<E=bQmyP)2)7#CYH+K;tp>Lm+-h*E!L0_j8r*7dtHG@Xw;J4PaI3+s2DcjAYH+K;tp>Lm+-h*E!L0_j8r*7dtHG@Xw;J4PaI3+s2DcjAYH+K;tp>Lm+-h*E!L0_LZ6=O=Gi`z_>^3p_'
        'GU!ndk9ju`I0fnfodzudb`hW#0e%r67(p2F5PG{4^e|`_=rE8z0>ZVXi*|w@2JHfsqa=!wC`zIziK4wuwAYFDI^}u?XC0h%aMqzv{ce`Y`dC9B-2)3tCdFThGgtUma)Tn_-AL`6H;ze|SIs$d3HkFu'
        'wKGW*<2$$xd)%F^nx@^)O}bb4$Bw<nF=yO*&8T^o*HgXvvab!coYT%3KR1egfT#?=BUI({=9oBt;SQxS^ljM8m`i+RMlGqV-(==_l*IjPn8M=y$efik{{u~!H_@9IYIn>4Y9D0IWmHq?J|S=WW6qlQ'
        '<oM03Rz@HzWG?dmI5h9c{vvZCxwtzbXeDOelDh}dp8+$OJx&;fg2z%8^K;W?TIApg=Rt|URlWT87T{sf{jOjZlF4kjpaL6TZTehZF;2tK7cv*je)EDkXimCVa@)8rWyaGZi2ZTX8I&*_@8_B_YCmZH'
        '#r1(M$$m16tEEz3zmyC>vd7)NXZ9&)oR${o50C$t8A4CGv&K7)vQCU^%DiFTl5zX5>CeT0waw3sWl3OK-l|wuq->bKT;R*ls3iwdli;36emF0$!&J;xDa%e7I)SlrkT6=nWTeP?a92)=Gv__d+}F%!'
        'Gw+xl=-KP057N@<S_<Hmk}-@yhEl-or0IZ#8^?9Wq^ASGZ7|Kh*>7bkg)1EFPxyQ;5j`9e{b74D1sW1v6v;%ZJ+8FL9j7sNqpmClduh(u-y!?kmtz6@1M=1-7KZsrFt1`SSh_B|as=K7%#^h|iF7;Y'
        'UxsGlIF;6aTXxyCKf-N0H1VW~LNlYV9Wh%|Erm@~u6hmSJz{T<n>~5Q{smu3&t#nn``63}uh>J6M84!Gi6khA+;JZ-=K2M{j=@>|!kF8J*qUSLL%ZpPjd;z)2O63JCzbd;gwgBA$o2?6y=I^3kUP83'
        '*9dwcI$;i?<Xs%waRbu*0i6+Tg&eW%?nj*osq1{e9`tdoXyYZ8H`m6x-Xn|aL{3RO#~!dfAG7`=Wo2ptvYcc);7S!nbTn<>bG6X7GToltNqZpKPsq7fMdr?0o82DJ)KgN@0Xd1AH(Y%Y{c<dSiA?_!'
        'Xz}HI_8>zi&bT%n6tyM%t(i(|kFMnNVMW=4KJeOW`H!>4%Se6Qe9=5+PDqr~1^h>G4*nAU+}c;{_d$XV1!9+dxT`m-_QyPZhBX)vTLEt`bqshqXK_zSq;NrG)A1}o7Cw%zsR3)B)#8L`%rqjAFl#UC'
        'iK|7@PK$Wb0U5PM`BHGcE$p?EZILqkTtYmxW9`G+X-Sp-az9!6hOC@8xpCF(@*UVJ(jGsD2V*%wWZ=%kGPdS9j`R5L0Gf{Hv8-+a6VGa0i${VLh{^t(jT8GbB7~^egBWD)g0+2V-x~2Oi?tDvT#r!{'
        '2Qj)X+d}y5fVXnkA4r`3yo-m84PDFow2W%ZMwAI?W<Y8@Eiun~w#1X{JaRqHcr+M)E<k_J(2d<f*TDM)jK?KG%8N`V=8pfbp}p+!jub1~1(1pa<SmKF>6{;nxw3TtbcEwZj;lN`I$Io4WIs~bQGYOo'
        'xG@_?xL0}SsAy*rBX?BvBxe1=sMxn-Vn=($7a|@&#F)s82;}$Z9Bs^M?PQKMJa3-k^PL%qU+B4ha=n0C!F39m*=4L#<oDX1hTkZ^P)xnKt51v6ZemeuPi6aUo}n&K-DB5jgxt8QE33G6ky=a6HdkK!'
        '^#d23;QGM=wAjDc`eWw^sba0{RmBx6NYP&8o}k0{JwjddEOpZ`b&`Yh4vo+hB~?h3(YUHql{BT6tK~GUs#Fcls5(_g@2e)&M3+^IYN0Fq1cQvaNv%~%twSnNHzO@ko7HwziuOK-_A052Uq7UB{=zAL'
        '{~KIX^T+q71kzVatyG6pLiI?kw36Cz<!X6ixQ5o@?)9`0HElu)%YQQr(N@}q{9SZ6tnxkdA>4N_(nh+E?niz*eHhn#gg%ZsKY>(E4<NPCC+Slt`80hNEk8(~NB$w&MK$yV`Vwl}O^<@RuOLO}tMoOh'
        'l4oKo=^OM-*y+dlO)HGpUd-2?LTaW1^bGp;EBZC&JiozchA^5(u>URn4t@GP{Q-9!MQWr!(sRfkqvN>p6(mJb`a8y;n@&*!^&mCUX`}|~rGA|KH@!_26i2G1|Ii@vLzJXdbRIZ;P;e>(P9vB_UO-w)'
        'qeyqt7}8xdj&ui2Al*(Ek+#w#(iTb~-3Dx@sD(eTLUq8Xl$ul-kggM?*9p?M0O=~)rm9sntyVQa{Z2uBv!K2~P~QO5+h~ni4eW1X>}fq?Pn#Hfx>cUrtyNppc3>W&&&dC&E)(pPU|)jq=f65<y!m_3'
        'tK~V`I(`QMoGL-L0e!g__uYrYUk|(=J!f1MaOHP89srvBDxQa^3LqL0L@NS_)(E1@1<`sS`Yj;wZ6rl|=t=O%h^`PsLqPOdlpjW_6+~+VQ3XVw1J{gVDZNM<SN;vDlwL+sf@?@{Eu{`<RfztHq=4~h'
        'ND|{(F1UsT*AED;VZn8!;My9%wNY@rU2xqZxNa6)ZxLKK39gNT>z#t@M#1$q!L?d&T_w0yt8&HvPBE;))F$Yz7j)MOx*G)DTUEWPr#l4QHL6)P15w6!jcQe`$TQN-f^>@@y;_i7CrIBcNN*LSE4?SI'
        '7+qzb$X1{a+kn}}fYpPvlODmD3iM+#<LReTJ77yoR0FlDM$iu6r&KkpxIzyjvgfZ)P8uH7NfX7nPC0fcRNBBTl|E8Bj&W>Wj2K8(ql2p^C(>(Qh3mEJJHgp=$9!fM=6%l}1m{zMCoi2D&nOB$ce$3?'
        'ZhHO6dlHbj0><lUc7~A@&pT0gwZj~6XKwb0*IJGgUL(njv;vXd)y&PpMN3ESbCRCIt2eXGXoK_FRGw9pvvWOfoY%~6YWDTpLUNCmx&!lIXSP{KW~oR(VqVcur7y=tu7M%4n=)52=BP97+{YZs`{b_6'
        'kI|=PB`<DUtu4GtkZ+B|dopRGv*YO}QEB;r=FRaOs<@ca@0(NPTE#^>+vXYml&qK!+c<BTL~<mNT&4K;D)9i-63NwwPp=hwUk6LyM)hLd8^pRdigj<|7>@YMNh9=8ewPlOvkty20`Ii~zO*DSYy7@W'
        '$i8{QTe<9)%GfWVYFk>9qmf~r3yaUF@b!9GPVHqrH}&u_tAvvh#0oY14g7-KED>HRd~IBYo}_0!D+98*RHzhfd9(E8a;7?`_9pvo(t1RyA$d0`BJU$L`0pbHw*Lct@$85',
    'mono':
        'c-pOf33yw@weZZn(v@V(i+0=cB3YJXOY$aJk}b=&yvU2Z$&TXKj+5Aq6DNV}B%~pvDG(Y0O(;;h(Uu1^uPiNcSPHy89$g4&%cC2m6llw%E#>dmpO^Nfw6sM2&&<8LlDvfQzTe4MqnR^v&zw1P=A1KU'
        't`SBEso<9c<@a=jySWK&FG6?4ptQRuI=rUq;J^X+eh+*%^{iRj@zg(_x(MID1>YURYiix&dpT%~KL_8ZH}9O;^WtynKaG%V3L&;;^TBIOrmv~*La1;L)IYFw&-~8WTK3}zW!;8Qu5x~6KPk_L{s!Pv'
        'K7aMcw%-5j^*azMei5N-KG?QpX3qYJ#@|E##Zd3t1_g_cOI+}s;8(G2=QW4^JiDU_zW*H|>D<-3H_vQ3eVr4bA}vD9Q#)r4?U8O$6Z{Sl{CCal+~WOe_X&hPeIDv(_w3$(&Ei*(2cGXD^?UYh*&})W'
        'b2@|y$ar2sgf{r?t!3LE!JG1ee?@uhJ5YjtKmO1<^7)6*+}GdtB@QyDB<1jxLk!}7pdI^v6TgIKjKA-@^eyHT-!Aoo*AW=J9`JUcZ72&`et_>lpMn;hxk|)Bt%MoJw<9T(oMgtKNk9LIHzGG~g;I<Z'
        'd|$^9`Xr%#vhT6c&H?lsGL@@&93&xp5{mC6b&Q%hM@EV`d=a^!zoIKlS&$|n*;YxDLedIp@(R-2Dt!foKFDYE3R0zzf<l^Gl1d?wv39SLY*&!7((tye(1&Y<RJkMtKSC-^OYRl=axY1~D@<x(46D(i'
        'QlNbj-?l4A-K&g&(7pl^bA|J`D=j5yy;8pfx7aEva0MwV?V0Ws_;NM;mePFkBP4g)+931Luq2HxNjC^d0jXJNA5438W!m?p<w_wHKzb0;8Ax9d`a?o`7t#gc^If5BGT$L2l7B93>{kovkTADeq3&KG'
        'CFkz8CFwm#e@vs}<B+}z=^tq{N!F3MDTZ_kq#u!hQpmSMG7D>}Mi^s@06!t{AIbL$sRz=qKzD-A2BF^)NGjn|22$`rDyR{9LrAc%p?lNPk0G6cbOzETNN+=W8q&*<?uMilKBJIeKSOswBDg(>&cnYm'
        '6qf7=EQMw1!?Z}k7Qv?rWUvG&Q7vjhN6{l#gPph@`*ADo#e?`L`yl%*lh#ydDlwItZ00-5)r*T%Zr7mz;Pwry$2GVCH{o_1!BK$zH<QLxU@E52w+qn!hF18w6hi3D5B`gJ^Mg14@aC@&`b{a|MRvbl'
        '81FmyEPeyOh2Oz{VGzRs`qQbFbQgjSumqRkZ0y3#xE!0X8gS3TwHV=Cw1|}$V+MP%2e9L?8TwYD9Hc=8z}<{&s0z7J1M;C}6hs|p01csGv<8i%DKroJ;0|;Z+6`mN!3G$c3U<l;K%I}H<LDNk?w#m!'
        '=!@t9^shkSZ=grf6X-wCx6yadIrJjn{yNOzuhDPNZ?P6vVjcFQ1eRh4t_I51;3`~!$FLRs0T<&&Y{L`Sj(zAK=%08T2e1Xp@g#a5#$ST|hTcPe$1=K`OJHY~!akb~I!XyDKt;%iYGB890>$(wgt}2D'
        '>Ov6|#`UNV&7civ6YRrRqe1jTbO>F84x%IIT67({9^HUWqm#fTpMu%@68bXw3Oa!v0}go-eG~mVdJ4PIx6segPtebRyWWJ|`z_$mj{(mdKyq{#<-#VfLN_8cx(Vf>PXHI)jC8Q;m!jKIG4N;^`ZOv;'
        'w;~Jr3@S%=AuIYUssP@sL|;I5^m$Z|?gvi$7vP@zP&K*-G@diai@t{Z=po?0M^Gbr82IYzs0GDQ8#;?x(E@5mj{{Hq8|p#Npnmi$aQS!9D0&`^pzom=dI7CNKR{#X`)Doj`g-&uG>Kk96X-wDR`eR$'
        'jDCSOqMxEI=$B{~^r$)XD%y^Ig?6I<Lc7o&^gFZ<R?}Yed-O-3ej5(r7NXO{k;@cEYsbSACR6`YD0iek&aIgok2e_Ol@rrjO()lm#~JI)({don=FOH_quCrs6LHjO={gIX);Zl#9mlS?X?kmQoN-yq'
        '7ISr+b(!WKW3@We(HYltnx>~a78q@3$AXpZj5D3FL#DXW0-4U4xws^H=q$r9&`sRDrPxeL&*tiIN3jXAmX5O;tbsa997V^sOq|tYhCWc@inGqRu5+9`FRt(G6ab8-IaB<(Xk22OJX?u#I>Vd8aV|V='
        'j<eQ@(e>j1Y&<z`ibtbR6awgYBgr*ROqdpUXuzlviiB^bcpa&)BaqKU$4x+ulQX7xR&;zCN=&3Ki{yMH=bJW8PfSc0fm(58=jJ#X9gm}a0&Irw#{PII$(8ocJe7|&6NsmzXm(;^Ze}8mof8wn2qsK('
        'Fdj?CM0H&1G64n>>kN!Z))^g-%PbvnxupYU0Gdo!$2m%FpoD2|K{nfAB9&ygMjn0gJ1(6LZ;neHW~l5moiv?<XD!r8tw5oX@#&~>W^`iQGGU%D#Y1bxq0UI?BA`+om$~AKPUl%zl$7dn_-g5}0J~T^'
        'X5!53);Qh_h{R=%>bSyXBG~4_uq0^KM0$varY8u<bQi@o%XL<fi#o#{4ztKO*{)1RQu4iEC!o*?L!UN<Pg-Wkq*7udBbku6$p}a$v4p9$%yjXO$XTU%yaHMwV`^yWjdERdK#%2s2@r;-7%k=r2QYD-'
        'Yk^_H@wu6<>Uh2jKuxB2UT1`K02!E}cs}_y3g7bSe5s(Ld`c7(&|ot>Ij-uQHl3U{#Z^GI>bTm~9~)ng%ymsv#B;V-4pqlBuKtnn{xy7|(G2ApTCR01Aa&>3@ddTIGmd9E;wmRua==<03wh*MKKzPf'
        'J<J7bjgBu6^1*mJPQnbsWAhzm3p7jSjeI?60xOx6Ou$Hb0RJ8+&77=Nrf>lvjRok{8Aq*WVY{KTrE`JEV#2ZUxZ2WT3deJS{c<e8avi4WZx$3_5T6><(a}LDpoKa-v!Inb<F`7E<v=byj8W&TjvHJH'
        'n0yuhy~$^xYk?)7MXm)2`82u~q~x>MwZM_j64!!^e3rTv<m9u=wV)uMPM0M~|2Q`dl(v{^;&=mDE!A;XTBTmB+{;&1r&Zd-%6)vL$%W#1&Q-?=gL;A=Dj8?`_{=aq6W~=2<0GFI7$5npfbo$}D~ykP'
        '+F*R-(+=Y!pOr8^@>vDrBcBc!ANj0tnSzvIYhCczf@u>7Jv`k>rxX@p4dK~3SG?94uZ8tk4@;rPw90H+W*RL-uwNF!NJj5YPVqu67bYARuXij+u`WCgLXnKplSZD^U>aN|FU8yoz40*N<<Ep=yCN>6'
        '9O)mYdQexZrE#GF>&RGrKo1ze%J{=#nQ5$!`&~7LV0FCl!$5(tHv@PROcBysO*N(-A`*bKeJ4-$Sb9K)jKjtUQWtilMvQe@pl|?Wmp*O)FbRlLD+OCnqK<fWr*q568jHykJPCa^XM&k(`2OOYr6UP#'
        'icb@n5*itQOk$FnjE_ld(xQnDB5AWgXj^CtOZRk~>s-2Ar-`)VcO^;Z^c*lHY^qQ#>6|e_ews+SrEO*aHIV<7ZkS^WJfWNHSXrI)DbU{v53%qvl>;FHlOY9$lP>EOdL&3#2@)*)79?rvS-=RvBrQx('
        'Dzyo;umpijEn-zXi`I8rddNe`EVhayB!l589Y?Y88dDH9bb`H5Xd-wCQxWH^@U1Uhci|^-C2kjH%R*SbEe(^-<aA9F1!w7ylT#c5`B6it*c~@?jz^8Kr<#HjH4AlE3+uK$qjuC7&8Y2IvF+trbh_dJ'
        '=j9&Q<%%~uPXca)$6!#ag2IH>#Ot6%m=2lnr;Vrl3@B(F{Ll%5T44Fqz{=zM?{+O@!CsSW@)23O=l>TMlQ9uF7PNq<O5+#vgn(xc2;hJ-NtIss*6cJ}1iA>L5lPSoB+&889<&iy;hLJb4_0|(mGXY*'
        '4r?`WKja5o@h12fBvcFoxlP@$@g}J?<RT0mAB60%>nuXukcmPDlgx<gET$!+kf9}O2uu%TVg!a{))E+!86z+xv(EJx$ihy@jYAI8+=S~f%$H3<jxSqJ;4sNe5jdLLK;UR@BY~s2P2`zj$V`)GlFSTw'
        'Cdtf_XOhfj0@DkbIRZm6TL=uvY$Y%xGf(mAg4{NW7s+j>c#+%=iWkXUMe!oJt0`V2x0B*Ua=R#AB)1!A926&T5B(MoL3S^nZHMeWLUj7A1HSEty;gv^hR+h10~7`eFbAP=i`eV6^c!t)h|iK1ALFwG'
        '{4n$*09?ms3BVCPO8~A1*jBN>qx2gE|2Ur|;K%qZ0sjQF6aa4EvjpHqK1%>@0@yaOzvJ{91;3fk67Wy*Spt3nS_%NS@L2+IlFt%=TU}?fsb(AJjAtbb8wR5Z#Nb4SGcMl}XDgzIlACok0t4{;D5#V8'
        '6zp}p*xa*#WF1c;)K+VjA_w^rQVvMEBn@(#tUxBs5{jZsFB9adrDalDr0jTB6H<k8LW<|O5Sa7XP^Rj57R>kLKT`HIanp1yRNxaMu&z&xlkam~3zg*iQ*y)?Akd5#?4;-!`7wkgp%a^9$qMolQVucQ'
        'jE}377D=VKj;HYA@wntuu#tB?CY|F@R~PzdKjZK(ilW44&!`bv+`+uEc!4Qhytudn74ZL<SD16jx@0b+U9$EZv^*!Y?SOwl6vU>*d$4`+uH<*-9PVUZ!p-Dt2W<C)=#%Jk=s~dme+c&cJLr8phM#8Y'
        'n098A*}&{#KF)lXd71egbCLD2J?uEUojuIn%HG3%oqd|UC^;tiwB$a?*Co$N-j`-cjnXmcy!4Rt7U>tH4@<u#Jum$wSHM+qbKGw3i`*mJH@WX{Ka=TY5!rg#)v{}4CuBdBSIb-F!}4kQUinG+7v*Q<'
        '-&Bk#zNGkL*3PVRS-;47C+mN*Z^*tg`+@97v!Bbpko`}kQfW|*Dd&}kl(#6qpnO>QJ>}1pZz}(s!{pTG9LTvj=Q}y?<;rpka;tK;=3bk7BKPxo6M1uayYmj`9nZTx?~8f=ns+wu-}5)*|3YO}xm12t'
        'hiXtYuKKC^di81b1x=eKs+rO3)7+@JOY>FDlbUndJnh5UC$-<!zNr0$u2fg2Yu63vZq%L9eO~u~?or({y6@{=*8N7GrPt|4^&9k`*FU6xQvYrJPYmsb&l?^vJZgBx@O(i-!NG!06x>$u*@F8Do+)^~'
        ';O7Nz77iDlE#iu{7Ja?wsiN-|y=1I5HX1vPL&gc?%f%(d*A~B8{M(X1Nw_3hvc6<%$=;G%O71GTx8&iHCrf@`T2<Omx~ues(w~<8s`Q;QYgt`cb6I!U!)0%qyr%u8-<r$Kr^}t?d&~ciWxwT-iq4Av'
        'wB}i@)@JL7^;+w*HnVLF{ddszxb2+nRogpur~QEaV&$RAn=2o!e5-1{>JwF;tvXxvpH=TTWDd7u!tsbB;WRtDowqsfcfR8Mz4L<0=IU|ncb%>-tUg=)*P1WaT5BJ!y;zr1*HrhNdSCs+ZlC+p?x)>9'
        'cmLVb?AhwM&hu%{uNndk>l<!p_^J0cZ`}K9@1oD)i}|kcea82M??=9iex1M9f2;q4#^T0n8-LPN)3mMWMAO%ro@#of=`R5$P#LHTj0AQC4hD`Q2Duk^;P0>|Sdud22-%7El|k%0VlZabA%?-5B*Z~E'
        'jF60zN&t*iNjZbl08?%?tITeEd*VLqO1ykG`{V}^H#<r^xJB@*71ojrWufl=cx`k%q(c(uQo?K_$C86m7P|N2A>&Hr0X#Gj%0(zk0UgLxDix<Fbb2%%jm2(}X;@FutJl0b75IDL$+`2)xl4f`{D3)>'
        'IJ3COKb1Yn*yu^240pnsd>qLa7#x2*?sbX~r$vY!c<ALJ!cevn#C0M>DA@;-36a91WAW7$``9T$M3z5gv4)uj=|drq3=a{1yV&v(v1RWnPd_C>^kt3_W+w|Ex?pzlz`#Gm&rTH-vvLNeU5+@3oSV;9'
        'z(k-;bW)H+BHffFW292Q6lUxSVFOZ_#e)2Ngz`1{8np@@m#5-?l!_9VPqWUV^U!4W(s@;7y@jKX+<WiiiT6I+_PwjFXU@fbKl+Cl%<qB3gLoaV-Xvh|0?c!%cYN~`ax7)=06&CMKuaoNr1OYnQ^?>='
        '92Pk3asZU&K<b-HiwX=nRUSMc$1GDAoF0|Ot=DNenV$T%upYP1+hDU;RLRWb`2*K>H}}Vm?Y;G2q^m1(@V3Fefyiylxowkyk?gFA@YD``XTa+VTzV_$YYLGA6dUX-F6I?vM4#!8mjUWl#IV5m(qn)h'
        'E0r7t1n~^0Run-rL&61G(2$WIr)4QHh6Rh+?HQmS4i!Q}u={E-DlE`z^K+Hi3K=qDqfDW9O3Q6FZ-dVVBR9xwHcL6D)9PWoegnthnzaX8S`Mz=c$0ogwWe|H#KhXxvAp$~oAW2n?Aw24{dK#z!J)fP'
        '-tw8TwbBE}3CGgW($$b7tV$Q<M=bI>4{=(A=!S_}3Q<8Q#zP<u53*>5c3~LgN<CjELbPW>z;g&kxq+jyU@i3W1lFhVhamoV23n~iDXTQ9oNVYsVU{MDhVTn#v5S22wW(YB`)`>V9o)8m|F%Kq+?ucK'
        '+xO+s*e5^v$y)$ZiU%EwMxen`$)x2m6(Bgg=7fx|mt8?UjC)duWynV3sRhGI$U4qky&M)6`sD!V>V|PcciD7J%M?Z!w^^6`H;LnkGk7R*7S9UnSQw?6y%lgY2)qzPPw?~c1V0KM;&u_D8>v48B8*fk'
        'LL3nxLdiau)gane=_7?{$KoGXgxDoQM3(mfGQ5G#h(VCyaT@6|2Q7<XCKPCppNYcdgqC87#4mwKSfwr?0s520pg;;0-6D%p<X6q%rxIVr(L|g%H+o?-@lsOiI6&%{(b*@;utZAaCJ{cc3RsS1xMPR|'
        'S;0~9n3O&;nV%Oy@(dAFB{oS)m1NUp4K52CNWt>r$beC4NwKl0kjUU1C5R+5HY+kk(h`|u@p@DiI|wF6|ADTygKOHibmdK|hTGPx->`OIf_>;8QKoQB{+h2I2H_N#@8mjSL^>Uq8clqDwxLy!5e~ZY'
        '%)Cw@?8TW<Bpo8Wm{<mpPiV_SfP5NQL}I(^#CGkO?SLRbffKS*vIipxizV|6CNs@R8J6|4RQ4>d2(T-zL0|(&7Wf?;!wq9&i5Ho3iSJ|or2uYDJTFL!F3OiSDk-Aq5>fzGPc2>|XaNMpi;mcqp#`Nd'
        'j{=08VlHgI1uQwo-UNctHz)xd)8xp?RVzynGMiq|3{)OnbYTHMwXhIlN@KB0Z^Z~+^r>_&smjpsQZvCroE9O%%Vv{@xK4yf>Tj4?4WfOOK2mrjHN2$|J4J}d@;*R1IOr@?3DV&VN{#W9*fOcVrD$Kd'
        'cmXG<{uX``6dEk5Kq^XNA}D6q<oa7uM%Gy<2P3-Q=ixkwu(<4gJuD|LFpiePn(l4QOpJ|0J~MVSKe)SJJ{EfjznZ8#cmnW)r!!NO!frwSKCl8;*HPYR4=J(~9EdNJL@^gr{*|x{!}uA%FTEhZ0CGy6'
        'CDdw_l&JlH5%yqgVP!gCXUC4jU$Jh-@4!$`+=J&5=M(#I|Au!d&%zq4qx5Xx*WiV8St~`&NgC083>b2n#R3jX$|xGyP$orEl}e&0;1`u{Zj9_@mrjwLjP^@8z{hjq;-{9(ukd6Z0`TeDMX;O$EYnK|'
        'bfmO29Trw(?6&_FR^)#ZlEOHE){G6tp+wPdW^<SY-9w<L9<~FFuml|gEgXb4nPoqj`IRaHNZ2-%NU2h*)MVSRvLGxx8V!*dEar}m-Eip84P!^6jP%mOK;~@x*GmCr?WKPL7Ttmlp+K!q%3;Pn;<S>z'
        'N}N^=5mKzG`|t;2hd%(aev#P%&)IV6i$D+h97^5bD(jqwI4weSXRZ<g0hCr#ng)4F)78bdJ0-STzPh>>chE7a(O4*3#WE6<3*=^mfg1R6(d~H<c1kMNn#qXMY69ssJiXOOZMLX|ZJLf9tO?k=++MFh'
        'gpu(4e5fKx2~Yb_EFdT3AoeubN!+k^XM-kj6~Ap8Qrol?coxk_GPY=4a=Xo}T&Y~J1ag!Zv{<Df#~_oUY@E&Uk^y#I-U71oiY(oDvFqrG6Gur}GcmDdbaFEPxwDUb``eG5eJ*zAt+(BE*KN1nDeQl4'
        'I*T2v*yB9JX%S+%war6ZCqgW@wwFF-xwXwhoZuml9oFhw=q$x&7dngb3FKLTTwwW6vBgfY&&bMn(H*~oa@Sgf#CE5|b}QK405JqJS%50gFG5)gtYGw5CT9d?%!4FI%1J;wQYey2n7~Sq<2czSs$ykh'
        'xg5=8Wz2Xz%&daNitS<-AKLIr+62<t@SIXsREWV)F03f3&}qT2&(F)vQD$cW*A(CaC2)-)$u$PAC(Xv^GFa&4neE$WDgye%*Y3F|p7@78P!V#wLy+>Hef;s~OeNLSW^k310Y`o6&O1MK>z#tNW)rNn'
        ';iT@&BFwOOo~V*Z{a6q}tJG0>lqcG3SrulEm+_R(!M0Bs_pk0geth>0hhoua>=1Kq|JJSh6Mw?n!lCvq0h>B1lQn3H$EJkLI_TDtdDuL_0%zvwQ$b+!YTRY&sWzw01z`cIuO?SRM0AB&CFiB3E{U8@'
        'Lwpb3hRLy;u04MI+MD3#KIYu9y<6t5`3(L`;%}e4fy#?psJzHWCUjpYOOK^2tZr$N%PPR4AZ~$U0Lt7<oFF`_$v`bbvzhLO@=RD>3*DXx`Jq69cCS)lq%x^Y#YH+8C@@Su&X+F{Gcp5c^LDq#?lCNv'
        'H~l^Cu_}!gB<xt-c)H-Z@lopyJJ{IW*SDSH#Sf91MAqwJel(~UO*|pTj3l{T6$ws9m<6f87@X*lT&<Ft`uPYI7wNUor^ZrfmhqF5^bi>UcbhGpfx2Jab3<RPr$MS7Q%QW`yKaaK4MlEX&h6dYHj$SV'
        'Y<ltAZfD{xysxvRwL{pQ^i-A&3lg(<iQM5KPKyxTi+@=P0sEew?t8=hz9%92gG=x^Ri}JTz=l!@2D^-bMR61c%g(^^r@oElKBpzXEOjew&j9^!DADI+DlIk^=oK=l1Xbf|S%wZu2xqg`Fw4z7y`hvL'
        'P8IC$zowg;%-+x+87^D9CbGV&X-8k*wifxMVz9Sks3g+4Zoay8SAOfxUT%1-siC~yY0!E4yutOJ=B@2q`<gb7*=g1k1V@`2*VPfZ?Gk-dYXrJiEzu@iqOWO<K=;LE5J?}^8s0~B5v|ZJyvzoy6r_j@'
        'werMP6B7?_qAOC86dX$nsk9(E74IP@I+a<loG|_+BmX6{53HtBL|^Co2Moq3UTf%1MN27O<E!XTl`x+4b}$~I+rxN>KCMFS0=6twE>VV-v9yp{9eEh#=48oX&Q%x?=9fKDgy^L6mWON4v9aO){^7A>'
        '`KJ!!mlE#rsi|@DdH58s<6jW8?x|JuLLTC@2+^}_TuULATZlZwbt1%a3vnqP%k4iN;sg(|g3f^jor4i|4!*@svCqf~c-072!W5m6p~@6Z9ueF1u7d3;5n{Q{OYDyT%qoWhPk;p^s`WX%PAeKpY2QU7'
        'i9?*4H<DOlM6efMnL2xR>XoEMpVm8XyRe|Qina^UMiFL@@m>uuX4BjqODibLi?)lPOVekP$68qS>Y>Tj-l^W!$)OusTjBYiWeP9-f!Tg3fPbEF3RYHt&iuAjyc$U>i?>{568yijT-DUX(eU)p0A}v*'
        'JvVpfowLt<Z|<|7#ar-9;<vaY@nx`J&57TjG#MaA!EeG-*^f2@awJ!)$qblP{3BJEd2RN-`(|Io<@kZb<9Hx3mH2gP)f2wGYL)eqk_%U@vO0K(>qLkpt0Rqy3N-X2htsS?JrZRYhz53(DBV`75G5Q~'
        'jbN!#l6tWjL>xBj-1xS{&G@y%HTbSErZ_fs>37sWM4wE@w|kZG@erp)h~;vRhqz9JSmONwy~4M65yn@FET{(ktv{|M(^Q!!2fj8L8L+MfVAnK2VZKlZ+LsZuFLuC~StNm?i3z@gLgIaxfx)*8%7||d'
        '<R-^Z!6|fBkpe)eYF=eahb442XTVBk5HVJHNMRc`t^^avgdx!x25SXI6*bnH(&C~5unx131zY62j!$$pzn`jTGCSR?b;Kv@(Q%e?o88W<`(7DGw(hsx(VCHUXIq;5t;&hKy_3^B^7G5{iya;X)@`aE'
        '8M)8r@F*+Von8H^ims0O8d?8_{afBp=SG-vo77$x8SSVsWmTE2Rb-ZV`jee@Kb3=>MXA!)#nPS&E0u=-J5~CESQ@&pQokMNQ>9Ofr4gZr8m5;i6-tTs?t3T&{dW<%H?8N_#L~VC<c^aXO1puN?7&A&'
        '=<bkS4O5bv!^nt@AoEyFWuR0`VC~qb3MK>fN+y|?6KCoS5ddw2*$ReESe7vTp_-MTPznZ&IfWwC0F1f1T8wI&>YA#ZRh1RxCC0)6oko?Ht$;nto-*cA^XzdO_^Gz&lV^gKa+qw5hpK68YR>QQ_YHK6'
        'nJwkTT&(Emh}AVbIQG7z+FD}HTC3^l-0aBjy!Bt$O0%`{iCSB@s=Qp;7j0XoP)57GRovG)J8wL0ADyVGlZ{8V)_ZX{8V)C(7#YaVmO0IpcB0=;0{!Z!r=}ErhWMlSLk%sp!>A1_=(Mn=Fga+zOP5I|'
        '5UdEl0GYN-mcaxvVaO`cf=&zTqf}d}%%V{eYOEFv8@r77vUydOD6biAltKTPfgOlxVvXHf{r;`}or8nzeQQRQb<SbtT*B<_I<j`{k*?^D^;6roPp#iUy;B!K2Pj2G)EsJD<=D7wF#VMGBcJdFBD;dY'
        'U6F|c`QyqSPv4p~eV%^hc>c$fUDwBAN5Y#XIB(PTsj2P3AUD2)`qU^+WZit6UyuG&>FZ)?cMe}#LGTw#2k}a<VP&fH1+lbUNoKur@gntp^Ru3xz0#};WZ>tCU1ipjw1Pco)mcx$Tz1xp2Lz~_nst%7'
        '!s%4TtY_27?rwy6A7Bk*?%vVSNc-TRlAmp_IdLg4?5s=8I*YVGi6IzsKGK3k|86Kd7jrOb1(xD|e&}`?5d{qFoCI_FMZi4^a~u#sE)s!A6X&YnlpK5;;apCjTP2do1Q>X(*mec@%YX(lLCF?Vrq>a_'
        'Kyi`Iq&KOwDy>E>xRdg6e)bY~5+$a_?~&m&g8p`9*RB~)m{PO*Txrag_;D~2Y4vr5m3M#q*k>p~qt1H#aw3s9lB6oNa4rhxV8`iBKa6g`Sx5mo`BONH`rR4Oor#S3De#&DwT7CrF;QL%3k-UVn)to4'
        'aAZY?s;LYkTSb|}<N&rP#iiU5wg9nU_fvz{;5YEGB^fMI)3-Ai+}T&zRibwuDj4wgX<KKlw-)SlJ8#<6H!{)(N!fbMaCCobk-ppI2pJ2x2xlv)582uto&Wf4(G431C#Tk~oq`dx!3YXLVi;fyfskJZ'
        '+9e(!E)JG=air!wO=OULK%JkP1K1m|VTs59;cpg&KWnD)1H1coHaB0@7v2#}9F>lQ8#;3)bqD?%+qj|TmSI73v>%x$Tsu}@DeGB}!-Kv3Fb6z#FT)(%LQg(As}uYTEGC4rNFL&sB1AX)VGv<vWr*iR'
        'h!EcgvpPikDt)9d?Rb4<h;NDzkrn#rCUYS|42=}<zMBH!>_IqR(V%rnf1>D+l~M-)i8*NkQN(e6j`|Z<tq*X#my@`vR2s8IrIIU(o#c4cLza_AM_7$GXH_qsI@Q<z&_iYBH{ZnPBjr8)5xcoOl4#`l'
        'e<NU2O8NhrPZnk~oGdAAE5SZvK*Knuz#L*R$8LvZFPR|+AZ@(qPgZ#|6(A0PcP)pPN}C30BebkdsA@Sl1C<QglG#i~WU(=|;EY8EU0#lyldxprWeK~m;9Bw$Z6!lGYl+I@_azrz)!IX<ab-(O@1Q2u'
        '(7C-iFyGNQp^jd+r)v~5v2gd`@O`mv&gu*V#vJaBYx)QFcQm+S3H65UICs<N=q8eQtDMk{>}YrL+Gt{>((om*l+}r){b{f-h^6h9lINLny8A_mrOqZzD+7OoDQW;<F$)&siZy|>bE$HTC3!BT;?;PS'
        'Mb$v)p_+^7V!pBUvE89T&_~{{uh}z^co?^Qb|{kg9>KAK#|Cix94|o^Pf-bqlM)nQ81Y2@bAm-VyTVy{9UbXC{76fX5MfZqsKNZ}OAb+pB50yVnUYOnjLeEPD@Mrh;RPhP;O9TYW#5e8qrm485r<bq'
        '96EcESo*qH8ZJRA;2SDMEA-IuUaItIu{6T>0M^5(*n^FZnAi|6p;VjK#5R4j|6Pka@KdzSS9vOJB2?l_)hGv9L**$lkSJbiMK`lUkk3I%5CO!529_tzHbMj~XW8{NyZui%)Em7!QeKC@6S?$m-=Od;'
        '#z4o-KPyb1Mb0}M)H~9bJl7XJIqKvQdQ+N*WNG25=le2^#V*rL#xS$zC$De)#x`KKT3qs9i68xa*GWVpsq%$biGSsN+6t5wJ(IhPLwu`ph;Jnh$wj$pvqj_(;<yJg>3~gwKd&%d|B1VRQQkFGMD9uy'
        'M8xPA;$?VH@G|I^dg{dU{0FIZ*hM10gcyZXIgBG0Ero_%VMHtEdy}Voh)Yp9`WUftSV>X>>p7~DG8ooa)1X`?WqE%}@{og+5)eE?A^_UbAXcp;UKe`G0Z%KpXe^ovi%LPlbyXe%5e^1JN<>hZnaWfS'
        'GPz#cuomYuJ3@h2si~|gR$?xzV$?&9y3JgD<M`IZy*Sp>)Y_H!299+F$tRh|7>rK><I|$6MVUs1r=dCtad<VQ<XKAGHLWV{npP5b{8Vd^)}j^Vok7rNQiF&MGP(`^mJvrR5Nuh?s5kk%zV(en=tTwx'
        'BZ=>l`Qq^<EB#SkRyb0nuZyMKbjD*a;}W{#KbjVWz{9>KmiE!Oz!<DLLWg2>0_Y$Wr@5G#b37erP*q0Y0Z$MUKWyPBuWbdm6+tp175I3pVpME3+bqdwGLc3?zye5*rL>B6kE|&z&mh<X?L!f384e3n'
        'gIyp1+EFQtE)Q(i>X0LChSC*hRX#=rUA|Fe<l~dLrK;yr6WYaV%EE6!H3oGPEGe+3V%K*?iLFW!(4EJD%-j=cGsl;{E|!KDQ>8D6r6Gh?=%M4)RO!n?sSS6&l_0w8t^`tx`riU8WJLI<#a<%96aNCG'
        'CcYHfj{?=GcF3f+dQEKAN8gl_1*OA4*D~Zpb!a3sBnOdHV$ic7atDwcu@X5uufW72;}?21#}Iy!3O*pS38T82YM0$=a+;mSLM<3JN@9MM;j;A8d|}~d_<d|kOk2MPGLH^SObiUW^zF{*nlyipvqPtE'
        'wc8vHo7Lg?&wt74>7v%zu&wIECv1YF$7#1ah51^)<FB8A@ke1z5ML{?_P0H$%JlINzZSnNh;2^2nIU?X-po=Xp7MK!Hy{&cBBa%7kYK|TRS3AAoVOcNT(9Masq?3eGCG6{*7}CG)YWYnZdj|kJ3Krb'
        '4v$3dX1=zz);)BzukYxP%l5`=+cs?2wt04DP8<c%+R9N|C@2hr-yJW5A3?6TNK>vY&qPkQ965Sw3h2>u(&(6ev}tg*u5Na)DOzy5zq7Qo)9>plE9<(Oo%+CD&Ex2_z5ZI`dbf9dQ(%2V{rV>UE)eK*'
        'Jhf+@%xBW5T?~jO9g6(60Z504qCvHF6Rc-SY{93z3<PWut%j$x#%9TvfdH0TmZ;-?51U42Mjq3xZQ#l5TU&sK{@5KI2?Me3e#7SChv2SVn{dy~%x)&M7BrM%(1z4#><Jl0qIOa!p%JJA`zC5AahpUF'
        'YLz<Ce1hII=5m!_K2Ze{xFcmhO`bgYW3F)P&Z`5hUnBbD{QN+;{k@0~A<p~7zQaqK5hRwrE|zxNlNt_SE|w1b7uA7bZIk(MQg7eN2lj1)>F4Vhm6Z?+h@P!Gv2)e4^~|I7<jJ}(Jl7-{m-n<ax9fv}'
        '!F3heW;!Ms<l~BVU!XDAJ33k6-=wS?al>w2USTNJW#v}2I>YO02WvQouco}RT$xi9bk%lN@LDdxo{aw-KYmxL^mVbco8e0<$VkP~!S_~z4dbL`P{I5d*<qi|#;h3CQHCT4Ru;7@(TsRcV@Adap&kA4'
        '`VRvOU}{w(1mu%$7a`N@CwRWFBYTCp!tAKv&1#;7Q#Xb9tx`}WlT59O`exc^cLnOhqc<H2g@)ITkGWi}-NDviFMh9c*1L7oKde&Cgg0ItZ4I?{4~M+9&3)~OtYieJoH>P5XoKh*VA$hQ%DocGy@=z`'
        'v@99_d6{||2CBn|c!jeRa^kXP$*DZ?UYg6j)JNc<z5y*TIzIgQM<0#->}TOqcVJ)S$dO3m2fdLrj0({n9wR$_B5-1M79*1**?h*s<#NR|QYici!0n140}3Lcfz*Yl(4Z?<iMPkfoEkt-M3N>gU6Eez'
        ')dwi9U-?S-)Tz&7)O8a<_@=I1y^%Y15eY}F(Pr2;b?8X)HiHxfBZY;96c|eoo|l36m24s+j3UEKXC;qcuMn0RI>o?3NUIjY<ABN%om5BfPi89&PVD!{*yW_Yt~BOrNs^msNhB_PH=XF@e3Gsda+?1l'
        'zf$U`ZMJw3|D8&{Jx{1GZ<kRWnxzgQJ`zKk;RrVfRWy>7)Jv28+f+>;qXsx%1x%ACgmI{`np+`^1Ee~Z4R4J3n_7EgQJ3<njd*S1JA-{AJveyj-LY9J?FhC+GW?jA3>GAozAl#byuVUu`0uIG7sS#~'
        '8f>cHj-RATUlvM1JA0jKXY)im!%6LoNoi+1{L^AD5#fn7Oc9mPKNe2>?nbHJ|1LuJreX4$Slah~DvDdZa-2oel2iVs%g0&#?fI!Me|hS8MxE%w-@5cJ^v>VwP=8pQMbm0=7EM<eXL0@ZsqoO~P<U$F'
        'j_z)FemCBexE()p>0NT&OT1q~X6%imJ`IoYL1{T)w`y!f)6&?Arpv}w5N(0D4Se5ydiK^6b5DJH_Rc$TK4#9JPkfO0%PX&tXEuO7QvuJ+NBf`1!l{cA27b4v2Y%48WR|!CnkC5{B2^v8tOm0gW({a{'
        'On^wM6b#IKl&4l{%!Fvv*W&kE`1t}==R`}fQKl(*e(GO7JN1jap!e>GO5<kaK)`1%J?x~>JUqsPgMY)X3}>qJb+I&zQl&45r6IaIk_*@z^_#60ebKa9^hMJZMqiBLXyO@sUm}jjWB8g#EO8r^O#G7x'
        '?!QgLoiBY|EbYdr(ig<icKYVe8}K3g67vdZ$u86#>a@$i9xf|nkOV9l2E*<kIVK0|MJgjNn%n{yQw=DJhbk->SzHya5@Ug$oLgioP&qDFWb2)p@)hG0NSMO%IED8bLX8c(%_YSq>6l`;tv90125D`y'
        'OR+LgVt218D!_+ooz<Q!eR+9NfyCR?(|LVC5Hkg4wy3<>X*H<10+lT}l2?R?eMbm7U?jZnS}=Q~?9j4+d%za28gM@}H8nK2VZ&fmb#;})<-&(HMWdUhhohU?0}Y<$pxe`o==-g~7JLPC6JlWtmPO?t'
        '2g{l`1m!YV-cITf1nos{Q>hGgl|o)Z)Y??QB~b)rupxO{nRKJVpv%6=-cla9Y3<mJk@8^WP48FtIX&x}o7a1sebq7J#7_TJ_fJjTf0cjdgfSMwk&h3JUf<Jm{pirgBjn}d7_0z3F35mtLQXx;nuPTT'
        'l2w%TW~cz-F*G29*=nxf<RE=CG_2N3Yy^#7Pj`BlIkx$Gg>s{@t+A~~e~Y}xXen=LH}roR|IdiAB+}BC=qM_UH1}Uj+zcYly?BAdcAz}yw+tN&DN0K;Y6;6EZ$TQUiYHvBpz$@!u2Yc1i0zq`E0qgD'
        'u7w2{6_gd0>9wmnGFYuaL+Gm^Gi_&KmIwC+gL?;u_5_1_-Yxu{-4_|VH!=np;db@<GyC_QnZ*0%y75<>UrcQH;*DFn6SL_z33E_1>HT8}Zg`%?^wMj0)8dW1)hfk1c{wOYr8cME$s?OPi9-**`OI`v'
        'efL8#{7l3hymTs-+SgtItMM>T&eG(*LYDOm5>9_p4p|<@Vi5`y6A-N1Ghi-L9T3HBDJm^2S3Bq)1(fwuo=scngqPvJS?8|3c1L}%xTmLoUG}8%#Qt4}E7nG)H?#O;|HpPU7P;IN{_s#Qx9!NjDc^9H'
        '-LtKVADO^64)kwNR0y^P8DI?pomt9BjwMg2h^c^iqe3==WHMjsI4i|Qu4S!cNXp50Lj&`MM%vxkD+d>^&yvXMLIWtB{0W!?I}{lwU@4Qtw}eo<-NIqp{v*-}Zf(dpP&*ZFY_zsoyE{6=vdOGN^V<$z'
        '7as1oCV%%h*WOszRM*oH)7Mw}n|!rgbo2bgKAUEyt83a#qcntw#w=i^wV|vW*n3&vI3{&z4F&{q9c`m)j!Vw@N)^;k4<?tA-quj5)GFdVfW63z2}fFVR<jD<lz0G-O^uBu&S1$GhVZWwm9a0pi>K3L'
        'md)tqCk&XCB{#%sa!rBdEozon)H1|MWaNf2C*1_|xMT`H3OtRig6S|8>ggSsyc}wfr`={w8RTRVEE==UEK5lS><G`dNGIjPE#Wo8J&r-uR4qQ7_<2#$fURr3sdZ<*d$O4ewyf>%Usq+rr(>^_mbUHc'
        '>Df*G%z?<WCBU_Jg|d~|49lpoM7;h{mKK;V-uzhpqKT5EY)gV?0$r|NV8^mjjI5SYN14N*%g+TlSb|H$`yQ=KD*8w!Tfw`_2SOaWsigg?;Z56glgj4i=xjDFTHn&WEzq{Rw|i`)vu?n(F8_hgjep@l'
        '=Z1c{!+qq4%-#^(**CPeB{ne}8MF7+_iai)D^jA4C**0KAyq2!G~+sGTA8SU6Ma}qHE<$nh%S`N=$>oYH=H<%-<;Uz-SzrQ>tjP(U-;P}l(yp-VXyU|yPwp_7^%43m}HoL8Oiq4H9q+Yb5NR$E)n4~'
        'p)L!+&w{b4vZNTJ+UiPAmB(T(wwKuRa!4Rp+P!*z#=ay-f^=V;CPNqL-q#Unt8HwYX=|JHH`caAI`;N7g*%%AUE!wg$!K(VWHP^QV>mpm*Yq_tj(a@gjZJ+T{d73Iu?{aZHF<(TPg7Ik{`St+{{Gg^'
        '_T@aQ#!?CJEikUgvr-tRluctY!EFPyYr!JVLIt^Cg(TaP4bp)wS0BQc<ylN*WG-V7C8^(^a$Xve0d#~)*unGc#_hnf!9W_%?&%SDc8qyt6{a1J_N@b^jciPlq2$d>!aF;PC77s@WGeubj$w}qm)ZnP'
        'e)Vdq&#QrSNFtNSI4Si*aKsM*rU~&y;B~hS-I}-&e&KVVp`%1#5q^-8KkEh_et&T@+2zq+$(bkm2RfMeccdVP8i{`wPWo4a{Q%AJuuKZJfW9H>C4l|s;>U<pj{cg<!ye6q1^#{zcjA8NSAi@c6a7mu'
        '7|p}94bhu0!&F-&W{O!Q%`S9euS`%@uwuHvRb7ue6WCo{nK(lFIs<*3h3A$M9dxOZ5=|*7!;+yi?IOF#sUd6Lziih8(FKCaqdSx1a5a?ZD+($qq#>>+6zFPjRh1f_#hs4UhJup((&D0GO9k5$ZgtoB'
        '4f^~lEx8%-72J%U25c(PP^jNR)r$|)E261QW`wwVp=0{Cj9ew%@GEhpg0~~mHkdRQWE$dhm4jgsWJ8Rl(rULk3k!?OOHE~FCd73F+CmnSyJ7@4x7M-+rRL%iOA|b)v_va$1)FQjZCT0&v%ihEbvp4k'
        'guUJ!s!i?n;$BW(UNS`Ya!S{<jT|V8y%w*ZcjVc@#`Hb@RIASy--SCTJ@5T@VDhfhWZvF|UpvrYn6Em1B`B$oW|HsbNqwc)^s?yD7^`B*+jzVl-MdE)ABJ8oEN;Zxpcf8JJs}l#0SDa$gqN%Msl-nm'
        'tEz~XhTLcrs_7dQGRp!~$_gGD{&fKc@>UX^?1ImCD0ts}hxa@}IG&CGe*mjuk**5z`vxIa<_2L^ybJgd7&~8!Ir`T&6bmQ~hU(fd26AlBMOO~_(-ow@Z&4eXK8HqW<e?$K-9e5xQg1F|H;Dpc#Ts5#'
        'D1oHPJY`;P4spEbh^(-Jkq84LIyI~@9agb&>6lc;P9FJ*WqPji?YArErY%1KN;CXOm<pJLJmRl5@-`IzD8bEu_;Wgb1~iDO_;^0ODpZgvWm)<*I#S25!xIxv>Qt(H3Fv_uU>t*|l+l633TyP;BS$QL'
        'Rt9*<nTo^fM7#i}4tgK-6;zB&==1!xVoQnu@=68J=8mS>E96y2GQncv=~%H0I%$}s!(IUxv9l&Z+L984N=zlDGIHi$Y*AN{^F4n<x)npUB)VKd%n+g{svGQ;xm_)hLHQ)tc2!^dW`D4~vSj;_@As}X'
        '6<DiE8@dL1xsI)YhN)oNu%js8{XR?x8U5l$7(IE<p9$UDPhP4Iqi4x3NCU``ln$PM9UArhGP5#qEjajF!x_*VPKx4m*ihB#U<@OfNCHckQ6Pby_{d9&iwg2`$(x4hnw67X2_{n`=q4a@JurUIwS*Y;'
        'Tn6tv;(~#<gsO_ilJppo5qdDD!-p@m*2J1RMjb`X4TL5(m#N;z(}Z7#{{w4mCrei#`X3~R)fN9AKGNnn^h5kPd_TysGHQJyJVD=_!hozmBN)j!l!J3vPzS6$a)OD8T_x_4kjoV+ssAD5s@vMC;e(!4'
        ';bI!Er$V-ng+FS+5mkO3mY_ZsCuLR>8dB+1YRb-bB0TJV5*JK3TV_8OoW19s+2Gds;O2Yo*&Lk5#g!)_Co1o_ga1InsRr?^7*QE|us>c%qBC<93|3|_C>uymB(HBUPtK49MDG_h4d&-C+1dW=ByZbD'
        'F@b=6XWR0&BJ>pj2C@l%mm*YFT2c&H8H-5BG+06^@kdeS^!P1)K6zv`$t*Nk{1%x8D(0-~l;fr;<pyi7^?FES%5|po$|?HIeZA@W=exh&eI9<`<N4>G$Jt*8dSAVG2mTZDE-;dT935eFoY41R+IC>T'
        '9(*;fiza@&i=F!5fs8h)5GWxC9|!P*s(c1SxzqySe*)krKttUj^Z|Yo_XBKc$cPAYtV`}Zh`b|He2gE=gF|@R2gAcOYV#7lc%`l8@a>m|hNwUP64Q01t+Y%X-zvIzmXXs++X6S&b@`SH9O^Pa>nMI|'
        'h_=2LXz>)#LbZ&3Dx@kPO{Bc1(C?uOQg6U>Lu<|EwL`J~Sb2G@e^>bQr~CRoeLCE8`{~}^)2Dk;Mz84<E}#@PSa?69-NT<jUlclu(QbE<E_zSj-XnC&$2^|Ee}vwws3jCIQnx+~NW!p^d7}J+l|__$'
        'Bwa@@@WUP|MZ*|Xl<PF=e6j?Q6<dXKaWD07dWqtm78DKAMyF5SX2W-^>(@5=e2v=vb>r)5tc{UKqqSz;q3MBb&IZG%p~1OrV0x&gW~zUkoRf|BPu0{6EyFU4hI0XyjD%(8$=f!-2-!|0%sRR)azw%a'
        'mSn-`VV!`|Bw%UawKpOOy*7$4?+GR7={-7PCj-Lg2x?7zeNBMcxQOr}ir2V|ldq$AW#9}Cybb2%MZi&p%E7|o&G~uqa%Og&@UBA^4XcEWR%%w!7jxkk6VKt$g$uACx-Zpb^ioM)Whr<TNeAnaaj1wL'
        '&bX^?5CU;;yKn)Ac6Bp9?uM1fpxf|s(9;{BN#&sNCzVnncL(_Uk7}Yx684>wNjVlaXtLKBX&y1hSxlLnO4Mlz7M%#`WHNYWjx2|qzVh0c92gE$=QhX~`hj00TH0;o7xM<u)sp(!ZTKO;<s7nuHFOU%'
        'fXTV}95aB_L>prU$eAG)GBD!z@PFW4%<J%!F3>DfXy?+%K0HU%N{X_cYLCZLi;~O(!8SvK6mZ15C|<88arz_RG|QYLxGeqya8Zc3@NvTfj2yp#Y`F9ua;8#Bg2lyBLQ`+Zt<07KD-w1aV0fbOZx)cU'
        '5<<k`B+arE^u&>>eSW*gpp%*T4_xrjL-V)XlK2Vz7&w3a{>c6G7k#(p0Dgcz%LJx2C~8E-PUCVyi(w62_EwACOU%v(pp*HB21q9a+pppo{1{MO0v4S!R7qaE0hm(cpgp|}j)$aVbt|M~DNB%qH)B~)'
        'xS>lhW+x;Y3w~X&Q35?}+4Z--?Mi$Rp85~?wvoOEtT3c!M5PxG@vr$(6Um0{L~F<L+__vl^UobS{t5VK7w@3&%56rys6W(Oj<X~>%w;uWIm3c|BSBf5Bx`%Ng5h9Z<s7pE$;pN6Ey){DKG{%9u(Lhb'
        '+tO>bTD8^+o6SrD7^LZePhun&{hf@4GWb1Qnp;8eh<V(8J1t0h$Q~K)kL+(B`PBI6?j~EPvecE8=P!3RR(3jytP0F^XXj~i)yBMaGaXm8&5bp89@AGCy!r~gvAeSGOV@w#rERf0XFhhkq0V0E+%Vj+'
        'x4Td$so#F9&1!XRU3d6XV~-xc`=sp--?)2o{cyD}gy?Ow3qX@sXvCoxoert$YKsgYv}AG#TS7ED!DmyP_9jV&@elIR%F+x6R}s;bC78NlmO^Ay2GS~d$Cj?zg^|l!?X_Erjk!t^uP77a6$O`8@|`k1'
        'uYu!VEyJ<C47ZlwPRV#->%pQHZ@F#5NOY_#dS68hTT9k%v6gHZYO1ZQsB{(9db(6`UrlHJ=Jho_9oFiB+QD@rJx%MqKXPxC2lrU!tBcL}JC+t(h0S3rYfNk@Q2*N6UF!}C5li?YePiFS7@JL22blLj'
        'BHq=Q3SnNYQoOW5-=u7#2lHlCl8wmg+bk-a>l<@7O!)pQ+Kt`y>swpb*Ix=ShcDesqY$4X@mQ!1wW2SDveZ~6abV0Pr>maa9F|IC$H<GmW!zC<9xUbX(PX?CfBR;u_@WqM>i9pTjp%5GwLL)`7qhgJ'
        '(TR}JU5`<dzrNMoN+Q+@^wfP(hwGNy*lDoY$pHPyJAj!XYZ<P}<ZEKEZ|foXI(c_{m$!X*e%;2YeN&Trv&ZDUO|>oF$k2o>=BV^-FxC3q{kE!LNl$3&AXnE^SzcC?ukUVJS5?*1vt}~N)wnB5%Pd;0'
        'tGRmEtPR#UJ8ihpX)#x6YD{`(aWeLHh@L8zp&;5o^{vr>i;;0u?6Fe9yHdo#Hnknevap1aNwzC6rG^3vejEmkm`x<^+3&5dt+Jbf=3t>Azf4ue9~_b^kVH*eAqqMp=+nRID^kg&Ugx?SdV6nJx9-Ni'
        'z8lwd&-wjx-QhW(Z?4-t=yVRc9lf>EFz2bPZ)m8mYLJB$o0J>>_3E8xHf}t#^Xh-y*gAM}YQxEafs-4iP7ZGLO}Dmg@>@G=rB2sSduX_>R@yfPlDHT>#sq;H8e~EBs0nSS^w{XaoE#4*WsH<#I4N^X'
        'T+|@r<r2kq@)~g|d5t(vmuyOxEJ~M(3Z0g4NrSthzM{Uawx-%{Eiq~>I!m?!X|N_oppCVhD5b<!CQOmbETxTIm3q09MaO%?EEZhdw7K8m=-=GbG#ha^BC}1QO+MeIP-w>Io2lL$XfH1tYzx<TN=z-D'
        '$D9N#3BI}C=?l&UgLBQz<ae+eJL;TeF8PrI2ktM_IRN!j_zU<4lrxN|iPE7a?V>0drx^AQ<6J4~os0`#HuBxs>lFW6>fPn#Za4mdqo=yMx2meQy1K^^skPeb>TK3pqHRb(ON(9BGLn+JIFcxD7J&{Y'
        'g%)dQ3mK{nxe(F6mN;Xi#7jB6l3N-2Vo85euq*Jbcyr=Q2^skf!)=FEW1znN3iP>9b~$;skr}6a{T9(LOa2l8kvt$}7|9OdRcT3&jDwz!kbwX!SQI3pFbOK2bX%7IK!rpK!cZci@<=iZc7tS8xcN|m'
        'O4Mqtwve298-z0vKPV~ug0i#8uy>1$1^J`lxVIF;>%B7_@@{$0rrhzY2CLZ}Ay?%mSVn%j#%T()Dd!BInjgNlN49AuYr_!d^ve^6>Bad;ygR&6i$A8^0yvw|ZV>%9!MgDfEkl(J;=f2Mhpm*glrTV='
        '0gXCKAwiL1BaEa^_!|w|B_z;~nIKV<WS?d5h_#~HS>dsI%w^T&MdW@vKMMFX2qD(OZDW~1#%mk)rNQG9jT_V&t!hK#hQgp3L=j}jo$L*bQ$^%^(Y3aa-5#>Re_Lp`p8~ZMZtzd3G#b?ud~czR{8MU;'
        'Ms4O{`QI?7uEjHqi#5SG9mtI$p`OY@b)JO5we}(y9c(aC64N7<43NQ)$s~%h6v3=XSjo-FohL**{`Gaxi^ZrlYH29Bmp@T8c=_>yA}36mj<+ghIx=Nmkc7n4)cJf^w&9?BQqketx#8-Kk@efMC*_R|'
        '(HVz-bNe&3?F~WPto8faIwps5KQYa<k1GFKvZ-fun_~Tx^58h<>&yPX2H#+lchoKEXQmysx>q@W;`)**i|Y51M#6G6^sXF<#JT?ojODWA!CxhjeW1)910#W+Me*)4!R08E$u}vmT<({PZkZ%J;cS+X'
        'Y)@;K4t+&{0XYrf<ime7DqXq8rZQwHN}V1r<pDbwmMd){1~5jnB#5G>v4vswPUqzNr-S{|4YIkMu&XJYt2}$Ax($C}w0v`$LYoz_ca=3xG}K3HW$yZ(Mng+wWMZdjUHW^D3eZ(gWTo9+HG?oDenJLs'
        'lhK%9xdO@O$>|OdMF<)G5EwC7xBwLx^eQzuT~L{6urP3gmkf=M!-KKN=wXA!JM=hy?A8VHrld!2eGEVT_}J;8Fdo8d=_`{S9>U?F)29LJ7SzZX89mBI_D}`LD)RDe3HcK#<gZ7NusM2Gl>QoPjToA2'
        '@wS{FI)8o$Bl7$FdEO^TSbgY2{5qTgx}lyKXiGf`6DWok@ju{6++zwByPbYN?<a({EStFJ9)I%xt!a7atQ$2jYNm*u2ng>Dk-;h>@06Fyu|z7_Le3fZTPWlPmQtDAjd=e*AD%{zi_^o?q=1|(?K^gr'
        'mY0`8N_>D{d|SxlFI$X83rSxd8hSCAr&j5gfCkU}ul5!~7Aa4fL@$u%>Y<?@@f7MsW+tC86U+562_h8oTCHBGt`}dQxDlT>k3ICz*bjFsg=7gNz*%)tDU+XQ#ODF{dh-u={1D&)*B;<n71KcJH!EB<'
        '0CQAA0>Q~aB#14J{8<t5##D0A$}a<Uy(~mP2F$9@JYk{ClLgFUO^a+N!^F~OpB;Mk*~CTsgB>I@^z4pEgj&+*PfQm625|gNqG9k32P2RT5kWxoD@6V6XqMqfz~m^6UuR+JiIk9#gSlf!1ZI-Jzzh<i'
        'p=&ULc~$2svlMcUyxUbKYFp$EiKSd;;Z<__=5P;iz$Y!vQmsLi?Hle5*s6<)j2iE7@1Kkng$C}b(XGG^8u;LE5_jMP4uWW}2$_?|X_;Pv^w)1&y)^Lj@x&SYKu0|C58_?J2k;;18|&;;yDH|LE_AnN'
        'VLPOXjp$AxSd;i=3(M}hWydXJ+qOaTk;J1|n)oMavSD!t{wJeGTC|bGDq+wq0V@zrRm6-XUIzy`8g`P9VEWbpC)Gn-Qo%?iZ*<+B1}0SUS_Qdss?wCJWO5_9yrt5n;^g`3TN`3KLw&KRroYzOoO3tx'
        'wZ!*6H`+~N<;QD$<t5(-I%F;W9qf#kgcVHUNnYuXmym!mC6<7yER!IxFF>7^DR$7XPyUVHxghh|nH(-V<6dyX3T@I~cjFt(CdY%cH8+!kIW9!*NnKg9KxQ-8Zk#0kgcmC5F(}IgOr9bct;-7(7JG0;'
        '+{r4jv0n(rVnIk>#SaZ6#!Ad~yBQJ=3&p`?!LIdd$0jGo)~-+7LH=wMekADg1xZQ_Bx_oeMKGr&NX;}ePl9z~3>DBDG7OfX2szC<$iH-t;q*?cO6J8_X9q?19SoZLJ8DMz&JLWL`16iGTp~xYNQE{s'
        'Bg{5vP#3D^FQvgA#vG?!(UsU9dL~{{t`Ouq@V(uG@ms%6jNnIqwF65MA8h>f(61B!OniVcaMXp=a*86%4bcw|>M=)-(J=NBo@1I5e@^`Q9ni#gB>s$Zcf7-BdF*6>T@S_15wbJ<yJ4vA1%lz`rKhg2'
        'r{+tzBB#}ku?N%vGd_3~NPEeSU*Sg+BO8gplm2=LB<6$67W^pl0+sG=x<2hIIvZCI?sTaV=?Ce-@v(7c%Pjnmw$SG|?ehxHH844%MzjMm(l?kfd;~PID{pW27_e`0V+S*K?AZUR2lAq#H##;>(he}X'
        'h|lA#G@fU<4>H+|G`UzB^T8gJpeHBr%%`Yd`HJP7-vd^z?A{F<H*|M*Gh@e(Pflj`WTrjo8F~SQ1`L6!%^ZZuWfg^dALMq0%yKVu(7j<J^ZMlEaoWRr+CvVir#;wMEU4*%b4RddiFQW4IXO5-nzCf='
        '9zJf$L(WTE2H1eqS#EJk0&G9CzB^EEGL;9&Uw-;A6T&B$zthP154W6GdTYJ#yj23}?Ov~)By~Z78WI!YzuLWS`W+IX)+re4517|rZ#{kay>*7)TSq{+mh*9Htn@fq9Sp2n3PJb0<zRI49hnezUyX|F'
        'zWkfjWoeY;gC;G!NhcC@8*DNvZJxS-X<&Sn1r}AQR-<Jb*al`+m6NM9Rs@>WxdkQGrZyT0#q7mrnWsMjH^Ux$1}mApz4T1)5>V&>s{?+zi?kO{J(R))8kng)OHVm~NI4|>cjYq>sLj1x<5ka2md4*u'
        'G6^Rr2YlsoAyzj%IW|YIetR(=Z(RIA8rFOiP#V^Im&)V}tZ!bSHurLkS8KN-)<Wda+XU$gNt~ZvtiWGJS)fQ9pfi=N#EgW<dKyk`q;G$akoSV@BL|Ei!?&k}E=XzU0=W%OL5Nd%6&UeyAAR|n7Hheb'
        '=Mijc^3r*m#ZKKJMBT5c3uJp#wZ7uIVq2)ZzP9a+YO~f+sVOWC)-d&UM+5Zv@?s6X2{2b955>GvMai8ngUvm%LVQK8l3XfeQ_uA__`$v*jtSn8iEA8nRi>~-qb$uXQWO;Z)M>5vRAyBdmMTkSvPPnd'
        '-Hn6zJNVc~<LkSz3kS&`o5e`WXqYZ$^G9p11+!KYC2oFrekDBrEdb#jV~Ay;0mFjyU)gb}gPzY{pm(}iR7U$>*%wEd0TiGp-qV}7J)fz$^iy)uioN(neB*~l1Q48V!y)YD?V>xd0iR>oOq}k(4cIVn'
        '?*RW7g~+>$puUE8Qz)sgO^mL~O5vCpTSri=#E-`k1NqF`m*{&~lY2jXV+J%kk1yienO8sJzU!Dh8o?KT_q)s<Otc5x(xt?QYS6Y8zX#WBjU0uxfJ;)walmZ^x8zFV@F4wb!BW&gWv~MBXDAvZPa-eQ'
        '2zdtOqGyDB4lYOMg?ujT+kZrzXgAt}K8E&zPCSpcp=*!{xltXY2FS&rWD9)u!0+v7Kdp@d>~6FJN;cE)?dSk}ZiBLY0AWIvw3ln3*ZnAfYT@5Jv?UM+&@8HfR=d$oC_M;0?1OJx(A5+s`Gjh;6(Dv&'
        'u108CmGS&RTDu#KLfJg@c{Q4Weh8-9>GQjV)+V$Da$6yHErlTC;32MtPx9Pd@NEm4gOUS~pQHGgD5hIz>pnC9pTjT`0-N6RKt>NPC>f)z_e1$^3R@4@lVnQ6Ec3ZZY-WHGGmt0an1$b@=30Sbq?SCl'
        '9gWcZH9%3*GWzZoFig@d^EowiX6FBwtq4capT&Dfj28V{u9-i;|G<}dv_>hEF^KRWS(ih^b&Wm=|1i1*kyxcO=-=V@f1n@0?-$YAum&910l#Z-4ef)ZEL4n25$@_9h=E=&q0e6wpGWF#z-J7t&%Ju)'
        'nq8pfWJ1xO{|6#;xUB',
    'monob':
        'c-pPK3w&F}l{h?eub#I2(A&0bS+Z=&mSp)M+p^@BZ2A4R<0N)omXp{{oRBysPskGzO2RuESXk(mvMsbU1vw!!ZMPJ*ZA#0dg?4GXrG-+q%kuBCl+qU^@^@zD>Pm9#5cc;u8Q**7o|!pw=FFLM&YZbM'
        '7$KyFUlNqr(c0E78<Xuq=sq3fws#B;tZ3cay9b`v!Ly}f#mbh8A6@(qo)5yab6`bT<yf6eiV(gZp2M52o0xs^jf#5^k^?;N*|c}J#kx;Bj!^b2y#K<~?DTaT%lIP*rQD8Cx@vmjdXk?B^{L>hnBIP1'
        'YV6$IqX^}`h|u20w@glKb{wny3)G(r?`yU|#==vQVt5{b=fW-5?cV=~{_#iQ`L75`H*ep$Y2wwdyw`_N4&cvSyl!IutaMxhox}SH{yQeFoAlW`4<qys@XYO=-Ff})h0h@`Lihfjyq}$$oRxg<emz22'
        'q(84ALL2<MsqfeSOT~Cb{hv?<{|@A!{~UdMHM#y*aP#@U)kODlcS=0)C_@}#KTwYUpXe{3jnTi=T)xQN$;!ol@M;2s*8<*7v<0O=$&c}AbO)3OrK=DRZzbF)H;RC^+$p#s)WfcL1FFP9$i+y>>N<+h'
        'X9)FUb*~x@^`d8yr9i`QkOc85$o>cNjx%tVNKcUre~2ofKK(T&1*Bd`1<RyfA*qD4>KambnYyYVWeV5cYe<DcsuEIoQ8GaCKx$bg6<j4*gsT$Lu#m`ea8YtDk%||k+E0<PAms?DcnQ2bi&FVDrgTW%'
        'ko?Oei!go`0gviyNG;2>MaJ07jV@e<Yv(njsf5%nq^c#7<tn^Tc@0S^j9H5?PW_8g`x2>s37QXnic~D{bf$3cSd_XJr8!6k1YFC6_No%vwg}HoVVq(-N9F+!G+z+f`U0efAw2-;Adw$J`Yoilh3jwG'
        'IEnW$9whf?1^n%hHVA3AFt2pNxZN$J86h1M(taVm3+dO8>V)(~NOwVcPry+nv`5B7Cdiv(kUoU;CrCAraufPjAn<CZFy@Vr`Vz(}1ZhCvzm38>Qg1$_4B;vRDR>gn`;cA~(z}q(2#Lu5=LMLDA$<Vp'
        '*N~oqL?q}bwr-)DAaz1IF5HuGIf*X9zlSL-SrK?hIx5r2Rl?`M)eSOOf>fvs`O#r?7HhE!S70A*#GSYgALhTz|Eoo3$+qNK3M_W(KNM&d7O31VM**n$32eX~T!sC(8F%ABfc~aMYss?YQs}z{=x?GW'
        'elEk>@#e?B;okiC&HsAyR|vgf2E5#~7e7Yt;B)wO{1$!(f50IQXvBr%CFv>z6<`U@$Enzj>u>?KU=84&g3B<%>1Y9~Fvc9N#$LcqhOJPy3Z)?}G6L>aWJe{a5>=rZREO$O3+hGvXaKE1qi7wPhIMcT'
        'Z9_YuZ)w;FeN)3Kc|B0)2s!~YJq;_^{pdmT1@svDGI|0%i7udTqvz1S!Fap~xc?Hp4kPpi`YqPsVywqL6va~P#HB!44=%xlcoi-}|AljLEw<w^?7%hXBlLGXiUZh&6?hH$8}vU9{RRCQ{T0jUYA%75'
        'SqkfHDvWg=%0fBFggmffyMST_6h!SPgj!KIYQq(%3r(Q)XdKqz?WhmEfcB%^XfHa5_MscmA>fU>fM;%p75-uLS@h57bLdud9(^4>jlPDyg)ZVs^sngO(JSaD=%?sSSiRpua&!QAW)D)J8&End@@jN5'
        '(g2@jpku&Aw;(;N`et-D%0+jgd~^@WMz<jwx)&7y{}!QtM1|-+RE+)!InV>B0{shc+UJ3L9zmt(A<%dpMb+p_$cG*W{yU3m(N}=4zKR-91T~>^s1ePhX5imW;Gqum4b+34L4)W!Xc&DD4WaL%5%hhu'
        '8vPKhLO(z&VV<l-KSFEJ%V-R}gr?AcpiSs!Xajl`O`>0*ji5(uMn6Ye(XY^T=r?EwnniD;IrKZU3;id07pUKa>v02aM9{d~5<x3R+r})Go{K1bs3#&@v1T+<Wr`G!g{Lg1R*puvqKU67fGC?b**2Q2'
        ')(9GlppdQg9B^7F+)^6B?uaEkRT|;kHml8A8sXiR&F6WY9<_ub+K?q2ZkgwFp_cg~J`~|XBl|58l?`q}6PqKF!Tskrj)Q6<*2!Ee$vu~@$1S-QxV5#M(_$^WvqjM0=;YWr1LkOh5_g1mMf9Oj(q6<6'
        '3JCxv%VtaD*};g!zUEvpP7AedYKzF)My(OPXl!`xC;*#IjanjugOC*j=twQOs~sD&%rj`fs2H+@CrhN9ye}t^&kl}SfEuSJERmGK(J<s#$h#DBS3~Y<!lv-p*q8~Z6;XvYMbPkQ1oaSLD?FQeB4%=D'
        '?wPoli8c|4i&C_4Y;5zySOmMq#)KY>SvEs|Y%OD@5vkh(7)XjHpilD9;Ali{Yl$dqEieL5BwQMiQE~$%ESu-$8(S>oCF!n-p-+BCq~W$r5vkJ(FGH47mQ&Eye7Up;C^R%09yCo1kB!>KtYel)aK$LR'
        'GZDH7sFX(J?uatvItP=IQe6R$wiX+(i>+lM!fl+2;7x!?MD8q&DBTu<Z8~&If;L)64Uu4YjDUn&DYhx@bINoSYHM*?MaD^WCo__Y)q-7sLI}DZwzQqHO^`vQ#6~7EAQ6iRkc?poLu;F8Wlf|lQ#?`#'
        'rI0D!wZuZ{ZrY*qX<!1hK`SPkb<7D&oZ+75xVFgViPq9crW-&lmPkgZn^XWdFhY?`@-z%jnRL9=P*El&iUnw}30jV*Lt)FQuqC1fvXw?O?w*m+dCBJ1vBF5&q-}p`MC<Mu8tqxZGEG*<*V25Qdmd>*'
        'D@W%wnotB!v_#Y{GUb4^TIMszuT1zA!3G!$zG!fCo{$gv+j0s<7@Ey=T5V7)c5h<uNfDUIBxekI(gFB)KyLD2Ei;7k2x)CVuTTUvo`dCvj+WjHB8zJq8I5RcEta-OI<Q}w4Op(l68>6N76$RDMJ+8Y'
        'gaSHvhbQKB3RmPdm#F~AWq>~FU8NDDdmfW(7SNkqv)%JNx#qa%CFE*y&r8WQ*F7&I*F5*UoLtTBc?G%VyXTeU>T=s+^pD8GKxv!B6T$1rY$=Vn6J8p`m%G@@(u9|G@#P$QX>p@ShHKe=LZ>dUu9AKx'
        '_Rk9avjAQN&_8muLI23L5c)^1MbJNTwL|~N)dBq@*J9`&xt2ix$khq`BUg{xQcoGS%ni+Eg)JcTa5zMV6egjE@NBs|Qs#=3!F;TMsnB6rW;AURwKgKyuL@xzy|0W7@qD_hjc{C~!Z|O+`nFLJilmp`'
        '1oA8gQ{}c)Q_QQOHU`snWt%W<m&AqSBg0cv4{B|+)y`L8J?U!=&;vTKH2yGICTdF~KDWnMUmB_XBv4@NO#tqPAwq^Ci^tMIL;{eu>(r?ZTL;LHQCRpu>cWati?Ln@6b^vwGDM63CIN9;M8W1&s3npb'
        'a!sD{*esU%Q&4AJGML4~>Wj#1Eiq_IBur#VaA@?r#3Hqr&P(jloUs-nX;VOG+h_?}dpIHsEuOAnBJJ3!BngE#15?7H3a=%h2@~9hiKJUxW&%(H`EP57F}6Vq?PSGD3DH)dz9ky5F_|g@Ap(OT1%{Je'
        'Q7hC)kSHQZ@bFuZr17?Z5$a>Kut2WVF3`eO4`gZ(Uqw>r`*vFgX_Sm&qew#18Aj;{8X5Ii>R~}A*bA8!f|oE95m^yDbtUR9Y!H{?c44$^gyowOFbTzmD@+ue#a)gKaS-H(hfuLSVhoKAnqW<})Q@@Q'
        '%drmTZFADwVbfsJ+m<EEUadsP9SOLu)?lkUQs+7axDg(MPAv-x1L}#CLy0!pWx}6!M)?U)&{|m634_{T`gmaGvHIKH^C_^_#EN`MmhSlfi;GF0h#af8fv8I07wedSX9o!2fGb9oPI#(wS#1Jcgx-iG'
        '=mHYx*|Z031ZKF_6RCk&-n~qI4^)SB+K3PCd)*N~T>1zV+ko7bc3600)arK=hK}^X?ST6nLhW!f2sfDA47tx?nllVHG-m~Y>42LN0z+<A5*Tu`iolSY)$a2k3qx=>3U`>^jk(WbmbV7(Sl(I!hsoVK'
        '0!Q!G6F7RefxywbanfcR+=NM+<Yt1jNp3chHp$H<0@DdMn+XiLnItgeW{SX&n`w$yE8K0Nc#*rU6fbf&L-8Va+bCY-Zac+`++9cUB6m9|UgT~k(70Y4z*+hf3Bv6zcH0cMbA;&hsRf>{hqYFK+0AYV'
        '%pMAZ1(>~1xIwISAAO=F_On}3;sCoP;5R@$0>F*zmH-@Nw*=r2z&48Y9i~qd{0O@x;78dl0Y3&M1%R8_EdjWh-4cM~0NW(icY;1q@LSj|0sjoUCE&M0Nde#_yCndp*ewCL&3!JFYPJ!X>70b)+rVf7'
        'F*w%ZiYO){eBt2!*kWCZzyN%H7}QC8C#-c$Y|hRjdCSuXHI-SV$Vnc8s$NN}q)K6zXUU~0Le?PH$<@nBrTJ2trD}Ob8&n6=g34!QK``f2Ay3`%44Ch+e<bhg#7)yWUx;rVf_Z)GD0$x8I$unlFDekr'
        'K%g1VJ4n_y6h{%31aI9m5_>^@f~tP5ovV=*OLL^sbmv99a3UhP0~Yeu^U}>S)Y^(Z-Or8iZwAc}pFL+lXkmtXZQ*^cVBy1s8I;BTaj$VNaXIW=>@KO?C86XcD0zvN-GD~nUkB>ImW79~W8qBfnY)BT'
        '+{?I*?CpT<z88H4-H*Nu_WuiD&%cBIhF9UQbLCt!H_WZ)c5p|yXSr9n-*A86y?iUblAq%D@wf61@Q?FP^M8;$C^;+nmgITKFQi(jO<E=0DLpE^NBW5Ly!5-$f0zD7`hl!Q)*(A8yG`~r+4HiW%HEK@'
        'FZar)<@@C)<!9tyl>e`yTd`KLU2#Zpr{XciMa6d%KUID!MUpa<@=B^RwJx<cb#>}*Qa@1fs&rMpYCyF{wN15GbwPDW^)uBws=uYBq}kG{(wfo+(<ajHPWx%vf2Ld0N75(L_oja){k!S^p8mV^zhpd{'
        '@j}LH8NbQ+ea2rhxy<y;?94)Sw)!FUf2luEU)CrzT8&xruy$O#OZ!uuO;@FB)2-4?>-OtT>i$Xhxb6@7qx#$Q_vt^cKdb-HATt;Z1%@%hX2VXy4TckjyA7W+JZ`vPc+>Fzj1FU^@jByS<0<34#z(Vs'
        'Su<ICvW{lmmUUk?pWT){n7uZ8DtlM<$?P-PU&wwk$DDIh&QDAYrkhQ7njSEHAs6MQ<{EOXx$fLA=DwfTllRrUi{=b-j=9KOZmu)8n>U!Zn)jHGnr}0I!yL_5=7;ic$Ul*Pcm9L<KhOVd{(Jd<v)pZY'
        'fy^`O3k4|!du<uEm9`fPM+$E*vK5^zde1Jg=h(~bEA0<CY8+eWzuO!?aQxEoKaR`A!QxXT%96Q~qa|lc-f&Jjk2vpjMw~A=f9I0Aysizdc{lI2yL;UCxWDB7rTbm?pGsY&y`?vl{-ek0`9)c7*>}nZ'
        '%70d2si?2mQt|uBaOF$h>%8Cd{=Q0HWvjZb>i(*)R(+>By?Unl_UdyrsOB3rzw)K}+`iSmW4?!d&-s4i`?%Ix+fuuy_M*SU-{n8<e<r{MngZj2BZ0dDUk&^q@Qc7goxHBNuC1=GZYAPS<-!d9H{JqM'
        'QjVNK2l2jgh@VCr#@uSead=!p9FzkH$z@UrfbnXn%;++zt?DAH+FFV4jy{6j(VyPOKmBocB|l6&xO%cH2Xje|Qc!zOq-=0Bs7Dg0Qo?N^+md}!9;)}@e$!I<0o*?pOh+h12^GlIYPC$6?ec29TARZr'
        '*YaNd5C7?hM@nBSy}$n<?$YJJm%hXWqQ6>LV6F0Za(22?D90h>LJ_2x=WrwvsdkAFcZ(1m2rUV5MucdCyrm$Hh!DY89b7U*9FLZTpD$U*E)k;p%2pOixG9i66avX{Kl%m8q*%$P#FCxMw0>HI=t}M*'
        'jE({zI$?A&z`)<nMyCX_c?Ac<u0S%0LN=YMgn>ZgbWo5)A{|eWb5f~K3L|!numLHIVpe7*LYdl3tws&aWvJPYN|^`aY1P~GUYe}cbX?VnXYql1Z@cZG=zGUXKeuu-cWLhHJH9yw<GVWgEYO)py?}W+'
        'V4hCB<C`uhu$05StP5s9ODf@{(}?He$l!4q7C7x{0F>o42wBWISw_7&16oM4%9Tc!SM9Ad=yfu=f&8}d-pZQlD!a|5_SUeQ-k<J0*w(UQ_@;fcV}aV*z}Rd<ePi7$cWKl5z_2Q1ZQJ-H{#?1+T^7y3'
        '74EVs7?lE8S1P#IkO|#O{ffaN#PPuS(xZSMFO?hy1n~r@Run-rA%lTzK>a4xPupT(3=<afTa!RP87heSVfEEwl$~YJWu~iAm2zalCb`n!k`~zQ)m1e$&~u~QZnqW4^g07{+-H=@aQW)}O-=h(Z$6<r'
        'k{0r`b#=9sx2uk5Z^>Nq=-l;>tvP-`*4gu!LkDje>X#nAop3DeEu9T%!mKQ#{D?(fXAoyZh;|SOiy?9e#TW#V;XWQMQLYU*WT~1Di4e`n5Wo<GqiTSo6iAIa8G#K6{2_=x#z0HGh{-B-Mye7jkz1t+'
        'Ok;Dz*rj*=^ka{muBjOdhsU6~uYct$Uz^*%|G)vjkzzo5p%r?+SSG0$jsk=Xueepu-s`X7Jq-LRA&MatjmD=6FCjBHdEUyfFvYJ1K<72|7^+L9vstb*L65Ea*uPcyV)VPXJo;nYD$HQOk>bGL1vnZ7'
        'F7TsyHWKr!7YyQF5uzRD;MF18U{sfaI4VK}V|8%J5QjyG=4I-LW7@LtyCos!M2PMy>j3HPrz2t%r1x1G;}V9F78nU7>SH63eI=o#SR(OBU=Wsh7mxt`$uv+RrJ62|IdSr<!}!_gzv9a1%iN{e@9d1e'
        'js$sA2J*&&-tUQI4vt<hV<f@7Cb-JsIz}^L<>z=A&&iG=8ORJ76_bflNUq>wVu;8r*Hysfavv+BNRnJ7Vv(3IiWR-0z*S)baabzF#)3wS@^Vc%38Kt`Ey}BjGF!D(ZF7J;bNBCW4IUVox+&{uTClRU'
        'yT7Bpoxc;KHN0^+bJZ93flNELOVQkU%b|lO*7i+CPmj231<6uIH3_SrNpMTZo-#VGtpc~=D<I@#To?pMwO)+Ga)-on&B^89sS3ELkj`gOV!?p&STfCF!X+{($MZg(N~|ki1o$QAFZ*YMe^m$ndhp<1'
        'xl7TX<KoK!qS^sgnM`K@tn5_A3_=dYDU<bu;zWCEPtu#>SQ9y?qF4(Hb{0=|zQ;k7*7QjLzXbWS^sA*MPc>j&4Z4KdtM7f}5&Y~UkIdn>=H{a2IV4C|6<vKwl61oOC@_dKBE%xhMTjFJL`>tuTr$KV'
        '5u$mSI^uZ5bi&0DyF`fYE9(HMQbxz1M35?vpm-loizQ<kU!3-Zz*8L6_y%Hf2lE_{xuY;^>1u{1B(bTt%sVpGf*Ba8QWY`@k1}wElua;)&p@VBHL#CPhIKoRayRm|fk5rS!<n}oPz?2S_TpEgo*PdB'
        'rUZ{LrFEq+CmvdYx2q_ZGzXO_N*M@16w~n1G38<j4}I}*fN5ezfCKbYj5#zKwUn3)fRWbAYi+z-Uv==^Gk^HY?N7G=Uq6p)qd$o5!k$$>C!7nju!>T(ip|3J5+$`1)v?CaY!w8y3<GUg`-}1@3aOAM'
        'MN+j|qRgTgSoPt9WF@?OmaK!cUdjhGj2{;sSTxE)%M1cWxfR_^M>!05#`6JBJ;^mBLc_cqIrB%PgxW4H{E-k8dg1{HC-g*x2EUdn!#rp$0zD0|oM40{=qTv#Ah&s-rjKyIQZE8XSawuMrPio5WZ5a='
        'L0ovXS|T@i%unpTZ_AeZc2BIs_eIlz&g1y=AU{5c&HxrIf)1iYjZZ6JygucilC@48R4oxyyt?JY&-S1A8MMRUD6|ueazGE-4yAAXGV`55oDm_~lV=No07@GuP3sw@Dg9Zw(_*<RXIaa_4DF)^tqP{9'
        'c}{}Tf!v(XQ6uXYUEcd(YH?whT6Lty32y?4Zy3EbNMp5Wgk_%g9TZDjwYRdmS|Gx3>rA*@AESh~xqr$fCFCHMI9W|<VC_!@O=KHexsCCaT8a~Ae#}r8R@~&5OXUkTM4AdCty*PFGs>kX6{pIWT!3|#'
        'slg7W1k<$_yN{kab(Ew~M@I-!=CkL{Klj}EbI;Bmx%uW}$8Ns)h_D9M&{1qz#*$|cXGDlA?Q{llM1;7~PG8*0m3BIVxSc^D2h7&j&=VA&8_*LdlR!QJkn=pdiY0c5bzW)NTL7Y#uKF#MyH+A3mOCw$'
        'yV7b`0>l7}WELvKGd+=X7^)N{=CJ`I8P{uKN*v@UNsa<?=mTfKpt$vpjj<9oFs-CAiF6uD0u!+5ovPquGEneRL<NsjRT~3EN@WZZ#S5W$k-k){P$ZQnZ01cWkA&jFq7J3y<5cZqWmA$^umV_3$z$bK'
        'v5HSDcr9fD31yh#I2O#$$;M#yXBXxa>UCO;Ix{0ZO_iDgjGTqDRKUo_7$Y026CD<^B(DBRcxEPC;4@(919#l<`RE@FzT7gqy{x>bDDxW^zy8hK96Pmx>^Zr!2XDFc;K5sOIS3;<EJ|i=d|l=dhQ)W9'
        'Xt*(*Ul5GTyrVKQ1HlZ;NF&18Zk4f>r;@rXKvt;XzPie08~#n#Y-8hW*W~E&<D=Xq-(*|sW?%Fpyl=-&0h=lTn{^DEJi>_*kW16Bq;b5Io2IS8BEr<mtGuULrY=2=SjK7EbS=TG(5hB239c9HW1C(J'
        '<OJk~4{kkh{P=;bQ&Uq%xl1?h+dRGh9{eA_*s+btu#;4VWukoaU@*l9LRCd%Q7>aO;Atr@mGDOal)D8<rEzXU8<Tw})?`o&CIyymO#=KR7}0NH&V?>$)6;-eGI6GSk<61D!Mfme2BX7ktPvO`Ci{l^'
        'iq@G^?`vr)Syx~&6DcSN!CU8Thqhomcl-v)ZF{nJZ3KBp`cKX-m|<kJC>M=gP+(3HTRd|F=PA%%DzJo1^sFxTlDaHFpU=%P=%7xmE!!$*!xHm!83B2_oiPscUj%<McT>B!rbenhm?5cXnA{j>Xb5Zs'
        '^L|rsEHkCS|NK{Ki=%(Shia?5#5$rFQ^`6Y$Zzu^Daatsh!E`ye_RX!tFW1_!UHku2nNFmQqTju;EemufB|8Mz)<91Ivj@1@)L2*b+PYk5in2PV_TCzKN(8ofjkp2IjKJE#7=p#K3rwDJ3O2qJVfKu'
        'U^H`NT4L|sQ_90B-3|W6+|E$vI``4J*&`{36-|C`y{V;sc%!p%HuKiq@~&==E6-I3N>;CbeD~q)vOs&KGuLj;G}f>1H>|4!N>Q3nYOfHeUAjo4VGw6Ti1sUNQRhM~p(}$R9=5-tCCas3VT%?E9$7hR'
        'WF*!QQxlKV87PSfip7~!IuN~%`S+P#$E>*bE^&%W+{oPA<+B6>p?<(%l;X7liMbT7(PebFV(3p|xxPOW?x}_T5UpN~ngwimwwNVpI*T)7mQQ+Gib5(uYOEG4A8PU>*go#-j~#3b)HNJDmU;3J{&BRp'
        'wY$3&|2$fL=p@0Kwob=s-7>l<gScCS=(wU^4C0Ikaiz7&AdZL-S6Zu!@wn0!We~SBh$ZwMEa*L)sQ0iEyTm%Xm%yt;uvFI35$U(aY4Vg<u5%e|Pm2&&>fKqu4M7-H846qgJ4`e!(wJT?nrjKqqNyfB'
        'G7U4;cw)%#|NY9%_uO;yD`2kufy=lYfZB7Q_D0cu;z0uv?I)rUgRy*+c~_*8M7PW07nJ2i`$^E}X`7^38_!Sn?DsUTYxL~zxvRDo+W&v}d(k>h50=es(LF#1iU%F}Ez5XVVsnw%&T<L<zuC?jIvur)'
        '9$-B4#pj+pdEmfjo;-K*;2}JTC!&AH(&#@&AHvG$U#Ndk^r6>(4O-<t-3Ta<LZe~EGHX)(zc1Z#{P-;|Vmp2~`UbW}!_ogB8Zz~h6RzF1%<L%;J?Yz)nHvn^hzPN0ZX{UCN;L2_5cOc%b3L)q7DX6H'
        '27X)=ZcDuo1soWzU@TLLR%0tjIBeB>@MQF>_^s$a<C&PN3UH$>)Bf#Trhg3Lj0kb1)MF5bM2JOxD9|O!7e0jk6(B2e<IJ9j7CNS~D>w<4pTi*uwIj?)dBnDeKT2iHme5jV3bYGQMqru5bjfY%Q^+{t'
        'nU%^pDm8`5+*bmkI9Q(o6H_9gjNmI?qKtF`mUo{}Le509>1wcnWLTo{XWI&ZW!*NnIXBy=$xKg6RU#|4Dw(cNG&rBH3f5}5gSw6N#9{2!gC1SrU`l_rTt*i1w<-tAR}MZl;i**In6Y==b=xyCa%86T'
        'uui+$-rRb^Sx~Gh40%GmYTNbhLV4f#?k(TfWvs*eaB=0jwz|SxWkH^~0LF)n$gg3{uBUP_WI|%@n__Oq`|;ej#oV_4jpzPI%nc^M#_Mf)KA!uWnA<JXP{Q?b1wt<IEIx}wXkH>hcP7;QmYCc1J~^?K'
        '4!PaHS$5Dqe7J-0NR|eMM2;0)zL}Fr3&B*C^j2ai?lE2QDkb(x*pG0+sDiFL2LeJWQxJ=lj4qj6O?|2qX0fJ<Jfme>5~PIU=(QCog(5XqD}v$$`cyb2C82aMh&ZJ}nNScVlv64{xeCIH)-n%B9ABBw'
        '?JRcKthqVaS$Z(zC`;P0Jxw$}fg|mVCB2nK#+A0%jx6O%t(WSTJY!Gb&bw-QdRu#P@^TH*E!npWI7)kaHvEsY!I&f4p&4iim#W(yzLC$*$}@kvDBoY7tLj)0T9KaCR_891KGE2C>{R(Ft21ToK-g1>'
        'yITGJ=#QF$S*fXw)&h_r-7wOyLV-P&i_S9Arzo%#Rz@m8Vh^zV^a`RPkJ;gZYTncbRwK-REK8d5)<r--QJ(-Qi%s<<U;@c7WH(5o2BpBD&ei0qQfSZ$7-$MXIhT`-f|{i~Qyculddciw-Ei&Zy?c+='
        '1)Bm59UZD_=L+u9$3@;VH{X0_X6^8bHEV~5h$4dgK!qaU_gqvLtX*aUzo{>AzddQMJs0O*eXl*8!@l0RU~sN?{n7M&srBy0_Vz}1Q|i8y=1Eoip^=e8?KA7-WmW5jhSt?o$s5;s$=qaEky(F)Nt2p*'
        '?%QH+dn(J#B|Q*x`_NLbZ7K2Gm&DxW6k?fLAUAyxCn#YKr^h&fJ@89#f<PZOcKkA&5F;Y2w99fr9OkN=Ab52IPDt?Tc<DZ1A}4$V<G;CfShsgpq94wy>*#0*GzC?J0lY;YUk<ErR?n;(8eY3*#qe5?'
        'dn%y8MoI%6vS4j86_{tPG@irD1iHwDhuCWBkSjT<lmqR7^ou?SJxif07_UeYT&`uoDX~}?VTV+pYB7?_1sK3ZEV~5!RX_vDpwxwC(5r#WxjA}^!J^iwby`iF*r`hqn`n7Bf#5H!-m+!X8`1#5HSKTa'
        '%v40b?y0XYFRiL#RJUKg99Ze9!QaN(=>J5&A`+i^Q$G~;B~MU|X8_%R%}5EB$wh3YJ0Kib5FY}Uzl!ofqiPJ+rDCGOXJ;7=S`BgcrQq%*UE5X*Mvfwj%j$yZnve5ki>52c5{Hjk`$nIU#Rnw|l+v!9'
        '4GlZGb8E76w%M#ES6#k;ebJ$uu(uR)1I^6=NUFwN{r$TdGtz1cJ)s=6bX-=LTh(e0J~_GaKyYi{KudRTXD8X<L)Fj=8^{|YG82iT*KvSyFY)p4%*PWS{{)FcJQPI9fi4)aagoG<WyETTts^{JLU4KS'
        'Y*XWGcjwNg=<U)rztf+3AbbDMK9B}0y+Kvmp_L$aS`V+zZ|f*7P!6uey$y8@Fb)j6*I^t^(tW5<X_Sq^LX?bx2=SH((awDmL>pcj;w2Fx$m-x0L%bkDG%r&}9MhKnSQ_HnB1HERbu^K&5Fz^849s_B'
        '5O#uu-7XDU9rL7$-e@Uxg^<`GKgcVY%qOFs)MeiXWX!)yHiFa|t4*y|D08X1#7kzCS8prO6SuVbg_9?H2cP_>z{@Y=r^EXGzHq%R9POq${|3$soMT2#^pGH*vawu}8k0uwAY~7NFe;910V}Z#@mR)h'
        '1%V)$AUjk|%r8Rbe=`vk?khp1Qhy(XM~lJ7f+kBoM)tydr^RW?G3qnYsPoK>%_+&wvudK)#OIoi_*X!?@zum8SILI`>VwM4@`e^|pRai;;NRR_vqH<w9pB||!??p=-x7Lcq+O9`t*&l&lr>-9JFvI8'
        '(mfot&g{h2;lAFHk>0*xrp*%S5Ka3Zn5NCgbKe$o+v2%=wwT+K0Q-`d+sq>&>MEUjZ3i##IPNttvQ1-ALy$^hCi#+Y0<nES;;GfzV*7xC3PZv*C`Ht(_UebKSB&iSxGRI)rD&OJ=i2C(a6@Z-YfJP8'
        '1WPl+2e7=KNy>#YR8r!Yq+D27xJ+QEg?YbVL2q4TVRiyUE$!<=tgrc`uPoO9)^1m<lS2H4pKcyY#>J?nCEqL=)5HQhpsSrP{u{1+B8*o7JBLLael6k<>Oo@e+hT58emwU_Vs6lamZ+iSukqaH#N2LH'
        '1K37u#U9&fkBNo!GK!aZODxkx>z`Vf!7tD<Uu0C;NT|ee4JZv21q<S2AQ9KpX;8=a!+jc3skK((F@WWgxE2W!bTZr2L(Y=_#^dY5_l51{_`YydvU07^7H6mZW^J|6w%Wxwimq53g~)-LSlEI;!5_3Z'
        'bD4MwpI5H6Ipq5Gy}!QarPoeAI0C%3^6zg)U;fWA8tvIGMpHb-y!PZ%S7O9c+7<j!vn+qqEX5ybC{1H65c#8uZiMTBN2*>3?mPK~C&TzsF#N@6Qy7UcNyMY_Wx=CjT*S=;f<@GPS%|f`NJo{#gcOST'
        '(2F#&zF00u{h`c13$Ye|7Gf<dlpBb5<p7CtkWfb$5vT?k)l4}IN}Rt>AqV@2I*(%8I3$;Vu-(<B1c+r{5*HKQ$AQ+YAQ`lU1!^S;tX6xeiD+CbA;cTYCf?j#QkIflUsCViWys3TpD|=-n>oY4+RDoE'
        's#P1Jr}655yP_ugI9^@rAy+Yes{rKCcH(8_V_nlyg@ZWu{Bc<p7j^z+MV)^sQ76i}0-Y%9jDoU4dO$nSyPemsuC42}?;S61;|yV6b=BHH^fBCUG}IjZek>x2&hICggm8*+Qgo)U-1Y^U3uCRKYdOp9'
        'U5LZJCFXW5kn!z>xkhMULbn19q>>m7a;cfeXh4J5#I5c+kr)=%WipJk%U8lJ2@*&I8DsHpCS)qK+HJAOJ&`^_U<k;JMRXc&8*9tXO(fPMEd$}aY=L6*6v&4lMG8;`R9+f%CX7s?O03Sr$f(aWsZF3y'
        'X5b9jVtsP43heIL)!4YJr)RdQX||_66sm7%X(3AF%0q4JH<;AJYe@o{GaSgMU0|a|buE_rwwT+t5YPRQm>WcBi5gmd9?yMU$hG6pYf+-1-Vj9^QLCHhg&Pt6IkA>*p~Vj%w~*yR`C)RBg6Mo)VyU;p'
        'QeE^rMoP#Xpk9JvRE9=^LkbW?pu0=>91@z@ixh~LDEMhG2<5T)oho=yQ<%kP&cn##c9s+t<Q1EXiO(`4Jyi+jRW8m=j8It8F_btOKBnPc7+$kxxWnV=?^`E$gw%sA{T^doL7v&1mus>7@CHeKjww%d'
        '*R3b-426z=M(_o-S_)@|)~y{`xn}L~8_o6gWM>-Yg9m!2MtNv^Fa@Rr*nAufd1A)CR2rKW#5Ct7fQ^GRKA?`LHaz9`BxgV}%vcbtNra%&dD=W^Mr|*kF$6|I$gv0qP#g8WgpLMxapk+ZC(6nux~qqc'
        'N9$Tz>iiuY_i<-eZ|XVH*LS$r<$UAA)vH#mUbT8PQPXJTRyozz^HEE%3HpK6v>$9yyb6LkEkZe2+I(F;(a&K{3fSpumO+o;*RoGHTr&`Md&awKMhpi-_4Oflz|?#nzwU3g%Dy8#fMKcgHy>{5?%P;C'
        'P~No}FmwWjSpuc^3p#uTmU0|*vzh1v&n5cYash2_f^4-k39AQmAxN~1Iz(j+&r{md{wx6kMu%3z2oL?rl!Gjm+LF|A(8~D)s&iR;jl<Q9?7PajU4I6e`+@fNz2S8A9`1vFZCV}eBqS%K2Wbl04p$8N'
        'kQ%MJASZh*f_{=Mq0zqtbw4$SWaFZtw9GrvNCFli3W8uHQ5BMKO3X^?KYskz^6cq7JLbMf^vNw-Hr@Dhsw*&Dh~)S;CVN)IbKe$o+Z{9)Rt&&f%<X-fYFseWH84UY)E~HXP(o8*VhjO^A<4-$=wL2O'
        'Pzf%HS?A0KN{Syya1OHg0qpIWs+H_j1ZpPLl@){Q9NT7k!(Q1wIjq<2>dt{t+kRE~aHZ5<TBFWVr)0Q-p7wC%phspawdYv!(ld(dOS?vx#zycaJ-@_yUK-DRTg+|eSZ*%qqnOL01Qx@#(MXMYpj|2V'
        'V`PW5GKGYl3Zt8kBnVU^YA2!z@ifhZTqXpr^h7E?2`qrA&5RHbPP$cuOng7a_`wdwrnS)Ov@xSu49{W5x!7t+0$gG@WZA4gymQO$dT-nCE&GFw!H%xB(h@JQP<11Ieb>#?t9=9N%y8@anH?3?)iv8H'
        '-NhBHjZv$xcbLij0|<ikqSepwC!~~PC6r^yen40ri?hATdm3)5$0T}6m71bdP&c*)Yl!pGN+J)4`R}E6zYe$??^`we`Ooit;f0Rl14GylK6EG?{bN@cC190<W*Jrv+A8p1Y6>S;Ao+9>0t$sPjFd{B'
        '67ahw$bgbaX&`kD0)xIlEuQhqcliKE5l@<QbSB!Xt2gYT=>GFRcN~9U)$pH&W(mr(L%m($fgy4#m14~YU<EaxgRw0^DT&5{NrjXk=n$TkgAA686Ujx<;le4gjpl2FrAAIJP!{R6vCu!ILSm2_=sDL^'
        'rO}1K;^CJd_`$sGzSSbpxjHbOzn4gQvKtGt1t<^m;zc%FoMb!(VYWy?>S@sI1z2RTs7LeE<wFF-Mu{}ZA8r(0(a2%)UK(@M#@_^z-T?QjF{0j01!EkUpeZDVtk@i~KlhF8E%lT)?Aw7|s;Mwu7yV9a'
        'eQOZ=FTcBX8v4MnCDP%?Ogh++nER%f+wu2!?%QH++eh)-ABnla1lV}JEkB9pzAof~ruGWe)b<cf4aYP!F0QFD_~*o0x`h@?1o`}9VK?(ZB-T!MGZ}Pe0)B6axm|xpVl0JW>6jA#qKF3n)niJ2`^_UK'
        'P8|6rXNb<=`!2r=wX@SShEIwq@h=xs;=jh2l0B0LY8%%y)*je=V?zV9f1Do6J9znBY>B=pp6VeZ_IgaWPU!oxaU}l5aU}k$#*q*`fjA9{pZnTP2lgI+`r9`jJ%%+{a{heuqv-q3JxAJffPPZ}ZDykK'
        'U}*|DaNY}RC;4XcQMT4Yt&%YD1=LCU>6b(^G-|Dt^q9Iyd_Ef^HYg}Jw3>3|nf7lVy5r_UuV}jJ?h9w?-1y_@ZhZUYr@W=mZ`K;&zBdxqJeK>mnA^t1bAKe}204N+X!l$O^?3C^EyD@t8N_H1|8ij>'
        '{%Z^q>B2S9pW^e;AL6DN+#8;WK1DSZ)-u8Uw+Xnj+_%Ntb{x-rNz84=MBAOi`|(e>*N_!C(Yc<8hsJxzLESZHu^5nqN9GgGV>@>w%3_Yhc#vQX37U+>TMW`w+rv(lvQUg=pn`>BtcC<+vFxw{%Lte('
        '2~3RAaN3-?IpjPx2xb<gk!o;h6Sl-zkVZm`hTTyiMrr7EzxRdeeB1J}%avP{E80GrqD+w*(zD$%RlsO<cewHXGMA?!)nK-GB(=4-&!wk^I4;YUV{Nh9G?}USRzj@<K&>}~6BN#%LrTJLA$u}rA`kNY'
        'R~&!<Eb+1jAciNxD~2Z~hHaqH6&4lY{o{iJ;qbuVcu!S%S#@<;IXNS)gr-Tfzk|#NyMZGIHe-%~;yxk+_;Gri&qbYv4&*3S8y#x7f}V(@YNKd?$YIf{ZsdqUDHtFIqdw&hSJ2jTd}QU#J+`3hj%aaH'
        'p?jdJYM`{J$uVUb+wR}|;OOXsoBi9zOjBF<&b^&I*9U{w_jK;*;<o^PWq_ZDdkJXb3Azky0uTl#_?1uwpP(X&p=U%!Ymv23rU3b*rJ=>u#6zVu7??ibaPVc%85B9W{??{;<4L6{yT}>rF*F~;e{40G'
        '*Ee=YhjMc_G<W<c`ehJ;o`v^0C(tH?eg$A}P??{n)kt{yB>;B7g(!l;0T<$&y7GVv*|FG~{Bo&$A<#EF3!^McwuPwb%eg&xol#53t0iL%{egiVm}_X58=${mO8b`CQx`g17gFJGnT50RYaY9P?$I@P'
        'uFr?V#kWL{o;cJ~%SS)wNcNZx#(abv!4FT<*k*btGAy2#T<)cKVloY-fnAh%Vv?u;WFMjG)pH~DRWpyw;oVzmS}vcRi=P>L4Q$OD7)i~s)rWl5cmfHV!Ev`O!!cKcA~KRgTa#d}@|yT}*-Dm&^0Esw'
        'C3GbN>iS}_^RZ|w!p`vDs`q&2rs@NJUqg%XSn93&cONKR(XnQb$J<vNxvo0j@AddY4f1V=cdxG<YO|LQ=CghYoKuXxd7(hCNl5oR2-It-j6{$LM<2nYz|8oNPawIxCccdoXC(I(rQ}E|lQV+^GlL}I'
        'Nb|LW3&9J_J|yBVT}8LaigB@Wag2GQ=^_$I*p0@H{RgFoWNno-y`A+wpQp)JSyLlDoN~kVZHM-Tx|?@r&aDT7(OVbrPrJS4<z>b4)mx_5&J}6LL#-2D8sR}b+LurYu+Yk2N*XN8Ja8HpKSIdSuphLA'
        '&No?Xte1L0z4&01sZyc36t!BTCQb!d?W!^1M4KKicuVvmuDxyL%INu5PjA65Mgu!eV}#k9fYBp!!h&wOU?8z$0urU<j5E)yZJt=$a>PsI<jA;8Iu0YaXz)G_JPrMZfyl{Xr-R5qfIgjYx*SF#f&N;n'
        '-YSm^1?=kD)+jxiHdEUitSzihJ64MCjs8TR6Dn$-s%@IhtX>yTY-(?A?kqA(@tL`^S=mk3wRi1oLe%5KPCDeF5_Be*nx^7-PD`9T0?+0r97_<ST|E3H&ZK!UsTKoI2D;jNferJ`7!}#fCHW<U6+r^#'
        ';XFm`xJx6K;GK{!;|2B{z9ql)y8hO6zO=(iPg&EjDyP4yeTzSMeSdvhu&$xEJ@c^##vZu7xpbg1#Zo-JCAYACduRXkjdLBL#?G$BzyOKe7f$4+qLw6YkvblJn{+TYAy3rI$-!|g)y%6jKB8u&bNVN5'
        '+7-PIzcaG6;$LvtO>^7A7k_wwcy43#H^JiSMfW|emvd5aiLuBr`<Tqu_+d)L64W=xB1=U0WT>kGF#4NHit}<|!7VNJmUwN}Tt}WGBaM8jCE@!9zNEECnEi>qIc<^#(!0B*r@5luKh@eg<*%y@_O|Tq'
        'E%nuSJT<;jUr(s1Db$l$zP_zJY|wVs){c6;qqVi&T0^+KZGAcZwx`TlUhXXOMCYplHBC)5fvPLHRf~Bka4eU=ty1WxluuwU!Jz}RYrrD6!V7Yw3`w@e3M2wu?R^kmm0K~9i|L$A^sm+U;=W8{EbI=5'
        'gq@$rt=wzNvTH*ZWmlj`p|Ar>zN;mCcO_SXiRws1KgYxW!@?mx!9rO6HMJ8oKsY3kOXM;s^-jo$cY;Jx`Mh$x;+C~1qI*uPy9HkY%^yVr3-Ciev&U6(-v<u<+rl{YhW+X92+Pq&=!WRGkdkbAM875M'
        '{V&kHPzJj;0rq1w!(cfPmfDSt+{*y__l127Hif|+Ooj#S{sIo+Fx0C=wxEUnoga**VbJ>NNuU9$9}@G&s+Oi^yKr?(HNncsoYJy(9QyB;GH3K4lzbR!x(KbBiO#uLAsLJ-Bm>k!G$S);5>8oaj!R24'
        'i6vACIf>-<>L1B)yUTO5xmkG@$&jq4xuvz-?aDQr!=cJhr7=4_+i1wivq~C5&E7I#oeXnY548ROuEXC3Y>LspUa$$eL|$Agm?Nt^hvyb+5`)Z7Ll&1IF+#pHq0Cb1$D%@?tgj>&SXP-}cFHFx6M{U!'
        '&VfeBN-i%i&uX>i<QPraSy?7-r3^IomO@*3@c^!?tKs$8ke}CVH0X1(bkfTDfTyrTnOb41ZYFc$AdKL@3fe?vuq>`kBxwu%R9m2<n4l`aI1=XYF=wI!?BvR)=hs(OUJT>VQ1FBQ*D-YeA;NE9>Eb=;'
        '4&aV*HtSS$G2mifaf(0EgODk7n~qoW<hxDPUj1)R-*E@j^7g_8yc=qfp>-Fe!fI1OR~zADJU+Uz#J6|V#7jiZiwdvFFfGap(2)>4MC=0*MjudIFMlV{cz5uTNA5WG1esm52OI{gow#G<^!IKdQfId?'
        '1Ahzn5f}%1i-|ymc{Gm_U`WJI0Qx{SE$ZkjC6k=g_dWV|R#-b^Ma@9{f~S#euf)G`#gB`^X~{QCE~$W|sti>|dKy_^^+YZefdvX3Bigzgt}vWR*<P7KGI#n{)^!_;-+HTf<2viFfYO}MlR_AT4B|I0'
        'WEL80N^q4RwqM9bK#QpHfTt5*1+(J0JWsz{NZxV$z}VQ+dbK)J0-B~47{}-}b9yj`K_dM2^l9smL;-jyxxzaJMZ8GFDAhGyL%E=9KES4^JtlC-Cp17`Je*(&kxygE1zU{KvG5A$n8}j}dktX3f*T9!'
        '^76nmvgBFv&45#`O;bX)8GW$uQ?s7VR;G!O=?X%P5dDLaYFkknfHcVu%7Qz3JGa#O8(n!vPQTK-#;ms#=9JVnHprW&0@ds4g8lZKTJI}&+`-~yH$d-gfLT7;(G#)L-t%O=r2+0pN;}U!oJW1n+(yt|'
        'xMq&_C>c<OV-i0BYz)i;Sj%!v*~auVNxn3n&OilO&tPZ-{|<<2FLVYpw0J=L-qZEl50XyoOzs<JyW@__b=y|A4A@OxXZs4XuAnH_Ue3BlXVg1*58lJmxrE+93YaI6cUY|ES#%Dc#ZLnF<x>k4;W5H~'
        '6CBKXG=vc|`FT(wiWZst*lnvTD5$d)1_}xS=L!OaHow*CCy&(6k9C}ao;9@xZEObzcdIiqumpASI3|Pqs9$YRYbbj<h%j*YNHj6wRJr4&_6_&myP<u2ykq>{d*K(>l^<Spxct^z*@cXiov!egKugU>'
        'UlHQG)0G@nrEn+}$WA0_O<#tBBNIYS97g`W%rq`F)t4IEX}dP~0Kf<BB!|3&WoOHk#bSWKu^@Z$&3U;bR3(RmT7&td7JroaF0aq#W63M0Np7Rb=CjGQ@M5)PD1C)#WyWet*s|Ta(JDOUZ?bI5FW+X`'
        'ej$AS_&4BZ{QmHT3m35dexUe<h12*W?mb{8BiWF`=meqg-UI<}#9q7syJw?6-NCQ>_zOv8)WLLk#wP%LuR4<h;ViWQ_(uRd3()XxH+m1hjn@FIIcP$JNmj?!5=6d_DmLQ-%VIa4eQ*1A`X!<F@L#XB'
        'R2bjSO6kyhT<f)#(sAXiROiCITqb>KpO<ZJy?V)c8EPdTwdlmpZ`-yFO5Y8%cphk>Uan0wQfHBpQs!UudFkXd81Yc=ih_a_z56-`t=7TL9qo7B-PLvXUF{ur-__Z9*Ik`Sb!SmW8~uBZRLEmAkR_0t'
        '`6wM;;e@<gsBa&weFv$j^RBx)gxX2TnT4D2d)$Yp2sH!)Cbnz9gBrn0rimgA_8Ku0kaRWu1Olv)QZ#^3VS!$&$s|(}72%@Tmm8>iw7L?+PAsfirYF)=Z-|`%#An7wbX8?#Rl1S!HQlblw$`@RB4_uZ'
        '>A|qmqrFa3<{TfI-sUM8?py&vc%*Zv)Vb{nEK_LM7+}dscy5|}tOU%NtqBw%r%nl$WcnCj)__tZU}<F984-@vc8W0bqZ0HCUOjQ`0>a;2)9ow*%-RZF-D^aI4{dXn4t0(IUMo6>OFY}AhsK>{n(MS4'
        'XLxWL8axQ&^E!-=92J1A##{o^#D3sc3tzqD(STZ5NTpUa{oopYJ^C;Xzw-`EkEzSENwpM{kD3ZTNm9Y;Sd=T`2a?YH8-+06gYUe9!#k$9yQg4Ya%exu<Ttrrf~J&)MxRzmi8KZk%*f8{BVsAx&2p&>'
        'bnF_k?wII3;!g0GGA@;{VG1@l7Szk-&}N!Ejco5S?Mne1hpA^ABo4jc*NGN(JNd=^lIUVFeQZDeN5JJ0a)4!ZhVx^xKfj&xBMs5EI6v8w#KH~q_+9)Jd;`V26*R{<+UfKQka#mu8!5^LsvVw)PqZ*%'
        '*d}R+0*-jEfY+VJo+LQ^8gSadT_U(Fd<3{CMO?_+I@HVM;n$HJo9`q0KIR#+R>X1%O{;^Is#FEAB4M{)juDN0r9sL|2oVQjG)qy^9Zjm%`5a!OUT$R<oc{RZhfbf4M(CyY`RBh{^Hur_`te27i_g=x'
        'EMT;QB1Tl`#q(ZE=Y5gQQB6$P^M~%a=g{N5q!NPdU3dup0H`hj>(CV}CZ8?=Oeu0uo}R47{ZcZ!l~OX5B}l?dV&1Fgt$Z~Y#-oxwS<ydd?U6uLduGY8_1Wlcq~-S@V}^d+Ejwu7M8y{OvyZoFh>+7l'
        '6?*>fX$R8)SUL;E309d4chYYs2T&*K33e9X6p0RVvH(_aJXkRjlp>R)Y)w^iG8kQjjGG}}TUMaS*nz4Vd4GLfsJX7QzSCY<s4FTevRg^0gf#KE1C31~yCT#>5jz86^m)nVjW;op3^XI3qp~I;2S-+Q'
        'b?*+1+_h$CHqg^<cBkSDUw&1fDCEj1Qew%FGQ*r@UA3Wgd$4RpO=J5JjYVrPX!EtkzM`(r9(mx$Gb`@h_}P0LHonj?HrzHBGH5x+$bIFFn{V8E*XWbSwj8Rpey)5~t+UiKP+s9f^aR}dKojzPQ8%hV'
        'KV-*u)fMHYETc{<S4eoXa2zl>k7KcF1UM`1MH2$0rAgnC%1!vVD98B(AZe1TEr;mR5=<RJiy@L;1`=KhN7(e9QjAJ#JT=AkyxepZ@$bsT$V$Px7W=MG4GpfO-}jO6HAyZupMws;@3!vBZLG?-Pp(<F'
        'wyXDs3@zTlyDh73wwl(LdrGYN)<T`OxH{uxNl|s?#<8-l=7Qqxvcd7u&W80BpVKxu(gNFxc9djW@C&(B`DSaOIlD4?vnJzQuD__bLhytt62In{L%!J#D+>8yqu}<8hgvW9Qao5fzsqeGf~{jrXr-S5'
        'ea|~wQ90tp#_cV*s$y+J!<x#=0WN&`VH*4SZO#azUWV$?XM-skESHpEEQ>k(Dv(4fmrCSE$!Fu`vcpP{G*THp9E*tK6vWpxC4R1lm_xo#C?h(&fdFGM2M33S$AYGca-d61d3{BFex4~O%RpTmWw<P5'
        '@qUTJZuh~6F8(Z!(GcG@VUE+7x3qT0O^QSE`sylAW8dT$$E{d-<J9<#s)MrnGDl^3{f=#ePJ8X<DyO%k!ECRtYu-F0ca|6AnjD$B-o`;kaYxUp^&_%kkIj^upPt>-*<YX!xXRk?IAqVywPiZ;%;nHA'
        '*}{k1Fx}J42RXf!YHu5mOs<s6lt&TBH>HAp!&^#tSW4-$6)99$!YL$MQ!%ATD%pnJm_kWnwUAhCe{D@wxyS7)aaiiCb=k(ue04svXUN%dq5v)ty<L;IQS7_gx4>Pa$Gf_YkB*+`?mjWvy0N-?V{7X~'
        'Rn<g$MZeqKU(q}+UoQna%;B)-Ii%~A8&vBb-Ld1*_3U>?*DY(;o#^U1v2N`xUF*H;8XDGD4Yf*bjyAtP<Z?(mSCYT5u1Ak?A)t#E*-!;YU4b%gEK}fKm7IK#LMG*oiqjib3x!0vm3*3BN<K}WK$!_j'
        'nW4f$y$+*5ZB=DqMPWsGnWxlIlxNb}^tMzb(qe6lGDQVM%OzGdQAg9c#guWV<6rtB{wTqLhD+-v`&_QR$-2N~ugldt83=}bzHl(O(dXOf-Q{ny<h2b23a~vpFE88vn5%Cp5MTuYfvG-MpkZ@E{pNc3'
        '4>w)d<#n6gDf@w5TCGL{=pVyJ@y{rqn2?{+!jo`#mGo5%*oVF@6|YbFhOZj4@98fq>-UuPmBD{YsV6_*<H1Ku`^(GwOWE%Yt^%9OT~I*%yB~tix0zZ{pJ1sN)n4_7v&`@U<o*QZHqml&R2Fn2qSGyM'
        ';7Eygb6^R#H~9)C59v=kcI?2n;Z4!cM&;x;skern_9go^R&;Mrm9GX>!K~qUE+(0X6FSMuE`HTLzMEYl?A<K##uF#aR&hVOXb}Ls;3c;}-vxDdg5WzOY;1!etTpJeX~2@OUE>3-hwhy@_!{cpu*pdj'
        'flT&aij|uKTiO-fiq1`{eVKv0;@XsbDb1Ve<wrYn%d1pj{oPv!4|Ga5Or%c^$UF4WCnVM7<O=|+@s52C+>ts8c;%w4Ts?OZ=8czVDq3}_5=3H-j(o|5x8<2g7!Kd70Rz4}7qim}9P~~?LK3+#65~l$'
        'Tn-Nv6_&aRy+vMYeku95z0bkWhpSOIoGF}smK)_vV{!Nv&6Sn@bsC*cv(CRhr?H@*DQ8{md0kEudA_m0Z?pLe;D3RCD`Ym>76aKD>9bz1sR7sm0!YB=KHa07hbL#QijfDk2SfHOb-IMZ?xJjk1aYMn'
        'ISdQpdr2%AFxXM*j^Yo~y<eh>QmX`0tHg?|x*Q#`N~G0vo5)zrx(b>g+vIfUsckCPlTZ6qg9wBLMPGwu8|M@^WDZYF&P)uf->SSpR_quWFWIyC(L%4Y6f2ACHmw;_9or(mKKtdI@xhVp%C+lK_m0av'
        'jj5N6wF9*)w<-p>4K|17oUAl@PoYQuObVG<YzOHzup57J0b>Q-?`B_W2U#cK=fJw4+hNSPCio)da>ck3D-=FOOnEA1;P~h@z?U&!AA=`<&Y9;VTNBD9LSGYLKtUBOvLRc9inMBdfyS;jq$tfUZ#7+x'
        '!Gc|4g)xHBL&H1@_i)^<aJss7vU%5T)hVT~u(Vc}`pEs*Q-g1wYS^XJD*GKRd4aW6+lS>PE`Mouy{*4%!gPJYcc~0$+Xba?VvT-Y0z@S7OLBONoW?dQlt?j6cB5+gVxiBU03!xH8xU|l@o8xm1wFH9'
        '#8}+3tvYn}?5$rW-?jSEt!K}kz44}%p%FYvKX3J=k<iMUZX#b4K^`uj)1g%42o?gjlK3tO`BOaPuauC$LAtM%`0;a}7+h_u_CGW8%ri5;-}bF<ZF}Y!dM5YxTqbb%)#b8`d5}8s^S`G)pkCC%si5st'
        'Bs;I<aiz=WV;)JE+w$If@9jNvhW)<d%)LEl&h*@S27W_TjmX61aK&^l!Nk6ZBFDUx{PhB<0!yTlNwP!1j?s{FWGYo`Wnw!AEO3r&X(tBGNdYx^!ZUUkIGqKMqVMC^-xKcf8K=eKB<azqsh>FW$$h>P'
        'c(M;2=Th+x|8FY{v`kv>!_P!p@H2R7^X9iEC)vr`EKb9f5}WwE1Q7~V7Zp`Y_3d~n`cL@9tl0-2-1+^_EQaI>B)}EvrBY54t->z?@Ko0KKlA;a4?al#L^JTJo@=M{+bA5AAfM17LF{C^Q~`=G`O`Jz'
        'Q?}%+m`@H&dR2&kocP(3_hu;Lq)^6*$K{i5{^hBsW}bQ~`WAlm_!HA#{p$1+$HT-MF@WCVQt(-1MAs2rgUJ&U5Dk%ePqZy086#&OH*zu(>p4s#??IZ9$a_vgHuR1n5txes11m^~)~>~f_=VF_LBEy8'
        'zE8n)FQTX03iLLnrqlB<UKsyl7FUi*pI*ALyRpENWiV!zPISMQm6xBsW_WW>o+)$9icRe7eG4pK?Vu<Z2CcD8xMbf$;%C~6s;$*lHGVW2!Dm|@TOa+HKy1W&@So{d1szn+%4N<R>Q^Q^yVS8Px@id3'
        'TKXrd<Qq@kbaLxN7>W-?pZqiZ?quJ>4429okPfYRTARkPaBn9uY>6MkNw%(C<m@&5WP*#H`*ceMvz2^bcWVNe@RG&#>5$H*))vsXPoiJxVv+sT!nw1)eH&`(_w7;#9TsouecajTk8kU4#^sma?Q@n{'
        '^1cr=kS+WbERUCknM-0_UK2js2G#|r%yJ3Z3KNK!AT#tN9Q*!rItX`uB2AW>bdtGhi86`b>8a^UB^!#gv}_^`%Va@vs_WW{1(J)wvf?7KF-({w#>ZSKSTdBcxM3zpc<jYVF)_<T>)zkAVntKa$jBG*'
        '=T=51)TaD=lgVtxA;@YXui(K1nRv&j@Dn{v{v;WGy4vflCMntyd(#=qf-%iU8qUu>4OWUNm_?5EfC4W^-DIz9FZ(1SCo{NwYI!xrdWZV&uj4eF_PPfD@9QV9D*DG0zl>_3mJAezkt2VGt2|iBLZV>3'
        ';!aR6>rxC4^%AeEEE}XcaJ<8d@ef~(UXSm1<v8Y}m&31adNulSG>Vci)CV;RiXe;((GvF>u#9ZfVO&i(j`K(V82#hx8}S!TME{6YCtk<@8zp~+2&P7u>!R2>gATG`L?imi{tAz7S-eXN>u07!mg6dN'
        'VC;ou--_=%5xtE0<FDX5qSuFsXJ7K_CXkaSx%K!*+>fYCucY(Rv83~I36V~xD3N)PP9Ew##I2u$AHei|sB;VV(zWlJkXqi~&#j*&KJOQ~A$&Xc>uWEK9bO~0uQ?jzhRA*^sbToj)u08#;l<$5HQey+'
        'w^NVvdAyHC8eQqlj1?ow$h+p9egM@*|A(}C23q|t_x7ieZ$2;By7DvO+3;9X6E}SN^yp}EO;%cyfujdzXfV?W7~{P#xI8G;v<`9_L~c6+6^w;vxwl70PeTp&b1U$(+?yy3RnQvjJf^H7I(h_qmS|$s'
        'vjfvX8n<N~UKY^hC3~{LA--EuY&I85y7@tFMPJZnHrs-IQ2cqW3EvGG6^Z2kWZQYEziJ?~w@hHa%kOuQq%jyYkhmtl(^*^Vbo%{S8jaDY(PR;7o#a*m2fu}~&|PdzHIX$HbQ4$|>B@@eVwtd}_CyL;'
        '1RXCu!QjwRU_l#$psU@LV8WtHS6zc%t4>#?DA{N3<q4Ezahx`$j*CRys<){#wP|VtZsKZO*@fC1om$H^@zvbAOsFTjpf#w@(3@<n<c}Aihq)<yk$djb%qOe<VVuQHtzApXe*oNYkk1BwT1m=_yC~`G'
        'C>$B7*~Pmi*SeiT`zdUx9IPwe*Uo3J-#Re~pub*_<LQN$5?W<ZKMAewS}apztzIE)muOW8_4#$cvA6AS8@7a}0Pd-UT>LmnL3-3gDOHu31|pFNTaKf9gdjGzCd4F2gqVbkbX6*hogV9@aX(%>64^l='
        '3q)TouV_*=WR@CDCTEdtz+CBRf7@frDb@i$+Wanw*Irpg@V&H9g6}}-piX!x9>p5kd9^~$(~qMqj)}-fLprSE<89LeIYzm#KS7;?#hxm?u3*fnNy|&kR%WNy{H)AjD$jAIyNtQ29J#zzrH0B*;X?c}'
        '-t*~r<rHqkg+oIG^Gy5^*U624y7HM^E&hmU^EY7&eht4*Jh10EqN8g;MZXD;V9V(KQM#l4K9|W6KSMsPf9bdaI=-M%bmCpBqjzO;m6u-zu;Vxf{}dnlWX~AE={O$5In&b&CmDW?Q(cLZY{Qq<ldsIM'
        'zaT<R!U$jMrQRzs!Yw6^V{&{OLD7QGO-1`Nx!+yRAv=Y!^^|@=1BzY5AL56(Uwz8eEPwi;Ui{&I|95f?7Fxp<yZtP<f|j-Uyx4!N_aP_?xWwd!40w*<7MmUP%ars-idv{Sp@jQKDI(+^BRf2?dk(nx'
        'Md3aT7oh(T?$cpC{1~jPooE&vKy#pHPNOYoH?p8gR1T>M?nWSI60RNadn>x0z8wVEooEJfHqqy1v<I$RAa4#JEU1{)vKwl>9tBVt{F{cd1Y!@`h&)hgC%O)D_d*SG@HC0GQ<zu_rDzHucEFuSC|Q!!'
        'ejk0i6Yf?(?sbsg0#Dn~W;6`X)6mLxGyyde+_zGU+J*W^iJegUZnTd=ke)G!?QkWS?0~09sL2Ag?0_r5&_Z#aq@}x1FI)$pZv-~6=H8?l+>o=1mcAbHcT(62=nqMj1k94#jbSqZw3&c=(vOYso4na4'
        '(2%?(?KYz!dcPZJY`KEsI|U45luT~NL&s|R|5%D=jJNO*`HN-rZ}BGoz>EM+&7f~oLLP^d)RRKKaB%{De+K@+x{pY_(WB^F@cY~7heYo~zk^xf#7_9_!5&%%Nhv57nGtSn?;Qc{Swh=i5Zfc~?Z9^&'
        'eV@L4V)qWvC6b}&&;JJ`?Z}@',
    'logo':
        'c-rk<378bc+5W1k_u#%=SOgSA5EPUs9>m+AMn&-eMO4%z-cd=yZ}38+#xt5I0ledd;t`FCMv0<`il87M0&=L_hX~8D>~>ex-_<j-J4ek-S9SI5&g}N{#K7*dQ}y=y9re|B00e!oCH`C5@BG`Jdw162'
        'RjZeM_1=>=p4m%$kq`upkH3dt0CeDWQ<hZmglE_6hlh0(-*1G{7mO}Uy~oY-prejMDRUp{{)vgNY<b}{s}V{+LhV9y$}5#FWVS<DA|n~K9ryp{UDw`)vJt9G4|4GtGF_lZx%^>{`<+!|nghm-aHW@O'
        'fI;sGfo43zLtR=f9^OdGOgOfDfO5y-*&gQp$Q!*qHPHB^iZzD8-+CDNcwAO)yRwm#QY!;+tE(Hi-^T^~rS^?TO2oSDYpz-5{vVgSOAiOD5xRuOf?f+0=oooyzH>yQOPPe@5$lw3^u&8?qsd9Y@q`NQ'
        'aP`O41^;YBG7iUMcX7&f9%l2W8j-BAGXuA2;^;or{K-Z=8O5>J27Mfb$r%q;Ba*KF*kP%bevISf4UJw9AW}3v7>+_up4I4?TQE_>?@2l@((U^LZs-c~lE65+Nb+x5H0-b%h68qGj+yy2I8QfdHHmP^'
        'ynqU_2FZ~PSxpl7n*qU&sL3tm2sd0DkK`r<J96xPwZT#n;iCCw1UrIcgY|(3{K*`SoU&D|8|I-KqpsU1GX|uqY#(lzlqB%7K|+d<TJ-@9(Jd!%tWg|=mVCD%0*TS*hJkc{-AN5kxGflN8b|l{&2Df9'
        'MTCmKWt1C7a(F|dqy?jl6H){(7Fq~3EJ7A7GEYcB$p&`hw%~#g2q}PE*syLL5dJb0Al+YjPD7$3ffG38;Q;wrL-HjtylE(WCb2iiA<}Sg>{aFGkS$WjsmLK$I&uG};ZV|oyR#9J+IC!|(*2unO~7{d'
        'X(&h{C|RCKMY34V?(U7>FIl+k$F0#zSL&0Jk2Dl>L(tF+I8u+R%bvgCoWu8SQ-pw&mi0S%^wZ0t$>Z4>$v3uvhT#Gcc$wK5678$ryJkR1@;@s5<=x+LUzw;5zp`Q6C?e>vg|oCt_DgQ+<DqR4f{}aP'
        'bN`3kzqns&GISdEamVBEFB--%(L$G|amL-RF1)0vs6<S?GeAVJ>{lQ2?2bI;zibd%62sfl(gn)+>MNSKK&P|0NYp4^ygn-_ZT?t801`pRZ8FJrv3;a0Ta}^v-L9|jET<yIH?(d5=Eg!7%B0ib%Lapw'
        'JV#f+ueY;^x5F<*g>P;MypU?MU2FVG2Y>0J7{f8^G9&4*_X^)9N6>stie$U$@mBw3To&w?B{h}p-nZb9ByfC+ilf}VNTu4<g3b#vB5CuR3*MEq;Ev>THszJ4s%3#&&?zI5l+P{rqzeQeB|$*>&J$Gm'
        'L!k4DjK_6$Xn}h`7|M4fsz~P8zgCw+3-<ph!+Fu>_Y}Bn6BwFENY{d22t_(7;&>;$XHNOIMTPB3ri3DG{#QNjSa4m2peE%<7Pf3-n3ljuhfmY2+j3p*XVV)To8Mc|vW=k4=6DrJ>E<rF8OsQ_Sdtb='
        '$`=%LU7bjFW(kD6P@gyi4y#J5CWYNDV4vKAtKt=#!~YvZlUZ;}S~Y3&afK|~1SZ98ozd$3g8+$0aoXw<hkstkW*foGxSc!v(O{;Pz@W4~5VLz1u52S{9cOD8+qqZ3+8DubC!K8nzHnn{1O~*}8c}E+'
        '(AUGb!-g~m9EZPMxQw*myjlV=R^2Obu@-^L(omA|ZDj?Eqy^(@ZH>cU4}SPSn0%e~D(#$twc7+<s0EVplMHN>z>qXR+H69>o)Y7YHsvdtm~c=qd@M(j@}<QE>H#5W@?%XD(dKs<kvvhaL(^!<fdxuQ'
        '4Be}1tTtnYwwacaHXl=<N|M0QH8@hf*pT267%ZoxIDi(W*|y;P8t&NqAyah0FiT2F#<zDYOeJZ-A8U*@<-azizz7UWXKv0cOxd<-J1>}Ymk}ynDiv;<|GhAQjB_I$KEs^US#YhCl9Vqj%;+wL4`Um)'
        '`R(S&f}rhYdB!Cz$i_+t(EOMPQa;3>k4NBPX@u9|mlvXJBWSid3MAvzCbM%e>{lf#BC+{Ph3Jwa=om{5pnSQ};~R$m%Csco>sl0`1LX3CMuBwrRHMqvf-}>&l1CLFB?%l6GYQ&h0qM2IDwzjl^FJ4$'
        'k|c0qY_kp@Wp;xW+#@qLBL4svAdqLr<d5;=%!(X_zBZGIc0~c65^LKpxJJ8|VWuGTnM_Mkern+<Neg}-6+gx|nJ#m);Bpy|Hov>@l%xe?qd-#rEinuvg3j9|ryGaQMg=I^w?%<;_y@*q0EX8k=7#az'
        'dlj6yvEZ-Kt=jxK<C@Dt!{qflh1cZ5g8S`CTRfHa-;8UnG_|6I7)rC?sha)WWqx-ArbsC1B}x{Umc(%CxSMVj&rRbFGq1QTBs(S=4v#d12SNKSQoB8(@Ejm)#hx%YLf}<NX9Al~Y@FnvD%<BumE__g'
        'XdEu0Cfl7VWH%0WpGGCAYR%q}P}1QSG|IM#^R~?&ZyeI1%E<j}X;xaJl2p}_WL|2VoHZ&*4cWe361Zqok{X`m(bD7glZ{GJ)d6a`J{8GEC8<Nn7gJ@sQAz43$x%{Ia%7{DRCR#%txA>cMo&^hOJa!w'
        '<Q})JMkT2#+xN?qr19I|`XGIw3K@aZC8;Y8Ketgysw&Ckb~ptZlf<a+9U&trsk)*3n?f@-1m5KbgxPUDp>8zpcDqMmDM<pSa_7D<#f-qoQYBefg(3)-EMokJCL#JF2s&2Cl;l4O3P=k^bDQ#0!<22D'
        '(#5Xu+V^2pwuv&EO@>gF<ZUt~xua_VDM<q3U9xyZUns;6IYpu*DL<ufPKgBiJJeHHSB0psFm&E2Q<4SLD~-T=p7siPcn^XvQYl$T{gi53M>5(!L?kWQ&~C=J7D_TX!lg^2EqZKze~5CH&=V(4NgiJy'
        'O45S=ixGwLADf0p4-CC+nUcJ<Fq9-loww8sfp++iFxzceOJz#(!@}@?2s}|Ma5j56L^&hytV~I6D2RDM1P+PoVa9kxr||e8>fmK*`G*&Rk|Z!A-U2xMn(#DMy4&sR3qVOG_wNX``~^X~pHq=^_?!8!'
        'BoS`9EU`NwV*|q57J})rxW)HP^Il0>aAVTWY#w4%(t-zM*2d|V@07%-%QniA`4L`J(t-=6d6JjpyOJdEOv=V+h^{1t0n!E+&*!<>CUAJ_v^1N)8rrrHG+QgnrCOBdxl}|}O3nE8^3YV4G?|?7-TUOV'
        'k|gr!?skZ-WNrCqq62hRJ}XItTmB$x%p9gGDGvaNF4I;%6Y_R>FFnQ%2}?_2=tm1}7Ai)2@1#uLaP*<D2!f!=Dp^*3J_mP2hdw9Gq?A>m9W^jaEwJD&fnTN_az^<XVY!kP+{I<}oww($k|bzW+TlGm'
        '`*&CbvCv3q3UuDKQzCG2`f*Z>@7Ob>jmgeZ;se*V%ugkWaGTW`hwfb)j;LX@pDk;H$k@U8NlB7Cb1p}&B!PcQKR2{D7rN`yvyx_-DsHT)d-CUY-7X`f3*;+#X|@TxmU-&1%^wb9W0Lu_F+X8RK8|l7'
        'a9q~e>}#5v-xxyeH%bX9${Tv-pOQqxnww=byU3(9?@Ed+%(Nrb&dWa~X~C7*aO4hq-8e%KYW{sXSHb3!@(xIh+pnWE3y_TOGM)fxW$;~T9>y(*EGbMvkv|!x2tvj4nUnU#ZR?n4N)n?!)fru%n&fW7'
        'Qve8@k-@}K{;NE5fQU5yBH0-`%y73|{0Vb1NWdNWr6ffrw;vqco&D1&kOYp&<a6cQupoqs=KBMZ^7Tdo2?XBC^uaU~&oxZf=Q4jd3XTjj=t>eafU(S{(gAryNrc<1V$>&)>}{iSM4riZD!nF;l%xfJ'
        '_Tl=(I8te@;1Z*ryE78fUDgZvW3~}$yTLCZ&1QEKcqq#oq<mriv}I7xkkJN@hK?H;m2b;TNY^E=%%6VRh|FXDfpqtFq#<b|a7$K|l2@~N597=~j_%eCHPc3@_4=$TC9nEv-@$AJASwUGLS|ITRoPXF'
        '!#~a&9f>~Wl&grgZKRtFLQR%uw{eVbZksPicBxPjZI>kHn~*jOM)<LD)R;;R{TZT$qp8|NWcjjjc{IN2Rt4wB+$c49TM*f&y_zqKoU90>>m(ackyus~lHZfy|EFYYyzzy>Lo#B<9rgEVdDAKF6J;QO'
        '-XrkV<b#3avYjtIcV{aDxxI5xAk&PYOBYMd4<J8K2C||&sAv;-(r>_t@=x<bN4}(JY#9HkUBInj)NL1IzBNhv{6O+fWvl&N(9jlv`~81t-lRaErRb20@$bP@BtjjwFy{XNa7%tD$!^=#kQB{?gKbQV'
        'Tyzv(+#7k~|4e6&8Y3?a1|&kw*Z2>~yQ00aG(VK&HQZLRHM_e9V+fJYJIw%P|NNk2*;b|?+YWm_*tQTVUd*VHF1aEvl%xgss!-D57X{mv1;f+`Y4fM^!fa#IVH5Su5Xx3G4|e&5@oYuO=JWEy*bunH'
        'KP7F~)R17G_ABM1RAsmPP?7{*^^2s#X9n!?j$xYO3BdjFv-86xN4V7je@HUAt4~mqeF#+}WXMfk%&JM~zRC}h%;qB@C?Q`~C8SrCSnnK3V##uD3H1IxJCfAlHw2^xM!j}3rU)c6oJ?p$h$F0!AldaZ'
        '?$9j6;A4Y|7=cHX-2WJogX))(bQd%5s<WGcl#`{8iCW@JV!dNj(CuK<xk8zcLP`FiUMWcnT0P+|Yf(>xWy%ZAUd}}a_cSo_IRgUIg1|i*gmh)0K4tg0=nY!Lsa?fCk{Vw3`z>$Y;A+AYEScj<^~SL!'
        'fmwl2n++O-jLZ{3^+&A#<al(j`APEk>wdB0&5J$$*$!pmp^ok0y6X0F2<{YHFh<#AN3Rm=O*bVATEEC6u>yyGnr2mEDnrQ$lU63}WBrtKTZ@G6z%qfFtYlOJ$a*vg-hzV`)|e8?f1OU{c$xN12VOm4'
        '>NjgPS5$0R{`oUE9M>95z$g~+8!bW_%q0v;1p?=7uhsGn|0KPjAQHhCwP@R^taWij=FQZ5A!~sqkoBYsG)6F%$8RA^iWef5g=_z8s%nnFnVL9??7n)?1sVgH#2uC(DgVy;f>Go#x{jH;K)OgCQ|As4'
        'ffiGfoi|$DH|L^4;5a=?6M6Mx>RL$>Xg@Q>39gG_P#E6UCZxOIm+F|21ooUK?L6N)$2y0g0k$?FBg3NW7RRnjWrwoBcd8mId0yvqSo7wc{p!+g6X>!;x_pOyn%i|@)N_~4>9F?AUs#7q5<~f-G<u1#'
        '19OTbfky%mvW`dmVQ4cy-Rf<AS1uQZQKz4S5YjtD)RiNNaLM$vED+io<&u!M2O^|saN41ckVK+Kmz}{59+x|Z0-;uG^_|G*dI#5$15^a#d36S*!*W>VXTkOQK4eT6jjbCcDF*ITXRa5va!1ITQEUN}'
        'WZm@cBQTgc8MV9Ub4habQZG^?q{J>!zM`ZKlq81kTe5J#=HqfDE0}!60!p?3w+^!V5GkFLz4zXX94*X(A&Tif6{}@Km+D|Ji{%;`JF7#ny(~9KV)#%=vTgpTWX5q_%p4#v!iU%9@F6)_8G)nJ2ub+?'
        '$E6})2Loj>>aoK|%Q%}qkRu>pQ*y=~{sr{dog&+e?<mi)k|gjyKcXa*WDZ_2LH%vT%KCGmbWtjaGu+vQh2zz}7{K_JT(mh5<#LXaV6SY7VG5UwdAd2LN>T{6!~88d2W<{8>b_GcT;cFPLaD6OLKNJP'
        'oDy=XPX^e0boj4Wl*=iVpRlbR-Bk^gjR9Mg%UOxUU(<~UkWYpVBt~UFF}1!z4~uMsHXBlrWb7BYvo;vFUFW;?9{()#H!P-AD#g#3-4|hZSs%-k<ZpAQBnkZ8_rfXP5OyXkLakOSg)5?!htlz#xooE`'
        'd=2VXk{D-UUvFD*g=$fa7bYcey3GIiDrfDq3B0RRczQ~>uNa|HwQ@O!&GE8ju-qljS-}l~<5dV?^UK2p(t>ljV(D$96$pZ&Z)KDmk|PHQ<1f^JygytZF`32Gobex9M5LF%%Q7W-TW*x31!pLRS)L8`'
        '4HGy~EnHE1pJ2(3XAXZmC!&oonX70b!%aKH@Sf6(Wo&zFt{8zsC5|Lt-y$dB0oT+iYNR<~u8Y87s)U>rlMn=LH_DJaEEh@=XPCy9P9-%7m5?tfI^*=98k`W!ki{f(Q3Fq4uyO(KmbPKO*FLslxFW6('
        'pau8Itj!ZSU?g^ZNLvxe%JMK@>_oNoP=0bPOj12X`9hKdLhkP<X4f!Y)h$Fqc2$g@v3YUbdok=IbIGfEgl@N$3E-U(_Y2V%yHjmFPC`t=b;*~=T=Fx+mTd$bwsQ4+uY<xn9d=NQpHaT1Rs2z!z!aI1'
        '41L0luWr<-&w%jO^GDTYDv8sJ#fEHI4SdL=jqq3MK#D@>un5`w2c^RSV>|assM;lPxXh6ZyWobvAg-RKByMfOBIG5ignTMd`yptzNrq&|HSiWp(8}aII4nYze500s#@IkalC=IOvMBl0p(;rP&DN?j'
        '(tY0tge4$D6;G?Fox-FovTXiLs6bk9nucUEPJ4wF&-+yMw0e57$P!sBi}EE!;l>AEU^-1Vs=I}>oMRNzeb~a3F*z7|R!LlPd*2Z4HiFihHJnJscXbTuwEB)}94b}yAt+v&`Z~mf8xo>qpP?byq7iW0'
        'a0od-trmo`^=(t{wTLWwWb?a2RFVXq(U9!W!f2vgPSN+dM}m%+uq<)OKMqf{U7Ni|hmn-e3nyIBvx=#?KD&BITIgUnLgq+@*iJk9wDxqGX?hrMSGioy=FiLYp6iltmLYj`XiC!3>r3P{CbB{xWGBUT'
        'Q;Z#fh*Z*M%3ShmLsOCn&(&h2%^wV5O$2UJji1R|I=O4RTV`!u42zK%x>s?g1!M?$eF(MQsCGJZ_%Qi0r01g$3vQI_fogX!)I5-)<V@{Q!xk6Ib9ylBD|5-6J|Wp{0?+A{o`!L|iBMC;c2ntl@wqPf'
        'cQTj!+;Eg6f}&+wDw6TaF2>)j1tV3<<u<lUmt;m@vP?;aRE>eft(T693`N@@>uXhK{GqgBktRwWQo)S{ztxlMwAM0^nmL6l#vv<vA)FyxEpa3(I);Lz1yAV#8GH_iOgv_&5;8;iu<MflBttTsntg;9'
        'XsO6BTw9kyiiO#fAB{)`{V$D@hteq)L$}>pUZlH+V@<zV3~#DB;~7VKrE$q$3xkmahUj^bjPEjC+(+PmYSnp7BQvqfg0o~U`HxLPP?DDFi7doK8Up`PO!r~SN;4(cW9U^a5jW?65L|KsZ|O18eB(BZ'
        '_Eu~+<z#93k<KMQKZK(#lzy*kYyM<-IRqY5b;f_nGWC<d3o<47uz4We^Qf(BYYaEHRGTgrL1aRfB}jA0Ln*i+iV67fq2_jGRW^ZJ6f<;LRbPa&{LUj~j%4tutCClCqwcw8rdb>jYQ9=ET=8Z$JY1K2'
        'i>y%gS76>yzNBkw3>VoD<$O3lct~@}?Z9J9B%g!lbIm5{W_yDmRJ=qrpgSkKs*}3pW~R<30l7zomaTE!akF~Hg7Xv!>8q0ufwN^U`I=^iU2-C;wfDCR!^PSN&rwbH`JricM#^1sQAmOf+nV!qRixRB'
        '1p+52su<BzjQ9|_B8f|G8}Afr!8qLm;)zBLANJQHC*Jqj+Q|>Aq+O0}{;2W8#0y$LGQO#mNzo?gFse#Of5k_Ztm6vh^UX>&BIGkI(KcOZiv7=4jJ?Y0e!hSd9l<0n`OdBe*N=$%yHXn4`8uW9{2F9X'
        'HZbb5TQz?6o<AfIwEtP=lAmNuGkJmKgD2WrMw>akO)`?e<BEh#sF%w^_K!ksOC?%p44o!HX!viUoMh=Sru=J+OcJt7g=+k4KJgiNNaK>fZ-xji4A#gwoF~64R|`WoC#!2IPe=^#QtwkFq{DybcL4;>'
        'k-6k+P1L{(sU9}ho1K}0&|`R%_qmMk7{4NlXbM{>Kgyu<gHXGTiYdA-4t^tH7<${1#1%FmI3-;Oj(nd>Cu@p1;*Up%%{>NVYk0zv_Oa4rYJdedC=$}<clwqHxl8Wwi-XFPOUI6r<S>dl+@27LVmSOf'
        '61nhpzqlc3AIzjbi%_%gRjZSBC?w0Iamk+zJP#O#t>J09z)-#rb@y&(8L!+MM|$T_er3DF>j?iQ(;p#!r|8St{5gfs7x`@xmwd4mNT>*u{*y}tiF%#9L`7dDiAm&#M~?fh^I8T8?TDBeO<luCYk^{S'
        'Z07tz0Z0Nz%Utr^J%cDo0$rqIhs6guHWiVnNl_I!2`=^^6}?pUPcY;*d(t2wrB>Bs?mB{YKg-%_pA|qo5!iQyd~(3|3p{kIdc)kPJYN7$L?L}7N%qW2w)%8Asu)woFkR-7KcWw0y3y<o|GGWtJL-w~'
        'Y&q^x<ucQCMt1i=3!{(@hiBvem20z`o0Dt;zv8OtKIu|)(<;e(WG=b>RU*P|7D@dKkq#v&hWi}}Cwo6oZGVmSsfwt`U0w0w_`Qnx5tczhPF0rdtJFT9!0^<MV0^oFnru=6E3N4i$=G3tV9OKNqJ7Vw'
        'IJc7Xr(vWc5^>x&2m2*@w6w}xrUF5SII7)-HnvvdlIxN?vbcqAJ8c3dC-c#91elbsj>sy)kynKF8TR<8@PcQ6s@R0&;kT}9WGs1HJs@iHdlf(2b;*~?qU85!(gCB-<J=6!fBY^AW;J^~j^sExMi&M@'
        '{KZc310&#xq)J7~SCt_{XZ~K5s?|xA-Bm?WT5jO*S$aw`u?U*-b<NNr*G^gP{q2v5?*`%M0OGyQdT{o}y{#X)Z6|bBa`-fCAtQu*M46E41xFTKC!3O4QLbe(2|OD|EXKB9*g;TYz}1tNI!DOXMk3&L'
        'LhU}Rh+rSToxhk+lNfd0s#pj>nYvmL9AW`Nnn{YHZE`;K&ok~ltxSBcPigFoVI_tcaTLrhL+<-zTl~LvU&-+X)FgqwD96t}QCBMR#1+jtk<_kh9>ccId|+sK5)l)@jQwTLiSeAI{D)RJsG3B`f7kOs'
        '2NLN>9EZ==QIZynPcCj}PGqj__EFxo1A@+XT-v8d2BynQ3?&KIJ0@BPS}<DqP?I@DH|+=AD^rp+4N%qIzO)3^1=ER^OAwggeqr%bmmE+c0Tbb-%M*Tq6L``fLQR$_6Y@G8ag?`@ru+=`UxuOMcKHng'
        '<7=Z0?#X;-s^=0dedf3QOOwFF@QcJ&@02Yr4R&#3!6-#SGQOpQjyQTza)|?=(JG(7FB5QNHU3O2H48(J>b0c!z~4RVfw}zo%MWT24PZugot$+ilH&qV5?gbbY9R7Kt&c=tEtWMwTxe;${okZ$i3pgn'
        'p3@c#<F9(JyX1gNpIR(_VCCei4rx~NCSFW7R`jPpZn>q}9NG2Rs(b03kEKy^#;equ044UdbjA7Mch^V2v{|Idg9ZO!*F#bC$X(ob)Dw$5Fo$}dg`i}K;}}h(!f3iOAz#&uGl-$7wnXEq&s$H-%(eMn'
        '0a_k&(>rV3ziep}J!pT)5BDHNQ82CjE_`$af6n_X(aYK;VZs52vd!)Em85dJsUVk^a+h3Z4r*d^beEB12Q_uS-2ABjoA!){BZj@I<NBS)z??`gi%vi2e*Y&wd%Lk|?fbYoh%^4Wsx!`J5lvO%9!I3P'
        '<f}9yt8<dy|LV8?d{pxqYhuCK{Pje^LBuLu%;P47?s3Z9A8kq4*{9k%lAwcBn<G2?JZ)7XpHj*A5$choL@zL!kFxfin~pAu0{I|It{Qc{2D-9TyfXw%9=iS);=AonzH3G8yRGW0Pspd0o$>FRX$Q3}'
        '>FhA|p1TN|rZkA8jtAz}Xt@lYozm^of(!TyQQxSa`=cvfxqe_V#7)k0_-JiQvyWo@%>A%2`nFA;n(Xk;6<-a4R-0u0IIFVXiz3x^_r~POQv@dQE2F;A@96HxE!n@vyjk;`96m*xkbhHdAHS`WzPBY!'
        'T+zsrOxxJd=C?+z^3as>AJ>ijh7X7yAD`hiqfScB)jVB7c2bR>i7C24{C}BC?lNJN8p{#1jGv}KYy23>Pl$Sv_p>o6Dso@v$EFb#SsYsib!x4)`x}?(O4?1z?c<#TPyit1cN)q?@G{XBU^4zwq<I}e'
        'pQjAowBUUHQdIE!+H!GQtr@Opy_TuwjQ=N4`j`cOkO0Z}I<-l92|zM-+u0A#+8()f{a@6J>{7Y8b&86dz^;j^$luW2R2F1jqPeRpRa4i4)(^^Ea^)Q8c&p8r)8GA4=QAJtY#Wc}$BBjvQ&UtVna>Z2'
        's>r8!B&j7izwdL+_}Nm$)1kw@40cH*xgm%UeWD_eaegG@8=t$ppLZWK<e`Bcd=}ix#-^yqeeBhdQZod5UGV6<%E*oqboFF&zDO3|XH>vTA|!RmU70FYJKUgoiAIZlH~FfAaP6mj%8#{*QF1i&<>>43'
        '_RwR*gs*lbZSQ8SJy~;<yV9&`8L(JgI=$2D1g}KN#L6lb@nhJsDQDw|itN1or)J(335vTaW!FXpf5iOp=l2j_-21{Gc)Zm<Sxa51mdm+IzZI2Ok%wT6ya&4viGGdXY&cu;@xmg0V<{~@X$EK1Df~wi'
        'sgrs2dp9570cycSqCe-rsET~j{n5&KlP=g7;-{OqHor{EIsTt=WZXS}Whc5oH7%eRdfC!T*?B~T>*8pe8rig+$h`|f<^S6uj*HXA4K9m<X+ihuwap`5q_u!nd0VfV_kMLePd?Nl<l*Xse7W~gLoT}R'
        'j)x{ZJ^8h_r_K0c_UAJ{{&3oV-+AM?@pq27?7UM3^=el;rYiYXIYX3OnBIOWew77(m4%46mepw5uBY8SL!_uweE64>yguz{nCq=ZyvW`nF^##7XR=s~)gt68>h+J6S+(fq?`FLG;OOB8cZl6%5R6h>'
        'a;a?Jt|Hsg5V2^=jba{&_;2S^?)*sjmpeYb^VePAK{h(-MP3+N0ZXVTVXU9d>2QBrr_G}K9wUz<9_mD&$d}^WvMuvp{maOMTgC3^<01H?JUR3$l{-9fBjaQ&x_0%p_xn1Xbo&Rcf5~@!_#+z>Rgn{='
        '{oW~`OOS?SKdM*Rob5h`3Q%L-+4>Le9=bP5FrNgDm8ukGtH`#rl_KS*CLUj7V3rNO_5GjS)kKd^#Y=dVLnS#M8gVU*y6w{H`{|##P880{`A?19%iDa!dO{nSOYUytE`@Di=#kR6m+|V3sqX?s!R&C{'
        'EyqWXkLBOSvMCcepi`?WN&_7p`r{=&xX;dyZ$3=qI|%cGWVz&#TUq~tg`nB`l-EJ&6J=7<9|N<7&j(-o^77;gFxx%WD4%}S+f4=GW(3UTj}7*)ERwtAE+dXq*obU8n!{Jb1DTXORjaA@>m<H=(A6(~'
        'm-r?%=4V+jCKrT^XQp^<OYb{W@Zo&vXN$%RDrGybr<TI5OKLfTB_0?;WPZi;dr$LRqSLDwi!=G^33kfurVKohd(SWbyccw;mR=L^H42xBsR>z(Rwf)XOMlS<YE^T*cCCyi0G?TPL{;21gGLcPNzO;l'
        '8J6y{w>>`aYpLCK_;COI5G=SX5lH6nv*WB4hJER(*Czh94@vol=W;t57T;>eefVcOge>_s=Y*`mQe-fu2^znpQX_g);@e2-|0pW<Jb)J6c4V7GAje0FWaIA`G_(2$oLMJ?tf5ZY1pj?}BZ;8PuEa#q'
        '2}vVDFJjeEpJ8nrMhID7)<!Z}EspPLME)_JRfj<Gw4D)DQsNO5$4?Tl`BX^Ig;q43TllklL_FEbcS-Is9eS`1A@wE@g)jE}JO5RA3AJhtpWh<!k~nVE7-d6hN6@!!dW&T9qQ8Lp4N77HQvE`5sP8Mv'
        'c(YCU`n{4Rv$n50tyO;nP543fxpZR(^;CS4ob+3N9*4i<TT_Y4)tVU2uEUcEg<;Q~F$s<vi)F!|WM#=V|E&fgwVQtCLVH&C^Git#{b{VB4<DYaTM3*HrwI?OVI&;JWO;?3AoaM9>tO9>^^}obJ~{Dg'
        'ZJI|<+ame9DE<98<E$pGgrLQS)Lt)+&%R{I?`lFA@iS9VxUHT2W){T?>7_mY;!2Piudel~F#I<~97X3wjiMn`UQurespJ7!@Gx`rT{V9<RW1>f*4z#<zP+~EQPN=2;d6_$0=jq9UqYrEo0?`P?%Bn*'
        '`TSO?942sZZAJ^<P@B9$;KU^FhdIu{S_M;WHr8W83Vz%OzRk^;O3r6@lfYo1YvX*Qm9;adQA(kcxGd60!ci}mlPNMrY0Xtl<PVfGGw+A8b#44Q<p_F?8eAl!lNco9L{Jo0F$w?Xiv$21K3hky5o)qh'
        'FI*A5jIlFyZ166|92yK!hu`9xAvgk!1mUts7j0UZe2jKAYrJY>v_h+9NWEOnOWI1Rx35^cbndJfAH4gYS0_LF!Ygk~eSiAQFTY#2Bd(s`wzYkJ#y0yez`~Z4O%{swAz>`iFw07p>0$GWw33;SrP(;1'
        '+nW|mf9{^qqs};XK#z_sQz>J$D&P0e6VDwp;oXIsY1B`)HG9<mJ!ru%ffs8pTy6fh#5koL|5=l@a1?2S%A2!azwg?!2K8u@cmv|){1ETKI59z`ZLh(j|Mk_@$Uk<JKabJMzQKASx{@8&A0Tm(0Rn4D'
        'TouEj7FrdtST@Bh8$bRXcS~H8JSEY-0#}js6aB&-gRXdfS?v{r(nn4WM#;o}c}cAm<64xsN16dzpX7R8%9e)mV{nOp&wq*&auJU#ujHVsru-1QVo*Wy+(1Ys##@s*3t4bQ3`pC5L)K(MzO7Ek&o#vi'
        'MbT`2(xcydxA7`2(3%bb3VsQSZ`JMoDWPj>t*>tLC-rb7sK0V^X@_4BAVoJ?O4<C^kFFMi#QcBitATp>y^>Jyxig_@7=mVNqCHN(C?%RLhn`hE9a6TUG+>G@@;X7a`OQq8l(3!o$gMv$lR$qbp?}Jc'
        'r3t<!hId2`8fBZh>j@i1-FGtO0?r!^G!}|rdDOplh^Ci5FUYD6(N&WKUXE8_4*vvDa&p9O*VEM=xk}(4%GF71OPQHQ;a-5I=lGr6r;?`pJ54p2Jg?Q}PbW3_LhZa%m1{I9f>4=qx{pGf)yEFq-_-lj'
        '-Q3?;4TryP>1Z&Q{hueitXOqoyq4@d>FW<i>N9?vIw7n2njB$(-KF<=$)|jai#<!Hx6l=dq?edWRC`d@A!Lg+OxZJj+wcS=0p;o6a$m<Q#boFhUAk{eJm$-)>fL2vT}iXx_sZdlFy`%H49)MT@*^AW'
        'X?e6NCtbn*D7nk#4x>Yg5h`A)PROrt2s7E;S98dGKb{ct8eS=_K;&K~x1Re3o1C3wMH`!|0eMLnqr?GO(EM>f;?0EjrE+m!1Xm_=U8m7y<}=0|<w97tsu>D_kr7f}T;XFqOoY_@<4`0@9au7uW6e%j'
        'IaN7+X7k%ZA!J0C!GX*DC`yOF)!wIgyF?$J8c(MDG?R?P@PR5J8LKD{VUT#OuIW6>50W-tdbBT6x<7J#>ZBURtM)dy3xWnQbwWOE++-(iy!jjcIO*J00@+$NxpXX@$f>0CW&trdgbH3$zRYHJ|4@Mx'
        'JbB8`s$6uw6r{u%VT40w$vgqitv9!1w11U)xMEs}f*o@ypZBA1M2hc={RCV%ZAfH~2dbsN%F&J8rjep2lnH5eq((Yd0>9?V2D(2}_547HRN|r3fM=(%Ytpz=jP*Ci2aLLHS105`D<t11LAqOR@V7F-'
        'wwYJ$6TO3t)!usxY<ApZo6?0k)muDdCglCfgmn02q4_=uw%c!Msh7gPYsR?a%j4ywW#19ctjrKG)@nPOo{$|jsS;8&;t8LS!kswOe<nfX+GpFMcb>TUnoBRe@}`Mz%vwWv#>tTmA7Kti3&tv+4n>Oz'
        '0y%gPnWwP0q}rHB8c3!b8op~!V=5A%=0B)9k&Nx^7Piffz2$3F8*4;zkRrABS?H`+J(G5+munF6`P>lF-DcTV9$K2At$m*$jh}s^o)w@|zN2dip9(GUm9eUQj4@ISh@#3S`=i_lwzs|kPFRd|*!$-8'
        'f$(QcJu-fJE_|Pua8D1bTE(OfM_@2lPxo0;oD1J4w!+gxD(GW;Ye!?=I8JVT<?BUWojXDbCB7(}nrD;oE7##wUL@n2+UAask+BP*$TqDloiiXela+0vm<va8hoei$rr(D_Nr%lurc4b+eU#&8jP34`'
        'Gn*Zy<dtDiQe;`0Gd1Hi2stIEg!G0Ttu#+b$`+NF(oh(6RWFyL%KiQgyzfiQQ&P+%A;x6p4vqNPOpJ4jqf1Hm^yQe=kl&V=N^d}@-A0X^@pE$M`_xeKG}Dv}nunf9$k7_<KFgcr()X!xcMW%k&>GyB'
        'K7OXI!^QlJoD)(|vQL%CBR6xLLk$x0V&%8Y_|JPF40VCz?Iwdj4*!QS91$v-&(s5vf6ukaj@g^iugx8~DO=vsSRx&PGn7}xSoMBT7liZ%K31C&Zf5H=j7z&RJcFr+D_*M`LV7QLv?<}%AAT-f*D>m%'
        'LisUu1|+g{+EAx)g)MUlKQ%S<N>1z-1Vddt2)9~b!Uv*!oxz(s0tcyA@;m(ey6}B!-+hm@!I5ON>PUlPC5Bq5JL5kzs{>~|e$fYR3M$<!SoLITxT2?W{4A+Lye=LK4q6ioNtV=)Gx)oGNZlD{73B!m'
        'DUj~E_xgwj@Pb?%?*$7PBxLzE4MP62&P;Y3lEn{kZAIzI_1z|MbeD6px`Z&NUtJT@vp6u~XKrhel2U#fn9OuWsLgtfobflI?s4=A9(sSGMM{UWD~;mlD%-2o7eaN~9)~2}){T{1wLOcg9ygw9)>tCc'
        'WVw3$jD2Ncs2`8JjsxH4YDUNX;Tb&)I~{4pYGsp)OX}G7Nfd7wwSxOsl`b9G9hPZ{LikIknyNiEUEQ)yo$(aE16toEQp2e~82RjDz_f}daF&kAyS4rhGP(`e^IidEHVGG<KGs}k8FhQ28fN_0bLJ{O'
        '^JaBLxLyJ2$#?lpONB#`9!sw^)7o(zAQVF>3OkU}0|@HjBcN<LeCkdQu#_}sujjq{e0`mOvHonJ-a-jIem`|nRER~#Pw_Z0fnV~-Q6xkdk@^Gm^g&*PwEfBVyt6E6mf()XuZ=xew9O{<cJcM>!4U_y'
        'S)a3S7(eB|AAk1Q2UDMW;JOp{De=^pVHp1(H_Npn',
}


if __name__ == '__main__':
    main()
