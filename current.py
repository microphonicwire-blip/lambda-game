#!/usr/bin/env python3
# logic gate sandbox
import atexit
import base64
import colorsys
import functools
import hashlib
import io
import random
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
BRAND_W = 1100      # narrower windows leave the logo out of the top bar
TOPH = 44           # top bar height (circuit screen)
RPW = 248           # parts panel width, on the right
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


def local_path(path):
    if path == REPO_MAIN:
        return MAIN_LOCAL
    return os.path.join(APP_DIR, *path.split('/'))


HARD = False


def save_path():
    p = base_save_path()
    if HARD:
        return os.path.join(os.path.dirname(p), 'hard', os.path.basename(p))
    return p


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


# ---------------------------------------------------------------- themes
THEMES = {
    'dark': dict(
        BG=(11, 19, 36), GRID=(21, 35, 58), GRID2=(29, 48, 80),
        PANEL=(13, 22, 40), PANEL_LINE=(44, 72, 118),
        PART_BG=(17, 27, 48), PART_LINE=(74, 112, 172),
        TEXT=(214, 228, 248), TEXT_DIM=(104, 130, 170),
        ON=(72, 210, 255), OFF=(62, 156, 100), FLOAT=(150, 170, 205), SHORT=(232, 72, 72),
        SEL=(255, 208, 80), ACTIVE=(22, 64, 96), LAMP_ON=(255, 226, 120),
        SEG_OFF=(27, 40, 68), SEG_DEFAULT=(240, 245, 255), PREVIEW=(150, 190, 235),
        HDR_LOGIC=(92, 70, 160), HDR_INPUT=(176, 112, 38), HDR_OUTPUT=(28, 128, 140),
        HDR_MEM=(160, 58, 120), HDR_CHIP=(50, 112, 190), HDR_TEXT=(255, 255, 255), DIM=(0, 0, 0),
        CARD=(19, 31, 54), CARD_HI=(27, 45, 76)),
    'light': dict(
        BG=(234, 240, 248), GRID=(214, 223, 236), GRID2=(196, 208, 226),
        PANEL=(222, 230, 242), PANEL_LINE=(140, 162, 196),
        PART_BG=(250, 252, 255), PART_LINE=(84, 114, 166),
        TEXT=(20, 32, 54), TEXT_DIM=(112, 126, 152),
        ON=(0, 118, 214), OFF=(34, 140, 80), FLOAT=(96, 110, 142), SHORT=(212, 52, 52),
        SEL=(226, 140, 0), ACTIVE=(206, 230, 250), LAMP_ON=(255, 200, 40),
        SEG_OFF=(214, 222, 236), SEG_DEFAULT=(20, 30, 50), PREVIEW=(70, 110, 170),
        HDR_LOGIC=(132, 112, 206), HDR_INPUT=(222, 150, 60), HDR_OUTPUT=(60, 164, 176),
        HDR_MEM=(200, 100, 166), HDR_CHIP=(70, 130, 210), HDR_TEXT=(255, 255, 255), DIM=(20, 30, 50),
        CARD=(246, 249, 253), CARD_HI=(232, 240, 252)),
}


def set_theme(light):
    globals().update(THEMES['light' if light else 'dark'])


set_theme(False)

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
ICON_TXT = {'SOURCE': 'ON', 'CLOCK': 'CLK', 'GAS IN': 'GAS', 'GAS OUT': 'GAS', 'LAMP': '', 'GATE': 'GATE',
            'SR LATCH': 'SR', 'NV LATCH': 'NV', 'TOGGLE': 'T', 'DELAY': 'DLY', 'EXTENDER': 'EXT',
            'LABEL': 'Aa'}
S_ALIAS = {'BTN': 'BUTTON', 'SW': 'SWITCH', 'LED': 'LAMP', 'SEG': '7SEG', 'CLK': 'CLOCK'}
HELP2 = [('enter', 'compile / build'), ('drag from panel', 'add a part'), ('pin to pin', 'draw a wire'),
         ('drag background', 'box select'), ('ctrl+click', 'add to selection'), ('ctrl+c x v a', 'copy cut paste all'),
         ('del', 'delete'), ('g', 'make a chip'), ('u', 'open a chip'), ('ctrl+s', 'save chip (asks a name)'),
         ('drag chip to panel', 'save it as a chip'),
         ('wheel', 'zoom'), ('rmb drag', 'pan'), ('home', 'reset view'), ('rmb click', 'delete'),
         ('double-click', 'rename'), ('space / n', 'pause / step'), ('up / down', 'speed'),
         ('l', 'light / dark'), ('tab', 'kiwi utopia'), ('` (backtick)', 'script panel'),
         ('ctrl+enter', 'run script'), ('ctrl+f', 'search parts'), ('f5', 'check for update')]
S_HELP = [('on NAME', 'switch on'), ('off NAME', 'switch off'), ('toggle NAME', 'flip a switch'),
          ('press NAME', 'press a button'), ('wait 10', 'ticks (or 0.5s, 200ms)'),
          ('', ''), ('NAME', 'a label you gave a part'), ('', 'or KIND#n, like SWITCH#1'),
          ('# comment', 'NAMES tab lists them all'), ('', ''),
          ('one step per line, top to bottom,', ''), ('a wait pauses the macro.', '')]
RUN_KEYS = {pygame.K_SPACE, pygame.K_UP, pygame.K_DOWN, pygame.K_l, pygame.K_t,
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
WIDGET_KINDS = ('SWITCH', 'BUTTON')     # these draw a little control in the body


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
                           'get the real one from Max, Keaton Technologies']):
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
        pygame.draw.rect(surf, col['bg'], rect, border_radius=8)
        old = surf.get_clip()
        surf.set_clip(rect.inflate(-2, -2).clip(old))
        gx = rect.x + self.gutter
        pygame.draw.rect(surf, col['gut'], (rect.x, rect.y, self.gutter, rect.h), border_top_left_radius=8, border_bottom_left_radius=8)
        sel = self.sel_range()
        for r in range(self.scroll, min(len(self.lines), self.scroll + vis + 1)):
            y = rect.y + 4 + (r - self.scroll) * self.LH
            line = self.lines[r]
            if r == self.run_row:
                pygame.draw.rect(surf, col['run'], (rect.x + 2, y - 1, rect.w - 4, self.LH), border_radius=4)
            elif r in self.err:
                pygame.draw.rect(surf, col['errbg'], (rect.x + 2, y - 1, rect.w - 4, self.LH), border_radius=4)
            elif r == self.cy and self.focus and not sel:
                pygame.draw.rect(surf, col['cur'], (gx, y - 1, rect.w - self.gutter - 2, self.LH), border_radius=4)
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
            pygame.draw.rect(surf, col['dim'], (rect.right - 5, ty, 3, th), border_radius=2)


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
        self.gas_opts = dict(vol=0.7, mute=0, smoke=1, gpu=0, big=0)      # kiwi utopia settings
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
        self.ui = font('sans', 14)
        self.ui_b = font('sansb', 14)
        self.ui_s = font('sans', 12)
        self.ui_h = font('sansb', 17)
        self.edf = font('mono', 13)
        self.edit_field = 'title'
        global FONT
        FONT = self.font
        self.light = False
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
        # every wire gets its own hue, brightness still says on / off / floating
        pa, ia, pb, ib = w
        key = (pa.gx, pa.gy, ia, pb.gx, pb.gy, ib)
        ck = (key, state, self.light)
        c = self.tint_cache.get(ck)
        if c is None:
            hue = (zlib.crc32(repr(key).encode()) % 997) / 997
            if self.light:
                l, sat = {'on': (0.38, 1.0), 'off': (0.66, 0.55), 'float': (0.45, 0.25)}[state]
            else:
                l, sat = {'on': (0.62, 1.0), 'off': (0.38, 0.65), 'float': (0.64, 0.28)}[state]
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
            version=2, made_by=AUTHOR, rate=self.rate, light=self.light,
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
            self.light = bool(data.get('light'))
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
            set_theme(self.light)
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
        pygame.draw.rect(surf, PANEL, box, border_radius=12)
        pygame.draw.rect(surf, PART_LINE, box, 1, border_radius=12)
        self.label(surf, 'name your chip', TEXT, (box.centerx, box.y + 26))
        pygame.draw.rect(surf, BG, field, border_radius=8)
        pygame.draw.rect(surf, SEL, field, 1, border_radius=8)
        caret = '_' if (pygame.time.get_ticks() // 400) % 2 == 0 else ' '
        t = self.font.render(self.font.tail(nb['text'] + caret, field.w - 20), True, SEL if nb['fresh'] else TEXT)
        surf.blit(t, (field.x + 10, field.centery - t.get_height() // 2))
        mp = pygame.mouse.get_pos()
        for r, lab, hot in ((cancel, 'cancel', False), (ok, 'save', True)):
            pygame.draw.rect(surf, SEL if hot else CARD_HI if r.collidepoint(mp) else CARD, r, border_radius=8)
            self.label(surf, lab, BG if hot else TEXT, r.center, r.w - 12)

    def write_chip(self, p, name):
        safe = ''.join(ch if ch.isalnum() or ch in '-_' else '_' for ch in name).strip('_') or 'chip'
        d = json.loads(json.dumps(p.defn))
        d['name'] = name
        p.label = name
        self.dirty = True
        d['made_by'] = AUTHOR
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
        out = [(l, True) for l in wrap(self.font, u.message or 'new version of the game', width)[:3]]
        for para in (u.body or '').split('\n'):
            para = para.strip()
            if para:
                out += [(l, False) for l in wrap(self.font, para, width)]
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
        elif k == pygame.K_l:
            self.light = not self.light
            set_theme(self.light)
            self.reset_caches()
            self.dirty = True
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
        pygame.draw.rect(surf, PANEL, tr, border_radius=10)
        pygame.draw.rect(surf, SEL, tr, 1, border_radius=10)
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
        for i in range(i0, i1 + 1):
            major = i % 4 == 0
            if step < 9 and not major:
                continue
            x = round(VX0 + (i * C - CAMX) * ZOOM)
            pygame.draw.line(surf, GRID2 if major else GRID, (x, work.y), (x, work.bottom))
        j0 = int(CAMY // C)
        j1 = int((CAMY + work.h / ZOOM) // C) + 1
        for j in range(j0, j1 + 1):
            major = j % 4 == 0
            if step < 9 and not major:
                continue
            y = round(VY0 + (j * C - CAMY) * ZOOM)
            pygame.draw.line(surf, GRID2 if major else GRID, (work.x, y), (work.right, y))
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
        rad = max(2, sc(5))
        if k in ('DISPLAY', 'TOUCH'):
            pygame.draw.rect(surf, p.rgb if p.glow > 0 and p.rgb else PART_BG, r, border_radius=rad)
            pygame.draw.rect(surf, SEL if editing else (ON if p.flash > 0 else PART_LINE), r, 1, border_radius=rad)
        else:
            body = PART_BG
            if k == 'LAMP' and p.glow > 0:
                body = LAMP_ON
            elif k == 'SOURCE' or (k == 'SWITCH' and p.on) or (k == 'BUTTON' and p.flash > 0) \
                    or (k in ('CLOCK', 'SR LATCH', 'NV LATCH', 'GATE') and (p.out and (k != 'GATE' or p.drive))):
                body = ACTIVE
            pygame.draw.rect(surf, body, r, border_radius=rad)
            hdr = pygame.Rect(r.x, r.y, r.w, hdrh)
            pygame.draw.rect(surf, cat_color(k), hdr, border_top_left_radius=rad, border_top_right_radius=rad)
            if txt:
                text = self.label_text(p)
                if text.strip():
                    t = tiny.fit(text, SEL if editing and self.edit_fresh else HDR_TEXT, r.w - sc(6), 0.6)
                    surf.set_clip(hdr.inflate(-4, 0))
                    surf.blit(t, t.get_rect(center=hdr.center))
                    surf.set_clip(None)
            pygame.draw.rect(surf, SEL if editing else PART_LINE, r, 1, border_radius=rad)
            cx, cy = r.centerx, r.y + hdrh + (r.h - hdrh) // 2
            if k in DESC_KINDS and txt:
                text = self.desc_text(p)
                widget = k in WIDGET_KINDS
                if text.strip():
                    if widget:
                        cy = r.bottom - sc(10)
                    room = r.bottom - (sc(18) if widget else sc(4)) - (r.y + hdrh + 3)
                    lh = sc(12)
                    lines = wrap(desc, text, r.w - sc(10))[:max(0, room // lh)]
                    col = SEL if p is self.editing and self.edit_fresh else TEXT_DIM
                    surf.set_clip(pygame.Rect(r.x + 2, r.y + hdrh, r.w - 4, r.h - hdrh - 1))
                    for li, line in enumerate(lines):
                        t = desc.fit(line, col, r.w - sc(10))
                        surf.blit(t, t.get_rect(midtop=(r.centerx, r.y + hdrh + sc(2) + li * lh)))
                    surf.set_clip(None)
            if k == 'SWITCH':
                track = pygame.Rect(cx - sc(12), cy - sc(5), sc(24), sc(10))
                pygame.draw.rect(surf, TEXT_DIM, track, 1, border_radius=sc(5))
                kx = track.right - sc(10) if p.on else track.x + sc(2)
                pygame.draw.rect(surf, ON if p.on else TEXT_DIM, (kx, track.y + sc(2), sc(8), sc(6)), border_radius=sc(3))
            elif k == 'BUTTON':
                b = pygame.Rect(cx - sc(10), cy - sc(5), sc(20), sc(10))
                pygame.draw.rect(surf, ON if p.flash > 0 else PART_BG, b, border_radius=sc(4))
                pygame.draw.rect(surf, TEXT_DIM, b, 1, border_radius=sc(4))
            elif k in ('GAS IN', 'GAS OUT') and txt:
                t = tiny.fit(f'link {p.pidx + 1}', TEXT_DIM, r.w - sc(12))
                surf.blit(t, t.get_rect(center=(cx, cy)))
            elif k in ('CLOCK', 'DELAY', 'EXTENDER') and txt:
                n = (PERIODS if k == 'CLOCK' else DPER)[p.pidx]
                t = tiny.fit(f'{n} ticks', TEXT_DIM, r.w - sc(12))
                surf.blit(t, t.get_rect(center=(cx, cy)))
            elif k == 'PIN':
                a = sc(7)       # little arrow, signals always go left to right through a pin
                pygame.draw.polygon(surf, ON if p.on else TEXT_DIM,
                                    [(cx - a, cy - a), (cx + a, cy), (cx - a, cy + a)])
            elif k == '7SEG':
                self.draw_7seg(surf, p, r)
            elif k == 'SCOPE':
                scr = pygame.Rect(r.x + 4, r.y + hdrh + 3, r.w - 8, r.h - hdrh - 7)
                pygame.draw.rect(surf, BG, scr)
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
                    pygame.draw.lines(surf, ON if tr[-1] else TEXT_DIM, False, pts, 1)
                pygame.draw.rect(surf, PANEL_LINE, scr, 1)
            elif k == 'CHIP' and p.inds:
                self.draw_chip_body(surf, p, r, hdrh)
        # pins
        small = k in ('DISPLAY', 'TOUCH')
        o, i_ = (sc(7, 3), sc(3, 2)) if small else (sc(9, 4), sc(5, 2))
        for i in range(len(p.d['pins'])):
            q = p.pin_pos(i)
            pygame.draw.circle(surf, BG, q, o // 2 + 1)
            pygame.draw.circle(surf, pcol(p, i), q, max(2, i_ // 2 + 1))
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
            dh = max(130, min(self.dock_h, H - TOPH - 150))
        return dict(W=W, H=H, rp=rp, top=pygame.Rect(0, 0, W, TOPH),
                    right=pygame.Rect(W - rp, TOPH, rp, H - TOPH),
                    work=pygame.Rect(0, TOPH, W - rp, H - TOPH - dh),
                    dock=pygame.Rect(0, H - dh, W - rp, dh) if dh else None)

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
        pad, gap = 10, 8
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
        key = (k, w, h, self.light, id(cd))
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
            tx = ICON_TXT.get(k, k if k in GATES else '')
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
        for act, lab, kind, w in (('help', '', 'help', 34), ('theme', '', 'theme', 34), ('script', '' if compact else 'Script', 'toggle', 34 if compact else 88)):
            rx -= w
            b.append((pygame.Rect(rx, y, w, h), act, lab, kind))
            rx -= 6
        return b

    def do_action(self, act):
        global CAMX, CAMY, ZOOM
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
        elif act == 'theme':
            self.light = not self.light
            set_theme(self.light)
            self.reset_caches()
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
        if self.light:
            return dict(bg=(251, 253, 255), gut=(236, 241, 249), run=(196, 224, 246), errbg=(250, 214, 214),
                        cur=(240, 245, 252), sel=(176, 206, 240), dim=(140, 152, 176), err=(205, 50, 50),
                        cmt=(130, 144, 168), cmd=(0, 100, 190), str=(170, 110, 0), num=(200, 100, 20),
                        kw=(20, 140, 80), name=(30, 42, 66), caret=(20, 30, 50))
        return dict(bg=(9, 15, 28), gut=(13, 22, 40), run=(26, 66, 98), errbg=(70, 28, 36),
                    cur=(15, 26, 46), sel=(38, 82, 136), dim=(86, 108, 146), err=(240, 100, 100),
                    cmt=(92, 116, 150), cmd=(100, 200, 255), str=(240, 200, 110), num=(255, 170, 90),
                    kw=(120, 225, 160), name=(214, 228, 248), caret=(214, 228, 248))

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
                self.dock_h = lay['H'] - e.pos[1]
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
        cx, cy = r.center
        if name == 'play':
            pygame.draw.polygon(surf, color, [(cx - 5, cy - 7), (cx + 7, cy), (cx - 5, cy + 7)])
        elif name == 'stop':
            pygame.draw.rect(surf, color, (cx - 6, cy - 6, 12, 12), border_radius=2)
        elif name == 'pause':
            pygame.draw.rect(surf, color, (cx - 6, cy - 6, 4, 12), border_radius=1)
            pygame.draw.rect(surf, color, (cx + 2, cy - 6, 4, 12), border_radius=1)
        elif name == 'step':
            pygame.draw.polygon(surf, color, [(cx - 6, cy - 6), (cx + 3, cy), (cx - 6, cy + 6)])
            pygame.draw.rect(surf, color, (cx + 4, cy - 6, 3, 12), border_radius=1)
        elif name == 'minus':
            pygame.draw.rect(surf, color, (cx - 5, cy - 1, 10, 2), border_radius=1)
        elif name == 'plus':
            pygame.draw.rect(surf, color, (cx - 5, cy - 1, 10, 2), border_radius=1)
            pygame.draw.rect(surf, color, (cx - 1, cy - 5, 2, 10), border_radius=1)
        elif name == 'help':
            t = self.ui_b.render('?', True, color)
            surf.blit(t, t.get_rect(center=r.center))
        elif name == 'theme':
            pygame.draw.circle(surf, color, (cx, cy), 7, 2)
            pygame.draw.rect(surf, color, (cx, cy - 7, 8, 14))
            pygame.draw.circle(surf, color, (cx, cy), 7, 2)
        elif name == 'script':
            pygame.draw.lines(surf, color, False, [(cx - 5, cy - 5), (cx - 10, cy), (cx - 5, cy + 5)], 2)
            pygame.draw.lines(surf, color, False, [(cx + 5, cy - 5), (cx + 10, cy), (cx + 5, cy + 5)], 2)

    def draw_btn(self, surf, r, label, kind, mp, active=False, icon=None):
        hov = r.collidepoint(mp)
        if kind == 'primary':
            fill, line, txt = (OFF if self.running else ON), (OFF if self.running else ON), (8, 16, 30)
            if hov:
                fill = tuple(min(255, c + 24) for c in fill)
            pygame.draw.rect(surf, fill, r, border_radius=8)
            self.draw_icon(surf, 'stop' if self.running else 'play', pygame.Rect(r.x + 8, r.y, 22, r.h), txt)
            t = self.ui_b.fit(label, txt, r.w - 42)
            surf.blit(t, t.get_rect(midleft=(r.x + 34, r.centery)))
            return
        if kind == 'label':
            t = self.ui.fit(label, TEXT, r.w - 4)
            surf.blit(t, t.get_rect(center=r.center))
            return
        on = active or kind == 'seg_on'
        pygame.draw.rect(surf, ACTIVE if on else (CARD_HI if hov else CARD), r, border_radius=8)
        pygame.draw.rect(surf, ON if on else (PART_LINE if hov else PANEL_LINE), r, 1, border_radius=8)
        col = ON if on else TEXT
        if icon:
            self.draw_icon(surf, icon, pygame.Rect(r.x, r.y, 26 if label else r.w, r.h), col)
        if label:
            t = self.ui.fit(label, col, r.w - (36 if icon else 12))
            surf.blit(t, t.get_rect(center=(r.centerx + (10 if icon else 0), r.centery)))

    def draw_top(self, surf, lay, mp):
        top = lay['top']
        pygame.draw.rect(surf, PANEL, top)
        pygame.draw.line(surf, PANEL_LINE, (0, top.bottom - 1), (top.right, top.bottom - 1))
        if lay['W'] >= BRAND_W:
            draw_brand(surf, top)
        for r, act, label, kind in self.top_buttons(lay):
            icon = {'pause': 'pause', 'step': 'step', 'minus': 'minus', 'plus': 'plus', 'help': 'help',
                    'theme': 'theme', 'toggle': 'script'}.get(kind)
            active = (kind == 'pause' and self.paused) or (kind == 'toggle' and self.dock_open) \
                or (kind == 'help' and self.help_open)
            self.draw_btn(surf, r, label, kind, mp, active, icon)
        if self.runner.active:
            st, col = 'script running', SEL
        elif self.running:
            st, col = ('compiled' if self.cmp else 'running'), ON
        else:
            st, col = 'build mode', TEXT_DIM
        if self.paused and self.running:
            st, col = st + ' · paused', SEL
        for r, act, label, kind in self.top_buttons(lay):
            if act == 'rate+':
                room = min(q.x for q, a, _, _ in self.top_buttons(lay) if a in ('script', 'theme', 'help')) - r.right - 24
                if room < 50:
                    break
                s = self.ui_s.fit(st, col, room)
                surf.blit(s, (r.right + 14, top.centery - s.get_height() // 2))
                break

    def draw_right(self, surf, lay, mp):
        rp = lay['right']
        pygame.draw.rect(surf, PANEL, rp)
        pygame.draw.line(surf, PANEL_LINE, (rp.x, rp.y), (rp.x, rp.bottom))
        t = self.ui_h.render('Parts', True, TEXT)
        surf.blit(t, (rp.x + 14, rp.y + 8))
        search, area = self.pal_geom(lay)
        pygame.draw.rect(surf, BG, search, border_radius=8)
        pygame.draw.rect(surf, ON if self.search_focus else PANEL_LINE, search, 1, border_radius=8)
        if self.search or self.search_focus:
            s = self.ui.render(self.ui.tail(self.search, search.w - 26) + ('|' if self.search_focus and (pygame.time.get_ticks() // 450) % 2 == 0 else ''), True, TEXT)
        else:
            s = self.ui.fit('search · Ctrl+F', TEXT_DIM, search.w - 20)
        surf.blit(s, (search.x + 10, search.centery - s.get_height() // 2))
        rows, total = self.pal_clamp(lay)
        old = surf.get_clip()
        surf.set_clip(area.clip(old))
        for row in rows:
            r = row['rect'].move(area.x, area.y - self.pal_scroll)
            if r.bottom < area.y or r.top > area.bottom:
                continue
            if row['t'] == 'hdr':
                col = TEXT_DIM
                arrow = [(r.x + 6, r.centery - 3), (r.x + 14, r.centery - 3), (r.x + 10, r.centery + 3)] if row['open'] \
                    else [(r.x + 7, r.centery - 5), (r.x + 7, r.centery + 5), (r.x + 13, r.centery)]
                pygame.draw.polygon(surf, col, arrow)
                s = self.ui_s.fit(row['cat'], col, r.w - (130 if row['cat'] == 'CHIPS' else 56))
                surf.blit(s, (r.x + 22, r.centery - s.get_height() // 2))
                n = self.ui_s.render(str(row['n']), True, col)
                if row['cat'] == 'CHIPS':
                    b = pygame.Rect(r.right - 74, r.y + 2, 74, r.h - 4)
                    pygame.draw.rect(surf, CARD_HI if b.collidepoint(mp) else CARD, b, border_radius=6)
                    pygame.draw.rect(surf, PANEL_LINE, b, 1, border_radius=6)
                    s2 = self.ui_s.fit('save chip', TEXT, b.w - 10)
                    surf.blit(s2, s2.get_rect(center=b.center))
                    surf.blit(n, (b.x - n.get_width() - 8, r.centery - n.get_height() // 2))
                else:
                    surf.blit(n, (r.right - n.get_width() - 4, r.centery - n.get_height() // 2))
                continue
            hov = r.collidepoint(mp) and area.collidepoint(mp)
            pygame.draw.rect(surf, CARD_HI if hov else CARD, r, border_radius=10)
            pygame.draw.rect(surf, cat_color(row['kind']) if hov else PANEL_LINE, r, 1, border_radius=10)
            ic = self.part_icon(row['kind'], r.w - 8, 54)
            surf.blit(ic, (r.x + 4, r.y + 4))
            nm = self.nice(row['kind'])
            s = self.ui_s.fit(nm, TEXT, r.w - 10)
            surf.blit(s, s.get_rect(midtop=(r.centerx, r.y + 62)))
        surf.set_clip(old)
        if total > area.h:
            th = max(24, int(area.h * area.h / total))
            ty = area.y + int((area.h - th) * self.pal_scroll / max(1, total - area.h))
            pygame.draw.rect(surf, PANEL_LINE, (rp.right - 5, ty, 3, th), border_radius=2)
        ct = self.ui_s.fit(_CR_A, TEXT_DIM, rp.w - 16, 0.6)
        surf.blit(ct, (rp.x + 8, rp.bottom - 20))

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
            if on:
                pygame.draw.rect(surf, CARD, r, border_radius=8)
            s = self.ui_b.fit(t, ON if on else TEXT_DIM, r.w - 10)
            surf.blit(s, s.get_rect(center=r.center))
            if on:
                pygame.draw.line(surf, ON, (r.x + 10, r.bottom + 2), (r.right - 10, r.bottom + 2), 2)
        for r, act, lab in btns:
            if act == 'log_clear' and self.dock_tab != 'SCRIPT':
                continue
            if act == 'script_run':
                fill = ON if not self.runner.active else SEL
                if r.collidepoint(mp):
                    fill = tuple(min(255, c + 24) for c in fill)
                pygame.draw.rect(surf, fill, r, border_radius=8)
                self.draw_icon(surf, 'play', pygame.Rect(r.x + 4, r.y, 24, r.h), (8, 16, 30))
                s = self.ui_b.fit('Restart' if self.runner.active else lab, (8, 16, 30), r.w - 38)
                surf.blit(s, s.get_rect(midleft=(r.x + 30, r.centery)))
            else:
                pygame.draw.rect(surf, CARD_HI if r.collidepoint(mp) else CARD, r, border_radius=8)
                pygame.draw.rect(surf, PANEL_LINE, r, 1, border_radius=8)
                s = self.ui.fit(lab, TEXT, r.w - 12)
                surf.blit(s, s.get_rect(center=r.center))
        if self.dock_tab == 'SCRIPT':
            self.ed.font = self.edf
            self.ed.draw(surf, edr, self.ed_colors())
            pygame.draw.rect(surf, PANEL_LINE, edr, 1, border_radius=8)
            pygame.draw.rect(surf, BG, lg, border_radius=8)
            pygame.draw.rect(surf, PANEL_LINE, lg, 1, border_radius=8)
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
                s = self.ui_s.fit('output shows up here', TEXT_DIM, lg.w - 20)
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
                pygame.draw.rect(surf, CARD_HI if hov else CARD, r, border_radius=8)
                pygame.draw.rect(surf, cat_color(p.kind) if hov else PANEL_LINE, r, 1, border_radius=8)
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
        pygame.draw.rect(surf, PANEL, box, border_radius=14)
        pygame.draw.rect(surf, PART_LINE, box, 1, border_radius=14)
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
        for wi, (pa, ia, pb, ib) in enumerate(self.wires):
            pts = self.wire_screen(self.wires[wi])
            s = drv.get(self.wsrc[wi]) if wi < len(self.wsrc) else None
            color = self.net_color(s)
            if len(s or ()) < 2:
                color = self.tint(self.wires[wi], 'float' if not s else ('on' if 1 in s else 'off'))
            w = 1 if not s else (2 if s == {0} else 3)
            draw_wire(surf, pts, color, w)

        if self.drag and self.drag['kind'] == 'wire':
            pa, ia = self.drag['a']
            draw_wire(surf, wire_pts(pa.pin_pos(ia), mp), PREVIEW, 2)

        view = work
        for p in self.parts:
            if p.rect().colliderect(view):
                self.draw_part(surf, p, pcol)

        for p in self.sel:
            pygame.draw.rect(surf, SEL, p.rect().inflate(6, 6), 2, border_radius=9)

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
                pygame.draw.rect(surf, PANEL, (x, y, w, h), border_radius=6)
                pygame.draw.rect(surf, PART_LINE, (x, y, w, h), 1, border_radius=6)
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
            pygame.draw.rect(surf, PANEL, box)
            pygame.draw.rect(surf, PART_LINE, box, 2)
            self.label(surf, 'UPDATING' if u.state == 'installing' else 'UPDATED' if u.news else 'UPDATE', TEXT, (box.centerx, box.y + 26))
            if u.state == 'installing':
                self.label(surf, 'getting the new version...', TEXT, (box.centerx, box.centery), box.w - 40)
            elif u.news:
                y = box.y + 56
                if self.modal_img:
                    if u.scaled is None or u.scaled.get_size() != self.modal_img.size:
                        u.scaled = pygame.transform.smoothscale(u.picture(), self.modal_img.size)
                    surf.blit(u.scaled, self.modal_img)
                    pygame.draw.rect(surf, PART_LINE, self.modal_img.inflate(2, 2), 1)
                    y = self.modal_img.bottom + 22
                else:
                    self.label(surf, 'what changed:', TEXT_DIM, (box.centerx, y + 6))
                    y += 32
                for i, (line, title) in enumerate(self.update_text(box.w - 40)):
                    self.label(surf, line, ON if title else TEXT_DIM, (box.centerx, y + i * 20), box.w - 40)
            else:
                self.label(surf, 'update failed, keeping this version', TEXT, (box.centerx, box.y + 70))
                for i, line in enumerate(wrap(self.font, u.message, box.w - 40)[:2]):
                    self.label(surf, line, TEXT_DIM, (box.centerx, box.y + 96 + i * 20), box.w - 40)
            if u.state != 'installing':
                pygame.draw.rect(surf, PART_BG, btn)
                pygame.draw.rect(surf, PART_LINE, btn, 2)
                self.label(surf, 'OK', TEXT, btn.center)


# ---------------------------------------------------------------- kiwi utopia (gas lab)
GW, GH = 224, 152           # gas grid size in cells
G_SPECIES = ['N2', 'O2', 'H2', 'C3H8', 'CH4', 'CO2', 'H2O', 'He',
             'Ar', 'Ne', 'NH3', 'CO', 'C4H10', 'C2H2', 'C2H5OH', 'Cl2', 'SF6', 'C12H26', 'PLASMA']
G_IDX = {s: i for i, s in enumerate(G_SPECIES)}
G_MASS = [28, 32, 2, 44, 16, 44, 18, 4, 40, 20, 17, 28, 58, 26, 46, 71, 146, 170, 2]                 # g/mol
G_CV = [2.5, 2.5, 2.5, 8.0, 3.3, 3.5, 3.0, 1.5, 1.5, 1.5, 3.4, 2.5, 10.5, 4.0, 8.0, 3.1, 10.0, 14.0, 1.5]         # heat capacity, in units of R
G_COLOR = [(46, 66, 108), (60, 100, 160), (130, 70, 190), (170, 145, 40), (60, 140, 85),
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
G_SOLIDS = [None, ('WALL', 60, (150, 160, 178)), ('STEEL', 0, (100, 108, 122)),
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
G_PUMP_PMAX = 0      # pumps stall when what's ahead of them gets this thick (atm), 0 = never (hard mode sets 20)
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
G_BLOCK_COLOR, G_BLOCK_EDGE = (178, 130, 86), (120, 84, 52)
G_METAL_COLOR, G_METAL_EDGE = (138, 152, 172), (82, 94, 114)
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
G_HELP = ['tab = circuits', 'lmb = tool, rmb = erase', 'wheel = size / scroll', 'e = ignite',
          'space = pause, . = step', 'up/dn = speed', 'o = air / closed / void / tunnel', 'g = gravity',
          'hold p = valves', 'hold k = starter', 'hold f = magnets, shift+f = keep on', 'n = sound on / off', 'i = pin readout', 'select + ctrl+c/v',
          'm = symmetry, rmb = erase with tool', 'ctrl+wheel = zoom, mmb = pan', 'v = smooth gas', 't = overlay views',
          'click block = cycle it', 'a = reset air', 'clr: ctrl+sh+del',
          'select + r = physics (moves, spins)', 'shift+r = no spin, box only', 'del = delete selection', 'ctrl+f = search parts',
          'left/right = scroll the world', 'wheel tool on a shaft, chain tool joins two']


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
        col[ntot < 1e-3] = (6, 8, 16)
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
            col[gm & (ntot < 1e-3)] = (6, 8, 16)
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
                                made_by=np.array(AUTHOR), bodies=bodies, open=np.array(self.open), void=np.array(self.void),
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
        self.view_rect = vr = pygame.Rect(0, TOPH, W - rp, H - TOPH)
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
        pad, gap = 10, 8
        tw = (rp.w - 2 * pad - gap) // 2
        th = 62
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
        lim = W - 60 - (100 if W >= 940 else 0)       # room for the steps/s text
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
        for nm, bw in ([('smoke', 74)] if self.sim.tunnel else []) + [('gpu', 60)] + ([('big', 90)] if self.gpu else []):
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
            return 'outside pressure' if sim.open else 'pressure', (f'{P:.2f}' if P >= 0.1 else f'{P:.4f}') + f' atm, {alt}'
        if nm == 'mach':
            return 'wind', f'mach {sim.mach:.2f}, {sim.mach * 343:.0f} m/s'
        return 'sound', 'off' if self.app.gas_opts['mute'] else f"{self.app.gas_opts['vol'] * 100:.0f}%"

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
        return self.gpu_note or 'gpu: only turn it on if you have a decent one'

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
        pygame.draw.rect(surf, PANEL, self.world_rc, border_radius=12)
        pygame.draw.rect(surf, PART_LINE, self.world_rc, 1, border_radius=12)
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
                pygame.draw.rect(surf, CARD_HI, (rc.x, rc.centery - 3, rc.w, 6), border_radius=3)
                pygame.draw.rect(surf, ON, (rc.x, rc.centery - 3, kx - rc.x, 6), border_radius=3)
                pygame.draw.circle(surf, TEXT, (kx, rc.centery), 8 if self.sliding and self.sliding[0] == nm else 7)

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

    def mat_icon(self, m, w, h):
        key = (m, w, h, id(PANEL))
        ic = self.icons.get(key)
        if ic is not None:
            return ic
        ic = pygame.Surface((w, h), pygame.SRCALPHA)
        col = self.mat_color(m)
        dark = tuple(int(v * 0.55) for v in col)
        cx, cy = w // 2, h // 2
        if m in G_SOLID_MATS or m in ('BLOCK', 'METAL BLOCK'):
            r = pygame.Rect(0, 0, 34, 26)
            r.center = (cx, cy)
            pygame.draw.rect(ic, col, r, border_radius=5)
            pygame.draw.rect(ic, dark, r, 2, border_radius=5)
            if m in ('VALVE', 'RELIEF VALVE'):
                pygame.draw.polygon(ic, dark, [(cx - 8, cy - 7), (cx, cy), (cx - 8, cy + 7)])
                pygame.draw.polygon(ic, dark, [(cx + 8, cy - 7), (cx, cy), (cx + 8, cy + 7)])
            elif m in ('PUMP', 'CHECK VALVE'):
                pygame.draw.polygon(ic, dark, [(cx - 7, cy - 7), (cx + 8, cy), (cx - 7, cy + 7)])
            elif m == 'FILTER':
                for dx in (-8, 0, 8):
                    pygame.draw.line(ic, dark, (cx + dx, cy - 8), (cx + dx, cy + 8), 2)
            elif m in ('HEATER', 'COOLER'):
                for dx in (-8, 0, 8):
                    pygame.draw.lines(ic, dark, False, [(cx + dx, cy - 8), (cx + dx + 3, cy - 3), (cx + dx - 3, cy + 3), (cx + dx, cy + 8)], 2)
            elif m == 'IGNITER':
                pygame.draw.polygon(ic, dark, [(cx + 2, cy - 9), (cx - 6, cy + 2), (cx, cy + 2), (cx - 3, cy + 9), (cx + 7, cy - 2), (cx + 1, cy - 2)])
            elif m == 'TURBINE':
                for a_ in range(3):
                    an = a_ * 2.09
                    pygame.draw.line(ic, dark, (cx, cy), (cx + 10 * math.cos(an), cy + 10 * math.sin(an)), 3)
            elif m == 'URANIUM':
                pygame.draw.circle(ic, dark, (cx, cy), 7, 2)
                pygame.draw.circle(ic, dark, (cx, cy), 2)
            elif m == 'MAGNET':
                pygame.draw.arc(ic, (240, 240, 245), (cx - 8, cy - 8, 16, 16), 0, math.pi, 4)
                for sg in (-1, 1):
                    pygame.draw.line(ic, (240, 240, 245), (cx + sg * 6, cy), (cx + sg * 6, cy + 8), 4)
            elif m == 'SOURCE':
                pygame.draw.circle(ic, dark, (cx, cy), 7, 2)
                pygame.draw.line(ic, dark, (cx, cy - 4), (cx, cy + 4), 2)
                pygame.draw.line(ic, dark, (cx - 4, cy), (cx + 4, cy), 2)
        elif m in G_MECH:
            if m in ('SHAFT', 'WHEEL', 'COG'):
                if m == 'WHEEL':
                    pygame.draw.circle(ic, (24, 24, 30), (cx, cy), 15)
                    pygame.draw.circle(ic, (90, 90, 104), (cx, cy), 15, 2)
                if m == 'COG':
                    for k in range(8):
                        an = k * math.pi / 4
                        pygame.draw.circle(ic, col, (cx + 12 * math.cos(an), cy + 12 * math.sin(an)), 3)
                pygame.draw.circle(ic, (52, 58, 76), (cx, cy), 10)
                pygame.draw.circle(ic, col, (cx, cy), 10, 2)
                for k in range(4):
                    an = k * math.pi / 2
                    pygame.draw.line(ic, (90, 98, 120), (cx, cy), (cx + 9 * math.cos(an), cy + 9 * math.sin(an)), 1)
                pygame.draw.circle(ic, col, (cx, cy), 2)
            elif m == 'HINGE':
                pygame.draw.circle(ic, (20, 22, 28), (cx, cy), 8)
                pygame.draw.circle(ic, (235, 235, 245), (cx, cy), 5)
            elif m == 'ROD':
                pygame.draw.line(ic, (30, 32, 40), (cx - 16, cy + 6), (cx + 16, cy - 6), 7)
                pygame.draw.line(ic, col, (cx - 16, cy + 6), (cx + 16, cy - 6), 3)
                for px, py in ((cx - 16, cy + 6), (cx + 16, cy - 6)):
                    pygame.draw.circle(ic, (235, 235, 245), (px, py), 4)
            elif m == 'CHAIN':
                pygame.draw.circle(ic, (52, 58, 76), (cx - 12, cy), 7)
                pygame.draw.circle(ic, (52, 58, 76), (cx + 12, cy), 5)
                for sg in (-1, 1):
                    pygame.draw.line(ic, (24, 26, 32), (cx - 12, cy + sg * 7), (cx + 12, cy + sg * 5), 4)
                    for t in range(5):
                        pygame.draw.circle(ic, (210, 214, 224), (cx - 10 + t * 5, cy + sg * (7 - t * 0.5)), 1)
        elif m in G_SENSOR_TYPES or m in ('LINK', 'THRUST PROBE'):
            pygame.draw.circle(ic, col, (cx, cy), 12)
            pygame.draw.circle(ic, dark, (cx, cy), 12, 2)
            pygame.draw.circle(ic, dark, (cx, cy), 4)
            if m == 'THRUST PROBE':
                pygame.draw.line(ic, dark, (cx, cy), (cx + 14, cy - 8), 2)
        elif m == 'VACUUM':
            for k in range(12):
                an = k * math.pi / 6
                pygame.draw.circle(ic, TEXT_DIM, (cx + 12 * math.cos(an), cy + 12 * math.sin(an)), 1)
        elif m == 'WATER' or m in G_LIQ_MATS:
            for k in range(3):
                pts = [(cx - 16 + i * 4, cy - 8 + k * 8 + (3 if i % 2 else 0)) for i in range(9)]
                pygame.draw.lines(ic, col, False, pts, 3)
        else:
            comp = dict(G_MATS).get(m) or {}
            cols = [G_COLOR[G_IDX[s_]] for s_ in comp] or [col]
            for i, (ox, oy, rr) in enumerate(((-9, 3, 10), (8, 4, 9), (0, -6, 10))):
                c_ = tuple(min(255, int(v * 1.5 + 20)) for v in cols[i % len(cols)])
                pygame.draw.circle(ic, (*c_, 200), (cx + ox, cy + oy), rr)
        self.icons[key] = ic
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
            pygame.draw.rect(surf, ACTIVE if on else (CARD_HI if hov else CARD), r, border_radius=8)
            pygame.draw.rect(surf, ON if on else (PART_LINE if hov else PANEL_LINE), r, 1, border_radius=8)
            s_ = app.ui.fit(t.title(), ON if on else TEXT, r.w - 8)
            surf.blit(s_, s_.get_rect(center=r.center))
        s_ = app.ui_s.render('brush size', True, TEXT_DIM)
        surf.blit(s_, (rp.x + 14, size[1].centery - s_.get_height() // 2))
        for r, ic in ((size[0], 'minus'), (size[2], 'plus')):
            pygame.draw.rect(surf, CARD_HI if r.collidepoint(mp) else CARD, r, border_radius=7)
            pygame.draw.rect(surf, PANEL_LINE, r, 1, border_radius=7)
            app.draw_icon(surf, ic, r, TEXT)
        s_ = app.ui.render(str(self.size), True, TEXT)
        surf.blit(s_, s_.get_rect(center=size[1].center))
        pygame.draw.rect(surf, BG, search, border_radius=8)
        pygame.draw.rect(surf, ON if self.search_focus else PANEL_LINE, search, 1, border_radius=8)
        if self.search or self.search_focus:
            s_ = app.ui.render(app.ui.tail(self.search, search.w - 26) + ('|' if self.search_focus and (pygame.time.get_ticks() // 450) % 2 == 0 else ''), True, TEXT)
        else:
            s_ = app.ui.fit('search materials', TEXT_DIM, search.w - 20)
        surf.blit(s_, (search.x + 10, search.centery - s_.get_height() // 2))
        rows, total = self.pal_clamp()
        old = surf.get_clip()
        surf.set_clip(area.clip(old))
        for row in rows:
            r = row['rect'].move(area.x, area.y - self.pal_scroll)
            if r.bottom < area.y or r.top > area.bottom:
                continue
            if row['t'] == 'hdr':
                arrow = [(r.x + 6, r.centery - 3), (r.x + 14, r.centery - 3), (r.x + 10, r.centery + 3)] if row['open'] \
                    else [(r.x + 7, r.centery - 5), (r.x + 7, r.centery + 5), (r.x + 13, r.centery)]
                pygame.draw.polygon(surf, TEXT_DIM, arrow)
                s_ = app.ui_s.fit(row['cat'], TEXT_DIM, r.w - 56)
                surf.blit(s_, (r.x + 22, r.centery - s_.get_height() // 2))
                n_ = app.ui_s.render(str(row['n']), True, TEXT_DIM)
                surf.blit(n_, (r.right - n_.get_width() - 4, r.centery - n_.get_height() // 2))
                continue
            m = row['mat']
            on = m == self.mat
            hov = r.collidepoint(mp) and area.collidepoint(mp)
            pygame.draw.rect(surf, ACTIVE if on else (CARD_HI if hov else CARD), r, border_radius=10)
            pygame.draw.rect(surf, ON if on else (PART_LINE if hov else PANEL_LINE), r, 1, border_radius=10)
            ic = self.mat_icon(m, r.w - 8, 36)
            surf.blit(ic, (r.x + 4, r.y + 4))
            nm = self.mat_nice(m)
            s_ = app.ui_s.fit(nm, ON if on else TEXT, r.w - 10)
            surf.blit(s_, s_.get_rect(midtop=(r.centerx, r.y + 42)))
        surf.set_clip(old)
        if total > area.h:
            th = max(24, int(area.h * area.h / total))
            ty = area.y + int((area.h - th) * self.pal_scroll / max(1, total - area.h))
            pygame.draw.rect(surf, PANEL_LINE, (rp.right - 5, ty, 3, th), border_radius=2)
        ct = app.ui_s.fit(_CR_A, TEXT_DIM, rp.w - 16, 0.6)
        surf.blit(ct, (rp.x + 8, rp.bottom - 20))
        # top bar
        top = pygame.Rect(0, 0, W, TOPH)
        pygame.draw.rect(surf, PANEL, top)
        pygame.draw.line(surf, PANEL_LINE, (0, top.bottom - 1), (top.right, top.bottom - 1))
        if W >= BRAND_W:
            draw_brand(surf, top)
        sim = self.sim
        for r, act, label, kind in self.g_top(W):
            icon = {'pause': 'pause', 'step': 'step', 'minus': 'minus', 'plus': 'plus', 'help': 'help'}.get(kind)
            active = (kind == 'pause' and self.paused) or (act == 'gravity' and sim.gravity) or (act == 'smooth' and self.smooth) \
                or (act == 'view' and self.view) or (kind == 'help' and self.help_open) or (act == 'edges' and self.world_open) or (act == 'sound' and not app.gas_opts['mute'])
            app.draw_btn(surf, r, label, 'toggle' if kind == 'toggle' else kind, mp, active, icon)
        st = ('paused' if self.paused else f'{self.sps:.0f} steps/s') + ('' if not self.sym else ' · mirror ' + 'xyb'[self.sym - 1])
        s_ = app.ui_s.fit(st, SEL if self.paused else TEXT_DIM, 92)
        if W >= 940:
            surf.blit(s_, (W - 14 - 34 - 12 - s_.get_width(), top.centery - s_.get_height() // 2))
        # world edges
        for r, d_ in self.edge_buttons():
            hov = r.collidepoint(mp)
            pygame.draw.rect(surf, CARD_HI if hov else PANEL, r, border_radius=10)
            pygame.draw.rect(surf, PART_LINE if hov else PANEL_LINE, r, 1, border_radius=10)
            cx, cy = r.center
            sg = 1 if d_ > 0 else -1
            pygame.draw.lines(surf, TEXT if hov else TEXT_DIM, False, [(cx - 4 * sg, cy - 8), (cx + 4 * sg, cy), (cx - 4 * sg, cy + 8)], 3)
        lo_x = self.sim.wx
        s_ = app.ui_s.fit(f'world x {lo_x:,} to {lo_x + GW:,}   (arrow keys scroll)' + self.world_note(), TEXT_DIM, self.view_rect.w - 20)
        low = self.view and s_.get_width() + 20 > self.view_rect.w // 2 - 175       # don't run into the color scale
        surf.blit(s_, (self.view_rect.x + 10, self.view_rect.bottom - (90 if low else 22)))
        # selection actions
        for r, act, lab in self.sel_buttons():
            hov = r.collidepoint(mp)
            hot = act == 'phys'
            pygame.draw.rect(surf, ON if hot else (CARD_HI if hov else PANEL), r, border_radius=8)
            pygame.draw.rect(surf, ON if hot else PART_LINE, r, 1, border_radius=8)
            s_ = app.ui.fit(lab, (8, 16, 30) if hot else TEXT, r.w - 10)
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
        pygame.draw.rect(surf, PANEL, box, border_radius=14)
        pygame.draw.rect(surf, PART_LINE, box, 1, border_radius=14)
        t = app.ui_h.render('kiwi utopia keys', True, TEXT)
        surf.blit(t, (box.x + 24, box.y + 18))
        for i, ln in enumerate(lines):
            col, row = divmod(i, half)
            cw = (bw - 48) // 2
            s_ = app.ui.fit(ln, TEXT, cw - 12)
            surf.blit(s_, (box.x + 24 + col * cw, box.y + 58 + row * 22))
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
            empty = (6, 8, 16)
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
            pygame.draw.rect(surf, (120, 220, 255), pygame.Rect(self.x0 + min(ax, bx) * cs, self.y0 + min(ay, by) * cs,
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
        if c and self.in_view(mp):
            t = self.app.small.fit(self.sim.info(*c), TEXT, vr.w - 28)
            r = pygame.Rect(0, 0, t.get_width() + 12, t.get_height() + 6)
            r.bottomright = (vr.right - 8, vr.bottom - 8)
            pygame.draw.rect(surf, PANEL, r)
            pygame.draw.rect(surf, PART_LINE, r, 1)
            surf.blit(t, (r.x + 6, r.y + 3))
        if self.view:
            lw, lx, ly = 300, vr.centerx - 150, vr.bottom - 46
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
            t_ = self.app.small.render(f'{G_VIEWS[self.view]} ({unit})   t = next view', True, TEXT_DIM)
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
                pygame.draw.rect(surf, PANEL, (gx, gy, gw_, gh_))
                pygame.draw.rect(surf, PANEL_LINE, (gx, gy, gw_, gh_), 1)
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
            pygame.draw.rect(surf, PANEL, box)
            pygame.draw.rect(surf, PANEL_LINE, box, 1)
            for i, r_ in enumerate(rs):
                surf.blit(r_, (box.x + 8, box.y + 5 + i * 17))
            gy = box.bottom + 8
            for i, pc in enumerate(self.pins):
                h = self.hist.get(pc)
                if not h or len(h) < 2:
                    continue
                gw, gh = 240, 58
                gr = pygame.Rect(vr.right - gw - 10, gy, gw, gh)
                pygame.draw.rect(surf, PANEL, gr)
                pygame.draw.rect(surf, PANEL_LINE, gr, 1)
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


HARD_CIRCUIT = [('INPUT', ['SOURCE', 'SWITCH', 'BUTTON']), ('OUTPUT', ['LAMP', 'DISPLAY', 'TOUCH']),
                ('LOGIC', ['NAND']), ('CHIPS', ['PIN'])]


def apply_hard():
    # hard: circuits only get NAND and the basics, gas has no mixtures and every part can break
    global HARD, G_TOUGH, G_PUMP_PMAX
    HARD = True
    G_PUMP_PMAX = 20.0
    PAL_CATS[:] = HARD_CIRCUIT
    PAL_ITEMS[:] = [k for _, ks in HARD_CIRCUIT for k in ks]
    G_TOUGH = ()
    for i, sd in enumerate(G_SOLIDS):
        if sd and sd[1] == 0:
            G_SOLIDS[i] = (sd[0], 120 if sd[0] == 'STEEL' else 30, sd[2])
    G_CATS[:] = [(n, [m for m in ms if m != 'VACUUM'] if n == 'GASES' else ms) for n, ms in G_CATS if n != 'MIXES']
    G_CATS[[n for n, _ in G_CATS].index('GASES')][1].append('VACUUM')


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
    pygame.draw.rect(ic, (13, 22, 40), (0, 0, 64, 64), border_radius=14)
    lg = logo(52, (90, 215, 255))
    ic.blit(lg, lg.get_rect(center=(32, 32)))
    return ic


class Menu:
    # start screen: the logo over a circuit board with signals running through it, easy or hard
    BG, LINE, DIMT, TXT, BLUE = (8, 13, 26), (23, 40, 68), (128, 146, 178), (232, 238, 250), (72, 210, 255)
    CARDS = [('EASY', 'everything unlocked', ['all gates, chips and scripts', 'every gas, liquid and part', 'tough parts never break'], (92, 214, 150)),
             ('HARD', 'back to basics', ['circuits only get nand', 'no premixed gases', 'every part can break'], (255, 112, 98))]

    def __init__(self):
        self.rng = random.Random(4)
        self.size, self.hot, self.t = None, -1, 0.0
        self.glow = [0.0, 0.0]

    def traces(self, W, H):
        # copper traces on a grid: long straight runs with 45 degree bends, drawn once
        self.size, self.paths = (W, H), []
        self.back = pygame.Surface((W, H))
        self.back.fill(self.BG)
        g = 40
        for x in range(0, W, g):
            for y in range(0, H, g):
                self.back.set_at((x, y), (30, 46, 74))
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
                pygame.draw.circle(self.back, self.LINE, q, 6)
                pygame.draw.circle(self.back, self.BG, q, 3)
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
        k = max(0.55, min(1.35, W / 1280, H / 800))
        cw, ch, gap = int(330 * k), int(206 * k), int(28 * k)
        lh, th = int(210 * k), int(84 * k)
        total = lh + int(18 * k) + th + int(34 * k) + int(44 * k) + ch
        y = max(8, (H - total) // 2 - int(14 * k))
        cy = y + total - ch
        cards = [pygame.Rect(W // 2 - cw - gap // 2 + i * (cw + gap), cy, cw, ch) for i in (0, 1)]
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
                    pygame.draw.circle(surf, tuple(int(a + (b - a) * f * mid) for a, b in zip(self.BG, self.BLUE)), (x, y), 3 if i < 2 else 2)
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
        s = font('sans', max(12, int(18 * k))).fit('circuits, gases, and things that go boom', self.DIMT, W - 40)
        surf.blit(s, s.get_rect(midtop=(W // 2, y + th + int(6 * k))))
        mp = pygame.mouse.get_pos()
        for i, r in enumerate(cards):
            nm, sub, lines, col = self.CARDS[i]
            on = r.collidepoint(mp) or self.hot == i
            self.glow[i] += ((1.0 if on else 0.0) - self.glow[i]) * min(1, dt * 12)
            q = self.glow[i]
            r = r.move(0, -int(6 * k * q))
            rad = int(16 * k)
            pygame.draw.rect(surf, tuple(int(a + (b - a) * (0.04 + 0.10 * q)) for a, b in zip((15, 24, 44), col)), r, border_radius=rad)
            pygame.draw.rect(surf, tuple(int(a + (b - a) * (0.25 + 0.75 * q)) for a, b in zip((44, 66, 104), col)), r, 2, border_radius=rad)
            p, w = int(22 * k), r.w - int(44 * k)
            # key hint
            key = pygame.Rect(0, 0, int(28 * k), int(28 * k))
            key.topright = (r.right - p, r.y + p)
            pygame.draw.rect(surf, (44, 66, 104), key, 1, border_radius=int(6 * k))
            t = font('monob', int(15 * k)).fit(str(i + 1), self.DIMT, key.w - 6)
            surf.blit(t, t.get_rect(center=key.center))
            t = font('sansb', int(30 * k)).fit(nm, col, w - key.w - 10)
            surf.blit(t, (r.x + p, r.y + int(16 * k)))
            t = font('sans', max(11, int(16 * k))).fit(sub, self.TXT, w)
            surf.blit(t, (r.x + p, r.y + int(58 * k)))
            for j, ln in enumerate(lines):
                yy = r.y + int((96 + j * 30) * k)
                t = font('sans', max(11, int(15 * k))).fit(ln, self.DIMT, w - int(16 * k))
                pygame.draw.circle(surf, col, (r.x + p + int(4 * k), yy + t.get_height() // 2), max(2, int(3 * k)))
                surf.blit(t, (r.x + p + int(16 * k), yy))
        f = font('sans', 12)
        if H - cards[0].bottom > 34:
            t = f.fit('by ' + _CR_B, self.DIMT, W // 2 - 20)
            surf.blit(t, (14, H - t.get_height() - 10))
            t = f.fit(('test build, ' if os.environ.get('LOGICSIM_TEST') else '') + 'esc to quit', self.DIMT, W // 2 - 20)
            surf.blit(t, (W - t.get_width() - 14, H - t.get_height() - 10))
        return cards

    def event(self, e, cards):
        # -> 'quit', 0 easy, 1 hard, or None
        if e.type == pygame.QUIT:
            return 'quit'
        if e.type == pygame.MOUSEMOTION:
            self.hot = -1
        if e.type == pygame.KEYDOWN:
            if e.key in (pygame.K_1, pygame.K_e, pygame.K_KP1):
                return 0
            if e.key in (pygame.K_2, pygame.K_h, pygame.K_KP2):
                return 1
            if e.key == pygame.K_ESCAPE:
                return 'quit'
            if e.key in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_TAB):
                self.hot = 1 - self.hot if self.hot >= 0 else int(e.key == pygame.K_RIGHT)
            if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE) and self.hot >= 0:
                return self.hot
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            for i, r in enumerate(cards):
                if r.collidepoint(e.pos):
                    return i
        return None


def pick_difficulty(surf):
    # boot screen: returns True for hard, None to quit
    clock, menu = pygame.time.Clock(), Menu()
    while True:
        cards = menu.draw(pygame.display.get_surface(), min(0.05, clock.tick(60) / 1000))
        pygame.display.flip()
        for e in pygame.event.get():
            res = menu.event(e, cards)
            if res is not None:
                return None if res == 'quit' else bool(res)


def main():
    pygame.init()
    warm_numba()
    pygame.display.set_caption('LAMBDA  |  ' + AUTHOR)
    pygame.display.set_icon(app_icon())
    pygame.display.set_mode((1280, 800), pygame.RESIZABLE)
    if '--hard' in sys.argv:
        choice = True
    elif '--easy' in sys.argv:
        choice = False
    else:
        choice = pick_difficulty(pygame.display.get_surface())
    if choice is None:
        pygame.quit()
        return
    if choice:
        apply_hard()
        pygame.display.set_caption('LAMBDA (HARD)  |  ' + AUTHOR)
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
    if np is not None and os.path.exists(os.path.join(os.path.dirname(save_path()), 'gas.npz')):
        gas = GasMode(app)      # loaded now so its circuit links keep working from the circuit screen
    while running:
        dt = clock.tick(60) / 1000
        frame += 1
        if frame % 300 == 0 and not credits_ok():
            locked_screen(pygame.display.get_surface())
            pygame.time.wait(6000)
            break
        modal = app.updater.modal()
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
            elif in_gas:
                if gas.handle(e) == 'quit':
                    running = False
            elif e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE and not app.editing:
                if not app.on_escape():
                    running = False
            else:
                app.handle(e)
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
            if FROZEN:
                env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1')   # fresh unpack for the new process
                subprocess.Popen([sys.executable] + sys.argv[1:] + (['--hard'] if HARD and '--hard' not in sys.argv else ['--easy'] if '--easy' not in sys.argv and '--hard' not in sys.argv else []), env=env)
            else:
                subprocess.Popen([sys.executable, os.path.abspath(__file__)] + sys.argv[1:] + (['--hard'] if HARD and '--hard' not in sys.argv else ['--easy'] if '--easy' not in sys.argv and '--hard' not in sys.argv else []))
        except Exception as err:
            log_update(f'restart failed: {err!r}, start the game again by hand')


# ---------------------------------------------------------------- packed files
# fonts: Inter (c) The Inter Project Authors, JetBrains Mono (c) The JetBrains Mono Project Authors,
# both under the SIL Open Font License 1.1 (https://openfontlicense.org), cut down to the letters used here
G_LOGO = (329, 400)
G_PACK = {
    'sans':
        'c-qu`31Cdu_wai&x$zJ|CSx5$h%JaLh=?tOL=gL4L_}f>l1LOKXiHtKU0bSErB$_WRkXCVv}jRlRZ&_LMN#L?oJoA=zBfrGizUBm`~NbTdE32byXT(ezWeTr?%q9Ga+A^}qtvo>+qPaKqBi(RlIt-^'
        '+Bm6QoA9>9-*T%aNuPF*Bxyjq&e7ermt8rKj@L?(UrM`fJ;HX_c07=zYhHA{PINcFfUyTXCrFaqfQ|>nj*1!6xbdD9l4P7q-^vMbF+&>sbT5^z9ieZd1UgaX6}RS8-i3~<CyYuNU)Fu;Zh}YnSm>yj'
        '@nhuZ&U8txML({IF{9#qTQ+@_jtQQeIc9WnO6Et>Y`V0Ou6s!`{Su^$+uy4(uw>|8l2MVw-!JLiUUzI)+sbB)^jxF-Oov9vAnAWpugKm^4@oko*vdhI=Nb)?)1MqINu9M{$%R!V?2PCOboq{sm*`u='
        'chYRbd$g69Q4$-MbV-^aq>u%pYqyTwq`i`tw}+0a$X@w2on9cWxeQ=GXdDQFnG{B}$u31DfmCwr%Th5q()SILyVTdQUqbeh5*+*PQjk1TYAubH#z-$pNzyPWp01@3+yJS8<S#X%z3y}-j<%6fB3+52'
        'QeFf%iRuieqgbtUD`^~U6X;x$l<ZWpEB(gPwUJT`9SKOo=(?BGmP#gSHM`N?P})n=N(el9iIKF8rQ<|8ij#)WnQ^o~#DPD>K~p!v)q%FrM87EO47o!t2zBX9Ppx(`ogb~0^_S{vUoR)ha^uaSCPqr7'
        '?=X#z!SpMxq|vdULtGVjTS;BC{S+xg^3tT3LR5uFe)LHum_oW^=v*>kOx9r4*W?vX*Q2R^hySULr0I@mb4l_Pt*UKZjKyf{O?0@>RX?eTG+A0JN61r*3ymKecYAqymG`RT<?U6Y>H=?%M~^g3YCw3G'
        'OY7zKTA5v5Ca-c{7Ol)&N11(Dnwil%qm3k8%DiN!&!3kbQV;SZ%-(dVxpY9fVDQk$8lTf23}duj5hgv7%gV*1yK<<MDVLFrvWr|__K_>drR0jTn_Nk*EPKn<<!Z7l3k`OYN=PQjEL9=;e56{Wl|iJF'
        'O{GxM_>NL1l0i4Ax73d`D4wJ<TuPLgTvB$G>&bQH<|L<=q$$!X(oAW-v`~6mdPn+5`dIoz+9Yk3c1T|nKl`O`rK8db>7sN=x-4ChuE|B@60#!Kkz11>|CH{_#ie_)yWCK2Avcf%WG~rQ_LE!6{&H=('
        'u^cQnlTOP)auvCi+(-_TtI8pA6S=8OeVO{Ct7b2XNX4m_m66Iy<)rdb9m$t8v9=r`HKW#RCq+nYq}FmxDO~C=y&w&c21+BOo6`5BTgjyF6G`hPNR!Cc&XPD;t=Fi1-j`NL?@G6&Ez)l3bLk6dr}P=w'
        'x?R#4>8$jlbW-|_TKZSA3ge}sq&LN=SC^EgN~NS}QfX<r<RQIG+A%|plwOr8NUuv3r8gvtG)Jl=&6O%k^Q5ZMB5K9OQZ?yKsk-!*R6|-S)s&V<^`!Sm^FAO=T1k4cih9j5xxMtE6ez8h8cJ*Aj#6W3'
        'y%a2MAWhpSM@j2Qm)4RlY?E3@+ohJ$r_?*PQeWL8wI_=fC4EVn`xRM{1Jq{@l9l*|df*|chjf_w=n<)x^qtg4I!+er2f2fEj4a|Q>R0Ee=lw)|;yhV_pQ#64p#Jg;^@yv|DC!f}sh|8Vjg@YYeY_)g'
        'lH15_<#4&3qi4`x=1O7r^Z&_`i$NlFbB|0+iA$>2H7<VK$e1K?rj5ExQs0%;_uM3Pxj}v3h<DwL;N|90Ibz!EIh;E-ZbdBQBWhVZ*I1OFnT5?M`AH>mhW$M(id$)E1_7t$a3>|MNaAcj>KjT1H<A>$'
        'FEKWPNS;WI^EwItO={Scq@LSIL<dO(CyC`t(lzN1>8=D)hFpv~Nm=S5)u_uflADo=M#`P#o^n4qK^`qnkYACxyhvUuuaG~MH^@8Xeexmsn0#9PS-v9wAwQ69@*_hrLn%WALsf&1p@E^1p_!qzp}nDl'
        'p_gHRVXz^=FxoKAFy1iP@QQ&O<{REJtTKFJ*lgHg_`>k5;ke<H;k@Cp;kx0D;i189l#T92v(d}wYxFlZHHH}@jnT$l#(~CR#xcehjnj>@j0=o!8<!g2Gk##)VBBu}%y`A6xJx;gO07o4#3qeSY&AG3'
        'E;X*z==jlzaU)vC#EwgeYaKf*DR$hbp(EqQw;nP&B_=jDE-|HbYz&odqy2{KRl~Ka;n_vPbs*tdnRYoq+G*w5WtSV5IIMwxKtM!JiHN~5Ns%eTMh=OK)ImpTRU&nOk=Zrd=Ty;v1UBlRQLG<?b<i+('
        '$~hI(u#--3Vtlj?I9dZ7oiHvjJ|=10sF5+_Qo81pZ`i1-R=%5ds#^}WZn1GghK;1sR4Tx~Rd=ma4~^m;I^Z4};2ufC661R~L+_#U&?^U4pPb#k8lJw{{KaTMVswZxdd*m^Ol(f2*zDr58W}^Va7@Y&'
        'Z9h)08mGaD%PttFgNoD2j2xX9pB$e9FJ3DgpQm{O6R1rRa!L);m>s6WAEs3qrb8Vze0bhwX*`mkjdW_7)+2TD65|t{TBlK>c6PK5bhHL^w6pM%oSLR_l2$lbJC&S+G1<{HDMYVUvQc1)R&tz1u{hNr'
        'tl>Bv$2bkgIMGVuoDq%FSxL(Q`(n=S1P$ecTmlMg5~OWfH5nN*YVeR4s$D;M+?eE)w9)!DAt_EjqY==mK}=H8=(Le>LsPV!q+#(1`rf!P+Gfb;H0oTUAtT#&AWYqfn-TE@BXML*;*epn8nUp~LG>GG'
        '_R*_Hq!*p{(hr6ud&PK>u!d0cCynqLJ=7~Hc~o-!)}zO~s3GzSAgOqDPl$7r@0>JxcwB6XSF3R;38Rye^^*>Zs~t#s6tRx%r$i1#`a~v|B9jfBB}vs}a@_JPBLxET8xq-4GL+J0gFMGYswvA0jZ$q%'
        'eoH17EA5b_?XtYYg`BNS5q4ckUM`UflixQ87f@d&rzx*Ak}W0=N-l|vFF8_amn^R~kUy0C4e}=j3N+;P2C~HD-{eg)nQamNd})xkFsZRDe<n#yWC|bTof0`Qib&*LG8t_OOUReW1om5l{DmwXk;$=='
        'xhJPho}L`Lyw^z1o=h{jf9bd^9hKz+E))pJhb0OI<ReD%3}m#)O_D<(w<lASe_E1G$npsz`AzwZM4nSVD^c`AL5=*QQR*a<@0Wizipc+*MBY&(2tP^ESy}$YKw*#6#UTG`Apa^~GmzgT2Ty)hzF{Cw'
        'OWuVX136LYf-K*0k$TB8rDlC(3WO*clK+w@vXURl6i-OYBw3Xye3ES<-5_sFPMG|$RJtfdI3fTYBtl4XWl~X@92~iRifAaHp@>2xSn(2tAQa(H07H=vc|-Ep6wXkDLV<zEVG=YyJxrp=heAGzStxLk'
        'D#{eXQB+643`Hmu1X7GbAtA*b6n0QVLIE8`OyoBy!k|EdA}tC{q%{%+Nfa+pSVK`1g@!U3D2yTJN&yT-WfT-rOhv&E#Z?p>lE%rIE)?S!j7*Lep};KpH^Urbfbl&SH<!0qG~46a&GllDPDO4hF-1*9'
        'mlO*tcE0%Z;uqaUxos@LO7typ)IG-ivyx3qeo(4PsRgCJE8WARl*cL4G*63Xtmk=iAM-@>%`#qPdX!mHwp`iHW!IK-E!Vl+%JRPDCzL;5!KFg83gatmt7xeBYQ^i8w=0#XG_A6^^7bmeRc?E2sv1}I'
        'mUnWsiq$@>-n%;Zyy$bTMoNv}YmTX@)_SjYo7!0Cgzp!17u7vjFRb3G`f~lz^?&vo*}${G7yb?W4+cyREE>2h@VB7UhQSS&HN4y?xY7E?ts1`>ECo+#Ql!bQko2Z$q5Yc;X<obe{T3HnW`w!6Hn;w?'
        'O@}r+!sEk#Yx{CLbGt1O-6OptFSd_~@{iizp-)G*jw?D1jxHK~xbsV$FL$Zl<yO~Q-5z$o*5gdi#y$7;>elP6UfX+D?ah1d?EQP6;65YzeAPF+@2~wL`hD78>fgWr<o;j2puEuRg|RPuJfOpXT>~c$'
        'Dm&=ynDQ~74X!!(*VyGl+6_4n7an(Y=<s+`{F;P$!|D#(KfK!T1tW|j=8dd5^603y6332iGWzD2s4+*!jvIR?X+Uz-<lj<aQZA2+O*N*@ObZ!ba{THSqhFjkp~QrJ6RS;}HYs4z%9k3w^wLYGCx=bm'
        'Ii>!T*eRLm8>jkBbDcJKda3DOzTEKTVJ}~JW&SG<U!6F^cSgUNO=tf8+P+yOXZ4+RpU>teXIGpZJ^SU?-Clp=jV*H`=bGm>n%iscD|1)P{d(@DdGfsG^ZL)5IPdLwN9N)Dy7Qyvr_Q%8Xt!X-f^7@b'
        'g-sR?Tln_ELyKG&RbMo6(GQD#7Qedqlf?%YKYX+ATeaU--cDRnb_ri{Wa-g&q<4lbE3s_XyS?5^UOr~|yyctUcYVLc`{UoA`2OVgPpzoCV)}}oKIr|yiIr_vE?)Wjs(@ANf3*ie&|&aAd|3R5t+s#o'
        'W|a1;eIdvL&O-<60K0KF9Emy{1>Kv%c|1ZpN9b$^)1y5;w%PU|Gq)(0SVkMpxCOizbg-tF;Upd5LWW{%^)w$Ahus-;r!9E0DB476zjUCT%qpAVX@-$>5=YX(VWz=p&u|2q7>v+rX~itA>1LBu&Y;%~'
        'VkW7f44ygH;Q?KCNe36&ze!h%$mo&-FpAE&C|I3#eQEb~8LH=0wJ)Tq=`A&AR8@YTp{H|I?TApKKpka<g`AlTtq5fh)3{90z?e!&rC=d(BRJHGq9>s$<#pKhz)WzXG~DhGusl@_f)MLWsLRtl_E=aY'
        ')7d@T3<EfW>S_>EZM0L{9>kzOXZ9Ty_5;H)oMEL*FY^QVikYr|a_uwlJ_KWwLpbtNth}M70up|e7c>lnsT%mqkuViHz*N)uLZP|!7&NAz>@V2Pn2+$iU-BagKhkq=d#*(Co;`Vcg}2|^<2$aXP52Y9'
        '=cRN6m<EE`Lk$EE_ytOu&J>E!n~xzB726f_AAJAMbHGEvlAOKVWn#*3u9(h5@bF93xZ=fo2hKn@1w1%=ee=>S>*?CfFZlJ~+xbX*p6!G`*fyJ?78Uh^oeW>#|D;mjIf1Mu)$Um^GSZCIHSX#t&lL*g'
        'jmMz0SG4Ujn@&S@Xw6LLz#CgLXh+IV{XHGtW7vX#Ou_dUpO%-FAE^D`fYKgnG*qUY%BG9YKoGDm%us_vQR@0oMWHVi1tZqr3VpFC8adKgtO7;R1;p7mGP~&v+<BbLxb3*PE${XfKd$g&UwwU?E64d)'
        '-FRDthj;7VHoyMP0dHM^&!>ldY+<t5{)Mn0-c0=>f0KoSrw1LDgJV$6bfHi<Z$F;r&&|-7g9%D=2vD#bp>Gfw<;N929(kBw)z4rccw#ANq{+Y@0lsj+S#fPMAj)*B0D=OUU%M{B+>aWf^uxALhAZd!'
        '!4J2rP@=)ik|vFsJd`Wl_?VCRZiQbsv;XQ5r6A%TJkIi2mvab(*${9ALe+E##gb6c!<GW=O%DVyaYFqCG3$i24`Q~e!eNB64B=nYY0MhnI2KzqommIz$C(ca`}E9OX45Uz)w+&d7w&2ubH79v)wvL)'
        'PJmDkh=8uD4ccRA;{5?caI?CN@ZIN73tDm*M;bX98<W_oEL8a0%%nn@_27D$LpQpTh&3S`4|B!7lInD|*iM_dI+uZ+{K*68#=(u857s8JnFD-q5^3)}YXd4Wfx%@iVD;daedr<;sE-~sFi14aD{0Wi'
        ';<5zV$lwkgjn)s+%&?!sOz5-+zE-d+XE8Vs!_a`e2;h4h;~<u+r4_Dvz!3T@=L+=X&>H1!I7k61-xChvEMoC1BGiN9C-@n+k5agOBz%H9R1XcQz10IKd-EKG<)Bv2LItBW(B8@n#fiNj{=*&)#fWXG'
        '^KL9NSK;RvtX~FWq5W>y@>~h)3G;9>z*r@Ptk2J!o#ZPg^1cf1n=~PeKo=8z>OT-usKs@BUTd691{q9Yi3KsH>;DEdSl!|}%WOKUTk7jivDCT61@~djzalaU{Fa%I@qK&wcMAWm>s~Uy?ReLoJW}D2'
        '`+6SDrSDMvZVg!d?@F-9yJigMLPQ`$1tc?)s1TnJBT3VA9fe@sA(^a(#bp|V%EDw=w?hY`wLDpiz8n_8dae#7N(SR1SZi-b_{NKv*H)j50)$e$?LzR$dchwY+EAp7HtO-2*aj2vkq|*PYzWpx;J{$I'
        '^_);(fW`H4eooKl;`ElzsUSw3N#6+$UX8*k+G;x+-I>hl?>H7)GHBMp4x{VEp9cuF9Ms4YWjzO=r3BDi{nr^N1nWJRK<l2MFtFh$1e2rDJL7{Vcg9>uqbSZ7D5D)={`JCQHa&#bA?oi%^tmXS2;Tpj'
        'e61;J(cF<wF1Y>__XxPDj?hOfJg4eF@Go4PlTT}?h2|7qa|V)xpJ>LCwQy=v9%QOJL~6)HOj0+zXJZ~HVyFjN4D~ZVAY!P_S`0PPIflCU)4?m>D*sb=bFv`+ixR6H@>_{pxvazk-AcT$Jk?r`P|kPm'
        'jKb=2YdK~u>%bwl>U?JH=fF{3xXe{#@YNO&qW<jgMz$)@$!PtU3_fsJ2<cpPCFUD5`!Ug$Axtg9*{iq&TVNA>os8Ls9LeHywG`Py6ObQ(C1m{LIaEWpZ?KyJy*cXv+i(W-#iP3MUzKJ2N5K2|nd&X9'
        't}`7@-dj*(diZaXgAFuqep@#n51-=AbCF&NJawlYp?55(`5%aLip6z$Av2JCdH{b=E_V38A^vGm%Kr_e#cuXdW~fX()ua|@*g<rs_oyd^K&Z7`njV>~$kiD`n01B7dqS9YtYu|lC!-w8SfTe;aqJAn'
        'F{Y3OjFhpk(9{Uw44+Y#ujq)OE!2hYiHAf74;FUP;_{YR8wZ5%bv*dJj>qX3-Nd#o1F_9q$O<IXM&}6*g@R^|Z5=S$GWU!g%TtL7U2;a%mG;dVU_G$nIVH65xE?TdCUl)CymSF&$u#b_xW4xHJn>U0'
        '!Vrt=kUXK$(<_B(m2!nX*_`DxcY$o-bc<{1v*sDuKplgE6T#y+bUg_rO(zSI*wqad*F^=6@|}OeDBsnrQNC<!bFxB~0+2v^OObZD!;<WJ;bb}|LAgWF^$?URsB&G4>*&InwTvE)ffa$kV>v{Q%O}@H'
        '%yieMb=M%?;2DAe({)EUkWIA*)PXrTmcSk>NT!$S3MG7^HEWm#O)acNntX>slzBpI+sKYB<q%0(K5SOFZMWXPGItYi?S1NCU9vs(xX&#Pq^dvZ7n{<x&6HmSQOz8f4s~)sHr@LBpdm(cjpua*y!8}w'
        'Qo^|_WLqxvB}OWl#?*NkgBXnC%znrE3sY}f%QLdh%-+R5jy0$qTszoHc>_Mwf)?E@K38z?r$ud*$9~rlxgV?Jgu&+Gh@RSNCbo`F$upK)nlHt9#)|OHQ)q*^;Q9FKYA5{0EbhVVQQa9vQ01Xi#?~`U'
        'Ek)H|7MNeoQ&l~{R2kywL>Fe4k#^Lh4tEktTQraobP?&Tfw`;Ka@rx%_7I}=wultA{u)6jG6UMo1aIX4w%(6nYa1(YHRBqCCdADzRAAlZZ=v0n&|H~;eltm5(4cT}Jvz&YeLyOdnc0#hwtN9=CSXw|'
        '0ZR0T8lz7rcB8E&!xcgow&u{#jnZ?6K6Dc_TxI;k%TRkdkRw+xc3;h-UW&Rg<5vc$&VDkp2I=-}G`)${m3C0E9k|9GQtbC^9T}!LVaT$c0udPW+bXo}YWndxV>I2g#zU_H4e-y;berX$7KyqjpFaQd'
        'I2-2g3E3^vAuGMoP?I%!&bYf5lz|mEP6J!*Eub-Ma`*%XMc9t0Qf=|}M&|ck-8y4CwblbNS$BWq5JK_k9+oZ!o{5~U&q9vwRUXTp>4C=JPT>I?Gu}2~1RA+AiI1B-ZVoBO;ap>mwhm&Lc4eAb_294u'
        'c5rnhg~Fq74SYtyt`_jF%^9Lw>li<THfCHd2KyYLvj>IF`e5I?9O5vR+f7uyG}11<%bk&uY^LgIMJ;`31#0{Y1mI8$`{QrkUd>^lwZjewE;>2v0Ev;h?LW*0l(jHxfp+2IGuee_XnL3w0bP(mIpsdo'
        'W?1Go=7;5(&v7iZ5iPm-z)9a@XK=-GN_DKopo~Ae2IbhFZK2dq5JiiquI7kaL!caoCeFOw<X6U=>ZRb~%!_7U9`IqSJ&Luc&BDH`vl+{CZ1Nb*`S;YdjfH)a_h#~cKt`xWMs6#6xPTiQf*8}Sf4mD-'
        'x3F{19Pj1O884E6e@kTWvBmY1JhypsNXZ_OiFORhbo>`cBBOqykV7yz6nntVe^Gc-HH91NP&N$3og!v5LvwMaKb<K`XWXry<{G>u>a3l~-CIB5W{b<HXB^g4DIBlFaW#I<?LCNy&afKys+EX{kq~MY'
        ')0S{6$KEiW!(C$JFX#>9V5_)HO}ck^s=5K1su|E!A6zj(7pE*>1A|l4Y3^_c5+gb9QvGF=v&7+DlGJ>0OE_btnX4HL4$;9heih4dY(w@eyaATS^d}gdoBY>hKdo25jI9{-B^tZK0tOAC%xxIOVg1va'
        'q@y~)3?p$9>o>92v>w!{p4vQ^)CL=)OKk-kKn!y~M692NX6ng;SwF3@{w80{-<++$A^RBy;%5J4)ykmrcUPbuhrT3^cS#&Qoy0Mb#Bov=$5eg|g(&FT+7Bh1LgM%@kfOm>B9HO=PsoU{V68k+rxP8{'
        'cLs?Xr$M=Yh@93Im-q5VqPKHJq7U^*^uSnXZgE*J`e*?4(Ey>tK4Z;5DSaR4%wZ;BUxQ12!=O(Uti6??{4uuvibDfB?**QJ0_i7&bEpvf4*Dq2iL+@i4r8DN?j%B}ccx%dj&q5+zTkx=;pKJ;MD%75'
        'H~=g?IR&m{)3AP393aT%*x>9WXr^E<&fdW{-~|kUGo)JoKM>i};yO8xDrS?N<%S)^lN<iOMm_piT<1Qk-#%b(Bqp4E1I;j0-27fI=Hd`vYA{p)h4{Oueo8q^!81=xclb99jx2+=5J_?5Kh3-8;^Vkq'
        'N{mHdL)bAvNyUK2OjU7eLcI_FpKih;E1xm{{9a_lb*Mk7hsi1bLHlNPn3gi0&bm8LhpF)nH*6z8e6P3pL%p5{)vJLupzC6&V0w_d{tnKPu{|@{3X~}KW{;VX^b0dR__RRO4q_c<RFG`C{tPs$!3E{x'
        '1<w$9Kbc%P3vt|rSt%lwImu=*m23i}a5$)N+XzR}-Jim+;aCeB;0$7ECdb;)fWvSq(ce*G1eG`l6EFq-5@EtW2fK~MbyD6G<e$S9s$t8WX=Gt@zVEbBjIBH`q++Jj8_%3jWRo*cj2{p&hxOruZ=a(W'
        'aHz%g{l7U%kWFXKU}4uk^)Z4wVyN(W(Q3L0Wi77j{>C6-Hl<m&X`ZV}Q6^SoV4h4Y8>6_vBQW06^RT<m5ihs6&M0KMl|`0grnEk+UPhlS4W7@Jwn~MXR?WfVDRZW?MH(V9#pm9LQ#Hfzw2Tnm*KV%8'
        '?PQ){G(@UdvYX9kbIz5TU0QVHwV!3C4Gd9#7|+$^f5$claHx;v^<h|T9{Cvc7EwN$yvJs3*mnSte=t*Fri~-~`lELTOjJ6;uzpZ;_%#KO+7yjJck3Ju;TR54*eDBDkqM??bpXLiB7?cW)`qPH>HWL!'
        'gS)Z<%YNX!s;&YHGutp2OQ`B<sCo-amRW<DdXGSlQD`2Em6g#@c@&t3i>^D}RzrJI2VW6o-WrCUiCA_FdMRVTD-p_$08a(eMVX!j5S0C_0g)B*Ka$n=8OU1lM6#@3in#@ibXy+s6kG1?xK*&v!i>g!'
        'L@^<OrK&qS3x<vRcmJ+@UVB6L(<m$Ow%whHCbO@yE@tX$)*%c>5Twy~j0K`8zDv()N{<H#Uk3?NM!+#`YP<Sc#t1@E(Sbz0CGMo&%1X-~GIfW|g+LIPo%V68UubN*SYIXfdhF3YKP$LP9j61?k?Hb$'
        'fGo8w&g)t$=DNi%V4JT0Z@~N7RzLGx<BCpGCRBsdoQeMlv*`gAvF-YM&T?(e<Xv~$Y9rYMvu(K^<=IzoR*To3ReOf=<quz;+<ii^R=35{B@4?GMKF}9?{RjU-<f@Tj?z1#ce?=*N=E(6WcJTMRohwE'
        'g*@$;jmSeF%BTo)OqZSyHq$Y6vBlN+<mm!y^G;7DB1j3I54*0GA}-GuVSA5-Ky*p94Tb=Z-^l83qTDMS!cAM%5tK)D;SX+aI;Xrz<x|9jAk%mdP_5&Lj6d=H&#(@e^Hv<YcWj6Q6=>C!t^e`zFVK*j'
        'j~_qRRC9>0FdiH@5Bnu47&{in_vg4!F;QwYhSJnhkU&w*jx`Wy#tOX7K@N%{oPUvRQ1%_=*h1+2-pA|7=lBu3mC%S4upi0p|3jKnY>)EjpA!>M4Lk)SGxdNf-oeg}^t}9xPuCcFQF=}s?MQcK=`*Qt'
        'Jeg9ZuPrXAg^Smm*{-8mQ0ErhmY3sk8pEm2iQjF`>~1d{w}BRym&~R_-CCzU*;+d@*^CS}u^6K#JT3qKX<Mvsahdz~T*Uu}9d(lEsJSwC=f)fb-nkgrnU|3X8Y7dQ6C*pF8QEPpM&K6<>y$f%^R_pq'
        'K>zjJZK6Qr6bCmy=HZ5;h0P+ScB7$Hr>4AK0l~i~OPw-eQmiBR-z7-C_~Y*14lB=r`yZXTKli`;h<%h9Qj#sW{eW`9IZ$bugW=sR^S0llmU;uGKc^Pl-O`zfDbi(&%N{fMa405{NG~mkq+Rq8<AfZG'
        'p^KhGdI9ZHIf9VhEpuyOdhQfqmERSa=hx1e=hu$Rvs-u`D;%j0b&zys=p!9N9nx8wPdX!Y>5P0{(pj5JI$P5Vso~KUmv_vjaZ*8}D8tjAFpRP_J!>4r>LMiJ4?&O#b>TDwVSuAwY@q!hXlOM;N7J@+'
        'btFlmGlz(qd%=yYWBMs93$=rx7m+cEQ~q9b4>VV>^$s=&U2Ap0@>~o9V<j+8gO?QR=OnJv6r=kihZ;DQE;iv<vTZ0TN+|ea!;i2?UJ;r`rLX_-$}bS4N%3q5r}U0{GfJLCh>we!b6h|kE!)ZuqjFc('
        '<z`+_laZ{;$Vr->P~{uSs};2-)HN@L=HNygi}CMB4n@&28#^iPvy!19Dyg=C&=72CVpKg0!=Np;g$Qd=h%#-lHc2+aC!E5V6b>pueTcmv2|poBiM%aV7}{BRNhBk?wE2prWNosO=|u<=F>NbG@v3Rd'
        '#*U}4qM&ySG&GyG;XsZ?@m%oh1dfA5!W>LgCGZCr$#Ifm+QP}PO4teGxK5$<bT)Z8q}?hUY22dDW*~OdE9`B~aufC7sYKm!CaRHxDEU4_8C7et7^r}@Q2ZeDQ?TW3HXKX%G}3xWGOtcL17iqk@;&Gc'
        '$po|}ztdzb7NJ((%{oCZYy+;8xGT7iV+@i*xkrls2gKk+*e7u51OAs%-%qurKtm5gskVj+rVHw<$KTtzEtc-+{SGvMB40s==R%X|0>`rui7D`5l9GxIA9JJTUldKKg(-Q0>@4h#P?Kn&jQJlWLQJ%&'
        '@T^(AvvA-AnDY+{h+9~_CugNO^3syhe@9-f^`9|U&10R2I_mimWC7ZekqR^IR!=3HO`lOGJ`EK&eya#$^CHJqA|4CNnl37OynPoVOEC06Tc|*$K_L@?y)cR6L-Mv9Rp?1dO=iQi^Fy)))WK1LP8_C)'
        '>2(jtU6QXNV*nD8O(vn@>*SDHlEKJjKJP(gtPBhC5xHH`sN9;Ki_DaCjm}g_C)DKx6EP@<$_#01S}&1_)-CFGi6ia)AfmI%47Ba;$Fbwg%r>d8+(5r4${Q@;Y1*x`^O=-e>XI&Y>DlEj<q~{)A!)TL'
        'wvThql<$<B<I{=q_Sl|u`L0zVU4D^6Qz)`W+^G%Q#bPvnU5?1<OYtsvPJ_vcb$7PEe#7Cf_jBxv(>dNGw6~x?PJpvS=ym+v+K8NK3n)sFb$24K1HXsm-odU)E()|P&_TuItcQ}HH!;6Ho*2`8`x0xF'
        'zn9GY=MuG-RBd^3v;Ur^vVx{uJ||bZXZanSvR|J!W%r&yS#PV`vpzhZi)4}GW)ZADZ-O5@p5T$zpL3_Hxu_CDWDcrUIi7X5K5ydwdO`<6{Km=(H`G;-azZzl^ZXU`*5e5$va3AV=XY}4{>w+JDnq2n'
        'CTQKpx6au#U+EkY*P6F@rdxmp2!x_P!dT_?dE)c;S$z1cmNqML`7e5$&FdMT^tZpVJk{14>cdB3Hss3?VYG(W?wN71aQZTRrCs~M$d%9eN9pgrqI?eZ*_b!GEhDYM#*_uu;@Fd@s;%A7;aFdroX9hK'
        '>j{mGwgkxC4&t8CSb-scFi`Gi)~;Jz4nG?P_u2MN;16FzkaZn2d`XW0iaR2J*3jB?O9gu;Gpyt=0!ne%rkKtX^oh*$BeoWVwPO>61mX_1hVohnNFKkB@c6fh`ui}5613&otl%G@<fg;QJNnXr96O-7'
        '36iE_A0B?E{}Bai)MLl6BvkW;+0+I%UbRYQ9LiA^&p%EOvFBe9p=H2X(ZN(gFq5K#8d@ZihY!cCyS&_7k@B%~Lely9p`|lJSET38QF<X+LLb|&X45rEH}5y4C)@YD{D*7CH0mSWkgjlU(e(UHny$;>'
        'yjQM9O@H1pxYe?dGBDjqpJn^Ga5lLBjfNgD2cn&1a3jASoO9^G*>q<a+<5MK@P|}L8O*Z5ldXF}3{NL}FxiRW+xZ#3;9&TCE{1Ra_Y5}`i#KYE)44JJ%O~IO`AI?fIE(HS=Ec!NaUV#AbpSM?d_}W*'
        '>Kd_F%vEcEnUm`+0kSqK*?`}y&atJ!GoqOOylY<qxB=@y6-;$Z=jj|K7MW8IIYx`bGkYShaKO(>@3L@^ng8FBz+nc*9qHb2F*P(h+q<PDd$k?Op4eKjUM@n2(X2UsS)@FCj{M?eZJ~l^TXrIY6HWKh'
        'JfIZJ!BG%lI+pEoZ1;4AE?s@vqCXBGd3=_me%4iO8bni=IvXP1(AIa#i{}9r|GVoqWubCR1&jfYQxI`Zth$g7+f_(<%oD%Qw&cQ-Sbi_xqFqlc{${>sd$ah+(USb~>M7>`JmYE<4shDM!-6PKUGlD2'
        'l~qMd92^YgzK00%I{E5dE$lK>8QifdgwVNkh<w4Jb$21f9$|j`;t#)Otp(*k%rmbr(_NIpI{7=_<1$@eX>tAb$;ygL?TsJ=R^?KASf_0xO*gDnDX60^+m+}xzR-#EV7R`J%?4_qQ5;;L^eh;rkf~kI'
        'GJ-Sj<<a4%^%ZqGe_CG><XKo>BCe!^sAJ&&>_nL^`9HnCX5q-vFn_{wy)amC^0TWSmeq7gwdB=*wE=@-U}S1NJ4N0TIkR)C2U8Q&6o$!klw_aE#tGB+mu^X(7a*9O|H*ct@cQHQ8sw|mf+D%xh}I=+'
        'X{u-bGIlb-&1;ja8Zv192jdxY^swHlG6=mzcDo_N&^i>}FLgo!p0J`IM6gtSXg<vk9^|JLemeSKORlu!(b1fILCb^Drya)UiL_#~0@k^CYNdDWQ}YPL{<Sl`)x^RV1<+ef+`G&*lBaH1E^br?r->Ur'
        'kE9Lh(xXS6(<O3t!|0np%JzMB+gZCaZJ_!Zl;y(KUJvG2irn4;hX@nta@A}1z?ZJN@dr^PWV$-l;S^t`t8Zcel*XRq6dQ4@6x0)|DzQ+x_HS5|EW&9rLFmz{JNhc7?Xw_;nbwQ&$bEqBi(k?yTqh{('
        's!_Ox%+Zl2yW@x)cU)I@$EK55hof7E))=6ew$6fBW?GA_gq^ylD^E7M>}l$`uqNxbagz!6p_YY4ex#)n_O&fF^qbS2@vGhzR<%HH_if83xVz2SH(duf7Fl?_%&uB%<Se$}wA4ZiF&`l>#W$P?KBv)p'
        '+L>H#4ImF)un2B5-gejsbm7WmK3rR1;ooga=xlMho2PI6yA)i@*H3e_%dsv;ekx8Bnu=3SRBY3z*pf>QB`vOH@{gSy&NX&&LLWOB<8;%^S`FIkH_i5Q7)-_*{va*6hl61P?tkoUFmZ38pc_}I{2rw#'
        'm_&ugRL5R|@N8_35&Wo``sh7}_NE{HNyMgGIMm`Y`|pLY*~B~Mco6;Tb>py!=>PE_rC&VZ;_}x2{)EfZo4HOLct+e(DD0}is{Y2%70a{W@2YOV5_uT#*?^@E`zlz10@8>6j8xXdF0=zF4od1wHR2H;'
        '_1dYZlhkAE<917$^2Sb_;3kUgM<1DdhM#ld`2zoL>=y%+e^(pZ*f38n@UNl|73g!>sxkTQuL~kfxBf{gu)4+N#b<r;EStbll&<_6GJ=mStbOkECz}R}c?1m`^kKKn|1c#KS|=4Qp~@z-9PIpegf&%Y'
        ')KizNSevZR#exi|3#XtV?FTt@tq=BrzNS=-$j%&muUvuJ%4Mt#^#b7qLXdmp-?aT1$Nr-^*7R?PwUr?7Mc*sfCHK^q)c@5ej#58R7d_@KM%K)xmkOA7bpQgy<embiD-}HB$@D|^oToJMoSQkcW2O%='
        'jDolH%wcBJp{LGo`mmr$S1;wCbaB>po+vZz;1*Yj5D64wv`}C@`;;jO*;5AI7FiGF;3x5jx~EW66zt<ESm_R76VujaOD)2*FDD=9Oi_q0rE^-8vWxGYzW6o8w2(t2Gkudfd*JJ1iMa9{m6n5%DN~5('
        ')f`$f(@Md|KMNhY<{PQ`NAWeZShwZP$ei#&i>&A9b*$e$1?$@y)<XqiU87<BSmUyELC<>c&lT5wtH*U1mJ9*bU!a~0-q4;ByJ(}jp1SoCQeLRWp*N{Ry}EaC;4TH5ZDCk;P1n!(1%+R~a}3IphE(T='
        'nyqQ7K;vz!H~3=-aG~C+;53eHumZ>Kq&WV!YQn&N3UnICz%cg9-n_ZO{c1MH2HHf)249VUk_xsM%(h?;2=ajmVua`aB2`iOXS!w6>2Sqa)RHg$&&frzHYe`cJT`{u6C4kLzhFmW1TI2_H;9*=YLsJ+'
        'qsd;tN(D!l$p+(>ld@Li5b^JEx(Oq}y9NxIqNHLVkyh|bNT(LkyW0P)7Aj~KUV&>=%qN$s&W7gdENChokZ%v2VbvaJU!MZMd)f**?ZqJGuVSbL<UgPexg$IH^IIr$tVHCM^T$$HohuE5t7y)^%tgDk'
        '=3qdHqc4@HR?`Rlv`NxbqN%>*=sO%*K`RbZNj@=H2C8C@ceS?%Jpk|B*Pw(xKrkK2tl}K1yO3i9*5mjFd5NE2f*|Vws4o+#5k~cfxYa&E+;DkU9{@($hC1$~i)}_5+K&QPFEKy*GycW=jc+MKp)MQs'
        '%8*x5xKfu7{gmHPxU~@@;V~V)+6U@Gd=3ulD-Im-S|JYg*%NVMe4gVo&qM=!n?-}(ZB96G3ZYQJ2%Rk~!CWwl)sFjud%Tj2QLK=Qf}CJ;`5Zp?8KmRPxV!yDM@xVO%IGvI;QB-wpSc;F5rKkba*rYo'
        'd<hz%Ngt<o+$huHmmTW5m&~TEWK6;R;7Mq#h-Z=F#Is0Yj-hxlG?)><D8#{TltRkljZ)N=>f9qQN64e}=FI3zv~GZUSOvteK@K|YR+T{6Q6D+z=s^6Lq+#BX?u1%A0~V(}1C|&0XHp@so3=~nZDG~^'
        '-r#`~3)#brPJ@d&7i-fsF4nem;zB$n5~n>Sl9!9M>4o89n*{wV%&)*9gf&lkyknb`HHgrCA_QVJ@U!)DH2WtM+U#%&roUs~k}Yu``U_Wn<6z!;0IE?le1wKyyNE&J4MLs#SR!Xl`RJAWq>?r2FIK@9'
        '8ZiW20<_h(eL1>a;Si^Yb@KlMjhkt4$;>l0@b40kt`U$cCUMfB+_$Lpna~;;+nmT4r;(AGkBsewAfttal`@;w>!HT>Cx;qN^ojQs=Av%5M%_*)>LzH^P0B~z?m|!pe^}Trxkm?_h!E3q1Q99v071&X'
        'VkwSVSkb}_6XZ~Q)$wGVAbO7eXx*GF`RRsXx3giGq#K4w`3=MFLK%i#M6}D6LOn+3Sc~QHPsBMjLkR5rS9D>&)?=PF`Y}+u$^Aj@u55tF$qwSqX~g}QLmbB*Y=#KlP!8+p&+9(R`w(_I-xAMa=3HSM'
        'UNwDA!k4y>jOsWpo*HCo3jwVUF)}T~mnGC0TRW+~GWPn|KN4<HylVB;uDPpC^qR*lu98u$M^&l2f{*$J+W@84gV#FnR@Py)b!gd$o(lNb-_SZVTob^%5paur5*vo@L$T^mY@sATt9bAp0mVse)k)f0'
        'hp~cIqEtLqi^t{^L9~q%C5kF&5hc3i5aBRWf)vyB|A-c=OCfHCSJGv7#5Trwgs2@tw1mJM_W7B0N7o%vHg?$9Zg&d>f^iNLZ~U}d)NhztO#Oo4V1nX}qgb!dVXfmMlp){8o#=f|p|%{wa40pMt9>hT'
        'uV!x!4J|BQZ&vWK*EYX9ZTFPJq`LtW3Z6d-Z54Hjg)x0GnwRxfuA{Yb(#?cFa#~q!k*Tr~^;vfe3Qb1CYGwRfC-7Q`L?|+@Iv$NU_PlY4HRUa??td>J`e(%fhb`>)JPtHRLb_rSUQ&tYjd+%Y;WKMo'
        'Da!t=D@Eq#VKd@fm}I&{p_kca6p>O>mQj?pi^UQse_1!tnQAQKCq0Q%@6$G&WfaNS`MkiuJzL(8BR63C37B)@aj?%m5w_aO;xgwclYg>sWi8>7#mYAYq5Jj8tZcHdx%m_DlLb8nw{v+a{0JfH2alu='
        ')1^nUf4Y<=Q?A!ty&)!Jgo;TO`h*JYP4ho85OZ!$aA-p(U>f<tbfjH8F<Ze6v#G>>#xuprwIApu2XQb~=NL?mBN&aoI7mDT=EcRUXnfP;Jr-8nxQCl*Ll$LA_F`O{EVff-wWRGZdz196bmn2^4yQ#W'
        'mp33>EX3T6@VA0_^lby(j6y`}T0!4lhGP$+C$#6Vf@u4ZvclflV$qv9bRmVtABm6;(2VVIOlR8N%k+9p89t)zDF#!ILK#TnutDK!JzNc2>=n5}U;GHSaJ!h&wVr~PWSHJg;jOe<?j4gU51j+G<ogh5'
        'EefrTHcB;SnEQc&;cRqcK_~nUG}xhpVQF?c?#ST%gA|Ob!FHm7!4fbr@WQfZvFdg#s!Zgp@1^Q@u_-yp*To|PV>liqlt)OyDexunv6~Y^2^{Ri-AOXBZ(&F1qF_@C#+q>~_Y)6bi&3A!_b44Erwl3l'
        'nwSwAt%y4gGB(6mvDR)f+41737S<MmJ-)QKoG^{~l1zRdu?RNx?)87Hy0!9mWmUaZ^)}T|Ajsa5nKmB9_F!xd^|*47f3bM^BIN~2W?r1ZkR`QQ5e@zdKC*QnfRSkUQ4F|r=iR4{OIJR_25cF*47T$4'
        '_-`;!SrN_L56mRgwzL&m0MZfWgB$FIjuaaGj)`XNJz>z3!NKJaMu`=?=(O%?=cSZqz0RP{Brr5xf@K`btPZ2hJ{aF$MkV`cFB~(S=Qx1j+$4;qhyy1$FS>eQ0^|1e3~MjNQa?_H+Kz={Cqp<kgstNh'
        'qNW8Y@N71l=USY#8kVYwEypY9W{oqWv<7P&;N-(Ol)U{r_$^o58#(4AiD}Ubp_ozKLNYC;FTezSmO=wizIHq?orqH7P%Jf(LZD*|N=*E@#cChz8P{$Qfqr1bo=XXEbEXZPU`vL}hGQ7DFP<hsegN8q'
        'Wy7gNuo+u#3=!j9qS5=Fr?9{EMzSVm>eeU00(HS+ot!4C!^Ha7)3q5=<hxatF`3~)eNhfL!`U0J&~6Qe=NzZB?MWsAFH$oGXSudi6l&WV?2UQaiq_hx`NF|lCu^P_&t&u#;iCHtF|5a-j`|)M&qvau'
        'bP3vF2()`-C`P-@$b%ZV*}9nI+m@gIl|#6~$>ugAkR2J1PD$=WU2Z>TKWsQ~Xy!v@8hp;wB!RCEGd-}UQRWU)*sIX!S4tVWk&aj6zxl7iY9zpqSOSd07Elw@s0(f67>@lG;M>Z4oZy)HTu1ot`kXDq'
        'eQXYv>D!h>thjHaNZsPH0h$Qo5@l@;QATTpG&B4n=B0eXRnkE<4ST`{yg+a-aO{a2xIInb_6gKA*T5x_6@-{Ek&}*%;i@~8F9{_f2@;9EMA8vzJbNiB?~WyLjJS{GZVwUq;tg$Nbtps|tyQ(=d5Oe$'
        '7N--XgBaM!U@y{Uv|Z5Nh2;K<W(1cAIs>4+`jxQJ^~pa(I{br}U;iexAKYQE6xN;u6NiRG+Dq64qO^B6EaTXp900zfXhW-H>LoBhbD}bkLy0;Z#XHX`HTJ<K*iNxex36RFi_)ky*FY0>1~l=oRfJAh'
        '0XmzmTT7CFc5oOeY>rqQxicD}GIm{~5DBKcP<O`-C`kzDN&+^gt7{1T60vq;!|6C#fhf-Afe%!<1a%2}BYvNd*V5j!?p71UpkWEoUQMWb2zLczIh01GO|nBjw0L7Q6=}|~!sT@8g(4naL?Oly3?iBo'
        '_oLJSz9x^l0;X{?Gj1?YeHGecBt)9d(b3mt(|N1VZv2{Z6I~KtGZ^6T1!8NP%aH7GhF9i0%-Z!$vwempThk47qII$GOYT!iF4o%QvhPAu+15<FZqk)RvW3G?GQHwmYOobwfOuTRmFm1!e5c;Zbk4p|'
        '+fiKZXs?x=1!kmDHyFnb?6|-7nplX0x)oN_2j9D3S*%1Ek|Jh2x!;@u<rQ(WZ4r)#-WV!gQ0cxz5K)I3$3<Ixj?6~{#9B*22h#&hgZGhH5bv*EqfwIpF}Q%h`Ee}QswtKdx7aw?DBT_cFKUZ}T(7+r'
        '&6-(_hsh+bhWG}Rze+hOe!=a_NrOLwk0^nEU1)q$v*{K_Q5%RAINQ*PFsMpqE|MUT;Vv(p1!%9B9&qf0Rj?MRo#O5*l-`#FX1xdfjL@G<B&Da;+7?!oC<$koz4U;_I+wOnnERV)#M@Q~q~;42{6%AV'
        '=%8+c4urI;>7KO&@wk^XObqAG(3H>&LD=YHg)b02z3Rr_p^_Mi;E;yBpc%fc_kr$YZIJpe23*5R;4@U=)0ycWHXVhfgu@WA!3<KSR`9jpvx%7kLM(Yt2h@ZNYcc4o-Eb#`FQ&by1_Q8kbqb5cY97{Z'
        'W^BmO<t_(bDqkC<ThK()aWGIriiJ;ou}BT{*V`{trA*6OOT?M((23eEM%)oMJy7ouZ@+PBn$IboB8##EKZ5%B+8hNB%%xtO#*tbTw@~*Q42!ghb5Qo|PvEYvx0Hci7^~Sqe_sFgNGPXZXU^8+G;+}m'
        'VIEPcE)|qUa4ai^Kca}#4p0edQQL{$2^Fa#ibphClkfAVR9<mEoCf}=Pz#2GpT~XZ7zL5y$<9;I%CucQOXONO)ZKaemSRf0ho!{iY=%Q%F57?VTk$Z^5Jj7)=ab?e*HXa~YFP%-PYje_e*Tj~B}FV}'
        'S{bTi3eilyt~z>g>_hl1$7<Zi(u!$2wm=UoNm|u~&Q2gc+QBX{Z2?x9o3yMx*h^mvhu!8-Q{mS>{Q*i|RleB7*1$_<)B4bxJx}r96#nqcDPUAf;z!$w5e@GqoqEJ7?iuwL5MLL`SOmfQIPsCRCtafC'
        'agds<W$tg;DAXAwo;tZ_u~jvn64RhhY15!v<xGQa<(LLt-{O+01A6qR0)^EYtmV)HGt3kbvnc|W2*USXf#mEN)u*%>)vW}mR@#i}Qz9=IBB<&PfgbQXk(CCK(1-f=S=FTW&|j~&Sah4+yTN=;q3<a%'
        'h9xZic(M;o@J*6PI>)Y9eJaiolV90lvA)o83QH7mV^a#$$F`JqA%Q&=tQ_393&&N8>H2m1s3-G?L+lm^B+}A6{v@^WCE}9BTzzX@tG`(r_DLrl4DZ_)&7lf?TZv&bVY|meC^i8i4AQxH+xH?MeI~-v'
        'F$9Z-3vY}RZA(}5Ws#Mm=dbKlpz?)_`#BI{ck8R8%(-QhTYm2Lx%i2tNE`8<+9)F=s`t$tcU-~!&>XiZ6e%%m3D8WuSVe@3J8q~(@Pngb$$f@(kTBb8h%_Mw&TWEo6F)JFx@7D(UKKN#KBu~8QBrGR'
        '9hjw620uJ{!)_#G#N?tdd<VnrvJM97SzJBDUH?>QX@pdQrFsjyTaTgk>N!^r{T+04!tO2Zzd6_WQ`9M$Rfj0j%5d@MmR8w%TZ7_m_n=C(t!<&bOxbt4%@AU=PNQmEyu7P9?{$VlGa`B;p(#4_Hw;~`'
        'a7qkA*KMTut0-OAOc$E%Jq^uf(E(-no4JoLZL3626VYM6D6~vh#A5u|o>9^Sm8R_?(_d3GDV_W9Pb^AVmg1np;#v-TW%vV{Y!)$!pdU8zKcOgx4~2FTGXJj*LGWxkh+r?1>;qo!@s0j61wsd_e4rR^'
        '5)*WM8AT_1T5_a70*Od0x-kHn4pVp<!=?#C8<6tS1!4=E^=d(kD(=>Jdld>S)<RYC5%sLTU_uiq=ys?s3~W;hjQrGhAOP!9czgr`O&bQ;R@<wX!IyHx?bkLdgTRY*PQ&1?7)WvG%N*Z@HC#<61N<Va'
        'fNkmkuBd}KB;qNK7ZuZ)K^)H|ppRI*yCENNoc}~oeNATibUBJ=3mdbk)YCT%ivJ>TA9|8@Pv;cMlRH_i<&u?fB#1XI`SQ!B*Z-m{pt45?EyGe!f8c#O{SDs$KXTYa$m`%H)ncdM#{MnGU-1^Vf2R;!'
        'ZodRS;U$$~hbHRJX6(e<LMVrh!ad)FY7k6N!uYi|9H$e)sm)Nq9wek~%TrZ9iqH*ESM^Ji*I8T+8?F7w8`tCPd(}@{Yk4IF++qpfgDRz}6o9XQy4q9X;yU_r*3Rz7C=ty*j-X>vK1sapnYPh(%7Bx^'
        'aUHF`xK4~}<yESOcc6}002c?Musgh%290dN5F``jjjZ>fsnMEBZlxM|wlD5o7Vlds&!`bgF>(}@+0nb3g<G)@uik^e9ClxUnox_OR-hWzWHrvA$4>FKI$={v4yf5oL2sx|X_atJRndpFsx}bI==ojc'
        'Em-=fk3u0=1qNCHPbkCwYy{>$P*p?$jm)C$dWttmEuh22(34#AbQ14$$`Wu0$HfF?0d~W9Dn}jRZA`Jas`6*n3Px)LbqF(taAr@jSQYa3qR0L~2Sw-0umt>#YGX^0&1MvD$Fe+3WZ*BJjOnUB<I)|P'
        '8KJvc)66qkFc4{ywFL#JC(K&Pl+jc>mkXb|0#nSOqjOc6K<tj+sh>j#83(Jk(Yo0hYtHc2pQ5q~n}ZXztK7EGXj@1ZGZ*R?Z41Rp<LmT`7DY1Bmo8gWNxx2qRG>P1X!Vp~q1Dr<o`et0;yozUM5~2s'
        'PMvl!oEjlqWYN|17a4`qxoRM8mt@50YzDzjBLvy}%rKa<E9zltV<CimSH--u2IBHyaoMb29xKe`ByqV8XYY%vVu^J8GW#lJIt7$~O#9(HRsM3|v)0K^4J3%-&gA7U?o1x673FgiTn|w_ER%8(Kc0yB'
        'E-y$G%&suPuE|e++Dd(MGOWPYQ$?V$g3^8M>lths?^M&YBX?cXct>sZGJh^*3PCWpe*Tol$4Vnw*gP?pV?_b7d8l4`O8t83aafT>jC%aZr8`1(TO0X~?KPwN8dTR>)m~X0$yD(p@Y#LrBbjxVedOb='
        'IY9hGAbxT{P<^O?-N#W%txTofbO0#elKUOoLy8l_V3KJsgsJbCZEfshw9&7O{%}>Kn^tWLy;-KXqL;Ttit-khWmJKK2VGLB685ITcvU1#8QK<mQhC@w@!oRL?Ne<QialV1*=7-;MhMH)w##!JyWde~'
        'L!hkwMixi??T%S9Hfk-V$18z)=%Los$7<{~9id2|cAe_J0xe}2YHMb+xJ;xlFteFHdSw&l=?=Kq!o<~<M%%mKVg>~ih7aK(1M!0j6r)1~agKfzEJhdbp*Z(Y%)wFga_)Cdz&p?gn$vfgOqt;_4Os&R'
        'vgR5x`*65qKFJU47ma_S^T99?S9gx)twrN^IZ3LRF-u%OAi~=doe$9UFdp4mTyJ%-GhKJTbBxlmCS)^qrOE15VSfi(YnWB-?)6UH2E$IKmUS$zu5EYeV!>U^F3M%RM$PGXQ&AgDJk_D`UI-S$>%rD`'
        '5NsqAQD$<`>@_g$`}{|-fXdo&Cps$k0!|LPt1W&9HLlMDGMvEzuF|^`Ws$x4uodCoC@B5jW^--2RGXtu{W&<BXjU&!+u2GIwe)k;(Rg7j<E-9DRzG2{PGN{<=R=IP5N^&4ahQ3{Lu|J&1_AQV)@{b0'
        'tzYSPEJvs#*jwT`Tl)wmmTJW>twkC36UATDOy47Uk4SN*r%Oh)qt(j{)hWY);|$)z7VHG+Cq+3m7>J+N;K@*&ev_^vm3s?myBu1u*62w^#2BRbIe`=ri_`8<oZ|1Qknt<Dy-cB7Rrx+0rGp!ph_Vn1'
        'RgKm#xNR0U2i}6WIZ$)LDWqMb9xmduw<+OAI*X_1+}m(U`0=V{oFT@8`{=_~Gl6zt2FZIS7ta82oT)7mLAyAUpu|8s$Dnk321Pjgo#J1h21Xg;*v{2kz7$FXMQVN3jtZ|NNx9)N>X&U97&u$acaP_k'
        'Sx5CBIb4|Rj1=na4WYTZg0!G9gb8H`BV`V?UWG8DEi}cfQt);QZgG|3T{RSG*B(kSUns|0BIcvB_E4Z*Dklb9%y?b|sFco}r^E9=yKtU(IWJx)_%25}i|3JcsT@I3f1`A08fBtAwa6uwLjctH5GeN}'
        '6-}$zI9xoxD5gCW7ooZjfviDIP)tmFpv>}4oA+udKqW^LgjV1qZYGGBs0W3V6kfXHY3p%{DHRd=mjPeesbf?VtjEn_q{NrptQMAbLSLwh9jIz2j&-pv$4*3KM><yrItixgn5*&N3;a)o-@9;;qToOI'
        'g~pshG@syLACY=qwnjh=EC=PN<rHWOwLHKAZ83<P{2~Z5ZB{Q^-!Yp~=OoQbnLkdWH|@YH`^CLj_@0_E3YF`Wv5Bk`-D`0yuRzO*j33#v{t8#l@l6AGu)_N=9}2~H;zW+FjrD=aN>>{|pm_N75B}Ze'
        'EjyH#;VlwoMV2tELt=Na(qK~_{|WzE;rsXOAw?lVe-VVL=}=1sS8C=zptTWPZL7_*NU6$WO&Fy;xIlc=;4oO>KN4}V#8+(`LDUT+*jQ^e4iWJ?DU`DRnt)2*ul;9ZF@-myo?E<I5V}&~qP)u$F{{!&'
        'RgACIr5<htF{lg_(MLPhO|<voVzEbTEwYdI#Emd$js4&Uu3Qu$<y-m#!RU@(K_d%028}!@{zg}5gJsA$xl`em5Ec$0rbD)1i_2K^EEr7@Tzzf0W~dm_D$kKrz3#Ra-%vBZ%1pna>+m2fJ_{vf7B&WB'
        '%?Hs6b@GPnc<jZ#+)LqA>-O>19xE-w{mzOJAfbgEUm~>CU?TBKU9|084x<!)E8(ZM-zfZbX8QKQ+N&VX`%_s=QFpC7Ek0Fn9W-Wbw*(&NzbO3V!Si4upqHtSeiJYo-4)X>_cL5b<_t@OcG#ehy{X4q'
        'Zw=o!=cY23EQ#Uh{^1I2AhJ#jKGcDSP#ocAajgh7WjF_|jOq-F>v}UOIKx;<3b>ZrfSD~2CZ3Y;Rzha?Y-ON|`WaM^!G#>|8E9^VVzx47Yg1u2sxZ445Sh=Q9vDUKz|BALU$u!wW&fbY5Tn;vku<Tc'
        'B4T!a;>eC0T)D=77$7`SbpJuVEfl<t?-QaMHaGCTng+F@B*cTo12SRiQfNlH6lHp#4zRhIO*WCB_}<pWPws^tMelbMK2J<-HY_<UreJYOqCD?vkEM6!SljnC^iqK6eEr~=E!Vknl^=@X(PXh&4iHO*'
        '+ggYgDap=|VRPqaUl4N`I)uGYjVpC{$flWlwI(w?cmu0~pC7ds*|-!A71cdZR{dBI_%SrJmIXho1t}Dm`I#O<7p}P`+d}PrFYRGzi><y{6|bp>iuzrsMeHvq%BatDU;n*u;!p|=cd?NmNKC{o5x~Ve'
        '7RjOUBRe;J&y_>`Ks@iD@QyKk!dr+H-d2(u&Zul*L(SUsr^Z;C*a%|K18Oso+GGSXXeegulv|z(rJ(|3P=>YHL9jZVY;+u{wlDaaGHgwtwAqxYx(Z2@W~K~r|A<3rc3W&JFtNI-`nf*M>a6`MmN5zE'
        '=ixA8DSt8@R@L6vj0xI!9=rhem{@d8-IYTdbqEVd&;t^n+%$?A_rZj5;7`UPM6KjR?D<-@^Mcy*4YJ9-QLFIun$9O=#$|kKCff;~q)O!!)6cc|{q85x^=*Y3$8>)6g=Krb<G+jL`5J(M>L|jHmk)lK'
        'I-I~acjw7f`?zw1ZymzBD7<a&7sABTy0sb$syx_54ac8+XD=~tu4AXc&AAfAJFJ+tPOKTn7Gg0d)si}cV!Bn!_LaSUKG|4jCPLYeRCPHynsCy!5Ga#OVwpf)Yz@>?P5RcfYcH{sD5jA82~{`*>qfS5'
        'E$VvRwGQA-S)7=jAdG47pIAlQP&7^4o7vBLx3IO+_G0mj6L}@MYwx!f+d^}7KJ<d<^91P1mWy||a-Xkj%mXzL0Yigp<Y0YzNq75Ii_2Z{nzvB+T};x*_uPMWfjXkVO|3w#`Md)x%q-@TuXfCmx};X2'
        'Gk<SR6Mii23wX<rpnhSr&KGYx&%Ja{PyMk1Uzp&b7J&+;W8nArWyUuORjo?`JT?j^JZ3@gjHcq>8ofMK{Z8aK#MN1&^#*q&7x6HZ1zth(Up3DvXC|GUe3mP=#g1f$w#|9-$t@-+cg}+OuPav+5XDhc'
        '%<#(aVoqQe3b3|I+-&u-deK$-K`kMP$D!;>AegJ(X|A+b()=w_VgXnSsA+qapMC4h5~XHyG*=A_R8SOmSNjMLeIre_z6l{l7+}3;*0Y<T5YMh$`3uZv?<kX6Ol~fow8>np4Ha?QYQ~BFNoSO^HUC2M'
        'l|TiCVmt$#TB3)*&U6B6VVA9nSz`u8!N9<(Xl`CpS#strB1#eP#F&tP&x!0MEtKYWs)9N23VCuOL*ve>Ndex_-|=2wyysn}kh`mOJ9IEwgSc7k%PHPk&()z6sSd_Pu+~l?uzkF+Y7H1hJD$FX){mhp'
        'gqp>h;MEBI`3if4{$_YsNA3Ryr!ZqAM;nDDnb-ys@sXG*lq`_X0WbQ7>Mu3ake7cl^2V&1!0pBE>qidMbC`NYp!Q;Rv8CfDpjL;ZQ552#zv)kVkKtPAs?LM1rroxm(#)`wL!?+`ZZipUx8uEoyT#bJ'
        'PaSOze?9JVi!ug<|D<1RO4l|+dkRvQawTJ!g<Um^^QKAq?5eI}5KS=qElg9FI^LW(9Oh_mHMhCwX=FxQ#~W}(O?4F|m`|Kj_Wkly%8u%*srlalY)@r)*wH>>n-QkJUe`+7BaX*k#8yqs{hD5EM}1-%'
        'c&aaFFV`cUe~NHgAw``=de79F_Gt`KC>0;2?qO=OdQck~wpX*i%tRXcUp`Ec{DJM>2XOZT*UJ7r`yaU#UFuehyA_9^V$iX;#pRk=k|jxUlk`7>RDzCQqVE*xL;C$#`i_2&N~h@ejC6y3|Dca7-I4yJ'
        '-v{)OrH2wovdm;x`fV&Xq2H!*Q~HgNJ7}=Qx0qC23XlwK+IHwJxsQxVNtE0r7lH86BfZRsxTHi$ag>(nT2VSOP(2SiGSInF`qphNL7uGD-C5-2{2#YGe}=xrZ{+^Cgt>$n66mwikV@Y#4A*mCcPrq}'
        '=uTgYv9IyEs9nG(!euCZQe37vKC2y{&4h0syT?@5CG;`4dTQI{uI*h@v_0B)TjI9F8Gq5);^Vs6@!9Ko$nm+MeU3S{IUjrRlf_TE+VxKncap-aA`6S$Eq<fO<|6xwoGx;=$U|k2n_KZ4%6vD2a!mPu'
        '&6|02R8^kGf47!YHV8`rVaY-gLJ^j*1Q0@Zt79_s04nJ-(|}`!Q5p>>whlGNgUi&J({6JzbF`h-5)qLIg407`i;brKm^n>LHy#Jiq?KlL8rh^pX+hf9E=}Hi?yZ-qS4)x#X&mdGPu_j+-Sv0B_jm7m'
        '=jD)2uaCLsO!y)%Q0OXj<!vy3Tk|#-yiItM9B&t#Bz#bCjyr{g!wRbkH!=oQj6^>6A0&Q`WrSfeK>{*dYGksElIgNYM#~bpT4u{Kxn1VUorI-wpFAK<@<YO3$|l(@e<d#x*2*i=F1N_5@=IAK2j!UD'
        'At&UN+%F%>8Tluac2-*DJmH^FTc`Ysd@f(g!*W5o<WZ&N@*|a}^5ii!NDY$5RgoGZVdYojWTPrmWzwc9Ri!+uCa8dHQ#GnicB%zxf$ULNsjK8ARJu@psurmwvRB+{tQA$`tR^+ZigH$FwW$g#s3u!s'
        'DNsYKFjvBA0#ri)YDmFdHI?Hum;nu>&aqR6ND)z!yE?fW(RU@EI}z?gC?`TW5z2{>DoQz#?o^Z!kvvnz2=0sqXIWD@p9V8@E2WEAtljleB!5rNyWk;O@d~uVoA4Ib4q3Hwk~}&`A!X~HmRZg8v6&vX'
        'N@d2}zaqz*@D?0`U&CSeA9x$yf&Ycyz!A_j{1)Da)9`_##v!(S%Q)&<CvdEW0K{w%)h(g_Q5o5<zVxSLMJy~nQ+_*R(q+afLcSK#g}B>n>>9R9Yl&;2)o3A)oSWoM>lyhEtky*iY;UwtVb!XMF-?fe'
        '&K<&AEu)O(u!0&Eb6kYSZD7VUFozms1dN1HPz<AC42*?wPy(e;1{0tfCPDyeU@}aH8BhnaVGhiN%U~YNhk955-+*tzx8QQP0+zrva4jr_CRhf`VFla+_rjy_1Z*VLlN>j}Q?Qxyr(p~6XJ9MwHh31c'
        'alRd%BfbN65`P~44So#&4!a-%yWt>wC=JZ#2G)=UCizzWx^#Jr%?a$e#njM1=?#?FfG^raxlh4n&Yp%X#Gip!J7Ouf5#J8a*}3xLxtyt!Q^s1H*JsKdrk%QGkKKkuy>2;+7pc&*7xlT6pR-~shz={P'
        '{gPu;;YU5iMnMr<t5HhQcT%rtwdt!-qtg;msMrN=@PHR`zz4b7k3c>Yz)YA0%h2s|SOKfi>N>972H%I<;S6;a(HcLBFNQJbdMu2C#pF@uuS+_)r(?dj4ie+v5Fd9B`45o)0QnE7TC3As>GoQ>A8lCS'
        'bL)&;fG*}wKIK+ejcQ6)Y__&BAClV~lACDf&9H{~v=(lGTj5>obQF%k3ELmN2dAj12<!PNcO>yqP)xkm>QLB4VHeYvLTU<9Q;?d1)D)$LAT<Q3AxI5DN{Ld6&K)I35U;z8b}WY#uo~a+E;c;@C*eIf'
        'g)NJ$P2}2%N7pvpiC5RQi=Y}j2>m}~JW-Io3w^IQYs(Zpwpiu_mN_p4)YD8o&D7IOJrQXk&l<{K3%9_nrXJmoW;{!B>J}{4g2h_M)k>~Lay62xkz9=^AcO)!C?JFaLh>aVD>AyQr?vH_M2~X}jIH#Q'
        'FjvA{33DaPDy==+Alfz<Xp6Ak$xs*u7vu5D$u}OD2T}=DaH+iDm6ZKwa24n^xDoyw7Q(mTFJKYqanm02YL01M)1lMrxc}F1Jv77Lz)JXAxB+g2Rq#Edo8}B&wjs&OW}02kv3J@5eR<Uv;3x1R?17iy'
        'r?40H!K<(zegVI<z3{uV=>(jF_uv%ZndK97*J)MCA2@zSKR@UA1^f{%pj&*7@!mzO#D3z%Fcoc2gXw0E6I6AiLqlqb@tj@SGn&<WiuR1em>KHZ#(VggwIhtr3^8khq+3qv74}Mw*F()w)Eq_4QPdnY'
        'UJ?HUZmm-ALXP%SkPCT$m%%Hx;uQ<=iiKJ2H_n(9KlA>{MXU*5O$$qg=x3CY4dsHi=8N-JY9I3@o8RNopI<|!i?mvpbvkw!R$5K*JNxZp7>-*V{C!8q?L1-~gphUI#80P{nQ|@jPv^GQ<8@N6hkJ<Y'
        'HnwFfDPsPf&CV27m=Uq_^!Y2vlrq-u47PNhw<n$LOWg0ila^z9&!r`$>rC#qquf$$BW)>^CRP)+Ezl(;M$TFvPaV`&;ArfRhNY{MIV^^dPHoa}vd8nbcr}4|31{r%L0ho_>kPS$#zxA%cUt`2>9oQV'
        'ajl@_9<Y{Os^8-SFCx*WtaC*BouhStja)i_yyeyrDK{fh-hIVxQF)Ti%I%)%R716AF=}b$ygb`k6}L>jt=AyR_%w0XC@<1mX?m_uZ)s1ypf}rEtgY11qE&5sj-XbxwclvJK24XQM5{B6DKn|DJ55i1'
        '2;bU@4`{M#tu?0RkePRZ*!;8Sm|eEj#@(nXvE9_!n64%($ZQQeubH+-W5-@B-;%-Kw)Nu0!o8GrHaq20XLFkGi+Q9DXC2+`FnUT^KhS1(tfPlo!cGNX!}`=a+9$?s9r_c`yzI(IT7^^FFyQ*nWW0R+'
        'fXa-obcy*%{Ef79M=nL31M#K(tTW=6e^JN$FSjc7s+K`-dh~Ynw#(?VPaQpJDDy6-&px#EHe0h>%MyEwzITt8_!k(^c<%4^H4eWY^Y!hFXSi=G+qn;S=S|sbo$tw#$)k$T??|<6%D4~Mwx+Kg2_I+G'
        '8wEEx=T6M`CFP2(bGywxu~F~-oL<RV9J7vfUABAbuR;<jGccMM!T8z{xs)~bwZ|~OT?5$>T0ggY)~@%_akcmpPh@HO(R-l(HcvDmJ(?-yg?ii%CCYmzu{!oXo~i44PitNl{p?7e<+k!VvdAB}s5(0n'
        '&pSQufO=RP>Mv41W{+k@C!E|)^JE>$IFDw=>dUl0KpCys%tg|z&#<$K*J)HynzRquW$LU?-%0dbr?tuP+!6C*H#=^(+r-C=a&|eci1K9d+;Y96w7%`#{M9d18J`J4y{*$1QOEW)9b~;D;>qK6{w}i)'
        '#5}u0o7Xs>yq$i<-tn|tls#H5k)03s;Y-qXTUq#oi1xU8{j(1C^n90ToQ+QiUSvN))>~F<*ZWe!$mn@kV%_L?@@ehqxx$(a85G2N-;{XgW_AGf9Pc_J|Bt`eYUK2s*}X&2z3J-cYfdFSan~o0eE+?G'
        'wTwC={hP;0=}z~*&aTs$*OhGigSFmzFt%T?9@Mee-yYK1DN=VC{kGBRtdh-_ui5Y7o*n<xPv=?wN;9`S{@x_z8DD$$EO#-7FP%M;%eHpgZ}mE}+{cH%3R^pD88z>^8&h}l`mI~{TfS5;tbJ0ted9S3'
        '@7H^KUlz>tUeFO=lib?=TE#pEcIr3v-7{4m6L0CdpII~Jy)DDFC$oB=mHzy?G;K%MkRjhv$C*A~FMBfV`zq4kC7~C+kFCu1sm~tyb}RAJd(`>P%6cfx(t*UTD5<1_7xi8#^fmE=N9F7HbIDLqav!k='
        '<VB7z$p`WiIYW3~K9Y~+w0t6;$?xP#xgh72QhCy;3e_O#(%<tbQNz`E<x*9uMh#U{Rh=qUbJSc_uD{_^75W=KRjC%MC8~;=)|&4Vy;4B%Ng-jV43c3oN`~`<?U509U!VDIak7+4m5h-|gkqT@wfvna'
        'vm{sQWH#yMu*!{<D`gS678883gis+@6FhQ_G*RMr<hzu;Ojc0Gb@Dy(t|nB;O*|u2N(*7MtdU!3#X7m2n(vUiXye_4YPm;#KwBRm)XRhN2yy*&WSKllm?8fvVHqb+$djbsBu`16Y?h~Gf^3nk#M|Uq'
        ';@e~g@tyL#jFcC!tP9KT<?qX~kJ5fl7-zn$%$Ec5Uouz@5{Akf(jhtWD>))=d6!TiN97o{I8GREzP>Dw-!ejeGeTZQ=p*yZ?^)vK2*Vh$?(ctR%cq2I${z?djNxZk?MuP}`6Ho*@w_0j8Bry5jG#;A'
        'DYtUVOy%LJaF+5aFYz3eL)@o)#B)_Has5T72L%+$H&8&4cu~O+DMAOsr9}CaU#6)MYJ^NtBh@IWMGwVX8LdWhWsDjp0ac<(Wuo~4v<RJ)%Ul#RUM@pJRWd|PP}N+Ys3uZcKm~|TQj@q|qiTpxRnug;'
        's#UczUrkrjX~_&VgDW%DESZGz=EzjkH&?!8z9B6#-;jFH-(ner2A41vF2-D8MX%AHGWzqNmNMd6a~|`>tTM`reK)I&{)WqRMqU{emZQQeh+m2FJVtrSp*&@jH^eBf&?qm@C~u@u-Z-PYVMcj_jPgdI'
        'yt`5GJ#w%4y898@sMR*!s7)EQxs2MBQQKgnwi2VZ!A5N*sBJs(=g`~;G`E|SFX*pkQQObRyN}>DnsXV=xsB!ujOLU>bGb%y`9^bNjpjxh&E*@-70ZVNWh+mAZ9d!R&t>#C)#z`C(VxrcuTnY*wMK=P'
        '85LF=71qcXgi52uSw@R<j0z_i70xjF3mD}EjOGFk&CNC65-X#;kq+hgjq<9D@+yq-CK%;a8Rb<N<&_%cjd3V%vQgd?qr9OG<@p`T8;bHK+sd10lsD6%yopA6W%#{1RIc?m-RN(gYETWf{_2eW3XT5U'
        '_BZ#{Xw3P|eR2God&kdvxmxJGPwKM4_j`^DWRLf-Y{<xd?t$lxEO~|WpOG(>^IV6VIdX%mTK2fAt=Bjf*zpcH2VL+n*G9l&o=0Sr#=DZd;JH7ApUF($e9H9oK&foVhTMGGH!hamOM8;2ko9TQ$PIBm'
        'Ax*YudmoSC4az+4I*v|qso#O;URjY1zVC88C7TUDl$$ehDu#C#$LF)d^{Mz>KcLL_IZq|Z^{C`|qSjt@PVR=y>YTM34#CIv`O9z;ehr=OqdJ{+3if(dk$;s=W72)%I@%qVg|3%nv(Lr-_8xeh`V)L7'
        '<vfnhGJV!|x!LWO%{B{Rjc1<RlEz19aWj3kal6EC_cO+BN4zKgLFVMNN~6ZpELZ6BB-YBkPP`*!hxhNKE@u+sy_4~&kU3goX3SPgspo{O^A^em_Z70zb4)gRK9+mDljTm&Z>Z~2@;o3ncz(~3xOXCB'
        'wnVmQJfoxuR=Ylww_zn5hr8S@@-W=xYbX6ssqnroce;+tG}lg*<C-M@spIZl^00O*`k!|^AtkPnl&M)Q9qx9xU$$smS4#-C<a}V_TU={m=k#M0T<cvVyWn?l9QHwngM+XGj=HytxL>8cF1f?o%(z`E'
        'JKWpkAKg#LgYJ!Tho?i<d2Xd|x5<s}hvfV2N93lQU&x}IwX(=JSXTMokyEZ8$qsnT)2{sP4tdixL7sG7&NdZ%Tje$1RwX$<me(}iW8%lBEza4C4+$|Zna7^G*!cb*RvaE3',
    'sansb':
        'c-qum2V4}#_uu6hTpKFu88xTDE*5NvT|q&`-g`qp0TGZQwnU6Ij>Z~$Z!va_G4`m5#@>63F_y$wqcOg{dk6Wy**oAUM$Aw1`~CI9ZJU|*eQ#!7nVFq!+o@AqDUXyW86=-3O`E!Zbs=(%B)Qy@q^&KQ'
        '`S~}^JugowN!nRSlB7P(+O_St_Gb&D>nV~{tzff`og448?0g|fzb&KZ720;JQaxr`q3x0+SEcKIL4yOMYt{N@g(Mm1xuJMyNMLZ)dCwQnvy=4a9ZEL}HO?JC>7D7ibm-u?VZL8X@}lzSIjcW7a9Fh5'
        'wjDi^%hQibWZ>YC3a1)H)Ae*oa>^ea6&shlQ`$(64$yOVNv2;aDZgprs=oQ^|0x+1N&NdcvEx+x@rwCkQqO|xlsj~3kenpjKgyTmK(d=88RN{CUd9$&r<dgLPi`wo?et&CnbmdbCXozS4d+vIy})*K'
        'Iwfs%T1rPLhd~kt=R`@GD5Q{5Mu(2AJ4y#6_mXZlS~(8LPw4h6@yxjoJFjyf05hpEVUwM6N`k0lKbIvFUD?i^Bv&cIex6r$mqysnT_rDhfz(8blA@*IQj8QP4U|HqI4ZZgR8^`bdDB@Zx)Vaj04b85'
        'gitDXDmRAmgws`!p4wN6r(-DHi;-f}rR+$@!BlQzdKMuCOC9KXAf=9w0_nLZJB)I;OHJu{q+V7>IvYS|33>`a*_I-LjzM%CNmn6Mk~@_WNk<!<I6KOYM7<Rq+Y(12tz*fp(v?t&?sU;}$I|^MJ#96~'
        'Q~z^!K$f0v3YtJ^DE)=$eDtSZ@g#w+1rG64(Djwt>*sM&T{;T6#u2KzQWg3iOJxdqN7KDnq8O`}<*7?>AU$tO`CI*?Jd)l@MVl%pYFR%z8*<UHB%yGor&Xjn(nrz;xw$;rFx&8jVXu2Z_ag4a+)KKb'
        'EitR4+h2d_EvqU~T_$akTj*)_xU24k-A#I$>Gm|=rL@$fZb^QUbSwFmmHt1w^-_|4DoB(|(xZmb5$UFrn@Hs}EUkYyMeDt!vGkYxo}5eiU9K-B%Y|fv>@0iAW#poAe))Ylk6cVHE|-)`%cW#l7A-oD'
        'lvh$Eqx1pcD<hSsR_aA<w4PL-+E;6-4N0J*)J^J1?Pnm#CR~b?nVe5{kt@rU<c1`r52ex4cxjR}Q<^Q!mljE%OJ7LqrLEF7X{Yop@pD)@CY_NkNIyxpq}$RR=~p?2oL5%l3UU(?<TL3HIk)s&c9m<&'
        'jpV9wb=h66C|8kv<Z7~qTuZJkH;^vNUh)UBuk0<?kW0vQ<vMabnff;MQ5Ri*<dAYxuPY?ICl!{8NEM`t)DAu5=28QyyJk{z$xmt`my`UZUQ%zVkJMKhBt4W)Q_G5_);^Nj+z4qD>E6i_m!?RcQ2i{I'
        'R!B>vC(@VFUTL4SU)nA0BHgz~x*}bbu1OcAdsNeRNlOfqa#E|wMZG+qG)BrVeJmA_#!7C|IBFde<p61dR8*QOy)S)AT4S12Oqwngmu5&Mq|c}p=SZcbxl(Cqo>W#^D3y~INR_3f)b3VNOIk(kWHt4f'
        '#c~U2jZ{NgE7g?N$*rYY(k7|4w3%Ak7P%#9+`7^RY71XUjieotkMuS5jqTJ^zmZyyhHEJuq;`9Vw8|0cG2fGpI7<ERxYSuXK|S=O)Kxkqb(hXbJ*4w;E9oq0$V=3#u2aAJfqKLZ(g8nG|GP=O<!9;-'
        'zmUF(lI~M4`Ar%kJs^GgRBj{t$xUT{xtYCZ(7)ubgdNEIPnMjWBx-K?0wUu=Vk&nG864I)Dk50iYNjogv?a2(G>@b$bJCU@v=z?yQyv5O=5a3G{NpLpIJY12<S>!lsADR)&ZOL7Cbl%+hGJwOJ={!+'
        'sem+z2vC){QbT^9L|T=aaD7t30n~VV5OaeF_DHIrsZ;@Tsd86Q6a9+B^gW5;BC&l-`c--?{Vsu&B<G@z@*Z`QQq*m{<p$JD1LSsc7rCb#Do4p9<nc0>Ka&^AE95Wa&GK&fJNdYLR=zC%DBqDE%P(Y$'
        '{FhTMr~FPuok}>BajNR%?bN`jiBk)wR!&`=`Z)D>3U!Kdigz03^pVqeC+;-UX`a(+r}a+ToOU|xcRJ>D&gqiV4X4{q_nn?Py>zk~WP_{0XmB@FG*mOxGc+~?7}^@T8u}W-4AF++hOvgphFOOBhJ}Wu'
        'hLwiRh8>1ohC9x=or^dZcP{5UI4~$CD$=)qOvum>->896ks*Vc1O~;&g)|8YiwTM!JRl-uSd-wWxWJ&GkjS_uL4lOoPyh9|W%bvy`llxGw-w^Ar)ic}NHaZMv($9)kzrM<Rj=MWEk*PGfiVGbVG+S0'
        '0k)z8^eh3k0s~TWwn)pO7gEE!m5$hU(YTdPxlP(FubORafFlRCwH4e}FSu=JeB{8unE1gFf$?!2($d%T?x3gdsNd?CMy+E|NN`vLrKVKXtNC`)Q+3u6ceWMWSuePAOjzW=&W@#bw(-z4t*q{8r#*B!'
        'JyQ7#)C&o;l^AHt8KkEPO3M_KnmkB{5lo2#<AU|`5L?y|y_}HLgdw(~Li98dQIP{<2d0%bP)|HCL-o`Mr8)^sOBJRw8)hp%OwST#D>W=UJY%)gilEXW9IB>CgbiNgz(|MM@s8B*M%fCD(hH4p6kd!&'
        ')zpg76UXYeV$&$b+N&mx@aieOYsBd(<8{R1R@KHe<83tJbsF)amf{@=#oJg(NGo=D+UW?L<cM?vs!_*FKls*(2prr$IFNFC#>Pj-#wA4Aj-fFjwmUii->QKzF;NK-Ap_#{lbEo9p|-R5X#Efzl|Y?K'
        'RAfMlRz#^2aWiNjl@S>c7#SQEq!Vl0#LKg)t|i?&2e{LHciTl+tb3q42`iYYKW317)ByLG*uk-$O`@WQ>xA5^lT_S0g@)MEw~L7i4+)BM_l=JWjf#o2-AvKD`jxn-++S#6n^!@Kdy7N{Mp`eEiIFEd'
        'kwKJ7$z;go$p&%^<WD8itE4ogZBFtuXQ`Yl&o)RNk~~i)lPm3%r5&=oz?qD%Odfb8Nv3F{vLr8eBBLsK%49_4RR+?_WKqdPks>C;D(#WwwN7LorD{&{dM9!`<V{YbmC4@8TV+z=!W}y3B!9`ITC%)L'
        'lIqChPRP3@GHT?Z$a`c`;N+%|ZIh|kV@~pZSvo0`p(WK%Mw~1^8G8AEfs8+?X>tdobFy?smXA1-V<4Z9$T^Tt8pukJ0w=Rc#(~VBOi{pPNxC4*7Yt-a<tq|dQu(Sx-VixC@->6hMkZfC{?Q;JgX<Dm'
        'OA$c)AW2tc`DZ6`gQWIO@?9sgxALz}WJk&1liigcIFaQgOG8G2jH+}~mY+IHU1ga<x9&1IM&upIe@f(O$uDK{FQmnitjXj~$rcfgkaZ@bO!iqSkdr(f;gI$dE+v^YDW^=vj$8rqaLB<S4?_fC11ScR'
        '$m1c0hCCs%jAX&dy&;c<90d{Mgz9!XOd?N+TtM<+$dQrWm&v6gFOQrX@>s|zB%g&`MDjz(4IvMO96a)%$cB=~L5>G`UgWAs>m+iT$bTX?hrB9s6=ifHw}uQYIW**@k&{S17CA@cXOXi=Ely5$CZEU2'
        'z~r{VHTc@e&FL#coZ+5x7v~#nwu`gNyd33o%u{M8t8(_u`Ae>`xr^oAl}F7pFV7Eoz4A`Yi>{x#{*o^=--Y~b^Y6|7vcM=ePq(M)l7e*$jw$$uG1@q@kW-<0h2jbwdauQMAHVlg;Rc1L6uwoYUy&_E'
        '3m5e%`eD(1Me+Tn?_W06E+!WnUhI$JqdzcxFwMP936By#lngHUxYU%=#?s%G=~w1)**0bGm1|$_Liw)cpLooy(5j-TqP5bAO39VSRsPwtf#>EbC8~T;wNtgi)h1UjUHxW_U@s@HR$k|8j;;BNcSY~<'
        '-Y;rRsP#kbX0;F1X<P^D9;~;!{`>|j8xC$%+ozmw^TuIKqWoO_mig!L-`>=_>FH)c%`DAl2XttWx5c!U16n4xn$y~^_4PI@+O}?2pxyrV?(G9Rl<xRmCsXG<owY7~yFBSSrt68Wzjf=_?MnAt-5Yct'
        '-+gC~{5=--Y}j*6ue`lF_S)L(LhnMod-tBx`%IsFeb)7TukVw7lLGSuPU~N`|LmZ4!DWI^g|rK~Fd$;U?*kWxRu6Lz+Zo<6{EI=w2F;8p8nI<?ugKz&mZ&|^VbRBjw2hHs#>6~{-5U2vymS1-p}B^x'
        'NGOwVY1rD~jfUSFQGCSOk-bOm8C7)DcOTaM@bE{@A9ep|-{^9q=a0US7%`^!n8hCt`uO?S&~Zh_O&ND!e6{g+Cp4XKYT~Gg+a~c(YERBTIe7AB-kRT^Qe{f~lpRyFsh@oM-n4qt&P`uDegE{IX5^hw'
        'c}B|_p))?2@%@Z@Go5Fanb~vZ<e7VBUZ3SUYy7Nhvy0AdKAX=zJ^QcEs(#l0v!$QypTp)v&N(!<!rXRqBjzrg``5hV^H(m&xnSGEvJ1l(^;tA+(VvT#Ea|XRUgo*H>hku>W0oIYes4wH6%AJStoUrj'
        'gO$E3=dLQaYQ}2k)ty$aUH$u-K|fo)!0QAQJaIz&h@*af;$chuw<5&R$-@)i<pwvP6}E!CxED^gJkb(5)q@*&l1@(2-B#*fU(ZamOtE?yxk<UjlKeR1CU9ra${c5ei*$vv8H%I1pz(yb?8KlG9ibpo'
        'T`0I{N#`wDOZ%M%&WVZo<CI)U1&t6vPcVWmPB6X177PcW%3zS5RZnJeNi?dGvn+|ss-(ygM=v_5K*beIO9n3}m6MMI&UEpRo*NPq(K)T;mUPR>S;EqEUXjixQ1;Sk*{!oFd!oCf7b&tYqwEFKWtS7j'
        'Nct@zkAjhwM%Cc+aU#qX<h__Kf;hc6H9u)Am`xlC*7d|#P=L=bov;X?`SVLer6srBBS5Y&YS~bY7&o_pV4mQ%&%~nCtNXYSc5();8e`f)I#I2R!7k3MYfbDt!(TZIO)hRc4jq_!e>)V}3H1&@uyP3d'
        '@5VY`V=?6<cF0&Xw1U-cS|L~u)nL7P^G!%Rc@>HImP5uX{P<CRMd6oQ9c{#w2E26}?xXNV$J$)uinTe<@Vp^!WqW?S%~h^sgxCeDU=`pv9zH=&@O0B^Kqb(?L%n+7jYM+bRe+mYP8!vV2f)Cu{`x6Y'
        'QP6{`;_873t%gVT=ZbpnKr`OzA?Bge^9L|D_xGHLl@zE%iOwCEx_{}H+vv&t14sDf3XnT9{916tR)II(1nr|&fyI56jYjCe8GZmq7|!7AT@(CP5NuDm`v`*5GZSnAyWc9o-z~e0Pzo9`D2enlnmWuZ'
        'hO1y3!vVziO5Dcy*o-JHfe}W7(M=l+6<|D6P=Cq>81Ox4glZgIK;rO$!l5|QDOTeOR^{k|q+N<DoFq-BP?hcmCwH=;fBH)FftE|gro7ueen#P^_U}K-m2-T5Hy)tyW?j2C&D=gdgeGrOdN)kW)o48<'
        'luQ$*oylBVwV|?`RugK%Pf+tM^?2fWlMz~TC<#S4G*GZ6k@xazU5P7|xc@PJ+ja*VP=ywOR=NzVe&7om9JQQf4t%OU$`a5t&KkAtUY~nYWxNMD8$vm*+~7Z~+_hS11?5=Whf!l9xYCWse9m_({L=A5'
        '&kiYBF!17)TG4!%Lp(K{9w#A2^MH742o2pV!(g`hLIB!LIJ~voO#4V!huqB4S!nrqmL!f^HD)d@u47n|IBFiu+}8HogjJ})x+QxU)kkpIJevI|Ox<Ya`YVT6ttE8UszHn!(Os&|hou+>E7ccJfg82Q'
        'MDRBb^`J3_QPeKu(F+P=^;rsEz*G&&Y=j)oI8d8{Ay@<I;$>2+rzy`;6XrE?ttA5z9hFs=|52J_5fWRjI^NiwTJTPD9;1K^pL0=?7yq#q#~hTPuzMXWA*yCt0*tk6fwA&)SY|M<PB6j?4v8>wJ8V^O'
        '1!rOCho#FRHD#PYjSO0HctAjYfyU4tCUFItawuJP1NtejoU>kV9cMxZ{DBY_;kXO8aO+ToTjO8{ZqZCSL2Etgfo{KCf-x8|boo#dQ(&wcQP((ls%OmQto4l4uo%?l7xr_=tMHf24`RVj6!prqOAM|o'
        'gFz6p4OZ&t)L-8QKJ^T@c858*9xzfFf_2$l&Q9}{BX}Q$_l_OjoXXBGx>ky;ARiq0m*iF6<PvYw$9+=`Kq`#)VfViT1524)#yG0!k8EmsrBKrYsnxGYQPZj5io;d`4i>_<{{ler6~`HG^0O!Sb%kGV'
        'db~DQYV&5TczuP}KhyH2V@v;c#g^l9BYwz*Y(U5eNLV1GCZtC~#FFSkQX9fyq-7qAl!bOMw}gcTb4gMRJvc0dja(a`a4iUz!Uk(QA~i?2#uiWN|1i?XE%O+Rq(Vuj)xbs^f1}?02y37Zo)lcClnhmf'
        '>$hAwHa59zNM%o0Y8a3ed&5bkX<npj%R;=4!64M0rJti(^<w5?cC{*wT3KdpZ+o8Hi>EJwn&FXuR*d!ml+t^X&7GS5_6ja+FF386rYkr__-|Y=Jc26O>38X<)h0JzP{U%d4ywaC_5PcZRbRq#sBOH;'
        'kJ%je)<+u($34}tC&yhQ$Nul0r-u{<P5zkx%=5IuMq%xA59f47!ImcfMwIKWyExut<KCE4Z6uUV=g)Wxf5zYD&-gj|Go|eQOgaSBNzVxcXGzb!akCi-)&E{=4c9%Vxf%Ko9EQ<4F>@=<8no_R&*m$='
        '^o8<V`H^3Ig{yS=<hM@`DF3X_{Rb^r>zoZ0*qPkc`$Vgwql$o~qP+XeEZNH!N3A0>H?f!BM%cr(q}bs(4A2s7Zj5;|%r%%dCKxqm4vSz6*HmJ<8M8hW)i{6<aW(<Nu@ssxj<nb`jy}|P;hwJP{h%F;'
        'Crux~!PR3A)=*$IXT4z;&VasngA`;@jyv&7((<I~2f=#WsZ|k*))7UDiTQ6J!K!~_s?$YO=@93K$^!9C@Dly#$iI*KBa_R}*K|X#3}Hn&22%WuIq)rf^k0EL&iE5QW9!Pzj@QcUfULD9X!7I#ep|%^'
        'YmgBrXn}H?%#e#dw0zl6b1~}f)&!fA5a8GY&Bd5GK*Tb|n0~E?TH?fNWl7?JX4S79ixJ}l|3Oh&c=qg`mdi#F8bDpxNZ|Vs#TG=-<dWCqyvv9=g{IhOqk$V)Qj7H0m{%O@G7!h)&si$S77idSbf3zx'
        '7UV{1fA%sOFxRAJ%P4#~Zxfk8t4ZfZy<nUF#M4sfBX5miT_;%DS=i$&(yA};577nwBb%E_uU3jDlLaM=H@O7bMwQ%C+@S1b9HnPW=jNnlOsVfIGp;qc49<>DN-ZtpFkm03v;&sz1`qXTDGLJA^r7N&'
        'iQvqy{5maVRPX1+@vTPaqk4xWeN-<mot}^|7xzmW)%#vb8P)q)`d*Cc<#Lqchbewb7DS<vDMy#|zDa7n+N4hVLCy8BbUk=yDUu>4m;P_&b|f{k52FYQZi`@anP+8Ssd_hE={1@9d+k=;Yx5d*kD#3J'
        '2ri{~1nPa^6Aa=?cbiY3-nDxLY0#U(RyQaD-{LkZJj<5)y8s{k_l}ES0z{iwt_1lSEY*Bqu|fMTL5%f48>qu!ufi?V`4)>#w}qIjR;w-=Ni)62Yu(^bP2sm~J=B|??SZyf2lhCWskgPaS1$C)ZgAVe'
        'vA?G|C>=$A7{at}NmUt~Aw_ZB{4>+enu{>JMOW`zJ1`G)X<XUgU6}?KC_@{&x@;jV0(|f`3xy<;*3t-V9JPBn@|8@^&m2fts@Wa5vZ7v{pV{!Fq)Sr*uS~lkQ@m47=OtIRD8ckpkmVggTH0%Fz6rWR'
        'uWor|ZuP7-8IKx)+<^m{8^bWlJtURII6*j$vR1ceEhnToiUB|%-5ARdkWREsww938oM9(4P<tTvv=bPZt2sB-vh!8=6eqw0uA^CC*#%3~MSA5d5C&o#Q%`bW<DvgV>bi%p)A!hOQw0UqCyir}Kx}<3'
        'l5E)Y^f(0WhmOi5^dFDG91RK=DVEqRpOvuThNRC}WcA+IDiq5pVc^jVS`NOW;AZn@%vx5ol6`5dZk4$gth6<fRRYH_#&3QM)y6<8<tcXgw!}3oplBgU2@JkXF|I2GlPegnIs+?yhNYDj;L!qDms^T;'
        'uK5_lLk<)&X<b2ajXwWUVGXQQZ~MGu%H|o+*r=XAkfydPQ1#wEFoD!|AZg?yKFxVc+hoiMpA2f-Cq-@F_Bq0@*wl6^BlZUTPQ<0H&eZl{UxtqSZU}p)?=@2#tIlqI-wokmB7__D+EJ{1WS<5@qRl>~'
        'fWdjxnKes2tG99E$NMH6Bz+spL3zfZ3;D2%*f<?WhwR|6S)f<)rM}QP+aau`E8_tX(G(5G^606N)2L~jbr|S2Ux4KX^IGz{i*ncno4FRRaBV2=f-U4SE7tcp?oJ!bqf_mDPGH9xaS}&gssZ?wE`K9q'
        '+(sW2oWQ{cTXTFsHupZ#DNf)HB%w5{7G%GNbz<iAyMKW=Mw-~d*ZPuwKQWsM-!p?+AXe_!W@Ued<<$S)H8W7m#8&HiBHg6z?bJ!zBR;8<w%OAYuWbx4hGHws1@9?;fCs}8k69%&u~H{7-$r~tJzto3'
        '9@|51d`~Hb<r$RlU=P5={%8sL!+?_FuUZph_ghhf9f~>f`Xj#_e=JbJsN`s4ZSK3g)pkWYWZum7)>?zk9E-i8E!pQD{*@-|X<`#HPCx%wfRxvPq}RD;GmPi|D?qTciOn=phtA+Drp{NV`iiOWI#USo'
        'Z^47DCYO;JCWKRg*oS!T*=B?9{0neMu}{=voD%7$iYs%aV&<vh*8jD34omd*^^s^>bEpy<Ae{&sT36ipgzh-e9ar-aF*h3zBQ;Nm(cEDqoyU_lT&yLNjoW12#*HTDN!c43H3_?Et;ul%e$A~t34J%%'
        'fIGDsq^X8NI~Zxi7F<L!*how|-O<N;8i7A7*Jq)a>+xknwJ8v-ZG$-7+oqG%4&lQT2HV8oD~Hw)#9<rd--0b51Rs*n#7z6rq?typku9G}7ybBMbmAyt#v0Yp1^bAqxR#ZYe8}%Dy0Jll0$78I<xdy{'
        'OBm5F^s6AV;`Mb?OPg<mp16Pw91}b~h<eoP>#1cAEMBXIf(5{vxn3i_zlI^&gsl1gn!!3^XqS~vz9D#5w7U%a&ix7=9QxRW(Ahx<14sxHY(nVE?^U+Rpn5eg>`fwYpp`l|^bYBvWd2iEw`q%SuGt;S'
        'e~V@8Y{Ft0!be9bq)Y?6O9+)r&a<*Ht9U66hFOjS`P(K~p&g~L&s;Ok2pWfAXvSdyk)4NwAqNgQpx_6a8Rq>0i|pf2fF7`CH=#bYvYH$u-+8DiFqgA&Fcm|g8J;H$CpnHnKaL9t*8nJoZZNf_0uA~y'
        's2K=S4~_~wD2VyID3OBoITpDx8mcL{kh8hC8=|ltJf#Mdf>GCI|GPL#m|TWAm{-y8QjrVm`oD`DD~NITY>X^kvU=;wPEJBXYNG)F&qHEtZwCb@S*|(x^dy683!%MOne*v?i`_Z+IdsBW@cmFF7OSN$'
        'PU)@iK52_n{{Pfhj&<4S+`ox2m}d|#YhMx@H|gA{iAhHj=Ce;6I6q@r-xOQgha~Wuy@o-uWp$&h?a4D=inCx=FnFpj(id}?vuJF})Ms~uKv&rW8Y2X%J{Kb8=)y#!P|Z*$wOKSfi0UWGwA)O5aV2XM'
        'cHp|E%r<zfOZFn{sqrw@<ZQN2(s+v+o)B+@zc`GCXbu+?ZV9xFYbCcN2HN6#_&!pEM1S}mMI+FbQna+E2&5DjU@S&!vM~24Wv7n*z18xom|PMv%sIScisf~R>0^deim9_xZ<C@}B{eo%Q?IEwTG^Ls'
        'B-mDJB#<BZ{B6NeA7P})Wy*gxqm%|Ui^0LAv!D`~!DAM|zU}k2a8tPNGAI48pe@`_na#0>`*~jz?x)V?r16k4o%2?!or10$5$WfF(kRxpFHrf+wm{{xw_3r;TsPcrGKrLm%)W$L7sn~62;-pQskbN;'
        'LRQ=eRXOBHTWw9JSk<=LI!D@S>m0V#)*Os!E2;PGKPOgF@3XC>?q*v_{chC-#ehOzq{e{tMGROmQw#`G^+~vo;p0?2On)E24guwu)z9d#{3iCpXvgI@z#!mjs0vKkwr111FE%S@uJ8GiL!~#ye3-0h'
        'IQ%k9sok|hYhFc6^!=$X{c(j+9Kx`ZZ3I?dXCAFxBOZPs6SG7g?cGU?%uZUs)GdKnqz~5Wj6q5#2<!=U1EH{ji_8lc?xGfKzF?nq*k{Ud*r0WzLXMCs9c(_q)`DRPC`%!qvK$L8!(3}hDKI$c1QQ9g'
        'aypgmM5S}mMizlZqp?y9mQ|vmY!p-qhoTDhHg9COnNswj6k+&&G<rs3c_jwQ4*|~zcwfOTBE^>uD0F@O-$Y{mRjfzI#;{L>U2F$TtefEgVf~)4j)2?j(#v&+zq+P;Rc~F#^X>`^#oG)>RajS<=Q8a>'
        'bC5p5jjeDMYlJQXef!o_`u-ex(FbxU7yzpn9wU|#lOl*jUpooyk?>s~rNm&Dn6}+ghT(B4X1+C?1^b1!4EI*TZ-$@fe^J3DS~w#oj%mA-%cK>e_oe@!p!JsR8EtG|hbsFIO8&@lAX@_O>#)K?%LVJY'
        '!qWDzUcLX%sH!i#EXV${ar0|pB6F2k#->>A86XcgT7I^<dRB6K%W?WYLHYi|k&F8;Dw@Tj(4+b+`Ib=A@l2b**(3glKb)>~Y}Tn+&t^&zOD@b(3$+bHyuE_8t|qo8Lk*_V5=$F3v3~n4(b{cd$NzrS'
        'Kq_f{oZ&69S<&S3I2)@F>%>84^cZTX4ZYm1z;vw(1x#~b4o-!s>UOP5oKf9Iq2Ql4_C8cTBX1*yqbF12#5e{wk0v1daq?|yo(jfsY*i@$yDKoh2U~OL>S-uM_If9%{7g%Zvce}Y-muOj>@rlrh&UWT'
        'H>WG=c8<|d6LUfsS55;(1WvsEKK@AI&+hDioC}rHv!Tr5O`nVRH;CK(rQOksgysO6Z2FN*z<2AwcR2zdt^*&DZQy%f1AO;C0Y1QTB}2<|<fITePQ*zgo8N>59T?h~sB^T_$C0IBJ~~gs60^<JF6lK~'
        '?M(b9Y^gh>W0tFL=9M`zUIKRizp28ymOI&5IOE7(1=7>RUI|;kgVp~()hleUJo;PXV0~RU_5Zc64z~Bzv==8FIq3;a{@-u{Pfe_L`e?0=wIR9mBhsmUH~}A3a$x70r1Nt%(Sad~V3>MCs@$SueccN$'
        '{Ab1m_z9yUM~CYXz*@dbv`l{a#NOWzD%oQH`s>>9HR(UK7e}E8OoAeU;RNuYQ;#MNJnwZEJUiCl2zOf*`eeTj6JNu`UUvs3)IAayP0r-`d2nzAD!wGeO(oD3T+oAyaR78h7mg)}rIO%^jM7mNKCP2y'
        'WwR6Sk&c<1#~GXRP6tJ#dHUd?Gh8{t4|d|sDbnoRxmkuz>Xl*CgCy0!wjv4(If!a&e!Y2YRUD-?MA4-+B!9N0wblJK(%PE;AGP_OmX}8L3!n7sthV~3tg~8~zj?}l%Btz<2UJ!}PZ?0znm=_wMFSzB'
        '&d?7IgFh^We%LG3VM@RR7^W?QnQDBZ7D&y<pG@GTGoUCp2z8mp(3bGb<KPFz-Ox$FiEG)wiZ#1q4l(hWh;=x+{4oxCD`w%l|48n;2@}Bw*O1IAa?I1&yNc4}56t@&mdYqab#P*eAk(B+(PoJ_$4Qkr'
        '&Qb_fiUi{*-8pTBk$W@sE4rJ%tS&5@M4u}B`SasYksSW|;BTA<9*;l)A<N4Af%^=suDC8ufN=C3YN-I>U`cR;;xH3u!YrHx^R(r#RQ=K%kzj<y9J<2*t{D`rDcBeK;vAyUlh?sK!S$6y5uhAoIFCdf'
        'tFLcThr>+a?)tMubnnYA>)u8MI&sAx!j0-z*pOF(vK%6*TSVR`2g8RD`SH70iDR&$e#vn_RrJKh+y>7anu;wA*P}PX#Z6)|S)6FUvN@ckNA%(~h#om0Y7qwm%|l?Id>0lQ%m!*3)5N-6(;kSWcCepC'
        'V_xqDSdd@@@M=(lLlBi2a*zCk04mds-}Lz$6$L0|Pl&|UPz0w^+UrCIM{@jKyqXBXI0~){TK3t1J3}qLHj0o8o(64F%2ZFrG5t?ZGl*Rb-cWca^nXimE<+29g|DKNSgg)6O*828HYqX@-oU>gm+~g&'
        'oWbc%ML>?{zkoojpvj*_WS_}tOvP22!cb9vIpMo^jE$R^nkhhSY70=$>H+G%FDw`DY)lMgP(^oPiME2Q(=3>!?$vfD7}ed-ng0yR_8ZDVVa7T7Gj$ZqN?8Lcdbjl;qh23$y$<9dHK33>z&_ZQTNN^}'
        '+-iVsIDnJ}d0pqJ-&23C0-hWO5NpBr$RPR=YmNACSdt@Y0*tJPWw8NIrzGz}U91bs)1lia(51sRSYWdub3SaFfZM^LE<<s)i9fgL${oD4K43<7#M?V!aVTzoCH{>L_}>UU%ua*9502tdeSNwk1D{K}'
        'eAgtVV`4y}F5!VvwnhB8<S659iEjeaT+9+}1PUqD_0l&fE8=^_rI}|!JQwGZ`d<b!)EDMF)MTe}XbiazLV$u}_p;DRWPx1>Q9X|A&vDRGF)v9qzaNwNT}{s}a_o=97&#mG9QtEC+|wtSHk%t8=Yq#W'
        'vX3<gU=@D5<O1|k(jm~pK0Atvw$QIKVfjtU78vz@;@{$-avUMuO?(w5^$)3!_Sb(F!lh$N#Bh$neeiaL`|?$cAZQOV1Z4jkxRUL-((Fq*Tw-v;5trqy;=($*ZF%j0g!&S4SYN)r(TceC-JyN86qlQS'
        'N*|%7LnTJW?5F~4qhl=zn>m|ZNqbFKGN<cGe@O8r#@=W!OMQ`u^Q{kGFI}?hDSUtvd<zER;^EtsFubyzF4W9_KNQ_dpXW==tVH1(7(FJXF>L0WKHV@~>Cz-Lfcs|o#$C*ZLmb|><1Z<qEP4u}6fXWv'
        'c~vc$|Gttej!gcUJq`TMyPoh=UN^!{ZGL`Ibe3SP{g(~3lqI0?Fj%IaxdwB%<+%|jP?5J8zq57UW3KGr8$Vt?PB{R5SlC?OCE{)7P8_R<1@o~AcV`$V+G0Nj;+R~PiB(M8LPsja)p}0M6*UsY7pLN('
        'I5+CgP0n9st9;iL);7=s=0l*l6@-6ia|Awz&u})()}4VzX35&d2nRXDfIEk86!iwT{K?d7DBJ*S%}6}zqoC{FWdD2E?0-LD|0xEuN)&+wz-J_p&iuz`U*1rbi!1}ho`WSCQx{XP7H@hr^tgi2_1U*r'
        '9%`XMECyB|Of^>$u7W3+I7KcT`u+kHbyvZM-xsbzDAiMVB`iphS|%3s?c6f5@kGkR$4yCR<VK<+Cr_le%*tcwO?bi5md$@RMVPYMCL_zWb^W=dt!*8AYsdOa%v^zqHpbo4Rbk>=X8e)Qn=r0Eq}o{Z'
        'W((^x3Zbd4e3w8DQoPJT1otx6{Uux7U-WSl!M(R#_fHbvL<HQjjnsGQZVQ<MwJf?SG=R?Z_y4Y)dsxPc5Q%Xp!1(XmZtggxpy?cI+%7;YqA8`gP9()y3WnGRdS(-U^R(VDUwx#NG?y}R@P7Imd_ZNJ'
        '_>a{%R#13S4F>bYkYrCPbU9XrN;pCoZmdCS-?urIQ@D18nmNu+dFhU#mlQH7VO%;=m*0@obq7*#oWXt)^8-E16KB^&m^WL$MPXhEI=QTec_s8kl=afVA+B{LmJZI#H-ux!!1>E`od50i1&%`&NdpMe'
        'bNegwIpJH}1oPDUx}6c>pT!=${!T93Yxe!Imn00;JVV9;Qt5~_4-`ptgL&QbU7j)$df^4NjaSlwnM}L0YRz7^p@f}M#>Ibapwe!bw@=@XAtPB>D&Fe-hnq2cx_?Qg%^2($^krXJ$z!W{AvgVY7O%^)'
        'F5Nr4j#>1Tp;=}5=+!%tq}#&6UXH%hFspL38X0%AO35NNjc5loH^aP5;GHQSHJUfvrz&ZHeZz>9Hu(vRMnyEs2bHK{YB1ftUTwF1bBO2m%^|w+SbcMdXDM4o*&*=cUzn<Swd_)hS50$v)fWrJK5&2A'
        'p0Taf8^T~{rtSeV?cL;0b4~L0sCx%9UOA{o8LkWv+=Q`ji1kl6N!~CSCMe{rEoDiYlb@$=>6X`aDQ!K^us=_oG>h@0O<Dxe#40)f+)TRUJ`{5VR+cLvHed$`*d!eoPXVU>j@jtisdV(VRt)AF-hc$I'
        '&fd;ARrEHcnKJ4SEf0J6oWWyjEQ6DrS^JvvG0k5~V0f6W%2~UzVM0HiuxXkq_V<te^P=F>%x|xYhHraiUX-hq)VCU$=V){Eu7L@fnmLX2F+<PlB&Hw+o_85fYG|9KFkfO&=?<y){tPSCAg{l)0}&_)'
        'm$D)R+qIj<d;I)aeox`|{LWV6N;U4^lvh)DwR27H*|kvG-U6?{i^H?nA!k6k%>iDO^EYck2I*Kwh<6E=qz*fZtm?ch@~TIn2qn~a#8B6!?unt@)B~!R;d<67IE9R337Dz5Q=>keT8U;~5|zhqKLCY&'
        ';KZ-{a&#d(8P4=+D02tlc3iy;Zd`fEe{QWW+D+<XH=+~h;S{n5MfLZ#$ilkUX^S<Lo=~IGPgt5X!(}YO(XB~)tf8no#zGiVH{m3LHo<1QKNQIRk|0s~>n|ly(v9~#_2l0f?|Es)yOP~_U&PuRm3jeK'
        'O;NW`f>@?*z{x^cJ-4-?RAQNzu%{zl*0z|v96>lc{S7gk%kKbUYknQYmg$Z#G}*-R7}cZ8(woJz%TiuqKQuknEPmH6y;(fePMF0n>B*MqM^en<1p96auNLGlW;N?w7fft&W)>beaBy8`;IborZZ5^t'
        'U$T<OMt!dZG6eBFOy6rEP2gg8@+^Q|enaVAcYwBAhql8JnpiUMIKzvR6H*k{tEKaXAYLP%#iIYF+f*%03^xDtU5nwC$>oD=yjqp$Fbk_~fkn0{tm_;?#Om=!)I5I25EzNqUpY$#1C1EKYk)V0estCU'
        '4n@*pYO4jmOD+gfJcIqJqc^soR+>W1J^`?}hHVdwny^Sc|1Jruk08=={cl(5zILQP6??`-AjC&o+ai$m#K&!)cgYC326v6>`NRx+<RoUXN6xVfFT)(pYVV8JSHEX}DAf3|0=c0WEBPx!hJ{$o<0x-J'
        'H3LH)+pysI3JT`LBJ9s93}lK>e{KPW0bsN->Bl>)?zclBmp6(n?mD{-Z{ffhegfT$BlnLz%#S+A;4J?(ZbyFy;oB$1-+5E@v>eW`*TugMp}c^Q&Ur}8FyH*nAz*3Cx$Ml&rvmFqan8R147QqB+4Ngm'
        'q++nmh%9bz8`0}Tee(Ic)h*m|B=hi_9*VtU`0ZbBO0Yz<rPuCgF+UFaVL!sPAN*ks45V{0(IN1yrbuIrwj5@tagvU-3GsXSKIBk-qad<$fKK_-bkhgwj>Pmc2xG+z!qRjz2x1{uBXT2~S3yPb1O-c;'
        '#wO`FCVCD`t3#zXs++-y+E-eXSg@68h9PA|)Q4Ft);a>k#mb;8mN{j;Qc69ax>jlgsoHHES~GPGlFzIyO0H^DkH2PJ)S4_-YJHe~X~9*Kb39>EcXE@9#MJF6Ly{xK2WzrgMBuQ3Aayl@*v{ShD<da)'
        'o~C7g;e)k3IWL9b!%+#J>%y9j)5&3(ofb8eW$JevO1^vw6shmxhsG@*uc))d{(9=sm}&h#jU;3RIZBO#(5Q?SaS4aEOkJfrXO5*q72QX)Q&^CW!tqQL7U&dCW=Ua#PGOy(00T1Z(PnL*;t^(I>v%e%'
        'w=)qvt`ohRCDDsI(er|6J(KyH3@%_gM(f!|Dc>%mb+fg*HWrD4p5{-Xi%eF19z}pl4BBDp(wjK+5REjH+C#OnPcd|-f*rnO=(4KMc79UfSAIH3F`)u^_=(o58z?Yp7wZGQSPpWKOch+lv89Ocf~e`#'
        'eqI^|_Ew-{fA%bXZ+~Iw8`W*EFN0Efg9C%Xpy0&bY#VhTe{>O}=4q&Ot@uBLtZL>}a%otFCH^16itlG{%>!{@UlMr=x?_`}mJZOxP4EF*!LuJMQEzIUGOvxaZ-a4~sXqc=2K6aUfv)d@P4#h>jBdvE'
        'P!$a@Y?QwDg?cmVRh0kBwUeD`ao6uTL~A|}uGNP)@xJ(cGOJhm!D6f@oEd$i9Wml!`IZ7g<8MDhF){2)mGM&*j=2dLYgkSX0W7tJjR@EGvxe&YNp+5e=yCpP-snzfJjK&!MlJ~hp^zyFOeeVnVF4(I'
        'T^8zJ9C`u8zPbguIaH@7voHoq;OCV0D~?^TidaMKYF$4HLd}8DPljeN&tNVk=IO<^{9uV~oEYg?!#)!)j!80|_ki5!1mRpc#E;GVZjsU-db61Ey~o9Jr9L0Dh2J3i`jA0{(3^q)SfMGEpGw3WYbVl7'
        'Pei@|`&**e%zoX}e!VDrAYeiY2z!UQ0HN4%=*FRz^5h%|Fd&If6+tr-3pHlVYxOH-;Db;l8vU}~uO(%3ku1J)^yvjQg^T|w5Y=B_Eh$GKxLQlus|8F@2n%U$Hn4dgP%!*AShHU*j?^G87P5^v-bfvB'
        'ocJLO!8T&BSRbquQ*k&2rl>o$#UC2g?ZSV{dF?cKk&8DK<Cr=OxP1&?H14EQjC>vRE>{_glax%n_B{?26mG6ztKX!a1a>)8#!4`PtVbF#+b$YJ5DVJhDl^&%?~-)NI};s94@=Z(50^3#-z8<6y1GL`'
        'XQ6oiqs=uOSjapy3G>R?#u&=lnc3>DGqW|n12aSN>&y&s&&14D_iQr*6HTn>tKJV0Lz64rQ->y3Ez9tJ$g<S;L)=qm>^Q|V7z{lu74?QNSL+9J)txpETP(QIPEy@}hwS%(<lx`rAboid3M=Z)b;$0u'
        '74KX;5^XGm1#uR@hpgns6nz#!WK9z90&?`JSQiWH8+(`ifrBqS_tc*|iqtmv=+F%J>hjy|Aifd0^hRY8-rj7>ZobJGGc3gXw;{|-fsp2{I6$z^jlWw6157MOb|yz1aEUJ=zH?j}IY+;zpKNu2pzqB>'
        '5Ik(FD9ir~O5;zHv-Qm;antZVu)nM)AP16<FcCcZrN}N(hrHLv0rDsxoA?ql%P%qekoO44U%%1&cpQotoAb`L_v;R1@qXRE-9a=(?;)=n44J6UmVc7Yguw;)sG=R(bsgF@2WY#dk|F&>n83;{I@aKo'
        '({^Hc<wuy*-HvnWDZE_IzS-+&TNtv<Vm4?!iHEPn#^9o?wZunX>kAfMKDJzJStaIK%#-jZ3ii`pFkC050|Pls#(15zuT3s})o3j*<zGm8<2|hx`{Kn~D6$p`C~L96=U8}M2?gG>_G0?;+bQKcSz9o5'
        '%U~=Jh9x7go)QlA2SUlgkY7P3t%W{qiHy<=Lbp&X8IE<8LC`Q1N=AaKJ;j>zNObk2qZ#%O(d_&W(U`rmH=pilllwl)K7;s3=tcrk9OBs5mo}W=a7NkGY?I&Dz6unlwhCJ~v*sWh2QRhV3^!0Axv&H4'
        ';}hx|)>H{S8+x(t6@|is4h+Q>t-o8hGuJNGhA_~?YKn@ba7VS4GH&|t<VTmp*C{yUcuvlyqQ#k<pD^;p37DwoiZK;pJe2sy@ec<*N~>qBZt_bu(vL-B!8(I5=Q<@~mP7HvRg!_*J^}sK>6r7G*pdJ2'
        'bI@r>#XS4F5C)t#v8@@tahyg~EXjB$R9BnWzU+MHxIBl!W*@Oe+0|0c0Iu9<5nr%?!OVJ!j<cDz+uVz;o3msmVJQYPO>E`=F|%Gu3Qx;!+bHIr6ajx)e#ju6)I#+gVd{z<VcxJ%t*hn1-!H#OrJ-;A'
        '@{fQYHL>B@m;k-IY$%+DFfHgW>2jj<ms~7SN{~rj%eBQY(*UK!`U>0H3bCFOPV0-u#ZJoYp%aH0WZ$M?d+3ahrYJaJ3Z>Y}cyd=G*Me**+w*&6ITj^jP^4NVY;XSxXPl)Ad}sT-dyu+?RESBqx7OwQ'
        '%V9SNTU`^n8r8FK)zXELCkxk;yD(R{!y($T9wy4qVKq2GCm2J2PGa+2i5rDO!y%br`#mTEI{28tZG$?{SYMSolS3W!<@hB*8H)_7WBZ<Tnyk;BP`S*SkB-MktDb^95W-;*MS32%9ky62P*)}6zFlnJ'
        '>_K@JQj9nN76mB0HM6=>lL(B3U~@h2lkdWGZ7Y0Yuyio7(Z&cck{^zRSc%K1e22;wr59FU7sF2tIND#qpi=A$G&1-a$}n&(c?a|C#T?2=&N^TAxQ1jlaRJBn;;rs)iRM}8htY777`ed7wT&lEiM?}J'
        '24-VlXrW*O6V5bZOJ0*A5wS@cbht}y5k=Tk1vjw)1^!e@=L-0Nm|$=P=NJgXdP7aDAcVVZGqDnC^fuDuV&h`bb2mI*_He~xWu?dJN}I|n;D*o1)SbiLkgpE-a^(U)J8$y>r4968gU7S7@y(X^fI<pB'
        'wtT=EK`+erqnLeY${QyR7^xh^zHH4526<K=AHEF>D)aj=*GrrzYYEH9uMk_$_9uyd3`@!1(XhV}@`ws)&EVn^Xie0BJMPumd=Z6AH5n8d`IG-#bk?_K9S@_i1Nh=siz#J0hIxb+Lc(MCMI81N%ujOM'
        'sP%`Tj9c4Kkg~AUl|(3R-&ghv=!&)B#BhbcjGzWwnL+8`-@5BB&LgW-4@(VKFpt^SSaN;YZ#dB1$5$>xp(ToI%9oJt>aUjMGH8cLlDPyE4H?9zdyP7_R6vvR!^xi+$R3Y4;lHxH{_1NV=!4#1#2A6U'
        'Az4V#pBpjU9*F@M%ke59xC8+h1KY(6N`w(j8=FCCPD+?Vz!~bUrcH`#DeB5c$x;-6TIQ$(S!)Z63~)?eAhllf*`z34fpM(G;F35NV0g*#`Y3}%0`*aS&o~aX7#^{$v`)PyeF9I+Q8q)qJShirT_-+_'
        '*#w$u-5}nL-0*3C{Z)t*iS#m2(%Qj9_0bb<G;a_Jl>h#WLuZ8_U^tPAYtMM^;lp}U-<r+Y)lJ8aPWn?B3&WWve12%k)ECxzqH4Rd2~hdcGaxMq`S>N@<yc68PqwmP7>BK(BDt&z?&8=RyUxdb$}DWn'
        'sPpIpUFsvKDr$Bfn~u)y+acr1Wa_Q=6G;D@fmqTa%e6nmR_?VEjF8M>0BqpeFn!ndP}qW2DmaN_C~oG~1ch6N!9d(V=}6{rM(oB>f^N2{%10nWPv}YjyHLZx9vmO*p9Yq(8+H*BNG7p(?Jj&Qlav-4'
        '%z=8P>?INYfFBXmndJDur|dI*MYoB;VnVr?L#*W>M9Sa>v$QernE{HD3795?6KmT+e-4AWut;c-jaTU*)FCKSu@AJwZwUGxjv?5J<0eIa?-nXQd;p}$palQZi=#UMbZbxz%V2rMI^Q~jx$Y#fXg#36'
        '<^z##mR!{1hQR0Qee(w-obwz;LJQLMM4=7lfcG(Yt-|Mu)!Q{UgCxdB$#}s~>`agM*~UlX(02k(QAqi+X~aX$t3Vz-xbt6Y5oHk^xO<^^rKqr|to{t>sNNT!b9Ao6(IgB8x>VEmps2_(=e2RdPbC{P'
        '6Q=<c4W~%1e^QJ80;0|Sx-oePtF`8&4yVC1_4-Tr!l>RbcNc|!K{18co}a@PjI5Tf?NJ;p@%s0}lJX{xV&*<Gjn>w5lel`I`I_qpyW{#r0u0tJLlA6%IN4H74800@oTefmoWmYrVz3tk;R?c;hnhsM'
        'jxCh2obAxunb{~v#j&J6IBS?Ro9tmQ+jr=<Ex(W$YH`Sgt{fW@pY_p&d}6`q`y8EajTMZ}6^u@XaBNC3jpF)^fN>E5;UJ83drnm|4|ZtZz+Cl(xdy?x#9<Ibao9z0Hj|R>OR<#rLMXa7^h2Y*e+8Tc'
        '1v)}7(KhnijXp;gMSQ($5KO>s(2N{41<f22sO4D6s9SeX`}ZT?U6~Anjp`%uMnEpAA@S8X@=08wFjVJaLKze+z_F&Hz92P%c~C{V@7h2#_vaAjcGEH$*TFjV7Df5GaZ%5jT}{r92+s(XES76gh+vMR'
        ';~3_8Ab}d+5a^>dg8{_k8nSouwMdFLhrn9(xw#ZEdReqXe|`BcHMHVT6@9-@$Q7cVUUB0K@%~6ndNQ24Z$k<v6x>c)9~*Kcjf*v(qX|626!MVN=jcBei;BHh+t8B<Fbw_Ss_5ALjlx>Uzi~1PVySV?'
        'XHe6|Xs$Bi^%73@)5#O->FXZM^^Eud_n-*1kl3;H!Ou`qZ{d$>a*{g7LglJqF;RO%3H7%Ss9m6*MYX3LfbBR}uRS(Y-;#VNe8aU_q<MDWW@wC?rYd-48b%1+znco$2)(f%RhPaa`3Ki8fNI-u={)Ad'
        'j{5GX?{TkdL&Wx&q`=qXB<P0CNtr3CHrJeBq&h(b3fP3>P3BG2YtKux!6F<*q+S*CQGcsJV4n;n$Dk1zG*<|7y9=LTA@~qZLhKHRS9fSv2=99w%58sfS5YG$psWXY7zwl3g@@k>lN6|6JYn;Qs}bz0'
        ';OB6OJv>Lo|MoR-vVHTX9hL@9G9-$4ZL*4}gJ1$+I^}*FB}LtVb%`k#5;nP4IFf3)1$Ax(#=|aSlWw&lYg0aVUg?IuQTxrWzJGX5S+$t$hOdq4rWQ8>Pw`6%|K-H7M_hTpzir1GD7;>~4(<Ar4t_KO'
        '&fsoh><)Pyb>TYh{YzF7B{h^PCejGh7?)V4=sTdQ(NNN4DQ5hQpFPEYQPeH`e$$hc#h_HP7Ti-&qj}Xc0S|;;e`G!bXSl7rzml&dO0Y<62koq~5vZJDqC7DovW$9+pD6AmzfbU*p0X7dAYL5sJkvrH'
        'g=JFUl^}-<9>WhPKKzmwmZ%Y0VXdbTNUQKA)N!ipKLB|yDp2%?A3^3&k3>3&yq_w1AD+Q62;IlyT3zYS1k;mKe~|PTzelcb4uzL$>R-K+f(7gQl4V$+sBw_jIy#ln?Wv45)ftWBRnG?4&{<6oZW*C7'
        '`xus9A$Xf$th(JCX0B*N0c{wy$12^rV4lVb7OhtsWsU@mnqo(+LOoxB8JyIp`wUpCh_xGI(NsR5G$CfZ8mTXW_Q%<CcMmC0@cO0WVtamdC+5{g8!PjsLQLva?s>MwZ=zOpA*wrt7%Pc7_!!rla`?&6'
        'Mz}j|v_Fg-_uauGqyaXQb0uO4&DoEn0Sie|`|fEnl!KFsa6zylPIR|Yc=Dq|F{i1RtGM1MvO;~>aF2W+5FZM^;jWd#iZD^nO0ML|dsgCcAMrS+8P3E8)?Btyps$H-g1&ChjY6YoT3=Fr-KaeEtZkF~'
        'zD&J^!TLrRn@Al(aLP?<Uop+*Sb(hc!B62+DnPas&_`s;;U^M{Q*x~B1(+-y?8Um0OR*k$X@9~5Hz)yPM#6Z~xyLC#hh7XD@t)`OU6x@ik#!D!hHbu9)LVSHD5=ekZNJk^dN`gQR@!qG8cn8)J`BI+'
        '*q{-|Ys739qFbtaODr{x@<j<06WHfMu|uhG`&w`;O=&vO-Rsc6N4H&eKrdmO_5%92!3`KU5<Vu+K`;e7I5Z%wPJu9V5=6f}0d=P+>U|F5*hKyFs@_vNQiG^S35YaY!v<Gy2dQf8!@!5{Zpx7!Apu6i'
        'wldJVpU4|8^0n?8Oj^WQgnRU`QZIk>AvET-)|wQ{PlTqV@;ht4knL+m*CZU$%<(XakdB4!)So)QS{S5mUS`>Dt!adI96IiKyh~|Laf#1htkMg;$#EUYNsTYy8ad_K0GI>ov{0^S<P^q`e{6M8)GN!#'
        '{|X|jScEJ7JbW)dN3MT$rheTIJCNuqiXBjhM##xZ2eA-!hUpyrurJ4LgnAcLz#v$uui5(j{N@J=^&0ievL)g}Y(2o0?jPiL#e_bUsRiLrT5c<aht?+?f3@c1)^iFK%&qs~3EtO82Xr>8!nQRQ?{@l<'
        'Fl*i;Lr|4U@#eREZ92Gr{Sx{TtnZf%)r=&RGtgHvCdjKz&d&^HVZf=;ozN&`4dHB~XchxF+Ye{-S^N#uhQ;-9dM-ZV(8@~3%NeezeTGq^75Tg389jZNsK<e}=c0U(UPL1lc=s`WBMPUBZj@O6!g(`G'
        'A@G;M3;fKFpt-?3gM5OLWPbPl@sk2YuqcC~U=pvseZWpW*+xQwBE;$kf#BBUnL^=k1%`Tpa_GUzUc~}C(L_=&$}xZ6ay|-{g|ZCa6CQYJEX$gd4n);9oL_Vs<~voE95j5Nfu5i+yvLr`0b@^+r}#*@'
        'P=eHIdXWcCm(!{FbSI6iz!(a|vAfu=j^kA9fW2^xP+CJV&g7!W8_nGe<`E{B!bTj%nKjO2Ru~KudSEGC<eVwPWSC&kMwxPKv%ULodKqbdeIIOZ(DaAV26CIK7<p1N+c=uJ89BBmj3~~Nn&|h^(bMK&'
        'oDpo~Tr?&KyW(N(GZ-X833GLW`5SYDF-d$d76&nNb@B8g{VBK1HdtoU!{phvhnCr5SMqhXhbBcb&>uZEX_D<ZU5eZZu*O_ahHmD925la!(Ko>>1*JInlcfBSPSKxg!JqUBmf}cvscX_HrBhs!O56CX'
        '4VnRJTXGv=8E1F2r%ZeiEQ_af7aEJl%LLnZ^v8cm*U2)EFu*90g4FC9k>E3dt*v7MXiSOB`7<Q4=CwY}kSp3w)x04yCYUdhFLwZmBU6$uH)yv~KsFJNDVcS)NS_||GpnjSmC0!^8^G17rq4i+N5BQ#'
        'KU8=fm(+f6eS~;f>m0wQsLS|WzjL<NwfuQ?MeWC{o%0tjY?<3p9$937pWrh6T{0AmcF37NpFNj}QN($VpR*<K7YVASC7>`SsRYkdfS>L8d7bP(fXdC&Q_IZw?wPI38&=iCzL23UF_Bq3P+VJ?3i_VE'
        'tpGn;0V$xgukFGxz;*5GzbCgHN?ZKo`<5hw_OW>9bR$(+aV>&r;s?c58EXVH-?K&-$>Vl>w!!|)Uc?nkvO!yBFG4FrDXeAeMQFt-S<+2WMApw-A<r6%)eRcJ9`yh;&_)?8L#^Tq&a+ukTR6!0JZ5eS'
        '2k6EemMoswGg!*QF7<%Pc^Bmn?*JypYvP*;bC|guQtFRbQahyFI9p^OBN#`1c8m-`mhJ{}*0|Bq-4?<o>&Nl->lpo-a%jULOs2SWs6o4U#|T5kYK9U_D=HF&F{?OI9E{?=)ty<3*xuvRir6v_fnlT-'
        'EKvrN^HOtXW3ui{3}cok{qar96d77sCL1ivZW<|S@n-l49y53Zj~IGG9fptbiMU5UwXhC7Kzi^9DM>B#wxy$Dw!k?k2$A%6PS)1IIYYr)f?PX0xk#Oy^<#Kqygm8+d45;nxBbpjEMA@a`*AOYS3mD}'
        'XNtm;)*Ek6p;kiAf7YMZ;C_C*rg-juXR<<sj#7l~2BEM#LDnuoya76y%NsQ@1c1vJh>!@DF|D9DhBB*uT+Z}R370dgNSE{t)v9fTKY6H4L<L~ThY;fiHDQ3c01TkOq^9O&6eIbQAm72g=ee?ve;$9T'
        '1H~x6*SHe&n2Rk}p*R#A4~rFHUZ<eay`!&~a2>R|^#KZ9+#fXFNFF|t-&7O}&cr1GI|ZcSviUDUO+R~#I$AA?CA-+x&zZ{zEw&FsAcTxSXM?3PHztcc7%+s<IXzota()8s<%{MUhKuGyMhK^V*h}lA'
        '58d~+c481l7X7ff0K*X?d1af{m9L6{!lj9lK?^p!8^MpWk+6rs6s*PWfG5L6P?&-EsR30PirWk6Ia0bsNJlXuSskk~Sd4`kil4ja$w1t8eF;y%1717=?}tzWJmjZz6$eGYhn(VW;9)Q~q$(HV3G-k+'
        '2MQYD64EKTEDB!YI3MS8yrd7i(kb~Ml)yu`@m<6i-&o;51D)zNek{4B*oFK|N<R)e)BkZ)N(eO47m#uYU{5%^jR6eGatiN)*}k<~zTp?C43}!(QzWi`1-=N*5pTb-hn#KV+lTTF3hx*k6(Tm6wZuUL'
        'LGPsXfR5zgM937EM1VVVG|z_!gQb3)QL8ToAs=zAKKX+6sZ%_%)+b-Ez8Hjj#I1DKT3>V!N@p8CKFmpaoWo(dJWLX!Ut;7iorv9G=`J2dI;C`qwW_v<VyY3)7Tdun+XSE&lwJuP6zs*>h+4kwDGtK|'
        'y!12M*VEjd{|*I2r1n$0MYR-iiC7HzKn=*J>O<*9iI2Lp<v5BWgNx=J(3%2*HZp0SHgwX;poN=v7{%05Rq?%?PQvTQs!$C(iO(@|tR`Np?IJ=9x>prC3wBx?tMbMdg#!QO;w7?5_xL4W5m{IBZCp*n'
        'A77iBLm4bgE?W;!pc#~RgDTJ*Yk?nCzQ4LnL-RtTI&^x>jJTQclz_ANV-vpD-@`ghwbv4J-KXxN?|oFDyqL=Zzfp{z{ASZ#uH4{Td-1vo@5V}zcfK1xqA0sI$MS@**soQ^*pa&J2|vAc`%YyX%p)<r'
        '&jyCIjO-+~j;zZEY~Y6!e)zyQpa`J5%*~*jmI&o#AU7BO0Dl7%vaB^u#z1%<%fk>7{$O%xp`5-?%2fgvO#Z9~MiII}9E)T5DHx)V-$X4*IdWf=3c2`qRi|Jsg*T-Bn!AG+(oM|G+uh+n0c)ffsryU3'
        '0H@uA<`8EvKO{dt&c08h_{IcYC3g&ab6iS1tt5Y~rx+;{UzjitV$htrvkxAGSQG0a6qPeXlk=8{ePJ}*g)!<$OOyqTlOYysfENYMdi~c%in)6#yu_|LXPPT~B2(|yh^bh6JmyqJV|#F~{HTWl8_=D7'
        'Kj=oEDPGEC?^*+DP8RPr=bqHy7zarV9T7KUDTu2GGl<CqswT+GAztBs2L06Vj52j9`(fqN>vJfYT@3xP&Vz<q6$(R3GWBHZFKQhYGw$b4e)EvBI`czKr&Lj%SYH??)UDN}>*o}OK>>o)U`wa{GtVkB'
        'Z(ZH>%@76VqLDKH5VEJs#5UwZ{AzM>f~GRuf^dVj!{oBvh$Bf@!I+<bQBRKml?gXFi8NTa(0M;v$b4&`fVcb%`oazvV1OJJH>0_i&=3unRjfdr$zEJ$FdHha|AmV$z?Q>ePcfQ=7D!=8IgZ|n@I(2D'
        '?>7G|mI|H-7GH$w+J9h;00sZRc|_%yMS(`x2&Mrw9cTr0-832IjiPqa5r(O8T7*S0sxjjAXRoIm$|~wG{;c6Cth`Vm;%XeY%)NeG7&$18A3Vo?M7jsZ>g6U=i-vxjP2GEP!%u?r!B9@UutV!$v5ok!'
        'ilR0O3Du=;`<<T*=Iu#&wF;r=QjM#@n{W7Jw}O$B8!JGgvLHStt1ac=N%pwBHVLY`UDu2v;x-qA0IUxSpa8T|A3`9t#4eno41HFZ&d}Lp@ib~b2#I;x=B_?tmu@iV2ffx^;g<<^QFM8R0b*An@y?a2'
        'rx+c807`gt$EIUkIm!<V<ShyKpuYb8iuw?@;wF|<!o=DdNzP3D1M6S`eR&+wZ$r&Rufobqyb9^6wd1fttVe~PAzGV}hFcTiUI$VsO`wUIAX)l>V$||eabHOs6{c=a6#YbvOQc@O9*YfI69oev!piPr'
        '6c94JVm<VK&0Pt26vehaH8VXk36l^=0to~XwrnIo*hvH>khl;G;Jpe_xr&!1Y~m8&yNECHp(q1-QPcs#8i>GEf*>Nq=jAD&PXj2M2t3&YSw($dPnab2{;KIrI+IBlKp#%c-&I{*b*k#rU#F^jx~G+j'
        'H(ZOoT3j*D?ylHJ`PDW1FyFgs*BX_#3U@u^{z)iHJt!X83U*%9RoB%^?SdgVN{z?7F+@$CF{QEkiTc7AHOrNXnK~I0%V0DhT}=-i6>-f~)qo<aY(SAoHei&gssXFQ^bN=tR>ISOhdd2HDD<tim6Iy='
        'izk89=0A&fpM@69v|kyt+ZD3Virxz?>VJCS&Qkjs^j*W&szE;e)*YrS<t1Tg(Q~hE{-Ox8&`$e?G4_Y7_UxR;#7ilQX39GQW0VuJj8pb4!|mB1-O!P+)S<7Mvh5Ene{r>#GQ{C|u1K{_AGN2*7<TQK'
        '@`zf>D%&_oO?3rMcCJu+T~Sk=P1Rn{Kt+#0FF1jBwuR2-s6#?awndpOlf>DeY7mc6q+9LZfsB1)FjU25c$i7EFm8zNt%z4S8(eX!crba|wn|6YS2vMy%C^{w_1;P?*>)xB+LrJR_Hp0Zzmt-_efRK>'
        'cIyRuQEz)6DWdm;J3CaD+rd8Glk#6aQwEn8N0}~(+hlq>n;X^M@=pY6-1p*1km8Ios;;Vk8K{0j_@yYtAa1By;eM*!=)^M5aBHuRa-E36+OHo|Gn{*jW%*Ic$(j$nmLJrfO6a6M)7aTtO%DB99a;V0'
        '&fe;$2|{1N8u_)8iv1(S#l+>xT-P&o{0n)-Kg72z%lU!0Br-foIb^)nJSQAOCteXRIahiga)tbqxZiqU`swHP+pX79g+UspRKicUr%dlV-Fji48hqjC5vw{`ovgSLkg;NL#bCuFbiNc?oD*I)xNI<v'
        'VdF}0#VhJ$*JR~rni|~xLO*NY1t|;C?N%XHUTuMoRnEc#3#^Ihu8{cNeXOoLR~`oXW^w<)r75heSRH3nhnH<fU4<}F*F)d^q=xLjXr12oxfDCtRhg}*<HS#&*@}Jt^dF`lu<lE`;0ivHD&E4Dr>JqF'
        'u7gk?h?T2!DKyI5udI8x%dG(<>(e{I71B4+iprc83t32W38|27PhZe^VP9*%^X=8()T36ZFqf!K*&v|-oZza{oITY+z%&Mfw6tu1c=~s^J=~dtQzRUBj*=HNm#OcT55n?OJhWL6t;h?eu0hh?iG6jc'
        'IxXDp?5Q}Th5836<-*6lig{S9WV?tbYtPBw;k&r*a+PYg9!&#HGJ$FCw<Zoy7a7Z1y9-}hUHDRc;cXR{qCGmJxc9Zfd&^gBiJKM5g^&Gu3U|(&0y})S`*no!Rf$v8rOrFm#i1WxyEY|U-6Gyj-^;Fk'
        '40XOIUUm<4u1BdUJyYei;U@MTN97N&C*5y9?2cn4Sd{ltx7w{0!=jWk;UYftIrr^a2nKf-_h!7UzV944g{jFXv6r}8Eg9$aDejkuRm5s9;1xNYM=EBBe{1^E{clZQx&N(cfcxK?vc$hNom)1!EErvv'
        'UHe_c<=OIein51<UlHtnyKfo%E$$8yuTr!-v%TICoUm-N^9eQEImYvMK;ro+hwi^toKGkxq1EH%Pblg)I9c!O{8VucaBf#zFafR~%f~1kA?G$eX7NnnwO<R>pNq^b<Nn#S;5A#oB3q!{)<B&Us1`Jc'
        'GMx`6A_myV{V`Aw_NN2?K}FcEp<USSp##`{OXsn@1jpzy{etZkI7YvbN{lJYjBO9r3)?i7hV4BpOUf1qq_)(V4E-~+{zAdyAAfct1(Qh>$hkYsxRFm!B&(L1;aC9n49M3Qdj`aXxc#6$ko>&NyVc^u'
        '*_PCFh8)|}n$Gl~=|RI7xRr*<z$b>YUMZH;cE*-Kl5woDT;%rQ9x*)+H^;O@bETR)i1N;wo0y}_pTNbMdrE)1d7{}NLkI^Y1tr<0nh%-}y2}r2CY<@W=6*6e-OdsvoVn8N>s)8s2-^rtXU+A87PedV'
        'T2pOPEk9d>tufYA>s{8hXvI|PQQQ20*nlLFUibl-(hUuG$u{3MKhP?-%>t8bW8g+0#~9nwa8qqFaAb*XrR~F@B=kXB^h6-^A4FmBqv0A;JBp`JN~HGGlseG>ill*bKXs#_^c3}=sc?hoMVduJ=ykZi'
        'QUR@}2WcbRINCy6X*}(qFK8m|rW5ououV`J5?!E+G#gC2Ompa0xVd24ReF`m$VLC83aX?xn4rs>EPw^jTP%nL(c7#c3n2#!V^Oq_MYCusWNla*TFKh6cv{60Syx)a?qGM&2dqEqPn*Efd+0+pfDNS0'
        'WMs{G35()GSQ0P6UNkRct$7}6&mGi&h42Ez6tH$cED#SQ@^^5wfF&bk2OtH=;00txY6nv1BSkT5UwIWri^Wk2#F33SvJrANLe56W*@#q|A!lP%D#+Lf{f<Q~#sTAj38<Nn84f=Z(92H7eg_~$)S4<0'
        'a<?Om8q#E5Ow)i@(1tC*R$xDH0C5L-NBRMIL=GEdi<U?8;b`-4XkZR{+E?y<d@&>}hJ?kCu$aCD4guc*hk+x&QQ&`o?}3y2O<Bs1d;^^Y&H?9vs!~HVokznLCAWhg3&aD7KzjhSflf-O$qlvVMkF(Y'
        '9I!b;{#Nu;CGrPIJr^TyF4E>B#c-)#hbA$XOd3b#K;Bk2PawfTQ~5~L@>yEWKc;^}la<Jg{y=I6Qg>u=$R$!6G)eieXhR`y7?6X~vfvMZRnEYu%D_0wpm3lG&=iOOB7tT=b07+60kj07fp$PF5C_Bq'
        'i9max6OaOQ1-b#<fgV6lpcjw|qycvTy@5W!oxoi{Utl1R4GaPX14DqJz%U>Om<~J-ya6l#79!Om_yxdXU<vk@0?QCy4y-`95LgMU!hR9(4#KN}H3+W-{sp`Xya%iUih=dOZr}oCV9aM=p2>hASb?oU'
        '$U{G!f<BkY5;7n?0}?YZo(dp$F|Y)COMztwF9+Q9aHm{_a1rp1mMhScOP{)CN_UL|uA6eTtfwg1q}8FiTmws@NOmtmM!F1}(^`ye@Y2A-uouDez|huwCs`yv!oZ^l$)#eA#U;oaNs2t`9cx0Y;GZ~B'
        'B3aym7<g^~jDQJH05f0#tUv$|2s8jX16_cjVDc~^2N(tRPDI?3z$D-);3CRxh+2hVJVXG^!1U%o6p)2H29#eaLq@ua<5hbW4@0V%k>O#41#)&n&Th!r4O>?RTUW+9@~g0SWf+0Y_%<BfhNIiiwn8#f'
        '8NWysKqW?5pe!eoB~`k|cp*kj&35F|Xw-cSFczb3955c3033t<j{_%wQ-H87r-3ujVnb*&404+w+!TmFxFg@opeqJl$#&ULQXWdmLrHlksRSkDp@ck?kcSfTAf*ISMD7yg$iqxJ6!jPe<N%{ElZ@te'
        ')Xk2%I8X-%>fk^f9H@f>xeJhc4dw))?=_egs&rZmp26lo7YC&+%Yz;W$I@V@3ZVt`Ika>MS~`y<*kzW^55jT{1v7>LIlw5S$wl6=C~F)r9+)7@6m1($F<?+B7*q-dm4ZQ~U{EO-R0;-_f<dKVP$?Kx'
        '3I>&WNzO&9a?z?>lrRS+WTJ#jl#q!MGQp~Ruqq#{$_K0R!KzYnfx8VQ@6*uIG+6_az8|H&MT`S64#YSR<G`9h*w7%fB^W^6DFkQ)GzM<Qw#Fb|D*$7R+5l~VKg!;wLv}x)Kac@r0(S%V0QUm-0RsTh'
        '-@-QE55Jau)^Yt|9Df9O6c`Tt4R{QA92fyS0sI{pDY-Y?hds~G?0FJKYZ69l5=LthMr#sAYZ69l60G44*ts3owcqap8-R_#2f!xaLtr!T8L$J`349KGq1pRmsM9In2jDbt2EZIZSHRP&ybY=FooHtn'
        '{A)ltPyxQfmdSadA=Ut42uA?P7!w_UPIASS$GRdNIK&1@8(k?ZuUtnY3CoL6vByH+3!4*$(H}1Day~{~9?}lu3!&qM(#D9<<+XN`78e#!*gnBjKmp9c`T<rT0D!f^c$ou>YlFqL`L)`)DAyOhS8&4O'
        '4#8Z28n!fxv!<4lV#>j-G}3=sYJMZ~=ks<Q@sV}JXZVUly$NGagbo9b@%El0J2ihcaD*Sg_5@$x$wPcEkk5~3seY^_mH4^qH-di;Oyc*|ig(lz{st(-y26*NV!6HSm-ZkP{X$sZ`}1j0CB1g-eQLB;'
        'tvq|%_&QH`x#n-s9X|#X)h*3S_SM>@@Dp;cCEqRg4)Hwx3m?cwfZrwjf?JnDDj(&^k;kV<KNq+HHdEzQjA-Kb%Gi97UgmJ{RWjyDy<X(Ugjrr|pFAfeO5&H13$gsDr<`A4_5atCw_SCZe}*$8Z%tjI'
        'KkD=L?;(UAy5SrpH&M!*Tdd~bTgn~7_X+DD=2opgVzfGi)fhR^TI*so>y;!~GY2zrE8io>XIuZR1<b-030`7$zg(?7$-&}!<hA1ONxrtM+d9;zVcwk=^K}?0#4|Kol85yN@vr$a*rs_)5p9(Iyt?`p'
        'BP+8iRb93THg^uJ!a&}UkCh`ZUu<Q$vpkkmlMc(b7J3j8w@Phf`m{KC7{3mEtQ^fHZoeM==gN|6#ue6M*&NmO$A`4b{*41ZQfRlPCFIMhW*BV$vt~_%{e&g)mU-S2`qC3B^*y6V4i)k=?<45#>bWcb'
        'cOHlSN~tkRd)LD6axT<)<gCx=M{luRXFQ?bbg^I5N_Y5oE%nInV`Fcy)M6b^OLP_?3}g6W&GD-1#dY<sMQZGw^pRq(S43bHoA~QD*^a`RrPh;jmnUfTi%l7HJ3f7Hv0ryqt;lpUf_oO&z|U&yrowt9'
        'd?>g3t8;s;XnxiF{l3c9?R~1VVP}2z|L>q-+1|a?mXD{)S#F$uB=Ir2^zQYfdlp1IA0lR-%BwYP70+?&h(GM_D!f*d?GG8XHAiGgbx(TcmEu3POiyfmXB_KpZT-miXsz4mIWIdTe<8B*uXXEIi!Mt$'
        ';2U`+l+WMwAu+$sb<+|38HdK9@_PEUb}!`CJtO+j)&rhZUxg=bt>?`2dih)3WT|rH!5;yB@;b8py0b>wO*3f$`t+DMOXIKAtSMi`ow`**picW8+$H*6LqMKR^ZcL>y}Hl*H;D7Zs<fW5@|tJ77gt}m'
        '&`Me-OHK2Zd!14XbmuEcGNiLTv{i%0(nHQVU5xy>+K=;{M|JY9ul3=#V;b|t!TQ#L_0LIvu8;o8hQ^0^e&-#^KgYJOdmch4OLrb}pMGYoo;^LQ`P`eTZSEhYhyDJ>S6>D3!!~^)ua03>=HJQLyTm`1'
        'N!yfn({0J;U-3DWXDJltvBDaJ@(J3JxxVbX$ChB8=RO(C)A*3;>xXh)(QHlS_qUn9>#Ns5TFg<u@^!^ZX|HeX)wQQPKRx1Yjp{q^)}^{1r50bm)OsYGa9;zwkx%8hx@J0`mdfjDHJ{2~aIdBL3nIj4'
        'y7zs`dx6iy_GRxC_ziy|F{?-Vk*?jJ(4v;y?5Mp>6>jaj_EkMsYsK)n|1;f<Uy=1+tNc^1{Wb2Zm35CqueGk@|3~9Gjh4vk_?b1&Wu?8==7yT9F?no=Z!LTBR{wfX&$R<zb4m5@N(kRqv%WX38F}t{'
        'Rs0T7^&6A$b=Qi2ttao3K4Ta8b!D#hdH3L2Yt9TG`3CFu#Qw8bsbBW7GHqS^ni!Y^UGp~no~ddK*vhNV){o1rXYS;$)Y5pojIZ^pTGd*so=>3HHL2p;Xj^<~<M^L)A#9*VIAwVep;@#M{w6w48|Wh3'
        'S^9~7p>uSFoOFp?R6)No#scUnv#}tm6!%p!Vxg=RGqAQSku_q;tSgIP-C0i-BkrYSZN$BlIF`i*vUVtGyu43Tp$2dkvcWZ?AZkoaDU`y<MBzApv&j2LlPHGTQZq_`i@;t-Y&%mIvQk&-hIHL2m6}sJ'
        '4M46eI13GgYfbmVnJAlvK;i@Rkhpt>a!|&@G!l77!L_B)IG<}nxp0v*mL{MU6X_|G{4`BN9iM}XrRg*ib)5xw2fa-55Egf-M$;Q`ooPNfD2f))BBU>%#S}nGXes98WwZj}LRyLNDq4;38d^(D=zVC`'
        '0L^a3_9OZX(ze4z$va#F>Az_g1=DW0Mzn|al9~3=_hh7Fa1H1<oq#S*!nKlj!8V{D(L-UfhZOYCPx9XD%LxAr*BCukbsu(j`VH<*QsLU851rHlz38IeR1Vi3{aHcX(W8vIp$83=%8blNU6_fPs4G*L'
        'g0PvH5w<W3!d3?D%R6gLV1SMKfB_9j0SiK?A$Sl<Em#-}qmC?`g;O$X!kSVi@F4;*kt`B1%~%vAuokQ(#mPHy8-gb>)DsM9MZLh2wiLqJu~@{%u{cPJXYmLpumr>>vP6WFSqDmC9a%?8W1Uzh)Fg$a'
        'Af_|xLWy8rcj~};upV?5IM|co<sH2Z<sH2yurP~)z{G**5d-?2L6?eTA(JdLfiuwv3+9>R{mV@9&wUp&lPnCSPLzVM;9?B8*cah+@XsXq$8`K-l7AtRe>Ta#0Li~5l7CT>e~l&of+YW%f`89}$J6O~'
        'd9VFE)KPG*mE;_goHIzyG0C}L$+;GibHS2xEx@@Vgx>-4!oj@tNcq0FhZ&sv6nQ^`GfL(eB=d}tc?~4<n2vc?$-F?xyylX5k&=0Vl6ety0gh?>6Zigimn<|$7Iu&<43R7}NEWuCt8kqp7kf!A#!4=>'
        'r)zL+BqO^@M)r_gOq5*gEV&pjxtJii7%#b)Ah{SXxtO5iVo!OmH<OHPqGM#3WMo^($kvjP?Ia`HN=CMpjBF_x*-XdCB+1BR$;d`JMuzDa*$9kmuQ4)CGO~+~k#Uld(XfYI!G6KZ6v@j}mccSKMs|~o'
        'v`I!9wPzw?!8-jj5fPqeB6J_+E_RQympc0cYjgOS^p<j(M*GC)I0l#w`H2sZz7qMop&}kIKSmE2deB>j9(*(Kn-*RP>;pJ(0CA0g7fpq9zksp~c>&W)Uig|~ERREGXdQ^9(f+_1h598ReMk5`QI;NE'
        '>2I}g4?W<)DWvfiLf;8)D4$X{WfOcodeXCcm>iVl4=e-WSJG^WH8jj8D&0`d!!Pj<#wZFiyhpPYhJ0Qyok3Y=cm*)e5J7psY(oTp2lxy)qwUWJE(1G&N>fLXjvo~9rdN^wRgp%f``MUN6{cQB6V0}C'
        '#qra1;26rU#t^T44=k5un}uG68Ix(YhE(8g(?}ZX4J8&_+=n)6Fg{FS?sjT8uM5|O4HReIOi2Q!xzyRTiQ;Nt7X3pHr60Y9@zvSfi$<HaLAN;+CpaeiYzDPd0_X|lZW?VILBmbu^t{rP#wmXR#NSc1'
        'M4ke0FdDo?SQ$ve46jp>fN2;F0!A3hX)7=g*bYoE7Sdc`f<=tUSZao`Im2kB)`nyBn_(917GdKSnrqU2LN!^CFNao2ETUcL!(FCeT4^$3e=hw4D6$lxO!$Ts?tLYc9tE<L5wr$41ndDyfbGCXn!gQL'
        '4jeZA7m@KW-D?_5^OV2R-z|e^wQ(&?HGWQuj5}zCX%}>{l%6!aP2-HqX_RpjjWA!OY;zH1Thi$PYXE&=*h6c8#ir9N*tnS9H>{>_3}}RaWd(g{S;5E>1RpRPDGWMqXFd!Y@+K`1<Jk1FyMO-=C3X9?',
    'mono':
        'c-qXp34B{ul`wwqdy<|c%Zn^avMn!KEXj+!%93o$i{v$4qu6m`D~s2}aki#e+7#L}bfa{mrO@dHgtB~47?9hvv_RWH8P*n<PQNJ=IzUTdpbVw#E!6UN&VBD`iygvz|NsB@PkW`O`|fs@d+s^so_kFw'
        'Aw&-!3X(U_+t;t=g})K<Kndhd4Ma9i^j<M?0)8Kd-`0VN$?hlq`otgM_Xpv3_2!BCrh?bs{t6-VUidw`aA@wxEAQx_tneTqeEz}}$F1(E++sqCu>7a@9$7jxU(a7lh&Dz@j&5o0*b&IjgZ2vGTfKDf'
        's=cq={OW!}N}>OEPwm??w^+LQ<*m>@j>o?bGKi1<8h%3_sn~bu_{qG_j7H%1TZAYdI(XT_oMT>9O-OM&A>5A-&7C}=T`K5<_a|}uhvyFM@jpHY<G&Zi$eliN*|Fnm`-qp2`~QgVj~v}|<d)|jEF+{4'
        'U?Trc5I5ZDzd1*K{<oRj_CJwa{+EzLe)7w`SK;@oy4NP(ZjB$|Ru!}GQ$;u;{)2k_JMkBx^3>a{Ydg4A)>6tpx_~+KFnxj?Chx_X+z0tTliLA`*&H3=p(O=3Meig^XyX=c3aSi?-*h)=q9KA^X~ecp'
        '6KDajFSk9^4Ik%-)t)bofq#d3Am?s;$GN!k2q{rPTTw_&mzc^R?Si!PB1xO_y?BXf2GZ0zX_wRvelK5Qs+E#Fp6ei;kiO+q0BMs1`+8~W?<9xxT`Bc}bt2L@Q`4q(QXnHm|AEvbjlDqX+mVqbGg8kb'
        'rg906jo{r5sUK38G>)y8kftQ~)@u*@f?2Wl;yPo#lr$%$C5b0flUDj}Px8RppHui@xAgt@#_ve^-YMY#(~*?q*kF8E{*#dEGtxgoYrjO7a*6K#jFega3y_|aa6&TX?JkKwvD}D6OH9L%LXgHGbxY6p'
        'K)M^!t&o%{={%$tApHlV=Oz5UA|;$t$D}f6Ayr7Y8J5zM()(d)u0JpJbDNYR(wMQ$ms95Q3({|-rxViqA-ye?B@!>yNb_n~>N700xh%<+RJw$vy#AE=nj_66c}{61`B5a5A5D=dIOa7>gv6bYKvKtt'
        'Al(TmNXQyU-*~x{nj!6!zA?QE(q2d?i>`t65Tsv9V|^ami{Bm}ir*Oz#>?Tq=J-xX%~*plF%PQ&AqDVB*|&m=GYM{m6`PQH(n?OzMtUv(LH;xRSF8orB5SGDZgtu2w&$;{v62m>jhvy)ti+eC25X_U'
        'gq65cD)Ak0-B_Jp9b4^qCFhmgS2REU{ZC<~`-ubkw8E=)@^$(PlJSo_$X2pinoDb_3C0kj{nSH?XfZX?W|~FIsg|0lj%L#~+Cp2Yp7ud|I+9Hc#7u0&PTZuLG!s8*A)Ta)^pOY|Clh2l*$J!J0df%5'
        '#>>btT1pFP8SSJFSo^Ld*OBYV`(UN~Cvq?OFgZgWCjU%g<Z<#v@-+E2`7U{m{D8bfenfsj{)_yIyiVSr7CJ&pXa}vMd9<E3(FW?JqjVG9MF+|6X%%g!Ryssy=`amaB~{TG+C>MbfzD9{`2(${YAR3-'
        '&1dVof@on)){rdFTFOWvv5*qLZw;v>bwHb5GDP~xCNf3_sh^CJJ!Fn7kVSHYY$5-fTun}rcfoS~ZgMSo54nkaklaD;A|D{1A`g*IkWZ3Z$W!E5@(lSZ`6l@q4Ulh;pOTl!kI7HSuYpFtAp*GuxZo<H'
        'CZ|Xaxq;|m-OndClU#BmF_K$}iQGoY$%jZ0c|R$I_1;SEA;siQQbFz~4ssuHkq3#BJV2_*M@c352<SbZA&umJ5fAw|X(FEnUiujEk<XC;`8@do@YM<ll1G7e9s&BFB^~535+YBKZt`UkCSM{?k{<FE'
        'GD7}^41l&VOukMwlW&o&z|q^t_sJyr9+@KlN_LPJNtFB>nI<og8FHTNCjUWpksp%%<mY6Gyh`TDf0AYL8re%;A^XVB$RYAeayj{La+Dk=za>|Y-;opKP4e%wmxgIK?IA#Fk2OXnr~0O?*5M~e&X(br'
        'Y9cxnYqrEHr)T$CZ<(Bman89X)qtjj1;@O_W{Z*O80m5JJ_6j=GuvGoqn?;`c5iKr^Ehk{TWyT@SQj7V3yh?@CuZoe&dzqPa0NZxD^9*A#`SDHX^rU|@X#~27*j+}KEiPvG!wJ!DY0ShBRNLeU1Eht'
        'NB1KJYJhi+7>P{nnSR7XIo6@V6XR=Q#-1tcFJ|iLkqTI>i`Lk=NKE01K2k}ud-@joVyeC=Ta0&3kMEd*!j@a6tg%Q0vO-Wg)`Cwh)6>=!u{4aR60)RU)>s3+Z@`l0B2!kt#w~N!m^Lys3prMNr^P2f'
        'KKW-Yv(wYl7Qj|a*Rv2K<5Mv*jD>CR+cF$0!>6+0xhL|-0+x6}N#>`g7w4v9v}Sr*f?(RZ2=F+%r)y(Mj}=CsaLxftLQiBWCOEodYDYIv0IJN^##9X5fC=m3iZI`8#g_=KMI1hU#+0*t3o&K24PN$G'
        'Z?WD2eXTSooq(Y&Q?n7v-1zjAW7;-tjfEzr;GG5WA`PWBCU|0+o|;Esnlh}b;ise90qo-Fo{Mqwdt-C~1`-phYhxOZ6-S!`U@6GF6<dgfW~Z^pY%d$F*7JxahxGJySKAVdljTWgB%Rm_t$`u*0O+&U'
        'zFQn~NK}SwVnKq$tQHugJW3#~W3E^1B71}Cu?na~EJ@H(E9H0?K#yjFna~HlSRA(LYGC4A&kD!&#TMs!Yh!sHC~CFFa(jlb0eAok#q#jiIQ+_E^wL8^c?>C5z`+9a9MkvAT5p-P#`J);+E~74c<a=P'
        'VzGC+B9^_!ak4gM@C<L68lDg{EjGwEu>1ng3d!%8oLb4x?}^d5?wGy?ryQ_W_ew5)<iSUbnt&F(GcvV;=mU7WZvhHJw|Uhz2UL@vE#iBu0y7zNrU8-x82<p|rW0!e60Q(pZ~(q~Vx;pCN-3k3(E}ol'
        '>)SdN%Xf5J`(io3e%TISxo+$17Yhq12vh^<?(Rkm6u>(=w^E?4iQQUbu>-nH0Hd*{HfHv$Q2Z_geB*bKXNAY_V$X^Kzb&2>C4QH9R#f<1>RA!+yUeqq#_w{^iUz-HJPsNEG1V+!+F`AW(Oo!OYGa<1'
        'm!`za%f*+qDKA}#mq*2yRu75g)@%qT0QHy%D#DoxpAF!%!no`JAAUOkKK!l#`0(2a@Zq-$;KOe>z=z+J03Uu=0etvf4e;T2oyXeF7`EO6-4@PTLFm!h9!64_gmuWX4W3wiO{^Z~V<Sw30qX|Tbj-Cl'
        'P_SRLgax5*l1aRhqv}JBi#1lSD5<e;3WOp;=}ke;MrE2kRv#O=4_Xt;^j+8|OxtzGg89UBmZ?a+osO23W@<!O{eTYuVEysKWSMKJjRib)=JwiH%ik*sjJ*KGTY*Hx<h0gV2T&vcY6ow*Wxz22GGq!C'
        'K9IVwBDGLzEC39*f$TEH%uq}L;?&8Ct>{R1EUTwx&n<NhtF`?WXfv2z%vvY57gIU9<<i#JEXtJ7mZ?V-R;AVQsKTWzp6*6Ts|BI$U^N{5voTdq=5(D!X(z5qik{g;U`kk2;kBY?&H~S~DCsim%)!t='
        '{yX}C#t!JAA6G1G59<ZmTc;C;C{tA+M1UAdU^wLktwM`92qzALhfhh8Ci?<LXqRzeg<Pde!iA$9(A1H571Of!{f+_b6sg#mKp_GnVmd~)PSsi4VL`{yOPN+2mqdz~$_c*)Q*{@Si0g5?L@fuhd{@dy'
        'dSr6VqJonNvP|L-$d5Y2Vt>rsGZnGGnrdyIu3KrK1u$>JX>Z3Zk+iqn>(;$kjUG>|t>$7K_IhH$np<FO$YTK1hDCv(b+HDh(Z@hW{&b0$p92N0TLc{$)B)3{4rZR%e!pi$3u}#B<sW3}f&Ztt7-2#='
        '*6sjNmBKH!X=$7TAb{IyWUOq0U%?uiL&A#$O#%gjfC8g9?LixX8E&YH`C*n1ZIC|<&CvowECA0Vo>(h<jUpEN0NvJpSa@Y@jd_rvW25l6+4Be?{qPWh2Z|3{JdaS8GY$_dX9CL%z{6H7gAbEf1|POz'
        '8GP98c@$(}4?Io56J<}+o=2&e7lkJ=ZwHp6__Pztv8P>Fjy>(ha_nga`|N{<S?m)Z=CDtEn8!ZxVFAl*f`>&cgAaSK3_k3|GWf8>#?=c?``EbfX_<`+pZ2qH;nM*&E_^!3#)VIZ*tqcNFdG*>T?ROA'
        'PZ013`xOhp<K^OG7#@!z(%G+W_;n1{TB*!&@e#|MU}dOO<_f6Xk!bZw_KVdxDL!J2tHehv{w`=oD)4Uc5er-`K4O7uploNNy;JNLD}Jr`h{aEfk68RYP*W;!o%o0at`{G%zztBgE79JK>=!G3llX|m'
        '-zz?1@tdKhRN#H$BNn(te8d8`dLGGQnr%#Fc|^hSePA?!7@Y2|iK+L*_=?C$d9kh~U;ut=9MnmA2ds6X*gUdAgzm=)2{+o5q#A#ObYqHsg<tJb7Ya(Plr_!`ah<9<Rk@O7>AIgboYSAnKBqaS3W0&2'
        '1$p}Jr@`Qr|HHf|(G}CXQbBLt0`vOjDg3?IyHbh2pHLGqgMend;>N5msZSHC2;ID}Repj0Lb?dIiEB|+s*07$oa!g&+Kn;A?XZydKB`<)k=|bNkNu0ne-RQvzdq+8WNn0dZSBuo!`fSGBWdr>r@VcQ'
        'tGn2HUL(~Xfd2q^8eDrf4Xs@v|K>aCDZYo|9!L{d?<dH6$nE4l@=3BnP1H{7=wbRar{wfpDfemaEO(Ck3*X5P@ptjh@ZaTM;(x~fmj9bVP#6^DiqneEDE_3R%4}tk(y836e82Jm<=2%zP`<4ErSgv|'
        'qSC1fRhO%-QGH(ZCDrSyKMMtdRqzNc!jSMT;W6PC!taH+TB{yXZ&Tl^{)9TF{)+lr>KD~NRsXkUPIE|GqTQmsRr{kXOO`v!o7I(dU)CqHR&<+nJ9Jm;{#o~AwmEwsdm?)#`#|=U+1F>kKl_2~Kj&~c'
        'IXP`PH{{%z^SzvSt~S?{YtJ3ajppvnJ(~OL+`r`UdAWI(Ja?Wq@Ar9ey;lFl{PO&z{A2mo8nO&#gTrvE;g1EE75v)RZro(tYMeD5G@dlxV7$}#pvh_)H~ow0UrqmM`jzQV=32AQ+;1K?pETcKzSI1m'
        '`P1gJ=5vJ;g)@Z*3hya=sPNwke^U5gMTVmCqMD*W(O}Vgie4$MEN(9DFCH)6UHnAx*DVT5o~6W6X=%2EEF+dF%a<(QC>bh=l@^trF8yxlOQk<6{cTx)*?8IRvbV|=<<atM%fDFuH>=KigY~TSob@^D'
        '53R3R-?YACQ`_ckhi&h&eaiMb+p0Zi-*3Odex3ae`<LwBu)kpcv16y>qmJh*3>Cc<4_ExqS?#>Z`32{ju6EZ!*IBpH-R*v~lB@JoURL>JRa4bJRfnn<s&B3SR!wfre9gTz-}kh7KIM7L^P}3v+UsjS'
        'T>C`r`P#qLjn{pq?t68AsL!o8*L&;7>JQa_qW-D+7wccE|3ibTVY*?l;ac|J4;wc(eyPdSG}rWC(<hqFd9%GO-fi9!-Y<H8)!f^By!mRM-8bwz?YqnOpg+t1QUCV?(}AD2EVq2F<?AhPw$`^!w_eeD'
        'ck8*<^Q~)b6>XDk_qP2pSP*Osjs<TH-W9w*`0?Q9f{z8?Y&W&nw{L2{y!`|1kGB7`qrBtFj=MWP$2_l5ko<9&A3RYJ4QUM3X+R`#bOimMJmHoIPbt5h@I0MSz!Tj}h+0r7p**iws?0TBy-n|=HiJzc'
        'rJso3K|S#o3#f-Xzv?=~1y^t3f`o%PB<{-zB#(GPRoPTQpaTWrsDj%E9kq-qp-b9I#|Y7=p_ri8>s6Yf8n3}?aJU_U!RvOp+$xpO^z>Cv?P&PVhVCa?^71(@KMy<l+Sh2#E1_-K+1t9v+M3uK|2WKc'
        '^d}2+4>wQN%SSKzdihIf`74S1`3=f1a$_m^cPH`>vRzGpe$B@X0`w+QPWFVfB~(QW6d)fNju|6Up>jaHf~piEA_OHOVw7+kKLbeb;KwYXl0*rP@EpI8Qjm^Khw=z1G(+nqlg+8ut2Gu8Z7P+qz~uEB'
        '9d?(m*&oQnqTW_kR@6Qg=&@C0;?q)VG?ldbDlPu<b4k=DAbd3e;r<OUbwGl=3_jWb@?2sdU7>ayzMA8gU=>p-)T$*7s1;;}K|>S@<&0L~l*(2mVAGJV&x2aIdhuVDrW9bZ868FdNAES-d<cx*QFa%-'
        '_3;mX`0@B3Z?E)U+rph6e{Fn?jDPpLAf=B2hwg&@^P&GdQbg>eHRM-QC9*b0lnPD>tj#C8r!y)lv7p^rQe0#<=%HS&P0%2Zdz(zg0+nDa<KWA|dz<{eW|srTB0cQ-{^I2Wtu<livBjINXzS^2yYlL;'
        '!NIPpx$}$DEzvAq*)&?W`w;zjr_a~9`mLU}_F>#Z-w7*~mV1p@NHEj_(+y^U@-&Q%S1L~7jGF^ptP=-E=2U>$E;2?*QK6|IH#<wKRuK!e2pUt35(uns_Tvy8Fc!PYs0YHsz`O-2+PrxD_~QKWXgC<`'
        '=?MnI(c{`9^K@wb$mMgLJw2WA$MJLSa-<>~4dd%<Y2GZ6_44;|yNEb?9~*r=`A|r!p@OoKQbFcwKj9TB1+O|yR7!<Pd5Tb&)j$-5f|~>82B?%uVU7qw*C+-?%xI`u-Ju3%Z(g?|#sEMOqFz|11py|3'
        'o^2J?<>x!?`R)RnR#R4E_DR$UxHd+R!|o77qQ1~?vILq62PZP{HP2H`af_?l|J{H&TVEW`+dqCG{)+g5ieh`?I@nr5Y$ftziTnkIMUL#m58%-(VkGWRMG8-H922=BPZ|w5Iw+&HDP?{%0Te2g!;OIG'
        'kq37^HL%p$x-_t`&^<idy}+IK&-cXtvuD8{8S18v@DO&Sm3qr1r6dq)29^ihDkxb3WO6gmC7TQUjGFR%D?f&DDi)Xv`8XSMY<j&0g|gn^TYm&NJ$H_er;p>{LArUEhB5~8<}l&}N5gPskT^?}8~;BV'
        'CGhzoj7H5UR3Gx-fE6gi(nXhwN|FmoWigp0pd8lQjO;)7UWC>0F<Ke_Asq%e^=c&k&NyIzwaqYKmgd|+#x0ro%hDQ_nZIv?{H3(~l|=r0T7E2%zpz0&i;{#F^Y2dNAH?#A8;}9nfEx=rEYAC?4G^SJ'
        'qii1~u=>ovob3=`s=E?pRYXt;3+q-<N|W0{EV#VkKb+jDsLfpJQcztluX0wmjCFZ+EB2Qm1kfRaKtrlh29y|yk}4Ff3M8zCX!J}iDNgBphJHT&Fl~>216u$6cpL-82*zZnKrWV(&Jbunyo%>gnh_Ld'
        'OBrHaki|MOa6+(`({lC21iKGd8$=du$Pn%yd?Qu5cX!4g>+J3ATpWLV?sA|Z8yBOkJx%|~%wJ06=OG-4{6pN%l=87e{sNn|6jxjNH#SdDj=_ZGsbYzvh((o>lV)nh{1E?hz<;}<uScV=bLZpVqAjZ~'
        '8i~hbNiYU&;(j`;k*FqSsURC=fff`|t$Im8Q6A_toFKFc(1RIPYAA2e%m1=9<)SnIq_JdlupaeZpJUg=1oVp^ufNV^4_^oWhFAZ9z0-#d0IUoqh8uShHvro*eEgQd3S0vkGL^&<2r06mH1OdlY)pe$'
        '{?Lc$O&|KuIOiW9U;PeB0@fnysX9$-&CHjnmYKhlmcNq7pHIt=CGr<GXh+s&#r(Sy`3Ggl*L)0e3z-*ZyyF7!*PH8BX^wADc%xaKg0jq6E}`(D<P4XwnL5MQ!N>s#lG?RDGe~ktO{kJk(5xwU8s;Zk'
        'ddZwZo|?KWH7Fz`m*y&^N$C}*A#g5C!kp!k(ScBCAbOSdioHF9gFT#j^{u^EV9(G4cO}DZvqYmeM9m4fx&eCDk=jtTKw*&|*>Jw-h)$oMI$sQ4-r(RJ`km2(56wUJ%+kZlFloL)+u~>9H_<KeFECvr'
        '58H=+{nE@8A-+zs!<3{vR3ZvmpvEk~&9x%g;e}GKS7-`ZPd4LqQ91+$!Aa!L6A7!QMdVNVbH*o9n~D4h`nH%4V@S<E1h~DRJgn<l@=0nSniWc)poW;Q2FF<-jWZjqMXg3HC}7^JDPdOW1%u8e*+!!{'
        'Xu%hNfd`BN4*u}r=)(`wA=)q$8KTkn&yGco#eY7I?Qeqi^O#hr3)ST6c+k0^X`Y!^rzxWV7zlFvAWKX@0#WdL4QP0PRQ3mW2an3drW<$7-MF1sDXtj1T&)6He4Vy~0Gn>S_PXZyd+Cv(*h2h&VXv~K'
        'ttS;Bn~nz_qa$Kx0G`~Lp6K-^y^<*~UPB#+Oy=N0L)Ax5{)AKV+fV+OgW~5`-(NJirGnnS>f$ah9NglJ?*-hl9vF?f(qu?x{yu5$N7wRjM2Y+z5}!oZM%YM;P~*u}DFN4XglBS=Fzb{M#T>4T9c*PR'
        'B84V>p$!ov>fCI+j>PyuxqdV3>wE_WzFh?3$gZ>F9nIXlIC6mIM@56<6?AmfH+3K}-j&3-WP1`<9s(<CHpmH>ImxwDNmFKQZVn};f*eb(1(womnypG-N?|x|Nfi`VRO*>OdUPIBu&XQB77A&P?x+6!'
        'M~^PYzrFwHmYz;JB&+(;>L==~eQ7w(%uiiiQ}dV7@>df1^Ba_x<uT^xrR48TD}Q$)UzF24ajgB2^MSlEk`m$|Cqf1dRS>(a(5$0iSQStp1DI-sAizsiDEn?=`Uvu4=coYd7c;WDI1t@7;0StSN+FV2'
        'W;#?*Rtj3Uqs(C`f*y^oe3u$n*c_0sZVq?_hIxnGEg19$M7;rtz?&Q+=A-jFTWnkV^+)F?169GFmJhUr-WBXRZ>_wkwgZ)!#^5zozW8JFM`{MSw)nI3_QsyozW`aP;-@Ot!KBPBm5|>B+)_$v$j`*J'
        'N}EM_T11J88?mq-nj#8wc4S&w%7}s}RSM;jh9YZm6nQI4&8bwNscAXJT^12(Epkz!(a0r9vJy#F8O;LIHl=>Zn^u)bHD$X-S~OdwYFd$}r>8^Z<z<w(D#~igYYI`vK_5wOPB!p(DJ|6jkDC)bZZdm)'
        'lDEXjyd^nYI?F%1X<}lNqpp}&Qq9V}_pZeMqU4L~wABp_)sVD%r|8kCy`@zJk?~)Q$Hyav>e5KiOOJYkL2vvHZ&0>dQATS)KH~ZbA`}+TC1em;bCzV9L7xqVE74YfgeXk-QXHs&N#2v4zutS*ReSHc'
        'D>yI^yo)=3Vt)Qa{6%`rU`OXB=qZ|54NS}eqo7Gsz@7qhYX$l!aKV%<K~q6q4z37J8?2a2h#Hv<h#eXe9Y&+~b<g>)Sh(-Lw(g$R`?&M>G)3EY96C!C;Xq3W`i!iNa5=y`24W*EAzwZvJbEk@61}iH'
        'HV?WOm>t|0=$xdaxBzSdTrZps0YFu{?J7r_;1SFjqUTdf3axU_l~?ZBb7h<F#H)w^NM}DwPt4QM{D~9u@pC<kMPL2vPzMcl4i0w4&vh_69z9z&z)241#okbZhH{F8M-{DPi3X~KTh(mTgKbQ5^k$oc'
        '7ZEE0(<PFAtXIPG{*kT^ExiA#n_GH&TW;pg`*wE??Kj51O8xQg(Dx3s1^Y$4n6oiyG?69+GxOz@W*2A!Hn!4Cq^&fYP^tl*tC$B&p`<|C)4)l9)l&clKL<0TQ`E;29<Z_!G?kc6Rz<6Xbe*i(<#xMJ'
        'KV<Vjwwnq}W-|kqHtatY9Se01)q5`M+uXdnqjSa|?e+P(YurZ%x4a9ir;ff&ZJw~MykM!nZK|<xduvlyS5swcmbKurk=dgN%cg`R-kt_~X8yhej6McqhvX;Y{b_zOrHTV}?=%{U9G~!$sZ@$N;5Q~3'
        'Ht>_JS24v;c3}&$pR9wlTkHmpy<i<b*`=W|={0*^^qOtnc@eDc<+)T3S}6Cx#Kp0k^rmIvRJOkY68{Ut7AixXna;q(M4Lj^o5f88rQ``h6JqUK^!0CXH-m|AGNpxFlqpI|fxQ5I%$j7L_m)vLl`P5>'
        'PqYR-(af`yFiZ4ncin|8-*p#t4^z|lc>ML@_<z9I1Btn?GmRetzz;U2U0oK+Qd6ahjtJ2Gu*eV<xHiBFeL4jyc&%y`U0(8@fK4t2lb%=b3z?-=K<iwln-vw<D)qQ8P?EreL_0@<@C-FNMx#ka&>|5}'
        '4v`RyY<;3;_~)b!i?&>*v6PdoRVx)lPxZ2~gbHAax#Zb<FdFP=Z;u|(UOva=ufEaV-`|ek^GBFQ`e#W~olVzZGxC=c8f<$0Qd<5>B7c5^^0IanP4L-lnsz0YzdMnCFrgv)7#^%-n@F}2(G4N1q+O#-'
        '2&2sEz%{=J$OY>bS;#1c`!@zk%1a9jc{y2HK}oFCDvPw{fFl!sf*@PL^xc7;mhAZ>(ayGDM>JAuD+V+8yS~ag|B-n_C#tOYeU-nkgxSLhXkJY~vws6@$riG_Z>PgqrlLuMC24$td0Hr1jJ($XiU-(5'
        'V4%M7m7UjQ>lF$^_Q_pOfk~9xJY_adH`6y)U9x@G3+<K>SIAKe(hC~qpn1{ml4o!kDbp7gigs5@<H=qeyttjkAJ{(83TrbbC^pS?E7TmPR0KCqU*4?%BTk_l0Q=%K+knwHVB<<so?M*E9?s7X+gHy6'
        '4%nC&2OLb3G?kLAZpN`1vcXzk*KRWtbADky6E_ClYZk{CKvP}Xa}z3G_~yRLH3pT^pgFei%@>xg(HNBQe2N~W`+lf*XJxtdKa77Qe)BK&Zk^7h{}uG@fWCcfm3M@!&^5mv1z=Gx%ookyR1)adUY@-}'
        'm&0+nx;u8gO!f5J@fV96YPF+?dg6ijZ;|e-eFpPoX|pXeU!GNB{z@W$Uc%8N?iDj1D%k5P$}C%wkVkAUGbxxgM3b)<G3BE+kVn*JoTP*Cuh5Uizep#dT-|td^@VZlkG0FjaV%|onfbDoA?C*t`3sUI'
        '&;$Ja4%Yxyql?_|SRqvjRI+_QZ{<*L1)YNkDk?0&VA--69@S9P;gxDxZTD<kl%TsyEU%XI^^m2sgyK%3tJGyS8T7e1I%&&JE2-+Zwt9Wdu&xRYzo;NOd=3>ePJQBP`_ANI-MH`J6U`wms=RFH;(=*S'
        'y{)l(?2ISSp`97^j?~l~03M#4-4?%T(Hk5I1x9_IIv-$yLCos`6IU`!Y?1czGV`}dyHlC@ThsD2iTtq*%15|~WIp$+ME<n2%hdyGUL%L+i2USr5%t<is@9k&QKK!Eg+J(si3)UBGRB%x@U2l(O$xqK'
        'Eh<F5Y6i5O4wY=1)n8CkNmNSJ!ukz}CfVPsvA#)G>j5Fz;PKb`-7Z^sSxJJ<HMB;zF`c~`uFStncg~)0a%OML0wtb=-*Y`~=uJ>%dm0sWiTo)>EuNIaYUl%M)dID`<TD|y5kyZ771XG;>H)(NzK#+#'
        '2sZUmEv4C1rKYN-EQ%OI*HCygSH}qgnb+jVSoS5b4AoR>;q)cdn+~~K0+e(F1L2l%b5ng?mD^cix0aUR7CoXH7R_2(o0mX0Vw<U}4rX_mMWll%oU-YQBH199<CB<wBs{*gXG?{(+_ibQy|GuR4A+Gt'
        'KXzKJ&aIJfO<1k&KXHo_-rj3-Z!ULLX?G6~?HI1Abz8$*8Y?Rsrw8ubUs+pe4UacfRyNVG5qDjkJHArq-rwx0X-2CVFiSyF77#l*@VJ(T<w+JrrK0^W89iZ8<CsH6C1cN)@t%3&#6l`r=$K7LN=hw8'
        'yUCuL&BAmFXo0kq<aRK9Rq#sq5Zz!B3IKFE(istGG|Ex+md=U!`O8~Fq1He+tnKhGbLY=o<Lf*;^ReBB$J%?&^alGo@9FH9_PVl|WZgJ|A$&;@3_g)q4wpP0pj7}S3T<9Id2(^)1Rv$QThKmk>4wJ>'
        'V5!|Re`N2JueGQ1pE`Tnny2>4-moktm#&xO-hQ%P{v<a`#JxHn8~^_#h9Ufa9m5d*$6^>ZLQ&Eh`&TK3VcR+wn@P9AFpeP;gGsw96JJ{qUx|E8B7ZZ(BS*F~xi9mzUb`M&OUxj$EPo+i%gh3b!bSL6'
        '@_8lsT1Jc4&8#w6k|z0DH@+}G(YZxUxoDIM5o=2*)B?P%J-qv4Glx5U*PK~(E&Dsh7)u9x&-7rNQa`|%&;11Sdk+~24Fb!eyA3ojI%1~$5aFnjBBzVKsQt`dOdGS^2CAdW=CON>1-dMafO@?&VA-rT'
        'dqFdF3%-EcYYrF%(XwWPm#uAD)4Q+LH`C<_X5}cXCE<^s+_ca0!Tn<%U)xfDXmm8xIXbFs+1t~z5OC#dea;;tk(Px}U!?K!&>f-v<+ey99A*h*dKW;nlToM;w4nDOjgo3mg$BL3Gm>#42ofo@Or_xy'
        'Dp2M6#Tdo3>FQ5;agh;dW-Bjp6}yau#zM0xNx3XZR$o9lL%=K0H0r%JGCe)gI-uf_c&dSybGH`8pKb~Sni^YLv<G*5cIQEfg1%0!;q2LXSx@_!_8#_ue2I456hK`<s>$__7il@vGDMi2O3H(-3M<=^'
        'wCXRzyllBZH>ld6+&UUTsJyI{5~riIx~w|GM_WQmbQkcev?q=G(d+W<?94>xn80(N`c!oHZs6T9YfEQmOKV35@a`VQyY0i1lf$du5cxOS+20$AhI#?+tpK+I<eC{c7^4s{rc=R#WF{~(0T7U@3EHJZ'
        'A(WLA6&efj^Rjg?WHU9VPcc|DY)PrZ+oZ8l&)k()&V}dv@lW@+HHC$!=J-pL^mKIeXiqF%w{)U;cWA!3W58|e+d@Z5!UF?glq76~Ov2nQNorBI&&=N@>GqlVlN;o3P0QCL^2avF-@HLP5y>+kV)9ps'
        '{OQDAl#c_;kT^*lxj|en8i<m|mG3kW2(J_{&`~YRdC7I$#dZc}HL_oz_JS%Zc&8$Z>r_QwK@laMYPYMxUQ}o{=Ie8Gp!_(gQ=8^75UC{-3u%?&HjtGbdLqyh)Xp6{HaCAX9_#8@&W$RY+<8pVjQ{4X'
        '&d!dm@A@k1eaB|*nK^cBX3iJx8>$HzvPEYCrz;Kj_lG4v8pc@W<Bptyf?OmjjLt~xXh`lTKw3Tl!_VeO`l7r{TLUfF$R@!{XU>do`q;-pue?IvH-0QUJl=L}Jbop^^$7hN;2LM~Wse&L4t-|gEVint'
        '5~VO*2E=l6XcmXr{^X1x?oV1m70Dtz9~@=nNM^C=kP)}A#JLL{SqhwPn<lZN=?geiDo4uX^|5VDK5fQ+?16ee$E(MJlk@YF!7(*Ay)><7t4&we*>PWOQ?$`{aQE@uhg%wFR?kn&QD=YWa%X>c%QY?C'
        'Y;6T783*1gasH&V=BDRwP0K%$$d9JwYZCdJF<*>2U_Pq?q!f>exU`*~(9=>jy$eWz!%!h_dh5Nig(~k|>;!Q%(ls$3?ee#Tx%2U#1={yc#qXdCojv`b_(O!<yTSV7ROC-MuC*80uI|6UxIWBw{<qS{'
        '$XTLZp)__j=BttH_Zl|xk4Yn6O86IQAXg(s7Ks5Q!BHMB^_p2fLQC|}g1$TX>=&r!$#Ht!c-%9d=tH0AV+(hA!gr9GzfH23GxN8m<tN8Fwn6!bWNV2q{3?+@&0yomB*+nHhh%{yd0e!vYH>YbBncsL'
        '6f+<Kf^4HnHIt>`m@gR2t{Eb#o1*ZkAymtPB$qFt3dXz0r3IoEKqXzbl8RZmIvpiCr_O0DE43sSHIO`6Gz%9sDw<tvTaP9XpBb-1gEp7T1}XkFBgywuLi65dFD-L8%1Z64S4x!1h~W{js!L#RO2#(u'
        '`m>A*pOrY~(;~+}{-Z3`))}%VIR>p;=8Edz#mEtz-e5yllsL=vHW)cf>*&>;eerkb?vs1Yj`w!Z$HrIRo;xb`#x*k9epccIv9~!GT|M)YHiqib<9Xyz-rz-JdPGN|!#EdRzJF=u%gbjDz?544S^Tf@'
        'pZ@7j2<O~d9`*n||8sKx4Dy$lhtLIc?2l|DWr@Ag%8-*JLakU-G5Y9RSwNE(EJFo`Mxc-0hCXH_nYcb&J-Gd8TIjMqJlRiwGrsy&yBlXsSt9x;CVApqtpBn^G>@1+!L^C`iRho0G+r^T7329%!1y5l'
        'zs2aEzg!UgBg0@sZ=w;ye>n6KUFcIJ44*c)-k^XfAMgbj7@$fg`Odd^5}-MA2H<&kaQiPJTPPimzkV=s@IL^q$^HkiKfFn=1Xh;{vJEYAULmh7CKc1@nP)mUsuq+y>(CM^CYXV5#r^(p@+CWt0Zmmn'
        '3=V^{LfS9_B~McMGv#RFp?!=~Ho7XBvZ&DL@^x*smRPJqR!fPMa}7G{sw*n0H+RK%(~sNSE?a!3{GF8R4Ir{d9uvj7ID7-s?a*BuOh|T1$jrumq0FBSWnUonjeke%yOt%XKi`#*`fN08j(joI^SJhB'
        'mTwaCf$}@(o%{)r^85*;{5o|f6S4Ccr__+hmv@hM!z_P?=>;>7=|M%8Auj>Q_&J>CLF5z`u%w*BsLT!}i$!EFD3yJCnMI~UIq(ydfC|0AX~S76$%h2dlBmJprY>J+hrgu@EtKJ|iCHnaiB1Q@h!h!1'
        'AD%jpgi)7(WlHjpZe4o|^vt@<*rsqwY*Y8fu}!kdcY#yKvvA`0;^OfW3m75X*4wK-zVFoXv17}p_8pIOhdvPMW*<z?eM{1RpU%+7)AN)1czXWUw0un>e{6&DN&WgQE-xj2JhePqFP~1)yD_fmRgidN'
        'ARWqxn+$~pFs{kvEYbn#q_C!S;+4W_@k-WmLdxA%cS&(Zu#ztstYj2}l>!B37OiA7Fub~XlVeNC(fN_)x*c1~kIqN@RSo=e)`s?;YukGiKd_b^ZS1*c{)jzvMbp4P%^z{K{X(BZt>)g&_%Hi9?lBtT'
        'Ke8lnp-aFvm4Hq3yH*lE*kjY7ZCO;KuApGCjU?;@4cG}9en|_4r!0JQ0>?ZLS)$2WU4`D#mOx{DmA~3=D=#f62BS`&3mj8PE3?yVZ;(ixT&jCi^e4GoZYgFc$w~=#>DivKv7SnAF;#Fy-pZb_A6JwY'
        'I~9}Kk(Nqt5vQQV-m>zFigK&V_2m0p*76GN_QAgnZ7X)__0HmLL-#DYYOTecgW~VeTGwA)wd{kEQG8;tMQgYn*ucC=`ySV)dr6f_S*W4vE|Qc5<VgGCOuVIeo6^fnhYCzaB6*Wg;DMB8^iNJ|qv#@b'
        'n2mun6rl8rpl@`dGXiG$Ny$TcmOBpy_@Noeo%B|UhZH?y+Y+9!gOBGcBv={&7MrLXTx6^OkHp6tmE_ie$C-df$N)&64$t<4vljuPGCU9SHzeG>9sc-l-bew6K_p6Dkve%?26bev6y0GgMk<9mObg5K'
        '1*Vp{02%-Xp;4}9fn~_Lhd7>*XJMRqvR{xKeP<<LW)5}umseeHF+kcv4~N=t4LQQ>*9KxB(X`dG7^BO8^G>I(qN1r`36&*YW-O*+0dXxg5QF`~wbbZfdqGD1ktipOgtqO9o(Ohw=)YQ;sjolT3o8al'
        '2sSDv6`zx&@fA!eX68>ydX)q8t$emZiupU}Q<5J17RSS?QhAa1s&F#Cs+&21Ea>jkV0=|2b*IKxF<-P4803{*(acq8HnXrGYTCIc>TmQk1;Y2XbS`Z7MD{3laNa6UU9<0w+xF~KPmH)~Je30)lX|pk'
        ')A;64sjIr8O<hoM=jbHUuVJ(dx*w#iL7DlJ^1d_JP6%C_99iYP^vJ4kA}*@?e;8Sn(t_;0ZzHW$P5Et28%0+AT?ERG{Fj&`-yGR~F>Ge1`tv(gTLw17twnU~uZPR65-u^Gvygj@RO5*|9p%M%Li8Fg'
        'Gm*=Je(_A=oS>3}3ZZayg{{I?TOoRM<Zv-ODJy!jlQBk#2c|~)X1cm|`@+qgV=W8aZ4I5Ho7!6Id_6rre-CHs*wtJ=9tcLW`K*1L+IKdOZ)$7X6zTT)y8ByJUx%@NQu1VEv2zTGvs%fRh%Az2bBHk!'
        'l7|U8{p7BZSj^$!f&)_#PsQpt5bAn%w(qMjSAA^5nZHrV4yd4uJ1F|<1leptw`dlcBWOGss6m}Ho@6(!XhJRYj(_AM(N|uvS<Y<kraj{iJTM-As>Cs#(w~KSWwAe)c3E0ZP!nM(t!uSfGfOm@R?V1r'
        'ET+)pkPkHJH05CJc$4m9mXbEl<Vn{3*|RW!Gri-#9ljrjaR2ab7{li7-N*%O9J~#<;3cMwPjLBUK=j27pfV04g}H?zb&~hu+)@i=l&a;qRS(9k;zokg0Valu#mp&1bzAZ>Fojw(qoo>6hlWK@q}Ct='
        'UJ%W~x;51>new5wlT_##%*Fy+7J#fwJI|Yeba~=X4VyV74Styf_vun*$#C|dFNGpfd|NWI&6SL73;v^#Z8bATqoF_x9<jcBj_!^>)IKoKj^FI`ofu<<^X^A!vMn=zTUtz3GJk7Yz9x}Bwn6zwT4Y-?'
        'e>}B3)31M&qF>9AZ7x!t7TFfeh-{m^AhK;SqnH%gR#sxj&&$ChRCuZ}5!vQXgtmE`G6UO=2YQO^n)xHqlP9Cw3z<XuyS_?Oefg1j#O8I^;per@1)?W9343n>mhEXc(IxVyBpCg`{dUOBh-(Y}-MF^j'
        'eR=L=R-QtcqdhtEWzH49!`7kKci8CB)$`acm=#dng_cREqBvK@Cj#4o|FgihtD<8qxcQ`1^hNs=0_9YE+tBWXE`<P!o3a~5aJ9*&*ZWNLhUC-gd3tq8mtNmh62Aelz(&P5;J?x&z8Kx-S|_qC_>V=l'
        'H9h;q{fC5X1)nV(+W*C`?Y~0ERw{DUS5OPhdN`|CtuD@bIR3}@FV1F_YBZ%;XORM+;oF&i&K@ckD3?xx4*6V{7}#bGq+p3YvgP@?>(n_spCeo~6My6EzjKQC=L$S|d7c8gb=8Fsv(_2Jucytm%zSxH'
        'iTRpD{+K)$*gE4{H?A#sDRFI4+8lq8-WC4_?TgZPjYs1*jVI4z;W*w%mjxO5@*bC%uSw)@miC~&K)*&m!S0W6lJ_U#+Uj7^CWF<)QxeN^(3*y-2vJQZgWFVOOKSX+QbklsvR*Z1qM90asJ0|S+?=IO'
        'ImAs+vJkhdgi}~D8s*R@V```q>g@To{+7n5qpY}sZ&G$N`a0`*t=HuCL<4sEwR*R^uGDNX<-4jIs-F#%SY2Rh)|!eD_9y96^rPHQn7^bkR0jhE5cp*!&Ngm3;WXjMmJ56)(&#q!nKXBGHDfBRs3?U*'
        'pK7a*)VHyZ%8JqmX2S<^h~$6W=p<)}==HUvdwm6qXb{L=-=*k*dzT*h%JN4Ka;~5KEdEyf)!+S2{CgTq%PGN|OEfG_oWl)hAPnL0_zMP?0EK8Vb8cAJf#VWVVn7cb9-tM<YV=7J;X=>j&giE<o#M`m'
        'a&5Sq{3P>MeTRCO`|8K&&`sXp!vho`Ewogc3YAPHoW=FB3N=FMVjzXu%r2p!yiF8kc;ig`)xFfXl%20s81R-E`euBVezbXq$rP2PksEl~O=gB;)wr{#q6#G;ilef*ST~9&<!99bptMRdj-d!F%BMFf'
        'Bf4YV#BFry_3lc&MqP?~Lq0s1m^hUK+A3hkmv%D8Yizo!(C@^9IZj{E2mY<H2~XxURYsJ&qt8bR+1Z?5`g$F_Dsp(Rm6o#8IX`P1Je(3Y&7_-#a#ThZNL2|@DBbk=3N<V+2Dg_oi4STs-}KzjEX|+2'
        'K3k_$>rQc{PXVI#IQ+S}en<QPcFLaZg}O)~+5T7##g;{TwGaWX8BKUTt47h8S&RP866qCY%3jZU`L*clEF^^$dV@nRs4eI?Na{6gzDmxJUD5VHOILJ?=lz|X4Lr}C<<7?+>g@0Dq`Ozog9VG;5A<V2'
        'K<7{cEpvb!E19ONRKx0`R4gZtY%-xQN6VCz=H*gSVK1#Lt27&POY%x!s^-uf%>_p{GtO=XQn#Kw;z26^LQnhPU^^y@&1Qk5O`fI-&-q42J7}l_KI7*)M*mP&Vks@Pl$1&Go-1Kz+Nwe>r2?04oX@mH'
        ';;N*u*AlJ1Ks;UIW5<qhLPx*xjZeP&p>eM5gG=vTJ;_cQ1KGJ;z(gTw4mINSSxi1ayF9uM<cn-@?=88F3A8ZT^WEY$rok^8O_Br!CJ}7LZGZ52`hpz;QU2t@o-14X{)LWAP({mBb^E|z=fd%$^UcRM'
        'eUFWxUplc-LV7|WlQEBHmK}U3Shy>vKu-W(w*gbACF7(OZuRA6vy)aOv?SxCm1xujaHSJWOpH?7o-3mL?RcPL^P{lteIORycO~e;n9<bUKlb$a)-MZ}?P!|29LEKNd!5;E4WU{UObnh~%tSy5*(YxC'
        'q+<ndQpguiVMCWb>ZN#@gPz_Qf1GOf#$SIkdggZe&+#tzBjT>eFz_JH?kPb2lTY`n2v1c!o{(d^of5!__!pD7xhaAS3z>Qykn!#hv$SwfmjrQd+c)Wr@$Yk2>^Uq$T-)AH7sj8tY)>t~%aIU_r;zPx'
        'u@i+_m=6qKbR+F&0E>qTmEu^;CJcBp+03@wY>k>2sZmHqkD-oePT1P%A!D`u2ihyjKeKq2&u%Uc&js3-2f|yngdu5z%Y6-d0<=E<O-`TRy4VdRBis7=wqXK{jWezIJW-SJ#{@~TXi>6=9D5WQR=&AG'
        '+6XI3W#+VZ(;*#tRft+Xgaz6V9zLQ^Q$_ssDE&b^&fR>)x3;dn3mWJK+?d!&-74ZEeW7lXz~Mz*AS2jKT`6Kiof>3UQ;lb08|$lmH9n`Ktg5^!F9%P<YEn?;OF71t^h@w5C^Mv@&(pU*xVgKv*FV=4'
        'n)Ua#c5e<Y_v1;(Kwn=V6p4f&Y2jtxViuo0-PXDt53jXNXY*N$eO+^Y8bdb)rufH(+dGDbJMgA2puXf?LF)TMUdqms0>RlOd&|j#rP85Uvx!L5XB!k1c$yT}3DGs53J$MN8T_+nd9B~tHREsJ-#4%y'
        'xj>>kZRPR|Kyb(uc_99;bax8n@1dvYPx;OZ<X$92?rlkxds#&_hNRrP=g!-Y&mN<v!nAjCa3KDkFwVcbq0MjeJ*0SJ$v2*y<6GDqFDAui2S~oGVrV{)lzeQ9LKJ;o<AYx;D6Dtb8wa@RzA8^&RdvN}'
        'FVj<_AJIEajv7xzO~~o!s;=lPzY?R9Zlzbz?*U}RDE*8Dxfhduk)-sSKw*HQAV<eUK`|{BB&{)VKoW(YLlS<t_zXk`FzCCfvg+9Xrllv^2cz_=@or~*z0+COHx=HrQy6LM9>=@q0Q?CSF;z$Quc#J#'
        'Lo-?p-my?wz-fdks?_i!FfPj72)egMC1_6bXc~dmy$^5B6V#yeX_QLMcB0WJXLQ;uUa3)THW&yo)EVk(YwQ@OQH0S}`Fb;6e`BdxQITFyGC=V`drhPom{MLq@`bC55f3aFm9%i}3PpZaXaD4ZXD8#r'
        'D<}I=8E)tL{4IU8RlBmPO^4`*n*LibYW@8k@!trvc-0l^tE?$?I7*v4JDbYe&COa))szNtSvth9=+hz-r%r(w>?j#x0U_3?5mJC#saEZ~5aKdJ8D9QXXf_sH3dA-aP|Yi_dw^0PoO>Q1q&I!xRNs4#'
        'wWmU5q?N0#{>T@e%A5XI)NEu(iUE>p@^1{5Y>}^=c21kcNiwrr<gugd59w&KPJ^;VaQ|)zcut_(36~9;JO?vBODkk;m##9}N3ybn*<4)?FJuW3OQ<KosQ>d;rbAWb<rWJi<<;fYRh4d6g~MjGlvx04'
        '>HLl7ClG0d3whit@i<S@5qN)Ff4j51%;_vG+w$N`leI1V-=lA*BJ$3*`l7P3qN1|auBJe@s-?QVEq(-b{{%)UIS=~DDRM6WSR68=FL#cUS7R~4h)?*8WHrxOTkC|R^*Ee$bxsG~2=Kz%EImO!02K0x'
        '>adR4>9`ZsL1CfN6Ks0BoJr{B>5!J~x$=5mW3Dm7iuyv}VE-A~6#pJ@?0>+huH_nFRAw=*Q3}XnK7Vcw#dH@pmaPLRq1TzS&Eim18NpC|+OVsttE*BHeX!DQuf!CO%1_Yq^8m?vpyzC&Cz5J!PVHWH'
        'n6mw}0>UX#wOL4(z%XP(4w$?-`W#SY)JiaUbtwarZeQR5U~0Ej*H{azHPyCdfSul7ZL`+YSZ&p--(Y9}?6kwmTtXgZR(2I?YV4v`GN)Du9N2nDr_vHMuq*5(Ri#y_X13;n&;(oBFK^l}`nsv4#ALQu'
        ';)kS%|0R8E%ZmDui#GVc)%BINztJn1b*e{CjUwe<QJGrZ+!)x2M5j^cm3fTpDj>U)_wqs-UMR2IuWKo`+l$Le%k9N4as2A)%l6`8yREp`A@(%_ebq4fq;f_ujWm};00S*$9TnTlOM7+WI{GMf<R~t('
        'uil6KLT}drWIva7kB<z;vVj|10>}gvuRwhaJps!pVO}bga!w6)T{oJ2ZmFQ^^u<d~hm35?wb*Dk*>KC%WUFAIuYuIP8&Pi(jOpn5UQ=jzIDE}D{Y$M4lPw)dygiKO@}zIJyLE@3pGm{uF~H!zGYs0v'
        'aS0~eYC@1e!m4=Xejx>`Dit@Q7M+3s6BZ;G$$s&Y)1e~dN?W<52m|qR?74Q45Sj}KA*oaVtx?pY&<VY{#L6gRFD?*aivpx0p=*FfMa2#TXZ1ecT(~U?(220Ft&#Io0b0+ec#LZ!G>2$b2z`R)NO5gv'
        '$)D&a=+EU{E6AFb<sBtkQpKG!O>Q*z_BQ)^dj7;dea*etRs~t&nz@6-LoA`fDrbeY#A42YHI?efAW-`XLq3Ie0&Y;E0(i<KfPPy%LWK7Q3h2N!3qVcCGz*d&ccm|!U0YDnnSY?<puWYdRBlx%3j_HF'
        'OAh3BmK4<K!hK<#T?hX!HSWr9E>PqNm76P7#W}?R!!_3!0`Q=M3?WZZ;M4DF+^ugfE)M1+z2#HP7E(?ILcM~L<8##<9;n!tqv5Dd%K_YE3B&1HM)R_{tgO~7&<4w4iNcMq;v(@VMdCg`J>KVs%Mwdo'
        'fhD7ZB}V{n1`aqT+}r2va|hl1?lX{*&rN6SXI==O4Zi^Y#4l<%%dEu@aM_?I^27{66*6wbrQ?d!6#^E&VY)CA|L|e{bMI`uq&iBdLq8w?@C;oLD?y<r*KVdi=Qn}$P(3OT+Ek+yPj&^2IUIT)O=kM@'
        '_kZ}q?+?v*y)&Vc*5~d&d;fFR?YUd8*?e~F)Ye>V;~2E@QK^kAY{Ts9<j^{GxqYH3ek{D(>)joOhE77&Q)6d0U$ZrLyV#g$9e;qn4P&n$9icW0#rwT*UU9r)87PLgB;yfSqMT-XzifjCIMiV?8uIh9'
        'G$7zBXoX~u1_FL*ch~K9Nt>-^vk93?5L9e3JvX&a$W>N`j~xqFDszQ>Q?<4A&5B$l-n^>JRW#Sv9^StB6TbRLz3&s7w?}GfJ`o%cgt4|y)YL@S9i0-UU1&LLP$fdk85jsd`q>2-O9TfxEeG)t<ra8!'
        '5vR>%^CScKaDXr!5+hEGP#UtzF;iO~5Q;QyUT>SGNC?!|)&{3*)kW$WkZ~aoJk(AH590t^H*3`WtvEpUkWU(V^ROF7`#j+GYcN`Y#o$5?40Q<)rgPinEd!3<oOVTtSub8}{rsOEcmOyh^3ER_-1k6B'
        'w<cPGW(d*+15&ojk<28sC7*ab$vqD|@TbEOUKbI$?lx+t&#^nP%R-h5bfFZMHGoBP8x2u=B!W8+Qaw&Z%h`@dgxWdvrM43R;fL)oS!d^_E~TCx>Oo1YMnU^{kSkgHFL>!<n)XF&qVj5n+U@kGi^F(t'
        '@5`V`-9+vpx&NR}m`ifaY{rWgsM{-<o-em(v?WD*Ohq|awP)U4P@P-aYA9$aEodoPz*{EiXXtN0%GJ{f?%Q13IYM)31^q2Pk$hYSxHeb^Fx-_ruo_>0_dg|WTCsLJx0wpGf-G~JrP7<_(woK7FF^ZO'
        'bLX*DZi=<4NwkWTdKuo|#GU7{6~YZlZwJ}hgEz5Pa$Zi2f8+!2i_!{USWvb($#5Xv9)lr<hz1pI5oM`hp5uj(`AkuAgOD}b*e8AN+%x;W{`L50&posM>tC;Y^UXJYj|qBlLN9IqH@)CdNWsQFY5uvd'
        'E}we_dim<oxo0YW_uDt$!~~GOpMIWx8)L|+=N@Q+diEoSy$!iDOb09qnYe@o$b9WGi%?MaC{^zjpsXkUB0E`hoXg@Kfpx}#H`H76v(zx+@?rzU9Z>XGz^r4DKm;R!K;~plJy@a41w~30q9#dlSY%Bs'
        'w8yRYvw%v$$QPK*dX>sZ^^=Q>lkJmx`6%C9TiXm@dnX_8dOY6SZqOc@zGwQ7_J-?)#qqipReZmyrEYvtxSnop4r}QLwV`IDWDU8TtK;6y&O+@ES&fF=Y`~|*q*H_RE)kRzckV_CayU8!Vta5nX2Vc$'
        '1=|)QdlI2)Vi>!$X(qm%Rxp=5mfJEN$}TIdu;XDUk6o!L1O{N?u<igJG6Qvj#mSllHZ#ml*$IW(lZpOzdtFCo{bc8a&AzQ`sv+3bu(e~NT%S7`Uuzi}YH_wZ9PO8HFD;$y+}hX`YJ@T+<xrxjqrA0n'
        'GBncKI^t+|x!N5-w@pBwJbo`wr<yd8wost5*pR2-Xp`Hb0YGc)Y9JKBkYA48h?j=nh}6Cj9agvyJBXv8q(CN)+ly3iOMXF-NHD*RX2~^(MDnRrqRZXwriR@IxM<LC8Q!w6wS8idMjLA@2P4Z<_chdd'
        '8t-fL*L!rgU9Vo=*4QafmD+r8FtSg5!}aQY<Mlz|t!(q*q49&7>$%5kyK{an_*eg+Zg22}a}>Dx0*=ir)~Y+yMX5lNKB?qQR4EtTV`L15r?sl3pevK!WY2f$&Eg%ou=Y2*LFm_U@(FR-BWN<ix*{s>'
        'Hsf$%lS8?0IH#=O`24~#I@29!3l-XPpZqxQ@D|deiw0k7k)<$F+}P@xT--C=)ZXfIcpJ(i1*V!oUrr?DKAIBrsq0v<B-mCeitExofdw+DH3Y9@X1D0d(Mu(GyEQ6qg&EOHsi75e7?Z=-{_L}7o=o0d'
        '^W>RlpM5rZa(H-{z9;1hn`<HC<Vl?QVKM{Q^nuJ76}jC6lU#uZ{!pouZj2A2MP$Kq+uZi#Yk0wKYvz=j#eJ~U`<k680albe^UTyU&&)g<c^3X(Z)IF2H`6z`9B4uHs0wv5m?bbzV2*%>{h;^u+r4+('
        '<-O~U=G$*>zWomG?RPcbb$jz2_~(^Kfc}x2hkCgnOTwW}f(*c6gPcHlCEiA^R4AAxrT~*op;T<q=i!kovoX)2x9D<piNjc$4F7|G?#Xo5NnM@ORa^T8z4KerBYm#QZm+`h$>HHQ<!5#>jXVq#ejUar'
        'uzME?*wq=T40AqgR)Arx5ESxXg;7b%ztV>n`+Pn=4$}7iNaRgX6PP4nj^`$b4)CO9c=9<#BgN@cLV3Tzrq<Z?@$b;jhqvFW$>z8m^?lKo7BlPeSl8+FIgLuukO53#SMl$N4N!mhrNx)T7P2+>F+Rar'
        '*9LgrCLI$|U?8lhRAB@fdVYmj>Do8^vnv>%mn@U^THIL9xEL-YCa?cXjA_2q{|a)=EB)+m2|P*vNN<G|uU~W&nt3LBFK0T^b}5#TlFb(6VvuJyWxkjWWu;!!?DVlvlaI##h2Ht(b&(g?&e~tOeELn`'
        'rhTY2i2)%NTzrA+LBGelP0{k?=P@{e^5YhEYd?rn1$r1MPnFC^FO^oxr3sc5rwJ^26^{H0hah=c1B}JWcyE(vVLI$}Jf7<9-_+)8vRldu>L&++($iXhaG==jE)Mkfw`~$1M9p$5`zs4N;%2&DiJFSr'
        '=3rN`ZSyOn5DEr1^HkzrxsfBKB9Cre*>Xgk%`0*=$LLmiQ~X_&D{yMH&VqPcyn&MKn{z7iHp5@e+TXY#7C)i~yR?=B$$e7jjE*X_Ac7U_Y@|jlXqFRE?Jc7@Acpz5Y*m(g7OZ)l;;9!};DrKsKLS=%'
        '&1F-SsvGa-tEsQESq=H<C-OJf1?z*AE^Do=wzx3A+)yrgj+h%Q7v{79tSq04iFU~iYe<h+L06h<y=WGd>Auh~rNbfk9Da`eekh*PjVCQ3(Qe2affvIe_*Gu&pbmQHU}qQu8Q?>7)Y2C#%ENe?13u#J'
        '<l8=nob5>5k%s&I#!!Avwk`{>A&?<-L>Q?G^e%KU=pB0IigzlxhO>DlE}|&Nc^sLI-ghRaL|DCt+pj6nJ#^sJSJ(}4P23nr#ccFB>L}Zf!u<iJc3m(h#BhoNy+Nre0wvOqo6_j@@EUlk{YY_fyoEli'
        'E7E>s`A07|ecP^#C=0T`6aQ8GzmPBRmf!}^s|P5`hw~wl(5%l(nza_j(hFl5pxqdEb&hT3k=nHp2D6*^$Z%*=5fyl5LklWiSjH$TPO0KjcJ|nPfNC*nvZ|7jhPp~$mCsdCUJ7zNM<ak4;MU6fmdSXB'
        'v=a}>=oGIp{pdOEn>^Kb=c%LDZyOri-XE&+Yq-fsbn(Eh!wy$<wF}bOf$OK}*7rVe{n7aE#&%2%93R?ZE$N?(9^V)L+~ToeTGv=}!c*ViIbPEU&=sxyg<AsXDo6u)Af&0Zm01*m8h3<?VTv>-chHDh'
        'pz7tcKgvVqR2p_Omli~&`~yQp8!uXoUE<X$Rno{eYLvR1l+;u?8(a<6^3oDh0lV~o`5#hl5ec|m@)Z@b?qkMdTxN$`!2R(+z%3!_rK!EqkrMyxXkem#%I9&`mp;2=@%?u#%+=T@T&<PO*Ob)<f|{kN'
        '*2t`)VjwUu)iBxG)Kv$o(>q6FPo4HxS8efjp9y+f#aocWAXVOG5hFRII^<@yq<Af+N}=SLD>4h@byiLmObgsSb?R|1*Q}SwD*pY8waMjWAXnrpeSP;xWOUa%NBKM6Ig0I%uI&Z;<Ta2^gXlXmQ5B2J'
        'S7PYbX|R2iDtbyj&H?HIQ}N|%bCqM1c$?f6c3XJ~JIxWKZR*U^9573m+9>Ulryoj?uX~mM?v=qL-3-g#QNxY{GcEN^O|9OhoprsgU~_ZJ-tA4B_X;zLCU;YvuflqAU`ubkF;KmKr_$5naSVA{YV7w<'
        '4A?8{Dl5F|Ty^tMW!ol!(~YzYZ6E6?b9h{~I+ZzlzN4)VkY@{f$9B+3q1)&1tFqN0ud77`Gpv>z=4t>ZdbHWdGFvTn6P2J5RGQOF0;^A<Wdkc2NN$*rN@1C(K}>UM#d4Nt>fn82WL}F18+TS1@+s+P'
        'Z)@>3*4KHeE4rLrCB^v;gF~yvaPMqsXUu6A?K|lz6fy9EO+wN1L47-r+|+P1r(Dy-{uY;K<X9+lY-IFkD0FnRJ=)Y1ZD*h1mcG80mfo<f7~_?SZQ<U-?FTpAv*}>F^wm_qt@WPP$p+xXds?^EPj)q5'
        'hvA7>`a1k*?t;}i4KEF(l`JsKOx55GYa>~BX@+>Jh2k^>)F=Q~3Rtbgz11bc5W}{>8D6$jR8Z0y@HSR7R5aAr)q31cYnj<7;zYM0PMm-RZyH|A;*H-p86C#NmO>gf;=h)0fuGT%{;u}!P|)u$E-Nec'
        'XCUKEz(5iof2F%y8~Tdxx$U;6ON)z3an9UBzec|Xc)-28R)&L%MTf4phlh}*>d|QdHlCh|i5^U@`g)hMp@DvFO9*dS3T<g=Wc&Y>>^#BR+6U<L#XZV6^P{3;m`f@DKhU<JC7!hwjRNpj$8T8u0e%9k'
        'aVPh_wd>ja5@zCM*r;Ti>(CiGN#>LsNCvtw9#Z!(9VyRG;XXg4ze(T8I~?S13}3w+dbhCNC9UqF`yQEikH08g8If!p+8p9;Tr1)Acuyf~bA9Zxw%lHG{HbG$hq)VXyA5jI2{m_IT1{9y;&<+!yNuQ3'
        ';z6kS1gj~KCRW$Iu2X9r;>gX}u*o+L?>rX&GkjpXIHt8(&b9XJ-|<`VQ1wji)<Vv8_AFwx97gj#7>!ECs&XA&Sw&PyT^R;|Yhk?n)`{B|#v|DK*w}h4@$zX14w`~#BDIvCYzc2G14urL?d-V~S{fTe'
        '+%|Kk*N#I=*`$%Rgnt!D^vTFlMVxQwC15cJ()ANE&AkaZ8Gmup)IdXJRpY=EcRCVwH#E4z5um|NZgy>i@BM#iUdLbbcX#_SNkOCBY?s&Dg~?|tDY4s2N^FF|c?-a)BSqv;igg83lb~vYQk5vC@!0u1'
        'r$VEOSyx~~!E$sOEG&#~#LY{oFeeuV;}XiUBQqwW0dyP<Ac+*wA|Wvk>o_#29HObk$)?sX%3Q^T`m%6SrS#Cq-C`^;f{I_;B!7$J{>a*K?pK%YOQ&F0#+zw~`v`i|<L?4a8Q_m3=MJlMBkK4W6?wrC'
        'crtR$b^MWE{~CMVyOy_BxAw71m~~2Iti3bK%WvLw7uGzn=3DC~#U!8jS<RX(ai>b$30Y=4A=ByZ*nFbb7qBZ`Sc8cpV_xZeSo{P#ALeK^rko0!=}4ZByoP%p{Sip4<jJasxEm>QHlC>xbAAaqkFuOC'
        'QqFDMN9c2aUFjSZ<UGITqxZwu1-er_tr2(fjUb6v82{G%15)@>B{1K(t_0>AKmx}uVb^(G$;&sewjrV9<*PyRK7NrkEg^CFYEj}sjU5-SAxm0T10*ffc!JdsP@}$7DSM%W#rD`3%Av*gL5nKHz(plx'
        'hLpq>L@Alt!bK%yhIE7$B<aXIL25h>(y{82CF6!tk$0v^#W+aCR~c6|{=*XS(xqX1eQC(o16(U04fp(iA_*^D3i9>qN<n@TjQ8%pzYi%(KYkOFen}bje>%IGorHlP{B8B1iQ?4*F^vbKiGe7I2X83h'
        'V5*?-0{mGpNJ(2ld;||Zg7I#A1NCgYo9GjG_X+TuX)#pPgG+Yy>&)!@?6#CGZ20xN{=|EiJYm|?<mQPVR8O!$nnw|~xMqBd@uFG9dyG@qvF5N34}Dy~M+Yw22w`KJpX;UCsFKrSdq5h}laCtpdI-on'
        'WX~R}jWYQj&ZyJS{&@`8w#oBVb6xF*^b=qgS-xCa5sd-r$gr1(b8@G>{KOmk-S{)A6UtoL?^5P#9vzhzRW4Chh)#)ysv%iM8eO&x9*eyen&b?Ko5VhG7>`JWD`kgmiCKy6q-7^zVN?FSL3;<}d#by|'
        'tfkr$ktO|(qp9(}C)r6JbyATG<IxkT_|4;3amdlNr^Y&<RhivBxdD9!YAvI)<5FIt1?Qi=W}s!%lD$aLUa~~t+0J{^l1dh0o<(FhYX$`z$rD+WbyvV8=@qU?Z*WU`hkMdTJdr-*h4d94yp*ygOPVt|'
        'v97-rPh$n9P;{zXW6o+kqc8s=U*j2QsXW!Kg*_~P)6((@Zz^Xs',
    'monob':
        'c-qXpXJ8x0l>j`m3+$q?fB*;(AnKy9fDM%Z8(3A?)kvyXY!XR{DikGIE|L}5mTkGlj^mo%96OFdTejs~;y8(u%jHs>IPv+EToUJ;oYQ={#CCFt34U*87a%~9igVxh<D)dd?Cg~H-psst@6DS5!U!QP'
        'e8^DYx{l5+1<U^pp%2YM>hQXO{>>f7dyc{Li}37Nw|Q&Zg}+{S3!Yzx=ZgN#HG$&d|9u!Cd_O#oP8=9J{Mx&kqX_Yk#uiN+Kk6tOE;Jxi@&S1N$lk+K2gYmI>kv{U5z5z0jm;m1^g^g_6228vvsdl)'
        'Sbo)kkhK({laEgC8Jn~Y{bUQ&56>tv4GE|b{}!Gh4Y{We96eEZMZ-mS{tH6#kIx>O7;DdWpGU~th!FGB17jx+tETiZcz=Sxe{k%;p2*JiQ2xPh!uzWaADTb9G>wALeg}Df_{g5a=f3l>4I$GP;rSIr'
        'Xv6fryyN5NCw3P!zKsglHy{Q5?2Wxwk?&t<Uf=q^iPT|cQ8o&BIm96G56ZFcrhW*8hyORRw1ZisHD&$b36g>j;tS{?x`vcwKES?%ZU-zz^EHTtnq<r{^F<_wI?ge}P^4S@##f*KP9V~hQmpGVLN^iW'
        'r|aI>1|J_q4p)%~1N$!aL&`nm9phy#5=;>Xb!~?ryvLw{&<mkwjnEB2mGwRR9>V~H^{a$lsh(a5&i4{*Qb@ye6@*#oJ00{8B5SnyUV>5jc1f`HLFka;*&(({s9q8Nk#<QR<V&Gcf+IWhuL$w?7_1V!'
        '-D`w(5JC_F5*%IcA&`7^m+4oS6-)nenXz=aut^HrAXrueUiz+C?uVt{XZ1;+^!@kXw@Tka7HtR}#<GGLLhCAF1B824nLpkCKyX7Sl!AMe(6=Id7Q*8aO_0=HAPasnJ~u;XfzTj@W(Z*j?b0_1cSE=n'
        '!VN&Tcb5bD9)#zm@8=){A-pPuc?grzyT>3nq;?yn@EIvjCxj8H{7n#UlY%rJXkJps7Abs9dNx2XNp<{M%8MjAl}YoeU77<8Qk^3bOq;UCO|z61%9^jF9=pU7>=M6mLeN5}m*z*66bSDnW9jz@rC>cv'
        'oq-UAa0-G8p{1?xt(AfY!T^LaDIA2b3j*Oq2P7K50^u}-7fF4oGpT6mRLYgo!ar|nAXNtcc2Q<dRumS39zHSsmN6;H!5y$-BUFQ8=oGHQ*Rda9Kg)j6p?8!xtPYpM>%7NRw6sKX)}lE2C=Ssa|K!j)'
        'Opa2T<1Q)3x5Ra0aeT3FvFWw^*9u-!{``+Whn4PU0<`IXSB>aJ{42ELkC~+_Srsn8mADvSNZ>B)$0gW|4LF3=*p5}$h&4D5$8kN5VJ+^2`ZOpH>5vgQkqh}y1qz`Esz=SJ1$CkUv<YoSLue<gX8X}B'
        'tc{1zJhoyJw&7+hz}j~uI)ko9x4=qyAG#lX2-dkr(c>tIo<Yx|=h45Qe?{L$FQI=!KSsYo|Al^yeuLh`7TkkNaTBh_g}4R>a4invUc4Uf!W+;ZaXD_p4!jYM;%?l4<(R{}aSL9Db$ATR(4TMxR$v}0'
        'aS>hLWk>~UvJ$C5YOx^`vY=9+ZzZZi)zCK`Xd~)E>ro%tfFr0E?LlK`0!^aBXb}AfU5iejt6{mm23?2Vht8r8pgYj}(cS3N=;P><=u_w%`V#sY`ZD?o`e*c297W$iKSw`7KSe)7zlA>fJ>t<x7zI}$'
        '1v-WD(G5ro>wXcs85N)#kpbO`iqUPzj_ySz=uTvX_1=L#h|K6N<VFu70X=}c=wakR5214O5mbgg406wBQ62gW@}p0n0D1(*(#KF3eGWy@=g|`|t`<-OdJ4wQlhFU?Q4@L^CC~-bhW-h)qA#H5P&@h}'
        '>Oo&e>(C3R8%A<J`X<_fzJs=*@1d>eyJ#4FAMHRtMBCBJXaxNL?M4^T73km5F7ztehkl8s&@a$9`VTaNUPpV;YiJt%Cpv)MKy&DK=m<KB{u>=f|AUU9KcH7|2X4h}xE(=P`yENNb+~iH;po1A@&~(<'
        '+~)1W$&e*kHZr=`ac=8ylJSf^rvNfdObFu^r!$F0lBiwicoIfm`)FHL68n>m(Y;kk#xFPpXH}B*J0_oE^#;_|p47EFMn~Hg7=3%&f`@HSGVNPVIFcFxBJE?7N!h@OCmDu;YLd=9rB0IiWWE8nl{z3Q'
        'v^}ZAI(R1}(ZKMYktd5WLmQO&lWb+u&^}DsOBT1cOBpPVNk{U9fuzj4{mC+%*WNkNndCZ$ok`X+vT4UKWVW0eb|eP|ASnU4ll3H4KQiK25OV`WWsoF2Ig+*HeJ#oP!oaWtsBv!0kyH%~k3x!ryi<`_'
        'gv27FmeG-s5erZ&scD}`qD{j|)J-xw;n~uiw2_#td+b6XnjkqY$kF)7$mG~a5?79lNEnPbCIKIzZKNtG_d5UrnP&`e;@by?lf2NDR0wU*15jkND#=lD10@`j3;cMSgS;f@T14>4XHq`eIgylCIN@cx'
        '<DBChw6#zx_W*?khero2W1B{Xg%Rh7BbnGd4DT$2E)pnJN#37SwpTt0)09$O0gpnP0K-LS8%r|ddy{wq07>!{RY|4aL7>eCv}9=9L25`QMn_1N(GCi&%KxM?AGLS3RX8&PNA1rYNE)#gTnQkw1L~uW'
        '&U3;T=~PN=WFZ}rbXWk$G?dV_!dQpcMBW<3lWr)5EX$~67s~fjgr3R+HK7w)u?WtQ3K+x%{so5VOiqq<R3!`jkk#Qx7PN096+i@fC|O9JHo;RN?Jq4<R7i>902)j{%SmnfsN>wIBdG<lRV9o3-CKqi'
        'WRo2u?quE`;Y3wZ=kFdI?%pgWTAYxsqv?A80xD|XI=oO+)Skp+ZAon<nQ}0++7=4PM<IM9aWV7->lqkcAmjsl+s;7`L$ieyP63Lg;}-EfDFQQ@q>KP2>j3_Bkeb_BYjoiPLOKEH)t*GnPhyN|ZyEf+'
        '(wNRI!^t9{&C!|6hvAnez>sTmj6Q2JVPL2_)YjHUD4>UTcx*whs7&5kX>kF$iUCJMWmVGXU%=$s1oS4~CH@7Le4G6XGV*QlFUZMvsegeZ-&X$uPrhyb1qJ!G`xlhtyV5VD>7V3AfzpDbI*E6Y*;1AC'
        'XT2=WyqptXR%N~PW?mi<Upo9KSx~tqo`BTTBB}(>Z2X*np9A1>0e<9L0Q|_e8}K9F9>9-$djUW4?F0PCcNySEzRLkW@?8P=k?(51qmd5S8b35^8g&5E!=vrAOJNdLlQCQCPu5f>YhXUs!Bkl1Sfe+E'
        'v3h|p_RHq55bOi#E?&szI?0Gj)>SOXv7vJqm?FV4m_?qo@`U`3Foiq}wTXE;FKrX1?W(YlbX0tvibx&JLj6Jr8wjoupa&qZI{YwM#_Fq*QGd0uu_{^r_p-vko`CEz=pt0?aa23j5taa?-Ei*QI$<5~'
        'kYQN(fa}7FRFAPi4-}3A?<!6jA)5@?sfT7;(4e-Yy1jDGxoW}TXgmjXHsoe=REzZ`IiW3`+mRe4JS8zW{FKZgcUYd1dFAGjHo|FDz_bNgLg*Sza_uXp>nP!N;;JNTADx6j35zPcmbH&rAU;Ys-O4g!'
        '02=Urp$qz0fEK#Qilu6&tw4RNG$M#Rl>;UMogs$-C%>dtsF48SAwaP3DRI)}wqPJMrfK1TRJm88h0q9OYRbGys_6SJVI66d^kQ>{gajFp(n+*sxZ2SO3p#;bN^}soq^?ME9(dZ2ExU-FxY}r!dP^Wf'
        'z9kEi_H=iR5&>r=%IPjn0RN~aRP0I`+lL1%u%<d1N2(WUu^#4aYtGwEmVunNZL5~OT#0snGG2MP20Q%8hRSmQ8yRDO)S6kLL#vauP@<EfOva~Ir2H5NXl)|uWPl1VeX3#RiS>8+7gVs;q>KE6Lweo+'
        'SEHEVMEF>v0IVu&yf{ZBIM)FKj#s9svL2oqDxHEv7YUmT2{r%;4C1s0X#{4tt~wckS-x?N^lqpQ>vhQ}#C!b77<}~-Ds}?79bK^Srm5BECj&a!3(<c6lL&P|WB?+VL<ap&Vw$oEA~a<)$+He3TSy)f'
        '*-G+|$TpIPM27rN0WWNa*f7K}jg9!9!eZKXh>2-CNIpzrJ4rqo+ePxx*cBunjqN6Fc0y#7v`Hdkq)ieTCvB3*1j(}=B9kN!iR>YHNMtX`Ln2cYt`3MzQ@BWMhQdW+`zTx_wx7a9VzU%35<5WQBC&%M'
        'E)qKgG;Yjv;9>fdOh9x_jJ87b2q8LsYJ;bFSZk#`N5v?~bByM}Ql8^bxG7WXmGp_0I3Y$!iL1mY$$mA|BW1WojFJr3icyl`B;;+*)OU(L(d^fWQIh?%7$w=?2PLHpXT&JUaJ?8M8E$~QEt&dmq)#;a'
        'Susko-y}v!_M4%kl;IXJN-~@iqa?$v{wLK`vQ2W9CuI!V2}%>N!I8Ggq+(B!bq}0KFV<BE6u@t80&x=G0c)MeHV-c#zU>)=TI-y0R6!mRnm$>VETZr#OuSqrC2e9hGR<5yXP46?P22Oj7ql<ry`X%7'
        'OMrr}hBR&4^Pupi|B<xkh$*IH!HsVogn51QFnONrSSTaU7ZgZLKp+_}_(;+h6sHlEC2pSBl72z{5}E;KJyXw>ab~$Zzv2R3x-luc9TxJAr{t3y>gYiK*xyO`cK{tAc74W+&{7Zc`qDd0?b4r@dUD=f'
        '%zFDeQ**iZY>`xc2>$h=Ufi&B4Nfc_Pd~HG_!QfY$sR}mwD)7^edu=d0QwZjUQ1Ywjd%z@g5PE^lgB*3e2Q6M-e7Ck2KEe_WWUIMll>w4bM|-aUt}^_p=_({l<XzhPh@Y%-jXAEg?yj<xcnpX$K=n-'
        'zb5~l{KxYDlK+VdaxL6p?pp41+y(9x?ibvf++TSO-@qT|Kf^!8f0_SRMV_KWu|qMXm{(k<xK(kV;uDG|lx}6Ms#A4R^^97n-k{#99#bDse^dQK_0KieXl~LxqIp&GdR}?nNZy{jxxABkx8&WM_p!Xk'
        '^Zt@A%P-7t%s-odcm7NHO9kozV}Vf6U$CQKs$jn0HwEt$GKKkt=0a~_pzx)_pA^2Ky;u9UqOPJ%MOPI4y6A0C|EF{>>AUs+Y_J%7hM=Lv&}|qpOc)Lst}(n`Y%0FD_+!P77e810_2NaN+*oXM8P^-P'
        '7)On>#uLUHjCYwhQ<2GL+F;shI%~Sy^q}b*rXQGoYWj`o-I8F*oh3gid9CD6B}-<td9V41`APHh=5Lu_G5^B+runZH&T_5g=F+m#J4)ZS?y!Ew`jqv{)_=8av5neh?OuDpezW~?`!5~kj=19kju#y-'
        'Iey}J!||3AIW<m`bJRKOJmLJL^S_;cbH!ZKuA{EguG?G}Trav_a{WZuA$(Z)wp-_JcR%WW)l=!Y)pOqSj<>^m)cZwWo^ONi3uTJ3K-qlRkIMI#f2ZQZ6<?|Nb)~oRK;;YmVt=pyS5;f8CaP|!`uFP2'
        '>fO~>S3gkwY)xU!WX&x#pRf5=%@1nctX0;Q)$Xo6QF~|YM`}M``&ym8&R!R%|LzI!f%(AqgO=dd;I80R!EXfrCsYus4jm4CJhT}0heP3u5jGNytdDGtd_6iEy{o>p{=Z{KW6#E3jxEKT<J0k5;*ZAv'
        'E&e|Z#SIM&vkgx)sv9dCdm3jOKi&95<AuhrG=8h`<)-|mP}5-3!KV9~E;RjnGuPbN{GsOOntwzsuiJt1r(k}th(k(Lm#9_(OJZ;jv466NnL;ea>=0sEyjun_+>elg=j4!|)yg?zWl-zXdazUH)NaS0'
        'Ox=O~sUPaGpSif`J-{?9o?{vig9NB63~lhJ5cw13d02*^0U2VjjG2ap>U-tTB#z-egp>-%#%r}&PFYeJ)CF~dPvCVypV#Z-I9|B$vFA>geYLFR1AcWO%ND9hLkkPo_+njuQBi*_T3QlYW1oT9PVC7%'
        '-ouQe)zW8(g?yFtshsrZGU?-M<ey~vveF;Uq|ee_O~8JsjA;ez4akP#iKqp0fPE1xsog+w8Rlfukcnm32}%iGo~DGc7>XDSPLEcrP+CM<@SH(k91I!+mp2@WuB1%4I%qMr?r!MVw30+Bzq6=hTfC|{'
        'm_@7%%)iONye|jGFJ#j9OSov@BLTP+ARTH+G!noS3_Atu5+_q|Q%b-J?WTAjnM}T0#WQkwOb*ECinN7Lsz59Lsg+hh$Y~IOgOK116I8T<=63v<&)sv+=TdK+an#I*n2Y<rdhq4hr=P}Jd<7Y;z0kfJ'
        '+Sej8z!*zJ6j)9MD}&@RMh=6OU2Y!l=CDLc!D+RaP5L4zSLo!GWYh)&#Rfgc8*B`GaRM6*M8YAjAZXK(-k;B$?2MKt-0^+u=O*jovB2cMXiH0UA9Hc<w#IErMqbxj-Eu_`KOU~G3NOCX5Dc~ewR&Ln'
        'DP>+qcGQrlhbaUjTYeg#W970_WEPEqeAP_ALt`A!wgvTJRB9<P78T~_sT9bL?Yy$MQttA4!`e_J0$>&!1c1lI8MM&#09+8@#i4c6vDoywuIc!xXfRk`9}GrM#iv!_u{PY?HWr5OU^E&`eU*H|GwD+b'
        '86CHI(!7{LtEEpfyXX#o4~$!aNiDiNp;BUAUXC%(^mHc;1H*|RVr86+<xV3`F5~2<5QbTckHGxJAf-$Ie#{tR7{F96=f@DwxA1+IL}=AgWP|@Q#YPfZfTtGK=!!fpU76mgQraqwVX2>@mnW3K(+(EC'
        '-D9#ggv|pxRuU~X)uAkHu2|pjYQmUjFt-*S+_EYKEv&(76~e2~Yl_e-lYSwSK0)copl<ju!kAUVboM3OS!0x8C{q>3s6m&nfjlawJUu>(0TIB!M{v=SA=&-!8xJ%#9@w~ZXC#q`>|`#+_I9TJyK^db'
        'xFv$M;TF=GN@}eDSy40*f++w5mSHpn6lHcplXPydyA_yaV{9MsM6sC3@PiWhPOVl+*sfLxuMPp3uHCJzxo~XXjyDY9_zGaYH3T%FxKmo`q_HLPk^dh-2_v2Cl;+bOs!8|>Pm>XzmdnaGEO9c(rKUWL'
        'CrnxEG^GCx<7ZM|$EMU9xPiHN@cDhO93-QH)=ep3lxE!wS}lDB&|WQldX4m{ob=~1>Ek)+7c%J+Yt%EzY|To4IFmk0@)Ozs7bpVSn916ep$&(4j-OaTBBdhD?IE|BtXt%d%+_o&tysgds8%N}U!9vI'
        '`Yo?o1d;)OuoxgwqVk0I(q58dnJgwFjVqB-O9cq?a>LpI{EgJpxGwd5=Hk(>9Zh|o)VLmItO+=rfSMB^r?4E$5Y~hUZ<<=ctobyvw%e?w8FnpTLGgFkbr?n|Sz>VQr7Zi}zpmujkznd8<lW%xmmmrH'
        'g~CYt%atRwtW2NEq!$vLGU*4Homu%WWYQ<-OvH3WRnxIgcoR%Q7R#m>Oeo698EN*d81v#k0si%#eDUPT7nzHxS8>^*7q_OqoSxl%P$$_1hgFaWcWMrj$^2G<_^47$$uODY8YRQ?F`f!L20i50Y14ms'
        'O1n72fqFC;1lpoD7#4cl+o4_Z@#2e2-q3OQ8(RDmX&pbg18}7{QQG*HX#=>WWnDEHK_J&+iPZq(L2J(NFo6Pwtu|=be$PGlllR;+hyOA+mr~3@OSDGXQbmrexiUT7Yb(>Ia?+p6q>tyMU&y3StWi%|'
        '1{KpE&ZN(#F<&a9n43{3Q76sbO9*h8`I|+A74ui3$!9WiH%*=8$(w=e3mLffOK{ni-l1?6pvpuU!XO1><}}Pax;UaSS$fiG)C!OrPysHGi_;AjcRIUZ9O^lof9QQDn<C-nlkZbqJsoLjjxg-v;`CL7'
        'BG3YJBc)VGqWGJlbOU1~1}$q)Ric8&unhOCIr=q7qb<rF{kkBl6Iempb8_3QH+}MRx8AiCrobz>BK67C8Qh-w5|suDN&V1nM4E>p##ceRpdKMPvL{MK-U;0>3V1_y(wH2{wOX0dL|bwit~!Y$Ai>{9'
        'M%yeYOL3_eM;m^V_PSJOCVex|j-~?)+35#>w(0y$>2z3mRp>m{A>{(b7qBiFt|V~kAx{9{%p)3`N~z#wFpCu!QO)oYpz~0k!5{+7hodk`q6Qw=?sfb3pS<fX9Kk}<d=u_?chmf)zs`}`fhLTLa)|0g'
        'Wr2nTnFuOosUmb5Q~HBIpROJFLNRoJ$k2m2q9_n%8)XHSEdG&CY})+EW4wx+nwn4+Ku>%F$AK9ITW-28lzKnj+xg|$)ORSqhgJ)z_TWx9H7rmG_lS)Fa_PpjNUJT@%Bg@6)KxQNhzTr6k=peS{42}J'
        'k38@%3@3vwdD1boUBKHHy-c5V(>8bNA;M)z3$%w?a`?f@^yw^aT}XREOy41mlJ!eH6jC#hND4SPP#X8JlxG6vW5D2$Y>cdUO)_!1mK1AEPC_72FsASd8Tg5K^iH!s@H#+#M8qPtxBdK;wUtb*2s=<s'
        'Me$)48ydF<mtp=w2DY>gNLG?UST*yIh0LAhbyAMA=4?SeM#cJkOMykfp*)<&N%Iyuj;LM$l1~!X#HAAZXRf(shJ;`!6ojBUu@6`5J8@zr^`m_!4n~8xIW3P%tC>j8&RjaLNY7p^v(u+?(x1zukFSwG'
        '&0k4+c~<(~ocs@G(nY?@BIDAlp!>fGl7A^k8OIVjC6*zV(`3}h<uX0cOU{BqWdeoD$`S5&mdYArOg8uOupUuusD%O5$qAzZ-<XvNt;{o$(A%saDGN5iQbJ4z-XgC8hOsd!QQa5~@|5y|%g5`qIzoCK'
        'kx<xTV~^#UnQd|FbeG|pnSpvw`<E^8V02$Fdcjh5V{I#Lo;X$(xTY$W`pU#Hp_K`x{(=Ww(Ud0|d@J=O%Q6MNkfA_&w78c3%Cx~~v7$<x>`od1Rh1gExCA4P>9L5&LyB@a#U`aNnG|1EiULy74?H{&'
        'lQZ?|NeD=W<eW@CrNm@RGMEfXwSwU|5Z_b`9hMdmguk1$jb<gVRi(2cr81opU9J!TzcQx~lFCS{?WIKsev!)+LCXbt)mWj(Dh;am<qPt=L643}#Xtrlr9?x$-EPCk>$X+eD@{ZIBSxBn{5+VjR&3S4'
        'gf(U+Y_TyI&N0{IGtr#+`)pT#f0w(agpp&@BX{2UNa_taQ&J;$dc95v-1H7SxntT|t{>R{)!84-ZqZki?yIT5lNB|!<*A1&YG9=FN-K^A#x9WtU`YURV2TX(w1hA5XoIdGk1Wbw;CQCAu1t6w5f9Vm'
        'n?G$J+TVub$HUFd;p5E3`aK;Td+I^YIGYFt6VP5?R(nM6!yxx#prQ;k0U5E45FsF~f2NysJ3$JdOM^kQAc3}-X|wO-+3BmUnm&7Fq@f{lC3Eri!((HIAH&6w+FG*Up$_2c4wwrD;05)GupT3p*g<7d'
        'uaU;+yl$bWHZgt1VuWm^#ez{F^VwI&1G;jbOUO|-U_$doHkX+`FvYT<XvAi^$Y<!Pw?ffaAP|e5e>5`QhU0DH5%^Ahqiw<rx>qcS<H2}5nEFOACiO!V&?O(F_h6z{i5XeOT1)hEsW-Tc$<}Dlf>w_5'
        'wMM5z8?irlDkClT$gei+Z(QGW=Pjpq><c$Gh4wKQBV%nF4j5D4#;(*)@m=v?uu+oUt0<4%oWt8!rl;4?URXn`=o-2?XAO-3N3sL8E2t$-Cdbgdr(sM1ZBGFj>=?|FW>L<}SmJD@=8|H)l9$U+1+K_g'
        ';v``+<n{UBDU_q;>5Gj<arohyjfa}9X|Ip8lzYefcV4}>bE^L8cx_G8C+r#A)iA3HjkVXsW3}$6sziUVXV;;?j;4xGu-xT`=M$S-M~S{ip{7_4<zT-ueL90>8O5?eveL1k94noiV?dBSO_W=Py~Ik#'
        'ak4QOf0SWlTj^FSm1U({t(a(~Ye4Z*m#)&KU&TuI-iVks*!?p#*p+OZSeu~x)@57n5(NjhU7os<32!xOrZvQB7-JQ5r^1=A5j_C!hN(#uq_i#|ZcfN0`x8-#e*b0s?w6UFxw*yrvT7(GJVlN%3@xA?'
        ')pyz5RI^cFN$1V7hbxIaoNBv5n$2o|f8&j$<{NLshMC{a&HZ*J^;>|P)=wednKKTmVH}WlONcE)f#n?T;i2(vvNUjV*=d--tc;z=!U<k;F^<4df=cwxGA-F>D9xZH^@EV<LW*aewW)GL!$ddfoKg{K'
        'k4RS937wKvB_m}MB~w)9#xu$sv7EpJ(_(E}nIj@<mOAI(f7Pi_pe}ssgzDHHMz#3oP&^)Dl#B1|IhG@vjjkd4jjkd4jjkd4jjkd4jjkd4jjkd4jppdw>!C*o9b9yEfer!HZbGzs5cy#oI-vyvIh=Nb'
        'URyvkT;#$oiRZxli1L?EhUYm+`Np&HPM@8hx#m<5{!Rs}%1VmOrq);ERi=6qJ~qK<7T+TBGWl-WZE@<$w4jY=p#4n-+I=}#d?Ayb*3i>?cN#JyIJ~SfEh~SpESf}(l@01ZQUJ{i6yzUYc;6vqflOAQ'
        '+<)B#P%qrVpvg4o#y?*4l6v!@-i=VNjo6*c1sv4?8K_@W{nFFThHP4sNmTu4?FL%=ax(%e?tih{d#0;FoaWiY{zg{GVmVVaHE^yTI2gmRpzWp@^I&P|pc$u@W1zbs>t>5(vo%F%Kw+XiJe$K6Ku>2H'
        '0ahdOCInp`4-4UHnxhdJi%dn7HR#x&Q3NqcOa;;&9bfvb=WpAoDwMH>s$Dlf|E=4mR9cy=P&JK@<H=|B9+k?Ye>U}z)J@;g`P6E!{#($t5!!C0tFe%9K-27MJphZZsYq16vm4g_{*@c%@`_lQHt*1x'
        'S3t!6{-P~jSQxi0rfO1uCK%J&DaMC#=F-aa^qdjXpUb3=OBCvdbS1UT`V-|GrkXX%a2iB--!cnTB4v?Qq*E9>f!ScEp&xrvzrc^AF5<eQ`0cr)DfJv_kJd}!n9qT4WqMi`5YsPY(kCP>Bo3on&C~*?'
        'bE6xcHe!y)lHLV!CPU;*kPHydVSWmLrK?+OuM!ifTdt5a2bjcbW(9d7CgoR%Y;GiBv6wM(*vxK=yVyYN#cGf%Pzf$kNs=`zfx&PHmOoyIh)S^#=BQd67T3i8-ZFM@^z4{F#Ga5Ho0vIzHNVXoO`I;T'
        '4XSqc4(#@AcG)-X93M&DIu&l*8>wooc6+J_6)3i>7N~F~rNW@J)3-8xo3wMaGJQ)<dQm35Z;ku|%;x2E=Iu=Sh_nM12Ts@q)GtFp^n|4Gd9gxikhD29dB8me%;WA6@qJAet(6L_1i=$=a&BUo<XLJ^'
        'i>L<uy%H<bAlgaxigJu<s>*{EL66&EvsyA8RffwnYj#wS%Q1rfoql6nrNEm<<DHw_YxSV5yil^1uG*J<8JZ5|^noFhK1^xNA}gfV1Ffr21ht~iCR7Gs8I@F1?oR5&om)buBS--ZNpVDlaUSLrn43{!'
        'LMdWYYV9r1Fg%aOmHBDvhBMTKVw{3M{hrE=Bz*NzjG7vvt@W*;KuvYI&*OGE$Oei|Tad3&0iCOGRbdXDsX!=D`Oqkm8w8@vjxG=!Sg9_Zk6otvlWm)~uWz)Ll-Q>FTk6{7^7fk6O|Mu>%+{H~)~XJk'
        '>%8uO)oikTq{QA}u{%^(ba!8|-UaG!=hnK4in@_?AJ_{|_RejA^6~)QwBG6SIaAO3oO^4^e6>U`0?KNE#}y$5+W(A_Wk97!8*fBiTT&`oLA0V~94<{g=Zg2#h9_p?(j(ER*I{HS(K+;vJT(s@8!Ey@'
        '(&mznTHbky8lve;A^;$cuZZ^*Tzyhj*dH4lpSZ3z9Il0+iiakdiw~X(#gB~LJ9=a`6uBc3iid9q$6<nWQ!j;DWW9`+LhA}I1&i5KtS!jXs1(FJkkO68q8@4#ylHr#r=l=HaCqHJJU+8->Lhy&+fYq3'
        '%$hhvPm&$4b8Tbc{W~jbqQP5(^);0{_meSAp`v`{dWmoCN2{f8Wya{L(@i}TYEezvL!s;+_fTm4zj-LMUh1JxgQ|;)Jg%bEJQUU>l91MSzDY#tP)YCh)hITFRUmh-Zxl71Htm7Um(Xw7KVc=cwh(G%'
        '(u*?b{gjFfT1UBddR!N(RvXvSfDnf)d+E4N4;WbDFEg$S^7Awx<x1n4%y>}^H2UcN61QSp|8-zud@$BuC_8y|L7zH3tdES|J9Z=<I`!b9cQO>8r6Zb-ZGuZ^>0QRn{0cDfqn^Zu5>qj;X@S&)dyJUf'
        'h!_mozx=dh>)A*3v1NE;sL$oZsLbp1yZi>d2G#-Oz>drguhfY_kmh`RIO+=;qXu5mTYX|@Q%;2a-G`b(yP9h|^OV@>iGO&i>vqqFrxKBH^P%o&dwaCLtxXo6?rfWk)*87;ZC_${#TCJp-Q`0YZ*Sdr'
        'pmASEtiGe8KGp&JJOI5j1-+w3Cger$dq%5bmW3C$lGuNDOG*XLOWmNNf(V-tT*_9@Mte(@E40|nB?bf0NlLtCufb$68H**8pdRbhxxE$?yG;Og91Zd~r|*8$Jv`hU?%-M3l}8!A<MsUg#i^vv@AsA0'
        ')Tj<!@zE;|HHWW<E}RKBGqvZ>r=qdoy=33}-e4@f$1n_7m!b-E{WB#hhR6pZ&K@~tLBfPpZAx0{XJAs+Um_2buaR$6DZpmM$Rk)QY!xdEp{2M~a|zbct~A+^CfMhW+QrS|<C~j$6s+ul2Tu0&UCk(Z'
        'w6&p7ZEY~9nj0G#JJJ-nzG}<Xty>nqHxq4~jRpIHvHDP7sGi{61$Y-xIn_md5{NIRj0Mh&U{(Smz*RGSm*tb-w3k|p#rmRxd|=KXVJcQIXIM0x%RGlQL`86MRTptd=<1w`r9KxA`=at|^RE8qpVWt='
        '^{U83`<eEMNMx*a(pw+1nAdH^<2tO1HMbC6LgA!5=5~owi*otO^lg${zA}C58tGed(u*?beQTumuTjr{q_d0kd^?jqlG(!|x_K?ks2a2((S_tJS^7>R9<g$s__rv@Z8wuhp-6Lk$x2H#_G*85nMWWF'
        'Nd|pkKFBa$>{X@p_NZ_P;e!D}c0Rpvjx+Q>5bx}ecTLsTPeC6<Q^|u{^RHFZ37!Cmi>W`o8jeIGpwS0I&<p2U$4F;P_>RTOTJ%o3xz5x=U9qNSvKH0>S|+-qT9v4fVc>I!BmNedoq%O?4{@{5IfZ3&'
        'PmoGp20DPrsQ%`C_l@>{?87GO%P-@7b7Skb9kdvC&!s*nQm%(;Qf83m&q}hq9wZ$enxs23@W6@>k|^&`U^!v9cm{?qGe)%5R=R;X%8MJAmV|pb3(Ge2(tK!TwvmLP)IxkYEoG%;WXn_M@j8{6EzfY2'
        'Bf?>NnudwJL|}8K=KT-(YZ+~KWXr_FmPohu>iG!`T~$J%^V2nD&TZAfxv~ADM}jrOi@zA!gA=jfXfPJ7o34wB7Lp!G>$zVV+gs6U>05Hr4`<T1=cE^9()&re<cX6<IX&$`hD~p^XXLT0Epa{43p#gt'
        'OFS(al6`S;51{uXtLkeU96K4VstGd}&+iR2&hALvhqni#^`X=wh~A4q+haKNHi2vDU&u52b%5(b)GJ^MzJSgn#RA63^T}`}@o9h@)fDoNNs#Z$_)=6us#5eJ61_?qdRcPm*6!8)vP6dxfV}66k6_Pd'
        '=Wxeds(UWehBnj2Aahjou3VA6jkLW=`j(vZWmx;x$Unf0E~isY@iB>0?4z85c)>zFNR8a+y6$8i4Co4A6AE52L6#5NGYQg1vfaQV8tBdqw_B}b=xnnPuND<`ZJd!xt(6s4A&mwjjax(Y(B)MK_=_5='
        '$tr|hlHD8x4xFLj3Wprr?DhM-5K?bY(tceXl$1~AjL%7w8mDjZltl0>54#L)3>g{>r)jp-gMUbA`Iyx2pO-v@d+<L~e^*b!wcPJS52fawCRX$f(Ez(4<{ojPQm|oe4!*y(K83G2vG@F3tPbBXx0sqd'
        'Dz(OR(jIzD>QS+^O#od3wM5n>s&hSd((bekm-X5aO>u%@)5+oMZ~eq)?>Gw*M(XIRsdrMZzy3ODdDBuMX#rY(e0e7c(zj8scQ4G8w<sjQg_s)Z8&j6>po|w4_3V|2awK%5iYjq=IFDGloy3+)5vMD_'
        'jhiN(#sR_hvGD=??A+py?H)4rX}#2{m6WVq^|XDdy-fOMrbkQ%c(c=YkQ-|tornCl1ALJFJL=y9#9Ha!lg7b7EOrLs;KLAW%%yfaMCs}DX>~G~xY2NwZcz~bp3I;NPtF21cisv3Ji2M(SM$w3nETt{'
        '{HA9BtMP#&q_rAotsGVjC))Om3Pc)|mgb5%Dt%MKZ$qzwm$S4vOTtWclX}Tpai_g?`Q=EW5MDZwQz!x+=$1B5Kp=}`*$gCBxcpr+&9VWnC!~}GeSx-vCB~{rV{t9x9ViRbl$F)=H>Y;t2QBt^YOnOQ'
        '%#&+j$?SQWr7T$lTSw(DVuo$VaAixvNMXK|Uymg6#AR2|2^p4s3CF%Vi(z}GLQO0AHHC%Fi)XW~dP~2j>BV9?^!5&X7kf<XZT1-H?N!Qdm8?i)?-cOMq^I{z`(O@gsC{7f(^?Rs(|DHxUhEi|+YMxN'
        'P)8*B81bBJk^=!8;_{7g+Tyk{%Sa+09<8X<t<`y)WM)b{K_Y^X=|<6~`>iH_AXHr)I!VOnroqwJ9_qD(n*$L-7REahA$0m&<Mv<%OG5^mVafj3we)9@0&7-!EVX8NEVZreu_UqFOU*9+eb-*QkAy%p'
        '8i1g@a?k0#$B*wlz30jU(a_DIDE**P=$|F&^!XLia&G#vw49s1B`3Wolis&R{$=U+&rEq%`ljssbgg?nODZO|!(RaZ>jR!(2kGu;qDZ5Jsp>PAuvyMZDry%X&PZuDq*lodi6dJfYdR~nu5?y%IuLS{'
        'Im@h;70ycGWoIRW=&Tg2)f=Le?nc@LKEBx6CtNeLK3qOC=)Gp9JL--;TH*@F4~66S^Jd$@(8hBU$4cY#k)B&8j@g61WBC8civ`|}1<t7ye<@g|nIS`iVTlF;XbfR$tB!zfbr<n8QeZc%GsLcBq^mzD'
        '3o`i;5NBAqlATh4Dw$?c8lC}c$2oOc39Za%7JonYNWw{s(M=8Y(Yl)QNJYeHx0aesWOEP(WEn2YTj`P0%w$_fsW}OB51)|F<oeb{)7H}SZT<ai-hi3q7<0ha*8hsF#AIcrWc^LPfSKV~bHHS_TFqvg'
        '?b$<CONmXjr3-UiTT0x8h3=9qT@UZG308AkpZGlDvSZHf5^Slz+JwLKlNhy<_Apw?F`a1o8EvkWR4z|5O(N5aV}ZK8G_iElQ1+Q)ZOY99qsE{|sMM@?8k~fodIc>VHEDh-jTo=bXwc<M*50cN`r_fi'
        's`0^ie}Qa|WK25GT-+0C2<>jUclXi8$e9Omah8>oLETH+m;%W%Hv5cLCgD;CxHv_T<1(-keAap`y3kO3^g1M2$Do-ak2{0UvbC4sqs>L9`=qR(KelOnVldWMFfC#8D0@T3+#3(2{)ja>*sPN@H?e05'
        'nH4>g9+jdwjCvtuVM67)6?VYvJeTy0&f_7N$iq=#rCye+l;JyMxUi2{t_O%2`xoi1dGKT~jmqSr7Z;0$zR=yF5HJ^LoAFRww&$$NX5zaAWA1eJ`Yb9SmV_<ya>X(&X1L5MZ4e}QwPRPS`dhYKaWYgJ'
        '2r=IMk(Sx9P<0^O7)?DvxC(`fa@=oAoc=gkEq$vbshMH@_0aWKOy7aOMAzR|;7&$Zu`1CA#a$agbYMDyfDPlrSvv{Dvx38EM?%7&+{;<BU7c3s1;KT7m#Ex)BO?hNM)p#3iBYd4F8Gxhw<zk+lk3rw'
        'HgV^;^a$86e&m{(3V&6dOSq+N-Sl|%&cn>L*zc(>tFYVN*VB7oMmf^saJfM5kryeqwD)b^(q*<gOG`{_k#eMafSe?w6rmJ+DQ68`nZ8w$U|K<MBNS{x-x2+yB3XL_0nx+h$mQLlS~LDlZG4)z!PQD$'
        '>Kc_>^gVl2<rEtcw-uUDqa{$(5LnBl>b>+pdXwS1)Tzp}b?onS2d^w`uG}CwRyFZMU6<>e(#+1o%D&hl^~DAl{bke>FPaExFe~~K63gZcT@t7(GdT@8#&c<>Ldaa<cDkKaZqZ7Wwx^LZyJ>IFG$}F>'
        'GDA1Sr#svC#uK5Yo`!v0p{ih_xvtJz9gkPn#2IDlM6_-w)-a@IG<!Rmc7+Z$*9Dr!>#M6`ErG>91FZK*Rv0xspOHCTw(M)6Mrx-Z`dVbHX4-r9k35rfRWOdNdk$2(7Jr`hoY6C10ge)e0SBVcjdFV8'
        'hM3{0jSG$PX=SmfFi)c<N*GZYby%lZRvFW#W>ImR=-qMu{ilBXV~gn%BR#lq?xBa~Qhzep=d#+fP|GoC59Y91#qbKmPvtbNP$)-{QW;Ycd@RUfDi+emt~5$J=y<_p6E_XZnqJQ#+WcdW0RW%t-SPVP'
        'Ap*jo@kW4Qq^Bi)c3jUoVHEru)kiin<!GH~M_NbJ5lm0S6G%O%JFy;S0B^%s0XnUWmEDNQgrHMHg_TG-!BNLKxu|jQyka*%A5##(J;<%4a2xbaHGnP8ITE~raOoL<5uF0INOPKuAIZxa>)rXAo3p4Y'
        'xwau`$21Rc%6PRk{KH;tGbdo#s0p9ET6Js>-j;fdc(viJsYj_-8?B$toge4$x0UH>9bskqmYnpWOnToM`O`W=H}z^;PT!QBpXvxd&e9RYJy${p$4alZhFq^UyH&3vyTwY5Y@ua&wNYV!P$U@0IJGVN'
        'w7J~C6i%F+oIF`oQ5g_D+Dd|@_}By<PCc@JKlyCfS?Z|}ib}RE<JFgeb0`O2LneJ#g5M3J6ISk({%j3@*Prb_p1XdZs(_W{DQ9lDz<5(n+M0@so2<BhkzCJD?)YccL%o;!vo&1SpUt?IKil4I6Lm6R'
        'haA^99p`w^zT|<?;rE5)3I?lW5rE(c`+AdUy&VriY=g<P0b+|6@#fMEM&pLk)Z>H-6e`-g|CPg$(^R<Bqpjf|^JsIw@YL;F75P9G#nwBX`tlvS6$LU`zG4)YV%1F=n^I}h+(Zm)_i5}(rCmcjWZfW#'
        'hN#uhm9X=e$?bxs^m#JTq0Jc0q7wd8-}i3Vr!11OTIKi+skhGmfKjCWtE8a>{^OEGFTt4BPBH#X&OBO~o}MpadQm35FKqz<3aO|~`%;g#hWFyp)`#t>-{415KgCsZc-_Id)N}MaIIWk$@n#NuE7Q|E'
        'WMX<zCcR(U!TK!zDt;8!R15N=JD)a59&ObiqAa_qi6<Fm((Y<X%pt^$EW5RFXfWGvO3oopj#eus&lFRTeX+rjgvDBlk;_r)wR(-k8DAa?wy4w@JGG>Brk$n?%bTUrHo3+hZ4CBVO~qEGgKw>iwzabA'
        'nmmWEPj4*6U#<1|YAi*1ZN9gvuKa7!Qb(=bT&&j>6$AE<;}`H_%rB@#r!G+qpaK%?jGW9jW+Y?QVbI_uRvihxwXHg_uC5pf7Kg(E0l$z4GzVK+g3W<M%u&)@Vz<MGgNzZ$F1*$m(o)eHZOOGp^A^!q'
        'nYKo6J2`yn_K!Y#=h<P#`@<iSx$@d;;;(5?ImAkCIZ;u6ZiZ}QL)Rdd98w|vDbPpQOzkQbdTiH<tf0NngS#r;R;kS_;(TzWxsjaRe(*t-QT8+uqhob-_#{(Dwx!pJCbgHbgWA|$XX>(U@L>TD;20__'
        'O@}fnwvCeYu$)M3(#1eBg^}J@gV~_S&dBXFsej-6+7@M@Ojby4q`^N)y&oU+Z891M0owr7?}O1?j&_Usj)TK8IYOYtNJ?jQFCi&As^Ed7<y0x9SzyUMy;dI4P+X464M38za;;KfB|A^yY9?!c79>fY'
        '&?uZU41$Kh`>oBD4YTXl&o)#xTkn3^S>7B9HJ3Z*<*d*d{zKbDG&<4thj53$a`WfI6>kTcngVZEgwJRBOj8c0#0*Xo3plGpD8k{iMKT2}GCE%nXSlxb(#9LG;)YqJhGo>s1C0HjfK+Xz4Mjx_rK#tM'
        'MH={3K8!gN8h*x*PpcMHUlYN-vNvO(E$<~Z*D7L`EtOu8#I$j?CjDA8$(oSKtp&Z8S6GPkVOekyB>mkd7!AEALp313T+1@@V0BF$tZL_(i>XI~u~-lfFJ6R!(-gV>L1IPgfYnzI{i#KE&|!%@Dp$Z7'
        'BbUuA9~Y&pKkX;vbm)pO@_8JU&PubX$gZ=i6hxL%UUIvFR&ut<GH+#Xi}}S{7R1j`b5l6n)Eu(8-8KlS+`~`fk=e!ojt3eW1F3HW8o%eX+3a?kjTkRCQ;p>!Qjwbi<TA3DlevxSr4hEw`c+7!)r;pr'
        '!u0SnncQ2R|MDXrcwi3y;kMhZTD*^*cqW&#n1LcC<V+R0NUNJLEreNOjYwa5L$(H&_e)DqiBTx>iu<KFvg{d|(S&%XVI$@fvD&(Zla2ejI;UgdrVBVYN3I*MYibE~?2SdnTI&xtK1*R}kWOZlqOL@{'
        '0cKBeA>s5r2sAPo^_*p7#1cR*^ME;3zv6Hd*^n&AqX+RzaVejB5MR{8qGa*o#c72-v!_nQgMoM~xbu<Jf8tL+GQ8(H)!bNhG+G_4i%x#*;J%M(4h%)dMA+ctU8;B0CaQ=fnWfh{ArMTa#m%T(;*dKU'
        'io`SF&}JA1F}Wr}i%+G#g!6Ar{p?>)z5i+afmFBmQ>mS#{$}b4a#7Nb(l-roh{YUBPPNfJSqbBeUrn*N2P@(Xi<@E<oXHI%MrkR*W&5u?*$@oI>Vq%ikEUM1<Fm(4iYV9B)<yA^bN3(KTRU+C5DNo5'
        '0^NUelCyv+m>m>hVxZbb5f+aF%0*a=#TZ#F#ZIHMAWx}425jJ$z0!!>Xv~a?OI*>KJdO|F@kLod+|{%r&~&Jq_?AIXH6GYdc_;>A%JYoD6rJo?zrSJMx`xJe>lz!@ky}h*T-E}F3N&~gD1y61+rLR1'
        'w@1jZP2V0N?b(%N59yqDBMA-p{VSwMpPj;jfovn<4`cPOPvYOF{>;o?`OAZgAAs^AWyp!)aui0LiMC>%A(wmszo55#Ww8)NwyR-f1v$=IS5pzL40{AyxxKtFpLnV&vj`Q=c=2Uh64)$)>2ip-;c#<r'
        'bGS9Ox4nHT))t0`!y9Vi@fs4MU0qQKs_0mveKL<xZ)=DT2Li+KhHYvlZ?Zix7RArSs;XnL>Z(|3ArT6<wuVFWhpj-Nq!{W!i;5(In4SZL?xt7n%`6`Xl@7cX8;D`m;3#$ww-2vCPJsq>qOm_48#Wt{'
        'Cmz!{9E}rk=x=cZ=%sGQK4o5figdQv|EbsTG1B9t=b``Z#;5S>Z1W|YZy<~F4Q6vbbxEaene*L!`?<Np2l1&s>>C={kh-If%)L9I&hN7Au*ifGb%gg(IVp$vZCak+gLHnwf>i7(@^NZ2R3D9GxL-tK'
        '^gJIl-1oH3Smv;o58>?{T_aWAQ$N6`w%=LkG1$F6d+VlwR!_Tiyq7?51HKCX8(?Kd^UoUe1uQW^btje7T1uJUkrljeV43%A7OkbL^T^zM)L2SbM!tr!3^O+KlDwHY{Ybc^AaP0H7}edohpIj9>S}k{'
        'zE^P7OtkF^eAT8lds(H+RngwxJGe=?A=0@OF-z|PsdmzHb$;~70yo)_(5jT=W(cp2QSv@4SElb0r~?Qwb0diFN{&Cm66Ffy_GxlUAFlwRQ7M-zhmcY!->p%pS-Dc)Z%G8Q%P3F3mqH_n(xM`Siu^_X'
        '%5rhDir$`~HInOlER_o!>JTt7#1Ku9jt|h`g3y~QI+N##ojquf;o?6W<@D;N4SRP!wJ)Xm!P!8mvBcJgH^$@ZcCA-?wbS_C)|Zq<Wnfz@^)8kzdi%Srg3(fH3br)Vwg$>njJy@)(8`MTQd;d0X=O4n'
        '3MJE%Miw-;G_pKFR;eIJ0?Kj)H=Tnl#nf6P-a`iK!h68f8HTP7^7Q(mEYx<K2h{Mv&z{<L)6QP}f!3E4CS_o#9`KPbdJ{W8`)uLh_h6=Fa4;hqs=#is#|;IrVtZVSO3n1>LF15^a@+DKCfft#=X;du'
        '(;(p?vimp%ss!i`4BCg(DqcM#UBWbt)M|dTK$Fk%YJNbvxu893p#Pt%N_4E8F8`NmMn)3lcDu!bk-frRQC{Zrx&^1hVzbz+rMZ)g93UZmpu2RU1*M6`;@l2-sA)s5-E6X1O}5St{$ju%+HeuSlie|Q'
        '#cOn?5`&?nIoi<BB9D~UHKYy`%_ZGM7=3T)9efLV0#Gw2jKo$v#-t?&(P@j#n7z`{X+<zt0YMckFAs&v%Y#tM^Gl=n47!`FeB$)gP&)(JjcdZddbEgCJ(NyF7$%;I?p3o|R%xs>!s`Eg_|Be>;y~)V'
        'u)0vFm|B3!D0&h~UTSo6ff*x<N(<AMrvXl-)fn@PBB<O7|1vfQ?8-o(GArO)s=c1-YLB-%b%1=5CusROz~mgXoClLbVnxR6=F^s3x~Hf|jGTyJ6U#X$1I-78Jztv-VwXY=3cDr?FzLnx77)fRPfe{`'
        '@2;)!oCMtQ&9!cKEeVUSQZfK_f*?nDP?FjR%867-FPTMS3K`FUo=W=3T1w0VZdYl!wLIHMpuEKO!<q9G%z47UHai?<i_@8!ks_avzE#fBgvI3o4a~V(jK~77F8vLkrkb@D9TX?CQI>U$YP!qX7_tSW'
        'S?jgvf3!wHm`FvSCnJqgrj-}cfy2STiGp^{=TP>Y{G0PT?Ow0l=J5FJ|B3&cQoiA_T0JCCSbG50O4`5KBdZ~&Yu{4`>adlxW3_|Iw>f_{AAcs@&f=#?v(VZ+Q06V_59>nT6)EH8fvIq;j0m5^4l<MF'
        'e8+L}F$Ji!ZSpjs-b?Nn&0X*h)Sd828M)J!&q;1rF%a3!YBsovokVskcDkv@a@3c#b0x~4ydk$MzR2{0Vj8^n&W*E;!R?J*v{&pNul+xtkNB&?$HJp+O}oN)AiIAip?`i!`^SZjN?4JNHi8t3<QyxX'
        '=Ck^Y<CxtF(c}tPk&K9(HMo4vkwgiZGfumugdCN~cNMtAZdP8}&60c?4F`>)P)dyaTL}_k=ZmNvk}%C40^zY%ik*lnv4egOE#X`61(w`ahRDv)0>T%tQu1be4E+v2j^9l0+CkDtnjd2{n9YtoIeaa)'
        'etitW@8~B4M1K!(oT+DKQ5mu%OdhABw8Ui4fM9?%WFr$D*A`-^C+Y*CH0t&FqQ+t)arh^fJo1rf)W~zN;uwv*WFmidb638g50}pgb7hsBVy}YtmqENdtQYdTHm}P!DwW3k@rDV#M=LL=*j-*wYOFC|'
        'b(OisSXxlNyP`m@_2?(yb(P6jtw&k5I193)t3_{=vV0|jH7W*>L{r3Pvc9)K!H_x06ANTRZz1R>>X;h(*-KK$OW?iJmljKB97)&^z3P(e51LEFQ!$y#8MWkcMzXll5aekv2s8*$a+Pyb=ymmMw{P3y'
        '8g|_Qp=XDEXs>hFb*HoT4*MO?Z#}>DdH55*u<ksed*jmGOex6dEHc9400}peCGdFmN(XCrBfjEH>f;C5&%L`vDr329899`}52QYE2JaFJL8i|v-Hd<9u15ukdx}RmP$?HrY(xzlHU1g#FYo{Kr|%z`'
        'ni@GFeCNKWKKO0-wT3(QKDGBw1C*YJ(hE{)B`IwTN2o2p7Zwd4^Q0hDaN?v?=vw!;Kls#r-+{87OYg@^0IwUhCYp^P8(DyL5CaT3=_8wg-X-^0lcUQ>K0^1#=>{8&V8Ln76&0$Lut2%7TT=d`(TKGB'
        '?elr1&1j>sm<&Lk=je3%!th>2fz0hcbH?wM6)5%&cLqIWOo6<mxw%DNz?OT0hsFl)FRz%dDEm<V?s<>v;b6N$*%f-&={ZVhHL~=6Mn@s8PlT03rXyAg7(C>x2E9~d3K2j@(r%teK1hDL8UXe<{mU+%'
        '1i+|w8Da_{g_r=$2_r#Ig-p*iMk0-zURL1=cE*P)IlXG=?Aaleo~zu}aOkMV`EYQZQrQ-K*yWk8><fQr)BNW9BLjW{=W|PU<L?8UJoU+j6aW&WOjren(wj95+n;lRi%~1yX!#sAJ@gO^j`_v-Jk)d('
        ')bx=|O;8OYJwhCchSHwxXk|^3GyY8vJ%mjM=b3NJ)6sbwF2vu)HvpY%3Ckr?T-G4ffj)Q}PT<0$)B|2B$8gv#o(#c-jQYLS(~F;{^-wNY$PB-ia#|<{IY}`xr;anFOaBEgy;SG8Y)K+@8=-U~{`tAN'
        'IVuy6;(O8iVRrmu(rf`LFw!|L>iWK*Wa0c?M4`4?&X_C(D*s2XEvhK6#fyp>tonN6Bv5J#{w#xl7uH}m^F1d10>TB@jekvIsEDi(OdM7S;tEY8w8RsPjQKh8VfWIFOh4wa8^H=B<?c`C?iX`^4SyD7'
        '>5HURW|-Eh%+yL(C3t@?bCD&rAZCN~b^~3N7-T?YOoCC6pH?AOUlk8J5vJS1lm_BmJj6kikbxtcb7~G|IJp9}hzMvNAMjP9lYZjoo=BcOe?E1?6Um#-pD+8vAKv^U3DAlOT511((+WAr$~);N&Rcl$'
        '<|mS=vkOn&^h6R`5&r<wdHi{hEiNK2_Md|)u>Uw2VZVmdLsWV#Nfa{~>67koWCkUOnSWHCRX|oh{mFRLy>yf*WuAnkMIgT-;3!fn0AjmYhsoYEu?@kjqs~%@I7<PySvmD!Q8MaF<kZ1X;@z+S7gOIS'
        'pEg2$VR-`!tXvB$9T)AGo!!y0;{baNQz;0Q%r)$R9k=)d!FSsY$|F0@?Kq;m;d;gNHg^@5`ZQPN-Zrhc9&fJ*EAX%)TuvY^gE10du0^E~+m~>V+u(qnmST+p_;x8T$7Ij6N1xB&jli%sbSItUkbsPC'
        'N1{C$S3~h&gS1&Gz8#U#Z4i=ga3qmuv$|c@GFzG7C0CkY08sa5UzGmZL)1w9qK!PA8AeaGrSi?;>W0SZZS7m^_HFIMwehCfEp1z@h519Nzty$1)dkwy4-Hu?@V>68sb;8S*kXnEb#YtNIMmw_2y~DD'
        'Jr;wWv9o(Yek?;ZWS78KqAQd!xW;Q%0*d8M1#}T&VF|#5!-511ql);mF)SV;TTi5mFzq52a_LL;=`QktT5b&cBrB}gRUx0jDA{32PlY+1IQ4Pf_#8f2U0$?p*S;OiyY}OgJ<g$>^J8Z{!uqr2)z#&<'
        '-JqBq_S7kUC@(%Txb=VnI&c5hjRoIQ7SC-Snp0fQJSK!R7xEXExH_*VqLggeM&@-?iP{n^81wYDS<ynVd`DN-uMZGMBPC9I8dajoVlA;oYK`J;$jwYR<bzeLnpttMUr*e!4T7FZ^iD&!DIhR&?S&3Q'
        'Y-ZimwX*A&SZ!UsSt$JUEfvjHeB`G5ia<$z-n5}2DAW%J4(==q2g_}h<)zaKmA|z@Ighe#04gOr7aHp93VI!f$+|?ObTv60jmVYS^xovOUsowAwU~*lW?JFbmF>upcJLCyjSCAmeQx=-pwHd3u&{7y'
        'c2~<Td@OTm(5>(|J1g$i>}0G=J#d`f?qn%B$HQX6b>vi#l<x3vAlj0JoVjO)mS4jQde=5X42bzFZrhG#Ii9`w)Kk|!_0-PuN6*9mRaV6j;7Lo28On1{aYPP-83J<z<_E~$j}D$bJ@~%s2d_V~>3#E?'
        'PM?AJrt42{IzxWY3JIWB9))rRz(+t1Lu3Fj<b)o>V^&UXm6yw8RQ{5IGAEPE2DOFcY@X3jXwh0U1)9vMJmm_j2~P~Ws~LR$i0}HQ6vf}J_Ihe+Jl^W(=H~v8F`obf*n~a^*rfnQo_bdy(C1f(G1O$z'
        'F9T&>#>>*b!^25SzZ}9Qd_L8K&*NL?=ii>67f)x_Ga6<G(g2-Qluls}QC++~Pgri~!7jZ|tuE80eu`hHpFc}Bo;8Y_j=g+xWm%S#^?1S_gPfx(j-1h?68MGGPsIwbtN!JaFGCG^45Lw=C3|jwl!J)_'
        'owrHHhh)UpSQMy;T0+d`{HSyxo&_{F;<dP(C+D@enZM%7ycM2`?VqP(=8-F&o<Dzn{^=_KhDr1({1*NYtae?Jb%mvTcaF+OLz0IlM*S8thC!G(yYj_ILY;jrw<k;;e6C9U7T@)$8|VK5SwiTyj2piK'
        'qiLE*Okz70vhc!~2dSRiF-!DOcAPkbV0M!wQBHqqoskiXC~!<U-3gI$%hS0L$tzA0Sn%9Jkz3#;YjcziF&i5Uh?=M1s%8b3!4Mi~EsqGLr3UZ5{x&JL)Zf%yT2^kU+>nV7#5(X6Mo-UE`ly^&s=%V7'
        '0%%dxQQ^4cwnEXS=2iN0Op@nU$Kxj+JGN7yW>}44H{OEJrmp^#!KYIB48IajmQg<ihC}~LsfU*S1`^cIsO`v(s(^z$Ah|1PuuKIESVm9CDiyqPCUY90zBeD3Fgu>dsnh2IL#t%ZzJ!Ea1VQe#AO*Sc'
        'Jj`)z<ZNwaO*L^bAhxMUsJfx1q0H;3a#o4129mXkn*Iu4M(aSc3VSJEmn_G*r!Us_AL5Gd>*&L{zrC#=_g}=R?J1_oY`2*qU`Xq0Z}0DKH{0#z5<9lzyEZhpHgBLGqG=ibhuzX@vD1%~ZTW4V-7F@X'
        '?WB9`^zQoCQ9d#xit_U`YM=&>HWK560dvMmO!`PGXz6BzN6y3^%QvuBvby}wV-3#72ky<YsTTi*39GD{2j2giU(?&(%b7lAKlDy*qDq75o*&sEp#s+>GeUG<(Q9>buA~w)I<o6e?nDXd*w-I0SyGeu'
        'ew9V_;JMd+QT{ate~{JZeIxbr)K6hl*q7cRx8mb<m~7KrOrVTJeNmFARRBo`K(Y?E5l^=l5Zy6#!f0xw{y|aVGi<>;OYe*4IhLOxer=4LW3qNm={2?FQj;dKFN{&3wjx>?E%Q3<<fl7S3RI5ERjav{'
        'WSvw=ADR*!h*un1>D+$(x{g!B1M|(h`ulctHI+w{%s}s^of9Jm1*af5A)H@#W;@=z{Y+QWf%U0B4(!^|yT5yz%eHPq|IF^x<GZGI<L0We{pEi6D60Y-wLqK0fTIui$%hiuC)4kC+GHF(wm{ftD06^?'
        'mvO-TPp|lm67j0KOYW_!yKFJKjd|(ib>(H`UbM1Mc}Q?M?51M9t}q{zCZB5gHk7C@YyUaxB3GiW2tJ-VB1EG;iDW<9eQ2NqR*jm?k@!&EykD?+HL43er|-D+`fi<dXRWP9S9&bpS5>E)8E)$xRoH9|'
        'mfDRKbtCc0kk^*)$otdi`R680W!2NAX5pdQ^0x9?GBWC6WGJYoPClwg_^4hfUOLLj<SaE=s)2v2^VKj>$ey)FOZLx=TB)PO-!ge;>&(p7@xJl%_%~Pd4D{}L_XvB(yGO*k>-I1<=#@BHkM4aYpl2}M'
        'Iwog99Jyz57$QZWy_u_p<>?#5ohuIHtdcR|T6r4h(oEt}9IxPX*evuYP8`Q1I}p*9#e*Qew1`bb)76iINI!Ze=!&J2BlI0MO&sH{lR*vDk&&JKJKCF_arfMWch{WaIvGeQ{%V)&;NZx*26MCj_zY7S'
        'DRZ`z2R*ijHg7Q7%biWyqJo``4V|2vFKe#o+tJ@uT<Wn~ynM0til$g6pdqvc`gh@RWu(p-;5CYHtq_zGEwKt6WGbnz7-)m&ad8DD^o=2oSMuBu;PMLPVWKv{QVEL#%z8OLgA}k5Fbdf|wWvp_sUD@G'
        'PM?-UgIHF1nl2HFQ~yZmk%ZuJ6L++x#&~_OuBO^w;coG?l$whKogliU<w+Zkp4_`$MCTjID9CJ}<DR;wNvnkr%DVoG+-8UUJ@bjgd{6I@MB+$q<Mu#cdn5g9ZCJm)A-=xXYBJeuCX=;y{lUiB^&eb6'
        '+bDenYPQ8b7~5J~yA{5+)og8x9*?%QMN6#KlH=qf+6MAO4sGjT3{TLNe%McL?(0$WO!`<7CfX2CM+W4Q!HO#GfKMSx8?;Osw;Q8)eJJ3rbJx|@R9E>t4x7;+(nPZ+O*}w_U=Cf3>EGWo5*OIaIi4JH'
        'q<)(w2Kn4_qQ2d3N%TakYmF9*v33PH{s1&srpRCM6%BQcTFnP<x#dN((P#$H&*8`LcYzXQS2RYca5=Bx)pkb-ZrQSauA9~R?c3Lr;Hs>2LBNj<b#@I6b#)GHtag*FQg=03I)A@(H{MU})qlq#M|?1U'
        'e@e1gGg;;S51Ii~#nS3dox)$m*QRb*e2IKQy(t58X6YV!yNMA6DOJj-GXx$XJQNlY2KWqKn;zM_#Llevv(B<Ir>m?i^%i`%;9>dhk#s;fbp~4Z($*yj^s+lQE9sy5p>)y7a@|m8l(})q&uZVh^%DDn'
        '#?)g+&+TV!yzMsfGexJMhJ*i54Y1&)PVGB;M67{HxuAyc(;9dbpmq3GHO8&dS?T(mq|V>%zj{9P;_OxPq++NVFKuPKOW*xF_BIxZK9;|~nDL$``zk3dKyx2J!=<S#Uq#O65VtJn0{~<JPib#CddrEP'
        '4W#uA8&<1{O`o4(psN3;w`+-MB8sAS-b0BIQGR}kk+#HA(SS$-8Z~}OOlrz662+jAf)y~OCA4T<nBZ^W!Wb7sV>HICac%tI&S+ek5OwLwg=};o%Z}&Xndt`z3?@3{eYo%5`#y8unRzq4Z!mpqP31XF'
        'yhk2-@{sjhxeZO>F#3_%uCAIlplKa7i6;IUmojeU;f*y9`RRuI$iv=7#j%0rEP`fcI-*g2s2A;5SGz-OccE^agD%x)_Uev*G~Y8b`@`Y=9IAc3Y6R66YT=#zT0)1s9`+pYu!le<sIHllx{9{YsC8ZA'
        '6;HJ+^iV%fEp6~^D-EdCydad7p|fRx^NdZn?ayIY%(yoIuiOu8tg0w0Em?y>;*H;mv-7e+@p7=%S|%!InfSe?&a-L5w)VXZPDWj;+*0B5_?iwPt=WpyYWI{mseZ3u4q#232^zg>s=pud30TTWJq8xr'
        'Qk0;|DaT~3MMS;=U0mDxtn0ybJvKYbEjVj#Fb|tg-M3&B+u7N3H<Lf_-GhAG44OSy*OXI>$nRXs78bGJ=Zq}&KBt_@$|_}}BGH$1Cv3KT2QzW;9jpyi=6MXB-k1BTz^J-z%mUAHUUzrZE#oHaoc--A'
        '%4bmC3#HqpOsXm4E5_RPu><9u88n`w?Zw6!%iAYYrGvofS7OaOSAfy3@mUA!eEzyRKjWyCGCrf$fPU%Xt@@(4%sO+ptm}cxFP6XZW${?o+jtDggeyr0hb>9qFeE>TWHGM|++y%T{AGoVznL;<ybq15'
        'c|?}P(Rmok8Y~RW*RUjh&cjY<u&^_r{lLx_z|I}6adQD?_DAalGqt|}Gv|PrKg7zKR*aYKv2rfd%2?SNI^^?sd>jOGbO2cS8dw?oFF5HQBXwX=jMN9v-bXI%(#A%8K(H}~Y|F?MAR5V2w4>a;qBY1*'
        '3nS<G`vlW=Ug6IDtDRqG`01OSFQpcoybvX6jIPi)jnEJcQ<}WAhjvTwQV%FGq{k7bQPVg@!Iz*EXzh?pAb6<@^dwyb&!EU3p$VkJpp6S>Q1qrzPYUaeM*Iyy3v*1+05w1=Nu!`HtYtBpQ}2!?TXhs6'
        'PUocuBT{lqO1OO|kh_4~Wyp<7|16F;(n0*snqrXkqJ0UZF>raMy)lsvQv_)z`op~Wnj-}oc7bwIq*I_Lg|`X)<>1Y0Sz*0SYoc^X`V~h!fS5}z+vCQiT<;O;mV6rH>Rm9(DQM;MItFSAb*4mHgPfNk'
        'ly^cy<S(Vz(&R8>?5SsYCl(yATwJ%-OG$}M<FCaVI5!5hQHOlLw@Y^MyN&n`Jx2V5o*{ltZxFww4~Rd~4B{{J3)7;}Xhhs>@NZ-d@i*8?+sJ4;7U_YN7fE}}Z2epwfb}UUFO5gj3EDi5OO8LyoLN=',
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
