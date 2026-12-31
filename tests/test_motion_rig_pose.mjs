import assert from 'node:assert/strict';
import test from 'node:test';
import * as T from '../src/buildbible/web/vendor/three/three.module.js';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { createRigPose } from '../src/buildbible/extensions/motion_studio/ui/bench/rig-pose.mjs';

const v = a => new T.Vector3().fromArray(a);
const q = a => new T.Quaternion().fromArray(a);
const close = (a, b, d = 1e-5) => assert.ok(a.distanceTo(b) < d, `${a.toArray()} is not near ${b.toArray()}`);

function fixture({ reversed = false, tail = false, coat = false, change = 0, rotatedArmRest = false } = {}) {
  const root = new T.Group(), bones = [];
  const limb = (name, p, parent = root) => {
    const b = new T.Bone();
    b.name = name;
    b.position.fromArray(p);
    parent.add(b);
    bones.push(b);
    return b;
  };
  const hips = limb('Hips', [0, 1, 0]);
  const spine = limb('Spine', [0, .35, 0], hips);
  const neck = limb('Neck', [0, .2, 0], spine);
  const head = limb('Head', [0, .1, 0], neck);
  const handBones = {};
  for (const [side, sign] of [['Left', 1], ['Right', -1]]) {
    const thigh = limb(`${side}UpLeg`, [.15 * sign, 0, 0], hips);
    const calf = limb(`${side}Leg`, [0, -.45, .05], thigh);
    const foot = limb(`${side}Foot`, [0, -.45, -.05], calf);
    limb(`${side}ToeBase`, [0, -.05, .15], foot);
    const arm = limb(`${side}Arm`, [.22 * sign, .12, 0], spine);
    if (rotatedArmRest) arm.rotateZ(.3);
    const forearm = limb(`${side}ForeArm`, [.24 * sign, -.04, -.04], arm);
    const hand = limb(`${side}Hand`, [.22 * sign + change, -.02, .04], forearm);
    handBones[side] = hand;
    for (const [digit, shift] of [['Thumb', -.04], ['Index', -.02], ['Middle', 0], ['Pinky', .02]]) {
      const joint = limb(`${side}Hand${digit}1`, [.05 * sign, 0, shift], hand);
      const next = limb(`${side}Hand${digit}2`, [.025 * sign, 0, 0], joint);
      limb(`${side}Hand${digit}3`, [.02 * sign, 0, 0], next);
    }
  }
  if (coat) {
    limb('CoatTail_L_01', [.1, -.2, 0], hips);
    limb('PonyTail_01', [0, -.1, -.1], head);
  }
  if (tail) limb('Tail_02', [0, 0, -.2], limb('Tail_01', [0, -.1, -.02], hips));

  const body = new T.BufferGeometry();
  body.setAttribute('position', new T.Float32BufferAttribute([.7, 1.4, 0, 0, 1.65, .1, .02, 1.65, .1], 3));
  body.setAttribute('skinIndex', new T.Uint16BufferAttribute([bones.indexOf(handBones.Left), 0, 0, 0, bones.indexOf(head), 0, 0, 0,
    bones.indexOf(head), 0, 0, 0], 4));
  body.setAttribute('skinWeight', new T.Float32BufferAttribute([1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0], 4));
  const shape = (name, step) => Object.assign(new T.Float32BufferAttribute([0, 0, 0, 0, step, .002, 0, step, .002], 3), { name });
  body.morphTargetsRelative = true;
  body.morphAttributes.position = [shape('jawOpen', -.04), shape('eyeBlinkLeft', -.02), shape('Blink_L_50', -.01), shape('browOuterUpLeft', .02)];
  const mesh = new T.SkinnedMesh(body, new T.MeshBasicMaterial());
  root.add(mesh);
  root.updateMatrixWorld(true);
  mesh.bind(new T.Skeleton(bones));
  if (reversed) root.rotateY(Math.PI);
  const perf = new Performer(T, root), pose = createRigPose(T, perf);
  return { perf, pose, mesh, handle: id => pose.handles().find(h => h.id === id),
    vertex: index => mesh.getVertexPosition(index, new T.Vector3()).applyMatrix4(mesh.matrixWorld) };
}

