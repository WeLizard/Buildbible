// Where every particle, trail and stain is at a moment of time: counted from the number of chance and the time alone, never from the
// frame before. So any second can be opened at once, a replay is the same, and an engine that counts the same formulas shows the same.
import { compileFlow, control, dressed, firstHit, moved } from './flow.mjs';
import { clamp } from './effect.mjs';
import { FORMAT } from './format.mjs';
import { brought, keyed, poseAt, putKey, spanOf, staysBehind, swayOf, swung, valueAt } from './keys.mjs';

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

const GOLDEN = Math.PI * (3 - Math.sqrt(5));
/** Where on a shape the particle ``i`` of ``n`` is born and which way is outward and around there; the shape lies as the layer is tilted. */
function onShape(l, p, i, n, r) {
  const even = (chance_, by) => chance_ + (by - chance_) * p.even, u = even(r(10), (i + 0.5) / n), w = even(r(11), (i * 0.618034) % 1);
  let at, out, around;
  if (p.form === 'line') { at = { x: (u - 0.5) * 2 * p.size, y: 0, z: 0 }; out = { x: 0, y: 1, z: 0 }; around = { x: 1, y: 0, z: 0 }; }
  else if (p.form === 'box') { at = { x: (u - 0.5) * 2 * p.size, y: (w - 0.5) * 2 * p.size, z: (r(12) - 0.5) * 2 * p.size }; out = { x: 0, y: 1, z: 0 }; around = { x: 1, y: 0, z: 0 }; }
  else if (p.form === 'ring' || p.form === 'disc') {
    const a = (p.form === 'disc' && p.even > 0.5 ? i * GOLDEN : u * Math.PI * 2), far = p.form === 'ring' ? p.size : p.size * Math.sqrt(p.even > 0.5 ? u : w);
    out = { x: Math.cos(a), y: Math.sin(a), z: 0 }; around = { x: -out.y, y: out.x, z: 0 }; at = { x: out.x * far, y: out.y * far, z: 0 };
  } else if (p.form === 'gauss') {   // dense in the middle and ever rarer outwards: three normal chances by Box and Muller
    const far = (one, two) => Math.sqrt(-2 * Math.log(1 - r(one) * 0.9999)) * Math.cos(2 * Math.PI * r(two)) * p.size * 0.5;
    at = { x: far(10, 11), y: far(12, 15), z: far(16, 17) }; const long = Math.hypot(at.x, at.y, at.z) || 1; out = { x: at.x / long, y: at.y / long, z: at.z / long }; around = { x: -out.z, y: 0, z: out.x };
  } else if (p.form === 'sunflower') {   // the golden angle: every next seed stands 137.5° further and a little farther out, so the disc is filled evenly and arms are seen
    const a = i * GOLDEN, far = p.size * Math.sqrt((i + 0.5) / n) * (1 + (r(10) - 0.5) * 0.3 * (1 - p.even));
    out = { x: Math.cos(a), y: Math.sin(a), z: 0 }; around = { x: -out.y, y: out.x, z: 0 }; at = { x: out.x * far, y: out.y * far, z: 0 };
  } else if (p.form === 'knot') {   // a line that is tied with itself: three times round one way, two the other
    const a = u * 2 * Math.PI, point = b => { const k = 0.64 + 0.28 * Math.cos(3 * b); return [Math.cos(2 * b) * k, Math.sin(2 * b) * k, 0.28 * Math.sin(3 * b)]; }, one = point(a), two = point(a + 0.01), long = Math.hypot(...two.map((v, j) => v - one[j]));
    at = { x: one[0] * p.size, y: one[1] * p.size, z: one[2] * p.size }; around = { x: (two[0] - one[0]) / long, y: (two[1] - one[1]) / long, z: (two[2] - one[2]) / long }; const far = Math.hypot(one[0], one[1]); out = { x: one[0] / far, y: one[1] / far, z: 0 };
  } else if (p.form === 'heart') {
    const a = u * 2 * Math.PI, far = (p.even > 0.5 ? 1 : Math.sqrt(w) * 0.25 + 0.75) * p.size / 17; at = { x: 16 * Math.sin(a) ** 3 * far, y: (13 * Math.cos(a) - 5 * Math.cos(2 * a) - 2 * Math.cos(3 * a) - Math.cos(4 * a) + 2.5) * far, z: 0 };
    const long = Math.hypot(at.x, at.y) || 1; out = { x: at.x / long, y: at.y / long, z: 0 }; around = { x: -out.y, y: out.x, z: 0 };
  } else if (p.form === 'helix') {   // three turns about the upright axis
    const a = u * 6 * Math.PI, far = p.size * 0.35;
    out = { x: Math.cos(a), y: 0, z: Math.sin(a) }; around = { x: -out.z, y: 0.12, z: out.x }; at = { x: out.x * far, y: (u - 0.5) * 2 * p.size, z: out.z * far };
  } else if (p.form === 'wings') {   // two of them: u — from the shoulder to the tip, w — down along a feather
    const side = i % 2 ? 1 : -1, a = 0.12 + 1.25 * u, long = (0.34 + 0.5 * Math.sin(Math.PI * Math.min(1, 0.2 + u * 0.75))) * (1 - 0.35 * u) * w;
    out = { x: side * Math.sin(a), y: -Math.cos(a), z: -0.12 * u }; around = { x: side * Math.cos(a), y: Math.sin(a), z: 0 };
    at = { x: (side * (0.1 + 0.72 * u) + out.x * long) * p.size, y: (0.42 * Math.sin(Math.min(1, u * 1.15) * 2.2) + out.y * long) * p.size, z: (-0.3 * u * u + out.z * long) * p.size };
  } else {
    const c = p.form === 'dome' ? 1 - u : 1 - 2 * u, s = Math.sqrt(Math.max(0, 1 - c * c)), a = p.even > 0.5 ? i * GOLDEN : w * Math.PI * 2, far = p.form === 'ball' ? p.size * Math.cbrt(r(12)) : p.size;
    out = { x: s * Math.cos(a), y: c, z: s * Math.sin(a) }; around = { x: -Math.sin(a), y: 0, z: Math.cos(a) }; at = { x: out.x * far, y: out.y * far, z: out.z * far };
  }
  return [at, out, around].map(v => tilted(v, l.tiltX, l.tiltY));
}

