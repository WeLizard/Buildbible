// V-156 (docs/plan/QUESTIONS.md): everything a project asks its owner, one question on the screen at a time. A way is
// chosen with one click, the next question opens by itself, and the last answer can be taken back. The same card stands
// in the list of questions, in «Ждут меня» and in the conversation of an agent.
// Where a question comes from, its topic and its state are said by the server (onboarding/questions.py).
(function () {
  'use strict';

  const UNDO_MS = 8000;      // an agent goes on with the answer only after this: until then it can be taken back
  const SETTLE_MS = 400;     // a click meant for the question before must not answer the one that took its place
  const PUT_OFF = ['later', 'deferred'];
  const states = {};         // key of a deck → what is open in it: a redrawn page returns to the same place
  const going = new Map();   // `project|run` → the agent that goes on when the time to take back is over

  const el = globalThis.BBControls.shell;
  const button = (text, click, cls = 'secondary', attrs = {}) => el.action({ class: cls, ...attrs, on: { click } }, text);
  const plural = (...a) => window.BBWords.plural(...a);
  const base = projectId => `/api/connected/${encodeURIComponent(projectId)}`;
  const short = (text, n = 90) => (text.length > n ? `${text.slice(0, n - 1).trimEnd()}…` : text);
  const day = at => { const d = new Date(at); return !at || isNaN(d) ? '' : d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' }); };
  const calm = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  async function post(url, body, more = {}) {
    const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), ...more });
    const data = await res.json().catch(() => null);
    if (res.ok) return data;
    const said = data && data.detail;
    throw new Error(typeof said === 'string' ? said : Array.isArray(said) && said[0] ? said[0].msg : `Сервер ответил ${res.status}`);
  }

  // The object stays, its content is new: lists that hold the question see its new state.
  function absorb(q, item) {
    if (!item) { q.bucket = 'closed'; return; }
    Object.keys(q).forEach(k => delete q[k]);
    Object.assign(q, item);
  }

  // An answer given here is changed by taking the question back; one that only the project's file holds may be answered anew.
  const canAnswer = q => !['closed', 'history', 'comment'].includes(q.bucket) && !(q.answer && q.answer.id);
  const from = q => (q.from === 'agent' ? `спрашивает агент ${q.author || ''}`.trim() : q.from === 'setup' ? 'настройка BuildBible'
    : q.author ? `записал ${q.author}` : 'из файла проекта');

  // ---------- pictures ----------
  const pictureUrl = (projectId, p, small) => `${base(projectId)}/file?${new URLSearchParams({ root: p.root || 'product', path: p.path, ...(small ? { small } : {}) })}`;

  function picture(projectId, p, small, alt) {
    const img = el('img', { src: pictureUrl(projectId, p, small), alt: alt || '', loading: 'lazy', decoding: 'async' });
    img.addEventListener('error', () => img.replaceWith(el('span', { class: 'qs-nopic', title: p.path }, 'Картинка не открывается')), { once: true });
    return img;
  }

  // Pictures side by side, as large as the window allows; with ways to choose from, the choice is made right there.
  function look(projectId, list, choose) {
    const dialog = el('dialog', { class: 'qs-look', 'aria-label': 'Картинки рядом' });
    const close = () => dialog.close();
    dialog.append(el('div', { class: 'qs-look-head' }, el('span', {}, list.length > 1 ? `Рядом: ${list.length}` : 'Картинка'), button('Закрыть', close, 'secondary small')),
      el('div', { class: 'qs-look-row' }, list.map(p => el('figure', {},
        el('a', { href: pictureUrl(projectId, p.image), target: '_blank', rel: 'noopener', title: 'Открыть в полном размере' }, picture(projectId, p.image, 1024, p.text || '')),
        p.text ? el('figcaption', {}, el('span', {}, p.text), choose ? button('Выбрать', () => { close(); choose(p.text); }, 'primary small') : null) : null))));
    dialog.addEventListener('click', ev => { if (ev.target === dialog) close(); });
    dialog.addEventListener('close', () => dialog.remove());
    document.body.appendChild(dialog);
    dialog.showModal();
  }

  // ---------- an agent goes on with the answer ----------
  // It starts after the time to take the answer back, and once: when nothing more of what it asked is open. Which
  // conversation and which answer, the server says (questions.decide): it knows the ones that are not on this screen.
  const runKey = (projectId, run) => `${projectId}|${run}`;
  function letGo(projectId, { run, question, left }, told) {
    if (left) return `Агент продолжит, когда вы ответите на все его вопросы: ${left === 1 ? 'остался один' : `осталось ${left}`}.`;
    const key = runKey(projectId, run);
    holdBack(key);
    wait(key, more => {
      going.delete(key);
      return post(`${base(projectId)}/runs/${encodeURIComponent(run)}/continue`, { text: 'Ответ владельца', question_id: question }, more)
        .then(done => told(done.queued ? 'Агент занят: продолжит с вашим ответом, когда освободится.' : 'Агент продолжил работу с вашим ответом.'))
        .catch(e => told(`Ответ сохранён, но агент не продолжил: ${e.message}`));
    });
    return 'Агент продолжит работу через несколько секунд.';
  }
  const wait = (key, send) => going.set(key, { send, timer: setTimeout(send, UNDO_MS) });
  function holdBack(key) {
    const one = going.get(key);
    if (one) { clearTimeout(one.timer); going.delete(key); }
    return one;
  }
  window.addEventListener('pagehide', () => [...going.values()].forEach(one => { clearTimeout(one.timer); one.send({ keepalive: true }); }));

  // ---------- what became of an answer ----------
  function fate(entry) {
    const { q } = entry, c = q.carried || {};
    if (q.bucket === 'closed' && q.answer) return null;
    if (c.state === 'applied') {
      return el('div', { class: 'qs-fate is-applied' }, el('strong', {}, c.by ? `Сделано: ${c.by}` : 'Сделано'), c.at ? el('span', { class: 'cx-muted' }, day(c.at)) : null,
        c.text ? el('p', {}, c.text) : null, c.checked ? el('p', {}, `Проверено: ${c.checked}`) : null,
        (c.files || []).length ? el('details', {}, el('summary', {}, `Файлы: ${c.files.length}`), el('ul', {}, c.files.map(f => el('li', {}, el('code', {}, f))))) : null);
    }
    return el('div', { class: 'qs-fate' }, c.state === 'read' ? `${c.by} прочитал ответ. Что сделано, появится здесь.`
      : 'Агент ещё не взял этот ответ. Что сделано, появится здесь.');
  }

  function answered(entry, act) {
    const { q } = entry;
    const mine = !!q.answer.id;
    return el('div', { class: 'qs-answer' },
      el('div', { class: 'qs-answer-head' }, q.bucket === 'closed' ? 'Вопрос закрыт' : 'Ваш ответ', q.answer.at ? el('span', { class: 'cx-muted' }, day(q.answer.at)) : null),
      el('p', { class: 'qs-answer-text' }, q.answer.text), fate(entry),
      mine && act.reopen && q.bucket !== 'history' ? el('div', { class: 'cx-row' }, button('Вернуть вопрос и ответить иначе', act.reopen)) : null);
  }

  // ---------- one question ----------
  // `s` keeps what is typed; `act` is what the buttons do: decide(entry, decision), reopen().
  function card(entry, s, act, extra) {
    const { projectId, q } = entry;
    const words = () => (s.words[q.id] || '').trim();
    const decide = d => { if (performance.now() - (s.shown || 0) > SETTLE_MS) act.decide(entry, { ...d, text: words() }); };
    const open = canAnswer(q);
    const pics = (q.options || []).filter(o => o.image);
    const waits = q.from === 'agent' && q.run && q.run_waits;
    const area = open ? el('textarea', { rows: q.options ? 1 : 3, maxlength: '20000', 'aria-label': 'Своими словами',
      placeholder: q.options ? 'Уточнить вариант или ответить своими словами' : 'Ваш ответ',
      on: {
        input: () => { s.words[q.id] = area.value; fit(); },
        keydown: ev => { if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); own.click(); } },
      } }) : null;
    const own = button(q.options ? 'Ответить своими словами' : 'Ответить', () => { if (words()) decide({ how: 'answer' }); else window.BBControls.askFor(area, 'Сначала напишите ответ'); }, q.options ? 'secondary' : 'primary');
    const box = el('div', { class: 'qs-choice' });
    const fit = () => {
      const has = !!words();
      own.disabled = !!q.options && !has;
      box.classList.toggle('has-words', has);
      area.style.height = 'auto';
      if (area.scrollHeight) area.style.height = `${Math.min(area.scrollHeight + 2, 260)}px`;
    };
    if (open && q.options) {
      box.append(el('div', { class: 'qs-opts' + (pics.length ? ' has-pics' : ''), role: 'group', 'aria-label': 'Варианты ответа' }, q.options.map((o, n) => {
        const best = n === q.recommended;
        return el('div', { class: 'qs-opt' + (best ? ' is-best' : '') },
          o.image ? el.action({ class: 'qs-opt-pic', title: 'Посмотреть крупно, рядом с другими', 'aria-label': `Картинка: ${o.text}`,
            on: { click: () => look(projectId, pics, choice => act.decide(entry, { how: 'answer', choice, text: words() })) } }, picture(projectId, o.image, 480)) : null,
          el.action({ class: 'qs-opt-go', 'data-n': n + 1, on: { click: () => decide({ how: 'answer', choice: o.text }) } },
            el('span', { class: 'qs-key', 'aria-hidden': 'true' }, n + 1),
            el('span', { class: 'qs-opt-text' }, o.text, best ? el('span', { class: 'qs-best' }, 'советуют') : null),
            best && q.recommendation ? el('span', { class: 'qs-because' }, q.recommendation) : null,
            el('span', { class: 'qs-plus' }, 'вместе с вашим уточнением')));
      })));
    }
    if (open) {
      area.value = s.words[q.id] || '';
      box.append(el('div', { class: 'qs-own' }, area, own));
      requestAnimationFrame(fit);
    }
    const agent = open && q.from === 'project' && q.record_kind !== 'issue' && window.BBRuns && window.BBRuns.assignButton;
    const host = el('div', { class: 'qs-more' });
    const plain = q.from === 'agent' && window.BBRuns && window.BBRuns.prose ? window.BBRuns.prose(q.text) : el('div', { class: 'qs-text' }, q.text);
    // The whole text is folded only when the question can be decided without it.
    const text = !q.text ? null : q.options || q.text.length > 900 ? el('details', { class: 'qs-full', open: !q.options && !q.why }, el('summary', {}, 'Полный текст'), plain) : plain;
    return el('article', { class: 'qs-card', tabindex: '-1', 'data-item-id': q.id, 'aria-label': short(q.title) },
      el('div', { class: 'qs-from' }, entry.head || null, q.topic_title && q.topic !== 'agents' ? el('span', { class: 'qs-topic' }, q.topic_title) : null, el('span', {}, from(q)), q.date ? el('span', {}, day(q.date)) : null),
      el('h3', { class: 'qs-title' + (q.title.length > 130 ? ' is-long' : '') }, q.title),
      q.blocks && q.bucket !== 'closed' && !q.answer ? el('p', { class: 'qs-blocks' }, el('strong', {}, 'Без ответа стоит: '), q.blocks) : null,
      q.later ? el('p', { class: 'cx-muted' }, `Отложено ${day(q.later.at)}${q.later.text ? `: ${q.later.text}` : ''}`) : null,
      q.why ? el('p', { class: 'qs-why' }, q.why) : null,
      (q.images || []).length ? el('div', { class: 'qs-pics' }, q.images.map(p => el.action({ title: 'Посмотреть крупно',
        on: { click: () => look(projectId, q.images.map(image => ({ image }))) } }, picture(projectId, p, 320)))) : null,
      text,
      q.recommendation && !(q.recommended >= 0) ? el('p', { class: 'qs-advice' }, el('strong', {}, 'Совет: '), q.recommendation) : null,
      q.answer ? answered(entry, act) : null,
      open && extra ? extra(entry) : null,
      s.error ? el('p', { class: 'cx-warn', role: 'alert' }, s.error) : null,
      open ? box : null,
      open && waits ? el('label', { class: 'qs-goon' }, el.check({ checked: s.goOn !== false, on: { change: ev => { s.goOn = ev.target.checked; } } }),
        'После ответа агент продолжит работу') : null,
      open ? el('div', { class: 'qs-foot' },
        q.bucket === 'open' ? button('Не сейчас', () => decide({ how: 'later' }), 'link', { title: 'Вопрос уйдёт в отложенные. Причину можно написать в поле выше' }) : null,
        q.from !== 'agent' || q.bucket !== 'issue' ? button('Неактуально', () => decide({ how: 'drop' }), 'link', { title: 'Закрыть вопрос: решать больше нечего' }) : null,
        agent ? window.BBRuns.assignButton({ projectId, kind: 'question', item: q.id, title: q.title }, { label: 'Пусть агент подготовит ответ', cls: 'link', host }) : null,
        act.foot ? act.foot(entry) : null) : null,
      host);
  }

  // ---------- decisions ----------
  const LINE = { later: 'Отложено', drop: 'Закрыто как неактуальное' };

  // Saves decisions of one project; returns what to show and how to take them back.
  async function save(list, s, redraw) {
    const projectId = list[0].entry.projectId;
    const told = await post(`${base(projectId)}/questions/decide`, { decisions: list.map(({ entry, d }) => ({ id: entry.q.id, how: d.how,
      ...(d.choice ? { choice: d.choice } : {}), text: d.text || '' })) });
    const by = Object.fromEntries(list.map(x => [x.entry.q.id, x]));
    const saved = told.done.map(one => { const x = by[one.id]; absorb(x.entry.q, one.item); delete s.words[one.id]; return { ...x, event: one.event }; });
    // Refused because another window has decided already: the question shows that decision.
    const failed = told.failed.map(f => { const x = by[f.id], title = x.entry.q.title; if (f.item) absorb(x.entry.q, f.item); return { ...x, title, error: f.error }; });
    if (!saved.length) return { failed };
    const { entry, d } = saved[0];
    const undo = { projectId, events: saved.map(x => x.event), keys: [], note: '',
      line: saved.length > 1 ? `Приняты советы: ${saved.length}` : `${LINE[d.how] || d.choice || 'Ответ сохранён'}`, about: saved.length > 1 ? '' : entry.q.title };
    if (s.goOn !== false) {
      const notes = (told.runs || []).map((one, n) => letGo(projectId, one, line => { notes[n] = line; undo.gone = true; say(); redraw(); }));
      const say = () => { undo.note = [...new Set(notes)].join(' '); };
      undo.keys = (told.runs || []).filter(one => !one.left).map(one => runKey(projectId, one.run));
      say();
    }
    return { undo, failed };
  }

  // The page may have been drawn anew since the answer: ``entries`` are the ones on the screen now. Returns whether all
  // the questions taken back are among them.
  async function takeBack(undo, entries) {
    const here = entries.filter(e => e.projectId === undo.projectId);
    // Whatever way the answer is taken back, the agent does not go on with it.
    const keys = new Set([...(undo.keys || []), ...here.filter(e => e.q.run && undo.events.includes((e.q.answer || {}).id)).map(e => runKey(e.projectId, e.q.run))]);
    const held = [...keys].map(key => [key, holdBack(key)]).filter(([, one]) => one);
    let told;
    try {
      told = await post(`${base(undo.projectId)}/questions/take-back`, { events: undo.events });
      if (!told.done.length && told.failed.length) throw new Error(told.failed[0].error);
    } catch (e) { held.forEach(([key, one]) => wait(key, one.send)); throw e; }
    const items = Object.fromEntries(told.done.map(d => [d.id, d.item]));
    here.filter(e => items[e.q.id]).forEach(e => absorb(e.q, items[e.q.id]));
    return Object.keys(items).every(id => here.some(e => e.q.id === id));
  }

  function undoLine(undo, back) {
    return el('div', { class: 'qs-done', role: 'status' }, el('span', { class: 'qs-done-text' }, el('strong', {}, short(undo.line, 120)),
      undo.about ? el('span', { class: 'cx-muted' }, short(undo.about, 80)) : null, undo.note ? el('span', { class: 'qs-done-note' }, undo.note) : null),
    undo.gone ? null : button('Вернуть', back, 'secondary small'));
  }

  // ---------- one question on its own: in the list, in «Ждут меня», in a conversation ----------
  // `done(undo)` takes over after a decision (the place moves on by itself) and `redo()` is told when its line changes;
  // without them the card stays and shows the answer. `went()`: the agent has gone on with the answer.
  function single(cfg) {
    const s = states[`one|${cfg.entry.projectId}|${cfg.entry.q.id}`] || (states[`one|${cfg.entry.projectId}|${cfg.entry.q.id}`] = { words: {}, shown: 0 });
    const node = el('div', { class: 'qs-single' });
    let undo = null;
    const heard = () => { if (cfg.redo) cfg.redo(); else draw(); if (undo && undo.gone && cfg.went) cfg.went(); };
    const changed = () => { if (cfg.changed) cfg.changed(cfg.entry); };
    const back = async () => {
      try { await takeBack(undo, [cfg.entry]); undo = null; s.error = ''; changed(); } catch (e) { s.error = e.message; }
      draw();
    };
    const act = {
      decide: async (entry, d) => {
        if (s.busy) return;
        s.busy = true;
        s.error = '';
        node.setAttribute('aria-busy', 'true');
        try {
          const r = await save([{ entry, d }], s, heard);
          if (r.undo && cfg.done) { cfg.done({ line: r.undo.line, view: b => undoLine(r.undo, b), take: () => takeBack(r.undo, [entry]) }); changed(); return; }
          if (r.undo) undo = r.undo; else s.error = r.failed[0].error;
          changed();
        } catch (e) { s.error = e.message; } finally { s.busy = false; node.removeAttribute('aria-busy'); }
        draw();
      },
      reopen: async () => {
        try { await takeBack({ projectId: cfg.entry.projectId, events: [cfg.entry.q.answer.id] }, [cfg.entry]); undo = null; s.error = ''; changed(); }
        catch (e) { s.error = e.message; }
        draw();
      },
      foot: cfg.foot,
    };
    function draw() { node.replaceChildren(...[undo ? undoLine(undo, back) : null, card(cfg.entry, s, undo ? { ...act, reopen: null } : act, cfg.extra)].filter(Boolean)); }
    draw();
    return node;
  }

  // ---------- one by one ----------
  /* cfg: key — whose place is remembered; entries — [{projectId, q, head?}] in the order to ask; changed() after a decision;
     extra(entry) — the owner's own control that answers the question; foot(entry) — one more link of the card;
     answered() — opens the answers given; lead() — what stands first in the head; lost() — a question taken back is not
     among the entries: read them anew. */
  function deck(cfg) {
    const s = states[cfg.key] || (states[cfg.key] = { set: 'open', at: null, n: 0, words: {}, undo: null, bulk: null });
    s.shown = 0;
    const node = el('div', { class: 'qs-deck' });
    const all = () => cfg.entries;
    const id = e => `${e.projectId}|${e.q.id}`;
    const inSet = set => all().filter(e => (set === 'open' ? e.q.bucket === 'open' : PUT_OFF.includes(e.q.bucket)));
    const near = e => all().filter(x => x.projectId === e.projectId && x.q.topic === e.q.topic && x.q.bucket === e.q.bucket && x.q.recommended >= 0);

    const go = step => {
      const list = inSet(s.set);
      if (list.length < 2) return;
      s.n = (s.n + step + list.length) % list.length;
      s.at = id(list[s.n]);
      s.error = '';
      s.bulk = null;
      draw(true);
    };
    async function decideAll(list) {
      if (s.busy) return;
      s.busy = true;
      s.error = '';
      node.setAttribute('aria-busy', 'true');
      const before = s.set;
      try {
        const r = await save(list, s, () => s.redraw());
        s.bulk = null;
        if (r.undo) { s.undo = Object.assign(r.undo, { set: before, at: id(list[0].entry) }); s.at = null; }
        if (r.failed.length) { s.error = r.failed.map(f => `«${short(f.title, 60)}»: ${f.error}`).join(' '); s.at = id(r.failed[0].entry); }
        if (cfg.changed) cfg.changed();
      } catch (e) { s.error = e.message; } finally { s.busy = false; node.removeAttribute('aria-busy'); }
      draw(true, !s.error);
    }
    async function back() {
      const undo = s.undo;
      try {
        const here = await takeBack(undo, all());
        s.undo = null;
        s.set = undo.set;
        s.at = undo.at;
        s.error = '';
        if (cfg.changed) cfg.changed();
        if (!here && cfg.lost) { await cfg.lost(); return; }
      } catch (e) { s.error = e.message; }
      draw(true);
    }
    const act = { decide: (entry, d) => decideAll([{ entry, d }]), foot: cfg.foot };

    function bulk(list) {
      const boxes = list.map(e => el.check({ checked: true, on: { change: () => count() } }));
      const send = button('', () => decideAll(list.filter((e, n) => boxes[n].checked).map(entry => ({ entry, d: { how: 'answer', choice: entry.q.options[entry.q.recommended].text } }))), 'primary');
      const count = () => { const n = boxes.filter(b => b.checked).length; send.textContent = `Принять советы: ${n}`; send.disabled = !n; };
      count();
      return el('article', { class: 'qs-card qs-bulk', tabindex: '-1' },
        el('h3', { class: 'qs-title is-long' }, `Советы по теме «${list[0].q.topic_title}»`),
        el('p', { class: 'cx-muted' }, 'Снимите отметку с тех, где решите сами. Всё, что приняли, можно сразу вернуть.'),
        el('ul', { class: 'qs-bulk-list' }, list.map((e, n) => el('li', {}, el('label', {}, boxes[n], el('span', {},
          el('span', { class: 'qs-bulk-q' }, e.q.title), el('strong', {}, e.q.options[e.q.recommended].text),
          e.q.recommendation ? el('span', { class: 'cx-muted' }, e.q.recommendation) : null))))),
        el('div', { class: 'cx-row' }, send, button('Отмена', () => { s.bulk = null; draw(true); })));
    }

    function end() {
      const put = inSet('later').length, open = inSet('open').length;
      const waits = all().filter(e => e.q.bucket === 'answered' && (e.q.answer || {}).id && (e.q.carried || {}).state !== 'applied').length;
      return el('div', { class: 'qs-end' }, el('p', {}, s.set === 'open' ? 'Открытых вопросов нет.' : 'Отложенных вопросов нет.'),
        el('div', { class: 'cx-row' },
          s.set === 'open' && put ? button(`Пройти отложенные: ${put}`, () => pick('later')) : null,
          s.set !== 'open' && open ? button(`К открытым: ${open}`, () => pick('open')) : null,
          waits && cfg.answered ? button(`Ваши ответы, которые ещё не выполнены: ${waits}`, cfg.answered, 'link') : null));
    }
    const pick = set => { s.set = set; s.at = null; s.n = 0; s.error = ''; s.bulk = null; draw(true); };

    function draw(moved, next) {
      const had = node.contains(document.activeElement);
      const list = inSet(s.set), put = inSet('later').length;
      const found = list.findIndex(e => id(e) === s.at);
      s.n = found >= 0 ? found : Math.max(0, Math.min(s.n, list.length - 1));
      const entry = list[s.n];
      s.at = entry ? id(entry) : null;
      const advised = entry ? near(entry) : [];
      const chips = put || s.set !== 'open' ? el('div', { class: 'pj-chips', role: 'group', 'aria-label': 'Какие вопросы' },
        ...[['open', 'Ждут ответа', inSet('open').length], ['later', 'Отложенные', put]].map(([set, text, n]) =>
          el.action({ class: 'pj-chip' + (set === 'open' && n ? ' is-signal' : ''), 'aria-pressed': String(s.set === set), on: { click: () => pick(set) } },
            el('span', {}, text), el('span', { class: 'pj-chip-n' }, n)))) : null;
      const body = !entry ? end() : s.bulk ? bulk(advised) : card(entry, s, act, cfg.extra);
      node.replaceChildren(...[
        el('div', { class: 'qs-head' }, cfg.lead ? cfg.lead() : null, chips,
          advised.length > 1 && !s.bulk ? button(`Принять советы по теме: ${advised.length}`, () => { s.bulk = true; draw(true); }, 'secondary small', { title: `Тема «${entry.q.topic_title}»: сначала покажет список с отметками` }) : null,
          entry && !s.bulk ? el('div', { class: 'qs-nav' }, list.length > 1 ? button('‹', () => go(-1), 'secondary small', { 'aria-label': 'Предыдущий вопрос', title: 'Предыдущий вопрос: стрелка влево' }) : null,
            el('span', { class: 'qs-count' }, `${s.n + 1} из ${list.length}`),
            list.length > 1 ? button('›', () => go(1), 'secondary small', { 'aria-label': 'Следующий вопрос', title: 'Следующий вопрос: стрелка вправо' }) : null) : null),
        s.undo ? undoLine(s.undo, back) : null, body].filter(Boolean));
      if (next) {
        s.shown = performance.now();
        if (!calm() && body.animate) body.animate([{ opacity: 0, transform: 'translateX(14px)' }, { opacity: 1, transform: 'none' }], { duration: 170, easing: 'ease-out' });
      } else s.shown = 0;
      if (moved) {
        if (had && body.focus) body.focus({ preventScroll: true });
        if (node.getBoundingClientRect().top < 0) node.scrollIntoView({ block: 'start' });
      }
      requestAnimationFrame(pin);
    }
    // On a phone the ways to choose lie at the thumb while they leave room for the question itself.
    function pin() {
      const box = node.querySelector('.qs-opts:not(.has-pics)');
      if (box) box.classList.toggle('is-pinned', window.innerWidth <= 640 && box.offsetHeight > 0 && box.offsetHeight < window.innerHeight * 0.45);
    }
    node.keys = ev => {
      const digit = /^[1-9]$/.test(ev.key) ? node.querySelector(`.qs-opt-go[data-n="${ev.key}"]`) : null;
      const ways = [...node.querySelectorAll('.qs-opt-go')], at = ways.indexOf(document.activeElement);
      if (digit) { if (!ev.repeat) digit.click(); } // a key held down answers one question, not all that follow
      else if (ev.key === 'ArrowRight') go(1);
      else if (ev.key === 'ArrowLeft') go(-1);
      else if ((ev.key === 'ArrowDown' || ev.key === 'ArrowUp') && ways.length) {
        const best = ways.findIndex(w => w.parentElement.classList.contains('is-best'));
        ways[at < 0 ? Math.max(best, 0) : (at + (ev.key === 'ArrowDown' ? 1 : -1) + ways.length) % ways.length].focus();
      } else return;
      ev.preventDefault();
    };
    node.open = entry => { s.set = PUT_OFF.includes(entry.q.bucket) ? 'later' : 'open'; s.at = id(entry); s.bulk = null; s.error = ''; draw(); };
    node.refresh = () => draw();
    s.redraw = () => { if (node.isConnected) draw(); }; // the last drawn deck of this key hears what the agent did
    draw();
    return node;
  }

  document.addEventListener('keydown', ev => {
    if (ev.ctrlKey || ev.altKey || ev.metaKey || ev.defaultPrevented) return;
    const seen = [...document.querySelectorAll('.qs-deck')].find(d => d.getClientRects().length);
    if (!seen) return;
    const at = ev.target instanceof Element ? ev.target : document.body;
    if (at.closest('input, textarea, select, video, audio, [contenteditable], [role="tablist"], [role="listbox"], dialog') || document.querySelector('dialog[open]')) return;
    seen.keys(ev);
  });

  const waits = entries => entries.filter(e => e.q.bucket === 'open').length;
  window.BBQuestions = { deck, single, canAnswer, waits, plural };
})();
