// What of an animator has to be looked at so that nothing a player may meet is left out: every clip by itself, the middle
// between neighbours of every blend tree, every arrow from several moments of the state it leaves, states the code of the
// game calls by name, and layers over a standing and a going figure. Only the graph is read here; `trial.mjs` plays it.
import { clipsOf, weights } from './graph.mjs';

const PHASES = [0, 0.25, 0.5, 0.75];
const LEAD = 0.15, TAIL = 0.25;  // seconds before a passage and after it: enough to see the feet stand and the joints settle

const says = v => String(Math.round(v * 100) / 100).replace('.', ',');
const key = p => JSON.stringify(Object.entries(p).sort(([a], [b]) => (a < b ? -1 : 1)).map(([k, v]) => [k, Math.round(v * 1e4)]));
const uniq = list => [...new Map(list.map(p => [key(p), p])).values()];
/** `n` of a list, evenly: the first, the last and those between. */
export const spread = (list, n) => (list.length <= n ? list : n < 2 ? list.slice(0, 1) : Array.from({ length: n }, (_, k) => list[Math.round(k * (list.length - 1) / (n - 1))]));

const own = (tree, at) => (tree.blend === 'line' ? { [tree.x]: at } : { [tree.x]: at[0], [tree.y]: at[1] });
/** Two sets of parameters at once, or null when they want one parameter to be two things. */
const both = (a, b) => (Object.keys(a).some(k => k in b && Math.abs(a[k] - b[k]) > 1e-6) ? null : { ...a, ...b });

/** The values of the parameters at which a motion plays one clip of its own. */
export function points(motion) {
  if (!motion?.blend) return [{}];
  if (motion.blend === 'direct') return motion.parts.map(p => Object.fromEntries(motion.parts.map(q => [q.by, q === p ? 1 : 0])));
  return uniq(motion.parts.flatMap(p => points(p.motion).map(q => both(q, own(motion, p.at))).filter(Boolean)));
}

/** Neighbours of a blend tree: in the middle between them these two sound the loudest. */
export function neighbours(tree) {
  const n = tree.parts.length, out = [];
  if (tree.blend === 'direct') return out;
  if (tree.blend === 'line') return tree.parts.slice(1).map((_, i) => [i, i + 1]);
  for (let a = 0; a < n; a += 1) for (let b = a + 1; b < n; b += 1) {
    const [p, q] = [tree.parts[a].at, tree.parts[b].at], w = weights(tree, own(tree, [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2]));
    const least = Math.min(w[a], w[b]);
    if (least > 0.2 && w.every((v, i) => i === a || i === b || v < least)) out.push([a, b]);
  }
  return out;
}

/** The values at which clips sound half and half, with the names of the two. */
export function middles(motion, few = 3) {
  if (!motion?.blend) return [];
  const { parts } = motion, name = m => (m.clip ? m.clip : m.name || 'дерево'), out = [];
  for (const [a, b] of neighbours(motion)) {
    const [p, q] = [parts[a].at, parts[b].at], at = own(motion, motion.blend === 'line' ? (p + q) / 2 : [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2]);
    const inner = uniq([...points(parts[a].motion), ...points(parts[b].motion)]);
    for (const deep of spread(inner, few)) { const params = both(deep, at); if (params) out.push({ params, of: [name(parts[a].motion), name(parts[b].motion)] }); }
  }
  for (const p of parts) for (const m of middles(p.motion, few)) { const params = both(m.params, own(motion, p.at)); if (params) out.push({ ...m, params }); }
  return [...new Map(out.map(m => [key(m.params), m])).values()];
}

const inTree = (motion, seen = new Set()) => { if (motion?.blend) { seen.add(motion.x); if (motion.y) seen.add(motion.y); motion.parts.forEach(p => inTree(p.motion, seen)); } return seen; };

/** Trees whose parameters may be the speed of the figure: [{ x, y } | { x }], and the clips at their points: [{ clip, rate, at }]. */
const HASTE = /^(speed|velocity|move_?speed|speed_?(xz|mag|magnitude|2d))$/i;
export function hastes(graph) {
  const found = new Map(), walk = m => {
    if (!m?.blend) return;
    if (m.blend !== 'direct' && (m.y ? m.blend !== 'line' : HASTE.test(m.x))) {
      const k = `${m.x}|${m.y || ''}`, one = found.get(k) || { x: m.x, y: m.y || null, at: [] };
      found.set(k, one);
      m.parts.forEach(p => { if (p.motion?.clip) one.at.push({ clip: p.motion.clip, rate: p.rate || 1, v: m.y ? p.at : [0, p.at] }); });
    }
    m.parts.forEach(p => walk(p.motion));
  };
  graph.layers[0]?.states.forEach(s => walk(s.motion));
  return [...found.values()].sort((a, b) => Number(Boolean(b.y)) - Number(Boolean(a.y)) || b.at.length - a.at.length);
}

