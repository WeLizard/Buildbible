// «Проверка модели» (extensions/mesh_check/ui/rules.mjs): what the page says of a model and what it sends.
import assert from 'node:assert/strict';
import test from 'node:test';

globalThis.window = globalThis;
await import('../src/buildbible/web/words.js');
const R = await import('../src/buildbible/extensions/mesh_check/ui/rules.mjs');

const SLOTS = [{ id: 'basecolor', label: 'Цвет', channel: true }, { id: 'normal', label: 'Нормали', channel: true }, { id: 'roughness', label: 'Шероховатость', channel: true, packed_by: 'orm', packed_channel: 'G' },
  { id: 'metallic', label: 'Металл', channel: true, packed_by: 'orm', packed_channel: 'B' }, { id: 'ao', label: 'Затенение', channel: true, packed_by: 'orm', packed_channel: 'R' }, { id: 'emissive', label: 'Свечение', channel: true },
  { id: 'orm', label: 'Упакованная ORM', packed: true }];
const said = text => text.replace(/\u00a0/g, ' ');
const textures = (slots = {}, covered = Object.keys(slots), files = []) => ({ files, slots, coverage: { covered, files: covered.length, total: 6 } });
const measured = more => ({ state: 'measured', faces: 100, triangles: 200, quads: 100, ngons: 0, vertices: 90, meshes: 1, materials: 1, images: 0, images_inside: 0, unapplied: [], unapplied_count: 0, ...more });
const model = (path, more = {}) => ({ path, name: path, format: path.split('.').pop(), bytes: 1000, measure: null, stale: false, textures: textures(), verdict: { state: 'none', text: '' }, scale: null, tier: null, ...more });
const verdict = (state, value, estimate = false) => ({ state, value, estimate, min: 50, max: 150 });
const DATA = { slots: SLOTS, roots: ['art'], rules: { path: 'config/budget.json', unit: 'квадов', counts: 'faces', tiers: [] }, objects: [
  { key: 'art/chair', name: 'Кресло', kind: 'prop', role: '', card: { size_m: [1, 1, 1] }, models: [
    model('art/chair/chair.glb', { measure: measured(), verdict: verdict('ok', 100), textures: textures({ basecolor: 'art/chair/c.png' }) }),
    model('art/chair/chair.blend', { measure: measured({ faces: 400 }), verdict: verdict('over', 400), scale: { off: true, ratio: 2, model_m: 2, card_m: 1 } }),
    model('art/chair/chair_old.fbx', { stale: true })] },
  { key: 'art/walk', name: 'walk', kind: '', role: '', card: null, models: [
    model('art/walk/walk.fbx', { measure: measured({ meshes: 0, faces: 0, triangles: 0 }) }), model('art/walk/broken.glb', { measure: { state: 'failed', reason: 'не читается' } }),
    model('art/walk/stone.obj', { measure: measured({ faces: 21, images_inside: 2 }), tier: { tier: null, why: 'нет карточки' } })] }] };
const [chair, walk] = DATA.objects;

test('every model has one state, and the tiles count them all', () => {
  assert.deepEqual(DATA.objects.flatMap(o => o.models.map(R.stateOf)), ['ok', 'over', 'unmeasured', 'empty', 'failed', 'none']);
  const tiles = Object.fromEntries(R.filtersOf(DATA).map(f => [f.id || 'all', f.count]));
  assert.deepEqual(tiles, { all: 6, ok: 1, over: 1, under: 0, scale: 1, unmeasured: 1, failed: 1, none: 1, empty: 1, bare: 1 });  // the changed one is not among those without maps: nobody has looked inside it
  assert.equal(R.waiting(DATA), 2);  // a changed one and the one that did not open
  assert.equal(R.stateWords(chair.models[2])[0], 'изменилась');
});

test('a tile that has nothing stands only when it is one of the first six or is pressed', () => {
  const one = { objects: [{ ...chair, models: [chair.models[0]] }] };
  assert.deepEqual(R.filtersOf(one).map(f => f.id), ['', 'ok', 'over', 'under', 'scale', 'unmeasured']);
  assert.ok(R.filtersOf(one, 'failed').some(f => f.id === 'failed' && f.count === 0));
});

test('the words of the search are looked for in the object and in the path, all of them', () => {
  assert.deepEqual(R.shownOf(DATA, '', 'крес blend').map(o => o.models.map(m => m.path)), [['art/chair/chair.blend']]);
  assert.deepEqual(R.shownOf(DATA, 'failed', '').map(o => o.name), ['walk']);
  assert.deepEqual(R.shownOf(DATA, 'ok', 'walk'), []);
});

test('an object with many models is folded, and the chosen one stays in sight', () => {
  const many = Array.from({ length: 12 }, (_, i) => model(`m${i}.glb`));
  assert.deepEqual([R.foldOf(many, false, 'm10.glb').shown.map(m => m.path).slice(-1), R.foldOf(many, false, 'm10.glb').hidden], [['m10.glb'], 5]);
  assert.equal(R.foldOf(many, true, '').hidden, 0);
  assert.equal(R.foldOf(many.slice(0, R.FOLD), false, '').hidden, 0);
});

