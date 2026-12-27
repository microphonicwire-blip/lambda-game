# shows a picture on the oled. upload a png, jpg or bmp first
# the chip does all of it: decode, shrink to 128x64, turn into dots
from machine import Pin, I2C
from array import array
from uctypes import addressof
import ssd1306, os, io, gc, math, time, deflate

NAME = None  # like "cat.png", None takes the first one it finds

W, H = 128, 64


# shrinks rows of grey as they come in, so the whole picture never has to fit in ram
class Shrink:
    def __init__(self, w, h):
        k = min(1, W / w, H / h)
        self.w, self.h = w, h
        self.ow, self.oh = max(1, int(w * k)), max(1, int(h * k))
        self.sum = array("i", bytes(8 * self.ow))
        self.out = bytearray(self.ow * self.oh)
        self.y = self.at = 0

    def row(self, grey):
        if self.y >= self.h:
            return
        add(grey, self.sum, self.w, self.ow)
        self.y += 1
        if self.y == self.h or self.y * self.oh // self.h != self.at:
            settle(self.sum, addressof(self.out) + self.at * self.ow, self.ow)
            self.at += 1


@micropython.viper
def add(grey: ptr8, sums: ptr32, w: int, ow: int):
    x = o = e = 0
    while x < w:
        sums[o] += grey[x]
        sums[ow + o] += 1
        e += ow
        if e >= w:
            e -= w
            o += 1
        x += 1


@micropython.viper
def settle(sums: ptr32, out: ptr8, ow: int):
    for i in range(ow):
        n = sums[ow + i]
        out[i] = sums[i] // (n if n else 1)
        sums[i] = 0
        sums[ow + i] = 0


# ---- png


class Chunks(io.IOBase):
    # the IDAT chunks, glued together
    def __init__(self, f, left):
        self.f, self.left = f, left

    def readinto(self, buf):
        while not self.left:
            self.f.read(4)
            self.left = int.from_bytes(self.f.read(4), "big")
            if self.f.read(4) != b"IDAT":
                return 0
        n = self.f.readinto(memoryview(buf)[: min(len(buf), self.left)])
        self.left -= n
        return n


