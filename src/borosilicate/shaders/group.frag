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
    float uK[64];      // per-pair smooth-min width, indexed i * 8 + j; scaled by edge facing in groupField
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

// Five-tap tangential fan: bleed gathers a small arc at the rim instead of one ray, so a narrow colour
// behind the pane spreads smoothly instead of banding across the bleed. Weights sum to one.
vec3 edgeFan(vec2 edge, vec2 o, float reach, float lod) {
    vec2 side = vec2(-o.y, o.x);
    vec3 sum = 0.30 * groundAt(edge + o * (reach * 0.33), lod);
    sum += 0.19 * (groundAt(edge + o * (reach * 0.60) - side * (reach * 0.16), lod)
                 + groundAt(edge + o * (reach * 0.60) + side * (reach * 0.16), lod));
    sum += 0.16 * (groundAt(edge + o * (reach * 0.91) - side * (reach * 0.27), lod)
                 + groundAt(edge + o * (reach * 0.91) + side * (reach * 0.27), lod));
    return sum;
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

// Outward unit gradient of boxDistance at the same point and corner settings.
vec2 boxNormal(vec2 f, vec2 half_, float r, float squircle) {
    vec2 q = abs(f) - half_ + r;
    vec2 m = max(q, 0.0);
    float sq = (squircle > 0.5 && r < min(half_.x, half_.y)) ? 1.0 : 0.0;
    vec2 sg = vec2(f.x < 0.0 ? -1.0 : 1.0, f.y < 0.0 ? -1.0 : 1.0);
    vec2 g;
    if (max(q.x, q.y) > 0.0) {
        if (sq > 0.5) {
            float outer = sqrt(sqrt(m.x * m.x * m.x * m.x + m.y * m.y * m.y * m.y));
            float o3 = outer * outer * outer;
            g = o3 > 1e-8 ? vec2(m.x * m.x * m.x, m.y * m.y * m.y) / o3 : vec2(0.0);
        } else {
            float len = length(m);
            g = len > 1e-8 ? m / len : vec2(0.0);
        }
    } else {
        g = q.x > q.y ? vec2(1.0, 0.0) : vec2(0.0, 1.0);
    }
    g *= sg;
    float len = length(g);
    return len > 1e-8 ? g / len : vec2(0.0);
}

vec2 memberNormal(vec2 px, int i, int bevel) {
    vec4 rc = gu.uRects[i];
    vec4 rr = gu.uRadii[i];
    vec2 half_ = rc.zw * 0.5;
    vec2 f = px - rc.xy - half_;
    return boxNormal(f, half_, bevel == 1 ? rr.y : rr.x, rr.z);
}

// The adaptive look's tint transform (same rules as the single-pane shaders), applied per member.
void adaptGroupTint(inout vec3 tint, inout float amount, float toneMix, float labels, float veil, float dim, float clearKind) {
    vec3 darkTint = vec3(0.055, 0.055, 0.086);
    vec3 lightTint = vec3(0.94, 0.95, 0.97);
    if (clearKind > 0.5) {
        if (dim > 0.0) {
            tint *= 1.0 - dim;
            amount = min(1.0, amount + dim);
        }
    } else {
        if (toneMix > 0.0) {
            tint = mix(tint, darkTint, toneMix);
            amount = amount + toneMix * max(0.0, 0.30 - amount);
        }
        if (veil > 0.0) {
            vec3 pole = labels >= 0.5 ? darkTint : lightTint;
            tint = mix(tint, pole, veil);
            amount = min(1.0, amount + 0.5 * veil);
        }
    }
}

float groupField(vec2 px, int bevel) {
    // Min over every pair's smooth-min: order-independent, matches the pair fits, and never dips more than k/4
    // below the nearest member (a chained smin depends on member order and can dip k/2). Each pair's width is
    // scaled by how much its two edges face each other: full for opposed normals across a gap, zero for aligned
    // normals where one pane lies over another, so overlapping panes keep their own outlines instead of swelling.
    float d[8];
    vec2 n[8];
    for (int i = 0; i < 8; i++) {
        if (i >= gu.uCount) break;
        d[i] = memberField(px, i, bevel);
        n[i] = memberNormal(px, i, bevel);
    }
    float v = d[0];
    for (int i = 0; i < 8; i++) {
        if (i >= gu.uCount) break;
        for (int j = i + 1; j < 8; j++) {
            if (j >= gu.uCount) break;
            float k = gu.uK[i * 8 + j];
            float facing = k > 0.0 ? clamp(0.5 - 0.5 * dot(n[i], n[j]), 0.0, 1.0) : 0.0;
            v = min(v, smin(d[i], d[j], k * facing));
        }
    }
    return v;
}

float snell(float x) {
    float t = clamp(x, 0.0, 1.0) * 256.0;
    int i = min(int(t), 255);
    return mix(gu.uSnell[i], gu.uSnell[i + 1], t - float(i));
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

void main() {
    vec2 px = vPx;
    float saturate = gu.uSplit.z;
    float haze = gu.uLook.x;
    float blurShare = gu.uSplit.w;
    float toneMix = 0.0, labels = 0.0, veil = 0.0, dim = 0.0, clearKind = 0.0;
    if (gu.uAdaptExtra.x > 0.5) {
        toneMix = clamp(gu.uAdapt.x, 0.0, 1.0);
        labels = clamp(gu.uAdapt.y, 0.0, 1.0);
        veil = clamp(gu.uAdapt.z, 0.0, 1.0);
        dim = clamp(gu.uAdapt.w, 0.0, 1.0);
        if (gu.uAdaptExtra.y > 0.5) {
            clearKind = 1.0;
            blurShare = max(blurShare, gu.uAdaptExtra.z);
        } else {
            if (veil > 0.0) {
                haze = min(1.0, haze + 0.5 * veil);
                saturate = saturate * (1.0 - veil);
            }
        }
    }
    float shortSide = gu.uShort;
    // Shadow-only pixels leave before the centre/weight loop: otherwise every pixel in a large shadow pad pays
    // for all eight member fields and their exponentials just to be discarded below.
    float sdf = groupField(px, 0);
    float cover = clamp(0.5 - sdf, 0.0, 1.0);
    float shadowA = 0.0;
    float ringW = 0.0;
    if (gu.uShadow.w > 0.0) {
        vec2 shOff = vec2(gu.uShadow.x, gu.uShadow.y) * shortSide;
        float shSdf = groupField(px - shOff, 0);
        float sizePx = max(gu.uShadow.z * shortSide, 0.5);
        shadowA = clamp(gu.uShadow.w * gaussianShadowFalloff(shSdf / sizePx), 0.0, 1.0);
    }
    if (gu.uRingAlpha.x > 0.0) {
        vec2 rOff = vec2(gu.uRing.z, gu.uRing.w) * shortSide;
        float rSdf = groupField(px - rOff, 0);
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
    float depthEff = depthBlurWidth(max(-sdfN, 0.0) / shortSide);
    float deepBoxR = max(1.0, floor((gu.uSplit.w + gu.uDepthA.x) * shortSide * 0.5));
    float deepW = 2.0 * (1.4142 * sqrt(deepBoxR * (deepBoxR + 1.0)) + 0.5 * gu.uExtra.x * 0.05 * shortSide * rimW);
    float deepLod = max(0.0, log2(0.5 * deepW * capScale) - 1.0);
    vec3 shown;
    for (int c = 0; c < 3; c++) {
        float k = 1.0 - float(c);
        float zk = zoom * (1.0 + 0.03 * gu.uSplit.y * dispersion * k * (1.0 - into));
        float reach = pull * (1.0 + 0.08 * dispersion * k * (1.0 - into));
        vec2 s = cen + f / zk - o * reach;
        vec3 v = mix(groundAt(s, 0.0), blur13(s, 0.5 * blurW, softLod), softMix);
        if (gu.uDepthA.x > 0.0 && depthEff > 0.0) {
            vec3 vd = mix(groundAt(s, 0.0), blur13(s, 0.5 * deepW, deepLod), softMix);
            v = mix(v, vd, depthEff);
        }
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
    vec3 tint = gu.uTint.rgb;
    float tintAmount = gu.uTint.a;
    float tintFade = max(gu.uAdaptExtra.w, 1.0);
    vec3 tintAcc = vec3(0.0);
    float amtAcc = 0.0;
    float tintSum = 0.0;
    for (int i = 0; i < 8; i++) {
        if (i >= gu.uCount) break;
        float w = clamp(1.0 - max(dm[i], 0.0) / tintFade, 0.0, 1.0);
        if (w <= 0.0) continue;
        vec3 ti = gu.uTints[i].rgb;
        float ai = gu.uTints[i].a;
        adaptGroupTint(ti, ai, toneMix, labels, veil, dim, clearKind);
        tintAcc += w * ti;
        amtAcc += w * ai;
        tintSum += w;
    }
    if (tintSum > 1e-5) {
        tint = tintAcc / tintSum;
        tintAmount = (amtAcc / tintSum) * clamp(tintSum, 0.0, 1.0);
    } else {
        tintAmount = 0.0;
    }
    shown = mix(shown, tint, tintAmount * ((1.0 - x) * 0.85 + x * (0.85 + 0.15 * inner)));
    if (gu.uFaceFill.a > 0.0) {
        float y = dot(shown, LUMA);
        if (y > 0.0) shown *= min(1.0, gu.uFaceFill.a / y);
    }
    vec2 light = normalize(gu.uLook.zw);
    float side = dot(f, light) / (0.5 * length(size));
    shown = clamp(shown * (1.0 + 0.10 * side) + 0.04 * max(side, 0.0), 0.0, 1.0);
    if (gu.uRimDisp.x > 0.0) {
        // rim-only 7-tap dispersion: a foreground band at the edge, not a replacement for bulk dispersion
        float bandW = max(gu.uRimDisp.y * shortSide, 1.0);
        float edge = clamp(1.0 + min(sdfN, 0.0) / bandW, 0.0, 1.0);
        float mag = gu.uRimDisp.x * shortSide * edge;
        vec2 base = cen + f / zoom - o * pull;
        vec3 acc = vec3(0.0);
        for (int i = -3; i <= 3; i++) {
            float s = float(i) / 3.0;
            vec3 samp = groundAt(base + o * (s * mag), 0.0);
            acc += vec3(max(0.0, s) * samp.r, (1.0 - abs(s)) * samp.g, max(0.0, -s) * samp.b);
        }
        vec3 disp = vec3(acc.r * 0.5, acc.g / 3.0, acc.b * 0.5);
        shown = mix(shown, disp, edge);
    }
    if (gu.uExtra.w > 0.0) {
        float out_ = 0.03 * shortSide + 3.0;
        vec3 beyond = edgeFan(px - o * d0, o, out_, max(0.0, log2(out_ * capScale) - 1.0));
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
            float align = dot(o, gu.uHighlightAngle.z > 0.5 ? gu.uHighlightAngle.xy : light);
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
    if (gu.uRingAlpha.x > 0.0) {
        float rw = clamp(ringW * (gu.uRingAlpha.y > 0.5 ? cover : 1.0), 0.0, 1.0);
        shown = mix(shown, vec3(0.0), rw);
    }
    color = vec4(shown, cover);
}
