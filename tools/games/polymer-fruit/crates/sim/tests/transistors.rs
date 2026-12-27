use sim::{Bjt, Circuit, Diode, Mos, Part};

const NPN: Bjt = Bjt { is: 6.7e-15, bf: 200.0, br: 0.74, pnp: false, p_max: 1.5 };
const FET: Mos = Mos { vt: 1.7, k: 0.17, bv: 60.0, p_max: 1.2 };

fn run(nodes: usize, parts: Vec<Part>, steps: usize) -> Circuit {
    let mut c = Circuit::new(nodes, parts, 1e-6);
    (0..steps).for_each(|_| c.step());
    assert_eq!(c.stuck, 0);
    c
}

fn supply(pos: usize, volts: f64) -> Part {
    Part::Supply { pos, neg: 0, volts, amps: 5.0 }
}

#[test]
fn npn_amplifies() {
    // 430k into the base from 5 V, 100 ohm on the collector
    let parts = vec![
        supply(1, 5.0),
        Part::Resistor { a: 1, b: 2, ohms: 430e3 },
        Part::Resistor { a: 1, b: 3, ohms: 100.0 },
        Part::Bjt { b: 2, c: 3, e: 0, q: NPN },
    ];
    let c = run(4, parts, 10);
    let v = c.node_voltages();
    let base = (5.0 - v[2]) / 430e3;
    assert!((0.6..0.7).contains(&v[2]), "{v:?}");
    assert!((c.current(3) / base - 200.0).abs() < 3.0, "{}", c.current(3) / base);
    assert!(((5.0 - v[3]) / 100.0 - c.current(3)).abs() < 1e-6);
}

#[test]
fn saturated_switches() {
    let pnp = Bjt { is: 1.4e-15, bf: 180.0, br: 4.0, pnp: true, p_max: 1.5 };
    // npn low side, pnp high side, both hard on
    let c = run(
        6,
        vec![
            supply(1, 5.0),
            Part::Resistor { a: 1, b: 2, ohms: 1e3 },
            Part::Resistor { a: 1, b: 3, ohms: 220.0 },
            Part::Bjt { b: 2, c: 3, e: 0, q: NPN },
            Part::Resistor { a: 4, b: 0, ohms: 1e3 },
            Part::Resistor { a: 5, b: 0, ohms: 220.0 },
            Part::Bjt { b: 4, c: 5, e: 1, q: pnp },
        ],
        10,
    );
    let v = c.node_voltages();
    assert!(v[3] < 0.2 && v[5] > 4.8, "{v:?}");
    assert!((c.current(6) - v[5] / 220.0).abs() < 1e-5);
}

#[test]
fn multivibrator_blinks() {
    // the classic two transistor flasher, 0.69 * 47k * 100n per half
    let mut parts = vec![supply(1, 5.0)];
    for (b, c, other) in [(2, 3, 5), (4, 5, 3)] {
        parts.push(Part::Resistor { a: 1, b: c, ohms: 470.0 });
        parts.push(Part::Resistor { a: 1, b, ohms: 47e3 });
        parts.push(Part::Capacitor { a: other, b, farads: 100e-9, esr: 0.4 });
        parts.push(Part::Bjt { b, c, e: 0, q: NPN });
    }
    // no two real parts are the same
    parts[2] = Part::Resistor { a: 1, b: 2, ohms: 46e3 };
    let mut c = Circuit::new(6, parts, 1e-6);
    let (mut flips, mut was) = (0, false);
    for _ in 0..60_000 {
        c.step();
        let v = c.node_voltages();
        let on = if was { v[3] < 3.0 } else { v[3] < 0.5 };
        flips += (on != was) as u32;
        was = on;
    }
    // 60 ms at about 3.1 ms a side
    assert!((16..23).contains(&flips), "{flips}");
    assert_eq!(c.stuck, 0);
}

