// The rig a figure follows: what its file tells is taken before what the model shows at rest, and a file of another rig is not taken.
import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { T, figure } from './motion_man.mjs';
import { endOf, hingeOf } from '../src/buildbible/extensions/motion_studio/ui/bench/anatomy.mjs';
import { writeGlb } from '../src/buildbible/extensions/motion_studio/ui/bench/glb.mjs';
import { saidReference } from '../src/buildbible/extensions/motion_studio/ui/bench/reference.mjs';
import { read } from '../src/buildbible/extensions/motion_studio/bench_node.mjs';

const DEG = 180 / Math.PI, perf = await figure(), { armL, armR, legL } = perf.rig.limbs;
const long = (a, b) => perf.restWorld[a].distanceTo(perf.restWorld[b]), between = (a, b) => a.angleTo(b) * DEG;
const LENGTHS = { leftUpperArm: long(armL.upper, armL.lower), leftLowerArm: long(armL.lower, armL.end), leftUpperLeg: long(legL.upper, legL.lower), leftLowerLeg: long(legL.lower, legL.end) };
const file = more => ({ reference: { format: 'rig-reference/1', title: 'Мастерская', lengths: LENGTHS, ...more } });
/** The axis of the elbow of a body whose elbow was put `off` degrees aside of a straight arm, to where `way` shows. */
function elbowPut(off, way) {
  const { upper, lower, end } = armL, kept = [perf.restWorld[lower].clone(), perf.restWorld[end].clone()], a = perf.restWorld[upper];
  const along = new T.Vector3(1, 0, 0).multiplyScalar(Math.sign(kept[1].x - a.x)), arm = along.clone().multiplyScalar(long(upper, lower)), fore = long(lower, end);
  perf.restWorld[lower] = a.clone().add(arm);
  perf.restWorld[end] = perf.restWorld[lower].clone().add(along.multiplyScalar(Math.cos(off / DEG)).addScaledVector(way.clone().normalize(), Math.sin(off / DEG)).multiplyScalar(fore));
  perf.setJoints(null);
  const axis = hingeOf(T, perf, armL);
  [perf.restWorld[lower], perf.restWorld[end]] = kept;
  perf.setJoints(null);
  return axis;
}

test('a slight bend of an arm at rest does not turn its elbow: it is where the joint was put by hand', () => {
  const ahead = perf.front.clone(), down = new T.Vector3(0, -1, 0), straight = elbowPut(0, ahead);
  for (const off of [4, 9]) assert.ok(between(straight, elbowPut(off, ahead.clone().add(down))) < 1, `${off}° aside`);
  // well bent, it shows itself: forward and down alike
  assert.ok(Math.abs(between(straight, elbowPut(35, ahead.clone().add(down))) - 45) < 2);
  const some = between(straight, elbowPut(18, ahead.clone().add(down)));
  assert.ok(some > 5 && some < 40, 'between them it turns little by little');
});

test('the axis of a joint and the zero of a hand are those of the file, told in the axes of Blender', () => {
  perf.setJoints(file({ hinges: { leftLowerArm: [0, 0, 2] }, zero: { leftHand: [0, -30, 0], leftFoot: [10, 0, 0] } }));
  assert.ok(between(hingeOf(T, perf, armL), new T.Vector3(0, 1, 0)) < 0.1, 'up in Blender is up in the scene');
  assert.ok(between(hingeOf(T, perf, armR), new T.Vector3(0, 1, 0)) > 5, 'what is not told is read off the body');
  const turn = (limb, axis, degrees) => { const b = perf.bones[limb.end], rest = b.quaternion.clone(), above = b.parent.getWorldQuaternion(new T.Quaternion()); b.quaternion.copy(above.invert().multiply(new T.Quaternion().setFromAxisAngle(axis, degrees / DEG)).multiply(perf.restTurn[limb.end])); const told = endOf(T, perf, limb); b.quaternion.copy(rest); return told; };
  for (const [limb, axis, zero] of [[armL, new T.Vector3(0, 0, 1), 30], [legL, new T.Vector3(1, 0, 0), 10]]) {
    assert.ok(Math.abs(turn(limb, axis, 0).angle - zero) < 0.5, 'at rest it is as far from its zero as the rig says');
    assert.ok(turn(limb, axis, zero).angle < 0.1, 'and there it is straight');
  }
  perf.setJoints(null);
  assert.ok(perf.reference === null && between(hingeOf(T, perf, armL), new T.Vector3(0, 1, 0)) > 5 === between(hingeOf(T, perf, armR), new T.Vector3(0, 1, 0)) > 5, 'taken away, nothing of it stays');
});

test('a file of another rig is not taken, and why is said; the same rig of another size is taken', () => {
  const zero = { leftHand: [0, 0, 30] };
  perf.setJoints(file({ zero, lengths: { ...LENGTHS, leftUpperLeg: LENGTHS.leftUpperLeg * 1.2 } }));
  assert.ok(perf.reference.zero.size === 0 && /снят с другого рига и не взят: бедро там [\d.]+ см, здесь [\d.]+ см/.test(saidReference(perf.reference)), saidReference(perf.reference));
  perf.setJoints(file({ zero, lengths: Object.fromEntries(Object.entries(LENGTHS).map(([k, v]) => [k, v * 2])) }));
  assert.ok(perf.reference.zero.size === 1 && saidReference(perf.reference) === '');
  perf.setJoints(file({ bones: { leftHand: 'hand.l', leftUpperArm: perf.names[armL.upper], tail: 'tail' } }));
  assert.equal(saidReference(perf.reference), 'В эталоне «Мастерская» названы кости, которых у модели нет: hand.l, tail.');
  perf.setJoints(null);
});

test('a model with WebP pictures is read by the programs of the bench', async t => {
  const room = mkdtempSync(join(tmpdir(), 'bb-webp-')), path = join(room, 'a.glb');
  t.after(() => rmSync(room, { recursive: true }));
  const bin = new Uint8Array(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]).buffer);
  writeFileSync(path, Buffer.from(writeGlb({ bin, json: { asset: { version: '2.0' }, scene: 0, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0 }], extensionsUsed: ['EXT_texture_webp'], extensionsRequired: ['EXT_texture_webp'],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 }, material: 0 }] }], materials: [{ pbrMetallicRoughness: { baseColorTexture: { index: 0 } } }], textures: [{ extensions: { EXT_texture_webp: { source: 0 } } }], images: [{ uri: 'data:image/webp;base64,UklGRg==' }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: 'VEC3', min: [0, 0, 0], max: [1, 1, 0] }], bufferViews: [{ buffer: 0, byteLength: bin.length }], buffers: [{ byteLength: bin.length }] } })));
  const { root } = await read(path);
  let meshes = 0;
  root.traverse(o => { meshes += Boolean(o.isMesh); });
  assert.equal(meshes, 1);
});
