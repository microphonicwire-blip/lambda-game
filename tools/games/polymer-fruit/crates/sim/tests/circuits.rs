use sim::{runner::*, *};

fn red() -> Diode {
    Diode::from_vf(2.0, 0.02, 2.0, 5.0)
}
fn supply(volts: f64, amps: f64) -> Part {
    Part::Supply { pos: 1, neg: GND, volts, amps }
}
fn run(c: &mut Circuit, n: usize) {
    (0..n).for_each(|_| c.step());
}
/// supply -> button -> 220 -> led -> gnd
fn button_led(volts: f64, amps: f64) -> Circuit {
    let parts = vec![
        supply(volts, amps),
        Part::Switch { a: 1, b: 2, closed: false },
        Part::Resistor { a: 2, b: 3, ohms: 220.0 },
        Part::Diode { a: 3, k: GND, d: red() },
    ];
    Circuit::new(4, parts, 1e-6)
}
fn near(a: f64, b: f64, tol: f64) {
    assert!((a - b).abs() < tol, "{a} should be {b}");
}

#[test]
fn button_lights_led() {
    let mut c = button_led(5.0, 1.0);
    run(&mut c, 10);
    assert!(c.current(3).abs() < 1e-6);
    c.set_switch(1, true);
    run(&mut c, 10);
    let i = c.current(3);
    assert!((0.012..0.015).contains(&i), "{i}");
    // kirchhoff: same current everywhere
    let v = c.node_voltages();
    near((v[2] - v[3]) / 220.0, i, 1e-6);
    near(c.current(0), i, 1e-6);
    c.set_switch(1, false);
    run(&mut c, 10);
    assert!(c.current(3).abs() < 1e-6);
}

#[test]
fn reversed_led_stays_dark() {
    let parts = vec![
        supply(5.0, 1.0),
        Part::Resistor { a: 1, b: 2, ohms: 220.0 },
        Part::Diode { a: GND, k: 2, d: red() },
    ];
    let mut c = Circuit::new(3, parts, 1e-6);
    run(&mut c, 10);
    assert!(c.current(2).abs() < 1e-6);
}

#[test]
fn divider_and_pot() {
    let parts = vec![
        supply(10.0, 1.0),
        Part::Resistor { a: 1, b: 2, ohms: 1000.0 },
        Part::Resistor { a: 2, b: GND, ohms: 3000.0 },
        Part::Pot { a: GND, w: 3, b: 1, ohms: 10_000.0, pos: 0.25 },
    ];
    let mut c = Circuit::new(4, parts, 1e-6);
    c.step();
    near(c.node_voltages()[2], 7.5, 1e-3);
    near(c.node_voltages()[3], 2.5, 2e-3);
    c.set_pot(3, 0.75);
    c.step();
    near(c.node_voltages()[3], 7.5, 2e-3);
}

#[test]
fn rc_charges_on_the_right_curve() {
    let parts = vec![
        supply(5.0, 1.0),
        Part::Resistor { a: 1, b: 2, ohms: 1000.0 },
        Part::Capacitor { a: 2, b: GND, farads: 1e-6, esr: 0.0 },
    ];
    let mut c = Circuit::new(3, parts, 1e-6);
    run(&mut c, 1000);
    near(c.node_voltages()[2], 5.0 * (1.0 - (-1.0f64).exp()), 5e-3);
}

#[test]
fn supply_current_limits() {
    let mut c = Circuit::new(2, vec![supply(60.0, 2.0), Part::Resistor { a: 1, b: GND, ohms: 1.0 }], 1e-6);
    c.step();
    near(c.node_voltages()[1], 2.0, 2e-3);
    // dead short
    let mut c = Circuit::new(2, vec![supply(60.0, 10.0), Part::Resistor { a: 1, b: GND, ohms: 1e-3 }], 1e-6);
    c.step();
    near(c.current(0), 10.0, 1e-3);
    // led straight across a limited supply
    let mut c = Circuit::new(2, vec![supply(5.0, 0.02), Part::Diode { a: 1, k: GND, d: red() }], 1e-6);
    run(&mut c, 5);
    near(c.node_voltages()[1], 2.0, 1e-3);
}

#[test]
fn turning_the_knob_updates_the_circuit() {
    let mut c = Circuit::new(2, vec![supply(5.0, 1.0), Part::Resistor { a: 1, b: GND, ohms: 100.0 }], 1e-6);
    run(&mut c, 3);
    c.set_supply(0, 12.0, 1.0);
    c.step();
    near(c.node_voltages()[1], 12.0, 2e-3);
}

