import test from 'node:test';
import assert from 'node:assert/strict';
import * as T from '../src/buildbible/web/vendor/three/three.module.js';
import { characterFor } from '../src/buildbible/extensions/motion_studio/ui/bench/moves.mjs';
import { findProp, propFiles, propPhysicsForCard, propGripProblem } from '../src/buildbible/extensions/motion_studio/ui/bench/props.mjs';
import { holdThing } from '../src/buildbible/extensions/motion_studio/ui/bench/hold.mjs';
import { sourceFileForCard } from '../src/buildbible/extensions/motion_studio/ui/bench/card-source.mjs';

const file = (path, source = 'product') => ({ path, source, name: path.split('/').pop() });

test('a thing saved twice is one line, and the page gets the lighter file', () => {
  const list = propFiles([file('art/props/broom/models/broom.fbx'), file('art/props/broom/models/broom.glb'), file('art/props/rake/rake.fbx')]);
  assert.deepEqual(list.map(p => [p.title, p.path]), [['broom', 'art/props/broom/models/broom.glb'], ['rake', 'art/props/rake/rake.fbx']]);
});

test('things of one name in different places are told apart, and every title is different', () => {
  const list = propFiles([file('a/tools/one/models/cup.glb'), file('b/tools/two/models/cup.glb'), file('c/tools/two/models/cup.glb')]);
  assert.equal(new Set(list.map(p => p.title)).size, 3);
  assert.ok(list.every(p => p.title.startsWith('cup (')));
});

test('characters, pictures and scenes are not things to hold', () => {
  assert.deepEqual(propFiles([file('art/characters/cat/cat.glb'), file('art/props/cup/cup.png'), file('art/props/cup/cup.blend')]), []);
});

test('programs of the project, its caches and archives are not things, garden tools are', () => {
  const none = ['tools/motion/takes/run.fbx', 'tools/painter/testdata/two_shells.glb', '.cache/props/cup/cup.glb', 'tools/.scratch/items/a.glb', 'tools/motion/pickup_item.fbx',
    'old_archive/art/props/mop/mop.glb', 'assets/weapons/_archive/bow.glb', 'art/properties/sign.glb', 'art/toolbar/icon.glb'];
  assert.deepEqual(propFiles(none.map(path => file(path))), []);
  assert.deepEqual(propFiles([{ ...file('trial/props/cup.glb', 'temp'), temp: true }]), []);  // a trial of an agent
  const some = ['art/tools/rake.glb', 'art/props/hand_tools/models/saw.glb', 'assets/weapons/bow.glb', 'world/items_v1/lamp.glb', 'Предметы/ведро.glb', 'props/cup.glb'];
  assert.equal(propFiles(some.map(path => file(path))).length, some.length);
});

test('the character of a group of movements is the newest model of its name, and never a trial from temporary files', () => {
  const models = [{ ...file('assets/characters/hero.glb'), modified: 1 }, { ...file('assets/characters/winter/hero.glb'), modified: 2 }, { ...file('run/assets/characters/hero.glb', 'temp'), modified: 9, temp: true }];
  assert.equal(characterFor(['Hero'], models).path, 'assets/characters/winter/hero.glb');
  assert.equal(characterFor(['Hero'], models.slice(2)), null);
});

test('a thing is found by any letters of its name, and a doubt is told', () => {
  const props = ['Broom', 'broom-small', 'Bucket'].map(title => ({ title }));
  assert.equal(findProp(props, ' broom ').prop.title, 'Broom');
  assert.equal(findProp(props, 'BUCK').prop.title, 'Bucket');
  assert.deepEqual([findProp(props, 'bro').prop, findProp(props, 'bro').close.length], [null, 2]);
  assert.deepEqual(findProp(props, 'ladder'), { prop: null, close: [] });
  assert.equal(findProp(props, '').prop, null);
});

const sourceRow = (thing = 't-abcdef01', role = 'mesh', path = 'product:art/props/cup.glb', sha = 'b'.repeat(64)) => ({
  path, file: path.split('/').pop(), kind: 'model', role, state: 'source', ref: `card:${thing}/${sha}/${'c'.repeat(16)}`, sha, sha256: sha, thing,
});

