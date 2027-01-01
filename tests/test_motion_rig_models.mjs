import test from 'node:test';
import assert from 'node:assert/strict';
import { glbSceneBytes, hasWeightedMesh, mayHaveSkeleton, writeGlb } from '../src/buildbible/extensions/motion_studio/ui/bench/glb.mjs';
import { probeRig, rigCatalog, rigPage, usableModels } from '../src/buildbible/extensions/motion_studio/ui/bench/rig-models.mjs';

const file = (path, extra = {}) => ({ source: 'product', name: path.split('/').pop(), path, ...extra });
const project = {
  groups: [{ track: 'a', title: 'Актёр' }, { track: 'b', title: 'Барс' }],
  movements: [
    { track: 'a', names: ['actor'], steps: [[{ model: 'product:take/actor.glb' }]] },
    { track: 'b', names: ['lynx'], steps: [] },
  ],
};
const model = file('art/npc/actor/models/actor.glb');
const animal = file('art/characters/lynx/models/lynx.glb');
const takes = Array.from({ length: 141 }, (_, i) => file('art/npc/actor/checks/rig/performance/a' + i + '.glb'));

test('one entry per movement group, independent of order, clips, old versions and scene props', () => {
  const files = [...takes, model, model, animal, file('take/actor.glb'), file('props/cup.glb'),
    file('archive/characters/lynx/lynx.glb'), file('references/lynx.glb'), file('animation/actor/actor.glb'),
    file('npc/actor/actor.glb', { temp: true }), file('npc/actor/actor.fbx')];
  for (const rows of [files, [...files].reverse()]) {
    const { main, others, all } = rigCatalog(rows, project);
    assert.deepEqual(main.map(g => [g.title, ...g.files.map(f => f.key)]), [
      ['Актёр', 'product:' + model.path], ['Барс', 'product:' + animal.path],
    ]);
    assert.equal(others.length, 0);
    assert.equal(all.size, files.length - 2);
    assert.equal(rigPage([...all.values()], 'БАРС', 0).total, 1);
  }
});

test('explicit assignment beats names and an unavailable assignment never silently picks a different model', () => {
  const assigned = file('assets/rig/revs/01/upload.glb', { source: 'companion' });
  const data = { ...project, ways: { a: { character: 'companion:' + assigned.path } } };
  const yes = rigCatalog([model, assigned], data);
  assert.deepEqual(yes.main.map(x => x.files.map(f => f.key)), [[data.ways.a.character]]);
  assert.deepEqual(yes.others, [], 'an alternate copy of the assigned model belongs in the file browser');
  const no = rigCatalog([model], data);
  assert.deepEqual([...no.main, ...no.others], []);
  assert.ok(no.all.has('product:' + model.path));
});

test('the same filename in two roots stays selectable and never resolves by newest timestamp', () => {
  const { main } = rigCatalog([model, { ...model, source: 'second', modified: 944 }], project);
  assert.equal(main.length, 1);
  assert.deepEqual(main[0].files.map(f => f.source).sort(), ['product', 'second']);
});

test('other characters and explicit rigs stay available without a movement map', () => {
  const packed = file('packages/id/v3/rig.glb', { source: 'companion',
    pack: { name: 'Пилот', thing_kind: 'character', role: 'rig', state: 'approved' } });
  const { main, others, all } = rigCatalog([model, packed, file('npc/actor/accessories/gloves.glb'), file('x.glb')], null);
  assert.equal(main.length, 0);
  assert.equal(others.length, 2);
  assert.equal(all.size, 4);
  assert.equal(rigPage([...all.values()], 'x.glb', 0).rows[0].key, 'product:x.glb');
});

test('all pages are reachable, searches and refresh preserve exact key even beyond 100', () => {
  const files = [...rigCatalog([...takes, model], project).all.values()];
  const rows = [];
  for (let i = 0; i <= rigPage(files, '', 0).last; i++) rows.push(...rigPage(files, '', i).rows);
  assert.deepEqual(rows, files);
  const picked = 'product:' + model.path;
  assert.equal(rigPage(files, 'actor.glb', 0).rows[0].key, picked);
  assert.ok(rigPage(files, '', 0, picked).rows.some(f => f.key === picked));
  assert.equal(rigPage(files, 'missing', 4).total, 0);
});

test('the current review revision can be recovered without becoming a second character', () => {
  const key = 'companion:assets/review-1/revs/01/actor.glb';
  const current = { ...file(key.slice(10)), place: 'companion', key, sha256: '01', skinned: true };
  const result = rigCatalog([model], project, current);
  assert.ok(result.all.get(key).history);
  assert.equal(result.main.length, 1);
  assert.equal(result.others.length, 0);
  assert.equal(rigCatalog([model], project).all.has(key), false);
});

