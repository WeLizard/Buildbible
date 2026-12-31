// The main page (V-170, the picture «Главная»): what waits for the owner in all projects, what this computer is
// busy with, and the projects themselves. A thing that waits is decided on its row when one press is enough; to look at it
// whole it is opened over the page with the queue beside it. The project page keeps its own buttons for the same things.
(function () {
  'use strict';

  const Page = window.BBConnected, Now = window.BBNow, { plural } = window.BBWords;
  const { el, api, toast, composer, unsaved, pageState, listState, viewFile, showProject, renderPush, refreshNav, navSoon } = Page.page;
  const { wordsOf, askOf } = Now;
  const page = document.getElementById('home'), whole = document.getElementById('attention-body');
  if (!page || !whole) return;

  const enc = encodeURIComponent;
  const button = (label, cls, run, attrs = {}) => el('button', { type: 'button', class: cls, ...attrs, on: { click: run } }, label);

  // Rows live as long as their thing: a press that has begun on a button ends on it, though the list was read anew meanwhile.
  // ``rows``: [{ key, shape, make(), paint(node) }] — a row is made again only when its shape has changed.
  function fill(list, rows) {
    const had = list.rows || new Map(), next = new Map();
    rows.forEach(r => { const old = had.get(r.key); next.set(r.key, old && old.shape === r.shape ? old : { shape: r.shape, node: r.make() }); });
    list.rows = next;
    const nodes = [...next.values()].map(x => x.node), keep = new Set(nodes);
    [...list.children].forEach(node => { if (!keep.has(node)) node.remove(); });
    nodes.forEach((node, i) => { if (list.children[i] !== node) list.insertBefore(node, list.children[i] || null); });
    rows.forEach(r => { if (r.paint) r.paint(next.get(r.key).node); });
  }

  // ---- the page --------------------------------------------------------------------------------------------------
  const FIRST = 4, MORE = 10;
  const at = { all: [], read: null, lost: null, pick: null, named: null, next: 0, done: null, asked: [], mode: 'page', boxes: new Map(), made: new Map(), turned: null, begin: null, shown: FIRST, only: null };
  const nowhere = () => !document.activeElement || document.activeElement === document.body; // the button he pressed is gone, and the keyboard with it
  const opened = () => whole.querySelector('.at-d-title') || whole.querySelector('.at-side .qs-card') || whole.querySelector('.at-back button'); // the beginning of what is opened over the page
  const land = node => { if (node && nowhere()) node.focus({ preventScroll: true }); };

  const waits = {
    n: el('span', { class: 'hm-n', hidden: true }), only: el('span', { class: 'hm-only' }), one: el('span', { class: 'hm-one' }),
    said: el('div', { class: 'hm-said', role: 'status' }), list: el('ul', { class: 'hm-list' }), more: el('div', { class: 'hm-more' }),
  };
  const pc = { body: el('div', { class: 'hm-pc-body' }, el('p', { class: 'hm-calm' }, 'Смотрю, чем занят компьютер…')) };
  pc.node = el('section', { class: 'hm-pc', 'aria-labelledby': 'hm-pc-h' }, el('div', { class: 'hm-h' }, el('h3', { id: 'hm-pc-h' }, 'Вычисления на ПК')), pc.body,
    el('section', { id: 'mb-attention', class: 'mb-attn' }));
  const projects = { n: el('span', { class: 'hm-many' }), grid: el('div', { class: 'hm-grid' }), more: el('div', { class: 'hm-more' }), all: false, rows: null, cols: 0 };
  page.replaceChildren(
    el('h2', { class: 'section-title' }, 'Главная'),
    el('div', { class: 'hm-top' },
      el('section', { class: 'hm-waits', 'aria-labelledby': 'hm-waits-h' }, el('div', { class: 'hm-h' }, el('h3', { id: 'hm-waits-h' }, 'Ждут меня'), waits.n, waits.only, waits.one), waits.said, waits.list, waits.more),
      pc.node),
    el('section', { class: 'hm-projects', 'aria-labelledby': 'hm-projects-h' },
      el('div', { class: 'hm-h' }, el('h3', { id: 'hm-projects-h' }, 'Проекты'), projects.n, el('span', { class: 'hm-one' }, button('Добавить проекты', 'secondary small', () => document.querySelector('.nav-item[data-view="connected"]').click()))),
      projects.grid, projects.more));

  /** The item of the menu opens the page; a notification — the thing it was about. */
  function open() {
    const named = at.named;
    at.named = null;
    at.pick = named;
    at.done = null;
    at.made.clear();
    if (named) { at.only = null; whole.replaceChildren(); } // what was opened there before is another thing
    turn(named ? 'whole' : 'page');
    readWaits(named);
    renderPush();
    requestAnimationFrame(paintProjects); // the page is on the screen by then: its pictures are asked for
  }

  let left = 0; // how far the page was scrolled when a thing was opened over it
  function turn(mode) {
    const view = page.parentElement;
    if (at.mode === 'page' && mode !== 'page') left = view.scrollTop;
    const back = at.mode !== 'page' && mode === 'page';
    at.mode = mode;
    page.hidden = mode !== 'page';
    whole.hidden = mode === 'page';
    view.scrollTop = back ? left : 0;
  }
  function toPage() {
    const from = at.pick;
    at.pick = null; at.done = null;
    turn('page');
    paintWaits();
    const row = [...waits.list.querySelectorAll('.hm-w')].find(r => r.dataset.key === from);
    (row ? row.querySelector('.hm-w-title') : waits.list.querySelector('.hm-w-title'))?.focus({ preventScroll: true });
    if (at.stale) readWaits();
  }

  // ---- what waits: read ------------------------------------------------------------------------------------------
  const keyOf = (r, i) => `${r.id}|${i.kind}|${i.target}`;
  const stampOf = x => `${x.key}|${x.i.result || ''}|${x.i.at || ''}`;
  const quiet = ({ i }) => Number(!!(i.quiet || (i.question && i.question.from === 'setup')));
  // A thing whose time nobody wrote down stands by the last event of its project.
  const time = ({ r, i }) => Date.parse(i.at || (i.question && i.question.date) || r.last_event_at || '') || 0;
  /** The queue as it stands: the newest first; what nobody hurries him with (a quiet conversation, a question of a connection)
      after all the rest. What he has just decided stays a line in its place, unless something new has come about it.
      ``asked`` — when this list was asked for: one asked for before he decided does not know of it yet. */
  function queueOf(list, asked) {
    const out = list.filter(x => {
      const mine = at.made.get(x.key);
      if (!mine) return true;
      if (stampOf(mine) === stampOf(x) && asked <= mine.when) return false;
      at.made.delete(x.key);
      return true;
    });
    return [...out, ...at.made.values()].sort((a, b) => quiet(a) - quiet(b) || time(b) - time(a));
  }
  /** What is gone through one after another: of one project while the page shows only it. */
  const mine = () => (at.only ? at.all.filter(x => x.r.id === at.only.id) : at.all);
  /** He has decided: on the page a line stays where the row was, over the page the next thing takes its place. */
  function settle(x, line) {
    if (at.mode === 'whole') {
      at.done = line;
      if (at.pick === x.key) { at.next = Math.max(0, mine().findIndex(y => y.key === x.key)); at.pick = null; } // he may be looking at another one by now
      readWaits();
    } else {
      at.made.set(x.key, { ...x, done: line, when: Date.now() });
      at.all = queueOf(at.all.filter(y => !y.done), 0);
      paintWaits();
      stepFrom(x.key);
    }
    navSoon();
  }
  function stepFrom(key) {
    const rows = [...waits.list.children], k = rows.findIndex(row => row.dataset.key === key);
    const next = [...rows.slice(k + 1), ...rows.slice(0, Math.max(0, k)).reverse()].find(row => row.matches('.hm-w'));
    land(next ? next.querySelector('.hm-w-title') : waits.more.querySelector('button'));
  }
  let reading = 0;
  /** ``named`` — the key of the thing a notification was about. */
  async function readWaits(named = null) {
    const ticket = ++reading, asked = Date.now();
    let rows;
    if (!at.read) { waits.list.replaceChildren(el('li', { class: 'hm-calm' }, 'Читаю, что ждёт вас в проектах…')); waits.list.rows = null; }
    if (at.mode === 'whole' && !whole.childElementCount) whole.replaceChildren(el('p', { class: 'cx-muted' }, 'Читаю, что ждёт вас в проектах…'));
    try { rows = await api('/api/attention'); } catch (e) {
      if (ticket !== reading) return;
      at.lost = e.message; at.stale = true;
      if (!at.read) waits.list.replaceChildren(el('li', { class: 'hm-calm' }, e.message));
      else paintWaits();
      if (at.mode === 'whole' && (!at.pick || !whole.querySelector('.at-side'))) { // what stood here is decided, and what comes next is not known
        whole.replaceChildren(backLink(), el('div', { class: 'at-said' }), el('p', { class: 'cx-warn' }, `Очередь не прочиталась: ${e.message}`), button('Прочитать снова', 'secondary', () => readWaits(at.pick)));
        paintSaid();
      }
      return;
    }
    if (ticket !== reading) return;
    at.read = Date.now(); at.stale = false; at.lost = null;
    at.all = queueOf(rows.flatMap(r => r.items.map(i => ({ r, i, key: keyOf(r, i) }))), asked);
    if (named && !at.all.some(x => x.key === named)) { at.pick = null; turn('page'); at.done = 'Это уже решено'; }
    if (at.mode === 'whole') {
      const queue = mine(), gone = !queue.some(x => x.key === at.pick);
      if (gone) { // The decided thing has left the queue: the one that stood after it takes its place.
        const x = queue[Math.min(at.next, queue.length - 1)];
        at.pick = x ? x.key : null;
      }
      paintWhole();
      if (gone) land(opened());
    }
    paintWaits();
    readAsked();
  }

  // Questions of every project (V-156): the projects' own registers too, which are not in this queue one by one.
  const askedIn = r => ({ head: el('button', { class: 'link qs-project', type: 'button', title: 'Открыть проект', on: { click: () => showProject(r.id) } },
    Page.icon(r), el('span', {}, r.name)) });
  async function readAsked() {
    let rows;
    try { rows = await api('/api/questions'); } catch (e) { return; }
    // What BuildBible asks about a connection comes after what the projects and the agents ask.
    const place = e => (e.q.from === 'setup' ? 2 : e.q.blocks ? 0 : 1);
    at.asked = rows.flatMap(r => r.items.map(q => ({ projectId: r.id, q, ...askedIn(r) }))).sort((a, b) => place(a) - place(b));
    paintAsked();
  }
  function paintAsked() {
    const n = window.BBQuestions.waits(at.asked);
    waits.one.replaceChildren(...(n ? [el('span', { class: 'hm-many' }, `${n} ${plural(n, 'вопрос', 'вопроса', 'вопросов')}`),
      button('Отвечать по одному', 'primary small', () => { turn('deck'); whole.replaceChildren(backLink(), askedDeck()); })] : []));
  }
  const askedDeck = () => window.BBQuestions.deck({ key: 'everywhere', entries: at.asked, changed: () => { at.stale = true; navSoon(); },
    lost: async () => { await readAsked(); whole.replaceChildren(backLink(), askedDeck()); },
    extra: e => (['pipeline', 'queue'].includes(e.q.asks) ? el('div', { class: 'cx-row' }, button('Выбрать в проекте', 'secondary',
      () => { pageState(e.projectId).tab = 'questions'; showProject(e.projectId); })) : null) });
  const backLink = () => el('div', { class: 'at-back' }, button('← Главная', 'link', toPage));

  // ---- what waits: decided by one press --------------------------------------------------------------------------
  const project = r => `/api/connected/${enc(r.id)}`;
  const post = (r, path, body, method = 'POST') => api(`${project(r)}/${path}`, { method, ...(body ? { body: JSON.stringify(body) } : {}) });
  const step = ({ r, i }, action, text = '') => post(r, `conveyor/things/${enc(i.thing)}/steps/${enc(i.step)}`, { action, text, ref: i.kind === 'conveyor_review' ? i.result : null });
  const lastOf = i => (window.BBAnswer && i.attempts && i.attempts[i.attempts.length - 1]) || null;
  const stampsOf = a => (a.shows || []).flatMap(p => [p.was, p.now]).filter(f => f && f.stamp).map(f => f.stamp);

  const stampCard = ({ r, i }, value, note = '') => post(r, 'conveyor/card', { name: i.card, field: i.field, value, note });

  /** Its words, the call, the line that stays when it is done; null when it has to be looked at first. */
  function oneStep(x) {
    const { r, i } = x, title = wordsOf(i).title;
    switch (i.kind) {
      case 'acceptance': {
        const a = lastOf(i), seen = a ? stampsOf(a) : [];
        return { label: 'Принять', yes: true, line: `Принято: ${title}`, hint: i.listed ? `Задача станет сделанной и в ${i.listed}` : null,
          run: () => (a ? post(r, 'tasks/decide', { task: i.target, decision: 'accept', ref: i.result, text: '', marks: [], close: i.listed !== undefined, ...(seen.length ? { seen } : {}) })
            : post(r, 'events', { kind: 'accept', target: i.target, text: 'Принято', ref: i.result })) };
      }
      case 'conveyor_review': return { label: 'Годится', yes: true, line: `Принято: ${title}`, run: () => step(x, 'accept') };
      case 'conveyor_product': return { label: 'Всё хорошо', yes: true, line: `Принято: ${title}`, run: () => step(x, 'accept') };
      case 'card_review': return { label: 'Утвердить', yes: true, line: `Утверждено: ${title}`, run: () => stampCard(x, i.yes) };
      case 'run_done': return { label: 'Прочитано', line: 'Отмечено прочитанным', run: () => post(r, `runs/${enc(i.target)}/seen`, { seen: true }) };
      case 'duty_report': return { label: 'Прочитано', line: 'Сообщение агента прочитано', run: () => post(r, `duty/reports/${enc(i.target)}/read`) };
      case 'duty_failed': return { label: 'Убрать', line: 'Убрано из списка', run: () => post(r, `duty/events/${enc(i.target)}`, null, 'DELETE') };
      default: return null;
    }
  }

  /** The place in the project where it is seen or done, for the things that have one. */
  function placeOf({ r, i }) {
    const tab = id => () => { pageState(r.id).tab = id; showProject(r.id); };
    if (i.kind === 'said_tasks') return ['Открыть задачи', () => { Object.assign(listState('tasks', r.id), { chip: 'review', sel: null, q: '' }); tab('tasks')(); }];
    if (String(i.kind).startsWith('conveyor_')) return ['Открыть вещь', () => Page.openThing(r.id, i.thing, i.step)];
    if (i.kind === 'card_review') return ['Открыть досье', () => window.BBTools.openById('dossier', r.id, { card: i.card })];
    if (i.kind === 'run_done') return ['Открыть разговор', () => { if (window.BBRuns) window.BBRuns.select(r.id, i.target); tab('agents')(); }];
    return i.kind === 'duty_paused' ? ['Открыть дежурного агента', tab('agents')] : null;
  }

  // ---- what waits: the rows of the page --------------------------------------------------------------------------
  const who = i => [!i.agent ? '' : i.agent === 'owner' ? 'сделали вы' : `агент ${i.agent}`, i.at && Now.moment(i.at)].filter(Boolean).join(', ');
  const upper = text => (text ? text[0].toUpperCase() + text.slice(1) : '');
  const said = i => {
    const words = i.question ? (i.question.text && i.question.text !== i.question.title ? i.question.text : '') : wordsOf(i).more;
    return Now.foreign(words) ? '' : Now.plain(words || '');
  };

  function openItem(x, begin = null) {
    at.pick = x.key; at.done = null; at.begin = begin;
    at.made.clear();
    at.all = at.all.filter(y => !y.done);
    turn('whole');
    paintWhole();
    if (!begin) opened().focus({ preventScroll: true });
  }

  // The newest picture of what was done or what is asked about; a recording shows its first frame.
  function picture(x) {
    const { r, i } = x, last = lastOf(i), q = i.question || {};
    const now = last && (last.shows || []).map(p => p.now).find(f => f && ['image', 'video'].includes(f.kind));
    const asked = (q.images || [])[0] || (q.options || []).map(o => o.image).find(Boolean);
    const src = now ? window.BBAnswer.url(r.id, now, now.kind === 'image' && 480) : i.picture ? `${takePicture(r.id, i.picture)}&small=480`
      : asked ? `${project(r)}/file?${new URLSearchParams({ root: asked.root, path: asked.path, small: '480' })}` : null;
    if (!src) return null;
    const box = el('span', { class: 'hm-w-pic', 'aria-hidden': 'true' }), gone = () => box.remove();
    box.append(now && now.kind === 'video' ? el('video', { src: `${src}#t=0.1`, preload: 'metadata', muted: true, playsinline: true, on: { error: gone } })
      : el('img', { src, alt: '', loading: 'lazy', decoding: 'async', on: { error: gone } }));
    if (now && now.kind === 'video') box.classList.add('is-video');
    return box;
  }

  function waitRow(x) {
    const { r, i } = x, w = wordsOf(i), ask = askOf(i.kind), once = oneStep(x), there = placeOf(x), more = said(i);
    const acts = el('div', { class: 'hm-w-acts' });
    const press = once && button(once.label, once.yes ? 'ta-yes' : 'secondary', async () => {
      acts.querySelectorAll('button').forEach(b => { b.disabled = true; });
      try {
        const made = await once.run();
        if (made && made.note) toast(made.note, true);
        settle(x, once.line);
      } catch (e) {
        acts.querySelectorAll('button').forEach(b => { b.disabled = false; });
        if (e.status === 409) await readWaits(); // another answer has come meanwhile: he looks at that one
        toast(e.message, true);
        if (at.mode === 'page') land(press.isConnected ? press : [...waits.list.children].find(row => row.dataset.key === x.key)?.querySelector('.hm-w-title'));
      }
    }, { title: once.hint });
    if (['said_tasks', 'conveyor_stale', 'duty_paused'].includes(i.kind)) acts.append(button(i.kind === 'duty_paused' ? 'Открыть' : there[0], 'secondary', there[1]));
    else if (i.kind === 'run_done') acts.append(button('Прочитать', 'secondary', there[1]), press);
    else if (once) acts.append(...[press, once.yes ? button(['acceptance', 'card_review'].includes(i.kind) ? 'На доработку' : 'Переделать', 'ta-no', () => openItem(x, 'back')) : null].filter(Boolean));
    else acts.append(button(ask.button, i.question ? 'primary' : 'secondary', () => openItem(x)));
    return el('li', { class: `hm-w${ask.bad ? ' is-bad' : ''}`, 'data-key': x.key },
      el('div', { class: 'hm-w-text' },
        el('div', { class: 'hm-w-head' }, button(w.title, 'hm-w-title', () => openItem(x)), el('span', { class: 'hm-tag' }, Page.icon(r), r.name)),
        el('div', { class: 'hm-w-who' }, who(i)),
        ask.bad || !more ? el('p', { class: 'hm-w-note' }, upper(w.note)) : null,
        more ? el('p', { class: 'hm-w-more' }, more) : null, acts),
      picture(x));
  }

  function paintWaits() {
    const open = at.all.filter(x => !x.done), queue = mine(), wait = queue.filter(x => !x.done).length;
    waits.n.textContent = String(open.length); waits.n.hidden = !open.length;
    waits.only.replaceChildren(...(at.only ? [button(`Только ${at.only.name} ✕`, 'secondary small', () => { at.only = null; at.shown = FIRST; paintWaits(); }, { title: 'Показать все проекты' })] : []));
    waits.said.replaceChildren(...(typeof at.done === 'string' && at.mode === 'page' ? [el('div', { class: 'at-done' }, `✓ ${at.done}`)] : []),
      ...(at.lost && at.read ? [el('p', { class: 'cx-warn' }, `Очередь не обновилась: ${at.lost.replace(/[.\s]+$/, '')}. Здесь то, что было ${Now.moment(new Date(at.read).toISOString())}.`)] : []));
    // What he has just decided stays a line in its place: the rows under it do not jump under his hand.
    let left = at.shown;
    const seen = queue.filter(x => x.done ? left > 0 : left-- > 0);
    if (!wait && !seen.length) {
      waits.list.rows = null;
      waits.list.replaceChildren(el('li', { class: 'hm-calm' }, at.only ? `В проекте ${at.only.name} вас ничего не ждёт.` : 'Сейчас вас ничего не ждёт. Когда агент закончит работу или задаст вопрос, это появится здесь.'));
    } else {
      if (!waits.list.rows) waits.list.replaceChildren();
      fill(waits.list, seen.map(x => (x.done ? { key: x.key, shape: `✓ ${x.done}`, make: () => el('li', { class: 'at-done', role: 'status', 'data-key': x.key }, `✓ ${x.done}`) }
        : { key: x.key, shape: JSON.stringify([x.r.name, x.r.appearance, x.i, Now.moment(x.i.at || 0)]), make: () => waitRow(x) })));
    }
    const rest = wait - at.shown;
    waits.more.replaceChildren(...(rest > 0 ? [button(`Показать ещё ${Math.min(rest, MORE)}`, 'secondary small', () => {
      const from = waits.list.childElementCount;
      at.shown += MORE; paintWaits();
      waits.list.children[from]?.querySelector('button')?.focus({ preventScroll: true });
    })] : []), ...(wait > 1 ? [button(`Разобрать подряд: ${wait}`, 'link', () => openItem(queue.find(x => !x.done)))] : []));
  }

  // ---- what waits: one thing over the whole width ----------------------------------------------------------------
  function paintWhole() {
    if (at.mode !== 'whole') return;
    const done = el('div', { class: 'at-said' }), all = mine();
    if (!all.length) {
      const about = 'Когда агент закончит работу или задаст вопрос, это появится здесь.', rest = at.all.length;
      whole.replaceChildren(backLink(), done, window.BBStubs.empty({ glyph: 'toggles', title: at.only ? `В проекте ${at.only.name} вас ничего не ждёт` : 'Сейчас вас ничего не ждёт', about,
        action: rest ? button(`Разобрать остальные проекты: ${rest}`, 'secondary', () => { at.only = null; at.done = null; paintWhole(); land(opened()); }) : null }));
      paintSaid();
      return;
    }
    const n = Math.max(0, all.findIndex(x => x.key === at.pick));
    at.pick = all[n].key;
    const queue = el('div', { class: 'at-queue', role: 'listbox', 'aria-label': `Ждут вас: ${all.length}` },
      ...all.map((x, k) => {
        const w = wordsOf(x.i);
        return el('button', { type: 'button', role: 'option', class: 'at-q' + (k === n ? ' is-on' : ''), 'aria-selected': String(k === n),
          on: { click: () => { at.pick = x.key; at.done = null; const top = queue.scrollTop; paintWhole(); whole.querySelector('.at-queue').scrollTop = top; whole.querySelector('.at-decide')?.scrollIntoView({ block: 'nearest' }); } } },
        Page.icon(x.r), el('span', { class: 'at-q-text' }, el('span', { class: 'at-q-name' }, w.title),
          el('span', { class: `at-q-note${askOf(x.i.kind).bad ? ' is-bad' : ''}` }, `${x.r.name}, ${w.note}`)));
      }));
    const field = document.activeElement, first = !whole.querySelector('.at-queue');
    whole.replaceChildren(backLink(), el('div', { class: 'at-split' }, queue, el('div', { class: 'at-side' }, done, boxOf(all[n]))));
    if (field && field !== document.activeElement && whole.contains(field)) field.focus({ preventScroll: true });
    if (first) queue.querySelector('.is-on')?.scrollIntoView({ block: 'nearest' });
    paintSaid();
  }
  // What he has typed about one thing waits while he looks at another or the queue is read anew. When an agent has
  // answered anew meanwhile, the words go over to the new answer.
  function boxOf(x) {
    const about = `${x.i.result || ''}|${x.i.at || ''}`, kept = at.boxes.get(x.key), typed = !!kept && unsaved(kept.node);
    if (typed && kept.about === about) {
      if (at.begin) setTimeout(() => kept.node.querySelector('textarea')?.focus(), 0); // the words he had begun are there
      at.begin = null;
      return kept.node;
    }
    at.boxes.forEach((box, key) => { if (key === x.key || !unsaved(box.node)) at.boxes.delete(key); });
    const node = decisionOf(x, typed ? kept.node : null);
    at.boxes.set(x.key, { about, node });
    return node;
  }
  // What was decided last; an answer to a question can be taken back from here (``at.done`` is then its line).
  function paintSaid() {
    const slot = whole.querySelector('.at-said');
    if (slot) slot.replaceChildren(...(!at.done ? [] : [typeof at.done === 'function' ? at.done() : el('div', { class: 'at-done', role: 'status' }, `✓ ${at.done}`)]));
  }
  const takePicture = (projectId, path) => {
    const held = path.startsWith('companion:');
    return `/api/connected/${enc(projectId)}/file?root=${held ? 'companion' : 'product'}&path=${enc(held ? path.slice(10) : path)}`;
  };
  // A long report begins short; whoever wants the rest opens it in place.
  function foldLong(node) {
    const more = el('button', { class: 'link at-d-more', type: 'button', hidden: true, on: { click: () => { node.classList.remove('is-short'); more.remove(); } } }, 'Показать весь отчёт');
    const wrap = el('div', { class: 'at-d-said' }, node, more);
    node.classList.add('is-short');
    new ResizeObserver(() => { if (more.isConnected) more.hidden = node.scrollHeight <= node.clientHeight + 4; }).observe(node);
    return wrap;
  }
  // The decision of one item. `decided(line)` records it and moves on to the next item.
  function decisionOf(x, draft) {
    const { r, i } = x, w = wordsOf(i), begin = at.begin;
    at.begin = null;
    const decided = line => settle(x, line);
    if (i.question) {
      const entry = { projectId: r.id, q: i.question, ...askedIn(r) };
      return window.BBQuestions.single({ entry, redo: paintSaid,
        done: said => settle(x, () => said.view(async () => {
          try { await said.take(); at.done = null; at.pick = x.key; } catch (e) { toast(e.message, true); }
          readWaits(); navSoon();
        })) });
    }
    // What is decided, then who says so, then the words of the agent; the codes of tasks and versions stay in the project.
    const answered = !!lastOf(i); // shown whole, with its pictures and the decision under them
    const words = answered ? null : i.kind.startsWith('conveyor_') ? i.note : i.summary || (i.text === w.title ? '' : i.text);
    const box = el('article', { class: 'at-decide', 'aria-label': 'Решение' },
      el('h3', { class: 'at-d-title', tabindex: '-1' }, w.title),
      el('div', { class: 'at-d-line' }, el('button', { class: 'link at-d-proj', type: 'button', title: 'Открыть проект', on: { click: () => showProject(r.id) } }, Page.icon(r), el('span', {}, r.name)),
        el('span', { class: askOf(i.kind).bad ? 'is-bad' : null }, w.note), who(i) ? el('span', {}, who(i)) : null),
      i.picture ? el('img', { class: 'at-d-pic', src: `${takePicture(r.id, i.picture)}&small=1024`, alt: '', decoding: 'async', on: { error: ev => ev.target.remove() } }) : null,
      words ? foldLong(Now.words(words, 'at-d-text')) : null,
      !answered && /^https?:\/\//i.test(i.link || '') ? el('a', { href: i.link, target: '_blank', rel: 'noopener noreferrer' }, 'Открыть результат ↗') : null);
    const acts = el('div', { class: 'cx-actions at-d-acts' }), once = oneStep(x), there = placeOf(x);
    const ask = (cls, placeholder, label, send) => button(label, cls, () => composer(box, { placeholder, button: label, onSend: send }));
    const press = cls => button(once.label, cls, async ev => {
      const b = ev.currentTarget;
      b.disabled = true;
      try { await once.run(); decided(once.line); } catch (e) { b.disabled = false; toast(e.message, true); }
    });
    const failed = 'Проверки этого результата не прошли. Принимайте, только если посмотрели сами.';
    const event = (kind, text) => post(r, 'events', { kind, target: i.target, text, ref: i.result });
    let back = null;
    if (answered) {
      const typed = draft ? window.BBAnswer.wordsOf(draft) : '', turned = at.turned && at.turned.key === x.key ? at.turned.why : '';
      if (turned) at.turned = null;
      if (i.kind === 'failed') box.appendChild(el('p', { class: 'cx-warn' }, failed));
      box.appendChild(window.BBAnswer.render({ projectId: r.id, openFile: f => viewFile(r.id, f.root || 'product', f.path), decide: async body => {
        const made = await post(r, 'tasks/decide', { task: i.target, ...body });
        if (made.note) toast(made.note, true);
        decided(`${body.decision === 'accept' ? 'Принято' : 'Возвращено на доработку'}: ${w.title}`);
      }, stale: async why => { at.turned = { key: x.key, why }; await readWaits(); if (at.pick !== x.key) { at.turned = null; at.done = null; toast(why, true); } } },
      { words: typed, why: turned || (typed ? 'Пока вы писали, ответ изменился.' : ''), task: { said: null }, work: { attempts: i.attempts, result: { id: i.result }, decision: null, evidence: [], verdict_text: i.verdict }, may: true, file: i.listed === undefined ? null : i.listed }));
    } else if (i.kind === 'said_tasks') {
      box.appendChild(el('ul', { class: 'at-d-list' }, ...i.tasks.map(t => el('li', {}, t))));
      acts.append(button(there[0], 'primary', there[1]));
    } else if (i.kind === 'acceptance' || i.kind === 'failed') {
      back = ask(i.kind === 'failed' ? 'primary' : 'secondary', 'Что не так и что доделать', 'Вернуть на доработку',
        async t => { await event('return', t); decided(`Возвращено на доработку: ${w.title}`); });
      if (i.kind === 'failed') {
        box.appendChild(el('p', { class: 'cx-warn' }, failed));
        acts.append(back, ask('secondary', 'Что вы проверили сами', 'Принять всё равно', async t => { await event('accept', t); decided(`Принято: ${w.title}`); }));
      } else acts.append(press('primary'), back);
    } else if (i.kind === 'conveyor_review' || i.kind === 'conveyor_product') {
      // A thing of the conveyor (V-91): the same decision as inside the thing, on the take named here.
      back = button('Переделать', 'secondary', () => composer(box, { placeholder: 'Что исправить', button: 'Отправить на переделку',
        onSend: async t => { await step(x, 'redo', t); decided(`Отправлено на переделку: ${w.title}`); } }));
      acts.append(press('primary'), back, button(there[0], 'secondary', there[1]));
    } else if (i.kind === 'card_review') {
      back = ask('secondary', 'Что поправить', 'Вернуть на доработку', async t => { await stampCard(x, i.no, t); decided(`Возвращено на доработку: ${w.title}`); });
      acts.append(press('primary'), back, button(there[0], 'secondary', there[1]));
    } else if (i.kind === 'run_done') acts.append(button(there[0], 'primary', there[1]), press('secondary')); // read it, or mark it read unopened (V-111)
    else if (once) acts.append(press(i.kind === 'duty_report' ? 'primary' : 'secondary'));
    else if (there) acts.append(button(there[0], i.kind === 'conveyor_stale' ? 'primary' : 'secondary', there[1]));
    if (acts.childElementCount) box.appendChild(acts);
    // He pressed «На доработку» on the row: the field for the words is open already.
    if (begin === 'back') setTimeout(() => { if (back) back.click(); else box.querySelector('.ta-decide textarea')?.focus(); }, 0);
    return box;
  }

  // ---- what the computer does ------------------------------------------------------------------------------------
  const since = at => { const d = new Date(at); return Number.isNaN(d.getTime()) ? '' : Now.lasts(at); };
  const pace = new Map(); // job -> { at, done }: when it was first seen and how far it was then
  /** «ещё около 4 мин» by how fast it has gone since this page has been looking; '' while that says nothing. */
  function remains(key, done, now = Date.now()) {
    const first = pace.get(key);
    if (!first || done < first.done) { pace.set(key, { at: now, done }); return ''; }
    const went = done - first.done, took = now - first.at;
    if (went < .03 || took < 15000 || done >= 1) return '';
    const min = Math.round((1 - done) * took / went / 60000);
    return min < 1 ? 'меньше минуты' : min < 60 ? `ещё около ${min} мин` : `ещё около ${Math.round(min / 60)} ч`;
  }
  const toJobs = id => () => { if (!id) { setTimeout(() => window.BBMachine.open('jobs'), 0); return; } pageState(id).tab = 'workbench'; showProject(id); };
  const toRun = run => () => { if (window.BBRuns) window.BBRuns.select(run.project_id, run.id); pageState(run.project_id).tab = 'agents'; showProject(run.project_id); };

  function goingRow(key, title, name, run, gpu) {
    const bar = el('span', { class: 'hm-bar' }, el('i', {})), done = el('b', {}), tail = el('span', { class: 'hm-j-tail' }), doing = el('p', { class: 'hm-j-doing' });
    const node = el('li', { class: 'hm-j', 'data-job': key },
      el('div', { class: 'hm-j-head' }, run ? button(title, 'hm-j-title', run) : el('span', { class: 'hm-j-title' }, title), name ? el('span', { class: 'hm-tag' }, name) : null, gpu ? el('span', { class: 'hm-tag is-gpu' }, 'видеокарта') : null),
      doing, el('div', { class: 'hm-j-line' }, done, bar, tail));
    node.show = ({ fraction, says, from }) => {
      const known = typeof fraction === 'number' && fraction >= 0 && fraction <= 1, left = known ? remains(key, fraction) : '';
      doing.textContent = says || ''; doing.hidden = !says;
      done.textContent = known ? `${Math.round(fraction * 100)}%` : ''; done.hidden = !known;
      bar.classList.toggle('is-blind', !known);
      bar.firstChild.style.width = known ? `${Math.max(1, fraction * 100)}%` : '';
      tail.textContent = left || (since(from) ? `идёт ${since(from)}`.replace('идёт только что', 'только начато') : '');
    };
    return node;
  }

  const pcLists = { going: el('ul', { class: 'hm-jobs' }), failed: el('div', { class: 'hm-failed' }), queued: el('ul', { class: 'hm-jobs' }) };
  const pcHead = { going: el('h4', {}), queued: el('h4', {}) };
  const pcCalm = el('p', { class: 'hm-calm' }, 'Сейчас компьютер ничего не считает.');
  const pcLost = el('p', { class: 'cx-warn', role: 'status', hidden: true });
  let pcShown = null, failedShape = '';
  /** ``s`` — the status of the machine bar; null when this device may not read it, { lost } when it could not be read. */
  function paintPc(s) {
    pc.node.hidden = !s;
    if (!s) return;
    pcLost.hidden = !s.lost;
    pc.body.classList.toggle('is-old', !!(s.lost && pcShown));
    if (s.lost) {
      if (!pcShown) { pc.body.replaceChildren(pcLost); pcLost.textContent = 'Не удалось узнать, чем занят компьютер. Студия спросит снова сама.'; }
      else pcLost.textContent = `Студия не отвечает. Здесь то, что было ${Now.moment(pcShown)}.`;
      return;
    }
    if (!pcShown) pc.body.replaceChildren(pcLost, pcCalm, pcHead.going, pcLists.going, pcLists.failed, pcHead.queued, pcLists.queued);
    pcShown = new Date().toISOString();
    const running = s.running || [], runs = (s.runs && s.runs.items) || [], queued = s.queued || [], failed = s.failed || [];
    const n = { going: (s.jobs ? s.jobs.running : running.length) + (s.runs ? s.runs.running : 0), queued: s.jobs ? s.jobs.queued : queued.length };
    pcCalm.hidden = !!(n.going + n.queued + failed.length);
    pcHead.going.hidden = !n.going; pcHead.going.textContent = `Идут сейчас: ${n.going}`;
    pcHead.queued.hidden = !n.queued; pcHead.queued.textContent = `В очереди: ${n.queued}`;
    fill(pcLists.going, [
      ...running.map(j => ({ key: j.job, shape: JSON.stringify([j.operation, j.project, j.gpu]), make: () => goingRow(j.job, j.operation, j.project, toJobs(j.project_id), j.gpu),
        paint: node => node.show({ fraction: j.fraction, says: j.doing, from: j.since }) })),
      ...runs.map(a => ({ key: a.id, shape: JSON.stringify([a.title, a.project]), make: () => goingRow(a.id, a.title || 'Поручение агенту', a.project, a.project_id ? toRun(a) : null),
        paint: node => node.show({ says: [a.runner_title || a.agent, a.doing].filter(Boolean).join(': '), from: a.started_at }) })),
    ]);
    [...pace.keys()].forEach(key => { if (!running.some(j => j.job === key)) pace.delete(key); });
    fill(pcLists.queued, queued.map(j => ({ key: j.job, shape: JSON.stringify([j.operation, j.project, j.waits, j.can_hurry]), make: () => el('li', { class: 'hm-j is-queued', 'data-job': j.job },
      el('div', { class: 'hm-j-head' }, button(j.operation, 'hm-j-title', toJobs(j.project_id)), j.project ? el('span', { class: 'hm-tag' }, j.project) : null),
      el('p', { class: 'hm-j-doing' }, upper(j.waits || 'ждёт своей очереди')),
      j.can_hurry ? el('div', { class: 'hm-w-acts' }, window.BBHeavy.hurry(j.project_id, j.job, 'room', e => { if (e) toast(e.message, true); window.BBMachine.refresh(); })) : null) })));
    const shape = JSON.stringify(failed);
    if (shape !== failedShape) { failedShape = shape; pcLists.failed.replaceChildren(...window.BBMachine.failed(failed, () => window.BBMachine.refresh())); }
    pcLists.failed.hidden = !failed.length;
  }

  // ---- the projects ----------------------------------------------------------------------------------------------
  const FRONT_MS = 5 * 60000, AT_ONCE = 2;
  const fronts = new Map(); // project -> { at, event, data }: its picture, what it is and what is new in it
  const line = []; let busy = 0;
  function readFronts() {
    while (busy < AT_ONCE && line.length) {
      const r = line.shift();
      busy += 1;
      api(`${project(r)}/front`).then(data => ({ at: Date.now(), data }),
        () => ({ at: Date.now() - FRONT_MS + 60000, data: (fronts.get(r.id) || {}).data || { kinds: [], cover: null, news: null } })) // what was known stays; asked again in a minute
        .then(got => { fronts.set(r.id, { event: r.last_event_at, ...got }); paintProjects(); })
        .finally(() => { busy -= 1; readFronts(); });
    }
  }
  function wantFront(r) {
    const had = fronts.get(r.id);
    if (line.some(x => x.id === r.id) || (had && had.event === r.last_event_at && Date.now() - had.at < FRONT_MS)) return;
    fronts.set(r.id, { at: Date.now(), event: r.last_event_at, data: had ? had.data : null });
    line.push(r);
    readFronts();
  }

  const ago = at => { const said = Now.lasts(new Date(at).toISOString()); return said === 'только что' ? said : `${said.replace(/( ч) \d+ мин$/, '$1')} назад`; };
  function goOn(r, place) {
    const tools = window.BBTools, shop = place.kind === 'shop' && tools.shops().find(w => w.id === place.id && (!w.project || w.project === r.id));
    if (place.kind === 'tool') tools.open(place.id, r.id, { page: place.page });
    else if (place.kind === 'builtin') tools.openById(place.id, r.id);   // saved when BuildBible drew some tools without a page of their own
    else if (shop) tools.openShop(shop, { project: r.id, tab: place.tab });
    else { if (place.kind === 'tab') pageState(r.id).tab = place.tab; showProject(r.id); }
  }

  function card(r, front, been) {
    const cover = el('span', { class: 'hm-cover', 'aria-hidden': 'true' }, Page.icon(r, true)), news = front && front.news, place = been && been.place;
    const sign = cover.firstChild.style.background;
    if (sign) cover.style.setProperty('--sign', sign);
    if (front && front.cover) {
      const img = el('img', { alt: '', decoding: 'async', on: { load: () => cover.classList.add('has-pic'), error: () => img.remove() } });
      img.src = `${project(r)}/file?${new URLSearchParams({ root: front.cover.root, path: front.cover.path, small: '640' })}`;
      cover.append(img);
    }
    const past = el('small', {}), node = el('article', { class: 'hm-p', 'data-project': r.id },
      cover,
      el('div', { class: 'hm-p-head' }, button(r.name || r.id, 'hm-p-name', () => showProject(r.id)),
        r.attention ? button(String(r.attention), 'hm-n', () => { at.only = r; at.shown = FIRST; paintWaits(); page.querySelector('.hm-waits').scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }); },
          { title: 'Показать, что здесь ждёт вас', 'aria-label': `${r.name}: ждут вас ${r.attention}` }) : null),
      front && front.kinds.length ? el('div', { class: 'hm-p-tags' }, front.kinds.map(k => el('span', { class: 'hm-tag' }, k))) : null,
      place ? button([el('span', {}, `Продолжить: ${place.title}`), past], 'hm-p-on', () => goOn(r, place)) : null,
      news ? el('p', { class: 'hm-p-news', title: news.title }, news.word ? `${upper(news.word)}: ${news.title}` : news.title) : null);
    node.show = () => { if (place) past.textContent = ago(place.at); }; // the time goes on, the picture is not loaded again for it
    return node;
  }

  function paintProjects() {
    const rows = projects.rows;
    if (!rows) return;
    const been = window.BBPlace.been(), when = r => (been[r.id] ? been[r.id].at : 0);
    const sorted = [...rows].sort((a, b) => when(b) - when(a) || String(b.last_event_at || '').localeCompare(String(a.last_event_at || '')) || a.name.localeCompare(b.name));
    projects.n.textContent = rows.length ? String(rows.length) : '';
    const first = Math.max(4, projects.cols * 2), seen = projects.all ? sorted : sorted.slice(0, first);
    fill(projects.grid, seen.map(r => { const front = (fronts.get(r.id) || {}).data, mine = been[r.id];
      return { key: r.id, shape: JSON.stringify([r.name, r.appearance, r.attention, front, mine && mine.place]), make: () => card(r, front, mine), paint: node => node.show() }; }));
    projects.more.replaceChildren(...(sorted.length > first ? [button(projects.all ? 'Свернуть' : `Показать все: ${sorted.length}`, 'secondary small', () => { projects.all = !projects.all; paintProjects(); })] : []));
    if (page.offsetParent) seen.forEach(wantFront);
  }
  new ResizeObserver(() => {
    if (!page.offsetParent) return;
    const cols = getComputedStyle(projects.grid).gridTemplateColumns.split(' ').length;
    if (cols !== projects.cols) { projects.cols = cols; paintProjects(); }
  }).observe(projects.grid);

  // ---- what reaches the page from outside ------------------------------------------------------------------------
  const visible = () => !!(page.offsetParent || whole.offsetParent);
  let total = null;
  document.addEventListener('bb:projects', ev => {
    projects.rows = ev.detail;
    if (page.offsetParent) paintProjects();
    // The list of projects says how many wait: when that is not what the page shows, it is read anew.
    const sum = ev.detail.reduce((n, r) => n + (r.attention || 0), 0);
    if (at.mode === 'page' && visible() && (at.lost || (total !== null && sum !== total && at.read && sum !== at.all.filter(x => !x.done).length))) readWaits();
    total = sum;
  });
  document.addEventListener('bb:machine', ev => paintPc(ev.detail));
  // The page stays open for hours: what agents have handed in meanwhile comes to it by itself.
  setInterval(() => { if (page.offsetParent && !document.hidden) refreshNav(); }, 60000);
  document.addEventListener('visibilitychange', () => { if (page.offsetParent && !document.hidden && Date.now() - (at.read || 0) > 60000) refreshNav(); });
  document.addEventListener('bb:soft-refresh', () => { if (visible() && at.mode === 'page') { fronts.forEach(had => { had.at = 0; }); if (page.offsetParent) paintProjects(); readWaits(); } });
  // A click on a notification: an open Studio shows the thing itself (sw.js); a new window comes with ?wait=.
  try {
    const q = new URLSearchParams(location.search), wait = q.get('wait');
    if (wait) {
      at.named = wait;
      q.delete('wait');
      if (q.get('view') === 'attention') q.delete('view');
      history.replaceState(null, '', location.pathname + (q.size ? `?${q}` : ''));
    }
  } catch (e) { /* no address to read */ }
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.addEventListener('message', ev => {
      if (!ev.data || ev.data.bb !== 'open-attention') return;
      if (typeof ev.data.wait === 'string') at.named = ev.data.wait;
      document.querySelector('.nav-item[data-view="attention"]').click();
    });
  }

  window.BBHome = { open };
})();
