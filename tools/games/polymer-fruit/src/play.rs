//! turns the board into a circuit and runs it while in play mode

use crate::Mode;
use crate::bench::{Lead, Psu};
use crate::c3::{Board, LEG_GND, Wiring, wire_up};
use crate::laptop::Esp;
use crate::models::Gadget;
use crate::{gadgets, nano, oled};
use crate::board::{Hole, NETS};
use crate::edit::{Hover, Placed, Ptr, Target, puff};
use crate::hand::Room;
use crate::parts::{
    BUTTON_CAP_Y, BuzzerState, OLED_Z, oled_picture, ButtonState, DisplayState, Kind, Kit, LedState, Morgue, OledState, Tint, PotState, SEG_OFF, SEGS, SLIDE_X, SlideState,
};
use crate::sound::Sfx;
use bevy::platform::collections::HashMap;
use bevy::prelude::*;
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
    node: Vec<usize>,
    supply: (usize, usize),
    /// step in SPEEDS away from realtime
    pace: i32,
}

/// slow motion, `.` and `,` go through these
const SPEEDS: [f64; 8] = [1e-4, 1e-3, 1e-2, 0.1, 0.25, 0.5, 1.0, 2.0];
const REAL: i32 = 6;

const SUPPLY: usize = 0;

// both die somewhere past double what the datasheet allows
const NPN: Bjt = Bjt { is: 6.7e-15, bf: 200.0, br: 0.74, pnp: false, p_max: 1.5 };
const PNP: Bjt = Bjt { is: 1.4e-15, bf: 180.0, br: 4.0, pnp: true, p_max: 1.5 };
const FET: Mos = Mos { vt: 1.7, k: 0.17, bv: 60.0, p_max: 1.2 };

impl Bridge {
    pub fn volts(&self, h: Hole) -> Option<f64> {
        self.snap.volts.get(*self.node.get(h.net())?).copied()
    }

