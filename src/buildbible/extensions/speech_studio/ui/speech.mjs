// «Речь в текст» (V-02): a recording → its text by time; a click on a word plays that place, a phrase is mended right in the
// list, the text and the subtitles stay in the project. The recognition is the operation speech-to-text (workbench/speech.py)
// with the engine he chooses; the mended words are kept by the tool's action save_text. This page only asks and shows.
import { api, bar, button, count, el, ENDED, fileName, icon, number, projectOf, segmented, setChildren, slider, toast, when } from '/static/kit/kit.mjs';
import { enginePicker, enginesOf, filePicker, fileRow, orders, pageTakes, question } from '/static/kit/work.mjs';
import { clock, waveView } from '/static/kit/wave.mjs';
import { baseName, madeTexts, MEDIA_FILE, phrasesOf, retime, savedTexts, SLOT, stamp, TOOL, wordAt, wordsOf } from './rules.mjs';

const project = projectOf(new URLSearchParams(location.search).get('project') || '');
const S = {
  sound: null,          // the recording: {title, url, ref} or {title, url, file} or {title, url, root, path}
  words: [], history: [], from: null,   // from: where the words came from — {job, engine, model, title, text, subtitles, name?}
  clean: null, saved: null,             // clean: the words as opened or last kept (the same array); saved: the files they were kept in
  engine: '', language: 'ru', perLine: 7,
  jobs: [], assets: [], op: null, problem: '', status: null, read: false,
};
S.clean = S.words;
const kept = (() => { try { return JSON.parse(localStorage.getItem(`bb-speech:${project.scope}`) || '{}'); } catch (e) { return {}; } })();
Object.assign(S, { engine: kept.engine || '', language: kept.language || 'ru', perLine: kept.perLine || 7 });
const keep = () => { try { localStorage.setItem(`bb-speech:${project.scope}`, JSON.stringify({ engine: S.engine, language: S.language, perLine: S.perLine })); } catch (e) { /* a private window */ } };

// ---- the recording -----------------------------------------------------------------------------------------------

let now = -1, playingNow = false;   // the word under the playing sound
const wave = waveView({
  piece: () => {}, words: p => `${clock(p.from, .01)} – ${clock(p.to, .01)}`,
  played: s => { if (s.playing !== playingNow) { playingNow = s.playing; paintRecord(); } const i = s.playing ? wordAt(S.words, s.at) : -1; if (i !== now) mark(i, s.playing); },
  empty: 'Перетащите сюда запись или видео, или выберите их кнопкой',
});
const recordName = el('h2', {});
const listenAll = button('Слушать', { class: 'is-small', on: () => (wave.playing ? wave.stop() : wave.listen()) }, 'play');
const near = button('', { class: 'is-small is-sign', 'aria-label': 'Крупнее', title: 'Крупнее (Ctrl и колесо)', on: () => { wave.zoom(2); paintRecord(); } }, 'plus');
const far = button('', { class: 'is-small is-sign', 'aria-label': 'Мельче', title: 'Мельче (Ctrl и колесо)', on: () => { wave.zoom(.5); paintRecord(); } }, 'minus');
const whole = button('Вся запись', { class: 'is-small', on: () => { wave.zoom(0); paintRecord(); } });
const record = el('section', { class: 'k-panel st-record', 'aria-label': 'Запись' },
  el.panelHead(recordName, button('Выбрать запись / с ПК', { class: 'is-small', on: choose }, 'folder'), el('div', { class: 'st-tools' }, listenAll, near, far, whole)), wave.node);

function paintRecord() {
  const heard = wave.sound;
  setChildren(recordName, S.sound ? S.sound.title : 'Запись не выбрана', heard ? el('small', {}, `  ${clock(heard.seconds, .1)}`) : null);
  recordName.title = S.sound ? S.sound.title : '';
  listenAll.hidden = !S.sound;
  setChildren(listenAll, icon(wave.playing ? 'pause' : 'play'), el('span', {}, wave.playing ? 'Стоп' : 'Слушать'));
  near.hidden = far.hidden = !heard; far.disabled = wave.whole; whole.hidden = !heard || wave.whole;
}

