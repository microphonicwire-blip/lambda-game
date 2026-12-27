//! turns the board into a circuit and runs it while in play mode

use crate::Mode;
use crate::bench::Psu;
use crate::edit::{Hover, Placed, Ptr, Target, puff};
use crate::{chip, gadgets, oled, probe};
use crate::laptop::{Esp, cable_of};
use crate::job::{Desk, GOOD, Job, local};
use crate::models::Gadget;
use crate::parts::{BUTTON_CAP_Y, BuzzerState, ButtonState, DisplayState, Kind, Kit, LedState, OLED_Z, OledState, oled_picture, PotState, SEG_OFF, SEGS, SLIDE_X, SlideState, Tint};
use crate::slab::{BOTTOM_Y, Slab};
use crate::sound::Sfx;
use bevy::platform::collections::HashMap;
use bevy::prelude::*;
use pcb::{At, MELTS, Run, Step};
use sim::runner::{Brain, Cmd, Runner, Snapshot};
use sim::{Bjt, Circuit, Mos, Part};

/// sim resolution, a microsecond
const DT: f64 = 1e-6;

/// the running circuit and how it maps back to the scene
#[derive(Resource, Default)]
pub struct Bridge {
    runner: Option<Runner>,
    snap: Snapshot,
    parts: HashMap<Entity, usize>,
    /// circuit node of every leg
    legs: HashMap<Entity, Vec<usize>>,
    copper: Copper,
    supply: (usize, usize),
    leads: [Option<(u32, usize)>; 2],
    /// which socket every chip talks through, or why it cant
    data: HashMap<u32, Result<u32, &'static str>>,
    /// where the multimeter looks
    pub probe: probe::Link,
    /// something melted, so its a different circuit now
    stale: bool,
}

/// traces and holes in the circuit
#[derive(Default, Clone)]
pub struct Copper {
    hole: HashMap<At, usize>,
    /// with the circuit node on each end
    runs: Vec<(Run, [usize; 2])>,
    run_at: HashMap<Step, usize>,
}

const SUPPLY: usize = 0;

// both die somewhere past double what the datasheet allows
const NPN: Bjt = Bjt { is: 6.7e-15, bf: 200.0, br: 0.74, pnp: false, p_max: 1.5 };
const PNP: Bjt = Bjt { is: 1.4e-15, bf: 180.0, br: 4.0, pnp: true, p_max: 1.5 };
const FET: Mos = Mos { vt: 1.7, k: 0.17, bv: 60.0, p_max: 1.2 };

impl Bridge {
    fn volt(&self, node: usize) -> Option<f64> {
        self.snap.volts.get(node).copied()
    }

    pub fn leg(&self, e: Entity, k: usize) -> Option<f64> {
        self.volt(*self.legs.get(&e)?.get(k)?)
    }

    /// circuit node of a leg or of the copper at a hole
    pub fn node(&self, at: At, leg: Option<(Entity, usize)>) -> Option<usize> {
        match leg {
            Some((e, k)) => self.legs.get(&e)?.get(k).copied(),
            None => self.copper.hole.get(&at).copied(),
        }
    }

    pub fn step_node(&self, s: Step) -> Option<usize> {
        Some(self.copper.runs[*self.copper.run_at.get(&s)?].1[0])
    }

    pub fn data(&self, chip: u32) -> Option<Result<u32, &'static str>> {
        self.data.get(&chip).copied()
    }

    pub fn hole(&self, at: At) -> Option<f64> {
        self.volt(*self.copper.hole.get(&at)?)
    }

    /// volts, amps and degrees above the room
    pub fn step(&self, s: Step) -> Option<(f64, f64, f64)> {
        let (run, ends) = &self.copper.runs[*self.copper.run_at.get(&s)?];
        let amps = self.run_amps(run, *ends)?;
        // both ends are nearly the same, so the middle will do
        Some(((self.volt(ends[0])? + self.volt(ends[1])?) * 0.5, amps, run.heat(amps)))
    }

    fn run_amps(&self, run: &Run, ends: [usize; 2]) -> Option<f64> {
        Some((self.volt(ends[0])? - self.volt(ends[1])?).abs() / run.ohms)
    }

    /// path, amps along it and volts of every piece of copper
    pub fn flows(&self) -> Vec<(Vec<(u8, At)>, f64, f64)> {
        let one = |(run, ends): &(Run, [usize; 2])| {
            let (a, b) = (self.volt(ends[0])?, self.volt(ends[1])?);
            Some((run.path(), (a - b) / run.ohms, (a + b) * 0.5))
        };
        self.copper.runs.iter().filter_map(one).collect()
    }

    /// current through a part, parts made of several diodes count up from 0
    pub fn amps_of(&self, e: Entity, k: usize) -> Option<(f32, bool)> {
        let i = self.parts.get(&e)? + k;
        Some((*self.snap.amps.get(i)? as f32, *self.snap.burnt.get(i)?))
    }

    /// led current
    pub fn amps(&self, e: Entity) -> Option<f64> {
        self.snap.amps.get(*self.parts.get(&e)?).copied()
    }

    pub fn part(&self, e: Entity) -> Option<usize> {
        self.parts.get(&e).copied()
    }

    pub fn running(&self) -> bool {
        self.runner.is_some()
    }

    pub fn rate(&self) -> Option<(f64, f64)> {
        (self.snap.rate > 0.0).then_some((self.snap.rate, self.snap.headroom))
    }

    pub fn supply(&self, psu: &Psu) {
        self.send(Cmd::Supply(SUPPLY, psu.volts as f64, psu.amps as f64));
    }

    pub fn send(&self, c: Cmd) {
        if let Some(r) = &self.runner {
            r.send(c);
        }
    }
}

