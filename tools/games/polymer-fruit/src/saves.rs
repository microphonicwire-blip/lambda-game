//! save files: one json per project, written on its own while you work

use crate::bench::{Bin, Conveyor, Eye, Lead, Psu, Stock, park_lead};
use crate::board::{HOLES, Hole, TOP};
use crate::edit::{Grip, Hand, Pick, Placed, Puff, Target, Toss};
use crate::models::Gadget;
use crate::sound::Sfx;
use crate::parts::{BuzzerState, DisplayState, Fuse, Kind, Kit, LedState, Morgue, OledState, PotState, RgbState, SlideState, dress, turn_quat};
use crate::play::Bridge;
use crate::wires::{self, Crimper, Route, Scrap, WireShape};
use crate::Mode;
use crate::c3::Flash;
use crate::laptop::{Doc, Esp, Laptop};
use bevy::ecs::system::SystemParam;
use bevy::prelude::*;
use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Serialize, Deserialize, Clone, PartialEq, Debug)]
pub struct Save {
    pub name: String,
    pub icon: Kind,
    #[serde(default)]
    parts: Vec<SavedPart>,
    /// red and black supply lead
    #[serde(default)]
    leads: [Option<u16>; 2],
    volts: f32,
    amps: f32,
    #[serde(default)]
    probes: [Option<u16>; 2],
    #[serde(default)]
    scope: crate::scope::Panel,
    /// values last typed on the tray
    #[serde(default)]
    stock: Vec<Kind>,
    /// whats open on the laptop
    #[serde(default)]
    script: Option<(Option<String>, String)>,
    /// same for the arduino
    #[serde(default)]
    sketch: Option<(Option<String>, String)>,
}

#[derive(Serialize, Deserialize, Clone, PartialEq, Debug)]
struct SavedPart {
    kind: Kind,
    holes: Vec<u16>,
    #[serde(default)]
    rot: u8,
    #[serde(default)]
    span: i32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    wire: Option<(Route, u8)>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pot: Option<f32>,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    right: bool,
    /// dead leds, one per segment on displays
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    burnt: Vec<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    esp: Option<SavedEsp>,
}

#[derive(Serialize, Deserialize, Clone, PartialEq, Debug)]
struct SavedEsp {
    #[serde(with = "flash")]
    flash: Arc<Flash>,
    dead: Vec<bool>,
    usb: Option<usize>,
    /// name of whats running on an arduino
    #[serde(default, skip_serializing_if = "String::is_empty")]
    sketch: String,
}

/// base64 per sector, without the empty end
mod flash {
    use super::*;
    use base64::Engine;
    use base64::engine::general_purpose::STANDARD as B64;

    pub fn serialize<S: serde::Serializer>(f: &Arc<Flash>, s: S) -> Result<S::Ok, S::Error> {
        s.collect_map(f.iter().map(|(k, v)| {
            let end = v.iter().rposition(|b| *b != 0xff).map_or(0, |i| i + 1);
            (k, B64.encode(&v[..end]))
        }))
    }

    pub fn deserialize<'d, D: serde::Deserializer<'d>>(d: D) -> Result<Arc<Flash>, D::Error> {
        let m = std::collections::BTreeMap::<u32, String>::deserialize(d)?;
        let sector = |s: String| {
            let mut v = B64.decode(s).unwrap_or_default();
            v.resize(4096, 0xff);
            v
        };
        Ok(Arc::new(m.into_iter().map(|(k, s)| (k, sector(s))).collect()))
    }
}

impl Save {
    pub fn new(name: String, icon: Kind) -> Self {
        let psu = Psu::default();
        Self { name, icon, parts: vec![], leads: [None; 2], volts: psu.volts, amps: psu.amps, probes: [None; 2], scope: default(), stock: vec![], script: None, sketch: None }
    }

    pub fn about(&self) -> String {
        let n = self.parts.len();
        match n {
            0 => "empty board".into(),
            1 => "1 part".into(),
            _ => format!("{n} parts"),
        }
    }

    /// hand edited files shouldnt be able to crash the game
    fn check(mut self) -> Self {
        self.parts.retain(|p| {
            let legs = if matches!(p.kind, Kind::Wire(_)) { 2 } else { p.kind.pins(p.span).len() };
            p.holes.len() == legs && p.holes.iter().all(|h| *h < HOLES)
        });
        for l in self.leads.iter_mut().chain(&mut self.probes) {
            *l = l.filter(|h| *h < HOLES);
        }
        self.scope = self.scope.check();
        self.volts = self.volts.clamp(0.0, 60.0);
        self.amps = self.amps.clamp(0.0, 10.0);
        self
    }
}

