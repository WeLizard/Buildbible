// «Модель по картинке»: a picture by words, three views cut out of it, a 3D model by a picture, new textures for a model (V-170).
// Four steps of one way; a result goes to the next step by one press. The work is done by the operations named in rules.mjs.
import { api, bar, button, el, fileName, hasCyrillic, icon, link, number, projectOf, redraw, remembered, segmented, setChildren, slider, toast, when } from '/static/kit/kit.mjs';
import { enginePicker, enginesOf, filePicker, fileRow, keepButton, miniCard, orders, pageTakes, takesDrop, thingLink } from '/static/kit/work.mjs';
import { modelView } from '/static/kit/model.mjs';
import { cutter } from './cutter.mjs';
import * as R from './rules.mjs';

let loaded = Promise.resolve();  // the first reading of the project: the list of files waits for it too
const project = projectOf(new URLSearchParams(location.search).get('project') || '');
const memory = remembered(`bb-image3d:${project.scope}`), kept = memory.value;
const S = {
  mode: Object.hasOwn(R.OPS, kept.mode) ? kept.mode : 'picture',
  forms: {
    picture: { engine: '', prompt: '', view: R.SHEET, size: '', seed: 1, look: true, ...kept.forms?.picture },
    model: { engine: '', faces: 5000, texture: true, seed: 1, ...kept.forms?.model }, texture: { engine: '', seed: 1, ...kept.forms?.texture },
  },
  /** What each step works on: base — the look to keep, sheet — three views in one picture, face — the picture of the model, mesh and sample — what is painted and by what. */
  from: { base: null, sheet: null, face: null, mesh: null, sample: null, ...(!project.thing && kept.from) },
  shown: { picture: '', split: '', model: '', texture: '', ...(!project.thing && kept.shown) },
  jobs: [], assets: [], ops: {}, all: false, high: false, map: 'preview',
};
const keep = () => memory.keep({ mode: S.mode, forms: S.forms, shown: S.shown, from: Object.fromEntries(Object.entries(S.from).filter(([, f]) => f && !f.file)) });
const small = (path, root = 'companion') => project.url(root, path, '&small=320');

// ---- what the steps work on ------------------------------------------------------------------------------------------------------

const PLACES = {
  base: { words: 'Опорная картинка', note: 'Необязательно. С ней новый рисунок держит тот же облик.', kind: 'image' },
  sheet: { words: 'Лист трёх видов', note: 'Персонаж нарисован три раза в ряд.', kind: 'image' },
  face: { words: 'Картинка для модели', note: 'Лучше фас целиком, на ровном фоне. По профилю модель выйдет плоской.', kind: 'image' },
  mesh: { words: 'Модель', note: 'GLB: одна сетка, одна чистая развёртка, до 10 000 треугольников, без скелета.', kind: 'model' },
  sample: { words: 'Картинка-образец', note: 'По ней модель получит новые цвета.', kind: 'image' },
};
const FITS = { image: f => f.type.startsWith('image/') || R.PICTURE_FILE.test(f.name), model: f => R.MODEL_FILE.test(f.name) };
/** The place that takes a file dropped anywhere on the step or pasted. */
const FIRST = { picture: ['base'], split: ['sheet'], model: ['face'], texture: ['sample', 'mesh'] };

function put(place, source) {
  const was = S.from[place];
  S.from[place] = source; keep();
  if (was?.file && !Object.values(S.from).some(f => f?.url === was.url)) URL.revokeObjectURL(was.url);  // the picture of the model is the sample of the next step too
  if (place === 'sheet') openSheet(true); else if (place === 'mesh') S.shown.texture = ''; else if (place === 'face') S.shown.model = '';  // what is on the right was made of what is on the left
  paintStage(); desk.paint();
}
const ownFile = (place, file) => put(place, { title: file.name, url: URL.createObjectURL(file), file });

