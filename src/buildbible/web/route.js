// C.4: the project's path through its stages, on the project page.
// Data only from GET /api/connected/{id}/route. Text only through text nodes (CSP).
// The stage actions are the task actions: the same journal, the same owner decisions.
(function () {
  'use strict';

  const STATUS = {
    cancelled: 'отменено', blocked: 'конфликт исполнителей', waiting: 'ждёт предыдущих', open: 'открыт', in_work: 'в работе',
    submitted: 'сдан, ждёт вас', accepted: 'принят',
  };
  const SAID = 'пройден со слов владельца';
  // On what "passed before BuildBible" rests: the stage's own files, the owner's word, or only a later stage's files.
  const SAID_BY = { files: 'пройден по файлам', owner_word: SAID, inferred: 'отмечен по файлам' };
  const basisOf = stage => stage.said_basis || 'owner_word';
  const selected = {}; // project id -> open stage, kept across reloads after an action; the current one until then
  const laying = {}; // project id -> tasks are being laid out by stages (stage-work.js)
  const shown = {}; // project id -> last route view
  const live = {}; // project id -> the block on the page
  const reading = {}; // project id -> the route being read

  const el = globalThis.BBControls.shell;

  async function api(path, options = {}) {
    const res = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : (res.statusText || 'Ошибка'));
    return body;
  }

  const toast = globalThis.BBControls.toastFor(3500);

  const fmtAt = window.BBWords.when;
  const safeLink = url => /^https?:\/\//i.test(url || '');

  // One editor for every written step: what was done, an optional link, send.
  // Names come from the route plan (direction data); an ID without a label is shown as it is.
  const evName = (stage, id) => (stage.evidence_labels || {})[id] || id;
  const outName = (stage, id) => (stage.output_labels || {})[id] || id;

  // ``fallback``: the text is optional, and an empty one is sent as this (the journal needs a text).
  function composer(host, { hint, placeholder, button, withLink, kinds, stage, onSend, fallback }) {
    host.querySelectorAll(':scope > .cx-composer').forEach(c => c.remove());
    const area = el('textarea', { rows: 3, maxlength: '20000', placeholder, 'aria-label': placeholder });
    const link = withLink ? el('input', { type: 'url', maxlength: '2048', placeholder: 'HTTP(S)-ссылка, необязательно',
      'aria-label': 'Ссылка на результат или доказательство' }) : null;
    const pick = kinds && kinds.length ? el('select', { 'aria-label': 'Вид доказательства' },
      el.option({ value: '' }, 'Вид доказательства: не указан'),
      ...kinds.map(k => el.option({ value: k, title: k }, evName(stage, k)))) : null;
    const send = el('button', { class: 'primary', type: 'button' }, button);
    const box = el('div', { class: 'cx-composer' }, hint ? el('p', { class: 'cx-muted' }, hint) : null, area, link, pick,
      el('div', { class: 'cx-row' }, send, el('button', { class: 'secondary', type: 'button', on: { click: () => box.remove() } }, 'Отмена')));
    send.addEventListener('click', async () => {
      const text = area.value.trim() || fallback || '';
      if (!text) { window.BBControls.askFor(area); return; }
      if (link && link.value && !link.checkValidity()) { link.reportValidity(); return; }
      send.disabled = true;
      try { await onSend(text, link && link.value.trim() ? link.value.trim() : null, pick && pick.value ? pick.value : null); box.remove(); }
      catch (e) { toast(e.message, true); send.disabled = false; }
    });
    host.appendChild(box);
    area.focus();
  }

  // A stage's state as the owner reads it. Work in the journal wins over the owner's word.
  function isSaid(stage, view) {
    const before = ((view.position || {}).before) || [];
    const word = typeof stage.said === 'boolean' ? stage.said : before.includes(stage.id);
    return word && (stage.status === 'open' || stage.status === 'waiting');
  }
  function saidStages(view) { return view.stages.filter(s => isSaid(s, view)); }
  // Waits only for stages passed by the owner's word: not broken, one decision away.
  function waitsForSaid(stage, view) {
    const said = new Set(saidStages(view).map(s => s.id));
    return stage.status === 'waiting' && !said.has(stage.id) && (stage.blocked_by || []).length > 0
      && stage.blocked_by.every(id => said.has(id));
  }

  // An agent checks a stage passed by the owner's word against the project's files. The agent never
  // accepts: "confirmed" means it handed the stage in with evidence, and the owner decides as usual.
  // Older servers send no `verify`: then the route looks as before and only the owner's word is offered.
  const VERIFY = {
    said: SAID, requested: 'агент сверяет…', confirmed: 'агент подтвердил — примите',
    missing: 'агент: не хватает', contradicts: 'агент: противоречит',
  };
  const verifies = view => Array.isArray(view.agents)
    || view.stages.some(s => s && Object.prototype.hasOwnProperty.call(s, 'verify'));
  const agentsOf = view => (Array.isArray(view.agents) ? view.agents : null); // null: the server does not say
  function check(stage, view) {
    const v = (stage.verify && stage.verify.state) || null;
    if (v === 'confirmed' && stage.status === 'submitted') return 'confirmed';
    if (!isSaid(stage, view)) return null;
    return v === 'requested' || v === 'missing' || v === 'contradicts' ? v : 'said';
  }
  function look(stage, view) {
    const said = isSaid(stage, view);
    const state = check(stage, view);
    const text = state === 'said' ? SAID_BY[basisOf(stage)] || SAID : state ? VERIFY[state]
      : (waitsForSaid(stage, view) ? 'ждёт приёмки пройденных' : (STATUS[stage.status] || stage.status));
    return { said, text, state };
  }

  const { plural } = window.BBWords;

  const stagesWord = n => `${n} ${plural(n, 'этап', 'этапа', 'этапов')}`;

  // One confirmation for every owner decision on the owner's word: what happens, to which stages, yes or no.
  // An optional comment goes into the journal with the decision.
  function confirmBox(host, { label, head, items, notes, yes, comment, onYes }) {
    host.querySelectorAll(':scope > .rt-confirm').forEach(c => c.remove());
    const go = el('button', { class: 'primary', type: 'button' }, yes);
    const area = comment ? el('textarea', { rows: 2, maxlength: '20000', placeholder: comment, 'aria-label': comment }) : null;
    const box = el('div', { class: 'rt-confirm', role: 'group', 'aria-label': label },
      el('p', { class: 'rt-confirm-head' }, head),
      items && items.length ? el('ol', { class: 'rt-list' }, ...items) : null,
      ...(notes || []).filter(Boolean).map(n => el('p', { class: 'cx-muted' }, n)),
      area,
      el('div', { class: 'cx-row' }, go,
        el('button', { class: 'secondary', type: 'button', on: { click: () => box.remove() } }, 'Отмена')));
    go.addEventListener('click', async () => {
      go.disabled = true;
      try { await onYes(area && area.value.trim() ? area.value.trim() : null); }
      catch (e) { toast(e.message, true); go.disabled = false; }
    });
    host.appendChild(box);
    go.focus();
  }

  // The owner accepts at once the stages they said were passed. The list they see is the list sent:
  // the server accepts exactly these, each with its own result and acceptance in the journal.
  function confirmSaid(host, view, ctx) {
    const said = saidStages(view);
    if (!said.length) return;
    const count = stagesWord(said.length);
    const flagged = said.filter(s => ['missing', 'contradicts'].includes(check(s, view))).length;
    confirmBox(host, {
      label: 'Принять пройденные этапы', head: `Принять со своих слов ${count}:`, yes: `Принять ${count}`,
      items: said.map(s => {
        const state = check(s, view);
        return el('li', {}, s.title, state !== 'said' ? el('span', { class: `rt-li-state is-v-${state}` }, ` — ${VERIFY[state]}`)
          : el('span', { class: 'rt-li-state' }, ` — ${SAID_BY[basisOf(s)] || SAID}`));
      }),
      notes: ['Каждый этап получит в журнале свою запись о приёмке — по файлам или с ваших слов, как он был отмечен. '
        + 'Это ваше решение, не проверка и не тест: доказательства можно приложить к этапу позже.',
      flagged ? 'Отчёты агента по отмеченным этапам останутся в журнале рядом с вашим решением.' : null,
      view.stages.some(s => check(s, view) === 'confirmed')
        ? 'Этапы, которые агент подтвердил и сдал, принимаются отдельно — на самом этапе, по его доказательствам.' : null],
      onYes: async () => {
        const done = await api(`/api/connected/${encodeURIComponent(ctx.projectId)}/route/accept-said`, {
          method: 'POST', body: JSON.stringify({ stages: said.map(s => s.id) }) });
        toast(`Приняты без проверки: ${done.accepted.length}. Текущий этап открыт для работы.`);
        await ctx.reload();
      } });
  }

  function saidAction(host, view, ctx) {
    return el('button', { class: 'secondary', type: 'button', title: 'Принять пройденные этапы со своих слов, без проверки',
      on: { click: () => confirmSaid(host, view, ctx) } }, 'Принять со своих слов');
  }

  // The owner asks the agent; the request is a journal record the agent reads when it connects.
  async function askAgent(ids, ctx, again) {
    await api(`/api/connected/${encodeURIComponent(ctx.projectId)}/route/verify-said`, {
      method: 'POST', body: JSON.stringify({ stages: ids }) });
    toast(again ? 'Попросили агента сверить этап ещё раз.'
      : `Попросили агента сверить: ${stagesWord(ids.length)}. Его ответ появится на этапах.`);
    await ctx.reload();
  }

  function askButton(ids, ctx, { primary, label, again }) {
    const button = el('button', { class: primary ? 'primary' : 'secondary', type: 'button', on: { click: async () => {
      button.disabled = true;
      try { await askAgent(ids, ctx, again); } catch (e) { toast(e.message, true); button.disabled = false; }
    } } }, label);
    return button;
  }

  // Later stages that wait for this one, directly or through others.
  function dependents(stage, view) {
    const out = [];
    const seen = new Set([stage.id]);
    let grew = true;
    while (grew) {
      grew = false;
      for (const s of view.stages) {
        if (!seen.has(s.id) && (s.requires || []).some(r => seen.has(r))) { seen.add(s.id); out.push(s); grew = true; }
      }
    }
    return view.stages.filter(s => out.includes(s));
  }

  function sayStage(stage, ctx, body) {
    return api(`/api/connected/${encodeURIComponent(ctx.projectId)}/route/stages/${encodeURIComponent(stage.id)}/said`, {
      method: 'POST', body: JSON.stringify(body) });
  }

  function acceptWordButton(stage, view, host, ctx, label) {
    const state = check(stage, view);
    return el('button', { class: 'secondary', type: 'button', on: { click: () => confirmBox(host, {
      label: 'Принять этап со своих слов', head: `Принять «${stage.title}» со своих слов?`, yes: 'Принять со слов',
      comment: 'Почему принимаете (необязательно)',
      notes: ['В журнале будет запись «принят со слов владельца». Это ваше решение, не проверка и не тест.',
        state === 'missing' || state === 'contradicts' ? `Отчёт агента («${VERIFY[state]}») останется в журнале рядом с вашим решением.` : null],
      onYes: async text => {
        await sayStage(stage, ctx, text ? { action: 'accept', text } : { action: 'accept' });
        toast(`«${stage.title}» принят со слов владельца.`);
        await ctx.reload();
      } }) } }, label);
  }

  function withdrawButton(stage, view, host, ctx) {
    return el('button', { class: 'secondary', type: 'button', on: { click: () => {
      const later = dependents(stage, view);
      const names = later.slice(0, 4).map(s => `«${s.title}»`).join(', ') + (later.length > 4 ? ` и ещё ${later.length - 4}` : '');
      confirmBox(host, {
        label: 'Вернуть этап в работу', head: `Вернуть «${stage.title}» в работу?`, yes: 'Вернуть в работу',
        comment: 'Что осталось сделать (необязательно)',
        notes: ['Отметка «пройден с ваших слов» снимается: этап станет открытой работой — его нужно будет сделать, сдать и принять.',
          later.length ? `Пока он не принят, будут ждать: ${names}.` : null],
        onYes: async text => {
          await sayStage(stage, ctx, text ? { action: 'withdraw', text } : { action: 'withdraw' });
          toast(`«${stage.title}» возвращён в работу.`);
          await ctx.reload();
        } });
    } } }, 'Вернуть этап в работу');
  }

  // A file path in one line: the folder part gives way first, the file name stays readable.
  function pathLine(path) {
    const cut = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'));
    const dir = cut > 0 && cut < path.length - 1 ? path.slice(0, cut + 1) : '';
    return el('span', { class: 'rt-path', title: path },
      dir ? el('span', { class: 'rt-path-dir' }, dir) : null, el('span', { class: 'rt-path-file' }, dir ? path.slice(cut + 1) : path));
  }

  const REPORT = {
    requested: 'Агент сверяет этап с файлами проекта', confirmed: 'Агент подтверждает: этап пройден',
    missing: 'Агент: не хватает', contradicts: 'Агент: противоречит',
  };

  // What the agent found: its words and the files it points to.
  function agentReport(stage, state) {
    const v = stage.verify;
    if (!v || !REPORT[state]) return null;
    const who = v.by && v.by !== 'owner' ? `агент ${String(v.by).replace(/^agent:/, '')}` : (state === 'requested' ? 'вы попросили' : null);
    const evidence = Array.isArray(v.evidence) ? v.evidence.filter(e => e && (e.path || e.note)) : [];
    return el('div', { class: `rt-agent is-v-${state}`, role: 'group', 'aria-label': 'Отчёт агента' },
      el('div', { class: 'rt-agent-head' }, el('strong', {}, REPORT[state]),
        who || v.at ? el('span', { class: 'cx-muted' }, [who, fmtAt(v.at)].filter(Boolean).join(' · ')) : null),
      v.text ? el('p', { class: 'rt-agent-text' }, v.text) : null,
      evidence.length ? el('ul', { class: 'rt-ev', 'aria-label': 'Файлы, на которые указал агент' },
        ...evidence.map(e => el('li', {}, e.path ? pathLine(String(e.path)) : el('span', { class: 'rt-path' }, '—'),
          el('span', { class: 'rt-ev-note' }, e.note || '')))) : null);
  }

  const SAID_LEAD = {
    owner_word: 'Со слов владельца этап пройден.', files: 'По файлам проекта этап пройден.',
    inferred: 'Своих следов этапа в файлах нет; он отмечен пройденным, потому что дальше по маршруту нашлась работа.',
  };
  const SAID_NOTE = {
    said: ' Это не приёмка. Агент может сверить его с файлами проекта и требованиями этапа — или примите его со своих слов.',
    requested: 'Агент получит просьбу при следующем подключении и ответит здесь: подтверждает, чего не хватает или что противоречит. '
      + 'Ждать его не обязательно — решаете вы.',
    missing: 'Агент не нашёл в файлах части того, что нужно этапу. Решаете вы: принять со своих слов, вернуть этап в работу '
      + 'или попросить сверить ещё раз.',
    contradicts: 'Агент нашёл в файлах то, что расходится с отметкой «пройден». Решаете вы: принять со своих слов, вернуть этап '
      + 'в работу или попросить сверить ещё раз.',
  };

  // A stage passed by the owner's word, when the server knows about the agent's check.
  function saidPart(stage, view, state, ctx) {
    const agents = agentsOf(view);
    const part = el('div', { class: 'rt-note-plain rt-said-stage' });
    const row = el('div', { class: 'cx-row' });
    let note = state === 'said' ? SAID_LEAD[basisOf(stage)] + SAID_NOTE.said : SAID_NOTE[state];
    // One stage is accepted on the word only after the stages it needs; until then the owner's word
    // goes for all passed stages at once (when that is possible), and the panel says so instead of failing.
    const unmet = (stage.requires || []).filter(r => !(view.effective_accepted || view.accepted || []).includes(r));
    const batchable = !batchBlockers(view).length;
    const titles = Object.fromEntries(view.stages.map(s => [s.id, s.title]));
    const accept = label => (!unmet.length ? acceptWordButton(stage, view, part, ctx, label)
      : (batchable ? saidAction(part, view, ctx) : null));
    const order = unmet.length ? el('p', { class: 'cx-muted' }, `Отдельно этот этап можно принять со своих слов после приёмки: ${
      unmet.map(r => `«${titles[r] || r}»`).join(', ')}.${batchable ? ' Или примите все пройденные этапы разом.' : ''}`) : null;
    if (state === 'said') {
      if (agents === null || agents.length) row.append(askButton([stage.id], ctx, { primary: !!agents, label: 'Попросить агента сверить' }));
      else note = SAID_LEAD[basisOf(stage)] + ' Это не приёмка: примите его со своих слов. Подключённый агент мог бы сверить его по файлам.';
      row.append(...[accept('Принять со слов')].filter(Boolean));
    } else if (state === 'requested') {
      row.append(...[accept('Принять со слов'),
        el('button', { class: 'link', type: 'button', on: { click: () => ctx.reload() } }, 'Обновить')].filter(Boolean));
    } else {
      row.append(...[accept('Принять со слов всё равно'), withdrawButton(stage, view, part, ctx)].filter(Boolean));
      if (agents === null || agents.length) row.append(askButton([stage.id], ctx, { label: 'Попросить сверить ещё раз', again: true }));
    }
    part.append(...[agentReport(stage, state), el('p', { class: 'cx-muted' }, note), order,
      state === 'requested' && agents && !agents.length
        ? el('p', { class: 'cx-muted' }, 'Сейчас агентов нет: просьба подождёт, пока агент подключится.') : null,
      row].filter(Boolean));
    return part;
  }

  function mark(stage, said, state) {
    const v = state && state !== 'said' ? ` is-v-${state}` : '';
    return el('span', { class: `rt-mark is-${stage.status}${said ? ' is-said' : ''}${v}${stage.terminal ? ' is-final' : ''}`,
      'aria-hidden': 'true' });
  }

  function stop(stage, view, here, ctx) {
    const { said, text, state } = look(stage, view);
    const isHere = here.get(stage.id);
    const open = selected[ctx.projectId] === stage.id;
    const work = window.BBStageWork ? window.BBStageWork.count(view.work, stage.id) : null;
    const label = `${stage.title}: ${text}${stage.terminal ? ', конечный этап' : ''}`
      + (isHere ? (isHere === 'owner_word' ? ', мы здесь (со слов владельца)'
        : isHere === 'files' ? ', мы здесь (по файлам, не подтверждено владельцем)' : ', мы здесь') : '')
      + (work ? `, ${work}` : '');
    // "Waits for earlier stages" is the dashed ring itself; under the name the words would only repeat it.
    // The current stage waiting for stages passed by the owner's word says so: it is not broken.
    const quiet = stage.status === 'waiting' && !said && !(isHere && waitsForSaid(stage, view));
    const words = stage.terminal ? (quiet ? 'конечный' : `${text} · конечный`) : (quiet ? null : text);
    const button = el('button', { class: 'rt-btn', type: 'button', 'aria-pressed': open ? 'true' : 'false',
      'aria-label': label, title: label, 'data-stage': stage.id,
      on: { click: () => ctx.select(stage.id) } },
    isHere ? el('span', { class: 'rt-here' + (isHere === 'owner_word' || isHere === 'files' ? ' is-said' : '') },
      isHere === 'files' ? 'мы здесь?' : 'мы здесь') : null,
    mark(stage, said, state),
    el('span', { class: 'rt-name' }, stage.title),
    words ? el('span', { class: 'rt-state' }, words) : null,
    work ? el('span', { class: 'rt-work' }, work) : null);
    return el('li', { class: ['rt-stop', `is-${stage.status}`, said ? 'is-said' : '', state && state !== 'said' ? `is-v-${state}` : '',
      stage.terminal ? 'is-final' : '', isHere ? 'is-here' : '', open ? 'is-picked' : ''].filter(Boolean).join(' ') }, button);
  }

  function cell(title, ...content) {
    return el('div', { class: 'rt-cell' }, el('span', { class: 'rt-cell-label' }, title), ...content);
  }

  function chips(items, cls) {
    return el('ul', { class: 'rt-chips' }, ...items.map(x => el('li', { class: cls || '' }, x)));
  }

  function evidenceCell(stage) {
    const w = stage.work || { evidence: [] };
    const manual = w.evidence.filter(e => e.evidence_kind === 'manual').length;
    const automatic = w.evidence.length - manual;
    const passed = w.evidence.filter(e => e.evidence_kind !== 'manual' && e.passed).length;
    const missing = new Set(stage.missing_evidence_types || []);
    return cell('Доказательства',
      stage.evidence_types.length
        ? el('ul', { class: 'rt-chips' }, ...stage.evidence_types.map(kind =>
          el('li', { class: missing.has(kind) ? 'is-missing' : 'is-present',
            title: `${kind}: ${missing.has(kind) ? 'ещё нет' : 'есть'}` }, evName(stage, kind))))
        : el('p', { class: 'cx-muted' }, 'Вид не указан'),
      el('p', { class: 'cx-muted rt-have' }, w.evidence.length
        ? `Есть: ручных проверок ${manual}, автотестов ${automatic}${automatic ? ` (пройдено ${passed})` : ''}. Вид указывается при сохранении проверки и при сдаче этапа.`
        : 'Пока ничего не приложено'),
      missing.size ? el('p', { class: 'cx-muted' }, `Не хватает: ${[...missing].map(k => evName(stage, k)).join(', ')}. Приёмку это не запрещает — решаете вы.`) : null);
  }

  function workBox(stage) {
    const w = stage.work;
    if (!w || (!w.result && !w.evidence.length && !w.agent)) return null;
    return el('div', { class: 'cx-work' },
      el('div', { class: 'cx-item-main' },
        w.verdict_text ? el('span', { class: 'cx-muted' }, w.verdict_text) : null,
        w.agent ? el('span', { class: 'cx-muted' }, w.agent === 'owner' ? 'исполнитель: вы' : `агент: ${w.agent}`) : null,
        w.result && safeLink(w.result.link) ? el('a', { href: w.result.link, target: '_blank', rel: 'noopener noreferrer' }, 'результат ↗') : null),
      w.result ? el('div', { class: 'cx-text' }, w.result.summary) : null,
      w.evidence.length ? el('details', {}, el('summary', { class: 'cx-muted' }, `Доказательства (${w.evidence.length})`),
        ...w.evidence.slice().reverse().map(e => el('div', { class: 'cx-muted cx-evidence' },
          `${fmtAt(e.at)} ${e.evidence_kind === 'manual' ? 'Ручная проверка (заявление владельца): ' : ''}${e.evidence_type ? `[${e.evidence_type.split(',').map(k => evName(stage, k)).join(', ')}] ` : ''}${e.text}`,
          safeLink(e.link) ? el('a', { href: e.link, target: '_blank', rel: 'noopener noreferrer' }, ' источник ↗') : null))) : null,
      w.decision ? el('div', { class: 'cx-muted' }, `${w.decision.kind === 'accept' ? 'Вы приняли' : 'Вы вернули'}: ${w.decision.text}`) : null);
  }

  function actions(stage, panel, ctx) {
    const w = stage.work || {};
    const base = `/api/connected/${encodeURIComponent(ctx.projectId)}`;
    const accepted = stage.status === 'accepted';
    const pending = !!(w.result && !w.decision && !['cancelled', 'conflict'].includes(w.claim?.status));
    const claim = w.claim;
    const mine = w.agent === 'owner' && !accepted && !pending && (!claim || window.BBClaims?.active(claim));
    const blocked = (stage.blocked_by || []).length > 0;
    const done = async (message) => { toast(message); await ctx.reload(); };
    const manual = (action, text, link, evidence_type) => api(`${base}/manual-work`, {
      method: 'POST', body: JSON.stringify({ action, task: stage.target, text, link, evidence_type: evidence_type || null, claim_id: claim?.claim_id || null }) });
    const decide = (kind, text) => api(`${base}/events`, {
      method: 'POST', body: JSON.stringify({ kind, target: stage.target, text, ref: w.result.id }) });
    const row = el('div', { class: 'cx-actions' });
    if (!accepted && !blocked && !pending && !mine && (!claim || window.BBClaims?.canTake(claim))) {
      const take = el('button', { class: 'secondary', type: 'button', on: { click: async () => {
        take.disabled = true;
        try { await manual('take', 'Взял этап для самостоятельной работы'); await ctx.reload(); }
        catch (e) { toast(e.message, true); take.disabled = false; }
      } } }, 'Делаю сам');
      row.appendChild(take);
    }
    if (mine) {
      row.append(
        el('button', { class: 'secondary', type: 'button', on: { click: () => composer(panel, {
          hint: 'Это ваше свидетельство, не автоматический тест. Ссылка сохраняется без загрузки её содержимого.',
          placeholder: 'Что проверили лично, каким способом и что увидели?', button: 'Сохранить ручную проверку', withLink: true,
          kinds: stage.evidence_types, stage,
          onSend: async (text, link, kind) => { await manual('evidence', text, link, kind); await done('Ручное свидетельство сохранено, без отметки о пройденном тесте.'); } }) } },
        'Ручная проверка'),
        el('button', { class: 'secondary', type: 'button', on: { click: () => composer(panel, {
          hint: 'Сдать этап и принять его — разные действия. Автоматические проверки не будут придуманы.',
          placeholder: 'Что сделано на этапе, где результат, что ещё не проверено?', button: 'Сдать этап', withLink: true,
          kinds: stage.evidence_types, stage,
          onSend: async (text, link, kind) => {
            await api(`${base}/route/stages/${encodeURIComponent(stage.id)}/submit`, { method: 'POST', body: JSON.stringify({ text, link, evidence_type: kind, claim_id: claim?.claim_id || null }) });
            await done('Этап сдан. Приёмка — отдельным решением.');
          } }) } }, 'Сдать этап'));
    }
    if (!accepted && !pending && !mine && !["cancelled", "conflict"].includes(claim?.status) && window.BBRuns) {  // A.2: the agent does the stage itself and shows how
      row.appendChild(window.BBRuns.assignButton({ projectId: ctx.projectId, kind: 'stage', item: stage.id, title: stage.title },
        { host: panel }));
    }
    if (pending) {
      row.append(
        el('button', { class: 'primary', type: 'button', on: { click: () => composer(panel, {
          placeholder: 'Что проверили сами (необязательно: без текста запишется «Принято владельцем»)', button: 'Принять этап',
          fallback: 'Принято владельцем',
          onSend: async text => { await decide('accept', text); await done('Этап принят.'); } }) } }, 'Принять'),
        el('button', { class: 'secondary', type: 'button', on: { click: () => composer(panel, {
          placeholder: 'Что не так и что доделать', button: 'Вернуть на доработку',
          onSend: async text => { await decide('return', text); await done('Этап возвращён в работу.'); } }) } }, 'Вернуть'));
    }
    if (accepted && w.result && w.decision?.kind === 'accept' && claim?.status === 'accepted') {
      row.appendChild(el('button', { class: 'secondary', type: 'button', on: { click: () => composer(panel, {
        hint: 'Зависимые этапы будут ждать повторной приёмки этого этапа. Их прежние решения сохранятся.',
        placeholder: 'Почему принятый этап нужно снова доработать', button: 'Подтвердить возврат этапа',
        onSend: async text => { await decide('return', text); await done('Принятый этап возвращён в работу.'); } }) } }, 'Вернуть принятый этап'));
    }
    const ownership = window.BBClaims?.render({el, api, toast, projectId: ctx.projectId,
      task: stage.target, claim, reload: ctx.reload});
    return ownership ? el("div", {}, ownership, row) : (row.childNodes.length ? row : null);
  }

  function hereOf(view) { return new Map((view.here || []).filter(h => h.stage).map(h => [h.stage, h.basis])); }

  // Why the stage is marked passed before BuildBible, or why "we are here": what the files showed when the
  // route was agreed (kept in the journal), the owner's word, or a later stage's work.
  function whyMarked(stage, view) {
    const position = view.position || {};
    const here = (view.here || []).find(h => h.stage === stage.id);
    const rows = ((position.evidence || {})[stage.id] || []).filter(r => r && r.label);
    const said = isSaid(stage, view);
    const guessed = !said && here && here.basis === 'files';
    // A stage passed before BuildBible says on what it rests in its own note; here only the files are added.
    if (!guessed && !(said && rows.length)) return null;
    const head = guessed
      ? 'Мы здесь — по файлам проекта: этап определён по ним, вы его не подтверждали. Поправить можно в мастере: «Пересобрать маршрут».'
      : 'Что нашлось в файлах проекта, когда маршрут согласовали:';
    return el('div', { class: 'rt-why', role: 'group', 'aria-label': 'Почему этап так отмечен' },
      el('span', { class: 'rt-cell-label' }, 'Почему так отмечен'),
      el('p', {}, head),
      rows.length ? el('ul', { class: 'rt-why-list', 'aria-label': 'Что нашлось в файлах' },
        ...rows.map(r => el('li', {}, el('span', { class: 'rt-why-label' }, `нашли: ${r.label}`),
          ...(r.files || []).map(f => pathLine(String(f)))))) : null);
  }

  function panelFor(stage, view, ctx) {
    const titles = Object.fromEntries(view.stages.map(s => [s.id, s.title]));
    const tracks = Object.fromEntries(view.tracks.map(t => [t.id, t.title]));
    const { said, text, state } = look(stage, view);
    const v = state && state !== 'said' ? ` is-v-${state}` : '';
    const own = stage.track_id;
    const trackOf = Object.fromEntries(view.stages.map(s => [s.id, s.track_id])); // an added stage lives in the first direction
    const across = (stage.requires || []).filter(r => trackOf[r] && trackOf[r] !== own);
    const panel = el('div', { class: `rt-panel is-${stage.status}${v}`, role: 'region', 'aria-label': `Этап «${stage.title}»` });
    panel.append(
      el('div', { class: 'rt-panel-head' },
        mark(stage, said, state),
        el('div', { class: 'rt-panel-title' },
          el('span', { class: 'rt-panel-dir' }, `${tracks[own] || own} · этап ${view.stages.filter(s => s.track_id === own).findIndex(s => s.id === stage.id) + 1}`
            + ` из ${view.stages.filter(s => s.track_id === own).length}`),
          el('h4', {}, stage.title)),
        el('span', { class: `rt-chip is-${stage.status}${said ? ' is-said' : ''}${v}` }, text),
        stage.terminal ? el('span', { class: 'rt-chip is-final' }, 'конечный этап') : null));
    // What is being done comes first; what the stage asks for is one click away and open when nothing is done yet.
    const work = window.BBStageWork ? window.BBStageWork.panel(stage, view, ctx) : null;
    const needs = el('details', { class: 'rt-needs' }, el('summary', {}, 'Что нужно, что получится и чем подтвердить'),
      el('div', { class: 'rt-cells' },
        cell('Что нужно', stage.needs.length ? el('ul', { class: 'rt-list' }, ...stage.needs.map(n => el('li', {}, n)))
          : el('p', { class: 'cx-muted' }, 'Особых условий нет')),
        cell('Что получается', stage.outputs.length ? el('ul', { class: 'rt-chips' }, ...stage.outputs.map(o => el('li', { title: o }, outName(stage, o)))) : el('p', { class: 'cx-muted' }, 'Не указано')),
        evidenceCell(stage)));
    needs.open = !work;
    panel.append(...[work,
      (stage.todo || []).length ? el('div', { class: 'rt-todo' }, el('span', { class: 'rt-cell-label' }, 'Что сделать'),
        el('ul', { class: 'rt-list' }, ...stage.todo.map(item => el('li', {}, item.text,
          item.from ? el('span', { class: 'rt-todo-from' }, ` — ${item.from}`) : null)))) : null,
      needs].filter(Boolean));
    const why = whyMarked(stage, view);
    if (why) panel.appendChild(why);
    if (said && verifies(view)) {
      // The owner's word and the agent's check below say what to do; "accept the earlier first" would only repeat it.
    } else if (stage.blocked_by.length) {
      panel.appendChild(el('p', { class: 'rt-note' }, 'Сдать этап можно после приёмки: ',
        stage.blocked_by.map(id => `«${titles[id] || id}»`).join(', ') + '.'));
    } else if (across.length) {
      panel.appendChild(el('p', { class: 'cx-muted rt-note-plain' }, 'Связан с другим направлением: идёт после ',
        across.map(id => `«${titles[id] || id}» (${tracks[trackOf[id]] || trackOf[id]})`).join(', ') + '.'));
    }
    let part = null;
    if (said && verifies(view)) {
      part = panel.appendChild(saidPart(stage, view, state, ctx));
    } else if (state === 'confirmed') {
      panel.append(...[el('p', { class: 'cx-muted rt-note-plain' },
        'Этап был отмечен с ваших слов; агент сверил его с файлами проекта и сдал. Примите его или верните — решаете вы.'),
      agentReport(stage, state)].filter(Boolean));
    } else if (said) {
      const note = el('div', { class: 'rt-note-plain' },
        el('p', { class: 'cx-muted' }, 'Со слов владельца этап пройден. Это не приёмка: сдайте этап с доказательствами '
          + 'и примите его отдельно — или примите все пройденные этапы разом, с ваших слов.'));
      note.appendChild(el('div', { class: 'cx-row' }, saidAction(note, view, ctx)));
      panel.appendChild(note);
    }
    let acts = actions(stage, panel, ctx);
    if (part && acts) { part.querySelector(':scope > .cx-row').append(...acts.childNodes); acts = null; }
    panel.append(...[workBox(stage), acts,
      el('details', { class: 'cx-muted rt-id' }, el('summary', {}, 'Как назвать этап агенту'), el('code', {}, stage.id), ', задача ', el('code', {}, stage.target))].filter(Boolean));
    return panel;
  }

  function legend(view) {
    const item = (cls, text) => el('li', {}, el('span', { class: `rt-mark ${cls}`, 'aria-hidden': 'true' }), text);
    // The agent's marks appear only once the agent has been asked: a route without a check stays short.
    const seen = new Set(view.stages.map(s => check(s, view)).filter(Boolean));
    const agent = ['requested', 'confirmed', 'missing', 'contradicts'].filter(k => seen.has(k));
    const cls = { requested: 'is-open is-said is-v-requested', confirmed: 'is-submitted is-v-confirmed',
      missing: 'is-open is-said is-v-missing', contradicts: 'is-open is-said is-v-contradicts' };
    const words = { requested: 'агент сверяет', confirmed: 'агент подтвердил — ждёт вас', missing: 'агент: не хватает',
      contradicts: 'агент: противоречит' };
    return el('ul', { class: 'rt-legend', 'aria-label': 'Обозначения' },
      item('is-waiting', STATUS.waiting), item('is-open', STATUS.open), item('is-in_work', STATUS.in_work),
      item('is-submitted', 'сдан — ждёт вас'), item('is-accepted', STATUS.accepted),
      item('is-open is-said', 'пройден до подключения'), ...agent.map(k => item(cls[k], words[k])), item('is-open is-final', 'конечный'));
  }

  // Stages that keep the owner's word from being accepted at once: needed by a passed stage, neither
  // accepted nor passed by the word themselves (handed in by the agent, or taken back into work).
  function batchBlockers(view) {
    const accepted = new Set(view.effective_accepted || view.accepted || []);
    const said = saidStages(view);
    const ids = new Set(said.map(s => s.id));
    return [...new Set(said.flatMap(s => (s.requires || []).filter(r => !accepted.has(r) && !ids.has(r))))];
  }

  // The two ways on from the owner's word, side by side: ask the agent to check, or accept on the word.
  // Without a connected agent only the word is offered, with a quiet line about the agent.
  function wordActions(host, view, ctx) {
    const row = el('div', { class: 'cx-row rt-word-acts' });
    const agents = agentsOf(view);
    const unasked = saidStages(view).filter(s => check(s, view) === 'said').map(s => s.id);
    if (verifies(view) && unasked.length && (agents === null || agents.length)) {
      row.append(askButton(unasked, ctx, { primary: !!agents,
        label: unasked.length === saidStages(view).length ? 'Попросить агента сверить' : `Попросить агента сверить (${unasked.length})` }));
    }
    if (verifies(view) && saidStages(view).length && window.BBRuns) {  // A.2: start the check now, not "when an agent connects"
      row.append(window.BBRuns.assignButton({ projectId: ctx.projectId, kind: 'verify', stages: unasked,
        onStarted: () => ctx.reload(),
        title: `сверить с файлами этапы со слов владельца (${saidStages(view).length})` },
      { label: 'Поручить агенту сверить сейчас', cls: row.childNodes.length ? 'secondary' : 'primary', host }));
    }
    const blockers = verifies(view) ? batchBlockers(view) : [];
    if (blockers.length) {
      const titles = Object.fromEntries(view.stages.map(s => [s.id, s.title]));
      row.append(el('span', { class: 'cx-muted rt-word-wait' }, `Принять их со своих слов можно после приёмки: ${
        blockers.map(id => `«${titles[id] || id}»`).join(', ')}.`));
    } else row.append(saidAction(host, view, ctx));
    return row;
  }

  // The box above the route: where the project is, what was passed by the owner's word, how the agent's check stands.
  const COUNT = { requested: 'агент сверяет', confirmed: 'агент подтвердил — ждут вас', missing: 'агент: не хватает',
    contradicts: 'агент: противоречит' };
  function saidBox(view, ctx) {
    const position = view.position && view.position.stage ? view.position : null;
    const said = saidStages(view);
    const confirmed = view.stages.filter(s => check(s, view) === 'confirmed');
    if (!position || (!said.length && !confirmed.length)) return null;
    const n = k => said.filter(s => basisOf(s) === k).length;
    const how = [[n('files'), 'по файлам'], [n('owner_word'), 'с ваших слов'], [n('inferred'), 'без своих следов в файлах']]
      .filter(([c]) => c).map(([c, w]) => `${w}: ${c}`).join(', ');
    const agents = agentsOf(view);
    const counts = ['requested', 'confirmed', 'missing', 'contradicts'].map(k => [k, view.stages.filter(s => check(s, view) === k)])
      .filter(([, list]) => list.length);
    const pick = id => () => ctx.select(id);
    const box = el('div', { class: 'rt-said' });
    const text = el('div', { class: 'rt-said-text' },
      el('p', {}, said.length ? `Предыдущие этапы (${said.length}) отмечены пройденными — ${how}. Примите их, чтобы сдавать следующие.`
        : 'Агент сверил с файлами этапы, отмеченные пройденными, — примите их или верните.'),
      el('p', { class: 'cx-muted' }, !said.length ? 'Агент сам ничего не принимает: решение за вами.'
        : !verifies(view) ? 'Отметка «пройден» — не приёмка.'
          : agents && !agents.length ? 'Отметка «пройден» — не приёмка. Подключённый агент может сверить эти этапы по файлам проекта.'
            : 'Агент может сверить их с файлами проекта и требованиями этапов — тогда вы примете их по доказательствам. Последнее слово за вами.'),
      counts.length ? el('ul', { class: 'rt-said-counts', 'aria-label': 'Проверка агентом' },
        ...counts.map(([k, list]) => el('li', { class: `is-v-${k}` },
          el('span', { class: `rt-mark ${k === 'confirmed' ? 'is-submitted' : 'is-open is-said'} is-v-${k}`, 'aria-hidden': 'true' }),
          el('button', { class: 'link', type: 'button', title: list.map(s => s.title).join(', '), on: { click: pick(list[0].id) } },
            `${COUNT[k]}: ${list.length}`)))) : null);
    const acts = el('div', { class: 'rt-said-acts' });
    if (said.length) {
      acts.append(wordActions(box, view, ctx));
    } else {
      acts.append(el('div', { class: 'cx-row rt-word-acts' },
        el('button', { class: 'primary', type: 'button', on: { click: pick(confirmed[0].id) } }, 'Посмотреть доказательства')));
    }
    box.append(text, acts);
    return box;
  }

  // Where the project is now: the tab itself is already called «Путь».
  function headText(view) {
    if (view.done) return 'Путь пройден';
    const now = view.stages.filter(s => hereOf(view).has(s.id)).map(s => `«${s.title}»`);
    return now.length ? `Сейчас: ${now.join(', ')}` : 'Путь проекта';
  }

  function fill(box, view, ctx) {
    const head = el('h3', { class: 'rt-head' }, el('span', {}, view.plan ? headText(view) : 'Путь проекта'));
    if (!view.plan) {
      box.classList.add('cx-needs');
      box.replaceChildren(head,
        el('p', { class: 'cx-setup-text' }, 'Откройте мастер, чтобы выбрать инструменты и проверки проекта. Этапы можно настроить отдельно.'),
        el('div', { class: 'cx-row' },
          el('button', { class: 'primary', type: 'button', on: { click: () => ctx.openWizard() } }, 'Пройти мастер'),
          el('button', { class: 'secondary', type: 'button', on: { click: () => ctx.openWizard({ keepRoute: false }) } }, 'Настроить маршрут')));
      return;
    }
    box.classList.remove('cx-needs');
    const accepted = view.stages.filter(s => s.status === 'accepted').length;
    const guessed = (view.here || []).some(h => h.stage && h.basis === 'files');
    head.append(el('span', { class: 'rt-sum' }, (guessed ? 'по файлам, вы не подтверждали · ' : '')
      + (view.done ? 'все конечные этапы приняты' : `принято этапов: ${accepted} из ${view.stages.length}`)),
    el('button', { class: 'link', type: 'button', on: { click: () => ctx.openWizard() } }, 'Настроить комплект'),
    el('button', { class: 'link', type: 'button', on: { click: () => ctx.openWizard({ keepRoute: false }) } }, 'Пересобрать маршрут'));
    const here = hereOf(view);
    if (!view.stages.some(s => s.id === selected[ctx.projectId])) {
      selected[ctx.projectId] = (view.work && view.work.current) || [...here.keys()][0] || view.stages[0].id;
    }
    const lines = view.tracks.map(track => {
      const stages = view.stages.filter(s => s.track_id === track.id);
      const done = stages.filter(s => s.status === 'accepted').length;
      return el('div', { class: 'rt-track' },
        el('div', { class: 'rt-track-head' },
          el('span', { class: 'rt-dir-label' }, 'Направление'),
          el('strong', {}, track.title),
          view.tracks.length > 1 ? el('span', { class: 'rt-count' }, done === stages.length ? 'все этапы приняты' : `принято ${done} из ${stages.length}`) : null),
        el('ol', { class: 'rt-line' }, ...stages.map(s => stop(s, view, here, ctx))));
    });
    const chosen = view.stages.find(s => s.id === selected[ctx.projectId]);
    box.replaceChildren(...[head, saidBox(view, ctx),
      ...lines,
      laying[ctx.projectId] && view.work ? window.BBStageWork.sheet(view, ctx) : panelFor(chosen, view, ctx),
      legend(view)].filter(Boolean));
  }

  // Rows of equal length: 9 stages in a column for 6 become 5 + 4, not 6 + 3 or 8 + 1.
  const STAGE_MIN = 112;
  function balance(box) {
    box.querySelectorAll('.rt-line').forEach(line => {
      const width = line.clientWidth;
      if (!width) return;
      const count = line.children.length;
      const rows = Math.ceil(count / Math.max(2, Math.floor(width / STAGE_MIN)));
      line.style.setProperty('--cols', String(Math.max(1, Math.ceil(count / rows))));
    });
  }

  // Called once from the project page; fills itself from the route API.
  function block({ projectId, openWizard, reload, openTask, openThing }) {
    const box = el('section', { class: 'cx-block rt', 'aria-label': 'Путь проекта' },
      el('h3', { class: 'rt-head' }, el('span', {}, 'Путь проекта')), el('p', { class: 'cx-muted' }, 'Загружаю этапы…'));
    // The last view is drawn at once (no jump after an action), then replaced by the fresh one.
    let view = shown[projectId] || null;
    const ctx = { projectId, openWizard, reload, openTask, openThing, fail: text => toast(text, true),
      redraw: () => { if (view) { fill(box, view, ctx); balance(box); } },
      select: id => {
        selected[projectId] = id;
        laying[projectId] = false;
        ctx.redraw();
        box.querySelector(`.rt-btn[data-stage="${CSS.escape(id)}"]`)?.focus({ preventScroll: true });
      },
      lay: () => {
        laying[projectId] = true;
        ctx.redraw();
        const title = box.querySelector('.sw-lay h4');
        if (title) { title.focus({ preventScroll: true }); title.scrollIntoView({ block: 'nearest' }); }
      },
      // ``work`` — where the tasks are after saving; null when the owner closed the list without saving.
      laid: work => {
        laying[projectId] = false;
        if (work) view.work = work;
        ctx.redraw();
        box.querySelector('.rt-panel')?.scrollIntoView({ block: 'nearest' });
        (box.querySelector('.sw-head .link') || box.querySelector('.rt-btn[aria-pressed="true"]'))?.focus({ preventScroll: true });
        if (work && window.BBStageWork) window.BBStageWork.refresh(projectId, view);
      },
      // A task was moved on its own page: only the counts and the lists of work change, a report being written stays.
      moved: () => {
        if (!view || !view.plan || !window.BBStageWork) return;
        const here = hereOf(view);
        box.querySelectorAll('.rt-btn').forEach(button => {
          const stage = view.stages.find(s => s.id === button.dataset.stage);
          if (stage) button.closest('.rt-stop').replaceWith(stop(stage, view, here, ctx));
        });
        const panel = box.querySelector('.rt-panel');
        const chosen = view.stages.find(s => s.id === selected[projectId]);
        if (!panel || !chosen) return;
        if (laying[projectId]) { panel.replaceWith(window.BBStageWork.sheet(view, ctx)); return; }
        panel.querySelector('.sw')?.remove();
        const work = window.BBStageWork.panel(chosen, view, ctx);
        if (work) panel.querySelector('.rt-panel-head').after(work);
      } };
    live[projectId] = ctx;
    if (window.ResizeObserver) {
      let attached = false;
      const watch = new ResizeObserver(() => {
        if (box.isConnected) { attached = true; balance(box); } else if (attached) watch.disconnect(); // page redrawn
      });
      watch.observe(box);
    }
    ctx.redraw();
    reading[projectId] = api(`/api/connected/${encodeURIComponent(projectId)}/route`);
    reading[projectId]
      .then(data => {
        view = shown[projectId] = data;
        ctx.redraw();
        if (window.BBStageWork) window.BBStageWork.refresh(projectId, view);
      })
      .catch(e => box.replaceChildren(el('h3', { class: 'rt-head' }, el('span', {}, 'Путь проекта')),
        el('div', { class: 'cx-item cx-warn' }, `Маршрут не читается: ${e.message}`),
        el('button', { class: 'link', type: 'button', on: { click: () => ctx.openWizard() } }, 'Настроить комплект')));
    return box;
  }

  // Another tab leads to a stage: the page opens «Путь» itself, here the stage is picked and brought into view.
  function open(projectId, stageId) {
    const ctx = live[projectId];
    if (!ctx) return;
    ctx.select(stageId);
    document.querySelector('.rt-panel')?.scrollIntoView({ block: 'nearest' });
  }

  // The route the page has read: a task's page names its stage by it.
  const load = projectId => Promise.resolve(reading[projectId]).then(view => shown[projectId] || view);

  window.BBRoute = { block, open, load, moved: projectId => live[projectId] && live[projectId].moved() };
})();
