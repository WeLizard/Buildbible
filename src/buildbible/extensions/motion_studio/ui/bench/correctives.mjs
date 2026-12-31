// Shapes that nobody pulls: they set themselves. A lid half closed is not the middle between open and shut; a smile over
// an open mouth tears the corner; a knee bent to the end loses its volume. Sculptors make a shape for each of these places,
// and it has to go with what it corrects:
//   on the way   — «Blink_L_50»: a lid at the half of its way. Some models keep there the lid itself as it stands then,
//                  others only what has to be added to the half of the whole way; the shape itself tells which it is;
//   together     — «CORR_jawOpen_mouthFunnel», «browInnerUp+eyeBlinkLeft»: two shapes at once (combo shapes);
//   by a joint   — «Corr_Knee_90_L», «pJCMThighFwd_57_L»: a bone turned so far (joint controlled morphs).
// The model says it by the names of its shapes. When there is a file of rules beside the model (`correctives_<model>.json`),
// the engine goes by that file, so here it is the whole law and names are not guessed. three.js comes from the caller.
import { ARKIT, common, shapeKey, visemesIn } from './facelang.mjs';
import { shapeTitle } from './faces.mjs';

const RAD = Math.PI / 180;
const bare = s => String(s).toLowerCase().replace(/[^a-z]/g, '');

// ---- what a name says --------------------------------------------------------------------------------------------

const SIGN = /^(?:p?jcm|p?mcm|correctives?|corrections?|corr|combo|cbs|fix)(?=[_.\-A-Z\s])[_.\-\s]?/i, NOISE = /(?:^|[_.\-\s])(?:correctives?|corrections?|corr|overlap|combo|fix|jcm)(?=$|[_.\-\s])/gi;
const NUMBER = /[_.\-\s](\d{2,3})(?=$|[_.\-\s])/, SIDE = /(?:[_.\-\s](L|R|Left|Right)|(?<=[a-z\d])(Left|Right))$/;
// short words sculptors write for the common shapes in the name of a combination
const SHORT = { blink: 'eyeBlink', squint: 'eyeSquint', wide: 'eyeWide', lookup: 'eyeLookUp', lookdown: 'eyeLookDown', smile: 'mouthSmile', frown: 'mouthFrown', stretch: 'mouthStretch', dimple: 'mouthDimple', sneer: 'noseSneer', press: 'mouthPress',
  upperup: 'mouthUpperUp', lowerdown: 'mouthLowerDown', cheek: 'cheekSquint', funnel: 'mouthFunnel', pucker: 'mouthPucker', jaw: 'jawOpen', open: 'jawOpen', close: 'mouthClose', puff: 'cheekPuff', tongue: 'tongueOut' };
const STEMS = [...new Set(ARKIT.map(n => n.replace(/(Left|Right)$/, '')))].filter(n => !/^(jaw|mouth)$/.test(n)).map(n => [bare(n), n]);  // «jawLeft» is a way, not a half

/** «squintBlink», left → [«eyeSquintLeft», «eyeBlinkLeft»]: the words of a name that are shapes of the model, or null when it
 *  says anything else besides. Every item is a list: a shape of both halves with no side named is both of them. */
export function shapesIn(text, side, has) {
  const words = [...ARKIT.map(n => [bare(n), [n]]), ...STEMS.filter(([, n]) => !ARKIT.includes(n)).map(([w, n]) => [w, side ? [n + side] : [`${n}Left`, `${n}Right`]]),
    ...Object.entries(SHORT).map(([w, n]) => [w, ARKIT.includes(n) ? [n] : side ? [n + side] : [`${n}Left`, `${n}Right`]]),
    ...Object.entries(SHORT).filter(([, n]) => !ARKIT.includes(n)).flatMap(([w, n]) => ['Left', 'Right'].map(s => [w + s.toLowerCase(), [n + s]]))].filter(([, list]) => list.every(has)).sort((a, b) => b[0].length - a[0].length);
  const read = left => {
    if (!left) return [];
    for (const [w, list] of words) if (left.startsWith(w)) { const more = read(left.slice(w.length)); if (more) return [list, ...more]; }
    return null;
  };
  const found = read(bare(text)), own = found && [...new Map(found.map(l => [l.join(), l])).values()];
  return own?.length ? own : null;
}