/** Another recording on the wave. Its words are those given (a recognition opened from the list), else none yet. */
async function show(sound, words = null, from = null, saved = null) {
  if (S.sound?.url?.startsWith('blob:') && S.sound.url !== sound?.url) URL.revokeObjectURL(S.sound.url);
  S.sound = sound;
  setWords(words || [], from, saved);
  const read = wave.show(sound ? sound.url : '');
  paintRecord(); desk.paint();
  try { await read; } catch (e) { /* the wave says why it is empty: the text still works */ }
  if (S.sound === sound) paintRecord();
}

const ownFile = file => show({ title: file.name, url: URL.createObjectURL(file), file });
pageTakes(f => /^(audio|video)\//.test(f.type) || MEDIA_FILE.test(f.name), f => leave().then(go => go && ownFile(f)), () => toast('Сюда подходит запись: звук или видео со звуком', true));

/** He has mended the text and not kept it: asked before it is dropped. */
async function leave() {
  if (!dirty()) return true;
  return await question('Текст исправлен и не сохранён', 'Если открыть другое, правки пропадут.', [['drop', 'Не сохранять', 'is-no']], 'Правки не сохранены') === 'drop';
}

function choose() {
  leave().then(go => {
    if (!go) return;
    let files = [];
    const take = (sound, words, from) => { dialog.close(); show(sound, words, from); };
    const dialog = filePicker({
      label: 'Выбрать запись', accept: 'audio/*,video/*,.wav,.mp3,.ogg,.opus,.flac,.m4a,.aac,.mp4,.mov,.mkv,.webm', empty: 'В проекте пока нет записей. Возьмите файл с компьютера.',
      own: ownFile, read: async () => { files = [...((await project.find('audio')).files || []), ...((await project.find('video')).files || [])]; },
      parts: q => {
        const fits = (...words) => !q || words.join(' ').toLowerCase().includes(q);
        return [
          ['Распознано здесь', history().filter(m => fits(m.title)).slice(0, q ? 60 : 12).map(m => fileRow(m.title, noteOf(m), () => { dialog.close(); openOne(m); }))],
          ['Файлы в работе', S.assets.filter(a => MEDIA_FILE.test(a.file) && fits(a.asset, a.file)).slice(0, 60).map(a => fileRow(a.asset, fileName(a.file), () => take({ title: a.asset, url: project.url('companion', a.file), ref: `${a.asset}@${a.sha}` })))],
          ['Файлы проекта', files.filter(f => fits(f.path)).slice(0, 200).map(f => fileRow(fileName(f.path), f.path, () => take({ title: fileName(f.path), url: project.url('product', f.path), root: 'product', path: f.path })))],
        ];
      },
    });
  });
}

// ---- the words -------------------------------------------------------------------------------------------------------

const textHead = el('h2', {}, 'Текст по времени'), textNote = el('small', { class: 'st-count' });
const lines = el('ol', { class: 'st-lines', 'aria-label': 'Реплики: стрелки — по словам, Enter — слушать, F2 — исправить' });
const blank = el.note({ class: 'st-blank' });
const textBox = el('section', { class: 'k-panel st-text', 'aria-label': 'Текст по времени' }, el.panelHead(textHead, textNote), blank, lines);
const body = el('div', { class: 'st-body' });
let spans = [], rover = 0;   // the one word Tab stops at; the arrows go from word to word (a long recording has thousands)

/** Mended and not kept: the words are not those opened or last kept. An undo back to them is clean again; a hundred undos
 *  that cannot reach them (the oldest steps are let go) are not. */
const dirty = () => S.words !== S.clean;

function setWords(words, from, saved = null) {
  S.words = S.clean = words; S.from = from; S.history = []; S.saved = saved; now = -1;
  paintText(); paintSave();
}

function change(words) {
  S.history.push(S.words); if (S.history.length > 50) S.history.shift();
  S.words = words;
  paintText(); paintSave();
}

function paintText() {
  const phrases = phrasesOf(S.words);
  blank.hidden = Boolean(S.words.length);
  body.classList.toggle('has-words', S.words.length > 0);
  blank.textContent = !S.sound ? 'Выберите запись — здесь появится её текст.' : S.from ? 'В записи не нашлось слов.' : 'Нажмите «Распознать»: текст появится здесь, по времени.';
  textNote.textContent = S.words.length ? `${count(S.words.length, 'слово', 'слова', 'слов')}${S.from?.model ? ` · ${S.from.model}` : ''}` : '';
  spans = new Array(S.words.length);
  rover = Math.max(0, Math.min(rover, S.words.length - 1));
  setChildren(lines, phrases.map(p => line(p)));
  mark(now, false);
}

function line(p) {
  const words = el('p', { class: 'st-words', lang: S.language });
  for (let i = p.from; i < p.to; i += 1) {
    const w = S.words[i], span = el('span', { class: 'st-word', tabindex: i === rover ? '0' : '-1', title: clock(w.start, .01) }, w.word);
    span.dataset.i = i;
    spans[i] = span;
    words.append(span, i + 1 < p.to ? ' ' : '');
  }
  const at = el.action({ class: 'st-time', title: 'Слушать реплику', 'aria-label': `Слушать реплику с ${stamp(p.start)}` }, stamp(p.start));
  at.addEventListener('click', () => wave.listen({ from: p.start, to: p.end + .25 }));
  const mend = button('', { class: 'is-small is-sign st-mend', 'aria-label': 'Исправить реплику', title: 'Исправить реплику (или двойной щелчок по ней)', on: () => edit(node, p) }, 'pencil');
  const node = el('li', { class: `st-line${S.words[p.to - 1].after === '\n\n' ? ' is-para' : ''}` }, at, words, mend);
  words.addEventListener('dblclick', ev => { ev.preventDefault(); edit(node, p); });
  return node;
}

// a word is listened to from its start to the end of its phrase; Enter does the same from the keyboard
lines.addEventListener('click', ev => { const w = ev.target.closest('.st-word'); if (w) listenFrom(Number(w.dataset.i)); });
lines.addEventListener('focusin', ev => {
  const w = ev.target.closest('.st-word');
  if (!w || Number(w.dataset.i) === rover) return;
  if (spans[rover]) spans[rover].tabIndex = -1;
  rover = Number(w.dataset.i); w.tabIndex = 0;
});
/** Left and right: the next word; up and down: the first word of the phrase before or after; Home and End: the ends. */
function step(i, key) {
  const phrases = phrasesOf(S.words), at = phrases.findIndex(p => p.from <= i && i < p.to);
  if (key === 'ArrowRight') return i + 1;
  if (key === 'ArrowLeft') return i - 1;
  if (key === 'ArrowDown') return phrases[at + 1]?.from ?? i;
  if (key === 'ArrowUp') return at > 0 ? phrases[at - 1].from : 0;
  if (key === 'Home') return 0;
  if (key === 'End') return S.words.length - 1;
  return null;
}
lines.addEventListener('keydown', ev => {
  const w = ev.target.closest('.st-word');
  if (!w) return;
  const to = step(Number(w.dataset.i), ev.key);
  if (to !== null) { ev.preventDefault(); spans[Math.max(0, Math.min(to, spans.length - 1))]?.focus(); return; }
  if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); listenFrom(Number(w.dataset.i)); }
  if (ev.key === 'F2') { ev.preventDefault(); w.closest('.st-line').querySelector('.st-mend').click(); }
});

