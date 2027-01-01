import test from 'node:test';
import assert from 'node:assert/strict';
import { Deform } from '../src/buildbible/extensions/motion_studio/ui/bench/deform.mjs';
import { drawn, shape } from '../src/buildbible/extensions/motion_studio/raster.mjs';
import { T, laid } from './motion_man.mjs';
import { readFileSync } from 'node:fs';
import { loadModel } from '../src/buildbible/web/viewer3d.js';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { hingeOf } from '../src/buildbible/extensions/motion_studio/ui/bench/anatomy.mjs';
import { readGlb, writeGlb } from '../src/buildbible/extensions/motion_studio/ui/bench/glb.mjs';
import { addVolume, disposeVolume, volumeReport, volumeSettings, volumeZones, restoreVolumeSettings } from '../src/buildbible/extensions/motion_studio/ui/bench/volume.mjs';
import { prepareZones, evaluateZone } from '../src/buildbible/extensions/motion_studio/ui/bench/volume-profile.mjs';
import { bake, fileOf } from '../src/buildbible/extensions/motion_studio/ui/bench/take.mjs';

const load = bytes => loadModel('data:application/octet-stream;base64,' + Buffer.from(bytes).toString('base64'), '.glb', () => 'data:,');
async function bend(who, key, degrees = [0, 72, 152, 0]) {
  const bytes = readFileSync(new URL('../src/buildbible/extensions/motion_studio/ui/figures/' + who + '.glb', import.meta.url));
  const { root } = await load(bytes), perf = new Performer(T, root), limb = perf.rig.limbs[key];
  const i = limb.lower, axis = hingeOf(T, perf, limb).applyQuaternion(perf.restTurn[i].clone().invert());
  const values = degrees.flatMap(a => perf.rest[i].q.clone().multiply(new T.Quaternion().setFromAxisAngle(axis, a * Math.PI / 180)).toArray());
  const track = new T.QuaternionKeyframeTrack(perf.bones[i].name + '.quaternion', degrees.map((_, k) => k / 5), values);
  const it = laid(perf, (degrees.length - 1) / 5, [track]);
  it.doc.floor = false;
  it.doc.fps = 30;
  const meshes = [];
  root.traverse(o => { if (o.isSkinnedMesh) meshes.push(o); });
  return { it, perf, limb, meshes, bytes: bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength),
    pose: t => perf.pose(t, it.doc, it.sources) };
}

function skin(mesh) {
  const n = mesh.geometry.attributes.position.count, p = new T.Vector3(), a = new Float32Array(3 * n);
  for (let i = 0; i < n; i++) mesh.getVertexPosition(i, p).applyMatrix4(mesh.matrixWorld).toArray(a, 3 * i);
  return a;
}
function error(a, b) {
  assert.equal(a.length, b.length);
  let d = 0;
  for (let i = 0; i < a.length; i++) d = Math.max(d, Math.abs(a[i] - b[i]));
  return d;
}