pub struct Netlist {
    pub parts: Vec<Part>,
    /// first circuit part of each component, displays and slide switches use several
    pub index: HashMap<u32, usize>,
    pub legs: HashMap<u32, Vec<usize>>,
    pub copper: Copper,
    pub nodes: usize,
    pub supply: (usize, usize),
    pub brains: Vec<Box<dyn Brain>>,
    pub chips: Vec<(u32, chip::Wiring)>,
    pub oleds: Vec<(u32, oled::Wiring)>,
    pub data: HashMap<u32, Result<u32, &'static str>>,
}

impl Copper {
    pub fn node(&self, at: At) -> Option<usize> {
        self.hole.get(&at).copied()
    }

    pub fn step_node(&self, s: Step) -> Option<usize> {
        Some(self.runs[*self.run_at.get(&s)?].1[0])
    }
}

/// follow the copper from every chip to a usb socket
fn data_lines(job: &Job, parts: &[Part], nodes: usize, legs: &HashMap<u32, Vec<usize>>) -> HashMap<u32, Result<u32, &'static str>> {
    let mut up: Vec<usize> = (0..nodes).collect();
    let root = |up: &[usize], mut i: usize| {
        while up[i] != i {
            i = up[i];
        }
        i
    };
    for p in parts {
        // traces, and the little series resistors some boards have
        if let Part::Resistor { a, b, ohms } = *p
            && ohms < 100.0
        {
            let (a, b) = (root(&up, a), root(&up, b));
            up[a] = b;
        }
    }
    let port = |id: u32, l: [usize; 3]| l.map(|k| root(&up, legs[&id][k]));
    let socks: Vec<(u32, [usize; 3])> = job.parts.iter().filter(|p| p.kind == Kind::Usb).map(|p| (p.id, port(p.id, [2, 1, 3]))).collect();
    let chips = job.parts.iter().filter(|p| p.kind == Kind::Esp32);
    let look = |c: [usize; 3]| {
        let mut why = if socks.is_empty() { "theres no usb-c port on the board" } else { "D+ and D- of the chip dont go to the usb port" };
        for (id, u) in &socks {
            if c[0] == c[1] || u[0] == u[1] {
                why = "D+ and D- are shorted together";
            } else if c[0] == u[1] && c[1] == u[0] {
                why = "D+ and D- are swapped";
            } else if c[0] == u[0] && c[1] == u[1] {
                if c[2] == u[2] {
                    return Ok(*id);
                }
                why = "the chip and the usb port need the same ground";
            } else if c[0] == u[0] {
                why = "D- isnt connected";
            } else if c[1] == u[1] {
                why = "D+ isnt connected";
            }
        }
        Err(why)
    };
    chips.map(|p| (p.id, look(port(p.id, [chip::DP, chip::DM, chip::GND[0]])))).collect()
}

/// a joint that never got hot enough. some touch a bit, most dont
fn cold(amount: f32) -> Option<f64> {
    (amount > 0.35).then(|| 6.0 + ((GOOD - amount) as f64 * 14.0).powi(2))
}

