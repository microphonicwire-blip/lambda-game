#![allow(clippy::too_many_arguments, clippy::type_complexity)]
#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]

mod bench;
mod chip;
mod dial;
mod edit;
mod editor;
mod find;
mod flow;
mod gadgets;
mod gerber;
mod grain;
mod hints;
mod job;
mod label;
mod laptop;
mod live;
mod look;
mod menu;
mod meter;
mod models;
mod oled;
mod panels;
mod parts;
mod play;
mod probe;
mod saves;
mod saw;
mod scope;
mod script;
mod serial;
mod silk;
mod shapes;
mod slab;
mod sound;
mod stencil;
mod tools;
mod ui;

use bevy::prelude::*;

#[derive(Resource, Clone, Copy, PartialEq, Debug, Default)]
pub enum Mode {
    #[default]
    Edit,
    Play,
}

#[derive(Resource, Clone, Copy, PartialEq, Debug, Default)]
pub enum Screen {
    #[default]
    Menu,
    Bench,
}

/// 1 is fully black, eases back to 0 on its own once the bench is up
#[derive(Resource, Default)]
pub struct Fade {
    pub a: f32,
}


/// text on screen
#[derive(Resource, Default, PartialEq)]
pub struct Ui {
    pub hint: String,
    pub label: String,
    /// sim steps per second and headroom
    pub rate: Option<(f64, f64)>,
}

#[derive(Component)]
struct Hint;
#[derive(Component)]
struct Label;
#[derive(Component)]
struct Rate;
#[derive(Component)]
struct Black;

