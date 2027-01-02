// A button with a panel under it. The panel lies over everything, whatever is cut off around the button, and the browser itself closes it:
// at a press elsewhere, with Esc, when another one is opened.
import { button, el, relabel } from '/static/kit/kit.mjs';

const WIDE = 272, GAP = 5;   // no panel is wider than that
let made = 0;

/** ``stays`` — presses in the panel leave it open: what is chosen there is looked at on the scene. ``node.say(words)`` changes the button. */
export function menu(words, contents, { sign = '', title = '', look = '', stays = false } = {}) {
  const id = `ef-menu-${made += 1}`, panel = el('div', { id, class: 'ef-menu-panel', popover: 'auto' }, contents);
  const opener = button(words, { class: `ef-menu-btn ${look}`.trim(), title, popovertarget: id }, sign), node = el('div', { class: 'ef-menu' }, opener, panel);
  const shut = () => panel.hidePopover(), gone = ev => { if (!panel.contains(ev.target)) shut(); };
  panel.addEventListener('beforetoggle', ev => {
    const open = ev.newState === 'open', on = open ? 'addEventListener' : 'removeEventListener';
    window[on]('scroll', gone, true); window[on]('resize', shut);
    if (!open) return;
    const at = opener.getBoundingClientRect(), { innerWidth: w, innerHeight: h } = window, right = at.left + at.width / 2 > w / 2, edge = Math.max(8, Math.min(right ? w - at.right : at.left, w - WIDE - 8));
    Object.assign(panel.style, { top: `${at.bottom + GAP}px`, left: right ? 'auto' : `${edge}px`, right: right ? `${edge}px` : 'auto', maxHeight: `${Math.max(120, h - at.bottom - GAP - 8)}px` });
  });
  if (!stays) panel.addEventListener('click', ev => { if (ev.target.closest('button:not(:disabled)')) shut(); });
  node.say = said => { if (opener.dataset.said === said) return; opener.dataset.said = said; relabel(opener, said, sign); };
  return node;
}