/** A speed that stands in the conditions is the length of the way that stands in a tree of directions: games tell both. The
 *  parameters bound so: { name: [x, y] }. */
export function bonds(graph) {
  const planes = [], walk = m => { if (!m?.blend) return; if (m.y && m.blend !== 'line' && m.blend !== 'direct') planes.push([m.x, m.y]); m.parts.forEach(p => walk(p.motion)); };
  graph.layers.forEach(l => l.states.forEach(s => walk(s.motion)));
  const pairs = uniq2(planes);
  if (pairs.length !== 1) return {};
  return Object.fromEntries(Object.entries(graph.parameters).filter(([k, p]) => p.type === 'float' && !pairs[0].includes(k) && HASTE.test(k)).map(([k]) => [k, pairs[0]]));
}
const uniq2 = list => [...new Map(list.map(p => [p.join('|'), p])).values()];
/** The parameters bound to others, set by them. */
export const bound = (params, ties) => { for (const [k, [x, y]] of Object.entries(ties)) if (!(k in params) && (x in params || y in params)) params[k] = Math.hypot(params[x] || 0, params[y] || 0); return params; };

const meets = (c, v) => (c.is === 'over' ? v > c.value : c.is === 'under' ? v < c.value : c.is === 'is' ? v === c.value : c.is === 'not' ? v !== c.value : c.is === 'yes' ? Boolean(v) : !v);
/** Parameters under which an arrow opens: what its conditions ask, a little over the edge. */
function asked(when) {
  const out = {};
  for (const c of when) out[c.param] = c.is === 'yes' ? 1 : c.is === 'no' ? 0 : c.is === 'over' ? c.value + Math.max(0.02, Math.abs(c.value) * 0.1) : c.is === 'under' ? c.value - Math.max(0.02, Math.abs(c.value) * 0.1) : c.is === 'is' ? c.value : c.value + 1;
  return out;
}

/** The values one parameter takes in the trees of a motion: { name: [least, most] }. */
function reaches(motion) {
  const out = {};
  for (const p of points(motion)) for (const [k, v] of Object.entries(p)) out[k] = k in out ? [Math.min(out[k][0], v), Math.max(out[k][1], v)] : [v, v];
  return out;
}

/** Where the parameters may stand when an arrow opens: `n` places among the points of both states. A point that does not agree with
 *  the arrow is moved to its edge: a figure that slows down passes there, whichever way it goes. Where both states hear one parameter,
 *  it stays within what both of them know: nobody goes over into a stealthy step at the speed of a sprint. An arrow that waits for
 *  nothing but numbers (`edge`) opens as soon as they are there, so it is always at its edge: nobody stands till he is at a run. */
function placesOf(from, to, when, ties, n, edge) {
  const want = asked(when), size = p => Math.hypot(...Object.values(p)), list = [], ends = [reaches(from.motion), reaches(to.motion)];
  const known = p => Object.entries(p).every(([k, v]) => !ends.every(e => k in e) || ends.every(e => v >= e[k][0] - 1e-6 && v <= e[k][1] + 1e-6));
  for (const point of uniq([...points(to.motion), ...points(from.motion)])) {
    if (!known(point)) continue;
    const p = bound({ ...point }, ties);
    const off = when.filter(c => c.param in p && (edge || !meets(c, p[c.param])));
    // a lone clip hears no parameters, and one who stands has no side to move his speed to
    if (!Object.keys(p).length || off.some(c => ties[c.param] && !(p[c.param] > 0))) continue;
    for (const { param } of off) {
      ties[param]?.forEach(k => { p[k] = (p[k] || 0) * want[param] / p[param]; });
      p[param] = want[param];
    }
    list.push({ ...want, ...p });
  }
  return list.length ? spread(uniq(list).sort((a, b) => size(a) - size(b)), n) : [want];
}

