// The bench and the cards of things: the lists of the bench take files of packages, and a clip tells what it is made from.
import test from 'node:test';
import assert from 'node:assert/strict';
import { madeFrom, packModels, titleOf, wordsOf } from '../src/buildbible/extensions/motion_studio/ui/bench/things.mjs';
import { propFileForCard, propFiles } from '../src/buildbible/extensions/motion_studio/ui/bench/props.mjs';

const row = more => ({ kind: 'model', role: 'rig', title: 'Модель со скелетом', label: '', name: 'Сторож', version: 3, state: 'approved', thing: 't-1', thing_kind: 'character',
  file: 'storozh_rig.glb', path: 'companion:packages/t-1/v3/storozh_rig.glb', ...more });

test('files of packages stand among the models with the words of the card', () => {
  const [rig, ...rest] = packModels([row(), row({ kind: 'image', role: 'maps.basecolor' })]);
  assert.equal(rest.length, 0);
  assert.deepEqual([rig.source, rig.path, rig.name], ['companion', 'packages/t-1/v3/storozh_rig.glb', 'storozh_rig.glb']);
  assert.equal(titleOf(rig), 'Сторож · Модель со скелетом, посылка 3');
  assert.equal(wordsOf(row({ role: 'clip', title: 'Движение', label: 'бег', state: 'waiting' })), 'Движение «бег», посылка 3, ждёт решения');
  assert.equal(titleOf({ name: 'cat.glb', path: 'art/cat/cat.glb' }), 'cat.glb (art/cat)');
  assert.equal(titleOf({ name: 'cat.glb', path: `assets/cat-mesh/revs/0cfe76${'a1'.repeat(29)}/cat.glb` }), 'cat.glb (assets/cat-mesh, версия 0cfe76)');
  assert.deepEqual(packModels(undefined), []);
});

test('an object from its card can be held in a hand under its own name, a character cannot', () => {
  const list = propFiles(packModels([row(), row({ role: 'mesh' }), row({ role: 'mesh', thing: 't-2', thing_kind: 'prop', name: 'Зонт', path: 'companion:packages/t-2/v1/zont.glb', file: 'zont.glb' })]));
  assert.deepEqual(list.map(p => [p.title, p.path]), [['Зонт', 'packages/t-2/v1/zont.glb']]);
});

test('opening a prop card selects one approved exact mesh revision and rejects guesses', () => {
  const rows = [
    row({ thing: 'prop-1', thing_kind: 'prop', role: 'mesh', state: 'acc', sha256: 'a'.repeat(64), path: 'companion:packages/prop-1/v2/cup.glb', file: 'cup.glb' }),
    row({ thing: 'prop-2', thing_kind: 'prop', role: 'mesh', state: 'candidate', sha256: 'b'.repeat(64), path: 'companion:packages/prop-2/v3/cup.glb', file: 'cup.glb' }),
  ];
  const files = packModels(rows);
  const request = { thing: 'prop-1', role: 'mesh', root: 'companion', path: 'packages/prop-1/v2/cup.glb', sha256: 'a'.repeat(64) };
  assert.equal(propFileForCard(files, request)?.pack.thing, 'prop-1');
  assert.equal(propFileForCard(files, { ...request, sha256: 'c'.repeat(64) }), null);
  assert.equal(propFileForCard(files, { ...request, path: 'packages/prop-1/v1/cup.glb' }), null);
  assert.equal(propFileForCard(files, { ...request, role: 'clip' }), null);
  assert.equal(propFileForCard(files, { thing: 'prop-2' }), null);
  assert.equal(propFileForCard(files, { ...request, root: 'product' }), null);
});

test('opening a prop card without revision metadata needs one accepted mesh', () => {
  const one = packModels([row({ thing: 'prop-1', thing_kind: 'prop', role: 'mesh', state: 'acc', path: 'companion:packages/prop-1/v2/cup.glb', file: 'cup.glb' })]);
  assert.equal(propFileForCard(one, { thing: 'prop-1' })?.path, 'packages/prop-1/v2/cup.glb');
  const two = packModels([row({ thing: 'prop-1', thing_kind: 'prop', role: 'mesh', state: 'acc', version: 3, path: 'companion:packages/prop-1/v3/cup.glb', file: 'cup.glb' }),
    row({ thing: 'prop-1', thing_kind: 'prop', role: 'mesh', state: 'acc', version: 4, path: 'companion:packages/prop-1/v4/cup.glb', file: 'cup.glb' })]);
  assert.equal(propFileForCard(two, { thing: 'prop-1' }), null);
  const sameVersion = packModels([row({ thing: 'prop-1', thing_kind: 'prop', role: 'mesh', state: 'acc', path: 'companion:packages/prop-1/v3/cup.glb', file: 'cup.glb' }),
    row({ thing: 'prop-1', thing_kind: 'prop', role: 'mesh', state: 'acc', path: 'companion:packages/prop-1/v3/cup-side.glb', file: 'cup-side.glb' })]);
  assert.equal(propFileForCard(sameVersion, { thing: 'prop-1' }), null);
});

test('a clip names everything it is made from once, and only what the Studio can answer for', () => {
  const kept = { root: 'companion', path: 'assets/clip-a/revs/abc/clip.glb' }, own = { root: 'product', path: 'art/hero.glb' };
  assert.deepEqual(madeFrom({ character: own, base: { ...kept, clip: 'walk' }, strips: [{ src: { ...own, clip: 'wave' } }, { src: { root: 'companion', path: 'jobs/j-1/out/motion.glb' } }, { src: { root: 'figures', path: 'man.glb' } }, { src: { root: 'downloads', path: 'x.glb' } }] }),
    ['product:art/hero.glb', 'companion:assets/clip-a/revs/abc/clip.glb', 'companion:jobs/j-1/out/motion.glb']);
  assert.deepEqual(madeFrom({ character: null, base: null, strips: [] }), []);
});
