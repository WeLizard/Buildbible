// Where every particle, trail and stain is at a moment of time: counted from the number of chance and the time alone, never from the
// frame before. So any second can be opened at once, a replay is the same, and an engine that counts the same formulas shows the same.
import { applyFlow } from './flow.mjs';
import { clamp } from './effect.mjs';

const RAD = Math.PI / 180, mix = (a, b, t) => a + (b - a) * t;

/** Chance from 0 to 1 for a particle: ``channel`` — which of its properties; one never moves another. */
export function chance(seed, index, channel) {
  let x = ((seed >>> 0) + Math.imul(index + 1, 747796405) + Math.imul(channel + 1, 2891336453)) >>> 0;
  x = Math.imul(x ^ (x >>> 16), 2246822519) >>> 0;
  x = Math.imul(x ^ (x >>> 13), 3266489917) >>> 0;
  return ((x ^ (x >>> 16)) >>> 0) / 4294967296;
}

/** A direction turned by the tilt of the layer (degrees): about Z, then Y, then X. */
export function tilted(v, tiltX, tiltY, turn = 0) {
  const a = turn * RAD, b = tiltY * RAD, c = tiltX * RAD;
  const x = Math.cos(a) * v.x - Math.sin(a) * v.y, y = Math.sin(a) * v.x + Math.cos(a) * v.y;
  const xx = Math.cos(b) * x + Math.sin(b) * v.z, zz = -Math.sin(b) * x + Math.cos(b) * v.z;
  return { x: xx, y: Math.cos(c) * y - Math.sin(c) * zz, z: Math.sin(c) * y + Math.cos(c) * zz };
}

export function particleAt(l, index, t) {
  const r = channel => chance(l.seed, index, channel);
  const birth = l.start + index / Math.max(1, l.particleCount - 1) * l.emissionDuration, age = t - birth, life = l.particleLife * mix(0.8, 1.2, r(0));
  if (age < 0 || age >= life || t > l.end) return { alive: false };
  const cos = mix(1, Math.cos(l.particleSpread * RAD), r(1)), sin = Math.sqrt(Math.max(0, 1 - cos * cos)), phi = r(2) * Math.PI * 2;
  const v = tilted({ x: sin * Math.cos(phi), y: cos, z: sin * Math.sin(phi) }, l.tiltX, l.tiltY, l.rotationStart);
  const speed = l.particleSpeed * mix(0.65, 1.15, r(3)) * l.strength, d = l.drag;
  const way = d < 0.0001 ? age : (1 - Math.exp(-d * age)) / d, fall = d < 0.0001 ? -0.5 * l.gravity * age * age : -l.gravity * (age - way) / d;
  const phase = clamp((birth - l.start) / Math.max(0.001, l.end - l.start), 0, 1), angle = r(4) * Math.PI * 2, aside = Math.sqrt(r(5)) * l.emitterRadius;
  const source = l.renderMode === 'mesh3d' && l.trailPath && l.trailPath !== 'arc'
    ? pathPoint(l, clamp((birth - l.start) / Math.max(0.001, l.emissionDuration), 0, 1))
    : { x: mix(l.xStart, l.xEnd, phase), y: mix(l.yStart, l.yEnd, phase), z: 0 };
  const p = age / life, fade = clamp((1 - p) / 0.3, 0, 1);
  const originX = source.x + Math.cos(angle) * aside, originZ = source.z + Math.sin(angle) * aside;
  const particle = {
    alive: true, age, life,
    x: originX + v.x * speed * way,
    y: source.y + v.y * speed * way + fall,
    z: originZ + v.z * speed * way,
    size: mix(l.particleSize, l.sizeEnd, p) * mix(0.75, 1.25, r(6)), alpha: fade * fade * (3 - 2 * fade),
    spin: r(7) * 360 + age * l.spin, spinY: r(8) * 360 + age * l.spin * 0.73,
  };
  if (l.flow) applyFlow(l.flow, particle, r(9), v, speed, d, l.gravity, originX, source.y, originZ, index);
  return particle;
}

/** The head of a trail: along the way from the first point to the last, bent by ``trailCurve``. */
export function trailPoint(l, t) {
  const p = clamp((t - l.start) / Math.max(0.001, l.end - l.start - l.trailLength), 0, 1);
  return pathPoint(l, p);
}

export function pathPoint(l, p) {
  const dx = l.xEnd - l.xStart, dy = l.yEnd - l.yStart, bend = l.trailCurve, q = 1 - p;
  let x = dx * p, y = dy * p, z = 0;
  if (l.trailPath === 'sweep') {
    // Cubic bow with a returning tip. Keep both handles at their authored positions.
    z = Math.sin(2 * Math.PI * p) * bend * 0.32;
    x += 3 * q * p * bend;
    y += q * p * (2 * p - 1) * bend * 0.6;
  } else if (l.trailPath === 'spiral') {
    const angle = 4 * Math.PI * p;
    z = bend * Math.sin(Math.PI * p);
    x += bend * q * (Math.cos(angle) - 1);
    y += bend * q * Math.sin(angle);
  } else if (l.trailPath === 'lightning') {
    // Fixed knots along the segment prevent jitter while scrubbing or exporting.
    const step = p * 16, i = Math.floor(step);
    const knot = n => n <= 0 || n >= 16 ? 0 : chance(l.seed, n, 11) * 2 - 1;
    const shift = bend * mix(knot(i), knot(i + 1), step - i) / (Math.hypot(dx, dy) || 1);
    z = bend * Math.sin(5 * Math.PI * p);
    x -= dy * shift;
    y += dx * shift;
  } else y += Math.sin(Math.PI * p) * bend;
  const v = tilted({ x, y, z }, l.tiltX, l.tiltY);
  return { x: l.xStart + v.x, y: l.yStart + v.y, z: v.z };
}
export const trailWindow = (l, t) => [Math.max(l.start, t - l.trailLength), Math.min(t, Math.max(l.start + 0.001, l.end - l.trailLength))];

export const stainRadius = (l, t) => l.surfaceRadius * (1 - (1 - clamp((t - l.start) / l.surfaceGrowth, 0, 1)) ** 3);
/** A point of the uneven edge of a stain: waves that close on themselves, so there is no notch where the line began. */
export function stainEdge(l, index, points = 48) {
  const a = index / points * Math.PI * 2, phase = chance(l.seed, 0, 20) * Math.PI * 2;
  const radius = 0.5 * (1 + l.surfaceRoughness * (0.25 * Math.sin(3 * a + phase) + 0.15 * Math.cos(5 * a - phase)));
  return { x: Math.cos(a) * radius, y: Math.sin(a) * radius, z: 0 };
}

/** One of several pictures that go round a point; the circle lies as it is tilted. */
export function orbitPoint(index, count, radius, degrees, tiltX, tiltY) {
  const a = (degrees + 360 * index / count) * Math.PI / 180, b = tiltY * Math.PI / 180, c = tiltX * Math.PI / 180, x = radius * Math.cos(a), y = radius * Math.sin(a), z = -Math.sin(b) * x;
  return { x: Math.cos(b) * x, y: Math.cos(c) * y - Math.sin(c) * z, z: Math.sin(c) * y + Math.cos(c) * z };
}