test('coat and hair controls do not turn a biped into a tailed character', () => {
  const { perf, pose } = fixture({ coat: true });
  assert.equal(pose.profile.kind, 'biped');
  const part = name => perf.rig.partOf[perf.bones.findIndex(b => b.name === name)];
  assert.equal(part('CoatTail_L_01'), 'cloth');
  assert.equal(part('PonyTail_01'), 'hair');
  assert.equal(fixture({ coat: true, tail: true }).pose.profile.kind, 'tailed-biped');
});

test('skin follows IK, keeps segment lengths and flags impossible targets', () => {
  const { perf, pose, handle, vertex } = fixture();
  const h = handle('armL'), was = vertex(0);
  const goal = v(h.position).add(new T.Vector3(-.12, .1, .05));
  const result = pose.move('armL', goal.toArray());
  assert.ok(result.residual.reached);
  close(v(handle('armL').actualPosition), goal);
  assert.ok(was.distanceTo(vertex(0)) > .1);
  assert.equal(pose.move('armL', [60, 200, 50]).residual.reached, false);
  assert.ok(handle('armL').residual.position > 100);
  for (const [j, b] of h.indices.slice(1).entries()) {
    const from = perf.bones[h.indices[j]].getWorldPosition(new T.Vector3());
    assert.ok(Math.abs(from.distanceTo(perf.bones[b].getWorldPosition(new T.Vector3())) - h.limits.lengths[j]) < 1e-6);
  }
});

test('pins hold both feet across a pelvis drag and independent orientation lock', () => {
  const { pose, handle } = fixture();
  const rest = handle('hips').position;
  const feet = ['legL', 'legR'].map(handle);
  assert.equal(pose.preset('support').ok, true);
  pose.begin();
  for (const step of [.1, .25, .3]) assert.ok(pose.move('hips', [rest[0], rest[1] - step, rest[2]]).ok);
  pose.end();
  for (const old of feet) {
    const foot = handle(old.id);
    close(v(foot.actualPosition), v(old.position));
    assert.ok(q(foot.actualRotation).angleTo(q(old.rotation)) < 1e-5);
    assert.equal(pose.move(old.id, [0, 1, 0]).ok, false);
  }
  assert.ok(pose.undo().ok);
  close(v(handle('hips').position), v(rest));
  assert.ok(pose.redo().ok);
  assert.ok(pose.pin('legL', { position: false }).ok);
  assert.ok(pose.move('legL', v(feet[0].position).add(new T.Vector3(0, .15, .12)).toArray()).ok);
  assert.ok(q(handle('legL').actualRotation).angleTo(q(feet[0].rotation)) < 1e-5);
  assert.equal(pose.rotate('legL', [0, 1, 0, 0]).ok, false);
});

