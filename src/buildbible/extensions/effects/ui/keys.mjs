// Keys: what a layer, the whole effect or the camera is like at a second of its life. Between two keys a value goes by the ease of the first
// of them. A key tells only what it was asked for; what no key tells stays as the layer says itself (from its beginning to its end).
// No page here; Python holds the same file of keys to the same rules (check.py).
import { FORMAT } from './format.mjs';

export const LAYER = FORMAT.keys.layer, CAMERA = FORMAT.keys.camera, EASES = FORMAT.keys.eases, TOGETHER = 0.004;   // two keys nearer than that are one
const clamp = (v, a, b) => Math.max(a, Math.min(b, v)), round = (v, digits = 4) => Number(v.toFixed(digits));
const bounce = t => { const n = 7.5625, d = 2.75; return t < 1 / d ? n * t * t : t < 2 / d ? n * (t -= 1.5 / d) * t + 0.75 : t < 2.5 / d ? n * (t -= 2.25 / d) * t + 0.9375 : n * (t -= 2.625 / d) * t + 0.984375; };
const WAY = {
  linear: t => t, in: t => t ** 3, out: t => 1 - (1 - t) ** 3, back: t => 1 + 2.70158 * (t - 1) ** 3 + 1.70158 * (t - 1) ** 2,
  bounce, spring: t => (t >= 1 ? 1 : 1 - Math.exp(-6 * t) * Math.cos(14 * t)), hold: () => 0,
};

/** How fast a smooth way goes through a key that has another on each side: it does not stop there unless it turns back, and never goes beyond them. */
function through(a, b, c, channel) {
  if (!a || !c || a.ease !== 'smooth' || b.ease !== 'smooth') return 0;
  const h = b.at - a.at, g = c.at - b.at, one = (b[channel] - a[channel]) / h, two = (c[channel] - b[channel]) / g;
  return one * two <= 0 ? 0 : 3 * (h + g) / ((2 * g + h) / one + (g + 2 * h) / two);
}
/** The value of a channel at ``at`` seconds of the life; ``otherwise`` — when no key tells it. */
export function valueAt(keys, channel, at, otherwise) {
  let before = null, from = null, to = null, after = null;
  for (const k of keys || []) { if (k[channel] === undefined) continue; if (k.at <= at) { before = from; from = k; } else if (!to) to = k; else { after = k; break; } }
  if (!from) return to ? to[channel] : otherwise;
  if (!to) return from[channel];
  const long = to.at - from.at, t = (at - from.at) / long, a = from[channel], b = to[channel];
  if (from.ease !== 'smooth') return a + (b - a) * WAY[from.ease](t);
  const q = 1 - t;
  return a * q * q * (1 + 2 * t) + b * t * t * (3 - 2 * t) + (through(before, from, to, channel) * q - through(from, to, after, channel) * t) * t * q * long;
}
export const keyed = (keys, channel) => Boolean(keys?.some(k => k[channel] !== undefined));
export const channelsOf = (keys, table = LAYER) => Object.keys(table).filter(c => keyed(keys, c));

/** Keys as a file brings them: in order, each with its ease and nothing unknown. ``table`` — the channels there may be. */
export function readKeys(said, table, called) {
  const wrong = words => { throw new Error(`${called}: ${words}`); };
  if (!Array.isArray(said) || said.length > FORMAT.keys.most) wrong(`ключей движения — до ${FORMAT.keys.most}`);
  const keys = said.map(k => {
    if (!k || typeof k !== 'object' || Array.isArray(k)) wrong('у ключа движения должны быть поля');
    const { at, ease = EASES[0], ...told } = k;
    if (typeof at !== 'number' || !Number.isFinite(at) || at < 0 || at > FORMAT.limits.duration[1]) wrong('у ключа движения нет своей секунды');
    if (!EASES.includes(ease)) wrong(`незнакомый ход ключа «${ease}»`);
    if (!Object.keys(told).length) wrong('ключ движения ничего не говорит');
    for (const [channel, v] of Object.entries(told)) {
      if (!Object.hasOwn(table, channel)) wrong(`незнакомое значение ключа «${channel}»`);
      const [, , , , least, most] = table[channel];
      if (typeof v !== 'number' || !Number.isFinite(v) || v < least || v > most) wrong(`${channel} в ключе движения — от ${least} до ${most}`);
    }
    return { at, ease, ...told };
  });
  keys.sort((a, b) => a.at - b.at);
  if (keys.some((k, i) => i && k.at === keys[i - 1].at)) wrong('два ключа движения на одной секунде');
  return keys;
}

