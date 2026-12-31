// The page of a build (V-143, BB-54): what it says and chooses out of the board, how a head is moved, how a face is put together.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as R from '../src/buildbible/extensions/dossier/ui/build-rules.mjs';
import * as lang from '../src/buildbible/extensions/motion_studio/ui/bench/facelang.mjs';

const FIELDS = { power: { type: 'number', default: 1, minimum: .4, maximum: 1.8, title: 'Сила' }, height: { anyOf: [{ type: 'number', minimum: .02, maximum: 40 }, { type: 'null' }], default: null, title: 'Рост, м' }, teeth: { type: 'boolean', default: true, title: 'Зубы' }, seed: { type: 'integer', default: 1 } };
const cell = (more = {}) => ({ id: 'one', title: 'Часть', operation: 'op', output: 'model', state: 'review', must: true, params: {}, choose: ['power', 'height', 'teeth'], takes: [], sources: {}, lacks: [], current: null, ...more });
const take = (id, more = {}) => ({ id, status: 'review', files: { model: { sha: id } }, params: {}, stale: [], ...more });
const board = (cells, more = {}) => ({ operations: { op: { fields: FIELDS } }, cells: Object.fromEntries(cells.map(c => [c.id, c])), stages: [], ...more });
const near = (a, b, far = 1e-9) => assert.ok(Math.abs(a - b) <= far, `${a} ≠ ${b}`);

test('the settings of the next take: his choice, the card, the last take, the plan, and nothing for an empty field', () => {
  const c = cell({ params: { teeth: false }, takes: [take('a', { params: { power: 1.4, height: 2 } })] }), b = board([c]);
  assert.deepEqual(R.formOf(b, c), { power: 1.4, height: 2, teeth: false });
  c.card = { height: .7 };
  assert.deepEqual(R.formOf(b, c, { power: .5 }), { power: .5, height: .7, teeth: false });
  const bare = cell();
  assert.deepEqual(R.formOf(b, bare), { power: 1, teeth: true });
  // the take in the window is what the next one begins from: its head stands there as it was made
  const two = cell({ takes: [take('a', { params: { power: 1.1 } }), take('b', { params: { power: 1.7 } }), take('c', { given: true, params: {} })] }), [first, , given] = two.takes;
  assert.equal(R.formOf(b, two, {}, first).power, 1.1);
  assert.equal(R.formOf(b, two).power, 1.7);
  assert.equal(R.formOf(b, two, {}, given).power, 1.7, 'a file made elsewhere has no settings');
  assert.deepEqual(R.changed(board([two]), two, first), []);
});

test('a take is not what he sees any more only when he has changed something himself', () => {
  const c = cell({ takes: [take('a', { params: { power: 1.4 } })], card: { height: .7 } }), b = board([c]), [a] = c.takes;
  assert.deepEqual(R.changed(b, c, a), ['height']);
  assert.deepEqual(R.asked(b, c, a), []);
  assert.deepEqual(R.asked(b, c, a, { power: 1.4 }), [], 'put back to what it was');
  assert.deepEqual(R.asked(b, c, a, { power: 1.2, teeth: false }), ['power', 'teeth']);
  assert.deepEqual(R.madeWith(b, c, a), { power: 1.4, height: null, teeth: true, seed: 1 });
  assert.match(R.warnings(b, c, a).map(w => w[0]).join(), /В карточке теперь другое: рост, м/);
  assert.equal(R.sayAnew('join', ['up']), 'Посадить так');
  assert.equal(R.sayAnew('face', ['points'], { points: { chin: [0, 1, 2] } }), 'Сделать лицо по этим точкам');
  assert.equal(R.sayAnew('face', ['points'], { points: {} }), 'Найти лицо заново');
  assert.equal(R.sayAnew('face', ['power']), 'Сделать с этими настройками');
});

