//! the instructions

use crate::Avr;

const C: u8 = 1;
const Z: u8 = 2;
const N: u8 = 4;
const V: u8 = 8;
const S: u8 = 16;
const H: u8 = 32;
const T: u8 = 64;
const I: u8 = 128;

impl Avr {
    #[inline]
    fn flags(&mut self, mask: u8, mut f: u8) {
        // s is always n xor v
        if (f & N != 0) != (f & V != 0) {
            f |= S;
        }
        self.sreg = self.sreg & !mask | f & mask;
    }

    fn add(&mut self, a: u8, b: u8, carry: u8) -> u8 {
        let r = a.wrapping_add(b).wrapping_add(carry);
        let c = a & b | (a | b) & !r;
        let v = (a ^ r) & (b ^ r);
        self.flags(H | S | V | N | Z | C, c >> 7 | ((r == 0) as u8) << 1 | (r >> 7) << 2 | (v >> 7) << 3 | (c >> 3 & 1) << 5);
        r
    }

    /// `keep` is for sbc and cpc, they only ever clear z
    fn sub(&mut self, a: u8, b: u8, carry: u8, keep: bool) -> u8 {
        let r = a.wrapping_sub(b).wrapping_sub(carry);
        let c = !a & b | (!a | b) & r;
        let v = (a ^ b) & (a ^ r);
        let z = r == 0 && (!keep || self.sreg & Z != 0);
        self.flags(H | S | V | N | Z | C, c >> 7 | (z as u8) << 1 | (r >> 7) << 2 | (v >> 7) << 3 | (c >> 3 & 1) << 5);
        r
    }

    fn logic(&mut self, r: u8) -> u8 {
        self.flags(S | V | N | Z, ((r == 0) as u8) << 1 | (r >> 7) << 2);
        r
    }

    /// shifts right, v is n xor c
    fn shifted(&mut self, r: u8, c: u8) -> u8 {
        let n = r >> 7;
        self.flags(S | V | N | Z | C, c | ((r == 0) as u8) << 1 | n << 2 | (n ^ c) << 3);
        r
    }

    fn pair(&self, i: usize) -> u16 {
        self.r[i] as u16 | (self.r[i + 1] as u16) << 8
    }

    fn set_pair(&mut self, i: usize, v: u16) {
        self.r[i] = v as u8;
        self.r[i + 1] = (v >> 8) as u8;
    }

    fn product(&mut self, p: u16, shift: bool) {
        let c = (p >> 15) as u8;
        let r = if shift { p << 1 } else { p };
        self.sreg = self.sreg & !(C | Z) | c | ((r == 0) as u8) << 1;
        self.set_pair(0, r);
        self.now += 1;
    }

    fn skip(&mut self) {
        // lds, sts, jmp and call are two words
        let op = self.fetch(self.pc);
        let long = op & 0xfc0f == 0x9000 || op & 0xfe0c == 0x940c;
        let n = 1 + long as u16;
        self.pc = self.pc.wrapping_add(n);
        self.now += n as u64;
    }

    fn call(&mut self, to: u16) {
        let pc = self.pc;
        self.push(pc as u8);
        self.push((pc >> 8) as u8);
        self.pc = to;
    }

