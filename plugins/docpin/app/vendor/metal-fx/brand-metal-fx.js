/*
 * Browser-native DocPin port of metal-fx (MIT).
 * Copyright (c) 2026 Jakub Antalik.
 * Upstream commit: be1bf89c63056521a4e8224f368768314c9006f7
 * Source: https://github.com/Jakubantalik/metal-fx
 *
 * This direct ESM port retains the upstream plasma shader, shared 96px WebGL
 * field, circle/rounded-button compositor, and luminance-driven SVG glow
 * without React. DocPin's opt-in setBend(x, y) adapts the v2 cursor dent to
 * bounded circular paths while retaining this shared v1 shader and glow.
 */

const CANONICAL_GL_SIZE = 96;
const FRAME_INTERVAL_MS = 66;
const GLOW_READBACK_INTERVAL_MS = 1500;
const GL_DPR_CAP = 2;
const PERIM_SAMPLES = 16;
const MIN_DWELL_MS = 3000;
const CIRCLE_BEND_SPREAD = 0.65;

const LIGHT_CHROMATIC = {
  colors: ["#ffffff", "#ffffff", "#ffffff", "#ffb3b3", "#adadad", "#f5ff70", "#007cff"],
  alphas: [1, 1, 1, 1, 1, 1, 1],
  direction: 80,
  speed: 1.2,
  intensity: 2,
  scale: 2.5,
  softness: 0.18,
  distortion: 0.3,
  complexity: 0.68,
  shape: 1,
  blur: 1,
  vignette: 0.24,
  vigOpacity: 0.16,
  shaderOpacity: 1,
};

const VERT_SHADER_SRC = `
  attribute vec2 a_position;
  void main() { gl_Position = vec4(a_position, 0.0, 1.0); }
`;

