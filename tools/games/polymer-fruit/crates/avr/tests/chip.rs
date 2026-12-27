//! real arduino builds on the chip. these need an arduino install, without one they skip themselves

use avr::sketch::Tools;
use avr::{Avr, read_hex};

fn build(name: &str, code: &str) -> Option<Avr> {
    let Some(tools) = Tools::find() else {
        println!("no arduino tools here, skipping");
        return None;
    };
    let dir = std::env::temp_dir().join(format!("polymer-avr-{name}"));
    let hex = tools.build(code, &dir).unwrap_or_else(|e| panic!("{e:#?}"));
    Some(Avr::new(&read_hex(&hex).unwrap(), &[]))
}

/// run in 1 us steps like the game does, `f` gets the pins and says what they read
fn run(a: &mut Avr, ms: u64, mut f: impl FnMut(&Avr, u64) -> u32) -> String {
    let end = a.now() + ms * 16_000;
    while a.now() < end {
        a.run(a.now() + 16);
        let now = a.now();
        let i = f(a, now);
        a.set_inputs(i);
    }
    String::from_utf8_lossy(&a.serial_take()).into_owned()
}

/// inputs with nothing connected, outputs read themselves
fn floating(a: &Avr) -> u32 {
    (0..24).filter(|i| a.pin(*i).out.unwrap_or(a.pin(*i).pull_up)).map(|i| 1 << i).sum()
}

#[test]
fn maths() {
    let code = r#"
volatile long a = 123456789, b = -9876;
volatile float f = 3.14159, g = -0.001;
volatile uint32_t u = 4000000000UL;
volatile long long big = 1234567890123LL;
volatile int8_t c = -100;
void setup() {
  Serial.begin(115200);
  Serial.println(a * b); Serial.println(a / b); Serial.println(a % b);
  Serial.println(f * g, 8); Serial.println(sin(f / 2), 5); Serial.println(sqrt(f), 5); Serial.println(f / g, 2);
  Serial.println(u / 7); Serial.println(u % 1000); Serial.println(u >> 3);
  Serial.println((long)(big / 1000003)); Serial.println((long)(big >> 9)); Serial.println(c * 3); Serial.println((c >> 1) - 7);
  uint32_t crc = 0xffffffff;
  for (long i = 0; i < 2000; i++) { crc ^= (uint8_t)(i * 7 + (i >> 3)); for (byte k = 0; k < 8; k++) crc = crc & 1 ? crc >> 1 ^ 0xedb88320 : crc >> 1; }
  Serial.println(crc ^ 0xffffffff, HEX);
  Serial.println(String("hi ") + 42 + F(" there"));
}
void loop() {}
"#;
    let Some(mut a) = build("maths", code) else { return };
    let out = run(&mut a, 300, |a, _| floating(a));
    let (x, y) = (123456789i32, -9876i32);
    let mut crc = u32::MAX;
    for i in 0..2000i32 {
        crc ^= (i * 7 + (i >> 3)) as u8 as u32;
        for _ in 0..8 {
            crc = if crc & 1 != 0 { crc >> 1 ^ 0xedb88320 } else { crc >> 1 };
        }
    }
    let big = 1234567890123i64;
    let want = [
        x.wrapping_mul(y).to_string(), (x / y).to_string(), (x % y).to_string(),
        "-0.00314159".into(), "1.00000".into(), "1.77245".into(), "-3141.59".into(),
        (4000000000u32 / 7).to_string(), "0".into(), (4000000000u32 >> 3).to_string(),
        ((big / 1000003) as i32).to_string(), ((big >> 9) as i32).to_string(), "-300".into(), "-57".into(),
        format!("{:X}", !crc), "hi 42 there".into(),
    ];
    assert_eq!(out.lines().collect::<Vec<_>>(), want);
}

#[test]
fn time_and_pwm() {
    let code = r#"
void setup() {
  Serial.begin(9600);
  pinMode(13, OUTPUT); pinMode(4, OUTPUT);
  const byte p[] = {3, 5, 6, 9, 10, 11};
  for (byte i = 0; i < 6; i++) { pinMode(p[i], OUTPUT); analogWrite(p[i], 30 + i * 40); }
  tone(4, 1000);
}
void loop() { digitalWrite(13, HIGH); delay(100); digitalWrite(13, LOW); delayMicroseconds(5000); Serial.println(micros()); }
"#;
    let Some(mut a) = build("pwm", code) else { return };
    let mut high = [0u32; 24];
    let mut edges = [0u32; 24];
    let mut was = 0;
    run(&mut a, 60, |a, _| floating(a));
    let mut steps = 0;
    let mut led = vec![];
    let out = run(&mut a, 1050, |a, now| {
        let i = floating(a);
        for k in 0..24 {
            high[k] += i >> k & 1;
            edges[k] += (i & !was) >> k & 1;
        }
        if (i ^ was) & 1 << 5 != 0 {
            led.push(now as f64 / 16e3);
        }
        was = i;
        steps += 1;
        i
    });
    let duty = |pin: usize| high[pin] as f64 / steps as f64;
    // tone borrows timer 2, so 3 and 11 stop being pwm, like the real thing
    for (pin, want) in [(21, 70.0), (22, 110.0), (1, 150.0), (2, 190.0)] {
        assert!((duty(pin) - want / 255.0).abs() < 0.006, "pin {pin} {} {}", duty(pin), want / 255.0);
    }
    assert!((edges[21] as f64 / 1.05 - 976.6).abs() < 4.0, "{}", edges[21]);
    assert!((edges[1] as f64 / 1.05 - 490.2).abs() < 4.0, "{}", edges[1]);
    assert!((edges[20] as f64 / 1.05 - 1000.0).abs() < 6.0, "{}", edges[20]);
    assert!((led[3] - led[1] - 105.4).abs() < 0.6, "{led:?}");
    let t: Vec<i64> = out.lines().filter_map(|l| l.parse().ok()).collect();
    assert!((t[4] - t[3] - 105_200).abs() < 600, "{t:?}");
}

