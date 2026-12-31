import assert from 'node:assert/strict';
import test from 'node:test';

import { T, figure } from './motion_man.mjs';
import { createRigDiagnostics } from '../src/buildbible/extensions/motion_studio/ui/bench/rig-diagnostics.mjs';

function rig() {
  const root = new T.Group();
  const bone = new T.Bone(), tip = new T.Bone();
  root.add(bone);
  bone.add(tip);
  tip.position.set(1, 0, 0);
  root.updateMatrixWorld(true);
  const bones = [bone, tip];
  return {
    root, bones,
    parentOf: [-1, 0], rig: { limbs: {}, partOf: ['base', 'tip'] },
    rest: bones.map(b => ({ q: b.quaternion.clone() })),
    restTurn: bones.map(b => b.getWorldQuaternion(new T.Quaternion())),
    restWorld: bones.map(b => b.getWorldPosition(new T.Vector3())),
  };
}

function triangle(points) {
  return new T.BufferGeometry().setAttribute('position', new T.Float32BufferAttribute(points, 3));
}

function addSkin(perf, geometry, deform = null) {
  const n = geometry.attributes.position.count;
  const weights = new Float32Array(n * 4);
  for (let i = 0; i < n; i++) weights[i * 4] = 1;
  geometry.setAttribute('skinIndex', new T.Uint16BufferAttribute(new Uint16Array(n * 4), 4));
  geometry.setAttribute('skinWeight', new T.Float32BufferAttribute(weights, 4));
  if (deform) {
    geometry.morphAttributes.position = [new T.Float32BufferAttribute(deform, 3)];
    geometry.morphTargetsRelative = true;
  }
  const mesh = new T.SkinnedMesh(geometry);
  perf.root.add(mesh);
  perf.root.updateMatrixWorld(true);
  mesh.bind(new T.Skeleton(perf.bones));
  return mesh;
}

const report = diagnostics => diagnostics.measure(0).join('\n');

test('samples current skin and morphs in model coordinates, with initial morph values at rest', () => {
  const perf = rig();
  const mesh = addSkin(perf, triangle([0, 0, 0, 1, 0, 0, 0, 1, 0]), [0, 0, 1, 0, 0, 1, 0, 0, 1]);
  mesh.morphTargetInfluences[0] = 0.25;
  const diagnostics = createRigDiagnostics(T, perf);
  assert.match(report(diagnostics), /среднее 0, максимум 0 ед/);
  perf.root.position.set(3, 5, 2);
  perf.root.scale.setScalar(2);
  assert.match(report(diagnostics), /среднее 0, максимум 0 ед/);
  mesh.morphTargetInfluences[0] = 0.75;
  perf.bones[0].position.z = 1;
  assert.match(report(diagnostics), /среднее 1,5, максимум 1,5 ед/);
  assert.match(report(diagnostics), /Площадь области · 100%/);
  assert.equal(mesh.morphTargetInfluences[0], 0.75);
  assert.equal(perf.bones[0].position.z, 1);
  diagnostics.dispose();
  assert.deepEqual(diagnostics.measure(0), []);
});

test('reports twist about the rest bone and estimates local volume from the deformed skin', () => {
  const perf = rig();
  addSkin(perf, new T.BoxGeometry());
  const diagnostics = createRigDiagnostics(T, perf);
  perf.bones[0].quaternion.setFromAxisAngle(new T.Vector3(1, 0, 0), Math.PI / 3);
  assert.match(report(diagnostics), /Твист вокруг оси покоя · 60°/);
  assert.match(report(diagnostics), /Локальный объём.+100%/);
  perf.bones[0].scale.setScalar(2);
  assert.match(report(diagnostics), /Локальный объём.+800%/);
  assert.match(report(diagnostics), /Площадь области · 400%/);
});

test('distinguishes a new crossing from a point or edge contact and from a relaxed crossing', () => {
  const perf = rig();
  const flat = [-1, -1, 0, 1, -1, 0, 0, 1, 0];
  const upright = [0, -0.5, 0, 0, 0.5, 0, 0, 0, 1];
  addSkin(perf, triangle(flat));
  const other = new T.Mesh(triangle(upright));
  perf.root.add(other);
  const diagnostics = createRigDiagnostics(T, perf);
  assert.match(report(diagnostics), /0 новых пар, 0 уже в покое/);
  other.position.z = -0.5;
  assert.match(report(diagnostics), /1 новых пар, 0 уже в покое/);
  const already = createRigDiagnostics(T, perf);
  assert.match(report(already), /0 новых пар, 1 уже в покое/);
  other.position.z = -2;
  assert.match(report(diagnostics), /0 новых пар, 0 уже в покое/);
});

test('reports malformed weight data without evaluating a missing joint or inventing a surface result', () => {
  const perf = rig();
  const mesh = addSkin(perf, triangle([0, 0, 0, 1, 0, 0, 0, 1, 0]));
  const attr = mesh.geometry.attributes;
  attr.skinWeight.setX(0, 0);
  attr.skinWeight.setX(1, 0.5);
  attr.skinIndex.setX(2, 20);
  const diagnostics = createRigDiagnostics(T, perf);
  assert.match(report(diagnostics), /без веса 1 · с ошибкой 1 · сумма отличается от 1 1/);
  assert.doesNotMatch(report(diagnostics), /Пересечения ·/);
  assert.match(diagnostics.measure(1).join('\n'), /нет вершин, где эта кость ведёт деформацию/);
});

test('reads changing vertices through the shared GLB loader and the stand’s Performer', async () => {
  const perf = await figure();
  const { lower } = perf.rig.limbs.armL;
  const diagnostics = createRigDiagnostics(T, perf);
  const lines = () => diagnostics.measure(lower).join('\n');
  assert.match(lines(), /среднее 0, максимум 0 ед/);
  perf.bones[lower].quaternion.multiply(new T.Quaternion().setFromAxisAngle(new T.Vector3(1, 0, 0), 0.6));
  const moved = lines();
  assert.match(moved, /Покрытие поверхности/);
  assert.match(moved, /Пересечения ·/);
  assert.doesNotMatch(moved, /среднее 0, максимум 0 ед/);
  perf.bones[lower].quaternion.copy(perf.rest[lower].q);
  assert.match(lines(), /среднее 0, максимум 0 ед/);
});
