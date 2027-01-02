// The knobs of the right side: how large, how many, how fast, what colour, how it shines and what it lights. They are the same for a layer, for a group
// and for the whole effect, and count from what was in hand before they were touched. Data only, no page here.
import { matterOf } from './admix.mjs';
import { clamp, countOf, isDrawn, mostOf, N, round, uid } from './effect.mjs';
import { compileFlow, edgesOf, emptyFlow, spec } from './flow.mjs';
import { FORMAT } from './format.mjs';
import { isCloud, stretchKeys } from './keys.mjs';
import { grow, lay } from './kits.mjs';
import { insert } from './node-kit.mjs';
import { LIT } from './words.mjs';

/** What is in hand: a layer, a group or, with '', all of it. What is mixed in goes after the rest by itself. */
export const inHand = (effect, id = '') => effect.layers.filter(l => !matterOf(l.id) && (!id || l.id === id || l.kit === id));
const nodesOf = (l, type) => (isCloud(l) && l.flow ? compileFlow(l.flow).path.filter(n => n.type === type) : []);
const strongest = (list, type) => Math.max(0, ...list.flatMap(l => nodesOf(l, type).map(n => n.params.power)));
/** The layers «Количество» is for: of several those that have many bodies, for a flash that is one stays one. */
const crowds = list => { const some = list.filter(l => countOf(l)); return list.length > 1 ? some.filter(l => l[countOf(l)] > 1) : some; };
const sumOf = list => list.reduce((n, l) => n + l[countOf(l)], 0);

// ---- colour -----------------------------------------------------------------------------------------------------------------

const GREY = /^set\/(smoke|stones)/;   // pictures of the common set that have no colour of their own
const dyes = new Set(['heat', 'tinge', 'ramp', 'color']);
/** A colour goes round the rainbow as the node «Оттенок» turns a picture: its light and shade stay. */
export function turned(hex, by) {
  const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255), w = by * Math.PI / 180, c = Math.cos(w), s = Math.sin(w) / Math.sqrt(3), even = (r + g + b) / 3 * (1 - c);
  return `#${[r * c + (b - g) * s + even, g * c + (r - b) * s + even, b * c + (g - r) * s + even].map(v => Math.round(clamp(v, 0, 1) * 255).toString(16).padStart(2, '0')).join('')}`;
}
/** Every colour of a layer: [its name in the layer, its value, the node it is of]. */
export function coloursOf(l) {
  const own = isDrawn(l) ? [['tint', l.tint, null]] : [];
  return [...own, ...(isCloud(l) && l.flow ? compileFlow(l.flow).path.flatMap(n => Object.entries(spec.params[n.type]).filter(([, range]) => typeof range === 'string').map(([key]) => [key, n.params[key], n])) : [])];
}
const pictured = l => isCloud(l) && l.asset && !GREY.test(l.asset) && !compileFlow(l.flow || NONE).path.some(n => dyes.has(n.type));
const NONE = emptyFlow();
function dye(l, by) {
  if (isDrawn(l)) l.tint = turned(l.tint, by);
  for (const n of l.flow?.nodes || []) for (const [key, range] of Object.entries(spec.params[n.type])) if (typeof range === 'string') n.params[key] = turned(n.params[key], by);
  if (!pictured(l)) return;
  const own = nodesOf(l, 'hue').at(-1);
  if (own) { const to = own.params.turn + by; own.params.turn = round(to > 180 ? to - 360 : to < -180 ? to + 360 : to, 1); } else put(l, 'hue', { turn: round(by, 1) });
}

// ---- nodes that are put in by a knob ------------------------------------------------------------------------------------------

