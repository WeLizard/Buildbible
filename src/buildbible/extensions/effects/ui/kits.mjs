// Layers that belong together: a ready start, a recipe put into the effect, whatever the person has bound. A group is one thing on the scene, on
// the line of time and in the list, and its layers stay layers. A layer says whose it is (``kit``), the effect keeps the name and the size of every
// group (``kits``). What has been mixed in is shown as a group too, but it goes by the rules of admix.mjs. Data only, no page here.
import { boxOf, MATTERS, matterOf } from './admix.mjs';
import { aim } from './aim.mjs';
import { clamp, layersFrom, layersTop, round, topZ, uid } from './effect.mjs';
import { compileFlow, edgesOf, judged } from './flow.mjs';
import { keepingWay } from './follow.mjs';
import { FORMAT } from './format.mjs';
import { endsOf, isCloud } from './keys.mjs';

const N = FORMAT.numbers, NODES = FORMAT.flow.params, MARK = /^mix-[a-z]+-/;
/** The group of a layer: its own, or the matter it was mixed in with. */
export const groupOf = l => l.kit || MARK.exec(l.id)?.[0] || '';
export const ownKit = id => id.startsWith('kit-');

/** What the list and the line of time show, from the nearest: {id, layers} — a layer alone has ``layer``, a group has ``title`` and, if it is mixed in, ``matter``. */
export function rowsOf(effect) {
  const many = new Map(), groups = new Map(), rows = [];
  for (const l of effect.layers) many.set(groupOf(l), (many.get(groupOf(l)) || 0) + 1);
  for (const l of layersTop(effect)) {
    const id = groupOf(l);
    if (!id || many.get(id) < 2) { rows.push({ id: l.id, layer: l, layers: [l] }); continue; }
    if (!groups.has(id)) { const matter = l.kit ? '' : matterOf(l.id), row = { id, title: matter ? MATTERS[matter].title : effect.kits?.[id]?.title || 'Группа', matter, layers: [] }; groups.set(id, row); rows.push(row); }
    groups.get(id).layers.push(l);
  }
  return rows;
}
/** The row that is this thing or holds it. */
export const rowOf = (effect, id) => rowsOf(effect).find(r => r.id === id || r.layers.some(l => l.id === id)) || null;
/** A group by its name; null — it is a layer, or there is none. */
export const groupAt = (effect, id) => { const row = MARK.test(id) || ownKit(id) ? rowsOf(effect).find(r => r.id === id) : null; return row && !row.layer ? row : null; };

/** A group of one is no group, a name without layers is of no use. */
export function tidyKits(effect) {
  const many = new Map();
  for (const l of effect.layers) if (l.kit) many.set(l.kit, (many.get(l.kit) || 0) + 1);
  for (const l of effect.layers) if (l.kit && (many.get(l.kit) < 2 || !effect.kits?.[l.kit])) delete l.kit;
  const left = Object.entries(effect.kits || {}).filter(([id]) => many.get(id) > 1);
  if (left.length) effect.kits = Object.fromEntries(left); else delete effect.kits;
}

// ---- names ------------------------------------------------------------------------------------------------------------------

/** What the names of all these layers begin with: «Огонь: языки», «Огонь: дым» — «Огонь: ». */
function sharedName(layers) {
  const said = /^.{1,70}?: (?=\S)/.exec(layers[0]?.name || '')?.[0] || '';
  return said && layers.every(l => (l.name || '').startsWith(said)) ? said : '';
}
/** The name of a layer under the name of its group. */
export function nameInside(row, l) { const own = `${row.title}: `, said = (l.name || '').startsWith(own) ? own : sharedName(row.layers), rest = (l.name || '').slice(said.length); return said ? rest[0].toUpperCase() + rest.slice(1) : l.name; }
/** «Огонь», and if there is one already — «Огонь 2». */
export function freshTitle(effect, title) {
  const taken = new Set(Object.values(effect.kits || {}).map(k => k.title)), root = title.replace(/ \d+$/, '').slice(0, 76);
  if (!taken.has(title)) return title.slice(0, 80);
  for (let i = 2; ; i += 1) if (!taken.has(`${root} ${i}`)) return `${root} ${i}`;
}
export function renameKit(effect, id, title) {
  const row = groupAt(effect, id), said = row && sharedName(row.layers);
  if (!row || row.matter || !title) return;
  effect.kits[id].title = title;
  if (said) for (const l of row.layers) l.name = `${title}: ${l.name.slice(said.length)}`;
}

// ---- binding, parting, copying --------------------------------------------------------------------------------------------------

