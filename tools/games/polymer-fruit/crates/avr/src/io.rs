//! pins, serial, adc, eeprom, spi, i2c, outside interrupts and the watchdog

use crate::timer::{NEVER, Timer};
use std::collections::VecDeque;

/// what the chip does to a pin
#[derive(Clone, Copy, PartialEq, Debug, Default)]
pub struct Pin {
    /// None is an input
    pub out: Option<bool>,
    pub pull_up: bool,
}

// where the special pins are, b is 0, c is 8, d is 16
const SS: usize = 2;
const MOSI: usize = 3;
const MISO: usize = 4;
const SCK: usize = 5;
const SDA: usize = 12;
const SCL: usize = 13;
const RXD: usize = 16;
const TXD: usize = 17;
/// output compare a and b of every timer
const OC: [[usize; 2]; 3] = [[22, 21], [1, 2], [3, 19]];

// register addresses that get used by name
const EECR: usize = 0x3f;
const EEDR: usize = 0x40;
const SPCR: usize = 0x4c;
const SPSR: usize = 0x4d;
const SMCR: usize = 0x53;
const MCUSR: usize = 0x54;
const WDTCSR: usize = 0x60;
const EICRA: usize = 0x69;
const EIMSK: usize = 0x3d;
const EIFR: usize = 0x3c;
const PCIFR: usize = 0x3b;
const PCICR: usize = 0x68;
const PCMSK: usize = 0x6b;
const ADCSRA: usize = 0x7a;
const ADMUX: usize = 0x7c;
const TWBR: usize = 0xb8;
const TWSR: usize = 0xb9;
const TWDR: usize = 0xbb;
const TWCR: usize = 0xbc;
const UCSRA: usize = 0xc0;
const UCSRB: usize = 0xc1;

#[derive(Default)]
struct Uart {
    /// byte going out and when it started
    tx: Option<(u8, u64)>,
    waiting: Option<u8>,
    rx: VecDeque<u8>,
    /// from the usb chip, when its done
    coming: Option<(u8, u64)>,
    /// bits so far and when to look at the pin again
    pin: Option<(u16, u32, u64)>,
}

#[derive(Clone, Copy)]
struct Spi {
    data: u8,
    got: u8,
    start: u64,
    half: u64,
    /// halves done
    n: u32,
}

#[derive(Clone, Copy, PartialEq)]
enum Twi {
    Idle,
    Start,
    /// data, bits done, and are we listening
    Byte { data: u16, n: u32, listen: bool },
    Stop,
}

pub struct Io {
    regs: [u8; 256],
    timers: [Timer; 3],
    /// high byte of 16 bit registers
    temp: u8,
    pub irq: u32,
    pub next: u64,
    pub inputs: u32,
    pub moved: bool,
    pub volts: [f32; 8],
    pub vcc: f32,
    pub aref: f32,
    uart: Uart,
    pub usb_in: VecDeque<u8>,
    pub usb_out: Vec<u8>,
    adc_done: u64,
    adc: u16,
    adc_awake: bool,
    pub eeprom: Vec<u8>,
    pub eeprom_dirty: bool,
    ee_done: u64,
    ee_armed: u64,
    spi: Option<Spi>,
    twi: Twi,
    twi_q: u32,
    twi_at: u64,
    /// we made the last start and no stop came after
    twi_ours: bool,
    /// next byte is an address
    twi_addr: bool,
    /// true is letting go
    sda: bool,
    scl: bool,
    wdt: u64,
    wdt_armed: u64,
    pub want_reset: bool,
    /// cycles per step of the circuit, spi and i2c go no faster than it can follow
    pub grain: u64,
}

impl Io {
    pub fn new(eeprom: &[u8]) -> Self {
        let mut e = vec![0xff; crate::EEPROM];
        for (a, b) in e.iter_mut().zip(eeprom) {
            *a = *b;
        }
        Self {
            regs: [0; 256],
            timers: [Timer::new(false, false), Timer::new(true, false), Timer::new(false, true)],
            temp: 0,
            irq: 0,
            next: 0,
            inputs: 0,
            moved: true,
            volts: [0.0; 8],
            vcc: 5.0,
            aref: 0.0,
            uart: Uart::default(),
            usb_in: VecDeque::new(),
            usb_out: vec![],
            adc_done: NEVER,
            adc: 0,
            adc_awake: false,
            eeprom: e,
            eeprom_dirty: false,
            ee_done: NEVER,
            ee_armed: 0,
            spi: None,
            twi: Twi::Idle,
            twi_q: 0,
            twi_at: NEVER,
            twi_ours: false,
            twi_addr: false,
            sda: true,
            scl: true,
            wdt: NEVER,
            wdt_armed: 0,
            want_reset: false,
            grain: 16,
        }
    }

