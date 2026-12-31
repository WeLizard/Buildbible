// The owner's bin: a dependency checked preview before moving old files, plus the files already put away.
import { button, count, el, icon, setChildren, when, windowOf } from '/static/kit/kit.mjs';
import { film } from '/static/kit/film.mjs';
import { sizeWords } from './rules.mjs';

const ROWS = 40;
const files = n => count(n, 'файл', 'файла', 'файлов');
const groups = [
  ['eligible', 'Можно убрать'], ['confirm', 'Нужно подтверждение'], ['blocked', 'Нельзя убрать'],
];
const roles = { input: 'исходник', source: 'исходник', derived: 'производный файл', version: 'версия', artifact: 'артефакт', proof: 'доказательство', preview: 'превью', storyboard: 'раскадровка', temporary: 'временный файл', unknown: 'роль не подтверждена' };
const dateWords = value => {
  if (!value) return 'нет';
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? String(value) : date.toLocaleString('ru-RU');
};
const modifiedWords = value => value ? dateWords(new Date(Number(value) / 1e6).toISOString()) : 'неизвестно';
const localMidnight = day => new Date(`${day}T00:00:00`).toISOString();
const keyWords = key => String(key || '').replace(/^([^:]+):/, '$1 · ');

/** Stands in the place of the card until he chooses something else to look at. */
export function slipOf(name, item, back) {
  const said = el('p', { class: 'rb-slip-said', role: 'status' }, item.count > 1 ? `В корзине: ${files(item.count)}` : 'В корзине');
  const undo = button('Вернуть', { on: async () => {
    undo.disabled = true; said.className = 'rb-slip-said'; said.textContent = 'Возвращаю…';
    try { await back(); } catch (e) { undo.disabled = false; said.className = 'rb-slip-said k-bad'; said.textContent = `Не вернулось: ${e.message}`; }
  } }, 'refresh');
  const node = el('article', { class: 'k-panel rb-card rb-slip', 'aria-label': `${name}: в корзине` }, icon('trash', 30), el('h2', { class: 'rb-item-name', title: name }, name), said, undo);
  return { node, undo, version() {} };
}

/** What did not come back with the rest: its file was not in the bin any more. */
export const lostWords = item => !item.missing?.length ? '' : `${item.title}: вернулось не всё. ${item.missing.length === 1 ? 'Этого файла' : 'Этих файлов'} в корзине уже не было: ${item.missing.slice(0, 5).join(', ')}${item.missing.length > 5 ? ` и ещё ${item.missing.length - 5}` : ''}.`;

/**
 * `plan` is read-only. The first call omits `keys` to inspect all marked files; a second call binds a chosen set to a fresh token.
 * Existing bin entries keep their independent restore/permanent-delete controls.
 */
