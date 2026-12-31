// The answer to a task and the owner's word on it (V-173): what was and what is now side by side, what changed, one press to
// accept, one to send it back with marks on the pictures. Mounted in the task's page (connected.js). An answer comes from
// the agent (``report_result``) or is read out of the project's list, where an agent only wrote that it waits for him.
(function () {
  'use strict';

  const STEPS = ['Новая', 'Взята', 'В работе', 'Ответ', 'На приёмке', 'Принята'];
  const QUIET = 3; // days without a word about a task that is in work
  const DAY = 86400000;

  const el = globalThis.BBControls.shell;
  const button = (label, cls, run, title) => el.action({ class: cls, title: title || null, on: { click: run } }, label);
  const when = iso => { const d = new Date(iso); return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('ru-RU', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }); };
  const nameOf = path => String(path || '').split('/').pop();

  // ---- where a task stands -------------------------------------------------------------------------------------

  /** Whole days nobody wrote a word about it; null when it was never seen to move and nothing says since when. */
  function silence(touched, since, now = Date.now()) {
    const at = Date.parse(touched || since || '');
    return Number.isNaN(at) ? null : Math.max(0, Math.floor((now - at) / DAY));
  }

  /** ``state`` of taskLook (connected.js) as a step: which one it is at, whether it was sent back. */
  function stepOf(state, quiet) {
    if (state === 'accepted' || state === 'done') return { at: 5 };
    if (state === 'review') return { at: 4 };
    if (state === 'returned') return { at: 4, back: true };
    if (state === 'mine') return { at: 2 };
    if (state === 'work') return { at: quiet !== null && quiet >= QUIET ? 1 : 2 };
    return { at: 0 };
  }

  function steps(state, quiet) {
    const { at, back } = stepOf(state, quiet), done = at === 5, waits = at === 4 && !back;
    const name = i => (back && i === 4 ? 'Доработка' : STEPS[i]);
    return el('span', { class: `ta-steps${back ? ' is-back' : ''}${done ? ' is-over' : ''}${waits ? ' is-waiting' : ''}`, role: 'img', 'aria-label': `Шаг: ${name(at)}` },
      el('span', { class: 'ta-track', 'aria-hidden': 'true' }, STEPS.map((_, i) => el('span', { class: `ta-step${i < at || done ? ' is-past' : ''}${i === at ? ' is-now' : ''}` }, i === at ? el('b', {}, name(i)) : name(i)))));
  }

  /** Every answer to the task from the first to the last; the last one may be only written in the project's list. */
  function attemptsOf(t, w) {
    const handed = (w && w.attempts) || (w && w.result ? [{ ...w.result, from: 'handed', text: w.result.summary, decision: w.decision }] : []);
    if (!t.said || (w && w.result && !w.decision) || (t.said.decision && handed.some(a => a.id === t.said.id))) return handed;
    return [...handed.filter(a => a.id !== t.said.id), { ...t.said, from: 'said' }]; // the same words wait again once the tick is taken back
  }

  const filesOf = a => (a.shows || []).flatMap(p => ['was', 'now'].map(s => p[s]).filter(Boolean));
  /** The last answer, whether it waits for his word, and the code of exactly this answer in this state. */
  function lastOf(t, w) {
    const all = attemptsOf(t, w), last = all[all.length - 1];
    if (!last) return { all, last: null, waits: false, key: '' };
    const waits = last.from === 'said' ? !last.decision : !!(w && w.result && w.result.id === last.id && !w.decision);
    return { all, last, waits, key: [last.id, waits, ...filesOf(last).map(f => f.stamp || '')].join('|') };
  }

  // ---- pictures ------------------------------------------------------------------------------------------------

  let spots = null; // the drawing of places is a module; it is asked for with the first mark
  // A file of an answer is shown as it was then: the agent may have written over it since.
  const held = file => (file.kept ? { ...file, root: 'companion', path: file.kept } : file);
  const url = (projectId, file, small) => `/api/connected/${encodeURIComponent(projectId)}/file?${new URLSearchParams({ root: held(file).root || 'product', path: held(file).path,
    ...(small ? { small: String(small === true ? 1024 : small) } : {}), ...(file.stamp ? { v: file.stamp } : {}) })}`;
  const SIDE = { was: 'Было', now: 'Стало' };
  const NEAR = .4; // seconds: a mark put on a film is seen around its own moment only
  const timed = m => typeof m.at === 'number';
  const moment = t => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, '0').replace('.', ',')}`;
  /** What a picture is called. «Стало» is said only beside «было»: a file handed in alone may well show how it was. */
  const called = (pair, which) => (pair.was ? SIDE[which] : pair.note || nameOf(pair.now.path));
  /** What stands on the screen at once: a pair of its own, files without «было» two at a time in their order. */
  function pagesOf(shows) {
    const out = [];
    shows.forEach((pair, show) => {
      const last = out[out.length - 1];
      if (!pair.was && last && last.length === 1 && !last[0].pair.was) last.push({ pair, show });
      else out.push([{ pair, show }]);
    });
    return out;
  }

  function drawMarks(layer, marks) {
    const line = m => m.line.map(p => `${(p[0] * 1000).toFixed(1)},${(p[1] * 1000).toFixed(1)}`).join(' ');
    layer.innerHTML = `<svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true">${marks.filter(m => m.line.length > 1).map(m => `<polyline points="${line(m)}"/>`).join('')}</svg>`;
    marks.forEach(m => {
      const top = m.line.reduce((a, b) => (b[1] < a[1] ? b : a));
      const pin = el('span', { class: 'ta-pin', title: m.text || null }, String(m.n));
      pin.style.left = `${top[0] * 100}%`; pin.style.top = `${top[1] * 100}%`;
      layer.append(pin);
    });
  }

  // One side of a pair. ``board`` keeps the marks of the whole answer: { marks, on, add(mark), redraw: [] }.
  function side(ctx, board, { pair, show }, which) {
    const file = pair[which], name = called(pair, which);
    const lost = () => { stage.replaceChildren(el('p', { class: 'ta-lost' }, file.kept ? 'Картинки хранятся у трёх последних попыток.' : `Файла уже нет: ${file.path}`)); };
    const layer = el('div', { class: 'ta-layer' });
    let media;
    if (file.kind === 'image') media = el('img', { src: url(ctx.projectId, file, true), alt: pair.was ? `${name}: ${nameOf(file.path)}` : name, loading: 'lazy', decoding: 'async', on: { error: lost } });
    else if (file.kind === 'video') { media = el('video', { src: url(ctx.projectId, file), controls: true, loop: true, playsinline: true, preload: 'metadata', on: { error: lost } }); media.muted = true; }
    else if (file.kind === 'audio') media = el('audio', { src: url(ctx.projectId, file), controls: true, preload: 'metadata', on: { error: lost } });
    else media = button(file.kind === 'model' ? 'Открыть модель' : 'Открыть файл', 'secondary', () => ctx.openFile(held(file)));
    const flat = file.kind === 'image' || file.kind === 'video';
    const stage = el('div', { class: `ta-stage is-${file.kind}` }, flat ? el('div', { class: 'ta-canvas' }, media, layer) : media);
    if (file.kind === 'image') media.addEventListener('click', () => { if (!board.on) ctx.openFile(held(file)); });
    const mine = () => board.marks.map((m, i) => ({ ...m, n: i + 1 })).filter(m => m.show === show && m.side === which
      && (file.kind !== 'video' || !timed(m) || Math.abs(media.currentTime - m.at) <= NEAR));
    const draw = () => { if (flat) { drawMarks(layer, mine()); stage.classList.toggle('is-marking', !!board.on); if (file.kind === 'video') media.controls = !board.on; } };
    board.redraw.push(draw);
    if (file.kind === 'video') {
      ['timeupdate', 'seeked', 'loadedmetadata'].forEach(ev => media.addEventListener(ev, draw));
      board.films.set(`${show} ${which}`, at => { media.pause(); media.currentTime = at; stage.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); });
    }
    if (flat) {
      let points = null;
      layer.addEventListener('pointerdown', ev => {
        if (!board.on || !spots || ev.button) return;
        ev.preventDefault();
        if (file.kind === 'video') media.pause();
        points = [[ev.clientX, ev.clientY]];
        layer.setPointerCapture(ev.pointerId);
      });
      layer.addEventListener('pointermove', ev => {
        if (!points) return;
        points.push([ev.clientX, ev.clientY]);
        const rect = layer.getBoundingClientRect();
        drawMarks(layer, [...mine(), { line: spots.strokeOf(points, rect), n: board.marks.length + 1 }]);
      });
      const stop = keep => () => {
        if (!points) return;
        const line = spots.strokeOf(points, layer.getBoundingClientRect());
        points = null;
        if (!keep) { draw(); return; }
        const w = media.naturalWidth || media.videoWidth, h = media.naturalHeight || media.videoHeight;
        let picture = null;
        try { picture = spots.shotOf(media, { x: 0, y: 0, w, h }, line); } catch (e) { /* the place is still told in words */ }
        board.add({ show, side: which, line, text: '', ...(file.kind === 'video' ? { at: media.currentTime } : {}), ...(picture ? { picture } : {}) });
      };
      layer.addEventListener('pointerup', stop(true));
      layer.addEventListener('pointercancel', stop(false));
    }
    draw();
    const caption = pair.was ? [el('b', {}, name), el('span', { title: file.path }, nameOf(file.path))] : el('span', { title: file.path }, name);
    return { node: el('figure', { class: `ta-side ${pair.was ? `is-${which}` : 'is-alone'}` }, el('figcaption', {}, caption), stage), media };
  }

  function pageView(ctx, board, page) {
    const { pair } = page[0], was = !!pair.was;
    const sides = was ? ['was', 'now'].map(s => side(ctx, board, page[0], s)) : page.map(one => side(ctx, board, one, 'now'));
    const both = sides.length === 2, kinds = !both ? [] : was ? [pair.was.kind, pair.now.kind] : page.map(one => one.pair.now.kind);
    const row = el('div', { class: `ta-pair${was ? '' : both ? ' is-two' : ' is-one'}` }, sides[0].node, was ? el('span', { class: 'ta-arrow', 'aria-hidden': 'true' }) : null, both ? sides[1].node : null);
    const box = el('div', { class: 'ta-show' }, row);
    const tools = [];
    if (was && kinds.every(k => k === 'image')) { // the same place under a curtain: a small difference is seen at once
      let over = null;
      const toggle = button('Наложить', 'secondary small', () => {
        const on = !over;
        if (on) {
          const was = el('img', { src: url(ctx.projectId, pair.was, true), alt: '', class: 'ta-over-was' }), now = el('img', { src: url(ctx.projectId, pair.now, true), alt: `Стало поверх «было»: ${nameOf(pair.now.path)}` });
          const stage = el('div', { class: 'ta-over' }, now, was, el('i', { 'aria-hidden': 'true' }));
          const slide = el.range({ min: '0', max: '100', value: '50', 'aria-label': 'Где кончается «было»', on: { input: () => stage.style.setProperty('--cut', `${slide.value}%`) } });
          over = el('div', { class: 'ta-curtain' }, stage, el('div', { class: 'ta-curtain-line' }, el('span', {}, 'Было'), slide, el('span', {}, 'Стало')));
          row.after(over);
        } else { over.remove(); over = null; }
        row.hidden = on;
        toggle.textContent = on ? 'Рядом' : 'Наложить';
      }, 'Одна картинка поверх другой: видно, что именно изменилось');
      box.side = () => { if (over) toggle.click(); }; // marks are put on the pictures side by side
      tools.push(toggle);
    }
    if (both && kinds.every(k => k === 'video' || k === 'audio')) {
      tools.push(button('Пустить вместе', 'secondary small', () => sides.forEach(({ media }) => { media.currentTime = 0; media.play().catch(() => {}); }), 'Обе записи с начала одновременно'));
    }
    const note = was ? pair.note : ''; // a file alone carries its note as its name
    if (note || tools.length) box.append(el('div', { class: 'ta-under' }, el('span', {}, note || ''), tools));
    return box;
  }

  function showsView(ctx, board, shows) {
    if (!shows || !shows.length) return null;
    const pages = pagesOf(shows), boxes = pages.map(page => pageView(ctx, board, page));
    board.side = () => boxes.forEach(b => b.side && b.side());
    if (boxes.length === 1) return el('div', { class: 'ta-shows' }, boxes);
    const names = pages.map(page => page.map(({ pair }) => pair.note || nameOf(pair.now.path)).join(' · '));
    const tabs = boxes.map((_, i) => button(String(i + 1), 'ta-tab', () => pick(i), names[i]));
    const pick = n => boxes.forEach((b, i) => { b.hidden = i !== n; tabs[i].setAttribute('aria-pressed', String(i === n)); if (i !== n) b.querySelectorAll('video, audio').forEach(m => m.pause()); });
    pick(0);
    board.pick = show => pick(Math.max(0, pages.findIndex(page => page.some(one => one.show === show)))); // two pictures may stand on one page
    return el('div', { class: 'ta-shows' }, el('div', { class: 'ta-tabs', role: 'group', 'aria-label': 'Что показать' }, el('span', {}, 'Посмотрите:'), tabs), boxes);
  }

  // ---- the answer ----------------------------------------------------------------------------------------------

  const told = (name, cls, text) => (text ? el('p', { class: `ta-word ${cls}` }, el('b', {}, name), ' ', text) : null);

  function answer(ctx, board, a) {
    const said = a.from === 'said';
    // An old result may name its files in plain words: they are read, there is nothing to open.
    const files = (a.files || []).map(f => (f && f.path ? button(f.note || nameOf(f.path), 'link', () => ctx.openFile(f), f.path) : el('span', {}, String(f))));
    return el('div', { class: 'ta-answer' },
      showsView(ctx, board, a.shows),
      el('div', { class: 'ta-words' },
        a.text ? window.BBNow.words(a.text, 'ta-text') : null,
        told('Изменилось:', 'is-changed', a.changed), told('Проверено:', 'is-checked', a.checked), told('Осталось:', 'is-left', a.left),
        said ? el('p', { class: 'ta-from' }, 'Агент не сдавал ответа, он написал это в самом списке задач.') : null,
        files.length || /^https?:\/\//i.test(a.link || '') ? el('p', { class: 'ta-files' }, files, /^https?:\/\//i.test(a.link || '') ? el('a', { href: a.link, target: '_blank', rel: 'noopener noreferrer' }, 'Открыть результат') : null) : null));
  }

  /** «0:02,7»: a press shows this very frame of the film. */
  const momentOf = (board, m) => (!timed(m) ? null : button(moment(m.at), 'link ta-at', () => {
    if (board.pick) board.pick(m.show || 0);
    const go = board.films.get(`${m.show || 0} ${m.side}`);
    if (go) go(m.at);
  }, 'Показать этот кадр'));

  const calledIn = (a, mark) => { const pair = (a.shows || [])[mark.show]; return pair ? called(pair, mark.side) : SIDE[mark.side]; };

  function verdictOf(a, last, board) {
    const d = a.decision;
    if (!d) return null;
    return el('div', { class: `ta-verdict is-${d.kind}` }, el('b', {}, `${d.kind === 'accept' ? 'Вы приняли' : 'Вы вернули на доработку'} ${when(d.at)}`),
      d.text && d.text !== 'Принято' ? el('p', {}, d.text) : null,
      (d.marks || []).length ? el('ol', { class: 'ta-said-marks' }, d.marks.map((m, i) => el('li', {}, el('span', { class: 'ta-pin' }, String(i + 1)), momentOf(board, m), el('span', {}, `${calledIn(a, m)}: ${m.text || 'место обведено на картинке'}`)))) : null,
      last && d.kind === 'return' ? el('p', { class: 'ta-from' }, 'Агент получит это, когда снова возьмётся за задачу.') : null);
  }

  // What the checks said. The same words as before: this part is about programs, the pictures are above it.
  function proof(w) {
    if (!w || (!w.evidence.length && w.verdict !== 'checks_failed')) return null;
    const tests = w.evidence.filter(e => e.evidence_kind !== 'manual'), manual = w.evidence.length - tests.length;
    const passed = tests.filter(e => e.passed).length, failed = tests.length - passed;
    return el('details', { class: 'ta-proof' }, el('summary', {}, [w.verdict_text,
      tests.length ? `проверок пройдено ${passed}${failed ? `, не пройдено ${failed}` : ''}` : '', manual ? `проверено руками ${manual}` : ''].filter(Boolean).join('; ')),
      w.evidence.slice().reverse().map(e => el('p', {}, `${when(e.at)} ${e.evidence_kind === 'manual' ? 'Проверил человек: ' : ''}${e.text}`,
        /^https?:\/\//i.test(e.link || '') ? el('a', { href: e.link, target: '_blank', rel: 'noopener noreferrer' }, ' источник') : null)));
  }

  const LETTERS = 800000; // of all pictures of one decision: more does not pass through the site from outside
  async function light(marks) {
    if (marks.reduce((n, m) => n + (m.picture || '').length, 0) <= LETTERS) return marks;
    return Promise.all(marks.map(async ({ picture, ...m }) => {
      const small = picture ? await spots.lighter(picture, Math.floor(LETTERS / marks.length)).catch(() => null) : null;
      return small ? { ...m, picture: small } : m; // the place is told in words as well
    }));
  }

  /** What he has typed under an answer and not sent, marks included. */
  const wordsOf = node => [...node.querySelectorAll('.ta-decide textarea, .ta-marks input')].map(f => f.value.trim()).filter(Boolean).join('\n');

  function decision(ctx, board, a, { only = null, file = null, words = '', why = '' } = {}) {
    const marks = board.marks, markable = (a.shows || []).some(p => ['was', 'now'].some(s => p[s] && ['image', 'video'].includes(p[s].kind)));
    const area = el('textarea', { rows: words ? '4' : '2', maxlength: '20000', 'aria-label': 'Замечание', placeholder: only ? 'Что нужно доделать' : 'Что доделать. Чтобы принять, писать не обязательно' });
    const fault = el('p', { class: 'cx-warn', role: 'status', hidden: true });
    const list = el('ol', { class: 'ta-marks' });
    const how = el('p', { class: 'ta-from', role: 'status' }, 'Обведите место на картинке или нажмите на него.');
    const box = el('div', { class: 'cx-composer ta-decide', role: 'group', 'aria-label': 'Решение по задаче' });
    const yes = only ? null : button('Принять', 'ta-yes', () => send('accept')), no = button('На доработку', 'ta-no', () => send('return'));
    const tick = file !== null && !only ? el.check({ checked: true }) : null;
    const pin = markable ? button('Метка на картинке', 'secondary', async () => {
      try { spots = spots || await import('/static/spots.js'); } catch (e) { say('Метки не загрузились. Напишите словами или обновите страницу.'); return; }
      board.on = !board.on;
      if (board.on && board.side) board.side();
      paint();
    }, 'Обведите место на картинке или нажмите на него') : null;
    const say = text => { fault.textContent = text || ''; fault.hidden = !text; };
    const typed = new Map(); // the field of a mark lives while the mark does: typing is not lost when another mark comes
    function paint() {
      board.redraw.forEach(draw => draw());
      if (pin) { pin.setAttribute('aria-pressed', String(!!board.on)); pin.textContent = board.on ? 'Закончить с метками' : 'Метка на картинке'; }
      list.replaceChildren(...marks.map((m, i) => {
        if (!typed.has(m)) typed.set(m, el('input', { type: 'text', maxlength: '500', 'aria-label': `Метка ${i + 1}: что не так`, placeholder: 'Что здесь не так', on: { input: ev => { m.text = ev.target.value; } } }));
        return el('li', {}, el('span', { class: 'ta-pin' }, String(i + 1)), el('span', { class: 'ta-mark-side' }, calledIn(a, m)), momentOf(board, m), typed.get(m),
          button('Убрать', 'link', () => { marks.splice(i, 1); typed.delete(m); mark(); }));
      }));
      list.hidden = !marks.length;
      how.hidden = !board.on;
    }
    const mark = () => { if (marks.length) box.dataset.marked = 'true'; else delete box.dataset.marked; paint(); };
    board.add = m => { marks.push(m); mark(); const f = typed.get(m); if (f) f.focus({ preventScroll: true }); };
    async function send(kind) {
      const text = area.value.trim();
      if (kind === 'return' && !text && !marks.length) { say('Напишите, что доделать, или поставьте метку на картинку.'); area.focus(); return; }
      [yes, no].forEach(b => { if (b) b.disabled = true; });
      say('');
      box.dataset.sent = 'true'; // drawn anew before it goes: what was typed is sent, not a draft
      const stamps = filesOf(a).map(f => f.stamp).filter(Boolean);
      try {
        await ctx.decide({ decision: kind, ref: a.id, text, marks: await light(marks), close: !!(tick && tick.checked && kind === 'accept'), ...(stamps.length ? { seen: stamps } : {}) });
      } catch (e) {
        delete box.dataset.sent; say(e.message); [yes, no].forEach(b => { if (b) b.disabled = false; });
        if (e.status === 409) await ctx.stale(e.message); // this is no longer the answer he looks at: the task is read anew
      }
    }
    area.value = words;
    if (why) say(`${why}${words ? ' Ваши слова остались здесь.' : ' Посмотрите ещё раз.'}`);
    box.append(el('div', { class: 'ta-line' }, area, pin), how, list, fault, el('div', { class: 'ta-buttons' }, yes, no),
      tick ? el('label', { class: 'cx-also' }, tick, `Приняв, отметить задачу сделанной${file ? ` в ${file}` : ''}`) : '');
    paint();
    return box;
  }

  const boardOf = marks => ({ marks: marks || [], on: false, redraw: [], films: new Map(), add: () => {} });

  /** The whole part about answers. ``ctx``: { projectId, openFile(file), decide(body) }; ``may``: a decision can be written now;
   *  ``file``: the list where the accepted task will be ticked ('' for one kept in the Studio), null: nothing to tick. */
  function render(ctx, { task, work, may, file = null, words = '', why = '' }) {
    const { all, last, waits, key } = lastOf(task, work);
    if (!last) { const only = proof(work); return only ? el('section', { class: 'ta', 'aria-label': 'Проверки', 'data-answer': key }, only) : null; }
    const decided = last.decision, open = may && waits, board = boardOf(decided ? (decided.marks || []).map(m => ({ ...m })) : []);
    const who = [last.agent && last.agent !== 'owner' ? last.agent : last.agent === 'owner' ? 'сделали вы' : '', last.from === 'said' ? '' : when(last.at)].filter(Boolean).join(', ');
    const node = el('section', { class: 'ta', 'aria-label': 'Ответ', 'data-answer': key },
      el('div', { class: 'ta-head' }, el('h5', {}, last.shows && last.shows.some(p => p.was) ? 'Ответ: было и стало' : 'Ответ'),
        all.length > 1 ? el('span', { class: 'ta-try' }, `Попытка ${all.length}`) : null, who ? el('span', {}, who) : null),
      answer(ctx, board, last), last.from === 'handed' ? proof(work) : null, verdictOf(last, true, board),
      !decided && !waits ? el('p', { class: 'ta-from' }, 'Решения по этому ответу не было: задача вернулась в список.') : null,
      open || !(words || why) ? null : el('p', { class: 'cx-warn', role: 'status' }, [why, words ? `Ваши слова не отправлены: «${words}»` : ''].filter(Boolean).join(' ')));
    if (open) node.append(decision(ctx, board, last, { file, words, why }));
    else if (may && work && work.word && work.word.kind === 'accept' && work.word.ref === last.id) {
      const again = button('Вернуть на доработку', 'secondary', () => { const fresh = boardOf(); again.replaceWith(decision(ctx, fresh, { ...last, shows: [] }, { only: 'return' })); });
      again.dataset.act = 'reopen-accepted';
      node.append(el('div', { class: 'cx-actions' }, again));
    }
    const older = all.slice(0, -1).reverse();
    if (older.length) {
      const past = el('details', { class: 'pj-history ta-past' }, el('summary', {}, `Прежние ответы: ${older.length}`));
      past.addEventListener('toggle', () => { // their pictures are read only when he looks
        if (!past.open || past.children.length > 1) return;
        older.forEach((a, i) => { const mine = boardOf(((a.decision || {}).marks || []).map(m => ({ ...m }))); past.append(el('div', { class: 'ta-attempt' }, el('div', { class: 'ta-head' }, el('b', {}, `Попытка ${older.length - i}`), el('span', {}, [a.agent && a.agent !== 'owner' ? a.agent : '', when(a.at)].filter(Boolean).join(', '))),
          answer(ctx, mine, a), verdictOf(a, false, mine))); });
      });
      node.append(past);
    }
    return node;
  }

  window.BBAnswer = { STEPS, QUIET, silence, stepOf, steps, attemptsOf, lastOf, pagesOf, called, wordsOf, url, render };
})();