function listenFrom(i) {
  const p = phrasesOf(S.words).find(x => x.from <= i && i < x.to), w = S.words[i];
  if (!w || !S.sound) return;
  wave.listen({ from: Math.max(0, w.start - .05), to: (p ? p.end : w.end) + .25 });
}

function mark(i, follow) {
  if (spans[now]) spans[now].classList.remove('is-now');
  now = i;
  const span = spans[i];
  if (!span) return;
  span.classList.add('is-now');
  if (follow && !lines.contains(document.activeElement)) {
    const box = lines.getBoundingClientRect(), r = span.getBoundingClientRect();
    if (r.top < box.top || r.bottom > box.bottom) span.scrollIntoView({ block: 'nearest' });
  }
}

/** The phrase becomes a field: Enter or «Готово» keeps what he wrote, Escape or «Отмена» leaves it as it was. */
function edit(node, p) {
  if (node.querySelector('textarea')) return;
  const old = S.words.slice(p.from, p.to);
  const field = el.textArea({ class: 'st-field', rows: 2, value: old.map(w => w.word).join(' '), 'aria-label': `Реплика с ${stamp(p.start)}` });
  const done = () => {
    const text = field.value.trim();
    const mended = retime(old, text, { start: p.start, end: p.end });
    if (text === old.map(w => w.word).join(' ')) { paintText(); return; }
    change([...S.words.slice(0, p.from), ...mended, ...S.words.slice(p.to)]);
  };
  field.addEventListener('keydown', ev => {
    if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); done(); }
    if (ev.key === 'Escape') { ev.preventDefault(); paintText(); }
  });
  const box = el('div', { class: 'st-edit' }, field, el('div', { class: 'st-edit-row' },
    el.note({}, 'Время у оставшихся слов не меняется. Пустая реплика удаляется.'),
    button('Отмена', { class: 'is-small', on: paintText }), button('Готово', { class: 'is-small is-yes', on: done }, 'tick')));
  node.querySelector('.st-words').replaceWith(box);
  node.querySelector('.st-mend').hidden = true;
  field.focus(); field.setSelectionRange(field.value.length, field.value.length);
}

