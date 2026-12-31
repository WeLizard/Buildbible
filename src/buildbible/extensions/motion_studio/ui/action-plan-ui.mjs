import { CHANNELS, addActions, importLibrary, makePlanStore, removeAction, saveAction } from './action-plan.mjs';
import { sha256Hex } from './dom.mjs';

const CHANNEL_LABELS = { body: 'Тело', hands: 'Кисти и пальцы', face: 'Лицо и взгляд', object: 'Предмет' };
const LIMIT = 2 * 1024 * 1024;
const SAMPLE = {
  title: 'Пример: действие у стола',
  sections: [{ id: 'interaction', short: 'Взаимодействие', nodes: [
    { id: 'stand', name: 'Стоять у стола', next: ['pick-up'] },
    { id: 'pick-up', name: 'Взять предмет', next: ['hold', 'cancel'] },
    { id: 'hold', name: 'Удерживать предмет' },
    { id: 'cancel', name: 'Отменить до касания' },
  ] }],
};

function tag(name, attrs = {}, ...parts) {
  const node = document.createElement(name);
  for (const [k,v] of Object.entries(attrs)) {
    if (k === 'text') node.textContent = v;
    else if (['value', 'selected', 'checked', 'disabled', 'hidden'].includes(k)) node[k] = v;
    else node.setAttribute(k, v);
  }
  node.append(...parts);
  return node;
}

function button(text, handle, attrs = {}) {
  const node = tag('button', { type: 'button', class: 'bn-btn', text, ...attrs });
  node.addEventListener('click', handle);
  return node;
}

function field(title, control) {
  return tag('label', { class: 'ms-plan-field' }, tag('span', { text: title }), control);
}

function textField(title, value, multiline = false) {
  const control = multiline ? tag('textarea', { rows: 3, maxlength: 12000, value })
    : tag('input', { type: 'text', maxlength: 2048, value });
  return { control, field: field(title, control) };
}

async function libraryFromBytes(bytes, id) {
  if (bytes.byteLength > LIMIT) throw new Error('Библиотека больше 2 МБ.');
  const sha = await sha256Hex(bytes);
  if (!sha) throw new Error('Нельзя проверить версию файла. Откройте Студию через HTTPS или localhost.');
  return importLibrary(JSON.parse(new TextDecoder().decode(bytes)), { id, sha });
}

