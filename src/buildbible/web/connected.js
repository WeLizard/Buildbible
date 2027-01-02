// Connected projects: one task history for people and optional agents.
// No HTML from project data; manual actions do not need an AI provider.
(function () {
  'use strict';

  let kindLabels = {};
  const kindLabel = kind => {
    const label = kindLabels[kind] || kind;
    return label.charAt(0).toUpperCase() + label.slice(1);
  };
  const fmtAt = window.BBWords.when;
  let workByTask = {};
  let journalHealthy = true; // a damaged journal is shown, but nobody takes, hands in or decides by it
  const ACK = { applied: 'применил', acknowledged: 'учёл', deferred: 'отложил' }; // what an agent did with a change
  let current = null;
  let projectLoad = 0, listLoad = 0;

  const { shell: el, repaint, askFor } = globalThis.BBControls;

  async function api(path, options = {}) {
    const res = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      const error = new Error(typeof body.detail === 'string' ? body.detail : (res.statusText || 'Ошибка'));
      error.status = res.status;
      throw error;
    }
    return body;
  }

  const toast = globalThis.BBControls.toastFor(3500);

  // ``also``: a tick beside the text ({ label, on }); its state goes to onSend.
  function composer(host, { placeholder, button, onSend, hint, also }) {
    const begun = host.querySelector(':scope > .cx-composer > textarea');
    if (begun && begun.placeholder === placeholder && begun.value.trim()) { begun.focus(); return; } // the same form asked for twice keeps what is written in it
    host.querySelectorAll(':scope > .cx-composer').forEach(c => c.remove());
    const area = el('textarea', { rows: 3, placeholder, 'aria-label': placeholder, maxlength: '20000' });
    const send = el('button', { class: 'primary' }, button);
    const cancel = el('button', { class: 'secondary' }, 'Отмена');
    const tick = also ? el.check({ checked: !!also.on }) : null;
    const box = el('div', { class: 'cx-composer' }, hint ? el('p', { class: 'cx-muted' }, hint) : null,
      area, also ? el('label', { class: 'cx-also' }, tick, also.label) : null, el('div', { class: 'cx-row' }, send, cancel));
    cancel.addEventListener('click', () => box.remove());
    send.addEventListener('click', async () => {
      const text = area.value.trim();
      if (!text) { askFor(area); return; }
      send.disabled = true;
      box.dataset.sent = 'true'; // the page is drawn anew before this form goes: it is not a draft to keep
      try { await onSend(text, !!(tick && tick.checked)); box.remove(); } catch (e) { delete box.dataset.sent; toast(e.message, true); send.disabled = false; }
    });
    host.appendChild(box);
    area.focus();
  }

  async function sendEvent(kind, target, text, ref, then) {
    const projectId = current;
    const made = await api(`/api/connected/${encodeURIComponent(projectId)}/events`, {
      method: 'POST', body: JSON.stringify({ kind, target, text, ref }),
    });
    // A new task is seen in the list, open: only what does not show there is said.
    if (kind === 'create') Object.assign(listState('tasks', projectId), { sel: made.target, q: '', chip: 'open' });
    if (made.duty_event) toast(`Сохранено в проекте. ${made.duty_note}`);
    else if (kind !== 'create') toast('Сохранено в проекте. Подключённые агенты получат изменение при следующем обращении.');
    if (then) await then().catch(e => toast(e.message, true));
    if (current === projectId) await openProject(projectId);
  }

  // The owner names the project's task list: a file observation found or any file of a source.
  // Nothing is written into the project; the choice holds over every later look at it.
  async function queueChooser(host) {
    const projectId = current;
    host.querySelectorAll(':scope > .cx-composer').forEach(c => c.remove());
    const box = el('div', { class: 'cx-composer pj-queue-choice' }, el('p', { class: 'cx-muted' }, 'Загружаю найденные файлы…'));
    host.appendChild(box);
    let info;
    try { info = await api(`/api/connected/${encodeURIComponent(projectId)}/mapping/queue`); }
    catch (e) { box.replaceChildren(el('p', { class: 'cx-warn' }, e.message)); return; }
    const label = Object.fromEntries(info.sources.map(s => [s.id, s.label]));
    const where = (sid, path) => (sid && sid !== 'product' ? `${label[sid] || sid}/` : '') + path;
    const choose = async (sourceId, path, button) => {
      button.disabled = true;
      try {
        const made = await api(`/api/connected/${encodeURIComponent(projectId)}/mapping/queue`, {
          method: 'POST', body: JSON.stringify({ source_id: sourceId, path }) });
        if (!made.items && !made.done) toast(`Файл ${path} выбран, но задач в нём BuildBible не распознала.`, true);
        if (current === projectId) await openProject(projectId);
      } catch (e) { toast(e.message, true); button.disabled = false; }
    };
    const isCurrent = c => c.source_id === info.current.source_id && c.path === info.current.path;
    const ROLE = { canonical: 'сейчас главный', plan: 'план', history: 'история', unknown: 'роль не ясна' };
    const fileRow = c => {
      const pick = el('button', { class: 'secondary small', type: 'button', disabled: isCurrent(c) ? '' : null,
        on: { click: () => choose(c.source_id, c.path, pick) } }, isCurrent(c) ? 'главный' : 'Сделать главным');
      return el('div', { class: 'cx-item pj-queue-file' }, el('div', {}, el('code', {}, where(c.source_id, c.path))),
        el('div', { class: 'cx-muted' }, [ROLE[c.role] || c.role, c.items != null ? `пунктов: ${c.items}` : null].filter(Boolean).join(' · ')),
        el('div', { class: 'cx-actions' }, pick));
    };
    // Archived lists are history: they stay reachable but folded, so the live ones are seen first.
    const live = info.candidates.filter(c => c.role !== 'history').map(fileRow);
    const old = info.candidates.filter(c => c.role === 'history');
    const found = [...live, ...(old.length ? [el('details', { class: 'pj-queue-history' },
      el('summary', {}, `Архив и история (${old.length})`), ...old.map(fileRow))] : [])];
    const source = el('select', { 'aria-label': 'Папка, где лежит файл' },
      ...info.sources.map(s => el.option({ value: s.id }, s.private ? `${s.label} (приватная)` : s.label)));
    const path = el('input', { type: 'text', maxlength: '1024', 'aria-label': 'Путь к файлу задач внутри папки',
      placeholder: 'путь к файлу, например docs/TASKS.md' });
    const other = el('button', { class: 'primary', type: 'button', on: { click: () => {
      if (!path.value.trim()) { askFor(path, 'Впишите путь к файлу'); return; }
      choose(source.value, path.value.trim(), other);
    } } }, 'Сделать главным');
    const cancel = el('button', { class: 'secondary', type: 'button', on: { click: () => box.remove() } }, 'Закрыть');
    box.replaceChildren(
      el('p', { class: 'cx-muted' }, 'Какой файл — главный список задач проекта? BuildBible будет брать задачи из него. В сам проект ничего не пишется.'),
      ...(found.length ? found : [el('p', { class: 'cx-muted' }, 'Файлов, похожих на список задач, не найдено.')]),
      el('p', { class: 'cx-muted' }, 'Другой файл:'),
      el('div', { class: 'cx-row pj-queue-other' }, info.sources.length > 1 ? source : null, path),
      el('div', { class: 'cx-row' }, other, cancel));
  }

  function manualComposer(host, taskId, action) {
    const projectId = current; // changing selection must not redirect a pending write
    const claimId = workByTask[taskId]?.claim?.claim_id || null;
    host.querySelectorAll(':scope > .cx-composer').forEach(c => c.remove());
    const isEvidence = action === 'evidence';
    const area = el('textarea', { rows: 3, maxlength: '20000', 'aria-label': 'Описание ручной работы',
      placeholder: isEvidence ? 'Что проверили лично, каким способом и что увидели?' : 'Что сделано, где результат, что ещё не проверено?' });
    const link = el('input', { type: 'url', maxlength: '2048', 'aria-label': 'Ссылка на результат или доказательство',
      placeholder: 'HTTP(S)-ссылка, необязательно' });
    const send = el('button', { class: 'primary' }, isEvidence ? 'Сохранить ручную проверку' : 'Сдать мой результат');
    const cancel = el('button', { class: 'secondary', on: { click: () => box.remove() } }, 'Отмена');
    const box = el('div', { class: 'cx-composer cx-manual-composer' },
      el('p', { class: 'cx-muted' }, isEvidence
        ? 'Это ваше свидетельство, не автоматический тест. Ссылка сохраняется без загрузки её содержимого.'
        : 'Результат и его приёмка — разные действия. Автоматические проверки не будут придуманы.'),
      area, link, el('div', { class: 'cx-row' }, send, cancel));
    send.addEventListener('click', async () => {
      const text = area.value.trim();
      if (!text) { askFor(area); return; }
      if (link.value && !link.checkValidity()) { link.reportValidity(); return; }
      send.disabled = true;
      try {
        await api(`/api/connected/${encodeURIComponent(projectId)}/manual-work`, {
          method: 'POST', body: JSON.stringify({ action, task: taskId, text, link: link.value.trim() || null, claim_id: claimId }),
        });
        box.remove();
        toast(isEvidence ? 'Ручное свидетельство сохранено, без отметки о пройденном тесте.' : 'Ваш результат сохранён. Приёмка — отдельным решением.');
        if (current === projectId) await openProject(projectId);
      } catch (e) { toast(e.message, true); send.disabled = false; }
    });
    host.appendChild(box);
    area.focus();
  }

  // ---- D.4: projects in the side menu, each with its own picture --------------------------------
  let rowsById = {};
  const PALETTE = ['#4f86b8', '#3e9e7a', '#c98a2e', '#b8574a', '#7d6bb0', '#3c8e99', '#a65c86', '#5f7488'];
  const colorFor = id => PALETTE[[...id].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7) % PALETTE.length];

  function projectIcon(row, big) {
    const look = row.appearance || {};
    const cls = 'pj-icon' + (big ? ' big' : '');
    if (look.icon) {
      return el('span', { class: cls }, el('img', { alt: '', src: `/api/connected/${encodeURIComponent(row.id)}/icon?v=${encodeURIComponent(look.icon.sha)}` }));
    }
    if (look.emoji) return el('span', { class: cls + ' emoji', 'aria-hidden': 'true' }, look.emoji);
    const letter = ([...(row.name || row.id).trim()][0] || '?').toUpperCase();
    const icon = el('span', { class: cls, 'aria-hidden': 'true' }, letter);
    icon.style.background = look.color || colorFor(row.id);
    return icon;
  }

  function renderNav(rows) {
    const nav = document.getElementById('nav-projects');
    if (!nav) return;
    nav.replaceChildren();
    if (!rows.length) { nav.appendChild(el('div', { class: 'nav-empty' }, 'Пока нет — нажмите «Добавить проекты»')); return; }
    const button = r => el('button', { class: 'nav-project' + (r.id === current ? ' active' : ''), 'data-project': r.id,
      'data-name': (r.name || '').toLowerCase(),
      title: [r.product, r.last_event_at ? 'обновлено ' + fmtAt(r.last_event_at) : ''].filter(Boolean).join('\n'),
      on: { click: () => showProject(r.id) } }, projectIcon(r), el('span', { class: 'nav-project-name' }, r.name),
      r.attention ? el('span', { class: 'nav-badge', title: 'ждут вас' }, String(r.attention)) : null);
    // Loose projects first, then the groups, as in the folder overview.
    const groups = new Map();
    rows.filter(r => !r.group).forEach(r => nav.appendChild(button(r)));
    rows.filter(r => r.group).sort((a, b) => a.group.localeCompare(b.group)).forEach(r => {
      if (!groups.has(r.group)) {
        const box = el('details', { class: 'nav-group', open: true }, el('summary', {}, r.group));
        groups.set(r.group, box);
        nav.appendChild(box);
      }
      groups.get(r.group).appendChild(button(r));
    });
  }

  function renderTotals(rows) {
    const total = rows.reduce((n, r) => n + (r.attention || 0), 0);
    const badge = document.getElementById('nav-attention');
    if (badge) { badge.textContent = String(total); badge.hidden = !total; }
    const search = document.getElementById('nav-search');
    if (search) search.hidden = rows.length < 6 && !search.value;
  }

  // The list as it was last time: the Studio stands on it until the list is read, which takes seconds on a busy computer.
  // The folders of the projects are not kept in the browser.
  const LAST_ROWS = 'bb-projects-last';
  function lastRows() {
    try { const rows = JSON.parse(localStorage.getItem(LAST_ROWS)); return Array.isArray(rows) ? rows.filter(r => r && r.id) : []; } catch (e) { return []; }
  }
  function keepRows(rows) {
    const kept = rows.map(({ product, companion, private_sources, private_extra, ...row }) => row);
    try { localStorage.setItem(LAST_ROWS, JSON.stringify(kept)); } catch (e) { /* private mode */ }
  }
  function tellRows(rows) {
    rowsById = Object.fromEntries(rows.map(r => [r.id, r]));
    renderNav(rows);
    renderTotals(rows);
    filterNav((document.getElementById('nav-search') || { value: '' }).value);
    document.dispatchEvent(new CustomEvent('bb:projects', { detail: rows })); // the menu of tools and the name at the top take the names from here
  }

  // The menu always comes from /api/connected. A failed read is shown (never "no projects yet")
  // and tried again by itself; every screen that changes the projects goes through here.
  let navLoad = 0, navRetry = null, navAt = 0; // navAt: when the list was last read
  const NAV_FRESH_MS = 3000;
  const NAV_RETRY_MS = [1500, 3000, 6000, 12000];
  let navWaits = []; // what waits for the list: the newest read that works runs it, whichever call it came with
  function navFailed(error, attempt) {
    const nav = document.getElementById('nav-projects');
    if (!nav) return;
    clearTimeout(navRetry);
    const again = () => el.action({ class: 'secondary small nav-retry', on: { click: () => refreshNav() } }, 'Повторить');
    nav.replaceChildren(el('div', { class: 'nav-empty nav-error', role: 'alert' },
      `Не удалось загрузить проекты: ${error.message || error}. `, again()));
    const workspaceStatus = document.getElementById('workspace-status');
    if (workspaceStatus) {
      workspaceStatus.hidden = error.status !== 503 && navAt > 0;  // the list is folded: without any list the page itself says it
      if (!workspaceStatus.hidden) {
        workspaceStatus.replaceChildren(error.status === 503 ? error.message : `Не удалось загрузить проекты: ${error.message || error}. `, again());
        // Behind the remote Studio a task can still be left for the PC (V-112).
        if (window.BBOrders && document.documentElement.dataset.publicGateway === 'true') window.BBOrders.offline(workspaceStatus);
      }
    }
    if (attempt < NAV_RETRY_MS.length) navRetry = setTimeout(() => refreshNav(attempt + 1), NAV_RETRY_MS[attempt]);
  }
  // ``after(rows)`` runs once the read has worked, also on a later try.
  async function refreshNav(attempt = 0, after = null) {
    const request = ++navLoad;
    clearTimeout(navRetry);
    if (after) navWaits.push(after);
    let rows;
    try { rows = await api('/api/connected'); } catch (e) {
      if (request === navLoad) navFailed(e, attempt);
      return null;
    }
    if (request === navLoad) {
      const workspaceStatus = document.getElementById('workspace-status');
      if (workspaceStatus) {
        workspaceStatus.hidden = true;
        if (window.BBOrders && document.documentElement.dataset.publicGateway === 'true') window.BBOrders.online(workspaceStatus);
      }
      navAt = Date.now();
      keepRows(rows);
      tellRows(rows);
      navWaits.splice(0).forEach(run => run(rows));
    }
    return rows;
  }

  function filterNav(text) {
    const q = text.trim().toLowerCase();
    document.querySelectorAll('.nav-project').forEach(b => { b.hidden = !!q && !b.dataset.name.includes(q); });
    document.querySelectorAll('.nav-group').forEach(g => {
      g.hidden = ![...g.querySelectorAll('.nav-project')].some(b => !b.hidden);
      if (q) g.open = true;
    });
  }

  // ---- Notifications on this device (V-111, part 1) ----------------------------------------------------------
  // The Studio on the PC sends a notification of what is new in «Ждут меня» (onboarding/push.py); here the owner
  // turns it on for this browser, sends a test and turns it off. The handler (sw.js) lives under /static/ only.
  const PUSH_DEVICE = 'bb-push-device';
  const SW_SCOPE = '/static/';
  const push = { note: '', busy: false };
  const pushSupported = () => window.isSecureContext && 'serviceWorker' in navigator && 'PushManager' in window
    && 'Notification' in window;
  const pushLabel = () => (/Mobi|Android|iPhone|iPad/.test(navigator.userAgent) ? 'Телефон' : 'Компьютер');
  const pushKey = b64 => {
    const raw = atob(b64.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - b64.length % 4) % 4));
    return Uint8Array.from(raw, c => c.charCodeAt(0));
  };
  const sameBytes = (a, b) => a.length === b.length && a.every((v, n) => v === b[n]);
  const myDevice = () => { try { return localStorage.getItem(PUSH_DEVICE); } catch (e) { return null; } };
  async function pushSubscription() {
    const reg = await navigator.serviceWorker.getRegistration(SW_SCOPE).catch(() => null);
    return reg ? reg.pushManager.getSubscription().catch(() => null) : null;
  }
  async function activeRegistration() {
    const reg = await navigator.serviceWorker.register('/static/sw.js', { scope: SW_SCOPE });
    const worker = reg.active || reg.waiting || reg.installing;
    if (!worker) throw new Error('Обработчик уведомлений не запустился');
    if (worker.state !== 'activated') {
      await new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error('Обработчик уведомлений не запустился')), 15000);
        worker.addEventListener('statechange', () => {
          if (worker.state === 'activated') { clearTimeout(timer); resolve(); }
          if (worker.state === 'redundant') { clearTimeout(timer); reject(new Error('Обработчик уведомлений не запустился')); }
        });
      });
    }
    return reg;
  }
  async function pushOn(key) {
    const permission = await Notification.requestPermission();
    if (permission !== 'granted') {
      throw new Error(permission === 'denied'
        ? 'Браузер запретил уведомления для этого сайта. Разрешите их в настройках сайта и нажмите «Включить» снова.'
        : 'Уведомления не разрешены: браузер не получил ответа на свой вопрос.');
    }
    const reg = await activeRegistration();
    const want = pushKey(key);
    let sub = await reg.pushManager.getSubscription();
    // A subscription made for another key of the Studio would be refused by the push service: make it anew.
    // Where the browser does not tell the key, too.
    const had = sub && sub.options.applicationServerKey ? new Uint8Array(sub.options.applicationServerKey) : null;
    if (sub && !(had && sameBytes(had, want))) { await sub.unsubscribe(); sub = null; }
    if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: want });
    const device = await api('/api/push/devices', { method: 'POST',
      body: JSON.stringify({ ...sub.toJSON(), label: pushLabel(), origin: location.origin }) });
    try { localStorage.setItem(PUSH_DEVICE, device.id); } catch (e) { /* private mode: the list below still shows it */ }
    window.dispatchEvent(new CustomEvent('bb-push-changed'));
  }
  async function pushOff(id) {
    const mine = id === myDevice();
    if (mine) {
      const sub = await pushSubscription();
      if (sub) await sub.unsubscribe().catch(() => false);
    }
    await api(`/api/push/devices/${encodeURIComponent(id)}`, { method: 'DELETE' }).catch(e => { if (e.status !== 404) throw e; });
    if (mine) { try { localStorage.removeItem(PUSH_DEVICE); } catch (e) { /* private mode */ } }
    window.dispatchEvent(new CustomEvent('bb-push-changed'));
  }
  async function renderPush() {
    const host = document.getElementById('push-panel');
    if (!host) return;
    const paint = (...kids) => host.replaceChildren(el('div', { class: 'push-line' }, ...kids.filter(Boolean)));
    if (!window.isSecureContext) {
      paint(el('span', { class: 'cx-muted' }, 'Уведомления работают только по защищённому адресу Студии (https://).'));
      return;
    }
    if (!pushSupported()) {
      const apple = /iPhone|iPad/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
      paint(el('span', { class: 'cx-muted' }, apple && !navigator.standalone
        ? 'Уведомления на этом устройстве: добавьте сайт на экран «Домой» (Поделиться → «На экран „Домой“»), откройте его оттуда и включите здесь.'
        : 'Этот браузер не показывает уведомления сайтов.'));
      return;
    }
    let st;
    try { st = await api('/api/push'); } catch (e) { paint(el('span', { class: 'cx-muted' }, `Уведомления: ${e.message}`)); return; }
    if (!st.available) { paint(el('span', { class: 'cx-muted' }, st.detail)); return; }
    const mine = myDevice();
    const sub = mine ? await pushSubscription() : null;
    const me = sub ? st.devices.find(d => d.id === mine) : null;
    const others = st.devices.filter(d => !me || d.id !== me.id);
    // While one action runs the buttons only go grey: the panel is drawn again once, with its result.
    const act = (label, fn, attrs = {}) => el('button', { class: 'secondary small', type: 'button', ...attrs,
      disabled: push.busy, on: { click: async () => {
        push.busy = true; push.note = '';
        host.querySelectorAll('button').forEach(b => { b.disabled = true; });
        try { push.note = (await fn()) || ''; } catch (e) { push.note = e.message || 'Не вышло'; }
        push.busy = false; renderPush();
      } } }, label);
    const when = d => d.created_at ? ` с ${new Date(d.created_at).toLocaleDateString('ru-RU')}` : '';
    host.replaceChildren(...[
      el('div', { class: 'push-line' },
        el('span', { class: 'push-state' + (me ? ' is-on' : '') }, me ? 'Уведомления на этом устройстве включены'
          : 'Уведомление на это устройство, когда агент закончит или будет ждать вас'),
        me ? act('Проверить', async () => {
          const r = await api(`/api/push/devices/${encodeURIComponent(me.id)}/test`, { method: 'POST' });
          return r.ok ? 'Отправлено: уведомление придёт через несколько секунд.' : r.detail;
        }) : act('Включить', async () => { await pushOn(st.key); return ''; }, { class: 'primary small' }),
        me ? act('Выключить', async () => { await pushOff(me.id); return ''; }) : null),
      me && me.last_error ? el('div', { class: 'push-note bad' }, `Последнее уведомление не дошло: ${me.last_error}`) : null,
      push.note ? el('div', { class: 'push-note', role: 'status' }, push.note) : null,
      others.length ? el('div', { class: 'push-others cx-muted' }, 'Ещё включены: ',
        ...others.map(d => el('span', { class: 'push-device' }, `${d.label}${when(d)}`,
          act('Отключить', async () => { await pushOff(d.id); return ''; }, { class: 'link' })))) : null,
    ].filter(Boolean));
  }
  let navTimer = null;
  const navSoon = () => { clearTimeout(navTimer); navTimer = setTimeout(() => refreshNav(), 1200); };

  // Another screen is open: no project stays lit in the menu.
  function unmarkNav() {
    document.querySelectorAll('.nav-page.active').forEach(b => b.classList.remove('active'));
  }

  let announced;
  function markNav() {
    document.querySelectorAll('.nav-project').forEach(b => { b.classList.toggle('active', b.dataset.project === current); b.ariaCurrent = b.dataset.project === current ? 'true' : null; });
    // The name at the top (switcher.js) and the menu's block of daily work (toolview.js) follow the open project.
    if (announced !== current) { announced = current; document.dispatchEvent(new CustomEvent('bb:current-project', { detail: current })); }
    document.querySelectorAll('.nav-page').forEach(b => b.classList.toggle('active', onPage()));
  }
  /** Is the page of the open project on the screen, not a tool of it or a screen of the menu. */
  const onPage = () => projectMode && !!current && document.getElementById('view-connected').classList.contains('active');
  /** The project he works with from now on, without its page: a tool of another project was opened, or none is chosen (null). */
  function choose(id) {
    if (current === id) return;
    current = id;
    ++projectLoad; ++listLoad;  // what is still being read belongs to the project before
    markNav();
  }
  /** No project: the main page (home.js). */
  function home() {
    choose(null);
    setMode(false);
    document.querySelector('.nav-item[data-view="attention"]').click();
  }

  let projectMode = false;
  function setMode(project) {
    projectMode = project;
    const view = document.getElementById('view-connected');
    view.querySelector(':scope > .cx-head').hidden = project;
    document.getElementById('cx-places').hidden = project;
    document.getElementById('cx-list').hidden = project;
    // Projects live in the side menu; "Add projects" shows only the places and what they hold.
    view.querySelector('.cx-layout').hidden = !project;
    view.querySelector('.cx-layout').style.gridTemplateColumns = project ? '1fr' : '';
  }

  // The hub item opens the Studio's own view; its handler reloads the places screen, which an
  // opening project must not wait for (nor be undone by).
  let openingProject = false;
  function showProject(id, kit) {
    // A repeat open of the current view can finish after the owner has
    // started typing. It is not an explicit successful form submission. The page drawn last may be of this project while a
    // tool of another one was open.
    const preserveDraft = projectMode && !!lastData && lastData.id === id;
    current = id;
    if (window.BBPlace) window.BBPlace.write({ kind: 'project', projectId: id });
    if (regCache[id]) regCache[id].stale = true; // opening a project from the menu reads its registers anew
    const hub = document.querySelector('.nav-item[data-view="connected"]');
    openingProject = true;
    try { if (hub) hub.click(); } finally { openingProject = false; }
    ++listLoad; // an earlier list read must not draw over this project
    setMode(true);
    hub && hub.classList.remove('active');
    markNav();
    // The Studio opens the last project beside or right after the first read of the list: the same list is not read twice.
    if (!rowsById[id] || navAt && Date.now() - navAt > NAV_FRESH_MS) refreshNav().then(() => markNav());
    if (!kit) return openProject(id, { preserveDraft });
    ++projectLoad; // an earlier project read must not draw over the page
    return openKit(kit);
  }

  // For the built-in tools: the projects to choose from, as the menu has them now.
  async function known() {
    const had = Object.values(rowsById);
    return (had.length ? had : await refreshNav() || []).map(r => ({ id: r.id, name: r.name }));
  }
  // Which project the owner is looking at (a tool starts with its files). A tool that stays open between visits moves to
  // the project opened since. ``memo.followed`` is the last one it moved to, so a project picked in the tool by hand stays
  // until another is opened; work not saved there (``busy``) keeps its own, and so does a tool that does not know it yet.
  function follow(memo, choices, busy) {
    if (!current || memo.followed === current || busy || !choices.some(p => p.id === current)) return null;
    memo.followed = current;
    return current;
  }
  /** The project a tool starts with when none is named: the open one, else the last one he worked with, else the first. */
  function usual(choices) {
    const last = window.BBPlace && window.BBPlace.project();
    return ([current, last].map(id => id && choices.find(p => p.id === id)).find(Boolean) || choices[0] || {}).id || null;
  }
  /** The card of a thing in the conveyor of its project, at a step when it is given. */
  function openThing(projectId, thing, step) {
    const state = pageState(projectId);
    state.tab = 'conveyor';
    state.conveyorAt = { thing, step };
    showProject(projectId);
  }

  /** A task in the list of its project, from another screen. */
  function openTask(projectId, id) {
    const state = pageState(projectId);
    state.tab = 'tasks';
    state.lists.tasks = { chip: 'all', q: '', sel: id };
    showProject(projectId);
  }

  /** The book of a project's documents, from its page or from another screen. */
  function openBook(projectId) {
    const panel = document.getElementById('pj-panel-docs'); // not there while the page of the project is being read
    if (panel && onPage() && projectId === current && lastData && lastData.id === projectId) { openTab('docs'); panel.scrollIntoView({ block: 'nearest' }); return; }
    if (!rowsById[projectId]) return; // the list is not read yet: the page opens with this tab by itself
    pageState(projectId).tab = 'docs';
    showProject(projectId);
  }

  window.BBConnected = { current: () => current, row: id => rowsById[id] || null, icon: projectIcon, onPage, choose, home, known, follow, usual, openThing, openTask, moreMenu };

  async function connectFolder(product, companion) {
    const send = same => api('/api/connected', { method: 'POST', body: JSON.stringify({ product, companion, private: [], same }) });
    // Its history may lie at the usual place already. Where git cannot show that it is of this project, the server asks him.
    const r = await send(false).catch(e => {
      if (e.status !== 409) throw e;
      if (!window.confirm(e.message)) throw new Error('не подключён: рядом лежит история другого проекта. Чтобы начать новую, выберите «Хранить в другой папке…»');
      return send(true);
    });
    if (r.lost?.length) toast(`Эти папки проекта не нашлись: ${r.lost.join(', ')}. Их можно указать заново в настройках проекта.`, true);
    if (!r.product_unchanged) toast('Проект менялся во время чтения — проверьте его позже.', true);
    return r;
  }

  const { plural } = window.BBWords;
  const projectsWord = n => `${n} ${plural(n, 'проект', 'проекта', 'проектов')}`;
  const foldersWord = n => `${n} ${plural(n, 'папка', 'папки', 'папок')}`;

  // "owner/repo" from the cleaned origin address; the whole address goes to the tooltip.
  function shortOrigin(origin) {
    if (!origin || origin.startsWith('[')) return '';
    const scheme = origin.indexOf('://');
    const rest = scheme >= 0 ? origin.slice(scheme + 3) : origin;
    const cut = scheme >= 0 ? rest.indexOf('/') : rest.indexOf(':');
    const path = cut >= 0 ? rest.slice(cut + 1) : '';
    return path.replace(/\.git$/i, '').split('/').filter(Boolean).slice(-2).join('/');
  }

  // The last two folders of a long path, enough to recognise where a shortcut leads.
  function tailPath(path) {
    const sep = path.includes('\\') ? '\\' : '/';
    const segs = path.split(/[\\/]/).filter(Boolean);
    return segs.length > 2 ? '…' + sep + segs.slice(-2).join(sep) : path;
  }

  // Second line of a found project: where it comes from, and the full text for the tooltip.
  function depotFrom(f, single) {
    if (f.shortcut) return ['ярлык → ' + tailPath(f.path), 'ярлык ведёт в ' + f.path];
    if (f.plain) return ['', f.path];
    if (single) return [f.path, f.path];
    if (!f.git) return ['без git', f.path];
    const short = shortOrigin(f.origin);
    return short ? [short, f.origin] : ['git, только на этом компьютере', f.path];
  }

  // ---- connect places: where the projects lie, and what was found there ----------------------
  // A place is a folder of projects or one project's folder; the server tells which by its files.
  let companionRoot = null; // the owner's other folder for BuildBible's own data, for this screen only

  async function placesCall(path, folder, extra) {
    return api(path, { method: 'POST', body: JSON.stringify({ folder, ...(extra || {}) }) });
  }

  // "+ Добавить место": the folder picker, or a typed path for those who have one at hand.
  function addPlaceControls(first) {
    const input = el('input', { type: 'text', placeholder: first ? 'или вставьте путь, например D:/Projects' : 'или вставьте путь',
      'aria-label': 'Путь к месту с проектами', maxlength: '1000' });
    const add = async (folder, button) => {
      if (!folder) { askFor(input, 'Вставьте путь к папке'); return; }
      button.disabled = true;
      try { await renderPlaces(await placesCall('/api/places', folder), true); }
      catch (e) { toast(e.message, true); button.disabled = false; }
    };
    const pick = el.action({ class: first ? 'primary pl-pick' : 'pl-add', on: { click: async ev => {
      const button = ev.currentTarget;
      const chosen = window.BBFolderPicker ? await window.BBFolderPicker.pick('') : null;
      if (chosen) await add(chosen, button); else if (!window.BBFolderPicker) input.focus();
    } } }, first ? 'Выбрать папку…' : '+ Добавить место');
    const typed = el.action({ class: 'secondary', on: { click: ev => add(input.value.trim(), ev.currentTarget) } }, 'Добавить');
    input.addEventListener('keydown', ev => { if (ev.key === 'Enter') add(input.value.trim(), typed); });
    return { pick, path: el('div', { class: 'pl-path' }, input, typed) };
  }

  function placeRow(p) {
    const count = p.found.length, plain = p.plain.length;
    const what = p.missing ? 'папка сейчас недоступна'
      : p.kind === 'project' ? 'один проект'
        : count ? `папка с проектами, найдено ${projectsWord(count)}`
          : plain ? `папка с проектами, внутри ${foldersWord(plain)}` : 'папка для проектов, пока пустая';
    const remove = el.action({ class: 'pl-remove', title: 'Убрать место из списка. Подключённые проекты останутся',
      'aria-label': 'Убрать место ' + p.name, on: { click: async ev => {
        ev.currentTarget.disabled = true;
        try {
          const left = await placesCall('/api/places/remove', p.path);
          toast('Место убрано из списка. Подключённые проекты остались.');
          await renderPlaces(left);
        } catch (e) { toast(e.message, true); }
      } } }, 'Убрать');
    // Only when the files fit both readings (a readme beside projects, a repository of repositories, folders where
    // BuildBible knows no file), or nothing was found: perhaps the folder is one project without the usual files.
    const other = p.kind === 'project' ? 'projects' : 'project';
    const flip = p.both || (p.kind === 'projects' && !count && !p.missing) ? el.action({ class: 'pl-flip', on: { click: async ev => {
      ev.currentTarget.disabled = true;
      try { await renderPlaces(await placesCall('/api/places/kind', p.path, { kind: other })); }
      catch (e) { toast(e.message, true); }
    } } }, other === 'project' ? 'Это один проект' : 'Это папка с проектами') : null;
    return el('li', { class: 'pl-place' + (p.missing ? ' is-missing' : ''), 'data-kind': p.kind, title: p.path },
      el('span', { class: 'pl-mark', 'aria-hidden': 'true' }),
      el('span', { class: 'pl-place-text' },
        el('span', { class: 'pl-place-name' }, p.name),
        el('span', { class: 'pl-place-path' }, p.path),
        el('span', { class: 'pl-place-what' }, what, flip ? ' ' : null, flip)),
      remove);
  }

  // First visit: one question, one button.
  function placesEmpty(host) {
    const { pick, path } = addPlaceControls(true);
    host.replaceChildren(el('section', { class: 'cx-block pl-empty' },
      el('h3', {}, 'Где лежат ваши проекты?'),
      el('p', {}, 'Выберите папку, в которой лежат проекты, или папку одного проекта. BuildBible покажет, что нашла, а подключите вы сами. Мест можно добавить несколько.'),
      pick, path));
  }

  // ``given``: the overview a change of places has already returned, so it is not read twice.
  // ``added``: the owner has just named the last of them.
  async function renderPlaces(given, added) {
    const host = document.getElementById('cx-places');
    if (!host) return;
    let data = given;
    if (!data) {
      let refused = null;
      try { data = await api('/api/places'); } catch (e) { refused = e; }
      // A path being typed is not wiped by a second reading of the list: opening the page may start two.
      if (host.querySelector('.pl-path input')?.value) return;
      if (refused) { host.replaceChildren(el('p', { class: 'cx-muted' }, refused.message)); return; }
    }
    const ready = () => window.BBReady.block({ api, toast, show: showProject, refresh: refreshNav });
    if (!data.places.length) { placesEmpty(host); host.append(ready()); return; }
    const { pick, path } = addPlaceControls(false);
    const list = el('section', { class: 'cx-block pl-list' },
      el('h3', {}, 'Где лежат ваши проекты'),
      el('ul', { class: 'pl-places' }, data.places.map(placeRow)),
      pick, path);
    host.replaceChildren(list, ready(), foundBlock(data, added ? data.places[data.places.length - 1] : null)); // the long list goes last: nothing is lost under it
  }

  // Found projects of every place in one list: a section per folder of projects, single
  // projects together, groups (theme folders) inside a section as before.
  function foundBlock(data, added) {
    const sections = [];
    const singles = [];
    data.places.forEach(p => {
      if (p.kind === 'project') singles.push(...p.found);
      else if (p.found.length || p.plain.length) sections.push({ title: p.name, path: p.path, items: p.found, plain: p.plain.map(f => ({ ...f, plain: true })) });
    });
    if (singles.length) sections.push({ title: 'Отдельные проекты', items: singles, plain: [], single: true });
    const all = sections.flatMap(s => s.items);
    const host = el('section', { id: 'cx-depot', class: 'cx-block pl-found' }, el('h3', {}, all.length ? 'Найденные проекты' : 'Что подключить'));
    if (!sections.length) {
      const wizard = document.querySelector('.nav-item[data-view="wizard"]');
      host.append(el('p', { class: 'pl-none' }, 'Здесь пока ничего нет. Если проект лежит в другой папке, выберите её.'),
        el('div', { class: 'cx-row' }, addPlaceControls(true).pick, el.action({ class: 'secondary', on: { click: () => wizard.click() } }, 'Начать новый проект')));
      return host;
    }
    const checks = [];
    let go = null;
    const count = () => {
      if (!go) return;
      const n = checks.filter(([b]) => b.checked).length;
      go.disabled = !n;
      go.textContent = n ? `Подключить отмеченные (${n})` : 'Отметьте проекты, которые подключить';
    };
    const syncs = [];
    const sync = () => { count(); syncs.forEach(fn => fn()); };
    // "Tick all" for a set of boxes: ticks the rest, or clears when all are ticked.
    const tickAll = (boxes, on, off) => {
      const button = el.action({ class: 'cx-depot-tick', on: { click: () => {
        const every = boxes.every(b => b.checked);
        boxes.forEach(b => { b.checked = !every; });
        sync();
      } } });
      syncs.push(() => { button.textContent = boxes.every(b => b.checked) ? off : on; });
      return button;
    };
    const row = (f, single) => {
      const from = depotFrom(f, single);
      const text = el('span', { class: 'cx-depot-text' },
        el('span', { class: 'cx-depot-name' }, f.name),
        el('span', { class: 'cx-depot-from', title: from[1] }, from[0]));
      if (f.connected) {
        return el('div', { class: 'cx-depot-row is-connected', title: f.path },
          el('span', { class: 'cx-depot-check' }), text,
          el('button', { class: 'link cx-depot-state', type: 'button', 'aria-label': `Открыть подключённый проект ${f.name}`,
            on: { click: () => showProject(f.connected) } }, 'Открыть проект'));
      }
      // The folder of one project he has just named himself: that is what he came to connect. Where it may as well be a
      // folder of projects, he says first.
      const box = el.check({ 'aria-label': 'Подключить ' + f.name, checked: Boolean(added && added.kind === 'project' && !added.both && added.path === f.path), on: { change: () => sync() } });
      checks.push([box, f]);
      return el('label', { class: 'cx-depot-row', title: f.path }, el('span', { class: 'cx-depot-check' }, box), text,
        el('span', { class: 'cx-depot-state' }));
    };
    const meta = (items, boxes) => {
      const done = items.length - boxes.length;
      return !items.length ? '' : projectsWord(items.length) + (!done ? '' : !boxes.length ? ', все подключены' : `, подключено ${done}`);
    };
    const boxesOf = items => checks.filter(([, f]) => items.includes(f)).map(([b]) => b);
    // A theme folder inside a place: folds, with its own "tick all".
    const groupBox = (key, items, single) => {
      const body = el('div', { class: 'cx-depot-gbody' }, items.map(f => row(f, single)));
      if (!key) return body;
      const boxes = boxesOf(items);
      const fold = el.action({ class: 'cx-depot-fold', 'aria-expanded': 'true', on: { click: () => {
        body.hidden = !body.hidden;
        fold.setAttribute('aria-expanded', String(!body.hidden));
      } } }, el('span', { class: 'cx-depot-chev', 'aria-hidden': 'true' }),
        el('span', { class: 'cx-depot-gname' }, key), el('span', { class: 'cx-depot-gmeta' }, meta(items, boxes)));
      return el('section', { class: 'cx-depot-group' },
        el('div', { class: 'cx-depot-ghead' }, fold, boxes.length ? tickAll(boxes, 'отметить все в группе', 'снять') : null),
        body);
    };
    // Folders where BuildBible knows no file: a book, photographs, somebody's own kind of work. Beside projects they are folded.
    const plainBox = s => {
      if (!s.plain.length) return [];
      const rows = el('div', { class: 'cx-depot-gbody' }, s.plain.map(f => row(f)));
      return s.items.length
        ? [el('details', { class: 'pl-plain' }, el('summary', {}, `Другие папки: ${s.plain.length}`), el('p', { class: 'cx-muted' }, 'Знакомых файлов в них нет. Если это тоже проекты, отметьте их.'), rows)]
        : [el('p', { class: 'cx-muted pl-plain-said' }, 'По файлам не видно, проекты ли это. Отметьте те, что подключить.'), rows];
    };
    const fresh = all.filter(f => !f.connected), rest = sections.flatMap(s => s.plain);
    const connectedTotal = all.length - fresh.length;
    const bar = el('div', { class: 'cx-depot-bar' },
      el('span', { class: 'cx-depot-sum' },
        el('span', {}, `Найдено ${projectsWord(all.length)}` + (connectedTotal ? ',' : '')),
        connectedTotal ? ' ' : null, connectedTotal ? el('span', {}, `подключено ${connectedTotal}`) : null));
    if (all.length) host.appendChild(bar);
    sections.forEach(s => {
      // Loose projects first, then each theme group in one run (the server sorts them so).
      const groups = new Map();
      s.items.forEach(f => {
        const key = f.group || '';
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(f);
      });
      const parts = [...[...groups].map(([key, items]) => groupBox(key, items, s.single)), ...plainBox(s)];
      if (sections.length === 1) { host.append(...parts); return; }
      const boxes = boxesOf(s.items);
      host.appendChild(el('section', { class: 'pl-sec', 'data-place': s.path || '' },
        el('div', { class: 'pl-sec-head' },
          el('span', { class: 'pl-sec-name', title: s.path || null }, s.title),
          el('span', { class: 'pl-sec-meta' }, meta(s.items, boxes)),
          boxes.length > 1 ? tickAll(boxes, 'отметить все здесь', 'снять') : null),
        ...parts));
    });
    if (fresh.length) bar.appendChild(tickAll(boxesOf(fresh), 'Отметить все новые', 'Снять все отметки'));
    // Where BuildBible keeps its own data: one line; another folder only on request.
    const note = el('p', { class: 'pl-note' });
    const paintNote = () => {
      const other = el.action({ class: 'pl-link', on: { click: async () => {
        if (companionRoot) { companionRoot = null; paintNote(); return; }
        const chosen = window.BBFolderPicker ? await window.BBFolderPicker.pick('') : null;
        if (chosen) { companionRoot = chosen; paintNote(); }
      } } }, companionRoot ? 'Вернуть как было' : 'Хранить в другой папке…');
      note.replaceChildren(companionRoot
        ? `В проектах ничего не меняется. Журнал и ответы этих подключений BuildBible сохранит в ${companionRoot}. `
        : 'В проектах ничего не меняется. Журнал и ответы BuildBible хранит рядом с ними, в папке _buildbible. ', other);
    };
    paintNote();
    if (fresh.length || rest.length) {
      const progress = el('div', { class: 'cx-muted pl-progress', role: 'status' });
      const results = el('div', { class: 'pl-results' });
      const sep = root => (root.includes('\\') ? '\\' : '/');
      const companionOf = f => {
        if (!companionRoot) return f.companion;
        const tail = [f.group, f.path.split(/[\\/]/).filter(Boolean).pop()].filter(Boolean);
        return companionRoot.replace(/[\\/]+$/, '') + sep(companionRoot) + tail.join(sep(companionRoot));
      };
      go = el('button', { class: 'primary cx-depot-go', on: { click: async () => {
        const chosen = checks.filter(([b]) => b.checked).map(([, f]) => f);
        if (!chosen.length) { toast('Отметьте хотя бы один проект', true); return; }
        go.disabled = true;
        let done = 0, lastId = null;
        for (const f of chosen) {
          go.textContent = `Подключаю ${done + 1} из ${chosen.length}…`;
          progress.textContent = `Подключаю «${f.name}» — ${results.childElementCount + 1} из ${chosen.length}. Читаю файлы проекта, большой проект может занять пару минут`;
          const line = el('div', {});
          try {
            lastId = (await connectFolder(f.path, companionOf(f))).project_id; done += 1;
            line.append(el('span', { class: 'task-badge' }, '✓'), ` ${f.name}`);
          } catch (e) {
            toast(`${f.name}: ${e.message}`, true);
            line.className = 'cx-warn';
            line.textContent = `✗ ${f.name}: ${e.message}`;
          }
          results.appendChild(line);
        }
        progress.textContent = `Подключено ${done} из ${chosen.length}`;
        if (done < chosen.length) {
          // Stay on this screen so the error lines remain readable; only refresh the side menu.
          await refreshNav();
          go.textContent = 'Готово'; return;
        }
        companionRoot = null;
        if (lastId) showProject(lastId); else await loadList();
      } } });
      sync();
      host.appendChild(el('div', { class: 'cx-depot-foot' }, go, note, progress, results));
    }
    return host;
  }

  // ---- the project's picture: any image, cut to a square and made small in the browser --------
  const PICTURE_SIDE = 512;
  const PICTURE_MAX = 1000000; // the server's limit; a 512 px square always fits under it

  function loadImage(blob) {
    const url = URL.createObjectURL(blob);
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve({ img, url });
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('Это не картинка или браузер не умеет её открыть')); };
      img.src = url;
    });
  }

  const canvasBlob = (canvas, type, quality) => new Promise(resolve => canvas.toBlob(resolve, type, quality));

  // The middle square of the picture, at most PICTURE_SIDE on a side.
  async function squarePicture(blob) {
    const { img, url } = await loadImage(blob);
    try {
      const w = img.naturalWidth, h = img.naturalHeight;
      if (!w || !h) throw new Error('У картинки нет размера');
      const side = Math.min(w, h);
      const out = Math.min(PICTURE_SIDE, side);
      const canvas = document.createElement('canvas');
      canvas.width = out; canvas.height = out;
      const ctx = canvas.getContext('2d');
      ctx.imageSmoothingQuality = 'high';
      ctx.drawImage(img, (w - side) / 2, (h - side) / 2, side, side, 0, 0, out, out);
      for (const [type, q] of [['image/webp', 0.92], ['image/png'], ['image/jpeg', 0.85], ['image/jpeg', 0.7]]) {
        const made = await canvasBlob(canvas, type, q);
        if (made && made.type === type && made.size <= PICTURE_MAX) return made;
      }
      throw new Error('Не получилось уменьшить картинку');
    } finally { URL.revokeObjectURL(url); }
  }

  async function uploadPicture(row, blob) {
    const small = await squarePicture(blob);
    const res = await fetch(`/api/connected/${encodeURIComponent(row.id)}/icon`, { method: 'PUT', body: small,
      headers: { 'Content-Type': small.type } });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'Картинка не сохранена');
    toast('Картинка проекта сохранена');
    await loadList(row.id);
  }

  const imageOf = list => [...(list || [])].find(f => f.type && f.type.startsWith('image/')) || null;

  // A picture can be dropped onto the node or pasted while it has focus.
  function pictureDrop(node, row) {
    const take = async blob => {
      if (!blob) { toast('Здесь нужна картинка', true); return; }
      try { await uploadPicture(row, blob); } catch (e) { toast(e.message, true); }
    };
    node.addEventListener('dragover', ev => {
      if ([...(ev.dataTransfer.items || [])].some(i => i.kind === 'file')) { ev.preventDefault(); node.classList.add('is-drop'); }
    });
    node.addEventListener('dragleave', () => node.classList.remove('is-drop'));
    node.addEventListener('drop', ev => {
      ev.preventDefault(); node.classList.remove('is-drop');
      take(imageOf(ev.dataTransfer.files));
    });
    node.addEventListener('paste', ev => {
      const file = imageOf([...(ev.clipboardData.items || [])].filter(i => i.kind === 'file').map(i => i.getAsFile()));
      if (file) { ev.preventDefault(); take(file); }
    });
  }

  // The name is the owner's: edited in place, in the title itself. The id, the folders and the journal stay.
  function renameProject(head, row) {
    const title = head.querySelector('.tb-title');
    if (!title || head.querySelector('.tb-rename')) return;
    const input = el('input', { type: 'text', class: 'tb-rename-input', value: row.name || title.textContent,
      maxlength: '120', 'aria-label': 'Название проекта' });
    const save = el('button', { class: 'primary small', type: 'button' }, 'Сохранить');
    const cancel = el('button', { class: 'secondary small', type: 'button' }, 'Отмена');
    const form = el('div', { class: 'tb-rename', role: 'group', 'aria-label': 'Переименовать проект' }, input, save, cancel);
    const close = () => { form.remove(); title.hidden = false; };
    const send = async () => {
      const name = input.value.trim();
      if (!name || name === (row.name || title.textContent)) { close(); return; }
      save.disabled = true;
      try {
        const done = await api(`/api/connected/${encodeURIComponent(row.id)}/name`, { method: 'PUT', body: JSON.stringify({ name }) });
        toast(`Проект называется «${done.name}». Папки и журнал остались прежними.`);
        await loadList(row.id);
      } catch (e) { toast(e.message, true); save.disabled = false; input.focus(); }
    };
    save.addEventListener('click', send);
    cancel.addEventListener('click', close);
    input.addEventListener('keydown', ev => {
      if (ev.key === 'Enter') { ev.preventDefault(); send(); }
      if (ev.key === 'Escape') { ev.preventDefault(); close(); }
    });
    title.hidden = true;
    title.after(form);
    input.focus();
    input.select();
  }

  function openLook(head, row) {
    const open = document.querySelector('#cx-detail .cx-look');
    if (open) { open.remove(); return; }
    const box = lookEditor(row);
    head.after(box);
    const zone = box.querySelector('.look-drop');
    if (zone) zone.focus();
  }

  function lookEditor(row) {
    const look = row.appearance || {};
    const box = el('section', { class: 'cx-look', 'aria-label': 'Оформление проекта' });
    const close = () => box.remove();
    const busy = on => box.classList.toggle('is-busy', on);
    const usePicture = async blob => {
      busy(true);
      try { await uploadPicture(row, blob); } catch (e) { toast(e.message, true); busy(false); }
    };
    const file = el.file({ accept: 'image/*,.ico', hidden: true, on: { change: () => {
      if (file.files[0]) usePicture(file.files[0]);
    } } });
    const zone = el('div', { class: 'look-drop', tabindex: '0', role: 'group',
      'aria-label': 'Картинка проекта: перетащите файл, вставьте из буфера или выберите' },
    el('strong', {}, 'Картинка проекта'),
    el('span', { class: 'cx-muted' }, 'Любая картинка любого размера: перетащите её сюда, вставьте Ctrl+V или '),
    el.action({ class: 'secondary small', on: { click: () => file.click() } }, 'выберите файл…'),
    file);
    pictureDrop(zone, row);
    zone.addEventListener('paste', () => busy(true), true);

    // Pictures the project already has: its icons and logos, one click to take.
    const found = el('div', { class: 'look-found', hidden: true });
    api(`/api/connected/${encodeURIComponent(row.id)}/icon-candidates`).then(r => {
      const items = (r && r.items) || [];
      if (!items.length || !box.isConnected) return;
      found.hidden = false;
      found.append(el('span', { class: 'look-found-title' }, 'Нашлось в проекте'),
        el('div', { class: 'look-found-grid' }, ...items.map(it => {
          const src = `/api/connected/${encodeURIComponent(row.id)}/file?root=product&path=${encodeURIComponent(it.path)}`;
          return el.action({ class: 'look-pick', title: it.path, on: { click: async () => {
            busy(true);
            try {
              const res = await fetch(src);
              if (!res.ok) throw new Error('Файл не читается');
              await usePicture(await res.blob());
            } catch (e) { toast(e.message, true); busy(false); }
          } } }, el('img', { src, alt: it.path.split('/').pop(), loading: 'lazy' }));
        })));
    }).catch(() => {});

    const emoji = el('input', { type: 'text', maxlength: '8', value: look.emoji || '', placeholder: '🐭', 'aria-label': 'Эмодзи вместо картинки' });
    const color = el('input', { type: 'color', value: look.color || colorFor(row.id), 'aria-label': 'Цвет буквы' });
    const saveLook = el.action({ class: 'secondary', on: { click: async () => {
      try {
        await api(`/api/connected/${encodeURIComponent(row.id)}/appearance`, { method: 'PUT',
          body: JSON.stringify({ emoji: emoji.value.trim() || null, color: color.value }) });
        if (look.icon && !emoji.value.trim()) {
          await api(`/api/connected/${encodeURIComponent(row.id)}/icon`, { method: 'DELETE' });
        }
        await loadList(row.id);
      } catch (e) { toast(e.message, true); }
    } } }, 'Применить');
    const dropPicture = look.icon ? el.action({ class: 'secondary', on: { click: async () => {
      try { await api(`/api/connected/${encodeURIComponent(row.id)}/icon`, { method: 'DELETE' }); await loadList(row.id); }
      catch (e) { toast(e.message, true); }
    } } }, 'Убрать картинку') : null;
    const plain = el('div', { class: 'look-plain' },
      el('span', { class: 'cx-muted' }, look.icon ? 'Без картинки: ' : 'Или без картинки: '),
      el('label', {}, 'эмодзи ', emoji), el('label', {}, 'или буква на цвете ', color), saveLook, dropPicture);
    box.append(el('div', { class: 'look-head' }, el('h3', {}, 'Оформление'),
      el.action({ class: 'secondary small', 'aria-label': 'Закрыть', on: { click: close } }, 'Закрыть')),
    zone, found, plain);
    box.addEventListener('keydown', ev => { if (ev.key === 'Escape') close(); });
    return box;
  }

  // A small menu for the rare actions of a block. Items: [label, run(button), hint]. `about` — reference text shown
  // above the actions (where the project lives), not an action itself.
  /** ``words``, ``name``, ``kind`` — what stands on the button, what it is called and its class; ``floats`` — the list is laid over
   *  the page by its place on the screen: the button stands in a row that is scrolled and would cut it. */
  function moreMenu(items, about, { words = '⋯', name = 'Ещё действия', kind = 'secondary tb-more', floats = false, ...attrs } = {}) {
    const list = items.filter(Boolean);
    const menu = el('div', { class: 'tb-menu', role: 'menu', hidden: true }, about || null);
    const button = el.action({ class: kind, 'aria-label': name,
      'aria-haspopup': 'menu', 'aria-expanded': 'false', title: name, ...attrs }, words);
    const wrap = el('div', { class: 'tb-more-wrap' }, button, menu);
    const outside = ev => { if (!wrap.contains(ev.target)) hide(); };
    const hide = () => {
      menu.hidden = true; button.setAttribute('aria-expanded', 'false');
      document.removeEventListener('pointerdown', outside, true);
      window.removeEventListener('blur', hide); window.removeEventListener('resize', hide);
    };
    const show = () => {
      menu.hidden = false; button.setAttribute('aria-expanded', 'true');
      if (floats) {
        const at = button.getBoundingClientRect();
        Object.assign(menu.style, { position: 'fixed', right: 'auto', top: `${at.bottom + 8}px`, left: `${Math.max(8, Math.min(at.left, innerWidth - menu.offsetWidth - 8))}px` });
      }
      document.addEventListener('pointerdown', outside, true);
      // a press inside a tool is not heard here, but the keyboard goes there with it
      window.addEventListener('blur', hide); window.addEventListener('resize', hide);
      const first = menu.querySelector('[role="menuitem"]');
      if (first) first.focus();
    };
    button.addEventListener('click', () => (menu.hidden ? show() : hide()));
    list.forEach(([label, run, hint]) => menu.appendChild(el.action({ role: 'menuitem', class: 'tb-menu-item',
      title: hint || null, on: { click: ev => { const b = ev.currentTarget; hide(); run(b); } } }, label)));
    menu.addEventListener('keydown', ev => {
      const all = [...menu.querySelectorAll('[role="menuitem"]')];
      const at = all.indexOf(document.activeElement);
      if (ev.key === 'Escape') { ev.preventDefault(); hide(); button.focus(); }
      if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
        ev.preventDefault();
        all[(at + (ev.key === 'ArrowDown' ? 1 : -1) + all.length) % all.length].focus();
      }
    });
    return wrap;
  }

  // ---- connect places: the rare settings of one connected project, after connecting ----------
  // Private documentation folders beside the product, and where BuildBible keeps its own data.
  const connOpen = new Set();

  function connectionPanel(row) {
    const projectId = row.id;
    const extra = [...(row.private_extra || [])];
    const inside = (row.private_sources || []).filter(p => !extra.includes(p));
    const status = el('p', { class: 'cx-muted', role: 'status' });
    const save = async (folders, button) => {
      if (button) button.disabled = true;
      status.textContent = 'Сохраняю и перечитываю проект…';
      try {
        await api(`/api/connected/${encodeURIComponent(projectId)}/private`, { method: 'PUT', body: JSON.stringify({ folders }) });
        toast('Приватные папки сохранены, проект перечитан. В нём ничего не изменилось.');
        await loadList(projectId);
      } catch (e) {
        status.textContent = '';
        toast(e.message, true);
        if (button && button.isConnected) button.disabled = false;
      }
    };
    const folderRow = (path, removable) => el('li', { class: 'pc-folder' },
      el('span', { class: 'pc-folder-path', title: path }, path),
      removable
        ? el.action({ class: 'pl-remove', 'aria-label': 'Убрать папку ' + path,
          on: { click: ev => save(extra.filter(p => p !== path), ev.currentTarget) } }, 'Убрать')
        : el('span', { class: 'pc-folder-note' }, 'найдена в самом проекте'));
    const add = el.action({ class: 'pl-add', on: { click: async ev => {
      const button = ev.currentTarget;
      const chosen = window.BBFolderPicker ? await window.BBFolderPicker.pick(extra[extra.length - 1] || row.product || '') : null;
      if (chosen && !extra.includes(chosen)) await save([...extra, chosen], button);
    } } }, '+ Добавить папку…');
    const folders = [...inside.map(p => folderRow(p, false)), ...extra.map(p => folderRow(p, true))];
    const close = el.action({ class: 'secondary small', on: { click: () => {
      connOpen.delete(projectId);
      box.remove();
    } } }, 'Закрыть');
    const box = el('section', { class: 'cx-block pc', 'aria-label': 'Настройки подключения' },
      el('div', { class: 'pc-head' }, el('h3', {}, 'Настройки подключения'), close),
      el('div', { class: 'pc-grid' },
        el('div', { class: 'pc-part' },
          el('h4', {}, 'Приватные папки с документацией'),
          el('p', { class: 'cx-muted' }, 'Заметки и документы о проекте, которые лежат вне его папки. BuildBible только читает их, помечает как приватные и никуда не публикует.'),
          folders.length ? el('ul', { class: 'pc-folders' }, folders) : null,
          add, status),
        el('div', { class: 'pc-part' },
          el('h4', {}, 'Служебная папка BuildBible'),
          el('p', { class: 'pc-path', title: row.companion || '' }, row.companion || '—'),
          el('p', { class: 'cx-muted' }, 'Здесь журнал, ответы и настройки этого проекта. Папка выбирается при подключении; сам проект остаётся чистым.'))));
    return box;
  }

  /** The folders are not kept from the last time (``keepRows``): the settings wait for the list, or a folder added now would put out
   *  the ones nobody has seen yet. */
  function connectionBox(projectId) {
    if (navAt && rowsById[projectId]) return connectionPanel(rowsById[projectId]);
    const box = el('section', { class: 'cx-block pc', 'aria-label': 'Настройки подключения' }, el('p', { class: 'cx-muted', role: 'status' }, 'Читаю папки проекта…'));
    navWaits.push(() => { if (box.isConnected && rowsById[projectId]) box.replaceWith(connectionPanel(rowsById[projectId])); });
    return box;
  }

  function toggleConnection(head, row) {
    const open = document.querySelector('#cx-detail .pc');
    if (open) { open.remove(); connOpen.delete(row.id); return; }
    connOpen.add(row.id);
    head.after(connectionBox(row.id));
  }

  // Take the project off the list (onboarding/disconnect.py). Nothing on disk is deleted, and the box says so
  // before the button: what stays, what goes with the project, how to bring it back.
  async function toggleDisconnect(head, row, product) {
    const open = document.querySelector('#cx-detail .pc-gone');
    if (open) { open.remove(); return; }
    const projectId = row.id;
    const url = `/api/connected/${encodeURIComponent(projectId)}/disconnect`;
    const body = el('div', { class: 'pc-gone-body' }, el('p', { class: 'cx-muted', role: 'status' }, 'Смотрю, что связано с проектом…'));
    const close = () => box.remove();
    const box = el('section', { class: 'cx-block pc pc-gone', 'aria-label': 'Убрать проект из BuildBible' },
      el('div', { class: 'pc-head' }, el('h3', {}, `Убрать «${row.name}» из BuildBible`),
        el.action({ class: 'secondary small', on: { click: close } }, 'Не убирать')),
      body);
    box.addEventListener('keydown', ev => { if (ev.key === 'Escape') close(); });
    head.after(box);
    let planned;
    try { planned = await api(url); } catch (e) {
      if (box.isConnected) body.replaceChildren(el('div', { class: 'cx-warn' }, e.message));
      return;
    }
    if (!box.isConnected) return;
    const keep = new Set();
    const only = planned.programs.filter(p => p.only_here);
    const shared = planned.programs.filter(p => !p.only_here);
    const programRow = p => {
      const input = el.check({ disabled: !p.can_keep });
      const note = !p.can_keep ? 'запускается из папки проекта, а она неизвестна — уйдёт вместе с ним'
        : p.from_product ? 'оставить: будет общей для всех проектов, запуск из той же папки' : 'оставить: будет общей для всех проектов';
      input.addEventListener('change', () => (input.checked ? keep.add(p.id) : keep.delete(p.id)));
      return el('li', { class: 'pc-folder' }, el('label', { class: 'pc-gone-keep' }, input,
        el('span', { class: 'pc-folder-path' }, p.title),
        el('span', { class: 'pc-folder-note' }, note)));
    };
    const go = el.action({ class: 'primary', 'data-act': 'disconnect', disabled: planned.blocked.length > 0 },
      'Убрать из BuildBible');
    go.addEventListener('click', async () => {
      go.disabled = true;
      try {
        const done = await api(url, { method: 'POST', body: JSON.stringify({ keep_programs: [...keep] }) });
        const gone = done.programs.removed.length ? ` Убрано программ: ${done.programs.removed.length}.` : '';
        toast(`«${done.name}» убран из списка. Папки не тронуты.${gone}`);
        connOpen.delete(projectId);
        lastData = null;
        home();
        await refreshNav();
        if (window.BBMachine) window.BBMachine.refresh();
      } catch (e) {
        toast(e.message, true);
        if (go.isConnected) go.disabled = false;
      }
    });
    // replaceChildren turns null into the text «null»: only real nodes go in.
    body.replaceChildren(...[
      el('p', {}, 'Проект исчезнет из списка слева. На диске ничего не удаляется:'),
      el('ul', { class: 'pc-gone-facts' },
        el('li', {}, 'папка проекта остаётся как есть: ', el('span', { class: 'pc-path' }, product || planned.product || '—')),
        el('li', {}, 'журнал, ответы, рабочие файлы и задания остаются в служебной папке: ', el('span', { class: 'pc-path' }, planned.companion)),
        el('li', {}, 'вернуть проект — подключить ту же папку снова («Добавить проекты»): он придёт с тем же журналом.')),
      planned.blocked.length ? el('div', { class: 'cx-warn', role: 'alert' }, 'Сейчас убрать нельзя: ' + planned.blocked.join('; ') + '.') : null,
      only.length ? el('div', { class: 'pc-part' },
        el('h4', {}, 'Программы, записанные только для этого проекта'),
        el('p', { class: 'cx-muted' }, 'Без отметки программа уйдёт из BuildBible вместе с проектом (сама программа на диске остаётся). С отметкой — останется и будет видна у всех проектов.'),
        el('ul', { class: 'pc-folders' }, only.map(programRow))) : null,
      shared.length ? el('p', { class: 'cx-muted' },
        `Программы, которыми пользуются и другие проекты, остаются у них: ${shared.map(p => p.title).join(', ')}.`) : null,
      el('div', { class: 'pc-gone-acts' }, go,
        el.action({ class: 'secondary', on: { click: close } }, 'Не убирать'))].filter(Boolean));
    (planned.blocked.length ? box.querySelector('.pc-head button') : go).focus();
  }

  async function loadList(selectId) {
    const request = ++listLoad;
    ++projectLoad;
    const list = document.getElementById('cx-list');
    list.replaceChildren();
    document.getElementById('cx-detail').replaceChildren(el('p', { class: 'cx-muted' }, 'Загружаю проект…'));
    if (!projectMode) renderPlaces();
    const rows = await refreshNav();
    if (request !== listLoad) return;
    if (!rows) {
      list.appendChild(el('p', { class: 'cx-muted' }, 'Список проектов не загрузился, повторяю…'));
      return;
    }
    if (!rows.length) {
      list.appendChild(el('p', { class: 'cx-muted' }, 'Пока ничего не подключено. Нажмите «Добавить проекты».'));
      document.getElementById('cx-detail').replaceChildren();
      return;
    }
    rows.forEach(r => {
      const folder = (r.product || '').split(/[\\/]/).filter(Boolean).pop() || '';
      const item = el('button', { class: 'cx-list-item', 'data-id': r.id, title: r.product || '', on: { click: () => openProject(r.id) } },
        el('span', { class: 'cx-title-row' }, projectIcon(r), el('strong', {}, r.name)),
        folder && folder !== r.name ? el('span', { class: 'cx-muted' }, folder) : null);
      list.appendChild(item);
    });
    const target = selectId || (projectMode && current);  // «Добавить проекты» is a screen of its own: no project is chosen by it
    if (target) await openProject(target); else document.getElementById('cx-detail').replaceChildren();
  }

  function block(title, ...content) {
    return el('section', { class: 'cx-block' }, el('h3', {}, title), ...content);
  }

  // --- Tools: which agent clients are connected here and what acts in this project ------------
  // Read-only picture from /tools: names, scopes and program names only, never arguments or
  // secrets. The one action is the existing agent setup, opened in this section.
  const CLIENT_NAME = { claude: 'Claude Code', codex: 'Codex' };
  const CATALOG_KIND = { skills: 'skills', mcp: 'MCP-сервер', model: 'модель', program: 'программа' };
  const HOOK_EVENT = {
    SessionStart: 'начало сессии', SessionEnd: 'конец сессии', UserPromptSubmit: 'ваше сообщение агенту',
    PreToolUse: 'перед действием агента', PostToolUse: 'после действия агента', Stop: 'агент закончил ответ',
    SubagentStop: 'помощник агента закончил', Notification: 'уведомление', PreCompact: 'перед сжатием истории',
    PermissionRequest: 'запрос разрешения' };
  const TOOL_KINDS = [
    { key: 'skills', title: 'Skills', about: 'Инструкции, которые агент читает, когда берётся за подходящую задачу.',
      empty: 'Skills нет ни в проекте, ни у вас.' },
    { key: 'mcp', title: 'MCP-серверы', about: 'Программы, которые дают агенту новые действия: браузер, базу, поиск.',
      empty: 'MCP-серверов нет ни в проекте, ни у вас.' },
    { key: 'hooks', title: 'Hooks', about: 'Команды, которые клиент запускает сам в нужный момент, без просьбы агента.',
      empty: 'Hooks нет ни в проекте, ни у вас.' },
  ];
  const toolsCache = {}; // project id -> { value } or { error }, with the time it was read
  const toolsLoading = {};
  const TOOLS_FRESH_MS = 20000;
  let openTab = null; // the page's tab switch, set by render()

  const clientName = c => CLIENT_NAME[c] || c;
  function plainProblem(text) {
    const m = /^cannot (parse|compute plan): (.*)$/.exec(text || '');
    if (m) return m[1] === 'parse' ? `ошибка в файле (${m[2]})` : `не удалось составить план (${m[2]})`;
    return text === 'file too large to inspect' ? 'файл слишком большой' : text;
  }

  // Where an entry comes from. Project and BuildBible groups can hold both clients; a user's own
  // settings belong to one client.
  function toolOrigin(item, client) {
    if (item.buildbible) return { key: 'bb', rank: 1, label: 'BuildBible', mixed: true,
      note: 'поставлено кнопкой «Подключить агента»' };
    if (item.scope === 'project') return { key: 'project', rank: 0, label: 'из проекта', mixed: true };
    const at = Math.max(0, Object.keys(CLIENT_NAME).indexOf(client)) * 2;
    if (item.scope === 'local') return { key: `local:${client}`, rank: 2 + at, mixed: false,
      label: `у вас в ${clientName(client)}, только для этого проекта` };
    return { key: `user:${client}`, rank: 3 + at, mixed: false, label: `у вас в ${clientName(client)} (для всех проектов)` };
  }

  // The same entry seen by both clients (a BuildBible skill, a project MCP server) is one row.
  function toolGroups(data, kind) {
    const groups = new Map();
    (data.clients || []).forEach(c => (c[kind] || []).forEach(item => {
      const o = toolOrigin(item, c.client);
      if (!groups.has(o.key)) groups.set(o.key, { ...o, rows: new Map() });
      const g = groups.get(o.key);
      const id = kind === 'skills' ? item.name : kind === 'mcp' ? `${item.name}|${item.transport}|${item.command}`
        : `${item.event}|${item.matcher}|${item.command_name}`;
      if (!g.rows.has(id)) g.rows.set(id, { item, clients: [] });
      const row = g.rows.get(id);
      if (!row.clients.includes(c.client)) row.clients.push(c.client);
    }));
    return [...groups.values()].sort((a, b) => a.rank - b.rank).map(g => ({ ...g, rows: [...g.rows.values()] }));
  }

  function toolRow(kind, { item, clients }, showClients) {
    const who = showClients ? el('span', { class: 'tl-who' }, clients.map(clientName).join(' · ')) : null;
    let name, meta;
    if (kind === 'hooks') {
      name = el('span', { class: 'tl-name', title: item.event }, HOOK_EVENT[item.event] || item.event);
      const all = item.matcher === '*' || item.matcher === '.*';
      meta = compact(all ? 'для всех действий' : item.matcher ? `для: ${item.matcher}` : null,
        item.command_name ? `запускает ${item.command_name}` : null).join(' · ');
    } else {
      name = el('span', { class: 'tl-name', title: item.path || null }, item.name);
      meta = kind === 'skills' ? item.description
        : item.transport === 'remote' ? 'сервер в сети'
          : item.command ? `запускает ${item.command}` : 'программа на этом компьютере';
    }
    return el('li', { class: 'tl-row' }, el('div', { class: 'tl-row-head' }, name, who),
      meta ? el('div', { class: kind === 'skills' ? 'tl-meta tl-desc' : 'tl-meta', title: kind === 'skills' ? meta : null }, meta) : null);
  }

  // The project's and BuildBible's entries are shown open; the owner's own ones for all projects are
  // folded: they are not this project's kit and would bury it (a long list of personal skills).
  const toolsFoldOpen = {}; // "kind/group" -> unfolded by the owner
  function toolSection(kind, data, multi) {
    const groups = toolGroups(data, kind.key);
    const n = groups.reduce((s, g) => s + g.rows.length, 0);
    const own = groups.filter(g => !g.key.startsWith('user:')).reduce((s, g) => s + g.rows.length, 0);
    const group = g => {
      const rows = el('ul', { class: 'tl-rows' }, g.rows.map(r => toolRow(kind.key, r, multi && g.mixed)));
      if (!g.key.startsWith('user:')) return el('div', { class: 'tl-group' + (g.key === 'bb' ? ' is-bb' : '') },
        el('div', { class: 'tl-group-head' },
          el('span', { class: 'tl-group-name' }, g.label), g.note ? el('span', { class: 'tl-group-note' }, g.note) : null), rows);
      const key = `${kind.key}/${g.key}`;
      const fold = el('details', { class: 'tl-group tl-fold' },
        el('summary', { class: 'tl-group-head' }, el('span', { class: 'tl-group-name' }, g.label),
          el('span', { class: 'tl-group-note' }, String(g.rows.length))), rows);
      if (toolsFoldOpen[key]) fold.open = true;
      fold.addEventListener('toggle', () => { toolsFoldOpen[key] = fold.open; });
      return fold;
    };
    return el('section', { class: 'cx-block tl-kind', 'data-kind': kind.key },
      el('h3', {}, kind.title, el('span', { class: 'pj-doc-n', title: own === n ? null : `у проекта и BuildBible: ${own}; ещё ваших для всех проектов: ${n - own}` },
        String(own))),
      el('p', { class: 'tl-about' }, kind.about),
      n ? groups.map(group) : el('p', { class: 'cx-muted tl-empty' }, kind.empty));
  }

  function clientCard(c, data) {
    const name = clientName(c.client);
    const on = !!((data.buildbible || {}).connected || {})[c.client];
    const missing = (((data.buildbible || {}).missing || {})[c.client] || []).map(plainProblem);
    const [state, cls, look] = on ? ['BuildBible подключён', 'done', 'is-on']
      : c.present ? ['BuildBible не подключён', 'in_progress', 'is-off'] : ['не найден на этом компьютере', 'backlog', 'is-absent'];
    const urge = c.present && !on;
    const connect = el('button', { class: urge ? 'primary' : 'secondary', type: 'button',
      title: 'Сначала покажет, что изменится на этом компьютере; в папку проекта ничего не пишется',
      on: { click: () => showAgentSetup({ client: c.client }) } }, on ? 'Проверить подключение' : 'Подключить агента');
    // A program that only keeps MCP servers in its settings: the connection is one entry and can be taken back.
    const disconnect = c.mcp_only && on ? el('button', { class: 'secondary', type: 'button', 'data-act': 'disconnect',
      title: 'Сначала покажет, что изменится: из настроек программы уйдёт только сервер этого проекта',
      on: { click: () => showAgentSetup({ client: c.client, remove: true }) } }, 'Отключить') : null;
    const kinds = c.mcp_only ? [['MCP', c.mcp]] : [['skills', c.skills], ['MCP', c.mcp], ['hooks', c.hooks]];
    const counts = el('div', { class: 'tl-counts', role: 'list' },
      kinds.map(([label, items]) =>
        el('div', { class: 'tl-count', role: 'listitem' }, el('b', {}, String((items || []).length)), el('span', {}, label))));
    const fine = c.mcp_only ? 'MCP-сервер проекта записан в настройки программы: агент в ней видит задачи проекта и ваши изменения.'
      : 'Skills, MCP-сервер и hooks BuildBible на месте: агент видит задачи проекта и ваши изменения.';
    const said = on ? el('p', { class: 'tl-fine' }, fine)
      : !c.present ? el('p', { class: 'tl-fine' }, `Нет настроек ${name} и его skills. Если вы им не пользуетесь, делать ничего не нужно.`)
        : missing.length ? el('div', { class: 'tl-missing' }, el('p', { class: 'tl-missing-title' }, 'Чего не хватает BuildBible:'),
          el('ul', {}, missing.map(m => el('li', {}, m)))) : null;
    return el('section', { class: `tl-client ${look}`, 'data-client': c.client, 'aria-label': name },
      el('div', { class: 'tl-client-head' }, el('h3', { class: 'tl-client-name' }, name), el('span', { class: `task-badge ${cls}` }, state)),
      el('div', { class: 'tl-client-body' }, c.present ? counts : null, said),
      el('div', { class: 'tl-client-acts' }, connect, disconnect,
        urge ? el('span', { class: 'cx-muted' }, 'Сначала покажет изменения. Проект не меняется.') : null));
  }

  function wantedStrip(items) {
    const open = el('button', { class: 'secondary small', type: 'button',
      on: { click: () => { const nav = document.querySelector('.nav-item[data-view="catalog"]'); if (nav) nav.click(); } } },
    'Открыть «Готовые инструменты»');
    return el('section', { class: 'tl-wanted', 'aria-label': 'Отмечено в каталоге' },
      el('div', { class: 'tl-wanted-head' }, el('h3', {}, 'Отмечено в каталоге'), el('span', { class: 'pj-doc-n' }, String(items.length)),
        items.length ? el('ul', { class: 'tl-chips' }, items.map(w => el('li', { class: 'tl-chip' }, el('span', {}, w.name),
          w.kind ? el('span', { class: 'tl-chip-kind' }, CATALOG_KIND[w.kind] || w.kind) : null)))
          : el('span', { class: 'cx-muted' }, 'пока ничего не отмечено «нужно»'),
        open),
      el('p', { class: 'tl-note' }, 'Это ваши отметки «нужно». Подключать отмеченное с вашего согласия Студия научится следующим шагом; сейчас отсюда ничего не устанавливается.'));
  }

  // Files inside the product are shown from the project folder; the API gives them in full.
  function shownSource(path, product) {
    if (path === 'AGENTS.md (product)') return 'проект: AGENTS.md';
    const norm = x => (x || '').replace(/\\/g, '/').replace(/\/+$/, '');
    const p = norm(path), root = norm(product);
    const inside = root && p.toLowerCase().startsWith(root.toLowerCase() + '/');
    return inside ? `проект: ${p.slice(root.length + 1)}` : path;
  }

  function sourcesBox(data, id) {
    const st = pageState(id);
    const product = lastData && lastData.id === id ? ((lastData.data.brief || {}).project || {}).product : '';
    const files = (data.clients || []).map(c => [c.client, c.config_files || []]);
    const total = files.reduce((n, [, list]) => n + list.length, 0);
    const box = el('details', { class: 'tl-sources' }, el('summary', {}, `Откуда это прочитано — файлов: ${total}`),
      el('div', { class: 'tl-sources-grid' },
        files.map(([client, list]) => el('div', { class: 'tl-sources-col' }, el('h4', {}, clientName(client)),
          el('ul', {}, list.map(f => el('li', { class: f.error ? 'is-bad' : f.exists ? '' : 'is-none' },
            el('code', { title: f.path }, shownSource(f.path, product)),
            el('span', {}, f.error ? `не прочитан: ${plainProblem(f.error)}` : f.exists ? 'есть' : 'нет')))))),
        el('p', { class: 'tl-sources-note' }, 'Этот раздел только читает файлы. Менять их может лишь подключение агента — после того как вы увидите изменения и нажмёте «Подключить».')));
    if (st.toolsSourcesOpen) box.open = true;
    box.addEventListener('toggle', () => { st.toolsSourcesOpen = box.open; });
    return box;
  }

  function toolsView(id, data) {
    const multi = (data.clients || []).filter(c => c.present).length > 1;
    const seen = data.agents_seen || [];
    return el('div', { class: 'tl-body' },
      el('div', { class: 'tl-clients' + ((data.clients || []).some(c => !c.present) ? ' has-absent' : '') },
        (data.clients || []).map(c => clientCard(c, data))),
      el('p', { class: 'tl-seen' }, seen.length ? `Работали в проекте: ${seen.join(', ')}` : 'Агенты в этом проекте ещё не отмечались в журнале.'),
      el('div', { class: 'tl-kinds' }, TOOL_KINDS.map(k => toolSection(k, data, multi))),
      wantedStrip(data.catalog_wanted || []),
      sourcesBox(data, id));
  }

  function toolsContent(id) {
    const cached = toolsCache[id];
    if (!cached) return el('p', { class: 'cx-muted pj-empty', role: 'status' }, 'Читаю настройки агентов…');
    if (cached.error) return el('div', { class: 'cx-warn' }, `Не удалось прочитать настройки агентов: ${cached.error}`);
    return toolsView(id, cached.value);
  }

  // The tab counts the project's own kit: its programs, allowed actions, approved checks and the agents'
  // entries of the project and of BuildBible. The owner's own skills for all projects are not this project's.
  function kitCount(id, showChecks) {
    const v = (toolsCache[id] || {}).value;
    const programs = ((programsCache[id] || {}).value || []).filter(p => (p.projects || []).includes(id)).length;
    const actions = ((((actionsCache[id] || {}).value) || {}).approved || []).length;
    const checks = showChecks ? ((((checksCache[id] || {}).value) || {}).approved || []).length : 0;
    let agents = 0, everywhere = 0;
    TOOL_KINDS.forEach(k => toolGroups(v || {}, k.key).forEach(g => {
      if (g.key.startsWith('user:')) everywhere += g.rows.length; else agents += g.rows.length;
    }));
    return { programs, actions, checks, agents, everywhere, n: programs + actions + checks + agents };
  }

  function paintToolsTab(tab, id) {
    const cached = toolsCache[id];
    const v = cached && cached.value;
    let n = null, on = null, hint = cached ? 'не удалось прочитать настройки агентов' : 'читаю настройки агентов';
    if (v) {
      const kit = kitCount(id, tab.dataset.checks !== 'hidden');
      n = kit.n;
      const yes = (v.clients || []).filter(c => ((v.buildbible || {}).connected || {})[c.client]).map(c => clientName(c.client));
      on = yes.length > 0;
      hint = `Набор проекта: программ ${kit.programs}, действий ${kit.actions}, проверок ${kit.checks}, `
        + `skills, MCP-серверов и hooks проекта и BuildBible ${kit.agents}. `
        + (kit.everywhere ? `Ещё ${kit.everywhere} — ваши, для всех проектов, они в счёт не входят. ` : '')
        + (on ? `BuildBible подключён: ${yes.join(', ')}` : 'BuildBible не подключён ни к одному агенту');
    }
    tab.title = hint;
    // replaceChildren turns null into the text «null»: only real nodes go in.
    tab.replaceChildren(...[
      on === null ? null : el('span', { class: 'pj-tab-dot' + (on ? ' is-on' : ''), 'aria-hidden': 'true' }),
      el('span', {}, 'Всё, чем работаем'),
      n === null ? null : el('span', { class: 'pj-tab-n' }, String(n))].filter(Boolean));
  }

  function paintTools(id) {
    if (current !== id) return;
    const host = document.querySelector('#pj-panel-tools .tl-content');
    if (host) host.replaceChildren(toolsContent(id));
    const tab = document.getElementById('pj-tab-tools');
    if (tab) paintToolsTab(tab, id);
  }

  // Read again when the section is opened and the picture is older than a few seconds, and at once
  // after the agent setup has written something.
  async function loadTools(id, force) {
    const had = toolsCache[id];
    if (toolsLoading[id] || (!force && had && Date.now() - had.at < TOOLS_FRESH_MS)) return;
    toolsLoading[id] = true;
    try {
      toolsCache[id] = { value: await api(`/api/connected/${encodeURIComponent(id)}/tools`), at: Date.now() };
      // Names of the other agent programs come with the data (the catalog), not from this file.
      (toolsCache[id].value.clients || []).forEach(c => { if (c.title) CLIENT_NAME[c.client] = c.title; });
    } catch (e) { toolsCache[id] = { error: e.message, at: Date.now() }; }
    delete toolsLoading[id];
    paintTools(id);
  }

  // ---- Programs of the project: what the owner starts from here instead of hunting for a launcher ----
  // The same registry as the machine bar's services (/api/services), narrowed to this project. An
  // entry is written by the owner (buildbible service add); the page only starts, opens and stops.
  const programsCache = {}; // project id -> { value } or { error }
  const programsBusy = {}; // "project/entry" -> the action in flight: the row answers the click at once
  const programsCatalog = {}; // project id -> { value } or { error }: BuildBible's catalog as seen from this project
  const webAppsCache = {};
  const webAppsDraft = {};
  let programsCatalogOpen = false;
  let programsTimer = null;
  const PROGRAM_STATE = { running: 'работает', starting: 'запускается', stopped: 'выключена', ready: 'встроена в BuildBible' };
  const PROGRAM_KIND = { program: 'программа', service: 'служба', page: 'страница' };

  async function programAction(id, p, action) {
    const key = `${id}/${p.id}`;
    if (programsBusy[key]) return;
    programsBusy[key] = action;
    paintPrograms(id);
    try {
      const r = await api(`/api/services/${encodeURIComponent(p.id)}/${action}?project=${encodeURIComponent(id)}`, { method: 'POST' });
      if (action === 'stop') toast(r.result === 'stopped' ? `«${p.title}» остановлена.` : `«${p.title}» не остановилась — проверьте её вручную.`, r.result !== 'stopped');
      else toast({ attached: `«${p.title}» уже работала — подключена.`, already_running: `«${p.title}» уже запущена.`,
        already_starting: `«${p.title}» ещё запускается.` }[r.result] || (p.kind === 'program' ? `«${p.title}» запущена.` : `«${p.title}» запускается.`));
    } catch (e) { toast(e.message, true); }
    delete programsBusy[key];
    loadPrograms(id);
  }

  async function catalogAdd(id, c) {
    try {
      await api('/api/services/from-catalog', { method: 'POST', body: JSON.stringify({ catalog: c.id, project: id }) });
      toast(`«${c.title}» добавлена к проекту.`);
    } catch (e) { toast(e.message, true); }
    loadPrograms(id);
  }

  async function ownBind(id, p) {
    try {
      await api(`/api/services/${encodeURIComponent(p.id)}/bind?project=${encodeURIComponent(id)}`, { method: 'POST' });
      toast(`«${p.title}» добавлена к проекту.`);
    } catch (e) { toast(e.message, true); }
    loadPrograms(id);
  }

  async function programUnbind(id, p) {
    try {
      const r = await api(`/api/services/${encodeURIComponent(p.id)}/unbind?project=${encodeURIComponent(id)}`, { method: 'POST' });
      toast(`«${r.title}» убрана из проекта.`);
    } catch (e) { toast(e.message, true); }
    loadPrograms(id);
  }

  function catalogRow(id, c) {
    const state = c.on_project ? el('span', { class: 'cx-muted' }, 'уже в этом проекте')
      : c.found ? el('button', { class: 'secondary small', type: 'button', 'data-act': 'add', on: { click: () => catalogAdd(id, c) } }, 'Добавить к проекту')
      : el('span', { class: 'cx-muted', title: c.notes || '' }, c.searchable ? 'не найдена на этом компьютере' : 'путь к ней указывает владелец');
    return el('li', { class: 'tl-cat-row', 'data-id': c.id },
      el('span', { class: 'tl-cat-name' }, c.title, c.builtin ? el('span', { class: 'tl-cat-own' }, 'встроена в BuildBible') : null,
        el('small', {}, c.gives)), el('span', { class: 'tl-cat-state' }, state));
  }

  function ownRow(id, p) {
    return el('li', { class: 'tl-cat-row', 'data-id': p.id },
      el('span', { class: 'tl-cat-name' }, p.title,
        el('small', {}, `${PROGRAM_KIND[p.kind] || p.kind} · сейчас у проектов: ${p.projects.join(', ')}`)),
      el('span', { class: 'tl-cat-state' }, p.missing ? el('span', { class: 'cx-muted', title: p.missing }, 'не найдена на этом компьютере')
        : el('button', { class: 'secondary small', type: 'button', 'data-act': 'bind', on: { click: () => ownBind(id, p) } }, 'Добавить к проекту')));
  }

  function catalogBox(id) {
    const cached = programsCatalog[id];
    if (!cached || cached.error || !(cached.value.length + cached.own.length)) return null;
    const box = el('details', { class: 'tl-cat' },
      el('summary', {}, 'Добавить программу'),
      cached.own.length ? el('p', { class: 'tl-cat-head' }, 'Ваши программы, записанные для других проектов') : null,
      cached.own.length ? el('ul', { class: 'tl-cat-list' }, cached.own.map(p => ownRow(id, p))) : null,
      cached.value.length ? el('p', { class: 'tl-cat-head' }, 'Из каталога BuildBible') : null,
      cached.value.length ? el('ul', { class: 'tl-cat-list' }, cached.value.map(c => catalogRow(id, c))) : null,
      el('p', { class: 'cx-muted tl-run-note' }, 'BuildBible сама ищет эти программы на компьютере. Путь к той, что не нашлась, записывает агент: с этой страницы нельзя запустить посторонний файл.'));
    if (programsCatalogOpen) box.open = true;
    box.addEventListener('toggle', () => { programsCatalogOpen = box.open; });
    return box;
  }

  function programRow(id, p) {
    const acts = [];
    const busy = programsBusy[`${id}/${p.id}`];
    if (busy) {
      acts.push(el('button', { class: 'secondary small', type: 'button', disabled: true }, busy === 'stop' ? 'Останавливаю…' : 'Запускаю…'));
      return el('li', { class: 'tl-run-row', 'data-state': p.state, 'data-id': p.id, 'aria-busy': 'true' },
        el('span', { class: 'tl-run-dot', 'aria-hidden': 'true' }),
        el('span', { class: 'tl-run-name' }, p.title, el('small', {}, PROGRAM_KIND[p.kind] || p.kind)),
        el('span', { class: 'tl-run-acts' }, acts));
    }
    // What has a page (a service at its own address on this computer) opens inside the Studio: one click starts it when
    // needed and shows it here. A separate window is one more click. The card itself is the button for the main action.
    const inside = !!window.BBTools && window.BBTools.hasPage(p);
    const remote = isRemote();
    const outsideUrl = remote && p.kind === 'service'
      ? (/^\/apps\/(?:registered\/)?[a-z0-9][a-z0-9_-]{0,63}\/$/.test(p.public_url || '') ? p.public_url : null)
      : p.open_url;
    const off = p.state === 'stopped', gone = off && !!p.missing;
    const main = inside && !off ? ['open', 'Открыть', () => window.BBTools.open(p.id, id)]
      : off && !gone && p.can_start ? ['start', 'Запустить', () => (inside ? window.BBTools.open(p.id, id, { start: true }) : programAction(id, p, 'start'))] : null;
    if (inside && p.state === 'running' && outsideUrl)
      acts.push(el('a', { class: 'secondary small tl-run-open', href: outsideUrl, target: '_blank', rel: 'noopener noreferrer', 'data-act': 'open-window',
        title: 'Открыть в отдельной вкладке', 'aria-label': `Открыть «${p.title}» в отдельной вкладке` }, 'В отдельной вкладке'));
    if (p.started_by_us)
      acts.push(el('button', { class: 'secondary small', type: 'button', 'data-act': 'stop', on: { click: () => programAction(id, p, 'stop') } }, 'Остановить'));
    if (!p.started_by_us && p.projects.includes(id))
      acts.push(el('button', { class: 'tl-run-unbind', type: 'button', 'data-act': 'unbind', title: 'Убрать из этого проекта', 'aria-label': `Убрать «${p.title}» из этого проекта`, on: { click: () => programUnbind(id, p) } }, 'убрать'));
    const state = gone ? 'не найдена на этом компьютере' : off && !p.can_start ? 'открывается только вручную'
      : p.attached ? 'работает, запущена не отсюда' : off ? '' : PROGRAM_STATE[p.state] || p.state;
    const name = [el('b', {}, p.title), givesOf(id, p) ? el('small', { class: 'tl-run-gives', title: givesOf(id, p) }, givesOf(id, p)) : null, state ? el('small', { class: 'tl-run-state', title: p.missing || null }, state) : null];
    return el('li', { class: 'tl-run-row' + (main ? ' is-live' : ''), 'data-state': p.state, 'data-id': p.id },
      el('span', { class: 'tl-run-dot', 'aria-hidden': 'true' }),
      main ? el.action({ class: 'tl-run-name tl-run-main', 'data-act': main[0], 'aria-label': `${main[1]} «${p.title}»`, title: main[1], on: { click: main[2] } }, name)
        : el('span', { class: 'tl-run-name' }, name),
      acts.length || main ? el('span', { class: 'tl-run-acts' }, main ? el('span', { class: 'tl-run-do', 'aria-hidden': 'true' }, main[1]) : null, acts) : null);
  }

  function eligibleWebApp(p, id) {
    if (!/^[a-z0-9][a-z0-9_-]{0,63}$/.test(p.id || '') || p.kind !== 'service'
        || !Array.isArray(p.projects) || !p.projects.includes(id)) return false;
    try {
      const url = new URL(p.open_url);
      const authority = p.open_url.slice(p.open_url.indexOf('//') + 2).split('/')[0];
      return url.protocol === 'http:' && !url.username && !url.password
        && ['127.0.0.1', 'localhost'].includes(url.hostname)
        && /^(?:127\.0\.0\.1|localhost):\d+$/.test(authority);
    } catch { return false; }
  }

  function webAppScope(value) {
    const rows = [];
    if (value.entry) rows.push(`Страница: ${value.entry}`);
    for (const [route, path] of Object.entries(value.files || {})) rows.push(`Файл ${route} ← ${path}`);
    for (const [route, mount] of Object.entries(value.mounts || {}))
      rows.push(`Папка ${route} ← ${mount.root} (типы ${(mount.suffixes || []).join(', ')})`);
    for (const [route, methods] of Object.entries(value.api || {}))
      rows.push(`Запрос ${route}: ${(methods || []).join(', ')}`);
    if ((value.script_hashes || []).length) rows.push(`Встроенные скрипты страницы: ${value.script_hashes.length}`);
    if ((value.request_headers || []).length) rows.push(`Заголовки, которые уходят службе: ${value.request_headers.join(', ')}`);
    if ((value.blocked_components || []).length) rows.push(`Закрытые части путей: ${value.blocked_components.join(', ')}`);
    return el('ul', { class: 'tl-web-app-scope' }, rows.map(row => el('li', {}, row)));
  }

  function webAppsContent(id, programs) {
    if (isRemote()) return null;
    const cached = webAppsCache[id];
    const candidates = (programs || []).filter(p => eligibleWebApp(p, id));
    const box = el('details', { class: 'tl-web-apps' });
    box.append(el('summary', {}, 'Удалённый доступ к веб-инструментам'));
    if (!cached) {
      box.append(el('p', { class: 'cx-muted', role: 'status' }, 'Читаю подключения…'));
      return box;
    }
    if (cached.error) {
      box.append(el('p', { class: 'cx-warn', role: 'status' }, `Не удалось прочитать подключения: ${cached.error}`));
      return box;
    }
    if (!candidates.length) {
      box.append(el('p', { class: 'cx-muted' }, 'В этом проекте пока нет запущенных веб-служб.'));
      return box;
    }

    const state = webAppsDraft[id] || (webAppsDraft[id] = { service: candidates[0].id, path: '', preview: null });
    if (!candidates.some(p => p.id === state.service)) state.service = candidates[0].id;
    const service = candidates.find(p => p.id === state.service);
    const registration = (cached.value.apps || {})[service.id];
    const select = el('select', { 'aria-label': 'Веб-служба проекта', disabled: state.busy },
      candidates.map(p => el.option({ value: p.id, selected: p.id === state.service }, p.title)));
    select.addEventListener('change', () => {
      state.service = select.value; state.preview = null; state.consent = false; state.error = '';
      paintPrograms(id);
    });
    const editor = el('input', { type: 'text', disabled: state.busy, value: state.path || registration?.descriptor || '',
      'aria-label': 'Путь к JSON-описанию относительно корня проекта',
      placeholder: 'папка-инструмента/buildbible-app.json' });
    editor.addEventListener('input', () => {
      state.path = editor.value; state.preview = null; state.consent = false; state.error = '';
      const scope = box.querySelector('.tl-web-app-preview');
      if (scope) scope.remove();
      const button = box.querySelector('.tl-web-app-enable');
      if (button) button.remove();
    });
    const previewButton = el('button', { class: 'secondary small', type: 'button', disabled: state.busy,
      on: { click: () => previewWebApp(id, service.id, state.path || editor.value.trim()) } }, 'Проверить подключение');
    const actions = el('div', { class: 'cx-row tl-web-app-actions' }, previewButton);
    if (registration?.enabled) actions.append(el('button', { class: 'tl-run-unbind', type: 'button', disabled: state.busy,
      on: { click: () => disableWebApp(id, service.id) } }, 'Отключить'));
    box.append(
      el('p', { class: 'cx-muted', role: 'status' }, registration?.enabled
        ? `Удалённый вход включён. Описание: ${registration.descriptor}`
        : 'Удалённый вход выключен.'),
      el('label', { class: 'tl-web-app-field' }, 'Веб-служба', select),
      el('p', { class: 'cx-muted' }, 'Укажи путь к файлу JSON внутри проекта. Он описывает файлы и запросы, доступные через веб-инструмент.'),
      editor);
    if (state.preview) {
      const scope = el('div', { class: 'tl-web-app-preview' },
        el('p', { class: 'cx-muted' }, 'После включения будут доступны:'),
        webAppScope(state.preview));
      const enable = el('button', { class: 'primary small tl-web-app-enable', type: 'button',
        disabled: state.busy || !state.consent,
        on: { click: () => publishWebApp(id, service.id, state.preview.revision) } }, 'Включить удалённое открытие');
      const consent = el('label', { class: 'tl-web-app-consent' },
        el.check({ checked: !!state.consent, disabled: state.busy,
          on: { change: event => { state.consent = event.target.checked; enable.disabled = !state.consent || state.busy; } } }),
        ' Доверяю коду инструмента как собственному коду владельца.');
      scope.append(consent, enable);
      box.append(scope);
    }
    box.append(actions);
    if (state.error) box.append(el('p', { class: 'cx-warn', role: 'alert' }, state.error));
    if (state.message) box.append(el('p', { class: 'cx-muted', role: 'status' }, state.message));
    if (state.busy) box.setAttribute('aria-busy', 'true');
    box.open = !!state.open;
    box.addEventListener('toggle', () => { state.open = box.open; });
    return box;
  }

  async function previewWebApp(projectId, serviceId, descriptor) {
    const state = webAppsDraft[projectId];
    state.busy = true; state.error = ''; state.message = ''; state.preview = null; state.consent = false;
    paintPrograms(projectId);
    try {
      state.preview = await api(`/api/connected/${encodeURIComponent(projectId)}/web-apps/${encodeURIComponent(serviceId)}/preview`,
        { method: 'POST', body: JSON.stringify({ descriptor }) });
    } catch (error) { state.error = error.message; }
    finally { state.busy = false; paintPrograms(projectId); }
  }

  async function publishWebApp(projectId, serviceId, revision) {
    const state = webAppsDraft[projectId];
    if (!state.consent || !state.preview || state.preview.revision !== revision) return;
    state.busy = true; state.error = ''; state.message = '';
    paintPrograms(projectId);
    try {
      await api(`/api/connected/${encodeURIComponent(projectId)}/web-apps/${encodeURIComponent(serviceId)}`,
        { method: 'PUT', body: JSON.stringify({ descriptor: state.preview.descriptor, revision }) });
      state.message = 'Удалённое открытие включено.';
      state.preview = null; state.consent = false;
      await loadPrograms(projectId);
    } catch (error) { state.error = error.message; }
    finally { state.busy = false; paintPrograms(projectId); }
  }

  async function disableWebApp(projectId, serviceId) {
    const state = webAppsDraft[projectId];
    if (!confirm('Отключить удалённое открытие этого инструмента?')) return;
    state.busy = true; state.error = ''; state.message = '';
    paintPrograms(projectId);
    try {
      await api(`/api/connected/${encodeURIComponent(projectId)}/web-apps/${encodeURIComponent(serviceId)}`,
        { method: 'DELETE' });
      state.message = 'Удалённое открытие отключено.';
      state.preview = null; state.consent = false;
      await loadPrograms(projectId);
    } catch (error) { state.error = error.message; }
    finally { state.busy = false; paintPrograms(projectId); }
  }

  // Every tool of the project as a card, by what it is for: the same list and order as in the menu (toolview.js places()).
  function toolSections(id) {
    const T = window.BBTools, C = window.BBToolCards, { groups, away } = T.places(id);
    const cards = tools => C.grid(tools.map(t => C.card(t, t.open)));
    const again = el.action({ class: 'secondary small', title: 'Найти новые инструменты без перезапуска BuildBible', on: { click: async () => {
      again.disabled = true;
      const failed = await T.reloadPlugins();
      if (failed) toast(`Список инструментов не обновился: ${failed}`, true);
      await loadPrograms(id);
    } } }, 'Обновить список');
    const own = el.action({ class: 'secondary small', 'data-act': 'own-tools', title: 'Подключить инструмент из папки: свой или присланный', on: { click: () => window.BBOwnTools.open(() => paintPrograms(id)) } }, 'Свои инструменты…');
    const named = (known, node, rows = true) => Object.assign(node, { known, rows });   // painted twice as the page opens: what is the same stays (kit/controls.js repaint)
    return [
      named('head', el('div', { class: 'tc-head' }, el('h3', { class: 'tl-run-title' }, 'Инструменты'), ...(isRemote() ? [] : [again, own])), false),
      named('groups', el('div', { class: 'tc-groups' }, ...groups.map(g => named(`group ${g.id}`, el('div', { class: `tc-group${g.title ? '' : ' is-first'}` },
        g.title ? named('title', el('h4', { class: 'tt-group' }, g.title), false) : null, named('cards', cards(g.tools))))))),
      // the owner has a better one for the same work: this one left the menu, but not the project
      away.length ? el('details', { class: 'tc-away' }, el('summary', {}, `Запасные: ${away.map(t => t.title).join(', ')}`), cards(away)) : null].filter(Boolean);
  }
  // What a program is for, in the words of the catalog it was taken from.
  const givesOf = (id, p) => (((programsCatalog[id] || {}).value || []).find(c => c.id === (p.catalog || p.id)) || {}).gives || '';

  // Seen from outside: what changes this computer is not offered there.
  const isRemote = () => document.documentElement.dataset.publicGateway === 'true'
    || document.documentElement.dataset.mobileDevice === 'true';

  // How much of what the project needs is connected; the list with the button is a page of its own (kit.js).
  function kitLine(summary) {
    if (isRemote() || !window.BBKit) return null;
    const { chosen = 0, connected = 0, silent = 0 } = summary || {};
    const waits = chosen > connected;
    const open = (words, main) => el('button', { class: main ? 'primary' : 'secondary', type: 'button', on: { click: () => openKit() } }, words);
    if (window.BBKit.busy(current)) { // the owner left the list while it was at work
      const id = current;
      const text = el('p', { role: 'status' }, 'Инструменты подключаются…');
      document.addEventListener('bb:kit-done', function done(ev) {
        if (ev.detail.id !== id) return;
        document.removeEventListener('bb:kit-done', done);
        text.textContent = `Готово. ${ev.detail.said}`;
      });
      return el('section', { class: 'kt-line' }, text, open('Открыть список'));
    }
    const text = !chosen ? 'BuildBible подберёт инструменты по тому, что есть в проекте.'
      : waits ? `Нужные инструменты: подключено ${connected} из ${chosen}` : `Нужные инструменты подключены: ${chosen}`;
    return el('section', { class: 'kt-line' }, el('p', {}, text, silent ? el('span', { class: 'kt-silent' }, ` не отвечают: ${silent}`) : null),
      open(waits ? 'Подключить' : 'Открыть список', waits));
  }

  function programsContent(id) {
    const cached = programsCache[id];
    const tools = toolSections(id), head = el('h3', { class: 'tl-run-title' }, 'Программы');
    if (!cached) return [...tools, head, el('p', { class: 'cx-muted', role: 'status' }, 'Читаю список программ…')];
    if (cached.error) return [...tools, head, el('div', { class: 'cx-warn' }, `Не удалось прочитать список программ: ${cached.error}`)];
    const programs = cached.value.filter(p => p.kind !== 'page'); // a page of BuildBible is among its tools
    return [...tools, head, programs.length ? el('ul', { class: 'tl-run-list' }, programs.map(p => programRow(id, p)))
      : window.BBStubs.empty({ glyph: 'cards', title: 'Программ у проекта пока нет', about: 'Добавьте те, в которых работаете над ним: они будут открываться отсюда одним щелчком.' }),
    catalogBox(id), webAppsContent(id, cached.value)];
  }

  function paintPrograms(id) {
    if (current !== id) return;
    const host = document.querySelector('#pj-panel-tools .tl-run');
    if (host) repaint(host, programsContent(id).filter(Boolean));
    const tab = document.getElementById('pj-tab-tools');
    if (tab) paintToolsTab(tab, id);
  }

  // Drawing the page once more (its registers have come, its tab is shown) is no reason to read the same lists again;
  // what changes them (a button here, «Обновить список») reads them by itself.
  const kitReads = {}; // project id -> { at, busy }: the last read of its programs, actions and checks
  const kitSettled = (id, showChecks) => [programsCache[id], actionsCache[id], ...(showChecks ? [checksCache[id]] : [])].every(c => c && c.value)
    && !programsCache[id].value.some(p => p.state === 'starting');
  function readKit(id, showChecks) {
    const had = kitReads[id];
    if (had && (had.busy || (Date.now() - had.at < TOOLS_FRESH_MS && kitSettled(id, showChecks)))) return;
    const mine = kitReads[id] = { at: Date.now(), busy: true };
    Promise.allSettled([loadPrograms(id), loadActions(id), showChecks ? loadChecks(id) : null]).then(() => { mine.busy = false; });
  }

  async function loadPrograms(id) {
    clearTimeout(programsTimer);
    const remote = isRemote();
    const [mine, catalog, apps] = await Promise.allSettled([api(`/api/services?project=${encodeURIComponent(id)}`),
      api(`/api/programs/catalog?project=${encodeURIComponent(id)}`),
      remote ? Promise.resolve(null) : api(`/api/connected/${encodeURIComponent(id)}/web-apps`),
      window.BBTools.refresh()]);
    programsCache[id] = mine.status === 'fulfilled' ? { value: mine.value.services } : { error: mine.reason.message };
    programsCatalog[id] = catalog.status === 'fulfilled' ? { value: catalog.value.programs, own: catalog.value.own || [] }
      : { error: catalog.reason.message };
    if (!remote) webAppsCache[id] = apps.status === 'fulfilled' ? { value: apps.value } : { error: apps.reason.message };
    paintPrograms(id);
    const cached = programsCache[id];
    // A service that is starting answers its address a little later: look again while the page is open.
    if (current === id && cached.value && cached.value.some(p => p.state === 'starting')
        && document.querySelector('#pj-panel-tools:not([hidden])'))
      programsTimer = setTimeout(() => loadPrograms(id), 2500);
  }

  // ---- Actions of the project: one-off commands with a visible result (send, deploy, build) -----------
  // /api/connected/<id>/actions. The page runs once, pins or hides an action BuildBible proposed from the
  // project's own files, starts a pinned one and shows how it went; the owner's own command comes from the CLI.
  const actionsCache = {}; // project id -> { value: { approved, proposed, dismissed, skipped } } or { error }
  const actionRuns = {}; // "project/action" -> the run being shown, with the end of its output
  const actionAsk = {}; // "project/action" -> true while "run it?" is on the screen
  const actionOpen = {}; // "project/action" -> the output is unfolded
  let actionsTimer = null;
  const ACTION_STATE = { running: 'выполняется', done: 'выполнено', failed: 'не удалось', cancelled: 'остановлено',
    interrupted: 'прервано: BuildBible была закрыта' };

  function paintActions(id) {
    if (current !== id) return;
    const host = document.querySelector('#pj-panel-tools .tl-act');
    if (host) host.replaceChildren(...actionsContent(id));
    const tab = document.getElementById('pj-tab-tools');
    if (tab) paintToolsTab(tab, id);
  }

  async function pollAction(id, a, runId) {
    const key = `${id}/${a.id}`;
    try { actionRuns[key] = await api(`/api/connected/${encodeURIComponent(id)}/actions/runs/${encodeURIComponent(runId)}`); }
    catch (e) { return; }
    paintActions(id);
    clearTimeout(actionsTimer);
    if (actionRuns[key].state === 'running') {
      if (current === id) actionsTimer = setTimeout(() => pollAction(id, a, runId), 1500);
    } else {
      const r = actionRuns[key];
      toast(`«${a.title}»: ${ACTION_STATE[r.state] || r.state}.`, r.state !== 'done');
      loadActions(id);
    }
  }

  async function actionStart(id, a, confirm) {
    const key = `${id}/${a.id}`;
    delete actionAsk[key];
    try {
      const run = await api(`/api/connected/${encodeURIComponent(id)}/actions/${encodeURIComponent(a.id)}/run`,
        { method: 'POST', body: JSON.stringify({ confirm }) });
      actionRuns[key] = run;
      actionOpen[key] = true;
      paintActions(id);
      pollAction(id, a, run.id);
    } catch (e) { toast(e.message, true); paintActions(id); }
  }

  async function actionStop(id, a, runId) {
    try { await api(`/api/connected/${encodeURIComponent(id)}/actions/runs/${encodeURIComponent(runId)}/cancel`, { method: 'POST' }); }
    catch (e) { toast(e.message, true); }
    pollAction(id, a, runId);
  }

  async function actionDecide(id, a, decision) {
    try {
      const value = await api(`/api/connected/${encodeURIComponent(id)}/actions`,
        { method: 'POST', body: JSON.stringify({ action: decision, action_id: a.id }) });
      actionsCache[id] = { value };
    } catch (e) { toast(e.message, true); }
    paintActions(id);
  }

  // A pinned action starts with one button (an outward one asks first). A proposal is run once — always
  // with a question, the command is on the screen — pinned, or hidden for good («не нужно»).
  function actionRow(id, a, pinned) {
    const key = `${id}/${a.id}`;
    const run = actionRuns[key] || a.last;
    const running = run && run.state === 'running';
    const acts = [];
    const ask = () => { actionAsk[key] = true; paintActions(id); };
    if (running) {
      acts.push(el('button', { class: 'secondary small', type: 'button', 'data-act': 'stop', on: { click: () => actionStop(id, a, run.id) } }, 'Остановить'));
    } else if (actionAsk[key]) {
      const question = pinned ? 'Это действие уходит за пределы компьютера. Выполнить?'
        : a.outward ? 'Запустить один раз? Действие уходит за пределы компьютера.' : 'Запустить эту команду один раз?';
      acts.push(el('span', { class: 'tl-act-ask' }, question),
        el('button', { class: 'primary small', type: 'button', 'data-act': 'confirm', on: { click: () => actionStart(id, a, true) } },
          pinned ? 'Да, выполнить' : 'Да, запустить'),
        el('button', { class: 'secondary small', type: 'button', 'data-act': 'no', on: { click: () => { delete actionAsk[key]; paintActions(id); } } }, 'Отмена'));
    } else if (pinned) {
      acts.push(el('button', { class: 'primary small', type: 'button', 'data-act': 'run', on: { click: () => {
        if (a.outward) ask(); else actionStart(id, a, false);
      } } }, 'Выполнить'),
      el('button', { class: 'tl-run-unbind', type: 'button', 'data-act': 'revoke', title: 'Вернуть в предложенные',
        'aria-label': `Открепить действие «${a.title}»`, on: { click: () => actionDecide(id, a, 'revoke') } }, 'открепить'));
    } else {
      acts.push(el('button', { class: 'secondary small', type: 'button', 'data-act': 'once', on: { click: ask } }, 'Запустить один раз'),
        el('button', { class: 'secondary small', type: 'button', 'data-act': 'approve', title: 'Запускать отсюда одной кнопкой',
          on: { click: () => actionDecide(id, a, 'approve') } }, 'Закрепить'),
        el('button', { class: 'tl-run-unbind', type: 'button', 'data-act': 'dismiss', title: 'Больше не предлагать',
          'aria-label': `Больше не предлагать «${a.title}»`, on: { click: () => actionDecide(id, a, 'dismiss') } }, 'не нужно'));
    }
    const last = !run ? (pinned ? 'ещё не запускалось' : '')
      : `${ACTION_STATE[run.state] || run.state}${run.state === 'running' ? '' : ` ${fmtAt(run.finished_at || run.started_at)}`}`
        + (run.exit !== undefined && run.exit !== null && run.state !== 'done' ? `, код ${run.exit}` : '')
        + (run.seconds !== undefined ? `, ${run.seconds} с` : '') + (run.note ? ` — ${run.note}` : '');
    const output = run && actionRuns[key] ? actionRuns[key].output : null;
    let out = null;
    if (run && (output !== null || run.id)) {
      out = el('details', { class: 'tl-act-out' }, el('summary', {}, 'Вывод'),
        el('pre', { class: 'tl-act-pre', tabindex: '0' }, output === null ? 'Откройте, чтобы прочитать вывод…' : (output || '(программа ничего не напечатала)')));
      if (actionOpen[key]) out.open = true;
      out.addEventListener('toggle', async () => {
        actionOpen[key] = out.open;
        if (out.open && !actionRuns[key]) {
          try { actionRuns[key] = await api(`/api/connected/${encodeURIComponent(id)}/actions/runs/${encodeURIComponent(run.id)}`); paintActions(id); }
          catch (e) { toast(e.message, true); }
        }
      });
    }
    return el('li', { class: `tl-act-row${pinned ? '' : ' tl-act-offer'}`, 'data-id': a.id, 'data-state': run ? run.state : 'none' },
      el('div', { class: 'tl-act-main' },
        el('span', { class: 'tl-run-dot', 'aria-hidden': 'true' }),
        el('span', { class: 'tl-run-name' }, a.title,
          el('small', {}, el('code', {}, a.argv.join(' ')), a.cwd ? `, в папке ${a.cwd}` : '', a.outward ? ', уходит в интернет' : ', только на этом компьютере'),
          last ? el('small', { class: 'tl-act-last', role: running ? 'status' : null }, last) : null),
        el('span', { class: 'tl-run-acts' }, acts)),
      out);
  }

  let agentsOpen = false; // the technical part of the page: how the agents of the project are set up
  const actionsAll = {}; // project id -> the list of what BuildBible found is unfolded
  const checksAll = {}; // the same for the checks it found

  function actionsContent(id) {
    const cached = actionsCache[id];
    const head = el('h3', { class: 'tl-run-title' }, 'Быстрые действия');
    if (!cached) return [head, el('p', { class: 'cx-muted', role: 'status' }, 'Читаю быстрые действия…')];
    if (cached.error) return [head, el('div', { class: 'cx-warn' }, `Не удалось прочитать быстрые действия: ${cached.error}`)];
    const { approved, proposed, dismissed = [], skipped = [] } = cached.value;
    const parts = [head, el('p', { class: 'cx-muted tl-run-note' }, 'Разовые действия одной кнопкой: отправить в репозиторий, собрать, выложить. Итог каждого остаётся в журнале проекта.')];
    if (approved.length) parts.push(el('ul', { class: 'tl-act-list' }, approved.map(a => actionRow(id, a, true))));
    if (!proposed.length && !dismissed.length && !skipped.length) return parts;
    // What BuildBible found by itself stands folded: it is an offer, not the owner's work. An offer he is busy with keeps the list open.
    const busy = a => { const key = `${id}/${a.id}`, run = actionRuns[key];
      return actionAsk[key] || actionOpen[key] || (run && run.state === 'running'); };
    const box = el('details', { class: 'tl-act-found', open: !!actionsAll[id] || proposed.some(busy) },
      el('summary', {}, `BuildBible нашла в проекте готовые команды: ${proposed.length}`),
      proposed.length ? el('ul', { class: 'tl-act-list tl-act-offers' }, proposed.map(a => actionRow(id, a, false))) : null,
      dismissed.length ? el('p', { class: 'tl-cat-head' }, `Скрыты вами: ${dismissed.length}`) : null,
      dismissed.length ? el('ul', { class: 'tl-cat-list' }, dismissed.map(a => el('li', { class: 'tl-cat-row', 'data-id': a.id },
        el('span', { class: 'tl-cat-name' }, a.title, el('small', {}, el('code', {}, a.argv.join(' ')))),
        el('span', { class: 'tl-cat-state' }, el('button', { class: 'secondary small', type: 'button', 'data-act': 'restore',
          on: { click: () => actionDecide(id, a, 'restore') } }, 'Вернуть'))))) : null,
      skipped.length ? el('p', { class: 'tl-cat-head' }, `Не предложены: ${skipped.length}. Одной кнопкой их не запустить правильно`) : null,
      skipped.length ? el('ul', { class: 'tl-cat-list' }, skipped.map(x => el('li', { class: 'tl-cat-row', 'data-path': x.path },
        el('span', { class: 'tl-cat-name' }, el('code', {}, x.path), el('small', {}, x.why))))) : null);
    box.addEventListener('toggle', () => { actionsAll[id] = box.open; });
    parts.push(box);
    return parts;
  }

  // ---- Checks of the project: the commands whose result proves a piece of work (S.2) -------------------
  // /api/connected/<id>/checks. BuildBible proposes them from the project's files; the owner approves.
  // Only an approved check counts as evidence, and an agent runs only those. The same list answers the
  // setup question «which commands are the checks?» among the questions.
  const checksCache = {}; // project id -> { value: { proposed, approved } } or { error }

  async function loadChecks(id) {
    try { checksCache[id] = { value: await api(`/api/connected/${encodeURIComponent(id)}/checks`) }; }
    catch (e) { checksCache[id] = { error: e.message }; }
    paintChecks(id);
  }

  async function checkDecide(id, c, action) {
    try {
      const value = await api(`/api/connected/${encodeURIComponent(id)}/checks`,
        { method: 'POST', body: JSON.stringify({ action, check_id: c.id }) });
      const had = !!((((checksCache[id] || {}).value || {}).approved) || []).length;
      checksCache[id] = { value };
      toast(action === 'approve' ? `«${c.title}» — проверка проекта: её итог считается доказательством.`
        : `«${c.title}» больше не проверка проекта.`);
      // The first approval answers the setup question «which commands are the checks?», and taking the
      // last one back opens it again: the page is read anew so «waits for you» follows.
      if (had !== !!value.approved.length && current === id) { openProject(id, { fresh: true }); return; }
    } catch (e) { toast(e.message, true); }
    paintChecks(id);
  }

  function checkRow(id, c, approved) {
    const command = c.argv.join(' ');
    const where = [c.cwd ? `в папке ${c.cwd}` : '', c.source && c.source !== c.title ? `найдено: ${c.source}` : ''].filter(Boolean);
    return el('li', { class: 'tl-cat-row', 'data-id': c.id, 'data-approved': approved ? 'yes' : 'no' },
      el('span', { class: 'tl-cat-name' }, c.title === command ? el('code', {}, command) : c.title,
        el('small', {}, c.title === command ? '' : el('code', {}, command), c.title === command ? where.join(' · ')
          : where.map(w => ` · ${w}`).join(''))),
      el('span', { class: 'tl-cat-state' }, approved
        ? el('button', { class: 'tl-run-unbind', type: 'button', 'data-act': 'revoke', title: 'Больше не считать проверкой проекта',
          'aria-label': `Убрать проверку «${c.title}»`, on: { click: () => checkDecide(id, c, 'revoke') } }, 'убрать')
        : el('button', { class: 'secondary small', type: 'button', 'data-act': 'approve',
          on: { click: () => checkDecide(id, c, 'approve') } }, 'Одобрить')));
  }

  // ``setup``: the same lists under the setup question, where the question itself says what is asked.
  function checksLists(id, setup = false) {
    const cached = checksCache[id];
    if (!cached) return [el('p', { class: 'cx-muted', role: 'status' }, 'Читаю проверки проекта…')];
    if (cached.error) return [el('div', { class: 'cx-warn' }, `Не удалось прочитать проверки проекта: ${cached.error}`)];
    const { approved, proposed } = cached.value;
    const ok = new Set(approved.map(c => c.id));
    const rest = proposed.filter(c => !ok.has(c.id));
    const parts = [];
    if (approved.length) parts.push(el('ul', { class: 'tl-cat-list tl-chk-list' }, approved.map(c => checkRow(id, c, true))));
    else if (setup) { if (!rest.length) parts.push(el('p', { class: 'cx-muted tl-run-empty' }, 'Подходящих команд в файлах проекта BuildBible не нашла.')); }
    else parts.push(el('p', { class: 'cx-muted tl-run-empty' }, 'Пока ни одной: сделанное подтверждаете только вы сами.'));
    const found = rest.length ? el('ul', { class: 'tl-cat-list tl-chk-list' }, rest.map(c => checkRow(id, c, false))) : null;
    if (setup && found) parts.push(el('p', { class: 'tl-cat-head' }, `Найдено в файлах проекта: ${rest.length}`), found);
    else if (found) {
      const box = el('details', { class: 'tl-act-found', open: !!checksAll[id] }, el('summary', {}, `BuildBible нашла в проекте подходящие команды: ${rest.length}`), found);
      box.addEventListener('toggle', () => { checksAll[id] = box.open; });
      parts.push(box);
    }
    return parts;
  }

  // A project without Git: the owner names the files a check is tied to. It gives no access and accepts nothing.
  const evidenceScopeDrafts = {};
  const MB = 1048576;
  async function saveEvidenceScope(id, draft, action) {
    if (draft.busy) return;
    const inputs = draft.text.split(/\r?\n/).map(x => x.trim()).filter(Boolean);
    const mb = Number(draft.mb);
    if (action === 'set' && (!inputs.length || inputs.length > 64 || !Number.isInteger(mb) || mb < 1 || mb > 512)) {
      toast('Укажите от 1 до 64 файлов и объём от 1 до 512 МБ.', true); return;
    }
    draft.busy = true;
    try {
      const value = await api(`/api/connected/${encodeURIComponent(id)}/evidence-scope`, { method: 'POST',
        body: JSON.stringify({ action, confirm: true, expected_id: draft.expectedId, ...(action === 'set' ? { inputs, max_total_bytes: mb * MB } : {}) }) });
      if (checksCache[id] && checksCache[id].value) checksCache[id].value.evidence_scope = value;
      delete evidenceScopeDrafts[id];
      paintChecks(id);
    } catch (e) {
      draft.busy = false;
      toast(e.message, true);
      if (action === 'clear') delete evidenceScopeDrafts[id];
      await loadChecks(id);
      // what he typed stays beside the newer list; his next press is a decision about that one
      const now = checksCache[id] && checksCache[id].value && checksCache[id].value.evidence_scope;
      if (now && (now.id || null) !== draft.expectedId) Object.assign(draft, { expectedId: now.id || null, newer: true });
      paintChecks(id);
    }
  }
  function evidenceScopeContent(id) {
    const value = checksCache[id] && checksCache[id].value;
    const scope = value && value.evidence_scope;
    if (!scope || (scope.git && scope.status === 'not_configured')) return []; // Git already shows what has changed
    const draft = evidenceScopeDrafts[id];
    const act = (cls, name, label, run) => el.action({ class: `${cls} small`, 'data-act': name, disabled: Boolean(draft && draft.busy), on: { click: run } }, label);
    const box = el('div', { class: 'cx-composer', 'data-evidence-scope': id, 'data-scope-readonly': draft ? null : 'true' },
      el('h4', {}, 'За какими файлами следить'),
      el('p', { class: 'cx-muted' }, scope.git ? 'Обычно хватает истории Git. Этот список нужен для файлов, которых в ней нет.'
        : 'У проекта нет истории Git, поэтому BuildBible не видит, менялись ли файлы после проверки. Назовите их: сами результаты и то, чем их проверяют.'),
      el('p', { role: 'status', class: 'cx-muted', 'data-scope-status': scope.status },
        scope.status === 'configured' ? `В списке файлов: ${scope.inputs.length}, вместе не больше ${Math.round(scope.max_total_bytes / MB)} МБ.`
          : scope.status === 'needs_reapproval' ? 'Папка проекта сменилась. Составьте список заново.'
          : scope.status === 'unavailable' ? 'Список не читается. Составьте его заново.'
          : 'Списка нет: проверки проекта пока не засчитываются.'));
    if (isRemote()) { // the server takes this decision only from the computer itself
      if ((scope.inputs || []).length) box.append(el('pre', { class: 'tl-act-pre' }, scope.inputs.join('\n')));
      box.append(el('p', { class: 'cx-muted' }, 'Изменить список можно только на компьютере, где работает Студия.'));
      return [box];
    }
    if (!draft) {
      const edit = clear => { evidenceScopeDrafts[id] = { text: clear ? '' : (scope.inputs || []).join('\n'), mb: String((scope.max_total_bytes || 128 * MB) / MB), expectedId: scope.id || null, busy: false }; };
      if ((scope.inputs || []).length) box.append(el('pre', { class: 'tl-act-pre' }, scope.inputs.join('\n')));
      box.append(act('secondary', 'scope-edit', scope.status === 'configured' ? 'Изменить список' : 'Составить список', () => { edit(); paintChecks(id); }));
      if (scope.id) box.append(act('secondary', 'scope-clear', 'Больше не следить', () => { edit(true); void saveEvidenceScope(id, evidenceScopeDrafts[id], 'clear'); }));
      return [box];
    }
    const area = el('textarea', { rows: 4, maxlength: '33000', 'aria-label': 'Файлы, за которыми следить', 'data-scope-inputs': 'true', placeholder: 'models/model.blend\nchecks/verify.py' });
    area.value = draft.text;
    area.addEventListener('input', () => { draft.text = area.value; });
    const budget = el('input', { type: 'number', min: '1', max: '512', step: '1', 'aria-label': 'Вместе не больше, МБ', 'data-scope-budget': 'true' });
    budget.value = draft.mb;
    budget.addEventListener('input', () => { draft.mb = budget.value; });
    if (draft.newer) box.append(el('p', { class: 'cx-warn' }, 'Пока вы правили, список изменили. Сохраните свой, и он заменит этот:'),
      el('pre', { class: 'tl-act-pre' }, (scope.inputs || []).join('\n') || 'пусто'));
    box.append(el('p', { class: 'cx-muted' }, 'По одному файлу на строку, путь от папки проекта. Папки и звёздочки не подойдут.'), area,
      el('label', {}, 'Вместе не больше, МБ ', budget),
      act('primary', 'scope-save', 'Сохранить список', () => void saveEvidenceScope(id, draft, 'set')),
      act('secondary', 'scope-cancel', 'Отмена', () => { delete evidenceScopeDrafts[id]; paintChecks(id); }));
    return [box];
  }

  function checksContent(id) {
    return [el('h3', { class: 'tl-run-title' }, 'Проверки проекта'),
      el('p', { class: 'cx-muted tl-run-note' }, 'Тесты и проверки, по которым BuildBible считает задачу сделанной. Агенты запускают только те, что вы одобрили.'),
      ...checksLists(id), ...evidenceScopeContent(id)];
  }

  function paintChecks(id) {
    if (current !== id) return;
    document.querySelectorAll('#pj-panel-tools .tl-chk').forEach(host => host.replaceChildren(...checksContent(id)));
    document.querySelectorAll('.qs-card .pj-chk').forEach(host => host.replaceChildren(...checksLists(id, true)));
    const tab = document.getElementById('pj-tab-tools');
    if (tab) paintToolsTab(tab, id);
  }

  async function loadActions(id) {
    try { actionsCache[id] = { value: await api(`/api/connected/${encodeURIComponent(id)}/actions`) }; }
    catch (e) { actionsCache[id] = { error: e.message }; }
    paintActions(id);
    const cached = actionsCache[id];
    // A run that is still going (started before this page was opened) is followed to its end.
    const going = cached.value && [...cached.value.approved, ...cached.value.proposed].find(a => a.last && a.last.state === 'running');
    if (going && current === id) { clearTimeout(actionsTimer); actionsTimer = setTimeout(() => pollAction(id, going, going.last.id), 1200); }
  }

  // A result that waits for the owner's word. Work that was called off or has two holders is settled first.
  const awaits = w => !!(journalHealthy && w && w.result && !w.decision && !(w.claim && ['cancelled', 'conflict'].includes(w.claim.status)));
  // Who may be named as the next one: the agents this project's journal knows.
  const agentNames = () => [...new Set(eventsNow.map(e => String(e.by || '')).filter(by => by.startsWith('agent:')).map(by => by.slice(6)))].sort();

  // The answer to a task and his word on it (task-answer.js). The decided task stays in sight until another filter is chosen.
  async function decideTask(task, body) {
    const projectId = current;
    const made = await post(`/api/connected/${encodeURIComponent(projectId)}/tasks/decide`, { task, ...body });
    const st = listState('tasks', projectId);
    st.keep = new Set([...(st.keep || []), task]);
    st.sel = task;
    if (made.note) toast(made.note, true);
    if (current === projectId) await openProject(projectId);
  }

  // ---- The project page in sections: Путь · Задачи · Вопросы · Решения · Идеи · Документы ------
  // Every section is in the page at once and only shown or hidden, so a half-written answer survives
  // a switch. The chosen section is remembered per project; filters, search and the open row too.
  const pages = {}; // project id -> { tab, lists: { key: { chip, q, sel } } }
  // Registers can take seconds to read in a big project, so the page never waits for them: it is drawn
  // at once and redrawn when they arrive. Value: the view; null when the server has none; { error }.
  const regCache = {}; // project id -> { value, stale }
  const regLoading = {}; // project id -> true while a read is under way
  let lastData = null; // { id, data } of the page on screen
  let eventsNow = [];
  const tabKey = id => `bb.project.part.${id}`; // a new name: the tabs remembered before «Сейчас» would hide it

  function pageState(id) {
    if (!pages[id]) {
      let tab = null;
      const place = window.BBPlace && window.BBPlace.initial;
      if (place && place.kind === 'project' && place.projectId === id && place.tab) {
        tab = place.tab;
        try { window.localStorage.setItem(tabKey(id), tab); } catch (e) { /* only this visit */ } // the address may be cleared later (book.js)
      } else try { tab = window.localStorage.getItem(tabKey(id)); } catch (e) { tab = null; }
      pages[id] = { tab: tab || 'now', lists: {} };
    }
    return pages[id];
  }

  function listState(key, id) {
    const p = pageState(id || current);
    return p.lists[key] || (p.lists[key] = { chip: null, q: '', sel: null });
  }

  async function readRegisters(id) {
    try {
      const res = await fetch(`/api/connected/${encodeURIComponent(id)}/registers`);
      if (res.ok) return await res.json();
      if (res.status === 404) return null;
      const body = await res.json().catch(() => ({}));
      return { error: typeof body.detail === 'string' ? body.detail : (res.statusText || 'ошибка') };
    } catch (e) { return { error: e.message }; }
  }

  // Text a person typed and has not saved. A form that reads as it was opened is not such a text, nor is one being sent.
  const TEXT_FIELDS = 'textarea, input:not([type]), input[type="text"], input[type="url"]';
  const oneEnd = s => s.replace(/\r\n?/g, '\n');
  const typedIn = form => !form.dataset.sent && (!!form.dataset.marked || [...form.querySelectorAll(TEXT_FIELDS)].some(f => oneEnd(f.value).trim() !== oneEnd(f.defaultValue).trim()));
  const unsaved = node => !!node && [...(node.matches('.cx-composer') ? [node] : []), ...node.querySelectorAll('.cx-composer')].some(typedIn);

  // The owner may be typing, setting up an agent or walking the wizard: the fresh view waits until the page is quiet.
  function pageBusy() {
    const detail = document.getElementById('cx-detail');
    if (!detail) return false;
    const active = document.activeElement;
    if (active && detail.contains(active) && /^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName)) return true;
    // An open menu is being read: drawn anew, it would vanish from under the hand.
    if (detail.querySelector('.tb-more-wrap > [aria-expanded="true"]')) return true;
    // A form with typed text always counts; an empty one only where the owner sees it and opened it. The standing
    // empty «Новое поручение» form of the «Агенты» tab and the decision under an answer do not: with them a project never
    // got its questions drawn.
    return [...detail.querySelectorAll('.cx-composer:not([data-scope-readonly]), .cx-agent-setup, .wz')]
      .some(form => typedIn(form) || (!form.closest('[hidden]') && !form.closest('.ag-new') && !form.matches('.ta-decide')));
  }

  function redrawWhenQuiet(id) {
    if (current !== id || !lastData || lastData.id !== id) return;
    if (pageBusy()) { setTimeout(() => redrawWhenQuiet(id), 1500); return; }
    render(lastData.data, regCache[id].value);
  }

  // The same with what the project's page reads itself. A write of the owner's own redraws at once (openProject).
  let quietTimer = 0;
  function refreshProjectWhenQuiet(id) {
    clearTimeout(quietTimer);
    const view = document.getElementById('view-connected');
    if (current !== id || !projectMode || !view || !view.classList.contains('active')) return;
    if (pageBusy()) { quietTimer = setTimeout(() => refreshProjectWhenQuiet(id), 1200); return; }
    openProject(id, { fresh: true, preserveDraft: true });
  }

  // A part of the page is drawn anew while the person may already be typing in it: the field keeps the caret.
  function keepingFocus(draw) {
    const field = document.activeElement, row = field && field.closest ? field.closest('.pj-row') : null;
    const at = row && { list: row.closest('.pj-list').dataset.list, id: row.dataset.id, tick: field.matches('.pj-tick') };
    draw();
    if (field && field !== document.body && field.isConnected) { field.focus({ preventScroll: true }); return; }
    const again = at && [...document.querySelectorAll(`.pj-list[data-list="${at.list}"] .pj-row`)].find(r => r.dataset.id === at.id);
    const go = again && again.querySelector(at.tick ? '.pj-tick' : '.pj-row-open');
    if (go) go.focus({ preventScroll: true });
  }

  async function refreshRegisters(id) {
    if (regLoading[id]) return;
    regLoading[id] = true;
    const value = await readRegisters(id);
    delete regLoading[id];
    const before = regCache[id];
    regCache[id] = { value };
    if (!before || JSON.stringify(before.value) !== JSON.stringify(value)) redrawWhenQuiet(id);
  }

  const fmtWhen = s => (/^\d{4}-\d{2}-\d{2}T/.test(s || '') ? fmtAt(s) : (s || ''));
  const baseName = p => (p || '').split(/[\\/]/).filter(Boolean).pop() || '';
  const compact = (...parts) => parts.filter(x => x !== null && x !== undefined && x !== false && x !== '');

  function chipOf([text, cls], title) {
    return el('span', { class: `task-badge ${cls}`, title: title || null }, text);
  }

  // A list with filter chips and search. On a wide screen the chosen row opens in a pane on the
  // right; on a narrow one it opens under the row. The detail is one element in both cases.
  function listView(cfg) {
    const st = listState(cfg.key);
    const chips = cfg.chips.map(c => ({ ...c, n: c.test ? cfg.items.filter(c.test).length : cfg.items.length }))
      .filter(c => c.always || !c.test || c.n);
    if (!chips.some(c => c.id === st.chip)) st.chip = chips.some(c => c.id === cfg.start) ? cfg.start : chips[0].id;
    const rows = el('ol', { class: 'pj-rows', 'aria-label': cfg.label });
    const pane = el('div', { class: 'pj-pane', hidden: true });
    const split = el('div', { class: 'pj-split' }, rows, pane);
    const empty = el('p', { class: 'cx-muted pj-empty', hidden: true });
    let wide = !!st.wide; // as it was before the redraw: the detail does not jump from under the row to the side
    split.classList.toggle('is-split', wide);
    let held = { id: null, node: null }; // the open detail is kept while filters change, so a draft survives
    // Another row, a redraw of the list or of the page: what is typed in a detail waits for its row, what is typed in
    // the form above the list goes over to the new list.
    if (st.leave) st.leave();
    const drafts = st.drafts || (st.drafts = new Map());
    const setAside = () => { if (held.id !== null && unsaved(held.node)) drafts.set(held.id, held.node); };
    const chipBar = el('div', { class: 'pj-chips', role: 'group', 'aria-label': 'Показать' }, ...chips.map(c =>
      el.action({ class: 'pj-chip' + (c.signal && c.n ? ' is-signal' : ''), 'data-chip': c.id,
        'aria-pressed': String(st.chip === c.id), title: c.hint || null,
        on: { click: () => { st.chip = c.id; st.keep = null; sync(); } } },
      el('span', {}, c.label), el('span', { class: 'pj-chip-n' }, String(c.n)))));
    const search = el.search({ class: 'pj-search', placeholder: cfg.find, 'aria-label': cfg.find,
      maxlength: '200', on: { input: () => { st.q = search.value; draw(); } } });
    search.value = st.q;
    const visible = () => {
      const chip = chips.find(c => c.id === st.chip);
      const q = st.q.trim().toLowerCase();
      return cfg.items.filter(it => (!chip || !chip.test || chip.test(it) || (st.keep && st.keep.has(cfg.id(it)))) && (!q || cfg.text(it).toLowerCase().includes(q)));
    };
    function detailFor(it) {
      const id = cfg.id(it);
      if (held.id !== id) {
        setAside();
        const draft = drafts.get(id);
        held = { id, node: draft && (!cfg.fits || cfg.fits(draft, it)) ? draft : cfg.detail(it, draft) };
        drafts.delete(id);
      }
      return held.node;
    }
    function select(it, then) {
      const id = cfg.id(it);
      st.sel = st.sel === id && !wide && !then ? null : id;
      draw();
      if (st.sel && then) then(held.node);
      if (st.sel && !wide && held.node) held.node.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
    function draw() {
      const list = visible();
      if (wide && list.length && !list.some(it => cfg.id(it) === st.sel)) st.sel = cfg.id(list[0]);
      rows.replaceChildren();
      let picked = null;
      let group;
      list.forEach(it => {
        const id = cfg.id(it), on = id === st.sel;
        const g = cfg.group ? cfg.group(it) : null;
        if (g && g !== group) {
          const note = cfg.groupNote ? cfg.groupNote(g) : null, info = cfg.groupInfo ? cfg.groupInfo(g) : null;
          rows.appendChild(el('li', { class: 'pj-group' }, el('span', { class: 'pj-group-name' }, g),
            info ? el('span', { class: 'pj-group-info' }, info) : null, note ? el('span', { class: 'pj-group-note' }, note) : null));
        }
        group = g;
        const r = cfg.row(it);
        const act = r.action ? el('div', { class: 'pj-row-act' + (r.action.quiet ? ' is-quiet' : '') },
          el.action({ class: r.action.primary ? 'primary' : 'secondary', title: r.action.hint || null,
            on: { click: ev => r.action.run(ev.currentTarget, then => select(it, then)) } }, r.action.label)) : null;
        rows.appendChild(el('li', { class: 'pj-row' + (on ? ' is-picked' : '') + (r.mark ? ` is-${r.mark}` : '') + (r.over ? ' is-over' : '') + (r.foot ? ' has-foot' : ''), 'data-id': id },
          r.tick ? el.action({ class: 'pj-tick', role: 'checkbox', 'aria-checked': String(r.tick.on), 'aria-label': r.tick.label, title: r.tick.label,
            on: { click: ev => r.tick.run(ev.currentTarget) } }) : null,
          el.action({ class: 'pj-row-open', 'aria-expanded': String(on),
            on: { click: () => select(it) } },
          r.head ? el('span', { class: 'pj-row-head' }, r.head) : null,
          el('span', { class: 'pj-row-title' }, r.title),
          r.chip || r.meta || drafts.has(id) ? el('span', { class: 'pj-row-meta' }, ...compact(drafts.has(id) ? chipOf(['есть несохранённый текст', 'review']) : null, r.chip ? chipOf(r.chip, r.chipTitle) : null,
            r.meta ? el('span', { class: 'pj-row-meta-text' }, r.meta) : null)) : null, r.foot || null),
          act));
        if (on) {
          picked = detailFor(it);
          if (!wide) rows.appendChild(el('li', { class: 'pj-inline' }, picked));
        }
      });
      pane.replaceChildren(...(wide && picked ? [picked] : []));
      pane.hidden = !wide || !picked;
      empty.hidden = list.length > 0 || !!cfg.emptyNode;
      empty.textContent = st.q.trim() ? 'По этим словам ничего не нашлось.' : cfg.empty;
    }
    function sync() {
      chipBar.querySelectorAll('.pj-chip').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.chip === st.chip)));
      search.value = st.q;
      draw();
    }
    if (window.ResizeObserver) {
      let attached = false;
      const watch = new ResizeObserver(() => {
        if (!split.isConnected) { if (attached) watch.disconnect(); return; } // the page was redrawn
        attached = true;
        const width = split.clientWidth;
        if (!width) return; // the section is hidden
        const next = width >= (cfg.splitAt || 940);
        if (next !== wide) { st.wide = wide = next; split.classList.toggle('is-split', wide); draw(); }
      });
      watch.observe(split);
    }
    draw();
    const node = el('div', { class: 'pj-list', 'data-list': cfg.key },
      el('div', { class: 'pj-toolbar' }, cfg.items.length ? chipBar : null, el('div', { class: 'pj-tools' }, search, ...(cfg.tools || []))),
      ...(cfg.extra || []), empty, cfg.emptyNode || null, split);
    const above = node.querySelector(':scope > .pj-new');
    if (above && st.above) above.append(...st.above);
    st.above = null;
    st.leave = () => {
      setAside();
      st.above = above && unsaved(above) ? [...above.children] : null;
      st.leave = null;
    };
    return { node, sync };
  }

  // ---- Tasks ------------------------------------------------------------------------------------
  // The whole list of the project's file with what is done (V-161): a task is read whole, ticked off, edited, given to
  // an agent or taken by the owner. The list comes from /lists/tasks; an older server gives only the open ones.
  const CLOSED = ['done', 'accepted', 'cancelled'];

  // Where a task stands for the owner. Mirrors route.js: after "Вернуть" the work is open again,
  // so a task the owner took is theirs to hand in once more.
  function taskLook(item) {
    const w = workByTask[item.id];
    const claim = w && w.claim, identityConflict = !!item.identity_requires_owner, sure = journalHealthy && !identityConflict;
    const done = item.status === 'done' || !!item.done;
    // An answer is handed in, or an agent only wrote in the list that the task waits for the owner (``said``).
    const handed = !!(sure && awaits(w)), said = !!(sure && !handed && !done && !item.cancelled && item.said && !item.said.decision), pending = handed || said;
    const attempts = window.BBAnswer ? window.BBAnswer.attemptsOf(item, w) : [], word = pending || !w ? null : w.word; // what he said last, while it still holds
    const accepted = !!word && word.kind === 'accept', returned = !!word && word.kind === 'return';
    const mine = !!(sure && w && w.agent === 'owner' && !accepted && !pending && !done);
    const state = !sure || (claim && claim.status === 'conflict') ? 'blocked' : pending ? 'review' : done ? 'done' : item.cancelled ? 'cancelled' : accepted ? 'accepted' : mine ? 'mine' : returned ? 'returned'
      : (w && w.agent) || item.status === 'in_progress' ? 'work' : item.status === 'blocked' ? 'blocked' : 'todo';
    const closed = CLOSED.includes(state), free = sure && !closed && !pending && state !== 'blocked';
    return { w, pending, said, accepted, returned, mine, state, closed, identityConflict, tries: attempts.length,
      waits: pending || !!(item.asked && !closed), begun: ['work', 'mine', 'returned', 'review', 'accepted'].includes(state),
      quiet: window.BBAnswer && ['work', 'returned'].includes(state) ? window.BBAnswer.silence(item.touched, item.watched) : null,
      // while it is not known whether a result waits for him, a tick would pass it by
      canTick: sure || !(w && (w.agent || w.result)),
      canTake: free && !mine && (!claim || !window.BBClaims || window.BBClaims.canTake(claim)), // held by nobody
      canGive: free && !mine, // another agent's task is refused by the server with its name, the same agent goes on
      canFree: free && !!(w && w.agent) };
  }

  let openQuestion = () => {}; // the open page shows this question on its tab
  function taskChip(t) {
    const s = t.look, raw = t.raw_status;
    if (s.identityConflict) return ['сверить код задачи', 'blocked'];
    if (s.w && s.w.claim && s.w.claim.status === 'conflict') return ['двое исполнителей', 'blocked'];
    if (t.asked && !s.pending && !s.closed) return ['ждёт вашего ответа', 'review'];
    switch (s.state) {
      case 'review': return [s.said ? 'ждёт вашего слова' : 'ждёт вашей приёмки', 'review'];
      case 'done': return ['сделана', 'done'];
      case 'accepted': return ['принята', 'done'];
      case 'cancelled': return ['отменена', 'backlog'];
      case 'mine': return [s.returned ? 'возвращена, делаете вы' : 'делаете вы', 'in_progress'];
      case 'returned': return ['возвращена на доработку', 'blocked'];
      case 'work': return [raw || (s.w && s.w.agent ? `у агента ${s.w.agent}` : 'в работе'), 'in_progress'];
      case 'blocked': return [raw || 'ждёт', 'blocked'];
      default: return [raw || 'не начата', 'backlog'];
    }
  }

  const OWN_GROUP = 'Добавлены вами', WAIT_GROUP = 'Ждут вас';
  function taskList(data) {
    const q = data.brief.queue, all = data.task_list;
    const path = q ? (q.display_path || q.path) : null;
    // An agent that works on the task has asked the owner: until he answers, the task waits for him.
    const asked = Object.fromEntries(((data.attention || {}).items || []).filter(i => i.kind === 'agent_question' && i.about).map(i => [i.about, i]));
    const list = (all ? all.own : data.owner_tasks || []).map(t => {
      const [title, ...rest] = t.text.split('\n');
      return { ...t, title, detail: rest.join('\n').trim(), full: t.text, status: 'open', origin: 'owner' };
    }).reverse();
    (all ? all.items : q && !q.unreadable ? q.items : []).forEach(i => list.push({ ...i, origin: 'queue', path, watched: (all || {}).watched_since }));
    const known = new Set(list.map(i => i.id));
    // Route stages are work targets too ("stage.<direction>.<stage>"); they live in the path block.
    const unclear = new Set((q && q.identity_conflicts) || []);
    Object.entries(workByTask).filter(([id, w]) => !known.has(id) && !/^stage\./.test(id)
      && (w.agent || (w.result && !w.decision) || (w.claim && w.claim.status === 'conflict') || unclear.has(id)))
      .forEach(([id]) => list.push({ id, title: `Задача ${id}: в файле задач её больше нет`, status: 'open', origin: 'orphan', identity_requires_owner: unclear.has(id) }));
    // What waits for him stands first: an answer that was handed in, then what the list says, with pictures before words.
    const order = t => (!t.look.waits ? 9 : t.asked ? 0 : !t.look.said ? 1 : t.said.shows.length ? 2 : 3);
    return list.map(i => { const t = { ...i, asked: asked[i.id] || null }; return { ...t, look: taskLook(t) }; })
      .map((t, n) => [t, n]).sort((a, b) => order(a[0]) - order(b[0]) || a[1] - b[1]).map(([t]) => t);
  }

  const TASK_CHIPS = [
    { id: 'review', label: 'Ждут меня', signal: true, hint: 'Агент ответил или ждёт вашего слова', test: t => t.look.waits },
    { id: 'open', label: 'Открытые', always: true, test: t => !t.look.closed },
    { id: 'mine', label: 'Делаю я', test: t => t.look.state === 'mine' },
    { id: 'work', label: 'В работе', test: t => t.look.state === 'work' || t.look.state === 'returned' },
    { id: 'todo', label: 'Новые', test: t => t.look.state === 'todo' },
    { id: 'blocked', label: 'Стоят', hint: 'Ждут чего-то другого или заблокированы', test: t => t.look.state === 'blocked' },
    { id: 'done', label: 'Сделаны', test: t => ['done', 'accepted'].includes(t.look.state) },
    { id: 'cancelled', label: 'Отменены', test: t => t.look.state === 'cancelled' },
    { id: 'all', label: 'Все' },
  ];

  async function takeTask(taskId, button) {
    const projectId = current;
    button.disabled = true;
    try {
      await api(`/api/connected/${encodeURIComponent(projectId)}/manual-work`, {
        method: 'POST', body: JSON.stringify({ action: 'take', task: taskId, text: 'Взял задачу для самостоятельной работы' }),
      });
      listState('tasks', projectId).sel = taskId;
      if (current === projectId) await openProject(projectId);
    } catch (e) { toast(e.message, true); button.disabled = false; }
  }

  const listPath = (tail, projectId = current) => `/api/connected/${encodeURIComponent(projectId)}/lists/${tail}`;
  const post = (path, body, method = 'POST') => api(path, { method, body: JSON.stringify(body) });

  // The list is read anew after an edit or a tick; the rest of the page — when the section is left (setTab).
  let redrawTasks = () => {}, redrawRegister = () => {}, movedOn = () => {};
  async function reloadTasks(pick) {
    const projectId = current;
    movedOn('tasks');
    const fresh = await api(listPath('tasks'));
    if (current !== projectId || !lastData || lastData.id !== projectId) return;
    lastData.data.task_list = fresh;
    const chosen = pick && fresh.items.find(pick);
    if (chosen) listState('tasks').sel = chosen.id;
    redrawTasks();
  }

  // Done, or back on the list: a mark in the project's file, or in the journal for a task the owner wrote here. The
  // ticked row stays where it was until another filter is chosen, so a wrong tick is taken back beside it.
  async function markTask(t, status, button) {
    const byTick = !!button && button.matches('.pj-tick');
    if (button) button.disabled = true; // a disabled button lets the keyboard go: it is given back below
    try {
      await post(listPath('tasks/status'), { task: t.id, status });
      const st = listState('tasks');
      st.keep = new Set([...(st.keep || []), t.id]);
      const held = t.look.w && t.look.w.agent;
      if (status === 'open' && held) await openProject(current); // who holds the task is part of the page
      else await reloadTasks();
      const again = byTick && document.activeElement === document.body && [...document.querySelectorAll('.pj-list[data-list="tasks"] .pj-row')].find(r => r.dataset.id === t.id);
      if (again) again.querySelector('.pj-tick').focus({ preventScroll: true });
    } catch (e) { toast(e.message, true); if (button) button.disabled = false; }
  }

  function historyOf(target, aliases = []) {
    const ids = new Set([target, ...aliases]);
    const mine = eventsNow.filter(e => ids.has(e.target));
    if (!mine.length) return null;
    return el('details', { class: 'pj-history' }, el('summary', {}, `Что с ней было: ${mine.length}`),
      ...mine.slice().reverse().map(e => el('div', { class: 'pj-history-item' },
        el('div', { class: 'cx-muted' }, `${fmtAt(e.at)}, ${e.evidence_kind === 'manual' ? 'ручная проверка' : kindLabel(e.kind)}${e.by === 'owner' ? ', вы' : ''}`),
        el('div', { class: 'cx-text' }, e.text),
        Object.keys(e.acks || {}).length ? el('div', { class: 'cx-muted' }, Object.entries(e.acks).map(([a, s]) => `${a}: ${ACK[s] || s}`).join(', ')) : null)));
  }

  const act = (label, cls, title, run) => el('button', { class: cls, type: 'button', title: title || null, on: { click: run } }, label);

  // What he asked for: whole while there is nothing else to look at, short above the answer.
  function request(node, answered) {
    if (!answered) return node;
    const more = act('Показать целиком', 'link', null, () => { box.classList.remove('is-short'); more.remove(); });
    more.hidden = true;
    const box = el('div', { class: 'ta-ask is-short' }, node);
    new ResizeObserver(() => { if (more.isConnected) more.hidden = !box.classList.contains('is-short') || box.scrollHeight <= box.clientHeight + 4; }).observe(node);
    return el('div', { class: 'ta-asked' }, box, more);
  }

  // An answer changed while he looked at it or wrote about it: ``draft`` is the detail he wrote in, ``turned`` says why.
  let turned = null;
  const answerFits = (node, t) => ((node.querySelector('.ta') || { dataset: {} }).dataset.answer || '') === (window.BBAnswer ? window.BBAnswer.lastOf(t, t.look.w).key : '');
  function taskDetail(t, draft) {
    const s = t.look, projectId = current;
    const acts = el('div', { class: 'pj-detail-acts' });
    const words = draft && window.BBAnswer ? window.BBAnswer.wordsOf(draft) : '', why = turned && turned.task === t.id ? turned.why : words ? 'Пока вы писали, ответ изменился.' : '';
    if (why) turned = null;
    const book = window.BBBook && t.origin !== 'orphan' ? window.BBBook.item({ projectId, of: 'task', id: t.id, title: t.title, text: t.detail,
      own: t.origin === 'owner', full: t.full, saved: now => reloadTasks(now ? i => i.line === now.line : null).catch(e => toast(e.message, true)) }) : null;
    const tick = (label, cls, status, title) => act(label, cls, title, ev => markTask(t, status, ev.currentTarget));
    const file = t.origin === 'queue' ? ` Отметка встанет в ${t.path}` : '';
    const main = [];
    if (s.state === 'done' || s.state === 'cancelled') main.push(tick('Вернуть в список', 'secondary', 'open', 'Задача снова станет открытой'));
    else if (s.state === 'accepted') main.push(tick('Отметить сделанной', 'primary', 'done', `Вы приняли результат, а в списке задача ещё открыта.${file}`));
    else if (t.origin === 'orphan') { /* nothing to tick: the way out is «Снять с агента» below */ }
    else if (!s.pending) {
      if (s.canTick) main.push(tick('Готово', 'primary', 'done', `Задача сделана.${file}`));
      if (s.canTake) main.push(act('Делаю сам', 'secondary', 'Отметить, что задачу делаете вы: агенты её не возьмут', ev => takeTask(t.id, ev.currentTarget)));
      if (s.canGive && window.BBRuns) main.push(window.BBRuns.assignButton({ projectId, kind: 'task', item: t.id, title: t.title }, { host: acts }));
    }
    if (book) main.push(...book.acts);
    acts.appendChild(el('div', { class: 'cx-actions' }, ...main));
    const small = (label, title, run) => act(label, 'secondary small', title, run);
    acts.appendChild(el('div', { class: 'pj-more' }, ...compact(
      s.mine ? small('Сдать с описанием', 'Записать, что сделано и где результат', () => manualComposer(acts, t.id, 'result')) : null,
      s.mine ? small('Записать проверку', 'Что вы проверили лично и что увидели', () => manualComposer(acts, t.id, 'evidence')) : null,
      s.canFree ? small(s.mine ? 'Не делаю' : 'Снять с агента', s.mine ? 'Задача вернётся в список, её сможет взять другой'
        : 'Задача вернётся в список. То, что прежний агент ещё допишет, к вам уже не придёт: сначала остановите его, если он работает', ev => markTask(t, 'open', ev.currentTarget)) : null,
      small('Примечание', 'Записать примечание: его увидит агент', () => composer(acts, {
        placeholder: 'Примечание по этой задаче', button: 'Сохранить примечание', onSend: text => sendEvent('note', t.id, text) })),
      s.closed || s.pending ? null : small('Отменить задачу', 'Задача уйдёт из открытых; вернуть её можно', () => composer(acts, {
        placeholder: 'Почему отменяем', button: 'Отменить задачу', onSend: text => sendEvent('cancel', t.id, text) })))));
    if (draft) acts.append(...[...draft.querySelectorAll('.pj-detail-acts > .cx-composer')].filter(typedIn));
    return el('article', { class: 'pj-detail cx-task', 'data-task-id': t.id, 'aria-label': 'Задача' },
      ...compact(el('div', { class: 'pj-detail-head' }, chipOf(taskChip(t)), el('span', { class: 'cx-muted' },
        t.origin === 'owner' ? `добавлена вами${t.at ? ` ${fmtAt(t.at)}` : ''}` : t.section || '')),
        s.begun && window.BBAnswer ? window.BBAnswer.steps(s.state, s.quiet) : null,
        t.asked ? el('div', { class: 'pj-task-asked' }, el('p', {}, `${t.asked.agent || 'Агент'} спрашивает: ${t.asked.question.title}`),
          el('button', { class: 'primary', type: 'button', on: { click: () => openQuestion(t.asked.target) } }, 'Ответить')) : null,
        request(book ? book.node : el('h4', { class: 'pj-detail-title' }, t.title), !!s.tries),
        t.origin === 'orphan' && s.canFree ? el('p', { class: 'cx-muted' }, s.mine ? 'Задачу убрали из файла, а она числится за вами. Не нужна — нажмите «Не делаю», и она исчезнет отсюда.'
          : 'Задачу убрали из файла, а она числится за агентом. Не нужна — остановите его и снимите её с него, и она исчезнет отсюда.') : null,
        s.identityConflict ? el('p', { class: 'cx-warn', 'data-identity-conflict': 'true' }, 'У этой задачи в списке и в журнале разные коды, и непонятно, какая запись верная. Поправьте список задач: пока код двоится, работу по ней взять нельзя.') : null,
        !journalHealthy ? el('p', { class: 'cx-warn' }, 'Журнал проекта прочитан не весь. Пока его не починят, взять, сдать и принять работу нельзя.') : null,
        window.BBAnswer ? window.BBAnswer.render({ projectId, openFile: f => viewFile(projectId, f.root || 'product', f.path), decide: body => decideTask(t.id, body),
          stale: async text => { turned = { task: t.id, why: text }; if (current === projectId) await openProject(projectId); } },
          { words, why, task: t, work: s.w, may: journalHealthy && !s.identityConflict && (s.pending || !s.closed || s.accepted), file: t.origin === 'orphan' || t.status === 'done' || t.done ? null : t.path || '' }) : null,
        window.BBClaims ? window.BBClaims.render({ el, api, toast, projectId, task: t.id, claim: s.w && s.w.claim, agents: agentNames(),
          canFree: s.canFree, allowActions: journalHealthy && !s.identityConflict, reload: () => (current === projectId ? openProject(projectId) : undefined) }) : null, acts,
        window.BBStageWork && t.origin !== 'orphan' && !s.closed && journalHealthy && !s.identityConflict ? window.BBStageWork.picker({ projectId, taskId: t.id, load: () => window.BBRoute.load(projectId),
          onSaved: () => window.BBRoute.moved(projectId), fail: text => toast(text, true) }) : null,
        historyOf(t.id, t.queue_aliases)));
  }

  function taskRow(t) {
    const s = t.look;
    const st = listState('tasks');
    const quietState = s.state === 'done' || (s.state === 'todo' && !t.raw_status && !t.asked);
    let action = null;
    if (s.closed && st.keep && st.keep.has(t.id)) {
      action = { label: 'Вернуть', hint: 'Снять отметку', run: b => markTask(t, 'open', b) };
    }
    const tick = s.pending || t.origin === 'orphan' || !s.canTick ? null : { on: s.state === 'done', label: s.state === 'done' ? 'Сделана. Снять отметку' : 'Отметить сделанной',
      run: b => markTask(t, s.state === 'done' ? 'open' : 'done', b) };
    const row = { title: t.title, action, tick, over: s.closed, mark: s.waits ? 'signal' : null }, chip = quietState ? null : taskChip(t);
    if (!s.begun || !window.BBAnswer) return { ...row, chip, meta: s.w && s.w.agent && s.w.agent !== 'owner' && t.raw_status ? `агент ${s.w.agent}` : null };
    // A task that has moved says how far it is, who holds it and when it was last heard of.
    const heard = s.quiet >= window.BBAnswer.QUIET ? `вестей нет ${s.quiet} ${plural(s.quiet, 'день', 'дня', 'дней')}` : t.touched ? fmtAt(t.touched) : null;
    const said = s.state === 'work' && chip[0].toLowerCase() === 'в работе'; // the lit step says the same
    const head = [said ? null : chipOf(chip), s.tries > 1 ? el('span', { class: 'ta-try' }, `Попытка ${s.tries}`) : null].filter(Boolean);
    return { ...row, head: head.length ? head : null,
      meta: compact(s.w && s.w.agent && s.w.agent !== 'owner' ? s.w.agent : null, heard).join(', ') || null, foot: window.BBAnswer.steps(s.state, s.quiet) };
  }

  // How far the list has come, and the file it is written in.
  function taskProgress(tasks, q, host) {
    const counted = tasks.filter(t => t.look.state !== 'cancelled' && t.origin !== 'orphan');
    const done = counted.filter(t => t.look.closed).length, work = counted.filter(t => ['work', 'mine', 'returned', 'review'].includes(t.look.state)).length;
    const share = counted.length ? Math.round((done / counted.length) * 100) : 0;
    const path = q && (q.display_path || q.path);
    const file = el('div', { class: 'pj-progress-file' }, ...compact(
      path ? act(path, 'link', 'Открыть файл задач в документах', () => window.BBBook.open(current, q.source_id || 'product', q.path)) : null,
      act(q ? 'Сменить файл задач' : 'Указать файл задач', 'link', null, () => queueChooser(host))));
    if (!counted.length) return el('div', { class: 'pj-progress' }, file);
    return el('div', { class: 'pj-progress' },
      el('b', {}, `Сделано ${done} из ${counted.length}`), work ? el('span', { class: 'cx-muted' }, `начато ${work}`) : null,
      el('div', { class: 'pj-bar', role: 'img', 'aria-label': `Сделано ${share} %` }, el('i', { class: 'is-done', style: `width:${(done / counted.length) * 100}%` }),
        el('i', { class: 'is-work', style: `width:${(work / counted.length) * 100}%` })), file);
  }

  function tasksPanel(data, tasks) {
    const q = data.brief.queue;
    const newHost = el('div', { class: 'pj-new' });
    const groups = {};
    const placeOf = t => (t.origin === 'owner' ? OWN_GROUP : t.origin === 'orphan' ? 'Нет в файле задач' : t.section || null);
    const groupOf = t => (t.look.waits ? WAIT_GROUP : placeOf(t));
    tasks.filter(t => t.look.state !== 'cancelled').forEach(t => { const g = groups[placeOf(t)] || (groups[placeOf(t)] = [0, 0]); g[0] += t.look.closed; g[1] += 1; });
    const add = act('+ Новая задача', 'secondary', null, () => composer(newHost, {
      placeholder: 'Что сделать и как понять, что готово', button: 'Добавить задачу', onSend: text => sendEvent('create', null, text) }));
    add.dataset.act = 'new-task';
    const empty = () => (tasks.length ? null : emptySheet({ glyph: 'list', title: 'Задач пока нет', about: q
      ? `В файле ${q.display_path || q.path} нет ни одной задачи. Добавьте первую здесь или впишите её в файл.`
      : 'Добавьте первую задачу здесь или укажите файл, где проект ведёт свой список.', action: act('Добавить задачу', 'primary', null, () => add.click()) }));
    return listView({
      key: 'tasks', label: 'Задачи', items: tasks, chips: TASK_CHIPS, start: 'review', find: 'Найти задачу',
      id: t => t.id, text: t => `${t.title} ${t.detail || ''} ${t.section || ''} ${t.id}`,
      row: taskRow, detail: taskDetail, fits: answerFits, tools: [add], group: groupOf,
      extra: compact(q && q.unreadable ? el('div', { class: 'cx-item cx-warn' },
        `Файл задач ${q.path} не читается: к нему ведёт ссылка или он вне папки проекта.`) : null, taskProgress(tasks, q && !q.unreadable ? q : null, newHost), newHost),
      groupNote: g => (q && q.current_section && g === q.current_section ? 'сейчас идёт' : null),
      groupInfo: g => (groups[g] ? `${groups[g][0]} из ${groups[g][1]}` : null),
      empty: 'Открытых задач нет: всё сделано.', emptyNode: empty(),
    });
  }

  // ---- Questions, decisions, ideas (the project's own registers; read-only, answers go to the journal)
  const REG_WORD = {
    open: ['открыто', 'in_progress'], answered: ['есть ответ', 'review'], deferred: ['отложено', 'backlog'],
    closed: ['закрыто', 'backlog'], accepted: ['принято', 'done'], proposed: ['предложено', 'review'],
    superseded: ['заменено', 'backlog'], raw: ['без статуса', 'backlog'], other: ['другое', 'backlog'],
  };
  const REG_MANY = {
    issue: 'Замечания', comment: 'Комментарии', later: 'Позже', history: 'История',
    open: 'Открыты', answered: 'С ответом', deferred: 'Отложены', closed: 'Закрыты', accepted: 'Приняты',
    proposed: 'Предложены', superseded: 'Заменены', raw: 'Без статуса', other: 'Другие',
  };
  const qBucket = it => it.bucket || (['closed', 'superseded', 'accepted'].includes(it.status) ? 'closed'
    : it.answer || it.status === 'answered' ? 'answered' : it.status === 'deferred' ? 'deferred' : 'open');
  const Q_WORD = {
    issue: ['замечание', 'review'], comment: ['комментарий', 'backlog'],
    history: ['история', 'backlog'], later: ['позже', 'backlog'],
    open: ['открыт', 'in_progress'], answered: ['есть ответ', 'review'], deferred: ['отложен', 'backlog'], closed: ['закрыт', 'backlog'] };
  const isOpenQuestion = it => qBucket(it) === 'open';
  const byDateDesc = list => list.map((it, i) => [it, i]).sort((a, b) => {
    const da = a[0].date || '', db = b[0].date || '';
    return da === db ? a[1] - b[1] : !da ? 1 : !db ? -1 : db.localeCompare(da);
  }).map(([it]) => it);

  const newIdeas = reg => ((reg && reg.items) || []).filter(it => !it.state).length;
  function regMeta(it) {
    return compact(it.author, fmtWhen(it.date), it.own ? 'ваша запись' : baseName(it.source)).join(', ');
  }

  function whereIs(it) {
    return el('div', { class: 'pj-where' }, it.source ? el('p', {}, `Файл ${it.source}${it.line ? `, строка ${it.line}` : ''}.`) : null,
      el('p', {}, 'Код для агента: ', el('code', {}, it.id)));
  }

  // «Вопросы» (V-156): everything the project, its agents and BuildBible ask. One by one, or as a list; the choice is
  // remembered, and either leads to the other at the same question.
  const MODE_KEY = 'bb.questions.mode';
  function questionsPanel(reg, { checks, changed }) {
    const projectId = current, items = reg.items, st = listState('questions');
    const entries = items.map(q => ({ projectId, q }));
    const entryOf = Object.fromEntries(entries.map(e => [e.q.id, e]));
    let mode = null;
    try { mode = window.localStorage.getItem(MODE_KEY); } catch (e) { /* private mode: the usual view */ }
    if (mode !== 'list' && mode !== 'one') mode = 'one';
    if (!st.mode) st.mode = mode === 'one' && !items.some(q => ['open', 'later', 'deferred'].includes(q.bucket)) ? 'list' : mode;
    const node = el('div', { class: 'qs' });
    let deck = null, list = null;
    // BuildBible's own question may be answered by a control of the owner: approving a check, choosing the task file.
    const extra = e => {
      if (e.q.asks === 'pipeline' && checks) return el('div', { class: 'pj-chk' }, ...checksLists(projectId, true));
      if (e.q.asks !== 'queue') return null;
      const row = el('div', { class: 'cx-row qs-control' });
      row.append(el('button', { class: 'secondary', type: 'button', on: { click: () => queueChooser(row) } }, 'Выбрать файл задач'));
      return row;
    };
    const show = (next, keep) => {
      st.mode = next;
      if (keep) try { window.localStorage.setItem(MODE_KEY, next); } catch (e) { /* only this visit remembers */ }
      draw();
    };
    const toList = e => { st.chip = e && e.q.bucket !== 'deferred' ? e.q.bucket : 'all'; st.sel = e ? e.q.id : st.sel; st.q = ''; list = null; show('list'); };
    function draw() {
      const modes = () => el('div', { class: 'qs-modes', role: 'group', 'aria-label': 'Как показать вопросы' },
        ...[['one', 'По одному'], ['list', 'Списком']].map(([id, text]) => el.action({ 'aria-pressed': String(st.mode === id),
          on: { click: () => { if (st.mode !== id) { list = null; show(id, true); } } } }, text)));
      if (st.mode === 'one' && !deck) {
        deck = window.BBQuestions.deck({ key: `project|${projectId}`, entries, extra, lead: modes, changed: () => { list = null; changed(); },
          foot: e => el('button', { class: 'link', type: 'button', on: { click: () => toList(e) } }, 'Показать в списке'),
          answered: () => { st.chip = 'answered'; st.sel = null; list = null; show('list'); } });
      }
      if (st.mode === 'list' && !list) {
        list = questionList(reg, { extra, changed, entryOf, one: e => { deck = null; show('one'); deck.open(e); } });
      }
      if (st.mode === 'one') deck.refresh();
      if (st.mode === 'list') {
        const bar = list.node.querySelector('.pj-toolbar');
        bar.querySelector('.qs-modes')?.remove();
        bar.prepend(modes());
      }
      node.replaceChildren(st.mode === 'one' ? deck : list.node);
    }
    draw();
    return { node, sync: ({ chip, sel } = {}) => {
      const e = sel && entryOf[sel];
      if (e && ['open', 'later', 'deferred'].includes(e.q.bucket) && st.mode === 'one') { deck.open(e); return; }
      if (e) { toList(e); return; }
      if (chip && chip !== 'open') { list = null; show('list'); }
      else if (list) list.sync();
    } };
  }

  // The fate of an answer in one word: the row of the list says it without opening the question.
  const FATE = { waiting: ['ждёт агента', 'review'], read: ['агент прочитал', 'in_progress'], applied: ['сделано', 'done'] };
  function questionList(reg, { extra, changed, entryOf, one }) {
    const order = [...new Set(reg.items.map(q => q.topic_title))];
    const items = [...reg.items].sort((a, b) => order.indexOf(a.topic_title) - order.indexOf(b.topic_title));
    const files = (reg.sources || []).map(s => s.path);
    const mark = q => (qBucket(q) === 'answered' && q.answer?.id ? FATE[q.carried.state] : Q_WORD[qBucket(q)]);
    // The answered question stays in its place with a new mark, so the answer can still be taken back beside it.
    const moved = q => {
      const row = [...view.node.querySelectorAll('.pj-row')].find(r => r.dataset.id === q.id);
      const chip = row && row.querySelector('.pj-row-meta .task-badge');
      if (chip) chip.replaceWith(chipOf(mark(q), q.status_text));
      changed();
    };
    const view = listView({ key: 'questions', label: 'Вопросы', items, start: 'open', find: 'Найти вопрос или ответ',
      empty: 'Открытых вопросов нет. Те, на которые вы ответили, и закрытые — за кнопками выше.',
      emptyNode: items.length ? null : emptySheet({ glyph: 'letters', title: 'Вопросов пока нет', about: 'Когда агенту понадобится ваше решение, вопрос появится здесь и в «Ждут меня». Вопросы из документов проекта тоже собираются в этот список.' }),
      chips: [{ id: 'all', label: 'Все' }, ...['open', 'issue', 'comment', 'answered', 'later', 'deferred', 'history', 'closed'].map(b => ({
        id: b, label: REG_MANY[b], always: b === 'open', signal: b === 'open', test: q => qBucket(q) === b || (b === 'answered' && !!q.answer) }))],
      id: q => q.id, text: q => `${q.title} ${q.text || ''} ${q.author || ''} ${q.source || ''} ${q.answer?.text || ''} ${q.id}`,
      group: q => q.topic_title,
      row: q => ({ title: q.title, chip: mark(q), chipTitle: q.status_text || null, meta: q.from === 'setup' ? 'спрашивает BuildBible' : regMeta(q) }),
      detail: q => el('div', { class: 'qs-detail' }, window.BBQuestions.single({ entry: entryOf[q.id], changed: () => moved(q), extra,
        foot: e => (['open', 'later', 'deferred'].includes(e.q.bucket) ? el('button', { class: 'link', type: 'button', on: { click: () => one(e) } }, 'Дальше по одному') : null) }), whereIs(q)),
      extra: files.length ? [el('p', { class: 'cx-muted pj-source', title: files.join(', ') }, files.length <= 2
        ? `Вопросы проекта — из файла ${files.join(', ')}. Ваши ответы агент переносит туда.`
        : `Вопросы проекта — из ${files.length} ${plural(files.length, 'файла', 'файлов', 'файлов')}. Ваши ответы агент переносит туда.`)] : [] });
    return view;
  }

  // «Решения» and «Идеи» (V-161): what each list is for, what can be done with an item, and a new one of his own. An
  // item of a project's file is read whole and edited in that file; his own record waits here until it gets into one.
  const IDEA = { later: ['позже', 'backlog'], no: ['не берём', 'backlog'], task: ['стала задачей', 'done'] };
  const ideaState = it => (it.state ? it.state.state : 'new');
  const REG = {
    decisions: { of: 'decision', label: 'Решения', find: 'Найти решение', add: '+ Новое решение', glyph: 'table',
      about: 'Что по проекту уже решено и почему. С этим списком сверяются, чтобы не решать одно и то же дважды. Передумали — пересмотрите решение: агент получит это как ваше указание.',
      hint: 'Что решили и почему', button: 'Записать решение', none: 'Решений пока нет',
      first: 'Запишите первое: что решили и почему. Агент прочитает его перед работой.' },
    ideas: { of: 'idea', label: 'Идеи', find: 'Найти идею', add: '+ Новая идея', glyph: 'cards',
      about: 'Мысли на будущее. Каждую можно взять в задачи, отложить или закрыть, чтобы она не терялась и не висела.',
      hint: 'Что придумали', button: 'Записать идею', none: 'Идей пока нет', first: 'Запишите первую: потом из неё одной кнопкой получится задача.' },
  };

  async function reloadRegister(kind) {
    const projectId = current;
    movedOn(kind);
    const value = await readRegisters(projectId);
    if (!value || value.error) throw new Error((value && value.error) || 'Студия не ответила');
    regCache[projectId] = { value };
    if (current === projectId) redrawRegister(kind);
  }

  function registerDetail(kind, it, { openTask }) {
    const projectId = current, words = REG[kind];
    const acts = el('div', { class: 'pj-detail-acts' });
    const again = pick => reloadRegister(kind).then(() => {
      const next = pick && ((regCache[projectId].value[kind] || {}).items || []).find(pick);
      if (next && next.id !== it.id) { listState(kind).sel = next.id; redrawRegister(kind); }
    }).catch(e => toast(e.message, true));
    const book = window.BBBook.item({ projectId, of: words.of, id: it.id, title: it.title, text: it.text, own: it.own, full: it.full,
      saved: now => again(now ? i => i.source === now.path && i.line === now.line : null) });
    const change = (label, cls, title, state) => act(label, cls, title, async ev => {
      ev.currentTarget.disabled = true;
      try {
        const st = listState(kind);
        st.keep = new Set([...(st.keep || []), it.id]);
        await post(listPath('ideas/state'), { item: it.id, state });
        if (state === 'task') await reloadTasks();
        await reloadRegister(kind);
      } catch (e) { toast(e.message, true); redrawRegister(kind); }
    });
    const main = [], state = kind === 'ideas' ? ideaState(it) : null;
    if (state === 'new' || state === 'later') main.push(change('В задачи', 'primary', 'Идея станет задачей в списке «Задачи»', 'task'));
    if (state === 'new') main.push(change('Позже', 'secondary', 'Отложить: идея останется в списке отложенных', 'later'));
    if (state === 'new' || state === 'later') main.push(change('Не берём', 'secondary', 'Закрыть идею. Вернуть её можно', 'no'));
    if (state === 'task') main.push(act('Открыть задачу', 'primary', null, () => openTask(it.state.task)));
    if (kind === 'ideas' && state !== 'new') main.push(change('Вернуть в новые', 'secondary', null, 'new'));
    if (kind === 'decisions') {
      main.push(act('Пересмотреть…', 'secondary', 'Написать агенту, что в этом решении меняется', () => composer(acts, {
        placeholder: 'Что меняем и почему', button: 'Отправить агенту', onSend: text => sendEvent('requirement', it.id, `Пересмотреть решение «${it.title}». ${text}`) })));
    }
    main.push(...book.acts);
    if (kind === 'ideas' && window.BBRuns) {
      main.push(window.BBRuns.assignButton({ projectId, kind: 'free', title: it.title,
        note: `Обсудим идею: ${it.title}\n${it.text ? `${it.text}\n` : ''}\nРазбери, что она даёт проекту, во что обойдётся и с чего начать. Файлы не меняй.` }, { label: 'Обсудить с агентом', host: acts }));
    }
    if (it.own) {
      main.push(act('Удалить', 'secondary', 'Убрать вашу запись', async ev => {
        ev.currentTarget.disabled = true;
        try { await post(listPath('records/remove'), { item: it.id }); await reloadRegister(kind); } catch (e) { toast(e.message, true); }
      }));
    }
    acts.appendChild(el('div', { class: 'cx-actions' }, ...main));
    const chip = kind === 'ideas' ? IDEA[state] : it.status === 'raw' ? null : (REG_WORD[it.status] || REG_WORD.other);
    const said = compact(it.author, fmtWhen(it.date), it.own ? 'записано вами в BuildBible' : null).join(', ');
    return el('article', { class: 'pj-detail', 'data-item-id': it.id, 'aria-label': 'Подробности' },
      ...compact(chip || said ? el('div', { class: 'pj-detail-head' }, chip ? chipOf(chip, it.status_text) : null, said ? el('span', { class: 'cx-muted' }, said) : null) : null,
        book.node, acts, historyOf(it.id)));
  }

  function registerPanel(kind, reg, links) {
    const words = REG[kind], host = el('div', { class: 'pj-new' });
    const items = kind === 'ideas' ? [...reg.items.filter(it => it.own), ...byDateDesc(reg.items.filter(it => !it.own))] : reg.items;
    const files = [...new Set((reg.sources || []).map(s => s.path))], rootOf = f => ((reg.sources || []).find(s => s.path === f) || {}).source || 'product';
    const add = act(words.add, 'secondary', null, () => composer(host, { placeholder: words.hint, button: words.button, onSend: async text => {
      const made = await post(listPath('records'), { kind: words.of, text });
      Object.assign(listState(kind), { sel: made.id, q: '', chip: kind === 'ideas' ? 'new' : 'all' });
      await reloadRegister(kind);
    } }));
    const source = el('p', { class: 'cx-muted pj-source' }, words.about, ...(files.length && files.length <= 3 ? [' Записаны в ',
      ...files.flatMap((f, n) => [n ? ', ' : null, isDocument(f) ? act(baseName(f), 'link', f, () => window.BBBook.open(current, rootOf(f), f)) : f]), '.'] : []));
    const present = [...new Set(items.map(it => it.status))];
    const chips = kind === 'ideas'
      ? [{ id: 'new', label: 'Новые', always: true, test: it => ideaState(it) === 'new' }, { id: 'later', label: 'Позже', test: it => ideaState(it) === 'later' },
        { id: 'task', label: 'Стали задачами', test: it => ideaState(it) === 'task' }, { id: 'no', label: 'Не берём', test: it => ideaState(it) === 'no' }, { id: 'all', label: 'Все' }]
      : [{ id: 'all', label: 'Все' }, ...(present.length > 1 ? present.map(s => ({ id: s, label: REG_MANY[s] || s, test: it => it.status === s })) : [])];
    // "No status" on every row would only be noise: such rows carry no mark.
    const row = it => ({ title: it.title, chip: kind === 'ideas' ? IDEA[ideaState(it)] || null : it.status === 'raw' ? null : (REG_WORD[it.status] || REG_WORD.other),
      chipTitle: it.status_text || null, meta: regMeta(it), over: kind === 'ideas' && ideaState(it) === 'no' });
    return listView({ key: kind, label: words.label, items, chips, start: kind === 'ideas' ? 'new' : 'all', find: words.find, empty: 'Здесь пусто: посмотрите другие отметки.',
      emptyNode: items.length ? null : emptySheet({ glyph: words.glyph, title: words.none, about: words.first, action: act(words.button, 'primary', null, () => add.click()) }),
      id: it => it.id, text: it => `${it.title} ${it.text || ''} ${it.author || ''} ${it.source || ''} ${it.id}`,
      row, detail: it => registerDetail(kind, it, links), tools: [add], extra: [items.length ? source : null, host].filter(Boolean) });
  }

  const isDocument = path => /\.(md|markdown|rst|txt)$/i.test(path || '');
  // An empty place on a sheet of paper: what will be here and how to begin (stubs.js draws it).
  const emptySheet = spec => (window.BBStubs && window.BBStubs.empty ? window.BBStubs.empty(spec) : el('div', {}, el('p', { class: 'cx-muted' }, `${spec.title}. ${spec.about}`), spec.action || null));

  // The common viewer (viewer.js, a module) opens any file of the project; read only.
  function viewFile(projectId, root, path, compare) {
    if (!window.BBViewer) { toast('Окно просмотра ещё загружается', true); return; }
    window.BBViewer.open({ projectId, projectName: (rowsById[projectId] || {}).name, root, path, compare });
  }

  // ---- «Путь» ----------------------------------------------------------------------------------
  // The path has the whole width: its stages stand in one line, and their work is under them.
  function pathPanel({ openTask, openThing }) {
    const shown = current;
    return el('div', { class: 'pj-path' }, window.BBRoute ? window.BBRoute.block({ projectId: shown, openWizard, openTask, openThing,
      reload: () => (current === shown ? openProject(shown) : null) }) : null);
  }

  // What the project's own files lack or keep twice: a proposal BuildBible writes beside the project, never into it.
  function orderBlock(brief) {
    if (!brief.hygiene.length) return null;
    const out = el('div');
    return el('details', { class: 'cx-block tl-stubs-disclosure', 'data-order': 'true' }, el('summary', { class: 'wb-cap-summary' },
      el('span', { class: 'wb-cap-summary-title' }, 'Что стоит привести в порядок'), el('span', { class: 'cx-muted' }, String(brief.hygiene.length))),
    el('div', { class: 'wb-cap-body' }, ...brief.hygiene.map(h => el('div', { class: 'cx-item' }, el('div', {}, h.finding), el('div', { class: 'cx-muted' }, h.proposal))),
      el('div', { class: 'cx-row' }, el('button', { class: 'secondary', on: { click: async () => {
        try {
          const r = await api(`/api/connected/${encodeURIComponent(current)}/tidy`, { method: 'POST' });
          out.replaceChildren(el('pre', { class: 'cx-pre' }, r.plan),
            el('div', { class: 'cx-muted' }, `Предложение и готовые правки лежат в ${r.folder}. В самом проекте ничего не изменено.`));
        } catch (e) { toast(e.message, true); }
      } } }, 'Предложить, как навести порядок')), out));
  }

  // ---- The project page has four sections; each holds one or several tabs (V-161) ----------------
  // ``Сейчас`` — what is needed and what goes on; ``Работа`` — what is done and by whom; ``Документы`` — what is
  // written and decided; ``Инструменты`` — with what. A tab keeps its own id, so every link to it stays as it was.
  const SECTIONS = [
    { id: 'now', label: 'Сейчас', tabs: ['now'] },
    { id: 'work', label: 'Работа', tabs: ['tasks', 'conveyor', 'workspace', 'overview', 'agents', 'timeline'] },
    { id: 'docs', label: 'Документы', tabs: ['docs', 'questions', 'decisions', 'ideas'] },
    { id: 'tools', label: 'Инструменты', tabs: ['tools', 'workbench'] },
  ];
  const STUB_SECTION = { 'Производство': 'work' }; // where the sketch of a future tab stands; the others are tools

  // The rows of «Нужно от вас»: the same things as in «Ждут меня», of this project only. Its questions are one row:
  // they are answered one after another.
  function asksOf({ items, titles, questions, go, openThing, openRun }) {
    const rows = [], word = kind => window.BBNow.askOf(kind).word;
    if (questions.length) {
      rows.push({ kind: 'question', n: questions.length, title: questions.length > 1 ? `${questions.length} ${plural(questions.length, 'вопрос', 'вопроса', 'вопросов')} по проекту` : questions[0].title,
        note: questions.length > 1 ? `первый: ${questions[0].title}` : word('question'), button: questions.length > 1 ? 'Отвечать по одному' : 'Ответить', run: () => go('questions', { chip: 'open' }) });
    }
    const listed = new Set(questions.map(q => q.id));
    for (const i of items) {
      const kind = i.kind, row = { kind, ...window.BBNow.wordsOf(i, titles) };
      if (['question', 'agent_question'].includes(kind)) {
        if (!listed.has(i.target)) rows.push({ ...row, run: () => go('questions', { chip: 'open', sel: i.target }) });
      } else if (['acceptance', 'failed'].includes(kind)) {
        const stage = /^stage\./.test(i.target);
        rows.push({ ...row, run: () => (stage ? go('overview', { stage: i.target.slice(6).replace('.', ':') }) : go('tasks', { chip: 'review', sel: i.target })) });
      } else if (kind.startsWith('conveyor_')) rows.push({ ...row, run: () => openThing(i.thing, i.step) });
      else if (kind === 'said_tasks') rows.push({ ...row, run: () => go('tasks', { chip: 'review' }) });
      else if (kind === 'run_done') rows.push({ ...row, run: () => openRun(i.target) });
      else if (kind === 'card_review') rows.push({ ...row, run: () => window.BBTools.openById('dossier', current, { card: i.card }) });
      else rows.push({ ...row, run: () => go('agents') });
    }
    return rows;
  }

  // The owner moved the product folder by hand; BuildBible only learns the new place.
  async function relinkProduct(projectId, oldPath, button) {
    const request = projectLoad;
    const live = () => current === projectId && request === projectLoad && button.isConnected
      && projectMode && document.getElementById('view-connected').classList.contains('active');
    if (button.disabled || !live()) return;
    button.disabled = true;
    const url = `/api/connected/${encodeURIComponent(projectId)}/relink`;
    try {
      const chosen = await window.BBFolderPicker.pick(oldPath || '');
      if (!chosen || !live()) return;
      const send = confirmNoGit => api(url, { method: 'POST', body: JSON.stringify({ folder: chosen, confirm_no_git: confirmNoGit }) });
      try { await send(false); }
      catch (e) {
        if (!live()) return;
        if (!/без git/i.test(e.message) || !window.confirm(e.message + '\n\nЭто тот же проект, который вы перенесли?')) throw e;
        await send(true);
      }
      if (!live()) return;
      toast('Новое место проекта запомнено. Журнал и спутник остались на месте.');
      await loadList(projectId);
    } catch (e) { if (live()) toast(e.message, true); }
    finally { if (button.isConnected) button.disabled = false; }
  }

  // The page is drawn once more when the lists of the project have been read. Its tools have nothing to do with them: they stay as they are,
  // with what he has opened there and what he is pressing.
  let toolsKept = null;
  function render(data, regs) {
    const same = toolsKept?.data === data ? toolsKept : null;
    const { brief, events } = data;
    const kit = data.project_kit || {};
    const showChecks = kit.test_run !== false;
    workByTask = data.work || {};
    journalHealthy = !(data.journal_errors || []).length;
    kindLabels = data.kind_labels || {};
    eventsNow = events || [];
    const p = brief.project;
    const detail = document.getElementById('cx-detail');
    detail.replaceChildren();
    const row = rowsById[current] || { id: current, name: p.name };
    const privateCount = (p.private_sources || []).length;
    const browse = () => (window.BBViewer ? window.BBViewer.browse({ projectId: row.id, projectName: p.name, sources: data.sources }) : toast('Окно просмотра ещё загружается', true));
    // The rare actions live in one menu; the head keeps the project itself and two everyday buttons.
    const more = moreMenu([
      ['Файлы проекта', browse, 'Модели, картинки, звук и видео проекта и результаты инструментов'],
      ['Переименовать проект…', () => renameProject(head, row),
        'Название в Студии и в сводке для агентов. Папка проекта, журнал и ссылки не меняются'],
      ['Оформление: картинка, эмодзи, цвет', () => openLook(head, row)],
      ['Подключение и папки', () => toggleConnection(head, row)],
      ['Подключить агента…', () => { if (openTab) openTab('tools'); showAgentSetup(); },
        'Что уже подключено у агентов этого компьютера и чего не хватает'],
      ['Обновить разбор проекта', item => rescanProject(item)],
      window.BBFeedback && document.documentElement.dataset.publicGateway !== 'true' && document.documentElement.dataset.mobileDevice !== 'true'
        ? ['Курилка проекта', () => window.BBFeedback.open(row.id), 'Что мешает в этом проекте, со слов агентов и ваших'] : null,
      window.BBFolderPicker ? ['Папка проекта переехала…', item => relinkProduct(row.id, p.product, item),
        'Вы сами перенесли папку проекта на другое место — укажите, где она теперь. Журнал и ответы останутся'] : null,
      ['Убрать проект из BuildBible…', () => toggleDisconnect(head, row, p.product),
        'Проект исчезнет из списка. Его папка и журнал остаются на диске, вернуть можно в любой момент'],
    ], // The folder is reference, not everyday work: it lives here, not on the plaque (V-94).
    el('div', { class: 'tb-menu-about' },
      el('span', { class: 'tb-menu-about-l' }, 'Папка проекта'),
      el('span', { class: 'tb-path', title: p.product }, p.product),
      el('span', { class: 'tb-ro' }, 'Документы и отметки меняются только вашей кнопкой, своё BuildBible хранит рядом'
        + (privateCount ? ` · приватных папок: ${privateCount}` : ''))));
    const stages = ((brief.route || {}).stages || []), hereId = (((brief.route || {}).here || []).find(h => h.stage) || {}).stage;
    const hereAt = stages.findIndex(s => s.id === hereId);
    // Where the project is on its path: one mark a stage; what waits and what goes on is the first section's business.
    const stage = hereAt < 0 ? null : el.action({ class: 'tb-stage', title: 'Открыть путь проекта', on: { click: () => go('overview', { stage: hereId }) } },
      el('span', { class: 'tb-stage-t' }, el('span', { class: 'tb-stage-n' }, `Этап ${hereAt + 1} из ${stages.length}`), el('span', { class: 'tb-stage-name' }, stages[hereAt].title)),
      el('span', { class: 'tb-stage-marks', 'aria-hidden': 'true' }, ...stages.map((s, i) => el('i', { class: i === hereAt ? 'is-here' : s.status === 'accepted' || s.said || i < hereAt ? 'is-past' : '' }))));
    // One line: the sections of the project (put in below), the stage it is at, the buttons (V-94, V-161). The picture and the
    // name are at the top of the Studio (V-172): here the name is said to a screen reader only, until it is being changed.
    const head = el('header', { class: 'tb' },
      el('div', { class: 'tb-top' },
        el('div', { class: 'tb-id' }, el('h2', { class: 'tb-title', title: p.name }, p.name)),
        stage,
        el('div', { class: 'tb-acts' },
          window.BBTools && document.documentElement.dataset.publicGateway !== 'true' && document.documentElement.dataset.mobileDevice !== 'true'
            ? el.action({ class: 'secondary tb-bin', title: 'Открыть общую корзину проекта',
              on: { click: () => window.BBTools.openOwnerBin(row.id) } }, 'Корзина') : null,
          kit.inspector3d && window.BBTools ? el.action({ class: 'secondary',
            on: { click: () => window.BBTools.openById('models', row.id) } }, 'Модели проекта') : null,
          el('button', { class: 'secondary', title: 'Модели, картинки, звук и видео проекта и результаты инструментов: посмотреть',
            on: { click: browse } }, 'Файлы'),
          more)),
      el('div', { class: 'tb-note', id: 'cx-rescan-result', role: 'status' }));

    let tasks = taskList(data);
    const openTasks = () => tasks.filter(t => !t.look.closed);
    const ok = regs && !regs.error ? regs : null;
    const has = kind => !!(ok && ok[kind] && ((ok[kind].items || []).length || (ok[kind].sources || []).length));
    const openQs = has('questions') ? ok.questions.items.filter(isOpenQuestion) : [];
    const titles = Object.fromEntries([...tasks.map(t => [t.id, t.title]),
      ...Object.entries(data.stage_titles || {}),
      ...(ok ? ['questions', 'decisions', 'ideas'].flatMap(k => ((ok[k] || {}).items || []).map(it => [it.id, it.title])) : [])]);
    const state = pageState(current);
    const panels = {};
    const library = same ? same.library : data.manage_capabilities && window.BBWorkbench?.capabilities(current);
    const lists = {};
    const filesHere = data.work_files || {};
    const hasWorkFiles = !!window.BBWorkbench && (kit.asset_workbench ?? (filesHere.assets > 0 || filesHere.jobs > 0));
    const hasWorkspace = !!(data.workspace && data.workspace.enabled);
    let workspaceNode = null;
    const ensureWorkspaceNode = () => {
      if (!hasWorkspace || workspaceNode || !window.BBWorkspace || !panels.workspace) return workspaceNode;
      workspaceNode = window.BBWorkspace.create({ projectId: current, projectName: p.name, sources: data.sources, back: hasConveyor ? () => setTab('conveyor') : null });
      panels.workspace.replaceChildren(workspaceNode);
      return workspaceNode;
    };
    // V-91: the conveyor of things replaces «Производство» when the route says what the project is made of;
    // the file index by areas stays reachable from the conveyor («Файлы по областям»).
    const hasConveyor = !!(data.conveyor && data.conveyor.enabled && window.BBConveyor);
    const waitingItems = (data.attention || {}).items || [];
    const conveyorWaits = waitingItems.filter(i => String(i.kind).startsWith('conveyor_')).length;
    const tabs = [
      { id: 'now', label: 'Сейчас', n: null },
      { id: 'tasks', label: 'Задачи', n: openTasks().length, hint: 'открытых задач' },
      hasConveyor ? { id: 'conveyor', label: 'Вещи', n: conveyorWaits || null, signal: true,
        hint: 'из чего состоит проект и что с каждой вещью сделано' } : null,
      hasWorkspace ? { id: 'workspace', label: 'Производство', n: (data.workspace.areas || []).length || null,
        hint: 'области разработки, сырьё, промежуточное, готовое и черновики', hidden: hasConveyor } : null,
      { id: 'overview', label: 'Путь', n: null, hint: 'этапы проекта от замысла до выпуска' },
      window.BBRuns ? { id: 'agents', label: 'Агенты', n: 0 } : null, // painted from /runs by runs.js
      { id: 'timeline', label: 'Таймлайн', n: null, hint: 'всё, что происходило, по порядку' },
      regs === undefined || (regs && regs.error) ? { id: 'questions', label: 'Вопросы', n: null } : has('questions') ? { id: 'questions', label: 'Вопросы', n: openQs.length, signal: true, hint: `открытых вопросов: ${openQs.length} из ${ok.questions.items.length} записей` } : null,
      regs === null ? null : { id: 'decisions', label: 'Решения', n: ok && ok.decisions ? ok.decisions.items.length : null, hint: 'всего решений' },
      regs === null ? null : { id: 'ideas', label: 'Идеи', n: ok && ok.ideas ? newIdeas(ok.ideas) : null, hint: 'новых идей' },
      { id: 'docs', label: 'Книга', n: null, hint: 'документы проекта: читать, искать, править' },
      hasWorkFiles ? { id: 'workbench', label: 'Рабочие файлы', n: null, hint: 'взятые в работу файлы и результаты инструментов по этому проекту' } : null, // painted by workbench.js once opened
      { id: 'tools', label: 'Всё, чем работаем', n: 0 }, // its count and dot are painted from /tools below
    ].filter(Boolean);
    const sectionOf = id => (id.startsWith('stub-') ? stubSections[id] || 'tools' : (SECTIONS.find(s => s.tabs.includes(id)) || SECTIONS[0]).id);
    const stubSections = {};
    tabs.sort((a, b) => SECTIONS.findIndex(s => s.tabs.includes(a.id)) - SECTIONS.findIndex(s => s.tabs.includes(b.id))
      || SECTIONS.find(s => s.tabs.includes(a.id)).tabs.indexOf(a.id) - SECTIONS.find(s => s.tabs.includes(b.id)).tabs.indexOf(b.id));
    // A tab of a future section (a stub, stubs.js) is added once the list of stubs is read: it is kept open.
    if (hasConveyor && state.tab === 'workspace' && !state.filesFromConveyor) state.tab = 'conveyor';
    if (!tabs.some(t => t.id === state.tab) && !(state.tab || '').startsWith('stub-')) state.tab = 'now';

    const bar = el('div', { class: 'pj-tabs', role: 'tablist', 'aria-label': 'Части раздела' });
    // A section opens where he left it; the tabs of the others are out of sight.
    const sections = el('nav', { class: 'pj-secs', 'aria-label': 'Разделы проекта' }, ...SECTIONS.map(s => el.action({ class: 'pj-sec', 'data-section': s.id,
      on: { click: () => { const id = sectionOf(state.tab) === s.id ? s.tabs[0] : (state.last || {})[s.id]; setTab(panels[id] ? id : tabs.find(t => s.tabs.includes(t.id) && !t.hidden).id); } } }, el('span', {}, s.label))));
    head.querySelector('.tb-id').after(sections);
    const nav = el('div', { class: 'pj-nav' }, bar);
    const paintSection = (id, n, live) => {
      const b = sections.querySelector(`[data-section="${id}"]`);
      b.replaceChildren(...[live ? el('span', { class: 'pj-tab-dot is-on ag-tab-live', 'aria-hidden': 'true' }) : null, b.querySelector(':scope > span:not(.pj-tab-dot):not(.pj-tab-n)'),
        n ? el('span', { class: 'pj-tab-n is-signal' }, String(n)) : null].filter(Boolean));
    };
    const sectionSelect = el('select', { class: 'project-select', 'aria-label': 'Раздел проекта',
      on: { change: ev => setTab(ev.target.value) } },
    ...SECTIONS.map(s => { const own = tabs.filter(t => s.tabs.includes(t.id) && !t.hidden);
      return own.length > 1 ? el('optgroup', { label: s.label, 'data-section': s.id }, ...own.map(t => el.option({ value: t.id }, t.label))) : el.option({ value: own[0].id, 'data-section': s.id }, s.label); }));
    const sectionPicker = el('div', { class: 'pj-section-picker' }, sectionSelect);
    let moved = null; // the section where he answered, ticked or wrote: the other parts of the page are read anew when it is left
    movedOn = id => { moved = id; };
    const setTab = (id, keep = true) => {
      if (moved && id !== moved) { moved = null; const here = current; setTimeout(() => refreshProjectWhenQuiet(here), 0); }
      if (id !== state.tab) Object.values(state.lists).forEach(l => { l.keep = null; }); // the rows kept beside a fresh tick
      state.tab = id;
      const section = sectionOf(id);
      const lit = id === 'workspace' && hasConveyor ? 'conveyor' : id; // the files open from the things and lead back there
      state.last = { ...state.last, [section]: id };
      sectionSelect.value = lit;
      sections.querySelectorAll('.pj-sec').forEach(b => { if (b.dataset.section === section) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current'); });
      if (keep) {
        try { window.localStorage.setItem(tabKey(current), id); } catch (e) { /* private mode: only this visit remembers */ }
      }
      if (keep && id !== 'now') window.BBPlace?.remember(current, { kind: 'tab', tab: id, title: (tabs.find(t => t.id === id) || {}).label });
      bar.querySelectorAll('.pj-tab').forEach(b => {
        const on = b.dataset.tab === lit;
        b.setAttribute('aria-selected', String(on));
        b.tabIndex = on ? 0 : -1;
        b.hidden = sectionOf(b.dataset.tab) !== section;
      });
      bar.hidden = bar.querySelectorAll('.pj-tab:not([hidden])').length < 2;
      Object.entries(panels).forEach(([k, node]) => { node.hidden = k !== id; });
      if (id === 'workspace') {
        const ws = ensureWorkspaceNode();
        if (ws && window.BBWorkspace) window.BBWorkspace.open(ws, state.filesQuery);
        state.filesQuery = '';
      } else if (workspaceNode && window.BBWorkspace) {
        window.BBWorkspace.hide(workspaceNode);
      }
      if (id === 'tools') { if (library) library.open(); loadTools(current); readKit(current, showChecks); }
      if (id === 'workbench' && window.BBWorkbench) window.BBWorkbench.open(current);
      if (id === 'timeline') window.BBTimeline.open(timeline);
      if (id === 'docs' && book) book.start();
      if (id === 'now' && nowPanel) nowPanel.load();
      if (id === 'conveyor' && conveyorNode) window.BBConveyor.open(conveyorNode, state.conveyorAt || {});
      state.conveyorAt = null;
      state.filesFromConveyor = false;
    };
    openTab = setTab;
    openQuestion = sel => go('questions', { sel });
    const go = (tab, { chip, sel, stage, task } = {}) => {
      if (!panels[tab] && tab === 'questions') { document.querySelector('.nav-item[data-view="attention"]').click(); return; } // answered there too
      const st = listState(tab);
      if (chip) st.chip = chip;
      if (sel) { st.sel = sel; st.q = ''; }
      if (lists[tab]) lists[tab].sync({ chip, sel });
      setTab(tab);
      if (stage) { window.BBRoute.open(current, stage); return; }
      if (task) { window.BBTimeline.find(timeline, task); return; }
      if (tab === 'questions') { panels.questions.scrollIntoView({ block: 'start' }); return; }
      (sectionPicker.getClientRects().length ? sectionPicker : nav).scrollIntoView({ block: 'nearest' });
    };
    tabs.filter(t => !t.hidden).forEach(t => bar.appendChild(el.action({ role: 'tab', class: 'pj-tab', 'data-tab': t.id,
      id: `pj-tab-${t.id}`, 'aria-controls': `pj-panel-${t.id}`, title: t.hint || null,
      on: { click: () => setTab(t.id) } },
    el('span', {}, t.label),
    t.n === null ? null : el('span', { class: 'pj-tab-n' + (t.signal && t.n ? ' is-signal' : '') }, String(t.n)))));
    const toolsTab = bar.querySelector('#pj-tab-tools');
    if (!showChecks) toolsTab.dataset.checks = 'hidden';
    paintToolsTab(toolsTab, current);
    if (regs === undefined) {
      bar.appendChild(el('span', { class: 'pj-tabs-note', role: 'status' }, 'Читаю вопросы, решения и идеи проекта…'));
    }
    bar.addEventListener('keydown', ev => {
      if (!['ArrowRight', 'ArrowLeft', 'Home', 'End'].includes(ev.key)) return;
      const all = [...bar.querySelectorAll('.pj-tab:not([hidden])')];
      const at = all.findIndex(b => b.dataset.tab === state.tab);
      const next = ev.key === 'Home' ? 0 : ev.key === 'End' ? all.length - 1
        : (at + (ev.key === 'ArrowRight' ? 1 : -1) + all.length) % all.length;
      ev.preventDefault();
      setTab(all[next].dataset.tab);
      all[next].focus();
    });

    if (hasWorkspace) {
      panels.workspace = el('div', { class: 'ws-host' });
      if (!ensureWorkspaceNode()) {
        window.addEventListener('bb-workspace-ready', () => {
          if (!panels.workspace || !panels.workspace.isConnected) return;
          const ws = ensureWorkspaceNode();
          if (state.tab === 'workspace' && ws && window.BBWorkspace) window.BBWorkspace.open(ws);
        }, { once: true });
      }
    }
    let conveyorNode = null;
    if (hasConveyor) {
      const links = { projectName: p.name, sources: data.sources,
        openPath: () => go('overview'),
        openFiles: hasWorkspace ? q => { state.filesQuery = q; setTab('workspace', false); state.filesFromConveyor = true; } : null,
        paintTab: c => {
          const tab = bar.querySelector('#pj-tab-conveyor');
          if (!tab) return;
          const n = (c.review || 0) + (c.product || 0) + (c.stale || 0);
          tab.title = `ждут вашего решения: ${c.review || 0}; посмотреть в продукте: ${c.product || 0}; устарели: ${c.stale || 0}`;
          tab.replaceChildren(...[el('span', {}, 'Вещи'), n ? el('span', { class: 'pj-tab-n is-signal' }, String(n)) : null].filter(Boolean));
        } };
      if (state.conveyorPanel && window.BBConveyor.rebind) {
        conveyorNode = window.BBConveyor.rebind(state.conveyorPanel, links);
      } else {
        conveyorNode = window.BBConveyor.panel({ projectId: current, ...links });
        state.conveyorPanel = conveyorNode;
      }
      panels.conveyor = conveyorNode;
    }
    // A task that has left the project's file is not in the list: its history is in the timeline.
    const openTask = id => (tasks.some(t => t.id === id) ? go('tasks', { chip: 'all', sel: id }) : go('timeline', { task: id }));
    const openThing = (thing, step) => { state.conveyorAt = { thing, step }; go('conveyor'); };
    panels.overview = pathPanel({ openTask, openThing });
    const openRun = id => { window.BBRuns.select(current, id); go('agents'); const ag = panels.agents.querySelector('.ag'); if (ag && ag.reload) ag.reload(); };
    const nowPanel = window.BBNow ? window.BBNow.panel({ projectId: current, page: {
      asks: () => asksOf({ items: waitingItems, titles, questions: has('questions') ? ok.questions.items.filter(isOpenQuestion) : [], go, openThing, openRun }),
      work: () => { const begun = tasks.filter(t => t.origin !== 'orphan' && ['mine', 'work', 'returned'].includes(t.look.state)), taken = begun.filter(t => t.look.w && t.look.w.agent);
        return { started: begun.length - taken.length, taken: taken.map(t => ({ id: t.id, title: t.title, note: t.look.mine ? 'делаете вы' : `агент ${t.look.w.agent}${t.look.returned ? ', возвращена на доработку' : ''}` })) }; },
      next: () => { const own = t => (t.origin === 'owner' ? 0 : 1), free = tasks.filter(t => t.look.state === 'todo' && !t.asked).sort((a, b) => own(a) - own(b));
        return { tasks: free.slice(0, 5).map(t => ({ id: t.id, title: t.title, note: t.origin === 'owner' ? 'записана вами' : '' })), total: openTasks().length }; },
      count: (n, live) => { paintSection('now', n); paintSection('work', 0, live); },
      openTask, openThing, openRun, openTasks: () => go('tasks', { chip: 'open' }), openStarted: () => go('tasks', { chip: 'work' }),
      openJobs: () => (panels.workbench ? go('workbench') : setTimeout(() => window.BBMachine.open('jobs'), 0)), // after this click: it closes an open panel
      openFile: path => viewFile(current, 'companion', path),
      addTask: () => { go('tasks'); const add = panels.tasks.querySelector('[data-act="new-task"]'); if (add) add.click(); },
      fail: text => toast(text, true) } }) : null;
    if (nowPanel) panels.now = nowPanel.node;
    const timeline = window.BBTimeline.panel({ projectId: current, projectName: p.name, go });
    panels.timeline = timeline;
    const book = window.BBBook ? window.BBBook.panel(current) : null;
    const tabCount = (id, n) => bar.querySelectorAll(`#pj-tab-${id} .pj-tab-n`).forEach(b => { b.textContent = String(n); });
    lists.tasks = tasksPanel(data, tasks);
    panels.tasks = lists.tasks.node;
    redrawTasks = () => keepingFocus(() => {
      tasks = taskList(lastData.data);
      lists.tasks = tasksPanel(lastData.data, tasks);
      panels.tasks.replaceChildren(lists.tasks.node);
      tabCount('tasks', openTasks().length);
      if (nowPanel) nowPanel.draw();
    });
    if (has('questions')) {
      lists.questions = questionsPanel(ok.questions, { checks: showChecks, changed: () => {
        const n = ok.questions.items.filter(isOpenQuestion).length;
        movedOn('questions');
        tabCount('questions', n);
        if (nowPanel) nowPanel.draw();
        navSoon();
      } });
      panels.questions = lists.questions.node;
    }
    const reading = () => el('p', { class: 'cx-muted' }, regs && regs.error ? `Не читается: ${regs.error}` : 'Читаю файлы проекта…');
    if (regs === undefined) panels.questions = reading();
    else if (regs && regs.error) {
      panels.questions = el('div', {}, el('p', { class: 'cx-warn' }, `Вопросы проекта не читаются: ${regs.error}`), el('div', { class: 'cx-row' },
        act('Прочитать ещё раз', 'secondary', null, ev => { ev.currentTarget.disabled = true; refreshProjectWhenQuiet(current); }),
        act('Открыть основную страницу', 'secondary', 'Ответить можно и там', () => document.querySelector('.nav-item[data-view="attention"]').click())));
    }
    const register = (k, value) => { lists[k] = registerPanel(k, value[k] || { items: [], sources: [] }, { openTask: id => openTask(id) }); return lists[k].node; };
    if (regs !== null) ['decisions', 'ideas'].forEach(k => { panels[k] = ok ? register(k, ok) : reading(); });
    redrawRegister = k => {
      const value = regCache[current].value;
      keepingFocus(() => panels[k].replaceChildren(register(k, value)));
      tabCount(k, k === 'ideas' ? newIdeas(value.ideas) : value[k].items.length);
    };
    if (book) panels.docs = book.node;
    if (window.BBRuns) {
      const tabNode = () => bar.querySelector('#pj-tab-agents');
      panels.agents = window.BBRuns.panel({ projectId: current, go, paintTab: data => {
        const tab = tabNode();
        if (!tab) return;
        const live = data.runs.filter(r => r.status === 'running').length;
        const waiting = (data.questions || []).filter(q => q.bucket === 'open').length;
        tab.title = `${live ? 'агент работает' : 'агенты не работают'}; ждут вашего ответа: ${waiting}`;
        tab.replaceChildren(...[live ? el('span', { class: 'pj-tab-dot is-on ag-tab-live', 'aria-hidden': 'true' }) : null,
          el('span', {}, 'Агенты'),
          waiting || data.runs.length ? el('span', { class: 'pj-tab-n' + (waiting ? ' is-signal' : '') }, String(waiting || data.runs.length)) : null]
          .filter(Boolean));
      } });
    }
    if (hasWorkFiles) {
      panels.workbench = window.BBWorkbench.panel({ projectId: current, paintTab: info => {
        const tab = bar.querySelector('#pj-tab-workbench');
        if (!tab) return;
        tab.title = `файлов в работе: ${info.assets}; инструменты сейчас делают: ${info.live}; готово и ждёт вашего решения: ${info.previews}`;
        tab.replaceChildren(...[info.live ? el('span', { class: 'pj-tab-dot is-on', 'aria-hidden': 'true' }) : null,
          el('span', {}, 'Рабочие файлы'),
          info.previews ? el('span', { class: 'pj-tab-n is-signal' }, String(info.previews)) : null].filter(Boolean));
      } });
    }
    const stubSlot = same ? same.stubSlot : el('div', { class: 'tl-stubs' }); // future parts of the project's kit (stubs.js)
    const stubMeta = el('span', { class: 'cx-muted tl-stubs-meta' }, '');
    const stubWrap = same ? same.stubWrap : el('details', { class: 'cx-block tl-stubs-disclosure', hidden: true },
      el('summary', { class: 'wb-cap-summary' }, el('span', { class: 'wb-cap-summary-title' }, 'Эскизы будущих частей'), stubMeta),
      el('div', { class: 'wb-cap-body' }, stubSlot));
    const needed = kitLine(data.tools_summary), waits = ((data.tools_summary || {}).chosen || 0) > ((data.tools_summary || {}).connected || 0);
    // the form that connects an agent opens above the list: below it nobody sees that it has opened
    panels.tools = same ? same.panel : el('div', { class: 'tl' }, el('div', { class: 'tl-slot' }), waits ? needed : null, el('section', { class: 'tl-run' }, programsContent(current)), waits ? null : needed,
      el('section', { class: 'tl-run tl-act' }, actionsContent(current)),
      showChecks ? el('section', { class: 'tl-run tl-chk', id: 'pj-checks' }, checksContent(current)) : null,
      el('details', { class: 'cx-block tl-stubs-disclosure', open: agentsOpen, on: { toggle: ev => { agentsOpen = ev.target.open; } } },
        el('summary', { class: 'wb-cap-summary' }, el('span', { class: 'wb-cap-summary-title' }, 'Как настроены агенты'), el('span', { class: 'cx-muted' }, 'подключение, инструкции и доступ к программам')),
        el('div', { class: 'wb-cap-body tl-content' }, toolsContent(current))),
      orderBlock(brief), library?.node, stubWrap);
    toolsKept = { data, library, stubSlot, stubWrap, panel: panels.tools };
    const body = Object.entries(panels).map(([k, node]) => el('section', { class: 'pj-panel', role: 'tabpanel',
      id: `pj-panel-${k}`, 'aria-labelledby': `pj-tab-${k}`, 'data-panel': k }, node));
    Object.keys(panels).forEach((k, i) => { panels[k] = body[i]; });
    const torn = (data.journal_errors || []).length ? el('p', { class: 'cx-warn', 'data-journal': 'damaged' }, 'Журнал проекта повреждён: не читаются строки '
      + `${data.journal_errors.join(', ')}. То, что показано ниже, может быть неполным.`) : null;
    detail.appendChild(el('div', { class: 'pj' }, ...compact(head, torn), sectionPicker, nav, ...body));
    if (connOpen.has(current) && rowsById[current]) head.after(connectionBox(current));
    setTab(state.tab, false);
    // The tab's count is the project's own kit: programs, actions and checks are read with the agents' settings.
    loadTools(current);
    readKit(current, showChecks);
    addStubTabs({ bar, panels, state, setTab, stubSlot, stubWrap, sectionSelect, stubSections, host: detail.firstChild, hasWorkspace: hasWorkspace || hasConveyor });
  }

  // Future sections of a project page and future parts of its kit: stubs drawn by stubs.js. Nothing on them
  // works; a tab of its own is marked as a stub, a part of the kit is a short note with a link to its sketch.
  function addStubTabs({ bar, panels, state, setTab, stubSlot, stubWrap, sectionSelect, stubSections, host, hasWorkspace }) {
    if (!window.BBStubs) { if ((state.tab || '').startsWith('stub-')) setTab('now', false); return; }
    const openStub = id => window.BBTools && window.BBTools.openStub(id);
    window.BBStubs.load().then(data => {
      if (!bar.isConnected) return;
      data.stubs.filter(s => s.places.includes('project-tab') && !(hasWorkspace && s.tab === 'Производство')).forEach(s => {
        const id = `stub-${s.id}`;
        if (panels[id]) return;
        const tab = el.action({ role: 'tab', class: 'pj-tab pj-tab-stub', 'data-tab': id, id: `pj-tab-${id}`,
          'aria-controls': `pj-panel-${id}`, 'aria-selected': 'false', tabindex: '-1',
          title: `${s.tab} — заглушка: макет будущего раздела`, on: { click: () => setTab(id) } }, el('span', {}, s.tab));
        stubSections[id] = STUB_SECTION[s.tab] || 'tools';
        bar.appendChild(tab);
        const at = sectionSelect.querySelector(`[data-section="${stubSections[id]}"]`), option = el.option({ value: id }, `${s.tab} (макет)`);
        if (at.tagName === 'OPTGROUP') at.append(option); else at.after(option); // a section with one tab is a line, not a group
        panels[id] = el('section', { class: 'pj-panel', role: 'tabpanel', id: `pj-panel-${id}`, 'aria-labelledby': `pj-tab-${id}`,
          'data-panel': id, hidden: true }, window.BBStubs.sheet(s, { data, embedded: true, open: openStub }));
        host.appendChild(panels[id]);
      });
      const toolStubs = data.stubs.filter(s => s.places.includes('project-tools'));
      stubSlot.replaceChildren(...toolStubs.map(s => window.BBStubs.card(s, openStub)));
      if (stubWrap) {
        stubWrap.hidden = toolStubs.length === 0;
        const meta = stubWrap.querySelector('.tl-stubs-meta');
        if (meta) meta.textContent = toolStubs.length ? String(toolStubs.length) : '';
      }
      setTab(panels[state.tab] ? state.tab : 'now', false);
    }).catch(() => { if ((state.tab || '').startsWith('stub-')) setTab('now', false); });
  }

  // Opens in the «Инструменты» section when it is on the page; ``client`` preselects the client.
  // ``remove`` takes the connection back (programs that only keep the project's MCP server in their settings).
  function showAgentSetup({ client: preset, remove = false } = {}) {
    const detail = document.getElementById('cx-detail');
    const projectId = current;
    detail.querySelector('.cx-agent-setup')?.remove();
    // The two full connections, then the other agent programs found on this computer (from the tools data).
    const seen = ((toolsCache[projectId] || {}).value || {}).clients || [];
    const mcpOnly = new Set(seen.filter(c => c.mcp_only).map(c => c.client));
    const ids = [...new Set(['claude', 'codex', ...seen.map(c => c.client)])];
    const client = el('select', { id: 'cx-agent-client' }, ids.map(id => el.option({ value: id }, clientName(id))));
    const name = el('input', { id: 'cx-agent-name', type: 'text', value: 'claude', maxlength: '80' });
    if (preset && ids.includes(preset)) { client.value = preset; name.value = preset; }
    if (remove) client.disabled = true;
    const about = el('p', { class: 'cx-muted' });
    const explain = () => {
      about.textContent = remove ? 'Из настроек программы уйдёт только MCP-сервер этого проекта. Остальное в файле не меняется.'
        : mcpOnly.has(client.value) ? 'В настройки программы будет записан MCP-сервер проекта: агент в ней увидит задачи проекта и ваши изменения. Навыки и уведомления для неё не ставятся.'
          : 'Агент увидит задачи проекта и ваши правки, сможет брать работу и сдавать её вам. Для этого в настройки его программы добавятся навыки BuildBible, инструменты проекта (MCP) и уведомления (hooks).';
    };
    client.addEventListener('change', () => { name.value = client.value; explain(); });
    explain();
    // A program that is not on this computer can be written down for, and the owner knows that it is so.
    const missing = async id => {
      const found = !remove && window.BBRuns ? await window.BBRuns.foundAgents() : null;
      return Boolean(found && !found.unread && !found.some(a => a.client === id || a.shares === id));
    };
    const out = el('div');
    const base = `/api/connected/${encodeURIComponent(current)}/agent-setup`;
    const preview = async () => {
      out.replaceChildren(el('p', { class: 'cx-muted' }, 'Проверяю…'));
      try {
        const q = `client=${encodeURIComponent(client.value)}&agent=${encodeURIComponent(name.value.trim())}` + (remove ? '&remove=true' : '');
        const [r, absent] = await Promise.all([api(`${base}?${q}`), missing(client.value)]);
        const apply = el('button', { class: 'primary', 'data-act': 'apply' }, remove ? 'Отключить' : 'Подключить');
        apply.addEventListener('click', async () => {
          apply.disabled = true;
          try {
            const done = await api(base, { method: 'POST', body: JSON.stringify({ client: client.value, agent: name.value.trim(), remove }) });
            out.replaceChildren(el('h4', {}, 'Готово'),
              ...done.results.map(x => el('div', { class: 'cx-item' }, el('strong', {}, x.what), ' — ', x.status,
                x.command ? el('pre', { class: 'cx-pre' }, x.command.join(' ') + `\n(в папке ${x.cwd})`) : null)),
              ...done.notes.map(n => el('div', { class: 'cx-item cx-warn' }, n)),
              ...(mcpOnly.has(client.value) ? []
                : [el('p', { class: 'cx-muted' }, 'Перезапустите программу агента: новые настройки она читает при запуске.')]));
            toast(remove ? 'Агент отключён' : 'Агент подключён');
            loadTools(projectId, true);
            if (window.BBMachine) window.BBMachine.refresh();
          } catch (e) { toast(e.message, true); apply.disabled = false; }
        });
        out.replaceChildren(...(absent ? [el('p', { class: 'cx-warn', 'data-absent': client.value },
          `Программа ${clientName(client.value)} на этом компьютере не найдена. Сначала установите её. Можно подключить и заранее: она прочитает настройки, когда появится.`)] : []),
        el('h4', {}, 'Что изменится на этом компьютере'),
          ...r.changes.map(c => el('div', { class: 'cx-item' }, el('strong', {}, c.what.replace(/^skill /, 'навык ')),
            el('div', { class: 'cx-muted cx-detail' }, `${c.state}: ${c.where}`))),
          ...r.notes.map(n => el('div', { class: 'cx-item cx-warn' }, n)),
          el('p', { class: 'cx-muted' }, 'В репозиторий проекта ничего не пишется. Изменённые файлы настроек сохраняются с резервной копией.'),
          el('div', { class: 'cx-row' }, apply));
      } catch (e) { out.replaceChildren(el('div', { class: 'cx-item cx-warn' }, e.message)); }
    };
    const box = el('section', { class: 'cx-block cx-agent-setup' },
      el('h3', {}, remove ? 'Отключить агента' : 'Подключить агента'),
      about,
      el('div', { class: 'cx-row' },
        el('label', { for: 'cx-agent-client' }, 'Программа'), client,
        el('label', { for: 'cx-agent-name' }, 'Имя агента'), name,
        el('button', { class: 'secondary', on: { click: preview } }, 'Показать изменения'),
        el('button', { class: 'secondary', on: { click: () => box.remove() } }, 'Закрыть')),
      out);
    const slot = detail.querySelector('#pj-panel-tools .tl-slot');
    const bar = detail.querySelector('.pj-tabs');
    if (slot) slot.replaceChildren(box); else if (bar) bar.after(box); else detail.prepend(box);
    (bar || box).scrollIntoView({ block: 'start' });
    preview();
  }

  // A page that takes the project's place until it is closed: the wizard and the list of the tools to connect.
  let pageLoad = 0;
  function takePage() {
    const id = current;
    const request = ++pageLoad;
    const projectRequest = projectLoad;
    const view = document.getElementById('view-connected');
    const live = () => request === pageLoad && projectRequest === projectLoad
      && current === id && projectMode && view.classList.contains('active');
    const close = () => {
      if (!live()) return;
      ++pageLoad;
      delete kitReads[id]; // tools were connected or left out there
      openProject(id);
    };
    return { id, live, close, detail: document.getElementById('cx-detail') };
  }

  // The tools of the project and the button that connects them. ``offer``: go to the project when there is nothing to connect.
  function openKit({ name, saved = '', offer = false } = {}) {
    if (!window.BBKit) { toast('Список инструментов не загрузился — обновите страницу', true); return; }
    const { id, live, close, detail } = takePage();
    window.BBKit.open(detail, { projectId: id, name: name || (rowsById[id] || {}).name, saved, offer, isCurrent: live, onClose: close,
      onWizard: () => openWizard() });
    detail.scrollIntoView({ block: 'start' });
  }

  // The kit and an explicit route revision share the wizard and the owner's saved answers.
  async function openWizard({ keepRoute = true } = {}) {
    if (!window.BBWizard) { toast('Мастер не загрузился — обновите страницу', true); return; }
    const { id, live, close, detail } = takePage();
    try {
      const initial = await api(`/api/connected/${encodeURIComponent(id)}/wizard`);
      if (!live()) return;
      window.BBWizard.open(detail, { mode: 'existing', projectId: id, name: (rowsById[id] || {}).name, initial, keepRoute,
        isCurrent: live, onDone: () => { if (live()) openKit({ offer: true, saved: keepRoute ? 'Настройки сохранены.' : 'Маршрут согласован.' }); }, onClose: close });
      detail.scrollIntoView({ block: 'start' });
    } catch (e) { if (live()) toast(e.message, true); }
  }

  async function rescanProject(button) {
    const result = document.getElementById('cx-rescan-result');
    button.disabled = true;
    if (result) result.textContent = 'Смотрю проект…';
    try {
      const r = await api(`/api/connected/${encodeURIComponent(current)}/rescan`, { method: 'POST' });
      const q = r.canonical_queue;
      const text = 'Разбор обновлён: ' + (q ? `очередь задач — ${q}` : 'очередь задач не определена');
      toast(text);
      await openProject(current);
      const again = document.getElementById('cx-rescan-result');
      if (again) again.textContent = text;
    } catch (e) {
      toast(e.message, true);
      if (result) result.textContent = '';
      button.disabled = false;
    }
  }

  async function openProject(id, { fresh = false, preserveDraft = false } = {}) {
    const request = ++projectLoad;
    current = id;
    markNav();
    document.querySelectorAll('.cx-list-item').forEach(b => b.classList.toggle('active', b.dataset.id === id));
    if (fresh) delete kitReads[id];
    const detail = document.getElementById('cx-detail');
    if (!fresh && !(lastData && lastData.id === id)) detail.replaceChildren(el('p', { class: 'cx-muted' }, 'Загружаю проект…'));
    try {
      const [data, taskFile] = await Promise.all([api(`/api/connected/${encodeURIComponent(id)}`),
        api(`/api/connected/${encodeURIComponent(id)}/lists/tasks`).catch(() => null)]); // an older server: only the open tasks, from the brief
      data.task_list = taskFile;
      if (request !== projectLoad || current !== id) return;
      const cached = regCache[id];
      lastData = { id, data };
      // The form may have opened while the background request was in flight.
      if (preserveDraft && pageBusy()) { refreshProjectWhenQuiet(id); return; }
      render(data, cached ? cached.value : undefined);
      if (!cached || cached.stale || fresh) refreshRegisters(id);
    } catch (e) {
      if (request === projectLoad && current === id) {
        // A failed refresh must not replace an active form with an error
        // page. Re-read only once the owner has finished or cancelled it.
        if (preserveDraft && pageBusy()) { refreshProjectWhenQuiet(id); return; }
        detail.replaceChildren(el('p', { class: 'cx-warn' }, e.message));
      }
    }
  }

  function start() {
    if (!document.getElementById('view-connected')) return;
    document.querySelectorAll('.nav-item[data-view="connected"]').forEach(n => n.addEventListener('click', () => {
      if (openingProject) return;
      if (window.BBPlace) window.BBPlace.write({ kind: 'view', view: 'connected' });
      setMode(false);
      unmarkNav();
      loadList();
    }));
    document.addEventListener('bb:kit-done', ev => { delete kitReads[ev.detail.id]; });
    document.addEventListener('bb:soft-refresh', () => {
      Object.keys(kitReads).forEach(id => { delete kitReads[id]; }); // he asked for what is new
      refreshNav();
      const view = document.getElementById('view-connected');
      if (view && view.classList.contains('active')) {
        if (projectMode && current) refreshProjectWhenQuiet(current);
        else loadList();
      }
    });
    // The book of documents: an item of a list, a link or a note of the conveyor opens its page there.
    if (window.BBBook) {
      window.BBBook.bind({ show: openBook,
        changed: id => { if (id === current) movedOn('docs'); } });
    }
    // The wizard has made a project: open it like any other.
    document.addEventListener('bb:open-project', ev => showProject(ev.detail));
    // … and first of all offer the tools it was put together with.
    document.addEventListener('bb:open-kit', ev => showProject(ev.detail.id,
      { name: ev.detail.name, offer: true, saved: `Проект создан: ${ev.detail.folder}.` }));
    // The first steps: the form that connects an agent, on the page of the project.
    document.addEventListener('bb:connect-agent', async ev => {
      await showProject(ev.detail.id);
      if (current !== ev.detail.id || !openTab) return;
      openTab('tools');
      showAgentSetup({ client: ev.detail.client });
    });
    document.addEventListener('bb:agent-run', ev => {
      if (!ev.detail || ev.detail.projectId !== current) return;
      if (openTab) openTab('agents');
      const agents = document.querySelector('#pj-panel-agents .ag');
      if (agents && agents.reload) agents.reload();
    });
    document.querySelectorAll('.nav-item[data-view="attention"]').forEach(n => n.addEventListener('click', () => {
      unmarkNav();
      window.BBHome.open();
    }));
    const search = document.getElementById('nav-search');
    if (search) {
      search.addEventListener('input', () => filterNav(search.value));
    }
    // Orders left without the PC went through: the PC is back, read the projects again (V-112).
    window.addEventListener('bb-pc-back', () => {
      const retry = document.querySelector('#workspace-status:not([hidden]) .nav-retry');
      if (retry) retry.click();
    });
    // Restore the owner's last place; on a fresh start no project is chosen, that is the main page (his word 24.12.2026).
    const savedPlace = window.BBPlace && window.BBPlace.initial;
    const last = lastRows();
    // A screen of the menu stands over the project he had chosen: the name at the top is that of the project from the start.
    const over = savedPlace && savedPlace.kind !== 'project' ? savedPlace.project : null;
    if (over && last.some(r => r.id === over)) choose(over);
    const initialList = ++listLoad;
    if (last.length) tellRows(last);
    if (!savedPlace) home();  // it does not need the list, which may take the Studio seconds
    // The page he left is read beside the list, not after it, when the project was there the last time.
    const ahead = savedPlace && savedPlace.kind === 'project' && last.some(r => r.id === savedPlace.projectId) ? savedPlace.projectId : null;
    refreshNav(0, rows => {
      if (ahead) {
        if (current === ahead && onPage() && !rows.some(r => r.id === ahead)) home(); // it was taken off the list meanwhile
        else markNav();
        return;
      }
      if (initialList !== listLoad) return;
      if (over) choose(rows.some(r => r.id === over) ? over : null);
      markNav();
      // a new Studio has nothing to wait for: it begins with the first steps
      if (!savedPlace && !rows.length && document.getElementById('view-attention').classList.contains('active')) window.BBFirstSteps.begin();
      if (savedPlace && ['stub', 'stubs'].includes(savedPlace.kind)) {
        return; // toolview.js restores this screen of the menu
      }
      if (savedPlace && savedPlace.kind === 'view' && savedPlace.view && savedPlace.view !== 'connected') {
        return; // studio.js restores this menu view
      }
      if (document.getElementById('view-connected').classList.contains('active')) {
        if (savedPlace && savedPlace.kind === 'view' && savedPlace.view === 'connected') {
          setMode(false); loadList();
        } else if (savedPlace && savedPlace.kind === 'project' && savedPlace.projectId && rows.some(r => r.id === savedPlace.projectId)) {
          showProject(savedPlace.projectId);
        } else if (rows.length) {
          home();
        } else {
          setMode(false); loadList();
        }
      }
    });
    if (ahead) showProject(ahead);
  }
  // The main page (home.js) is built of the same parts.
  window.BBConnected.page = { el, api, toast, composer, unsaved, pageState, listState, viewFile, showProject, renderPush, refreshNav, navSoon };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
