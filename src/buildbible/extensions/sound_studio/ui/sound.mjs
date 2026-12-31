// «Звуки и музыка»: takes by a description, a piece of a recording made anew, and the processing of a file (V-168).
// The work is done by the operations of extensions/workbench (sound.py, sound_edit.py); this page asks for it and plays the results.
import { api, bar, button, el, fileName, hasCyrillic, icon, link, number, projectOf, redraw, relabel, remembered, segmented, setChildren, slider, stem, toast, when } from '/static/kit/kit.mjs';
import { filePicker, fileRow, keepButton, orders, pageTakes, thingLink } from '/static/kit/work.mjs';
import { clock, stopSound, playSound, strip, waveView } from '/static/kit/wave.mjs';
import { changes, EDIT, EDIT_START, editOrder, editRefusal, GENERATE, LENGTHS, madeSounds, SOUND_FILE, sourceOf, takesOrder, takesRefusal, titleOf } from './rules.mjs';

let loaded = Promise.resolve();  // the first reading of the project: the list of recordings waits for it too
const project = projectOf(new URLSearchParams(location.search).get('project') || '');
const memory = remembered(`bb-sound:${project.scope}`), kept = memory.value;
const S = {
  mode: kept.mode === 'edit' ? 'edit' : 'make',
  make: { kind: 'effect', prompt: '', duration: LENGTHS.effect.start, takes: 3, ...kept.make }, edit: { ...EDIT_START, ...kept.edit },
  sound: null,                       // the recording on the big wave: {title, url, ref} or {title, url, file} or {title, url, root, path}
  jobs: [], assets: [], problems: {}, shown: { make: null, edit: null },
};
const OPS = { make: GENERATE, edit: EDIT };
const keepForm = () => memory.keep({ mode: S.mode, make: S.make, edit: S.edit });

// ---- the recording ---------------------------------------------------------------------------------------------

const wave = waveView({
  piece: p => { if (S.mode === 'edit') { if (!p) S.edit.part = 'all'; else if (S.edit.part === 'all') S.edit.part = 'keep'; } paintPiece(); paintForm(); },
  words: p => `${S.mode === 'make' ? 'Переделать кусок' : S.edit.part === 'remove' ? 'Вырезать' : 'Оставить'}: ${clock(p.from, .01)} – ${clock(p.to, .01)}`,
  played: s => { if (s.playing !== playingNow) { playingNow = s.playing; paintRecord(); } },
  empty: 'Выберите запись или сделайте новую по описанию',
});
let playingNow = false;
const recordName = el('h2', {});
const listenAll = button('Слушать', { class: 'is-small', on: () => (wave.playing ? wave.stop() : wave.listen()) }, 'play');
const near = button('', { class: 'is-small is-sign', 'aria-label': 'Крупнее', title: 'Крупнее (Ctrl и колесо)', on: () => { wave.zoom(2); paintRecord(); } }, 'plus');
const far = button('', { class: 'is-small is-sign', 'aria-label': 'Мельче', title: 'Мельче (Ctrl и колесо)', on: () => { wave.zoom(.5); paintRecord(); } }, 'minus');
const whole = button('Вся запись', { class: 'is-small', on: () => { wave.zoom(0); paintRecord(); near.focus(); } });
const pick = button('Выделить кусок', { class: 'is-small', title: 'Кусок посередине: границы можно двигать. Мышью кусок выделяется прямо на записи', on: () => { wave.middle(); borders.from.focus(); } });
const recordTools = el('div', { class: 'sn-tools' }, listenAll, pick, near, far, whole);
// the borders of the chosen piece stay the same fields: he may be typing in one of them
const border = (side, words) => {
  const input = el.textBox({ type: 'number', min: 0, step: .01, 'aria-label': words });
  input.addEventListener('change', () => { const now = { ...wave.piece, [side]: Number(input.value) }; if (now.to > now.from) wave.piece = now; paintPiece(true); paintForm(); });
  return input;
};
const borders = { from: border('from', 'Начало куска, секунды'), to: border('to', 'Конец куска, секунды') }, pieceLong = el('span', { class: 'k-note' });
const listenRest = button('Слушать без него', { class: 'is-small', on: () => wave.listen({ skip: wave.piece }) }, 'scissors');
const pieceRow = el('div', { class: 'sn-piece', hidden: true }, el('label', {}, 'с', borders.from), el('label', {}, 'до', borders.to), pieceLong,
  button('Слушать кусок', { class: 'is-small', on: () => wave.listen(wave.piece) }, 'play'), listenRest,
  button('Снять кусок', { class: 'is-small', on: () => { wave.piece = null; if (S.mode === 'edit') S.edit.part = 'all'; paintPiece(); paintForm(); pick.focus(); } }, 'close'));
