// «Проверка аниматора» on the tab «Набор», what it decides without a screen: whose animator is offered, which check is shown,
// where on the slider the red marks stand.
import test from 'node:test';
import assert from 'node:assert/strict';
import { animatorFor, breaksOf, checksOf, modelFor, mountGamecheck, CHECK } from '../src/buildbible/extensions/motion_studio/ui/bench/gamecheck.mjs';
import { mountGameset } from '../src/buildbible/extensions/motion_studio/ui/bench/gameset.mjs';
import { T, figure } from './motion_man.mjs';

globalThis.window ??= globalThis;
await import('../src/buildbible/web/words.js');  // the counting words, as the page loads them

Object.assign(document, { createElementNS: () => ({ setAttribute() {}, append() {}, appendChild() {} }), querySelectorAll: () => [], querySelector: () => null });  // icons
const el = (tag, props, ...kids) => ({ tag, props: props || {}, kids: kids.flat(9).filter(k => k !== null && k !== undefined && k !== false), get textContent() { return this.said ?? wordsOf(this.kids); }, set textContent(v) { this.said = v; }, removeAttribute() { this.value = null; } });
const wordsOf = n => (Array.isArray(n) ? n.map(wordsOf).join(' ') : n?.kids ? n.said ?? wordsOf(n.kids) : typeof n === 'object' ? '' : String(n ?? ''));
const all = n => (Array.isArray(n) ? n.flatMap(all) : n?.kids ? [n, ...all(n.kids)] : []);
const kit = { el, press: (words, on, more = {}) => el('button', { on: { click: on }, ...more }, words), section: (title, ...kids) => el('section', {}, el('h3', {}, title), ...kids), setChildren() {} };
const soon = () => new Promise(r => { setTimeout(r); });
const later = () => { let done, fail; const p = new Promise((a, b) => { done = a; fail = b; }); return Object.assign(p, { done, fail }); };