const JOINTS = [[/thigh|upleg|upperleg|hip/, 'leg', 'upper', 'бедро'], [/shin|knee|calf|lowerleg/, 'leg', 'lower', 'колено'], [/foot|ankle/, 'leg', 'end', 'стопа'],
  [/forearm|elbow|lowerarm/, 'arm', 'lower', 'локоть'], [/shldr|shoulder|upperarm/, 'arm', 'upper', 'плечо'], [/hand|wrist/, 'arm', 'end', 'кисть'], [/spine|abdomen|waist|chest|torso/, '', 'spine', 'корпус'], [/neck/, '', 'neck', 'шея']];
const WAYS = [[/fwd|forward|front/, 'fwd', 'вперёд'], [/back|bwd|bkwd/, 'back', 'назад'], [/up/, 'up', 'вверх'], [/down|dwn/, 'down', 'вниз'], [/out|side|abd/, 'out', 'в сторону'], [/bend|flex$/, '', '']];
/** «ThighFwd» → { joint, way, words } or null. A joint that may bend several ways and is not told which is not guessed. */
export function jointIn(text) {
  const s = String(text).toLowerCase(), j = JOINTS.find(([re]) => re.test(s));
  if (!j) return null;
  const rest = s.replace(j[0], ''), w = WAYS.find(([re]) => re.test(rest)), hinge = j[2] === 'lower';
  if (/[a-z]{2,}/.test(rest.replace(w?.[0] || '', '')) || (!hinge && !w?.[1])) return null;
  return { limb: j[1], part: j[2], way: hinge ? '' : w[1], words: `${j[3]}${hinge ? '' : ` ${w[2]}`}` };
}

/** The rules the names of a model tell: [{ name, kind: 'way'|'both'|'joint', … }] and the names that look like a corrective
 *  but say nothing that can be done. */
export function readNames(names) {
  const all = new Set(names), said = new Set(visemesIn(names).values()), keys = new Map(), rules = [], unknown = [];
  for (const n of names) if (!keys.has(shapeKey(n))) keys.set(shapeKey(n), n);
  const has = n => keys.has(shapeKey(n));
  for (const name of names) {
    if (said.has(name) || (common(name) && !SIGN.test(name))) continue;
    const signed = SIGN.test(name) || NOISE.test(name); NOISE.lastIndex = 0;
    let own = name.replace(/^.*[.:](?=[A-Za-z]{3})/, '').replace(SIGN, '');
    const at = NUMBER.exec(own);
    if (at) own = own.slice(0, at.index) + own.slice(at.index + at[0].length);
    own = own.replace(NOISE, '').replace(/^[_.\-\s]+|[_.\-\s]+$/g, '');
    const side = SIDE.exec(own), half = side ? (/^l/i.test(side[1] || side[2]) ? 'Left' : 'Right') : '', body = side ? own.slice(0, side.index) : own, num = at ? Number(at[1]) : 0;
    const joint = jointIn(body);
    if (joint && (signed || at) && (half || !joint.limb)) { rules.push({ name, kind: 'joint', ...joint, side: half, at: num || 90 }); continue; }
    const whole = own !== name && (all.has(own) ? own : keys.get(shapeKey(own)));
    if (at && whole && whole !== name) { rules.push({ name, kind: 'way', of: whole, at: num > 100 ? num / 1000 : num / 100 }); continue; }
    const together = (signed || /[_.+*\-\s]|[a-z][A-Z]/.test(own)) && !at ? shapesIn(body, half, has) : null;
    if (together?.length > 1) { rules.push({ name, kind: 'both', of: together.map(list => list.map(n => keys.get(shapeKey(n)))) }); continue; }
    if (signed) unknown.push(name);
  }
  return { rules, unknown };
}

/** Rows of the same shape or joint stand one after another: each grows from the one before it and gives way to the next.
 *  → [{ …rule, x: [from, at, to?] }] */
