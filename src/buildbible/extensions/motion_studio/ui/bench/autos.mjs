// Small movements a living figure makes by itself: a tail sways, an ear twitches, a chest breathes, eyes blink and
// look about. They lie over the clip and under the physics, so the chains answer them too. A clip that repeats gets
// a whole number of repeats, and chance is drawn from a seed: the same assembly always gives the same movement.

import { common } from './facelang.mjs';

const DEG = Math.PI / 180;
export const AUTOS = {
  sway: { title: 'Помахивает', amount: 14, rate: 0.6, most: 60, unit: '°', fast: 3 },
  twitch: { title: 'Подёргивается', amount: 22, rate: 0.35, most: 60, unit: '°', fast: 3 },
  breath: { title: 'Дышит', amount: 1.6, rate: 0.28, most: 6, unit: '°', fast: 2 },
  blink: { title: 'Моргает', amount: 1, rate: 0.3, most: 1, unit: '', fast: 1.5 },
  gaze: { title: 'Глаза бегают', amount: 5, rate: 0.7, most: 20, unit: '°', fast: 4 },
};
const BLINK = /blink|eye_?s?_?clos|eyes?_?shut/i;
/** A shut eye is neither narrowed nor wide open: left on, the one pulls the lid past the lower one and the other keeps it from coming down. */
const yields = name => { const own = common(name), sides = own ? [own.slice('eyeBlink'.length)] : ['Left', 'Right']; return sides.flatMap(s => [`eyeSquint${s}`, `eyeWide${s}`]); };

/** What this figure can do by itself: [{ id, kind, title }]. */
export function autosFor(perf) {
  const has = id => perf.rig.parts.some(p => p.id === id), out = [];
  const say = (kind, part, title) => out.push({ id: `${kind}:${part}`, kind, part, title: title || AUTOS[kind].title });
  if (has('tail')) say('sway', 'tail', 'Хвост помахивает');
  if (has('ears')) say('twitch', 'ears', 'Уши подёргиваются');
  if (has('whiskers')) say('twitch', 'whiskers', 'Усы подрагивают');
  if (has('hair')) say('sway', 'hair', 'Волосы колышутся');
  if (has('cloth')) say('sway', 'cloth', 'Ткань колышется');
  if (chest(perf) >= 0) say('breath', 'torso', 'Дышит');
  if ([...perf.shapes.keys()].some(n => BLINK.test(n))) say('blink', 'face', 'Моргает');
  if (eyeBones(perf).length) say('gaze', 'eyes', 'Глаза бегают');
  return out;
}

export const usualAuto = kind => ({ on: true, amount: AUTOS[kind].amount, rate: AUTOS[kind].rate, seed: 1 });

const chest = perf => { const list = perf.rig.parts.find(p => p.id === 'torso')?.bones || []; return list.length ? list.reduce((a, b) => (perf.restWorld[b].y > perf.restWorld[a].y ? b : a)) : -1; };
const eyeBones = perf => (perf.rig.parts.find(p => p.id === 'eyes')?.bones || []).filter(i => /eye|pupil|глаз/i.test(perf.names[i]) && !/brow|lid|lash|target|look/i.test(perf.names[i]));

function dice(seed) { let s = (seed * 2654435761) >>> 0 || 1; return () => { s ^= s << 13; s >>>= 0; s ^= s >>> 17; s ^= s << 5; s >>>= 0; return s / 4294967296; }; }

/** Moments of a rare movement over the clip, at uneven gaps. */
function moments(rate, duration, seed, cyclic) {
  const roll = dice(seed), out = [];
  let t = (0.2 + 0.6 * roll()) / rate;
  if (cyclic) t = Math.min(t, duration * (0.2 + 0.5 * roll()));
  while (t < duration) { out.push({ t, k: 0.6 + 0.4 * roll(), a: roll(), b: roll() }); t += (0.45 + 1.1 * roll()) / rate; }
  return out;
}

