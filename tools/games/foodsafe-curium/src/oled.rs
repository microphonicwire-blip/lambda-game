//! 0.96" oled module: an ssd1306 on two wires. it only knows what the voltages on scl and sda tell it

use sim::runner::Brain;
use sim::{Circuit, Node, OPEN, Part};
use std::sync::{Arc, Mutex};

pub const W: usize = 128;
pub const H: usize = 64;
/// leg order, like its printed on the board
pub const GND: usize = 0;
pub const VCC: usize = 1;
pub const SCL: usize = 2;
pub const SDA: usize = 3;

const ADDR: u8 = 0x3c;
/// pull ups on the module, to its own 3.3 V
const PULL: f64 = 4700.0;
const ACK_OHMS: f64 = 60.0;

/// what you see
pub struct Glass {
    /// a bit per pixel, row by row
    pub rows: [u128; H],
    /// 0 to 1, 0 when its off
    pub level: f32,
    pub version: u32,
    pub dead: bool,
}

impl Default for Glass {
    fn default() -> Self {
        Self { rows: [0; H], level: 0.0, version: 0, dead: false }
    }
}

pub type Link = Arc<Mutex<Glass>>;

pub struct Wiring {
    load: usize,
    scl: usize,
    sda: usize,
}

pub fn wire_up(parts: &mut Vec<Part>, n: &[Node]) -> Wiring {
    let (gnd, vcc) = (n[GND], n[VCC]);
    let at = parts.len();
    parts.push(Part::Sink { a: vcc, b: gnd, amps: 0.0 });
    for s in [n[SCL], n[SDA]] {
        parts.push(Part::Drive { a: s, b: gnd, volts: 0.0, ohms: OPEN });
    }
    parts.push(Part::Capacitor { a: vcc, b: gnd, farads: 1e-6, esr: 0.02 });
    parts.push(Part::Resistor { a: vcc, b: gnd, ohms: 100e3 });
    Wiring { load: at, scl: at + 1, sda: at + 2 }
}

/// the controller chip
struct Ssd1306 {
    ram: [[u8; W]; 8],
    /// command waiting for its arguments
    cmd: Vec<u8>,
    on: bool,
    pump: bool,
    all: bool,
    invert: bool,
    contrast: u8,
    /// 0 across then down, 1 down then across, 2 stay on the page
    mode: u8,
    cols: (u8, u8),
    pages: (u8, u8),
    col: u8,
    page: u8,
    start: u8,
    offset: u8,
    mux: u8,
    flip_x: bool,
    flip_y: bool,
    dirty: bool,
}

/// how many bytes come after each command
fn args(c: u8) -> usize {
    match c {
        0x26 | 0x27 => 6,
        0x29 | 0x2a => 5,
        0x21 | 0x22 | 0xa3 => 2,
        0x20 | 0x81 | 0x8d | 0xa8 | 0xd3 | 0xd5 | 0xd9 | 0xda | 0xdb => 1,
        _ => 0,
    }
}

impl Ssd1306 {
    fn new() -> Self {
        // the memory wakes up full of junk, same as the real one
        let mut r = 0x2545_f491u32;
        let ram = std::array::from_fn(|_| {
            std::array::from_fn(|_| {
                r ^= r << 13;
                r ^= r >> 17;
                r ^= r << 5;
                (r >> 8) as u8 & (r >> 16) as u8
            })
        });
        Self {
            ram,
            cmd: vec![],
            on: false,
            pump: false,
            all: false,
            invert: false,
            contrast: 0x7f,
            mode: 2,
            cols: (0, 127),
            pages: (0, 7),
            col: 0,
            page: 0,
            start: 0,
            offset: 0,
            mux: 63,
            flip_x: false,
            flip_y: false,
            dirty: true,
        }
    }

