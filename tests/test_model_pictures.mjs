// Pictures of a model in the 3D window: one that is not on the disk must not touch the light of the surface.
import test from 'node:test';
import assert from 'node:assert/strict';
import { THREE, commonMaterials, frontOf, whenPicturesCome } from '../src/buildbible/web/viewer3d.js';

const mesh = material => { const root = new THREE.Group(); root.add(new THREE.Mesh(new THREE.BoxGeometry(), material)); return root; };
const picture = () => new THREE.Texture();  // no image yet: the way a loader gives it out

test('a map of normals that never comes is taken off, the one that comes is put on', async () => {
  const lost = picture(), found = picture(), m = new THREE.MeshStandardMaterial({ map: found, normalMap: lost }), root = mesh(m);
  let come;
  const ready = whenPicturesCome(root, new Promise(ok => { come = ok; }));
  assert.equal(m.normalMap, null, 'an empty picture is not drawn while it is awaited');
  assert.equal(m.map, null);
  found.image = { width: 4, height: 4 };
  const version = m.version;
  come(); await ready;
  assert.equal(m.map, found);
  assert.equal(m.normalMap, null);
  assert.ok(m.version > version, 'the material is built anew with the picture');
});

test('a figure is clay, not white, until its picture comes, and has its own colour after', async () => {
  const found = picture(), lost = picture();
  const painted = new THREE.MeshStandardMaterial({ map: found }), bare = new THREE.MeshStandardMaterial({ map: lost, color: 0x336699 });
  const root = mesh(painted); root.add(mesh(bare));
  let come;
  const ready = whenPicturesCome(root, new Promise(ok => { come = ok; }));
  assert.notEqual(painted.color.getHexString(), 'ffffff');
  found.image = { width: 4, height: 4 };
  come(); await ready;
  assert.equal(painted.color.getHexString(), 'ffffff', 'the picture is not darkened');
  assert.equal(bare.color.getHexString(), '336699', 'a lost picture leaves the colour of the material');
});

test('pictures inside the file stay as they are', async () => {
  const own = picture(); own.image = { width: 4, height: 4 };
  const m = new THREE.MeshStandardMaterial({ map: own }), root = mesh(m);
  await whenPicturesCome(root, null);
  assert.equal(m.map, own);
});

test('a camera finds the face of a model that stands with its back to the usual front', () => {
  const body = turn => {
    const root = new THREE.Group(), hips = new THREE.Bone(); hips.name = 'root.x'; hips.rotation.y = turn; root.add(hips);
    for (const [side, x] of [['l', 0.1], ['r', -0.1]]) {
      const foot = new THREE.Bone(), toe = new THREE.Bone(); foot.name = `foot.${side}`; toe.name = `toes_01.${side}`;
      foot.position.set(x, -1, 0); toe.position.set(x / 4, -0.05, 0.14); foot.add(toe); hips.add(foot);
    }
    return root;
  };
  assert.ok(frontOf(body(0)).distanceTo(new THREE.Vector3(0, 0, 1)) < 1e-6);
  assert.ok(frontOf(body(Math.PI)).distanceTo(new THREE.Vector3(0, 0, -1)) < 1e-6);
  assert.deepEqual(frontOf(mesh(new THREE.MeshStandardMaterial())).toArray(), [0, 0, 1], 'a thing without a skeleton');
});

test('the plain colour of an FBX does not darken its picture', () => {
  const both = mesh(new THREE.MeshPhongMaterial({ color: 0xcccccc, map: picture() })), plain = mesh(new THREE.MeshPhongMaterial({ color: 0x336699 }));
  commonMaterials(both); commonMaterials(plain);
  assert.equal(both.children[0].material.color.getHexString(), 'ffffff');
  assert.equal(plain.children[0].material.color.getHexString(), '336699');
});
