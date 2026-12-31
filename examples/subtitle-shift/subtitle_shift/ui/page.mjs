// Экран «Сдвиг субтитров». Всё общее берётся из набора страниц: элементы и файлы проекта — kit.mjs, кнопка запуска,
// окно выбора файла и «Оставить в проекте» — work.mjs. Данные попадают на страницу только как текст, через el().
import { bar, button, count, el, icon, projectOf, setChildren } from '/static/kit/kit.mjs';
import { filePicker, fileRow, keepButton, orders, pageTakes, saveLink, takesDrop } from '/static/kit/work.mjs';

const TOOL = 'subtitle-shift', EMPTY = 'Выберите файл SRT: здесь появятся реплики и новое время каждой.';
const project = projectOf(new URLSearchParams(location.search).get('project') || '');
const S = { ref: '', name: '', shift_s: 0, from_s: 0, seen: null, made: null, turn: 0 };
const isSrt = file => file.name.toLowerCase().endsWith('.srt');

const title = el('b', {}, 'Файл не выбран'), choose = button('Выбрать файл', { on: pick }, 'folder');
const source = el('section', { class: 'k-panel ss-source', 'aria-label': 'Исходный файл' }, icon('words', 18), title, choose);
const list = el('div', { class: 'ss-list', tabindex: '0', 'aria-label': 'Реплики' }), told = el.note({ role: 'status' });
const order = el('div', { class: 'ss-order' }), made = el('section', { class: 'k-panel ss-made', 'aria-label': 'Готовый файл', hidden: true });

function field(label, key, attrs) {
  const input = el.textBox({ type: 'number', step: '0.1', value: '0', ...attrs });
  input.addEventListener('input', () => { S[key] = Number(input.value) || 0; look(); });
  return el.field(label, input);
}
document.getElementById('app').append(source, el('div', { class: 'ss-work' },
  el('section', { class: 'k-panel', 'aria-label': 'Реплики' }, el.panelHead(el('h2', {}, 'Как станет'), told), list),
  el('section', { class: 'k-panel', 'aria-label': 'Сдвиг' }, el.panelHead(el('h2', {}, 'Сдвиг')), el('div', { class: 'ss-form' },
    field('Сдвинуть на, секунд', 'shift_s', { min: -36000, max: 36000 }), el.note({}, 'Плюс — реплики позже, минус — раньше.'),
    field('Начиная с, секунд', 'from_s', { min: 0, max: 36000 }), order))), made);

/** Реплики после сдвига, без задания: ответ приходит сразу. */
async function look() {
  if (!S.ref) { setChildren(list, el.note({}, EMPTY)); desk.paint(); return; }
  const mine = S.turn += 1;
  let words = '';
  try { S.seen = await project.act(TOOL, 'look', { subtitles: S.ref, shift_s: S.shift_s, from_s: S.from_s }); } catch (e) { S.seen = null; words = e.message; }
  if (mine !== S.turn) return;   // пока ждали, человек поменял число
  const bad = S.seen?.cues.filter(c => c.note).length || 0;
  told.textContent = S.seen ? [count(S.seen.count, 'реплика', 'реплики', 'реплик'), bad ? `с замечаниями: ${bad}` : '', S.seen.gone ? `ушли за начало: ${S.seen.gone}` : ''].filter(Boolean).join(', ') : '';
  setChildren(list, words ? el('p', { class: 'k-bad', role: 'alert' }, words) : S.seen.letters ? el('p', { class: 'ss-letters', role: 'status' }, S.seen.letters) : null, words ? null : S.seen.cues.map(c => el('div', { class: 'ss-cue' },
    el('time', {}, `${c.start} → ${c.end}`), el('p', {}, c.text), c.note ? el('small', {}, c.note) : null)));
  desk.paint();
}

const desk = orders(project, {
  box: order, mode: () => '',
  of: () => ({ words: 'Сделать файл', sign: 'save', refusal: !S.ref ? 'Сначала выберите файл.' : !S.seen ? 'Субтитры не прочитались.' : !S.seen.count ? 'После такого сдвига реплик не останется.' : !S.shift_s ? 'Укажите, на сколько сдвинуть.' : '',
    order: () => ({ operation: TOOL, inputs: { subtitles: S.ref }, params: { shift_s: S.shift_s, from_s: S.from_s } }) }),
  done: (_mode, job) => { S.made = { job: job.id, held: null, ...project.made(job, 'subtitles', S.name) }; paintMade(); },
});

function paintMade(failed = '') {
  made.hidden = !S.made;
  if (!S.made) return;
  const { job, title: name, held } = S.made;
  setChildren(made, el('b', {}, `Готово: ${name}`), el('div', { class: 'ss-acts' },
    saveLink(S.made),
    keepButton(project, { job, output: 'subtitles', name, held, failed: paintMade,
      done: async () => { const { assets } = await project.workbench(); S.made.held = assets.find(a => a.sha === S.made.sha) || null; paintMade(); } })),
  failed ? el('p', { class: 'k-bad', role: 'alert' }, failed) : null);
}

/** Файл берётся в работу копией: ``take`` возвращает «имя@версия». */
async function open(name, take) {
  title.textContent = `Беру в работу: ${name}…`;
  try { S.ref = await take(); S.name = name; S.made = null; title.textContent = name; } catch (e) { title.textContent = S.name || 'Файл не выбран'; setChildren(list, el('p', { class: 'k-bad', role: 'alert' }, `Файл не взят: ${e.message}`)); return; }
  choose.lastChild.textContent = 'Заменить файл';
  paintMade();
  await look();
}
const own = file => open(file.name, () => project.upload(file));
function pick() {
  let files = null;
  const window_ = filePicker({ label: 'Субтитры SRT', accept: '.srt', empty: 'Файлов SRT в проекте нет: выберите файл с компьютера.', own,
    read: async () => { files = (await project.act(TOOL, 'files')).files; },
    parts: query => [['Файлы проекта', (files || []).filter(path => path.toLowerCase().includes(query)).map(path => fileRow(path.split('/').pop(), path, () => { window_.close(); open(path.split('/').pop(), () => project.take('product', path)); }))]] });
}
takesDrop(source, isSrt, own);
pageTakes(isSrt, own);
bar({ refresh: look });
look();
