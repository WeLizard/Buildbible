// Clothes counted as cloth: what the page does not need. The surface of the figure and the way of its skeleton go out to the
// engine as plain numbers; where the bones of the clothes came to stand comes back and becomes a piece that lies over the
// whole movement, on the part of the clothes alone (ui/bench/piece.mjs lays it). Run by take_cli.mjs under Node.
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { putPiece } from './ui/bench/piece.mjs';
import { lengthOf, rateOf } from './ui/bench/take.mjs';
import { pieceFile, read, write } from './piece_make.mjs';

const FINE = 60;  // poses a second the cloth is led through: between fewer of them a quick arm would jump through it
const DRESS = 0.8, WAIT = 0.6, LONGEST = 120;  // seconds: from the rest pose into the first one, then it settles; of a movement

const smooth = x => { const k = Math.min(1, Math.max(0, x)); return k * k * (3 - 2 * k); };
const seen = o => { for (let k = o; k; k = k.parent) if (!k.visible) return false; return true; };

/** Every skinned mesh as one list of points and triangles. A slot is a bone together with its rest in one mesh. */
function surfaceOf(perf) {
  const at = [], slot = [], weight = [], tris = [], owner = [], back = [], order = new Map(perf.bones.map((b, i) => [b, i]));
  perf.root.updateMatrixWorld(true);
  perf.root.traverse(mesh => {
    const g = mesh.isSkinnedMesh && seen(mesh) ? mesh.geometry : null, { position, skinIndex, skinWeight } = g?.attributes || {};
    if (!skinIndex) return;
    const first = at.length / 3, base = owner.length, p = new perf.T.Vector3();
    mesh.skeleton.bones.forEach((b, j) => { owner.push(order.get(b) ?? -1); const e = mesh.skeleton.boneInverses[j].elements; for (let r = 0; r < 3; r += 1) back.push(e[r], e[r + 4], e[r + 8], e[r + 12]); });
    for (let i = 0; i < position.count; i += 1) {
      at.push(...p.fromBufferAttribute(position, i).applyMatrix4(mesh.bindMatrix).toArray());
      for (let k = 0; k < 4; k += 1) { slot.push(base + skinIndex.getComponent(i, k)); weight.push(skinWeight.getComponent(i, k)); }
    }
    const n = g.index ? g.index.count : position.count;
    for (let k = 0; k < n; k += 1) tris.push(first + (g.index ? g.index.getX(k) : k));
  });
  return { at, slot, weight, tris, owner, back };
}

/** The figure gets from its rest pose into the first one of the movement on the spot where that one stands. */
function leadIn(T, it, steps, blend, put) {
  const { perf } = it, { hips } = perf.rig, line = new Set(), place = new T.Vector3();
  for (let k = perf.parentOf[hips]; k >= 0; k = perf.parentOf[k]) line.add(k);
  perf.pose(0, it.doc, it.sources, false);
  const first = perf.bones.map(b => ({ p: b.position.clone(), q: b.quaternion.clone() })), stands = perf.bones[hips].getWorldPosition(new T.Vector3());
  for (let f = 0; f < steps; f += 1) {
    const a = smooth(f / blend);
    perf.bones.forEach((b, i) => {  // parents come first
      const from = line.has(i) ? first[i] : perf.rest[i];
      b.quaternion.slerpQuaternions(from.q, first[i].q, a);
      if (i === hips) b.parent.worldToLocal(b.position.copy(place.copy(stands).setY(perf.restWorld[i].y + (stands.y - perf.restWorld[i].y) * a)));
      else b.position.lerpVectors(from.p, first[i].p, a);
      b.updateMatrixWorld(true);
    });
    put();
  }
}

