// «Видео и GIF»: a film, a GIF or an archive of pictures becomes a smaller MP4, a set of pictures or an animation
// (extensions/workbench/video_compress.py, video_gif.py). What it was and what came of it stand side by side and go together.
import { api, bar, button, el, icon, inside, link, projectOf, redraw, remembered, segmented, setChildren, slider, stem, when } from '/static/kit/kit.mjs';
import { filePicker, fileRow, keepButton, orders, pageTakes, takesDrop, thingLink } from '/static/kit/work.mjs';
import { framesPanel } from './frames.mjs';
import { framesOf } from './gif.mjs';
import * as R from './rules.mjs';
import { filmView, imageView, reelView, stage } from './stage.mjs';
import { strip } from './strip.mjs';

const asked = new URLSearchParams(location.search), project = projectOf(asked.get('project') || ''), memory = remembered(`bb-video:${project.scope}`), kept = memory.value;
const S = {
  mode: Object.hasOwn(R.OPS, kept.mode || '') ? kept.mode : 'squeeze', form: Object.fromEntries(Object.keys(R.START).map(m => [m, { ...R.START[m], ...kept.form?.[m] }])), ref: kept.ref || '',
  source: null, range: { from: 0, to: 0 }, delays: null, result: null, jobs: [], assets: [], problems: {}, files: null, turn: 0, more: false,
  marks: { ...kept.marks },   // {job: [ms, …]} of the pictures he has gone through: how long each stands, below zero when it is not taken
};
const keep = () => memory.keep({ mode: S.mode, form: S.form, ref: S.source?.ref || S.ref, marks: S.marks });
const facts = () => S.source?.facts || null, form = () => S.form[S.mode];
// The pictures of a GIF or of an archive have their own time: how often they were taken from the last film is not asked of them.
const rateField = () => (facts() && facts().kind !== 'film' ? 'drawn' : 'fps'), formOf = mode => ({ ...S.form[mode], fps: S.form[mode][rateField()] || 0 });

// ---- the parts that stand still ---------------------------------------------------------------------------------------------------
const told = el('div', { class: 'vg-said', hidden: true }), sourceName = el('b', {}), sourceFacts = el('span', { class: 'vg-facts' });
const sourceRow = el('section', { class: 'k-panel vg-source', 'aria-label': 'Исходный файл' }, icon('film', 18), el('span', { class: 'vg-what' }, sourceName, sourceFacts), button('Выбрать файл', { class: 'is-small', 'data-id': 'choose', on: choose }, 'folder'), el('span', { class: 'vg-drop' }, icon('down', 15), 'или перетащите его сюда'));
const show = stage({ seen: t => { line.at(t); frames.at(t); setChildren(show.time, `${R.moment(t)} / ${R.moment(facts()?.seconds || 0)}`); } });
const line = strip({ seek: t => { show.rest(); show.go(t); }, change: (range, side) => { S.range = range; show.stretch(range.from, range.to); show.rest(); show.go(side === 'from' ? range.from : Math.max(range.from, range.to - .02)); paintForm(); } });
const whole = button('Весь ролик', { class: 'is-small', on: () => { S.range = { from: 0, to: facts().seconds }; line.set(facts().seconds, frameLong(), S.range); show.stretch(0, facts().seconds); paintForm(); } });
show.tools.insertBefore(whole, show.tools.querySelector('.vg-gap'));
const compare = el('section', { class: 'k-panel vg-compare', 'aria-label': 'Сравнение и обрезка' }, el.panelHead(el('h2', {}, 'Сравнение и обрезка')), el('div', { class: 'vg-compare-body' }, show.pair, line.node, show.tools));
const settings = el('div', { class: 'vg-form' }), order = el('div', { class: 'vg-order' }), formTitle = el('h2', {}), side = el('section', { class: 'k-panel vg-settings', 'aria-label': 'Настройки' }, el.panelHead(formTitle), settings, order);
const frames = framesPanel({ seek: p => { show.rest(); show.go(p.t); }, changed: () => { keepMarks(); paintForm(); draft(); }, build: () => { S.form.gif.of = 'picks'; keep(); if (S.mode === 'gif') drawForm(); else top.go('gif'); draft(); desk.run(); side.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }, say: (words, bad) => say(bad ? 'bad' : 'note', words) });
const ready = el('section', { class: 'k-panel vg-ready', 'aria-label': 'Готовые файлы', hidden: true }), app = document.getElementById('app');

