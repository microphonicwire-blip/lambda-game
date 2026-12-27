#![allow(clippy::too_many_arguments, clippy::type_complexity)]
#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]

mod avoid;
mod bench;
mod board;
mod c3;
mod dial;
mod edit;
mod find;
mod gadgets;
mod hand;
mod editor;
mod laptop;
mod live;
mod look;
mod menu;
mod models;
mod nano;
mod oled;
mod parts;
mod play;
mod props;
mod saves;
mod scope;
mod script;
mod serial;
mod settings;
mod shapes;
mod sound;
mod strips;
mod texture;
mod theme;
mod title;
mod wires;

use bevy::prelude::*;
use bevy::text::FontSize;

#[derive(Resource, Clone, Copy, PartialEq, Debug, Default)]
pub enum Mode {
    #[default]
    Edit,
    Play,
}

#[derive(Resource, Clone, Copy, PartialEq, Debug, Default)]
pub enum Screen {
    #[default]
    Title,
    Menu,
    Bench,
}

/// 1 is fully black, eases back to 0 on its own once the bench is up
#[derive(Resource, Default)]
pub struct Fade {
    pub a: f32,
}

pub const TOOLBAR: Vec2 = vec2(148.0, 34.0);

/// edit and play, between saves and help in the top left corner
pub fn toolbar(_width: f32) -> Rect {
    let min = vec2(16.0 + menu::BACK_W + 8.0, 14.0);
    Rect { min, max: min + TOOLBAR }
}

/// text on screen
#[derive(Resource, Default, PartialEq)]
pub struct Ui {
    pub hint: String,
    pub label: String,
    /// sim steps per second and headroom
    pub rate: Option<(f64, f64)>,
    pub pace: String,
}

#[derive(Component)]
struct Tab(Mode);
#[derive(Component)]
struct Hint;
#[derive(Component)]
struct HintBox;
#[derive(Component)]
struct Label;
#[derive(Component)]
struct Rate;
/// only there while working on a save
#[derive(Component)]
struct BenchHud;
#[derive(Component)]
struct Black;

fn main() {
    let mut app = App::new();
    app.add_plugins(DefaultPlugins.set(WindowPlugin {
        primary_window: Some(Window {
            title: "polymer fruit".into(),
            resolution: script::window_size(),
            ..default()
        }),
        ..default()
    }))
    .insert_resource(ClearColor(Color::srgb(0.05, 0.045, 0.04)))
    .insert_resource(GlobalAmbientLight::NONE)
    .init_resource::<Mode>()
    .init_resource::<Ui>()
    .init_resource::<Screen>()
    .init_resource::<Fade>()
    .init_resource::<menu::Menu>()
    .init_resource::<menu::Leaving>()
    .init_resource::<saves::Current>()
    .init_resource::<saves::Pending>()
    .init_resource::<bench::Eye>()
    .init_resource::<bench::Conveyor>()
    .init_resource::<bench::Psu>()
    .init_resource::<bench::Stock>()
    .init_resource::<edit::Typing>()
    .init_resource::<saves::History>()
    .init_resource::<find::Find>()
    .init_resource::<hand::Room>()
    .init_resource::<laptop::Laptop>()
    .init_resource::<laptop::UsbDrag>()
    .init_resource::<edit::Ptr>()
    .init_resource::<edit::Hover>()
    .init_resource::<edit::Hand>()
    .init_resource::<wires::Crimper>()
    .init_resource::<play::Bridge>()
    .init_resource::<settings::Panel>()
    .init_resource::<scope::Bench>()
    .insert_resource(settings::Settings::load())
    .add_message::<sound::Sfx>()
    .add_plugins(script::plugin)
    .add_systems(PreStartup, |mut c: Commands, mut m: ResMut<Assets<StandardMaterial>>, mut i: ResMut<Assets<Image>>| {
        c.insert_resource(look::Look::new(&mut m, &mut i));
    })
    .add_systems(Startup, (setup, bench::setup, edit::setup, sound::setup, menu::setup, menu::hud, hud, laptop::setup, dial::setup, hand::setup, scope::setup, title::setup, strips::setup, props::setup))
    .add_systems(
        Update,
        (
            (edit::read_input, edit::read_keys, settings::run, scope::cover, settings::apply).chain(),
            (menu::build, menu::run, scope::hide).chain().run_if(resource_equals(Screen::Menu)),
            title::run.run_if(resource_equals(Screen::Title)),
            saves::load,
            (
                laptop::run,
                find::run.run_if(laptop::closed).run_if(dial::closed),
                dial::run.run_if(laptop::closed),
                (edit::hover, edit::switch_mode.run_if(dial::closed), edit::drag_belt, edit::knobs, laptop::drag_usb, scope::knobs, scope::drag).chain().run_if(laptop::closed),
                (edit::type_value.run_if(laptop::closed), bench::restock, edit::edit.run_if(laptop::closed), wires::run_crimper, edit::seat, edit::tosses, avoid::tidy, wires::rebuild).chain(),
                saves::history.run_if(laptop::closed),
                (play::start_stop, play::interact.run_if(laptop::closed), play::pace.run_if(laptop::closed), laptop::sync, play::show, play::show_more, play::show_screens).chain(),
                (hand::carry, hand::pose, hand::sense, hand::lights, live::gadgets, live::guards, live::rgbs, live::cook, live::fuses).chain(),
                (bench::camera, bench::rig, bench::conveyor, bench::leads, laptop::let_go, laptop::cables, scope::sync, scope::cables, scope::show, bench::psu_display).chain(),
                (wires::scraps, edit::puffs, edit::hints, strips::show, saves::autosave, menu::leave).chain(),
            )
                .chain()
                .run_if(resource_equals(Screen::Bench)),
            (title::show, menu::draw, menu::draw_name, menu::draw_bar, draw_hud, dial::draw, laptop::draw, settings::draw, draw_fade, sound::play).chain(),
        )
            .chain(),
    )
    .add_systems(Last, saves::save_on_exit)
    .run();
}

