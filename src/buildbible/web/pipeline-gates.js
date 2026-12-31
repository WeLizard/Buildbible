// Gates of a pipeline run (V-85): the steps as a trunk, every take as a branch beside it. A take that waits
// at a gate is looked at in place and gets 👍 «Принять» or 👎 «Отклонить» with a comment; a rejected take can
// be made once more with edited fields. Any workshop mounts this block where its work happens — there is no
// separate review screen. The run lives in the project's companion (onboarding/pipelines.py); the same
// operations are open to agents (MCP, without verdicts) and to the command line.
// No HTML from data: every text goes in through textContent.

import { acceptServerDraft, bound, hasLocalDraft, newEditor, readRound, reviewPacket, retryPacket, syncEditor, verdictPacket } from './pipeline-review.js';

const STATUS = {
  queued: ['в очереди', 'is-run'],
  running: ['идёт', 'is-run'],
  review: ['ждёт оценки', 'is-wait'],
  approved: ['принят', 'is-ok'],
  rejected: ['отклонён', 'is-bad'],
  failed: ['не удался', 'is-bad'],
  cancelled: ['остановлен', 'is-off'],
};
const RUN_STATUS = {
  running: 'идёт', review: 'ждёт вашей оценки', done: 'готово', stopped: 'остановлен',
  waiting: 'ждёт решения: все дубли отклонены или не удались',
};
const VIDEO = /\.(mp4|webm|mov|mkv|m4v)$/i;
const IMAGE = /\.(png|jpe?g|webp|gif)$/i;
const POLL_MS = 1500;
const IDLE_POLL_MS = 5000;  // waiting at a gate: an agent may still add a take

const el = globalThis.BBControls.gates;