test('a project source opens only when the exact role, path, SHA and ref agree with a fresh card response', () => {
  const row = sourceRow(), card = { thing: row.thing, kind: 'prop', roles: { mesh: { source: [row] } } };
  const request = { thing: row.thing, kind: 'prop', role: 'mesh', root: 'product', path: 'art/props/cup.glb', sha256: row.sha256 };
  assert.deepEqual(sourceFileForCard(card, request, [row]), {
    root: 'product', path: 'art/props/cup.glb', sha256: row.sha256, ref: row.ref, role: 'mesh', thing: row.thing,
    kind: 'model', source: 'product', state: 'source', file: 'cup.glb',
  });
  assert.equal(sourceFileForCard(card, { ...request, sha256: 'c'.repeat(64) }, [row]), null);
  assert.equal(sourceFileForCard(card, { ...request, path: 'art/props/other.glb' }, [row]), null);
  assert.equal(sourceFileForCard(card, { ...request, role: 'rig' }, [row]), null);
  assert.equal(sourceFileForCard(card, request, [{ ...row, ref: 'card:changed' }]), null);
  assert.equal(sourceFileForCard(card, request, [{ ...row, ref: `card:${row.thing}/${row.sha}/not-a-slot` }]), null,
    'a source ref must use the canonical card id, full SHA and 16-hex slot');
  assert.equal(sourceFileForCard(card, request, [{ ...row, state: 'approved' }]), null);
  assert.equal(sourceFileForCard(card, { ...request, path: '../private.glb' }, [row]), null);
  const light = { ...row, sha: '', sha256: '', ref: '' };
  assert.equal(sourceFileForCard({ ...card, roles: { mesh: { source: [light] } } }, request, [row])?.ref, row.ref,
    'the overview can omit hashes; the exact detail response still pins the source');
});

test('ambiguous and mismatched project sources never fall back to another card file', () => {
  const row = sourceRow(), card = { thing: row.thing, kind: 'prop', roles: { mesh: { source: [row, { ...row, ref: 'card:duplicate' }] } } };
  const request = { thing: row.thing, role: 'mesh', root: 'product', path: 'art/props/cup.glb', sha256: row.sha256 };
  assert.equal(sourceFileForCard(card, request, [row]), null);
  assert.equal(sourceFileForCard({ ...card, roles: { mesh: { source: [row] } } }, { ...request, thing: 't-12345678' }, [row]), null);
  assert.equal(sourceFileForCard({ ...card, kind: 'character' }, request, [row]), null);
});

test('a character project source is allowed only for the explicit rig role', () => {
  const row = sourceRow('t-12345678', 'rig', 'product:art/characters/hero.glb'),
    card = { thing: row.thing, kind: 'character', roles: { rig: { source: [row] } } },
    request = { thing: row.thing, role: 'rig', root: 'product', path: 'art/characters/hero.glb', sha256: row.sha256 };
  assert.equal(sourceFileForCard(card, request, [row])?.role, 'rig');
  assert.equal(sourceFileForCard(card, { ...request, role: 'mesh' }, [row]), null);
});

const physics = (point = [0, 0, 0], mode = 'hand') => ({
  sha: 'a'.repeat(64), version: 3, ref: 'pack:t-abcdef01@3/prop.glb', size: [1.4, 0.5, 0.2], mass_kg: 0.8,
  grip: { point, axis: [1, 0, 0], flat: [0, 1, 0], width: 0.08, depth: 0.04, mode, fingers: ['thumb', 'index', 'middle'] },
});
const acceptedFile = () => ({ path: 'packages/t-abcdef01/v3/prop.glb', ref: 'pack:t-abcdef01@3/prop.glb', pack: {
  thing: 't-abcdef01', thing_kind: 'prop', role: 'mesh', state: 'acc', version: 3, sha256: 'a'.repeat(64),
} });

test('physics is applied only to the exact accepted mesh revision', () => {
  const file = acceptedFile(), card = { physics: physics() };
  assert.equal(propPhysicsForCard(card, file).state, 'accepted');
  assert.equal(propPhysicsForCard({}, file).state, 'missing');
  assert.equal(propPhysicsForCard({ physics: physics() }, { ...file, pack: { ...file.pack, version: 4 } }).state, 'stale');
  assert.equal(propPhysicsForCard({ physics: { ...physics(), mass_kg: NaN } }, file).state, 'invalid');
  assert.match(propGripProblem(physics(undefined, 'mouth'), { rig: { limbs: {} } }, 'R'), /ртом/);
});

