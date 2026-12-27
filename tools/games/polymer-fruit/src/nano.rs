//! arduino nano: power, pins, usb and the reset button around the emulated atmega328p.
//! no graphics in here, it runs on the sim thread

use crate::c3::{Flash, Link};
use avr::Avr;
use sim::runner::Brain;
use sim::{Circuit, Node, OPEN, Part};

/// front row left to right, then the back row right to left. usb is on the left
pub const LEGS: [&str; 30] = [
    "13", "3V3", "REF", "A0", "A1", "A2", "A3", "A4", "A5", "A6", "A7", "5V", "RST", "GND", "VIN", "TX1", "RX0", "RST", "GND", "2", "3", "4", "5", "6", "7",
    "8", "9", "10", "11", "12",
];
pub const GNDS: [usize; 2] = [13, 18];
pub const RSTS: [usize; 2] = [12, 17];
const V33: usize = 1;
const REF: usize = 2;
const V5: usize = 11;
const VIN: usize = 14;

/// legs with a pin of the chip on them, and which one. a6 and a7 only measure
const PINS: [(usize, usize); 22] = [
    (16, 16), (15, 17), (19, 18), (20, 19), (21, 20), (22, 21), (23, 22), (24, 23), // d0 to d7
    (25, 0), (26, 1), (27, 2), (28, 3), (29, 4), (0, 5), // d8 to d13
    (3, 8), (4, 9), (5, 10), (6, 11), (7, 12), (8, 13), // a0 to a5
    (9, 30), (10, 31),
];
/// spot in PINS of the usb chips two wires and the led
const RX: usize = 0;
const LED: usize = 13;
/// the bits after the pins stand for the whole chip and the regulator
pub const DEATHS: usize = 24;
const CHIP: usize = 22;
const REG: usize = 23;

const SECTOR: usize = 4096;
/// eeprom comes after the program
const EE: u32 = 8;

/// what a new one runs, they all come with blink on them
pub const FRESH: &str = include_str!("../scripts/arduino/blink.hex");

pub const SKETCHES: [(&str, &str, &str, &str); 9] = [
    ("blink", "nothing, its on the board", include_str!("../scripts/arduino/blink.ino"), FRESH),
    ("fade", "led on 9", include_str!("../scripts/arduino/fade.ino"), include_str!("../scripts/arduino/fade.hex")),
    ("button", "button on 2", include_str!("../scripts/arduino/button.ino"), include_str!("../scripts/arduino/button.hex")),
    ("voltmeter", "pot on A0", include_str!("../scripts/arduino/voltmeter.ino"), include_str!("../scripts/arduino/voltmeter.hex")),
    ("distance", "trig on 9, echo on 10", include_str!("../scripts/arduino/distance.ino"), include_str!("../scripts/arduino/distance.hex")),
    ("parking sensor", "plus an active buzzer on 8", include_str!("../scripts/arduino/parking.ino"), include_str!("../scripts/arduino/parking.hex")),
    ("servo", "signal on 6", include_str!("../scripts/arduino/servo.ino"), include_str!("../scripts/arduino/servo.hex")),
    ("counter", "74hc595 on 10 11 13", include_str!("../scripts/arduino/counter.ino"), include_str!("../scripts/arduino/counter.hex")),
    ("oled", "sda on A4, scl on A5", include_str!("../scripts/arduino/oled.ino"), include_str!("../scripts/arduino/oled.hex")),
];

/// the sketch as it gets saved
pub fn pack(program: &[u8], eeprom: &[u8]) -> Flash {
    let sector = |s: &[u8]| {
        let mut s = s.to_vec();
        s.resize(SECTOR, 0xff);
        s
    };
    let mut f: Flash = program.chunks(SECTOR).enumerate().map(|(i, s)| (i as u32, sector(s))).collect();
    if eeprom.iter().any(|b| *b != 0xff) {
        f.insert(EE, sector(eeprom));
    }
    f
}