function put(l, type, values) {
  const flow = l.flow = l.flow ? { ...l.flow, nodes: [...l.flow.nodes] } : emptyFlow();
  if (flow.nodes.length < spec.limit) Object.assign(insert(flow, type, uid(), '', { drive: 'one' }).params, values);
}
/** The strongest of them comes to ``to``, the others keep their share of it. */
function power(list, type, to, hosts) {
  const now = list.flatMap(l => nodesOf(l, type)), most = strongest(list, type), high = spec.params[type].power[1];
  if (now.length) for (const n of now) n.params.power = round(most ? clamp(n.params.power * to / most, 0, high) : to, 3);
  else if (to > 0) for (const [l, values] of hosts()) put(l, type, { ...values, power: to });
}
const shining = list => { const clouds = list.filter(isCloud), bright = clouds.filter(l => l.blend === 'additive'); return bright.length ? bright : clouds; };
/** The layer that lights what is around: the one that shines most. */
function lampOf(list) {
  const light = l => (nodesOf(l, 'glow').at(-1)?.params.power || 0.5) * Math.max(l.particleSize, l.sizeEnd) * Math.sqrt(l.particleCount), one = shining(list).reduce((a, b) => (a && light(a) >= light(b) ? a : b), null);
  return one ? [[one, { color: nodesOf(one, 'heat').at(-1)?.params.c || one.tint }]] : [];
}

// ---- speed --------------------------------------------------------------------------------------------------------------------

/** What each number does when all goes ``k`` times as fast: a speed grows with it, a pull with its square, a length of time falls. */
const PACE = { particleSpeed: 1, gravity: 2, drag: 1, spin: 1, trailLength: -1, surfaceGrowth: -1 };
const NODE_PACE = {
  shape: { out: 1, around: 1 }, waves: { pause: -1 }, throw: { x: 1, y: 1, z: 1 }, wind: { x: 2, y: 2, z: 2 }, gravity: { g: 2 }, turbulence: { power: 2, frequency: 1 }, curl: { power: 2, flow: 1 }, attract: { power: 2 },
  orbit: { speed: 1, pull: 2, lift: 2 }, vortex: { speed: 1 }, chaos: { speed: 1 }, brake: { power: 1 }, pop: { speed: 1 }, tail: { time: -1 }, bolt: { rate: 1 }, stream: { flow: 1 }, warp: { flow: 1 }, texture: { flow: 1 }, twist: { spin: 1 }, flare: { rate: 1 },
};
const held = (l, key, v) => { l[key] = clamp(FORMAT.whole.includes(key) ? Math.round(v) : round(v, 4), N[key][4], N[key][5]); };
function hasten(l, k, lives = true) {
  for (const [key, part] of Object.entries(PACE)) held(l, key, l[key] * k ** part);
  if (lives) held(l, 'particleLife', l.particleLife / k);
  for (const n of l.flow?.nodes || []) for (const [key, part] of Object.entries(NODE_PACE[n.type] || {})) { const [least, most] = edgesOf(spec.params[n.type][key]); n.params[key] = round(clamp(n.params[key] * k ** part, least, most), 4); }
}
const sooner = (l, k) => { held(l, 'emissionDuration', l.emissionDuration / k); for (const key of ['fadeIn', 'fadeOut']) l[key] = round(l[key] / k, 4); stretchKeys(l, 1 / k); };

/** ``k`` times as fast. The whole effect gets shorter with it. What goes on to the end of the effect goes on to it, only livelier; what is over by itself is over sooner. */
function quicken(effect, list, whole, k) {
  const long = effect.duration, [least, most] = FORMAT.limits.duration;
  if (whole && !effect.loop) {
    effect.duration = clamp(round(long / k), least, most); const by = long / effect.duration;
    for (const link of effect.cues || []) link.delay /= by;
    for (const one of [effect, effect.camera]) if (one) stretchKeys(one, 1 / by);
    for (const l of list) { l.start = round(l.start / by); l.end = Math.min(effect.duration, round(l.end / by)); sooner(l, by); hasten(l, by); }
    return;
  }
  const from = Math.min(...list.map(l => l.start)), all = Math.max(...list.map(l => l.end)) - from, spanOf = l => l.end - l.start, stay = [];
  const flows = l => isCloud(l) && spanOf(l) >= all * 0.6 && l.emissionDuration >= spanOf(l) * 0.35, steady = list.some(flows);
  for (const l of list) {
    const span = spanOf(l);
    if ((steady || l.end >= long - 0.01) && span >= all * 0.9 && (!isCloud(l) || l.particleLife >= span * 0.95)) { hasten(l, k, false); stay.push(l); continue; }   // it stands there all the time
    const goesOn = flows(l); l.start = round(from + (l.start - from) / k);
    if (goesOn) {   // as many of them are seen at once as before
      const room = l.end - l.start, births = round(clamp(room - (span - l.emissionDuration) / k, room * 0.35, room));
      l.particleCount = clamp(Math.round(l.particleCount * k * births / l.emissionDuration), 1, mostOf(l)); l.emissionDuration = births;
    } else { l.end = round(from + (l.end - from) / k); sooner(l, k); }
    hasten(l, k);
  }
  const end = Math.min(most, Math.max(...list.map(l => l.end)));
  if (end > long + 1e-6 && !effect.loop) { effect.duration = end; for (const l of stay) l.end = end; }
  for (const l of list) { l.end = Math.min(l.end, effect.duration); l.start = Math.min(l.start, Math.max(0, l.end - 0.05)); }
}

