// An effect as data: reading a file of any version, changing a value of a layer, going back. Nothing here draws or touches the page.
import { settings } from './atlas.mjs';
import { resolveCues, validateCues } from './cues.mjs';
import { validateBirths, validateFlow } from './flow.mjs';
import { FORMAT } from './format.mjs';

export const N = FORMAT.numbers, SPAN = FORMAT.limits.span, NAME = /^([a-z0-9_-]{1,40})\.vfx\/1\.([0-5])$/;
export const DRAWN = new Set(FORMAT.drawn);   // what is drawn by a formula and needs no picture
export const OWN_FAMILY = 'buildbible';
export const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
export const isDrawn = l => DRAWN.has(l.renderMode);
const countOf = l => (l.renderMode === 'orbit3d' ? 'orbitCount' : ['burst3d', 'mesh3d'].includes(l.renderMode) ? 'particleCount' : '');   // the value that says how many bodies a layer has
export const instances = l => (countOf(l) ? l[countOf(l)] : 1);
export const particles = effect => effect.layers.reduce((n, l) => n + instances(l), 0);
const WIDE = FORMAT.wide;
/** Whether an effect has something the players of version 1.4 do not know: many particles, the living looks, the new nodes. They read
 *  every value of every layer, those that its own kind does not use too. */
export const isWide = effect => effect.stage?.light !== undefined || particles(effect) > WIDE.instances || effect.layers.some(l => l.particleCount > WIDE.particles ||
  WIDE.looks.includes(l.burstShape) || WIDE.bodies.includes(l.meshShape) || l.flow?.nodes.some(n => WIDE.nodes.includes(n.type)));
/** The format a file is written in: the oldest version that holds all of the effect, so that an older player opens what it can play. */
export const schemaOf = (family, effect = null) => `${family || OWN_FAMILY}.vfx/1.${effect && isWide(effect) ? WIDE.version : FORMAT.version}`;
export const uid = () => (globalThis.crypto?.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36));
export const emptyEffect = (family = '', name = 'effect') => ({ schema: schemaOf(family), name, duration: 1, stage: { background: 'dark' }, unity: { unitsPerStageUnit: 0.25 }, layers: [] });
export const layersFrom = effect => [...effect.layers].sort((a, b) => a.z - b.z);          // from the farthest
export const layersTop = effect => [...effect.layers].sort((a, b) => b.z - a.z);           // from the nearest

/** The path of a picture as a layer names it: inside the folder of pictures, PNG or WebP. */
export const pictureFits = path => typeof path === 'string' && /\.(png|webp)$/i.test(path) && !/^[\\/]|:/.test(path) && !path.split(/[\\/]/).includes('..');

const finite = (value, otherwise, name) => {
  if (value === undefined) return otherwise;
  if (typeof value !== 'number' || !Number.isFinite(value)) throw new Error(`${name}: нужно число`);
  return value;
};
const object = value => value && typeof value === 'object' && !Array.isArray(value);

