/** Model first. Keep edits local when switching between a prop and the project selection. */
import { mountGrip } from './prop-view.mjs';

const modes = { hand: 'Рука', both: 'Две руки', paw: 'Лапа', mouth: 'Зубы' };
const fingers = { thumb: 'Большой', index: 'Указательный', middle: 'Средний', ring: 'Безымянный', little: 'Мизинец' };
const clean = v => Math.abs(v) < 1e-10 ? 0 : Number(v.toPrecision(7));
const fmt = v => v.toLocaleString('ru-RU', { maximumSignificantDigits: 4 });
const massOf = d => d.byVolume ? d.density * d.row.volume_m3 : d.mass;
const weight = kg => kg > 0 ? (kg < 1 ? fmt(kg * 1000) + ' г' : fmt(kg) + ' кг') : 'Укажите массу';
const sizeOf = row => [row.size[0], row.size[2], row.size[1]].map(v => fmt(v * 100)).join(' × ') + ' см';
function problem(d) {
  if (!d) return 'Нет модели';
  const g = d.grip;
  if (d.failed) return 'Проверьте модель';
  if (!(massOf(d) > 0)) return d.byVolume ? 'Укажите плотность' : 'Укажите массу';
  if (!d.dimensions.every(n => n > 0)) return 'Уточните размер в точных настройках';
  if (!(g.width > 0 && g.depth > 0)) return 'Укажите ширину и толщину хвата';
  if (!['point', 'axis', 'flat'].every(k => g[k].every(Number.isFinite))) return 'Заполните координаты хвата';
  if (g.point.some((v, i) => v < d.row.bounds[0][i] - 1e-6 || v > d.row.bounds[1][i] + 1e-6)) return 'Точка вне модели';
  if (d.row.manual_grip && !d.checked) return 'Проверьте хват';
  return '';
}
const ready = d => !problem(d);
const decision = d => ({
  thing: d.row.thing, token: d.row.token, dimensions: d.dimensions, checked_grip: d.checked,
  mass_kg: d.byVolume ? null : d.mass, density_kg_m3: d.byVolume ? d.density : null, remember: d.byVolume && d.remember,
  grip: { ...d.grip, fingers: ['hand', 'both'].includes(d.grip.mode) ? d.grip.fingers : [] },
});

