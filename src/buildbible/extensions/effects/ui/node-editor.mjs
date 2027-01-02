// The board of nodes of a layer of particles: cards, wires between them and the list of what can be added. The graph itself is flow.mjs.
import { button, choicesOf, el, icon, remembered, relabel, setChildren } from '/static/kit/kit.mjs';
import { compileFlow, edgesOf, emptyFlow, signal, spec, validateBirths, validateFlow } from './flow.mjs';
import { clamp, N, uid } from './effect.mjs';
import { groupOf } from './kits.mjs';
import * as R from './rules.mjs';
import { startsWindow } from './starts-window.mjs';
import { arrange, choiceOf, courseLine, courseOf, found, insert, labelOf, names, NODES, onStep, partOf, pathOf, READ, remove, stepOf, upTo, zonesOf } from './node-kit.mjs';
import { TYPE } from './node-list.mjs';

const SVG = 'http://www.w3.org/2000/svg', SOURCE = ['particleCount', 'particleLife', 'emissionDuration', 'particleSpeed', 'particleSpread', 'emitterRadius', 'particleSize', 'sizeEnd', 'gravity', 'drag', 'seed'];
const LESS = new Set(['particleSpread', 'emitterRadius', 'gravity', 'drag', 'seed']);   // of the source: folded while they do nothing
const WHOLE = new Set(['particleCount', 'seed', 'particleSpread', 'count', 'rate', 'forks']), isCloud = l => ['mesh3d', 'burst3d'].includes(l?.renderMode);
const svg = (name, attrs = {}) => { const n = document.createElementNS(SVG, name); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); return n; };
const chooser = (label, list, value, change) => { const s = el.dropdown({ 'aria-label': label, title: label, on: { change: () => change(s.value) } }, choicesOf(list)); s.value = value; return s; };
const ZOOM = [0.35, 2], KEPT = 60;