function say(look = '', words = '', ...acts) { told.hidden = !words; setChildren(told, words ? el('p', { class: look === 'bad' ? 'k-bad' : 'k-note', role: look === 'bad' ? 'alert' : 'status' }, words, acts.length ? ' ' : null, acts) : null); }
const frameLong = () => { const f = facts(); return f?.fps ? 1 / f.fps : f?.count ? f.seconds / f.count : .04; };

// ---- the source ----------------------------------------------------------------------------------------------------------------------
/** The view of a file: a film, the pictures of a GIF, or a picture that goes by itself. ``failed``: what to do when the browser cannot show it. */
async function viewOf(url, name, failed) {
  if (/\.gif$/i.test(name)) {
    try { const res = await fetch(url); if (!res.ok) throw new Error(String(res.status)); return reelView(await framesOf(await res.arrayBuffer()), name); } catch (e) { return imageView(url, name); }   // too large to be taken apart here
  }
  return /\.(png|apng|webp)$/i.test(name) ? imageView(url, name) : filmView(url, name, { failed });
}
async function open(ref, { result = null } = {}) {
  const mine = S.turn += 1;
  let got;
  try { got = await project.act(R.TOOL, 'about', { video: ref }); } catch (e) { if (mine === S.turn) { S.ref = ''; keep(); say('bad', `Файл не открылся: ${e.message}`); if (!S.source) blank(); } return; }
  if (mine !== S.turn) return;
  const { video, file, name, ...f } = got, url = project.url('companion', file, `&v=${video.split('@')[1].slice(0, 12)}`);
  S.source = { ref: video, name, url, facts: f }; S.range = { from: 0, to: f.seconds }; S.delays = f.ms || null; S.result = null;
  for (const one of Object.values(S.form)) one.drawn = 0;
  if (f.kind === 'pictures' && S.mode === 'squeeze') top.go('frames');
  say(); keep(); paintSource(); frames.show(null);
  const unseen = f.kind === 'pictures' ? 'Архив с кадрами: они появятся ниже после «Разобрать на кадры».' : 'Браузер не показывает такой файл. Обрезать его по времени и сжать можно и так.';
  const about = { words: `  ${R.weight(f.bytes)}`, empty: unseen, long: f.seconds, step: frameLong(), shape: f.width / f.height, sound: f.sound };
  show.source(null, { ...about, empty: 'Открываю…' }); show.stretch(0, f.seconds); show.result(null, { empty: HINTS[S.mode] });
  line.set(f.seconds, about.step, S.range); show.go(0); drawForm();
  const view = f.kind === 'pictures' ? null : await viewOf(url, name, () => { if (mine === S.turn) { show.source(null, about); line.pictures(null); } });
  if (mine !== S.turn) { view?.drop(); return; }
  show.source(view, about); show.go(show.at); line.pictures(view, about.shape); paintReady();
  const made = mine === S.turn && R.madeOf(S.jobs).filter(m => m.source === video), set = made.find(m => m.mode === 'frames');
  if (set) await openFrames(set);
  if (mine === S.turn) { if (result) openResult(result); else showMade(); }
}
const HINTS = { squeeze: 'Здесь появится сжатый ролик: они пойдут вместе, кадр в кадр.', frames: 'Кадры появятся ниже.', gif: 'Здесь появится собранная анимация.' };
function blank() { show.source(null, { empty: 'Выберите ролик, GIF или архив с кадрами.' }); show.result(null, { empty: HINTS[S.mode] }); line.set(0, .04, { from: 0, to: 0 }); paintSource(); paintForm(); }
function paintSource() {
  const { source } = S;
  compare.toggleAttribute('data-awaiting-source', !source);
  sourceName.textContent = source ? source.name : 'Файл не выбран'; sourceName.title = source?.name || '';
  setChildren(sourceFacts, source ? R.factsOf(source.facts).map(words => el('span', {}, words)) : null);
  sourceRow.querySelector('[data-id="choose"] span').textContent = source ? 'Заменить файл' : 'Выбрать файл'; whole.hidden = true;
}
/** A file is taken into work and opened. */
async function bring(take, name) {
  say('note', `Беру в работу: ${name}…`);
  try { const ref = await take(); await read(); await open(ref); } catch (e) { say('bad', `Файл не взят: ${e.message}`); }
}
async function upload(file) {
  if (/\.png$/i.test(file.name) && !await R.moves(file)) { say('bad', 'Это обычная картинка, в ней один кадр. Нужен ролик, GIF или архив с кадрами.'); return; }
  await bring(() => project.upload(file), file.name);
}
function choose() {
  const words = path => path.split('/').pop(), found = (query, text) => !query || text.toLowerCase().includes(query);
  let picker = null;
  picker = filePicker({
    label: 'Ролик, GIF или архив с кадрами', accept: `video/*,${R.TAKES.join(',')}`, empty: 'Роликов в проекте пока нет: выберите файл с компьютера.', own: upload,
    read: S.files ? null : async () => { const [films, pictures] = await Promise.all([project.find('video'), project.find('image')]); S.files = [...(films.files || []), ...(pictures.files || []).filter(f => /\.(gif|apng)$/i.test(f.path))]; },
    parts: query => [
      ['Уже в BuildBible', S.assets.filter(a => R.fits(a.file) && !/\.png$/i.test(a.file) && found(query, a.file)).slice(0, 60).map(a => fileRow(words(a.file), when(a.log?.at(-1)?.at), () => { picker.close(); open(`${a.asset}@${a.sha}`); }))],
      ['Файлы проекта', (S.files || []).filter(f => found(query, f.path)).slice(0, 60).map(f => fileRow(words(f.path), f.path, () => { picker.close(); bring(() => project.take('product', f.path), words(f.path)); }))],
    ],
  });
}