// ---- a layer with keys ------------------------------------------------------------------------------------------------

const mix = (a, b, t) => a + (b - a) * t, CLOUDS = new Set(['burst3d', 'mesh3d']);
const EASE = {
  linear: t => t, smooth: t => t * t * (3 - 2 * t), easeOut: t => 1 - (1 - t) ** 3,
  outBack: t => 1 + 2.70158 * (t - 1) ** 3 + 1.70158 * (t - 1) ** 2,
};
/** How far a layer is on its way at a moment, from 0 to 1; one that jumps over its end goes a little beyond. */
/** From when till when a layer goes its way. In an effect that goes round it may be seen for longer than that (loop.mjs). */
export const spanOf = l => [l.from ?? l.start, l.runs ?? l.end];
export const wayOf = (l, t) => { const [from, to] = spanOf(l); return EASE[l.easing](clamp((t - from) / Math.max(0.0001, to - from), 0, 1)); };
export const isCloud = l => CLOUDS.has(l.renderMode);
const ENDS = { x: ['xStart', 'xEnd'], y: ['yStart', 'yEnd'], scale: ['scaleStart', 'scaleEnd'], turn: ['rotationStart', 'rotationEnd'], seen: ['opacityStart', 'opacityEnd'] }, AT_REST = { x: 0, y: 0, z: 0, scale: 1, wide: 1, tall: 1, turn: 0, seen: 1 };
/** The two values of a layer a channel goes between while it has no keys; of particles the size and the turn are those of each one and not of the cloud. */
export const endsOf = (l, channel) => (ENDS[channel] && l.renderMode && !(isCloud(l) && (channel === 'scale' || channel === 'turn')) && !(l.renderMode === 'surface3d' && channel === 'turn') ? ENDS[channel] : null);
/** What a layer is like at a moment; ``p`` — how far it is on its way. Of a cloud the size and the turn are those of the whole of it. */
export function poseAt(l, t, p = wayOf(l, t)) {
  const [from, to] = spanOf(l), at = t - from, pose = {};
  for (const [channel, rest] of Object.entries(AT_REST)) {
    const ends = endsOf(l, channel), way = ends && channel === 'turn' && l.renderMode === 'symbol3d' ? clamp(at / Math.max(0.0001, to - from), 0, 1) : p;
    pose[channel] = valueAt(l.keys, channel, at, ends ? mix(l[ends[0]], l[ends[1]], way) : channel === 'turn' && l.renderMode === 'surface3d' ? l.rotationStart : rest);
  }
  return pose;
}
/** What the whole effect is like at a second. */
export const wholeAt = (effect, t) => Object.fromEntries(Object.entries(AT_REST).map(([channel, rest]) => [channel, valueAt(effect.keys, channel, t, rest)]));