    pub fn reset(&mut self, now: u64, power: bool) {
        let why = if power { 1 } else if self.want_reset { 8 } else { 2 };
        let old = std::mem::replace(self, Io::new(&[]));
        self.eeprom = old.eeprom;
        self.eeprom_dirty = old.eeprom_dirty;
        self.usb_out = old.usb_out;
        (self.inputs, self.volts, self.vcc, self.aref) = (old.inputs, old.volts, old.vcc, old.aref);
        self.grain = old.grain;
        self.regs[MCUSR] = why;
        self.regs[UCSRA] = 0x20;
        self.regs[0xc2] = 6;
        self.regs[TWSR] = 0xf8;
        self.regs[TWDR] = 0xff;
        self.timers.iter_mut().for_each(|t| t.sync(now));
        // the watchdog stays on after it bit
        if why == 8 {
            self.regs[WDTCSR] = 8;
            self.pat(now);
        }
    }

    pub fn may_sleep(&self) -> bool {
        self.regs[SMCR] & 1 != 0
    }

    // ---- pins

    pub fn pin(&self, i: usize, now: u64) -> Pin {
        let (port, bit) = (0x23 + i / 8 * 3, 1u8 << (i % 8));
        let ddr = self.regs[port + 1] & bit != 0;
        let high = self.regs[port + 2] & bit != 0;
        let plain = Pin { out: ddr.then_some(high), pull_up: !ddr && high };
        if self.regs[TWCR] & 4 != 0 && (i == SDA || i == SCL) {
            let free = if i == SDA { self.sda } else { self.scl };
            return Pin { out: (!free).then_some(false), pull_up: high };
        }
        if i == TXD && self.regs[UCSRB] & 8 != 0 {
            let level = self.uart.tx.is_none_or(|(b, t)| {
                let frame = (b as u16) << 1 | 0x200;
                frame >> ((now - t) / self.bit_time()).min(9) & 1 != 0
            });
            return Pin { out: Some(level), pull_up: false };
        }
        if i == RXD && self.regs[UCSRB] & 16 != 0 {
            return Pin { out: None, pull_up: high };
        }
        if self.regs[SPCR] & 0x50 == 0x50 && (MOSI..=SCK).contains(&i) {
            if i == MISO {
                return Pin { out: None, pull_up: high };
            }
            if !ddr {
                return plain;
            }
            let idle = self.regs[SPCR] & 8 != 0;
            let late = self.regs[SPCR] & 4 != 0;
            let halves = self.spi.map_or(16, |s| (now - s.start) / s.half);
            let level = if i == SCK {
                idle ^ (halves < 16 && (halves & 1 == 1) != late)
            } else {
                match self.spi {
                    Some(s) => {
                        let n = (halves / 2).min(7);
                        if self.regs[SPCR] & 0x20 != 0 { s.data >> n & 1 != 0 } else { s.data >> (7 - n) & 1 != 0 }
                    }
                    None => high,
                }
            };
            return Pin { out: Some(level), pull_up: false };
        }
        for (t, pins) in self.timers.iter().zip(OC) {
            if let Some(ch) = pins.iter().position(|p| *p == i)
                && ddr
                && t.drives(ch)
            {
                return Pin { out: Some(t.out[ch]), pull_up: false };
            }
        }
        plain
    }

    /// pins that change by themselves right now
    pub fn shifting(&self, _now: u64) -> bool {
        self.uart.tx.is_some() || self.spi.is_some()
    }

