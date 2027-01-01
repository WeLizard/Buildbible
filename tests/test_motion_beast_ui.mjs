// A beast on four legs is taken off a video by an engine that knows his body; a human never sees that engine, and a beast never one of human bodies.
import assert from 'node:assert/strict';
import test from 'node:test';
import { mountRelay } from '../src/buildbible/extensions/motion_studio/ui/bench/relay.mjs';
import { readsBody } from '../src/buildbible/extensions/motion_studio/ui/bench/who.mjs';

const CAPTURE = 'video-to-motion', VIDEO = 'product:trot.mp4';

/** The relay with one movement of the given body and a video, two engines of human bodies and one of beasts. */
function stage(t, kind, { off = '', steps = [[{ key: VIDEO, video: VIDEO, modified: 1, verdict: 'like' }], [], [], []], now = 1 } = {}) {
  t.mock.method(globalThis, 'setTimeout', () => 0);
  const old = { document: globalThis.document, Image: globalThis.Image };
  t.after(() => Object.assign(globalThis, old));
  // a video that is read at once: five seconds long, one figure in it
  const video = () => { const v = { duration: 5, videoWidth: 64, videoHeight: 36, removeAttribute() {}, load() {}, set src(_) { queueMicrotask(() => v.onloadeddata()); }, set currentTime(_) { queueMicrotask(() => v.onseeked?.()); } }; return v; };
  globalThis.document = { createElement: tag => (tag === 'video' ? video() : { style: { setProperty() {} }, append() {}, getContext: () => ({ drawImage() {}, getImageData: (x, y, w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }) }) }) };
  globalThis.Image = class {};
  const el = (tag, attrs, ...children) => ({ tag, attrs, children: children.flat(Infinity).filter(Boolean) });
  const all = node => (Array.isArray(node) ? node.flatMap(all) : node?.children ? [node, ...node.children.flatMap(all)] : typeof node === 'string' ? [node] : []);
  const move = { code: 'a01', track: 'a', title: 'Рысь', required: [0, 1, 2, 3], names: [], steps, now: { stage: now, need: 'make' } }, sent = [], baked = [];
  const engines = [{ id: 'one-eye', title: 'Одна камера', about: 'Тело', off: '', needs: [] }, { id: 'two-view', title: 'Два вида', about: 'Тело', off: '', needs: [] }, { id: 'beasts', title: 'Звери (на четырёх)', about: 'Шаг и бег. Только для некоммерческого', off, needs: [], bodies: ['quad'] }];
  const ctx = {
    env: {
      pid: () => 'p1', engines: id => (id === CAPTURE ? engines.map(x => ({ ...x })) : id === 'text-to-motion' ? [{ id: 'own', title: 'Свой риг', needs: ['character'], off: '' }] : []), engineOf: (_, wanted) => (engines.some(x => x.id === wanted) ? wanted : 'one-eye'),
      fileUrl: (_, file) => file, importFile: async () => 'video@1', knowing: async () => {}, figures: () => [], files: () => ({ models: [{ source: 'product', root: 'product', path: 'dog.glb', name: 'dog.glb' }] }), makeIn() {},
      jobs: { start: async (operation, inputs, params, key, binding) => { sent.push({ operation, inputs, params, binding }); return { id: 'j-1', operation, key, binding, params, at: 1, status: 'queued' }; }, list: async () => [], waitsForRoom: () => false },
      board: async () => ({ ok: true }), keepFile: async () => 'kept.glb',
    },
    el, press: (text, click, attrs) => el('button', { text, ...attrs, on: { click } }), section: (title, ...kids) => el('section', { title }, ...kids), toast: text => assert.fail(text),
    bench: { sources: { base: {} }, at: { code: 'a01' }, file: { key: 'product:dog.glb', skinned: true, name: 'dog.glb' }, baseFile: { key: 'companion:take.glb' } }, draft: { on: () => false, strange: () => false, busy: () => false },
    bake: async code => { baked.push(code); return { file: 'x' }; }, frozen: () => null, repaint() {}, repaintRight() {},
    moves: { state: { data: { movements: [move], stages: ['Видео', 'Захват', 'На персонаже', 'В игре'], groups: [], ways: { a: { kind, character: 'product:dog.glb', auto: true } } } }, current: () => move, load: async () => {}, open() {} },
  };
  const relay = mountRelay(ctx);
  t.after(() => relay.forget());
  const words = page => all(page).map(n => (typeof n === 'string' ? n : n.attrs?.text || '')).join(' | ');
  const button = (page, text) => all(page).find(n => n.tag === 'button' && n.attrs.text === text);
  return { relay, move, sent, baked, words, button, box: (n = 0) => relay.box(move, n, move.steps[n].at(-1) || null) };
}
const settled = async () => { for (let i = 0; i < 12; i += 1) await new Promise(setImmediate); };

test('an engine says whose body it reads; one that says nothing reads a human', () => {
  const kinds = ['human', 'upright', '', 'quad', 'bird', 'animal'];
  assert.deepEqual(kinds.map(k => readsBody({ bodies: null }, k)), [true, true, true, false, false, false]);
  assert.deepEqual(kinds.map(k => readsBody({ bodies: ['quad'] }, k)), [false, false, false, true, false, false]);
});

