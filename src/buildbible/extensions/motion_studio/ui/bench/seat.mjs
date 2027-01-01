// The skeleton of one model — the standard — put into another one: its bones with their names, their order and their axes, standing in the
// joints the model has. What moves the standard moves the model then by itself: a clip or a controller needs no carrying over. The
// skin stays as it is, vertex by vertex, and so do its weights: a bone that is the same joint in both is only called and turned anew. What the
// standard has not — hair, clothes, a tail, a face — stays and hangs where it hung. Only the pieces that share out the twist of an arm or a leg
// take their part of the skin from the bone they stand on, if the model had none (`twists.mjs`). The clips of the model are told anew for its new bones.
// The result is another file; three.js comes from the caller, no screen here.
import { headOf } from './anatomy.mjs';
import { alignment, joints, pairUp, standing } from './carry.mjs';
import { LIMB_SLOTS } from './build.mjs';
import { FEWEST_JOINTS, readGlb, writeGlb } from './glb.mjs';
import { slotOf } from './naming.mjs';
import { deal, middles, pairPieces, shareAt, spotOn, twistOf, twistsOf } from './twists.mjs';

const CARRIED = 'buildbible_rig', MARK = 'seat_node', BODY = /^(root|torso|head|arm|leg|hand|foot)/;

/** The file with every node numbered: by the number a bone of the loaded scene is found in the file, two of them may have one name. */
export function numbered(buffer) {
  const { json, bin } = readGlb(buffer);
  (json.nodes || []).forEach((n, i) => { n.extras = { ...n.extras, [MARK]: i }; });
  return writeGlb({ json, bin });
}

const cut = (list, at) => list.slice(1).reduce((out, p, i) => [...out, out.at(-1) + p.distanceTo(list[i])], [0]).map((v, _, all) => (at ? v : all.at(-1) ? v / all.at(-1) : 0));

/** Which joint of the model each bone of the standard takes, and where the bones of a back of another number stand.
 *  → { at: Map bone of the standard → place, by: Map bone of the standard → bone of the model, near: Map spare bone of a back or of a twist → bone of the standard,
 *  twists: the stretches of arms and legs whose twist the standard shares out: { bone, next, pieces, added — those the model has not, shares },
 *  backs: whether the backs are of another number }. */
function places(T, standard, model) {
  const a = joints(standard), b = joints(model), at = new Map(), by = new Map(), near = new Map(), took = new Set();
  const take = (i, k) => { if (i >= 0 && k >= 0 && !by.has(i) && !took.has(k)) { by.set(i, k); at.set(i, model.restWorld[k].clone()); took.add(k); } };
  const chain = (from, to, before, after) => {
    if (!from.length || !to.length) return;
    if (from.length === to.length) { from.forEach((i, n) => take(i, to[n])); return; }
    // backs of another number of bones: those of the standard are dealt along the back of the model
    const line = (perf, list, [p, q]) => [p, ...list, q].filter(i => i >= 0).map(i => perf.restWorld[i]), own = line(model, to, [before[1], after[1]]), shareA = cut(line(standard, from, [before[0], after[0]])), shareB = cut(own);
    const first = before[0] >= 0 ? 1 : 0, firstB = before[1] >= 0 ? 1 : 0;
    from.forEach((i, n) => {
      const s = shareA[n + first], k = Math.max(1, shareB.findIndex(v => v >= s)), part = (s - shareB[k - 1]) / (shareB[k] - shareB[k - 1] || 1);
      at.set(i, own[k - 1].clone().lerp(own[k], Math.min(1, Math.max(0, part))));
    });
    to.forEach((k, n) => { near.set(k, from[from.map((_, j) => j).sort((x, y) => Math.abs(shareA[x + first] - shareB[n + firstB]) - Math.abs(shareA[y + first] - shareB[n + firstB]))[0]]); took.add(k); });
  };
  const top = perf => [headOf(perf), perf.rig.limbs.armL?.upper ?? -1].find(i => i >= 0) ?? -1;
  take(a.hips, b.hips);
  chain(a.spine || [], b.spine || [], [a.hips, b.hips], [a.neck?.[0] ?? top(standard), b.neck?.[0] ?? top(model)]);
  chain(a.neck || [], b.neck || [], [a.spine?.at(-1) ?? a.hips, b.spine?.at(-1) ?? b.hips], [a.head ?? -1, b.head ?? -1]);
  for (const [slot, i, k] of pairUp(a, b)) if (!/^(hips|spine|neck)/.test(slot)) take(i, k);
  const backs = near.size > 0, own = twistsOf(T, model), twists = twistsOf(T, standard).filter(g => by.has(g.bone) && by.has(g.next) && at.get(g.bone).distanceTo(at.get(g.next)) > 1e-6);
  for (const g of twists) {
    const theirs = own.find(o => o.bone === by.get(g.bone));
    if (theirs) {
      const held = middles(theirs), pairs = pairPieces(middles(g), held), where = new Map([...held, ...middles(theirs, [theirs.bone])]), stand = [[g.bone, theirs.bone], ...pairs];
      for (const [i, k] of pairs) take(i, k);
      // a piece of its own more than the standard has goes with what holds the skin beside it
      for (const [k, s] of held) if (!took.has(k)) { const [i, beside] = stand.sort((x, y) => Math.abs(where.get(x[1]) - s) - Math.abs(where.get(y[1]) - s))[0]; if (beside !== theirs.bone) { near.set(k, i); took.add(k); } }
    }
    g.added = g.pieces.filter(i => !by.has(i));
  }
  return { at, by, near, twists, backs };
}

