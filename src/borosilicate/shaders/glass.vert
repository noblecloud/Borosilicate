#version 450
layout(location = 0) out vec2 vPx;
layout(std140, binding = 0) uniform GlassUniforms {
    vec4 uView;       // xy: framebuffer size (device px), z: 1 when NDC y points down
    vec4 uCard;       // left, top, width, height (device px)
    vec4 uShape;      // glass/frost: corner radius (device px), squircle 0/1; group: capture rect origin xy, inverse size zw; capture: source viewport size xy, box taps z
    vec4 uLens;       // depth share, bend, zoom, group capture scale
    vec4 uSplit;      // dispersion, middle dispersion, saturate, blur share
    vec4 uTint;       // rgb, amount
    vec4 uLook;       // haze, shine, light x, light y
    vec4 uExtra;      // blur-rim, blur-falloff, vibrancy, edge-bleed
    vec4 uFill;       // fill rim colour rgb, amount
    vec4 uFrost;      // blur share of the short side, shine, rim gain, highlight colour bias
    vec4 uFace;       // face transfer: white, black, saturation, fill alpha
    vec4 uFaceFill;   // face fill rgb, max luminance (0 off)
    vec4 uBlurFill;   // blur fill radius share, lighten, darken, normal
    vec4 uHighlight;  // directional rim amount, spread (radians), height, offset
    vec4 uShadow;     // drop shadow: offset x, offset y, size share, alpha
    vec4 uRing;       // ring shadow: width share, blur share, offset x, offset y
    vec4 uRingAlpha;  // ring shadow: alpha, mask (1 inside), unused, unused
    vec4 uDepthA;     // depth blur: radius share, knot 0, knot 1, knot 2
    vec4 uDepthB;     // depth blur: knot 3, width 0, width 1, width 2
    vec4 uDepthC;     // depth blur: width 3, unused, unused, unused
    vec4 uRimDisp;    // rim-only dispersion: displacement share, band width share, unused, unused
    vec4 uHighlightAngle; // highlight direction x, y, 1 when an explicit angle is set, unused
    float uFlip;      // 1: the texture is stored bottom up (OpenGL framebuffer)
    float uShort;     // shortest side of the smallest member (device px)
    int uCount;       // members in a merged group (1..8)
    float uSquircle;  // 1 when any member uses squircle corners
    float uSnell[257]; // std140: one float per 16-byte slot
    float uK[64];      // per-pair smooth-min width, indexed i * 8 + j
    vec4 uRects[8];    // member: left, top, width, height (device px)
    vec4 uRadii[8];    // member: sharp radius, bevel turn radius, squircle flag, unused
    vec4 uAdapt;      // adaptive look: tone mix (0 light, 1 dark), labels (0 dark, 1 light), veil, clear dim
    vec4 uAdaptExtra; // adaptive flags: active, clear kind, clear frost blur share, group tint fade (device px)
    vec4 uTints[8];   // member tint: rgb, amount (merged groups)
} gu;
layout(binding = 1) uniform sampler2D uGround;
void main() {
    vec2 q = vec2((gl_VertexIndex << 1) & 2, gl_VertexIndex & 2);
    vPx = q * gu.uView.xy;
    float y = (1.0 - q.y * 2.0) * (gu.uView.z > 0.5 ? -1.0 : 1.0);
    gl_Position = vec4(q.x * 2.0 - 1.0, y, 0.0, 1.0);
}
