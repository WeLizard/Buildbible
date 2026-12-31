// V-68: a read-only projection of the journal with the existing owner answer actions.
(function () {
  'use strict';

  const panels = new WeakMap();
  const pageSize = 20;
  const taskStatus = {
    open: 'Не начата', in_progress: 'В работе', blocked: 'Заблокирована', done: 'Отмечена выполненной',
    cancelled: 'Отменена', review: 'Ждёт приёмки', accepted: 'Принята', returned: 'На доработке', removed: 'Удалена',
  };
  const stageStatus = {
    cancelled: 'Отменён',
    waiting: 'Ждёт предыдущих этапов', blocked: 'Заблокирован', open: 'Открыт', in_work: 'В работе',
    submitted: 'Ждёт приёмки', accepted: 'Принят',
  };
  const activityKinds = new Set(['create', 'take', 'cancel', 'agent_question', 'question', 'answer', 'register_answer', 'tasks_placed']);

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value !== null && value !== undefined) node.setAttribute(key, value);
    }
    node.append(...children.flat().filter(x => x !== null && x !== undefined && x !== false));
    return node;
  }

  function button(text, action, classes = 'secondary small') {
    const node = el('button', { type: 'button', class: classes }, text);
    node.addEventListener('click', action);
    return node;
  }

  const base = ctx => `/api/connected/${encodeURIComponent(ctx.projectId)}`;
  const muted = text => el('p', { class: 'timeline-muted' }, text);
  const actor = by => by === 'owner' ? 'Вы' : (by || '').replace(/^agent:/, '');
  const badge = (status, text) => el('span', { class: 'timeline-state', 'data-state': status }, text || status);

  function remember(node, key) {
    node.dataset.timelineKey = key;
    return node;
  }

  function latest(rows) {
    return rows.slice().reverse().sort((a, b) => (Date.parse(b.event.at) || 0) - (Date.parse(a.event.at) || 0));
  }

  function dateNode(value) {
    if (!value) return null;
    const date = new Date(value);
    return el('time', { datetime: value, title: value }, Number.isNaN(+date) ? value
      : date.toLocaleString('ru-RU', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }));
  }

  function dayLabel(value, full = false) {
    const date = new Date(value);
    if (Number.isNaN(+date)) return 'Дата не указана';
    return date.toLocaleDateString('ru-RU', full ? { day: 'numeric', month: 'long', year: 'numeric' }
      : { day: 'numeric', month: 'short', ...(date.getFullYear() === new Date().getFullYear() ? {} : { year: 'numeric' }) });
  }

  function dayKey(value) {
    const date = new Date(value);
    return Number.isNaN(+date) ? 'undated' : date.toLocaleDateString('sv-SE');
  }

  async function json(path, options) {
    const response = await fetch(path, options);
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : `Ошибка ${response.status}`);
    return body;
  }

  function reportPreview(url, name, openFile) {
    const content = el('pre', { class: 'timeline-report-file' });
    const details = el('details', { class: 'timeline-report-preview' }, el('summary', {}, name), content,
      button(`Открыть ${name}`, openFile, 'link'));
    details.addEventListener('toggle', async () => {
      if (!details.open || content.textContent) return;
      content.textContent = 'Читаю фрагмент…';
      try {
        const response = await fetch(url, { headers: { Range: 'bytes=0-4095' } });
        if (!response.ok || !response.headers.get('Content-Type')?.startsWith('text/plain')
          || (response.status !== 206 && !(Number(response.headers.get('Content-Length')) > 0
            && Number(response.headers.get('Content-Length')) <= 4096))) {
          await response.body?.cancel();
          throw new Error('Фрагмент недоступен');
        }
        const text = await response.text();
        const size = response.headers.get('Content-Range')?.match(/^bytes 0-(\d+)\/(\d+)$/);
        content.textContent = text ? text + (size && Number(size[1]) + 1 < Number(size[2]) ? '\n…' : '') : 'Файл пуст.';
      } catch (_) { content.textContent = 'Фрагмент не удалось прочитать.'; }
    });
    return details;
  }

  function attachmentNode(ctx, item) {
    const local = (item.root === 'product' || item.root === 'companion') && typeof item.path === 'string';
    if (local) {
      const url = `${base(ctx)}/file?${new URLSearchParams({ root: item.root, path: item.path })}`;
      const name = item.label || item.path;
      // A screenshot opens beside itself: as it was taken and with what the owner drew on it.
      const shot = item.root === 'companion' && /^(inbox\/snapshots\/[^/]+)\/preview\.png$/.exec(item.path);
      const openFile = () => {
        if (window.BBViewer) window.BBViewer.open({ projectId: ctx.projectId, projectName: ctx.projectName, root: item.root, path: shot ? `${shot[1]}/original.png` : item.path,
          ...(shot ? { compare: { root: 'companion', path: item.path } } : {}) });
      };
      if (item.kind === 'image') {
        const image = el('img', { src: url, alt: name, loading: 'lazy', decoding: 'async' });
        const thumb = button('', openFile, 'timeline-thumbnail');
        thumb.setAttribute('aria-label', `Открыть изображение ${name}`);
        thumb.append(image);
        image.addEventListener('error', () => { thumb.textContent = `Открыть ${name}`; });
        return el('figure', { class: 'timeline-attachment' }, thumb, el('figcaption', {}, name));
      }
      if (item.kind === 'video') {
        return el('figure', { class: 'timeline-attachment' },
          el('video', { class: 'timeline-video', src: url, controls: '', preload: 'metadata', playsinline: '', 'aria-label': name }),
          button(`Открыть ${name}`, openFile, 'link'));
      }
      if (item.kind === 'report') return reportPreview(url, name, openFile);
      return button(`Открыть ${name}`, openFile, 'secondary small');
    }
    if (item.kind !== 'link' || !/^https?:\/\//i.test(item.url || '')) return null;
    try {
      const url = new URL(item.url);
      return el('a', { href: url.href, target: '_blank', rel: 'noopener noreferrer' }, item.label || url.hostname);
    } catch (_) { return null; }
  }

  // Stages live on «Путь»; a stage taken out of the route is not there any more, so its name is only a name.
  function stageLink(ctx, stage, classes) {
    return stage.removed ? el('span', { class: classes }, stage.title) : button(stage.title, () => ctx.go('overview', { stage: stage.id }), classes);
  }

  function branchLink(ctx, row) {
    if (row.task) return button(row.task.title || row.task.id, () => ctx.findTask(row.task.id), 'link');
    if (row.stage) return stageLink(ctx, row.stage, 'link');
    return null;
  }

  function eventCard(ctx, row, isRecent, showContext = true, expandedReport = null) {
    const { event } = row;
    const manual = event.evidence_kind === 'manual' || event.label === 'Ручная проверка';
    const automatic = event.kind === 'evidence' && !manual;
    const passed = automatic && typeof event.passed === 'boolean'
      ? badge(event.passed ? 'accepted' : 'blocked', event.passed ? 'Пройдена' : 'Не пройдена') : null;
    const label = manual ? 'Ручное свидетельство' : (event.label || event.kind);
    const attachments = (event.attachments || []).filter(item => item !== expandedReport?.preview)
      .map(item => attachmentNode(ctx, item)).filter(Boolean);
    const files = attachments.length ? el('div', { class: 'timeline-attachments' }, attachments) : null;
    const change = statusChange(event);
    const text = change ? null : event.text || event.question?.text;
    const long = !expandedReport && text && (text.length > 360 || text.split('\n').length > 4);
    const lead = long ? text.split('\n').find(line => line.trim()) || '' : '';
    const excerpt = lead.length > 230 ? lead.slice(0, 230).replace(/\s+\S*$/, '') + '…' : lead;
    const report = long ? el('details', { class: 'timeline-report' },
      el('summary', {}, el('span', { class: 'timeline-excerpt' }, excerpt),
        el('span', { class: 'timeline-link timeline-read' }, 'Читать целиком'),
        el('span', { class: 'timeline-link timeline-close' }, 'Свернуть')),
      el('p', { class: 'timeline-event-text' }, text)) : text ? el('p', { class: 'timeline-event-text' }, text) : change;
    const work = (row.task || row.stage)?.work;
    const verdict = event.kind === 'result' && work?.result?.id === event.id ? work.verdict_text : null;
    const card = el('article', { class: 'timeline-event', 'data-kind': event.kind },
      el('div', { class: 'timeline-event-head' }, el('strong', {}, label), passed, dateNode(event.at),
        event.by ? actorNode(ctx, event.by) : null),
      (showContext && (row.task || row.stage)) ? el('div', { class: 'timeline-event-branch' },
        el('span', { class: 'timeline-branch-label' }, row.stage?.title || 'Задача'), branchLink(ctx, row)) : null, report,
      verdict ? muted(verdict) : null, files,
      event.question?.answer ? el('p', { class: 'timeline-answer' }, el('strong', {}, 'Ответ'), ' ', event.question.answer) : null);
    const key = `${isRecent ? 'recent' : 'branch'}:${event.id}`;
    card.querySelectorAll('details').forEach((item, i) => {
      const id = `${key}:details:${i}`;
      remember(item.firstElementChild, id);
      if (ctx.expanded.has(id)) item.open = true;
      item.addEventListener('toggle', () => {
        if (item.open) ctx.expanded.add(id);
        else ctx.expanded.delete(id);
      });
    });
    card.querySelectorAll('a,button,video').forEach((item, i) => remember(item, `${key}:action:${i}`));
    return card;
  }

  // The next page comes by itself as the «show more» button nears the screen; the button stays for the
  // keyboard and for browsers without IntersectionObserver. A page that does not fill the screen loads the next one.
  function autoMore(more, load) {
    if (!('IntersectionObserver' in window)) return;
    const watch = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting) || !more.isConnected) return;
      watch.unobserve(more);
      load();
      requestAnimationFrame(() => { if (more.isConnected) watch.observe(more); else watch.disconnect(); });
    }, { rootMargin: '0px 0px 600px 0px' });
    watch.observe(more);
  }

  function moreList(ctx, key, rows, build, size, empty) {
    const list = el('div', { class: 'timeline-list' });
    if (!rows.length) { if (empty) list.append(muted(empty)); return list; }
    let rendered = 0;
    const more = remember(button('', () => append(size, true)), `${key}:more`);
    autoMore(more, () => append(size, 'auto'));
    function append(amount, clicked) {
      const end = Math.min(rows.length, rendered + amount);
      const items = rows.slice(rendered, end).map(build);
      list.append(...items);
      rendered = end;
      if (clicked) ctx.pages.set(key, rendered);
      if (rendered < rows.length) {
        more.textContent = `Показать ещё (${rows.length - rendered})`;
        list.append(more);
      } else {
        more.remove();
      }
      if (clicked === true && items.length) {
        const first = items[0];
        if (first.matches('details')) first.firstElementChild.focus();
        else { first.tabIndex = -1; first.focus(); }
      }
    }
    append(ctx.pages.get(key) || size, false);
    return list;
  }

  const svgNS = 'http://www.w3.org/2000/svg';
  let forkGradientSeq = 0;
  function svgEl(tag, attrs) {
    const node = document.createElementNS(svgNS, tag);
    Object.entries(attrs).forEach(([name, value]) => node.setAttribute(name, value));
    return node;
  }

  // Logos come with the timeline (catalog/agent_marks, only a view box and outlines), never from the
  // network. The recorded name stays in the tooltip and for assistive tech; an agent of an unknown
  // program gets its initials, not another agent's logo.
  // A change of a status in the task file: was → now, without the task's title again under its own heading.
  function statusChange(event) {
    if (event.kind !== 'status_changed' || !event.status_from || !event.status_to) return null;
    const chip = value => el('span', { class: 'timeline-raw-status', title: value },
      value.length > 90 ? value.slice(0, 88).replace(/\s+\S*$/, '') + '…' : value);
    return el('p', { class: 'timeline-status-change' }, chip(event.status_from),
      el('span', { class: 'timeline-status-arrow', 'aria-label': 'стало' }, '→'), chip(event.status_to));
  }
  function markIcon(info, name) {
    const mark = info?.mark;
    if (!mark || !Array.isArray(mark.paths)) {
      return el('span', { class: 'agent-mark agent-mark-initials', 'aria-hidden': 'true' },
        Array.from((name || '?').replace(/[^\p{L}\p{N}]/gu, '')).slice(0, 2).join('').toLocaleUpperCase() || '?');
    }
    const icon = svgEl('svg', { viewBox: mark.viewBox, class: 'agent-mark', 'aria-hidden': 'true' });
    if (mark.color) icon.style.setProperty('--mark-color', mark.color);
    mark.paths.forEach(d => icon.append(svgEl('path', { d })));
    return icon;
  }
  function actorNode(ctx, by) {
    const info = ctx.actors?.[by];
    const name = info?.name || actor(by);
    const title = info?.program && info.program.toLowerCase() !== name.toLowerCase() ? `${name} · ${info.program}` : name;
    return el('span', { class: 'timeline-actor', title, 'data-actor': info?.kind || 'other' },
      info?.kind === 'agent' ? markIcon(info, name) : null, el('span', { class: 'timeline-actor-name' }, name));
  }
  function branchStarter(events) {
    return latest((events || []).map(event => ({ event }))).reverse()
      .find(({ event }) => ['take', 'create'].includes(event.kind) && event.by?.startsWith('agent:'))?.event;
  }
  function starterMark(ctx, start) {
    const info = ctx.actors?.[start.by];
    const name = info?.name || actor(start.by);
    const label = (start.kind === 'take' ? 'Первым взял в работу: ' : 'Начал ветку: ') + name
      + (info?.program ? ` (${info.program})` : '');
    return el('span', { class: 'timeline-starter', role: 'img', 'aria-label': label, title: label }, markIcon(info, name));
  }

  // Two equal 60° arcs with a common diagonal tangent. Measure in CSS pixels:
  // stretching a fixed viewBox flattens the bends in a wide gutter.
  function railCurve(x, y, end) {
    const dx = end - x, span = Math.abs(dx), sign = Math.sign(dx);
    const radius = span / (Math.sqrt(3) + 1);
    const bend = radius / 2, rise = span / 2 - bend;
    const turn = sign < 0 ? 1 : 0;
    const out = `A${radius} ${radius} 0 0 ${turn}`;
    const back = `A${radius} ${radius} 0 0 ${1 - turn}`;
    const path = `M${x} ${y} ${out} ${x + sign * bend} ${y + rise}`
      + ` L${end - sign * bend} ${y + span - rise} ${back} ${end} ${y + span}`;
    // A continuation peels off the tangent instead of making a second S bend.
    function split(fraction) {
      const rail = x + dx * fraction;
      const sx = rail - sign * bend;
      const sy = y + rise + (fraction * span - radius) / Math.sqrt(3);
      return { x: sx, y: sy, rail, path: `M${sx} ${sy} ${back} ${rail} ${sy + rise}` };
    }
    return { path, split };
  }

  // Chronology fixes the card positions. Only contiguous siblings share a stem;
  // never drag one stage back through the calendar or across another track.
  function drawForks(list, nodes, svg) {
    const frame = list.getBoundingClientRect();
    const lead = parseFloat(getComputedStyle(list).getPropertyValue('--timeline-lead'));
    const originX = frame.left + list.clientLeft;
    const originY = frame.top + list.clientTop;
    const axis = list.clientWidth / 2;
    const trunk = getComputedStyle(list, '::before').backgroundColor
      || getComputedStyle(list).getPropertyValue('--line-strong').trim();
    const gradients = [];
    const lines = [], dots = [];
    const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
    const fade = Math.max(0, 1.5 * rem - lead);
    const svgW = svg.clientWidth || Math.max(svg.getBoundingClientRect().width, list.clientWidth);
    const svgH = svg.clientHeight || Math.max(svg.getBoundingClientRect().height, list.clientHeight);
    const paint = (fromX, toX, color) => {
      if (!trunk || !color || Math.abs(toX - fromX) < 0.5) return color;
      const id = `timeline-fork-g-${++forkGradientSeq}`;
      const gradient = svgEl('linearGradient', {
        id, gradientUnits: 'userSpaceOnUse', x1: fromX, y1: 0, x2: toX, y2: 0,
      });
      gradient.append(
        svgEl('stop', { offset: '0%', 'stop-color': trunk }),
        svgEl('stop', { offset: '100%', 'stop-color': color }),
      );
      gradients.push(gradient);
      return `url(#${id})`;
    };
    const fadeMask = row => {
      if (!(row.lineHeight > 0) || fade >= row.lineHeight) return null;
      const gid = `timeline-fork-g-${++forkGradientSeq}`;
      const mid = `timeline-fork-m-${++forkGradientSeq}`;
      const y2 = row.y + row.lineHeight;
      const gradient = svgEl('linearGradient', {
        id: gid, gradientUnits: 'userSpaceOnUse', x1: 0, y1: row.y, x2: 0, y2,
      });
      gradient.append(
        svgEl('stop', { offset: '0%', 'stop-color': '#ffffff' }),
        svgEl('stop', { offset: `${(fade / row.lineHeight * 100).toFixed(2)}%`, 'stop-color': '#ffffff' }),
        svgEl('stop', { offset: '100%', 'stop-color': '#000000' }),
      );
      const mask = svgEl('mask', { id: mid, maskUnits: 'userSpaceOnUse', x: 0, y: 0, width: svgW, height: svgH });
      mask.append(svgEl('rect', { x: 0, y: 0, width: svgW, height: svgH, fill: `url(#${gid})` }));
      gradients.push(gradient, mask);
      return mid;
    };
    const branchPath = (path, row, footY) => {
      const connector = footY < row.y ? ` V${row.y}` : '';
      if (row.lineHeight > 0) return { d: path + connector + ` V${row.y + row.lineHeight}`, mask: fadeMask(row) };
      return { d: path + connector, mask: null };
    };
    const line = (d, stroke, mask) => lines.push(svgEl('path', mask ? { d, stroke, mask: `url(#${mask})` } : { d, stroke }));
    const dot = (cx, cy, stroke) => dots.push(svgEl('circle', { cx, cy, r: 3, stroke }));
    const start = (row, x) => row.y - Math.abs(row.x - x);

    // Route the first leaf in one sweep. Further stages and tasks branch off
    // that very curve, leaving separate, parallel rails for both levels.
    function drawSide(stages, origin) {
      let track = axis;
      for (const [i, rows] of stages.entries()) {
        const head = rows[0], y = i ? start(head, track) : origin;
        const curve = railCurve(track, y, head.x);
        const footY = y + Math.abs(head.x - track);
        const tail = branchPath(curve.path, head, footY);
        line(tail.d, i ? head.color : paint(axis, head.x, head.color), tail.mask);
        if (i) dot(track, y, head.color);
        const nested = !i && stages.length > 1 && rows.length > 1;
        if (!i && stages.length > 1) {
          const fork = curve.split(nested ? .38 : .5);
          track = fork.rail;
          line(fork.path + ` V${start(stages.at(-1)[0], track)}`, head.color);
          dot(fork.x, fork.y, head.color);
        }
        if (rows.length === 1) continue;
        const fork = curve.split(nested ? .68 : .5);
        line(fork.path + ` V${start(rows.at(-1), fork.rail)}`, head.color);
        dot(fork.x, fork.y, head.color);
        for (const row of rows.slice(1)) {
          const from = start(row, fork.rail);
          const tail = branchPath(railCurve(fork.rail, from, row.x).path, row, row.y);
          line(tail.d, row.color, tail.mask);
          dot(fork.rail, from, row.color);
        }
      }
    }

    const tracks = [];
    let track;
    for (const node of nodes) {
      const { side, forkTrack, forkStage } = node.dataset;
      if (!side) { track = null; continue; }
      const card = node.getBoundingClientRect();
      const before = getComputedStyle(node, '::before');
      const row = {
        node, stage: forkStage,
        x: (side === 'left' ? card.right : card.left) - originX,
        y: card.top - originY + lead,
        lineHeight: parseFloat(before.height) || 0,
        color: getComputedStyle(node).getPropertyValue('--branch-color').trim(),
      };
      if (!forkTrack || track?.id !== forkTrack) {
        track = { id: forkTrack, first: row, left: [], right: [], branches: new Set() };
        tracks.push(track);
      }
      track.branches.add(node.dataset.branch);
      const stages = track[side];
      if (!stages.length || stages.at(-1)[0].stage !== forkStage) stages.push([]);
      stages.at(-1).push(row);
    }
    for (const { first, left, right, branches } of tracks) {
      for (const row of [...left, ...right].flat()) {
        row.node.toggleAttribute('data-forked', branches.size > 1);
        if (branches.size === 1) drawSide([[row]], start(row, axis));
      }
      if (branches.size === 1) continue;
      const y = start(first, axis);
      if (left.length && right.length) dot(axis, y, trunk || first.color);
      drawSide(left, y);
      drawSide(right, y);
    }
    const defs = gradients.length ? svgEl('defs', {}) : null;
    if (defs) defs.append(...gradients);
    svg.replaceChildren(...(defs ? [defs] : []), ...lines, ...dots);
  }

  // Each lane reserves just the space occupied by its content. A tall open report
  // pushes down its own lane; the anchors still descend in journal order.
  function packLanes(list) {
    const overlay = svgEl('svg', { class: 'timeline-forks', 'aria-hidden': 'true' });
    let frame = 0;
    function arrange() {
      frame = 0;
      if (!list.getBoundingClientRect().width) return;
      const step = parseFloat(getComputedStyle(list).getPropertyValue('--timeline-step'));
      if (!step) { list.removeAttribute('data-packed'); list.removeAttribute('data-forks'); overlay.remove(); return; }
      const nodes = Array.from(list.children).filter(node => node !== overlay);
      const heights = nodes.map(node => Math.ceil(node.getBoundingClientRect().height / step));
      const first = nodes.find(node => node.dataset.side);
      let clearance = 8;
      if (first) {
        const card = first.getBoundingClientRect();
        const frame = list.getBoundingClientRect();
        const edge = first.dataset.side === 'left' ? card.right : card.left;
        const gutter = Math.abs(edge - frame.left - frame.width / 2);
        clearance = Math.ceil(gutter / step) + 1;
      }
      const bottom = { left: 1, right: 1 };
      let next = 1;
      nodes.forEach((node, index) => {
        const side = node.dataset.side;
        const height = Math.max(1, heights[index]);
        if (side) {
          next = Math.max(next, bottom[side]);
          bottom[side] = next + height + 8;
        } else if (!node.classList.contains('timeline-day')) {
          next = Math.max(next, bottom.left, bottom.right);
          bottom.left = bottom.right = next + height + 4;
        }
        const row = `${next} / span ${height}`;
        if (node.style.getPropertyValue('--timeline-row') !== row) node.style.setProperty('--timeline-row', row);
        // Keep the curve clear of the adjacent date pill in the centre gutter.
        next += side ? 10 : height + clearance;
      });
      list.setAttribute('data-packed', '');
      list.setAttribute('data-forks', '');
      if (!overlay.isConnected) list.prepend(overlay);
      drawForks(list, nodes, overlay);
    }
    const schedule = () => { if (!frame) frame = requestAnimationFrame(arrange); };
    const observer = new ResizeObserver(schedule);
    observer.observe(list);
    return { watch(node) { observer.observe(node); schedule(); }, forget(node) { observer.unobserve(node); },
      close() { observer.disconnect(); cancelAnimationFrame(frame); } };
  }

  function datedList(ctx, key, rows, build, size, empty) {
    const list = el('div', { class: 'timeline-list timeline-dated-list' });
    ctx.layout?.close();
    ctx.layout = null;
    if (!rows.length) { if (empty) list.append(typeof empty === 'string' ? muted(empty) : empty); return list; }
    const layout = packLanes(list);
    ctx.layout = layout;
    // Keep each task's history independent, even when tasks share a stage rail.
    const treeLanes = new Map();
    const forkFamilies = new Map();
    const stageSlots = new Map();
    for (const row of rows) {
      if (!row.stage || row.type === 'route' || row.type === 'event') continue;
      const family = row.stage.track_id || row.stage.id;
      if (!forkFamilies.has(family)) forkFamilies.set(family, new Set());
      forkFamilies.get(family).add(row.id);
      if (!stageSlots.has(row.stage.id)) stageSlots.set(row.stage.id, new Map());
      const slots = stageSlots.get(row.stage.id);
      if (row.type === 'task' && !slots.has(row.id)) slots.set(row.id, slots.size);
    }
    const lastSeen = new Map();
    const newer = new Map();
    const older = new Map();
    const cards = new Map();
    rows.forEach((row, index) => {
      if (row.type !== 'task' && row.type !== 'stage') return;
      const prior = lastSeen.get(row.id);
      if (prior !== undefined) {
        newer.set(index, prior);
        older.set(prior, index);
      }
      lastSeen.set(row.id, index);
    });
    let start = Math.min(ctx.starts.get(key) || 0, Math.floor((rows.length - 1) / size) * size);
    let rendered = start;
    let previousDay = null;
    const more = remember(button('', () => append(size, true)), `${key}:more`);
    autoMore(more, () => append(size, 'auto'));
    function showPage(index, focusFirst) {
      for (const child of list.children) layout.forget(child);
      list.replaceChildren();
      cards.clear();
      start = Math.floor(index / size) * size;
      rendered = start;
      previousDay = null;
      ctx.starts.set(key, start);
      ctx.pages.set(key, size);
      firstPage(size, focusFirst);
    }
    function firstPage(count, focusFirst) {
      if (start) {
        const back = remember(button(`Более новые записи (${start})`, () => showPage(start - 1, true)), `${key}:back`);
        list.append(back);
        layout.watch(back);
      }
      append(count, focusFirst);
    }
    function follow(index) {
      if (index < start || index >= rendered + size) showPage(index, false);
      else if (index >= rendered) {
        append(index + 1 - rendered, false);
        ctx.pages.set(key, rendered - start);
      }
      requestAnimationFrame(() => {
        const target = cards.get(index);
        if (!target?.isConnected) return;
        target.focus({ preventScroll: true });
        target.scrollIntoView({ block: 'center' });
      });
    }
    function jump(index, direction) {
      const row = rows[index];
      const date = dateNode(representative(row).event.at)?.textContent || 'Дата не указана';
      const control = button(`${direction} · ${date}`, () => follow(index), 'timeline-jump');
      control.setAttribute('aria-label', `${direction} в этой ветке · ${date} · ${row.title}`);
      return remember(control, `${key}:jump:${direction}:${row.event.id}`);
    }
    function append(amount, clicked) {
      const end = Math.min(rows.length, rendered + amount);
      const items = [];
      for (let index = rendered; index < end; index++) {
        const row = rows[index];
        const day = dayKey(row.event.at);
        if (day !== previousDay) {
          const full = dayLabel(row.event.at, true);
          items.push(el('h4', { class: 'timeline-day', 'data-day': day, title: full, 'aria-label': full }, dayLabel(row.event.at)));
          previousDay = day;
        }
        const item = build(row);
        if (row.type === 'task' || row.type === 'stage') {
          if (!ctx.lanes.has(row.id)) ctx.lanes.set(row.id, ctx.lanes.size);
          const lane = ctx.lanes.get(row.id);
          const family = row.stage && (row.stage.track_id || row.stage.id);
          let side = lane % 2;
          if (forkFamilies.get(family)?.size > 1) {
            if (!treeLanes.has(family)) treeLanes.set(family, treeLanes.size % 2);
            const stemSide = treeLanes.get(family);
            const slot = stageSlots.get(row.stage.id).get(row.id) ?? 0;
            side = (stemSide + slot) % 2;
            item.dataset.forkTrack = family;
            item.dataset.forkStage = row.stage.id;
            item.dataset.branch = row.id;
          }
          item.dataset.side = side ? 'right' : 'left';
          item.dataset.tone = ['blue', 'lilac', 'mint'][lane % 3];
          const card = item.querySelector('.timeline-branch-card');
          cards.set(index, remember(card, `${key}:card:${row.event.id}`));
          card.tabIndex = -1;
          // Show the real starter on the oldest represented stop, not the current assignee.
          if (!older.has(index)) {
            const starter = branchStarter((row.task || row.stage)?.events);
            if (starter) card.querySelector('.timeline-branch-title')?.prepend(starterMark(ctx, starter));
          }
          if (newer.has(index) || older.has(index)) {
            card.append(el('div', { class: 'timeline-branch-jumps' },
              newer.has(index) ? jump(newer.get(index), '↑ Позже') : null,
              older.has(index) ? jump(older.get(index), '↓ Раньше') : null));
          }
          if (older.has(index)) item.dataset.continuesDown = '';
        }
        items.push(item);
      }
      list.append(...items);
      items.forEach(node => layout.watch(node));
      rendered = end;
      if (clicked) ctx.pages.set(key, rendered - start);
      if (rendered < rows.length) {
        more.textContent = `Показать ещё (${rows.length - rendered})`;
        list.append(more);
        layout.watch(more);
      } else more.remove();
      if (clicked === true && items.length) {
        const first = items.find(item => item.classList?.contains('timeline-branch-group')) || items[0];
        first.tabIndex = -1;
        first.focus();
      }
    }
    firstPage(ctx.pages.get(key) || size, false);
    return list;
  }

  function taskBranch(ctx, task) {
    const details = el('details', { class: 'timeline-task' }, remember(el('summary', {},
      el('span', { class: 'timeline-task-name' }, el('small', {}, task.id), el('strong', {}, task.title || task.id)),
      badge(task.status, taskStatus[task.status])), `task:${task.id}`));
    details.open = ctx.openTasks.has(task.id);
    const body = el('div', { class: 'timeline-task-body' });
    details.append(body);
    function fill() {
      if (body.hasChildNodes()) return;
      if (task.work?.verdict_text) body.append(muted(task.work.verdict_text));
      body.append(moreList(ctx, `task:${task.id}:events`, latest((task.events || []).map(event => ({ event, task }))),
        row => eventCard(ctx, row, false), 8, 'Записей о работе пока нет.'));
    }
    if (details.open) fill();
    details.addEventListener('toggle', () => {
      if (details.open) { ctx.openTasks.add(task.id); fill(); }
      else ctx.openTasks.delete(task.id);
    });
    return details;
  }

  // Any task of the project by its words or its number, the finished and the removed ones too: its whole
  // history opens in place of the feed until the search is cleared.
  function taskSearch(ctx, data, feed, toggle) {
    const search = remember(el('input', { type: 'search', placeholder: 'Название или номер задачи', 'aria-label': 'Поиск по задачам' }), 'search');
    search.value = ctx.search;
    const found = el('div', { class: 'timeline-found' });
    const count = el('span', { class: 'timeline-muted', role: 'status' });
    function draw() {
      ctx.search = search.value;
      const query = search.value.trim().toLocaleLowerCase('ru');
      feed.hidden = toggle.hidden = Boolean(query);
      found.hidden = !query;
      count.textContent = '';
      if (!query) { found.replaceChildren(); return; }
      const exact = data.tasks.filter(task => task.id.toLocaleLowerCase('ru') === query);
      const rows = exact.length ? exact : data.tasks.filter(task => `${task.id} ${task.title || ''}`.toLocaleLowerCase('ru').includes(query));
      count.textContent = rows.length ? `Найдено: ${rows.length}` : 'Таких задач нет';
      found.replaceChildren(moreList(ctx, `search:${query}`, rows, task => taskBranch(ctx, task), pageSize, ''));
    }
    search.addEventListener('input', draw);
    ctx.findTask = id => {
      search.value = id;
      ctx.openTasks.add(id);
      draw();
      const task = found.querySelector('details');
      if (!task) return;
      task.firstElementChild.focus({ preventScroll: true });
      search.scrollIntoView({ block: 'nearest' });
    };
    draw();
    return { search, count, found };
  }

  function workGroups(data, rows) {
    const byId = new Map();
    for (const row of rows) {
      const previous = byId.get(row.event.id);
      if (!previous || row.task || row.stage) byId.set(row.event.id, row);
    }
    const taskById = new Map(data.tasks.map(task => [task.id, task]));
    const stageById = new Map(data.stages.map(stage => [stage.id, stage]));
    const groups = [];
    const seen = new Set();
    for (const source of rows) {
      const row = byId.get(source.event.id);
      if (!row || seen.has(row.event.id)) continue;
      seen.add(row.event.id);
      const task = row.task && taskById.get(row.task.id);
      const stage = (task && stageById.get(task.stage_id)) || (row.stage && stageById.get(row.stage.id));
      const type = row.event.kind === 'route_set' ? 'route' : task ? 'task' : stage ? 'stage' : 'event';
      const id = task ? `task:${task.id}` : stage ? `stage:${stage.id}` : `event:${row.event.id}`;
      const day = dayKey(row.event.at);
      const previous = groups[groups.length - 1];
      // A second result is a distinct stop on the branch, even on the same day.
      if (type !== 'event' && type !== 'route' && previous?.id === id && previous.day === day
          && !(row.event.kind === 'result' && previous.events.some(item => item.event.kind === 'result'))) {
        previous.events.push(row);
        continue;
      }
      groups.push({ id, type, day, title: task?.title || stage?.title || (type === 'route' ? 'Маршрут задан' : 'Событие проекта'),
        task, stage, status: task?.status || stage?.status, events: [row], event: row.event });
    }
    return groups;
  }

  function representative(group) {
    return group.events.find(row => row.event.kind === 'result')
      || group.events.find(row => row.event.kind !== 'take') || group.events[0];
  }

  function branchGroup(ctx, group) {
    if (group.type === 'route') {
      const event = group.events[0].event;
      const key = `route:${event.id}`;
      const details = el('details', { class: 'timeline-route-milestone' },
        remember(el('summary', {}, el('strong', {}, 'Маршрут задан'), dateNode(event.at)), `${key}:summary`),
        el('p', { class: 'timeline-event-text' }, event.text || 'Цель не указана.'));
      details.open = ctx.expanded.has(key);
      details.addEventListener('toggle', () => {
        if (details.open) ctx.expanded.add(key);
        else ctx.expanded.delete(key);
      });
      return details;
    }
    if (group.type === 'event') {
      return el('div', { class: 'timeline-center-event' }, eventCard(ctx, group.events[0], true, false));
    }
    const focus = representative(group);
    if (!focus) return null;
    const event = focus.event;
    const key = `${group.id}:${group.event.id}`;
    const stage = group.task && group.stage ? stageLink(ctx, group.stage, 'timeline-stage-link') : null;
    const target = group.task || group.stage;
    const title = el('h4', { class: 'timeline-branch-title' }, group.task
      ? button(group.title || target.id, () => ctx.findTask(target.id), 'timeline-title-link') : stageLink(ctx, group.stage, 'timeline-title-link'));
    const status = group.status ? badge(group.status, taskStatus[group.status] || stageStatus[group.status] || group.status) : null;
    const meta = el('div', { class: 'timeline-branch-meta' }, dateNode(event.at),
      event.by ? actorNode(ctx, event.by) : null, status);
    const text = event.kind === 'take' ? '' : (typeof event.text === 'string' ? event.text.trim() : '');
    const firstLine = text.split('\n').map(line => line.trim()).find(Boolean) || '';
    const excerpt = firstLine.length > 230 ? firstLine.slice(0, 227).replace(/\s+\S*$/, '') + '…' : firstLine;
    const summary = statusChange(event) || (excerpt ? el('p', { class: 'timeline-branch-excerpt' }, excerpt)
      : event.kind === 'take' ? el('p', { class: 'timeline-branch-excerpt' }, 'Отчёта пока нет.')
        : muted(event.label || event.kind || 'Отчёт'));
    const attachments = Array.isArray(event.attachments) ? event.attachments : [];
    const previewItem = attachments.find(item => item.kind === 'image' || item.kind === 'video');
    const preview = previewItem ? attachmentNode(ctx, previewItem) : null;
    if (preview) preview.classList.add('timeline-branch-preview');
    const detailKey = key + ':history';
    const disclosure = el('details', { class: 'timeline-branch-detail' },
      remember(el('summary', {}, event.kind === 'result' ? 'Открыть отчёт' : 'Подробности'), detailKey));
    const fill = () => {
      if (disclosure.children.length === 1) {
        disclosure.append(moreList(ctx, detailKey, group.events, row => eventCard(ctx, row, true, false,
          row === focus ? { preview: previewItem } : null), 5));
      }
    };
    disclosure.open = ctx.expanded.has(detailKey);
    if (disclosure.open) fill();
    disclosure.addEventListener('toggle', () => {
      if (disclosure.open) { ctx.expanded.add(detailKey); fill(); }
      else ctx.expanded.delete(detailKey);
    });
    const card = el('article', { class: 'timeline-branch-card', 'data-primary-kind': event.kind },
      stage, title, meta, summary, preview, disclosure);
    return el('section', { class: 'timeline-branch-group', 'data-group-type': group.type }, card);
  }

  function view(ctx, data) {
    ctx.actors = data.actors || {};
    const rows = latest([...data.events.map(event => ({ event })),
      ...data.stages.flatMap(stage => (stage.events || []).map(event => ({ event, stage }))),
      ...data.tasks.flatMap(task => (task.events || []).map(event => ({ event, task, stage: data.stages.find(item => item.id === task.stage_id) })))]);
    const questions = new Map();
    for (const row of rows) {
      const question = row.event.question;
      if (question && question.answer_url && !questions.has(question.id)) {
        questions.set(question.id, row);
      }
    }
    let waiting = null;
    if (questions.size) {
      const pendingRows = [...questions.values()];
      const fromProject = pendingRows.filter(row => row.event.kind === 'project_question').length;
      const fromAgents = pendingRows.length - fromProject;
      const sources = [fromProject && `Из проекта — ${fromProject}`, fromAgents && `От агентов — ${fromAgents}`].filter(Boolean);
      const waitingHeading = el('h3', { tabindex: '-1' }, `Ждут ответа (${questions.size})`);
      const waitingSummary = el('summary', { class: 'timeline-waiting-summary' }, waitingHeading,
        el('span', { class: 'timeline-waiting-count' }, sources.join(' · ')));
      const waitingDetails = el('details', { class: 'timeline-waiting' }, waitingSummary,
        moreList(ctx, 'questions', pendingRows, row => el('article', { class: 'timeline-question' },
        el('div', { class: 'timeline-event-head' }, dateNode(row.event.at), row.event.by ? actorNode(ctx, row.event.by) : null),
        el('p', { class: 'timeline-event-text' }, row.event.question.text || row.event.text || row.event.question.id),
        el('div', { class: 'timeline-controls' }, button('Ответить', () => ctx.go('questions', { sel: row.event.question.id }), 'primary small'))), 2));
      waitingDetails.open = ctx.waitingOpen;
      waitingDetails.addEventListener('toggle', () => { ctx.waitingOpen = waitingDetails.open; });
      waiting = waitingDetails;
    }
    const activity = el('div');
    const toggle = remember(button('', () => { ctx.all = !ctx.all; drawActivity(); }, 'link'), 'activity-filter');
    function drawActivity() {
      const work = ctx.all ? rows : rows.filter(({ event, task, stage }) => {
        if (!activityKinds.has(event.kind) && !event.question) return true;
        if (event.kind !== 'take') return false;
        return ['in_progress', 'blocked', 'review', 'returned'].includes(task?.status)
          || ['in_work', 'submitted'].includes(stage?.status);
      });
      activity.replaceChildren(datedList(ctx, `activity:${ctx.all}`, workGroups(data, work), group => branchGroup(ctx, group), 8,
        rows.length ? 'Отчётов о работе пока нет. Остальное — за кнопкой «Все записи».' : window.BBStubs.empty({ glyph: 'timeline', title: 'Журнал пока пуст', about: 'Здесь складывается история проекта: кто взял задачу, что сдал, что вы приняли и решили.' })));
      toggle.textContent = ctx.all ? 'Только работа' : `Все записи (${rows.length})`;
    }
    drawActivity();
    const { search, count, found } = taskSearch(ctx, data, activity, toggle);
    const recent = el('section', { class: 'timeline-activity', 'aria-label': 'Лента событий' },
      rows.length || data.tasks.length ? el('div', { class: 'timeline-activity-controls' }, data.tasks.length ? search : null, count, rows.length ? toggle : null) : null,
      found, activity);
    return el('div', { class: 'timeline-view' },
      data.errors?.length ? el('p', { class: 'timeline-notice' }, `Часть данных не прочиталась. ${data.errors.join(' ')}`) : null,
      waiting, recent);
  }

  async function load(ctx, again = false) {
    if (ctx.pending) { ctx.reloadAfter ||= again; return; }
    ctx.pending = true;
    ctx.refresh.disabled = true;
    ctx.note.textContent = ctx.snapshot ? '' : 'Читаю журнал проекта…';
    try {
      const data = await json(`${base(ctx)}/timeline`);
      const snapshot = JSON.stringify(data);
      if (snapshot !== ctx.snapshot) {
        const active = document.activeElement;
        const key = active?.dataset.timelineKey;
        const caret = active?.selectionStart;
        const selection = active?.selectionEnd;
        const restore = key && ctx.body.contains(active);
        ctx.body.replaceChildren(view(ctx, data));
        if (ctx.wanted) { const id = ctx.wanted; ctx.wanted = null; ctx.findTask(id); }
        if (restore) {
          const restored = [...ctx.body.querySelectorAll('[data-timeline-key]')].find(item => item.dataset.timelineKey === key);
          if (restored) {
            restored.focus({ preventScroll: true });
            if (caret != null && typeof restored.setSelectionRange === 'function') restored.setSelectionRange(caret, selection);
          }
        }
        ctx.snapshot = snapshot;
      }
      ctx.note.textContent = '';
    } catch (error) {
      ctx.note.textContent = `Не удалось обновить ленту. ${error.message}`;
    } finally {
      ctx.pending = false;
      ctx.refresh.disabled = false;
      if (ctx.reloadAfter) { ctx.reloadAfter = false; load(ctx); }
    }
  }

  function panel(options) {
    const ctx = { ...options, expanded: new Set(), pages: new Map(), starts: new Map(), lanes: new Map(),
      openTasks: new Set(), all: false, waitingOpen: false, search: '', wanted: null, body: el('div'),
      note: el('p', { role: 'status', class: 'timeline-muted' }) };
    ctx.refresh = button('Обновить', () => load(ctx), 'secondary small');
    const node = el('div', { class: 'timeline' }, el('header', { class: 'timeline-heading timeline-top' },
      el('h2', {}, 'Таймлайн проекта'), ctx.refresh), ctx.note, ctx.body);
    node.addEventListener('compositionstart', () => { ctx.composing = true; });
    node.addEventListener('compositionend', () => { ctx.composing = false; });
    panels.set(node, ctx);
    return node;
  }

  function open(node) {
    const ctx = panels.get(node);
    if (!ctx) return;
    load(ctx);
    if (ctx.timer) return;
    ctx.timer = setInterval(() => {
      if (!node.isConnected) {
        clearInterval(ctx.timer);
        ctx.timer = null;
        ctx.layout?.close();
        ctx.snapshot = null;
        return;
      }
      if (!document.hidden && node.getClientRects().length && !ctx.composing
        && ![...node.querySelectorAll('video')].some(video => !video.paused)) load(ctx);
    }, 5500);
  }

  // Another tab leads to one task: at once when the journal is read, otherwise as soon as it is.
  function find(node, taskId) {
    const ctx = panels.get(node);
    if (!ctx) return;
    if (ctx.findTask) ctx.findTask(taskId);
    else ctx.wanted = taskId;
  }

  window.BBTimeline = { panel, open, find };
})();