const record = el('section', { class: 'k-panel sn-record', 'aria-label': 'Запись' },
  el.panelHead(recordName, button('Выбрать запись / с ПК', { class: 'is-small', on: choose }, 'folder'), recordTools), wave.node, pieceRow);

function paintRecord() {
  const heard = wave.sound;
  setChildren(recordName, S.sound ? S.sound.title : 'Запись не выбрана', heard ? el('small', {}, `  ${clock(heard.seconds, .01)}, ${heard.channels.length > 1 ? 'стерео' : 'моно'}`) : null);
  recordName.title = S.sound ? S.sound.title : '';
  relabel(listenAll, wave.playing ? 'Стоп' : 'Слушать', wave.playing ? 'pause' : 'play');
  listenAll.hidden = !S.sound; pick.hidden = !heard || Boolean(wave.piece);
  near.hidden = far.hidden = !heard; far.disabled = wave.whole; whole.hidden = !heard || wave.whole;
}

/** ``typed``: he has just entered a border, so his field shows the number that was taken. */
function paintPiece(typed = false) {
  const p = wave.piece;
  pieceRow.hidden = !p; pick.hidden = !wave.sound || Boolean(p);
  if (!p) return;
  for (const [side, input] of Object.entries(borders)) {
    input.max = wave.sound.seconds.toFixed(2);
    if (typed || input !== document.activeElement) input.value = p[side].toFixed(2);
  }
  pieceLong.textContent = `${number(p.to - p.from, 2)} с`;
  listenRest.hidden = !(S.mode === 'edit' && S.edit.part === 'remove');
}

async function show(sound) {
  if (S.sound?.url?.startsWith('blob:') && S.sound.url !== sound?.url) URL.revokeObjectURL(S.sound.url);
  S.sound = sound; S.edit.part = 'all';
  const read = wave.show(sound ? sound.url : '');  // the piece of the previous recording is gone at once
  paintRecord(); paintPiece(); paintForm(); markShown();
  try { await read; } catch (e) { /* the wave says why it is empty */ }
  if (S.sound === sound) { paintRecord(); paintPiece(); paintForm(); }
}