/// merge everything joined by solder, then number whats left. node 0 is the black lead
pub fn netlist(job: &Job, links: &HashMap<u32, gadgets::Link>, volts: f64, amps: f64) -> Netlist {
    let copper = job.board.as_ref().map(|b| b.network()).unwrap_or_default();
    let holes: HashMap<At, usize> = job.board.iter().flat_map(|b| &b.holes).zip(&copper.hole).map(|(h, n)| (h.at, *n)).collect();
    // copper first, then every leg, then two for leads that arent plugged in
    let mut first: HashMap<u32, usize> = default();
    let mut count = copper.nodes;
    for p in &job.parts {
        first.insert(p.id, count);
        count += p.holes.len();
    }
    let spare = count;
    let mut up: Vec<usize> = (0..count + 2).collect();
    fn root(up: &mut [usize], mut i: usize) -> usize {
        while up[i] != i {
            up[i] = up[up[i]];
            i = up[i];
        }
        i
    }
    let join = |up: &mut Vec<usize>, a: usize, b: usize| {
        let (a, b) = (root(up, a), root(up, b));
        up[a] = b;
    };
    let mut bad = vec![];
    for p in &job.parts {
        let f = first[&p.id];
        for (k, (h, s)) in p.holes.iter().zip(&p.solder).enumerate() {
            let Some(hole) = holes.get(h) else { continue };
            if *s >= GOOD {
                join(&mut up, f + k, *hole);
            } else if let Some(ohms) = cold(*s) {
                bad.push((f + k, *hole, ohms));
            }
        }
        match p.kind {
            Kind::Button => {
                join(&mut up, f, f + 1);
                join(&mut up, f + 2, f + 3);
            }
            Kind::Display(1) => join(&mut up, f + 2, f + 7),
            Kind::Esp32 => {
                for [a, b] in [chip::V33, chip::GND] {
                    join(&mut up, f + a, f + b);
                }
            }
            _ => {}
        }
    }
    let ground = |kind: Kind, leg: usize| job.parts.iter().filter(move |p| p.kind == kind).map(move |p| (p.id, leg));
    // both cables go to the same laptop
    let usb: Vec<usize> = ground(Kind::Usb, 3).map(|(id, l)| first[&id] + l).collect();
    usb.windows(2).for_each(|w| join(&mut up, w[0], w[1]));
    for (a, b) in &job.bridges {
        if let (Some(a), Some(b)) = (holes.get(a), holes.get(b)) {
            join(&mut up, *a, *b);
        }
    }
    let lead = |i: usize| job.leads[i].and_then(|(id, side)| Some(first.get(&id)? + side));
    let mut ids: HashMap<usize, usize> = default();
    // without the black lead, measure from the usb port
    let chip = ground(Kind::Esp32, chip::GND[0]).map(|(id, l)| first[&id] + l).next();
    let gnd = root(&mut up, lead(1).or(usb.first().copied()).or(chip).unwrap_or(spare));
    ids.insert(gnd, 0);
    let node: Vec<usize> = (0..count + 2)
        .map(|i| {
            let r = root(&mut up, i);
            let next = ids.len();
            *ids.entry(r).or_insert(next)
        })
        .collect();

    let supply = (node[lead(0).unwrap_or(spare + 1)], node[lead(1).unwrap_or(spare)]);
    let mut parts = vec![Part::Supply { pos: supply.0, neg: supply.1, volts, amps }];
    let mut runs = vec![];
    for r in &copper.runs {
        runs.push((r.clone(), [node[r.a], node[r.b]]));
        parts.push(Part::Resistor { a: node[r.a], b: node[r.b], ohms: r.ohms });
    }
    parts.extend(bad.into_iter().map(|(a, b, ohms)| Part::Resistor { a: node[a], b: node[b], ohms }));
    let (mut brains, mut chips, mut oleds) = (vec![], vec![], vec![]);
    let (mut index, mut legs) = (HashMap::default(), HashMap::default());
    for it in &job.parts {
        let f = first[&it.id];
        let n: Vec<usize> = (f..f + it.holes.len()).map(|i| node[i]).collect();
        legs.insert(it.id, n.clone());
        index.insert(it.id, parts.len());
        let part = match it.kind {
            Kind::Blank | Kind::Terminal => {
                index.remove(&it.id);
                continue;
            }
            Kind::Esp32 => {
                index.remove(&it.id);
                chips.push((it.id, chip::wire_up(&mut parts, &n)));
                continue;
            }
            Kind::Oled => {
                index.remove(&it.id);
                oleds.push((it.id, oled::wire_up(&mut parts, &n)));
                continue;
            }
            Kind::Passive | Kind::Timer | Kind::Logic(_) | Kind::Fuse(_) | Kind::Guard(..) | Kind::Reg | Kind::Usb => {
                brains.push(gadgets::wire_up(it.kind, &mut parts, &n, links.get(&it.id).cloned().unwrap_or_default()));
                continue;
            }
            Kind::Rgb => {
                for (a, t) in [(n[0], Tint::Red), (n[2], Tint::Green), (n[3], Tint::Blue)] {
                    parts.push(Part::Diode { a, k: n[1], d: Kind::Led(t).diode().unwrap() });
                }
                continue;
            }
            // legs are emitter, base, collector
            Kind::Npn => Part::Bjt { b: n[1], c: n[2], e: n[0], q: NPN },
            Kind::Pnp => Part::Bjt { b: n[1], c: n[2], e: n[0], q: PNP },
            Kind::Fet => {
                parts.push(Part::Mos { g: n[1], d: n[2], s: n[0], m: FET });
                Part::Capacitor { a: n[1], b: n[0], farads: 50e-12, esr: 1.0 }
            }
            Kind::Display(digits) => {
                let leg = |name: &str| n[it.kind.leg_names().iter().position(|l| *l == name).unwrap()];
                for digit in 1..=digits {
                    let k = if digits == 1 { leg("com") } else { leg(&format!("digit {digit}")) };
                    for s in SEGS {
                        parts.push(Part::Diode { a: leg(s), k, d: it.kind.diode().unwrap() });
                    }
                }
                continue;
            }
            Kind::Slide => {
                parts.push(Part::Switch { a: n[1], b: n[0], closed: !it.right });
                Part::Switch { a: n[1], b: n[2], closed: it.right }
            }
            Kind::Resistor(ohms) => Part::Resistor { a: n[0], b: n[1], ohms },
            Kind::Led(_) | Kind::Diode | Kind::Zener(_) | Kind::Buzzer => Part::Diode { a: n[0], k: n[1], d: it.kind.diode().unwrap() },
            Kind::Button => Part::Switch { a: n[0], b: n[2], closed: false },
            Kind::Pot(ohms) => Part::Pot { a: n[0], w: n[1], b: n[2], ohms, pos: it.pot.unwrap_or(0.5) as f64 },
            Kind::Ceramic(farads) => Part::Capacitor { a: n[0], b: n[1], farads, esr: 0.02 },
            Kind::Electro(farads) => Part::Capacitor { a: n[0], b: n[1], farads, esr: 0.4 },
        };
        parts.push(part);
    }
    let data = data_lines(job, &parts, ids.len(), &legs);
    let copper = Copper { hole: holes.into_iter().map(|(h, n)| (h, node[n])).collect(), runs, run_at: copper.run_at.into_iter().collect() };
    Netlist { parts, index, legs, nodes: ids.len(), copper, supply, brains, chips, oleds, data }
}

