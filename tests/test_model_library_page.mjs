// «Модели» (extensions/model_library/ui/rules.mjs): which cards are shown, in what words, and which file of a card is meant.
import assert from 'node:assert/strict';
import test from 'node:test';

const R = await import('../src/buildbible/extensions/model_library/ui/rules.mjs');
const said = text => text.replace(/\u00a0/g, ' ');
const file = (path, more = {}) => ({ path, size: 1000, time: 100, ...more });
const version = (place, files, more = {}) => ({ place, number: '', time: 100, files: files.map(f => (typeof f === 'string' ? file(f) : f)), ...more });
const card = (name, versions, more = {}) => ({ key: name, name, path: versions[0].files[0].path, group: 'free', thing: null, origin: '', states: [], time: 100, size: 1000, clips: 0, versions, ...more });
const cat = card('cat', [version('work', ['art/cat/cat_v2.glb', 'art/cat/cat_v2.blend'], { number: '2', time: 300 }), version('engine', ['Game/cat.fbx'], { same: false, time: 200 }), version('work', ['art/cat/cat_v1.glb'], { number: '1' }), version('old', ['archive/cat.glb'])],
  { group: 'character', thing: { name: 'Кот', kind: 'Персонаж' }, states: ['game', 'behind', 'fresh'] });
const DATA = { groups: [{ id: 'character', title: 'Персонаж', count: 1 }, { id: 'packs', title: 'Готовые наборы', count: 1 }], cards: [cat, card('tree', [version('engine', ['Game/Pack/tree.fbx'])], { group: 'packs', states: ['pack'] })] };

test('a card is found by its thing, by a word of any of its files and by several words at once', () => {
  const names = asked => R.shownOf(DATA, asked).map(c => c.name);
  assert.deepEqual(names({}), ['cat', 'tree']);
  assert.deepEqual(names({ query: 'КОТ  персонаж' }), ['cat']);
  assert.deepEqual(names({ query: 'archive' }), ['cat']);
  assert.deepEqual(names({ query: 'кот pack' }), []);
  assert.deepEqual([names({ group: 'packs' }), names({ state: 'game' }), names({ group: 'packs', state: 'game' })], [['tree'], ['cat'], []]);
  assert.deepEqual(R.shownOf(null, {}), []);
});

test('the filters count what is met, and the pressed one never disappears', () => {
  assert.deepEqual(R.groupsOf(DATA).map(g => [g[0], g[2]]), [['', 2], ['character', 1], ['packs', 1]]);
  assert.deepEqual(R.statesOf(DATA).map(s => [s[0], s[2]]), [['behind', 1], ['game', 1], ['pack', 1], ['fresh', 1]]);
  assert.deepEqual(R.statesOf(DATA, 'packs', 'game').map(s => [s[0], s[2]]), [['game', 0], ['pack', 1]]);
});

test('a list read before the cards of things does not take the place of one that knows them', () => {
  const full = { things: true }, early = { later: true, things: false };
  assert.equal(R.poorer(early, full), true);
  assert.deepEqual([[early, null], [early, { things: false }], [{ later: true, things: true }, full], [{ later: false, things: false }, full]].map(p => R.poorer(...p)), [false, false, false, false]);
});

test('a card says the two most important things and whose the model is', () => {
  assert.deepEqual(R.badgesOf(cat).map(b => b[0]), ['в игре старее', 'в игре']);
  assert.equal(R.numberOf(cat.versions[0]), 'v2');
  const [owner, about, n] = R.linesOf(cat);
  assert.equal(owner, 'Кот, Персонаж'); assert.ok(about.startsWith('GLB BLEND • 1 КБ • ')); assert.equal(n, 'Версий: 4');
  assert.equal(R.linesOf(DATA.cards[1])[0], 'Game/Pack'); assert.equal(R.linesOf(card('x', [version('work', ['x.glb'])]))[0], 'в корне проекта');
  assert.equal(said(R.sizeOf(2.5 * 1048576)), '2,5 МБ');
});

test('the versions are named by what they are', () => {
  assert.deepEqual(cat.versions.map((_, at) => R.versionWords(cat, at).slice(0, 2)), [['v2', 'свежая'], ['В движке', 'старее исходника'], ['v1', ''], ['Старая копия', '']]);
  const later = card('later', [cat.versions[0], version('engine', ['Game/cat.fbx'], { same: false, time: 900 })]);
  assert.deepEqual(R.versionWords(later, 1), ['В движке', 'отличается, вынесена позже', 'good']);
  assert.deepEqual(R.versionWords(DATA.cards[1], 0).slice(0, 2), ['Только в движке', '']);
});

test('the file in the window, the file for the editor and the version a path belongs to', () => {
  const fresh = cat.versions[0], blend = fresh.files[1];
  assert.equal(R.fileOf(fresh).path, 'art/cat/cat_v2.glb'); assert.equal(R.fileOf(fresh, blend.path), blend); assert.equal(R.fileOf(fresh, 'gone.glb').path, 'art/cat/cat_v2.glb');
  assert.equal(R.twinOf(fresh, blend).path, 'art/cat/cat_v2.glb'); assert.equal(R.twinOf(version('work', ['a.blend']), file('a.blend')), null);
  const editor = { opens: ['.blend', '.glb'] };
  assert.equal(R.sourceOf(fresh, fresh.files[0], editor), blend, 'its own scene goes first');
  assert.equal(R.sourceOf(cat.versions[1], cat.versions[1].files[0], editor), null);
  const found = R.whereIs(DATA, 'art/cat/cat_v1.glb'); assert.deepEqual([found.card.name, found.at], ['cat', 2]); assert.equal(R.whereIs(DATA, 'no.glb'), null);
});

test('a kept file goes only to the tools that take one, and the page never offers itself', () => {
  const tools = [{ id: 'a' }, { id: 'models', opens_kept: true }, { id: 'b', opens_kept: false }], names = (root, path) => R.toolsFor(tools, root, path).map(t => t.id);
  assert.deepEqual([names('product', 'a.glb'), names('companion', 'a.glb'), names('product', 'a.blend')], [['a', 'b'], ['a'], []]);
});

test('a picture is taken of a light file that has none yet', () => {
  assert.ok(R.pictured(file('a.glb'))); assert.ok(!R.pictured(file('a.glb', { has: true }))); assert.ok(!R.pictured(file('a.blend')));
  assert.ok(!R.pictured(file('a.fbx', { size: 20 * 1048576 }))); assert.ok(R.pictured(file('a.glb', { size: 20 * 1048576 })));
  assert.equal(R.pictureOf(cat).path, cat.path);
  assert.deepEqual([said(R.countWords(1200, 1200)), said(R.countWords(5, 1200))], ['Моделей: 1 200', '5 из 1 200']);
});
