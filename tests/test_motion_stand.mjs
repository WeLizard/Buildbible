// A figure whose model rests on its toes stands on its feet: the man put on his toes at rest is known flat, so where every bone
// has to stand is known too.
import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, figure, laid, walker } from './motion_man.mjs';
import { straightOf } from '../src/buildbible/extensions/motion_studio/ui/bench/anatomy.mjs';
import { carryClip } from '../src/buildbible/extensions/motion_studio/ui/bench/carry.mjs';
import { newDoc } from '../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs';
import { Draft } from '../src/buildbible/extensions/motion_studio/ui/bench/draft.mjs';
import { describeRig } from '../src/buildbible/extensions/motion_studio/ui/bench/rig.mjs';
import { standBy, standOf } from '../src/buildbible/extensions/motion_studio/ui/bench/stand.mjs';
import { inspect } from '../src/buildbible/extensions/motion_studio/ui/bench/take.mjs';
import { soleOf } from '../src/buildbible/extensions/motion_studio/ui/bench/weight.mjs';

const RAD = Math.PI / 180, mm = m => `${(1000 * m).toFixed(1)} mm`, place = (perf, i) => perf.bones[i].getWorldPosition(new T.Vector3());
const near = (a, b, by, what) => assert.ok(a.distanceTo(b) < by, `${what}: ${mm(a.distanceTo(b))}`);
/** The bones of one figure in every second frame of a clip: [frame][bone] → place. */
const seen = (perf, clip) => { const sources = { base: perf.source(clip), strips: new Map() }, out = []; for (let t = 0; t <= clip.duration; t += 2 / FPS) { perf.pose(t, newDoc(), sources); out.push(perf.bones.map((_, i) => place(perf, i))); } return out; };
const kinds = (perf, clip) => [...new Set(inspect(laid(perf, clip.duration, clip.tracks)).map(m => m.kind))].sort();
const walk = await walker({ steps: 2 }), CLIP = walk.sources.base.clip;

test('a figure that rests on flat feet stands as it rests', async () => {
  const perf = await figure(), stood = standOf(perf);
  assert.ok(stood.world === perf.restWorld && stood.turn === perf.restTurn && !stood.own);
});

test('one that rests on its toes stands where it would with its feet flat: every bone, the hips so much lower', async () => {
  const flat = await figure();
  for (const tiptoe of [15, 25, 33]) for (const skinned of [true, false]) {
    const perf = await figure({ tiptoe }), { legL } = perf.rig.limbs;
    if (!skinned) { Object.assign(perf, { skinned }); assert.ok(!standOf(perf).own, 'it may as well wear shoes'); standBy(perf, perf.source(carryClip(T, walk.perf, CLIP, await figure({ tiptoe }), FPS))); }
    const { world, turn, own } = standOf(perf), by = (skinned ? 0.008 : 0.03) * perf.height;
    assert.ok(own && perf.restWorld[perf.rig.hips].y - world[perf.rig.hips].y > 0.02);
    world.forEach((p, i) => near(p, flat.restWorld[i], by, `${tiptoe}° ${skinned ? '' : 'without skin'} ${perf.names[i]}`));
    assert.ok(turn[legL.toe].angleTo(flat.restTurn[legL.toe]) < 0.5 * RAD && turn[legL.end].angleTo(flat.restTurn[legL.end]) < (skinned ? 4 : 11) * RAD);  // the heel of the man himself is 5 mm over his toes
    assert.ok(straightOf(T, perf, legL).home.angleTo(turn[legL.end]) < 2e-3, 'its limits are told from the same foot');
  }
});

test('a shoe with a heel holds the foot as it rests, yet the joint is measured from a bare one', async () => {
  const perf = await figure({ tiptoe: 33 }), { legL, legR } = perf.rig.limbs;
  for (const l of [legL, legR]) { const at = perf.restWorld[l.end].clone().addScaledVector(perf.front, -0.03), s = perf.skin.get(l.end); perf.skin.set(l.end, [...s, ...[0, 1, 2, 3].flatMap(k => [at.x + 0.002 * k, 0, at.z])]); }
  assert.ok(!standOf(perf).own);
  assert.ok(straightOf(T, perf, legL).turn.angleTo(new T.Quaternion()) > 20 * RAD);
});

