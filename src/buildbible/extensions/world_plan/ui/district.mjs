// «Редактор района»: the place by the real scene of the game. Layers on the left, the chosen thing on the right; things are placed, moved and
// taken away, roads, platforms and ramps are drawn. What is done here is a list of edits, the scene itself changes in the engine.
import { button, count, el, icon, segmented, toast } from '/static/kit/kit.mjs';
import { boxOfEdit, outlineAt, pointsOf, poseOf, sizeOf, titleOf } from './edits.mjs';
import { areaOf, boxOf, boxText, flatBox, footprint, fromLine, inPolygon, lengthOf, n1, n2, pairs, round, whole } from './geometry.mjs';
import { away, choice, facts, list, number, numbers, part, row, tick } from './parts.mjs';
import { reliefOf } from './relief.mjs';
import { drawHandle, handleAt, INK } from './sheet.mjs';

const ORDER = ['lot', 'water', 'sidewalk', 'road', 'marking', 'building', 'fence', 'prop', 'vehicle', 'pole', 'tree', 'light'];
const WIDTHS = { road: 6, sidewalk: 2, path: 1.2 };
const RAIL = [
  ['select', 'Выбор', 'cursor', 'Щелчок выбирает, вещь можно перетащить'], ['move', 'Перемещение', 'move', 'Стрелки у вещи: по одной оси или свободно'],
  ['turn', 'Поворот', 'turn', 'Кольцо у вещи; с Alt — без шага в 15°'], ['size', 'Масштаб', 'size', 'Размер вещи, поставленной здесь'], null,
  ['place', 'Проп', 'cube', 'Поставить вещь из набора сцены'], ['road', 'Дорога', 'road', 'Щелчки — точки оси, Enter — готово'], ['platform', 'Площадка', 'slab', 'Щелчки — углы, Enter — готово'],
  ['ramp', 'Пандус', 'ramp', 'Два щелчка: начало и конец'], null, ['undo', 'Отмена', 'undo', 'Отменить последнее (Ctrl+Z)'], ['redo', 'Повтор', 'redo', 'Вернуть отменённое (Ctrl+Shift+Z)']];
const HINTS = { place: 'Выбери вещь справа и щёлкни по карте', road: 'Щёлкай по оси дороги. Enter или двойной щелчок — готово, Esc — бросить', platform: 'Щёлкай по углам. Enter или двойной щелчок — готово, Esc — бросить', ramp: 'Щёлкни там, где пандус начинается, потом там, где кончается' };

