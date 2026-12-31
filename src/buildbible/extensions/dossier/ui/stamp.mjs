// The stamp on a dossier: what is decided about the thing. A press opens the other stamps. Which one stands, who put it and the words that go
// with it are kept by the card (onboarding/cards.py, the field «status»); which there are is told by its options (catalog/cards.json).
import { button, el, icon, setChildren, stamp, when } from '/static/kit/kit.mjs';
import * as R from './rules.mjs';

/** ``put({value, note} | {reset}, of)`` keeps it for the thing ``of``; the card read anew comes back through ``paint(of, field)``. */
export function stampView({ put }) {
  const S = { of: '', f: null, asks: null, words: '', busy: false, bad: '' };
  const press = el.action({ class: 'ds-stamp-press', 'aria-haspopup': 'dialog', 'aria-expanded': 'false', on: () => { if (menu.hidden) open(); else if (!S.busy) close(true); } });
  const menu = el.panel({ class: 'ds-stamps', role: 'dialog', 'aria-label': 'Сменить печать', hidden: true });
  const node = el('div', { class: 'ds-stamping', hidden: true }, press, menu), told = el('p', { class: 'ds-stamp-told', hidden: true });

  // While a stamp is being kept the menu stays: what went wrong is told in it.
  const away = ev => { if (!S.busy && !node.contains(ev.target)) close(); };
  function open() {
    S.asks = null; S.bad = '';
    menu.hidden = false; press.setAttribute('aria-expanded', 'true'); addEventListener('pointerdown', away, true);
    draw(); place();
    (menu.querySelector('[aria-current="true"]') || menu.querySelector('button')).focus({ preventScroll: true });
  }
  /** Under the stamp, by its right side, and never past an edge of the page. */
  function place() {
    const at = node.getBoundingClientRect(), width = menu.offsetWidth, most = document.documentElement.clientWidth - width - 10;
    menu.style.left = `${Math.max(10, Math.min(at.right - width, most)) - at.left}px`;
  }
  addEventListener('resize', () => { if (!menu.hidden) place(); });
  function close(back = false) {
    if (menu.hidden) return;
    menu.hidden = true; press.setAttribute('aria-expanded', 'false'); removeEventListener('pointerdown', away, true);
    if (back) press.focus({ preventScroll: true });
  }
  node.addEventListener('keydown', ev => { if (ev.key === 'Escape' && !menu.hidden) { ev.preventDefault(); ev.stopPropagation(); if (S.busy) return; if (S.asks === null) close(true); else { S.asks = null; draw(); menu.querySelector('button')?.focus(); } } });

  async function send(what) {
    if (S.busy) return;
    const of = S.of;
    S.busy = true; S.bad = ''; draw();
    try {
      await put(what, of);
      if (S.of !== of) return;
      S.busy = false; S.words = ''; close(true);
      const print = press.querySelector('.k-stamp');
      print?.classList.add('is-struck'); print?.addEventListener('animationend', () => print.classList.remove('is-struck'), { once: true });
    } catch (e) { if (S.of === of) { S.busy = false; S.bad = e.message; draw(); } }
  }
  function pick(o) {
    // The same stamp pressed again is his word on what the file or an agent says; one that waits for him goes on waiting.
    if (!o.ask) { if (o.value === S.f.value && (o.look === 'wait' || S.f.by === 'owner' && !S.f.note)) close(true); else send({ value: o.value }); return; }
    S.asks = o.value; draw();
    const field = menu.querySelector('textarea');
    field.focus(); field.setSelectionRange(field.value.length, field.value.length);
  }

  function draw() {
    const f = S.f, asks = S.asks !== null && f.options.find(o => o.value === S.asks);
    if (asks) {
      const field = el.textArea({ rows: 3, maxlength: 1000, 'aria-label': asks.ask, placeholder: 'Например: глаза темнее, хвост короче', value: S.words || (f.value === asks.value && f.note) || '', on: { input: () => { S.words = field.value; } } });
      setChildren(menu, el('form', { class: 'ds-stamp-ask', on: { submit: ev => { ev.preventDefault(); send({ value: asks.value, note: field.value.trim() }); } } },
        stamp(asks.title, asks.look), el.field(asks.ask, field),
        S.bad ? el('p', { class: 'k-bad', role: 'alert' }, S.bad) : null,
        el('div', { class: 'ds-stamp-acts' }, button('Поставить печать', { type: 'submit', class: 'is-go is-small', disabled: S.busy }), button('Назад', { class: 'is-small', disabled: S.busy, on: () => { S.asks = null; draw(); menu.querySelector('button')?.focus(); } }))));
      return;
    }
    setChildren(menu, el('ul', { class: 'ds-stamp-list' }, f.options.map(o => el('li', {}, el.action({ disabled: S.busy, 'data-id': o.value, 'aria-current': String(o.value === f.value), on: () => pick(o) }, stamp(o.title, o.look), o.hint ? el('small', {}, o.hint) : null)))),
      S.bad ? el('p', { class: 'k-bad', role: 'alert' }, S.bad) : null,
      el('p', { class: 'ds-soft ds-stamp-foot' }, f.from === 'studio' ? `Печать поставил${f.by === 'owner' ? 'и вы' : ` агент ${String(f.by).replace(/^agent:/, '')}`}, ${when(f.at)}. ` : '', 'Файл карточки не меняется.',
        f.from === 'studio' ? button(f.file === f.value ? 'Убрать мой ответ' : f.file ? `Вернуть как в файле: ${R.optionOf(f, f.file).title}` : 'Снять печать', { class: 'is-bare is-small', disabled: S.busy, on: () => send({ reset: true }) }) : null));
  }

  /** ``of`` — the thing it stands on: with another one nothing half-written goes over. */
  function paint(of, f) {
    if (S.of !== of) { close(); Object.assign(S, { of, words: '', asks: null, busy: false, bad: '' }); }
    S.f = f;
    node.hidden = !f?.options.length;
    if (node.hidden) { told.hidden = true; return; }
    const now = f.value === null ? null : R.optionOf(f, f.value);
    setChildren(press, now ? stamp(now.title, now.look) : stamp('Без печати', 'none'), icon('lower-tri', 12));
    press.setAttribute('aria-label', `Печать: ${now ? now.title : 'не поставлена'}. Сменить`); press.title = 'Сменить печать';
    told.hidden = !f.note;
    if (f.note) setChildren(told, f.asked ? el('span', { class: 'ds-soft' }, `Вы просили: ${f.asked}`) : null, el('span', { class: `k-ink is-${now?.look || 'none'}` }, now?.ask ? `${now.ask}: ${f.note}` : f.note), el('small', { class: 'ds-soft' }, `${f.by === 'owner' ? 'вы' : `агент ${String(f.by).replace(/^agent:/, '')}`}, ${when(f.at)}`));
    if (!menu.hidden && S.asks === null) draw();
  }
  return { node, told, paint, /** Words typed under a stamp and not sent. */ get writing() { return Boolean(S.words.trim()) && S.words.trim() !== (S.f?.note || ''); } };
}
