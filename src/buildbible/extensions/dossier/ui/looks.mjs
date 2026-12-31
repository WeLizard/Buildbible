// «Облики»: the wardrobe of a thing, the look he has chosen as it is seen, and its sheet for an artist, where every picture takes his mark.
// The marks are those of «Просмотр и оценка»: a word said here is the same word there.
import { api, button, el, icon, inside, link, openThing, redraw, segmented, setChildren, stem, toast, windowOf } from '/static/kit/kit.mjs';
import { coloursOf } from './colours.mjs';
import { fittingRoom } from './fitting.mjs';
import { filesFor } from './hand.mjs';
import * as R from './rules.mjs';
import { drawSheet } from './sheet-picture.mjs';

const MANY = 12;   // pictures of one part of a sheet

/** ``view`` — the one window with a model, ``seat(node, model, other)`` puts it on ``node`` and shows the model, ``other`` beside it, ``address(model)`` — what the window takes. ``hand(files, got)`` puts files into the
 *  card of a look, ``open(path)`` shows a file, ``again()`` reads the whole page anew, ``go(name)`` opens the dossier of a look. ``give(files)`` of the answer puts files into the
 *  look that is shown, ``ask()`` opens the choice of them. */
export function looksView(app, view, { open, hand, seat, address, again, go }) {
  const L = { on: false, own: '', at: '', family: null, got: new Map(), turn: 0, pair: null, side: '', picked: false, typed: new Map(), told: new Map(), sent: Promise.resolve() };
  const { chooser, ask, drops } = filesFor(give), room = fittingRoom(app, view, { address, read, hand, open, family: () => L.family || [], wrote });

  const rack = el('section', { class: 'k-panel ds-rack', 'aria-label': 'Облики' }), stand = el('div', { class: 'ds-scene' }), called = el.panelHead(), acts = el('div', { class: 'ds-look-acts' });
  const seen = el('section', { class: 'k-panel ds-fitting', 'aria-label': 'Выбранный облик' }, called, stand, room.node, acts), sheet = el('section', { class: 'k-panel ds-sheet', 'aria-label': 'Лист для художника' }), duel = el('section', { class: 'k-panel ds-duel', 'aria-label': 'Сравнение обликов', hidden: true });
  const node = el('div', { class: 'ds-looks' }, rack, seen, sheet, duel, chooser);

  const now = () => L.got.get(L.at) || null, person = () => (L.got.get(L.own) || now())?.card.kind === 'character', rowOf = name => (L.family || []).find(f => f.name === name) || null, first = () => L.family?.[0] || null;
  const chip = ([words, mood], attrs = {}) => el('span', { class: `ds-chip ${mood}`, ...attrs }, words);

  // ---- files ----
  /** Files go to the look that is shown, never to another one: of two he says which, and one that is still being read has to come first. */
  function give(files) {
    if (!L.pair) { if (now()) hand(files, now()); else toast('Облик ещё не прочитан. Положите файлы, когда он откроется', true); return; }
    const to = name => { dialog.close(); if (L.got.has(name)) hand(files, L.got.get(name)); else toast('Облик ещё не прочитан. Положите файлы, когда он откроется', true); };
    const dialog = windowOf('Какому облику эти файлы?', el.actions(L.pair.map(name => button(rowOf(name).title, { on: () => to(name) }))), { class: 'ds-ask' });
  }

  // ---- reading ----
  async function load() {
    const mine = L.turn += 1;
    if (!L.family) { setChildren(rack, el('p', { class: 'ds-none' }, 'Читаю облики…')); setChildren(sheet); }
    try {
      if (!L.family) {
        const { looks } = await app.act('looks', { name: L.own });
        if (mine !== L.turn) return;
        L.family = looks;
        if (!rowOf(L.at)) L.at = L.own;
        if (L.pair && !L.pair.every(rowOf)) L.pair = null;
      }
      paintRack();
      await Promise.all((L.pair || [L.at]).map(read));
      if (lends()) await read(first().name).catch(() => null);
      if (mine === L.turn) paint();
    } catch (e) {
      if (mine !== L.turn) return;
      setChildren(L.family ? sheet : rack, el('p', { class: 'k-bad ds-none' }, `Облики не прочитались: ${e.message}`, button('Прочитать ещё раз', { on: load })));
    }
  }
  async function read(name) {
    if (!L.got.has(name)) { const got = await app.act('open', { name }); L.got.set(name, got); lean(got); }
    return L.got.get(name);
  }
  /** A look without places of its own wears its things as the base does: what was changed there just now is true of it too. */
  function wrote(got) {
    L.worn = { name: R.nameOf(got.card), items: got.fitting.items };
    for (const other of L.got.values()) if (other !== got) lean(other);
    const seen = L.on && !L.pair && now();
    if (seen && seen !== got && seen.fitting?.from === 'base') room.anew(seen);
  }
  /** ``other`` may have been read before the places of the base were written: the answer about them came later than the page went on. */
  function lean(other) {
    if (!L.worn || first()?.name !== L.worn.name || !other.fitting || other.fitting.problem) return;
    if (R.nameOf(other.card) === L.worn.name) Object.assign(other.fitting, { items: L.worn.items, from: 'own' });
    else if (other.fitting.from !== 'own') Object.assign(other.fitting, { items: L.worn.items, from: 'base' });
  }
  function choose(name) {
    if (L.at === name && !L.pair) return;
    L.at = name; L.pair = null;
    if (!now()) { setChildren(called, el('h2', {}, rowOf(name)?.title || '')); setChildren(sheet, el('p', { class: 'ds-none' }, 'Читаю облик…')); }
    load();
  }

  // ---- the wardrobe ----
  function lookCard(f) {
    const chosen = L.pair ? L.pair.includes(f.name) : f.name === L.at, percent = R.ready(f.kit);
    return el('li', {}, el.action({ class: 'ds-look-card', 'data-id': f.name, 'aria-pressed': String(chosen), on: () => choose(f.name) },
      el('span', { class: 'ds-look-pic' }, f.cover ? el('img', { src: app.url(f.cover, 256), alt: '', loading: 'lazy', decoding: 'async' }) : icon('cube', 26)),
      el('span', { class: 'ds-look-words' }, el('b', {}, f.title),
        percent === null ? null : chip([`Готово ${percent} %`, percent === 100 ? 'is-done' : percent ? 'is-wait' : ''], { title: R.lacks(f.kit) }), chip(R.STANDS[f.stands]))));
  }
  function paintRack() {
    const n = L.family.length;
    redraw(rack, () => setChildren(rack, el.panelHead(el('h2', {}, person() ? 'Гардероб' : 'Облики и вариации'), el('small', {}, n === 1 ? 'пока один облик' : `обликов: ${n}`)), el('ul', { class: 'ds-look-list' }, L.family.map(lookCard)),
      el('div', { class: 'ds-look-acts' }, button('Новый облик', { class: 'is-small', title: person() ? 'Тот же персонаж в другой одежде или состоянии: общее берётся у основы' : 'Та же вещь в другом виде или состоянии: общее берётся у основы', on: () => create() }, 'plus'),
        n > 1 ? button('Сравнить два', { class: 'is-small', 'aria-pressed': String(Boolean(L.pair)), on: () => (L.pair ? single() : versus()) }, 'layers') : null)));
  }
  function create(base = null) {
    const root = base?.name ? base : first();
    if (!root) return;
    const name = el.textBox({ maxlength: 120, 'aria-label': 'Название облика', placeholder: person() ? 'Например: зимний, праздничный' : 'Например: старый, сломанный' }), bad = el('p', { class: 'k-bad', role: 'alert', hidden: true }), make = button('Создать', { class: 'is-go', type: 'submit' });
    const form = el('form', { on: { submit: async ev => {
      ev.preventDefault();
      if (!name.value.trim()) { globalThis.BBControls.askFor(name, 'Сначала назовите облик'); return; }
      make.disabled = true; bad.hidden = true;
      try { const made = await app.project.post('/conveyor/card/look', { name: root.name, title: name.value.trim() }); dialog.close(); L.at = R.nameOf(made); L.pair = null; if (base?.name) go(R.nameOf(made)); else again(); }
      catch (e) { make.disabled = false; bad.hidden = false; bad.textContent = e.message; }
    } } }, el('p', { class: 'ds-soft' }, `Основа — «${root.title}»: всё, что записано в её карточке, общее, у облика пишутся только отличия.`), el.field('Название облика', name), bad, el.actions(make));
    const dialog = windowOf('Новый облик', form, { class: 'ds-ask' });
    name.focus();
  }

  // ---- the look he has chosen ----
  const picture = (path, name) => el.action({ class: 'ds-picture', title: 'Открыть картинку целиком', on: () => open(path) }, el('img', { src: app.url(path, 1024), alt: name }));
  /** A look without a model of its own tries its things on the body of its base. */
  const lends = () => !L.pair && L.at !== first().name && !R.modelsOf(now().card.media).length && R.wornOf(now()).some(row => R.wornFiles(row).body);
  function paintSeen() {
    const got = now(), c = got.card, own = R.modelsOf(c.media)[0], base = !own && lends() && L.got.get(first().name), model = own || (base && R.modelsOf(base.card.media)[0]) || null, face = R.faceOf(c), thing = got.thing, next = thing && R.nextStep(thing.steps), here = L.at === L.own;
    setChildren(called, el('h2', {}, c.name), chip(R.STANDS[rowOf(L.at)?.stands || 'out']));
    stand.hidden = !model && !face;
    if (!model) setChildren(stand, face ? picture(face, c.name) : null, face ? el('span', { class: 'k-tag ds-nomodel' }, 'Модели пока нет') : null);
    room.show(got, model, () => seat(stand, model), base && model ? `Своей модели у облика пока нет: вещи примеряются на модели «${base.card.name}».` : '');
    setChildren(acts, next && inside() ? button(next.words, { class: 'is-go is-small', on: () => openThing(app.project.id, thing.id, next.id) }) : null, here ? null : button('Открыть досье облика', { class: 'is-small', on: () => go(L.at) }, 'dossier'));
    acts.hidden = !acts.childElementCount;
  }

  // ---- its sheet ----
  /** The marks go one after another: a text left by a press of another button is saved before what the button does. */
  function say(f, word) { return (L.sent = L.sent.then(() => send(f, ...word()))); }
  async function send(f, verdict, comment) {
    const was = f.mark || null;
    try {
      const { entry } = await app.project.act('review-board', 'save_verdict', { project_id: app.project.id, item_key: was && !was.stale ? was.key : R.refOf(f.path), verdict, comment, root: R.rootOf(f.path), path: R.pathOf(f.path), kind: 'image',
        seen_modified: f.time / 1000, new_version: Boolean(was?.stale), ...(was?.stale ? { seen_updated_at: was.at } : {}) });
      f.mark = { verdict: entry.verdict, comment: entry.comment, at: entry.updated_at, stale: false, key: was && !was.stale ? was.key : R.refOf(f.path) };
      return true;
    } catch (e) { toast(`Оценка не сохранилась: ${e.message}`, true); return false; }
  }
  const stands = f => (f.mark && !f.mark.stale ? f.mark : null);
  function marks(f, title) {
    const said = R.markOf(f), why = stands(f)?.verdict === 'rework' ? el.textArea({ class: 'ds-why', rows: 2, maxlength: 2000, 'aria-label': `Что исправить: ${title}`, placeholder: 'Что исправить', value: L.typed.get(f.path) ?? f.mark.comment }) : null;
    // the sheet is not drawn anew after a text: he may be pressing another button of it this very moment
    const keep = async () => { const text = L.typed.get(f.path)?.trim(); if (text === undefined || !why.isConnected) return; if (text === f.mark.comment || await say(f, () => ['rework', text])) L.typed.delete(f.path); };
    why?.addEventListener('input', () => L.typed.set(f.path, why.value));
    why?.addEventListener('blur', keep);
    why?.addEventListener('keydown', ev => { if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); keep(); } });
    const press = async id => {
      const back = stands(f)?.verdict === id;
      // what he has typed goes with the mark: the leaving of the field may be saving it this very moment
      if (!await say(f, () => (back ? ['', ''] : [id, L.typed.get(f.path)?.trim() ?? stands(f)?.comment ?? '']))) return;
      L.typed.delete(f.path);
      paintSheet();
      if (id === 'rework' && !back) sheet.querySelector(`[data-file="${CSS.escape(f.path)}"] textarea`)?.focus();
    };
    return [el('div', { class: 'ds-mark' }, said ? chip(said, { title: f.mark.stale && f.mark.comment ? `Было сказано: ${f.mark.comment}` : null }) : null,
      el('span', { class: 'ds-mark-acts' }, R.MARKS.map(([id, act, , sign]) => button('', { class: 'is-small is-sign', 'data-id': id, title: act, 'aria-label': `${act}: ${title}`, 'aria-pressed': String(stands(f)?.verdict === id), on: () => press(id) }, sign)))), why];
  }
  function sheetTile(title, f, note = '') {
    const tile = el('li', { class: 'ds-sheet-tile', 'data-file': f.path }), called = note ? `${title}, ${note}` : title;
    tile.append(el.action({ class: 'ds-tile-pic', title: 'Открыть картинку', 'aria-label': `Открыть: ${called}`, on: () => open(f.path) }, el('img', { src: app.url(f.path, 320, f.time), alt: '', loading: 'lazy', decoding: 'async' })),
      el('b', {}, title), note ? el('small', {}, note) : '', ...marks(f, called).filter(Boolean));
    return tile;
  }
  const emptyTile = p => drops(el('li', { class: `ds-sheet-tile is-empty${p.must ? ' is-wait' : ''}`, 'data-id': p.id }, el('div', { class: 'ds-say' }, el('b', {}, p.title), el('p', {}, p.say || ''), inside() ? link('Добавить', () => ask({ role: p.roles[0] }, false), { 'aria-label': `Добавить: ${p.title}` }) : null)), { role: p.roles[0] });
  const oneOf = p => p.roles[0].startsWith('view.');
  const notes = f => R.fileName(f.path).replace(/\.[^.]+$/, '');
  function tilesOf(p) {
    if (!p.files.length) return [emptyTile(p)];
    return p.files.slice(0, oneOf(p) ? 1 : MANY).map(f => sheetTile(p.title, f, oneOf(p) ? '' : notes(f)));
  }
  function paintSheet() {
    const got = now(), parts = got.sheet?.parts || [], things = R.wornOf(got).map(row => [row, R.wornFiles(row).picture]).filter(x => x[1]);
    redraw(sheet, () => setChildren(sheet, el.panelHead(el('h2', {}, 'Лист для художника'), el('small', {}, `есть ${got.sheet?.done ?? 0} из ${got.sheet?.total ?? 0}`)),
      got.marks_problem ? el('p', { class: 'k-bad ds-note' }, `Оценки не прочитались: ${got.marks_problem}`) : null,
      R.byGroup(parts).map(([g, list]) => el('div', { class: 'ds-sheet-part', role: 'group', 'aria-label': g }, el('h3', {}, g), el('ul', { class: `ds-sheet-tiles${list.every(oneOf) ? ' is-views' : ''}` }, list.flatMap(tilesOf)))),
      things.length ? el('div', { class: 'ds-sheet-part', role: 'group', 'aria-label': 'Вещи отдельно' }, el('h3', {}, 'Вещи отдельно'), el('ul', { class: 'ds-sheet-tiles' }, things.map(([row, f]) => sheetTile(row.name, f)))) : null,
      el('div', { class: 'ds-look-acts' }, button('Сохранить лист картинкой', { class: 'is-small', title: 'Один файл PNG со всеми картинками, цветами и тем, что ещё нарисовать', on: ev => keepSheet(ev.currentTarget) }, 'save'),
        button('Скопировать задание', { class: 'is-small', title: 'Текст для художника: что нарисовать и что исправить', on: () => copyOrder() }, 'words'))));
  }
  function copyOrder() {
    const order = R.orderFor(now(), first().title);
    if (!order) { toast('Рисовать нечего: всё на месте, замечаний нет'); return; }
    navigator.clipboard.writeText(order).then(() => toast('Задание скопировано'), () => toast('Браузер не дал скопировать', true));
  }
  async function keepSheet(press) {
    const got = now(), c = got.card, front = got.sheet.parts.find(p => p.id === 'front')?.files[0], item = (title, f, more = {}) => ({ title, src: f ? app.url(f.path, 1024, f.time) : '', note: f ? R.markOf(f)?.[0] || '' : '', ...more });
    press.disabled = true;
    try {
      const groups = R.byGroup(got.sheet.parts).map(([title, list]) => ({ title, tall: list.every(oneOf), items: list.flatMap(p => (p.files.length ? p.files.slice(0, oneOf(p) ? 1 : MANY).map(f => item(p.title, f)) : p.must ? [item(p.title, null, { say: p.say })] : [])) }));
      groups.push({ title: 'Вещи отдельно', items: R.wornOf(got).map(row => [row, R.wornFiles(row).picture]).filter(x => x[1]).map(([row, f]) => item(row.name, f)) });
      const blob = await drawSheet({ title: c.name, under: L.at === first().name ? c.kind_title : `Облик вещи «${first().title}»`, colours: front ? await coloursOf(app.url(front.path, 320, front.time)) : [], groups }), url = URL.createObjectURL(blob);
      el('a', { href: url, download: `${stem(c.name, 'oblik')}_list.png` }).click();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) { toast(`Лист не собрался: ${e.message}`, true); }
    press.disabled = false;
  }

  // ---- two looks side by side ----
  function versus() { const other = L.at === first().name ? L.family[1].name : first().name; L.pair = [other, L.at]; L.side = ''; L.picked = false; load(); }
  function single() { L.pair = null; load(); }
  /** A row of the table; long texts are cut to their first lines until he asks for them. */
  function differs({ title, said }) {
    const row = el('tr', {}, el('th', { scope: 'row' }, title), said.map(t => el('td', { class: t ? '' : 'ds-soft' }, el('div', {}, t || 'не записано'))));
    if (said.some(t => t.length > 260)) {
      const more = link('Целиком', () => { const all = row.classList.toggle('is-cut'); more.textContent = all ? 'Целиком' : 'Короче'; more.setAttribute('aria-expanded', String(!all)); }, { 'aria-expanded': 'false', 'aria-label': `Целиком: ${title}` });
      row.className = 'is-cut'; row.firstChild.append(' ', more);
    }
    return row;
  }
  async function paintDuel() {
    const [a, b] = L.pair.map(n => L.got.get(n)), models = [a, b].map(g => R.modelsOf(g.card.media)[0]), sides = [...(models.every(Boolean) ? [['model', 'Модель']] : []), ...R.sidesOf(a.sheet, b.sheet)], mine = L.turn;
    if (!sides.some(s => s[0] === L.side) || (!L.picked && sides[0]?.[0] === 'model')) L.side = sides[0]?.[0] || '';
    const pick = i => el.dropdown({ 'aria-label': i ? 'Второй облик' : 'Первый облик', on: { change: ev => { const other = L.pair[1 - i]; L.pair[i] = ev.target.value; if (other === ev.target.value) L.pair[1 - i] = L.family.find(f => f.name !== other).name; load(); } } }, L.family.map(f => el.option({ value: f.name, selected: f.name === L.pair[i] }, f.title)));
    const arena = el('div', { class: 'ds-duel-seen' }), told = el('div', { class: 'ds-duel-told' }, el('p', { class: 'ds-soft' }, 'Сверяю карточки…'));
    redraw(duel, () => setChildren(duel, el.panelHead(el('h2', {}, 'Сравнение'), sides.length > 1 ? segmented('Что сравнить', sides, L.side, id => { L.side = id; L.picked = true; paintDuel(); }) : null, button('Закончить', { class: 'is-small ds-duel-end', on: single }, 'close')),
      el('div', { class: 'ds-duel-names' }, pick(0), pick(1)), arena, told));
    if (L.side === 'model') {
      const window_ = el('div', { class: 'ds-scene' });
      setChildren(arena, window_);
      seat(window_, models[0], models[1]);
    } else if (L.side) setChildren(arena, el('div', { class: 'ds-duel-pics' }, [a, b].map(g => { const f = g.sheet?.parts.find(p => p.id === L.side)?.files[0]; return el('div', { class: 'ds-duel-pic' }, f ? picture(f.path, g.card.name) : el('p', { class: 'ds-soft' }, 'Такой картинки нет')); })));
    else setChildren(arena, el('p', { class: 'ds-none' }, 'У обоих пока нет ни моделей, ни картинок листа.'));
    const states = L.pair.map(n => R.lacks(rowOf(n).kit) || 'Комплекта нет');
    const key = L.pair.join('\n');
    try { if (!L.told.has(key)) L.told.set(key, (await app.act('compare', { names: L.pair })).fields); } catch (e) { if (mine === L.turn) setChildren(told, el('p', { class: 'k-bad' }, `Карточки не сверились: ${e.message}`)); return; }
    if (mine !== L.turn || !L.pair) return;
    const fields = L.told.get(key);
    setChildren(told, el('table', {}, el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, 'Чем отличаются'), L.pair.map(n => el('th', { scope: 'col' }, rowOf(n).title)))),
      el('tbody', {}, [{ title: 'Готовность', said: states }, ...fields].map(differs))),
      fields.length ? null : el('p', { class: 'ds-soft' }, 'По карточкам облики не отличаются: различия в них ещё не записаны.'));
  }

  function paint() {
    if (!L.on || !L.family) return;
    paintRack();
    seen.hidden = sheet.hidden = Boolean(L.pair); duel.hidden = !L.pair;
    if (L.pair) { room.leave(); paintDuel(); } else { setChildren(duel); paintSeen(); paintSheet(); }
  }

  return {
    node, give, ask, create,
    /** Another thing, or the same one read anew. */
    took(got, anew) {
      const name = R.nameOf(got.card);
      if (anew) { L.pair = null; L.typed.clear(); }
      if (anew || !L.at || L.at === L.own) L.at = name;
      Object.assign(L, { got: new Map([[name, got]]), family: null, own: name, told: new Map(), worn: null });
      if (L.on) load();
    },
    enter() { if (L.on) return; L.on = true; if (L.family && now()) paint(); else load(); },
    leave() { if (!L.on) return; L.on = false; L.turn += 1; room.leave(); },
  };
}
