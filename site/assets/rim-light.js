/* Relights the key rim of a Borosilicate picture from its exported normal map. No dependencies, no build step.
 *
 * Markup: <img src="hero.png" data-rim-light="hero-light.png" ...>
 * A transparent WebGL canvas is laid over the picture. With a fine pointer the lamp is the pointer (even outside the
 * picture); on touch screens the picture's scroll position sweeps the lamp from upper left to upper right. The light
 * eases toward its target in about 150 ms. No WebGL, or prefers-reduced-motion, draws the old fixed upper-left light.
 * Nothing runs at rest: frames are requested only while a target is changing or an image comes into view.
 *
 * Optional parallax layers: data-parallax-backdrop="hero-backdrop.webp" data-parallax-mask="hero-mask.png" splits the
 * picture into a backdrop and a masked glass/refraction layer. The canvas then draws both layers and the rim, shifting
 * the backdrop and glass by different amounts as the picture scrolls through the viewport; the rim stays on the glass.
 * The plain <img> stays underneath as the no-JS, no-WebGL and reduced-motion picture, and reduced motion skips loading
 * the extra layers altogether.
 */
(() => {
  'use strict';
  const stats = window.__rimLight = {draws: 0, frames: 0, images: 0, webgl: 0, fallback: 0, reduced: false,
    parallax: 0, hero: null};
  const FIXED = (() => {
    const x = -0.672, y = -0.740, l = Math.hypot(x, y);
    return [x / l, y / l];
  })();
  // Parallax travel in the hero's 1600 x 900 logical coordinates; at most one backdrop amplitude must fit the margin.
  const PARALLAX = {backdrop: 32, glass: -10, height: 900};
  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const fine = window.matchMedia && window.matchMedia('(pointer: fine)').matches;
  stats.reduced = !!reduced;
  const images = Array.from(document.querySelectorAll('img[data-rim-light]'));
  if (!images.length) return;
  const TAU = 0.045; // exponential time constant, ~95% settled in 135 ms
  const states = [];
  let raf = null;
  let lastTime = 0;
  let pointer = null;

  const VERT = `
    attribute vec2 aPos;
    varying vec2 vUv;
    void main() {
      vUv = vec2(aPos.x * 0.5 + 0.5, 0.5 - aPos.y * 0.5);
      gl_Position = vec4(aPos, 0.0, 1.0);
    }`;
  const FRAG = `
    precision mediump float;
    uniform sampler2D uLight;
    uniform vec2 uImageSize;
    uniform vec2 uLightOffset;
    uniform vec2 uLightSize;
    uniform vec3 uLightPos; // xy lamp point or direction; z > 0.5 means a point
    uniform vec3 uColor;
    varying vec2 vUv;
    void main() {
      vec2 full = vUv * uImageSize;
      vec2 luv = (full - uLightOffset) / max(uLightSize, vec2(1.0));
      if (luv.x < 0.0 || luv.x > 1.0 || luv.y < 0.0 || luv.y > 1.0) discard;
      vec4 lm = texture2D(uLight, luv);
      if (lm.a < 0.002) discard;
      vec2 n = lm.rg * 2.0 - 1.0;
      float nl = length(n);
      if (nl < 0.001) discard;
      n /= nl;
      vec2 L;
      if (uLightPos.z > 0.5) {
        vec2 d = uLightPos.xy - full;
        L = d / max(length(d), 1.0);
      } else {
        L = normalize(uLightPos.xy);
      }
      float d = dot(n, L);
      float facing = 0.9 * pow(max(d, 0.0), 2.0) + 0.35 * pow(max(-d, 0.0), 2.0) + 0.12;
      float rim = clamp(lm.b * facing, 0.0, 1.0) * smoothstep(0.0, 0.01, lm.a);
      gl_FragColor = vec4(uColor, rim);
    }`;

  const PARALLAX_FRAG = `
    precision mediump float;
    uniform sampler2D uLight;
    uniform sampler2D uScene;
    uniform sampler2D uBackdrop;
    uniform sampler2D uMask;
    uniform vec2 uImageSize;
    uniform vec2 uBackdropSize;
    uniform float uBackdropMargin;
    uniform vec2 uGlassOffset;
    uniform vec2 uBackdropOffset;
    uniform vec2 uLightOffset;
    uniform vec2 uLightSize;
    uniform vec3 uLightPos; // xy lamp point or direction; z > 0.5 means a point
    uniform vec3 uColor;
    varying vec2 vUv;
    void main() {
      vec2 P = vUv * uImageSize;
      vec2 bP = vec2(P.x, P.y - uBackdropOffset.y + uBackdropMargin);
      vec3 color = texture2D(uBackdrop, bP / uBackdropSize).rgb;
      vec2 G = P - uGlassOffset;
      vec2 gUv = G / uImageSize;
      if (gUv.x >= 0.0 && gUv.x <= 1.0 && gUv.y >= 0.0 && gUv.y <= 1.0) {
        float m = texture2D(uMask, gUv).r;
        if (m > 0.0) color = mix(color, texture2D(uScene, gUv).rgb, m);
      }
      vec2 luv = (G - uLightOffset) / max(uLightSize, vec2(1.0));
      if (luv.x >= 0.0 && luv.x <= 1.0 && luv.y >= 0.0 && luv.y <= 1.0) {
        vec4 lm = texture2D(uLight, luv);
        if (lm.a >= 0.002) {
          vec2 n = lm.rg * 2.0 - 1.0;
          float nl = length(n);
          if (nl >= 0.001) {
            n /= nl;
            vec2 L;
            if (uLightPos.z > 0.5) {
              vec2 d = uLightPos.xy - G;
              L = d / max(length(d), 1.0);
            } else {
              L = normalize(uLightPos.xy);
            }
            float d = dot(n, L);
            float facing = 0.9 * pow(max(d, 0.0), 2.0) + 0.35 * pow(max(-d, 0.0), 2.0) + 0.12;
            float rim = clamp(lm.b * facing, 0.0, 1.0) * smoothstep(0.0, 0.01, lm.a);
            color = mix(color, uColor, rim);
          }
        }
      }
      gl_FragColor = vec4(color, 1.0);
    }`;

  function compile(gl, type, source) {
    const s = gl.createShader(type);
    gl.shaderSource(s, source);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
      gl.deleteShader(s);
      return null;
    }
    return s;
  }

  function normalize(x, y) {
    const l = Math.hypot(x, y) || 1;
    return [x / l, y / l];
  }

  function webglAvailable() {
    try {
      const c = document.createElement('canvas');
      return !!(c.getContext('webgl') || c.getContext('experimental-webgl'));
    } catch (_) {
      return false;
    }
  }

  function loadImage(url) {
    return new Promise((resolve, reject) => {
      const im = new Image();
      im.onload = () => resolve(im);
      im.onerror = reject;
      im.src = url;
    });
  }

  async function loadMeta(lightUrl) {
    try {
      const r = await fetch(lightUrl.replace(/\.png(?:\?.*)?$/, '.json'));
      if (!r.ok) return null;
      const m = await r.json();
      if (m && Array.isArray(m.offset) && m.width && m.height) return m;
    } catch (_) { /* file:// or no crop */ }
    return null;
  }

  function lampForEvent(img, e) {
    const r = img.getBoundingClientRect();
    return {
      x: (e.clientX - r.left) * img.naturalWidth / Math.max(1, r.width),
      y: (e.clientY - r.top) * img.naturalHeight / Math.max(1, r.height),
      isPoint: true,
    };
  }

  function scrollDirection(img) {
    const r = img.getBoundingClientRect();
    const vh = window.innerHeight || document.documentElement.clientHeight || 1;
    const p = Math.min(1, Math.max(0, (vh - r.top) / Math.max(1, vh + r.height)));
    const a = (-135 + 90 * p) * Math.PI / 180;
    return {x: Math.cos(a), y: Math.sin(a), isPoint: false};
  }

  function sameLight(a, b) {
    return a.isPoint === b.isPoint && Math.abs(a.x - b.x) < 0.05 && Math.abs(a.y - b.y) < 0.05;
  }

  function layoutCanvas(st) {
    if (!st.canvas || !st.img) return;
    const img = st.img, c = st.canvas;
    if (st.parallax && !st.is2d) {
      const iw = img.clientWidth, ih = img.clientHeight;
      if (!iw || !ih) return;
      c.style.left = (img.offsetLeft + img.clientLeft) + 'px';
      c.style.top = (img.offsetTop + img.clientTop) + 'px';
      c.style.width = iw + 'px';
      c.style.height = ih + 'px';
      return;
    }
    const iw = img.offsetWidth, ih = img.offsetHeight;
    if (!iw || !ih) return;
    if (st.is2d && st.crop) {
      const cr = st.crop;
      c.style.left = (img.offsetLeft + cr.offset[0] * iw / img.naturalWidth) + 'px';
      c.style.top = (img.offsetTop + cr.offset[1] * ih / img.naturalHeight) + 'px';
      c.style.width = (cr.width * iw / img.naturalWidth) + 'px';
      c.style.height = (cr.height * ih / img.naturalHeight) + 'px';
    } else {
      c.style.left = img.offsetLeft + 'px';
      c.style.top = img.offsetTop + 'px';
      c.style.width = iw + 'px';
      c.style.height = ih + 'px';
    }
  }

  function updateParallax(st) {
    if (!st.parallax || reduced) return;
    const r = st.img.getBoundingClientRect();
    const vh = window.innerHeight || document.documentElement.clientHeight || 1;
    const p = Math.min(1, Math.max(0, (vh - r.top) / Math.max(1, vh + r.height)));
    const t = p * 2 - 1;
    const scale = st.parallax.scale;
    const bg = PARALLAX.backdrop * t * scale;
    const glass = PARALLAX.glass * t * scale;
    const pa = st.parallax;
    if (Math.abs(bg - pa.bg) < 0.01 && Math.abs(glass - pa.glass) < 0.01) return;
    pa.bg = bg;
    pa.glass = glass;
    pa.p = p;
    st.dirty = true;
  }

  function updateTargets() {
    for (const st of states) {
      if (!st.ready || !st.active) continue;
      updateParallax(st);
      let target = null;
      if (reduced) target = {x: FIXED[0], y: FIXED[1], isPoint: false};
      else if (fine && pointer) target = lampForEvent(st.img, pointer);
      else if (!fine) target = scrollDirection(st.img);
      if (!target) continue;
      if (!sameLight(st.target, target)) {
        st.target = target;
        st.dirty = true;
      }
    }
  }

  function step(now) {
    raf = null;
    const dt = Math.min(0.1, lastTime ? (now - lastTime) / 1000 : 0.016);
    lastTime = now;
    stats.frames++;
    const k = 1 - Math.exp(-dt / TAU);
    let moving = false;
    for (const st of states) {
      if (!st.ready || !st.active || !st.draw) continue;
      if (st.current.isPoint !== st.target.isPoint) {
        st.current = {...st.target};
      } else {
        const dx = st.target.x - st.current.x;
        const dy = st.target.y - st.current.y;
        if (Math.abs(dx) > 0.02 || Math.abs(dy) > 0.02) {
          st.current.x += dx * k;
          st.current.y += dy * k;
          if (Math.abs(st.target.x - st.current.x) > 0.05 || Math.abs(st.target.y - st.current.y) > 0.05) moving = true;
          st.dirty = true;
        }
      }
      if (st.dirty) {
        st.dirty = false;
        st.draw();
      }
    }
    if (moving) schedule();
    else lastTime = 0;
  }

  function schedule() {
    if (raf === null) raf = requestAnimationFrame(step);
  }

  function markDirty() {
    updateTargets();
    for (const st of states) if (st.ready && st.active && st.dirty) schedule();
  }

  function setup2D(st, lightImg, meta) {
    const c = st.canvas;
    const crop = meta || {offset: [0, 0], width: lightImg.width, height: lightImg.height};
    st.is2d = true;
    st.crop = crop;
    c.width = crop.width;
    c.height = crop.height;
    layoutCanvas(st);
    const ctx = c.getContext('2d');
    if (!ctx) return;
    const tmp = document.createElement('canvas');
    tmp.width = crop.width; tmp.height = crop.height;
    const tctx = tmp.getContext('2d');
    tctx.drawImage(lightImg, 0, 0, crop.width, crop.height);
    let src;
    try { src = tctx.getImageData(0, 0, crop.width, crop.height); } catch (_) { return; }
    const out = ctx.createImageData(crop.width, crop.height);
    const a = src.data, b = out.data;
    for (let i = 0; i < a.length; i += 4) {
      const mask = a[i + 3] / 255;
      if (mask < 0.002) continue;
      const nx = a[i] / 127.5 - 1, ny = a[i + 1] / 127.5 - 1;
      const nl = Math.hypot(nx, ny) || 1;
      const d = (nx / nl) * FIXED[0] + (ny / nl) * FIXED[1];
      const pos = Math.max(d, 0), neg = Math.max(-d, 0);
      const facing = 0.9 * pos * pos + 0.35 * neg * neg + 0.12;
      const rim = Math.min(1, Math.max(0, (a[i + 2] / 255) * facing)) * Math.min(1, mask / 0.01);
      b[i] = 255; b[i + 1] = 255; b[i + 2] = 255; b[i + 3] = Math.round(rim * 255);
    }
    ctx.putImageData(out, 0, 0);
    stats.fallback++;
    stats.draws++;
    st.ready = true;
    st.active = true;
  }

  function setupWebGL(st, lightImg, meta) {
    const gl = st.canvas.getContext('webgl', {alpha: true, premultipliedAlpha: false, antialias: false, depth: false, stencil: false});
    if (!gl) return false;
    const vs = compile(gl, gl.VERTEX_SHADER, VERT);
    const fs = compile(gl, gl.FRAGMENT_SHADER, FRAG);
    if (!vs || !fs) return false;
    const prog = gl.createProgram();
    gl.attachShader(prog, vs); gl.attachShader(prog, fs); gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return false;
    gl.useProgram(prog);
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
    const aPos = gl.getAttribLocation(prog, 'aPos');
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);
    const tex = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, lightImg);
    const u = {};
    for (const n of ['uLight', 'uImageSize', 'uLightOffset', 'uLightSize', 'uLightPos', 'uColor']) u[n] = gl.getUniformLocation(prog, n);
    const fullW = st.img.naturalWidth, fullH = st.img.naturalHeight;
    const crop = meta || {offset: [0, 0], width: lightImg.width, height: lightImg.height};
    st.is2d = false;
    st.crop = crop;
    layoutCanvas(st);
    st.canvas.width = fullW; st.canvas.height = fullH;
    gl.viewport(0, 0, fullW, fullH);
    gl.disable(gl.BLEND);
    gl.clearColor(0, 0, 0, 0);
    gl.uniform1i(u.uLight, 0);
    gl.uniform2f(u.uImageSize, fullW, fullH);
    gl.uniform2f(u.uLightOffset, crop.offset[0], crop.offset[1]);
    gl.uniform2f(u.uLightSize, crop.width, crop.height);
    gl.uniform3f(u.uColor, 1, 1, 1);
    st.draw = () => {
      gl.clear(gl.COLOR_BUFFER_BIT);
      if (st.current.isPoint) gl.uniform3f(u.uLightPos, st.current.x, st.current.y, 1);
      else {
        const d = normalize(st.current.x, st.current.y);
        gl.uniform3f(u.uLightPos, d[0], d[1], 0);
      }
      gl.drawArrays(gl.TRIANGLES, 0, 6);
      stats.draws++;
    };
    stats.webgl++;
    st.ready = true;
    return true;
  }

  function setupParallaxWebGL(st, lightImg, meta) {
    const gl = st.canvas.getContext('webgl', {alpha: true, premultipliedAlpha: false, antialias: false, depth: false, stencil: false});
    if (!gl) return false;
    const vs = compile(gl, gl.VERTEX_SHADER, VERT);
    const fs = compile(gl, gl.FRAGMENT_SHADER, PARALLAX_FRAG);
    if (!vs || !fs) return false;
    const prog = gl.createProgram();
    gl.attachShader(prog, vs); gl.attachShader(prog, fs); gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return false;
    gl.useProgram(prog);
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
    const aPos = gl.getAttribLocation(prog, 'aPos');
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    const upload = (unit, image) => {
      gl.activeTexture(gl.TEXTURE0 + unit);
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
    };
    try {
      upload(0, lightImg);
      upload(1, st.img);
      upload(2, st.parallax.backdrop);
      upload(3, st.parallax.mask);
    } catch (_) {
      return false;
    }
    const u = {};
    for (const n of ['uLight', 'uScene', 'uBackdrop', 'uMask', 'uImageSize', 'uBackdropSize', 'uBackdropMargin',
      'uGlassOffset', 'uBackdropOffset', 'uLightOffset', 'uLightSize', 'uLightPos', 'uColor']) u[n] = gl.getUniformLocation(prog, n);
    const fullW = st.img.naturalWidth, fullH = st.img.naturalHeight;
    const crop = meta || {offset: [0, 0], width: lightImg.width, height: lightImg.height};
    st.is2d = false;
    st.crop = crop;
    layoutCanvas(st);
    st.canvas.width = fullW; st.canvas.height = fullH;
    gl.viewport(0, 0, fullW, fullH);
    gl.disable(gl.BLEND);
    gl.clearColor(0, 0, 0, 0);
    gl.uniform1i(u.uLight, 0);
    gl.uniform1i(u.uScene, 1);
    gl.uniform1i(u.uBackdrop, 2);
    gl.uniform1i(u.uMask, 3);
    gl.uniform2f(u.uImageSize, fullW, fullH);
    gl.uniform2f(u.uBackdropSize, st.parallax.backdrop.naturalWidth, st.parallax.backdrop.naturalHeight);
    gl.uniform1f(u.uBackdropMargin, st.parallax.margin);
    gl.uniform2f(u.uLightOffset, crop.offset[0], crop.offset[1]);
    gl.uniform2f(u.uLightSize, crop.width, crop.height);
    gl.uniform3f(u.uColor, 1, 1, 1);
    st.draw = () => {
      const pa = st.parallax;
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform2f(u.uGlassOffset, 0, pa.glass);
      gl.uniform2f(u.uBackdropOffset, 0, pa.bg);
      if (st.current.isPoint) gl.uniform3f(u.uLightPos, st.current.x, st.current.y - pa.glass, 1);
      else {
        const d = normalize(st.current.x, st.current.y);
        gl.uniform3f(u.uLightPos, d[0], d[1], 0);
      }
      gl.drawArrays(gl.TRIANGLES, 0, 6);
      stats.draws++;
      stats.hero = {progress: pa.p, bg: pa.bg / pa.scale, glass: pa.glass / pa.scale};
    };
    stats.webgl++;
    stats.parallax++;
    st.ready = true;
    return true;
  }

  async function init(st) {
    const img = st.img;
    if (!img.naturalWidth || !img.naturalHeight) return;
    const lightUrl = new URL(img.dataset.rimLight, location.href).href;
    const parallaxWanted = !!(img.dataset.parallaxBackdrop && img.dataset.parallaxMask) && !reduced && webglAvailable();
    let lightImg, meta, backdropImg = null, maskImg = null;
    try {
      const jobs = [loadImage(lightUrl), loadMeta(lightUrl)];
      if (parallaxWanted) {
        const backdropUrl = new URL(img.dataset.parallaxBackdrop, location.href).href;
        const maskUrl = new URL(img.dataset.parallaxMask, location.href).href;
        jobs.push(loadImage(backdropUrl).catch(() => null), loadImage(maskUrl).catch(() => null));
      }
      const loaded = await Promise.all(jobs);
      lightImg = loaded[0]; meta = loaded[1];
      if (parallaxWanted) { backdropImg = loaded[2]; maskImg = loaded[3]; }
    } catch (_) { return; }
    if (parallaxWanted && backdropImg && maskImg &&
        backdropImg.naturalWidth === img.naturalWidth && backdropImg.naturalHeight >= img.naturalHeight &&
        maskImg.naturalWidth === img.naturalWidth && maskImg.naturalHeight === img.naturalHeight) {
      st.parallax = {
        backdrop: backdropImg,
        mask: maskImg,
        margin: (backdropImg.naturalHeight - img.naturalHeight) / 2,
        scale: img.naturalHeight / PARALLAX.height,
        bg: 0, glass: 0, p: 0.5,
      };
    }
    st.current = {x: FIXED[0], y: FIXED[1], isPoint: false};
    st.target = {x: FIXED[0], y: FIXED[1], isPoint: false};
    st.dirty = true;
    const wrap = document.createElement('span');
    wrap.className = 'rim-wrap';
    img.parentNode.insertBefore(wrap, img);
    wrap.appendChild(img);
    st.canvas = document.createElement('canvas');
    st.canvas.className = 'rim-canvas';
    st.canvas.setAttribute('aria-hidden', 'true');
    const style = getComputedStyle(img);
    st.canvas.style.borderRadius = style.borderRadius;
    if (st.parallax) {
      const radius = parseFloat(style.borderTopLeftRadius) || 0;
      const border = parseFloat(style.borderLeftWidth) || 0;
      st.canvas.style.borderRadius = Math.max(0, radius - border) + 'px';
    }
    wrap.appendChild(st.canvas);
    let ok = false;
    if (st.parallax) {
      ok = setupParallaxWebGL(st, lightImg, meta);
      if (!ok) {
        st.parallax = null;
        st.canvas.style.borderRadius = style.borderRadius;
      }
    }
    if (!ok) ok = setupWebGL(st, lightImg, meta);
    if (!ok) {
      st.parallax = null;
      st.canvas.style.borderRadius = style.borderRadius;
      setup2D(st, lightImg, meta);
      return;
    }
    if (reduced) {
      st.active = true;
      st.target = {x: FIXED[0], y: FIXED[1], isPoint: false};
      st.current = {...st.target};
      st.draw();
      return;
    }
    if ('IntersectionObserver' in window) {
      st.observer = new IntersectionObserver((entries) => {
        for (const e of entries) {
          st.active = e.isIntersecting;
          if (st.active) {
            updateParallax(st);
            if (fine && pointer) st.target = lampForEvent(st.img, pointer);
            else if (!fine) st.target = scrollDirection(st.img);
            st.dirty = true;
            schedule();
          }
        }
      }, {rootMargin: '80px'});
      st.observer.observe(img);
    } else {
      st.active = true;
      updateParallax(st);
      st.dirty = true;
      schedule();
    }
  }

  for (const img of images) {
    const st = {img, ready: false, active: false, dirty: false, draw: null,
      current: {x: FIXED[0], y: FIXED[1], isPoint: false},
      target: {x: FIXED[0], y: FIXED[1], isPoint: false}};
    states.push(st);
    stats.images++;
    if (img.complete && img.naturalWidth) init(st);
    else img.addEventListener('load', () => init(st), {once: true});
  }

  window.addEventListener('resize', () => {
    for (const st of states) layoutCanvas(st);
    if (!reduced) markDirty();
  }, {passive: true});
  if (!reduced) {
    if (fine) {
      window.addEventListener('pointermove', (e) => {
        pointer = {clientX: e.clientX, clientY: e.clientY};
        markDirty();
      }, {passive: true});
    }
    window.addEventListener('scroll', markDirty, {passive: true});
  }
})();
