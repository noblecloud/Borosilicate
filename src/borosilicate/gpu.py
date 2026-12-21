"""GPU liquid glass for the playground (dev only): the ground as a texture and every GPU card as one fragment shader pass.

A card's face is worked out per pixel, per frame, on the GPU, so dragging it costs a uniform change and one draw: no
rebuild, no frame of lag. The maths mirrors model.py's `_liquid` (Snell pull, per-colour zoom and
reach, middle dispersion, saturate, tint, haze, side light, rim light, hairline), with two simplifications: the bevel
height and its way out come from the analytic distance field of a shape whose corner radius is at least the bevel
width (the CPU smooths the same field with three box blurs), and the frost is read from the ground's mipmaps. A frost card has its own, shorter program (`FROST`: a mip-level gaussian blur, tint, contrast and a rim line, after the frost branch of `render` in model.py). So it is
close to the CPU face, not identical.

OpenGL 4.1 core (macOS's newest; on a Mac Qt runs it on Metal underneath), through QOpenGLWidget.
"""
import math
import time
import warnings

import numpy as np

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QImage, QSurfaceFormat
from PySide6.QtOpenGL import QOpenGLShader, QOpenGLShaderProgram, QOpenGLTexture, QOpenGLVertexArrayObject
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from . import motion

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
uniform vec4 uLens;        // depth share, bend, zoom, unused
uniform vec4 uSplit;       // dispersion, middle dispersion, saturate, blur share
uniform vec4 uTint;        // rgb, amount
uniform vec4 uLook;        // haze, shine, light x, light y
uniform vec4 uExtra;       // blur-rim, blur-falloff, vibrancy, edge-bleed
uniform vec4 uFill;        // fill rim colour rgb, amount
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

