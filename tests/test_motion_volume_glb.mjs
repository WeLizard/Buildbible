import test from 'node:test';
import assert from 'node:assert/strict';
import { AnimationMixer, Vector3 } from '../src/buildbible/web/vendor/three/three.module.js';
import { GLTFLoader } from '../src/buildbible/web/vendor/three/loaders/GLTFLoader.js';
import { putClip, readGlb, writeGlb } from '../src/buildbible/extensions/motion_studio/ui/bench/glb.mjs';

const f32 = values => Float32Array.from(values);
const times = f32([0, 1]);
const options = { name: 'Baked', touched: new Set(), keepFrom: 'Source', shapesTouched: false };
const vertexCount = 12;

function fixture(interpolation = 'LINEAR') {
  const pos = new Float32Array(vertexCount * 3);
  pos.set([0, 0, 0, 1, 0, 0, 0, 1, 0]);
  const nor = new Float32Array(vertexCount * 3).map((_, i) => Number(i % 3 === 2));
  const native = new Float32Array(vertexCount * 3);
  native[0] = 0.125;
  const nativeTimes = f32([0, 0.25, 1]);
  const values = f32([0.25, 0.875, 0.5]);
  const nativeValues = interpolation === 'CUBICSPLINE' ? f32([...values].flatMap(v => [0, v, 0])) : values;
  const data = f32([...pos, ...nor, ...native, ...nativeTimes, ...nativeValues]);
  const bufferViews = [];
  let offset = 0;
  const accessor = (source, type, count, bounds) => {
    const index = bufferViews.push({ buffer: 0, byteOffset: offset, byteLength: source.byteLength }) - 1;
    offset += source.byteLength;
    return { bufferView: index, componentType: 5126, count, type, ...bounds };
  };
  const json = {
    asset: { version: '2.0' },
    scene: 0,
    scenes: [{ nodes: [0] }],
    nodes: [{ name: 'Cloth', mesh: 0, weights: [0.125] }],
    meshes: [{
      extras: { targetNames: ['Smile'], tag: 'original' },
      weights: [0.25],
      primitives: Array.from({ length: 3 }, () => ({
        attributes: { POSITION: 0, NORMAL: 1 }, targets: [{ POSITION: 2 }],
      })),
    }],
    buffers: [{ byteLength: data.byteLength }],
    bufferViews,
    accessors: [
      accessor(pos, 'VEC3', vertexCount, { min: [0, 0, 0], max: [1, 1, 0] }),
      accessor(nor, 'VEC3', vertexCount),
      accessor(native, 'VEC3', vertexCount, { min: [0, 0, 0], max: [0.125, 0, 0] }),
      accessor(nativeTimes, 'SCALAR', nativeTimes.length, { min: [0], max: [1] }),
      accessor(nativeValues, 'SCALAR', nativeValues.length),
    ],
    animations: [{
      name: 'Source',
      samplers: [{ input: 3, output: 4, interpolation }],
      channels: [{ sampler: 0, target: { node: 0, path: 'weights' } }],
    }],
  };
  return { json, bin: new Uint8Array(data.buffer) };
}

function bake() {
  const sparse = new Float32Array(vertexCount * 3);
  const normal = new Float32Array(vertexCount * 3);
  sparse[1] = -0.5;
  normal[0] = 0.25;
  return {
    times, tracks: [], shapes: [{ name: 'Cloth', weights: f32([0.25, 0.75]) }],
    volume: [{
      node: 'Cloth', primitive: 0, names: ['Fold', 'Release'],
      positions: [sparse, new Float32Array(vertexCount * 3)],
      normals: [normal, new Float32Array(vertexCount * 3)], weights: f32([0, 0, 1, 0.5]),
    }],
  };
}