/** What the seated model carries of its joints: which bone is what, how long its limbs are and, when the standard has told it, the axes of
 *  its elbows and knees and the zero of its hands and feet — the same in the same bones, told from the rest the model has — and how far the
 *  joints go. In the words of the files that lie beside a model (`reference.mjs`, `limits.mjs`); the Studio reads it from inside (character_rules.py). */
function carried(T, standard, order, now, face) {
  const S = standard.perf, told = S.reference && !S.reference.other ? S.reference : null, blender = (v, n) => [v.x, -v.z, v.y].map(c => +c.toFixed(n)), part = (rows, out) => (rows.length ? { [out]: Object.fromEntries(rows) } : {});
  const at = i => new T.Vector3().setFromMatrixPosition(now.get(i)), turn = i => { const q = new T.Quaternion(); now.get(i).decompose(new T.Vector3(), q, new T.Vector3()); return q; };
  const limbs = Object.entries(LIMB_SLOTS).map(([slot, [id, what]]) => ({ slot, what, limb: S.rig.limbs[id] })).filter(({ limb, what }) => limb && now.has(limb[what]));
  const lengths = limbs.flatMap(({ slot, what, limb }) => { const next = { upper: limb.lower, lower: limb.end }[what]; return next >= 0 && now.has(next) ? [[slot, +at(limb[what]).distanceTo(at(next)).toFixed(5)]] : []; }).filter(([, long]) => long > 0);
  const hinges = limbs.flatMap(({ slot, what, limb }) => (what === 'lower' && told?.hinges.has(limb) ? [[slot, blender(told.hinges.get(limb).clone().applyQuaternion(turn(limb.upper)), 5)]] : []));
  const spin = q => { if (q.normalize().w < 0) q.set(-q.x, -q.y, -q.z, -q.w); const axis = new T.Vector3(q.x, q.y, q.z), sin = axis.length(); return blender(sin > 1e-7 ? axis.multiplyScalar(2 * Math.atan2(sin, q.w) * 180 / Math.PI / sin) : axis, 4); };  // an axis by degrees
  const zero = limbs.flatMap(({ slot, what, limb }) => {
    const own = what === 'end' ? told?.zero.get(limb.end) : null;
    if (!own) return [];
    return [[slot, spin(face.clone().multiply(own).multiply(S.restTurn[limb.end]).multiply(turn(limb.end).invert()))]];
  });
  const rolls = limbs.flatMap(({ slot, what, limb }) => {
    const over = S.parentOf[limb.upper], known = what === 'upper' && now.has(over) ? told?.rolls.get(limb.upper) : null;
    if (!known) return [];
    const point = k => blender(new T.Vector3().fromArray(known.law.aim, k).multiplyScalar(at(limb.upper).distanceTo(at(limb.lower))).applyQuaternion(turn(over)), 5);
    // the clips turn the bone as in the standard, and the law goes on counting from the rest it has there, not from that of the model
    const stands = turn(over).multiply(known.from ?? new T.Quaternion()).multiply(S.rest[limb.upper].q), rest = spin(stands.multiply(turn(limb.upper).invert())), same = Math.hypot(...rest) < 0.01;
    return [[slot, known.law ? { round: point(0), to: point(3), ...(same ? {} : { rest }) } : same ? 0 : { rest }]];
  });
  const limits = standard.rules?.limits;
  return { joints: Boolean(hinges.length || zero.length || limits), rig: {
    reference: { format: 'rig-reference/1', title: ((told?.hinges.size || told?.zero.size || told?.rolls.size) && told.title) || standard.title || 'эталон', bones: Object.fromEntries(order.flatMap(i => { const slot = slotOf(S, i); return slot ? [[slot, S.names[i]]] : []; })), ...part(lengths, 'lengths'), ...part(hinges, 'hinges'), ...part(zero, 'zero'), ...part(rolls, 'rolls') },
    ...(limits ? { limits: { joints: limits } } : {}) } };
}

/** The standard put into the model. Both: { buffer, perf, clips } — the file, its figure (loaded from `numbered(buffer)`, at rest) and its clips;
 *  of the standard also { title, rules }: how it is called and what is told of its joints.
 *  → { buffer, apart: what has got a place of its own, node → its new node, report: { bones, added, kept, absent, clips, renamed, joints, twists } }, where `absent` are bones of the standard the model has no joint for, `joints` — whether
 *  the model bends its joints as the standard has told, `twists` — how many of the added bones share out the twist of an arm or a leg and have got their part of the skin. */
