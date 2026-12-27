//! a bare esp32-c3: power, enable, pins and usb between the emulated chip and the circuit.
//! no graphics in here, it runs on the sim thread

use esp::Chip;
use sim::runner::Brain;
use sim::{Circuit, Node, OPEN, Part};
use std::collections::BTreeMap;
use std::sync::{Arc, LazyLock, Mutex};

pub const ROM: &[u8] = include_bytes!("../crates/esp/roms/esp32c3_rev3_rom.bin");
pub const FIRMWARE: &[u8] = include_bytes!("../crates/esp/roms/micropython-c3-v1.29.0.bin");

/// (leg, gpio) of every pin a script can use
pub const PINS: [(usize, u32); 13] = [(2, 0), (3, 1), (4, 2), (5, 3), (6, 4), (7, 5), (8, 6), (9, 7), (10, 8), (11, 9), (12, 10), (15, 20), (16, 21)];
/// going around the chip like its real pin numbers do
pub const LEGS: [&str; 20] = [
    "3V3", "EN", "IO0", "IO1", "IO2", "IO3", "IO4", "IO5", "IO6", "IO7", "IO8", "IO9", "IO10", "D-", "D+", "IO20", "IO21", "GND", "3V3", "GND",
];
/// both 3V3 and both GND legs are the same metal inside
pub const V33: [usize; 2] = [0, 18];
pub const GND: [usize; 2] = [17, 19];
pub const EN: usize = 1;
pub const DM: usize = 13;
pub const DP: usize = 14;
/// one per pin, then the whole chip
pub const DEATHS: usize = 14;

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
    /// a computer is on the other end of the data lines
    pub usb: bool,
    pub to_chip: Vec<u8>,
    pub from_chip: Vec<u8>,
    /// reset from the laptop
    pub reset: bool,
    pub powered: bool,
    /// volts on 3V3 and EN, to explain why it wont start
    pub v33: f32,
    pub en: f32,
    /// set when the flash changed, taken by the game
    pub flash: Option<Flash>,
    /// what burned out
    pub dead: Vec<bool>,
}

pub type Link = Arc<Mutex<Shared>>;

/// where the chip sits in the parts list
pub struct Wiring {
    load: usize,
    en: usize,
    dp: usize,
    pins: [usize; 13],
}

/// add a chip to the circuit, `nodes` in leg order
pub fn wire_up(parts: &mut Vec<Part>, nodes: &[Node]) -> Wiring {
    let (v33, gnd) = (nodes[V33[0]], nodes[GND[0]]);
    let mut add = |p: Part| {
        parts.push(p);
        parts.len() - 1
    };
    let mut drive = |leg: usize| add(Part::Drive { a: nodes[leg], b: gnd, volts: 0.0, ohms: OPEN });
    let (en, dp, pins) = (drive(EN), drive(DP), PINS.map(|p| drive(p.0)));
    let load = add(Part::Sink { a: v33, b: gnd, amps: 0.0 });
    // what the chip itself eats, and the bit of capacitance in there
    add(Part::Capacitor { a: v33, b: gnd, farads: 1e-6, esr: 0.05 });
    add(Part::Resistor { a: v33, b: gnd, ohms: 150.0 });
    // nothing inside pulls EN up, leave it open and it stays off
    add(Part::Resistor { a: nodes[EN], b: gnd, ohms: 1e6 });
    Wiring { load, en, dp, pins }
}

/// output resistance for the four drive strengths
const DRIVE_OHMS: [f64; 4] = [90.0, 50.0, 28.0, 16.0];
const PULL_OHMS: f64 = 45_000.0;
/// a pin pushed above the supply dumps into it through a tiny diode
const CLAMP_OHMS: f64 = 10.0;
/// that diode survives about this much, and an output about this much
const CLAMP_MAX: f64 = 0.03;
const PIN_MAX: f64 = 0.11;
/// the datasheet says 3.6, they take a bit more
const V_MAX: f64 = 4.0;

pub struct Board {
    chip: Chip,
    w: Wiring,
    link: Link,
    on: bool,
    good_for: f64,
    /// chip ticks owed, and when it was switched on
    owed: f64,
    until: u64,
    /// steps to sit still so the wires outside catch up
    hold: u8,
    v33: f64,
    en: f64,
    load: f64,
    dp: (f64, f64),
    want: [(f64, f64); 13],
    set: [(f64, f64); 13],
    clamped: [bool; 13],
    heat: [f64; 13],
    dead: [bool; 13],
    /// too many volts, and what that ends in
    fry: f64,
    fried: bool,
    high: u32,
    sync: f64,
    since_write: f64,
    dirty: bool,
}