pub fn start_stop(
    mode: Res<Mode>,
    desk: Res<Desk>,
    mut bridge: ResMut<Bridge>,
    placed: Query<(Entity, &Placed)>,
    mut leds: Query<&mut LedState>,
    mut buttons: Query<&mut ButtonState>,
    mut gadgets: Query<&mut Gadget>,
    (mut esps, mut oleds): (Query<&mut Esp>, Query<&mut OledState>),
    mut heat: ResMut<Heat>,
    mut psu: ResMut<Psu>,
    scope: Res<crate::scope::Bench>,
) {
    let moved = *mode == Mode::Play && (bridge.stale || bridge.leads != desk.job.leads);
    if !mode.is_changed() && !moved {
        return;
    }
    *bridge = Bridge { leads: desk.job.leads, ..default() };
    psu.live = None;
    for mut b in &mut buttons {
        b.down = false;
    }
    if *mode == Mode::Edit {
        for mut l in &mut leds {
            l.level = 0.0;
        }
        for mut o in &mut oleds {
            o.link = default();
        }
        for mut b in &mut esps {
            b.link = default();
        }
        heat.0.clear();
        return;
    }
    let entity: HashMap<u32, Entity> = placed.iter().map(|(e, p)| (p.id, e)).collect();
    let mut links = HashMap::default();
    for (e, p) in &placed {
        if let Ok(mut g) = gadgets.get_mut(e) {
            let link = gadgets::Link::default();
            {
                let mut l = link.lock().unwrap();
                (l.dead, l.cable) = (g.dead, cable_of(&desk.job, p.id));
            }
            g.link = link.clone();
            links.insert(p.id, link);
        }
    }
    let n = netlist(&desk.job, &links, psu.volts as f64, psu.amps as f64);
    let mut all = n.parts;
    let meter = probe::wire_up(&mut all);
    let scope = crate::scope::Scope::new(scope.link.clone(), &mut all);
    let mut circuit = Circuit::new(n.nodes, all, DT);
    let mut brains = n.brains;
    brains.push(Box::new(scope));
    for (id, w) in n.chips {
        if let Some(mut b) = entity.get(&id).and_then(|e| esps.get_mut(*e).ok()) {
            let link = b.plug_in();
            brains.push(Box::new(chip::Board::new(w, &b.flash, link)));
        }
    }
    for (id, w) in n.oleds {
        if let Some(mut o) = entity.get(&id).and_then(|e| oleds.get_mut(*e).ok()) {
            o.link = default();
            o.link.lock().unwrap().dead = o.dead;
            brains.push(Box::new(oled::Oled::new(w, o.link.clone())));
        }
    }
    let probe = probe::Link::default();
    brains.push(Box::new(probe::Probe::new(meter, probe.clone())));
    for p in &desk.job.parts {
        for (k, _) in p.burnt.iter().enumerate().filter(|b| *b.1) {
            if let Some(&i) = n.index.get(&p.id) {
                circuit.set_burnt(i + k);
            }
        }
    }
    *bridge = Bridge {
        runner: Some(Runner::start(circuit, brains)),
        parts: n.index.into_iter().filter_map(|(id, i)| Some((*entity.get(&id)?, i))).collect(),
        legs: n.legs.into_iter().filter_map(|(id, l)| Some((*entity.get(&id)?, l))).collect(),
        copper: n.copper,
        supply: n.supply,
        leads: desk.job.leads,
        data: n.data,
        probe,
        ..default()
    };
}

/// degrees above the room for every trace thats warm
#[derive(Resource, Default)]
pub struct Heat(HashMap<u32, f32>);

impl Heat {
    /// 0 is cool, 1 is about to let go
    pub fn of(&self, id: u32) -> f32 {
        let t = self.0.get(&id).copied().unwrap_or(0.0);
        // you only see it once its really hot
        ((t - 110.0) / (MELTS as f32 - 110.0)).clamp(0.0, 1.0)
    }
}

/// thin traces and big currents dont mix
pub fn melt(
    time: Res<Time>,
    mode: Res<Mode>,
    mut bridge: ResMut<Bridge>,
    mut heat: ResMut<Heat>,
    mut desk: ResMut<Desk>,
    slab: Single<&Transform, With<Slab>>,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
) {
    if *mode != Mode::Play || !bridge.running() || bridge.snap.amps.is_empty() {
        return;
    }
    let dt = time.delta_secs();
    let Some(b) = &desk.job.board else { return };
    let mut goal: HashMap<u32, (f32, Step)> = default();
    for (run, ends) in &bridge.copper.runs {
        let t = run.heat(bridge.run_amps(run, *ends).unwrap_or(0.0)).min(9000.0) as f32;
        // goes in the middle, thats the furthest from anything that cools it
        let mid = run.steps[run.steps.len() / 2];
        for tr in b.traces.iter().filter(|tr| t > 1.0 && tr.steps().contains(&mid)) {
            if goal.get(&tr.id).is_none_or(|g| t > g.0) {
                goal.insert(tr.id, (t, mid));
            }
        }
    }
    let mut blown = vec![];
    for tr in &b.traces {
        let (want, at) = goal.get(&tr.id).copied().unwrap_or((0.0, (0, (0, 0), (0, 0))));
        let now = heat.0.entry(tr.id).or_default();
        *now += (want - *now) * (dt / 1.8).min(1.0);
        if *now > MELTS as f32 && want > 0.0 {
            *now = 0.0;
            blown.push((tr.id, at));
        }
    }
    if let Some((id, at)) = blown.pop() {
        let spot = (local(b, at.1) + local(b, at.2)) * 0.5;
        let y = if at.0 == pcb::TOP { 0.2 } else { BOTTOM_Y };
        puff(&mut c, &mut kit, slab.transform_point(vec3(spot.x, y, spot.y)));
        sfx.write(Sfx::Pop);
        bridge.stale = true;
        let hit = |t: &&mut pcb::Trace| t.id == id;
        if let Some(t) = desk.bypass_change_detection().job.board.as_mut().and_then(|b| b.traces.iter_mut().find(hit)) {
            t.burnt.push(at);
        }
        desk.set_changed();
    }
}