#[test]
fn unprotected_led_burns() {
    let mut c = button_led(60.0, 10.0);
    c.set_switch(1, true);
    run(&mut c, 200_000);
    assert!(c.is_burnt(3));
    assert_eq!(c.current(3), 0.0);
}

#[test]
fn floating_supply_and_series_leds() {
    // nothing referenced to node 0 apart from the leak
    let parts = vec![
        Part::Supply { pos: 1, neg: 2, volts: 9.0, amps: 1.0 },
        Part::Diode { a: 1, k: 3, d: red() },
        Part::Resistor { a: 3, b: 4, ohms: 220.0 },
        Part::Switch { a: 4, b: 5, closed: true },
        Part::Diode { a: 5, k: 2, d: red() },
    ];
    let mut c = Circuit::new(6, parts, 1e-6);
    run(&mut c, 5);
    let i = c.current(1);
    assert!((0.021..0.025).contains(&i), "{i}");
    near(c.current(4), i, 1e-6);
}

#[test]
fn random_networks_obey_kirchhoff() {
    let mut s = 12345u64;
    let mut r = |n: usize| {
        s ^= s << 13;
        s ^= s >> 7;
        s ^= s << 17;
        (s >> 20) as usize % n
    };
    for _ in 0..3000 {
        let n = 3 + r(10);
        let mut parts = vec![supply(1.0 + r(59) as f64, 0.05 + r(5) as f64)];
        for _ in 0..n * 2 {
            let (a, b) = (r(n), r(n));
            parts.push(match r(4) {
                0 => Part::Diode { a, k: b, d: Diode { i_max: 1e9, ..red() } },
                1 => Part::Switch { a, b, closed: r(2) == 0 },
                _ => Part::Resistor { a, b, ohms: [10.0, 220.0, 1e4][r(3)] },
            });
        }
        let mut c = Circuit::new(n, parts.clone(), 1e-6);
        run(&mut c, 20);
        assert_eq!(c.stuck, 0, "{parts:?}");
        let v = c.node_voltages();
        let mut sum = vec![0.0; n];
        for (i, p) in parts.iter().enumerate() {
            let (a, b, amps) = match *p {
                Part::Resistor { a, b, ohms } => (a, b, (v[a] - v[b]) / ohms),
                Part::Switch { a, b, closed } => (a, b, if closed { (v[a] - v[b]) / 0.05 } else { 0.0 }),
                Part::Diode { a, k, .. } => (a, k, c.current(i) + (v[a] - v[k]) * G_DIODE),
                Part::Supply { pos, neg, .. } => (neg, pos, c.current(i)),
                _ => unreachable!(),
            };
            sum[a] -= amps;
            sum[b] += amps;
        }
        for k in 1..n {
            assert!(sum[k].abs() < 2e-6, "node {k} leaks {} in {parts:?}", sum[k]);
        }
        assert!(v.iter().all(|v| v.abs() < 61.0), "{v:?} {parts:?}");
    }
}

#[test]
fn runner_keeps_realtime() {
    let r = Runner::start(button_led(5.0, 1.0), vec![]);
    r.send(Cmd::Switch(1, true));
    std::thread::sleep(std::time::Duration::from_millis(700));
    let s = r.snapshot();
    assert!(s.amps[3] > 0.012, "{:?}", s.amps);
    assert!(s.rate > 1e5, "{}", s.rate);
}

/// a pin driving an led, then letting go
#[test]
fn drives_and_sinks() {
    let led = Diode::from_vf(1.9, 0.02, 2.2, 6.0);
    let mut c = Circuit::new(
        3,
        vec![
            Part::Drive { a: 1, b: GND, volts: 3.3, ohms: 25.0 },
            Part::Resistor { a: 1, b: 2, ohms: 100.0 },
            Part::Diode { a: 2, k: GND, d: led },
            Part::Sink { a: 1, b: GND, amps: 0.0 },
        ],
        1e-6,
    );
    c.step();
    let on = c.current(2);
    assert!((0.008..0.013).contains(&on), "{on}");
    // what the drive sees matches the real node voltage
    assert!((c.across(0).unwrap() - c.node_voltages()[1]).abs() < 1e-9);
    c.set_sink(3, 0.02);
    c.step();
    assert!(c.current(2) < on - 0.002);
    c.set_sink(3, 0.0);
    c.set_drive(0, 0.0, 25.0);
    c.step();
    assert!(c.current(2) < 1e-6);
    c.set_drive(0, 3.3, sim::OPEN);
    c.step();
    assert!(c.current(2) < 1e-6 && c.across(0).is_some());
}