export function nodeEditor(app) {
  const memory = remembered(`bb-effect-nodes:${app.project.scope}`), places = memory.value.places ||= {};   // where the person has put the cards: layer → node → [x, y]
  const wires = svg('svg', { class: 'ef-wires', 'aria-hidden': 'true' }), paper = el('div', { class: 'ef-flow-paper' }), board = el('div', { class: 'ef-flow-board', tabindex: 0, role: 'group', 'aria-label': 'Поле нод' }, paper);
  const note = el('span', { class: 'ef-flow-note', role: 'status' }), bar = el('div', { class: 'ef-flow-bar' }), node = el('section', { class: 'k-panel ef-flow', hidden: true, 'aria-label': 'Ноды частиц' }, bar, board);
  let current = '', chosen = '', stamp = '', reveal = '', hand = null, waiting = null, zoom = clamp(memory.value.zoom || 1, ...ZOOM), list = null, fitted = '', byHand = false;   // byHand — the person has chosen the scale; else the board shows all of it at any size
  const pictures = new Map(), zones = el('div', { class: 'ef-zones', 'aria-hidden': 'true' }); let all_ = false, pictured = '';   // pictures: node → its canvas, kept while the cards are made anew
  let ports = new Map(), links = [], cards = new Map(), barStamp = '';

  const effect = () => app.now().effect, layer = () => effect().layers.find(l => l.id === current && isCloud(l)), flowOf = () => layer()?.flow || emptyFlow();
  const tell = words => { note.textContent = words; };

  function focus(id) {
    const clouds = effect().layers.filter(isCloud), l = clouds.find(one => one.id === id) || clouds.findLast(one => id && groupOf(one) === id) || clouds.find(one => one.flow) || clouds[0];
    current = l?.id || ''; chosen = ''; all_ = false; stamp = ''; waiting = null; tell('');
    if (l) app.choose(l.id);
    app.show();
  }
  /** Changes the graph of the layer whole: what comes out wrong leaves it as it was, with the reason said. */
  function change(how, next = chosen, live = false) {
    if (app.locked() || !layer()) return false;
    try {
      const flow = structuredClone(layer().flow || emptyFlow());
      how(flow); validateFlow(flow, layer().renderMode);
      validateBirths({ layers: effect().layers.map(l => (l.id === current ? { ...l, flow } : l)) });
      if (!app.edit(() => { if (flow.nodes.length) layer().flow = flow; else delete layer().flow; }, { live })) return false;
      if (!live) { chosen = next; stamp = ''; waiting = null; }
      tell('');
      return true;
    } catch (e) { tell(e.message.replace(/^Ноды частиц\. /, '')); stamp = ''; app.show(); return false; }
  }
  const connect = (id, port, from) => change(f => { if (id === 'sink') f.output = from; else f.nodes.find(n => n.id === id)[port] = from; }, id);

  // ---- what can be added ----
  /** Puts a node into the graph: after the chosen one, or the way ``put`` says; at a place of the board when there is one. */
  function add(type, { x = null, y = null, put = null } = {}) {
    const id = uid(); reveal = id;
    if (x !== null) { for (const [one, c] of cards) keepPlace(one, c.offsetLeft, c.offsetTop); keepPlace(id, x, y); }   // the rest stays where it was
    if (!change(f => (put ? put(f, type, id) : insert(f, type, id, chosen)), id)) { reveal = ''; return; }
  }
  /** Why no node can be added now, or ''. */
  const takes = () => (app.locked() ? 'Рецепт только для просмотра.' : !layer() ? 'Сначала добавь слой частиц: вкладка «Элементы» или кнопка над полем.' : flowOf().nodes.length >= spec.limit ? `В слое уже ${spec.limit} ноды, больше нельзя.` : '');
  function palette({ x = null, y = null, stream = null, put = null, words = '' } = {}) {
    list?.remove();
    if (app.locked() || !layer()) return;
    const search = el.search({ class: 'k-input', placeholder: 'Найти ноду', 'aria-label': 'Найти ноду', value: words, on: { input: () => draw() } }), body = el('div', { class: 'ef-add-body' });
    const pick = type => { close(); add(type, { x, y, put }); board.focus({ preventScroll: true }); };
    const item = type => el.action({ class: `ef-add-one is-${partOf(type)}`, 'data-type': type, on: () => pick(type) }, el('b', {}, names[type]), el('small', {}, NODES[type][2]));
    function draw() {
      const parts = found(search.value, stream);
      setChildren(body, parts.length ? parts.map(p => el('section', { class: `is-${p.part}` }, el('h3', {}, p.title), p.types.map(item))) : el('p', { class: 'k-note' }, 'Такой ноды нет.'));
    }
    const close = () => { list?.remove(); list = null; document.removeEventListener('pointerdown', away, true); }, away = ev => { if (!list?.contains(ev.target)) close(); };
    list = el('div', { class: 'ef-add', role: 'dialog', 'aria-label': 'Добавить ноду', on: { keydown: ev => {
      const all = [...body.querySelectorAll('button')], at = all.indexOf(document.activeElement);
      if (ev.key === 'Escape') { close(); board.focus({ preventScroll: true }); } else if (ev.key === 'Enter' && at < 0) { all[0]?.click(); } else if (ev.key === 'ArrowDown') all[(at + 1) % all.length]?.focus(); else if (ev.key === 'ArrowUp') (at > 0 ? all[at - 1] : search).focus(); else { ev.stopPropagation(); return; }
      ev.preventDefault(); ev.stopPropagation();
    } } }, search, body);
    draw(); node.append(list);
    if (x !== null) {   // where the wire was let go, as far as the board has room
      const b = node.getBoundingClientRect(), p = paper.getBoundingClientRect();
      list.style.left = `${clamp(p.left - b.left + x * zoom, 6, Math.max(6, b.width - list.offsetWidth - 6))}px`; list.style.top = `${clamp(p.top - b.top + y * zoom, 6, Math.max(6, b.height - list.offsetHeight - 6))}px`;
    }
    search.focus({ preventScroll: true });
    document.addEventListener('pointerdown', away, true);
  }

  // ---- the head of the board ----
  const plus = button('Нода', { class: 'is-small is-yes', title: 'Добавить ноду. Ещё можно дважды нажать на поле или бросить провод в пустое место', on: () => (list ? list.remove() : palette()) }, 'plus');
  const begin = (look, title) => button('Слой частиц', { class: look, title, on: () => startsWindow(app, focus) }, 'plus'), more = begin('is-small ef-flow-more', 'Добавить ещё один слой: заготовку или пустой');
  const tidy = button('Разложить', { class: 'is-small', title: 'Поставить ноды по порядку', on: () => { delete places[current]; memory.keep(memory.value); stamp = ''; fitted = ''; paint(); } });
  const sized = (to, at) => { byHand = true; scaleTo(to, at); };
  const size = button('100%', { class: 'is-small ef-zoom', title: 'Вернуть обычный размер', on: () => sized(1) });
  const scales = el('div', { class: 'ef-zooms', role: 'group', 'aria-label': 'Масштаб' }, button('', { class: 'is-small is-sign', 'aria-label': 'Мельче', title: 'Мельче (Ctrl и колесо)', on: () => sized(zoom / 1.2) }, 'minus'), size,
    button('', { class: 'is-small is-sign', 'aria-label': 'Крупнее', title: 'Крупнее (Ctrl и колесо)', on: () => sized(zoom * 1.2) }, 'plus'), button('', { class: 'is-small is-sign', 'aria-label': 'Показать все ноды', title: 'Показать все ноды', on: () => fit(true) }, 'fit'));

  function scaleTo(next, at = null) {
    const b = board.getBoundingClientRect(), x = at ? at.clientX - b.left : b.width / 2, y = at ? at.clientY - b.top : b.height / 2, px = (board.scrollLeft + x) / zoom, py = (board.scrollTop + y) / zoom;
    zoom = clamp(next, ...ZOOM); paper.style.zoom = zoom; board.style.setProperty('--ef-zoom', zoom); relabel(size, `${Math.round(zoom * 100)}%`);
    board.scrollLeft = px * zoom - x; board.scrollTop = py * zoom - y;
    memory.value.zoom = zoom; memory.keep(memory.value); wire();
  }
  /** All the nodes on the board, but not smaller than they can be read; ``whole`` — all of them at any size. */
  function fit(whole = false) {
    byHand = false; const [w, h] = extent(), size = clamp(Math.max(whole ? 0 : READ, Math.min(1, board.clientWidth / w, board.clientHeight / h)), ...ZOOM);
    if (!whole && Math.abs(size - zoom) < 0.005) return;
    scaleTo(size); board.scrollLeft = board.scrollTop = 0;
  }

  // ---- wires ----
  const point = dot => { const b = paper.getBoundingClientRect(), r = dot.getBoundingClientRect(); return { x: (r.left - b.left + r.width / 2) / zoom, y: (r.top - b.top + r.height / 2) / zoom }; };
  const under = ev => { const b = paper.getBoundingClientRect(); return { x: (ev.clientX - b.left) / zoom, y: (ev.clientY - b.top) / zoom }; };
  function line(a, b, look = '') { const path = svg('path', { d: look !== 'is-signal' && b.x < a.x - 40 && b.y > a.y + 90 ? under_(a, b) : across(a, b), class: look }); wires.append(path); return path; }
  const across = (a, b) => { const d = Math.max(28, Math.abs(b.x - a.x) * 0.45); return `M${a.x} ${a.y} C${a.x + d} ${a.y} ${b.x - d} ${b.y} ${b.x} ${b.y}`; };
  /** On to the next row: between the rows, not over the cards. */
  const under_ = (a, b) => { const r = 10, x = a.x + 17, left = b.x - 16, y = b.y - 54; return `M${a.x} ${a.y} H${x - r} Q${x} ${a.y} ${x} ${a.y + r} V${y - r} Q${x} ${y} ${x - r} ${y} H${left + r} Q${left} ${y} ${left} ${y + r} V${b.y - r} Q${left} ${b.y} ${left + r} ${b.y} H${b.x}`; };
  function wire() {
    wires.replaceChildren();
    for (const [from, id, port] of links) { const a = ports.get(from), b = ports.get(`${id}:${port}`); if (a && b) line(point(a), point(b), port === 'drive' ? 'is-signal' : chosen && (from === chosen || id === chosen) ? 'is-chosen' : ''); }
  }
  function socket(name, id, port, sign) {
    const out = !port, words = `${out ? 'Выход' : 'Вход'} · ${sign ? 'управление' : 'частицы'} · ${name}`;
    const dot = el.action({ class: `ef-port ${out ? 'is-out' : 'is-in'}${sign ? ' is-signal' : ''}`, 'aria-label': words, title: out ? 'Потяни к входу другой ноды или в пустое место' : words, 'data-target': id, 'data-slot': port || '', on: {
      click: () => {   // by the keyboard: first the way out, then the way in
        if (out) { if (hand?.moved) return; waiting = { id, sign }; tell('Теперь нажми на вход того же цвета.'); } else if (waiting && waiting.sign === sign) { const { id: from } = waiting; waiting = null; connect(id, port, from); }
      },
      ...(out ? { pointerdown: ev => { if (ev.button || hand || app.locked()) return; ev.stopPropagation(); hand = { kind: 'wire', id, sign, dot, pointer: ev.pointerId, from: point(dot), moved: false }; paper.setPointerCapture(ev.pointerId); } } : {}),
    } });
    ports.set(out ? id : `${id}:${port}`, dot);
    return dot;
  }

  // ---- values ----
  /** A number that is pulled aside by the hand or written by the keys; the line under it shows where it stands between its ends. */
  function dial(card, name, type, key, value, range, soft, put) {
    const whole = WHOLE.has(key), bend = type ? null : R.bendOf(key), input = el.textBox({ class: 'k-input', type: 'number', step: 'any', min: range[0], max: range[1], value, 'aria-label': `${name} · ${labelOf(type, key)}` }), row = el('label', { class: 'ef-dial', title: 'Потяни вбок или впиши число' }, el('span', {}, labelOf(type, key)), input);
    let was = value;
    const show = v => row.style.setProperty('--at', `${clamp(bend ? bend.to(v) / 1000 : (v - soft[0]) / Math.max(1e-6, soft[1] - soft[0]), 0, 1) * 100}%`);
    const write = (v, live) => { if (!Number.isFinite(v) || v < range[0] || v > range[1]) { input.value = was; show(was); tell(`«${labelOf(type, key)}» — от ${range[0]} до ${range[1]}`); return; } if (put(v, live) === false) { input.value = was; return; } input.value = v; show(v); if (!live) was = v; };
    show(value);
    input.addEventListener('change', () => write(whole ? Math.round(Number(input.value)) : Number(input.value), false));
    input.addEventListener('keydown', ev => { const by = { ArrowUp: 1, ArrowDown: -1 }[ev.key]; if (!by) return; ev.preventDefault(); write(onStep(Number(input.value) + by * stepOf(soft, whole) * (ev.shiftKey ? 10 : 1), range, whole), false); });
    row.addEventListener('pointerdown', ev => { if (ev.button || hand || app.locked() || document.activeElement === input) return; ev.preventDefault(); ev.stopPropagation(); pickCard(card.dataset.id); hand = { kind: 'dial', pointer: ev.pointerId, x: ev.clientX, at: Number(input.value), moved: false,
      to(now) { const part = (now.clientX - hand.x) / (row.offsetWidth * zoom) * (now.shiftKey ? 0.1 : 1), by = part * (soft[1] - soft[0]); write(bend ? bend.from(clamp(bend.to(hand.at) + part * 1000, 0, 1000)) : onStep(hand.at + by, [Math.min(range[0], soft[0]), range[1]].map((v, i) => (i ? Math.min(v, Math.max(soft[1], was)) : v)), whole), true); },
      end(lost) { if (!hand.moved) { input.focus(); input.select(); } else if (lost) app.revert(); else { was = Number(input.value); app.commit(); stamp = ''; } } }; row.setPointerCapture(ev.pointerId); });
    for (const [name_, act] of [['pointermove', ev => follow(ev)], ['pointerup', ev => letGo(ev)], ['pointercancel', ev => letGo(ev, true)]]) row.addEventListener(name_, act);
    card.append(row);
  }
  function colour(card, name, type, key, value, put) {
    const input = el('input', { type: 'color', value, 'aria-label': `${name} · ${labelOf(type, key)}`, on: { input: () => put(input.value, true), change: () => { app.commit(); stamp = ''; app.show(); } } });
    card.append(el('label', { class: 'ef-dial is-colour' }, el('span', {}, labelOf(type, key)), input));
  }
  const pair = (words, control) => el('label', { class: 'ef-dial is-choice', title: words }, el('span', {}, words), control);

  // ---- cards ----
  function keepPlace(id, x, y) {
    const mine = places[current] ||= {}; mine[id] = [Math.round(x), Math.round(y)];
    const all = Object.keys(places); for (const old of all.slice(0, Math.max(0, all.length - KEPT))) if (old !== current) delete places[old];
    memory.keep(memory.value);
  }
  function pickCard(id) { if (chosen === id) return; chosen = id; for (const [one, card] of cards) card.classList.toggle('is-picked', one === id); wire(); }
  function cardOf(id, title, part, about = '') {
    const head = el('div', { class: 'ef-flow-head' }, el('strong', { title: about }, title)), card = el('article', { class: `ef-flow-card is-${part}${id === chosen ? ' is-picked' : ''}`, 'data-id': id, 'data-name': title, 'aria-label': title }, head);
    card.addEventListener('pointerdown', () => pickCard(id));
    head.addEventListener('pointerdown', ev => { if (ev.button || ev.target.closest('button') || hand) return; ev.preventDefault(); board.focus({ preventScroll: true }); pickCard(id); const at = under(ev); hand = { kind: 'card', id, card, pointer: ev.pointerId, dx: at.x - card.offsetLeft, dy: at.y - card.offsetTop, moved: false }; paper.setPointerCapture(ev.pointerId); });
    cards.set(id, card); paper.append(card);
    return card;
  }
  /** What the particles are by this place of the graph: of each card its own picture, the last one is the whole layer. */
  function pictureOf(id) {
    let canvas = pictures.get(id);
    if (!canvas) { canvas = el('canvas', { class: 'ef-flow-seen', 'aria-hidden': 'true' }); pictures.set(id, canvas); app.previews.add(canvas); }
    return canvas;
  }
  function seen() {
    const l = layer(), flow = flowOf(), now = JSON.stringify([l, effect().duration]);
    if (!l || now === pictured) return;
    pictured = now; let edited = false;
    for (const [id, canvas] of pictures) {
      if (!cards.has(id)) { app.previews.remove(canvas); pictures.delete(id); continue; }
      const { flow: whole, ...bare } = structuredClone(l), part = id === 'source' ? bare : { ...bare, flow: upTo(whole || emptyFlow(), id === 'sink' ? flow.output : id) };
      if (part.flow && !part.flow.nodes.length) delete part.flow;
      if (app.previews.set(canvas, [{ ...part, visible: true }], effect(), app.now().home)) edited = true;
    }
    app.previews.schedule(edited);
  }
  /** A small drawing of what the node does to the colour or how its signal goes. */
  function picture(n, flow) {
    if (['ramp', 'color', 'heat'].includes(n.type)) return el('i', { class: 'ef-strip-of', style: `--ramp: linear-gradient(90deg, ${Object.values(n.params).join(', ')})` });
    if (!signal(n.type)) return null;
    return courseLine(courseOf(flow, n.id), 'ef-course');
  }

  function paint() {
    if (node.hidden) return;
    if (hand) { if (hand.kind === 'dial') seen(); return; }
    const all = effect().layers.filter(isCloud);
    const group = app.group(), mine = isCloud(app.layer()) ? app.chosen : group && !group.layers.some(l => l.id === current) ? group.layers.find(isCloud)?.id : '';   // of a group the nearest is shown
    if (!layer() || (mine && mine !== current)) { const id = mine || all[0]?.id || ''; if (current !== id) { current = id; chosen = ''; stamp = ''; } }
    const l = layer(), flow = flowOf(), locked = app.locked(), key = JSON.stringify([all.map(m => [m.id, m.name]), current, l, locked]), head = JSON.stringify([all.map(m => [m.id, m.name]), current]);
    if (stamp === key) return;
    const had = document.activeElement?.closest('.ef-flow-paper') ? document.activeElement.getAttribute('aria-label') : '';
    stamp = key; ports = new Map(); links = []; cards = new Map();
    if (barStamp !== head) { barStamp = head; bar.replaceChildren(...(all.length ? [chooser('Слой частиц', all.map(m => [m.id, m.name]), current, focus)] : []), plus, more, el('span', { class: 'ef-flow-gap' }), note, tidy, scales); }
    plus.disabled = Boolean(takes()); tidy.disabled = !l; more.disabled = locked;
    paper.replaceChildren(zones, wires); wires.replaceChildren(); zones.replaceChildren();
    if (!l) { paper.style.zoom = 1; paper.style.width = paper.style.height = ''; paper.append(el('div', { class: 'ef-flow-none' }, icon('spark', 30), el('p', {}, 'В эффекте пока нет частиц.'), begin('is-yes', 'Выбрать, с чего начать: заготовка или пустой слой'))); return; }
    const plan = compileFlow(flow), label = n => { const same = flow.nodes.filter(m => m.type === n.type); return same.length > 1 ? `${names[n.type]} ${same.indexOf(n) + 1}` : names[n.type]; };
    const streams = [['source', 'Выпуск'], ...flow.nodes.filter(n => !signal(n.type)).map(n => [n.id, label(n)])], signals = [['one', 'всегда'], ['life', 'по возрасту'], ['random', 'у каждой своя'], ...flow.nodes.filter(n => signal(n.type)).map(n => [n.id, label(n)])];
    const source = cardOf('source', 'Выпуск', 'source', 'Сколько частиц, как долго живут и как вылетают'), set = (k, v, live) => app.edit(() => { layer()[k] = v; }, { live });
    source.firstChild.append(socket('Выпуск', 'source', '', false));
    source.append(pictureOf('source'));
    const less = all_ ? [] : SOURCE.filter(k => LESS.has(k) && (!l[k] || k === 'seed'));
    for (const k of SOURCE.filter(one => !less.includes(one))) { const r = N[k]; dial(source, 'Выпуск', '', k, l[k], [r[4], r[5]], [r[0], r[1]], (v, live) => set(k, v, live)); }
    if (less.length) source.append(el.action({ class: 'ef-flow-less', title: less.map(k => labelOf('', k)).join(', '), on: () => { all_ = true; stamp = ''; paint(); } }, `Ещё ${less.length}: ${labelOf('', less[0]).toLowerCase()}…`));
    for (const n of flow.nodes) {
      const name = label(n), sign = signal(n.type), card = cardOf(n.id, name, partOf(n.type), NODES[n.type][2]), put = (k, v, live) => change(f => { f.nodes.find(m => m.id === n.id).params[k] = v; }, n.id, live);
      const on = el.action({ class: 'ef-on', 'aria-pressed': String(n.enabled), 'aria-label': `${n.enabled ? 'Выключить' : 'Включить'}: ${name}`, title: n.enabled ? 'Выключить' : 'Включить', on: () => change(f => { const m = f.nodes.find(one => one.id === n.id); m.enabled = !m.enabled; }, n.id) });
      const off = el.action({ class: 'ef-off-node', 'aria-label': `Удалить: ${name}`, title: 'Удалить (Delete)', on: () => change(f => remove(f, n.id), '') }, icon('close', 13));
      card.firstChild.prepend(on); card.firstChild.append(off, socket(name, n.id, '', sign));
      if (!sign) { links.push([n.from, n.id, 'from']); card.firstChild.append(socket(name, n.id, 'from', false)); }
      if (!sign) card.append(pictureOf(n.id));
      const pic = picture(n, flow); if (pic) card.append(pic);
      for (const [k, range] of Object.entries(spec.params[n.type])) {
        const v = n.params[k];
        if (Array.isArray(range)) dial(card, name, n.type, k, v, edgesOf(range), range, (to, live) => { const ok = put(k, to, live); if (ok && live && pic) { const fresh = picture(layer().flow.nodes.find(m => m.id === n.id), layer().flow); if (fresh) card.querySelector('.ef-course')?.replaceWith(fresh); } return ok; });
        else if (range.of) card.append(pair(labelOf(n.type, k), chooser(`${name} · ${labelOf(n.type, k)}`, range.of.map(one => [one, choiceOf(one, n.type)]), v, to => put(k, to))));
        else if (range.layer) card.append(pair(labelOf(n.type, k), chooser(`${name} · ${labelOf(n.type, k)}`, [['', 'Выбери слой'], ...all.filter(m => m.id !== current).map(m => [m.id, m.name])], v, to => put(k, to))));
        else colour(card, name, n.type, k, v, (to, live) => { const ok = put(k, to, live); if (ok) { const now = layer().flow.nodes.find(m => m.id === n.id); card.querySelector('.ef-strip-of')?.style.setProperty('--ramp', `linear-gradient(90deg, ${Object.values(now.params).join(', ')})`); } return ok; });
      }
      if (partOf(n.type) !== 'birth' && !['ink', 'tail', 'web', 'floor', 'block', 'flat', 'face', 'touch'].includes(n.type)) {
        links.push([n.drive, n.id, 'drive']);
        const row = pair(sign ? 'Идёт' : 'Действует', chooser(`Управление · ${name}`, signals.filter(([id]) => id !== n.id), n.drive, to => connect(n.id, 'drive', to)));
        row.classList.add('is-drive'); row.prepend(socket(name, n.id, 'drive', true)); card.append(row);
      }
      if (!plan.used.has(n.id)) { card.classList.add('is-idle'); card.append(el('small', {}, sign ? 'Ничем не управляет' : 'Не подключена')); } else if (!n.enabled) card.classList.add('is-off');
      if (n.type === 'born' && !n.params.layer) card.append(el('small', {}, all.length > 1 ? 'Выбери, из частиц какого слоя' : 'Нужен ещё один слой частиц'));
    }
    const sink = cardOf('sink', 'На экран', 'source', 'Отсюда частицы попадают в просмотр');
    links.push([flow.output, 'sink', 'output']); sink.firstChild.append(socket('На экран', 'sink', 'output', false)); sink.append(pictureOf('sink'));
    const shape = l.renderMode === 'mesh3d' ? 'meshShape' : 'burstShape', said = l.asset && app.picture(l.asset);
    if (l.asset) sink.append(el('div', { class: 'ef-flow-pic' }, said ? el('img', { src: app.url(said, 216), alt: '' }) : null, el('small', { title: l.asset }, said?.name || l.asset.split('/').pop())));
    else sink.append(pair(l.renderMode === 'mesh3d' ? 'Форма' : 'Рисунок', chooser(`На экран · ${R.CHOICES[shape][0]}`, R.CHOICES[shape][1], l[shape], v => set(shape, v))));
    sink.append(pair('Наложение', chooser('На экран · Наложение', R.CHOICES.blend[1], l.blend, v => set('blend', v))));
    const ink = el('input', { type: 'color', value: l.tint, 'aria-label': 'На экран · Цвет', on: { input: () => set('tint', ink.value, true), change: () => { app.commit(); stamp = ''; app.show(); } } });
    sink.append(el('label', { class: 'ef-dial is-colour' }, el('span', {}, 'Цвет'), ink));
    for (const one of paper.querySelectorAll('select,input,button')) one.disabled = locked;
    settle(flow); pictured = ''; seen();
    if (had) [...paper.querySelectorAll('[aria-label]')].find(one => one.getAttribute('aria-label') === had)?.focus({ preventScroll: true });
  }
  /** Puts the cards where the person has left them, the rest in order. */
  function settle(flow) {
    const mine = places[current] || {}, order = arrange(flow, new Map([...cards].map(([id, c]) => [id, [c.offsetWidth, c.offsetHeight]])), { room: [board.offsetWidth - 12, board.offsetHeight - 12] });
    for (const [id, card] of cards) { const [x, y] = mine[id] || order.get(id) || [20, 20]; card.style.left = `${x}px`; card.style.top = `${y}px`; }
    if (Object.keys(mine).length && reveal && !mine[reveal]) makeRoom(flow, mine);
    extent(); paper.style.zoom = zoom; relabel(size, `${Math.round(zoom * 100)}%`); wire();
    if (fitted !== current) { fitted = current; byHand = false; board.scrollLeft = board.scrollTop = 0; }
    if (!byHand && !Object.keys(mine).length) fit();
    const card = reveal && cards.get(reveal); reveal = '';
    if (card) card.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }
  /** A new card between two that stand side by side pushes those after it on. */
  function makeRoom(flow, mine) {
    const path = pathOf(flow), at = path.findIndex(n => n.id === reveal), card = cards.get(reveal), before = at < 0 ? null : cards.get(path[at - 1]?.id || 'source');
    if (!before) { const led = flow.nodes.find(n => n.drive === reveal), to = led && cards.get(led.id); if (to) { card.style.left = `${to.offsetLeft}px`; card.style.top = `${to.offsetTop + to.offsetHeight + 34}px`; } return; }
    const x = before.offsetLeft + before.offsetWidth + 34; card.style.left = `${x}px`; card.style.top = `${before.offsetTop}px`;
    let edge = x + card.offsetWidth + 34;
    for (const id of [...path.slice(at + 1).map(n => n.id), 'sink']) { const c = cards.get(id); if (c.offsetLeft >= edge) break; c.style.left = `${edge}px`; if (mine[id]) mine[id] = [edge, c.offsetTop]; edge += c.offsetWidth + 34; }
  }
  function extent() {
    let w = 0, h = 0;
    for (const c of cards.values()) { w = Math.max(w, c.offsetLeft + c.offsetWidth + 40); h = Math.max(h, c.offsetTop + c.offsetHeight + 30); }
    paper.style.width = `${w}px`; paper.style.height = `${h}px`;
    const boxes = new Map([...cards].map(([id, c]) => [id, [c.offsetLeft, c.offsetTop, c.offsetWidth, c.offsetHeight]]));
    zones.replaceChildren(...(boxes.size ? zonesOf(flowOf(), boxes) : []).map(({ part, title, box: [x, y, wide, tall] }) => el('div', { class: `ef-zone is-${part}`, style: `left: ${x}px; top: ${y - 22}px; width: ${wide}px; height: ${tall + 22}px` }, el('span', {}, title))));
    return [Math.max(1, w), Math.max(1, h)];
  }

  // ---- the hand ----
  function follow(ev) {
    if (hand?.pointer !== ev.pointerId) return;
    if (!hand.moved && Math.hypot(ev.movementX, ev.movementY) < 1 && hand.kind !== 'wire') return;
    if (!hand.moved) { hand.x0 ??= ev.clientX; hand.y0 ??= ev.clientY; if (Math.hypot(ev.clientX - hand.x0, ev.clientY - hand.y0) < 2 && hand.kind !== 'dial') return; }
    hand.moved = true;
    if (hand.kind === 'pan') { board.scrollLeft = hand.left - (ev.clientX - hand.x); board.scrollTop = hand.top - (ev.clientY - hand.y); return; }
    if (hand.kind === 'dial') { hand.to(ev); return; }
    const at = under(ev);
    if (hand.kind === 'card') { hand.card.style.left = `${Math.max(14, at.x - hand.dx)}px`; hand.card.style.top = `${Math.max(8, at.y - hand.dy)}px`; extent(); wire(); return; }
    wire(); line(hand.from, at, `is-held${hand.sign ? ' is-signal' : ''}`);
    const to = inlet(ev); for (const dot of paper.querySelectorAll('.is-aim')) dot.classList.remove('is-aim'); to?.classList.add('is-aim');
  }
  /** The way in under the pointer: the very point, or the one of its kind on the card there. */
  function inlet(ev) {
    const over = document.elementFromPoint(ev.clientX, ev.clientY), dot = over?.closest('.ef-port.is-in');
    const fits = dot || over?.closest('.ef-flow-card')?.querySelector(`.ef-port.is-in${hand.sign ? '.is-signal' : ':not(.is-signal)'}`);
    return fits && fits.classList.contains('is-signal') === hand.sign && fits.dataset.target !== hand.id ? fits : null;
  }
  function letGo(ev, lost = false) {
    if (hand?.pointer !== ev.pointerId) return;
    const was = hand;
    if (was.kind === 'dial') was.end(lost);
    const to = was.kind === 'wire' && was.moved && !lost ? inlet(ev) : null, card = was.kind === 'wire' && document.elementFromPoint(ev.clientX, ev.clientY)?.closest('.ef-flow-card'), at = under(ev);
    hand = null;
    if (was.kind === 'card' && was.moved) { if (lost) stamp = ''; else for (const [id, c] of cards) keepPlace(id, c.offsetLeft, c.offsetTop); }
    if (was.kind === 'wire') {
      for (const dot of paper.querySelectorAll('.is-aim')) dot.classList.remove('is-aim');
      if (to) connect(to.dataset.target, to.dataset.slot, was.id);
      else if (was.moved && !lost && !card) palette({ x: at.x, y: at.y, stream: was.sign ? null : true, put: (f, type, id) => insert(f, type, id, was.sign ? '' : was.id, was.sign ? { drive: was.id } : {}) });
      wire();
    }
    app.show();
  }
  paper.addEventListener('pointermove', follow); paper.addEventListener('pointerup', ev => letGo(ev)); paper.addEventListener('pointercancel', ev => letGo(ev, true));
  board.addEventListener('pointerdown', ev => {
    if (hand || (ev.button !== 1 && (ev.button || (ev.target !== board && ev.target !== paper)))) return;
    ev.preventDefault(); board.focus({ preventScroll: true }); pickCard('');
    hand = { kind: 'pan', pointer: ev.pointerId, x: ev.clientX, y: ev.clientY, left: board.scrollLeft, top: board.scrollTop, moved: false }; board.setPointerCapture(ev.pointerId); board.classList.add('is-moving');
  });
  board.addEventListener('pointermove', ev => { if (hand?.kind === 'pan') follow(ev); });
  for (const end of ['pointerup', 'pointercancel']) board.addEventListener(end, ev => { if (hand?.kind === 'pan') { letGo(ev); board.classList.remove('is-moving'); } });
  board.addEventListener('wheel', ev => { if (!ev.ctrlKey && !ev.metaKey) return; ev.preventDefault(); sized(zoom * Math.exp(-ev.deltaY * 0.0016), ev); }, { passive: false });
  const anew = ev => { if (ev.target !== board && ev.target !== paper) return; ev.preventDefault(); const at = under(ev); palette({ x: at.x, y: at.y }); };
  board.addEventListener('dragover', ev => { if (!takes() && ev.dataTransfer.types.includes(TYPE)) { ev.preventDefault(); ev.dataTransfer.dropEffect = 'copy'; } });
  board.addEventListener('drop', ev => { const type = ev.dataTransfer.getData(TYPE); if (!Object.hasOwn(NODES, type)) return; ev.preventDefault(); byHand = true; const at = under(ev); add(type, { x: Math.max(14, at.x - 90), y: Math.max(8, at.y - 16) }); });
  board.addEventListener('dblclick', anew); board.addEventListener('contextmenu', anew);
  board.addEventListener('keydown', ev => {
    const typing = ev.target.closest('input, select');
    if (['Backspace', 'Delete'].includes(ev.key)) { ev.stopPropagation(); if (!typing && layer()?.flow?.nodes.some(n => n.id === chosen)) { ev.preventDefault(); change(f => remove(f, chosen), ''); } } else if (ev.key === 'Escape' && (waiting || chosen)) { ev.stopPropagation(); waiting = null; tell(''); pickCard(''); } else if (!typing && (ev.key === 'Insert' || ev.code === 'KeyA') && !ev.ctrlKey && !ev.metaKey) { ev.preventDefault(); ev.stopPropagation(); palette(); } else if (!typing && ev.code === 'KeyD' && (ev.ctrlKey || ev.metaKey)) {
      const one = flowOf().nodes.find(n => n.id === chosen); if (!one) return;
      ev.preventDefault(); ev.stopPropagation(); const id = uid(); reveal = id;
      change(f => { const made = insert(f, one.type, id, chosen, signal(one.type) ? { drive: one.drive } : {}); made.params = structuredClone(one.params); if (!signal(one.type)) made.drive = one.drive; }, id);
    }
  });
  let room = '';
  new ResizeObserver(() => { const now = `${board.offsetWidth}|${board.offsetHeight}`; if (now === room || !board.offsetWidth) return; room = now; if (byHand || hand || !cards.size) return; if (Object.keys(places[current] || {}).length) fit(); else settle(flowOf()); }).observe(board);
  return { node, focus, paint, add, takes };
}