// ---- recognition ------------------------------------------------------------------------------------------------------

const engineName = id => enginesOf(S.op).find(e => e.id === id)?.name || id || 'движок';
const engineBox = el('div', { class: 'st-engine' }), languageBox = el('div', {}), modelBox = el('div', { class: 'st-model' });
const runRow = el('div', { class: 'st-run' });
const perLine = el('div', {});
const runPart = el('section', { class: 'st-part', 'aria-label': 'Распознать' }, el('h3', {}, 'Распознать'), engineBox, languageBox, modelBox, perLine, runRow);

const modelMissing = () => Boolean(S.status?.model && S.engine === S.status.model.engine && !S.status.model.ready);
function engineProblem(id) { return S.status ? S.status.engines?.[id] || '' : S.problem; }

function paintEngines() {
  const all = enginesOf(S.op);
  // the first ready one; when none is, the one he can set up here with a button rather than one that needs installing by hand
  const byButton = all.find(e => S.status?.button?.includes(e.id));
  if (!all.some(e => e.id === S.engine)) S.engine = (all.find(e => !engineProblem(e.id)) || byButton || all[0])?.id || '';
  setChildren(engineBox, all.length > 1 ? el.group('Движок', enginePicker(S.op, S.engine, id => { S.engine = id; keep(); paintEngines(); desk.paint(); })) : null);
  const idle = all.find(e => e.id === S.engine)?.idle || [];
  setChildren(languageBox, idle.includes('language') ? null : el.group('Язык речи', segmented('Язык речи', [['ru', 'Русский'], ['en', 'Английский'], ['uk', 'Украинский']], S.language, id => { S.language = id; keep(); })));
  setChildren(perLine, slider('Слов в строке субтитров', { min: 1, max: 20, step: 1, value: S.perLine, say: v => number(v, 0), change: v => { S.perLine = v; keep(); } }));
  paintModel();
}

