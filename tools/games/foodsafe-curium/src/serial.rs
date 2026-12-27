//! talks to micropython over usb the way thonny does: the raw repl for files and scripts,
//! the normal prompt for typing. no graphics in here

use base64::Engine;
use base64::engine::general_purpose::STANDARD as B64;
use std::collections::VecDeque;

#[derive(Clone, Debug, PartialEq)]
pub enum Job {
    /// a folder
    List(String),
    Read(String),
    Write(String, Vec<u8>),
    /// file or empty folder
    Remove(String),
    Mkdir(String),
    Run(String),
}

#[derive(Clone, Debug, PartialEq)]
pub struct Entry {
    pub name: String,
    pub size: usize,
    pub dir: bool,
}

#[derive(Clone, Debug, PartialEq)]
pub enum News {
    /// whats in a folder, folders first
    Files(String, Vec<Entry>),
    Opened(String, Vec<u8>),
    Saved(String),
    Removed(String),
    /// for the console
    Text(String),
    Failed(String),
    Finished,
}

#[derive(PartialEq, Clone, Copy, Debug, Default)]
enum Phase {
    /// at the normal prompt or running something of its own
    #[default]
    Friendly,
    /// waiting for the raw prompt
    EnterRaw,
    /// waiting for OK
    Sent,
    Stdout,
    Stderr,
    Leaving,
}

#[derive(Default)]
pub struct Client {
    phase: Phase,
    jobs: VecDeque<Job>,
    job: Option<Job>,
    /// scripts left in this job, and how many there were
    steps: VecDeque<String>,
    total: usize,
    out: Vec<u8>,
    buf: Vec<u8>,
    err: Vec<u8>,
    /// the end of what the console saw, to spot the prompt
    tail: Vec<u8>,
    send: VecDeque<u8>,
}

const PROMPT: &[u8] = b">>> ";
/// bytes per tick
const CHUNK: usize = 4096;

fn py_str(s: &str) -> String {
    let mut o = String::from("'");
    for c in s.chars() {
        match c {
            '\'' | '\\' => o.extend(['\\', c]),
            '\n' => o += "\\n",
            '\r' => o += "\\r",
            c if (c as u32) < 32 => o += &format!("\\x{:02x}", c as u32),
            c => o.push(c),
        }
    }
    o + "'"
}

impl Job {
    /// scripts to run one after another
    fn steps(&self) -> VecDeque<String> {
        let one = |s: String| VecDeque::from([s]);
        match self {
            Job::List(d) => one(format!(
                "import os\nfor f in os.ilistdir({}): print(f[1]>>14&1,f[3] if len(f)>3 else 0,f[0],sep='\\t')\n",
                py_str(if d.is_empty() { "/" } else { d })
            )),
            Job::Read(n) => one(format!(
                "from binascii import b2a_base64 as h\nwith open({},'rb') as f:\n while 1:\n  b=f.read(384)\n  if not b: break\n  print(str(h(b),'ascii'),end='')\ndel h,f,b\n",
                py_str(n)
            )),
            Job::Write(n, data) => {
                let mut s = one(format!("from binascii import a2b_base64 as h\nf=open({},'wb')\nw=f.write\n", py_str(n)));
                s.extend(data.chunks(1536).map(|c| format!("w(h('{}'))\n", B64.encode(c))));
                s.push_back("f.close()\ndel f,w,h\n".into());
                s
            }
            Job::Remove(n) => one(format!("import os\nos.remove({})\n", py_str(n))),
            Job::Mkdir(n) => one(format!("import os\nos.mkdir({})\n", py_str(n))),
            Job::Run(code) => one(code.clone()),
        }
    }
}

impl Client {
    pub fn at_prompt(&self) -> bool {
        self.phase == Phase::Friendly && self.tail.ends_with(PROMPT)
    }

    /// a script has the board to itself
    pub fn running(&self) -> bool {
        matches!(self.job, Some(Job::Run(_))) || self.phase == Phase::Friendly && !self.at_prompt()
    }

    pub fn idle(&self) -> bool {
        self.at_prompt() && self.jobs.is_empty()
    }

