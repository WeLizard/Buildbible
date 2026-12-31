// The assembly of one clip: a base movement that never changes and everything put over it (no DOM, no three.js).
//   strips — a part of the body takes its movement from another clip for a while; strips of one `piece` are a stretch made
//            anew by words, they meet the movement at both ends (piece.mjs);
//   layers — corrections by hand: offsets of bones and of shape keys, keyed in time;
//   pins   — a foot or a hand held in place for a while;
//   face   — a track of shape key values from a face capture.
// Times are seconds of the base clip. The assembly is plain JSON, so it is saved and undone as a whole.

export const SCHEMA = 'motion-bench/v1';

let counter = 0;
export const newId = prefix => `${prefix}-${Date.now().toString(36)}-${(counter++).toString(36)}`;

export function newDoc(base = {}) {
  return {
    schema: SCHEMA, title: '', fps: 30,
    space: 'metres',        // what its places are measured in; older ones have the units and the axes of the character's own file
    character: null,        // { root, path }
    base: null,             // { root, path, clip }
    range: null,            // [from, to] of the base clip that goes out; null — all of it
    speed: 0,               // metres a second the clip that goes out walks or runs with, as a person has set it by eye; 0 — as its feet tell
    tempo: [],              // stretches that go faster or slower than they were made, see tempo.mjs
    seam: false,            // the last frame of a cycle is brought to its first one
    floor: false,           // a foot is never lower than the floor it stands on
    fine: [],               // kinds of findings a person has called meant: a style, not a mistake
    video: null,            // { root, path, offset } — the footage the movement was taken from
    strips: [], pins: [], face: null,
    physics: null,          // { chains, colliders, out }: what moves by itself, see springs.mjs
    autos: {},              // small movements of a living figure, see autos.mjs
    long: 0,                // seconds the movement lasts under a speech longer than it: it goes round or stays in its last pose
    wrinkles: 0,            // how strong the folds of the skin are, see wrinkles.mjs
    layers: [newLayer('Правки')],
    ...base,
  };
}

export const newLayer = name => ({ id: newId('layer'), name, on: true, solo: false, weight: 1, bones: {}, shapes: {} });

/** 0 outside, 1 inside, a smooth step over the entry and the exit. */
export function envelope(item, t) {
  if (item.on === false || t < item.at - 1e-6 || t > item.at + item.len + 1e-6) return 0;
  const smooth = x => { const k = Math.min(1, Math.max(0, x)); return k * k * (3 - 2 * k); };
  const enter = item.fadeIn > 0 ? smooth((t - item.at) / item.fadeIn) : 1;
  const leave = item.fadeOut > 0 ? smooth((item.at + item.len - t) / item.fadeOut) : 1;
  return Math.min(enter, leave);
}

/** How strongly a pin holds at `t`: { w, at, laps }. In a clip that repeats a hold goes on past the end into the beginning. */
export function heldAt(pin, t) {
  const one = laps => ({ w: envelope(pin, t + laps * (pin.cycle || 0)), at: t + laps * (pin.cycle || 0), laps });
  return pin.cycle ? [one(0), one(1), one(-1)].reduce((a, b) => (b.w > a.w ? b : a)) : one(0);
}

const LET_GO = 0.15;
/** How far a pin is let go at `t`: a piece made anew over it (strip.free) leads the limb by itself, all but at its ends. */
export function freed(doc, pin, t) {
  return doc.strips.reduce((most, s) => (s.free?.includes(pin.id) ? Math.max(most, envelope({ on: s.on, at: s.at, len: s.len, fadeIn: Math.min(LET_GO, s.len / 2), fadeOut: Math.min(LET_GO, s.len / 2) }, t)) : most), 0);
}

export const activeLayers = doc => {
  const solo = doc.layers.some(l => l.solo && l.on);
  return doc.layers.filter(l => l.on && l.weight > 0 && (!solo || l.solo));
};

const PIN_EPS = 1e-6;   // same time tolerance as the pin envelope

/** Find where a release strip fully suppresses a hold, using the same envelope as playback. */
function releaseEdges(strip, pin) {
  const centre = strip.at + strip.len / 2, one = { strips: [strip] };
  return [strip.at, strip.at + strip.len].map(edge => {
    let outside = edge, inside = centre;
    for (let k = 0; k < 32; k += 1) {
      const probe = (outside + inside) / 2;
      if (freed(one, pin, probe) >= 1 - PIN_EPS) inside = probe;
      else outside = probe;
    }
    return inside;
  });
}

