// A shot: what is made ready in one place, flies and strikes in another — a ball of fire, an arrow, a bullet. It is a group of layers (kits.mjs) that
// knows from where to where it goes (``flight`` of the group: {from, to, arc}); which part of it a layer is, its beat says (``phase``). Aiming lays the
// way of the flight into the keys of its layers and puts the blow where it lands. A game throws by itself, so every part can be cut out to be given
// to it alone: the cast once, the flight in place and round and round, the blow once. Data only, no page here.
import { clamp, round } from './effect.mjs';
import { compileFlow } from './flow.mjs';
import { FLIES, follow, letGo, unlaid } from './follow.mjs';
import { isCloud, LAYER } from './keys.mjs';
import { shiftLayer } from './kits.mjs';
import { engineName } from './rules.mjs';

/** The parts of a shot: [its name in files, in words, the beats it is made of]. */
export const PARTS = [['cast', 'Каст', ['anticipation']], ['flight', 'Полёт', ['flight']], ['hit', 'Попадание', ['contact', 'consequence', 'residue']]];
const AXES = ['x', 'y', 'z'], RAD = Math.PI / 180, LEAST = 0.03, FAR = [-400, 400];
export const partOf = l => PARTS.find(([, , beats]) => beats.includes(l.phase))?.[0] || '';
const born = l => Boolean(l.flow && compileFlow(l.flow).born);
const starts = list => Math.min(...list.map(l => l.start)), stops = list => Math.max(...list.map(l => l.end));

/** A group as a shot: its layers by parts, the second it is let go and the one it lands; null — it does not fly anywhere. */
export function shotOf(effect, id) {
  const flight = effect.kits?.[id]?.flight; if (!flight) return null;
  const mine = effect.layers.filter(l => l.kit === id), of = part => mine.filter(l => partOf(l) === part), cast = of('cast'), fly = of('flight'), hit = of('hit');
  const launch = fly.length ? starts(fly) : cast.length ? stops(cast) : 0, landing = Math.max(launch + LEAST, hit.length ? starts(hit) : fly.length ? stops(fly) : launch + LEAST);
  return { id, flight, cast, flying: fly, hit, rest: mine.filter(l => !partOf(l)), launch, landing, long: landing - launch };
}
/** The shot the person has in hand: the group chosen, the group of the layer chosen, or the only one there is. */
export function shotInHand(effect, chosen) {
  const flying = Object.keys(effect.kits || {}).filter(id => effect.kits[id].flight), kit = effect.layers.find(l => l.id === chosen)?.kit || chosen;
  return flying.includes(kit) ? kit : !chosen && flying.length === 1 ? flying[0] : '';
}
/** When the one a layer belongs to was let go: of several shots one after another each has a time of its own. */
function letGoAt({ flight, launch }, l) {
  const { shots = 1, pause = 0 } = flight;
  return shots > 1 && pause > 0 ? launch + pause * clamp(Math.floor((l.start - launch) / pause + 0.02), 0, shots - 1) : launch;
}
/** Where on its way a thing is, ``s`` from 0 to 1. */
export const wayPoint = ({ from, to, arc }, s) => ({ x: from.x + (to.x - from.x) * s, y: from.y + (to.y - from.y) * s + arc * 4 * s * (1 - s), z: from.z + (to.z - from.z) * s });
/** How far aside a shot goes that is not the first: the same every time. */
function strays({ flight, launch }, l) {
  const { spread = 0, pause = 0 } = flight, n = pause > 0 ? Math.round((letGoAt({ flight, launch }, l) - launch) / pause) : 0;
  return n && spread ? { x: 0, y: Math.sin(n * 2.4) * spread, z: Math.cos(n * 3.7) * spread } : { x: 0, y: 0, z: 0 };
}