/** How the parameters of a case are told: only those a tree of its states reads. */
function told(params, ...states) {
  const names = new Set(states.flatMap(s => [...inTree(s?.motion)]));
  return Object.entries(params).filter(([k]) => names.has(k)).map(([k, v]) => `${k} ${says(v)}`).join(', ');
}

/** From what states a passage out of «any state» is looked at: the one the layer begins with, those with a tree of clips, a couple of the
 *  others — far apart in the list. */
export function anySources(layer, most = 4) {
  if (!layer.any.length) return [];
  const own = layer.states.filter(s => s.motion), home = own.find(s => s.id === layer.first) || own[0], rest = own.filter(s => s !== home), trees = spread(rest.filter(s => s.motion.blend), most - 2);
  return [...new Set([home, ...trees, ...spread(rest.filter(s => !trees.includes(s)), most - 1 - trees.length)])].filter(Boolean);
}
/** A state whose speed a parameter holds at nothing till the code of the game sets it. */
export const stood = (graph, s) => Boolean(s?.speedBy) && Math.abs(Number(graph.parameters[s.speedBy]?.value ?? 1)) < 0.05;

/** Whether a layer takes the feet too: then it is the whole body that plays it, and what goes on below is not seen. */
export const takesFeet = (layer, feet) => !layer.mask || feet.some(f => layer.mask.includes(f));

/**
 * Every case: { kind, title, where, layer, states: [names], params, begins: [{ layer, state, at }], weights: { layer: 1 }, calls: [{ at, layer, state, how }],
 * long: seconds or null (a whole round), watch: [from, to] }. `roundOf(state, params)` — seconds one round of a state takes at its own speed.
 * `fade` — how long the code of the game passes into a state it calls by name; `only` — words, one of which the title must hold;
 * `feet` — names of the foot bones: a layer that takes them is looked at on a figure that stands, no game plays it over a walk.
 */
export function casesOf(graph, roundOf, { fade = 0.2, ties = bonds(graph), only = [], phases = PHASES, feet = [] } = {}) {
  const out = [], base = graph.layers[0], find = (l, id) => l.states.find(s => s.id === id), first = l => find(l, l.first) || l.states[0];
  const add = c => out.push({ weights: {}, calls: [], params: {}, ...c });
  // a state the code has given no speed yet stands still: it is looked at with its own
  const full = (params, ...states) => { const p = bound({ ...params }, ties); for (const s of states) if (stood(graph, s) && !(s.speedBy in p)) p[s.speedBy] = 1; return p; };
  const loops = s => clipsOf(s.motion).some(k => graph.clips?.[k]?.loop !== false);

  graph.layers.forEach((layer, n) => {
    const over = n ? { weights: { [layer.name]: 1 } } : {}, under = n ? [{ layer: 0, state: first(base).id, at: 0 }] : [];
    // blends: only the lowest layer goes over the floor, but any of them may have a tree
    for (const s of layer.states) for (const m of middles(s.motion)) {
      const params = full(m.params, s);
      add({ kind: 'blend', title: `${s.name}: ${m.of.join(' + ')}`, where: told(params, s), layer: n, states: [s.name], params, begins: [...under, { layer: n, state: s.id, at: 0 }], ...over, long: null });
    }
    const passes = (from, to, t, title, how, at, params) => {
      const length = roundOf(from, params), long = how.seconds ?? how.share * length, lead = LEAD;  // before its first frame a clip goes round, or stands if it does not repeat
      add({ kind: t ? 'arrow' : 'call', title, where: [`с ${Math.round(at * 100)} % «${from.name}»`, told(params, from, to)].filter(Boolean).join(', '), layer: n, states: [from.name, to.name], params,
        begins: [...under, { layer: n, state: from.id, at: at - lead / length }], ...over, calls: [{ at: lead, layer: n, state: to.id, how }], long: lead + long + TAIL, watch: [lead - 0.05, lead + long + 0.1] });
    };
    const arrows = [...layer.states.flatMap(from => from.to.map(t => ({ from, t }))), ...anySources(layer).flatMap((from, k) => layer.any.map(t => ({ from, t, any: true, few: k > 0 })))], entered = new Set([layer.first]);
    for (const { from, t, any, few } of arrows) {
      const to = t.to === 'exit' ? first(layer) : find(layer, t.to);
      if (!to || !from || (to === from && !t.itself)) continue;
      entered.add(to.id);
      // a clip that does not go round stands at its end from there on, whatever share its arrow waits for
      const moments = t.exit === null ? (few ? spread(phases, 2) : phases) : t.exit === 'end' ? [Math.max(0.5, 1 - t.seconds / roundOf(from, full({}, from)))] : [loops(from) ? t.exit % 1 || Math.min(1, t.exit) : Math.min(1, t.exit)], edge = t.exit === null && t.when.length > 0 && t.when.every(c => c.is === 'over' || c.is === 'under'), places = placesOf(from, to, t.when, ties, moments.length > 1 ? 3 : 2, edge);
      const list = moments.length > 1 ? moments.map((at, k) => [at, places[k % places.length]]) : places.map(p => [moments[0], p]);
      for (const [at, params] of list) passes(from, to, t, `${any ? `любое (${from.name})` : from.name} → ${to.name}`, { seconds: t.seconds, share: t.share, offset: t.step ? at : t.offset }, at, full(params, from, to));
    }
    // what no arrow leads to is called by the code: from the state the layer begins with and back, half-way and at the end
    const home = first(layer), how = { seconds: fade, offset: 0 };
    for (const s of layer.states) {
      if (entered.has(s.id) || !s.motion || s === home) continue;
      const params = full(points(s.motion)[0] || {}, s, home);
      if (home?.motion) {
        passes(home, s, null, `${home.name} → ${s.name}`, how, 0.3, params);
        const length = roundOf(s, params);
        for (const at of [0.5, Math.max(0.5, 1 - fade / length)]) passes(s, home, null, `${s.name} → ${home.name}`, how, at, params);
      } else if (n) add({ kind: 'call', title: `${layer.name}: ${s.name}`, where: `поверх «${first(base).name}»`, layer: n, states: [s.name], params, begins: [...under, { layer: n, state: s.id, at: 0 }], ...over, long: null });
    }
    // the same layer over a figure that goes
    const goes = n && !takesFeet(layer, feet) ? base.states.find(s => s.motion?.blend) : null, step = goes && spread(points(goes.motion).map(p => full(p, goes)).sort((a, b) => Math.hypot(...Object.values(a)) - Math.hypot(...Object.values(b))), 3)[1];
    if (goes && step) for (const s of layer.states) if (s.motion) add({ kind: 'layer', title: `${s.name} поверх ${goes.name}`, where: told(step, goes), layer: n, states: [s.name, goes.name], params: full(step, s),
      begins: [{ layer: 0, state: goes.id, at: 0 }, { layer: n, state: s.id, at: 0 }], ...over, long: null });
  });
  const words = only.map(w => w.toLowerCase());
  return words.length ? out.filter(c => [c.title, ...c.states, graph.layers[c.layer].name].some(t => words.some(w => t.toLowerCase().includes(w)))) : out;
}