test('a walk goes on flat feet on it: as on the same figure that rests flat', async () => {
  const flat = await figure(), perf = await figure({ tiptoe: 33 }), own = carryClip(T, walk.perf, CLIP, flat, FPS), made = carryClip(T, walk.perf, CLIP, perf, FPS);
  const one = seen(flat, own), two = seen(perf, made);
  let far = 0;
  one.forEach((row, f) => row.forEach((p, i) => { far = Math.max(far, p.distanceTo(two[f][i])); }));
  assert.ok(far < 0.02 * perf.height, mm(far));
  assert.deepEqual(kinds(perf, made), kinds(flat, own));
  // and the movement of such a figure goes back to one that rests flat
  const again = seen(walk.perf, carryClip(T, perf, made, walk.perf, FPS)), first = seen(walk.perf, CLIP), ends = Object.values(walk.perf.rig.limbs).filter(l => l.stands).flatMap(l => [l.end, l.toe]);
  first.forEach((row, f) => ends.forEach(i => near(row[i], again[f][i], 0.03 * perf.height, `back, frame ${2 * f} ${walk.perf.names[i]}`)));
});

test('a movement of shoes with heels saved without its figure goes on flat feet on one that stands flat', async () => {
  const shod = await figure({ tiptoe: 33 }), flat = await figure(), slope = (perf, l) => { const v = place(perf, l.toe).sub(place(perf, l.end)); return Math.asin(v.y / v.length()) / RAD; };
  const heels = new T.AnimationClip('heels', 1, shod.bones.map((b, i) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, [0, 1], [...shod.rest[i].q.toArray(), ...shod.rest[i].q.toArray()])));
  const bones = await figure({ tiptoe: 33 });
  bones.skinned = false;
  flat.pose(0.5, newDoc(), { base: flat.source(carryClip(T, bones, heels, flat, FPS)), strips: new Map() });
  for (const l of Object.values(flat.rig.limbs).filter(l => l.stands)) {
    const rest = flat.restWorld[l.toe].clone().sub(flat.restWorld[l.end]);
    assert.ok(Math.abs(slope(flat, l) - Math.asin(rest.y / rest.length()) / RAD) < 3, `${slope(flat, l)}`);
  }
  // the same bones with a walk on bare feet are told from it, and a figure opened with another movement is asked anew
  const walks = carryClip(T, walk.perf, CLIP, await figure({ tiptoe: 33 }), FPS);
  laid(bones, walks.duration, walks.tracks);
  assert.ok(standOf(bones).own);
  laid(bones, 1, heels.tracks);
  assert.ok(!standOf(bones).own);
  // heels a little up over a bare foot are not shoes: they stay up as much as on the figure with its skin
  const stood = standOf(shod);
  for (const up of [0, 8, 12, 15, 20]) {
    const q = shod.rest.map(r => r.q.clone()), world = (i, turn) => shod.bones[i].quaternion.copy(shod.bones[i].parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(turn));
    shod.bones.forEach((b, i) => { b.position.copy(shod.rest[i].p); b.quaternion.copy(q[i]); });
    shod.root.updateMatrixWorld(true);
    for (const l of Object.values(shod.rig.limbs).filter(l => l.stands)) {
      const side = new T.Vector3(0, 1, 0).cross(shod.restWorld[l.toe].clone().sub(shod.restWorld[l.end]).setY(0)).normalize();
      q[l.end] = world(l.end, new T.Quaternion().setFromAxisAngle(side, up * RAD).multiply(stood.turn[l.end])).clone();
      shod.bones[l.end].updateMatrixWorld(true);
      q[l.toe] = world(l.toe, stood.turn[l.toe]).clone();
    }
    const creep = new T.AnimationClip('creep', 1, shod.bones.map((b, i) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, [0, 1], [...q[i].toArray(), ...q[i].toArray()])));
    const got = [];
    for (const skinned of [false, true]) { const source = await figure({ tiptoe: 33 }), to = await figure(); source.skinned = skinned; to.pose(0.5, newDoc(), { base: to.source(carryClip(T, source, creep, to, FPS)), strips: new Map() }); got.push(slope(to, to.rig.limbs.legL)); }
    assert.ok(Math.abs(got[0] - got[1]) < 20 && got[0] < -35, `heels ${up}° up: ${got[0].toFixed(0)}° without skin, ${got[1].toFixed(0)}° with it`);
  }
});

