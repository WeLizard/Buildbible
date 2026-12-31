// A.2: the owner gives work to an agent; BuildBible runs it and shows, as a conversation, what it does.
// No HTML from agent output: every text goes through textContent; a small reader turns markdown
// into paragraphs, lists and code blocks built from DOM nodes.
(function () {
  'use strict';

  const POLL_MS = 1200;
  const KIND = { task: 'задача', question: 'вопрос проекта', stage: 'этап маршрута',
    verify: 'сверка этапов со слов владельца', place: 'раскладка задач по этапам', free: 'поручение', duty: 'дежурство' };
  const STATUS = { running: ['работает', 'in_progress'], finished: ['закончил', 'done'], failed: ['не выполнено', 'blocked'],
    cancelled: ['остановлен', 'backlog'], interrupted: ['прерван', 'blocked'] };
  const state = {}; // project id -> { sel, data }

  const el = globalThis.BBControls.shell;

  async function api(path, options = {}) {
    const res = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : (res.statusText || 'Ошибка'));
    return body;
  }

  const toast = globalThis.BBControls.toastFor(3500);

  const base = id => `/api/connected/${encodeURIComponent(id)}`;
  const st = id => state[id] || (state[id] = { sel: null, data: null });
  function fmtTime(sec) {
    if (sec === null || sec === undefined) return '';
    const s = Math.round(sec);
    return s < 60 ? `${s} с` : `${Math.floor(s / 60)} мин ${s % 60} с`;
  }
  function since(iso) {
    const t = Date.parse(iso || '');
    return Number.isNaN(t) ? null : (Date.now() - t) / 1000;
  }

  // ---- Markdown as text: paragraphs, lists, headings, code blocks; **bold** and `code` inline ----------
  function inline(text) {
    const out = [];
    const re = /(\*\*[^*]+\*\*|`[^`]+`)/g;
    let at = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > at) out.push(text.slice(at, m.index));
      out.push(m[0][0] === '`' ? el('code', {}, m[0].slice(1, -1)) : el('strong', {}, m[0].slice(2, -2)));
      at = m.index + m[0].length;
    }
    if (at < text.length) out.push(text.slice(at));
    return out;
  }

  function prose(text) {
    const box = el('div', { class: 'ag-prose' });
    const lines = String(text || '').replace(/\r/g, '').split('\n');
    let list = null, para = [];
    const flush = () => {
      if (para.length) box.appendChild(el('p', {}, inline(para.join(' '))));
      para = [];
    };
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      if (/^\s*```/.test(line)) {
        flush(); list = null;
        const code = [];
        for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) code.push(lines[i]);
        box.appendChild(el('pre', { class: 'ag-code' }, code.join('\n')));
        continue;
      }
      const item = line.match(/^\s*(?:[-*•]|\d+[.)])\s+(.*)$/);
      const head = line.match(/^\s*#{1,6}\s+(.*)$/);
      if (item) {
        flush();
        if (!list) { list = el('ul', {}); box.appendChild(list); }
        list.appendChild(el('li', {}, inline(item[1])));
      } else if (head) {
        flush(); list = null;
        box.appendChild(el('p', { class: 'ag-head' }, inline(head[1])));
      } else if (!line.trim()) {
        flush(); list = null;
      } else {
        list = null;
        para.push(line.trim());
      }
    }
    flush();
    return box;
  }

  const QUESTIONS = '__questions__'; // the tab shows the waiting questions instead of one run
  const DUTY = '__duty__'; // the tab shows the project's agent on duty (duty.js)
  const NEW = '__new__'; // the tab shows the form of a new errand
  // Errands that make sense in any project: one click puts the words into the form, the owner may change them.
  const EXAMPLES = [
    ['Что сделано за неделю', 'Расскажи простыми словами, что сделано в проекте за последнюю неделю и что из этого я могу посмотреть сам.'],
    ['Что делать дальше', 'Посмотри список задач и состояние проекта. Назови три задачи, которые сейчас важнее остальных, и объясни почему.'],
    ['Проверить последние изменения', 'Проверь последние изменения в проекте: нет ли ошибок, забытых кусков и того, что сломает уже готовое. Ничего не исправляй, только перечисли найденное.'],
    ['Разобрать список задач', 'Пройди по открытым задачам и сверь их с проектом: какие уже сделаны, какие устарели, какие повторяют друг друга.'],
  ];

  // ---- Giving work: one small form, the same from a task, a question, a stage or the Agents tab ------
  let runnersCache = null;
  // Are phone notifications on anywhere (V-111)? Only then a conversation offers to turn them off for itself.
  let pushOnCache = null;
  const pushOn = () => pushOnCache || (pushOnCache = fetch('/api/push').then(r => (r.ok ? r.json() : null))
    .then(d => !!(d && d.devices && d.devices.length)).catch(() => false));
  window.addEventListener('bb-push-changed', () => { pushOnCache = null; });
  async function runners(projectId) {
    if (runnersCache) return runnersCache;
    const data = await api(`${base(projectId)}/runs`);
    runnersCache = data.runners.filter(r => r.id);
    setTimeout(() => { runnersCache = null; }, 30000);
    return runnersCache;
  }

  // The agent programs found on this computer (the machine bar's list). ``unread``: the list has not come, so nothing is known.
  let foundCache = null;
  async function foundAgents() {
    if (foundCache) return foundCache;
    try { foundCache = ((await api('/api/machine/status')).agents || []).filter(a => a.found); } catch (e) { return Object.assign([], { unread: true }); }
    setTimeout(() => { foundCache = null; }, 30000);
    return foundCache;
  }

  const WINDOW = '__window__'; // the work is left for an agent that works in its own window; nothing is started

  // Two ways to give work. A runner starts a command-line agent without a window — that program has a sign-in
  // of its own, apart from any desktop application of the same vendor. «Агент, открытый у меня в окне» starts nothing: the work
  // becomes a task the agent sees in its own window, where the owner is already signed in.
  // A runner whose last start failed for want of a sign-in stays in the list (the owner may have signed in
  // since), but is not chosen by itself: the window is, where the owner is signed in.
  function agentPicker(list, withWindow) {
    const usable = list.filter(r => r.available && !r.signed_out);
    const state = r => (!r.available ? ': не найден на компьютере' : r.signed_out ? ': нет входа в программу'
      : r.verified ? '' : ', ещё не проверен');
    const pick = el('select', { class: 'ag-pick', 'aria-label': 'Кому поручить' },
      ...list.map(r => el.option({ value: r.id, disabled: !r.available,
        title: r.signed_out ? 'Прошлый запуск этой программы не прошёл: она не вошла в учётную запись'
          : r.available && !r.verified ? 'Запуск этого агента из BuildBible ещё ни разу не проверялся настоящей работой: может не сработать' : null },
      `${r.title}${state(r)}`)),
      withWindow ? el.option({ value: WINDOW }, 'Агент, открытый у меня в окне') : null);
    if (usable.length) pick.value = (usable.find(r => r.verified) || usable[0]).id;
    else if (withWindow) pick.value = WINDOW;
    else if (list.some(r => r.available)) pick.value = list.find(r => r.available).id;
    return pick;
  }

  // What the chosen runner's last start said about its sign-in, in the owner's words.
  function signinNote(r) {
    if (!r || !r.signed_out) return '';
    const when = r.signin_at ? ` (${window.BBNow.moment(r.signin_at)})` : '';
    return `Прошлый запуск ${r.title}${when} не прошёл: программа не вошла в учётную запись. `
      + 'Её вход — свой, отдельный от настольного приложения; пока вы не войдёте в неё, запуск не сработает. ';
  }

  // Said plainly under the form: which agent programs found on this computer cannot be STARTED from here —
  // so the short list does not look like «the others were not found» — and that they can still get the work
  // in their own windows.
  function othersNote(list, found) {
    const can = new Set(list.map(r => r.agent));
    const cannot = found.filter(a => !can.has(a.client)).map(a => a.title);
    if (!cannot.length) return null;
    return el('p', { class: 'cx-muted ag-others' },
      `Запустить отсюда нельзя: ${cannot.join(', ')}. Это отдельные приложения со своим входом в учётную запись; `
      + 'поручить работу им можно пунктом «Агент, открытый у меня в окне».');
  }

  // Which agents are connected to the project: only they see the work left for a window.
  async function connectedAgents(projectId, found) {
    try {
      const data = await api(`${base(projectId)}/tools`);
      const on = (data.buildbible || {}).connected || {};
      const title = id => (found.find(a => a.client === id) || {}).title || id;
      const names = (data.clients || []).filter(c => on[c.client]).map(c => c.title || title(c.client));
      // an application that shares the settings of a connected agent is connected with it
      found.filter(a => a.shares && on[a.shares] && !names.includes(a.title)).forEach(a => names.push(a.title));
      return names;
    } catch (e) { return null; }
  }

  function editsBox() {
    const box = el.check({ class: 'ag-edits-box' });
    const label = el('label', { class: 'ag-edits' }, box,
      el('span', {}, 'Разрешить менять файлы проекта'),
      el('span', { class: 'cx-muted' }, 'без этого агент только читает и отвечает'));
    return { box, label };
  }

  // Opens a form in ``host``. ``spec``: { projectId, kind, item, title, onStarted, stay }; ``stay``: the owner stays
  // on the screen he gave the errand from.
  async function assign(host, spec) {
    host.querySelectorAll(':scope > .cx-composer').forEach(c => c.remove());
    const box = el('div', { class: 'cx-composer ag-assign' }, el('p', { class: 'cx-muted' }, 'Узнаю, какие агенты есть…'));
    host.appendChild(box);
    let list;
    try { list = await runners(spec.projectId); } catch (e) { box.replaceChildren(el('p', { class: 'cx-warn' }, e.message)); return; }
    const free = spec.kind === 'free';
    // A free piece of work becomes a task an agent sees in its own window; a check of the owner's word
    // becomes the request «сверить», which a connected agent sees the same way.
    const verifyWindow = spec.kind === 'verify' && Array.isArray(spec.stages) && spec.stages.length > 0;
    const withWindow = free || verifyWindow;
    if (!list.some(r => r.available) && !withWindow) {
      const titles = [...new Set(list.map(r => r.title))];
      box.replaceChildren(...[el('p', { class: 'ag-none' }, 'Поручить некому: программы ИИ-агента на этом компьютере нет. Работать можно и без неё.'
        + (spec.kind === 'task' ? ' Беритесь за задачу кнопкой «Делаю сам».' : '')),
      titles.length ? el('p', { class: 'cx-muted' }, `Отсюда запускаются: ${titles.join(', ')}. Установите одну из этих программ, и она появится здесь.`) : null,
      el('div', { class: 'cx-row' }, el('button', { class: 'secondary', type: 'button', on: { click: () => box.remove() } }, 'Закрыть'))].filter(Boolean));
      return;
    }
    const found = await foundAgents();
    if (!box.isConnected) return;
    const pick = agentPicker(list, withWindow);
    const area = el('textarea', { rows: free ? 4 : 3, maxlength: '8000', 'aria-label': 'Поручение',
      placeholder: free ? 'Что сделать агенту: вопрос, проверка, план, правка…' : 'Примечание к поручению (необязательно): на что смотреть, чего не трогать' });
    if (spec.note) {  // e.g. the conveyor names the thing and the step; the owner may edit it and sees it whole, from its beginning
      area.value = spec.note;
      area.rows = Math.min(14, Math.max(area.rows, spec.note.split('\n').reduce((n, line) => n + Math.ceil((line.length + 1) / 70), 0)));
      area.setSelectionRange(0, 0);
    }
    const edits = editsBox();
    const go = el('button', { class: 'primary', type: 'button' }, 'Поручить');
    const what = spec.title ? el('p', { class: 'ag-assign-what' }, el('span', { class: 'cx-muted' }, `${KIND[spec.kind]}: `), spec.title) : null;
    const warn = el('p', { class: 'cx-warn ag-assign-warn', hidden: true });
    const how = el('p', { class: 'cx-muted ag-assign-note' });
    const more = el('details', { class: 'ag-how' }, el('summary', {}, 'Как это будет'), how, othersNote(list, found));
    const examples = spec.standing ? el('div', { class: 'ag-examples' }, el('span', { class: 'cx-muted' }, 'Например:'),
      ...EXAMPLES.map(([name, text]) => el.action({ class: 'pj-chip', title: text, on: { click: () => { area.value = text; area.focus(); } } }, name))) : null;
    box.replaceChildren(...[el('h4', { class: 'ag-assign-head' }, spec.standing ? 'Что сделать?' : 'Поручить агенту'), what, area, examples,
      el('div', { class: 'ag-assign-set' }, list.length > 1 || withWindow ? el('label', { class: 'ag-who' }, 'Кто делает', pick) : null, edits.label), warn,
      el('div', { class: 'cx-row' }, go, spec.standing ? null : el('button', { class: 'secondary', type: 'button', on: { click: () => box.remove() } }, 'Отмена')),
      more].filter(Boolean));
    const say = (text, way) => { warn.replaceChildren(text, ...(way ? [' ', way] : [])); warn.hidden = !text; };
    let readers = null; // who is connected to the project; null while it is not known
    const explain = async () => {
      const toWindow = pick.value === WINDOW;
      edits.label.hidden = toWindow; // what the agent may change is decided in its own window, by its own rules
      area.hidden = toWindow && verifyWindow; // the request to check carries no note: the stages say what to check
      go.textContent = toWindow ? (verifyWindow ? 'Попросить агента сверить' : 'Оставить поручение') : 'Поручить';
      if (!toWindow) {
        const runner = list.find(r => r.id === pick.value);
        say(signinNote(runner) + (runner && runner.signed_out && withWindow ? 'Можно выбрать «Агент, открытый у меня в окне».' : ''));
        how.textContent = 'Агент начнёт сразу, без своего окна: в папке проекта. Каждый его шаг виден на вкладке «Агенты», остановить его можно в любой момент. '
          + 'Когда он закончит, итог появится в «Ждут меня». Коммитов и публикаций он не делает. '
          + 'У такого запуска свой вход в учётную запись: вход в настольном приложении на него не распространяется.';
        return;
      }
      say('');
      how.textContent = verifyWindow
        ? 'Ничего не запускается: этапы получат отметку «агент сверяет». Агент, подключённый к проекту, увидит просьбу в своём окне при следующем сообщении, сверит каждый этап с файлами и отчитается сюда же. Принимаете вы.'
        : 'Поручение станет задачей проекта. Агент увидит её в своём окне при следующем сообщении и отчитается сюда же. '
          + 'Если в проекте включено дежурство, задача разбудит и дежурного агента.';
      const names = readers = await connectedAgents(spec.projectId, found);
      if (pick.value !== WINDOW || !how.isConnected) return;
      if (names && names.length) how.textContent += ` К проекту подключены: ${names.join(', ')}.`;
      else if (names && (found.length || found.unread)) {
        say('К этому проекту не подключён ни один агент: прочитать поручение некому.', el.action({ class: 'link',
          on: { click: () => document.dispatchEvent(new CustomEvent('bb:connect-agent', { detail: { id: spec.projectId } })) } }, 'Подключить агента'));
      } else if (names) say('ИИ-агента на этом компьютере нет. Поручение запишется в задачи проекта, и агент прочитает его, когда вы его установите и подключите.');
    };
    pick.addEventListener('change', explain);
    explain();
    // The standing form of the «Агенты» tab opens by itself: a cursor there would say «the owner is typing» to the page.
    if (!spec.standing) area.focus();
    go.addEventListener('click', async () => {
      const note = area.value.trim();
      if (free && !note) { window.BBControls.askFor(area, 'Сначала напишите, что сделать'); return; }
      go.disabled = true;
      if (pick.value === WINDOW && verifyWindow) { // the owner's request to check: the same record as «Попросить агента сверить»
        try {
          const made = await api(`${base(spec.projectId)}/route/verify-said`, { method: 'POST', body: JSON.stringify({ stages: spec.stages }) });
          box.remove();
          const n = (made.requested || []).length;
          toast(n ? `Попросили агента сверить этапы: ${n}. Его ответ появится на этапах.` : 'Агента уже попросили сверить эти этапы.');
          if (spec.onStarted) spec.onStarted(made);
        } catch (e) { toast(e.message, true); go.disabled = false; }
        return;
      }
      if (pick.value === WINDOW) { // a task of the owner: agents connected to the project get it as a change to take
        try {
          const made = await api(`${base(spec.projectId)}/events`, { method: 'POST', body: JSON.stringify({ kind: 'create', text: note }) });
          if (spec.standing) area.value = ''; else box.remove();
          go.disabled = false;
          toast(made.duty_event
            ? `Поручение записано в задачи проекта. ${made.duty_note}`
            : `Поручение записано в задачи проекта. ${readers && !readers.length ? 'Прочитать его пока некому: ни один агент к проекту не подключён.' : 'Агент увидит его в своём окне; ход — на вкладке «Задачи».'}`);
          if (!spec.stay) document.dispatchEvent(new CustomEvent('bb:open-project', { detail: spec.projectId }));
        } catch (e) { toast(e.message, true); go.disabled = false; }
        return;
      }
      try {
        const run = await api(`${base(spec.projectId)}/runs`, { method: 'POST', body: JSON.stringify({
          runner: pick.value, kind: spec.kind, item: spec.item || null, note, allow_edits: edits.box.checked }) });
        if (spec.standing) { area.value = ''; go.disabled = false; } else box.remove();
        toast('Агент получил поручение и начал работу.');
        st(spec.projectId).sel = run.id;
        // The project page opens the «Агенты» tab on this run, wherever the work was given.
        if (!spec.stay) document.dispatchEvent(new CustomEvent('bb:agent-run', { detail: { projectId: spec.projectId, run } }));
      } catch (e) { toast(e.message, true); go.disabled = false; }
    });
  }

  function assignButton(spec, { label = 'Поручить агенту', cls = 'secondary', host } = {}) {
    return el('button', { class: cls, type: 'button', title: 'Агент сделает это сам и покажет, как работает',
      on: { click: ev => assign(host || ev.currentTarget.closest('.pj-detail-acts, .cx-item, .rt-panel, .rt-said, .pj-detail') || ev.currentTarget.parentElement, spec) } }, label);
  }

  // ---- The Agents tab ---------------------------------------------------------------------------------
  function statusChip(run) {
    const [text, cls] = STATUS[run.status] || [run.status_text || run.status, 'backlog'];
    return el('span', { class: `task-badge ${cls}` }, text);
  }

  function runCard(run, on, pick) {
    const live = run.status === 'running';
    const meta = [STATUS[run.status] ? STATUS[run.status][0] : run.status_text || run.status, run.agent, window.BBNow.moment(run.started_at)];
    const unread = run.unread && !on; // the open conversation is being read right now
    return el('li', { class: 'ag-card' + (on ? ' is-picked' : '') + (live ? ' is-live' : '') + (unread ? ' is-unread' : '') },
      el.action({ class: 'ag-card-open', 'aria-current': on ? 'true' : null, on: { click: () => pick(run.id) } },
        el('span', { class: 'ag-card-top' }, el('span', { class: `ag-dot is-${run.status}`, 'aria-hidden': 'true' }),
          el('span', { class: 'ag-card-title' }, run.title || KIND[run.kind]),
          unread ? el('span', { class: 'ag-card-new', title: 'Агент закончил, а вы ещё не открывали этот разговор' }, 'новое') : null),
        el('span', { class: 'ag-card-meta' }, meta.filter(Boolean).join(', ')),
        live && run.doing ? el('span', { class: 'ag-card-doing' }, run.doing) : null));
  }

  const CATEGORY = [[/^bb:/, 'bb'], [/^(Read|LS|NotebookRead)$/, 'read'], [/^(Grep|Glob|WebSearch)$/, 'find'],
    [/^(Edit|MultiEdit|Write|NotebookEdit|file_change)$/, 'edit'], [/^(Bash|command_execution)$/, 'run']];
  const category = tool => (CATEGORY.find(([re]) => re.test(tool || '')) || [null, 'other'])[1];

  // Steps -> blocks: each agent message opens a new turn; tool calls and their results go under it.
  function drawSteps(feed, steps, ctx) {
    for (const s of steps) {
      if (s.kind === 'tool_result') {
        const row = ctx.tools[s.for];
        if (row) {
          row.classList.add(s.ok ? 'is-ok' : 'is-bad');
          row.querySelector('.ag-tool-mark').textContent = s.ok ? '✓' : '✗';
          if (s.text) row.querySelector('.ag-tool-more').appendChild(el('pre', { class: 'ag-code' }, s.text));
        }
        continue;
      }
      if (s.kind === 'start') {
        feed.appendChild(el('div', { class: 'ag-sys' + (s.ok ? '' : ' is-bad') }, s.text));
        continue;
      }
      if (s.kind === 'say' || !ctx.turn) {
        ctx.n += 1;
        ctx.turn = el('section', { class: 'ag-turn' }, el('div', { class: 'ag-turn-n' }, `ход ${ctx.n}`));
        ctx.tray = null;
        feed.appendChild(ctx.turn);
      }
      if (s.kind === 'say') {
        ctx.turn.appendChild(el('div', { class: 'ag-say' }, prose(s.text)));
      } else if (s.kind === 'tool') {
        if (!ctx.tray) { ctx.tray = el('ol', { class: 'ag-tools' }); ctx.turn.appendChild(ctx.tray); }
        const more = el('div', { class: 'ag-tool-more' }, s.detail ? el('pre', { class: 'ag-code' }, s.detail) : null);
        const row = el('li', { class: `ag-tool is-${category(s.tool)}` },
          el('details', {}, el('summary', {}, el('span', { class: 'ag-tool-mark', 'aria-hidden': 'true' }, '…'),
            el('span', { class: 'ag-tool-text' }, s.text)), more));
        if (s.id) ctx.tools[s.id] = row;
        ctx.tray.appendChild(row);
      } else if (s.kind === 'note') {
        ctx.turn.appendChild(el('div', { class: 'ag-sys is-bad' }, s.text));
      } else if (s.kind === 'result') {
        ctx.result = s;
      }
    }
  }

  const OUTCOME_TAB = target => (/^stage\./.test(target || '') ? 'overview' : null);

  // The same card as on the tab «Вопросы» (questions.js): an answer, a way back, what became of it.
  const questionBox = (projectId, q, reload) => window.BBQuestions.single({ entry: { projectId, q }, went: reload });

  // Which files the agent read and changed in a run, and how a changed one differs now (V-111). Read-only.
  const FILE_STATE = { M: 'изменён', T: 'изменён', A: 'новый', D: 'удалён', R: 'переименован', C: 'скопирован', U: 'конфликт слияния',
    '??': 'новый, не в git', '!!': 'git его не учитывает', committed: 'изменён и уже в коммите' };

  function diffView(text) {
    const pre = el('pre', { class: 'ag-diff', tabindex: '0' });
    for (const line of text.split('\n')) {
      const cls = line.startsWith('+') && !line.startsWith('+++') ? 'ag-diff-add'
        : line.startsWith('-') && !line.startsWith('---') ? 'ag-diff-del' : line.startsWith('@@') ? 'ag-diff-at' : '';
      pre.appendChild(el('span', { class: cls }, line + '\n'));
    }
    return pre;
  }

  function filesSection(projectId, runId) {
    const box = el('details', { class: 'ag-files' }, el('summary', {}, 'Файлы, которые агент читал и менял'));
    let loaded = false;
    box.addEventListener('toggle', async () => {
      if (!box.open || loaded) return;
      loaded = true;
      box.querySelector(':scope > .ag-files-body')?.remove();
      const body = el('div', { class: 'ag-files-body' }, el('p', { class: 'cx-muted' }, 'Читаю…'));
      box.appendChild(body);
      let data;
      try { data = await api(`${base(projectId)}/runs/${encodeURIComponent(runId)}/files`); }
      catch (e) { body.replaceChildren(el('p', { class: 'cx-warn' }, e.message)); loaded = false; return; }
      const parts = [];
      if (!data.changed.length) parts.push(el('p', { class: 'cx-muted' }, 'Правок файлов в этом запуске нет.'));
      if (data.changed.length) {
        parts.push(el('h5', {}, `Изменил: ${data.changed.length}`));
        parts.push(el('ul', { class: 'ag-file-list' }, ...data.changed.map(f => {
          const state = f.inside ? (f.state ? FILE_STATE[f.state] || f.state : 'сейчас как в начале запуска') : 'вне папки проекта';
          const row = el('li', {}, el('code', {}, f.path), el('span', { class: 'cx-muted' }, ` · ${state}`),
            f.changed_before ? el('span', { class: 'cx-warn' }, ' · был изменён ещё до запуска: в различиях и чужие правки') : null);
          if (f.inside && data.git) {
            const show = el('button', { class: 'link', type: 'button' }, 'различия');
            let open = null;
            show.addEventListener('click', async () => {
              if (open) { open.remove(); open = null; show.textContent = 'различия'; return; }
              show.disabled = true;
              try {
                const d = await api(`${base(projectId)}/runs/${encodeURIComponent(runId)}/files/diff?path=${encodeURIComponent(f.path)}`);
                open = el('div', { class: 'ag-diff-box' }, el('p', { class: 'cx-muted' }, d.note || ''),
                  d.diff ? diffView(d.diff) : d.binary ? null : el('p', { class: 'cx-muted' }, 'Сейчас файл такой же, как в начале запуска.'),
                  d.cut ? el('p', { class: 'cx-muted' }, 'Показано начало: различия длиннее 200 КБ.') : null);
                row.appendChild(open);
                show.textContent = 'скрыть различия';
              } catch (e) { toast(e.message, true); }
              show.disabled = false;
            });
            row.append(' ', show);
          }
          return row;
        })));
      }
      if (data.read.length) {
        parts.push(el('details', { class: 'ag-files-read' }, el('summary', {}, `Читал, не меняя: ${data.read.length}`),
          el('ul', { class: 'ag-file-list' }, ...data.read.map(f => el('li', {}, el('code', {}, f.path),
            f.inside ? null : el('span', { class: 'cx-muted' }, ' · вне папки проекта'))))));
      }
      if (!data.git && data.changed.length) parts.push(el('p', { class: 'cx-muted' }, 'Папка проекта не под git: различия показать не из чего.'));
      parts.push(el('p', { class: 'cx-muted ag-files-hint' }, 'Список собран по вызовам чтения и правки файлов. Что агент прочитал или поменял командами оболочки, здесь не видно — это показывают шаги разговора выше.'));
      body.replaceChildren(...parts);
    });
    return box;
  }

  function conversationView(projectId, runId, go, onList) {
    const host = el('div', { class: 'ag-conv', 'aria-live': 'polite' }, el('p', { class: 'cx-muted' }, 'Загружаю разговор…'));
    let next = 0, timer = null, run = null;
    const ctx = { n: 0, turn: null, tray: null, tools: {}, result: null };
    const head = el('header', { class: 'ag-conv-head' });
    const signalPanel = el('section', { class:'cx-item ag-feedback-signals', hidden:true, 'aria-live':'polite' });
    let signalBusy = false;
    const localFeedback = () => document.documentElement.dataset.publicGateway !== 'true' && document.documentElement.dataset.mobileDevice !== 'true';
    const feed = el('div', { class: 'ag-feed' });
    const tail = el('div', { class: 'ag-tail' });
    const live = el('div', { class: 'ag-live' });

    const reloadAll = () => { if (onList) onList(); };
    const openRun = id => { st(projectId).sel = id; reloadAll(); };
    let watched = false;
    const tk = n => (n >= 1000 ? `${Math.round(n / 1000)} тыс.` : String(n));

    // How full the conversation is (V-111, part 2): only what the agent's own program reported.
    function contextMeter() {
      const c = run.context;
      if (!c) return null;
      const known = c.percent !== null && c.percent !== undefined;
      const full = known && c.percent >= ((run.handoff && run.handoff.at) || 70);
      return el('div', { class: 'ag-ctx' + (full ? ' is-full' : ''),
        title: c.window ? `${tk(c.used)} из ${tk(c.window)} токенов, которые вмещает разговор`
          : 'Сколько вмещает разговор, станет известно, когда агент закончит ход',
        ...(known ? { role: 'meter', 'aria-valuenow': c.percent, 'aria-valuemin': 0, 'aria-valuemax': 100,
          'aria-label': 'Заполненность разговора' } : {}) },
        known ? el('span', { class: 'ag-ctx-bar', 'aria-hidden': 'true' }, el('span', { style: `width:${c.percent}%` })) : null,
        el('span', {}, known ? `Разговор заполнен на ${c.percent} %` : `В разговоре ${tk(c.used)} токенов`));
    }

    // «Подвести итог и продолжить»: the agent writes a handoff here, a new conversation of the same work starts from it.
    async function handOff(btn, text, edits) {
      btn.disabled = true;
      try {
        const h = await api(`${base(projectId)}/runs/${encodeURIComponent(run.id)}/handoff`, { method: 'POST',
          body: JSON.stringify(edits === undefined ? { text } : { text, allow_edits: edits }) });
        openRun(h.id);
      } catch (e) { toast(e.message, true); btn.disabled = false; }
    }
    async function putOff(btn, never) {
      btn.disabled = true;
      try {
        await api(`${base(projectId)}/runs/${encodeURIComponent(run.id)}/handoff/later`, { method: 'POST', body: JSON.stringify({ never }) });
        run.handoff.suggest = false;
        const offer = btn.closest('.ag-handoff');
        if (offer) offer.remove(); // the rest stays as it is, with what he has typed
      } catch (e) { toast(e.message, true); btn.disabled = false; }
    }
    const handOffButton = (cls, text, edits) => el('button', { class: cls, type: 'button',
      title: 'Агент напишет в этом разговоре передачу дел, и работа сама продолжится в новом разговоре, который начнётся с неё',
      on: { click: ev => handOff(ev.currentTarget, text ? text() : '', edits ? edits() : undefined) } }, 'Подвести итог и продолжить');
    // The owner's read mark (V-111): an ended conversation he has open is read; he may mark it unread again.
    const markSeen = seen => api(`${base(projectId)}/runs/${encodeURIComponent(runId)}/seen`, { method: 'POST', body: JSON.stringify({ seen }) });
    let notified = false;
    pushOn().then(on => { notified = on; if (run) paintHead(); });
    // Phone notifications about this one conversation (V-111): it still waits in «Ждут меня» when they are off.
    const quietButton = () => (notified && typeof run.quiet === 'boolean' ? el('button', { class: 'link ag-quiet', type: 'button',
      'aria-pressed': run.quiet ? 'true' : 'false',
      title: run.quiet ? 'Уведомления об этом разговоре на телефон не приходят; в «Ждут меня» он остаётся'
        : 'Не присылать уведомления о том, что этот разговор закончился или агент в нём спрашивает',
      on: { click: async ev => {
        const b = ev.currentTarget;
        b.disabled = true;
        try {
          const r = await api(`${base(projectId)}/runs/${encodeURIComponent(runId)}/quiet`, { method: 'POST', body: JSON.stringify({ quiet: !run.quiet }) });
          run.quiet = r.quiet; paintHead();
        } catch (e) { toast(e.message, true); b.disabled = false; }
      } } }, run.quiet ? 'Вернуть уведомления' : 'Без уведомлений') : null);

    // Explicit, local read-only review of this run, not background logging.
    async function showFeedbackSignals(btn) {
      if (signalBusy || !localFeedback()) return;
      signalBusy = true; btn.disabled = true;
      signalPanel.hidden = false;
      signalPanel.replaceChildren(el('p', { class: 'cx-muted' }, 'Смотрю, где агенту отказывали по нескольку раз…'));
      try {
        const data = await api(`${base(projectId)}/runs/${encodeURIComponent(runId)}/feedback-signals`);
        if (!host.isConnected || data.run_id !== runId) return;
        const seen = { complete: 'Запись запуска просмотрена целиком.', partial: 'Запись просмотрена не вся, поэтому что-то могло остаться незамеченным.',
          unavailable: 'Запись этого запуска не читается.' }[data.coverage] || 'Сколько записи удалось прочитать, неизвестно.';
        const parts = [el('h4', {}, 'Что мешало агенту'),
          el('p', { class: 'cx-muted' }, `${seen} Ищем одно: где инструмент BuildBible отказал агенту несколько раз подряд.`)];
        for (const s of data.signals || []) {
          const title = `Инструмент «${s.tool}» отказывал несколько раз подряд`;
          const actual = `Агент ${s.count} раз подряд получил отказ от «${s.tool}» (запуск ${data.run_id}, строки записи ${s.first_line + 1}–${s.last_line + 1}).${s.recovered_later ? ' Позже получилось.' : ''} Причина пока не известна.`;
          parts.push(el('div', { class: 'cx-item' }, el('strong', {}, title), el('p', {}, actual),
            el.action({ class: 'secondary', on: { click: () => {
              if (window.BBFeedback) window.BBFeedback.open(projectId, { run_id: data.run_id, task_id: data.task_id, operation_id: s.tool,
                category: 'tool', component_id: 'buildbible_mcp', title, actual });
            } } }, 'Записать в Курилку')));
        }
        if (!(data.signals || []).length && data.coverage !== 'unavailable') parts.push(el('p', { class: 'cx-muted' }, 'Повторных отказов не нашлось.'));
        parts.push(el.action({ class: 'link', on: { click: () => { signalPanel.hidden = true; } } }, 'Свернуть'));
        signalPanel.replaceChildren(...parts);
      } catch (e) {
        if (host.isConnected) signalPanel.replaceChildren(el('p', { class:'cx-warn' }, e.message));
      } finally { signalBusy = false; btn.disabled = false; }
    }

    function paintHead() {
      const facts = [run.agent, run.allow_edits ? 'может менять файлы' : 'только читает и отвечает', window.BBNow.moment(run.started_at),
        run.status === 'running' ? `работает ${fmtTime(since(run.started_at))}` : (run.seconds ? `работал ${fmtTime(run.seconds)}` : null),
        run.resume_of && !(run.handoff && run.handoff.from) ? 'продолжение разговора' : null].filter(Boolean);
      const spent = [run.turns ? `ходов ${run.turns} из ${run.max_turns}` : null, run.cost_usd ? `$${Number(run.cost_usd).toFixed(3)}` : null].filter(Boolean).join(', ');
      const stop = run.status === 'running' ? el('button', { class: 'secondary ag-stop', type: 'button', on: { click: async ev => {
        ev.currentTarget.disabled = true;
        try { await api(`${base(projectId)}/runs/${encodeURIComponent(run.id)}/cancel`, { method: 'POST' }); toast('Агент остановлен.'); reloadAll(); }
        catch (e) { toast(e.message, true); ev.currentTarget.disabled = false; }
      } } }, 'Остановить') : null;
      const unread = run.status !== 'running' ? el('button', { class: 'link ag-unread', type: 'button', on: { click: async ev => {
        const b = ev.currentTarget;
        b.disabled = true;
        try { await markSeen(false); b.textContent = 'Отмечено непрочитанным'; reloadAll(); }
        catch (e) { toast(e.message, true); b.disabled = false; }
      } }, title: 'Разговор снова станет «новым» в списке и в «Ждут меня», пока вы его не откроете' }, 'Отметить непрочитанным') : null;
      head.replaceChildren(...[
        el('div', { class: 'ag-conv-top' }, statusChip(run), el('span', { class: 'ag-kind' }, KIND[run.kind] || run.kind), stop,
          el('span', { class: 'ag-conv-acts' }, unread, quietButton(), run.status !== 'running' && localFeedback() ? el('button', { class:'link', type:'button', disabled:signalBusy, on:{click:ev => showFeedbackSignals(ev.currentTarget)} }, 'Что мешало агенту') : null)),
        el('h3', { class: 'ag-conv-title' }, run.title || KIND[run.kind]),
        el('p', { class: 'ag-conv-facts', title: spent || null }, facts.join(', ')), contextMeter()].filter(Boolean));
      live.replaceChildren(...(run.status === 'running' ? [el('span', { class: 'ag-pulse', 'aria-hidden': 'true' }),
        el('span', {}, run.doing ? `Сейчас: ${run.doing}` : 'Агент думает…')] : []));
      live.hidden = run.status !== 'running';
    }

    function owner() {
      const h = run.handoff || {};
      if (h.is_handoff) {
        return el('div', { class: 'ag-owner' }, el('div', { class: 'ag-owner-who' }, 'Вы попросили'),
          el('div', { class: 'ag-owner-text' }, 'Подвести итог и продолжить работу в новом разговоре.'),
          h.then ? el('div', { class: 'cx-muted' }, `Новому разговору: «${h.then}»`) : null);
      }
      const parts = [el('div', { class: 'ag-owner-who' }, h.from ? 'Новый разговор начат с передачи дел' : 'Вы поручили')];
      if (h.from) parts.push(el('button', { class: 'link', type: 'button', on: { click: () => openRun(h.from) } }, 'Открыть передачу дел'));
      if (run.question) parts.push(el('div', { class: 'cx-muted' }, `Ответ на вопрос агента «${run.question}»`));
      if (run.note) parts.push(el('div', { class: 'ag-owner-text' }, prose(run.note)));
      else parts.push(el('div', { class: 'ag-owner-text' }, run.title || ''));
      return el('div', { class: 'ag-owner' }, ...parts);
    }

    function paintTail(view) {
      tail.replaceChildren();
      if (run.status === 'running') return;
      const h = run.handoff || {};
      const r = ctx.result;
      const text = run.result || (r && r.text) || '';
      if (run.status === 'finished' || (text && text !== run.error)) {
        tail.appendChild(el('section', { class: 'ag-result' + (run.status === 'finished' ? '' : ' is-bad') },
          el('h4', {}, run.status === 'finished' ? 'Итог агента' : 'Последнее, что сказал агент'), text ? prose(text) : el('p', { class: 'cx-muted' }, 'Агент не оставил итога.')));
      }
      const signin = /authenticat|log ?in|unauthori[sz]ed|401/i.test(run.error || '');
      if (run.error) tail.appendChild(el('div', { class: 'cx-item cx-warn', title: signin ? run.error : null }, signin ? 'Работа не началась: программа агента не вошла в учётную запись.' : run.error));
      if (signin) {
        tail.appendChild(el('p', { class: 'cx-muted' }, 'Программа агента, которую BuildBible запускает без окна, не вошла в учётную запись. '
          + 'Её вход — свой, отдельный от настольного приложения: то, что вы вошли там, здесь не действует. '
          + 'Можно войти в неё один раз (BuildBible ключи и пароли не хранит и не вводит), а можно не входить: '
          + 'выберите в поручении «Агент, открытый у меня в окне» — работу возьмёт агент в приложении, где вы уже вошли.'));
      }
      if (run.product_changed && !run.allow_edits) {
        tail.appendChild(el('div', { class: 'cx-item cx-warn' }, 'Файлы проекта изменились во время запуска только для чтения. Проверьте рабочую копию.'));
      }
      if (run.denied) tail.appendChild(el('p', { class: 'cx-muted' }, `Отказано в действиях вне разрешённого: ${run.denied}.`));
      const outs = (view.outcomes || []).filter(o => o.kind !== 'agent_question');
      if (outs.length) {
        tail.appendChild(el('section', { class: 'ag-outs' }, el('h4', {}, 'Что агент записал в BuildBible'),
          el('ul', {}, ...outs.map(o => el('li', {}, el('strong', {}, o.label), o.target ? el('code', {}, o.target) : null,
            el('span', { class: 'cx-muted' }, o.text),
            o.target && go ? el('button', { class: 'link', type: 'button', on: { click: () => go(OUTCOME_TAB(o.target) || (o.kind === 'result' ? 'tasks' : 'overview'), o.kind === 'result' ? { sel: o.target } : {}) } }, 'открыть →') : null)))));
      }
      tail.appendChild(filesSection(projectId, run.id));
      const qs = view.questions || [];
      if (qs.length) {
        tail.appendChild(el('section', { class: 'ag-qs' }, el('h4', {}, 'Вопросы агента к вам'),
          ...qs.map(q => questionBox(projectId, q, reloadAll))));
      }
      if (h.is_handoff && h.next) {
        tail.appendChild(el('section', { class: 'ag-handoff' }, el('h4', {}, 'Работа продолжается в новом разговоре'),
          el('p', {}, 'Он начался с этой передачи дел.'),
          el('div', { class: 'cx-row' }, el('button', { class: 'primary', type: 'button', on: { click: () => openRun(h.next) } }, 'Открыть новый разговор'))));
        return;
      }
      if (h.is_handoff && run.status === 'finished' && !h.error) {
        tail.appendChild(el('p', { class: 'cx-muted' }, 'Начинаю новый разговор с этой передачи дел…'));
        return;
      }
      if (h.error) tail.appendChild(el('div', { class: 'cx-item cx-warn' }, h.error));
      if (h.handed_off) {
        tail.appendChild(el('p', { class: 'cx-muted ag-handed' }, 'Итог этого разговора подводился: ',
          el('button', { class: 'link', type: 'button', on: { click: () => openRun(h.handed_off) } }, 'открыть передачу дел')));
      }
      if (h.suggest && run.context && run.context.percent !== null) {
        tail.appendChild(el('section', { class: 'ag-handoff' }, el('h4', {}, 'Пора подвести итог'),
          el('p', {}, 'Разговор почти заполнен, и дальше агент начнёт упускать его начало. Агент напишет передачу дел, '
            + 'и работа продолжится в новом разговоре, который начнётся с неё.'),
          el('div', { class: 'cx-row' }, handOffButton('primary'),
            el('button', { class: 'link', type: 'button', title: 'Напомнить через сутки', on: { click: ev => putOff(ev.currentTarget, false) } }, 'Позже'),
            el('button', { class: 'link', type: 'button', title: 'Больше не предлагать в этом разговоре', on: { click: ev => putOff(ev.currentTarget, true) } }, 'Не для этого разговора'))));
      }
      // Continue the conversation with more words from the owner.
      const area = el('textarea', { rows: 2, maxlength: '8000', 'aria-label': 'Продолжить разговор',
        placeholder: 'Продолжить: уточнить, попросить ещё, поправить курс…' });
      const edits = editsBox();
      edits.box.checked = !!run.allow_edits;
      const send = el('button', { class: 'secondary', type: 'button', on: { click: async ev => {
        const text = area.value.trim();
        if (!text) { window.BBControls.askFor(area, 'Сначала напишите, что сказать агенту'); return; }
        ev.currentTarget.disabled = true;
        try {
          const next = await api(`${base(projectId)}/runs/${encodeURIComponent(run.id)}/continue`, {
            method: 'POST', body: JSON.stringify({ text, allow_edits: edits.box.checked }) });
          st(projectId).sel = next.id;
          toast('Агент продолжает работу.');
          reloadAll();
        } catch (e) { toast(e.message, true); ev.currentTarget.disabled = false; }
      } } }, 'Продолжить');
      tail.appendChild(el('section', { class: 'ag-more' }, el('h4', {}, 'Продолжить разговор'), area, edits.label,
        el('div', { class: 'cx-row' }, send, h.can ? handOffButton('secondary', () => area.value.trim(), () => edits.box.checked) : null)));
    }

    async function tick(first) {
      if (!host.isConnected && !first) return;
      let view;
      try { view = await api(`${base(projectId)}/runs/${encodeURIComponent(runId)}?after=${next}`); }
      catch (e) { if (first) host.replaceChildren(el('p', { class: 'cx-warn' }, e.message)); return; }
      const was = run && run.status;
      run = view.run;
      if (run.status === 'running') watched = true;
      const h = run.handoff || {};
      // A handoff that ended starts the new conversation a moment later: keep looking, and go there if he watched.
      const chain = h.is_handoff && run.status === 'finished' && !h.next && !h.error;
      if (h.is_handoff && h.next && watched) { watched = false; openRun(h.next); return; }
      if (first) host.replaceChildren(head, signalPanel, el('div', { class: 'ag-stream' }, owner(), feed, live), tail);
      drawSteps(feed, view.steps, ctx);
      next = view.next;
      paintHead();
      if (first || run.status !== 'running') paintTail(view);
      if (view.steps.length && run.status === 'running') live.scrollIntoView({ block: 'nearest' });
      if (run.status === 'running' || chain) timer = setTimeout(() => tick(false), POLL_MS);
      if (run.status !== 'running' && (first || was === 'running')) markSeen(true).then(reloadAll, e => console.warn('Пометка «прочитано» не сохранилась:', e.message));
    }
    tick(true);
    return host;
  }

  // The whole tab: the errands on the left, the opened one beside them. A project without errands shows the form alone.
  function panel({ projectId, go, paintTab }) {
    const root = el('div', { class: 'ag is-first' });
    const lane = el('aside', { class: 'ag-lane', 'aria-label': 'Поручения агентам' });
    // The first reading of a large project takes seconds: the tab says so instead of standing empty.
    const main = el('div', { class: 'ag-main' }, el('p', { class: 'cx-muted', role: 'status' }, 'Читаю поручения агентам…'));
    root.append(lane, main);
    let listTimer = null;

    const newHost = el('div');
    const newWork = el('section', { class: 'ag-new' }, el('h3', {}, 'Дать работу агенту'),
      el('p', {}, 'Напишите своими словами, что нужно. Агент поработает в папке проекта, здесь будет виден каждый его шаг, а в конце он напишет итог. Ему можно ответить и продолжить.'), newHost);
    const openNew = () => assign(newHost, { projectId, kind: 'free', standing: true });

    async function load() {
      clearTimeout(listTimer);
      if (!root.isConnected && root.dataset.ready) return;
      let data;
      try { data = await api(`${base(projectId)}/runs`); }
      catch (e) { root.classList.add('is-first'); main.dataset.run = ''; main.replaceChildren(el('p', { class: 'cx-warn' }, e.message)); return; }
      root.dataset.ready = '1';
      const s = st(projectId);
      s.data = data;
      if (!newHost.firstChild) openNew();
      if (paintTab) paintTab(data);
      const waiting = (data.questions || []).filter(q => q.bucket === 'open');
      // Questions of agents that work in their own windows belong to no run of this list: they get a view of their own.
      const loose = waiting.filter(q => !q.run || !data.runs.some(r => r.id === q.run));
      if (s.sel === QUESTIONS && !waiting.length) s.sel = null;
      // What needs him opens by itself: a question, a working agent, an unread answer. Otherwise the tab is ready for a new errand.
      if (!s.sel) s.sel = loose.length ? QUESTIONS : (data.runs.find(r => r.status === 'running' || r.unread) || { id: NEW }).id;
      root.classList.toggle('is-new', s.sel === NEW);
      root.classList.toggle('is-first', s.sel === NEW && !data.runs.length && !waiting.length);
      const pick = id => { s.sel = id; load(); };
      const dutyBtn = window.BBDuty ? el.action({ class: 'ag-lane-duty' + (s.sel === DUTY ? ' is-current' : ''),
        'data-act': 'duty', title: 'Агент, который просыпается сам: расписание, записки, память, его сообщения',
        on: { click: () => pick(DUTY) } }, el('span', { class: 'ag-lane-duty-dot', 'aria-hidden': 'true' }), 'Дежурный агент',
        el('span', { class: 'ag-lane-duty-about' }, 'Просыпается сам: по расписанию или когда в проекте что-то случилось')) : null;
      if (dutyBtn) window.BBDuty.summary(projectId).then(d => {
        dutyBtn.classList.toggle('is-on', d.enabled && d.on && !d.paused);
        dutyBtn.classList.toggle('is-paused', d.paused);
        const bits = [d.enabled ? (d.paused ? 'Сейчас на паузе' : d.on ? 'Включён' : 'Дежурство выключено вверху окна') : 'В этом проекте не включён'];
        if (d.pending) bits.push(`ждут его внимания: ${d.pending}`);
        if (d.unread) bits.push(`новых сообщений: ${d.unread}`);
        dutyBtn.appendChild(el('span', { class: 'ag-lane-duty-state' }, bits.join(', ')));
      }).catch(() => {});
      lane.replaceChildren(...[
        el.action({ class: s.sel === NEW ? 'primary ag-lane-new is-current' : 'secondary ag-lane-new', on: { click: () => pick(NEW) } }, 'Новое поручение'),
        waiting.length ? el.action({ class: 'ag-lane-signal' + (s.sel === QUESTIONS ? ' is-current' : ''), 'data-act': 'questions',
          title: 'Показать вопросы агентов и ответить', on: { click: () => pick(QUESTIONS) } }, `Агенты ждут вашего ответа: ${waiting.length}`) : null,
        data.runs.length ? el('ol', { class: 'ag-cards' }, ...data.runs.map(r => runCard(r, r.id === s.sel, pick))) : null, dutyBtn].filter(Boolean));
      if (s.sel === NEW) {
        if (main.dataset.run !== NEW) { main.dataset.run = NEW; main.replaceChildren(newWork); }
        main.querySelector(':scope > .ag-lane-duty')?.remove();
        if (root.classList.contains('is-first') && dutyBtn) newWork.after(dutyBtn); // no errands yet, no lane: the duty stands under the form
        if (data.active) listTimer = setTimeout(load, 4000);
        return;
      }
      if (s.sel === DUTY && window.BBDuty) {
        if (main.dataset.run !== DUTY) {
          main.dataset.run = DUTY;
          main.replaceChildren(window.BBDuty.view(projectId).node);
        }
        return;
      }
      if (s.sel === QUESTIONS) {
        const typing = main.dataset.run === QUESTIONS && main.contains(document.activeElement) && document.activeElement.tagName === 'TEXTAREA';
        if (!typing) { // an answer being typed is not redrawn from under the owner's hands
          main.dataset.run = QUESTIONS;
          main.replaceChildren(el('div', { class: 'ag-questions' },
            el('h3', {}, `Агенты спрашивают вас: ${waiting.length}`),
            el('p', { class: 'cx-muted' }, 'Вопросы задают и агенты, которым вы поручили работу здесь, и те, что работают в своих окнах и подключены к BuildBible. Ответ агент увидит при следующем обращении.'),
            ...waiting.map(q => questionBox(projectId, q, load))));
        }
        if (data.active) listTimer = setTimeout(load, 4000);
        return;
      }
      if (main.dataset.run !== s.sel || !main.firstChild) {
        main.dataset.run = s.sel;
        main.replaceChildren(conversationView(projectId, s.sel, go, load));
      }
      if (data.active) listTimer = setTimeout(load, 4000);
    }
    root.reload = () => { main.dataset.run = ''; return load(); };
    load();
    return root;
  }

  window.BBRuns = { prose, foundAgents, assign, assignButton, panel, select: (projectId, runId) => { st(projectId).sel = runId; } };
})();