export function seatRig(T, standard, model) {
  const S = standard.perf, M = model.perf, pairs = pairUp(joints(S), joints(M));
  if (!pairs.some(([slot]) => slot === 'hips') || pairs.length < FEWEST_JOINTS) throw new Error('у модели и эталона не нашлось общих суставов: назовите кости в «Правке»');
  if (S.onFour !== M.onFour) throw new Error(S.onFour ? 'эталон стоит на четырёх лапах, а модель на двух ногах' : 'эталон стоит на двух ногах, а модель на четырёх лапах');
  const { json, bin } = readGlb(model.buffer), was = S.restWorld, { at, by, near, twists, backs } = places(T, S, M), { face, align } = alignment(T, S, M, pairs, false);
  const nodeOf = M.bones.map(b => b.userData?.[MARK] ?? -1), slotOf = new Map(pairs.map(([slot, i, k]) => [`${i}:${k}`, slot]));
  if (nodeOf.some(i => !json.nodes?.[i])) throw new Error('кости модели не нашлись в её файле');

  // the bones that go over: those of the body, and all they hang on
  const goes = new Set(at.keys()), named = new Set(Object.values(joints(S)).flat()), above = i => { const out = []; for (let k = S.parentOf[i]; k >= 0; k = S.parentOf[k]) out.push(k); return out; };
  S.bones.forEach((_, i) => { if (!goes.has(i) && BODY.test(S.rig.partOf[i]) && (S.skin?.get(i)?.length || named.has(i)) && above(i).some(k => at.has(k))) goes.add(i); });
  twists.forEach(g => g.added.forEach(i => goes.add(i)));  // they get a part of the skin, however little of it is theirs in the standard
  [...goes].forEach(i => above(i).forEach(k => goes.add(k)));
  const order = [...goes].sort((x, y) => above(x).length - above(y).length);

  // where each of them stands and how it is turned at rest
  const size = (standing(M) / standing(S)) || M.height / S.height, lacks = new Map(), now = new Map(), scaleOf = i => S.bones[i].getWorldScale(new T.Vector3());
  const segment = i => {  // how much longer than in the standard the bone is here
    const next = order.filter(k => S.parentOf[k] === i && at.has(k)).sort((x, y) => was[y].distanceTo(was[i]) - was[x].distanceTo(was[i]))[0];
    const long = next === undefined || !at.has(i) ? 0 : was[next].distanceTo(was[i]);
    return long > 1e-6 ? at.get(next).distanceTo(at.get(i)) / long : size;
  };
  // a piece that shares out a twist stands on the line of its bone and is turned as that bone is, whatever it hangs on
  const turned = i => { const own = align.get(slotOf.get(`${i}:${by.get(i)}`)); return own ? own.clone().invert().multiply(face) : face.clone(); }, piece = new Map(twists.flatMap(g => g.pieces.map(i => [i, g])));
  // The palm of the model may rest turned otherwise round its forearm than that of the standard. For the skeleton of the standard this is a hand that
  // is turned already: each piece has its share of that turn from the start, or the whole of it would break the skin at the wrist.
  const wrings = new Map(twists.flatMap(g => { const line = at.get(g.next).clone().sub(at.get(g.bone)).normalize(), turn = twistOf(turned(g.next).multiply(turned(g.bone).invert()), line); return middles(g).map(([i, s]) => [i, new T.Quaternion().setFromAxisAngle(line, turn * shareAt(s))]); }));
  for (const g of twists) for (const i of g.added) at.set(i, was[i].clone().sub(was[g.bone]).applyQuaternion(turned(g.bone)).multiplyScalar(at.get(g.next).distanceTo(at.get(g.bone)) / was[g.next].distanceTo(was[g.bone])).add(at.get(g.bone)));
  for (const i of order) {
    const up = S.parentOf[i], slot = by.has(i) ? slotOf.get(`${i}:${by.get(i)}`) : null, own = slot && align.get(slot);
    const turn = piece.has(i) ? wrings.get(i).clone().multiply(turned(piece.get(i).bone)) : own ? own.clone().invert().multiply(face) : by.has(i) || !lacks.has(up) || at.has(i) ? face.clone() : lacks.get(up).clone();
    lacks.set(i, turn);
    if (!at.has(i)) at.set(i, up >= 0 ? was[i].clone().sub(was[up]).applyQuaternion(lacks.get(up)).multiplyScalar(segment(up)).add(at.get(up)) : was[i].clone().applyQuaternion(face).multiplyScalar(size));
    now.set(i, new T.Matrix4().compose(at.get(i), turn.clone().multiply(S.restTurn[i]), scaleOf(i)));
  }

  // the nodes: the bone of the model that is this joint becomes the bone of the standard, the rest are new ones
  const nodes = json.nodes, rest = M.bones.map(b => b.matrixWorld.clone()), used = new Map([...by].map(([i, k]) => [nodeOf[k], i])), index = new Map(), names = new Set([...goes].map(i => S.names[i])), renamed = [];
  const local = (matrix, over) => { const p = new T.Vector3(), q = new T.Quaternion(), s = new T.Vector3(); (over ? over.clone().invert().multiply(matrix) : matrix.clone()).decompose(p, q, s); return { translation: p.toArray(), rotation: q.normalize().toArray(), scale: s.toArray() }; };
  const put = (node, told) => { delete node.matrix; Object.assign(node, told); };
  nodes.forEach(n => { if (n.children) n.children = n.children.filter(k => !used.has(k)); });
  (json.scenes || []).forEach(s => { s.nodes = (s.nodes || []).filter(k => !used.has(k)); });
  const scene = json.scenes[json.scene || 0], hang = (over, k) => { if (over < 0) scene.nodes.push(k); else (nodes[over].children ??= []).push(k); };
  // what the skeleton of the standard stands in: its clips move the hips in these measures
  const frames = []; for (let o = S.bones[order[0]].parent; o && o !== S.root && o.parent; o = o.parent) frames.unshift(o);
  let base = -1, over = new T.Matrix4();
  for (const o of frames) {
    o.updateMatrix();
    if (o.matrix.equals(new T.Matrix4())) continue;
    nodes.push({ name: o.userData?.name || o.name, ...local(o.matrix) }); hang(base, nodes.length - 1); base = nodes.length - 1; over = over.clone().multiply(o.matrix);
  }
  for (const i of order) {
    const k = by.has(i) ? nodeOf[by.get(i)] : nodes.push({}) - 1, up = S.parentOf[i];
    index.set(i, k);
    nodes[k].name = S.names[i];
    put(nodes[k], local(now.get(i), up >= 0 ? now.get(up) : over));
    hang(up >= 0 ? index.get(up) : base, k);
  }
  // a thing that is the joint itself — a mesh without a skin, a camera — gets a place of its own there, and stands as it stood
  const apart = new Map();
  for (const [node, i] of used) {
    const given = Object.entries(nodes[node]).filter(([key]) => ['mesh', 'skin', 'weights', 'camera'].includes(key));
    if (!given.length) continue;
    given.forEach(([key]) => delete nodes[node][key]);
    apart.set(node, nodes.push({ name: `${M.names[by.get(i)]}_own`, ...Object.fromEntries(given), ...local(rest[by.get(i)], now.get(i)) }) - 1);
    hang(node, apart.get(node));
  }
  // what hung on a joint hangs on it still; a spare bone of a back or of a twist goes with the nearest one
  const moved = [];
  const hung = (node, matrix, i) => { put(nodes[node], local(matrix, now.get(i))); moved.push({ node, i }); };
  const worldOf = new Map(); model.perf.root.traverse(o => { if (o.userData?.[MARK] !== undefined) worldOf.set(o.userData[MARK], o); });
  for (const [node, i] of used) for (const k of nodes[node].children || []) if (worldOf.has(k) && !used.has(k) && ![...index.values()].includes(k)) hung(k, worldOf.get(k).matrixWorld, i);
  for (const [k, i] of near) { const node = nodeOf[k]; nodes.forEach(n => { if (n.children) n.children = n.children.filter(c => c !== node); }); scene.nodes = scene.nodes.filter(c => c !== node); hung(node, rest[k], i); hang(index.get(i), node); }
  const mine = new Set(index.values());
  nodes.forEach((n, k) => { if (!mine.has(k) && names.has(n.name)) { let other = `${n.name}_own`; while (names.has(other)) other += '_'; names.add(other); renamed.push([n.name, other]); n.name = other; } });
  nodes.forEach(n => { if (n.children && !n.children.length) delete n.children; });

  // the skin keeps its joints and its weights; where a bone stands otherwise, its tie to the skin is told anew
  const parts = [bin]; let size4 = bin.length;
  const add = (array, type, more = {}) => {
    const pad = -size4 & 3; if (pad) { parts.push(new Uint8Array(pad)); size4 += pad; }
    (json.bufferViews ??= []).push({ buffer: 0, byteOffset: size4, byteLength: array.byteLength });
    parts.push(new Uint8Array(array.buffer, array.byteOffset, array.byteLength)); size4 += array.byteLength;
    return (json.accessors ??= []).push({ bufferView: json.bufferViews.length - 1, componentType: array instanceof Uint16Array ? 5123 : 5126, count: array.length / { SCALAR: 1, VEC3: 3, VEC4: 4, MAT4: 16 }[type], type, ...more }) - 1;
  };
  const boneAt = new Map(nodeOf.map((n, k) => [n, k])), extra = order.filter(i => !by.has(i)), dealt = shareOut(T, { json, bin, M, twists, by, nodeOf, index, add });
  let most = null;
  for (const skin of json.skins || []) {
    const ties = tiesOf(T, json, bin, skin), joint = skin.joints.findIndex(n => boneAt.has(n)), whole = joint >= 0 ? rest[boneAt.get(skin.joints[joint])].clone().multiply(ties[joint]) : new T.Matrix4();
    skin.joints.forEach((n, j) => { if (used.has(n)) ties[j] = now.get(used.get(n)).clone().invert().multiply(rest[boneAt.get(n)]).multiply(ties[j]); });
    delete skin.skeleton;
    if (!most || skin.joints.length > most.skin.joints.length) most = { skin, ties, whole };
    Object.assign(skin, { ties, whole });
  }
  // a piece takes its skin from a bone and is tied to it as that bone is: a file may stand otherwise than its skin was bound
  const giver = new Map(twists.flatMap(g => g.added.map(i => [i, g.bone])));
  const tie = (skin, i) => {
    if (skin.joints.includes(index.get(i))) return;
    const from = giver.has(i) ? skin.joints.indexOf(index.get(giver.get(i))) : -1;
    skin.joints.push(index.get(i)); skin.ties.push(now.get(i).clone().invert().multiply(from < 0 ? skin.whole : now.get(giver.get(i)).clone().multiply(skin.ties[from])));
  };
  for (const [skin, list] of dealt.joined) list.forEach(i => tie(skin, i));
  if (most) extra.forEach(i => tie(most.skin, i));
  for (const skin of json.skins || []) { const { ties } = skin; delete skin.ties; delete skin.whole; skin.inverseBindMatrices = add(Float32Array.from(ties.flatMap(m => m.toArray())), 'MAT4'); }

  const clips = retell(T, { json, model, M, rest, by, near, now, index, S, order, moved, worldOf, used, apart, add, over, twists, backs });
  const { rig, joints: told } = carried(T, standard, order, now, face);
  json.asset = { ...json.asset, extras: { ...json.asset?.extras, [CARRIED]: rig } };
  json.buffers = [{ ...(json.buffers?.[0] || {}), byteLength: size4 }, ...(json.buffers || []).slice(1)];
  const whole = new Uint8Array(size4); let to = 0; for (const p of parts) { whole.set(p, to); to += p.length; }
  return { buffer: writeGlb({ json, bin: whole }), apart, report: { bones: by.size, added: extra.length, kept: M.bones.length - by.size, absent: extra.filter(i => named.has(i)).map(i => S.names[i]), clips, renamed, joints: told, twists: dealt.bones } };
}