    pub(crate) fn step(&mut self) {
        let op = self.fetch(self.pc);
        self.pc = self.pc.wrapping_add(1);
        self.now += 1;
        let d = (op >> 4 & 31) as usize;
        let r = (op & 15 | op >> 5 & 16) as usize;
        // for the ones with a constant in them
        let dh = 16 + (op >> 4 & 15) as usize;
        let k = (op & 15 | op >> 4 & 0xf0) as u8;
        let carry = self.sreg & C;
        match op >> 12 {
            0 => match op >> 10 & 3 {
                0 => match op >> 8 & 3 {
                    0 => {} // nop
                    1 => {
                        let (d, r) = ((op >> 4 & 15) as usize * 2, (op & 15) as usize * 2);
                        self.set_pair(d, self.pair(r));
                    }
                    2 => {
                        let (a, b) = (self.r[dh] as i8 as i16, self.r[16 + (op & 15) as usize] as i8 as i16);
                        self.product((a * b) as u16, false);
                    }
                    _ => {
                        let (a, b) = (self.r[16 + (op >> 4 & 7) as usize], self.r[16 + (op & 7) as usize]);
                        let signed = |x: u8| x as i8 as i32;
                        match (op >> 7 & 1, op >> 3 & 1) {
                            (0, 0) => self.product((signed(a) * b as i32) as u16, false),
                            (0, _) => self.product(a as u16 * b as u16, true),
                            (_, 0) => self.product((signed(a) * signed(b)) as u16, true),
                            _ => self.product((signed(a) * b as i32) as u16, true),
                        }
                    }
                },
                1 => drop(self.sub(self.r[d], self.r[r], carry, true)),
                2 => self.r[d] = self.sub(self.r[d], self.r[r], carry, true),
                _ => self.r[d] = self.add(self.r[d], self.r[r], 0),
            },
            1 => match op >> 10 & 3 {
                0 => {
                    if self.r[d] == self.r[r] {
                        self.skip();
                    }
                }
                1 => drop(self.sub(self.r[d], self.r[r], 0, false)),
                2 => self.r[d] = self.sub(self.r[d], self.r[r], 0, false),
                _ => self.r[d] = self.add(self.r[d], self.r[r], carry),
            },
            2 => match op >> 10 & 3 {
                0 => self.r[d] = self.logic(self.r[d] & self.r[r]),
                1 => self.r[d] = self.logic(self.r[d] ^ self.r[r]),
                2 => self.r[d] = self.logic(self.r[d] | self.r[r]),
                _ => self.r[d] = self.r[r],
            },
            3 => drop(self.sub(self.r[dh], k, 0, false)),
            4 => self.r[dh] = self.sub(self.r[dh], k, carry, true),
            5 => self.r[dh] = self.sub(self.r[dh], k, 0, false),
            6 => self.r[dh] = self.logic(self.r[dh] | k),
            7 => self.r[dh] = self.logic(self.r[dh] & k),
            8 | 10 => {
                // ldd and std
                let q = op & 7 | op >> 7 & 0x18 | op >> 8 & 0x20;
                let a = self.pair(if op & 8 != 0 { 28 } else { 30 }).wrapping_add(q);
                self.now += 1;
                if op & 0x200 != 0 { self.write(a, self.r[d]) } else { self.r[d] = self.read(a) }
            }
            9 => self.nine(op, d, r),
            11 => {
                let a = 0x20 + (op & 15 | op >> 5 & 0x30);
                if op & 0x800 != 0 { self.write(a, self.r[d]) } else { self.r[d] = self.read(a) }
            }
            12 | 13 => {
                let to = self.pc.wrapping_add((op << 4) as i16 as u16 >> 4 | if op & 0x800 != 0 { 0xf000 } else { 0 });
                if op >> 12 == 13 {
                    self.call(to);
                    self.now += 2;
                } else {
                    self.pc = to;
                    self.now += 1;
                }
            }
            14 => self.r[dh] = k,
            _ => {
                let bit = 1u8 << (op & 7);
                match op >> 9 & 7 {
                    n @ 0..4 => {
                        // brbs, brbc
                        if (self.sreg & bit != 0) == (n < 2) {
                            self.pc = self.pc.wrapping_add(((op << 6) as i16 >> 9) as u16);
                            self.now += 1;
                        }
                    }
                    4 => self.r[d] = self.r[d] & !bit | if self.sreg & T != 0 { bit } else { 0 },
                    5 => self.sreg = self.sreg & !T | if self.r[d] & bit != 0 { T } else { 0 },
                    n => {
                        if (self.r[d] & bit != 0) == (n == 7) {
                            self.skip();
                        }
                    }
                }
            }
        }
    }