const FRAG_SHADER_SRC = `
  precision highp float;

  uniform vec2 u_resolution;
  uniform float u_time;
  uniform vec3 u_color1, u_color2, u_color3, u_color4, u_color5, u_color6, u_color7;
  uniform float u_alpha1, u_alpha2, u_alpha3, u_alpha4, u_alpha5, u_alpha6, u_alpha7;
  uniform float u_intensity, u_scale, u_direction;
  uniform float u_softness, u_distortion, u_complexity, u_shape;
  uniform float u_vignette, u_vigOpacity, u_blur, u_shaderOpacity;

  vec3 mod289(vec3 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
  vec2 mod289v2(vec2 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
  vec3 permute(vec3 x) { return mod289((x * 34.0 + 1.0) * x); }

  float snoise(vec2 v) {
    const vec4 C = vec4(0.211324865405187, 0.366025403784439,
                        -0.577350269189626, 0.024390243902439);
    vec2 i = floor(v + dot(v, C.yy));
    vec2 x0 = v - i + dot(i, C.xx);
    vec2 i1 = (x0.x > x0.y) ? vec2(1.0, 0.0) : vec2(0.0, 1.0);
    vec4 x12 = x0.xyxy + C.xxzz;
    x12.xy -= i1;
    i = mod289v2(i);
    vec3 p = permute(permute(i.y + vec3(0.0, i1.y, 1.0)) + i.x + vec3(0.0, i1.x, 1.0));
    vec3 m = max(0.5 - vec3(dot(x0, x0), dot(x12.xy, x12.xy), dot(x12.zw, x12.zw)), 0.0);
    m = m * m; m = m * m;
    vec3 x_ = 2.0 * fract(p * C.www) - 1.0;
    vec3 h = abs(x_) - 0.5;
    vec3 ox = floor(x_ + 0.5);
    vec3 a0 = x_ - ox;
    m *= 1.79284291400159 - 0.85373472095314 * (a0 * a0 + h * h);
    vec3 g;
    g.x = a0.x * x0.x + h.x * x0.y;
    g.yz = a0.yz * x12.xz + h.yz * x12.yw;
    return 130.0 * dot(m, g);
  }

  float fbm(vec2 p, float oct) {
    float val = 0.0, amp = 0.5;
    int n = int(oct);
    for (int i = 0; i < 7; i++) {
      if (i >= n) break;
      val += amp * snoise(p);
      p *= 2.0;
      amp *= 0.5;
    }
    return val;
  }

  float nfbm(vec2 p) { return fbm(p, 3.0 + u_complexity * 4.0); }

  vec3 palette(float t) {
    t = clamp(t, 0.0, 1.0);
    t = t * t * (3.0 - 2.0 * t);
    float k = 64.0;
    float w1 = u_alpha1 * exp(-k * t * t);
    float w2 = u_alpha2 * exp(-k * (t - 0.25) * (t - 0.25));
    float w3 = u_alpha3 * exp(-k * (t - 0.5)  * (t - 0.5));
    float w4 = u_alpha4 * exp(-k * (t - 0.75) * (t - 0.75));
    float w5 = u_alpha5 * exp(-k * (t - 1.0) * (t - 1.0));
    float total = w1 + w2 + w3 + w4 + w5 + 0.0001;
    return (u_color1 * w1 + u_color2 * w2 + u_color3 * w3 +
            u_color4 * w4 + u_color5 * w5) / total;
  }

  float paletteAlpha(float t) {
    t = clamp(t, 0.0, 1.0);
    t = t * t * (3.0 - 2.0 * t);
    float k = 64.0;
    float w1 = u_alpha1 * exp(-k * t * t);
    float w2 = u_alpha2 * exp(-k * (t - 0.25) * (t - 0.25));
    float w3 = u_alpha3 * exp(-k * (t - 0.5)  * (t - 0.5));
    float w4 = u_alpha4 * exp(-k * (t - 0.75) * (t - 0.75));
    float w5 = u_alpha5 * exp(-k * (t - 1.0) * (t - 1.0));
    float totalW = w1 + w2 + w3 + w4 + w5 + 0.0001;
    float rawW = exp(-k * t * t)
               + exp(-k * (t - 0.25) * (t - 0.25))
               + exp(-k * (t - 0.5)  * (t - 0.5))
               + exp(-k * (t - 0.75) * (t - 0.75))
               + exp(-k * (t - 1.0)  * (t - 1.0))
               + 0.0001;
    return totalW / rawW;
  }

  vec2 warp(vec2 p, float t) {
    float str = u_distortion * 2.0;
    return vec2(
      nfbm(p + vec2(t * 0.1, 0.0)),
      nfbm(p + vec2(0.0, t * 0.12) + 5.0)
    ) * str;
  }

  vec3 computeEffect(vec2 uv, float aspect, float t, float dist, float cpx) {
    vec2 p = (uv - 0.5) * u_scale;
    p.x *= aspect;
    p += vec2(cos(u_direction), sin(u_direction)) * t * 0.15;
    float freq = 3.0 + cpx * 8.0;
    float val = 0.0;
    val += sin(p.x * freq + t);
    val += sin(p.y * freq + t * 1.3);
    val += sin((p.x + p.y) * freq * 0.7 + t * 0.7);
    val += sin(length(p) * freq * 0.8 - t * 1.5);
    vec2 w = warp(p, t);
    val += (w.x + w.y) * dist;
    val = val * 0.2 * u_intensity + 0.5;
    return palette(clamp(val, 0.0, 1.0));
  }

  void main() {
    vec2 uv = gl_FragCoord.xy / u_resolution;
    float aspect = u_resolution.x / u_resolution.y;
    float t = u_time;
    float dist = u_distortion;
    float cpx = u_complexity;
    vec3 col;
    if (u_blur < 0.01) {
      col = computeEffect(uv, aspect, t, dist, cpx);
    } else {
      float r = u_blur * 0.02;
      col  = computeEffect(uv,                  aspect, t, dist, cpx) * 0.4;
      col += computeEffect(uv + vec2( r, 0.0),  aspect, t, dist, cpx) * 0.15;
      col += computeEffect(uv + vec2(-r, 0.0),  aspect, t, dist, cpx) * 0.15;
      col += computeEffect(uv + vec2(0.0,  r),  aspect, t, dist, cpx) * 0.15;
      col += computeEffect(uv + vec2(0.0, -r),  aspect, t, dist, cpx) * 0.15;
    }
    col = pow(col, vec3(1.3));
    float edgeDist = min(min(uv.x, 1.0 - uv.x), min(uv.y, 1.0 - uv.y));
    float vigPx = 40.0 / min(u_resolution.x, u_resolution.y);
    float vigRange = vigPx * (1.0 + u_vignette * 3.0);
    float vig = edgeDist * edgeDist / (vigRange * vigRange);
    vig = smoothstep(0.0, 1.0, vig);
    col *= mix(1.0, vig, u_vignette * u_vigOpacity);
    float colorAlpha = (u_alpha1 + u_alpha2 + u_alpha3 + u_alpha4 + u_alpha5) / 5.0;
    if (colorAlpha < 0.999) {
      vec3 c1d = col - u_color1, c2d = col - u_color2, c3d = col - u_color3,
           c4d = col - u_color4, c5d = col - u_color5;
      float prox1 = exp(-8.0 * dot(c1d, c1d));
      float prox2 = exp(-8.0 * dot(c2d, c2d));
      float prox3 = exp(-8.0 * dot(c3d, c3d));
      float prox4 = exp(-8.0 * dot(c4d, c4d));
      float prox5 = exp(-8.0 * dot(c5d, c5d));
      float pTotal = prox1 + prox2 + prox3 + prox4 + prox5 + 0.0001;
      colorAlpha = (prox1 * u_alpha1 + prox2 * u_alpha2 + prox3 * u_alpha3 +
                    prox4 * u_alpha4 + prox5 * u_alpha5) / pTotal;
    }
    float alpha = colorAlpha;
    alpha += 0.0 * (u_softness + u_shape + u_alpha6 + u_alpha7 + u_color6.x + u_color7.x);
    gl_FragColor = vec4(col, alpha * u_shaderOpacity);
  }
`;

const UNIFORM_NAMES = [
  "u_resolution", "u_time",
  "u_color1", "u_color2", "u_color3", "u_color4", "u_color5", "u_color6", "u_color7",
  "u_alpha1", "u_alpha2", "u_alpha3", "u_alpha4", "u_alpha5", "u_alpha6", "u_alpha7",
  "u_intensity", "u_scale", "u_direction", "u_softness", "u_distortion", "u_complexity",
  "u_shape", "u_vignette", "u_vigOpacity", "u_blur", "u_shaderOpacity",
];

let shared = null;
let lastFrameMs = 0;
let lastReadbackMs = 0;
let glowId = 0;

