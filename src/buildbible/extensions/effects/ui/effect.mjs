// An effect as data: reading a file of any version, changing a value of a layer, going back. Nothing here draws or touches the page.
import { settings } from './atlas.mjs';
import { resolveCues, validateCues } from './cues.mjs';
import { edgesOf, spec, validateBirths, validateFlow } from './flow.mjs';
import { FORMAT } from './format.mjs';
import { CAMERA, LAYER, readKeys, stretchKeys } from './keys.mjs';

export const N = FORMAT.numbers, SPAN = FORMAT.limits.span, NAME = /^([a-z0-9_-]{1,40})\.vfx\/1\.([0-6])$/;
export const DRAWN = new Set(FORMAT.drawn);   // what is drawn by a formula and needs no picture
export const OWN_FAMILY = 'buildbible';
export const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
export const isDrawn = l => DRAWN.has(l.renderMode);
export const countOf = l => (l.renderMode === 'orbit3d' ? 'orbitCount' : ['burst3d', 'mesh3d'].includes(l.renderMode) ? 'particleCount' : '');   // the value that says how many bodies a layer has
/** The limit of particles as a person reads it. */
export const MOST_SEEN = FORMAT.limits.instances.toLocaleString('ru-RU');
export const instances = l => (countOf(l) ? l[countOf(l)] : 1);
export const particles = effect => effect.layers.reduce((n, l) => n + instances(l), 0);
const WIDE = FORMAT.wide, LARGE = FORMAT.large;
/** Whether an effect has something the players of version 1.4 do not know: many particles, the living looks, the new nodes. They read
 *  every value of every layer, those that its own kind does not use too. */
export const isWide = effect => effect.stage?.light !== undefined || particles(effect) > WIDE.instances || effect.layers.some(l => l.particleCount > WIDE.particles ||
  WIDE.looks.includes(l.burstShape) || WIDE.bodies.includes(l.meshShape) || l.flow?.nodes.some(n => WIDE.nodes.includes(n.type)));
/** A number of a node that older players take for a mistake. */
const beyond = n => Object.entries(spec.params[n.type]).some(([key, range]) => Array.isArray(range) && range.length > 3 && (n.params[key] < range[0] || n.params[key] > range[1]));
/** Whether an effect goes beyond what the players of version 1.5 bear: so many particles that only the video card can count them, a long life, a great graph, its new nodes and looks, keys, a camera. */
export const isLarge = effect => Boolean(effect.keys || effect.camera) || effect.layers.some(l => l.keys || l.foot || l.swell || l.blow || l.phase === 'flight') || particles(effect) > LARGE.instances || effect.duration > LARGE.duration || effect.layers.some(l => l.particleCount > LARGE.particles || l.particleLife > LARGE.life ||
  l.emissionDuration > LARGE.life || l.flow?.nodes.length > LARGE.nodes || LARGE.looks.includes(l.burstShape) || l.flow?.nodes.some(n => LARGE.news.includes(n.type) || beyond(n)));
/** The nodes that draw between particles know them all at once: with them a layer has no more than the processor can bear. */
export const mostOf = l => (l.flow?.nodes.some(n => n.enabled && LARGE.without.includes(n.type)) ? LARGE.particles : N.particleCount[5]);
/** The format a file is written in: the oldest version that holds all of the effect, so that an older player opens what it can play. */
export const schemaOf = (family, effect = null) => `${family || OWN_FAMILY}.vfx/1.${!effect ? FORMAT.version : isLarge(effect) ? LARGE.version : isWide(effect) ? WIDE.version : FORMAT.version}`;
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
  if (l.particleCount > mostOf(l)) refuse(`с «Хвостом», «Нитями» или «Разрядом» — до ${LARGE.particles} частиц`);
  if (l.keys !== undefined) { l.keys = readKeys(l.keys, LAYER, `Слой «${called}»`); if (!l.keys.length) delete l.keys; }
  if (l.behind !== undefined && typeof l.behind !== 'boolean') refuse('behind — да или нет');
  if (!l.behind || !l.keys) delete l.behind;
  if (l.hold !== undefined && !(typeof l.hold === 'number' && l.hold >= 0 && l.hold <= 1)) refuse('hold — от 0 до 1');
  if (!l.hold || !l.behind) delete l.hold;
  if (l.rides !== undefined && (typeof l.rides !== 'string' || l.rides.length > 120)) refuse('rides — имя кости');
  if (!l.rides || !l.keys?.some(k => ['x', 'y', 'z'].some(c => k[c] !== undefined))) delete l.rides;   // the way of the body is gone
  if (l.blow !== undefined && !(typeof l.blow === 'number' && Math.abs(l.blow) <= 400)) refuse('blow — от -400 до 400');
  if (!l.blow || !['burst3d', 'mesh3d'].includes(l.renderMode)) delete l.blow;
  if (l.foot !== undefined && typeof l.foot !== 'boolean') refuse('foot — да или нет');
  if (!l.foot) delete l.foot;
  if (l.swell !== undefined) {   // the whole cloud so many times larger than its numbers say, about a point
    const s = l.swell; if (!object(s) || ![s.by, s.x, s.y].every(Number.isFinite) || !(s.by >= 1 && s.by <= 1000)) refuse('swell — размер от 1 до 1000 и точка x, y');
    if (s.by === 1 || !['burst3d', 'mesh3d'].includes(l.renderMode)) delete l.swell; else l.swell = { by: s.by, x: s.x, y: s.y };
  }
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

