// The animation bench: parts of a skeleton, corrections, held feet, the outgoing clip.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';
import { describeRig } from '../src/buildbible/extensions/motion_studio/ui/bench/rig.mjs';
import { History, correct, dropKeys, envelope, evalCurve, layerKeys, moveKeys, newDoc, putKey, touchedBones } from '../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs';
import { join } from '../src/buildbible/extensions/motion_studio/ui/bench/deform.mjs';
import { Performer, jumps } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { CHAIN, FLOOR, RATE, Rope, drivenBones } from '../src/buildbible/extensions/motion_studio/ui/bench/springs.mjs';
import { bendOf } from '../src/buildbible/extensions/motion_studio/ui/bench/anatomy.mjs';
import { capsuleOf } from '../src/buildbible/extensions/motion_studio/ui/bench/girth.mjs';
import { FITS, bodyCapsules, fewFor, refit, standsOut, thicken } from '../src/buildbible/extensions/motion_studio/ui/bench/bodyfit.mjs';
import { UNITY_CODE } from '../src/buildbible/extensions/motion_studio/ui/bench/unity.mjs';
import { usualAuto } from '../src/buildbible/extensions/motion_studio/ui/bench/autos.mjs';
import { forEngine, putSprings } from '../src/buildbible/extensions/motion_studio/ui/bench/physout.mjs';
import { putClip, readGlb, skeletonGlb, writeGlb } from '../src/buildbible/extensions/motion_studio/ui/bench/glb.mjs';
import { faceInside, faceItem } from '../src/buildbible/extensions/motion_studio/ui/bench/faces.mjs';
import { GLTFLoader } from '../src/buildbible/web/vendor/three/loaders/GLTFLoader.js';
import { freeCode, mountRelay, rigEngineFor, titleFrom } from '../src/buildbible/extensions/motion_studio/ui/bench/relay.mjs';
import { mountMoves, stateOf, stoppedAt, stageAllowed } from '../src/buildbible/extensions/motion_studio/ui/bench/moves.mjs';
import { beside, Calls } from '../src/buildbible/extensions/motion_studio/ui/bench/calls.mjs';
import { drawn } from '../src/buildbible/extensions/motion_studio/ui/bench/icons.mjs';

const chain = (...names) => names.map((name, i) => ({ name, parent: i - 1 }));
const near = (a, b, e = 1e-4) => assert.ok(Math.abs(a - b) <= e, `${a} is not ${b}`);