test('local FK edits use the rest axes, keep pins, and save one undo step per gesture', () => {
  const { perf, pose, handle } = fixture({ reversed: true, rotatedArmRest: true });
  const id = 'fk:LeftArm', bone = handle(id).bone, axis = new T.Vector3(1, 0, 0);
  const rotation = value => new T.Quaternion().setFromAxisAngle(axis, value);
  assert.ok(q(pose.localRotation(id)).angleTo(rotation(0)) < 1e-6);
  assert.ok(pose.pin('armL', { orientation: true }).ok);
  assert.equal(pose.rotateLocal(id, rotation(.2).toArray()).ok, false);
  assert.ok(handle('armL').pin.orientation);
  assert.ok(pose.pin('armL', { orientation: false }).ok);
  const before = pose.snapshot();
  pose.begin();
  assert.ok(pose.rotateLocal(id, rotation(.2).toArray()).ok);
  assert.ok(pose.rotateLocal(id, rotation(.7).toArray()).ok);
  pose.end();
  assert.equal(pose.snapshot().targets.armL, undefined);
  assert.ok(q(pose.localRotation(id)).angleTo(rotation(.7)) < 1e-6);
  const expected = perf.bones[bone].parent.getWorldQuaternion(new T.Quaternion())
    .multiply(perf.rest[bone].q).multiply(rotation(.7));
  assert.ok(q(handle(id).actualRotation).angleTo(expected) < 1e-6);
  assert.ok(pose.undo().ok);
  assert.deepEqual(pose.snapshot(), before);
  assert.ok(pose.redo().ok);
  assert.ok(q(pose.localRotation(id)).angleTo(rotation(.7)) < 1e-6);
});

test('face points derive from evaluated skin, and restore carries morphs and FK', () => {
  const { pose, handle, vertex } = fixture({ tail: true });
  assert.equal(pose.profile.kind, 'tailed-biped');
  assert.ok(handle('eyeBlinkLeft'));
  assert.ok(handle('browOuterUpLeft'));
  assert.equal(handle('Blink_L_50'), undefined);
  const jaw = handle('jawOpen'), rest = vertex(1);
  pose.begin();
  for (const weight of [.25, .6]) assert.ok(pose.move(jaw.id, v(jaw.position).addScaledVector(v(jaw.direction), weight).toArray()).ok);
  pose.end();
  assert.ok(Math.abs(handle(jaw.id).value - .6) < 1e-6);
  assert.ok(rest.distanceTo(vertex(1)) > .02);
  const tail = handle('fk:Tail_01');
  assert.ok(pose.rotate(tail.id, q(tail.rotation).premultiply(new T.Quaternion().setFromAxisAngle(new T.Vector3(0, 1, 0), .4)).toArray()).ok);
  const snap = pose.snapshot(), output = vertex(1), turned = handle(tail.id).actualRotation;
  assert.ok(pose.reset().ok);
  close(vertex(1), rest);
  assert.ok(pose.restore(snap).ok);
  close(vertex(1), output);
  assert.ok(q(handle(tail.id).actualRotation).angleTo(q(turned)) < 1e-5);
  assert.equal(fixture({ tail: true, change: .01 }).pose.restore(snap).ok, false);
});

test('stance presets follow the imported front axis and round-trip with the grip', () => {
  const { perf, pose, handle } = fixture({ reversed: true });
  const before = handle('legL').position;
  assert.ok(pose.preset('stepL').ok);
  assert.ok(v(handle('legL').actualPosition).sub(v(before)).dot(perf.front) > .1);
  assert.ok(handle('legR').pin.position);
  assert.equal(pose.preset('long-split').ok, false);
  pose.reset();
  assert.ok(pose.preset('long-split').ok);
  const feet = ['legL', 'legR'].map(handle);
  assert.ok(v(feet[0].actualPosition).sub(v(feet[1].actualPosition)).dot(perf.front) > .8);
  assert.ok(pose.preset('gripL').ok);
  const digit = perf.byName.get('LeftHandIndex2'), curled = perf.bones[digit].quaternion.clone();
  assert.ok(curled.angleTo(perf.rest[digit].q) > .3);
  const snap = pose.snapshot();
  pose.reset();
  assert.ok(pose.restore(snap).ok);
  for (const foot of feet) close(v(handle(foot.id).actualPosition), v(foot.actualPosition));
  assert.ok(curled.angleTo(perf.bones[digit].quaternion) < 1e-5);
});

