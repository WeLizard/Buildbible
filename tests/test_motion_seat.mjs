// «Посадить на эталон»: the skeleton of one model in another one. The model looks and moves as it did, and the movements of the standard play on it.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { T } from './motion_man.mjs';
import { readGlb, writeGlb } from '../src/buildbible/extensions/motion_studio/ui/bench/glb.mjs';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { rollLack, withLaw } from '../src/buildbible/extensions/motion_studio/ui/bench/ownroll.mjs';
import { lookOver, numbered, seatRig } from '../src/buildbible/extensions/motion_studio/ui/bench/seat.mjs';
import { deal, pairPieces, spotOn, twistsOf } from '../src/buildbible/extensions/motion_studio/ui/bench/twists.mjs';
import { saysSeat, standardsOf } from '../src/buildbible/extensions/motion_studio/ui/bench/seats.mjs';
import { keyPart } from '../src/buildbible/extensions/motion_studio/ui/bench/things.mjs';
import { loadModel } from '../src/buildbible/web/viewer3d.js';

const bytesOf = name => { const b = readFileSync(new URL(`../src/buildbible/extensions/motion_studio/ui/figures/${name}.glb`, import.meta.url)); return b.buffer.slice(b.byteOffset, b.byteOffset + b.length); };
async function model(buffer) {
  const { root, clips } = await loadModel(`data:application/octet-stream;base64,${Buffer.from(numbered(buffer)).toString('base64')}`, '.glb', () => 'data:,');
  return { buffer, clips, perf: new Performer(T, root) };
}
/** The same file with bones called bone_0, bone_1 … */
function nameless(buffer) {
  const { json, bin } = readGlb(buffer);
  [...new Set(json.skins.flatMap(s => s.joints))].forEach((node, n) => { json.nodes[node].name = `bone_${n}`; });
  return writeGlb({ json, bin });
}
async function seated(standardBytes, modelBytes) {
  const standard = await model(standardBytes), own = await model(modelBytes), { buffer, apart, report } = seatRig(T, standard, own), made = { ...await model(buffer), apart };
  return { standard, own, made, report, seen: lookOver(T, standard, own, made) };
}

test('a model on the skeleton of another one looks and moves as it did, and takes the poses of the other', async () => {
  for (const [standard, own] of [['fox', 'man'], ['man', 'fox'], ['cat', 'dog'], ['dog', 'mouse']]) {
    const { made, seen, report, ...it } = await seated(bytesOf(standard), bytesOf(own)), what = `${own} on ${standard}`;
    assert.ok(seen.rest_mm < 0.05, `${what}: the skin has gone by ${seen.rest_mm} mm`);
    assert.ok(seen.clips_mm < 0.5, `${what}: in the clips it has gone by ${seen.clips_mm} mm`);
    assert.ok(seen.pose_deg < 0.5, `${what}: ${seen.pose_at} is off by ${seen.pose_deg}°`);
    const limbs = perf => Object.fromEntries(Object.entries(perf.rig.limbs).map(([id, l]) => [id, [l.upper, l.lower, l.end].map(i => perf.names[i])]));
    assert.deepEqual(limbs(made.perf), limbs(it.standard.perf), what);
    assert.deepEqual([report.clips, made.clips.map(c => c.name)], [it.own.clips.length, it.own.clips.map(c => c.name)], what);
    assert.equal(new Set(made.perf.names).size, made.perf.names.length, `${what}: two bones are called alike`);
  }
});

