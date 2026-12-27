use sim::*;
use std::time::Instant;

fn main() {
    let d = Diode::from_vf(2.0, 0.02, 2.0, 5.0);
    for leds in [1, 4, 16, 48] {
        let mut parts = vec![
            Part::Supply { pos: 1, neg: GND, volts: 5.0, amps: 10.0 },
            Part::Capacitor { a: 1, b: GND, farads: 1e-4, esr: 0.1 },
        ];
        for k in 0..leds {
            parts.push(Part::Resistor { a: 1, b: 2 + k, ohms: 220.0 });
            parts.push(Part::Diode { a: 2 + k, k: GND, d });
        }
        let mut c = Circuit::new(2 + leds, parts, 1e-6);
        let t = Instant::now();
        let mut n = 0u64;
        while t.elapsed().as_millis() < 500 {
            (0..100).for_each(|_| c.step());
            n += 100;
        }
        println!("{leds:3} leds: {:8.3} MHz", n as f64 / t.elapsed().as_secs_f64() / 1e6);
    }
}