    /// what its doing with files right now, and how far along
    pub fn progress(&self) -> Option<(&Job, f32)> {
        let j = self.job.as_ref().filter(|j| !matches!(j, Job::Run(_)))?;
        Some((j, 1.0 - self.steps.len() as f32 / self.total.max(1) as f32))
    }

    pub fn queue(&mut self, j: Job) {
        self.jobs.push_back(j);
    }

    /// keys typed into the console
    pub fn type_in(&mut self, b: &[u8]) {
        self.send.extend(b);
    }

    /// ctrl c, drops everything that was waiting
    pub fn stop(&mut self) {
        self.jobs.clear();
        self.steps.clear();
        self.send.clear();
        self.send.push_back(3);
    }

    /// the board rebooted or the cable came out
    pub fn lost(&mut self) {
        *self = Self::default();
    }

    /// `ready` is false while the last bytes havent been read yet
    pub fn tick(&mut self, input: &[u8], ready: bool) -> (Vec<u8>, Vec<News>) {
        let mut news = vec![];
        let mut text = vec![];
        for &b in input {
            self.byte(b, &mut text, &mut news);
        }
        if !text.is_empty() {
            // a character can be split between two reads
            self.out.extend(text);
            let good = match std::str::from_utf8(&self.out) {
                Err(e) if e.error_len().is_none() => e.valid_up_to(),
                _ => self.out.len(),
            };
            let s: Vec<u8> = self.out.drain(..good).collect();
            news.insert(0, News::Text(String::from_utf8_lossy(&s).into_owned()));
        }
        if self.at_prompt() && self.send.is_empty() && let Some(j) = self.jobs.pop_front() {
            self.steps = j.steps();
            self.total = self.steps.len();
            self.job = Some(j);
            self.phase = Phase::EnterRaw;
            self.buf.clear();
            self.send.push_back(1);
        }
        let n = if ready { self.send.len().min(CHUNK) } else { 0 };
        (self.send.drain(..n).collect(), news)
    }

    fn byte(&mut self, b: u8, text: &mut Vec<u8>, news: &mut Vec<News>) {
        match self.phase {
            Phase::Friendly => {
                text.push(b);
                self.tail.push(b);
                if self.tail.len() > 64 {
                    self.tail.drain(..32);
                }
            }
            Phase::EnterRaw => {
                self.buf.push(b);
                if self.buf.ends_with(b"to exit\r\n>") || self.buf == b">" {
                    let code = self.steps.pop_front().unwrap_or_default();
                    self.send.extend(code.as_bytes());
                    self.send.push_back(4);
                    self.buf.clear();
                    self.phase = Phase::Sent;
                }
            }
            Phase::Sent => {
                self.buf.push(b);
                if self.buf.ends_with(b"OK") {
                    self.buf.clear();
                    self.err.clear();
                    self.phase = Phase::Stdout;
                }
            }
            Phase::Stdout if b == 4 => self.phase = Phase::Stderr,
            Phase::Stdout if matches!(self.job, Some(Job::Run(_))) => text.push(b),
            Phase::Stdout => self.buf.push(b),
            Phase::Stderr if b == 4 => {
                let err = std::mem::take(&mut self.err);
                let out = std::mem::take(&mut self.buf);
                if err.is_empty() && !self.steps.is_empty() {
                    self.phase = Phase::EnterRaw;
                    return;
                }
                self.steps.clear();
                self.done(out, err, text, news);
                self.send.push_back(2);
                self.phase = Phase::Leaving;
            }
            Phase::Stderr => self.err.push(b),
            Phase::Leaving => {
                self.buf.push(b);
                if self.buf.ends_with(PROMPT) {
                    self.buf.clear();
                    self.tail = PROMPT.to_vec();
                    self.phase = Phase::Friendly;
                }
            }
        }
    }