/** The section with everything around it pretended: `S` is what the page and the scene hold, `did` is what was asked of them. */
function sectionOf(t, more = {}) {
  const S = { pid: 'one', pack: { animator: 'play:fox.controller' }, files: { models: [], assets: [], searching: false }, animators: [{ path: 'play:fox.controller', name: 'fox', states: 3, modified: 0 }, { path: 'play:owl.controller', name: 'owl', states: 2, modified: 0 }],
    jobs: [], reports: {}, place: null, stands: true, shows: true, clips: async (url, ext, root, path) => ({ of: path }), ...more };
  const did = { drawn: 0, stood: [], shown: [], left: 0, toasts: [], asked: [], started: [] };
  const box = mountGamecheck({ ...kit, toast: words => did.toasts.push(words), relay: { rigRef: async who => `rig-${who.path}@1` },
    env: { pid: () => S.pid, files: () => S.files, fileUrl: (root, path) => `${root}:${path}`, studio: async action => { did.asked.push(action); if (S.deaf) throw new Error('нет ответа'); return { animators: await S.animators }; },
      jobs: { list: async () => { did.asked.push('jobs'); return S.jobs; }, waitsForRoom: () => false, cancel: async () => {}, start: async (op, inputs, params) => { did.started.push([inputs, params]); return { id: 'new', at: '2027', operation: op, params, inputs, finished: null, outputs: {} }; } } },
    character: () => ({ root: 'product', path: 'set.glb' }), track: () => 'лиса', pack: () => S.pack, save: async () => {}, states: () => 3, laying: () => Boolean(S.laying), stand: async who => { did.stood.push(who.path); return S.stands; }, readModel: (...a) => S.clips(...a),
    show: (file, name) => { did.shown.push([file.of, name]); S.place = S.shows ? { t: 0, seconds: 1 } : null; return S.place; }, shown: () => S.place, at() {}, said() {}, clear() {}, leave: () => { did.left += 1; S.place = null; }, repaint: () => { did.drawn += 1; } });
  const was = globalThis.fetch;
  t.after(() => { globalThis.fetch = was; });
  globalThis.fetch = async url => { const [, id] = /jobs\/([^/]+)\//.exec(url); if (S.torn) throw new Error('связь прервалась'); return { ok: true, json: async () => S.reports[id] }; };
  const words = () => wordsOf(box.panel()), button = name => all(box.panel()).find(n => n.tag === 'button' && wordsOf(n).includes(name));
  return { S, did, box, words, button, press: name => button(name).props.on.click() };
}
const place = (n, title) => ({ n, title, kind: 'arrow', where: '', parameters: {}, clip: `0${n} ${title}`, times_over: 2, findings: [{ what: 'Рывок', from_frame: 1, to_frame: 2, worst_frame: 2 }] });
const reportOf = (...places) => ({ fps: 30, character: { name: 'fox.glb' }, looked: { cases: 9 }, assumed: [], not_covered: [], notes: [], places });
const check = (id, at, animator, more = {}) => ({ id, at, operation: CHECK, params: { animator }, inputs: { character: { asset: 'fox', sha: 'aa' } }, status: 'preview', finished: 'x', outputs: { report: { file: 'report.json' }, clip_glb: { file: 'clip.glb' } }, ...more });

test('an animator is offered by the name of the character’s file, the nearest one', () => {
  const list = ['fox_red_long_animator', 'fox_red_animator', 'owl'].map(name => ({ name, path: `game/${name}.controller` }));
  assert.equal(animatorFor('Fox_red.glb', list), 'game/fox_red_animator.controller');
  assert.equal(animatorFor('wolf.glb', list), '', 'another’s animator is not guessed');
  assert.equal(animatorFor('', list), '');
});

test('the check is made on the model of the game the animator is called after', () => {
  const file = (path, more = {}) => ({ source: 'play', path, name: path.split('/').pop(), ...more });
  const models = [file('art/fox.glb'), file('art/fox_red.glb'), file('far/fox_red.glb', { modified: 9 }), file('art/fox_red.glb', { source: 'trials' }), file('art/fo.glb'), file('art/fox_red.json')];
  assert.deepEqual(modelFor('play:art/fox_red_animator.controller', models), { root: 'play', path: 'art/fox_red.glb' }, 'the nearest one with the longest name');
  assert.deepEqual(modelFor('play:art/FoxAnimator.controller', models), { root: 'play', path: 'art/fox.glb' });
  assert.equal(modelFor('play:art/owl.controller', models), null, 'a model of another is not guessed');
  assert.equal(modelFor('', models), null);
});

test('the newest check of this very animator is shown, the one at work beside it, a script of an agent is not a check of all', () => {
  const job = (id, at, more = {}) => ({ id, at, operation: CHECK, params: { animator: 'a.controller' }, finished: 'x', outputs: { report: { file: 'out/report.json' } }, ...more });
  const jobs = [job('1', '2026-01-01'), job('2', '2026-01-03'), job('3', '2026-01-04', { finished: null, outputs: {} }), job('4', '2026-01-05', { params: { animator: 'a.controller', script: { steps: [] } } }),
    job('5', '2026-01-06', { params: { animator: 'b.controller' } }), job('6', '2026-01-07', { operation: 'other' }), job('7', '2026-01-02', { params: { set_of: 'лиса' } }), job('8', '2026-01-08', { params: { set_of: 'сова' }, outputs: {} })];
  const said = checksOf(jobs, 'a.controller', 'лиса');
  assert.deepEqual([said.now.id, said.last.id, said.failed], ['3', '2', null]);
  assert.equal(checksOf(jobs, '', 'лиса').last.id, '7', 'the set of this group, not of another');
  assert.deepEqual([checksOf(jobs, '', 'сова').last, checksOf(jobs, '', 'сова').failed.id], [null, '8']);
});

test('a break is a stretch of the clip, inside it', () => {
  const [a, b] = breaksOf({ findings: [{ what: 'x', from_frame: 15, to_frame: 30 }, { what: 'y', from_frame: 58, to_frame: 90 }] }, 2);
  assert.deepEqual([a.from, a.to, b.to], [0.25, 0.5, 1]);
  assert.equal(breaksOf({ findings: [{ what: 'x', from_frame: 12, to_frame: 24 }] }, 1, 24)[0].to, 1, 'counted in the frames of the check');
});

test('the figure a check was made on is found by the copy taken into work', async t => {
  const { S, did, box, press } = sectionOf(t, { jobs: [check('a', '1', 'play:fox.controller')], reports: { a: reportOf(place(1, 'Шаг → Бег')) } });
  S.files.assets = [{ asset: 'fox', sha: 'old', file: 'assets/fox/1.glb' }, { asset: 'fox', sha: 'aa', file: 'assets/fox/2.glb' }];
  await box.sync(); await soon();
  await press('Шаг → Бег');
  assert.deepEqual([did.stood, did.shown, did.toasts], [['assets/fox/2.glb'], [['jobs/a/clip.glb', '01 Шаг → Бег']], []]);
});

test('the clips belong to their report: those of another animator are read anew', async t => {
  const { S, did, box, press } = sectionOf(t, { jobs: [check('a', '1', 'play:fox.controller'), check('b', '1', 'play:owl.controller')], reports: { a: reportOf(place(1, 'Шаг → Бег')), b: reportOf(place(1, 'Сон → Взлёт')) }, files: { models: [], assets: [{ asset: 'fox', sha: 'aa', file: 'fox.glb' }] } });
  await box.sync(); await soon();
  const slow = later();
  S.clips = () => slow;
  press('Шаг → Бег'); await soon();
  all(box.panel()).find(n => n.tag === 'select').props.on.change({ target: { value: 'play:owl.controller' } });
  assert.equal(did.left, 1, 'the place on its way is called off with its report');
  await soon();
  S.clips = async (url, ext, root, path) => ({ of: path });
  press('Сон → Взлёт'); slow.done({ of: 'late' }); await soon();
  assert.deepEqual(did.shown, [['jobs/b/clip.glb', '01 Сон → Взлёт']]);
});

test('whatever goes wrong with a place, the set comes back to the scene', async t => {
  const { S, did, box, press } = sectionOf(t, { jobs: [check('a', '1', 'play:fox.controller')], reports: { a: reportOf(place(1, 'Шаг → Бег')) }, files: { models: [], assets: [{ asset: 'fox', sha: 'aa', file: 'fox.glb' }] }, shows: false });
  await box.sync(); await soon();
  await press('Шаг → Бег');
  assert.deepEqual([did.left, did.toasts.length, box.state.open], [1, 1, 0]);
  S.stands = false;
  await press('Шаг → Бег');
  assert.deepEqual([did.left, did.toasts.length, box.state.open], [2, 1, 0], 'what did not open was told of by the bench');
  S.stands = true; S.clips = async () => { throw new Error('файла нет'); };
  await press('Шаг → Бег');
  S.clips = async () => ({ of: 'x' }); S.shows = true;
  await press('Шаг → Бег');
  assert.deepEqual([did.left, did.toasts.length, box.state.open], [3, 2, 1], 'a clip that was not read is read again');
});

test('while a check is at work only its line moves, and one an agent has begun is seen', async t => {
  const { did, box, words } = sectionOf(t, { jobs: [] });
  await box.sync(); await soon();
  const now = (text, fraction) => ({ ...check('a', '2', 'play:fox.controller', { finished: null, outputs: {}, status: 'running' }), progress: { text, fraction } });
  box.heard([now('Читаю клипы', 0.1), { id: 'z', operation: 'other' }]);
  assert.match(words(), /Читаю клипы/);
  box.panel();
  const { drawn } = did, { line } = box.state;
  box.heard([now('Проверяю: 5 из 9', 0.5)]);
  assert.deepEqual([did.drawn, line.text.textContent, line.bar.value], [drawn, 'Проверяю: 5 из 9', 0.5]);
  const asked = did.asked.length;
  box.heard([check('a', '2', 'play:fox.controller')]);
  assert.ok(did.drawn > drawn, 'its end is news');
  assert.deepEqual(did.asked.slice(asked), ['animators'], 'the animator may have changed since');
});

test('another animator is followed at once: its own check may be at work', async t => {
  const { S, box, words } = sectionOf(t, { jobs: [] });
  await box.sync(); await soon();
  S.jobs = [check('b', '2', 'play:owl.controller', { finished: null, outputs: {}, progress: { text: 'Проверяю сову' } })];
  all(box.panel()).find(n => n.tag === 'select').props.on.change({ target: { value: 'play:owl.controller' } });
  await soon();
  assert.match(words(), /Проверяю сову/);
});

test('a list that is not read is told of, and the set can be checked without it', async t => {
  const { S, did, box, words, button, press } = sectionOf(t, { deaf: true, pack: { animator: '' } });
  await box.sync();
  assert.match(words(), /Аниматоры игры не прочитаны: нет ответа/);
  assert.equal(button('Проверить').props.disabled, false);
  S.deaf = false;
  press('Прочитать ещё раз'); await soon();
  assert.ok(!/не прочитаны/.test(words()) && /fox/.test(words()));
  const { length } = did.asked;
  await box.sync();
  assert.deepEqual(did.asked.slice(length), ['jobs'], 'the folders of the game are not looked through at every turn');
  await box.sync(true);
  assert.ok(did.asked.slice(length + 1).includes('animators'), 'they are when the owner asks');
});

test('a check begun for one project says nothing in another', async t => {
  const { S, did, box, press } = sectionOf(t, { pack: { animator: '' } });
  await box.sync();
  press('Проверить'); S.pid = 'two'; box.forget(); await soon();
  assert.deepEqual([did.started.length, box.state.busy, box.state.jobs.length], [0, '', 0]);
});

test('the set of the project just opened is not read yet: news of the checks wait for it', async t => {
  const { S, box, words } = sectionOf(t, { pack: null, jobs: [check('a', '1', 'play:fox.controller')], reports: { a: reportOf(place(1, 'Шаг → Бег')) } });
  assert.doesNotThrow(() => box.heard([check('a', '1', 'play:fox.controller', { finished: null, outputs: {} })]));
  await box.sync(true); await soon();
  assert.equal(box.state.report, null, 'whose check to show is not known');
  S.pack = { animator: 'play:fox.controller' };
  await box.sync(); await soon();
  assert.match(words(), /Шаг → Бег/);
});

test('a report that was not read is read again when asked', async t => {
  const { S, words, box, press, button } = sectionOf(t, { torn: true, jobs: [check('a', '1', 'play:fox.controller')], reports: { a: reportOf(place(1, 'Шаг → Бег')) } });
  await box.sync(); await soon();
  assert.match(words(), /Итог проверки не прочитан: связь прервалась/);
  S.torn = false;
  press('Прочитать итог ещё раз'); await soon();
  assert.match(words(), /Шаг → Бег/);
  assert.equal(button('Прочитать итог ещё раз'), undefined);
});

test('while the set is being built its character is not taken out of the scene', async t => {
  const { S, did, box, button, press } = sectionOf(t, { laying: true, jobs: [check('a', '1', 'play:fox.controller')], reports: { a: reportOf(place(1, 'Шаг → Бег')) }, files: { models: [], assets: [{ asset: 'fox', sha: 'aa', file: 'fox.glb' }] } });
  await box.sync(); await soon();
  assert.equal(button('Шаг → Бег').props.disabled, true);
  await press('Шаг → Бег');  // a key may still reach the button that was there
  assert.deepEqual([did.stood, box.state.open], [[], 0]);
  S.laying = false;
  await press('Шаг → Бег');
  assert.equal(did.stood.length, 1);
});

/** The tab with a figure that only counts what is asked of it. */
async function tabOf(more = {}) {
  const S = { pid: 'one', here: true, presets: [], pack: { setOf: 'лиса', slots: [{ id: 'idle', title: 'Покой', candidates: [], accepted: { root: 'product', path: 'idle.glb', clipName: 'idle' } }] }, saved: 0, ...more };
  const did = { opened: [], halted: 0, said: [], toasts: [], played: 0 }, MAN = await figure();
  const B = { file: { key: 'product:fox.glb', skinned: true }, perf: Object.create(MAN), doc: {}, playing: true, pie: { isOpen: false } };
  const groups = ['лиса', 'сова'].map(track => ({ track, group: track, names: [], steps: [[]], code: track, title: '' }));
  const set = mountGameset({ ...kit, toast: words => did.toasts.push(words), bench: B, three: T, stage: () => null, moves: { state: { data: { movements: groups } }, current: () => null, titleOf: m => m.code },
    relay: { wayOf: () => ({ character: 'product:fox.glb' }), characterOf: () => ({ root: 'product', path: 'fox.glb' }), rigRef: async () => S.rig ?? '', characterSelect: () => null },
    env: { pid: () => S.pid, pack: () => S.pack, presets: () => S.presets, knowing: () => S.knowing, savePack: async () => { S.saved += 1; }, files: () => ({ models: [], assets: [], searching: false }), studio: async () => ({ animators: [] }), jobs: { list: async () => [], waitsForRoom: () => false, start: S.start, one: async () => null, watch() {} }, fileUrl: (r, p) => p, stem: x => x, ...S.env },
    settings: () => ({}), here: () => S.here, play: on => { B.playing = on; did.played += 1; }, open: async who => { did.opened.push(who.path); const ok = await (S.coming ?? true); if (ok) { B.file = { key: `${who.root}:${who.path}`, skinned: true }; B.perf = Object.create(MAN); set.loose(); } return ok; },
    halt: () => { did.halted += 1; }, begin() {}, fresh() {}, leaveWatch() {}, readModel: async () => ({}), said: words => did.said.push(words), clear() {}, showLeft() {}, repaint() {} });
  const G = set.state, stands = () => { G.anim = { perf: B.perf, layers: [], ready: new Set(), clips: new Map(), stop() {}, forget() {}, setPhysics() {}, go() {}, ask: id => { did.asked = id; return true; } }; };
  stands();
  return { S, did, set, B, G, stands };
}

test('keys: a place of the check has its own, Shift and the arrows do not shut it', async () => {
  const { set, B, G } = await tabOf(), key = (code, more = {}) => set.key({ code, ...more }, true);
  Object.assign(G, { guest: true, place: { t: 0.5, seconds: 1 } });
  assert.equal(key('ShiftLeft'), false); assert.equal(key('KeyW'), false);
  assert.ok(key('ArrowRight') && Math.abs(G.place.t - 16 / 30) < 1e-9 && !B.playing, 'a frame on, and it stands there');
  assert.ok(key('ArrowLeft', { shiftKey: true }) && Math.abs(G.place.t - 6 / 30) < 1e-9);
  key('ArrowLeft', { shiftKey: true });
  assert.equal(G.place.t, 0, 'not before its beginning');
  B.pie.isOpen = true;
  assert.equal(key('Escape'), false, 'the menu over the scene goes first');
  B.pie.isOpen = false;
  assert.ok(key('Escape') && !G.place && !G.guest);
});

test('a place shut while its figure is on the way: the figure is not waited for and the set stands again', async () => {
  const { S, did, set, B, G } = await tabOf(), coming = later();
  S.coming = coming;
  S.pack.animator = 'play:owl.controller';
  // what the section does when a place is opened and shut at once
  const stood = set.stand({ root: 'product', path: 'owl.glb' });
  assert.ok(G.guest && G.coming);
  assert.ok(set.key({ code: 'Escape' }, true));
  assert.deepEqual([did.halted, G.guest, G.coming], [1, false, null]);
  coming.done(false);
  assert.equal(await stood, false);
  assert.equal(B.file.key, 'product:fox.glb');
});

test('a place on another figure: when it is over the character of the set comes back, and nothing is said under a set without clips', async () => {
  const { S, did, set, G, stands } = await tabOf();
  S.pack.slots[0].accepted = null;
  assert.equal(await set.stand({ root: 'product', path: 'owl.glb' }), true);
  assert.ok(G.guest, 'the figure that has come is still the guest of the place');
  set.key({ code: 'Escape' }, true);
  await soon(); await soon();
  assert.deepEqual(did.opened, ['owl.glb', 'fox.glb']);
  stands(); did.said.length = 0;
  Object.assign(G, { guest: true, place: { t: 0, seconds: 1 } });
  set.key({ code: 'Escape' }, true);
  assert.deepEqual(did.said, ['']);
});

test('a place opened before the set has its clips: when it is over they are read', async () => {
  const { S, set, B, G } = await tabOf(), learned = [];
  Object.assign(G.anim, { learn: (s, it) => { learned.push([s.id, it.file === B.file]); G.anim.ready.add(s.id); }, step() {}, pose() {} });
  Object.assign(G, { guest: true, place: { t: 0, seconds: 1 } });
  B.file = { ...B.file, path: 'fox.glb', clips: [new T.AnimationClip('idle', 1, [])] };
  S.pack.slots[0].accepted = { root: 'product', path: 'fox.glb', clipName: 'idle' };
  set.key({ code: 'Escape' }, true);
  for (let i = 0; i < 5; i += 1) await soon();
  assert.deepEqual(learned, [['idle', true]]);
});

test('while a place is shown the set neither starts nor puts the figure into its rest', async () => {
  const { did, B, G, set } = await tabOf(), went = [];
  G.anim.go = id => went.push(id);
  Object.assign(G, { guest: true, place: { t: 0, seconds: 1 } });
  await set.give(null, 'idle', 'made/new.glb', 'idle');
  for (let i = 0; i < 5; i += 1) await soon();
  assert.deepEqual([went, did.said, Boolean(G.place), B.file.key], [[], [], true, 'product:fox.glb']);
});

test('a figure that comes while the clips are being read takes their line away', async () => {
  const { S, set, G } = await tabOf();
  G.reading = 'Читаю клипы: 3 из 9';
  assert.equal(await set.stand({ root: 'product', path: 'owl.glb' }), true);
  assert.equal(G.reading, '');
  assert.equal(S.saved, 0);
});

test('the set is built on its own character, and stops when another comes or the project is changed', async t => {
  const was = globalThis.fetch, sent = [], specs = [], more = { rig: later() };
  t.after(() => { globalThis.fetch = was; });
  globalThis.fetch = async (url, more) => (url === 'fox.glb' ? { ok: true, arrayBuffer: async () => new ArrayBuffer(8) } : was(url, more));  // the figure itself is read for real
  const build = tab => all(tab.set.right()).find(n => n.tag === 'button' && /^Собрать/.test(wordsOf(n))).props.on.click();
  const tabFor = async () => {
    const tab = await tabOf({ rig: more.rig, env: { importFile: async (root, path) => { sent.push(path); return `${path}@1`; }, saveJson: async (name, file, body) => { specs.push(body); return { asset: name, sha: '1' }; } },
      start: async () => ({ id: 'job' }) });
    tab.S.pack.slots[0].accepted = { root: 'product', path: 'fox.glb', clipName: 'idle' };
    tab.B.file = { key: 'product:fox.glb', path: 'fox.glb', skinned: true, clips: [new T.AnimationClip('idle', 1, [])] };
    return tab;
  };
  const one = await tabFor();
  build(one);
  assert.equal(one.G.laying, true);
  for (let i = 0; i < 4; i += 1) await soon();
  assert.deepEqual([one.G.laying, sent], [false, ['fox.glb']], 'the clips are ready: the scene is free');
  one.B.file = { ...one.B.file, key: 'product:owl.glb' };  // a place of the check may be looked at while the rest goes on
  more.rig.done('fox@1'); for (let i = 0; i < 4; i += 1) await soon();
  assert.deepEqual([specs.length, specs[0].clips.map(c => c.slot), one.S.pack.exportRun?.job], [1, ['idle'], 'job']);

  const two = await tabFor();
  build(two); two.S.pid = 'other';
  for (let i = 0; i < 4; i += 1) await soon();
  assert.match(two.did.toasts.join(), /вы открыли другой проект/);
  const three = await tabFor();
  build(three); three.B.file = { ...three.B.file, key: 'product:owl.glb' };
  for (let i = 0; i < 4; i += 1) await soon();
  assert.match(three.did.toasts.join(), /встал другой персонаж/);
  assert.deepEqual([two.G.laying, three.G.laying, two.G.building, three.G.building, specs.length], [false, false, '', '', 1]);
});

test('the set of a new group waits for the list of states instead of being kept with one', async () => {
  const { S, did, set, G } = await tabOf(), known = later();
  S.knowing = known;
  const choose = () => all(set.left()).find(n => n.tag === 'select').props.on.change({ target: { value: 'сова' } });
  choose(); await soon();
  assert.equal(S.pack.setOf, 'лиса');
  assert.match(G.reading, /Узнаю/);
  S.presets = [{ title: 'Основа', slots: [{ id: 'idle', title: 'Покой' }, { id: 'walk', title: 'Шаг' }] }];
  known.done(); await soon();
  assert.deepEqual([S.pack.setOf, S.pack.slots.map(s => s.id)], ['сова', ['idle', 'walk']]);
  const other = await tabOf({ knowing: Promise.resolve() });
  await assert.rejects(other.set.give('сова', 'idle', 'x.glb', 'x'), /список состояний не прочитан/);
  assert.equal(other.S.pack.setOf, 'лиса', 'the list was not read: nothing is begun');
  assert.equal(did.toasts.length, 0);
});