export function rows(rules) {
  const groups = new Map(), key = r => (r.kind === 'way' ? `w:${r.of}` : r.kind === 'joint' ? `j:${r.limb}${r.part}${r.way}${r.side}` : null);
  for (const r of rules) if (key(r)) groups.set(key(r), [...(groups.get(key(r)) || []), r]);
  for (const list of groups.values()) {
    list.sort((a, b) => a.at - b.at);
    for (let k = list.length - 1; k > 0; k -= 1) if (list[k].at === list[k - 1].at) list.splice(k, 1)[0].twin = list[k - 1].name;  // the same place twice would correct it twice
    list.forEach((r, k) => {
      const to = list[k + 1]?.at ?? (r.kind === 'way' && r.at < 1 ? 1 : null), from = list[k - 1]?.at ?? 0;
      Object.assign(r, to === null ? { x: [from, r.at], y: [0, 1] } : { x: [from, r.at, to], y: [0, 1, 0] });
    });
  }
  return rules;
}

export function table(x, y, v) {
  if (v <= x[0]) return y[0];
  for (let i = 1; i < x.length; i += 1) if (v <= x[i]) return x[i] > x[i - 1] ? y[i - 1] + (y[i] - y[i - 1]) * (v - x[i - 1]) / (x[i] - x[i - 1]) : y[i];
  return y[y.length - 1];
}

/** How much of the whole way is already in a shape that stands on it: about its own place on the way — it is the lid itself
 *  (`whole`), about nothing — a small addition to the way. */
export function shareOfWay(mesh, step, main) {
  const { morphAttributes, attributes, morphTargetsRelative } = mesh.geometry, a = morphAttributes.position?.[step], b = morphAttributes.position?.[main], rest = attributes.position;
  if (!a || !b) return 0;
  let both = 0, own = 0;
  for (let i = 0; i < a.count; i += 1) for (const get of ['getX', 'getY', 'getZ']) {
    const r = morphTargetsRelative ? 0 : rest[get](i), way = b[get](i) - r;
    both += (a[get](i) - r) * way; own += way * way;
  }
  return own ? both / own : 0;
}

// ---- what a rule does on a figure ----------------------------------------------------------------------------------

// The file of rules speaks of bones in the axes of Blender (Z up), the scene in the axes of glTF (Y up).
const toB = (T, q) => new T.Quaternion(q.x, -q.z, q.y, q.w);
const fromB = (T, [x, y, z]) => new T.Vector3(x, z, -y);
const quat = (T, [w, x, y, z]) => new T.Quaternion(x, y, z, w);  // the order Blender writes them in

/** How far one bone is turned from another against the rest pose: D(a)⁻¹·D(b). */
function between(T, perf, a, b) {
  const D = i => perf.turnOf(i);
  return a >= 0 ? D(a).invert().multiply(D(b)) : D(b);
}

/** One input of a rule from the file, as a function of the figure as it stands now. Null when the figure has no such bone or shape. */
function inputOf(T, perf, i, params) {
  const bone = n => (n ? perf.byName.get(n) ?? -1 : -1), a = bone(i.a), b = bone(i.b), c = bone(i.c), at = n => perf.bones[n].getWorldPosition(new T.Vector3());
  if (i.type === 'shape') {
    const s = (perf.shapes.get(i.name) || perf.shapesOf(i.name))[0];
    return s ? () => s.mesh.morphTargetInfluences[s.index] : null;
  }
  if (i.type === 'param') return () => Number(params[i.name] ?? 0);
  if (i.type === 'angle' && a >= 0 && b >= 0) {
    const ra = quat(T, i.a_rest).invert(), rb = quat(T, i.b_rest);
    return () => { const q = ra.clone().multiply(toB(T, between(T, perf, a, b))).multiply(rb).normalize(); return 2 * Math.acos(Math.min(1, Math.abs(q.w))); };
  }
  if (i.type === 'elevation' && a >= 0 && b >= 0) return () => { const d = at(a).sub(at(b)); return Math.asin(Math.min(1, Math.max(-1, d.y / (d.length() || 1)))); };
  if (i.type === 'distance' && a >= 0 && b >= 0) return () => at(a).distanceTo(at(b));
  if (i.type === 'flex' && a >= 0 && b >= 0 && c >= 0) {
    const fwd = fromB(T, i.a_fwd), down = fromB(T, i.a_down);
    return () => { const d = at(c).sub(at(b)).applyQuaternion(perf.turnOf(a).invert()); return Math.atan2(d.dot(fwd), d.dot(down)); };
  }
  if (i.type === 'swing' && b >= 0) {
    const r = quat(T, i.b_rest), ri = r.clone().invert();
    return () => {
      const { x, y, z, w } = ri.clone().multiply(toB(T, between(T, perf, a, b))).multiply(r).normalize(), n = Math.hypot(w, y), half = v => 2 * Math.asin(Math.min(1, Math.max(-1, v)));
      if (n < 1e-9) return 0;
      const s = Math.sign(w) || 1;
      return i.cx * half(s * (x * w + z * y) / n * s) + i.cz * half((z * w - x * y) / n);
    };
  }
  return null;
}

