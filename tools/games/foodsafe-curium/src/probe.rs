//! the inside of the multimeter: watches two points of the running circuit on the sim thread

use sim::runner::Brain;
use sim::{Circuit, Node, OPEN, Part};
use std::sync::{Arc, Mutex};

pub const WAVE: usize = 160;

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Reading {
    pub volts: f32,
    pub lo: f32,
    pub hi: f32,
    /// 0 when it isnt repeating
    pub hz: f32,
    /// part of the time its high
    pub duty: f32,
    /// a few cycles of it, and how many seconds that is
    pub wave: Vec<f32>,
    pub span: f32,
}

#[derive(Default)]
pub struct Shared {
    /// where the red and black tip are
    pub on: Option<(Node, Node)>,
    pub read: Option<Reading>,
}

pub type Link = Arc<Mutex<Shared>>;

/// its an open drive, those can be measured without changing anything
pub fn wire_up(parts: &mut Vec<Part>) -> usize {
    parts.push(Part::Drive { a: 0, b: 0, volts: 0.0, ohms: OPEN });
    parts.len() - 1
}

#[derive(Default)]
pub struct Probe {
    part: usize,
    link: Link,
    on: Option<(Node, Node)>,
    t: f64,
    since: f64,
    sum: f64,
    lo: f64,
    hi: f64,
    /// swing seen lately, fades slowly
    low: f64,
    top: f64,
    up: bool,
    rise: Option<f64>,
    fall: f64,
    period: f64,
    duty: f64,
    wave: Vec<f32>,
    done: Vec<f32>,
    tick: f64,
    shown: f64,
    next: f64,
    /// waiting for an edge to start drawing at
    armed: bool,
}

/// numbers change this often
const EVERY: f64 = 0.1;
/// longest cycle it still calls a frequency
const SLOWEST: f64 = 2.5;

impl Probe {
    pub fn new(part: usize, link: Link) -> Self {
        Self { part, link, ..Default::default() }
    }

    fn trace(&mut self, v: f64, edge: bool) {
        if self.armed {
            // dont wait forever on something that never moves
            if !edge && self.period > 0.0 && self.t < self.next + self.period * 2.0 {
                return;
            }
            self.armed = false;
            self.wave.clear();
            self.tick = if self.period > 0.0 { self.period * 3.0 / WAVE as f64 } else { 0.5 / WAVE as f64 };
            self.next = self.t;
        }
        if self.t >= self.next {
            self.wave.push(v as f32);
            self.next += self.tick;
            if self.wave.len() >= WAVE {
                self.done = std::mem::take(&mut self.wave);
                self.shown = self.tick * WAVE as f64;
                self.armed = true;
                self.next = self.t;
            }
        }
    }
}

impl Brain for Probe {
    fn step(&mut self, c: &mut Circuit) {
        let dt = c.dt();
        self.t += dt;
        self.since += dt;
        if self.since >= EVERY || self.on.is_none() && self.since > 5e-3 {
            let link = self.link.clone();
            let mut l = link.lock().unwrap();
            if l.on != self.on {
                *self = Self { on: l.on, armed: true, low: f64::MAX, top: f64::MIN, lo: f64::MAX, hi: f64::MIN, ..Self::new(self.part, link.clone()) };
                l.read = None;
                let (x, y) = self.on.unwrap_or((0, 0));
                c.parts[self.part] = Part::Drive { a: x, b: y, volts: 0.0, ohms: OPEN };
                // makes it look at the wiring again
                c.set_dt(dt);
                return;
            }
            if self.on.is_some() && self.hi >= self.lo {
                if self.rise.is_some_and(|r| self.t - r > SLOWEST) {
                    (self.rise, self.period) = (None, 0.0);
                }
                let hz = if self.period > 0.0 { 1.0 / self.period } else { 0.0 };
                l.read = Some(Reading {
                    volts: (self.sum / self.since) as f32,
                    lo: self.lo as f32,
                    hi: self.hi as f32,
                    hz: hz as f32,
                    duty: self.duty as f32,
                    wave: self.done.clone(),
                    span: self.shown as f32,
                });
            }
            (self.sum, self.since, self.lo, self.hi) = (0.0, 0.0, f64::MAX, f64::MIN);
            return;
        }
        if self.on.is_none() {
            return;
        }
        let Some(v) = c.across(self.part) else { return };
        self.sum += v * dt;
        (self.lo, self.hi) = (self.lo.min(v), self.hi.max(v));
        let fade = dt / 4.0;
        self.low = v.min(self.low + (v - self.low) * fade);
        self.top = v.max(self.top + (v - self.top) * fade);
        let (swing, mid) = (self.top - self.low, (self.top + self.low) * 0.5);
        let mut edge = false;
        if self.up && v < mid - swing * 0.2 {
            self.up = false;
            self.fall = self.t;
        } else if !self.up && v > mid + swing * 0.2 && swing > 0.02 {
            self.up = true;
            edge = true;
            if let Some(r) = self.rise {
                self.period = self.t - r;
                self.duty = (self.fall - r) / self.period;
                // drawing way too slow for this, start over
                if !self.armed && self.tick > self.period * 6.0 / WAVE as f64 {
                    self.armed = true;
                }
            }
            self.rise = Some(self.t);
        }
        self.trace(v, edge);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_a_square_wave() {
        let mut parts = vec![Part::Drive { a: 1, b: 0, volts: 0.0, ohms: 50.0 }, Part::Resistor { a: 1, b: 0, ohms: 1e4 }];
        let p = wire_up(&mut parts);
        let link = Link::default();
        link.lock().unwrap().on = Some((1, 0));
        let mut c = Circuit::new(2, parts, 1e-6);
        let mut b = Probe::new(p, link.clone());
        // 1 kHz, a quarter of the time high
        for i in 0..400_000u32 {
            if i % 1000 == 0 || i % 1000 == 250 {
                c.set_drive(0, if i % 1000 == 0 { 3.3 } else { 0.0 }, 50.0);
            }
            c.step();
            b.step(&mut c);
        }
        let r = link.lock().unwrap().read.clone().unwrap();
        assert!((r.hz - 1000.0).abs() < 5.0 && (r.duty - 0.25).abs() < 0.01, "{} {}", r.hz, r.duty);
        assert!((r.volts - 0.82).abs() < 0.03 && r.hi > 3.2 && r.lo < 0.05, "{r:?}");
        assert_eq!(r.wave.len(), WAVE);
        assert!((r.span - 0.003).abs() < 1e-4);
        // backwards, and then steady
        link.lock().unwrap().on = Some((0, 1));
        c.set_drive(0, 2.0, 50.0);
        for _ in 0..400_000 {
            c.step();
            b.step(&mut c);
        }
        let r = link.lock().unwrap().read.clone().unwrap();
        assert!((r.volts + 1.99).abs() < 0.02 && r.hz == 0.0, "{r:?}");
    }
}
