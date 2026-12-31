// The page «Досье»: what it works out of a card, a thing and its kit, the neck of a figure without bones, and the styles two pages share.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import * as R from '../src/buildbible/extensions/dossier/ui/rules.mjs';
import { inLines, layOut } from '../src/buildbible/extensions/dossier/ui/sheet-picture.mjs';
import { neckAt } from '../src/buildbible/web/viewer3d.js';

const step = (id, state, title = id) => ({ id, title, state });
const field = (id, value, more = {}) => ({ id, title: id, type: 'text', value, from: 'file', ...more });
const card = (media = [], groups = [], more = {}) => ({ media, groups, cover: null, kind: 'character', ...more });
const file = (path, kind, role) => ({ path, kind, role });

test('the next step is the one that waits for the owner, then the first that is not passed', () => {
  assert.equal(R.nextStep([step('a', 'ok'), step('b', 'no', 'Сетка'), step('c', 'wait', 'Риг')]).words, 'Посмотреть и решить: Риг');
  assert.equal(R.nextStep([step('a', 'made'), step('b', 'skip'), step('c', 'no', 'Риг')]).words, 'Следующий шаг: Риг');
  assert.deepEqual(['work', 'redo', 'chk', 'chk_bad'].map(s => R.nextStep([step('a', s, 'Сетка')]).words), Array(4).fill('Продолжить: Сетка'));
  assert.equal(R.nextStep([step('a', 'ok'), step('b', 'made'), step('c', 'skip')]), null);
});

test('what is missing is said by the names of the parts', () => {
  assert.equal(R.lacks({ total: 4, done: 2, missing: ['Модель', 'Цвет'] }), 'Осталось: Модель, Цвет');
  assert.equal(R.lacks({ total: 4, done: 4, missing: [] }), 'Комплект собран');
  assert.equal(R.lacks(null), '');
  assert.equal(R.lacks({ total: 0, done: 0, missing: [] }), '');
});

test('a kind is named in the right case, a kind of the owner stands without the second word', () => {
  assert.equal(R.titled('Сборка', 'character'), 'Сборка персонажа');
  assert.equal(R.titled('Досье', 'constructor'), 'Досье');
  assert.equal(R.titled('Досье', 'spaceship'), 'Досье');
});

test('the model of the card goes before what was handed in, a light format before a heavy one', () => {
  const media = [file('a/take.glb', 'model', 'take'), file('a/hero.fbx', 'model', 'model'), file('a/hero.glb', 'model', 'model'), file('a/hero.blend', 'model', 'model'), file('a/x.png', 'image', 'views')];
  assert.deepEqual(R.modelsOf(media).map(m => m.path), ['a/hero.glb', 'a/hero.fbx', 'a/take.glb']);
  const kept = (path, role, kind = 'model') => ({ path, kind, role: 'take', kept: { role, label: '' } });
  assert.deepEqual(R.modelsOf([kept('cap.glb', 'worn.mesh'), kept('dense.glb', 'mesh.high'), kept('body.glb', 'mesh')]).map(m => m.path), ['body.glb', 'dense.glb'], 'a cap is not the model of its owner');
  assert.equal(R.faceOf({ media: [kept('cap.png', 'worn.basecolor', 'image'), kept('front.png', 'view.front', 'image')], cover: '' }), 'front.png');
});

test('the face is the cover, then a view, then a concept, then any picture', () => {
  const some = [file('s.png', 'image', 'shots'), file('c.png', 'image', 'concept'), file('v.png', 'image', 'views'), file('m.glb', 'model', 'model')];
  assert.equal(R.faceOf(card(some, [], { cover: 'k.png' })), 'k.png');
  assert.equal(R.faceOf(card(some)), 'v.png');
  assert.equal(R.faceOf(card(some.slice(0, 2))), 'c.png');
  assert.equal(R.faceOf(card(some.slice(3))), '');
});