/** A rule of the file as { name, value() }. */
function fromFile(T, perf, rule, params) {
  const inputs = (rule.inputs || [rule.input]).filter(Boolean).map(i => inputOf(T, perf, i, params)), on = (list, v) => (list || []).includes(Math.round(v));
  if (!inputs.length || inputs.some(i => !i)) return null;
  const value = { table: () => table(rule.x, rule.y, inputs[0]()), lin2: () => Math.max(0, rule.k[0] * inputs[0]() + rule.k[1] * inputs[1]()), product: () => inputs.reduce((p, i) => p * i(), 1),
    eq: () => (on(rule.on, inputs[0]()) ? 1 : 0), eqall: () => (on(rule.on, inputs[0]()) && on(rule.on1, inputs[1]()) ? 1 : 0) }[rule.kind];
  const min = rule.vmin ?? 0, max = rule.vmax ?? 1;
  return value ? () => Math.min(max, Math.max(min, value())) : null;
}

/** The bones a joint of a name is about: { a: what it turns against, b: what turns, c: where it points }. */
function jointOf(perf, { limb, part, side }) {
  const s = side === 'Left' ? 'L' : 'R', l = perf.rig.limbs[limb + s], child = i => perf.parentOf.findIndex(p => p === i);
  if (limb) {
    if (!l) return null;
    if (part === 'upper') return { a: perf.parentOf[l.upper], b: l.upper, c: l.lower };
    if (part === 'lower') return { a: l.upper, b: l.lower, c: l.end };
    const c = l.toe >= 0 ? l.toe : perf.rig.fingers[s]?.middle?.[0] ?? child(l.end);
    return c >= 0 ? { a: l.lower, b: l.end, c } : null;
  }
  const own = (perf.rig.parts.find(p => p.id === (part === 'neck' ? 'head' : 'torso'))?.bones || []).filter(i => perf.parentOf[i] >= 0), b = own[0], c = own[own.length - 1];
  return own.length > 1 && b !== c ? { a: perf.parentOf[b], b, c } : null;
}

/** How far the joint of a rule is turned the way it says, degrees. */
function turnOfJoint(T, perf, rule) {
  const j = jointOf(perf, rule);
  if (!j) return null;
  if (!rule.way) return () => { const q = between(T, perf, j.a, j.b); return 2 * Math.acos(Math.min(1, Math.abs(q.w))) / RAD; };
  const rest = perf.restWorld[j.c].clone().sub(perf.restWorld[j.b]).normalize(), up = new T.Vector3(0, 1, 0), aside = up.clone().cross(perf.front);  // to the left of the figure
  const way = { fwd: perf.front.clone(), back: perf.front.clone().negate(), up, down: up.clone().negate(), out: aside.multiplyScalar(rule.side === 'Right' ? -1 : 1) }[rule.way];
  way.addScaledVector(rest, -way.dot(rest));
  if (way.length() < 0.2) return null;  // it already points there
  way.normalize();
  return () => { const d = rest.clone().applyQuaternion(between(T, perf, j.a, j.b)); return Math.max(0, Math.atan2(d.dot(way), d.dot(rest)) / RAD); };
}

/** The rule in words: what the shape goes with. */
export function ruleTitle(r) {
  if (r.kind === 'way') return `${shapeTitle(r.of)} — на ${Math.round(r.at * 100)} %`;
  if (r.kind === 'both') return r.of.map(list => shapeTitle(list[0]).replace(list.length > 1 ? /, (лево|право)$/ : /$^/, '')).join(' + ');
  if (r.kind === 'joint') return `${r.words[0].toUpperCase()}${r.words.slice(1)}${r.side ? `, ${r.side === 'Left' ? 'лево' : 'право'}` : ''} — ${r.at}°`;
  return r.expr || 'по правилу модели';
}