test('every icon a button of the bench asks for is drawn: a missing one shows as three dots', () => {
  const folder = new URL('../src/buildbible/extensions/motion_studio/ui/bench/', import.meta.url), lost = [];
  for (const file of fs.readdirSync(folder).filter(name => name.endsWith('.mjs')))
    for (const [, name] of fs.readFileSync(new URL(file, folder), 'utf8').matchAll(/(?:\bicon: |\bicon\()'([\w-]+)'/g)) if (!drawn(name)) lost.push(`${file}: ${name}`);
  assert.deepEqual(lost, []);
});

test('a rejected stage holds the movement, whatever was made after it', () => {
  const steps = (...v) => v.map(verdict => (verdict === null ? [] : [{ verdict }]));
  assert.deepEqual(stateOf(steps('dislike', 'like', '', null)), { stage: 0, need: 'redo' });
  assert.deepEqual(stateOf(steps('rework', 'like', '', null)), { stage: 0, need: 'redo' });
  assert.deepEqual(stateOf(steps('like', 'like', null, null)), { stage: 2, need: 'make' });
  assert.deepEqual(stateOf(steps('like', 'like', 'like', 'like')), { stage: 3, need: 'done' });
  // the newest attempt speaks for the stage
  assert.equal(stoppedAt([[{ verdict: 'dislike' }, { verdict: '' }], [{ verdict: 'like' }]]), -1);
  assert.equal(stoppedAt([[{ verdict: 'like' }, { verdict: 'dislike' }], []]), 0);
});

test('a rejected attempt he took away holds its stage (tests/test_review_movements.py)', () => {
  const no = { verdict: 'dislike', updated_at: '2026-12-24T18:00:00+01:00' }, at = Date.parse(no.updated_at) / 1000, one = (verdict, modified = at - 90) => [{ verdict, modified }];
  assert.equal(stoppedAt([[], one('')], { 0: no }), 0);
  assert.deepEqual(stateOf([[], one(''), [], []], { 0: no }), { stage: 0, need: 'make' });
  assert.deepEqual(stateOf([one(''), one(''), [], []], { 0: no }), { stage: 0, need: 'review' }, 'he has not said of the one that stayed');
  assert.deepEqual(stateOf([one('like'), one(''), [], []], { 0: no }), { stage: 1, need: 'review' });
  assert.deepEqual(stateOf([one('', at + 9), [], [], []], { 1: no }), { stage: 0, need: 'review' }, 'a new video for a capture he threw away');
  assert.deepEqual(stateOf([[], [], [], []], { 0: no }), { stage: 0, need: 'make' });
});

test('a stage that was sent back is answered from an earlier one', () => {
  const said = '2026-12-21T18:00:00+01:00', at = Date.parse(said) / 1000, back = verdict => [{ verdict, updated_at: said, modified: at - 50 }];
  const made = (verdict, when, updated_at = '') => [{ verdict: 'like', updated_at: said, modified: at - 90 }, { verdict, modified: at + when, updated_at }], seen = [{ verdict: 'like', updated_at: said, modified: at - 99 }];
  assert.deepEqual(stateOf([seen, seen, made('', 60), back('rework')]), { stage: 2, need: 'review' });
  assert.deepEqual(stateOf([seen, seen, made('', -60), back('rework')]), { stage: 2, need: 'review' }, 'an unaccepted prior attempt holds the route');
  assert.deepEqual(stateOf([seen, seen, made('like', 60), back('rework')]), { stage: 3, need: 'redo' });
  assert.deepEqual(stateOf([seen, seen, made('rework', 60, '2026-12-22T18:00:00+01:00'), back('rework')]), { stage: 2, need: 'redo' });
  assert.deepEqual(stateOf([made('', 60), back('dislike'), [], []]), { stage: 0, need: 'review' }, 'a new video for a rejected capture');
});

test('bones of the usual naming styles come to the same parts and limbs', () => {
  const styles = [
    ['Hips', 'LeftUpLeg', 'LeftLeg', 'LeftFoot', 'LeftToeBase'],
    ['root.x', 'c_thigh_stretch.l', 'leg_stretch.l', 'foot.l', 'toes_01.l'],
    ['DEF-pelvis', 'DEF-thigh.L', 'DEF-shin.L', 'DEF-foot.L', 'DEF-toe.L'],
    ['pelvis', 'thigh_l', 'calf_l', 'foot_l', 'ball_l'],
  ];
  for (const names of styles) {
    const rig = describeRig(chain(...names));
    assert.deepEqual(rig.partOf, ['root', 'legL', 'legL', 'legL', 'toesL'], names.join());
    assert.deepEqual([rig.limbs.legL.upper, rig.limbs.legL.lower, rig.limbs.legL.end, rig.limbs.legL.toe], [1, 2, 3, 4], names.join());
  }
  const arm = describeRig(chain('Spine2', 'RightShoulder', 'RightArm', 'RightForeArm', 'RightHand', 'RightHandIndex1', 'RightHandIndex2'));
  assert.deepEqual(arm.partOf, ['torso', 'armR', 'armR', 'armR', 'armR', 'fingersR', 'fingersR']);
  assert.deepEqual([arm.limbs.armR.upper, arm.limbs.armR.lower, arm.limbs.armR.end], [2, 3, 4]);
  assert.deepEqual(arm.fingers.R.index, [5, 6]);
});

test('extra bones get rows of their own and unknown ones follow their parent', () => {
  const rig = describeRig([['Hips', -1], ['Tail_01', 0], ['Head', 0], ['Face_Ear_01.L', 2], ['Face_Pupil.L', 2], ['Face_Jaw', 2],
    ['hair_front_01', 2], ['skirt_L_02', 0], ['Grip.R', 0], ['armature_helper', 0], ['tip', 1]].map(([name, parent]) => ({ name, parent })));
  assert.deepEqual(rig.partOf, ['root', 'tail', 'head', 'ears', 'eyes', 'face', 'hair', 'cloth', 'props', 'other', 'tail']);
});

test('a twist bone does not take the place of a knee', () => {
  const rig = describeRig(chain('pelvis', 'thigh_l', 'thigh_twist_01_l', 'calf_l', 'calf_twist_01_l', 'foot_l'));
  assert.deepEqual([rig.limbs.legL.upper, rig.limbs.legL.lower, rig.limbs.legL.end], [1, 3, 5]);
});

test('curves pass their keys, hold outside them and do not overshoot', () => {
  const keys = [{ t: 0, v: [0] }, { t: 1, v: [10] }, { t: 2, v: [10] }, { t: 3, v: [0], e: 'step' }, { t: 4, v: [5] }];
  assert.deepEqual([-1, 0, 1, 2, 3, 9].map(t => evalCurve(keys, t, 1)[0]), [0, 0, 10, 10, 0, 5]);
  for (let t = 0; t <= 3; t += 0.01) { const v = evalCurve(keys, t, 1)[0]; assert.ok(v >= -1e-9 && v <= 10 + 1e-9, `${v} at ${t}`); }
  assert.equal(evalCurve(keys, 3.9, 1)[0], 0);
  assert.deepEqual(evalCurve([], 1, 3), [0, 0, 0]);
});

test('a correction enters and leaves by itself and keeps the keys already there', () => {
  const c = {};
  correct(c, 'Hand', 'r', 1, [30, 0, 0], 0.25, 3);
  assert.deepEqual(c.Hand.r.map(k => [k.t, k.v[0]]), [[0.75, 0], [1, 30], [1.25, 0]]);
  correct(c, 'Hand', 'r', 1.1, [20, 0, 0], 0.25, 3);
  assert.equal(c.Hand.r.length, 4);
  assert.equal(evalCurve(c.Hand.r, 2, 3)[0], 0);
});

test('keys move together, stay in the clip and disappear with their curve', () => {
  const doc = newDoc();
  const layer = doc.layers[0];
  layer.bones.A = { r: putKey(putKey([], 0.5, [1, 0, 0]), 1, [2, 0, 0]) };
  const refs = layerKeys(layer);
  const moved = moveKeys(layer, refs, -0.7, 2);
  assert.deepEqual(layer.bones.A.r.map(k => +k.t.toFixed(3)), [0, 0.3]);
  dropKeys(layer, moved);
  assert.deepEqual(layer.bones, {});
});

test('undo and redo return the whole assembly', () => {
  const doc = newDoc();
  const h = new History();
  h.reset(doc);
  doc.fps = 24;
  assert.equal(h.commit(doc), true);
  assert.equal(h.commit(doc), false);
  assert.equal(h.undo().fps, 30);
  assert.equal(h.redo().fps, 24);
  assert.equal(h.redo(), null);
});

test('a strip fades in and out and is nothing outside', () => {
  const s = { at: 1, len: 1, fadeIn: 0.2, fadeOut: 0.2 };
  assert.deepEqual([0.9, 1.5, 2.1].map(t => envelope(s, t)), [0, 1, 0]);
  near(envelope(s, 1.1), 0.5);
});

// ---- a small figure: pelvis, a leg with a toe, an arm -------------------------------------------------
function figure() {
  const root = new THREE.Group();
  const make = (name, parent, x, y, z) => { const b = new THREE.Bone(); b.name = name; b.position.set(x, y, z); parent.add(b); return b; };
  const hips = make('Hips', root, 0, 1, 0);
  for (const [side, x] of [['Left', 0.1], ['Right', -0.1]]) {
    const up = make(`${side}UpLeg`, hips, x, 0, 0), leg = make(`${side}Leg`, up, 0, -0.45, 0.02), foot = make(`${side}Foot`, leg, 0, -0.45, -0.02);
    make(`${side}ToeBase`, foot, 0, -0.08, 0.15);
  }
  const arm = make('LeftArm', hips, 0.2, 0.5, 0), fore = make('LeftForeArm', arm, 0.3, 0, 0);
  make('LeftHand', fore, 0.25, 0, 0);
  root.updateMatrixWorld(true);
  return root;
}
/** One on four: paws hang from the heel straight down and a little back, the head is ahead of the hips by `z`. */
function hound(z) {
  const root = new THREE.Group();
  const make = (name, parent, x, y, dz) => { const b = new THREE.Bone(); b.name = name; b.position.set(x, y, dz); parent.add(b); return b; };
  const hips = make('Hips', root, 0, 0.5, 0), spine = make('Spine', hips, 0, 0.02, z / 2), neck = make('Neck', spine, 0, 0.1, z / 4);
  make('Head', neck, 0, 0.1, z / 4);
  for (const [side, x] of [['Left', 0.1], ['Right', -0.1]]) {
    const up = make(`${side}UpLeg`, hips, x, 0, 0), leg = make(`${side}Leg`, up, 0, -0.2, 0.02), foot = make(`${side}Foot`, leg, 0, -0.2, -0.04);
    make(`${side}ToeBase`, foot, 0, -0.08, -0.01 * Math.sign(z));
    const arm = make(`${side}Arm`, spine, x, -0.02, 0), fore = make(`${side}ForeArm`, arm, 0, -0.2, 0);
    make(`${side}Hand`, fore, 0, -0.2, 0);
  }
  root.updateMatrixWorld(true);
  return root;
}

test('one on four looks from the hips to the head, whatever way the paws hang', () => {
  for (const z of [0.6, -0.6]) {
    const p = new Performer(THREE, hound(z));
    assert.ok(p.onFour);
    near(p.front.z, Math.sign(z));
  }
  near(new Performer(THREE, figure()).front.z, 1);  // who stands upright looks the way his toes point
});

test('one on four is shown by the middle of his back and by his length, whoever stands upright by his hips', () => {
  const p = new Performer(THREE, hound(0.6)), man = new Performer(THREE, figure()), hips = who => who.bones[who.rig.hips];
  near(p.middle().z, 0.225);  // the hips are at 0, the neck begins at 0.45
  near(p.long, 0.75);         // the head is the farther end, 0.375 from there
  hips(p).rotation.y = Math.PI; hips(p).updateMatrixWorld(true);
  near(p.middle().z, -0.225);  // he has turned: the camera goes with his body, not with the end of it
  assert.equal(man.long, 0);
  near(man.middle().distanceTo(hips(man).getWorldPosition(new THREE.Vector3())), 0);
});

const quats = (name, list) => new THREE.QuaternionKeyframeTrack(`${name}.quaternion`, list.map(([t]) => t),
  list.flatMap(([, x, y, z]) => new THREE.Quaternion().setFromEuler(new THREE.Euler(x, y, z)).toArray()));
const world = (p, name) => p.bones[p.byName.get(name)].getWorldPosition(new THREE.Vector3());

test('a part takes its movement from another clip only in its place and only for its bones', () => {
  const p = new Performer(THREE, figure());
  const base = new THREE.AnimationClip('base', 2, [quats('LeftArm', [[0, 0, 0, 0], [2, 0, 0, 0]]), quats('LeftUpLeg', [[0, 0.1, 0, 0], [2, 0.1, 0, 0]])]);
  const other = new THREE.AnimationClip('other', 2, [quats('LeftArm', [[0, 0, 0, 1], [2, 0, 0, 1]]), quats('LeftUpLeg', [[0, 0.9, 0, 0], [2, 0.9, 0, 0]])]);
  const doc = newDoc({ strips: [{ id: 's', part: 'armL', at: 0.5, len: 1, fadeIn: 0, fadeOut: 0, from: 0 }] });
  const sources = { base: p.source(base), strips: new Map([['s', p.source(other)]]) };
  const before = world((p.pose(0.2, doc, sources), p), 'LeftHand'), foot = world(p, 'LeftFoot');
  p.pose(1, doc, sources);
  assert.ok(world(p, 'LeftHand').distanceTo(before) > 0.3);
  near(world(p, 'LeftFoot').distanceTo(foot), 0, 1e-9);
  p.pose(1.8, doc, sources);
  near(world(p, 'LeftHand').distanceTo(before), 0, 1e-9);
});

test('a held foot stays where it was put while the leg swings, and the check agrees', () => {
  const p = new Performer(THREE, figure());
  const swing = new THREE.AnimationClip('swing', 2, [
    new THREE.VectorKeyframeTrack('Hips.position', [0, 2], [0, 0.97, 0, 0, 0.97, 0.25]),
    quats('LeftUpLeg', [[0, -0.25, 0, 0], [2, -0.25, 0, 0]]), quats('LeftLeg', [[0, 0.5, 0, 0], [2, 0.5, 0, 0]]), quats('LeftFoot', [[0, -0.25, 0, 0], [2, -0.25, 0, 0]])]);
  const doc = newDoc();
  const sources = { base: p.source(swing), strips: new Map() };
  const slid = p.check(doc, sources, 2, 30).marks.filter(m => m.kind === 'slide' && m.limb === 'legL');
  assert.ok(slid.length, 'the slide is found');
  p.pose(0, doc, sources);
  const at = world(p, 'LeftFoot');
  doc.pins.push({ id: 'p', limb: 'legL', at: 0, len: 2, fadeIn: 0, fadeOut: 0, pos: at.toArray(), quat: p.bones[p.byName.get('LeftFoot')].getWorldQuaternion(new THREE.Quaternion()).toArray() });
  for (const t of [0, 0.4, 1, 1.6, 2]) { p.pose(t, doc, sources); near(world(p, 'LeftFoot').distanceTo(at), 0, 1e-3); }
  assert.equal(p.check(doc, sources, 2, 30).marks.filter(m => m.limb === 'legL' && m.kind === 'slide').length, 0);
  p.pose(2, doc, sources);
  const line = world(p, 'LeftUpLeg').add(world(p, 'LeftFoot')).multiplyScalar(0.5);
  assert.ok(world(p, 'LeftLeg').z > line.z, 'the knee stays in front of the line from the hip to the ankle');
});

test('in a clip made to play in place a held foot goes with the floor', () => {
  const p = new Performer(THREE, figure()), doc = newDoc(), still = new THREE.AnimationClip('still', 1, [quats('LeftUpLeg', [[0, -0.3, 0, 0], [1, -0.3, 0, 0]]), quats('LeftLeg', [[0, 0.6, 0, 0], [1, 0.6, 0, 0]])]);
  const sources = { base: p.source(still), strips: new Map() };
  p.pose(0.5, doc, sources);
  const at = world(p, 'LeftFoot');
  doc.pins.push({ id: 'p', limb: 'legL', at: 0, len: 1, fadeIn: 0, fadeOut: 0, pos: at.toArray(), drift: [0, 0, -0.3], since: 0.5 });
  for (const t of [0.2, 0.5, 0.8]) { p.pose(t, doc, sources); near(world(p, 'LeftFoot').z, at.z - 0.3 * (t - 0.5), 1e-3); }
});

test('the check says where a foot stands, and held there it neither slides nor sinks but still rolls', () => {
  const p = new Performer(THREE, figure()), doc = newDoc();
  const roll = new THREE.AnimationClip('roll', 1, [new THREE.VectorKeyframeTrack('Hips.position', [0, 1], [0, 0.95, 0, 0, 0.95, 0.2]),
    quats('LeftUpLeg', [[0, -0.3, 0, 0], [1, -0.3, 0, 0]]), quats('LeftLeg', [[0, 0.6, 0, 0], [1, 0.6, 0, 0]]), quats('LeftFoot', [[0, -0.3, 0, 0], [1, 0.1, 0, 0]])]);
  const sources = { base: p.source(roll), strips: new Map() }, found = p.check(doc, sources, 1, 30), of = () => p.check(doc, sources, 1, 30).marks.filter(m => m.limb === 'legL' && ['slide', 'sink'].includes(m.kind));
  assert.ok(of().length, 'it slides');
  const g = found.grounds.find(x => x.limb === 'legL'), tilt = t => { p.pose(t, doc, sources); return p.bones[p.byName.get('LeftFoot')].getWorldQuaternion(new THREE.Quaternion()); };
  const own = [tilt(0), tilt(1)];
  doc.pins.push({ id: 'g', limb: 'legL', ground: true, at: 0, len: 1, fadeIn: 0, fadeOut: 0, pos: g.at });
  assert.deepEqual(of(), []);
  [0, 1].forEach(t => near(tilt(t).angleTo(own[t]), 0, 1e-3));
});

test('a stand cut by the end of a cycle is one hold: it goes on from the end into the beginning', () => {
  const p = new Performer(THREE, figure()), doc = newDoc();  // the left foot goes with the floor, is lifted in the middle, and is late by a bit at both ends
  const leg = t => [t, -0.3 + 0.35 * (((t + 0.5) % 1) - 0.5) + (t > 0.2 && t < 0.8 ? -0.5 : 0), 0, 0], times = Array.from({ length: 31 }, (_, f) => f / 30);
  const clip = new THREE.AnimationClip('walk', 1, [new THREE.VectorKeyframeTrack('Hips.position', [0, 1], [0, 0.94, 0, 0, 0.94, 0]), quats('LeftUpLeg', times.map(leg)),
    quats('LeftLeg', times.map(t => [t, t > 0.2 && t < 0.8 ? 1.2 : 0.6, 0, 0]))]);
  const sources = { base: p.source(clip), strips: new Map() };
  p.cyclic = true;
  const g = p.check(doc, sources, 1, 30).grounds.filter(x => x.limb === 'legL');
  assert.equal(g.length, 1);
  assert.ok(g[0].from > 0.7 && g[0].to > 1.1, 'from the end of the clip into the next turn');
  doc.pins.push({ id: 'g', limb: 'legL', ground: true, at: g[0].from - g[0].fadeIn, len: g[0].to - g[0].from + g[0].fadeIn + g[0].fadeOut, fadeIn: g[0].fadeIn, fadeOut: g[0].fadeOut, pos: g[0].at, cycle: 1 });
  const toe = t => { p.pose(t, doc, sources); return world(p, 'LeftToeBase'); };
  near(toe(0.95).distanceTo(toe(0.1)), 0, 2e-3);
  near(toe(1).distanceTo(toe(0)), 0, 1e-6);
});

test('a pulled hand becomes keys of the layer that give the same pose back', () => {
  const p = new Performer(THREE, figure());
  const still = new THREE.AnimationClip('still', 2, [quats('LeftArm', [[0, 0, 0, 0.2], [2, 0, 0, 0.2]]), quats('LeftForeArm', [[0, 0, 0.6, 0], [2, 0, 0.6, 0]])]);
  const doc = newDoc(), sources = { base: p.source(still), strips: new Map() }, layer = doc.layers[0];
  p.pose(1, doc, sources);
  const goal = world(p, 'LeftHand').add(new THREE.Vector3(-0.1, 0.12, 0.05)), limb = p.rig.limbs.armL;
  near(p.solveLimb(limb, goal), 0, 1e-3);
  p.keep([limb.upper, limb.lower, limb.end], 1, doc, sources, layer, 0.3, 2);
  p.pose(0.1, doc, sources);
  assert.ok(world(p, 'LeftHand').distanceTo(goal) > 0.1);
  p.pose(1, doc, sources);
  near(world(p, 'LeftHand').distanceTo(goal), 0, 2e-3);
  assert.deepEqual([...touchedBones(doc, p.partBones, p.limbBones, drivenBones(p, doc.physics))].sort(), ['LeftArm', 'LeftForeArm', 'LeftHand']);
});

test('a straight limb bends the way its joint does, one a little over-stretched too', () => {
  const root = new THREE.Group(), make = (name, parent, ...at) => { const b = new THREE.Bone(); b.name = name; b.position.set(...at); parent.add(b); return b; };
  const hips = make('Hips', root, 0, 1, 0), spine = make('Spine', hips, 0, 0.2, 0);
  for (const [side, k] of [['Left', 1], ['Right', -1]]) {
    make(`${side}ToeBase`, make(`${side}Foot`, make(`${side}Leg`, make(`${side}UpLeg`, hips, k * 0.1, 0, 0), 0, -0.45, 0), 0, -0.45, 0), 0, -0.08, 0.15);
    make(`${side}Hand`, make(`${side}ForeArm`, make(`${side}Arm`, spine, k * 0.2, 0.2, 0), k * 0.3, 0, 0), k * 0.3, 0, 0);
  }
  root.updateMatrixWorld(true);
  const p = new Performer(THREE, root), at = i => p.bones[i].getWorldPosition(new THREE.Vector3());
  for (const over of [0, 5]) {
    for (const [id, limb] of Object.entries(p.rig.limbs)) {
      p.bones.forEach((b, i) => b.quaternion.copy(p.rest[i].q));
      const leg = limb.kind === 'leg', back = leg ? new THREE.Vector3(-1, 0, 0) : new THREE.Vector3(0, limb.side === 'L' ? 1 : -1, 0);
      p.bones[limb.lower].quaternion.setFromAxisAngle(back, over * Math.PI / 180);
      root.updateMatrixWorld(true);
      near(p.solveLimb(limb, at(limb.end).lerp(at(limb.upper), 0.4)), 0, 1e-3);
      const middle = at(limb.lower).z - (at(limb.upper).z + at(limb.end).z) / 2;
      assert.ok(leg ? middle > 0.2 : middle < -0.1, `${id}, over-stretched by ${over}: the middle joint went to ${middle.toFixed(2)}`);
      assert.ok(bendOf(THREE, p, limb).back < 1, id);
    }
  }
});

test('a rest pose bent a little aside does not make every step a knee turned back', () => {
  const root = new THREE.Group(), make = (name, parent, ...at) => { const b = new THREE.Bone(); b.name = name; b.position.set(...at); parent.add(b); return b; };
  const hips = make('Hips', root, 0, 1, 0);
  const leg = make('LeftLeg', make('LeftUpLeg', hips, 0.07, 0, 0), 0.06, -0.32, 0);  // a capture of a bow-legged figure
  make('LeftToeBase', make('LeftFoot', leg, -0.05, -0.36, 0), 0, -0.05, 0.12);
  root.updateMatrixWorld(true);
  const p = new Performer(THREE, root);
  leg.quaternion.setFromAxisAngle(new THREE.Vector3(1, 0, 0), 0.9);
  root.updateMatrixWorld(true);
  assert.ok(bendOf(THREE, p, p.rig.limbs.legL).back < 40);
  leg.quaternion.setFromAxisAngle(new THREE.Vector3(1, 0, 0), -0.9);
  root.updateMatrixWorld(true);
  assert.ok(bendOf(THREE, p, p.rig.limbs.legL).back > 140);
});

test('a body thrown to another place between two frames is one jump and no slide; a fall is neither', () => {
  const p = new Performer(THREE, figure());
  const found = (times, way) => p.check(newDoc(), { base: p.source(new THREE.AnimationClip('way', times.at(-1), [new THREE.VectorKeyframeTrack('Hips.position', times, way)])), strips: new Map() }, times.at(-1), 30)
    .marks.map(m => `${m.kind} ${m.part} ${Math.round(m.value)}`);
  assert.deepEqual(found([0, 0.5, 0.5333, 1], [0, 1, 0, 0, 1, 0, 0.4, 1, 0, 0.4, 1, 0]), ['jump root 40']);
  const drop = Array.from({ length: 31 }, (_, f) => f / 30), fall = drop.flatMap(t => [0, 1 - Math.min(0.9, 4.9 * t * t), 0]);
  assert.deepEqual(found(drop, fall).filter(m => m.startsWith('jump')), []);
});

test('a jump of a joint is named', () => {
  const p = new Performer(THREE, figure());
  const clip = new THREE.AnimationClip('jump', 1, [quats('LeftForeArm', [[0, 0, 0, 0], [0.5, 0, 0, 0], [0.5333, 0, 1.2, 0], [1, 0, 1.2, 0]])]);
  const marks = p.check(newDoc(), { base: p.source(clip), strips: new Map() }, 1, 30).marks;
  assert.ok(marks.some(m => m.kind === 'jump' && m.bone === 'LeftForeArm'), JSON.stringify(marks));
});

test('a quick swing is no jump, a pop is, wherever it falls', () => {
  const turned = list => list.map(d => new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), d * Math.PI / 180));
  assert.deepEqual(jumps(turned([0, 5, 20, 55, 97, 135, 155, 160, 160]), 30), []);  // a kick: up to 42 degrees a frame
  assert.deepEqual(jumps(turned([0, 2, 4, 46, 48, 50, 52]), 30).map(j => [j.from, j.to]), [[2, 3]]);
  assert.deepEqual(jumps(turned([0, 2, 4, 34, 6, 8, 10]), 30).map(j => [j.from, j.to]), [[2, 4]]);  // out and back
  // a cycle has no edges: a swing that goes on over its seam is still a swing
  const swing = turned([0, 38, 60, 70, 60, 38, 0, -38, -60, -70, -60, -38, 0]);
  assert.deepEqual(jumps(swing, 30, true), []);
});