    fn done(&mut self, out: Vec<u8>, err: Vec<u8>, text: &mut Vec<u8>, news: &mut Vec<News>) {
        let Some(job) = self.job.take() else { return };
        if let Job::Run(_) = job {
            text.extend(err);
            text.extend(PROMPT);
            news.push(News::Finished);
            return;
        }
        if !err.is_empty() {
            let e = String::from_utf8_lossy(&err);
            news.push(News::Failed(e.trim().lines().last().unwrap_or("").to_string()));
            return;
        }
        news.push(match job {
            Job::List(d) => {
                let s = String::from_utf8_lossy(&out);
                let mut files: Vec<Entry> = s
                    .lines()
                    .filter_map(|l| {
                        let mut p = l.splitn(3, '\t');
                        let (dir, size, name) = (p.next()?, p.next()?, p.next()?);
                        Some(Entry { name: name.into(), size: size.parse().ok()?, dir: dir == "1" })
                    })
                    .collect();
                files.sort_by(|a, b| (!a.dir, &a.name).cmp(&(!b.dir, &b.name)));
                News::Files(d, files)
            }
            Job::Read(n) => {
                let data = out.split(|b| *b == b'\n').filter_map(|l| B64.decode(l.trim_ascii()).ok()).flatten().collect();
                News::Opened(n, data)
            }
            Job::Write(n, _) => News::Saved(n),
            Job::Remove(n) => News::Removed(n),
            Job::Mkdir(n) => News::Saved(n),
            Job::Run(_) => unreachable!(),
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::chip::*;
    use sim::runner::Brain;
    use sim::{Circuit, Diode, Part};

    /// a board on usb with some parts around it, no window needed
    struct Desk {
        c: Circuit,
        b: Board,
        more: Vec<Box<dyn Brain>>,
        link: Link,
        client: Client,
        text: String,
        news: Vec<News>,
    }

    /// node numbers: gnd 0, legs count up from 1
    fn node(leg: usize) -> usize {
        if GND.contains(&leg) { 0 } else if V33.contains(&leg) { 1 } else { leg + 1 }
    }

    fn pin(gpio: u32) -> usize {
        PINS.iter().position(|g| g.1 == gpio).unwrap()
    }

    fn leg(gpio: u32) -> usize {
        PINS[pin(gpio)].0
    }

    impl Desk {
        fn new(parts: Vec<Part>, usb: bool, flash: &Flash) -> Self {
            Self::fed(parts, usb, flash, 3.3, 10e3)
        }

        /// volts on 3V3 and the resistor that pulls EN up
        fn fed(mut parts: Vec<Part>, usb: bool, flash: &Flash, volts: f64, en: f64) -> Self {
            parts.push(Part::Supply { pos: 1, neg: 0, volts, amps: 0.5 });
            parts.push(Part::Resistor { a: 1, b: node(EN), ohms: en });
            let nodes: Vec<usize> = (0..20).map(node).collect();
            let w = wire_up(&mut parts, &nodes);
            let link = Link::default();
            link.lock().unwrap().usb = usb;
            let c = Circuit::new(28, parts, 1e-6);
            Self { c, b: Board::new(w, flash, link.clone()), more: vec![], link, client: Client::default(), text: String::new(), news: vec![] }
        }

        fn ms(&mut self, n: usize) {
            for _ in 0..n {
                for _ in 0..1000 {
                    self.c.step();
                    self.b.step(&mut self.c);
                    for m in &mut self.more {
                        m.step(&mut self.c);
                    }
                }
                let (input, ready) = {
                    let mut l = self.link.lock().unwrap();
                    (std::mem::take(&mut l.from_chip), l.to_chip.is_empty())
                };
                let (out, news) = self.client.tick(&input, ready);
                self.link.lock().unwrap().to_chip.extend(out);
                for n in news {
                    if let News::Text(t) = &n {
                        self.text += t;
                    }
                    self.news.push(n);
                }
            }
        }

        fn wait(&mut self, what: &str, max: usize, f: impl Fn(&Self) -> bool) {
            for _ in 0..max / 5 {
                if f(self) {
                    return;
                }
                self.ms(5);
            }
            panic!("gave up waiting for {what}: {}\n{:?}", self.text, self.news);
        }

        fn boot(&mut self) {
            self.wait("the prompt", 1500, |d| d.client.idle());
        }

        fn run(&mut self, code: &str) -> String {
            self.text.clear();
            self.news.clear();
            self.client.queue(Job::Run(code.into()));
            self.wait("the script", 3000, |d| d.news.contains(&News::Finished) && d.client.idle());
            self.text.trim_end_matches(">>> ").trim().to_string()
        }
    }

    fn led(gpio: u32, ohms: f64) -> Vec<Part> {
        vec![
            Part::Resistor { a: node(leg(gpio)), b: 24, ohms },
            Part::Diode { a: 24, k: 0, d: Diode::from_vf(1.9, 0.02, 2.2, 6.0) },
        ]
    }

    #[test]
    fn blinks_an_led() {
        let mut d = Desk::new(led(4, 220.0), true, &Flash::new());
        d.boot();
        // D+ is pulled up so the computer notices it
        assert!(d.c.node_voltages()[node(DP)] > 3.0);
        assert!(d.c.current(1) < 1e-6);
        assert_eq!(d.run("from machine import Pin\np=Pin(4,Pin.OUT)\np.on()\nprint('lit',p.value())"), "lit 1");
        let on = d.c.current(1);
        assert!((0.004..0.008).contains(&on), "{on}");
        d.run("p.off()");
        assert!(d.c.current(1) < 1e-6);
        // half duty is half the light
        d.run("from machine import PWM\nw=PWM(Pin(4),freq=1000,duty_u16=32768)");
        let mut sum = 0.0;
        for _ in 0..20_000 {
            d.c.step();
            d.b.step(&mut d.c);
            sum += d.c.current(1) / 20_000.0;
        }
        assert!((sum / on - 0.5).abs() < 0.03, "{sum} {on}");
    }

    #[test]
    fn reads_buttons_and_voltages() {
        let mut parts = vec![
            Part::Switch { a: node(leg(5)), b: 0, closed: false },
            Part::Pot { a: 0, w: node(leg(0)), b: 1, ohms: 10e3, pos: 0.5 },
        ];
        parts.push(Part::Resistor { a: 25, b: 0, ohms: 1e3 });
        let mut d = Desk::new(parts, true, &Flash::new());
        d.boot();
        assert_eq!(d.run("from machine import Pin,ADC\nb=Pin(5,Pin.IN,Pin.PULL_UP)\nprint(b.value())"), "1");
        let volts = d.run("a=ADC(Pin(0))\nprint(a.read_uv())");
        let v = volts.parse::<f64>().unwrap_or_else(|_| panic!("{volts}")) / 1e6;
        assert!((v - 1.65).abs() < 0.1, "{v}");
        d.run("n=0\ndef hit(p):\n global n\n n+=1\nb.irq(hit,Pin.IRQ_FALLING)");
        d.c.set_switch(0, true);
        d.ms(5);
        assert_eq!(d.run("print(b.value(),n)"), "0 1");
    }

    #[test]
    fn files_and_errors() {
        let mut d = Desk::new(vec![], true, &Flash::new());
        d.boot();
        let long: String = (0..150).map(|i| format!("print('line {i} é \\\\ \"q\"')\n")).collect();
        d.client.queue(Job::Write("main.py".into(), long.clone().into_bytes()));
        // a folder with something that isnt text in it
        let blob: Vec<u8> = (0..20_000u32).map(|i| ((i * i) >> 3) as u8).collect();
        d.client.queue(Job::Mkdir("pics".into()));
        d.client.queue(Job::Write("pics/x.bin".into(), blob.clone()));
        d.client.queue(Job::Read("pics/x.bin".into()));
        d.client.queue(Job::List("".into()));
        d.client.queue(Job::Read("main.py".into()));
        d.client.queue(Job::Read("nope.py".into()));
        d.wait("the files", 6000, |d| d.news.iter().any(|n| matches!(n, News::Failed(_))));
        assert!(d.news.contains(&News::Saved("main.py".into())));
        let e = |name: &str, size, dir| Entry { name: name.into(), size, dir };
        let files = vec![e("pics", 0, true), e("boot.py", 139, false), e("main.py", long.len(), false)];
        assert!(d.news.contains(&News::Files("".into(), files)), "{:?}", d.news);
        assert!(d.news.contains(&News::Opened("pics/x.bin".into(), blob)));
        assert!(d.news.contains(&News::Opened("main.py".into(), long.into_bytes())));
        assert!(d.news.contains(&News::Failed("OSError: [Errno 2] ENOENT".into())));
        assert!(d.run("import nothing").contains("ImportError: no module named 'nothing'"));
        // stop button
        d.client.queue(Job::Run("while True: pass".into()));
        d.ms(100);
        assert!(d.client.running());
        d.client.stop();
        d.wait("it to stop", 500, |d| d.client.idle());
        assert!(d.text.contains("KeyboardInterrupt"));

        // its flash moves to another board, which runs main.py off the bench supply
        d.ms(150);
        let flash = d.link.lock().unwrap().flash.take().expect("flash");
        assert!(flash.len() < 60, "{}", flash.len());
        let mut e = Desk::new(vec![], false, &flash);
        e.ms(400);
        assert!(e.link.lock().unwrap().powered);
        e.link.lock().unwrap().usb = true;
        e.ms(5);
        e.client.type_in(b"\r");
        e.ms(50);
        assert!(e.client.at_prompt(), "{}", e.text);
        // too little voltage or a floating EN and nothing happens
        for (volts, en) in [(2.5, 10e3), (3.3, 1e9)] {
            let mut f = Desk::fed(vec![], false, &flash, volts, en);
            f.ms(20);
            assert!(!f.link.lock().unwrap().powered, "{volts} {en}");
        }
    }

    /// the whole thing off a drawn board: power, data and the screen all go through copper
    fn on_copper(job: &crate::job::Job, cable: crate::gadgets::Cable) -> (Desk, crate::play::Netlist, crate::oled::Link) {
        let port = job.parts.iter().find(|p| p.kind == crate::parts::Kind::Usb).unwrap().id;
        let link = crate::gadgets::Link::default();
        link.lock().unwrap().cable = cable;
        let mut n = crate::play::netlist(job, &[(port, link)].into_iter().collect(), 5.0, 0.5);
        let c = Circuit::new(n.nodes, std::mem::take(&mut n.parts), 1e-6);
        let (link, screen) = (Link::default(), crate::oled::Link::default());
        // the laptop only sees it if the data lines get there
        link.lock().unwrap().usb = n.data.values().all(|d| d.is_ok());
        let b = Board::new(n.chips.pop().unwrap().1, &Flash::new(), link.clone());
        let mut more = std::mem::take(&mut n.brains);
        more.push(Box::new(crate::oled::Oled::new(n.oleds.pop().unwrap().1, screen.clone())));
        (Desk { c, b, more, link, client: Client::default(), text: String::new(), news: vec![] }, n, screen)
    }

    #[test]
    fn works_on_a_board() {
        use crate::gadgets::Cable;
        use crate::parts::{Kind, Tint};
        let job = crate::play::tests::computer(true);
        for cable in [Cable::A, Cable::C] {
            let (mut d, n, screen) = on_copper(&job, cable);
            d.boot();
            let led = job.parts.iter().find(|p| p.kind == Kind::Led(Tint::Red)).unwrap().id;
            assert_eq!(d.run("from machine import Pin\nPin(4,Pin.OUT).on()\nprint('hi')"), "hi");
            assert!(d.c.current(n.index[&led]) > 0.003);
            d.run("from machine import Pin,I2C\ni=I2C(0,sda=Pin(8),scl=Pin(9))\nfor c in (0x8d,0x14,0xaf,0xa5): i.writeto(0x3c,bytes([0,c]))\nprint(i.scan())");
            assert!(d.text.contains("[60]"), "{}", d.text);
            d.ms(5);
            assert!(screen.lock().unwrap().rows.iter().any(|r| *r != 0));
        }
        // nothing plugged in
        let (mut d, ..) = on_copper(&job, Cable::None);
        d.ms(30);
        assert!(!d.link.lock().unwrap().powered);
        // power works without the data lines, the laptop just cant talk to it
        let job = crate::play::tests::computer(false);
        let (mut d, n, _) = on_copper(&job, Cable::A);
        assert_eq!(n.data.values().next().unwrap(), &Err("D+ and D- of the chip dont go to the usb port"));
        d.ms(50);
        assert!(d.link.lock().unwrap().powered);
    }

    #[test]
    fn five_volts_on_3v3_kills_it() {
        let mut d = Desk::fed(vec![], true, &Flash::new(), 3.6, 10e3);
        d.boot();
        assert!(!d.link.lock().unwrap().dead[13]);
        let mut d = Desk::fed(vec![], true, &Flash::new(), 5.0, 10e3);
        d.ms(100);
        let l = d.link.lock().unwrap();
        assert!(l.dead[13] && !l.powered);
    }

    /// gnd, 3v3 and two pins of a screen
    fn with_oled(scl: u32, sda: u32) -> (Desk, crate::oled::Link) {
        let mut parts = vec![];
        let w = crate::oled::wire_up(&mut parts, &[0, 1, node(leg(scl)), node(leg(sda))]);
        let mut d = Desk::new(parts, true, &Flash::new());
        let glass = crate::oled::Link::default();
        d.more.push(Box::new(crate::oled::Oled::new(w, glass.clone())));
        d.boot();
        (d, glass)
    }

    #[test]
    fn oled_over_i2c() {
        let (mut d, glass) = with_oled(9, 8);
        assert_eq!(d.run("from machine import Pin,I2C\ni=I2C(0,scl=Pin(9),sda=Pin(8),freq=400000)\nprint(i.scan())"), "[60]");
        assert_eq!(d.run("print(i.readfrom(60,1))"), "b'@'");
        d.client.queue(Job::Write("ssd1306.py".into(), include_bytes!("../scripts/lib/ssd1306.py").to_vec()));
        d.wait("the driver", 3000, |d| d.news.contains(&News::Saved("ssd1306.py".into())));
        let out = d.run("import ssd1306\no=ssd1306.SSD1306_I2C(128,64,i)\no.pixel(3,5,1)\no.pixel(127,63,1)\no.show()\nprint('ok')");
        assert_eq!(out, "ok");
        d.ms(2);
        let g = glass.lock().unwrap();
        let mut want = [0u128; 64];
        (want[5], want[63]) = (1 << 3, 1 << 127);
        assert_eq!(g.rows, want);
    }

    /// a busy computer changes the step size whenever it likes
    #[test]
    fn oled_survives_step_changes() {
        let (mut d, glass) = with_oled(9, 8);
        d.client.queue(Job::Write("ssd1306.py".into(), include_bytes!("../scripts/lib/ssd1306.py").to_vec()));
        d.wait("the driver", 3000, |d| d.news.contains(&News::Saved("ssd1306.py".into())));
        d.run("from machine import Pin,I2C\nimport ssd1306\no=ssd1306.SSD1306_I2C(128,64,I2C(0,scl=Pin(9),sda=Pin(8)))");
        d.client.queue(Job::Run("for k in range(12):\n o.fill(k&1)\n o.text('hi',5,5,~k&1)\n o.show()\nprint('ok')".into()));
        d.news.clear();
        let mut k = 0u64;
        while !d.news.contains(&News::Finished) {
            d.ms(1);
            for _ in 0..(k * 37 % 91) {
                d.c.step();
                d.b.step(&mut d.c);
                d.more[0].step(&mut d.c);
            }
            k += 1;
            d.c.set_dt([1e-6, 2e-6, 4e-6][(k / 3 % 3) as usize]);
            assert!(k < 3000, "{}", d.text);
        }
        assert!(d.text.contains("ok"), "{}", d.text);
        let shaky = glass.lock().unwrap().rows;
        d.c.set_dt(1e-6);
        d.run("o.fill(1)\no.text('hi',5,5,0)\no.show()");
        d.ms(2);
        let steady = glass.lock().unwrap().rows;
        assert!(steady.iter().any(|r| *r == u128::MAX) && steady[8] != u128::MAX);
        assert_eq!(shaky, steady);
    }

    /// python wiggling the pins itself, while the sim takes bigger steps than its clock
    #[test]
    fn soft_i2c_on_a_slow_computer() {
        let job = crate::play::tests::wired(true, ["IO8", "IO4", "IO5"]);
        for dt in [1e-6, 2e-6, 4e-6, 16e-6] {
            let (mut d, _, screen) = on_copper(&job, crate::gadgets::Cable::C);
            d.boot();
            d.client.queue(Job::Write("ssd1306.py".into(), include_bytes!("../scripts/lib/ssd1306.py").to_vec()));
            d.wait("the driver", 3000, |d| d.news.contains(&News::Saved("ssd1306.py".into())));
            d.c.set_dt(dt);
            let out = d.run("from machine import Pin,SoftI2C\nimport ssd1306\no=ssd1306.SSD1306_I2C(128,64,SoftI2C(scl=Pin(5),sda=Pin(4)))\no.pixel(3,5,1)\no.pixel(127,63,1)\no.show()\nprint('ok')");
            assert_eq!(out, "ok", "{dt}");
            d.ms(2);
            let mut want = [0u128; 64];
            (want[5], want[63]) = (1 << 3, 1 << 127);
            assert_eq!(screen.lock().unwrap().rows, want, "{dt}");
        }
    }

    #[test]
    fn i2c_without_anyone_there() {
        let mut d = Desk::new(vec![], true, &Flash::new());
        d.boot();
        let out = d.run("from machine import Pin,I2C\ni=I2C(0,scl=Pin(9),sda=Pin(8),freq=100000)\nprint(i.scan())\ni.writeto(60,b'x')");
        assert!(out.starts_with("[]") && out.contains("OSError"), "{out}");
    }

    #[test]
    fn five_volts_kills_a_pin() {
        let feed = |ohms| vec![Part::Supply { pos: 26, neg: 0, volts: 5.0, amps: 1.0 }, Part::Resistor { a: 26, b: node(leg(2)), ohms }];
        let mut d = Desk::new(feed(10e3), true, &Flash::new());
        d.boot();
        d.ms(200);
        assert!(!d.link.lock().unwrap().dead[pin(2)]);
        assert_eq!(d.run("from machine import Pin\nprint(Pin(2,Pin.IN).value())"), "1");
        let mut d = Desk::new(feed(0.1), true, &Flash::new());
        d.boot();
        d.ms(200);
        assert!(d.link.lock().unwrap().dead[pin(2)]);
        assert_eq!(d.run("from machine import Pin\nprint(Pin(2,Pin.IN).value())"), "0");
    }

    /// run a file on a bare board, `PY=x.py cargo test scratch -- --ignored --nocapture`
    #[test]
    #[ignore]
    fn scratch() {
        let (mut d, glass) = with_oled(9, 8);
        for f in std::env::var("PUT").unwrap_or_default().split_whitespace() {
            let name = f.rsplit('/').next().unwrap().to_string();
            d.client.queue(Job::Write(name.clone(), std::fs::read(f).unwrap()));
            d.wait("upload", 60_000, |d| d.news.contains(&News::Saved(name.clone())));
        }
        d.client.queue(Job::Run(std::fs::read_to_string(std::env::var("PY").unwrap()).unwrap()));
        d.wait("it", 120_000, |d| d.news.contains(&News::Finished) && d.client.idle());
        println!("{}", d.text);
        for y in glass.lock().unwrap().rows.chunks(2) {
            let dot = |x: usize| [' ', '\'', '.', ':'][(y[0] >> x & 1 | (y[1] >> x & 1) << 1) as usize];
            println!("|{}|", (0..128).map(dot).collect::<String>());
        }
    }

    /// how fast it goes, `cargo test --release speed -- --ignored --nocapture`
    #[test]
    #[ignore]
    fn speed() {
        let mut d = Desk::new(led(4, 220.0), true, &Flash::new());
        d.boot();
        for (name, code) in [
            ("pass", "while True: pass"),
            ("idle", "import time\ntime.sleep_ms(1000)"),
            ("busy", "while True: pass"),
            ("toggling", "from machine import Pin\np=Pin(4,Pin.OUT)\nwhile True:\n p.on()\n p.off()"),
            ("open drain", "from machine import Pin\np=Pin(4,Pin.OPEN_DRAIN,Pin.PULL_UP)\nwhile True:\n p.on()\n p.off()"),
        ] {
            d.client.queue(Job::Run(code.into()));
            d.ms(50);
            let t = std::time::Instant::now();
            d.ms(300);
            println!("{name}: {:.2}x realtime", 0.3 / t.elapsed().as_secs_f64());
            d.client.stop();
            d.wait("it to stop", 500, |d| d.client.idle());
        }
    }
}