const ownFile = file => show({ title: file.name, url: URL.createObjectURL(file), file });
pageTakes(f => /^(audio|video)\//.test(f.type) || SOUND_FILE.test(f.name), f => studio && app.hidden ? studio.file(f) : ownFile(f), () => toast('Сюда подходит запись: звук или видео со звуком', true));
const ofJob = made => ({ title: made.title, url: project.url('companion', made.path), ref: made.ref, sha: made.sha });

// ---- the window «Выбрать запись» --------------------------------------------------------------------------------

function choose() {
  let files = [];
  const take = sound => { dialog.close(); show(sound); };
  const row = (title, note, url, sound) => {
    const key = {}, play = el.action({ class: 'k-play', 'aria-label': `Слушать: ${title}` }, icon('play', 18));
    play.addEventListener('click', () => playSound(key, url, {}, s => { if (s.playing !== play.dataset.on) { play.dataset.on = s.playing; play.replaceChildren(icon(s.playing ? 'pause' : 'play', 18)); } }));
    return fileRow(title, note, () => take(sound), play);
  };
  const dialog = filePicker({
    label: 'Выбрать запись', accept: 'audio/*,video/*,.wav,.mp3,.ogg,.opus,.flac,.m4a,.aac', empty: 'В проекте пока нет записей. Возьмите файл с компьютера.', shut: stopSound,
    own: ownFile, read: async () => { files = (await project.find('audio')).files || []; await loaded; },
    parts: q => {
      const fits = (...words) => !q || words.join(' ').toLowerCase().includes(q);
      return [
        ['Сделано здесь', madeSounds(S.jobs).filter(m => fits(m.title)).slice(0, q ? 60 : 9).map(m => row(m.title, when(m.at), project.url('companion', m.path), ofJob(m)))],
        ['Файлы в работе', S.assets.filter(a => SOUND_FILE.test(a.file) && fits(a.asset, a.file)).slice(0, 60).map(a => { const url = project.url('companion', a.file); return row(a.asset, fileName(a.file), url, { title: a.asset, url, ref: `${a.asset}@${a.sha}`, sha: a.sha }); })],
        ['Файлы проекта', files.filter(f => fits(f.path)).slice(0, 200).map(f => { const url = project.url('product', f.path); return row(fileName(f.path), f.path, url, { title: fileName(f.path), url, root: 'product', path: f.path }); })],
      ];
    },
  });
}

// ---- the forms -----------------------------------------------------------------------------------------------------

const formBox = el('section', { class: 'k-panel sn-form' }), runRow = el('div', { class: 'sn-run' }), extra = {};
const update = (what, change) => { Object.assign(S[what], change); keepForm(); desk.paint(); };

function drawForm() {
  if (S.mode === 'make') drawMake(); else drawEdit();
  paintForm();
}

function drawMake() {
  const f = S.make, prompt = el.textArea({ class: 'sn-prompt', rows: 1, maxlength: 500, value: f.prompt, placeholder: 'Удар металлического ведра о деревянный пол' });
  const tag = el('span', { class: 'k-tag', title: 'Модель понимает английский: русское описание переводится само', hidden: !hasCyrillic(f.prompt) }, 'RU→EN авто');
  prompt.addEventListener('input', () => { tag.hidden = !hasCyrillic(prompt.value); update('make', { prompt: prompt.value }); });
  prompt.addEventListener('keydown', ev => { if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); desk.run(); } });
  const length = () => { const l = LENGTHS[f.kind]; return slider('Длина', { ...l, value: Math.min(l.max, Math.max(l.min, f.duration)), say: v => `${number(v)} с`, change: duration => update('make', { duration }) }); };
  extra.length = el('div', { class: 'sn-length' }, length());
  extra.instead = el.note({ class: 'sn-length', hidden: true });
  setChildren(formBox,
    el('div', { class: 'sn-kind' }, segmented('Что сделать', [['effect', 'Звуковой эффект', 'speaker'], ['music', 'Музыка', 'note']], f.kind, kind => {
      update('make', { kind, duration: LENGTHS[kind].start }); setChildren(extra.length, length()); prompt.placeholder = kind === 'music' ? 'Спокойное фортепиано и струнные, вечер, 80 BPM' : 'Удар металлического ведра о деревянный пол'; })),
    el.field('Что звучит', el('span', { class: 'k-inside' }, prompt, tag)),
    el('div', { class: 'sn-line' }, extra.length, extra.instead,
      el.group('Дубли', segmented('Сколько дублей', [[1, '1'], [2, '2'], [3, '3']], f.takes, takes => update('make', { takes }))),
      runRow));
}

