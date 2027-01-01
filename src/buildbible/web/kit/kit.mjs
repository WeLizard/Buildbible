// The kit of a tool's page: what every page inside the Studio needs and none should write anew — building of elements,
// the bar over the tool, files of a project and jobs. It knows nothing of any tool. The look of its parts is kit.css.
// Text is set with textContent only. Nothing here touches the document until it is called (node tests import it).

export { besideOf } from '../beside.js';

import './controls.js';
export const { el, repaint, setChildren } = globalThis.BBControls;

/** A part of the page is drawn anew under the hands of the person: the keyboard stays on the part of the same name, and in a
 *  text on the same letter. */
export function redraw(host, draw) {
  const name = node => [node.closest('[role="group"]')?.getAttribute('aria-label'), node.dataset.id ?? node.getAttribute('aria-label') ?? node.placeholder ?? node.textContent].join('/');
  const all = () => [...host.querySelectorAll('button, input, select, textarea, a[href], summary')];
  const was = document.activeElement, held = was && was !== host && host.contains(was) ? name(was) : null, nth = held === null ? 0 : all().filter(n => name(n) === held).indexOf(was);
  const at = held !== null && was.matches('textarea, input[type="text"], input[type="search"]') ? [was.selectionStart, was.selectionEnd] : null;
  draw();
  if (held === null || host.contains(document.activeElement)) return;
  const now = all().filter(n => name(n) === held)[Math.max(0, nth)];
  if (!now) return;
  now.focus({ preventScroll: true });
  if (at && now.setSelectionRange) now.setSelectionRange(...at);
}

/** A line icon of the Studio (icons.js, loaded by the page). */
export const icon = (name, size = 17) => (globalThis.BBIcons ? globalThis.BBIcons.icon(name, size) : null);

export function button(text, attrs = {}, sign = '') {
  return el.action({ ...attrs, class: `k-btn ${attrs.class || ''}`.trim() }, sign ? icon(sign) : null, text ? el('span', {}, text) : null);
}

/** A return destination belongs to the tool, navigation styling and icon belong to the kit. */
export function backButton(text, attrs = {}) {
  return button(text || 'Назад', { ...attrs, class: `k-back ${attrs.class || ''}`.trim() }, 'back');
}

/** Other words and another sign on a button that stays where it is: the keyboard focus stays on it too. */
export function relabel(node, text, sign = '') { setChildren(node, sign ? icon(sign) : null, text ? el('span', {}, text) : null); }

/** A print of a stamp: what was decided. ``look``: draft, wait, good, redo, bad, hold, gone, none; a word of the project's own has none. */
export const stamp = (title, look = '') => el('span', { class: `k-stamp${look ? ` k-ink is-${look}` : ''}` }, el('span', {}, title));

/** The border between two parts that the person moves. ``way()`` — 'x' when the parts stand side by side, 'y' when one is under
 *  another; ``share()`` — how much the first part takes now, from 0 to 1; ``move(share)`` comes while the border goes, ``done()`` when it
 *  is let go, ``reset()`` when it is pressed twice. The arrows move it too. */