function choose(place) {
  const { kind, words } = PLACES[place];
  let files = [];
  const take = source => { window_.close(); put(place, source); };
  const url = (root, path) => project.url(root, path), fits = query => (...words_) => !query || words_.join(' ').toLowerCase().includes(query);
  const one = kind === 'image'
    ? (title, note, thumb, source) => el('li', {}, miniCard({ picture: thumb, title, note, on: () => take(source) }))
    : (title, note, thumb, source) => fileRow(title, note, () => take(source), icon('cube', 18));
  const made = () => S.jobs.filter(j => j.status === 'preview' && R.stepOf(j.operation)).flatMap(j => Object.entries(j.outputs).filter(([name, o]) => name !== 'orm' && (kind === 'image' ? R.PICTURE_FILE : R.MODEL_FILE).test(o.file)).map(([name]) => [j, project.made(j, name, R.titleOf(j, name, S.jobs))]));
  const window_ = filePicker({
    label: words, accept: kind === 'image' ? 'image/png,image/jpeg,image/webp' : '.glb', empty: kind === 'image' ? 'В проекте пока нет картинок. Возьмите файл с компьютера.' : 'В проекте пока нет моделей GLB. Возьмите файл с компьютера.',
    class: kind === 'image' ? 'mp-wide' : '', own: file => ownFile(place, file), read: async () => { files = (await project.find(kind)).files || []; await loaded; },
    parts: query => {
      const has = fits(query), look = kind === 'image' ? 'k-pics' : 'k-list', wanted = kind === 'image' ? R.PICTURE_FILE : R.MODEL_FILE;
      return [
        ['Сделано здесь', made().filter(([, s]) => has(s.title)).slice(0, query ? 60 : 12).map(([j, s]) => one(s.title, when(j.at), small(s.path), s)), look],
        ['Файлы в работе', S.assets.filter(a => wanted.test(a.file) && has(a.asset, a.file)).slice(0, 60).map(a => one(a.asset, '', small(a.file), { title: a.asset, url: url('companion', a.file), path: a.file, sha: a.sha, ref: `${a.asset}@${a.sha}` })), look],
        ['Файлы проекта', files.filter(f => wanted.test(f.path) && has(f.path)).slice(0, 120).map(f => one(fileName(f.path), kind === 'image' ? '' : f.path, small(f.path, 'product'), { title: fileName(f.path), url: url('product', f.path), root: 'product', path: f.path })), look],
      ];
    },
  });
}

/** A place for one file: what lies there, or an invitation to put something. */
function place(name, ...more) {
  const { words, note, kind } = PLACES[name], held = S.from[name], act = () => choose(name);
  const body = !held ? el.action({ class: 'mp-drop', on: act }, icon(kind === 'image' ? 'make' : 'cube', 30), el('span', {}, kind === 'image' ? 'Перетащите картинку, вставьте из буфера или выберите' : 'Перетащите GLB или выберите'))
    : kind === 'image' ? el.action({ class: 'mp-held', title: `${held.title}. Заменить`, on: act }, el('img', { src: held.url, alt: held.title, on: { error: ev => { ev.target.replaceWith(el('span', { class: 'k-note' }, 'Файла больше нет: выберите другой')); } } }))
      : el.action({ class: 'mp-held is-file', title: 'Заменить', on: act }, icon('cube', 26), el('span', {}, held.title));
  return takesDrop(el('section', { class: 'mp-place', 'aria-label': words }, el('h3', {}, words), body, held ? null : el.note({}, note),
    el('div', { class: 'mp-place-acts' }, more, button(held ? 'Заменить' : 'Выбрать / с ПК', { class: 'is-small', on: act }, 'folder'),
      held ? button('', { class: 'is-small is-sign', 'aria-label': `Убрать: ${words}`, title: 'Убрать', on: () => put(name, null) }, 'close') : null)), FITS[kind], file => ownFile(name, file));
}

// ---- the stage: what the step is made of and what came out ------------------------------------------------------------------------

const stage = el('section', { class: 'k-panel mp-stage' }), scene = modelView({ empty: 'Здесь будет модель' }), sheet = cutter({ changed: line => { if (line) C.mine = true; drawTools(); desk.paint(); } });
const C = { mine: false, url: '', said: '' };  // the lines were moved by him; the sheet that is open; what went wrong with it
const jobOf = step => S.jobs.find(j => j.id === S.shown[step] && j.status === 'preview');
const heldAs = sha => S.assets.find(a => a.sha === sha);

