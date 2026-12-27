//! the peripherals. a register nobody handles just remembers what was written to it

use crate::mem::*;
use crate::{Chip, TICKS_PER_US, default, sha};
use crate::i2c::{I2C, I2c};
use std::collections::VecDeque;

const BASE: u32 = 0x6000_0000;
const SIZE: u32 = 0xd2000;

const UART0: u32 = 0x00000;
const UART1: u32 = 0x10000;
const SPI1: u32 = 0x02000;
const GPIO: u32 = 0x04000;
const RTC_CNTL: u32 = 0x08000;
const EFUSE: u32 = 0x08800;
const IO_MUX: u32 = 0x09000;
const ANA_I2C: u32 = 0x0e000;
const LEDC: u32 = 0x19000;
const TIMG0: u32 = 0x1f000;
const TIMG1: u32 = 0x20000;
const SYSTIMER: u32 = 0x23000;
const SYSCON: u32 = 0x26000;
const SHA: u32 = 0x3b000;
const SARADC: u32 = 0x40000;
const USB: u32 = 0x43000;
const SYSTEM: u32 = 0xc0000;
const INTC: u32 = 0xc2000;
const EXTMEM: u32 = 0xc4000;
const MMU: u32 = 0xc5000;

/// interrupt sources, numbered like the matrix registers
mod src {
    pub const GPIO: u32 = 16;
    pub const UART0: u32 = 21;
    pub const USB: u32 = 26;
    pub const RTC: u32 = 27;
    pub const I2C: u32 = 29;
    pub const TG0_T0: u32 = 32;
    pub const SYSTIMER0: u32 = 37;
    pub const FROM_CPU0: u32 = 50;
}

/// what the reset cause register says
pub mod reset {
    pub const POWER_ON: u32 = 1;
    pub const SW_SYS: u32 = 3;
    pub const TG0_WDT: u32 = 7;
    pub const TG1_WDT: u32 = 8;
    pub const RTC_WDT: u32 = 9;
    pub const SW_CPU: u32 = 12;
}

/// slow rtc clock in Hz
const SLOW_HZ: u64 = 136_000;
const NEVER: u64 = u64::MAX;

/// what the chip is doing to one of its pins
#[derive(Clone, Copy, PartialEq, Debug, Default)]
pub struct PinDrive {
    /// Some(level) when its an output
    pub out: Option<bool>,
    pub pull_up: bool,
    pub pull_down: bool,
    pub open_drain: bool,
    /// drive strength setting, 0 to 3
    pub strength: u8,
}

#[derive(Default, Clone, Copy)]
struct Watchdog {
    fed: u64,
    /// stages that already went off since the last feed
    done: usize,
}

#[derive(Default)]
struct Uart {
    rx: VecDeque<u8>,
    raw: u32,
}

#[derive(Default)]
pub struct Io {
    regs: Vec<u32>,
    /// which interrupt sources feed each of the 32 cpu lines
    lines: [u64; 32],
    sources: u64,
    /// something changed that could move an interrupt or a deadline
    dirty: bool,
    deadline: u64,

    /// volts on the analog pins, gpio 0 to 5
    pub adc: [f32; 6],
    pub gpio_in: u32,
    pub cpu_gpio_out: u32,
    gpio_status: u32,

    /// offset added to the 16 MHz count of both units
    unit_base: [u64; 2],
    unit_latch: [u64; 2],
    /// next time each comparator goes off, in unit counts
    alarm: [Option<u64>; 3],
    systimer_raw: u32,

    /// value and tick of the last load for each group timer
    group_timer: [(u64, u64); 2],
    group_raw: [u32; 2],
    dog: [Watchdog; 3],
    rtc_latch: u64,

    i2c: I2c,
    uart: [Uart; 2],
    pub uart_tx: VecDeque<u8>,

    /// a computer is on the other end of the usb cable
    pub usb_host: bool,
    pub usb_tx: VecDeque<u8>,
    usb_rx: VecDeque<u8>,
    usb_in: Vec<u8>,
    usb_out: VecDeque<u8>,
    usb_raw: u32,
    usb_frame: u64,

    flash_wel: bool,
    flash_status: [u8; 3],
    rng: u64,
    pub want_reset: Option<u32>,
    /// pin settings changed since the board last looked
    pub pins_changed: bool,
    /// a script just moved a pin, nobody outside has seen it yet
    pub edge: bool,
}

impl Io {
    pub fn new() -> Self {
        Self {
            regs: vec![0; (SIZE / 4) as usize],
            rng: 0x9e37_79b9_7f4a_7c15,
            dirty: true,
            // quad mode already enabled, like modules come from the factory
            flash_status: [0, 2, 0],
            gpio_in: 0x3f_ffff,
            i2c: I2c::new(),
            ..default()
        }
    }

    fn r(&self, a: u32) -> u32 {
        self.regs[(a / 4) as usize]
    }

    fn w(&mut self, a: u32, v: u32) {
        self.regs[(a / 4) as usize] = v;
    }

    fn random(&mut self) -> u32 {
        self.rng ^= self.rng << 13;
        self.rng ^= self.rng >> 7;
        self.rng ^= self.rng << 17;
        (self.rng >> 16) as u32
    }