export function splitter(label, { way, share, move, done = () => {}, reset = null }) {
  const node = el('div', { class: 'k-split', role: 'separator', tabindex: 0, 'aria-label': label, title: reset ? 'Потяните, чтобы изменить размер. Двойное нажатие вернёт прежний' : 'Потяните, чтобы изменить размер' });
  let hand = null;
  const told = () => { node.setAttribute('aria-orientation', way() === 'x' ? 'vertical' : 'horizontal'); node.setAttribute('aria-valuenow', String(Math.round(share() * 100))); };
  node.addEventListener('pointerdown', ev => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    const box = node.parentElement.getBoundingClientRect(), side = way() === 'x';
    hand = { id: ev.pointerId, side, from: side ? ev.clientX : ev.clientY, was: share(), whole: Math.max(1, side ? box.width : box.height), moved: false };
    node.setPointerCapture(ev.pointerId);
    node.classList.add('is-held');
  });
  node.addEventListener('pointermove', ev => {
    if (hand?.id !== ev.pointerId) return;
    const by = (hand.side ? ev.clientX : ev.clientY) - hand.from;
    if (!hand.moved && Math.abs(by) < 2) return;
    hand.moved = true;
    move(hand.was + by / hand.whole); told();
  });
  const free = ev => { if (hand?.id !== ev.pointerId) return; const { moved } = hand; hand = null; node.classList.remove('is-held'); if (moved) done(); };
  for (const end of ['pointerup', 'pointercancel']) node.addEventListener(end, free);
  if (reset) node.addEventListener('dblclick', () => { reset(); told(); });
  node.addEventListener('keydown', ev => {
    const by = (way() === 'x' ? { ArrowLeft: -1, ArrowRight: 1 } : { ArrowUp: -1, ArrowDown: 1 })[ev.key];
    if (!by) return;
    ev.preventDefault();
    move(share() + by * 0.03); told(); done();
  });
  node.addEventListener('focus', told);
  return node;
}

/** What a small action or an address looks like among words. */
export function link(words, act, attrs = {}) {
  return el(attrs.href ? 'a' : 'button', { ...(attrs.href ? {} : { type: 'button' }), ...attrs, class: `k-link ${attrs.class || ''}`.trim(), on: act }, words);
}

/** One of several, side by side. ``options``: [id, words, icon, hint]. The node has ``set(id)``. */
export function segmented(label, options, value, pick, attrs = {}) {
  const box = el('div', { role: 'group', 'aria-label': label, ...attrs, class: `k-seg ${attrs.class || ''}`.trim() },
    options.map(([id, words, sign, hint]) => el.action({ 'data-id': String(id), title: hint, on: () => { box.set(id); pick(id); } }, sign ? icon(sign, 16) : null, words)));
  box.set = id => { for (const b of box.children) b.setAttribute('aria-pressed', String(b.dataset.id === String(id))); };
  box.set(value);
  return box;
}

/** A row that may be longer than its place. The mouse drags it, and at a side with more to see stands a triangle that moves it on. The node
 *  around the row goes into the page instead of the row; ``node.reveal(part)`` brings a part of the row into sight. */
