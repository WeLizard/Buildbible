// A 3D window draws only what has changed (viewer3d.js): `Looks` tells whether the picture is another one.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';
import { Looks } from '../src/buildbible/web/kit/looks.mjs';

function room() {
  const scene = new THREE.Scene(), helpers = new THREE.Scene(), camera = new THREE.PerspectiveCamera(40, 1.5, .1, 100);
  camera.position.set(0, 1, 4);
  const box = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ map: new THREE.Texture() }));
  const lamp = new THREE.DirectionalLight(0xffffff, 1), hip = new THREE.Bone(), knee = new THREE.Bone();
  const paint = new THREE.BufferAttribute(new Float32Array(box.geometry.attributes.position.count * 3), 3);
  box.geometry.setAttribute('aColor', paint);   // read by a material of our own
  hip.add(knee); knee.position.y = -.4; box.add(hip); scene.add(box, lamp, lamp.target);
  const lines = new THREE.SkeletonHelper(box); helpers.add(lines);
  const looks = new Looks(), other = (more = []) => looks.changed([scene, helpers], [camera], more);
  return { scene, helpers, camera, box, lamp, hip, knee, lines, paint, looks, other };
}

test('nothing moves: the picture is the same, however often one asks', () => {
  const r = room();
  assert.equal(r.other([800, 600]), null, 'there is nothing to compare the first picture with');
  for (let k = 0; k < 3; k += 1) { r.lines.updateMatrixWorld(); assert.equal(r.other([800, 600]), false); }  // the lines of a skeleton call themselves new on every frame
  r.looks.forget();
  assert.equal(r.other([800, 600]), null); assert.equal(r.other([800, 600]), false);
});
test('the last digit of a place worked out anew is no movement, a slow drift is', () => {
  const r = room(); r.other();
  for (let k = 0; k < 20; k += 1) { r.camera.position.z = 4 + (k % 2) * 4e-15; assert.equal(r.other(), false); }
  let seen = 0;
  for (let k = 1; k <= 100; k += 1) { r.camera.position.z = 4 + k * 1e-9; seen += r.other(); }
  assert.ok(seen >= 10 && seen < 60, `${seen} of 100 steps were seen`);
});
test('a number that is none does not make a window draw for ever', () => {
  const r = room(); r.box.material.opacity = NaN; r.other();
  assert.equal(r.other(), false);
});
test('glass and hair do not make a window draw for ever', () => {
  const r = room(), hair = r.box.material = new THREE.MeshStandardMaterial({ transparent: true, side: THREE.DoubleSide });
  // as the renderer does with them on every drawing (WebGLRenderer, renderObject)
  const drawn = () => { for (const side of [THREE.BackSide, THREE.FrontSide]) { hair.side = side; hair.needsUpdate = true; } hair.side = THREE.DoubleSide; };
  r.other(); drawn();
  assert.equal(r.other(), false);
  hair.opacity = .4; assert.equal(r.other(), true);
});
test('a scene larger than the list is looked over whole', () => {
  const r = room(), far = [];
  for (let k = 0; k < 600; k += 1) { const o = new THREE.Object3D(); far.push(o); r.scene.add(o); }
  r.other(); assert.equal(r.other(), false);
  far.at(-1).position.y = .1; assert.equal(r.other(), true); assert.equal(r.other(), false);
});

const changes = {
  'a model moved': r => { r.box.position.x += 1e-4; },
  'a bone turned': r => { r.knee.rotation.x = .01; },
  'the camera moved': r => { r.camera.position.z = 4.01; },
  'the lens changed': r => { r.camera.fov = 41; r.camera.updateProjectionMatrix(); },
  'a thing was hidden': r => { r.box.visible = false; },
  'a thing was added': r => { r.scene.add(new THREE.Object3D()); },
  'a lamp was dimmed': r => { r.lamp.intensity = .9; },
  'a lamp looks elsewhere': r => { r.lamp.target.position.x = 1; },
  'another colour': r => { r.box.material.color.set(0xff0000); },
  'half seen through': r => { r.box.material.opacity = .5; },
  'another material': r => { r.box.material = new THREE.MeshBasicMaterial(); },
  'a picture came into the material': r => { r.box.material.map.needsUpdate = true; },
  'the shape was edited': r => { r.box.geometry.attributes.position.needsUpdate = true; },
  'the faces were painted anew': r => { r.paint.setX(0, 1); r.paint.needsUpdate = true; },
  'the faces were painted by another list': r => { r.box.geometry.setAttribute('aColor', r.paint.clone()); },
  'a part of the lines is drawn': r => { r.box.geometry.setDrawRange(0, 6); },
  'a face was made': r => { r.box.morphTargetInfluences = [.5]; },
};
for (const [what, change] of Object.entries(changes)) test(`${what}: the picture is another one`, () => {
  const r = room(); r.other();
  change(r);
  assert.equal(r.other(), true);
  assert.equal(r.other(), false);
});

test('the bones of a hidden model are still told by its lines', () => {
  const r = room();
  r.box.visible = false; r.other();
  r.knee.rotation.x = .3;
  assert.equal(r.other(), true);
});
test('the size of the window and the way it is drawn count too', () => {
  const r = room(); r.other([800, 600]);
  assert.equal(r.other([800, 601]), true);
});
test('points that are set every frame tell only when they stand elsewhere', () => {
  const r = room(), many = new THREE.InstancedMesh(new THREE.SphereGeometry(.01), new THREE.MeshBasicMaterial(), 3);
  for (let k = 0; k < 3; k += 1) many.setMatrixAt(k, new THREE.Matrix4().makeTranslation(k, 0, 0));
  r.scene.add(many);
  r.other();
  many.instanceMatrix.needsUpdate = true;
  assert.equal(r.other(), false);
  many.setMatrixAt(1, new THREE.Matrix4().makeTranslation(1, .01, 0));
  assert.equal(r.other(), true);
});