/** Probe every active part of a hold, including a pin shorter than a frame or wrapped over the seam. */
export function pinned(doc, limb, from, to) {
  return doc.pins.some(pin => {
    if (pin.limb !== limb || pin.on === false) return false;
    const releases = doc.strips.filter(s => s.on !== false && s.free?.includes(pin.id)).flatMap(s => releaseEdges(s, pin));
    const shifts = pin.cycle ? [-pin.cycle, 0, pin.cycle] : [0];
    const holds = t => heldAt(pin, t).w > 0 && freed(doc, pin, t) < 1 - PIN_EPS;
    return shifts.some(shift => {
      const a = Math.max(from, pin.at + shift - PIN_EPS), b = Math.min(to, pin.at + pin.len + shift + PIN_EPS);
      if (a > b) return false;
      const cuts = [a, ...releases.filter(t => t > a && t < b).sort((x, y) => x - y), b];
      return cuts.some((t, i) => holds(t) || (i > 0 && holds((cuts[i - 1] + t) / 2)));
    });
  });
}

export function gripping(doc, limb, from, to) {
  return limb.startsWith('arm') && activeLayers(doc).some(({ grip }) =>
    grip?.parts?.some(p => (p.both || limb === 'arm' + grip.side) && p.from < to && p.to > from));
}

// ---- curves ------------------------------------------------------------------------------------------
// A key: { t, v: [numbers], e? } — e is how the movement leaves the key: smooth (none), 'line' or 'step'.

const EPS = 1e-4;

/** Value of a keyed curve; before the first key and after the last one it holds. Smooth keys never overshoot. */
export function evalCurve(keys, t, size) {
  if (!keys || !keys.length) return new Array(size).fill(0);
  if (t <= keys[0].t) return keys[0].v.slice();
  const last = keys[keys.length - 1];
  if (t >= last.t) return last.v.slice();
  let i = 0;
  while (keys[i + 1].t <= t) i += 1;
  const a = keys[i], b = keys[i + 1], h = b.t - a.t, x = (t - a.t) / h;
  if (a.e === 'step') return a.v.slice();
  if (a.e === 'line') return a.v.map((v, k) => v + (b.v[k] - v) * x);
  const x2 = x * x, x3 = x2 * x;
  return a.v.map((v, k) => {
    const slope = (b.v[k] - v) / h;
    const m0 = tangent(keys, i, k), m1 = tangent(keys, i + 1, k);
    const limit = m => (slope === 0 ? 0 : Math.sign(slope) * Math.min(Math.abs(m), 3 * Math.abs(slope)) * (Math.sign(m) === Math.sign(slope) ? 1 : 0));
    return (2 * x3 - 3 * x2 + 1) * v + (x3 - 2 * x2 + x) * h * limit(m0) + (3 * x2 - 2 * x3) * b.v[k] + (x3 - x2) * h * limit(m1);
  });
}

function tangent(keys, i, k) {
  if (i === 0 || i === keys.length - 1) return 0;
  const a = keys[i - 1], b = keys[i], c = keys[i + 1];
  const left = (b.v[k] - a.v[k]) / (b.t - a.t), right = (c.v[k] - b.v[k]) / (c.t - b.t);
  return left * right <= 0 ? 0 : (left + right) / 2;
}

export function putKey(keys, t, v, e) {
  const at = keys.findIndex(k => Math.abs(k.t - t) < EPS);
  const key = { t, v: v.slice(), ...(e ? { e } : {}) };
  if (at >= 0) keys[at] = { ...keys[at], ...key };
  else { keys.push(key); keys.sort((a, b) => a.t - b.t); }
  return keys;
}

/**
 * A correction at one moment. Without neighbours it would hold over the whole clip, so by default it enters and
 * leaves over `spread` seconds: zero keys are set there unless the bone is already keyed on that side. In a clip
 * that repeats (`cyclic`) it goes over the seam.
 */
export function correct(curves, name, kind, t, v, spread, duration, cyclic = false) {
  const bone = curves[name] = curves[name] || {};
  const keys = bone[kind] = bone[kind] || [];
  const zero = v.map(() => 0);
  const nearSeam = cyclic && spread > 0 && duration > 2.5 * spread && Math.min(t, duration - t) < spread - EPS;
  if (spread > 0) {
    if (!keys.some(k => k.t < t - EPS) && t - spread > EPS) putKey(keys, t - spread, zero);
    if (!keys.some(k => k.t > t + EPS && (!nearSeam || k.t < duration - EPS)) && t + spread < duration - EPS) putKey(keys, t + spread, zero);
  }
  putKey(keys, t, v);
  if (nearSeam) {
    // The clip repeats: the correction goes over its seam, or the figure would jerk where the last frame meets
    // the first one.
    const start = t < duration - t, k = 1 - Math.min(t, duration - t) / spread;
    const seam = v.map(x => x * k * k * (3 - 2 * k));
    const tail = start ? duration + t - spread : t + spread - duration;
    if (t > EPS && t < duration - EPS) putKey(keys, start ? 0 : duration, seam);
    if (!keys.some(key => (start ? key.t > tail - EPS && key.t < duration - EPS : key.t < tail + EPS && key.t > EPS))) putKey(keys, tail, zero);
    putKey(keys, start ? duration : 0, seam);
  }
  return keys;
}