/** What is thrown along the way or against it — the flame of a muzzle, sparks back from a wall — is thrown along the new way. */
function turnThrows(layers, old, now) {
  const long = v => Math.hypot(...v), a = long(old), b = long(now); if (a < 1e-3 || b < 1e-3) return;
  const u = old.map(c => c / a), v = now.map(c => c / b), dot = u[0] * v[0] + u[1] * v[1] + u[2] * v[2]; if (dot > 1 - 1e-9) return;
  const cross = (p, q) => [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]];
  let k = cross(u, v), s = long(k); if (s < 1e-6) { k = Math.hypot(u[0], u[1]) > 1e-6 ? [0, 0, 1] : [0, 1, 0]; s = 1; } k = k.map(c => c / s);   // right back: about the axis that looks at the viewer
  const turn = Math.atan2(dot < -1 + 1e-9 ? 0 : s, dot), cos = Math.cos(turn), sin = Math.sin(turn);
  for (const l of layers) for (const n of l.flow?.nodes || []) if (n.type === 'throw') {
    const p = AXES.map(c => n.params[c]), side = cross(k, p), along = k[0] * p[0] + k[1] * p[1] + k[2] * p[2];
    AXES.forEach((c, i) => { n.params[c] = round(clamp(p[i] * cos + side[i] * sin + k[i] * along * (1 - cos), -20, 20), 4); });
  }
}
/** Puts a shot where it is to go; ``said`` — what of its flight is another now. Said nothing, everything is laid anew. */
export function aim(effect, id, said = {}) {
  const was = shotOf(effect, id); if (!was) return;
  const point = p => Object.fromEntries(AXES.map(c => [c, round(clamp(p[c] ?? 0, ...FAR), 3)])), flight = { ...was.flight, ...said }; flight.from = point(flight.from); flight.to = point(flight.to);
  const by = (a, b) => AXES.map(c => b[c] - a[c]), near = by(was.flight.from, flight.from), far = by(was.flight.to, flight.to);
  for (const l of [...was.cast, ...was.rest]) shiftLayer(l, ...near);
  const shot = { ...was, flight }, old = by(was.flight.from, was.flight.to), now = by(flight.from, flight.to);
  for (const l of was.hit) {   // every shot of several strikes where it has come itself
    const own = { ...l, start: l.start - was.long }, a = strays(was, own), b = strays(shot, own);
    shiftLayer(l, ...AXES.map((c, i) => far[i] + b[c] - a[c]));
  }
  turnThrows([...was.cast, ...was.hit], old, now);
  for (const l of was.flying) {
    const kept = l.rides === FLIES ? { behind: l.behind, hold: l.hold } : null;
    unlaid(l); shiftLayer(l, near[0], near[1], 0);
    if (born(l)) continue;   // it comes where the one it is born of is
    const go = letGoAt(shot, l), aside = strays(shot, l), share = t => clamp((t - go) / was.long, 0, 1), ox = l.xStart - flight.from.x, oy = l.yStart - flight.from.y;
    const heading = s => { const k = clamp(s, 0.001, 0.999), a = wayPoint(flight, k - 0.001), b = wayPoint(flight, k + 0.001); return Math.atan2(b.y - a.y, b.x - a.x); };
    // what flies before the middle or behind it stays there, wherever the whole looks
    const at = t => { const s = share(t), p = wayPoint(flight, s), a = heading(s), cos = Math.cos(a), sin = Math.sin(a); return { x: p.x + aside.x * s + ox * cos - oy * sin - ox, y: p.y + aside.y * s + ox * sin + oy * cos - oy, z: p.z + aside.z * s }; };
    follow(effect, [l], new Map([[l.id, flight.from]]), at, FLIES);
    for (const k of flight.arc ? l.keys : l.keys.slice(0, 1)) {   // it looks where it goes
      const turn = heading(share(l.start + k.at)) / RAD;
      k.turn = round(clamp((isCloud(l) ? 0 : l.rotationStart) + turn, LAYER.turn[4], LAYER.turn[5]), 2);
    }
    if (kept) { delete l.behind; delete l.hold; if (kept.behind) l.behind = true; if (kept.hold) l.hold = kept.hold; }
  }
  Object.assign(effect.kits[id], { x: flight.from.x, y: flight.from.y, flight });
}
/** How much what a layer of the flight leaves holds on to it: 1 — goes with it as one body, 0 — stays in the air. */
export function cling(l, by) { delete l.behind; delete l.hold; if (by < 1 && l.keys && isCloud(l)) { l.behind = true; if (by > 0) l.hold = by; } }
/** A shot flies for so long: what comes out of it on the way comes at the same rate, the blow comes later or sooner. */
export function flyFor(effect, id, long) {
  const was = shotOf(effect, id); if (!was) return;
  const to = clamp(long, LEAST, 10), by = to / was.long, later = to - was.long;
  for (const l of was.hit) { l.start = round(l.start + later, 4); l.end = round(l.end + later, 4); }
  for (const l of was.flying) {
    const go = letGoAt(was, l), body = l.particleLife >= (l.end - l.start) * 0.95, tail = l.end - go - was.long;
    l.start = round(go + (l.start - go) * by, 4); if (body) l.particleLife = round(clamp(l.particleLife * by, 0.05, 30), 4);
    if (l.emissionDuration > 0) { l.particleCount = Math.max(2, Math.round(l.particleCount * by)); l.emissionDuration = round(l.emissionDuration * by, 4); }
    l.end = round(Math.max(l.start + 0.02, go + to + tail), 4);
  }
  effect.duration = round(Math.min(30, Math.max(effect.duration, ...effect.layers.map(l => l.end))), 3);
  for (const l of effect.layers) if (l.end > effect.duration) { l.end = effect.duration; l.start = Math.min(l.start, round(l.end - 0.02)); }
  aim(effect, id);
}
/** Any group or layers become a shot: those without a beat fly, from where they stand ``by`` away. */
export function makeShot(effect, id, by = { x: 4, y: 0, z: 0 }) {
  const kit = effect.kits[id], mine = effect.layers.filter(l => l.kit === id), from = { x: kit.x, y: kit.y, z: 0 };
  if (!mine.some(l => l.phase === 'flight')) for (const l of mine) if (!l.phase) l.phase = 'flight';
  kit.flight = { from, to: { x: from.x + by.x, y: from.y + by.y, z: by.z }, arc: 0 };
  aim(effect, id);
}
/** It does not fly any more: its layers are back where they stood. */
export function stopShot(effect, id) {
  const shot = shotOf(effect, id); if (!shot) return;
  const { from, to } = shot.flight, back = AXES.map(c => from[c] - to[c]);
  for (const l of shot.flying) { unlaid(l); if (l.phase === 'flight') l.phase = ''; }
  for (const l of shot.hit) shiftLayer(l, ...back);
  delete effect.kits[id].flight;
}

