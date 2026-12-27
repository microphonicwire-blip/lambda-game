//! parts that do something by themselves: passive buzzers, 555, logic chips, the regulator and the usb port.
//! no graphics in here, they run on the sim thread and only see voltages

use crate::parts::Kind;
use sim::runner::Brain;
use sim::{Circuit, Node, OPEN, Part};
use std::sync::{Arc, Mutex};

/// what the game and the part tell each other
#[derive(Default, Clone, Debug)]
pub struct Gauge {
    /// what a passive buzzer sounds like right now
    pub hz: f32,
    pub loud: f32,
    pub dead: bool,
    /// overvoltage protector is letting power through, or stopped it
    pub on: bool,
    pub tripped: bool,
    /// whats plugged into a usb port
    pub cable: Cable,
    /// volts on VBUS
    pub vbus: f32,
}

#[derive(Default, Clone, Copy, Debug, PartialEq)]
pub enum Cable {
    #[default]
    None,
    /// a to c, always has power on it
    A,
    /// c to c, waits for a resistor on CC
    C,
}

pub type Link = Arc<Mutex<Gauge>>;

/// add its parts to the circuit
pub fn wire_up(kind: Kind, parts: &mut Vec<Part>, n: &[Node], link: Link) -> Box<dyn Brain> {
    let mut add = |p: Part| {
        parts.push(p);
        parts.len() - 1
    };
    let leg = |name: &str| n[kind.leg_names().iter().position(|l| *l == name).unwrap()];
    let dead = link.lock().unwrap().dead;
    match kind {
        Kind::Passive => {
            let ohms = if dead { 1e9 } else { BUZZ_OHMS };
            let coil = add(Part::Coil { a: n[0], b: n[1], henry: 1e-3, ohms, emf: 0.0, amps: 0.0 });
            Box::new(Passive { coil, link, dead, hi: 0.0, lo: 0.0, up: false, edges: 0, since: 0.0, quiet: 1.0, heat: 0.0 })
        }
        Kind::Fuse(rated) => {
            // drops about 0.15 V at its rating. a coil because those know their own current
            let ohms = if dead { 1e9 } else { 0.15 / rated };
            let wire = add(Part::Coil { a: n[0], b: n[1], henry: 1e-8, ohms, emf: 0.0, amps: 0.0 });
            Box::new(Fuse { wire, rated, link, dead, heat: 0.0 })
        }
        Kind::Guard(limit, wait) => {
            let (vin, gnd, out) = (n[0], n[1], n[2]);
            let g = Guard {
                sense: add(Part::Drive { a: vin, b: gnd, volts: 0.0, ohms: 100e3 }),
                gate: add(Part::Switch { a: vin, b: out, closed: false }),
                limit,
                wait,
                link,
                on: false,
                over: 0.0,
                left: START,
                tripped: false,
            };
            // the chip and its led
            add(Part::Resistor { a: vin, b: gnd, ohms: 4.7e3 });
            add(Part::Capacitor { a: out, b: gnd, farads: 100e-9, esr: 0.1 });
            // motors kick back when they get cut off
            add(Part::Diode { a: gnd, k: out, d: Kind::Diode.diode().unwrap() });
            Box::new(g)
        }
        Kind::Timer => {
            let (vcc, gnd) = (leg("VCC"), leg("GND"));
            let mut drive = |a: Node| add(Part::Drive { a, b: gnd, volts: 0.0, ohms: OPEN });
            let t = Timer {
                cv: drive(leg("CV")),
                trig: drive(leg("TRIG")),
                thr: drive(leg("THR")),
                reset: drive(leg("RESET")),
                out: drive(leg("OUT")),
                dis: drive(leg("DIS")),
                load: add(Part::Sink { a: vcc, b: gnd, amps: 0.0 }),
                link,
                dead,
                high: false,
                set: (0.0, OPEN),
                amps: 0.0,
                heat: 0.0,
            };
            // the three 5k resistors its named after
            add(Part::Resistor { a: vcc, b: leg("CV"), ohms: 5e3 });
            add(Part::Resistor { a: leg("CV"), b: gnd, ohms: 10e3 });
            Box::new(t)
        }
        Kind::Reg => {
            let gnd = leg("GND");
            // some real ones need a capacitor here to be stable, this brings its own
            let r = Reg {
                input: add(Part::Sink { a: leg("IN"), b: gnd, amps: 0.0 }),
                out: add(Part::Drive { a: leg("OUT"), b: gnd, volts: 0.0, ohms: OPEN }),
                link,
                dead,
                hot: false,
                heat: 0.0,
                set: (0.0, OPEN),
                amps: 0.0,
            };
            add(Part::Capacitor { a: leg("OUT"), b: gnd, farads: 10e-6, esr: 0.05 });
            add(Part::Capacitor { a: leg("IN"), b: gnd, farads: 1e-6, esr: 0.05 });
            Box::new(r)
        }
        Kind::Usb => {
            let gnd = leg("GND");
            let mut drive = |a: Node| add(Part::Drive { a, b: gnd, volts: 0.0, ohms: OPEN });
            let (vbus, cc) = (drive(leg("VBUS")), [drive(leg("CC1")), drive(leg("CC2"))]);
            // the computer holds both data lines low so it notices someone pulling one up
            for l in ["D+", "D-"] {
                add(Part::Resistor { a: leg(l), b: gnd, ohms: 15e3 });
            }
            add(Part::Capacitor { a: leg("VBUS"), b: gnd, farads: 1e-6, esr: 0.05 });
            Box::new(Port { vbus, cc, link, cable: Cable::None, set: [(0.0, OPEN); 3], since: 1.0, agreed: 0.0 })
        }
        Kind::Logic(number) => {
            let legs = kind.leg_names();
            let (vcc, gnd) = (leg("VCC"), leg("GND"));
            let pins: Vec<Option<usize>> = legs
                .iter()
                .zip(n)
                .map(|(name, a)| (!matches!(*name, "VCC" | "GND")).then(|| add(Part::Drive { a: *a, b: gnd, volts: 0.0, ohms: OPEN })))
                .collect();
            let l = Logic {
                load: add(Part::Sink { a: vcc, b: gnd, amps: 0.0 }),
                outs: legs.iter().map(|n| n.contains('Y') || n.starts_with('Q')).collect(),
                number,
                read: vec![false; legs.len()],
                set: vec![(0.0, OPEN); legs.len()],
                pins,
                shift: Shift::default(),
                link,
                dead,
                on: false,
                amps: 0.0,
                heat: 0.0,
            };
            add(Part::Capacitor { a: vcc, b: gnd, farads: 50e-12, esr: 10.0 });
            Box::new(l)
        }
        _ => unreachable!("{kind:?} has no brain"),
    }
}

