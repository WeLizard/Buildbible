// Orders from outside while the home PC is off (V-112).
// Every order (a task, a note, an agent run) gets its own number, so a request sent again — by the remote
// Studio's queue or after a broken connection — runs on the PC once. When the remote Studio says the PC is off,
// the page offers to leave a task that waits for the PC and shows what happened to the orders left so.
(function () {
  const ORDER = /^\/api\/connected\/[^/]+\/(?:events|runs|tasks\/decide)$/;
  const PROJECTS = 'bb.orders.projects';
  const QUEUED_LATE = 'ПК не ответил вовремя: поручение ждёт в очереди и уйдёт на ПК один раз.';
  const plainFetch = window.fetch.bind(window);

  const newKey = () => (window.crypto && crypto.randomUUID ? crypto.randomUUID()
    : 'o-' + Array.from({ length: 4 }, () => Math.random().toString(16).slice(2, 10)).join(''));

  function requestOf(input, init) {
    const url = new URL(typeof input === 'string' || input instanceof URL ? String(input) : input.url, location.href);
    const method = ((init && init.method) || (input instanceof Request ? input.method : 'GET')).toUpperCase();
    return { url, method };
  }

  // An order the server queued keeps its number for a while: pressing the same button again with the same text
  // is the same order, not a second one.
  const queuedKeys = new Map();
  const QUEUED_KEEP_MS = 10 * 60 * 1000;
  const sameOrder = (url, init) => `${url.pathname}\n${init && typeof init.body === 'string' ? init.body : ''}`;

  window.fetch = async function (input, init) {
    const { url, method } = requestOf(input, init);
    const order = method === 'POST' && url.origin === location.origin && ORDER.test(url.pathname)
      && !url.searchParams.has('idem');
    let same = null;
    if (order) {
      same = sameOrder(url, init);
      const kept = queuedKeys.get(same);
      url.searchParams.set('idem', kept && Date.now() - kept.at < QUEUED_KEEP_MS ? kept.key : newKey());
      input = input instanceof Request ? new Request(url.href, input) : url.href;
    }
    const response = await plainFetch(input, init);
    if (order && response.status === 202) {
      const data = await response.clone().json().catch(() => null);
      if (data && data.queued) {
        // The PC answered too late and the server took the order: the caller learns its result is not known yet.
        queuedKeys.set(same, { key: url.searchParams.get('idem'), at: Date.now() });
        window.dispatchEvent(new CustomEvent('bb-orders-changed'));
        return new Response(JSON.stringify({ detail: QUEUED_LATE }), { status: 503, headers: { 'Content-Type': 'application/json' } });
      }
    }
    if (method === 'GET' && url.origin === location.origin && url.pathname === '/api/connected' && response.ok) {
      response.clone().json().then(rows => {
        if (!Array.isArray(rows)) return;
        try { localStorage.setItem(PROJECTS, JSON.stringify(rows.map(r => ({ id: r.id, name: r.name || r.id })))); } catch (e) { /* private mode */ }
      }).catch(() => {});
    }
    return response;
  };

  const el = globalThis.BBControls.shell;

  const known = () => { try { return JSON.parse(localStorage.getItem(PROJECTS) || '[]'); } catch (e) { return []; } };
  const at = s => { const d = new Date(s); return isNaN(d) ? '' : d.toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); };

  async function orders() {
    const response = await plainFetch('/pc-queue', { cache: 'no-store' });
    if (!response.ok) return null; // the local Studio has no queue: orders run at once
    return (await response.json()).orders || [];
  }

  function describe(o) {
    const names = Object.fromEntries(known().map(p => [p.id, p.name]));
    const what = o.path.endsWith('/runs') ? 'Запуск агента' : o.path.endsWith('/tasks/decide') ? (o.body && o.body.decision === 'accept' ? 'Принять задачу' : 'Вернуть задачу') : (o.body && o.body.kind === 'create' ? 'Задача' : 'Запись');
    const text = (o.body && (o.body.text || o.body.prompt || o.body.note || (o.path.endsWith('/tasks/decide') && o.body.task))) || '';
    const state = o.state === 'waiting' ? `ждёт ПК${o.tries ? ` · попыток: ${o.tries}` : ''}`
      : o.state === 'sending' ? 'передаётся на ПК'
      : o.state === 'delivered' ? `передано на ПК ${at(o.settled_at)}`
        : `ПК отказал: ${o.detail || 'без пояснения'}`;
    return el('li', { class: `pq-item pq-${o.state}` },
      el('div', { class: 'pq-what' }, `${what} · ${names[o.project] || o.project}`),
      text ? el('div', { class: 'pq-text' }, text.length > 200 ? text.slice(0, 200) + '…' : text) : null,
      el('div', { class: 'pq-state' }, `${at(o.at)} · ${state}`),
      o.state === 'waiting' ? el('button', { type: 'button', class: 'secondary small', 'data-key': o.key }, 'Отозвать') : null);
  }

  let timer = null;
  let host = null;
  let lastWaiting = 0;

  async function paint() {
    if (!host) return;
    let list;
    try { list = await orders(); } catch (e) { list = null; }
    const box = host.querySelector('.pq-list');
    if (list === null) { if (box) box.replaceChildren(); return; }
    const recent = list.filter(o => o.state === 'waiting' || Date.now() - new Date(o.settled_at || o.at) < 24 * 3600 * 1000);
    if (box) box.replaceChildren(...recent.map(describe));
    host.querySelector('.pq-head').hidden = !recent.length;
    const waiting = list.filter(o => o.state === 'waiting' || o.state === 'sending').length;
    // A refused order or one still waiting is not hidden behind a closed summary.
    if (host.tagName === 'DETAILS' && list.some(o => o.state !== 'delivered')) host.open = true;
    // Orders left the queue: the PC is back, the page reads the projects again.
    if (lastWaiting && waiting < lastWaiting) window.dispatchEvent(new CustomEvent('bb-pc-back'));
    lastWaiting = waiting;
    clearTimeout(timer);
    if (waiting) timer = setTimeout(paint, 15000);
  }

  async function leave(form) {
    const project = form.elements.project.value;
    const text = form.elements.text.value.trim();
    if (!text) { window.BBControls.askFor(form.elements.text); return; }
    if (!project) { window.BBControls.askFor(form.elements.project, 'Сначала выберите проект'); return; }
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    const key = form.dataset.key || (form.dataset.key = newKey()); // a second press is the same order
    try {
      const response = await plainFetch(`/api/connected/${encodeURIComponent(project)}/events?idem=${encodeURIComponent(key)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'create', text }) });
      const data = await response.json().catch(() => ({}));
      const note = form.querySelector('.pq-note');
      if (response.ok) {
        note.textContent = data.queued ? data.detail : 'ПК на связи: задача поставлена сразу.';
        form.elements.text.value = '';
        delete form.dataset.key;
        if (!data.queued) window.dispatchEvent(new CustomEvent('bb-pc-back'));
      } else {
        note.textContent = typeof data.detail === 'string' ? data.detail : `Сервер ответил ${response.status}`;
      }
    } catch (e) {
      form.querySelector('.pq-note').textContent = 'Нет связи с сервером. Нажмите ещё раз — это будет то же поручение.';
    } finally {
      button.disabled = false;
      paint();
    }
  }

  // The remote Studio says the PC is off: a task can still be left for it. ``node`` is the page's status line.
  function offline(node) {
    const projects = known();
    if (host && host.classList.contains('pq-offline')) { node.append(host); return; } // a retry keeps the draft
    if (host) host.remove();
    {
      host = el('div', { class: 'pq pq-offline' });
      host.addEventListener('submit', ev => { ev.preventDefault(); leave(ev.target); });
      host.addEventListener('click', async ev => {
        const key = ev.target.closest('button[data-key]');
        if (!key) return;
        key.disabled = true;
        await plainFetch(`/pc-queue/${encodeURIComponent(key.dataset.key)}`, { method: 'DELETE' }).catch(() => null);
        paint();
      });
    }
    host.replaceChildren(
      projects.length ? el('form', { class: 'pq-form' },
        el('div', { class: 'pq-title' }, 'Оставить задачу — она дождётся ПК'),
        el('label', {}, 'Проект ', el('select', { name: 'project' }, ...projects.map(p => el('option', { value: p.id }, p.name)))),
        el('textarea', { name: 'text', rows: 3, maxlength: '20000', required: true, placeholder: 'Что сделать', 'aria-label': 'Что сделать' }),
        el('div', { class: 'pq-row' }, el('button', { type: 'submit', class: 'primary' }, 'Поставить задачу'), el('span', { class: 'pq-note', role: 'status' })))
        : el('div', { class: 'pq-note' }, 'Список проектов появится здесь, когда страница хоть раз откроется при включённом ПК.'),
      el('div', { class: 'pq-head', hidden: true }, 'Поручения, оставленные без ПК'),
      el('ul', { class: 'pq-list' }));
    node.append(host);
    paint();
  }

  // The PC is on again: orders delivered lately stay visible for a day, so their result can be checked.
  function online(node) {
    if (host) host.remove();
    host = null;
    orders().then(list => {
      if (!list || !list.some(o => Date.now() - new Date(o.settled_at || o.at) < 24 * 3600 * 1000)) return;
      host = el('details', { class: 'pq pq-online' }, el('summary', { class: 'pq-head' }, 'Поручения, оставленные без ПК'),
        el('ul', { class: 'pq-list' }));
      host.addEventListener('click', async ev => {
        const key = ev.target.closest('button[data-key]');
        if (!key) return;
        key.disabled = true;
        await plainFetch(`/pc-queue/${encodeURIComponent(key.dataset.key)}`, { method: 'DELETE' }).catch(() => null);
        paint();
      });
      node.after(host);
      paint();
    }).catch(() => {});
  }

  window.addEventListener('bb-orders-changed', () => {
    // The PC went silent after the page loaded: show the queue the order went to.
    if (!host) { const status = document.getElementById('workspace-status'); if (status) online(status); } else paint();
  });
  window.BBOrders = { offline, online, newKey };
})();
