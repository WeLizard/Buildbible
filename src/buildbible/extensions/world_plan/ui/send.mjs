// «Отправка в игру»: what of the plan is not in the engine yet. Two plans side by side — as it is there and as it will be —, the list of what differs,
// ticked by the person, and the answer of the engine: what has come to its place, what has not and why.
import { button, count, el, icon, redraw, setChildren, toast, when } from '/static/kit/kit.mjs';
import { question } from '/static/kit/work.mjs';
import { LINES, outlineAt, pointsOf, poseOf, sizeOf } from './edits.mjs';
import { boxOf, inPolygon, n1 } from './geometry.mjs';
import { drawGuards, drawNames, drawOpenings, drawRooms, drawStairs, drawThing, layNames, TONE as USUAL } from './house-draw.mjs';
import { choice, give, homeOf, tick } from './parts.mjs';
import { floorAt, levelAt, levelOf, merged, outlineOf } from './plan.mjs';
import { INK, makeSheet } from './sheet.mjs';

const GROUPS = [['added', 'Добавлено', '+', INK.add], ['moved', 'Передвинуто', '↔', INK.move], ['removed', 'Убрано', '−', INK.remove]], TONE = Object.fromEntries(GROUPS.map(([id, , , ink]) => [id, ink])), SIGN = Object.fromEntries(GROUPS.map(([id, , sign]) => [id, sign]));
const ASK = 3000, NEAR = { house: 2, land: 14 };