/// only bother the circuit when it really changed
fn set_load(c: &mut Circuit, part: usize, now: &mut f64, amps: f64) {
    if (amps - *now).abs() > 1e-4 + now.abs() * 0.02 {
        *now = amps;
        c.set_sink(part, amps);
    }
}

fn set_pin(c: &mut Circuit, part: usize, now: &mut (f64, f64), want: (f64, f64)) {
    if now.1 != want.1 || (now.0 - want.0).abs() > 0.005 {
        *now = want;
        c.set_drive(part, want.0, want.1);
    }
}

/// the wire in it. fine forever at its rating, half a second at double, about 15 ms at ten times
struct Fuse {
    wire: usize,
    rated: f64,
    link: Link,
    dead: bool,
    heat: f64,
}

impl Brain for Fuse {
    fn step(&mut self, c: &mut Circuit) {
        let Part::Coil { amps, .. } = c.parts[self.wire] else { return };
        let load = amps / self.rated;
        self.heat += (load * load - self.heat) * (c.dt() / 0.6).min(1.0);
        if self.heat > 2.25 && !self.dead {
            self.dead = true;
            self.link.lock().unwrap().dead = true;
            if let Part::Coil { ohms, amps, .. } = &mut c.parts[self.wire] {
                (*ohms, *amps) = (1e9, 0.0);
            }
            c.set_dt(c.dt());
        }
    }
}