test('round trip keeps native targets and animates new deltas on one primitive', async () => {
  const original = fixture();
  const raw = putClip(writeGlb(original), bake(), options);
  const { json, bin } = readGlb(raw);
  assert.deepEqual(bin.subarray(0, original.bin.length), original.bin);
  const mesh = json.meshes[0];
  assert.deepEqual(mesh.extras, { targetNames: ['Smile', 'Fold', 'Release'], tag: 'original' });
  assert.deepEqual(mesh.weights, [0.25, 0, 0]);
  assert.deepEqual(json.nodes[0].weights, [0.125, 0, 0]);
  const [active, inactive, alsoInactive] = mesh.primitives;
  assert.equal(active.targets[0].POSITION, 2);
  const accessor = json.accessors[active.targets[1].POSITION];
  assert.equal(accessor.sparse.count, 1);
  assert.deepEqual(accessor.min, [0, -0.5, 0]);
  assert.deepEqual(accessor.max, [0, 0, 0]);
  const zeroAccessor = inactive.targets[1].POSITION;
  assert.equal(alsoInactive.targets[2].POSITION, zeroAccessor);
  assert.equal(active.targets[2].POSITION, zeroAccessor);
  assert.equal(json.accessors[zeroAccessor].bufferView, undefined);
  const [anim] = json.animations;
  assert.deepEqual(anim.channels, [{ sampler: 0, target: { node: 0, path: 'weights' } }]);
  assert.equal(json.accessors[anim.samplers[0].output].count, 9);

  const loaded = await new GLTFLoader().parseAsync(raw, '');
  const [loadedActive, ...loadedInactive] = loaded.scene.getObjectByName('Cloth').children;
  assert.deepEqual(loadedActive.morphTargetDictionary, { Smile: 0, Fold: 1, Release: 2 });
  assert.deepEqual(loadedActive.morphTargetInfluences, [0.125, 0, 0]);
  const mixer = new AnimationMixer(loaded.scene);
  mixer.clipAction(loaded.animations[0]).play();
  mixer.setTime(0.5);
  for (const primitive of [loadedActive, ...loadedInactive]) {
    assert.deepEqual(primitive.morphTargetInfluences, [0.75, 0.5, 0.25]);
  }
  assert.deepEqual(loadedActive.getVertexPosition(0, new Vector3()).toArray(), [0.09375, -0.25, 0]);
  for (const primitive of loadedInactive) {
    assert.deepEqual(primitive.getVertexPosition(0, new Vector3()).toArray(), [0.09375, 0, 0]);
  }
  mixer.setTime(0.25);
  assert.deepEqual(loadedActive.morphTargetInfluences, [0.875, 0.25, 0.125]);
  const normals = loadedActive.geometry.morphAttributes.normal;
  assert.equal(normals[0].getZ(0), 0);
  assert.equal(normals[1].getX(0), 0.25);
});

test('disabled volume emits identical bytes and preserves source weights', () => {
  const raw = writeGlb(fixture('STEP'));
  const baked = bake();
  delete baked.volume;
  const disabled = putClip(raw, baked, options);
  assert.deepEqual(putClip(raw, { ...baked, volume: [] }, options), disabled);
  const { json } = readGlb(disabled);
  assert.deepEqual(json.meshes[0].extras.targetNames, ['Smile']);
  assert.deepEqual(json.animations[0].samplers, [{ input: 3, output: 4, interpolation: 'STEP' }]);
});

test('defaults and numeric names survive when there is no native baked track', () => {
  const original = fixture();
  original.json.animations = [];
  delete original.json.meshes[0].extras.targetNames;
  const baked = bake();
  baked.shapes = [];
  const out = readGlb(putClip(writeGlb(original), baked, options));
  assert.deepEqual(out.json.meshes[0].extras.targetNames, ['0', 'Fold', 'Release']);
  const accessor = out.json.accessors[out.json.animations[0].samplers[0].output];
  const view = out.json.bufferViews[accessor.bufferView];
  const values = new Float32Array(out.bin.buffer, out.bin.byteOffset + view.byteOffset, accessor.count);
  assert.deepEqual([...values], [0.125, 0, 0, 0.125, 1, 0.5]);
});

test('explicit node index handles empty or ambiguous source names', () => {
  for (const duplicate of [false, true]) {
    const original = fixture(), baked = bake();
    if (duplicate) {
      original.json.nodes.push({ name: 'Cloth', mesh: 1 });
      original.json.meshes.push(structuredClone(original.json.meshes[0]));
    } else {
      delete original.json.nodes[0].name;
      baked.volume[0].node = '';
    }
    const raw = writeGlb(original);
    assert.throws(() => putClip(raw, baked, options), /однозначно определить/);
    baked.volume[0].nodeIndex = 0;
    baked.shapes[0].nodeIndex = 0;
    const { json } = readGlb(putClip(raw, baked, options));
    assert.deepEqual(json.animations[0].channels[0].target, { node: 0, path: 'weights' });
    if (duplicate) assert.deepEqual(json.meshes[1], original.json.meshes[1]);
  }
});

