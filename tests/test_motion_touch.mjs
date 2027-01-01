// A hand that lies on the body lies on the skin of whoever does the movement, however thick that body is; hands that meet
// meet on any shoulders, and a hand at the head is at the head.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { newDoc } from '../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs';
import { carryClip } from '../src/buildbible/extensions/motion_studio/ui/bench/carry.mjs';
import { feeler, handsOnSkin } from '../src/buildbible/extensions/motion_studio/ui/bench/touch.mjs';

const V = (...a) => new THREE.Vector3(...a), FPS = 24;

/** A figure in a T-pose that looks along +Z; with `wide` it has a skin: a trunk so wide (metres from the middle), a head and hands.
 *  `lining`: the same trunk once more, a little smaller and turned inside out, the way a jacket has it. `across`, `high`: where its
 *  shoulders are, from the middle and over the chest. */
function figure({ wide = 0, lining = false, across = 0.2, high = 0.15 } = {}) {
  const root = new THREE.Group(), bones = [];
  const make = (name, parent, x, y, z) => { const b = new THREE.Bone(); b.name = name; b.position.set(x, y, z); parent.add(b); bones.push(b); return b; };
  const hips = make('Hips', root, 0, 0.98, 0), spine = make('Spine', hips, 0, 0.15, 0), chest = make('Spine1', spine, 0, 0.2, 0);
  const neck = make('Neck', chest, 0, 0.2, 0); make('HeadTop_End', make('Head', neck, 0, 0.08, 0), 0, 0.2, 0);
  for (const [side, s] of [['Left', 1], ['Right', -1]]) {
    const leg = make(`${side}Leg`, make(`${side}UpLeg`, hips, 0.1 * s, 0, 0), 0, -0.45, 0); make(`${side}ToeBase`, make(`${side}Foot`, leg, 0, -0.45, 0), 0, -0.08, 0.15);
    make(`${side}Hand`, make(`${side}ForeArm`, make(`${side}Arm`, chest, across * s, high, 0), 0.3 * s, 0, 0), 0.25 * s, 0, 0);
  }
  root.updateMatrixWorld(true);
  if (!wide) return root;
  const position = [], normal = [], skinIndex = [], skinWeight = [];
  const put = (geometry, name, at, inside = 1) => {
    const p = geometry.attributes.position, n = geometry.attributes.normal, bone = bones.findIndex(b => b.name === name);
    for (let i = 0; i < p.count; i += 1) { position.push(p.getX(i) + at.x, p.getY(i) + at.y, p.getZ(i) + at.z); normal.push(inside * n.getX(i), inside * n.getY(i), inside * n.getZ(i)); skinIndex.push(bone, 0, 0, 0); skinWeight.push(1, 0, 0, 0); }
  };
  put(new THREE.CylinderGeometry(wide, wide, 0.5, 40, 24, true), 'Spine', V(0, 1.2, 0));
  if (lining) put(new THREE.CylinderGeometry(wide - 0.01, wide - 0.01, 0.5, 40, 24, true), 'Spine', V(0, 1.2, 0), -1);
  put(new THREE.SphereGeometry(0.1, 24, 16), 'Head', V(0, 1.73, 0));
  for (const s of [1, -1]) put(new THREE.SphereGeometry(0.03, 12, 8), s > 0 ? 'LeftHand' : 'RightHand', V((across + 0.59) * s, 1.33 + high, 0));
  const geometry = new THREE.BufferGeometry();
  for (const [name, list, size] of [['position', position, 3], ['normal', normal, 3], ['skinWeight', skinWeight, 4]]) geometry.setAttribute(name, new THREE.Float32BufferAttribute(list, size));
  geometry.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(skinIndex, 4));
  const mesh = new THREE.SkinnedMesh(geometry, new THREE.MeshBasicMaterial());
  root.add(mesh); mesh.bind(new THREE.Skeleton(bones)); root.updateMatrixWorld(true);
  return root;
}
const quats = (name, list) => new THREE.QuaternionKeyframeTrack(`${name}.quaternion`, list.map(([t]) => t), list.flatMap(([, x, y, z]) => new THREE.Quaternion().setFromEuler(new THREE.Euler(x, y, z)).toArray()));
/** The left hand comes to the side of the trunk, rests there from the first second to the third and goes away. */
const rests = () => new THREE.AnimationClip('rests', 4, [quats('LeftArm', [[0, 0, 0, 0], [1, 0, 0, -0.9], [3, 0, 0, -0.9], [4, 0, 0, 0]]), quats('LeftForeArm', [[0, 0, 0, 0], [1, 0, 0, -1.55], [3, 0, 0, -1.55], [4, 0, 0, 0]])]);

