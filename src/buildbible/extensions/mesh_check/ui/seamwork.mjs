// Seams by hand: the pencil proposes a line, the person takes it, moves it or rubs it out; every line taken is saved in BuildBible at once. The rules of the lines
// are in pencil.mjs, here is what the hand does and what is said of it.
import { button, el, number, redraw, setChildren, slider, toast } from '/static/kit/kit.mjs';
import { shape } from './uv/seams.js';
import { ASKED, GONE, OWN } from './geometry.mjs';
import { Drawn, edgesOf, joined, pencil, shifted, steady, straight } from './pencil.mjs';
import { metres } from './rules.mjs';

const SVG = 'http://www.w3.org/2000/svg', plural = (...a) => globalThis.BBWords.plural(...a), RED = [1, .36, .3];
const linesWords = n => `${n} ${plural(n, 'линия', 'линии', 'линий')}`;
const say5 = lines => JSON.stringify([lines.own, lines.gone].map(list => (list || []).map(l => l.points)), (k, v) => (typeof v === 'number' ? Number(v.toPrecision(4)) : v));
/** Lines that were not saved in time — the page was closed, or the server did not answer — wait in the browser for the same model. */
const waiting = path => {
  const key = `bb-seams:${path}`;
  return { get value() { try { return JSON.parse(localStorage.getItem(key)); } catch { return null; } },
    keep(what) { try { localStorage.setItem(key, JSON.stringify(what)); } catch { /* there is no room: then they live only on the screen */ } }, forget() { try { localStorage.removeItem(key); } catch { /* nothing was kept */ } } };
};
const SHORT = 'Линия короче одной грани. Проведите подлиннее или приблизьте модель.';

/** ``stand`` is the large screen: its ``surface`` and ``view``, ``act(name, payload)`` — asks the server, ``lines()`` — the seams anew, ``foot()`` — the line under the
 *  window anew, ``tell(words)`` — a word in it, ``told(look)`` — the seams are saved, ``cut()`` — the pieces are other now. */