/** TinyASR's model is downloaded once by his press, with its size and licence said beside the button. */
let polling = 0;
function paintModel() {
  const m = S.status?.model, chosen = S.engine === m?.engine;
  modelBox.hidden = !m || !chosen || m.ready;
  if (modelBox.hidden) { setChildren(modelBox); return; }
  const size = `${number(m.totalBytes / 1e6, 0)} МБ`;
  const bar = m.downloading ? el('div', { class: 'k-job-line', 'aria-hidden': 'true' }, el('i', { style: `width:${Math.round(100 * (m.loadedBytes || 0) / m.totalBytes)}%` })) : null;
  setChildren(modelBox,
    el.note({}, m.downloading ? `Скачиваю модель: ${number((m.loadedBytes || 0) / 1e6, 0)} из ${size}` : `Модель не скачана: ${size}, один раз. Источник — ${m.project}, лицензия ${m.license}.`),
    bar, m.error ? el('p', { class: 'k-bad', role: 'alert' }, m.error) : null,
    m.downloading || m.broken ? null : button(m.error ? 'Скачать ещё раз' : 'Скачать модель', { class: 'is-small', on: getModel }, 'down'));
}

async function getModel() {
  try { S.status.model = await project.act(TOOL, 'model_get', { retry: true }); } catch (e) { toast(e.message, true); return; }
  paintModel();
  clearTimeout(polling);
  let missed = 0;
  const follow = async () => {   // a lost answer is asked again, a little later; the download goes on without the page
    try { S.status = await project.act(TOOL, 'status'); missed = 0; } catch (e) { missed += 1; polling = setTimeout(follow, Math.min(10000, 700 * 2 ** missed)); return; }
    paintModel(); desk.paint();
    if (S.status.model.downloading) polling = setTimeout(follow, 700);
  };
  polling = setTimeout(follow, 700);
}

const desk = orders(project, {
  box: runRow, mode: () => 'run', mark: () => S.sound,
  of: () => {
    const sound = S.sound, params = { engine: S.engine, words_per_line: S.perLine, ...(enginesOf(S.op).find(e => e.id === S.engine)?.idle.includes('language') ? {} : { language: S.language }) };
    return { words: S.words.length ? 'Распознать заново' : 'Распознать', sign: 'words', quiet: Boolean(S.words.length),
      problem: !S.read ? '' : S.op ? (modelMissing() ? S.status.model.needs || 'Сначала скачайте модель: кнопка выше' : engineProblem(S.engine)) : S.problem || 'Распознавание не загружено', refusal: !S.read ? 'Смотрю, чем распознавать…' : sound ? '' : 'Выберите запись',
      order: async () => ({ operation: SLOT, params, inputs: { media: await project.ref(sound) } }) };
  },
  done: async (_mode, job, opened) => {
    await read();
    const made = madeTexts([job])[0];
    if (made && S.sound === opened && (!dirty() || await question('Распознавание готово', 'Заменить им исправленный и не сохранённый текст?', [['yes', 'Заменить', 'is-no']], 'Новый текст') === 'yes')) await openJob(made, true);
    paintBefore();
  },
});

/** The recording a kept text was made of: a file in work (``asset@sha``) or of the project (``product:<path>``); null — gone. */
function soundOf(source, title) {
  const ref = /^(.+)@[\w-]+$/.exec(source || ''), path = /^product:(.+)$/.exec(source || '');
  if (ref) {
    const a = S.assets.find(x => x.asset === ref[1]);
    return a ? { title: title || a.asset, url: project.url('companion', a.file), ref: `${a.asset}@${a.sha}` } : null;
  }
  return path ? { title: title || fileName(path[1]), url: project.url('product', path[1]), root: 'product', path: path[1] } : null;
}