void main() {
    vec2 px = vec2(gl_FragCoord.x, uView.y - gl_FragCoord.y);
    vec2 half_ = uCard.zw * 0.5;
    vec2 f = px - uCard.xy - half_;
    float shortSide = min(uCard.z, uCard.w);
    float rad = min(uShape.x, shortSide * 0.5);
    float sharpRad = uShape.y > 0.5 ? min(rad * 1.25, shortSide * 0.5) : rad;
    float sdf = boxDistance(f, half_, sharpRad, uShape.y);
    float cover = clamp(0.5 - sdf, 0.0, 1.0);
    if (cover <= 0.0) discard;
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
    float boxR = max(1.0, floor(uSplit.w * shortSide * 0.5));
    float blurW = 2.0 * (1.4142 * sqrt(boxR * (boxR + 1.0)) + 0.5 * uExtra.x * 0.05 * shortSide * rimW);
    float softLod = max(0.0, log2(0.5 * blurW) - 1.0);
    float softMix = mix(x, 1.0, min(uExtra.x, 1.0) * rimW);
    vec3 shown;
    for (int c = 0; c < 3; c++) {
        float k = 1.0 - float(c);
        float zk = zoom * (1.0 + 0.03 * uSplit.y * dispersion * k * (1.0 - into));
        float reach = pull * (1.0 + 0.08 * dispersion * k * (1.0 - into));
        vec2 s = uCard.xy + half_ + f / zk - o * reach;
        vec3 v = mix(groundAt(s, 0.0), blur13(s, 0.5 * blurW, softLod), softMix);
        v = vibrant(v, uExtra.z);
        if (c == 0) shown.r = v.r; else if (c == 1) shown.g = v.g; else shown.b = v.b;
    }
    float grey = dot(shown, LUMA);
    shown = clamp(vec3(grey) + (shown - vec3(grey)) * uSplit.z, 0.0, 1.0);
    float inner = exp(min(sdfN, 0.0) / (0.18 * shortSide));
    shown = mix(shown, uTint.rgb, uTint.a * ((1.0 - x) * 0.85 + x * (0.85 + 0.15 * inner)));
    vec2 light = normalize(uLook.zw);
    float side = dot(f, light) / (0.5 * length(uCard.zw));
    shown = clamp(shown * (1.0 + 0.10 * side) + 0.04 * max(side, 0.0), 0.0, 1.0);
    if (uExtra.w > 0.0) {
        // edge bleed: the backdrop just outside the pane (not bent) seeps into the rim
        float out_ = 0.03 * shortSide + 3.0;
        vec3 beyond = blur13(px + o * (out_ - d0), 0.5 * out_, max(0.0, log2(out_) - 1.0));
        shown = mix(shown, vibrant(beyond, uExtra.z), clamp(uExtra.w * 0.75 * exp(min(sdfN, 0.0) / max(2.0, 0.05 * shortSide)), 0.0, 1.0));
    }
    if (uLook.x > 0.0) {
        float top = clamp(0.5 - f.y / uCard.w, 0.0, 1.0);
        shown = mix(shown, vec3(0.62), uLook.x * (0.16 * x * x + 0.10 * top * x));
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
        shown = mix(shown, vec3(1.0), clamp(band * facing * uLook.y, 0.0, 1.0));
        if (uFill.a > 0.0) {
            // the fill: the sky's light, softer and wider, on the sides the key does not reach
            float bandF = exp(min(sdfN, 0.0) / max(3.0, 0.045 * shortSide));
            float away = 0.3 + 0.7 * max(-towards, 0.0);
            shown = mix(shown, mix(uFill.rgb, vec3(1.0), 0.3), clamp(bandF * away * uLook.y * uFill.a * 0.45, 0.0, 1.0));
        }
        float hair = clamp(1.0 + sdfN / 1.25, 0.0, 1.0) * (0.08 + 0.13 * o.y * o.y);
        shown = mix(shown, vec3(1.0), hair * uLook.y);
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
uniform vec4 uFrost;       // blur share of the short side, shine, unused, unused
uniform vec4 uExtra;       // blur-rim, blur-falloff, vibrancy, unused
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
void main() {
    vec2 px = vec2(gl_FragCoord.x, uView.y - gl_FragCoord.y);
    vec2 half_ = uCard.zw * 0.5;
    vec2 f = px - uCard.xy - half_;
    float shortSide = min(uCard.z, uCard.w);
    float rad = min(uShape.x, shortSide * 0.5);
    float sharpRad = uShape.y > 0.5 ? min(rad * 1.25, shortSide * 0.5) : rad;
    float sdf = boxDistance(f, half_, sharpRad, uShape.y);
    float cover = clamp(0.5 - sdf, 0.0, 1.0);
    if (cover <= 0.0) discard;

    float rimW = exp(min(sdf, 0.0) / max(1.0, uExtra.y * shortSide));
    float width = max(1.0, 2.0 * uFrost.x * shortSide + 1.0 + uExtra.x * 0.1 * shortSide * rimW);   // the CPU box blur's width, wider toward the rim with blur-rim
    float lod = max(0.0, log2(width) - 2.0);
    vec3 blurred = vibrant(blur13(px, width * 0.35, lod), uExtra.z);
    vec3 outc = mix(blurred, uTint.rgb, uTint.a);
    outc = 1.12 * (outc - 0.5) + 0.53;
    float inside = -min(sdf, 0.0);
    float rim = exp(-inside / (0.008 * shortSide));
    float top = clamp(0.5 - f.y / uCard.w, 0.0, 1.0);
    outc += rim * (0.18 + 0.30 * top) * uFrost.y;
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

# GLASS_GROUP: GLASS for a merged group of liquid panes -- one pass per group, polynomial smooth-min over the members'
# SDFs (see mergeGroups/mergeK below). uCard is the group's bounding box, uRects/uRadii the members. Everything
# downstream of the field (bevel, Snell, dispersion, rims, bleed) reads only sdf/d0/grad, so it follows the merge.
GLASS_GROUP = """#version 410 core
uniform sampler2D uGround;
uniform vec2 uView;        // framebuffer size, device px
uniform vec4 uCard;        // group bounding box: left, top, width, height, device px
uniform float uShort;      // shortest side of the smallest member, device px
uniform vec4 uLens;        // depth share, bend, zoom, unused
uniform vec4 uSplit;       // dispersion, middle dispersion, saturate, blur share
uniform vec4 uTint;        // rgb, amount
uniform vec4 uLook;        // haze, shine, light x, light y
uniform vec4 uExtra;       // blur-rim, blur-falloff, vibrancy, edge-bleed
uniform vec4 uFill;        // fill rim colour rgb, amount
uniform float uFlip;
uniform float uSnell[257];
uniform int uCount;        // members in this group (1..8)
uniform float uK[64];      // per-pair smooth-min width, device px: uK[i*8+j] (symmetric, 0 = plain union)
uniform float uSquircle;   // 1 when any member uses squircle corners
uniform vec4 uRects[8];    // member: left, top, width, height, device px
uniform vec4 uRadii[8];    // member: sharp radius, bevel turn radius, squircle flag, unused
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

float smin(float a, float b, float k) {
    if (k <= 0.0) return min(a, b);
    float h = clamp(0.5 + 0.5 * (b - a) / k, 0.0, 1.0);
    return mix(b, a, h) - k * h * (1.0 - h);
}

float smax(float a, float b, float k) {
    if (k <= 0.0) return max(a, b);
    float h = clamp(0.5 + 0.5 * (a - b) / k, 0.0, 1.0);
    return mix(b, a, h) + k * h * (1.0 - h);
}

float memberField(vec2 px, int i, int bevel) {
    vec4 rc = uRects[i];
    vec4 rr = uRadii[i];
    vec2 half_ = rc.zw * 0.5;
    vec2 f = px - rc.xy - half_;
    return boxDistance(f, half_, bevel == 1 ? rr.y : rr.x, rr.z);
}

float groupField(vec2 px, int bevel) {
    // min over every pair's smooth-min: order-independent, matches the pair fits, and never dips more than k/4
    // below the nearest member (a chained smin depends on member order and can dip k/2).
    float d[8];
    for (int i = 0; i < 8; i++) {
        if (i >= uCount) break;
        d[i] = memberField(px, i, bevel);
    }
    float v = d[0];
    for (int i = 0; i < 8; i++) {
        if (i >= uCount) break;
        for (int j = i + 1; j < 8; j++) {
            if (j >= uCount) break;
            v = min(v, smin(d[i], d[j], uK[i * 8 + j]));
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
    float shortSide = uShort;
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
    float sdf = groupField(px, 0);
    float cover = clamp(0.5 - sdf, 0.0, 1.0);
    if (cover <= 0.0) discard;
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
    vec2 o = grad / max(length(grad), 0.2);
    float x = bevelHeight(d0, depth);
    if (d0 < 0.0 && d0 > -depth) {
        // A member-boundary seam (a flat facing edge, or a shallow overlap) leaves the smooth-min field shallow
        // along the medial ridge; if a ball of `depth` around the pixel is still inside the merged shape, the
        // bevel is flat there (as it would be inside a single pane), which removes the interior seam.
        float probe = smax(smax(groupField(px + vec2(depth, 0.0), 1), groupField(px - vec2(depth, 0.0), 1), 2.0),
                           smax(groupField(px + vec2(0.0, depth), 1), groupField(px - vec2(0.0, depth), 1), 2.0), 2.0);
        x = mix(x, 1.0, smoothstep(0.0, 0.35 * depth, -probe));
    }
    // Corner damping follows the merged outline's own normal: zero along straight edges and full diagonally into a
    // corner. Derived from `o` it stays continuous across member boundaries, where per-member edge distances meet.
    float into = smoothstep(0.0, 0.5, min(abs(o.x), abs(o.y)));

    float bend = min(uLens.y, 1.0);
    float u = 1.0 - x;
    float pull = bend * depth * snell(x);
    float zoom = max(0.25, uLens.z);
    float dispersion = uSplit.x;
    float rimW = exp(min(sdfN, 0.0) / max(1.0, uExtra.y * shortSide));
    // the CPU's soft picture is three box passes of radius max(1, blur * short / 2): a Gaussian of sigma sqrt(r (r + 1)),
    // which a disc of radius sqrt(2) sigma matches; blur-rim widens it toward the rim
    float boxR = max(1.0, floor(uSplit.w * shortSide * 0.5));
    float blurW = 2.0 * (1.4142 * sqrt(boxR * (boxR + 1.0)) + 0.5 * uExtra.x * 0.05 * shortSide * rimW);
    float softLod = max(0.0, log2(0.5 * blurW) - 1.0);
    float softMix = mix(x, 1.0, min(uExtra.x, 1.0) * rimW);
    vec3 shown;
    for (int c = 0; c < 3; c++) {
        float k = 1.0 - float(c);
        float zk = zoom * (1.0 + 0.03 * uSplit.y * dispersion * k * (1.0 - into));
        float reach = pull * (1.0 + 0.08 * dispersion * k * (1.0 - into));
        vec2 s = cen + f / zk - o * reach;
        vec3 v = mix(groundAt(s, 0.0), blur13(s, 0.5 * blurW, softLod), softMix);
        v = vibrant(v, uExtra.z);
        if (c == 0) shown.r = v.r; else if (c == 1) shown.g = v.g; else shown.b = v.b;
    }
    float grey = dot(shown, LUMA);
    shown = clamp(vec3(grey) + (shown - vec3(grey)) * uSplit.z, 0.0, 1.0);
    float inner = exp(min(sdfN, 0.0) / (0.18 * shortSide));
    shown = mix(shown, uTint.rgb, uTint.a * ((1.0 - x) * 0.85 + x * (0.85 + 0.15 * inner)));
    vec2 light = normalize(uLook.zw);
    float side = dot(f, light) / (0.5 * length(size));
    shown = clamp(shown * (1.0 + 0.10 * side) + 0.04 * max(side, 0.0), 0.0, 1.0);
    if (uExtra.w > 0.0) {
        float out_ = 0.03 * shortSide + 3.0;
        vec3 beyond = blur13(px + o * (out_ - d0), 0.5 * out_, max(0.0, log2(out_) - 1.0));
        shown = mix(shown, vibrant(beyond, uExtra.z), clamp(uExtra.w * 0.75 * exp(min(sdfN, 0.0) / max(2.0, 0.05 * shortSide)), 0.0, 1.0));
    }
    if (uLook.x > 0.0) {
        float top = clamp(0.5 - f.y / size.y, 0.0, 1.0);
        shown = mix(shown, vec3(0.62), uLook.x * (0.16 * x * x + 0.10 * top * x));
    }
    if (uLook.y > 0.0) {
        // the merged boundary's own normal (the rim light follows the group field)
        vec2 n = o;
        float band = exp(min(sdfN, 0.0) / max(1.5, 0.014 * shortSide));
        float towards = dot(n, light);
        float facing = pow(max(towards, 0.0), 2.0) * 0.9 + pow(max(-towards, 0.0), 2.0) * 0.35 + 0.12;
        shown = mix(shown, vec3(1.0), clamp(band * facing * uLook.y, 0.0, 1.0));
        if (uFill.a > 0.0) {
            float bandF = exp(min(sdfN, 0.0) / max(3.0, 0.045 * shortSide));
            float away = 0.3 + 0.7 * max(-towards, 0.0);
            shown = mix(shown, mix(uFill.rgb, vec3(1.0), 0.3), clamp(bandF * away * uLook.y * uFill.a * 0.45, 0.0, 1.0));
        }
        float hair = clamp(1.0 + sdfN / 1.25, 0.0, 1.0) * (0.08 + 0.13 * o.y * o.y);
        shown = mix(shown, vec3(1.0), hair * uLook.y);
    }
    color = vec4(shown, cover);
}
"""


def _rectGap(a, b):
	"""Axis gaps between two rects (x, y, w, h): (dx, dy); 0 when they overlap."""
	dx = max(b[0] - (a[0] + a[2]), a[0] - (b[0] + b[2]), 0.0)
	dy = max(b[1] - (a[1] + a[3]), a[1] - (b[1] + b[3]), 0.0)
	return dx, dy


def _shapeTerms(rect, radius, squircle):
	"""(cx, cy, inner half x, inner half y, sharp radius, p4 corners) matching the shader's boxDistance."""
	x, y, w, h = (float(v) for v in rect)
	hx, hy = w * 0.5, h * 0.5
	short = min(w, h)
	rad = min(float(radius), short * 0.5)
	sharp = min(rad * 1.25, short * 0.5) if squircle else rad
	p4 = bool(squircle) and sharp < min(hx, hy) - 1e-9
	return x + hx, y + hy, max(0.0, hx - sharp), max(0.0, hy - sharp), sharp, p4


#: 128 unit directions for the support-function shape gap (max error well under 0.1 px); dual norms for p=4 corners.
_GAP_DIRS = [(math.cos(2.0 * math.pi * i / 128.0), math.sin(2.0 * math.pi * i / 128.0)) for i in range(128)]
_GAP_DUAL = [(abs(c) ** (4.0 / 3.0) + abs(s) ** (4.0 / 3.0)) ** 0.75 for c, s in _GAP_DIRS]


def shapeGap(a, ra, sqa, b, rb, sqb):
	"""Euclidean distance between two pane shapes (SDF to SDF), in the rects' units; 0 when they touch or overlap.

	Each shape is its inner rectangle offset by the sharp corner radius (p=2 circles, p=4 for squircle corners). The
	distance of two convex shapes is the largest separating margin over unit directions: d·u - h_a(u) - h_b(u), where
	the support is the inner half extents plus radius times the dual norm (1 for circles, ||u||_(4/3) for p=4).
	Rects alone overestimate the gap of diagonal round panes, so this is the distance merging uses.
	"""
	ax, ay, ahx, ahy, ar, ap4 = _shapeTerms(a, ra, sqa)
	bx, by, bhx, bhy, br, bp4 = _shapeTerms(b, rb, sqb)
	dx, dy = ax - bx, ay - by
	hx, hy = ahx + bhx, ahy + bhy
	best = 0.0
	for i, (ux, uy) in enumerate(_GAP_DIRS):
		v = dx * ux + dy * uy - hx * abs(ux) - hy * abs(uy)
		if ar > 0.0:
			v -= ar * (_GAP_DUAL[i] if ap4 else 1.0)
		if br > 0.0:
			v -= br * (_GAP_DUAL[i] if bp4 else 1.0)
		if v > best:
			best = v
	return best


def mergeK(mergeDistance, gap):
	"""Smooth-min width for a pair `gap` apart (px), from the NSGlassEffectContainerView measurements:
	M when gap >= M/2 (the bridge threshold), M^2 / (2 (M - gap)) below that, 0 at or beyond M."""
	if mergeDistance <= 0.0 or gap >= mergeDistance:
		return 0.0
	return min(mergeDistance, 0.5 * mergeDistance * mergeDistance / max(mergeDistance - gap, 1e-3))


def _linked(ia, ib, rects, shapes, mergeDistance):
	"""Pair gap and k for two members; None when the pair is not linked. Shapes are (radius, squircle) or None."""
	dx, dy = _rectGap(rects[ia], rects[ib])
	if dx >= mergeDistance or dy >= mergeDistance:
		return None
	if shapes is None:
		gap = max(dx, dy)
	else:
		pa, pb = shapes[ia], shapes[ib]
		gap = shapeGap(rects[ia], pa[0], pa[1], rects[ib], pb[0], pb[1])
	if gap >= mergeDistance:
		return None
	return gap


def mergeGroups(rects, mergeDistance, shapes=None):
	"""Connected components of panes within `mergeDistance` of each other (shape SDF distance; rect gaps without
	shapes). `rects` are (x, y, w, h) and `shapes` optional (radius, squircle) per rect, same units. Returns lists of
	member indexes."""
	n = len(rects)
	parent = list(range(n))

	def find(i):
		while parent[i] != i:
			parent[i] = parent[parent[i]]
			i = parent[i]
		return i

	for i in range(n):
		for j in range(i + 1, n):
			if _linked(i, j, rects, shapes, mergeDistance) is not None:
				ri, rj = find(i), find(j)
				if ri != rj:
					parent[rj] = ri
	groups = {}
	for i in range(n):
		groups.setdefault(find(i), []).append(i)
	return list(groups.values())


def mergePairs(rects, members, mergeDistance, shapes=None):
	"""Per-pair kernel for a group: {(a, b): k} for pairs inside the proximity window (0 = plain union)."""
	pairs = {}
	for a in range(len(members)):
		for b in range(a + 1, len(members)):
			gap = _linked(members[a], members[b], rects, shapes, mergeDistance)
			if gap is not None:
				pairs[(a, b)] = mergeK(mergeDistance, gap)
	return pairs


class MergeState:
	"""Spring-driven neck widths for merged pairs, shared by both GPU tiers across paints.

	Pair keys are ordered card-id pairs. A pair is tracked from when its panes come within `mergeDistance`; its neck
	grows from 0 to 1 on a `motion.MergeNeck` (`motion.Spring`, reduced motion snaps), and when the panes move apart
	the last kernel width thins with the neck to 0 before the pair is dropped and the group can split.
	"""

	def __init__(self):
		self.necks = {}
		self.primed = False

	def reset(self):
		self.necks.clear()
		self.primed = False

	@property
	def animating(self) -> bool:
		return any(not rec['neck'].settled for rec in self.necks.values())

	def step(self, candidates, dt, instant=False, mergeDistance=80.0):
		"""Advance every neck; `candidates` maps pair key -> (near, gap, target): `near` is gap < mergeDistance,
		`target` is the normalized neck margin (0 outside the bridge range). Returns {pair key: effective k} for
		every pair still linked or closing this frame."""
		dt = max(0.0, float(dt))
		half = 0.5 * float(mergeDistance)
		for key, (near, _gap, target) in candidates.items():
			rec = self.necks.get(key)
			if rec is None:
				if not near:
					continue
				rec = {'neck': motion.MergeNeck(target if instant else 0.0)}
				self.necks[key] = rec
			rec['neck'].set(target if near else 0.0, instant=instant)
		for key in list(self.necks):
			if key not in candidates:
				del self.necks[key]
		active = {}
		for key, rec in list(self.necks.items()):
			near, gap, target = candidates[key]
			neck = rec['neck']
			neck.advance(dt)
			if not near and neck.settled and neck.value <= 1e-4:
				del self.necks[key]
				continue
			margin = half * neck.value
			if near:
				if target <= 0.0 and neck.value <= 1e-4:
					k = mergeK(mergeDistance, gap)
				else:
					k = 2.0 * gap + margin
			else:
				k = 2.0 * min(gap, 1.25 * mergeDistance) + margin
			active[key] = k
		self.primed = True
		return active


def _neckTarget(mergeDistance, gap):
	"""Normalized neck margin for a pair inside the bridge range (gap < M/2): 1 at gap 0, 0 at M/2.

	k_nominal - 2*gap is the smoothing width by which the pair exceeds plain tangency; normalizing by M/2 gives a
	0..1 share for the spring. A bridge exists while this margin is positive.
	"""
	if mergeDistance <= 0.0 or gap >= 0.5 * mergeDistance:
		return 0.0
	t = (mergeDistance - 2.0 * gap) ** 2 / (mergeDistance * (mergeDistance - gap))
	return max(0.0, min(1.0, t))


def _pairKey(ia, ib):
	return (ia, ib) if ia < ib else (ib, ia)


def mergeOps(cards, dpr, mergeDistance, state, mergeKey, dt=0.0):
	"""Draw ops in stacking order, bottom first: (None, card) or (group, None) with animated neck widths.

	Only consecutive liquid GPU cards with the same style group (`mergeKey(card)`); a frost, CPU-face or other card
	breaks the run. Pairs are linked by `shapeGap` (SDF to SDF) under `mergeDistance`; `state` carries the neck
	springs between calls.
	"""
	segments = []
	run = []
	run_key = None

	def flush_run():
		nonlocal run_key
		if run:
			segments.append(('run', run[:]))
			run.clear()
		run_key = None

	for c in cards:
		key = mergeKey(c)
		if key is not None:
			if run and key != run_key:
				flush_run()
			if not run:
				run_key = key
			run.append(c)
		else:
			flush_run()
			segments.append(('card', c))
	flush_run()

	instant = not state.primed
	candidates = {}
	run_data = []
	for kind, payload in segments:
		if kind != 'run':
			continue
		group_cards = payload
		rects = []
		shapes = []
		ids = []
		for c in group_cards:
			r = c.geometry()
			rects.append((r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr))
			shapes.append((float(c.radius) * dpr, bool(getattr(c, 'squircle', False))))
			ids.append(id(c))
		pairs = {}
		for i in range(len(group_cards)):
			for j in range(i + 1, len(group_cards)):
				key = _pairKey(ids[i], ids[j])
				sa, sb = shapes[i], shapes[j]
				if key in state.necks:
					gap = shapeGap(rects[i], sa[0], sa[1], rects[j], sb[0], sb[1])
					near = mergeDistance > 0.0 and gap < mergeDistance
					target = _neckTarget(mergeDistance, gap) if near else 0.0
					pairs[(i, j)] = key
					candidates[key] = (near, gap, target)
				else:
					dx, dy = _rectGap(rects[i], rects[j])
					if mergeDistance <= 0.0 or dx >= mergeDistance or dy >= mergeDistance:
						continue
					gap = shapeGap(rects[i], sa[0], sa[1], rects[j], sb[0], sb[1])
					if gap < mergeDistance:
						pairs[(i, j)] = key
						candidates[key] = (True, gap, _neckTarget(mergeDistance, gap))
		run_data.append({'cards': group_cards, 'rects': rects, 'shapes': shapes, 'ids': ids, 'pairs': pairs})

	active = state.step(candidates, dt, instant=instant, mergeDistance=mergeDistance) if run_data or state.necks else {}

	ops = []
	run_index = 0
	for kind, payload in segments:
		if kind == 'card':
			ops.append((None, payload))
			continue
		data = run_data[run_index]
		run_index += 1
		n = len(data['cards'])
		parent = list(range(n))

		def find(i):
			while parent[i] != i:
				parent[i] = parent[parent[i]]
				i = parent[i]
			return i

		for (i, j), key in data['pairs'].items():
			if key in active:
				ri, rj = find(i), find(j)
				if ri != rj:
					parent[rj] = ri
		components = {}
		for i in range(n):
			components.setdefault(find(i), []).append(i)
		for comp in components.values():
			comp.sort()
			if len(comp) > 8:  # GLASS_GROUP holds up to eight members
				warnings.warn(f'glass merge: group of {len(comp)} cards chunked into 8s; chunks may show a seam',
				              RuntimeWarning)
			for start in range(0, len(comp), 8):
				chunk = comp[start:start + 8]
				if len(chunk) == 1:
					ops.append((None, data['cards'][chunk[0]]))
					continue
				pairs = {}
				kmax = 0.0
				for a in range(len(chunk)):
					for b in range(a + 1, len(chunk)):
						key = _pairKey(data['ids'][chunk[a]], data['ids'][chunk[b]])
						if key in active:
							k = active[key]
							pairs[(a, b)] = k
							if k > kmax:
								kmax = k
				ops.append(({'members': [data['cards'][i] for i in chunk],
				             'rects': [data['rects'][i] for i in chunk],
				             'k': kmax, 'pairs': pairs}, None))
	return ops


def useCoreProfile():
	"""Call before the QApplication exists: macOS only gives 4.1 core if it is asked for up front."""
	fmt = QSurfaceFormat()
	fmt.setVersion(4, 1)
	fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
	QSurfaceFormat.setDefaultFormat(fmt)


GL_TEXTURE_2D = 0x0DE1
GL_TEXTURE_MIN_FILTER = 0x2801
GL_LINEAR_MIPMAP_LINEAR = 0x2703
GL_TEXTURE0 = 0x84C0


_glass = None


def _edgeTable(edge):
	"""glass.edgeTable from the package model (cached there)."""
	from . import model
	return model.edgeTable(edge)


class GpuGround(QOpenGLWidget):
	"""Composites the whole stage on the GPU, bottom to top: the ground, then each card in its stacking order. A CPU
	card's face is drawn as a picture; a GPU card first copies what has been drawn so far (ground and every card
	below it) and bends that, so glass refracts the glass beneath it. `items()` gives the cards bottom first; each has
	`geometry()`, and either `face` (a QImage, a CPU card) or `style`, `radius` and `squircle` (a GPU card)."""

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
		self.ok = False
		self.error = ''
		self._failed_sent = False
		self.faces = {}  # card -> (QImage key, QOpenGLTexture)
		self.merge = False            # merge nearby liquid cards into one smooth-min pass per group (off by default)
		self.mergeDistance = 80.0     # proximity / smooth-min distance, logical px (scaled by the device pixel ratio)
		import collections
		self._clock = time.perf_counter
		self.frames = collections.deque(maxlen=240)  # (start, paint ms, gpu cards)
		self._mergeState = MergeState()
		self._mergeLast = None
		self._mergeTimer = QTimer(self)
		self._mergeTimer.setInterval(16)
		self._mergeTimer.timeout.connect(self.update)

	def _syncMergeTimer(self):
		if self.merge and self._mergeState.animating:
			if not self._mergeTimer.isActive():
				self._mergeTimer.start()
		elif self._mergeTimer.isActive():
			self._mergeTimer.stop()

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
			self.frost = self._program(FROST)
			self.picture = self._program(IMAGE)
			self.texture = QOpenGLTexture(self.image.convertToFormat(QImage.Format.Format_RGBA8888), QOpenGLTexture.MipMapGeneration.GenerateMipMaps)
			self.texture.setMinificationFilter(QOpenGLTexture.Filter.LinearMipMapLinear)
			self.texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
			self.texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
			self.scene = self.copy = None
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
			fmt = QOpenGLFramebufferObjectFormat()
			fmt.setInternalTextureFormat(0x8058)  # GL_RGBA8
			fmt.setMipmap(True)
			self.scene = QOpenGLFramebufferObject(QSize(w, h), fmt)
			self.copy = QOpenGLFramebufferObject(QSize(w, h), fmt)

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
		self._paint()
		self.context().functions().glFlush()
		self.frames.append((start, (self._clock() - start) * 1000, sum(1 for c in self.items() if hasattr(c, 'gl'))))
		if self.continuous:
			self.update()

	continuous = False

	def _paint(self):
		f = self.context().functions()
		if not self.ok:
			f.glClearColor(0.3, 0, 0, 1)
			f.glClear(GL_COLOR_BUFFER_BIT)
			return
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
		if self.merge:
			now = self._clock()
			dt = 0.0 if self._mergeLast is None else max(0.0, now - self._mergeLast)
			self._mergeLast = now
			ops = self._ops(cards, dpr, dt)
		else:
			self._mergeState.reset()
			self._mergeLast = None
			ops = [(None, c) for c in cards]
		self._syncMergeTimer()
		for group, card in ops:
			if group is not None:
				self._group(f, group, dpr, vw, vh, whole)
				continue
			r = card.geometry()
			x, y, w, h = r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr
			f.glScissor(math.floor(x) - 2, math.floor(vh - (y + h)) - 2,
			            math.ceil(x + w) - math.floor(x) + 4, math.ceil(vh - y) - math.floor(vh - (y + h)) + 4)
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

	def _mergeable(self, card):
		"""A liquid GPU card joins a merge group; frost and CPU faces never do (macOS only merges similar styles too)."""
		return self._mergeKey(card) is not None

	def _mergeKey(self, card):
		"""Cards merge only when they share a whole glass style (tint, lens, bevel, edge...). macOS also merges
		differing tints, but our group shader takes the look from one member, so keep it to matching looks; radius
		and squircle are per member and may differ."""
		if (self.merge and getattr(card, 'face', None) is None and hasattr(card, 'style') and hasattr(card, 'gl')
		        and card.style.style == 'liquid'):
			return card.style.key()
		return None

	def _ops(self, cards, dpr, dt=0.0):
		"""Draw ops in stacking order, bottom first: (None, card) for a normal card, or (group, None) for a merged
		group of nearby liquid cards (shape-SDF distance, spring-driven neck widths shared across paints)."""
		return mergeOps(cards, dpr, self.mergeDistance * dpr, self._mergeState, self._mergeKey, dt)

	def _group(self, f, group, dpr, vw, vh, whole):
		"""One pass over a merged group: one backdrop capture + mip chain, one scissored quad, smooth-min over members."""
		from PySide6.QtOpenGL import QOpenGLFramebufferObject
		cards = group['members']
		rects = group['rects']
		k = group['k']
		x0 = min(r[0] for r in rects)
		y0 = min(r[1] for r in rects)
		x1 = max(r[0] + r[2] for r in rects)
		y1 = max(r[1] + r[3] for r in rects)
		f.glDisable(GL_SCISSOR_TEST)
		QOpenGLFramebufferObject.blitFramebuffer(self.copy, whole, self.scene, whole)
		self.scene.bind()
		f.glActiveTexture(GL_TEXTURE0)
		f.glBindTexture(GL_TEXTURE_2D, self.copy.texture())
		f.glGenerateMipmap(GL_TEXTURE_2D)
		f.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR)
		margin = int(math.ceil(k * 0.25)) + 4  # pairwise smin never dips more than k/4 below the nearest member
		f.glEnable(GL_SCISSOR_TEST)
		f.glScissor(math.floor(x0) - margin, math.floor(vh - y1) - margin,
		            math.ceil(x1) - math.floor(x0) + 2 * margin, math.ceil(vh - y0) - math.floor(vh - y1) + 2 * margin)
		p = self.glass_group
		p.bind()
		loc = p.uniformLocation
		s = cards[0].style
		short = float(min(min(r[2], r[3]) for r in rects))
		depth = max(2.0, s.depth * short)
		p.setUniformValue1i(loc('uGround'), 0)
		p.setUniformValue(loc('uView'), float(vw), float(vh))
		p.setUniformValue1f(loc('uFlip'), 1.0)
		p.setUniformValue(loc('uCard'), float(x0), float(y0), float(x1 - x0), float(y1 - y0))
		p.setUniformValue1f(loc('uShort'), short)
		p.setUniformValue(loc('uLens'), float(s.depth), float(s.bend), float(s.zoom), 0.0)
		p.setUniformValue(loc('uSplit'), float(s.dispersion), float(s.middleDispersion), float(s.saturate), float(s.blur))
		p.setUniformValue(loc('uTint'), *(float(c) for c in s.tint), float(s.tintAmount))
		lx, ly = s.light
		p.setUniformValue(loc('uLook'), float(s.haze), float(s.shine), float(lx), float(ly))
		p.setUniformValue(loc('uExtra'), float(s.blurRim), float(s.blurFalloff), float(s.vibrancy), float(s.edgeBleed))
		p.setUniformValue(loc('uFill'), *(float(c) for c in s.color), float(s.fill))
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
		p.setUniformValue1f(loc('uSquircle'), any_sq)
		p.setUniformValueArray(loc('uRects'), rect_arr, 8, 4)
		p.setUniformValueArray(loc('uRadii'), rad_arr, 8, 4)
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
		p.setUniformValue(loc('uFrost'), float(s.blur), float(s.shine), 0.0, 0.0)
		p.setUniformValue(loc('uExtra'), float(s.blurRim), float(s.blurFalloff), float(s.vibrancy), 0.0)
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
		p.setUniformValue(loc('uLens'), float(s.depth), float(s.bend), float(s.zoom), 0.0)
		p.setUniformValue(loc('uSplit'), float(s.dispersion), float(s.middleDispersion), float(s.saturate), float(s.blur))
		p.setUniformValue(loc('uTint'), *(float(c) for c in s.tint), float(s.tintAmount))
		lx, ly = s.light
		p.setUniformValue(loc('uLook'), float(s.haze), float(s.shine), float(lx), float(ly))
		p.setUniformValue(loc('uExtra'), float(s.blurRim), float(s.blurFalloff), float(s.vibrancy), float(s.edgeBleed))
		p.setUniformValue(loc('uFill'), *(float(c) for c in s.color), float(s.fill))
		table = np.ascontiguousarray(_edgeTable(s.edge), dtype=np.float32)
		p.setUniformValueArray(loc('uSnell'), table, len(table), 1)
		f.glEnable(GL_BLEND)
		f.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
		f.glDrawArrays(GL_TRIANGLES, 0, 3)
		f.glDisable(GL_BLEND)