    fn unit(&self, u: usize, now: u64) -> u64 {
        (now / 10).wrapping_add(self.unit_base[u])
    }

    /// group timer count, and ticks per count
    fn group_time(&self, g: usize, now: u64) -> (u64, u64) {
        let conf = self.r(TIMG0 + 0x1000 * g as u32);
        let div = match conf >> 13 & 0xffff {
            0 => 65536,
            n => n as u64,
        };
        // apb is 80 MHz, the crystal is 40
        let per = div * if conf & 1 << 9 != 0 { 4 } else { 2 };
        let (value, at) = self.group_timer[g];
        if conf >> 31 == 0 {
            return (value, per);
        }
        let n = (now - at) / per;
        let v = if conf & 1 << 30 != 0 { value.wrapping_add(n) } else { value.wrapping_sub(n) };
        (v & ((1 << 54) - 1), per)
    }

    fn group_reload(&mut self, g: usize, now: u64) {
        let b = TIMG0 + 0x1000 * g as u32;
        self.group_timer[g] = (self.r(b + 0x18) as u64 | (self.r(b + 0x1c) as u64) << 32, now);
    }

    /// stage actions, stage times in ticks. None when the dog is asleep
    fn dog_plan(&self, d: usize) -> Option<([u32; 4], [u64; 4])> {
        if d < 2 {
            let b = TIMG0 + 0x1000 * d as u32;
            let c = self.r(b + 0x48);
            if c >> 31 == 0 && c & 1 << 14 == 0 {
                return None;
            }
            let pre = (self.r(b + 0x4c) >> 16).max(1) as u64 * if c & 1 << 21 != 0 { 4 } else { 2 };
            let act = [c >> 29 & 3, c >> 27 & 3, c >> 25 & 3, c >> 23 & 3];
            Some((act, [0, 1, 2, 3].map(|i| self.r(b + 0x50 + 4 * i) as u64 * pre)))
        } else {
            let c = self.r(RTC_CNTL + 0x90);
            if c >> 31 == 0 && c & 1 << 12 == 0 {
                return None;
            }
            let act = [c >> 28 & 7, c >> 25 & 7, c >> 22 & 7, c >> 19 & 7];
            Some((act, [0, 1, 2, 3].map(|i| {
                self.r(RTC_CNTL + 0x94 + 4 * i) as u64 * 160_000_000 / SLOW_HZ
            })))
        }
    }

    /// raise whatever is due and say when to look again
    fn update(&mut self, now: u64) -> u64 {
        let mut next = NEVER;
        // system timer comparators
        for t in 0..3 {
            let conf = self.r(SYSTIMER + 0x34 + 4 * t as u32);
            let u = (conf >> 31) as usize;
            let count = self.unit(u, now);
            if let Some(at) = self.alarm[t] {
                let mut at = at;
                if count >= at {
                    self.systimer_raw |= 1 << t;
                    let period = (conf & 0x3ff_ffff) as u64;
                    if conf & 1 << 30 != 0 && period > 0 {
                        at += ((count - at) / period + 1) * period;
                        self.alarm[t] = Some(at);
                    } else {
                        self.alarm[t] = None;
                        continue;
                    }
                }
                next = next.min((now / 10 + (at - count)) * 10);
            }
        }
        for g in 0..2 {
            let b = TIMG0 + 0x1000 * g as u32;
            let conf = self.r(b);
            if conf >> 31 == 1 && conf & 1 << 10 != 0 {
                let alarm = self.r(b + 0x10) as u64 | (self.r(b + 0x14) as u64) << 32;
                let (v, per) = self.group_time(g, now);
                let up = conf & 1 << 30 != 0;
                if up && v >= alarm || !up && v <= alarm {
                    self.group_raw[g] |= 1;
                    // alarms switch themselves off
                    self.w(b, conf & !(1 << 10));
                    if conf & 1 << 29 != 0 {
                        self.group_reload(g, now);
                    }
                } else {
                    next = next.min(now + v.abs_diff(alarm) * per);
                }
            }
        }
        for d in 0..3 {
            let Some((act, len)) = self.dog_plan(d) else { continue };
            let mut at = self.dog[d].fed;
            for i in 0..4 {
                at += len[i];
                if now < at {
                    next = next.min(at);
                    break;
                }
                if i < self.dog[d].done {
                    continue;
                }
                self.dog[d].done = i + 1;
                match act[i] {
                    0 => {}
                    1 if d < 2 => self.group_raw[d] |= 2,
                    1 => {}
                    _ => self.want_reset = Some([reset::TG0_WDT, reset::TG1_WDT, reset::RTC_WDT][d]),
                }
            }
        }
        // the computer sends a frame marker every ms, thats how the chip knows its there
        if self.usb_host {
            if now >= self.usb_frame {
                self.usb_frame = now + 1000 * TICKS_PER_US;
                self.usb_raw |= 2;
            }
            if self.usb_out.is_empty() && !self.usb_rx.is_empty() {
                let n = self.usb_rx.len().min(64);
                self.usb_out.extend(self.usb_rx.drain(..n));
                self.usb_raw |= 4;
            }
            if !self.usb_in.is_empty() {
                self.usb_tx.extend(self.usb_in.drain(..));
                self.usb_raw |= 8;
            }
            next = next.min(self.usb_frame);
        }

        let line = |sig: u32| {
            let c = self.r(GPIO + 0x154 + 4 * sig);
            c >> 6 & 1 == 0 || match c & 0x1f {
                p @ 0..22 => self.gpio_in >> p & 1 == 1,
                p => p != 0x1f,
            }
        };
        let lines = (line(53), line(54));
        let was = (self.i2c.scl, self.i2c.sda);
        let mut i2c = std::mem::take(&mut self.i2c);
        let (at, done) = i2c.run(now, lines, |a| self.r(I2C + a));
        self.pins_changed |= was != (i2c.scl, i2c.sda);
        self.i2c = i2c;
        for i in (0..8).filter(|i| done >> i & 1 == 1) {
            let a = I2C + 0x58 + 4 * i;
            self.w(a, self.r(a) | 1 << 31);
        }
        next = next.min(at);

        let mut s = 0u64;
        let mut set = |n: u32, on: u32| s |= ((on != 0) as u64) << n;
        for t in 0..3 {
            set(src::SYSTIMER0 + t, self.systimer_raw & self.r(SYSTIMER + 0x64) & 1 << t);
        }
        for g in 0..2 {
            let st = self.group_raw[g as usize] & self.r(TIMG0 + 0x1000 * g + 0x70);
            set(src::TG0_T0 + 2 * g, st & 1);
            set(src::TG0_T0 + 2 * g + 1, st & 2);
        }
        for i in 0..4 {
            set(src::FROM_CPU0 + i, self.r(SYSTEM + 0x28 + 4 * i) & 1);
        }
        for u in 0..2 {
            set(src::UART0 + u, self.uart_raw(u as usize) & self.r([UART0, UART1][u as usize] + 0xc));
        }
        set(src::USB, self.usb_raw & self.r(USB + 0x10));
        set(src::I2C, self.i2c.status(self.r(I2C + 0x18)) & self.r(I2C + 0x28));
        set(src::RTC, self.r(RTC_CNTL + 0x44) & self.r(RTC_CNTL + 0x40));
        set(src::GPIO, self.gpio_pending());
        self.sources = s;
        self.deadline = next;
        self.dirty = false;
        next
    }