export async function openActionPlan({ pid, projectName, projects, slots, request, fileUrl, sourceFileUrl, onOpenSlot }) {
  if (!pid || document.querySelector('.ms-action-plan')) return;
  const store = makePlanStore(pid, request, fileUrl);
  const title = tag('h2', { id: 'ms-plan-title', text: 'План действий: ' + projectName });
  const status = tag('p', { class: 'ms-plan-status', role: 'status', 'aria-live': 'polite' });
  const libraryArea = tag('section', { class: 'ms-plan-list' });
  const actionArea = tag('section', { class: 'ms-plan-list' });
  const editor = tag('section', { class: 'ms-plan-editor' });
  const dialog = tag('dialog', { class: 'bn-win is-wide bn-forms ms-action-plan', 'aria-labelledby': title.id });
  const source = tag('select', { 'aria-label': 'Проект с библиотекой' },
    ...projects.map(p => tag('option', { value: p.id, text: p.name || p.id, selected: p.id === pid })));
  const params = new URLSearchParams(location.search);
  const sourcePid = params.get('plan-library-project');
  if (projects.some(p => p.id === sourcePid)) source.value = sourcePid;
  const path = tag('input', {
    type: 'text', maxlength: 1000, placeholder: 'путь/к/дереву.json', value: params.get('plan-library-path') || '',
  });
  const file = tag('input', { type: 'file', accept: '.json,application/json' });
  let plan, base, library, current = '', dirty = false, busy = false, libraryBusy = false;
  let changed = false;
  let planReady;
  const selected = new Set();

  function tell(text, error = false) {
    status.textContent = text;
    status.classList.toggle('is-error', error);
  }
  function mark() {
    dirty = true;
    tell('Есть несохранённые изменения.');
    syncButtons();
  }
  function commitEditor() {
    if (!changed || !editor._read) return;
    plan = saveAction(plan, current, editor._read());
    changed = false;
  }
  function guarded(callback) {
    try {
      commitEditor();
      callback();
    } catch (error) {
      tell(error.message, true);
    }
  }
  function syncButtons() {
    save.disabled = !plan || !dirty || busy;
    append.disabled = !plan || !selected.size || busy;
  }
  async function loadPlan() {
    if (busy) return;
    busy = true;
    syncButtons();
    tell('Читаю текущий план…');
    try {
      ({ plan, base } = await store.load());
      dirty = false;
      changed = false;
      current = plan.actions.some(a => a.id === current) ? current : (plan.actions[0]?.id || '');
      tell(plan.actions.length ? 'План загружен.' : 'Это новый план. Выберите нужные действия из библиотеки.');
      renderPlan();
    } catch (error) {
      tell('План не загружен: ' + error.message, true);
    } finally {
      busy = false;
      syncButtons();
    }
  }
  async function loadLibrary(get) {
    if (planReady) await planReady;
    if (libraryBusy) return;
    libraryBusy = true;
    tell('Читаю библиотеку…');
    try {
      library = await get();
      selected.clear();
      filter.value = '';
      renderLibrary();
      tell('Библиотека: ' + library.title + ' · ' + library.nodes.size + ' действий.');
    } catch (error) {
      tell('Не удалось открыть библиотеку: ' + error.message, true);
    } finally {
      libraryBusy = false;
      syncButtons();
    }
  }

  const filter = tag('input', { type: 'search', placeholder: 'Поиск по названию или разделу', 'aria-label': 'Найти действие' });
  filter.addEventListener('input', renderLibrary);
  const append = button('Добавить выбранные', () => guarded(() => {
    const next = addActions(plan, library, [...selected]);
    if (next !== plan) {
      plan = next;
      current ||= next.actions[0]?.id || '';
      mark();
      renderPlan();
    }
    selected.clear();
    renderLibrary();
    syncButtons();
  }));
  function renderLibrary() {
    libraryArea.replaceChildren();
    if (!library) {
      libraryArea.append(tag('p', { text: 'Откройте существующее дерево или начните с примера.' }));
      return;
    }
    const query = filter.value.trim().toLocaleLowerCase();
    const groups = new Map();
    const known = new Set(plan?.actions.filter(a => a.source.library === library.id).map(a => a.source.node));
    for (const node of library.nodes.values()) {
      if (query && ![node.id, node.title, node.section].join(' ').toLocaleLowerCase().includes(query)) continue;
      if (!groups.has(node.section)) groups.set(node.section, []);
      const checkbox = tag('input', { type: 'checkbox', checked: known.has(node.id) || selected.has(node.id), disabled: known.has(node.id) });
      checkbox.addEventListener('change', () => {
        if (checkbox.checked) selected.add(node.id);
        else selected.delete(node.id);
        syncButtons();
      });
      const parent = library.nodes.get(node.parent);
      groups.get(node.section).push(tag('label', { class: 'ms-plan-choice', title: node.summary },
        checkbox, tag('span', { text: parent ? parent.title + ' › ' + node.title : node.title })));
    }
    for (const [name, nodes] of groups) {
      const group = tag('details', {}, tag('summary', { text: name + ' · ' + nodes.length }), ...nodes);
      if (query || groups.size === 1) group.open = true;
      libraryArea.append(group);
    }
    if (!groups.size) libraryArea.append(tag('p', { text: 'Ничего не найдено.' }));
  }

  function renderPlan() {
    actionArea.replaceChildren();
    editor.replaceChildren();
    editor._read = null;
    if (!plan) return;
    if (!plan.actions.length) actionArea.append(tag('p', { text: 'Пока ничего не выбрано.' }));
    for (const action of plan.actions) {
      const b = button(action.title, () => guarded(() => { current = action.id; renderPlan(); }), {
        'aria-pressed': String(action.id === current),
      });
      actionArea.append(b);
    }
    const action = plan.actions.find(a => a.id === current);
    if (!action) return;
    const name = textField('Название в этом проекте', action.title);
    const start = textField('Начало', action.start, true);
    const keys = textField('Ключевые позы, по одной на строку', action.keys.join('\n'), true);
    const exits = textField('Выходы и условия, по одному на строку', action.exits.join('\n'), true);
    const refs = textField('Выбранные ракурсы и материалы, по одному на строку', action.refs.join('\n'), true);
    const checks = CHANNELS.map(channel => ({
      channel, input: tag('input', { type: 'checkbox', checked: action.channels.includes(channel) }),
    }));
    const slot = tag('select', {}, tag('option', { value: '', text: 'Не связан' }),
      ...slots.map(s => tag('option', { value: s.id, text: s.title || s.id })));
    if (action.slot && !slots.some(s => s.id === action.slot)) {
      slot.append(tag('option', { value: action.slot, text: 'Этого состояния в наборе больше нет: ' + action.slot }));
    }
    slot.value = action.slot;
    const open = button('Открыть в наборе', () => {
      if (dirty || busy || !slots.some(s => s.id === slot.value)) return;
      dialog.close();
      onOpenSlot(slot.value);
    }, { disabled: dirty || !slots.some(s => s.id === slot.value) });
    const suggestions = plan.edges.filter(e => e.from === action.id)
      .map(e => plan.actions.find(a => a.id === e.to)?.title).filter(Boolean);
    editor.append(
      tag('p', { class: 'ms-plan-provenance', text: action.source.section + ' · ' + action.source.node + ' @ ' + action.source.sha.slice(0, 10) }),
      ...(suggestions.length ? [tag('p', { text: 'Связи из библиотеки, не привязки движка: ' + suggestions.join(' / ') })] : []),
      name.field, start.field, keys.field, exits.field, refs.field,
      tag('fieldset', {}, tag('legend', { text: 'Каналы' }),
        ...checks.map(c => tag('label', { class: 'ms-plan-choice' }, c.input, tag('span', { text: CHANNEL_LABELS[c.channel] })))),
      field('Состояние в наборе для игры', slot), open,
      tag('p', { text: 'Движок не требуется. Сохранение плана не запускает работу и не принимает результат.' }),
      button('Убрать из плана', () => {
        plan = removeAction(plan, action.id);
        changed = false;
        current = plan.actions[0]?.id || '';
        mark();
        renderPlan();
        renderLibrary();
      }),
    );
    editor._read = () => ({
      title: name.control.value, start: start.control.value,
      keys: keys.control.value.split(/\r?\n/), exits: exits.control.value.split(/\r?\n/),
      refs: refs.control.value.split(/\r?\n/),
      channels: checks.filter(c => c.input.checked).map(c => c.channel), slot: slot.value,
    });
    for (const element of [name.control, start.control, keys.control, exits.control, refs.control, slot, ...checks.map(c => c.input)]) {
      element.addEventListener('input', () => {
        changed = true;
        mark();
        open.disabled = true;
      });
    }
  }

  const save = button('Сохранить в проект', async () => {
    if (busy || !plan || !dirty) return;
    try {
      commitEditor();
      const submitted = plan;
      busy = true;
      syncButtons();
      base = await store.save(submitted, base);
      if (submitted === plan && !changed) {
        dirty = false;
        renderPlan();
        tell('Сохранено в проекте: версия ' + base.sha.slice(0, 10));
      } else tell('Часть изменений сохранена. Есть более новые несохранённые правки.');
    } catch (error) {
      tell(error.status === 409
        ? 'План изменён в другой вкладке. Ваши правки ещё здесь. Чтобы увидеть новую версию, сначала скопируйте нужное и откройте план заново.'
        : 'Не удалось сохранить: ' + error.message, true);
    } finally {
      busy = false;
      syncButtons();
    }
  }, { disabled: true, class: 'bn-btn is-main' });
  function close() {
    if (busy) return;
    if (dirty && !window.confirm('Закрыть план без сохранения изменений?')) return;
    dialog.close();
  }
  dialog.addEventListener('cancel', e => { e.preventDefault(); close(); });
  dialog.addEventListener('close', () => dialog.remove(), { once: true });
  const readSource = () => loadLibrary(async () => {
    const relative = path.value.trim();
    const from = source.value;
    if (!relative.toLocaleLowerCase().endsWith('.json')) throw new Error('Укажите относительный путь к JSON дерева.');
    const res = await fetch(sourceFileUrl(from, 'product', relative));
    if (!res.ok) throw new Error('Проект не предоставил файл (' + res.status + ').');
    if (Number(res.headers.get('Content-Length')) > LIMIT) throw new Error('Библиотека больше 2 МБ.');
    return libraryFromBytes(await res.arrayBuffer(), 'project:' + from + ':' + relative);
  });
  file.addEventListener('change', () => {
    const chosen = file.files?.[0];
    if (chosen) loadLibrary(async () => {
      if (chosen.size > LIMIT) throw new Error('Библиотека больше 2 МБ.');
      return libraryFromBytes(await chosen.arrayBuffer(), 'file:' + chosen.name);
    });
  });
  dialog.append(
    tag('header', { class: 'bn-win-head' }, title, button('Закрыть', close)),
    tag('div', { class: 'bn-win-body' }, tag('p', { text: 'Добавляйте только нужные действия. Исходное дерево, его обложки, видео и замечания не изменятся.' }),
    tag('details', { class: 'ms-plan-source' },
      tag('summary', { text: 'Откуда взять библиотеку' }),
      field('Проект-источник', source), field('JSON в проекте-источнике', path),
      button('Читать из проекта', readSource), field('Или выбрать JSON вручную', file),
      button('Открыть короткий пример', () => loadLibrary(() =>
        libraryFromBytes(new TextEncoder().encode(JSON.stringify(SAMPLE)), 'example:table')))),
    tag('div', { class: 'ms-plan-columns' },
      tag('section', {}, tag('h3', { text: 'Библиотека действий' }), filter, libraryArea, append),
      tag('section', {}, tag('h3', { text: 'Действия проекта' }), actionArea),
      editor)),
    tag('footer', {}, status, save),
  );
  document.getElementById('ms-app').append(dialog);  // the colours are named there
  dialog.showModal();
  syncButtons();
  planReady = loadPlan();
  await planReady;
  if (sourcePid && path.value && dialog.open) await readSource();
}
