//! the risc-v core: rv32imc with espressifs interrupt controller bolted on.
//! every instruction is decoded once into an `Op` and kept, see `Chip::exec`

use crate::Chip;
use crate::mem::{NOWHERE, PAGE_BITS, PAGE_MASK, RAM_END};

/// decoded instruction. `code` is the K value times two, plus one for 4 byte instructions
#[derive(Clone, Copy)]
#[repr(C)]
pub struct Op {
    code: u8,
    rd: u8,
    a: u8,
    b: u8,
    imm: i32,
}

pub const EMPTY: Op = Op { code: 0, rd: 0, a: 0, b: 0, imm: 0 };

/// writes to x0 land here and get ignored
const SINK: u8 = 32;

macro_rules! kinds {
    ($($n:ident)*) => { #[allow(non_camel_case_types, dead_code, clippy::upper_case_acronyms)] #[repr(u8)] enum K { $($n),* }  $(#[allow(dead_code)] const $n: u8 = K::$n as u8;)* };
}
kinds! { DECODE LUI AUIPC JAL JALR BEQ BNE BLT BGE BLTU BGEU LB LH LW LBU LHU SB SH SW
ADDI SLTI SLTIU XORI ORI ANDI SLLI SRLI SRAI ADD SUB SLL SLT SLTU XOR SRL SRA OR AND
MUL MULH MULHSU MULHU DIV DIVU REM REMU FENCE ECALL EBREAK MRET WFI
CSRRW CSRRS CSRRC CSRRWI CSRRSI CSRRCI ILLEGAL }

pub mod cause {
    pub const FETCH: u32 = 1;
    pub const ILLEGAL: u32 = 2;
    pub const BREAK: u32 = 3;
    pub const LOAD: u32 = 5;
    pub const STORE: u32 = 7;
    pub const ECALL: u32 = 11;
}

fn bits(w: u32, hi: u32, lo: u32) -> u32 {
    (w >> lo) & ((1 << (hi - lo + 1)) - 1)
}

fn sext(v: u32, n: u32) -> i32 {
    ((v << (32 - n)) as i32) >> (32 - n)
}

fn op(k: u8, rd: u32, a: u32, b: u32, imm: i32) -> Op {
    Op { code: k << 1, rd: if rd == 0 { SINK } else { rd as u8 }, a: a as u8, b: b as u8, imm }
}

fn decode32(w: u32) -> Op {
    let (rd, f3, a, b, f7) = (bits(w, 11, 7), bits(w, 14, 12), bits(w, 19, 15), bits(w, 24, 20), w >> 25);
    let i = w as i32 >> 20;
    let bad = op(ILLEGAL, 0, 0, 0, w as i32);
    let mut o = match w & 0x7f {
        0x37 => op(LUI, rd, 0, 0, (w & 0xffff_f000) as i32),
        0x17 => op(AUIPC, rd, 0, 0, (w & 0xffff_f000) as i32),
        0x6f => {
            let v = bits(w, 31, 31) << 20 | bits(w, 19, 12) << 12 | bits(w, 20, 20) << 11 | bits(w, 30, 21) << 1;
            op(JAL, rd, 0, 0, sext(v, 21))
        }
        0x67 if f3 == 0 => op(JALR, rd, a, 0, i),
        0x63 => {
            let v = bits(w, 31, 31) << 12 | bits(w, 7, 7) << 11 | bits(w, 30, 25) << 5 | bits(w, 11, 8) << 1;
            match f3 {
                0 | 1 => op(BEQ + f3 as u8, 0, a, b, sext(v, 13)),
                4..=7 => op(BLT + f3 as u8 - 4, 0, a, b, sext(v, 13)),
                _ => bad,
            }
        }
        0x03 => match f3 {
            0..=2 => op(LB + f3 as u8, rd, a, 0, i),
            4 | 5 => op(LBU + f3 as u8 - 4, rd, a, 0, i),
            _ => bad,
        },
        0x23 if f3 < 3 => op(SB + f3 as u8, 0, a, b, sext(f7 << 5 | rd, 12)),
        0x13 => match f3 {
            0 => op(ADDI, rd, a, 0, i),
            1 if f7 == 0 => op(SLLI, rd, a, 0, b as i32),
            2 => op(SLTI, rd, a, 0, i),
            3 => op(SLTIU, rd, a, 0, i),
            4 => op(XORI, rd, a, 0, i),
            5 if f7 == 0 => op(SRLI, rd, a, 0, b as i32),
            5 if f7 == 0x20 => op(SRAI, rd, a, 0, b as i32),
            6 => op(ORI, rd, a, 0, i),
            7 => op(ANDI, rd, a, 0, i),
            _ => bad,
        },
        0x33 => {
            let k = match (f7, f3) {
                (0, _) => [ADD, SLL, SLT, SLTU, XOR, SRL, OR, AND][f3 as usize],
                (0x20, 0) => SUB,
                (0x20, 5) => SRA,
                (1, _) => MUL + f3 as u8,
                _ => return Op { code: bad.code | 1, ..bad },
            };
            op(k, rd, a, b, 0)
        }
        0x0f => op(FENCE, 0, 0, 0, 0),
        0x73 => match (f3, w >> 20) {
            (0, 0) => op(ECALL, 0, 0, 0, 0),
            (0, 1) => op(EBREAK, 0, 0, 0, 0),
            (0, 0x302) => op(MRET, 0, 0, 0, 0),
            (0, 0x105) => op(WFI, 0, 0, 0, 0),
            (1..=3, csr) => op(CSRRW + f3 as u8 - 1, rd, a, 0, csr as i32),
            (5..=7, csr) => op(CSRRWI + f3 as u8 - 5, rd, a, 0, csr as i32),
            _ => bad,
        },
        _ => bad,
    };
    o.code |= 1;
    o
}

fn decode16(h: u32) -> Op {
    let bad = op(ILLEGAL, 0, 0, 0, h as i32);
    let (rd, rs2) = (bits(h, 11, 7), bits(h, 6, 2));
    // the 3 bit register fields mean x8 to x15
    let (hi, lo) = (bits(h, 9, 7) + 8, bits(h, 4, 2) + 8);
    let imm6 = sext(bits(h, 12, 12) << 5 | rs2, 6);
    let shamt = (bits(h, 12, 12) << 5 | rs2) as i32;
    let j = || {
        let v = bits(h, 12, 12) << 11
            | bits(h, 11, 11) << 4
            | bits(h, 10, 9) << 8
            | bits(h, 8, 8) << 10
            | bits(h, 7, 7) << 6
            | bits(h, 6, 6) << 7
            | bits(h, 5, 3) << 1
            | bits(h, 2, 2) << 5;
        sext(v, 12)
    };
    let br = || {
        let v = bits(h, 12, 12) << 8
            | bits(h, 11, 10) << 3
            | bits(h, 6, 5) << 6
            | bits(h, 4, 3) << 1
            | bits(h, 2, 2) << 5;
        sext(v, 9)
    };
    let word = (bits(h, 12, 10) << 3 | bits(h, 6, 6) << 2 | bits(h, 5, 5) << 6) as i32;
    match (h & 3, h >> 13) {
        (0, 0) => {
            let v = bits(h, 12, 11) << 4 | bits(h, 10, 7) << 6 | bits(h, 6, 6) << 2 | bits(h, 5, 5) << 3;
            if v == 0 { bad } else { op(ADDI, lo, 2, 0, v as i32) }
        }
        (0, 2) => op(LW, lo, hi, 0, word),
        (0, 6) => op(SW, 0, hi, lo, word),
        (1, 0) => op(ADDI, rd, rd, 0, imm6),
        (1, 1) => op(JAL, 1, 0, 0, j()),
        (1, 2) => op(ADDI, rd, 0, 0, imm6),
        (1, 3) if rd == 2 => {
            let v = bits(h, 12, 12) << 9
                | bits(h, 6, 6) << 4
                | bits(h, 5, 5) << 6
                | bits(h, 4, 3) << 7
                | bits(h, 2, 2) << 5;
            if v == 0 { bad } else { op(ADDI, 2, 2, 0, sext(v, 10)) }
        }
        (1, 3) if imm6 != 0 => op(LUI, rd, 0, 0, imm6 << 12),
        (1, 4) => match (bits(h, 11, 10), bits(h, 12, 12), bits(h, 6, 5)) {
            (0, 0, _) => op(SRLI, hi, hi, 0, shamt),
            (1, 0, _) => op(SRAI, hi, hi, 0, shamt),
            (2, ..) => op(ANDI, hi, hi, 0, imm6),
            (3, 0, f) => op([SUB, XOR, OR, AND][f as usize], hi, hi, lo, 0),
            _ => bad,
        },
        (1, 5) => op(JAL, 0, 0, 0, j()),
        (1, 6) => op(BEQ, 0, hi, 0, br()),
        (1, 7) => op(BNE, 0, hi, 0, br()),
        (2, 0) if shamt < 32 => op(SLLI, rd, rd, 0, shamt),
        (2, 2) if rd != 0 => {
            op(LW, rd, 2, 0, (bits(h, 12, 12) << 5 | bits(h, 6, 4) << 2 | bits(h, 3, 2) << 6) as i32)
        }
        (2, 4) => match (bits(h, 12, 12), rd, rs2) {
            (0, 0, 0) => bad,
            (0, r, 0) => op(JALR, 0, r, 0, 0),
            (0, r, s) => op(ADD, r, 0, s, 0),
            (1, 0, 0) => op(EBREAK, 0, 0, 0, 0),
            (1, r, 0) => op(JALR, 1, r, 0, 0),
            (_, r, s) => op(ADD, r, r, s, 0),
        },
        (2, 6) => op(SW, 0, 2, rs2, (bits(h, 12, 9) << 2 | bits(h, 8, 7) << 6) as i32),
        _ => bad,
    }
}

/// machine state besides the registers
#[derive(Default)]
pub struct Csrs {
    pub mstatus: u32,
    pub mtvec: u32,
    pub mscratch: u32,
    pub mepc: u32,
    pub mcause: u32,
    pub mtval: u32,
    /// pmp, debug triggers and other things that just remember what they were told
    other: std::collections::HashMap<u32, u32>,
    count_base: u64,
}

const MIE: u32 = 1 << 3;
const MPIE: u32 = 1 << 7;

impl Csrs {
    pub fn irqs_on(&self) -> bool {
        self.mstatus & MIE != 0
    }
}

impl Chip {
    fn csr_read(&mut self, n: u32) -> u32 {
        let c = &self.csr;
        match n {
            0x300 => c.mstatus | 0x1800,
            0x301 => 0x4010_1104,
            0x305 => c.mtvec | 1,
            0x340 => c.mscratch,
            0x341 => c.mepc,
            0x342 => c.mcause,
            0x343 => c.mtval,
            0xf11 => 0x612,
            0xf12 => 0x8000_0001,
            0xf13 => 1,
            // cycle counter
            0x7e2 | 0x802 => self.cycles.wrapping_sub(c.count_base) as u32,
            0x805 => self.io.cpu_gpio_out,
            0x804 => self.io.gpio_in,
            _ => c.other.get(&n).copied().unwrap_or(0),
        }
    }

    fn csr_write(&mut self, n: u32, v: u32) {
        let c = &mut self.csr;
        match n {
            0x300 => c.mstatus = v & (MIE | MPIE),
            0x305 => c.mtvec = v & !0xff,
            0x340 => c.mscratch = v,
            0x341 => c.mepc = v & !1,
            0x342 => c.mcause = v,
            0x343 => c.mtval = v,
            0x7e2 | 0x802 => c.count_base = self.cycles.wrapping_sub(v as u64),
            0x805 => self.io.cpu_gpio_out = v,
            _ => drop(c.other.insert(n, v)),
        }
    }

    pub(crate) fn trap(&mut self, cause: u32, val: u32) {
        let c = &mut self.csr;
        c.mepc = self.pc;
        c.mcause = cause;
        c.mtval = val;
        c.mstatus = if c.mstatus & MIE != 0 { MPIE } else { 0 };
        self.pc = if cause >> 31 == 1 { c.mtvec + 4 * (cause & 31) } else { c.mtvec };
        self.cycles += 4;
        if cause >> 31 == 0 {
            self.last_fault = Some((c.mepc, cause, val));
        }
    }

    fn decode_at(&mut self, idx: usize, pc: u32) -> Op {
        let p = idx * 2;
        let half = |p: usize| u16::from_le_bytes([self.mem[p], self.mem[p + 1]]) as u32;
        let lo = half(p);
        let long = lo & 3 == 3;
        let split = p & 0xffff == (crate::mem::FLASH + 0xfffe) & 0xffff && p >= crate::mem::FLASH;
        let o = if !long {
            decode16(lo)
        } else if split {
            // the next flash page can be mapped anywhere, look it up by address and dont keep it
            let hi = self.peek16(pc.wrapping_add(2)).unwrap_or(0);
            return decode32(lo | hi << 16);
        } else {
            decode32(lo | half(p + 2) << 16)
        };
        self.ops[idx] = o;
        if p < RAM_END {
            self.has_code[p >> 6] = true;
            self.has_code[(p + 3) >> 6] = true;
        }
        o
    }

    /// run until `self.stop_at`, or until something needs looking at
    pub(crate) fn exec(&mut self) {
        // virtual page we are in, and what to add to pc to get into `mem`
        let (mut page, mut delta) = (u32::MAX, 0u32);
        macro_rules! x {
            ($r:expr) => {
                self.x[($r & 63) as usize]
            };
        }
        // these live in registers, `out!` puts them back for anything outside this loop
        let (mut pc, mut cycles) = (self.pc, self.cycles);
        let mut stop = self.stop_at;
        macro_rules! out {
            ($pc:expr, $do:expr) => {{
                (self.pc, self.cycles) = ($pc, cycles);
                let v = $do;
                (pc, cycles, stop) = (self.pc, self.cycles, self.stop_at);
                v
            }};
        }
        while cycles < stop {
            let at_pc = pc;
            if pc >> PAGE_BITS != page {
                let base = self.map[(pc >> PAGE_BITS) as usize];
                if base == NOWHERE {
                    out!(pc, self.trap(cause::FETCH, pc));
                    continue;
                }
                page = pc >> PAGE_BITS;
                delta = base.wrapping_sub(pc & !PAGE_MASK);
            }
            let idx = (pc.wrapping_add(delta) >> 1) as usize;
            let mut o = self.ops[idx];
            if o.code >> 1 == DECODE {
                o = self.decode_at(idx, pc);
            }
            let next = pc.wrapping_add(2 + 2 * (o.code as u32 & 1));
            let a = x!(o.a);
            let b = x!(o.b);
            let imm = o.imm as u32;
            pc = next;
            cycles += 1;

            macro_rules! branch {
                ($c:expr) => {
                    if $c {
                        pc = at_pc.wrapping_add(imm);
                        cycles += 2;
                    }
                };
            }
            macro_rules! load {
                ($n:literal, $t:ty, $s:ty) => {{
                    let at = a.wrapping_add(imm);
                    let base = self.map[(at >> PAGE_BITS) as usize];
                    if base != NOWHERE {
                        let p = (base + (at & PAGE_MASK)) as usize;
                        let raw: [u8; $n] = self.mem[p..p + $n].try_into().unwrap();
                        x!(o.rd) = <$t>::from_le_bytes(raw) as $s as u32;
                        // nearly always used right away, which stalls
                        cycles += 1;
                    } else if let Some(v) = out!(pc, self.io_load(at)) {
                        x!(o.rd) = (v >> (8 * (at & 3))) as $t as $s as u32;
                    } else {
                        out!(at_pc, self.trap(cause::LOAD, at));
                    }
                }};
            }
            macro_rules! store {
                ($n:literal, $t:ty) => {{
                    let at = a.wrapping_add(imm);
                    let base = self.map[(at >> PAGE_BITS) as usize];
                    let p = base as usize + (at & PAGE_MASK) as usize;
                    if p < RAM_END {
                        self.mem[p..p + $n].copy_from_slice(&(b as $t).to_le_bytes());
                        if self.has_code[p >> 6] || self.has_code[(p + $n - 1) >> 6] {
                            self.forget(p);
                            self.forget(p + $n - 1);
                        }
                    } else if base != NOWHERE || !out!(pc, self.io_store(at, b, $n)) {
                        out!(at_pc, self.trap(cause::STORE, at));
                    }
                }};
            }
            match o.code >> 1 {
                LUI => x!(o.rd) = imm,
                AUIPC => x!(o.rd) = at_pc.wrapping_add(imm),
                JAL => {
                    x!(o.rd) = next;
                    pc = at_pc.wrapping_add(imm);
                    cycles += 1;
                }
                JALR => {
                    x!(o.rd) = next;
                    pc = a.wrapping_add(imm) & !1;
                    cycles += 2;
                }
                BEQ => branch!(a == b),
                BNE => branch!(a != b),
                BLT => branch!((a as i32) < b as i32),
                BGE => branch!(a as i32 >= b as i32),
                BLTU => branch!(a < b),
                BGEU => branch!(a >= b),
                LB => load!(1, u8, i8),
                LH => load!(2, u16, i16),
                LW => load!(4, u32, u32),
                LBU => load!(1, u8, u8),
                LHU => load!(2, u16, u16),
                SB => store!(1, u8),
                SH => store!(2, u16),
                SW => store!(4, u32),
                ADDI => x!(o.rd) = a.wrapping_add(imm),
                SLTI => x!(o.rd) = ((a as i32) < o.imm) as u32,
                SLTIU => x!(o.rd) = (a < imm) as u32,
                XORI => x!(o.rd) = a ^ imm,
                ORI => x!(o.rd) = a | imm,
                ANDI => x!(o.rd) = a & imm,
                SLLI => x!(o.rd) = a << (imm & 31),
                SRLI => x!(o.rd) = a >> (imm & 31),
                SRAI => x!(o.rd) = (a as i32 >> (imm & 31)) as u32,
                ADD => x!(o.rd) = a.wrapping_add(b),
                SUB => x!(o.rd) = a.wrapping_sub(b),
                SLL => x!(o.rd) = a << (b & 31),
                SLT => x!(o.rd) = ((a as i32) < b as i32) as u32,
                SLTU => x!(o.rd) = (a < b) as u32,
                XOR => x!(o.rd) = a ^ b,
                SRL => x!(o.rd) = a >> (b & 31),
                SRA => x!(o.rd) = (a as i32 >> (b & 31)) as u32,
                OR => x!(o.rd) = a | b,
                AND => x!(o.rd) = a & b,
                MUL => x!(o.rd) = a.wrapping_mul(b),
                MULH => x!(o.rd) = ((a as i32 as i64 * b as i32 as i64) >> 32) as u32,
                MULHSU => x!(o.rd) = ((a as i32 as i64 * b as i64) >> 32) as u32,
                MULHU => x!(o.rd) = ((a as u64 * b as u64) >> 32) as u32,
                DIV => {
                    x!(o.rd) = if b == 0 { u32::MAX } else { (a as i32).wrapping_div(b as i32) as u32 };
                    cycles += 16;
                }
                DIVU => {
                    x!(o.rd) = a.checked_div(b).unwrap_or(u32::MAX);
                    cycles += 16;
                }
                REM => {
                    x!(o.rd) = if b == 0 { a } else { (a as i32).wrapping_rem(b as i32) as u32 };
                    cycles += 16;
                }
                REMU => {
                    x!(o.rd) = a.checked_rem(b).unwrap_or(a);
                    cycles += 16;
                }
                FENCE => {}
                ECALL | EBREAK => {
                    let why = if o.code >> 1 == ECALL { cause::ECALL } else { cause::BREAK };
                    out!(at_pc, self.trap(why, 0));
                }
                MRET => {
                    let c = &mut self.csr;
                    self.pc = c.mepc;
                    c.mstatus = MPIE | if c.mstatus & MPIE != 0 { MIE } else { 0 };
                    self.cycles = cycles;
                    return;
                }
                WFI => {
                    self.waiting = true;
                    (self.pc, self.cycles) = (pc, cycles);
                    return;
                }
                k @ CSRRW..=CSRRCI => {
                    let imm_form = k >= CSRRWI;
                    let v = if imm_form { o.a as u32 } else { a };
                    (self.pc, self.cycles) = (pc, cycles);
                    let old = self.csr_read(imm);
                    match k {
                        CSRRW | CSRRWI => self.csr_write(imm, v),
                        _ if o.a == 0 => {}
                        CSRRS | CSRRSI => self.csr_write(imm, old | v),
                        _ => self.csr_write(imm, old & !v),
                    }
                    x!(o.rd) = old;
                    if imm == 0x300 {
                        return;
                    }
                }
                _ => {
                    out!(at_pc, self.trap(cause::ILLEGAL, imm));
                }
            }
        }
        (self.pc, self.cycles) = (pc, cycles);
    }

    /// ram changed under some decoded code
    pub(crate) fn forget(&mut self, p: usize) {
        let block = p >> 6;
        if std::mem::take(&mut self.has_code[block]) {
            let start = block << 5;
            // an instruction can start just before the block and reach into it
            self.ops[start.saturating_sub(1)..start + 32].fill(EMPTY);
        }
    }
}