async function call(url, body) {
  const res = await fetch(url, body === undefined ? { headers: { Accept: 'application/json' } } : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = data.detail;
    const err = new Error(typeof d === 'string' ? d : (Array.isArray(d) && d[0]?.msg) || `ошибка ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

const api = pid => `/api/connected/${encodeURIComponent(pid)}`;
const fileUrl = (pid, path) => `${api(pid)}/file?root=companion&path=${encodeURIComponent(path)}`;

function short(value) {
  const text = typeof value === 'string' ? value : JSON.stringify(value);
  return text.length > 90 ? `${text.slice(0, 88)}…` : text;
}

// One field of the step a rejected take may change: the schema comes from the operation itself.
function fieldInput(name, spec, current) {
  const title = spec.title || name;
  if (Array.isArray(spec.enum)) {
    return [title, el('select', { 'data-field': name },
      spec.enum.map(v => el.option({ value: v, selected: v === current }, spec.enum_titles?.[v] || String(v))))];
  }
  if (spec.type === 'boolean') {
    return [title, el.check({ 'data-field': name, checked: Boolean(current) })];
  }
  if (spec.type === 'integer' || spec.type === 'number') {
    return [title, el('input', {
      type: 'number', 'data-field': name, 'data-kind': spec.type, value: current ?? spec.default ?? '',
      step: spec.type === 'integer' ? '1' : 'any', min: spec.minimum, max: spec.maximum,
    })];
  }
  const long = (spec.maxLength || 0) > 200;
  return [title, el(long ? 'textarea' : 'input', { 'data-field': name, rows: long ? 2 : undefined, value: current ?? '' })];
}

function readFields(form, schema, take) {
  const edits = {};
  for (const node of form.querySelectorAll('[data-field]')) {
    const name = node.getAttribute('data-field');
    let value = node.type === 'checkbox' ? node.checked : node.value;
    if (node.getAttribute('data-kind') && String(value).trim() === '') continue;  // an emptied number is no edit
    if (node.getAttribute('data-kind') === 'integer') value = parseInt(value, 10);
    else if (node.getAttribute('data-kind') === 'number') value = Number(value);
    if (typeof value === 'number' && !Number.isFinite(value)) continue;
    const before = (take.params || {})[name] ?? schema[name]?.default;
    if (value !== before) edits[name] = value;
  }
  return edits;
}

/**
 * Mount the run ``run`` of project ``pid`` into ``host``. Options:
 * - ``onUpdate(state)`` — every fresh state (a workshop picks up approved results from it);
 * - ``onOpen({path, name, take, step})`` — a workshop's own way to show a file (a 3D stage); without it a file
 *   that is not a picture or a video opens in a new tab.
 * Returns ``{ refresh, destroy }``.
 */
export function mountPipelineRun(host, pid, run, options = {}) {
  let timer = null;
  let alive = true;
  let state = null;
  const open = new Map();  // take key → draft of its 👎 form: a refresh keeps what the owner typed
  const reviews = new Map(); // drafts stay tied to step:take, not whichever video is newest
  const reviewedRetakes = new Map();
  let stateEpoch = 0;
  const media = new Map();  // url → <video>/<img>: the same node across renders, playback goes on
  let problem = '';  // a refused action, shown in the run's head until the next one
  let busy = false;  // one action at a time: a double click must not start two takes
  let shown = '';

  const live = () => state.steps.some(s => s.takes.some(t => t.status === 'queued' || t.status === 'running'));
  const schedule = () => {
    clearTimeout(timer);
    if (!alive || !state || state.stopped || (state.status === 'done' && !live())) return;
    timer = setTimeout(refresh, live() ? POLL_MS : IDLE_POLL_MS);
  };

  async function refresh() {
    if (!alive || busy) return;
    const epoch = stateEpoch;
    try {
      const current = await call(`${api(pid)}/pipeline-runs/${encodeURIComponent(run)}`);
      if (!alive || busy || epoch !== stateEpoch) return;
      state = current;
      options.onUpdate?.(state);
      render();
    } catch (err) {
      if (!alive || busy || epoch !== stateEpoch) return;
      host.replaceChildren(el('p', { class: 'pg-error' }, `Запуск не читается: ${err.message}`));
    }
    schedule();
  }

  async function act(request) {
    if (busy) return;
    busy = true;
    stateEpoch += 1;
    problem = '';
    render(true);
    try {
      state = await request();
      if (!alive) return;  // the block was taken off the screen while the request went
      options.onUpdate?.(state);
    } catch (err) {
      problem = err.message;  // a refused verdict is seen where it was given
      if (err.status === 409) {
        try {
          const fresh = await call(`${api(pid)}/pipeline-runs/${encodeURIComponent(run)}`);
          if (!alive) return;
          state = fresh;
          options.onUpdate?.(fresh);
        } catch (_) { /* keep the typed text until a fresh state is available */ }
      }
    }
    busy = false;
    render(true);
    schedule();
  }

  const kept = (url, make) => {
    if (!media.has(url)) media.set(url, make());
    return media.get(url);
  };

  function preview(step, take) {
    const items = [];
    for (const [name, out] of Object.entries(take.outputs || {})) {
      const path = `jobs/${take.job}/${out.file}`;
      const url = fileUrl(pid, path);
      const label = step.labels?.[name] || name;
      if (VIDEO.test(out.file)) {
        items.push(kept(url, () => el('video', { class: 'pg-media', src: url, controls: true, muted: true, loop: true, playsinline: true, preload: 'metadata' })));
      } else if (IMAGE.test(out.file)) {
        items.push(kept(url, () => el('a', { href: url, target: '_blank', rel: 'noopener' }, el('img', { class: 'pg-media', src: url, alt: label, title: label, loading: 'lazy' }))));
      } else if (!/\.json$/i.test(out.file)) {
        items.push(options.onOpen
          ? el.action({ class: 'secondary pg-btn', on: { click: () => options.onOpen({ path, name, take, step }) } }, `Показать: ${label}`)
          : el('a', { class: 'pg-file', href: url, target: '_blank', rel: 'noopener' }, label));
      }
    }
    return items.length ? el('div', { class: 'pg-previews' }, items) : null;
  }

  // «Сравнить с дублем N»: the review sheet «до | после» with the difference map of every picture or video both
  // takes made (pipelines.compare_takes). The sheets are jobs; the same pair gives the same jobs, so a click after
  // a reload shows at once what is already made, and a sheet that failed is made anew.
  const compares = new Map();  // `${step}:${a}:${b}` → { sheets, error, starting }
  const POLL_MISSES = 5;  // a Studio restart or a dropped request is waited out, not taken for a failed sheet
  const sheetable = take => Object.entries(take.outputs || {})
    .filter(([, out]) => IMAGE.test(out.file) || VIDEO.test(out.file)).map(([name]) => name);

  function earlierToCompare(step, take) {
    const mine = sheetable(take);
    if (!mine.length) return null;
    const before = step.takes.filter(t => t.n < take.n && sheetable(t).some(name => mine.includes(name)));
    return before.length ? before[before.length - 1] : null;
  }

  async function followCompare(key) {
    while (alive) {
      const found = compares.get(key);
      const waiting = (found?.sheets || []).filter(s => !s.finished && s.status !== 'preview');
      if (!waiting.length) return;
      await new Promise(resolve => setTimeout(resolve, POLL_MS));
      for (const sheet of waiting) {
        try {
          Object.assign(sheet, await call(`${api(pid)}/jobs/${encodeURIComponent(sheet.job)}`), { misses: 0 });
        } catch (err) {
          sheet.misses = (sheet.misses || 0) + 1;
          if (sheet.misses >= POLL_MISSES) Object.assign(sheet, { finished: true, status: 'failed', error: err.message });
        }
      }
      if (alive) render(true);
    }
  }

  async function startCompare(step, before, take, key) {
    compares.set(key, { sheets: [], error: '', starting: true });
    render(true);
    try {
      const made = await call(`${api(pid)}/pipeline-runs/${run}/steps/${encodeURIComponent(step.id)}/compare`,
        { a: before.n, b: take.n });
      compares.set(key, { sheets: made.sheets, error: '' });
    } catch (err) {
      compares.set(key, { sheets: [], error: err.message });
    }
    if (!alive) return;
    render(true);
    followCompare(key);
  }

  function sheetView(sheet) {
    const out = sheet.outputs?.sheet;
    if (sheet.status === 'preview' && out) {
      const url = fileUrl(pid, `jobs/${sheet.job}/${out.file}`);
      return el('figure', { class: 'pg-sheet' },
        kept(url, () => el('a', { href: url, target: '_blank', rel: 'noopener', title: 'Открыть лист целиком' },
          el('img', { class: 'pg-media pg-sheet-img', src: url, alt: `Лист сравнения: ${sheet.label}`, loading: 'lazy' }))),
        el('figcaption', { class: 'pg-muted' }, sheet.progress?.text || sheet.label));
    }
    if (sheet.finished || sheet.status === 'failed') {
      return el('p', { class: 'pg-error' }, `${sheet.label}: ${sheet.error || 'лист не собран'}`);
    }
    return el('p', { class: 'pg-muted' }, `${sheet.label}: ${sheet.progress?.text || 'собираю лист…'}`);
  }

  function compareBlock(step, take) {
    const before = earlierToCompare(step, take);
    if (!before) return null;
    const key = `${step.id}:${before.n}:${take.n}`;
    const found = compares.get(key);
    const button = (text) => el('button', {
      type: 'button', class: 'secondary pg-btn pg-compare-btn',
      title: 'Лист «до | после»: красным — что изменилось, рамкой — где сильнее всего',
      on: { click: () => startCompare(step, before, take, key) },
    }, text);
    if (!found) return button(`Сравнить с дублем ${before.n}`);
    const failed = found.error || (found.sheets.length && found.sheets.every(s => s.finished && s.status !== 'preview'));
    return el('div', { class: 'pg-compare' },
      el('strong', {}, `Дубль ${before.n} → дубль ${take.n}`),
      found.error ? el('p', { class: 'pg-error' }, found.error) : null,
      found.starting ? el('p', { class: 'pg-muted' }, 'Запускаю сравнение…') : found.sheets.map(sheetView),
      failed ? button('Сравнить ещё раз') : null);
  }

  const verdictUrl = (step, take) => `${api(pid)}/pipeline-runs/${run}/takes/${step.id}/${take.n}/verdict`;

  // The 👎 form is built once per take and kept: a refresh moves the same node, so the text stays.
  function rejectForm(step, take, key) {
    const comment = el('textarea', { rows: 2, class: 'pg-comment', placeholder: 'Что не так — это прочтёт и агент' });
    const again = el.check({ checked: true });
    const fields = Object.entries(step.edit || {}).map(([name, spec]) => {
      const [title, input] = fieldInput(name, spec, (take.params || {})[name]);
      return el('label', { class: 'pg-field' }, el('span', {}, title), input);
    });
    const send = el('button', {
      type: 'button', class: 'primary pg-btn',
      on: {
        click: () => act(async () => {
          const done = await call(verdictUrl(step, take), {
            verdict: 'rejected', comment: comment.value.trim(), again: again.checked,
            edits: again.checked ? readFields(form, step.edit || {}, take) : {},
          });
          open.delete(key);
          return done;
        }),
      },
    }, 'Отклонить');
    const cancel = el.action({ class: 'secondary pg-btn', on: { click: () => { open.delete(key); render(true); } } }, 'Отмена');
    const form = el('div', { class: 'pg-reject' },
      comment,
      fields.length ? el('details', { class: 'pg-edit' }, el('summary', {}, 'Поменять для нового дубля'), el('div', { class: 'pg-fields' }, fields)) : null,
      el('label', { class: 'pg-check' }, again, 'Сразу сделать ещё дубль'),
      el('div', { class: 'pg-actions' }, send, cancel));
    queueMicrotask(() => comment.focus());
    return { form, buttons: [send, cancel] };
  }

  // Only an animation workspace offers a movement link. The server checks
  // this exact step and its selected output again before publishing it.
  const links = new Map();
  function linkControl(step, take) {
    const data = options.movements?.(), key = step.id + ':' + take.n;
    if (!data || !data.movements.length) return null;
    const existing = take.binding || (state.binding?.step === step.id && state.binding);
    if (existing) return el('span', { class:'pg-muted' }, [existing.code, data.stages[existing.stage], existing.output].filter(Boolean).join(' · '));
    const outputs = Object.entries(take.outputs || {}).filter(([, v]) => /\.(mp4|mov|webm|m4v|glb|gltf|fbx)$/i.test(v.file));
    if (!outputs.length) return null;
    if (links.has(key)) return links.get(key).node;
    const select = (name, choices) => el('select', { 'aria-label': name }, el.option({ value:'' }, name),
      choices.map(([value, name]) => el.option({ value }, name)));
    const movement = select('Движение', data.movements.map(m => [m.code, m.code + ' · ' + m.title]));
    const stage = select('Этап', (data.own || data.stages).map((s, i) => [i,s]));
    const role = select('Роль', [['attempt','Попытка'], ['view','Дополнительный ракурс'], ['evidence','Проверочный материал']]);
    const output = select('Результат', outputs.map(([id, v]) => [id, v.file.split('/').pop()]));
    if (outputs.length === 1) output.value = outputs[0][0];
    const node = el('details', {class:'pg-edit'}, el('summary', {}, 'Привязать к движению при сохранении'),
      el('div', {class:'pg-fields'}, movement, stage, role, output));
    links.set(key, {node, read() {
      if (!movement.value && !stage.value && !role.value) return {};
      if (!movement.value || !stage.value || !role.value || !output.value) throw new Error('Для привязки выбери движение, этап, роль и результат.');
      return { binding:{code:movement.value, stage:Number(stage.value), role:role.value, step:step.id, output:output.value} };
    }});
    return node;
  }
  const linkPacket = (step, take) => links.get(step.id + ':' + take.n)?.read() || {};

  function verdictBar(step, take) {
    const key = `${step.id}:${take.n}`;
    const draft = open.get(key);
    if (draft) {
      draft.buttons.forEach(b => { b.disabled = busy; });
      return draft.form;
    }
    return el('div', { class: 'pg-actions' }, linkControl(step, take),
      el('button', {
        type: 'button', class: 'primary pg-btn', disabled: busy,
        on: { click: () => act(() => call(verdictUrl(step, take), { verdict: 'approved', ...linkPacket(step, take) })) },
      }, '👍 Принять'),
      el('button', {
        type: 'button', class: 'secondary pg-btn', disabled: busy,
        on: { click: () => { open.set(key, rejectForm(step, take, key)); render(true); } },
      }, '👎 Отклонить'));
  }

  // The legacy gate remains available until an owner explicitly binds a review round.
  const reviewUrl = (step, take) => `${api(pid)}/pipeline-runs/${run}/takes/${step.id}/${take.n}/review`;
  const roundKey = (step, take) => `${step.id}:${take.n}`;

  function takeFrom(updated, step, take) {
    const found = updated?.steps?.find(s => s.id === step.id)?.takes?.find(t => t.n === take.n && t.job === take.job);
    if (!found) throw new Error('В ответе нет того же дубля. Откройте просмотр снова.');
    return found;
  }

  function showRounds(take, step) {
    if (!take.review) return null;
    const view = readRound(take);
    if (!view.rounds.length) return null;
    const target = take.review.target;
    return el('div', { class:'pg-compare pg-round-history' },
      el('strong', {}, 'История раундов'),
      target ? el('span', { class:'pg-muted' },
        (step.labels?.[target.output] || target.output) + ' · версия ' + String(target.sha || '').slice(0,12)) : null,
      view.rounds.map(round => el('div', { class:'pg-comment-shown' },
        el('strong', {}, 'Раунд ' + round.n + (round.n === view.verdictRound ? ' · решение по этому раунду' : '')),
        el('p', { style:'white-space:pre-wrap;overflow-wrap:anywhere;' }, round.text || 'Без замечаний'))));
  }

  function reviewEditor(step, take, entry) {
    const takeKey = roundKey(step,take);
    const snapshot = readRound(take);
    entry.data = syncEditor(entry.data,snapshot);
    if (entry.input.value !== entry.data.text) entry.input.value = entry.data.text;
    entry.input.disabled = busy || Boolean(entry.data.observed);

    const change = {
      click: (action, local) => {
        if (busy) return;
        if (local) {
          entry.data = newEditor(entry.data.view);
          render(true);
          return;
        }
        act(async () => {
          const send = async name => {
            const updated = await call(reviewUrl(step,take),reviewPacket(entry.data,name));
            const now = takeFrom(updated,step,take);
            state = updated;  // two-step submit preserves an already acknowledged draft even if the second write fails
            entry.data = syncEditor(entry.data,readRound(now),{acknowledged:true});
            return updated;
          };
          if (action === 'submit' && (entry.data.view.draft === null || hasLocalDraft(entry.data))) await send('draft');
          return send(action);
        });
      },
    };
    const locked = entry.data.view.locked;
    const pins = entry.data.view.pins;
    const chosen = entry.data.view.target || (!locked && pins.find(p => p.output === entry.data.choice));
    const targetNode = !locked && pins.length > 1
      ? el('label', { class:'pg-field' }, el('span', {}, 'Какой результат оцениваете'),
        el('select', { 'aria-label':'Результат для раунда', value:entry.data.choice, disabled:busy || Boolean(entry.data.observed),
          on:{change:event => { entry.data.choice = event.target.value; render(true); }} },
        el.option({ value:'',selected:!entry.data.choice }, 'Выберите результат'),
        pins.map(p => el.option({ value:p.output,selected:p.output===entry.data.choice },
          (step.labels?.[p.output] || p.output) + ' · ' + p.sha.slice(0,12)))))
      : chosen ? el('p', { class:'pg-muted' }, 'Оценка привязана: ' +
          (step.labels?.[chosen.output] || chosen.output) + ' · ' + chosen.sha.slice(0,12))
        : el('p', { class:'pg-error' }, 'Точная версия результата недоступна. Новый вердикт не сохранится.');
    const saved = el('button', { type:'button',class:'secondary pg-btn',on:{click:() => change.click('draft')} },'Сохранить черновик');
    const sent = el('button', { type:'button',class:'secondary pg-btn',on:{click:() => change.click('submit')} });
    const discard = el('button', { type:'button',class:'secondary pg-btn',
      on:{click:() => change.click('discard',entry.data.view.draft === null)} },'Отменить черновик');
    const approve = el('button', { type:'button',class:'primary pg-btn',on:{click:() =>
      act(() => call(verdictUrl(step,take),{verdict:'approved',...verdictPacket(entry.data),...linkPacket(step, take)}))} },'Принять');
    const reject = el('button', { type:'button',class:'secondary pg-btn',on:{click:() =>
      act(() => call(verdictUrl(step,take),{verdict:'rejected',...verdictPacket(entry.data)}))} },'Отклонить');
    const close = !bound(take) ? el('button',{
      type:'button',class:'secondary pg-btn',disabled:busy,
      on:{click:() => { reviews.delete(takeKey); render(true); }},
    },'Закрыть без сохранения') : null;
    const caption = el('p', { class:'pg-muted', role:'status' });
    entry.refreshButtons = () => {
      const writable = Boolean(chosen && !busy && !entry.data.observed);
      const local = hasLocalDraft(entry.data);
      const hasDraft = entry.data.view.draft !== null;
      const canDecide = writable && !local && !hasDraft && entry.data.view.rounds.length > 0;
      const emptyAdditional = entry.data.view.rounds.length > 0 && !hasDraft && !entry.data.text.trim();
      saved.disabled = !writable || (!local && hasDraft) || emptyAdditional;
      sent.disabled = !writable || emptyAdditional;
      sent.textContent = entry.data.text.trim() ? 'Отправить замечание без запуска' : 'Отправить раунд без замечаний';
      discard.disabled = !writable || (!local && !hasDraft);
      approve.disabled = !canDecide;
      reject.disabled = !canDecide;
      caption.textContent = entry.data.observed ? 'Есть новая версия в другой вкладке. Ваш текст не отправлен.'
        : local ? 'Несохранённые изменения.'
        : hasDraft ? 'Черновик сохранён. Чтобы записать решение, отправьте раунд или отмените черновик.'
        : entry.data.view.rounds.length ? 'Последний раунд отправлен. Можно принять или отклонить дубль.'
        : 'Отправка раунда не меняет вердикт и не создаёт новый дубль.';
    };
    entry.refreshButtons();
    const conflict = entry.data.observed ? el('div', { class:'pg-comment-shown is-bad' },
      el('strong', {}, 'Новая версия с сервера'),
      el('p', { style:'white-space:pre-wrap;overflow-wrap:anywhere;' }, entry.data.observed.draft ?? 'Нет открытого черновика'),
      el('div', { class:'pg-actions' },
        el('button', {type:'button',class:'secondary pg-btn',disabled:busy,on:{click:() => {
          entry.data = acceptServerDraft(entry.data,false); render(true);
        }}},'Взять новый черновик'),
        el('button', {type:'button',class:'secondary pg-btn',disabled:busy,on:{click:() => {
          entry.data = acceptServerDraft(entry.data,true); render(true);
        }}},'Оставить мой текст для проверки'))) : null;
    return el('div', { class:'pg-compare pg-round-editor' },
      el('strong', {}, 'Раунд ' + (entry.data.view.rounds.length+1)),
      targetNode, conflict,
      el('label', { class:'pg-field' }, el('span', {}, 'Замечание к этому дублю'), entry.input),
      caption,
      el('div', { class:'pg-actions' },saved,sent,discard,close),
      linkControl(step, take), el('div', { class:'pg-actions' },approve,reject));
  }

  function reviewDecision(step,take) {
    const key = roundKey(step,take);
    const view = readRound(take);
    function openRound() {
      const entry = { data:newEditor(view),input:el('textarea', { rows:3,class:'pg-comment',maxlength:2000 }) };
      entry.input.value = entry.data.text;
      entry.input.addEventListener('input', () => {
        entry.data.text = entry.input.value;
        entry.refreshButtons?.();
      });
      reviews.set(key,entry);
      return entry;
    }
    const existing = reviews.get(key) || (bound(take) ? openRound() : null);
    if (existing) return reviewEditor(step,take,existing);
    return el('div', { class:'pg-reject' },verdictBar(step,take),
      step.gate && view.pins.length && !open.has(key) ? el('button', { type:'button',class:'secondary pg-btn pg-compare-btn',disabled:busy,
        on:{click:() => { const entry = openRound(); render(true); entry.input.focus(); }} },'Открыть раунд замечаний') : null);
  }

  function reviewedRetakeForm(step,take) {
    const edits = Object.entries(step.edit || {}).map(([name,spec]) => {
      const [title,input] = fieldInput(name,spec,(take.edits || {})[name] ?? (take.params || {})[name]);
      return el('label', {class:'pg-field'},el('span',{},title),input);
    });
    const initial = {...take,params:{...take.params,...take.edits}};
    const send = el('button',{type:'button',class:'primary pg-btn',on:{click:() =>
      act(async () => {
        const updated = await call(`${api(pid)}/pipeline-runs/${run}/steps/${step.id}/again`,
          retryPacket(take,readFields(form,step.edit || {},initial)));
        reviewedRetakes.delete(step.id);
        return updated;
      })}},'Запустить новый дубль');
    const cancel = el('button',{type:'button',class:'secondary pg-btn',on:{click:() => {
      reviewedRetakes.delete(step.id); render(true);
    }}},'Отмена');
    const form = el('div',{class:'pg-compare pg-retake-reviewed'},
      el('strong',{},'Новый дубль от №' + take.n),
      el('p',{class:'pg-muted'},'Это запустит производство нового дубля. Предыдущий раунд и результат сохранятся.'),
      edits.length ? el('div',{class:'pg-fields'},edits) : null,
      el('div',{class:'pg-actions'},send,cancel));
    return { n:take.n,form,buttons:[send,cancel] };
  }

  function reviewedRetake(step,take) {
    if (!['rejected','failed','cancelled'].includes(take.status)) return null;
    const opened = reviewedRetakes.get(step.id);
    if (opened?.n === take.n) return null;
    return el('button',{type:'button',class:'secondary pg-btn',disabled:busy,on:{click:() => {
      reviewedRetakes.set(step.id,reviewedRetakeForm(step,take)); render(true);
    }}},'Подготовить новый дубль');
  }

  function retainedLocalNote(step,take) {
    const entry = reviews.get(roundKey(step,take));
    if (!entry || !hasLocalDraft(entry.data)) return null;
    return el('label',{class:'pg-field'},el('span',{},'Приёмка закрыта в другом окне. Ваш неотправленный текст:'),
      el('textarea',{class:'pg-comment',rows:3,readonly:true,value:entry.data.text}));
  }

  function takeCard(step, take) {
    const [label, cls] = STATUS[take.status] || [take.status, ''];
    const params = Object.entries(take.edits && Object.keys(take.edits).length ? take.edits : (take.params || {}))
      .filter(([k]) => Object.keys(step.edit || {}).includes(k) || k === 'seed');
    const progress = take.progress && (take.status === 'running' || take.status === 'queued') ? take.progress : null;
    return el('article', { class: `pg-take ${cls}` },
      el('header', { class: 'pg-take-head' },
        el('strong', {}, `Дубль ${take.n}`),
        el('span', { class: `pg-chip ${cls}` }, label),
        take.parent ? el('span', { class: 'pg-muted' },
          `от «${state?.steps?.find(s => s.id === take.parent.step)?.title || take.parent.step}» №${take.parent.n}`) : null),
      take.attempt_of?.n ? el('p',{class:'pg-muted'},'Новый дубль от №' + take.attempt_of.n) : null,
      progress ? el('div', { class: 'pg-progress' + (progress.waiting ? ' is-waiting' : '') },
        el('div', { class: 'pg-bar', style: `width:${Math.round((progress.fraction || 0) * 100)}%` }),
        el('span', {}, progress.text || '')) : null,
      progress && take.status === 'queued' ? window.BBHeavy.hurry(pid, take.job, progress.waiting, e => { problem = e ? e.message : ''; if (e) render(true); else refresh(); }) : null,
      params.length ? el('div', { class: 'pg-params' }, params.map(([k, v]) => el('span', { class: 'pg-param' }, `${step.edit?.[k]?.title || { prompt: 'Описание', seconds: 'Секунд', seed: 'Зерно' }[k] || k}: ${short(v)}`))) : null,
      take.note ? el('p', { class: 'pg-note' }, `Задание: ${take.note}`) : null,
      take.error ? el('p', { class: 'pg-error' }, take.error) : null,
      preview(step, take),
      compareBlock(step, take),
      take.comment ? el('p', { class: `pg-comment-shown ${cls}` }, take.comment) : null,
      showRounds(take,step),
      take.status === 'review' && !state.stopped ? reviewDecision(step,take) : retainedLocalNote(step,take));
  }

  function render(force = false) {
    if (!state) return;
    // nothing new: leave the page alone (a playing video, a half-typed field)
    const sig = JSON.stringify(state);
    if (!force && sig === shown) return;
    shown = sig;
    const focused = host.contains(document.activeElement) ? document.activeElement : null;
    const running = live();
    const head = el('header', { class: 'pg-head' },
      el('div', {},
        el('h3', {}, state.title),
        el('span', { class: 'pg-muted' }, `${RUN_STATUS[state.status] || state.status}${state.review ? ` · ждут оценки: ${state.review}` : ''}`),
        problem ? el('p', { class: 'pg-error', role: 'alert' }, problem) : null),
      !state.stopped && state.status !== 'done'
        ? el.action({ class: 'secondary pg-btn', disabled: busy, on: { click: () => act(() => call(`${api(pid)}/pipeline-runs/${run}/stop`, {})) } },
          running ? 'Остановить запуск' : 'Закрыть запуск')
        : null);
    const steps = state.steps.map((step, index) => {
      const before = index ? state.steps[index - 1] : null;
      const canAgain = !state.stopped && (!before || before.takes.some(t => t.status === 'approved'))
        && !step.takes.some(t => t.status === 'queued' || t.status === 'running' || t.status === 'review');
      const latest = step.takes[step.takes.length-1];
      // Only a reviewed take that did not pass is retaken through its review; after an approved one «Ещё дубль» stays.
      const lockedRetake = canAgain && latest && bound(latest) && ['rejected','failed','cancelled'].includes(latest.status);
      const retake = reviewedRetakes.get(step.id);
      const retakeReady = lockedRetake && ['rejected','failed','cancelled'].includes(latest.status) && retake?.n === latest.n;
      if (retakeReady) retake.buttons.forEach(b => { b.disabled = busy; });
      return el('section', { class: 'pg-step' },
        el('div', { class: 'pg-node' },
          el('span', { class: 'pg-dot' }, String(index + 1)),
          el('div', {},
            el('h4', {}, step.title),
            el('span', { class: 'pg-muted' }, step.gate ? 'дальше идёт только принятое вами' : 'дальше идёт само')),
          lockedRetake ? reviewedRetake(step,latest) : canAgain && step.takes.length
            ? el('button', {
              type: 'button', class: 'secondary pg-btn', disabled: busy,
              on: { click: () => act(() => call(`${api(pid)}/pipeline-runs/${run}/steps/${step.id}/again`, {})) },
            }, 'Ещё дубль')
            : null),
        el('div', { class: 'pg-branches' },
          retakeReady ? retake.form : null,
          step.takes.length ? step.takes.map(t => takeCard(step, t))
            : el('p', { class: 'pg-muted' }, index ? 'Ждёт принятого дубля прежнего шага' : 'Ещё не начат')));
    });
    host.replaceChildren(el('div', { class: 'pg-run' }, head, el('div', { class: 'pg-trunk' }, steps)));
    if (focused && host.contains(focused)) focused.focus();
    for (const key of [...open.keys()]) {  // a take judged elsewhere (another window) drops its form
      const [stepId, n] = key.split(':');
      const take = state.steps.find(st => st.id === stepId)?.takes.find(t => String(t.n) === n);
      if (!take || take.status !== 'review') open.delete(key);
    }
  }

  refresh();
  return {
    refresh,
    destroy() { alive = false; clearTimeout(timer); },
  };
}