test('one heel up over a bent knee: the other foot holds the body, and both stand on the floor', async () => {
  const perf = await figure({ tiptoe: 33, one: true }), flat = await figure(), { legL, legR } = perf.rig.limbs, { world, own } = standOf(perf);
  assert.ok(own && perf.restWorld[legL.end].y - flat.restWorld[legL.end].y > 0.02);
  for (const i of [perf.rig.hips, legR.end, legR.toe]) near(world[i], perf.restWorld[i], 1e-6, perf.names[i]);
  for (const i of [legL.end, legL.toe]) assert.ok(Math.abs(world[i].y - flat.restWorld[i].y) < 0.008 * perf.height, `${perf.names[i]} ${mm(world[i].y - flat.restWorld[i].y)}`);
  const still = new T.AnimationClip('still', 1, flat.bones.map((b, i) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, [0, 1], [...flat.rest[i].q.toArray(), ...flat.rest[i].q.toArray()])));
  perf.pose(0.5, newDoc(), { base: perf.source(carryClip(T, flat, still, perf, FPS)), strips: new Map() });
  for (const l of [legL, legR]) for (const i of [l.end, l.toe]) assert.ok(Math.abs(place(perf, i).y - flat.restWorld[i].y) < 0.008 * perf.height, `${perf.names[i]} ${mm(place(perf, i).y - flat.restWorld[i].y)}`);
});

test('toes that hang with their foot come down on the floor with it', async () => {
  const flat = await figure();
  for (const tiptoe of [20, 33, 45]) {
    const perf = await figure({ tiptoe, hang: true }), { legL } = perf.rig.limbs, { world, turn } = standOf(perf), off = turn[legL.toe].angleTo(flat.restTurn[legL.toe]) / RAD;
    assert.ok(off < 6, `${tiptoe}°: the toes ${off.toFixed(1)}° off the floor`);
    for (const i of [legL.end, legL.toe, perf.rig.hips]) near(world[i], flat.restWorld[i], 0.012 * perf.height, `${tiptoe}° ${perf.names[i]}`);
  }
});

test('a movement that says nothing of the toes leaves them in line with a flat sole', async () => {
  const from = await figure(), perf = await figure({ tiptoe: 33 }), { legL } = perf.rig.limbs;
  const still = new T.AnimationClip('still', 1, from.bones.map((b, i) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, [0, 1], [...from.rest[i].q.toArray(), ...from.rest[i].q.toArray()])));
  for (const l of Object.values(from.rig.limbs)) if (l.stands) { l.toe = -1; l.toes = []; }
  const sources = { base: perf.source(carryClip(T, from, still, perf, FPS)), strips: new Map() };
  perf.pose(0.5, newDoc(), sources);
  assert.ok(perf.bones[legL.toe].getWorldQuaternion(new T.Quaternion()).angleTo(perf.restTurn[legL.toe]) < 2 * RAD);
  assert.ok(Math.abs(place(perf, legL.toe).y - standOf(perf).world[legL.toe].y) < 0.005);
});

test('the draft of a video and a foot pulled under the floor stand on a flat sole as well', async () => {
  const perf = await figure({ tiptoe: 33 }), flat = await figure(), { legL } = perf.rig.limbs, world = standOf(perf).world;
  // what the reader gives of one who stands upright
  const p = Array.from({ length: 33 }, () => new T.Vector3()), r = i => flat.restWorld[i], { armL, armR, legL: a, legR: b } = flat.rig.limbs;
  [[armL, a, 0], [armR, b, 1]].forEach(([arm, leg, s]) => { [[11, arm.upper], [13, arm.lower], [15, arm.end], [23, leg.upper], [25, leg.lower], [27, leg.end]].forEach(([k, i]) => { p[k + s] = r(i).clone(); }); p[29 + s] = r(leg.end).clone().setY(0); p[31 + s] = r(leg.toe).clone().setY(0); });
  const hips = p[23].clone().add(p[24]).multiplyScalar(0.5), sure = p.map((_, k) => Number([11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32].includes(k)));
  const look = { w: 1280, h: 720, sure, world: p.map(v => v.clone().sub(hips)).map(v => [v.x, -v.y, -v.z]), flat: p.map(v => [640 + 300 * v.x, 680 - 300 * v.y]) }, draft = new Draft(perf);
  for (let k = 0; k < 30; k += 1) draft.put(look, k / 30);
  for (const i of [legL.end, legL.toe]) assert.ok(Math.abs(place(perf, i).y - world[i].y) < 0.012, `${perf.names[i]} ${mm(place(perf, i).y - world[i].y)}`);
  const doc = { ...newDoc(), floor: true }, hip = perf.bones[perf.rig.hips], low = hip.parent.worldToLocal(world[perf.rig.hips].clone().add(new T.Vector3(0, -0.1, 0))).toArray();
  const clip = new T.AnimationClip('low', 1, [new T.VectorKeyframeTrack(`${hip.name}.position`, [0, 1], [...low, ...low])]);
  perf.pose(0.5, doc, { base: perf.source(clip), strips: new Map() });
  assert.ok(place(perf, legL.end).y > world[legL.end].y - 1e-3, 'the knee gives way, not the floor');
});