pub fn folder() -> PathBuf {
    let var = |k: &str| std::env::var_os(k).map(PathBuf::from);
    if let Some(p) = var("POLYMER_SAVES") {
        return p;
    }
    let base = if cfg!(windows) {
        var("APPDATA")
    } else if cfg!(target_os = "macos") {
        var("HOME").map(|h| h.join("Library/Application Support"))
    } else {
        var("XDG_DATA_HOME").or_else(|| var("HOME").map(|h| h.join(".local/share")))
    };
    base.unwrap_or_default().join("polymer-fruit").join("saves")
}

/// every readable save, last played first
pub fn list(dir: &Path) -> Vec<(PathBuf, Save)> {
    let Ok(files) = std::fs::read_dir(dir) else { return vec![] };
    let mut out: Vec<(SystemTime, PathBuf, Save)> = files
        .flatten()
        .map(|f| f.path())
        .filter(|p| p.extension().is_some_and(|e| e == "json"))
        .filter_map(|p| match read(&p) {
            Ok(s) => Some((p.metadata().and_then(|m| m.modified()).unwrap_or(UNIX_EPOCH), p, s)),
            Err(e) => {
                warn!("skipping save {}: {e}", p.display());
                None
            }
        })
        .collect();
    out.sort_by(|a, b| b.0.cmp(&a.0));
    out.into_iter().map(|(_, p, s)| (p, s)).collect()
}

fn read(p: &Path) -> std::io::Result<Save> {
    Ok(serde_json::from_slice::<Save>(&std::fs::read(p)?)?.check())
}

/// write next to it then swap, so a crash cant leave half a file
pub fn write(p: &Path, s: &Save) -> std::io::Result<()> {
    if let Some(d) = p.parent() {
        std::fs::create_dir_all(d)?;
    }
    let tmp = p.with_extension("tmp");
    std::fs::write(&tmp, serde_json::to_vec_pretty(s)?)?;
    std::fs::rename(tmp, p)
}

/// change a save without moving it up the list
pub fn touch_up(p: &Path, s: &Save) -> std::io::Result<()> {
    let when = p.metadata()?.modified()?;
    write(p, s)?;
    std::fs::File::options().append(true).open(p)?.set_modified(when)
}

/// goes into a folder next to the others, in case that was a mistake
pub fn remove(p: &Path) -> std::io::Result<()> {
    let bin = p.with_file_name("deleted");
    std::fs::create_dir_all(&bin)?;
    std::fs::rename(p, bin.join(p.file_name().unwrap_or_default()))
}

pub fn new_path(dir: &Path) -> PathBuf {
    let ms = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_millis());
    (ms..).map(|n| dir.join(format!("{n}.json"))).find(|p| !p.exists()).unwrap()
}

/// the open project
#[derive(Resource, Default)]
pub struct Current {
    pub path: Option<PathBuf>,
    /// what the file holds right now
    pub on_disk: Option<Save>,
    pub wait: f32,
}

/// set this and the bench gets rebuilt from it
#[derive(Resource, Default)]
pub struct Pending(pub Option<Save>);

#[derive(SystemParam)]
pub struct Bench<'w, 's> {
    placed: Query<'w, 's, (Entity, &'static Placed)>,
    shapes: Query<'w, 's, &'static WireShape>,
    pots: Query<'w, 's, &'static PotState>,
    slides: Query<'w, 's, &'static SlideState>,
    morgue: Morgue<'w, 's>,
    esps: Query<'w, 's, &'static Esp>,
    laptop: Res<'w, Laptop>,
    leads: Query<'w, 's, &'static Lead>,
    probes: Query<'w, 's, &'static crate::scope::Probe>,
    scope: Res<'w, crate::scope::Bench>,
    hand: Res<'w, Hand>,
    psu: Res<'w, Psu>,
    stock: Res<'w, Stock>,
    current: ResMut<'w, Current>,
}

impl Bench<'_, '_> {
    fn part(&self, e: Entity, p: &Placed, shape: Option<&WireShape>) -> SavedPart {
        let burnt = self.morgue.list(e);
        SavedPart {
            kind: p.kind,
            holes: p.holes.iter().map(|h| h.0).collect(),
            rot: p.rot,
            span: p.span,
            wire: shape.map(|s| (s.route, s.layer)),
            pot: self.pots.get(e).ok().map(|p| p.pos),
            right: self.slides.get(e).is_ok_and(|s| s.right),
            burnt: if burnt.contains(&true) { burnt } else { vec![] },
            esp: self.esps.get(e).ok().map(|b| SavedEsp { flash: b.flash.clone(), dead: b.dead.clone(), usb: b.usb, sketch: b.sketch.clone() }),
        }
    }

