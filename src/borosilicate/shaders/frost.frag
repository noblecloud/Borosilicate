#version 450
layout(std140, binding = 0) uniform GlassUniforms {
    vec4 uView;       // xy: framebuffer size (device px), z: 1 when NDC y points down
    vec4 uCard;       // left, top, width, height (device px)
    vec4 uShape;      // corner radius (device px), squircle 0/1, unused, unused
    vec4 uLens;       // depth share, bend, zoom, highlight colour bias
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

float boxDistance(vec2 f, vec2 half_, float r, float squircle) {
    vec2 q = abs(f) - half_ + r;
    vec2 m = max(q, 0.0);
    float sq = (squircle > 0.5 && r < min(half_.x, half_.y)) ? 1.0 : 0.0;  // r >= half the short side: circle/capsule
    float outer = sq > 0.5 ? sqrt(sqrt(m.x * m.x * m.x * m.x + m.y * m.y * m.y * m.y)) : length(m);
    return outer + min(max(q.x, q.y), 0.0) - r;
}

vec3 groundAt(vec2 s, float lod) {
    vec2 uv = s / gu.uView.xy;
    if (gu.uFlip > 0.5) uv.y = 1.0 - uv.y;
    return textureLod(uGround, uv, lod).rgb;
}
const vec3 LUMA = vec3(0.2126, 0.7152, 0.0722);

// 13 taps over textureLod: the centre, six on a ring at half the radius and six on the rim of the disc, the outer ring
// turned 30 degrees so the taps do not line up. `r` is the disc radius in device px; the mip level follows it, so a wide
// blur reads a coarse level (trilinear, so a fractional level is smooth) and costs the same 13 reads.
vec3 blur13(vec2 s, float r, float lod) {
    const float W0 = 3.0, W1 = 2.0, W2 = 1.0;
    vec3 sum = W0 * groundAt(s, lod);
    for (int i = 0; i < 6; i++) {
        float a = float(i) * 1.0471976;
        vec2 d = vec2(cos(a), sin(a));
        vec2 d2 = vec2(cos(a + 0.5235988), sin(a + 0.5235988));
        sum += W1 * groundAt(s + d * (0.5 * r), lod) + W2 * groundAt(s + d2 * r, lod);
    }
    return sum / (W0 + 6.0 * W1 + 6.0 * W2);
}

// decoupled luma/chroma (Rec.709): the luma takes a gentle S curve, the chroma a gain, so colours get richer without the pane getting brighter
vec3 vibrant(vec3 c, float v) {
    if (v <= 0.0) return c;
    float y = dot(c, LUMA);
    vec3 chroma = c - vec3(y);
    float y2 = mix(y, smoothstep(0.0, 1.0, y), 0.5 * v);
    return clamp(vec3(y2) + chroma * (1.0 + 1.2 * v), 0.0, 1.0);
}


float bevelHeight(float d, float depth) {
    float r = max(1.0, floor(max(1.5, depth * 0.22)));
    float sigma = sqrt(r * (r + 1.0));
    float acc = 0.0;
    float wsum = 0.0;
    for (int i = -4; i <= 4; i++) {
        float z = float(i) * 0.6;
        float w = exp(-0.5 * z * z);
        acc += w * clamp(-(d + sigma * z) / depth, 0.0, 1.0);
        wsum += w;
    }
    return acc / wsum;
}

float gaussianShadowFalloff(float z) {
    float c = clamp(z, -2.0, 2.0);
    float z2 = c * c;
    float poly = (((-0.0005269 * z2 + 0.0076296) * z2 - 0.0482727) * z2 + 0.1836938) * z2 - 0.565899;
    return clamp(0.5 + c * poly, 0.0, 1.0);
}

float depthBlurWidth(float d) {
    float k0 = gu.uDepthA.y, k1 = gu.uDepthA.z, k2 = gu.uDepthA.w, k3 = gu.uDepthB.x;
    float w0 = gu.uDepthB.y, w1 = gu.uDepthB.z, w2 = gu.uDepthB.w, w3 = gu.uDepthC.x;
    float r0 = clamp((d - k0) / max(k1 - k0, 1e-6), 0.0, 1.0);
    float r1 = clamp((d - k1) / max(k2 - k1, 1e-6), 0.0, 1.0);
    float r2 = clamp((d - k2) / max(k3 - k2, 1e-6), 0.0, 1.0);
    return w0 - (w0 - w1) * r0 - (w1 - w2) * r1 - (w2 - w3) * r2;
}


// model.py's frost: the ground blurred (a box of radius blur * short side), mixed with the tint, a little more
// contrast, then a bright line hugging the rim that is strongest at the top. The blur is a 3x3 gaussian of taps over a
// mip level of about half the box width, so it is smooth and costs nine reads.
void main() {
    vec2 px = vPx;
    vec3 tint = gu.uTint.rgb;
    float tintAmount = gu.uTint.a;
    float blurShare = gu.uFrost.x;
    if (gu.uAdaptExtra.x > 0.5) {
        float toneMix = clamp(gu.uAdapt.x, 0.0, 1.0);
        float labels = clamp(gu.uAdapt.y, 0.0, 1.0);
        float veil = clamp(gu.uAdapt.z, 0.0, 1.0);
        float dim = clamp(gu.uAdapt.w, 0.0, 1.0);
        vec3 darkTint = vec3(0.055, 0.055, 0.086);
        vec3 lightTint = vec3(0.94, 0.95, 0.97);
        if (gu.uAdaptExtra.y > 0.5) {
            if (dim > 0.0) {
                tint = tint * (1.0 - dim);
                tintAmount = min(1.0, tintAmount + dim);
            }
            blurShare = max(blurShare, gu.uAdaptExtra.z);
        } else {
            if (toneMix > 0.0) {
                tint = mix(tint, darkTint, toneMix);
                tintAmount = tintAmount + toneMix * max(0.0, 0.30 - tintAmount);
            }
            if (veil > 0.0) {
                vec3 pole = labels >= 0.5 ? darkTint : lightTint;
                tint = mix(tint, pole, veil);
                tintAmount = min(1.0, tintAmount + 0.5 * veil);
            }
        }
    }
    vec2 half_ = gu.uCard.zw * 0.5;
    vec2 f = px - gu.uCard.xy - half_;
    float shortSide = min(gu.uCard.z, gu.uCard.w);
    float rad = min(gu.uShape.x, shortSide * 0.5);
    float sharpRad = gu.uShape.y > 0.5 ? min(rad * 1.25, shortSide * 0.5) : rad;
    float sdf = boxDistance(f, half_, sharpRad, gu.uShape.y);
    float cover = clamp(0.5 - sdf, 0.0, 1.0);
    float shadowA = 0.0;
    float ringW = 0.0;
    if (gu.uShadow.w > 0.0) {
        vec2 shOff = vec2(gu.uShadow.x, gu.uShadow.y) * shortSide;
        float shSdf = boxDistance(f - shOff, half_, sharpRad, gu.uShape.y);
        float sizePx = max(gu.uShadow.z * shortSide, 0.5);
        shadowA = clamp(gu.uShadow.w * gaussianShadowFalloff(shSdf / sizePx), 0.0, 1.0);
    }
    if (gu.uRingAlpha.x > 0.0) {
        vec2 rOff = vec2(gu.uRing.z, gu.uRing.w) * shortSide;
        float rSdf = boxDistance(f - rOff, half_, sharpRad, gu.uShape.y);
        float blurPx = max(gu.uRing.y * shortSide, 0.5);
        float r0 = rSdf / blurPx;
        float r1 = r0 + gu.uRing.x * shortSide / blurPx;
        float band = clamp(gaussianShadowFalloff(r0 * 0.70710678) - gaussianShadowFalloff(r1 * 0.70710678), 0.0, 1.0);
        ringW = clamp(gu.uRingAlpha.x * band, 0.0, 1.0);
    }
    if (cover <= 0.0) {
        float ext = shadowA;
        if (gu.uRingAlpha.x > 0.0 && gu.uRingAlpha.y < 0.5) ext = clamp(ext + ringW * (1.0 - ext), 0.0, 1.0);
        if (ext <= 0.0) discard;
        color = vec4(0.0, 0.0, 0.0, ext);
        return;
    }

    float rimW = exp(min(sdf, 0.0) / max(1.0, gu.uExtra.y * shortSide));
    float width = max(1.0, 2.0 * blurShare * shortSide + 1.0 + gu.uExtra.x * 0.1 * shortSide * rimW);   // the CPU box blur's width, wider toward the rim with blur-rim
    float lod = max(0.0, log2(width) - 2.0);
    vec3 blurred = vibrant(blur13(px, width * 0.35, lod), gu.uExtra.z);
    if (gu.uDepthA.x > 0.0) {
        float eff = depthBlurWidth(max(-sdf, 0.0) / shortSide);
        float deepWidth = max(1.0, 2.0 * (blurShare + gu.uDepthA.x) * shortSide + 1.0 + gu.uExtra.x * 0.1 * shortSide * rimW);
        float deepLod = max(0.0, log2(deepWidth) - 2.0);
        vec3 deep = vibrant(blur13(px, deepWidth * 0.35, deepLod), gu.uExtra.z);
        blurred = mix(blurred, deep, eff);
    }
    vec3 outc = mix(blurred, tint, tintAmount);
    outc = 1.12 * (outc - 0.5) + 0.53;
    if (gu.uFace.x != 1.0 || gu.uFace.y != 0.0 || gu.uFace.z != 1.0 || gu.uFace.w > 0.0) {
        float y = dot(outc, LUMA);
        outc = clamp(vec3((gu.uFace.x - gu.uFace.y) * y + gu.uFace.y) + gu.uFace.z * (outc - vec3(y)), 0.0, 1.0);
        if (gu.uFace.w > 0.0) outc = mix(outc, gu.uFaceFill.rgb, clamp(gu.uFace.w, 0.0, 1.0));
    }
    if (gu.uFaceFill.a > 0.0) {
        float y = dot(outc, LUMA);
        if (y > 0.0) outc *= min(1.0, gu.uFaceFill.a / y);
    }
    float inside = -min(sdf, 0.0);
    float rim = exp(-inside / (0.008 * shortSide));
    float top = clamp(0.5 - f.y / gu.uCard.w, 0.0, 1.0);
    outc += rim * (0.18 + 0.30 * top) * gu.uFrost.y * gu.uFrost.z;
    if (gu.uRingAlpha.x > 0.0) {
        float rw = clamp(ringW * (gu.uRingAlpha.y > 0.5 ? cover : 1.0), 0.0, 1.0);
        outc = mix(outc, vec3(0.0), rw);
    }
    color = vec4(clamp(outc, 0.0, 1.0), cover);
}