test('what a model is made from: every side the chosen engine reads, and in words the ones it leaves', () => {
  const source = (title, more = {}) => ({ title, file: { ref: 'x@1' }, draft: false, stale: false, ...more });
  const c = cell({ choose: ['engine'], helps: ['image_left', 'image_back'], sources: { image: source('Тело, спереди'), image_left: source('Тело, слева', { draft: true }), image_back: source('Тело, сзади') } });
  const b = board([c]);
  b.operations.op = { fields: { engine: { default: 'all', enum: ['all', 'one', 'poor'], enum_unread: { one: { image_left: '', image_back: '' }, poor: { image_left: 'в программе нет файла', image_back: 'в программе нет файла' } } } } };
  const names = engine => R.sourcesOf(b, c, { engine }).map(s => s.title);
  assert.deepEqual(names('all'), ['Тело, спереди', 'Тело, слева', 'Тело, сзади']);
  assert.deepEqual([names('one'), names('poor')], [['Тело, спереди'], ['Тело, спереди']]);
  assert.equal(R.leftOut(b, c, { engine: 'all' }), '');
  assert.equal(R.leftOut(b, c, { engine: 'one' }), 'Не возьмёт: «Тело, слева», «Тело, сзади». Этот движок их не читает.');
  assert.match(R.leftOut(b, c, { engine: 'poor' }), /В программе нет файла\.$/);
  assert.equal(R.leftOut(b, { ...c, sources: { image: source('Тело, спереди') } }, { engine: 'poor' }), '', 'nothing is there to leave');
  // a drawing that is not taken is not told of as one that will be
  assert.match(R.warnings(b, c, null, { engine: 'all' }).join(), /не принятое: «Тело, слева»/);
  assert.deepEqual(R.warnings(b, c, null, { engine: 'poor' }), []);
  assert.equal(R.madeBy(c, take('a', { inputs: { image: 'x@1', image_left: 'x@1' } })), 'Сделана по видам: «Тело, спереди», «Тело, слева».');
  assert.match(R.madeBy(c, take('a', { inputs: { image: 'x@1' } })), /по одному виду/);
  assert.equal(R.madeBy(cell(), take('a', { inputs: { image: 'x@1' } })), '', 'a part with one source has nothing to tell');
  assert.equal(R.madeBy(c, take('a', { given: true })), '');
});

test('a take made of the old says so, whatever was said of it before', () => {
  const words = (status, stale = []) => R.takeWords(take('a', { status, stale }))[0];
  assert.deepEqual(['queued', 'review', 'approved', 'rejected', 'failed', 'cancelled'].map(s => words(s)), ['Делается', 'Ждёт оценки', 'Принято', 'На переделку', 'Не получилось', 'Остановлено']);
  assert.deepEqual(['running', 'review', 'approved', 'rejected', 'failed'].map(s => words(s, ['Тело'])), ['Делается', 'Устарело', 'Устарело', 'На переделку', 'Не получилось'], 'one he has sent back is not old: it is wrong');
  assert.equal(R.stageWords({ state: 'old' })[0], 'устарело');
  // he is led to what is old before what is not begun
  const c = [cell({ id: 'a', state: 'approved' }), cell({ id: 'b', state: 'empty', current: null }), cell({ id: 'c', state: 'old' })], b = board(c), stage = { cells: ['a', 'b', 'c'] };
  assert.equal(R.cellFor(b, stage).id, 'c');
  assert.equal(R.cellFor(b, stage, 'a').id, 'a');
});

test('a new take is looked at before the approved one, and what the next parts take is still the approved one', () => {
  const good = take('a', { status: 'approved' }), fresh = take('b'), c = cell({ takes: [good, fresh], current: good });
  assert.equal(R.takeFor(c).id, 'b');
  assert.equal(R.seenOf(c).id, 'b');
  assert.equal(R.shownOf(c).id, 'a');
  assert.equal(R.takeFor(c, 'a').id, 'a', 'he may look at any of them');
  const after = status => R.takeFor({ ...c, takes: [good, take('b', { status, files: status === 'running' ? {} : { model: {} } })] }).id;
  assert.deepEqual(['rejected', 'failed', 'cancelled'].map(after), ['a', 'a', 'a']);
  assert.equal(after('running'), 'b');
  assert.equal(R.seenOf({ ...c, takes: [good, take('b', { status: 'running', files: {} })] }).id, 'a', 'there is nothing to see of it yet');
  assert.equal(R.takeFor({ ...c, takes: [good, take('b', { stale: ['Тело'] })] }).id, 'a', 'one that is old already is no news');
  assert.equal(R.takeFor(cell({ takes: [] })), null);
  // one that has failed after it does not hide it; one made before the approved one is no news
  const bad = take('z', { status: 'failed', files: {} });
  assert.equal(R.takeFor({ ...c, takes: [good, fresh, bad] }).id, 'b');
  assert.equal(R.takeFor({ ...c, takes: [fresh, good, bad] }).id, 'a');
});