/** Makes layers of the effect one group; the answer is its name in the file. ``x``, ``y`` — the point it stands on and grows from: the ground under the middle of a start. */
export function bindKit(effect, layers, title, { size = 1, x = 0, y = 0, flight = null } = {}) {
  const id = `kit-${uid()}`;
  (effect.kits ||= {})[id] = { title: freshTitle(effect, title), size, x, y, ...(flight ? { flight: structuredClone(flight) } : {}) };
  for (const l of layers) l.kit = id;
  return id;
}
export function splitKit(effect, id) { for (const l of effect.layers) if (l.kit === id) delete l.kit; tidyKits(effect); }
/** What may be bound with this row: the nearest of those under it that has not been mixed in. */
export function rowUnder(effect, id) { const rows = rowsOf(effect).filter(r => !matterIn(r)), at = rows.findIndex(r => r.id === id); return at < 0 ? null : rows[at + 1] || null; }
export function joinUnder(effect, id) {
  const one = rowOf(effect, id), next = one && rowUnder(effect, one.id);
  if (!next) return '';
  const lead = one.layer && !next.layer ? next : one, layers = [...one.layers, ...next.layers], told = effect.kits?.[lead.id], room = told ? null : roomTaken(effect, layers);
  for (const l of layers) delete l.kit;
  tidyKits(effect);
  const made = bindKit(effect, layers, told?.title || one.layer?.name || 'Группа', told || (room ? { x: round((room.left + room.right) / 2), y: room.low } : {}));
  settle(effect, farRows(effect));
  return made;
}
const matterIn = r => r.matter || matterOf(r.id);

/** Layers put over those that are here, with names of their own; cues and births among them go on among the copies. The answer: what each is called now. */
function carryIn(effect, layers, cues = []) {
  const ids = new Map(layers.map(l => [l.id, uid()])), from = topZ(effect);
  layers.forEach((l, i) => {
    const one = { ...structuredClone(l), id: ids.get(l.id), z: from + i };
    delete one.kit;
    for (const n of one.flow?.nodes || []) if (n.type === 'born') n.params.layer = ids.get(n.params.layer) || (effect.layers.some(x => x.id === n.params.layer) ? n.params.layer : '');
    effect.layers.push(one);
  });
  const more = cues.filter(c => ids.has(c.from) && ids.has(c.to)).map(c => ({ ...c, from: ids.get(c.from), to: ids.get(c.to) }));
  if (more.length) effect.cues = [...(effect.cues || []), ...more];
  return ids;
}
const byIds = (effect, ids) => { const mine = new Set(ids.values()); return effect.layers.filter(l => mine.has(l.id)); };
/** Another effect over what is here: all of it is one group. The answer is what to hold. */
export function mixIn(effect, other, title = '') {
  if (!effect.layers.length) for (const key of ['keys', 'camera']) if (other[key]) effect[key] = structuredClone(other[key]);   // the movement of the whole goes only with the whole
  effect.duration = Math.max(effect.duration, other.duration);
  const first = !effect.layers.length, ids = carryIn(effect, layersFrom(other), other.cues), came = byIds(effect, ids);
  for (const one of came) {   // what was mixed into the other one is a part of it now
    const was = `was-${uid().replace(/[^a-z0-9]/gi, '').slice(0, 8)}-`;
    for (const n of one.flow?.nodes || []) for (const port of ['id', 'from', 'drive']) if (n[port]) n[port] = n[port].replace(/^mix-/, was);
    if (one.flow) one.flow.output = one.flow.output.replace(/^mix-/, was);
  }
  if (first && other.kits) {   // it is the whole effect: its own groups stay what they were
    for (const l of other.layers) if (l.kit && other.kits[l.kit]) effect.layers.find(x => x.id === ids.get(l.id)).kit = l.kit;
    effect.kits = structuredClone(other.kits);
  } else if (!first && came.length > 1) return bindKit(effect, came, title || 'Группа');
  return ids.get(layersTop(other)[0]?.id) || '';
}
/** A layer or a group once more, over everything. */
export function copyRow(effect, id) {
  const layer = effect.layers.find(l => l.id === id), row = layer ? { layer, layers: [layer] } : groupAt(effect, id);
  if (!row || row.matter) return '';
  const ids = carryIn(effect, [...row.layers].reverse(), effect.cues), came = byIds(effect, ids), { tints } = effect.mixture || {};
  if (tints) for (const [was, now] of ids) if (tints[was]) tints[now] = [...tints[was]];
  if (layer) { came[0].name = `${layer.name || 'Слой'}, копия`; if (layer.kit) came[0].kit = layer.kit; settle(effect, farRows(effect)); return came[0].id; }
  const made = bindKit(effect, came, effect.kits[id].title, effect.kits[id]);
  renameKit(effect, made, effect.kits[made].title);
  return made;
}