    fn uart_raw(&self, u: usize) -> u32 {
        // transmit is instant so its always empty and done
        let conf1 = self.r([UART0, UART1][u] + 0x24);
        let full = self.uart[u].rx.len() as u32 >= (conf1 & 0x1ff).max(1);
        self.uart[u].raw | 1 << 1 | 1 << 14 | full as u32 | (!self.uart[u].rx.is_empty() as u32) << 8
    }

    fn gpio_pending(&self) -> u32 {
        (0..22).filter(|p| self.r(GPIO + 0x74 + 4 * p) >> 13 & 1 != 0).fold(0, |m, p| m | 1 << p)
            & self.gpio_status
    }

    /// the cpu line that wants attention most, 0 for none
    pub fn pending_irq(&self) -> u32 {
        if self.sources == 0 {
            return 0;
        }
        let on = self.r(INTC + 0x104);
        let floor = self.r(INTC + 0x194);
        let mut best = (0, 0);
        for l in 1..32 {
            if on >> l & 1 == 1 && self.lines[l] & self.sources != 0 {
                let pri = self.r(INTC + 0x114 + 4 * l as u32) & 15;
                if pri >= floor.max(1) && pri > best.0 {
                    best = (pri, l as u32);
                }
            }
        }
        best.1
    }

    /// new levels on the input pins, edges turn into interrupts
    pub fn set_inputs(&mut self, levels: u32) {
        let (rise, fall) = (levels & !self.gpio_in, self.gpio_in & !levels);
        self.gpio_in = levels;
        for p in 0..22 {
            let hit = match self.r(GPIO + 0x74 + 4 * p) >> 7 & 7 {
                1 => rise >> p & 1,
                2 => fall >> p & 1,
                3 => (rise | fall) >> p & 1,
                4 => !levels >> p & 1,
                5 => levels >> p & 1,
                _ => 0,
            };
            if hit == 1 {
                self.gpio_status |= 1 << p;
                self.dirty = true;
            }
        }
    }

    /// pins that can change on their own
    pub fn has_pwm(&self) -> bool {
        (0..22).any(|p| (45..=50).contains(&(self.r(GPIO + 0x554 + 4 * p) & 0xff)))
    }

    fn pwm(&self, ch: u32, now: u64) -> bool {
        let c = LEDC + 0x14 * ch;
        let conf = self.r(c);
        if conf & 4 == 0 {
            return conf & 8 != 0;
        }
        let timer = self.r(LEDC + 0xa0 + 8 * (conf & 3));
        let bits = timer & 15;
        // divider has 8 fractional bits, count in 1/256 ticks
        let div = (timer >> 4 & 0x3ffff).max(256) as u64;
        let clk = match self.r(LEDC + 0xd0) & 3 {
            1 => 2,
            2 => 9,
            _ => 4,
        };
        let count = (now * 256 / (div * clk)) as u32 & ((1 << bits) - 1);
        let (from, duty) = (self.r(c + 4) & 0x3fff, self.r(c + 8) >> 4 & 0x7fff);
        count.wrapping_sub(from) < duty
    }