export function binWindow({ list, back, burn, urlOf, close = null, plan, apply, urlForKey = urlOf, projectName = 'проект' }) {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'местное время';
  const scopeSwitch = el('div', { class: 'rb-bin-scope-switch', role: 'group', 'aria-label': 'Раздел общей корзины' });
  const scopeButtons = new Map([
    ['materials', el.action({ class: 'rb-bin-scope-button', 'data-scope': 'materials', 'aria-pressed': 'true', on: () => setScope('materials') }, 'Материалы доски')],
    ['temporary', el.action({ class: 'rb-bin-scope-button', 'data-scope': 'temporary', 'aria-pressed': 'false', on: () => setScope('temporary') }, 'Временные файлы и восстановимые копии')],
  ]);
  setChildren(scopeSwitch, ...scopeButtons.values());
  const results = el('div', { class: 'rb-bin-plan-results', 'aria-live': 'polite' });
  const archive = el('section', { class: 'rb-bin-archive', 'aria-label': 'Файлы, уже помещённые в корзину' });
  const rows = el('div', { class: 'rb-bin-rows' });
  const said = el.note({ role: 'status' }, 'Читаю корзину…');
  const before = el.textBox({ class: 'rb-bin-date', type: 'date', value: '2026-12-20', 'aria-label': 'Убрать файлы, старше даты' });
  const verdict = el.dropdown({ 'aria-label': 'Оценка файлов' },
    el.option({ value: 'all' }, 'Любая оценка'), el.option({ value: 'like' }, 'Принято'), el.option({ value: 'dislike' }, 'Отклонено'));
  const planButton = button('Рассчитать кандидатов', { class: 'is-go', on: () => inspectAll() }, 'find');
  let items = [], unread = [], room = ROWS, planRoom = ROWS, films = [], snapshot = null, selected = new Set(), busy = false, applying = false, calcId = 0, scope = 'materials';
  const dialog = windowOf(`Корзина проекта · ${projectName}`, [scopeSwitch, said, results, archive], { class: 'rb-bin', shut: () => { calcId += 1; snapshot = null; selected.clear(); films.forEach(f => f.drop()); close?.(); } });

  const tell = (text, bad = false) => { said.className = bad ? 'k-bad' : 'k-note'; said.textContent = text; said.hidden = !text; };
  const request = keys => {
    if (!before.value) throw new Error('Укажи дату границы.');
    const data = scope === 'temporary'
      ? { before: localMidnight(before.value), verdict: 'all', scope: 'temporary' }
      : { before: localMidnight(before.value), verdict: verdict.value };
    if (keys !== undefined) data.keys = keys;
    return data;
  };
  function invalidate(clear = false) {
    calcId += 1;
    if (clear) { snapshot = null; selected = new Set(); busy = false; }
    else if (snapshot) snapshot = { ...snapshot, token: null, selected: false };
  }
  function statusOf(row) {
    return row.verdict === 'like' ? 'Принято' : row.verdict === 'dislike' ? 'Отклонено' : row.verdict === 'rework' ? 'На доработку' : 'Нет окончательной оценки';
  }
  function setScope(next) {
    if (applying || !['materials', 'temporary'].includes(next) || scope === next) return;
    scope = next;
    invalidate(true); planRoom = ROWS;
    for (const [id, button] of scopeButtons) button.setAttribute('aria-pressed', String(id === scope));
    tell('');
    paintPlan([]);
  }
  function fileLink(key, title = keyWords(key)) {
    const url = urlForKey?.(key);
    return url ? el('a', { class: 'rb-bin-link', href: url, target: '_blank', rel: 'noopener noreferrer' }, title) : el('span', { class: 'rb-bin-key' }, title);
  }
  function dependencyLinks(row) {
    const links = [...new Set([...(row.links || []), ...(row.replacement ? [row.replacement] : [])])];
    return links.length ? el('p', { class: 'rb-bin-deps' }, el('b', {}, row.replacement ? 'Связи и замена: ' : 'Связи: '), ...links.flatMap((key, index) => [index ? el('span', {}, ', ') : null, fileLink(key)]).filter(Boolean)) : null;
  }
  function selectRow(row) {
    const allowed = row.group === 'eligible' || row.group === 'confirm';
    if (!allowed) return null;
    const check = el.check({ disabled: busy, checked: selected.has(row.key), 'aria-label': `Выбрать ${keyWords(row.key)}` });
    check.addEventListener('change', () => {
      if (check.checked && selected.size >= 200) { check.checked = false; tell('За один перенос можно выбрать не больше 200 файлов.', true); return; }
      if (check.checked) selected.add(row.key); else selected.delete(row.key);
      invalidate(); paintPlan(snapshot?.rows || []);
    });
    return check;
  }
  function planRow(row) {
    const checkbox = selectRow(row), blocked = row.group === 'blocked';
    const why = (row.blockers || []).length ? el('ul', { class: 'rb-bin-reasons' }, ...(row.blockers || []).map(text => el('li', {}, text))) : null;
    const temporary = scope === 'temporary';
    const jobStatus = { preview: 'результат создан', failed: 'завершено с ошибкой', cancelled: 'отменено',
      uncertain: 'итог неизвестен', interrupted: 'прервано', running: 'в работе', queued: 'в очереди' };
    const path = temporary
      ? el('details', {}, el('summary', {}, row.sha256 ? 'Пути и контрольная сумма' : 'Путь к копии'),
        el('p', {}, 'Копия · ', el('code', {}, row.key)),
        row.original_key ? el('p', {}, 'Оригинал · ', el('code', {}, row.original_key)) : null,
        row.sha256 ? el('p', {}, 'SHA-256 · ', el('code', {}, row.sha256)) : null)
      : el('details', {}, el('summary', {}, row.key.startsWith('companion:') ? 'Путь в BuildBible' : 'Путь в проекте'), el('span', {}, keyWords(row.key)));
    const tempWords = temporary ? [
      el('p', {}, [row.operation, row.job_id?.slice(0, 10), jobStatus[row.job_status] || 'завершение не подтверждено'].filter(Boolean).join(' · ')),
      el('p', {}, `${sizeWords(row.size)} · изменён ${modifiedWords(row.modified_ns)}`),
      row.copy_matches === true ? el('p', { class: 'rb-bin-copy-match' }, 'Копия совпадает с оригиналом') : null,
      path,
    ] : [
      path,
      el('p', {}, [roles[row.role] || row.role || 'роль не подтверждена', statusOf(row), sizeWords(row.size), row.reviewed ? `оценено ${dateWords(row.reviewed)}` : null, `изменён ${modifiedWords(row.modified_ns)}`, row.accepted_at ? `замена принята ${dateWords(row.accepted_at)}` : null].filter(Boolean).join(' · ')),
      row.review_proof === 'import' ? el('p', {}, 'Прежняя оценка сверена с сохранённой копией ББ.') : null,
      dependencyLinks(row),
    ];
    return el('article', { class: `rb-bin-plan-row is-${row.group || 'blocked'}`, 'data-key': row.key },
      checkbox ? el('label', { class: 'rb-bin-pick' }, checkbox, 'Выбрать') : el('span', { class: 'rb-bin-pick' }, blocked ? 'Защищён' : ''),
      el('div', { class: 'rb-bin-plan-words' },
        el('h3', { title: temporary ? row.key : keyWords(row.key) }, temporary ? row.key.split('/').pop() : fileLink(row.key, row.key.split('/').pop())),
        ...tempWords,
        why));
  }
  function paintPlan(rowsNow = []) {
    const totals = snapshot?.totals || {};
    const activeGroups = scope === 'temporary' ? groups.filter(([id]) => id !== 'confirm') : groups;
    const summary = el('div', { class: `rb-bin-totals${scope === 'temporary' ? ' is-temporary' : ''}` }, ...activeGroups.map(([id, title]) => {
      const total = totals[id] || { count: 0, bytes: 0 };
      return el('div', { class: `rb-bin-total is-${id}` }, el('b', {}, title), el('span', {}, `${files(total.count)} · ${sizeWords(total.bytes)}`));
    }));
    const warnings = Array.isArray(snapshot?.warnings) && snapshot.warnings.length
      ? el('ul', { class: 'rb-bin-reasons' }, ...snapshot.warnings.map(text => el('li', {}, String(text)))) : null;
    const countSelected = selected.size;
    planButton.disabled = busy;
    before.disabled = verdict.disabled = busy && Boolean(snapshot?.selected);
    archive.inert = busy;
    const doPlan = button(`Пересчитать выбранное · ${files(countSelected)}`, { class: 'is-go', disabled: !countSelected || busy, on: () => inspectSelected() }, 'refresh');
    const final = snapshot?.selected && snapshot.token
      ? el('section', { class: 'rb-bin-final', 'aria-label': 'Последнее подтверждение' },
        snapshot.notices?.length ? el('p', {}, 'Есть задачи без найденных связей. Проверь, что выбранные файлы им не нужны.') : null,
        el('p', {}, (totals.blocked?.count || 0) > 0
          ? 'Повторная проверка защитила часть файлов. Они исключены из выбора. Пересчитай оставшиеся.'
          : `Проверка обновлена для ${files(snapshot.rows.length)}. Файлы исчезнут из исходных папок. Перенос в корзину на том же диске не освободит место.`),
        button(`Перенести ${files(snapshot.rows.length)} в корзину`, { class: 'is-danger', disabled: busy || (totals.blocked?.count || 0) > 0, on: () => applySelection() }, 'trash')) : null;
    const ordered = rowsNow.slice().sort((a, b) => groups.findIndex(([id]) => id === a.group) - groups.findIndex(([id]) => id === b.group));
    const visible = ordered.slice(0, planRoom);
    const groupPanels = activeGroups.flatMap(([id, title]) => {
      const subset = visible.filter(row => row.group === id);
      const all = ordered.filter(row => row.group === id);
      if (!all.length) return [];
      const pickGroup = id === 'confirm' ? button(`Выбрать материалы с подтверждением · ${files(all.length)}`, { class: 'is-small', disabled: busy, on: () => {
        const remaining = all.filter(row => !selected.has(row.key)), roomLeft = Math.max(0, 200 - selected.size), add = remaining.slice(0, roomLeft);
        add.forEach(row => selected.add(row.key)); invalidate(); paintPlan(rowsNow);
        if (add.length < remaining.length) tell('Лимит выбора — 200 файлов.');
      } }) : null;
      return [el('section', { class: `rb-bin-plan-group is-${id}` },
        el('header', {}, el('h4', {}, `${title} · ${files(all.length)}`), pickGroup),
        ...subset.map(planRow))];
    });
    const more = ordered.length > visible.length ? button(`Показать ещё ${Math.min(ROWS, ordered.length - visible.length)}`, { class: 'is-small', on: () => { planRoom += ROWS; paintPlan(rowsNow); } }) : null;
    setChildren(results,
      el('div', { class: 'rb-bin-plan-head' },
        scope === 'temporary' ? el('p', {}, snapshot
          ? 'Оригиналы и результаты останутся на месте.'
          : 'Проверим копии входных файлов завершённых заданий. Место освободится после окончательного удаления копий из корзины.') : null,
        el('p', {}, `Выбранный день и всё, что новее, защищены (${zone}).`)),
      el('div', { class: `rb-bin-filters${scope === 'temporary' ? ' is-temporary' : ''}` }, el('label', {}, 'До даты', before), scope === 'temporary' ? null : el('label', {}, 'Оценка', verdict), planButton),
      snapshot ? summary : null, warnings,
      snapshot?.notices?.length ? el('details', { class: 'k-note' },
        el('summary', {}, 'Задачи без найденных связей · ' + snapshot.notices.length),
        el('p', {}, 'Они не блокируют весь проект. Если для работы нужны ещё не указанные файлы, оставь их на месте.'),
        el('div', {}, ...snapshot.notices.map(text => el('p', {}, text)))) : null,
      groupPanels.length ? el('div', { class: 'rb-bin-plan-list' }, ...groupPanels, more) : snapshot ? el.note({}, 'По этим условиям кандидатов нет.') : null,
      snapshot && !snapshot.selected && ordered.some(row => row.group !== 'blocked') ? doPlan : null,
      final);
  }
  async function inspectAll() {
    if (busy) return;
    const mine = ++calcId;
    busy = true; selected = new Set(); snapshot = null; tell('Считаю кандидатов…'); paintPlan();
    try {
      const payload = request();
      const result = await plan(payload); // keys deliberately omitted: this is the full dry calculation
      if (mine !== calcId) return;
      snapshot = { ...result, rows: result.rows || [], selected: false };
      planRoom = ROWS;
      selected = new Set(snapshot.rows.filter(r => r.group === 'eligible').map(r => r.key).slice(0, 200));
      paintPlan(snapshot.rows);
      tell(snapshot.rows.some(row => row.group !== 'blocked')
        ? 'Сверь состав и пересчитай выбранные файлы перед переносом.'
        : 'По этим условиям переносить нечего.');
    } catch (e) { if (mine === calcId) tell(`Не удалось рассчитать: ${e.message}`, true); }
    finally { if (mine === calcId) { busy = false; paintPlan(snapshot?.rows || []); } }
  }
  async function inspectSelected() {
    if (busy || !selected.size) return;
    const mine = ++calcId, keys = [...selected];
    busy = true; snapshot = null; tell('Повторно проверяю выбранные файлы и зависимости…'); paintPlan();
    try {
      const payload = request(keys);
      const result = await plan(payload);
      if (mine !== calcId) return;
      snapshot = { ...result, rows: result.rows || [], selected: true, keys };
      planRoom = ROWS;
      const blocked = (snapshot.totals?.blocked?.count || 0) > 0;
      if (blocked) {
        selected = new Set(snapshot.rows.filter(r => r.group !== 'blocked').map(r => r.key));
        snapshot = { ...snapshot, selected: false, token: null };
      }
      tell(blocked ? 'Повторная проверка исключила защищённые файлы. Пересчитай оставшиеся.' : 'Повторная проверка прошла. Последнее нажатие перенесёт только показанные файлы.', blocked);
    } catch (e) { if (mine === calcId) tell(`Повторная проверка не прошла: ${e.message}`, true); }
    finally { if (mine === calcId) { busy = false; paintPlan(snapshot?.rows || []); } }
  }
  async function applySelection() {
    if (busy || !snapshot?.selected || !snapshot.token || !snapshot.keys?.length) return;
    busy = true; applying = true; tell('Переношу выбранное в корзину…'); paintPlan(snapshot.rows);
    try {
      const result = await apply({ ...request(snapshot.keys), token: snapshot.token, confirm_external: true });
      const moved = result?.item?.count || result?.item?.files?.length || snapshot.keys.length;
      snapshot = null; selected = new Set();
      await read();
      tell(`Перенесено: ${files(moved)}.`);
    } catch (e) { invalidate(); tell(`Перенос не выполнен: ${e.message}`, true); }
    finally { applying = false; busy = false; paintPlan(snapshot?.rows || []); }
  }
  /** Files currently in the bin still have the original restore and burn controls. */
  function letGo() {
    films.forEach(f => f.drop()); films = [];
    for (const v of archive.querySelectorAll('video')) { v.pause(); v.removeAttribute('src'); v.load(); }
  }
  async function run(work, words) {
    let failed = '', word = '';
    dialog.inert = true; invalidate(true); paintPlan(); tell(words); letGo();
    try { word = await work(); } catch (e) { failed = e.message; }
    try { await read(); } catch (e) { failed ||= `Корзина не прочиталась: ${e.message}`; }
    tell(failed || word || 'Корзина обновлена.', Boolean(failed || word));
    dialog.inert = false;
  }
  function look(item) {
    if (item.scope === 'temporary') return el('span', { class: 'rb-bin-look', 'aria-hidden': 'true' }, icon('note', 26));
    const url = item.preview && urlOf(item.preview);
    if (item.kind === 'image' && url) return el('img', { class: 'rb-bin-look', src: `${url}&small=240`, alt: '', loading: 'lazy' });
    if (item.kind === 'video' && url) return el('video', { class: 'rb-bin-look', src: url, muted: true, preload: 'metadata', playsInline: true, 'aria-hidden': 'true' });
    return el('span', { class: 'rb-bin-look' }, icon('note', 26));
  }
  function binRow(item) {
    const temporary = item.scope === 'temporary';
    const ends = el('div', { class: 'rb-bin-acts' }), sight = el('div', { class: 'rb-bin-sight' }, look(item));
    const acts = () => [
      temporary || item.kind === 'image' ? null : button('', { class: 'is-sign is-small', title: item.kind === 'audio' ? 'Послушать' : 'Посмотреть', 'aria-label': `${item.kind === 'audio' ? 'Послушать' : 'Посмотреть'}: ${item.title}`, on: ev => {
        const player = film(urlOf(item.preview), { label: item.title, sound: item.kind === 'audio' });
        films.push(player); ev.currentTarget.remove(); setChildren(sight, player); node.classList.add('is-open'); player.toggle();
      } }, 'play'),
      button('Вернуть', { class: 'is-small', on: () => run(() => back(item), 'Возвращаю…') }, 'refresh'),
      item.guarded !== true ? el('span', { class: 'rb-bin-guarded', title: 'Проверки не разрешили окончательное удаление' }, 'Только вернуть')
        : button('Удалить навсегда', { class: 'is-small', on: () => sure('Вернуть будет нельзя.', () => [item], ends, acts) }, 'trash')];
    setChildren(ends, acts());
    const node = el('article', { class: `rb-bin-row${item.guarded === false ? ' is-guarded' : ''}`, 'aria-label': item.title }, sight,
      el('div', { class: 'rb-bin-words' }, el('h3', { title: item.title }, item.title), el('p', { title: item.path }, item.path),
        item.guarded === false ? el('p', { class: 'rb-bin-warning' }, 'Проверки запретили удалить навсегда. Файл можно вернуть.') : null,
        el('p', {}, [item.count > 1 && files(item.count), sizeWords(item.size), `убрано ${when(item.at)}`].filter(Boolean).join(', '))), ends);
    return node;
  }
  function sure(words, act, host, beforePaint) {
    const yes = button('Удалить', { class: 'is-danger', on: () => run(() => burn(act()), 'Удаляю…') });
    const no = button('Не удалять', { on: () => { setChildren(host, beforePaint()); host.querySelector('button')?.focus(); } });
    setChildren(host, el('span', { class: 'rb-bin-ask' }, words), yes, no); no.focus();
  }
  function paintArchive() {
    letGo();
    const removable = items.filter(item => item.guarded === true);
    const total = removable.reduce((sum, item) => sum + (Number(item.size) || 0), 0);
    const all = () => button('Удалить проверенные записи навсегда', { disabled: !removable.length, on: () => sure(`Удалить навсегда ${files(removable.reduce((n, item) => n + (item.count || 1), 0))}, ${sizeWords(total)}?`, () => removable, ends, all) }, 'trash');
    const ends = removable.length ? el('div', { class: 'rb-bin-acts' }, all()) : null;
    const content = [el('div', { class: 'rb-bin-head' }, el('div', {}, el('h3', {}, 'Уже в корзине'), items.length ? el('p', {}, `Занимает ${sizeWords(items.reduce((sum, item) => sum + (Number(item.size) || 0), 0))}. Перенос на том же диске не освобождает место.`) : null), ends)];
    if (unread.length) content.push(el.note({}, `Описание ${count(unread.length, 'записи', 'записей', 'записей')} не читается, поэтому в списке ${unread.length === 1 ? 'её' : 'их'} нет. Файлы целы и лежат в папке BuildBible этого проекта: ${unread.join(', ')}`));
    content.push(...items.slice(0, room).map(binRow));
    if (items.length > room) content.push(button(`Показать ещё ${Math.min(ROWS, items.length - room)}`, { on: () => { room += ROWS; paintArchive(); } }));
    if (!items.length && !unread.length) content.push(el.note({}, 'В корзине пусто.'));
    setChildren(rows, ...content.slice(1));
    setChildren(archive, content[0], rows);
  }
  async function read() { ({ items = [], unread = [] } = await list()); paintArchive(); }

  for (const input of [before, verdict]) input.addEventListener('change', () => {
    invalidate(true); planRoom = ROWS;
    tell('Условия изменились. Запусти новый расчёт кандидатов.');
    paintPlan([]);
  });
  read().catch(e => tell(`Корзина не прочиталась: ${e.message}`, true));
  paintPlan();
  tell('Расчёт покажет, какие версии можно убрать. Файлы останутся на месте.');
  return dialog;
}