/** A case an agent has written himself: [{ at, set: { name: value }, state, layer, fade, weight }] in the order of time. */
export function ownCase(graph, { title = 'Свой сценарий', steps = [], seconds = 0 } = {}) {
  if (!Array.isArray(steps) || !steps.length) throw new Error('script.steps — список шагов по времени: [{"at": 0, "set": {"Speed": 1.4}}, {"at": 1.2, "state": "jump", "fade": 0.15}]');
  const layerOf = s => { if (s.layer === undefined) return 0; const n = typeof s.layer === 'number' ? s.layer : graph.layers.findIndex(l => l.name === s.layer); if (!graph.layers[n]) throw new Error(`в аниматоре нет слоя «${s.layer}»; есть: ${graph.layers.map(l => l.name).join(', ')}`); return n; };
  const list = steps.map(s => {
    const layer = layerOf(s), at = Number(s.at) || 0;
    if (s.state !== undefined && !graph.layers[layer].states.some(x => x.name === s.state)) throw new Error(`в слое «${graph.layers[layer].name}» нет состояния «${s.state}»`);
    for (const k of Object.keys(s.set || {})) if (!(k in graph.parameters)) throw new Error(`в аниматоре нет параметра «${k}»; есть: ${Object.keys(graph.parameters).join(', ')}`);
    return { at, layer, set: s.set || null, state: s.state, how: { seconds: Number(s.fade ?? 0.2), offset: Number(s.offset) || 0 }, weight: s.weight };
  }).sort((a, b) => a.at - b.at);
  return { kind: 'script', title, where: '', layer: 0, states: [...new Set(list.map(s => s.state).filter(Boolean))], params: {}, begins: [], weights: {}, steps: list, long: Math.min(120, seconds || list.at(-1).at + 2), auto: true };
}
