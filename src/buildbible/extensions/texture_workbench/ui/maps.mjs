// The other maps of a flat material counted from its colour, for the live view: the same formulas, order and constants as
// ../maps.py, which makes the files (tests/test_texture_material.py runs both on one picture). Every step wraps around the borders.
export const DEFAULTS = { dark_is_high: false, detail: 50, relief: 100, shading: 60, roughness: 65, spread: 35, metal: 0, glow: 80 };
const DEPTH = 0.02, LIGHT_SPOT = 0.08, GRAIN = 0.004;
const clamp = (v, a = 0, b = 1) => (v < a ? a : v > b ? b : v);
const radius = (side, part) => Math.max(1, Math.floor(side * part + 0.5));
const smooth = t => t * t * (3 - 2 * t);

/** Three passes of a running mean over 2r+1 pixels along each side, going around the borders. */
export function soft(a, w, h, r) {
  let out = Float64Array.from(a);
  if (r < 1) return out;
  for (const [n, lines, step, next] of [[w, h, 1, w], [h, w, w, 1]]) {
    const k = Math.min(r, (n - 1) >> 1);
    if (k < 1) continue;
    for (let pass = 0; pass < 3; pass += 1) {
      const to = new Float64Array(out.length), wide = 2 * k + 1;
      for (let l = 0; l < lines; l += 1) {
        const at = l * next;
        let sum = 0;
        for (let i = -k; i <= k; i += 1) sum += out[at + ((i + n) % n) * step];
        for (let i = 0; i < n; i += 1) {
          to[at + i * step] = sum / wide;
          sum += out[at + ((i + k + 1) % n) * step] - out[at + ((i - k + n) % n) * step];
        }
      }
      out = to;
    }
  }
  return out;
}
function level(a, percent) { const s = Float64Array.from(a).sort(); return s[Math.min(s.length - 1, Math.floor(s.length * percent / 100))]; }

function brightness(rgba, n) { const out = new Float64Array(n); for (let i = 0, p = 0; i < n; i += 1, p += 4) out[i] = (0.2126 * rgba[p] + 0.7152 * rgba[p + 1] + 0.0722 * rgba[p + 2]) / 255; return out; }

/** Few light places on a darker ground are the mortar between bricks: the joints are lower, so the dark is high. */
export function darkIsHigh(rgba, w, h) {
  const n = w * h, side = Math.min(w, h), light = brightness(rgba, n), wide = soft(light, w, h, radius(side, LIGHT_SPOT));
  for (let i = 0; i < n; i += 1) light[i] -= wide[i];
  const even = soft(light, w, h, radius(side, GRAIN)), middle = even.reduce((a, b) => a + b, 0) / n;
  let two = 0, three = 0;
  for (const v of even) { const d = v - middle; two += d * d; three += d * d * d; }
  const spread = Math.sqrt(two / n);
  return spread > 0.022 && three / n / spread ** 3 > 0.6;
}

/** 0 — the bottom of the hollows, 1 — the tops. */
export function heightOf(rgba, w, h, s) {
  const n = w * h, side = Math.min(w, h), light = brightness(rgba, n), wide = soft(light, w, h, radius(side, LIGHT_SPOT));
  for (let i = 0; i < n; i += 1) light[i] -= wide[i];
  const shape = soft(light, w, h, radius(side, GRAIN)), sign = s.dark_is_high ? -1 : 1, out = new Float64Array(n);
  for (let i = 0; i < n; i += 1) out[i] = sign * (shape[i] + (light[i] - shape[i]) * (s.detail / 100));
  const low = level(out, 1), high = level(out, 99);
  if (high - low < 1e-4) return out.fill(0.5);
  for (let i = 0; i < n; i += 1) out[i] = clamp((out[i] - low) / (high - low));
  return out;
}

const plane = (n, of) => { const out = new Uint8ClampedArray(n * 4); for (let i = 0, p = 0; i < n; i += 1, p += 4) { const v = of(i); out[p] = out[p + 1] = out[p + 2] = Math.floor(v * 255 + 0.5); out[p + 3] = 255; } return out; };

export function normalOf(H, w, h, s) {
  const k = 0.5 * DEPTH * Math.min(w, h) * (s.relief / 100), out = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y += 1) {
    const up = ((y - 1 + h) % h) * w, down = ((y + 1) % h) * w, row = y * w;
    for (let x = 0; x < w; x += 1) {
      const gx = (H[row + (x + 1) % w] - H[row + (x - 1 + w) % w]) * k, gy = (H[down + x] - H[up + x]) * k, z = 1 / Math.sqrt(gx * gx + gy * gy + 1), p = (row + x) * 4;
      out[p] = Math.floor(-gx * z * 127.5 + 128); out[p + 1] = Math.floor(gy * z * 127.5 + 128); out[p + 2] = Math.floor(z * 127.5 + 128); out[p + 3] = 255;
    }
  }
  return out;
}
export function shadingOf(H, w, h, s) {
  const n = w * h, side = Math.min(w, h), near = soft(H, w, h, radius(side, 0.006)), far = soft(H, w, h, radius(side, 0.02)), deep = new Float64Array(n);
  for (let i = 0; i < n; i += 1) deep[i] = 0.6 * Math.max(near[i] - H[i], 0) + 0.4 * Math.max(far[i] - H[i], 0);
  const most = level(deep, 99.5);
  return plane(n, i => (most < 1e-6 ? 1 : clamp(1 - s.shading / 100 * Math.min(deep[i] / most, 1))));
}
export const roughnessOf = (H, w, h, s) => plane(w * h, i => clamp(s.roughness / 100 + s.spread / 100 * (0.5 - H[i]), 0.02));
export function glowOf(rgba, w, h, s) {
  const n = w * h, light = brightness(rgba, n), out = new Uint8ClampedArray(n * 4);
  for (let i = 0, p = 0; i < n; i += 1, p += 4) { const t = smooth(clamp((light[i] - s.glow / 100) / 0.1)); for (let c = 0; c < 3; c += 1) out[p + c] = Math.floor(rgba[p + c] * t + 0.5); out[p + 3] = 255; }
  return out;
}

/** A DirectX relief as OpenGL and back. */
export function flipped(rgba) { const out = Uint8ClampedArray.from(rgba); for (let p = 1; p < out.length; p += 4) out[p] = 255 - out[p]; return out; }

/** The maps of a picture as RGBA bytes. ``given``: maps a person has brought, RGBA of the same size; they are taken as they are. */
export function make(rgba, w, h, s, given = {}, glow = false) {
  const n = w * h, out = { ...given };
  let H;
  if (given.height) { H = new Float64Array(n); for (let i = 0; i < n; i += 1) H[i] = given.height[i * 4] / 255; } else { H = heightOf(rgba, w, h, s); out.height = plane(n, i => H[i]); }
  out.normal ||= normalOf(H, w, h, s);
  out.ao ||= shadingOf(H, w, h, s);
  out.roughness ||= roughnessOf(H, w, h, s);
  out.metallic ||= plane(n, () => s.metal / 100);
  if (glow) out.emissive ||= glowOf(rgba, w, h, s);
  return out;
}