    pub fn set_inputs(&mut self, bits: u32, now: u64) {
        let moved = bits ^ self.inputs;
        if moved == 0 {
            return;
        }
        self.inputs = bits;
        for n in 0..2 {
            let bit = 1 << (18 + n);
            if moved & bit != 0 {
                let up = bits & bit != 0;
                match self.regs[EICRA] >> (n * 2) & 3 {
                    1 => self.regs[EIFR] |= 1 << n,
                    2 if !up => self.regs[EIFR] |= 1 << n,
                    3 if up => self.regs[EIFR] |= 1 << n,
                    _ => {}
                }
            }
        }
        for n in 0..3 {
            if (moved >> (n * 8)) as u8 & self.regs[PCMSK + n] != 0 {
                self.regs[PCIFR] |= 1 << n;
            }
        }
        // someone is talking to us over the pin
        if moved & 1 << RXD != 0 && bits & 1 << RXD == 0 && self.regs[UCSRB] & 16 != 0 && self.uart.pin.is_none() && self.uart.coming.is_none() {
            self.uart.pin = Some((0, 0, now + self.bit_time() * 3 / 2));
            self.next = 0;
        }
        self.update_irq();
    }

    // ---- interrupts

    fn update_irq(&mut self) {
        let r = &self.regs;
        let mut q = 0u32;
        let mut put = |v: u32, on: bool| q |= (on as u32) << v;
        for n in 0..2 {
            // low level keeps firing for as long as its low
            let low = r[EICRA] >> (n * 2) & 3 == 0 && self.inputs >> (18 + n) & 1 == 0;
            put(1 + n, r[EIMSK] >> n & 1 != 0 && (low || r[EIFR] >> n & 1 != 0));
        }
        for n in 0..3 {
            put(3 + n, r[PCIFR] & r[PCICR] & 1 << n != 0);
        }
        put(6, r[WDTCSR] & 0xc0 == 0xc0);
        for (t, v) in self.timers.iter().zip([14, 11, 7]) {
            let on = t.flags & t.mask;
            put(v, on & 2 != 0);
            put(v + 1, on & 4 != 0);
            put(v + 2, on & 1 != 0);
        }
        put(17, r[SPSR] & r[SPCR] & 0x80 != 0);
        let ser = r[UCSRA] & r[UCSRB];
        put(18, ser & 0x80 != 0);
        put(19, ser & 0x20 != 0);
        put(20, ser & 0x40 != 0);
        put(21, r[ADCSRA] & 0x18 == 0x18);
        put(22, r[EECR] & 8 != 0 && r[EECR] & 2 == 0);
        put(24, r[TWCR] & 0x85 == 0x85);
        self.irq = q;
    }

    /// this one is being handled, most flags clear by themselves
    pub fn taken(&mut self, v: u32) {
        match v {
            1 | 2 => self.regs[EIFR] &= !(1 << (v - 1)),
            3..=5 => self.regs[PCIFR] &= !(1 << (v - 3)),
            6 => self.regs[WDTCSR] &= if self.regs[WDTCSR] & 8 != 0 { !0xc0 } else { !0x80 },
            7..=9 => self.timers[2].flags &= !([2, 4, 1][v as usize - 7]),
            11..=13 => self.timers[1].flags &= !([2, 4, 1][v as usize - 11]),
            14..=16 => self.timers[0].flags &= !([2, 4, 1][v as usize - 14]),
            17 => self.regs[SPSR] &= 0x7f,
            20 => self.regs[UCSRA] &= !0x40,
            21 => self.regs[ADCSRA] &= !0x10,
            _ => {}
        }
        self.update_irq();
    }

    // ---- things that happen by themselves

    pub fn events(&mut self, now: u64) {
        for t in &mut self.timers {
            if t.next() <= now {
                t.sync(now);
                self.moved = true;
            }
        }
        self.serial(now);
        if now >= self.adc_done {
            self.adc_done = NEVER;
            self.adc = self.convert();
            self.regs[ADCSRA] = self.regs[ADCSRA] & !0x40 | 0x10;
            // free running
            if self.regs[ADCSRA] & 0x20 != 0 && self.regs[0x7b] & 7 == 0 {
                self.start_adc(now);
            }
        }
        if now >= self.ee_done {
            self.ee_done = NEVER;
            self.regs[EECR] &= !2;
        }
        while let Some(s) = &mut self.spi {
            if now < s.start + s.half * (s.n as u64 + 1) {
                break;
            }
            s.n += 1;
            let odd = s.n % 2 == 1;
            if odd && s.n < 16 {
                let bit = (self.inputs >> MISO & 1) as u8;
                s.got = if self.regs[SPCR] & 0x20 != 0 { s.got >> 1 | bit << 7 } else { s.got << 1 | bit };
            }
            if s.n >= 16 {
                self.regs[0x4e] = s.got;
                self.regs[SPSR] |= 0x80;
                self.spi = None;
            }
            self.moved = true;
        }
        if now >= self.twi_at {
            self.i2c(now);
            self.moved = true;
        }
        if now >= self.wdt {
            if self.regs[WDTCSR] & 0x40 != 0 {
                self.regs[WDTCSR] |= 0x80;
                self.pat(now);
            } else {
                self.want_reset = true;
                self.wdt = NEVER;
            }
        }
        self.update_irq();
        self.plan();
    }