/** The heading over a result: its name, what can become of it, the way on. */
function head(title, job, files, next) {
  const note = el.note({ class: 'mp-told', hidden: true, 'aria-live': 'polite' }), tell = (words, bad) => { note.hidden = !words; note.className = `${bad ? 'k-bad' : 'k-note'} mp-told`; setChildren(note, words); };
  const [first] = files || [];
  return [el('div', { class: 'mp-head' }, el('h2', {}, title), job ? el('div', { class: 'mp-acts' },
    thingLink(project, files, job.params?.prompt || R.titleOf(job, '', S.jobs), tell),
    files.length === 1 ? button('Сохранить', { class: 'is-small', title: 'Сохранить файл на компьютер', on: () => save(first) }, 'save') : null,
    files.length === 1 ? keepButton(project, { job: job.id, output: first.output, name: R.nameOf(job, first.output, S.jobs), held: heldAs(first.sha), done: async () => { await read(); paintStage(); }, failed: words => tell(words, true) }) : null,
    next || null) : null), note];
}
function save(file) { const a = el('a', { href: file.url, download: fileName(file.path) }); document.body.append(a); a.click(); a.remove(); }
const onward = (words, go) => button(words, { class: 'is-small mp-next', on: go }, 'next');
const filesOf = (job, names) => names.filter(([name]) => job.outputs[name]).map(([name, label]) => ({ ...project.made(job, name, R.titleOf(job, name, S.jobs)), output: name, label, role: S.ops[S.mode]?.roles?.[name] || '' }));
const engineWords = job => { const e = enginesOf(S.ops[R.stepOf(job.operation)]).find(x => x.id === job.params?.engine); return e?.name || job.params?.engine || ''; };
const madeWith = (job, ...more) => el.note({}, [engineWords(job), ...more, when(job.at)].filter(Boolean).join(', '));

function paintStage() {
  stage.dataset.step = S.mode;
  redraw(stage, { picture: pictureStage, split: splitStage, model: modelStage, texture: textureStage }[S.mode]);
  paintMade();
}

function pictureStage() {
  const f = S.forms.picture, job = jobOf('picture'), files = job && filesOf(job, [['picture', R.viewWords(job.params.view)]]), row = job?.params.view === R.SHEET;
  const look = S.from.base ? el.toggle({ title: 'Выключите, чтобы нарисовать без оглядки на неё' }, el.check({ checked: f.look, on: { change: ev => { f.look = ev.target.checked; keep(); desk.paint(); } } }), 'Держать облик') : null;
  const next = job && (row ? onward('На разрезку', () => { put('sheet', files[0]); steps.go('split'); }) : onward('В 3D-модель', () => { put('face', files[0]); steps.go('model'); }));
  setChildren(stage, el('div', { class: 'mp-given' }, place('base', look)),
    el('div', { class: 'mp-result' }, head(job ? (row ? 'Лист трёх видов' : R.viewWords(job.params.view) === 'По описанию' ? 'Картинка' : R.viewWords(job.params.view)) : 'Картинка', job, files, next),
      el('div', { class: 'mp-body' }, job ? el('a', { class: `mp-picture${row ? ' is-row' : ''}`, href: files[0].url, target: '_blank', rel: 'noopener', title: 'Открыть в полный размер' }, el('img', { src: files[0].url, alt: files[0].title })) : el.note({}, 'Опишите ниже, что нарисовать. Для модели берите «3 вида»: лист сразу уйдёт на разрезку.')),
      job ? el('div', { class: 'mp-under' }, el('p', { class: 'mp-words' }, `«${job.params.prompt}»`), madeWith(job, job.params.seed !== undefined && !enginesOf(S.ops.picture).find(e => e.id === job.params.engine)?.idle.includes('seed') ? `вариант ${job.params.seed}` : ''),
        link('Взять эти слова', () => { Object.assign(f, { prompt: job.params.prompt, view: job.params.view || f.view, size: job.params.size || f.size, seed: job.params.seed ?? f.seed, engine: job.params.engine }); keep(); drawForm(); }, { title: 'Описание, ракурс, кадр и номер встанут в форму ниже' })) : null));
}