/// press buttons and twist pots
pub fn interact(
    mode: Res<Mode>,
    ptr: Res<Ptr>,
    hover: Res<Hover>,
    bridge: Res<Bridge>,
    mut held: Local<Option<Entity>>,
    mut buttons: Query<&mut ButtonState>,
    mut pots: Query<&mut PotState>,
    mut slides: Query<&mut SlideState>,
    mut sfx: MessageWriter<Sfx>,
) {
    let part = |e: Entity| bridge.parts.get(&e).copied();
    let over = match hover.hit {
        Some((e, Target::Part, _)) => Some(e),
        _ => None,
    };
    if *mode == Mode::Play && ptr.pressed {
        *held = over;
        if let Some(e) = over
            && let (Ok(mut s), Some(i)) = (slides.get_mut(e), part(e))
        {
            s.right = !s.right;
            // let go of one side before touching the other
            let (off, on) = if s.right { (i, i + 1) } else { (i + 1, i) };
            bridge.send(Cmd::Switch(off, false));
            bridge.send(Cmd::Switch(on, true));
            sfx.write(if s.right { Sfx::ButtonDown } else { Sfx::ButtonUp });
        }
        if let Some(e) = over
            && let (Ok(mut b), Some(i)) = (buttons.get_mut(e), part(e))
        {
            b.down = true;
            bridge.send(Cmd::Switch(i, true));
            sfx.write(Sfx::ButtonDown);
        }
    }
    if !ptr.down || *mode != Mode::Play {
        if let Some(e) = held.take()
            && let Ok(mut b) = buttons.get_mut(e)
            && b.down
        {
            b.down = false;
            if let Some(i) = part(e) {
                bridge.send(Cmd::Switch(i, false));
            }
            sfx.write(Sfx::ButtonUp);
        }
    }
    let twist = match (*held, over) {
        (Some(e), _) => Some((e, (ptr.delta.x - ptr.delta.y) * 0.005)),
        _ => None,
    };
    if *mode == Mode::Play
        && let Some((e, d)) = twist
        && d != 0.0
        && let (Ok(mut p), Some(i)) = (pots.get_mut(e), part(e))
    {
        let new = (p.pos + d).clamp(0.0, 1.0);
        if (new * 30.0).floor() != (p.pos * 30.0).floor() {
            sfx.write(Sfx::Detent);
        }
        p.pos = new;
        bridge.send(Cmd::Pot(i, new as f64));
    }
}

/// sim results back onto the bench
pub fn show(
    time: Res<Time>,
    mut bridge: ResMut<Bridge>,
    mut psu: ResMut<Psu>,
    mut leds: Query<(Entity, &mut LedState, &GlobalTransform)>,
    buttons: Query<&ButtonState>,
    pots: Query<&PotState, Changed<PotState>>,
    mut at: Query<&mut Transform>,
    mut lights: Query<&mut PointLight>,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
) {
    let snap = bridge.runner.as_ref().map(|r| r.snapshot()).filter(|s| !s.volts.is_empty());
    if let Some(s) = snap {
        let (p, n) = bridge.supply;
        psu.live = Some(((s.volts[p] - s.volts[n]) as f32, s.amps[SUPPLY] as f32));
        bridge.snap = s;
    }
    let dt = time.delta_secs();
    for (e, mut l, pos) in &mut leds {
        if let Some(&i) = bridge.parts.get(&e)
            && let (Some(a), Some(&burnt)) = (bridge.snap.amps.get(i), bridge.snap.burnt.get(i))
        {
            l.level = (*a as f32 / 0.02).clamp(0.0, 5.0);
            if burnt && !l.burnt {
                l.burnt = true;
                l.level = 0.0;
                sfx.write(Sfx::Pop);
                puff(&mut c, &mut kit, pos.translation() + Vec3::Y * 7.0);
            }
        }
        // a hint of afterglow so it doesnt look like a light switch
        let new = l.shown.lerp(l.level, 1.0 - (-dt * 60.0).exp());
        let new = if (new - l.level).abs() < 0.002 { l.level } else { new };
        // charred lens, also when a save comes back with a dead led in it
        let char = LinearRgba::new(0.035, 0.028, 0.024, 0.9);
        let died = l.burnt && l.tint != char;
        if died {
            l.tint = char;
        }
        if new == l.shown && !died {
            continue;
        }
        l.shown = new;
        // eyes are not linear, a few mA already looks bright
        let b = new.powf(0.6);
        let col = LinearRgba::rgb(l.color.x, l.color.y, l.color.z);
        if let Some(mut m) = kit.mats.get_mut(&l.lens) {
            // its own light sits right on top of the lens, so fade the surface out or it goes white
            let off = (1.0 - b * 4.0).max(0.03);
            m.base_color = LinearRgba { alpha: l.tint.alpha, ..l.tint * off }.into();
            m.emissive = col * (b * 1300.0);
        }
        if let Some(mut m) = kit.mats.get_mut(&l.core) {
            m.emissive = (col + LinearRgba::rgb(0.12, 0.12, 0.12)) * (b * 2600.0);
        }
        if let Ok(mut p) = lights.get_mut(l.light) {
            p.intensity = b * 9.0e6;
        }
    }
    for b in &buttons {
        if let Ok(mut t) = at.get_mut(b.cap) {
            let goal = BUTTON_CAP_Y - if b.down { 0.75 } else { 0.0 };
            if t.translation.y != goal {
                t.translation.y = t.translation.y.move_towards(goal, dt * 30.0);
            }
        }
    }
    for p in &pots {
        if let Ok(mut t) = at.get_mut(p.knob) {
            t.rotation = Quat::from_rotation_y((0.5 - p.pos) * 4.7);
        }
    }
}