    fn command(&mut self, b: u8) {
        self.cmd.push(b);
        if self.cmd.len() <= args(self.cmd[0]) {
            return;
        }
        let c = std::mem::take(&mut self.cmd);
        let a = |i: usize| c[i];
        self.dirty = true;
        match c[0] {
            n @ 0x00..=0x0f => self.col = self.col & 0x70 | n,
            n @ 0x10..=0x1f => self.col = (n & 7) << 4 | self.col & 0xf,
            0x20 => self.mode = a(1) & 3,
            0x21 => {
                self.cols = (a(1) & 127, a(2) & 127);
                self.col = self.cols.0;
            }
            0x22 => {
                self.pages = (a(1) & 7, a(2) & 7);
                self.page = self.pages.0;
            }
            n @ 0x40..=0x7f => self.start = n & 63,
            0x81 => self.contrast = a(1),
            0x8d => self.pump = a(1) & 4 != 0,
            n @ (0xa0 | 0xa1) => self.flip_x = n & 1 == 1,
            n @ (0xa4 | 0xa5) => self.all = n & 1 == 1,
            n @ (0xa6 | 0xa7) => self.invert = n & 1 == 1,
            0xa8 => self.mux = (a(1) & 63).max(15),
            n @ (0xae | 0xaf) => self.on = n & 1 == 1,
            n @ 0xb0..=0xb7 => self.page = n & 7,
            0xc0..=0xc7 => self.flip_y = false,
            0xc8..=0xcf => self.flip_y = true,
            0xd3 => self.offset = a(1) & 63,
            _ => {}
        }
    }

    fn data(&mut self, b: u8) {
        self.ram[self.page as usize & 7][self.col as usize & 127] = b;
        self.dirty = true;
        let next = |v: u8, r: (u8, u8), top: u8| if v == r.1 { (r.0, true) } else { ((v + 1) & top, false) };
        match self.mode {
            0 => {
                let (c, wrap) = next(self.col, self.cols, 127);
                self.col = c;
                if wrap {
                    self.page = next(self.page, self.pages, 7).0;
                }
            }
            1 => {
                let (p, wrap) = next(self.page, self.pages, 7);
                self.page = p;
                if wrap {
                    self.col = next(self.col, self.cols, 127).0;
                }
            }
            _ => self.col = (self.col + 1) & 127,
        }
    }

