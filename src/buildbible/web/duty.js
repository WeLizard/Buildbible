// The agent on duty (docs/plan/ALWAYS_ON.md): the switch in the Studio's header for all projects, and the page
// «Дежурство» of a project inside its «Агенты» tab: settings, the queue, schedules, memory, the agent's messages.
// Owner only (every /api route needs his session). Text only through textContent (el()).
(function () {
  'use strict';

  const POLL_MS = 15000;
  const STATUS = { pending: ['ждёт', 'in_progress'], taken: ['в работе', 'review'], done: ['сделано', 'done'],
    failed: ['не вышло', 'blocked'], dismissed: ['убрано', 'backlog'] };
  const DAYS = [['mon', 'понедельник'], ['tue', 'вторник'], ['wed', 'среда'], ['thu', 'четверг'], ['fri', 'пятница'],
    ['sat', 'суббота'], ['sun', 'воскресенье']];

  const el = globalThis.BBControls.form;

  async function api(path, options = {}) {
    const res = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      const d = body.detail;
      throw new Error(typeof d === 'string' ? d : Array.isArray(d) && d[0] && d[0].msg ? d[0].msg : (res.statusText || 'Ошибка'));
    }
    return body;
  }

  const toast = globalThis.BBControls.toastFor(4000);

  const { plural } = window.BBWords;
  const clock = iso => {
    const d = new Date(iso || '');
    return isNaN(d) ? '' : d.toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  };
  const base = id => `/api/connected/${encodeURIComponent(id)}/duty`;
  const lastTick = {}; // project id -> what «Проверить сейчас» found, shown next to it

  // ---- The header's switch ---------------------------------------------------------------------------
  let sw = null, swTimer = null, swData = null;

  function swTitle(d) {
    const lines = [d.on ? 'Дежурство агентов включено: агенты проектов, где оно настроено, просыпаются сами — по расписанию, '
      + 'своим напоминаниям и вашим запискам.' : 'Дежурство агентов выключено: ни один агент сам не просыпается, '
      + 'расписания и записки ждут. Работающий сейчас агент доработает (остановить — «Остановить всё»).'];
    lines.push(d.on_duty ? `На дежурстве ${d.on_duty} ${plural(d.on_duty, 'проект', 'проекта', 'проектов')}.`
      : 'Ни у одного проекта дежурство пока не настроено: страница проекта → «Агенты» → «Дежурство».');
    if (d.pending) lines.push(`Ждут агента: ${d.pending} ${plural(d.pending, 'событие', 'события', 'событий')}.`);
    if (d.working) lines.push(`Агент работает над ${d.working}.`);
    if (d.paused) lines.push(`На паузе: ${d.paused} — причина в «Ждут меня».`);
    if (d.next) lines.push(`Ближайшее: ${d.next.text} — ${d.next.project}.`);
    lines.push(d.on ? 'Нажмите, чтобы выключить для всех проектов.' : 'Нажмите, чтобы включить.');
    return lines.join('\n');
  }

  function paintSwitch(d) {
    swData = d;
    if (!sw) return;
    sw.setAttribute('aria-pressed', d.on ? 'true' : 'false');
    sw.classList.toggle('is-on', !!d.on);
    sw.classList.toggle('is-idle', !!d.on && !d.on_duty);
    sw.title = swTitle(d);
    const count = d.pending + d.working;
    sw.replaceChildren(el('span', { class: 'dy-sw-dot', 'aria-hidden': 'true' }), el('span', { class: 'dy-sw-label' }, 'Дежурство'),
      el('span', { class: 'dy-sw-state' }, d.on ? 'вкл' : 'выкл'),
      ...(d.on && count ? [el('span', { class: 'dy-sw-n', title: 'ждут агента и в работе' }, String(count))] : []));
  }

  async function refreshSwitch() {
    clearTimeout(swTimer);
    try { paintSwitch(await api('/api/duty')); } catch (e) { if (sw) sw.title = 'Дежурство: ' + e.message; }
    swTimer = setTimeout(refreshSwitch, document.hidden ? POLL_MS * 4 : POLL_MS);
  }

  function mountSwitch() {
    const host = document.getElementById('header-controls');
    if (!host || document.getElementById('btn-duty')) return;
    sw = el('button', { id: 'btn-duty', type: 'button', class: 'secondary dy-sw', 'aria-pressed': 'false' }, 'Дежурство');
    sw.addEventListener('click', async () => {
      const want = !(swData && swData.on);
      sw.disabled = true;
      try {
        paintSwitch(await api('/api/duty', { method: 'PUT', body: JSON.stringify({ on: want }) })); // the lamp says it
        document.dispatchEvent(new CustomEvent('bb:duty-changed'));
      } catch (e) { toast(e.message, true); }
      finally { sw.disabled = false; }
    });
    const snip = document.getElementById('btn-snip');
    if (snip) snip.before(sw); else host.prepend(sw);
    refreshSwitch();
  }

  // ---- The page «Дежурство» of a project ------------------------------------------------------------
  function section(title, ...body) {
    return el('section', { class: 'dy-sec' }, el('h4', {}, title), ...body);
  }

  function chip(status) {
    const [text, cls] = STATUS[status] || [status, 'backlog'];
    return el('span', { class: `task-badge ${cls}` }, text);
  }

  // Who does the work: two equal ways, the owner picks what suits him (nothing is chosen for him).
  const WAYS = {
    window: ['Агент в своём окне',
      'Работает тот агент, с которым вы и так работаете, в своём приложении. Его будит планировщик этого приложения '
      + '(задача по расписанию); проснувшись, он берёт события из BuildBible и сдаёт итог. Ничего, кроме этого '
      + 'приложения, не нужно.'],
    studio: ['Студия запускает программу',
      'Студия сама запускает программу агента без окна, как только есть работа. Нужна программа агента для командной '
      + 'строки, вошедшая в свою учётную запись на этом компьютере: вход в настольном приложении на неё не распространяется.'],
  };

  function runnerNote(r) {
    if (!r) return '';
    if (r.available === false) return 'Программа не найдена на этом компьютере.';
    if (r.signed_out) return 'Прошлый запуск этой программы не вошёл в учётную запись: дежурство встанет на паузу, пока вход не появится.';
    return '';
  }

  function settingsForm(projectId, d, reload) {
    const s = d.settings;
    const enabled = el.check({ checked: s.enabled });
    const runners = d.runners.filter(r => r.id);
    const ready = runners.filter(r => r.available !== false && !r.signed_out);
    const name = 'dy-way-' + projectId;
    const choice = {};
    const ways = el('div', { class: 'dy-ways', role: 'radiogroup', 'aria-label': 'Кто будет работать' },
      ...Object.keys(WAYS).map(k => {
        const radio = el.radio({ name, value: k, checked: s.worker === k });
        choice[k] = radio;
        const fit = k === 'window' ? null : !runners.length ? 'В каталоге нет программ для запуска.'
          : ready.length ? `На этом компьютере найдены: ${ready.map(r => r.title || r.id).join(', ')}. Вошли ли они в учётную запись, покажет первый запуск.` : 'На этом компьютере нет программы для запуска: ни одна не найдена или прошлый запуск не вошёл в учётную запись.';
        return el('label', { class: 'dy-way' }, radio,
          el('span', { class: 'dy-way-body' }, el('strong', {}, WAYS[k][0]), el('span', {}, WAYS[k][1]),
            fit ? el('span', { class: 'dy-way-fit' + (ready.length ? '' : ' is-bad') }, fit) : null));
      }));
    const runner = el('select', {}, el.option({ value: '' }, '— выберите программу —'),
      ...runners.map(r => el.option({ value: r.id, disabled: r.available === false ? true : null },
        (r.title || r.id) + (r.signed_out ? ' — нет входа' : '') + (r.available === false ? ' — не найдена' : ''))));
    runner.value = s.runner || '';
    const note = el('p', { class: 'dy-way-fit is-bad' });
    const paintNote = () => { note.textContent = runnerNote(runners.find(r => r.id === runner.value)); note.hidden = !note.textContent; };
    runner.addEventListener('change', paintNote);
    paintNote();
    const edits = el.check({ checked: s.allow_edits });
    const runsDay = el('input', { type: 'number', min: '1', max: '48', value: String(s.max_runs_per_day), class: 'dy-num' });
    const reportsDay = el('input', { type: 'number', min: '0', max: '20', value: String(s.max_reports_per_day), class: 'dy-num' });
    const studioRows = [el('label', { class: 'dy-row' }, el('span', {}, 'Какую программу запускать'), runner), note,
      el('label', { class: 'dy-row dy-check' }, edits, el('span', {}, 'Можно менять файлы проекта (без коммитов и отправки)')),
      el('label', { class: 'dy-row' }, el('span', {}, 'Запусков в день, не больше'), runsDay)];
    const picked = () => Object.keys(choice).find(k => choice[k].checked) || null;
    const showRows = () => studioRows.forEach(r => { r.hidden = picked() !== 'studio' || (r === note && !note.textContent); });
    const save = el.action({ class: 'primary' }, 'Сохранить');
    // Turned on with no way picked: say so next to the button and keep it from sending (no error after the fact).
    const missing = el('span', { class: 'dy-missing' }, 'Отметьте, кто будет работать');
    const guard = () => {
      const lacking = enabled.checked && !picked();
      missing.hidden = !lacking;
      save.disabled = lacking;
      ways.classList.toggle('is-missing', lacking);
    };
    Object.values(choice).forEach(r => r.addEventListener('change', () => { showRows(); guard(); }));
    enabled.addEventListener('change', guard);
    showRows();
    save.addEventListener('click', async () => {
      save.disabled = true;
      try {
        await api(`${base(projectId)}/settings`, { method: 'PUT', body: JSON.stringify({
          enabled: enabled.checked, worker: picked(), runner: runner.value || null, allow_edits: edits.checked,
          max_runs_per_day: Number(runsDay.value), max_reports_per_day: Number(reportsDay.value) }) });
        reload();
        refreshSwitch();
      } catch (e) { toast(e.message, true); save.disabled = false; }
    });
    guard();
    return section('Настройка',
      s.paused ? el('p', { class: 'cx-warn' }, `Дежурство на паузе: ${s.paused.reason}. Исправьте причину и сохраните — оно продолжится.`) : null,
      swData && !swData.on ? el('p', { class: 'cx-warn' }, 'Дежурство выключено для всех проектов кнопкой «Дежурство» в шапке: пока она выключена, агенты сами не просыпаются.') : null,
      el('label', { class: 'dy-row dy-check' }, enabled, el('span', {}, 'Агент этого проекта просыпается сам')),
      el('p', { class: 'dy-ways-head' }, 'Кто будет работать — как вам удобнее:'), ways, ...studioRows,
      el('label', { class: 'dy-row' }, el('span', {}, 'Сообщений вам в день, не больше'), reportsDay),
      el('p', { class: 'cx-muted' }, 'Жалобы из Курилки сам по расписанию агент пока не разбирает: безопасного запуска для этого ещё нет. Попросить разобрать их можно в обычном поручении.'),
      d.feedback_review?.last ? el('p', { class: 'cx-muted' }, `Последний разбор жалоб (${d.feedback_review.last.day}): ` + ({ empty: 'новых не было', reserved: 'ещё не начат',
        started: 'идёт', review_complete: 'предложения записаны', review_incomplete: 'не закончен', review_cancelled: 'отменён', failed: 'не запустился', expired: 'прервался',
        unavailable: 'жалобы не читаются' }[d.feedback_review.last.status] || 'неизвестно')) : null,
      d.feedback_review?.configured ? el('button',{type:'button',class:'secondary',on:{click:async () => {
        try { await api(`${base(projectId)}/settings`,{method:'PUT',body:JSON.stringify({feedback_review_daily:false})}); reload(); }
        catch(e){toast(e.message,true);}
      }}},'Убрать разбор жалоб из расписания') : null,
      el('div', { class: 'dy-acts' }, save, missing));
  }

  function noteForm(projectId, reload) {
    const text = el('textarea', { rows: '3', maxlength: '8000', placeholder: 'Например: посмотри, почему упала сборка, и скажи, если нужно моё решение' });
    const send = el.action({ class: 'secondary' }, 'Отправить');
    send.addEventListener('click', async () => {
      if (!text.value.trim()) { window.BBControls.askFor(text, 'Сначала напишите записку'); return; }
      send.disabled = true;
      try { await api(`${base(projectId)}/events`, { method: 'POST', body: JSON.stringify({ text: text.value }) }); text.value = ''; reload(); refreshSwitch(); }
      catch (e) { toast(e.message, true); }
      finally { send.disabled = false; }
    });
    return section('Записка агенту', el('p', { class: 'cx-muted' }, 'Агент возьмёт её при следующем пробуждении, вместе со всем, что ждёт.'), text,
      el('div', { class: 'dy-acts' }, send));
  }

  function inboxList(projectId, d, reload) {
    const now = el.action({ class: 'secondary small', title: 'Пройти таймеры и очередь этого проекта сейчас, не дожидаясь' }, 'Проверить сейчас');
    now.addEventListener('click', async () => {
      now.disabled = true;
      try {
        const out = await api(`${base(projectId)}/tick`, { method: 'POST' });
        const why = { off: 'дежурство выключено в шапке', agent_running: 'агент уже работает', daily_limit: 'на сегодня запусков больше нет', taken: 'события уже в работе' }[out.waiting];
        lastTick[projectId] = { text: out.started ? 'агент проснулся' : out.error ? out.error : why ? `ждём: ${why}` : 'нового для агента нет', bad: !!out.error };
        reload();
      } catch (e) { toast(e.message, true); }
      finally { now.disabled = false; }
    });
    const rows = d.inbox.map(e => el('li', { class: 'dy-ev' },
      el('div', { class: 'dy-ev-head' }, chip(e.status), el('span', { class: 'cx-muted' }, `${e.source_text} · ${clock(e.at)}`),
        e.attempts ? el('span', { class: 'cx-muted' }, `попыток: ${e.attempts}`) : null,
        e.status === 'pending' || (e.status === 'failed' && !e.seen) ? el.action({ class: 'secondary small', on: { click: async () => {
          try { await api(`${base(projectId)}/events/${encodeURIComponent(e.id)}`, { method: 'DELETE' }); reload(); refreshSwitch(); }
          catch (err) { toast(err.message, true); }
        } } }, 'Убрать') : null),
      el('div', { class: 'dy-ev-text' }, e.text),
      e.summary ? el('div', { class: 'dy-ev-sum' }, e.summary) : null,
      e.error && e.status !== 'done' ? el('div', { class: 'dy-ev-err' }, e.error) : null));
    const told = lastTick[projectId];
    return section(`Очередь · ждут ${d.pending}`, el('div', { class: 'dy-acts dy-acts-top' }, now,
      told ? el('span', { class: told.bad ? 'dy-way-fit is-bad' : 'cx-muted' }, told.text) : null,
      el('span', { class: 'cx-muted' }, `запусков сегодня: ${d.runs_today} из ${d.settings.max_runs_per_day}`)),
      rows.length ? el('ol', { class: 'dy-list' }, ...rows) : el('p', { class: 'cx-muted' }, 'Пусто: агента пока ничего не будило.'));
  }

  function timerForm(projectId, reload) {
    const text = el('input', { type: 'text', maxlength: '2000', placeholder: 'Что сделать, например: обзор изменений за ночь' });
    const kind = el('select', {}, el.option({ value: 'daily' }, 'каждый день'), el.option({ value: 'weekly' }, 'каждую неделю'),
      el.option({ value: 'every' }, 'каждые N часов'), el.option({ value: 'once' }, 'один раз'));
    const time = el('input', { type: 'time', value: '09:00' });
    const day = el('select', {}, ...DAYS.map(([v, t]) => el.option({ value: v }, t)));
    const hours = el('input', { type: 'number', min: '1', max: '720', value: '3', class: 'dy-num' });
    const when = el('input', { type: 'datetime-local' });
    const show = () => {
      time.hidden = !['daily', 'weekly'].includes(kind.value);
      day.hidden = kind.value !== 'weekly';
      hours.hidden = kind.value !== 'every';
      when.hidden = kind.value !== 'once';
    };
    kind.addEventListener('change', show);
    show();
    const add = el.action({ class: 'secondary' }, 'Добавить');
    add.addEventListener('click', async () => {
      const body = { text: text.value };
      if (kind.value === 'daily') body.repeat = `daily ${time.value}`;
      else if (kind.value === 'weekly') body.repeat = `weekly ${day.value} ${time.value}`;
      else if (kind.value === 'every') body.repeat = `every ${Number(hours.value)}h`;
      else {
        const at = new Date(when.value);
        if (isNaN(at)) { toast('Выберите дату и время', true); return; }
        body.at = at.toISOString();
      }
      add.disabled = true;
      try { await api(`${base(projectId)}/timers`, { method: 'POST', body: JSON.stringify(body) }); text.value = ''; reload(); refreshSwitch(); }
      catch (e) { toast(e.message, true); }
      finally { add.disabled = false; }
    });
    return el('div', { class: 'dy-timer-form' }, text, el('div', { class: 'dy-acts' }, kind, time, day, hours, when, add));
  }

  function timersList(projectId, d, reload) {
    const rows = d.timers.map(t => el('li', { class: 'dy-ev' },
      el('div', { class: 'dy-ev-head' }, el('span', { class: 'task-badge review' }, t.when),
        el('span', { class: 'cx-muted' }, `следующий раз ${t.due_text}` + (t.by === 'owner' ? '' : ` · поставил агент ${t.by.replace('agent:', '')}`)),
        el.action({ class: 'secondary small', on: { click: async () => {
          try { await api(`${base(projectId)}/timers/${encodeURIComponent(t.id)}`, { method: 'DELETE' }); reload(); refreshSwitch(); }
          catch (e) { toast(e.message, true); }
        } } }, 'Отменить')),
      el('div', { class: 'dy-ev-text' }, t.text)));
    return section('Расписание и напоминания',
      el('p', { class: 'cx-muted' }, 'Расписание ставите вы; агент ставит себе только разовые напоминания. Пропущенное, пока Студия была закрыта, срабатывает один раз.'),
      rows.length ? el('ol', { class: 'dy-list' }, ...rows) : null, timerForm(projectId, reload));
  }

  function reportsList(projectId, d, reload) {
    if (!d.reports.length) return section('Сообщения агента', el('p', { class: 'cx-muted' }, 'Агент пока ничего не сообщал. Он пишет только то, что вам нужно знать или решить.'));
    return section('Сообщения агента', el('ol', { class: 'dy-list' }, ...d.reports.map(r => el('li', { class: 'dy-ev' + (r.read ? ' is-read' : '') },
      el('div', { class: 'dy-ev-head' }, el('span', { class: `task-badge ${r.read ? 'backlog' : 'review'}` }, r.read ? 'прочитано' : 'новое'),
        el('span', { class: 'cx-muted' }, `${r.agent} · ${clock(r.at)}`),
        r.read ? null : el.action({ class: 'secondary small', on: { click: async () => {
          try { await api(`${base(projectId)}/reports/${encodeURIComponent(r.id)}/read`, { method: 'POST' }); reload(); }
          catch (e) { toast(e.message, true); }
        } } }, 'Прочитано')),
      el('div', { class: 'dy-ev-text' }, r.text)))));
  }

  function memory(projectId, d, reload) {
    const text = el('textarea', { rows: '4', maxlength: '8000', placeholder: 'Например: отвечай по-русски и коротко; папку art/ не трогай; о сборке сообщай только при падении' });
    text.value = d.instructions || '';
    const save = el.action({ class: 'secondary' }, 'Сохранить указания');
    save.addEventListener('click', async () => {
      save.disabled = true;
      try { await api(`${base(projectId)}/instructions`, { method: 'PUT', body: JSON.stringify({ text: text.value }) }); reload(); }
      catch (e) { toast(e.message, true); }
      finally { save.disabled = false; }
    });
    const notes = d.notes.map(n => {
      const body = el('pre', { class: 'dy-note-text' });
      const box = el('details', { class: 'dy-note' }, el('summary', {}, el('code', {}, n.name), ' ', n.title), body,
        el.action({ class: 'secondary small', on: { click: async () => {
          try { await api(`${base(projectId)}/notes/${encodeURIComponent(n.name)}`, { method: 'DELETE' }); reload(); }
          catch (e) { toast(e.message, true); }
        } } }, 'Удалить заметку'));
      box.addEventListener('toggle', async () => {
        if (!box.open || body.dataset.ready) return;
        try { body.textContent = (await api(`${base(projectId)}/notes/${encodeURIComponent(n.name)}`)).text; body.dataset.ready = '1'; }
        catch (e) { body.textContent = e.message; }
      });
      return box;
    });
    return section('Память',
      el('p', { class: 'cx-muted' }, 'Указания агент читает в начале каждого пробуждения. Заметки пишет он сам: что узнал о проекте и о том, как вы хотите работать.'),
      text, el('div', { class: 'dy-acts' }, save),
      el('h5', {}, `Заметки агента · ${d.notes.length}`),
      notes.length ? el('div', { class: 'dy-notes' }, ...notes) : el('p', { class: 'cx-muted' }, 'Пока нет.'));
  }

  function windowTask(projectId, d, load) {
    if (d.settings.worker !== 'window') return null;
    const pre = el('pre', { class: 'dy-task' }, d.window_task);
    const copy = el.action({ class: 'secondary small' }, 'Скопировать');
    copy.addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(d.window_task); copy.textContent = 'Скопировано ✓'; }
      catch (e) { toast('Не удалось скопировать: выделите текст', true); }
    });
    const w = d.window_wake || {}, binding = w.binding || {};
    const remote = document.documentElement.dataset.publicGateway === 'true';
    const states = { idle: 'не отправлено', pending: 'ждёт приложения', sending: 'отправляется',
      sent: 'беседа создана, итог ждём в очереди', uncertain: 'доставка не подтверждена; повтора не будет',
      complete: 'итог получен', invalid: 'журнал пробуждения повреждён; отправка остановлена', settled: 'события закрыты, проверьте итог', not_needed: 'события изменились, не отправлено' };
    const active = ['pending', 'sending', 'sent', 'uncertain', 'invalid'].includes(w.state);
    const wake = el.action({ class: 'secondary small',
      disabled: remote || !binding.client || !!w.unavailable || !d.settings.enabled || d.settings.paused || d.settings.allow_edits || !d.pending || active }, 'Разбудить агента');
    wake.addEventListener('click', async () => {
      wake.disabled = true;
      try { await api(base(projectId) + '/window-wake', { method: 'POST' }); await load(); }
      catch (e) { toast(e.message, true); wake.disabled = false; }
    });
    return section('Задание для окна агента',
      el('p', { class: 'cx-muted' }, binding.client ? (binding.title + ': ' + (states[w.state] || 'нет сведений'))
        : 'Адаптер не подключён. Можно по-прежнему дать агенту задание вручную.'),
      binding.client ? (remote ? el('p', { class: 'cx-muted' }, 'Разбудить агента можно в локальной Студии.') : el('div', { class: 'dy-acts' }, wake)) : null,
      binding.client && w.unavailable ? el('p', { class: 'cx-muted' }, w.unavailable) : null,
      el('p', { class: 'cx-muted' }, 'Окно агента работает только на чтение. Итог появится в очереди дежурства.'),
      el('p', { class: 'cx-muted' }, 'Для запуска по расписанию скопируйте задание в планировщик обычного окна агента.'),
      pre, el('div', { class: 'dy-acts' }, copy));
  }

  function view(projectId) {
    const root = el('div', { class: 'dy' }, el('p', { class: 'cx-muted' }, 'Читаю дежурство…'));
    async function load() {
      let d;
      try { d = await api(base(projectId)); } catch (e) { root.replaceChildren(el('p', { class: 'cx-warn' }, e.message)); return; }
      const typing = root.contains(document.activeElement) && ['TEXTAREA', 'INPUT', 'SELECT'].includes(document.activeElement.tagName);
      if (typing && root.dataset.ready) return; // what the owner is typing is not redrawn from under his hands
      root.dataset.ready = '1';
      root.replaceChildren(
        el('div', { class: 'dy-head' }, el('h3', {}, 'Дежурство'),
          el('p', { class: 'cx-muted' }, 'Агент не ждёт, пока вы напишете: просыпается по расписанию, своему напоминанию, вашей записке или ответу на свой вопрос; '
            + 'делает работу, записывает, что узнал, сообщает только нужное — и снова спит.')),
        el('div', { class: 'dy-cols' },
          el('div', { class: 'dy-col' }, settingsForm(projectId, d, load), noteForm(projectId, load), windowTask(projectId, d, load), reportsList(projectId, d, load)),
          el('div', { class: 'dy-col' }, inboxList(projectId, d, load), timersList(projectId, d, load), memory(projectId, d, load))));
    }
    load();
    return { node: root, reload: load };
  }

  async function summary(projectId) {
    const d = await api(base(projectId));
    return { enabled: d.settings.enabled, paused: !!d.settings.paused, pending: d.pending, unread: d.reports.filter(r => !r.read).length,
      on: swData ? swData.on : true };
  }

  window.BBDuty = { view, summary, refreshSwitch };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mountSwitch); else mountSwitch();
})();