/** From where to where a group is thrown (aim.mjs). */
function readFlight(said) {
  const wrong = () => { throw new Error('Полёт группы: нужны точки «откуда» и «куда» и дуга'); }, within = (v, otherwise, least, most) => { const n = v === undefined ? otherwise : v; if (typeof n !== 'number' || !(n >= least && n <= most)) wrong(); return n; };
  const point = p => { if (!object(p)) wrong(); return Object.fromEntries(['x', 'y', 'z'].map(c => [c, within(p[c], 0, -400, 400)])); };
  if (!object(said)) wrong();
  const shots = within(said.shots, 1, 1, 60), more = shots > 1 ? { shots, pause: within(said.pause, 0.1, 0.02, 3), spread: within(said.spread, 0, 0, 10) } : {}; if (!Number.isInteger(shots)) wrong();
  return { from: point(said.from), to: point(said.to), arc: within(said.arc, 0, -50, 50), ...more };
}
/** Layers that belong together (kits.mjs): the names and the sizes of the groups. A layer of a group nobody has heard of stands alone. */
function readKits(p) {
  const wrong = () => { throw new Error('Группы слоёв: у группы нужны название и размер'); }, kits = {};
  if (p.kits !== undefined && !object(p.kits)) wrong();
  for (const l of p.layers) {
    if (l.kit === undefined) continue;
    const said = typeof l.kit === 'string' && /^kit-/.test(l.kit) && p.kits?.[l.kit];
    if (!said) { delete l.kit; continue; }
    if (typeof said.title !== 'string' || !said.title.trim() || said.title.length > 80 || !(finite(said.size, 1, 'Размер группы') > 0)) wrong();
    kits[l.kit] = { title: said.title, size: said.size ?? 1, x: finite(said.x, 0, 'Опора группы'), y: finite(said.y, 0, 'Опора группы'), ...(said.flight === undefined ? {} : { flight: readFlight(said.flight) }) };
  }
  if (Object.keys(kits).length) p.kits = kits; else delete p.kits;
}

