// The graph compiles triggers into the same start/end fields every effects player understands.
const EPSILON = 1e-9;
const edges = { start: 'Начало', end: 'Конец' };

function planCues(effect, prune = false) {
  const links = effect.cues === undefined ? [] : effect.cues;
  if (!Array.isArray(links)) throw new Error('Связи слоёв должны быть списком');
  const layers = new Map(effect.layers.map(layer => [layer.id, layer]));
  const incoming = new Map(), outgoing = new Map(), kept = [];

  for (const link of links) {
    if (!link || typeof link !== 'object' || Object.keys(link).length !== 4 ||
        typeof link.from !== 'string' || typeof link.to !== 'string' ||
        (link.edge !== 'start' && link.edge !== 'end') || !Number.isFinite(link.delay)) {
      throw new Error('Связи нужны два слоя, событие и числовое смещение');
    }
    const { from, to } = link;
    if (!layers.has(from) || !layers.has(to)) {
      if (prune) continue;
      throw new Error('Связь указывает на отсутствующий слой');
    }
    if (incoming.has(to)) throw new Error('Начало слоя может иметь только одну входящую связь');
    incoming.set(to, link);
    if (!outgoing.has(from)) outgoing.set(from, []);
    outgoing.get(from).push(to);
    kept.push(link);
  }

  const queue = [...layers.keys()].filter(id => !incoming.has(id)), times = new Map();
  for (let cursor = 0; cursor < queue.length; cursor++) {
    const id = queue[cursor], layer = layers.get(id), link = incoming.get(id);
    const parent = link && times.get(link.from);
    const target = parent ? parent[link.edge] + link.delay : layer.start;
    const start = parent ? Math.max(0, target) : target;
    const limit = parent ? start + (layer.end - layer.start) : layer.end;
    const end = parent ? Math.min(effect.duration, limit) : limit;
    if (parent && (target < -EPSILON || limit > effect.duration + EPSILON || end <= start)) {
      throw new Error(`Слой «${layer.name || id}» выходит за длительность эффекта`);
    }
    times.set(id, { start, end, depth: parent ? parent.depth + 1 : 0 });
    for (const child of outgoing.get(id) || []) queue.push(child);
  }
  if (times.size !== layers.size) throw new Error('Связи слоёв образуют цикл');
  return { kept, times };
}

export function validateCues(effect) {
  planCues(effect);
}

export function resolveCues(effect) {
  if (effect.cues === undefined || (Array.isArray(effect.cues) && effect.cues.length === 0)) return;
  const { kept, times } = planCues(effect, true);
  if (kept.length !== effect.cues.length) effect.cues = kept;
  for (const layer of effect.layers) {
    const { start, end } = times.get(layer.id);
    // Keep an already compiled interval bit-for-bit on another edit.
    if (Math.abs(layer.start - start) <= EPSILON && Math.abs(layer.end - end) <= EPSILON) continue;
    layer.start = start;
    layer.end = end;
  }
}

const WIDTH = 176, HEIGHT = 64, X = WIDTH + 38, Y = HEIGHT + 15, PAD = 12;
const yAt = { start: 17, end: 47 };
const columnsOf = width => Math.max(1, Math.floor((width - PAD * 2 + X - WIDTH) / X));
const SVG = 'http://www.w3.org/2000/svg';
const svg = (tag, attrs) => {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
};
const lines = (from, to) => {
  const turn = Math.max(16, (to.x - from.x) / 2);
  return `M${from.x} ${from.y} C${from.x + turn} ${from.y} ${to.x - turn} ${to.y} ${to.x} ${to.y}`;
};
const titleOf = layer => layer.name || layer.id;
const secs = value => value.toLocaleString('ru-RU', { maximumFractionDigits: 3 });