// ---- their order ---------------------------------------------------------------------------------------------------------------

const farRows = effect => rowsOf(effect).filter(r => !matterIn(r)).reverse();
/** Lays the layers anew as the rows go, from the farthest. What has been mixed in stays right over the layer it was over. */
function settle(effect, rows) {
  const over = new Map([[null, []]]); let under = null;
  for (const l of layersFrom(effect)) if (matterOf(l.id)) over.get(under).push(l); else over.set(under = l, []);
  [...over.get(null), ...rows.flatMap(r => [...r.layers].reverse()).flatMap(l => [l, ...over.get(l)])].forEach((l, i) => { l.z = i; });
}
/** A layer or a group goes by one towards the viewer (+1) or away (−1); a layer of a group goes inside it. */
export function moveRow(effect, id, by) {
  const layer = effect.layers.find(l => l.id === id), home = layer && rowOf(effect, id);
  if (groupAt(effect, id)?.matter) return false;
  const swap = list => { const at = list.findIndex(x => x.id === id), to = clamp(at + by, 0, list.length - 1); if (at < 0 || at === to) return false; list.splice(to, 0, ...list.splice(at, 1)); return true; };
  if (layer && matterOf(id)) { const order = layersFrom(effect); if (!swap(order)) return false; order.forEach((l, i) => { l.z = i; }); return true; }
  const rows = farRows(effect);
  if (home && !home.layer) { const inside = rows.find(r => r.id === home.id), list = [...inside.layers].reverse(); if (!swap(list)) return false; inside.layers = list.reverse(); } else if (!swap(rows)) return false;
  settle(effect, rows);
  return true;
}
/** Puts a layer or a group where ``target`` stands in the list, which goes on from there. Beside a layer of a group a layer joins it; beside any other row it leaves its own. */
export function placeRow(effect, id, target) {
  const layer = effect.layers.find(l => l.id === id), to = effect.layers.find(l => l.id === target), into = to?.kit && rowOf(effect, target);
  if (id === target || groupAt(effect, id)?.matter || matterOf(target) || !(layer || groupAt(effect, id)) || !(to || groupAt(effect, target))) return false;
  const put = (list, one, at, was = list.indexOf(one)) => { if (was >= 0) list.splice(was, 1); list.splice(at, 0, one); };
  if (layer && matterOf(id)) { const order = layersTop(effect); put(order, layer, order.indexOf(to || groupAt(effect, target).layers[0])); order.reverse().forEach((l, i) => { l.z = i; }); return true; }
  if (into && !into.layer && layer) {
    const rows = rowsOf(effect).filter(r => !matterIn(r)), list = rows.find(r => r.id === into.id).layers, at = list.indexOf(to);
    for (const r of rows) if (r.layers !== list) r.layers = r.layers.filter(l => l !== layer);
    put(list, layer, at); layer.kit = into.id; settle(effect, rows.reverse());
  } else {
    const goal = into && !into.layer ? into.id : target; if (goal === id) return false;
    if (layer) delete layer.kit;
    const rows = rowsOf(effect).filter(r => !matterIn(r)), one = rows.find(r => r.id === id), at = rows.findIndex(r => r.id === goal || r.layers.some(l => groupOf(l) === goal));
    put(rows, one, at); settle(effect, rows.reverse());
  }
  tidyKits(effect);
  return true;
}

// ---- where it stands, how large it is, when it goes -----------------------------------------------------------------------------

/** What in the nodes is a length, a speed or a pull: it grows with the thing. */
const GROWS = { shape: ['size', 'out', 'around'], throw: ['x', 'y', 'z'], wind: ['x', 'y', 'z'], gravity: ['g'], curl: ['power'], turbulence: ['power'], orbit: ['speed', 'pull', 'lift'], attract: ['power', 'near'], chaos: ['size'], block: ['size', 'tall', 'gap'], bolt: ['width'], lamp: ['reach'], web: ['reach', 'width'] };
const SHRINKS = { curl: ['scale'], stretch: ['amount'] };   // how often in a length, how much for a speed
const growing = n => [...(GROWS[n.type] || []), ...(n.type === 'bolt' && n.params.to === 'axis' ? ['x', 'y', 'z'] : [])];
/** The nodes that name a point of the scene and not of the layer. */
const pointsOf = n => (['attract', 'block'].includes(n.type) || (n.type === 'bolt' && n.params.to === 'point') ? { x: 'x', y: 'y', z: 'z' } : n.type === 'floor' ? { y: 'level' } : null);
const within = (n, key, v) => { const [least, most] = edgesOf(NODES[n.type][key]); n.params[key] = round(clamp(v, least, most), 4); };
const SPEEDS = ['emitterRadius', 'particleSpeed', 'gravity'];
const sizesOf = l => (isCloud(l) ? ['particleSize', 'sizeEnd'] : l.renderMode === 'trail3d' ? ['trailWidth'] : l.renderMode === 'surface3d' ? ['surfaceRadius'] : []);
const bends = l => l.renderMode === 'trail3d' || (l.renderMode === 'mesh3d' && l.trailPath !== 'arc');