export function slides(row, what = 'Показать') {
  const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches, move = left => row.scrollTo({ left, behavior: calm() ? 'auto' : 'smooth' });
  const end = (way, words) => el.action({ class: `k-slide-end is-${way}`, tabindex: -1, hidden: true, title: words, 'aria-label': words,
    on: () => { glide = 0; move(row.scrollLeft + (way === 'left' ? -1 : 1) * Math.max(80, row.clientWidth - 110)); } }, icon(way, 20));
  const left = end('left', `${what}: левее`), right = end('right', `${what}: правее`), node = el('div', { class: 'k-slide' }, left, row, right);
  let held = null, dragged = false, glide = 0;
  row.classList.add('k-slide-row');

  function paint() {
    const more = row.scrollWidth - row.clientWidth;
    left.hidden = more < 2 || row.scrollLeft < 2; right.hidden = more < 2 || row.scrollLeft > more - 2;
    row.classList.toggle('is-long', more >= 2);
  }
  row.addEventListener('scroll', paint, { passive: true });
  // a row that comes into the page with one chosen shows the chosen one, not its beginning
  let met = false;
  new ResizeObserver(() => { paint(); if (!met && row.clientWidth) { met = true; const on = row.querySelector('[aria-pressed="true"]'), more = on && on.offsetLeft + on.offsetWidth + 40 - row.clientWidth; if (more > 0) row.scrollLeft = more; } }).observe(row);
  new MutationObserver(paint).observe(row, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['hidden'] });
  document.fonts?.ready.then(paint);

  row.addEventListener('pointerdown', e => {
    glide = 0; dragged = false;
    if (e.pointerType === 'mouse' && !e.button && row.classList.contains('is-long')) held = { id: e.pointerId, x: e.clientX, from: row.scrollLeft, at: e.timeStamp, last: e.clientX, pace: 0 };
  });
  row.addEventListener('pointermove', e => {
    if (!held || e.pointerId !== held.id) return;
    if (!(e.buttons & 1)) { drop(); return; }
    if (!dragged && Math.abs(e.clientX - held.x) < 6) return;   // a hand that trembles on a press does not drag
    if (!dragged) { dragged = true; row.setPointerCapture(e.pointerId); row.classList.add('is-held'); }
    held.pace = held.pace * .6 + .4 * (held.last - e.clientX) / Math.max(1, e.timeStamp - held.at);
    held.last = e.clientX; held.at = e.timeStamp;
    row.scrollLeft = held.from - (e.clientX - held.x);
  });
  /** Let go of in motion, the row goes on a little by itself. */
  function drop(e) {
    if (!held) return;
    const still = !e || e.timeStamp - held.at > 60;
    glide = dragged && !still && !calm() ? held.pace * 16 : 0;
    held = null; row.classList.remove('is-held');
    const on = () => { if (Math.abs(glide) < .4) return; row.scrollLeft += glide; glide *= .93; requestAnimationFrame(on); };
    on();
  }
  for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) row.addEventListener(name, drop);
  row.addEventListener('dragstart', e => e.preventDefault());
  row.addEventListener('click', e => { if (dragged) { dragged = false; e.preventDefault(); e.stopPropagation(); } }, true);   // the button he dragged by is not pressed

  node.reveal = part => {
    if (!part || held || !row.classList.contains('is-long')) return;
    const from = part.offsetLeft - 40, to = part.offsetLeft + part.offsetWidth + 40;
    if (to - from > row.clientWidth) move(from);   // longer than the place: its beginning is read
    else if (from < row.scrollLeft || to > row.scrollLeft + row.clientWidth) move((from + to - row.clientWidth) / 2);
  };
  // One chosen by the keyboard is not left half under a triangle; a press by the mouse moves nothing.
  row.addEventListener('focusin', e => { if (e.target.matches(':focus-visible')) node.reveal([...row.children].find(part => part.contains(e.target))); });
  return node;
}

/** Any number of several. ``options``: [id, words, hint]; ``chosen`` — a list of ids; ``change`` gets the new list in the order of the options. */
export function chips(label, options, chosen, change, attrs = {}) {
  let now = [...chosen];
  return el('div', { role: 'group', 'aria-label': label, ...attrs, class: `k-seg is-free ${attrs.class || ''}`.trim() }, options.map(([id, words, hint]) => el.action({ 'data-id': id, title: hint, 'aria-pressed': String(now.includes(id)), on: ev => {
    now = options.map(o => o[0]).filter(o => (o === id ? !now.includes(o) : now.includes(o)));
    ev.currentTarget.setAttribute('aria-pressed', String(now.includes(id))); change(now);
  } }, words)));
}

/** A slider with its value in words beside its name; the line is filled from ``zero`` (the left end, if not given) to the
 *  value. The node has ``set(value)``. */
export function slider(label, { min, max, step, value, say, change, title, zero = min }) {
  // the value is no <output>: a label belongs to the first control in it, and the slider itself would stay without a name
  const said = el('span', { class: 'k-said' }), input = el.range({ min, max, step, value, title, 'aria-label': label });
  const place = v => (v - min) / (max - min) * 100;
  const paint = () => {
    const ends = [place(zero), place(Number(input.value))].sort((a, b) => a - b);
    said.textContent = say(Number(input.value)); input.setAttribute('aria-valuetext', said.textContent);
    input.style.setProperty('--a', `${ends[0]}%`); input.style.setProperty('--b', `${ends[1]}%`);
  };
  input.addEventListener('input', () => { paint(); change(Number(input.value)); });
  const box = el('label', { class: 'k-field k-slider' }, el('span', { class: 'k-label' }, label, said), input);
  box.set = v => { input.value = v; paint(); };
  paint();
  return box;
}