test('a map is taken from its own file before one with three in it, and from the one that was chosen', () => {
  const part = (id, roles, files) => ({ id, roles, files }), map = (path, role, more = {}) => ({ path, role, kind: 'image', inside: false, ...more });
  const rough = part('roughness', ['maps.roughness', 'maps.orm'], [map('a_orm.png', 'maps.orm'), map('a_rough.png', 'maps.roughness'), map('old_rough.png', 'maps.roughness'), { path: 'a.glb', role: null, kind: 'model', inside: true }]);
  assert.equal(R.mapOf(rough), 'roughness');
  assert.deepEqual(R.mapFiles(rough).map(f => f.path), ['a_rough.png', 'old_rough.png', 'a_orm.png']);
  assert.equal(R.mapFile(rough).path, 'a_rough.png');
  assert.equal(R.mapFile(rough, 'old_rough.png').path, 'old_rough.png');
  assert.equal(R.mapFile(rough, 'gone.png').path, 'a_rough.png', 'a chosen file that is not there any more is forgotten');
  assert.equal(R.mapFile(part('ao', ['maps.ao'], [])), null);
  const side = part('side', ['view.side', 'view.left', 'view.right'], [map('l.png', 'view.left')]), sound = part('voice', ['sound'], []);
  assert.deepEqual([R.viewOf(side), R.mapOf(side), R.viewOf(sound), R.mapOf(sound)], ['side', '', '', '']);
  assert.deepEqual(R.rolesHeld({ parts: [rough, side, sound] }), ['maps.orm', 'maps.roughness', 'view.left']);
  assert.equal(R.mapsThere([rough, part('ao', ['maps.ao'], []), part('normal', ['maps.normal'], [])], { normal: [8, 8] }), 2);
  assert.deepEqual([R.hasMaterials({ parts: [side] }), R.hasMaterials({ parts: [sound] }), R.hasMaterials(null)], [true, false, false]);
  assert.deepEqual([R.pixels([2048, 2048]), R.pixels([512, 256]), R.pixels(null)], ['2048 px', '512 × 256', '']);
});

test('the headings of the text are the sections of a group, or the group itself, without the empty ones', () => {
  const groups = [{ id: 'main', title: 'Основа', fields: [field('look', 'серый')] },
    { id: 'person', title: 'Персонаж', fields: [field('story', null, { section: 'История' }), field('habits', ['спит'], { section: 'Привычки' }), field('wants', [], { section: 'Желания' }), field('voice', null, { section: 'Тело', from: 'studio' })] },
    { id: 'files', title: 'Файлы', fields: [field('model', [])] }];
  assert.deepEqual(R.sectionsOf(card([], groups)).map(s => s.title), ['Основа', 'Привычки', 'Тело'], 'a field he emptied himself is still shown');
});

test('the stamp stands on the head of the dossier and not among the words', () => {
  const stamp = field('status', 'approved', { type: 'choice', from: 'file', options: [{ value: 'approved', title: 'Утверждено', look: 'good' }] });
  const page = card([], [{ id: 'main', title: 'Основа', fields: [stamp] }, { id: 'being', title: 'Персонаж', fields: [field('story', 'долгая')] }]);
  assert.deepEqual(R.sectionsOf(page).map(s => s.title), ['Персонаж'], 'a group with nothing but the stamp has no heading');
  assert.equal(R.stampOf(page), stamp);
  assert.equal(R.stampOf(card()), null);
  assert.deepEqual(R.optionOf(stamp, 'approved'), stamp.options[0]);
  assert.deepEqual(R.optionOf(stamp, 'владелец играл'), { value: 'владелец играл', title: 'владелец играл' });
});

test('the traits are the line of the passport, or its short lines', () => {
  const passport = value => card([], [{ id: 'g', title: 'g', fields: [field('passport', value, { titles: { eyes: 'Глаза' }, words: { 'eyes.green': 'зелёные' } })] }]);
  assert.deepEqual(R.traitsOf(passport([{ key: 'traits', value: 'пышный хвост; белая грудь.\nзелёные глаза' }])), ['пышный хвост', 'белая грудь', 'зелёные глаза']);
  assert.deepEqual(R.traitsOf(passport([{ key: 'eyes', value: 'green' }, { key: 'x', value: 'я'.repeat(120) }])), ['Глаза: зелёные']);
  assert.deepEqual(R.traitsOf(card()), []);
});