test('a finger can be adjusted over an existing grip without releasing a pinned wrist', () => {
  const { pose, handle } = fixture({});
  assert.ok(pose.preset('gripL').ok);
  assert.ok(pose.pin('armL', { position: true, orientation: true }).ok);
  const wrist = handle('armL'), digit = handle('fk:LeftHandIndex2');
  const target = q(digit.actualRotation).premultiply(new T.Quaternion().setFromAxisAngle(new T.Vector3(1, 0, 0), .25));
  assert.ok(pose.rotate(digit.id, target.toArray()).ok);
  const snapshot = pose.snapshot();
  pose.reset();
  assert.ok(pose.restore(snapshot).ok);
  assert.ok(handle('armL').pin.position && handle('armL').pin.orientation);
  close(v(handle('armL').actualPosition), v(wrist.actualPosition));
  assert.ok(target.angleTo(q(handle(digit.id).actualRotation)) < 1e-5);
  assert.ok(pose.preset('gripL').ok);
  assert.ok(q(digit.actualRotation).angleTo(q(handle(digit.id).actualRotation)) < 1e-5);
});

test('a scene without supported joints opens without fabricated controls', () => {
  const root = new T.Group();
  root.add(new T.Mesh(new T.BoxGeometry(), new T.MeshBasicMaterial()));
  const pose = createRigPose(T, new Performer(T, root));
  assert.equal(pose.profile.kind, 'other');
  assert.deepEqual(pose.handles(), []);
  assert.equal(pose.move('legL', [0, 0, 0]).ok, false);
  assert.equal(pose.restore(pose.snapshot()).ok, true);
});

test('ARP names alone never enable native helper influences', () => {
  const root = new T.Group();
  const bone = (name, p, parent = root) => {
    const b = new T.Bone();
    b.name = name;
    b.position.fromArray(p);
    parent.add(b);
    return b;
  };
  const hips = bone('c_root_master.x', [0, 1, 0]);
  bone('c_neck.x', [0, .35, 0], hips);
  bone('c_head.x', [0, .15, 0], bone('head_scale_fix.x', [0, 1.35, 0]));
  for (const [s, x] of [['l', 1], ['r', -1]]) {
    const shoulder = bone(`c_shoulder.${s}`, [.2 * x, .2, 0], hips);
    const arm = bone(`arm.${s}`, [.08 * x, 0, 0], shoulder);
    const forearm = bone(`forearm.${s}`, [.2 * x, -.03, 0], arm);
    bone(`hand.${s}`, [.2 * x, 0, .03], forearm);
    bone(`c_hand_ik.${s}`, [.68 * x, 1.17, .03]);
    bone(`c_arms_pole.${s}`, [.48 * x, 1.17, -.3]);
    const thigh = bone(`c_thigh_fk.${s}`, [.1 * x, 0, 0], hips);
    const shin = bone(`c_leg_fk.${s}`, [0, -.45, .05], thigh);
    bone(`foot.${s}`, [0, -.45, -.05], shin);
    bone(`c_foot_ik.${s}`, [.1 * x, .1, 0]);
    bone(`c_leg_pole.${s}`, [.1 * x, .55, .4]);
  }
  const helper = bone('cc_mch_hlp_elbow_in.l', [.48, 1.17, 0]);
  const twist = bone('cc_twist_upperarm_02.l', [.38, 1.2, 0]);
  const pose = createRigPose(T, new Performer(T, root), { assetSha256: '0'.repeat(64) });
  assert.equal(pose.profile.kind, 'auto-rig-pro');
  assert.equal(pose.profile.calibration, null);
  assert.equal(pose.profile.calibrationSource, null);
  assert.ok(pose.profile.bodyUnavailable.some(s => s.includes('вспомогательных костей')));
  const h = helper.position.clone(), w = twist.quaternion.clone();
  assert.ok(pose.move('armL', [.56, 1.26, .12]).residual.reached);
  close(helper.position, h);
  assert.ok(twist.quaternion.angleTo(w) < 1e-8);
  assert.equal(pose.restore({ ...pose.snapshot(), calibration: 'exported-arp-constraint-map-1' }).ok, false);
});