    /// when `events` has something to do again
    fn plan(&mut self) {
        let mut n = self.timers.iter().map(Timer::next).min().unwrap();
        n = n.min(self.adc_done).min(self.ee_done).min(self.twi_at).min(self.wdt);
        if let Some((_, t)) = self.uart.tx {
            n = n.min(t + self.bit_time() * 10);
        }
        if let Some((_, t)) = self.uart.coming {
            n = n.min(t);
        }
        if let Some((_, _, t)) = self.uart.pin {
            n = n.min(t);
        }
        if let Some(s) = self.spi {
            n = n.min(s.start + s.half * (s.n as u64 + 1));
        }
        self.next = n;
    }

    pub fn pat(&mut self, now: u64) {
        let r = self.regs[WDTCSR];
        self.wdt = if r & 0x48 == 0 { NEVER } else { now + (256_000u64 << (r & 7 | r >> 2 & 8).min(9)) };
        self.plan();
    }

    fn bit_time(&self) -> u64 {
        let ubrr = self.regs[0xc4] as u64 | (self.regs[0xc5] as u64 & 15) << 8;
        (ubrr + 1) * if self.regs[UCSRA] & 2 != 0 { 8 } else { 16 }
    }

    fn serial(&mut self, now: u64) {
        let bit = self.bit_time();
        if let Some((b, t)) = self.uart.tx
            && now >= t + bit * 10
        {
            self.usb_out.push(b);
            self.uart.tx = self.uart.waiting.take().map(|b| (b, t + bit * 10));
            self.regs[UCSRA] |= if self.uart.tx.is_some() { 0x20 } else { 0x40 };
            self.moved = true;
        }
        if self.regs[UCSRB] & 16 == 0 {
            // nobody is listening
            self.usb_in.clear();
            (self.uart.coming, self.uart.pin) = (None, None);
            return;
        }
        let mut got = None;
        if let Some((b, t)) = self.uart.coming
            && now >= t
        {
            self.uart.coming = None;
            got = Some(b);
        }
        if self.uart.coming.is_none()
            && self.uart.pin.is_none()
            && let Some(b) = self.usb_in.pop_front()
        {
            self.uart.coming = Some((b, now + bit * 10));
        }
        if let Some((bits, n, t)) = self.uart.pin
            && now >= t
        {
            let bits = bits | (self.inputs >> RXD & 1) as u16 * (1 << n);
            self.uart.pin = if n < 8 {
                Some((bits, n + 1, t + bit))
            } else {
                // no stop bit means it was garbage
                got = (bits >> 8 & 1 != 0).then_some(bits as u8);
                None
            };
        }
        if let Some(b) = got {
            if self.uart.rx.len() < 2 {
                self.uart.rx.push_back(b);
            } else {
                self.regs[UCSRA] |= 8;
            }
            self.regs[UCSRA] |= 0x80;
        }
    }

    fn start_adc(&mut self, now: u64) {
        let div = 1u64 << (self.regs[ADCSRA] & 7).max(1);
        let clocks = if self.adc_awake { 13 } else { 25 };
        self.adc_awake = true;
        self.adc_done = now + clocks * div;
    }

    fn convert(&self) -> u16 {
        let m = self.regs[ADMUX];
        let full = match m >> 6 {
            0 => self.aref,
            3 => 1.1,
            _ => self.vcc,
        };
        let v = match m & 15 {
            c @ 0..8 => self.volts[c as usize],
            // about 25 degrees
            8 => 0.314,
            14 => 1.1,
            _ => 0.0,
        };
        (v / full.max(0.01) * 1024.0).clamp(0.0, 1023.0) as u16
    }

    // ---- i2c, one quarter of a clock at a time