/** A pose as it moves many things at once, about the point ``c``: {x, y, z} — where the zero goes, ``turn`` in radians, ``wide``, ``tall``, ``deep`` — how many times larger. */
export function swayOf({ x, y, z, scale, wide, tall, turn }, c) {
  const a = turn * Math.PI / 180, cos = Math.cos(a), sin = Math.sin(a), s = { turn: a, cos, sin, wide: scale * wide, tall: scale * tall, deep: scale }, to = swung(s, c);
  return { ...s, x: x + c.x - to.x, y: y + c.y - to.y, z: z + c.z - to.z };
}
/** A direction as such a pose has turned it, a point where it has brought it. */
export const swung = (s, v) => ({ x: s.cos * s.wide * v.x - s.sin * s.tall * v.y, y: s.sin * s.wide * v.x + s.cos * s.tall * v.y, z: s.deep * v.z });
export const brought = (s, p) => { const v = swung(s, p); return { x: v.x + s.x, y: v.y + s.y, z: v.z + s.z }; };
/** How the keys of an effect carry all of it; the point it is held by in an engine stays the middle of its turns. */
export const carriedAt = (effect, t) => swayOf(wholeAt(effect, t), { x: 0, y: 0, z: 0, ...effect.unity?.pivot });
/** A cloud whose particles stay where they were born while their source goes on. */
export const staysBehind = l => Boolean(l.behind) && isCloud(l);

const nearest = (keys, at) => keys.find(k => Math.abs(k.at - at) < TOGETHER);
const sort = keys => keys.sort((a, b) => a.at - b.at);
const FROM_EASING = { linear: 'linear', smooth: 'smooth', easeOut: 'out', outBack: 'back' };

const PLACE = ['x', 'y', 'z'], valueOf = (owner, channel, at, table) => (owner.renderMode ? poseAt(owner, owner.start + at)[channel] : valueAt(owner.keys, channel, at, table[channel][3]));
/** Writes values at a second of the life of ``owner`` (a layer, an effect or a camera, with the ``table`` of what it has); a channel that had no keys and was moving keeps its way as two keys.
 *  A place is told whole: lifted at one key, a thing stays as high as it was at the others. */
export function putKey(owner, at, values, life, table = LAYER) {
  const keys = owner.keys ||= [], when = round(clamp(at, 0, life));
  const key = second => { let k = nearest(keys, second); if (!k) { k = { at: round(second), ease: EASES[0] }; keys.push(k); sort(keys); } return k; };
  for (const [channel, value] of Object.entries(values)) {
    const others = PLACE.includes(channel) && !keyed(keys, channel) ? keys.filter(k => PLACE.some(c => k[c] !== undefined)).map(k => [k, round(valueOf(owner, channel, k.at, table))]) : [];
    const ends = endsOf(owner, channel), [, , , , least, most] = table[channel];
    if (ends && !keyed(keys, channel) && owner[ends[0]] !== owner[ends[1]] && !(owner.renderMode === 'trail3d' && (channel === 'x' || channel === 'y'))) {   // the way of a trail is laid whole: particles.mjs
      const first = key(0); if (Object.keys(first).length === 2) first.ease = FROM_EASING[owner.easing] || EASES[0];
      first[channel] = owner[ends[0]]; key(life)[channel] = owner[ends[1]];
    }
    for (const [k, was] of others) k[channel] = was;
    key(when)[channel] = clamp(round(value), least, most);
  }
  return nearest(keys, when);
}
export function dropKey(owner, at) {
  owner.keys = (owner.keys || []).filter(k => Math.abs(k.at - at) >= TOGETHER);
  if (!owner.keys.length) { delete owner.keys; delete owner.behind; delete owner.hold; }
}
/** Moves a key along the life; where another one stands it does not go. → its second. */
export function moveKey(owner, from, to, life) {
  const k = nearest(owner.keys || [], from), want = round(clamp(to, 0, life), 3);
  if (!k || (owner.keys.some(o => o !== k && Math.abs(o.at - want) < TOGETHER))) return from;
  k.at = want; sort(owner.keys);
  return want;
}
export const keyNear = (owner, at) => nearest(owner?.keys || [], at) || null;
/** All the keys are told for a life so many times longer. */
export function stretchKeys(owner, ratio) { for (const k of owner.keys || []) k.at = round(k.at * ratio); }

// ---- ready movements ---------------------------------------------------------------------------------------------------