test('the characters of the project stand first among the standards, and every other file is under them', () => {
  const file = (path, source = 'product') => ({ source, path, name: path.split('/').pop() });
  const take = n => file(`assets/take-${n}/revs/${String(n).repeat(64)}/clip.glb`, 'companion');
  const models = [take(1), take(2), file('art/npc/actor/models/actor.glb'), file('art/props/cup.glb'), file('art/characters/lynx/models/lynx.glb'), file('art/characters/bear/models/bear.glb'), file('art/characters/bear/bear.fbx')];
  const data = { groups: [{ track: 'a', title: 'Актёр' }, { track: 'b', title: 'Барс' }], movements: [{ track: 'a', names: ['actor'], steps: [] }, { track: 'b', names: ['lynx'], steps: [] }] };
  const shown = (...args) => standardsOf(...args).map(rows => rows.map(r => r.title));
  const rest = ['clip.glb (assets/take-1, версия 111111)', 'clip.glb (assets/take-2, версия 222222)', 'cup.glb (art/props)'];
  assert.deepEqual(shown({ models }, data, ''), [['Актёр · actor.glb', 'Барс · lynx.glb', 'bear · bear.glb'], rest]);
  assert.deepEqual(shown({ models }, data, 'product:art/characters/lynx/models/lynx.glb')[0], ['Актёр · actor.glb', 'bear · bear.glb'], 'the open model is not its own standard');
  assert.deepEqual(shown({ models: [take(1), file('b/cup.glb'), file('a/cup.glb')] }, undefined, ''), [[], [rest[0], 'cup.glb (a)', 'cup.glb (b)']]);
  const other = file(`assets/kept/revs/${'a'.repeat(64)}/actor.glb`, 'companion'), twins = [1, 2].map(n => file(`assets/twin/revs/${'b'.repeat(6)}${String(n).repeat(58)}/clip.glb`, 'companion'));
  assert.deepEqual(shown({ models: [...models, other] }, data, '')[0].slice(0, 2), ['Актёр · actor.glb (art/npc/actor/models)', 'Актёр · actor.glb (assets/kept, версия aaaaaa)'], 'two files of one character');
  assert.deepEqual(shown({ models: twins }, data, '')[1], twins.map(f => `companion:${f.path}`));
  // a version the movements are bound to, whose copy has gone: it cannot be given to a job
  const gone = { ...data, ways: { a: { character: 'companion:assets/rig/revs/01/upload.glb' } } };
  for (const { key } of standardsOf({ models }, gone, '').flat()) assert.ok(models.some(m => `${m.source}:${m.path}` === key), key);
});

test('a clip of the standard plays on the seated model as it is, and its hands stay on their way', async () => {
  const { standard, made } = await seated(bytesOf('fox'), bytesOf('woman')), walk = standard.clips.find(c => c.name === 'Шаг');
  for (const part of [0.2, 0.6]) {
    const way = [standard.perf, made.perf].map(p => {
      const mixer = new T.AnimationMixer(p.root); mixer.clipAction(walk).play(); mixer.setTime(walk.duration * part); p.root.updateMatrixWorld(true);
      const at = name => p.bones[p.byName.get(name)].getWorldPosition(new T.Vector3()), { armL, legR } = standard.perf.rig.limbs;
      return [armL, legR].flatMap(l => [[l.upper, l.lower], [l.lower, l.end]]).map(([a, b]) => at(standard.perf.names[b]).sub(at(standard.perf.names[a])));
    });
    way[0].forEach((v, i) => assert.ok(v.angleTo(way[1][i]) * 180 / Math.PI < 1, `the bone ${i} at ${part}: ${v.angleTo(way[1][i]) * 180 / Math.PI}°`));
  }
});

test('a skeleton whose names tell nothing is a standard too, and gives its names', async () => {
  const { made, seen } = await seated(nameless(bytesOf('man')), bytesOf('fox'));
  assert.ok(seen.rest_mm < 0.05 && seen.pose_deg < 0.5, JSON.stringify(seen));
  assert.match(made.perf.names[made.perf.rig.limbs.armL.end], /^bone_\d+$/);
});