/** The ties of a skin to its bones (inverse bind matrices), as they are in the file. */
function tiesOf(T, json, bin, skin) {
  const acc = json.accessors?.[skin.inverseBindMatrices], view = acc && json.bufferViews[acc.bufferView];
  if (!view) return skin.joints.map(() => new T.Matrix4());
  const data = new DataView(bin.buffer, bin.byteOffset + (view.byteOffset || 0) + (acc.byteOffset || 0)), step = view.byteStride || 64;
  return skin.joints.map((_, j) => new T.Matrix4().fromArray(Array.from({ length: 16 }, (_, k) => data.getFloat32(j * step + k * 4, true))));
}

/** A table of four numbers a vertex as it is in the file, [0 … 1] where it is told so. null — it is packed in a way not read here. */
function fours(json, bin, accessor) {
  const acc = json.accessors?.[accessor], view = acc && json.bufferViews?.[acc.bufferView], [size, get, most] = { 5121: [1, 'getUint8', 255], 5123: [2, 'getUint16', 65535], 5126: [4, 'getFloat32', 1] }[acc?.componentType] || [];
  if (!view || !size || acc.sparse || acc.type !== 'VEC4' || view.buffer || Object.keys(view.extensions || {}).length) return null;
  const data = new DataView(bin.buffer, bin.byteOffset + (view.byteOffset || 0) + (acc.byteOffset || 0)), step = view.byteStride || 4 * size, by = acc.normalized ? most : 1;
  return Float32Array.from({ length: 4 * acc.count }, (_, k) => data[get](Math.floor(k / 4) * step + (k % 4) * size, true) / by);
}