export const toast = globalThis.BBControls.toastFor(4500);

/** A window over the page with its name and «Закрыть». It is open at once and leaves the page when it is closed. */
export function windowOf(title, body, { class: look = '', shut = null } = {}) {
  const dialog = el('dialog', { class: `k-dialog ${look}`.trim(), 'aria-label': title, on: { close: () => { shut?.(); dialog.remove(); } } },
    el.panelHead(el('h2', {}, title), button('', { class: 'is-small is-sign', 'aria-label': 'Закрыть', on: () => dialog.close() }, 'close')), el('div', { class: 'k-dialog-body' }, body));
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

/** The lines of a list to choose from: [id, words, the name of its group]. Lines of one group stand together under its name. */
export function choicesOf(list, say = (id, words) => words) {
  const groups = new Map();
  for (const [id, words, group = ''] of list) { if (!groups.has(group)) groups.set(group, []); groups.get(group).push(el.option({ value: id }, say(id, words))); }
  return [...groups].map(([name, lines]) => (name ? el('optgroup', { label: name }, lines) : lines));
}

/** What the person has filled in stays with this window of the browser: ``value`` as it was left, ``keep(value)``. */
export function remembered(key) {
  let value = {};
  try { value = JSON.parse(sessionStorage.getItem(key)) || {}; } catch (e) { /* the form simply starts anew */ }
  return { value, keep(now) { try { sessionStorage.setItem(key, JSON.stringify(now)); } catch (e) { /* next time it starts anew */ } } };
}

// ---- words -----------------------------------------------------------------------------------------------

const LATIN = {
  а: 'a', б: 'b', в: 'v', г: 'g', д: 'd', е: 'e', ё: 'yo', ж: 'zh', з: 'z', и: 'i', й: 'y', к: 'k', л: 'l', м: 'm', н: 'n', о: 'o', п: 'p',
  р: 'r', с: 's', т: 't', у: 'u', ф: 'f', х: 'kh', ц: 'ts', ч: 'ch', ш: 'sh', щ: 'shch', ъ: '', ы: 'y', ь: '', э: 'e', ю: 'yu', я: 'ya',
};

/** A name of a file in work out of any words: Latin letters, digits, dots and dashes. */
export function stem(raw, fallback = 'file') {
  const base = String(raw || '').split('/').pop().replace(/\.[a-z0-9]{1,5}$/i, '').toLowerCase();
  return [...base].map(ch => LATIN[ch] ?? ch).join('').replace(/[^a-z0-9_.-]+/g, '-').replace(/^[._-]+/, '').slice(0, 60).replace(/[._-]+$/, '') || fallback;
}

/** The first name of the kind «name», «name-2», «name-3» that is not taken. */
export function freeName(want, taken) {
  const has = new Set(taken);
  let name = want;
  for (let n = 2; has.has(name); n += 1) name = `${want}-${n}`;
  return name;
}

export const fileName = path => String(path || '').split('/').pop();
export const number = (x, digits = 1) => Number(x).toLocaleString('ru-RU', { maximumFractionDigits: digits });
/** «403 файла»: the forms for 1, 2 and 5. The page loads words.js. */
export const count = (n, ...forms) => `${number(n, 0)} ${globalThis.BBWords.plural(n, ...forms)}`;
export const hasCyrillic = text => /[а-яё]/i.test(text || '');

/** «сегодня, 14:05» or «19 дек., 12:22» */
export function when(iso, now = new Date()) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const time = d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
  return d.toDateString() === now.toDateString() ? `сегодня, ${time}` : `${d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' })}, ${time}`;
}