/** Each: its name and its keys — [second, what is so many times the value of now or so much more, ease]. ``×`` stands for times, the rest is added. */
export const MOVES = {
  pop: ['Выскочить', [[0, { '×scale': 0 }, 'out'], [0.11, { '×scale': 1.28 }, 'smooth'], [0.2, { '×scale': 0.92 }, 'smooth'], [0.28, { '×scale': 1 }, 'smooth']]],
  squash: ['Шлёпнуться', [[0, { '×wide': 1, '×tall': 1 }, 'out'], [0.05, { '×wide': 1.5, '×tall': 0.5 }, 'smooth'], [0.15, { '×wide': 0.82, '×tall': 1.22 }, 'smooth'], [0.25, { '×wide': 1.07, '×tall': 0.94 }, 'smooth'], [0.34, { '×wide': 1, '×tall': 1 }, 'smooth']]],
  jump: ['Подпрыгнуть', [[0, { y: 0, '×wide': 1, '×tall': 1 }, 'out'], [0.1, { y: 0, '×wide': 1.25, '×tall': 0.72 }, 'out'], [0.34, { y: 1.6, '×wide': 0.9, '×tall': 1.16 }, 'in'], [0.56, { y: 0, '×wide': 0.92, '×tall': 1.14 }, 'out'], [0.62, { y: 0, '×wide': 1.35, '×tall': 0.66 }, 'smooth'], [0.76, { y: 0, '×wide': 1, '×tall': 1 }, 'smooth']]],
  swing: ['Качнуться', [[0, { turn: 0 }, 'smooth'], [0.1, { turn: 16 }, 'smooth'], [0.24, { turn: -12 }, 'smooth'], [0.38, { turn: 7 }, 'smooth'], [0.52, { turn: -3 }, 'smooth'], [0.64, { turn: 0 }, 'smooth']]],
  shake: ['Задрожать', [[0, { x: 0 }, 'linear'], [0.03, { x: 0.2 }, 'linear'], [0.07, { x: -0.18 }, 'linear'], [0.11, { x: 0.15 }, 'linear'], [0.15, { x: -0.11 }, 'linear'], [0.19, { x: 0.08 }, 'linear'], [0.23, { x: -0.05 }, 'linear'], [0.28, { x: 0 }, 'linear']]],
  pulse: ['Пульсировать', [[0, { '×scale': 1 }, 'out'], [0.1, { '×scale': 1.22 }, 'smooth'], [0.3, { '×scale': 1 }, 'out'], [0.4, { '×scale': 1.22 }, 'smooth'], [0.6, { '×scale': 1 }, 'smooth']]],
  spin: ['Крутануться', [[0, { turn: 0 }, 'smooth'], [0.5, { turn: 360 }, 'smooth']]],
  flyIn: ['Влететь слева', [[0, { x: -7, '×wide': 1.5, '×tall': 0.75 }, 'out'], [0.3, { x: 0, '×wide': 1.25, '×tall': 0.85 }, 'smooth'], [0.4, { '×wide': 0.85, '×tall': 1.15 }, 'smooth'], [0.52, { '×wide': 1, '×tall': 1 }, 'smooth']]],
  flyOut: ['Улететь вверх', [[0, { y: 0, '×wide': 1, '×tall': 1 }, 'smooth'], [0.12, { y: -0.3, '×wide': 1.2, '×tall': 0.8 }, 'in'], [0.5, { y: 8, '×wide': 0.7, '×tall': 1.5 }, 'smooth']]],
  around: ['Облететь круг', Array.from({ length: 9 }, (_, i) => [i * 0.125, { x: 2 * Math.cos(i * Math.PI / 4) - 2, y: 2 * Math.sin(i * Math.PI / 4) }, 'linear'])],
  shut: ['Схлопнуться', [[0, { '×scale': 1 }, 'out'], [0.09, { '×scale': 1.18 }, 'in'], [0.24, { '×scale': 0 }, 'smooth']]],
};
const half = lens => Math.tan(lens * Math.PI / 360), even = t => t * t * (3 - 2 * t);
const backOf = ({ around, rise }) => { const a = around * Math.PI / 180, b = rise * Math.PI / 180; return { x: Math.sin(a) * Math.cos(b), y: Math.sin(b), z: Math.cos(a) * Math.cos(b) }; };   // from what is looked at to the camera
const ahead = (b, axis) => b[axis] - backOf(b)[axis] * (b.away + 5);
/** The same for the camera; a function counts a value from all that was there. */
export const SHOTS = {
  push: ['Наезд', [[0, { '×away': 1 }, 'smooth'], [1.4, { '×away': 0.5 }, 'smooth']]],
  pull: ['Отъезд', [[0, { '×away': 1 }, 'smooth'], [1.4, { '×away': 1.9 }, 'smooth']]],
  orbit: ['Облёт вокруг', [[0, { around: 0 }, 'linear'], [4, { around: 360 }, 'linear']]],
  side: ['Заход сбоку', [[0, { around: -55 }, 'out'], [1.8, { around: 0 }, 'smooth']]],
  crane: ['Взлёт над эффектом', [[0, { rise: 0, '×away': 1 }, 'smooth'], [2, { rise: 42, '×away': 1.25 }, 'smooth']]],
  through: ['Пролёт насквозь', [[0, { x: 0, y: 0, z: 0 }, 'in'], [1.6, { x: b => ahead(b, 'x'), y: b => ahead(b, 'y'), z: b => ahead(b, 'z') }, 'smooth']]],
  vertigo: ['Головокружение', Array.from({ length: 7 }, (_, i) => { const by = 1 - 0.68 * even(i / 6); return [i * 0.25, { '×away': by, lens: b => Math.min(140, Math.atan(half(b.lens) / by) * 360 / Math.PI) }, 'smooth']; })],
  hit: ['Удар', [[0, { shake: 0, '×away': 1 }, 'linear'], [0.03, { shake: 1, '×away': 0.94 }, 'out'], [0.5, { shake: 0.12, '×away': 1 }, 'smooth'], [0.8, { shake: 0 }, 'smooth']]],
  quake: ['Землетрясение', [[0, { shake: 0 }, 'smooth'], [0.4, { shake: 0.55 }, 'smooth'], [1.8, { shake: 0.7 }, 'smooth'], [2.6, { shake: 0 }, 'smooth']]],
};
const COMES = new Set(['pop', 'flyIn']), GOES = new Set(['shut', 'flyOut']);   // before it there is nothing to be seen; after it there is not
/** Writes a ready movement from a second of the life on, around what the owner is like then (``now(channel)``); what was told there before gives way. */
export function addMove(owner, id, at, life, now, table = LAYER) {
  const steps = (table === CAMERA ? SHOTS : MOVES)[id][1], long = steps.at(-1)[0], from = clamp(at, 0, Math.max(0, life - Math.min(long, life))), room = Math.min(1, life / long), base = {};
  const channels = [...new Set(steps.flatMap(([, told]) => Object.keys(told).map(name => name.replace('×', ''))))];
  for (const c of Object.keys(table)) base[c] = now(c);
  for (const k of owner.keys || []) if (k.at > from - TOGETHER && k.at < from + long * room + TOGETHER) for (const c of channels) delete k[c];
  if (owner.keys) owner.keys = owner.keys.filter(k => Object.keys(k).length > 2);
  for (const [second, told, ease] of steps) {
    const values = Object.fromEntries(Object.entries(told).map(([name, v]) => (typeof v === 'function' ? [name, v(base)] : name[0] === '×' ? [name.slice(1), base[name.slice(1)] * v] : [name, base[name] + v])));
    putKey(owner, from + second * room, values, life, table).ease = ease;
  }
  const end = from + long * room;
  for (const k of owner.keys) if ((COMES.has(id) && k.at < from - TOGETHER) || (GOES.has(id) && k.at > end + TOGETHER)) for (const c of channels) delete k[c];
  owner.keys = owner.keys.filter(k => Object.keys(k).length > 2);
  return from;
}
