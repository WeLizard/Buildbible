// Shared by the classic Studio scripts and module-based workshops. No DOM access on import.
(() => {
  'use strict';
  if (globalThis.BBControls) return;

  // A request nobody answered: every browser says it in English words of its own («Failed to fetch»), and a screen that shows what went wrong showed
  // them. It is said in one place for all screens; the words of the browser stay in ``cause``.
  const UNANSWERED = /^(failed to fetch|load failed|networkerror)/i;
  if (globalThis.location && typeof globalThis.fetch === 'function') {
    const ask = globalThis.fetch.bind(globalThis), home = input => new URL(input?.url || input, location.href).origin === location.origin;
    globalThis.fetch = (input, init) => ask(input, init).catch(e => {
      if (e?.name !== 'TypeError' || !UNANSWERED.test(e.message)) throw e;
      throw new TypeError(home(input) ? 'Нет связи со Студией' : 'Нет связи с сайтом', { cause: e });
    });
  }

  const nodes = items => items.flat(Infinity).filter(x => x !== null && x !== undefined && x !== false)
    .map(x => typeof x === 'string' || typeof x === 'number' ? document.createTextNode(String(x)) : x);
  const setChildren = (parent, ...items) => parent?.replaceChildren(...nodes(items));

  /** A list that is painted from memory at once and again with every answer of the Studio. What looks the same stays the very same node: it is
   *  not taken from under the hand that presses it, and the keys do not lose their place. A node says of itself: ``known`` is who it is among
   *  its neighbours (without it it is always put anew), ``rows``: look into it as well, ``act``: what a press on it does now. */
  function repaint(box, fresh) {
    if (!box.firstElementChild) { box.replaceChildren(...fresh); return; }
    const names = new Set(fresh.map(n => n.known).filter(Boolean)), had = new Map();
    for (const n of [...box.children]) if (names.has(n.known) && !had.has(n.known)) had.set(n.known, n); else n.remove();
    let at = box.firstElementChild;
    for (const node of fresh) {
      const old = had.get(node.known);
      had.delete(node.known);
      let stays = node;
      if (old?.rows) { stays = old; repaint(old, [...node.children]); if (old.open !== node.open) old.open = node.open; }
      else if (old?.isEqualNode(node)) { stays = old; old.act = node.act; }
      else if (old) { if (old === at) at = node; old.replaceWith(node); }
      if (stays === at) at = at.nextElementSibling; else box.insertBefore(stays, at);
    }
  }

  /** A button was pressed while its field is still empty: the browser says ``words`` beside the field, and the field stays marked until
   *  something is written there. A cursor that only moves into the field looks like a button that does not work. */
  function askFor(field, words = 'Сначала напишите здесь, что нужно') {
    field.setCustomValidity(words);
    field.setAttribute('aria-invalid', 'true');
    field.addEventListener('input', () => { field.setCustomValidity(''); field.removeAttribute('aria-invalid'); }, { once: true });
    field.reportValidity();
  }

  // The shell sets HTML defaults (form.reset). Workshops update live properties instead.
  function renderer(properties) {
    function el(tag, attrs, ...items) {
      const node = document.createElement(tag);
      for (const [key, value] of Object.entries(attrs || {})) {
        if (key === 'class') node.className = value || '';
        else if (key === 'on' && typeof value === 'function') node.addEventListener('click', value);
        else if (key === 'on') {
          for (const [event, fn] of Object.entries(value || {})) if (fn) node.addEventListener(event, fn);
        } else if (properties.includes(key)) node[key] = key === 'value' ? (value ?? '') : Boolean(value);
        else if (value !== undefined && value !== null && value !== false) node.setAttribute(key, value === true ? '' : String(value));
      }
      node.append(...nodes(items));
      return node;
    }

    const styled = (tag, style) => (attrs = {}, ...items) =>
      el(tag, { ...attrs, class: [style, attrs.class].filter(Boolean).join(' ') }, ...items);
    const input = type => (attrs = {}) => el('input', { type, ...attrs });
    const field = tag => (title, ...items) => el(tag, { class: 'k-field' }, el('span', { class: 'k-label' }, title), ...items);
    return Object.assign(el, {
      search(attrs = {}) {
        const label = attrs['aria-label'] || (!attrs['aria-labelledby'] && attrs.placeholder);
        return el('input', { type: 'search', ...attrs, 'aria-label': label || undefined });
      },
      check: input('checkbox'), range: input('range'), file: input('file'), radio: input('radio'),
      textBox: styled('input', 'k-input'), textArea: styled('textarea', 'k-input'),
      dropdown: styled('select', 'k-input'),
      option: (attrs, ...label) => el('option', attrs, ...label),
      action: (attrs, ...label) => el('button', { type: 'button', ...attrs }, ...label),
      field: field('label'), group: field('div'),
      toggle: styled('label', 'k-check'), panel: styled('div', 'k-panel'), note: styled('p', 'k-note'),
      actions: (...items) => el('div', { class: 'k-ends' }, ...items),
      panelHead: (...items) => el('div', { class: 'k-panel-head' }, ...items),
    });
  }

  globalThis.BBControls = Object.freeze({
    /** The terms a file from outside most often comes with: what a field offers, not all it takes. */
    LICENSES: Object.freeze(['CC0', 'CC BY 4.0', 'CC BY-SA 4.0', 'Лицензия магазина ассетов', 'Разрешение автора']),
    toastFor: duration => (text, bad = false) => {
      const box = document.createElement('div');
      box.className = bad ? 'cx-toast bad' : 'cx-toast';
      box.setAttribute('role', 'status');
      box.textContent = text;
      document.body.appendChild(box);
      setTimeout(() => box.remove(), duration);
    },
    shell: renderer([]), form: renderer(['value', 'checked']), gates: renderer(['value', 'checked', 'disabled']),
    el: renderer(['value', 'checked', 'disabled', 'selected', 'hidden']), setChildren, repaint, askFor,
  });
})();
