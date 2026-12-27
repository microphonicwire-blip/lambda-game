//! how every window, button and label looks. black, white and thin lines

use bevy::prelude::*;

pub const FONT: &[u8] = include_bytes!("../assets/fonts/IBMPlexSans-Medium.ttf");

pub const BACK: Color = Color::srgb(0.035, 0.035, 0.035);
/// buttons and rows
pub const FACE: Color = Color::srgb(0.1, 0.1, 0.1);
pub const HOVER: Color = Color::srgb(0.2, 0.2, 0.2);
pub const EDGE: Color = Color::srgb(0.26, 0.26, 0.26);
pub const INK: Color = Color::srgb(0.94, 0.94, 0.94);
pub const DIM: Color = Color::srgb(0.58, 0.58, 0.58);
/// whatever is picked or most important
pub const ON: Color = Color::srgb(0.94, 0.94, 0.94);
/// only for things that went wrong
pub const BAD: Color = Color::srgb(0.95, 0.36, 0.32);

/// text colour that can be read on this
pub fn ink_on(back: Color) -> Color {
    if back.alpha() > 0.5 && back.luminance() > 0.3 { Color::BLACK } else { INK }
}

/// background and a thin line around it, the node needs a 1px border
pub fn framed(back: Color) -> (BackgroundColor, BorderColor) {
    (BackgroundColor(back), BorderColor::all(EDGE))
}

pub fn line() -> UiRect {
    UiRect::all(px(1))
}