    pub fn node_of(&self, h: Hole) -> Option<usize> {
        self.runner.as_ref()?;
        self.node.get(h.net()).copied()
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

    pub fn speed(&self) -> f64 {
        SPEEDS[(REAL + self.pace) as usize]
    }

    /// whats shown next to the sim rate, nothing in realtime
    pub fn pace(&self) -> String {
        match self.speed() {
            _ if self.pace == 0 || !self.running() => String::new(),
            s if s > 1.0 => format!("{s:.0}x speed   "),
            s => format!("1/{:.0} speed   ", 1.0 / s),
        }
    }

    /// true if it changed
    pub fn step_speed(&mut self, by: i32) -> bool {
        let new = (self.pace + by).clamp(-REAL, SPEEDS.len() as i32 - 1 - REAL);
        let moved = new != self.pace;
        self.pace = new;
        self.send(Cmd::Speed(self.speed()));
        moved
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

pub struct Item {
    pub e: Entity,
    pub kind: Kind,
    pub nets: Vec<usize>,
    pub pot: f64,
    /// slide switch is to the right
    pub right: bool,
    /// photoresistor
    pub ohms: f64,
    pub gauge: gadgets::Link,
}

pub struct Netlist {
    pub parts: Vec<Part>,
    /// first circuit part of each component, displays and slide switches use several
    pub index: HashMap<Entity, usize>,
    /// breadboard strip to circuit node
    pub node: Vec<usize>,
    pub nodes: usize,
    pub supply: (usize, usize),
    pub esps: Vec<(Entity, Wiring)>,
    pub nanos: Vec<(Entity, nano::Wiring)>,
    pub oleds: Vec<(Entity, oled::Wiring)>,
    pub brains: Vec<Box<dyn Brain>>,
}

/// merge everything joined by copper, then number whats left. node 0 is the black lead
pub fn netlist(items: &[Item], red: Option<usize>, black: Option<usize>, volts: f64, amps: f64) -> Netlist {
    // two spare nets for leads that arent plugged in
    let mut up: Vec<usize> = (0..NETS + 2).collect();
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
    for it in items {
        match it.kind {
            Kind::Wire(_) => join(&mut up, it.nets[0], it.nets[1]),
            Kind::Button => {
                join(&mut up, it.nets[0], it.nets[1]);
                join(&mut up, it.nets[2], it.nets[3]);
            }
            Kind::Display(1) => join(&mut up, it.nets[2], it.nets[7]),
            Kind::Nano => {
                for [a, b] in [nano::GNDS, nano::RSTS] {
                    join(&mut up, it.nets[a], it.nets[b]);
                }
            }
            _ => {}
        }
    }
    let mut ids: HashMap<usize, usize> = default();
    // without the black lead, measure from a boards ground
    let esp_gnd = items.iter().find_map(|i| match i.kind {
        Kind::Esp32 => Some(i.nets[LEG_GND]),
        Kind::Nano => Some(i.nets[nano::GNDS[0]]),
        _ => None,
    });
    let gnd = root(&mut up, black.or(esp_gnd).unwrap_or(NETS));
    ids.insert(gnd, 0);
    let node: Vec<usize> = (0..NETS + 2)
        .map(|i| {
            let r = root(&mut up, i);
            let next = ids.len();
            *ids.entry(r).or_insert(next)
        })
        .collect();

    let supply = (node[red.unwrap_or(NETS + 1)], node[black.unwrap_or(NETS)]);
    let mut parts = vec![Part::Supply { pos: supply.0, neg: supply.1, volts, amps }];
    // how many things touch each node
    let mut touch = vec![0; ids.len()];
    items.iter().filter(|i| !matches!(i.kind, Kind::Wire(_))).flat_map(|i| &i.nets).for_each(|n| touch[node[*n]] += 1);
    red.iter().chain(&black).for_each(|n| touch[node[*n]] += 1);
    let (mut esps, mut nanos, mut oleds, mut brains) = (vec![], vec![], vec![], vec![]);
    let mut index = HashMap::default();
    for it in items {
        let n: Vec<usize> = it.nets.iter().map(|&n| node[n]).collect();
        if !matches!(it.kind, Kind::Wire(_)) {
            index.insert(it.e, parts.len());
        }
        let part = match it.kind {
            Kind::Wire(_) => continue,
            Kind::Esp32 => {
                esps.push((it.e, wire_up(&mut parts, &n, |i| touch[n[i]] > 1)));
                continue;
            }
            Kind::Nano => {
                nanos.push((it.e, nano::wire_up(&mut parts, &n, |i| touch[n[i]] > 1)));
                continue;
            }
            Kind::Oled => {
                oleds.push((it.e, oled::wire_up(&mut parts, &n)));
                continue;
            }
            Kind::Sonar | Kind::Servo | Kind::Motor | Kind::Passive | Kind::Fuse(_) | Kind::Guard(..) | Kind::Timer | Kind::Logic(_) => {
                brains.push(gadgets::wire_up(it.kind, &mut parts, &n, it.gauge.clone()));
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
            Kind::Photo => Part::Resistor { a: n[0], b: n[1], ohms: it.ohms },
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
            Kind::Pot(ohms) => Part::Pot { a: n[0], w: n[1], b: n[2], ohms, pos: it.pot },
            Kind::Ceramic(farads) => Part::Capacitor { a: n[0], b: n[1], farads, esr: 0.02 },
            Kind::Electro(farads) => Part::Capacitor { a: n[0], b: n[1], farads, esr: 0.4 },
        };
        parts.push(part);
    }
    Netlist { parts, index, nodes: ids.len(), node, supply, esps, nanos, oleds, brains }
}

pub fn start_stop(
    mode: Res<Mode>,
    mut bridge: ResMut<Bridge>,
    placed: Query<(Entity, &Placed, Option<&PotState>, Option<&SlideState>)>,
    leads: Query<&Lead>,
    mut buttons: Query<&mut ButtonState>,
    mut esps: Query<&mut Esp>,
    mut state: ParamSet<(Morgue, Query<&mut LedState>, Query<&mut OledState>, Query<&mut Gadget>)>,
    room: Res<Room>,
    scope: Res<crate::scope::Bench>,
    mut psu: ResMut<Psu>,
) {
    if !mode.is_changed() {
        return;
    }
    *bridge = Bridge::default();
    psu.live = None;
    if *mode == Mode::Edit {
        for mut l in &mut state.p1() {
            l.level = 0.0;
        }
        for mut b in &mut buttons {
            b.down = false;
        }
        for mut o in &mut state.p2() {
            o.link = default();
        }
        return;
    }
    let mut items: Vec<Item> = placed
        .iter()
        .map(|(e, p, pot, slide)| Item {
            e,
            kind: p.kind,
            nets: p.holes.iter().map(|h| h.net()).collect(),
            pot: pot.map_or(0.5, |p| p.pos as f64),
            right: slide.is_some_and(|s| s.right),
            ohms: room.ohms(e),
            gauge: default(),
        })
        .collect();
    let mut gadgets = state.p3();
    for it in &mut items {
        if let Ok(mut g) = gadgets.get_mut(it.e) {
            let old = g.link.lock().unwrap().clone();
            *it.gauge.lock().unwrap() = gadgets::Gauge { dist: old.dist, angle: g.angle, dead: g.dead, ..default() };
            g.link = it.gauge.clone();
        }
    }
    let lead = |i: usize| leads.iter().find(|l| l.idx == i).and_then(|l| l.hole).map(Hole::net);
    let mut n = netlist(&items, lead(0), lead(1), psu.volts as f64, psu.amps as f64);
    n.brains.push(Box::new(crate::scope::Scope::new(scope.link.clone(), &mut n.parts)));
    let mut circuit = Circuit::new(n.nodes, n.parts, DT);
    let morgue = state.p0();
    for it in &items {
        for (k, _) in morgue.list(it.e).iter().enumerate().filter(|b| *b.1) {
            if let Some(&i) = n.index.get(&it.e) {
                circuit.set_burnt(i + k);
            }
        }
    }
    let mut brains = n.brains;
    for (e, w) in n.esps {
        if let Ok(mut b) = esps.get_mut(e) {
            let link = b.plug_in();
            brains.push(Box::new(Board::new(w, &b.flash, link)));
        }
    }
    for (e, w) in n.nanos {
        if let Ok(mut b) = esps.get_mut(e) {
            let link = b.plug_in();
            brains.push(Box::new(nano::Board::new(w, &b.flash, link)));
        }
    }
    let mut oleds = state.p2();
    for (e, w) in n.oleds {
        if let Ok(mut o) = oleds.get_mut(e) {
            o.link = default();
            o.link.lock().unwrap().dead = o.dead;
            brains.push(Box::new(oled::Oled::new(w, o.link.clone())));
        }
    }
    *bridge = Bridge {
        runner: Some(Runner::start(circuit, brains)),
        snap: default(),
        parts: n.index,
        node: n.node,
        supply: n.supply,
        pace: 0,
    };
}

/// `,` slows time down, `.` speeds it up
pub fn pace(keys: Res<ButtonInput<KeyCode>>, mut bridge: ResMut<Bridge>, mut sfx: MessageWriter<Sfx>) {
    let by = keys.just_pressed(KeyCode::Period) as i32 - keys.just_pressed(KeyCode::Comma) as i32;
    if by != 0 && bridge.running() {
        sfx.write(if bridge.step_speed(by) { Sfx::Detent } else { Sfx::Nope });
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
    (sounds, set): (Res<crate::sound::Sounds>, Res<crate::settings::Settings>),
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
                // slow motion sounds like it too
                (l.hz * bridge.speed() as f32, l.loud * set.gain())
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
        let loud = (amps / 0.025).clamp(0.1, 1.3) * set.gain();
        if let Some(mut s) = b.tone.and_then(|t| sinks.get_mut(t).ok()).filter(|_| set.is_changed()) {
            s.set_volume(bevy::audio::Volume::Linear(loud));
        }
        if on && b.tone.is_none() {
            // child of the buzzer so it cant outlive it
            b.tone = Some(c.spawn((sounds.buzz(loud), ChildOf(e))).id());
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
mod tests {
    use super::*;
    use crate::parts::Tint;

    fn item(id: u32, kind: Kind, holes: &[&str]) -> Item {
        let nets = holes.iter().map(|h| Hole::parse(h).unwrap().net()).collect();
        Item { e: Entity::from_raw_u32(id).unwrap(), kind, nets, pot: 0.5, right: false, ohms: 1e3, gauge: default() }
    }

    fn net(h: &str) -> Option<usize> {
        Some(Hole::parse(h).unwrap().net())
    }

    /// 5v into leg 1, leg 3 through 220 ohm into the led, led to ground
    #[test]
    fn the_goal_circuit() {
        let items = [
            item(1, Kind::Button, &["f10", "e10", "f12", "e12"]),
            item(2, Kind::Resistor(220.0), &["h12", "h16"]),
            item(3, Kind::Led(Tint::Red), &["i16", "i17"]),
            item(4, Kind::Wire(Tint::Red), &["top+3", "j10"]),
            item(5, Kind::Wire(Tint::Black), &["top-15", "j17"]),
        ];
        let n = netlist(&items, net("top+1"), net("top-1"), 5.0, 0.5);
        let mut c = Circuit::new(n.nodes, n.parts, DT);
        let (button, led) = (n.index[&items[0].e], n.index[&items[2].e]);
        (0..50).for_each(|_| c.step());
        assert!(c.current(led).abs() < 1e-6);
        c.set_switch(button, true);
        (0..50).for_each(|_| c.step());
        assert!((0.012..0.015).contains(&c.current(led)), "{}", c.current(led));
    }

    /// 5v on b and c through one resistor each shows a 1
    #[test]
    fn display_shows_a_one() {
        for (digits, legs, com) in [(1, vec!["b10", "b11", "b12", "b13", "b14", "g14", "g13", "g12", "g11", "g10"], "j12"),
            // 4 digits, only digit 1 is grounded
            (4, vec!["b11", "b12", "b10", "b13", "b9", "b8", "g14", "g13", "g12", "g11", "g10", "g9"], "j9")] {
            let items = [
                item(1, Kind::Display(digits), &legs),
                item(2, Kind::Resistor(220.0), &["top+5", "j14"]),
                item(3, Kind::Resistor(220.0), &["bot+9", "a13"]),
                item(4, Kind::Wire(Tint::Black), &["top-9", com]),
                item(5, Kind::Wire(Tint::Red), &["top+1", "bot+1"]),
            ];
            let n = netlist(&items, net("top+1"), net("top-1"), 5.0, 0.5);
            let first = n.index[&items[0].e];
            let mut c = Circuit::new(n.nodes, n.parts, DT);
            (0..50).for_each(|_| c.step());
            let lit: Vec<bool> = (0..8 * digits as usize).map(|k| c.current(first + k) > 0.005).collect();
            assert_eq!(lit[..8], [false, true, true, false, false, false, false, false]);
            assert!(!lit[8..].contains(&true));
        }
    }

    #[test]
    fn slide_switch_picks_a_side() {
        for right in [false, true] {
            let mut items = [
                item(1, Kind::Slide, &["a10", "a11", "a12"]),
                item(2, Kind::Resistor(220.0), &["b10", "b20"]),
                item(3, Kind::Resistor(220.0), &["b12", "b22"]),
            ];
            items[0].right = right;
            let n = netlist(&items, net("a11"), net("a30"), 5.0, 0.5);
            let (l, r) = (n.node[net("b20").unwrap()], n.node[net("b22").unwrap()]);
            let mut c = Circuit::new(n.nodes, n.parts, DT);
            (0..5).for_each(|_| c.step());
            let v = c.node_voltages();
            assert_eq!((v[l] > 4.0, v[r] > 4.0), (!right, right));
        }
    }

    #[test]
    fn shorted_and_unplugged_supplies_survive() {
        let short = [item(1, Kind::Wire(Tint::Red), &["top+3", "top-3"])];
        for (r, b) in [(net("top+1"), net("top-1")), (None, None), (net("a1"), None)] {
            let n = netlist(&short, r, b, 60.0, 10.0);
            let mut c = Circuit::new(n.nodes, n.parts, DT);
            (0..50).for_each(|_| c.step());
            assert!(c.node_voltages().iter().all(|v| v.is_finite()));
            assert_eq!(c.stuck, 0);
        }
    }
}