test('a cycle with an open seam is still a cycle, is told about and can be closed', () => {
  const p = new Performer(THREE, figure());
  const clip = new THREE.AnimationClip('run', 1, [quats('LeftUpLeg', [[0, -0.6, 0, 0], [0.5, 0.6, 0, 0], [1, -0.4, 0, 0]])]);
  const sources = { base: p.source(clip), strips: new Map() }, doc = newDoc();
  p.cyclic = p.repeats(sources, 1);
  assert.equal(p.cyclic, true);
  assert.ok(p.check(doc, sources, 1, 30).marks.some(m => m.kind === 'seam' && m.bone === 'LeftUpLeg' && Math.round(m.value) === 11));
  doc.seam = true;
  assert.ok(!p.check(doc, sources, 1, 30).marks.some(m => m.kind === 'seam'));
  const at = t => p.local(p.byName.get('LeftUpLeg'), t, doc, sources, null, new THREE.Quaternion(), new THREE.Vector3()).q;
  near(at(0).angleTo(at(1)), 0, 1e-3);
  assert.deepEqual(p.sewn(sources.base), ['LeftUpLeg']);
  const once = new THREE.AnimationClip('hit', 1, [quats('LeftUpLeg', [[0, 0, 0, 0], [1, 1.2, 0, 0]])]);
  assert.equal(p.repeats({ base: p.source(once), strips: new Map() }, 1), false);
});

test('a piece that goes out as a cycle is closed over itself, not over the whole clip', () => {
  const p = new Performer(THREE, figure());
  // the leg swings twice, and over the clip the figure turns far away from where it began
  const clip = new THREE.AnimationClip('walk', 4, [quats('LeftUpLeg', [[0, 0, 0, 0], [1, 0.5, 0, 0], [1.5, 0, 0, 0], [2, 0.54, 0, 0], [4, 1.4, 0, 0]])]);
  const sources = { base: p.source(clip), strips: new Map() }, doc = { ...newDoc(), seam: true, range: [1, 2] }, leg = p.byName.get('LeftUpLeg');
  const at = (t, d = doc) => p.local(leg, t, d, sources, null, new THREE.Quaternion(), new THREE.Vector3()).q.clone(), bare = { ...doc, seam: false };
  near(at(1).angleTo(at(2)), 0, 1e-3);
  near(at(1).angleTo(at(1, bare)), 0, 1e-3);
  near(at(1.5).angleTo(at(1.5, bare)), 0.02, 2e-3);  // half of the 0.04 the piece lacks, nothing of the 1.4 of the clip
  doc.range = null;
  near(at(0).angleTo(at(4)), 0, 1e-3);
});

test('every bone of a closed cycle gets what it lacks itself, not what another one does', () => {
  const p = new Performer(THREE, figure());
  const clip = new THREE.AnimationClip('walk', 1, [quats('LeftUpLeg', [[0, 0, 0, 0], [0.5, 0.6, 0, 0], [1, 0.1, 0, 0]]), quats('RightUpLeg', [[0, 0, 0, 0], [0.5, -0.6, 0, 0], [1, 0, 0, -0.06]]), quats('LeftForeArm', [[0, 0, 0, 0], [0.5, 0, 0.4, 0], [1, 0, 0, 0]])]);
  const sources = { base: p.source(clip), strips: new Map() }, doc = { ...newDoc(), seam: true }, at = (bone, t, d = doc) => p.local(p.byName.get(bone), t, d, sources, null, new THREE.Quaternion(), new THREE.Vector3()).q.clone();
  for (const [bone, lacks] of [['LeftUpLeg', 0.1], ['RightUpLeg', 0.06], ['LeftForeArm', 0]]) {
    near(at(bone, 0).angleTo(at(bone, 1)), 0, 1e-3);
    near(at(bone, 1).angleTo(at(bone, 1, newDoc())), lacks, 1e-3);
  }
});

test('troubles of the surface: one line for a part, the worst one first', () => {
  const at = { from: 0, to: 1, when: 0.5, cause: null };
  const out = join([{ kind: 'stretch', part: 'armL', bone: 'A', value: 2, ...at }, { kind: 'fold', part: 'armL', bone: 'B', value: 160, ...at },
    { kind: 'stretch', part: 'body', bone: 'C', value: 4.5, ...at }, { kind: 'stretch', part: 'armL', bone: 'D', value: 1.8, from: 3, to: 4, when: 3.5, cause: null }]);
  assert.deepEqual(out.map(m => [m.part, m.kind, m.bone]), [['body', 'stretch', 'C'], ['armL', 'fold', 'B'], ['armL', 'stretch', 'D']]);
  assert.deepEqual(Object.keys(out[1].all).sort(), ['fold', 'stretch']);
  assert.ok(out.every(m => m.surface));
});

test('the outgoing file keeps the untouched channels and gets the new ones', () => {
  const bin = new Uint8Array(new Float32Array([0, 1, 0, 0, 0, 1, 0, 0, 0, 1]).buffer);
  const json = { asset: { version: '2.0' }, nodes: [{ name: 'Arm' }, { name: 'Leg' }], buffers: [{ byteLength: bin.length }],
    bufferViews: [{ buffer: 0, byteOffset: 0, byteLength: 8 }, { buffer: 0, byteOffset: 8, byteLength: 32 }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 2, type: 'SCALAR', min: [0], max: [1] }, { bufferView: 1, componentType: 5126, count: 2, type: 'VEC4' }],
    animations: [{ name: 'Walk', samplers: [{ input: 0, output: 1 }], channels: [{ sampler: 0, target: { node: 0, path: 'rotation' } }, { sampler: 0, target: { node: 1, path: 'rotation' } }] }] };
  const baked = { times: new Float32Array([0, 0.5, 1]), shapes: [], tracks: ['Arm', 'Leg'].map(name => ({ name, rotation: new Float32Array(12).fill(0.5), translation: new Float32Array(9) })) };
  const out = readGlb(putClip(writeGlb({ json, bin }), baked, { name: 'Walk fixed', touched: new Set(['Arm']), keepFrom: 'Walk' }));
  assert.equal(out.json.animations.length, 1);
  const anim = out.json.animations[0];
  const of = (node, path) => anim.samplers[anim.channels.find(c => c.target.node === node && c.target.path === path).sampler];
  assert.deepEqual([of(1, 'rotation').input, of(1, 'rotation').output], [0, 1], 'the leg reads its old keys');
  assert.equal(out.json.accessors[of(0, 'rotation').output].count, 3);
  assert.equal(anim.channels.some(c => c.target.node === 1 && c.target.path === 'translation'), false);
  assert.deepEqual([...out.bin.subarray(0, bin.length)], [...bin]);
});

test('what a file told of its former clip gives way to what is told of the new one', () => {
  const json = { asset: { version: '2.0' }, scenes: [{ nodes: [0], extras: { measured: true, video_start_s: 3, filmed: { n: 2 } } }], nodes: [{ name: 'Arm' }] };
  const baked = { times: new Float32Array([0, 1]), shapes: [], tracks: [] };
  const out = readGlb(putClip(writeGlb({ json, bin: new Uint8Array(0) }), baked, { name: 'New', touched: new Set(), notes: { video_start_s: undefined, video_times: [[0, 1], [1, 2]], filmed: undefined } }));
  assert.deepEqual(out.json.scenes[0].extras, { measured: true, video_times: [[0, 1], [1, 2]] });
});

test('in a clip that repeats a correction goes over the seam', () => {
  const c = {};
  correct(c, 'Hand', 'r', 0, [30, 0, 0], 0.2, 1, true);
  assert.deepEqual(c.Hand.r.map(k => [k.t, k.v[0]]), [[0, 30], [0.2, 0], [0.8, 0], [1, 30]]);
  correct(c, 'Hand', 'r', 0, [40, 0, 0], 0.2, 1, true);
  assert.deepEqual(c.Hand.r.map(k => k.v[0]), [40, 0, 0, 40]);
  const late = {};
  correct(late, 'Hand', 'r', 0.9, [10, 0, 0], 0.2, 1, true);
  assert.deepEqual(late.Hand.r.map(k => Math.round(k.t * 100)), [0, 10, 70, 90, 100]);
  near(evalCurve(late.Hand.r, 0, 3)[0], evalCurve(late.Hand.r, 1, 3)[0]);
  const middle = {};
  correct(middle, 'Hand', 'r', 0.5, [10, 0, 0], 0.2, 1, true);
  assert.equal(middle.Hand.r.length, 3);
});

const physics = (set, colliders = [FLOOR]) => ({ chains: { tail: { ...CHAIN, part: 'tail', ...set } }, colliders, out: 'clip' });

function tailed() {
  const root = new THREE.Group(), hips = new THREE.Bone();
  hips.name = 'Hips'; hips.position.set(0, 1, 0); root.add(hips);
  let last = hips;
  for (let k = 1; k <= 3; k += 1) { const b = new THREE.Bone(); b.name = `Tail_0${k}`; b.position.set(0, 0, -0.15); last.add(b); last = b; }
  return new Performer(THREE, root);
}

test('a tail lags behind the body, swings past it and closes the cycle', () => {
  const p = tailed();
  const wag = new THREE.AnimationClip('wag', 1, [quats('Hips', Array.from({ length: 31 }, (_, f) => [f / 30, 0, 0.6 * Math.sin(f / 30 * 2 * Math.PI), 0]))]);
  const doc = newDoc(), sources = { base: p.source(wag), strips: new Map() };
  p.cyclic = p.repeats(sources, 1);
  assert.equal(p.cyclic, true);
  const stiff = [0, 0.25, 0.5].map(t => { p.pose(t, doc, sources); return world(p, 'Tail_03'); });
  doc.physics = physics({ soft: 0.7, damp: 0.4, heavy: 0 });
  p.enliven(doc, sources, 1);
  p.pose(0, doc, sources);
  assert.ok(world(p, 'Tail_03').distanceTo(stiff[0]) > 0.02, 'it is behind while the body turns');
  const first = p.bones[2].quaternion.clone();
  p.pose(1, doc, sources);
  assert.ok(first.angleTo(p.bones[2].quaternion) < 0.02, 'the end meets the beginning');
  for (let t = 0; t <= 1; t += 0.05) { p.pose(t, doc, sources); near(world(p, 'Tail_02').distanceTo(world(p, 'Tail_03')), 0.15, 1e-4); }
  assert.deepEqual([...touchedBones(doc, p.partBones, p.limbBones, drivenBones(p, doc.physics))].sort(), ['Tail_01', 'Tail_02', 'Tail_03']);
});

test('a tail at rest stays where the clip holds it, a heavy one hangs, and turning it by hand still works', () => {
  const p = tailed();
  const still = new THREE.AnimationClip('still', 2, [quats('Hips', [[0, 0, 0, 0], [2, 0, 0, 0]])]);
  const doc = newDoc(), sources = { base: p.source(still), strips: new Map() };
  assert.equal(p.repeats(sources, 2), false, 'a clip that stands still is no cycle');
  p.pose(1, doc, sources);
  const held = world(p, 'Tail_03');
  doc.physics = physics({ soft: 0.5, damp: 0.5, heavy: 0 });
  p.enliven(doc, sources, 2);
  p.pose(1, doc, sources);
  near(world(p, 'Tail_03').distanceTo(held), 0, 1e-4);
  doc.physics.chains.tail.heavy = 0.6;
  p.enliven(doc, sources, 2);
  p.pose(1, doc, sources);
  assert.ok(world(p, 'Tail_03').y < held.y - 0.01, 'it hangs lower');
  const before = p.offsetNow(1, 1, doc, sources, doc.layers[0]);
  before.forEach(v => near(v, 0, 1e-3));
});

test('a long tail bends as an arc and lies down on the floor instead of going through it', () => {
  const root = new THREE.Group(), hips = new THREE.Bone();
  hips.name = 'Hips'; hips.position.set(0, 0.5, 0); root.add(hips);
  let last = hips;
  for (let k = 1; k <= 8; k += 1) { const b = new THREE.Bone(); b.name = `Tail_0${k}`; b.position.set(0, -0.02, -0.1); last.add(b); last = b; }
  const p = new Performer(THREE, root);
  const bounce = new THREE.AnimationClip('run', 0.5, [new THREE.VectorKeyframeTrack('Hips.position', Array.from({ length: 16 }, (_, f) => f / 30),
    Array.from({ length: 16 }, (_, f) => [0, 0.5 + 0.05 * Math.sin(f / 15 * 4 * Math.PI), 0]).flat())]);
  const doc = newDoc(), sources = { base: p.source(bounce), strips: new Map() };
  p.cyclic = true;
  doc.physics = physics({ soft: 0.45, damp: 0.35, heavy: 1 });
  p.enliven(doc, sources, 0.5);
  for (let f = 0; f <= 15; f += 1) {
    p.pose(f / 30, doc, sources);
    const tip = world(p, 'Tail_08'), root0 = world(p, 'Tail_01');
    assert.ok(tip.z < root0.z - 0.2, `frame ${f}: the tail stays behind the body`);
    assert.ok(tip.y > -1e-3, `frame ${f}: the tail does not go through the floor`);
  }
});

/** The step as the standard writes it, for one bone under a still parent: nothing of the bench's own code. */
function standard(axis, length, { stiffness, drag, gravity }, steps, start) {
  let now = start.clone(), was = start.clone();
  for (let k = 0; k < steps; k += 1) {
    const next = now.clone().add(now.clone().sub(was).multiplyScalar(1 - drag)).addScaledVector(axis, stiffness / RATE).add(new THREE.Vector3(0, -gravity / RATE, 0));
    was = now;
    now = next.normalize().multiplyScalar(length);
  }
  return now;
}

