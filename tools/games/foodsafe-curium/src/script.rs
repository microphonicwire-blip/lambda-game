//! drives the app from a text file with fake mouse input, for tests and screenshots.
//! run with `foodsafe-curium --script file`

use crate::Screen;
use crate::bench::{Bin, Conveyor, Eye, Lead, Psu, PsuKnob, Slot, Stock, View, center_slot, port};
use crate::edit::{Hand, Hover, Placed, Ptr, Target};
use crate::job::{Desk, local};
use crate::menu::{Row, Tile};
use crate::parts::{Kind, THICK};
use crate::play::Bridge;
use crate::slab::Slab;
use bevy::light::GeneratedEnvironmentMapLight;
use bevy::prelude::*;
use bevy::render::view::screenshot::{Screenshot, save_to_disk};
use bevy::time::TimeUpdateStrategy;
use std::time::Duration;

#[derive(Resource)]
pub struct Script {
    lines: Vec<String>,
    at: usize,
    wait: u32,
    key: Option<KeyCode>,
    /// draws nothing between screenshots, software rendering is slow
    blind: bool,
    shoot: Option<String>,
    sky: Option<GeneratedEnvironmentMapLight>,
}

/// `--size 800x450`, smaller is faster without a gpu
pub fn window_size() -> bevy::window::WindowResolution {
    let args: Vec<String> = std::env::args().collect();
    let size = args.iter().position(|a| a == "--size").and_then(|i| args.get(i + 1)?.split_once('x'));
    match size.map(|(w, h)| (w.parse(), h.parse())) {
        Some((Ok(w), Ok(h))) => bevy::window::WindowResolution::new(w, h),
        _ => bevy::window::WindowResolution::new(1600, 900),
    }
}

pub fn plugin(app: &mut App) {
    let args: Vec<String> = std::env::args().collect();
    let Some(i) = args.iter().position(|a| a == "--script") else { return };
    let text = std::fs::read_to_string(&args[i + 1]).expect("script file");
    let lines = text.lines().map(str::trim).filter(|l| !l.is_empty() && !l.starts_with('#')).map(String::from).collect();
    app.insert_resource(Script { lines, at: 0, wait: 4, key: None, blind: args.iter().any(|a| a == "--blind"), shoot: None, sky: None })
        // straight to an unsaved bench unless asked
        .insert_resource(if args.iter().any(|a| a == "--menu") { Screen::Menu } else { Screen::Bench })
        .insert_resource(TimeUpdateStrategy::ManualDuration(Duration::from_micros(16_667)))
        .add_systems(PreUpdate, run.after(bevy::input::InputSystems));
}

