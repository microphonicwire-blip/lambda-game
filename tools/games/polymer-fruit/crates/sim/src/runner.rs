//! runs a circuit in realtime on its own thread

use crate::Circuit;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, mpsc};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

pub enum Cmd {
    Switch(usize, bool),
    Pot(usize, f64),
    Supply(usize, f64, f64),
    Ohms(usize, f64),
    Burn(usize),
    /// 1 is realtime
    Speed(f64),
}

/// something that watches the circuit and drives parts of it, called after every step
pub trait Brain: Send {
    fn step(&mut self, c: &mut Circuit);
}

#[derive(Clone, Default)]
pub struct Snapshot {
    pub volts: Vec<f64>,
    /// average current per part since the last snapshot (diodes and supplies only)
    pub amps: Vec<f64>,
    pub burnt: Vec<bool>,
    /// simulated steps per real second
    pub rate: f64,
    /// how much faster than that this core could go
    pub headroom: f64,
}

pub struct Runner {
    tx: mpsc::Sender<Cmd>,
    snap: Arc<Mutex<Snapshot>>,
    stop: Arc<AtomicBool>,
    thread: Option<JoinHandle<()>>,
}

/// slowest rate we fall back to when a circuit is too heavy
const DT_MAX: f64 = 1e-4;
const TICK: Duration = Duration::from_millis(2);

impl Runner {
    pub fn start(mut c: Circuit, mut brains: Vec<Box<dyn Brain>>) -> Self {
        let (tx, rx) = mpsc::channel();
        let snap = Arc::new(Mutex::new(Snapshot::default()));
        let stop = Arc::new(AtomicBool::new(false));
        let (out, quit) = (snap.clone(), stop.clone());
        let thread = std::thread::Builder::new()
            .name("circuit sim".into())
            .spawn(move || {
                let n = c.parts.len();
                let finest = c.dt();
                let mut last = Instant::now();
                let mut owed = 0.0;
                let mut speed = 1.0;
                let mut sum = vec![0.0; n];
                let (mut busy, mut steps, mut window) = (Duration::ZERO, 0u64, Instant::now());
                let (mut rate, mut headroom) = (0.0, 0.0);
                let mut cost = (0.0, 0.0);
                let mut volts = vec![];
                while !quit.load(Ordering::Relaxed) {
                    for cmd in rx.try_iter() {
                        match cmd {
                            Cmd::Switch(p, on) => c.set_switch(p, on),
                            Cmd::Pot(p, x) => c.set_pot(p, x),
                            Cmd::Supply(p, v, a) => c.set_supply(p, v, a),
                            Cmd::Ohms(p, r) => c.set_ohms(p, r),
                            Cmd::Burn(p) => c.set_burnt(p),
                            Cmd::Speed(x) => speed = x,
                        }
                    }
                    let now = Instant::now();
                    // dont try to catch up after a stall
                    owed += (now - last).as_secs_f64().min(0.02) * speed;
                    last = now;
                    let count = (owed / c.dt()) as u64;
                    owed -= count as f64 * c.dt();
                    sum.fill(0.0);
                    for k in 0..count {
                        // time a few of them to see whos slow, the circuit or the chips
                        let t = (k % 64 == 0).then(Instant::now);
                        c.step();
                        // chips can change the network after this, so look now
                        for (p, i) in c.device_currents() {
                            sum[p] += i;
                        }
                        if k + 1 == count {
                            volts = c.node_voltages();
                        }
                        let t2 = t.map(|_| Instant::now());
                        for b in &mut brains {
                            b.step(&mut c);
                        }
                        if let (Some(a), Some(b)) = (t, t2) {
                            cost.0 += (b - a).as_secs_f64();
                            cost.1 += b.elapsed().as_secs_f64();
                        }
                    }
                    let spent = now.elapsed();
                    busy += spent;
                    steps += count;
                    if window.elapsed() > Duration::from_millis(250) {
                        let w = window.elapsed().as_secs_f64();
                        rate = steps as f64 / w;
                        headroom = w / busy.as_secs_f64().max(1e-9);
                        // bigger steps dont make a chip any faster, then it just runs a bit slow
                        if headroom < 1.3 && c.dt() < DT_MAX && cost.0 > cost.1 {
                            c.set_dt(c.dt() * 2.0);
                        } else if headroom > 4.0 && c.dt() > finest {
                            // the slow patch is over
                            c.set_dt(c.dt() * 0.5);
                        }
                        cost = (0.0, 0.0);
                        (busy, steps, window) = (Duration::ZERO, 0, Instant::now());
                    }
                    if count > 0 {
                        let s = Snapshot {
                            volts: std::mem::take(&mut volts),
                            amps: sum.iter().map(|s| s / count as f64).collect(),
                            burnt: (0..n).map(|p| c.is_burnt(p)).collect(),
                            rate,
                            headroom,
                        };
                        *out.lock().unwrap() = s;
                    }
                    std::thread::sleep(TICK.saturating_sub(spent));
                }
            })
            .expect("sim thread");
        Self { tx, snap, stop, thread: Some(thread) }
    }

    pub fn send(&self, c: Cmd) {
        let _ = self.tx.send(c);
    }

    pub fn snapshot(&self) -> Snapshot {
        self.snap.lock().unwrap().clone()
    }
}

impl Drop for Runner {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
        if let Some(t) = self.thread.take() {
            let _ = t.join();
        }
    }
}