test('a tile says what the window says, whatever picture is on it', () => {
  const back = take('a', { status: 'rejected' }), bad = take('b', { status: 'failed', files: {} }), good = take('c', { status: 'approved' });
  const none = cell({ state: 'failed', takes: [back, bad] });
  assert.deepEqual([R.seenOf(none).id, R.tileWords(none)[0]], ['a', 'Не получилось']);
  assert.equal(R.tileWords(none, 'a')[0], 'На переделку', 'he looks at the one he has sent back');
  assert.equal(R.tileWords(cell({ state: 'approved', takes: [good], current: good }))[0], 'Принято');
  assert.equal(R.tileWords(cell({ state: 'work', takes: [good, take('d', { status: 'running', files: {} })], current: good }))[0], 'Делается');
  assert.equal(R.tileWords(cell({ state: 'off', takes: [good] }))[0], R.cellWords({ state: 'off' })[0]);
});

test('a source that is old itself is the one to begin with', () => {
  const source = (title, stale) => ({ title, file: { ref: 'x@1' }, draft: false, stale }), told = (sources, stale) => R.warnings(board([]), cell({ sources }), take('a', { stale })).map(w => w[0]);
  assert.match(told({ image: source('Тело, спереди', true) }, [])[0], /^Источник «Тело, спереди» сам сделан из прежнего\. Начните с него/);
  assert.match(told({ image: source('Тело, спереди', true) }, ['Тело, спереди'])[0], /^Источник «Тело, спереди» сам/, 'the same thing is not told twice');
  assert.match(told({ image: source('Тело, спереди', false) }, ['Тело, спереди'])[0], /^Сделан из прежнего: «Тело, спереди» с тех пор изменилось/);
  assert.match(told({ body: source('Тело', true), head: source('Голова', false) }, ['Голова'])[0], /^Сделан из прежнего: «Голова»/, 'something fresh has come: it may be made of that');
  assert.deepEqual(told({ image: source('Тело, спереди', false) }, []), []);
});

test('what was set on a model that is another by now does not go into the next take', () => {
  const kept = take('a', { params: { power: 1.4, height: 2 }, loose: ['power'] }), c = cell({ takes: [kept] }), b = board([c]);
  assert.deepEqual(R.formOf(b, c), { power: 1, height: 2, teeth: true });
  assert.equal(R.formOf(b, c, { power: 1.6 }).power, 1.6, 'what he sets now is said of the new one');
});

test('a look of the program without a report: it goes on, or may be asked for again', () => {
  assert.deepEqual(R.lookWords({ status: 'running', progress: { text: 'Считаю' } }, 'Осмотр сетки', 'Смотрю сетку'), { words: 'Считаю', bad: false });
  assert.deepEqual(R.lookWords({ status: 'queued' }, 'Осмотр сетки', 'Смотрю сетку'), { words: 'Смотрю сетку', bad: false });
  for (const error of ['не хватило памяти', 'Осмотр сетки: не хватило памяти']) assert.deepEqual(R.lookWords({ status: 'failed', error }, 'Осмотр сетки', ''), { words: 'Осмотр сетки: не хватило памяти', bad: true });
  assert.match(R.lookWords({ status: 'interrupted' }, 'Осмотр сетки', '').words, /прервано, пока BuildBible был закрыт/);
  assert.match(R.lookWords({ status: 'done' }, 'Осмотр сетки', '').words, /отчёт не прочитался/);
});