/// how long the voltage has to look fine before it switches on the first time
const START: f64 = 0.02;

/// overvoltage protector that reconnects by itself
struct Guard {
    sense: usize,
    gate: usize,
    limit: f64,
    wait: f64,
    link: Link,
    on: bool,
    /// how long its been too much
    over: f64,
    /// until it switches on
    left: f64,
    tripped: bool,
}

impl Brain for Guard {
    fn step(&mut self, c: &mut Circuit) {
        let dt = c.dt();
        let v = c.across(self.sense).unwrap_or(0.0);
        let powered = v > if self.on { 2.0 } else { 2.3 };
        self.over = if v >= self.limit { self.over + dt } else { 0.0 };
        let was = (self.on, self.tripped);
        if !powered {
            // forgets everything without power
            (self.on, self.tripped, self.left) = (false, false, START);
        } else if self.over > 0.0 {
            // two microseconds, so a bit of noise doesnt trip it
            if !self.on || self.over >= 2e-6 {
                self.tripped = true;
                self.on = false;
                self.left = self.wait;
            }
        } else if !self.on {
            self.left -= dt;
            if self.left <= 0.0 {
                (self.on, self.tripped) = (true, false);
            }
        }
        if was.0 != self.on {
            c.set_switch(self.gate, self.on);
        }
        let mut l = self.link.lock().unwrap();
        (l.on, l.tripped) = (self.on, self.tripped);
    }
}

/// a source that backs off past its current limit and never sinks
fn limit(goal: f64, seen: f64, ohms: f64, amps: f64) -> f64 {
    goal.min(seen.max(0.0) + amps * ohms).max(seen)
}

/// ld1117v33
struct Reg {
    input: usize,
    out: usize,
    link: Link,
    dead: bool,
    /// too hot, takes a break
    hot: bool,
    /// degrees above the room
    heat: f64,
    set: (f64, f64),
    amps: f64,
}

impl Brain for Reg {
    fn step(&mut self, c: &mut Circuit) {
        let (vin, vout) = (c.across(self.input).unwrap_or(0.0), c.across(self.out).unwrap_or(0.0));
        if !(-1.0..=17.0).contains(&vin) && !self.dead {
            self.dead = true;
            self.link.lock().unwrap().dead = true;
        }
        let amps = if self.set.1 < OPEN { ((self.set.0 - vout) / self.set.1).max(0.0) } else { 0.0 };
        // 50 degrees per watt without a heatsink
        self.heat += ((vin - vout).max(0.0) * amps * 50.0 - self.heat) * c.dt() / 4.0;
        self.hot = if self.hot { self.heat > 95.0 } else { self.heat > 125.0 };
        let on = !self.dead && !self.hot && vin > 1.8;
        let want = if on { (limit((vin - 1.0).clamp(0.0, 3.3), vout, 0.1, 0.95), 0.1) } else { (0.0, OPEN) };
        if self.set.1 != want.1 || (self.set.0 - want.0).abs() > 0.001 {
            self.set = want;
            c.set_drive(self.out, want.0, want.1);
        }
        set_load(c, self.input, &mut self.amps, if on { amps + 0.005 } else { 0.0 });
    }
}

/// usb-c port, what comes out depends on the cable
struct Port {
    vbus: usize,
    cc: [usize; 2],
    link: Link,
    cable: Cable,
    set: [(f64, f64); 3],
    since: f64,
    /// how long CC has looked right
    agreed: f64,
}

