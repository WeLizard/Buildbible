// Smoke and fire that have a body: inside the square of a particle the video card walks through a cloud in depth and lights it.
// The cloud is cut out of one small block of noise, counted once and read by all.
export const VOLUME = new Set(['smoke', 'blast']);

const SIZE = 64;
let block = null;

const roll = seed => () => { seed = (seed + 0x6d2b79f5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
/** Puffs: round domes that meet in sharp crevices. The block may be laid side by side with itself without a seam. */
function puffs(n, seed) {
  const next = roll(seed), at = Float32Array.from({ length: n ** 3 * 3 }, next), out = new Float32Array(SIZE ** 3), k = n / SIZE;
  for (let z = 0, i = 0; z < SIZE; z += 1) for (let y = 0; y < SIZE; y += 1) for (let x = 0; x < SIZE; x += 1, i += 1) {
    const px = x * k, py = y * k, pz = z * k, cx = Math.floor(px), cy = Math.floor(py), cz = Math.floor(pz);
    let least = 9;
    for (let c = -1; c < 2; c += 1) for (let b = -1; b < 2; b += 1) for (let a = -1; a < 2; a += 1) {
      const j = (((cz + c + n) % n) * n + ((cy + b + n) % n)) * n * 3 + ((cx + a + n) % n) * 3, dx = cx + a + at[j] - px, dy = cy + b + at[j + 1] - py, dz = cz + c + at[j + 2] - pz, d = dx * dx + dy * dy + dz * dz;
      if (d < least) least = d;
    }
    out[i] = Math.max(0, (Math.sqrt(Math.max(0, 1 - least * 1.05)) - 0.3) / 0.7);
  }
  return out;
}
/** An even unrest without edges. */
function unrest(n, seed) {
  const next = roll(seed), at = Float32Array.from({ length: n ** 3 }, next), out = new Float32Array(SIZE ** 3), k = n / SIZE, ease = t => t * t * t * (t * (t * 6 - 15) + 10);
  const spot = (x, y, z) => at[((z % n) * n + (y % n)) * n + (x % n)];
  for (let z = 0, i = 0; z < SIZE; z += 1) { const pz = z * k, c = Math.floor(pz), w = ease(pz - c);
    for (let y = 0; y < SIZE; y += 1) { const py = y * k, b = Math.floor(py), v = ease(py - b);
      for (let x = 0; x < SIZE; x += 1, i += 1) { const px = x * k, a = Math.floor(px), u = ease(px - a);
        const l = (p, q, t) => p + (q - p) * t;
        out[i] = l(l(l(spot(a, b, c), spot(a + 1, b, c), u), l(spot(a, b + 1, c), spot(a + 1, b + 1, c), u), v), l(l(spot(a, b, c + 1), spot(a + 1, b, c + 1), u), l(spot(a, b + 1, c + 1), spot(a + 1, b + 1, c + 1), u), v), w); } } }
  return out;
}
/** The block: big puffs, small puffs, slow unrest, fine unrest. */
export function blockOf(THREE) {
  if (block) return block;
  const big = puffs(4, 11), mid = puffs(8, 23), small = puffs(16, 37), slow = [unrest(4, 41), unrest(8, 43), unrest(16, 47)], fine = [unrest(16, 53), unrest(32, 59)];
  const data = new Uint16Array(SIZE ** 3 * 4), half = THREE.DataUtils.toHalfFloat;
  for (let i = 0; i < SIZE ** 3; i += 1) {
    data[i * 4] = half(big[i]); data[i * 4 + 1] = half(mid[i] * 0.65 + small[i] * 0.35);
    data[i * 4 + 2] = half(slow[0][i] * 0.57 + slow[1][i] * 0.29 + slow[2][i] * 0.14); data[i * 4 + 3] = half(fine[0][i] * 0.65 + fine[1][i] * 0.35);
  }
  block = new THREE.Data3DTexture(data, SIZE, SIZE, SIZE);
  Object.assign(block, { format: THREE.RGBAFormat, type: THREE.HalfFloatType, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, wrapS: THREE.RepeatWrapping, wrapT: THREE.RepeatWrapping, wrapR: THREE.RepeatWrapping, unpackAlignment: 1 });
  block.needsUpdate = true;
  return block;
}

export const VOLUME_HEAD = /* glsl */`
uniform highp sampler3D block;
const vec3 LAMP = vec3(-0.5, 0.72, 0.48);
vec3 own3(float n) { return fract(vec3(n * 7.31, n * 3.77, n * 5.13) * 3.0); }
/** A heap of puffs: how far the point is from it; bump — how high on a puff, 0 in the crevices between them. */
float heap(vec3 p, vec4 life, out float bump) {
  vec3 q = p * 0.44 + own3(life.x) + vec3(0.0, -0.1, 0.05) * life.y;
  q += (textureLod(block, q * 0.5 + 0.3, 0.0).zzz - 0.5) * vec3(0.16, 0.1, 0.13);
  vec4 n = textureLod(block, q, 0.0), m = textureLod(block, q * 2.1 + 0.37, 0.0);
  bump = n.x * 0.62 + m.x * 0.3 * (0.4 + 0.6 * n.x) + m.y * 0.08;
  float gone = life.z * (0.55 + 1.5 * (1.0 - m.z) * (1.0 - bump * 0.5));
  return length(p) - 0.36 - 0.56 * bump + gone;
}
`;
/** Each gives its colour, its opacity and how hot the point is (``deep``); ``lit`` — the heat lies over a body that has light of its own. */
export const VOLUME_PAINT = {
  blast: `vec2 s = at; float r2 = dot(s, s); a = 0.0; eaten = true; lit = true; deep = 0.0;
    if (r2 < 1.0) {
      float z = sqrt(1.0 - r2), t = 0.0, b = 0.0, d = 1.0, least = 1.0, near = 0.0, far = z * 2.0;
      for (int i = 0; i < 44; i++) { d = heap(vec3(s, z - t), life, b); if (d < least) { least = d; near = t; } if (d < 0.006 || t > far) break; t += max(0.012, d * 0.6); }
      float w = px_ * 1.6 + soft * 0.1; bool hit = d < 0.012; a = hit ? 1.0 : smoothstep(w, 0.0, least);
      if (a > 0.0) {
        vec3 p = vec3(s, z - (hit ? t : near)); heap(p, life, b); float e = 0.05, k; vec3 n = normalize(vec3(heap(p + vec3(e, 0.0, 0.0), life, k) - heap(p - vec3(e, 0.0, 0.0), life, k), heap(p + vec3(0.0, e, 0.0), life, k) - heap(p - vec3(0.0, e, 0.0), life, k), heap(p + vec3(0.0, 0.0, e), life, k) - heap(p - vec3(0.0, 0.0, e), life, k)) + 1e-5);
        float sun = smoothstep(-0.5, 0.95, dot(n, LAMP)), cave = smoothstep(0.42, 0.86, b), shadow = 0.0; for (int i = 1; i < 5; i++) { float h; shadow += step(heap(p + LAMP * 0.11 * float(i) + n * 0.03, life, h), 0.0) * 0.25; }
        float face = clamp(n.z, 0.0, 1.0), mid = 1.0 - smoothstep(0.1, 1.0, length(p.xy)), grow_ = smoothstep(0.05, 0.55, life.y);
        body = tint.rgb * (0.2 + 1.15 * sun * (1.0 - shadow * 0.65)) * (0.3 + 0.7 * cave);
        float soot = textureLod(block, p * 0.55 + own3(life.x + 0.3), 0.0).z, fine_ = textureLod(block, p * 1.1 + own3(life.x + 0.7), 0.0).w;
        deep = max(0.0, mix((0.1 + 0.9 * cave) * (0.34 + 0.62 * mid) * (0.45 + 0.55 * face), (0.66 - 0.5 * smoothstep(0.4, 1.0, b)) * smoothstep(0.3, 0.95, face) * (0.35 + 0.8 * mid), grow_) + (soot - 0.5) * 0.75 * (0.4 + grow_) + (fine_ - 0.5) * 0.12);   // below nothing it would be taken for «not known» and burn white
      }
    }`,
  smoke: `vec2 s = at; float r2 = dot(s, s); a = 0.0; eaten = true; lit = true; deep = 0.0; vec3 sum = vec3(0.0); float through = 1.0, heat_ = 0.0;
    if (r2 < 1.0) {
      float z = sqrt(1.0 - r2), len = z * 2.0 / 18.0, shake = chance(gl_FragCoord.xy * 0.37 + life.y); vec3 o = own3(life.x);
      for (int i = 0; i < 18; i++) {
        vec3 p = vec3(s, z - (float(i) + shake) * len), q = p * 0.3 + o + vec3(0.0, -0.22, 0.1) * life.y; q += (textureLod(block, q * 0.6, 0.0).zwz - 0.5) * vec3(0.22, 0.1, 0.2);
        vec4 n = textureLod(block, q, 0.0), m = textureLod(block, q * 2.3 + 0.21, 0.0); float shape_ = 1.0 - smoothstep(0.25, 1.0, length(p)), d = shape_ * 1.05 + (n.z - 0.5) * 1.5 + (n.x - 0.45) * 0.55 + (m.y - 0.5) * 0.35 - 0.52 - life.z * 1.35;
        d = clamp(d * mix(3.2, 1.2, soft), 0.0, 1.0) * smoothstep(1.0, 0.8, length(p)); if (d < 0.004) continue;
        vec3 l = q + LAMP * 0.07; float there = (textureLod(block, l, 0.0).z - 0.5) * 1.5 + (textureLod(block, l, 0.0).x - 0.45) * 0.55 + (1.0 - smoothstep(0.25, 1.0, length(p + LAMP * 0.28))) * 1.05 - 0.52 - life.z * 1.35, sun = exp(-max(0.0, there) * 2.6);
        float take = 1.0 - exp(-d * len * 7.0); sum += through * take * (0.22 + 1.0 * sun) * vec3(1.0); heat_ += through * take * clamp(d * 1.3, 0.0, 1.0) * (0.4 + 0.9 * n.z); through *= 1.0 - take; if (through < 0.02) break;
      }
      a = 1.0 - through; float k = max(a, 0.001); body = tint.rgb * sum / k; deep = heat_ / k * smoothstep(0.0, 0.7, a);
    }`,
};