    /// the glass is mounted upside down on these modules, thats why every driver flips both ways
    fn picture(&self) -> [u128; H] {
        let mut out = [0u128; H];
        if !self.on || !self.pump {
            return out;
        }
        for com in 0..=self.mux {
            let line = (com + self.start) as usize & 63;
            let mut row = 0u128;
            for x in 0..W {
                let bit = self.all || (self.ram[line / 8][x] >> (line % 8) & 1 == 1) != self.invert;
                let seg = if self.flip_x { x } else { W - 1 - x };
                row |= (bit as u128) << seg;
            }
            let com = if self.flip_y { com } else { self.mux - com };
            out[(com as usize + 64 - self.offset as usize) & 63] = row;
        }
        out
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
enum Phase {
    Idle,
    Address,
    /// next byte says what the ones after it are
    Control,
    /// (its pixels, only one)
    Write(bool, bool),
    Read,
}

/// the i2c side
struct Wires {
    scl: bool,
    sda: bool,
    bit: u8,
    byte: u8,
    phase: Phase,
    /// holding the data line down
    pull: bool,
    status: u8,
}

impl Wires {
    /// returns a byte for the chip, and if its pixels
    fn moved(&mut self, scl: bool, sda: bool) -> Option<(u8, bool)> {
        let was = (self.scl, self.sda);
        (self.scl, self.sda) = (scl, sda);
        if was.0 && scl && was.1 != sda {
            // data moving while the clock is high is a start or a stop
            self.phase = if sda { Phase::Idle } else { Phase::Address };
            (self.bit, self.byte, self.pull) = (0, 0, false);
            return None;
        }
        if self.phase == Phase::Idle || was.0 == scl {
            return None;
        }
        if scl {
            if self.bit < 8 {
                self.byte = self.byte << 1 | sda as u8;
            } else if self.phase == Phase::Read && sda {
                // nobody wants more
                self.phase = Phase::Idle;
            }
            self.bit += 1;
            return None;
        }
        let mut out = None;
        match self.bit {
            8 => {
                let b = self.byte;
                self.pull = true;
                self.phase = match self.phase {
                    Phase::Address if b >> 1 != ADDR => {
                        self.pull = false;
                        Phase::Idle
                    }
                    Phase::Address if b & 1 == 1 => Phase::Read,
                    Phase::Address => Phase::Control,
                    Phase::Control => Phase::Write(b & 0x40 != 0, b & 0x80 != 0),
                    Phase::Write(px, one) => {
                        out = Some((b, px));
                        if one { Phase::Control } else { Phase::Write(px, one) }
                    }
                    p => {
                        self.pull = false;
                        p
                    }
                };
            }
            9.. => {
                (self.bit, self.byte) = (0, 0);
                self.pull = self.phase == Phase::Read && self.status >> 7 == 0;
            }
            n if self.phase == Phase::Read => self.pull = self.status >> (7 - n) & 1 == 0,
            _ => {}
        }
        out
    }
}

pub struct Oled {
    w: Wiring,
    link: Link,
    chip: Ssd1306,
    io: Wires,
    up: bool,
    dead: bool,
    amps: f64,
    set: [(f64, f64); 2],
    lit: u32,
    since: f64,
}

impl Oled {
    pub fn new(w: Wiring, link: Link) -> Self {
        let dead = link.lock().unwrap().dead;
        Self {
            w,
            link,
            chip: Ssd1306::new(),
            io: Wires { scl: true, sda: true, bit: 0, byte: 0, phase: Phase::Idle, pull: false, status: 0 },
            up: false,
            dead,
            amps: 0.0,
            set: [(0.0, OPEN); 2],
            lit: 0,
            since: 0.0,
        }
    }

    fn show(&mut self) {
        let rows = if self.up { self.chip.picture() } else { [0; H] };
        self.lit = rows.iter().map(|r| r.count_ones()).sum();
        let mut g = self.link.lock().unwrap();
        let level = if self.lit > 0 { 0.25 + 0.75 * self.chip.contrast as f32 / 255.0 } else { 0.0 };
        if g.rows != rows || g.level != level || g.dead != self.dead {
            (g.rows, g.level, g.dead) = (rows, level, self.dead);
            g.version += 1;
        }
    }
}

impl Brain for Oled {
    fn step(&mut self, c: &mut Circuit) {
        let Some(vcc) = c.across(self.w.load) else { return };
        // the little regulator on the back gives up past 7 V, and it hates being backwards
        if !self.dead && !(-1.0..7.0).contains(&vcc) {
            (self.dead, self.up) = (true, false);
            self.show();
        }
        let vdd = (vcc - 0.1).clamp(0.0, 3.3);
        let up = !self.dead && vdd > if self.up { 1.8 } else { 2.2 };
        if up != self.up {
            self.up = up;
            self.chip = Ssd1306::new();
            self.io.phase = Phase::Idle;
            self.io.pull = false;
            self.show();
        }
        if self.up {
            let level = |v: Option<f64>, was: bool| match v {
                Some(v) if v > vdd * 0.7 => true,
                Some(v) if v < vdd * 0.3 => false,
                _ => was,
            };
            let (scl, sda) = (level(c.across(self.w.scl), self.io.scl), level(c.across(self.w.sda), self.io.sda));
            if (scl, sda) != (self.io.scl, self.io.sda) {
                self.io.status = if self.chip.on { 0 } else { 0x40 };
                if let Some((b, px)) = self.io.moved(scl, sda) {
                    if px { self.chip.data(b) } else { self.chip.command(b) }
                }
            }
        }
        let pull = if self.up { (vdd, PULL) } else { (0.0, OPEN) };
        let want = [pull, if self.io.pull { (0.0, ACK_OHMS) } else { pull }];
        for (k, part) in [self.w.scl, self.w.sda].into_iter().enumerate() {
            if self.set[k].1 != want[k].1 || (self.set[k].0 - want[k].0).abs() > 0.01 {
                self.set[k] = want[k];
                c.set_drive(part, want[k].0, want[k].1);
            }
        }
        // a millisecond is plenty for the picture
        self.since += c.dt();
        if self.since > 1e-3 {
            self.since = 0.0;
            if self.chip.dirty && self.up {
                self.chip.dirty = false;
                self.show();
            }
            let bright = self.lit as f64 / (W * H) as f64 * (0.2 + 0.8 * self.chip.contrast as f64 / 255.0);
            let pulls: f64 = (0..2).filter(|k| self.set[*k].1 == PULL).map(|k| {
                let v = c.across([self.w.scl, self.w.sda][k]).unwrap_or(vdd);
                ((vdd - v) / PULL).max(0.0)
            }).sum();
            let amps = if self.up { 1e-3 + 0.024 * bright + pulls } else { 0.0 };
            if (amps - self.amps).abs() > 1e-4 {
                self.amps = amps;
                c.set_sink(self.w.load, amps);
            }
        }
    }
}