test('a skeleton may come without a skin, a thing has none', () => {
  const bones = Array.from({ length: 12 }, (_, i) => ({ children: [i + 1] })), joints = bones.map((_, i) => i);
  assert.equal(mayHaveSkeleton({ nodes: bones }), true);  // a file of movements alone
  const stiff = bones.map(n => ({ ...n, mesh: 0 })), moved = joints.map(node => ({ target: { node } }));
  assert.equal(mayHaveSkeleton({ nodes: stiff }), false);  // a cupboard of twelve parts
  assert.equal(mayHaveSkeleton({ nodes: stiff, animations: [{ channels: moved }] }), true);  // a robot of stiff parts
  assert.equal(mayHaveSkeleton({ nodes: stiff, skins: [{ joints }] }), true);
  assert.equal(mayHaveSkeleton({ nodes: [{}, { mesh: 0 }, { camera: 0 }], animations: [{ channels: [{ target: { node: 1 } }] }] }), false);
  for (const nothing of [null, {}, { nodes: [], skins: [{}], animations: [{}] }]) assert.equal(mayHaveSkeleton(nothing), false);
});

test('a scene needs a skinned node, joints and weights, not just an animation or a mesh', () => {
  const mesh = { primitives: [{ attributes: { WEIGHTS_0: 0, JOINTS_0: 1 } }] };
  const scene = { nodes: [{ skin: 0, mesh: 0 }], skins: [{ joints: [1] }], meshes: [mesh] };
  const data = writeGlb({ json: scene, bin: new Uint8Array(32) });
  const size = glbSceneBytes(data.slice(0, 20));
  assert.ok(size > 0 && size < data.byteLength - 20);
  assert.equal(glbSceneBytes(new ArrayBuffer(17)), 0);
  assert.equal(hasWeightedMesh(JSON.parse(new TextDecoder().decode(data.slice(20, 20 + size)))), true);
  assert.equal(hasWeightedMesh({ ...scene, skins: [] }), false);
  assert.equal(hasWeightedMesh({ ...scene, meshes: [] }), false);
  assert.equal(hasWeightedMesh({ ...scene, nodes: [{ mesh: 0 }] }), false);
  assert.equal(hasWeightedMesh({ ...scene, meshes: [{ primitives: [{ attributes: { JOINTS_0: 1 } }] }] }), false);
});

test('static source offers its exact weighted imports as alternatives under one name', async () => {
  const imports = ['game', 'game-2', 'review-1'].map(id =>
    file('assets/' + id + '/revs/abcd/actor.glb', { source: 'companion' }));
  const files = [model, ...imports];
  const { main } = rigCatalog(files, project);
  assert.equal(main.length, 1);
  assert.deepEqual((await usableModels(main[0], async f => f.source === 'companion')).map(f => f.path),
    imports.slice(0, 2).map(f => f.path));
  assert.deepEqual(await usableModels(main[0], async () => false), []);
  assert.deepEqual((await usableModels(main[0], async () => true)).map(f => f.path), [model.path]);
  assert.deepEqual((await usableModels(main[0], async () => null)).map(f => f.path), [model.path]);
  const assigned = rigCatalog(files, { ...project, ways: { a: { character: 'product:' + model.path } } });
  assert.deepEqual(await usableModels(assigned.main[0], async f => f.source === 'companion'), []);
});

test('rig checks reject partial responses for a different range or a changed GLB', async () => {
  const data = writeGlb({ json: { nodes: [] }, bin: new Uint8Array(32) });
  const reader = (change = () => ({})) => async (_, { headers }) => {
    const [start, end] = headers.Range.slice(6).split('-').map(Number);
    const range = { start, end, size: data.byteLength, ...change(start, end) };
    return new Response(data.slice(start, end + 1), { status: 206, headers: {
      'content-length': end - start + 1,
      'content-range': 'bytes ' + range.start + '-' + range.end + '/' + range.size,
    } });
  };
  assert.equal(await probeRig('x', null, reader()), false);
  assert.equal(await probeRig('x', null, reader(), () => true), true);
  assert.equal(await probeRig('x', null, reader(() => ({ size: data.byteLength + 1 }))), null);
  for (const change of [
    start => ({ start: start + 1 }),
    (start, end) => ({ end: end - 1 }),
    start => start && ({ size: data.byteLength + 4 }),
  ]) await assert.rejects(probeRig('x', null, reader(change)), /частям/);
});