/// 7 segment displays, buzzers and slide switches
pub fn show_more(
    time: Res<Time>,
    bridge: Res<Bridge>,
    mut displays: Query<(Entity, &mut DisplayState, &GlobalTransform)>,
    mut buzzers: Query<(Entity, &mut BuzzerState, Option<&Gadget>, &GlobalTransform)>,
    mut sinks: Query<&mut AudioSink>,
    slides: Query<&SlideState>,
    mut at: Query<&mut Transform>,
    sounds: Res<crate::sound::Sounds>,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
) {
    for (e, mut d, pos) in &mut displays {
        for k in 0..d.segs.len() {
            let (amps, burnt) = bridge.amps_of(e, k).unwrap_or_default();
            if burnt && !d.burnt[k] {
                d.burnt[k] = true;
                sfx.write(Sfx::Pop);
                puff(&mut c, &mut kit, pos.translation() + Vec3::Y * 9.0);
            }
            let b = (amps / 0.02).clamp(0.0, 3.0).powf(0.6);
            let b = if b < 0.01 { 0.0 } else { b };
            if (b - d.shown[k]).abs() < 0.004 && (b == 0.0) == (d.shown[k] == 0.0) {
                continue;
            }
            d.shown[k] = b;
            if let Some(mut m) = kit.mats.get_mut(&d.segs[k]) {
                let [r, g, bl] = SEG_OFF;
                m.base_color = if b > 0.0 { Color::srgb_u8(60, 8, 6) } else { Color::srgb_u8(r, g, bl) };
                m.emissive = LinearRgba::rgb(1.0, 0.05, 0.025) * (b * 1100.0);
            }
        }
    }
    for (e, mut b, passive, pos) in &mut buzzers {
        if let Some(g) = passive {
            let (hz, loud) = {
                let l = g.link.lock().unwrap();
                (l.hz, l.loud)
            };
            // you cant hear past that anyway
            let on = bridge.running() && loud > 0.01 && hz < 18_000.0;
            match b.tone {
                Some(t) if !on => {
                    b.tone = None;
                    c.entity(t).despawn();
                }
                Some(t) => {
                    if let Ok(mut s) = sinks.get_mut(t) {
                        s.set_speed(hz / crate::sound::REED_HZ);
                        s.set_volume(bevy::audio::Volume::Linear(loud));
                    }
                }
                None if on => b.tone = Some(c.spawn((sounds.reed(hz, loud), ChildOf(e))).id()),
                None => {}
            }
            continue;
        }
        let (amps, burnt) = bridge.amps_of(e, 0).unwrap_or_default();
        if burnt && !b.burnt {
            b.burnt = true;
            sfx.write(Sfx::Pop);
            puff(&mut c, &mut kit, pos.translation() + Vec3::Y * 9.0);
        }
        let on = amps > 0.003;
        if on && b.tone.is_none() {
            // child of the buzzer so it cant outlive it
            b.tone = Some(c.spawn((sounds.buzz((amps / 0.025).clamp(0.1, 1.3)), ChildOf(e))).id());
        } else if !on && let Some(t) = b.tone.take() {
            c.entity(t).despawn();
        }
    }
    for s in &slides {
        if let Ok(mut t) = at.get_mut(s.lever) {
            let goal = if s.right { SLIDE_X } else { -SLIDE_X };
            if t.translation.x != goal {
                t.translation.x = t.translation.x.move_towards(goal, time.delta_secs() * 45.0);
            }
        }
    }
}

/// oled screens
pub fn show_screens(
    mut oleds: Query<(&mut OledState, &GlobalTransform)>,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
) {
    for (mut o, at) in &mut oleds {
        let (rows, level, version, dead) = {
            let g = o.link.lock().unwrap();
            if g.version == o.shown {
                continue;
            }
            (g.rows, g.level, g.version, g.dead)
        };
        o.shown = version;
        if dead && !o.dead {
            o.dead = true;
            sfx.write(Sfx::Pop);
            puff(&mut c, &mut kit, at.transform_point(vec3(0.0, 9.0, OLED_Z)));
        }
        // a new one every time, writing over the old one skips its small sizes
        let tex = kit.images.add(oled_picture(&rows));
        if let Some(mut m) = kit.mats.get_mut(&o.mat) {
            m.emissive_texture = Some(tex);
            m.emissive = LinearRgba::rgb(0.62, 0.86, 1.0) * (level * 700.0);
        }
    }
}