    /// write the project if anything changed
    pub fn store(&mut self) {
        let (Some(path), Some(old)) = (&self.current.path, &self.current.on_disk) else { return };
        let mut parts: Vec<SavedPart> =
            self.placed.iter().map(|(e, p)| self.part(e, p, self.shapes.get(e).ok())).collect();
        let mut leads = [None; 2];
        for l in &self.leads {
            leads[l.idx] = l.hole.map(|h| h.0);
        }
        // something lifted off the board still belongs where it was
        match &self.hand.grip {
            Grip::Part(h) => {
                if let Some((p, shape)) = &h.from {
                    parts.push(self.part(h.e, p, shape.as_ref()));
                }
            }
            Grip::Lead { idx, from } => leads[*idx] = from.map(|h| h.0),
            _ => {}
        }
        // stable order so an untouched board compares equal
        parts.sort_by(|a, b| a.holes.cmp(&b.holes));
        let [script, sketch] = self.laptop.docs();
        let new = Save {
            name: old.name.clone(),
            icon: old.icon,
            parts,
            leads,
            volts: self.psu.volts,
            amps: self.psu.amps,
            probes: [0, 1].map(|i| self.probes.iter().find(|p| p.idx == i).and_then(|p| p.hole).map(|h| h.0)),
            scope: self.scope.panel,
            stock: self.stock.0.clone(),
            script: Some((script.name, script.text)),
            sketch: Some((sketch.name, sketch.text)),
        };
        if new == *old {
            return;
        }
        match write(path, &new) {
            Ok(()) => self.current.on_disk = Some(new),
            Err(e) => error!("couldnt save: {e}"),
        }
    }
}

pub fn autosave(time: Res<Time>, mut bench: Bench) {
    bench.current.wait += time.delta_secs();
    if bench.current.wait > 1.0 {
        bench.current.wait = 0.0;
        bench.store();
    }
}

pub fn save_on_exit(mut exit: MessageReader<AppExit>, mut bench: Bench) {
    if exit.read().next().is_some() {
        bench.store();
    }
}

/// clear the bench and build the pending save on it
pub fn load(
    mut pending: ResMut<Pending>,
    old: Query<Entity, Or<(With<Placed>, With<Toss>, With<Scrap>, With<Puff>)>>,
    mut leads: Query<&mut Lead>,
    mut hand: ResMut<Hand>,
    mut crimper: ResMut<Crimper>,
    mut psu: ResMut<Psu>,
    mut stock: ResMut<Stock>,
    mut mode: ResMut<Mode>,
    mut eye: ResMut<Eye>,
    mut belt: ResMut<Conveyor>,
    mut bridge: ResMut<Bridge>,
    mut bin: Single<&mut Bin>,
    (mut laptop, mut scope, mut probes): (ResMut<Laptop>, ResMut<crate::scope::Bench>, Query<&mut crate::scope::Probe>),
    mut past: ResMut<History>,
    mut c: Commands,
    mut kit: Kit,
) {
    let Some(save) = pending.0.take() else { return };
    old.iter().for_each(|e| c.entity(e).despawn());
    if let Grip::Part(crate::edit::Held { e, .. }) | Grip::Wire { e, .. } = hand.grip {
        c.entity(e).despawn();
    }
    *laptop = Laptop::default();
    if let Some((name, text)) = save.script {
        laptop.put(Doc { name, text }, false);
    }
    if let Some((name, text)) = save.sketch {
        laptop.put(Doc { name, text }, true);
    }
    *scope = crate::scope::Bench::with(save.scope);
    for mut p in &mut probes {
        let hole = save.probes[p.idx].map(Hole);
        crate::scope::put(&mut p, hole);
    }
    *hand = Hand::default();
    *past = History::default();
    *crimper = Crimper::default();
    *mode = Mode::Edit;
    *bridge = Bridge::default();
    *belt = Conveyor::default();
    *psu = Psu { volts: save.volts, amps: save.amps, ..default() };
    bin.bump = 0.0;
    eye.fly_in();
    // tray values by type, so saves survive the tray getting new parts
    *stock = Stock::default();
    for k in &mut stock.0 {
        let same = |s: &&Kind| k.typed_hint().is_some() && k.same(**s);
        if let Some(s) = save.stock.iter().find(same) {
            *k = *s;
        }
    }
    for mut l in &mut leads {
        let hole = save.leads[l.idx].map(Hole);
        park_lead(&mut l, hole);
    }

    for p in save.parts {
        spawn_part(&mut c, &mut kit, p);
    }
}

fn spawn_part(c: &mut Commands, kit: &mut Kit, p: SavedPart) {
    let holes: Vec<Hole> = p.holes.iter().map(|h| Hole(*h)).collect();
    let placed = Placed { kind: p.kind, holes: holes.clone(), rot: p.rot, span: p.span };
    if let Kind::Wire(color) = p.kind {
        let (route, layer) = p.wire.unwrap_or((Route::XFirst, 0));
        let (a, b) = (holes[0].pos(), holes[1].pos());
        let shape = WireShape { a, b, route, layer, strip_a: 1.0, strip_b: 1.0, ..WireShape::new(color) };
        let e = wires::spawn(c, kit, shape);
        c.entity(e).insert(placed);
        return;
    }
    let mid = holes.iter().map(|h| h.pos()).sum::<Vec2>() / holes.len() as f32;
    let (pc, ph) = p.kind.bounds(p.span);
    let e = c
        .spawn((
            placed,
            Target::Part,
            Pick { c: pc, h: ph },
            Transform::from_xyz(mid.x, TOP, mid.y).with_rotation(turn_quat(p.rot)),
            Visibility::default(),
        ))
        .id();
    dress(c, kit, e, p.kind, p.span);
    let mut e = c.entity(e);
    if let Some(pos) = p.pot {
        e.entry::<PotState>().and_modify(move |mut s| s.pos = pos.clamp(0.0, 1.0));
    }
    if p.right {
        e.entry::<SlideState>().and_modify(|mut s| s.right = true);
    }
    if let Some(s) = p.esp {
        e.entry::<Esp>().and_modify(move |mut b| (b.flash, b.dead, b.usb, b.sketch) = (s.flash, s.dead, s.usb, s.sketch));
    }
    if p.burnt.contains(&true) {
        e.entry::<LedState>().and_modify(|mut s| s.burnt = true);
        e.entry::<BuzzerState>().and_modify(|mut s| s.burnt = true);
        e.entry::<OledState>().and_modify(|mut s| s.dead = true);
        e.entry::<Fuse>().and_modify(|mut s| s.burnt = true);
        e.entry::<Gadget>().and_modify(|mut s| s.dead = true);
        if let Ok(three) = p.burnt.clone().try_into() {
            e.entry::<RgbState>().and_modify(move |mut s| s.burnt = three);
        }
        e.entry::<DisplayState>().and_modify(move |mut s| {
            if s.burnt.len() == p.burnt.len() {
                s.burnt = p.burnt;
            }
        });
    }
}

/// whats on the board and where the leads go
type Board = (Vec<SavedPart>, [Option<u16>; 2]);

#[derive(Resource, Default)]
pub struct History {
    past: Vec<Board>,
    future: Vec<Board>,
    now: Option<Board>,
    moved: bool,
}

/// same part in the same place, no matter what its been through
fn same(a: &SavedPart, b: &SavedPart) -> bool {
    let wire = |p: &SavedPart| p.wire.map(|w| w.0);
    (a.kind, &a.holes, a.rot, a.span, wire(a)) == (b.kind, &b.holes, b.rot, b.span, wire(b))
}

fn same_board(a: &Board, b: &Board) -> bool {
    a.1 == b.1 && a.0.len() == b.0.len() && a.0.iter().zip(&b.0).all(|(a, b)| same(a, b))
}

/// ctrl z and ctrl y
pub fn history(
    keys: Res<ButtonInput<KeyCode>>,
    mode: Res<Mode>,
    changed: Query<(), Changed<Placed>>,
    mut gone: RemovedComponents<Placed>,
    mut set: ParamSet<(Bench, Query<&mut Lead>)>,
    mut h: ResMut<History>,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
) {
    let h = &mut *h;
    h.moved |= gone.read().count() > 0 || !changed.is_empty();
    let bench = set.p0();
    if *mode != Mode::Edit || !matches!(bench.hand.grip, Grip::Empty) || bench.hand.dial.is_some() {
        return;
    }
    let mut leads = [None; 2];
    for l in &bench.leads {
        leads[l.idx] = l.hole.map(|h| h.0);
    }
    // only looked at when something was put down or taken away
    if h.moved || h.now.as_ref().is_none_or(|n| n.1 != leads) {
        h.moved = false;
        let mut parts: Vec<SavedPart> = bench.placed.iter().map(|(e, p)| bench.part(e, p, bench.shapes.get(e).ok())).collect();
        parts.sort_by(|a, b| a.holes.cmp(&b.holes));
        let new = (parts, leads);
        match &mut h.now {
            Some(now) if same_board(now, &new) => *now = new,
            now => {
                if let Some(old) = now.replace(new) {
                    h.past.push(old);
                    h.future.clear();
                    if h.past.len() > 200 {
                        h.past.remove(0);
                    }
                }
            }
        }
    }

    use KeyCode as K;
    if !keys.any_pressed([K::ControlLeft, K::ControlRight, K::SuperLeft, K::SuperRight]) {
        return;
    }
    let shift = keys.any_pressed([K::ShiftLeft, K::ShiftRight]);
    let redo = keys.just_pressed(K::KeyY) || shift && keys.just_pressed(K::KeyZ);
    if !redo && !keys.just_pressed(K::KeyZ) {
        return;
    }
    let (from, to) = if redo { (&mut h.future, &mut h.past) } else { (&mut h.past, &mut h.future) };
    let Some(goal) = from.pop() else {
        sfx.write(Sfx::Nope);
        return;
    };
    to.extend(h.now.replace(goal.clone()));
    // only touch what is different
    let mut missing = goal.0;
    let mut cables = vec![];
    for (e, p) in &bench.placed {
        let now = bench.part(e, p, bench.shapes.get(e).ok());
        match missing.iter().position(|m| same(m, &now)) {
            Some(i) => {
                missing.remove(i);
                cables.extend(now.esp.and_then(|b| b.usb));
            }
            None => c.entity(e).despawn(),
        }
    }
    for mut p in missing {
        if let Some(b) = &mut p.esp {
            b.usb = b.usb.filter(|u| !cables.contains(u));
        }
        spawn_part(&mut c, &mut kit, p);
    }
    for mut l in &mut set.p1() {
        let hole = goal.1[l.idx].map(Hole);
        park_lead(&mut l, hole);
    }
    sfx.write(Sfx::Back);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn saves_round_trip() {
        let dir = std::env::temp_dir().join(format!("polymer-test-{}", std::process::id()));
        let mut s = Save::new("blinky ⚡".into(), Kind::Display(2));
        s.parts.push(SavedPart {
            kind: Kind::Resistor(4750.0),
            holes: vec![12, 52],
            rot: 0,
            span: 4,
            wire: None,
            pot: None,
            right: false,
            burnt: vec![],
            esp: Some(SavedEsp { flash: Arc::new(Flash::from([(700, vec![7; 4096]), (3, vec![0xff; 4096])])), dead: vec![false; 13], usb: Some(1), sketch: String::new() }),
        });
        s.leads = [Some(630), None];
        let p = new_path(&dir);
        write(&p, &s).unwrap();
        std::fs::write(dir.join("broken.json"), "{oops").unwrap();
        assert_ne!(new_path(&dir), p);
        assert_eq!(list(&dir), vec![(p, s)]);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn bad_holes_get_dropped() {
        let mut s = Save::new("x".into(), Kind::Button);
        let part = |holes| SavedPart { kind: Kind::Led(crate::parts::Tint::Red), holes, rot: 0, span: 4, wire: None, pot: None, right: false, burnt: vec![], esp: None };
        s.parts = vec![part(vec![1, 9999]), part(vec![1]), part(vec![1, 11])];
        s.leads = [Some(5000), Some(3)];
        let s = s.check();
        assert_eq!((s.parts.len(), s.leads), (1, [None, Some(3)]));
    }
}