test('a joint moves step by step as the open standard says', () => {
  const p = tailed(), doc = newDoc(), still = new THREE.AnimationClip('still', 1, [quats('Hips', [[0, 0, 0, 0], [1, 0, 0, 0]])]);
  doc.physics = physics({ soft: 0.5, damp: 0.3, heavy: 0.4, taper: 0, limit: 'none', still: 0 }, []);
  const rope = new Rope(p, doc.physics), j = rope.joints[0];
  p.pose(0, doc, { base: p.source(still), strips: new Map() }, false);
  const head = world(p, 'Tail_01');
  rope.begin(); rope.step();
  const start = new THREE.Vector3(0.1, 0, -0.1).normalize().multiplyScalar(j.length);
  j.at.copy(start).add(head); j.was.copy(j.at);
  for (let k = 0; k < 40; k += 1) rope.step();
  const want = standard(new THREE.Vector3(0, 0, -1), j.length, j, 40, start);
  near(j.at.clone().sub(head).distanceTo(want), 0, 1e-6);
});

test('a chain does not enter a ball in its way and never leaves its limit', () => {
  const p = tailed(), still = new THREE.AnimationClip('still', 1, [quats('Hips', [[0, 0, 0, 0], [1, 0, 0, 0]])]);
  const doc = newDoc(), sources = { base: p.source(still), strips: new Map() };
  const ball = { id: 'ball', name: 'ball', bone: 'Hips', shape: 'sphere', from: [0, 0.72, -0.4], radius: 0.12, on: true };
  doc.physics = physics({ soft: 0.9, damp: 0.6, heavy: 1, radius: 0.02, limit: 'none' }, [ball]);
  p.enliven(doc, sources, 1);
  p.pose(0.5, doc, sources);
  const centre = new THREE.Vector3(...ball.from);
  assert.ok(world(p, 'Tail_03').y < 0.95, 'it hangs');
  for (const b of ['Tail_02', 'Tail_03']) assert.ok(world(p, b).distanceTo(centre) > 0.139, `${b} is outside`);
  doc.physics = physics({ soft: 0.9, damp: 0.6, heavy: 1, limit: 'cone', up: 5 }, []);
  p.enliven(doc, sources, 1);
  p.pose(0.5, doc, sources);
  for (const i of [1, 2, 3]) assert.ok(p.bones[i].quaternion.angleTo(p.rest[i].q) < 5.01 * Math.PI / 180);
  // a door that opens up and down does not move aside
  doc.physics = physics({ soft: 0.9, damp: 0.4, heavy: 0, limit: 'hinge', up: 60 }, []);
  const wag = p.source(new THREE.AnimationClip('wag', 1, [quats('Hips', [[0, 0, 0, 0], [0.5, 0, 1, 0], [1, 0, 0, 0]])]));
  p.enliven(doc, { base: wag, strips: new Map() }, 1);
  for (let t = 0; t < 1; t += 0.1) { p.pose(t, doc, { base: wag, strips: new Map() }); near(p.bones[2].getWorldPosition(new THREE.Vector3()).y, 1, 1e-4); }
});

test('what a chain grows out of does not push it', () => {
  const p = tailed(), doc = newDoc(), still = p.source(new THREE.AnimationClip('still', 1, [quats('Hips', [[0, 0, 0, 0], [1, 0, 0, 0]])])), sources = { base: still, strips: new Map() };
  p.pose(0.5, doc, sources);
  const held = world(p, 'Tail_03');
  doc.physics = physics({ soft: 0.6, heavy: 0, radius: 0.05 }, [{ id: 'hips', bone: 'Hips', shape: 'sphere', from: [0, 1, -0.05], radius: 0.3, on: true }]);
  p.enliven(doc, sources, 1);
  p.pose(0.5, doc, sources);
  near(world(p, 'Tail_03').distanceTo(held), 0, 1e-4);
});

test('small movements close the cycle and come back the same for the same seed', () => {
  const p = tailed(), wag = p.source(new THREE.AnimationClip('wag', 1.3, [quats('Hips', [[0, 0, 0, 0], [0.6, 0, 0.4, 0], [1.3, 0, 0, 0]])])), sources = { base: wag, strips: new Map() };
  const doc = newDoc();
  doc.autos['sway:tail'] = usualAuto('sway');
  p.cyclic = true;
  p.enliven(doc, sources, 1.3);
  const turn = t => { p.pose(t, doc, sources); return p.bones[3].quaternion.clone(); };
  near(turn(0).angleTo(turn(1.3)), 0, 1e-3);
  assert.ok(turn(0.3).angleTo(p.rest[3].q) > 0.02 || turn(0.6).angleTo(p.rest[3].q) > 0.02, 'the tail moves');
  const one = turn(0.4);
  p.enliven(doc, sources, 1.3);
  near(one.angleTo(turn(0.4)), 0, 1e-6);
});

test('the thickness of a limb is read from its skin', () => {
  const points = [];
  for (let k = 0; k < 400; k += 1) { const a = k * 0.7, l = (k % 20) / 19; points.push(0.3 + 0.05 * Math.cos(a), l, 0.05 * Math.sin(a)); }
  const cap = capsuleOf(THREE, points, new THREE.Vector3(0.28, 0, 0), new THREE.Vector3(0, 1, 0));
  near(cap.radius, 0.05, 0.004);
  near(cap.from.x, 0.3, 0.005);
  assert.ok(cap.from.y > 0.02 && cap.to.y < 0.98);
});

test('physics goes out as a settings file and as the open standard inside the GLB', () => {
  const root = figure(), names = ['Tail_01', 'Tail_02', 'Tail_03'];
  names.reduce((up, name) => { const b = new THREE.Bone(); b.name = name; b.position.set(0, 0, -0.15); up.add(b); return b; }, root.getObjectByName('Hips'));
  root.updateMatrixWorld(true);
  const p = new Performer(THREE, root);
  const physics = { out: 'game', chains: { tail: { ...CHAIN, part: 'tail', limit: 'polar', up: 20, side: 10, radius: 0.02, still: 1 } }, colliders: [FLOOR] };
  const file = forEngine(p, physics, 'x');
  assert.deepEqual(file.joints.map(j => j.bone), names);
  assert.deepEqual(file.colliders.map(c => c.shape), ['plane']);
  assert.equal(file.schema, 'spring-chains/v2');
  assert.ok(UNITY_CODE.includes(`"${file.schema}"`), 'the component reads this very file');
  assert.deepEqual(file.joints.map(j => [j.row, j.late]), [[0, false], [1, false], [2, false]]);
  const glb = skeletonGlb(p.bones.map((_, i) => ({ name: p.names[i], parent: p.parentOf[i], p: p.rest[i].p.toArray(), q: p.rest[i].q.toArray(), s: [1, 1, 1], bone: true })));
  const { json } = readGlb(putSprings(glb, p, physics)), spring = json.extensions.VRMC_springBone.springs[0], name = i => json.nodes[i].name;
  assert.deepEqual(spring.joints.map(j => name(j.node)), [...names, `${names[names.length - 1]}_end`]);
  assert.ok(spring.joints[0].extensions.VRMC_springBone_limit.limit.spherical);
  // the topmost node here is a bone that moves, so the floor and the travel are counted from a still node over it
  assert.equal(name(spring.center), 'Figure');
  assert.deepEqual(json.scenes[0].nodes, [spring.center]);
  assert.equal(name(json.extensions.VRMC_springBone.colliders[0].node), 'Figure');
  assert.throws(() => putSprings(glb, p, { chains: {}, colliders: null }));
});

/** A mesh of the skin: rings of points around the bones, every ring on one bone; `cut` leaves the ends open. */
function skinned(root, rings) {
  root.updateMatrixWorld(true);
  const bones = [], at = [], on = [], tris = [], N = 16;
  root.traverse(o => { if (o.isBone) bones.push(o); });
  for (const { bone, points } of rings) {
    const first = at.length / 3, i = bones.findIndex(b => b.name === bone);
    points.forEach(([x, y, z, wide, deep], k) => {
      for (let n = 0; n < N; n += 1) { const a = n / N * 2 * Math.PI; at.push(x + wide * Math.sin(a), y, z + deep * Math.cos(a)); on.push(i, 0, 0, 0); }
      if (k) for (let n = 0; n < N; n += 1) { const m = (n + 1) % N, [p, q] = [first + (k - 1) * N, first + k * N]; tris.push(p + n, p + m, q + n, p + m, q + m, q + n); }
    });
    for (const [ring, up] of [[0, true], [points.length - 1, false]]) for (let n = 1; n + 1 < N; n += 1) { const c = first + ring * N; tris.push(c, ...(up ? [c + n + 1, c + n] : [c + n, c + n + 1])); }
  }
  const mesh = new THREE.SkinnedMesh(new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(at, 3)).setAttribute('skinIndex', new THREE.Uint16BufferAttribute(on, 4))
    .setAttribute('skinWeight', new THREE.Float32BufferAttribute(on.map((_, k) => (k % 4 ? 0 : 1)), 4)).setIndex(tris));
  root.add(mesh); mesh.bind(new THREE.Skeleton(bones));
  return mesh;
}

/** Points from top to bottom, each [y, half width, half depth], around x and z. */
const tube = (bone, x, z, rows) => ({ bone, points: rows.map(([y, wide, deep]) => [x, y, z, wide, deep ?? wide]) });

/** A figure with a body: a flat trunk, thighs that narrow to the knee, palms as plates, and a skirt of eight chains. */
function dressed() {
  const root = figure(), hips = root.getObjectByName('Hips'), add = (name, up, p) => { const b = new THREE.Bone(); b.name = name; b.position.set(...p); up.add(b); return b; };
  add('RightHand', add('RightForeArm', add('RightArm', hips, [-0.2, 0.5, 0]), [-0.3, 0, 0]), [-0.25, 0, 0]);
  root.updateMatrixWorld(true);
  const middle = hips.getWorldPosition(new THREE.Vector3());
  for (let k = 0; k < 8; k += 1) { const a = k * Math.PI / 4, up = add(`Skirt_${k}_a`, hips, [0.17 * Math.sin(a), 0, 0.17 * Math.cos(a)]); add(`Skirt_${k}_b`, up, [0.06 * Math.sin(a), -0.17, 0.06 * Math.cos(a)]); }
  root.updateMatrixWorld(true);
  const of = name => root.getObjectByName(name).getWorldPosition(new THREE.Vector3()), rings = [tube('Hips', middle.x, middle.z, [[middle.y + 0.12, 0.15, 0.1], [middle.y, 0.17, 0.11], [middle.y - 0.08, 0.15, 0.1]])];
  for (const side of ['Left', 'Right']) {
    const [hip, knee, ankle, hand] = ['UpLeg', 'Leg', 'Foot', 'Hand'].map(n => of(side + n));
    rings.push(tube(`${side}UpLeg`, hip.x, hip.z, [[hip.y, 0.085], [(hip.y + knee.y) / 2, 0.07], [knee.y, 0.045]]), tube(`${side}Leg`, knee.x, knee.z, [[knee.y, 0.045], [ankle.y, 0.03]]),
      tube(`${side}Hand`, hand.x, hand.z, [[hand.y + 0.01, 0.03, 0.015], [hand.y - 0.09, 0.045, 0.015], [hand.y - 0.16, 0.03, 0.012]]));
  }
  skinned(root, rings);
  // the skirt: every point between two chains follows both
  const bones = [], at = [], on = [], much = [];
  root.traverse(o => { if (o.isBone) bones.push(o); });
  const i = name => bones.findIndex(b => b.name === name);
  for (let k = 0; k < 8; k += 1) for (const part of 'ab') for (const share of [0.3, 0.5, 0.7]) {
    const [p, q] = [`Skirt_${k}_${part}`, `Skirt_${(k + 1) % 8}_${part}`];
    at.push(...of(p).lerp(of(q), share).toArray()); on.push(i(p), i(q), 0, 0); much.push(1 - share, share, 0, 0);
  }
  const cloth = new THREE.SkinnedMesh(new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(at, 3)).setAttribute('skinIndex', new THREE.Uint16BufferAttribute(on, 4)).setAttribute('skinWeight', new THREE.Float32BufferAttribute(much, 4)));
  root.add(cloth); cloth.bind(new THREE.Skeleton(bones));
  return new Performer(THREE, root);
}

test('capsules follow the shape of the body: hands and shins too, never the clothes', () => {
  const p = dressed(), all = bodyCapsules(THREE, p), on = name => all.filter(c => c.bone === name), out = standsOut(THREE, p, all);
  assert.ok(out.most < 0.006 * p.height, `95 of 100 points of the skin are outside by less than ${out.most}`);
  for (const name of ['Hips', 'LeftUpLeg', 'RightUpLeg', 'LeftLeg', 'RightLeg', 'LeftHand', 'RightHand']) assert.ok(on(name).length, name);
  assert.ok(!all.some(c => c.bone.startsWith('Skirt')));
  assert.equal(on('LeftHand')[0].group, 'hands');
  assert.ok(on('LeftHand').every(c => c.radius < 0.03), 'a palm is a plate, not a ball');
  assert.ok(on('Hips').every(c => c.radius < 0.125), 'a flat trunk is not a barrel');
  assert.deepEqual(bodyCapsules(THREE, p), all, 'the same figure gets the same capsules');
  assert.ok(bodyCapsules(THREE, p, 'few').length <= all.length);
  const cloth = fewFor(THREE, p, all, 6);
  assert.equal(cloth.length, 6);
  for (const name of ['LeftHand', 'RightHand']) assert.ok(cloth.some(c => c.bone === name), 'both palms press the cloth of an engine');
});