#[cfg(test)]
pub mod tests {
    use super::*;
    use crate::job::Fitted;
    use pcb::{BOTTOM, Board, TOP};

    /// usb-c, fuse, regulator, bare chip, screen and an led, all in copper
    pub fn computer(lines: bool) -> Job {
        wired(lines, ["IO4", "IO8", "IO9"])
    }

    /// same, `pins` are the led, sda and scl
    pub fn wired(lines: bool, pins: [&str; 3]) -> Job {
        let step = |k: Kind, at: At| k.pins().iter().map(|p| (at.0 + p.x, at.1 + p.y)).collect::<Vec<At>>();
        let list = [
            (Kind::Usb, step(Kind::Usb, (60, 5))),
            (Kind::Fuse(0.5), vec![(44, 6), (28, 6)]),
            (Kind::Reg, step(Kind::Reg, (12, 16))),
            (Kind::Resistor(5100.0), vec![(76, 6), (92, 6)]),
            (Kind::Resistor(5100.0), vec![(76, 14), (92, 14)]),
            (Kind::Esp32, step(Kind::Esp32, (48, 38))),
            (Kind::Resistor(10e3), vec![(22, 34), (38, 34)]),
            (Kind::Electro(10e-6), vec![(12, 28), (16, 28)]),
            (Kind::Resistor(220.0), vec![(22, 66), (38, 66)]),
            (Kind::Led(Tint::Red), vec![(12, 66), (16, 66)]),
            (Kind::Oled, step(Kind::Oled, (104, 54))),
        ];
        let mut b = Board::new(132, 100);
        for h in list.iter().flat_map(|l| &l.1) {
            b.drill(*h).unwrap();
        }
        let leg = |part: usize, name: &str| {
            let k = list[part].0.leg_names().iter().position(|n| *n == name).unwrap_or_else(|| panic!("{name} of {part}"));
            list[part].1[k]
        };
        let mut wires = vec![
            ((0, "CC1"), (3, "1")),
            ((0, "CC2"), (4, "1")),
            ((0, "VBUS"), (1, "1")),
            ((1, "2"), (2, "IN")),
            ((2, "OUT"), (7, "+")),
            ((2, "OUT"), (6, "1")),
            ((6, "2"), (5, "EN")),
            ((6, "1"), (5, "3V3")),
            ((5, pins[0]), (8, "2")),
            ((8, "1"), (9, "+")),
            ((5, pins[1]), (10, "SDA")),
            ((5, pins[2]), (10, "SCL")),
            ((5, "3V3"), (10, "VCC")),
            ((3, "2"), (4, "2")),
            ((0, "GND"), (4, "2")),
            ((0, "GND"), (2, "GND")),
            ((2, "GND"), (7, "-")),
            ((7, "-"), (9, "-")),
            ((5, "GND"), (0, "GND")),
            ((4, "2"), (10, "GND")),
        ];
        if lines {
            wires.splice(0..0, [((5, "D+"), (0, "D+")), ((5, "D-"), (0, "D-"))]);
        }
        for (x, y) in wires {
            let (from, to) = (leg(x.0, x.1), leg(y.0, y.1));
            let path = b.route(b.end(TOP, from), b.end(TOP, to), 0.25, TOP).unwrap_or_else(|_| panic!("no way from {x:?} to {y:?}"));
            b.lay(path, 0.25);
        }
        let mut j = Job { board: Some(b), ..default() };
        for (kind, holes) in &list {
            let mut f = Fitted::new(*kind, holes.clone(), 0);
            f.solder.fill(1.0);
            j.put(f);
        }
        j.usb[0] = Some(j.parts[0].id);
        j
    }

    /// drilled, routed and soldered: 5 V -> button -> 220 ohm -> led -> ground
    fn goal() -> (Job, [u32; 4]) {
        let mut b = Board::new(64, 48);
        let term = vec![(6, 16), (6, 24)];
        let button = vec![(20, 10), (20, 22), (28, 10), (28, 22)];
        let res = vec![(38, 10), (38, 26)];
        let led = vec![(48, 26), (52, 26)];
        for h in term.iter().chain(&button).chain(&res).chain(&led) {
            b.drill(*h).unwrap();
        }
        for (from, to) in [((6, 16), (20, 10)), ((28, 10), (38, 10)), ((38, 26), (48, 26)), ((52, 26), (6, 24))] {
            let path = b.route(b.end(TOP, from), b.end(TOP, to), 0.25, TOP).unwrap();
            b.lay(path, 0.25);
        }
        let mut j = Job { board: Some(b), ..default() };
        let mut put = |kind, holes: Vec<At>| {
            let mut f = Fitted::new(kind, holes, 0);
            f.solder.fill(1.0);
            j.put(f)
        };
        let ids = [put(Kind::Terminal, term), put(Kind::Button, button), put(Kind::Resistor(220.0), res), put(Kind::Led(Tint::Red), led)];
        j.leads = [Some((ids[0], 0)), Some((ids[0], 1))];
        (j, ids)
    }

    fn run(j: &Job, volts: f64, amps: f64) -> (Circuit, Netlist) {
        let mut n = netlist(j, &default(), volts, amps);
        let mut c = Circuit::new(n.nodes, std::mem::take(&mut n.parts), DT);
        (0..60).for_each(|_| c.step());
        (c, n)
    }