    pub fn pin(&self, p: u32, now: u64) -> PinDrive {
        let mux = self.r(IO_MUX + 4 + 4 * p);
        let sel = self.r(GPIO + 0x554 + 4 * p);
        // peripherals switch their own output on unless told otherwise
        let on = self.r(GPIO + 0x20) >> p & 1 == 1 || matches!(sel & 0xff, 53 | 54) && sel >> 10 & 1 == 0;
        let level = match sel & 0xff {
            0x80 => self.r(GPIO + 4) >> p & 1 == 1,
            s @ 45..=50 => self.pwm(s - 45, now),
            53 => self.i2c.scl,
            54 => self.i2c.sda,
            // serial lines idle high, other peripherals arent wired up yet
            s => matches!(s, 6 | 9),
        };
        // the first function on the uart pins skips the matrix
        let on = on && (mux >> 12 & 7 == 1);
        let uart = p == 21 && mux >> 12 & 7 == 0;
        PinDrive {
            out: if uart { Some(true) } else { on.then_some(level != (sel >> 9 & 1 == 1)) },
            pull_up: mux >> 8 & 1 == 1,
            pull_down: mux >> 7 & 1 == 1,
            open_drain: self.r(GPIO + 0x74 + 4 * p) >> 2 & 1 == 1,
            strength: (mux >> 10 & 3) as u8,
        }
    }

    pub fn usb_send(&mut self, data: &[u8]) {
        self.usb_rx.extend(data);
        self.dirty = true;
    }

    pub fn plug_usb(&mut self, on: bool) {
        self.usb_host = on;
        self.dirty = true;
    }
}

impl Chip {
    pub fn usb_send(&mut self, data: &[u8]) {
        self.io.usb_send(data);
    }

    /// everything the chip sent over usb since last time
    pub fn usb_take(&mut self) -> Vec<u8> {
        self.io.usb_tx.drain(..).collect()
    }

    /// everything that came out of the first uart
    pub fn uart_take(&mut self) -> Vec<u8> {
        self.io.uart_tx.drain(..).collect()
    }

    pub fn plug_usb(&mut self, on: bool) {
        self.io.plug_usb(on);
    }

    pub fn pin(&self, p: u32) -> PinDrive {
        self.io.pin(p, self.now())
    }

    /// true if any pin might be doing something new
    pub fn pins_moved(&mut self) -> bool {
        std::mem::take(&mut self.io.pins_changed)
    }

    /// a script moved a pin and the chip stopped there, so the wires can keep up
    pub fn take_edge(&mut self) -> bool {
        std::mem::take(&mut self.io.edge)
    }

    pub fn has_pwm(&self) -> bool {
        self.io.has_pwm()
    }

    /// ticks between changes on the wires outside, buses cant go faster than that
    pub fn set_grain(&mut self, ticks: u64) {
        self.io.i2c.grain = ticks.max(1);
    }

    /// volts on gpio 0 to 5 for the adc
    pub fn set_analog(&mut self, pin: usize, volts: f32) {
        self.io.adc[pin] = volts;
    }

    pub fn set_inputs(&mut self, levels: u32) {
        self.io.set_inputs(levels);
    }

    pub(crate) fn io_reset(&mut self, why: u32) {
        let now = self.now();
        let mut old = std::mem::take(&mut self.io);
        let mut io = Io {
            usb_host: old.usb_host,
            usb_tx: std::mem::take(&mut old.usb_tx),
            uart_tx: std::mem::take(&mut old.uart_tx),
            gpio_in: old.gpio_in,
            rng: old.rng,
            ..Io::new()
        };
        if why != reset::POWER_ON && !old.regs.is_empty() {
            // the rtc block stays alive through soft resets
            for a in (RTC_CNTL..RTC_CNTL + 0x130).step_by(4) {
                io.w(a, old.r(a));
            }
        }
        io.w(RTC_CNTL + 0x38, why);
        // rom watchdogs are on from the start so a dead flash reboots
        io.w(RTC_CNTL + 0x90, 1 << 12 | 4 << 28);
        io.w(RTC_CNTL + 0x94, 200_000);
        io.w(TIMG0 + 0x48, 1 << 14 | 3 << 29);
        io.w(TIMG0 + 0x4c, 1 << 16);
        io.w(TIMG0 + 0x50, 400_000_000);
        io.dog = [Watchdog { fed: now, done: 0 }; 3];
        // increments, divide by 1
        io.w(TIMG0, 0x6000_2000);
        io.w(TIMG1, 0x6000_2000);
        io.unit_base = [(now / 10).wrapping_neg(); 2];
        io.w(SYSTIMER, 0x4600_0000);
        io.w(SYSTEM + 0x58, 1 | 40 << 12);
        io.w(SYSTEM + 8, 4);
        // which way to boot: gpio 9 low means wait for a download
        io.w(GPIO + 0x38, io.gpio_in >> 9 << 3 & 8 | io.gpio_in >> 8 << 2 & 4);
        io.adc = old.adc;
        io.pins_changed = true;
        for p in 0..22 {
            io.w(GPIO + 0x554 + 4 * p, 0x80);
            // input on, medium drive. the boot button and uart pins have pull ups
            io.w(IO_MUX + 4 + 4 * p, 0x0a00 | (matches!(p, 9 | 20 | 21) as u32) << 8);
        }
        // chip revision v0.4 and a made up mac address in espressifs range
        io.w(EFUSE + 0x44, 0xf9c0_ffee);
        io.w(EFUSE + 0x48, 0x6055);
        io.w(EFUSE + 0x50, 4 << 18);
        // adc calibration is there, with nothing to correct
        io.w(EFUSE + 0x6c, 1);
        self.io = io;
    }