test('unsafe animation widths, conflicting primitives, and shared meshes are rejected', () => {
  const raw = writeGlb(fixture());
  assert.throws(() => putClip(raw, bake(), { ...options, among: true }), /сохранённый клип/);
  const missing = bake();
  missing.shapes = [];
  assert.doesNotThrow(() => putClip(raw, missing, options));
  assert.throws(() => putClip(raw, missing, { ...options, shapesTouched: true }), /отсутствуют запечённые веса/);
  const incompatible = bake();
  incompatible.volume.push({ ...incompatible.volume[0], primitive: 1, weights: f32([0, 0, 0, 0]) });
  assert.throws(() => putClip(raw, incompatible, options), /расходятся морфы или веса/);
  const collision = bake();
  collision.volume[0].names = ['Smile', 'Release'];
  assert.throws(() => putClip(raw, collision, options), /имена новых и исходных морфов совпадают/);
  const original = fixture();
  original.json.nodes.push({ name: 'Other', mesh: 0 });
  assert.throws(() => putClip(writeGlb(original), bake(), options), /несколькими узлами/);
});


test('a mesh without native morphs exports dense deltas for both selected primitives', () => {
  const original = fixture(), baked = bake();
  delete original.json.meshes[0].weights;
  delete original.json.meshes[0].extras.targetNames;
  delete original.json.nodes[0].weights;
  for (const p of original.json.meshes[0].primitives) delete p.targets;
  original.json.animations = [];
  baked.shapes = [];
  baked.volume[0].positions[0].fill(0.125);
  baked.volume.push({
    ...baked.volume[0], primitive: 1, normals: null,
    positions: [new Float32Array(vertexCount * 3).fill(-0.25), baked.volume[0].positions[1]],
  });
  const { json } = readGlb(putClip(writeGlb(original), baked, options));
  assert.deepEqual(json.meshes[0].extras.targetNames, ['Fold', 'Release']);
  assert.deepEqual(json.meshes[0].weights, [0, 0]);
  assert.equal(json.nodes[0].weights, undefined);
  const position = i => json.accessors[json.meshes[0].primitives[i].targets[0].POSITION];
  assert.ok(Number.isInteger(position(0).bufferView));
  assert.deepEqual(position(0).min, [0.125, 0.125, 0.125]);
  assert.deepEqual(position(1).max, [-0.25, -0.25, -0.25]);
  assert.equal(position(2).bufferView, undefined);
});

test('untouched STEP and CUBICSPLINE weights reject changing correction weights', () => {
  for (const type of ['STEP', 'CUBICSPLINE']) {
    const raw = writeGlb(fixture(type));
    assert.throws(() => putClip(raw, bake(), options), new RegExp(`исходной интерполяцией ${type}`));
    const { json } = readGlb(putClip(raw, bake(), { ...options, shapesTouched: true }));
    const [sampler] = json.animations[0].samplers;
    assert.equal(sampler.interpolation, 'LINEAR');
    assert.equal(json.accessors[sampler.input].count, times.length);
    assert.equal(json.accessors[sampler.output].count, times.length * 3);
  }
});

test('constant correction weights preserve STEP and CUBICSPLINE playback', async () => {
  for (const type of ['STEP', 'CUBICSPLINE']) {
    const raw = writeGlb(fixture(type)), baked = bake();
    baked.volume[0].weights = f32([0.25, 0.5, 0.25, 0.5]);
    const output = putClip(raw, baked, options);
    const { json } = readGlb(output);
    assert.equal(json.animations[0].samplers[0].interpolation, type);
    const [original, result] = await Promise.all([raw, output].map(buffer => new GLTFLoader().parseAsync(buffer, '')));
    const [native, appended] = [original, result].map(loaded => {
      const mixer = new AnimationMixer(loaded.scene);
      mixer.clipAction(loaded.animations[0]).play();
      return time => {
        mixer.setTime(time);
        return loaded.scene.getObjectByName('Cloth').children[0].morphTargetInfluences.slice();
      };
    });
    for (const time of [0.125, 0.25, 0.5, 0.875]) assert.deepEqual(appended(time), [...native(time), 0.25, 0.5]);
  }
});


test('a changing correction can share a channel with static native STEP or CUBICSPLINE weights', async () => {
  for (const type of ['STEP', 'CUBICSPLINE']) {
    const original = fixture(type);
    const offset = original.json.bufferViews[4].byteOffset / 4;
    const values = new Float32Array(original.bin.buffer).subarray(offset);
    values.forEach((v, i) => { if (type !== 'CUBICSPLINE' || i % 3 === 1) values[i] = 0.25; });
    const output = putClip(writeGlb(original), bake(), options);
    const parsed = await new GLTFLoader().parseAsync(output, '');
    const mixer = new AnimationMixer(parsed.scene);
    mixer.clipAction(parsed.animations[0]).play();
    mixer.setTime(0.5);
    assert.deepEqual(parsed.scene.getObjectByName('Cloth').children[0].morphTargetInfluences, [0.25, 0.5, 0.25]);
  }
});