function hexToRgb(hex) {
  return [1, 3, 5].map((offset) => parseInt(hex.slice(offset, offset + 2), 16) / 255);
}

function rgbToHsv(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const delta = max - min;
  let hue = 0;
  if (delta !== 0) {
    if (max === r) hue = ((g - b) / delta + 6) % 6;
    else if (max === g) hue = (b - r) / delta + 2;
    else hue = (r - g) / delta + 4;
    hue /= 6;
  }
  return [hue, max === 0 ? 0 : delta / max, max];
}

function hsvToRgb(h, s, v) {
  const i = Math.floor(h * 6);
  const f = h * 6 - i;
  const p = v * (1 - s);
  const q = v * (1 - f * s);
  const t = v * (1 - (1 - f) * s);
  const values = [[v, t, p], [q, v, p], [p, v, t], [p, q, v], [t, p, v], [v, p, q]][i % 6];
  return values.map((value) => Math.round(value * 255));
}

function compileShader(gl, type, source) {
  const shader = gl.createShader(type);
  if (!shader) throw new Error("metal-fx: gl.createShader returned null");
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    const info = gl.getShaderInfoLog(shader);
    gl.deleteShader(shader);
    throw new Error(`metal-fx: shader compile failed: ${info || "(no info log)"}`);
  }
  return shader;
}

function buildPipeline(gl) {
  const vert = compileShader(gl, gl.VERTEX_SHADER, VERT_SHADER_SRC);
  const frag = compileShader(gl, gl.FRAGMENT_SHADER, FRAG_SHADER_SRC);
  const program = gl.createProgram();
  if (!program) throw new Error("metal-fx: gl.createProgram returned null");
  gl.attachShader(program, vert);
  gl.attachShader(program, frag);
  gl.linkProgram(program);
  gl.deleteShader(vert);
  gl.deleteShader(frag);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    const info = gl.getProgramInfoLog(program);
    gl.deleteProgram(program);
    throw new Error(`metal-fx: program link failed: ${info || "(no info log)"}`);
  }
  gl.useProgram(program);
  const buffer = gl.createBuffer();
  if (!buffer) throw new Error("metal-fx: gl.createBuffer returned null");
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
  const position = gl.getAttribLocation(program, "a_position");
  gl.enableVertexAttribArray(position);
  gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
  return { program, buffer, uniforms: Object.fromEntries(UNIFORM_NAMES.map((name) => [name, gl.getUniformLocation(program, name)])) };
}

function ensureShared() {
  if (shared) return shared;
  const dpr = Math.min(GL_DPR_CAP, window.devicePixelRatio || 1);
  const size = Math.round(CANONICAL_GL_SIZE * dpr);
  const useOffscreen = typeof OffscreenCanvas !== "undefined";
  const glCanvas = useOffscreen ? new OffscreenCanvas(size, size) : document.createElement("canvas");
  if (!useOffscreen) {
    glCanvas.width = size;
    glCanvas.height = size;
  }
  const gl = glCanvas.getContext("webgl", {
    alpha: true,
    premultipliedAlpha: false,
    antialias: false,
    preserveDrawingBuffer: !useOffscreen,
  }) || (!useOffscreen && glCanvas.getContext("experimental-webgl"));
  if (!gl) throw new Error("metal-fx: WebGL not supported");
  const pipeline = buildPipeline(gl);
  shared = {
    glCanvas,
    gl,
    ...pipeline,
    dpr,
    useOffscreen,
    frameBitmap: null,
    instances: new Set(),
    startMs: performance.now(),
    rafId: 0,
    contextLost: false,
    presetDirty: true,
    glowPixels: new Uint8Array(size * size * 4),
    onVisibilityChange: null,
    onContextLost: null,
    onContextRestored: null,
  };
  shared.onVisibilityChange = () => document.hidden ? stopLoop() : startLoop();
  shared.onContextLost = (event) => {
    event.preventDefault();
    if (shared) {
      shared.contextLost = true;
      stopLoop();
    }
  };
  shared.onContextRestored = () => {
    if (!shared) return;
    const rebuilt = buildPipeline(shared.gl);
    shared.program = rebuilt.program;
    shared.buffer = rebuilt.buffer;
    shared.uniforms = rebuilt.uniforms;
    shared.contextLost = false;
    shared.presetDirty = true;
    for (const instance of shared.instances) instance.everCopied = false;
    startLoop();
  };
  document.addEventListener("visibilitychange", shared.onVisibilityChange);
  glCanvas.addEventListener("webglcontextlost", shared.onContextLost, false);
  glCanvas.addEventListener("webglcontextrestored", shared.onContextRestored, false);
  return shared;
}

function teardownShared() {
  if (!shared) return;
  const current = shared;
  stopLoop();
  document.removeEventListener("visibilitychange", current.onVisibilityChange);
  current.glCanvas.removeEventListener("webglcontextlost", current.onContextLost, false);
  current.glCanvas.removeEventListener("webglcontextrestored", current.onContextRestored, false);
  current.frameBitmap?.close();
  current.gl.deleteBuffer(current.buffer);
  current.gl.deleteProgram(current.program);
  current.gl.getExtension("WEBGL_lose_context")?.loseContext();
  shared = null;
}

