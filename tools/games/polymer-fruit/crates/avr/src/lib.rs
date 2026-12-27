//! atmega328p, the chip on an arduino uno and nano. counts every cycle

mod cpu;
mod io;
mod timer;
pub mod sketch;

pub use io::Pin;

pub const HZ: f64 = 16e6;
pub const FLASH: usize = 0x8000;
pub const EEPROM: usize = 1024;

/// intel hex to bytes
pub fn read_hex(text: &str) -> Result<Vec<u8>, String> {
    let mut out = vec![];
    let mut base = 0usize;
    for (n, line) in text.lines().map(str::trim).enumerate().filter(|l| !l.1.is_empty()) {
        let bad = |why: &str| format!("line {}: {why}", n + 1);
        let hex = line.strip_prefix(':').ok_or_else(|| bad("not a hex file"))?;
        if !hex.is_ascii() || hex.len() % 2 != 0 {
            return Err(bad("cut off"));
        }
        let b: Vec<u8> = (0..hex.len() / 2)
            .map(|i| u8::from_str_radix(&hex[i * 2..i * 2 + 2], 16))
            .collect::<Result<_, _>>()
            .map_err(|_| bad("not a hex file"))?;
        if b.len() < 5 || b.len() != b[0] as usize + 5 {
            return Err(bad("cut off"));
        }
        if b.iter().fold(0u8, |a, b| a.wrapping_add(*b)) != 0 {
            return Err(bad("checksum is wrong"));
        }
        let data = &b[4..b.len() - 1];
        let word = |d: &[u8]| (d.first().copied().unwrap_or(0) as usize) << 8 | d.get(1).copied().unwrap_or(0) as usize;
        match b[3] {
            0 => {
                let at = base + word(&b[1..3]);
                if at + data.len() > FLASH {
                    return Err("too big, or for a different chip. this one has 32 KB".into());
                }
                if out.len() < at + data.len() {
                    out.resize(at + data.len(), 0xff);
                }
                out[at..at + data.len()].copy_from_slice(data);
            }
            1 => break,
            2 => base = word(data) << 4,
            4 => base = word(data) << 16,
            _ => {}
        }
    }
    if out.is_empty() { Err("nothing in there".into()) } else { Ok(out) }
}

pub struct Avr {
    pub(crate) r: [u8; 32],
    pub(crate) pc: u16,
    pub(crate) sp: u16,
    pub(crate) sreg: u8,
    pub(crate) ram: Vec<u8>,
    flash: Vec<u16>,
    pub(crate) now: u64,
    pub(crate) asleep: bool,
    /// interrupts wait one more instruction after sei and reti
    pub(crate) hold: bool,
    pub(crate) io: io::Io,
}

impl Avr {
    pub fn new(flash: &[u8], eeprom: &[u8]) -> Self {
        let mut a = Self {
            r: [0; 32],
            pc: 0,
            sp: 0x8ff,
            sreg: 0,
            ram: vec![0; 0x800],
            flash: vec![0xffff; FLASH / 2],
            now: 0,
            asleep: false,
            hold: false,
            io: io::Io::new(eeprom),
        };
        a.load(flash);
        a
    }

    pub fn load(&mut self, flash: &[u8]) {
        self.flash.fill(0xffff);
        for (w, b) in self.flash.iter_mut().zip(flash.chunks(2)) {
            *w = b[0] as u16 | (*b.get(1).unwrap_or(&0xff) as u16) << 8;
        }
        self.reset(true);
    }

    pub fn reset(&mut self, power: bool) {
        (self.pc, self.sp, self.sreg, self.asleep, self.hold) = (0, 0x8ff, 0, false, false);
        if power {
            self.ram.fill(0);
            self.r = [0; 32];
        }
        self.io.reset(self.now, power);
    }

    pub fn now(&self) -> u64 {
        self.now
    }

