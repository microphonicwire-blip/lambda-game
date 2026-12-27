//! how the interface looks: black, white, straight edges

use bevy::prelude::*;
use bevy::text::FontSize;

pub const FACE: &[u8] = include_bytes!("../assets/fonts/IBMPlexSans-Medium.ttf");

/// bar at the top and line at the bottom
pub const TOP: f32 = 36.0;
pub const FOOT: f32 = 26.0;

pub const INK: Color = Color::srgb(0.95, 0.95, 0.95);
pub const DIM: Color = Color::srgb(0.6, 0.6, 0.6);
pub const BACK: Color = Color::srgb(0.035, 0.035, 0.035);
/// boxes on top of that
pub const FIELD: Color = Color::srgb(0.085, 0.085, 0.085);
pub const HOVER: Color = Color::srgb(0.17, 0.17, 0.17);
pub const LINE: Color = Color::srgb(0.22, 0.22, 0.22);
/// picked things are white with black text
pub const PICK: Color = Color::srgb(0.95, 0.95, 0.95);
pub const DARK: Color = Color::srgb(0.03, 0.03, 0.03);
pub const ROUND: f32 = 2.0;

pub fn font(f: &Handle<Font>, size: f32) -> TextFont {
    TextFont { font: f.clone().into(), font_size: FontSize::Px(size), ..default() }
}

/// box with a thin line around it
pub fn sheet(node: Node) -> impl Bundle {
    (
        Node { border: UiRect::all(px(1)), border_radius: BorderRadius::all(px(ROUND)), ..node },
        BackgroundColor(BACK),
        BorderColor::all(LINE),
    )
}

/// text on something thats picked or not
pub fn on(picked: bool) -> Color {
    if picked { DARK } else { INK }
}