/**
 * Everything on this figure that sets itself. `file`: the rules of the model, `{ rules, params }`, or null.
 * → { shapes: name → rule, list: [{ name, title, by: 'file'|'name' }], unknown: [names], params, apply() }
 * A shape the clip, the hand or the face track has already set stays as it was set.
 */
export function correctives(T, perf, file = null) {
  const shapes = new Map(), acts = [], ways = new Map(), params = { ...(file?.params || {}) }, lost = [];
  for (const list of perf.shapes.values()) for (const s of list) delete s.asked;
  const add = (name, rule, value) => { shapes.set(name, rule); if (value) acts.push({ list: perf.shapes.get(name), value }); };
  for (const rule of file?.rules || []) {
    if (!perf.shapes.has(rule.name) || shapes.has(rule.name)) continue;
    const value = fromFile(T, perf, rule, params);
    if (value) add(rule.name, { ...rule, by: 'file', title: ruleTitle({ expr: rule.expr }) }, value); else lost.push(rule.name);
  }
  const read = readNames([...perf.shapes.keys()]), first = n => perf.shapes.get(n)[0];
  // the ones that say «corrective» go first: beside them older shapes of the same place are often left in a file
  for (const rule of rows(read.rules.sort((a, b) => SIGN.test(b.name) + /correct/i.test(b.name) - SIGN.test(a.name) - /correct/i.test(a.name)))) {
    if (file || rule.twin) { if (!shapes.has(rule.name)) lost.push(rule.name); continue; }
    const of = n => { const s = first(n); return () => s.asked ?? s.mesh.morphTargetInfluences[s.index]; }, own = { ...rule, by: 'name', title: ruleTitle(rule) };
    if (rule.kind === 'way') { add(rule.name, own); ways.set(rule.of, [...(ways.get(rule.of) || []), rule]); }
    if (rule.kind === 'both') { const v = rule.of.map(list => list.map(of)); add(rule.name, own, () => v.reduce((p, list) => p * Math.max(0, list.reduce((s, f) => s + f(), 0) / list.length), 1)); }
    if (rule.kind === 'joint') { const v = turnOfJoint(T, perf, rule); if (v) add(rule.name, own, () => table(rule.x, rule.y, v())); else lost.push(rule.name); }
  }
  // the shapes on the way of one shape go together, on every mesh by itself
  const rowsOf = [...ways].flatMap(([name, rules]) => perf.shapes.get(name).map(main => {
    const steps = rules.flatMap(r => perf.shapes.get(r.name).filter(s => s.mesh === main.mesh).map(s => ({ index: s.index, rule: r })));
    return { main, steps, whole: steps.length > 0 && steps.reduce((s, { index, rule }) => s + shareOfWay(main.mesh, index, main.index) / rule.at, 0) / steps.length > 0.5 };
  })).filter(r => r.steps.length);
  return {
    shapes, params, list: [...shapes].map(([name, r]) => ({ name, title: r.title, by: r.by })), unknown: [...new Set([...lost, ...read.unknown])].filter(n => !shapes.has(n)),
    /** `asked` of a shape is how strong it was wanted: where whole lids stand on the way, the shape itself steps back. */
    apply() {
      for (const { main, steps, whole } of rowsOf) {
        const inf = main.mesh.morphTargetInfluences, v = inf[main.index], set = steps.reduce((s, { index, rule }) => s + inf[index] * rule.at, 0);
        main.asked = v;
        if (steps.some(s => inf[s.index])) { if (whole) main.asked = v + set; continue; }  // a clip made here has them already
        for (const { index, rule } of steps) {
          const w = table(rule.x, rule.y, v);
          inf[index] = w;
          if (whole) inf[main.index] -= w * rule.at;
        }
      }
      for (const { list, value } of acts) {
        const free = list.filter(s => !s.mesh.morphTargetInfluences[s.index]);
        if (!free.length) continue;
        const v = value();
        if (v) for (const s of free) s.mesh.morphTargetInfluences[s.index] = v;
      }
    },
  };
}