    fn nine(&mut self, op: u16, d: usize, r: usize) {
        match op >> 8 & 15 {
            0..4 => {
                let store = op & 0x200 != 0;
                self.now += 1;
                let low = op & 15;
                let reg = match low {
                    1 | 2 => 30,
                    9 | 10 => 28,
                    12..15 => 26,
                    0 => {
                        let a = self.fetch(self.pc);
                        self.pc = self.pc.wrapping_add(1);
                        return if store { self.write(a, self.r[d]) } else { self.r[d] = self.read(a) };
                    }
                    15 => {
                        return if store {
                            self.push(self.r[d])
                        } else {
                            self.r[d] = self.pop()
                        };
                    }
                    4 | 5 if !store => {
                        let z = self.pair(30);
                        self.r[d] = (self.fetch(z >> 1) >> ((z & 1) * 8)) as u8;
                        if low == 5 {
                            self.set_pair(30, z.wrapping_add(1));
                        }
                        self.now += 1;
                        return;
                    }
                    _ => return,
                };
                let mut a = self.pair(reg);
                if low & 3 == 2 {
                    a = a.wrapping_sub(1);
                    self.set_pair(reg, a);
                }
                if store { self.write(a, self.r[d]) } else { self.r[d] = self.read(a) }
                if low & 3 == 1 {
                    self.set_pair(reg, a.wrapping_add(1));
                }
            }
            4 | 5 => self.nine_four(op, d),
            6 | 7 => {
                // adiw, sbiw
                let i = 24 + (op >> 4 & 3) as usize * 2;
                let k = op & 15 | op >> 2 & 0x30;
                let a = self.pair(i);
                let (r, v, c) = if op & 0x100 == 0 {
                    let r = a.wrapping_add(k);
                    (r, !a & r, a & !r)
                } else {
                    let r = a.wrapping_sub(k);
                    (r, a & !r, r & !a)
                };
                self.set_pair(i, r);
                let top = |x: u16| (x >> 15) as u8;
                self.flags(S | V | N | Z | C, top(c) | ((r == 0) as u8) << 1 | top(r) << 2 | top(v) << 3);
                self.now += 1;
            }
            n @ 8..12 => {
                let a = 0x20 + (op >> 3 & 31);
                let bit = 1u8 << (op & 7);
                match n {
                    // pins are special, only the one bit may be written
                    8 | 10 => {
                        let set = n == 10;
                        if self.io.bit_write(a as u8, bit, set, self.now) {
                        } else {
                            let v = self.read(a);
                            self.write(a, if set { v | bit } else { v & !bit });
                        }
                        self.now += 1;
                    }
                    _ => {
                        if (self.read(a) & bit != 0) == (n == 11) {
                            self.skip();
                        }
                    }
                }
            }
            _ => self.product(self.r[d] as u16 * self.r[r] as u16, false),
        }
    }

    fn nine_four(&mut self, op: u16, d: usize) {
        let x = self.r[d];
        match op & 15 {
            0 => {
                self.r[d] = self.logic(!x);
                self.sreg |= C;
            }
            1 => self.r[d] = self.sub(0, x, 0, false),
            2 => self.r[d] = x.rotate_left(4),
            3 | 10 => {
                let up = op & 15 == 3;
                let r = if up { x.wrapping_add(1) } else { x.wrapping_sub(1) };
                let v = r == if up { 0x80 } else { 0x7f };
                self.flags(S | V | N | Z, ((r == 0) as u8) << 1 | (r >> 7) << 2 | (v as u8) << 3);
                self.r[d] = r;
            }
            5 => self.r[d] = self.shifted((x as i8 >> 1) as u8, x & 1),
            6 => self.r[d] = self.shifted(x >> 1, x & 1),
            7 => self.r[d] = self.shifted(x >> 1 | (self.sreg & C) << 7, x & 1),
            8 if op & 0x100 == 0 => {
                // bset, bclr
                let bit = 1u8 << (op >> 4 & 7);
                if op & 0x80 == 0 {
                    self.hold |= bit == I && self.sreg & I == 0;
                    self.sreg |= bit;
                } else {
                    self.sreg &= !bit;
                }
            }
            8 => match op >> 4 & 15 {
                0 | 1 => {
                    self.pc = (self.pop() as u16) << 8;
                    self.pc |= self.pop() as u16;
                    if op & 0x10 != 0 {
                        self.sreg |= I;
                        self.hold = true;
                    }
                    self.now += 3;
                }
                8 => self.asleep = self.io.may_sleep(),
                10 => self.io.pat(self.now),
                12 | 13 => {
                    // lpm into r0
                    let z = self.pair(30);
                    self.r[0] = (self.fetch(z >> 1) >> ((z & 1) * 8)) as u8;
                    self.now += 2;
                }
                _ => {}
            },
            9 => {
                // ijmp, icall
                let to = self.pair(30);
                self.now += 1;
                if op & 0x100 != 0 {
                    self.call(to);
                    self.now += 1;
                } else {
                    self.pc = to;
                }
            }
            11 => {}
            12..16 => {
                let to = self.fetch(self.pc);
                self.pc = self.pc.wrapping_add(1);
                self.now += 2;
                if op & 2 != 0 {
                    self.call(to);
                    self.now += 1;
                } else {
                    self.pc = to;
                }
            }
            _ => {}
        }
    }
}