    /// handle resets and events, returns when to call again
    pub(crate) fn io_poll(&mut self, now: u64) -> u64 {
        if let Some(why) = self.io.want_reset.take() {
            self.reset(why);
        }
        if self.io.dirty || now >= self.io.deadline {
            let next = self.io.update(now);
            if self.io.want_reset.is_some() {
                return now;
            }
            next
        } else {
            self.io.deadline
        }
    }

    pub(crate) fn io_load(&mut self, at: u32) -> Option<u32> {
        let a = at.wrapping_sub(BASE) & !3;
        if at.wrapping_sub(BASE) >= SIZE {
            return None;
        }
        let now = self.now();
        let io = &mut self.io;
        let v = match a {
            0x23000..0x23100 => match a - SYSTIMER {
                4 | 8 => 1 << 29,
                0x40 => (io.unit_latch[0] >> 32) as u32 & 0xf_ffff,
                0x44 => io.unit_latch[0] as u32,
                0x48 => (io.unit_latch[1] >> 32) as u32 & 0xf_ffff,
                0x4c => io.unit_latch[1] as u32,
                0x68 => {
                    io.update(now);
                    io.systimer_raw
                }
                0x70 => io.systimer_raw & io.r(SYSTIMER + 0x64),
                _ => io.r(a),
            },
            0x1f000..0x1f100 | 0x20000..0x20100 => {
                let g = (a >= TIMG1) as usize;
                let b = TIMG0 + 0x1000 * g as u32;
                match a - b {
                    0x0c => 0,
                    0x68 => io.r(a) | 1 << 15,
                    0x6c => {
                        // how many crystal ticks fit in the asked number of slow clock ones
                        let c = io.r(b + 0x68);
                        let hz = [SLOW_HZ, 17_500_000 / 256, 32_768, SLOW_HZ][(c >> 13 & 3) as usize];
                        ((((c >> 16 & 0x7fff) as u64 * 40_000_000 / hz) as u32) << 7) | 1
                    }
                    0x74 => io.group_raw[g],
                    0x78 => io.group_raw[g] & io.r(b + 0x70),
                    0x80 => io.r(a) & !1,
                    _ => io.r(a),
                }
            }
            0x13000..0x13100 => {
                let v = io.i2c.load(a - I2C, io.r(a), io.r(I2C + 0x28), io.r(I2C + 0x18));
                if a - I2C == 0x1c {
                    io.dirty = true;
                    self.stop_at = 0;
                }
                v
            }
            0x43000..0x43100 => match a - USB {
                0 => {
                    let v = io.usb_out.pop_front().unwrap_or(0) as u32;
                    if io.usb_out.is_empty() {
                        io.dirty = true;
                        self.stop_at = 0;
                    }
                    v
                }
                4 => {
                    let room = io.usb_host || io.usb_in.len() < 64;
                    (room as u32) << 1 | (!io.usb_out.is_empty() as u32) << 2
                }
                8 => io.usb_raw,
                0xc => io.usb_raw & io.r(USB + 0x10),
                0x24 => (now / (1000 * TICKS_PER_US)) as u32 & 0x7ff,
                _ => io.r(a),
            },
            0x0..0x100 | 0x10000..0x10100 => {
                let u = (a >= UART1) as usize;
                match a & 0xff {
                    0 => {
                        let v = io.uart[u].rx.pop_front().unwrap_or(0) as u32;
                        io.dirty = true;
                        self.stop_at = 0;
                        v
                    }
                    4 => io.uart_raw(u),
                    8 => io.uart_raw(u) & io.r(a + 4),
                    0x1c => io.uart[u].rx.len().min(127) as u32,
                    0x6c => 0,
                    0x80 => io.r(a) & !(1 << 31),
                    _ => io.r(a),
                }
            }
            0x04000..0x04700 => match a - GPIO {
                0x3c => io.gpio_in,
                0x44 => io.gpio_status,
                0x5c => io.gpio_pending(),
                _ => io.r(a),
            },
            0x08000..0x08130 => match a - RTC_CNTL {
                0x10 => io.rtc_latch as u32,
                0x14 => (io.rtc_latch >> 32) as u32 & 0xffff,
                0x48 => io.r(RTC_CNTL + 0x44) & io.r(RTC_CNTL + 0x40),
                // main state machine idle and awake
                0xc8 => 1 << 27 | 1 << 19,
                _ => io.r(a),
            },
            // analog settings bus: never busy
            0x0e000..0x0e100 if a == ANA_I2C => io.r(a) & !(1 << 25),
            0x26000..0x27000 if a - SYSCON == 0xb0 => io.random(),
            0xc2000..0xc3000 => match a - INTC {
                0xf8 => io.sources as u32,
                0xfc => (io.sources >> 32) as u32,
                0x110 => (0..32).fold(0, |m, l| m | ((io.lines[l] & io.sources != 0) as u32) << l),
                _ => io.r(a),
            },
            0xc4000..0xc4400 => match a - EXTMEM {
                // cache operations finish instantly
                0x28 | 0x34 => io.r(a) | 2,
                0x1c => io.r(a) | 4,
                0x40 => io.r(a) | 8,
                0xb0 => 1,
                0xcc => io.r(a) & !4 | (io.r(a) & 1) << 2,
                _ => io.r(a),
            },
            _ => io.r(a),
        };
        if self.trace_io {
            eprintln!("{:08x} r {at:08x} = {v:08x}", self.pc);
        }
        Some(v)
    }