// ---- the Studio around the page ----------------------------------------------------------------------------

/** Whether the page stands inside the Studio: what the Studio does for it (cards of things, other tools) is only there. */
export const inside = () => globalThis.parent && globalThis.parent !== globalThis;
const tell = message => globalThis.parent.postMessage(message, globalThis.location.origin);

/** Listens to the Studio only: ``answers`` maps a kind of message to what is done with it. */
export function fromStudio(answers) {
  globalThis.addEventListener('message', ev => {
    if (ev.source !== globalThis.parent || ev.origin !== globalThis.location.origin || !ev.data || typeof ev.data !== 'object') return;
    if (Object.hasOwn(answers, ev.data.type)) answers[ev.data.type](ev.data);
  });
}

/** The bar over the tool: a word about it, its modes (or steps that follow one another) and a soft «Обновить» that keeps
 *  the place of the person; ``again`` is told of a press on the mode that is open already. ``modes``: [id, words]. In a window of its own the page draws the same switch at its top. */
export function bar({ chip = '', kind = 'switch', modes = [], active = '', pick = null, again = null, refresh = null }) {
  const state = { chip, active };
  let own = null;
  const say = () => {
    if (inside()) tell({ type: 'bb-tool-bar', chip: state.chip, kind, reads: Boolean(refresh), active: state.active, modes: modes.map(([id, title]) => ({ id, title })) });
    else if (own) own.set(state.active);
  };
  const go = id => { if (id === state.active || !modes.some(m => m[0] === id)) return; state.active = id; say(); pick?.(id); };
  const stand = () => {
    own?.remove(); own = null;
    if (modes.length) { own = segmented('Режимы', modes, state.active, id => (id === state.active ? again?.(id) : go(id)), { class: 'k-own-bar' }); document.body.prepend(own); }
  };
  if (inside()) fromStudio({ 'bb-tool-mode': msg => (msg.id === state.active ? again?.(msg.id) : go(msg.id)), 'bb-tool-refresh': () => refresh?.() });
  else stand();
  say();
  return { go, chip(text) { state.chip = text; say(); },
    /** The modes are others than the page began with. */
    modes(list) { modes = list; if (!inside()) stand(); say(); },
    /** The mode that is open, told without opening it: the page did not go where it was asked to. */
    stand(id) { state.active = id; say(); } };
}

/** Puts files into the card of a thing of the project: the Studio asks which one, unless ``more`` says it: ``{thing}`` or ``{card: {name, title, kind}}``
 *  for a card not in work yet, ``files: [{file, role}]`` of the computer, ``have`` — roles the thing has files for already (packages.js, ``save``). */
export const saveToThing = (project, sources, text = '', more = {}) => tell({ type: 'bb-save-to-thing', project, sources, text, ...more });
/** The page of a thing on the conveyor, at a step when it is given. */
export const openResource = (project, id) => tell({ type: 'bb-open-resource', project, id });
export const openThing = (project, thing, step = '') => tell({ type: 'bb-open-thing', project, thing, step });
/** A file of the project («companion:…» — of what BuildBible keeps) in the viewer of the Studio. */
export const openFile = (project, path) => tell({ type: 'bb-open-file', project, path });
/** Another tool; ``more``: ``open`` — a file its page takes («product:art/chair.glb»), ``card`` — the thing its page opens on. */
export const openTool = (tool, project, more = {}) => tell({ type: 'bb-open-tool', tool, project, ...more });

// ---- a project: its files and jobs ---------------------------------------------------------------------------

export async function api(url, options = {}) {
  const headers = options.body && typeof options.body === 'string' ? { 'Content-Type': 'application/json' } : {};
  const res = await fetch(url, { ...options, headers: { ...headers, ...(options.headers || {}) } });
  const body = await res.json().catch(() => ({}));
  if (res.ok) return body;
  const first = Array.isArray(body.detail) ? body.detail[0] : null;
  throw Object.assign(new Error((typeof body.detail === 'string' && body.detail) || first?.msg || body.error || res.statusText || `Ошибка HTTP ${res.status}`), { status: res.status, body });
}
const post = (url, body = {}) => api(url, { method: 'POST', body: JSON.stringify(body) });
const wait = ms => new Promise(done => setTimeout(done, ms));