function drawEdit() {
  const f = S.edit;
  const pick = (label, key, options, after) => el.group(label, segmented(label, options, f[key], v => { update('edit', { [key]: v }); after?.(); }));
  const check = (label, key) => el.toggle({}, el.check({ checked: f[key], on: { change: ev => update('edit', { [key]: ev.target.checked }) } }), label);
  const slide = (label, key, spec) => slider(label, { ...spec, value: f[key], change: v => update('edit', { [key]: v }) });
  const signed = unit => v => (v ? `${v > 0 ? '+' : '−'}${number(Math.abs(v))} ${unit}` : 'как есть');
  const seconds = v => (v ? `${number(v)} с` : 'нет');
  extra.part = pick('Что взять', 'part', [['all', 'Всё'], ['keep', 'Только кусок'], ['remove', 'Всё без куска']], () => { if (f.part === 'all') wave.piece = null; wave.piece = wave.piece; paintPiece(); });
  const group = (title, ...body) => el('fieldset', { class: 'sn-group' }, el('legend', {}, title), body);
  setChildren(formBox, el('div', { class: 'sn-groups' },
    group('Кусок и края', extra.part, check('Убрать тишину в начале и в конце', 'silence'),
      slide('Нарастание', 'fade_in', { min: 0, max: 10, step: .1, say: seconds }), slide('Затухание', 'fade_out', { min: 0, max: 10, step: .1, say: seconds })),
    group('Чистота и громкость', pick('Шум и шипение', 'noise', [['keep', 'Оставить'], ['light', 'Убрать слегка'], ['strong', 'Сильно']]), check('Убрать низкий гул', 'hum'),
      pick('Громкость', 'loudness', [['keep', 'Как есть'], ['peak', 'До предела'], ['even', 'Ровно на слух']]), slide('Громче или тише', 'gain', { min: -30, max: 30, step: .5, zero: 0, say: signed('дБ') })),
    group('Звучание и файл', el('div', { class: 'sn-pair' }, slide('Высота', 'tone', { min: -12, max: 12, step: .5, zero: 0, say: signed('полутона'), title: 'Длина не меняется' }), slide('Скорость', 'speed', { min: .5, max: 2, step: .05, zero: 1, say: v => (v === 1 ? 'как есть' : `${number(v, 2)}×`), title: 'Высота звука не меняется' })),
      pick('Формат', 'format', [['wav', 'WAV'], ['ogg', 'OGG'], ['mp3', 'MP3'], ['flac', 'FLAC']]),
      pick('Каналы', 'channels', [['keep', 'Как в записи'], ['mono', 'Моно'], ['stereo', 'Стерео']]),
      pick('Частота, Гц', 'rate', [[0, 'Как в записи'], [22050, '22 050'], [44100, '44 100'], [48000, '48 000']]))),
  el('div', { class: 'sn-line is-end' }, button('Сбросить', { on: () => { Object.assign(S.edit, EDIT_START); wave.piece = null; keepForm(); drawForm(); paintPiece(); } }), runRow));
}

/** What depends on the chosen piece: called while it is dragged, so the form itself is not drawn anew. */
function paintForm() {
  const p = wave.piece;
  if (S.mode === 'make' && extra.length) {
    extra.length.hidden = Boolean(p); extra.instead.hidden = !p;
    extra.instead.textContent = p ? 'Новым станет только выбранный кусок, остальное останется как было.' : '';
  } else if (S.mode === 'edit' && extra.part) {
    const seg = extra.part.querySelector('.k-seg');
    seg.set(p ? S.edit.part : 'all');
    for (const b of seg.children) { b.disabled = b.dataset.id !== 'all' && !p; b.title = b.disabled ? 'Сначала выделите кусок на записи' : ''; }
  }
  desk.paint();
}

const refusal = () => (S.mode === 'make' ? takesRefusal(S.make, wave.piece) : S.sound ? editRefusal(S.edit, wave.piece, wave.sound?.seconds ?? Infinity) : 'Выберите запись');

const desk = orders(project, {
  box: runRow, mode: () => S.mode, mark: () => S.sound,
  of: mode => {
    // what he asks for is written down at once: while the file goes up he may open another recording
    const piece = wave.piece, sound = S.sound, params = mode === 'edit' ? editOrder(S.edit, piece) : takesOrder(S.make, piece, wave.sound?.seconds || 0);
    return { words: mode === 'edit' ? 'Обработать' : piece ? 'Переделать кусок' : 'Запустить', refusal: refusal(), problem: S.problems[mode],
      order: async () => ({ operation: OPS[mode], params, inputs: mode === 'edit' || piece ? { sound: await project.ref(sound) } : {} }) };
  },
  done: async (mode, job, opened) => {
    S.shown[mode] = job.id;
    await read();
    if (S.mode !== mode) return;
    await paintResults(); showFirst(job, opened);
    results.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  },
});