test('a new take that failed is told of beside the one that still stands', () => {
  const good = take('a'), bad = take('b', { status: 'failed', files: {}, error: 'не подошло' }), c = cell({ takes: [good, bad], current: good }), b = board([c]);
  assert.deepEqual(R.warnings(b, c, good), [['Новый дубль не получился: не подошло', 'is-bad']]);
  assert.deepEqual(R.warnings(b, c, bad)[0], ['не подошло', 'is-bad']);
  assert.deepEqual(R.warnings(b, { ...c, takes: [bad, good] }, good), [], 'it has been made since');
});

test('every field is asked in the way that suits it', () => {
  assert.deepEqual(Object.values(FIELDS).map(R.askOf), ['slide', 'number', 'switch', 'number']);
  assert.equal(R.askOf({ enum: ['a', 'b'], type: 'string' }), 'choice');
  assert.equal(R.askOf({ anyOf: [{ type: 'object' }, { type: 'null' }] }), '', 'points of a face have a place of their own');
  assert.deepEqual(R.limitsOf(FIELDS.height), { min: .02, max: 40, whole: false });
});

test('a character that has a model is built from it, not drawn anew', () => {
  const inputs = { picture: { file: null }, model: { file: null }, rigged: { file: null } }, empty = cell({ id: 'a', state: 'empty', current: null, takes: [] }), b = board([empty], { inputs });
  const file = (path, role = 'model', kept = null) => ({ path, role, kind: 'model', ...(kept ? { kept: { role: kept } } : {}) });
  assert.deepEqual(R.ownStart(b, [file('art/a.fbx'), file('art/a.glb')]), { path: 'art/a.glb', name: 'a.glb', input: 'model' });
  assert.equal(R.ownStart(b, [file('art/a.glb'), file('art/a_rig.glb', 'rig')]).input, 'rigged', 'the one with a skeleton leaves less to do');
  assert.equal(R.ownStart(b, [file('companion:x/a.glb', 'take', 'rig')]).input, 'rigged');
  assert.equal(R.ownStart(b, [file('art/cap.glb', 'take', 'worn.mesh'), { path: 'a.png', kind: 'image', role: 'views' }]), null, 'a cap is not the character');
  assert.equal(R.ownStart(board([empty], { inputs: { ...inputs, picture: { file: { ref: 'x@1' } } } }), [file('art/a.glb')]), null, 'he has begun with a picture');
  assert.equal(R.ownStart(board([cell({ takes: [take('x')] })], { inputs }), [file('art/a.glb')]), null, 'the work is under way');
  const sides = ['front', 'left', 'back'].map(column => cell({ id: `body-${column}`, title: `Тело, ${({ front: 'спереди', left: 'слева', back: 'сзади' })[column]}`, row: 'body', column, state: 'empty' })), drawn = board(sides, { inputs });
  const parts = (...roles) => roles.map(role => ({ files: [{ path: `art/${role}.png`, kind: 'image', role }] })), begun = R.ownStart(drawn, [], parts('view.front', 'view.side', 'view.back'));
  assert.deepEqual(begun, { views: [{ cell: 'body-front', path: 'art/view.front.png' }, { cell: 'body-back', path: 'art/view.back.png' }], name: 'спереди, сзади' }, 'which side «side» is nobody has said');
  assert.equal(R.goOf(drawn, begun).words, 'Собрать по готовым рисункам');
  assert.equal(R.ownStart(drawn, [], parts('view.back')), null, 'a model is made from the front');
  assert.equal(R.ownStart(drawn, [file('art/a.glb')], parts('view.front')).input, 'model', 'a model goes before drawings');
  const g = R.goOf(b, R.ownStart(b, [file('art/a.glb')]));
  assert.equal(g.words, 'Собрать с готовой моделью');
  assert.match(g.note, /a\.glb/);
  assert.equal(R.goOf(b).words, 'Собрать до конца');
});