test('the page opens with the last model, else with the one over the budget', () => {
  assert.equal(R.firstOf(DATA, 'art/walk/walk.fbx'), 'art/walk/walk.fbx');
  assert.equal(R.firstOf(DATA, 'gone.glb'), 'art/chair/chair.blend');
  assert.equal(R.firstOf({ objects: [] }, ''), '');
  assert.equal(R.findModel(DATA, 'gone.glb'), null);
});

test('the count is told in the unit of the rules, an estimate as such', () => {
  assert.equal(said(R.countOf({ ...chair.models[0], verdict: verdict('over', 14820, true) }, 'квадов')), '≈ 14 820 квадов');
  assert.equal(said(R.countOf(walk.models[2], 'квадов')), '21 полигон');
  assert.equal(R.countOf(walk.models[0], 'квадов'), '');
});

test('the line of the budget keeps its marks inside', () => {
  assert.deepEqual(R.gauge(verdict('ok', 75)), { fill: 50, min: 33.3, max: null });
  assert.deepEqual(R.gauge(verdict('over', 300)), { fill: 100, min: 16.7, max: 50 });
  assert.equal(R.gauge({ state: 'none' }), null);
});

test('the size against the card', () => {
  const at = ratio => said(R.scaleWords(chair, { scale: { off: true, ratio, model_m: ratio, card_m: 1 } })[1]);
  assert.deepEqual([at(2), at(1.44), at(100), at(.5), at(.2)], ['в 2 раза больше карточки: 2 м вместо 1 м', 'в 1,4 раза больше карточки: 1,44 м вместо 1 м', 'в 100 раз больше карточки: 100 м вместо 1 м',
    'в 2 раза меньше карточки: 50 см вместо 1 м', 'в 5 раз меньше карточки: 20 см вместо 1 м']);
  assert.deepEqual([R.scaleWords(chair, { scale: { off: false, ratio: 1 } }), R.scaleWords(walk, {})[1], R.scaleWords({ card: {} }, {})[1]], [['ok', 'габарит сходится'], 'без карточки', 'в карточке нет габарита']);
  assert.deepEqual([said(R.sizeWords([.42, .35, .58])), said(R.sizeWords([.42, .35, 1.8]))], ['42 × 35 × 58 см', '0,42 × 0,35 × 1,8 м']);
  // the box of the card is drawn only while the model beside it can still be seen
  assert.deepEqual([2, 100, .01].map(ratio => R.cardBox({ scale: { off: true, ratio } })), [.5, null, null]);
  assert.equal(R.cardBox({ scale: { off: false, ratio: 1.1 } }), null);
});

test('a file the window does not open is stood in for by one of the same name', () => {
  const object = { models: [model('a/hero.blend'), model('a/out/hero.glb'), model('a/hero.fbx'), model('a/other.glb')] };
  assert.equal(R.twinOf(object, object.models[0]).path, 'a/hero.fbx');  // the one that lies beside it first
  assert.equal(R.twinOf(object, object.models[3]).path, 'a/other.glb');
  assert.equal(R.twinOf({ models: object.models.slice(0, 2) }, object.models[0]).path, 'a/out/hero.glb');
  assert.equal(R.twinOf({ models: [object.models[0], object.models[3]] }, object.models[0]), null);
});

test('six maps: a file of its own, a channel of a packed one, a map inside the model', () => {
  const m = model('a.glb', { textures: textures({ basecolor: 'a_bc.png', orm: 'a_orm.png' }, ['ao', 'basecolor', 'metallic', 'roughness']) });
  const maps = R.mapsOf(m, SLOTS, { emission: [64, 64], basecolor: [64, 64] });
  assert.deepEqual(maps.map(x => [x.id, x.path, x.part, x.inside]), [['basecolor', 'a_bc.png', '', true], ['normal', '', '', false], ['roughness', 'a_orm.png', 'G', false], ['metallic', 'a_orm.png', 'B', false], ['ao', 'a_orm.png', 'R', false], ['emissive', '', '', true]]);
  assert.deepEqual(R.mapWords(m).slice(0, 2), ['some', 'карты 4/6']);
  assert.deepEqual(R.mapWords(walk.models[2]).slice(0, 2), ['some', 'карты внутри']);
  // the model wears its own map even when a file lies beside it, so that is what the tile names first
  assert.deepEqual([maps[0], maps[1], maps[2], maps[5]].map(x => R.placeOf(x)), ['внутри модели; рядом a_bc.png', 'нет', 'канал G, a_orm.png', 'внутри модели']);
  assert.equal(R.placeOf(maps[5], 'в a.glb'), 'в a.glb');
});

test('which way the relief is read is said by the server, by the name of the file', () => {
  const at = directx => R.wornOf(model('a.glb', { textures: textures({ normal: 'tex/WoodNormalDX.png', emissive: 'a_e.png' }, undefined, [{ path: 'tex/WoodNormalDX.png', directx }]) }));
  assert.deepEqual(at(true), { files: { normal: 'tex/WoodNormalDX.png', emission: 'a_e.png' }, down: true });
  assert.equal(at(false).down, false);
});

