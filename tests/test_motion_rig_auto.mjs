import assert from 'node:assert/strict';
import test from 'node:test';
import * as T from '../src/buildbible/web/vendor/three/three.module.js';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { createRigPose } from '../src/buildbible/extensions/motion_studio/ui/bench/rig-pose.mjs';
import { autoCheckRig, vertexSamples } from '../src/buildbible/extensions/motion_studio/ui/bench/rig-auto-check.mjs';

function fixture() {
  const root = new T.Group(), bones = [];
  const bone = (name, position, parent = root) => {
    const value = new T.Bone(); value.name = name; value.position.fromArray(position); parent.add(value); bones.push(value); return value;
  };
  const hips = bone('Hips', [0, 1, 0]);
  const spine = bone('Spine', [0, .35, 0], hips);
  const neck = bone('Neck', [0, .2, 0], spine);
  const head = bone('Head', [0, .1, 0], neck);
  const ends = [];
  for (const [side, sign] of [['Left', 1], ['Right', -1]]) {
    const thigh = bone(`${side}UpLeg`, [.15 * sign, 0, 0], hips);
    const calf = bone(`${side}Leg`, [0, -.45, .05], thigh);
    ends.push(bone(`${side}Foot`, [0, -.45, -.05], calf));
    bone(`${side}ToeBase`, [0, -.05, .15], ends.at(-1));
    const upperArm = bone(`${side}Arm`, [.22 * sign, .12, 0], spine);
    const forearm = bone(`${side}ForeArm`, [.24 * sign, -.04, -.04], upperArm);
    bone(`${side}Hand`, [.22 * sign, -.02, .04], forearm);
  }
  const geometry = new T.BufferGeometry();
  geometry.setAttribute('position', new T.Float32BufferAttribute([.7, 1.4, 0, 0, 1.65, .1, .02, 1.65, .1], 3));
  geometry.setAttribute('skinIndex', new T.Uint16BufferAttribute([bones.indexOf(ends[0]), 0, 0, 0, bones.indexOf(head), 0, 0, 0, bones.indexOf(head), 0, 0, 0], 4));
  geometry.setAttribute('skinWeight', new T.Float32BufferAttribute([1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0], 4));
  geometry.morphTargetsRelative = true;
  geometry.morphAttributes.position = [Object.assign(new T.Float32BufferAttribute([0, 0, 0, 0, -.04, .002, 0, -.04, .002], 3), { name: 'jawOpen' })];
  const mesh = new T.SkinnedMesh(geometry, new T.MeshBasicMaterial());
  root.add(mesh); root.updateMatrixWorld(true); mesh.bind(new T.Skeleton(bones));
  const perf = new Performer(T, root), pose = createRigPose(T, perf);
  return { perf, pose, mesh };
}

const evaluated = mesh => Array.from({ length: mesh.geometry.attributes.position.count }, (_, i) =>
  mesh.getVertexPosition(i, new T.Vector3()).applyMatrix4(mesh.matrixWorld).toArray());

test('bounded automatic check restores pose, mesh, morphs and undo history', () => {
  const { perf, pose, mesh } = fixture();
  const beforePose = pose.snapshot(), beforeUndo = pose.canUndo, beforeRedo = pose.canRedo;
  const beforeBones = perf.bones.map(b => [b.position.toArray(), b.quaternion.toArray(), b.scale.toArray()]);
  const beforeMorphs = mesh.morphTargetInfluences.slice(), beforeVertices = evaluated(mesh);

  const result = autoCheckRig(pose, perf);

  assert.equal(result.status, 'checked');
  assert.equal(result.restored, true);
  assert.ok(result.sampledVertices <= 24);
  assert.ok(result.checks.some(c => c.id === 'support'));
  assert.ok(result.checks.some(c => c.id === 'squat'));
  assert.ok(result.checks.some(c => c.id === 'jawOpen'));
  assert.deepEqual(pose.snapshot(), beforePose);
  assert.equal(pose.canUndo, beforeUndo);
  assert.equal(pose.canRedo, beforeRedo);
  assert.deepEqual(perf.bones.map(b => [b.position.toArray(), b.quaternion.toArray(), b.scale.toArray()]), beforeBones);
  assert.deepEqual(mesh.morphTargetInfluences, beforeMorphs);
  assert.deepEqual(evaluated(mesh), beforeVertices);
});

test('unsupported profile reports unavailable probes without inventing chains', () => {
  const root = new T.Group();
  root.add(new T.Mesh(new T.BoxGeometry(), new T.MeshBasicMaterial()));
  const perf = new Performer(T, root), pose = createRigPose(T, perf), before = pose.snapshot();
  const result = autoCheckRig(pose, perf);
  assert.equal(result.status, 'unavailable');
  assert.equal(result.restored, true);
  assert.match(result.lines.join(' '), /позы/);
  assert.match(result.lines.join(' '), /морф-каналов/);
  assert.deepEqual(pose.snapshot(), before);
});

test('small accessories do not crowd out the body, even if they come first', () => {
  const part = count => ({ isSkinnedMesh: true, geometry: { attributes: { position: { count } } } });
  const body = part(10000), extras = Array.from({ length: 8 }, () => part(50));
  const sample = meshes => vertexSamples({ root: { traverse: visit => meshes.forEach(visit) } });
  const picks = sample([...extras, body]);
  assert.equal(picks.length, 24);
  assert.equal(new Set(picks.map(p => p.mesh)).size, 9);
  assert.equal(new Set(picks.filter(p => p.mesh === body).map(p => p.index)).size, 16);
  assert.equal(sample([part(1), part(2)]).length, 3);
  assert.ok(sample([...Array.from({ length: 28 }, () => part(1)), body]).some(p => p.mesh === body));
});

test('available controls without a sampled surface cannot prove deformation', () => {
  const { perf, pose, mesh } = fixture();
  mesh.removeFromParent();
  const result = autoCheckRig(pose, perf);
  assert.equal(result.sampledVertices, 0);
  assert.equal(result.status, 'warning');
  assert.match(result.lines.join(' '), /нет доступных точек/);
});

test('invalid sampled skin weights produce a warning', () => {
  const { perf, pose, mesh } = fixture();
  mesh.geometry.attributes.skinWeight.setX(0, .4);
  const result = autoCheckRig(pose, perf);
  assert.equal(result.status, 'warning');
  assert.match(result.lines.join(' '), /Проблемы весов/);
  assert.equal(result.restored, true);
});