test('the green button and the waiting part', () => {
  const done = cell({ id: 'a', state: 'approved', current: take('x', { status: 'approved' }) }), wait = cell({ id: 'b', current: null, state: 'empty' });
  assert.equal(R.goOf(board([done, wait])).words, 'Собрать до конца');
  assert.equal(R.goOf(board([done])).idle, true);
  assert.equal(R.goOf(board([done, wait], { go: { on: true } })).stop, true);
  const b = board([done, { ...wait, state: 'review' }]);
  assert.equal(R.cellFor(b, { cells: ['a', 'b'] }).id, 'b');
  assert.equal(R.tallOf(board([cell({ card: { height: .7 } })])), .7);
  assert.equal(R.tallOf(b), 0);
});

// The same numbers come out of ``make`` of character/join.py for size 1.2, shift (.1, -.05, .2), nod 10, turn -30, pivot (.01, .7, .02), high .25.
const JOINED = [[1.0392304845413265, -0.10418890660015818, -0.5908846518073247, 0.10935762281084396], [0.0, 1.1817693036146495, -0.2083778132003164, -0.13557095626624832], [0.5999999999999999, 0.18046047981652236, 1.0234422383429318, -0.08279118063842429]];
test('a head is moved on the screen just as the program seats it', () => {
  const m = R.handOf({ size: 1.2, side: .1, up: -.05, forward: .2, nod: 10, turn: -30 }, [.01, .7, .02], .25);
  JOINED.forEach((row, i) => row.forEach((v, k) => near(m[i][k], v, 1e-12)));
  assert.deepEqual(m[3], [0, 0, 0, 1]);
  R.handOf({}, [1, 2, 3], 1).forEach((row, i) => row.forEach((v, k) => near(v, i === k ? 1 : 0)));
});

test('how the head sits is told in centimetres of the real figure', () => {
  const seam = { height: .7, ratio: 1.02, colour: .03 }, rows = Object.fromEntries(R.joinRows({ height: 1, head_height: .25, seam, welded: true }, .7).map(([k, v, look]) => [k, [v, look]]));
  assert.deepEqual(rows, { 'В росте голов': ['4', ''], 'Высота головы': ['17,5 см', ''], 'Толщина шеи': ['совпала', 'is-done'], 'Цвет на стыке': ['совпал', 'is-done'], 'Щель': ['закрыта', 'is-done'] });
  assert.deepEqual(R.joinRows({ height: 1, head_height: .25, seam: null, welded: false }).at(-1), ['Щель', 'шея не видна', 'is-wait']);
  assert.deepEqual(R.joinRows({ height: 1, head_height: .25, seam: { ...seam, ratio: .5, colour: .3 }, welded: false }).slice(2).map(r => r[2]), ['is-wait', 'is-wait', 'is-wait']);
  assert.deepEqual(R.ruler(70), [0, 10, 20, 30, 40, 50, 60, 70]);
  for (const cm of [2, 7, 33, 180, 1200]) { const marks = R.ruler(cm); assert.ok(marks.length >= 4 && marks.length <= 10 && marks.at(-1) <= cm, `${cm}: ${marks}`); }
  assert.deepEqual([R.signed(4.34, 'см'), R.signed(-2, '°'), R.signed(0, 'см')], ['+4,3 см', '−2°', '0 см']);
});

test('a face: the ready one by its share, the sliders over it, one half or both', () => {
  assert.deepEqual(R.mixFace({ ready: { jawOpen: .8 }, share: .5 }), { jawOpen: .4 });
  assert.deepEqual(R.mixFace({ hand: { blink: [1, 0] } }), { eyeBlinkLeft: 1 });
  assert.deepEqual(R.mixFace({ hand: { gaze: [.5, .5] } }), { eyeLookOutLeft: .5, eyeLookInRight: .5 });
  assert.deepEqual(R.mixFace({ hand: { gaze: [-.5, -.5] } }), { eyeLookInLeft: .5, eyeLookOutRight: .5 });
  assert.deepEqual(R.mixFace({ ready: { jawOpen: .8 }, hand: { jaw: [.6, .6] } }), { jawOpen: 1 }, 'never over the full strength');
  assert.deepEqual(R.mixFace({ bare: { mouthLeft: .3 } }), { mouthLeft: .3 });
  const known = new Set(lang.ARKIT);
  for (const [, list] of R.KNOBS) for (const k of list) for (const s of [...k.shapes, ...(k.less || [])]) assert.ok(known.has(s), `${k.id}: ${s}`);
});

