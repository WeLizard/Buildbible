// The page «Модель по картинке» without a browser: requests of the four steps, the cuts of a sheet, names of the results;
// and the parts of the kit it shares with the other tools.
import assert from 'node:assert/strict';
import test from 'node:test';

import * as R from '../src/buildbible/extensions/image3d_studio/ui/rules.mjs';
import { factsOf, trianglesOf } from '../src/buildbible/web/kit/model.mjs';
import { enginesOf } from '../src/buildbible/web/kit/work.mjs';

const operation = { params: { properties: {
  engine: { enum: ['home', 'club', 'shop'], enum_titles: { home: 'Рисовальщик 9 (программа на этом ПК)', club: 'Клуб (подписка на сервис)', shop: 'Лавка (платно, по ключу)' }, enum_about: { home: 'Бесплатно' }, enum_paid: { shop: 'около $1' }, enum_idle: { club: ['seed'] }, enum_english: ['home'] },
  view: { enum: ['как в описании', 'спереди (фас)', 'три вида в ряд', 'снизу'] },
  size: { enum: ['1024x1024 квадрат', '832x1216 вертикальный', '1536x864 три вида в ряд', '512x512'] } } } };

test('an engine is told by short words, its place and its price', () => {
  const [home, club, shop] = enginesOf(operation);
  assert.deepEqual([home.name, home.where, home.english, home.price], ['Рисовальщик 9', 'ПК', true, '']);
  assert.deepEqual([club.where, club.idle, club.english], ['подписка', ['seed'], false]);
  assert.deepEqual([shop.where, shop.price], ['платно', 'около $1']);
  assert.deepEqual(enginesOf(null), []);
});

test('views come in the order a person takes them, the frame follows the view', () => {
  assert.deepEqual(R.viewsOf(operation), [['три вида в ряд', '3 вида'], ['спереди (фас)', 'Фас'], ['как в описании', 'По описанию'], ['снизу', 'снизу']], 'a view unknown here is still offered');
  const sizes = R.sizesOf(operation);
  assert.deepEqual(sizes.map(s => s[1]), ['Квадрат', 'Вертикальный', 'Лист 3 видов', '512x512']);
  assert.equal(sizes[0][3], '1024 × 1024');
  const ids = sizes.map(s => s[0]);
  assert.deepEqual(['три вида в ряд', 'спереди (фас)', 'как в описании'].map(v => R.sizeFor(v, ids)), ['1536x864 три вида в ряд', '832x1216 вертикальный', '1024x1024 квадрат']);
  assert.equal(R.sizeFor('снизу', ['8x8 особый']), '8x8 особый');
});

test('a request holds only what the engine reads', () => {
  const form = { prompt: ' кот ', view: 'спереди (фас)', size: '832x1216 вертикальный', seed: 7, faces: 3000, texture: true }, [home, club] = enginesOf(operation);
  assert.deepEqual(R.pictureOrder(form, home), { engine: 'home', prompt: 'кот', view: 'спереди (фас)', size: '832x1216 вертикальный', seed: 7 });
  assert.equal('seed' in R.pictureOrder(form, club), false);
  assert.deepEqual(R.modelOrder(form, { id: 'x', idle: ['faces', 'texture'] }), { engine: 'x', seed: 7 });
  assert.match(R.pictureRefusal({ prompt: ' к ' }), /Опишите/);
  assert.deepEqual(['7.4', '-3', 'x', '99999999999'].map(R.seedOf), [7, 0, 0, 2147483647]);
  assert.deepEqual([4, 5200, 90000].map(n => R.FACES[R.nearFaces(n)]), [500, 5000, 50000]);
});

test('the same request to the same engine is known: the answer would be the same', () => {
  const params = { engine: 'home', prompt: 'кот', seed: 1 }, job = (id, more) => ({ id, operation: R.PICTURE, status: 'preview', params, inputs: {}, ...more });
  assert.equal(R.sameJob([job('a')], R.PICTURE, params, {}).id, 'a');
  assert.equal(R.sameJob([job('a')], R.PICTURE, { ...params, seed: 2 }, {}), null);
  assert.equal(R.sameJob([job('a')], R.PICTURE, params, { image: 'aa' }), null, 'with a look to keep it is another picture');
  assert.equal(R.sameJob([job('a', { inputs: { image: { sha: 'aa' } } })], R.PICTURE, params, { image: 'aa' }).id, 'a');
  assert.equal(R.sameJob([job('a', { status: 'failed' })], R.PICTURE, params, {}), null);
  assert.equal(R.sameJob([job('a', { params: { engine: 'club' } })], R.PICTURE, { engine: 'club' }, {}), null, 'an engine without a number makes something new every time');
});

test('the cuts stay in order and inside the sheet', () => {
  assert.deepEqual(R.thirds(1536), [512, 1024]);
  assert.deepEqual(R.moveCut([512, 1024], 0, 600.4, 1536), [600, 1024]);
  assert.deepEqual(R.moveCut([512, 1024], 0, 1500, 1536), [993, 1024], 'it does not pass its neighbour');
  assert.deepEqual(R.moveCut([512, 1024], 1, 9000, 1536), [512, 1505]);
  assert.deepEqual(R.moveCut([512, 1024], 0, -5, 1536), [31, 1024]);
});