    fn i2c(&mut self, now: u64) {
        let quarter = {
            let scale = 1u64 << ((self.regs[TWSR] & 3) * 2);
            ((16 + 2 * self.regs[TWBR] as u64 * scale) / 4).max(self.grain)
        };
        self.twi_at = now + quarter;
        // someone else may hold the clock down for as long as they want
        if self.twi_q == 2 && self.inputs >> SCL & 1 == 0 {
            return;
        }
        let q = self.twi_q;
        self.twi_q = (q + 1) % 4;
        let mut done = None;
        match (self.twi, q) {
            (Twi::Idle, _) => self.twi_at = NEVER,
            (Twi::Start, 0) => self.sda = true,
            (Twi::Start | Twi::Byte { .. } | Twi::Stop, 1) => self.scl = true,
            (Twi::Start, 2) => {
                // the bus might be busy
                if self.inputs >> SDA & 1 == 0 {
                    self.twi_q = 2;
                    return;
                }
                self.sda = false;
            }
            (Twi::Start, _) => {
                self.scl = false;
                done = Some(if self.twi_ours { 0x10 } else { 0x08 });
                (self.twi_ours, self.twi_addr) = (true, true);
            }
            (Twi::Byte { data, n, listen }, 0) => {
                self.sda = match (listen, n == 8) {
                    (false, false) => data >> (7 - n) & 1 != 0,
                    (false, true) | (true, false) => true,
                    // our own ack
                    (true, true) => self.regs[TWCR] & 0x40 == 0,
                };
            }
            (Twi::Byte { data, n, listen }, 2) => {
                let bit = (self.inputs >> SDA & 1) as u16;
                let data = if listen && n < 8 { data << 1 | bit } else if n == 8 && !listen { data & 0xff | bit << 8 } else { data };
                self.twi = Twi::Byte { data, n: n + 1, listen };
            }
            (Twi::Byte { data, n, listen }, _) => {
                self.scl = false;
                if n == 9 {
                    let nack = data >> 8 & 1 != 0;
                    done = Some(if listen {
                        self.regs[TWDR] = data as u8;
                        if self.sda { 0x58 } else { 0x50 }
                    } else if std::mem::take(&mut self.twi_addr) {
                        match (data & 1 != 0, nack) {
                            (false, false) => 0x18,
                            (false, true) => 0x20,
                            (true, false) => 0x40,
                            (true, true) => 0x48,
                        }
                    } else if nack {
                        0x30
                    } else {
                        0x28
                    });
                }
            }
            (Twi::Stop, 0) => self.sda = false,
            (Twi::Stop, 2) => self.sda = true,
            (Twi::Stop, _) => {
                self.regs[TWCR] &= !0x10;
                self.twi_ours = false;
                self.twi = Twi::Idle;
                self.twi_at = NEVER;
                if self.regs[TWCR] & 0x20 != 0 {
                    self.go_i2c(Twi::Start, now);
                }
            }
        }
        if let Some(status) = done {
            self.regs[TWSR] = self.regs[TWSR] & 3 | status;
            self.regs[TWCR] |= 0x80;
            self.twi = Twi::Idle;
            self.twi_at = NEVER;
        }
    }

    fn go_i2c(&mut self, what: Twi, now: u64) {
        (self.twi, self.twi_q, self.twi_at) = (what, 0, now + self.grain);
    }

    // ---- registers

    /// sbi and cbi on registers where writing the other bits back would hurt
    pub fn bit_write(&mut self, a: u8, bit: u8, set: bool, now: u64) -> bool {
        let special = matches!(a, 0x23 | 0x26 | 0x29 | 0x35..=0x37 | 0x3b | 0x3c);
        if special && set {
            self.write(a, bit, now);
        }
        special
    }