/** The sheet of the second step is opened; ``cut`` — and cut at once: the lines are found by the operation itself. */
async function openSheet(cut = false) {
  const from = S.from.sheet;
  C.url = from?.url || ''; C.mine = false; C.said = '';
  if (cut) S.shown.split = '';
  try { if (!await sheet.show(C.url)) return; } catch (e) { C.said = 'Картинка не прочиталась: файла больше нет или он повреждён'; paintStage(); return; }
  if (C.url !== S.from.sheet?.url) return;
  linesOf(jobOf('split')); drawTools(); desk.paint();
  if (cut && S.mode === 'split') desk.run();
}
const reports = new Map();
const reportOf = job => { if (!reports.has(job.id)) reports.set(job.id, api(project.url('companion', `jobs/${job.id}/${job.outputs.report.file}`)).catch(() => null)); return reports.get(job.id); };
/** The lines a sheet was really cut by. */
async function linesOf(job) {
  if (!job || C.mine || (S.from.sheet?.sha && job.inputs.image?.sha !== S.from.sheet.sha)) return;
  const report = await reportOf(job);
  if (report?.cuts && report.width === sheet.state.width && !C.mine) { sheet.state.cuts = [...report.cuts]; sheet.paint(); }
}

function splitStage() {
  const job = jobOf('split'), files = job && filesOf(job, R.PARTS), said = el.note({});
  if (S.from.sheet && C.url !== S.from.sheet.url) openSheet();
  if (job) { linesOf(job); reportOf(job).then(r => { said.textContent = R.splitSaid(r, job.params); }); }
  const view = f => { const held = heldAs(f.sha);
    return el('figure', { class: 'mp-view' }, el('a', { href: f.url, target: '_blank', rel: 'noopener', title: 'Открыть в полный размер' }, el('img', { src: f.url, alt: f.label })), el('figcaption', {}, el('b', {}, f.label), held ? el('small', { class: 'k-held' }, icon('tick', 13)) : null, link('Сохранить', () => save(f)))); };
  setChildren(stage, el('div', { class: 'mp-sheet' }, S.from.sheet ? [el('div', { class: 'mp-head' }, el('h2', { title: S.from.sheet.title }, S.from.sheet.title), button('Заменить', { class: 'is-small', on: () => choose('sheet') }, 'folder')),
    C.said ? el('p', { class: 'k-bad' }, C.said) : el('div', { class: 'mp-cut-room' }, sheet.node)] : place('sheet')),
  el('div', { class: 'mp-result' }, head('Фас, профиль, спина', job, files, job && onward('Фас в 3D-модель', () => { put('face', files[0]); steps.go('model'); })),
    job ? el('div', { class: 'mp-views' }, files.map(view)) : el('div', { class: 'mp-body' }, el.note({}, 'Здесь появятся три отдельные картинки на одном холсте.')), said));
}

/** One scene for two steps: it is moved to the one that is open and shows the model only when it has changed. */
function inScene(source) { if (!source) scene.clear(); else if (scene.url !== source.url) scene.show({ url: source.url }); return scene.node; }

function modelStage() {
  const job = jobOf('model'), files = job && filesOf(job, [['model', 'Модель'], ['high_poly', 'Детальная модель']]), high = files?.length > 1 && S.high, now = files && [files[high ? 1 : 0]];
  setChildren(scene.extra, files?.length > 1 ? segmented('Какая модель', [['', 'Для игры'], ['high', 'Детальная', null, 'С неё запекались текстуры']], high ? 'high' : '', v => { S.high = Boolean(v); paintStage(); }) : null);
  setChildren(stage, el('div', { class: 'mp-given' }, place('face')),
    el('div', { class: 'mp-result' }, head(high ? 'Детальная модель' : '3D-модель', job, now), el('div', { class: 'mp-body is-scene' }, inScene(now?.[0])),
      job ? el('div', { class: 'mp-under' }, madeWith(job, job.params.faces && !enginesOf(S.ops.model).find(e => e.id === job.params.engine)?.idle.includes('faces') ? `граней не больше ${number(job.params.faces)}` : '')) : null));
}

function textureStage() {
  const job = jobOf('texture'), files = job && filesOf(job, [['preview', 'Модель для просмотра'], ['basecolor', 'Цвет'], ['orm', 'ORM']]), shown = files?.find(f => f.output === S.map) || files?.[0], flat = shown && shown.output !== 'preview';
  const pick = files ? segmented('Что показать', [['preview', 'Модель'], ['basecolor', 'Цвет'], ['orm', 'ORM', null, 'Зелёный канал — шероховатость, синий — металл']], shown.output, v => { S.map = v; paintStage(); }) : null;
  setChildren(scene.extra);
  setChildren(stage, el('div', { class: 'mp-given' }, place('mesh'), place('sample')),
    el('div', { class: 'mp-result' }, head(job ? 'Новые текстуры' : 'Модель до раскраски', job, shown && [shown], null), pick,
      el('div', { class: `mp-body${flat ? '' : ' is-scene'}` }, flat ? el('a', { class: 'mp-picture', href: shown.url, target: '_blank', rel: 'noopener' }, el('img', { src: shown.url, alt: shown.label })) : inScene(shown || S.from.mesh)),
      job ? el('div', { class: 'mp-under' }, madeWith(job), files.length > 1 ? thingLink(project, files, '', () => {}) : null) : null));
}