fn setup(mut c: Commands, mut kit: parts::Kit) {
    let parts::Kit { look, meshes, mats, images } = &mut kit;
    board::spawn(&mut c, look, meshes, mats, images);
    wires::spawn_pliers(&mut c, &mut kit);
}

fn hud(mut c: Commands, mut fonts: ResMut<Assets<Font>>) {
    let font = fonts.add(Font::from_bytes(theme::FONT.to_vec()));
    let text = |size: f32| TextFont { font: font.clone().into(), font_size: FontSize::Px(size), ..default() };
    let ink = theme::INK;
    let glass = theme::BACK;
    let line = theme::line();

    // mode switch
    c.spawn((BenchHud, Node { left: px(toolbar(0.0).min.x), top: px(14), position_type: PositionType::Absolute, ..default() }))
        .with_children(|c| {
            c.spawn((
                Node { width: px(TOOLBAR.x), height: px(TOOLBAR.y), border: line, ..default() },
                theme::framed(glass),
            ))
            .with_children(|c| {
                for (mode, name) in [(Mode::Edit, "edit"), (Mode::Play, "play")] {
                    c.spawn((
                        Tab(mode),
                        Node {
                            width: percent(50),
                            height: percent(100),
                            align_items: AlignItems::Center,
                            justify_content: JustifyContent::Center,
                            ..default()
                        },
                        BackgroundColor(Color::NONE),
                    ))
                    .with_child((Text::new(name), text(14.0), TextColor(ink)));
                }
            });
        });
    c.spawn(Node { width: percent(100), bottom: px(16), position_type: PositionType::Absolute, justify_content: JustifyContent::Center, ..default() })
        .with_children(|c| {
            c.spawn((
                HintBox,
                Node { padding: UiRect::axes(px(12), px(5)), border: line, ..default() },
                theme::framed(glass),
            ))
            .with_child((Hint, Text::default(), text(13.0), TextColor(ink.with_alpha(0.85))));
        });
    c.spawn((
        Label,
        Node { position_type: PositionType::Absolute, padding: UiRect::axes(px(9), px(5)), border: line, ..default() },
        theme::framed(glass),
        Visibility::Hidden,
        GlobalZIndex(5),
    ))
    .with_child((Text::default(), text(14.0), TextColor(ink)));
    c.spawn((
        Rate,
        Text::default(),
        text(13.0),
        TextColor(ink.with_alpha(0.7)),
        Node { position_type: PositionType::Absolute, right: px(16), bottom: px(20), ..default() },
    ));
    // back to the menu
    c.spawn((
        BenchHud,
        Node {
            position_type: PositionType::Absolute,
            left: px(menu::back_rect(0.0).min.x),
            top: px(14),
            width: px(menu::BACK_W),
            height: px(TOOLBAR.y),
            align_items: AlignItems::Center,
            justify_content: JustifyContent::Center,
            border: line,
            ..default()
        },
        theme::framed(glass),
    ))
    .with_child((Text::new("saves"), text(14.0), TextColor(ink)));
    c.spawn((
        BenchHud,
        Node {
            position_type: PositionType::Absolute,
            left: px(settings::help_rect(0.0).min.x),
            top: px(14),
            width: px(settings::HELP_W),
            height: px(TOOLBAR.y),
            align_items: AlignItems::Center,
            justify_content: JustifyContent::Center,
            border: line,
            ..default()
        },
        theme::framed(glass),
    ))
    .with_child((Text::new("help"), text(14.0), TextColor(ink)));
    c.spawn((
        Black,
        Node { position_type: PositionType::Absolute, width: percent(100), height: percent(100), ..default() },
        BackgroundColor(Color::BLACK),
        GlobalZIndex(100),
    ));
}