function uploadPreset() {
  const { gl, uniforms, glCanvas } = shared;
  const preset = LIGHT_CHROMATIC;
  if (uniforms.u_resolution) gl.uniform2f(uniforms.u_resolution, glCanvas.width, glCanvas.height);
  for (let i = 0; i < 7; i++) {
    const color = uniforms[`u_color${i + 1}`];
    if (color) gl.uniform3f(color, ...hexToRgb(preset.colors[i]));
    const alpha = uniforms[`u_alpha${i + 1}`];
    if (alpha) gl.uniform1f(alpha, preset.alphas[i]);
  }
  for (const [name, value] of [
    ["u_intensity", preset.intensity], ["u_scale", preset.scale],
    ["u_direction", preset.direction * Math.PI / 180], ["u_softness", preset.softness],
    ["u_distortion", preset.distortion], ["u_complexity", preset.complexity],
    ["u_shape", preset.shape], ["u_vignette", preset.vignette],
    ["u_vigOpacity", preset.vigOpacity], ["u_blur", preset.blur],
    ["u_shaderOpacity", preset.shaderOpacity],
  ]) if (uniforms[name]) gl.uniform1f(uniforms[name], value);
  shared.presetDirty = false;
}

function renderSharedFrame(now) {
  const { gl, uniforms, glCanvas } = shared;
  gl.viewport(0, 0, glCanvas.width, glCanvas.height);
  gl.clearColor(0, 0, 0, 0);
  gl.clear(gl.COLOR_BUFFER_BIT);
  if (shared.presetDirty) uploadPreset();
  if (uniforms.u_time) gl.uniform1f(uniforms.u_time, ((now - shared.startMs) / 1000) * LIGHT_CHROMATIC.speed);
  gl.drawArrays(gl.TRIANGLES, 0, 6);
}

function resizeInstance(instance) {
  const rect = instance.root.getBoundingClientRect();
  instance.cssWidth = Math.max(1, Math.round(rect.width));
  instance.cssHeight = Math.max(1, Math.round(rect.height));
  const maxRadius = Math.min(instance.cssWidth, instance.cssHeight) / 2;
  instance.cornerRadius = instance.kind === "circle" ? maxRadius : Math.min(instance.borderRadius, maxRadius);
  instance.dpr = window.devicePixelRatio || 1;
  const width = Math.max(1, Math.round(instance.cssWidth * instance.dpr));
  const height = Math.max(1, Math.round(instance.cssHeight * instance.dpr));
  if (instance.canvas.width !== width || instance.canvas.height !== height) {
    instance.canvas.width = width;
    instance.canvas.height = height;
    instance.everCopied = false;
  }
  instance.rebuildGlow();
}

function cropRect(instance) {
  const { glCanvas } = shared;
  const cw = glCanvas.width;
  const ch = glCanvas.height;
  const dw = instance.cssWidth * instance.dpr;
  const dh = instance.cssHeight * instance.dpr;
  const basisWidth = 140 * instance.dpr;
  const basisHeight = 40 * instance.dpr;
  const srcWidth = Math.min(cw, (dw * (cw / basisWidth)) / instance.shaderScale);
  const srcHeight = Math.min(ch, (dh * (ch / basisHeight)) / instance.shaderScale);
  return { sx: (cw - srcWidth) / 2, sy: (ch - srcHeight) / 2, srcWidth, srcHeight };
}