export function send(app) {
  let told = null, wrong = '', busy = '', off = new Set(), met = new Set(), place = null, level = '', chosen = '', together = true, lead = null, timer = 0, turn = 0, of = '';
  const plans = new Map(), outer = () => app.modes.get('district');
  const key = () => JSON.stringify([app.map, app.data?.edits_sha256, app.work.edits, app.work.changes]);
  const rows = () => told?.rows || [], picked = () => rows().filter(r => !off.has(r.id)), plan = () => plans.get(place) || null, isIn = r => (r.house || '') === (place || '') && (!place || !r.level || r.level === level);

  // ---- what the server tells ----
  async function read() {
    if (!app.data) return;
    const mine = turn += 1, now = key(); busy = told || wrong ? '' : 'Сверяю план с игрой…'; app.show();
    try {
      const { work } = app;
      const got = await app.act('send_state', { ...(work.editsDirty ? { edits: work.edits } : {}), ...(work.changesDirty ? { house: app.modes.get('house').house, changes: work.changes } : {}) });
      if (mine !== turn) return;
      const hands = got.rows.filter(r => r.state === 'hand').map(r => r.id);        // what a person has moved in the engine is ticked by the person
      for (const id of hands) if (!met.has(id)) off.add(id);
      met = new Set(hands);
      told = got; of = now; wrong = ''; off = new Set([...off].filter(id => got.rows.some(r => r.id === id))); if (!got.rows.some(r => r.id === chosen)) chosen = '';
      if (place === null || place && !app.houses.some(h => h.house === place)) start();
      else await see(place, level);
    } catch (e) { if (mine !== turn) return; wrong = e.message; told = null; }
    busy = ''; app.show(); wait();
  }
  /** The plan opens where most of the changes are. */
  function start() {
    const by = new Map(); for (const r of rows()) { const k = JSON.stringify([r.house, r.level]); by.set(k, (by.get(k) || 0) + 1); }
    const most = [...by].sort((a, b) => b[1] - a[1])[0], [house, lv] = most ? JSON.parse(most[0]) : ['', ''], only = !app.data.analysis.houses.length && !(app.data.points || []).length && app.houses.find(h => !h.error)?.house;
    see(rows().some(r => r.id === 'map') && !only ? '' : house || only || '', lv, true);
  }
  async function see(house, lv = '', whole = false) {
    const other = house !== place;
    if (house && !plans.has(house)) {
      try { const got = await app.act('house', { house }); plans.set(house, merged(got.plan, app.modes.get('house').house === house ? app.work.changes : got.changes)); } catch (e) { toast(e.message, true); house = ''; }
    }
    place = house; const p = plan(); level = p ? (levelOf(p, lv) ? lv : other || !levelOf(p, level) ? p.levels.find(l => l.walls)?.id || p.levels[0]?.id || '' : level) : '';
    if (other || whole) fit();
    app.show(); draw();
  }
  /** While the engine has not answered, and while one looks at the page: is it open, has it taken what was sent. */
  function wait() {
    clearTimeout(timer);
    if (app.mode !== mode) return;
    timer = setTimeout(async () => {
      if (app.mode !== mode) return;
      if (!told) { await read(); return; }         // the Studio was away for a while
      try {
        const got = await app.act('send_look'), other = k => got[k] !== told[k];
        if (app.mode !== mode || !told) return;
        const same = JSON.stringify(got.engine) === JSON.stringify(told.engine) && !other('taken');
        if (other('answer') && !told.made && !app.work.dirty) { await app.reload(); return; }   // the scene was read anew: the map has it
        if (['request', 'answer', 'waiting', 'scene'].some(other)) { await read(); return; }
        Object.assign(told, got); if (!same) app.show();
      } catch { /* the Studio is being started again: the next look tells */ }
      wait();
    }, ASK);
  }

  /** What is sent is the list on the screen: saving may bring the edits of somebody else, and then it is shown again. */
  async function go(again = false) {
    const ids = again ? [] : picked().map(r => r.id), { seen } = told;
    if (app.work.dirty && !await app.save()) return;
    busy = 'Отправляю…'; app.show();
    try { await app.act('send', { ids, seen, again }); } catch (e) { toast(e.message, true); }
    busy = ''; await read();
  }
  async function back() {
    if (!await question('Вернуть в игре как было?', 'Сцена станет такой, какой была до последней отправки. План здесь не изменится: правки снова будут в списке неотправленных.', [['back', 'Вернуть', 'is-yes', 'undo']])) return;
    try { await app.act('send_back'); } catch (e) { toast(e.message, true); }
    await read();
  }
  async function cancel() { try { await app.act('send_cancel'); } catch (e) { toast(e.message, true); } await read(); }
  async function adapter() { try { const got = await app.act('send_adapter'); give(got.name, got.text, 'text/plain'); } catch (e) { toast(e.message, true); } }

  // ---- the two plans ----
  const thing = id => outer().thing(id), sample = id => outer().sample(id) || plan()?.catalog.find(c => c.id === id) || null;
  /** What the engine has of the edits: they are a part of «Как было», and of «Как станет» where nothing newer comes. */
  const there = () => told?.game.edits || [];

  /** Things of a floor where they stand by the edits; those that are told of apart are left out. */
  function things(p, edits, apart) {
    const move = new Map(edits.filter(e => e.op === 'move').map(e => [e.target, e])), gone = new Set(edits.filter(e => e.op === 'remove').map(e => e.target)), out = [];
    for (const t of p.objects) {
      if (gone.has(t.id) || apart.has(t.id)) continue;
      const e = move.get(t.id), pose = e ? { x: e.x, z: e.z, yaw: e.yaw, y: e.ground ? floorAt(p, t.level, e.x, e.z) : e.y } : t;
      if ((e ? levelAt(p, pose.y, pose.x, pose.z) : t.level || levelAt(p, t.y, t.x, t.z)) === level) out.push({ t, pose });
    }
    for (const e of edits) if (e.op === 'place' && !apart.has(e.id)) { const it = standsAt(p, e); if (it) out.push(it); }
    return out;
  }
  function standsAt(p, e) {
    if (!p.areas.some(r => inPolygon(e.x, e.z, r.polygon))) return null;
    const own = sample(e.prefab), [w, h, d] = sizeOf(e, own), y = e.ground === false ? e.y : floorAt(p, level, e.x, e.z);
    return levelAt(p, y, e.x, e.z) === level ? { t: { id: e.id, name: e.name || own?.name || '', size: [w, h, d], middle: [0, h / 2, 0], item: false, stub: e.stub }, pose: { x: e.x, y, z: e.z, yaw: e.yaw || 0 } } : null;
  }

  /** Where a changed thing is drawn: its outline before and after. */
  function shapes(r) {
    const { edit: e, was } = r; if (!e) return {};
    const t = e.target && (plan()?.objects.find(o => o.id === e.target) || thing(e.target)), own = sample(e.prefab), at = x => (x.op === 'move' && t ? t.size ? outlineOf(t, { ...t, x: x.x, z: x.z, yaw: x.yaw }) : outlineAt(t, x) : pointsOf(x, t, own)), home = t ? t.size ? outlineOf(t) : outlineAt(t, poseOf(t)) : null;
    const line = LINES.includes(e.op) && e.op !== 'platform';
    if (e.op === 'move') return r.state === 'back' ? { from: at(e), to: null } : { from: was ? at(was) : home, to: at(e) };
    if (e.op === 'remove') return r.state === 'back' ? { from: null, to: home } : { from: home, to: null };
    return r.state === 'back' ? { from: at(e), to: null, line, wide: e.width } : { from: was ? at(was) : null, to: at(e), line, wide: e.width };
  }

  function ground(g, sheet, p, edits, apart, bare) {
    if (!p) {
      if (bare) { sheet.lines(g); return; }
      outer().base(g, sheet);
      if (told.made) for (const e of edits) {      // a made map is not read from the engine again: what has been changed there is drawn over it
        const t = e.target && thing(e.target); if (apart.has(e.target || e.id) || e.op === 'remove' || e.target && !t) continue;
        sheet.path(g, pointsOf(e, t, sample(e.prefab)), !LINES.includes(e.op)); g.strokeStyle = USUAL.thing; g.lineWidth = 1.2; g.stroke();
      }
      return;
    }
    const lv = levelOf(p, level); if (!lv) return;
    if (bare) { sheet.lines(g, .7); return; }
    drawRooms(g, sheet, p, lv); sheet.lines(g, .7); drawStairs(g, sheet, p, lv); drawOpenings(g, sheet, p, lv);
    const all = things(p, edits, apart), names = layNames(g, sheet, p, lv, all.map(s => outlineOf(s.t, s.pose)));
    for (const s of all) drawThing(g, sheet, s.t, s.pose);
    drawGuards(g, sheet, p, lv); drawNames(g, names);
  }

  const middle = pts => { const b = boxOf(pts); return [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]; };
  function mark(g, sheet, r, taken) {
    const { from, to, line, wide } = shapes(r), ink = TONE[r.group], on = r.id === chosen, all = to || from; if (!all) return;
    const outline = (pts, fill, dash = []) => { g.setLineDash(dash); g.strokeStyle = g.fillStyle = ink; if (line) { g.globalAlpha = fill; sheet.band(g, pts, wide || 1); g.globalAlpha = 1; g.lineWidth = on ? 3 : 2; sheet.path(g, pts, false); g.stroke(); } else { sheet.path(g, pts); g.globalAlpha = fill; g.fill(); g.globalAlpha = 1; g.lineWidth = on ? 3 : 2; g.stroke(); } g.setLineDash([]); };
    if (from) outline(from, to ? .06 : .2, to ? [4, 3] : []);
    if (to) outline(to, .34);
    const [px, py] = sheet.toScreen(...middle(all));
    if (from && to) {
      const [ax, ay] = sheet.toScreen(...middle(from)), far = Math.hypot(px - ax, py - ay), a = Math.atan2(py - ay, px - ax);
      if (far > 6) { g.lineWidth = 2.5; g.strokeStyle = g.fillStyle = ink; g.beginPath(); g.moveTo(ax, ay); g.lineTo(px, py); g.stroke(); g.beginPath(); g.moveTo(px, py); g.lineTo(px - 10 * Math.cos(a - .45), py - 10 * Math.sin(a - .45)); g.lineTo(px - 10 * Math.cos(a + .45), py - 10 * Math.sin(a + .45)); g.fill(); }
    } else if (!to) { const k = 7; g.lineWidth = 2.5; g.strokeStyle = ink; g.beginPath(); g.moveTo(px - k, py - k); g.lineTo(px + k, py + k); g.moveTo(px + k, py - k); g.lineTo(px - k, py + k); g.stroke(); }
    if (px < -60 || py < -60 || px > sheet.w + 60 || py > sheet.h + 60) return;
    const words = `${SIGN[r.group]} ${r.title}${r.group === 'moved' && r.far ? `: ${String(r.far).replace('.', ',')} м` : ''}`, ys = all.map(q => sheet.toScreen(...q)[1]), high = Math.min(...ys) - 15, low = Math.max(...ys) + 15;
    g.font = `11.5px ${getComputedStyle(document.body).fontFamily}`;
    const half = g.measureText(words).width / 2 + 7, x = Math.min(sheet.w - half - 3, Math.max(half + 41, px));
    for (const y of [high, low, high - 22, low + 22]) {
      const at = [x - half, y - 11, x + half, y + 11];
      if (y < 34 || y > sheet.h - 12 || taken.some(b => at[0] < b[2] && b[0] < at[2] && at[1] < b[3] && b[1] < at[3])) continue;
      taken.push(at); sheet.tag(g, x, y, words, { size: 11.5, ink, line: on ? ink : `${ink}88` }); return;
    }
  }

  function paint(g, sheet) {
    if (!told || !app.data) { sheet.lines(g); return; }
    const p = plan(), next = sheet === after, new_ = told.made && !told.game.parts.includes('map') && !(p && told.game.parts.includes(`in:${place}`)), mine = next ? picked().filter(r => r.edit && isIn(r)) : [], apart = new Set(mine.flatMap(r => [r.edit.op === 'place' ? r.id : r.edit.target]));
    const edits = next ? [...there().filter(e => !apart.has(e.id)), ...(new_ ? app.work.edits.filter(e => !off.has(e.id) && !apart.has(e.id)) : [])] : there();
    ground(g, sheet, p, edits, apart, new_ && !next || next && new_ && off.has('map'));
    const taken = [[0, 0, 0, 0]];
    for (const r of [...mine].sort((a, b) => (b.id === chosen) - (a.id === chosen))) mark(g, sheet, r, taken);
    if (!next && chosen) { const r = rows().find(x => x.id === chosen); if (r && isIn(r)) { const { from } = shapes(r); if (from) { sheet.path(g, from); g.strokeStyle = INK.choice; g.lineWidth = 2.5; g.stroke(); } } }
    if (lead === sheet && together) { const other = next ? before : after, { cx, cz, s, whole } = sheet.view; if (other.view.cx !== cx || other.view.cz !== cz || other.view.s !== s) { Object.assign(other.view, { cx, cz, s, whole }); other.draw(); } }
    if (lead === sheet || lead === null) tell(sheet);
  }
  const make = label => { const sheet = makeSheet({ label, paint, on: { twice: () => fit(), hover: () => { lead = sheet; }, down: p => { lead = sheet; return take(sheet, p); } }, inset: () => [18, 0] }); for (const kind of ['wheel', 'pointerenter', 'focus']) sheet.canvas.addEventListener(kind, () => { lead = sheet; }, { capture: true, passive: true }); return sheet; };
  const before = make('Как было'), after = make('Как станет'), draw = () => { before.draw(); after.draw(); };
  /** A press on a changed thing chooses it in the list. */
  function take(sheet, p) {
    const r = rows().filter(x => x.edit && isIn(x)).find(x => { const { from, to, line } = shapes(x); return !line && [to, from].some(q => q && q.length > 2 && inPolygon(p.x, p.z, q)); });
    if (!r) return false;
    chosen = r.id; app.show(); draw(); list.querySelector(`[data-id="${CSS.escape(r.id)}"]`)?.scrollIntoView({ block: 'nearest' });
    return true;
  }
  function fit() {
    lead = null;
    const p = plan(), all = p ? p.areas.filter(a => a.level === level).flatMap(a => a.polygon) : null, box = p ? all.length ? boxOf(all) : null : app.data?.analysis.bounds;
    if (box) for (const s of [before, after]) s.show(box, { whole: true, edge: 24 });
  }
  /** Both plans go to the place of a change. */
  async function show(r) {
    chosen = r.id;
    if (!isIn(r)) await see(r.house || '', r.level);
    const { from, to } = shapes(r), pts = [...(from || []), ...(to || [])];
    if (pts.length) { const b = boxOf(pts), k = place ? NEAR.house : NEAR.land; lead = null; for (const s of [before, after]) s.show([b[0] - k, b[1] - k, b[2] + k, b[3] + k], { edge: 30, least: s.view.whole }); }
    app.show(); draw();
  }

  // ---- the page ----
  const scale = el('span', { class: 'wp-note' }), shift = el('span', { class: 'wp-note' }), head = el('div', { class: 'wp-send-top' });
  function tell(sheet) {
    const { s, whole } = sheet.view, zoom = `Масштаб ${Math.round(s / whole * 100)} %`, far = `Сдвиг ${n1(sheet.shift)} м`;
    if (scale.textContent !== zoom) scale.textContent = zoom;
    if (shift.textContent !== far) shift.textContent = far;
  }
  const wasWords = el('p', { class: 'wp-note' }), willWords = el('p', { class: 'wp-note' });
  const half = (sheet, title, words) => el('figure', { class: 'wp-half' }, el('div', { class: 'wp-half-pic' }, sheet.canvas, el('figcaption', {}, title)), words);
  const list = el('div', { class: 'wp-send-list' }), foot = el('div', { class: 'wp-gen-foot' }), listHead = el('div', { class: 'wp-head' }), report = el('aside', { class: 'k-panel wp-send-right', 'aria-label': 'Отчёт отправки' });
  const board = el('div', { class: 'wp-send' }, el('section', { class: 'k-panel wp-send-plans', 'aria-label': 'Как было и как станет' }, head, el('div', { class: 'wp-halves' }, half(before, 'Как было', wasWords), half(after, 'Как станет', willWords))),
    el('section', { class: 'k-panel wp-send-box', 'aria-label': 'Список правок' }, listHead, list, foot), report);

  function item(r) {
    const where = r.place || (r.house ? '' : r.edit ? 'снаружи' : '');
    return el('li', { class: `wp-row${r.id === chosen ? ' is-on' : ''}` }, el.check({ checked: !off.has(r.id), 'aria-label': `Отправить: ${r.title}`, on: { change: ev => { if (ev.target.checked) off.delete(r.id); else off.add(r.id); app.show(); draw(); } } }),
      el.action({ class: 'wp-row-main', 'data-id': r.id, 'aria-pressed': String(r.id === chosen), title: 'Показать на планах', on: () => show(r) }, el('span', {}, r.title, el('small', {}, [r.note, where].filter(Boolean).join(' · ')))));
  }
  function paintList() {
    const all = rows();
    setChildren(listHead, el('h2', {}, 'Список правок', told ? el('small', {}, String(all.length)) : null), told && !all.length ? null : el('p', { class: 'wp-note' }, told?.standing ? `Уже в игре: ${count(told.standing, 'правка', 'правки', 'правок')}.` : ''));
    const tops = [...list.querySelectorAll('.wp-list')].map(n => n.scrollTop);
    setChildren(list, wrong ? el('p', { class: 'k-bad' }, wrong) : !told ? el('p', { class: 'wp-note' }, busy) : !all.length ? el('p', { class: 'wp-ok' }, icon('done', 16), told.standing ? ' Всё, что есть на плане, уже в игре.' : ' Правок пока нет: план и сцена одинаковы.')
      : GROUPS.map(([id, words, sign]) => { const mine = all.filter(r => r.group === id); return el('div', { class: `wp-send-group is-${id}`, role: 'group', 'aria-label': words }, el('h3', {}, el('b', {}, sign), ` ${words}`, el('small', {}, String(mine.length))), mine.length ? el('ul', { class: 'wp-list' }, mine.map(item)) : el('p', { class: 'wp-note' }, 'Ничего')); }));
    [...list.querySelectorAll('.wp-list')].forEach((n, i) => { n.scrollTop = tops[i] || 0; });
    const n = picked().length, every = n === all.length;
    foot.hidden = !all.length;
    setChildren(foot, button(busy || (told?.waiting ? 'Отправить заново' : 'Отправить в игру'), { class: 'is-go', disabled: Boolean(busy) || !n, title: n ? '' : 'Отметь хотя бы одну правку', on: () => go() }, 'send'), el('span', { class: 'wp-note wp-send-sum', role: 'status' }, `Отмечено ${n} из ${all.length}${app.work.dirty ? '. Несохранённое сохранится' : ''}`),
      button(every ? 'Снять все' : 'Выбрать все', { on: () => { off = every ? new Set(all.map(r => r.id)) : new Set(); app.show(); draw(); } }, every ? '' : 'done'));
  }

  function paintReport() {
    if (!told) { setChildren(report, el('div', { class: 'wp-head' }, el('h2', {}, 'Отчёт отправки')), el('p', { class: 'wp-chosen wp-about' }, wrong || busy)); return; }
    const { engine, report: r } = told, never = !told.asked && !r, line = (ok, words, sign = '') => el('p', { class: `wp-engine${ok ? ' is-on' : ''}`, role: 'status' }, icon(sign || (ok ? 'done' : 'info'), 16), el('span', {}, words));
    const group = (ok, rows_) => (rows_.length ? el('section', { class: `wp-answer${ok ? '' : ' is-bad'}` }, el('h3', {}, icon(ok ? 'done' : 'warn', 16), ok ? `Сделано: ${rows_.length}` : `Не вышло: ${rows_.length}`), el('ul', {}, rows_.map(x => el('li', {}, x.title, x.message ? el('small', {}, x.message) : null)))) : null);
    const shown = r && (r.mine || !told.waiting);
    setChildren(report, el('div', { class: 'wp-head' }, el('h2', {}, 'Отчёт отправки')), el('div', { class: 'wp-chosen' },
      engine.open ? line(!engine.why, engine.why && told.waiting ? `Unity ждёт: ${engine.why}` : `Unity открыт · сцена «${engine.scene || 'без имени'}»`, engine.why && told.waiting ? 'warn' : '') : line(false, 'Unity сейчас не открыт'),
      engine.old ? el('p', { class: 'wp-warn' }, icon('warn', 16), 'Адаптер в проекте старой версии: замени его файл новым.') : null,
      told.waiting && told.taken ? el('section', { class: 'wp-answer is-wait' }, el('h3', {}, icon(told.taken === 'lost' ? 'warn' : 'send', 16), told.taken === 'lost' ? 'Unity не ответил' : 'Unity применяет правки'), el('p', {}, told.taken === 'lost' ? 'Он взял отправку и прервался: похоже, его закрыли посреди работы. Отправь ещё раз.' : 'Это займёт несколько секунд.')) : null,
      told.waiting && !told.taken ? el('section', { class: 'wp-answer is-wait' }, el('h3', {}, icon('send', 16), 'Отправлено, ждёт Unity'), el('p', {}, told.made ? 'Открой проект игры в Unity: карта соберётся отдельной сценой в Assets/BuildBible/Maps, открытые сцены не изменятся.' : `Открой в Unity сцену «${app.map}»: правки встанут сами через несколько секунд.`), el('div', { class: 'wp-does' }, button('Отозвать', { class: 'is-small', on: cancel }, 'close'))) : null,
      shown ? [el('p', { class: 'wp-kind' }, `Ответ Unity: ${when(r.at)}`), group(true, r.results.filter(x => x.ok)), group(false, r.results.filter(x => !x.ok)), r.error ? el('section', { class: 'wp-answer is-bad' }, el('h3', {}, icon('warn', 16), 'Не вышло'), el('p', {}, `${r.error}. Сцена осталась, какой была.`)) : null, r.results.length || r.error ? null : el('p', { class: 'wp-about' }, 'Менять ничего не пришлось: в сцене всё так и стояло.'),
        r.error ? null : told.unsaved ? el('p', { class: 'wp-about' }, `Сцена в Unity изменена, но не сохранена: посмотри и сохрани её там. Без сохранения правки вернутся в этот список.${r.dirty ? ' До отправки в ней уже была чужая несохранённая работа.' : ''}`) : el('p', { class: 'wp-about' }, `Сцена сохранена: ${r.scene}`)] : null,
      told.moved_there ? el('p', { class: 'wp-about' }, `В Unity руками передвинуто: ${told.moved_there}. Отправка этого не трогает.`) : null,
      !told.waiting && (told.back || told.standing && !rows().length) ? el('div', { class: 'wp-does' }, told.back ? button('Вернуть как было', { on: back }, 'undo') : null, told.standing && !rows().length ? button('Отправить всё заново', { class: 'is-small', title: 'Всё встанет, как на плане, даже то, что в Unity передвинули руками', on: () => go(true) }, 'send') : null) : null,
      told.alone.length ? told.alone.map(h => el('p', { class: 'wp-warn' }, icon('info', 16), `${homeOf(h)}: на плане ${count(h.changed, 'изменение', 'изменения', 'изменений')} стен, дверей или комнат. В сцену они не уходят: этот дом собирает сам проект.`)) : null,
      never || !engine.open ? el('details', { class: 'wp-part wp-connect', open: never && !engine.open }, el('summary', {}, 'Как подключить Unity'), el('ol', {}, el('li', {}, 'Положи файл адаптера в проект игры, в папку Assets/BuildBible/Editor.', el('div', { class: 'wp-does' }, button('Скачать файл', { class: 'is-small', on: adapter }, 'fetch'))), el('li', {}, 'В Unity выбери BuildBible → Мир → Папка обмена… и укажи папку:', el('code', {}, told.folder)), el('li', {}, told.made ? 'Дальше всё само: карта соберётся отдельной сценой.' : 'Открой сцену этой карты. Дальше всё само.'))) : null));
  }

  function paintHead() {
    const p = plan(), homes = app.houses.filter(h => !h.error), n = (house, lv) => rows().filter(r => r.house === house && (!lv || r.level === lv)).length, by = k => (k ? ` · ${k}` : '');
    setChildren(head, tick('Синхронный зум', together, on => { together = on; lead = after; app.show(); draw(); }), scale, shift, el('span', { class: 'wp-send-see' }, el('label', {}, el('span', {}, 'Показать'), choice('Что показать', [['', `Снаружи${by(n(''))}`], ...homes.map(h => [h.house, `${homeOf(h)}${by(n(h.house))}`])], place || '', id => { chosen = ''; see(id); })),
      p && p.levels.length > 1 ? el('label', {}, el('span', {}, 'Этаж'), choice('Этаж', p.levels.map(l => [l.id, `${l.name}${by(n(place, l.id))}`]), level, id => { chosen = ''; see(place, id, true); })) : null, button('', { class: 'is-small is-sign', 'aria-label': 'Весь план', title: 'Весь план', on: fit }, 'full')));
    const now = told?.exported_at;
    wasWords.textContent = !told ? '' : told.made ? (told.game.parts.includes('map') ? 'Сцена этой карты в игре' : 'В игре этой карты ещё нет') : `Сцена Unity${now ? `, ${when(now)}` : ''}`;
    willWords.textContent = !told ? '' : picked().length ? `Отмеченные правки: ${picked().length}` : 'Ничего не отмечено';
  }

  const mode = {
    id: 'send', title: 'Отправка в игру', quiet: true, rail: [], tool: '', step: 1, paint: () => {}, strip: () => [], left: () => [], right: () => [],
    page(host) { if (host.firstChild !== board) setChildren(host, board); for (const [node, how] of [[head, paintHead], [list, paintList], [report, paintReport]]) redraw(node, how); },
    fit() {},
    in() { if (!app.data) return; if (of !== key() || !told) { plans.clear(); if (of && JSON.parse(of)[0] !== app.map) { place = null; off = new Set(); } read(); } else { draw(); wait(); } },
    out() { clearTimeout(timer); },
    changed() { if (app.mode === mode) read(); },
    houses() { if (told && place === null) start(); app.show(); },
    loaded(other) { plans.clear(); if (other) { told = null; wrong = ''; place = null; off = new Set(); met = new Set(); chosen = ''; of = ''; } if (app.mode === mode) read(); },
    get told() { return told; }, get place() { return place; }, get level() { return level; }, get picked() { return picked().map(r => r.id); }, get sheets() { return { before, after }; }, see, show, read, go,
  };
  return mode;
}