/** Every key of a layer as { bone, kind, t }: `kind` is r (turn, degrees), p (shift, metres) or v (a shape key). */
export function layerKeys(layer) {
  const out = [];
  for (const [bone, c] of Object.entries(layer.bones)) for (const kind of ['r', 'p']) (c[kind] || []).forEach(k => out.push({ bone, kind, t: k.t }));
  for (const [bone, keys] of Object.entries(layer.shapes)) keys.forEach(k => out.push({ bone, kind: 'v', t: k.t }));
  return out;
}

const curveOf = (layer, ref) => (ref.kind === 'v' ? layer.shapes[ref.bone] : layer.bones[ref.bone]?.[ref.kind]);

/** One edge of a stretch is put at t. The other one stays; when it would be passed, the whole stretch goes along. */
export function moveEdge([from, to], edge, t, end, least = 0) {
  const long = to - from, at = Math.min(end, Math.max(0, t));
  if (edge ? at - from >= least - 1e-6 : to - at >= least - 1e-6) return edge ? [from, at] : [at, to];
  return edge ? [Math.max(0, at - long), Math.max(at, least)] : [Math.min(at, end - least), Math.min(end, at + long)];
}

/** Move the named keys by dt; keys that land on others replace them. Returns the keys' new places. */
export function moveKeys(layer, refs, dt, duration) {
  const moved = [];
  const byCurve = new Map();
  refs.forEach(r => { const id = `${r.kind}:${r.bone}`; if (!byCurve.has(id)) byCurve.set(id, []); byCurve.get(id).push(r); });
  for (const list of byCurve.values()) {
    const keys = curveOf(layer, list[0]);
    if (!keys) continue;
    const taken = keys.filter(k => list.some(r => Math.abs(r.t - k.t) < EPS));
    taken.forEach(k => keys.splice(keys.indexOf(k), 1));
    taken.forEach(k => {
      const t = Math.min(duration, Math.max(0, k.t + dt));
      const at = keys.findIndex(o => Math.abs(o.t - t) < EPS);
      if (at >= 0) keys.splice(at, 1);
      keys.push({ ...k, t });
      moved.push({ ...list[0], t });
    });
    keys.sort((a, b) => a.t - b.t);
  }
  return moved;
}

export function dropKeys(layer, refs) {
  refs.forEach(ref => {
    const keys = curveOf(layer, ref);
    if (!keys) return;
    const at = keys.findIndex(k => Math.abs(k.t - ref.t) < EPS);
    if (at >= 0) keys.splice(at, 1);
  });
  for (const [bone, c] of Object.entries(layer.bones)) {
    for (const kind of ['r', 'p']) if (c[kind] && !c[kind].length) delete c[kind];
    if (!c.r && !c.p) delete layer.bones[bone];
  }
  for (const [shape, keys] of Object.entries(layer.shapes)) if (!keys.length) delete layer.shapes[shape];
}

/** Names of the bones the assembly changes at all: everything else goes out exactly as it came in. `alive` — bones
 * that move by themselves (physics and small movements). */
export function touchedBones(doc, partBones, limbBones, alive = []) {
  const names = new Set();
  doc.strips.filter(s => s.on !== false).forEach(s => (partBones[s.part] || []).forEach(n => names.add(n)));
  activeLayers(doc).forEach(l => Object.keys(l.bones).forEach(n => names.add(n)));
  doc.pins.filter(p => p.on !== false).forEach(p => (limbBones[p.limb] || []).forEach(n => names.add(n)));
  alive.forEach(n => names.add(n));
  return names;
}

// ---- undo --------------------------------------------------------------------------------------------
export class History {
  constructor(limit = 100) { this.limit = limit; this.reset(null); }
  reset(doc) { this.past = []; this.future = []; this.now = JSON.stringify(doc); }
  /** Remember the state after a finished action; dragging calls this once, when it ends. */
  commit(doc) {
    const text = JSON.stringify(doc);
    if (text === this.now) return false;
    this.past.push(this.now);
    if (this.past.length > this.limit) this.past.shift();
    this.now = text;
    this.future = [];
    return true;
  }
  undo() { if (!this.past.length) return null; this.future.push(this.now); this.now = this.past.pop(); return JSON.parse(this.now); }
  redo() { if (!this.future.length) return null; this.past.push(this.now); this.now = this.future.pop(); return JSON.parse(this.now); }
}