export function physicsPanel(projectId, id, first, { api, el, button, saved, fileUrl, openCard, openModel }) {
  const box = (cls, ...children) => el('div', { class: 'pv-' + cls }, ...children);
  const btn = (label, fn, cls = 'secondary small', props = {}) => button(label, fn, cls, props);
  const drafts = new Map(), selected = new Set();
  const status = el('span', { class: 'pv-error', role: 'status' });
  const title = el('h3', {}, 'Физика и хват'), heading = box('header'), body = box('body'), foot = box('footer');
  const dialog = el('dialog', { class: 'mb-dialog pv-dialog', 'aria-label': 'Физика и хват' }, heading, body, foot);
  let catalog, query = '', subset = 'all';
  let view, busy = false, batch, listTurn = 0, dirty = false;
  function draft(row) {
    if (!row?.grip) return null;
    if (!drafts.has(row.thing)) {
      const [x, y, z] = row.size;
      drafts.set(row.thing, { row, dimensions: [...(row.previous.size || [x, z, y])], grip: structuredClone(row.grip),
        mass: row.mass_kg, density: row.density_kg_m3, byVolume: row.by_volume || (!row.mass_kg && !!row.computed_kg),
        checked: false, remember: false });
    }
    return drafts.get(row.thing);
  }
  function stop() {
    view?.dispose(); view = null;
    listTurn++;
    status.textContent = '';
  }
  function close() {
    if (busy) return;
    if (dirty && !window.confirm('Закрыть без сохранения правок?')) return;
    dialog.close();
  }
  function header(action) {
    heading.replaceChildren(title, action, btn('×', close, 'secondary small pv-x', { 'aria-label': 'Закрыть' }));
  }
  function segments(labels, current, onPick, name) {
    const group = el('div', { class: 'pv-segments', role: 'group', 'aria-label': name });
    for (const [k, label] of Object.entries(labels)) {
      const b = btn(label, () => {
        for (const node of group.children) node.setAttribute('aria-pressed', node === b);
        onPick(k);
      }, 'secondary small', { 'aria-pressed': String(k === current) });
      group.append(b);
    }
    return group;
  }
  function number(name, value, set, unit = '', min = null) {
    const input = el('input', { type: 'number', step: 'any', min, 'aria-label': name, value: value == null ? '' : clean(value) });
    input.addEventListener('input', () => { dirty = true; set(input.valueAsNumber); });
    return { input, node: box('num', input, unit && el('span', {}, unit)) };
  }
  function check(name, on, set) {
    const input = el('input', { type: 'checkbox', 'aria-label': name, checked: on });
    input.addEventListener('change', () => set(input.checked));
    return el('label', { class: 'pv-check' }, input, name);
  }
  async function submit(items) {
    if (busy || !items.length || items.some(d => !ready(d))) return;
    const rest = [...drafts.values()].filter(d => d.edited && !items.includes(d));
    if (rest.length && !window.confirm('Есть правки вне выбора. Сохранить только выбранные предметы и закрыть окно?')) return;
    busy = true;
    try {
      status.textContent = 'Сверяю версии…';
      body.inert = true; foot.inert = true; heading.inert = true;
      await api(projectId, '/conveyor/card', { physics: items.map(decision) });
      dialog.close(); saved(projectId, id);
    } catch (e) { status.textContent = e.message; }
    finally { busy = body.inert = foot.inert = heading.inert = false; }
  }

  function editor(d, fromList = false) {
    stop();
    dialog.classList.remove('pv-listing');
    const { row } = d, g = d.grip;
    header(btn(fromList ? '‹ К списку' : 'Все предметы проекта', () => list(batch?.offset || 0)));
    const canvas = box('scene'), error = box('failure');
    error.hidden = true;
    let loaded = false;
    const viewport = box('viewport', canvas, error,
      box('camera', segments({ corner: '¾', front: 'Спереди', side: 'Сбоку', top: 'Сверху' }, 'corner', side => view?.look(side), 'Ракурс')),
      box('tip', 'Тяни кольцо, чтобы переместить хват. Вращай модель за фон.'));
    const model = box('model', viewport,
      box('strip', box('fact', el('small', {}, 'Размер модели'), el('b', {}, sizeOf(row))),
        box('fact', el('small', {}, 'Материал'), el('b', {}, row.material || 'Не указан')),
        box('fact', el('small', {}, 'Объём'), el('b', {}, row.volume_m3 ? fmt(row.volume_m3 * 1000) + ' л' : 'Не определён'))));
    const panel = box('settings');
    const done = btn(fromList ? 'Включить в выбор' : row.confirmed ? 'Сохранить параметры' : 'Принять параметры', () => {
      if (!fromList) return submit([d]);
      selected.add(row.thing); list(batch.offset);
    }, 'primary small pv-submit');
    const massSummary = el('b'), massInputs = box('inputs'), warning = box('warning');
    function update() {
      status.textContent = loaded && !ready(d) && (d.edited || massOf(d) > 0) ? problem(d) : '';
      massSummary.textContent = weight(massOf(d));
      done.disabled = !loaded || !ready(d);
      warning.textContent = ['paw', 'mouth'].includes(g.mode)
        ? (g.mode === 'mouth' ? 'Хват зубами сохранится в карточке. В анимации пока нет привязки ко рту.' : 'Для примерки нужна управляемая передняя лапа.') : '';
      warning.hidden = !warning.textContent;
    }
    const change = () => { d.edited = dirty = true; update(); };
    function massForm() {
      const content = [];
      if (d.byVolume) {
        content.push(el('label', {}, 'Плотность материала', number('Плотность, кг/м³', d.density, n => { d.density = n; change(); }, 'кг/м³', 0).node));
        if (row.material) content.push(check('Запомнить для «' + row.material + '» в проекте', d.remember, on => { d.remember = on; change(); }));
        content.push(el('small', {}, 'Для сплошной модели. Если внутри пусто, задай массу вручную.'));
      } else {
        content.push(el('label', {}, 'Масса предмета', number('Масса предмета, г', d.mass ? d.mass * 1000 : null, n => { d.mass = n / 1000; change(); }, 'г', 0).node));
        if (!row.volume_m3) content.push(el('small', {}, 'Для расчёта по материалу нужна замкнутая сетка.'));
      }
      massInputs.replaceChildren(...content);
    }
    const fingerBox = box('fingers', Object.entries(fingers).map(([key, name]) =>
      check(name, g.fingers.includes(key), on => { g.fingers = on ? [...g.fingers, key] : g.fingers.filter(k => k !== key); change(); })));
    const showFingers = () => { fingerBox.hidden = !['hand', 'both'].includes(g.mode); };
    const mode = segments(modes, g.mode, k => { g.mode = k; showFingers(); change(); }, 'Способ хвата');
    const dimension = (key, title) => el('label', {}, title, number(title + ', мм', g[key] * 1000, n => {
      g[key] = n / 1000; if (g[key] > 0) view?.setGrip(g); change();
    }, 'мм', 0).node);
    const pointInputs = [];
    function triple(name, arr, labels, key) {
      return el('fieldset', {}, el('legend', {}, name), labels.map((label, i) => {
        const part = number(name + ' ' + label, arr[i], n => {
          arr[i] = n;
          if (arr.every(Number.isFinite)) view?.setGrip(g);
          change();
        });
        if (key === 'point') pointInputs.push(part.input);
        return el('label', {}, label, part.node);
      }));
    }
    function move(point) {
      point.forEach((v, i) => { g.point[i] = v; pointInputs[i].value = clean(v); });
      change();
    }
    const xyz = ['X', 'Y', 'Z'];
    const extra = el('details', {}, el('summary', {}, 'Точные настройки'),
      triple('Центр хвата, м', g.point, xyz, 'point'),
      triple('Вдоль рукоятки', g.axis, xyz), triple('Поперёк рукоятки', g.flat, xyz),
      fingerBox, triple('Размер в карточке, м', d.dimensions, ['Ширина', 'Глубина', 'Высота']));
    const reset = btn('Сбросить', () => {
      d.grip = structuredClone(row.grip); d.checked = false; editor(d, fromList);
    }, 'secondary small pv-reset');
    const info = box('name', el('h2', {}, row.name), el('small', {}, row.version ? 'Версия ' + row.version : 'Модель из проекта'),
      el('small', { class: row.confirmed ? 'pv-accepted' : 'pv-new' }, row.confirmed ? 'Принято' : 'Предложение'));
    panel.append(info, box('section', box('line', el('h4', {}, 'Хват'), reset), mode, warning,
      box('pair', dimension('width', 'Ширина'), dimension('depth', 'Толщина')),
      row.manual_grip ? check('Проверил точку и размер хвата вручную', d.checked, v => { d.checked = v; change(); }) : null),
      box('section', box('line', el('h4', {}, 'Масса'), massSummary),
        row.volume_m3 ? segments({ manual: 'Вручную', volume: 'По материалу' }, d.byVolume ? 'volume' : 'manual',
          k => { d.byVolume = k === 'volume'; massForm(); change(); }, 'Как задать массу') : null, massInputs),
      extra);
    if (row.previous.grips?.length && !row.confirmed) panel.append(el('small', {}, 'Будет заменён хват · ' + row.previous.grips.join(' · ')));
    for (const warning of row.warnings) panel.append(el('small', {}, warning));
    massForm(); showFingers(); update();
    body.replaceChildren(model, panel);
    foot.replaceChildren(status, btn('Отмена', close), done);
    view = mountGrip(canvas, { url: fileUrl(projectId, row.path), sha: row.sha, bounds: row.bounds, grip: g, onChange: move,
      onReady: () => { d.failed = false; loaded = true; update(); },
      onError: message => { d.failed = true; loaded = false; error.hidden = false; error.textContent = message; done.disabled = true; } });
  }

  function missing() {
    stop();
    dialog.classList.remove('pv-listing');
    dialog.classList.add('pv-missing');
    header(btn('Все предметы проекта', () => list(0)));
    const copy = box('empty', el('h2', {}, first.name), el('p', {}, first.problem ||
      'Выбери модель GLB в Досье или добавь её в карточку. Здесь появятся размеры, расчёт массы и точка хвата на модели.'));
    body.replaceChildren(copy);
    foot.replaceChildren(status, btn('Закрыть', close));
    if (openModel) foot.append(btn('Открыть модели', () => {
      if (dirty && !window.confirm('Перейти к моделям без сохранения правок?')) return;
      dialog.close(); openModel();
    }, 'primary small'));
  }

  async function list(offset) {
    stop();
    if (batch && offset !== batch.offset && selected.size) {
      if (!window.confirm('Выбор действует в пределах страницы. Снять отметки и перейти дальше? Правки останутся в окне.')) return list(batch.offset);
      selected.clear();
    }
    const turn = listTurn;
    dialog.classList.remove('pv-missing');
    dialog.classList.add('pv-listing');
    const back = btn('‹ ' + first.name, () => first.grip ? editor(draft(first)) : missing());
    header(back);
    foot.replaceChildren(status, btn('Закрыть', close));
    if (!catalog) {
      body.textContent = 'Читаю Досье…';
      try {
        const data = await api(projectId, '/conveyor/packages?resources=true');
        if (turn !== listTurn) return;
        if (data.problem) throw new Error(data.problem);
        catalog = data.resources.filter(r => r.kind === 'prop').map(r => {
          const meshes = r.roles.mesh || {};
          const available = !r.missing && !r.temporary ? meshes.approved || meshes.source || [] : [];
          const files = available.filter(f => /\.glb$/i.test(f.path));
          const label = files.length > 1 ? 'Несколько моделей' : files.length ?
            meshes.approved ? 'Принятая модель' : 'Из проекта' : 'Нет связанной GLB';
          return { ...r, files, label };
        }).sort((a, b) => a.name.localeCompare(b.name, 'ru', { numeric: true }));
      } catch (e) { if (turn === listTurn) body.textContent = e.message; return; }
    }
    const search = el('input', { type: 'search', placeholder: 'Предмет или имя файла', 'aria-label': 'Найти предмет', value: query });
    const filter = el('select', { 'aria-label': 'Доступность модели' },
      [['all', 'Все предметы'], ['one', 'Одна модель'], ['many', 'Несколько моделей'], ['none', 'Без GLB']].map(([value, name]) =>
        el('option', { value, selected: value === subset }, name)));
    const controls = box('filter', search, filter);
    const change = () => {
      if (selected.size && !window.confirm('Снять отметки и изменить поиск? Правки останутся в окне.')) {
        search.value = query; filter.value = subset; return;
      }
      selected.clear();
      query = search.value; subset = filter.value;
      drawList(0, controls);
    };
    search.addEventListener('input', change); filter.addEventListener('change', change);
    body.replaceChildren(controls);
    drawList(offset, controls);
  }

  function drawList(offset, controls) {
    listTurn++;
    const words = query.toLowerCase().trim().split(/\s+/);
    const rows = catalog.filter(r => {
      const count = r.files.length;
      const text = [r.name, r.source, ...r.files.map(f => f.file)].join(' ').toLowerCase();
      return (subset === 'all' || (count > 1 ? 'many' : count ? 'one' : 'none') === subset) &&
        words.every(w => text.includes(w));
    });
    batch = { offset, total: rows.length, items: rows.slice(offset, offset + 20) };
    const inspect = async (item, button) => {
      const turn = ++listTurn;
      status.textContent = 'Измеряю модель…'; button.disabled = true;
      try {
        const data = await api(projectId, '/conveyor/cards?physics=true&thing=' + encodeURIComponent(item.thing));
        if (turn !== listTurn) return;
        const row = data.items[0];
        if (!row?.grip) throw new Error(row?.problem || 'Модель недоступна');
        editor(draft(row), true);
      } catch (e) { if (turn === listTurn) status.textContent = e.message; }
      finally { button.disabled = false; }
    };
    const go = item => {
      if (dirty && !window.confirm('Открыть Досье без сохранения правок?')) return;
      dialog.close(); openCard(item.source || item.thing);
    };
    const table = box('table'), pending = [], entries = [];
    const submitAll = btn('Принять выбранные', () => submit(pending.filter(d => selected.has(d.row.thing))), 'primary small');
    const update = () => {
      const count = pending.filter(d => selected.has(d.row.thing)).length;
      submitAll.textContent = 'Принять выбранные' + (count ? ' · ' + count : '');
      submitAll.disabled = !count;
      all.checked = pending.length > 0 && count === pending.length;
      all.indeterminate = count > 0 && count < pending.length;
    };
    const picker = check('Выбрать доступные', false, on => {
      for (const { input, d } of entries) {
        input.checked = on;
        if (on) selected.add(d.row.thing); else selected.delete(d.row.thing);
      }
      update();
    });
    const all = picker.querySelector('input');
    for (const item of batch.items) {
      const d = drafts.get(item.thing), row = d?.row || item, valid = ready(d);
      const input = el('input', { type: 'checkbox', 'aria-label': 'Выбрать ' + row.name, disabled: !valid, checked: !!valid && selected.has(row.thing) });
      if (valid) {
        pending.push(d); entries.push({ d, input });
        input.addEventListener('change', () => { if (input.checked) selected.add(row.thing); else selected.delete(row.thing); update(); });
      }
      const state = d ? (problem(d) || weight(massOf(d)) + ' · ' + modes[d.grip.mode]) : item.label;
      const inspectBtn = btn('Измерить', () => inspect(item, inspectBtn), 'secondary small', { 'aria-label': 'Измерить ' + row.name });
      const caption = d ? [row.version ? 'Версия ' + row.version : 'Из проекта', d.edited ? 'Изменено' : row.confirmed ? 'Принято' : 'Предложение'].join(' · ')
        : item.files.length === 1 ? item.files[0].file : item.files.length > 1 ? item.files.length + ' GLB' : '';
      table.append(box('row', input, box('fact', el('b', {}, row.name), el('small', {}, caption)),
        d ? el('span', {}, sizeOf(d.row)) : null, el('span', { class: item.files.length ? '' : 'pv-absent' }, state),
        d ? btn('Открыть', () => editor(d, true), 'secondary small', { 'aria-label': 'Открыть ' + row.name })
          : item.files.length === 1 ? inspectBtn : null, btn('Досье', () => go(item))));
    }
    all.disabled = !pending.length;
    if (batch.items.length && batch.items.every(r => !r.files.length)) table.classList.add('pv-unavailable');
    const pages = box('pages', offset > 0 ? btn('Назад', () => list(offset - 20)) : null,
      el('span', {}, batch.total ? (offset + 1) + '–' + (offset + batch.items.length) + ' из ' + batch.total : 'Нет предметов'),
      offset + batch.items.length < batch.total ? btn('Далее', () => list(offset + 20)) : null);
    while (controls.nextSibling) controls.nextSibling.remove();
    body.append(box('line', pending.length ? picker : el('b', {}, 'Предметы проекта'), pages), table);
    body.scrollTop = 0;
    foot.replaceChildren(status, btn(pending.length ? 'Отмена' : 'Закрыть', close));
    if (pending.length) foot.append(submitAll);
    update();
  }

  dialog.addEventListener('cancel', e => { e.preventDefault(); close(); });
  dialog.addEventListener('close', () => { stop(); dialog.remove(); });
  document.body.append(dialog);
  dialog.showModal();
  if (first.grip) editor(draft(first)); else missing();
}