test('the line of the test: every stop comes in, stands, and gives way to the next one', () => {
  const stops = R.stopsOf(lang), one = R.COME + R.STAY;
  assert.equal(R.lengthOf(stops), stops.length * one);
  assert.deepEqual(R.faceAt(stops, 0), {});
  stops.forEach((s, i) => { const at = R.faceAt(stops, i * one + R.COME + .01); assert.deepEqual(Object.keys(at).sort(), Object.keys(s.shapes).filter(k => s.shapes[k] > 1e-4).sort(), s.id); for (const [k, v] of Object.entries(at)) near(v, s.shapes[k]); });
  const half = R.faceAt(stops, one + R.COME / 2);
  near(half.eyeBlinkLeft, .5);
  assert.deepEqual(R.faceAt(stops, R.lengthOf(stops) + 5), {}, 'it ends in the face at rest');
  assert.equal(R.blinkAt(1), 0); near(R.blinkAt(3.02), 1); assert.equal(R.blinkAt(3.3), 0);
  assert.deepEqual(R.blinked({ eyeBlinkLeft: 1, jawOpen: .2 }, .5), { eyeBlinkLeft: 1, eyeBlinkRight: .5, jawOpen: .2 });
  assert.deepEqual(R.blinked({ eyeWideLeft: .8, eyeSquintRight: .4, browInnerUp: 1 }, .75), { eyeWideLeft: .2, eyeSquintRight: .1, browInnerUp: 1, eyeBlinkLeft: .75, eyeBlinkRight: .75 }, 'a shut eye is neither wide open nor narrowed');
  assert.ok(R.MOODS.every(id => lang.FEELINGS.some(f => f.id === id)) && R.SOUNDS.every(([id]) => lang.VISEMES.some(v => v.id === id)));
});

test('every common shape has words of its own', () => {
  const words = lang.ARKIT.map(name => R.shapeWords(lang, name));
  words.forEach((w, i) => assert.match(w, /[а-яё]/i, lang.ARKIT[i]));
  assert.equal(new Set(words).size, words.length, words.filter((w, i) => words.indexOf(w) !== i).join('; '));
  assert.equal(R.shapeWords(lang, 'eyeLookOutLeft'), 'Взгляд к виску, слева');
});

test('words beside places do not lie on each other, and a figure is found in its drawing', () => {
  const out = R.spread([{ y: 10 }, { y: 12 }, { y: 200 }, { y: 11, flip: true }], 27);
  assert.deepEqual(out.map(([, down]) => down), [0, 25, 0, 0]);
  const w = 40, h = 60, data = new Uint8ClampedArray(w * h * 4).fill(255);
  for (let y = 12; y < 54; y += 1) for (let x = 10; x < 30; x += 1) data.set([40, 60, 90, 255], (y * w + x) * 4);
  const { middles, ...box } = R.boxOf(data, w, h);
  assert.deepEqual([...new Set(middles.map(v => v.toFixed(3)))], ['0.500']);
  assert.deepEqual(box, { left: .25, right: .75, top: .2, bottom: .9, ground: 'rgb(255 255 255)' });
  const { middles: none, ...bare } = R.boxOf(new Uint8ClampedArray(w * h * 4), w, h);
  assert.deepEqual(bare, { left: 0, right: 1, top: 0, bottom: 1, ground: '' });
  assert.ok(none.every(v => v === null));
});

