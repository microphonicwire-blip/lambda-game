//! the esp32-c3 board: power, pins and usb between the emulated chip and the circuit.
//! no graphics in here, it runs on the sim thread

use esp::Chip;
use sim::runner::Brain;
use sim::{Circuit, Node, OPEN, Part};
use std::collections::BTreeMap;
use std::sync::{Arc, LazyLock, Mutex};

pub const ROM: &[u8] = include_bytes!("../crates/esp/roms/esp32c3_rev3_rom.bin");
pub const FIRMWARE: &[u8] = include_bytes!("../crates/esp/roms/micropython-c3-v1.29.0.bin");

/// gpio number of every leg, in leg order. then come 3V3, GND and 5V
pub const GPIOS: [u32; 13] = [5, 6, 7, 8, 9, 10, 20, 21, 0, 1, 2, 3, 4];
pub const LEG_3V3: usize = 13;
pub const LEG_GND: usize = 14;
pub const LEG_5V: usize = 15;

const SECTOR: usize = 4096;

/// flash sectors that differ from the stock firmware
pub type Flash = BTreeMap<u32, Vec<u8>>;

fn stock_sector(i: usize) -> &'static [u8] {
    static EMPTY: LazyLock<Vec<u8>> = LazyLock::new(|| vec![0xff; SECTOR]);
    let at = i * SECTOR;
    FIRMWARE.get(at..at + SECTOR).unwrap_or(&EMPTY)
}

pub fn flash_diff(flash: &[u8]) -> Flash {
    let stock = |i: usize, s: &[u8]| {
        // the last bit of firmware doesnt fill its sector
        let tail = FIRMWARE.get(i * SECTOR..).filter(|t| t.len() < SECTOR);
        match tail {
            Some(t) => s[..t.len()] == *t && s[t.len()..].iter().all(|b| *b == 0xff),
            None => s == stock_sector(i),
        }
    };
    flash
        .chunks_exact(SECTOR)
        .enumerate()
        .filter(|(i, s)| !stock(*i, s))
        .map(|(i, s)| (i as u32, s.to_vec()))
        .collect()
}

pub fn flash_image(diff: &Flash) -> Vec<u8> {
    let mut f = vec![0xff; 4 << 20];
    f[..FIRMWARE.len()].copy_from_slice(FIRMWARE);
    for (i, s) in diff {
        let at = *i as usize * SECTOR;
        if s.len() == SECTOR && at + SECTOR <= f.len() {
            f[at..at + SECTOR].copy_from_slice(s);
        }
    }
    f
}

/// what the game and the sim thread tell each other
#[derive(Default)]
pub struct Shared {
    /// cable is in and the computer is on
    pub usb: bool,
    pub to_chip: Vec<u8>,
    pub from_chip: Vec<u8>,
    /// reset button
    pub reset: bool,
    pub powered: bool,
    /// average brightness of the little blue led on gpio 8
    pub led: f32,
    /// set when the flash changed, taken by the game
    pub flash: Option<Flash>,
    /// what burned out, one per pin
    pub dead: Vec<bool>,
    /// new program for an arduino
    pub load: Option<Vec<u8>>,
}

pub type Link = Arc<Mutex<Shared>>;

/// where the board sits in the parts list
pub struct Wiring {
    usb: usize,
    ldo: usize,
    load5: usize,
    load33: usize,
    /// None for pins with nothing on them
    pins: [Option<usize>; 13],
}

/// add a board to the circuit, `nodes` in leg order
pub fn wire_up(parts: &mut Vec<Part>, nodes: &[Node], used: impl Fn(usize) -> bool) -> Wiring {
    let (v33, gnd, v5) = (nodes[LEG_3V3], nodes[LEG_GND], nodes[LEG_5V]);
    let mut add = |p: Part| {
        parts.push(p);
        parts.len() - 1
    };
    let w = Wiring {
        usb: add(Part::Drive { a: v5, b: gnd, volts: 5.0, ohms: OPEN }),
        ldo: add(Part::Drive { a: v33, b: gnd, volts: 3.3, ohms: OPEN }),
        load5: add(Part::Sink { a: v5, b: gnd, amps: 0.0 }),
        load33: add(Part::Sink { a: v33, b: gnd, amps: 0.0 }),
        pins: std::array::from_fn(|i| {
            used(i).then(|| add(Part::Drive { a: nodes[i], b: gnd, volts: 0.0, ohms: OPEN }))
        }),
    };
    // the caps on the board, and what the chip itself eats
    add(Part::Capacitor { a: v5, b: gnd, farads: 10e-6, esr: 0.02 });
    add(Part::Capacitor { a: v33, b: gnd, farads: 10e-6, esr: 0.02 });
    add(Part::Resistor { a: v33, b: gnd, ohms: 150.0 });
    w
}