test('a shoulder modelled with the arm raised gets a capsule that does not hang over the arm let down', () => {
  const root = figure(), hips = root.getObjectByName('Hips'), arm = root.getObjectByName('LeftArm'), shoulder = new THREE.Bone(), N = 24;
  shoulder.name = 'LeftShoulder'; shoulder.position.set(0.06, 0.5, 0); hips.add(shoulder); shoulder.add(arm); arm.position.set(0.14, 0, 0);
  root.updateMatrixWorld(true);
  // one sleeve of skin from the neck to the elbow: between them it goes from the shoulder to the arm little by little
  const bones = [], at = [], on = [], much = [], tris = [], xs = Array.from({ length: 24 }, (_, k) => 0.04 + 0.02 * k);
  root.traverse(o => { if (o.isBone) bones.push(o); });
  xs.forEach((x, k) => { const w = Math.min(1, Math.max(0, (x - 0.08) / 0.24)); for (let n = 0; n < N; n += 1) { const a = n / N * 2 * Math.PI; at.push(x, 1.5 + 0.05 * Math.cos(a), 0.05 * Math.sin(a)); on.push(bones.indexOf(shoulder), bones.indexOf(arm), 0, 0); much.push(1 - w, w, 0, 0); if (k) { const m = (n + 1) % N, [p, q] = [(k - 1) * N, k * N]; tris.push(p + n, p + m, q + n, p + m, q + m, q + n); } } });
  for (const [ring, up] of [[0, true], [xs.length - 1, false]]) for (let n = 1; n + 1 < N; n += 1) { const c = ring * N; tris.push(c, ...(up ? [c + n + 1, c + n] : [c + n, c + n + 1])); }
  const geometry = new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(at, 3)).setAttribute('skinIndex', new THREE.Uint16BufferAttribute(on, 4)).setAttribute('skinWeight', new THREE.Float32BufferAttribute(much, 4)).setIndex(tris), low = new THREE.Float32BufferAttribute(at.map((v, k) => (k % 3 === 1 ? -0.035 * Math.sin(Math.PI * Math.min(1, (at[k - 1] - 0.04) / 0.3)) : 0)), 3);
  low.name = 'Corr_ShldrDown_60_L'; geometry.morphAttributes.position = [low]; geometry.morphTargetsRelative = true;  // the shape that lowers the shoulder with the arm
  const mesh = new THREE.SkinnedMesh(geometry);
  root.add(mesh); mesh.bind(new THREE.Skeleton(bones));
  const p = new Performer(THREE, root), all = bodyCapsules(THREE, p).filter(c => c.bone === 'LeftShoulder');
  assert.ok(all.length, 'the shoulder has a capsule');
  assert.equal(mesh.morphTargetInfluences[0], 0, 'the shapes are left as they were');
  assert.equal(p.bones[p.byName.get('LeftArm')].quaternion.angleTo(p.rest[p.byName.get('LeftArm')].q), 0, 'the figure is left as it was');
  // no arm hangs straight down nor stands out for long: the shoulder stays put, the skin over it goes down
  p.bones[p.byName.get('LeftArm')].quaternion.setFromAxisAngle(new THREE.Vector3(0, 0, 1), -60 * Math.PI / 180);
  root.updateMatrixWorld(true); p.fixes.apply(); mesh.skeleton.update();
  assert.ok(mesh.morphTargetInfluences[0] > 0.9);
  const skin = Array.from({ length: at.length / 3 }, (_, k) => mesh.getVertexPosition(k, new THREE.Vector3()).applyMatrix4(mesh.matrixWorld)), dot = new THREE.Vector3(), near = new THREE.Vector3(), n = new THREE.Vector3();
  const faces = Array.from({ length: tris.length / 3 }, (_, k) => new THREE.Triangle(...tris.slice(3 * k, 3 * k + 3).map(v => skin[v]))).filter(f => f.getArea() > 1e-9);
  let over = 0;
  for (const c of all) for (let k = 0; k <= 10; k += 1) for (let m = -6; m <= 6; m += 1) {  // the upper side of the capsule: how far it is over the skin
    const a = m / 6 * Math.PI / 2; dot.set(...c.from).lerp(new THREE.Vector3(...c.to), k / 10).add(new THREE.Vector3(c.radius * Math.sin(a), c.radius * Math.cos(a), 0));
    if (dot.x < 0.06) continue;  // the sleeve is cut there, where a body has its neck
    let least = Infinity, out = 0;
    for (const f of faces) { const d = f.closestPointToPoint(dot, near).distanceTo(dot); if (d < least - 1e-7) { least = d; out = Math.sign(near.subVectors(dot, near).dot(f.getNormal(n))); } }
    over = Math.max(over, out * least);
  }
  // a ball inside may stand out by the measure of the fit, and the capsule grows by it once more at most
  const most = 2 * FITS.find(f => f.id === 'usual').off * p.height;
  assert.ok(over < most, `the capsule is ${over} over the skin of the shoulder, not ${most}`);
});

test('capsules put anew keep what a person changed', () => {
  const p = dressed(), physics = refit(THREE, p, { chains: {}, colliders: null }), auto = () => physics.colliders.filter(c => c.auto), was = auto(), radius = Object.fromEntries(was.map(c => [c.id, c.radius]));
  assert.equal(physics.colliders[0].id, 'floor');
  thicken(physics, 'hands', 0.01);
  for (const c of auto()) near(c.radius - radius[c.id], c.group === 'hands' ? 0.01 : 0, 1e-6);
  auto().filter(c => c.group === 'legs').forEach(c => { c.on = false; });
  const own = auto().find(c => c.group === 'trunk');
  Object.assign(own, { was: own.id, id: 'col-1', auto: false, radius: 0.2 });
  refit(THREE, p, physics);
  assert.equal(auto().length, was.length - 1);
  assert.ok(auto().every(c => (c.group === 'legs') === (c.on === false)));
  near(auto().find(c => c.group === 'hands').radius, was.find(c => c.group === 'hands').base + 0.01, 1e-6);
  assert.equal(physics.colliders.find(c => c.id === 'col-1').radius, 0.2);
  refit(THREE, p, physics, 'few');
  assert.ok(auto().filter(c => c.group === 'legs').every(c => c.on === false), 'legs stay off when there are fewer of them');
});

test('what was switched off or moved comes back when the number of capsules is changed there and back', () => {
  const p = dressed(), physics = refit(THREE, p, { chains: {}, colliders: null }), of = id => physics.colliders.find(c => c.id === id), auto = () => physics.colliders.filter(c => c.auto), was = auto().map(c => c.id);
  const count = new Map();
  auto().forEach(c => count.set(c.bone, (count.get(c.bone) || 0) + 1));
  const [bone] = [...count].filter(([b]) => b !== 'LeftHand').sort((a, b) => b[1] - a[1])[0], last = `auto-${bone}-${count.get(bone)}`, hand = { ...of('auto-LeftHand-1') };
  of(last).on = false;
  Object.assign(of('auto-LeftHand-1'), { was: 'auto-LeftHand-1', fit: 'usual', id: 'col-1', auto: false, from: [1, 1, 1], to: [1, 1.1, 1] });
  refit(THREE, p, physics, 'few');
  // one that stands where the moved one was is not put, the others of the bone are
  const there = auto().filter(c => c.bone === 'LeftHand'), whole = bodyCapsules(THREE, p, 'few').filter(c => c.bone === 'LeftHand'), gone = whole.filter(c => !there.some(x => x.id === c.id));
  assert.equal(gone.length, 1);
  const near2 = Math.min(...['from', 'to'].map(end => Math.hypot(...hand.from.map((v, x) => v - gone[0][end][x]))));
  assert.ok(near2 < Math.max(hand.radius, gone[0].radius), `the one left out stands ${near2} from the moved one`);
  assert.ok(auto().every(c => c.on), 'another capsule of the same number is not switched off instead');
  refit(THREE, p, physics, 'usual');
  assert.deepEqual(auto().filter(c => !c.on).map(c => c.id), [last]);
  assert.deepEqual(auto().map(c => c.id), was.filter(id => id !== 'auto-LeftHand-1'));
});

test('a file from before the capsules by the shape keeps what was done to a bone', () => {
  const p = dressed(), old = (bone, more) => ({ id: `auto-${bone}`, name: bone, bone, shape: 'capsule', from: [0, 1, 0], to: [0, 1.1, 0], radius: 0.05, on: true, auto: true, ...more });
  const physics = refit(THREE, p, { chains: {}, colliders: [{ ...FLOOR }, old('Hips'), old('LeftUpLeg', { on: false }), old('RightLeg', { auto: false })] }, 'usual'), on = bone => physics.colliders.filter(c => c.bone === bone);
  assert.ok(on('LeftUpLeg').length && on('LeftUpLeg').every(c => c.on === false), 'switched off stays off');
  assert.deepEqual(on('RightLeg').map(c => c.id), ['auto-RightLeg'], 'the one put right by hand stands alone');
  assert.ok(on('Hips').length && on('Hips').every(c => c.on && c.group === 'trunk'));
});

test('a bare skeleton swings with nothing but the floor to hit', () => {
  const p = tailed(), set = refit(THREE, p, physics({ soft: 0.8 }, null));
  assert.deepEqual(set.colliders.map(c => c.id), ['floor']);
  assert.equal(new Rope(p, set).joints.length, 3);
  assert.equal(standsOut(THREE, p, []).most, 0);
  assert.equal(forEngine(p, set).joints.length, 3);
  const own = Array.from({ length: 20 }, (_, k) => ({ id: `c${k}`, name: 'c', bone: 'Hips', shape: 'sphere', from: [0, 1, 0], to: [0, 1, 0], radius: 0.05, on: true }));
  assert.equal(fewFor(THREE, p, own, 16).length, 16);
});

test('a finger with an empty bone at its end keeps the capsule of its first one', () => {
  const root = figure(), hand = root.getObjectByName('LeftHand'), rings = [];
  let up = hand;
  for (let k = 1; k <= 4; k += 1) { const b = new THREE.Bone(); b.name = `LeftHandIndex${k}`; b.position.set(k === 1 ? 0.09 : 0.04, 0, 0); up.add(b); up = b; }
  root.updateMatrixWorld(true);
  const at = b => b.getWorldPosition(new THREE.Vector3()), along = (bone, from, long, wide) => ({ bone, points: [0, 0.5, 1].map(k => [from.x + long * k, from.y, from.z, wide]) });
  rings.push(along('LeftHand', at(hand), 0.09, 0.03), ...[1, 2, 3].map(k => along(`LeftHandIndex${k}`, at(root.getObjectByName(`LeftHandIndex${k}`)), 0.04, 0.009)));
  const mesh = skinned(root, rings), v = mesh.geometry.attributes.position, N = 16;
  // the rings of a finger stand across it
  for (let i = 0; i < v.count; i += 1) { const a = i % N / N * 2 * Math.PI, wide = i < 3 * N ? 0.03 : 0.009, y = at(hand).y; v.setY(i, y + wide * Math.sin(a) * (i < 3 * N ? 0.4 : 1)); v.setZ(i, wide * Math.cos(a)); v.setX(i, (i < 3 * N ? at(hand).x + 0.045 * Math.floor(i / N) : at(hand).x + 0.09 + 0.04 * Math.floor((i - 3 * N) / (3 * N)) + 0.02 * (Math.floor(i / N) % 3))); }
  const all = bodyCapsules(THREE, new Performer(THREE, root)).map(c => c.bone);
  for (const k of [1, 2, 3]) assert.ok(all.includes(`LeftHandIndex${k}`), `phalanx ${k}: ${all}`);
});

test('a long low figure gets capsules at both of its ends', () => {
  const root = new THREE.Group(), add = (name, up, z) => { const b = new THREE.Bone(); b.name = name; b.position.set(0, up === root ? 0.3 : 0, z); up.add(b); return b; }, hips = add('Hips', root, 0);
  const head = add('Head', add('Neck', add('Spine', hips, 0.35), 0.35), 0.3);
  let tail = hips;
  for (let k = 1; k <= 4; k += 1) tail = add(`Tail_0${k}`, tail, k === 1 ? -0.2 : -0.3);
  root.updateMatrixWorld(true);
  const names = ['Tail_04', 'Tail_03', 'Tail_02', 'Tail_01', 'Hips', 'Spine', 'Neck', 'Head'], z = n => root.getObjectByName(n).getWorldPosition(new THREE.Vector3()).z;
  const mesh = skinned(root, names.map((bone, k) => ({ bone, points: [0, 0.5, 1].map(s => [0, 0.3, z(bone) + s * ((names[k + 1] ? z(names[k + 1]) : z('Head') + 0.2) - z(bone)), 0.08]) }))), v = mesh.geometry.attributes.position;
  for (let i = 0; i < v.count; i += 1) { const a = i % 16 / 16 * 2 * Math.PI, middle = names[Math.floor(i / 48)], next = names[Math.floor(i / 48) + 1]; v.setXYZ(i, 0.08 * Math.sin(a), 0.3 + 0.08 * Math.cos(a), z(middle) + Math.floor(i % 48 / 16) / 2 * ((next ? z(next) : z('Head') + 0.2) - z(middle))); }
  const p = new Performer(THREE, root), all = bodyCapsules(THREE, p);
  assert.ok(2.3 > 3.15 * p.height, `the figure is ${p.height} high`);
  for (const bone of names) assert.ok(all.some(c => c.bone === bone), `${bone} has a capsule`);
  assert.ok(head && standsOut(THREE, p, all).most < 0.02);
});

test('a capsule made thicker than the room at rest still holds the cloth and does not lift it at rest', () => {
  const p = dressed(), chains = { skirt: { ...CHAIN, soft: 0.8, heavy: 0, radius: 0.004, limit: 'none', roots: Array.from({ length: 8 }, (_, k) => `Skirt_${k}_a`) } }, i = p.byName.get('Skirt_0_a'), tip = p.restWorld[p.byName.get('Skirt_0_b')].clone();
  const aside = tip.clone().sub(p.restWorld[p.rig.hips]).setY(0).normalize(), heart = tip.clone().addScaledVector(aside, -0.06), ball = { id: 'b', name: 'b', bone: '', shape: 'sphere', from: heart.toArray(), base: 0.04, radius: 0.09, on: true };
  const rope = new Rope(p, { chains, colliders: [ball] }), c = rope.colliders[0], j = rope.joints.find(x => x.i === i), rest = () => { p.bones.forEach((b, k) => { b.quaternion.copy(p.rest[k].q); }); p.root.updateMatrixWorld(true); };
  for (let k = 0; k < 60; k += 1) { rest(); rope.begin(); rope.step(); }
  near(j.at.distanceTo(tip), 0, 2e-3);
  let least = Infinity;
  for (let k = 0; k < 60; k += 1) { c.from.copy(heart).addScaledVector(aside, 0.08 * k / 60); c.to.copy(c.from); rest(); rope.begin(); rope.step(); least = Math.min(least, j.at.distanceTo(c.a)); }
  assert.ok(least > 0.055, `the end of the bone is ${least} from the middle of a ball it had 6 cm from`);
  // the open standard has no such word: there the capsule is as thick as the room at rest
  const bare = skeletonGlb(p.bones.map((_, k) => ({ name: p.names[k], parent: p.parentOf[k], p: p.rest[k].p.toArray(), q: p.rest[k].q.toArray(), s: [1, 1, 1], bone: true }))), glb = putSprings(bare, p, { chains, colliders: [ball] }), { colliders, springs } = readGlb(glb).json.extensions.VRMC_springBone;
  assert.ok(colliders[0].shape.sphere.radius < 0.0601 && springs.every(s => s.joints.every(x => !(x.hitRadius < 0))));
});