/** The same table as the loader has unpacked it: of a compressed file, or of one that tells only what differs. */
function unpacked(body, name) {
  const table = body.geometry.attributes[name.startsWith('JOINTS') ? 'skinIndex' : 'skinWeight'];
  return Float32Array.from({ length: 4 * table.count }, (_, k) => table.getComponent(Math.floor(k / 4), k % 4));
}

/** The pieces of a twist the model has not take their part of its skin, as they hold it in the standard: along the limb, from what its bone holds.
 *  The tables of the skin are written anew, the old ones stay in the file for who else asks them. → { bones: how many have got it, joined: Map skin →
 *  bones of the standard it holds now } */
function shareOut(T, { json, bin, M, twists, by, nodeOf, index, add }) {
  const joined = new Map(), got = new Set(), asks = twists.filter(g => g.added.length).map(g => {
    const from = by.get(g.bone), at = spotOn(M.restWorld[from], M.restWorld[by.get(g.next)]), own = [g.bone, ...g.added];
    return { from: nodeOf[from], parts: p => { const all = g.shares(at(p).s), sum = own.reduce((a, i) => a + all.get(i), 0); return sum > 1e-3 ? own.map(i => [i, all.get(i) / sum]) : []; } };
  });
  if (!asks.length) return { bones: 0, joined };
  const meshes = new Map(), done = new Map(), skins = new Map(), plain = structuredClone(json.meshes);
  M.root.traverse(m => { if (!m.isMesh) return; let o = m; while (o && o.userData?.[MARK] === undefined) o = o.parent; if (o) meshes.set(o.userData[MARK], [...(meshes.get(o.userData[MARK]) || []), m]); });
  for (const [node, list] of meshes) {
    const { skin: number, mesh } = json.nodes[node], skin = json.skins?.[number];
    if (!skin || mesh === undefined) continue;
    // one body on two skeletons is two bodies: each has its own places in the tables
    if (skins.has(mesh) && skins.get(mesh) !== number) json.nodes[node].mesh = json.meshes.push(structuredClone(plain[mesh])) - 1; else if (skins.has(mesh)) continue;
    skins.set(json.nodes[node].mesh, number);
    const has = joined.get(skin) || [], joint = n => skin.joints.indexOf(n), place = i => { if (!has.includes(i)) { has.push(i); joined.set(skin, has); } return skin.joints.length + has.indexOf(i); };
    json.meshes[json.nodes[node].mesh].primitives.forEach((part, n) => {
      const body = list[n]; if (!body?.isSkinnedMesh) return;
      for (let set = 0; part.attributes[`JOINTS_${set}`] !== undefined; set += 1) {
        const names = [`JOINTS_${set}`, `WEIGHTS_${set}`], key = `${number}:${part.attributes.POSITION}:${names.map(a => part.attributes[a])}`;
        if (!done.has(key)) {
          const [joints, weights] = names.map(a => fours(json, bin, part.attributes[a]) || (part.attributes.JOINTS_1 === undefined ? unpacked(body, a) : null));
          let any = false;
          if (joints && weights && joints.length === weights.length && joints.length === 4 * body.geometry.attributes.position.count) for (const ask of asks) {
            const from = joint(ask.from); if (from < 0) continue;
            for (let k = 0; k < joints.length; k += 4) if ([0, 1, 2, 3].some(c => joints[k + c] === from && weights[k + c] > 0)) {
              const shares = ask.parts(body.getVertexPosition(k / 4, new T.Vector3()).applyMatrix4(body.matrixWorld)).filter(([, w]) => w > 0);
              if (deal(joints, weights, k, from, shares.map(([i, w]) => (i === undefined ? null : [index.get(i) === ask.from ? from : place(i), w])))) { any = true; for (const [i] of shares) if (index.get(i) !== ask.from) got.add(i); }
            }
          }
          done.set(key, any ? [add(Uint16Array.from(joints), 'VEC4'), add(weights, 'VEC4')] : null);
        }
        if (done.get(key)) names.forEach((a, c) => { part.attributes[a] = done.get(key)[c]; });
      }
    });
  }
  return { bones: got.size, joined };
}