function bentCirclePath(instance, inset) {
  const { ctx, canvas, dpr, cornerRadius, bendAmplitude, bendAngle } = instance;
  const amplitude = Math.min(bendAmplitude, cornerRadius * 0.25) * dpr;
  ctx.beginPath();
  for (let i = 0; i <= 96; i++) {
    const angle = bendAngle + i / 96 * Math.PI * 2;
    const delta = Math.atan2(Math.sin(angle - bendAngle), Math.cos(angle - bendAngle));
    const dent = amplitude * Math.exp(-0.5 * (delta / CIRCLE_BEND_SPREAD) ** 2);
    const radius = Math.max(0, cornerRadius * dpr - inset - dent);
    const x = canvas.width / 2 + Math.cos(angle) * radius;
    const y = canvas.height / 2 + Math.sin(angle) * radius;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.closePath();
}

function copyShader(instance) {
  const source = shared.frameBitmap || shared.glCanvas;
  const { width, height } = instance.canvas;
  if (width < 1 || height < 1) return;
  const crop = cropRect(instance);
  const ctx = instance.ctx;
  const bent = instance.kind === "circle" && instance.bendAmplitude > 0;
  ctx.clearRect(0, 0, width, height);
  if (bent) {
    ctx.save();
    bentCirclePath(instance, 0);
    ctx.clip();
  }
  ctx.drawImage(source, crop.sx, crop.sy, crop.srcWidth, crop.srcHeight, 0, 0, width, height);
  if (bent) ctx.restore();
  const stroke = instance.ringCssPx * instance.dpr;
  ctx.save();
  ctx.globalCompositeOperation = "destination-out";
  ctx.fillStyle = "#000";
  if (bent) bentCirclePath(instance, stroke);
  else {
    ctx.beginPath();
    ctx.roundRect(stroke, stroke, width - 2 * stroke, height - 2 * stroke, Math.max(0, (instance.cornerRadius - instance.ringCssPx) * instance.dpr));
  }
  ctx.fill();
  ctx.restore();
}

function ensureGlowPixels(now) {
  if (now - lastReadbackMs < GLOW_READBACK_INTERVAL_MS) return;
  lastReadbackMs = now;
  const { gl, glCanvas, glowPixels } = shared;
  gl.readPixels(0, 0, glCanvas.width, glCanvas.height, gl.RGBA, gl.UNSIGNED_BYTE, glowPixels);
}

function mapToGlow(instance, x, y) {
  const crop = cropRect(instance);
  return {
    x: Math.round(crop.sx + (x / instance.cssWidth) * crop.srcWidth),
    y: Math.round(shared.glCanvas.height - 1 - (crop.sy + (y / instance.cssHeight) * crop.srcHeight)),
  };
}

function sampleRegion(instance, x, y, radius, chromatic = false) {
  const point = mapToGlow(instance, x, y);
  const width = shared.glCanvas.width;
  const height = shared.glCanvas.height;
  const pixels = shared.glowPixels;
  const x0 = Math.max(0, point.x - radius);
  const x1 = Math.min(width, point.x + radius + 1);
  const y0 = Math.max(0, point.y - radius);
  const y1 = Math.min(height, point.y + radius + 1);
  let r = 0, g = 0, b = 0, lum = 0, count = 0, bestScore = -1;
  for (let py = y0; py < y1; py++) {
    for (let px = x0; px < x1; px++) {
      const offset = (py * width + px) * 4;
      const rr = pixels[offset], gg = pixels[offset + 1], bb = pixels[offset + 2];
      if (chromatic) {
        const max = Math.max(rr, gg, bb);
        const score = (max ? (max - Math.min(rr, gg, bb)) / max : 0) * (0.35 + 0.65 * max / 255);
        if (score > bestScore) { bestScore = score; r = rr; g = gg; b = bb; }
      } else {
        r += rr; g += gg; b += bb;
      }
      lum += (0.2126 * rr + 0.7152 * gg + 0.0722 * bb) / 255;
      count++;
    }
  }
  return chromatic
    ? { r, g, b, lum: count ? lum / count : 0 }
    : { r: count ? r / count : 255, g: count ? g / count : 255, b: count ? b / count : 255, lum: count ? lum / count : 0 };
}

function sampleShaderLumAt(instance, x, y, radius) {
  return sampleRegion(instance, x, y, radius).lum;
}

function rrPerim(width, height, radius) {
  const r = Math.max(0, Math.min(radius, Math.min(width, height) / 2));
  return 2 * Math.max(0, width - 2 * r) + 2 * Math.max(0, height - 2 * r) + 2 * Math.PI * r;
}

function shapePerim(width, height, radius, kind) {
  if (kind === "circle") return 2 * Math.PI * Math.max(0, Math.min(radius, Math.min(width, height) / 2));
  return rrPerim(width, height, radius);
}

function sampleAtArc(arc, width, height, radius, inset, outward, kind) {
  const r = Math.max(0, Math.min(radius, Math.min(width, height) / 2));
  if (kind === "circle") {
    const perimeter = 2 * Math.PI * r;
    const s = ((arc % perimeter) + perimeter) % perimeter;
    const theta = -Math.PI / 2 + s / perimeter * Math.PI * 2;
    const sampleRadius = Math.max(0, r - inset + outward);
    return { x: width / 2 + sampleRadius * Math.cos(theta), y: height / 2 + sampleRadius * Math.sin(theta) };
  }
  const topLength = Math.max(0, width - 2 * r);
  const sideLength = Math.max(0, height - 2 * r);
  const cornerLength = Math.PI * r / 2;
  const perimeter = 2 * (topLength + sideLength) + 4 * cornerLength;
  const sampleRadius = Math.max(0, r - inset + outward);
  let distance = ((arc % perimeter) + perimeter) % perimeter;
  if (distance < topLength) return { x: r + distance, y: inset - outward };
  distance -= topLength;
  if (distance < cornerLength) {
    const theta = -Math.PI / 2 + (cornerLength ? distance / cornerLength : 0) * Math.PI / 2;
    return { x: width - r + sampleRadius * Math.cos(theta), y: r + sampleRadius * Math.sin(theta) };
  }
  distance -= cornerLength;
  if (distance < sideLength) return { x: width - inset + outward, y: r + distance };
  distance -= sideLength;
  if (distance < cornerLength) {
    const theta = (cornerLength ? distance / cornerLength : 0) * Math.PI / 2;
    return { x: width - r + sampleRadius * Math.cos(theta), y: height - r + sampleRadius * Math.sin(theta) };
  }
  distance -= cornerLength;
  if (distance < topLength) return { x: width - r - distance, y: height - inset + outward };
  distance -= topLength;
  if (distance < cornerLength) {
    const theta = Math.PI / 2 + (cornerLength ? distance / cornerLength : 0) * Math.PI / 2;
    return { x: r + sampleRadius * Math.cos(theta), y: height - r + sampleRadius * Math.sin(theta) };
  }
  distance -= cornerLength;
  if (distance < sideLength) return { x: inset - outward, y: height - r - distance };
  distance -= sideLength;
  const theta = Math.PI + (cornerLength ? distance / cornerLength : 0) * Math.PI / 2;
  return { x: r + sampleRadius * Math.cos(theta), y: r + sampleRadius * Math.sin(theta) };
}

function tangentAngleAtArc(arc, width, height, radius, inset, kind) {
  const before = sampleAtArc(arc - 0.1, width, height, radius, inset, 0, kind);
  const after = sampleAtArc(arc + 0.1, width, height, radius, inset, 0, kind);
  return Math.atan2(after.y - before.y, after.x - before.x);
}

function tween(from, to, duration, start, smooth = false) {
  return { from, to, duration, start, smooth };
}

function tweenValue(value, now) {
  const raw = Math.min(1, (now - value.start) / value.duration);
  const t = value.smooth ? raw * raw * (3 - 2 * raw) : raw;
  return { value: value.from + (value.to - value.from) * t, done: raw >= 1 };
}

function injectGlow(host, instance) {
  const prefix = `mfxg_${++glowId}`;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "metal-fx-glow-svg");
  svg.setAttribute("viewBox", `0 0 ${instance.cssWidth} ${instance.cssHeight}`);
  svg.setAttribute("preserveAspectRatio", "none");
  const radius = instance.cornerRadius;
  const ringInset = instance.ringCssPx;
  const innerRadius = Math.max(0, radius - ringInset);
  svg.innerHTML = `
    <defs>
      <filter id="${prefix}_xl" x="-200" y="-200" width="540" height="440" filterUnits="userSpaceOnUse" color-interpolation-filters="sRGB"><feGaussianBlur stdDeviation="8.4"/></filter>
      <filter id="${prefix}_lg" x="-200" y="-200" width="540" height="440" filterUnits="userSpaceOnUse" color-interpolation-filters="sRGB"><feGaussianBlur stdDeviation="4.8"/></filter>
      <filter id="${prefix}_md" x="-200" y="-200" width="540" height="440" filterUnits="userSpaceOnUse" color-interpolation-filters="sRGB"><feGaussianBlur stdDeviation="2.1"/></filter>
      <filter id="${prefix}_sm" x="-200" y="-200" width="540" height="440" filterUnits="userSpaceOnUse" color-interpolation-filters="sRGB"><feGaussianBlur stdDeviation="0.9"/></filter>
      <filter id="${prefix}_eo" x="-200" y="-200" width="540" height="440" filterUnits="userSpaceOnUse" color-interpolation-filters="sRGB"><feGaussianBlur stdDeviation="0.667"/></filter>
      <filter id="${prefix}_ec" x="-200" y="-200" width="540" height="440" filterUnits="userSpaceOnUse" color-interpolation-filters="sRGB"><feGaussianBlur stdDeviation="0.45"/></filter>
      <radialGradient id="${prefix}_fg"><stop offset="0" stop-color="white"/><stop offset=".3" stop-color="white"/><stop offset=".65" stop-color="#404040"/><stop offset="1" stop-color="black"/></radialGradient>
      <mask id="${prefix}_fade" maskUnits="userSpaceOnUse" x="-200" y="-200" width="540" height="440"><rect x="-200" y="-200" width="540" height="440" fill="black"/><circle data-fade r="4.333" fill="url(#${prefix}_fg)"/></mask>
      <mask id="${prefix}_ring" maskUnits="userSpaceOnUse" data-ring-mask x="-200" y="-200" width="540" height="440"><rect x="-200" y="-200" width="540" height="440" fill="#808080"/><rect width="${instance.cssWidth}" height="${instance.cssHeight}" rx="${radius}" ry="${radius}" fill="white"/><rect x="${ringInset}" y="${ringInset}" width="${instance.cssWidth - ringInset * 2}" height="${instance.cssHeight - ringInset * 2}" rx="${innerRadius}" ry="${innerRadius}" fill="black"/></mask>
    </defs>
    <g data-halo mask="url(#${prefix}_ring)" opacity="0"><rect x="-200" y="-200" width="540" height="440" fill="none"/><g data-halo-inner stroke="white" fill="none" stroke-linecap="round">
      <path stroke-width="26.4" opacity=".385" filter="url(#${prefix}_xl)"/><path stroke-width="15.6" opacity=".595" filter="url(#${prefix}_lg)"/><path stroke-width="7.2" opacity=".7" filter="url(#${prefix}_md)"/><path stroke-width="3" opacity=".7" filter="url(#${prefix}_sm)"/>
    </g></g>
    <g data-extra mask="url(#${prefix}_ring)" opacity="0"><rect x="-200" y="-200" width="540" height="440" fill="none"/><g mask="url(#${prefix}_fade)"><g data-extra-inner stroke="white" fill="none" stroke-linecap="round"><path stroke-width="1.333" opacity=".85" filter="url(#${prefix}_eo)"/><path stroke-width=".667" filter="url(#${prefix}_ec)"/></g></g></g>`;
  const halo = svg.querySelector("[data-halo]");
  const haloInner = svg.querySelector("[data-halo-inner]");
  const extra = svg.querySelector("[data-extra]");
  const extraInner = svg.querySelector("[data-extra-inner]");
  const fade = svg.querySelector("[data-fade]");
  const path = (half, segments) => Array.from({ length: segments + 1 }, (_, i) => `${i ? "L" : "M"} ${(-half + 2 * half * i / segments).toFixed(3)} 0`).join(" ");
  const perimeterRatio = shapePerim(instance.cssWidth, instance.cssHeight, instance.cornerRadius, instance.kind) / (200 + 40 * Math.PI);
  for (const element of haloInner.querySelectorAll("path")) element.setAttribute("d", path(7.8 * perimeterRatio, 16));
  for (const element of extraInner.querySelectorAll("path")) element.setAttribute("d", path(3.0465 * perimeterRatio, 8));
  for (const element of [haloInner, extraInner]) {
    element.style.transformOrigin = "0 0";
    element.style.willChange = "transform";
    element.style.transition = "transform 100ms linear";
  }
  for (const element of [halo, extra]) {
    element.style.willChange = "opacity";
    element.style.transition = "opacity 100ms linear";
  }
  host.replaceChildren(svg);
  return {
    svg, halo, haloInner, extra, extraInner, fade,
    currentIdx: 0, appearedAt: 0, opacity: 0, relocation: null, nextIdx: -1,
    wander: 0, wanderTarget: 0, wanderFrames: 0,
    tintFrom: { r: 255, g: 255, b: 255 }, tintTarget: { r: 255, g: 255, b: 255 }, tint: null,
  };
}

