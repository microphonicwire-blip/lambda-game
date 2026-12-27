//! i2c controller, master side. it really wiggles two pins and listens to what comes back

use crate::TICKS_PER_US;
use std::collections::VecDeque;

pub const I2C: u32 = 0x13000;

const NACK: u32 = 1 << 10;
const TIME_OUT: u32 = 1 << 8;
const DONE: u32 = 1 << 7;
const END: u32 = 1 << 3;
const TX_LOW: u32 = 1 << 1;
const RX_HIGH: u32 = 1;

#[derive(Clone, Copy, Debug)]
enum Step {
    /// drive the lines, then wait this many ticks
    Set(bool, bool, u64),
    /// let the clock go and wait until its really high
    Rise(u64),
    /// read the data line
    Bit,
    Ack { check: bool, want: bool },
    /// a whole byte came in
    Byte,
    /// next byte of a write
    Send { left: u32, check: bool, want: bool },
    Finish(u32),
    Mark(usize),
}

#[derive(Default)]
pub struct I2c {
    pub scl: bool,
    pub sda: bool,
    tx: VecDeque<u8>,
    rx: VecDeque<u8>,
    raw: u32,
    steps: VecDeque<Step>,
    cmd: usize,
    busy: bool,
    at: u64,
    /// when we started waiting for the clock line
    since: Option<u64>,
    shift: u8,
    acked: bool,
    /// ticks between looks at the real wires
    pub grain: u64,
}

impl I2c {
    pub fn new() -> Self {
        Self { scl: true, sda: true, grain: TICKS_PER_US, ..Default::default() }
    }

    fn halves(&self, r: &impl Fn(u32) -> u32) -> (u64, u64) {
        let clk = r(0x54);
        let per = ((clk & 0xff) as u64 + 1) * if clk >> 20 & 1 == 1 { 9 } else { 4 };
        // the wires only move once every sim step, so it tops out around 250 kHz
        let floor = 2 * self.grain + 8;
        let low = (r(0) & 0x1ff) as u64 * per;
        let high = ((r(0x38) & 0x1ff) + (r(0x38) >> 9 & 0x7f)) as u64 * per;
        (low.max(floor), high.max(floor))
    }

    fn release(&mut self) {
        (self.scl, self.sda, self.busy) = (true, true, false);
        self.steps.clear();
        self.since = None;
    }

    pub fn load(&mut self, a: u32, raw: u32, ena: u32, conf: u32) -> u32 {
        match a {
            8 => (self.tx.len() as u32) << 18 | (self.rx.len() as u32) << 8 | (self.busy as u32) << 4 | !self.acked as u32,
            0x1c => self.rx.pop_front().unwrap_or(0) as u32,
            0x20 => self.status(conf),
            0x2c => self.status(conf) & ena,
            _ => raw,
        }
    }

    pub fn status(&self, conf: u32) -> u32 {
        let mut s = self.raw;
        if (self.tx.len() as u32) < (conf >> 5 & 31) {
            s |= TX_LOW;
        }
        if self.rx.len() as u32 > (conf & 31) {
            s |= RX_HIGH;
        }
        s
    }

    /// returns what the register should hold
    pub fn store(&mut self, a: u32, v: u32, now: u64) -> u32 {
        match a {
            4 => {
                if v >> 10 & 1 == 1 {
                    self.release();
                }
                if v >> 5 & 1 == 1 {
                    self.busy = true;
                    self.cmd = 0;
                    self.at = now;
                    self.steps.clear();
                }
                v & !(1 << 5 | 1 << 10 | 1 << 11)
            }
            0x18 => {
                if v >> 13 & 1 == 1 {
                    self.tx.clear();
                }
                if v >> 12 & 1 == 1 {
                    self.rx.clear();
                }
                v
            }
            0x1c => {
                if self.tx.len() < 32 {
                    self.tx.push_back(v as u8);
                }
                v
            }
            0x24 => {
                self.raw &= !v;
                0
            }
            0x58..0x78 => v & !(1 << 31),
            // bus clearing pulses are over before anyone looks
            0x80 => {
                if v & 1 == 1 {
                    self.release();
                }
                v & !1
            }
            _ => v,
        }
    }