/// output resistance for the four drive strengths
const DRIVE_OHMS: [f64; 4] = [90.0, 50.0, 28.0, 16.0];
const PULL_OHMS: f64 = 45_000.0;
/// a pin pushed above the supply dumps into it through a tiny diode
const CLAMP_OHMS: f64 = 10.0;
/// that diode survives about this much, and an output about this much
const CLAMP_MAX: f64 = 0.03;
const PIN_MAX: f64 = 0.11;

pub struct Board {
    chip: Chip,
    w: Wiring,
    link: Link,
    on: bool,
    good_for: f64,
    /// chip ticks owed, and when it was switched on
    owed: f64,
    until: u64,
    v5: f64,
    v33: f64,
    /// what each supply is set to right now
    usb: (f64, f64),
    ldo: (f64, f64),
    load: (f64, f64),
    want: [(f64, f64); 13],
    set: [(f64, f64); 13],
    clamped: [bool; 13],
    heat: [f64; 13],
    dead: [bool; 13],
    high: u32,
    led: f64,
    sync: f64,
    since_write: f64,
    dirty: bool,
}

impl Board {
    pub fn new(w: Wiring, flash: &Flash, link: Link) -> Self {
        let dead = {
            let mut l = link.lock().unwrap();
            l.dead.resize(13, false);
            std::array::from_fn(|i| l.dead[i])
        };
        Self {
            chip: Chip::new(ROM, &flash_image(flash)),
            w,
            link,
            on: false,
            good_for: 0.0,
            owed: 0.0,
            until: 0,
            v5: 0.0,
            v33: 0.0,
            usb: (5.0, OPEN),
            ldo: (3.3, OPEN),
            load: (0.0, 0.0),
            want: [(0.0, OPEN); 13],
            set: [(0.0, OPEN); 13],
            clamped: [false; 13],
            heat: [0.0; 13],
            dead,
            high: 0,
            led: 0.0,
            sync: 1.0,
            since_write: 0.0,
            dirty: false,
        }
    }

    fn power(&mut self, c: &mut Circuit, dt: f64, usb_in: bool) {
        self.v5 = c.across(self.w.load5).unwrap_or(self.v5);
        self.v33 = c.across(self.w.load33).unwrap_or(self.v33);
        // both sources back off past their current limit, and neither can sink
        let limit = |goal: f64, seen: f64, ohms: f64, amps: f64| goal.min(seen.max(0.0) + amps * ohms).max(seen);
        let usb = if usb_in { (limit(5.0, self.v5, 0.25, 0.9), 0.25) } else { (0.0, OPEN) };
        let awake = self.v5 > if self.ldo.1 < OPEN { 1.0 } else { 2.0 };
        let ldo = if awake {
            (limit((self.v5 - 0.15).clamp(0.0, 3.3), self.v33, 0.4, 0.6), 0.4)
        } else {
            (0.0, OPEN)
        };
        let moved = |a: (f64, f64), b: (f64, f64)| a.1 != b.1 || (a.0 - b.0).abs() > 0.001;
        if moved(usb, self.usb) {
            self.usb = usb;
            c.set_drive(self.w.usb, usb.0, usb.1);
        }
        if moved(ldo, self.ldo) {
            self.ldo = ldo;
            c.set_drive(self.w.ldo, ldo.0, ldo.1);
        }
        let out: f64 = (0..13)
            .filter(|i| self.set[*i].1 < OPEN && self.set[*i].0 > 1.0)
            .map(|i| (self.set[i].0 - self.pin_volts(c, i)) / self.set[i].1)
            .sum();
        let draw = if self.ldo.1 < OPEN { ((self.ldo.0 - self.v33) / self.ldo.1).max(0.0) + 5e-4 } else { 0.0 };
        if (draw - self.load.0).abs() > 5e-4 {
            self.load.0 = draw;
            c.set_sink(self.w.load5, draw);
        }
        let out = if self.on { out.max(0.0) } else { 0.0 };
        if (out - self.load.1).abs() > 5e-4 {
            self.load.1 = out;
            c.set_sink(self.w.load33, out);
        }
        // the brownout detector
        if self.on && self.v33 < 2.6 {
            self.on = false;
            self.good_for = 0.0;
        } else if !self.on {
            self.good_for = if self.v33 > 2.95 { self.good_for + dt } else { 0.0 };
            if self.good_for > 5e-4 {
                self.on = true;
                self.chip.power_on();
                self.until = self.chip.now();
            }
        }
    }

    fn pin_volts(&self, c: &Circuit, i: usize) -> f64 {
        self.w.pins[i].and_then(|p| c.across(p)).unwrap_or(self.set[i].0)
    }