// ---- a part of it by itself ------------------------------------------------------------------------------------------------------

/** A part of the shot in a document of the page, with a name of its own. */
export function partDoc(doc, id, part) {
  const [, words] = PARTS.find(p => p[0] === part), title = `${doc.effect.kits[id].title || doc.title}: ${words.toLowerCase()}`;
  const name = engineName(doc);
  return { title, first: title, name: name ? `${name}_${part}` : '', named: true, home: doc.home, effect: cutOut(doc.effect, id, part), part: { id, part }, at: 0 };
}
/** The parts an effect can be given in: [name, words]; empty — it is whole. */
export function partsOf(effect, id) { const shot = shotOf(effect, id); return shot ? PARTS.filter(([part]) => ({ cast: shot.cast, flight: shot.flying, hit: shot.hit })[part].some(l => l.visible)).map(([part, words]) => [part, words]) : []; }
/** One part of a shot as an effect of its own: it stands in the middle, begins at once and looks to the right; the flight goes on round and round
 *  with the air running against it, as the game moves it by itself. */
export function cutOut(effect, id, part) {
  const one = structuredClone(effect), shot = shotOf(one, id), { from, to } = shot.flight, root = part === 'hit' ? to : from;
  let list = ({ cast: shot.cast, flight: shot.flying, hit: shot.hit })[part].filter(l => l.visible);
  if (part === 'flight') list = list.filter(l => letGoAt(shot, l) < shot.launch + 1e-6);   // one of them: the game repeats it
  if (part === 'cast') letGo(list.filter(l => l.rides));
  const ids = new Set(list.map(l => l.id)); list = list.filter(l => !born(l) || ids.has(compileFlow(l.flow).born.params.layer));
  const begin = part === 'flight' ? shot.launch : starts(list), long = part === 'flight' ? round(clamp(shot.long, 0.8, 2), 3) : round(Math.min(30, stops(list) - begin), 3), pace = Math.hypot(...AXES.map(c => to[c] - from[c])) / shot.long;
  for (const l of list) {
    if (part === 'flight') {
      const own = born(l), held = own || l.behind ? l.hold || 0 : 1, body = l.particleLife >= (l.end - l.start) * 0.95, rate = l.emissionDuration > 0 ? (l.particleCount - 1) / l.emissionDuration : 0;
      unlaid(l);
      if (held < 1 && pace > 0) l.blow = round(clamp(pace * (1 - held) / (l.swell?.by || 1), -400, 400), 3);
      if (body) l.particleLife = round(Math.min(30, long * 1.8), 3); else if (rate) { l.emissionDuration = round(long * 0.9, 3); l.particleCount = Math.max(2, Math.round(rate * long * 0.9) + 1); } else if (own) l.particleCount = Math.max(1, Math.round(l.particleCount * long / shot.long));
      l.start = 0; l.end = long;
    } else { l.start = round(Math.max(0, l.start - begin), 4); l.end = round(Math.min(long, l.end - begin), 4); }
    shiftLayer(l, -root.x, -root.y, -root.z); delete l.kit; l.phase = '';
  }
  if (part !== 'flight') turnThrows(list, AXES.map(c => to[c] - from[c]), [1, 0, 0]);
  for (const key of ['keys', 'camera', 'cues', 'kits', 'mixture', 'loop']) delete one[key];
  one.layers = list; one.duration = Math.max(0.1, long); if (part === 'flight') one.loop = true;
  one.unity = { ...one.unity, pivot: { x: 0, y: 0 } };
  return one;
}