test('a drawing stands by the trunk of its figure: a longer tail does not take it away', () => {
  // the same trunk 40 wide from 100 to 140; the tail goes to 260 in the model and to 180 in the drawing, on a fifth of the rows
  const figure = (from, tail) => { const out = []; for (let y = 0; y < 200; y += 1) { out.push([from, y], [from + 40, y]); if (y > 150 && y < 190) out.push([from + tail, y]); } return R.middlesOf(out, 0, 200); };
  assert.equal(R.standAt(figure(100, 160), figure(0, 80)), 100);
  assert.equal(R.standAt(figure(100, 160), new Array(40).fill(null)), null);
});

test('the file for a game: rows of the check in the colours of the page', () => {
  assert.deepEqual(R.packRows({ rows: [{ title: 'Рост', value: '0,70 м', state: 'ok', note: 'Как задано' }, { title: 'Файл', value: '90 МБ', state: 'warn', note: '' }] }), [['Рост', '0,70 м', 'is-done', 'Как задано'], ['Файл', '90 МБ', 'is-wait', '']]);
  assert.deepEqual(R.packRows(null), []);
});

test('what was found in the movements: the same trouble of one movement once, what is torn first', () => {
  const mark = (title, at, over, mood = 'warn') => ({ kind: 'skin', title, text: title, part: 'legR', at, over, mood });
  const clips = [{ name: 'Walk', title: 'Шаг', marks: [mark('Правая нога: кожа сминается', .2, 2.7), mark('Правая нога: кожа сминается', .8, 3.4)] }, { name: 'Run', title: 'Бег', marks: [mark('Правая нога: кожа растянута', .5, 2.9, 'bad')] }, { name: 'Idle', title: 'Покой', marks: [] }];
  assert.deepEqual(R.moveFindings({ clips }).map(f => [f.clip, f.note, f.mood]), [['Run', 'Бег, 0,5 с', 'is-bad'], ['Walk', 'Шаг, 0,8 с', 'is-wait']]);
  assert.deepEqual(clips.map(c => R.worstMood(c.marks)), ['is-wait', 'is-bad', '']);
  assert.deepEqual(R.moveFindings(null), []);
});

test('a take without a film says why: it is still made, it has failed, its film is on its way, or it is too old for one', () => {
  const title = 'Смотр персонажа', bare = { files: {} }, check = (status, more = {}) => ({ checks: { [R.SHOW]: { status, ...more } } });
  const c = cell({ takes: [take('a'), take('b'), take('c', check('running', { progress: { text: 'Снимаю: 40 %' } })), take('d', check('failed', { error: 'Смотр персонажа: нет места на диске' })), take('e', { ...bare, status: 'failed' }), take('f', { ...bare, status: 'running' })] });
  const says = c.takes.map(t => R.unfilmed(c, t, title));
  assert.match(says[0], /^Ролик есть у двух последних дублей/);
  assert.equal(says[2], 'Снимаю: 40 %');
  assert.equal(says[3], 'Смотр персонажа: нет места на диске', 'the job is named once');
  assert.match(says[4], /не получился/); assert.match(says[5], /ещё делается/);
  const fresh = cell({ takes: [take('a'), take('b')] });
  assert.match(R.unfilmed(fresh, fresh.takes[1], title), /начнёт снимать/);
});

