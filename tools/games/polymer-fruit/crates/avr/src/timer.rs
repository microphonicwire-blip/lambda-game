//! timers 0, 1 and 2. they get stepped from one interesting count to the next

pub const NEVER: u64 = u64::MAX;

pub const OVF: u8 = 1;
pub const MATCH: [u8; 2] = [2, 4];

#[derive(Clone, Copy, PartialEq)]
enum Mode {
    /// normal, and clear on compare match
    Count,
    Fast,
    /// up and back down
    Phase,
}

pub struct Timer {
    /// timer 1 has 16 bits
    wide: bool,
    /// timer 2 has more speeds to pick from
    odd: bool,
    pub a: u8,
    pub b: u8,
    pub cnt: u16,
    /// what the sketch wrote, pwm only picks it up at the end of a cycle
    pub buf: [u16; 2],
    ocr: [u16; 2],
    pub icr: u16,
    pub flags: u8,
    pub mask: u8,
    down: bool,
    pub out: [bool; 2],
    last: u64,
}

impl Timer {
    pub fn new(wide: bool, odd: bool) -> Self {
        Self { wide, odd, a: 0, b: 0, cnt: 0, buf: [0; 2], ocr: [0; 2], icr: 0, flags: 0, mask: 0, down: false, out: [false; 2], last: 0 }
    }

    fn div(&self) -> u64 {
        let n = (self.b & 7) as usize;
        if self.odd { [0, 1, 8, 32, 64, 128, 256, 1024][n] } else { [0, 1, 8, 64, 256, 1024, 0, 0][n] }
    }

    fn mode(&self) -> (Mode, u16) {
        use Mode::*;
        let low = self.a & 3;
        if self.wide {
            let icr = self.icr.max(1);
            match low | self.b >> 1 & 12 {
                0 => (Count, 0xffff),
                1 => (Phase, 0xff),
                2 => (Phase, 0x1ff),
                3 => (Phase, 0x3ff),
                4 => (Count, self.ocr[0]),
                5 => (Fast, 0xff),
                6 => (Fast, 0x1ff),
                7 => (Fast, 0x3ff),
                8 | 10 => (Phase, icr),
                9 | 11 => (Phase, self.ocr[0]),
                12 => (Count, self.icr),
                14 => (Fast, icr),
                15 => (Fast, self.ocr[0]),
                _ => (Count, 0xffff),
            }
        } else {
            match low | self.b >> 1 & 4 {
                1 => (Phase, 0xff),
                2 | 6 => (Count, self.ocr[0]),
                3 => (Fast, 0xff),
                5 => (Phase, self.ocr[0]),
                7 => (Fast, self.ocr[0]),
                _ => (Count, 0xff),
            }
        }
    }

    fn max(&self) -> u16 {
        if self.wide { 0xffff } else { 0xff }
    }

    /// does the timer own this pin
    pub fn drives(&self, ch: usize) -> bool {
        self.com(ch) != 0 && (self.com(ch) != 1 || self.mode().0 == Mode::Count || ch == 0)
    }

    fn com(&self, ch: usize) -> u8 {
        self.a >> (6 - ch * 2) & 3
    }

    pub fn is_pwm(&self) -> bool {
        self.div() != 0 && (self.drives(0) || self.drives(1))
    }

    pub fn write_ocr(&mut self, ch: usize, v: u16) {
        self.buf[ch] = v;
        if self.mode().0 == Mode::Count {
            self.ocr[ch] = v;
        }
    }

    pub fn write_ctrl(&mut self, second: bool, v: u8) {
        if second { self.b = v } else { self.a = v }
        if self.mode().0 == Mode::Count {
            self.ocr = self.buf;
            self.down = false;
        }
        // force compare
        if second && !self.wide {
            for ch in 0..2 {
                if v & 0x80 >> ch != 0 && self.mode().0 == Mode::Count {
                    self.pin(ch, true);
                }
            }
            self.b &= 0x3f;
        }
    }

    pub fn force(&mut self, ch: usize) {
        if self.mode().0 == Mode::Count {
            self.pin(ch, true);
        }
    }

    /// a match on the way up, or the other thing
    fn pin(&mut self, ch: usize, hit: bool) {
        match self.com(ch) {
            1 if hit => self.out[ch] = !self.out[ch],
            2 => self.out[ch] = !hit,
            3 => self.out[ch] = hit,
            _ => {}
        }
    }

    /// ticks until a count that matters
    fn gap(&self, top: u16) -> u64 {
        let c = self.cnt;
        let all = [self.ocr[0], self.ocr[1], top, self.max()];
        let d = if self.down {
            all.iter().filter(|v| **v <= c).map(|v| c - v).min().unwrap_or(c).min(c)
        } else {
            all.iter().filter(|v| **v >= c).map(|v| v - c).min().unwrap_or(0)
        };
        (d as u64).max(1)
    }

    fn tick(&mut self, mode: Mode, top: u16) {
        let was = self.cnt;
        match mode {
            Mode::Count | Mode::Fast => {
                for ch in 0..2 {
                    if was == self.ocr[ch] {
                        self.flags |= MATCH[ch];
                        self.pin(ch, true);
                    }
                }
                if was == top || was == self.max() {
                    self.cnt = 0;
                    if mode == Mode::Fast || was == self.max() {
                        self.flags |= OVF;
                    }
                    if mode == Mode::Fast {
                        self.ocr = self.buf;
                        for ch in 0..2 {
                            if self.com(ch) != 1 {
                                self.pin(ch, false);
                            }
                        }
                    }
                } else {
                    self.cnt = was + 1;
                }
            }
            Mode::Phase => {
                if self.down {
                    for ch in 0..2 {
                        if was == self.ocr[ch] && self.com(ch) != 1 {
                            self.pin(ch, false);
                        }
                    }
                    self.cnt = was.saturating_sub(1);
                    if self.cnt == 0 {
                        self.down = false;
                        self.flags |= OVF;
                    }
                } else {
                    self.cnt = was.saturating_add(1).min(top);
                    if self.cnt >= top {
                        self.down = true;
                        self.ocr = self.buf;
                    }
                }
                for ch in 0..2 {
                    if self.cnt == self.ocr[ch] {
                        self.flags |= MATCH[ch];
                        if !self.down || self.com(ch) == 1 {
                            self.pin(ch, true);
                        }
                    }
                    // all the way on and all the way off have no edges
                    if self.com(ch) != 1 {
                        if self.ocr[ch] == 0 {
                            self.pin(ch, true);
                        } else if self.ocr[ch] >= top {
                            self.pin(ch, false);
                        }
                    }
                }
            }
        }
    }

    /// catch up with the clock
    pub fn sync(&mut self, now: u64) {
        let div = self.div();
        if div == 0 {
            self.last = now;
            return;
        }
        let mut n = now / div - self.last / div;
        self.last = now;
        while n > 0 {
            let (mode, top) = self.mode();
            let g = self.gap(top);
            if n < g {
                self.cnt = if self.down { self.cnt - n as u16 } else { self.cnt + n as u16 };
                return;
            }
            let skip = (g - 1) as u16;
            self.cnt = if self.down { self.cnt - skip } else { self.cnt + skip };
            self.tick(mode, top);
            n -= g;
        }
    }

    /// cycle of the next interesting tick, if anyone cares
    pub fn next(&self) -> u64 {
        let div = self.div();
        if div == 0 || self.mask == 0 && !self.is_pwm() {
            return NEVER;
        }
        (self.last / div + self.gap(self.mode().1)) * div
    }
}
