// A skeleton whose names tell nothing is known by its build, and a bone named by a person or by the file of the rig is taken before both.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { T, figure } from './motion_man.mjs';
import { knowRig, namesByBuild } from '../src/buildbible/extensions/motion_studio/ui/bench/build.mjs';
import { sayBone, slotGroups, slotOf, swapSides } from '../src/buildbible/extensions/motion_studio/ui/bench/naming.mjs';
import { carryClip } from '../src/buildbible/extensions/motion_studio/ui/bench/carry.mjs';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { describeRig } from '../src/buildbible/extensions/motion_studio/ui/bench/rig.mjs';
import { loadModel } from '../src/buildbible/web/viewer3d.js';

/** A figure of the workshop; `named: false` — its bones are called bone_0, bone_1 … as a program that makes rigs calls them. */
async function body(name, { named = true, turn = 0, toes = true } = {}) {
  const bytes = readFileSync(new URL(`../src/buildbible/extensions/motion_studio/ui/figures/${name}.glb`, import.meta.url)).toString('base64');
  const { root } = await loadModel(`data:application/octet-stream;base64,${bytes}`, '.glb', () => 'data:,');
  const ends = [];
  if (!toes) root.traverse(o => { if (o.isBone && /ToeBase$/.test(o.name)) ends.push(o); });
  ends.forEach(o => o.removeFromParent());
  let n = 0;
  if (!named) root.traverse(o => { if (o.isBone) { o.name = `bone_${n}`; o.userData.name = o.name; n += 1; } });
  if (turn) root.rotation.y = turn * Math.PI / 180;
  return new Performer(T, root);
}
const bare = perf => perf.parentOf.map((parent, i) => ({ name: `bone_${i}`, parent, at: perf.restWorld[i].toArray() }));
const told = (rig, perf) => Object.fromEntries(Object.entries(rig.limbs).map(([id, l]) => [id, [l.upper, l.lower, l.end, l.stands ? l.toe : -1].map(i => perf.names[i] ?? '')]));

test('the figures of the workshop are known without their names as they are with them', async () => {
  for (const name of ['man', 'woman', 'cat', 'dog', 'fox', 'mouse']) {
    const perf = await body(name), { rig, by, guessed } = knowRig(bare(perf));
    assert.equal(by, 'build', name);
    const own = told(perf.rig, perf), seen = told(rig, perf);
    for (const id of ['armL', 'armR', 'legL', 'legR']) assert.deepEqual(seen[id].slice(0, 3), own[id].slice(0, 3), `${name} ${id}`);
    assert.ok(rig.hips === perf.rig.hips && !guessed, name);
  }
});

test('a nameless body stands, looks and has hands as a named one, whichever way it is turned', async () => {
  for (const turn of [0, 90, 180]) {
    const named = await body('man', { turn }), plain = await body('man', { named: false, turn });
    assert.deepEqual([plain.known.by, named.known.by], ['build', 'names']);
    assert.ok(plain.front.angleTo(named.front) < 0.01, `turned by ${turn}`);
    // by the names a finger goes with its tip, which is no joint
    for (const side of ['L', 'R']) assert.deepEqual(plain.rig.fingers[side], Object.fromEntries(Object.entries(named.rig.fingers[side]).map(([f, list]) => [f, list.slice(0, 3)])), `the fingers of ${side}, turned by ${turn}`);
  }
});

test('a movement is carried to a nameless body as to its named twin', async () => {
  const from = await figure(), named = await body('fox'), plain = await body('fox', { named: false });
  const arm = from.names[from.rig.limbs.armL.upper], leg = from.names[from.rig.limbs.legR.upper], q = (x, y, z, w) => new T.Quaternion(x, y, z, w).normalize();
  const turn = (i, by) => from.rest[i].q.clone().multiply(by).toArray(), of = name => from.byName.get(name), key = name => from.bones[of(name)].name;
  const clip = new T.AnimationClip('wave', 1, [
    new T.QuaternionKeyframeTrack(`${key(arm)}.quaternion`, [0, 1], [...turn(of(arm), q(0, 0, 0, 1)), ...turn(of(arm), q(0.3, 0.2, 0.4, 0.8))]),
    new T.QuaternionKeyframeTrack(`${key(leg)}.quaternion`, [0, 1], [...turn(of(leg), q(0, 0, 0, 1)), ...turn(of(leg), q(0.3, 0, 0, 0.9))])]);
  const pose = (perf, moved) => {
    for (const track of moved.tracks) { const dot = track.name.lastIndexOf('.'), b = perf.bones[perf.byNode.get(track.name.slice(0, dot))], what = track.name.slice(dot + 1), size = what === 'quaternion' ? 4 : 3; b[what].fromArray(track.values, track.values.length - size); }
    perf.root.updateMatrixWorld(true);
    return perf.bones.map(b => b.getWorldPosition(new T.Vector3()));
  };
  const a = pose(named, carryClip(T, from, clip, named).clip ?? carryClip(T, from, clip, named)), b = pose(plain, carryClip(T, from, clip, plain).clip ?? carryClip(T, from, clip, plain));
  const ends = ['armL', 'armR', 'legL', 'legR'].map(id => named.rig.limbs[id].end);
  assert.ok(a[ends[0]].distanceTo(named.restWorld[ends[0]]) > 0.05 * named.height, 'the hand has gone somewhere');
  for (const i of ends) assert.ok(a[i].distanceTo(b[i]) < 0.005 * named.height, `${named.names[i]}: ${a[i].distanceTo(b[i])}`);
});