/** How far the skin of the left hand is from the skin of the trunk by frame, in centimetres, after the movement was carried. */
function carried(options) {
  const from = new Performer(THREE, figure()), to = new Performer(THREE, figure(options)), clip = carryClip(THREE, from, rests(), to, FPS), sources = { base: to.source(clip), strips: new Map() }, doc = newDoc(), feel = feeler(THREE, to);
  const gap = Array.from({ length: 97 }, (_, f) => { to.pose(f / FPS, doc, sources, false); return (feel.gap('L', 'torso', 0.6)?.gap ?? 1) * 100; });
  const hand = Array.from({ length: 97 }, (_, f) => { to.pose(f / FPS, doc, sources, false); return to.bones[to.byName.get('LeftHand')].getWorldPosition(V()); });
  return { gap, hand, clip };
}

test('a head without a name of its own is the bone most of its skin is on', () => {
  // in rigs of one editor the back goes on into the head under one name: «spine.004» is the neck, «spine.006» the head
  const root = figure({ wide: 0.15 }), names = { Hips: 'DEF-spine', Spine: 'DEF-spine.001', Spine1: 'DEF-spine.002', Neck: 'DEF-spine.004', Head: 'DEF-spine.006' };
  root.getObjectByName('HeadTop_End').removeFromParent();
  for (const [was, name] of Object.entries(names)) root.getObjectByName(was).name = name;
  const from = new Performer(THREE, figure()), to = new Performer(THREE, root), clip = new THREE.AnimationClip('turns', 1, [quats('Head', [[0, 0, 0, 0], [1, 0, 0.6, 0]]), quats('LeftArm', [[0, 0, 0, 0], [1, 0, 0, -0.9]])]);
  to.pose(1, newDoc(), { base: to.source(carryClip(THREE, from, clip, to, FPS)), strips: new Map() }, false);
  const looks = V(0, 0, 1).applyQuaternion(to.turnOf(to.byName.get(names.Head)));
  assert.ok(Math.abs(Math.atan2(looks.x, looks.z) - 0.6) < 0.02, `the head turns with the movement: ${Math.atan2(looks.x, looks.z)}`);
});

test('a hand that went into a thicker body lies on it, and is let go softly', () => {
  for (const options of [{ wide: 0.19 }, { wide: 0.19, lining: true }]) {
    const { gap, hand, clip } = carried(options);
    assert.ok(gap.slice(28, 68).every(g => Math.abs(g) < 1), `on the skin while it rests: ${gap.slice(28, 68).map(g => g.toFixed(1))}`);
    assert.ok(clip.userData.moved.L && !clip.userData.moved.R, 'only the hand that lies is moved');
    const steps = hand.slice(1).map((p, i) => p.distanceTo(hand[i])), plain = carried({ wide: 0.05 }).hand, was = plain.slice(1).map((p, i) => p.distanceTo(plain[i]));
    assert.ok(Math.max(...steps) < Math.max(...was) * 1.3, 'no jump where it comes and leaves');
  }
});

test('a hand a little over a thinner body comes down to it, one that is farther stays where the movement has it', () => {
  const near = carried({ wide: 0.125 }), far = carried({ wide: 0.07 });
  assert.ok(near.gap.slice(30, 66).every(g => Math.abs(g) < 0.6), `${near.gap.slice(30, 66).map(g => g.toFixed(1))}`);
  assert.ok(far.gap[48] > 4 && !far.clip.userData.moved.L);
});

test('the gap does not leap from one point of the skin to the next as the hand goes along it', () => {
  const p = new Performer(THREE, figure({ wide: 0.19 })), feel = feeler(THREE, p), limb = p.rig.limbs.armL, hand = p.bones[limb.end], gaps = [];
  for (let k = 0; k <= 40; k += 1) {  // round the trunk and down it, a centimetre inside of it
    const turn = -0.5 + k / 40, at = V(0.21 * Math.cos(turn), 1.3 - 0.15 * k / 40, 0.21 * Math.sin(turn)), skin = V(0.79, 1.48, 0).sub(p.restWorld[limb.end]);
    hand.position.copy(hand.parent.worldToLocal(at.sub(skin.applyQuaternion(p.turnOf(limb.end))))); p.root.updateMatrixWorld(true);
    gaps.push(feel.gap('L', 'torso').gap * 100);
  }
  assert.ok(gaps.every(g => g < -0.3 && g > -1.8), `inside all the way: ${gaps.map(g => g.toFixed(1))}`);
  gaps.slice(1).forEach((g, k) => assert.ok(Math.abs(g - gaps[k]) < 0.3, `${k}: ${gaps[k].toFixed(2)} → ${g.toFixed(2)}`));
});

