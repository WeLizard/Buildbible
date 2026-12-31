// A window over the bench: everything too big for a card stands in one (the instruments, the atlas, what waits for a
// decision). Escape, a press beside it and «Закрыть» close it.
import { keepFocus } from '../dom.mjs';

/** ctx: { el, press, setChildren, host }. `head` stands in the bar beside the title; draw(...children) fills the window. */
export function openWindow({ el, press, setChildren, host }, { title, cls = '', head = [], onClose = null }) {
  const body = el('div', { class: 'bn-win-body' });
  const box = el('dialog', { class: `bn-win ${cls}`, 'aria-label': title }, el('header', { class: 'bn-win-head' }, el('h2', {}, title), head, press('Закрыть', () => box.close())), body);
  box.addEventListener('close', () => { box.remove(); onClose?.(); });
  box.addEventListener('pointerdown', ev => { if (ev.target === box) box.close(); });
  host.appendChild(box);
  box.showModal();
  return { box, body, close: () => box.close(), draw: (...children) => keepFocus(body, () => setChildren(body, ...children)) };
}