    pub(crate) fn io_store(&mut self, at: u32, v: u32, size: usize) -> bool {
        let a = at.wrapping_sub(BASE) & !3;
        if at.wrapping_sub(BASE) >= SIZE {
            return false;
        }
        if self.trace_io {
            eprintln!("{:08x} w {at:08x} = {v:08x}", self.pc);
        }
        let now = self.now();
        let io = &mut self.io;
        let v = if size == 4 {
            v
        } else {
            let sh = 8 * (at & 3);
            let mask = ((1u32 << (8 * size)) - 1) << sh;
            io.r(a) & !mask | v << sh & mask
        };
        io.dirty = true;
        self.stop_at = 0;
        io.pins_changed |= matches!(a, 0x4000..0x4700 | 0x9000..0x9100 | 0x19000..0x19100);
        match a {
            0x23000..0x23100 => {
                io.w(a, v);
                match a - SYSTIMER {
                    o @ (4 | 8) if v & 1 << 30 != 0 => {
                        let u = (o / 4 - 1) as usize;
                        io.unit_latch[u] = io.unit(u, now);
                    }
                    o @ (0x5c | 0x60) => {
                        let u = (o - 0x5c) / 4;
                        let hi = io.r(SYSTIMER + 0xc + 8 * u) as u64;
                        let to = hi << 32 | io.r(SYSTIMER + 0x10 + 8 * u) as u64;
                        io.unit_base[u as usize] = to.wrapping_sub(now / 10);
                    }
                    // a comparator takes its new target
                    o @ (0x50 | 0x54 | 0x58) => {
                        let t = (o - 0x50) / 4;
                        io.arm(t, now);
                    }
                    0 => (0..3).for_each(|t| {
                        if v >> (24 - t) & 1 == 0 {
                            io.alarm[t as usize] = None;
                        } else if io.alarm[t as usize].is_none() && io.systimer_raw >> t & 1 == 0 {
                            io.arm(t, now);
                        }
                    }),
                    o @ (0x34 | 0x38 | 0x3c) if v & 1 << 30 != 0 => io.arm((o - 0x34) / 4, now),
                    0x6c => io.systimer_raw &= !v,
                    _ => {}
                }
            }
            0x1f000..0x1f100 | 0x20000..0x20100 => {
                let g = (a >= TIMG1) as usize;
                let b = TIMG0 + 0x1000 * g as u32;
                match a - b {
                    0 => {
                        // hold the count while the settings change
                        io.group_timer[g] = (io.group_time(g, now).0, now);
                        io.w(a, v & !(1 << 12));
                    }
                    0x0c => {
                        let t = io.group_time(g, now).0;
                        io.w(b + 4, t as u32);
                        io.w(b + 8, (t >> 32) as u32);
                    }
                    0x20 => io.group_reload(g, now),
                    0x48..=0x60 if io.r(b + 0x64) != 0x50d8_3aa1 && io.r(b + 0x64) != 0 => {}
                    0x60 => io.dog[g] = Watchdog { fed: now, done: 0 },
                    0x48 => {
                        if v >> 31 != io.r(a) >> 31 {
                            io.dog[g] = Watchdog { fed: now, done: 0 };
                        }
                        io.w(a, v);
                    }
                    0x7c => io.group_raw[g] &= !v,
                    _ => io.w(a, v),
                }
            }
            0x40000..0x40400 => {
                match a - SARADC {
                    0x20 if v & 1 << 29 != 0 => {
                        let (ch, atten) = (v >> 25 & 15, v >> 23 & 3);
                        // adc1 is gpio 0 to 4, adc2 only has gpio 5
                        let two = v & 1 << 30 != 0;
                        let volts = io.adc.get(if two { 5 } else { ch as usize }).copied().unwrap_or(0.0);
                        // 2000 counts at 0.4, 0.55, 0.75 and 1.37 V, same as the calibration says
                        let full = [0.819, 1.126, 1.536, 2.805][atten as usize];
                        let raw = (volts / full * 4095.0).clamp(0.0, 4095.0) as u32;
                        io.w(SARADC + if two { 0x30 } else { 0x2c }, ch << 13 | raw);
                        io.w(SARADC + 0x44, io.r(SARADC + 0x44) | if two { 1 << 30 } else { 1 << 31 });
                        io.w(a, v);
                    }
                    0x4c => io.w(SARADC + 0x44, io.r(SARADC + 0x44) & !v),
                    _ => io.w(a, v),
                }
            }
            0x43000..0x43100 => match a - USB {
                0 if io.usb_in.len() < 64 => io.usb_in.push(v as u8),
                0 => {}
                0x14 => io.usb_raw &= !v,
                _ => io.w(a, v),
            },
            0x0..0x100 | 0x10000..0x10100 => {
                let u = (a >= UART1) as usize;
                match a & 0xff {
                    0 if u == 0 => io.uart_tx.push_back(v as u8),
                    0 => {}
                    0x10 => io.uart[u].raw &= !v,
                    0x20 => {
                        if v & 1 << 17 != 0 {
                            io.uart[u].rx.clear();
                        }
                        io.w(a, v);
                    }
                    _ => io.w(a, v),
                }
            }
            0x04000..0x04700 => {
                let was = (io.r(GPIO + 4), io.r(GPIO + 0x20));
                match a - GPIO {
                    0x08 => io.w(GPIO + 4, io.r(GPIO + 4) | v),
                    0x0c => io.w(GPIO + 4, io.r(GPIO + 4) & !v),
                    0x24 => io.w(GPIO + 0x20, io.r(GPIO + 0x20) | v),
                    0x28 => io.w(GPIO + 0x20, io.r(GPIO + 0x20) & !v),
                    0x44 => io.gpio_status = v,
                    0x48 => io.gpio_status |= v,
                    0x4c => {
                        io.gpio_status &= !v;
                        // level interrupts come straight back
                        io.set_inputs(io.gpio_in);
                    }
                    0x38 | 0x3c => {}
                    _ => io.w(a, v),
                }
                io.edge |= was != (io.r(GPIO + 4), io.r(GPIO + 0x20));
            }
            0x08000..0x08130 => match a - RTC_CNTL {
                0 => {
                    io.w(a, v & !(1 << 31 | 1 << 5));
                    if v >> 31 == 1 {
                        io.want_reset = Some(reset::SW_SYS);
                    } else if v & 1 << 5 != 0 {
                        io.want_reset = Some(reset::SW_CPU);
                    }
                }
                0x0c if v >> 31 == 1 => io.rtc_latch = now / 1000 * SLOW_HZ / 160_000,
                // the cause bits are read only
                0x38 => io.w(a, v & !0xfff | io.r(a) & 0xfff),
                0x4c => io.w(RTC_CNTL + 0x44, io.r(RTC_CNTL + 0x44) & !v),
                0x90..=0xa4 if io.r(RTC_CNTL + 0xa8) != 0x50d8_3aa1 => {}
                0xa4 => io.dog[2] = Watchdog { fed: now, done: 0 },
                0x90 => {
                    if v >> 31 != io.r(a) >> 31 {
                        io.dog[2] = Watchdog { fed: now, done: 0 };
                    }
                    io.w(a, v);
                }
                0x100 => io.w(RTC_CNTL + 0x40, io.r(RTC_CNTL + 0x40) | v),
                0x104 => io.w(RTC_CNTL + 0x40, io.r(RTC_CNTL + 0x40) & !v),
                _ => io.w(a, v),
            },
            0x13000..0x13100 => {
                let v = io.i2c.store(a - I2C, v, now);
                io.w(a, v);
                io.pins_changed = true;
            }
            // pwm channel: the running duty follows the set one, no hardware fades
            0x19000..0x19078 => {
                io.w(a, v);
                if (a - LEDC) % 0x14 == 8 {
                    io.w(a + 8, v);
                }
                if (a - LEDC) % 0x14 == 12 {
                    io.w(a, v & !(1 << 31));
                }
            }
            // fuses are read only, commands finish instantly
            0x08800..0x08a00 => match a - EFUSE {
                0x2c..=0x178 => {}
                0x1d4 => io.w(a, v & !3),
                _ => io.w(a, v),
            },
            0x02000..0x02400 => {
                io.w(a, v);
                if a == SPI1 && v != 0 {
                    self.flash_command(v);
                    self.io.w(a, 0);
                }
            }
            0x3b000..0x3b100 => {
                io.w(a, v);
                match a - SHA {
                    0x10 | 0x14 => {
                        let mode = io.r(SHA);
                        let text = std::array::from_fn(|i| io.r(SHA + 0x80 + 4 * i as u32).swap_bytes());
                        let mut h = if a - SHA == 0x10 {
                            sha::start(mode)
                        } else {
                            std::array::from_fn(|i| io.r(SHA + 0x40 + 4 * i as u32).swap_bytes())
                        };
                        sha::block(mode, &mut h, &text);
                        for (i, h) in h.iter().enumerate() {
                            io.w(SHA + 0x40 + 4 * i as u32, h.swap_bytes());
                        }
                    }
                    _ => {}
                }
            }
            0xc0000..0xc1000 => {
                io.w(a, v);
                if a == SYSTEM + 8 || a == SYSTEM + 0x58 {
                    let clk = io.r(SYSTEM + 0x58);
                    let div = (clk & 0x3ff) as u64 + 1;
                    let pace = match clk >> 10 & 3 {
                        1 => [2, 1, 2, 2][(io.r(SYSTEM + 8) & 3) as usize],
                        2 => 9 * div,
                        _ => 4 * div,
                    };
                    self.set_pace(pace);
                }
            }
            0xc2000..0xc3000 => {
                io.w(a, v);
                if a - INTC < 0xf8 {
                    let bit = 1u64 << ((a - INTC) / 4);
                    io.lines.iter_mut().for_each(|l| *l &= !bit);
                    io.lines[(v & 31) as usize] |= bit;
                }
            }
            0xc5000..0xc5200 => {
                io.w(a, v);
                self.map_flash(((a - MMU) / 4) as usize, v);
            }
            _ => io.w(a, v),
        }
        true
    }

