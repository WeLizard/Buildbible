// How a movement begins on the animation bench: the body, the ways open to it, the list of instruments, the atlas, a recording of oneself.
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';

const UI = new URL('../src/buildbible/extensions/motion_studio/ui/', import.meta.url);
const { BODIES, bodyOf, isCreature, unasked } = await import(new URL('bench/who.mjs', UI));
const { waysFor } = await import(new URL('bench/start.mjs', UI));
const { shelves } = await import(new URL('bench/toolbox.mjs', UI));
const { lookUp, wordsOf } = await import(new URL('bench/atlas.mjs', UI));
const { recordType } = await import(new URL('bench/record.mjs', UI));
const { Performer } = await import(new URL('bench/performer.mjs', UI));
const { frozenParts, stillClip } = await import(new URL('bench/take.mjs', UI));

test('every body has a picture and a figure that lies in the program', () => {
  for (const b of BODIES) {
    assert.ok(existsSync(new URL(`bodies/${b.id}.webp`, UI)), b.id);
    if (b.figure) assert.ok(existsSync(new URL(`figures/${b.figure}.glb`, UI)), b.figure);
    assert.ok(b.name && bodyOf(b.id) === b);
  }
});

test('a character marked as a creature long ago is asked what body he has', () => {
  assert.deepEqual(['human', 'quad', 'animal', ''].map(unasked), [false, false, true, true]);
  assert.equal(bodyOf('animal').title, 'Существо');
  assert.deepEqual(['human', 'upright', 'quad', 'animal', ''].map(isCreature), [false, false, true, true, false]);
});

test('a human may record himself, a beast is not offered it; what is not set up says so', () => {
  const now = { film: true, camera: true, atlas: 12, library: 3, words: true, recipesOff: { gait: '', ajian: '' } };
  const ids = kind => waysFor(kind, now).map(w => w.id);
  assert.deepEqual(ids('human'), ['film', 'camera', 'words', 'gait', 'ajian', 'atlas', 'ready', 'hands']);
  assert.deepEqual(ids('upright'), ids('human'));  // a beast built like a human is moved like one
  assert.deepEqual(ids('quad'), ['film', 'words', 'atlas', 'ready', 'hands']);
  const bare = waysFor('human', {});
  assert.deepEqual(bare.filter(w => w.off).map(w => w.id), ['film', 'camera', 'words', 'gait', 'ajian']);  // the hands and a ready file need nothing
  assert.deepEqual(waysFor('quad', {}).filter(w => w.off).map(w => w.id), ['words']);  // a beast's film is read by an outside program
  assert.match(waysFor('quad', {})[0].about, /ведёт агент/);
  assert.match(waysFor('quad', { film: true })[0].about, /программа снимет шаг, бег/);  // or by an engine that is set up here
});

test('the list of instruments goes by the body, what was not taken stands apart', () => {
  const groups = [{ id: 'a', tools: [{ id: 'x', state: 'ready', bodies: ['human'] }, { id: 'y', state: 'off' }] }, { id: 'b', tools: [{ id: 'z', state: 'no' }] }];
  const human = shelves(groups, 'human'), quad = shelves(groups, 'quad');
  assert.deepEqual(human.groups.map(g => g.tools.map(t => t.id)), [['x', 'y']]);
  assert.deepEqual(quad.groups.map(g => g.tools.map(t => t.id)), [['y']]);
  assert.deepEqual([human.ready, quad.ready, human.left.map(t => t.id)], [1, 0, ['z']]);
});

test('each instrument is named once and says what it gives or why it is not here', () => {
  const { groups } = JSON.parse(readFileSync(new URL('../pack/toolbox.json', UI), 'utf8'));
  const ids = groups.flatMap(g => g.tools.map(t => t.id));
  assert.equal(new Set(ids).size, ids.length);
  for (const t of groups.flatMap(g => g.tools)) assert.ok(t.title && (t.gives || t.later || t.no), t.id);
});