    /// run until `now`. `lines` is what scl and sda read. gives the next time to look, and which
    /// commands are done
    pub fn run(&mut self, now: u64, lines: (bool, bool), r: impl Fn(u32) -> u32) -> (u64, u32) {
        let mut done = 0;
        while self.busy && self.at <= now {
            let Some(s) = self.steps.pop_front() else {
                self.fetch(&r);
                continue;
            };
            match s {
                Step::Set(scl, sda, wait) => {
                    (self.scl, self.sda) = (scl, sda);
                    // never shorter than asked, even when the cpu was slow to get here
                    self.at = now + wait;
                }
                Step::Rise(wait) => {
                    self.scl = true;
                    let first = self.since.is_none();
                    let since = *self.since.get_or_insert(now);
                    if first || !lines.0 {
                        if now > since + 5000 * TICKS_PER_US {
                            self.release();
                            self.raw |= TIME_OUT;
                            break;
                        }
                        // look again a sim step later
                        self.steps.push_front(s);
                        self.at = now + self.grain;
                        continue;
                    }
                    self.at = (since + wait).max(now);
                    self.since = None;
                }
                Step::Bit => self.shift = self.shift << 1 | lines.1 as u8,
                Step::Byte => {
                    if self.rx.len() < 32 {
                        self.rx.push_back(self.shift);
                    }
                }
                Step::Ack { check, want } => {
                    self.acked = !lines.1;
                    if check && lines.1 != want {
                        self.raw |= NACK;
                        let (low, high) = self.halves(&r);
                        // back to idle through a stop
                        self.steps = [
                            Step::Set(false, false, low),
                            Step::Rise(high),
                            Step::Set(true, true, low),
                            Step::Finish(0),
                        ]
                        .into();
                    }
                }
                Step::Send { left, check, want } => {
                    let Some(b) = self.tx.pop_front() else {
                        // hold the clock until theres something to send
                        self.steps.push_front(s);
                        self.at = now + self.grain;
                        continue;
                    };
                    let (low, high) = self.halves(&r);
                    let mut next: Vec<Step> = vec![];
                    for i in (0..8).rev() {
                        next.extend([Step::Set(false, b >> i & 1 == 1, low), Step::Rise(high)]);
                    }
                    next.extend([Step::Set(false, true, low), Step::Rise(high), Step::Ack { check, want }]);
                    next.push(Step::Set(false, true, 0));
                    if left > 1 {
                        next.push(Step::Send { left: left - 1, check, want });
                    }
                    for n in next.into_iter().rev() {
                        self.steps.push_front(n);
                    }
                }
                Step::Mark(i) => done |= 1 << i,
                Step::Finish(irq) => {
                    self.raw |= irq;
                    self.busy = false;
                }
            }
        }
        (if self.busy { self.at } else { u64::MAX }, done)
    }

    fn fetch(&mut self, r: &impl Fn(u32) -> u32) {
        let (low, high) = self.halves(r);
        let i = self.cmd;
        let c = if i < 8 { r(0x58 + 4 * i as u32) } else { 0 };
        self.cmd += 1;
        let (n, check, want, reply) = (c & 0xff, c >> 8 & 1 == 1, c >> 9 & 1 == 1, c >> 10 & 1 == 1);
        let s = &mut self.steps;
        match c >> 11 & 7 {
            // start, or start again
            6 => s.extend([
                Step::Set(self.scl, true, low / 2),
                Step::Rise(high),
                Step::Set(true, false, high),
                Step::Set(false, false, low / 2),
            ]),
            1 if n > 0 => s.push_back(Step::Send { left: n, check, want }),
            3 => {
                for _ in 0..n {
                    for _ in 0..8 {
                        s.extend([Step::Set(false, true, low), Step::Rise(high), Step::Bit]);
                    }
                    s.extend([Step::Byte, Step::Set(false, reply, low), Step::Rise(high), Step::Set(false, true, 0)]);
                }
            }
            2 => s.extend([Step::Set(false, false, low), Step::Rise(high), Step::Set(true, true, low)]),
            _ => {}
        }
        s.push_back(Step::Mark(i.min(7)));
        match c >> 11 & 7 {
            2 => s.push_back(Step::Finish(DONE)),
            4 => s.push_back(Step::Finish(END)),
            // ran off the end of the list
            _ if i >= 7 => s.push_back(Step::Finish(DONE)),
            _ => {}
        }
    }
}