impl Board {
    pub fn new(w: Wiring, flash: &Flash, link: Link) -> Self {
        let (dead, fried) = {
            let mut l = link.lock().unwrap();
            l.dead.resize(DEATHS, false);
            (std::array::from_fn(|i| l.dead[i]), l.dead[13])
        };
        Self {
            chip: Chip::new(ROM, &flash_image(flash)),
            w,
            link,
            on: false,
            good_for: 0.0,
            owed: 0.0,
            until: 0,
            hold: 0,
            v33: 0.0,
            en: 0.0,
            load: 0.0,
            dp: (0.0, OPEN),
            want: [(0.0, OPEN); 13],
            set: [(0.0, OPEN); 13],
            clamped: [false; 13],
            heat: [0.0; 13],
            dead,
            fry: 0.0,
            fried,
            high: 0,
            sync: 1.0,
            since_write: 0.0,
            dirty: false,
        }
    }

    fn power(&mut self, c: &mut Circuit, dt: f64) {
        self.v33 = c.across(self.w.load).unwrap_or(self.v33);
        self.en = c.across(self.w.en).unwrap_or(self.en);
        if !(-0.6..=V_MAX).contains(&self.v33) && !self.fried {
            self.fry += dt * if self.v33 < 0.0 { 1.0 } else { self.v33 - V_MAX + 0.1 };
            if self.fry > 0.02 {
                self.fried = true;
                self.on = false;
                self.link.lock().unwrap().dead[13] = true;
            }
        }
        // whatever the pins give away comes in through 3V3
        let out: f64 = (0..13)
            .filter(|i| self.set[*i].1 < OPEN && self.set[*i].0 > 1.0)
            .map(|i| (self.set[i].0 - c.across(self.w.pins[i]).unwrap_or(self.set[i].0)) / self.set[i].1)
            .sum();
        let out = if self.on { out.max(0.0) } else { 0.0 };
        if (out - self.load).abs() > 5e-4 {
            self.load = out;
            c.set_sink(self.w.load, out);
        }
        // brownout detector and the enable leg
        if self.on && (self.v33 < 2.6 || self.en < self.v33 * 0.25) {
            self.on = false;
            self.good_for = 0.0;
        } else if !self.on {
            let good = self.v33 > 2.95 && self.en > self.v33 * 0.75 && !self.fried;
            self.good_for = if good { self.good_for + dt } else { 0.0 };
            if self.good_for > 5e-4 {
                self.on = true;
                self.chip.power_on();
                self.until = self.chip.now();
            }
        }
        // a usb device says hello by pulling D+ up
        let dp = if self.on { (self.v33, 1500.0) } else { (0.0, OPEN) };
        if dp.1 != self.dp.1 || (dp.0 - self.dp.0).abs() > 0.01 {
            self.dp = dp;
            c.set_drive(self.w.dp, dp.0, dp.1);
        }
    }

    /// what the chip wants every pin to do
    fn read_pins(&mut self) {
        for (i, (_, gpio)) in PINS.into_iter().enumerate() {
            let p = self.chip.pin(gpio);
            let ohms = DRIVE_OHMS[p.strength as usize & 3];
            self.want[i] = match p.out {
                _ if self.dead[i] || self.fried => (0.0, OPEN),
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
        for (i, (_, gpio)) in PINS.into_iter().enumerate() {
            let bit = 1 << gpio;
            let part = self.w.pins[i];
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
        (l.v33, l.en) = (self.v33 as f32, self.en as f32);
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
        }
        let was_on = (self.on, self.good_for > 0.0);
        self.power(c, dt);
        if self.on && self.hold > 0 {
            // time stops for the chip, it runs a tiny bit slow instead of losing clock edges
            self.hold -= 1;
        } else if self.on {
            self.owed += dt * 1e6 * esp::TICKS_PER_US as f64;
            let whole = self.owed as u64;
            self.owed -= whole as f64;
            self.until += whole;
            self.chip.set_grain(whole);
            self.chip.run(self.until);
            if self.chip.take_edge() {
                self.until = self.chip.now();
                self.hold = 1;
            }
        }
        if self.chip.pins_moved() || was_on != (self.on, self.good_for > 0.0) || self.on && self.chip.has_pwm() {
            self.read_pins();
        }
        self.pins(c, dt);
    }
}

/// base64 per sector, without the empty end
pub mod flash {
    use super::Flash;
    use serde::Deserialize;
    use std::sync::Arc;
    use base64::Engine;
    use base64::engine::general_purpose::STANDARD as B64;

    pub fn serialize<S: serde::Serializer>(f: &Arc<Flash>, s: S) -> Result<S::Ok, S::Error> {
        s.collect_map(f.iter().map(|(k, v)| {
            let end = v.iter().rposition(|b| *b != 0xff).map_or(0, |i| i + 1);
            (k, B64.encode(&v[..end]))
        }))
    }

    pub fn deserialize<'d, D: serde::Deserializer<'d>>(d: D) -> Result<Arc<Flash>, D::Error> {
        let m = std::collections::BTreeMap::<u32, String>::deserialize(d)?;
        let sector = |s: String| {
            let mut v = B64.decode(s).unwrap_or_default();
            v.resize(4096, 0xff);
            v
        };
        Ok(Arc::new(m.into_iter().map(|(k, s)| (k, sector(s))).collect()))
    }
}