/** The birth of a particle with its chances of size and turn: what a crowd is told once (swarm.mjs). */
export function birthOf(l, plan, index, find) {
  const b = bornAt(l, plan, index, find);
  if (b) { b.sizeBy = (mix(0.75, 1.25, chance(l.seed, index, 6)) * b.big - 0.75) * 2; b.spinBy = chance(l.seed, index, 7); b.spinYBy = chance(l.seed, index, 8); }
  return b;
}
/** Where the source of particles is when one is born. With keys the whole cloud goes along them (drawing.mjs) from where its own numbers put it,
 *  unless its particles stay behind. */
export function sourceAt(l, t, along = null) {
  const [from_, to] = spanOf(l), phase = clamp((t - from_) / Math.max(0.001, to - from_), 0, 1), behind = staysBehind(l);
  const by = (channel, otherwise, from) => (!keyed(l.keys, channel) ? (along ? along[channel] : otherwise) : behind ? valueAt(l.keys, channel, t - from_, 0) + (along ? along[channel] - from : 0) : along ? along[channel] : from);
  return { x: by('x', mix(l.xStart, l.xEnd, phase), l.xStart), y: by('y', mix(l.yStart, l.yEnd, phase), l.yStart), z: by('z', 0, 0) };
}
/** The same of a layer whose source goes its own way, too: along the curve of its path while it gives birth. */
export const comesFrom = (l, t) => (l.renderMode === 'mesh3d' && l.trailPath && l.trailPath !== 'arc' ? sourceAt(l, t, pathPoint(l, clamp((t - l.start) / Math.max(0.001, l.emissionDuration), 0, 1))) : sourceAt(l, t));
/** ``blow`` — the air that runs against a thing which flies and is drawn in place (aim.mjs): so much a second what it leaves goes back. */
/** What stays behind may still hold on to its source a little (``hold``, from 0 to 1): a flame bends after the hand and is not torn from it. */
export const holdOf = (l, plan) => (l.hold && staysBehind(l) && !plan?.born ? l.hold : 0);
function pulled(l, plan, b, t, out) {
  if (l.blow) out[0] -= l.blow * (t - b.birth);
  const hold = holdOf(l, plan); if (!hold) return out;
  const s = comesFrom(l, t); out[0] += hold * (s.x - b.cx); out[1] += hold * (s.y - b.cy); out[2] += hold * (s.z - b.cz);
  return out;
}
/** How the keys have moved a cloud by a moment, about its source, and how many times larger than its numbers it stands (``swell``); null — it is not moved as a whole. */
export function swayAt(l, t) {
  const c = l.swell;
  let s = null;
  if (l.keys && !l.behind) { const pose = poseAt(l, t), c = sourceAt(l, t), by = channel => (keyed(l.keys, channel) ? pose[channel] - c[channel] : 0); s = swayOf({ ...pose, x: by('x'), y: by('y'), z: by('z') }, c); }
  if (!c) return s;
  const { x, y, z, wide, tall, deep, ...turn } = s || { turn: 0, cos: 1, sin: 0, x: 0, y: 0, z: 0, wide: 1, tall: 1, deep: 1 };
  return { ...turn, wide: wide * c.by, tall: tall * c.by, deep: deep * c.by, x: c.x + (x - c.x) * c.by, y: c.y + (y - c.y) * c.by, z: z * c.by };
}
/** How a particle is born: when, where, which way and for how long; null — it is not born at all. ``find(id)`` — another layer of the effect. */
function bornAt(l, plan, index, find, deep = 0) {
  const r = channel => chance(l.seed, index, channel), count = l.particleCount;
  let birth = l.start + index / Math.max(1, count - 1) * l.emissionDuration, carried = null;
  if (plan?.waves) {
    const { count: waves, pause } = plan.waves.params, each = Math.ceil(count / waves);
    birth = l.start + (index % waves) * pause + Math.floor(index / waves) / Math.max(1, each - 1) * l.emissionDuration;
  }
  const life = l.particleLife * mix(0.8, 1.2, r(0));
  if (plan?.born) {
    carried = deep < 4 && find ? cameFrom(l, plan.born.params, index, r, find, deep) : null;
    if (!carried) return null;
    birth = carried.time + r(13) * l.emissionDuration;
  }
  const cos = mix(1, Math.cos(l.particleSpread * RAD), r(1)), sin = Math.sqrt(Math.max(0, 1 - cos * cos)), phi = r(2) * Math.PI * 2;
  const to = tilted({ x: sin * Math.cos(phi), y: cos, z: sin * Math.sin(phi) }, l.tiltX, l.tiltY, l.rotationStart);
  const speed = l.particleSpeed * mix(0.65, 1.15, r(3)) * l.strength;
  const angle = r(4) * Math.PI * 2, aside = Math.sqrt(r(5)) * l.emitterRadius;
  const source = carried || comesFrom(l, birth);
  const b = { index, birth, late: l.late || 0, life, speed, to, v: { x: to.x * speed, y: to.y * speed, z: to.z * speed }, random: r(9), drag: l.drag, gravity: l.gravity, seed: l.seed,
    ox: source.x + Math.cos(angle) * aside, oy: source.y, oz: source.z + Math.sin(angle) * aside, cx: source.x, cy: source.y, cz: source.z, big: 1 };
  for (const n of plan?.shapes || []) {
    const [at, out, around] = onShape(l, n.params, index, count, r), { out: away, around: about } = n.params, k = mix(0.8, 1.1, r(3));
    b.ox += at.x; b.oy += at.y; b.oz += at.z;
    for (const axis of ['x', 'y', 'z']) b.v[axis] += (out[axis] * away + around[axis] * about) * k * l.strength;
  }
  for (const n of plan?.throws || []) { const k = control(plan.nodes, n.drive, 0, b.random) * l.strength; for (const axis of ['x', 'y', 'z']) b.v[axis] += n.params[axis] * k; }
  if (staysBehind(l)) {   // the source is as the keys say at this moment, and so is what comes out of it
    const s = swayOf({ ...poseAt(l, birth), x: 0, y: 0, z: 0 }, source), o = brought(s, { x: b.ox, y: b.oy, z: b.oz });
    b.ox = o.x; b.oy = o.y; b.oz = o.z; b.v = swung(s, b.v); b.to = swung({ ...s, deep: 1, wide: 1, tall: 1 }, b.to); b.big = s.deep;
  }
  if (carried) for (const axis of ['x', 'y', 'z']) b.v[axis] += carried.v[axis] * plan.born.params.carry;
  return b;
}