test('toes that bend each by itself bend where they begin, all together', async () => {
  const toes = ['thumb', 'index', 'middle', 'ring', 'pinky'], bones = [['root.x', -1], ['thigh.l', 0], ['leg.l', 1], ['foot.l', 2], ...toes.map(f => [`c_toes_${f}1_base.l`, 3]), ...toes.map((f, k) => [`c_toes_${f}1.l`, 4 + k]), ...toes.map((f, k) => [`c_toes_${f}2.l`, 9 + k])];
  const { legL } = describeRig(bones.map(([name, parent]) => ({ name, parent }))).limbs, named = i => bones[i][0];
  assert.equal(named(legL.toe), 'c_toes_middle1.l');
  assert.deepEqual(legL.toes.map(named), toes.map(f => `c_toes_${f}1.l`));
  const common = describeRig([['pelvis', -1], ['thigh_l', 0], ['calf_l', 1], ['foot_l', 2], ['bigtoe_01_l', 3], ['ball_l', 3]].map(([name, parent]) => ({ name, parent }))).limbs.legL;
  assert.deepEqual([common.toe, common.toes], [5, [5]], 'one bone for all of them is enough');
  for (const name of ['Bip01 L Toe', 'toe_l_']) {  // told by numbers
    const five = describeRig([['pelvis', -1], ['thigh_l', 0], ['calf_l', 1], ['foot_l', 2], ...[0, 1, 2, 3, 4].map(k => [name + k, 3])].map(([n, parent]) => ({ name: n, parent }))).limbs.legL;
    assert.deepEqual([five.toe, five.toes], [6, [4, 5, 6, 7, 8]], name);
  }
  const biped = describeRig([['pelvis', -1], ['thigh_l', 0], ['calf_l', 1], ['foot_l', 2], ['Bip01 L Toe0', 3], ['Bip01 L Toe01', 4]].map(([n, parent]) => ({ name: n, parent }))).limbs.legL;
  assert.deepEqual([biped.toe, biped.toes], [4, [4]], 'one chain for all of them');
  const usual = await figure(), ball = usual.names[usual.rig.limbs.legL.toe];
  assert.match(ball, /ToeBase$/, 'the base of all the toes is not inside the foot');
  // a second toe beside the one of the man
  const perf = await figure(), { legL: leg } = perf.rig.limbs, twin = perf.bones[leg.toe].clone(false), from = await figure();
  perf.bones[leg.end].add(twin);
  twin.name = 'twin_toe'; twin.position.x += 0.01;
  const i = perf.bones.length;
  perf.root.updateMatrixWorld(true);
  perf.bones.push(twin); perf.names.push('twin_toe'); perf.parentOf.push(leg.end); perf.rig.partOf.push(perf.rig.partOf[leg.toe]); perf.byName?.set('twin_toe', i);
  perf.rest.push({ p: twin.position.clone(), q: twin.quaternion.clone(), s: twin.scale.clone() }); perf.restWorld.push(twin.getWorldPosition(new T.Vector3())); perf.restTurn.push(twin.getWorldQuaternion(new T.Quaternion()));
  leg.toes = [leg.toe, i];
  // in the air: the toes of a foot that stands lie on the floor
  const held = (i, axis, angle) => { const v = from.rest[i].q.clone().multiply(new T.Quaternion().setFromAxisAngle(axis.applyQuaternion(from.restTurn[i].clone().invert()), angle)).toArray(); return new T.QuaternionKeyframeTrack(`${from.bones[i].name}.quaternion`, [0, 1], [...v, ...v]); };
  const left = () => new T.Vector3(0, 1, 0).cross(from.front), clip = carryClip(T, from, new T.AnimationClip('toe', 1, [held(leg.upper, left(), -1), held(leg.toe, left(), -0.5)]), perf, FPS);
  const ends = ['twin_toe', perf.bones[leg.toe].name].map(name => new T.Quaternion().fromArray(clip.tracks.find(t => t.name === `${name}.quaternion`).values));
  assert.ok(ends[0].angleTo(ends[1]) < 1e-3 && ends[0].angleTo(perf.rest[leg.toe].q) > 0.4);
});

test('the sole of one that rests on its toes is the whole of it', async () => {
  const perf = await figure({ tiptoe: 33 }), flat = await figure(), long = (p, l) => { const v = soleOf(T, p, l).map(s => s.p.dot(p.front)); return Math.max(...v) - Math.min(...v); };
  assert.ok(Math.abs(long(perf, perf.rig.limbs.legL) - long(flat, flat.rig.limbs.legL)) < 0.02);
});
