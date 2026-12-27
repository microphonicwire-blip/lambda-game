//! graphics, volume and the list of keys. f1 or the help button

use crate::edit::{Ptr, Typing};
use crate::theme::{self, FONT};
use crate::sound::Sfx;
use crate::{Screen, TOOLBAR};
use bevy::anti_alias::taa::TemporalAntiAliasing;
use bevy::light::{DirectionalLightShadowMap, ShadowFilteringMethod};
use bevy::pbr::{ContactShadows, ScreenSpaceAmbientOcclusion, ScreenSpaceAmbientOcclusionQualityLevel};
use bevy::post_process::effect_stack::Vignette;
use bevy::prelude::*;
use bevy::text::FontSize;
use bevy::ui::UiGlobalTransform;
use serde::{Deserialize, Serialize};
use std::path::PathBuf;

#[derive(Clone, Copy, PartialEq, Debug, Serialize, Deserialize)]
pub enum Quality {
    Low,
    Medium,
    High,
}

#[derive(Resource, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    pub quality: Quality,
    /// 0 to 10
    pub volume: u8,
    /// light up everything thats connected to the hole under the mouse
    pub strips: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Self { quality: Quality::High, volume: 8, strips: true }
    }
}

fn file() -> PathBuf {
    crate::saves::folder().with_file_name("settings.json")
}

impl Settings {
    pub fn load() -> Self {
        let mut s: Self = std::fs::read(file()).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
        s.volume = s.volume.min(10);
        // for one run only
        for (arg, q) in [("--fast", Quality::Low), ("--medium", Quality::Medium), ("--high", Quality::High)] {
            if std::env::args().any(|a| a == arg) {
                s.quality = q;
            }
        }
        s
    }

    pub fn gain(&self) -> f32 {
        // 8 is how loud it always was
        (self.volume as f32 / 8.0).powi(2)
    }
}

#[derive(Resource, Default)]
pub struct Panel {
    pub open: bool,
}

/// something you can click in the panel
#[derive(Component, Clone, Copy, PartialEq, Debug)]
pub enum Opt {
    Quality(Quality),
    Volume(i8),
    Strips,
    Close,
}

#[derive(Component)]
pub struct Sheet;

pub const HELP_W: f32 = 80.0;

/// the help button, just right of edit and play
pub fn help_rect(w: f32) -> Rect {
    let x = crate::toolbar(w).max.x + 8.0;
    Rect { min: vec2(x, 14.0), max: vec2(x + HELP_W, 14.0 + TOOLBAR.y) }
}

/// set the renderer up for the chosen quality
pub fn apply(
    set: Res<Settings>,
    cam: Single<Entity, With<Camera3d>>,
    mut sun: Single<&mut DirectionalLight>,
    mut c: Commands,
    mut last: Local<Option<Quality>>,
) {
    if *last == Some(set.quality) {
        return;
    }
    *last = Some(set.quality);
    let mut cam = c.entity(*cam);
    cam.remove::<(TemporalAntiAliasing, ScreenSpaceAmbientOcclusion, ContactShadows, Vignette)>();
    let high = set.quality == Quality::High;
    if high {
        // these two only work without msaa, taa smooths the edges instead
        cam.insert((
            TemporalAntiAliasing::default(),
            ScreenSpaceAmbientOcclusion { quality_level: ScreenSpaceAmbientOcclusionQualityLevel::High, radius: 9.0, constant_object_thickness: 2.0 },
            ContactShadows { linear_steps: 16, thickness: 0.8, length: 4.0 },
        ));
    }
    if set.quality != Quality::Low {
        cam.insert(Vignette { intensity: 0.32, radius: 0.95, smoothness: 1.2, ..default() });
    }
    cam.insert((
        if set.quality == Quality::Medium { Msaa::Sample4 } else { Msaa::Off },
        if high { ShadowFilteringMethod::Temporal } else { ShadowFilteringMethod::Gaussian },
    ));
    sun.shadow_maps_enabled = set.quality != Quality::Low;
    sun.contact_shadows_enabled = high;
    sun.soft_shadow_size = high.then_some(SUN_SIZE);
    c.insert_resource(DirectionalLightShadowMap { size: if high { 4096 } else { 2048 } });
}