/** The moment and the place of a particle of another layer that this one is born of. */
function cameFrom(l, { layer, when }, index, r, find, deep) {
  const from = find(layer);
  if (!from?.particleCount) return null;
  // Of a crowd only some have children: each of those has to be followed through its life by the processor.
  const most = FORMAT.large.particles, parents = Math.min(most, from.particleCount), which = from.particleCount > most ? Math.floor(index % most * from.particleCount / most) : index % from.particleCount;
  const plan = from.flow ? compileFlow(from.flow) : null, b = bornAt(from, plan, which, find, deep + 1);
  if (!b) return null;
  let age = Math.min(b.life, from.end - b.birth) - 0.0001;
  if (when === 'hit') { age = plan ? firstHit(plan, b) : -1; if (age < 0 || b.birth + age > from.end) return null; }
  if (when === 'along') { const each = Math.max(1, Math.ceil(l.particleCount / parents)); age *= (Math.floor(index / parents) + r(14)) / each; }
  if (age < 0) return null;
  const at = pulled(from, plan, b, b.birth + age, placed(from, plan, b, age, [])), sway = swayAt(from, b.birth + age), v = { x: at[3], y: at[4], z: at[5] };
  const p = sway ? brought(sway, { x: at[0], y: at[1], z: at[2] }) : { x: at[0], y: at[1], z: at[2] }, go = sway ? swung(sway, v) : v, c = l.swell;
  if (!c) return { time: b.birth + age, ...p, v: go };
  return { time: b.birth + age, x: c.x + (p.x - c.x) / c.by, y: c.y + (p.y - c.y) / c.by, z: p.z / c.by, v: { x: go.x / c.by, y: go.y / c.by, z: go.z / c.by } };   // it will be swollen with its own cloud
}

