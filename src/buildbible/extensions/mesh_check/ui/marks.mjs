// Remarks right on the model: a place is pressed, ringed or painted over, the words belong to it. An agent gets the place, the numbers of the
// faces and a picture; it answers, and the owner closes the remark or sends it back.
import { button, el, icon, number, redraw, setChildren, slider, toast, when } from '/static/kit/kit.mjs';
import { ranges, unranged, whole, polygons } from './geometry.mjs';
import { TONES } from './surface.mjs';

const STATES = { fix: ['исправить', 'warn'], check: ['агент ответил', 'note'], done: ['готово', 'tick'] };
const SVG = 'http://www.w3.org/2000/svg', plural = (...a) => globalThis.BBWords.plural(...a);
const svg = (tag, attrs) => { const node = document.createElementNS(SVG, tag); for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v); return node; };
export const countWords = n => `${number(n, 0)} ${plural(n, 'грань', 'грани', 'граней')}`;

/** ``stand`` is the large screen: its ``surface`` and ``view``, ``act(name, payload)`` — asks the server, ``paint()`` — the faces anew, ``foot()`` — the line
 *  under the window anew, ``tell(words)`` — a word in that line, ``see(eye)`` — the camera as it was, ``told(look)`` — the remarks have changed. */
export function marksOf(stand) {
  const M = { list: [], picked: null, edit: null, chosen: new Map(), stroke: null, draft: null, radius: 22, away: false, busy: false, stamp: '', turn: 0, typed: null, flying: Promise.resolve() }, drafts = new Map();
  const node = el('section', { class: 'ms-part ms-marks', 'aria-label': 'Пометки' }), pins = el('div', { class: 'ms-pins' }), box = el('form', { class: 'ms-box', hidden: true, 'aria-label': 'Новая пометка' });
  const lines = svg('g', { class: 'ms-leads' }), trail = svg('path', { class: 'ms-trail' }), circle = svg('circle', { class: 'ms-brush', r: 0 });

  // ---- faces in the hand ----
  const total = map => [...map].reduce((n, [part, faces]) => n + polygons(part, faces), 0);
  function add(found, away = false) {
    for (const [part, faces] of found) {
      const mine = M.chosen.get(part) || new Set();
      for (const f of whole(part, new Set(faces))) if (away) mine.delete(f); else mine.add(f);
      if (mine.size) M.chosen.set(part, mine); else M.chosen.delete(part);
    }
    if (M.draft) { if (M.draft.kind === 'point') M.draft.kind = 'faces'; about.textContent = aboutWords(); }
    stand.paint(); stand.foot();
  }
  function drop() { M.chosen = new Map(); M.draft = null; box.hidden = true; box.replaceChildren(); clear(); stand.paint(); stand.foot(); }
  function clear() { M.stroke = null; trail.setAttribute('d', ''); }
  /** The place of a choice of faces: the point of it nearest to its middle, so that it lies on the surface. */
  function middle(map) {
    let area = 0, best = null, near = Infinity;
    const mid = [0, 0, 0], each = go => { for (const [part, faces] of map) for (const f of faces) go(part.G, f); };
    const centre = (G, f) => [0, 1, 2].map(k => (G.P[G.F[f * 3] * 3 + k] + G.P[G.F[f * 3 + 1] * 3 + k] + G.P[G.F[f * 3 + 2] * 3 + k]) / 3);
    each((G, f) => { const c = centre(G, f); area += G.area[f]; for (let k = 0; k < 3; k += 1) mid[k] += c[k] * G.area[f]; });
    each((G, f) => { const c = centre(G, f), d = Math.hypot(...c.map((v, k) => v - mid[k] / (area || 1))); if (d < near) { near = d; best = { at: c, normal: [0, 1, 2].map(k => G.N[f * 3 + k]) }; } });
    return best;
  }

  // ---- the hands ----
  const pathOf = points => `M${points.map(p => p.map(v => v.toFixed(1)).join(' ')).join('L')}`;
  const mark = { id: 'mark', words: 'Пометка', sign: 'pin', key: 'KeyM', letter: 'M', hint: 'Щёлкните по месту или обведите его и напишите, что не так.',
    anywhere: true,   // a ring round an ear begins beside it
    down({ at, hit }) { box.hidden = true; M.stroke = { points: [at], hit }; },
    move({ at }) {
      if (!M.stroke) return;
      const last = M.stroke.points.at(-1);
      if (Math.hypot(at[0] - last[0], at[1] - last[1]) < 3) return;
      M.stroke.points.push(at); trail.setAttribute('d', `${pathOf(M.stroke.points)}Z`);
    },
    up() {
      const { stroke } = M;
      if (!stroke) return;
      const wide = Math.max(...[0, 1].map(k => Math.max(...stroke.points.map(p => p[k])) - Math.min(...stroke.points.map(p => p[k]))));
      clear(); box.hidden = !M.draft;
      if (stroke.points.length < 6 || wide < 10) { if (stroke.hit) write({ kind: 'point', at: stroke.hit.at, normal: stroke.hit.normal, faces: new Map([[stroke.hit.part, whole(stroke.hit.part, new Set([stroke.hit.face]))]]) }); return; }
      const found = stand.surface.within(stroke.points), place = found.size ? middle(found) : null;
      if (!place) { stand.tell('В круг не попало ни одной грани модели.'); return; }
      write({ kind: 'ring', ...place, faces: new Map([...found].map(([part, faces]) => [part, whole(part, faces)])) });
    }, cancel() { clear(); box.hidden = !M.draft; }, leave: clear };
  const face = { id: 'face', words: 'Грань', sign: 'facet', key: 'KeyG', letter: 'G',
    hint: 'Щёлкайте по граням или ведите по ним: они выберутся. Ещё щелчок снимает грань.',
    down({ hit }) { const f = new Map([[hit.part, new Set([hit.face])]]); M.away = Boolean(M.chosen.get(hit.part)?.has(hit.face)); add(f, M.away); },
    move({ at }) { const hit = stand.surface.pick(...at, 0); if (hit && Boolean(M.chosen.get(hit.part)?.has(hit.face)) === M.away) add(new Map([[hit.part, new Set([hit.face])]]), M.away); } };
  const brush = { id: 'brush', words: 'Кисть', sign: 'brush', key: 'KeyB', letter: 'B',
    hint: 'Закрасьте грани, о которых речь. С зажатым Alt кисть стирает.',
    down({ at, ev }) { M.away = ev.altKey; add(stand.surface.under(...at, M.radius), M.away); ring(at); },
    move({ at }) { add(stand.surface.under(...at, M.radius), M.away); ring(at); },
    hover({ at }) { ring(at); }, leave() { ring(null); } },
  size = slider('Размер кисти', { min: 6, max: 90, step: 2, value: M.radius, say: v => `${v}`, change: v => { M.radius = v; } });
  size.classList.add('ms-brush-size');
  function ring(at) { circle.setAttribute('r', at ? M.radius : 0); if (at) { circle.setAttribute('cx', at[0]); circle.setAttribute('cy', at[1]); } }
  /** What stands in the line under the window: the size of the brush, and with faces chosen — how many and what to do with them. */
  function acts(tool) {
    const n = M.draft ? 0 : total(M.chosen);
    return [tool === 'brush' ? size : null, n ? el('span', { class: 'ms-chosen' }, `Выбрано: ${countWords(n)}`) : null,
      n ? button('Написать, что не так', { class: 'is-go', title: 'Enter', on: tellChosen }, 'pin') : null, n ? button('Снять выбор', { title: 'Esc', on: drop }) : null];
  }
  const tellChosen = () => write({ kind: 'faces', ...middle(M.chosen), faces: M.chosen });

  // ---- the words of a new remark ----
  const about = el('p', { class: 'ms-box-about' }), aboutWords = () => (M.draft.kind === 'point' ? 'Место на модели' : countWords(total(M.chosen)));
  /** The words already written go with the new place. */
  function write(place) {
    place.words ??= M.draft?.words;
    M.draft = place; M.chosen = place.faces; M.picked = null; about.textContent = aboutWords();
    const words = el.textArea({ rows: 3, maxlength: 2000, placeholder: 'Что здесь не так?', 'aria-label': 'Что здесь не так', on: { input: () => { place.words = words.value; save.disabled = !words.value.trim(); }, keydown: ev => { if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); send(); } else if (ev.key === 'Escape') { ev.stopPropagation(); drop(); stand.focus(); } } } }, place.words || '');
    const save = button('Сохранить', { class: 'is-small is-go', type: 'submit', disabled: !place.words?.trim(), title: 'Ctrl+Enter' }, 'tick'), said = el('p', { class: 'k-bad', role: 'alert', hidden: true });
    box.onsubmit = ev => { ev.preventDefault(); send(); };
    M.told = bad => { said.textContent = bad; said.hidden = !bad; save.disabled = M.busy; };
    setChildren(box, about, words, said, el('div', { class: 'ms-box-acts' }, save, button('Отмена', { class: 'is-small', on: () => { drop(); stand.focus(); } })));
    box.hidden = false; stand.paint(); stand.foot(); paint(); follow(); words.focus({ preventScroll: true });
  }
  /** One change at a time. Its answer is put on the screen only while the same model stands there: → true; ``null`` — it is saved, but another model is looked at by now, false — it is not. */
  function ask(name, payload) {
    const { turn } = M, { path } = stand, here = () => M.turn === turn, name_ = path.split('/').at(-1);
    M.busy = true;
    const flying = stand.act(name, { path, ...payload }).then(look => { if (here()) { M.busy = false; take(look); return true; } stand.told(look); return null; },
      e => { if (here()) { M.busy = false; throw e; } toast(`Пометка на модели ${name_} не сохранилась: ${e.message}. Откройте модель снова, чтобы повторить.`, true); return false; });
    M.flying = flying.catch(() => {});
    return flying;
  }
  async function send() {
    const { draft } = M, { surface, view, path } = stand, words = draft?.words?.trim();
    if (!words || M.busy) return;
    M.told('');
    if (!surface.parts.some(p => draft.faces.has(p))) Object.assign(draft, { kind: 'point' });
    const { camera, controls } = view.scene.stage, faces = [...draft.faces].map(([part, set]) => ({ part: surface.parts.indexOf(part), name: part.name, ranges: ranges(set) }));
    const asked = { kind: draft.kind, at: draft.at, normal: draft.normal, faces, words, stamp: stand.stamp, eye: { position: camera.position.toArray(), target: controls.target.toArray() } };
    try {
      const saving = ask('mark', { mark: asked, picture: shot(draft) });
      M.told('');   // the button waits for the answer
      const kept = await saving;
      if (kept === null) drafts.delete(path);
      if (!kept) return;
      if (M.draft === draft) drop();
      M.picked = M.list.at(-1)?.id || null; paint(); stand.paint(); stand.focus();
    } catch (e) { if (M.draft === draft) M.told(`Не сохранилось: ${e.message}`); }
  }
  /** What the owner sees at this moment, with the place ringed: an agent looks at the same. */
  function shot({ at }) {
    const { stage } = stand.view.scene, s = stand.surface.screen(at);
    stage.draw();
    const from = stage.renderer.domElement, k = Math.min(1, 1280 / from.width), out = document.createElement('canvas'), g = out.getContext('2d'), scale = from.width * k / stage.host.clientWidth;
    out.width = Math.round(from.width * k); out.height = Math.round(from.height * k);
    g.drawImage(from, 0, 0, out.width, out.height);
    for (const [wide, colour] of [[6 * scale, '#0d151b'], [3 * scale, '#f0b24a']]) { g.lineWidth = wide; g.strokeStyle = colour; g.beginPath(); g.arc(s.x * scale, s.y * scale, 16 * scale, 0, 7); g.stroke(); }
    return out.toDataURL('image/jpeg', .85);
  }

  // ---- the remarks that are ----
  function take(look) { M.list = look.marks; M.stamp = look.stamp; if (!M.list.some(m => m.id === M.picked)) M.picked = null; paint(); stand.told(look); }
  async function change(m, asked) {
    if (M.busy) return;
    try { if (!await ask(asked ? 'mark' : 'unmark', asked ? { mark: { id: m.id, ...asked } } : { id: m.id })) return; M.edit = null; M.typed = null; } catch (e) { toast(`Пометка не изменилась: ${e.message}`, true); }
    paint(); stand.paint();
  }
  function pick(m, go = true) {
    if (M.draft && !M.draft.words?.trim()) drop();
    M.picked = M.picked === m.id && go ? null : m.id; M.edit = null;
    if (M.picked && go) stand.see(m.eye);
    paint(); stand.paint();
  }
  /** Numbers of faces belong to the file they were taken from: of another one they would light a wrong place. */
  const facesOf = m => (m.changed ? new Map() : new Map(m.faces.filter(one => stand.surface.parts[one.part]).map(one => [stand.surface.parts[one.part], unranged(one.ranges).filter(f => f < stand.surface.parts[one.part].G.nf)])));

  function card(m) {
    const [state, sign] = STATES[m.state], open = m.id === M.picked, by = m.answer?.by === 'owner' ? '' : (m.answer?.by || '').replace(/^agent:/, '');
    const edit = open && M.edit === m.id ? el.textArea({ rows: 3, maxlength: 2000, 'aria-label': 'Слова пометки', on: { input: () => { M.typed = { id: m.id, words: edit.value }; } } }, M.typed?.id === m.id ? M.typed.words : m.words) : null;
    return el('li', { class: 'ms-mark', 'data-state': m.state, 'aria-current': open ? 'true' : null }, el.action({ class: 'ms-mark-head', 'data-id': m.id, 'aria-expanded': String(open), title: 'Показать место на модели', on: () => pick(m) },
      el('span', { class: 'ms-num' }, String(m.n)), el('span', { class: 'ms-mark-words' }, el('b', {}, m.words), el('small', {}, state, m.kind === 'point' || !m.count ? '' : ` • ${m.kind === 'ring' ? 'обведено' : 'закрашено'}`)), icon(sign, 16)),
    m.answer ? el('p', { class: 'ms-answer' }, el('b', {}, by ? `Агент ${by}: ` : 'Ответ: '), m.answer.text, el('small', {}, ` ${when(m.answer.at)}`)) : null,
    open ? el('div', { class: 'ms-mark-more' }, m.changed ? el.note({}, 'Модель с тех пор записана заново: место осталось, а грани не подсвечены.') : null, edit,
      el('div', { class: 'ms-mark-acts' }, M.edit === `drop:${m.id}` ? [button('Убрать насовсем', { class: 'is-small', on: () => change(m, null) }, 'trash'), button('Оставить', { class: 'is-small', on: () => { M.edit = null; paint(); } })] : edit ? [button('Сохранить', { class: 'is-small is-go', on: () => { if (edit.value.trim()) change(m, { words: edit.value }); } }, 'tick'), button('Отмена', { class: 'is-small', on: () => { M.edit = null; M.typed = null; paint(); } })] : [
        m.state === 'done' ? button('Вернуть в работу', { class: 'is-small', on: () => change(m, { state: 'fix' }) }, 'undo') : button('Готово', { class: 'is-small', title: 'Место в порядке, пометка закрыта', on: () => change(m, { state: 'done' }) }, 'tick'),
        m.state === 'check' ? button('Не то', { class: 'is-small', title: 'Вернуть агенту', on: () => { M.edit = m.id; change(m, { state: 'fix' }).then(() => { M.edit = m.id; paint(); node.querySelector('textarea')?.focus(); }); } }, 'undo') : button('Изменить', { class: 'is-small', on: () => { M.edit = m.id; paint(); node.querySelector('textarea')?.focus(); } }),
        button('', { class: 'is-small is-sign', title: 'Убрать пометку', 'aria-label': `Убрать пометку ${m.n}`, on: () => { M.edit = `drop:${m.id}`; paint(); } }, 'trash')])) : null);
  }
  function paint() {
    const waits = M.list.filter(m => m.state !== 'done');
    redraw(node, () => setChildren(node, el('h3', {}, 'Пометки', M.list.length ? ` (${M.list.length})` : ''), M.list.length ? el('ul', { class: 'ms-list' }, [...waits.sort((a, b) => a.n - b.n), ...M.list.filter(m => m.state === 'done')].map(card))
      : el.note({}, 'Пока нет. Возьмите «Пометку» и щёлкните по месту или обведите его.')));
    setChildren(pins, M.list.map(m => el.action({ class: 'ms-pin', 'data-id': m.id, 'data-state': m.state, 'aria-pressed': String(m.id === M.picked), title: m.words, 'aria-label': `Пометка ${m.n}: ${m.words}`, on: () => { pick(m, false); node.querySelector(`[data-id="${m.id}"]`)?.scrollIntoView({ block: 'nearest' }); } }, String(m.n))));
    lines.replaceChildren(...M.list.map(m => { const lead = svg('g', { class: 'ms-lead', 'data-state': m.state }); lead.append(svg('line', {}), svg('circle', { r: 3.5 })); return lead; }));
    follow(); still();
  }

  // ---- following the camera ----
  const OFF = [34, -30];
  function follow() {
    const { surface } = stand;
    if (!surface) return;
    const stood = [], put = (node_, places) => { for (const [k, v] of Object.entries(places)) node_.setAttribute(k, v.toFixed(1)); };
    M.list.forEach((m, i) => {
      const s = surface.screen(m.at), pin = pins.children[i], lead = lines.children[i], to = { x: s.x + OFF[0], y: s.y + OFF[1] };
      while (stood.some(p => Math.hypot(p.x - to.x, p.y - to.y) < 25)) to.x += 25;   // numbers of near places stand in a row
      stood.push(to);
      const long = Math.hypot(to.x - s.x, to.y - s.y), k = (long - 12) / long;
      pin.style.transform = `translate(${to.x}px, ${to.y}px) translate(-50%, -50%)`; pin.hidden = !s.before; lead.style.display = s.before ? '' : 'none';
      put(lead.firstChild, { x1: s.x, y1: s.y, x2: s.x + (to.x - s.x) * k, y2: s.y + (to.y - s.y) * k }); put(lead.lastChild, { cx: s.x, cy: s.y });
    });
    if (M.draft) {
      const s = surface.screen(M.draft.at), host = stand.view.over, x = Math.min(Math.max(s.x + 24, 8), Math.max(8, host.clientWidth - box.offsetWidth - 8)), y = Math.min(Math.max(s.y - 20, 8), Math.max(8, host.clientHeight - box.offsetHeight - 8));
      box.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    }
  }
  /** The camera stands: what is behind the model grows pale. */
  function still() { if (stand.surface) M.list.forEach((m, i) => { const hid = !stand.surface.open(m.at); pins.children[i]?.classList.toggle('is-behind', hid); lines.children[i]?.classList.toggle('is-behind', hid); }); }

  return {
    node, hands: [mark, face, brush], over: [pins, box], drawn: [lines, trail, circle], follow, still, take, acts,
    get list() { return M.list; },
    /** Another model, or none: what was being written waits for its return. */
    leave(path) {
      if (path && M.draft?.words?.trim()) drafts.set(path, { ...M.draft, stamp: M.stamp, faces: [...M.draft.faces].map(([part, set]) => [stand.surface.parts.indexOf(part), [...set]]) });
      Object.assign(M, { list: [], picked: null, edit: null, typed: null, busy: false, turn: M.turn + 1 }); drop(); paint();
    },
    /** What was being saved has been saved, or has not: what is read after it is fresh. */
    settled: () => M.flying,
    come(path) {
      const kept = drafts.get(path);
      drafts.delete(path);
      if (kept) write({ ...kept, faces: new Map((kept.stamp === M.stamp ? kept.faces : []).map(([i, faces]) => [stand.surface.parts[i], new Set(faces)])) });
    },
    /** ``[[Map(part → faces), tone]]`` for the surface. */
    tones() {
      const out = M.list.filter(m => m.state !== 'done' && m.id !== M.picked && m.kind !== 'point').map(m => [facesOf(m), TONES[m.state]]), now = M.list.find(m => m.id === M.picked);
      if (now) out.push([facesOf(now), TONES[now.state]]);
      if (M.chosen.size) out.push([M.chosen, TONES.chosen]);
      return out;
    },
    escape() { if (M.stroke) { clear(); return true; } if (M.draft || M.chosen.size) { drop(); return true; } if (M.picked) { M.picked = null; paint(); stand.paint(); return true; } return false; },
    enter() { if (!M.chosen.size || M.draft) return false; tellChosen(); return true; },
  };
}