/** One layer with everything filled in; what does not fit is told in words. ``order`` stands in for a missing place among the layers. */
export function readLayer(source, duration, order) {
  const l = { ...source }, called = l.name || l.id;
  const refuse = words => { throw new Error(`Слой «${called}»: ${words}`); };
  for (const axis of ['x', 'y']) {   // the first versions had one place for the whole life of a layer
    for (const end of ['Start', 'End']) l[axis + end] = finite(l[axis + end], finite(l[axis], 0, axis), axis + end);
    delete l[axis];
  }
  for (const [key, [, , , normal, least, most]] of Object.entries(N)) {
    l[key] = finite(l[key], key === 'end' ? duration : key === 'z' ? order : normal, key);
    if ((least !== null && l[key] < least) || (most !== null && l[key] > most)) refuse(`${key} — ${most === null ? `не меньше ${least}` : `от ${least} до ${most}`}`);
    if (FORMAT.whole.includes(key) && !Number.isInteger(l[key])) refuse(`${key} — целое число`);
  }
  if (l.end <= l.start || l.end > duration) refuse('начало раньше конца, конец не позже конца эффекта');
  for (const [key, allowed] of Object.entries(FORMAT.choices)) {
    if (l[key] === undefined || (key === 'phase' && l[key] === null)) l[key] = allowed[0];
    if (!allowed.includes(l[key])) refuse(`${key}: незнакомое значение «${l[key]}»`);
  }
  for (const [key, normal] of Object.entries(FORMAT.flags)) {
    if (l[key] === undefined) l[key] = normal;
    if (typeof l[key] !== 'boolean') refuse(`${key} — да или нет`);
  }
  if (Object.hasOwn(l, 'flow')) validateFlow(l.flow, l.renderMode);
  l.tint ??= FORMAT.tint;
  if (!/^#[0-9a-f]{6}$/i.test(l.tint)) refuse('цвет пишется как #RRGGBB');
  l.asset ??= '';
  if (!(isDrawn(l) && l.asset === '') && !pictureFits(l.asset)) refuse('нужна картинка PNG или WebP из папки спрайтов');
  return l;
}

/** What has been mixed into an effect: the strength of every matter and the colours its plain layers had before. */
function readMixture(said, ids) {
  const wrong = () => { throw new Error('Примеси: незнакомая стихия или неверная сила'); };
  if (!object(said) || !object(said.matters)) wrong();
  for (const [id, power] of Object.entries(said.matters)) if (!FORMAT.matters.includes(id) || typeof power !== 'number' || !(power > 0 && power <= 1)) wrong();
  const colour = v => typeof v === 'string' && /^#[0-9a-f]{6}$/i.test(v), tints = Object.entries(object(said.tints) ? said.tints : {}).filter(([id]) => ids.has(id));
  if (tints.some(([, two]) => !Array.isArray(two) || two.length !== 2 || !two.every(colour))) wrong();
  return { matters: { ...said.matters }, tints: Object.fromEntries(tints), ...(said.lit === true ? { lit: true } : {}) };
}

/** A file of an effect, any family and any version from 1.0 on, made whole and brought to the newest version. Unknown fields stay. */
export function readEffect(source) {
  const said = object(source) && NAME.exec(source.schema || '');
  if (!said) throw new Error('Это не файл эффекта: нужен формат «….vfx/1.0» — «….vfx/1.5»');
  const p = structuredClone(source), [least, most] = FORMAT.limits.duration;
  p.duration = finite(p.duration, 1, 'Длительность');
  if (p.duration < least || p.duration > most) throw new Error(`Длительность эффекта — от ${least} до ${most} с`);
  if (!Array.isArray(p.layers) || p.layers.length > FORMAT.limits.layers) throw new Error(`Слоёв — до ${FORMAT.limits.layers}`);
  for (const key of ['stage', 'unity']) if (p[key] !== undefined && !object(p[key])) throw new Error(`${key}: здесь должны быть поля`);
  p.stage ??= { background: 'checker' };
  p.unity ??= { unitsPerStageUnit: 0.25 };
  if (p.stage.background !== undefined && !FORMAT.backgrounds.includes(p.stage.background)) throw new Error('Незнакомый фон сцены');
  if (p.stage.light !== undefined) {
    if (!object(p.stage.light)) throw new Error('light: здесь должны быть поля');
    p.stage.light = Object.fromEntries(Object.entries(FORMAT.light).map(([key, [a, b, usual]]) => { const v = finite(p.stage.light[key], usual, 'Сияние'); if (v < a || v > b) throw new Error(`Сияние — от ${a} до ${b}`); return [key, v]; }));
  }
  if (finite(p.unity.unitsPerStageUnit, 0.25, 'Размер в движке') <= 0) throw new Error('Размер в движке должен быть больше нуля');
  if (p.unity.pivot !== undefined) {
    if (!object(p.unity.pivot) || p.unity.pivot.x === undefined || p.unity.pivot.y === undefined) throw new Error('У точки опоры нужны x и y');
    finite(p.unity.pivot.x, 0, 'Точка опоры'); finite(p.unity.pivot.y, 0, 'Точка опоры');
  }
  const ids = new Set();
  p.layers = p.layers.map((l, i) => {
    if (!object(l) || typeof l.id !== 'string' || !l.id.trim() || ids.has(l.id)) throw new Error('У слоя нет своего имени или оно повторяется');
    ids.add(l.id);
    return readLayer(l, p.duration, i);
  });
  if (particles(p) > FORMAT.limits.instances) throw new Error(`В эффекте больше ${FORMAT.limits.instances} частиц`);
  if (p.mixture !== undefined) p.mixture = readMixture(p.mixture, ids);
  settings(p.stage); validateCues(p); resolveCues(p); validateBirths(p);
  p.schema = schemaOf(said[1], p);
  return p;
}

/** Writes a value of a layer and keeps it within what the layer can bear. */
export function writeValue(layer, key, value, duration) {
  if (!Object.hasOwn(N, key) || !Number.isFinite(value)) return false;
  const [, , step, , least, most] = N[key];
  if (key === 'start') value = clamp(value, 0, Math.max(0, layer.end - SPAN));
  else if (key === 'end') value = clamp(value, Math.min(layer.start + SPAN, duration), duration);
  else if (key.startsWith('tilt')) value = clamp(value, -90, 90);
  else {
    if (key === 'z' || FORMAT.whole.includes(key)) value = Math.round(value);
    if (least !== null) value = Math.max(key.startsWith('orbit') ? step : least, value);
    if (most !== null) value = Math.min(most, value);
  }
  layer[key] = value;
  return true;
}

/** An effect bears only so many layers and particles, whoever adds them: the layer that has asked for more gets what is left.
 *  True when it had to be held back; an error when nothing is left. */
export function fitLayer(effect, id) {
  if (effect.layers.length > FORMAT.limits.layers) throw new Error(`Слоёв в эффекте — до ${FORMAT.limits.layers}`);
  const over = particles(effect) - FORMAT.limits.instances, l = effect.layers.find(x => x.id === id), key = l && countOf(l);
  if (over <= 0) return false;
  if (!key || l[key] <= over) throw new Error(`В эффекте уже ${FORMAT.limits.instances} частиц — больше не поместится`);
  l[key] -= over;
  return true;
}
/** The same for all the layers at once: each gives way by its share, none is left empty. */
function fitAll(effect) {
  const many = effect.layers.filter(countOf), sum = many.reduce((n, l) => n + instances(l), 0), over = () => particles(effect) - FORMAT.limits.instances, share = (sum - over()) / sum;
  if (over() <= 0) return;
  for (const l of many) l[countOf(l)] = Math.max(1, Math.floor(instances(l) * share));
  while (over() > 0) { const most = many.reduce((a, b) => (instances(b) > instances(a) ? b : a)); most[countOf(most)] -= Math.min(over(), instances(most) - 1); }
}

/** The whole life of a layer goes along the line of time; its length stays. */
export function shiftLife(layer, by, duration) {
  const long = layer.end - layer.start, start = clamp(layer.start + by, 0, Math.max(0, duration - long));
  layer.start = round(start); layer.end = Math.min(duration, round(start + long));
}
export const round = (v, digits = 3) => Number(v.toFixed(digits));

export function newLayer(effect, asset, x = 0, y = 0, words = '') {
  return readLayer({
    id: uid(), name: words || asset.split('/').pop().replace(/\.[^.]+$/, ''), asset, start: 0, end: Math.min(effect.duration, 0.35), xStart: x, xEnd: x, yStart: y, yEnd: y,
    scaleStart: 0.25, scaleEnd: 1, fadeIn: 0.02, fadeOut: 0.12, easing: 'outBack', z: topZ(effect),
  }, effect.duration, 0);
}
/** A layer drawn by a formula; each kind begins so that it is seen at once. */
export function newDrawn(effect, mode, words) {
  const more = { burst3d: { burstShape: 'puff' }, trail3d: { xStart: -1.5, xEnd: 1.5 }, surface3d: { tint: '#ed592e', fadeOut: 0 } }[mode] || {};
  return readLayer({ id: uid(), name: words, asset: '', renderMode: mode, start: 0, end: effect.duration, fadeOut: 0.1, z: topZ(effect), ...more }, effect.duration, 0);
}
/** Particles born of a layer that is gone or has no particles any more wait for another one to be named. Such a graph is a new one: what was
 *  made of the old graph (flow.mjs keeps it by the graph itself) is of no use to it. */
export function freeBirths(effect) {
  const clouds = new Set(effect.layers.filter(l => countOf(l) === 'particleCount').map(l => l.id));
  const lost = n => n.type === 'born' && n.params.layer && !clouds.has(n.params.layer);
  for (const l of effect.layers) if (l.flow?.nodes.some(lost)) l.flow = { ...l.flow, nodes: l.flow.nodes.map(n => (lost(n) ? { ...n, params: { ...n.params, layer: '' } } : n)) };
}
/** Puts all the layers of another effect over those that are here, with names of their own; the answer is the first of them. */
export function mixIn(effect, other) {
  const ids = new Map(other.layers.map(l => [l.id, uid()])), from = topZ(effect);
  effect.duration = Math.max(effect.duration, other.duration);
  layersFrom(other).forEach((l, i) => {
    const one = { ...structuredClone(l), id: ids.get(l.id), z: from + i };
    const was = `was-${uid().replace(/[^a-z0-9]/gi, '').slice(0, 8)}-`;   // what was mixed into the other one is a part of it now
    for (const n of one.flow?.nodes || []) { if (n.type === 'born') n.params.layer = ids.get(n.params.layer) || ''; for (const port of ['id', 'from', 'drive']) if (n[port]) n[port] = n[port].replace(/^mix-/, was); }
    if (one.flow) one.flow.output = one.flow.output.replace(/^mix-/, was);
    effect.layers.push(one);
  });
  const cues = (other.cues || []).map(c => ({ ...c, from: ids.get(c.from), to: ids.get(c.to) }));
  if (cues.length) effect.cues = [...(effect.cues || []), ...cues];
  return ids.get(layersTop(other)[0]?.id) || '';
}
export const topZ = effect => (effect.layers.length ? Math.max(...effect.layers.map(l => l.z)) + 1 : 0);
export const renumber = effect => layersFrom(effect).forEach((l, i) => { l.z = i; });
/** The layer goes by one towards the viewer (+1) or away (−1). */
export function moveLayer(effect, id, by) {
  const order = layersFrom(effect), at = order.findIndex(l => l.id === id), to = clamp(at + by, 0, order.length - 1);
  if (at < 0 || at === to) return false;
  order.splice(to, 0, ...order.splice(at, 1));
  order.forEach((l, i) => { l.z = i; });
  return true;
}
/** The layer stands where ``target`` stands in the list, which goes on from there. */
export function placeLayer(effect, id, target) {
  const order = layersTop(effect), one = order.find(l => l.id === id), to = order.findIndex(l => l.id === target);
  if (!one || to < 0 || id === target) return false;
  order.splice(order.indexOf(one), 1); order.splice(to, 0, one);
  order.reverse().forEach((l, i) => { l.z = i; });
  return true;
}

// ---- four sliders for the whole effect ------------------------------------------------------------------------------

export const PLAIN = { strength: 1, spread: 1, density: 1, duration: 1, seed: 0 };
/** The effect stronger, wider, denser, longer: always counted from ``base``, the effect as it was before the sliders were touched. */
export function tuned(base, by) {
  const p = structuredClone(base), limit = (l, key, value) => { const [, , step, , least, most] = N[key], v = step === 1 ? Math.round(value) : value; l[key] = clamp(v, least ?? -Infinity, most ?? Infinity); };
  p.duration = Math.min(FORMAT.limits.duration[1], Math.max(FORMAT.limits.duration[0], base.duration * clamp(by.duration, 0.25, 2.5)));
  const ratio = p.duration / base.duration, root = Math.sqrt(by.strength), turn = seed => (seed + by.seed) % 100001;
  for (const link of p.cues || []) link.delay *= ratio;
  for (const l of p.layers) {
    for (const key of ['start', 'end', 'fadeIn', 'fadeOut']) l[key] *= ratio;
    for (const key of ['particleLife', 'emissionDuration', 'trailLength', 'surfaceGrowth']) limit(l, key, l[key] * ratio);
    l.start = Math.min(l.start, p.duration - SPAN);
    l.end = Math.min(p.duration, Math.max(l.start + SPAN, l.end));
    if (['burst3d', 'mesh3d'].includes(l.renderMode)) {
      if (l.renderMode === 'mesh3d' && l.trailPath !== 'arc') limit(l, 'trailCurve', l.trailCurve * by.spread);
      limit(l, 'strength', l.strength * by.strength); limit(l, 'particleSpread', l.particleSpread * by.spread);
      limit(l, 'particleCount', l.particleCount * by.density); l.seed = turn(l.seed);
    } else if (l.renderMode === 'trail3d') { limit(l, 'trailWidth', l.trailWidth * by.strength); limit(l, 'trailCurve', l.trailCurve * by.spread); }
    else if (l.renderMode === 'surface3d') { limit(l, 'surfaceRadius', l.surfaceRadius * root); l.seed = turn(l.seed); }
    else if (l.renderMode === 'orbit3d') {
      limit(l, 'orbitRadius', Math.max(0.01, l.orbitRadius * by.spread)); limit(l, 'orbitSize', Math.max(0.01, l.orbitSize * root)); limit(l, 'orbitCount', l.orbitCount * by.density);
      l.rotationStart += by.seed % 360; l.rotationEnd += by.seed % 360;
    } else for (const key of ['scaleStart', 'scaleEnd']) l[key] = clamp(l[key] * root, 0, Math.max(5, l[key]));   // a layer that was larger stays as it was
  }
  fitAll(p);
  return readEffect(p);
}
/** Whether chance has a part in the effect: only then has it another variant. */
export const hasChance = effect => effect.layers.some(l => ['burst3d', 'mesh3d', 'surface3d', 'orbit3d'].includes(l.renderMode));

// ---- steps back -------------------------------------------------------------------------------------------------------

export class Steps {
  constructor(value) { this.reset(value); }
  reset(value) { this.values = [structuredClone(value)]; this.at = 0; }
  push(value) {
    if (JSON.stringify(value) === JSON.stringify(this.values[this.at])) return;
    this.values.splice(this.at + 1);
    this.values.push(structuredClone(value));
    if (this.values.length > 100) this.values.shift();
    this.at = this.values.length - 1;
  }
  back() { if (this.at > 0) this.at -= 1; return this.now; }
  on() { if (this.at < this.values.length - 1) this.at += 1; return this.now; }
  /** What stands on this step, for whoever drops a change half-way. */
  get now() { return structuredClone(this.values[this.at]); }
  get canBack() { return this.at > 0; }
  get canOn() { return this.at < this.values.length - 1; }
}