#[test]
fn inputs_and_serial() {
    let code = r#"
#include <EEPROM.h>
#include <avr/wdt.h>
volatile int hits = 0;
void hit() { hits++; }
void setup() {
  Serial.begin(57600);
  pinMode(2, INPUT_PULLUP); pinMode(7, INPUT);
  attachInterrupt(digitalPinToInterrupt(2), hit, FALLING);
  Serial.print("boot "); Serial.println(EEPROM.read(5));
  EEPROM.write(5, 77);
  Serial.println(analogRead(A3)); Serial.println(analogRead(A7));
  Serial.println(pulseIn(7, HIGH));
}
void loop() {
  if (Serial.available()) { String s = Serial.readStringUntil('\n'); s.toUpperCase(); Serial.println(s + hits); if (s == "BITE") { wdt_enable(WDTO_15MS); while (1); } }
}
"#;
    let Some(mut a) = build("inputs", code) else { return };
    a.set_analog(3, 2.5);
    a.set_analog(7, 1.0);
    let out = run(&mut a, 80, |a, now| {
        let ms = now as f64 / 16e3;
        let mut i = floating(a);
        // a 1.5 ms pulse on d7
        if (40.0..41.5).contains(&ms) {
            i |= 1 << 23;
        }
        // three presses on d2
        if ms > 50.0 && ms < 56.0 && ms % 2.0 < 1.0 {
            i &= !(1 << 18);
        }
        i
    });
    let l: Vec<&str> = out.lines().collect();
    assert_eq!(l[..2], ["boot 255", "512"], "{out}");
    assert_eq!(l[2], "204");
    assert!((l[3].parse::<i32>().unwrap() - 1500).abs() < 20, "{out}");
    a.serial_send(b"hello\n");
    let out = run(&mut a, 30, |a, _| floating(a));
    assert_eq!(out.trim(), "HELLO3");
    assert_eq!(a.eeprom()[5], 77);
    assert!(a.eeprom_changed());
    a.serial_send(b"bite\n");
    let out = run(&mut a, 60, |a, _| floating(a));
    assert!(out.starts_with("BITE3") && out.contains("boot 77"), "{out}");
}

/// two chips with their serial pins crossed over
#[test]
fn chips_can_talk() {
    let ping = "void setup() { Serial.begin(19200); } void loop() { Serial.write('a'); delay(5); }";
    let pong = "#include <SoftwareSerial.h>\nSoftwareSerial s(8, 9); int n; void setup() { Serial.begin(19200); s.begin(9600); } void loop() { if (Serial.read() == 'a') n++; if (n == 10) { Serial.println(\"ten\"); s.print('z'); n = 0; } }";
    let (Some(mut a), Some(mut b)) = (build("ping", ping), build("pong", pong)) else { return };
    let mut heard = false;
    let mut wire = true;
    for _ in 0..80_000 {
        a.run(a.now() + 16);
        b.run(b.now() + 16);
        let tx = a.pin(17).out.unwrap_or(true);
        let i = floating(&b) & !(1 << 16) | (tx as u32) << 16 | 1;
        b.set_inputs(i);
        let soft = b.pin(1).out.unwrap_or(true);
        heard |= wire && !soft;
        wire = soft;
    }
    assert!(String::from_utf8_lossy(&b.serial_take()).starts_with("ten"));
    assert!(heard);
}

#[test]
fn says_whats_wrong() {
    let Some(tools) = Tools::find() else { return };
    let dir = std::env::temp_dir().join("polymer-avr-wrong");
    let e = tools.build("void setup() {}\nvoid loop() {\n  blink();\n}\n", &dir).unwrap_err();
    assert_eq!(e[0].line, Some(3));
    let e = tools.build("void gone();\nvoid setup() {}\nvoid loop() {\n  gone();\n}\n", &dir).unwrap_err();
    assert!(e[0].text.contains("gone"), "{e:?}");
}

#[test]
fn bad_hex_files() {
    assert!(read_hex("hello").is_err());
    assert!(read_hex(":0100").is_err());
    assert!(read_hex(":0100000001FF").is_err());
    assert_eq!(read_hex(":0100000001FE\n:00000001FF\n").unwrap(), [1]);
}

/// cargo test -p avr --release speed -- --ignored --nocapture
#[test]
#[ignore]
fn speed() {
    let Some(mut a) = build("speed", "volatile float x; void setup() { pinMode(9, OUTPUT); analogWrite(9, 99); } void loop() { x = x * 1.01 + analogRead(0); }") else { return };
    let t = std::time::Instant::now();
    run(&mut a, 5000, |a, _| a.pin(1).out.unwrap_or(false) as u32);
    println!("{:.1}x realtime", 5.0 / t.elapsed().as_secs_f64());
}