    /// what the chip wants every pin to do
    fn read_pins(&mut self) {
        for (i, gpio) in GPIOS.into_iter().enumerate() {
            let p = self.chip.pin(gpio);
            let ohms = DRIVE_OHMS[p.strength as usize & 3];
            self.want[i] = match p.out {
                _ if self.dead[i] => (0.0, OPEN),
                // the boot pin is held high while its starting up
                _ if !self.on && gpio == 9 && self.good_for > 0.0 => (self.v33, PULL_OHMS),
                _ if !self.on => (0.0, OPEN),
                Some(true) if !p.open_drain => (self.v33, ohms),
                Some(false) => (0.0, ohms),
                _ if p.pull_up => (self.v33, PULL_OHMS),
                _ if p.pull_down => (0.0, PULL_OHMS),
                _ => (0.0, OPEN),
            };
        }
    }

    fn pins(&mut self, c: &mut Circuit, dt: f64) {
        let mut high = self.high;
        for (i, gpio) in GPIOS.into_iter().enumerate() {
            let bit = 1 << gpio;
            let Some(part) = self.w.pins[i] else {
                // nothing connected, it reads whatever it does to itself
                high = if self.want[i].0 > 1.0 || self.want[i].1 >= OPEN && gpio == 9 { high | bit } else { high & !bit };
                continue;
            };
            let v = c.across(part);
            let mut goal = self.want[i];
            if let Some(v) = v {
                if v > self.v33 * 0.75 && v > 1.0 {
                    high |= bit;
                } else if v < self.v33.max(1.0) * 0.25 {
                    high &= !bit;
                }
                if gpio < 6 {
                    self.chip.set_analog(gpio as usize, if self.dead[i] { 0.0 } else { v as f32 });
                }
                let amps = if self.set[i].1 < OPEN { (self.set[i].0 - v) / self.set[i].1 } else { 0.0 };
                // letting go of the clamp when current stops flowing into the chip
                self.clamped[i] = if self.clamped[i] { amps < 0.0 } else { v > self.v33 + 0.4 && goal.1 > 1000.0 };
                let max = if self.clamped[i] { CLAMP_MAX } else { PIN_MAX };
                self.heat[i] += (amps * amps / (max * max) - self.heat[i]) * (dt / 0.05).min(1.0);
                if self.heat[i] > 1.0 && !self.dead[i] {
                    self.dead[i] = true;
                    self.clamped[i] = false;
                    self.link.lock().unwrap().dead[i] = true;
                    self.read_pins();
                    goal = (0.0, OPEN);
                }
            }
            if self.dead[i] {
                high &= !bit;
            } else if self.clamped[i] {
                goal = (self.v33 + 0.35, CLAMP_OHMS);
            }
            let was = self.set[i];
            if was.1 != goal.1 || (was.0 - goal.0).abs() > 0.005 {
                self.set[i] = goal;
                c.set_drive(part, goal.0, goal.1);
            }
        }
        if high != self.high {
            self.high = high;
            self.chip.set_inputs(high);
        }
    }

    /// swap bytes and news with the game, about once a millisecond
    fn talk(&mut self) {
        let link = self.link.clone();
        let mut l = link.lock().unwrap();
        self.chip.plug_usb(l.usb && self.on);
        if self.on {
            self.chip.usb_send(&std::mem::take(&mut l.to_chip));
        } else {
            l.to_chip.clear();
        }
        l.from_chip.extend(self.chip.usb_take());
        self.chip.uart_take();
        if std::mem::take(&mut l.reset) && self.on {
            self.chip.power_on();
        }
        l.powered = self.on;
        l.led = (self.led / self.sync) as f32;
        if std::mem::take(&mut self.chip.flash_dirty) {
            self.dirty = true;
            self.since_write = 0.0;
        }
        self.since_write += self.sync;
        if self.dirty && self.since_write > 0.1 {
            self.dirty = false;
            l.flash = Some(flash_diff(self.chip.flash()));
        }
    }
}

impl Drop for Board {
    fn drop(&mut self) {
        if self.dirty || self.chip.flash_dirty {
            self.link.lock().unwrap().flash = Some(flash_diff(self.chip.flash()));
        }
    }
}

impl Brain for Board {
    fn step(&mut self, c: &mut Circuit) {
        let dt = c.dt();
        self.sync += dt;
        if self.sync >= 1e-3 {
            self.talk();
            self.sync = 0.0;
            self.led = 0.0;
        }
        let usb = self.usb.1 < OPEN;
        let usb = if self.sync == 0.0 { self.link.lock().unwrap().usb } else { usb };
        let was_on = (self.on, self.good_for > 0.0);
        self.power(c, dt, usb);
        if self.on {
            self.owed += dt * 1e6 * esp::TICKS_PER_US as f64;
            let whole = self.owed as u64;
            self.owed -= whole as f64;
            self.until += whole;
            self.chip.set_grain(whole);
            self.chip.run(self.until);
        }
        if self.chip.pins_moved() || was_on != (self.on, self.good_for > 0.0) || self.on && self.chip.has_pwm() {
            self.read_pins();
        }
        self.pins(c, dt);
        // its on when the pin is low
        if self.on && self.want[3] == (0.0, self.want[3].1) && self.want[3].1 < OPEN {
            self.led += dt;
        }
    }
}
