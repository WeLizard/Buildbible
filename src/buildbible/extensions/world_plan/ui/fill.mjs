// «Наполнение»: things from the warehouse are put into a house and its yard — one, a row, a handful under a brush — and a whole room by what a room
// of its kind should have. It is all the same edits as in the editors. What the warehouse lacks stands as a plain box until its model is made.
import { button, count, el, icon, openThing, openTool, segmented, slider, slides, toast } from '/static/kit/kit.mjs';
import { question } from '/static/kit/work.mjs';
import { sizeOf } from './edits.mjs';
import { boxOf, footprint, fromLine, inPolygon, n1, n2, round, turned, whole } from './geometry.mjs';
import { away, choice, homeOf, list, number, numbers, part, row, tick } from './parts.mjs';
import { floorAt, levelOf, outlineOf, roomAt } from './plan.mjs';
import { INK } from './sheet.mjs';
import { facing, rowOf, seated, spanOf, strew, toWall } from './strew.mjs';

const TOOLS = [['select', 'Выбор', 'cursor', 'Щелчок выбирает, вещь можно перетащить'], ['one', 'Одиночно', 'cube', 'Щелчок ставит вещь. R поворачивает её'], ['row', 'Рядом', 'row', 'Протяни линию: вещи встанут вдоль неё'],
  ['brush', 'Рассыпать', 'brush', 'Веди кистью: вещи набора рассыплются под ней'], ['eraser', 'Ластик', 'eraser', 'Стирает только то, что поставлено здесь']];
const STUB = 'stub', AMBER = '#ffb454', FLAT = .06;
const boxText = size => `${n2(size[0])} × ${n2(size[2])} м, высота ${n2(size[1])}`;