function updateGlow(instance, now) {
  const glow = instance.glow;
  if (!glow) return;
  const { cssWidth: width, cssHeight: height, cornerRadius: radius, kind } = instance;
  const inset = 1.5;
  const perimeter = shapePerim(width, height, radius, kind);
  let maxLum = -1, maxIdx = glow.currentIdx, currentLum = 0;
  for (let i = 0; i < PERIM_SAMPLES; i++) {
    const point = sampleAtArc(i / PERIM_SAMPLES * perimeter, width, height, radius, inset, 0, kind);
    const lum = sampleShaderLumAt(instance, point.x, point.y, 2);
    if (lum > maxLum) { maxLum = lum; maxIdx = i; }
    if (i === glow.currentIdx) currentLum = lum;
  }
  const smoothstep = (a, b, value) => {
    const t = Math.max(0, Math.min(1, (value - a) / (b - a)));
    return t * t * (3 - 2 * t);
  };
  const targetOpacity = 0.34 + (0.85 - 0.34) * smoothstep(0.08, 0.32, currentLum);
  const rivalDominates = now - glow.appearedAt >= MIN_DWELL_MS && maxLum - currentLum > 0.05;
  if (!glow.relocation) {
    if (glow.appearedAt === 0) {
      glow.currentIdx = maxIdx;
      glow.appearedAt = now;
      glow.relocation = tween(0, targetOpacity, 1500, now, true);
    } else if (rivalDominates) {
      glow.nextIdx = maxIdx;
      glow.relocation = tween(glow.opacity, 0, 1500, now, true);
    } else {
      glow.opacity += (targetOpacity - glow.opacity) * 0.00875;
    }
  } else {
    const state = tweenValue(glow.relocation, now);
    glow.opacity = state.value;
    if (state.done) {
      if (glow.relocation.to === 0) {
        glow.currentIdx = glow.nextIdx;
        glow.appearedAt = now;
        glow.wander = 0;
        const point = sampleAtArc(glow.currentIdx / PERIM_SAMPLES * perimeter, width, height, radius, inset, 0, kind);
        const lum = sampleShaderLumAt(instance, point.x, point.y, 2);
        glow.relocation = tween(0, 0.34 + 0.51 * smoothstep(0.08, 0.32, lum), 1500, now, true);
      } else {
        glow.relocation = null;
      }
    }
  }
  const perimeterRatio = perimeter / (200 + 40 * Math.PI);
  if (++glow.wanderFrames >= 120) {
    glow.wanderTarget = (Math.random() * 2 - 1) * 15 * perimeterRatio;
    glow.wanderFrames = 0;
  }
  glow.wander += (glow.wanderTarget - glow.wander) * 0.0075;
  const blobArc = glow.currentIdx / PERIM_SAMPLES * perimeter + glow.wander;
  const point = sampleAtArc(blobArc, width, height, radius, inset, 0, kind);
  const tangent = tangentAngleAtArc(blobArc, width, height, radius, inset, kind);
  const transform = `translate(${point.x.toFixed(3)}px,${point.y.toFixed(3)}px) rotate(${tangent.toFixed(4)}rad)`;
  glow.haloInner.style.transform = transform;
  const extraPoint = sampleAtArc(blobArc, width, height, radius, inset, perimeterRatio, kind);
  glow.extraInner.style.transform = `translate(${extraPoint.x.toFixed(3)}px,${extraPoint.y.toFixed(3)}px) rotate(${tangent.toFixed(4)}rad)`;
  glow.fade.style.transform = `translate(${extraPoint.x.toFixed(3)}px,${extraPoint.y.toFixed(3)}px)`;
  const sampled = sampleRegion(instance, point.x, point.y, 2, true);
  if (!glow.tint) {
    glow.tintFrom = { ...sampled };
    glow.tintTarget = { ...sampled };
    glow.tint = tween(0, 1, 400, now);
  }
  const tintState = tweenValue(glow.tint, now);
  if (tintState.done) {
    glow.tintFrom = {
      r: glow.tintFrom.r + (glow.tintTarget.r - glow.tintFrom.r) * tintState.value,
      g: glow.tintFrom.g + (glow.tintTarget.g - glow.tintFrom.g) * tintState.value,
      b: glow.tintFrom.b + (glow.tintTarget.b - glow.tintFrom.b) * tintState.value,
    };
    glow.tintTarget = { ...sampled };
    glow.tint = tween(0, 1, 400, now);
  }
  const ft = tweenValue(glow.tint, now).value;
  const rgb = ["r", "g", "b"].map((key) => Math.round(glow.tintFrom[key] + (glow.tintTarget[key] - glow.tintFrom[key]) * ft));
  glow.haloInner.style.stroke = `rgb(${rgb.join(",")})`;
  const hsv = rgbToHsv(...rgb);
  glow.extraInner.style.stroke = `rgb(${hsvToRgb(hsv[0], Math.min(1, hsv[1] * 2.625), Math.max(0.31, hsv[2] * 1.008)).join(",")})`;
  glow.halo.style.opacity = (Math.max(0, Math.min(1, glow.opacity)) * 0.8).toFixed(3);
  glow.extra.style.opacity = Math.min(1, glow.opacity * 3.51).toFixed(3);
}

