use esp::Chip;

const ROM: &[u8] = include_bytes!("../roms/esp32c3_rev3_rom.bin");
const FIRMWARE: &[u8] = include_bytes!("../roms/micropython-c3-v1.29.0.bin");

/// the official risc-v instruction tests, a0 ends up as the failed test number or 0
#[test]
fn riscv_tests() {
    let dir = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/riscv");
    let (mut n, mut bad) = (0, vec![]);
    for f in std::fs::read_dir(dir).unwrap().flatten().map(|f| f.path()) {
        if f.extension().is_none_or(|e| e != "bin") {
            continue;
        }
        n += 1;
        let mut c = Chip::new(ROM, &[]);
        c.poke(0x4038_0000, &std::fs::read(&f).unwrap());
        c.pc = 0x4038_0000;
        c.run(300 * esp::TICKS_PER_US);
        // finished tests sit in a `j .`
        let done = c.peek16(c.pc) == Some(0xa001);
        if !done || c.reg(10) != 0 || c.last_fault.is_some() {
            bad.push((f.file_stem().unwrap().to_owned(), done, c.reg(10), c.last_fault));
        }
    }
    assert!(n > 45);
    assert!(bad.is_empty(), "{bad:#x?}");
}

struct Board {
    c: Chip,
    ms: u64,
}

impl Board {
    fn new() -> Self {
        let mut c = Chip::new(ROM, FIRMWARE);
        c.plug_usb(true);
        Self { c, ms: 0 }
    }

    /// run until the output ends with `end`
    fn until(&mut self, end: &str, ms: u64) -> String {
        let mut out = String::new();
        let stop = self.ms + ms;
        while self.ms < stop {
            self.ms += 1;
            self.c.run(self.ms * 1000 * esp::TICKS_PER_US);
            out += &String::from_utf8_lossy(&self.c.usb_take());
            if out.ends_with(end) {
                return out;
            }
        }
        panic!("never saw {end:?}, got: {out}");
    }

    fn py(&mut self, line: &str) -> String {
        self.c.usb_send(line.as_bytes());
        self.c.usb_send(b"\r");
        let out = self.until("\n>>> ", 5000);
        out.split_once("\r\n").unwrap().1.trim_end_matches(">>> ").trim().to_string()
    }
}

#[test]
fn micropython_boots() {
    let mut b = Board::new();
    let hello = b.until(">>> ", 2000);
    assert!(hello.contains("MicroPython v1.29.0"), "{hello}");
    assert_eq!(b.py("2**100"), "1267650600228229401496703205376");
    assert_eq!(b.py("import machine; machine.freq()"), "160000000");
    assert_eq!(b.py("1.5 / 7"), "0.21428572");
    // errors are the real ones
    assert!(b.py("1/0").contains("ZeroDivisionError: divide by zero"));
}

#[test]
fn files_survive_a_power_cut() {
    let mut b = Board::new();
    b.until(">>> ", 2000);
    b.py("f=open('main.py','w'); f.write('print(\"hi from main\")'); f.close()");
    b.c.power_on();
    let again = b.until(">>> ", 2000);
    assert!(again.contains("hi from main"), "{again}");
}

#[test]
fn time_and_resets() {
    let mut b = Board::new();
    b.until(">>> ", 2000);
    let took: i32 = b
        .py("import time; t=time.ticks_us(); time.sleep_ms(50); print(time.ticks_diff(time.ticks_us(), t))")
        .parse()
        .unwrap();
    assert!((50_000..51_500).contains(&took), "{took}");
    b.c.usb_send(b"import machine; machine.reset()\r");
    b.until("Type \"help()\" for more information.\r\n>>> ", 3000);
    // an unfed watchdog bites
    b.c.usb_send(b"import machine; w=machine.WDT(timeout=1000)\r");
    b.until("Type \"help()\" for more information.\r\n>>> ", 6000);
    assert_eq!(b.py("import machine; machine.reset_cause()==machine.WDT_RESET"), "True");
}

/// `cargo test --release -p esp speed -- --ignored --nocapture`
#[test]
#[ignore]
fn speed() {
    for step in [1, 10, 1000] {
        let mut b = Board::new();
        b.until(">>> ", 2000);
        b.c.usb_send(b"while True: pass\r\r");
        b.ms += 20;
        let start = b.ms * 1000 * esp::TICKS_PER_US;
        b.c.run(start);
        let t = std::time::Instant::now();
        let cycles = b.c.cycles;
        for k in 1..=300_000 / step {
            b.c.run(start + k * step * esp::TICKS_PER_US);
        }
        let s = t.elapsed().as_secs_f64();
        println!("{step} us at a time: {:.2}x realtime, {:.0} M cycles/s", 0.3 / s, (b.c.cycles - cycles) as f64 / s / 1e6);
    }
}
