#version 450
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
    float uFlip;      // 1: the texture is stored bottom up (OpenGL framebuffer)
    float uShort;     // shortest side of the smallest member (device px)
    int uCount;       // members in a merged group (1..8)
    float uSquircle;  // 1 when any member uses squircle corners
    float uSnell[257]; // std140: one float per 16-byte slot
    float uK[64];      // per-pair smooth-min width, indexed i * 8 + j
    vec4 uRects[8];    // member: left, top, width, height (device px)
    vec4 uRadii[8];    // member: sharp radius, bevel turn radius, squircle flag, unused
    vec4 uAdapt;      // adaptive look: tone mix (0 light, 1 dark), labels (0 dark, 1 light), veil, clear dim
    vec4 uAdaptExtra; // adaptive flags: active, clear kind, clear frost blur share, unused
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
    // The capture texture covers the rect (origin uShape.xy, size 1 / uShape.zw) of the scene; at full
    // viewport that is s / uView.
    vec2 uv = (s - gu.uShape.xy) * gu.uShape.zw;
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


float smin(float a, float b, float k) {
    if (k <= 0.0) return min(a, b);
    float h = clamp(0.5 + 0.5 * (b - a) / k, 0.0, 1.0);
    return mix(b, a, h) - k * h * (1.0 - h);
}

float memberField(vec2 px, int i, int bevel) {
    vec4 rc = gu.uRects[i];
    vec4 rr = gu.uRadii[i];
    vec2 half_ = rc.zw * 0.5;
    vec2 f = px - rc.xy - half_;
    return boxDistance(f, half_, bevel == 1 ? rr.y : rr.x, rr.z);
}

float groupField(vec2 px, int bevel) {
    // min over every pair's smooth-min: order-independent, matches the pair fits, and never dips more than k/4
    // below the nearest member (a chained smin depends on member order and can dip k/2).
    float d[8];
    for (int i = 0; i < 8; i++) {
        if (i >= gu.uCount) break;
        d[i] = memberField(px, i, bevel);
    }
    float v = d[0];
    for (int i = 0; i < 8; i++) {
        if (i >= gu.uCount) break;
        for (int j = i + 1; j < 8; j++) {
            if (j >= gu.uCount) break;
            v = min(v, smin(d[i], d[j], gu.uK[i * 8 + j]));
        }
    }
    return v;
}

float snell(float x) {
    float t = clamp(x, 0.0, 1.0) * 256.0;
    int i = min(int(t), 255);
    return mix(gu.uSnell[i], gu.uSnell[i + 1], t - float(i));
}

