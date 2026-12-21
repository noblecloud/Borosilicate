#version 450
layout(std140, binding = 0) uniform GlassUniforms {
    vec4 uView;       // xy: framebuffer size (device px), z: 1 when NDC y points down
    vec4 uCard;       // left, top, width, height (device px)
    vec4 uShape;      // corner radius (device px), squircle 0/1, unused, unused
    vec4 uLens;       // depth share, bend, zoom, unused
    vec4 uSplit;      // dispersion, middle dispersion, saturate, blur share
    vec4 uTint;       // rgb, amount
    vec4 uLook;       // haze, shine, light x, light y
    vec4 uExtra;      // blur-rim, blur-falloff, vibrancy, edge-bleed
    vec4 uFill;       // fill rim colour rgb, amount
    vec4 uFrost;      // blur share of the short side, shine, unused, unused
    float uFlip;      // 1: the texture is stored bottom up (OpenGL framebuffer)
    float uShort;     // shortest side of the smallest member (device px)
    int uCount;       // members in a merged group (1..8)
    float uSquircle;  // 1 when any member uses squircle corners
    float uSnell[257]; // std140: one float per 16-byte slot
    float uK[64];      // per-pair smooth-min width, indexed i * 8 + j
    vec4 uRects[8];    // member: left, top, width, height (device px)
    vec4 uRadii[8];    // member: sharp radius, bevel turn radius, squircle flag, unused
} gu;
layout(binding = 1) uniform sampler2D uSource;
layout(location = 0) in vec2 vPx;
layout(location = 0) out vec4 color;

// 13-tap dual-filter downsample in source pixels: the centre, a four-tap inner ring at one texel, the axis
// taps near the footprint edge and the four outer corners (weights sum to one). A bilinear tap covers a 2x2
// source block, so each output texel is a smooth tent-like filter of the level above rather than a box.
vec3 down13(sampler2D src, vec2 uv, vec2 texel) {
    vec3 a = textureLod(src, uv + vec2(-2.0, -2.0) * texel, 0.0).rgb;
    vec3 b = textureLod(src, uv + vec2( 0.0, -2.0) * texel, 0.0).rgb;
    vec3 c = textureLod(src, uv + vec2( 2.0, -2.0) * texel, 0.0).rgb;
    vec3 d = textureLod(src, uv + vec2(-2.0,  0.0) * texel, 0.0).rgb;
    vec3 e = textureLod(src, uv, 0.0).rgb;
    vec3 f = textureLod(src, uv + vec2( 2.0,  0.0) * texel, 0.0).rgb;
    vec3 g = textureLod(src, uv + vec2(-2.0,  2.0) * texel, 0.0).rgb;
    vec3 h = textureLod(src, uv + vec2( 0.0,  2.0) * texel, 0.0).rgb;
    vec3 i = textureLod(src, uv + vec2( 2.0,  2.0) * texel, 0.0).rgb;
    vec3 j = textureLod(src, uv + vec2(-1.0, -1.0) * texel, 0.0).rgb;
    vec3 k = textureLod(src, uv + vec2( 1.0, -1.0) * texel, 0.0).rgb;
    vec3 l = textureLod(src, uv + vec2(-1.0,  1.0) * texel, 0.0).rgb;
    vec3 m = textureLod(src, uv + vec2( 1.0,  1.0) * texel, 0.0).rgb;
    vec3 sum = e * 0.125 + (a + c + g + i) * 0.03125 + (b + d + f + h) * 0.0625 + (j + k + l + m) * 0.125;
    return sum;
}

void main() {
    vec2 uv = vPx / gu.uView.xy;
    if (gu.uFlip > 0.5) uv.y = 1.0 - uv.y;
    vec2 texel = 1.0 / max(gu.uCard.xy, vec2(1.0));   // uCard.xy carries the source level's size
    color = vec4(down13(uSource, uv, texel), 1.0);
}