/** New takes go to the big wave, unless he opened another recording or chose a piece meanwhile; a processed one never replaces its source. */
function showFirst(job, opened) {
  if (job.operation === GENERATE && S.sound === opened && !wave.piece) { const made = madeSounds([job], S.jobs)[0]; if (made) show(ofJob(made)); }
}

// ---- the results -------------------------------------------------------------------------------------------------------

const results = el('section', { class: 'sn-results', 'aria-label': 'Результаты' });
let waves = new Map();  // address of a take → its wave: a card drawn anew keeps it, so what plays can still be stopped

function fill(...items) {
  const old = waves;
  waves = new Map();
  redraw(results, () => setChildren(results, items.map(i => (typeof i === 'function' ? i(old) : i))));
  for (const [url, node] of old) if (!waves.has(url)) node.stop();
}

function card(made, job, report, old) {
  const held = S.assets.find(a => a.sha === made.sha), title = job.operation === GENERATE ? `Дубль ${made.output.slice(4)}` : made.title;
  const url = project.url('companion', made.path), note = el.note({ hidden: true, 'aria-live': 'polite' });
  const say = (text, bad) => { note.hidden = !text; note.className = bad ? 'k-bad' : 'k-note'; setChildren(note, text); };
  const name = job.operation === GENERATE ? `${stem(job.params.prompt, 'sound').slice(0, 48)}-${made.output.slice(4)}` : `${stem(sourceOf(job, S.jobs), 'sound').slice(0, 48).replace(/-edit$/, '')}-edit`;
  const keep = keepButton(project, { job: made.job, output: made.output, name, held, done: async () => { await read(); paintResults(); }, failed: words => say(words, true) });
  const own = old.get(url) || strip(url, title);
  waves.set(url, own);
  const node = el('article', { class: 'k-panel sn-take', 'data-sha': made.sha, 'aria-label': title },
    el('div', { class: 'sn-take-head' }, el('h3', {}, title), keep), own,
    report ? edited(report) : null,
    el('div', { class: 'sn-links' },
      link('Показать на волне', () => { show(ofJob(made)); record.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }, { title: 'Выделить кусок и переделать его' }),
      link('Обработать', () => { show(ofJob(made)); top.go('edit'); }, { title: 'Обрезать, почистить, поставить громкость' }),
      thingLink(project, [{ path: made.path, role: 'sound', label: title }], job.params?.prompt || '', say),
      link('Скачать', null, { href: url, download: fileName(made.path) })), note);
  return node;
}

function edited(report) {
  const rows = changes(report);
  return el('div', { class: 'sn-edited' }, report.done?.length ? el('p', {}, `Сделано: ${report.done.join(', ')}.`) : null,
    rows.length ? el('table', {}, el('tbody', {}, rows.map(([name, a, b]) => el('tr', {}, el('th', { scope: 'row' }, name), el('td', {}, a), el('td', { 'aria-hidden': 'true' }, '→'), el('td', {}, b))))) : null,
    report.remarks?.length ? el('p', { class: 'sn-remark' }, `${report.remarks.join('; ')}.`) : null);
}

