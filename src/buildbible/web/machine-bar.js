// Machine bar: is the computer busy and with what, memory, video memory and disk, jobs of all projects,
// agent clients, the owner's services, findings of the daily look-over and «Остановить всё».
// Owner only (every /api route needs his session). Data is shown as text only (el(), textContent).
(function () {
  'use strict';

  const POLL_MS = 5000;
  const AGENT_STATE = {
    connected: ['подключён', 'Навыки BuildBible на месте.'],
    stale: ['устарел', 'Навыки или hooks BuildBible устарели: нажмите «Обновить» у любого проекта ниже.'],
    not_connected: ['не подключён', 'Программа найдена, но ни к одному проекту ещё не подключена: выберите проект ниже.'],
    found: ['найден', 'Программа есть на этом компьютере; подключение из BuildBible для неё ещё не сделано.'],
    absent: ['не установлен', 'Программа не найдена на этом компьютере.'],
  };
  const SERVICE_STATE = { running: 'работает', starting: 'запускается', stopped: 'остановлена' };

  let bar = null, cells = {}, timer = null, panel = null, panelOf = null, panelAnchor = null, dialog = null, last = null;

  const el = globalThis.BBControls.shell;

  async function api(path, options = {}) {
    const res = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(typeof body.detail === 'string' ? body.detail : (res.statusText || 'Ошибка'));
      err.status = res.status;
      throw err;
    }
    return body;
  }

  const toast = globalThis.BBControls.toastFor(4500);

  const { plural } = window.BBWords;
  const gb = x => (x >= 10 ? Math.round(x) : Math.round(x * 10) / 10).toLocaleString('ru-RU');
  const clock = iso => {
    if (!iso) return '';
    const d = new Date(iso);
    return isNaN(d) ? '' : d.toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  };

  // ---- the bar ----------------------------------------------------------------------------------------

  // In a window that is not wide the words of the cells give way to these signs; the words are in the tips and in the
  // panel of «Компьютер», which lists every cell.
  const SIGNS = {
    gpuload: 'M1.5 4.5h13v7h-13zM4 11.5v2M8 11.5v2M12.2 8a2.2 2.2 0 1 1-4.4 0 2.2 2.2 0 0 1 4.4 0M3.5 7v2',
    gpu: 'M4.5 4.5h7v7h-7zM6.5 2v2.5M9.5 2v2.5M6.5 11.5V14M9.5 11.5V14M2 6.5h2.5M2 9.5h2.5M11.5 6.5H14M11.5 9.5H14',
    ram: 'M1.5 4.5h13v6h-13zM4 6.5v2M7 6.5v2M10 6.5v2M13 6.5v2M3 10.5V13M6 10.5V13M10 10.5V13M13 10.5V13',
    disk: 'M2.5 4c0-1.1 2.5-2 5.5-2s5.5.9 5.5 2-2.5 2-5.5 2-5.5-.9-5.5-2v8c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2V4M2.5 8c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2',
    jobs: 'M2 3.5h2M2 8h2M2 12.5h2M6.5 3.5H14M6.5 8H14M6.5 12.5H14',
    agents: 'M10.5 5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0M3 14c0-3 2.2-4.8 5-4.8s5 1.8 5 4.8',
    services: 'M6 1.5V5M10 1.5V5M4 5h8v2.5a4 4 0 0 1-8 0zM8 11.5v3',
  };
  function sign(name) {
    if (!SIGNS[name]) return null;
    const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), path = document.createElementNS(NS, 'path');
    svg.setAttribute('viewBox', '0 0 16 16'); svg.setAttribute('class', 'mb-sign'); svg.setAttribute('aria-hidden', 'true');
    path.setAttribute('d', SIGNS[name]);
    svg.append(path);
    return svg;
  }

  function cell(name, label, opts = {}) {
    const value = el('span', { class: 'mb-value' });
    const meter = opts.meter ? el('span', { class: 'mb-meter', 'aria-hidden': 'true' }, el('span', { class: 'mb-fill' })) : null;
    const tag = opts.button ? 'button' : 'div';
    const node = el(tag, { class: `mb-cell mb-${name}` + (opts.button ? ' mb-btn' : ''), type: opts.button ? 'button' : null,
      'aria-haspopup': opts.popup ? 'dialog' : null, 'aria-expanded': opts.popup ? 'false' : null },
    sign(name), el('span', { class: 'mb-label' }, opts.short ? [el('span', { class: 'mb-long' }, label), el('span', { class: 'mb-short' }, opts.short)] : label), value, meter);
    cells[name] = { node, value, meter, label: node.querySelector('.mb-label') };
    return node;
  }

  function build() {
    const header = document.querySelector('header.studio-header');
    if (!header || document.getElementById('machine-bar')) return false;
    cells = {};
    const stop = el('button', { class: 'mb-stop', type: 'button', hidden: true,
      title: 'Остановить все задания и запуски агентов, которые запустила BuildBible' }, el('span', { class: 'mb-full' }, 'Остановить всё'), el('span', { class: 'mb-brief' }, 'Стоп'));
    stop.addEventListener('click', openStopDialog);
    const services = cell('services', 'Службы', { button: true, popup: true });
    services.addEventListener('click', ev => { ev.stopPropagation(); togglePanel('services'); });
    const agents = cell('agents', 'Агенты', { button: true, popup: true });
    agents.addEventListener('click', ev => { ev.stopPropagation(); togglePanel('agents'); });
    const disk = cell('disk', 'Диск', { meter: true, button: true, popup: true });
    const jobs = cell('jobs', 'Задания', { button: true, popup: true });
    for (const [name, node] of [['disk', disk], ['jobs', jobs]])
      node.addEventListener('click', ev => { ev.stopPropagation(); togglePanel(name); });
    const status = cell('status', 'Компьютер', { button: true, popup: true });
    const gpuload = cell('gpuload', 'Видеокарта', { short: 'GPU', meter: true, button: true, popup: true });
    const gpu = cell('gpu', 'Видеопамять', { short: 'VRAM', meter: true, button: true, popup: true });
    const ram = cell('ram', 'Память', { short: 'RAM', meter: true, button: true, popup: true });
    status.addEventListener('click', ev => { ev.stopPropagation(); togglePanel('status', status); });
    for (const node of [gpuload, gpu])
      node.addEventListener('click', ev => { ev.stopPropagation(); togglePanel('gpu', node); });
    ram.addEventListener('click', ev => { ev.stopPropagation(); togglePanel('ram', ram); });
    bar = el('div', { id: 'machine-bar', class: 'mb', role: 'region', 'aria-label': 'Состояние компьютера' },
      status, gpuload, gpu, ram,
      disk, jobs, agents, services, stop);
    cells.stop = { node: stop };
    const narrow = window.matchMedia('(max-width: 600px)');
    const place = () => {
      closePanel();
      if (narrow.matches) document.getElementById('nav-machine').append(bar);
      else header.querySelector('.brand').after(bar);
    };
    place();
    narrow.addEventListener('change', place);
    const watch = new ResizeObserver(() => { fit(); seatPanel(); });
    watch.observe(header);
    watch.observe(bar);  // the buttons beside it come later and take some of its place
    document.fonts.addEventListener('loadingdone', fit);  // so do the letters of the Studio, and they are wider
    return true;
  }

  // Words of a value that are dropped when the window is not wide: «10 из 16 ГБ» → «10 из 16».
  const wide = text => el('span', { class: 'mb-wide' }, text);

  function setMeter(c, share) {
    if (!c.meter) return;
    const v = Math.max(0, Math.min(1, share || 0));
    c.meter.firstChild.style.width = (v * 100).toFixed(1) + '%';
    c.meter.dataset.level = v >= 0.92 ? 'high' : v >= 0.8 ? 'warm' : 'calm';
  }

  function renderStatus(s) {
    const c = cells.status, lock = s.gpu_lock, j = s.jobs, runs = s.runs.running;
    // The word gives way last, the coloured dot stays: the name of the button still says it.
    const state = word => { c.node.setAttribute('aria-label', `Компьютер ${word}`); return el('b', {}, el('span', { class: 'mb-say' }, word)); };
    c.value.replaceChildren();
    c.node.classList.toggle('busy', !!s.busy);
    if (lock) {
      const what = [lock.operation || 'задание', lock.project].filter(Boolean).join(', ');
      c.value.append(state('занят'), ' ', el('span', { class: 'mb-what' }, what));
      c.node.title = `Блокировку GPU BuildBible держит задание ${lock.job}` + (lock.who ? ` (${lock.who})` : '') +
        (lock.since ? `, с ${clock(lock.since)}` : '') + (lock.this_studio ? '' : `. Процесс ${lock.pid} — не эта Студия (например, агент)`);
    } else if (s.busy) {
      const parts = [];
      if (j.running) parts.push(`${j.running} ${plural(j.running, 'задание', 'задания', 'заданий')}`);
      if (runs) parts.push(runs === 1 ? 'агент работает' : `${runs} агента работают`);
      c.value.append(state('занят'), ' ', el('span', { class: 'mb-what' }, parts.join(', ')));
      c.node.title = 'Работают задания или агенты BuildBible. Загрузка видеокарты — в ячейке «Видеокарта»; загрузка процессора не измеряется.';
    } else {
      c.value.append(state('свободен'));
      c.node.title = 'Нет активных заданий и запусков агентов BuildBible. Загрузка видеокарты — в ячейке «Видеокарта»; загрузка процессора не измеряется.';
    }
  }

  function renderResources(s) {
    const gl = cells.gpuload;
    if (s.gpu_load && s.gpu_load.length) {
      const top = s.gpu_load.reduce((a, b) => (b.util_percent > a.util_percent ? b : a), s.gpu_load[0]);
      gl.value.textContent = `${top.util_percent} %`;
      gl.node.title = 'Загрузка видеокарты сейчас:\n' + s.gpu_load.map(x => `${x.name}: ${x.util_percent} %`).join('\n');
      setMeter(gl, top.util_percent / 100);
      gl.node.classList.remove('mb-off');
    } else {
      gl.value.textContent = 'нет данных';
      gl.node.title = 'Загрузка видеокарты показывается для карт NVIDIA (программа nvidia-smi не ответила или не найдена)';
      setMeter(gl, 0);
      gl.node.classList.add('mb-off');
    }
    const g = cells.gpu;
    if (s.gpu && s.gpu.length) {
      const used = s.gpu.reduce((n, x) => n + x.used_gb, 0), total = s.gpu.reduce((n, x) => n + x.total_gb, 0);
      g.value.replaceChildren(`${gb(used)} из ${gb(total)}`, wide(' ГБ'));
      g.node.title = 'Видеопамять\n' + s.gpu.map(x => `${x.name}: занято ${gb(x.used_gb)} из ${gb(x.total_gb)} ГБ`).join('\n');
      setMeter(g, total ? used / total : 0);
      g.node.classList.remove('mb-off');
    } else {
      g.value.textContent = 'нет данных';
      g.node.title = 'Видеопамять показывается для карт NVIDIA (программа nvidia-smi не ответила или не найдена)';
      setMeter(g, 0);
      g.node.classList.add('mb-off');
    }
    const r = cells.ram;
    if (s.memory) {
      r.value.replaceChildren(`${gb(s.memory.used_gb)} из ${gb(s.memory.total_gb)}`, wide(' ГБ'));
      r.node.title = `Оперативная память: занято ${gb(s.memory.used_gb)} из ${gb(s.memory.total_gb)} ГБ`;
      setMeter(r, s.memory.used_gb / s.memory.total_gb);
    } else { r.value.textContent = 'нет данных'; setMeter(r, 0); }
    const d = cells.disk;
    if (s.disk) {
      const drive = (s.disk.drive || '').replace(/[\\/]+$/, '') || '/';
      d.label.textContent = `Диск ${drive}`;
      d.value.replaceChildren(wide('свободно '), `${gb(s.disk.free_gb)} ГБ`);
      d.node.title = `Диск с данными BuildBible: свободно ${gb(s.disk.free_gb)} из ${gb(s.disk.total_gb)} ГБ`;
      setMeter(d, s.disk.total_gb ? 1 - s.disk.free_gb / s.disk.total_gb : 0);
    } else { d.value.textContent = 'нет данных'; setMeter(d, 0); }
  }

  function renderJobs(s) {
    const c = cells.jobs, j = s.jobs;
    c.value.replaceChildren();
    const parts = [];
    if (j.running) parts.push(el('span', { class: 'mb-n run' }, String(j.running), el('span', { class: 'mb-say' }, ` ${plural(j.running, 'идёт', 'идут', 'идут')}`)));
    if (j.queued) parts.push(el('span', { class: 'mb-n' }, String(j.queued), el('span', { class: 'mb-say' }, ' в очереди')));
    if (j.failed) parts.push(el('span', { class: 'mb-n bad' }, String(j.failed), el('span', { class: 'mb-words' }, ` не ${plural(j.failed, 'закончилось', 'закончились', 'закончились')}`)));
    if (!parts.length) parts.push(el('span', { class: 'mb-quiet' }, 'нет'));
    parts.forEach((p, i) => { if (i) c.value.append(', '); c.value.append(p); });
    c.node.title = 'Задания всех подключённых проектов' + (j.running ? `; идут: ${j.running}` : '') + (j.queued ? `; в очереди: ${j.queued}` : '') + (j.failed ? `; не закончились: ${j.failed}` : '') + (j.waiting_gpu ? `; ждут видеокарту: ${j.waiting_gpu}` : '') +
      (j.failed ? '. Нажмите: почему не закончились и что с ними делать' : '');
  }

  // ---- jobs that did not finish: what it was, why it stopped, and the owner's two moves -----------------

  const failedKey = f => ({ project: f.project_id, job: f.job });

  function failedRow(f, done) {
    const act = (label, title, path, body, cls) => {
      const b = el('button', { class: `${cls} small`, type: 'button', title }, label);
      b.addEventListener('click', async ev => {
        ev.stopPropagation();
        b.disabled = true;
        try { await api(path, { method: 'POST', body: JSON.stringify(body) }); done(); } catch (e) { b.disabled = false; toast(e.message, true); }
      });
      return b;
    };
    return el('div', { class: 'mb-fail' },
      el('div', { class: 'mb-fail-tx' }, el('b', {}, f.operation),
        el('small', {}, [f.project, `запустил ${f.who}`, clock(f.at)].filter(Boolean).join(', ')),
        el('span', f.said ? { title: f.said } : {}, `Почему: ${f.why}`), el('small', {}, f.hint)),
      el('div', { class: 'mb-fail-acts' },
        f.can_again ? act('Запустить снова', 'То же задание на тех же файлах', '/api/machine/failures/again', failedKey(f), 'primary') : null,
        act('Убрать', 'Убрать из списка. Запись в журнале останется', '/api/machine/failures/away', { jobs: [failedKey(f)] }, 'secondary')));
  }

  // One cause often stops several jobs at once: they can be put away together.
  function failedList(rows, done) {
    if (!rows.length) return [];
    const all = el('button', { class: 'secondary small', type: 'button' }, 'Убрать все');
    all.addEventListener('click', async ev => {
      ev.stopPropagation();
      all.disabled = true;
      try { await api('/api/machine/failures/away', { method: 'POST', body: JSON.stringify({ jobs: rows.map(failedKey) }) }); done(); }
      catch (e) { all.disabled = false; toast(e.message, true); }
    });
    return [el('div', { class: 'mb-fail-h' }, el('h5', { class: 'mb-panel-sub' }, `Не закончились: ${rows.length}`), rows.length > 1 ? all : null),
      ...rows.map(f => failedRow(f, done))];
  }

  const agentWord = a => (AGENT_STATE[a.state] || [a.state, ''])[0];
  const workingNow = s => new Set((s.runs.items || []).map(r => r.runner_title));

  // How many of the programs found here are connected; the names and the details open by a click.
  function renderAgents(s) {
    const c = cells.agents, all = s.agents || [], working = workingNow(s);
    const found = all.filter(a => a.found);
    const linked = found.filter(a => a.state === 'connected').length;
    c.value.replaceChildren(found.length ? `${linked} из ${found.length}` : 'нет');
    c.node.classList.toggle('working', found.some(a => working.has(a.title)));
    c.node.title = found.length ? 'Агенты на этом компьютере\n' + found.map(a => `${a.title}: ${agentWord(a)}` + (working.has(a.title) ? ', выполняет поручение' : '')).join('\n')
      : 'Программ-агентов на этом компьютере не найдено';
  }

  function renderServices(s) {
    const c = cells.services, list = s.services || [];
    const up = list.filter(x => x.state === 'running').length;
    c.value.replaceChildren(list.length ? `${up} из ${list.length}` : 'нет');
    c.node.title = s.services_error ? `Реестр служб не читается: ${s.services_error}`
      : list.length ? 'Службы\n' + list.map(x => `${x.title}: ${SERVICE_STATE[x.state] || x.state}`).join('\n')
        : 'Службы (например, локальный генератор картинок) пока не добавлены';
  }

  // The main page shows what the look-over found and what did not finish: its item in the menu says how many.
  const renderFindings = s => navBadge(((s.checks && s.checks.count) || 0) + s.jobs.failed);

  /** How much the cells of the bar say: from everything (none of the steps) down to what still stands on one line. */
  const STEPS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11].map(n => `is-${n}`);
  function fit() {
    if (!bar) return;
    bar.classList.remove(...STEPS);
    if (!bar.closest('.studio-header') || !bar.getClientRects().length) return;  // inside the menu of a phone there is room for all; a bar left with no width at all is still seen
    const gap = parseFloat(getComputedStyle(bar).columnGap) || 0, said = cells.status.value;
    const lacks = () => {
      const seen = [...bar.children].filter(c => c.offsetWidth && !c.classList.contains('mb-panel'));
      return said.scrollWidth > said.clientWidth || seen.reduce((sum, c) => sum + c.offsetWidth + (parseFloat(getComputedStyle(c).marginLeft) || 0), gap * (seen.length - 1)) > bar.clientWidth;
    };
    for (const step of STEPS) { if (!lacks()) return; bar.classList.add(step); }
  }

  function render(s) {
    last = s;
    if (panelOf === 'agents') fillAgents();
    if (panelOf === 'disk' || panelOf === 'jobs') fillReadOnlyPanel();
    if (panelOf === 'gpu' || panelOf === 'ram' || panelOf === 'status') fillResourcePanel();
    renderStatus(s);
    renderResources(s);
    renderJobs(s);
    renderAgents(s);
    renderServices(s);
    renderFindings(s);
    const something = s.jobs.running + s.jobs.queued + s.runs.running > 0 || !!s.gpu_lock;
    cells.stop.node.hidden = !something; // nothing runs — nothing to stop
    fit();
    const host = document.getElementById('mb-attention');
    if (host && host.offsetParent && host.dataset.count !== String(s.checks.count)) renderAttention();
    document.dispatchEvent(new CustomEvent('bb:machine', { detail: s })); // what runs, waits and did not finish: the main page shows it (home.js)
  }

  async function refresh() {
    clearTimeout(timer);
    try {
      const s = await api('/api/machine/status');
      if (!bar && !build()) return;
      render(s);
      bar.classList.remove('mb-stale');
    } catch (e) {
      if (e.status === 401 || e.status === 403) { // not the owner: no bar, no polling
        if (bar) bar.hidden = true;
        document.dispatchEvent(new CustomEvent('bb:machine', { detail: null }));
        return;
      }
      if (bar) bar.classList.add('mb-stale'); // the Studio is not answering: the numbers are old
      document.dispatchEvent(new CustomEvent('bb:machine', { detail: { lost: true } }));
    }
    timer = setTimeout(tick, POLL_MS);
  }
  function tick() { if (!document.hidden) refresh(); else timer = setTimeout(tick, POLL_MS); }

  // ---- services panel ---------------------------------------------------------------------------------

  function closePanel() {
    if (!panel) return;
    panel.remove();
    panel = null;
    (panelAnchor || cells[panelOf]?.node)?.setAttribute('aria-expanded', 'false');
    panelAnchor = null;
    panelOf = null;
  }

  async function serviceAction(id, action, title) {
    const words = { start: ['Запускаю', 'запущена', 'подключена (уже работала)'], stop: ['Останавливаю', 'остановлена'],
      free: ['Прошу освободить память', 'освободила память'] };
    try {
      const r = await api(`/api/services/${encodeURIComponent(id)}/${action}`, { method: 'POST' });
      if (action === 'start') toast(`«${title}» ${r.result === 'attached' ? words.start[2] : words.start[1]}.`);
      else if (action === 'stop') toast(r.result === 'stopped' ? `«${title}» остановлена.` : `«${title}» не остановилась — проверьте её вручную.`, r.result !== 'stopped');
      else toast(r.freed ? `«${title}» освободила видеопамять.` : `«${title}» не ответила на просьбу.`, !r.freed);
    } catch (e) { toast(e.message, true); }
    await fillPanel();
    refresh();
  }

  async function fillPanel() {
    if (!panel || panelOf !== 'services') return;
    let list;
    try { list = (await api('/api/services')).services.filter(sv => sv.kind !== 'page'); } catch (e) {
      panel.replaceChildren(el('p', { class: 'mb-panel-note' }, e.message)); return;
    }
    if (!panel || panelOf !== 'services') return;
    const rows = list.map(sv => {
      const acts = [];
      if (sv.per_project && sv.state !== 'running')
        acts.push(el('span', { class: 'mb-panel-note' }, 'запускается со страницы проекта'));
      else if (sv.state !== 'running' && !sv.started_by_us && sv.can_start)
        acts.push(el('button', { class: 'secondary small', type: 'button', on: { click: () => serviceAction(sv.id, 'start', sv.title) } }, 'Запустить'));
      if (sv.state !== 'running' && !sv.can_start && !sv.started_by_us)
        acts.push(el('span', { class: 'mb-panel-note' }, 'нет команды запуска'));
      if (sv.state === 'running' && sv.can_free)
        acts.push(el('button', { class: 'secondary small', type: 'button', on: { click: () => serviceAction(sv.id, 'free', sv.title) } }, 'Освободить память'));
      if (sv.started_by_us)
        acts.push(el('button', { class: 'secondary small mb-danger', type: 'button', on: { click: () => serviceAction(sv.id, 'stop', sv.title) } }, 'Остановить'));
      const origin = sv.started_by_us ? 'запустила BuildBible' : sv.attached ? 'запущена не BuildBible — её не останавливаем' : '';
      return el('div', { class: 'mb-svc', 'data-state': sv.state },
        el('span', { class: 'mb-dot', 'aria-hidden': 'true' }),
        el('span', { class: 'mb-svc-name' }, sv.title, el('small', {}, [SERVICE_STATE[sv.state] || sv.state, origin].filter(Boolean).join(', '))),
        el('span', { class: 'mb-svc-acts' }, acts));
    });
    panel.replaceChildren(
      el('h4', {}, 'Службы на этом компьютере'),
      ...(rows.length ? rows : [el('p', { class: 'mb-panel-note' },
        'Служб пока нет. Они появляются здесь, когда программу добавляют на страницу проекта, в «Инструменты».')]),
      el('p', { class: 'mb-panel-note' }, 'Если служба уже работала до BuildBible, она просто подключается. Останавливает BuildBible только то, что запустила сама.'));
  }

  // ---- agents panel: every agent program of the catalog; a click opens its card ------------------------

  let agentOpen = null; // the client id whose card is open in the panel

  function markIcon(a) {
    const m = a.mark;
    if (!m || !m.paths || !m.paths.length) {
      return el('span', { class: 'mb-agent-logo mb-agent-initials', 'aria-hidden': 'true' },
        (a.title || '?').replace(/[^\p{L}\p{N}]/gu, '').slice(0, 2).toUpperCase());
    }
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', m.viewBox);
    svg.setAttribute('class', 'mb-agent-logo');
    svg.setAttribute('aria-hidden', 'true');
    if (m.color) svg.style.color = m.color;
    m.paths.forEach(d => { const p = document.createElementNS(NS, 'path'); p.setAttribute('d', d); p.setAttribute('fill', 'currentColor'); svg.appendChild(p); });
    return svg;
  }

  function agentRow(a, working) {
    const facts = [agentWord(a)];
    if (working.has(a.title)) facts.push('сейчас выполняет поручение');
    if (a.skills && a.state !== 'not_connected') facts.push(`навыки BuildBible: ${a.skills.same} из ${a.skills.total}`);
    const linked = connectedIds(a).size;
    if (linked) facts.push(`подключён к ${linked} ${plural(linked, 'проекту', 'проектам', 'проектам')}`);
    return el.action({ class: 'mb-svc mb-agent-row mb-agent-open' + (working.has(a.title) ? ' working' : ''),
      'data-state': a.state, title: `Настройки: ${a.title}`, on: { click: () => openAgent(a.client) } },
      el('span', { class: 'mb-dot', 'aria-hidden': 'true' }),
      el('span', { class: 'mb-svc-name' }, el('span', { class: 'mb-agent-title' }, markIcon(a), a.title),
        a.gives ? el('span', { class: 'mb-agent-gives' }, ` — ${a.gives}`) : null, el('small', {}, facts.join(' · '))),
      el('span', { class: 'mb-svc-acts' }, el('span', { class: 'mb-agent-go' }, 'Настроить')));
  }

  // A program BuildBible cannot connect to, or one that is not on this computer: one short line, also a button.
  function plainRow(a) {
    return el.action({ class: 'mb-svc mb-agent-row mb-agent-open mb-agent-plain',
      'data-state': a.state, title: `Подробнее: ${a.title}`, on: { click: () => openAgent(a.client) } },
      el('span', { class: 'mb-dot', 'aria-hidden': 'true' }),
      el('span', { class: 'mb-svc-name' }, el('span', { class: 'mb-agent-title' }, markIcon(a), a.title),
        a.gives ? el('span', { class: 'mb-agent-gives' }, ` — ${a.gives}`) : null),
      el('span', { class: 'mb-svc-acts' }, el('span', { class: 'mb-agent-go' }, 'Подробнее')));
  }

  // Only projects of the Studio count; a BuildBible server of another kind in the program's settings
  // (the machine-wide «profile» one) is named apart in the card.
  // A program that only keeps MCP servers counts the projects written in its own settings; one that
  // shares another's settings (``shares``) is connected there too, and the card says so apart.
  const connectedIds = a => {
    const known = new Set(((last && last.projects) || []).map(p => p.id));
    return new Set((a.can_remove ? a.mcp_project_ids || [] : a.project_ids || []).filter(id => known.has(id)));
  };

  function openAgent(client) {
    agentOpen = client;
    fillAgents(true);
    if (panel) panel.scrollTop = 0;
  }

  // The card of one agent program: what it is, whether it is here, and per connected project — connect it,
  // take the connection back or bring its skills up to date. Every change is shown first and done on «Подтвердить».
  function agentCard(a) {
    const projects = (last && last.projects) || [];
    const linked = connectedIds(a);
    const shared = new Set(a.shares ? a.project_ids || [] : []);
    const sharedBy = a.shares ? ((last.agents || []).find(x => x.connector === a.shares) || {}).title || a.shares : '';
    const facts = [agentWord(a)];
    if (a.skills && a.state !== 'not_connected') facts.push(`навыки BuildBible: ${a.skills.same} из ${a.skills.total}`);
    // «О программе» says the rest; a program that only keeps the MCP server has no skills to speak of
    const hint = a.note || (a.found && a.setup && !(a.can_remove && a.state === 'connected') ? (AGENT_STATE[a.state] || ['', ''])[1] : '');
    const rows = [];
    if (a.found && a.setup) {
      rows.push(el('h5', { class: 'mb-panel-sub' }, 'Проекты'));
      if (!projects.length) rows.push(el('p', { class: 'mb-panel-note' }, 'Подключённых к BuildBible проектов пока нет.'));
      [...projects.filter(p => linked.has(p.id)), ...projects.filter(p => !linked.has(p.id))] // connected first
        .forEach(p => rows.push(projectRow(a, p, linked.has(p.id), shared.has(p.id) ? sharedBy : '')));
      const strangers = (a.projects || []).filter(n => !projects.some(p => p.name === n));
      if (strangers.length) rows.push(el('p', { class: 'mb-panel-note' }, `Ещё уведомления получает для папок вне списка Студии: ${strangers.join(', ')}.`));
      const servers = (a.mcp_project_ids || []).filter(id => !projects.some(p => p.id === id));
      if (servers.length) rows.push(el('p', { class: 'mb-panel-note' }, `Ещё в её настройках MCP: ${servers.map(id => `buildbible-${id}`).join(', ')} — не проект из списка Студии.`));
      rows.push(el('p', { class: 'mb-panel-note' }, a.can_remove
        ? 'В настройки программы записывается только MCP-сервер проекта: агент видит задачи проекта и ваши изменения.'
        : 'Агент получает навыки BuildBible, инструменты проекта (MCP) и уведомления о ваших изменениях. После подключения перезапустите программу.'));
    }
    const about = [];
    about.push(a.found ? 'Найдена на этом компьютере.' : `Не найдена на этом компьютере${a.looks_for && a.looks_for.length ? ` (BuildBible ищет: ${a.looks_for.join(', ')})` : ''}.`);
    if (a.found && !a.setup) about.push('Подключать её к проектам BuildBible пока не умеет: у этой программы нет известного ей места для настроек MCP.');
    if (a.shares) about.push('Пользуется настройками другой программы-агента и подключается вместе с ней.');
    if (a.actors && a.actors.length) about.push(`В журналах проектов её записи подписаны: ${a.actors.join(', ')}.`);
    return [
      el.action({ class: 'mb-back', on: { click: () => { agentOpen = null; fillAgents(true); } } }, '← Все агенты'),
      el('div', { class: 'mb-agent-head', 'data-state': a.state },
        markIcon(a),
        el('div', {}, el('h4', {}, a.title), a.gives ? el('div', { class: 'mb-agent-gives' }, a.gives) : null,
          el('small', { class: 'mb-agent-facts' }, el('span', { class: 'mb-dot', 'aria-hidden': 'true' }), facts.join(' · ')))),
      hint ? el('p', { class: 'mb-panel-note' }, hint) : null,
      ...rows,
      el('h5', { class: 'mb-panel-sub' }, 'О программе'),
      ...about.map(t => el('p', { class: 'mb-panel-note' }, t)),
      el('p', { class: 'mb-panel-note' }, 'Вошли ли вы в программу, BuildBible не проверяет.'),
    ].filter(Boolean);
  }

  // ``sharedBy``: the program whose settings this one shares and that is connected to the project.
  function projectRow(a, p, on, sharedBy) {
    const out = el('div', { class: 'mb-agent-out' });
    let word, act = null;
    if (!on) {
      word = sharedBy ? `через ${sharedBy} подключён; MCP-сервер в её собственных настройках не записан` : 'не подключён';
      act = ['Подключить', false];
    } else if (a.can_remove) { word = 'подключён'; act = ['Отключить', true]; }
    else if (a.state === 'stale') { word = 'подключён, навыки устарели'; act = ['Обновить', false]; }
    else word = 'подключён';
    const button = act ? el.action({ class: 'secondary small' + (act[1] ? ' mb-danger' : ''),
      on: { click: () => previewSetup(a, p, act[1], out, button) } }, act[0]) : null;
    return el('div', { class: 'mb-svc mb-agent-proj', 'data-state': on ? 'connected' : 'not_connected', 'data-project': p.id },
      el('span', { class: 'mb-dot', 'aria-hidden': 'true' }),
      el('span', { class: 'mb-svc-name' }, p.name, el('small', {}, word)),
      el('span', { class: 'mb-svc-acts' }, button),
      out);
  }

  async function previewSetup(a, p, remove, out, button) {
    const base = `/api/connected/${encodeURIComponent(p.id)}/agent-setup`;
    const q = `client=${encodeURIComponent(a.setup)}&agent=${encodeURIComponent(a.setup)}` + (remove ? '&remove=true' : '');
    button.disabled = true;
    out.replaceChildren(el('p', { class: 'mb-panel-note' }, 'Проверяю, что изменится…'));
    let plan;
    try { plan = await api(`${base}?${q}`); } catch (e) {
      out.replaceChildren(el('p', { class: 'mb-panel-note mb-bad' }, e.message)); button.disabled = false; return;
    }
    const go = el.action({ class: 'small' + (remove ? ' mb-danger' : '') }, 'Подтвердить');
    const cancel = el.action({ class: 'secondary small' }, 'Отмена');
    cancel.addEventListener('click', () => { out.replaceChildren(); button.disabled = false; });
    go.addEventListener('click', async () => {
      go.disabled = true; cancel.disabled = true;
      try {
        const done = await api(base, { method: 'POST', body: JSON.stringify({ client: a.setup, agent: a.setup, remove }) });
        const bad = done.results.filter(x => x.status && /ошибка|вручную/i.test(x.status));
        out.replaceChildren(el('p', { class: 'mb-panel-note' + (bad.length ? ' mb-bad' : '') },
          bad.length ? `Не всё получилось: ${bad.map(x => `${x.what} — ${x.status}`).join('; ')}`
            : remove ? 'Отключено.' : a.can_remove ? 'Подключено. Перезапустите программу.' : 'Готово. Перезапустите программу-агента, чтобы она подхватила изменения.'),
        ...done.notes.map(n => el('p', { class: 'mb-panel-note' }, n)));
        await refresh();
        if (panelOf === 'agents' && agentOpen === a.client) {
          const keep = out.cloneNode(true);
          fillAgents(true);
          const row = [...panel.querySelectorAll('.mb-agent-proj')].find(r => r.dataset.project === p.id);
          if (row) row.querySelector('.mb-agent-out').replaceWith(keep);
        }
      } catch (e) { out.replaceChildren(el('p', { class: 'mb-panel-note mb-bad' }, e.message)); button.disabled = false; }
    });
    out.replaceChildren(
      el('div', { class: 'mb-agent-plan' },
        el('strong', {}, remove ? 'Что уберётся на этом компьютере' : 'Что изменится на этом компьютере'),
        el('ul', {}, plan.changes.map(c => el('li', {}, c.what, el('small', {}, `${c.state}: ${c.where}`)))),
        ...plan.notes.map(n => el('p', { class: 'mb-panel-note' }, n)),
        el('p', { class: 'mb-panel-note' }, 'В репозиторий проекта ничего не пишется. Файлы настроек сохраняются с резервной копией.'),
        el('div', { class: 'mb-svc-acts mb-agent-plan-acts' }, go, cancel)));
  }

  // ``force``: draw now even when a card is open (the 5-second refresh leaves an open card alone, so that
  // a shown preview is not wiped while the owner reads it).
  function fillAgents(force) {
    if (!panel || panelOf !== 'agents' || !last) return;
    const all = last.agents || [], working = workingNow(last);
    const open = agentOpen && all.find(a => a.client === agentOpen);
    if (open) {
      if (force) panel.replaceChildren(...agentCard(open));
      return;
    }
    agentOpen = null;
    const found = all.filter(a => a.found), absent = all.filter(a => !a.found);
    const linked = found.filter(a => a.state !== 'found'), plain = found.filter(a => a.state === 'found');
    panel.replaceChildren(...[
      el('h4', {}, 'Агенты на этом компьютере'),
      ...linked.map(a => agentRow(a, working)),
      plain.length ? el('h5', { class: 'mb-panel-sub' }, 'Найдены; BuildBible пока не умеет к ним подключаться') : null,
      ...plain.map(plainRow),
      found.length ? null : el('p', { class: 'mb-panel-note' }, 'Ни одной программы-агента из каталога BuildBible на этом компьютере не найдено.'),
      absent.length ? el('h5', { class: 'mb-panel-sub' }, 'Не найдены на этом компьютере') : null,
      ...absent.map(plainRow),
      el('p', { class: 'mb-panel-note' }, 'Нажмите на агента, чтобы подключить его к проектам или посмотреть подробности.')].filter(Boolean));
  }

  function fillReadOnlyPanel() {
    if (!panel || !last) return;
    const note = text => el('p', { class: 'mb-panel-note' }, text);
    const row = (title, detail) => el('div', { class: 'mb-svc mb-read-row' },
      el('span', { class: 'mb-svc-name' }, title, el('small', {}, detail)));
    if (panelOf === 'disk') {
      const inventory = Array.isArray(last.disks) ? last.disks : [];
      const rows = inventory.length ? inventory : (last.disk ? [last.disk] : []);
      panel.replaceChildren(el('h4', {}, 'Локальные диски'),
        ...rows.map(d => row(d.drive, 'свободно ' + gb(d.free_gb) + ' из ' + gb(d.total_gb) + ' ГБ')),
        ...(!inventory.length ? [note(last.disk
          ? 'Показан только диск BuildBible. Общий список дисков недоступен.'
          : 'Нет данных о дисках.')] : []));
      return;
    }
    const items = [...(last.running || []), ...(last.queued || [])];
    const open = last.jobs.running + last.jobs.queued;
    panel.replaceChildren(el('h4', {}, 'Задания BuildBible'),
      ...items.map(j => {
        const node = row(j.operation, [j.project, j.status === 'running' ? 'выполняется' : 'в очереди', j.who].filter(Boolean).join(' · '));
        // why it has not started yet, in full: the reason is what the owner opened the list for
        if (j.status === 'queued' && j.waits) node.firstChild.append(el('small', { class: 'mb-waits' }, j.waits));
        const go = j.can_hurry ? window.BBHeavy.hurry(j.project_id, j.job, 'room', e => { if (e) toast(e.message, true); tick(); }) : null;
        if (go) node.append(go);
        return node;
      }),
      ...(!open ? [note('Нет открытых заданий.')] : []),
      ...(open > items.length ? [note('Показано ' + items.length + ' из ' + open + '.')] : []),
      ...failedList(last.failed || [], tick));
  }

  // ---- which programs load the video card and the memory (measured when such a panel is open) ----------

  const PROC_MS = 4000;
  let procs = null, procsAt = 0, procsBusy = false;
  const ENGINE = { '3D': 'графика', VideoEncode: 'кодирование видео', VideoDecode: 'декодирование видео',
    VideoProcessing: 'обработка видео', Copy: 'копирование', Compute_0: 'вычисления', Compute_1: 'вычисления',
    Graphics_1: 'графика', Cuda: 'вычисления' };

  function loadProcesses() {
    if (procsBusy || (procs && Date.now() - procsAt < PROC_MS)) return;
    procsBusy = true;
    api('/api/machine/processes').then(r => { procs = r; }, e => { procs = { available: false, note: e.message }; })
      .finally(() => { procsBusy = false; procsAt = Date.now(); if (panelOf === 'gpu' || panelOf === 'ram') fillResourcePanel(); });
  }

  // One line per program: the name, how many of its processes, a bar of its share and the number.
  function procRows(list, value, share, more) {
    const rows = list.items.map(p => el('div', { class: 'mb-proc' },
      el('span', { class: 'mb-proc-name' }, p.name, p.processes > 1 ? el('small', {}, ` × ${p.processes}`) : null,
        p.engine ? el('small', {}, ` · ${ENGINE[p.engine] || p.engine}`) : null),
      el('span', { class: 'mb-proc-bar', 'aria-hidden': 'true' }, el('span', { style: `width:${Math.max(1, Math.min(100, share(p) * 100)).toFixed(1)}%` })),
      el('span', { class: 'mb-proc-val' }, value(p))));
    if (list.others && list.others.programs) rows.push(el('p', { class: 'mb-panel-note mb-proc-more' }, more(list.others)));
    return rows;
  }

  function procSection(kind, total) {
    if (!procs) return [el('p', { class: 'mb-panel-note' }, 'Смотрю, какие программы…')];
    if (!procs.available) return [el('p', { class: 'mb-panel-note' }, procs.note || 'Разбивка по программам недоступна.')];
    const out = [];
    const memory = (list, title, empty) => {
      out.push(el('h5', { class: 'mb-panel-sub' }, title));
      if (!list || !list.items.length) { out.push(el('p', { class: 'mb-panel-note' }, empty)); return; }
      out.push(...procRows(list, p => `${gb(p.gb)} ГБ`, p => (total ? p.gb / total : 0),
        o => `ещё ${o.programs} ${plural(o.programs, 'программа', 'программы', 'программ')} — ${gb(o.gb)} ГБ`));
    };
    if (kind === 'gpu') {
      out.push(el('h5', { class: 'mb-panel-sub' }, 'Загружают видеокарту сейчас'));
      const busy = procs.gpu_load && procs.gpu_load.items.filter(p => p.percent >= 0.5);
      if (busy && busy.length) out.push(...procRows({ items: busy }, p => `${Math.round(p.percent)} %`, p => p.percent / 100));
      else out.push(el('p', { class: 'mb-panel-note' }, 'Ни одна программа заметно не загружает видеокарту.'));
      memory(procs.vram, 'Занимают видеопамять', 'Видеопамять по программам не видна.');
      const counted = procs.vram ? procs.vram.items.reduce((n, p) => n + p.gb, 0) + (procs.vram.others ? procs.vram.others.gb : 0) : 0;
      const used = (last.gpu || []).reduce((n, c) => n + (Number(c.used_gb) || 0), 0);
      if (used - counted > 0.5) out.push(el('p', { class: 'mb-panel-note' }, `Ещё ${gb(used - counted)} ГБ держат драйвер и сама система — по программам они не делятся.`));
    } else memory(procs.ram, 'Больше всего занимают', 'Память по программам не видна.');
    if (procs.note) out.push(el('p', { class: 'mb-panel-note' }, procs.note));
    return out;
  }

  function fillResourcePanel() {
    if (!panel || !last || !['gpu', 'ram', 'status'].includes(panelOf)) return;
    const note = text => el('p', { class: 'mb-panel-note' }, text);
    const row = (title, detail) => el('div', { class: 'mb-svc mb-read-row' },
      el('span', { class: 'mb-svc-name' }, title, el('small', {}, detail)));
    if (panelOf === 'gpu') {
      const cards = Array.isArray(last.gpu) ? last.gpu : [];
      const loads = Array.isArray(last.gpu_load) ? last.gpu_load : [];
      const used = cards.reduce((sum, c) => sum + (Number(c.used_gb) || 0), 0);
      const total = cards.reduce((sum, c) => sum + (Number(c.total_gb) || 0), 0);
      const lock = last.gpu_lock;
      panel.replaceChildren(...[
        el('h4', {}, 'Видеокарта', cards.length ? el('span', { class: 'mb-panel-note' }, `занято ${gb(used)} из ${gb(total)} ГБ`) : null),
        ...(cards.length ? cards.map((c, index) => {
          const load = loads.find(x => x.name === c.name) || loads[index];
          return row(c.name, `занято ${gb(c.used_gb)} из ${gb(c.total_gb)} ГБ`
            + (load ? ` · загрузка ${load.util_percent} %` : ''));
        }) : [note('Видеокарты NVIDIA не найдены или nvidia-smi не ответила.')]),
        lock ? row('Держит видеокарту', [lock.operation || 'задание', lock.project, lock.who, lock.job].filter(Boolean).join(' · ')) : null,
        last.jobs.waiting_gpu ? note(`Ждут освобождения видеокарты: ${last.jobs.waiting_gpu}.`) : null,
        ...procSection('gpu', total),
      ].filter(Boolean));
      loadProcesses();
      return;
    }
    if (panelOf === 'ram') {
      const m = last.memory;
      panel.replaceChildren(
        el('h4', {}, 'Память', m ? el('span', { class: 'mb-panel-note' }, `${gb(m.used_gb)} из ${gb(m.total_gb)} ГБ`) : null),
        ...(m ? [row('Занято', `${gb(m.used_gb)} ГБ`), row('Свободно', `${gb(m.total_gb - m.used_gb)} ГБ`)]
          : [note('Нет данных об оперативной памяти.')]),
        ...procSection('ram', m ? m.total_gb : 0));
      loadProcesses();
      return;
    }
    const lock = last.gpu_lock;
    const busy = [last.jobs.running ? `заданий идёт: ${last.jobs.running}` : '',
      last.jobs.queued ? `в очереди: ${last.jobs.queued}` : '',
      last.runs.running ? `агентов работает: ${last.runs.running}` : ''].filter(Boolean).join(' · ');
    // Every cell in words: in a window that is not wide some of them are not in the bar.
    const line = (name, title, cls) => el.action({ class: `mb-line${cls || ''}`, on: { click: ev => { ev.stopPropagation(); togglePanel(name, cells.status.node); } } },
      el('span', {}, title), el('b', {}, name === 'gpu' && last.gpu_load && last.gpu_load.length ? `${cells.gpuload.value.textContent}, память ${cells.gpu.value.textContent}` : cells[name].value.textContent));
    panel.replaceChildren(
      el('h4', {}, last.busy ? 'Компьютер занят' : 'Компьютер свободен'),
      el('p', { class: 'mb-panel-note' }, busy || (lock ? '' : 'Ни задания, ни агенты BuildBible сейчас не работают.'),
        lock ? `${busy ? '. ' : ''}Видеокарту держит: ${[lock.operation || 'задание', lock.project].filter(Boolean).join(', ')}` : null),
      el('div', { class: 'mb-lines' }, line('gpu', 'Видеокарта'), line('ram', 'Память'), line('disk', cells.disk.label.textContent),
        line('jobs', 'Задания', last.jobs.failed ? ' is-bad' : ''), line('agents', 'Агенты подключены'), line('services', 'Службы работают')));
  }

  /** The panel stands under its cell, inside of the bar while it fits there and always inside of the window. */
  function seatPanel() {
    if (!panel) return;
    const r = panelAnchor.getBoundingClientRect(), b = bar.getBoundingClientRect(), wide = panel.offsetWidth;
    const inBar = Math.max(8, Math.min(r.left - b.left, b.width - wide - 8));
    panel.style.left = Math.max(16 - b.left, Math.min(inBar, document.documentElement.clientWidth - 16 - wide - b.left)) + 'px';
  }

  function togglePanel(name, anchor = null) {
    const same = panelOf === name;
    closePanel();
    if (same) return;
    panelOf = name;
    panelAnchor = anchor || cells[name]?.node || null;
    const title = cells[name]?.label?.textContent || cells[name]?.node?.getAttribute('aria-label') || name;
    panel = el('div', { class: 'mb-panel' + (name === 'agents' ? ' mb-panel-wide' : ''), role: 'dialog',
      'aria-label': title }, el('p', { class: 'mb-panel-note' }, 'Читаю…'));
    bar.appendChild(panel);
    seatPanel();
    panelAnchor.setAttribute('aria-expanded', 'true');
    if (name === 'agents') { agentOpen = null; fillAgents(); }
    else if (name === 'services') fillPanel();
    else if (['gpu', 'ram', 'status'].includes(name)) fillResourcePanel();
    else fillReadOnlyPanel();
  }

  document.addEventListener('click', ev => { if (panel && !ev.composedPath().includes(panel)) closePanel(); });
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape') closePanel(); });

  // ---- stop everything -------------------------------------------------------------------------------

  function section(title, rows) {
    return rows.length ? el('div', { class: 'mb-dlg-sec' }, el('h4', {}, title), el('ul', {}, rows)) : null;
  }

  async function openStopDialog() {
    let plan;
    try { plan = await api('/api/machine/stop-plan'); } catch (e) { toast(e.message, true); return; }
    if (dialog) dialog.remove();
    const jobRows = plan.jobs.map(j => el('li', {},
      el('span', { class: 'mb-li-main' }, j.operation), el('span', { class: 'mb-li-meta' },
        `${j.project}, ${j.status === 'running' ? 'идёт' : 'в очереди'}, запустил ${j.who}`)));
    const runRows = plan.runs.map(r => el('li', {},
      el('span', { class: 'mb-li-main' }, r.runner_title || r.agent),
      el('span', { class: 'mb-li-meta' }, [r.project, r.title].filter(Boolean).join(': '))));
    const ticks = [];
    const svcRows = plan.services.filter(s => s.state !== 'stopped' || s.started_by_us).map(s => {
      if (!s.can_stop) return el('li', { class: 'mb-li-off' }, el('span', { class: 'mb-li-main' }, s.title),
        el('span', { class: 'mb-li-meta' }, 'запущена не BuildBible — не трогаем'));
      const box = el.check({ value: s.id });
      ticks.push(box);
      return el('li', {}, el('label', { class: 'mb-tick' }, box, el('span', { class: 'mb-li-main' }, `Остановить и службу «${s.title}»`)),
        el('span', { class: 'mb-li-meta' }, 'её запустила BuildBible; без отметки она продолжит работать'));
    });
    const lock = plan.gpu_lock;
    const count = plan.jobs.length + plan.runs.length;
    const go = el('button', { class: 'mb-go', type: 'button' }, count ? `Остановить (${count})` : 'Освободить видеокарту');
    const cancel = el('button', { class: 'secondary', type: 'button' }, 'Отмена');
    const body = el('div', { class: 'mb-dlg-body' },
      section(`Задания (${plan.jobs.length})`, jobRows),
      section(`Агенты (${plan.runs.length})`, runRows),
      lock ? el('p', { class: 'mb-dlg-lock' }, `Видеокарта освободится, когда остановится «${lock.operation || lock.job}»` +
        (lock.project ? ` в проекте ${lock.project}` : '') + '.') : null,
      section('Службы', svcRows),
      !count && !lock ? el('p', {}, 'Сейчас ничего не работает.') : null,
      el('p', { class: 'mb-dlg-note' }, 'Программы, которые BuildBible не запускала, не затрагиваются. Работа, уже ушедшая во внешнюю программу, может продолжаться там. Остановленные задания не запускаются заново сами.'));
    dialog = el('dialog', { class: 'mb-dialog', 'aria-labelledby': 'mb-dlg-title' },
      el('h3', { id: 'mb-dlg-title' }, 'Остановить всё, что запустила BuildBible?'), body,
      el('div', { class: 'mb-dlg-actions' }, go, cancel));
    cancel.addEventListener('click', () => dialog.close());
    const mine = dialog; // the word about a closed window may come when the next one is open already
    mine.addEventListener('close', () => { mine.remove(); if (dialog === mine) dialog = null; });
    go.addEventListener('click', async () => {
      go.disabled = true; cancel.disabled = true;
      go.textContent = 'Останавливаю…';
      let done;
      try {
        done = await api('/api/machine/stop-all', { method: 'POST', body: JSON.stringify({ services: ticks.filter(t => t.checked).map(t => t.value) }) });
      } catch (e) { toast(e.message, true); dialog.close(); return; }
      showResult(done, body, go, cancel);
      refresh();
    });
    document.body.appendChild(dialog);
    dialog.showModal();
    cancel.focus();
  }

  function showResult(done, body, go, cancel) {
    const okJobs = done.jobs.filter(j => j.stopped).length, badJobs = done.jobs.filter(j => !j.stopped);
    const okRuns = done.runs.filter(r => r.stopped).length, badRuns = done.runs.filter(r => !r.stopped);
    const lines = [];
    const what = [okJobs ? `${okJobs} ${plural(okJobs, 'задание', 'задания', 'заданий')}` : '',
      okRuns ? `${okRuns} ${plural(okRuns, 'запуск', 'запуска', 'запусков')} агентов` : ''].filter(Boolean).join(', ');
    lines.push(el('p', { class: 'mb-dlg-done' }, what ? `Остановлено: ${what}.` : 'Заданий и агентов не было.'));
    badJobs.forEach(j => lines.push(el('p', { class: 'cx-warn' }, `«${j.operation}» (${j.project}) не ответило на остановку: проверьте его на странице проекта.`)));
    badRuns.forEach(r => lines.push(el('p', { class: 'cx-warn' }, `Агент ${r.agent} не остановился: его процесс ещё работает.`)));
    lines.push(el('p', {}, done.gpu_lock.free ? 'Видеокарта свободна.' : done.gpu_lock.note || 'Видеокарта ещё занята.'));
    done.services.forEach(s => lines.push(el('p', { class: s.stopped ? '' : 'cx-warn' },
      s.stopped ? `Служба «${s.title || s.id}» остановлена.` : `Служба «${s.title || s.id}» не остановлена: ${s.note || 'не ответила'}.`)));
    body.replaceChildren(...lines);
    go.remove();
    cancel.disabled = false;
    cancel.textContent = 'Готово';
    cancel.focus();
  }

  // ---- the main page: what the look-over found --------------------------------------------------------

  function navBadge(n) {
    const item = document.querySelector('.nav-item[data-view="attention"]');
    if (!item) return;
    let badge = item.querySelector('.mb-nav');
    if (!badge) {
      badge = el('span', { class: 'nav-badge mb-nav', title: 'замечания о компьютере' });
      item.appendChild(badge);
    }
    badge.replaceChildren(window.BBIcons.icon('warn', 13), String(n)); // the sign tells it from the number of what waits for him
    badge.setAttribute('aria-label', `замечания о компьютере: ${n}`);
    badge.hidden = !n;
  }

  async function renderAttention(check = false) {
    const host = document.getElementById('mb-attention'); // a part of the main page (home.js)
    if (!host) return;
    let data;
    try {
      data = check ? await api('/api/machine/checks', { method: 'POST' }) : await api('/api/machine/attention');
    } catch (e) { host.replaceChildren(el('p', { class: 'cx-muted' }, e.message)); return; }
    const again = el('button', { class: 'link', type: 'button' }, 'Проверить сейчас');
    again.addEventListener('click', async () => {
      again.disabled = true; again.textContent = 'Проверяю…';
      await renderAttention(true);
      refresh();
    });
    const found = data.items.filter(i => i.kind !== 'job'); // the jobs that did not finish come with the status
    host.dataset.count = String(found.length);
    const when = data.checked_at ? `проверен ${clock(data.checked_at)}` : 'ещё не проверялся';
    host.classList.toggle('is-calm', !found.length);
    host.replaceChildren(
      el('div', { class: 'mb-attn-head' }, el('h3', {}, found.length ? 'Этот компьютер' : 'Компьютер в порядке'), el('span', { class: 'cx-muted' }, when), again),
      ...found.map(i => el('div', { class: 'mb-attn-item' },
        el('div', { class: 'mb-attn-tx' }, el('b', {}, i.text), i.hint ? el('small', {}, i.hint) : null), i.kind === 'skill' && i.connector ? renewButton(i) : null)));
  }

  // The agent reads BuildBible's instructions from its own folder; one click brings that copy up to date.
  function renewButton(i) {
    const b = el('button', { class: 'secondary small', type: 'button', title: 'Прежняя копия сохранится' }, 'Обновить инструкцию');
    b.addEventListener('click', async () => {
      b.disabled = true; b.textContent = 'Обновляю…';
      try { await api('/api/machine/agents/renew', { method: 'POST', body: JSON.stringify({ client: i.connector }) }); }
      catch (e) { toast(e.message, true); }
      renderAttention(); refresh();
    });
    return b;
  }

  function start() {
    document.querySelectorAll('.nav-item[data-view="attention"]').forEach(n => n.addEventListener('click', () => renderAttention()));
    document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
    refresh();
  }

  window.BBMachine = { refresh, open: name => togglePanel(name), failed: failedList };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
