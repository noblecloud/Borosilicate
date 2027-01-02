"""GPU liquid glass for the playground (dev only): the ground as a texture and every GPU card as one fragment shader pass.

A card's face is worked out per pixel, per frame, on the GPU, so dragging it costs a uniform change and one draw: no
rebuild, no frame of lag. The maths mirrors model.py's `_liquid` (Snell pull, per-colour zoom and
reach, middle dispersion, saturate, tint, haze, side light, rim light, hairline), with two simplifications: the bevel
height and its way out come from the analytic distance field of a shape whose corner radius is at least the bevel
width (the CPU smooths the same field with three box blurs), and the frost is read from the ground's mipmaps. A frost card has its own, shorter program (`FROST`: a mip-level gaussian blur, tint, contrast and a rim line, after the frost branch of `render` in model.py). So it is
close to the CPU face, not identical.

OpenGL 4.1 core (macOS's newest; on a Mac Qt runs it on Metal underneath), through QOpenGLWidget.
"""
import collections
import math
import time

import numpy as np

from PySide6.QtCore import Signal
from PySide6.QtGui import QImage, QSurfaceFormat
from PySide6.QtOpenGL import QOpenGLShader, QOpenGLShaderProgram, QOpenGLTexture, QOpenGLVertexArrayObject
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from . import capture as _capture
from . import model, readability
from . import telemetry as _telemetry

GL_TRIANGLES = 0x0004
GL_BLEND = 0x0BE2
GL_SRC_ALPHA = 0x0302
GL_ONE_MINUS_SRC_ALPHA = 0x0303
GL_SCISSOR_TEST = 0x0C11
GL_COLOR_BUFFER_BIT = 0x4000

BLUR13 = """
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
"""

VERTEX = """#version 410 core
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""

GROUND = """#version 410 core
uniform sampler2D uGround;
uniform vec2 uView;      // framebuffer size, device px
uniform float uFlip;     // 1: the texture is a framebuffer (stored bottom up)
out vec4 color;
void main() {
    vec2 uv = vec2(gl_FragCoord.x, uView.y - gl_FragCoord.y) / uView;
    if (uFlip > 0.5) uv.y = 1.0 - uv.y;
    color = vec4(texture(uGround, uv).rgb, 1.0);
}
"""

# The bevel height, as model._geometry builds it: clip(-sdf / depth) smoothed by three box passes of radius
# max(1.5, 0.22 depth) (int-truncated), which is a Gaussian of sigma sqrt(r (r + 1)). Without the smoothing the height
# has a kink where the bevel meets the flat middle and at the rim, and the Snell bend folds the ground along it into
# hard lines and colour fringes.
BEVEL = """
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
"""

GLASS = """#version 410 core
uniform sampler2D uGround;
uniform vec2 uView;        // framebuffer size, device px (the ground fills it)
uniform vec4 uCard;        // left, top, width, height, device px
uniform vec2 uShape;       // corner radius (device px), squircle 0/1
uniform vec4 uLens;        // depth share, bend, zoom, highlight colour bias
uniform vec4 uSplit;       // dispersion, middle dispersion, saturate, blur share
uniform vec4 uTint;        // rgb, amount
uniform vec4 uLook;        // haze, shine, light x, light y
uniform vec4 uExtra;       // blur-rim, blur-falloff, vibrancy, edge-bleed
uniform vec4 uFill;        // fill rim colour rgb, amount
uniform vec4 uFace;        // face transfer: white, black, saturation, fill alpha
uniform vec4 uFaceFill;    // face fill rgb, max luminance (0 off)
uniform vec4 uBlurFill;    // blur fill radius share, lighten, darken, normal
uniform vec4 uHighlight;   // directional rim amount, spread (radians), height, offset
uniform vec4 uShadow;      // drop shadow: offset x, offset y, size share, alpha
uniform vec4 uRing;        // ring shadow: width share, blur share, offset x, offset y
uniform vec4 uRingAlpha;   // ring shadow: alpha, mask (1 inside), unused, unused
uniform vec4 uDepthA;      // depth blur: radius share, knot 0, knot 1, knot 2
uniform vec4 uDepthB;      // depth blur: knot 3, width 0, width 1, width 2
uniform vec4 uDepthC;      // depth blur: width 3, unused, unused, unused
uniform vec4 uRimDisp;     // rim-only dispersion: displacement share, band width share, unused, unused
uniform vec4 uHighlightAngle; // highlight direction x, y, 1 when an explicit angle is set, unused
uniform vec4 uAdapt;       // adaptive look: mix, labels, veil, dim
uniform vec4 uAdaptExtra;  // active, clear kind, clear frost blur share, unused
uniform float uRimGain;    // key rim multiplier (0 for the website base picture)
uniform float uFlip;       // 1: the ground is a framebuffer (stored bottom up)
uniform float uSnell[257]; // the card's edge table
out vec4 color;


float boxDistance(vec2 f, vec2 half_, float r, float squircle) {
    vec2 q = abs(f) - half_ + r;
    vec2 m = max(q, 0.0);
    float sq = (squircle > 0.5 && r < min(half_.x, half_.y)) ? 1.0 : 0.0;  // r >= half the short side: circle/capsule
    float outer = sq > 0.5 ? sqrt(sqrt(m.x * m.x * m.x * m.x + m.y * m.y * m.y * m.y)) : length(m);
    return outer + min(max(q.x, q.y), 0.0) - r;
}

vec3 groundAt(vec2 s, float lod) {
    vec2 uv = s / uView;
    if (uFlip > 0.5) uv.y = 1.0 - uv.y;
    return textureLod(uGround, uv, lod).rgb;
}
const vec3 LUMA = vec3(0.2126, 0.7152, 0.0722);
//@blur13
//@bevel

// Snell through the bevel (glass.snellProfile, per card: glass.edgeTable): landing offset in bevel widths at x (0 rim .. 1 flat).
float snell(float x) {
    float t = clamp(x, 0.0, 1.0) * 256.0;
    int i = min(int(t), 255);
    return mix(uSnell[i], uSnell[i + 1], t - float(i));
}

float gaussianShadowFalloff(float z) {
    float c = clamp(z, -2.0, 2.0);
    float z2 = c * c;
    float poly = (((-0.0005269 * z2 + 0.0076296) * z2 - 0.0482727) * z2 + 0.1836938) * z2 - 0.565899;
    return clamp(0.5 + c * poly, 0.0, 1.0);
}

float depthBlurWidth(float d) {
    float k0 = uDepthA.y, k1 = uDepthA.z, k2 = uDepthA.w, k3 = uDepthB.x;
    float w0 = uDepthB.y, w1 = uDepthB.z, w2 = uDepthB.w, w3 = uDepthC.x;
    float r0 = clamp((d - k0) / max(k1 - k0, 1e-6), 0.0, 1.0);
    float r1 = clamp((d - k1) / max(k2 - k1, 1e-6), 0.0, 1.0);
    float r2 = clamp((d - k2) / max(k3 - k2, 1e-6), 0.0, 1.0);
    return w0 - (w0 - w1) * r0 - (w1 - w2) * r1 - (w2 - w3) * r2;
}