/** Work the settings out for this figure and this clip; `turns(t)` and `shapes(t)` read them afterwards. */
export function compile(perf, autos, duration, cyclic) {
  const T = perf.T, list = [], shapes = [];
  const front = perf.front, up = new T.Vector3(0, 1, 0), right = up.clone().cross(front).normalize();
  const local = (axis, i) => axis.clone().applyQuaternion(perf.restTurn[i].clone().invert());
  const evenly = rate => (cyclic ? Math.max(1, Math.round(rate * duration)) / duration : rate);
  for (const kind of autosFor(perf)) {
    const set = autos?.[kind.id];
    if (!set || set.on === false || !set.amount) continue;
    const bones = perf.rig.parts.find(p => p.id === kind.part)?.bones || [], inside = new Set(bones);
    const depth = i => (inside.has(perf.parentOf[i]) ? 1 + depth(perf.parentOf[i]) : 0);
    const deep = 1 + Math.max(0, ...bones.map(depth));
    if (kind.kind === 'sway') {
      const w = 2 * Math.PI * evenly(set.rate), sideways = kind.part === 'tail' ? up : front;
      bones.forEach(i => {
        const d = depth(i), axis = local(sideways, i), own = set.amount * DEG * (0.35 + 0.65 * d / Math.max(1, deep - 1)) / Math.sqrt(deep);
        const shift = kind.part === 'tail' ? 0 : perf.restWorld[i].x / perf.height * 9;
        list.push({ i, axis, at: t => own * (Math.sin(w * t - d * 0.55 - shift) + 0.25 * Math.sin(2 * w * t - d * 0.9 + set.seed)) });
      });
    } else if (kind.kind === 'twitch') {
      bones.filter(i => depth(i) === 0).forEach((i, n) => {
        const hits = moments(set.rate, duration, set.seed * 31 + n * 7 + 3, cyclic), side = perf.restWorld[i].dot(right) >= 0 ? -1 : 1, axis = local(front, i);
        const flick = x => (x <= 0 || x >= 1 ? 0 : Math.sin(Math.PI * Math.min(1, x * 3.2) / 2) * (1 - x) ** 2 * Math.cos(x * 14));
        list.push({ i, axis, at: t => side * set.amount * DEG * hits.reduce((s, h) => s + h.k * (flick((t - h.t) / 0.32) + (cyclic ? flick((t + duration - h.t) / 0.32) : 0)), 0) });
      });
    } else if (kind.kind === 'breath') {
      const w = 2 * Math.PI * evenly(set.rate), i = chest(perf), own = set.amount * DEG;
      // in comes quicker than out goes, and the head keeps looking where it did
      const wave = t => { const x = (w * t / (2 * Math.PI)) % 1; return x < 0.42 ? 0.5 - 0.5 * Math.cos(Math.PI * x / 0.42) : 0.5 + 0.5 * Math.cos(Math.PI * (x - 0.42) / 0.58); };
      list.push({ i, axis: local(right, i), at: t => -own * wave(t) });
      const neck = perf.parentOf.findIndex((p, k) => p === i && perf.rig.partOf[k] === 'head');
      if (neck >= 0) list.push({ i: neck, axis: local(right, neck), at: t => own * 0.9 * wave(t) });
      for (const s of ['L', 'R']) { const c = perf.parentOf.findIndex((p, k) => p === i && perf.rig.partOf[k] === `arm${s}`); if (c >= 0) list.push({ i: c, axis: local(front, c), at: t => (s === 'L' ? 1 : -1) * own * 0.5 * wave(t) }); }
    } else if (kind.kind === 'gaze') {
      const hits = [{ t: 0, a: 0.5, b: 0.5 }, ...moments(set.rate, duration, set.seed * 17 + 5, cyclic)], eyes = eyeBones(perf);
      const look = (t, key) => { let h = hits[0]; let was = hits[0]; for (const x of hits) if (x.t <= t) { was = h; h = x; } const k = Math.min(1, (t - h.t) / 0.06), back = cyclic ? Math.min(1, Math.max(0, (duration - t) / 0.06)) : 1; return ((was[key] + (h[key] - was[key]) * k) * 2 - 1) * back; };
      eyes.forEach(i => { list.push({ i, axis: local(up, i), at: t => set.amount * DEG * look(t, 'a') }); list.push({ i, axis: local(right, i), at: t => 0.5 * set.amount * DEG * look(t, 'b') }); });
    } else {
      const hits = moments(set.rate, duration, set.seed * 13 + 1, cyclic), names = [...perf.shapes.keys()].filter(n => BLINK.test(n) && !perf.between.has(n));
      const lid = x => (x <= 0 || x >= 0.24 ? 0 : x < 0.08 ? x / 0.08 : x < 0.11 ? 1 : 1 - (x - 0.11) / 0.13);
      names.forEach(name => shapes.push({ name, yields: yields(name), at: t => set.amount * Math.max(0, ...hits.map(h => lid(t - h.t))) }));
    }
  }
  const byBone = new Map();
  list.forEach(m => { if (!byBone.has(m.i)) byBone.set(m.i, []); byBone.get(m.i).push(m); });
  const q = new T.Quaternion();
  return {
    empty: !list.length && !shapes.length, byBone, shapes,
    /** What the bone adds to its own turn at `t`, or null. */
    turn(i, t, out) {
      const own = byBone.get(i);
      if (!own) return null;
      out.identity();
      own.forEach(m => out.multiply(q.setFromAxisAngle(m.axis, m.at(t))));
      return out;
    },
  };
}