export function district(app) {
  const look = { road: 'road', width: WIDTHS.road, rise: .5, ramp: 3, prefab: '', list: 'lots', ...app.kept.look };
  const hidden = new Set(app.kept.hidden || ['prop']);
  let paths = {}, land = null, layerOf = new Map(), held = null, draft = [], cursor = null, lately = null;
  const { sheet } = app;
  const remember = () => { app.keep('look', { ...look }); app.keep('hidden', [...hidden]); };
  const layer = id => app.data.analysis.layers.find(l => l.id === id);
  const color = l => l?.screen || l?.color || '#8c919b';

  // ---- things ----
  const things = new Map();
  const thing = id => things.get(id) || app.planThing?.(id) || null;
  const sample = id => app.data.catalog.find(c => c.id === id) || null;
  const nameOf = e => (e.op === 'place' ? e.name || sample(e.prefab)?.name : app.thingName?.(e.target) || thing(e.target)?.name) || '';
  const title = e => titleOf(e, nameOf(e));
  const editPoints = e => pointsOf(e, thing(e.target), sample(e.prefab));
  const chosenEdit = () => (app.sel?.kind === 'edit' ? app.work.find(app.sel.id) : app.sel?.kind === 'instance' ? app.work.moveOf(app.sel.id) : null);

  /** What the hand holds: where it stands and how it is put elsewhere. */
  function movable() {
    const { sel, work } = app;
    if (!sel) return null;
    const e = sel.kind === 'edit' ? work.find(sel.id) : null;
    if (e?.op === 'place') return { pose: { x: e.x, y: e.y, z: e.z, yaw: e.yaw || 0, ground: e.ground !== false }, scale: e.scale || 1, put: pose => { Object.assign(e, { x: round(pose.x), z: round(pose.z), yaw: round(whole(pose.yaw), 1) }); delete e.ground_y; } };
    const target = e?.op === 'move' ? e.target : sel.kind === 'instance' ? sel.id : '';
    const t = target && thing(target);
    if (!t || work.removed(target)) return null;
    const moved = work.moveOf(target), was = poseOf(t);
    return { pose: moved ? { ...was, ...moved } : { ...was, ground: true }, put: pose => { const made = work.move(target, was, pose); if (sel.kind === 'edit' && (!made || made.id !== sel.id)) app.sel = { kind: 'instance', id: target }; } };
  }
  const handle = () => (['move', 'turn', 'size'].includes(mode.tool) ? mode.tool : '');

  function shapePaths() {
    const out = {}, get = id => (out[id] ||= { fill: new Path2D(), line: new Path2D() });
    for (const s of app.data.shapes) {
      const l = layer(s.layer);
      if (!l || l.shape === 'point') continue;
      const p = get(s.under ? 'under' : s.layer);
      if (s.tris && l.shape === 'area') for (let k = 0, t = s.tris; k + 5 < t.length; k += 6) {   // all the same way round: two that lie over each other must not cut a hole
        const back = (t[k + 2] - t[k]) * (t[k + 5] - t[k + 1]) < (t[k + 3] - t[k + 1]) * (t[k + 4] - t[k]), [b, c] = back ? [k + 4, k + 2] : [k + 2, k + 4];
        p.fill.moveTo(t[k], -t[k + 1]); p.fill.lineTo(t[b], -t[b + 1]); p.fill.lineTo(t[c], -t[c + 1]); p.fill.closePath();
      }
      else if (s.edge) for (const [x0, z0, x1, z1] of s.edge) { p.line.moveTo(x0, -z0); p.line.lineTo(x1, -z1); }
      else if (s.islands) for (const b of s.islands) (s.one && l.shape === 'area' ? p.fill : p.line).rect(b[0], -b[1], b[2] - b[0], b[1] - b[3]);   // the same way round as the triangles
      else if (s.hull?.length >= 3) {
        const to = l.shape === 'area' ? p.fill : p.line;
        s.hull.forEach(([x, z], i) => (i ? to.lineTo(x, -z) : to.moveTo(x, -z))); to.closePath();   // a hull goes the same way round as the triangles
      }
    }
    return out;
  }

  // ---- the drawing ----
  function points(g, sheet) {
    for (const [kind, all] of Object.entries(app.data.analysis.points || {})) {
      if (hidden.has(kind)) continue;
      const c = color(layer(kind)), near = sheet.view.s > 8;
      for (const p of all) {
        const [px, py] = sheet.toScreen(p.x, p.z);
        if (px < -40 || py < -40 || px > sheet.w + 40 || py > sheet.h + 40) continue;
        g.beginPath(); g.fillStyle = c;
        if (p.inside) { g.arc(px, py, near ? 3 : 1.6, 0, Math.PI * 2); g.fill(); }
        else if (kind === 'tree') { g.globalAlpha = .82; g.arc(px, py, Math.max(2.5, Math.min(p.r, 3) * sheet.view.s), 0, Math.PI * 2); g.fill(); g.globalAlpha = 1; g.lineWidth = 1; g.strokeStyle = 'rgba(12, 30, 18, .5)'; g.stroke(); }
        else if (kind === 'light') { g.arc(px, py, 4, 0, Math.PI * 2); g.fill(); g.lineWidth = 1.5; g.strokeStyle = '#2b2206'; g.stroke(); }
        else { g.rect(px - 2.5, py - 2.5, 5, 5); g.fill(); g.lineWidth = 1; g.strokeStyle = '#10181d'; g.stroke(); }
      }
    }
  }

  function edits(g) {
    const { work } = app;
    for (const e of work.edits) {
      const failed = app.told(e.id)?.status === 'failed';
      g.setLineDash(failed ? [6, 4] : []);
      if (e.op === 'road') {
        g.strokeStyle = e.kind === 'road' ? 'rgba(92, 104, 116, .92)' : 'rgba(208, 170, 118, .9)'; sheet.band(g, pairs(e.points), e.width);
        g.strokeStyle = INK.edit; g.lineWidth = 1.5; sheet.path(g, pairs(e.points), false); g.stroke();
      } else if (e.op === 'platform' || e.op === 'ramp') {
        const p = pairs(e.points);
        if (e.op === 'platform') { sheet.path(g, p); g.fillStyle = 'rgba(166, 130, 226, .42)'; g.fill(); } else { g.strokeStyle = 'rgba(166, 130, 226, .5)'; sheet.band(g, p, e.width); }
        g.strokeStyle = '#b79af0'; g.lineWidth = 2; sheet.path(g, p, e.op === 'platform'); g.stroke();
        const b = boxOf(p), at = e.op === 'ramp' ? sheet.toScreen(...p[1]) : sheet.toScreen((b[0] + b[2]) / 2, (b[1] + b[3]) / 2);
        sheet.tag(g, ...at, e.op === 'ramp' ? `${n2(e.y_from)} → ${n2(e.y_to)} м` : `верх ${n2(e.top)} м`, { size: 11 });
      } else if (e.op === 'place') {
        const at = editPoints(e);
        sheet.path(g, at); g.fillStyle = 'rgba(87, 212, 144, .34)'; g.fill(); g.lineWidth = 2; g.strokeStyle = INK.add; g.stroke();
        front(g, e, Math.max(...sizeOf(e, sample(e.prefab)).filter((v, i) => i !== 1)) / 2, INK.add);
        if (sheet.view.s > 9) { const [px, py] = sheet.toScreen(e.x, e.z); sheet.tag(g, px, py - 16, nameOf(e), { size: 11 }); }
      } else {
        const t = thing(e.target);
        if (!t) continue;
        const was = outlineAt(t, poseOf(t));
        if (e.op === 'remove') {
          sheet.path(g, was); g.lineWidth = 2; g.strokeStyle = INK.remove; g.stroke();
          const [a, b, c, d] = was.map(p => sheet.toScreen(...p)); g.beginPath(); g.moveTo(...a); g.lineTo(...c); g.moveTo(...b); g.lineTo(...d); g.stroke();
        } else {
          g.setLineDash([4, 3]); g.lineWidth = 1.5; g.strokeStyle = INK.move; sheet.path(g, was); g.stroke(); g.setLineDash(failed ? [6, 4] : []);
          sheet.path(g, outlineAt(t, e)); g.fillStyle = 'rgba(111, 168, 245, .34)'; g.fill(); g.lineWidth = 2; g.stroke();
          const p = poseOf(t); sheet.path(g, [[p.x, p.z], [e.x, e.z]], false); g.lineWidth = 1.5; g.stroke();
        }
      }
      g.setLineDash([]);
    }
  }
  /** Which way a thing faces. */
  function front(g, e, far, ink) {
    const r = (e.yaw || 0) * Math.PI / 180;
    sheet.path(g, [[e.x, e.z], [e.x + Math.sin(r) * far, e.z + Math.cos(r) * far]], false); g.strokeStyle = ink; g.lineWidth = 2; g.stroke();
  }

  /** Names of houses, the bigger first: one that would lie over another goes under it or waits for a nearer look. */
  function names(g, houses, sheet) {
    const taken = [];
    for (const p of app.data.points || []) { const [px, py] = sheet.toScreen(p.at[0], p.at[2]); g.beginPath(); g.arc(px, py, 5, 0, 7); g.fillStyle = INK.choice; g.fill(); g.lineWidth = 1.5; g.strokeStyle = INK.board; g.stroke(); }
    g.font = `11.5px ${getComputedStyle(document.body).fontFamily}`;
    for (const h of houses) {
      const words = h.at ? h.name : houseName(h), half = g.measureText(words).width / 2 + 8, [mid, y] = sheet.toScreen((h.box[0] + h.box[2]) / 2, (h.box[1] + h.box[3]) / 2), px = h.at && mid > 0 && mid < sheet.w ? Math.min(sheet.w - half - 4, Math.max(half + 46, mid)) : mid;
      for (const py of h.at ? [y - 18, y + 18] : [y, y + 21, y - 21]) {
        const at = [px - half, py - 11, px + half, py + 11];
        if (taken.some(b => at[0] < b[2] && b[0] < at[2] && at[1] < b[3] && b[1] < at[3])) continue;
        taken.push(at); sheet.tag(g, px, py, words, { size: 11.5 }); break;
      }
    }
  }

  function choicePoints() {
    const { sel } = app;
    if (!sel) return null;
    if (sel.kind === 'edit') { const e = app.work.find(sel.id); return e && editPoints(e); }
    if (sel.kind === 'house' || sel.kind === 'lot') { const it = area(sel); return it && rect(it.box); }
    const t = thing(sel.id), moved = sel.kind === 'instance' && app.work.moveOf(sel.id);
    return t && outlineAt(t, moved || poseOf(t));
  }
  const rect = ([x0, z0, x1, z1]) => [[x0, z0], [x1, z0], [x1, z1], [x0, z1]];
  const area = sel => (sel.kind === 'house' ? app.data.analysis.houses : app.data.analysis.lots)?.find(h => (h.id || h.group) === sel.id) || null;

  /** The place itself, on any sheet: without the edits and what is chosen. */
  function base(g, sheet) {
    const { analysis } = app.data, { s, cx, cz } = sheet.view, order = analysis.draw_order || ORDER, [ox, oy] = sheet.toScreen(0, 0);
    g.save(); g.translate(ox, oy); g.scale(s, s);
    for (const id of ['under', ...order, ...Object.keys(paths).filter(k => k !== 'under' && !order.includes(k))]) {   // the sea first: the land stands in it
      const of = id === 'under' ? 'water' : id, p = paths[id], l = layer(of);
      if (id === 'building' && land && !hidden.has('relief')) land.draw(g, s);
      if (!p || !l || hidden.has(of)) continue;
      g.fillStyle = g.strokeStyle = color(l); g.lineWidth = 1.3 / s;
      g.fill(p.fill); g.stroke(p.line);
    }
    g.restore();
    sheet.lines(g);
    points(g, sheet);
    if (s > 1.5 && !hidden.has('building')) names(g, [...(app.data.points || []).map(p => ({ ...p, box: [p.at[0], p.at[2], p.at[0], p.at[2]] })), ...[...analysis.houses || []].sort((a, b) => b.area - a.area)], sheet);
  }
  function paint(g) {
    if (!app.data) return;
    base(g, sheet);
    app.overlay?.(g);
    edits(g);
    const at = choicePoints();
    if (at) {
      sheet.path(g, at, app.sel.kind !== 'edit' || !['road', 'ramp'].includes(app.work.find(app.sel.id)?.op)); g.lineWidth = 2.5; g.strokeStyle = INK.choice; g.stroke();
      const it = movable(); if (it && handle()) drawHandle(g, sheet, [it.pose.x, it.pose.z], handle(), it.pose.yaw);
    }
    drafted(g);
  }
  function drafted(g) {
    const { tool } = mode;
    if (tool === 'place' && cursor && look.prefab) { const c = app.store.find(look.prefab); if (c) { sheet.path(g, footprint(...cursor, c.size[0], c.size[2])); g.fillStyle = 'rgba(87, 212, 144, .22)'; g.fill(); g.lineWidth = 1.5; g.strokeStyle = INK.add; g.stroke(); } }
    if (!draft.length) return;
    const all = cursor ? [...draft, cursor] : draft;
    if (tool === 'road' || tool === 'ramp') { g.strokeStyle = 'rgba(255, 180, 84, .35)'; sheet.band(g, all, tool === 'road' ? look.width : look.ramp); }
    g.strokeStyle = INK.edit; g.lineWidth = 2; sheet.path(g, all, tool === 'platform'); g.stroke();
    for (const p of draft) { const [px, py] = sheet.toScreen(...p); g.fillStyle = INK.edit; g.fillRect(px - 3, py - 3, 6, 6); }
    if (all.length > 1) { const [px, py] = sheet.toScreen(...all.at(-1)); sheet.tag(g, px, py - 18, tool === 'platform' && all.length > 2 ? `${n1(areaOf(all))} м²` : `${n1(lengthOf(all))} м`, { size: 11 }); }
  }

  // ---- the hand ----
  const inside = (x, z, b) => x >= b[0] && x <= b[2] && z >= b[1] && z <= b[3], sizeOfBox = b => (b[2] - b[0]) * (b[3] - b[1]);
  function pick(x, z) {
    const near = 6 / sheet.view.s;
    for (const e of [...app.work.edits].reverse()) {
      const at = editPoints(e);
      if (e.op === 'platform' || !e.points ? at.length > 2 && inPolygon(x, z, at) || fromLine(at, x, z, true) < near : fromLine(at, x, z) < e.width / 2 + near) return { kind: 'edit', id: e.id };
    }
    const by = (all, box) => all.filter(t => inside(x, z, box(t))).sort((a, b) => sizeOfBox(box(a)) - sizeOfBox(box(b)))[0];
    const one = by(app.data.instances.filter(i => !hidden.has(layerOf.get(i.id) || 'prop') && !app.work.moveOf(i.id)), i => flatBox(i.bounds));
    if (one) return { kind: 'instance', id: one.id };
    const shape = by(app.data.shapes.filter(s => !hidden.has(s.layer) && !s.inst), s => flatBox(s.b)), house = shape?.layer === 'building' && by(app.data.analysis.houses || [], h => h.box);
    if (house && lately !== house.id) return { kind: 'house', id: house.id };   // the first press takes the house, the next one a part of it
    return shape ? { kind: 'shape', id: shape.id } : null;
  }

  function down(p) {
    if (!app.data) return false;
    const x = app.snap(p.x), z = app.snap(p.z), { tool } = mode;
    if (tool === 'place') {
      const c = app.store.find(look.prefab);
      if (!c) { toast('Сначала выбери вещь в списке справа'); return true; }
      app.change(work => { app.sel = { kind: 'edit', id: work.add({ op: 'place', prefab: c.id, name: c.title || c.name, x, z, yaw: 0, ground: true, centre: true, size: c.size }).id }; });
      return true;
    }
    if (['road', 'platform', 'ramp'].includes(tool)) {
      if (sheet.again(draft, [x, z])) return true;
      draft.push([x, z]); if (tool === 'ramp' && draft.length === 2) finish(); app.draw();
      return true;
    }
    const now = movable(), grip = now && handle() ? handleAt(sheet, [now.pose.x, now.pose.z], handle(), p) : '';
    if (!grip) { const hit = pick(p.x, p.z); lately = hit?.kind === 'house' ? hit.id : hit?.kind === 'shape' ? lately : null; app.choose(hit); }
    const it = movable();
    if (!it || !(grip || tool === 'select' || tool === 'move')) return false;   // the map itself is pulled
    held = { grip: grip || 'free', from: p, pose: { ...it.pose }, scale: it.scale, moved: false };
    return true;
  }
  function drag(p, ev) {
    if (!held) return;
    const dx = p.x - held.from.x, dz = p.z - held.from.z;
    if (!held.moved) { if (Math.hypot(p.px - held.from.px, p.py - held.from.py) < 4) return; held.moved = true; app.work.hold(); }
    const it = movable();
    if (!it) return;
    const pose = { ...held.pose };
    if (held.grip === 'turn') { const a = Math.atan2(p.x - pose.x, p.z - pose.z) * 180 / Math.PI; pose.yaw = ev.altKey ? round(a, 1) : Math.round(a / 15) * 15; }
    else if (held.grip === 'size') resize(held.scale * Math.max(.05, 1 + (p.px - held.from.px - (p.py - held.from.py)) / 90));
    else { if (held.grip !== 'z') pose.x = ev.altKey ? round(pose.x + dx) : app.snap(pose.x + dx); if (held.grip !== 'x') pose.z = ev.altKey ? round(pose.z + dz) : app.snap(pose.z + dz); }
    if (held.grip !== 'size') it.put(pose);
    app.show(); app.draw();
  }
  function up() { if (held?.moved) { app.work.settle(); app.changed(); } held = null; }
  const resize = k => { const e = app.sel?.kind === 'edit' && app.work.find(app.sel.id); if (e?.op === 'place') { e.scale = round(Math.min(20, Math.max(.05, k))); if (e.scale === 1) delete e.scale; } };
  /** The chosen thing is put elsewhere by numbers or keys. */
  const put = how => { const it = movable(); if (it) app.change(() => it.put({ ...it.pose, ...how(it.pose) })); };

  function finish() {
    const at = draft, { tool } = mode, ground = p => app.ground(...p) ?? 0;
    draft = [];
    const add = edit => app.change(work => { app.sel = { kind: 'edit', id: work.add(edit).id }; });
    if (tool === 'road' && at.length > 1) add({ op: 'road', kind: look.road, width: look.width, points: at.flat() });
    else if (tool === 'platform' && at.length > 2) add({ op: 'platform', points: at.flat(), top: round(Math.max(...at.map(ground)) + look.rise) });
    else if (tool === 'ramp' && at.length === 2) { const [a, b] = at.map(ground); add({ op: 'ramp', points: at.flat(), width: look.ramp, y_from: round(a), y_to: round(b + (Math.abs(b - a) < .05 ? look.rise : 0)) }); }
    app.draw();
  }

  function key(ev) {
    const step = mode.step || .1, by = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] }[ev.key];
    if (by && movable()) { put(p => ({ x: p.x + by[0], z: p.z + by[1] })); return true; }
    if (ev.key === 'Enter' && draft.length) { finish(); return true; }
    if (ev.key === 'Backspace' && draft.length) { draft.pop(); app.draw(); return true; }
    if (ev.key === 'Escape') { if (draft.length) draft = []; else if (mode.tool !== 'select') app.tool('select'); else app.choose(null); app.draw(); return true; }
    if (ev.code === 'KeyR' && movable()) { put(p => ({ yaw: p.yaw + (ev.shiftKey ? -15 : 15) })); return true; }
    if (ev.key === 'Delete' || ev.key === 'Backspace') return takeAway();
    return false;
  }
  function takeAway() {
    const { sel } = app;
    if (sel?.kind === 'edit') { app.change(work => work.drop(sel.id)); app.choose(null); return true; }
    if (sel?.kind === 'instance' || sel?.kind === 'shape') { app.change(work => work.remove(sel.id)); return true; }
    return false;
  }

  // ---- the panels ----
  const houseName = h => app.houseName?.(h) || h.group.replace(/^(?:house|home|building)[-_ ]?(\d+)$/i, 'Дом $1');
  function left() {
    const layers = app.data ? [...app.data.analysis.layers.filter(l => l.count), ...land ? [{ id: 'relief', title: 'Рельеф', color: '#c9b893', count: `${n1(land.span)} м` }] : []] : [];
    return [el('div', { class: 'wp-head' }, el('h2', {}, 'Слои')),
      el('ul', { class: 'wp-layers' }, layers.map(l => el('li', {}, el.toggle({ class: 'wp-layer' }, el.check({ checked: !hidden.has(l.id), 'aria-label': l.title, on: { change: ev => { if (ev.target.checked) hidden.delete(l.id); else hidden.add(l.id); remember(); app.draw(); } } }),
        el('i', { style: `background:${color(l)}` }), el('span', {}, l.title), el('small', {}, String(l.count))))))];
  }

  function strip() {
    const { tool } = mode, named = RAIL.find(t => t && t[0] === tool);
    return [el('label', { class: 'is-snap' }, 'Привязка', choice('Шаг привязки', [[0, 'нет'], [.1, '0,1 м'], [.25, '0,25 м'], [.5, '0,5 м'], [1, '1 м']], mode.step, v => { mode.step = Number(v); app.keep('step', mode.step); app.show(); })),
      el('span', { class: 'wp-now' }, 'Инструмент: ', el('b', {}, named?.[1] || '')),
      tool === 'road' ? [choice('Вид дороги', [['road', 'Дорога'], ['sidewalk', 'Тротуар'], ['path', 'Дорожка']], look.road, v => { look.road = v; look.width = WIDTHS[v]; remember(); app.show(); }), number('Ширина', look.width, v => { look.width = v; remember(); }, { min: .3, max: 60, step: .5, unit: 'м' })] : null,
      tool === 'platform' ? number('Подъём', look.rise, v => { look.rise = v; remember(); }, { min: -10, max: 20, step: .05, unit: 'м' }) : null,
      tool === 'ramp' ? [number('Ширина', look.ramp, v => { look.ramp = v; remember(); }, { min: .3, max: 60, step: .5, unit: 'м' }), number('Подъём', look.rise, v => { look.rise = v; remember(); }, { min: -10, max: 20, step: .05, unit: 'м', title: 'Если земля под концами ровная' })] : null,
      tick('Сетка', sheet.grid, on => { sheet.grid = on; app.draw(); }),
      button('Вся карта', { class: 'is-small', on: () => { mode.fit(); } }, 'full')];
  }

  function right() {
    return [mode.tool === 'place' ? goods.view(look.prefab) : chosen(), places(), editsPart()];
  }

  const goods = app.store.shelf({ label: 'Какую вещь поставить', pick: r => { look.prefab = r.id; remember(); app.show(); app.draw(); } });

  function chosen() {
    const { sel, work } = app, e = chosenEdit(), it = movable();
    if (!sel) return el('section', { class: 'wp-chosen' }, el('h2', {}, 'Ничего не выбрано'), el.note({}, `Щёлкни по дому или вещи на карте. ${matchMedia('(pointer: coarse)').matches ? 'Два пальца приближают и двигают карту.' : 'Колесо приближает, правая кнопка двигает карту.'}`));
    if (sel.kind === 'house' || sel.kind === 'lot') return areaFacts(sel);
    if (sel.kind === 'edit' && !e) return null;
    const t = thing(e?.target || (sel.kind !== 'edit' ? sel.id : '')), told = e && app.told(e.id), removed = t && work.edits.find(x => x.op === 'remove' && x.target === t.id), l = t && layer(layerOf.get(t.id) || 'prop');
    const b = t && (t.bounds || t.b);
    return el('section', { class: 'wp-chosen' }, el('h2', {}, sel.kind === 'edit' ? nameOf(e) || title(e) : t.name),
      el('p', { class: 'wp-kind' }, e?.op === 'place' ? 'Поставлена здесь' : e && !t ? title(e) : [l?.title, removed ? 'будет убрана' : e?.op === 'move' ? 'будет сдвинута' : ''].filter(Boolean).join(' · ')),
      it ? [numbers(number('X', it.pose.x, v => put(() => ({ x: v })), { step: mode.step || .1 }), number('Z', it.pose.z, v => put(() => ({ z: v })), { step: mode.step || .1 }),
        number('Высота', it.pose.ground === false ? it.pose.y : app.ground(it.pose.x, it.pose.z) ?? it.pose.y ?? 0, v => height(v), { disabled: it.pose.ground !== false, title: it.pose.ground !== false ? 'Вещь стоит на земле: высоту найдёт движок' : '' }),
        number('Поворот', it.pose.yaw, v => put(() => ({ yaw: v })), { step: 15, digits: 1, min: -360, max: 720, unit: '°' }), e?.op === 'place' ? number('Масштаб', e.scale || 1, v => app.change(() => resize(v)), { step: .1, min: .05, max: 20 }) : null),
      tick('Стоит на земле', it.pose.ground !== false, on => ground(on))] : null,
      e?.op === 'platform' ? numbers(number('Верх', e.top, v => app.change(() => { e.top = v; }), { step: .05, unit: 'м' })) : null,
      e?.op === 'ramp' ? numbers(number('Начало', e.y_from, v => app.change(() => { e.y_from = v; }), { step: .05, unit: 'м' }), number('Конец', e.y_to, v => app.change(() => { e.y_to = v; }), { step: .05, unit: 'м' })) : null,
      e?.op === 'road' || e?.op === 'ramp' ? numbers(number('Ширина', e.width, v => app.change(() => { e.width = v; }), { step: .5, min: .3, max: 60, unit: 'м' })) : null,
      facts([b && ['Размер', `${n2(b[3] - b[0])} × ${n2(b[5] - b[2])} м, высота ${n2(b[4] - b[1])}`], t?.prefab && ['Образец', t.prefab], t?.path && ['В сцене', t.path]]),
      e ? el.textArea({ rows: 2, class: 'wp-words', placeholder: 'Что и зачем: увидят и агенты', 'aria-label': 'Заметка к правке', value: e.note || '', on: { change: ev => app.change(() => { const v = ev.target.value.trim().slice(0, 500); if (v) e.note = v; else delete e.note; }) } }) : null,
      told ? el('p', { class: told.status === 'applied' ? 'wp-ok' : 'k-bad' }, `${told.status === 'applied' ? 'Встало в сцену' : 'Не встало в сцену'}${told.message ? `: ${told.message}` : ''}`) : null,
      el('div', { class: 'wp-does' },
        e && e.op !== 'place' && t ? button('Вернуть на место', { class: 'is-small', on: () => { app.change(() => work.dropFor(t.id)); app.choose({ kind: 'instance', id: t.id }); } }, 'undo') : null,
        removed && !e ? button('Не убирать', { class: 'is-small', on: () => app.change(() => work.drop(removed.id)) }, 'undo') : null,
        !removed ? button(e?.op === 'place' || !t ? 'Удалить' : 'Убрать из сцены', { class: 'is-small', on: takeAway }, 'trash') : null));
  }
  const height = v => { const e = chosenEdit(); if (e) app.change(() => { e.y = round(v, 3); }); };
  function ground(on) {
    const it = movable(), y = app.ground(it.pose.x, it.pose.z) ?? it.pose.y ?? 0;
    app.change(work => { const e = app.sel.kind === 'edit' ? work.find(app.sel.id) : work.moveOf(app.sel.id) || work.add({ op: 'move', target: app.sel.id, x: round(it.pose.x), z: round(it.pose.z), yaw: round(it.pose.yaw, 1) }); e.ground = on; if (on) delete e.y; else e.y = round(y, 3); });
  }

  function areaFacts(sel) {
    const it = area(sel);
    if (!it) return null;
    const house = sel.kind === 'house' ? it : app.data.analysis.houses.find(h => h.id === it.house_id), inside_ = house && app.insideOf?.(house);
    return el('section', { class: 'wp-chosen' }, el('h2', {}, houseName(it)), el('p', { class: 'wp-kind' }, sel.kind === 'house' ? 'Дом' : 'Участок'),
      facts([['Место', boxText(it.box)], house && ['Верх дома', `${n1(house.top)} м`], it.drives && ['К улице', [count(it.drives.filter(d => d.kind === 'drive').length, 'подъезд', 'подъезда', 'подъездов'), count(it.drives.filter(d => d.kind !== 'drive').length, 'дорожка', 'дорожки', 'дорожек')].join(', ')]]),
      el('div', { class: 'wp-does' }, inside_ ? button('Внутрь дома', { class: 'is-yes', on: inside_ }, 'home') : null, button('Показать', { class: 'is-small', on: () => sheet.show(it.box) }, 'eye')));
  }

  function places() {
    const a = app.data.analysis, kinds = [['lots', 'Участки', a.lots || []], ['houses', 'Дома', a.houses || []], ['roads', 'Дороги', [...(a.roads || []), ...(a.walks || [])]], ['paths', 'Дорожки', a.paths || []]].filter(k => k[2].length);
    if (!kinds.length) return null;
    const open = kinds.find(k => k[0] === look.list) || kinds[0], show = (sel, box) => { app.choose(sel); sheet.show(box, { most: 24 }); };
    const rows = open[2].map(it => (open[0] === 'lots' ? row(houseName(it), `дом ${boxText(it.house)}`, () => show({ kind: 'lot', id: it.group }, it.box), { chosen: app.chosen('lot', it.group) })
      : open[0] === 'houses' ? row(houseName(it), boxText(it.box), () => show({ kind: 'house', id: it.id }, it.box), { chosen: app.chosen('house', it.id) })
        : row(it.id.replace(/^(\w+)-/, (_, k) => `${{ road: 'Дорога', sidewalk: 'Тротуар', path: 'Дорожка' }[k] || k} `), `${boxText(it.box)}, ${n1(it.area)} м²`, () => show(null, it.box))));
    return part('Что на карте', null, [segmented('Что на карте', kinds.map(k => [k[0], k[1], '', `${k[2].length}`]), open[0], id => { look.list = id; remember(); app.show(); }, { class: 'wp-lists' }), list(rows)], { name: 'places' });
  }

  function editsPart() {
    const { report } = app.data;
    return part('Правки', app.work.edits.length, [list(app.work.edits.map(e => { const told = app.told(e.id);
      return row(title(e), e.note || '', () => { app.choose({ kind: 'edit', id: e.id }); const b = boxOfEdit(e, thing(e.target), sample(e.prefab)); sheet.show([b[0] - 6, b[1] - 6, b[2] + 6, b[3] + 6], { most: Math.max(24, sheet.view.s) }); },
        { chosen: app.chosen('edit', e.id), sign: told ? (told.status === 'applied' ? 'done' : 'warn') : '', hint: told?.message, look: told?.status === 'failed' ? 'is-bad' : '', side: away(title(e), () => { app.change(work => work.drop(e.id)); }) }); }), 'Пока ничего не изменено.'),
      report ? el.note({}, `В движке: встало ${report.applied}, не встало ${report.failed}.`) : null], { name: 'edits' });
  }

  const mode = {
    id: 'district', title: 'Редактор района', rail: RAIL, tool: 'select', step: app.kept.step ?? .5,
    paint, base, down, drag, up, key, left, right, strip, thing, sample, titleOf: title, nameOf, editPoints, takeAway, hidden, chosen,
    hint: () => HINTS[mode.tool] || (mode.tool === 'size' && app.sel && chosenEdit()?.op !== 'place' ? 'Размер меняется у вещей, поставленных здесь. У вещей сцены он остаётся, какой был' : ''),
    begin() { draft = []; cursor = null; },
    hover(p) { const at = [app.snap(p.x), app.snap(p.z)]; cursor = at; if (draft.length || mode.tool === 'place') app.draw(); sheet.canvas.style.cursor = ['place', 'road', 'platform', 'ramp'].includes(mode.tool) ? 'crosshair' : ''; },
    leave() { cursor = null; app.draw(); },
    twice() { if (draft.length) finish(); else if (app.sel?.kind === 'house' || app.sel?.kind === 'shape') { const h = app.data.analysis.houses.find(x => x.id === lately), go = h && app.insideOf?.(h); go?.(); } },
    wheel(ev) { if (!ev.altKey || !movable()) return false; put(p => ({ yaw: p.yaw + (ev.deltaY > 0 ? 15 : -15) })); return true; },
    fit() { if (app.data) sheet.show(app.data.analysis.bounds, { whole: true }); },
    loaded() {
      things.clear(); layerOf = new Map();
      for (const s of app.data.shapes) { things.set(s.id, s); layerOf.set(s.id, s.layer); if (s.inst && !layerOf.has(s.inst)) layerOf.set(s.inst, s.layer); }
      for (const i of app.data.instances) things.set(i.id, i);
      paths = shapePaths(); land = app.data ? reliefOf(app.data.analysis.bounds, app.ground) : null; draft = [];
    },
  };
  return mode;
}