fn unpack(f: &Flash) -> (Vec<u8>, Vec<u8>) {
    if f.keys().all(|k| *k == EE) {
        let ee = f.get(&EE).map_or(vec![], |e| e[..avr::EEPROM].to_vec());
        return (avr::read_hex(FRESH).unwrap_or_default(), ee);
    }
    let mut p = vec![0xff; avr::FLASH];
    for (i, s) in f.range(..EE) {
        let at = *i as usize * SECTOR;
        p[at..at + SECTOR].copy_from_slice(&s[..SECTOR]);
    }
    (p, f.get(&EE).map_or(vec![], |e| e[..avr::EEPROM].to_vec()))
}

pub struct Wiring {
    usb: usize,
    reg: usize,
    v33: usize,
    load5: usize,
    load_vin: usize,
    aref: usize,
    reset: usize,
    pins: [Option<usize>; 22],
}

pub fn wire_up(parts: &mut Vec<Part>, n: &[Node], used: impl Fn(usize) -> bool) -> Wiring {
    let gnd = n[GNDS[0]];
    let mut add = |p: Part| {
        parts.push(p);
        parts.len() - 1
    };
    let open = |a: Node| Part::Drive { a, b: gnd, volts: 0.0, ohms: OPEN };
    let w = Wiring {
        usb: add(open(n[V5])),
        reg: add(open(n[V5])),
        v33: add(open(n[V33])),
        load5: add(Part::Sink { a: n[V5], b: gnd, amps: 0.0 }),
        load_vin: add(Part::Sink { a: n[VIN], b: gnd, amps: 0.0 }),
        aref: add(Part::Resistor { a: n[REF], b: gnd, ohms: 32e3 }),
        reset: add(open(n[RSTS[0]])),
        pins: std::array::from_fn(|i| used(PINS[i].0).then(|| add(open(n[PINS[i].0])))),
    };
    add(Part::Resistor { a: n[RSTS[0]], b: n[V5], ohms: 1e3 });
    add(Part::Capacitor { a: n[V5], b: gnd, farads: 10e-6, esr: 0.05 });
    add(Part::Capacitor { a: n[REF], b: gnd, farads: 100e-9, esr: 0.05 });
    // the chip, the usb chip and the power led
    add(Part::Resistor { a: n[V5], b: gnd, ohms: 220.0 });
    add(Part::Resistor { a: n[VIN], b: gnd, ohms: 100e3 });
    w
}

const PIN_OHMS: f64 = 25.0;
const PULL_OHMS: f64 = 35_000.0;
const CLAMP_OHMS: f64 = 10.0;
const CLAMP_MAX: f64 = 0.03;
/// 40 mA is the limit on paper, they take a good bit more before they go
const PIN_MAX: f64 = 0.1;

pub struct Board {
    chip: Avr,
    program: Vec<u8>,
    w: Wiring,
    link: Link,
    on: bool,
    good_for: f64,
    held: bool,
    owed: f64,
    until: u64,
    v5: f64,
    vin: f64,
    plugged: bool,
    supplies: [(f64, f64); 3],
    loads: [f64; 2],
    want: [(f64, f64); 22],
    set: [(f64, f64); 22],
    clamped: [bool; 22],
    heat: [f64; 22],
    dead: [bool; DEATHS],
    high: u32,
    led: f64,
    sync: f64,
    dirty: f64,
}

impl Board {
    pub fn new(w: Wiring, flash: &Flash, link: Link) -> Self {
        let (program, eeprom) = unpack(flash);
        let dead = {
            let l = link.lock().unwrap();
            std::array::from_fn(|i| l.dead.get(i) == Some(&true))
        };
        Self {
            chip: Avr::new(&program, &eeprom),
            program,
            w,
            link,
            on: false,
            good_for: 0.0,
            held: false,
            owed: 0.0,
            until: 0,
            v5: 0.0,
            vin: 0.0,
            plugged: false,
            supplies: [(0.0, OPEN); 3],
            loads: [0.0; 2],
            want: [(0.0, OPEN); 22],
            set: [(0.0, OPEN); 22],
            clamped: [false; 22],
            heat: [0.0; 22],
            dead,
            high: 0,
            led: 0.0,
            sync: 1.0,
            dirty: 0.0,
        }
    }