test('two films go together: the same is done in both, though one has more in it', () => {
  const chapter = (id, at, seconds, marks = []) => ({ id, title: id, at, seconds, marks, pics: [{ n: at }, { n: at + 1 }, { n: at + 2 }] }), bad = { title: 'Нога', at: 6, over: 3, mood: 'bad' };
  const now = { chapters: [chapter('turn', 0, 5), chapter('walk', 5, 3, [bad]), chapter('face', 8, 4)] }, was = { chapters: [chapter('turn', 0, 5), chapter('poses', 5, 2), chapter('walk', 7, 2)] };
  near(R.sameMoment(now, was, 5.5).at, 7.5); near(R.sameMoment(was, now, 7.5).at, 5.5);
  const held = R.sameMoment(now, was, 7.9);
  near(held.at, 8.95); assert.deepEqual([held.over, R.sameMoment(now, was, 5.5).over], [true, false], 'its chapter is shorter: it waits at the end of it and does not go on into the next one');
  assert.equal(R.sameMoment(now, was, 9), null, 'there is no face in it yet');
  assert.equal(R.chapterAt(now, 5).id, 'walk'); assert.equal(R.chapterAt(now, 99).id, 'face');
  assert.deepEqual(R.showRows(now, was, 'дубле 1').map(r => r.slice(1)), [['чисто', 'is-done', ''], ['замечаний: 1', 'is-bad', 'Хуже, чем в дубле 1'], ['чисто', 'is-done', 'В дубле 1 этого нет']]);
  assert.deepEqual(R.showRows(was, now, 'дубле 2').map(r => r[3]), ['', 'В дубле 2 этого нет', 'Лучше, чем в дубле 2']);
  assert.deepEqual(R.showRows(now).map(r => r[3]), ['', '', '']);
  assert.deepEqual(R.showFindings(now).map(f => [f.title, f.note, f.mark.at]), [['Нога', 'walk, 6 с', 6]]);
  assert.deepEqual([R.pictureOf(now.chapters[0]), R.pictureOf(now.chapters[1]), R.pictureOf({ id: 'thing', pics: [{ n: 7 }, { n: 8 }, { n: 9 }] })], [0, 6, 9]);
  assert.deepEqual(R.onSheet(9, { columns: 8, rows: 3 }), { size: '800% 300%', place: `${1 / 7 * 100}% 50%` });
});

test('beside a take stands the film of the one before it, unless he has chosen otherwise', () => {
  const film = id => take(id, { checks: { [R.SHOW]: { status: 'done', report: {}, files: { film: {} } } } }), c = cell({ takes: [film('a'), take('b'), film('c'), film('d')] }), one = (t, wanted) => R.besideOf(c, c.takes[t], wanted).one?.id;
  assert.deepEqual([one(3), one(2), one(0), one(3, 'a'), one(3, 'none'), one(3, 'gone')], ['c', 'a', 'c', 'a', undefined, 'c']);
  assert.equal(R.besideOf(cell({ takes: [film('a')] }), film('a')).one, null);
});

test('a stage passed by a ready model is behind, and the way goes past it', () => {
  const file = { name: 'cat.glb', path: 'x', sha: 'y' }, stage = (id, state, given = []) => ({ id, state, given, cells: [] });
  const b = board([], { inputs: { model: { title: 'Готовая модель', file }, rigged: { file: null } }, stages: [stage('views', 'given', ['model']), stage('model', 'given', ['model']), stage('join', 'off'), stage('rig', 'empty')] });
  assert.deepEqual(R.stageWords(b.stages[0]), ['взято готовое', 'is-done']);
  assert.equal(R.broughtTo(b, b.stages[0]).file, file);
  assert.equal(R.broughtTo(b, b.stages[3]), null);
  assert.equal(R.nextStage(b, b.stages[0]).id, 'rig');
  assert.equal(R.nextStage(b, b.stages[3]), null);
});

test('a finished character is taken away under its own name', () => {
  assert.deepEqual(R.away('Кот: рыжий', { model: { path: 'a.glb' } }).map(f => [f.path, f.name]), [['a.glb', 'Кот рыжий.glb']]);
  assert.deepEqual(R.away('Кот', { model: { path: 'a.glb' }, fbx: { path: 'b.zip' } }).map(f => f.name), ['Кот.glb', 'Кот-fbx.zip']);
  assert.deepEqual(R.away('Кот', {}), []);
});

test('the camera goes to where a movement is done, and after one that has a road of its own', () => {
  const near = (a, b) => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) < 1e-9, `${a} — ${b}`));
  const ahead = R.wayOf([[0, 1, .2], [0, .9, .4], [0, 1, .3], [0, .9, .2], [0, 1, .2]], [0, 1, 0]);
  near(ahead(0), [0, 0, .26]); near(ahead(1), [0, 0, .26]);
  const gone = R.wayOf([[0, 1, 0], [0, 1, 1], [0, 1, 2]], [0, 1, 0]);
  near(gone(0), [0, 0, 0]); near(gone(.5), [0, 0, 1]); near(gone(1), [0, 0, 2]);
});