    fn press(j: &Job, ids: [u32; 4]) -> f64 {
        let (mut c, n) = run(j, 5.0, 0.5);
        assert!(c.current(n.index[&ids[3]]).abs() < 1e-6, "lit without pressing it");
        c.set_switch(n.index[&ids[1]], true);
        (0..60).for_each(|_| c.step());
        c.current(n.index[&ids[3]])
    }

    #[test]
    fn button_lights_the_led() {
        let (j, ids) = goal();
        let amps = press(&j, ids);
        assert!((0.012..0.015).contains(&amps), "{amps}");
    }

    #[test]
    fn every_joint_matters() {
        let (j, ids) = goal();
        for (id, leg) in [(ids[0], 0), (ids[0], 1), (ids[2], 0), (ids[2], 1), (ids[3], 0), (ids[3], 1)] {
            let mut j = j.clone();
            j.part_mut(id).unwrap().solder[leg] = 0.0;
            assert!(press(&j, ids).abs() < 1e-6, "part {id} leg {leg}");
            // a cold one works, badly
            j.part_mut(id).unwrap().solder[leg] = 0.4;
            let weak = press(&j, ids);
            assert!((0.004..0.0125).contains(&weak), "{weak}");
        }
        // both legs of a button contact are the same metal
        let mut j = j.clone();
        j.part_mut(ids[1]).unwrap().solder[1] = 0.0;
        assert!(press(&j, ids) > 0.01);
    }

    #[test]
    fn cut_and_missing_traces_break_it() {
        let (j, ids) = goal();
        for i in 0..4 {
            let mut j = j.clone();
            let t = &mut j.board.as_mut().unwrap().traces[i];
            t.burnt = vec![t.steps()[1]];
            assert!(press(&j, ids).abs() < 1e-6, "trace {i}");
        }
    }

    #[test]
    fn solder_bridges_short() {
        let (mut j, ids) = goal();
        // button legs 1 and 3 blobbed together would leave it on
        j.bridges.push(((20, 10), (28, 10)));
        let (c, n) = run(&j, 5.0, 0.5);
        assert!(c.current(n.index[&ids[3]]) > 0.012);
    }

    #[test]
    fn copper_has_resistance() {
        // one long thin trace across the supply, both leads on the same terminal
        let mut b = Board::new(180, 60);
        for h in [(6, 16), (6, 24), (170, 16)] {
            b.drill(h).unwrap();
        }
        let out = b.route(b.end(TOP, (6, 16)), b.end(TOP, (170, 16)), 0.25, TOP).unwrap();
        b.lay(out, 0.25);
        let back = b.route(b.end(TOP, (170, 16)), b.end(TOP, (6, 24)), 0.25, BOTTOM).unwrap();
        b.lay(back, 0.25);
        let mut j = Job { board: Some(b), ..default() };
        let mut t = Fitted::new(Kind::Terminal, vec![(6, 16), (6, 24)], 0);
        t.solder.fill(1.0);
        let id = j.put(t);
        j.leads = [Some((id, 0)), Some((id, 1))];
        let (c, n) = run(&j, 0.1, 5.0);
        // 208 mm of 0.25 mm trace is about 0.41 ohm
        let amps = c.current(SUPPLY);
        assert!((0.2..0.28).contains(&amps), "{amps}");
        let (r, ends) = &n.copper.runs[0];
        let v = c.node_voltages();
        assert!(((v[ends[0]] - v[ends[1]]).abs() / r.ohms - amps).abs() < 1e-3 && r.heat(5.0) > MELTS);
        // and with real current it cooks but nothing blows up in the math
        let (c, _) = run(&j, 60.0, 10.0);
        assert!(c.node_voltages().iter().all(|v| v.is_finite()) && c.stuck == 0);
    }

    #[test]
    fn slide_switch_picks_a_side() {
        for right in [false, true] {
            let mut b = Board::new(60, 60);
            let holes = [(20, 20), (24, 20), (28, 20)];
            holes.iter().for_each(|h| b.drill(*h).unwrap());
            let mut j = Job { board: Some(b), ..default() };
            let mut s = Fitted::new(Kind::Slide, holes.to_vec(), 0);
            (s.right, s.solder) = (right, vec![1.0; 3]);
            let id = j.put(s);
            let mut n = netlist(&j, &default(), 5.0, 0.5);
            let l = n.legs[&id].clone();
            // feed the middle, load both sides
            n.parts[0] = Part::Supply { pos: l[1], neg: 0, volts: 5.0, amps: 0.5 };
            n.parts.extend([l[0], l[2]].map(|a| Part::Resistor { a, b: 0, ohms: 1e3 }));
            let mut c = Circuit::new(n.nodes, n.parts, DT);
            (0..5).for_each(|_| c.step());
            let v = c.node_voltages();
            assert_eq!((v[l[0]] > 4.0, v[l[2]] > 4.0), (!right, right));
        }
    }

    #[test]
    fn empty_and_unplugged_boards_survive() {
        let (mut j, _) = goal();
        j.leads = [None, None];
        for j in [j, Job::default(), Job { board: Some(Board::new(40, 40)), ..default() }] {
            let (c, _) = run(&j, 60.0, 10.0);
            assert!(c.node_voltages().iter().all(|v| v.is_finite()));
            assert_eq!(c.stuck, 0);
        }
    }
}