export const ENDED = new Set(['preview', 'failed', 'cancelled', 'interrupted', 'uncertain']);

/** A project of the Studio as a tool's page works with it. */
export function projectOf(id, query = new URLSearchParams(globalThis.location?.search || '')) {
  const card = query.get('card'), kind = query.get('resource_kind');
  const thing = query.get('project') === id && kind && /^(?:t-[0-9a-f]{8}|d-[0-9a-f]{24})$/.test(card) ? card : '';
  const resourceId = thing && query.get('resource_id') || '';
  const matches = link => resourceId && link?.resource_id ? link.resource_id === resourceId : link?.thing === thing;
  const base = `/api/connected/${encodeURIComponent(id)}`, job = j => `${base}/jobs/${encodeURIComponent(j)}`;
  const names = async () => ((await api(`${base}/workbench`)).assets || []).map(a => a.asset);
  const own = {
    id, base, thing, resourceId, scope: thing ? `${id}:${thing}` : id,
    jobs: list => thing ? list.filter(job => {
      if (job.binding?.type === 'resource' && matches(job.binding)) return true;
      if (job.origin?.thing) return matches(job.origin);
      if (Object.values(job.inputs || {}).some(input => resourceId && input?.resource_id ? input.resource_id === resourceId : input?.card === thing)) return true;
      const links = Object.values(job.resource_bindings || {});
      return links.length && links.every(link => link?.type === 'resource' && matches(link));
    }) : list,
    /** Re-check the current package when the editor mounts. A card without a file opens an empty workspace. */
    async resourceFile(tool) {
      const source = await own.resourceInput(tool);
      if (!source) return null;
      const { checkedResourceBytes } = await import('./resource-input.mjs');
      const { buffer, type } = await checkedResourceBytes(source);
      return { ...source, file: new File([buffer], source.title, { type }) };
    },
    async resourceInput(tool) {
      const open = query.get('open');
      if (!thing || !open) return null;
      const data = await api(thing.startsWith('d-') ? `${base}/conveyor/packages?card=${thing}` : `${base}/conveyor/things/${thing}/packages`);
      if (resourceId && (!/^r-[0-9a-f]{32}$/.test(resourceId) || data.resource_id !== resourceId)) {
        throw new Error('Идентификатор ресурса не совпал с карточкой. Открой ресурс из Досье заново.');
      }
      const allowed = data.template?.inputs?.[tool] || [];
      if (open.startsWith('product:')) {
        const path = open.slice('product:'.length), sha = query.get('sha256'), role = query.get('role');
        const sources = (data.sources || []).filter(f => f.thing === thing && f.thing_kind === kind &&
          f.state === 'source' && f.path === open && f.role === role && f.sha256 === sha &&
          f.ref?.startsWith(`card:${thing}/${sha}/`) && /^[0-9a-f]{16}$/.test(f.ref.split('/').pop()));
        if (data.thing !== thing || data.template?.kind !== kind || data.missing || data.temporary || sources.length !== 1 ||
            !/^[0-9a-f]{64}$/.test(sha) || !role || !allowed.some(r => r.endsWith('*') ? role.startsWith(r.slice(0, -1)) : role === r)) {
          throw new Error('Файл проекта изменился или больше не связан с карточкой. Открой его из Досье заново.');
        }
        const file = sources[0];
        return { title: file.file, role, kind: file.kind, root: 'product', path, sha, resource_id: data.resource_id || '', state: 'source',
          ref: file.ref, url: own.url('product', path) };
      }
      const version = data.versions?.find(v => v.version === data.current && v.kept && !v.temporary && v.state === 'acc');
      const file = version?.files?.find(f => !f.temporary && f.path === open && f.role === query.get('role') && f.sha256 === query.get('sha256'));
      if (data.thing !== thing || data.template?.kind !== kind || data.missing || data.temporary || !file ||
          !open.startsWith(`companion:packages/${thing}/v${version.version}/`) ||
          !allowed.some(r => r.endsWith('*') ? file.role.startsWith(r.slice(0, -1)) : r === file.role)) {
        throw new Error('Файл в карточке изменился или больше не доступен. Откройте его заново из карточки.');
      }
      const path = open.slice('companion:'.length);
      return { title: file.file, role: file.role, kind: file.kind, root: 'companion', path, sha: file.sha256, resource_id: data.resource_id || '',
        ref: file.ref, url: own.url('companion', path) };
    },
    /** The address of a file: ``root`` is «product» (the project itself) or «companion» (what BuildBible keeps for it). */
    url: (root, path, more = '') => `${base}/file?root=${encodeURIComponent(root)}&path=${encodeURIComponent(path)}${more}`,
    workbench: () => api(`${base}/workbench`),
    post: (path, body) => post(`${base}${path}`, body),
    /** Files of a kind; ``under``: only in these folders, ``skip``: not in these. */
    find: (kind, root = 'product', { under = [], skip = [] } = {}) => api(`${base}/find?${new URLSearchParams([['kind', kind], ['root', root], ...under.map(d => ['under', d]), ...skip.map(d => ['skip', d])])}`),
    act: (tool, action, payload = {}) => post(`/api/workbench/tools/${encodeURIComponent(tool)}/action`, { action, payload: { project: id, ...payload } }),
    /** A list that takes seconds to find: ``draw`` gets it at once as it was last time (``last``), then as it is now; ``same`` — the second is what
     *  the screen shows already. The tool names such actions itself: ``kept_actions`` (onboarding/last_answers.py). */
    async lately(tool, action, payload, draw) {
      const ask = have => post(`/api/workbench/tools/${encodeURIComponent(tool)}/action`, { action, payload: { project: id, ...payload }, have });
      const got = await ask('');
      if (!got.kept) return draw(got.answer, {});
      let { sign } = got;
      try { await draw(got.answer, { last: true }); } catch (e) { sign = 'unread'; }   // another version of the Studio has kept it
      const now = await ask(sign);
      return draw(now.same ? got.answer : now.answer, { same: Boolean(now.same) });
    },
    start: request => post(`${base}/jobs`, thing ? { ...request, thing, ...(resourceId && { resource_id: resourceId }) } : request),
    job: j => api(job(j)),
    cancel: j => post(`${job(j)}/cancel`),
    hurry: j => post(`${job(j)}/hurry`),
    /** Follows a job to its end; ``seen`` gets every state. A short loss of the Studio is waited out. */
    async watch(j, seen) {
      for (let misses = 0; ;) {
        try {
          const state = await api(job(j));
          misses = 0;
          seen?.(state);
          if (ENDED.has(state.status)) return state;
        } catch (e) {
          if (e.status && e.status < 500) throw e;
          if ((misses += 1) > 30) throw e;
        }
        await wait(700);
      }
    },
    /** An output of a job stays in the project under a name made of ``words``; the name it got is returned. */
    async keep(j, output, words) {
      const asset = freeName(stem(words), await names());
      const saved = await post(`${job(j)}/keep`, { output, asset });
      if (saved?.resource_warning) toast(`Файл сохранён без привязки к карточке. ${saved.resource_warning.message}`, true);
      return asset;
    },
    /** A file of the project is taken into work (once: the same content is not copied again) → «asset@sha». */
    async take(root, path) {
      const a = await post(`${base}/assets`, { asset: freeName(stem(path), await names()), source: root, path, reuse: true });
      return `${a.asset}@${a.sha}`;
    },
    /** A file from this computer → «asset@sha». */
    async upload(file) {
      const asset = freeName(stem(file.name), await names());
      const a = await api(`${base}/assets/${encodeURIComponent(asset)}/content?name=${encodeURIComponent(file.name)}`, { method: 'PUT', body: file })
        .catch(e => { throw e.status === 413 && !e.body.detail ? new Error(`Сайт не пропустил файл: ${number(file.size / 1048576)} МБ для него много. С самого компьютера, где стоит Студия, он загрузится`) : e; });
      return `${a.asset}@${a.sha}`;
    },
    /** The reference of a file BuildBible keeps already, a revision in work or a result of a job; '' for any other. */
    async held(path) {
      const rev = /^assets\/([^/]+)\/revs\/([0-9a-f]{64})\/[^/]+$/.exec(path), out = /^jobs\/([^/]+)\/(.+)$/.exec(path);
      if (rev) return `${rev[1]}@${rev[2]}`;
      const state = out && await api(job(out[1])), made = state && Object.entries(state.outputs || {}).find(([, o]) => o.file === out[2]);
      return made ? `job:${out[1]}/${made[0]}@${made[1].sha}` : '';
    },
    /** What a job is given: a result or a file in work has its ``ref`` already; a file of the project (``root``, ``path``)
     *  or of this computer (``file``) is taken into work only now, when it is needed. */
    async ref(source) {
      source.ref ||= source.file ? await own.upload(source.file) : (source.root === 'companion' && await own.held(source.path)) || await own.take(source.root, source.path);
      return source.ref;
    },
    /** The name of the file in work: some windows of the Studio take nothing else. A result of a job stays in the project for it. */
    async asset(source) {
      const ref = await own.ref(source), out = /^job:([^/]+)\/([^@]+)@/.exec(ref);
      if (out) return own.keep(out[1], out[2], source.title);
      if (ref.startsWith('card:')) {
        const asset = await own.take(source.root, source.path);
        if (asset.split('@')[1] !== source.sha) throw Error('Файл изменился. Открой карточку заново.');
        return asset.split('@')[0];
      }
      return (ref.startsWith('pack:') ? await own.take(source.root, source.path) : ref).split('@')[0];
    },
    /** An output of a finished job as a source for the next one. */
    made(job, output, title) {
      const o = job.outputs[output], path = `jobs/${job.id}/${o.file}`;
      return { title, path, sha: o.sha, url: own.url('companion', path), ref: `job:${job.id}/${output}@${o.sha}` };
    },
  };
  return own;
}