function locations(effect, width) {
  const { kept, times } = planCues(effect);
  const related = new Set(kept.flatMap(({ from, to }) => [from, to]));
  const counts = new Map(), columns = columnsOf(width);
  const result = new Map();
  const place = (id, col, row) => result.set(id, { x: PAD + col * X, y: PAD + row * Y });
  for (const layer of effect.layers) {
    if (!related.has(layer.id)) continue;
    const col = times.get(layer.id).depth, row = counts.get(col) || 0;
    place(layer.id, col, row);
    counts.set(col, row + 1);
  }
  const base = Math.max(0, ...counts.values());
  let index = 0;
  for (const layer of effect.layers) {
    if (related.has(layer.id)) continue;
    place(layer.id, index % columns, base + Math.floor(index / columns));
    index++;
  }
  return result;
}

export function cues(app) {
  const { el, setChildren } = globalThis.BBControls;
  let active = false, selected = '', wire = null, drag = null, suppress = false, key = '', painted = null;
  const pos = new Map();

  const button = (text, attrs = {}) => el.action({ ...attrs, class: `k-btn is-small ${attrs.class || ''}` }, text);
  const option = (value, text) => el.option({ value }, text);
  const from = el.dropdown({ 'aria-label': 'Слой-источник' });
  const edge = el.dropdown({ 'aria-label': 'Событие источника' }, Object.entries(edges).map(([id, title]) => option(id, title)));
  const to = el.dropdown({ 'aria-label': 'Слой-получатель' });
  const delay = el.textBox({ type: 'number', step: 'any', value: 0, 'aria-label': 'Смещение, с' });
  const links = el.dropdown({ 'aria-label': 'Выбрать связь' });
  const commit = el('button', { type: 'submit', class: 'k-btn is-small' }, 'Связать');
  const remove = button('Удалить связь', { on: () => save(list => list.filter(link => link.to !== selected), '') });
  const notice = el.note({ class: 'ef-cue-notice', role: 'status', hidden: true });
  const drawing = svg('svg', { class: 'ef-cue-wires', 'aria-hidden': 'true' });
  const preview = svg('path', { class: 'ef-cue-preview', visibility: 'hidden' });
  const surface = el('div', { class: 'ef-cue-surface' }, drawing);
  const board = el('div', { class: 'ef-cue-board', 'aria-label': 'Узлы слоёв' }, surface);
  const empty = el.note({ class: 'ef-cue-empty', hidden: true }, 'Добавь хотя бы два слоя, чтобы связать их.');
  const form = el('form', { class: 'ef-cue-form', 'aria-label': 'Настроить связь слоёв' },
    el('div', { class: 'ef-cue-row' }, links, remove),
    el('div', { class: 'ef-cue-row' },
      from, edge, to, el('label', { class: 'k-label' }, 'Смещение, с', delay), commit));
  const node = el('section', { class: 'k-panel ef-cues', 'aria-label': 'Связи слоёв', hidden: true }, form, notice, board, empty);

  function status(text) {
    notice.textContent = text;
    notice.hidden = !text;
  }

  function select(id) {
    selected = id;
    wire = null;
    const link = (app.now().effect.cues || []).find(item => item.to === id);
    links.value = id;
    from.value = link?.from || '';
    edge.value = link?.edge || 'start';
    to.value = link?.to || '';
    delay.value = link?.delay ?? 0;
    status('');
    selection();
  }

  function selection() {
    const locked = app.locked();
    remove.disabled = locked || !selected;
    commit.textContent = selected ? 'Сохранить связь' : 'Связать';
    commit.disabled = locked || !from.value || !to.value || from.value === to.value;
    for (const control of [from, edge, to, delay]) control.disabled = locked || app.now().effect.layers.length < 2;
    for (const path of drawing.querySelectorAll('.ef-cue-line')) path.classList.toggle('is-chosen', path.dataset.to === selected);
    for (const socket of surface.querySelectorAll('.ef-cue-out')) socket.setAttribute('aria-pressed',
      String(wire?.from === socket.dataset.layer && wire.edge === socket.dataset.edge));
  }

  function save(change, next) {
    if (app.locked()) return;
    const effect = app.now().effect, list = change(effect.cues || []);
    try {
      validateCues({ ...effect, cues: list });
    } catch (error) {
      status(error.message);
      return;
    }
    if (app.edit(effect => { effect.cues = list; })) {
      selected = next;
      key = '';
      paint();
      select(next);
      if (next === '') links.focus();
    }
  }

  function link(source, target, delayTime, replaced = '') {
    const next = { ...source, to: target, delay: delayTime };
    save(list => [...list.filter(item => item.to !== replaced), next], target);
  }

  links.addEventListener('change', () => select(links.value));
  for (const input of [from, to]) input.addEventListener('change', () => { wire = null; status(''); selection(); });
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (!commit.disabled && Number.isFinite(delay.valueAsNumber)) {
      link({ from: from.value, edge: edge.value }, to.value, delay.valueAsNumber, selected);
    }
  });

  function arm(id, event) {
    const target = selected ? '' : to.value;
    select('');
    wire = { from: id, edge: event };
    if (target !== id) to.value = target;
    from.value = id;
    edge.value = event;
    selection();
    status('Выбери вход другого слоя');
  }

  function receive(id) {
    if (wire && !app.locked()) {
      if (wire.from === id) { status('Выбери вход другого слоя'); return; }
      link(wire, id, Number.isFinite(delay.valueAsNumber) ? delay.valueAsNumber : 0);
    } else {
      select((app.now().effect.cues || []).some(item => item.to === id) ? id : '');
      if (!selected) {
        to.value = id;
        selection();
        if (!app.locked()) status('Выбери выход слоя-источника');
      }
    }
  }

  function drawPointer(event) {
    if (!drag || drag.pointer !== event.pointerId) return;
    if (!drag.moved && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 5) return;
    drag.moved = true;
    const box = surface.getBoundingClientRect(), start = pos.get(drag.from);
    preview.setAttribute('d', lines({ x: start.x + WIDTH, y: start.y + yAt[drag.edge] },
      { x: event.clientX - box.left, y: event.clientY - box.top }));
    preview.setAttribute('visibility', 'visible');
  }

  function stopPointer(event, dropped = false) {
    if (!drag || drag.pointer !== event.pointerId) return;
    const source = drag;
    drag = null;
    preview.setAttribute('visibility', 'hidden');
    if (!source.moved) return;
    suppress = true;
    setTimeout(() => { suppress = false; }, 0);
    const input = dropped && document.elementFromPoint(event.clientX, event.clientY)?.closest('.ef-cue-input');
    if (input && surface.contains(input)) link({ from: source.from, edge: source.edge }, input.dataset.layer, 0);
  }

  surface.addEventListener('pointermove', drawPointer);
  surface.addEventListener('pointerup', event => stopPointer(event, true));
  surface.addEventListener('pointercancel', stopPointer);
  surface.addEventListener('lostpointercapture', stopPointer);
  node.addEventListener('keydown', event => {
    if (event.key === 'Delete' || event.key === 'Backspace') event.stopPropagation();
    if (event.key === 'Escape' && wire) {
      select('');
      event.stopPropagation();
    }
  });

  function card(layer, at, bound, locked) {
    const title = titleOf(layer);
    const input = button('→', { class: 'ef-cue-input', 'data-layer': layer.id,
      'aria-label': `Вход: ${title}`, title: `Начало слоя «${title}»`, on: () => receive(layer.id) });
    input.classList.toggle('is-bound', bound);
    const outputs = Object.entries(edges).map(([event, label]) => {
      const out = button(event === 'start' ? 'Нач.' : 'Кон.', { class: 'ef-cue-out', 'data-layer': layer.id, 'data-edge': event,
        disabled: locked, 'aria-label': `${label}: ${title}`, title: `${label} слоя «${title}»`,
        on: () => { if (!suppress) arm(layer.id, event); } });
      out.addEventListener('pointerdown', e => {
        if (e.button !== 0 || !e.isPrimary || out.disabled) return;
        out.setPointerCapture(e.pointerId);
        drag = { from: layer.id, edge: event, pointer: e.pointerId, x: e.clientX, y: e.clientY, moved: false };
      });
      return out;
    });
    const main = el.action({ class: 'ef-cue-name', title, on: () => app.choose(layer.id) },
      el('strong', {}, title), el('small', {}, `${secs(layer.start)}–${secs(layer.end)} с`));
    const box = el('article', { class: 'ef-cue-node' }, input, main, outputs);
    Object.assign(box.style, { left: `${at.x}px`, top: `${at.y}px` });
    return box;
  }

  function render(effect, width) {
    const locked = app.locked(), list = effect.cues || [], layers = new Map(effect.layers.map(layer => [layer.id, layer]));
    const targets = new Set(list.map(item => item.to));
    const places = locations(effect, width);
    pos.clear();
    for (const [id, at] of places) pos.set(id, at);
    const cards = [...pos].map(([id, at]) => card(layers.get(id), at, targets.has(id), locked));
    const paths = list.map(item => {
      const a = pos.get(item.from), b = pos.get(item.to);
      const d = lines({ x: a.x + WIDTH, y: a.y + yAt[item.edge] }, { x: b.x, y: b.y + HEIGHT / 2 });
      const line = svg('path', { d, class: 'ef-cue-line', 'data-to': item.to });
      const hit = svg('path', { d, class: 'ef-cue-hit' });
      hit.addEventListener('click', () => select(item.to));
      return [line, hit];
    });
    const total = [...pos.values()].reduce(
      (size, at) => ({ width: Math.max(size.width, at.x + WIDTH + PAD), height: Math.max(size.height, at.y + HEIGHT + PAD) }),
      { width: 0, height: 0 });
    drawing.setAttribute('width', total.width);
    drawing.setAttribute('height', total.height);
    surface.style.minWidth = `${total.width}px`;
    surface.style.minHeight = `${total.height}px`;
    setChildren(drawing, paths, preview);
    setChildren(surface, drawing, cards);

    const earlier = { from: from.value, to: to.value };
    for (const [control, id, hint] of [[from, earlier.from, 'Из слоя'], [to, earlier.to, 'В слой']]) {
      setChildren(control, option('', hint), effect.layers.map(layer => option(layer.id, titleOf(layer))));
      control.value = layers.has(id) ? id : '';
    }
    setChildren(links, option('', 'Новая связь'), list.map(item =>
      option(item.to, `${titleOf(layers.get(item.from))} · ${edges[item.edge].toLowerCase()} → ${titleOf(layers.get(item.to))}`)));
    if (!targets.has(selected)) selected = '';
    links.value = selected;
    if (wire && !layers.has(wire.from)) wire = null;
    form.hidden = layers.size < 2;
    empty.hidden = layers.size >= 2;
    board.hidden = layers.size === 0;
    selection();
  }

  function paint() {
    if (!active) return;
    const effect = app.now().effect, width = board.clientWidth;
    const next = JSON.stringify([columnsOf(width), app.locked(), effect.layers.map(layer => [layer.id, layer.name, layer.start, layer.end]), effect.cues]);
    if (next !== key) {
      key = next;
      render(effect, width);
    }
    if (painted !== effect) {
      painted = effect;
      select((effect.cues || []).some(item => item.to === selected) ? selected : '');
    }
  }

  function toggle(force = !active) {
    active = Boolean(force);
    node.hidden = !active;
    if (!active) {
      wire = drag = null;
      preview.setAttribute('visibility', 'hidden');
      status('');
    }
    paint();
    if (active) selection();
    return active;
  }

  new ResizeObserver(paint).observe(board);
  return { node, paint, toggle, get active() { return active; } };
}