/// black overlay, the menu and bench drive it up and it comes down by itself
fn draw_fade(
    time: Res<Time>,
    mut fade: ResMut<Fade>,
    screen: Res<Screen>,
    leaving: Res<menu::Leaving>,
    mut black: Single<&mut BackgroundColor, With<Black>>,
    mut hud: Query<&mut Visibility, With<BenchHud>>,
) {
    black.set_if_neq(BackgroundColor(Color::BLACK.with_alpha(fade.a)));
    if !leaving.0 {
        fade.a = (fade.a - time.delta_secs() / 0.4).max(0.0);
    }
    for mut v in &mut hud {
        v.set_if_neq(if *screen == Screen::Bench { Visibility::Inherited } else { Visibility::Hidden });
    }
}

fn draw_hud(
    ui: Res<Ui>,
    mode: Res<Mode>,
    ptr: Res<edit::Ptr>,
    window: Single<&Window>,
    mut tabs: Query<(&Tab, &mut BackgroundColor, &Children)>,
    mut inks: Query<&mut TextColor>,
    mut hint: Single<&mut Text, (With<Hint>, Without<Rate>)>,
    mut rate: Single<&mut Text, (With<Rate>, Without<Hint>)>,
    label: Single<(&mut Node, &mut Visibility, &Children), With<Label>>,
    mut hint_box: Single<&mut Visibility, (With<HintBox>, Without<Label>)>,
    mut texts: Query<&mut Text, (Without<Hint>, Without<Rate>)>,
) {
    for (t, mut bg, kids) in &mut tabs {
        let back = if t.0 == *mode { theme::ON } else { Color::NONE };
        bg.set_if_neq(BackgroundColor(back));
        if let Ok(mut i) = inks.get_mut(kids[0]) {
            i.set_if_neq(TextColor(theme::ink_on(back)));
        }
    }
    let (mut node, mut vis, kids) = label.into_inner();
    vis.set_if_neq(if ui.label.is_empty() || ptr.ray.is_none() { Visibility::Hidden } else { Visibility::Inherited });
    // flip to the left side near the right edge
    if ptr.pos.x > window.width() - 210.0 {
        (node.left, node.right) = (Val::Auto, px(window.width() - ptr.pos.x + 18.0));
    } else {
        (node.left, node.right) = (px(ptr.pos.x + 20.0), Val::Auto);
    }
    node.top = px((ptr.pos.y + 16.0).min(window.height() - 40.0 - 19.0 * ui.label.lines().count() as f32).max(0.0));
    if !ui.is_changed() {
        return;
    }
    hint.0 = ui.hint.clone();
    hint_box.set_if_neq(if ui.hint.is_empty() { Visibility::Hidden } else { Visibility::Inherited });
    rate.0 = match ui.rate {
        Some((hz, room)) => {
            let hz = if hz < 1e5 { crate::parts::si((hz / 10.0).round() * 10.0, "Hz") } else { format!("{:.2} MHz", hz / 1e6) };
            format!("{}sim {hz}  {:.0}x headroom", ui.pace, room.min(999.0))
        },
        None => String::new(),
    };
    if let Ok(mut t) = texts.get_mut(kids[0]) {
        t.0 = ui.label.clone();
    }
}