test('leaving out far pairs changes nothing in the swing', () => {
  const swing = (naive, edge) => {
    const p = dressed(), chains = { skirt: { ...CHAIN, soft: 0.9, damp: 0.2, heavy: 0.3, limit: 'cone', up: 12, roots: Array.from({ length: 8 }, (_, k) => `Skirt_${k}_a`) } }, rope = new Rope(p, refit(THREE, p, { chains, colliders: null })), out = [];
    let looked = 0, pulled = 0, over = -Infinity;
    if (edge !== undefined) rope.edge = edge;
    if (naive) { rope._beside = it => { it.near = it.hits; }; [...rope.joints, ...rope.ties].forEach(it => it.hits.forEach(h => Object.defineProperty(h, 'until', { get: () => -Infinity, set() {} }))); }
    const room = Object.fromEntries(['_room', '_roomOfTie'].map(name => { const f = rope[name].bind(rope); rope[name] = (...a) => { looked += 1; return f(...a); }; return [name, f]; }));
    for (let k = 0; k < 120; k += 1) {
      const t = k / 60, set = (name, x) => { const i = p.byName.get(name); p.bones[i].quaternion.copy(p.rest[i].q).multiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), x)); };
      p.bones.forEach((b, i) => { b.quaternion.copy(p.rest[i].q); });
      set('LeftUpLeg', -1.1 * Math.max(0, Math.sin(7 * t))); set('RightUpLeg', -1.1 * Math.max(0, -Math.sin(7 * t)));
      p.bones[p.rig.hips].position.z = 1.4 * t; set('Hips', 0.4 * Math.sin(5 * t)); p.bones[p.rig.hips].rotateY(1.5 * Math.sin(11 * t)); p.root.updateMatrixWorld(true);
      if (k === 70) rope.reset();  // the figure was put back
      rope.begin(); rope.step(); pulled += rope.ties.filter(x => x.at === 1 && x.a.at.distanceTo(x.b.at) > 1.11 * x.length).length; rope.joints.forEach(j => out.push(...j.at.toArray()));
      // no pair is nearer than what was left to it by the ways the two have gone
      if (!naive) for (const it of [...rope.joints, ...rope.ties]) for (const h of it.hits) over = Math.max(over, h.until - h.c.path - (it.a ? it.a.path + it.b.path : it.path) - room[it.a ? '_roomOfTie' : '_room'](it, h));
    }
    return { out, looked, pulled, over };
  }, quick = swing(false), slow = swing(true), tight = swing(false, 1e-4);  // lists of neighbours that end at once
  assert.ok(quick.pulled > 50, `the cloth between the chains is stretched ${quick.pulled} times`);
  for (const one of [quick, tight]) assert.ok(one.over < 1e-9, `a pair is ${one.over} nearer than it was thought`);
  quick.out.forEach((v, k) => near(v, slow.out[k], 1e-9));
  assert.ok(quick.looked < 0.25 * slow.looked, `${quick.looked} distances instead of ${slow.looked}`);
});

/** A ball goes from one place to another in a second; `after(rope)` looks at every step. */
function roll(p, chains, from, to, radius, after) {
  const ball = { id: 'ball', name: 'ball', bone: '', shape: 'sphere', from, radius, on: true }, rope = new Rope(p, { chains, colliders: [ball] }), c = rope.colliders[0];
  for (let k = 0; k <= 60; k += 1) { c.from.set(...from.map((v, x) => v + (to[x] - v) * k / 60)); c.to.copy(c.from); p.bones.forEach((b, i) => { b.quaternion.copy(p.rest[i].q); }); p.root.updateMatrixWorld(true); rope.begin(); rope.step(); after(rope, c.a, k); }
  return rope;
}

test('a small ball does not pass between the ends of the bones nor between two chains of a skirt', () => {
  // against the middle of a bone 15 cm long, a ball of 2 cm
  const long = tailed();
  let least = Infinity;
  roll(long, physics({ soft: 0.8, heavy: 0, radius: 0.005, limit: 'none' }).chains, [0, 1.1, -0.225], [0, 0.96, -0.225], 0.02, (rope, at) => rope.joints.slice(0, 2).forEach(j => {
    const line = new THREE.Line3(j.head, j.at); least = Math.min(least, line.closestPointToPoint(at, true, new THREE.Vector3()).distanceTo(at)); }));
  assert.ok(least > 0.0235, `the bone is ${least} from the middle of the ball`);
  // against the cloth halfway between two chains
  const p = dressed(), skirt = { skirt: { ...CHAIN, soft: 0.8, heavy: 0, radius: 0.004, limit: 'none', roots: Array.from({ length: 8 }, (_, k) => `Skirt_${k}_a`) } };
  const [a, b] = ['Skirt_0_b', 'Skirt_1_b'].map(n => p.restWorld[p.byName.get(n)]), mid = a.clone().add(b).multiplyScalar(0.5), aside = mid.clone().sub(p.restWorld[p.rig.hips]).setY(0).normalize();
  assert.ok(a.distanceTo(b) > 0.16, 'the ball is thinner than the room between the chains');
  let near2 = Infinity, moved = 0;
  const rope = roll(p, skirt, mid.clone().addScaledVector(aside, 0.12).toArray(), mid.clone().addScaledVector(aside, -0.05).toArray(), 0.03, (r, at) => {
    const t = r.ties.find(x => x.at === 1 && [x.a, x.b].every(j => ['Skirt_0_a', 'Skirt_1_a'].includes(p.names[j.i])));
    near2 = Math.min(near2, new THREE.Line3(t.a.at, t.b.at).closestPointToPoint(at, true, new THREE.Vector3()).distanceTo(at)); moved = t.a.at.distanceTo(a); });
  assert.equal(rope.ties.filter(t => t.at === 1).length, 16, 'eight chains side by side at two depths');
  assert.ok(near2 > 0.0335, `the cloth is ${near2} from the middle of the ball`);
  assert.ok(moved > 0.05, 'the chains gave way');
  // against the middle of the hole between two chains and two rows, a knee
  const [q, w] = ['Skirt_0_b', 'Skirt_1_b'].map(n => p.byName.get(n)), tall = rope.joints.find(j => j.i === q).length, heart = p.restWorld[q].clone().add(p.restWorld[w]).multiplyScalar(0.5);
  assert.ok(tall > 0.1, 'the hole is taller than the ball');
  heart.y -= tall / 2;
  let least3 = Infinity, side = Infinity;
  roll(p, skirt, heart.clone().addScaledVector(aside, -0.12).toArray(), heart.clone().addScaledVector(aside, 0.04).toArray(), 0.04, (r, at) => {
    const [x, y] = [q, w].map(i => r.joints.find(j => j.i === i)), on = (j, v) => j.head.clone().lerp(j.at, v);
    for (let u = 0; u <= 10; u += 1) for (let v = 0; v <= 10; v += 1) least3 = Math.min(least3, on(x, v / 10).lerp(on(y, v / 10), u / 10).distanceTo(at));
    side = Math.min(side, on(x, 0.5).lerp(on(y, 0.5), 0.5).sub(at).dot(aside)); });
  // straight cloth between two ties cuts into the ball by no more than their distance from each other allows
  const many = rope.ties.filter(t => t.a.i === q || t.b.i === q).length / 2, sink = Math.sqrt(0.044 ** 2 - (tall / many / 2) ** 2);
  assert.ok(many === 3 && least3 > sink - 1e-3 && side > 0, `the cloth is ${least3} from the middle of a ball of 4 cm, not ${sink}; ties ${many}`);
});

test('hair meets a tail where the tail is, not where the clip left it', () => {
  const root = new THREE.Group(), add = (name, up, p) => { const b = new THREE.Bone(); b.name = name; b.position.set(...p); up.add(b); return b; }, hips = add('Hips', root, [0, 1, 0]);
  let tail = hips, lock = add('Lock_root', hips, [0, 0.05, -0.32]);
  for (let k = 1; k <= 3; k += 1) tail = add(`Tail_0${k}`, tail, [0, 0, -0.15]);
  for (let k = 1; k <= 3; k += 1) lock = add(`Lock_0${k}`, lock, [0.08, 0, 0]);
  const p = new Performer(THREE, root), ride = { id: 't', name: 'tail', bone: 'Tail_02', shape: 'capsule', from: [0, 1, -0.3], to: [0, 1, -0.45], radius: 0.03, on: true };
  const rope = new Rope(p, { chains: { hair: { ...CHAIN, soft: 0.6, heavy: 0, radius: 0.005, roots: ['Lock_01'] }, tail: { ...CHAIN, part: 'tail', soft: 0.9, heavy: 1, limit: 'none' } }, colliders: [ride] });
  assert.deepEqual(rope.joints.map(j => j.chain), ['tail', 'tail', 'tail', 'hair', 'hair', 'hair'], 'what carries a capsule goes first');
  assert.ok(rope.joints.every(j => (j.chain === 'hair') === (j.hits.length === 1)), 'a tail does not hit itself');
  for (let k = 0; k < 90; k += 1) { p.bones.forEach((b, i) => { b.quaternion.copy(p.rest[i].q); }); p.root.updateMatrixWorld(true); rope.begin(); rope.step(); }
  const c = rope.colliders[0], bone = p.bones[p.byName.get('Tail_02')];
  p.root.updateMatrixWorld(true);
  near(c.a.distanceTo(bone.getWorldPosition(new THREE.Vector3())), 0, 1e-6);
  assert.ok(c.b.y < 0.95, 'the tail hangs, and its capsule with it');
});

test('a shape for the way there goes with its own shape and is no blink by itself', () => {
  const root = figure(), names = ['Blink_L', 'Blink_L_25', 'Blink_L_50', 'Blink_L_75', 'Jaw_10'];
  const geometry = new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute([0, 0, 0], 3));
  geometry.morphAttributes.position = names.map(name => { const a = new THREE.Float32BufferAttribute([0, 0, 0], 3); a.name = name; return a; });
  const face = new THREE.Mesh(geometry);
  face.updateMorphTargets();
  root.add(face);
  const p = new Performer(THREE, root), doc = newDoc(), sources = { base: null, strips: new Map() };
  assert.deepEqual([...p.between.keys()], ['Blink_L_25', 'Blink_L_50', 'Blink_L_75']);
  const at = v => { doc.layers[0].shapes = { Blink_L: [{ t: 0, v: [v] }] }; p.pose(0, doc, sources); return [...face.morphTargetInfluences].map(x => Math.round(x * 100) / 100); };
  assert.deepEqual(at(0.25), [0.25, 1, 0, 0, 0]);
  assert.deepEqual(at(0.4), [0.4, 0.4, 0.6, 0, 0]);
  assert.deepEqual(at(1), [1, 0, 0, 0, 0]);
  doc.layers[0].shapes = {}; doc.autos = { 'blink:face': usualAuto('blink') };
  p.enliven(doc, sources, 4);
  assert.deepEqual(p.autos.shapes.map(s => s.name), ['Blink_L']);
});

test('an eye that blinks is neither wide open nor narrowed while it is shut', () => {
  const root = figure(), names = ['eyeBlinkLeft', 'eyeBlinkRight', 'eyeWideLeft', 'eyeSquintRight', 'browInnerUp'];
  const geometry = new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute([0, 0, 0], 3));
  geometry.morphAttributes.position = names.map(name => { const a = new THREE.Float32BufferAttribute([0, 0, 0], 3); a.name = name; return a; });
  const face = new THREE.Mesh(geometry);
  face.updateMorphTargets();
  root.add(face);
  const p = new Performer(THREE, root), doc = newDoc(), sources = { base: null, strips: new Map() };
  doc.layers[0].shapes = { eyeWideLeft: [{ t: 0, v: [.8] }], eyeSquintRight: [{ t: 0, v: [.4] }], browInnerUp: [{ t: 0, v: [1] }] };
  doc.autos = { 'blink:face': usualAuto('blink') };
  p.enliven(doc, sources, 12);
  const seen = Array.from({ length: 1200 }, (_, i) => { p.pose(i / 100, doc, sources); return [...face.morphTargetInfluences]; });
  assert.ok(seen.some(v => v[0] === 1) && seen.some(v => v[0] === 0) && seen.some(v => v[0] > .2 && v[0] < .8));
  for (const [left, right, wide, narrow, brow] of seen) {
    assert.equal(left, right);
    assert.ok(Math.abs(wide - .8 * (1 - left)) < 1e-6 && Math.abs(narrow - .4 * (1 - right)) < 1e-6 && brow === 1, String([left, wide, narrow, brow]));
  }
});

test('a movement chosen in the list is opened while another file is still on the scene', async () => {
  const capture = { key: 'product:takes/w02.fbx', model: 'product:takes/w02.fbx', video: '', remarks: [] };
  const film = { key: 'product:video/w02.mp4', model: '', video: 'product:video/w02.mp4', remarks: [] };
  const data = { stages: ['Видео', 'Захват', 'В игре'], movements: [{ code: 'w02', title: 'w02 Шаг', steps: [[film], [capture], []], now: { stage: 1, need: 'review' } }] };
  const shown = [];
  let open = 'companion:models/other.glb';
  const none = () => {};
  const moves = mountMoves({ env: { pid: () => 'p', board: async () => data }, el: none, press: none, section: none, toast: none, repaint: none, repaintTime: none, repaintMark: none,
    openKey: () => open, show: (m, stage, item) => { shown.push([m.code, stage, item?.key]); open = item?.key; } });
  await moves.load();
  await moves.open('w02');
  await moves.open('w02', 0);
  assert.deepEqual(shown, [['w02', 1, capture.key], ['w02', 0, film.key]]);
});