/** A file of an effect, any family and any version from 1.0 on, made whole and brought to the newest version. Unknown fields stay. */
export function readEffect(source) {
  const said = object(source) && NAME.exec(source.schema || '');
  if (!said) throw new Error('Это не файл эффекта: нужен формат «….vfx/1.0» — «….vfx/1.6»');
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
  if (particles(p) > FORMAT.limits.instances) throw new Error(`В эффекте больше ${MOST_SEEN} частиц`);
  if (p.keys !== undefined) { p.keys = readKeys(p.keys, LAYER, 'Весь эффект'); if (!p.keys.length) delete p.keys; }
  if (p.camera !== undefined) { if (!object(p.camera)) throw new Error('Камера: здесь должны быть поля'); p.camera = { keys: readKeys(p.camera.keys ?? [], CAMERA, 'Камера') }; if (!p.camera.keys.length) delete p.camera.keys; }
  if (p.loop !== undefined && typeof p.loop !== 'boolean') throw new Error('loop — да или нет');
  if (!p.loop) delete p.loop;
  if (p.mixture !== undefined) p.mixture = readMixture(p.mixture, ids);
  readKits(p);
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
 *  Words about it when something had to be held back, else ''; an error when nothing is left. */
export function fitLayer(effect, id) {
  if (effect.layers.length > FORMAT.limits.layers) throw new Error(`Слоёв в эффекте — до ${FORMAT.limits.layers}`);
  let said = '';
  for (const l of effect.layers) if (l.particleCount > mostOf(l)) { l.particleCount = mostOf(l); said = `С «Хвостом», «Нитями» или «Разрядом» в слое — до ${LARGE.particles} частиц: стало столько`; }
  const over = particles(effect) - FORMAT.limits.instances, l = effect.layers.find(x => x.id === id), key = l && countOf(l);
  if (over <= 0) return said;
  if (!key || l[key] <= over) throw new Error(`В эффекте уже ${MOST_SEEN} частиц — больше не поместится`);
  l[key] -= over;
  return `Частиц во всём эффекте — до ${MOST_SEEN}: в этот слой поместилось меньше`;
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
  const more = { burst3d: { burstShape: 'glow', blend: 'additive', tint: '#ffd9a0', particleCount: 40, particleSpeed: 1.2, particleSpread: 180, particleSize: 0.18, gravity: 0, drag: 1, spin: 0, emissionDuration: round(Math.min(5, effect.duration * 0.5)) }, trail3d: { xStart: -1.5, xEnd: 1.5 }, surface3d: { tint: '#ed592e', fadeOut: 0 } }[mode] || {};
  return readLayer({ id: uid(), name: words, asset: '', renderMode: mode, start: 0, end: effect.duration, fadeOut: 0.1, z: topZ(effect), ...more }, effect.duration, 0);
}
/** Particles born of a layer that is gone or has no particles any more wait for another one to be named. Such a graph is a new one: what was
 *  made of the old graph (flow.mjs keeps it by the graph itself) is of no use to it. */
export function freeBirths(effect) {
  const clouds = new Set(effect.layers.filter(l => countOf(l) === 'particleCount').map(l => l.id));
  const lost = n => n.type === 'born' && n.params.layer && !clouds.has(n.params.layer);
  for (const l of effect.layers) if (l.flow?.nodes.some(lost)) l.flow = { ...l.flow, nodes: l.flow.nodes.map(n => (lost(n) ? { ...n, params: { ...n.params, layer: '' } } : n)) };
}
export const topZ = effect => (effect.layers.length ? Math.max(...effect.layers.map(l => l.z)) + 1 : 0);
// ---- four sliders for the whole effect ------------------------------------------------------------------------------

export const PLAIN = { strength: 1, spread: 1, density: 1, duration: 1, seed: 0 };
/** The effect stronger, wider, denser, longer: always counted from ``base``, the effect as it was before the sliders were touched. */
export function tuned(base, by) {
  const p = structuredClone(base), limit = (l, key, value) => { const [, , step, , least, most] = N[key], v = step === 1 ? Math.round(value) : value; l[key] = clamp(v, least ?? -Infinity, most ?? Infinity); };
  p.duration = Math.min(FORMAT.limits.duration[1], Math.max(FORMAT.limits.duration[0], base.duration * clamp(by.duration, 0.25, 2.5)));
  const ratio = p.duration / base.duration, root = Math.sqrt(by.strength), turn = seed => (seed + by.seed) % 100001;
  for (const link of p.cues || []) link.delay *= ratio;
  for (const one of [p, ...p.layers, ...(p.camera ? [p.camera] : [])]) stretchKeys(one, ratio);
  for (const l of p.layers) {
    for (const key of ['start', 'end', 'fadeIn', 'fadeOut']) l[key] *= ratio;
    for (const key of ['particleLife', 'emissionDuration', 'trailLength', 'surfaceGrowth']) limit(l, key, l[key] * ratio);
    l.start = Math.min(l.start, p.duration - SPAN);
    l.end = Math.min(p.duration, Math.max(l.start + SPAN, l.end));
    if (['burst3d', 'mesh3d'].includes(l.renderMode)) {
      if (l.renderMode === 'mesh3d' && l.trailPath !== 'arc') limit(l, 'trailCurve', l.trailCurve * by.spread);
      limit(l, 'strength', l.strength * by.strength); limit(l, 'particleSpread', l.particleSpread * by.spread);
      limit(l, 'particleCount', Math.min(mostOf(l), l.particleCount * by.density)); l.seed = turn(l.seed);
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
  /** The step itself, only to look at: it is the same object as long as nothing is committed. */
  get still() { return this.values[this.at]; }
  /** What stands on this step, for whoever drops a change half-way. */
  get now() { return structuredClone(this.values[this.at]); }
  get canBack() { return this.at > 0; }
  get canOn() { return this.at < this.values.length - 1; }
}