    /// run until this cycle, or a hair past it
    pub fn run(&mut self, until: u64) {
        while self.now < until {
            if self.now >= self.io.next {
                self.io.events(self.now);
                if self.io.want_reset {
                    self.reset(false);
                }
            }
            if self.io.irq != 0 {
                if self.asleep {
                    self.asleep = false;
                    self.now += 4;
                }
                if self.sreg & 0x80 != 0 && !self.hold {
                    self.interrupt();
                }
            }
            self.hold = false;
            if self.asleep {
                self.now = self.io.next.clamp(self.now + 1, until.max(self.now + 1));
                continue;
            }
            self.step();
        }
    }

    fn interrupt(&mut self) {
        let v = self.io.irq.trailing_zeros();
        self.io.taken(v);
        let pc = self.pc;
        self.push(pc as u8);
        self.push((pc >> 8) as u8);
        self.sreg &= 0x7f;
        self.pc = v as u16 * 2;
        self.now += 4;
    }

    #[inline]
    pub(crate) fn fetch(&self, at: u16) -> u16 {
        self.flash[at as usize & 0x3fff]
    }

    #[inline]
    pub(crate) fn read(&mut self, a: u16) -> u8 {
        match a {
            0x100..0x900 => self.ram[a as usize - 0x100],
            0..0x20 => self.r[a as usize],
            0x5d => self.sp as u8,
            0x5e => (self.sp >> 8) as u8,
            0x5f => self.sreg,
            0x20..0x100 => self.io.read(a as u8, self.now),
            _ => 0,
        }
    }

    #[inline]
    pub(crate) fn write(&mut self, a: u16, v: u8) {
        match a {
            0x100..0x900 => self.ram[a as usize - 0x100] = v,
            0..0x20 => self.r[a as usize] = v,
            0x5d => self.sp = self.sp & 0xff00 | v as u16,
            0x5e => self.sp = self.sp & 0xff | (v as u16) << 8,
            0x5f => self.sreg = v,
            0x20..0x100 => self.io.write(a as u8, v, self.now),
            _ => {}
        }
    }

    pub(crate) fn push(&mut self, v: u8) {
        self.write(self.sp, v);
        self.sp = self.sp.wrapping_sub(1);
    }

    pub(crate) fn pop(&mut self) -> u8 {
        self.sp = self.sp.wrapping_add(1);
        self.read(self.sp)
    }

    /// port b is 0 to 7, c is 8 to 15, d is 16 to 23
    pub fn pin(&self, i: usize) -> Pin {
        self.io.pin(i, self.now)
    }

    /// true if a pin did something since the last time this was asked
    pub fn pins_moved(&mut self) -> bool {
        std::mem::take(&mut self.io.moved) | self.io.shifting(self.now)
    }

    /// what every pin reads, same order as `pin`
    pub fn set_inputs(&mut self, bits: u32) {
        self.io.set_inputs(bits, self.now);
    }

    /// volts on a0 to a7
    pub fn set_analog(&mut self, ch: usize, volts: f32) {
        self.io.volts[ch] = volts;
    }

    /// how many cycles go by between looks at the pins
    pub fn set_grain(&mut self, cycles: u64) {
        self.io.grain = cycles.max(1);
    }

    /// supply and aref volts
    pub fn set_reference(&mut self, vcc: f32, aref: f32) {
        (self.io.vcc, self.io.aref) = (vcc, aref);
    }

    /// bytes from the usb chip, they come in at the speed the sketch set
    pub fn serial_send(&mut self, b: &[u8]) {
        self.io.usb_in.extend(b);
        self.io.next = 0;
    }

    pub fn serial_idle(&self) -> bool {
        self.io.usb_in.is_empty()
    }

    pub fn serial_take(&mut self) -> Vec<u8> {
        std::mem::take(&mut self.io.usb_out)
    }

    pub fn eeprom(&self) -> &[u8] {
        &self.io.eeprom
    }

    pub fn eeprom_changed(&mut self) -> bool {
        std::mem::take(&mut self.io.eeprom_dirty)
    }

    pub fn reg(&self, i: usize) -> u8 {
        self.r[i]
    }

    pub fn peek(&self, a: u16) -> u8 {
        self.ram[a as usize - 0x100]
    }
}