test('the joints of the seated model bend as the standard has told, and it carries that inside', async () => {
  const rules = { limits: { elbow: { bend: 120 } }, reference: { title: 'Fox', hinges: { leftLowerArm: [0.1, 0.2, -1], rightLowerLeg: [1, 0.1, 0] }, zero: { leftFoot: [-20, 5, 0], rightHand: [0, 12, 3] }, rolls: { leftUpperArm: { round: [0.05, 0.01, 0.03], to: [-0.02, 0.06, -0.08] }, rightUpperLeg: 0 } } };
  const standard = await model(bytesOf('fox')), own = await model(bytesOf('man'));
  standard.perf.setJoints(rules);
  const { buffer, report } = seatRig(T, { ...standard, title: 'fox', rules }, own), made = await model(buffer), inside = readGlb(buffer).json.asset.extras.buildbible_rig;
  assert.equal(report.joints, true);
  assert.deepEqual([inside.limits, inside.reference.format, inside.reference.title], [{ joints: rules.limits }, 'rig-reference/1', 'Fox']);
  made.perf.setJoints({ limits: inside.limits.joints, reference: inside.reference });
  const [S, N] = [standard.perf, made.perf], near = (a, b) => a.angleTo(b) * 180 / Math.PI;
  assert.ok(N.reference && !N.reference.other && !N.reference.lost.length, JSON.stringify(N.reference));
  assert.equal(N.names[N.rig.limbs.armR.end], S.names[S.rig.limbs.armR.end]);
  for (const id of ['armL', 'legR']) assert.ok(near(S.reference.hinges.get(S.rig.limbs[id]), N.reference.hinges.get(N.rig.limbs[id])) < 0.01, `${id}: the axis in the bone is another`);
  for (const id of ['legL', 'armR']) {  // the level of a foot and the straight of a hand are the same turns of the same bones
    const level = p => p.reference.zero.get(p.rig.limbs[id].end).clone().multiply(p.restTurn[p.rig.limbs[id].end]);
    assert.ok(near(level(S), level(N)) < 0.05, `${id}: ${near(level(S), level(N))}°`);
  }
  // the clips of the standard turn the same bones the same way, so its upper bones have to be rolled as in the standard, however the model rests
  const law = (p, id) => p.reference.rolls.get(p.rig.limbs[id].upper), of = (p, id) => { const l = p.rig.limbs[id], line = p.rest[l.lower].p.clone().normalize(); return withLaw({ i: l.upper, line, axis: line.clone().applyQuaternion(p.rest[l.upper].q) }, law(p, id)); };
  law(S, 'armL').law.aim.forEach((v, k) => assert.ok(Math.abs(v - law(N, 'armL').law.aim[k]) < 1e-3, `the roll of the arm: ${law(N, 'armL').law.aim}`));
  assert.deepEqual([law(N, 'legR').law, law(N, 'armR')], [null, undefined]);
  for (const id of ['armL', 'legR']) {
    const [rest, other] = [S, N].map(p => p.rest[p.rig.limbs[id].upper].q);
    assert.ok(near(rest, other) > 5, `${id}: both rest alike, this tells nothing`);
    for (const v of [[0, 0, 0], [40, 0, 0], [0, 35, -50], [-60, 20, 10], [15, -80, 30]]) {
      const now = new T.Quaternion().setFromEuler(new T.Euler(...v.map(x => x * Math.PI / 180))).multiply(rest), [a, b] = [[S, rest], [N, other]].map(([p, q]) => rollLack(of(p, id), now.clone().multiply(q.clone().invert())) * 180 / Math.PI);
      assert.ok(Math.abs(a - b) < 0.1, `${id}, ${v}: ${a.toFixed(2)}° in the standard, ${b.toFixed(2)}° here`);
    }
  }
  const plain = seatRig(T, { ...(await model(bytesOf('fox'))), title: 'fox' }, own), said = readGlb(plain.buffer).json.asset.extras.buildbible_rig;
  assert.deepEqual([plain.report.joints, said.limits, said.reference.hinges, said.reference.title], [false, undefined, undefined, 'fox']);
});

/** The man with something else in his file: `change(json, add)`, where `add(values, type)` puts a row of numbers in and gives its number. */
function changed(change, from = bytesOf('man')) {
  const { json, bin } = readGlb(from), parts = [bin]; let size = bin.length;
  const add = (values, type) => {
    const row = values instanceof Uint8Array ? values : new Uint8Array(Float32Array.from(values).buffer), wide = { SCALAR: 1, VEC3: 3, VEC4: 4 }[type], pad = new Uint8Array(-size & 3);
    json.bufferViews.push({ buffer: 0, byteOffset: size + pad.length, byteLength: row.length }); parts.push(pad, row); size += pad.length + row.length;
    return json.accessors.push({ bufferView: json.bufferViews.length - 1, componentType: 5126, count: values.length / wide, type, ...(type === 'SCALAR' ? { min: [Math.min(...values)], max: [Math.max(...values)] } : {}), ...(type === 'VEC3' ? { min: [-9, -9, -9], max: [9, 9, 9] } : {}) }) - 1;
  };
  change(json, add, name => json.nodes.findIndex(n => n.name === `mixamorig:${name}`));
  const whole = new Uint8Array(size); let to = 0; for (const p of parts) { whole.set(p, to); to += p.length; }
  json.buffers[0].byteLength = size;
  return writeGlb({ json, bin: whole });
}
const clip = (json, rows) => { json.animations = [{ name: 'one', samplers: rows.map(([input, output, interpolation = 'LINEAR']) => ({ input, output, interpolation })), channels: rows.map(([, , , node, path], sampler) => ({ sampler, target: { node, path } })) }]; };
const turned = (json, node, by) => { const n = json.nodes[node], q = new T.Quaternion().fromArray(n.rotation || [0, 0, 0, 1]); return q.multiply(new T.Quaternion().setFromAxisAngle(new T.Vector3(1, 0.3, 0).normalize(), by)).toArray(); };