/** A text he kept: its words as he left them, the recording it was made of, its files to download. */
async function openSaved(m) {
  let kept;
  try { kept = await api(project.url('companion', m.file)); } catch (e) { toast(`Сохранённый текст не прочитался: ${e.message}`, true); return; }
  const from = { job: kept.job || '', engine: kept.engine || '', model: kept.model || '', title: kept.title || m.name, name: m.name, text: m.text, subtitles: m.subtitles };
  const files = [[`${m.name}-text`, m.text], [`${m.name}-subtitles`, m.subtitles], [m.saved, m.file]].filter(([, file]) => file).map(([asset, file]) => ({ asset, file }));
  await show(soundOf(kept.source, kept.title), wordsOf(kept), from, files);
}

/** What was done here, newest first: the texts he kept and the recognitions. */
function history() {
  return [...savedTexts(S.assets).map(m => ({ ...m, kept: true, title: m.name })), ...madeTexts(S.jobs)]
    .sort((x, y) => (y.at > x.at ? 1 : y.at < x.at ? -1 : 0));
}
const openOne = m => (m.kept ? openSaved(m) : openJob(m));
const noteOf = m => `${when(m.at)}, ${m.kept ? 'исправленный текст' : engineName(m.engine)}`;

/** A recognition made here: its words, and its recording on the wave unless that is open already. */
async function openJob(made, same = false) {
  let report;
  try { report = await api(project.url('companion', made.report)); } catch (e) { toast(`Отчёт распознавания не прочитался: ${e.message}`, true); return; }
  const from = { job: made.job, engine: made.engine, model: report.model || '', title: made.title, text: made.text, subtitles: made.subtitles };
  if (same) { setWords(wordsOf(report), from); return; }
  const job = S.jobs.find(j => j.id === made.job), input = job?.inputs?.media || {}, asset = S.assets.find(a => a.asset === input.asset);
  const sound = asset ? { title: asset.asset, url: project.url('companion', asset.file), ref: input.sha ? `${input.asset}@${input.sha}` : `${asset.asset}@${asset.sha}` } : null;
  await show(sound, wordsOf(report), from);
}

// ---- keeping the text ---------------------------------------------------------------------------------------------------

const saveNote = el.note({ 'aria-live': 'polite' }), saveLinks = el('div', { class: 'st-links' });
const saveButton = button('Сохранить в проекте', { class: 'is-go', on: save }, 'save');
const undo = button('Отменить правку', { class: 'is-small', on: () => { S.words = S.history.pop(); paintText(); paintSave(); } }, 'undo');
const savePart = el('section', { class: 'st-part', 'aria-label': 'Сохранить' }, el('h3', {}, 'Сохранить'), saveNote, el('div', { class: 'st-save-row' }, saveButton, undo), saveLinks);

function paintSave() {
  const has = S.words.length > 0;
  const mended = dirty();
  saveButton.disabled = !has || !mended && Boolean(S.saved);
  saveButton.classList.toggle('is-go', mended);
  undo.hidden = !S.history.length;
  saveNote.textContent = !has ? 'Сохраняются текст, субтитры и список слов со временем.'
    : mended ? 'Текст исправлен: сохраните его, чтобы правки не пропали.'
      : S.saved ? `Сохранено в проекте: ${S.saved.map(s => s.asset).join(', ')}.` : 'Можно сохранить как есть или сначала исправить.';
  const files = mended ? []   // the files say what is kept, not what is on the screen
    : S.saved ? S.saved.map(s => ({ path: s.file, words: s.file.endsWith('.srt') ? 'Субтитры' : s.file.endsWith('.txt') ? 'Текст' : 'Слова со временем' }))
      : S.from ? [{ path: S.from.text, words: 'Текст' }, { path: S.from.subtitles, words: 'Субтитры' }].filter(f => f.path) : [];
  setChildren(saveLinks, files.filter(f => !f.words.startsWith('Слова')).map(f => {
    const name = `${baseName(S.sound?.title)}${/\.\w+$/.exec(f.path)?.[0] || ''}`;
    return el('a', { class: 'k-btn is-small', href: `${project.url('companion', f.path)}&save=${encodeURIComponent(name)}`, download: name }, icon('down'), el('span', {}, `Скачать: ${f.words.toLowerCase()}`));
  }));
}