impl Brain for Port {
    fn step(&mut self, c: &mut Circuit) {
        self.since += c.dt();
        let seen = c.across(self.vbus).unwrap_or(0.0);
        if self.since > 1e-3 {
            self.since = 0.0;
            let mut l = self.link.lock().unwrap();
            self.cable = l.cable;
            l.vbus = seen as f32;
        }
        // the other end offers 5 V through 22k, 5.1k to ground says yes please
        let offer = if self.cable == Cable::C { (5.0, 22e3) } else { (0.0, OPEN) };
        let ok = self.cc.iter().any(|p| c.across(*p).is_some_and(|v| (0.25..2.04).contains(&v)));
        self.agreed = if self.cable == Cable::C && self.set[1].1 < OPEN && ok { self.agreed + c.dt() } else { 0.0 };
        let on = self.cable == Cable::A || self.agreed > 2e-3;
        let vbus = if on { (limit(5.0, seen, 0.2, 0.95), 0.2) } else { (0.0, OPEN) };
        for (i, (p, want)) in [(self.vbus, vbus), (self.cc[0], offer), (self.cc[1], offer)].into_iter().enumerate() {
            if self.set[i].1 != want.1 || (self.set[i].0 - want.0).abs() > 0.001 {
                self.set[i] = want;
                c.set_drive(p, want.0, want.1);
            }
        }
    }
}

const BUZZ_OHMS: f64 = 42.0;

/// magnetic buzzer without the electronics. the plate follows the current, so steady current is silent
struct Passive {
    coil: usize,
    link: Link,
    dead: bool,
    /// highest and lowest current lately
    hi: f64,
    lo: f64,
    up: bool,
    edges: u32,
    since: f64,
    quiet: f64,
    heat: f64,
}

impl Brain for Passive {
    fn step(&mut self, c: &mut Circuit) {
        let dt = c.dt();
        let Part::Coil { amps, .. } = c.parts[self.coil] else { return };
        let fade = dt / 0.03;
        self.hi = amps.max(self.hi + (amps - self.hi) * fade);
        self.lo = amps.min(self.lo + (amps - self.lo) * fade);
        let (swing, mid) = (self.hi - self.lo, (self.hi + self.lo) * 0.5);
        self.since += dt;
        self.quiet += dt;
        self.heat += (amps * amps * BUZZ_OHMS - self.heat) * dt / 2.0;
        if self.up && amps < mid - swing * 0.15 {
            self.up = false;
        } else if !self.up && amps > mid + swing * 0.15 && swing > 1e-3 {
            self.up = true;
            if self.quiet > 0.06 {
                // first one after silence, start counting here
                (self.edges, self.since) = (0, 0.0);
            } else {
                self.edges += 1;
            }
            self.quiet = 0.0;
            // a few cycles at once so the pitch doesnt wobble
            if self.edges > 0 && self.since > 0.008 {
                let hz = self.edges as f64 / self.since;
                // they are loudest around 2.4 kHz
                let off = (hz / 2400.0).ln();
                let loud = (swing / 0.08).min(1.2) / (1.0 + off * off * 0.4);
                let mut l = self.link.lock().unwrap();
                (l.hz, l.loud) = (hz as f32, loud as f32);
                (self.edges, self.since) = (0, 0.0);
            }
        }
        if self.quiet > 0.06 && self.quiet - dt <= 0.06 {
            self.link.lock().unwrap().loud = 0.0;
        }
        if self.heat > 1.0 && !self.dead {
            self.dead = true;
            let mut l = self.link.lock().unwrap();
            (l.dead, l.loud) = (true, 0.0);
            if let Part::Coil { ohms, amps, .. } = &mut c.parts[self.coil] {
                (*ohms, *amps) = (1e9, 0.0);
            }
            c.set_dt(dt);
        }
    }
}

/// ne555, the old bipolar one
struct Timer {
    load: usize,
    cv: usize,
    trig: usize,
    thr: usize,
    reset: usize,
    out: usize,
    dis: usize,
    link: Link,
    dead: bool,
    high: bool,
    set: (f64, f64),
    amps: f64,
    heat: f64,
}