/** What the engine is given: the figure and the way of its skeleton in `dir`. */
export function giveCloth(T, it, { parts }, dir) {
  const { perf } = it, end = lengthOf(it), rate = rateOf(it), soft = parts.flatMap(p => perf.partBones[p] || []).map(n => perf.byName.get(n));
  if (!perf.skinned) throw new Error('у персонажа нет поверхности: ткань считается по модели, дайте файл самого персонажа');
  if (!soft.length) throw new Error('у персонажа нет костей одежды: ткань посчитать можно, но двигать юбку в игре нечем. Нужен скелет с костями юбки, плаща или рукавов');
  if (end < 0.2 || end > LONGEST) throw new Error(end > LONGEST ? `движение длиннее ${LONGEST} с: разрежьте его` : 'движение короче 0,2 с');
  const { at, slot, weight, tris, owner, back } = surfaceOf(perf);
  const count = Math.max(2, Math.round(end * rate) + 1), sub = Math.max(1, Math.ceil(FINE / rate - 1e-6)), step = end / (count - 1) / sub;
  const blend = Math.round(DRESS / step), lead = blend + Math.round(WAIT / step);
  const way = new Float32Array((lead + (count - 1) * sub + 1) * perf.bones.length * 12);
  let n = 0;
  const put = () => { for (const b of perf.bones) { const e = b.matrixWorld.elements; for (let r = 0; r < 3; r += 1) for (let c = 0; c < 4; c += 1) way[n++] = e[r + c * 4]; } };
  leadIn(T, it, lead, blend, put);
  const stood = () => { const p = perf.bones[perf.rig.hips].getWorldPosition(new T.Vector3()), v = perf.facing(); return { x: p.x, z: p.z, turn: Math.atan2(v.x, v.z) }; };
  let from = null;
  for (let f = 0; f <= (count - 1) * sub; f += 1) {
    perf.pose(Math.min(end, f * step), it.doc, it.sources, false);
    if (!f) from = stood();
    put();
  }
  const extra = new Set(perf.rig.parts.filter(p => p.group === 'extra' && p.id !== 'other').flatMap(p => p.bones));
  write(dir, 'points.f32', at); write(dir, 'weights.f32', weight); write(dir, 'back.f32', back); write(dir, 'way.f32', way);
  writeFileSync(join(dir, 'slots.u32'), Buffer.from(Uint32Array.from(slot).buffer)); writeFileSync(join(dir, 'tris.u32'), Buffer.from(Uint32Array.from(tris).buffer));
  // hair, a tail and the like do not press on the clothes: at rest they stand inside them as often as not
  writeFileSync(join(dir, 'figure.json'), JSON.stringify({ names: perf.names, parents: perf.parentOf, owner, soft, loose: [...extra].filter(i => !soft.includes(i)), height: perf.height,
    count, sub, step, lead, lap: perf.cyclic ? { from, to: stood() } : null }));
}

/** Where the engine put the bones of the clothes, as a piece over the whole movement: { bytes, about }. */
export function takeCloth(T, it, { parts, note }, dir) {
  const { perf } = it, { names, count, about } = JSON.parse(readFileSync(join(dir, 'made.json'), 'utf8')), rows = read(dir, 'made.f32'), end = lengthOf(it), step = end / (count - 1);
  if (rows.length !== count * names.length * 12) throw new Error('движок вернул не столько кадров, сколько у него просили');
  const own = names.map((n, k) => ({ i: perf.byName.get(n), k, turn: new Float32Array(count * 4), at: new Float32Array(count * 3) })).sort((a, b) => a.i - b.i), m = new T.Matrix4(), scale = new T.Vector3();  // parents come first
  for (let f = 0; f < count; f += 1) {
    perf.pose(Math.min(end, f * step), it.doc, it.sources, false);
    for (const { i, k, turn, at } of own) {
      const bone = perf.bones[i], v = rows.subarray((f * names.length + k) * 12, (f * names.length + k + 1) * 12);
      m.set(...v, 0, 0, 0, 1).premultiply(bone.parent.matrixWorld.clone().invert()).decompose(bone.position, bone.quaternion, scale);
      bone.updateMatrixWorld(true);
      bone.quaternion.toArray(turn, f * 4); bone.position.toArray(at, f * 3);
    }
  }
  const times = Float32Array.from({ length: count }, (_, f) => f / 30), clip = new T.AnimationClip('cloth', (count - 1) / 30, own.flatMap(({ i, turn, at }) =>
    [new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, times, turn), new T.VectorKeyframeTrack(`${perf.bones[i].name}.position`, times, at)]));
  const w = { at: 0, to: end, start: 0, step, first: 0, last: count - 1, count }, told = { ...note, parts, cloth: true, meet: false, inside: [about?.inside_body_was?.percent, about?.inside_body?.percent] }, was = { doc: it.doc, sources: it.sources };
  it.doc = structuredClone(was.doc); it.sources = { ...was.sources, strips: new Map(was.sources.strips) };
  try {
    putPiece(it, perf.source(clip), { ...told, at: 0, len: end, from: 0, rate: 1 / 30 / step }, {});
    return { bytes: pieceFile(it, w, clip, told), about };
  } finally { Object.assign(it, was); }
}
