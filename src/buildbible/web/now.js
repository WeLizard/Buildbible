// The first screen of a project (V-161): what is needed from the owner, what is being done, what comes next, what was
// made lately. The server gathers the last three (onboarding/now.py); what waits for the owner is the same list as in
// «Ждут меня» of the main page, in the same words. Nothing here has buttons of its own meaning: each row leads to one thing to do.
(function () {
  'use strict';
  const { plural } = window.BBWords;

  // Every kind of thing that waits for the owner: what it is, in plain words, and what to press.
  const ASKS = {
    question: { word: 'вопрос проекта', button: 'Ответить' },
    agent_question: { word: 'агент ждёт вашего ответа', button: 'Ответить' },
    acceptance: { word: 'сделано, примите или верните', button: 'Посмотреть' },
    said_tasks: { word: 'агенты написали об этом в списке задач', button: 'Посмотреть' },
    failed: { word: 'сделано, но проверки не прошли', button: 'Посмотреть', bad: true },
    conveyor_review: { word: 'сделано, годится или переделать?', button: 'Посмотреть' },
    conveyor_product: { word: 'принято, посмотрите в готовом проекте', button: 'Посмотреть' },
    conveyor_stale: { word: 'сделано по старому образцу', button: 'Посмотреть' },
    card_review: { word: 'карточка готова, утвердить?', button: 'Посмотреть' },
    run_done: { word: 'агент закончил и написал вам', button: 'Прочитать' },
    duty_report: { word: 'сообщение агента', button: 'Прочитать' },
    duty_paused: { word: 'дежурный агент остановлен', button: 'Открыть' },
    duty_failed: { word: 'дежурный агент не справился', button: 'Посмотреть', bad: true },
    job: { word: 'не закончилось', button: 'Запустить снова', bad: true },
  };
  const askOf = kind => ASKS[kind] || { word: 'ждёт вас', button: 'Открыть' };
  // One thing that waits, in words: its name, a quiet line under it, what was written about it. The same on the main page
  // and on the first screen of its project.
  function wordsOf(i, titles = {}) {
    const kind = i.kind, word = askOf(kind).word, name = i.title || titles[i.target];
    if (i.question) return { title: i.question.title, note: word };
    if (['acceptance', 'failed'].includes(kind)) return { title: name || lead(i.summary || i.text) || 'Задача без названия', note: word, more: name ? i.text : '' };
    if (kind === 'said_tasks') return { title: i.text, note: word, more: i.title };
    if (kind.startsWith('conveyor_')) return { title: i.text, note: [i.about && i.about.toLowerCase(), word].filter(Boolean).join(', '), more: i.note };
    if (kind === 'card_review') return { title: i.title, note: word, more: i.text };
    if (kind === 'run_done') return { title: i.title || 'Поручение агенту', note: word, more: i.text };
    if (kind === 'duty_report') return { title: lead(i.text) || word, note: word };
    return { title: i.text || word, note: i.text ? word : '' };
  }

  const el = globalThis.BBControls.shell;

  async function api(path, body) {
    const res = await fetch(path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
    const got = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof got.detail === 'string' ? got.detail : 'Студия не ответила');
    return got;
  }

  // An agent begins its report with a date, a place and a code of the version. In a line of two they only hide the words.
  const plain = text => { const cut = String(text || '').replace(/^(?:\s|[·,.:;—–-]|\(?main\)?|в main|\d{4}-\d{2}-\d{2}|[0-9a-f]{7,40}(?![0-9A-Za-z])|[A-Z]{1,3}-?\d{1,3}(?=\s*[·,]))+/u, ''); return cut ? cut[0].toUpperCase() + cut.slice(1) : String(text || ''); };

  // A name for a thing nobody named: the first sentence of what is said about it, without codes of versions.
  const lead = (text, limit = 110) => {
    const one = plain(text).replace(/\s*\(?\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b\)?/g, '').split(/(?<=[.!?…])\s|\n/)[0].trim();
    return one.length > limit ? `${one.slice(0, limit - 1).replace(/\s+\S*$/, '')}…` : one.replace(/\.$/, '');
  };

  // Some agents write their reports in English. The owner's screen shows them in Russian: a model on this computer
  // translates once, the Studio keeps the translation (onboarding/translation.py).
  const foreign = text => { const s = String(text || ''), latin = (s.match(/[a-z]/gi) || []).length; return latin > 40 && latin > 3 * (s.match(/[а-яё]/gi) || []).length; };
  const inRussian = new Map(); // text -> a promise of its translation; one that failed is asked again
  function russian(text) {
    if (!inRussian.has(text)) inRussian.set(text, api('/api/machine/translate', { text }).then(r => r.text).catch(e => { inRussian.delete(text); throw e; }));
    return inRussian.get(text);
  }
  // The words of an agent as a node: at once when they are in Russian, else as soon as they are translated.
  function words(text, cls) {
    const body = el('div', { class: cls }), said = plain(text);
    if (!foreign(said)) { body.append(said); return body; }
    const note = el('p', { class: 'nw-foreign' });
    const show = (what, ...line) => { note.replaceChildren(...line); body.replaceChildren(note, what); };
    const link = (label, run) => el.action({ class: 'link', on: { click: run } }, label);
    const translate = () => {
      show('', 'Агент написал по-английски, перевожу…');
      russian(said).then(ru => {
        const mine = () => show(ru, 'Перевод с английского. ', link('Показать, как написал агент', () => show(said, link('Вернуть перевод', mine))));
        mine();
      }, e => show(said, `Агент написал по-английски. ${e.message.replace(/\.$/, '')}. `, link('Перевести', translate)));
    };
    translate();
    return body;
  }

  const clock = at => new Date(at).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
  const dayKey = at => { const d = new Date(at); return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`; };
  function dayName(at) {
    const today = new Date(), yesterday = new Date(today.getTime() - 86400000);
    if (dayKey(at) === dayKey(today)) return 'Сегодня';
    if (dayKey(at) === dayKey(yesterday)) return 'Вчера';
    return new Date(at).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' });
  }
  const moment = at => `${dayName(at).toLowerCase()} в ${clock(at)}`;
  function lasts(at) {
    const min = Math.max(0, Math.round((Date.now() - new Date(at)) / 60000));
    if (!at || Number.isNaN(min)) return '';
    if (min < 1) return 'только что';
    if (min < 60) return `${min} мин`;
    if (min < 1440) return `${Math.floor(min / 60)} ч ${min % 60 ? `${min % 60} мин` : ''}`.trim();
    const days = Math.floor(min / 1440);
    return `${days} ${plural(days, 'день', 'дня', 'дней')}`;
  }

  const since = at => (lasts(at) ? el('span', { 'data-since': at }, lasts(at)) : null); // goes on without a redraw

  function block(cls, title, n, ...content) {
    return el('section', { class: `nw-block ${cls}` }, el('h3', {}, title, n ? el('span', { class: 'nw-n' }, String(n)) : null), ...content);
  }

  // One row: a name, a quiet line under it, one thing to press. The whole row does the same as its button.
  function row({ title, note, more, button, run, also, cls, lead, tall }) {
    const go = button ? el.action({ class: 'secondary nw-go' }, button) : null;
    const node = el('li', { class: `nw-row${cls ? ` ${cls}` : ''}` }, lead || null,
      el('div', { class: 'nw-text' }, run && !tall ? el.action({ class: 'nw-title', on: { click: ev => run(ev.currentTarget, node) } }, title) : el('span', { class: 'nw-title' }, title),
        note ? el('span', { class: 'nw-note' }, note) : null, more ? el('span', { class: 'nw-more-text' }, more) : null),
      go || also ? el('div', { class: 'nw-acts' }, go, also || null) : null);
    if (go) go.addEventListener('click', ev => run(ev.currentTarget, node));
    return node;
  }

  // A list that begins short: the rest opens in place and stays open while the page is.
  function list(rows, limit, open, more) {
    const node = el('ul', { class: 'nw-list' });
    const draw = () => {
      const shown = open.all ? rows : rows.slice(0, limit);
      node.replaceChildren(...shown.map(make => make()), ...(rows.length > shown.length
        ? [el('li', { class: 'nw-rest' }, el.action({ class: 'link', on: { click: () => { open.all = true; draw(); } } }, more(rows.length - shown.length)))] : []));
    };
    draw();
    return node;
  }

  const kept = {}; // project id -> { data, open: {...} }: the screen comes back as it was left

  // page: what the project's page knows and does: { asks(), work(), next(), openTask, openThing, openFile, openRun, openJobs,
  //   openTasks, addTask, calm, fail }
  function panel({ projectId, page }) {
    const mine = kept[projectId] = kept[projectId] || { data: null, open: { you: {}, going: {}, made: {} } };
    const node = el('div', { class: 'nw' });
    let timer = null;

    function failedRow(f) {
      const put = async (button, call) => {
        button.disabled = true;
        try { await call(); await load(); if (window.BBMachine) window.BBMachine.refresh(); } catch (e) { button.disabled = false; page.fail(e.message); }
      };
      return () => row({ title: f.operation, cls: 'is-bad', note: `${ASKS.job.word}, ${moment(f.at)}`, more: `${f.why[0].toUpperCase()}${f.why.slice(1)}. ${f.hint}`.replace('.. ', '. '), tall: true,
        button: f.can_again ? ASKS.job.button : null, run: b => put(b, () => api('/api/machine/failures/again', { project: projectId, job: f.job })),
        also: el.action({ class: 'link', on: { click: ev => put(ev.currentTarget, () => api('/api/machine/failures/away', { jobs: [{ project: projectId, job: f.job }] })) } }, 'Убрать') });
    }

    // How much waits for him: the mark on the tab and the number in the block are one number.
    const waits = data => page.asks().reduce((n, a) => n + (a.n || 1), 0) + data.failed.length;

    function you(data) {
      const asks = page.asks().map(a => () => row({ title: a.title, note: a.note || askOf(a.kind).word, more: foreign(a.more) ? null : plain(a.more), cls: `is-ask${askOf(a.kind).bad ? ' is-bad' : ''}`,
        button: a.button || askOf(a.kind).button, run: a.run }));
      const rows = [...asks, ...data.failed.map(failedRow)];
      return block('nw-you', 'Нужно от вас', waits(data),
        rows.length ? list(rows, 5, mine.open.you, n => `Показать ещё ${n}`)
          : el('p', { class: 'nw-calm' }, 'Ничего. Когда понадобится ваш ответ или приёмка, это появится здесь.'));
    }

    function going(data) {
      const live = el('span', { class: 'nw-live', 'aria-hidden': 'true' });
      const rows = data.going.map(g => () => row({ title: g.title, lead: g.queued ? el('span', { class: 'nw-live is-queued', 'aria-hidden': 'true' }) : live.cloneNode(),
        note: g.queued ? (g.waits || 'ждёт очереди') : [g.kind === 'run' ? `агент ${g.who}` : g.who, since(g.since)].filter(Boolean).flatMap((x, n) => (n ? [', ', x] : [x])), more: g.doing,
        button: g.kind === 'run' ? 'Смотреть' : null, run: () => (g.kind === 'run' ? page.openRun(g.id) : page.openJobs(g.id)) }));
      // Taken through BuildBible: who does it is known. The rest of the started ones are only marked so in the project's file.
      const { taken, started } = page.work();
      rows.push(...taken.map(t => () => row({ title: t.title, note: t.note, run: () => page.openTask(t.id), lead: el('span', { class: 'nw-live is-still', 'aria-hidden': 'true' }) })));
      const host = el('div', { class: 'nw-idle' });
      if (!data.going.length) {
        host.append(el('p', { class: 'nw-calm' }, taken.length ? 'Ни одна программа и ни один агент BuildBible сейчас не работают. Взяты в работу:' : 'Сейчас никто не работает.'));
        if (window.BBRuns && !taken.length) host.append(window.BBRuns.assignButton({ projectId, kind: 'free' }, { host, label: 'Дать работу агенту' }));
      }
      return block('nw-going', 'Сейчас делается', data.going.length, host.childNodes.length ? host : null, rows.length ? list(rows, 5, mine.open.going, n => `Показать ещё ${n}`) : null,
        started ? el('div', { class: 'nw-rest' }, el.action({ class: 'link', on: { click: page.openStarted } }, `В списке задач начаты и не закончены: ${started}`)) : null);
    }

    function next() {
      const { tasks, total } = page.next();
      if (!tasks.length) {
        return block('nw-next', 'Что дальше', 0, el('p', { class: 'nw-calm' }, total ? 'Все открытые задачи уже начаты.' : 'Список задач пуст.'),
          el.action({ class: 'secondary', on: { click: page.addTask } }, 'Записать задачу'));
      }
      return block('nw-next', 'Что дальше', 0, el('ul', { class: 'nw-list' }, ...tasks.map(t => {
        const host = el('div', { class: 'nw-assign' });
        const item = row({ title: t.title, note: t.note, run: () => page.openTask(t.id),
          also: window.BBRuns ? window.BBRuns.assignButton({ projectId, kind: 'task', item: t.id, title: t.title }, { host, cls: 'secondary nw-go', label: 'Поручить агенту' }) : null });
        item.append(host);
        return item;
      })), el('div', { class: 'nw-rest' }, el.action({ class: 'link', on: { click: page.openTasks } }, `Все задачи: ${total}`)));
    }

    // What was done, by day: the words of those who did it; what a tool made has its picture.
    function made(data) {
      if (!data.made.length) return block('nw-made', 'Что сделано', 0, el('p', { class: 'nw-calm' }, `За ${data.days} дней здесь ничего не менялось.`));
      const open = mine.open.made, limit = open.all ? data.made.length : 12;
      const shown = data.made.slice(0, limit), days = [];
      shown.forEach(m => { const key = dayKey(m.at); if (!days.length || days[days.length - 1].key !== key) days.push({ key, at: m.at, items: [] }); days[days.length - 1].items.push(m); });
      const line = m => {
        const run = m.view ? () => page.openFile(m.view) : m.kind === 'agent_run_finished' ? () => page.openRun(m.id)
          : m.kind === 'step_accepted' ? () => page.openThing(...String(m.id).split('/')) : ['accept', 'task_done'].includes(m.kind) ? () => page.openTask(m.id) : null;
        const note = [m.word, m.n > 1 ? `${m.n} ${plural(m.n, 'раз', 'раза', 'раз')} за день, показан последний` : null].filter(Boolean).join(', ');
        const pic = m.picture ? el('img', { class: 'nw-pic', src: `/api/connected/${encodeURIComponent(projectId)}/file?root=companion&path=${encodeURIComponent(m.view)}&small=640`, alt: '', loading: 'lazy', decoding: 'async', on: { error: ev => ev.target.remove() } }) : null;
        const text = [el('span', { class: 'nw-m-title' }, m.title), note ? el('span', { class: 'nw-note' }, note) : null, pic];
        return el('li', { class: `nw-m${pic ? ' has-pic' : ''}${m.kind === 'commit' ? '' : ' is-event'}` }, el('time', { datetime: m.at }, clock(m.at)),
          run ? el.action({ class: 'nw-m-open', on: { click: run } }, ...text.filter(Boolean)) : el('div', { class: 'nw-m-open' }, ...text.filter(Boolean)));
      };
      return block('nw-made', 'Что сделано', 0, ...days.map(d => el('div', { class: 'nw-day' }, el('h4', {}, dayName(d.at)), el('ol', {}, ...d.items.map(line)))),
        data.made.length > limit ? el.action({ class: 'link nw-rest', on: { click: () => { open.all = true; draw(); } } }, `Показать всё за ${data.days} дней: ${data.made.length}`) : null);
    }

    function draw() {
      const data = mine.data;
      if (!data) { node.replaceChildren(el('p', { class: 'cx-muted' }, 'Читаю, что происходит в проекте…')); return; }
      // An open form or a menu is not redrawn from under the hands.
      if (node.querySelector('.cx-composer')) return;
      // The button under the keyboard stays under it: the same words in the same row.
      const named = b => `${b.textContent}|${((b.closest('.nw-row') || b).querySelector('.nw-title') || b).textContent}`;
      const under = node.contains(document.activeElement) ? named(document.activeElement) : null;
      node.replaceChildren(el('div', { class: 'nw-left' }, you(data), next()), el('div', { class: 'nw-right' }, going(data), made(data)));
      const again = under && [...node.querySelectorAll('button')].find(b => named(b) === under);
      if (again) again.focus({ preventScroll: true });
      if (page.count) page.count(waits(data), data.going.some(g => !g.queued));
    }

    let shape = '';
    async function load() {
      clearTimeout(timer);
      try {
        const data = await api(`/api/connected/${encodeURIComponent(projectId)}/now`);
        const now = JSON.stringify(data) + dayKey(Date.now()); // «сегодня» becomes «вчера» at midnight
        const fresh = now !== shape;
        shape = now;
        mine.data = data;
        if (fresh) draw(); else node.querySelectorAll('[data-since]').forEach(t => { t.textContent = lasts(t.dataset.since); });
      } catch (e) { if (!mine.data) node.replaceChildren(el('p', { class: 'cx-warn' }, e.message)); }
      if (node.isConnected || !node.dataset.shown) timer = setTimeout(tick, mine.data && mine.data.going.length ? 5000 : 30000);
    }
    const tick = () => { if (node.isConnected && node.offsetParent && !document.hidden) load(); else if (node.isConnected) timer = setTimeout(tick, 3000); };
    draw();
    load();
    return { node, draw, load };
  }

  window.BBNow = { panel, ASKS, askOf, wordsOf, plain, lead, foreign, words, moment, lasts };
})();