const reports = new Map();
async function paintResults() {
  const mode = S.mode, mine = S.jobs.filter(j => j.operation === OPS[mode] && j.status === 'preview'), job = mine.find(j => j.id === S.shown[mode]) || mine[0];
  if (!job) { fill(); return; }
  S.shown[mode] = job.id;
  if (!reports.has(job.id) && job.outputs.report) reports.set(job.id, await api(project.url('companion', `jobs/${job.id}/${job.outputs.report.file}`)).catch(() => null));
  if (S.mode !== mode || S.shown[mode] !== job.id) return;
  const report = reports.get(job.id), made = madeSounds([job], S.jobs), more = mine.filter(j => j !== job);
  fill(
    mode === 'make' ? el.note({ class: 'sn-said' }, `«${job.params.prompt}», ${when(job.at)}`, report?.prompt_en && report.prompt_en !== job.params.prompt ? `. Модель прочитала: ${report.prompt_en}` : '',
      report?.remarks?.length ? el('span', { class: 'sn-remark' }, `. ${report.remarks.join('; ')}`) : null) : null,
    old => el('div', { class: `sn-takes is-${made.length}` }, made.map(m => card(m, job, mode === 'edit' ? report : null, old))),
    more.length ? el('details', { class: 'sn-before', open: S.before || null, on: { toggle: ev => { S.before = ev.target.open; } } }, el('summary', {}, `Раньше: ${more.length}`),
      el('ul', { class: 'k-list' }, more.slice(0, 40).map(j => el('li', { class: 'k-row' }, el.action({ class: 'k-row-main', on: () => { S.shown[mode] = j.id; paintResults(); results.scrollIntoView({ block: 'nearest' }); } },
        el('span', {}, mode === 'make' ? j.params.prompt : titleOf(j, 'sound', S.jobs)), el('small', {}, `${when(j.at)}${mode === 'make' ? `, дублей: ${madeSounds([j]).length}` : ''}`)))))) : null);
  markShown();
}
function markShown() { for (const n of results.querySelectorAll('.sn-take')) n.classList.toggle('is-shown', Boolean(S.sound) && n.dataset.sha === S.sound.sha); }

// ---- the page --------------------------------------------------------------------------------------------------------------

async function read() {
  const [bench, jobs] = await Promise.all([project.workbench(), api(`${project.base}/jobs?limit=200`)]);
  S.jobs = project.jobs(jobs.jobs || []); S.assets = bench.assets || [];
  for (const mode of ['make', 'edit']) S.problems[mode] = (bench.operations || []).find(o => o.id === OPS[mode])?.problem || '';
}

let studio, opening;
const requestedVoice = new URLSearchParams(location.search).get('open') || '';
function turnTo(mode) {
  document.body.dataset.mode = mode;
  app.hidden = mode === 'voice';
  top.chip(app.hidden ? 'Речь и мимика' : 'WAV 44,1 кГц • Локально');
  if (studio) studio.node.hidden = mode !== 'voice';
  if (mode === 'voice') {
    wave.stop(); stopSound();
    if (studio) studio.show();
    else if (!opening) opening = import('./booth.mjs').then(({ booth }) => {
      if (!app.hidden) return;
      studio = booth(project, () => S.sound, requestedVoice);
      app.after(studio.node);
    }).catch(e => { toast(e.message, true); top.go(S.mode); }).finally(() => { opening = null; });
    return;
  }
  studio?.hide();
  S.mode = mode; keepForm();
  if (wave.piece && mode === 'edit' && S.edit.part === 'all') S.edit.part = 'keep';
  drawForm(); paintRecord(); wave.piece = wave.piece; paintPiece(); paintResults();
}

const app = document.getElementById('app');
const top = bar({ chip: 'WAV 44,1 кГц • Локально', modes: [['voice', 'Озвучка'], ['make', 'По описанию'], ['edit', 'Обработка файла']], active: S.mode, pick: turnTo,
  refresh: async () => { try { await read(); paintResults(); desk.resume(S.jobs, OPS); } catch (e) { desk.fail(S.mode, e.message); } } });

if (!project.id) setChildren(app, el('p', { class: 'k-bad' }, 'Откройте инструмент из проекта: звуки хранятся в нём.'));
else {
  setChildren(app, record, formBox, results);
  turnTo(S.mode);
  if (requestedVoice.startsWith('companion:assets/voice-scene-')) top.go('voice');
  loaded = read().then(async () => {
    // Nothing makes sounds here yet and he has not chosen a page himself (the voices, too): what works at once stands first.
    if (!kept.mode && !requestedVoice && S.problems.make && !S.problems.edit && S.mode === 'make' && !app.hidden) top.go('edit');
    desk.resume(S.jobs, OPS); paintResults();
    const source = await project.resourceFile('sound-fx');
    if (source) { source.url = URL.createObjectURL(source.file); top.go('edit'); await show(source); }
  }).catch(e => desk.fail(S.mode, e.message));
}