    fn kill(&mut self, i: usize) {
        self.dead[i] = true;
        self.link.lock().unwrap().dead[i] = true;
    }

    fn power(&mut self, c: &mut Circuit, dt: f64) {
        self.v5 = c.across(self.w.load5).unwrap_or(self.v5);
        self.vin = c.across(self.w.load_vin).unwrap_or(self.vin);
        let v5 = self.v5;
        if (v5 > 6.3 || v5 < -1.0) && !self.dead[CHIP] {
            self.kill(CHIP);
        }
        if (self.vin > 20.0 || self.vin < -1.0) && !self.dead[REG] {
            self.kill(REG);
        }
        // everything backs off past its limit and nothing can sink
        let limit = |goal: f64, ohms: f64, amps: f64| goal.min(v5.max(0.0) + amps * ohms).max(v5);
        let usb = if self.plugged { (limit(4.7, 0.25, 0.5), 0.25) } else { (0.0, OPEN) };
        let reg = if self.vin > 2.0 && !self.dead[REG] { (limit((self.vin - 1.1).min(5.0), 0.2, 0.8), 0.2) } else { (0.0, OPEN) };
        // 3.3 comes out of the usb chip, so theres none of it without a cable
        let v33 = if self.plugged { (3.3, 3.0) } else { (0.0, OPEN) };
        for (k, (part, goal)) in [(self.w.usb, usb), (self.w.reg, reg), (self.w.v33, v33)].into_iter().enumerate() {
            let was = self.supplies[k];
            if was.1 != goal.1 || (was.0 - goal.0).abs() > 0.001 {
                self.supplies[k] = goal;
                c.set_drive(part, goal.0, goal.1);
            }
        }
        // what goes out of the pins has to come in somewhere
        let out: f64 = (0..20).filter(|i| self.set[*i].1 < OPEN && self.set[*i].0 > 1.0).map(|i| (self.set[i].0 - self.volts(c, i)) / self.set[i].1).sum();
        let out = if self.on { out.max(0.0) } else { 0.0 };
        let through = if reg.1 < OPEN { ((reg.0 - v5) / reg.1).max(0.0) + 5e-3 } else { 0.0 };
        for (k, (part, amps)) in [(self.w.load5, out), (self.w.load_vin, through)].into_iter().enumerate() {
            if (self.loads[k] - amps).abs() > 5e-4 {
                self.loads[k] = amps;
                c.set_sink(part, amps);
            }
        }

        let reset = c.across(self.w.reset).unwrap_or(v5) < v5 * 0.2;
        if self.on && (v5 < 2.7 || self.dead[CHIP]) {
            self.on = false;
            self.good_for = 0.0;
        } else if !self.on && !self.dead[CHIP] {
            self.good_for = if v5 > 2.9 { self.good_for + dt } else { 0.0 };
            // the crystal needs a moment
            if self.good_for > 0.016 {
                self.on = true;
                self.chip.reset(true);
                self.until = self.chip.now();
            }
        } else if self.on && self.held != reset {
            self.chip.reset(false);
            self.until = self.chip.now();
        }
        self.held = reset;
    }

    fn volts(&self, c: &Circuit, i: usize) -> f64 {
        self.w.pins[i].and_then(|p| c.across(p)).unwrap_or(self.set[i].0)
    }

