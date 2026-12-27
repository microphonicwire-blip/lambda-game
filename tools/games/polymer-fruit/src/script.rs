//! drives the app from a text file with fake mouse input, for tests and screenshots.
//! run with `polymer-fruit --script file`

use crate::bench::{Conveyor, Eye, Lead, PsuKnob, Slot, View, center_slot};
use crate::board::{Hole, TOP};
use crate::edit::{Placed, Ptr, look_at};
use crate::Screen;
use crate::menu::{Row, Tile};
use crate::play::Bridge;
use bevy::prelude::*;
use bevy::ui::UiGlobalTransform;
use bevy::render::view::screenshot::{Screenshot, save_to_disk};
use bevy::time::TimeUpdateStrategy;
use std::time::Duration;

#[derive(Resource)]
pub struct Script {
    lines: Vec<String>,
    at: usize,
    wait: u32,
    key: Option<KeyCode>,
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
    app.insert_resource(Script { lines, at: 0, wait: 4, key: None })
        // straight to an unsaved bench unless asked
        .insert_resource(match () {
            _ if args.iter().any(|a| a == "--menu") => Screen::Menu,
            _ if args.iter().any(|a| a == "--title") => Screen::Title,
            _ => Screen::Bench,
        })
        .insert_resource(TimeUpdateStrategy::ManualDuration(Duration::from_micros(16_667)))
        .add_systems(PreUpdate, run.after(bevy::input::InputSystems));
}

