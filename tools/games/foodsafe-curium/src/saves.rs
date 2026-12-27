//! save files: one json per project, written on its own while you work

use crate::Mode;
use crate::bench::{Bin, Conveyor, Eye, Psu, Stock};
use crate::edit::{Grip, Hand, Puff, Toss};
use crate::job::{Desk, Job};
use crate::parts::Kind;
use crate::play::Bridge;
use crate::saw::{Piece, Saw};
use crate::slab::Pose;
use crate::tools::{Drill, Scrap, Snip, Spray, Tool};
use bevy::ecs::system::SystemParam;
use crate::laptop::{Doc, Laptop};
use bevy::prelude::*;
use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Serialize, Deserialize, Clone, PartialEq, Debug)]
pub struct Save {
    pub name: String,
    pub icon: Kind,
    #[serde(default)]
    pub job: Job,
    volts: f32,
    amps: f32,
    /// values last typed on the tray
    #[serde(default)]
    stock: Vec<Kind>,
    /// whats open on the laptop
    #[serde(default)]
    script: Option<(Option<String>, String)>,
    #[serde(default)]
    scope: crate::scope::Panel,
    #[serde(default)]
    probes: crate::scope::Tips,
}

impl Save {
    pub fn new(name: String, icon: Kind) -> Self {
        let psu = Psu::default();
        Self { name, icon, job: Job::default(), volts: psu.volts, amps: psu.amps, stock: vec![], script: None, scope: default(), probes: default() }
    }

    pub fn about(&self) -> String {
        let Some(b) = &self.job.board else { return "no board yet".into() };
        let n = self.job.parts.len();
        let size = format!("{:.0} x {:.0} mm", b.w as f32 * pcb::G, b.h as f32 * pcb::G);
        match n {
            0 => format!("{size}, empty"),
            1 => format!("{size}, 1 part"),
            _ => format!("{size}, {n} parts"),
        }
    }

    /// hand edited files shouldnt be able to crash the game
    fn check(mut self) -> Self {
        self.job = self.job.check();
        self.scope = self.scope.check();
        self.volts = self.volts.clamp(0.0, 60.0);
        self.amps = self.amps.clamp(0.0, 10.0);
        self
    }
}

pub fn folder() -> PathBuf {
    let var = |k: &str| std::env::var_os(k).map(PathBuf::from);
    if let Some(p) = var("CURIUM_SAVES") {
        return p;
    }
    let base = if cfg!(windows) {
        var("APPDATA")
    } else if cfg!(target_os = "macos") {
        var("HOME").map(|h| h.join("Library/Application Support"))
    } else {
        var("XDG_DATA_HOME").or_else(|| var("HOME").map(|h| h.join(".local/share")))
    };
    base.unwrap_or_default().join("foodsafe-curium").join("saves")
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
    out.sort_by_key(|s| std::cmp::Reverse(s.0));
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
pub struct Bench<'w> {
    desk: Res<'w, Desk>,
    hand: Res<'w, Hand>,
    psu: Res<'w, Psu>,
    stock: Res<'w, Stock>,
    laptop: Res<'w, Laptop>,
    scope: Res<'w, crate::scope::Bench>,
    current: ResMut<'w, Current>,
}

impl Bench<'_> {
    /// write the project if anything changed
    pub fn store(&mut self) {
        let (Some(path), Some(old)) = (&self.current.path, &self.current.on_disk) else { return };
        let mut job = self.desk.job.clone();
        // something lifted off the board still belongs where it was
        if let Grip::Part(h) = &self.hand.grip
            && let Some(f) = &h.from
        {
            job.put(f.clone());
        }
        let doc = self.laptop.doc();
        let new = Save { script: Some((doc.name, doc.text)), name: old.name.clone(), icon: old.icon, job, volts: self.psu.volts, amps: self.psu.amps, stock: self.stock.0.clone(), scope: self.scope.panel, probes: self.scope.tips };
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

/// clear the bench and put the pending save on it
pub fn load(
    mut pending: ResMut<Pending>,
    old: Query<Entity, Or<(With<Toss>, With<Scrap>, With<Puff>, With<Piece>)>>,
    mut hand: ResMut<Hand>,
    mut desk: ResMut<Desk>,
    mut pose: ResMut<Pose>,
    (mut tool, mut drill, mut spray, mut snip, mut saw): (ResMut<Tool>, ResMut<Drill>, ResMut<Spray>, ResMut<Snip>, ResMut<Saw>),
    (mut psu, mut laptop, mut scope): (ResMut<Psu>, ResMut<Laptop>, ResMut<crate::scope::Bench>),
    mut stock: ResMut<Stock>,
    mut mode: ResMut<Mode>,
    mut eye: ResMut<Eye>,
    mut belt: ResMut<Conveyor>,
    mut bridge: ResMut<Bridge>,
    mut bin: Single<&mut Bin>,
    mut c: Commands,
) {
    let Some(save) = pending.0.take() else { return };
    old.iter().for_each(|e| c.entity(e).despawn());
    if let Grip::Part(h) = &hand.grip {
        c.entity(h.e).despawn();
    }
    *hand = Hand::default();
    *desk = Desk::load(save.job.check());
    *pose = Pose::default();
    (*tool, *drill, *spray, *snip, *saw) = default();
    *mode = Mode::Edit;
    *bridge = Bridge::default();
    *laptop = Laptop::default();
    *scope = crate::scope::Bench::with(save.scope, save.probes);
    if let Some((name, text)) = save.script {
        laptop.put(Doc { name, text });
    }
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
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::job::Fitted;

    #[test]
    fn saves_round_trip() {
        let dir = std::env::temp_dir().join(format!("curium-test-{}", std::process::id()));
        let mut s = Save::new("blinky ⚡".into(), Kind::Display(2));
        let mut b = pcb::Board::new(60, 60);
        for h in [(10, 10), (26, 10)] {
            b.drill(h).unwrap();
        }
        let path = b.route(b.end(0, (10, 10)), b.end(0, (26, 10)), 0.25, 0).unwrap();
        b.lay(path, 0.25);
        s.job.board = Some(b);
        let mut r = Fitted::new(Kind::Resistor(4750.0), vec![(10, 10), (26, 10)], 0);
        (r.solder, r.cut) = (vec![1.1, 0.0], vec![true, false]);
        s.job.put(r);
        let p = new_path(&dir);
        write(&p, &s).unwrap();
        std::fs::write(dir.join("broken.json"), "{oops").unwrap();
        assert_ne!(new_path(&dir), p);
        assert_eq!(list(&dir), vec![(p, s)]);
        std::fs::remove_dir_all(dir).unwrap();
    }
}