    fn read_pins(&mut self) {
        for i in 0..20 {
            let p = self.chip.pin(PINS[i].1);
            self.want[i] = match p.out {
                _ if self.dead[i] || self.dead[CHIP] => (0.0, OPEN),
                Some(true) if self.on => (self.v5, PIN_OHMS),
                Some(false) if self.on => (0.0, PIN_OHMS),
                // the usb chip keeps this one up when its quiet
                _ if i == RX && self.plugged => (self.v5, 1000.0),
                _ if self.on && p.pull_up => (self.v5, PULL_OHMS),
                _ => (0.0, OPEN),
            };
        }
    }

    fn pins(&mut self, c: &mut Circuit, dt: f64) {
        let mut high = self.high;
        for i in 0..22 {
            let bit = if i < 20 { 1 << PINS[i].1 } else { 0 };
            let mut goal = self.want[i];
            let Some(part) = self.w.pins[i] else {
                // nothing on it, so it reads whatever it does to itself
                high = if goal.0 > 1.0 { high | bit } else { high & !bit };
                if let Some(ch) = channel(i) {
                    self.chip.set_analog(ch, goal.0 as f32);
                }
                continue;
            };
            if let Some(v) = c.across(part) {
                if v > self.v5 * 0.6 && v > 0.8 {
                    high |= bit;
                } else if v < self.v5.max(1.0) * 0.3 {
                    high &= !bit;
                }
                if let Some(ch) = channel(i) {
                    self.chip.set_analog(ch, if self.dead[i] { 0.0 } else { v as f32 });
                }
                let amps = if self.set[i].1 < OPEN { (self.set[i].0 - v) / self.set[i].1 } else { 0.0 };
                self.clamped[i] = if self.clamped[i] { amps < 0.0 } else { v > self.v5 + 0.4 && goal.1 > 500.0 };
                let max = if self.clamped[i] { CLAMP_MAX } else { PIN_MAX };
                self.heat[i] += (amps * amps / (max * max) - self.heat[i]) * (dt / 0.05).min(1.0);
                if self.heat[i] > 1.0 && !self.dead[i] {
                    self.kill(i);
                    self.clamped[i] = false;
                    self.read_pins();
                    goal = (0.0, OPEN);
                }
            }
            if self.dead[i] {
                high &= !bit;
            } else if self.clamped[i] {
                goal = (self.v5 + 0.35, CLAMP_OHMS);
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
    fn talk(&mut self, c: &Circuit) {
        let link = self.link.clone();
        let mut l = link.lock().unwrap();
        self.plugged = l.usb;
        if let Some(p) = l.load.take() {
            // needs power to take a new program
            if self.on {
                self.program = p;
                self.chip.load(&self.program);
                self.until = self.chip.now();
                l.flash = Some(pack(&self.program, self.chip.eeprom()));
            }
        }
        let send = std::mem::take(&mut l.to_chip);
        let got = self.chip.serial_take();
        if self.on && l.usb {
            self.chip.serial_send(&send);
            l.from_chip.extend(got);
        }
        if std::mem::take(&mut l.reset) && self.on {
            self.chip.reset(false);
        }
        l.powered = self.on;
        l.led = (self.led / self.sync) as f32;
        if self.chip.eeprom_changed() {
            self.dirty = 0.1;
        } else if self.dirty > 0.0 {
            self.dirty -= self.sync;
            if self.dirty <= 0.0 {
                l.flash = Some(pack(&self.program, self.chip.eeprom()));
            }
        }
        let aref = c.across(self.w.aref).unwrap_or(0.0);
        self.chip.set_reference(self.v5 as f32, aref as f32);
        self.chip.set_grain((c.dt() * avr::HZ).round() as u64);
    }
}

/// names of the pins that burned out
pub fn dead_pins(dead: &[bool]) -> impl Iterator<Item = &'static str> {
    PINS.iter().zip(dead).filter(|p| *p.1).map(|p| LEGS[p.0.0])
}

/// analog channel of a spot in PINS
fn channel(i: usize) -> Option<usize> {
    i.checked_sub(14)
}

impl Brain for Board {
    fn step(&mut self, c: &mut Circuit) {
        let dt = c.dt();
        self.sync += dt;
        if self.sync >= 1e-3 {
            self.talk(c);
            (self.sync, self.led) = (0.0, 0.0);
            self.read_pins();
        }
        let was = self.on;
        self.power(c, dt);
        if self.on && !self.held {
            self.owed += dt * avr::HZ;
            let whole = self.owed as u64;
            self.owed -= whole as f64;
            self.until += whole;
            self.chip.run(self.until);
        }
        if was != self.on || self.chip.pins_moved() {
            self.read_pins();
        }
        self.pins(c, dt);
        if self.on && self.want[LED].0 > 1.0 && self.want[LED].1 == PIN_OHMS {
            self.led += dt;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::parts::Kind;
    use crate::{gadgets, oled};

    #[test]
    #[ignore = "makes the hex files, run it after changing a sketch"]
    fn build_examples() {
        let tools = avr::sketch::Tools::find().expect("arduino");
        for f in std::fs::read_dir("scripts/arduino").unwrap().flatten().map(|f| f.path()).filter(|p| p.extension().is_some_and(|e| e == "ino")) {
            let hex = tools.build(&std::fs::read_to_string(&f).unwrap(), &std::env::temp_dir().join("polymer-examples")).unwrap_or_else(|e| panic!("{} {e:?}", f.display()));
            std::fs::write(f.with_extension("hex"), hex).unwrap();
        }
    }

    struct Desk {
        c: Circuit,
        b: Board,
        more: Vec<Box<dyn Brain>>,
        link: Link,
        text: String,
    }

    fn node(leg: usize) -> usize {
        match leg {
            13 | 18 => 0,
            17 => 13,
            l => l + 1,
        }
    }

    fn leg(name: &str) -> usize {
        node(LEGS.iter().position(|l| *l == name).unwrap())
    }

    impl Desk {
        fn new(sketch: &str, dt: f64, mut parts: Vec<Part>, usb: bool, more: impl FnOnce(&mut Vec<Part>) -> Vec<Box<dyn Brain>>) -> Self {
            let n: Vec<usize> = (0..30).map(node).collect();
            let w = wire_up(&mut parts, &n, |_| true);
            let more = more(&mut parts);
            let link = Link::default();
            {
                let mut l = link.lock().unwrap();
                l.usb = usb;
                l.dead = vec![false; DEATHS];
            }
            let hex = SKETCHES.iter().find(|s| s.0 == sketch).unwrap().3;
            let flash = pack(&avr::read_hex(hex).unwrap(), &[]);
            Self { c: Circuit::new(50, parts, dt), b: Board::new(w, &flash, link.clone()), more, link, text: String::new() }
        }

        fn ms(&mut self, n: usize) {
            for _ in 0..(n as f64 * 1e-3 / self.c.dt()) as usize {
                self.c.step();
                self.b.step(&mut self.c);
                self.more.iter_mut().for_each(|m| m.step(&mut self.c));
            }
            let got = std::mem::take(&mut self.link.lock().unwrap().from_chip);
            self.text += &String::from_utf8_lossy(&got);
        }

        fn v(&self, name: &str) -> f64 {
            self.c.node_voltages()[leg(name)]
        }
    }

    #[test]
    fn blinks_on_usb_or_a_battery() {
        let mut d = Desk::new("blink", 1e-6, vec![], true, |_| vec![]);
        d.ms(200);
        assert!((4.5..4.8).contains(&d.v("5V")) && (3.2..3.4).contains(&d.v("3V3")), "{} {}", d.v("5V"), d.v("3V3"));
        assert!(d.v("13") > 4.4 && d.link.lock().unwrap().led > 0.9);
        d.ms(500);
        assert!(d.v("13") < 0.1);
        let mut d = Desk::new("blink", 1e-6, vec![Part::Supply { pos: leg("VIN"), neg: 0, volts: 9.0, amps: 1.0 }], false, |_| vec![]);
        d.ms(200);
        assert!((4.9..5.05).contains(&d.v("5V")) && d.v("3V3") < 0.1 && d.v("13") > 4.7);
        // 12 V into the 5 V pin is how they die
        let mut d = Desk::new("blink", 1e-6, vec![Part::Supply { pos: leg("5V"), neg: 0, volts: 12.0, amps: 1.0 }], false, |_| vec![]);
        d.ms(50);
        assert!(d.link.lock().unwrap().dead[CHIP] && d.v("13") < 0.1);
    }

    #[test]
    fn measures_things() {
        let pot = Part::Pot { a: 0, w: leg("A0"), b: leg("5V"), ohms: 10e3, pos: 0.4 };
        let mut d = Desk::new("voltmeter", 1e-6, vec![pot], true, |_| vec![]);
        d.ms(250);
        assert!(d.text.starts_with("2.00 V ###") || d.text.starts_with("1.99 V ###"), "{}", d.text);

        let link = gadgets::Link::default();
        link.lock().unwrap().dist = Some(123.0);
        let l = link.clone();
        let mut d = Desk::new("distance", 1e-6, vec![], true, |p| vec![gadgets::wire_up(Kind::Sonar, p, &[leg("5V"), leg("9"), leg("10"), 0], l)]);
        d.ms(300);
        let cm: f64 = d.text.lines().nth(1).and_then(|l| l.split(' ').next()?.parse().ok()).unwrap_or_else(|| panic!("{}", d.text));
        assert!((cm - 12.3).abs() < 0.4, "{cm}");
    }

    #[test]
    fn drives_servo_chip_and_screen() {
        let link = gadgets::Link::default();
        let l = link.clone();
        let mut d = Desk::new("servo", 1e-6, vec![], true, |p| vec![gadgets::wire_up(Kind::Servo, p, &[0, leg("5V"), leg("6")], l)]);
        d.ms(1300);
        let angle = link.lock().unwrap().angle;
        assert!((angle - 90.0).abs() < 4.0, "{angle}");

        // qb to qh, gnd, qh', srclr, srclk, rclk, oe, ser, qa, vcc
        let q: Vec<usize> = (40..48).collect();
        let n = [q[1], q[2], q[3], q[4], q[5], q[6], q[7], 0, 48, leg("5V"), leg("13"), leg("10"), 0, leg("11"), q[0], leg("5V")];
        let loads = q.iter().map(|q| Part::Resistor { a: *q, b: 0, ohms: 10e3 }).collect();
        let mut d = Desk::new("counter", 2e-6, loads, true, |p| vec![gadgets::wire_up(Kind::Logic(595), p, &n, gadgets::Link::default())]);
        let read = |d: &Desk| q.iter().enumerate().map(|(i, q)| ((d.c.node_voltages()[*q] > 2.5) as u32) << i).sum::<u32>();
        d.ms(500);
        let a = read(&d);
        d.ms(361);
        assert_eq!((a > 1, read(&d) - a), (true, 3));

        // the sim takes bigger steps on slow pcs
        for dt in [1e-6, 2e-6, 4e-6] {
            let glass = oled::Link::default();
            let g = glass.clone();
            let mut d = Desk::new("oled", dt, vec![], true, |p| {
                let w = oled::wire_up(p, &[0, leg("5V"), leg("A5"), leg("A4")]);
                vec![Box::new(oled::Oled::new(w, g))]
            });
            d.ms(2000);
            let g = glass.lock().unwrap();
            let lit: u32 = g.rows.iter().map(|r| r.count_ones()).sum();
            // a frame around it and one ball
            assert!(g.rows[0].count_ones() == 128 && g.rows[63].count_ones() == 128 && (480..560).contains(&lit), "{lit}");
        }
    }
}