/** The line of a job under way: what it does, how far it is, «Не ждать» and «Остановить». The same line is told of every
 *  next state by ``set(job)``: its buttons stay under the pointer and the keyboard. */
export function jobLine(project, job, failed) {
  const line = el('i', {}), words = el('span', { class: 'k-job-words' });
  const act = (words, title, call) => { const b = button(words, { class: 'is-small', title, on: async () => { b.disabled = true; try { await call(); } catch (e) { b.disabled = false; failed(e.message); } } }); return b; };
  const hurry = act('Не ждать', 'Запустить, хотя компьютер занят: он может надолго замедлиться', () => project.hurry(job.id));
  const node = el('div', { class: 'k-job' }, words, el('span', { class: 'k-job-line', 'aria-hidden': 'true' }, line), hurry,
    act('Остановить', 'Остановить задание', () => project.cancel(job.id)));
  words.setAttribute('role', 'status');
  node.job = job.id;
  node.set = now => {
    const p = now.progress || {}, said = p.text || (now.status === 'queued' ? 'Жду очереди' : 'Работаю');
    if (words.textContent !== said) words.textContent = said;
    line.style.width = `${(p.fraction || 0) * 100}%`;
    hurry.hidden = !p.waiting || p.waiting === 'turn';
  };
  node.set(job);
  return node;
}