test('what a person or the file of the rig calls a hand is the hand', async () => {
  const perf = await body('man', { named: false }), { armL } = perf.rig.limbs, wrist = armL.end, elbow = armL.lower;
  perf.setJoints({ reference: { format: 'rig-reference/1', title: 'Мой', bones: { leftHand: perf.names[armL.paw ?? perf.rig.fingers.L.middle[0]], leftLowerArm: perf.names[wrist], leftUpperArm: perf.names[elbow] } } });
  assert.deepEqual([perf.rig.limbs.armL.upper, perf.rig.limbs.armL.lower], [elbow, wrist]);
  assert.ok(perf.rig.limbs.armR && perf.rig.limbs.legL, 'the rest is known as before');
  perf.setJoints(null);
  assert.deepEqual([perf.rig.limbs.armL.upper, perf.rig.limbs.armL.lower, perf.rig.limbs.armL.end], [armL.upper, elbow, wrist], 'and taken back with the file');
});

test('names that tell of limbs are trusted, and a thing that is no body gets no names', async () => {
  const perf = await body('man');
  assert.equal(knowRig(perf.names.map((name, i) => ({ name, parent: perf.parentOf[i], at: perf.restWorld[i].toArray() }))).by, 'names');
  const rope = Array.from({ length: 20 }, (_, i) => ({ name: `bone_${i}`, parent: i - 1, at: [0, i * 0.1, 0] })), table = [{ name: 'bone_0', parent: -1, at: [0, 1, 0] }, ...[[-1, -1], [1, -1], [-1, 1], [1, 1]].flatMap(([x, z], k) => [0, 1, 2].map(j => ({ name: `bone_${1 + k * 3 + j}`, parent: j ? k * 3 + j : 0, at: [x, 0.9 - j * 0.45, z] })))];
  for (const thing of [rope, table]) assert.ok(namesByBuild(thing) === null && knowRig(thing).by === 'names' && !Object.keys(describeRig(thing).limbs).length);
});

test('every bone a person may name is shown as what it is, and is named with its twin', async () => {
  const perf = await body('man', { named: false }), slots = slotGroups().flatMap(([, rows]) => rows.map(([slot]) => slot));
  assert.equal(new Set(slots).size, slots.length);
  const at = Object.fromEntries(perf.names.map((name, i) => [slotOf(perf, i), name]).filter(([slot]) => slot));
  assert.deepEqual(slots.filter(slot => !at[slot]), [], 'nothing of the list is left without a bone');
  const i = perf.names.indexOf(at.leftLowerArm);
  assert.deepEqual(sayBone(perf, {}, i, 'leftLowerArm'), { leftLowerArm: at.leftLowerArm, rightLowerArm: at.rightLowerArm });
  assert.deepEqual(sayBone(perf, { rightLowerArm: 'bone_1' }, i, 'leftLowerArm'), { leftLowerArm: at.leftLowerArm, rightLowerArm: 'bone_1' }, 'what he has said of the other side himself stays');
  assert.deepEqual(sayBone(perf, { leftLowerArm: at.leftLowerArm, rightLowerArm: at.rightLowerArm, neck: 'bone_3' }, i, 'leftUpperArm'), { leftUpperArm: at.leftLowerArm, rightUpperArm: at.rightLowerArm, neck: 'bone_3' });
  assert.deepEqual(sayBone(perf, { leftLowerArm: at.leftLowerArm, rightLowerArm: at.rightLowerArm }, i, ''), {}, 'taken back on both sides');
  assert.deepEqual(sayBone(perf, {}, perf.names.indexOf(at.neck), 'neck'), { neck: at.neck });
});

test('left and right are changed for one another, and a file of another rig does not take away the word of a person', async () => {
  const perf = await body('man', { named: false, toes: false }), hand = perf.rig.limbs.armL.end, front = perf.front.clone();
  assert.ok(perf.known.guessed, 'without toes nothing tells where he looks');
  perf.setJoints({ reference: { bones: swapSides(perf) } });
  assert.equal(perf.rig.limbs.armR.end, hand);
  assert.ok(perf.front.angleTo(front) > 3, 'he looks the other way then');
  const named = swapSides(perf);
  perf.setJoints({ named, reference: { title: 'чужой', bones: { ...named, hips: 'bone_9' }, lengths: { leftUpperArm: 1, leftLowerArm: 0.1 } } });
  assert.ok(perf.reference.other);
  assert.equal(perf.rig.limbs.armL.end, hand);
});