test('the window is opened anew when the model or a picture it wears was written anew', () => {
  const at = (stamp, picture, other = '1') => R.standsAs({ path: 'a.glb', stamp }, model('a.glb', { textures: textures({ basecolor: 'a_bc.png' }, undefined, [{ path: 'a_bc.png', stamp: picture }, { path: 'a_note.png', stamp: other }]) }));
  assert.equal(new Set([at('1', '1'), at('2', '1'), at('1', '2')]).size, 3);
  assert.equal(at('1', '1'), at('1', '1', '2'));  // a picture that is not worn changes nothing
});

test('the size of the model and of its card stand among the numbers', () => {
  const rows = Object.fromEntries(R.factsOf(chair, { measure: measured({ dimensions: [.5, .5, .8] }) }));
  assert.deepEqual([rows['Габарит модели'], said(rows['Габарит в карточке'])], ['50 × 50 × 80 см', '1 × 1 × 1 м']);
  assert.ok(!('Габарит в карточке' in Object.fromEntries(R.factsOf(walk, { measure: measured({ dimensions: null }) }))));
});

test('of the other pictures it is told what they are', () => {
  const m = model('a.glb', { textures: textures({}, [], [{ name: 'a_bc.png', slot: 'basecolor', confidence: 'exact', warnings: [] }, { name: 'a_height.png', slot: null, confidence: 'none', note: 'Высота', warnings: [] },
    { name: 'a_normal_dx.png', slot: 'normal', confidence: 'exact', warnings: ['Нормали DirectX'] }, { name: 'a_x.png', slot: null, confidence: 'ambiguous', candidates: ['ao', 'metallic'], warnings: [] }, { name: 'a.png', slot: null, confidence: 'none', warnings: [] }]) });
  assert.deepEqual(R.otherFiles(m, SLOTS), [['a_height.png', 'Высота'], ['a_normal_dx.png', 'Нормали. Нормали DirectX'], ['a_x.png', 'непонятно: Затенение или Металл'], ['a.png', 'по имени непонятно, что это']]);
});

test('an empty field of the settings is «find it», and a choice for a kind that is not seen now is kept', () => {
  const was = { rules: 'x.json', roots: '', card_name: 'a.json', kinds: { prop: '', hero: 'npc' } };
  assert.deepEqual(R.settingsOf({ rules: ' ', roots: 'art/a\n\n art/b ', card_name: '', kinds: { prop: 'size', hero: '' } }, was, { hero: 'npc', old: 'prop_small' }),
    { rules: null, roots: ['art/a', 'art/b'], card_name: null, kinds: { old: 'prop_small', prop: 'size' } });
});

test('only what was changed in the settings is sent', () => {
  const was = { rules: 'gone.json', roots: 'gone', card_name: '', kinds: { prop: '' } };
  assert.deepEqual(R.settingsOf({ ...was, kinds: { prop: 'size' } }, was, {}), { kinds: { prop: 'size' } });
  assert.deepEqual(R.settingsOf({ ...was }, was, {}), {});
});

test('what is worth knowing of a model is told in words', () => {
  const all = R.remarksOf(chair, { ...chair.models[1], stale: true, format: 'glb', verdict: verdict('over', 400, true), measure: measured({ unapplied: ['Куб'], unapplied_count: 3 }) }).map(said);
  assert.equal(all.length, 3);
  assert.match(all[1], /примерный/);
  assert.match(all[2], /Куб и ещё 2\./);
  assert.deepEqual([R.chipOf(DATA), R.chipOf({ rules: { path: null } }), said(R.megabytes(52 * 1048576)), said(R.megabytes(1.5 * 1048576)), R.megabytes(200)], ['budget.json • полигоны', 'правил бюджета нет', '52 МБ', '1,5 МБ', '1 КБ']);
});


test('a mesh check accepts only the exact card source or current accepted package target', () => {
  const request = { card: 'd-0123456789abcdef01234567', path: 'product:props/chair.glb', sha256: 'a'.repeat(64), role: 'mesh' };
  const source = { thing: request.card, path: 'props/chair.glb', root: 'product', sha256: request.sha256, role: 'mesh' };
  assert.deepEqual(R.openedCardModel(request, source), { root: 'product', path: source.path, source: true });
  assert.equal(R.openedCardModel(request, { ...source, path: 'props/other.glb' }), null);
  assert.equal(R.openedCardModel(request, { ...source, sha256: 'b'.repeat(64) }), null);
  assert.equal(R.openedCardModel(request, { ...source, path: '../chair.glb' }), null);
  assert.deepEqual(R.openedCardModel({ ...request, path: 'companion:packages/t-abcdef01/v2/chair.glb' },
    { thing: 'd-0123456789abcdef01234567', path: 'packages/t-abcdef01/v2/chair.glb', sha256: request.sha256, role: 'mesh' }),
  { root: 'companion', path: 'packages/t-abcdef01/v2/chair.glb', source: false });
});