for (const [who, key] of [['man', 'legL'], ['woman', 'armR']]) {
  test(who + ' ' + key + ': contact, release, transfer and bounded correction', async () => {
    const { it, perf, meshes, pose } = await bend(who, key);
    const mesh = meshes[0], original = mesh.geometry;
    const zone = prepareZones(perf, meshes).find(z => z.key === key);
    const layer = addVolume(it, { zone: key.slice(0, 3), lift: 0, compression: 0.4, spread: 0 });
    for (const t of [0, 0.2, 0.6]) {
      pose(t);
      assert.equal(mesh.geometry === original, true);
      assert.equal(evaluateZone(perf, zone, layer.volume).depth, 0);
    }
    pose(0.4);
    const pressed = skin(mesh);
    layer.on = false;
    pose(0.4);
    const plain = skin(mesh), { values, depth, limit } = evaluateZone(perf, zone, layer.volume);
    assert.ok(depth > 0 && values[1] > 0 && values[1] <= 0.4 && !values[2]);
    assert.ok(error(pressed, plain) > 0.0005 && error(pressed, plain) <= limit * 0.4 + 1e-5);
    layer.on = true;
    layer.volume.spread = 1;
    pose(0.4);
    const spread = skin(mesh);
    assert.ok(error(pressed, spread) > 0.0005);
    pose(0.1); pose(0.4);
    assert.equal(error(skin(mesh), spread), 0);
    layer.weight = 0.5;
    pose(0.4);
    assert.ok(error(skin(mesh), plain.map((v, i) => (v + spread[i]) / 2)) < 1e-6);
    layer.volume.zone = key.startsWith('arm') ? 'leg' : 'arm';
    pose(0.4);
    assert.equal(mesh.geometry === original, true);
    assert.ok(!bake(it).baked.volume);
  });

  test(who + ' ' + key + ': replay GLB with the stock loader and mixer, compare every vertex', async () => {
    const { it, perf, meshes, bytes, pose } = await bend(who, key);
    const mesh = meshes[0], g = mesh.geometry, base = g.attributes.position.array.slice();
    const before = fileOf(bake(it), bytes);
    const layer = addVolume(it), made = bake(it);
    const [group] = made.baked.volume;
    assert.deepEqual(group.names, ['Lift', 'Press', 'Spread'].map(s => 'BB_Volume_' + key + '_' + s));
    const { root, clips } = await load(fileOf(made, bytes));
    const mixer = new T.AnimationMixer(root), action = mixer.clipAction(clips[0]);
    action.setLoop(T.LoopOnce, 1); action.clampWhenFinished = true; action.play();
    const loaded = root.getObjectByName(mesh.name);
    for (const t of [0, 0.2, 0.3, 0.4, 0.5, 0.6]) {
      pose(t);
      mixer.setTime(t); root.updateMatrixWorld(true);
      const e = error(skin(mesh), skin(loaded));
      assert.ok(e < 0.00001, 'preview vs GLB: ' + e + ' m at ' + t);
    }
    layer.on = false;
    pose(0.4);
    assert.equal(mesh.geometry === g, true);
    assert.deepEqual(g.attributes.position.array, base);
    assert.equal(error(new Uint8Array(before), new Uint8Array(fileOf(bake(it), bytes))), 0);
    assert.equal(perf.shapes.size, 0);
    const reopened = new Performer(T, root);
    assert.throws(() => addVolume(laid(reopened, 0.6, clips[0].tracks)), /уже запечён/);
  });
}

test('a pose that stands still is laid on the skin once', async () => {
  const { it, pose, meshes: [mesh] } = await bend('man', 'legR');
  addVolume(it); pose(0.4);
  const { position } = mesh.geometry.attributes, stood = position.version, at = position.array.slice();
  for (let k = 0; k < 3; k += 1) pose(0.4);
  assert.equal(mesh.geometry.attributes.position, position); assert.equal(position.version, stood);
  pose(0.3); assert.ok(position.version > stood && error(position.array, at) > 0);
  pose(0.4); assert.equal(error(position.array, at), 0);
});

test('strain overlay and offline renderer follow the actual deformed surface and restore it', async () => {
  const { perf, it, pose, meshes: [mesh] } = await bend('man', 'legR');
  const pic = drawn([perf.root]), part = pic.meshes[0], layer = addVolume(it);
  pose(0.4);
  const surface = new Deform(T, perf).surfaces[0];
  for (const [on, t] of [[true, 0.4], [true, 0.3], [false, 0.3], [true, 0.2]]) {
    layer.on = on; pose(t); shape(T, pic);
    const expected = skin(mesh);
    const diff = error(surface.move(), expected);
    assert.ok(diff < 1e-5, 'strain differs by ' + diff);
    let far = 0;
    part.own.from.forEach((v, j) => {
      for (let k = 0; k < 3; k++) far = Math.max(far, Math.abs(part.at[3 * j + k] - expected[3 * v + k]));
    });
    assert.ok(far < 1e-5, 'raster differs by ' + far);
  }
});