fn run(
    mut s: ResMut<Script>,
    mut ptr: ResMut<Ptr>,
    mut keys: ResMut<ButtonInput<KeyCode>>,
    mut eye: ResMut<Eye>,
    mut belt: ResMut<Conveyor>,
    cam: Single<(&Camera, &GlobalTransform)>,
    slots: Query<(&Slot, &GlobalTransform)>,
    placed: Query<(Entity, &Placed)>,
    knobs: Query<(&PsuKnob, &GlobalTransform, &crate::edit::Target)>,
    (leads, bin): (Query<(&Lead, &GlobalTransform)>, Single<&GlobalTransform, With<crate::bench::Bin>>),
    (bridge, mut pending, mut mode): (Res<Bridge>, ResMut<crate::saves::Pending>, ResMut<crate::Mode>),
    (psu, stock, mut typing): (Res<crate::bench::Psu>, Res<crate::bench::Stock>, ResMut<crate::edit::Typing>),
    (probes, targets, cables, boards, buttons): (
        Query<(&crate::scope::Probe, &GlobalTransform)>,
        Query<(&crate::edit::Target, &GlobalTransform)>,
        Query<(&crate::laptop::Cable, &GlobalTransform)>,
        Query<(&crate::laptop::Esp, &GlobalTransform), With<Placed>>,
        Query<(&crate::laptop::Button3, &UiGlobalTransform)>,
    ),
    (window, leds, displays, tiles, oleds, gadgets, esps): (
        Single<&Window>,
        Query<&crate::parts::LedState>,
        Query<&crate::parts::DisplayState>,
        Query<(&Tile, &GlobalTransform)>,
        Query<&crate::parts::OledState>,
        Query<&crate::models::Gadget, With<Placed>>,
        Query<&crate::laptop::Esp>,
    ),
    mut c: Commands,
    (mut exit, mut drops): (MessageWriter<AppExit>, MessageWriter<bevy::window::FileDragAndDrop>),
) {
    ptr.fake = true;
    (ptr.pressed, ptr.released, ptr.cancel, ptr.wheel) = (false, false, false, 0.0);
    ptr.delta = Vec2::ZERO;
    ptr.cancel = false;
    if let Some(k) = s.key.take() {
        keys.release(k);
    }
    if s.wait > 0 {
        s.wait -= 1;
        return;
    }
    let Some(line) = s.lines.get(s.at).cloned() else {
        exit.write(AppExit::Success);
        return;
    };
    s.at += 1;
    let (cmd, rest) = line.split_once(' ').unwrap_or((&line, ""));
    let (cam, eye_at) = *cam;
    let mut go = |p: Vec3| {
        let new = cam.world_to_viewport(eye_at, p).unwrap_or(ptr.pos);
        ptr.delta = new - ptr.pos;
        ptr.pos = new;
    };
    let slot = |name: &str| stock.0.iter().position(|k| k.name().contains(name)).expect("slot");
    match cmd {
        "tray" => center_slot(&mut belt, slot(rest)),
        "slot" => {
            let i = slot(rest);
            let t = slots.iter().find(|t| t.0.0 == i).unwrap().1;
            go(t.transform_point(vec3(0.0, 6.0, -5.0)));
        }
        "hole" => {
            let p = Hole::parse(rest).expect("hole").pos();
            go(vec3(p.x, TOP, p.y));
        }
        "part" => {
            let (_, p) = placed.iter().find(|p| p.1.kind.name().contains(rest)).expect("part");
            let m = p.holes.iter().map(|h| h.pos()).sum::<Vec2>() / p.holes.len() as f32;
            go(vec3(m.x, TOP + 1.6, m.y));
        }
        "knob" => go(knobs.iter().find(|k| *k.2 == crate::edit::Target::Knob(rest.parse().unwrap())).unwrap().1.translation()),
        "lead" => go(leads.iter().find(|l| l.0.idx == (rest == "-") as usize).unwrap().1.transform_point(Vec3::Y * 9.0)),
        "bin" => go(bin.transform_point(Vec3::Y * 36.0)),
        "move" => {
            let v: Vec<f32> = rest.split(' ').map(|v| v.parse().unwrap()).collect();
            ptr.delta = vec2(v[0], v[1]);
            ptr.pos += vec2(v[0], v[1]);
        }
        "do" => {
            let i = ["open", "edit", "copy", "delete"].iter().position(|d| *d == rest).unwrap();
            ptr.pos = crate::menu::do_rect(i, vec2(window.width(), window.height())).center();
        }
        // ctrl and a letter
        "ctrl" => {
            keys.press(KeyCode::ControlLeft);
            let k = if rest == "z" { KeyCode::KeyZ } else { KeyCode::KeyY };
            keys.press(k);
            s.key = Some(k);
        }
        "at" => {
            let v: Vec<f32> = rest.split(' ').map(|v| v.parse().unwrap()).collect();
            ptr.pos = vec2(v[0], v[1]);
        }
        "press" => (ptr.pressed, ptr.down) = (true, true),
        "release" => (ptr.released, ptr.down) = (true, false),
        "scroll" => ptr.wheel = rest.parse().unwrap(),
        "key" => {
            let k = match rest {
                "tab" => KeyCode::Tab,
                "l" => KeyCode::KeyL,
                "f1" => KeyCode::F1,
                "x" => KeyCode::KeyX,
                "c" => KeyCode::KeyC,
                "," => KeyCode::Comma,
                "." => KeyCode::Period,
                "del" => KeyCode::Delete,
                "f" => KeyCode::KeyF,
                "r" => KeyCode::KeyR,
                "e" => KeyCode::KeyE,
                "esc" => KeyCode::Escape,
                _ => panic!("key {rest}"),
            };
            keys.press(k);
            s.key = Some(k);
        }
        "tile" => {
            let (row, i) = rest.split_once(' ').unwrap();
            let row = if row == "saves" { Row::Saves } else { Row::Icons };
            let t = tiles.iter().find(|t| t.0.row == row && t.0.i == i.parse::<usize>().unwrap()).expect("tile").1;
            go(t.transform_point(vec3(0.0, 8.0, -8.0)));
        }
        "probe" => go(probes.iter().find(|p| p.0.idx.to_string() == rest).unwrap().1.transform_point(Vec3::Y * 12.0)),
        // time, volts 1, volts 2, trigger, auto or screen
        "scope" => {
            use crate::edit::Target as T;
            let want = match rest { "auto" => T::Auto, "screen" => T::Scope, n => T::Dial(n.parse().unwrap()) };
            go(targets.iter().find(|t| *t.0 == want).unwrap().1.translation());
        }
        "title" => ptr.pos = crate::title::rect(rest.parse().unwrap(), window.height()).center(),
        "help" => ptr.pos = crate::settings::help_rect(window.width()).center(),
        "back" => ptr.pos = crate::menu::back_rect(window.width()).center(),
        "usb" => go(cables.iter().find(|k| k.0.idx.to_string() == rest).expect("cable").1.transform_point(Vec3::Y * 13.0)),
        "port" => go(boards.iter().next().expect("esp32").1.transform_point(crate::parts::ESP_PORT)),
        "laptop" => go(vec3(52.0, 6.0, -60.0)),
        "hand" => go(crate::hand::REST),
        // a spot on the desk, at the height the hand moves on
        "spot" => {
            let v: Vec<f32> = rest.split(' ').map(|v| v.parse().unwrap()).collect();
            go(vec3(v[0], TOP + 26.0, v[1]));
        }
        // a button in the laptop window, by the start of its action
        "ui" => {
            let b = buttons.iter().find(|b| format!("{:?}", b.0.0).starts_with(rest)).expect("button");
            ptr.pos = b.1.translation / window.scale_factor();
        }
        "drop" => {
            drops.write(bevy::window::FileDragAndDrop::DroppedFile { window: Entity::PLACEHOLDER, path_buf: rest.into() });
        }
        "enter" | "stroke" => {
            use KeyCode as K;
            let code = match rest {
                "" => K::Enter,
                "f5" => K::F5,
                "esc" => K::Escape,
                "back" => K::Backspace,
                "all" => K::KeyA,
                _ => panic!("stroke {rest}"),
            };
            typing.strokes.push(crate::edit::Stroke { code, text: String::new(), ctrl: rest == "all", shift: false });
            if cmd == "enter" {
                typing.inbox.push('\n');
            }
        }
        "right" => ptr.cancel = true,
        "shift" => match rest {
            "on" => keys.press(KeyCode::ShiftLeft),
            _ => keys.release(KeyCode::ShiftLeft),
        },
        "type" => {
            typing.inbox.extend(rest.chars());
            let press = |c: char| crate::edit::Stroke { code: KeyCode::F24, text: c.into(), ctrl: false, shift: false };
            typing.strokes.extend(rest.chars().map(press));
        }
        "load" => pending.0 = Some(serde_json::from_slice(&std::fs::read(rest).unwrap()).unwrap()),
        "mode" => *mode = if rest == "play" { crate::Mode::Play } else { crate::Mode::Edit },
        "wait" => s.wait = rest.parse().unwrap(),
        "view" => {
            let v: Vec<f32> = rest.split(' ').map(|v| v.parse().unwrap()).collect();
            look_at(&mut eye, View { focus: vec2(v[0], v[1]), dist: v[2], yaw: v[3], pitch: v[4] });
        }
        "shot" => {
            c.spawn(Screenshot::primary_window()).observe(save_to_disk(rest.to_string()));
            s.wait = 3;
        }
        // print state so a test can check it
        "dump" => {
            for (e, p) in &placed {
                let holes: Vec<String> = p.holes.iter().map(|h| h.name()).collect();
                println!("part {} | {} | {:?}", p.kind.name(), holes.join(","), bridge.amps(e));
            }
            for (l, _) in &leads {
                println!("lead {} | {:?}", l.idx, l.hole.map(|h| h.name()));
            }
            for d in &displays {
                let lit: String = d.shown.iter().map(|s| if *s > 0.05 { '#' } else { '.' }).collect();
                println!("display {lit}");
            }
            for o in &oleds {
                let g = o.link.lock().unwrap();
                println!("oled lit {} level {} v{} shown {} dead {}", g.rows.iter().map(|r| r.count_ones()).sum::<u32>(), g.level, g.version, o.shown, g.dead);
            }
            for g in &gadgets {
                println!("gadget {:?}", g.link.lock().unwrap());
            }
            for e in &esps {
                println!("{}", e.chat.tail(12));
            }
            println!("burnt leds {}", leds.iter().filter(|l| l.burnt).count());
            println!("psu {:.2} V {:.2} A, live {:?}", psu.volts, psu.amps, psu.live);
            println!("rate {:?}", bridge.rate());
        }
        _ => panic!("unknown command {line}"),
    }
}