test('a beast is taken off his video by the engine of beasts, by a press', async t => {
  const { relay, move, sent, words, button, box } = stage(t, 'quad');
  const page = box();
  assert.match(words(page), /Только для некоммерческого/);  // whoever presses is told what the result is allowed for
  assert.match(words(page), /Прыжок на задние лапы, сидение и лежание выйдут неверно/);
  assert.doesNotMatch(words(page), /Одна камера|Два вида/);
  relay.approved(move, 0, move.steps[0][0]);
  await settled();
  assert.equal(sent.length, 0, 'what the beast does on the video a person sees: nothing begins by itself');
  await button(page, 'Снять движение с ролика').attrs.on.click();
  assert.deepEqual([sent[0].operation, sent[0].params.engine, sent[0].params.camera_mode, sent[0].params.seconds], [CAPTURE, 'beasts', 'background', 5]);
  assert.deepEqual([sent[0].binding.code, sent[0].binding.stage, sent[0].binding.output], ['a01', 1, 'motion_glb']);
});

test('a human is captured as before and never meets the engine of beasts', async t => {
  const { relay, move, sent, words, box } = stage(t, 'human');
  assert.doesNotMatch(words(box()), /Звери/);
  assert.match(words(box()), /Одна камера/);
  relay.state.engine.set('a01', 'beasts');  // chosen while the body was another one
  relay.approved(move, 0, move.steps[0][0]);
  await settled();
  assert.equal(sent.length, 1);
  assert.notEqual(sent[0].params.engine, 'beasts');
  assert.equal(sent[0].params.camera_mode, 'static');
});

test('a bird has no engine here, and an engine that is not set up says why', t => {
  const bird = stage(t, 'bird');
  assert.equal(bird.button(bird.box(), 'Снять движение с ролика'), undefined);
  assert.match(bird.words(bird.box()), /для существа другие пути/);
  const quad = stage(t, 'quad', { off: 'не указаны веса' });
  assert.match(quad.words(quad.box()), /не указаны веса/);
  assert.equal(quad.button(quad.box(), 'Снять движение с ролика').attrs.disabled, true);
});

test('without a video a beast is offered to get one, also in «Сделать»', t => {
  const { relay, words, button, box } = stage(t, 'quad', { steps: [[], [], [], []], now: 0 });
  assert.ok(button(box(), 'Заказать ролик'));
  relay.state.how = { code: 'a01', way: 'film' };
  relay.state.text.to = 'a01'; relay.state.text.seen = 'a01';
  const form = relay.captureForm();
  assert.ok(button(form, 'Заказать или положить ролик'));
  assert.match(words(form), /Шаг и бег/);
});

test('an accepted capture of a beast goes onto the character by itself, a file an agent brought does not', async t => {
  const take = note => [[{ key: VIDEO, video: VIDEO, modified: 1, verdict: 'like' }], [{ key: 'companion:take.glb', model: 'companion:take.glb', modified: 2, note, verdict: 'like' }], [], []];
  const own = stage(t, 'quad', { steps: take('Захват · Задание j-1234'), now: 2 });
  own.relay.approved(own.move, 1, own.move.steps[1][0]);
  await settled();
  assert.deepEqual(own.baked, ['a01']);
  const brought = stage(t, 'quad', { steps: take('Прочитано с ролика на его риге'), now: 2 });
  brought.relay.approved(brought.move, 1, brought.move.steps[1][0]);
  await settled();
  assert.deepEqual(brought.baked, []);
});

test('what the board would refuse is not offered: the button waits and says what to accept', t => {
  const film = verdict => [{ key: VIDEO, video: VIDEO, modified: 1, verdict }], take = verdict => [{ key: 'companion:take.glb', model: 'companion:take.glb', modified: 2, note: 'Захват · Задание j-1234', verdict }];
  for (const kind of ['quad', 'human']) {
    const early = stage(t, kind, { steps: [film(''), [], [], []], now: 0 });
    assert.equal(early.button(early.box(), 'Снять движение с ролика').attrs.disabled, true, kind);
    early.relay.state.how = { code: 'a01', way: 'film' }; early.relay.state.text.to = 'a01'; early.relay.state.text.seen = 'a01';
    const form = early.relay.captureForm();
    assert.equal(early.button(form, 'Снять движение с ролика').attrs.disabled, true, kind);
    assert.match(early.words(form), /Сначала нажмите «Принять» на этапе «Видео»/);
    const again = stage(t, kind, { steps: [film('like'), take('rework'), [], []] });
    assert.equal(again.button(again.box(1), kind === 'quad' ? 'Снять движение ещё раз' : 'Снять заново').attrs.disabled, false, 'an accepted video is taken as often as one likes');
    const waiting = stage(t, kind, { steps: [film('like'), take(''), [], []] }), page = waiting.box(1);
    assert.equal(waiting.button(page, 'Перенести на персонажа').attrs.disabled, true, kind);
    assert.match(waiting.words(page), /После «Принять» оно само перейдёт/);
    const taken = stage(t, kind, { steps: [film('like'), take('like'), [], []], now: 2 });
    assert.equal(taken.button(taken.box(1), 'Перенести на персонажа').attrs.disabled, false, kind);
  }
});