impl Brain for Timer {
    fn step(&mut self, c: &mut Circuit) {
        let v = c.across(self.load).unwrap_or(0.0);
        if (v > 18.5 || self.heat > 1.0) && !self.dead {
            self.dead = true;
            self.link.lock().unwrap().dead = true;
        }
        if self.dead || v < 3.0 {
            if self.set.1 < OPEN {
                c.set_drive(self.dis, 0.0, OPEN);
            }
            self.high = false;
            set_load(c, self.load, &mut self.amps, 0.0);
            return set_pin(c, self.out, &mut self.set, (0.0, OPEN));
        }
        let at = |p: usize| c.across(p).unwrap_or(0.0);
        let (cv, trig, thr, reset) = (at(self.cv), at(self.trig), at(self.thr), at(self.reset));
        let out = at(self.out);
        // trigger wins over threshold, reset wins over everything
        let was = self.high;
        if thr > cv {
            self.high = false;
        }
        if trig < cv * 0.5 {
            self.high = true;
        }
        if reset < 0.7 {
            self.high = false;
        }
        if self.high != was || self.set.1 >= OPEN {
            c.set_drive(self.dis, 0.08, if self.high { OPEN } else { 12.0 });
        }
        let want = (if self.high { (v - 1.3).max(0.0) } else { 0.06 }, 9.0);
        let amps = if self.set.1 < OPEN { (self.set.0 - out) / self.set.1 } else { 0.0 };
        // 200 mA is the limit
        self.heat += ((amps / 0.3).powi(2) - self.heat) * c.dt() / 0.2;
        set_pin(c, self.out, &mut self.set, want);
        set_load(c, self.load, &mut self.amps, v / 5.0 * 0.0025 + if self.high { amps.max(0.0) } else { 0.0 });
    }
}

/// 74hc595 insides
#[derive(Default)]
struct Shift {
    bits: u8,
    latch: u8,
}

/// 74hc chips
struct Logic {
    number: u16,
    load: usize,
    /// None for the power legs
    pins: Vec<Option<usize>>,
    outs: Vec<bool>,
    read: Vec<bool>,
    set: Vec<(f64, f64)>,
    shift: Shift,
    link: Link,
    dead: bool,
    on: bool,
    amps: f64,
    heat: f64,
}

/// every 74hc we have
pub const LOGIC: [u16; 8] = [0, 2, 4, 8, 14, 32, 86, 595];

pub fn logic_legs(number: u16) -> &'static [&'static str] {
    match number {
        2 => &["1Y", "1A", "1B", "2Y", "2A", "2B", "GND", "3A", "3B", "3Y", "4A", "4B", "4Y", "VCC"],
        4 | 14 => &["1A", "1Y", "2A", "2Y", "3A", "3Y", "GND", "4Y", "4A", "5Y", "5A", "6Y", "6A", "VCC"],
        595 => &["QB", "QC", "QD", "QE", "QF", "QG", "QH", "GND", "QH'", "clear", "clock", "latch", "OE", "data", "QA", "VCC"],
        _ => &["1A", "1B", "1Y", "2A", "2B", "2Y", "GND", "3Y", "3A", "3B", "4Y", "4A", "4B", "VCC"],
    }
}

impl Logic {
    /// what an output leg should be, None lets go of it
    fn out(&self, i: usize) -> Option<bool> {
        let legs = logic_legs(self.number);
        let get = |name: &[u8]| self.read[legs.iter().position(|l| l.as_bytes() == name).unwrap()];
        let name = legs[i].as_bytes();
        if self.number == 595 {
            if legs[i] == "QH'" {
                return Some(self.shift.bits >> 7 == 1);
            }
            return (!get(b"OE")).then(|| self.shift.latch >> (name[1] - b'A') & 1 == 1);
        }
        let a = get(&[name[0], b'A']);
        if matches!(self.number, 4 | 14) {
            return Some(!a);
        }
        let b = get(&[name[0], b'B']);
        Some(match self.number {
            0 => !(a && b),
            2 => !(a || b),
            8 => a && b,
            32 => a || b,
            _ => a != b,
        })
    }
}