test('an eyelid that lies folded comes down in a picture drawn without a window', () => {
  // two triangles over the same three places: the brow stays, the lid goes down when the face shuts the eye
  const flat = [0, 0, 0, 1, 0, 0, 0, 1, 0], twice = [...flat, ...flat], g = new T.BufferGeometry(), four = [0, 0, 0, 0];
  g.setAttribute('position', new T.Float32BufferAttribute(twice, 3));
  g.setAttribute('normal', new T.Float32BufferAttribute(twice.map((_, i) => (i % 3 === 2 ? 1 : 0)), 3));
  g.setAttribute('skinIndex', new T.Uint16BufferAttribute(twice.slice(0, 6).flatMap(() => four), 4));
  g.setAttribute('skinWeight', new T.Float32BufferAttribute(twice.slice(0, 6).flatMap(() => [1, 0, 0, 0]), 4));
  g.morphAttributes.position = [new T.Float32BufferAttribute([...flat.map(() => 0), ...flat.map((_, i) => (i % 3 === 1 ? -1 : 0))], 3)];
  g.morphTargetsRelative = true;
  const mesh = new T.SkinnedMesh(g, new T.MeshBasicMaterial()), bone = new T.Bone(), root = new T.Group();
  root.add(bone, mesh);
  mesh.bind(new T.Skeleton([bone]));
  const look = drawn([root]), heights = () => { shape(T, look); const { faces, at } = look.meshes[0]; return Array.from(faces, i => at[i * 3 + 1]); };
  assert.deepEqual(heights(), [0, 0, 1, 0, 0, 1]);
  mesh.morphTargetInfluences[0] = 1;
  assert.deepEqual(heights(), [0, 0, 1, -1, -1, 0], 'the brow stays, the lid is down');
  g.morphAttributes.position = [];
  assert.equal(drawn([root]).meshes[0].own.from.length, 3, 'without shapes of the face it is one place, counted once');
});

test('reject invalid settings, double application and skeleton-only export', async () => {
  const { it } = await bend('woman', 'legL');
  for (const bad of [{ lift: 2 }, { compression: -1 }, { spread: NaN }, { zone: 'xxx' }, { squeeze: 1 }]) {
    assert.throws(() => addVolume(it, bad));
  }
  addVolume(it);
  assert.throws(() => addVolume(it), /уже есть/);
  it.file.path = 'bones.fbx';
  assert.throws(() => bake(it), /GLB/);
});

test('unnamed GLB mesh, lifecycle and the exact final sample between output frames', async () => {
  const b = await bend('man', 'legL');
  const body = readGlb(b.bytes), node = body.json.nodes.findIndex(n => n.mesh !== undefined);
  delete body.json.nodes[node].name;
  const bytes = writeGlb(body), { root } = await load(bytes), perf = new Performer(T, root);
  const it = laid(perf, 0.6, [new T.QuaternionKeyframeTrack(perf.bones[b.limb.lower].name + '.quaternion',
    [0, 0.45, 0.6], [0, 145, 0].flatMap(a => {
      const l = perf.rig.limbs.legL, axis = hingeOf(T, perf, l).applyQuaternion(perf.restTurn[l.lower].clone().invert());
      return perf.rest[l.lower].q.clone().multiply(new T.Quaternion().setFromAxisAngle(axis, a * Math.PI / 180)).toArray();
    }))]);
  it.doc.fps = 24;
  let skin;
  root.traverse(o => { if (o.isSkinnedMesh) skin = o; });
  const base = skin.geometry;
  addVolume(it);
  const made = bake(it), [group] = made.baked.volume;
  assert.equal(group.nodeIndex, node);
  assert.ok(Math.abs(made.baked.times.at(-1) - 0.6) < 1e-6);
  assert.ok(group.weights.slice(-group.names.length).every(x => x === 0));
  const result = readGlb(fileOf(made, bytes));
  assert.ok(result.json.animations[0].channels.some(c => c.target.node === node && c.target.path === 'weights'));
  perf.pose(0.45, it.doc, it.sources);
  assert.equal(skin.geometry === base, false);
  let disposed = false;
  skin.geometry.addEventListener('dispose', () => { disposed = true; });
  disposeVolume(perf);
  assert.equal(skin.geometry === base && disposed, true);
});

test('untouched static proportions remain on the recipient during playback and after export', async () => {
  const b = await bend('woman', 'armR');
  addVolume(b.it);
  const model = readGlb(fileOf(bake(b.it), b.bytes));
  const anim = model.json.animations[0];
  anim.channels = anim.channels.filter(c => c.target.path !== 'weights');
  const node = model.json.nodes.find(n => n.mesh !== undefined);
  const mesh = model.json.meshes[node.mesh];
  mesh.extras.targetNames = mesh.extras.targetNames.map((_, i) => 'Native' + i);
  node.weights = mesh.weights.map((_, i) => i ? 0 : 0.375);
  const source = writeGlb(model), { root, clips } = await load(source);
  const perf = new Performer(T, root), it = laid(perf, clips[0].duration, clips[0].tracks);
  it.clipName = anim.name;
  addVolume(it);
  perf.pose(0.4, it.doc, it.sources);
  assert.equal(perf.shapeNow('Native0'), 0.375);
  const made = bake(it);
  assert.ok(made.keepFrom);
  const reopened = await load(fileOf(made, source));
  const mix = new T.AnimationMixer(reopened.root);
  mix.clipAction(reopened.clips[0]).play();
  mix.setTime(0.4);
  const recipient = new Performer(T, reopened.root);
  assert.equal(recipient.shapeNow('Native0'), 0.375);
  assert.ok(recipient.shapeNow('BB_Volume_armR_Lift') > 0);
});