test('a clip of any kind is told anew as it was, at every moment', async () => {
  const cases = {
    'the node over the skeleton is carried about': (json, add, of) => {
      const arm = json.nodes.findIndex(n => n.children?.includes(of('Hips'))), put = v => (json.nodes[arm].translation || [0, 0, 0]).map((c, i) => c + v[i]);
      clip(json, [[add([0, 0.2, 0.3, 0.4, 1], 'SCALAR'), add([[0, 0, 0], [0, 0, 0], [0.4, 0, 1.8], [0, 0, 0], [0, 0, 0]].flatMap(put), 'VEC3'), 'LINEAR', arm, 'translation']]);
    },
    'a hand is hidden for a while': (json, add, of) => clip(json, [[add([0, 0.2, 0.35, 1], 'SCALAR'), add([1, 1, 1, 0, 0, 0, 1, 1, 1, 1, 1, 1], 'VEC3'), 'STEP', of('LeftHand'), 'scale'],
      [add([0, 1], 'SCALAR'), add([0, 0.5].flatMap(a => turned(json, of('LeftForeArm'), a)), 'VEC4'), 'LINEAR', of('LeftForeArm'), 'rotation']]),
    'an arm jumps from a key to a key': (json, add, of) => clip(json, [[add([0, 0.21, 0.37, 1], 'SCALAR'), add([0, 1.2, -0.4, 0.3].flatMap(a => turned(json, of('LeftForeArm'), a)), 'VEC4'), 'STEP', of('LeftForeArm'), 'rotation']]),
    'an arm goes along a curve': (json, add, of) => clip(json, [[add([0, 0.5, 1], 'SCALAR'), add([0, 1, 0].flatMap(a => [0, 0, 0, 0, ...turned(json, of('RightArm'), a), 0, 0, 0, 0]), 'VEC4'), 'CUBICSPLINE', of('RightArm'), 'rotation']]),
  };
  for (const [what, change] of Object.entries(cases)) {
    const { seen, made } = await seated(bytesOf('fox'), changed(change));
    assert.ok(seen.rest_mm < 0.05 && seen.clips_mm < 1, `${what}: ${JSON.stringify(seen)}`);
    assert.ok(made.clips[0].tracks.every(t => t.values.every(Number.isFinite) && t.times.every(Number.isFinite)), `${what}: not a number in the file`);
  }
});

/** The figure with pieces that share out the twist of its left forearm: `spots` — [name, where along the forearm it holds the most, how: `on` — what it
 *  hangs on instead of the forearm, `most` — how much of a point it holds at most, `put` — it is a thing put on: it holds its own stretch whole]. */
