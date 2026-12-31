// «Проверка карты»: everyone who lives in the place walks it. Where they get, how long it takes, what stops them — on the plan, in plain words and by their own eyes.
import { button, chips, el, icon, segmented, slider, slides } from '/static/kit/kit.mjs';
import { inPolygon, n1, n2 } from './geometry.mjs';
import { choice, facts, homeOf } from './parts.mjs';
import { freeAhead, maskOf, nearest, wayOf } from './passing.mjs';
import { floorAt, levelOf, outlineOf, roomAt } from './plan.mjs';
import { INK } from './sheet.mjs';
import { walker } from './walk.mjs';

const TONES = ['#4fd6e6', '#57d490', '#ffb454', '#c79bf2', '#6fa8f5', '#ff8fb1'], RED = '#ff6a58', AMBER = '#ffb454';
const time = s => (s < 90 ? `${s} с` : `${Math.floor(s / 60)} мин ${s % 60 ? `${s % 60} с` : ''}`.trim());

export function check(app) {
  const inner = () => app.modes.get('house'), outer = () => app.modes.get('district'), { sheet } = app;
  let place = null, answer = null, asked = '', busy = '', wrong = '', who = '', shown = null, only = 'all', from = '', to = '', at = null, masks = {}, way = [], solids = '', tints = new Map(), count = 0, spots = [];
  const eyes = walker({ moved: walked }), said = el('div', { class: 'wp-facts-of' });
  const start = button('Старт', { class: 'is-small is-go', on: () => eyes.go() }, 'play'), stop = button('Стоп', { class: 'is-small', on: () => eyes.stop() }, 'pause');

  /** The plan shows the floor of the one who walks: it changes with them, and the owner may look at another in between. */
  let floorOf = '';
  function walked(me, going, stood) {
    if (!stood && place && me.level !== floorOf && me.level !== level()) inner().pickLevel(me.level);
    floorOf = me.level; tell(); app.draw();
  }

  const plan = () => (place ? inner().plan : null), level = () => (place ? inner().level : ''), body = () => answer?.bodies.find(b => b.id === who) || answer?.bodies[0] || null;
  const tone = id => TONES[Math.max(0, answer.bodies.findIndex(b => b.id === id)) % TONES.length];
  /** What is checked: the house, or the district with the house that is changed and not saved yet. */
  const asking = () => ({ house: place, edits: app.work.edits, ...(place ? { changes: app.work.changes } : app.work.changesDirty ? { drawn: { house: inner().house, changes: app.work.changes } } : {}) });
  const key = () => JSON.stringify([app.map, from, to, asking()]), stale = () => Boolean(answer) && asked !== key();
  const ground = (x, z) => app.ground(x, z) ?? 0, marks = () => app.data?.points || [];

  // ---- the check itself ----
  async function run() {
    if (!app.data || place === null) return;
    const mine = count += 1, now = key(), first = !answer, keep = asking();
    busy = 'Прохожу план…'; wrong = ''; app.show();
    try {
      const got = await app.act('check', { ...keep, route: from || to ? { from, to } : undefined });
      if (mine !== count) return;
      answer = got; asked = now; at = null; shown ||= new Set(got.bodies.map(b => b.id)); if (!got.bodies.some(b => b.id === who)) who = got.bodies.find(b => b.height > 1.4)?.id || got.bodies[0]?.id || '';
      tints = new Map(); spots = [];
      follow();
      const view = JSON.stringify([app.map, keep]);
      if (view !== solids) {
        const boxes = (await app.act('solids', keep)).solids; if (mine !== count) return;
        if (place) eyes.house(boxes); else eyes.district(boxes, app.data);
        solids = view;
      }
      eyes.marks(red());
    } catch (e) { if (mine !== count) return; wrong = e.message; answer = null; }
    busy = ''; app.show(); app.draw();
    if (first && answer && sheet.view.s === sheet.view.whole) mode.fit();      // the bar over the plan has grown by the ways of those who walked
  }

  /** The one who walks: the floors under them, their way, and their first place. */
  function follow() {
    const b = body(); if (!b) return;
    masks = Object.fromEntries(Object.entries(b.floors).map(([id, f]) => [id, maskOf(f)]));
    way = wayOf(b.route, plan(), ground);
    eyes.be(b, masks, plan(), way);
    const first = way[0]; if (first) eyes.stand({ x: first.x, y: first.y, z: first.z, level: first.level }, Math.atan2(way[1] ? way[1].x - first.x : 0, way[1] ? way[1].z - first.z : 1));
  }

  /** What is found, as volumes for the eyes of the one who walks. */
  function red() {
    const p = plan();
    return answer.problems.filter(q => q.at).map(q => {
      const o = p && q.ref?.list === 'links' && p.links.find(l => l.id === q.ref.id), y = p ? floorAt(p, q.level, ...q.at) : ground(...q.at);
      if (o) { const tall = Math.min(o.height || 2.1, 2.4), size = o.axis === 'x' ? [p.wall + .06, tall, o.width] : [o.width, tall, p.wall + .06]; return { at: [q.at[0], y + (o.sill || 0) + tall / 2, q.at[1]], size }; }
      return q.kind === 'house-noway' ? null : { at: [q.at[0], y + .05, q.at[1]], size: [.8, .1, .8] };
    }).filter(Boolean);
  }

  // ---- the drawing ----
  /** Where a body gets to, as a veil over the plan: painted once for a floor. */
  function veil() {
    const m = masks[level()]; if (!m) return null;
    const name = `${who}:${level()}`;
    if (!tints.has(name)) {
      const c = el('canvas', { width: m.w, height: m.h }), g = c.getContext('2d'), img = g.createImageData(m.w, m.h), hue = tone(who).match(/\w\w/g).map(v => parseInt(v, 16));
      for (let k = 0; k < m.data.length; k++) { const v = m.data[k], o = ((m.h - 1 - Math.floor(k / m.w)) * m.w + k % m.w) * 4; if (v) img.data.set(v === 2 ? [...hue, 46] : [255, 90, 74, 120], o); }
      g.putImageData(img, 0, 0); tints.set(name, { c, m });
    }
    return tints.get(name);
  }
  function under(g) {
    const v = answer && !stale() && veil(); if (!v) return;
    const [px, py] = sheet.toScreen(v.m.x, v.m.z + v.m.h * v.m.cell); g.imageSmoothingEnabled = false; g.drawImage(v.c, px, py, v.m.w * v.m.cell * sheet.view.s, v.m.h * v.m.cell * sheet.view.s);
  }
  function over(g) {
    if (!answer || stale()) return;
    const lv = level();
    answer.bodies.forEach((b, i) => {
      if (!shown.has(b.id) || !b.route) return;
      const shift = (i - (answer.bodies.length - 1) / 2) * 3;   // the ways of several lie side by side
      for (const part of b.route.parts) {
        if (part.level !== lv || part.points.length < 2) continue;
        g.save(); g.translate(shift, shift); g.setLineDash(b.id === who ? [9, 5] : [3, 5]); g.strokeStyle = tone(b.id); g.lineWidth = b.id === who ? 3 : 2; g.lineJoin = 'round'; sheet.path(g, part.points, false); g.stroke(); g.setLineDash([]);
        const [a, c] = part.points.slice(-2).map(p => sheet.toScreen(...p)), r = Math.atan2(c[1] - a[1], c[0] - a[0]); g.fillStyle = tone(b.id); g.beginPath(); g.moveTo(...c); g.lineTo(c[0] - 11 * Math.cos(r - .4), c[1] - 11 * Math.sin(r - .4)); g.lineTo(c[0] - 11 * Math.cos(r + .4), c[1] - 11 * Math.sin(r + .4)); g.fill(); g.restore();
      }
    });
    spots = [];
    const taken = [];
    for (const q of [...listed()].reverse()) {
      if (!q.at || q.level !== lv) continue;
      const [px, py] = sheet.toScreen(...q.at), c = q.sign === 'bad' ? RED : AMBER, mine = q.id === at, r = mine ? 17 : 12;
      g.beginPath(); g.arc(px, py, r, 0, 7); g.fillStyle = `${c}38`; g.fill(); g.strokeStyle = c; g.lineWidth = mine ? 3 : 2; g.stroke();
      spots.push([px, py, r + 5, q.id]);
      const half = q.title.length * 3.4 + 8, box = [px - half, py - r - 24, px + half, py - r - 4], hidden = taken.some(b => box[0] < b[2] && b[0] < box[2] && box[1] < b[3] && b[1] < box[3]);
      if (mine || !hidden && sheet.view.s * (place ? 1 : 6) > 14) { taken.push(box); sheet.tag(g, px, py - r - 14, q.title, { size: 11.5, line: c }); }
    }
    const { me } = eyes;
    if (me && me.level === lv) {
      const [px, py] = sheet.toScreen(me.x, me.z), r = Math.max(5, (body()?.width || .4) / 2 * sheet.view.s);
      g.save(); g.translate(px, py); g.rotate(me.yaw); g.beginPath(); g.moveTo(0, 0); g.arc(0, 0, r + 24, -Math.PI / 2 - .55, -Math.PI / 2 + .55); g.closePath(); g.fillStyle = 'rgba(232, 240, 244, .22)'; g.fill(); g.beginPath(); g.arc(0, 0, r, 0, 7); g.fillStyle = tone(who); g.fill(); g.lineWidth = 2; g.strokeStyle = INK.board; g.stroke(); g.restore();
    }
  }
  function paint(g) {
    if (place && plan()) inner().paint(g); else outer().paint(g);
    over(g);
  }

  // ---- what is said ----
  const listed = () => (answer?.problems || []).filter(q => only === 'all' || q.sign === 'bad');
  const names = q => (q.bodies || []).map(id => answer.bodies.find(b => b.id === id)?.name).filter(Boolean);
  const chosenRef = ref => (!ref ? null : ref.list === 'things' ? app.work.find(ref.id) ? { kind: 'edit', id: ref.id } : { kind: 'thing', id: ref.id } : ref.list === 'edits' ? { kind: 'edit', id: ref.id } : ref.list === 'points' ? null
    : ref.list === 'houses' ? { kind: 'house', id: app.data.analysis.houses.find(h => h.group === ref.id)?.id } : { kind: ref.list, id: ref.id });

  function show(q) {
    at = q.id; app.sel = chosenRef(q.ref);
    if (place && q.level && q.level !== level()) inner().pickLevel(q.level);
    app.sel = chosenRef(q.ref);
    const near = place ? 4 : 22;
    sheet.show([q.at[0] - near, q.at[1] - near, q.at[0] + near, q.at[1] + near], { edge: 40 });
    const m = masks[q.level], spot = m && nearest(m, ...q.at, place ? 2 : 6);
    if (m?.at(...spot)) eyes.stand({ x: spot[0], z: spot[1], y: place ? floorAt(plan(), q.level, ...spot) : ground(...spot), level: q.level }, Math.atan2(q.at[0] - spot[0], q.at[1] - spot[1] || 1e-3));
    app.show(); app.draw();
  }
  function mend(q) { const sel = chosenRef(q.ref), lv = q.level; app.go(place ? 'house' : 'district'); if (lv && inner().level !== lv) inner().pickLevel(lv); app.choose(sel); }

  function problems() {
    const rows = listed();
    return [el('div', { class: 'wp-head wp-found' }, el('h2', {}, answer ? `Найдено проблем: ${answer.count}` : 'Проблемы'), answer?.count ? segmented('Какие проблемы показать', [['all', 'Все'], ['bad', 'Критичные']], only, id => { only = id; app.show(); app.draw(); }) : null),
      wrong ? el('p', { class: 'wp-chosen k-bad' }, wrong) : !answer ? el('p', { class: 'wp-chosen wp-about' }, busy || 'План ещё не проверен.')
        : rows.length ? el('ul', { class: 'wp-problems' }, rows.map(q => el('li', { class: `wp-problem ${q.sign === 'bad' ? 'is-bad' : ''} ${q.id === at ? 'is-on' : ''}`, 'data-kind': q.kind, 'data-ref': q.ref?.id },
          el('h3', {}, icon(q.sign === 'bad' ? 'warn' : 'info', 16), q.title), el('p', {}, q.text), q.bodies && answer.bodies.length > 1 ? el('p', { class: 'wp-who' }, q.bodies.length === answer.bodies.length ? 'Касается всех' : `Касается: ${names(q).join(', ')}`) : null,
          el('div', { class: 'wp-does' }, q.at ? button('Показать', { class: 'is-small', on: () => show(q) }, 'eye') : null, button('Исправить', { class: 'is-small', title: q.at ? 'Открыть это место в редакторе' : 'Открыть редактор', on: () => mend(q) }, 'pencil')))))
          : el('div', { class: 'wp-chosen' }, el('p', { class: 'wp-ok' }, answer.count ? 'Критичных проблем нет.' : place ? 'Все проходят везде, где им положено.' : marks().length ? 'Дойти можно до каждого места.' : 'К каждому дому можно подойти.'), answer.bodies.some(b => b.beyond.length) ? el.note({}, answer.bodies.filter(b => b.beyond.length).map(b => `${b.name} не заходит: ${b.beyond.map(id => plan()?.areas.find(a => a.id === id)?.name || id).join(', ')} — туда ведёт только лаз.`).join(' ')) : null)];
  }

  /** What stands before the one who walks. */
  function ahead() {
    const { me } = eyes, m = me && masks[me.level]; if (!m) return null;
    if (me.on || me.stair) return { words: 'лестница', free: true };
    const far = freeAhead(m, me.x, me.z, me.yaw), px = me.x + Math.sin(me.yaw) * (far + body().width / 2 + .08), pz = me.z + Math.cos(me.yaw) * (far + body().width / 2 + .08);
    if (far >= 12) return { words: 'дальше 12 м ничего', free: true };
    const p = plan(), door = p && p.links.find(o => o.level === me.level && Math.abs((o.axis === 'x' ? px : pz) - o.at) < p.wall + .2 && Math.abs((o.axis === 'x' ? pz : px) - o.along) < o.width / 2);
    const thing = p ? inner().standing().find(s => s.level === me.level && s.state !== 'gone' && inPolygon(px, pz, outlineOf(s.t, s.pose))) : null;
    return { words: `${n1(far)} м`, free: eyes.going || far > .35, what: thing?.t.name || (door ? 'дверь' : p ? 'стена' : 'препятствие') };
  }
  function tell() {
    const { me } = eyes, b = body(), a = ahead();
    start.disabled = !way.length || eyes.going; stop.disabled = !eyes.going;
    const room = me && place && roomAt(plan(), me.level, me.x, me.z);
    globalThis.BBControls.setChildren(said, me && b ? facts([['Текущая позиция', place ? me.on || me.stair ? 'Лестница' : room?.name || levelOf(plan(), me.level)?.name || '' : `x ${n1(me.x)}, z ${n1(me.z)}`], ['Препятствие впереди', a ? a.free && !a.what ? a.words : `${a.words} · ${a.what}` : ''], ['Проходимость', el('b', { class: a?.free ? 'is-free' : 'is-shut' }, a?.free ? 'Свободно' : `Закрыто: ${a?.what || ''}`)]]) : null);
  }

  /** The pane is made anew for another who walks and after a check, not for every change of the page. */
  let pane = null, paneOf = '';
  function walk() {
    const b = body(), of = `${count}:${who}:${busy}`;
    if (b && pane && paneOf === of) { tell(); return pane; }
    if (!b) return el('p', { class: 'wp-chosen wp-about' }, 'Здесь будет вид с высоты роста того, кто идёт.');
    tell();
    const hold = (k, words, sign) => el.action({ class: 'wp-step', 'aria-label': words, title: words, on: { pointerdown: ev => { ev.preventDefault(); eyes.press(k, true); }, pointerup: () => eyes.press(k, false), pointerleave: () => eyes.press(k, false), pointercancel: () => eyes.press(k, false) } }, icon(sign, 18));
    paneOf = of;
    return pane = [el('div', { class: 'wp-head' }, el('h2', {}, 'Прогулка глазами персонажа')),
      el('div', { class: 'wp-chosen' }, slides(segmented('Кто идёт', answer.bodies.map(x => [x.id, x.name]), b.id, pickBody), 'Кто идёт'),
        eyes.broken ? el('p', { class: 'k-bad' }, eyes.broken) : el('div', { class: 'wp-view' }, eyes.canvas, el('span', { class: 'wp-pov' }, `${b.name} · рост ${n2(b.height)} м`), el('div', { class: 'wp-pad', role: 'group', 'aria-label': 'Идти самому' }, hold('left', 'Повернуть налево', 'left'), hold('on', 'Идти вперёд', 'up'), hold('back', 'Идти назад', 'down'), hold('right', 'Повернуть направо', 'right'))),
        el('div', { class: 'wp-does' }, start, stop), slider('Скорость', { min: .5, max: 4, step: .5, value: pace, say: v => `×${n1(v)}`, change: v => { pace = v; eyes.pace(v); } }), said,
        el.note({}, 'Старт ведёт по маршруту. Щелчок по плану ставит персонажа туда, стрелки ведут его самого.'))];
  }
  let pace = 1;
  function pickBody(id) { who = id; shown.add(id); follow(); app.show(); app.draw(); }

  /** The row over the plan: who has walked and how long, from where to where, and the sum. */
  function floors() {
    if (!answer) return null;
    const p = plan(), ends = place ? (p?.areas || []).filter(a => p.levels.some(l => l.id === a.level)).map(a => [a.id, `${a.name}`]) : [...marks().map(p => [p.id, p.name]), ...app.data.analysis.houses.map(h => [h.group, app.houseName(h) || h.group])];
    const sign = (id, look, words, glyph) => el('span', { class: `wp-sum ${look}`, 'data-sum': id }, icon(glyph, 15), words);
    return el('div', { class: 'k-panel wp-checked' },
      slides(el('div', { class: 'wp-tiles', role: 'group', 'aria-label': 'Кто проходит' }, answer.bodies.map(b => el.action({ class: 'wp-body', 'data-body': b.id, 'aria-pressed': String(b.id === who), title: `Показать, куда попадает: ${b.name}`, on: () => pickBody(b.id) }, el('i', { style: `background:${tone(b.id)}` }), b.name, el('span', { class: 'wp-tall' }, `(${n2(b.height)} м)`), el('small', {}, b.route ? time(b.route.seconds) : 'пути нет')))), 'Кто проходит'),
      el('div', { class: 'wp-ends' }, el('span', {}, 'Маршрут'), choice('Откуда', [['', place ? 'от входа' : marks().length ? 'от начала пути' : 'от улицы'], ...ends], from, v => { from = v; run(); }), choice('Куда', [['', place ? 'до дальней комнаты' : marks().length ? 'до дальнего места' : 'до дальнего дома'], ...ends], to, v => { to = v; run(); })),
      slides(el('div', { class: 'wp-sums' }, sign('count', answer.bad ? 'is-bad' : answer.count ? 'is-warn' : 'is-good', `Проблем: ${answer.count}`, answer.count ? 'warn' : 'done'), sign('ends', answer.dead_ends ? 'is-warn' : '', `Тупиков: ${answer.dead_ends}`, 'info'), sign('narrow', answer.narrow ? 'is-warn' : '', `Узких дверей: ${answer.narrow}`, 'door'),
        sign('percent', body().percent === 100 ? 'is-good' : 'is-warn', `Проходимость: ${body().percent}\u00a0%`, 'trail')), 'Итог проверки'));
  }

  function strip() {
    const p = plan();
    return [p ? el('label', {}, 'Этаж', choice('Этаж', p.levels.map(l => [l.id, l.name]), level(), id => { inner().pickLevel(id); app.sel = null; app.show(); app.draw(); })) : null,
      answer ? el('div', { class: 'wp-ways' }, el('span', {}, 'Показ путей'), answer.bodies.map(b => el.toggle({}, el.check({ checked: shown.has(b.id), on: { change: ev => { if (ev.target.checked) shown.add(b.id); else shown.delete(b.id); app.draw(); } } }), el('i', { style: `border-color:${tone(b.id)}` }), el('span', {}, b.name)))) : null,
      stale() ? el('span', { class: 'wp-stale' }, 'План изменился после проверки') : null];
  }

  async function go(id) {
    const was = place; place = id; answer = null; from = to = ''; at = null; app.sel = null; app.show();
    const now = await inner().bring(id, was);
    if (app.mode !== mode || place !== id) return;
    place = now; app.keep('checked', now);
    mode.fit(); run();
  }

  const mode = {
    id: 'check', title: 'Проверка карты', clear: true, quiet: true, rail: [], tool: '', step: .05, paint, floors, strip, left: problems, right: walk, run,
    get answer() { return answer; }, get stale() { return stale(); }, get place() { return place; }, get eyes() { return eyes; }, get spots() { return spots; }, show, mend, go,
    top: () => (app.data ? el('div', { class: 'wp-what' }, el('label', {}, el('span', {}, 'Проверить'), choice('Что проверить', [['', 'Район целиком'], ...app.houses.filter(h => !h.error).map(h => [h.house, homeOf(h)])], place || '', id => go(id))), button(busy ? 'Проверяю' : 'Проверить снова', { class: stale() || !answer ? 'is-go' : '', disabled: Boolean(busy), on: run }, 'refresh')) : null),
    hint: () => busy,
    down(p) {
      const near = spots.find(([x, y, r]) => Math.hypot(x - p.px, y - p.py) < r), q = near && answer.problems.find(v => v.id === near[3]);
      if (q) { at = q.id; app.sel = chosenRef(q.ref); app.show(); app.draw(); return true; }
      const m = masks[level()];
      if (answer && !stale() && m?.at(p.x, p.z)) { eyes.stand({ x: p.x, z: p.z, y: place ? floorAt(plan(), level(), p.x, p.z) : ground(p.x, p.z), level: level() }); app.draw(); }
      return false;
    },
    heightAt: (x, z) => (place && plan() ? floorAt(plan(), level(), x, z) : app.ground(x, z)),
    corner: () => { const l = place && plan() && levelOf(plan(), level()); return l ? l.name : ''; },
    changed() { app.show(); },
    houses() { if (place === null || place && !plan()) mode.in(); },
    fit() { if (place) inner().fit(); else outer().fit(); },
    in() {
      app.marks = app.overlay = under;
      const below = app.data && !app.data.analysis.houses.length && !marks().length && app.houses.find(h => !h.error)?.house;      // a dungeon has nothing on the ground to come up to
      const from = { house: inner().house, district: below || '' }[app.came];   // one who comes from the editor of a house checks this house
      if (app.data && app.housesAsked === app.map && from !== undefined && from !== null && place !== null && from !== place) { go(from); return; }
      const want = place ?? from ?? ((app.houses.some(h => h.house === app.kept.checked) ? app.kept.checked : '') || below || '');
      if (place === null || !answer) { if (app.data && app.housesAsked === app.map) go(want); } else { if (place && inner().house !== place) go(place); else if (stale()) run(); else eyes.draw(); }
    },
    out() { eyes.stop(); app.marks = app.overlay = null; },
    loaded(other) { if (other) { place = null; from = to = ''; shown = null; } answer = null; solids = ''; if (app.mode === mode) mode.in(); },
  };
  return mode;
}