test('the atlas is looked through by all the words, the parts of a card too', () => {
  const step = { title: 'Шаг', about: 'Обычный шаг', parts: [{ title: 'Шаг назад', about: '', parts: [] }] }, sit = { title: 'Сесть', about: 'На стул', parts: [] };
  const book = { sections: [{ id: 's1', cards: [step] }, { id: 's2', cards: [sit] }] };
  assert.deepEqual(lookUp(book, 's2', '').map(c => c.title), ['Сесть']);
  assert.deepEqual(lookUp(book, 's2', 'шаг').map(c => c.title), ['Шаг', 'Шаг назад']);
  assert.deepEqual(lookUp(book, 's1', 'шаг назад').map(c => c.title), ['Шаг назад']);
  assert.deepEqual([wordsOf(step), wordsOf(sit), wordsOf({ title: 'Шаг', about: 'шаг' }), wordsOf({ title: 'Шаг', about: '' })], ['Шаг. Обычный шаг', 'Сесть. На стул', 'Шаг', 'Шаг']);
});

test('a recording takes the first kind this browser can write', () => {
  assert.match(recordType(() => true), /^video\/mp4/);
  assert.match(recordType(t => t.startsWith('video/webm')), /^video\/webm/);
  assert.equal(recordType(() => false), '');
});

test('a movement made by hand begins with the figure standing as it is', () => {
  const root = new THREE.Group(), hips = new THREE.Bone(), arm = new THREE.Bone();
  Object.assign(hips, { name: 'Hips' }); Object.assign(arm, { name: 'LeftArm' });
  hips.position.set(0, 1, 0); arm.position.set(0.2, 0.5, 0); arm.rotation.z = 0.4;
  root.add(hips); hips.add(arm); root.updateMatrixWorld(true);
  const p = new Performer(THREE, root), clip = stillClip(THREE, p, 'a01', 2);
  assert.equal(clip.duration, 2);
  assert.ok(clip.tracks.every(t => t.times.length === 2));
  const turn = clip.tracks.find(t => t.name === 'LeftArm.quaternion').values;
  assert.deepEqual([...turn.slice(0, 4)], [...turn.slice(4)]);
  assert.ok(Math.abs(turn[2] - Math.sin(0.2)) < 1e-6);
});

test('a tail left frozen by a movement is told of, one that moves or was switched is not', () => {
  const root = new THREE.Group(), bone = (name, parent, x, y, z) => { const b = new THREE.Bone(); b.name = name; b.position.set(x, y, z); parent.add(b); return b; };
  const hips = bone('Hips', root, 0, 1, 0), tail = bone('Tail1', hips, 0, 0, -0.1);
  bone('Tail2', tail, 0, 0, -0.2); bone('LeftArm', hips, 0.2, 0.5, 0);
  root.updateMatrixWorld(true);
  const perf = new Performer(THREE, root), turned = (name, z) => new THREE.QuaternionKeyframeTrack(`${name}.quaternion`, [0, 1], [0, 0, 0, 1, 0, 0, Math.sin(z / 2), Math.cos(z / 2)]);
  const told = (tracks, doc = {}) => frozenParts({ perf, sources: { base: perf.source(new THREE.AnimationClip('a', 1, tracks)) }, doc: { layers: [], ...doc } }).map(p => p.id);
  const wave = turned('LeftArm', 0.5), layer = name => ({ bones: { [name]: {} } });
  assert.deepEqual(told([wave]), ['tail']);
  assert.deepEqual(told([wave, turned('Tail1', 0)]), ['tail']);  // a track that only holds the pose moves nothing
  assert.deepEqual(told([wave, turned('Tail2', 0.3)]), []);
  assert.deepEqual(told([wave], { layers: [layer('Tail1')] }), []);
  assert.deepEqual(told([wave], { physics: { chains: { tail: { on: false } } } }), []);  // switched off by hand: his word
  assert.deepEqual(told([wave], { autos: { 'sway:tail': { on: true } } }), []);
  assert.deepEqual([told([turned('LeftArm', 0)]), told([turned('LeftArm', 0)], { layers: [layer('LeftArm')] })], [[], ['tail']]);
  assert.deepEqual(frozenParts({ perf, sources: { base: null }, doc: { layers: [] } }), []);
});