/** Every place of a layer goes as ``to`` says: {x: v => …, y, z}. */
function replace(l, to) {
  if (l.swell) for (const axis of ['x', 'y']) l.swell[axis] = round(to[axis](l.swell[axis]), 5);
  for (const axis of ['x', 'y']) for (const end of ['Start', 'End']) l[axis + end] = round(to[axis](l[axis + end]));
  for (const k of l.keys || []) for (const axis of ['x', 'y', 'z']) if (k[axis] !== undefined) k[axis] = round(to[axis](k[axis]));
  for (const n of l.flow?.nodes || []) for (const [axis, key] of Object.entries(pointsOf(n) || {})) within(n, key, to[axis](n.params[key]));
}
/** A layer goes so far aside; the way it is carried along stays. Keys know of depth, the numbers of a layer do not. */
export function shiftLayer(l, dx, dy, dz = 0) {
  if (!dx && !dy && !dz) return;
  const keys = l.rides ? l.keys : null; if (keys) delete l.keys;
  replace(l, { x: v => v + dx, y: v => v + dy, z: v => v + dz });
  if (keys) { l.keys = keys; return; }
  if (!dz || l.keys?.some(k => k.z !== undefined) || (l.flow && compileFlow(l.flow).born)) return;
  const first = (l.keys ||= []).find(k => k.at === 0); if (first) first.z = round(dz); else l.keys.unshift({ at: 0, ease: 'smooth', z: round(dz) });
}
/** The places a shot knows go with it. */
const moved = (flight, dx, dy) => { const by = p => ({ x: round(p.x + dx), y: round(p.y + dy), z: p.z }); return { ...flight, from: by(flight.from), to: by(flight.to) }; };
/** ``by`` times as large about the point ``c``; the way of a layer that rides on a body stays as it is. */
export const grow = (l, by, c) => keepingWay(l, one => grown(one, by, c));
/** A cloud of particles grows by its numbers as far as the first of them can go; then it swells as a whole, and that has no end. */
function grown(l, by, c) {
  const s = l.swell;
  if (s) {
    const all = s.by * by; delete l.swell;
    if (all > 1.0001) { l.swell = { by: round(Math.min(all, 1000), 5), x: round((c.x * (1 - by) + by * s.x * (1 - s.by)) / (1 - all), 5), y: round((c.y * (1 - by) + by * s.y * (1 - s.by)) / (1 - all), 5) }; return; }
    const back = 1 / s.by, dx = c.x * (1 - back) + back * s.x * (1 - s.by), dy = c.y * (1 - back) + back * s.y * (1 - s.by);
    replace(l, { x: v => v + dx, y: v => v + dy, z: v => v }); by = all;
  }
  const most = isCloud(l) ? roomOf(l) : Infinity;
  if (by > most) { stretch(l, most, c); const more = by / most; if (more > 1.0001) l.swell = { by: round(Math.min(more, 1000), 5), x: c.x, y: c.y }; } else stretch(l, by, c);
}
function stretch(l, by, c) {
  replace(l, { x: v => c.x + (v - c.x) * by, y: v => c.y + (v - c.y) * by, z: v => v * by });
  const sizes = sizesOf(l), fit = Math.min(by, ...sizes.filter(key => l[key] > 0).map(key => N[key][5] / l[key])), rest = sizes.length ? by / fit : by;   // what a size cannot hold the scale of the layer takes
  for (const key of sizes) l[key] = clamp(l[key] * fit, N[key][4], N[key][5]);
  if (rest !== 1) { for (const key of ['scaleStart', 'scaleEnd']) l[key] *= rest; if (endsOf(l, 'scale')) for (const k of l.keys || []) if (k.scale !== undefined) k.scale = round(Math.min(k.scale * rest, 100)); }
  for (const key of [...(isCloud(l) ? SPEEDS : []), ...(bends(l) ? ['trailCurve'] : [])]) l[key] = clamp(l[key] * by, N[key][4], N[key][5]);
  for (const n of l.flow?.nodes || []) { for (const key of growing(n)) within(n, key, n.params[key] * by); for (const key of SHRINKS[n.type] || []) within(n, key, n.params[key] / by); }
}
/** How many times larger a cloud can be made by its numbers before one of them comes to its limit and the picture falls apart. */
function roomOf(l) {
  let most = Infinity; const ask = (v, [least, high]) => { if (v) most = Math.min(most, v > 0 ? high / v : least / v); };
  for (const key of [...SPEEDS, ...(bends(l) ? ['trailCurve'] : [])]) ask(l[key], N[key].slice(4));
  for (const n of l.flow?.nodes || []) for (const key of growing(n)) ask(n.params[key], edgesOf(NODES[n.type][key]));
  return Math.max(1, most);
}
/** The layers of ``id`` in ``effect`` are made anew of what they were in ``base``, so that a long pull of the hand does not gather errors. */
function anew(effect, base, id, how) {
  const list = base.layers.filter(l => l.kit === id || l.id === id).map(l => structuredClone(l));
  for (const l of list) how(l);
  lay(effect, list);
}
/** Puts these layers in the place of those of the same names. A graph that is the same stays the very same: what was made of it is not made anew. */
export function lay(effect, list) {
  const now = new Map(effect.layers.map(l => [l.id, l]));
  for (const one of list) { const to = now.get(one.id); if (!to) continue; if (JSON.stringify(one.flow) === JSON.stringify(to.flow)) one.flow = to.flow; Object.assign(to, one); for (const key of ['flow', 'swell', 'keys', 'behind', 'hold']) if (!one[key]) delete to[key]; }
}
export function shiftKit(effect, base, id, dx, dy) {
  anew(effect, base, id, l => replace(l, { x: v => v + dx, y: v => v + dy, z: v => v }));
  const was = base.kits?.[id]; if (was) effect.kits[id] = { ...was, x: round(was.x + dx), y: round(was.y + dy), ...(was.flight ? { flight: moved(was.flight, dx, dy) } : {}) };
}
/** Puts a layer or a group, root and all, on a point of the scene. */
export function moveTo(effect, id, { x, y }) {
  const kit = effect.kits?.[id], list = effect.layers.filter(l => l.id === id || l.kit === id), dx = x - (kit?.x ?? 0), dy = y - (kit?.y ?? 0);
  for (const l of list) replace(l, { x: v => v + dx, y: v => v + dy, z: v => v });
  if (kit) Object.assign(kit, { x: round(x), y: round(y) }, kit.flight ? { flight: moved(kit.flight, dx, dy) } : {});
}
/** ``by`` times as large as in ``base``; the point it stands on stays. */
export function growKit(effect, base, id, by) {
  const was = base.kits[id]; anew(effect, base, id, l => grow(l, by, was)); effect.kits[id] = { ...was, size: round(was.size * by) };
  if (!was.flight) return;
  const { to } = was.flight, far = c => round((was[c] || 0) + (to[c] - (was[c] || 0)) * by);   // the blow has gone aside with its size: it comes back to where it is aimed
  effect.kits[id].flight = { ...was.flight, to: { x: far('x'), y: far('y'), z: to.z } }; aim(effect, id, { to });
}
/** All of it goes along the line of time; what is led by a cue goes after the one that leads it. */
export function shiftTime(effect, base, id, by) {
  const led = new Set((effect.cues || []).map(c => c.to)), mine = base.layers.filter(l => l.kit === id && !led.has(l.id));
  if (!mine.length) return;
  const to = clamp(by, -Math.min(...mine.map(l => l.start)), Math.max(0, effect.duration - Math.max(...mine.map(l => l.end))));
  anew(effect, base, id, l => { if (!led.has(l.id)) { l.start = round(l.start + to); l.end = Math.min(effect.duration, round(l.end + to)); } });
}

/** The place a group takes, {left, right, low, high}; null — nothing of it can be seen. Every layer counts by itself: the sparks are in it, the few that fly far are not. */
export function roomTaken(effect, layers) {
  const boxes = judged(layers.filter(l => l.visible)).flatMap(l => {
    const box = boxOf(effect, [l]), bolt = l.flow && compileFlow(l.flow).bolt?.params, ends = bolt?.to === 'point' ? [{ left: bolt.x, right: bolt.x, low: bolt.y, high: bolt.y }] : [];
    return box.empty ? ends : [box, ...ends];
  });
  if (!boxes.length) return null;
  return { left: Math.min(...boxes.map(b => b.left)), right: Math.max(...boxes.map(b => b.right)), low: Math.min(...boxes.map(b => b.low)), high: Math.max(...boxes.map(b => b.high)) };
}