// ---- the form --------------------------------------------------------------------------------------------------------------------------
const TITLES = { squeeze: 'Настройки сжатия', frames: 'Какие кадры взять', gif: 'Какой будет анимация' };
const set = (field, value) => { form()[field] = value; keep(); drawForm(); if (field === 'of') showMade(); };
const part = (label, ...what) => el.group(label, what);
const pick = (label, field, options, look = 'is-free') => part(label, segmented(label, options, form()[field], v => set(field, v), { class: look }));
/** A value the source cannot give stands as «как есть»: what he chose for a larger one is not forgotten. */
const offered = (label, field, options) => part(label, segmented(label, options, options.some(([id]) => id === form()[field]) ? form()[field] : 0, v => set(field, v), { class: 'is-free' }));
let foot = null;
function drawForm() {
  const f = facts(), now = form(), size = offered('Высота кадра', 'height', R.heights(f, now.height)), rate = offered('Кадров в секунду', rateField(), R.rates(f, S.mode, now[rateField()]));
  formTitle.textContent = TITLES[S.mode]; foot = el.note({});
  redraw(settings, () => setChildren(settings, S.mode === 'squeeze' ? [
    segmented('Чем задать размер', [['quality', 'По качеству'], ['limit', 'Не больше, чем']], now.by, v => set('by', v), { class: 'vg-by' }),
    now.by === 'quality' ? [slider('Качество', { min: 18, max: 35, step: 1, value: now.crf, say: v => (v <= 20 ? `${v}, почти как исходник` : v <= 25 ? `${v}, рекомендуется` : v <= 29 ? `${v}, заметно проще` : `${v}, самый маленький файл`), change: v => { now.crf = v; keep(); desk.paint(); } }), el('div', { class: 'vg-ends' }, el('span', {}, 'лучше'), el('span', {}, 'меньше файл'))]
      : part('Мегабайт, не больше', (() => { const input = el.textBox({ type: 'number', min: 1, max: 4096, step: 1, value: now.limit || '', 'aria-label': 'Мегабайт, не больше' }); input.addEventListener('input', () => { now.limit = Math.min(4096, Math.max(0, Math.floor(Number(input.value)) || 0)); keep(); desk.paint(); }); input.addEventListener('change', () => { input.value = now.limit || ''; }); return input; })()),
    size, rate, el.toggle({}, (() => { const box = el.check({ checked: now.sound && !(f && !f.sound), disabled: Boolean(f && !f.sound), on: { change: () => { now.sound = box.checked; keep(); } } }); return box; })(), f && !f.sound ? 'Звука в ролике нет' : 'Сохранить звук'), foot,
  ] : S.mode === 'frames' ? [rate, size, foot] : [
    pick('Из чего', 'of', [['range', 'Из отрезка'], ['picks', 'Из отмеченных кадров']]), now.of === 'picks' ? null : rate, size,
    pick('Повтор', 'loop', [[0, 'Без конца'], [-1, 'Один раз'], [2, 'Три раза']]), pick('Формат', 'kind', [['gif', 'GIF'], ['png', 'PNG с движением', null, 'Все цвета и полупрозрачность, но файл больше']]),
    now.kind === 'gif' ? [pick('Цветов', 'colors', [[256, '256'], [128, '128'], [64, '64'], [32, '32']]), pick('Переходы цвета', 'dither', [['smooth', 'Плавные'], ['grain', 'Зерно', null, 'Файл обычно меньше'], ['flat', 'Без переходов', null, 'Для рисунков с ровными цветами']])] : null, foot,
  ]));
  paintForm();
}
/** What depends on the stretch and on the ticked pictures: called while a handle is dragged. */
function paintForm() {
  const f = facts(), now = formOf(S.mode), picks = S.mode === 'gif' && now.of === 'picks';
  whole.hidden = !f || (S.range.from <= 0 && S.range.to >= f.seconds);
  if (foot) {
    const n = !f || S.mode === 'squeeze' ? null : picks ? (frames.set ? R.picksOf(frames.set.frames).length : 0) : R.countOf(f, S.range, R.paceOf(S.mode, now.fps, f), S.delays), about = f?.uneven && !S.delays && !now.fps ? 'около ' : '';
    foot.textContent = !f ? '' : S.mode === 'squeeze' ? 'MP4, H.264 и звук AAC: откроется везде. Работает на этом компьютере.' : n ? `Получится кадров: ${about}${n}, ${R.moment(picks ? R.lengthOf(frames.set.frames) : S.range.to - S.range.from)}` : '';
  }
  desk.paint();
}
const desk = orders(project, {
  box: order, mode: () => S.mode,
  of: mode => {
    const f = facts(), now = formOf(mode), own = mode === 'gif' ? frames.set : null, { source, range } = S;
    return {
      words: { squeeze: 'Сжать MP4', frames: 'Разобрать на кадры', gif: now.kind === 'png' ? 'Собрать PNG с движением' : 'Собрать GIF' }[mode], sign: { squeeze: 'squeeze', frames: 'layers', gif: 'film' }[mode],
      problem: S.problems[mode] || '', refusal: R.refusalOf(mode, now, f, range, own, S.delays),
      order: async () => ({ operation: R.OPS[mode], inputs: { video: source.ref }, params: R.orderOf(mode, now, f, range, own) }),
    };
  },
  done: async (mode, job) => {
    await read();
    const made = R.madeOf(S.jobs).find(m => m.job === job.id);
    if (!made || S.source?.ref !== made.source) return;   // something else is looked at by now
    if (mode === 'frames') { await openFrames(made); frames.node.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } else openResult(made);
  },
});