fn main() {
    let mut app = App::new();
    app.add_plugins(DefaultPlugins.set(WindowPlugin {
        primary_window: Some(Window {
            title: "foodsafe curium".into(),
            resolution: script::window_size(),
            // the top bar needs this much
            resize_constraints: bevy::window::WindowResizeConstraints { min_width: 960.0, min_height: 540.0, ..default() },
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
    .init_resource::<job::Desk>()
    .init_resource::<find::Find>()
    .init_resource::<saw::Saw>()
    .init_resource::<tools::Tool>()
    .init_resource::<tools::Ask>()
    .init_resource::<tools::Lit>()
    .init_resource::<tools::Drill>()
    .init_resource::<tools::Spray>()
    .init_resource::<tools::Snip>()
    .init_resource::<slab::Shown>()
    .init_resource::<play::Heat>()
    .init_resource::<laptop::Laptop>()
    .init_resource::<laptop::UsbDrag>()
    .init_resource::<stencil::Stencil>()
    .init_resource::<meter::Meter>()
    .init_resource::<scope::Bench>()
    .init_resource::<edit::Ptr>()
    .insert_resource(panels::Settings::load())
    .init_resource::<panels::Open>()
    .init_resource::<slab::Xray>()
    .init_resource::<flow::Flow>()
    .init_resource::<label::Writing>()
    .init_resource::<edit::Hover>()
    .init_resource::<edit::Hand>()
    .init_resource::<play::Bridge>()
    .add_message::<sound::Sfx>()
    .add_plugins((slab::plugin, script::plugin))
    .add_systems(PreStartup, |mut c: Commands, mut m: ResMut<Assets<StandardMaterial>>, mut i: ResMut<Assets<Image>>| {
        c.insert_resource(look::Look::new(&mut m, &mut i));
    })
    .add_systems(Startup, (bench::setup, slab::setup, saw::setup, tools::setup, tools::hud, sound::setup, menu::setup, menu::hud, hud, dial::setup, laptop::setup, meter::setup, scope::setup))
    .add_systems(
        Update,
        (
            (edit::read_input, edit::read_keys, panels::run.run_if(dial::closed), scope::cover, panels::apply).chain(),
            (menu::build, menu::run, scope::hide).chain().run_if(resource_equals(Screen::Menu)),
            saves::load,
            (
                (laptop::run, find::run.run_if(dial::closed), stencil::run.run_if(dial::closed), dial::run).chain(),
                (label::write, tools::choose.run_if(dial::closed), slab::see, edit::hover, edit::switch_mode.run_if(dial::closed), edit::drag_belt, edit::knobs, scope::knobs, laptop::drag_usb).chain(),
                (saw::run, edit::type_value, bench::restock, edit::undo, slab::flip, scope::drag, edit::edit).chain(),
                (stencil::place, meter::run, tools::drill, tools::spray, label::fill, tools::iron, tools::snips).chain(),
                (slab::sync, slab::pose, edit::seat, edit::tosses, slab::joints, slab::copper, slab::xray, slab::grid, slab::marks).chain(),
                (play::start_stop, laptop::ports, play::interact, laptop::sync, play::show, play::show_more, play::show_screens, play::melt, flow::show).chain(),
                (live::gadgets, live::guards, live::rgbs, live::cook, live::fuses, slab::remember).chain(),
                (bench::camera, bench::rig, bench::conveyor, bench::aim_leads, bench::leads, laptop::cables, scope::sync, scope::cables, scope::show, meter::show, bench::switch, bench::psu_display).chain(),
                (stencil::tags, tools::scraps, edit::puffs, hints::hints, saves::autosave, menu::leave).chain(),
            )
                .chain()
                .run_if(resource_equals(Screen::Bench)),
            (menu::draw, menu::draw_name, menu::draw_bar, draw_hud, panels::draw, tools::draw_bar, dial::draw, stencil::draw, meter::draw, laptop::draw, draw_fade, sound::play).chain(),
        )
            .chain(),
    )
    .add_systems(Last, saves::save_on_exit)
    .run();
}

fn hud(mut c: Commands, mut fonts: ResMut<Assets<Font>>) {
    let face = fonts.add(Font::from_bytes(ui::FACE.to_vec()));
    // line at the bottom, whats next on the left and numbers on the right
    c.spawn((
        Node {
            width: percent(100),
            height: px(ui::FOOT),
            bottom: px(0),
            padding: UiRect::axes(px(16), px(0)),
            position_type: PositionType::Absolute,
            align_items: AlignItems::Center,
            justify_content: JustifyContent::SpaceBetween,
            border: UiRect::top(px(1)),
            ..default()
        },
        BackgroundColor(ui::BACK),
        BorderColor::all(ui::LINE),
    ))
    .with_children(|c| {
        c.spawn((Hint, Text::default(), ui::font(&face, 13.0), TextColor(ui::INK)));
        c.spawn((Rate, Text::default(), ui::font(&face, 13.0), TextColor(ui::DIM)));
    });
    c.spawn((
        Label,
        ui::sheet(Node { position_type: PositionType::Absolute, padding: UiRect::axes(px(9), px(5)), ..default() }),
        Visibility::Hidden,
        GlobalZIndex(5),
    ))
    .with_child((Text::default(), ui::font(&face, 13.0), TextColor(ui::INK)));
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
    leaving: Res<menu::Leaving>,
    mut black: Single<&mut BackgroundColor, With<Black>>,
) {
    black.set_if_neq(BackgroundColor(Color::BLACK.with_alpha(fade.a)));
    if !leaving.0 {
        fade.a = (fade.a - time.delta_secs() / 0.4).max(0.0);
    }
}

fn draw_hud(
    ui: Res<Ui>,
    ptr: Res<edit::Ptr>,
    window: Single<&Window>,
    (time, settings): (Res<Time<Real>>, Res<panels::Settings>),
    mut smooth: Local<(f32, u32)>,
    mut hint: Single<&mut Text, (With<Hint>, Without<Rate>)>,
    mut rate: Single<&mut Text, (With<Rate>, Without<Hint>)>,
    label: Single<(&mut Node, &mut Visibility, &Children), With<Label>>,
    mut texts: Query<&mut Text, (Without<Hint>, Without<Rate>)>,
) {
    let (mut node, mut vis, kids) = label.into_inner();
    vis.set_if_neq(if ui.label.is_empty() || ptr.ray.is_none() { Visibility::Hidden } else { Visibility::Inherited });
    // flip to the left side near the right edge
    if ptr.pos.x > window.width() - 210.0 {
        (node.left, node.right) = (Val::Auto, px(window.width() - ptr.pos.x + 18.0));
    } else {
        (node.left, node.right) = (px(ptr.pos.x + 20.0), Val::Auto);
    }
    node.top = px((ptr.pos.y + 16.0).min(window.height() - 46.0 - 18.0 * ui.label.lines().count() as f32).max(0.0));
    let dt = time.delta_secs();
    smooth.0 += (dt - smooth.0) * 0.05;
    let fps = if settings.fps { (1.0 / smooth.0.max(1e-4)).round() as u32 } else { 0 };
    if !ui.is_changed() && (fps == smooth.1 || time.elapsed_secs().fract() > dt * 4.0) {
        return;
    }
    smooth.1 = fps;
    hint.0 = ui.hint.clone();
    let sim = ui.rate.map(|(hz, room)| format!("sim {:.2} MHz, {room:.0}x headroom", hz / 1e6));
    let fps = (fps > 0).then(|| format!("{fps} fps"));
    rate.0 = sim.into_iter().chain(fps).collect::<Vec<_>>().join("    ");
    if let Ok(mut t) = texts.get_mut(kids[0]) {
        t.0 = ui.label.clone();
    }
}
