// An FBX file keeps the keys of every axis apart, and exporters leave out the needless ones. The loader has to bring
// the axes together: r169 took the shortest list and lost the rest, so a running thigh stood still.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';
import { FBXLoader } from '../src/buildbible/web/vendor/three/loaders/FBXLoader.js';

const SECOND = 46186158000;
const list = (name, values) => `\t\t${name}: *${values.length} {\n\t\t\ta: ${values.join(',')}\n\t\t}`;
const curve = (id, times, values) => `\tAnimationCurve: ${id}, "AnimCurve::", "" {\n\t\tDefault: 0\n\t\tKeyVer: 4008\n${list('KeyTime', times.map(t => t * SECOND))}\n${list('KeyValueFloat', values)}\n\t}`;
const node = (id, name) => `\tAnimationCurveNode: ${id}, "AnimCurveNode::${name}", "" {\n\t}`;

function file(turn, shift) {
  const objects = ['\tModel: 10, "Model::Thigh", "LimbNode" {\n\t\tVersion: 232\n\t\tProperties70:  {\n\t\t\tP: "Lcl Rotation", "Lcl Rotation", "", "A",0,0,30\n\t\t}\n\t}',
    '\tAnimationStack: 20, "AnimStack::Run", "" {\n\t}', '\tAnimationLayer: 30, "AnimLayer::Run", "" {\n\t}', node(40, 'R'), node(41, 'T')];
  const links = ['\tC: "OO",10,0', '\tC: "OO",30,20', '\tC: "OO",40,30', '\tC: "OP",40,10, "Lcl Rotation"', '\tC: "OO",41,30', '\tC: "OP",41,10, "Lcl Translation"'];
  let id = 50;
  for (const [of, axes] of [[40, turn], [41, shift]]) for (const [axis, [times, values]] of Object.entries(axes)) {
    objects.push(curve(id, times, values)); links.push(`\tC: "OP",${id},${of}, "d|${axis}"`); id += 1;
  }
  return `; FBX 7.4.0 project file\nFBXHeaderExtension:  {\n\tFBXVersion: 7400\n}\nGlobalSettings:  {\n\tVersion: 1000\n}\nObjects:  {\n${objects.join('\n')}\n}\nConnections:  {\n${links.join('\n')}\n}\n`;
}

const load = (turn, shift) => new FBXLoader().parse(new TextEncoder().encode(file(turn, shift)).buffer, '').animations[0].tracks;
const angles = t => Array.from(t.times, (_, i) => Math.round(new THREE.Euler().setFromQuaternion(new THREE.Quaternion().fromArray(t.values, i * 4), 'ZYX').x * 180 / Math.PI));

test('axes with different numbers of keys keep all of them', () => {
  const tracks = load({ X: [[0, 0.25, 0.5, 0.75, 1], [0, 40, -30, 60, 0]], Y: [[0, 1], [0, 0]], Z: [[0, 1], [0, 0]] },
    { X: [[0, 0.5, 1], [0, 2, 4]], Y: [[0, 1], [0, 8]], Z: [[0, 1], [0, 0]] });
  const turn = tracks.find(t => t.name.endsWith('.quaternion')), shift = tracks.find(t => t.name.endsWith('.position'));
  assert.deepEqual(Array.from(turn.times), [0, 0.25, 0.5, 0.75, 1]);
  assert.deepEqual(angles(turn), [0, 40, -30, 60, 0]);
  assert.deepEqual(Array.from(shift.values), [0, 0, 0, 2, 4, 0, 4, 8, 0]);
});

test('an axis without keys stands where the file puts it', () => {
  const turn = load({ X: [[0, 0.5, 1], [0, 40, 0]] }, { X: [[0, 1], [0, 1]] }).find(t => t.name.endsWith('.quaternion'));
  const at = new THREE.Euler().setFromQuaternion(new THREE.Quaternion().fromArray(turn.values, 4), 'ZYX');
  assert.equal(Math.round(at.x * 180 / Math.PI), 40);
  assert.equal(Math.round(at.z * 180 / Math.PI), 30);
});
