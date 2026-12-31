// «Редактор дома»: the inside of a house by its plan — floors, rooms, walls, doors, windows, stairs, ways — and the things that stand in it.
// Things are moved by the same edits as outside and go to the engine; rooms and walls are changes of the plan, kept over the measured one.
import { backButton, button, count, el, icon, segmented, slides, toast } from '/static/kit/kit.mjs';
import { question } from '/static/kit/work.mjs';
import { sizeOf } from './edits.mjs';
import { areaOf, boxOf, footprint, fromLine, inPolygon, lengthOf, n1, n2, pairs, round, whole } from './geometry.mjs';
import { drawGuards, drawNames, drawOpenings, drawPaths, drawPoints, drawRooms, drawStairs, drawThing, drawZones, layNames, slotOf, TONE } from './house-draw.mjs';
import { materialsOf } from './materials.mjs';
import { alike, away, choice, facts, list, number, numbers, part, row, tick } from './parts.mjs';
import { along, between, carried, floorAt, freshId, levelAt, levelOf, LINKS, LISTS, merged, outlineOf, patched, PATHS, roomAt, roomsOf, topOf, ZONES } from './plan.mjs';
import { across, crosses, fitted, inWall, joined, movedWall, room4, seat, split, straight, wallAt, wallOf } from './rooms.mjs';
import { drawHandle, handleAt, INK } from './sheet.mjs';

const RAIL = [
  ['select', 'Выбор', 'cursor', 'Щелчок выбирает; вещь, дверь и точку пути можно перетащить'], ['wall', 'Стены', 'bricks', 'Потяни стену: комнаты по обе стороны меняются вместе с ней. Щелчок посреди комнаты ставит новую стену'],
  ['room', 'Комната', 'room', 'Растяни прямоугольник на свободном месте'], ['links', 'Двери', 'door', 'Щелчок по стене'], ['windows', 'Окна', 'window', 'Щелчок по стене'], ['stairs', 'Лестница', 'stairs', 'Растяни место лестницы: откуда начнёшь, там низ'], null,
  ['thing', 'Мебель', 'sofa', 'Выбери вещь справа и щёлкни, где ей стоять'], ['paths', 'Пути', 'trail', 'Щелчки — точки пути, Enter — готово'], ['zones', 'Зоны', 'zone', 'Растяни прямоугольник'], ['ruler', 'Рулетка', 'ruler', 'Два щелчка — расстояние'], null,
  ['undo', 'Отмена', 'undo', 'Отменить последнее (Ctrl+Z)'], ['redo', 'Повтор', 'redo', 'Вернуть отменённое (Ctrl+Shift+Z)']];
const HINTS = { wall: 'Потяни стену. Щелчок посреди комнаты делит её, с Shift — в другую сторону', room: 'Растяни комнату: к соседним стенам она прислонится сама', links: 'Щёлкни по стене, где быть двери', windows: 'Щёлкни по стене, где быть окну', stairs: 'Растяни место лестницы от нижней ступени к верхней',
  thing: 'Выбери вещь справа и щёлкни по плану', paths: 'Щёлкай по пути. Enter или двойной щелчок — готово', zones: 'Растяни зону', ruler: 'Щёлкни две точки' };
const LAYERS = [['links', 'Двери и проёмы', TONE.door], ['windows', 'Окна', TONE.window], ['stairs', 'Лестницы', TONE.stair], ['things', 'Мебель', TONE.thing], ['items', 'Предметы', TONE.item], ['paths', 'Пути', TONE.way], ['zones', 'Зоны', '#6fa8f5'], ['guards', 'Перила и заборы', TONE.guard], ['points', 'Места действий', TONE.point], ['below', 'Этаж ниже', '#4c626e']];
const DRAWN = new Set(['room', 'stairs', 'zones']), CROSS = new Set(['wall', 'room', 'links', 'windows', 'stairs', 'thing', 'paths', 'zones', 'ruler']);
const box4 = ([x0, z0, x1, z1]) => [[x0, z0], [x1, z0], [x1, z1], [x0, z1]], sorted = (a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];