test('short facts: numbers, sizes and choices, with units and a comma', () => {
  const fields = [field('mass', 0.3, { type: 'number', unit: 'кг', title: 'Масса' }), field('size', [2, 4.5, 1.5], { type: 'size3', unit: 'м', title: 'Размер' }),
    field('carry', 'one', { type: 'choice', title: 'Кто поднимает', options: [{ value: 'one', title: 'Одной рукой' }] }), field('status', 'draft', { type: 'choice', options: [] }), field('look', 'серый')];
  assert.deepEqual(R.factsOf(card([], [{ id: 'g', title: 'g', fields }])), [['Масса', '0,3 кг'], ['Размер', '2 × 4,5 × 1,5 м'], ['Кто поднимает', 'Одной рукой']]);
});

/** A picture of ``size`` by ``size``: ``paint(x, y)`` gives [r, g, b, a?]. */
const picture = (size, paint) => { const out = new Uint8ClampedArray(size * size * 4); for (let i = 0; i < size * size; i += 1) { const [r, g, b, a = 255] = paint(i % size, Math.floor(i / size)); out.set([r, g, b, a], i * 4); } return out; };
const near = (a, b) => a.every((v, i) => Math.abs(v - b[i]) < 16);

test('a palette names colours, not five shades of one, and leaves out what the picture stands on', () => {
  // a grey beast in several greys on white, two green eyes of 1 % and a pink nose
  const paint = (x, y) => {
    if (x < 10 || y < 10 || x > 89 || y > 89) return [255, 255, 255];
    if (y > 20 && y < 26 && ((x > 30 && x < 40) || (x > 60 && x < 70))) return [120, 190, 40];
    if (y > 30 && y < 36 && x > 45 && x < 56) return [225, 130, 140];
    const g = 70 + (Math.floor(x / 5) % 6) * 12;
    return [g, g - 4, g - 6];
  };
  const got = R.palette(picture(100, paint), 100, 100);
  assert.ok(got.length <= 5 && got.some(c => near(c, [120, 190, 40])) && got.some(c => near(c, [225, 130, 140])), JSON.stringify(got));
  assert.ok(!got.some(c => near(c, [255, 255, 255])), 'the ground is not a colour of the beast');
  assert.deepEqual(R.palette(picture(4, () => [0, 0, 0, 0]), 4, 4), [], 'a clear picture has no colours');
  assert.deepEqual(R.palette(picture(4, () => [10, 20, 30]), 4, 4), [[10, 20, 30]], 'a picture of one colour is that colour');
  assert.equal(R.hex([10, 20, 30]), '#0a141e');
});

const part = (id, files = [], more = {}) => ({ id, title: id, group: 'Виды', roles: [`view.${id}`], files, must: true, ...more });
const drawn = (path, mark = null) => ({ path, ...(mark ? { mark } : {}) });

test('what is said of a picture is his mark, and a picture drawn anew waits for another one', () => {
  assert.equal(R.markOf(drawn('a.png')), null);
  assert.equal(R.markOf(drawn('a.png', { verdict: '', comment: 'слова без оценки' })), null);
  assert.deepEqual(['like', 'rework', 'dislike'].map(verdict => R.markOf(drawn('a.png', { verdict }))[0]), ['Утверждено', 'На доработку', 'Брак']);
  assert.match(R.markOf(drawn('a.png', { verdict: 'like', stale: true }))[0], /оцените заново/);
});