// ---- the forms -----------------------------------------------------------------------------------------------------------------------

const form = el('section', { class: 'k-panel mp-form' }), runRow = el('div', { class: 'mp-run' });
const engineOf = step => { const all = enginesOf(S.ops[step]); return all.find(e => e.id === S.forms[step].engine) || all[0] || { id: '', name: '', idle: [], price: '', about: '' }; };
const update = (step, change, anew = false) => { Object.assign(S.forms[step], change); keep(); if (anew) drawForm(); else desk.paint(); };
const field = (label, ...body) => el('div', { class: 'k-field is-beside' }, el('span', { class: 'k-label' }, label), body);

/** The number of a variant with a die beside it; engines that make something new every time do not show it. */
function seed(step) {
  if (engineOf(step).idle.includes('seed')) return null;
  const input = el.textBox({ type: 'number', min: 0, max: 2147483647, value: S.forms[step].seed, 'aria-label': 'Номер варианта' });
  input.addEventListener('change', () => { input.value = R.seedOf(input.value); update(step, { seed: R.seedOf(input.value) }); });
  return el('div', { class: 'k-field is-beside', title: 'То же число даёт тот же результат, другое — новый' }, el('span', { class: 'k-label' }, 'Вариант'),
    el('div', { class: 'mp-seed' }, button('', { class: 'is-sign', 'aria-label': 'Другой вариант', title: 'Другой вариант', on: () => { input.value = 1 + Math.floor(Math.random() * 999999); update(step, { seed: Number(input.value) }); } }, 'dice'), input));
}
const engines = step => field('Движок', S.ops[step] ? enginePicker(S.ops[step], engineOf(step).id, engine => update(step, { engine }, true)) : el.note({}, 'Читаю движки…'));

function drawForm() {
  redraw(form, { picture: pictureForm, split: drawTools, model: modelForm, texture: textureForm }[S.mode]);
  desk.paint();
}

function pictureForm() {
  const f = S.forms.picture, op = S.ops.picture, engine = engineOf('picture'), sizes = R.sizesOf(op);
  if (sizes.length && !sizes.some(s => s[0] === f.size)) f.size = R.sizeFor(f.view, sizes.map(s => s[0]));
  const prompt = el.textArea({ class: 'mp-prompt', rows: 1, maxlength: 1000, value: f.prompt, placeholder: 'Серый кот в оливковом жилете, ровный светлый фон' });
  const tag = el('span', { class: 'k-tag', title: 'Модель понимает английский: русское описание переводится само', hidden: !engine.english || !hasCyrillic(f.prompt) }, 'RU→EN авто');
  prompt.addEventListener('input', () => { tag.hidden = !engine.english || !hasCyrillic(prompt.value); update('picture', { prompt: prompt.value }); });
  prompt.addEventListener('keydown', ev => { if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); desk.run(); } });
  setChildren(form, engines('picture'), field('Ракурс', segmented('Ракурс', R.viewsOf(op), f.view, view => update('picture', { view, size: R.sizeFor(view, sizes.map(s => s[0])) || f.size }, true), { class: 'is-free' })),
    el.field('Что нарисовать', el('span', { class: 'k-inside' }, prompt, tag)),
    el('div', { class: 'mp-line' }, sizes.length ? field('Кадр', segmented('Кадр', sizes, f.size, size => update('picture', { size }), { class: 'is-free' })) : null, seed('picture'), runRow));
}