const DENSE = 1 / 30, FINE = 1 / 90, EDGE = 1e-3;  // seconds between the keys of a way that is no straight line, of a bone that hangs on another one now, and of a jump from a key to the next one

/** A clip on a figure, any moment of it up to the last one. */
function player(T, root, clip) {
  const mixer = new T.AnimationMixer(root), action = mixer.clipAction(clip);
  Object.assign(action.setLoop(T.LoopOnce), { clampWhenFinished: true }).play();
  return { at(t) { action.paused = false; mixer.setTime(Math.min(t, clip.duration)); root.updateMatrixWorld(true); }, stop() { mixer.stopAllAction(); mixer.uncacheRoot(root); } };
}

/** The clips of the model for its new bones: every bone is in the world where it was at that moment. Returns how many of them there are. */
function retell(T, { json, model, M, rest, by, near, now, index, S, order, moved, worldOf, used, apart, add, over, twists, backs }) {
  // a new piece that shares out a twist goes with the bone it took its skin from, whatever it hangs on
  const stands = new Map(twists.flatMap(g => g.added.map(i => [i, { bone: g.bone, at: now.get(g.bone).clone().invert().multiply(now.get(i)) }])));
  const clips = json.animations || [], back = new Map([...by].map(([i, k]) => [i, rest[k].clone().invert().multiply(now.get(i))])), loose = new Map(order.filter(i => !by.has(i)).map(i => [i, (S.parentOf[i] >= 0 ? now.get(S.parentOf[i]) : over).clone().invert().multiply(now.get(i))]));
  const bones = new Set([...used.keys(), ...moved.map(m => m.node)]), { json: first, bin } = readGlb(model.buffer);
  // what the bones stood in before — a node over the skeleton that a clip carries about — moves them too, and they stand in it no more
  const parent = new Map((first.nodes || []).flatMap((n, i) => (n.children || []).map(k => [k, i]))), stood = new Set();
  bones.forEach(node => { for (let k = parent.get(node); k !== undefined; k = parent.get(k)) if (!bones.has(k)) stood.add(k); });
  // what each new bone goes with, whole: itself, the bone a piece took its skin from, or what it hangs on
  const led = i => (i < 0 || by.has(i) ? i : led(stands.has(i) ? stands.get(i).bone : S.parentOf[i])), pieces = new Set(twists.flatMap(g => g.pieces));
  const astray = i => (stands.has(i) ? led(S.parentOf[i]) !== stands.get(i).bone : (pieces.has(i) || pieces.has(S.parentOf[i])) && by.get(led(S.parentOf[i])) !== M.parentOf[by.get(i)]);
  const spare = new Set([...[...near.keys()].map(k => M.bones[k].userData[MARK]), ...order.filter(i => (by.has(i) || stands.has(i)) && astray(i)).map(i => index.get(i))]);
  clips.forEach((told, n) => {
    const clip = model.clips[n], known = new Set([...bones, ...stood, ...M.bones.map(b => b.userData[MARK])]);
    const heard = told.channels.filter(c => known.has(c.target.node) && c.target.path !== 'weights');
    told.channels.forEach(c => { if (c.target.path === 'weights' && apart.has(c.target.node)) c.target.node = apart.get(c.target.node); });
    if (!clip || !heard.length) return;
    const ways = heard.map(c => told.samplers[c.sampler]), bent = backs || ways.some(s => s.interpolation === 'CUBICSPLINE') || heard.some(c => stood.has(c.target.node));
    const keys = new Set(ways.flatMap(s => timesOf(json, bin, s.input))), sorted = [...keys].sort((a, b) => a - b);
    const denser = (into, step) => sorted.slice(1).forEach((t, i) => { const long = t - sorted[i], parts = Math.ceil(long / step - 1e-6); for (let p = 1; p < parts; p += 1) into.add(sorted[i] + long * p / parts); });
    if (bent) denser(keys, DENSE);
    // a jump stays a jump: the bone holds its place till the very key
    for (const s of ways) if (s.interpolation === 'STEP') for (const t of timesOf(json, bin, s.input)) { const k = sorted.indexOf(t); if (k > 0) keys.add(t - Math.min(EDGE, (t - sorted[k - 1]) / 2)); }
    // a bone that hangs on another one than before goes between the keys by a way no two turns tell: it alone has more of them
    const fine = new Set(keys); if (spare.size) denser(fine, FINE);
    const play = player(T, M.root, clip), tell = (moments, which) => {
      const times = Float32Array.from([...new Set(Float32Array.from(moments))].sort((a, b) => a - b)), tracks = new Map();
      const keep = (node, matrix, above, f) => {
        const p = new T.Vector3(), q = new T.Quaternion(), s = new T.Vector3(), home = json.nodes[node];
        if (!tracks.has(node)) tracks.set(node, { p: new Float32Array(times.length * 3), q: new Float32Array(times.length * 4), s: new Float32Array(times.length * 3) });
        const t = tracks.get(node), before = (array, size, own) => (f ? [...array.subarray((f - 1) * size, f * size)] : own);
        // a bone made into a point — so a hand or a thing is hidden — has no turn, and what hangs on it has no place: they wait as they were
        const inside = Math.abs(above.determinant()) > 1e-18 ? above.clone().invert().multiply(matrix) : null;
        if (inside) { p.setFromMatrixPosition(inside); s.setFromMatrixScale(inside); } else { p.fromArray(before(t.p, 3, home.translation)); s.fromArray(before(t.s, 3, home.scale)); }
        if (inside && Math.min(s.x, s.y, s.z) > 1e-6) inside.decompose(p, q, s); else q.fromArray(before(t.q, 4, home.rotation));
        if (f && q.dot(new T.Quaternion().fromArray(t.q, f * 4 - 4)) < 0) q.set(-q.x, -q.y, -q.z, -q.w);
        p.toArray(t.p, f * 3); q.normalize().toArray(t.q, f * 4); s.toArray(t.s, f * 3);
      };
      times.forEach((t, f) => {
        play.at(t);
        const pose = new Map(), of = i => (by.has(i) ? M.bones[by.get(i)].matrixWorld.clone().multiply(back.get(i)) : of(stands.get(i).bone).multiply(stands.get(i).at));
        for (const i of order) { const up = S.parentOf[i] >= 0 ? pose.get(S.parentOf[i]) : over; pose.set(i, by.has(i) || stands.has(i) ? of(i) : up.clone().multiply(loose.get(i))); if ((by.has(i) || stands.has(i)) && which(index.get(i))) keep(index.get(i), pose.get(i), up, f); }
        for (const { node, i } of moved) if (which(node)) keep(node, worldOf.get(node).matrixWorld, pose.get(i), f);
      });
      return { times, tracks };
    };
    const all = [tell(keys, node => !spare.has(node)), ...(spare.size ? [tell(fine, node => spare.has(node))] : [])];
    play.stop();
    M.bones.forEach((b, i) => { b.position.copy(M.rest[i].p); b.quaternion.copy(M.rest[i].q); b.scale.copy(M.rest[i].s); }); M.root.updateMatrixWorld(true);
    told.channels = told.channels.filter(c => !bones.has(c.target.node) || c.target.path === 'weights');
    const sets = all.flatMap(({ times, tracks }, k) => (k ? [...tracks].map(([node, t]) => thin(times, node, t)) : [{ times, tracks }]));
    for (const { times, tracks } of sets) {
      const input = add(times, 'SCALAR', { min: [times[0]], max: [times.at(-1)] });
      for (const [node, t] of tracks) for (const [path, array, type, home] of [['rotation', t.q, 'VEC4', json.nodes[node].rotation], ['translation', t.p, 'VEC3', json.nodes[node].translation], ['scale', t.s, 'VEC3', json.nodes[node].scale]]) {
        const wide = array.length / times.length, far = path === 'rotation' ? 2e-5 : 1e-4 * Math.max(1e-6, ...home.map(Math.abs));
        if (array.every((v, k) => Math.abs(v - home[k % wide]) < far)) continue;  // it stays as it rests
        told.channels.push({ sampler: told.samplers.push({ input, output: add(array, type), interpolation: 'LINEAR' }) - 1, target: { node, path } });
      }
    }
    tidy(told);
  });
  return clips.length;
}