/** Where a particle is at an age and how fast it goes: [x, y, z, vx, vy, vz]. */
function placed(l, plan, b, age, out) {
  if (plan?.motion.length) return moved(plan, b, age, out);
  const d = b.drag, still = d < 0.0001, left = still ? 1 : Math.exp(-d * age), way = still ? age : (1 - left) / d;
  out[0] = b.ox + b.v.x * way; out[1] = b.oy + b.v.y * way + (still ? -0.5 * b.gravity * age * age : -b.gravity * (age - way) / d); out[2] = b.oz + b.v.z * way;
  out[3] = b.v.x * left; out[4] = b.v.y * left - b.gravity * way; out[5] = b.v.z * left;
  return out;
}

const spot = [0, 0, 0, 0, 0, 0];
/** A particle at a moment. ``find(id)`` — another layer of the effect, for particles born of one. */
export function particleAt(l, index, t, find = null) {
  const plan = l.flow ? compileFlow(l.flow) : null, r = channel => chance(l.seed, index, channel);
  if (plan?.frames) { const { rate } = plan.frames.params; t = l.start + Math.floor((t - l.start) * rate + 1e-6) / rate; }   // drawn by frames, as by hand
  const b = bornAt(l, plan, index, find);
  if (!b) return { alive: false };
  const age = t - b.birth, { life } = b;
  if (age < 0 || age >= life || t > l.end) return { alive: false };
  const p = age / life, fade = clamp((1 - p) / 0.3, 0, 1), [x, y, z, vx, vy, vz] = pulled(l, plan, b, t, placed(l, plan, b, age, spot));
  const particle = {
    alive: true, age, life, x, y, z, vx, vy, vz,
    size: mix(l.particleSize, l.sizeEnd, p) * mix(0.75, 1.25, r(6)) * b.big, alpha: fade * fade * (3 - 2 * fade),
    spin: r(7) * 360 + age * l.spin, spinY: r(8) * 360 + age * l.spin * 0.73, random: b.random,
  };
  if (plan?.erode) particle.alpha = 1;   // it goes by its edge being eaten, not by fading
  if (plan?.touched) { const hit = firstHit(plan, b); if (hit >= 0 && age >= hit) particle.fell = age - hit; }   // so long ago it met the floor
  if (plan) dressed(plan, particle, b.random);
  return particle;
}
/** The way a particle has come in the last ``time`` seconds, from its head back, ``steps`` parts of it; fewer when it is younger. */
export function wayBack(l, index, t, time, steps, find = null) {
  const plan = l.flow ? compileFlow(l.flow) : null;
  if (plan?.frames) { const { rate } = plan.frames.params; t = l.start + Math.floor((t - l.start) * rate + 1e-6) / rate; }
  const b = bornAt(l, plan, index, find), out = [];
  if (!b) return out;
  const age = t - b.birth, far = Math.min(time, age);
  for (let i = 0; i <= steps; i += 1) { const then = Math.max(0, age - far * i / steps); pulled(l, plan, b, b.birth + then, placed(l, plan, b, then, spot)); out.push(spot[0], spot[1], spot[2]); }
  return out;
}

/** The head of a trail: along the way from the first point to the last, bent by ``trailCurve``. */
export function trailPoint(l, t) {
  if (led(l)) { const at = t - l.start; return { x: valueAt(l.keys, 'x', at, l.xStart), y: valueAt(l.keys, 'y', at, l.yStart), z: valueAt(l.keys, 'z', at, 0) }; }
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
/** A trail follows the keys of its layer: any way drawn by them. */
export const led = l => keyed(l.keys, 'x') || keyed(l.keys, 'y') || keyed(l.keys, 'z');
/** The way of a trail becomes keys, so that any point of it can be taken by the hand. */
export function layWay(l) {
  const life = l.end - l.start, goes = Math.max(0.001, life - l.trailLength), steps = { arc: 4, sweep: 6, spiral: 12, lightning: 16 }[l.trailPath] || 4;
  for (let i = 0; i <= steps; i += 1) { const p = pathPoint(l, i / steps), k = putKey(l, goes * i / steps, { x: p.x, y: p.y, ...(l.trailPath === 'arc' && !l.tiltX && !l.tiltY ? {} : { z: p.z }) }, life); k.ease = l.trailPath === 'lightning' ? 'linear' : 'smooth'; }
}
export const trailWindow = (l, t) => led(l) ? [Math.max(l.start, t - l.trailLength), t] : [Math.max(l.start, t - l.trailLength), Math.min(t, Math.max(l.start + 0.001, l.end - l.trailLength))];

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
