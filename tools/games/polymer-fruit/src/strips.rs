//! rings around every hole thats connected to the one under the mouse, through the board and the wires

use crate::bench::Lead;
use crate::board::{Hole, NETS, TOP, over_board};
use crate::edit::{Hand, Hover, Placed, Ptr, Target};
use crate::parts::{Kind, Kit};
use crate::settings::Settings;
use crate::shapes::Geo;
use bevy::prelude::*;

#[derive(Component)]
pub struct Rings;

pub fn setup(mut c: Commands, mut kit: Kit) {
    let mat = kit.mats.add(StandardMaterial { base_color: Color::BLACK, emissive: LinearRgba::rgb(1.0, 0.42, 0.04) * 420.0, ..default() });
    c.spawn((Rings, kit.solid(Geo::default(), &mat), Visibility::Hidden, bevy::light::NotShadowCaster, bevy::camera::visibility::NoFrustumCulling));
}

/// every net you can reach over wires, itself too
pub fn reach(from: usize, wires: &[(usize, usize)]) -> [bool; NETS] {
    let mut on = [false; NETS];
    on[from] = true;
    loop {
        let mut grew = false;
        for &(a, b) in wires {
            if on[a] != on[b] {
                (on[a], on[b]) = (true, true);
                grew = true;
            }
        }
        if !grew {
            return on;
        }
    }
}

pub fn show(
    ptr: Res<Ptr>,
    hover: Res<Hover>,
    hand: Res<Hand>,
    set: Res<Settings>,
    placed: Query<&Placed>,
    leads: Query<&Lead>,
    rings: Single<(&Mesh3d, &mut Visibility), With<Rings>>,
    mut meshes: ResMut<Assets<Mesh>>,
    mut last: Local<Vec<bool>>,
) {
    let (mesh, mut vis) = rings.into_inner();
    let under = match hover.hit {
        _ if !set.strips || ptr.ray.is_none() || hand.dial.is_some() => None,
        Some((e, Target::Part, _)) => placed.get(e).ok().filter(|p| matches!(p.kind, Kind::Wire(_))).map(|p| p.holes[0]),
        Some((_, Target::Lead(i), _)) => leads.iter().find(|l| l.idx == i).and_then(|l| l.hole),
        Some(_) => None,
        None => ptr.on_plane(TOP).filter(|p| over_board(*p)).and_then(|p| Hole::near(p, 1.5)),
    };
    let Some(hole) = under else {
        vis.set_if_neq(Visibility::Hidden);
        return;
    };
    let wires: Vec<_> = placed.iter().filter(|p| matches!(p.kind, Kind::Wire(_))).map(|p| (p.holes[0].net(), p.holes[1].net())).collect();
    let on = reach(hole.net(), &wires).to_vec();
    if on != *last {
        let mut g = Geo::default();
        for h in Hole::all().filter(|h| on[h.net()]) {
            let p = h.pos();
            g.add(Geo::lathe(&[(0.88, 0.0), (1.12, 0.0), (1.12, 0.07), (0.88, 0.07), (0.88, 0.0)], 16).at(p.x, TOP + 0.03, p.y));
        }
        if let Some(mut m) = meshes.get_mut(&mesh.0) {
            *m = g.mesh();
        }
        *last = on;
    }
    vis.set_if_neq(Visibility::Inherited);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn follows_wires() {
        let net = |s: &str| Hole::parse(s).unwrap().net();
        let w = [(net("a5"), net("top+3")), (net("j9"), net("c5")), (net("a20"), net("a30"))];
        let on = reach(net("f9"), &w);
        assert!(on[net("top+40")] && on[net("e5")]);
        assert!(!on[net("a20")] && !on[net("f5")]);
        assert_eq!(on.iter().filter(|b| **b).count(), 3);
    }
}