test('the task for an artist names what is still to be drawn and what is to be put right', () => {
  const look = { name: 'Кот в плаще', groups: [{ id: 'g', title: 'g', fields: [field('summary', 'Кот под дождём.'), field('look', 'Плащ до пят.'), field('mass', 3)] }] };
  const sheet = { parts: [part('front', [drawn('art/front.png', { verdict: 'rework', comment: 'Уши тоньше' })]), part('side', [drawn('art/side.png', { verdict: 'rework', comment: 'Старое', stale: true })]),
    part('back', [], { say: 'Строго со спины.' }), part('face', [], { must: false, say: 'Голова крупно.' })] };
  const worn = [{ rows: [{ name: 'Плащ', about: 'жёлтый' }, { name: 'Сапоги', about: '' }] }];
  assert.equal(R.orderFor({ card: look, sheet, worn }, 'Кот'), `Кот в плаще, облик вещи «Кот»

Кот под дождём.

Плащ до пят.

Надето:
- Плащ: жёлтый
- Сапоги

Нарисовать:
1. back. Строго со спины.
2. face (если есть что показать). Голова крупно.

Исправить:
1. front, front.png. Уши тоньше`);
  assert.equal(R.orderFor({ card: look, sheet: { parts: [part('front', [drawn('a.png')])] }, worn }), '', 'all is drawn and nothing is to be put right');
});

test('two looks are compared by the pictures one of the two has', () => {
  const a = { parts: [part('front', [drawn('a.png')]), part('side'), part('back')] }, b = { parts: [part('front'), part('side'), part('back', [drawn('b.png')])] };
  assert.deepEqual(R.sidesOf(a, b), [['front', 'front'], ['back', 'back']]);
  assert.deepEqual(R.sidesOf(null, b), []);
});

test('on the picture of a sheet nothing lies over anything and nothing goes past its edge', () => {
  const items = n => Array.from({ length: n }, (_, i) => ({ title: String(i) }));
  const { height, heads, cells } = layOut([{ title: 'Виды', tall: true, items: items(3) }, { title: 'Пусто', items: [] }, { title: 'Ткань', items: items(7) }, { title: 'Одна', items: items(1) }], 100);
  assert.deepEqual(heads.map(h => h.title), ['Виды', 'Ткань', 'Одна'], 'a heading with nothing under it is left out');
  assert.equal(cells.length, 11);
  for (const c of cells) assert.ok(c.x >= 0 && c.x + c.w <= 2000 && c.y >= 100 && c.y + c.h < height);
  cells.forEach((a, i) => cells.slice(i + 1).forEach(b => assert.ok(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y)));
});

test('a text is put in lines by its words', () => {
  assert.deepEqual(inLines('  раз два   три ', 7, t => t.length), ['раз два', 'три']);
  assert.deepEqual(inLines('длинноеслово и', 5, t => t.length), ['длинноеслово', 'и'], 'a word longer than a line stands alone');
  assert.deepEqual(inLines('', 5, t => t.length), []);
});

test('the neck is the narrow place under the head, or where the arms begin when a collar hides it', () => {
  const figure = (...parts) => parts.flatMap(([n, w]) => Array(n).fill(w));
  assert.ok(Math.abs(neckAt(figure([2, .1], [10, .3], [2, .12], [4, .9], [32, .3])) - .27) < .03, 'a neck to see');
  assert.equal(neckAt(figure([20, .4], [4, 1], [26, .35])), .4, 'a hood over the neck: the arms held apart begin there');
  assert.equal(neckAt(figure([50, .3])), 0, 'a post has no neck');
});

test('the tool cards of the Studio and the card of a thing do not dress each other', () => {
  const read = name => fs.readFileSync(new URL(`../src/buildbible/web/${name}`, import.meta.url), 'utf8');
  const classes = css => new Set([...css.matchAll(/\.(tc-[a-z0-9-]+)/g)].map(m => m[1])), thing = classes(read('thing-card.css') + read('thing-card.js').replace(/class="([^"]*)"/g, (_, c) => c.split(/\s+/).map(x => ` .${x}`).join('')));
  const tools = [...classes(read('studio.css'))];
  assert.deepEqual(tools.filter(c => thing.has(c)), []);
});