/** The list of movements over a board that answers when the test says so. */
function listOver(board, more = {}) {
  const none = () => {}, page = { pid: 'one', open: '' };
  const moves = mountMoves({ env: { pid: () => page.pid, board }, el: none, press: none, section: none, toast: none, repaint: none, repaintTime: none, repaintMark: none, fps: () => 30, stop: none, focus: none,
    openKey: () => page.open, show: (m, stage, item) => { page.open = item?.key; }, ...more });
  return { moves, page };
}

test('the empty scene asks to choose only when there is something to choose from', async () => {
  const { moves, page } = listOver(async (action, { project_id: id }) => ({ stages: ['Видео'], movements: id === 'full' ? [{ code: 'w01', steps: [[]], now: { stage: 0, need: 'make' } }] : [] }));
  assert.equal(moves.invite(), '', 'nothing is known yet');
  await moves.load();
  assert.ok(moves.isEmpty(), 'a project without movements begins its first one right here');
  page.pid = 'full'; moves.forget();
  await moves.load();
  assert.ok(!moves.isEmpty());
  assert.equal(moves.invite(), 'Выберите движение слева.');
  page.pid = ''; moves.forget();
  assert.equal(moves.invite(), 'Проект не выбран.');
});

test('a list that comes after another project was opened is not taken for its own', async () => {
  const waiting = [], { moves, page } = listOver((action, { project_id: id }) => new Promise(done => { waiting.push(() => done({ stages: ['Видео'], movements: [], of: id })); }));
  const first = moves.load();
  page.pid = 'two'; moves.forget();
  const second = moves.load();
  assert.equal(waiting.length, 2, 'the new project is read at once');
  waiting[1](); await second;
  waiting[0](); await first;
  assert.equal(moves.state.data.of, 'two');
});

test('a list asked for while another reading is on its way is read once more after it', async () => {
  const waiting = [], { moves } = listOver(() => new Promise(done => { waiting.push(n => done({ stages: ['Видео'], movements: [], n })); }));
  const first = moves.load(), second = moves.load(true), third = moves.load(true);
  assert.equal(waiting.length, 1);
  waiting[0](1); await first; await new Promise(r => { setTimeout(r); });
  assert.equal(waiting.length, 2, 'that reading may have begun before the change: one more, for both who asked');
  waiting[1](2); await Promise.all([second, third]);
  assert.equal(moves.state.data.n, 2);
  assert.equal(waiting.length, 2);
});

/** The panels as plain objects: what stands in them and what a press does; the field to search in and the icons are made by the page itself. */
function plainPage() {
  const made = () => ({ setAttribute() {}, append() {}, appendChild() {}, addEventListener() {}, classList: { add() {}, toggle() {} }, dataset: {}, style: {} });
  globalThis.document = { ...globalThis.document, createElementNS: made, createElement: made };
}
const PLAIN = { el: (tag, props, ...kids) => ({ tag, props, kids }), press: (title, run, more) => ({ title, run, more }), section: (title, ...kids) => ({ title, kids }), nextStep: () => null, range: () => null, repaintRight: () => {}, batch: () => null };
const nodesOf = node => (Array.isArray(node) ? node.flatMap(nodesOf) : node && typeof node === 'object' ? [node, ...(node.kids || []).flatMap(nodesOf)] : []);
const oneMovement = (steps, more = {}) => ({ stages: steps.map((_, i) => `Этап ${i + 1}`), ways: {}, movements: [{ code: 'w01', title: 'Шаг', group: '', track: '', names: [], steps, now: { stage: 0, need: 'review' }, ...more }] });
const attempt = (name, more = {}) => ({ key: `product:${name}`, video: `product:${name}`, model: '', modified: 5, written: 5, verdict: '', updated_at: '', remarks: [], answers: [], ...more });

test('an attempt with a model and a video of it shows either: the board does not show its video any more', async () => {
  plainPage();
  const both = attempt('rig/w01.mp4', { model: 'product:rig/w01.glb' }), shown = [], page = { open: '' };
  const { moves } = listOver(async () => oneMovement([[attempt('shots/w01.mp4')], [both]]), { ...PLAIN, openKey: () => page.open, show: (m, stage, it) => { shown.push([stage, it.model, it.video]); page.open = it.model || it.video; } });
  await moves.load(); await moves.open('w01', 1);
  const pick = title => nodesOf(moves.panel()).find(n => n.tag === 'button' && n.kids.includes(title));
  assert.equal(pick('Модель').props['aria-pressed'], 'true');
  await pick('Видео').props.on.click();
  assert.deepEqual(shown.at(-1), [1, '', both.video]);
  assert.equal(moves.item().key, both.key, 'the verdict and the remarks are of the same attempt');
  assert.equal(pick('Видео').props['aria-pressed'], 'true');
  await pick('Модель').props.on.click();
  assert.deepEqual(shown.at(-1), [1, both.model, both.video]);
  await moves.open('w01', 0);
  assert.equal(pick('Видео'), undefined, 'a clip has nothing else to show');
});

test('an attempt whose model does not open is judged all the same', async () => {
  plainPage();
  const take = attempt('rig/w01.mp4', { model: 'product:rig/w01.glb' }), page = { open: '' }, sent = [];
  const { moves } = listOver(async (action, payload) => { if (action === 'list_movements') return oneMovement([[attempt('shots/w01.mp4')], [take]]); sent.push([payload.item_key, payload.verdict]); return { entry: { verdict: payload.verdict, comment: '', updated_at: 'now' } }; },
    { ...PLAIN, approved: () => {}, openKey: () => page.open, show: (m, stage, it) => { page.open = it.model ? 'product:hero.glb' : it.video; if (it.model) moves.broken(it); } });
  await moves.load(); await moves.open('w01', 1);
  assert.match(JSON.stringify(moves.panel()), /Модель этой попытки не открылась/);
  await nodesOf(moves.panel()).find(n => /is-dislike/.test(n.props?.class || '')).props.on.click();
  assert.deepEqual(sent, [[take.key, 'dislike']]);
  page.open = 'product:other.glb';
  moves.opened(page.open);
  assert.equal(moves.item()?.key === take.key, false, 'another file opened by hand is not taken for the attempt');
});

test('a material of a movement is judged on the bench like an attempt and opens no stage', async () => {
  plainPage();
  const page = { open: '' }, sent = [], approved = [], side = { key: 'product:other/w01_side.mp4', code: 'w01', stage: 0, role: 'evidence', modified: 7, verdict: 'rework', comment: 'темно', updated_at: 'then', stale: false, remarks: [{ id: 'r', at: 1, until: null, what: 'fix', text: 'тень', done: false }], answers: [], attention: { protected: true, token: 't', reason: 'Оценка сохранена.' } };
  const { moves } = listOver(async (action, payload) => { if (action === 'list_movements') return oneMovement([[attempt('shots/w01.mp4')]]); sent.push(payload); return { entry: { verdict: payload.verdict, comment: payload.comment, updated_at: 'now', remarks: side.remarks }, attention: null }; },
    { ...PLAIN, approved: () => approved.push(1), openKey: () => page.open, show: (m, stage, it) => { page.open = it?.video; } });
  await moves.load();
  await moves.openAside('w01', side);
  const said = () => JSON.stringify(moves.panel()), button = kind => nodesOf(moves.panel()).find(n => new RegExp(`is-${kind}`).test(n.props?.class || '') && n.tag === 'button');
  assert.equal(moves.item().key, side.key);
  assert.match(said(), /Проверочный материал: w01_side\.mp4/);
  assert.match(said(), /Пометки: 1/, 'the remarks to its frames are here too');
  assert.equal(button('rework').props.disabled, true);
  for (const word of ['Пересмотреть', 'Подтвердить пересмотр']) nodesOf(moves.panel()).find(n => n.title === word).run();
  await button('rework').props.on.click();
  assert.deepEqual([sent[0].item_key, sent[0].verdict, sent[0].comment, sent[0].reconsider, sent[0].seen_modified], [side.key, 'rework', 'темно', true, 7], 'the same word again confirms it, it is not taken back');
  assert.equal(button('rework').props.disabled, false, 'nothing guards it any more');
  assert.deepEqual(approved, []);
  assert.equal(moves.item().key, side.key, 'it stays before him');
  await moves.open('w01');
  assert.equal(moves.item().key, 'product:shots/w01.mp4');
});

test('words typed and a verdict pressed right after them are one answer', async () => {
  plainPage();
  const heard = {}, sent = [], kept = [globalThis.addEventListener, globalThis.removeEventListener];
  globalThis.addEventListener = (name, run) => { heard[name] = run; }; globalThis.removeEventListener = name => { delete heard[name]; };
  try {
    const take = attempt('shots/w01.mp4'), { moves } = listOver(async (action, payload) => {
      if (action === 'list_movements') return oneMovement([[take]]);
      sent.push([payload.verdict, payload.comment]);
      return { entry: { verdict: payload.verdict, comment: payload.comment, updated_at: String(sent.length) } };
    }, { ...PLAIN, approved: () => {} });
    await moves.load(); await moves.open('w01');
    const find = test => nodesOf(moves.panel()).find(test), parts = () => { const all = nodesOf(moves.panel()); return { row: all.find(n => n.props?.class === 'bn-verdicts'), field: all.find(n => n.tag === 'textarea'), rework: all.find(n => /is-rework/.test(n.props?.class || '')) }; };
    const onButton = { target: { closest: () => ({}) }, timeStamp: 7 };
    let p = parts();
    p.field.props.on.input({ target: { value: 'быстрее' } });
    p.row.props.on.pointerdown(onButton);
    p.field.props.on.change();   // the field is left because the button is pressed
    assert.deepEqual(sent, [], 'the panel is not drawn anew under his finger');
    heard.pointerup();
    await p.rework.props.on.click();
    await new Promise(r => { setTimeout(r, 450); });
    assert.deepEqual(sent, [['rework', 'быстрее']], 'one answer, with the words');

    p = parts();
    p.field.props.on.input({ target: { value: 'ещё быстрее' } });
    p.row.props.on.pointerdown(onButton);
    p.field.props.on.change();
    heard.pointerup();           // let go beside the button: there is no click
    await new Promise(r => { setTimeout(r, 450); });
    assert.deepEqual(sent.at(-1), ['rework', 'ещё быстрее'], 'the words are kept all the same');
    assert.equal(sent.length, 2);
    assert.ok(find(n => n.tag === 'textarea'));
  } finally { [globalThis.addEventListener, globalThis.removeEventListener] = kept; }
});

test('an answer of an agent he has not read is seen in the list and is read by his word', async () => {
  plainPage();
  const said = { id: 'n1', agent: 'a', at: '2026-12-25T10:00:00', text: 'переснято', left: '', unread: true };
  const old = attempt('shots/w01_v1.mp4', { verdict: 'rework', updated_at: '2026-12-24T10:00:00', answers: [said] }), sent = [];
  const { moves } = listOver(async (action, payload) => { if (action === 'list_movements') return oneMovement([[old, attempt('shots/w01_v2.mp4')]]); sent.push([action, payload.ids]); return { ok: true }; }, PLAIN);
  await moves.load();
  const words = () => JSON.stringify(moves.list()), chip = () => nodesOf(moves.list()).find(n => n.props?.class === 'bn-chip' && n.kids.includes('Ответы'));
  assert.match(words(), /агент ответил/);
  chip().props.on.click();
  nodesOf(moves.list()).find(n => n.props?.class === 'bn-move-name').props.on.click();
  assert.equal(moves.item().key, old.key, 'the attempt he was answered about, not the newest one');
  await nodesOf(moves.panel()).find(n => n.title === 'Прочитано').run();
  assert.deepEqual(sent, [['read_replies', ['n1']]]);
  assert.doesNotMatch(words(), /агент ответил/);
  assert.equal(nodesOf(moves.panel()).find(n => n.title === 'Прочитано'), undefined);
  assert.match(JSON.stringify(moves.panel()), /переснято/, 'the words themselves stay');
});

test('«исправлено» on a remark of an earlier file does not make the new one seen', async () => {
  const take = { key: 'product:a.mp4', video: 'product:a.mp4', model: '', verdict: '', was: 'rework', stale: true, comment: 'плечи гнутся', updated_at: 'then', remarks: [{ id: 'a', at: 1, until: null, text: 'рука', done: false }] };
  const data = { stages: ['Видео'], ways: {}, movements: [{ code: 'w01', title: '', group: '', track: '', names: [], steps: [[take]], now: { stage: 0, need: 'review' } }] };
  const sent = [], { moves } = listOver(async (action, payload) => {
    if (action === 'list_movements') return data;
    sent.push([action, payload]);
    return { entry: action === 'save_remark' ? { verdict: 'rework', comment: take.comment, updated_at: 'then', remarks: [{ ...take.remarks[0], done: true }] } : { verdict: payload.verdict, comment: payload.comment, updated_at: 'now' } };
  }, { el: (tag, props, ...kids) => ({ tag, props, kids }), press: (title, run) => ({ title, run }), section: (title, ...kids) => ({ kids }), nextStep: () => null, range: () => null, repaintRight: () => {}, approved: () => {}, batch: () => null });
  await moves.load(); await moves.open('w01');
  globalThis.document ??= { createElementNS: () => ({ setAttribute() {}, append() {}, appendChild() {} }) };  // icons
  const all = node => (Array.isArray(node) ? node.flatMap(all) : node?.kids ? [node, ...node.kids.flatMap(all)] : []);
  const said = () => JSON.stringify(moves.panel());
  assert.match(said(), /Файл обновился после оценки «[^»]+»/);
  assert.match(said(), /О прежней версии вы сказали: «плечи гнутся»/);
  await all(moves.panel()).find(n => n.props?.type === 'checkbox').props.on.change({ target: { checked: true } });
  assert.deepEqual([moves.item().stale, moves.item().verdict, moves.item().was, moves.item().remarks[0].done], [true, '', 'rework', true]);
  await all(moves.panel()).find(n => /is-like/.test(n.props?.class || '')).props.on.click();
  assert.deepEqual([sent.at(-1)[1].verdict, sent.at(-1)[1].comment], ['like', ''], 'old words are not said of the new file');
  assert.equal(moves.item().stale, false);
});

