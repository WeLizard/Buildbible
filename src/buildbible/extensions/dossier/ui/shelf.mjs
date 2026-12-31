// The shelf: every thing of one kind with its picture, how far it is and what it lacks.
import { button, count, el, icon, redraw, segmented, setChildren, stamp, toast, windowOf } from '/static/kit/kit.mjs';
import * as R from './rules.mjs';

const AT_ONCE = 60;   // cards in one answer, workbench/dossier.py
const WORK = [['', 'Все'], ['in', 'В работе'], ['out', 'Не начаты', null, 'Карточка есть, на конвейер вещь ещё не взята']];

export function shelfPage(app) {
  const S = { kind: app.kept.kind || '', q: app.kept.q || '', work: app.kept.work || '', got: null, read: null, kits: new Map(), stamps: new Map(), turn: 0, failed: '' };
  const find = el.search({ class: 'k-input ds-find', placeholder: 'Имя', 'aria-label': 'Найти по имени', value: S.q });
  const filter = segmented('Какие показать', WORK, S.work, id => { S.work = id; app.keep('work', id); load(); });
  const add = button('', { class: 'ds-add', on: ask }, 'plus'), list = el('div', { class: 'ds-shelf' }), foot = el('div', { class: 'ds-more' });
  const node = el('section', { class: 'ds-shelves', 'aria-label': 'Полка' }, el.panel({ class: 'ds-tools' }, filter, find, add), list, foot);
  let later = 0;
  find.addEventListener('input', () => { clearTimeout(later); later = setTimeout(() => { S.q = find.value.trim(); app.keep('q', S.q); load(); }, 250); });

  const asked = more => ({ kind: S.kind, q: S.q, work: S.work, ...more });
  /** ``whole`` — as many cards as there were: he comes back to the place he left, however far down the shelf it was. */
  async function load(whole = false) {
    const mine = S.turn += 1, stood = whole && S.got ? S.got.cards.length : 0;
    list.setAttribute('aria-busy', 'true');
    try {
      if (!S.got && !S.q) {   // nothing is on the screen yet: the shelf as it was last time, then as it is
        await wait(app.project.lately(R.TOOL, 'shelf', asked({}), (got, { same }) => { if (mine === S.turn && !same) took(got); }));
        if (mine === S.turn) list.removeAttribute('aria-busy');
        return;
      }
      let got = await app.act('shelf', asked({}));
      while (mine === S.turn && got.cards.length < Math.min(stood, got.found)) {
        const next = await app.act('shelf', asked({ offset: got.cards.length }));
        if (!next.cards.length) break;
        got = { ...next, cards: [...got.cards, ...next.cards] };
      }
      if (mine === S.turn) took(got);
    }
    catch (e) { if (mine === S.turn) { S.failed = e.message; S.got = null; paint(); } }
    if (mine === S.turn) list.removeAttribute('aria-busy');
  }
  async function more(ev) {
    const mine = S.turn, pressed = ev.currentTarget;
    pressed.disabled = true;   // pressed twice it would bring the same cards twice
    try {
      await S.read;
      if (mine !== S.turn) return;
      const got = await app.act('shelf', asked({ offset: S.got.cards.length }));
      if (mine !== S.turn) return;
      S.got = { ...got, cards: [...S.got.cards, ...got.cards] };
      paint(); lacks(got.cards, mine);
    } catch (e) { pressed.disabled = false; toast(e.message, true); }
  }
  function took(got) {
    Object.assign(S, { got, kind: got.kind, failed: '' });
    app.shelves = got.shelves; app.keep('kind', got.kind); app.chip(got.found);
    paint(); lacks(got.cards, S.turn);
  }

  /** A shelf of the last time stands while ``reading`` goes on: what is added to it waits for the end. */
  function wait(reading) { S.read = reading.catch(() => {}); return reading; }

  /** The shelf read while ``was``, the shelf as it was last time, stood on the screen. He may have gone on to another one meanwhile. */
  function renew(was, got) { if (S.got === was) took(got); }

  /** What is missing is told a moment later: the files of every thing are looked at for it. */
  async function lacks(cards, mine) {
    const names = cards.map(nameOf);
    if (!names.length) return;
    const told = ({ kits, stamps }) => {
      for (const name of Object.keys(kits)) S.stamps.set(name, stamps?.[name]);
      for (const [name, kit] of Object.entries(kits)) S.kits.set(name, kit);
      if (mine === S.turn) for (const card of list.querySelectorAll('.ds-card')) said(card, S.kits.get(card.dataset.id));
    };
    try {
      for (let at = 0; at < names.length && mine === S.turn; at += AT_ONCE) {
        const asks = { names: names.slice(at, at + AT_ONCE) };
        if (S.q) told(await app.act('kits', asks)); else await app.project.lately(R.TOOL, 'kits', asks, (got, { same }) => { if (!same) told(got); });
      }
    } catch (e) { /* the shelf stands without it, the dossier itself says it */ }
  }
  function said(card, kit) {
    const print = S.stamps.get(card.dataset.id);
    card.querySelector('.ds-card-stamp')?.remove();
    if (print) card.querySelector('.ds-card-pic').append(el('span', { class: 'ds-card-stamp' }, stamp(print.title, print.look)));
    const line = card.querySelector('.ds-lacks');
    line.hidden = !R.lacks(kit);
    line.textContent = R.lacks(kit); line.className = `ds-lacks${kit && kit.total && !kit.missing.length ? ' is-done' : ''}`;
  }

  const nameOf = c => c.thing || c.source;
  function cardOf(c) {
    const steps = c.work ? c.work.steps : [], done = steps.filter(s => R.passed(s.state)).length, now = steps.find(s => s.state === 'wait') || steps.find(s => !R.passed(s.state));
    const card = el.action({ class: 'ds-card', 'data-id': nameOf(c), on: () => app.open(nameOf(c)) },
      el('span', { class: 'ds-card-pic' }, c.cover ? el('img', { src: app.url(c.cover, 320), alt: '', loading: 'lazy', decoding: 'async' }) : icon('cube', 34),
        c.looks_count > 1 ? el('span', { class: 'ds-card-looks', title: `Обликов у карточки: ${c.looks_count}` }, count(c.looks_count, 'облик', 'облика', 'обликов')) : null),
      el('span', { class: 'ds-card-name' }, c.name),
      steps.length ? el('span', { class: 'ds-bar', 'aria-hidden': 'true' }, steps.map(s => el('i', { class: R.STATE[s.state]?.[1] || '' }))) : null,
      el('span', { class: 'ds-card-said' }, !steps.length ? 'Не начат' : now ? `Готово ${done} из ${steps.length}, ${now.state === 'wait' ? 'ждёт вас' : 'дальше'}: ${now.title}` : 'Все шаги пройдены'),
      el('span', { class: 'ds-lacks' }));
    if (S.kits.has(nameOf(c))) said(card, S.kits.get(nameOf(c)));
    return card;
  }

  const adds = () => `Добавить: ${(app.shelf(S.kind)?.one || 'вещь').toLowerCase()}`;
  function named() { setChildren(add, icon('plus'), el('span', {}, adds())); }
  function paint() {
    named();
    if (S.failed) { setChildren(list, el('div', { class: 'ds-none' }, el('p', { class: 'k-bad' }, `Полка не прочиталась: ${S.failed}`), button('Прочитать ещё раз', { on: () => load() }))); setChildren(foot); return; }
    if (!S.got) return;
    const { cards, found, problem } = S.got, left = found - cards.length;
    list.classList.toggle('is-plain', cards.length > 0 && !cards.some(c => c.cover));
    redraw(list, () => setChildren(list, problem ? el('p', { class: 'k-bad ds-wide' }, problem) : null, cards.length ? cards.map(cardOf)
      : el('p', { class: 'ds-none ds-wide' }, S.q || S.work ? 'Под этот отбор ничего не подходит.' : 'Здесь пока пусто. Добавьте первую карточку: хватит одного имени.')));
    setChildren(foot, left > 0 ? button(`Показать ещё ${Math.min(left, AT_ONCE)} из ${count(left, 'оставшейся', 'оставшихся', 'оставшихся')}`, { on: more }) : null);
  }

  function ask() {
    const kind = S.kind, name = el.textBox({ maxlength: 120, 'aria-label': 'Имя', placeholder: 'Как зовут или называется' }), bad = el('p', { class: 'k-bad', role: 'alert', hidden: true });
    const go = button('Добавить', { class: 'is-go', type: 'submit' });
    const form = el('form', { on: { submit: async ev => {
      ev.preventDefault();
      if (!name.value.trim()) { globalThis.BBControls.askFor(name, 'Сначала впишите имя'); return; }
      go.disabled = true; bad.hidden = true;
      try { const { thing } = await app.project.post('/conveyor/things', { kind, name: name.value.trim() }); dialog.close(); app.open(thing.id); }
      catch (e) { go.disabled = false; bad.hidden = false; bad.textContent = e.message; }
    } } }, el.field('Имя', name), bad, el.actions(go));
    const dialog = windowOf(adds(), form, { class: 'ds-ask' });
    name.focus();
  }

  /** Another shelf, not read yet: the cards are asked for when he comes to it. */
  function stand(kind) {
    S.turn += 1; Object.assign(S, { kind, q: '', got: null });
    find.value = ''; app.keep('q', ''); app.keep('kind', kind); named(); app.chip(app.shelf(kind)?.count || 0);
    setChildren(list, el('p', { class: 'ds-none ds-wide' }, 'Читаю карточки…')); setChildren(foot);
  }
  return { node, load, took, renew, wait, stand, get kind() { return S.kind; }, turn(kind) { stand(kind); load(); } };
}
