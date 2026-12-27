//! boot a firmware image and print what comes out of usb
//! cargo run --release -p esp --example boot -- rom.bin fw.bin [ms] ["python to run"]

fn main() {
    let a: Vec<String> = std::env::args().collect();
    let read = |i: usize| std::fs::read(&a[i]).expect("cant read the image");
    let ms: u64 = a.get(3).map_or(2000, |s| s.parse().unwrap());
    let mut chip = esp::Chip::new(&read(1), &read(2));
    chip.trace_io = std::env::var_os("TRACE").is_some();
    chip.plug_usb(true);
    let start = std::time::Instant::now();
    let mut sent = false;
    let mut all = String::new();
    for t in 0..ms {
        chip.run((t + 1) * 1000 * esp::TICKS_PER_US);
        for b in [chip.uart_take(), chip.usb_take()] {
            let s = String::from_utf8_lossy(&b);
            print!("{s}");
            all += &s;
        }
        if !sent && all.ends_with(">>> ") {
            sent = true;
            println!("\n[prompt after {t} ms]");
            if let Some(code) = a.get(4) {
                chip.usb_send(code.as_bytes());
                chip.usb_send(b"\r");
            }
        }
    }
    let took = start.elapsed().as_secs_f64();
    println!("\n[{ms} ms of chip time took {:.0} ms, {:.0}M cycles]", took * 1e3, chip.cycles as f64 / 1e6);
    println!("[a0-a5 {:x?}]", (10..16).map(|i| chip.reg(i)).collect::<Vec<_>>());
    println!("[pc {:08x} ra {:08x} sp {:08x} fault {:x?}]", chip.pc, chip.reg(1), chip.reg(2), chip.last_fault);
}
