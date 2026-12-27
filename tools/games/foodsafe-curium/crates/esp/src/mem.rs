//! one flat buffer holds ram, rom and flash. a table of 16K pages says where each address lives in it

use crate::Chip;
use crate::cpu::EMPTY;

pub const PAGE_BITS: u32 = 14;
pub const PAGE_MASK: u32 = (1 << PAGE_BITS) - 1;
/// not memory: a peripheral, or nothing at all
pub const NOWHERE: u32 = u32::MAX;

pub const SRAM: usize = 0;
pub const RTC: usize = 0x64000;
/// everything below this can be written by plain stores
pub const RAM_END: usize = 0x68000;
pub const ROM: usize = RAM_END;
pub const ROM_SIZE: usize = 0x60000;
pub const FLASH: usize = 0xd0000;
pub const FLASH_SIZE: usize = 4 << 20;
/// a bit of slack so reads at the very end dont need checks
pub const TOTAL: usize = FLASH + FLASH_SIZE + 0x10000;

pub fn blank_map() -> Vec<u32> {
    let mut map = vec![NOWHERE; 1 << (32 - PAGE_BITS)];
    let mut put = |addr: u32, at: usize, size: usize| {
        for i in 0..size >> PAGE_BITS {
            map[(addr >> PAGE_BITS) as usize + i] = (at + (i << PAGE_BITS)) as u32;
        }
    };
    // the same sram shows up on the data bus and the code bus, the first 16K is code only
    put(0x4037_c000, SRAM, 0x64000);
    put(0x3fc8_0000, SRAM + 0x4000, 0x60000);
    put(0x4000_0000, ROM, ROM_SIZE);
    put(0x3ff0_0000, ROM + 0x40000, 0x20000);
    put(0x5000_0000, RTC, 0x4000);
    map
}

impl Chip {
    /// flash mmu entry `i` points a 64K window of both the code and data bus at a flash page
    pub(crate) fn map_flash(&mut self, i: usize, entry: u32) {
        let page = (entry & 0xff) as usize;
        let ok = entry & 0x100 == 0 && page < FLASH_SIZE >> 16;
        for k in 0..4 {
            let at = if ok { (FLASH + (page << 16) + (k << PAGE_BITS)) as u32 } else { NOWHERE };
            for bus in [0x3c00_0000usize, 0x4200_0000] {
                self.map[((bus + (i << 16)) >> PAGE_BITS) + k] = at;
            }
        }
    }

    pub(crate) fn phys(&self, a: u32) -> Option<usize> {
        let base = self.map[(a >> PAGE_BITS) as usize];
        (base != NOWHERE).then(|| (base + (a & PAGE_MASK)) as usize)
    }

    pub fn peek16(&self, a: u32) -> Option<u32> {
        let p = self.phys(a)?;
        Some(u16::from_le_bytes([self.mem[p], self.mem[p + 1]]) as u32)
    }

    pub fn peek32(&self, a: u32) -> Option<u32> {
        let p = self.phys(a)?;
        Some(u32::from_le_bytes(self.mem[p..p + 4].try_into().unwrap()))
    }

    /// copy into ram from outside the cpu
    pub fn poke(&mut self, a: u32, data: &[u8]) {
        for (i, b) in data.iter().enumerate() {
            if let Some(p) = self.phys(a + i as u32).filter(|p| *p < RAM_END) {
                self.mem[p] = *b;
                self.forget(p);
            }
        }
    }

    pub(crate) fn flash_changed(&mut self, at: usize, len: usize) {
        let p = FLASH + at;
        self.ops[(p >> 1) - 1..(p + len).div_ceil(2)].fill(EMPTY);
        self.flash_dirty = true;
    }

    pub fn flash(&self) -> &[u8] {
        &self.mem[FLASH..FLASH + FLASH_SIZE]
    }
}