test('a sheet is cut by itself, by two lines or by three outlines', () => {
  const box = R.boxOf([10, 10], [110, 210]), areas = { front: box, side: box };
  assert.deepEqual(R.splitOrder({ how: 'lines', cuts: null, areas: {} }), {}, 'the operation finds the lines');
  assert.deepEqual(R.splitOrder({ how: 'lines', cuts: [500, 1000], areas }), { cuts: '500,1000' });
  assert.equal(R.splitRefusal({ how: 'areas', areas }), 'Обведите ещё: спина');
  assert.equal(R.splitRefusal({ how: 'lines', areas: {} }), '');
  assert.deepEqual(JSON.parse(R.splitOrder({ how: 'areas', areas: { ...areas, back: box } }).regions).back, box);
  assert.ok(R.holds(box, 1536) && !R.holds(R.boxOf([5, 5], [6, 6]), 1536) && !R.holds([[1, 1]], 1536));
  const round = Array.from({ length: 20000 }, (_, i) => [Math.cos(i / 3183) * 5000, Math.sin(i / 3183) * 5000]);
  assert.ok(R.thin(round).length <= 3000, 'the operation takes up to 4000 points');
});

test('how a sheet was cut is told by its report', () => {
  const report = { auto: true, cuts: [200, 400], canvas: [600, 800], alpha: true };
  assert.equal(R.splitSaid(report), 'Линии нашлись сами. Холст 600 × 800.');
  assert.match(R.splitSaid({ ...report, auto: false, alpha: false }, {}), /на трети.*прозрачности в ней нет/);
  assert.match(R.splitSaid(report, { cuts: '1,2' }), /По вашим линиям/);
  // the list of jobs leaves long parameters out: that it was cut by outlines is known from the report
  assert.match(R.splitSaid({ ...report, auto: false, cuts: null }, {}), /По вашим областям/);
  assert.equal(R.splitSaid(null), '');
});

test('results are called by the words of the person, whatever way they have gone', () => {
  const out = file => ({ file, sha: file }), picture = { id: 'p', operation: R.PICTURE, status: 'preview', at: '1', params: { prompt: 'рыжий кот', view: R.SHEET }, inputs: {}, outputs: { picture: out('out/picture.png') } };
  const split = { id: 's', operation: R.SPLIT, status: 'preview', at: '2', params: {}, inputs: { image: { job: 'p', output: 'picture', sha: 'out/picture.png' } }, outputs: { front: out('out/front.png'), side: out('out/side.png'), back: out('out/back.png'), report: out('out/report.json') } };
  const model = { id: 'm', operation: R.MODEL, status: 'preview', at: '3', params: {}, inputs: { image: { job: 's', output: 'front', sha: 'out/front.png' } }, outputs: { model: out('out/model.glb') } };
  const old = { id: 'o', operation: R.MODEL, status: 'preview', at: '0', params: {}, inputs: { image: { asset: 'cat', sha: 'old' } }, outputs: { model: out('out/model.glb') } };
  const jobs = [model, split, picture, old, { id: 'x', operation: 'other', status: 'preview' }, { ...picture, id: 'f', status: 'failed' }];
  assert.deepEqual([R.titleOf(picture), R.titleOf(split, 'front', jobs), R.titleOf(split, '', jobs), R.titleOf(model, 'model', jobs)], ['3 вида: рыжий кот', 'Фас: рыжий кот', 'Три вида: рыжий кот', '3D-модель: рыжий кот']);
  assert.equal(R.nameOf(split, 'back', jobs), 'рыжий кот-back');
  const assets = [{ asset: 'cat', sha: 'new', file: 'assets/cat/2.png' }];
  assert.deepEqual(R.madeHere(jobs, assets).map(m => [m.job.id, m.step, m.picture]), [['m', 'model', 'jobs/s/out/front.png'], ['s', 'split', 'jobs/s/out/front.png'], ['p', 'picture', 'jobs/p/out/picture.png'], ['o', 'model', '']], 'the picture an old model was made of is gone: it has only a sign');
  assert.deepEqual(R.givenTo(split, 'image', jobs, assets), { title: '3 вида: рыжий кот', path: 'jobs/p/out/picture.png', sha: 'out/picture.png', ref: 'job:p/picture@out/picture.png' });
  assert.equal(R.givenTo(picture, 'image', jobs, assets), null);
});

test('a model is told by its triangles and size', () => {
  assert.equal(factsOf({ triangles: 4998, size: [0.6123, 1.02, 0.4] }), '4 998 треугольников, 0,61 × 1,02 × 0,4 м'.replace('4 998', (4998).toLocaleString('ru-RU')));
  assert.equal(factsOf({ triangles: 1, size: [0.1, 0.2, 0.05] }), '1 треугольник, 10 × 20 × 5 см');
  const mesh = (index, count, more = {}) => ({ isMesh: true, geometry: { index: index ? { count: index } : null, attributes: { position: { count } } }, ...more });
  assert.equal(trianglesOf({ traverse: f => [mesh(30, 12), mesh(0, 9), mesh(3, 3, { isInstancedMesh: true, count: 5 }), {}].forEach(f) }), 18);
});