export function fill(app) {
  const look = { gap: .1, side: 1, radius: 1.5, share: 45, any: true, turn: 15, wall: true, ...app.kept.strew }, stub = { kind: '', name: 'Новая вещь', size: [1, 1, 1] };
  const inner = () => app.modes.get('house'), outer = () => app.modes.get('district'), under = () => (place ? inner() : outer()), { sheet, store } = app;
  const remember = () => app.keep('strew', { ...look });
  let place = null, chosen = '', set = new Set(), yaw = 0, cursor = null, held = null, busy = '';
  const done = new Map(), asked = new Map(), roomKey = a => `${place}|${a.id}`;   // rooms filled here, by house and room: two houses may both have a G1; models asked for

  const plan = () => (place ? inner().plan : null), level = () => (place ? inner().level : ''), room = () => (place && plan()?.areas.find(a => a.id === inner().room)) || null;
  /** What is in the hand: a thing of the warehouse or a stand-in. */
  const inHand = () => (chosen === STUB ? { ...store.told.kinds[stub.kind], id: '', title: stub.name, name: '', size: stub.size, stub: true } : store.find(chosen));
  const nameOf = r => r.title || r.name, setRows = () => [...set].map(store.find).filter(Boolean);
  const roleOf = a => a.role || store.told.rooms[a.id] || '';

  // ---- where a thing comes to stand ----
  /** By the wall when it is one of those that stand so and a wall is near, else where the hand is. */
  function poseOf(r, x, z) {
    const at = { x: app.snap(x), z: app.snap(z), yaw };
    if (place && look.wall && r.wall && levelOf(plan(), level())?.walls) {
      const a = roomAt(plan(), level(), x, z), span = spanOf(r), wall = a && toWall(a.polygon, x, z);
      if (wall && wall.far < span[1] / 2 + .4) { const seat = seated({ ...wall, t: app.snap(wall.t) }, span); if (seat) return { ...seat, yaw: whole(seat.yaw + (r.turn || 0) + yaw) }; }
    }
    return at;
  }
  const edit = (r, at) => ({ op: 'place', name: nameOf(r), x: round(at.x), z: round(at.z), yaw: round(whole(at.yaw), 1), ...(place ? { y: inner().restAt(at.x, at.z, r.floor), ground: false } : { ground: true }), ...(r.stub ? { stub: [...r.size] } : { prefab: r.id, centre: true, size: r.size }) });
  const line = () => { const r = inHand(), [a, b] = held.line, [wide] = spanOf(r), turn = Math.hypot(b[0] - a[0], b[1] - a[1]) < .05 ? yaw : facing(a, b, look.side) + (r.turn || 0); return rowOf(a, b, wide, look.gap).map(([x, z]) => ({ x, z, yaw: whole(turn) })); };

  // ---- the brush ----
  function ground() {
    if (!place) { const houses = app.data.analysis.houses || []; return (x, z) => !houses.some(({ box: b }) => x > b[0] && x < b[2] && z > b[1] && z < b[3]); }
    const p = plan(), lv = level(), stood = inner().standing().filter(s => s.level === lv && s.state !== 'gone' && s.t.size[1] > FLAT && !ours.has(s.t.id)).map(s => outlineOf(s.t, s.pose));
    return (x, z, r) => { const a = roomAt(p, lv, x, z); return Boolean(a) && fromLine(a.polygon, x, z, true) > r && !stood.some(o => inPolygon(x, z, o) || fromLine(o, x, z, true) < r); };
  }
  let ours = new Set();
  function dab(p) {
    if (held.at && Math.hypot(p.x - held.at[0], p.z - held.at[1]) < look.radius * .3) return;
    held.at = [p.x, p.z];
    if (mode.tool === 'eraser') {
      const own = new Set(place ? inner().standing().filter(s => s.state === 'new' && s.level === level()).map(s => s.t.id) : app.work.edits.filter(e => e.op === 'place' && e.ground !== false).map(e => e.id));
      for (const e of [...app.work.edits]) if (own.has(e.id) && Math.hypot(e.x - p.x, e.z - p.z) < look.radius) app.work.drop(e.id);
    } else {
      const rows = setRows(), ids = new Set(rows.map(r => r.id)), reach = rows.map(r => (r.size[0] + r.size[2]) / 4), near = app.work.edits.filter(e => ids.has(e.prefab));
      ours = new Set(near.map(e => e.id));
      for (const [x, z, k] of strew([p.x, p.z], look.radius, look.share / 100, near.map(e => [e.x, e.z, reach[rows.findIndex(r => r.id === e.prefab)] * (e.scale || 1)]), reach, ground())) app.work.add(edit({ ...rows[k], floor: true }, { x, z, yaw: look.any ? Math.floor(Math.random() * 360) : yaw }));
    }
    app.sel = null; app.show(); app.draw();
  }

  // ---- the hand ----
  function down(p, ev) {
    if (!app.data || place && !plan()) return false;
    cursor = [p.x, p.z];
    const { tool } = mode;
    if (tool === 'select') return under().down(p, ev);
    if (tool === 'eraser' || tool === 'brush') {
      if (tool === 'brush' && !setRows().length) { toast('Сначала выбери на складе, что рассыпать'); return true; }
      held = { brush: true }; app.work.hold(); dab(p); return true;
    }
    const r = inHand(); if (!r) { toast('Сначала выбери вещь на складе'); return true; }
    if (tool === 'row') { const at = [app.snap(p.x), app.snap(p.z)]; held = { line: [at, at] }; app.draw(); return true; }
    app.change(work => { app.sel = { kind: 'edit', id: work.add(edit(r, poseOf(r, p.x, p.z))).id }; });
    return true;
  }
  function drag(p, ev) {
    cursor = [p.x, p.z];
    if (mode.tool === 'select') { under().drag(p, ev); return; }
    if (held?.brush) dab(p); else if (held?.line) held.line[1] = [app.snap(p.x), app.snap(p.z)];
    app.draw();
  }
  function up() {
    if (mode.tool === 'select') { under().up(); return; }
    if (held?.brush) { held = null; app.work.settle(); app.changed(); } else if (held?.line) { const all = line(), r = inHand(); held = null; app.change(work => { let e; for (const at of all) e = work.add(edit(r, at)); app.sel = { kind: 'edit', id: e.id }; }); }
  }
  const turnHand = by => { yaw = whole(yaw + by); app.show(); app.draw(); };
  function key(ev) {
    if (ev.key === 'Escape' && mode.tool !== 'select') { held = null; app.tool('select'); return true; }
    if (ev.code === 'KeyR' && ['one', 'row'].includes(mode.tool)) { turnHand(ev.shiftKey ? -look.turn : look.turn); return true; }
    return Boolean(under().key(ev));
  }

  // ---- the drawing ----
  function ghost(g, r, at) {
    const [w, , d] = r.size; sheet.path(g, footprint(at.x, at.z, w, d, at.yaw)); g.fillStyle = 'rgba(87, 212, 144, .22)'; g.fill(); g.strokeStyle = r.stub ? AMBER : INK.add; g.lineWidth = 1.5; if (r.stub) g.setLineDash([5, 3]); g.stroke(); g.setLineDash([]);
    const [dx, dz] = turned([0, 1], at.yaw - (r.turn || 0)), far = spanOf(r)[1] / 2; sheet.path(g, [[at.x, at.z], [at.x + dx * far, at.z + dz * far]], false); g.stroke();   // where it looks
  }
  function paint(g) {
    under().paint(g);
    const stubs = app.work.edits.filter(e => e.stub), taken = [];
    if (sheet.view.s * (place ? 1 : 3) > 26) for (const e of stubs) {
      if (place && !inner().standing().some(s => s.t.id === e.id && s.level === level())) continue;
      const [px, py] = sheet.toScreen(e.x, e.z), words = `${e.name} · нет на складе`, half = words.length * 3.3 + 8, at = [px - half, py - 32, px + half, py - 12];
      if (taken.some(b => at[0] < b[2] && b[0] < at[2] && at[1] < b[3] && b[1] < at[3])) continue;
      taken.push(at); sheet.tag(g, px, py - 22, words, { size: 11, ink: AMBER, line: 'rgba(255, 180, 84, .5)' });
    }
    const { tool } = mode, r = inHand(); if (!cursor) return;
    const [x, z] = cursor, [cx, cy] = sheet.toScreen(x, z);
    if (tool === 'brush' || tool === 'eraser') {
      const c = tool === 'brush' ? INK.choice : INK.remove; g.beginPath(); g.arc(cx, cy, look.radius * sheet.view.s, 0, 7); g.globalAlpha = .14; g.fillStyle = c; g.fill(); g.globalAlpha = 1; g.strokeStyle = c; g.lineWidth = 2; g.stroke();
      const rows = setRows(); if (tool === 'brush' && !held && rows.length) sheet.tag(g, cx, cy, rows.length === 1 ? nameOf(rows[0]) : `Кисть: ${count(rows.length, 'вещь', 'вещи', 'вещей')}`, { size: 11 });
    } else if (r && held?.line) { const all = line(); for (const at of all) ghost(g, r, at); sheet.tag(g, cx, cy - 22, `${count(all.length, 'вещь', 'вещи', 'вещей')} · ${n1(Math.hypot(held.line[1][0] - held.line[0][0], held.line[1][1] - held.line[0][1]))} м`, { size: 11 }); }
    else if (r && (tool === 'one' || tool === 'row')) { const at = poseOf(r, x, z); ghost(g, r, at); sheet.tag(g, cx, sheet.toScreen(at.x, Math.min(...footprint(at.x, at.z, r.size[0], r.size[2], at.yaw).map(p => p[1])))[1] + 15, `${n2(r.size[0])} × ${n2(r.size[2])} м · ${n1(at.yaw)}°`, { size: 11, ink: INK.choice }); }
  }

  // ---- a whole room ----
  /** What the room lacks is put into it. Again: what was put last time and not touched since goes away, and another arrangement comes. */
  async function furnish() {
    const a = room(); if (!a || busy) return;
    const was = done.get(roomKey(a)), mine = was ? app.work.edits.filter(e => was.put.get(e.id) === JSON.stringify(e)).map(e => e.id) : [], shot = app.work.shot(), of = [app.map, place].join();
    busy = 'Подбираю расстановку…'; app.show();
    try {
      const got = await app.act('fill', { house: place, room: a.id, seed: mine.length ? was.seed + 1 : 1, edits: app.work.edits.filter(e => !mine.includes(e.id)), changes: app.work.changes });
      if ([app.map, place].join() !== of || app.work.shot() !== shot) toast('Пока подбиралась расстановка, план изменился. Нажми ещё раз.');
      else {
        const put = new Map();
        app.change(work => { for (const id of mine) work.drop(id); for (const { id, ...e } of got.edits) { const made = work.add(e); put.set(made.id, JSON.stringify(made)); } });
        done.set(roomKey(a), { seed: got.seed, put, told: got }); app.sel = { kind: 'areas', id: a.id };
      }
    } catch (e) { toast(e.message, true); }
    busy = ''; app.show(); app.draw();
  }
  const again = a => { const was = a && done.get(roomKey(a)); return Boolean(was) && app.work.edits.some(e => was.put.get(e.id) === JSON.stringify(e)); };
  const goButton = a => button(busy ? 'Подбираю' : again(a) ? 'Другая расстановка' : a ? `Наполнить: ${a.name}` : 'Наполнить комнату', { class: 'wp-gold', disabled: !a || Boolean(busy) || !roleOf(a), title: !a ? 'Сначала выбери комнату на плане' : roleOf(a) ? 'Поставить то, чего этой комнате не хватает' : 'Сначала укажи справа, что это за комната', on: furnish }, again(a) ? 'refresh' : 'spark');

  // ---- models that are missing ----
  async function model(name, size, where) {
    const had = asked.get(name), said = await question(`Модели «${name}» на складе нет`, had ? 'Заявка на неё уже лежит в списке вещей проекта.' : 'Её можно сделать по картинке или записать в список вещей проекта. Когда модель появится в движке, выбери заглушку и поставь вещь вместо неё.',
      [['picture', 'Сделать по картинке', 'is-yes', 'cube'], had ? ['open', 'Открыть заявку', '', 'dossier'] : ['list', 'Записать в список', '', 'plus']]);
    if (said === 'picture') openTool('image-3d', app.project.id);
    else if (said === 'open') openThing(app.project.id, had);
    else if (said === 'list') try { asked.set(name, (await app.act('request', { name, size, where })).thing); app.show(); } catch (e) { toast(e.message, true); }
  }
  /** The chosen thing gives its place to the one in the hand. */
  function instead(e, r) {
    app.change(() => { const span = spanOf(r), was = spanOf({ size: sizeOf(e, store.find(e.prefab)), turn: (e.stub ? store.told.kinds[Object.keys(store.told.kinds).find(k => store.told.kinds[k].title === e.name)] : store.find(e.prefab))?.turn || 0 }), [dx, dz] = turned([0, 1], e.yaw || 0), by = r.wall ? (span[1] - was[1]) / 2 : 0;   // its back stays by the wall
      delete e.stub; delete e.scale; Object.assign(e, { prefab: r.id, name: nameOf(r), centre: true, size: r.size, x: round(e.x + dx * by), z: round(e.z + dz * by), yaw: whole((e.yaw || 0) + (r.turn || 0)) }); });
  }

  // ---- the panels ----
  const goods = store.shelf({ label: 'Склад', pick: r => {
    if (mode.tool === 'brush') { if (set.has(r.id)) set.delete(r.id); else set.add(r.id); app.show(); app.draw(); return; }
    chosen = r.id; if (mode.tool === 'select' || mode.tool === 'eraser') { if (!stubChosen()) { app.tool('one'); return; } } app.show(); app.draw();
  } });
  const stubChosen = () => { const e = app.sel?.kind === 'edit' && app.work.find(app.sel.id); return e?.stub ? e : null; };
  const extra = el('div', { class: 'wp-shelf-foot' }), shelfBox = el('div', { class: 'wp-shelf-box' });
  function left() {
    const node = goods.view(mode.tool === 'brush' ? [...set] : chosen); if (node.parentNode !== shelfBox) shelfBox.append(node, extra);
    globalThis.BBControls.setChildren(extra, el.action({ class: 'wp-good is-stub', 'aria-pressed': String(chosen === STUB), disabled: mode.tool === 'brush', on: () => { chosen = STUB; if (['select', 'eraser'].includes(mode.tool)) app.tool('one'); else { app.show(); app.draw(); } } }, el('span', { class: 'wp-pic' }, icon('cube', 26)), el('span', { class: 'wp-good-name' }, 'Заглушка', el('small', {}, 'место вещи, которой ещё нет'))),
      button('Модели проекта', { class: 'is-small', title: 'Открыть библиотеку моделей', on: () => openTool('models', app.project.id) }, 'shelf'));
    return shelfBox;
  }
  function floors() { return place ? inner().floors() : null; }
  function strip() {
    const tools = segmented('Как ставить', TOOLS.map(([id, words, sign, hint]) => [id, words, sign, hint]), mode.tool, id => app.tool(id), { class: 'wp-how' }), { work } = app;
    return [slides(tools, 'Как ставить'), el('label', { class: 'is-snap' }, 'Привязка', choice('Шаг привязки', [[0, 'нет'], [.01, '1 см'], [.05, '5 см'], [.1, '10 см'], [.25, '25 см'], [.5, '50 см'], [1, '1 м']], mode.step, v => { mode.step = Number(v); app.keep('fillStep', mode.step); app.show(); })),
      el('div', { class: 'wp-back' }, button('', { class: 'is-small is-sign', 'aria-label': 'Отменить последнее', title: 'Отменить последнее (Ctrl+Z)', disabled: !work.back.length, on: () => app.undo() }, 'undo'), button('', { class: 'is-small is-sign', 'aria-label': 'Вернуть отменённое', title: 'Вернуть отменённое (Ctrl+Shift+Z)', disabled: !work.forward.length, on: () => app.redo() }, 'redo'))];
  }
  function roomPart() {
    if (!place) return el('section', { class: 'wp-chosen' }, el('h2', {}, 'Район'), el.note({}, 'Здесь вещи ставятся на землю. Комнаты и двор наполняются сами в плане дома: выбери дом сверху.'));
    const a = room(); if (!a) return el('section', { class: 'wp-chosen' }, el('h2', {}, 'Комната не выбрана'), el.note({}, 'Щёлкни по комнате на плане или возьми её в ряду сверху: она наполнится по своему виду. Вещи можно ставить и по одной со склада.'));
    const was = done.get(roomKey(a))?.told, names = rows => rows.map(r => (r.count > 1 ? `${r.name} (${r.count})` : r.name)).join(', ');
    return el('section', { class: 'wp-chosen' }, el('h2', {}, a.name), el('label', { class: 'wp-num' }, el('span', {}, 'Что за комната'), choice('Что за комната', [...(roleOf(a) ? [] : [['', 'Не указано']]), ...store.told.roles], roleOf(a), v => inner().tell('areas', a.id, { role: v }))),
      was ? el('div', { class: 'wp-told', role: 'status' }, el('p', { class: 'wp-ok' }, was.edits.length ? `Поставлено: ${count(was.edits.length, 'вещь', 'вещи', 'вещей')}.` : 'Здесь уже есть всё, что положено.'), was.missing.length ? el('p', {}, `Нет на складе, стоят заглушки: ${names(was.missing)}.`) : null, was.skipped.length ? el('p', {}, `Не нашлось места, чтобы не загородить проход: ${names(was.skipped)}.`) : null) : null,
      el.note({}, again(a) ? '«Другая расстановка» оставит на месте то, что передвинуто рукой, остальное встанет иначе.' : roleOf(a) ? '«Наполнить» поставит то, чего комнате этого вида не хватает, и никому не загородит дорогу.' : 'По названию вид комнаты не узнать: укажи его, и её можно будет наполнить.'));
  }
  const slide = (label, name, min, max, step, say) => slider(label, { min, max, step, value: Math.min(max, look[name]), say, change: v => { look[name] = v; remember(); app.draw(); } });
  function toolPart() {
    const { tool } = mode, r = inHand(), box = (words, note, ...body) => el('section', { class: 'wp-chosen', 'data-part': 'tool' }, el('h2', {}, words), note ? el('p', { class: 'wp-kind' }, note) : null, body);
    if (tool === 'eraser') return box('Ластик', '', slide('Радиус', 'radius', .2, place ? 5 : 20, .1, v => `${n1(v)} м`), el.note({}, 'Стирает только поставленное здесь. Вещи сцены остаются.'));
    if (tool === 'brush') {
      const rows = setRows(), kin = rows.length ? store.sameKind(rows.at(-1).kind).filter(q => !set.has(q.id)) : [];
      return box('Кисть', '', slide('Радиус', 'radius', .2, place ? 5 : 20, .1, v => `${n1(v)} м`), slide('Плотность', 'share', 5, 100, 5, v => `${v} %`), tick('Случайный поворот', look.any, on => { look.any = on; remember(); }),
        el('div', { class: 'wp-set' }, el('span', {}, 'Набор'), rows.length ? list(rows.map(q => row(nameOf(q), q.title ? q.name : '', () => {}, { side: away(q.name, () => { set.delete(q.id); app.show(); app.draw(); }) }))) : el.note({}, 'Отметь на складе, что рассыпать: можно несколько вещей.')),
        kin.length ? el('div', { class: 'wp-does' }, button(`Добавить весь вид «${rows.at(-1).title}» (${kin.length})`, { class: 'is-small', on: () => { for (const q of kin) set.add(q.id); app.show(); app.draw(); } }, 'plus')) : null);
    }
    if (tool === 'select') return null;
    if (!r) return box(tool === 'row' ? 'Рядом' : 'Одиночно', '', el.note({}, 'Выбери вещь на складе и щёлкни, где ей стоять.'));
    return box(nameOf(r), [r.stub ? 'Заглушка' : r.name, boxText(r.size)].filter(Boolean).join(' · '),
      r.stub ? [el('label', { class: 'wp-num' }, el('span', {}, 'Что это будет'), choice('Что это будет', [['', 'Своя вещь'], ...Object.entries(store.told.kinds).map(([id, k]) => [id, k.title]).sort((a, b) => a[1].localeCompare(b[1], 'ru'))], stub.kind, v => { stub.kind = v; const k = store.told.kinds[v]; if (k) Object.assign(stub, { name: k.title, size: [...k.size] }); app.show(); app.draw(); })),
        el('label', { class: 'wp-num' }, el('span', {}, 'Название'), el.textBox({ maxlength: 80, value: stub.name, 'aria-label': 'Название заглушки', on: { change: ev => { stub.name = ev.target.value.trim() || stub.name; app.show(); } } })),
        numbers(...['Ширина', 'Высота', 'Глубина'].map((words, i) => number(words, stub.size[i], v => { stub.size = stub.size.map((q, k) => (k === i ? v : q)); app.show(); app.draw(); }, { min: .05, max: 50, step: .05, unit: 'м' })))] : null,
      numbers(number('Поворот', yaw, v => { yaw = whole(v); app.draw(); }, { step: look.turn || 15, digits: 1, min: -360, max: 720, unit: '°' }), el('label', { class: 'wp-num' }, el('span', {}, 'Шаг поворота'), choice('Шаг поворота', [[5, '5°'], [15, '15°'], [45, '45°'], [90, '90°']], look.turn, v => { look.turn = Number(v); remember(); app.show(); }))),
      tool === 'row' ? [slide('Промежуток', 'gap', 0, 3, .05, v => `${n2(v)} м`), segmented('Куда смотрят', [[1, 'Вправо от линии'], [-1, 'Влево']], look.side, v => { look.side = Number(v); remember(); app.draw(); })] : null,
      place && r.wall && tool === 'one' ? tick('Прислонять к стене', look.wall, on => { look.wall = on; remember(); app.draw(); }) : null);
  }
  function chosenPart() {
    const e = app.sel?.kind === 'edit' && app.work.find(app.sel.id), r = e?.op === 'place' && inHand(), other = r && !r.stub && r.id !== e.prefab, node = place ? inner().thingPart() : app.sel && app.sel.kind !== 'house' && app.sel.kind !== 'lot' ? outer().chosen() : null;
    if (!node) return null;
    if (e?.stub || other) node.append(el('div', { class: 'wp-does' }, other ? button(`Поставить вместо неё «${nameOf(r)}»`, { class: 'is-small is-yes', on: () => instead(e, r) }, 'swap') : null, e.stub ? button('Сделать модель', { class: 'is-small', on: () => model(e.name, e.stub, where(e)) }, 'spark') : null));
    return node;
  }
  const where = e => [app.map, place && inner().base?.title, place && roomAt(plan(), level(), e.x, e.z)?.name].filter(Boolean).join(', ');
  const lookAt = e => { const near = Math.max(...sizeOf(e, store.find(e.prefab))) / 2 + (place ? 1.5 : 6); app.choose({ kind: 'edit', id: e.id }); sheet.show([e.x - near, e.z - near, e.x + near, e.z + near], { most: Math.max(place ? 70 : 24, sheet.view.s) }); };
  /** What stands in this place by the edits of the map: of a house — what is inside its plan. */
  function here() { const all = app.work.edits.filter(e => e.op === 'place'); if (!place) return all; const ids = new Map(inner().standing().filter(s => s.state === 'new').map(s => [s.t.id, s])); return all.filter(e => ids.has(e.id)).map(e => ({ e, s: ids.get(e.id) })).sort((a, b) => (b.s.level === level()) - (a.s.level === level())).map(v => v.e); }
  function missingPart(all) {
    const by = new Map(); for (const e of all) if (e.stub) by.set(e.name, [...(by.get(e.name) || []), e]);
    if (!by.size) return null;
    return part('Нет на складе', by.size, list([...by].map(([name, es]) => row(name, [es.length > 1 ? `${es.length} шт` : '', boxText(es[0].stub), asked.has(name) ? 'есть заявка' : ''].filter(Boolean).join(' · '), () => lookAt(es[(es.findIndex(e => app.chosen('edit', e.id)) + 1) % es.length]), { chosen: es.some(e => app.chosen('edit', e.id)), sign: 'cube', id: name, side: button('', { class: 'is-small is-sign', 'aria-label': `Сделать модель: ${name}`, title: 'Сделать модель', on: () => model(name, es[0].stub, where(es[0])) }, 'spark') }))), { name: 'fill-missing' });
  }
  function herePart(all) {
    const lv = e => (place ? inner().standing().find(s => s.t.id === e.id)?.level : ''), rows = all.map(e => row(e.name || store.find(e.prefab)?.name || 'Вещь', place ? [roomAt(plan(), lv(e), e.x, e.z)?.name, lv(e) === level() ? '' : levelOf(plan(), lv(e))?.name].filter(Boolean).join(' · ') : `x ${n1(e.x)}, z ${n1(e.z)}`, () => { const l = lv(e); if (place && l && l !== level()) inner().pickLevel(l); lookAt(e); }, { chosen: app.chosen('edit', e.id), id: e.id, side: away(e.name || '', () => app.change(work => work.drop(e.id))) }));
    return part('Поставлено здесь', all.length, el('div', { class: 'wp-stock' }, list(rows, 'Пока ничего.')), { name: 'fill-here', open: false });
  }
  function right() { if (place && !plan()) return null; const all = here(); return [toolPart(), chosenPart(), roomPart(), missingPart(all), herePart(all)].filter(Boolean); }

  async function go(id) {
    const was = place; place = id; app.sel = null; held = null; app.show();
    const to = await inner().bring(id, was);
    if (app.mode !== mode || place !== id) return;
    place = to; app.keep('filled', to);
    mode.fit(); app.show(); app.draw();
  }

  const mode = {
    id: 'fill', title: 'Наполнение', clear: true, rail: [], tool: 'select', step: app.kept.fillStep ?? .1, paint, down, drag, up, key, floors, strip, left, right, go, furnish,
    get place() { return place; }, get told() { return room() && done.get(roomKey(room()))?.told; },
    top: () => (app.data ? el('div', { class: 'wp-what' }, el('label', {}, el('span', {}, 'Где'), choice('Где ставить', [['', 'Район'], ...app.houses.filter(h => !h.error).map(h => [h.house, homeOf(h)])], place || '', id => go(id))), place ? goButton(room()) : null) : null),
    hint: () => busy || (place && !plan() ? 'Открываю план дома…' : ''),
    begin(id) { held = null; if (id === 'brush' && !set.size && chosen && chosen !== STUB) set.add(chosen); if (id !== 'select') app.sel = null; },
    hover(p, ev) { cursor = [p.x, p.z]; if (mode.tool === 'select') { under().hover?.(p, ev); return; } sheet.canvas.style.cursor = 'crosshair'; app.draw(); },
    leave() { cursor = null; under().leave?.(); app.draw(); },
    twice(p) { if (mode.tool === 'select' && place) inner().twice(p); },
    wheel(ev) { if (!ev.altKey) return false; if (['one', 'row'].includes(mode.tool)) { turnHand(ev.deltaY > 0 ? look.turn : -look.turn); return true; } return under().wheel(ev); },
    heightAt: (x, z) => (place && plan() ? floorAt(plan(), level(), x, z) : app.ground(x, z)),
    corner: () => (place && plan() ? levelOf(plan(), level())?.name || '' : ''),
    changed() { inner().changed(); },
    houses() { if (place === null || place && !plan()) mode.in(); },
    fit() { if (place) inner().fit(); else outer().fit(); },
    in() {
      inner().things = true; inner().tool = outer().tool = 'select';
      if (!app.data || app.housesAsked !== app.map) return;
      const from = { house: inner().house, district: '' }[app.came], has = id => id === '' || app.houses.some(h => h.house === id), want = [from, place, app.kept.filled, app.houses.find(h => !h.error)?.house, ''].find(id => id !== undefined && id !== null && has(id));
      if (place !== want || want && inner().house !== want) go(want);
    },
    out() { inner().things = false; cursor = held = null; },
    loaded(other) { if (other) { place = null; done.clear(); asked.clear(); } },
    empty: () => (place && !plan() ? inner().empty() : null),
  };
  return mode;
}