void main() {
    vec2 px = vPx;
    vec3 tint = gu.uTint.rgb;
    float tintAmount = gu.uTint.a;
    float saturate = gu.uSplit.z;
    float haze = gu.uLook.x;
    float blurShare = gu.uSplit.w;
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
                haze = min(1.0, haze + 0.5 * veil);
                saturate = saturate * (1.0 - veil);
            }
        }
    }
    float shortSide = gu.uShort;
    // Position relative to the pane it belongs to, not to the group's bounding box: zoom, dispersion and the key light
    // are all scaled about a pane's own centre (as in GLASS and the CPU tier). Measured from the box's centre, a pane
    // far from it shifted each colour by a different amount and the card fringed along the line where the nearest
    // member changes. The centre is a soft-min over the members (weights from the sharp fields), so it moves smoothly
    // across a neck, and is exactly the pane's own centre for a lone pane.
    float dm[8];
    float dmin = 1e9;
    for (int i = 0; i < 8; i++) {
        if (i >= gu.uCount) break;
        dm[i] = memberField(px, i, 0);
        dmin = min(dmin, dm[i]);
    }
    vec2 cen = vec2(0.0);
    vec2 size = vec2(0.0);
    float wsum = 0.0;
    float tau = max(1.0, 0.3 * shortSide);
    for (int i = 0; i < 8; i++) {
        if (i >= gu.uCount) break;
        float w = exp(-(dm[i] - dmin) / tau);
        cen += w * (gu.uRects[i].xy + gu.uRects[i].zw * 0.5);
        size += w * gu.uRects[i].zw;
        wsum += w;
    }
    cen /= wsum;
    size /= wsum;
    vec2 half_ = size * 0.5;
    vec2 f = px - cen;
    float sdf = groupField(px, 0);
    float cover = clamp(0.5 - sdf, 0.0, 1.0);
    if (cover <= 0.0) discard;
    float sdfN = sdf;
    if (gu.uSquircle > 0.5) {
        vec2 gs = vec2(groupField(px + vec2(1.0, 0.0), 0) - groupField(px - vec2(1.0, 0.0), 0),
                       groupField(px + vec2(0.0, 1.0), 0) - groupField(px - vec2(0.0, 1.0), 0));
        sdfN = sdf / max(0.5 * length(gs), 0.5);
    }

    float depth = max(2.0, gu.uLens.x * shortSide);
    float d0 = groupField(px, 1);
    vec2 grad = vec2(groupField(px + vec2(1.0, 0.0), 1) - groupField(px - vec2(1.0, 0.0), 1),
                     groupField(px + vec2(0.0, 1.0), 1) - groupField(px - vec2(0.0, 1.0), 1));
    vec2 o = grad / max(length(grad), 1e-6);
    float x = bevelHeight(d0, depth);
    float into = 0.0;
    for (int i = 0; i < 8; i++) {
        if (i >= gu.uCount) break;
        vec4 rc = gu.uRects[i];
        vec4 rr = gu.uRadii[i];
        vec2 hf = rc.zw * 0.5;
        vec2 ff = px - rc.xy - hf;
        vec2 qq = abs(ff) - hf + rr.y;
        into = max(into, smoothstep(0.0, 0.5 * rr.y, min(qq.x, qq.y)));
    }

    float bend = min(gu.uLens.y, 1.0);
    float u = 1.0 - x;
    float pull = bend * depth * snell(x);
    float zoom = max(0.25, gu.uLens.z);
    float dispersion = gu.uSplit.x;
    float rimW = exp(min(sdfN, 0.0) / max(1.0, gu.uExtra.y * shortSide));
    // the CPU's soft picture is three box passes of radius max(1, blur * short / 2): a Gaussian of sigma sqrt(r (r + 1)),
    // which a disc of radius sqrt(2) sigma matches; blur-rim widens it toward the rim
    float boxR = max(1.0, floor(blurShare * shortSide * 0.5));
    float blurW = 2.0 * (1.4142 * sqrt(boxR * (boxR + 1.0)) + 0.5 * gu.uExtra.x * 0.05 * shortSide * rimW);
    // uLens.w is the capture scale (capture texels per device px): a coarse capture needs a finer mip for the same blur.
    float capScale = max(gu.uLens.w, 0.01);
    float softLod = max(0.0, log2(0.5 * blurW * capScale) - 1.0);
    float softMix = mix(x, 1.0, min(gu.uExtra.x, 1.0) * rimW);
    vec3 shown;
    for (int c = 0; c < 3; c++) {
        float k = 1.0 - float(c);
        float zk = zoom * (1.0 + 0.03 * gu.uSplit.y * dispersion * k * (1.0 - into));
        float reach = pull * (1.0 + 0.08 * dispersion * k * (1.0 - into));
        vec2 s = cen + f / zk - o * reach;
        vec3 v = mix(groundAt(s, 0.0), blur13(s, 0.5 * blurW, softLod), softMix);
        v = vibrant(v, gu.uExtra.z);
        if (c == 0) shown.r = v.r; else if (c == 1) shown.g = v.g; else shown.b = v.b;
    }
    float grey = dot(shown, LUMA);
    shown = clamp(vec3(grey) + (shown - vec3(grey)) * saturate, 0.0, 1.0);
    if (gu.uBlurFill.x > 0.0 && (gu.uBlurFill.y + gu.uBlurFill.z + gu.uBlurFill.w) > 0.0) {
        // blur fill: a coarse blurred sample blended into the face by lighten/darken/normal opacities
        float fillR = max(1.0, floor(gu.uBlurFill.x * shortSide * 0.5));
        float fillW = 2.0 * 1.4142 * sqrt(fillR * (fillR + 1.0));
        float fillLod = max(0.0, log2(0.5 * fillW) - 1.0);
        vec3 fill = blur13(px, 0.5 * fillW, fillLod);
        float lighten = clamp(gu.uBlurFill.y, 0.0, 1.0);
        float darken = clamp(gu.uBlurFill.z, 0.0, 1.0);
        float normal = clamp(gu.uBlurFill.w, 0.0, 1.0);
        float sharedW = lighten + darken;
        if (sharedW > 1.0) { lighten /= sharedW; darken /= sharedW; }
        vec3 blended = lighten * max(shown, fill) + darken * min(shown, fill) + (1.0 - lighten - darken) * shown;
        shown = mix(blended, fill, normal);
    }
    if (gu.uFace.x != 1.0 || gu.uFace.y != 0.0 || gu.uFace.z != 1.0 || gu.uFace.w > 0.0) {
        // face colour transfer: luma maps white...black, chroma scales about the luma, then the face fill
        float y = dot(shown, LUMA);
        shown = clamp(vec3((gu.uFace.x - gu.uFace.y) * y + gu.uFace.y) + gu.uFace.z * (shown - vec3(y)), 0.0, 1.0);
        if (gu.uFace.w > 0.0) shown = mix(shown, gu.uFaceFill.rgb, clamp(gu.uFace.w, 0.0, 1.0));
    }
    float inner = exp(min(sdfN, 0.0) / (0.18 * shortSide));
    shown = mix(shown, tint, tintAmount * ((1.0 - x) * 0.85 + x * (0.85 + 0.15 * inner)));
    if (gu.uFaceFill.a > 0.0) {
        float y = dot(shown, LUMA);
        if (y > 0.0) shown *= min(1.0, gu.uFaceFill.a / y);
    }
    vec2 light = normalize(gu.uLook.zw);
    float side = dot(f, light) / (0.5 * length(size));
    shown = clamp(shown * (1.0 + 0.10 * side) + 0.04 * max(side, 0.0), 0.0, 1.0);
    if (gu.uExtra.w > 0.0) {
        float out_ = 0.03 * shortSide + 3.0;
        vec3 beyond = blur13(px + o * (out_ - d0), 0.5 * out_, max(0.0, log2(out_ * capScale) - 1.0));
        shown = mix(shown, vibrant(beyond, gu.uExtra.z), clamp(gu.uExtra.w * 0.75 * exp(min(sdfN, 0.0) / max(2.0, 0.05 * shortSide)), 0.0, 1.0));
    }
    if (haze > 0.0) {
        float top = clamp(0.5 - f.y / size.y, 0.0, 1.0);
        shown = mix(shown, vec3(0.62), haze * (0.16 * x * x + 0.10 * top * x));
    }
    if (gu.uLook.y > 0.0) {
        // the merged boundary's own normal (the rim light follows the group field)
        vec2 n = o;
        float band = exp(min(sdfN, 0.0) / max(1.5, 0.014 * shortSide));
        float towards = dot(n, light);
        float facing = pow(max(towards, 0.0), 2.0) * 0.9 + pow(max(-towards, 0.0), 2.0) * 0.35 + 0.12;
        shown = mix(shown, vec3(1.0), clamp(band * facing * gu.uLook.y * gu.uFrost.z, 0.0, 1.0));
        if (gu.uFill.a > 0.0) {
            float bandF = exp(min(sdfN, 0.0) / max(3.0, 0.045 * shortSide));
            float away = 0.3 + 0.7 * max(-towards, 0.0);
            shown = mix(shown, mix(gu.uFill.rgb, vec3(1.0), 0.3), clamp(bandF * away * gu.uLook.y * gu.uFill.a * 0.45, 0.0, 1.0));
        }
        float hair = clamp(1.0 + sdfN / 1.25, 0.0, 1.0) * (0.08 + 0.13 * o.y * o.y);
        shown = mix(shown, vec3(1.0), hair * gu.uLook.y);
        if (gu.uHighlight.x > 0.0) {
            // directional key/fill rim: angular lobe on a shifted rim band, then the colour bias curve
            float bandW = max(1.0, 0.03 * gu.uHighlight.z * shortSide);
            float d = sdfN - gu.uHighlight.w * bandW;
            float band = exp(min(d, 0.0) / bandW);
            float align = dot(o, light);
            float spread = cos(gu.uHighlight.y);
            float lobe = clamp((align - spread) / max(1.0 - spread, 1e-6), 0.0, 1.0);
            float amountFactor = 1.0 / max(gu.uHighlight.x, 1e-6) - 2.0;
            float response = lobe / max(amountFactor * (1.0 - lobe) + 1.0, 1e-6);
            float hl = clamp(band * response * gu.uLook.y, 0.0, 1.0);
            shown = mix(shown, vec3(1.0), hl);
            if (gu.uFrost.w != 0.0) {
                shown = clamp((vec3(1.0) + gu.uFrost.w * hl * (vec3(3.0) - 2.0 * shown)) * shown, 0.0, 1.0);
            }
        }
    }
    color = vec4(shown, cover);
}