async function twisting(name, spots) {
  const buffer = bytesOf(name), { perf } = await model(buffer), { json, bin } = readGlb(buffer), { upper, lower, end } = perf.rig.limbs.armL, parts = [bin], tables = new Map();
  let size = bin.length;
  const add = (values, type, componentType) => {
    const row = new Uint8Array(values.buffer), pad = new Uint8Array(-size & 3);
    json.bufferViews.push({ buffer: 0, byteOffset: size + pad.length, byteLength: row.length }); parts.push(pad, row); size += pad.length + row.length;
    return json.accessors.push({ bufferView: json.bufferViews.length - 1, componentType, count: values.length / { VEC4: 4, MAT4: 16 }[type], type }) - 1;
  };
  const from = perf.restWorld[lower], to = perf.restWorld[end], at = spotOn(from, to), knots = [[lower, 0], ...spots.map(([, s], n) => [n, s])];
  const world = spots.map(([, s]) => perf.bones[lower].matrixWorld.clone().setPosition(from.clone().lerp(to, s)));
  spots.forEach(([called, , { on } = {}], n) => {
    const p = new T.Vector3(), q = new T.Quaternion(), s = new T.Vector3(), over = on === 'upper' ? upper : lower, node = perf.bones[over].userData.seat_node; perf.bones[over].matrixWorld.clone().invert().multiply(world[n]).decompose(p, q, s);
    (json.nodes[node].children ??= []).push(json.nodes.push({ name: called, translation: p.toArray(), rotation: q.toArray(), scale: s.toArray() }) - 1);
  });
  const first = json.nodes.length - spots.length;
  perf.root.traverse(m => {
    if (!m.isSkinnedMesh) return;
    let o = m; while (o.userData.seat_node === undefined) o = o.parent;
    const told = json.nodes[o.userData.seat_node], skin = json.skins[told.skin], mine = m.skeleton.bones.indexOf(perf.bones[lower]), wide = m.skeleton.bones.length, list = []; perf.root.traverse(x => { if (x.isMesh && (x === m || x.parent === m.parent && m.parent === o)) list.push(x); });
    if (mine < 0) return;
    const { skinIndex: J, skinWeight: W } = m.geometry.attributes, joints = Uint16Array.from({ length: 4 * J.count }, (_, k) => J.getComponent(k >> 2, k % 4)), weights = Float32Array.from({ length: 4 * J.count }, (_, k) => W.getComponent(k >> 2, k % 4));
    for (let k = 0; k < J.count; k += 1) {
      const s = Math.min(knots.at(-1)[1], Math.max(0, at(m.getVertexPosition(k, new T.Vector3()).applyMatrix4(m.matrixWorld)).s)), n = Math.max(1, knots.findIndex(([, x]) => x >= s)), way = (s - knots[n - 1][1]) / (knots[n][1] - knots[n - 1][1]), { most = 1, put } = spots[n - 1][2] || {}, part = put ? Number(way > 0.6 && way < 0.9) : way * most;
      deal(joints, weights, 4 * k, mine, [[n === 1 ? mine : wide + n - 2, 1 - part], [wide + n - 1, part]]);
    }
    Object.assign(json.meshes[told.mesh].primitives[Math.max(0, list.indexOf(m))].attributes, { JOINTS_0: add(joints, 'VEC4', 5123), WEIGHTS_0: add(weights, 'VEC4', 5126) });
    tables.set(skin, [...m.skeleton.boneInverses, ...world.map(w => w.clone().invert().multiply(perf.bones[lower].matrixWorld).multiply(m.skeleton.boneInverses[mine]))]);
  });
  for (const [skin, ties] of tables) { spots.forEach((_, n) => skin.joints.push(first + n)); skin.inverseBindMatrices = add(Float32Array.from(ties.flatMap(x => x.toArray())), 'MAT4', 5126); }
  const whole = new Uint8Array(size); let put = 0; for (const p of parts) { whole.set(p, put); put += p.length; }
  json.buffers[0].byteLength = size;
  return writeGlb({ json, bin: whole });
}

/** Each piece turned round the line of the left forearm by its share of a right angle. */
const turn = shares => (perf, axis) => { for (const [name, part] of Object.entries(shares)) { const b = perf.bones[perf.byName.get(name)], q = b.getWorldQuaternion(new T.Quaternion()), up = b.parent.getWorldQuaternion(new T.Quaternion()).invert(); b.quaternion.copy(up.multiply(new T.Quaternion().setFromAxisAngle(axis, part * Math.PI / 2)).multiply(q)); } };
/** How the skin is wrung at every third of the left forearm after `move`; `pieces` — what holds it besides the forearm and the hand. */
function wrung(perf, pieces, move) {
  const { lower, end } = perf.rig.limbs.armL, from = perf.restWorld[lower], at = spotOn(from, perf.restWorld[end]), axis = perf.restWorld[end].clone().sub(from).normalize(), sums = [0, 1, 2].map(() => [0, 0]), rows = [];
  perf.root.updateMatrixWorld(true);
  const arm = new Set([lower, end, ...pieces.map(n => perf.byName.get(n))]), number = new Map(perf.bones.map((b, i) => [b, i]));
  perf.root.traverse(m => { if (!m.isSkinnedMesh) return; const { skinIndex: J, skinWeight: W } = m.geometry.attributes; for (let k = 0; k < J.count; k += 1) {
    let own = 0; for (let c = 0; c < 4; c += 1) if (arm.has(number.get(m.skeleton.bones[J.getComponent(k, c)]))) own += W.getComponent(k, c);
    const { s, off } = at(m.getVertexPosition(k, new T.Vector3()).applyMatrix4(m.matrixWorld)); if (own > 0.99 && s > 0 && s < 1) rows.push([m, k, s, off]);
  } });
  move(perf, axis);
  perf.root.updateMatrixWorld(true);
  for (const [m, k, s, off] of rows) { const now = at(m.getVertexPosition(k, new T.Vector3()).applyMatrix4(m.matrixWorld)).off, a = Math.atan2(off.clone().cross(now).dot(axis), off.dot(now)), row = sums[Math.floor(s * 3)]; row[0] += Math.sin(a); row[1] += Math.cos(a); }
  return sums.map(([y, x]) => Math.atan2(y, x) * 180 / Math.PI);
}