/** The way of one bone with the keys it goes straight between left out: the rest tell it as well. */
function thin(times, node, t) {
  const wide = Math.max(1e-6, ...t.p.map(Math.abs)), rows = [[t.p, 3, 1e-4 * wide], [t.q, 4, 1e-4], [t.s, 3, 1e-4]], kept = [0];
  const straight = (a, b) => {
    for (let f = a + 1; f < b; f += 1) { const k = (times[f] - times[a]) / (times[b] - times[a]); for (const [v, n, most] of rows) for (let c = 0; c < n; c += 1) if (Math.abs(v[a * n + c] + (v[b * n + c] - v[a * n + c]) * k - v[f * n + c]) > most) return false; }
    return true;
  };
  for (let a = 0; a < times.length - 1;) { let b = a + 1; while (b + 1 < times.length && b - a < 60 && straight(a, b + 1)) b += 1; kept.push(b); a = b; }
  const less = (v, n) => Float32Array.from({ length: kept.length * n }, (_, k) => v[kept[Math.floor(k / n)] * n + (k % n)]);
  return { times: Float32Array.from(kept, f => times[f]), tracks: new Map([[node, { p: less(t.p, 3), q: less(t.q, 4), s: less(t.s, 3) }]]) };
}

function timesOf(json, bin, accessor) {
  const acc = json.accessors[accessor], view = json.bufferViews[acc.bufferView], data = new DataView(bin.buffer, bin.byteOffset + (view.byteOffset || 0) + (acc.byteOffset || 0));
  return Array.from({ length: acc.count }, (_, k) => data.getFloat32(k * (view.byteStride || 4), true));
}