test('a new attempt shows what of the earlier remarks is put right in it, and the owner may return one', async () => {
  const mark = (id, more = {}) => ({ id, at: 1, until: null, fps: 24, part_title: 'Правая рука', what: 'fix', text: `слово ${id}`, done: false, fixed: null, spot: { eye: [1, 1, 1], look: [0, 0, 0] }, ...more });
  const file = (n, remarks = []) => ({ key: `companion:${n}.glb`, model: `companion:${n}.glb`, video: '', verdict: '', updated_at: '', remarks, answers: [] });
  const fixed = { agent: 'a', item_key: 'companion:2.glb', text: 'локоть переставлен', at: 'now' };
  const first = file(1, [mark('a', { done: true, fixed }), mark('b'), mark('c', { done: true })]), second = file(2), sent = [], gone = [];
  const data = { stages: ['На персонаже'], ways: {}, movements: [{ code: 'w01', title: '', group: '', track: '', names: [], steps: [[first, second]], now: { stage: 0, need: 'review' } }] };
  const { moves } = listOver(async (action, payload) => {
    if (action === 'list_movements') return data;
    sent.push(payload);
    return { entry: { updated_at: '', remarks: first.remarks.map(r => (r.id === payload.remark.id ? { ...r, done: payload.remark.done } : r)) } };
  }, { el: (tag, props, ...kids) => ({ tag, props, kids }), press: (title, run) => ({ title, run }), section: (title, ...kids) => ({ title, kids }), nextStep: () => null, range: () => null, repaintRight: () => {}, batch: () => null,
    goto: t => gone.push(t), lookFrom: spot => gone.push(spot.eye) });
  await moves.load(); await moves.open('w01');
  globalThis.document ??= { createElementNS: () => ({ setAttribute() {}, append() {}, appendChild() {} }) };  // icons
  const all = node => (Array.isArray(node) ? node.flatMap(all) : node?.kids ? [node, ...node.kids.flatMap(all)] : []), said = () => JSON.stringify(moves.panel());
  const past = () => moves.panel().find(b => /^Прошлые пометки/.test(b?.title || ''));
  assert.equal(moves.item(), second);
  assert.equal(past().title, 'Прошлые пометки: исправлено 1 из 2', 'what the owner closed himself is not told again');
  assert.match(JSON.stringify(past()), /Исправлено: локоть переставлен/);
  assert.ok(moves.panel().findIndex(b => b?.title === 'Пометки') < moves.panel().findIndex(b => /^Прошлые/.test(b?.title || '')), 'the button of a new remark stays above');
  all(past()).find(n => n.props?.class === 'bn-remark-name').props.on.click();
  assert.deepEqual(gone, [1, [1, 1, 1]], 'the same moment from the same side');
  await all(past()).find(n => n.props?.type === 'checkbox').props.on.change({ target: { checked: false } });
  assert.deepEqual([sent[0].item_key, sent[0].remark.id, sent[0].remark.done, 'fixed' in sent[0].remark], ['companion:1.glb', 'a', false, false]);
  assert.equal(past().title, 'Прошлые пометки: исправлено 0 из 2');
  assert.match(said(), /Вы вернули\. Агент писал: локоть переставлен/);
  await moves.open('w01', 0, 'companion:1.glb');
  assert.equal(past(), undefined);
  await all(moves.panel()).find(n => n.props?.type === 'button' && n.props.class === 'bn-fixed').props.on.click();
  assert.equal(moves.item(), second, 'the note leads to the attempt it speaks of');
});

test('only what stands in the scene goes onto the character of a movement', async () => {
  const who = { root: 'product', path: 'cook.fbx' }, code = n => `w0${n}`, clip = n => `companion:${code(n)}.glb`;
  const data = { stages: ['Видео', 'Захват', 'На персонаже', 'В игре'], ways: { all: { character: 'product:cook.fbx', kind: 'human', auto: true } },
    movements: [1, 2].map(n => ({ code: code(n), title: '', group: '', track: '', names: [], steps: [[], [{ key: clip(n), model: clip(n), note: '', verdict: 'like' }], [], []], now: { stage: 2, need: 'make' } })) };
  const added = [], none = () => {}, scene = { at: null, opening: 0, sources: { base: {} }, file: { key: 'product:cook.fbx', skinned: true, name: 'cook.fbx' }, baseFile: null };
  const page = { pid: 'one', broken: '', switched: false };
  const make = { env: { pid: () => page.pid, files: () => ({ models: [who] }), jobs: { list: async () => [] }, keepFile: async file => { if (page.switched) { page.pid = 'two'; other.forget(); } return `kept-${file}`; },
      board: async (action, payload) => { if (action === 'add_movement_step') added.push([payload.project_id, payload.code, payload.item_key]); return data; } },
    el: (tag, props, ...kids) => ({ tag, props, kids }), press: (title, run) => ({ title, run }), section: none, toast: none, repaint: none, repaintRight: none, bench: scene,
    moves: { state: { data }, load: async () => {}, open: none, current: () => data.movements[0],
      openAnd: async c => { scene.at = { code: c, stage: 1 }; if (c !== page.broken) scene.baseFile = { key: `companion:${c}.glb` }; } },
    bake: async () => ({ file: scene.baseFile.key.split(':')[1] }) };
  const press = relay => relay.batch().kids.find(n => /Перенести/.test(n?.title)).run();
  const relay = mountRelay(make);
  page.broken = 'w02';  // its file does not open: the clip of the first one is still in the scene
  await press(relay);
  assert.deepEqual(added, [['one', 'w01', 'companion:kept-w01.glb']]);
  assert.equal(relay.state.queue.bad.length, 1);
  // liked before it is in the scene: nothing is carried
  scene.at = { code: 'w02', stage: 1 };
  relay.approved(data.movements[1], 1, data.movements[1].steps[1][0]);
  scene.opening = 5; scene.baseFile = { key: clip(2) };
  relay.approved(data.movements[1], 1, data.movements[1].steps[1][0]);
  await new Promise(done => { setTimeout(done, 5); });
  assert.equal(added.length, 1);
  // the project was changed while the file was on its way: it goes where it was begun, and the rest is not begun
  scene.opening = 0; page.broken = ''; page.switched = true;
  const other = mountRelay(make);
  await press(other);
  assert.deepEqual(added.slice(1), [['one', 'w01', 'companion:kept-w01.glb']]);
});

test('a clip of the same skeleton in metres lies on a figure in centimetres', () => {
  const small = figure(), big = figure();
  small.traverse(o => { if (o.isBone) o.position.multiplyScalar(0.01); });
  const times = [0, 1], tracks = [];
  small.traverse(o => { if (o.isBone) tracks.push(new THREE.VectorKeyframeTrack(`${o.name}.position`, times, [...o.position.toArray(), ...o.position.toArray()])); });
  const p = new Performer(THREE, big), rest = p.bones.map(b => b.position.clone());
  const source = p.source(new THREE.AnimationClip('m', 1, tracks), small);
  near(source.unit, 100, 1e-3);
  assert.equal(source.offAxes, 0);
  p.pose(0.5, newDoc(), { base: source, strips: new Map() }, false);
  p.bones.forEach((b, i) => { if (p.parentOf[i] >= 0) near(b.position.distanceTo(rest[i]), 0, 1e-3); });
  // the figure's own clip is never rescaled
  assert.equal(p.source(new THREE.AnimationClip('m', 1, tracks)).unit, 1);
});

test('a new movement takes the next free code and the name it was asked with', () => {
  assert.equal(freeCode('d', ['d01', 'd07', 'k12', 'd1x', 'dd9']), 'd08');
  assert.equal(freeCode('x', []), 'x01');
  assert.equal(titleFrom('Кот крадётся вперёд. Хвост поднят'), 'Кот крадётся вперёд');
  assert.ok(titleFrom('слово '.repeat(30)).length <= 61);
});

test('a card stands beside the place it is about and never on it', () => {
  const free = { l: 420, r: 937, t: 110, b: 770 }, card = { w: 280, h: 235 };
  const covers = (p, { x, y }) => x < p.r && x + card.w > p.l && y < p.b && y + card.h > p.t;
  for (const at of [[500, 300], [712, 596], [712, 130], [900, 700], [430, 120], [680, 440]]) {
    const place = { l: at[0], r: at[0], t: at[1], b: at[1] }, to = beside(place, card, [free]);
    assert.ok(!covers({ l: at[0] - 3, r: at[0] + 3, t: at[1] - 3, b: at[1] + 3 }, to), `${at} → ${to.x}, ${to.y}`);
    assert.ok(to.x >= free.l && to.x + card.w <= free.r && to.y >= free.t && to.y + card.h <= free.b);
  }
  assert.equal(beside({ l: 500, r: 520, t: 300, b: 320 }, card, [free]).x, 534, 'to the right while there is room');
  const low = { ...free, t: 390 }, to = beside({ l: 701, r: 712, t: 596, b: 596 }, card, [low, { ...free, r: 1090 }]);
  assert.deepEqual(to, { x: 726, y: 535 }, 'a part too small for both gives way to the next one');
});

test('words about running take the engine made for running, other words the plain one', () => {
  const own = [{ id: 'plain', title: 'Модель (движение на своём риге)' }, { id: 'fast', title: 'Модель 3 (бег и прыжки на своём риге)' }];
  for (const said of ['бег по коридору', 'Быстро бежит к двери', 'кот убегает: бегом за угол', 'кот убегает', 'прыжок на стол', 'runs forward']) assert.equal(rigEngineFor(own, said).id, 'fast', said);
  for (const said of ['идёт шагом', 'сидит и умывается', 'набегался и лёг', 'walks slowly']) assert.equal(rigEngineFor(own, said).id, 'plain', said);
  assert.equal(rigEngineFor([own[0]], 'бег').id, 'plain');
});


test('required stages, direct motion and character routes, and blocked game matches server', () => {
  const one = (verdict, modified = 1) => [{ verdict, modified }];
  const steps = [one('like'), one(''), [], one('')], m = { steps, required: [0,1,2,3], put_aside: {} };
  assert.deepEqual(stateOf(steps, {}, m.required), { stage: 1, need: 'review' });
  assert.equal(stageAllowed(m, 3), false);
  assert.deepEqual(stateOf([[], one(''), [], []], {}, [1,2,3]), { stage: 1, need: 'review' });
  assert.deepEqual(stateOf([[], [], one('like'), []], {}, [2,3]), { stage: 3, need: 'make' });
  assert.equal(stageAllowed({ steps: [[], [], one('like'), []], required: [2,3] }, 3), true);
  assert.equal(stageAllowed({ steps, required: [0,2,3] }, 1), false);
  assert.deepEqual(stateOf([one('like', 3), one('like', 2), [], []]), { stage: 1, need: 'redo' });
});

test('a later like settles the calendar for the next step only', () => {
  const liked = [{ verdict:'like', modified:3 }];
  const capture = { verdict:'', was:'like', review_since:'2026-12-20', review_covered_by:2, modified:3 };
  const m = { steps:[liked, [capture], liked, []], required:[0,1,2,3] };
  assert.deepEqual(stateOf(m.steps), { stage:3, need:'make' });
  assert.equal(stageAllowed(m, 3), true);
  assert.equal(stageAllowed(m, 2), false);
  m.steps[2] = [{ verdict:'rework' }];
  assert.equal(stageAllowed(m, 3), false);
  m.steps[2] = liked;
  capture.stale = true;
  assert.equal(stageAllowed(m, 3), false);
});

test('a note stays beside the figure in a narrower card when a heap would lie on it', () => {
  const node = () => ({ style: {}, children: [], hidden: false, textContent: '', set: {}, append(...x) { this.children.push(...x); }, appendChild(x) { this.children.push(x); }, setAttribute(k, v) { this.set[k] = v; }, remove() {},
    get wide() { return Math.min(parseFloat(this.style.maxWidth) || 230, 7 * this.children[0].textContent.length + 20); }, get offsetWidth() { return this.wide; }, get offsetHeight() { return 12 + 16 * Math.ceil(7 * this.children[0].textContent.length / (this.wide - 20)); } });
  const was = globalThis.document;
  globalThis.document = { createElement: node, createElementNS: node };
  try {
    const calls = new Calls(node()), list = [0, 1, 2].map(k => ({ id: `n${k}`, at: [700 + 20 * k, 560 + 20 * k], title: 'the left hind paw slides over the floor', tone: 'bad' }));
    const places = (free, body) => { for (let k = 0; k < 40; k += 1) calls.show(list, free, body); return [...calls.nodes.values()].map(n => ({ l: n.x, r: n.x + n.w, t: n.y, b: n.y + n.h })); };
    const clear = (rows, body) => rows.every(p => p.r <= body.l || p.l >= body.r || p.b <= body.t || p.t >= body.b);
    const free = { l: 436, r: 1034, t: 372, b: 720 }, body = { l: 634, r: 840, t: 440, b: 690 };
    const narrow = places(free, body);
    assert.ok(clear(narrow, body), JSON.stringify(narrow));
    assert.ok(narrow.every(p => p.l >= free.l && p.r <= free.r && p.t >= free.t - 1 && p.b <= free.b + 1), JSON.stringify(narrow));
    assert.ok(narrow.every((p, k) => narrow.slice(k + 1).every(q => p.r <= q.l || p.l >= q.r || p.b <= q.t || p.t >= q.b)), 'notes lie on each other');
    const wide = places({ ...free, l: 200, r: 1300 }, body);  // room again: the card is as wide as it was
    assert.ok(wide.every(p => p.r - p.l === 230) && clear(wide, body), JSON.stringify(wide));
    const tall = { ...free, t: 100 }, above = places(tall, body);  // a place over the head: a heap of wide cards stands there
    assert.ok(above.every(p => p.r - p.l === 230 && p.b <= body.t), JSON.stringify(above));
  } finally { globalThis.document = was; }
});
