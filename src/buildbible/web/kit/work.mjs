// What a tool's page asks the Studio to do and what becomes of the answer: the row with the button of a form, the engines an
// operation offers, the window that chooses a file, a result that stays in the project or goes into the card of a thing.
// It knows nothing of any tool. The look of its parts is kit.css.
import { button, el, ENDED, fromStudio, icon, inside, jobLine, link, openThing, relabel, saveToThing, segmented, setChildren, when } from './kit.mjs';

const newKey = () => (globalThis.crypto?.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`);

/** The orders of a page: one row for all its modes, and every mode has its own work and its own error.
 *
 *  ``of(mode)`` is asked anew at every painting and tells what the button would do now: ``words`` and ``sign`` of the button,
 *  ``problem`` (why the tool cannot work here at all), ``refusal`` (what is still missing in the form), ``remark`` (what he should
 *  know before he presses), ``quiet`` (the work is done already and may be done anew: the button does not call for itself), ``price`` (words of a paid engine) and ``order``, a function that gives {operation, inputs, params} and may take files into work on its way.
 *  ``mark(mode)`` is remembered when the button is pressed; ``done(mode, job, marked)`` gets it with the finished job. */
export function orders(project, { box, mode, of, mark = () => null, done, moved = () => {} }) {
  const live = {}, error = {};
  // the button stays the same node: painted anew between press and release (he has just left a field), it would lose the click
  const said = el('p', {}), go = button('', { class: 'is-go', on: run }), face = {};
  let sending = null;   // the mode of the order on its way; a page may have a mode without a name

  function paint() {
    const m = mode(), job = live[m];
    if (job) {
      if (box.firstElementChild?.job === job.id) box.firstElementChild.set(job);
      else setChildren(box, jobLine(project, job, text => { error[m] = text; paint(); }));
      return;
    }
    const { words, sign = 'bolt', refusal = '', problem = '', remark = '', quiet = false } = of(m), bad = error[m] || problem;
    const text = sending === m ? 'Отдаю в работу…' : bad || refusal || remark, wrong = bad && sending !== m;
    said.hidden = !text; said.className = wrong ? 'k-bad' : 'k-note'; said.setAttribute('role', wrong ? 'alert' : 'status');
    if (said.textContent !== text) said.textContent = text;
    if (face.words !== words || face.sign !== sign) { Object.assign(face, { words, sign }); relabel(go, words, sign); }
    go.classList.toggle('is-go', !quiet);
    go.disabled = Boolean(refusal || problem || sending !== null);
    if (go.parentNode !== box) setChildren(box, said, go);
  }

  async function run() {
    const m = mode(), what = of(m);
    if (live[m] || sending !== null || what.problem || what.refusal) return;
    if (what.price && !await agreed(what.price, what.engine)) return;
    const marked = mark(m);
    sending = m; error[m] = ''; paint();
    try { follow(m, await project.start({ ...await what.order(), key: newKey() }), marked); } catch (e) { error[m] = e.message; }
    sending = null; paint();
  }

  /** The line of a job of this mode until it ends: of the one just started, or of one that was under way when the page opened. */
  async function follow(m, job, marked = mark(m)) {
    live[m] = job; moved(m);
    try {
      const end = await project.watch(job.id, state => { live[m] = state; if (mode() === m) paint(); });
      live[m] = null; moved(m);
      if (end.status === 'preview') await done(m, end, marked);
      else if (end.status !== 'cancelled') error[m] = end.error || 'Работа не дошла до конца: запустите её ещё раз';
    } catch (e) { live[m] = null; error[m] = e.message; moved(m); }
    if (mode() === m) paint();
  }

  return {
    paint, run, follow, isLive: m => Boolean(live[m]),
    fail(m, text) { error[m] = text; if (mode() === m) paint(); },
    /** The jobs have been read anew: the work under way that the page does not follow (it has just been opened, or the
     *  connection was lost) is followed again, and what was said before no longer holds. ``modes``: {mode: id of its operation}. */
    resume(jobs, modes) {
      for (const [m, id] of Object.entries(modes)) { error[m] = ''; const job = !live[m] && jobs.find(j => j.operation === id && !ENDED.has(j.status)); if (job) follow(m, job); }
      paint();
    },
  };
}

/** A question over the page. ``choices``: [id, words, look, sign]; the answer is the id of the pressed one, '' when nothing was chosen. */
export function question(title, words, choices, label = title) {
  return new Promise(answer => {
    let said = '';
    const dialog = el('dialog', { class: 'k-dialog is-ask', 'aria-label': label, on: { close: () => { dialog.remove(); answer(said); } } },
      el('h2', {}, title), words ? el('p', { class: 'k-note' }, words) : null,
      el('div', { class: 'k-ends' }, button('Отмена', { on: () => dialog.close() }), choices.map(([id, text, look = '', sign = '']) => button(text, { class: look, on: () => { said = id; dialog.close(); } }, sign))));
    document.body.append(dialog);
    dialog.showModal();
  });
}

/** Whose the files are that were brought from outside: asked once for each and remembered. ``asks``: [{sha, name}]; the answer —
 *  {sha: {origin, source, license}}, or null when he has closed the window. */
export function whoseFiles(asks, done = 'Положить в карточку') {
  return new Promise(answer => {
    const now = new Map(asks.map(a => [a.sha, { origin: '', source: '', license: '' }])), known = el('datalist', { id: 'k-licenses' }, globalThis.BBControls.LICENSES.map(l => el.option({ value: l })));
    let said = null;
    const go = button(done, { class: 'is-go', disabled: true, on: () => { said = Object.fromEntries(now); dialog.close(); } }, 'save');
    const tick = () => { go.disabled = ![...now.values()].every(v => v.origin === 'own' || (v.origin && v.source.trim() && v.license.trim())); };
    const row = ({ sha, name }) => {
      const v = now.get(sha), field = (key, words, more = {}) => el('label', { class: 'k-field' }, el('span', { class: 'k-label' }, words), el('input', { class: 'k-input', type: 'text', maxlength: 300, ...more, on: { input: ev => { v[key] = ev.target.value; tick(); } } }));
      const more = el('div', { class: 'k-whose-more', hidden: true }, field('source', 'Откуда: адрес или имя автора'), field('license', 'На каких условиях', { list: 'k-licenses' }));
      return el('section', {}, el('h3', {}, name), segmented(`Чей файл ${name}`, [['own', 'Мой'], ['outside', 'Со стороны']], '', id => { v.origin = id; more.hidden = id !== 'outside'; tick(); if (!more.hidden) more.querySelector('input').focus(); }), more);
    };
    const title = asks.length > 1 ? 'Чьи это файлы?' : 'Чей это файл?';
    const dialog = el('dialog', { class: 'k-dialog is-ask', 'aria-label': title, on: { close: () => { dialog.remove(); answer(said); } } },
      el('h2', {}, title), el('p', { class: 'k-note' }, 'Ответ запишется в карточку рядом с файлом, второй раз о нём не спросим.'), el('div', { class: 'k-whose' }, asks.map(row)), known,
      el('div', { class: 'k-ends' }, button('Отмена', { on: () => dialog.close() }), go));
    document.body.append(dialog);
    dialog.showModal();
  });
}

/** The owner's money is asked about before every run, never after. */
export const agreed = async (price, engine = '') => await question(`${engine || 'Движок'}: ${price}`, 'Деньги спишутся с вашего счёта в этом сервисе.', [['yes', 'Запустить платно', 'is-go', 'bolt']], 'Платный движок') === 'yes';

// ---- the engines of an operation --------------------------------------------------------------------------------------

/** The engines an operation offers, as short words for one press: [{id, name, where, about, price, idle}].
 *  «Имя (программа на этом ПК)» → «Имя», «ПК». ``idle``: fields of the form this engine does not read; ``english``: a Russian
 *  description is translated for it. */
export function enginesOf(operation) {
  const field = operation?.params?.properties?.engine;
  return (field?.enum || []).map(id => {
    const full = field.enum_titles?.[id] || id, cut = /^(.*?)\s*\(([^)]*)\)\s*$/.exec(full), price = field.enum_paid?.[id] || '';
    const where = price ? 'платно' : /на этом ПК/i.test(cut?.[2] || '') ? 'ПК' : /подписк/i.test(cut?.[2] || '') ? 'подписка' : '';
    return { id, name: cut ? cut[1] : full, where, about: field.enum_about?.[id] || '', price, idle: field.enum_idle?.[id] || [], english: (field.enum_english || []).includes(id) };
  });
}

/** The choice of an engine: one press, and what it is and costs is said in the hint of its button. */
export function enginePicker(operation, value, pick) {
  return segmented('Движок', enginesOf(operation).map(e => [e.id, [e.name, e.where ? el('small', { class: e.price ? 'is-paid' : null }, e.where) : null], null, [e.about, e.price].filter(Boolean).join('\n\n')]), value, pick, { class: 'is-free' });
}

// ---- the window «Выбрать файл» --------------------------------------------------------------------------------------------

/** A window that chooses one file. ``parts(query)`` → [[title, nodes of rows]] is asked at every letter; ``read()`` brings what is
 *  not known yet, and what is known stands in the window meanwhile; ``own(file)`` takes a file of this computer. The answer: ``{close, paint}``. */
export function filePicker({ label, hint = 'Название или папка', accept, empty, parts, read = null, own, shut = null, class: look = '' }) {
  const search = el('input', { class: 'k-input', type: 'search', placeholder: hint, 'aria-label': `${label}: найти` });
  const list = el('div', {});
  const file = el('input', { type: 'file', accept, hidden: true });
  file.addEventListener('change', () => { if (file.files[0]) { dialog.close(); own(file.files[0]); } });
  const dialog = el('dialog', { class: `k-dialog ${look}`.trim(), 'aria-label': label, on: { close: () => { shut?.(); dialog.remove(); } } },
    el('div', { class: 'k-panel-head' }, search, file, button('С компьютера', { class: 'is-small', on: () => file.click() }, 'folder'), button('', { class: 'is-small is-sign', 'aria-label': 'Закрыть', on: () => dialog.close() }, 'close')),
    el('div', { class: 'k-dialog-body' }, list));
  let failed = '', reading = Boolean(read);
  const paint = () => {
    const query = search.value.trim().toLowerCase(), found = parts(query).filter(([, rows]) => rows.length);
    setChildren(list, failed ? el('p', { class: 'k-bad' }, failed) : null, found.map(([title, rows, kind = 'k-list']) => [el('h3', {}, title), el('ul', { class: kind }, rows)]),
      reading ? el('p', { class: 'k-note', role: 'status' }, 'Читаю файлы проекта…') : found.length ? null : el('p', { class: 'k-note' }, query ? 'С таким названием ничего нет.' : empty));
  };
  search.addEventListener('input', paint);
  takesDrop(dialog, f => accept.split(',').some(a => (a.startsWith('.') ? f.name.toLowerCase().endsWith(a) : a.endsWith('/*') ? f.type.startsWith(a.slice(0, -1)) : f.type === a)), f => { dialog.close(); own(f); });
  document.body.append(dialog);
  dialog.showModal();
  paint();
  if (read) Promise.resolve(read()).catch(e => { failed = `Файлы проекта не прочитались: ${e.message}`; }).then(() => { reading = false; paint(); });
  return { close: () => dialog.close(), paint };
}

/** One row of the window «Выбрать файл». */
export const fileRow = (title, note, take, first = null) => el('li', { class: 'k-row' }, first, el('button', { type: 'button', class: 'k-row-main', on: take }, el('span', {}, title), el('small', {}, note)));

/** The first file among those pasted or dropped that fits. */
export const fileOf = (data, fits) => [...(data?.files || [])].find(fits) || null;

/** A file dropped on a place of the page: ``take(file, all)`` gets the first that fits and all that do. Of places one within another
 *  the inner one takes it. */
export function takesDrop(node, fits, take) {
  const over = on => node.classList.toggle('is-over', on);
  node.addEventListener('dragover', ev => { if (![...ev.dataTransfer.items].some(i => i.kind === 'file')) return; ev.preventDefault(); over(true); });
  node.addEventListener('dragleave', ev => { if (!node.contains(ev.relatedTarget)) over(false); });
  node.addEventListener('drop', ev => { over(false); if (ev.defaultPrevented) return; const file = fileOf(ev.dataTransfer, fits); if (file) { ev.preventDefault(); take(file, [...ev.dataTransfer.files].filter(fits)); } });
  return node;
}

/** A file dropped past every place of the page, or pasted: ``take(file, all)`` gets the first that fits and all that do. Without
 *  this the browser opens a dropped file instead of the page.
 *  ``refused()``: what was dropped does not fit. Words pasted into a field stay words, whatever picture lies beside them. */
export function pageTakes(fits, take, refused = null) {
  document.addEventListener('dragover', ev => { if (ev.dataTransfer?.types.includes('Files')) ev.preventDefault(); });
  document.addEventListener('drop', ev => {
    if (ev.defaultPrevented || !ev.dataTransfer?.types.includes('Files')) return;
    ev.preventDefault();
    const file = document.querySelector('dialog[open]') ? null : fileOf(ev.dataTransfer, fits);
    if (file) take(file, [...ev.dataTransfer.files].filter(fits)); else refused?.();
  });
  document.addEventListener('paste', ev => {
    const words = ev.target.closest?.('input, textarea') && ev.clipboardData?.types.includes('text/plain');
    const file = words || document.querySelector('dialog[open]') ? null : fileOf(ev.clipboardData, fits);
    if (file) { ev.preventDefault(); take(file, [file]); }
  });
}

// ---- what becomes of a result -----------------------------------------------------------------------------------------------

/** «Скачать» under the name the page shows. A browser takes the name from the answer and not from ``download``, so the address
 *  carries it. ``made`` is what ``project.made`` gave; a title without the ending of the file gets it. */
export function saveLink(made, words = 'Скачать') {
  const ending = /\.\w{1,8}$/.exec(made.path)?.[0] || '', name = made.title.toLowerCase().endsWith(ending.toLowerCase()) ? made.title : made.title + ending;
  return el('a', { class: 'k-btn is-small', href: `${made.url}&save=${encodeURIComponent(name)}`, download: name }, icon('down'), el('span', {}, words));
}

/** «Оставить в проекте», or where the result already lies. ``held``: the file in work with the same content; ``done()`` is
 *  called when it has stayed, ``failed(words)`` when it has not. */
export function keepButton(project, { job, output, name, held, done, failed }) {
  // Equal bytes in a different resource do not mean this result has been kept.
  if (held && project.thing && !held.log?.some(e => e.job === job && e.sha === held.sha)) held = null;
  if (held) return el('span', { class: 'k-held', title: 'Лежит среди файлов в работе' }, icon('tick', 15), `В проекте: ${held.asset}`);
  const node = button('Оставить в проекте', { class: 'is-small is-yes', on: async () => {
    node.disabled = true;
    try { await project.keep(job, output, name); await done(); } catch (e) { node.disabled = false; failed(e.message); }
  } }, 'tick');
  return node;
}

let asked = null;  // where the outcome is told: the card of a thing is being chosen in the Studio
let listens = false;
/** Puts files (of BuildBible, or of another ``root``) into the card of a thing: the Studio asks which one, ``tell(words)`` hears where they are now. */
export function toThing(project, files, text, tell) {
  if (!listens) {
    listens = true;
    fromStudio({ 'bb-saved-to-thing': ({ result }) => {
      if (result && asked) asked(['В карточке: ', link(`${result.name}, версия ${result.version}`, () => openThing(project.id, result.thing))]);
      asked = null;
    } });
  }
  asked = tell;
  saveToThing(project.id, files.map(f => ({ from: `${f.root || 'companion'}:${f.path}`, role: f.role, label: f.label })), text);
}
/** The same as a small action; there is none outside the Studio: nobody would ask which thing. */
export const thingLink = (project, files, text, tell) => (inside() ? link('В карточку вещи', () => toThing(project, files, text, tell), { title: 'Положить в карточку вещи проекта' }) : null);

/** One small card of the row «Что сделали инструменты»: a picture (or a sign), words and a press. */
export function miniCard({ picture = '', sign = 'cube', title, at, note = '', shown = false, on }) {
  return el('button', { type: 'button', class: 'k-mini', 'aria-pressed': String(shown), title, on },
    el('span', { class: 'k-mini-pic' }, picture ? el('img', { src: picture, alt: '', loading: 'lazy' }) : icon(sign, 24)), el('span', { class: 'k-mini-words' }, el('b', {}, title), el('small', {}, [note, when(at)].filter(Boolean).join(', '))));
}