function drawTools() {
  if (S.mode !== 'split') return;
  const c = sheet.state, byAreas = c.how === 'areas', again = () => { sheet.paint(); drawTools(); desk.paint(); };
  setChildren(form, el('div', { class: 'mp-line' }, field('Как резать', segmented('Как резать', [['lines', 'Двумя линиями', null, 'Виды стоят в ряд'], ['areas', 'Обвести каждый вид', null, 'Виды стоят не в ряд или касаются друг друга']], c.how, how => { c.how = how; again(); })),
    byAreas ? [field('Какой вид', segmented('Какой вид', R.PARTS.map(([id, words]) => [id, words, c.areas[id] ? 'tick' : null]), c.view, view => { c.view = view; sheet.paint(); })), field('Чем', segmented('Чем обводить', [['box', 'Рамка'], ['lasso', 'Лассо']], c.tool, tool => { c.tool = tool; })),
      Object.keys(c.areas).length ? button('Стереть', { class: 'is-small', on: () => { c.areas = {}; c.view = 'front'; again(); } }) : null]
      : C.mine ? button('Найти линии автоматически', { class: 'is-small', title: 'Забыть сдвинутые линии и разрезать заново', on: () => { C.mine = false; desk.run(); } }) : null, runRow));
}

function modelForm() {
  const f = S.forms.model, engine = engineOf('model'), has = name => !engine.idle.includes(name);
  setChildren(form, engines('model'), engine.about ? el.note({}, engine.about) : null, el('div', { class: 'mp-line' },
    has('faces') ? el('div', { class: 'mp-faces' }, slider('Граней не больше', { min: 0, max: R.FACES.length - 1, step: 1, value: R.nearFaces(f.faces), say: i => number(R.FACES[i]), change: i => update('model', { faces: R.FACES[i] }) })) : null,
    has('texture') ? el.toggle({}, el.check({ checked: f.texture, on: { change: ev => update('model', { texture: ev.target.checked }) } }), 'С текстурой') : null, seed('model'), runRow));
}
function textureForm() {
  const engine = engineOf('texture');
  setChildren(form, engines('texture'), engine.about ? el.note({}, engine.about) : null, el('div', { class: 'mp-line' }, seed('texture'), runRow));
}

// ---- the work ----------------------------------------------------------------------------------------------------------------------------

const desk = orders(project, {
  box: runRow, mode: () => S.mode, mark: step => S.from[{ picture: 'base', split: 'sheet', model: 'face', texture: 'mesh' }[step]],
  of: step => {
    const op = S.ops[step], problem = op ? op.problem || '' : '', engine = step === 'split' ? null : engineOf(step), f = S.forms[step], paidFor = engine ? { price: engine.price, engine: engine.name } : {};
    const twice = (params, refs) => (op && R.sameJob(S.jobs, R.OPS[step], params, refs) ? 'Точно такой уже есть: другой вариант даст кубик' : '');
    const ask = (words, refusal, params, inputs) => ({ words, problem, refusal: refusal || (op ? '' : 'Читаю движки…'), ...paidFor,
      remark: refusal || step === 'split' ? '' : twice(params, Object.fromEntries(Object.entries(inputs).map(([k, s]) => [k, s.sha || 'new']))),
      order: async () => { const refs = {}; for (const [k, s] of Object.entries(inputs)) refs[k] = await project.ref(s); return { operation: R.OPS[step], inputs: refs, params }; } });
    if (step === 'picture') return ask('Запустить', R.pictureRefusal(f), R.pictureOrder(f, engine), S.from.base && f.look ? { image: S.from.base } : {});
    if (step === 'split') { const c = { ...sheet.state, cuts: C.mine ? sheet.state.cuts : null }; return ask(jobOf('split') ? 'Разрезать заново' : 'Разрезать', S.from.sheet ? (C.said ? 'Выберите другую картинку' : R.splitRefusal(c)) : 'Выберите лист трёх видов', R.splitOrder(c), { image: S.from.sheet }); }
    if (step === 'model') return ask('Сделать модель', S.from.face ? '' : 'Выберите картинку', R.modelOrder(f, engine), { image: S.from.face });
    return ask('Раскрасить', S.from.mesh ? (S.from.sample ? '' : 'Выберите картинку-образец') : 'Выберите модель', { engine: engine.id, ...(engine.idle.includes('seed') ? {} : { seed: f.seed }) }, { model: S.from.mesh, image: S.from.sample });
  },
  done: async (step, job, given) => {
    await read();
    const now = S.from[{ picture: 'base', split: 'sheet', model: 'face', texture: 'mesh' }[step]];
    if (step !== 'picture' && now !== given) { paintMade(); return; }  // he has taken another file meanwhile: the result waits in the row below
    S.shown[step] = job.id; keep();
    if (step === 'split' && job.params.cuts === sheet.state.cuts?.join(',')) C.mine = false;  // moved once more meanwhile, the lines stay where he has put them
    if (S.mode === step) { paintStage(); drawForm(); stage.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } else paintMade();
  },
});