test('a hand that hangs at a thick body and sways a little is led out of it without a tremble', () => {
  const sway = t => 0.05 * Math.sin(1.7 * t), times = Array.from({ length: 97 }, (_, f) => f / FPS);
  const clip = new THREE.AnimationClip('hangs', 4, [quats('LeftArm', times.map(t => [t, 0.3 * sway(t), 4 * sway(t), -0.9 + 0.5 * sway(t)])), quats('LeftForeArm', times.map(t => [t, 0, 0, -1.55 + sway(t)]))]);
  const from = new Performer(THREE, figure()), to = new Performer(THREE, figure({ wide: 0.19 })), by = carryClip(THREE, from, clip, to, FPS).userData.moved.L;
  const at = f => V(by[3 * f], by[3 * f + 1], by[3 * f + 2]), jerks = times.slice(1, -1).map((_, k) => at(k + 2).add(at(k)).addScaledVector(at(k + 1), -2).length() * FPS * FPS);
  assert.ok(Math.min(...times.map((_, f) => at(f).length())) > 0.02, 'it has to be led out all the time');
  assert.ok(Math.max(...jerks) < 0.4, `metres a second a second: ${Math.max(...jerks)}`);
});

test('a figure without a skin is carried as before', () => {
  assert.equal(handsOnSkin(THREE, new Performer(THREE, figure()), 10), null);
  const from = new Performer(THREE, figure()), to = new Performer(THREE, figure());
  assert.ok(carryClip(THREE, from, rests(), to, FPS).tracks.length > 5);
});

const still = (left, right) => new THREE.AnimationClip('still', 1, Object.entries({ LeftArm: left[0], LeftForeArm: left[1], RightArm: right[0], RightForeArm: right[1] }).map(([name, turn]) => quats(name, [[0, ...turn], [1, ...turn]])));
const handOf = (p, side) => p.bones[p.byName.get(`${side}Hand`)].getWorldPosition(V()), DOWN = [[0, 0, -1.3], [0, 0, 0]], UP = [[0, 0, 1.3], [0, 0, 0]];
/** The hands of the movement and of the character it was carried to, in the middle of the clip. */
function handsAfter(clip, options, filmed) {
  const from = new Performer(THREE, figure()), to = new Performer(THREE, figure(options));
  from.root.userData.filmed = filmed;
  const done = carryClip(THREE, from, clip, to, FPS), pose = (p, c) => { p.pose(0.5, newDoc(), { base: p.source(c), strips: new Map() }, false); return ['Left', 'Right'].map(s => handOf(p, s)); };
  return { was: pose(from, clip), now: pose(to, done), to, done };
}

test('hands that meet in the movement meet on broad shoulders and on narrow ones, hands far apart keep to their shoulders', () => {
  const meet = still([[0, -1.3, 0], [0, -1.2, 0]], [[0, 1.3, 0], [0, 1.2, 0]]);
  for (const across of [0.14, 0.27]) {
    const { was, now, done } = handsAfter(meet, { across }), as = was[0].clone().sub(was[1]), is = now[0].clone().sub(now[1]);
    assert.ok(as.length() < 0.25, `they do meet: ${as.length()}`);
    assert.ok(as.distanceTo(is) < 0.01, `${is.toArray()} is not ${as.toArray()}`);
    assert.ok(now[0].clone().add(now[1]).distanceTo(was[0].clone().add(was[1])) < 0.02, 'and before the same place of the chest');
    assert.ok(done.userData.moved.L && done.userData.moved.R, 'the comparison with the video is told of it');
  }
  const { was, now, done } = handsAfter(still(DOWN, UP), { across: 0.27 });
  assert.ok(Math.abs(now[0].x - was[0].x - 0.07) < 0.01 && !done.userData.moved.L);
});

test('a hand the video shows at the head is at the head of one whose shoulders are lower, and only while it is there', () => {
  const clip = still([[0, 0, 0.9], [0, 0, 2.2]], UP), from = [0.02, 0.1, 0.05], n = 25;
  const film = w => ({ at_head: { L: { from: Array.from({ length: n }, () => from).flat(), w: new Array(n).fill(w) } } });
  const low = { wide: 0.1, high: 0.05 }, head = V(0, 1.73, 0), at = handsAfter(clip, low, film(1)).now[0], plain = handsAfter(clip, low, film(0)).now[0], none = handsAfter(clip, low).now[0];
  assert.ok(at.distanceTo(head.clone().add(V(...from))) < 0.02, `${at.toArray()}`);
  assert.ok(plain.distanceTo(none) < 1e-6 && plain.distanceTo(at) > 0.05, 'without it the hand hangs from its shoulder');
});