test('the pieces that share out a twist get their part of the skin of a model that had none', async () => {
  const shares = { twist_a: 1 / 3, twist_b: 2 / 3, twist_c: 1 }, { standard, made, report, seen } = await seated(await twisting('man', [['twist_a', 1 / 3], ['twist_b', 2 / 3], ['twist_c', 0.95]]), bytesOf('woman'));
  assert.deepEqual(twistsOf(T, standard.perf).map(g => [g.limb, g.what, g.pieces.map(i => standard.perf.names[i])]), [['armL', 'lower', Object.keys(shares)]]);
  assert.equal(report.twists, 3);
  assert.ok(seen.rest_mm < 0.05 && seen.clips_mm < 0.5 && seen.pose_deg < 0.5, JSON.stringify(seen));
  const [was, now] = [standard.perf, made.perf].map(p => wrung(p, Object.keys(shares), turn(shares)));
  assert.ok(was[0] > 5 && was[1] > was[0] + 15 && was[2] > was[1] + 15, `the standard itself is wrung otherwise: ${was}`);
  now.forEach((v, i) => assert.ok(Math.abs(v - was[i]) < 10, `the third ${i} is wrung by ${v}°, in the standard by ${was[i]}°`));
});

test('a palm that rests otherwise than in the standard is shared out too: the skin does not break at the wrist', async () => {
  const own = await model(bytesOf('woman')), names = ['twist_a', 'twist_b', 'twist_c'];
  // the hand of the standard is made to rest a good way round from where that of the model does
  const spots = names.map((n, i) => [n, [1 / 3, 2 / 3, 0.95][i]]), standard = await model(await twisting('man', spots)), by = 70 * Math.PI / 180, S = standard.perf, hand = S.rig.limbs.armL.end, wrist = S.restWorld[hand].clone(), way = wrist.clone().sub(S.restWorld[S.rig.limbs.armL.lower]).normalize();
  const q = new T.Quaternion().setFromAxisAngle(way, by);
  for (const i of [hand, ...[...S.names.keys()].filter(i => S.rig.partOf[i] === 'fingersL')]) { S.restTurn[i].premultiply(q); S.restWorld[i].sub(wrist).applyQuaternion(q).add(wrist); }
  const made = await model(seatRig(T, standard, own).buffer), turns = new Map([...names, S.names[hand]].map(n => { const i = S.byName.get(n), up = S.parentOf[i]; return [n, S.restTurn[up].clone().invert().multiply(S.restTurn[i])]; }));
  let whole = 0;
  const now = wrung(made.perf, names, (perf, axis) => {
    const b = perf.bones[perf.byName.get(S.names[hand])], was = b.getWorldQuaternion(new T.Quaternion());
    turns.forEach((q, n) => perf.bones[perf.byName.get(n)].quaternion.copy(q)); perf.root.updateMatrixWorld(true);
    const d = b.getWorldQuaternion(new T.Quaternion()).multiply(was.invert()); whole = 2 * Math.atan2(d.x * axis.x + d.y * axis.y + d.z * axis.z, d.w) * 180 / Math.PI; whole -= 360 * Math.round(whole / 360);
  });
  assert.ok(Math.abs(whole) > 50, `the hands rest alike: ${whole}°`);
  const parts = now.map(v => v / whole);
  assert.ok(parts[0] > 0.1 && parts[1] > parts[0] + 0.1 && parts[2] > 0.7 && parts[2] < 1.1, `of ${whole}° the thirds of the forearm take ${parts}`);
});

test('the pieces a model has become those of the standard, and one too many goes with the nearest', async () => {
  const shares = { twist_a: 1 / 3, twist_b: 2 / 3 }, { made, report, seen } = await seated(await twisting('man', [['twist_a', 1 / 3], ['twist_b', 2 / 3]]), await twisting('man', [['own_twist_1', 0.3], ['own_twist_2', 0.6], ['own_twist_3', 0.9]]));
  assert.ok(seen.rest_mm < 0.05 && seen.clips_mm < 1, JSON.stringify(seen));
  assert.equal(report.twists, 0);
  const { perf } = made, left = perf.names.filter(n => n.startsWith('own_twist'));
  assert.equal(left.length, 1);
  assert.ok(perf.byName.has('twist_a') && perf.byName.has('twist_b'));
  assert.match(perf.names[perf.parentOf[perf.byName.get(left[0])]], /^twist_[ab]$/);
  const now = wrung(perf, [...Object.keys(shares), ...left], turn(shares));
  assert.ok(now[0] > 10 && now[1] > now[0] + 5 && now[2] > now[1] + 5, String(now));
});

const THREE_PIECES = [['twist_a', 1 / 3], ['twist_b', 2 / 3], ['twist_c', 0.95]];