/// how blurry shadows get further from the thing
const SUN_SIZE: f32 = 9.0;

/// runs first and eats all the input while its open
pub fn run(
    mut keys: ResMut<ButtonInput<KeyCode>>,
    mut ptr: ResMut<Ptr>,
    mut typing: ResMut<Typing>,
    mut panel: ResMut<Panel>,
    mut set: ResMut<Settings>,
    screen: Res<Screen>,
    laptop: Res<crate::laptop::Laptop>,
    window: Single<&Window>,
    opts: Query<(&Opt, &ComputedNode, &UiGlobalTransform)>,
    sheet: Query<(&ComputedNode, &UiGlobalTransform), With<Sheet>>,
    mut sfx: MessageWriter<Sfx>,
) {
    let on_help = *screen == Screen::Bench && !laptop.open && help_rect(window.width()).contains(ptr.pos);
    if !panel.open {
        if on_help {
            ptr.ray = None;
        }
        if keys.just_pressed(KeyCode::F1) || on_help && ptr.pressed {
            panel.open = true;
            ptr.pressed = false;
            sfx.write(Sfx::Mode);
        }
        return;
    }
    let inside = |n: &ComputedNode, t: &UiGlobalTransform| {
        let d = (ptr.pos * window.scale_factor() - t.translation).abs() * 2.0;
        d.x < n.size.x && d.y < n.size.y
    };
    let mut close = keys.just_pressed(KeyCode::F1) || keys.just_pressed(KeyCode::Escape) || ptr.cancel;
    if ptr.pressed {
        let old = set.clone();
        let hit = opts.iter().find(|o| inside(o.1, o.2)).map(|o| *o.0);
        match hit {
            Some(Opt::Quality(q)) => set.quality = q,
            Some(Opt::Volume(d)) => set.volume = set.volume.saturating_add_signed(d).min(10),
            Some(Opt::Strips) => set.strips = !set.strips,
            Some(Opt::Close) => close = true,
            None => close |= !sheet.iter().any(|s| inside(s.0, s.1)),
        }
        if *set != old {
            sfx.write(Sfx::Detent);
            let _ = serde_json::to_vec_pretty(&*set).map(|b| {
                let p = file();
                p.parent().map(std::fs::create_dir_all);
                std::fs::write(p, b)
            });
        }
    }
    if close {
        panel.open = false;
        sfx.write(Sfx::Mode);
    }
    keys.clear();
    typing.inbox.clear();
    typing.strokes.clear();
    (ptr.pressed, ptr.cancel, ptr.ray, ptr.zoom, ptr.wheel, ptr.tray_scroll, ptr.pan) = (false, false, None, 0.0, 0.0, 0.0, Vec2::ZERO);
}

const KEYS: [(&str, &[(&str, &str)]); 3] = [
    (
        "building",
        &[
            ("click or drag", "grab and place parts"),
            ("f", "find a part"),
            ("r", "rotate, or reroute a wire"),
            ("q / e", "bend the legs in or out"),
            ("c", "copy the part under the mouse"),
            ("x or del", "throw it away"),
            ("right click", "change a value"),
            ("shift + grab", "skip the value popup"),
            ("shift + click", "place more of the same"),
            ("ctrl + z / y", "undo and redo"),
        ],
    ),
    (
        "running",
        &[
            ("tab or space", "edit / play"),
            ("point at a hole", "measure its voltage"),
            (", and .", "slow time down, speed it up"),
            ("drag the probes", "see any signal on the scope"),
            ("click its screen", "bigger scope"),
            ("l", "room lights"),
        ],
    ),
    ("camera", &[("scroll", "zoom"), ("middle drag", "move"), ("h", "back to the start"), ("f1", "this")]),
];