for (const [who, key] of [['man', 'legL'], ['woman', 'armR']]) {
  test(who + ' ' + key + ': pose examples, measured volume, release and standalone GLB', async () => {
    const { it, perf, meshes, bytes, pose } = await bend(who, key);
    const mesh = meshes[0], original = mesh.geometry;
    const layer = addVolume(it, { zone: key.slice(0, 3), lift: 1, compression: 0 });
    pose(0.4);
    const legacy = skin(mesh);
    layer.volume.psd = true;
    const made = bake(it);
    const group = made.baked.volume[0];
    assert.ok(group.names.some(n => n.endsWith('_PSD45')));
    assert.ok(group.names.some(n => n.endsWith('_PSD145')));
    assert.ok(!group.names.some(n => n.endsWith('_Lift')));
    const { root, clips } = await load(fileOf(made, bytes));
    const mixer = new T.AnimationMixer(root), action = mixer.clipAction(clips[0]);
    action.setLoop(T.LoopOnce, 1); action.clampWhenFinished = true; action.play();
    const loaded = root.getObjectByName(mesh.name);
    for (const t of [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6]) {
      pose(t);
      const r = volumeReport(perf).find(j => j.key === key);
      assert.ok(r && Number.isFinite(r.before) && Number.isFinite(r.after));
      if (t === 0 || t === 0.6) {
        assert.equal(mesh.geometry, original);
        assert.ok(Math.abs(r.after - 100) < 0.01);
      } else if (t === 0.4) {
        assert.ok(r.before < 99 && r.after > r.before && r.after < 100.01, JSON.stringify(r));
      }
      mixer.setTime(t); root.updateMatrixWorld(true);
      assert.ok(error(skin(mesh), skin(loaded)) < 0.00001);
    }
    layer.volume.psd = false;
    pose(0.4);
    assert.deepEqual(volumeReport(perf), []);
    assert.equal(error(skin(mesh), legacy), 0);
    layer.volume.psd = true;
    layer.on = false;
    pose(0.4);
    assert.equal(mesh.geometry, original);
    assert.deepEqual(volumeReport(perf), []);
  });
}

test('PSD is opt-in and persists only a real boolean', () => {
  assert.equal('psd' in volumeSettings(), false);
  assert.throws(() => volumeSettings({ psd: 1 }), /PSD/);
  assert.equal(volumeSettings({ psd: true }).psd, true);
});

test('the inner skin drives PSD, a second skinned surface gets no PSD targets', async () => {
  const { it, perf, meshes, pose } = await bend('man', 'legL');
  const mesh = meshes[0], outer = mesh.clone();
  outer.name = 'SecondSkin';
  delete outer.userData.glbNodeIndex;
  outer.geometry = mesh.geometry.clone();
  const g = outer.geometry, pos = g.attributes.position, normal = g.attributes.normal;
  const v = new T.Vector3(), n = new T.Vector3();
  for (let i = 0; i < pos.count; i++) {
    v.fromBufferAttribute(pos, i).addScaledVector(n.fromBufferAttribute(normal, i), 0.001);
    pos.setXYZ(i, v.x, v.y, v.z);
  }
  mesh.parent.add(outer);
  assert.ok(volumeZones(perf, true).has('leg'));
  addVolume(it, { zone: 'leg', psd: true, lift: 1, compression: 0 });
  pose(0.4);
  assert.ok(outer.geometry === g);
  assert.ok(volumeReport(perf).some(r => r.after > r.before + 1));
  assert.ok(bake(it).baked.volume.every(p => p.node !== outer.name));
});

test('drafts and assembly imports enforce the same PSD settings before playback', () => {
  const layers = [{ bones: {} }, { volume: { psd: true } }];
  restoreVolumeSettings(layers);
  assert.deepEqual(layers[1].volume, volumeSettings({ psd: true }));
  assert.throws(() => restoreVolumeSettings([{ volume: { psd: 'true' } }]), /PSD/);
  assert.throws(() => restoreVolumeSettings([...layers, { volume: {} }]), /слой объёма/);
});