impl Brain for Logic {
    fn step(&mut self, c: &mut Circuit) {
        let v = c.across(self.load).unwrap_or(0.0);
        if (!(-1.0..=7.0).contains(&v) || self.heat > 1.0) && !self.dead {
            self.dead = true;
            self.link.lock().unwrap().dead = true;
        }
        let on = v > 1.8 && !self.dead;
        if !on {
            if self.on {
                self.on = false;
                self.shift = Shift::default();
                for i in 0..self.pins.len() {
                    if let Some(p) = self.pins[i] {
                        set_pin(c, p, &mut self.set[i], (0.0, OPEN));
                    }
                }
                set_load(c, self.load, &mut self.amps, 0.0);
            }
            return;
        }
        // hct would be lower, these want 70 percent. the 14 is the one with real hysteresis
        let (lo, hi) = if self.number == 14 { (0.36, 0.58) } else { (0.46, 0.54) };
        let was = std::mem::replace(&mut self.on, true);
        let mut edges = 0u32;
        for (i, p) in self.pins.iter().enumerate() {
            if let (Some(p), false) = (p, self.outs[i]) {
                let x = c.across(*p).unwrap_or(0.0) / v;
                let new = if self.read[i] { x > lo } else { x > hi };
                if new && !self.read[i] && was {
                    edges |= 1 << i;
                }
                self.read[i] = new;
            }
        }
        if self.number == 595 {
            // legs 10 to 14: clear, clock, latch, OE, data
            if edges >> 11 & 1 == 1 {
                self.shift.latch = self.shift.bits;
            }
            if edges >> 10 & 1 == 1 {
                self.shift.bits = self.shift.bits << 1 | self.read[13] as u8;
            }
            if !self.read[9] {
                self.shift.bits = 0;
            }
        }
        let (mut total, mut hot) = (20e-6, 0.0f64);
        for i in 0..self.pins.len() {
            let (Some(p), true) = (self.pins[i], self.outs[i]) else { continue };
            if self.set[i].1 < OPEN {
                let amps = (self.set[i].0 - c.across(p).unwrap_or(self.set[i].0)) / self.set[i].1;
                hot = hot.max((amps / 0.06).powi(2));
                if self.set[i].0 > 1.0 {
                    total += amps.max(0.0);
                }
            }
            let want = match self.out(i) {
                Some(high) => (if high { v } else { 0.0 }, 45.0),
                None => (0.0, OPEN),
            };
            set_pin(c, p, &mut self.set[i], want);
        }
        self.heat += (hot - self.heat) * c.dt() / 0.5;
        set_load(c, self.load, &mut self.amps, total);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Rig {
        c: Circuit,
        b: Box<dyn Brain>,
        link: Link,
    }

    impl Rig {
        /// node 1 is 5 V, its legs go wherever `n` says
        fn new(kind: Kind, n: &[Node], nodes: usize, more: Vec<Part>) -> Self {
            let link = Link::default();
            let mut parts = vec![Part::Supply { pos: 1, neg: 0, volts: 5.0, amps: 2.0 }];
            parts.extend(more);
            let b = wire_up(kind, &mut parts, n, link.clone());
            Self { c: Circuit::new(nodes, parts, 1e-6), b, link }
        }

        fn us(&mut self, n: u32) {
            for _ in 0..n {
                self.c.step();
                self.b.step(&mut self.c);
            }
        }

        fn volts(&self, n: usize) -> f64 {
            self.c.node_voltages()[n]
        }
    }

    #[test]
    fn fuse_blows_when_it_should() {
        // through 1 ohm, the supply goes to 2 A
        for (rated, blows, from, to) in [(5.0, false, 0, 0), (1.9, false, 0, 0), (1.0, true, 300_000, 900_000), (0.2, true, 5_000, 25_000)] {
            let mut r = Rig::new(Kind::Fuse(rated), &[1, 2], 3, vec![Part::Resistor { a: 2, b: 0, ohms: 1.0 }]);
            let mut t = 0;
            while t < 3_000_000 && !r.link.lock().unwrap().dead {
                r.us(1000);
                t += 1000;
            }
            assert_eq!(r.link.lock().unwrap().dead, blows, "{rated}");
            if blows {
                assert!((from..to).contains(&t), "{rated} {t}");
                r.us(1000);
                assert!(r.volts(2) < 0.01);
            }
        }
    }

    #[test]
    fn guard_cuts_off_and_comes_back() {
        let mut r = Rig::new(Kind::Guard(5.5, 0.5), &[1, 0, 2], 3, vec![Part::Resistor { a: 2, b: 0, ohms: 100.0 }]);
        r.us(30_000);
        assert!(r.volts(2) > 4.9, "{}", r.volts(2));
        r.c.set_supply(0, 9.0, 2.0);
        r.us(5);
        assert!(!r.link.lock().unwrap().on);
        r.us(100);
        assert!(r.volts(2) < 0.1, "{}", r.volts(2));
        // still too much, so it stays off
        r.us(700_000);
        assert!(r.volts(2) < 0.1 && r.link.lock().unwrap().tripped);
        r.c.set_supply(0, 5.0, 2.0);
        r.us(490_000);
        assert!(r.volts(2) < 0.1);
        r.us(20_000);
        assert!(r.volts(2) > 4.9 && !r.link.lock().unwrap().tripped);
    }

    #[test]
    fn passive_buzzer_plays_what_it_gets() {
        let pin = Part::Drive { a: 2, b: 0, volts: 0.0, ohms: 25.0 };
        let mut r = Rig::new(Kind::Passive, &[2, 0], 3, vec![pin]);
        let tone = |r: &mut Rig, half: u32, n: u32| {
            for i in 0..n {
                r.c.set_drive(1, if i % 2 == 0 { 5.0 } else { 0.0 }, 25.0);
                r.us(half);
            }
            let l = r.link.lock().unwrap();
            (l.hz, l.loud)
        };
        for half in [250, 1136] {
            let (hz, loud) = tone(&mut r, half, 100_000 / half);
            let want = 500_000.0 / half as f32;
            assert!((hz - want).abs() < want * 0.02 && loud > 0.2, "{hz} {want} {loud}");
        }
        // steady power makes no sound
        r.c.set_drive(1, 5.0, 25.0);
        r.us(100_000);
        assert_eq!(r.link.lock().unwrap().loud, 0.0);
        // 5 V is fine, 12 V cooks it
        r.us(4_000_000);
        assert!(!r.link.lock().unwrap().dead);
        r.c.set_drive(1, 12.0, 1.0);
        r.us(3_000_000);
        assert!(r.link.lock().unwrap().dead);
    }

    #[test]
    fn timer_blinks_at_the_right_speed() {
        // astable: 1.44 / ((1k + 2 * 10k) * 100n) = 686 Hz
        let n = [0, 2, 3, 1, 4, 2, 5, 1];
        let more = vec![
            Part::Resistor { a: 1, b: 5, ohms: 1e3 },
            Part::Resistor { a: 5, b: 2, ohms: 10e3 },
            Part::Capacitor { a: 2, b: 0, farads: 100e-9, esr: 0.02 },
            Part::Resistor { a: 3, b: 0, ohms: 1e3 },
        ];
        let mut r = Rig::new(Kind::Timer, &n, 6, more);
        r.us(5000);
        let (mut rises, mut was) = (0, true);
        for _ in 0..100_000 {
            r.us(1);
            let up = r.volts(3) > 2.0;
            rises += (up && !was) as u32;
            was = up;
        }
        assert!((66..71).contains(&rises), "{rises}");
    }

    #[test]
    fn regulator_holds_3v3_until_it_cooks() {
        // GND OUT IN
        let mut r = Rig::new(Kind::Reg, &[0, 2, 1], 3, vec![Part::Resistor { a: 2, b: 0, ohms: 33.0 }]);
        r.us(50_000);
        assert!((r.volts(2) - 3.3).abs() < 0.03, "{}", r.volts(2));
        // the input pays for all of it
        assert!((r.c.current(0) - 0.105).abs() < 0.01, "{}", r.c.current(0));
        // a dead short is limited, then it shuts itself off before anything breaks
        r.c.set_ohms(1, 0.5);
        r.us(1000);
        assert!(r.c.current(0) < 1.1);
        r.us(8_000_000);
        assert!(r.volts(2) < 0.5 && !r.link.lock().unwrap().dead);
        r.c.set_supply(0, 24.0, 1.0);
        r.us(100);
        assert!(r.link.lock().unwrap().dead);
    }

    #[test]
    fn usb_c_wants_its_resistor() {
        for (cable, ohms, want) in [(Cable::None, 5100.0, 0.0), (Cable::A, 1e9, 5.0), (Cable::C, 1e9, 0.0), (Cable::C, 5100.0, 5.0), (Cable::C, 1.0, 0.0)] {
            // VBUS D- D+ GND CC1 CC2
            let more = vec![Part::Resistor { a: 5, b: 0, ohms }, Part::Resistor { a: 2, b: 0, ohms: 1e3 }];
            let mut r = Rig::new(Kind::Usb, &[2, 3, 4, 0, 5, 6], 7, more);
            r.link.lock().unwrap().cable = cable;
            r.us(20_000);
            assert!((r.volts(2) - want).abs() < 0.05, "{cable:?} {ohms} {}", r.volts(2));
        }
    }

    #[test]
    fn logic_tables() {
        for (number, table) in [(0, 0b0111), (2, 0b0001), (8, 0b1000), (32, 0b1110), (86, 0b0110)] {
            let legs = logic_legs(number);
            for i in 0..4 {
                // gate 1 gets the inputs, node 2 is what comes out
                let n: Vec<Node> = legs
                    .iter()
                    .map(|l| match *l {
                        "VCC" => 1,
                        "1A" => i & 1,
                        "1B" => i >> 1,
                        "1Y" => 2,
                        _ => 0,
                    })
                    .collect();
                // other outputs are shorted to ground here, so give them their own nodes
                let mut next = 2;
                let n: Vec<Node> = legs.iter().zip(n).map(|(l, k)| if l.contains('Y') && *l != "1Y" { next += 1; next } else { k }).collect();
                let mut r = Rig::new(Kind::Logic(number), &n, 6, vec![]);
                r.us(20);
                assert_eq!(r.volts(2) > 2.5, table >> i & 1 == 1, "74hc{number:02} {i:02b}");
            }
        }
    }

    #[test]
    fn shift_register_shifts() {
        // clear high, OE low, clock 2, latch 3, data 4, outputs 5 to 13
        let mut q = 4;
        let n: Vec<Node> = logic_legs(595)
            .iter()
            .map(|l| match *l {
                "VCC" | "clear" => 1,
                "GND" | "OE" => 0,
                "clock" => 2,
                "latch" => 3,
                "data" => 4,
                _ => {
                    q += 1;
                    q
                }
            })
            .collect();
        let pins = (2..5).map(|a| Part::Drive { a, b: 0, volts: 0.0, ohms: 50.0 }).collect();
        let mut r = Rig::new(Kind::Logic(595), &n, 14, pins);
        r.us(20);
        let pulse = |r: &mut Rig, p: usize| {
            r.c.set_drive(p, 5.0, 50.0);
            r.us(3);
            r.c.set_drive(p, 0.0, 50.0);
            r.us(3);
        };
        for bit in (0..8).rev().map(|i| 0b1011_0010 >> i & 1) {
            r.c.set_drive(3, bit as f64 * 5.0, 50.0);
            r.us(3);
            pulse(&mut r, 1);
        }
        let read = |r: &Rig| -> u8 {
            let v = r.c.node_voltages();
            (0..8).map(|k| {
                let name = format!("Q{}", (b'A' + k) as char);
                let leg = logic_legs(595).iter().position(|l| *l == name).unwrap();
                ((v[n[leg]] > 2.5) as u8) << k
            }).sum()
        };
        assert_eq!(read(&r), 0);
        pulse(&mut r, 2);
        assert_eq!(read(&r), 0b1011_0010);
    }
}