void main() {
    vec2 px = vec2(gl_FragCoord.x, uView.y - gl_FragCoord.y);
    vec3 tint = uTint.rgb;
    float tintAmount = uTint.a;
    float saturate = uSplit.z;
    float haze = uLook.x;
    float blurShare = uSplit.w;
    if (uAdaptExtra.x > 0.5) {
        float toneMix = clamp(uAdapt.x, 0.0, 1.0);
        float labels = clamp(uAdapt.y, 0.0, 1.0);
        float veil = clamp(uAdapt.z, 0.0, 1.0);
        float dim = clamp(uAdapt.w, 0.0, 1.0);
        vec3 darkTint = vec3(0.055, 0.055, 0.086);
        vec3 lightTint = vec3(0.94, 0.95, 0.97);
        if (uAdaptExtra.y > 0.5) {
            if (dim > 0.0) {
                tint = tint * (1.0 - dim);
                tintAmount = min(1.0, tintAmount + dim);
            }
            blurShare = max(blurShare, uAdaptExtra.z);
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
    vec2 half_ = uCard.zw * 0.5;
    vec2 f = px - uCard.xy - half_;
    float shortSide = min(uCard.z, uCard.w);
    float rad = min(uShape.x, shortSide * 0.5);
    float sharpRad = uShape.y > 0.5 ? min(rad * 1.25, shortSide * 0.5) : rad;
    float sdf = boxDistance(f, half_, sharpRad, uShape.y);
    float cover = clamp(0.5 - sdf, 0.0, 1.0);
    float shadowA = 0.0;
    float ringW = 0.0;
    if (uShadow.w > 0.0) {
        vec2 shOff = vec2(uShadow.x, uShadow.y) * shortSide;
        float shSdf = boxDistance(f - shOff, half_, sharpRad, uShape.y);
        float sizePx = max(uShadow.z * shortSide, 0.5);
        shadowA = clamp(uShadow.w * gaussianShadowFalloff(shSdf / sizePx), 0.0, 1.0);
    }
    if (uRingAlpha.x > 0.0) {
        vec2 rOff = vec2(uRing.z, uRing.w) * shortSide;
        float rSdf = boxDistance(f - rOff, half_, sharpRad, uShape.y);
        float blurPx = max(uRing.y * shortSide, 0.5);
        float r0 = rSdf / blurPx;
        float r1 = r0 + uRing.x * shortSide / blurPx;
        float band = clamp(gaussianShadowFalloff(r0 * 0.70710678) - gaussianShadowFalloff(r1 * 0.70710678), 0.0, 1.0);
        ringW = clamp(uRingAlpha.x * band, 0.0, 1.0);
    }
    if (cover <= 0.0) {
        float ext = shadowA;
        if (uRingAlpha.x > 0.0 && uRingAlpha.y < 0.5) ext = clamp(ext + ringW * (1.0 - ext), 0.0, 1.0);
        if (ext <= 0.0) discard;
        color = vec4(0.0, 0.0, 0.0, ext);
        return;
    }
    // The squircle's norm is not a distance (its gradient is 0.84 long on the diagonal), so the rim bands, which
    // are written in px from the edge, grow in the corners. Dividing by the gradient's length makes them even.
    float sdfN = sdf;
    if (uShape.y > 0.5) {
        vec2 gs = vec2(boxDistance(f + vec2(1.0, 0.0), half_, sharpRad, 1.0) - boxDistance(f - vec2(1.0, 0.0), half_, sharpRad, 1.0),
                       boxDistance(f + vec2(0.0, 1.0), half_, sharpRad, 1.0) - boxDistance(f - vec2(0.0, 1.0), half_, sharpRad, 1.0));
        sdfN = sdf / max(0.5 * length(gs), 0.5);
    }

    float depth = max(2.0, uLens.x * shortSide);
    // The bevel reads a shape whose corners are at least as round as it is wide, so its contours never crease.
    float turn = min(max(rad, depth), shortSide * 0.5);
    float e = 1.0;
    float d0 = boxDistance(f, half_, turn, uShape.y);
    vec2 grad = vec2(boxDistance(f + vec2(e, 0.0), half_, turn, uShape.y) - boxDistance(f - vec2(e, 0.0), half_, turn, uShape.y),
                     boxDistance(f + vec2(0.0, e), half_, turn, uShape.y) - boxDistance(f - vec2(0.0, e), half_, turn, uShape.y));
    vec2 o = grad / max(length(grad), 1e-6);           // the way out through the rim
    float x = bevelHeight(d0, depth);
    vec2 q = abs(f) - half_ + turn;
    float into = smoothstep(0.0, 0.5 * turn, min(q.x, q.y));

    float bend = min(uLens.y, 1.0);
    float u = 1.0 - x;
    float pull = bend * depth * snell(x);
    float zoom = max(0.25, uLens.z);
    float dispersion = uSplit.x;
    // blur: the base amount, plus `blur-rim` more toward the rim (the soft sample is then mixed in there too)
    float rimW = exp(min(sdfN, 0.0) / max(1.0, uExtra.y * shortSide));
    // the CPU's soft picture is three box passes of radius max(1, blur * short / 2): a Gaussian of sigma sqrt(r (r + 1)),
    // which a disc of radius sqrt(2) sigma matches; blur-rim widens it toward the rim
    float boxR = max(1.0, floor(blurShare * shortSide * 0.5));
    float blurW = 2.0 * (1.4142 * sqrt(boxR * (boxR + 1.0)) + 0.5 * uExtra.x * 0.05 * shortSide * rimW);
    float softLod = max(0.0, log2(0.5 * blurW) - 1.0);
    float softMix = mix(x, 1.0, min(uExtra.x, 1.0) * rimW);
    float depthEff = depthBlurWidth(max(-sdfN, 0.0) / shortSide);
    float deepBoxR = max(1.0, floor((uSplit.w + uDepthA.x) * shortSide * 0.5));
    float deepW = 2.0 * (1.4142 * sqrt(deepBoxR * (deepBoxR + 1.0)) + 0.5 * uExtra.x * 0.05 * shortSide * rimW);
    float deepLod = max(0.0, log2(0.5 * deepW) - 1.0);
    vec3 shown;
    for (int c = 0; c < 3; c++) {
        float k = 1.0 - float(c);
        float zk = zoom * (1.0 + 0.03 * uSplit.y * dispersion * k * (1.0 - into));
        float reach = pull * (1.0 + 0.08 * dispersion * k * (1.0 - into));
        vec2 s = uCard.xy + half_ + f / zk - o * reach;
        vec3 v = mix(groundAt(s, 0.0), blur13(s, 0.5 * blurW, softLod), softMix);
        if (uDepthA.x > 0.0 && depthEff > 0.0) {
            vec3 vd = mix(groundAt(s, 0.0), blur13(s, 0.5 * deepW, deepLod), softMix);
            v = mix(v, vd, depthEff);
        }
        v = vibrant(v, uExtra.z);
        if (c == 0) shown.r = v.r; else if (c == 1) shown.g = v.g; else shown.b = v.b;
    }
    float grey = dot(shown, LUMA);
    shown = clamp(vec3(grey) + (shown - vec3(grey)) * saturate, 0.0, 1.0);
    if (uBlurFill.x > 0.0 && (uBlurFill.y + uBlurFill.z + uBlurFill.w) > 0.0) {
        float fillR = max(1.0, floor(uBlurFill.x * shortSide * 0.5));
        float fillW = 2.0 * 1.4142 * sqrt(fillR * (fillR + 1.0));
        float fillLod = max(0.0, log2(0.5 * fillW) - 1.0);
        vec3 fill = blur13(px, 0.5 * fillW, fillLod);
        float lighten = clamp(uBlurFill.y, 0.0, 1.0);
        float darken = clamp(uBlurFill.z, 0.0, 1.0);
        float normal = clamp(uBlurFill.w, 0.0, 1.0);
        float sharedW = lighten + darken;
        if (sharedW > 1.0) { lighten /= sharedW; darken /= sharedW; }
        vec3 blended = lighten * max(shown, fill) + darken * min(shown, fill) + (1.0 - lighten - darken) * shown;
        shown = mix(blended, fill, normal);
    }
    if (uFace.x != 1.0 || uFace.y != 0.0 || uFace.z != 1.0 || uFace.w > 0.0) {
        float y = dot(shown, LUMA);
        shown = clamp(vec3((uFace.x - uFace.y) * y + uFace.y) + uFace.z * (shown - vec3(y)), 0.0, 1.0);
        if (uFace.w > 0.0) shown = mix(shown, uFaceFill.rgb, clamp(uFace.w, 0.0, 1.0));
    }
    float inner = exp(min(sdfN, 0.0) / (0.18 * shortSide));
    shown = mix(shown, tint, tintAmount * ((1.0 - x) * 0.85 + x * (0.85 + 0.15 * inner)));
    if (uFaceFill.a > 0.0) {
        float y = dot(shown, LUMA);
        if (y > 0.0) shown *= min(1.0, uFaceFill.a / y);
    }
    vec2 light = normalize(uLook.zw);
    float side = dot(f, light) / (0.5 * length(uCard.zw));
    shown = clamp(shown * (1.0 + 0.10 * side) + 0.04 * max(side, 0.0), 0.0, 1.0);
    if (uRimDisp.x > 0.0) {
        float bandW = max(uRimDisp.y * shortSide, 1.0);
        float edge = clamp(1.0 + min(sdfN, 0.0) / bandW, 0.0, 1.0);
        float mag = uRimDisp.x * shortSide * edge;
        vec2 base = uCard.xy + half_ + f / zoom - o * pull;
        vec3 acc = vec3(0.0);
        for (int i = -3; i <= 3; i++) {
            float s = float(i) / 3.0;
            vec3 samp = groundAt(base + o * (s * mag), 0.0);
            acc += vec3(max(0.0, s) * samp.r, (1.0 - abs(s)) * samp.g, max(0.0, -s) * samp.b);
        }
        vec3 disp = vec3(acc.r * 0.5, acc.g / 3.0, acc.b * 0.5);
        shown = mix(shown, disp, edge);
    }
    if (uExtra.w > 0.0) {
        // edge bleed: the backdrop just outside the pane (not bent) seeps into the rim
        float out_ = 0.03 * shortSide + 3.0;
        vec3 beyond = edgeFan(px - o * d0, o, out_, max(0.0, log2(out_) - 1.0));
        shown = mix(shown, vibrant(beyond, uExtra.z), clamp(uExtra.w * 0.75 * exp(min(sdfN, 0.0) / max(2.0, 0.05 * shortSide)), 0.0, 1.0));
    }
    if (haze > 0.0) {
        float top = clamp(0.5 - f.y / uCard.w, 0.0, 1.0);
        shown = mix(shown, vec3(0.62), haze * (0.16 * x * x + 0.10 * top * x));
    }
    if (uLook.y > 0.0) {
        vec2 rr = abs(f) - half_ + rad;
        vec2 n;
        if (rr.x > 0.0 && rr.y > 0.0) n = sign(f) * rr / max(length(rr), 1e-4);
        else if (rr.x > rr.y) n = vec2(sign(f.x), 0.0);
        else n = vec2(0.0, sign(f.y));
        float band = exp(min(sdfN, 0.0) / max(1.5, 0.014 * shortSide));
        float towards = dot(n, light);
        float facing = pow(max(towards, 0.0), 2.0) * 0.9 + pow(max(-towards, 0.0), 2.0) * 0.35 + 0.12;
        shown = mix(shown, vec3(1.0), clamp(band * facing * uLook.y * uRimGain, 0.0, 1.0));
        if (uFill.a > 0.0) {
            // the fill: the sky's light, softer and wider, on the sides the key does not reach
            float bandF = exp(min(sdfN, 0.0) / max(3.0, 0.045 * shortSide));
            float away = 0.3 + 0.7 * max(-towards, 0.0);
            shown = mix(shown, mix(uFill.rgb, vec3(1.0), 0.3), clamp(bandF * away * uLook.y * uFill.a * 0.45, 0.0, 1.0));
        }
        float hair = clamp(1.0 + sdfN / 1.25, 0.0, 1.0) * (0.08 + 0.13 * o.y * o.y);
        shown = mix(shown, vec3(1.0), hair * uLook.y);
        if (uHighlight.x > 0.0) {
            float bandW = max(1.0, 0.03 * uHighlight.z * shortSide);
            float d = sdfN - uHighlight.w * bandW;
            float band = exp(min(d, 0.0) / bandW);
            float align = dot(o, uHighlightAngle.z > 0.5 ? uHighlightAngle.xy : light);
            float spread = cos(uHighlight.y);
            float lobe = clamp((align - spread) / max(1.0 - spread, 1e-6), 0.0, 1.0);
            float amountFactor = 1.0 / max(uHighlight.x, 1e-6) - 2.0;
            float response = lobe / max(amountFactor * (1.0 - lobe) + 1.0, 1e-6);
            float hl = clamp(band * response * uLook.y, 0.0, 1.0);
            shown = mix(shown, vec3(1.0), hl);
            if (uLens.w != 0.0) {
                shown = clamp((vec3(1.0) + uLens.w * hl * (vec3(3.0) - 2.0 * shown)) * shown, 0.0, 1.0);
            }
        }
    }
    if (uRingAlpha.x > 0.0) {
        float rw = clamp(ringW * (uRingAlpha.y > 0.5 ? cover : 1.0), 0.0, 1.0);
        shown = mix(shown, vec3(0.0), rw);
    }
    color = vec4(shown, cover);
}
"""


FROST = """#version 410 core
uniform sampler2D uGround;
uniform vec2 uView;        // framebuffer size, device px
uniform vec4 uCard;        // left, top, width, height, device px
uniform vec2 uShape;       // corner radius (device px), squircle 0/1
uniform vec4 uTint;        // rgb, amount
uniform vec4 uFrost;       // blur share of the short side, shine, rim gain, unused
uniform vec4 uExtra;       // blur-rim, blur-falloff, vibrancy, unused
uniform vec4 uFace;        // face transfer: white, black, saturation, fill alpha
uniform vec4 uFaceFill;    // face fill rgb, max luminance (0 off)
uniform vec4 uShadow;      // drop shadow: offset x, offset y, size share, alpha
uniform vec4 uRing;        // ring shadow: width share, blur share, offset x, offset y
uniform vec4 uRingAlpha;   // ring shadow: alpha, mask (1 inside), unused, unused
uniform vec4 uDepthA;      // depth blur: radius share, knot 0, knot 1, knot 2
uniform vec4 uDepthB;      // depth blur: knot 3, width 0, width 1, width 2
uniform vec4 uDepthC;      // depth blur: width 3, unused, unused, unused
uniform vec4 uAdapt;       // adaptive look: mix, labels, veil, dim
uniform vec4 uAdaptExtra;  // active, clear kind, clear frost blur share, unused
uniform float uFlip;       // 1: the ground is a framebuffer (stored bottom up)
out vec4 color;

float boxDistance(vec2 f, vec2 half_, float r, float squircle) {
    vec2 q = abs(f) - half_ + r;
    vec2 m = max(q, 0.0);
    float sq = (squircle > 0.5 && r < min(half_.x, half_.y)) ? 1.0 : 0.0;  // r >= half the short side: circle/capsule
    float outer = sq > 0.5 ? sqrt(sqrt(m.x * m.x * m.x * m.x + m.y * m.y * m.y * m.y)) : length(m);
    return outer + min(max(q.x, q.y), 0.0) - r;
}

vec3 groundAt(vec2 s, float lod) {
    vec2 uv = s / uView;
    if (uFlip > 0.5) uv.y = 1.0 - uv.y;
    return textureLod(uGround, uv, lod).rgb;
}
const vec3 LUMA = vec3(0.2126, 0.7152, 0.0722);
//@blur13
//@bevel

// model.py's frost: the ground blurred (a box of radius blur * short side), mixed with the tint, a little more
// contrast, then a bright line hugging the rim that is strongest at the top. The blur is a 3x3 gaussian of taps over a
// mip level of about half the box width, so it is smooth and costs nine reads.
float gaussianShadowFalloff(float z) {
    float c = clamp(z, -2.0, 2.0);
    float z2 = c * c;
    float poly = (((-0.0005269 * z2 + 0.0076296) * z2 - 0.0482727) * z2 + 0.1836938) * z2 - 0.565899;
    return clamp(0.5 + c * poly, 0.0, 1.0);
}

float depthBlurWidth(float d) {
    float k0 = uDepthA.y, k1 = uDepthA.z, k2 = uDepthA.w, k3 = uDepthB.x;
    float w0 = uDepthB.y, w1 = uDepthB.z, w2 = uDepthB.w, w3 = uDepthC.x;
    float r0 = clamp((d - k0) / max(k1 - k0, 1e-6), 0.0, 1.0);
    float r1 = clamp((d - k1) / max(k2 - k1, 1e-6), 0.0, 1.0);
    float r2 = clamp((d - k2) / max(k3 - k2, 1e-6), 0.0, 1.0);
    return w0 - (w0 - w1) * r0 - (w1 - w2) * r1 - (w2 - w3) * r2;
}

void main() {
    vec2 px = vec2(gl_FragCoord.x, uView.y - gl_FragCoord.y);
    vec3 tint = uTint.rgb;
    float tintAmount = uTint.a;
    float blurShare = uFrost.x;
    if (uAdaptExtra.x > 0.5) {
        float toneMix = clamp(uAdapt.x, 0.0, 1.0);
        float labels = clamp(uAdapt.y, 0.0, 1.0);
        float veil = clamp(uAdapt.z, 0.0, 1.0);
        float dim = clamp(uAdapt.w, 0.0, 1.0);
        vec3 darkTint = vec3(0.055, 0.055, 0.086);
        vec3 lightTint = vec3(0.94, 0.95, 0.97);
        if (uAdaptExtra.y > 0.5) {
            if (dim > 0.0) {
                tint = tint * (1.0 - dim);
                tintAmount = min(1.0, tintAmount + dim);
            }
            blurShare = max(blurShare, uAdaptExtra.z);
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
    vec2 half_ = uCard.zw * 0.5;
    vec2 f = px - uCard.xy - half_;
    float shortSide = min(uCard.z, uCard.w);
    float rad = min(uShape.x, shortSide * 0.5);
    float sharpRad = uShape.y > 0.5 ? min(rad * 1.25, shortSide * 0.5) : rad;
    float sdf = boxDistance(f, half_, sharpRad, uShape.y);
    float cover = clamp(0.5 - sdf, 0.0, 1.0);
    float shadowA = 0.0;
    float ringW = 0.0;
    if (uShadow.w > 0.0) {
        vec2 shOff = vec2(uShadow.x, uShadow.y) * shortSide;
        float shSdf = boxDistance(f - shOff, half_, sharpRad, uShape.y);
        float sizePx = max(uShadow.z * shortSide, 0.5);
        shadowA = clamp(uShadow.w * gaussianShadowFalloff(shSdf / sizePx), 0.0, 1.0);
    }
    if (uRingAlpha.x > 0.0) {
        vec2 rOff = vec2(uRing.z, uRing.w) * shortSide;
        float rSdf = boxDistance(f - rOff, half_, sharpRad, uShape.y);
        float blurPx = max(uRing.y * shortSide, 0.5);
        float r0 = rSdf / blurPx;
        float r1 = r0 + uRing.x * shortSide / blurPx;
        float band = clamp(gaussianShadowFalloff(r0 * 0.70710678) - gaussianShadowFalloff(r1 * 0.70710678), 0.0, 1.0);
        ringW = clamp(uRingAlpha.x * band, 0.0, 1.0);
    }
    if (cover <= 0.0) {
        float ext = shadowA;
        if (uRingAlpha.x > 0.0 && uRingAlpha.y < 0.5) ext = clamp(ext + ringW * (1.0 - ext), 0.0, 1.0);
        if (ext <= 0.0) discard;
        color = vec4(0.0, 0.0, 0.0, ext);
        return;
    }

    float rimW = exp(min(sdf, 0.0) / max(1.0, uExtra.y * shortSide));
    float width = max(1.0, 2.0 * blurShare * shortSide + 1.0 + uExtra.x * 0.1 * shortSide * rimW);   // the CPU box blur's width, wider toward the rim with blur-rim
    float lod = max(0.0, log2(width) - 2.0);
    vec3 blurred = vibrant(blur13(px, width * 0.35, lod), uExtra.z);
    if (uDepthA.x > 0.0) {
        float eff = depthBlurWidth(max(-sdf, 0.0) / shortSide);
        float deepWidth = max(1.0, 2.0 * (blurShare + uDepthA.x) * shortSide + 1.0 + uExtra.x * 0.1 * shortSide * rimW);
        float deepLod = max(0.0, log2(deepWidth) - 2.0);
        vec3 deep = vibrant(blur13(px, deepWidth * 0.35, deepLod), uExtra.z);
        blurred = mix(blurred, deep, eff);
    }
    vec3 outc = mix(blurred, tint, tintAmount);
    outc = 1.12 * (outc - 0.5) + 0.53;
    if (uFace.x != 1.0 || uFace.y != 0.0 || uFace.z != 1.0 || uFace.w > 0.0) {
        float y = dot(outc, LUMA);
        outc = clamp(vec3((uFace.x - uFace.y) * y + uFace.y) + uFace.z * (outc - vec3(y)), 0.0, 1.0);
        if (uFace.w > 0.0) outc = mix(outc, uFaceFill.rgb, clamp(uFace.w, 0.0, 1.0));
    }
    if (uFaceFill.a > 0.0) {
        float y = dot(outc, LUMA);
        if (y > 0.0) outc *= min(1.0, uFaceFill.a / y);
    }
    float inside = -min(sdf, 0.0);
    float rim = exp(-inside / (0.008 * shortSide));
    float top = clamp(0.5 - f.y / uCard.w, 0.0, 1.0);
    outc += rim * (0.18 + 0.30 * top) * uFrost.y * uFrost.z;
    if (uRingAlpha.x > 0.0) {
        float rw = clamp(ringW * (uRingAlpha.y > 0.5 ? cover : 1.0), 0.0, 1.0);
        outc = mix(outc, vec3(0.0), rw);
    }
    color = vec4(clamp(outc, 0.0, 1.0), cover);
}
"""


IMAGE = """#version 410 core
uniform sampler2D uImage;
uniform vec2 uView;
uniform vec4 uRect;        // left, top, width, height, device px
out vec4 color;
void main() {
    vec2 px = vec2(gl_FragCoord.x, uView.y - gl_FragCoord.y);
    vec2 uv = (px - uRect.xy) / uRect.zw;
    if (any(lessThan(uv, vec2(0.0))) || any(greaterThan(uv, vec2(1.0)))) discard;
    color = texture(uImage, uv);
}
"""

# GLASS_CAPTURE: copies a rect of the scene into a (possibly smaller) capture texture, box-filtered
# `taps` x `taps` per axis. uCard is the source rect in the scene's device px, uView the output
# texture size, uShape.xy the scene's full size and uShape.z the box taps. Matches the RHI
# capture pass, with a top-left source coordinate from the framebuffer's bottom-up rows.
CAPTURE = """#version 410 core
uniform sampler2D uGround;
uniform vec2 uView;        // output capture texture size, device px
uniform vec4 uCard;        // source rect: left, top, width, height, scene device px
uniform vec4 uShape;       // source scene size xy, box taps per axis z
uniform float uFlip;       // 1: the source is a framebuffer texture (stored bottom up)
out vec4 color;
void main() {
    vec2 px = vec2(gl_FragCoord.x, uView.y - gl_FragCoord.y);
    vec2 scale = uView.xy / uCard.zw;            // output texels per source pixel
    vec2 center = uCard.xy + px / scale;         // source pixel at this output texel's centre
    int n = int(uShape.z + 0.5);
    vec3 sum = vec3(0.0);
    for (int j = 0; j < 4; j++) {
        if (j >= n) break;
        for (int i = 0; i < 4; i++) {
            if (i >= n) break;
            vec2 off = (vec2(float(i), float(j)) + 0.5) / float(n) - 0.5;
            vec2 uv = (center + off / scale) / uShape.xy;
            if (uFlip > 0.5) uv.y = 1.0 - uv.y;
            sum += textureLod(uGround, uv, 0.0).rgb;
        }
    }
    color = vec4(sum / float(n * n), 1.0);
}
"""


# GLASS_GROUP: GLASS for a merged group of liquid panes -- one pass per group, polynomial smooth-min over the members'
# SDFs (see mergeGroups/mergeK below). uCard is the group's bounding box, uRects/uRadii the members. Everything
# downstream of the field (bevel, Snell, dispersion, rims, bleed) reads only sdf/d0/grad, so it follows the merge.
GLASS_GROUP = """#version 410 core
uniform sampler2D uGround;
uniform vec2 uView;        // framebuffer size, device px
uniform vec4 uCard;        // group bounding box: left, top, width, height, device px
uniform vec4 uShape;       // capture rect origin xy, inverse size zw
uniform float uShort;      // shortest side of the smallest member, device px
uniform vec4 uLens;        // depth share, bend, zoom, highlight colour bias
uniform vec4 uSplit;       // dispersion, middle dispersion, saturate, blur share
uniform vec4 uTint;        // rgb, amount (first member fallback)
uniform vec4 uTints[8];    // per-member tint: rgb, amount
uniform vec4 uLook;        // haze, shine, light x, light y
uniform vec4 uExtra;       // blur-rim, blur-falloff, vibrancy, edge-bleed
uniform vec4 uFill;        // fill rim colour rgb, amount
uniform vec4 uFace;        // face transfer: white, black, saturation, fill alpha
uniform vec4 uFaceFill;    // face fill rgb, max luminance (0 off)
uniform vec4 uBlurFill;    // blur fill radius share, lighten, darken, normal
uniform vec4 uHighlight;   // directional rim amount, spread (radians), height, offset
uniform vec4 uShadow;      // drop shadow: offset x, offset y, size share, alpha
uniform vec4 uRing;        // ring shadow: width share, blur share, offset x, offset y
uniform vec4 uRingAlpha;   // ring shadow: alpha, mask (1 inside), unused, unused
uniform vec4 uDepthA;      // depth blur: radius share, knot 0, knot 1, knot 2
uniform vec4 uDepthB;      // depth blur: knot 3, width 0, width 1, width 2
uniform vec4 uDepthC;      // depth blur: width 3, unused, unused, unused
uniform vec4 uRimDisp;     // rim-only dispersion: displacement share, band width share, unused, unused
uniform vec4 uHighlightAngle; // highlight direction x, y, 1 when an explicit angle is set, unused
uniform vec4 uAdapt;       // adaptive look: mix, labels, veil, dim
uniform vec4 uAdaptExtra;  // active, clear kind, clear frost blur share, group tint fade px
uniform float uRimGain;    // key rim multiplier (0 for the website base picture)
uniform float uFlip;
uniform float uSnell[257];
uniform int uCount;        // members in this group (1..8)
uniform float uK[64];      // per-pair smooth-min width, device px: uK[i*8+j] (symmetric, 0 = plain union); scaled by edge facing in groupField
uniform float uSquircle;   // 1 when any member uses squircle corners
uniform vec4 uRects[8];    // member: left, top, width, height, device px
uniform vec4 uRadii[8];    // member: sharp radius, bevel turn radius, squircle flag, unused
uniform float uCaptureScale; // capture texels per device pixel
out vec4 color;

float boxDistance(vec2 f, vec2 half_, float r, float squircle) {
    vec2 q = abs(f) - half_ + r;
    vec2 m = max(q, 0.0);
    float sq = (squircle > 0.5 && r < min(half_.x, half_.y)) ? 1.0 : 0.0;  // r >= half the short side: circle/capsule
    float outer = sq > 0.5 ? sqrt(sqrt(m.x * m.x * m.x * m.x + m.y * m.y * m.y * m.y)) : length(m);
    return outer + min(max(q.x, q.y), 0.0) - r;
}

vec3 groundAt(vec2 s, float lod) {
    // The capture texture covers the rect (origin uShape.xy, size 1 / uShape.zw) of the scene.
    vec2 uv = (s - uShape.xy) * uShape.zw;
    if (uFlip > 0.5) uv.y = 1.0 - uv.y;
    return textureLod(uGround, uv, lod).rgb;
}
const vec3 LUMA = vec3(0.2126, 0.7152, 0.0722);
//@blur13
//@bevel

float smin(float a, float b, float k) {
    if (k <= 0.0) return min(a, b);
    float h = clamp(0.5 + 0.5 * (b - a) / k, 0.0, 1.0);
    return mix(b, a, h) - k * h * (1.0 - h);
}

float gaussianShadowFalloff(float z) {
    float c = clamp(z, -2.0, 2.0);
    float z2 = c * c;
    float poly = (((-0.0005269 * z2 + 0.0076296) * z2 - 0.0482727) * z2 + 0.1836938) * z2 - 0.565899;
    return clamp(0.5 + c * poly, 0.0, 1.0);
}

float depthBlurWidth(float d) {
    float k0 = uDepthA.y, k1 = uDepthA.z, k2 = uDepthA.w, k3 = uDepthB.x;
    float w0 = uDepthB.y, w1 = uDepthB.z, w2 = uDepthB.w, w3 = uDepthC.x;
    float r0 = clamp((d - k0) / max(k1 - k0, 1e-6), 0.0, 1.0);
    float r1 = clamp((d - k1) / max(k2 - k1, 1e-6), 0.0, 1.0);
    float r2 = clamp((d - k2) / max(k3 - k2, 1e-6), 0.0, 1.0);
    return w0 - (w0 - w1) * r0 - (w1 - w2) * r1 - (w2 - w3) * r2;
}

float memberField(vec2 px, int i, int bevel) {
    vec4 rc = uRects[i];
    vec4 rr = uRadii[i];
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
    vec4 rc = uRects[i];
    vec4 rr = uRadii[i];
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
        if (i >= uCount) break;
        d[i] = memberField(px, i, bevel);
        n[i] = memberNormal(px, i, bevel);
    }
    float v = d[0];
    for (int i = 0; i < 8; i++) {
        if (i >= uCount) break;
        for (int j = i + 1; j < 8; j++) {
            if (j >= uCount) break;
            float k = uK[i * 8 + j];
            float facing = k > 0.0 ? clamp(0.5 - 0.5 * dot(n[i], n[j]), 0.0, 1.0) : 0.0;
            v = min(v, smin(d[i], d[j], k * facing));
        }
    }
    return v;
}

float snell(float x) {
    float t = clamp(x, 0.0, 1.0) * 256.0;
    int i = min(int(t), 255);
    return mix(uSnell[i], uSnell[i + 1], t - float(i));
}

void main() {
    vec2 px = vec2(gl_FragCoord.x, uView.y - gl_FragCoord.y);
    float saturate = uSplit.z;
    float haze = uLook.x;
    float blurShare = uSplit.w;
    float toneMix = 0.0, labels = 0.0, veil = 0.0, dim = 0.0, clearKind = 0.0;
    if (uAdaptExtra.x > 0.5) {
        toneMix = clamp(uAdapt.x, 0.0, 1.0);
        labels = clamp(uAdapt.y, 0.0, 1.0);
        veil = clamp(uAdapt.z, 0.0, 1.0);
        dim = clamp(uAdapt.w, 0.0, 1.0);
        if (uAdaptExtra.y > 0.5) {
            clearKind = 1.0;
            blurShare = max(blurShare, uAdaptExtra.z);
        } else {
            if (veil > 0.0) {
                haze = min(1.0, haze + 0.5 * veil);
                saturate = saturate * (1.0 - veil);
            }
        }
    }
    float shortSide = uShort;
    // Shadow-only pixels leave before the centre/weight loop: otherwise every pixel in a large shadow pad pays
    // for all eight member fields and their exponentials just to be discarded below.
    float sdf = groupField(px, 0);
    float cover = clamp(0.5 - sdf, 0.0, 1.0);
    float shadowA = 0.0;
    float ringW = 0.0;
    if (uShadow.w > 0.0) {
        vec2 shOff = vec2(uShadow.x, uShadow.y) * shortSide;
        float shSdf = groupField(px - shOff, 0);
        float sizePx = max(uShadow.z * shortSide, 0.5);
        shadowA = clamp(uShadow.w * gaussianShadowFalloff(shSdf / sizePx), 0.0, 1.0);
    }
    if (uRingAlpha.x > 0.0) {
        vec2 rOff = vec2(uRing.z, uRing.w) * shortSide;
        float rSdf = groupField(px - rOff, 0);
        float blurPx = max(uRing.y * shortSide, 0.5);
        float r0 = rSdf / blurPx;
        float r1 = r0 + uRing.x * shortSide / blurPx;
        float band = clamp(gaussianShadowFalloff(r0 * 0.70710678) - gaussianShadowFalloff(r1 * 0.70710678), 0.0, 1.0);
        ringW = clamp(uRingAlpha.x * band, 0.0, 1.0);
    }
    if (cover <= 0.0) {
        float ext = shadowA;
        if (uRingAlpha.x > 0.0 && uRingAlpha.y < 0.5) ext = clamp(ext + ringW * (1.0 - ext), 0.0, 1.0);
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
        if (i >= uCount) break;
        dm[i] = memberField(px, i, 0);
        dmin = min(dmin, dm[i]);
    }
    vec2 cen = vec2(0.0);
    vec2 size = vec2(0.0);
    float wsum = 0.0;
    float tau = max(1.0, 0.3 * shortSide);
    for (int i = 0; i < 8; i++) {
        if (i >= uCount) break;
        float w = exp(-(dm[i] - dmin) / tau);
        cen += w * (uRects[i].xy + uRects[i].zw * 0.5);
        size += w * uRects[i].zw;
        wsum += w;
    }
    cen /= wsum;
    size /= wsum;
    vec2 half_ = size * 0.5;
    vec2 f = px - cen;
    float sdfN = sdf;
    if (uSquircle > 0.5) {
        vec2 gs = vec2(groupField(px + vec2(1.0, 0.0), 0) - groupField(px - vec2(1.0, 0.0), 0),
                       groupField(px + vec2(0.0, 1.0), 0) - groupField(px - vec2(0.0, 1.0), 0));
        sdfN = sdf / max(0.5 * length(gs), 0.5);
    }

    float depth = max(2.0, uLens.x * shortSide);
    float d0 = groupField(px, 1);
    vec2 grad = vec2(groupField(px + vec2(1.0, 0.0), 1) - groupField(px - vec2(1.0, 0.0), 1),
                     groupField(px + vec2(0.0, 1.0), 1) - groupField(px - vec2(0.0, 1.0), 1));
    vec2 o = grad / max(length(grad), 1e-6);
    float x = bevelHeight(d0, depth);
    float into = 0.0;
    for (int i = 0; i < 8; i++) {
        if (i >= uCount) break;
        vec4 rc = uRects[i];
        vec4 rr = uRadii[i];
        vec2 hf = rc.zw * 0.5;
        vec2 ff = px - rc.xy - hf;
        vec2 qq = abs(ff) - hf + rr.y;
        into = max(into, smoothstep(0.0, 0.5 * rr.y, min(qq.x, qq.y)));
    }

    float bend = min(uLens.y, 1.0);
    float u = 1.0 - x;
    float pull = bend * depth * snell(x);
    float zoom = max(0.25, uLens.z);
    float dispersion = uSplit.x;
    float rimW = exp(min(sdfN, 0.0) / max(1.0, uExtra.y * shortSide));
    // the CPU's soft picture is three box passes of radius max(1, blur * short / 2): a Gaussian of sigma sqrt(r (r + 1)),
    // which a disc of radius sqrt(2) sigma matches; blur-rim widens it toward the rim
    float boxR = max(1.0, floor(blurShare * shortSide * 0.5));
    float blurW = 2.0 * (1.4142 * sqrt(boxR * (boxR + 1.0)) + 0.5 * uExtra.x * 0.05 * shortSide * rimW);
    // uCaptureScale is the capture scale (capture texels per device px): a coarse capture needs a finer mip for the same blur.
    float capScale = max(uCaptureScale, 0.01);
    float softLod = max(0.0, log2(0.5 * blurW * capScale) - 1.0);
    float softMix = mix(x, 1.0, min(uExtra.x, 1.0) * rimW);
    float depthEff = depthBlurWidth(max(-sdfN, 0.0) / shortSide);
    float deepBoxR = max(1.0, floor((uSplit.w + uDepthA.x) * shortSide * 0.5));
    float deepW = 2.0 * (1.4142 * sqrt(deepBoxR * (deepBoxR + 1.0)) + 0.5 * uExtra.x * 0.05 * shortSide * rimW);
    float deepLod = max(0.0, log2(0.5 * deepW) - 1.0);
    vec3 shown;
    for (int c = 0; c < 3; c++) {
        float k = 1.0 - float(c);
        float zk = zoom * (1.0 + 0.03 * uSplit.y * dispersion * k * (1.0 - into));
        float reach = pull * (1.0 + 0.08 * dispersion * k * (1.0 - into));
        vec2 s = cen + f / zk - o * reach;
        vec3 v = mix(groundAt(s, 0.0), blur13(s, 0.5 * blurW, softLod), softMix);
        if (uDepthA.x > 0.0 && depthEff > 0.0) {
            vec3 vd = mix(groundAt(s, 0.0), blur13(s, 0.5 * deepW, deepLod), softMix);
            v = mix(v, vd, depthEff);
        }
        v = vibrant(v, uExtra.z);
        if (c == 0) shown.r = v.r; else if (c == 1) shown.g = v.g; else shown.b = v.b;
    }
    float grey = dot(shown, LUMA);
    shown = clamp(vec3(grey) + (shown - vec3(grey)) * saturate, 0.0, 1.0);
    if (uBlurFill.x > 0.0 && (uBlurFill.y + uBlurFill.z + uBlurFill.w) > 0.0) {
        float fillR = max(1.0, floor(uBlurFill.x * shortSide * 0.5));
        float fillW = 2.0 * 1.4142 * sqrt(fillR * (fillR + 1.0));
        float fillLod = max(0.0, log2(0.5 * fillW) - 1.0);
        vec3 fill = blur13(px, 0.5 * fillW, fillLod);
        float lighten = clamp(uBlurFill.y, 0.0, 1.0);
        float darken = clamp(uBlurFill.z, 0.0, 1.0);
        float normal = clamp(uBlurFill.w, 0.0, 1.0);
        float sharedW = lighten + darken;
        if (sharedW > 1.0) { lighten /= sharedW; darken /= sharedW; }
        vec3 blended = lighten * max(shown, fill) + darken * min(shown, fill) + (1.0 - lighten - darken) * shown;
        shown = mix(blended, fill, normal);
    }
    if (uFace.x != 1.0 || uFace.y != 0.0 || uFace.z != 1.0 || uFace.w > 0.0) {
        float y = dot(shown, LUMA);
        shown = clamp(vec3((uFace.x - uFace.y) * y + uFace.y) + uFace.z * (shown - vec3(y)), 0.0, 1.0);
        if (uFace.w > 0.0) shown = mix(shown, uFaceFill.rgb, clamp(uFace.w, 0.0, 1.0));
    }
    float inner = exp(min(sdfN, 0.0) / (0.18 * shortSide));
    vec3 tint = uTint.rgb;
    float tintAmount = uTint.a;
    float tintFade = max(uAdaptExtra.w, 1.0);
    vec3 tintAcc = vec3(0.0);
    float amtAcc = 0.0;
    float tintSum = 0.0;
    for (int i = 0; i < 8; i++) {
        if (i >= uCount) break;
        float w = clamp(1.0 - max(dm[i], 0.0) / tintFade, 0.0, 1.0);
        if (w <= 0.0) continue;
        vec3 ti = uTints[i].rgb;
        float ai = uTints[i].a;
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
    if (uFaceFill.a > 0.0) {
        float y = dot(shown, LUMA);
        if (y > 0.0) shown *= min(1.0, uFaceFill.a / y);
    }
    vec2 light = normalize(uLook.zw);
    float side = dot(f, light) / (0.5 * length(size));
    shown = clamp(shown * (1.0 + 0.10 * side) + 0.04 * max(side, 0.0), 0.0, 1.0);
    if (uRimDisp.x > 0.0) {
        float bandW = max(uRimDisp.y * shortSide, 1.0);
        float edge = clamp(1.0 + min(sdfN, 0.0) / bandW, 0.0, 1.0);
        float mag = uRimDisp.x * shortSide * edge;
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
    if (uExtra.w > 0.0) {
        float out_ = 0.03 * shortSide + 3.0;
        vec3 beyond = edgeFan(px - o * d0, o, out_, max(0.0, log2(out_ * capScale) - 1.0));
        shown = mix(shown, vibrant(beyond, uExtra.z), clamp(uExtra.w * 0.75 * exp(min(sdfN, 0.0) / max(2.0, 0.05 * shortSide)), 0.0, 1.0));
    }
    if (haze > 0.0) {
        float top = clamp(0.5 - f.y / size.y, 0.0, 1.0);
        shown = mix(shown, vec3(0.62), haze * (0.16 * x * x + 0.10 * top * x));
    }
    if (uLook.y > 0.0) {
        // the merged boundary's own normal (the rim light follows the group field)
        vec2 n = o;
        float band = exp(min(sdfN, 0.0) / max(1.5, 0.014 * shortSide));
        float towards = dot(n, light);
        float facing = pow(max(towards, 0.0), 2.0) * 0.9 + pow(max(-towards, 0.0), 2.0) * 0.35 + 0.12;
        shown = mix(shown, vec3(1.0), clamp(band * facing * uLook.y * uRimGain, 0.0, 1.0));
        if (uFill.a > 0.0) {
            float bandF = exp(min(sdfN, 0.0) / max(3.0, 0.045 * shortSide));
            float away = 0.3 + 0.7 * max(-towards, 0.0);
            shown = mix(shown, mix(uFill.rgb, vec3(1.0), 0.3), clamp(bandF * away * uLook.y * uFill.a * 0.45, 0.0, 1.0));
        }
        float hair = clamp(1.0 + sdfN / 1.25, 0.0, 1.0) * (0.08 + 0.13 * o.y * o.y);
        shown = mix(shown, vec3(1.0), hair * uLook.y);
        if (uHighlight.x > 0.0) {
            float bandW = max(1.0, 0.03 * uHighlight.z * shortSide);
            float d = sdfN - uHighlight.w * bandW;
            float band2 = exp(min(d, 0.0) / bandW);
            float align = dot(o, uHighlightAngle.z > 0.5 ? uHighlightAngle.xy : light);
            float spread = cos(uHighlight.y);
            float lobe = clamp((align - spread) / max(1.0 - spread, 1e-6), 0.0, 1.0);
            float amountFactor = 1.0 / max(uHighlight.x, 1e-6) - 2.0;
            float response = lobe / max(amountFactor * (1.0 - lobe) + 1.0, 1e-6);
            float hl = clamp(band2 * response * uLook.y, 0.0, 1.0);
            shown = mix(shown, vec3(1.0), hl);
            if (uLens.w != 0.0) {
                shown = clamp((vec3(1.0) + uLens.w * hl * (vec3(3.0) - 2.0 * shown)) * shown, 0.0, 1.0);
            }
        }
    }
    if (uRingAlpha.x > 0.0) {
        float rw = clamp(ringW * (uRingAlpha.y > 0.5 ? cover : 1.0), 0.0, 1.0);
        shown = mix(shown, vec3(0.0), rw);
    }
    color = vec4(shown, cover);
}
"""


def _rectGap(a, b):
	"""Axis gaps between two rects (x, y, w, h): (dx, dy); 0 when they overlap."""
	dx = max(b[0] - (a[0] + a[2]), a[0] - (b[0] + b[2]), 0.0)
	dy = max(b[1] - (a[1] + a[3]), a[1] - (b[1] + b[3]), 0.0)
	return dx, dy


def mergeK(mergeDistance, gap):
	"""Smooth-min width for a pair `gap` apart (px), from the NSGlassEffectContainerView measurements:
	M when gap >= M/2 (the bridge threshold), M^2 / (2 (M - gap)) below that, 0 at or beyond M."""
	if mergeDistance <= 0.0 or gap >= mergeDistance:
		return 0.0
	return min(mergeDistance, 0.5 * mergeDistance * mergeDistance / max(mergeDistance - gap, 1e-3))


def mergeGroups(rects, mergeDistance):
	"""Connected components under a proximity rule measured from macOS's glass containers: both axis gaps below `mergeDistance` (Chebyshev).
	`rects` are (x, y, w, h) in the same units as `mergeDistance`. Returns lists of member indexes."""
	n = len(rects)
	parent = list(range(n))

	def find(i):
		while parent[i] != i:
			parent[i] = parent[parent[i]]
			i = parent[i]
		return i

	for i in range(n):
		for j in range(i + 1, n):
			dx, dy = _rectGap(rects[i], rects[j])
			if dx < mergeDistance and dy < mergeDistance:
				ri, rj = find(i), find(j)
				if ri != rj:
					parent[rj] = ri
	groups = {}
	for i in range(n):
		groups.setdefault(find(i), []).append(i)
	return list(groups.values())


def mergePairs(rects, members, mergeDistance):
	"""Per-pair kernel for a group: {(a, b): k} for pairs inside the proximity window (0 = plain union)."""
	pairs = {}
	for a in range(len(members)):
		for b in range(a + 1, len(members)):
			dx, dy = _rectGap(rects[members[a]], rects[members[b]])
			if dx < mergeDistance and dy < mergeDistance:
				pairs[(a, b)] = mergeK(mergeDistance, max(dx, dy))
	return pairs


def useCoreProfile():
	"""Call before the QApplication exists: macOS only gives 4.1 core if it is asked for up front."""
	fmt = QSurfaceFormat()
	fmt.setVersion(4, 1)
	fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
	QSurfaceFormat.setDefaultFormat(fmt)


GL_TEXTURE_2D = 0x0DE1
GL_TEXTURE_MIN_FILTER = 0x2801
GL_TEXTURE_MAG_FILTER = 0x2800
GL_TEXTURE_WRAP_S = 0x2802
GL_TEXTURE_WRAP_T = 0x2803
GL_LINEAR = 0x2601
GL_LINEAR_MIPMAP_LINEAR = 0x2703
GL_CLAMP_TO_EDGE = 0x812F
GL_TEXTURE0 = 0x84C0


_glass = None


def _edgeTable(edge):
	"""glass.edgeTable from the package model (cached there)."""
	from . import model
	return model.edgeTable(edge)


def _set_layers(p, s, *, rim_dispersion=True, highlight_angle=True):
	"""Set the opt-in shadow, depth-blur, rim-dispersion and highlight-angle uniforms from a Glass style."""
	loc = p.uniformLocation
	if loc('uShadow') >= 0:
		ox, oy = s.shadowOffset
		p.setUniformValue(loc('uShadow'), float(ox), float(oy + s.shadowHeight), float(s.shadowSize), float(s.shadowAlpha))
	if loc('uRing') >= 0:
		rx, ry = s.ringShadowOffset
		p.setUniformValue(loc('uRing'), float(s.ringShadowWidth), float(s.ringShadowBlur), float(rx), float(ry))
	if loc('uRingAlpha') >= 0:
		p.setUniformValue(loc('uRingAlpha'), float(s.ringShadowAlpha), 1.0 if s.ringShadowMask else 0.0, 0.0, 0.0)
	if loc('uDepthA') >= 0:
		k0, k1, k2, k3 = s.depthBlurKnots
		w0, w1, w2, w3 = s.depthBlurWidths
		p.setUniformValue(loc('uDepthA'), float(s.depthBlur), float(k0), float(k1), float(k2))
		p.setUniformValue(loc('uDepthB'), float(k3), float(w0), float(w1), float(w2))
		p.setUniformValue(loc('uDepthC'), float(w3), 0.0, 0.0, 0.0)
	if rim_dispersion and loc('uRimDisp') >= 0:
		p.setUniformValue(loc('uRimDisp'), float(s.rimDispersion), float(s.rimDispersionWidth), 0.0, 0.0)
	if highlight_angle and loc('uHighlightAngle') >= 0:
		if s.highlightAngle is not None:
			dx, dy = math.cos(float(s.highlightAngle)), math.sin(float(s.highlightAngle))
			use = 1.0
		else:
			lx, ly = s.light
			norm = math.hypot(lx, ly) or 1.0
			dx, dy, use = lx / norm, ly / norm, 0.0
		p.setUniformValue(loc('uHighlightAngle'), float(dx), float(dy), float(use), 0.0)


def _setAdaptUniforms(program, loc, card, short_side, fade=None):
	"""Set the two adaptive-look uniform vectors for `card` (zeros when it has no look)."""
	look = getattr(card, 'look', None)
	kind = getattr(card, 'adaptiveKind', 'regular') or 'regular'
	adapt, extra = readability.adapt_uniforms(look, kind, short_side)
	if fade is not None:
		extra = (*extra[:3], float(fade))
	program.setUniformValue(loc('uAdapt'), *(float(v) for v in adapt))
	program.setUniformValue(loc('uAdaptExtra'), *(float(v) for v in extra))


class GpuGround(QOpenGLWidget):
	"""Composites the whole stage on the GPU, bottom to top: the ground, then each card in its stacking order. A CPU
	card's face is drawn as a picture; a GPU card first copies what has been drawn so far (ground and every card
	below it) and bends that, so glass refracts the glass beneath it. `items()` gives the cards bottom first; each has
	`geometry()`, and either `face` (a QImage, a CPU card) or `style`, `radius` and `squircle` (a GPU card).

	Merged groups read a retained, region-limited backdrop capture (see `borosilicate.capture`); `captureScale`,
	`captureCacheSize`, `frameCaptures` and `captureTotals` mirror `RhiGround`."""

	failed = Signal(str)

	def __init__(self, image: QImage, items, scale):
		super().__init__()
		fmt = QSurfaceFormat()
		fmt.setVersion(4, 1)
		fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
		self.setFormat(fmt)
		self._pendingImage = None
		self.image = image
		self.items = items
		self.scale = scale
		self._telemetry = _telemetry.resolve_telemetry(None)
		self.ok = False
		self.error = ''
		self._failed_sent = False
		self.faces = {}  # card -> (QImage key, QOpenGLTexture)
		self.merge = False            # merge nearby liquid cards into one smooth-min pass per group (off by default)
		self.mergeDistance = 80.0     # proximity / smooth-min distance, logical px (scaled by the device pixel ratio)
		self._clock = time.perf_counter
		self.frames = collections.deque(maxlen=240)  # (start, paint ms, gpu cards)
		# Retained shared backdrop capture for merged groups: one capture per distinct input state,
		# kept across frames and reused by every group that reads the same state at the same scale.
		self._captureScale = 'full'
		self.captureCacheSize = 4
		self._captures = {}
		self._captureCache = _capture.CaptureCache(self.captureCacheSize)
		self.frameCaptures = collections.deque(maxlen=240)
		self.captureTotals = {'frames': 0, 'groups': 0, 'plans': 0, 'captures': 0, 'hits': 0,
		                      'capturedPixels': 0, 'reusedPixels': 0, 'fullPixels': 0}

	@staticmethod
	def _normaliseCaptureScale(value):
		"""`'full'` (device resolution, the default), `'auto'` (perceptual chooser) or a scale in (0, 1]."""
		return _capture.normaliseCaptureScale(value)

	@property
	def captureScale(self):
		"""Merged-group capture resolution: `'full'` (default), `'auto'` or a fixed scale in (0, 1]."""
		return self._captureScale

	@captureScale.setter
	def captureScale(self, value):
		self._captureScale = self._normaliseCaptureScale(value)

	def resetCaptureStats(self):
		"""Clear the per-frame capture records and totals (for benchmarks and tests)."""
		self.frameCaptures.clear()
		for key in self.captureTotals:
			self.captureTotals[key] = 0

	def setImage(self, image: QImage):
		"""Replace the ground image (in device pixels); its GL texture is rebuilt on the next paint."""
		self.image = image
		self._pendingImage = image
		self.update()

	def initializeGL(self):
		try:
			self.vao = QOpenGLVertexArrayObject(self)
			self.vao.create()
			self.ground = self._program(GROUND)
			self.glass = self._program(GLASS)
			self.glass_group = self._program(GLASS_GROUP)
			self.capture = self._program(CAPTURE)
			self.frost = self._program(FROST)
			self.picture = self._program(IMAGE)
			self.texture = QOpenGLTexture(self.image.convertToFormat(QImage.Format.Format_RGBA8888), QOpenGLTexture.MipMapGeneration.GenerateMipMaps)
			self.texture.setMinificationFilter(QOpenGLTexture.Filter.LinearMipMapLinear)
			self.texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
			self.texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
			self.scene = self.copy = None
			self._captures = {}
			self._captureCache.clear()
			self.ok = True
			self.context().aboutToBeDestroyed.connect(self._release)  # the context is current again then, so textures can go
			import atexit, weakref
			ref = weakref.ref(self)
			# a script that exits without closing the view never emits aboutToBeDestroyed before the textures are collected
			atexit.register(lambda: ref() is not None and ref()._release())
		except Exception as error:  # a missing GL is a message on the card, not a crash
			self._fail(error)

	def _fail(self, message):
		self.error = str(message or 'OpenGL initialization failed')
		if not self._failed_sent:
			self._failed_sent = True
			self.failed.emit(self.error)

	def paintEvent(self, event):
		super().paintEvent(event)
		if not self.ok:
			if self.isValid():
				self._fail(self.error or 'OpenGL shaders failed to initialize')
			else:
				self._fail(self.error or 'QOpenGLWidget is not supported on this platform')

	def _release(self):
		"""Free every GL object while the widget's context is current (QOpenGLTexture.destroy needs one)."""
		if not self.faces and getattr(self, 'texture', None) is None:
			return
		try:
			if self.context() is None:
				return
			self.makeCurrent()
		except RuntimeError:  # the C++ widget or its context is already gone
			return
		try:
			for _key, texture in list(self.faces.values()):
				texture.destroy()
			self.faces = {}
			texture = getattr(self, 'texture', None)
			if texture is not None:
				texture.destroy()
				self.texture = None
			self._clearCaptures()
			self.scene = self.copy = None
		finally:
			self.doneCurrent()

	def closeEvent(self, event):
		self._release()
		super().closeEvent(event)

	def _program(self, source):
		program = QOpenGLShaderProgram(self)
		if not program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, VERTEX):
			raise RuntimeError(program.log())
		if not program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, source.replace('//@blur13', BLUR13).replace('//@bevel', BEVEL)):
			raise RuntimeError(program.log())
		if not program.link():
			raise RuntimeError(program.log())
		return program

	def _targets(self, w, h):
		from PySide6.QtCore import QSize
		from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat
		if self.scene is None or self.scene.size() != QSize(w, h):
			self._clearCaptures()
			fmt = QOpenGLFramebufferObjectFormat()
			fmt.setInternalTextureFormat(0x8058)  # GL_RGBA8
			fmt.setMipmap(True)
			self.scene = QOpenGLFramebufferObject(QSize(w, h), fmt)
			self.copy = QOpenGLFramebufferObject(QSize(w, h), fmt)

	# --- retained shared backdrop capture (merged groups) ---------------------------------------------------

	def _clearCaptures(self):
		for entry in list(self._captures.values()):
			self._destroyCapture(entry)
		self._captures = {}
		self._captureCache.clear()

	def _destroyCapture(self, entry):
		# QOpenGLFramebufferObject frees its texture and render buffers when released or collected.
		fbo = entry.get('fbo')
		if fbo is not None:
			try:
				fbo.release()
			except Exception:
				pass

	def _newCaptureEntry(self, size):
		from PySide6.QtCore import QSize
		from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat
		fmt = QOpenGLFramebufferObjectFormat()
		fmt.setInternalTextureFormat(0x8058)  # GL_RGBA8
		fmt.setMipmap(True)
		fbo = QOpenGLFramebufferObject(QSize(int(size[0]), int(size[1])), fmt)
		return {'fbo': fbo, 'size': (int(size[0]), int(size[1]))}

	def _baseDigest(self, vw, vh, dpr, ydown=0.0, flip_rt=1.0):
		image = self.image
		valid = image is not None and not image.isNull()
		key = image.cacheKey() if valid else 0
		size = (image.width(), image.height()) if valid else (0, 0)
		return _capture.sceneDigest(vw, vh, dpr, ydown, flip_rt, key, size)

	def _captureScaleFor(self, style, short, dpr):
		return _capture.captureScaleFor(style, short, dpr, self._captureScale)

	def _capturePlan(self, ops, vw, vh, dpr, ydown=0.0, flip_rt=1.0):
		"""Capture requests for the merged groups, grouped into shared captures, and each op's plan."""
		if not self.merge:
			return [], {}
		base = self._baseDigest(vw, vh, dpr, ydown, flip_rt)
		return _capture.planGroupCaptures(ops, base, vw, vh, dpr, capture_scale=self._captureScale)

	def _face(self, card):
		image = card.face
		key = image.cacheKey()
		hit = self.faces.get(card)
		if hit is None or hit[0] != key:
			if hit is not None:
				hit[1].destroy()
			texture = QOpenGLTexture(image.convertToFormat(QImage.Format.Format_RGBA8888), QOpenGLTexture.MipMapGeneration.DontGenerateMipMaps)
			texture.setMinificationFilter(QOpenGLTexture.Filter.Linear)
			texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
			texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
			hit = (key, texture)
			self.faces[card] = hit
		return hit[1]

	def paintGL(self):
		start = self._clock()
		tel = self._telemetry
		active = tel is not None and tel.enabled
		if active:
			tel_start = tel.now()
			with tel.time('gpu.paint'):
				redrawn = self._paint(tel)
			ms = (tel.now() - tel_start) * 1000.0
		else:
			redrawn = self._paint(None)
		self.context().functions().glFlush()
		self.frames.append((start, (self._clock() - start) * 1000, sum(1 for c in self.items() if hasattr(c, 'gl'))))
		if active:
			tel.frame(tel_start, redrawn or (), ms=ms)
		if self.continuous:
			self.update()

	continuous = False

	def _paint(self, tel=None):
		f = self.context().functions()
		if not self.ok:
			f.glClearColor(0.3, 0, 0, 1)
			f.glClear(GL_COLOR_BUFFER_BIT)
			return None
		if self._pendingImage is not None:
			self.texture.destroy()
			self.texture = QOpenGLTexture(self._pendingImage.convertToFormat(QImage.Format.Format_RGBA8888), QOpenGLTexture.MipMapGeneration.GenerateMipMaps)
			self.texture.setMinificationFilter(QOpenGLTexture.Filter.LinearMipMapLinear)
			self.texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
			self.texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
			self._pendingImage = None
		from PySide6.QtCore import QRect
		from PySide6.QtOpenGL import QOpenGLFramebufferObject
		dpr = self.devicePixelRatioF()
		vw, vh = int(round(self.width() * dpr)), int(round(self.height() * dpr))
		self._targets(vw, vh)
		whole = QRect(0, 0, vw, vh)
		self.vao.bind()
		f.glViewport(0, 0, vw, vh)
		# the ground into the scene
		self.scene.bind()
		self.texture.bind(0)
		g = self.ground
		g.bind()
		g.setUniformValue1i(g.uniformLocation('uGround'), 0)
		g.setUniformValue(g.uniformLocation('uView'), float(vw), float(vh))
		g.setUniformValue1f(g.uniformLocation('uFlip'), 0.0)
		f.glDrawArrays(GL_TRIANGLES, 0, 3)
		f.glEnable(GL_SCISSOR_TEST)
		cards = list(self.items())
		if tel is not None:
			labels = {id(c): (getattr(c, 'name', '') or f'pane-{i}') for i, c in enumerate(cards)}
			redrawn = []
		else:
			labels = None
			redrawn = None
		ops = self._ops(cards, dpr) if self.merge else [(None, c) for c in cards]
		# Merged groups read a captured backdrop: one capture per distinct input state, kept across
		# frames and shared by every group that reads the same state at the same scale.
		plans, by_index = self._capturePlan(ops, vw, vh, dpr)
		self._captureCache.capacity = max(1, int(self.captureCacheSize))
		self._captureCache.begin()
		capture_now = set()
		hits = 0
		captured_pixels = 0
		reused_pixels = 0
		for plan in plans:
			texels = plan.size[0] * plan.size[1]
			entry = self._captures.get(plan.key)
			if self._captureCache.lookup(plan.key) and entry is not None and entry['size'] == plan.size:
				hits += 1
				reused_pixels += texels
				continue
			if entry is not None:
				self._destroyCapture(entry)
			self._captures[plan.key] = self._newCaptureEntry(plan.size)
			self._captureCache.commit(plan.key)
			capture_now.add(plan.key)
			captured_pixels += texels
		for key in self._captureCache.evict():
			old = self._captures.pop(key, None)
			if old is not None:
				self._destroyCapture(old)
		# Releasing evicted capture targets may unbind the scene; restore it before drawing ops.
		self.scene.bind()

		emitted = set()
		for index, (group, card) in enumerate(ops):
			if group is not None:
				members = group['members']
				if tel is not None:
					tel.tick('gpu.merge_group')
					tel.tick('gpu.merge_member', count=len(members))
					redrawn.extend(labels.get(id(member), f'member-{i}') for i, member in enumerate(members))
				plan = by_index.get(index)
				if plan is None:
					continue
				entry = self._captures[plan.key]
				if plan.key in capture_now and plan.key not in emitted:
					self._capture_group(f, entry, plan, vw, vh)
					emitted.add(plan.key)
				self._group(f, group, dpr, vw, vh, entry, plan)
				if tel is not None:
					tel.tick('gpu.draw')
				continue
			if redrawn is not None:
				redrawn.append(labels.get(id(card), f'pane-{len(redrawn)}'))
			r = card.geometry()
			x, y, w, h = r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr
			spad = 0.0
			if getattr(card, 'style', None) is not None and hasattr(card, 'gl'):
				spad = float(model.shadowPad(card.style, min(w, h)))
			f.glScissor(math.floor(x) - 2 - spad, math.floor(vh - (y + h)) - 2 - spad,
			            math.ceil(x + w) - math.floor(x) + 4 + 2 * spad,
			            math.ceil(vh - y) - math.floor(vh - (y + h)) + 4 + 2 * spad)
			if getattr(card, 'face', None) is not None and not hasattr(card, 'gl'):
				texture = self._face(card)
				texture.bind(0)
				p = self.picture
				p.bind()
				p.setUniformValue1i(p.uniformLocation('uImage'), 0)
				p.setUniformValue(p.uniformLocation('uView'), float(vw), float(vh))
				p.setUniformValue(p.uniformLocation('uRect'), float(x), float(y), float(w), float(h))
				f.glEnable(GL_BLEND)
				f.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
				f.glDrawArrays(GL_TRIANGLES, 0, 3)
				f.glDisable(GL_BLEND)
				if tel is not None:
					tel.tick('gpu.draw')
			elif hasattr(card, 'style') and hasattr(card, 'gl'):
				# what is under this card now: the scene so far, copied, with mipmaps for its frost
				f.glDisable(GL_SCISSOR_TEST)
				QOpenGLFramebufferObject.blitFramebuffer(self.copy, whole, self.scene, whole)
				self.scene.bind()
				f.glActiveTexture(GL_TEXTURE0)
				f.glBindTexture(GL_TEXTURE_2D, self.copy.texture())
				f.glGenerateMipmap(GL_TEXTURE_2D)
				f.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR)
				f.glEnable(GL_SCISSOR_TEST)
				self._glass(f, card, x, y, w, h, dpr, vw, vh)
				if tel is not None:
					tel.tick('gpu.backdrop_copy')
					tel.tick('gpu.draw')
		f.glDisable(GL_SCISSOR_TEST)
		# the scene to the screen
		self.scene.release()
		QOpenGLFramebufferObject.bindDefault()
		f.glBindFramebuffer(0x8D40, self.defaultFramebufferObject())
		f.glActiveTexture(GL_TEXTURE0)
		f.glBindTexture(GL_TEXTURE_2D, self.scene.texture())
		g.bind()
		g.setUniformValue1i(g.uniformLocation('uGround'), 0)
		g.setUniformValue(g.uniformLocation('uView'), float(vw), float(vh))
		g.setUniformValue1f(g.uniformLocation('uFlip'), 1.0)
		f.glDrawArrays(GL_TRIANGLES, 0, 3)
		self.vao.release()
		stats = {'groups': sum(1 for plan in plans for _ in plan.members), 'plans': len(plans),
		         'captures': len(capture_now), 'hits': hits,
		         'capturedPixels': captured_pixels, 'reusedPixels': reused_pixels,
		         'fullPixels': sum(len(plan.members) for plan in plans) * vw * vh}
		self.frameCaptures.append(stats)
		for name, value in stats.items():
			self.captureTotals[name] += value
		self.captureTotals['frames'] += 1
		return redrawn

	def _mergeable(self, card):
		"""A liquid GPU card joins a merge group; frost and CPU faces never do (macOS only merges similar styles too)."""
		return self._mergeKey(card) is not None

	def _mergeKey(self, card):
		"""Cards merge when they share the glass style apart from tint (lens, blur, bevel, edge...); the group
		shader blends each member's own tint. Radius and squircle are per member and may differ too."""
		if (self.merge and getattr(card, 'face', None) is None and hasattr(card, 'style') and hasattr(card, 'gl')
		        and card.style.style == 'liquid'):
			return (card.style.mergeKey(), getattr(card, 'look', None), getattr(card, 'adaptiveKind', 'regular'))
		return None

	def _ops(self, cards, dpr):
		"""Draw ops in stacking order, bottom first: (None, card) for a normal card, or (group, None) for a merged
		group of nearby liquid cards. Only consecutive liquid GPU cards group, so an intervening card keeps order."""
		import warnings
		merge_distance = self.mergeDistance * dpr
		ops = []
		run = []
		run_key = None

		def flush():
			nonlocal run_key
			if not run:
				return
			rects = []
			for c in run:
				r = c.geometry()
				rects.append((r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr))
			groups = mergeGroups(rects, merge_distance) if len(run) > 1 else [[0]]
			for g in groups:
				g.sort()
				if len(g) > 8:  # GLASS_GROUP holds up to eight members
					warnings.warn(f'glass merge: group of {len(g)} cards chunked into 8s; chunks may show a seam', RuntimeWarning)
				for start in range(0, len(g), 8):
					chunk = g[start:start + 8]
					if len(chunk) == 1:
						ops.append((None, run[chunk[0]]))
					else:
						pairs = mergePairs(rects, chunk, merge_distance)
						ops.append(({'members': [run[i] for i in chunk], 'rects': [rects[i] for i in chunk],
						             'k': max(pairs.values(), default=0.0), 'pairs': pairs}, None))
			run.clear()
			run_key = None

		for c in cards:
			key = self._mergeKey(c)
			if key is not None and run and key != run_key:
				flush()
			if key is not None:
				if not run:
					run_key = key
				run.append(c)
			else:
				flush()
				ops.append((None, c))
		flush()
		return ops

	def _capture_group(self, f, entry, plan, vw, vh):
		"""Copy the plan's scene region into its capture FBO and regenerate the mip chain."""
		fbo = entry['fbo']
		cw, ch = entry['size']
		x0, y0, w, h = plan.rect
		f.glDisable(GL_SCISSOR_TEST)
		f.glDisable(GL_BLEND)
		fbo.bind()
		f.glViewport(0, 0, cw, ch)
		f.glActiveTexture(GL_TEXTURE0)
		f.glBindTexture(GL_TEXTURE_2D, self.scene.texture())
		p = self.capture
		p.bind()
		loc = p.uniformLocation
		p.setUniformValue1i(loc('uGround'), 0)
		p.setUniformValue(loc('uView'), float(cw), float(ch))
		p.setUniformValue(loc('uCard'), float(x0), float(y0), float(w), float(h))
		p.setUniformValue(loc('uShape'), float(vw), float(vh), float(plan.taps), 0.0)
		p.setUniformValue1f(loc('uFlip'), 1.0)
		f.glDrawArrays(GL_TRIANGLES, 0, 3)
		self.scene.bind()
		f.glViewport(0, 0, vw, vh)
		f.glBindTexture(GL_TEXTURE_2D, fbo.texture())
		f.glGenerateMipmap(GL_TEXTURE_2D)

	def _group(self, f, group, dpr, vw, vh, entry, plan):
		"""One pass over a merged group: one retained backdrop capture + mip chain, one scissored quad, smooth-min over members."""
		cards = group['members']
		rects = group['rects']
		k = group['k']
		x0 = min(r[0] for r in rects)
		y0 = min(r[1] for r in rects)
		x1 = max(r[0] + r[2] for r in rects)
		y1 = max(r[1] + r[3] for r in rects)
		self.scene.bind()
		f.glViewport(0, 0, vw, vh)
		f.glActiveTexture(GL_TEXTURE0)
		f.glBindTexture(GL_TEXTURE_2D, entry['fbo'].texture())
		f.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR)
		f.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
		f.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
		f.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
		margin = int(math.ceil(k * 0.25)) + 4  # pairwise smin never dips more than k/4 below the nearest member
		margin += model.shadowPad(cards[0].style, float(min(min(r[2], r[3]) for r in rects)))
		f.glEnable(GL_SCISSOR_TEST)
		f.glScissor(math.floor(x0) - margin, math.floor(vh - y1) - margin,
		            math.ceil(x1) - math.floor(x0) + 2 * margin, math.ceil(vh - y0) - math.floor(vh - y1) + 2 * margin)
		p = self.glass_group
		p.bind()
		loc = p.uniformLocation
		s = group['members'][0].style
		short = float(min(min(r[2], r[3]) for r in rects))
		depth = max(2.0, s.depth * short)
		p.setUniformValue1i(loc('uGround'), 0)
		p.setUniformValue(loc('uView'), float(vw), float(vh))
		p.setUniformValue1f(loc('uFlip'), 1.0)
		p.setUniformValue(loc('uCard'), float(x0), float(y0), float(x1 - x0), float(y1 - y0))
		cap_x, cap_y, cap_w, cap_h = (float(v) for v in plan.rect)
		p.setUniformValue(loc('uShape'), cap_x, cap_y, 1.0 / max(cap_w, 1.0), 1.0 / max(cap_h, 1.0))
		p.setUniformValue1f(loc('uCaptureScale'), float(plan.scale))
		p.setUniformValue1f(loc('uShort'), short)
		p.setUniformValue(loc('uLens'), float(s.depth), float(s.bend), float(s.zoom), float(s.highlightBias))
		p.setUniformValue(loc('uSplit'), float(s.dispersion), float(s.middleDispersion), float(s.saturate), float(s.blur))
		p.setUniformValue(loc('uTint'), *(float(c) for c in s.tint), float(s.tintAmount))
		lx, ly = s.light
		p.setUniformValue(loc('uLook'), float(s.haze), float(s.shine), float(lx), float(ly))
		p.setUniformValue(loc('uExtra'), float(s.blurRim), float(s.blurFalloff), float(s.vibrancy), float(s.edgeBleed))
		p.setUniformValue(loc('uFill'), *(float(c) for c in s.color), float(s.fill))
		p.setUniformValue(loc('uFace'), float(s.faceWhite), float(s.faceBlack), float(s.faceSaturation), float(s.faceFillAlpha))
		p.setUniformValue(loc('uFaceFill'), *(float(c) for c in s.faceFill), float(s.faceMaxLuminance))
		p.setUniformValue(loc('uBlurFill'), float(s.blurFill), float(s.blurFillLighten), float(s.blurFillDarken), float(s.blurFillNormal))
		p.setUniformValue(loc('uHighlight'), float(s.highlightAmount), float(s.highlightSpread), float(s.highlightHeight), float(s.highlightOffset))
		_set_layers(p, s)
		_setAdaptUniforms(p, loc, cards[0], short / max(dpr, 1e-6), fade=model.MERGE_TINT_FADE * dpr)
		p.setUniformValue1f(loc('uRimGain'), float(model.RIM_GAIN))
		table = np.ascontiguousarray(_edgeTable(s.edge), dtype=np.float32)
		p.setUniformValueArray(loc('uSnell'), table, len(table), 1)
		p.setUniformValue1i(loc('uCount'), len(cards))
		k_arr = np.zeros(64, dtype=np.float32)
		for (a, b), kval in group.get('pairs', {}).items():
			k_arr[a * 8 + b] = kval
			k_arr[b * 8 + a] = kval
		p.setUniformValueArray(loc('uK'), k_arr, 64, 1)
		rect_arr = np.zeros(32, dtype=np.float32)
		rad_arr = np.zeros(32, dtype=np.float32)
		tint_arr = np.zeros(32, dtype=np.float32)
		any_sq = 0.0
		for i, (card, r) in enumerate(zip(cards, rects)):
			sq = 1.0 if card.squircle else 0.0
			any_sq = max(any_sq, sq)
			side = min(r[2], r[3])
			rad = min(card.radius * dpr, side * 0.5)
			sharp = min(rad * 1.25, side * 0.5) if sq > 0.5 else rad
			turn = min(max(rad, depth), side * 0.5)
			rect_arr[i * 4:i * 4 + 4] = r
			rad_arr[i * 4:i * 4 + 4] = (sharp, turn, sq, 0.0)
			cs = card.style
			tint_arr[i * 4:i * 4 + 4] = (*cs.tint, cs.tintAmount)
		p.setUniformValue1f(loc('uSquircle'), any_sq)
		p.setUniformValueArray(loc('uRects'), rect_arr, 8, 4)
		p.setUniformValueArray(loc('uRadii'), rad_arr, 8, 4)
		p.setUniformValueArray(loc('uTints'), tint_arr, 8, 4)
		f.glEnable(GL_BLEND)
		f.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
		f.glDrawArrays(GL_TRIANGLES, 0, 3)
		f.glDisable(GL_BLEND)

	def _frost(self, f, card, x, y, w, h, dpr, vw, vh):
		"""A frost card: the same shape as liquid, no bevel (`FROST`)."""
		p = self.frost
		p.bind()
		loc = p.uniformLocation
		s = card.style
		p.setUniformValue1i(loc('uGround'), 0)
		p.setUniformValue(loc('uView'), float(vw), float(vh))
		p.setUniformValue1f(loc('uFlip'), 1.0)
		p.setUniformValue(loc('uCard'), float(x), float(y), float(w), float(h))
		p.setUniformValue(loc('uShape'), float(card.radius * dpr), 1.0 if card.squircle else 0.0)
		p.setUniformValue(loc('uTint'), *(float(c) for c in s.tint), float(s.tintAmount))
		p.setUniformValue(loc('uFrost'), float(s.blur), float(s.shine), float(model.RIM_GAIN), 0.0)
		p.setUniformValue(loc('uExtra'), float(s.blurRim), float(s.blurFalloff), float(s.vibrancy), 0.0)
		p.setUniformValue(loc('uFace'), float(s.faceWhite), float(s.faceBlack), float(s.faceSaturation), float(s.faceFillAlpha))
		p.setUniformValue(loc('uFaceFill'), *(float(c) for c in s.faceFill), float(s.faceMaxLuminance))
		_set_layers(p, s, rim_dispersion=False, highlight_angle=False)
		_setAdaptUniforms(p, loc, card, min(w, h) / max(dpr, 1e-6))
		f.glEnable(GL_BLEND)
		f.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
		f.glDrawArrays(GL_TRIANGLES, 0, 3)
		f.glDisable(GL_BLEND)

	def _glass(self, f, card, x, y, w, h, dpr, vw, vh):
		if card.style.style == 'frost':
			return self._frost(f, card, x, y, w, h, dpr, vw, vh)
		p = self.glass
		p.bind()
		loc = p.uniformLocation
		s = card.style
		p.setUniformValue1i(loc('uGround'), 0)
		p.setUniformValue(loc('uView'), float(vw), float(vh))
		p.setUniformValue1f(loc('uFlip'), 1.0)
		p.setUniformValue(loc('uCard'), float(x), float(y), float(w), float(h))
		p.setUniformValue(loc('uShape'), float(card.radius * dpr), 1.0 if card.squircle else 0.0)
		p.setUniformValue(loc('uLens'), float(s.depth), float(s.bend), float(s.zoom), float(s.highlightBias))
		p.setUniformValue(loc('uSplit'), float(s.dispersion), float(s.middleDispersion), float(s.saturate), float(s.blur))
		p.setUniformValue(loc('uTint'), *(float(c) for c in s.tint), float(s.tintAmount))
		lx, ly = s.light
		p.setUniformValue(loc('uLook'), float(s.haze), float(s.shine), float(lx), float(ly))
		p.setUniformValue(loc('uExtra'), float(s.blurRim), float(s.blurFalloff), float(s.vibrancy), float(s.edgeBleed))
		p.setUniformValue(loc('uFill'), *(float(c) for c in s.color), float(s.fill))
		p.setUniformValue(loc('uFace'), float(s.faceWhite), float(s.faceBlack), float(s.faceSaturation), float(s.faceFillAlpha))
		p.setUniformValue(loc('uFaceFill'), *(float(c) for c in s.faceFill), float(s.faceMaxLuminance))
		p.setUniformValue(loc('uBlurFill'), float(s.blurFill), float(s.blurFillLighten), float(s.blurFillDarken), float(s.blurFillNormal))
		p.setUniformValue(loc('uHighlight'), float(s.highlightAmount), float(s.highlightSpread), float(s.highlightHeight), float(s.highlightOffset))
		_set_layers(p, s)
		_setAdaptUniforms(p, loc, card, min(w, h) / max(dpr, 1e-6))
		p.setUniformValue1f(loc('uRimGain'), float(model.RIM_GAIN))
		table = np.ascontiguousarray(_edgeTable(s.edge), dtype=np.float32)
		p.setUniformValueArray(loc('uSnell'), table, len(table), 1)
		f.glEnable(GL_BLEND)
		f.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
		f.glDrawArrays(GL_TRIANGLES, 0, 3)
		f.glDisable(GL_BLEND)