// ---- what was made ---------------------------------------------------------------------------------------------------------------------------

const made = el('section', { class: 'mp-made', 'aria-label': 'Что сделали инструменты' }), FEW = 8;
function paintMade() {
  const all = R.madeHere(S.jobs, S.assets), list = S.all ? all : all.slice(0, FEW);
  const more = all.length > FEW ? link(S.all ? 'Свернуть' : `Показать все: ${all.length}`, () => { S.all = !S.all; paintMade(); }) : null;
  setChildren(made, el('div', { class: 'mp-made-head' }, el('h2', {}, 'Что сделали инструменты'), more),
    list.length ? el('div', { class: 'k-minis' }, list.map(m => miniCard({ picture: m.picture && small(m.picture), sign: m.sign, title: m.title, at: m.at, shown: S.shown[m.step] === m.job.id && S.mode === m.step, on: () => open(m) }))) : el.note({}, 'Готовых файлов пока нет.'));
}
/** A result is opened together with what it was made of. */
function open({ job, step }) {
  const given = (place_, input) => { const s = R.givenTo(job, input, S.jobs, S.assets); S.from[place_] = s ? { ...s, url: project.url('companion', s.path) } : null; };
  if (step === 'picture' && job.inputs?.image) given('base', 'image');
  if (step === 'split') given('sheet', 'image');
  if (step === 'model') given('face', 'image');
  if (step === 'texture') { given('mesh', 'model'); given('sample', 'image'); }
  S.shown[step] = job.id; C.mine = false; keep();
  if (S.mode === step) turnTo(step); else steps.go(step);
  stage.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

// ---- the page -----------------------------------------------------------------------------------------------------------------------------------

async function read() {
  const [bench, jobs] = await Promise.all([project.workbench(), api(`${project.base}/jobs?limit=200`)]);
  S.jobs = project.jobs(jobs.jobs || []); S.assets = bench.assets || [];
  for (const [step, id] of Object.entries(R.OPS)) S.ops[step] = (bench.operations || []).find(o => o.id === id) || { problem: 'Этой операции нет в вашей BuildBible' };
}
function turnTo(step) {
  S.mode = step;
  if (step === 'texture' && !S.from.sample) S.from.sample = S.from.face;
  keep(); paintStage(); drawForm();
}

const app = document.getElementById('app');
const steps = bar({ chip: 'мастерская • 3D', kind: 'steps', modes: R.STEPS, active: S.mode, pick: turnTo, refresh: async () => { try { await read(); paintStage(); drawForm(); desk.resume(S.jobs, R.OPS); } catch (e) { desk.fail(S.mode, e.message); } } });
const placeFor = file => FIRST[S.mode].find(p => FITS[PLACES[p].kind](file));
pageTakes(placeFor, file => ownFile(placeFor(file), file), () => toast(S.mode === 'texture' ? 'Сюда подходят картинка-образец или модель GLB' : 'Сюда подходит картинка: PNG, JPEG или WebP', true));

if (!project.id) setChildren(app, el('p', { class: 'k-bad' }, 'Откройте инструмент из проекта: картинки и модели хранятся в нём.'));
else {
  for (const f of Object.values(S.from)) if (f && f.path) f.url = project.url(f.root || 'companion', f.path);
  setChildren(app, stage, form, made);
  turnTo(S.mode);
  loaded = read().then(async () => {
    if (!project.thing) for (const [step] of R.STEPS) S.shown[step] ||= step === 'picture' ? S.jobs.find(j => j.operation === R.OPS[step] && j.status === 'preview')?.id || '' : '';
    paintStage(); drawForm(); desk.resume(S.jobs, R.OPS);
    const source = await project.resourceFile('image-3d');
    if (source) {
      source.url = URL.createObjectURL(source.file);
      const [place, step] = source.kind === 'model' ? ['mesh', 'texture'] : source.role.startsWith('sheet.') ? ['sheet', 'split'] : ['face', 'model'];
      put(place, source);
      steps.go(step);
    }
  }).catch(e => desk.fail(S.mode, e.message));
}
