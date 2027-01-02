// The page of future tools around the sheets of stubs.js: search, sections, one's own selection with notes and the words
// it turns into — a message for the discussions, a task for an agent, a link. The page has no server: what a person picks
// is kept by the browser, and a message is sent by the person, on GitHub.
// The address: #<id> — an open sheet, #picks=<id>,<id> — somebody's selection.
(function () {
  'use strict';

  const el = globalThis.BBControls.shell, { plural } = window.BBWords, sheets = window.BBStubs, work = window.BBInWork;
  const PLACE = 'bb-future-tools/1', HERE = document.body.dataset.here;
  const LONGEST = 6500;   // GitHub takes an address of about 8 000 signs, and a Russian letter is six of them
  const tools = n => `${n} ${plural(n, 'инструмент', 'инструмента', 'инструментов')}`;
  const shelf = document.getElementById('shelf');

  let data = { groups: [], stubs: [] }, view = 'all', group = '', given = [], cameBy = false;
  let mine = remembered();

  // ---- what is picked --------------------------------------------------------------------------------------

  function remembered() {
    let was = null;
    try { was = JSON.parse(localStorage.getItem(PLACE)); } catch { /* the browser keeps nothing: the selection lives until the page is closed */ }
    const picked = Array.isArray(was?.picked) ? was.picked.filter(id => typeof id === 'string') : [];
    const notes = Object.entries(was?.notes && typeof was.notes === 'object' ? was.notes : {}).filter(([, text]) => typeof text === 'string');
    return { picked: [...new Set(picked)], notes: new Map(notes) };
  }
  function keep() {
    try { localStorage.setItem(PLACE, JSON.stringify({ picked: mine.picked, notes: Object.fromEntries(mine.notes) })); } catch { /* as above */ }
    marks();
  }
  const known = ids => ids.map(id => sheets.byId(data, id)).filter(Boolean);
  const isPicked = id => mine.picked.includes(id);
  function pick(id, on = !isPicked(id)) {
    mine.picked = on ? [...mine.picked.filter(one => one !== id), id] : mine.picked.filter(one => one !== id);
    keep();
  }
  function note(id, text) {
    if (text.trim()) mine.notes.set(id, text); else mine.notes.delete(id);
    keep();
  }

  // Everything on the page that speaks of the selection; the cards themselves stay the same nodes.
  function marks() {
    document.querySelectorAll('[data-pick]').forEach(button => {
      const on = isPicked(button.dataset.pick);
      button.setAttribute('aria-pressed', String(on));
      button.textContent = on ? 'В подборке' : 'В подборку';
      button.closest('.st-card')?.classList.toggle('is-picked', on);
    });
    document.querySelectorAll('[data-note-of]').forEach(box => { box.hidden = !isPicked(box.dataset.noteOf); });
    const n = known(mine.picked).length;
    document.querySelectorAll('[data-picked]').forEach(node => { node.textContent = String(n); });
    tray.hidden = !n;
    tray.classList.toggle('is-mine', view === 'mine');
    trayGo.textContent = view === 'mine' ? 'К отправке' : 'Открыть';
    trayText.textContent = `В подборке ${tools(n)}`;
    if (view === 'mine') message();
  }
  const picker = (stub, style = '') => el.action({ class: `st-pick ${style}`, 'data-pick': stub.id, 'aria-label': `В подборку: ${stub.title}`, on: { click: () => pick(stub.id) } });
  const noteBox = (stub, rows = 2) => {
    const text = el('textarea', { rows, placeholder: 'Какие файлы открывать, что получать, чего не хватает сейчас', on: { input: () => note(stub.id, text.value) } });
    text.value = mine.notes.get(stub.id) || '';
    return el('label', { class: 'st-note', 'data-note-of': stub.id }, el('span', {}, 'Как было бы удобно вам'), text);
  };

  // ---- the words the selection turns into -------------------------------------------------------------------

  const linkTo = id => `${HERE}#${id}`;
  const linkToPicks = ids => `${HERE}#picks=${ids.join(',')}`;
  const quoted = text => text.trim().split(/\r?\n/).map(line => `   > ${line}`).join('\n');

  function letter() {
    const list = known(mine.picked);
    return { title: `Мне нужны будущие инструменты: ${list.length}`,
      body: ['Из списка будущих инструментов BuildBible мне нужны эти:', '',
        ...list.map((stub, i) => [`${i + 1}. [${stub.title}](${linkTo(stub.id)})`, mine.notes.get(stub.id) ? quoted(mine.notes.get(stub.id)) : ''].filter(Boolean).join('\n')),
        '', `Подборка целиком: ${linkToPicks(list.map(stub => stub.id))}`].join('\n') };
  }
  const discussion = (title, body) => `${data.repository}/discussions/new?${new URLSearchParams({ category: 'general', title, body })}`;

  // Two agents of two people must not make the same thing: the errand says who has it, or how to take it.
  function taken(stub) {
    const one = work.of(stub);
    if (one && !one.quiet) return [`Внимание, это уже делают. ${work.state(one)}: ${one.page}. До начала прочитай заявку, расскажи мне о ней и предложи договориться с автором.`];
    return [`До начала посмотри, не взял ли его кто-то ещё: ${data.repository}/issues`,
      `Свободно — предложи мне занять дело, чтобы другие его не начали: ${work.taking(stub, one)}`, 'Отправляю заявку я сам или ты, но только после моего «да». Закончили или передумали — заявку надо закрыть.'];
  }

  function errand(stub) {
    const lines = (title, items) => [`${title}:`, ...items.map(item => `- ${item}`), ''], wish = mine.notes.get(stub.id);
    return [`Сделай для BuildBible инструмент «${stub.title}».`, '', stub.about, '', `Что есть сейчас: ${stub.exists}`, '',
      'Как он должен работать:', ...stub.steps.map((step, i) => `${i + 1}. ${step}`), '',
      ...lines('Что на экране', stub.zones.map(zone => `${zone.label}: ${zone.note}`)),
      ...lines('Вход', stub.inputs), ...lines('Выход', stub.outputs), ...lines('Что умеет агент', stub.agent),
      ...(sheets.pictures(stub).length ? lines('Как это может выглядеть', sheets.pictures(stub).map(picture => `${HERE}pictures/${picture.file} (${picture.caption})`)) : []),
      ...(wish ? ['Чего хочу я:', wish.trim(), ''] : []),
      `Как устроен инструмент и как его проверить: ${data.repository}/blob/HEAD/docs/MAKE_A_TOOL.md`,
      `Правила участия: ${data.repository}/blob/HEAD/CONTRIBUTING.md`,
      ...taken(stub)].join('\n');
  }

  async function copy(text) {
    try { await navigator.clipboard.writeText(text); return true; } catch { /* a page without rights to the clipboard: the old way */ }
    const field = el('textarea', { class: 'st-off', 'aria-hidden': 'true' }), place = document.querySelector('dialog[open]') || document.body, was = document.activeElement;
    field.value = text;
    place.append(field);
    field.select();
    const done = document.execCommand('copy');
    field.remove();
    was?.focus();
    return done;
  }
  // The button itself says what came of it.
  const copier = (title, text, what) => {
    const button = el.action({ class: 'secondary', title: what, on: { click: async () => {
      const done = await copy(text());
      button.textContent = done ? 'Скопировано' : 'Не получилось скопировать';
      clearTimeout(button.back);
      button.back = setTimeout(() => { button.textContent = title; }, 1800);
    } } }, title);
    button.setAttribute('aria-live', 'polite');
    return button;
  };

  // ---- the shelf --------------------------------------------------------------------------------------------

  const find = el.search({ placeholder: 'Название или дело', 'aria-label': 'Найти инструмент', on: { input: () => { if (view !== 'all') turn('all'); paint(); } } });
  const views = el('div', { class: 'wz-seg st-views', role: 'group', 'aria-label': 'Что показать' },
    el.action({ 'data-view': 'all', on: { click: () => turn('all') } }, 'Все ', el('b', { id: 'st-all' })),
    el.action({ 'data-view': 'mine', on: { click: () => turn('mine') } }, 'Моя подборка ', el('b', { 'data-picked': '' }, '0')));
  const choice = el('select', { class: 'st-choice', 'aria-label': 'Раздел', on: { change: () => { group = choice.value; paint(); } } });
  const groups = el('nav', { class: 'st-groups', 'aria-label': 'Разделы' });
  const list = el('div', { class: 'st-list' }), board = work.place('board', '', 'section');
  const body = el('div', { class: 'st-split' });
  const trayText = el('span', { role: 'status' });
  // In a narrow window the words to send lie under the whole selection: the same button leads down to them.
  const trayGo = el.action({ class: 'primary', on: { click: () => {
    if (view === 'mine') { const send = list.querySelector('.st-send'); send.scrollIntoView(); send.querySelector('.is-primary').focus({ preventScroll: true }); return; }
    turn('mine'); scrollTo({ top: 0 });
  } } });
  const tray = el('div', { class: 'st-tray', hidden: true }, trayText, trayGo);

  const card = stub => el('li', { class: 'st-card' },
    el.action({ class: 'st-open', 'data-open': stub.id, on: { click: () => open(stub.id) } }, sheets.thumb(stub),
      el('span', { class: 'sb-ov-text' }, el('span', { class: 'sb-ov-title' }, stub.title), el('span', { class: 'sb-ov-about' }, stub.about))),
    el('div', { class: 'st-acts' }, work.place('line', stub.id), picker(stub), work.place('act', stub.id)));
  const drawnFirst = stubs => [...stubs.filter(s => sheets.pictures(s).length), ...stubs.filter(s => !sheets.pictures(s).length)];

  function paint() {
    const q = find.value.trim().toLowerCase();
    const hits = data.stubs.filter(stub => !q || [stub.title, stub.about, stub.group, ...stub.inputs, ...stub.outputs].join(' ').toLowerCase().includes(q));
    const parted = data.groups.map(name => [name, hits.filter(stub => stub.group === name)]).filter(([, found]) => found.length);
    if (group && !parted.some(([name]) => name === group)) group = '';
    const rows = [['', 'Все разделы', hits.length], ...parted.map(([name, found]) => [name, name, found.length])];
    groups.replaceChildren(...rows.map(([value, title, n]) => el.action({ 'aria-pressed': String(value === group), on: { click: ev => {
      const at = [...groups.children].indexOf(ev.currentTarget);
      group = value; paint(); groups.children[at]?.focus();   // the row is a new one, the hand is where it was
      if (body.getBoundingClientRect().top < 0) body.scrollIntoView();
    } } }, el('span', {}, title), el('span', { class: 'st-n' }, String(n)))));
    choice.replaceChildren(...rows.map(([value, title, n]) => el.option({ value }, `${title}: ${n}`)));
    choice.value = group;
    list.replaceChildren(...parted.filter(([name]) => !group || name === group).map(([name, found]) => el('section', {},
      el('h2', {}, name, el('span', { class: 'st-n' }, String(found.length))), el('ul', { class: 'st-cards' }, drawnFirst(found).map(card)))));
    if (!hits.length) list.replaceChildren(el('div', { class: 'st-nothing' }, el('p', {}, `По запросу «${find.value.trim()}» ничего нет.`),
      el('a', { class: 'st-link', href: `${data.repository}/issues/new?${new URLSearchParams({ template: 'tool.yml', title: find.value.trim() })}`, target: '_blank', rel: 'noopener' }, 'Предложить такой инструмент')));
    board.classList.toggle('is-away', !!(q || group));   // who looks for a thing looks at the things
    marks();
  }

  // ---- my selection and somebody's ----------------------------------------------------------------------------

  let message = () => {};

  function selection() {
    const chosen = known(mine.picked);
    if (!chosen.length) {
      message = () => {};
      return [el('div', { class: 'st-nothing' }, el('p', {}, 'Здесь пока пусто. Нажмите «В подборку» на карточке, и она появится тут.'),
        el.action({ class: 'primary', on: { click: () => turn('all') } }, 'Посмотреть карточки'))];
    }
    const go = el('a', { class: 'st-link is-primary', target: '_blank', rel: 'noopener' }, 'Открыть обсуждение на GitHub');
    const says = el('p', { class: 'cx-muted' }), text = el('pre', { tabindex: '0', 'aria-label': 'Текст сообщения' });
    go.addEventListener('click', () => { if (go.dataset.long) copy(letter().body); });
    message = () => {
      const { title, body: words } = letter(), whole = discussion(title, words), long = whole.length > LONGEST;
      go.href = long ? discussion(title, 'Вставьте сюда текст подборки: он уже скопирован.') : whole;
      go.toggleAttribute('data-long', long);
      if (long) go.dataset.long = '1';
      says.textContent = long ? 'Текст длинный, поэтому кнопка скопирует его, а вы вставите его на странице GitHub. Отправляете тоже вы, нужна учётная запись GitHub.'
        : 'Откроется страница GitHub с готовым текстом. Отправляете его вы, нужна учётная запись GitHub.';
      text.textContent = words;
    };
    const row = stub => {
      const item = el('li', { class: 'st-mine' }, el.action({ class: 'st-mine-pic', 'aria-label': `Открыть: ${stub.title}`, on: { click: () => open(stub.id) } }, sheets.thumb(stub)),
        el('div', { class: 'st-mine-text' }, el('h2', {}, stub.title), el('p', { class: 'cx-muted' }, stub.group), noteBox(stub)),
        el.action({ class: 'secondary st-away', 'aria-label': `Убрать из подборки: ${stub.title}`, on: { click: () => { const next = item.nextElementSibling || item.previousElementSibling; pick(stub.id, false); item.remove(); if (next) next.querySelector('.st-away').focus(); else turn('mine'); } } }, 'Убрать'));
      return item;
    };
    const clear = el.action({ class: 'secondary', on: { click: () => { const was = mine.picked; mine.picked = []; keep(); turn('mine');
      list.querySelector('.st-nothing')?.append(el.action({ class: 'secondary', on: { click: () => { mine.picked = was; keep(); turn('mine'); } } }, 'Вернуть как было')); } } }, 'Очистить');
    return [el('ul', { class: 'st-mines' }, chosen.map(row)), el('aside', { class: 'st-send', 'aria-label': 'Отправить подборку' },
      el('h2', {}, 'Отправить подборку'), says, el('div', { class: 'st-send-acts' }, go, copier('Скопировать текст', () => letter().body), copier('Скопировать ссылку', () => linkToPicks(known(mine.picked).map(s => s.id)))),
      el('details', {}, el('summary', {}, 'Что будет в сообщении'), text), clear)];
  }

  function shared() {
    const theirs = known(given), fresh = theirs.filter(stub => !isPicked(stub.id));
    const take = el.action({ class: 'primary', on: { click: () => { fresh.forEach(stub => pick(stub.id, true)); turn('mine'); } } }, 'Добавить всё в мою подборку');
    return [el('section', {}, el('div', { class: 'st-given' }, el('h2', {}, `Подборка по ссылке: ${tools(theirs.length)}`), fresh.length ? take : null, el.action({ class: 'secondary', on: { click: () => turn('all') } }, 'Показать все инструменты')),
      el('ul', { class: 'st-cards' }, theirs.map(card)))];
  }

  function turn(to) {
    if (view === 'given' && to !== 'given') history.replaceState(null, '', location.pathname + location.search);   // the address no longer says what is shown
    view = to;
    [...views.children].forEach(button => button.setAttribute('aria-pressed', String(button.dataset.view === view)));
    body.dataset.view = view;
    choice.hidden = view !== 'all';
    if (view === 'all') paint();
    else list.replaceChildren(...(view === 'mine' ? selection() : shared()));
    marks();
  }

  // ---- one tool ---------------------------------------------------------------------------------------------

  let dialog = null;

  // The neighbours are those that lie on the page now; a tool opened by a link has the whole list.
  function beside(id) {
    const shown = [...list.querySelectorAll('[data-open]')].map(node => node.dataset.open), ids = shown.includes(id) ? shown : data.stubs.map(stub => stub.id);
    const at = ids.indexOf(id);
    return [ids[at - 1], ids[at + 1]];
  }

  function sheet(stub) {
    const [before, after] = beside(stub.id);
    const step = (id, title) => el.action({ class: 'secondary', disabled: !id, on: { click: () => open(id) } }, title);
    const top = el('header', { class: 'st-sheet-top' }, el('div', {}, el('p', { class: 'cx-muted' }, `${stub.group}. ${sheets.kind(stub)}`), el('h2', { id: 'st-title', tabindex: '-1' }, stub.title)),
      el('div', { class: 'st-sheet-turn' }, step(before, 'Назад'), step(after, 'Дальше'), el.action({ class: 'secondary', on: { click: () => dialog.close() } }, 'Закрыть')));
    const own = el('footer', { class: 'st-own' }, el('div', { class: 'st-own-acts' }, picker(stub, 'is-large'), copier('Ссылка', () => linkTo(stub.id), 'Скопировать ссылку на этот инструмент'), copier('Задание агенту', () => errand(stub), 'Скопировать задание: агент сделает этот инструмент')), work.place('talk', stub.id), noteBox(stub));
    if (!dialog) {
      dialog = el('dialog', { class: 'st-sheet', 'aria-labelledby': 'st-title' });
      dialog.addEventListener('click', ev => { if (ev.target === dialog) dialog.close(); });
      dialog.addEventListener('close', ev => {
        if (ev.target !== dialog) return;
        const from = dialog.dataset.stub;
        dialog.remove(); dialog = null;
        if (sheets.byId(data, location.hash.slice(1))) { if (cameBy) history.back(); else history.replaceState(null, '', location.pathname + location.search); }
        cameBy = false;
        if (view === 'mine') turn('mine');   // a note or a mark may have changed on the sheet
        list.querySelector(`[data-open="${CSS.escape(from)}"]`)?.focus();
      });
      document.body.append(dialog);
    }
    dialog.dataset.stub = stub.id;
    dialog.replaceChildren(top, el('div', { class: 'st-sheet-body' }, sheets.sheet(stub, { data, outside: true, open })), own);
    marks();
    if (!dialog.open) dialog.showModal();
    dialog.querySelector('.st-sheet-body').scrollTop = 0;
    dialog.querySelector('#st-title').focus({ preventScroll: true });
  }

  function open(id) {
    if (dialog) history.replaceState(null, '', `#${id}`);
    else { history.pushState(null, '', `#${id}`); cameBy = true; }
    sheet(sheets.byId(data, id));
  }

  // What the address says: at the start, by the button «Back» and when it is changed by hand.
  function follow() {
    let said = location.hash.slice(1);
    try { said = decodeURIComponent(said); } catch { /* not ours: the page opens as it is */ }
    const stub = sheets.byId(data, said);
    if (stub) { if (dialog?.dataset.stub !== stub.id) sheet(stub); return; }
    if (dialog) { cameBy = false; dialog.close(); }
    if (said.startsWith('picks=')) { given = [...new Set(said.slice(6).split(','))]; turn(known(given).length ? 'given' : 'all'); }
  }

  sheets.load().then(read => {
    data = read;
    choice.replaceChildren();
    shelf.replaceChildren(el('div', { class: 'st-bar' }, find, views, choice), body, tray);
    body.append(groups, el('div', { class: 'st-main' }, board, list));
    work.begin(data, open);
    document.getElementById('st-all').textContent = String(data.stubs.length);
    turn('all');
    follow();
    addEventListener('popstate', follow);
    addEventListener('storage', ev => { if (ev.key !== PLACE) return; mine = remembered(); if (view === 'mine' && !dialog) turn('mine'); else marks(); });
  }).catch(trouble);
})();