    pub fn read(&mut self, a: u8, now: u64) -> u8 {
        let i = a as usize;
        match a {
            0x23 | 0x26 | 0x29 => (self.inputs >> ((i - 0x23) / 3 * 8)) as u8,
            0x35..=0x37 | 0x46 | 0x84 | 0xb2 => {
                for t in &mut self.timers {
                    t.sync(now);
                }
                let v = match a {
                    0x35..=0x37 => self.timers[i - 0x35].flags,
                    0x46 => self.timers[0].cnt as u8,
                    0xb2 => self.timers[2].cnt as u8,
                    _ => {
                        self.temp = (self.timers[1].cnt >> 8) as u8;
                        self.timers[1].cnt as u8
                    }
                };
                self.update_irq();
                self.plan();
                v
            }
            0x44 => self.timers[0].a,
            0x45 => self.timers[0].b,
            0x47 | 0x48 => self.timers[0].buf[i - 0x47] as u8,
            0x80 => self.timers[1].a,
            0x81 => self.timers[1].b,
            0x85 => self.temp,
            0x86 => self.timers[1].icr as u8,
            0x87 => (self.timers[1].icr >> 8) as u8,
            0x88..=0x8b => (self.timers[1].buf[(i - 0x88) / 2] >> ((i & 1) * 8)) as u8,
            0xb0 => self.timers[2].a,
            0xb1 => self.timers[2].b,
            0xb3 | 0xb4 => self.timers[2].buf[i - 0xb3] as u8,
            0x6e..=0x70 => self.timers[i - 0x6e].mask,
            0x4e => {
                self.regs[SPSR] &= 0x7f;
                self.update_irq();
                self.regs[i]
            }
            0x78 | 0x79 => {
                let v = if self.regs[ADMUX] & 0x20 != 0 { self.adc << 6 } else { self.adc };
                (v >> ((i & 1) * 8)) as u8
            }
            0xc6 => {
                let b = self.uart.rx.pop_front().unwrap_or(0);
                self.regs[UCSRA] &= !8;
                if self.uart.rx.is_empty() {
                    self.regs[UCSRA] &= !0x80;
                }
                self.update_irq();
                b
            }
            _ => self.regs[i],
        }
    }

    pub fn write(&mut self, a: u8, v: u8, now: u64) {
        let i = a as usize;
        match a {
            0x23 | 0x26 | 0x29 => {
                // writing to pin flips the port
                self.regs[i + 2] ^= v;
                self.moved = true;
                return;
            }
            0x24 | 0x25 | 0x27 | 0x28 | 0x2a | 0x2b => {
                self.regs[i] = v;
                self.moved = true;
                return;
            }
            0x3e | 0x4a | 0x4b | 0x42 | 0x41 | 0xb8 | 0x7b => {
                self.regs[i] = v;
                return;
            }
            0x35..=0x37 | 0x44..=0x48 | 0x6e..=0x70 | 0x80..=0x8b | 0xb0..=0xb4 => {
                for t in &mut self.timers {
                    t.sync(now);
                }
                self.timer_write(a, v);
                self.moved = true;
            }
            0x3b | 0x3c => self.regs[i] &= !v,
            0x3f => self.eeprom_control(v, now),
            0x4d => self.regs[i] = self.regs[i] & 0x80 | v & 1,
            0x4e => {
                self.regs[SPSR] &= 0x7f;
                if self.regs[SPCR] & 0x50 == 0x50 && self.spi.is_none() {
                    let div = [4u64, 16, 64, 128][self.regs[SPCR] as usize & 3] >> (self.regs[SPSR] & 1);
                    self.spi = Some(Spi { data: v, got: 0, start: now, half: (div / 2).max(self.grain * 3 / 2), n: 0 });
                } else if self.spi.is_some() {
                    self.regs[SPSR] |= 0x40;
                }
            }
            0x4c => {
                self.regs[i] = v;
                // ss pulled low as an input kicks it out of master mode
                if v & 0x50 == 0x50 && self.regs[0x24] & 1 << SS == 0 && self.inputs & 1 << SS == 0 {
                    self.regs[i] &= !0x10;
                    self.regs[SPSR] |= 0x80;
                }
                self.moved = true;
            }
            0x54 => self.regs[i] &= v,
            0x60 => {
                if v & 0x18 == 0x18 {
                    self.wdt_armed = now + 5;
                }
                let free = now <= self.wdt_armed;
                let keep = if free { 0 } else { self.regs[i] & 0x2f };
                let new = if free { v & 0x6f } else { keep | v & 0x40 | if v & 8 != 0 { 8 } else { 0 } };
                self.regs[i] = new & !0x90;
                self.pat(now);
            }
            0x7a => {
                let was = self.regs[i];
                // writing a one clears the flag
                self.regs[i] = v & !0x10 | was & !v & 0x10;
                if v & 0x80 == 0 {
                    self.adc_done = NEVER;
                    self.adc_awake = false;
                    self.regs[i] &= !0x40;
                } else if v & 0x40 != 0 && self.adc_done == NEVER {
                    self.start_adc(now);
                } else if self.adc_done != NEVER {
                    self.regs[i] |= 0x40;
                }
            }
            0xb9 => self.regs[i] = self.regs[i] & 0xf8 | v & 3,
            0xbc => {
                let stopping = self.regs[i] & 0x10;
                self.regs[i] = v & 0x75 | self.regs[i] & !v & 0x80 | stopping;
                if v & 4 == 0 {
                    (self.twi, self.twi_at, self.sda, self.scl, self.twi_ours) = (Twi::Idle, NEVER, true, true, false);
                    self.regs[i] &= !0x90;
                } else if v & 0x80 != 0 && self.twi == Twi::Idle {
                    if v & 0x10 != 0 {
                        self.go_i2c(Twi::Stop, now);
                    } else if v & 0x20 != 0 {
                        self.go_i2c(Twi::Start, now);
                    } else if self.twi_ours {
                        // after an address with the read bit we listen
                        let listen = matches!(self.regs[TWSR] & 0xf8, 0x40 | 0x50);
                        let data = if listen { 0 } else { self.regs[TWDR] as u16 };
                        self.go_i2c(Twi::Byte { data, n: 0, listen }, now);
                    }
                }
                self.moved = true;
            }
            0xc0 => self.regs[i] = self.regs[i] & 0xbc | self.regs[i] & 0x40 & !v | v & 3,
            0xc1 => {
                self.regs[i] = v;
                if v & 16 == 0 {
                    self.uart.rx.clear();
                    self.regs[UCSRA] &= !0x80;
                }
                self.moved = true;
            }
            0xc6 => {
                if self.regs[UCSRB] & 8 != 0 {
                    if self.uart.tx.is_none() {
                        self.uart.tx = Some((v, now));
                    } else if self.uart.waiting.is_none() {
                        self.uart.waiting = Some(v);
                        self.regs[UCSRA] &= !0x20;
                    }
                }
            }
            _ => self.regs[i] = v,
        }
        self.update_irq();
        self.plan();
    }