// ---- what came of it ---------------------------------------------------------------------------------------------------------------------
async function openFrames(made) {
  const mine = S.turn, was = S.marks[made.job];
  try {
    const told_ = await api(project.url('companion', made.path)), at = file => `${made.folder}/${file}`;
    if (mine !== S.turn) return;
    frames.show({ job: made.job, name: S.source.name, params: made.params, loop: told_.loop, frames: told_.frames.map((p, i) => ({ file: p.file, url: project.url('companion', at(p.file)), small: project.url('companion', at(p.file), '&small=320'), t: p.t, ms: Math.abs(was?.[i] || p.duration_ms), on: !(was?.[i] < 0) })) });
    if (facts().kind === 'pictures') {   // the archive itself has nothing to show: its pictures stand for it
      const view = reelView(frames.set.frames.map(p => ({ url: p.url, ms: p.ms })), S.source.name);
      if (frames.set.frames.length === facts().count) { show.source(view, { words: `  ${R.weight(facts().bytes)}`, long: facts().seconds, step: frameLong(), shape: facts().width / facts().height }); show.go(0); line.pictures(view, facts().width / facts().height); } else view.drop();
    }
    paintForm(); draft();
  } catch (e) { say('bad', `Кадры не открылись: ${e.message}`); }
}
/** What he has ticked and how long it stands outlives the page; of the last four sets of pictures. */
function keepMarks() {
  const { job, frames: all } = frames.set;
  delete S.marks[job]; S.marks[job] = all.map(p => (p.on ? p.ms : -p.ms));
  for (const old of Object.keys(S.marks).slice(0, -4)) delete S.marks[old];
  keep();
}
/** The ticked pictures with their delays go as the animation would, before it is made. */
function draft() {
  if (S.mode !== 'gif' || S.form.gif.of !== 'picks' || !frames.set) return;
  const on = frames.set.frames.filter(p => p.on);
  S.result = 'draft';
  show.result(on.length ? reelView(on.map(p => ({ url: p.url, ms: p.ms })), 'Черновик анимации') : null, { words: `  черновик, ${R.moment(R.lengthOf(frames.set.frames))}`, empty: 'Ни один кадр не отмечен.', at: on[0]?.t || 0 });
}
async function openResult(made) {
  const mine = S.turn; S.result = made;
  if (!made || made === 'draft' || made.mode === 'frames') { S.result = null; show.result(null, { empty: HINTS[S.mode] }); paintReady(); return; }
  const url = project.url('companion', made.path), less = R.saving(S.source.facts.bytes, made.size), empty = 'Браузер не показывает этот файл. Он готов: скачайте его ниже.';
  const view = await viewOf(url, made.file, () => { if (S.result === made) show.result(null, { empty }); });
  if (mine !== S.turn || S.result !== made) { view.drop(); return; }
  show.result(view, { words: [`  ${R.weight(made.size)}`, less ? el('em', { 'data-more': made.size > S.source.facts.bytes || null }, `, ${less}`) : ''], at: R.beginsAt(made.params, S.source.facts, frames.set) });
  paintReady();
}
/** «Стало» of the mode: the draft of the ticked pictures, or the last thing made of this source. */
function showMade() {
  if (S.mode === 'gif' && S.form.gif.of === 'picks' && frames.set) { draft(); return; }
  const fit = S.mode === 'squeeze' ? 'squeeze' : 'gif';
  if (S.result?.mode !== fit) openResult(R.madeOf(S.jobs).find(m => m.source === S.source?.ref && m.mode === fit) || null);
}
const FEW = 6;
function paintReady() {
  const names = Object.fromEntries(S.assets.map(a => [a.asset, a.file.split('/').pop()])), all = R.madeOf(S.jobs, names), here = m => (m.source === S.source?.ref ? 0 : 1), sorted = [...all].sort((a, b) => here(a) - here(b)), list = S.more ? sorted : sorted.slice(0, FEW);
  ready.hidden = !all.length;
  redraw(ready, () => setChildren(ready, el.panelHead(el('h2', {}, 'Готовые файлы'), all.length > FEW ? button(S.more ? 'Свернуть' : `Ещё ${all.length - FEW}`, { class: 'is-small', 'data-id': 'more', on: () => { S.more = !S.more; paintReady(); } }) : null), el('ul', { class: 'vg-made' }, list.map(card))));
}
function card(m) {
  const url = project.url('companion', m.path), set_ = m.mode === 'frames', note = el.note({ hidden: true }), tell = (words, bad) => { note.hidden = !words; note.className = bad ? 'k-bad' : 'k-note'; setChildren(note, words); };
  const title = set_ ? `Кадры: ${m.name || 'ролик'}` : m.file, kind = set_ ? 'PNG' : m.file.split('.').pop().toUpperCase(), role = m.mode === 'squeeze' ? 'video' : 'preview';
  const openIt = async () => { if (S.source?.ref !== m.source) { await open(m.source, { result: m }); if (S.source?.ref !== m.source) return; } if (set_) { if (frames.set?.job !== m.job) await openFrames(m); frames.node.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } else { await openResult(m); compare.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } };
  const zip = async () => { try { const got = await api(url); await frames.zip({ name: m.name || 'frames', loop: got.loop, frames: got.frames.map(p => ({ file: p.file, url: project.url('companion', `${m.folder}/${p.file}`), ms: p.duration_ms, on: true })) }); } catch (e) { tell(e.message, true); } };
  return el('li', { class: 'vg-card', 'data-job': m.job, 'data-shown': S.result?.job === m.job || (set_ && frames.set?.job === m.job) ? '' : null }, el('span', { class: 'vg-kind', 'data-kind': kind }, icon(set_ ? 'layers' : 'film', 18)),
    el('div', { class: 'vg-card-words' }, el('b', { title }, title), el('small', {}, [set_ ? kind : `${kind}, ${R.weight(m.size)}`, set_ ? '' : m.name && `из ${m.name}`, when(m.at)].filter(Boolean).join(', '))),
    el('div', { class: 'vg-card-acts' }, m.source ? button('Открыть', { class: 'is-small', on: openIt }, 'eye') : null, set_ ? button('Скачать ZIP', { class: 'is-small', on: zip }, 'down') : el('a', { class: 'k-btn is-small', href: url, download: m.file }, icon('down'), el('span', {}, 'Скачать')),
      set_ ? null : keepButton(project, { job: m.job, output: m.output, name: stem(m.file), held: S.assets.find(a => a.sha === m.sha), done: async () => { await read(); paintReady(); }, failed: words => tell(words, true) }),
      set_ || !inside() ? null : thingLink(project, [{ path: m.path, role, label: m.file }], m.name ? `${kind} из ${m.name}` : '', tell)), note);
}