async function save() {
  if (!S.words.length) return;
  saveButton.disabled = true;
  try {
    const title = S.sound?.title || S.from?.title || '';
    const got = await project.act(TOOL, 'save_text', { name: S.from?.name || baseName(title), words: S.words, words_per_line: S.perLine,
      source: S.sound?.ref || (S.sound?.path ? `product:${S.sound.path}` : ''), title, model: S.from?.model || '',
      job: S.from?.job || '', engine: S.from?.engine || '' });
    S.saved = got.saved; S.clean = S.words; S.history = [];
    S.from = { ...S.from, name: got.name };
    await read(); paintBefore();
  } catch (e) { saveNote.textContent = ''; toast(e.message, true); }
  paintSave();
}

// ---- what was done before -----------------------------------------------------------------------------------------------------

const before = el('details', { class: 'st-before' });
const side = el('aside', { class: 'k-panel st-side', 'aria-label': 'Распознать и сохранить' }, runPart, savePart, before);

function paintBefore() {
  const made = history();
  before.hidden = !made.length;
  setChildren(before, el('summary', {}, `Распознано раньше: ${made.length}`),
    el('ul', { class: 'k-list' }, made.slice(0, 40).map(m => el('li', { class: 'k-row' }, el.action({ class: 'k-row-main', on: () => leave().then(go => go && openOne(m)) },
      el('span', {}, m.title), el('small', {}, noteOf(m)))))));
}

// ---- the page -------------------------------------------------------------------------------------------------------------------

async function read() {
  const [bench, jobs] = await Promise.all([project.workbench(), api(`${project.base}/jobs?limit=200`)]);
  S.jobs = project.jobs(jobs.jobs || []); S.assets = bench.assets || [];
  S.op = (bench.operations || []).find(o => o.id === SLOT) || null;
  S.problem = S.op?.problem || '';
  S.read = true;   // until then nothing is wrong yet, it is only being read
}

const app = document.getElementById('app');
bar({ chip: 'На этом ПК • без интернета', refresh: async () => { try { await read(); await status(); paintEngines(); paintBefore(); desk.resume(S.jobs, { run: SLOT }); } catch (e) { desk.fail('run', e.message); } } });

async function status() {
  try { S.status = await project.act(TOOL, 'status'); } catch (e) { S.status = null; }   // a phone may not ask: then the operation's own words are shown
}

if (!project.id) setChildren(app, el('p', { class: 'k-bad' }, 'Откройте инструмент из проекта: записи и тексты хранятся в нём.'));
else {
  setChildren(body, textBox, side);
  setChildren(app, record, body);
  paintRecord(); paintText(); paintSave(); paintBefore(); desk.paint();
  read().then(async () => {
    await status();
    paintEngines(); paintBefore();
    // the recording comes first and the job under way is followed after: its end is shown on the recording it was started for
    const source = await project.resourceFile(TOOL), going = S.jobs.find(j => j.operation === SLOT && !ENDED.has(j.status));
    const input = going?.inputs?.media, asset = input && S.assets.find(a => a.asset === input.asset);
    if (source) await show({ ...source, url: URL.createObjectURL(source.file) });
    else if (asset) await show({ title: asset.asset, url: project.url('companion', asset.file), ref: input.sha ? `${input.asset}@${input.sha}` : `${asset.asset}@${asset.sha}` });
    else if (!S.sound) { const last = history()[0]; if (last) await openOne(last); }
    desk.resume(S.jobs, { run: SLOT });
  }).catch(e => desk.fail('run', e.message));
}

addEventListener('beforeunload', ev => { if (dirty()) { ev.preventDefault(); ev.returnValue = ''; } });