test('a file that stands otherwise than its skin was bound keeps its skin where it is', async () => {
  const own = changed((json, add, of) => { for (const [name, by] of [['LeftForeArm', 0.9], ['LeftArm', -0.4]]) json.nodes[of(name)].rotation = turned(json, of(name), by); });
  const { report, seen } = await seated(await twisting('man', THREE_PIECES), own);
  assert.equal(report.twists, 3);
  assert.ok(seen.rest_mm < 0.05 && seen.clips_mm < 1, JSON.stringify(seen));
});

test('a piece that is nowhere the first to hold the skin goes over with the others', async () => {
  const { report, seen } = await seated(await twisting('man', [['twist_a', 0.5], ['twist_b', 0.95, { most: 0.3 }]]), bytesOf('woman'));
  assert.equal(report.twists, 2);
  assert.ok(seen.rest_mm < 0.05 && seen.clips_mm < 1, JSON.stringify(seen));
});

test('one mesh on two skeletons and a table that is packed are shared out too', async () => {
  const twins = changed(json => {
    const told = json.nodes.find(n => n.skin !== undefined);
    json.skins.push(structuredClone(json.skins[told.skin]));
    json.scenes[json.scene || 0].nodes.push(json.nodes.push({ name: 'twin', mesh: told.mesh, skin: json.skins.length - 1 }) - 1);
  });
  const packed = changed((json, add) => {  // what differs is told apart: here the first point, by what it is anyway
    const { attributes } = json.meshes[json.nodes.find(n => n.skin !== undefined).mesh].primitives[0], acc = json.accessors[attributes.WEIGHTS_0], view = json.bufferViews[acc.bufferView], size = { 5121: 1, 5123: 2, 5126: 4 }[acc.componentType];
    const { bin } = readGlb(bytesOf('man')), from = (view.byteOffset || 0) + (acc.byteOffset || 0), first = Uint8Array.from(bin.subarray(from, from + 4 * size)), views = [new Uint8Array(4), first].map(v => json.accessors[add(v, 'SCALAR')].bufferView);
    json.accessors.splice(-2);
    acc.sparse = { count: 1, indices: { bufferView: views[0], componentType: 5123 }, values: { bufferView: views[1] } };
  });
  for (const [what, own] of Object.entries({ twins, packed })) {
    const { made, report, seen } = await seated(await twisting('man', THREE_PIECES), own), held = [];
    assert.equal(report.twists, 3, what);
    assert.ok(seen.rest_mm < 0.05 && seen.clips_mm < 1, `${what}: ${JSON.stringify(seen)}`);
    made.perf.root.traverse(m => { if (!m.isSkinnedMesh) return; const k = m.skeleton.bones.findIndex(b => b.name === 'twist_b'), { skinIndex: J, skinWeight: W } = m.geometry.attributes; let sum = 0; for (let n = 0; n < J.count; n += 1) for (let c = 0; c < 4; c += 1) if (J.getComponent(n, c) === k) sum += W.getComponent(n, c); held.push(sum); });
    assert.equal(held.filter(v => v > 1).length, what === 'twins' ? 2 : 1, `${what}: ${held}`);
  }
});

test('a piece that hangs beside its bone goes with it between the keys too, by as few keys as it takes', async () => {
  const bend = (json, add, of) => clip(json, [[add([0, 1], 'SCALAR'), add([0, 1.5].flatMap(a => turned(json, of('LeftForeArm'), a)), 'VEC4'), 'LINEAR', of('LeftForeArm'), 'rotation']]);
  const { made, report, seen } = await seated(await twisting('man', THREE_PIECES.map(([name, s]) => [name, s, { on: 'upper' }])), changed(bend));
  assert.equal(report.twists, 3);
  assert.ok(seen.clips_mm < 0.5, JSON.stringify(seen));
  const keys = made.clips[0].tracks.filter(t => /^twist_/.test(t.name)).map(t => t.times.length);
  assert.ok(keys.length && Math.max(...keys) < 60 && Math.max(...keys) > 3, `keys: ${keys}`);
  // and a piece of its own that is the piece of the standard now, and hangs elsewhere
  const other = await seated(await twisting('man', [['twist_a', 0.6, { on: 'upper' }]]), changed(bend, await twisting('man', [['own_twist', 0.6]])));
  assert.ok(other.seen.clips_mm < 0.5, JSON.stringify(other.seen));
  assert.ok(other.made.perf.byName.has('twist_a') && !other.made.perf.byName.has('own_twist'));
});