#[test]
fn mosfet_and_motor_kick() {
    for diode in [true, false] {
        let mut parts = vec![
            supply(1, 5.0),
            Part::Coil { a: 1, b: 2, henry: 2e-3, ohms: 40.0, emf: 0.0, amps: 0.0 },
            Part::Mos { g: 3, d: 2, s: 0, m: FET },
            Part::Drive { a: 3, b: 0, volts: 5.0, ohms: 50.0 },
            Part::Capacitor { a: 3, b: 0, farads: 50e-12, esr: 1.0 },
        ];
        if diode {
            parts.push(Part::Diode { a: 2, k: 1, d: Diode { i_max: 3.0, ..Diode::from_vf(0.75, 0.05, 1.9, 0.1) } });
        }
        let mut c = Circuit::new(4, parts, 1e-6);
        c.step();
        assert!(c.current(1) < 0.01, "a coil takes its time");
        (0..1000).for_each(|_| c.step());
        assert!((c.current(1) - 0.12).abs() < 0.01, "{}", c.current(1));
        assert!((c.current(2) - c.current(1)).abs() < 1e-4);
        c.set_drive(3, 0.0, 50.0);
        let mut top = 0.0f64;
        for _ in 0..200 {
            c.step();
            top = top.max(c.node_voltages()[2]);
        }
        assert!(if diode { top < 6.5 } else { (55.0..70.0).contains(&top) }, "{top}");
        assert!(c.current(1).abs() < 0.02);
        assert_eq!(c.stuck, 0);
    }
}

#[test]
fn zener_holds() {
    let d = Diode { bv: 5.1, ..Diode::from_vf(0.75, 0.05, 1.5, 1.0) };
    let c = run(3, vec![supply(1, 9.0), Part::Resistor { a: 1, b: 2, ohms: 220.0 }, Part::Diode { a: 0, k: 2, d }], 5);
    assert!((5.1..5.2).contains(&c.node_voltages()[2]), "{:?}", c.node_voltages());
}

#[test]
fn too_much_power_kills_it() {
    let parts = vec![supply(1, 12.0), Part::Resistor { a: 1, b: 2, ohms: 1e3 }, Part::Bjt { b: 2, c: 1, e: 0, q: NPN }];
    let mut c = Circuit::new(3, parts, 1e-5);
    (0..100_000).for_each(|_| c.step());
    assert!(c.is_burnt(2));
    assert_eq!(c.current(2), 0.0);
}

/// throw random transistor messes at it
#[test]
fn never_gets_stuck() {
    let mut r = 12345u64;
    let mut rnd = |n: usize| {
        r ^= r << 13;
        r ^= r >> 7;
        r ^= r << 17;
        (r >> 20) as usize % n
    };
    let (mut stuck, mut steps) = (0, 0);
    for _ in 0..400 {
        let nodes = 4 + rnd(5);
        let mut parts = vec![supply(1, 3.0 + rnd(12) as f64)];
        for _ in 0..4 + rnd(10) {
            let (a, b, c) = (rnd(nodes), rnd(nodes), rnd(nodes));
            let ohms = [100.0, 1e3, 10e3, 100e3][rnd(4)];
            parts.push(match rnd(7) {
                0 | 1 => Part::Resistor { a, b, ohms },
                2 => Part::Capacitor { a, b, farads: 100e-9, esr: 0.1 },
                3 => Part::Bjt { b: a, c: b, e: c, q: Bjt { pnp: rnd(2) == 1, ..NPN } },
                4 => Part::Mos { g: a, d: b, s: c, m: FET },
                5 => Part::Diode { a, k: b, d: Diode::from_vf(2.0, 0.02, 2.0, 6.0) },
                _ => Part::Coil { a, b, henry: 1e-3, ohms: 5.0, emf: 0.0, amps: 0.0 },
            });
        }
        let mut c = Circuit::new(nodes, parts, 1e-6);
        for _ in 0..200 {
            c.step();
            steps += 1;
            assert!(c.node_voltages().iter().all(|v| v.is_finite()), "{:#?}\n{:?} stuck {}", c.parts, c.node_voltages(), c.stuck);
        }
        if c.stuck > 0 { println!("BAD {} {:?}", c.stuck, c.parts); }
        stuck += c.stuck;
    }
    println!("stuck {stuck} of {steps}");
    assert!(stuck * 1000 < steps, "stuck {stuck} of {steps}");
}

#[test]
fn short_through_a_transistor_kills_it() {
    let supply = supply(1, 20.0);
    let q = Part::Bjt { b: 2, c: 1, e: 0, q: NPN };
    let mut c = Circuit::new(3, vec![supply, Part::Resistor { a: 1, b: 2, ohms: 100.0 }, Part::Resistor { a: 1, b: 0, ohms: 33.0 }, q], 1e-6);
    (0..1_000_000).for_each(|_| c.step());
    assert!(c.is_burnt(3));
}