pub fn draw(
    panel: Res<Panel>,
    set: Res<Settings>,
    old: Query<Entity, With<Sheet>>,
    mut font: Local<Option<Handle<Font>>>,
    mut fonts: ResMut<Assets<Font>>,
    mut c: Commands,
) {
    if !panel.is_changed() && !set.is_changed() {
        return;
    }
    old.iter().for_each(|e| c.entity(e).despawn());
    if !panel.open {
        return;
    }
    let font = font.get_or_insert_with(|| fonts.add(Font::from_bytes(FONT.to_vec()))).clone();
    let text = |size: f32| TextFont { font: font.clone().into(), font_size: FontSize::Px(size), ..default() };
    let ink = theme::INK;
    let dim = theme::DIM;
    let button = |c: &mut ChildSpawnerCommands, o: Opt, name: String, w: f32, on: bool| {
        let back = if on { theme::ON } else { theme::FACE };
        c.spawn((
            o,
            Node { width: px(w), height: px(30), align_items: AlignItems::Center, justify_content: JustifyContent::Center, border: theme::line(), ..default() },
            theme::framed(back),
        ))
        .with_child((Text::new(name), text(13.0), TextColor(theme::ink_on(back))));
    };
    c.spawn((
        Sheet,
        Node {
            position_type: PositionType::Absolute,
            left: percent(50),
            top: percent(50),
            width: px(760),
            height: px(424),
            margin: UiRect { left: px(-380), top: px(-212), ..default() },
            padding: UiRect::all(px(24)),
            border: theme::line(),
            flex_direction: FlexDirection::Column,
            justify_content: JustifyContent::SpaceBetween,
            ..default()
        },
        theme::framed(theme::BACK),
        GlobalZIndex(40),
    ))
    .with_children(|c| {
        c.spawn(Node { width: percent(100), column_gap: px(28), ..default() }).with_children(|c| {
            let group = |c: &mut ChildSpawnerCommands, (name, rows): (&str, &[(&str, &str)]), top: f32| {
                c.spawn((Text::new(name), text(15.0), TextColor(ink), Node { margin: UiRect { top: px(top), bottom: px(4), ..default() }, ..default() }));
                for (key, what) in rows {
                    c.spawn(Node { ..default() }).with_children(|c| {
                        c.spawn((Text::new(*key), text(13.0), TextColor(ink), Node { width: px(122), ..default() }));
                        c.spawn((Text::new(*what), text(13.0), TextColor(dim)));
                    });
                }
            };
            let col = || Node { width: percent(50), flex_direction: FlexDirection::Column, row_gap: px(6), ..default() };
            c.spawn(col()).with_children(|c| group(c, KEYS[0], 0.0));
            c.spawn(col()).with_children(|c| {
                group(c, KEYS[1], 0.0);
                group(c, KEYS[2], 12.0);
            });
        });
        c.spawn(Node { width: percent(100), column_gap: px(8), align_items: AlignItems::Center, ..default() }).with_children(|c| {
            let label = |c: &mut ChildSpawnerCommands, s: String, left: f32| {
                c.spawn((Text::new(s), text(13.0), TextColor(dim), Node { margin: UiRect::left(px(left)), ..default() }));
            };
            label(c, "graphics".into(), 0.0);
            for (q, name) in [(Quality::Low, "low"), (Quality::Medium, "medium"), (Quality::High, "high")] {
                button(c, Opt::Quality(q), name.into(), 66.0, set.quality == q);
            }
            label(c, "volume".into(), 14.0);
            button(c, Opt::Volume(-1), "−".into(), 30.0, false);
            c.spawn((Text::new(set.volume.to_string()), text(14.0), TextColor(ink), TextLayout::justify(Justify::Center), Node { width: px(20), ..default() }));
            button(c, Opt::Volume(1), "+".into(), 30.0, false);
            c.spawn(Node { width: px(8), ..default() });
            button(c, Opt::Strips, format!("show connections: {}", if set.strips { "on" } else { "off" }), 172.0, set.strips);
            c.spawn(Node { flex_grow: 1.0, ..default() });
            button(c, Opt::Close, "close".into(), 58.0, false);
        });
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn old_settings_files_still_load() {
        let s: Settings = serde_json::from_str(r#"{"volume":3}"#).unwrap();
        assert_eq!((s.volume, s.quality), (3, Quality::High));
        assert_eq!(Settings { volume: 8, ..s }.gain(), 1.0);
    }
}