    /// the flash chip hanging off the spi1 controller
    fn flash_command(&mut self, go: u32) {
        let io = &mut self.io;
        let user = io.r(SPI1 + 0x18);
        let addr = io.r(SPI1 + 4);
        let out_len = if user >> 27 & 1 == 1 { (io.r(SPI1 + 0x24) & 0x3ff) as usize / 8 + 1 } else { 0 };
        let in_len = if user >> 28 & 1 == 1 { (io.r(SPI1 + 0x28) & 0x3ff) as usize / 8 + 1 } else { 0 };
        // either a raw command, or one of the ones with its own start bit
        let (cmd, out_len, in_len, addr) = match 31 - go.leading_zeros() {
            31 => (0x03, 0, in_len.max(4), addr & 0xff_ffff),
            30 => (0x06, 0, 0, 0),
            29 => (0x04, 0, 0, 0),
            28 => (0x9f, 0, 3, 0),
            27 => (0x05, 0, 1, 0),
            26 => (0x01, 1, 0, 0),
            25 => (0x02, (addr >> 24) as usize, 0, addr & 0xff_ffff),
            24 => (0x20, 0, 0, addr & 0xff_ffff),
            23 => (0xd8, 0, 0, addr & 0xff_ffff),
            22 => (0xc7, 0, 0, 0),
            18 => (io.r(SPI1 + 0x20) & 0xff, out_len, in_len, addr),
            _ => return,
        };
        let mut buf = [0u8; 64];
        for i in 0..16 {
            buf[i * 4..i * 4 + 4].copy_from_slice(&io.r(SPI1 + 0x58 + 4 * i as u32).to_le_bytes());
        }
        let (out_len, in_len) = (out_len.min(64), in_len.min(64));
        let at = addr as usize & (FLASH_SIZE - 1);
        let mut reply = [0u8; 64];
        let mut erase = 0;
        match cmd {
            0x03 | 0x0b | 0x3b | 0x6b | 0xbb | 0xeb => {
                for (i, b) in reply[..in_len].iter_mut().enumerate() {
                    *b = self.mem[FLASH + (at + i) % FLASH_SIZE];
                }
            }
            0x9f => reply[..3].copy_from_slice(&[0xef, 0x40, 0x16]),
            0x05 => reply[0] = io.flash_status[0] | (io.flash_wel as u8) << 1,
            0x35 => reply[0] = io.flash_status[1],
            0x15 => reply[0] = io.flash_status[2],
            0x4b => reply[..8].copy_from_slice(b"polymer\x01"),
            0x06 => io.flash_wel = true,
            0x04 => io.flash_wel = false,
            0x01 | 0x31 | 0x11 if io.flash_wel => {
                let first = [0x01, 0x31, 0x11].iter().position(|c| *c == cmd).unwrap();
                for i in 0..out_len.min(3 - first) {
                    io.flash_status[first + i] = buf[i] & if first + i == 0 { 0xfc } else { 0xff };
                }
                io.flash_wel = false;
            }
            // programming can only clear bits, and wraps inside its 256 byte page
            0x02 if io.flash_wel => {
                for (i, b) in buf[..out_len].iter().enumerate() {
                    self.mem[FLASH + (at & !255 | (at + i) & 255)] &= b;
                }
                io.flash_wel = false;
                self.flash_changed(at & !255, 256);
            }
            0x20 => erase = 4096,
            0x52 => erase = 32768,
            0xd8 => erase = 65536,
            0xc7 | 0x60 => erase = FLASH_SIZE,
            _ => {}
        }
        if erase > 0 && self.io.flash_wel {
            let at = at & !(erase - 1);
            self.mem[FLASH + at..FLASH + at + erase].fill(0xff);
            self.io.flash_wel = false;
            self.flash_changed(at, erase);
        }
        if cmd == 0x05 {
            // the rom reads status from its own register too
            self.io.w(SPI1 + 0x2c, reply[0] as u32);
        }
        for i in 0..in_len.div_ceil(4) {
            let w = u32::from_le_bytes(reply[i * 4..i * 4 + 4].try_into().unwrap());
            self.io.w(SPI1 + 0x58 + 4 * i as u32, w);
        }
    }
}

impl Io {
    fn arm(&mut self, t: u32, now: u64) {
        let conf = self.r(SYSTIMER + 0x34 + 4 * t);
        if self.r(SYSTIMER) >> (24 - t) & 1 == 0 {
            return;
        }
        self.alarm[t as usize] = Some(if conf & 1 << 30 != 0 {
            self.unit((conf >> 31) as usize, now) + (conf & 0x3ff_ffff) as u64
        } else {
            (self.r(SYSTIMER + 0x1c + 8 * t) as u64) << 32 | self.r(SYSTIMER + 0x20 + 8 * t) as u64
        });
    }
}