function tick(now) {
  if (!shared || shared.contextLost) {
    if (shared) shared.rafId = 0;
    return;
  }
  const active = [...shared.instances].some((instance) => instance.visible && (!instance.paused || !instance.everCopied));
  if (!active) {
    shared.rafId = 0;
    return;
  }
  shared.rafId = requestAnimationFrame(tick);
  if (now - lastFrameMs < FRAME_INTERVAL_MS) return;
  lastFrameMs = now;
  renderSharedFrame(now);
  ensureGlowPixels(now);
  if (shared.useOffscreen) {
    shared.frameBitmap?.close();
    shared.frameBitmap = shared.glCanvas.transferToImageBitmap();
  }
  for (const instance of shared.instances) {
    if (!instance.visible || (instance.paused && instance.everCopied)) continue;
    copyShader(instance);
    instance.everCopied = true;
    if (!instance.paused) updateGlow(instance, now);
  }
}

function startLoop() {
  if (!shared || shared.rafId || shared.contextLost || document.hidden) return;
  shared.rafId = requestAnimationFrame(tick);
}

function stopLoop() {
  if (!shared) return;
  if (shared.rafId) cancelAnimationFrame(shared.rafId);
  shared.rafId = 0;
}

export function mountMetalFx({
  root,
  canvas,
  glowHost,
  preset = "chromatic",
  theme = "light",
  variant = "circle",
  paused = false,
  borderRadius,
  ringCssPx,
  shaderScale,
}) {
  if (!(root instanceof HTMLElement) || !(canvas instanceof HTMLCanvasElement) || !(glowHost instanceof HTMLElement)) {
    throw new TypeError("metal-fx: root, canvas, and glowHost must be DOM elements");
  }
  if (preset !== "chromatic" || theme !== "light" || !["button", "circle"].includes(variant)) {
    throw new TypeError("metal-fx: this DocPin port supports chromatic/light with button or circle variants");
  }
  const parsedRadius = borderRadius ?? parseFloat(getComputedStyle(root).borderTopLeftRadius);
  if (!Number.isFinite(parsedRadius) || parsedRadius < 0) throw new TypeError("metal-fx: borderRadius must be a non-negative number");
  const renderer = ensureShared();
  const ctx = canvas.getContext("2d", { alpha: true });
  if (!ctx) throw new Error("metal-fx: canvas 2D context unavailable");
  const instance = {
    root, canvas, glowHost, ctx, paused: Boolean(paused), visible: true,
    kind: variant === "circle" ? "circle" : "pill",
    borderRadius: parsedRadius,
    ringCssPx: ringCssPx ?? (variant === "circle" ? 2 : 1),
    shaderScale: shaderScale ?? (variant === "circle" ? 1.3 : 1.6),
    everCopied: false, destroyed: false, glow: null, bendAmplitude: 0, bendAngle: 0,
    rebuildGlow() { this.glow = injectGlow(this.glowHost, this); },
  };
  resizeInstance(instance);
  renderer.instances.add(instance);
  const resizeObserver = new ResizeObserver(() => {
    if (instance.destroyed) return;
    resizeInstance(instance);
    startLoop();
  });
  resizeObserver.observe(root);
  const intersectionObserver = typeof IntersectionObserver === "undefined" ? null : new IntersectionObserver(
    (entries) => {
      for (const entry of entries) instance.visible = entry.isIntersecting;
      if (instance.visible) startLoop();
    },
    { rootMargin: "64px" },
  );
  intersectionObserver?.observe(root);
  startLoop();
  return {
    setBend(x, y) {
      if (instance.destroyed || instance.kind !== "circle" || !Number.isFinite(x) || !Number.isFinite(y)) return;
      const amplitude = Math.min(Math.hypot(x, y), instance.cornerRadius * 0.25);
      const angle = amplitude ? Math.atan2(y, x) : 0;
      if (amplitude === instance.bendAmplitude && angle === instance.bendAngle) return;
      instance.bendAmplitude = amplitude;
      instance.bendAngle = angle;
      if (instance.everCopied && !renderer.contextLost) copyShader(instance);
      else startLoop();
    },
    setPaused(nextPaused) {
      if (instance.destroyed || instance.paused === Boolean(nextPaused)) return;
      instance.paused = Boolean(nextPaused);
      if (!instance.paused) startLoop();
    },
    destroy() {
      if (instance.destroyed) return;
      instance.destroyed = true;
      resizeObserver.disconnect();
      intersectionObserver?.disconnect();
      instance.glowHost.replaceChildren();
      renderer.instances.delete(instance);
      if (renderer.instances.size === 0) teardownShared();
    },
  };
}