    fn eeprom_control(&mut self, v: u8, now: u64) {
        let at = (self.regs[0x41] as usize | (self.regs[0x42] as usize) << 8) % crate::EEPROM;
        let busy = self.regs[EECR] & 2;
        self.regs[EECR] = v & 0x3c | busy;
        if v & 4 != 0 {
            self.ee_armed = now + 4;
        }
        if v & 1 != 0 && busy == 0 {
            self.regs[EEDR] = self.eeprom[at];
        }
        if v & 2 != 0 && busy == 0 && now <= self.ee_armed + 2 {
            let new = self.regs[EEDR];
            self.eeprom[at] = match v >> 4 & 3 {
                0 => new,
                1 => 0xff,
                _ => self.eeprom[at] & new,
            };
            self.eeprom_dirty = true;
            self.regs[EECR] = v & 0x38 | 2;
            // 3.4 ms
            self.ee_done = now + 54_400;
        }
    }

    fn timer_write(&mut self, a: u8, v: u8) {
        let i = a as usize;
        let [t0, t1, t2] = &mut self.timers;
        let wide = (self.temp as u16) << 8 | v as u16;
        match a {
            0x35 => t0.flags &= !v,
            0x36 => t1.flags &= !v,
            0x37 => t2.flags &= !v,
            0x44 => t0.write_ctrl(false, v),
            0x45 => t0.write_ctrl(true, v),
            0x46 => t0.cnt = v as u16,
            0x47 | 0x48 => t0.write_ocr(i - 0x47, v as u16),
            0x6e => t0.mask = v & 7,
            0x6f => t1.mask = v & 7,
            0x70 => t2.mask = v & 7,
            0x80 => t1.write_ctrl(false, v),
            0x81 => t1.write_ctrl(true, v),
            0x82 => (0..2).filter(|ch| v & 0x80 >> ch != 0).for_each(|ch| t1.force(ch)),
            0x84 => t1.cnt = wide,
            0x86 => t1.icr = wide,
            0x88 => t1.write_ocr(0, wide),
            0x8a => t1.write_ocr(1, wide),
            0x85 | 0x87 | 0x89 | 0x8b => self.temp = v,
            0xb0 => t2.write_ctrl(false, v),
            0xb1 => t2.write_ctrl(true, v),
            0xb2 => t2.cnt = v as u16,
            0xb3 | 0xb4 => t2.write_ocr(i - 0xb3, v as u16),
            _ => {}
        }
    }
}