fn run(
    mut s: ResMut<Script>,
    mut ptr: ResMut<Ptr>,
    mut keys: ResMut<ButtonInput<KeyCode>>,
    mut eye: ResMut<Eye>,
    mut belt: ResMut<Conveyor>,
    cam: Single<(Entity, &mut Camera, &GlobalTransform, Option<&GeneratedEnvironmentMapLight>)>,
    slots: Query<(&Slot, &GlobalTransform)>,
    placed: Query<(Entity, &Placed, &GlobalTransform)>,
    knobs: Query<(&PsuKnob, &GlobalTransform, &Target)>,
    (leads, bin, slab): (Query<(&Lead, &GlobalTransform)>, Single<&GlobalTransform, With<Bin>>, Single<&GlobalTransform, With<Slab>>),
    (bridge, desk, mut pending, mut mode): (Res<Bridge>, Res<Desk>, ResMut<crate::saves::Pending>, ResMut<crate::Mode>),
    (psu, stock, mut typing, screen, open, settings): (Res<Psu>, Res<Stock>, ResMut<crate::edit::Typing>, Res<crate::Screen>, Res<crate::panels::Open>, Res<crate::panels::Settings>),
    (cables, chips, oleds, mut laptop, meter, burnt): (Query<(&crate::laptop::Cable, &GlobalTransform)>, Query<&crate::laptop::Esp>, Query<&crate::parts::OledState>, ResMut<crate::laptop::Laptop>, Res<crate::meter::Meter>, Query<(&Placed, &crate::models::Gadget)>),
    (window, hand, hover, leds, tiles, scopes): (Single<&Window>, Res<Hand>, Res<Hover>, Query<&crate::parts::LedState>, Query<(&Tile, &GlobalTransform)>, Query<(&Target, &GlobalTransform)>),
    mut c: Commands,
    mut exit: MessageWriter<AppExit>,
) {
    ptr.fake = true;
    (ptr.pressed, ptr.released, ptr.cancel, ptr.wheel) = (false, false, false, 0.0);
    ptr.delta = Vec2::ZERO;
    if let Some(k) = s.key.take() {
        keys.release(k);
        keys.release(KeyCode::ControlLeft);
    }
    let (eye_e, mut camera, eye_at, sky) = cam.into_inner();
    if s.wait > 0 {
        s.wait -= 1;
        return;
    }
    if let Some(path) = s.shoot.take() {
        c.spawn(Screenshot::primary_window()).observe(save_to_disk(path));
        s.wait = 3;
        return;
    }
    let on = !s.blind || s.at < 2;
    if camera.is_active != on {
        camera.is_active = on;
        // reflections are the slow part without a gpu
        s.sky = sky.cloned();
        c.entity(eye_e).remove::<(GeneratedEnvironmentMapLight, EnvironmentMapLight)>();
    }
    let Some(line) = s.lines.get(s.at).cloned() else {
        exit.write(AppExit::Success);
        return;
    };
    s.at += 1;
    let (cmd, rest) = line.split_once(' ').unwrap_or((&line, ""));
    let cam = &*camera;
    let mut go = |p: Vec3| {
        let new = cam.world_to_viewport(eye_at, p).unwrap_or(ptr.pos);
        ptr.delta = new - ptr.pos;
        ptr.pos = new;
    };
    let nums = || rest.split(' ').map(|v| v.parse::<f32>().unwrap()).collect::<Vec<f32>>();
    let slot = |name: &str| stock.0.iter().position(|k| k.name().contains(name)).expect("slot");
    match cmd {
        "tray" => center_slot(&mut belt, slot(rest)),
        "slot" => {
            let i = slot(rest);
            let t = slots.iter().find(|t| t.0.0 == i).unwrap().1;
            go(t.transform_point(vec3(0.0, 6.0, -5.0)));
        }
        // grid point on the side you can see
        "at" => {
            let v = nums();
            let b = desk.job.board.as_ref().expect("board");
            let p = local(b, (v[0] as i32, v[1] as i32));
            let y = if desk.flipped { -THICK } else { 0.0 };
            go(slab.transform_point(vec3(p.x, y, p.y)));
        }
        "part" => {
            let (_, p, t) = placed.iter().find(|p| p.1.kind.name().contains(rest)).expect("part");
            go(t.transform_point(p.kind.bounds(p.span).0));
        }
        // millimetres from the corner of the saw
        "saw" => {
            let v = nums();
            go(crate::saw::CORNER + vec3(v[0], THICK, -v[1]));
        }
        // opening of a power terminal
        "port" => {
            let t = placed.iter().find(|p| p.1.kind == Kind::Terminal).expect("terminal").2;
            go(port(t, (rest == "right") as usize).0);
        }
        "knob" => go(knobs.iter().find(|k| *k.2 == Target::Knob(rest.parse().unwrap())).unwrap().1.translation()),
        "lead" => go(leads.iter().find(|l| l.0.idx == (rest == "-") as usize).unwrap().1.transform_point(Vec3::Y * 9.0)),
        "bin" => go(bin.transform_point(Vec3::Y * 36.0)),
        // auto, screen, p0, p1 or a knob
        "scope" => {
            let want = match rest { "auto" => Target::Auto, "screen" => Target::Scope, "p0" => Target::Probe(0), "p1" => Target::Probe(1), n => Target::Dial(n.parse().unwrap()) };
            let y = if rest.starts_with('p') { 9.0 } else { 0.0 };
            go(scopes.iter().find(|t| *t.0 == want).unwrap().1.transform_point(Vec3::Y * y));
        }
        "desk" => {
            let v = nums();
            go(vec3(v[0], 0.0, v[1]));
        }
        "move" => {
            let v = nums();
            ptr.delta = vec2(v[0], v[1]);
            ptr.pos += vec2(v[0], v[1]);
        }
        "do" => {
            let i = ["open", "edit", "copy", "delete"].iter().position(|d| *d == rest).unwrap();
            ptr.pos = crate::menu::do_rect(i, vec2(window.width(), window.height())).center();
        }
        // toolbar button
        "button" => ptr.pos = crate::tools::button(rest.parse().unwrap(), vec2(window.width(), window.height())).center(),
        "ctrl" => {
            keys.press(KeyCode::ControlLeft);
            let k = if rest == "z" { KeyCode::KeyZ } else { KeyCode::KeyY };
            keys.press(k);
            s.key = Some(k);
        }
        "press" => (ptr.pressed, ptr.down) = (true, true),
        "release" => (ptr.released, ptr.down) = (true, false),
        "scroll" => ptr.wheel = rest.parse().unwrap(),
        "right" => ptr.cancel = true,
        "key" => {
            use KeyCode as K;
            let k = match rest {
                "tab" => K::Tab,
                "f" => K::KeyF,
                "r" => K::KeyR,
                "e" => K::KeyE,
                "d" => K::KeyD,
                "h" => K::KeyH,
                "/" => K::Slash,
                "esc" => K::Escape,
                "1" => K::Digit1,
                "2" => K::Digit2,
                "3" => K::Digit3,
                "4" => K::Digit4,
                "5" => K::Digit5,
                "6" => K::Digit6,
                "7" => K::Digit7,
                "8" => K::Digit8,
                "x" => K::KeyX,
                "v" => K::KeyV,
                "f1" => K::F1,
                "left" => K::ArrowLeft,
                "q" => K::KeyQ,
                "down" => K::ArrowDown,
                "f5" => K::F5,
                _ => panic!("key {rest}"),
            };
            keys.press(k);
            typing.strokes.push(crate::edit::Stroke { code: k, text: String::new(), ctrl: false, shift: false });
            s.key = Some(k);
        }
        "usb" => go(cables.iter().find(|c| c.0.idx == (rest == "c") as usize).unwrap().1.transform_point(Vec3::Y * 13.0)),
        "socket" => go(placed.iter().find(|p| p.1.kind == Kind::Usb).expect("usb port").2.transform_point(crate::parts::USB_PORT)),
        "laptop" => go(crate::laptop::MIDDLE),
        "example" => laptop.put(crate::laptop::example(rest)),
        "tile" => {
            let (row, i) = rest.split_once(' ').unwrap();
            let row = if row == "saves" { Row::Saves } else { Row::Icons };
            let t = tiles.iter().find(|t| t.0.row == row && t.0.i == i.parse::<usize>().unwrap()).expect("tile").1;
            go(t.transform_point(vec3(0.0, 8.0, -8.0)));
        }
        "back" => ptr.pos = crate::panels::saves_button().center(),
        // button in the top bar or an open panel
        "ui" => ptr.pos = crate::panels::find(rest, vec2(window.width(), window.height()), *screen, &open, &desk, &settings).expect("button"),
        "enter" => typing.inbox.push('\n'),
        "shift" => match rest {
            "on" => keys.press(KeyCode::ShiftLeft),
            _ => keys.release(KeyCode::ShiftLeft),
        },
        "type" => typing.inbox.extend(rest.chars()),
        "load" => pending.0 = Some(serde_json::from_slice(&std::fs::read(rest).unwrap()).unwrap()),
        "mode" => *mode = if rest == "play" { crate::Mode::Play } else { crate::Mode::Edit },
        "wait" => s.wait = rest.parse().unwrap(),
        "view" => {
            let v = nums();
            eye.goal = View { focus: vec2(v[0], v[1]), dist: v[2], yaw: v[3], pitch: v[4] };
        }
        // a few frames first, so shadows and new shaders are there
        "shot" => {
            s.shoot = Some(rest.to_string());
            s.wait = 8;
            camera.is_active = true;
            if let Some(sky) = s.sky.take() {
                c.entity(eye_e).insert(sky);
            }
        }
        // print state so a test can check it
        "dump" => {
            println!("== {rest}");
            println!("{:?} mode, hand {:?} on {:?}, says {:?}", *mode, hand.grip, hover.target(), hand.note);
            if let Some(b) = &desk.job.board {
                println!("board {}x{} holes {} traces {} flipped {}", b.w, b.h, b.holes.len(), b.traces.len(), desk.flipped);
            }
            for f in &desk.job.parts {
                let amps = placed.iter().find(|p| p.1.id == f.id).and_then(|p| bridge.amps(p.0));
                println!("part {} | {:?} | solder {:.1?} | {amps:.4?}", f.kind.name(), f.holes, f.solder);
            }
            println!("leads {:?} bridges {}", desk.job.leads, desk.job.bridges.len());
            println!("burnt leds {}", leds.iter().filter(|l| l.burnt).count());
            for b in &chips {
                let l = b.link.lock().unwrap();
                println!("chip powered {} usb {:?} 3v3 {:.2} en {:.2} dead {}\n{}", l.powered, b.usb, l.v33, l.en, b.dead.iter().filter(|d| **d).count(), b.chat.tail(6));
            }
            for o in &oleds {
                println!("oled lit {}", o.link.lock().unwrap().rows.iter().map(|r| r.count_ones()).sum::<u32>());
            }
            for (p, g) in &burnt {
                let l = g.link.lock().unwrap();
                println!("gadget {} dead {} on {} tripped {} vbus {:.2}", p.kind.name(), l.dead, l.on, l.tripped, l.vbus);
            }
            println!("usb {:?} meter {}", desk.job.usb, meter.text());
            println!("psu {:.2} V {:.2} A, live {:?}", psu.volts, psu.amps, psu.live);
        }
        _ => panic!("unknown command {line}"),
    }
}