// ---- the page ------------------------------------------------------------------------------------------------------------------------------
async function read() {
  const [bench, { jobs = [] }] = await Promise.all([project.workbench(), api(`${project.base}/jobs?limit=200`)]);
  S.jobs = project.jobs(jobs); S.assets = bench.assets || [];
  for (const [mode, id] of Object.entries(R.OPS)) S.problems[mode] = (bench.operations || []).find(o => o.id === id)?.problem || '';
  paintReady();
}
function turnTo(mode) {
  S.mode = mode; keep(); document.body.dataset.mode = mode; drawForm();
  if (!S.source) { show.result(null, { empty: HINTS[mode] }); return; }
  showMade();
}
const top = bar({ chip: 'На этом компьютере', modes: [['squeeze', 'Сжать'], ['frames', 'Кадры'], ['gif', 'Собрать GIF']], active: S.mode, pick: turnTo, refresh: async () => { try { await read(); desk.resume(S.jobs, R.OPS); } catch (e) { say('bad', `Задания не прочитались: ${e.message}`); } } });
document.addEventListener('keydown', ev => {
  if (document.querySelector('dialog[open]') || ev.ctrlKey || ev.metaKey || ev.altKey || ev.defaultPrevented || ev.target.closest?.('input:not([type="range"], [type="checkbox"]), textarea')) return;
  if (ev.key === ' ' && !ev.target.closest('button, a, input, summary')) { ev.preventDefault(); show.toggle(); }
  if ((ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') && !ev.target.closest('input, .k-seg')) { ev.preventDefault(); show.step(ev.key === 'ArrowLeft' ? -1 : 1); }
});
async function start() {
  try { await read(); } catch (e) { say('bad', `Проект не прочитался: ${e.message}`, button('Прочитать снова', { class: 'is-small', on: start })); return; }
  desk.resume(S.jobs, R.OPS);
  const [, root, path] = /^(product|companion):(.+)$/.exec(asked.get('open') || '') || [];
  if (project.thing) {
    try {
      const source = await project.resourceInput(R.TOOL);
      if (source) await open(source.ref);
    } catch (e) { say('bad', e.message); }
    return;
  }
  if (path) { await bring(() => project.ref({ root, path, title: path.split('/').pop() }), path.split('/').pop()); return; }
  if (S.ref) await open(S.ref);
}

if (!project.id) setChildren(app, el('p', { class: 'k-bad' }, 'Откройте инструмент из проекта: ролики хранятся в нём.'));
else {
  const drop = file => upload(file), good = file => R.fits(file.name);
  setChildren(app, sourceRow, told, el('div', { class: 'vg-work' }, compare, side), frames.node, ready);
  takesDrop(sourceRow, good, drop); pageTakes(good, drop, () => say('bad', 'Сюда подходит ролик, GIF или ZIP с картинками.'));
  blank(); turnTo(S.mode); start();
}