/** Samplers nobody asks go out of the clip. */
function tidy(told) {
  const asked = [...new Set(told.channels.map(c => c.sampler))], to = new Map(asked.map((s, k) => [s, k]));
  told.samplers = asked.map(s => told.samplers[s]);
  told.channels.forEach(c => { c.sampler = to.get(c.sampler); });
}

const PROBES = [  // arms and legs of the standard put so, in lengths of the limb: to the side, up, ahead
  { armL: [.3, .1, .6], armR: [.2, .7, .3] }, { armL: [.9, .3, .1], armR: [.3, -.6, .2], legL: [.1, -.7, .5], legR: [.1, -.8, -.4] },
];

/** Is the seated model what it was, and does it do what the standard does? All three stand at rest before and after.
 *  → { rest_mm, clips_mm: the farthest the skin has gone from where the model had it, pose_deg: how far a limb of the model stands from that
 *  of the standard when the turns of the standard are given to the bones of the same names, pose_at }. */
export function lookOver(T, standard, model, made) {
  const S = standard.perf, N = made.perf, V = () => new T.Vector3(), up = new T.Vector3(0, 1, 0);
  const reset = p => { p.bones.forEach((b, i) => { b.position.copy(p.rest[i].p); b.quaternion.copy(p.rest[i].q); b.scale.copy(p.rest[i].s); }); p.root.updateMatrixWorld(true); };
  // the meshes of both by the place they have in the file, those without a skin too
  const was = new Map([...(made.apart || [])].map(([node, k]) => [k, node])), meshes = root => {
    const seen = new Map();
    root.traverse(m => { if (!m.isMesh) return; let o = m; while (o && o.userData?.[MARK] === undefined) o = o.parent; const node = o?.userData[MARK] ?? -1, key = was.get(root === N.root ? node : -1) ?? node; seen.set(key, [...(seen.get(key) || []), m]); });
    return seen;
  };
  const mine = meshes(model.perf.root), theirs = meshes(N.root), pairs = [...mine].flatMap(([key, list]) => list.map((m, i) => [m, theirs.get(key)?.[i]]));
  const apart = () => {
    let far = 0;
    for (const root of [model.perf.root, N.root]) root.updateMatrixWorld(true);
    for (const [m, other] of pairs) {
      const n = m.geometry.attributes.position.count, step = Math.max(1, Math.floor(n / 400));
      if (other?.geometry.attributes.position.count !== n) return Infinity;
      for (const one of [m, other]) one.skeleton?.update();
      for (let i = 0; i < n; i += step) { const off = m.getVertexPosition(i, V()).applyMatrix4(m.matrixWorld).distanceTo(other.getVertexPosition(i, V()).applyMatrix4(other.matrixWorld)); if (!(off <= far)) far = off; if (Number.isNaN(off)) return Infinity; }
    }
    return far * 1000;
  };
  const out = { rest_mm: apart(), clips_mm: 0, pose_deg: 0, pose_at: '' };
  model.clips.forEach((clip, k) => {
    // at the keys and between them: a jump or a bend of the way shows nowhere else
    const keys = [...new Set(clip.tracks.flatMap(t => [...t.times]))].sort((a, b) => a - b), all = keys.flatMap((t, i) => (i ? [(t + keys[i - 1]) / 2, t] : [t])), count = Math.min(all.length, Math.max(6, Math.min(30, Math.floor(240 / model.clips.length))));
    const pair = [[model.perf.root, clip], [N.root, made.clips[k]]].map(([root, c]) => player(T, root, c));
    for (let n = 0; n < count; n += 1) { const t = all[Math.round(n * (all.length - 1) / Math.max(1, count - 1))]; pair.forEach(p => p.at(t)); out.clips_mm = Math.max(out.clips_mm, apart()); }
    pair.forEach(p => p.stop());
    reset(model.perf); reset(N);
  });
  const left = up.clone().cross(S.front), at = (p, i) => p.bones[i].getWorldPosition(V());
  for (const probe of PROBES) {
    reset(S); reset(N);
    for (const [id, [aside, high, ahead]] of Object.entries(probe)) {
      const limb = S.rig.limbs[id]; if (!limb) continue;
      const long = S.restWorld[limb.upper].distanceTo(S.restWorld[limb.lower]) + S.restWorld[limb.lower].distanceTo(S.restWorld[limb.end]);
      S.solveLimb(limb, at(S, limb.upper).addScaledVector(left, (id.endsWith('L') ? 1 : -1) * aside * long).addScaledVector(up, high * long).addScaledVector(S.front, ahead * long));
    }
    S.names.forEach((name, i) => { const k = N.byName.get(name); if (k !== undefined) N.bones[k].quaternion.copy(S.bones[i].quaternion); });
    N.root.updateMatrixWorld(true);
    for (const limb of Object.values(S.rig.limbs)) for (const [a, b] of [[limb.upper, limb.lower], [limb.lower, limb.end]]) {
      const [x, y] = [a, b].map(i => N.byName.get(S.names[i]));
      if (x === undefined || y === undefined) continue;  // a limb the standard has for show
      const off = at(S, b).sub(at(S, a)).angleTo(at(N, y).sub(at(N, x))) * 180 / Math.PI;
      if (off > out.pose_deg) Object.assign(out, { pose_deg: off, pose_at: S.names[a] });
    }
  }
  reset(S); reset(N);
  return out;
}
