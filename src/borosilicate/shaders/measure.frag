#version 450
layout(std140, binding = 0) uniform GlassUniforms {
    vec4 uView;       // xy: framebuffer size (device px), z: 1 when NDC y points down
    vec4 uCard;       // left, top, width, height (device px)
    vec4 uShape;      // glass/frost: corner radius, squircle; group: capture rect origin xy, inverse size zw; capture: source viewport size xy, taps z
    vec4 uLens;       // depth share, bend, zoom, capture scale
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
layout(location = 0) in vec2 vPx;
layout(location = 0) out vec4 color;

const vec3 LUMA = vec3(0.2126, 0.7152, 0.0722);
const int GRID = 16;

// One texel per measured pane: mean luma, contrast (twice the standard deviation), bright share
// (luma 0.6 or more) and fine detail (luma steps `uShape.x` device px apart, doubled), all in 0..1.
// The pane rect is uCard (left, top, width, height, device px) in the scene texture's pixel space.
vec3 sceneAt(vec2 s) {
    vec2 uv = s / gu.uView.xy;
    if (gu.uFlip > 0.5) uv.y = 1.0 - uv.y;
    return textureLod(uGround, uv, 0.0).rgb;
}

float cellJitter(float ix, float iy) {
    float h = sin(ix * 12.9898 + iy * 78.233) * 43758.5453;
    return fract(h);
}

void main() {
    vec2 origin = gu.uCard.xy;
    vec2 size = max(gu.uCard.zw, vec2(1.0));
    vec2 stepPx = size / float(GRID);
    vec2 detailPx = vec2(max(gu.uShape.x, 0.5), 0.0);
    float sum = 0.0;
    float squares = 0.0;
    float bright = 0.0;
    float detail = 0.0;
    for (int y = 0; y < GRID; y++) {
        for (int x = 0; x < GRID; x++) {
            vec2 cell = vec2(float(x), float(y));
            vec2 jitter = vec2(cellJitter(cell.x + 0.5, cell.y + 0.5),
                               cellJitter(cell.x + 0.5, cell.y + 0.5 + 31.7));
            vec2 s = origin + (cell + jitter) * stepPx;
            float l = dot(sceneAt(s), LUMA);
            float across = dot(sceneAt(s + detailPx), LUMA);
            float down = dot(sceneAt(s + detailPx.yx), LUMA);
            detail += abs(across - l) + abs(down - l);
            sum += l;
            squares += l * l;
            bright += step(0.6, l);
        }
    }
    float n = float(GRID * GRID);
    float mean = sum / n;
    float deviation = sqrt(max(squares / n - mean * mean, 0.0));
    color = vec4(mean, min(2.0 * deviation, 1.0), bright / n, min(detail / n * 2.0, 1.0));
}