test('confirmed source physics is used only for the exact source identity and version null', () => {
  const file = { root: 'product', state: 'source', thing: 'd-123456789012345678901234', source: 'data/prop/cup.json',
    ref: `card:d-123456789012345678901234/${'a'.repeat(64)}/${'b'.repeat(16)}`, sha256: 'a'.repeat(64) };
  const profile = { ...physics(), source: file.source, version: null, ref: file.ref };
  assert.equal(propPhysicsForCard({}, file, profile).state, 'accepted');
  assert.equal(propPhysicsForCard({}, { ...file, sha256: 'b'.repeat(64) }, profile).state, 'stale');
  assert.equal(propPhysicsForCard({}, { ...file, source: 'data/prop/other.json' }, profile).state, 'stale');
  assert.equal(propPhysicsForCard({}, file, { ...profile, version: 1 }).state, 'stale');
  assert.equal(propPhysicsForCard({}, file, { ...profile, ref: 'card:old' }).state, 'stale');
  assert.equal(propPhysicsForCard({}, { ...file, ref: 'card:old' }, { ...profile, ref: 'card:old' }).state, 'stale');
});

function performer() {
  const root = new T.Group(), bones = Array.from({ length: 6 }, () => new T.Bone());
  bones.forEach(bone => root.add(bone)); root.updateMatrixWorld(true);
  const limb = start => ({ upper: start, lower: start + 1, end: start + 2 });
  return {
    T, root, bones, height: 2, front: new T.Vector3(0, 0, 1), skinned: false, skin: new Map(),
    rig: { limbs: { armR: limb(0), armL: limb(3) }, fingers: { R: {}, L: {} } },
    rest: bones.map(b => ({ p: b.position.clone(), q: b.quaternion.clone(), s: b.scale.clone() })),
    restTurn: bones.map(b => b.quaternion.clone()),
    restWorld: [new T.Vector3(0, 0.5, 0), new T.Vector3(0, 0.75, 0), new T.Vector3(0, 1, 0),
      new T.Vector3(0.3, 0.5, 0), new T.Vector3(0.3, 0.75, 0), new T.Vector3(0.3, 1, 0)],
  };
}

function model() {
  const root = new T.Group();
  root.add(new T.Mesh(new T.BoxGeometry(1.4, 0.5, 0.2), new T.MeshBasicMaterial()));
  return root;
}

test('unprofiled props keep the trial-shape hold; two authored offsets anchor without rescaling', () => {
  const ordinary = holdThing(T, performer(), model(), 'R');
  assert.ok(ordinary.long > 0);

  const place = point => {
    const obj = model(), held = holdThing(T, performer(), obj, 'R', { grip: physics(point).grip });
    assert.ok(Math.abs(obj.getWorldScale(new T.Vector3()).x - 1) < 1e-8, 'accepted grip preserves GLB scale');
    assert.ok(Math.abs(obj.getWorldScale(new T.Vector3()).y - 1) < 1e-8);
    const worldPoint = obj.localToWorld(new T.Vector3(...point));
    assert.ok(worldPoint.distanceTo(held.hand.getWorldPosition(new T.Vector3())) < 1e-8, 'authored point stays at the lead hand');
    return { fit: obj.parent.position.clone(), held };
  };
  const centre = place([0, 0, 0]), offset = place([0.2, 0, 0]);
  assert.ok(centre.fit.distanceTo(offset.fit) > 0.1, 'grip offset changes the attachment transform');
  const bothModel = model(), bothPoint = [0.2, 0, 0];
  const both = holdThing(T, performer(), bothModel, 'R', { grip: physics(bothPoint, 'both').grip, both: true });
  assert.equal(both.both, true);
  assert.ok(Math.abs(bothModel.getWorldScale(new T.Vector3()).x - 1) < 1e-8, 'two-hand grip preserves GLB scale');
  assert.ok(bothModel.localToWorld(new T.Vector3(...bothPoint)).distanceTo(both.hand.getWorldPosition(new T.Vector3())) < 1e-8,
    'two-hand grip keeps the authored point on the lead hand');
});