export function seamworkOf(stand) {
  const S = { drawn: null, ready: false, line: null, was: null, moving: false, from: null, stroke: null, shown: null, lost: 0, error: '', state: '', pieces: null, timer: 0, count: 0, flying: Promise.resolve(), book: null, wide: 9, near: null };
  const node = el('section', { class: 'ms-part ms-seams', 'aria-label': 'Швы' }), box = el('div', { class: 'ms-seam-acts', role: 'group', 'aria-label': 'Новая линия шва', hidden: true });
  const trail = document.createElementNS(SVG, 'path'), circle = document.createElementNS(SVG, 'circle');
  trail.setAttribute('class', 'ms-pencil'); circle.setAttribute('class', 'ms-brush'); circle.setAttribute('r', 0);

  // ---- the line that waits ----
  const same = (a, b) => a && b && a.loop === b.loop && a.verts.length === b.verts.length && a.verts.every((v, i) => v === b.verts[i]);
  function wait(line, was = S.was) { Object.assign(S, { line, was, shown: null }); paintBox(); stand.lines(); stand.foot(); }
  function accept() {
    const { line, was } = S;
    Object.assign(S, { line: null, was: null, moving: false, from: null, shown: null });
    if (line && !same(line, was) && S.drawn.add(line.part, line, was)) changed(); else { paintBox(); stand.lines(); stand.foot(); }
  }
  function refuse() {
    const { was } = S;
    Object.assign(S, { line: null, was: null, moving: false, from: null, shown: null });
    if (was && S.drawn.rub(was.part, edgesOf(was.part.G, was))) changed(); else { paintBox(); stand.lines(); stand.foot(); }
  }
  /** Leave it as it was before it was taken in hand. */
  function forget() { Object.assign(S, { line: null, was: null, moving: false, from: null, shown: null }); paintBox(); stand.lines(); stand.foot(); }
  function paintBox() {
    box.hidden = !S.line || Boolean(S.stroke);
    if (!S.line) return;
    redraw(box, () => setChildren(box, button('Принять', { class: 'is-small is-go', title: 'Enter', on: accept }, 'tick'),
      button('Подвинуть', { class: 'is-small', 'aria-pressed': String(S.moving), title: 'Возьмитесь за линию и перетащите её', on: () => { S.moving = !S.moving; paintBox(); stand.foot(); } }, 'cursor'),
      button('Стереть', { class: 'is-small', title: S.was ? '' : 'Esc', on: refuse }, 'trash')));
    follow();
  }
  /** The buttons stand beside the line and never on it: right of it, left of it, or — when neither side has room — over or under it.
   *  While a line is led from press to press they keep to the upper edge, out of the way of the next press. */
  function follow() {
    if (box.hidden || !S.line) return;
    const { view } = stand, { part, verts } = S.line, host = view.over, wide = box.offsetWidth, high = box.offsetHeight, seen = verts.map(v => flat(part, v));
    const [[left, right], [top, bottom]] = [0, 1].map(k => seen.reduce(([a, b], p) => [Math.min(a, p[k]), Math.max(b, p[k])], [Infinity, -Infinity])), middle = seen[seen.length >> 1];
    const [x, y] = S.from ? [(host.clientWidth - wide) / 2, 8] : right + 28 + wide <= host.clientWidth ? [right + 20, middle[1] - high / 2] : left - 28 - wide >= 0 ? [left - 20 - wide, middle[1] - high / 2]
      : [(left + right - wide) / 2, top - 28 - high >= 0 || top > host.clientHeight - bottom ? top - 20 - high : bottom + 20];
    const put = (v, room) => Math.round(Math.min(Math.max(v, 8), Math.max(8, room - 8)));
    box.style.transform = `translate(${put(x, host.clientWidth - wide)}px, ${put(y, host.clientHeight - high)}px)`;
  }

  // ---- what the cursor is over ----
  const place = (part, v) => [0, 1, 2].map(k => part.G.P[v * 3 + k]);
  const flat = (part, v) => { const s = stand.surface.screen(place(part, v)); return [s.x, s.y]; };
  function aside([x, y], [ax, ay], [bx, by]) { const dx = bx - ax, dy = by - ay, l = dx * dx + dy * dy, t = l ? Math.min(1, Math.max(0, ((x - ax) * dx + (y - ay) * dy) / l)) : 0; return Math.hypot(x - ax - dx * t, y - ay - dy * t); }
  /** Seams seen under a round spot of the window: ``[[part, edge, distance]]``, the nearest first. */
  function under(at, radius, name = 'seam') {
    const out = new Map();
    for (const [part, faces] of stand.surface.under(...at, radius)) for (const f of faces) for (let k = 0; k < 3; k += 1) {
      const e = part.G.fe[f * 3 + k];
      if (!part[name][e] || part.G.hard[e] || out.has(e * 1024 + stand.surface.parts.indexOf(part))) continue;
      const d = aside(at, flat(part, part.G.ev[e * 2]), flat(part, part.G.ev[e * 2 + 1]));
      if (d <= radius + 1) out.set(e * 1024 + stand.surface.parts.indexOf(part), [part, e, d]);
    }
    return [...out.values()].sort((a, b) => a[2] - b[2]);
  }
  /** The line of seams under the cursor, from fork to fork. */
  function lineUnder(at, own) {
    const [first] = under(at, 9, own ? 'own' : 'seam');
    if (!first) return null;
    const [part, e] = first, key = `${S.count} ${stand.surface.parts.indexOf(part)} ${own}`;
    if (S.near?.key !== key || !S.near.edges.has(e)) { const line = S.drawn.lineAt(part, e, own); S.near = line && { key, line: { part, ...line }, edges: new Set(edgesOf(part.G, line)) }; }
    return S.near?.line || null;
  }
  /** The vertex nearest to a place; one of a seam draws a little farther. */
  function vertexAt({ part, face, at }) {
    const own = [0, 1, 2].map(k => part.G.F[face * 3 + k]), near = v => Math.hypot(...place(part, v).map((c, k) => c - at[k])), reach = 14 * stand.surface.pixel(at);
    const on = own.concat(under([stand.surface.screen(at).x, stand.surface.screen(at).y], 12).filter(r => r[0] === part).flatMap(r => [part.G.ev[r[1] * 2], part.G.ev[r[1] * 2 + 1]]).filter(v => near(v) <= reach).map(v => -v - 1));
    let best = own[0], d = Infinity;
    for (const v of on) { const real = v < 0 ? -v - 1 : v, l = near(real) - (v < 0 ? reach : 0); if (l < d) { d = l; best = real; } }
    return best;
  }

  // ---- the hands ----
  /** Is there something to draw on: what was saved must be read first, or it would be written over. */
  const ready = () => { if (!S.ready) stand.tell(S.error ? `Рисовать пока нельзя. ${S.error}` : 'Швы ещё читаются…'); return S.ready; };
  const sample = at => { const hit = stand.surface.pick(...at, 0); return hit && { ...hit, x: at[0], y: at[1], px: stand.surface.pixel(hit.at) }; };
  function grab(at) {
    const { line } = S;
    if (!S.moving || !line) return false;
    const seen = line.verts.map(v => flat(line.part, v)), to = p => Math.hypot(p[0] - at[0], p[1] - at[1]);
    if (!seen.some((p, i) => (i + 1 < seen.length || line.loop) && aside(at, p, seen[(i + 1) % seen.length]) < 18)) return false;
    const best = seen.reduce((n, p, i) => (to(p) < to(seen[n]) ? i : n), 0);
    S.stroke = { grab: best, line }; paintBox();
    return true;
  }
  function pull(at) {
    const hit = stand.surface.pick(...at, 0), { line, grab: i } = S.stroke;
    if (hit?.part !== line.part) return;
    const next = shifted(line.part, line, i, vertexAt(hit));
    if (!same(next, S.line)) { S.line = { part: line.part, ...next }; stand.lines(); }
  }
  const drop = () => { S.stroke = null; trail.setAttribute('d', ''); paintBox(); };
  const pen = { id: 'pencil', words: 'Карандаш', sign: 'pencil', key: 'KeyP', letter: 'P', part: true,
    get hint() { return S.moving ? 'Возьмитесь за линию и тяните: она пойдёт через новое место.' : S.line ? 'Линия легла на рёбра. Примите её, подвиньте или сотрите; новая линия примет эту сама.' : 'Проведите линию там, где должен пройти шов. Она сама ляжет на ближайшие рёбра.'; },
    down({ at, hit }) {
      if (!ready() || grab(at)) return;
      if (S.line) accept();
      const first = hit && sample(at) || hit && { ...hit, x: at[0], y: at[1], px: stand.surface.pixel(hit.at) };
      S.stroke = { samples: first ? [first] : [], path: [at] };
    },
    move({ at }) {
      const { stroke } = S;
      if (!stroke) return;
      if (stroke.line) { pull(at); return; }
      const last = stroke.path.at(-1), long = Math.hypot(at[0] - last[0], at[1] - last[1]), many = Math.ceil(long / 4);
      if (long < 2) return;
      for (let i = 1; i <= many; i += 1) { const one = sample(last.map((v, k) => v + (at[k] - v) * i / many)); if (one) stroke.samples.push(one); }
      stroke.path.push(at); trail.setAttribute('d', `M${stroke.path.map(p => p.map(v => v.toFixed(1)).join(' ')).join('L')}`);
    },
    up() {
      const { stroke } = S;
      if (!stroke) return;
      drop();
      if (stroke.line) { stand.lines(); stand.foot(); return; }
      const part = steady(stroke.samples)[0]?.part, line = part && pencil(part, stroke.samples);
      if (line) wait({ part, ...line }, null); else if (stroke.path.length > 1) stand.tell(stroke.samples.length ? SHORT : 'Линия прошла мимо модели.');
    }, cancel: drop, leave() { drop(); if (S.line) accept(); } };

  const seam = { id: 'seam', words: 'Шов', sign: 'stretch', key: 'KeyS', letter: 'S', part: true,
    get hint() { return S.moving ? pen.hint : S.was ? 'Линия выбрана: подвиньте её, сотрите или щёлкните дальше, чтобы повести от неё новую.' : S.from ? 'Щёлкайте дальше: между точками линия ляжет по рёбрам. Enter — принять.' : 'Щёлкайте от точки к точке. Щелчок по нарисованной линии выбирает её.'; },
    down({ at, hit }) { if (ready() && !grab(at) && hit) S.stroke = { hit, at }; },
    move({ at }) { if (S.stroke?.line) pull(at); },
    up() {
      const { stroke } = S;
      if (!stroke) return;
      drop();
      if (stroke.line) { stand.lines(); stand.foot(); return; }
      const { part } = stroke.hit, v = vertexAt(stroke.hit), begun = S.from && S.from.part === part;
      if (!begun) {
        if (S.line) accept();
        const mine = lineUnder(stroke.at, true);
        S.from = { part, v };
        if (mine) wait(mine, mine); else { stand.lines(); stand.foot(); }
        return;
      }
      if (v === S.from.v) { if (S.line && !S.was) accept(); return; }
      const more = straight(part, S.from.v, v), line = more && joined(S.was || !S.line ? { verts: [S.from.v] } : S.line, more);
      if (!line) { stand.tell('Между этими точками нет пути по граням: это разные куски модели.'); return; }
      S.from = line.loop ? null : { part, v };
      wait({ part, ...line }, null);
    },
    hover({ at, hit }) { show(S.moving || !hit || !S.ready ? null : S.from ? way(hit) : tinted(lineUnder(at, true), OWN)); },
    cancel: drop, leave() { show(null); drop(); if (S.line) accept(); S.from = null; } };
  /** Where the seam would go if he pressed here. On a heavy mesh it is not shown: the hand would wait for it. */
  function way(hit) {
    const { part, v } = S.from;
    if (hit.part !== part || part.G.ne > 400_000) return null;
    const to = vertexAt(hit);
    if (S.shown?.to === to && S.shown.from === v) return S.shown;
    const path = straight(part, v, to);
    return path && { part, edges: edgesOf(part.G, { verts: path }), colour: ASKED, wide: .6, to, from: v };
  }
  const tinted = (line, colour) => line && { part: line.part, edges: edgesOf(line.part.G, line), colour, wide: 1.5, line };
  function show(what) {
    if (S.shown === what || what?.line && S.shown?.line === what.line) return;
    S.shown = what; stand.lines();
  }

  const eraser = { id: 'eraser', words: 'Ластик', sign: 'eraser', key: 'KeyE', letter: 'E', part: true,
    hint: 'Щёлкните по шву, чтобы убрать его целиком, или трите по нему. Швы самой модели при этом зашиваются.',
    down({ at }) { if (!ready()) return; if (S.line) forget(); S.stroke = { at, last: at, rubbed: false }; },
    move({ at }) {
      const { stroke } = S;
      if (!stroke || !stroke.rubbed && Math.hypot(at[0] - stroke.at[0], at[1] - stroke.at[1]) < 5) return;
      const many = Math.max(1, Math.ceil(Math.hypot(at[0] - stroke.last[0], at[1] - stroke.last[1]) / S.wide));
      show(null); ring(at);
      let any = false;
      for (let i = 0; i <= many; i += 1) for (const [part, e] of under(stroke.last.map((v, k) => v + (at[k] - v) * i / many), S.wide)) if (S.drawn.rub(part, [e], stroke.rubbed)) { stroke.rubbed = any = true; }
      stroke.last = at;
      if (any) { S.count += 1; stand.lines(); }
    },
    up({ at }) {
      const { stroke } = S;
      drop();
      if (!stroke) return;
      if (stroke.rubbed) { changed(); return; }
      const line = Math.hypot(at[0] - stroke.at[0], at[1] - stroke.at[1]) < 5 && lineUnder(at, false);
      show(null);
      if (line && S.drawn.rub(line.part, edgesOf(line.part.G, line))) changed();
    },
    hover({ at, hit }) { ring(at); show(hit && S.ready ? tinted(lineUnder(at, false), RED) : null); },
    cancel: end, leave() { show(null); ring(null); end(); } };
  /** The hand is taken away in the middle of a stroke: what the eraser has rubbed out by then stays rubbed out. */
  function end() { const rubbed = S.stroke?.rubbed; drop(); if (rubbed) changed(); }
  function ring(at) { circle.setAttribute('r', at ? S.wide : 0); if (at) { circle.setAttribute('cx', at[0]); circle.setAttribute('cy', at[1]); } }
  const size = slider('Размер ластика', { min: 4, max: 60, step: 1, value: S.wide, say: v => `${v}`, change: v => { S.wide = v; } });
  size.classList.add('ms-brush-size');

  // ---- after every change ----
  function changed() {
    S.count += 1; S.state = 'going'; S.error = ''; S.book.fresh = false;
    paintBox(); stand.lines(); stand.foot(); paint();
    clearTimeout(S.timer); S.timer = setTimeout(() => { weigh(); save(); }, 350);
  }
  /** Into how many pieces the model falls by these seams, and how many of them cannot be laid flat yet. */
  function weigh() {
    if (!S.drawn) return;
    S.pieces = null;
    if (any()) {
      let count = 0, open = 0;
      S.parts = S.drawn.parts.map(p => {
        const s = shape(p.G, p.seam), mine = new Set();
        for (let e = 0; e < p.G.ne; e += 1) if (p.own[e] || p.gone[e]) for (const f of [p.G.ef[e * 2], p.G.ef[e * 2 + 1]]) if (f >= 0) mine.add(s.id[f]);
        count += s.count; for (const i of mine) if (s.chi[i] !== 1) open += 1;
        return s.id;
      });
      S.pieces = { count, open };
    }
    paint(); stand.cut();
  }
  const any = () => Boolean(S.drawn?.parts.some(p => p.own.includes(1) || p.gone.includes(1)));
  /** One saving at a time; ``book`` — what this model's seams were read or saved as: it lives on after the screen has turned to another model. */
  function save() {
    clearTimeout(S.timer);
    const { book, drawn } = S;
    if (!drawn || !S.ready || book.fresh || book.busy) return;
    S.state = 'going'; S.error = ''; paint();
    S.flying = send(book, drawn.record()).then(() => { if (S.book === book) { S.lost = 0; S.state = 'kept'; } }, e => { if (S.book === book) Object.assign(S, { state: 'bad', error: e.message }); else lostOf(book, e); })
      .then(() => { if (S.book !== book) return; paint(); if (S.state === 'kept' && !book.fresh) save(); });
  }
  async function send(book, lines) {
    const kept = waiting(book.key);
    book.busy = true; book.fresh = true; kept.keep({ version: book.version, ...lines });
    try { const look = await stand.act('seams', { path: book.path, version: book.version, stamp: book.stamp, ...lines }); book.version = look.seams.version; kept.forget(); stand.told(look); } catch (e) { book.fresh = false; throw e; } finally { book.busy = false; }
  }
  const lostOf = (book, e) => toast(`Швы модели ${book.path.split('/').at(-1)} не сохранились: ${e.message}. Они остались в этом браузере и сохранятся, когда вы снова откроете модель.`, true);
  const unsaved = () => S.drawn && S.ready && !S.book.fresh;
  addEventListener('pagehide', () => { if (unsaved()) waiting(S.book.key).keep({ version: S.book.version, ...S.drawn.record() }); });
  const undo = () => { if (S.line) { forget(); return; } if (S.drawn?.undo()) changed(); }, redo = () => { if (S.drawn?.redo()) changed(); };

  /** Two ways to begin with a model whose own seams are of no use: take them all off, or let the computer look for better ones. */
  function wide(go, words) { if (!ready()) return; if (S.line) accept(); if (go()) { changed(); stand.tell(words); } else stand.tell('Менять нечего.'); }
  function paint() {
    const { drawn } = S, own = drawn?.lines('own') || [], gone = drawn?.lines('gone') || [], many = S.pieces, off = stand.busy ? 'true' : null;
    node.hidden = !drawn;
    redraw(node, () => setChildren(node, el('h3', {}, 'Свои швы'), own.length || gone.length ? el('dl', { class: 'ms-facts' },
      own.length ? [el('dt', {}, 'Нарисовано'), el('dd', {}, `${linesWords(own.length)}, ${metres(drawn.long('own'))}`)] : null, gone.length ? [el('dt', {}, 'Зашито'), el('dd', {}, `${linesWords(gone.length)}, ${metres(drawn.long('gone'))}`)] : null,
      many ? [el('dt', { title: 'На столько частей эти швы делят модель' }, 'Кусков станет'), el('dd', {}, number(many.count, 0))] : null) : el.note({}, 'Возьмите «Карандаш» и проведите там, где должен пройти шов.'),
    many?.open ? el.note({}, `${many.open} ${plural(many.open, 'кусок', 'куска', 'кусков')} ещё не ${plural(many.open, 'ляжет', 'лягут', 'лягут')} на плоскость, как рукав без шва вдоль: ${plural(many.open, 'ему', 'им', 'им')} нужен ещё один надрез.`) : null,
    el('div', { class: 'ms-more' }, button('Предложить швы', { class: 'is-small', 'aria-disabled': off, title: 'Компьютер найдёт, где резать: по изгибам и острым граням, чтобы каждый кусок лёг на плоскость. Линии займут место нынешних, поправить их можно теми же инструментами', on: () => { if (!stand.busy && ready()) { if (S.line) accept(); stand.propose(); } } }, 'spark'),
      drawn?.parts.some(p => p.found.some((v, e) => v && !p.G.hard[e] && !p.gone[e])) ? button('Зашить все швы', { class: 'is-small', 'aria-disabled': off, title: 'Прежние швы модели уйдут, останутся только нарисованные. Вернуть — Ctrl+Z', on: () => { if (!stand.busy) wide(() => drawn.sew(), 'Прежние швы зашиты. Теперь шов будет только там, где вы его проведёте.'); } }, 'eraser') : null),
    S.lost ? el.note({}, `Модель записана заново. ${linesWords(S.lost)} на новой сетке не ${plural(S.lost, 'нашла', 'нашли', 'нашли')} места.`) : null,
    S.late ? el.note({}, S.late) : null,
    S.state === 'bad' ? el('p', { class: 'k-bad', role: 'alert' }, `Швы не сохранились: ${S.error} `, button('Сохранить снова', { class: 'is-small', on: save })) : S.state ? el('p', { class: 'ms-kept', role: 'status' }, S.state === 'kept' ? 'Сохранено в BuildBible' : 'Сохраняю…') : null));
  }

  return {
    node, hands: [pen, seam, eraser], over: [box], drawn: [trail, circle], follow, any, undo, redo,
    get pieces() { return S.parts; },
    /** A line is drawn and not taken yet. Another hand taken up takes it. */
    get waits() { return Boolean(S.line); },
    /** For the errand to an agent: how many lines and how long, drawn and sewn up. */
    get told() { const say = name => { const n = S.drawn?.lines(name).length || 0; return n ? `${linesWords(n)}, ${metres(S.drawn.long(name))}` : ''; }; return { own: say('own'), gone: say('gone') }; },
    /** Seams worked out by the computer. */
    put(seams) { wide(() => S.drawn.put(seams), 'Швы предложены. Лишние сотрите «Ластиком», свои проведите «Карандашом».'); },
    paint,
    /** The lines for the surface: his own, the one that waits, the one under the cursor. */
    own: () => (S.drawn?.parts || []).flatMap(p => { const out = []; for (let e = 0; e < p.G.ne; e += 1) if (p.own[e]) out.push([p, e, OWN]); return out; }),
    live() {
      const rows = [], { line, shown } = S;
      if (line) {
        const { G } = line.part;
        let along = 0;
        for (let i = 0; i + (line.loop ? 0 : 1) < line.verts.length; i += 1) { const a = line.verts[i], [e] = edgesOf(G, { verts: [a, line.verts[(i + 1) % line.verts.length]] }); if (e === undefined) continue; rows.push([line.part, e, ASKED, 1, along, G.ev[e * 2] !== a]); along += G.len[e]; }
      }
      if (shown) for (const e of shown.edges) rows.push([shown.part, e, shown.colour, shown.wide]);
      return rows;
    },
    /** The places that are told by a dot: the ends of the line that waits. */
    dots() {
      const { line, from } = S, spot = (part, v, size) => [place(part, v), ASKED, size];
      return [...(line && !line.loop ? [spot(line.part, line.verts[0], 11), spot(line.part, line.verts.at(-1), 11)] : []), ...(from && !line ? [spot(from.part, from.v, 12)] : [])];
    },
    onMap: () => [...(S.drawn?.lines('own') || []).map(l => ({ part: l.part, edges: l.edges, colour: OWN })), ...(S.drawn?.lines('gone') || []).map(l => ({ part: l.part, edges: l.edges, colour: GONE })), ...(S.line ? [{ part: S.line.part, edges: edgesOf(S.line.part.G, S.line), colour: ASKED, dash: true }] : [])],
    acts(tool) {
      const { drawn } = S, here = [pen, seam, eraser].some(h => h.id === tool);
      if (!drawn || !here && !drawn.past.length && !drawn.next.length) return [];
      return [tool === 'eraser' ? size : null, button('', { class: 'is-sign', title: 'Отменить — Ctrl+Z', 'aria-label': 'Отменить', disabled: !drawn.past.length && !S.line, on: undo }, 'undo'), button('', { class: 'is-sign ms-redo', title: 'Вернуть — Ctrl+Y', 'aria-label': 'Вернуть', disabled: !drawn.next.length, on: redo }, 'undo')];
    },
    escape() { if (S.stroke) { end(); return true; } if (S.moving) { S.moving = false; paintBox(); stand.foot(); return true; } if (S.line || S.from) { forget(); return true; } return false; },
    enter() { if (!S.line) return false; accept(); return true; },
    /** A model has been taken apart: its edges can be drawn on, though what was saved is still being read. */
    begin(parts, path) { Object.assign(S, { drawn: new Drawn(parts), book: { path, key: `${stand.project}:${path}`, stamp: stand.stamp, version: 0, fresh: true, busy: false }, ready: false, lost: 0, late: '', error: '', state: '', pieces: null, parts: null, near: null }); paint(); },
    come({ seams }) {
      const { book } = S, kept = waiting(book.key), had = kept.value, mine = had && had.version === seams.version;
      book.version = seams.version; S.lost = S.drawn.load(mine ? had : seams); S.ready = true; S.count += 1;
      if (mine) { book.fresh = false; S.late = 'Швы, которые в прошлый раз не успели сохраниться, на месте.'; } else if (had) { kept.forget(); if (say5(had) !== say5(seams)) S.late = 'В прошлый раз швы сохранились не все, а потом их изменили в другом окне. Здесь — сохранённые.'; }
      weigh(); stand.lines(); stand.foot(); save();
    },
    failed(words) { S.error = words; },
    /** Another model, or none. What is not saved yet is sent now. */
    leave() {
      if (S.line) accept();
      end(); clearTimeout(S.timer);
      const { book, drawn } = S;
      if (drawn && S.ready && !book.fresh) { const lines = drawn.record(); if (book.busy) S.flying = S.flying.then(() => send(book, lines)).catch(e => lostOf(book, e)); else save(); }
      Object.assign(S, { drawn: null, book: null, ready: false, line: null, was: null, moving: false, from: null, stroke: null, shown: null, state: '', pieces: null, parts: null, near: null }); trail.setAttribute('d', ''); box.hidden = true; paint();
    },
    /** The last saving has ended: what is read after it is fresh. */
    settled: () => S.flying,
  };
}
