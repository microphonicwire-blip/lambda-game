// sprayed copper. uv.x is millimetres along the trace, uv.y goes -1 to 1 across it

import bevy_pbr::render::{
    forward_io::{VertexOutput, FragmentOutput},
    pbr_fragment::pbr_input_from_standard_material,
    pbr_functions::{apply_pbr_lighting, main_pass_post_lighting_processing},
};

struct Copper {
    // how far its sprayed, how wet it still is, heat, highlight
    state: vec4<f32>,
}

@group(constants::MATERIAL_BIND_GROUP) @binding(100) var<uniform> copper: Copper;

fn hash(p: vec2<f32>) -> f32 {
    let q = fract(p * vec2(0.1031, 0.1137));
    let r = q + dot(q, q.yx + 33.33);
    return fract((r.x + r.y) * r.x);
}

@fragment
fn fragment(in: VertexOutput, @builtin(front_facing) is_front: bool) -> FragmentOutput {
    let left = copper.state.x - in.uv.x;
    // ragged where the spray is right now
    let rag = hash(floor(in.world_position.xz * 9.0)) * 0.5;
    if left < rag {
        discard;
    }
    var pbr = pbr_input_from_standard_material(in, is_front);
    let px = max(length(fwidth(in.world_position.xz)), 1e-5);
    let fine = clamp(1.0 - px * 6.0, 0.0, 1.0);

    // tiny particles, smooth while wet
    let wet = copper.state.y * exp(-max(left, 0.0) * 0.06);
    let cell = floor(in.world_position.xz * 22.0);
    let grain = vec2(hash(cell), hash(cell + 71.7)) - 0.5;
    pbr.N = normalize(pbr.N + vec3(grain.x, 0.0, grain.y) * 0.16 * fine * (1.0 - wet));
    pbr.material.perceptual_roughness = mix(pbr.material.perceptual_roughness + grain.x * 0.12 * fine, 0.07, wet);
    let tone = 1.0 + (hash(cell + 13.1) - 0.5) * 0.14 * fine;
    pbr.material.base_color = vec4(pbr.material.base_color.rgb * tone, 1.0);

    // too much current: dull red, then orange
    let heat = copper.state.z;
    pbr.material.base_color = vec4(mix(pbr.material.base_color.rgb, vec3(0.16, 0.07, 0.05), heat * 0.7), 1.0);

    var out: FragmentOutput;
    out.color = apply_pbr_lighting(pbr);
    let glow = vec3(1.0, 0.22 * heat, 0.02) * heat * heat * 5.0;
    let light = copper.state.w * vec3(0.5, 0.42, 0.34);
    out.color = vec4(out.color.rgb + glow + light, 1.0);
    out.color = main_pass_post_lighting_processing(pbr, out.color);
    return out;
}
