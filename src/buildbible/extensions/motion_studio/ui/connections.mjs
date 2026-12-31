// «Подключения инструментов»: the paths and settings of the programs and models this workshop starts. What there is to
// set is told by the server (the status of the tool); this page only shows it and saves what was written.
import { openWindow } from './bench/windows.mjs';
import { apiJson, el, setChildren, toast } from './dom.mjs';

const STATE = { ready: ['is-ready', 'готов'], ok: ['is-ready', 'готов'], available: ['is-ready', 'готов'], running: ['is-ready', 'готов'], needs_service: ['is-warn', 'нужна служба'],
  error: ['is-bad', 'ошибка'], failed: ['is-bad', 'ошибка'], unavailable: ['is-bad', 'ошибка'], candidate: ['is-info', 'вручную'] };

/** Fields of a connection: declared ones first, then whatever is saved and is not declared. */
export function fieldsOf(declared, saved = {}) {
  const out = new Map(), add = (key, spec = {}) => { if (key && !out.has(key)) out.set(key, { key, label: spec.label || spec.title || key, hint: spec.placeholder || spec.hint || '', about: spec.description || spec.detail || '', number: ['number', 'integer'].includes(spec.type) }); };
  if (Array.isArray(declared)) declared.forEach(f => (typeof f === 'string' ? add(f) : f && add(f.key || f.name || f.id, f)));
  else Object.entries(declared || {}).forEach(([k, v]) => add(k, typeof v === 'string' ? { label: v } : v || {}));
  Object.keys(saved).forEach(k => add(k, k === 'title' ? { label: 'Как называется' } : {}));
  return [...out.values()];
}

/** Everything the workshop connects to, once each: a program may serve several steps. */
export function connectionsOf(status) {
  const found = new Map();
  const add = (key, title, state, detail, fields) => {
    if (!key) return;
    const c = found.get(key) || { key, titles: [], state: '', detail: '', fields: null };
    found.set(key, c);
    if (title && !c.titles.includes(title)) c.titles.push(title);
    c.state ||= state || ''; c.detail ||= detail || ''; c.fields ||= fields || null;
  };
  const top = (o, title) => o && add(o.runtime_key, title, o.status || o.state || (o.ready ? 'ready' : 'not_configured'), o.detail || o.path, o.runtime_fields);
  top(status?.python, 'Python мастерской');
  top(status?.translator, 'Перевод описаний на английский');
  top(status?.translator?.lmstudio, 'Перевод через LM Studio');
  top(status?.clip_library, 'Библиотека клипов');
  top(status?.atlas, 'Атлас движений');
  Object.values(status?.stages || {}).flat().forEach(p => p && add(p.runtime_key, p.title, p.state, p.detail, p.runtime_fields));
  [...(status?.pipelines || []).flatMap(p => p.steps || []).flatMap(s => s.engines || []), ...(status?.pieces || [])].forEach(e => add(e.runtime, e.title, e.problem ? 'not_configured' : 'ready', e.problem || e.about, e.fields));
  (status?.toolbox || []).flatMap(g => g.tools).filter(t => t.runtime_key).forEach(t => add(t.runtime_key, t.title, { ready: 'ready', off: 'unavailable' }[t.state] || 'not_configured', t.says || t.gives, t.runtime_fields));
  return [...found.values()];
}

/** ctx: { host, status(), values() — what is saved now, reload() — read both anew } */
export function mountConnections(ctx) {
  const { host } = ctx, press = (title, fn) => el('button', { type: 'button', class: 'bn-btn', on: fn }, title);
  let win = null;

  function card(c) {
    const saved = ctx.values()[c.key] || {}, inputs = new Map(), [cls, word] = STATE[c.state.toLowerCase()] || ['is-warn', 'не настроен'];
    const fields = fieldsOf(c.fields, saved);
    if (!fields.length) return null;
    const save = async ev => {
      ev.preventDefault();
      const values = {}, button = ev.submitter;
      for (const f of fields) {
        const raw = inputs.get(f.key).value.trim();
        if (f.number && raw && !Number.isFinite(Number(raw))) { toast(`«${f.label}» должно быть числом.`, 'bad'); return; }
        values[f.key] = !raw ? null : f.number ? Number(raw) : raw;
      }
      if (button) button.disabled = true;
      try {
        await apiJson(`/api/workbench/runtimes/${encodeURIComponent(c.key)}`, { method: 'PUT', body: JSON.stringify({ values }) });
        await ctx.reload();
        paint();
      } catch (e) { toast(`Не сохранено: ${e.message}`, 'bad'); if (button) button.disabled = false; }
    };
    return el('form', { class: 'ms-runtime-card', 'data-key': c.key, on: { submit: save } },
      el('div', { class: 'ms-runtime-top' }, el('strong', {}, c.titles[0] || c.key), el('span', { class: `ms-pill ${cls}` }, word)),
      c.titles.length > 1 ? el('p', { class: 'ms-runtime-detail' }, `Нужно и для: ${c.titles.slice(1).join(', ')}`) : null,
      c.detail ? el('p', { class: 'ms-runtime-detail' }, c.detail) : null,
      fields.map(f => {
        const input = el('input', { type: f.number ? 'number' : 'text', step: 'any', value: saved[f.key] ?? '', placeholder: f.hint });
        inputs.set(f.key, input);
        return el('label', { class: 'ms-field' }, el('span', {}, f.label), input, f.about ? el('small', { class: 'ms-muted' }, f.about) : null);
      }),
      el('div', { class: 'ms-row' }, el('button', { type: 'submit', class: 'bn-btn is-main' }, 'Сохранить'), el('small', { class: 'ms-muted ms-mono' }, c.key)));
  }

  function paint() {
    if (!win) return;
    const cards = connectionsOf(ctx.status()).map(card).filter(Boolean);
    win.draw(cards.length ? el('div', { class: 'ms-runtimes-grid' }, cards) : el('p', { class: 'ms-muted' }, 'Настраивать нечего: мастерская не назвала ни одного подключения.'));
  }

  /** `key`: the connection somebody was sent here for stands in sight, its first field ready to be written in. */
  function lead(key) {
    const c = key && connectionsOf(ctx.status()).find(x => x.key === key), node = c && win?.body.querySelector(`[data-key="${CSS.escape(c.key)}"]`);
    if (!node) return;
    node.classList.add('is-asked');
    node.scrollIntoView({ block: 'center' });
    node.querySelector('input')?.focus({ preventScroll: true });
  }

  return {
    async open(key = '') {
      win ||= openWindow({ el, press, setChildren, host }, { title: 'Подключения инструментов', cls: 'is-wide bn-forms', onClose: () => { win = null; } });
      paint(); lead(key);
      await ctx.reload();
      const field = win?.body.contains(document.activeElement) && document.activeElement;
      if (!field || !field.value) { paint(); lead(key); }  // what is being written is not taken away
    },
  };
}