export function house(app) {
  const hidden = new Set(app.kept.houseHidden || ['zones', 'points', 'below']);
  let base = null, plan = null, seen = '', level = '', room = '', held = null, draft = [], cursor = null, tape = [], stock = '', search = '', busy = '', wrong = '', turning = false, zone = 'keepclear', opening = null;
  const { sheet } = app, materialsPart = materialsOf(app);

  // ---- the plan ----
  const now = () => {
    const key = JSON.stringify(app.work.changes);
    if (base && key !== seen) { plan = merged(base.plan, app.work.changes); seen = key; if (!levelOf(plan, level)) level = first(); if (room && !plan.areas.some(r => r.id === room)) room = ''; }
    return plan;
  };
  const first = () => (plan.levels.find(l => l.walls && l.y === 0) || plan.levels.find(l => l.walls && roomsOf(plan, l.id).length) || plan.levels[0])?.id || '';
  const here = () => levelOf(plan, level), rooms = () => roomsOf(plan, level);
  const patch = (name, id, fields) => { const v = patched(base.plan, app.work.changes, name, id, fields); if (v === undefined) app.work.forget(name, id); else app.work.put(name, id, v); };
  const drop = (name, id) => { if (base.plan[name]?.some(r => r.id === id)) app.work.put(name, id, null); else app.work.forget(name, id); };
  const make = (name, start, fields) => { const id = freshId(base.plan, app.work.changes, name, start); app.work.put(name, id, { ...fields, from: 'owner' }); return id; };
  const find = (name, id) => plan[name]?.find(r => r.id === id) || null;
  /** A change of the plan by one step; doors and windows near it are told anew which rooms they join. */
  const change = how => app.change(() => { how(); now(); });

  /** Opens the plan of a house. False: it is not open — the question about what is not saved was closed, it cannot be read, or another one is wanted by now. */
  function load(id) {
    if (!id) return Promise.resolve(false);
    if (opening?.id !== id) { opening = { id }; opening.done = read(opening); }
    return opening.done;
  }
  async function read(mine) {
    const { id } = mine, mapNow = app.map;
    await null;       // so that ``done`` is there before anything is asked
    if (base && base.house !== id && app.work.changesDirty && !await app.mayLeave()) { if (opening === mine) opening = null; app.show(); return false; }
    if (opening !== mine) return false;
    busy = 'Открываю план дома…'; wrong = ''; app.show();
    let done = false;
    try {
      const got = await app.act('house', { house: id });
      if (opening !== mine || app.map !== mapNow) return false;
      base = got; seen = ''; plan = null; level = app.kept.level?.[id] || ''; room = ''; app.sel = null;
      app.work.open(got.changes, got.changes_sha256); app.keep('house', id);
      now(); level = levelOf(plan, level) ? level : first();
      if (app.mode === mode) mode.fit();
      done = true;
    } catch (e) {
      if (opening !== mine) return false;
      wrong = e.message; base = plan = null;
      if (app.mode !== mode) toast(`План дома не открылся: ${wrong}`, true);
    }
    opening = null; busy = ''; app.show(); app.draw();
    return done;
  }

  /** Where a thing stands: by the scene, or where an edit has put it. */
  const wasOf = t => ({ x: t.x, y: t.y, z: t.z, yaw: t.yaw });
  function standing() {
    const out = [];
    for (const t of plan.objects) {
      const e = app.work.moveOf(t.id), pose = e ? { ...wasOf(t), x: e.x, z: e.z, yaw: e.yaw, y: e.ground ? floorAt(plan, t.level, e.x, e.z) : e.y } : wasOf(t);
      out.push({ t, pose, state: app.work.removed(t.id) ? 'gone' : e ? 'moved' : '', level: e ? levelAt(plan, pose.y, pose.x, pose.z) : t.level || levelAt(plan, t.y, t.x, t.z), sel: { kind: 'thing', id: t.id } });
    }
    for (const e of app.work.edits) if (e.op === 'place') {
      const sample = sampleOf(e.prefab), [w, h, d] = sizeOf(e, sample), y = e.ground ? floorAt(plan, level, e.x, e.z) : e.y;
      if (!plan.areas.some(r => inPolygon(e.x, e.z, r.polygon))) continue;
      out.push({ t: { id: e.id, name: e.name || sample?.name || 'Вещь', size: [w, h, d], middle: [0, h / 2, 0], item: false, stub: e.stub }, pose: { x: e.x, y, z: e.z, yaw: e.yaw }, state: 'new', level: levelAt(plan, y, e.x, e.z), sel: { kind: 'edit', id: e.id } });
    }
    return out;
  }
  const onFloor = () => standing().filter(s => s.level === level);
  const visible = () => onFloor().filter(s => !hidden.has(s.t.item ? 'items' : 'things'));
  const sampleOf = id => app.data?.catalog.find(c => c.id === id) || plan?.catalog.find(c => c.id === id) || null;
  const chosenThing = () => { const { sel } = app; return sel && (sel.kind === 'thing' || sel.kind === 'edit') ? standing().find(s => s.sel.kind === sel.kind && s.sel.id === sel.id) || null : null; };
  const chosenWall = () => (app.sel?.kind === 'wall' ? wallOf(rooms(), app.sel.area, app.sel.i, plan.wall) : null);

  /** The thing and what stands on it come to another place. */
  function put(it, pose) {
    const at = { x: round(pose.x), y: round(pose.y, 3), z: round(pose.z), yaw: round(whole(pose.yaw), 1), ground: false }, { work } = app;
    if (it.sel.kind === 'edit') { const e = work.find(it.sel.id); Object.assign(e, at); delete e.ground_y; return; }
    const was = held?.poses || new Map(standing().map(s => [s.t.id, s.pose]));
    for (const t of carried(plan.objects, it.t.id)) if (!t.locked) work.move(t.id, wasOf(t), { ...along(was.get(t.id), was.get(it.t.id), at), ground: false });
    work.move(it.t.id, wasOf(it.t), at);
  }
  /** How far above its bottom is the point a thing is held by: models made about their middle hang lower than it. */
  const footOf = t => (t.middle ? t.size[1] / 2 - t.middle[1] : 0);
  /** The height a thing takes at a place: on the thing under it when it is one of those that stand on others, else on the floor. */
  function heightFor(it, x, z) {
    const up = it.t.item || it.t.stands === 'surface', foot = footOf(it.t);
    if (it.t.stands === 'floor' || up) {
      const under = up && standing().filter(s => s.level === level && s.state !== 'gone' && s.t.id !== it.t.id && !s.t.item && s.t.on !== it.t.id && inPolygon(x, z, outlineOf(s.t, s.pose))).sort((a, b) => topOf(b.t, b.pose) - topOf(a.t, a.pose))[0];
      return under ? topOf(under.t, under.pose) + foot : floorAt(plan, level, x, z) + (it.t.stands === 'floor' ? it.t.y - floorAt(plan, it.t.level, it.t.x, it.t.z) : foot);
    }
    return floorAt(plan, level, x, z) + foot;
  }

  // ---- the drawing ----
  function paint(g) {
    if (!plan) return;
    const lv = here(); if (!lv) return;
    const show = id => !hidden.has(id), k = plan.levels.indexOf(lv), under = plan.levels.slice(0, k).reverse().find(l => l.walls && l.y !== undefined);
    drawRooms(g, sheet, plan, lv, { room });
    if (show('below') && under) drawRooms(g, sheet, plan, under, { alpha: .22 });
    sheet.lines(g, .7);
    if (show('zones')) drawZones(g, sheet, plan, lv);
    if (show('stairs')) drawStairs(g, sheet, plan, lv);
    drawOpenings(g, sheet, plan, lv, { doors: show('links'), windows: show('windows') });
    const all = visible(), chosen = chosenThing(), names = layNames(g, sheet, plan, lv, all.filter(s => s.state !== 'gone').map(s => outlineOf(s.t, s.pose)), room);
    for (const s of all.filter(s => !s.t.item)) drawThing(g, sheet, s.t, s.pose, s.state, s.t.id === chosen?.t.id);
    for (const s of all.filter(s => s.t.item)) drawThing(g, sheet, s.t, s.pose, s.state, s.t.id === chosen?.t.id);
    for (const s of all) if (s.state === 'moved') { const a = sheet.toScreen(s.t.x, s.t.z), b = sheet.toScreen(s.pose.x, s.pose.z); g.setLineDash([4, 3]); g.strokeStyle = INK.move; g.lineWidth = 1.5; g.beginPath(); g.moveTo(...a); g.lineTo(...b); g.stroke(); g.setLineDash([]); }
    if (show('guards')) drawGuards(g, sheet, plan, lv);
    if (show('paths')) drawPaths(g, sheet, plan, lv, app.sel?.kind === 'paths' ? app.sel.id : '');
    if (show('points')) drawPoints(g, sheet, plan, lv);
    app.marks?.(g, plan, lv);
    drawNames(g, names);
    drawChoice(g, chosen); drawDraft(g);
  }
  function drawChoice(g, thing) {
    const { sel } = app;
    if (!sel) return;
    g.strokeStyle = INK.choice; g.lineWidth = 2.5; g.lineJoin = 'miter';
    if (thing) { if (thing.level !== level) return; sheet.path(g, outlineOf(thing.t, thing.pose)); g.stroke(); if (!thing.t.locked && thing.state !== 'gone') drawHandle(g, sheet, [thing.pose.x, thing.pose.z], turning ? 'turn' : 'move', thing.pose.yaw); return; }
    if (sel.kind === 'wall') {
      const w = chosenWall(); if (!w) return;
      const at = [across(w.axis, w.low, w.from), across(w.axis, w.high, w.from), across(w.axis, w.high, w.to), across(w.axis, w.low, w.to)];
      sheet.path(g, at); g.fillStyle = 'rgba(79, 214, 230, .5)'; g.fill(); g.lineWidth = 1.5; g.stroke();
      sheet.tag(g, ...sheet.toScreen(...across(w.axis, w.at, (w.from + w.to) / 2)), `${n2(w.to - w.from)} м`, { ink: INK.choice });
      return;
    }
    const it = find(sel.kind, sel.id); if (!it || (it.level || level) !== level && !it.levels?.includes(level)) return;
    if (sel.kind === 'links' || sel.kind === 'windows') { sheet.path(g, slotOf(it, plan)); g.stroke(); sheet.tag(g, ...sheet.toScreen(...across(it.axis, it.at, it.along)).map((v, i) => v - (i ? 20 : 0)), `${n2(it.width)} м`, { ink: INK.choice, size: 11 }); }
    else if (it.polygon) { sheet.path(g, it.polygon); g.stroke(); if (sel.kind === 'areas') sizes(g, it.polygon); }
    else if (it.points) { sheet.path(g, it.points, false); g.stroke(); for (const p of it.points) { const [px, py] = sheet.toScreen(...p); g.fillStyle = INK.paper; g.fillRect(px - 4, py - 4, 8, 8); } }
    else if (it.at) { const [px, py] = sheet.toScreen(it.at[0], it.at[2]); g.beginPath(); g.arc(px, py, 9, 0, 7); g.stroke(); }
  }
  /** How long the sides of a room are. */
  function sizes(g, polygon) {
    polygon.forEach((a, i) => { const b = polygon[(i + 1) % polygon.length], far = Math.hypot(b[0] - a[0], b[1] - a[1]); if (far * sheet.view.s > 44) sheet.tag(g, ...sheet.toScreen((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), n2(far), { size: 11, ink: INK.choice }); });
  }
  function drawDraft(g) {
    const { tool } = mode, line = (points, close = false) => { sheet.path(g, points, close); g.stroke(); };
    g.strokeStyle = INK.edit; g.lineWidth = 2;
    if (DRAWN.has(tool) && held?.from2) { const b = rectNow(); sheet.path(g, box4(b)); g.fillStyle = 'rgba(255, 180, 84, .2)'; g.fill(); g.stroke(); sheet.tag(g, ...sheet.toScreen((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), `${n2(b[2] - b[0])} × ${n2(b[3] - b[1])} м`, { ink: INK.edit }); }
    if (!cursor) { if (tape.length) measured(g, tape); return; }
    const [x, z] = cursor;
    if (tool === 'wall' && !held) {
      const w = hoverWall();
      if (w) { g.strokeStyle = INK.choice; line([across(w.axis, w.at, w.from), across(w.axis, w.at, w.to)]); }
      else { const cut = cutHere(); if (cut) { g.setLineDash([6, 4]); line(cut.line); g.setLineDash([]); sheet.tag(g, ...sheet.toScreen(...cut.line[0].map((v, i) => (v + cut.line[1][i]) / 2)), cut.words, { ink: INK.edit, size: 11 }); } }
    } else if (tool === 'links' || tool === 'windows') { const o = openingHere(tool); if (o) { sheet.path(g, slotOf(o, plan)); g.fillStyle = 'rgba(255, 180, 84, .6)'; g.fill(); } }
    else if (tool === 'thing' && stock) { const c = app.store.find(stock); if (c) { sheet.path(g, footprint(x, z, c.size[0], c.size[2])); g.fillStyle = 'rgba(87, 212, 144, .22)'; g.fill(); g.strokeStyle = INK.add; g.lineWidth = 1.5; g.stroke(); } }
    else if (tool === 'paths' && draft.length) { g.setLineDash([7, 5]); line([...draft, cursor]); g.setLineDash([]); sheet.tag(g, ...sheet.toScreen(x, z).map((v, i) => v - (i ? 18 : 0)), `${n2(lengthOf([...draft, cursor]))} м`, { size: 11 }); }
    if (tape.length) measured(g, tape.length === 1 && tool === 'ruler' ? [...tape, cursor] : tape);
  }
  function measured(g, [a, b]) { if (!b) return; g.strokeStyle = INK.choice; g.lineWidth = 2; sheet.path(g, [a, b], false); g.stroke(); const [px, py] = sheet.toScreen((a[0] + b[0]) / 2, (a[1] + b[1]) / 2); sheet.tag(g, px, py, `${n2(Math.hypot(b[0] - a[0], b[1] - a[1]))} м`, { ink: INK.choice }); }

  // ---- what is under the hand ----
  const reach = () => Math.max(.06, 7 / sheet.view.s);
  const hoverWall = () => (here()?.walls ? wallAt(rooms(), ...cursorFree, plan.wall, reach()) : null);
  let cursorFree = [0, 0], shift = false;
  function cutHere() {
    const r = here()?.walls && rooms().find(q => inPolygon(...cursorFree, q.polygon)); if (!r) return null;
    const b = boxOf(r.polygon), wide = b[2] - b[0] >= b[3] - b[1], axis = wide !== shift ? 'x' : 'z', at = app.snap(cursorFree[axis === 'x' ? 0 : 1]), made = split(r.polygon, axis, at, plan.wall);
    if (!made) return null;
    const k = axis === 'x' ? 1 : 0;   // the wall is shown only as long as the room is wide here
    let from = b[k], to = b[k + 2];
    for (let i = 0; i < r.polygon.length; i++) { const p = r.polygon[i], q = r.polygon[(i + 1) % r.polygon.length]; if (Math.abs(p[k] - q[k]) < 1e-4 && at > Math.min(p[1 - k], q[1 - k]) && at < Math.max(p[1 - k], q[1 - k])) { if (p[k] <= cursorFree[k]) from = Math.max(from, p[k]); else to = Math.min(to, p[k]); } }
    return { r, axis, at, made, line: [across(axis, at, from), across(axis, at, to)], words: made.slice(0, 2).map(p => `${n1(areaOf(p))} м²`).join(' + ') };
  }
  function openingHere(name) {
    const w = hoverWall(); if (!w) return null;
    const width = name === 'links' ? plan.door.width : 1.2, at = seat(rooms(), w, app.snap(cursorFree[w.axis === 'x' ? 1 : 0]), width);
    if (at === null) return null;
    const free = !inWall([...plan.links, ...plan.windows].filter(o => o.level === level), w).some(o => Math.abs(o.along - at) < (o.width + width) / 2);
    const own = w.edges.filter(e => e.from <= at && e.to >= at), pos = own.length > 1 ? round((Math.min(...own.map(e => e.at)) + Math.max(...own.map(e => e.at))) / 2, 4) : round(own[0].at - own[0].inner * plan.wall / 2, 4);
    return free ? { level, axis: w.axis, at: pos, along: at, width } : null;
  }
  function pick(p) {
    const { x, z } = p, near = reach(), show = id => !hidden.has(id);
    const thing = visible().filter(s => inPolygon(x, z, outlineOf(s.t, s.pose))).sort((a, b) => a.t.size[0] * a.t.size[2] - b.t.size[0] * b.t.size[2])[0], r = roomAt(plan, level, x, z);
    if (thing) return thing.sel;
    if (mode.things) return r ? { kind: 'areas', id: r.id } : null;
    for (const name of ['links', 'windows']) if (show(name)) { const o = plan[name].find(q => q.level === level && inPolygon(x, z, slotOf({ ...q, width: q.width + near }, { wall: plan.wall + near }))); if (o) return { kind: name, id: o.id }; }
    if (show('points')) { const o = plan.points.find(q => q.level === level && Math.hypot(q.at[0] - x, q.at[2] - z) < near * 1.4); if (o) return { kind: 'points', id: o.id }; }
    if (show('paths')) { const o = plan.paths.find(q => q.level === level && fromLine(q.points, x, z) < near); if (o) return { kind: 'paths', id: o.id }; }
    if (show('guards')) { const o = plan.guards.find(q => q.level === level && fromLine(q.points, x, z) < near); if (o) return { kind: 'guards', id: o.id }; }
    const w = here()?.walls && wallAt(rooms(), x, z, plan.wall, near * .6);
    if (w) return { kind: 'wall', area: w.edges[0].area, i: w.edges[0].i };
    if (show('stairs')) { const o = plan.stairs.find(q => q.levels?.includes(level) && inPolygon(x, z, q.polygon || [])); if (o) return { kind: 'stairs', id: o.id }; }
    if (show('zones')) { const o = plan.zones.filter(q => q.level === level && inPolygon(x, z, q.polygon)).sort((a, b) => areaOf(a.polygon) - areaOf(b.polygon))[0]; if (o) return { kind: 'zones', id: o.id }; }
    return r ? { kind: 'areas', id: r.id } : null;
  }

  // ---- the hand ----
  const rectNow = () => { const b = sorted(held.from2, held.to2); return mode.tool === 'room' ? fitted(rooms(), b, plan.wall, .35) : b; };
  function down(p, ev) {
    if (!plan || !here()) return false;
    cursorFree = [p.x, p.z]; shift = ev.shiftKey;
    const at = [app.snap(p.x), app.snap(p.z)], { tool } = mode;
    if (DRAWN.has(tool)) { held = { from2: at, to2: at }; return true; }
    if (tool === 'thing') { place(at); return true; }
    if (tool === 'ruler') { tape = tape.length === 1 ? [tape[0], at] : [at]; app.draw(); return true; }
    if (tool === 'paths') { if (!sheet.again(draft, at)) draft.push(at); app.draw(); return true; }
    if (tool === 'links' || tool === 'windows') { const o = openingHere(tool); if (o) addOpening(tool, o); else toast('Здесь не встанет: нужна свободная стена подлиннее', true); return true; }
    if (tool === 'wall') {
      const w = hoverWall();
      if (w) { app.choose({ kind: 'wall', area: w.edges[0].area, i: w.edges[0].i }); return grabWall(p); }
      const cut = cutHere(); if (cut) divide(cut.r, cut.axis, cut.at); return true;
    }
    const was = chosenThing(), grip = was && was.level === level && !was.t.locked && was.state !== 'gone' ? handleAt(sheet, [was.pose.x, was.pose.z], turning ? 'turn' : 'move', p) : '';
    const before = app.sel;
    if (!grip) {
      const vertex = before?.kind === 'paths' && find('paths', before.id)?.points.findIndex(q => Math.hypot(q[0] - p.x, q[1] - p.z) < reach() * 1.3);
      if (vertex >= 0 && vertex !== false) { held = { path: before.id, vertex, from: p }; return true; }
      app.choose(pick(p)); if (app.sel?.kind === 'areas') room = app.sel.id;
    }
    const { sel } = app, it = chosenThing();
    if (it && !it.t.locked && it.state !== 'gone') { held = { thing: it, grip: grip || 'free', from: p, pose: { ...it.pose }, poses: new Map(standing().map(s => [s.t.id, s.pose])) }; return true; }
    if (sel?.kind === 'links' || sel?.kind === 'windows') { const o = find(sel.kind, sel.id), w = wallHolding(o); if (w) { held = { opening: sel, o, w, from: p }; return true; } }
    if (sel?.kind === 'wall' && before?.kind === 'wall' && before.area === sel.area && before.i === sel.i) return grabWall(p);
    if ((sel?.kind === 'zones' || sel?.kind === 'stairs') && before?.kind === sel.kind && before.id === sel.id) { held = { whole: sel, record: find(sel.kind, sel.id), from: p }; return true; }
    return false;
  }
  function grabWall(p) { const w = chosenWall(); if (!w) return false; held = { wall: w, from: p, limits: room4(rooms(), w, plan.wall), was: { areas: rooms(), links: plan.links.filter(o => o.level === level), windows: plan.windows.filter(o => o.level === level) } }; return true; }
  const wallHolding = o => { const w = wallAt(rooms(), ...across(o.axis, o.at, o.along), plan.wall, .3); return w?.axis === o.axis ? w : null; };

  function drag(p, ev) {
    if (!held) return;
    cursorFree = [p.x, p.z];
    if (held.from2) { held.to2 = [app.snap(p.x), app.snap(p.z)]; app.draw(); return; }
    if (!held.moved) { if (Math.hypot(p.px - held.from.px, p.py - held.from.py) < 4) return; held.moved = true; app.work.hold(); }
    const dx = p.x - held.from.x, dz = p.z - held.from.z, snap = v => (ev.altKey ? round(v, 3) : app.snap(v));
    if (held.thing) {
      const pose = { ...held.pose };
      if (held.grip === 'turn') { const a = Math.atan2(p.x - pose.x, p.z - pose.z) * 180 / Math.PI; pose.yaw = ev.altKey ? round(a, 1) : Math.round(a / 15) * 15; }
      else { if (held.grip !== 'z') pose.x = snap(pose.x + dx); if (held.grip !== 'x') pose.z = snap(pose.z + dz); pose.y = heightFor(held.thing, pose.x, pose.z); }
      put(held.thing, pose);
    } else if (held.wall) {
      const { wall: w, limits, was } = held, by = Math.min(limits[1], Math.max(limits[0], snap(w.at + (w.axis === 'x' ? dx : dz)) - w.at)), got = movedWall(was.areas, was.links, was.windows, w, by);
      for (const [name, rows] of Object.entries(got)) for (const [id, fields] of Object.entries(rows)) patch(name, id, fields);
    } else if (held.opening) {
      const { o, w } = held, at = seat(rooms(), w, snap(o.along + (o.axis === 'x' ? dz : dx)), o.width);
      if (at !== null) patch(held.opening.kind, o.id, { along: at });
    } else if (held.path) { const points = find('paths', held.path).points.map(q => [...q]); points[held.vertex] = [snap(p.x), snap(p.z)]; patch('paths', held.path, { points }); }
    else if (held.whole) {
      const { record: r, whole: sel } = held, mx = snap(dx), mz = snap(dz), by = q => [round(q[0] + mx, 3), round(q[1] + mz, 3)];
      patch(sel.kind, r.id, { ...(r.polygon ? { polygon: r.polygon.map(by) } : {}), ...(r.path ? { path: r.path.map(([x, y, z]) => [round(x + mx, 3), y, round(z + mz, 3)]) } : {}) });
    }
    now(); app.show(); app.draw();
  }
  function up() {
    const was = held; held = null;
    if (was?.from2) { const b = sorted(was.from2, was.to2); if (b[2] - b[0] > .15 && b[3] - b[1] > .15) drawn(mode.tool, mode.tool === 'room' ? fitted(rooms(), b, plan.wall, .35) : b, was); app.draw(); return; }
    if (!was?.moved) return;
    if (was.wall || was.opening) rejoin();
    app.work.settle(); app.changed();
  }
  /** Doors and windows are told anew what they lead to: after a wall has moved or a room has been cut. */
  function rejoin(gone = []) {
    now();
    for (const o of plan.links) if (o.level === level) { const [a, b] = between(plan, o), was = o.between || ['', '']; const both = [a || (gone.includes(was[0]) ? '' : was[0]), b || (gone.includes(was[1]) ? '' : was[1])], same = both[0] === was[1] && both[1] === was[0] || both[0] === was[0] && both[1] === was[1]; if (!same) patch('links', o.id, { between: both }); }
    for (const o of plan.windows) if (o.level === level) { const area = roomOf(between(plan, o)); if (area && area !== o.area) patch('windows', o.id, { area }); }
    now();
  }

  /** The room of this floor among the two an opening looks into: a window belongs to it and not to the yard. */
  const roomOf = both => both.find(id => find('areas', id)?.level === level) || '';

  function drawn(tool, b, was) {
    if (tool === 'zones') change(() => { app.sel = { kind: 'zones', id: make('zones', 'Z', { level, name: ZONES[zone], kind: zone, polygon: box4(b) }) }; });
    else if (tool === 'room') {
      if (Math.min(b[2] - b[0], b[3] - b[1]) < .6) { toast('Комната меньше 60 см не нужна никому: растяни шире', true); return; }
      const other = rooms().find(r => crosses(b, boxOf(r.polygon)) && (!straight(r.polygon) || r.polygon.length === 4 || split2(b, r.polygon)));
      if (other) { toast(`Здесь уже «${other.name}»: чтобы разделить её, возьми «Стены»`, true); return; }
      change(() => { const id = make('areas', `${level}-`, { level, name: `Комната ${rooms().length + 1}`, polygon: box4(b), y: here().y ?? 0 }); app.sel = { kind: 'areas', id }; room = id; });
    } else if (tool === 'stairs') {
      const upper = plan.levels.filter(l => l.walls && l.y > (here().y ?? 0)).sort((x, y) => x.y - y.y)[0];
      if (!upper) { toast('Над этим этажом другого нет: сначала добавь этаж', true); return; }
      const [w, d] = [b[2] - b[0], b[3] - b[1]], x = w > d, y0 = here().y ?? 0, mid = x ? (b[1] + b[3]) / 2 : (b[0] + b[2]) / 2, forward = x ? was.to2[0] >= was.from2[0] : was.to2[1] >= was.from2[1], ends = x ? [b[0], b[2]] : [b[1], b[3]];
      if (!forward) ends.reverse();
      const at = v => (x ? [v, mid] : [mid, v]), path = [[at(ends[0])[0], y0, at(ends[0])[1]], [at(ends[1])[0], upper.y, at(ends[1])[1]]], low = roomAt(plan, level, ...at(ends[0])), high = roomAt(plan, upper.id, ...at(ends[1]));
      change(() => { app.sel = { kind: 'stairs', id: make('stairs', 'ST', { name: `Лестница на ${upper.name.toLowerCase()}`, kind: 'straight', levels: [level, upper.id], between: [low?.id || '', high?.id || ''], polygon: box4(b), width: round(Math.min(w, d), 3), rise: round(upper.y - y0, 3), path }) }; });
    }
  }
  const split2 = (b, polygon) => { for (let i = 1; i < 12; i++) for (let j = 1; j < 12; j++) if (inPolygon(b[0] + (b[2] - b[0]) * i / 12, b[1] + (b[3] - b[1]) * j / 12, polygon)) return true; return false; };

  function addOpening(name, o) {
    change(() => {
      const both = between(plan, o);
      const id = name === 'links' ? make('links', 'D', { ...o, kind: 'door', between: both, height: plan.door.height, sill: 0, hinge: 'low', swing: 1 }) : make('windows', 'W', { ...o, area: roomOf(both), height: 1.2, sill: .9, pass: false });
      app.sel = { kind: name, id };
    });
  }
  function divide(r, axis, at) {
    const made = split(r.polygon, axis, at, plan.wall);
    if (!made) { toast('Здесь стена не разделит комнату: оставь по 60 см с каждой стороны', true); return; }
    change(() => { patch('areas', r.id, { polygon: made[0] }); for (const polygon of made.slice(1)) { const id = make('areas', `${level}-`, { level, name: `${r.name}, часть`, polygon, y: r.y ?? here().y ?? 0, ...(r.height ? { height: r.height } : {}) }); app.sel = { kind: 'areas', id }; room = id; } rejoin([r.id]); });
  }
  function unite(w) {
    const [a, b] = [...new Set(w.edges.map(e => e.area))].map(id => find('areas', id)), polygon = a && b && joined(a.polygon, b.polygon, plan.wall);
    if (!polygon) return;
    const [keep_, gone] = areaOf(a.polygon) >= areaOf(b.polygon) ? [a, b] : [b, a];
    change(() => {
      for (const name of ['links', 'windows']) for (const o of inWall(plan[name].filter(q => q.level === level), w)) if (name === 'windows' || (o.between || []).every(id => id === a.id || id === b.id)) drop(name, o.id);
      patch('areas', keep_.id, { polygon }); drop('areas', gone.id); app.sel = { kind: 'areas', id: keep_.id }; room = keep_.id; rejoin([gone.id]);
    });
  }
  function place([x, z]) {
    const c = app.store.find(stock);
    if (!c) { toast('Сначала выбери вещь в списке справа'); return; }
    app.change(work => { app.sel = { kind: 'edit', id: work.add({ op: 'place', prefab: c.id, name: c.title || c.name, x, z, y: restAt(x, z, c.floor), yaw: 0, ground: false, centre: true, size: c.size }).id }; });
  }
  /** On what height a new thing stands: on the thing under it, unless its kind stands on the floor. */
  const restAt = (x, z, floor = false) => round(floor ? floorAt(plan, level, x, z) : heightFor({ t: { id: '', item: false, stands: 'surface' } }, x, z), 3);
  function finish() { const at = draft; draft = []; if (at.length > 1) change(() => { app.sel = { kind: 'paths', id: make('paths', 'WAY', { level, name: 'Новый путь', kind: 'ordinary', width: .8, points: at }) }; }); app.draw(); }

  function takeAway() {
    const { sel } = app;
    if (!sel) return false;
    if (sel.kind === 'edit') { app.change(work => work.drop(sel.id)); app.choose(null); return true; }
    if (sel.kind === 'thing') { const t = find('objects', sel.id); if (t?.locked) { toast(t.locked, true); return true; } app.change(work => { for (const c of carried(plan.objects, sel.id)) if (!c.locked && !work.moveOf(c.id)) work.move(c.id, wasOf(c), { ...wasOf(c), y: round(floorAt(plan, c.level, c.x, c.z) + footOf(c), 3), ground: false }); work.remove(sel.id); }); return true; }
    if (sel.kind === 'wall') { const w = chosenWall(); if (w && !w.outer) unite(w); return true; }
    if (sel.kind === 'areas') { const r = find('areas', sel.id); change(() => { for (const o of plan.windows) if (o.area === r.id) drop('windows', o.id); for (const o of plan.links) if (o.level === r.level && o.between?.includes(r.id)) drop('links', o.id); drop('areas', r.id); }); room = ''; app.choose(null); return true; }
    change(() => drop(sel.kind, sel.id)); app.choose(null); return true;
  }
  function key(ev) {
    if (!plan) return false;
    const it = chosenThing(), step = mode.step || .05, by = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] }[ev.key];
    if (by && it && !it.t.locked) { app.change(() => put(it, { ...it.pose, x: it.pose.x + by[0], z: it.pose.z + by[1], y: heightFor(it, it.pose.x + by[0], it.pose.z + by[1]) })); return true; }
    if (ev.code === 'KeyR' && it && !it.t.locked) { turnBy(it, ev.shiftKey ? -15 : 15); return true; }
    if (ev.key === 'Enter' && draft.length) { finish(); return true; }
    if (ev.key === 'Escape') { if (draft.length) draft = []; else if (tape.length) tape = []; else if (mode.tool !== 'select') app.tool('select'); else { room = ''; app.choose(null); } app.draw(); return true; }
    if (ev.key === 'Delete' || ev.key === 'Backspace') { if (draft.length) { draft.pop(); app.draw(); return true; } return takeAway(); }
    return false;
  }
  const turnBy = (it, by) => app.change(() => put(it, { ...it.pose, yaw: it.pose.yaw + by }));

  // ---- the panels ----
  const pickLevel = id => { level = id; room = ''; app.sel = null; app.keep('level', { ...(app.kept.level || {}), [base.house]: id }); mode.fit(); app.show(); app.draw(); };
  const pickRoom = id => { room = id; app.sel = id ? { kind: 'areas', id } : null; if (id) { const b = boxOf(find('areas', id).polygon); sheet.show([b[0] - .5, b[1] - .5, b[2] + .5, b[3] + .5]); } else mode.fit(); app.show(); app.draw(); };

  function head() {
    const all = app.houses || [];
    return el('div', { class: 'wp-house' }, backButton('К карте района', { on: () => app.go('district') }),
      all.length > 1 ? el('label', { class: 'wp-map' }, el('span', {}, 'Дом'), choice('Дом', all.map(h => [h.house, h.title]), base?.house, id => load(id))) : el('h2', {}, `План дома: ${base?.title || app.houseTitle?.() || ''}`));
  }
  function floors() {
    if (!plan) return null;
    const names = rooms(), tiles = el('div', { class: 'wp-tiles', role: 'group', 'aria-label': 'Комнаты' }, el.action({ 'aria-pressed': String(!room), on: () => pickRoom('') }, 'Весь план'), names.map(r => el.action({ 'aria-pressed': String(room === r.id), 'data-id': r.id, on: () => pickRoom(r.id) }, r.name, el('small', {}, r.id))));
    return el('div', { class: 'k-panel wp-floors' }, el('span', {}, 'Этаж'), slides(el('div', { class: 'wp-tiles is-floors', role: 'group', 'aria-label': 'Этажи' }, plan.levels.map(l => el.action({ 'aria-pressed': String(l.id === level), 'data-id': l.id, on: () => pickLevel(l.id) }, l.name)),
      el.action({ class: 'is-more', title: 'Добавить этаж', 'aria-label': 'Добавить этаж', on: addLevel }, icon('plus', 16))), 'Этажи'), el('span', {}, 'Комнаты'), slides(tiles, 'Комнаты'));
  }
  async function addLevel() {
    const inner = plan.levels.filter(l => l.walls && l.y !== undefined), top = inner.at(-1), low = inner[0];
    const said = top ? await question('Какой этаж добавить', 'Новый этаж повторит очертания соседнего: одна комната во всю ширину, дальше стены ставятся мышью.', [['up', 'Сверху', 'is-yes', 'up'], ['down', 'Снизу', '', 'down']]) : 'up';
    if (!said) return;
    change(() => {
      const near = said === 'up' ? top : low, high = near?.height || 2.7, y = near ? (said === 'up' ? near.y + high + plan.slab : near.y - high - plan.slab) : 0, id = make('levels', 'L', { name: near ? said === 'up' ? 'Новый этаж' : 'Новый подвал' : 'Первый этаж', y: round(y, 3), height: high, walls: true });
      const shape = near && roomsOf(plan, near.id).length ? boxOf(roomsOf(plan, near.id).flatMap(r => r.polygon)) : [0, 0, 8, 6];
      make('areas', `${id}-`, { level: id, name: 'Комната 1', y: round(y, 3), height: high, polygon: box4(shape) }); level = id; room = '';
    });
    mode.fit();
  }

  function left() {
    if (!plan) return null;
    const has = name => (plan[name] || []).filter(r => r.level === level || r.levels?.includes(level)).length, on = onFloor(), counts = { things: on.filter(s => !s.t.item).length, items: on.filter(s => s.t.item).length, below: '' };
    return [el('div', { class: 'wp-head' }, el('h2', {}, 'Слои')), el('ul', { class: 'wp-layers' }, LAYERS.map(([id, words, c]) => [id, words, c, counts[id] ?? has(id)]).filter(l => l[3] !== 0).map(([id, words, c, n]) => el('li', {}, el.toggle({ class: 'wp-layer' },
      el.check({ checked: !hidden.has(id), 'aria-label': words, on: { change: ev => { if (ev.target.checked) hidden.delete(id); else hidden.add(id); app.keep('houseHidden', [...hidden]); app.draw(); } } }), el('i', { style: `background:${c}` }), el('span', {}, words), el('small', {}, String(n))))))];
  }
  function strip() {
    const { tool } = mode, it = chosenThing();
    return [el('label', { class: 'is-snap' }, 'Привязка', choice('Шаг привязки', [[0, 'нет'], [.01, '1 см'], [.05, '5 см'], [.1, '10 см'], [.25, '25 см'], [.5, '50 см']], mode.step, v => { mode.step = Number(v); app.keep('houseStep', mode.step); app.show(); })),
      it && tool === 'select' ? segmented('Что делает ручка', [['move', 'Сдвиг', 'move'], ['turn', 'Поворот', 'turn']], turning ? 'turn' : 'move', v => { turning = v === 'turn'; app.draw(); }) : null,
      tool === 'zones' ? el('label', {}, 'Зона', choice('Вид зоны', Object.entries(ZONES), zone, v => { zone = v; })) : null,
      tick('Сетка', sheet.grid, on => { sheet.grid = on; app.draw(); }), button('Весь этаж', { class: 'is-small', on: () => { room = ''; mode.fit(); app.show(); } }, 'full')];
  }

  function right() {
    if (!plan) return null;
    return [mode.tool === 'thing' ? shop() : chosenPart(), app.houseParts?.() || null, thingsPart(), materialsPart(base.materials, level), changesPart()];
  }
  const field = (name, r, key_, label, extra = {}) => number(label, r[key_] ?? 0, v => change(() => patch(name, r.id, { [key_]: v })), { step: .05, ...extra });
  const naming = (name, r, label = 'Название') => el('label', { class: 'wp-num' }, el('span', {}, label), el.textBox({ maxlength: 160, value: r.name || '', 'aria-label': label, on: { change: ev => change(() => patch(name, r.id, { name: ev.target.value.trim() || r.id })) } }));
  const kinds = (name, r, all) => el('label', { class: 'wp-num' }, el('span', {}, 'Вид'), choice('Вид', Object.entries(all[r.kind] ? all : { [r.kind || '']: r.kind || 'не указан', ...all }), r.kind || '', v => change(() => patch(name, r.id, { kind: v }))));
  const noted = (name, r, key_ = 'note', hint = 'Заметка: увидят и агенты') => el.textArea({ rows: 2, class: 'wp-words', placeholder: hint, 'aria-label': hint, value: r[key_] || '', on: { change: ev => change(() => patch(name, r.id, { [key_]: ev.target.value.trim() })) } });
  const origin = (name, r) => { const own = base.plan[name]?.find(q => q.id === r.id), over = app.work.changes[name]?.[r.id]; return !own ? 'Нарисовано здесь' : over ? 'Изменено здесь' : 'По плану проекта'; };
  const back = (name, r) => (base.plan[name]?.some(q => q.id === r.id) && app.work.changes[name]?.[r.id] ? button('Вернуть, как было', { class: 'is-small', on: () => change(() => app.work.forget(name, r.id)) }, 'undo') : null);
  const title = r => (r ? r.name || r.id : 'улица'), roomName = id => title(find('areas', id)) || id || 'улица', leads = o => (o.between || []).map(id => (find('areas', id) ? find('areas', id).name : id ? 'улица' : 'снаружи')).join(' — ');

  const box = (words, kind, ...body) => el('section', { class: 'wp-chosen' }, el('h2', {}, words), kind ? el('p', { class: 'wp-kind' }, kind) : null, body);
  function chosenPart() {
    const { sel } = app, it = chosenThing();
    if (it) return thingPart(it);
    if (sel?.kind === 'wall') { const w = chosenWall(); if (w) return wallPart(w); }
    const r = sel && find(sel.kind, sel.id);
    if (!r) return floorPart();
    const cut = button('Удалить', { class: 'is-small', on: takeAway }, 'trash');
    if (sel.kind === 'areas') {
      const b = boxOf(r.polygon), inside = onFloor().filter(s => inPolygon(s.pose.x, s.pose.z, r.polygon)).length;
      return box(r.name, `Комната · ${origin('areas', r)}`, naming('areas', r), numbers(field('areas', r, 'height', 'Высота потолка', { min: .2, max: 100, unit: 'м' }), field('areas', { ...r, y: r.y ?? here().y ?? 0 }, 'y', 'Уровень пола', { min: -100, unit: 'м' })),
        facts([['Площадь', `${n1(areaOf(r.polygon))} м²`], ['Размер', `${n2(b[2] - b[0])} × ${n2(b[3] - b[1])} м`], ['Вещей', String(inside)], ['Двери', plan.links.filter(o => o.between?.includes(r.id)).map(o => roomName(o.between.find(id => id !== r.id))).join(', ')]]),
        noted('areas', r, 'about', 'Для чего эта комната'), el('div', { class: 'wp-does' }, here().walls ? button('Разделить стеной', { class: 'is-small', on: () => app.tool('wall') }, 'bricks') : null, back('areas', r), cut));
    }
    if (sel.kind === 'links') return box(LINKS[r.kind] || 'Проход', `${leads(r)} · ${origin('links', r)}`, kinds('links', r, LINKS), numbers(field('links', r, 'width', 'Ширина', { min: .1, max: 20, unit: 'м' }), field('links', r, 'height', 'Высота', { min: .1, max: 20, unit: 'м' }), field('links', r, 'sill', 'Порог', { min: -5, max: 10, unit: 'м' })),
      ['door', 'gate'].includes(r.kind) ? el('div', { class: 'wp-does' }, button('Петли с другой стороны', { class: 'is-small', on: () => change(() => patch('links', r.id, { hinge: r.hinge === 'high' ? 'low' : 'high' })) }, 'swap'), button('Открывать в другую сторону', { class: 'is-small', on: () => change(() => patch('links', r.id, { swing: -(r.swing || 1) })) }, 'turn')) : null,
      noted('links', r), el('div', { class: 'wp-does' }, back('links', r), cut));
    if (sel.kind === 'windows') return box('Окно', `${roomName(r.area)} · ${origin('windows', r)}`, numbers(field('windows', r, 'width', 'Ширина', { min: .1, max: 20, unit: 'м' }), field('windows', r, 'height', 'Высота', { min: .1, max: 20, unit: 'м' }), field('windows', r, 'sill', 'От пола', { min: 0, max: 20, unit: 'м' })),
      tick('В него можно пролезть', Boolean(r.pass), on => change(() => patch('windows', r.id, { pass: on }))), el('div', { class: 'wp-does' }, back('windows', r), cut));
    if (sel.kind === 'stairs') return box(r.name || 'Лестница', `${r.levels.map(id => levelOf(plan, id)?.name || id).join(' → ')} · ${origin('stairs', r)}`, naming('stairs', r), numbers(field('stairs', r, 'width', 'Ширина марша', { min: .2, max: 20, unit: 'м' })), facts([['Подъём', `${n2(Math.abs(r.path.at(-1)[1] - r.path[0][1]))} м`], ['Соединяет', leads(r)]]), noted('stairs', r), el('div', { class: 'wp-does' }, back('stairs', r), cut));
    if (sel.kind === 'paths') return box(r.name || r.id, `Путь · ${origin('paths', r)}`, naming('paths', r), kinds('paths', r, PATHS), numbers(field('paths', r, 'width', 'Ширина', { min: .05, max: 20, unit: 'м' })), facts([['Длина', `${n1(lengthOf(r.points))} м`]]), noted('paths', r), el('div', { class: 'wp-does' }, back('paths', r), cut));
    if (sel.kind === 'zones') return box(r.name || r.id, `Зона · ${origin('zones', r)}`, naming('zones', r), kinds('zones', r, ZONES), numbers(field('zones', r, 'height', 'Высота', { min: 0, max: 100, unit: 'м' })), noted('zones', r), el('div', { class: 'wp-does' }, back('zones', r), cut));
    return box(r.name || (r.kind === 'fence' ? 'Забор' : 'Перила'), origin(sel.kind, r), r.points ? numbers(field(sel.kind, r, 'height', 'Высота', { min: .05, max: 20, unit: 'м' })) : null, facts([r.points && ['Длина', `${n1(lengthOf(r.points))} м`], r.at && ['Место', `x ${n2(r.at[0])}, z ${n2(r.at[2])}`]]), el('div', { class: 'wp-does' }, back(sel.kind, r), cut));
  }
  function floorPart() {
    const l = here(), names = rooms();
    if (!l) return box('В плане пока нет этажей', '', el('div', { class: 'wp-does' }, button('Добавить этаж', { class: 'is-yes', on: addLevel }, 'plus')));
    const own = !base.plan.levels.some(q => q.id === l.id);
    return box(l.name, `Этаж · ${origin('levels', l)}`, naming('levels', l), l.y === undefined ? null : numbers(field('levels', l, 'y', 'Уровень пола', { min: -500, max: 2000, unit: 'м' }), l.walls ? field('levels', l, 'height', 'Высота', { min: 1, max: 100, unit: 'м' }) : null),
      facts([['Комнат', String(names.length)], ['Площадь', `${n1(names.reduce((s, r) => s + areaOf(r.polygon), 0))} м²`]]), own ? el('div', { class: 'wp-does' }, button('Удалить этаж', { class: 'is-small', on: () => { const id = l.id; change(() => { for (const name of ['areas', 'links', 'windows', 'guards', 'paths', 'zones']) for (const r of plan[name]) if (r.level === id) drop(name, r.id); for (const r of plan.stairs) if (r.levels.includes(id)) drop('stairs', r.id); drop('levels', id); level = ''; }); mode.fit(); } }, 'trash')) : null);
  }
  function wallPart(w) {
    const both = [...new Set(w.edges.map(e => e.area))].map(id => find('areas', id)), two = both.length === 2 && !w.outer && joined(both[0].polygon, both[1].polygon, plan.wall), held_ = inWall([...plan.links, ...plan.windows].filter(o => o.level === level), w).length;
    const shift_ = v => { const [lo, hi] = room4(rooms(), w, plan.wall), by = Math.min(hi, Math.max(lo, v - w.at)), got = movedWall(rooms(), plan.links.filter(o => o.level === level), plan.windows.filter(o => o.level === level), w, by); change(() => { for (const [name, rows] of Object.entries(got)) for (const [id, f] of Object.entries(rows)) patch(name, id, f); rejoin(); }); };
    return box(w.outer ? 'Наружная стена' : 'Стена', both.map(r => r.name).join(' — '), numbers(number(w.axis === 'x' ? 'X' : 'Z', w.at, shift_, { step: mode.step || .05, unit: 'м' })), facts([['Длина', `${n2(w.to - w.from)} м`], ['Толщина', `${n2(w.high - w.low)} м`], ['Дверей и окон', String(held_)]]),
      el.note({}, 'Потяни стену: комнаты по обе стороны, двери и окна в ней пойдут следом.'), two ? el('div', { class: 'wp-does' }, button('Убрать стену', { class: 'is-small', title: 'Две комнаты станут одной', on: () => unite(w) }, 'trash')) : null);
  }
  function thingPart(it) {
    const { t, pose, state } = it, e = it.sel.kind === 'edit' ? app.work.find(it.sel.id) : app.work.moveOf(t.id), told = e && app.told(e.id), free = !t.locked && state !== 'gone', set = how => app.change(() => put(it, { ...it.pose, ...how })), top = carried(plan.objects, t.id);
    const at = roomAt(plan, it.level, pose.x, pose.z), removed = state === 'gone' && app.work.edits.find(x => x.op === 'remove' && x.target === t.id);
    return box(t.name, [state === 'new' ? 'Поставлена здесь' : state === 'moved' ? 'будет сдвинута' : state === 'gone' ? 'будет убрана' : t.scene ? 'Стоит в сцене' : 'По плану проекта', at?.name].filter(Boolean).join(' · '),
      free ? numbers(number('X', pose.x, v => set({ x: v }), { step: mode.step || .05 }), number('Z', pose.z, v => set({ z: v }), { step: mode.step || .05 }), number('Высота', pose.y, v => set({ y: v }), { step: .05 }), number('Поворот', pose.yaw, v => set({ yaw: v }), { step: 15, digits: 1, min: -360, max: 720, unit: '°' })) : null,
      facts([['Размер', `${n2(t.size[0])} × ${n2(t.size[2])} м, высота ${n2(t.size[1])}`], t.under && ['Под ней свободно', `${n2(t.under)} м`], t.on && ['Стоит на', title(find('objects', t.on))], top.length && ['На ней', top.map(c => c.name).join(', ')], t.scene_name && ['В сцене', t.scene_name]]),
      t.locked && state !== 'new' ? el('p', { class: 'wp-warn' }, icon('lock', 16), t.locked) : null,
      t.seen === 'absent' ? el('p', { class: 'wp-warn' }, icon('warn', 16), 'В последней выгрузке сцены этой вещи нет.') : t.seen === 'unsure' ? el('p', { class: 'wp-warn' }, icon('warn', 16), 'В выгрузке она другого размера: место взято из плана проекта.') : null, t.note ? el('p', { class: 'wp-about' }, t.note) : null,
      e ? el.textArea({ rows: 2, class: 'wp-words', placeholder: 'Что и зачем: увидят и агенты', 'aria-label': 'Заметка к правке', value: e.note || '', on: { change: ev => app.change(() => { const v = ev.target.value.trim().slice(0, 500); if (v) e.note = v; else delete e.note; }) } }) : null,
      told ? el('p', { class: told.status === 'applied' ? 'wp-ok' : 'k-bad' }, `${told.status === 'applied' ? 'Встало в сцену' : 'Не встало в сцену'}${told.message ? `: ${told.message}` : ''}`) : null,
      el('div', { class: 'wp-does' }, free ? button('15°', { class: 'is-small', title: 'Повернуть (R)', on: () => turnBy(it, 15) }, 'turn') : null, state === 'moved' || removed ? button('Вернуть на место', { class: 'is-small', on: () => app.change(work => work.dropFor(t.id)) }, 'undo') : null, free ? button(state === 'new' ? 'Удалить' : 'Убрать из сцены', { class: 'is-small', on: takeAway }, 'trash') : null));
  }
  const goods = app.store.shelf({ label: 'Какую вещь поставить', pick: r => { stock = r.id; app.show(); } });
  const shop = () => goods.view(stock);
  function thingsPart() {
    const at = room && find('areas', room), on = onFloor(), all = on.filter(s => !at || inPolygon(s.pose.x, s.pose.z, at.polygon)).sort((a, b) => a.t.name.localeCompare(b.t.name, 'ru')), box = el('div', {}), fill = () => {
      const q = search.trim().toLowerCase();
      if (!at && !q && rooms().length > 1) {   // the whole floor: by rooms, a room opens its own things
        const by = rooms().map(r => [r, on.filter(s => inPolygon(s.pose.x, s.pose.z, r.polygon))]).filter(([, held_]) => held_.length), out = on.filter(s => !rooms().some(r => inPolygon(s.pose.x, s.pose.z, r.polygon)));
        box.replaceChildren(list([...by.map(([r, held_]) => row(`${r.id} ${r.name}`, `${count(held_.length, 'вещь', 'вещи', 'вещей')} · ${alike(held_.map(s => s.t.name))}`, () => pickRoom(r.id), { id: r.id })), ...out.map(one)], 'На этом этаже вещей нет.'));
        return;
      }
      box.replaceChildren(list(all.filter(s => !q || s.t.name.toLowerCase().includes(q)).map(one), at ? 'В этой комнате вещей нет.' : q ? 'Такой вещи на этаже нет.' : 'На этом этаже вещей нет.'));
    };
    const marks = { moved: 'move', new: 'plus', gone: 'trash' }, one = s => row(s.t.name, [at ? '' : roomAt(plan, level, s.pose.x, s.pose.z)?.name, `${n2(s.t.size[0])} × ${n2(s.t.size[2])} м`].filter(Boolean).join(' · '), () => { app.choose(s.sel); const b = boxOf(outlineOf(s.t, s.pose)); sheet.show([b[0] - 1.5, b[1] - 1.5, b[2] + 1.5, b[3] + 1.5], { most: Math.max(70, sheet.view.s) }); },
        { chosen: app.chosen(s.sel.kind, s.sel.id), sign: marks[s.state] || (s.t.locked ? 'lock' : ''), id: s.t.id });
    fill();
    return part(at ? `Вещи: ${at.name}` : 'Вещи по комнатам', all.length, [all.length > 8 ? el.search({ class: 'k-input', placeholder: 'Найти вещь', value: search, on: { input: ev => { search = ev.target.value; fill(); } } }) : null, el('div', { class: 'wp-stock' }, box)], { name: 'house-things' });
  }
  const NAMES = { levels: 'Этаж', areas: 'Комната', links: 'Дверь', windows: 'Окно', stairs: 'Лестница', guards: 'Перила', paths: 'Путь', zones: 'Зона', points: 'Место', bodies: 'Тело', blocks: 'Блок' };
  function changesPart() {
    const rows = Object.entries(app.work.changes).flatMap(([name, all]) => Object.entries(all).map(([id, v]) => { const own = base.plan[name]?.find(r => r.id === id), r = find(name, id), what = `${NAMES[name]}: ${r?.name || own?.name || (r ? leads(r) || id : own ? leads(own) || id : id)}`;
      return row(what, v === null ? 'убрано' : own ? 'изменено' : r ? 'новое' : 'в плане проекта этого больше нет', () => { if (!r) return; if (r.level && r.level !== level) level = r.level; app.choose({ kind: name, id }); const p = r.polygon || r.points || (r.axis ? [across(r.axis, r.at, r.along)] : null); if (p) { const b = boxOf(p); sheet.show([b[0] - 1, b[1] - 1, b[2] + 1, b[3] + 1], { most: Math.max(60, sheet.view.s) }); } },
        { chosen: app.chosen(name, id), side: away(what, () => change(() => app.work.forget(name, id))) }); }));
    const things = app.work.edits.filter(e => plan.objects.some(o => o.id === e.target));
    return part('Изменения плана', rows.length, [list(rows, 'Стены, двери и комнаты стоят, как в проекте.'), things.length ? el.note({}, `Вещей сдвинуто или убрано: ${things.length}. Они уйдут в движок правками.`) : null], { name: 'house-changes', open: rows.length > 0 });
  }

  /** A house nobody has measured: one floor with one room as wide as the house, saved at once so that it has a place to grow. */
  async function start(h) {
    const [x0, z0, x1, z1] = h.box.map(v => round(v, 2)), wall = .2, y = round(h.base === undefined ? 0 : app.ground((x0 + x1) / 2, (z0 + z1) / 2) ?? 0, 2);
    const changes = { levels: { L1: { name: 'Первый этаж', y, height: 2.7, walls: true, from: 'owner' } }, areas: { 'L1-1': { level: 'L1', name: 'Комната 1', y, height: 2.7, polygon: box4([x0 + wall, z0 + wall, x1 - wall, z1 - wall]), from: 'owner' } } };
    try { await app.act('house_save', { house: h.group, title: h.group, changes, base: '' }); } catch (e) { toast(e.message, true); return; }
    app.wantHouse = h.group; if (app.mode !== mode) app.go('house'); await app.loadHouses();
  }

  const mode = {
    id: 'house', title: 'Редактор дома', clear: true, rail: RAIL, tool: 'select', step: app.kept.houseStep ?? .05,
    paint, down, drag, up, key, left, right, strip, head, floors, load, pickLevel, pickRoom, takeAway, restAt, visible,
    things: false,   // «Наполнение»: only things are taken by the hand, the walls stay
    get room() { return room; }, tell: (name, id, fields) => change(() => patch(name, id, fields)), thingPart: () => { const it = plan && chosenThing(); return it ? thingPart(it) : null; },
    get plan() { return now(); }, get level() { return level; }, get house() { return base?.house || ''; }, get base() { return base; }, standing, sampleOf,
    hint: () => busy || (plan ? HINTS[mode.tool] || '' : ''),
    begin() { draft = []; tape = []; held = null; cursor = null; },
    hover(p, ev) {
      cursorFree = [p.x, p.z]; shift = ev.shiftKey; cursor = [app.snap(p.x), app.snap(p.z)];
      if (CROSS.has(mode.tool)) app.draw();
      const w = plan && mode.tool === 'wall' && hoverWall();
      sheet.canvas.style.cursor = w ? w.axis === 'x' ? 'ew-resize' : 'ns-resize' : CROSS.has(mode.tool) ? 'crosshair' : '';
    },
    leave() { cursor = null; app.draw(); },
    twice(p) { if (draft.length) { finish(); return; } if (mode.tool === 'select' && app.sel?.kind === 'areas') pickRoom(app.sel.id); else if (app.sel?.kind === 'paths') addVertex(p); },
    wheel(ev) { const it = ev.altKey && chosenThing(); if (!it || it.t.locked) return false; turnBy(it, ev.deltaY > 0 ? 15 : -15); return true; },
    heightAt: (x, z) => (plan ? floorAt(plan, level, x, z) : null),
    corner: () => { const l = plan && here(); return l ? `${l.name}${l.y === undefined ? '' : ` · пол ${n2(l.y)} м`}` : ''; },
    changed() { now(); },
    fit() { const r = plan && rooms(); if (r?.length) sheet.show(boxOf(r.flatMap(q => q.polygon)), { whole: true, edge: 60 }); },
    in() { const want = app.wantHouse || base?.house || app.kept.house, has = id => app.houses?.some(h => h.house === id); app.wantHouse = ''; if (!base || want && want !== base.house) load(has(want) ? want : app.houses?.[0]?.house); else mode.fit(); },
    loaded(other) { opening = null; busy = ''; seen = ''; const id = other ? '' : base?.house; base = plan = null; if (id && app.mode === mode) load(id); },
    /** For the pages that show a house of their own choice: ``id`` when its plan is open now, else what they showed before, else the district. */
    async bring(id, was) { return !id || base?.house === id || await load(id) ? id : was && base?.house === was ? was : ''; },
    async save() { if (!base || !app.work.changesDirty) return; const got = await app.act('house_save', { house: base.house, changes: app.work.changes, base: app.work.changesSha }); app.work.changesSha = got.changes_sha256; base.changes = JSON.parse(JSON.stringify(app.work.changes)); app.loadHouses?.(); },
    /** The changes as they lie in the file now. */
    async newest() { if (!base) return null; const got = await app.act('house', { house: base.house }); return { changes: got.changes, changesSha: got.changes_sha256, measured: Object.fromEntries(LISTS.map(name => [name, (got.plan[name] || []).map(r => r.id)])) }; },
    start,
    empty() {
      if (wrong) return [icon('warn', 40), el('h2', {}, 'План дома не открылся'), el('p', { class: 'k-bad' }, wrong), button('Прочитать ещё раз', { on: () => app.loadHouses(true) }, 'refresh')];
      if (plan || busy || app.housesAsked !== app.map) return null;
      const all = app.data.analysis.houses || [];
      return [icon('home', 44), el('h2', {}, 'Ни у одного дома на этой карте пока нет плана'),
        el('p', {}, 'План находится сам, если он лежит в документах проекта: файл layout.json с этажами, комнатами и дверями рядом с items.json. Его можно и нарисовать здесь: комната во весь дом, а дальше стены ставятся мышью.'),
        all.length ? el('div', { class: 'wp-does' }, all.slice(0, 8).map(h => button(h.group, { on: () => start(h) }, 'plus'))) : button('Нарисовать дом', { class: 'is-go', on: () => start({ group: app.map, box: [0, 0, 10, 8] }) }, 'plus'), button('К карте района', { on: () => app.go('district') }, 'map')];
    },
  };
  function addVertex(p) {
    const r = find('paths', app.sel.id), points = r.points.map(q => [...q]);
    let best = 0, far = Infinity; for (let i = 0; i + 1 < points.length; i++) { const d = fromLine([points[i], points[i + 1]], p.x, p.z); if (d < far) { far = d; best = i; } }
    points.splice(best + 1, 0, [app.snap(p.x), app.snap(p.z)]); change(() => patch('paths', r.id, { points }));
  }
  return mode;
}