// ---- all of them together ------------------------------------------------------------------------------------------------------

/** Where a layer alone grows from: the place its particles come from, the end a discharge strikes, the middle of a way. */
export function rootOf(l) {
  const to = nodesOf(l, 'bolt').at(-1)?.params;
  if (to?.to === 'point') return { x: to.x, y: to.y };
  return isCloud(l) ? { x: l.xStart, y: l.yStart } : { x: (l.xStart + l.xEnd) / 2, y: (l.yStart + l.yEnd) / 2 };
}
/** What the knobs show now: null — there is nothing for that knob here. */
export function readKnobs(effect, id = '') {
  const list = inHand(effect, id), many = crowds(list), clouds = list.some(isCloud);
  return {
    size: effect.kits?.[id]?.size ?? 1, count: many.length ? sumOf(many) : null, glow: clouds ? strongest(list, 'glow') : null, lamp: clouds ? strongest(list, 'lamp') : null,
    pace: list.some(l => clouds || l.keys || l.renderMode === 'trail3d' || l.renderMode === 'surface3d'), hue: list.some(l => isDrawn(l) || pictured(l)),
  };
}
/** Makes what is in hand in ``effect`` of what it was in ``base``: ``size``, ``count`` and ``pace`` — so many times, ``hue`` — degrees round the rainbow, ``glow`` and ``lamp`` — so strong is the strongest of them, null — as it was. */
export function turnKnobs(effect, base, id, { size = 1, count = 1, pace = 1, hue = 0, glow = null, lamp = null }) {
  const was = structuredClone(base), list = inHand(was, id), kit = was.kits?.[id];
  for (const key of ['duration', 'stage', 'cues', 'keys', 'camera', 'kits']) if (was[key] === undefined) delete effect[key]; else effect[key] = was[key];
  if (!list.length) return;
  if (size !== 1) {
    const middle = kit || (id ? null : { x: 0, y: 0, ...was.unity?.pivot });
    for (const l of list) grow(l, size, middle || rootOf(l));
    for (const [one, k] of Object.entries(effect.kits || {})) if (one === id || !id) Object.assign(k, { size: round(k.size * size), x: round(middle.x + (k.x - middle.x) * size), y: round(middle.y + (k.y - middle.y) * size) });
  }
  if (pace !== 1) quicken(effect, list, !id, pace);
  if (count !== 1) for (const l of crowds(list)) { const key = countOf(l); l[key] = clamp(Math.round(l[key] * count), 1, key === 'particleCount' ? mostOf(l) : N[key][5]); }
  if (hue) for (const l of list) dye(l, hue);
  if (glow !== null) { power(list, 'glow', glow, () => shining(list).map(l => [l, { halo: 0 }])); if (glow > 0 && !effect.stage?.light) effect.stage = { ...effect.stage, light: { ...LIT } }; }
  if (lamp !== null) power(list, 'lamp', lamp, () => lampOf(list));
  for (const l of list) if (l.flow) l.flow = { ...l.flow };   // a graph that has changed is another one: nothing made of the old one is of use
  lay(effect, list);
}
