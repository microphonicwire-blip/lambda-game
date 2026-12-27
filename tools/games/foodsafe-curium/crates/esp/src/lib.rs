//! an esp32-c3 that runs the real firmware, instruction by instruction.
//! time is counted in ticks of 1/160 of a microsecond, whatever speed the cpu is set to

mod cpu;
mod i2c;
mod io;
mod mem;
mod sha;

pub use io::PinDrive;
use mem::*;

pub const TICKS_PER_US: u64 = 160;

pub struct Chip {
    x: [u32; 64],
    pub pc: u32,
    pub(crate) csr: cpu::Csrs,
    mem: Vec<u8>,
    ops: Vec<cpu::Op>,
    /// which 64 byte blocks of ram have decoded code in them
    has_code: Vec<bool>,
    map: Vec<u32>,
    pub(crate) io: io::Io,
    pub cycles: u64,
    stop_at: u64,
    waiting: bool,
    /// ticks per cpu cycle, and the moment that last changed
    pace: u64,
    pace_from: (u64, u64),
    /// (pc, cause, value) of the latest crash the firmware got told about
    pub last_fault: Option<(u32, u32, u32)>,
    /// flash was written since this was last cleared
    pub flash_dirty: bool,
    pub trace_io: bool,
}

impl Chip {
    /// `rom` is the mask rom from 0x40000000, `flash` gets padded with empty flash
    pub fn new(rom: &[u8], flash: &[u8]) -> Self {
        let mut mem = vec![0; TOTAL];
        mem[ROM..ROM + rom.len().min(ROM_SIZE)].copy_from_slice(&rom[..rom.len().min(ROM_SIZE)]);
        mem[FLASH..FLASH + FLASH_SIZE].fill(0xff);
        let n = flash.len().min(FLASH_SIZE);
        mem[FLASH..FLASH + n].copy_from_slice(&flash[..n]);
        let mut c = Self {
            x: [0; 64],
            pc: 0,
            csr: default(),
            ops: vec![cpu::EMPTY; TOTAL / 2],
            has_code: vec![false; (RAM_END >> 6) + 2],
            mem,
            map: blank_map(),
            io: io::Io::new(),
            cycles: 0,
            stop_at: 0,
            waiting: false,
            pace: 8,
            pace_from: (0, 0),
            last_fault: None,
            flash_dirty: false,
            trace_io: false,
        };
        c.reset(io::reset::POWER_ON);
        c
    }

    /// power was cut: ram is gone too
    pub fn power_on(&mut self) {
        self.mem[..RAM_END].fill(0);
        self.ops[..RAM_END / 2].fill(cpu::EMPTY);
        self.reset(io::reset::POWER_ON);
    }

    pub(crate) fn reset(&mut self, why: u32) {
        self.x = [0; 64];
        self.pc = 0x4000_0000;
        self.csr = default();
        self.waiting = false;
        self.map = blank_map();
        self.io_reset(why);
        // runs off the 40 MHz crystal halved until the bootloader turns the pll on
        self.set_pace(8);
        self.stop_at = 0;
    }

    pub fn now(&self) -> u64 {
        self.pace_from.0 + (self.cycles - self.pace_from.1) * self.pace
    }

    pub(crate) fn set_pace(&mut self, ticks_per_cycle: u64) {
        self.pace_from = (self.now(), self.cycles);
        self.pace = ticks_per_cycle;
    }

    /// run until `until` ticks or a script moves a pin. can overshoot by an instruction
    pub fn run(&mut self, until: u64) {
        self.io.edge = false;
        while self.now() < until && !self.io.edge {
            let now = self.now();
            let next = self.io_poll(now);
            let irq = self.io.pending_irq();
            if irq != 0 {
                self.waiting = false;
                if self.csr.irqs_on() {
                    self.trap(1 << 31 | irq, 0);
                }
            }
            let stop = next.min(until);
            self.stop_at = self.pace_from.1 + stop.saturating_sub(self.pace_from.0).div_ceil(self.pace);
            if self.waiting {
                self.cycles = self.cycles.max(self.stop_at);
                self.waiting = irq == 0;
            } else {
                self.exec();
            }
        }
    }

    pub fn reg(&self, i: usize) -> u32 {
        self.x[i]
    }
}

pub(crate) fn default<T: Default>() -> T {
    T::default()
}