def png(f):
    f.seek(16)
    w, h = int.from_bytes(f.read(4), "big"), int.from_bytes(f.read(4), "big")
    bits, kind, _, _, lace = f.read(5)
    if lace:
        raise ValueError("interlaced png, save it without that")
    f.read(4)
    pal = bytes(768)
    while True:
        n, name = int.from_bytes(f.read(4), "big"), f.read(4)
        if name == b"IDAT":
            break
        if name == b"PLTE":
            pal = f.read(n)
            f.read(4)
        else:
            f.seek(n + 4, 1)
    table = bytearray(256)
    for i in range(len(pal) // 3):
        table[i] = (pal[3 * i] * 77 + pal[3 * i + 1] * 150 + pal[3 * i + 2] * 29) >> 8
    if kind == 0:
        # small greys use the whole range
        top = (1 << min(bits, 8)) - 1
        for i in range(top + 1):
            table[i] = i * 255 // top
    each = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[kind]
    size = (w * bits * each + 7) // 8
    step = max(1, bits * each // 8)
    data = deflate.DeflateIO(Chunks(f, n), deflate.ZLIB)
    now, old, grey = bytearray(size), bytearray(size), bytearray(w)
    how = bytearray(1)
    small = Shrink(w, h)
    for y in range(h):
        data.readinto(how)
        data.readinto(now)
        undo(now, old, size, step | how[0] << 8)
        if kind in (0, 3) and bits <= 8:
            unpack(now, grey, table, w | bits << 16)
        else:
            to_grey(now, grey, w, each | (bits // 8) << 8)
        small.row(grey)
        now, old = old, now
    return small


@micropython.viper
def undo(now: ptr8, old: ptr8, size: int, how: int):
    step = how & 255
    kind = how >> 8
    if kind == 0:
        return
    i = 0
    while i < size:
        a = c = 0
        b = old[i]
        if i >= step:
            a = now[i - step]
            c = old[i - step]
        if kind == 1:
            p = a
        elif kind == 2:
            p = b
        elif kind == 3:
            p = (a + b) >> 1
        else:
            pa = b - c
            pb = a - c
            pc = pa + pb
            if pa < 0:
                pa = 0 - pa
            if pb < 0:
                pb = 0 - pb
            if pc < 0:
                pc = 0 - pc
            p = c
            if pa <= pb and pa <= pc:
                p = a
            elif pb <= pc:
                p = b
        now[i] = now[i] + p
        i += 1


@micropython.viper
def unpack(src: ptr8, grey: ptr8, table: ptr8, how: int):
    w = how & 0xFFFF
    bits = how >> 16
    top = (1 << bits) - 1
    for x in range(w):
        at = x * bits
        grey[x] = table[src[at >> 3] >> (8 - bits - (at & 7)) & top]


@micropython.viper
def to_grey(src: ptr8, grey: ptr8, w: int, how: int):
    each = how & 255
    wide = how >> 8
    at = 0
    for x in range(w):
        v = src[at]
        if each >= 3:
            v = (v * 77 + src[at + wide] * 150 + src[at + 2 * wide] * 29) >> 8
        if not each & 1:
            # see through parts go dark
            v = v * src[at + (each - 1) * wide] // 255
        grey[x] = v
        at += each * wide


# ---- jpg


ZIGZAG = bytes((
    0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
    35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63,
))


def huffman(counts, vals):
    # 256 short codes, then where each longer length ends and starts, then the values
    t = array("i", bytes(4 * (292 + len(vals))))
    code = k = 0
    for bits in range(1, 17):
        t[274 + bits] = k - code
        for _ in range(counts[bits - 1]):
            if bits <= 8:
                for j in range(code << (8 - bits), (code + 1) << (8 - bits)):
                    t[j] = bits << 8 | vals[k]
            code += 1
            k += 1
        t[256 + bits] = code << (16 - bits)
        code <<= 1
    t[256 + 17] = 1 << 30
    for i, v in enumerate(vals):
        t[292 + i] = v
    return t


# one 8x8 block. st: bits, how many, position, data, dc table, ac table, quant, last dc, output, zigzag, shift
@micropython.viper
def block(state):
    st = ptr32(state)
    bits = st[0]
    n = st[1]
    pos = st[2]
    data = ptr8(st[3])
    table = ptr32(st[4])
    q = ptr16(st[6])
    out = ptr32(st[8])
    zz = ptr8(st[9])
    k = 0
    while k < 64:
        while n < 17:
            b = data[pos]
            if b != 255:
                pos += 1
            elif data[pos + 1] == 0:
                pos += 2
            else:
                b = 0
            bits = bits << 8 | b
            n += 8
        c = bits >> (n - 16) & 0xFFFF
        s = table[c >> 8]
        if s:
            n -= s >> 8
            s &= 255
        else:
            m = 9
            while c >= table[256 + m]:
                m += 1
            s = table[292 + (c >> (16 - m)) + table[274 + m]] if m < 17 else 0
            n -= m
        if k:
            if not s & 15:
                if s != 0xF0:
                    break
                k += 16
                continue
            k += s >> 4
            s &= 15
        while n < 17:
            b = data[pos]
            if b != 255:
                pos += 1
            elif data[pos + 1] == 0:
                pos += 2
            else:
                b = 0
            bits = bits << 8 | b
            n += 8
        v = 0
        if s:
            n -= s
            v = bits >> n & (1 << s) - 1
            if v < 1 << (s - 1):
                v -= (1 << s) - 1
        if not k:
            v += st[7]
            st[7] = v
            v <<= st[10]
            table = ptr32(st[5])
            if not st[5]:
                k = 64
        if int(out) and k < 65:
            out[zz[k & 63]] = v * q[k & 63]
        k += 1
    st[0] = bits
    st[1] = n
    st[2] = pos


# n x n pixels out of the first n x n waves. st: waves, basis, n, output, width of a row, scratch
@micropython.viper
def waves(state):
    st = ptr32(state)
    f = ptr32(st[0])
    basis = ptr32(st[1])
    n = st[2]
    out = ptr8(st[3])
    wide = st[4]
    tmp = ptr32(st[5])
    for v in range(n):
        for x in range(n):
            s = 0
            for u in range(n):
                s += f[v * 8 + u] * basis[x * n + u]
            tmp[v * n + x] = s >> 10
    for x in range(n):
        for y in range(n):
            s = 0
            for v in range(n):
                s += tmp[v * n + x] * basis[y * n + v]
            s = (s >> 10) + 128
            if s < 0:
                s = 0
            elif s > 255:
                s = 255
            out[y * wide + x] = s
    for i in range(64):
        f[i] = 0


# a whole group of blocks. plan has 5 numbers for each: tables, quant, last dc, pixels
@micropython.viper
def group(plan: ptr32, count: int, state, wv):
    st = ptr32(state)
    w = ptr32(wv)
    last = ptr32(st[11])
    for i in range(count):
        p = i * 5
        put = plan[p + 4]
        st[4] = plan[p]
        st[5] = plan[p + 1]
        st[6] = plan[p + 2]
        st[7] = last[plan[p + 3]]
        st[8] = w[0] if put else 0
        block(state)
        last[plan[p + 3]] = st[7]
        if put:
            w[3] = put + st[12]
            waves(wv)


def jpg(f):
    f.seek(2)
    quant, huff = {}, {}
    every = 0
    while True:
        mark = f.read(2)
        while mark[1] == 255:
            mark = b"\xff" + f.read(1)
        n = int.from_bytes(f.read(2), "big") - 2
        m = mark[1]
        if m not in (0xC0, 0xC1, 0xC2, 0xC4, 0xDB, 0xDD, 0xDA):
            if 0xC3 <= m <= 0xCF:
                raise ValueError("odd kind of jpg")
            f.seek(n, 1)
            continue
        d = f.read(n)
        if m == 0xDB:
            while d:
                if d[0] >> 4:
                    quant[d[0] & 15] = array("H", [d[1 + 2 * i] << 8 | d[2 + 2 * i] for i in range(64)])
                    d = d[129:]
                else:
                    quant[d[0] & 15] = array("H", list(d[1:65]))
                    d = d[65:]
        elif m == 0xC4:
            while d:
                total = sum(d[1:17])
                huff[d[0]] = huffman(d[1:17], d[17 : 17 + total])
                d = d[17 + total :]
        elif m == 0xDD:
            every = d[0] << 8 | d[1]
        elif m == 0xDA:
            break
        else:
            # progressive ones start with a rough version of everything, thats enough here
            rough = m == 0xC2
            h, w = d[1] << 8 | d[2], d[3] << 8 | d[4]
            parts = {d[6 + 3 * i]: d[7 + 3 * i : 9 + 3 * i] for i in range(d[5])}
    # how much detail the screen can show: 1, 2, 4 or 8 pixels out of every 8
    n = 1
    while not rough and n < 8 and w * n < W * 8 and h * n < H * 8:
        n *= 2
    scan = [(d[1 + 2 * i], d[2 + 2 * i]) for i in range(d[0])]
    alone = len(scan) == 1
    hs, vs = max(p[0] >> 4 for p in parts.values()), max(p[0] & 15 for p in parts.values())
    if alone:
        hs = vs = 1
    across, down = -(-w // (8 * hs)), -(-h // (8 * vs))
    wide = across * hs * n
    rows = bytearray(wide * vs * n)
    small = Shrink(-(-w * n // 8), -(-h * n // 8))

    buf = bytearray(4096)
    view = memoryview(buf)
    f.readinto(buf)
    zz, coef, tmp = ZIGZAG, array("i", bytes(256)), array("i", bytes(256))
    basis = array("i", [
        round(1024 * math.sqrt((2 if u else 1) / 8) * math.cos((2 * x + 1) * u * math.pi / (2 * n)))
        for x in range(n) for u in range(n)
    ])
    st = array("i", [0, 0, 0, addressof(buf), 0, 0, 0, 0, 0, addressof(zz), d[-1] & 15 if rough else 0, 0, 0])
    wv = array("i", [addressof(coef), addressof(basis), n, 0, wide, addressof(tmp)])
    at = addressof(rows)
    # what to do for every group of blocks
    plan = array("i")
    for i, (who, t) in enumerate(scan):
        size, qt = parts[who]
        a, b = (1, 1) if alone else (size >> 4, size & 15)
        ac = 0 if rough else addressof(huff[16 | t & 15])
        for y in range(b):
            for x in range(a):
                put = at + (y * wide + x) * n if i == 0 else 0
                plan.extend(array("i", [addressof(huff[t >> 4]), ac, addressof(quant[qt]), i, put]))
    last = array("i", [0] * len(scan))
    st[11] = addressof(last)
    count = len(plan) // 5
    left = every
    for my in range(down):
        for mx in range(across):
            if st[2] > 2500:
                # slide whats left to the front and top it up
                keep = 4096 - st[2]
                view[:keep] = view[st[2] :]
                got = f.readinto(view[keep:])
                if got < 4096 - keep:
                    # ran dry, an end marker stops the reader
                    view[keep + got : keep + got + 2] = b"\xff\xd9"
                st[2] = 0
            if every:
                if not left:
                    left = every
                    p = st[2]
                    while buf[p] != 255 or not 0xD0 <= buf[p + 1] <= 0xD7:
                        p += 1
                    st[0], st[1], st[2] = 0, 0, p + 2
                    for i in range(len(last)):
                        last[i] = 0
                left -= 1
            st[12] = mx * hs * n
            group(plan, count, st, wv)
        for y in range(vs * n):
            small.row(memoryview(rows)[y * wide : (y + 1) * wide])
    return small


# ---- bmp


def bmp(f):
    f.seek(10)
    start = int.from_bytes(f.read(4), "little")
    f.seek(18)
    w, h = int.from_bytes(f.read(4), "little"), int.from_bytes(f.read(4), "little")
    f.seek(28)
    bits = int.from_bytes(f.read(2), "little")
    if bits not in (24, 32):
        raise ValueError("only 24 or 32 bit bmp")
    # negative height means its stored top down
    down = h >> 31
    if down:
        h = (1 << 32) - h
    size = (w * bits // 8 + 3) & ~3
    row, grey = bytearray(size), bytearray(w)
    small = Shrink(w, h)
    for y in range(h):
        f.seek(start + size * (y if down else h - 1 - y))
        f.readinto(row)
        for x in range(w):
            i = x * bits // 8
            grey[x] = (row[i] * 29 + row[i + 1] * 150 + row[i + 2] * 77) >> 8
        small.row(grey)
    return small


# ---- grey to dots


def dots(small, oled):
    px, w, h = small.out, small.ow, small.oh
    # stretch the contrast, ignoring the darkest and brightest few
    count = [0] * 256
    for v in px:
        count[v] += 1
    few, lo, hi = len(px) // 50, 0, 255
    n = count[0]
    while n <= few and lo < 254:
        lo += 1
        n += count[lo]
    n = count[255]
    while n <= few and hi > lo + 1:
        hi -= 1
        n += count[hi]
    left, top = (W - w) // 2, (H - h) // 2
    oled.fill(0)
    # floyd steinberg: whatever a dot got wrong is pushed onto its neighbours
    err = [0] * (w + 2)
    for y in range(h):
        nxt = [0] * (w + 2)
        carry = 0
        for x in range(w):
            v = (px[y * w + x] - lo) * 255 // (hi - lo)
            v = min(255, max(0, v)) + (err[x + 1] + carry) // 16
            if v > 127:
                oled.pixel(left + x, top + y, 1)
                v -= 255
            carry = v * 7
            nxt[x] += v * 3
            nxt[x + 1] += v * 5
            nxt[x + 2] += v
        err = nxt
    oled.show()


KINDS = {b"\x89P": png, b"\xff\xd8": jpg, b"BM": bmp}


def show(name, oled):
    t = time.ticks_ms()
    gc.collect()
    with open(name, "rb") as f:
        kind = KINDS.get(f.read(2))
        if not kind:
            raise ValueError("cant read " + name + ", try a png, jpg or bmp")
        small = kind(f)
    dots(small, oled)
    print(name, small.w, "x", small.h, "took", time.ticks_diff(time.ticks_ms(), t), "ms")


oled = ssd1306.SSD1306_I2C(W, H, I2C(0, scl=Pin(9), sda=Pin(8), freq=400_000))
if not NAME:
    found = [n for n in os.listdir() if n.lower().endswith((".png", ".jpg", ".jpeg", ".bmp"))]
    if not found:
        raise SystemExit("no pictures on the board yet, upload one")
    NAME = found[0]
show(NAME, oled)