test('a thing put on an arm is no piece of it', async () => {
  for (const spot of [['forearm_extra', 0.7, { put: true }], ['LeftForearm_bracer', 0.7]]) assert.deepEqual(twistsOf(T, (await model(await twisting('man', [spot]))).perf), [], spot[0]);
  assert.equal(twistsOf(T, (await model(await twisting('man', [['LeftForearm_helper', 0.7]]))).perf).length, 1);
});

test('pieces are paired in order, the nearest stretches first', () => {
  assert.deepEqual(pairPieces([['a', 0.3], ['b', 0.7]], [[1, 0.1], [2, 0.3], [3, 0.8]]), [['a', 2], ['b', 3]]);
  assert.deepEqual(pairPieces([['a', 0.3]], []), []);
});

test('a share of the skin is dealt within its four places, the whole weight stays', () => {
  const joints = [5, 7, 0, 0], weights = [0.75, 0.25, 0, 0];
  assert.ok(deal(joints, weights, 0, 5, [[5, 0.2], [8, 0.5], [9, 0.3]]));
  assert.deepEqual([joints.slice().sort(), weights.reduce((a, b) => a + b, 0)], [[5, 7, 8, 9], 1]);
  const full = [5, 1, 2, 3], own = [0.4, 0.3, 0.2, 0.1];
  deal(full, own, 0, 5, [[5, 0.4], [8, 0.6]]);
  assert.deepEqual([full, own], [[8, 1, 2, 3], [0.4, 0.3, 0.2, 0.1]]);
});

test('a thing that is a joint itself stays where it is', async () => {
  const held = changed((json, add, of) => { json.meshes.push({ primitives: [{ attributes: { POSITION: add([0, 0, 0, 0.3, 0, 0, 0, 0.3, 0.05], 'VEC3') } }] }); json.nodes[of('RightHand')].mesh = json.meshes.length - 1; });
  const { seen, made } = await seated(bytesOf('fox'), held);
  assert.ok(seen.rest_mm < 0.05 && seen.clips_mm < 0.5, JSON.stringify(seen));
  assert.equal(made.apart.size, 1);
});

test('what has gone wrong is seen wherever in the clip it is', async () => {
  const own = changed((json, add, of) => clip(json, [[add([0, 0.2, 0.3, 0.4, 1], 'SCALAR'), add([0, 0, 1, 0, 0].flatMap(a => turned(json, of('LeftArm'), a)), 'VEC4'), 'LINEAR', of('LeftArm'), 'rotation']]));
  const { standard, own: it, made } = await seated(bytesOf('fox'), own);
  made.clips[0].tracks.forEach(t => { if (t.name.includes('upper_armL')) for (let i = 4; i < t.values.length; i += 1) t.values[i] = t.values[i % 4]; });
  assert.ok(lookOver(T, standard, it, made).clips_mm > 50);
});

test('a man is not put on a cat', async () => {
  const [cat, man] = [await model(bytesOf('cat')), await model(bytesOf('man'))];
  assert.throws(() => seatRig(T, cat, man), /эталон стоит на четырёх лапах/);
  assert.throws(() => seatRig(T, man, cat), /эталон стоит на двух ногах/);
});

test('what came of it is said in words', () => {
  globalThis.BBWords = { plural: (n, one, few, many) => (n % 10 === 1 && n % 100 !== 11 ? one : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? few : many) };
  const [done, look] = saysSeat({ bones: 52, added: 3, kept: 12, absent: [], clips: 1, known: { standard: 'names', model: 'names', guessed: false } });
  assert.equal(done, 'Общих костей 52, добавлено 3, своих осталось 12. Кожа не сдвинулась, поза эталона сошлась. Пересчитан 1 клип.');
  assert.equal(look, '');
  assert.match(saysSeat({ bones: 40, added: 24, kept: 0, absent: [], clips: 0, known: {}, joints: false, twists: 24 })[0], /делят между собой кости скрутки эталона/);
  const [, warned] = saysSeat({ bones: 20, added: 9, kept: 0, absent: ['a', 'b', 'c', 'd', 'e'], clips: 0, known: { standard: 'names', model: 'build', guessed: true } });
  assert.match(warned, /a, b, c, d и ещё 1\..*Кости модели узнаны по строению.*перепутаны/);
});

test('a long name goes into the key of a job in whole letters', () => {
  const name = 'Очень длинное имя персонажа.glb', part = keyPart(name, 90);
  assert.ok(part.length <= 90 && name.startsWith(decodeURIComponent(part)));
  assert.equal(decodeURIComponent(keyPart('hero.glb', 90)), 'hero.glb');
});
