// The project's documents as a book (V-161): shelves on the left, the page in the middle, its contents on the right.
// The page is read, and edited in place: the whole of it or one section. A task, a decision and an idea show and edit
// their own place of the same files through BBBook.item(). A file of the project changes only on «Сохранить».
(function () {
  'use strict';

  const el = globalThis.BBControls.shell;
  const button = (label, cls, run, title) => el.action({ class: cls, title: title || null, on: { click: run } }, label);

  async function api(projectId, path, options) {
    const res = await fetch(`/api/connected/${encodeURIComponent(projectId)}${path}`, { headers: { 'Content-Type': 'application/json' }, ...options });
    const body = await res.json().catch(() => ({}));
    if (res.ok) return body;
    const detail = body.detail;
    const error = new Error(typeof detail === 'string' ? detail : (detail && detail.message) || 'Студия не ответила. Попробуйте ещё раз.');
    error.current = detail && detail.current;
    throw error;
  }
  const send = (projectId, method, path, body) => api(projectId, path, { method, body: JSON.stringify(body) });
  const ask = params => new URLSearchParams(params).toString();
  const words = (n, ...forms) => window.BBWords.plural(n, ...forms);
  const when = iso => { const d = new Date(iso); return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('ru-RU', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }); };
  const baseName = path => path.split('/').pop();
  const keep = { // what the browser remembers for him; a private window forgets
    get(key) { try { return JSON.parse(window.localStorage.getItem(key)); } catch (e) { return null; } },
    set(key, value) { try { value === null ? window.localStorage.removeItem(key) : window.localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* only this visit */ } },
  };
  const isText = path => /\.(md|markdown|rst|txt)$/i.test(path);
  /** The address of a page: a link sent to a phone or opened in a new tab leads to the same place of the same document. */
  const address = (projectId, source, path, anchor) => `/?${ask({ project: projectId, tab: 'docs', doc: path, ...(source === 'product' ? {} : { from: source }), ...(anchor ? { at: anchor } : {}) })}`;
  const image = (projectId, source) => path => `/api/connected/${encodeURIComponent(projectId)}/file?${ask({ root: source, path })}`;
  const viewer = (projectId, source, path) => window.BBViewer && window.BBViewer.open({ projectId, root: source, path }); // a file or a folder

  // ---- writing -----------------------------------------------------------------------------------------------

  function grow(area, least) {
    const fit = () => { area.style.height = 'auto'; area.style.height = `${Math.max(least, area.scrollHeight + 4)}px`; };
    area.addEventListener('input', fit);
    requestAnimationFrame(fit);
    return fit;
  }

  function wrap(area, before, after = before) {
    const { selectionStart: a, selectionEnd: b, value } = area;
    area.setRangeText(before + (value.slice(a, b) || 'текст') + after, a, b, 'select');
    area.setSelectionRange(a + before.length, area.selectionEnd - after.length);
    changed(area);
  }
  function prefix(area, mark) {
    const from = area.value.lastIndexOf('\n', area.selectionStart - 1) + 1;
    const to = area.value.indexOf('\n', area.selectionEnd);
    const end = to < 0 ? area.value.length : to;
    const lines = area.value.slice(from, end).split('\n');
    const on = lines.every(l => l.startsWith(mark));
    area.setRangeText(lines.map(l => (on ? l.slice(mark.length) : mark + l)).join('\n'), from, end, 'end');
    changed(area);
  }
  function changed(area) { area.focus(); area.dispatchEvent(new Event('input', { bubbles: true })); }

  function pencils(area) {
    const b = (label, title, run) => el.action({ class: 'bk-pencil', title, 'aria-label': title,
      on: { mousedown: ev => ev.preventDefault(), click: run } }, label);
    return el('div', { class: 'bk-pencils', role: 'toolbar', 'aria-label': 'Оформление текста' },
      b(el('b', {}, 'Ж'), 'Жирный', () => wrap(area, '**')), b(el('i', {}, 'К'), 'Курсив', () => wrap(area, '*')),
      b('Заголовок', 'Сделать строку заголовком', () => prefix(area, '## ')), b('Список', 'Сделать строки списком', () => prefix(area, '- ')),
      b('Галочки', 'Сделать строки списком дел', () => prefix(area, '- [ ] ')), b('Ссылка', 'Вставить ссылку', () => wrap(area, '[', '](адрес)')));
  }

  function savesByKeys(node, save, cancel) {
    node.addEventListener('keydown', ev => {
      if ((ev.ctrlKey || ev.metaKey) && (ev.code === 'KeyS' || ev.key === 'Enter')) { ev.preventDefault(); save(); }
      if (ev.key === 'Escape' && cancel) { ev.stopPropagation(); cancel(); }
    });
  }

  // One item of a list in words a person edits: without the list mark and the indent, which come back on saving.
  const INDENT = /^( {0,12})(?=\S)/;
  function openItem(block) {
    if (block.kind === 'item') {
      const lead = /^(\s*(?:[-*+]|\d+[.)])\s+(?:\[.\]\s+)?)/.exec(block.text)[1];
      const [first, ...rest] = block.text.slice(lead.length).split('\n');
      const deep = rest.map(l => (INDENT.exec(l) || [])[1]).filter(s => s && s.length).map(s => s.length);
      const pad = deep.length ? Math.min(...deep) : /\d/.test(lead) ? 3 : 2;
      const inner = [first, ...rest.map(l => l.replace(new RegExp(`^ {1,${pad}}`), ''))].join('\n');
      return { text: inner, pack: t => t.split('\n').map((l, n) => (n === 0 ? lead + l : l.trim() ? ' '.repeat(pad) + l : '')).join('\n') };
    }
    if (block.kind === 'section') {
      const head = /^(#{1,6})\s+(.*)/.exec(block.text);
      if (!head) return { text: block.text, pack: t => t }; // a heading underlined with ===, or one inside a quotation
      const [, marks, title] = head;
      const rest = block.text.split('\n').slice(1).join('\n').replace(/^\n+/, '');
      return { title, text: rest, pack: (t, name) => `${marks} ${name.trim()}${t.trim() ? `\n\n${t.replace(/\s+$/, '')}` : ''}` };
    }
    return { text: block.text, pack: t => t };
  }

  const SURE = 'Выбросить несохранённые правки?';
  const oneEnd = s => s.replace(/\r\n?/g, '\n');
  const touched = field => oneEnd(field.value) !== oneEnd(field.defaultValue); // the field was opened with defaultValue

  // The form of one block: a sentence, a section with its heading, or the cells of a table row.
  function blockEditor(projectId, block, { done, cancel }) {
    const parts = openItem(block), note = el('div', { class: 'bk-note', role: 'status' });
    let base = block, name = null, area = null, cells = null;
    const fields = [];
    if (block.kind === 'row') {
      cells = block.cells.map(c => {
        const field = el('textarea', { rows: 1, 'aria-label': c.name || 'Ячейка' });
        field.defaultValue = c.text;
        grow(field, 38);
        fields.push(el('label', { class: 'bk-field' }, el('span', {}, c.name || ' '), field));
        return field;
      });
    } else {
      if (parts.title !== undefined) {
        name = el('input', { type: 'text', 'aria-label': 'Заголовок', maxlength: '300' });
        name.defaultValue = parts.title;
        fields.push(el('label', { class: 'bk-field' }, el('span', {}, 'Заголовок'), name));
      }
      area = el('textarea', { class: 'bk-area', rows: 6, 'aria-label': 'Текст' });
      area.defaultValue = parts.text;
      grow(area, 150);
      fields.push(pencils(area), area);
    }
    const body = () => (cells ? { cells: cells.map(c => c.value) } : { text: parts.pack(area.value, name ? name.value : '') });
    const dirty = () => (cells || [name, area]).some(f => f && touched(f));
    const leave = () => { if (!dirty() || window.confirm(SURE)) cancel(); };
    const save = button('Сохранить', 'primary', () => put());
    async function put() {
      const now = body();
      if (!dirty()) { cancel(); return; }
      if (name && !name.value.trim()) { window.BBControls.askFor(name, 'Впишите заголовок'); return; }
      save.disabled = true;
      try {
        done(await send(projectId, 'PUT', '/documents/block', { source: base.source, path: base.path, line: base.line, was: base.text, ...now }));
      } catch (e) {
        save.disabled = false;
        note.replaceChildren(el('p', { class: 'bk-bad' }, e.message));
        if (e.current) {
          note.append(el('pre', { class: 'bk-now' }, e.current.text), el('div', { class: 'bk-acts' },
            button('Записать мой текст', 'secondary', () => { base = { ...base, ...e.current }; put(); }),
            button('Оставить как в файле', 'secondary', () => done(e.current))));
        }
      }
    }
    const node = el('div', { class: 'bk-edit cx-composer' }, fields, note,
      el('div', { class: 'bk-acts' }, save, button('Отмена', 'secondary', leave), el('span', { class: 'cx-muted bk-where' }, `Запишется в ${block.path}`)));
    savesByKeys(node, put, leave);
    requestAnimationFrame(() => (area || cells[0]).focus({ preventScroll: true }));
    return { node, dirty, text: () => body().text };
  }

  // ---- an item of a list, anywhere on the project page -------------------------------------------------------

  function cardText(block) {
    if (block.kind === 'row') return { cells: block.cells.filter(c => c.text) };
    const parts = openItem(block);
    let title = parts.title, text = parts.text;
    if (title === undefined) {
      const bold = /^\*\*([\s\S]+?)\*\*[ .:—-]*/.exec(text);
      if (bold) { title = bold[1]; text = text.slice(bold[0].length); }
    }
    return { title: title === undefined ? null : title, text };
  }

  // spec: { projectId, of, id, title, text } — of: task | decision | idea | question; title/text stand until the file
  // is read, and stay when it cannot be. own: the owner's own record, saved by its id. saved(): the lists are read anew.
  function item(spec) {
    const view = el('div', { class: 'bk-item' });
    const acts = [];
    let block = null;
    const heading = (title, extra) => el('h4', { class: 'pj-detail-title' }, title || extra);
    const md = text => window.BBMarkdown.render(text, { path: block && block.path, lines: false, image: block && image(spec.projectId, block.source),
      open: (path, anchor) => open(spec.projectId, block.source, path, { anchor }) }).node;
    const plain = s => md(s).textContent.trim();

    function paint() {
      if (!block) {
        view.replaceChildren(heading(spec.title), spec.text ? el('div', { class: 'md' }, el('p', {}, spec.text)) : '');
        return;
      }
      const parts = cardText(block);
      if (parts.cells) {
        const named = parts.cells.find(c => spec.title && (plain(c.text).startsWith(spec.title.replace(/…$/, '')))) || null;
        view.replaceChildren(heading(named ? plain(named.text) : spec.title), el('dl', { class: 'bk-cells' },
          parts.cells.filter(c => c !== named).map(c => [el('dt', {}, c.name || ' '), el('dd', {}, md(c.text))])));
      } else {
        view.replaceChildren(heading(parts.title === null ? null : plain(parts.title), parts.title === null ? spec.title : ''), parts.text.trim() ? md(parts.text) : '');
        if (parts.title === null) view.replaceChildren(md(parts.text)); // a plain sentence is its own title
      }
    }
    function edit() {
      if (spec.own) { view.replaceChildren(ownEditor(spec, () => { paint(); lock(false); })); lock(true); return; }
      if (!block) return;
      lock(true);
      view.replaceChildren(blockEditor(spec.projectId, block, {
        done: now => { block = now; paint(); lock(false); if (spec.saved) spec.saved(now); },
        cancel: () => { paint(); lock(false); } }).node);
    }
    const lock = on => acts.forEach(b => { b.disabled = on; });
    const editButton = button('Править', 'secondary', edit, 'Исправить текст прямо здесь');
    const openButton = button('Открыть в документе', 'secondary', () => block && open(spec.projectId, block.source, block.path, { line: block.line }), 'Это место в книге документов');
    if (spec.own) acts.push(editButton); else { acts.push(editButton, openButton); lock(true); }
    paint();
    if (!spec.own) {
      api(spec.projectId, `/documents/block?${ask({ of: spec.of, id: spec.id })}`).then(b => {
        block = b;
        openButton.disabled = false;
        editButton.disabled = !b.editable;
        if (!b.editable) editButton.title = b.why;
        if (!view.querySelector('.bk-edit')) paint();
      }).catch(e => { editButton.title = openButton.title = e.message; });
    }
    return { node: view, acts, edit };
  }

  function ownEditor(spec, back) {
    const area = el('textarea', { class: 'bk-area', rows: 5, maxlength: '20000', 'aria-label': 'Текст' });
    area.defaultValue = spec.full || [spec.title, spec.text].filter(Boolean).join('\n\n');
    grow(area, 120);
    const note = el('p', { class: 'bk-bad', role: 'status', hidden: true });
    const save = button('Сохранить', 'primary', put);
    async function put() {
      if (!area.value.trim()) { window.BBControls.askFor(area, 'Запись пустая: напишите текст'); return; }
      save.disabled = true;
      try { await send(spec.projectId, 'PUT', '/lists/records', { item: spec.id, text: area.value }); if (spec.saved) spec.saved(); back(); }
      catch (e) { save.disabled = false; note.hidden = false; note.textContent = e.message; }
    }
    const leave = () => { if (!touched(area) || window.confirm(SURE)) back(); };
    const node = el('div', { class: 'bk-edit cx-composer' }, area, note, el('div', { class: 'bk-acts' }, save, button('Отмена', 'secondary', leave)));
    savesByKeys(node, put, leave);
    requestAnimationFrame(() => area.focus({ preventScroll: true }));
    return node;
  }

  // ---- the book ----------------------------------------------------------------------------------------------

  const books = {}; // project id → its book: the page a person reads survives a redraw of the project page
  let leave = () => {}; // connected.js: show the «Документы» tab

  function open(projectId, source, path, at) {
    if (!isText(path)) { viewer(projectId, source, path); return; }
    leave(projectId);
    panel(projectId).openPage(source, path, at);
  }

  function panel(projectId) {
    return books[projectId] || (books[projectId] = makeBook(projectId));
  }

  function makeBook(projectId) {
    const PLACE = `bb.book.${projectId}`, DRAFT = (s, p) => `bb.book.draft.${projectId}.${s}.${p}`;
    let lib = null, page = null, mode = 'read', editor = null, loading = 0, searching = 0;
    const opened = new Set(keep.get(`${PLACE}.shelves`) || []);
    let shown = keep.get(`${PLACE}.list`) === 'recent' ? 'recent' : 'all';
    const find = el.search({ class: 'bk-find', placeholder: 'Найти в документах', 'aria-label': 'Найти в документах', maxlength: '200' });
    const pick = el('div', { class: 'bk-seg', role: 'group', 'aria-label': 'Какие документы показать' }, [['all', 'По полкам'], ['recent', 'Недавние']].map(([id, label]) =>
      button(label, 'bk-seg-b', () => { shown = id; keep.set(`${PLACE}.list`, id); find.value = ''; searching++; paintShelves(); if (id === 'recent') shelves.scrollTop = 0; }, id === 'all' ? 'Все документы проекта по папкам' : 'Что вы открывали и что изменилось в проекте')));
    const shelves = el('nav', { class: 'bk-shelves', 'aria-label': 'Документы проекта' });
    const side = el('aside', { class: 'bk-side' }, el('div', { class: 'bk-side-top' }, find,
      button('Новый документ', 'secondary', () => newPage(), 'Создать документ в папке проекта'), pick), shelves);
    const sheet = el('article', { class: 'bk-sheet' });
    const contents = el('nav', { class: 'bk-contents', 'aria-label': 'Содержание страницы' });
    const toShelves = button('Документы', 'secondary bk-to-shelves', () => root.classList.add('is-shelves'), 'Все документы проекта');
    // The way back and the contents stay on the screen while a long page is read: in the head of the page, and on a phone,
    // where the head takes half of the screen, in a bar of their own (book.css shows one of the two).
    const backs = [0, 1].map(() => button('', 'secondary bk-back', () => window.history.back())), tocs = [0, 1].map(() => window.BBMarkdown.folding());
    const bar = el('div', { class: 'bk-bar' }, toShelves, backs[0], tocs[0].node);
    const root = el('div', { class: 'bk is-shelves' }, side, el('div', { class: 'bk-main' }, bar, sheet), contents);
    // What stays on top of the page covers this much of it: a place opened by a link stands right under it.
    const cover = () => [bar, sheet.querySelector('.bk-head')].filter(n => n && n.getClientRects().length && getComputedStyle(n).position === 'sticky');
    const measure = () => root.style.setProperty('--md-under', `${Math.max(0, ...cover().map(n => Math.round(n.offsetHeight))) + 14}px`);
    const covers = new ResizeObserver(measure);

    // ---- shelves and search

    const same = (a, b) => a && b && a.source === b.source && a.path === b.path;
    function row(doc, note) {
      return el.action({ class: `bk-doc${same(doc, page) ? ' is-open' : ''}`, title: doc.path, 'aria-current': same(doc, page) ? 'page' : null,
        on: { click: () => openPage(doc.source, doc.path) } },
      el('span', { class: 'bk-doc-t' }, doc.title), el('span', { class: 'bk-doc-p' }, doc.role ? el('b', {}, doc.role) : null, doc.role ? ' ' : null, note || baseName(doc.path)));
    }
    // Two short lists: what he has read and what has been written lately.
    const wasOpen = () => (keep.get(`${PLACE}.read`) || []).filter(d => d && d.path);
    function remember() { keep.set(`${PLACE}.read`, [{ source: page.source, path: page.path, title: page.title }, ...wasOpen().filter(d => !same(d, page))].slice(0, 12)); }
    function paintRecent() {
      const all = lib.shelves.flatMap(s => s.docs), now = d => all.find(x => same(x, d));
      const read = wasOpen().map(now).filter(Boolean).slice(0, 8);
      const fresh = (lib.recent || []).map(r => [now(r), r.changed_at]).filter(r => r[0]);
      const part = (title, rows) => (rows.length ? el('section', { class: 'bk-part' }, el('h4', {}, title), rows) : null);
      shelves.replaceChildren(...[part('Вы открывали', read.map(d => row(d))), part('Изменились', fresh.map(([d, at]) => row(d, when(at))))].filter(Boolean));
      if (!shelves.childElementCount) shelves.append(el('p', { class: 'cx-muted' }, 'Здесь будут документы, которые вы открывали.'));
    }
    function showOpen() {
      const now = shelves.querySelector('.bk-shelf .is-open');
      if (now) shelves.scrollTop += now.getBoundingClientRect().top - shelves.getBoundingClientRect().top - shelves.clientHeight / 3;
    }
    function paintShelves() {
      pick.querySelectorAll('button').forEach((b, n) => b.setAttribute('aria-pressed', String(shown === ['all', 'recent'][n])));
      if (!lib) return;
      if (shown === 'recent' && lib.total) { paintRecent(); return; }
      if (!lib.total) { shelves.replaceChildren(el('p', { class: 'cx-muted' }, 'В папке проекта пока нет текстовых документов.')); return; }
      shelves.replaceChildren(...lib.shelves.map((s, n) => {
        const on = opened.has(s.id) || s.docs.some(d => same(d, page)) || (n === 0 && !opened.has(`-${s.id}`));
        const box = el('details', { class: 'bk-shelf', open: on }, el('summary', { title: s.path || null }, el('span', {}, s.title), el('span', { class: 'bk-n' }, String(s.docs.length))));
        const below = d => (s.path && d.path.startsWith(`${s.path}/`) ? d.path.slice(s.path.length + 1) : ['archive', 'agents'].includes(s.path) ? d.path : baseName(d.path));
        // A shelf is filled when it is opened: a project may keep a thousand documents.
        const fill = () => { if (box.open && box.children.length === 1) box.append(...s.docs.map(d => row(d, below(d)))); };
        fill();
        box.addEventListener('toggle', () => {
          fill();
          opened[box.open ? 'add' : 'delete'](s.id);
          opened[box.open ? 'delete' : 'add'](`-${s.id}`);
          keep.set(`${PLACE}.shelves`, [...opened].slice(-80));
        });
        return box;
      }));
      showOpen();
    }
    let pause = null;
    find.addEventListener('input', () => { clearTimeout(pause); pause = setTimeout(look, 220); });
    async function look() {
      const q = find.value.trim(), turn = ++searching;
      if (q.length < 2) { paintShelves(); return; }
      try {
        const got = await api(projectId, `/documents/search?${ask({ q })}`);
        if (turn !== searching) return;
        root.classList.add('is-shelves');
        shelves.replaceChildren(el('p', { class: 'cx-muted' }, got.total ? `Нашлось: ${got.total} ${words(got.total, 'документ', 'документа', 'документов')}` : 'Ничего не нашлось.'),
          ...got.found.map(f => el('div', { class: 'bk-found' }, row(f, f.path), f.hits.map(h => el.action({ class: 'bk-hit',
            on: { click: () => openPage(f.source, f.path, { line: h.line }) } }, h.text)))));
      } catch (e) { if (turn === searching) shelves.replaceChildren(el('p', { class: 'bk-bad' }, e.message)); }
    }

    async function readShelves() {
      try { lib = await api(projectId, '/documents'); } catch (e) { shelves.replaceChildren(el('p', { class: 'bk-bad' }, e.message)); return; }
      known = new Set(lib.shelves.flatMap(s => s.docs).filter(d => d.source === 'product').map(d => d.path));
      if (!find.value.trim()) paintShelves();
    }
    let known = new Set();

    // ---- the page

    // Leaving an unsaved text: it stays in this browser and is offered when the page is opened again. It remembers the
    // version of the file it was begun from: when the file has changed since, saving asks which text to keep.
    // editor: { text(), base(), dirty() } — of the whole page or of one section; both leave the text of the whole page.
    const dirty = () => !!(editor && page && editor.dirty());
    function stash() { if (editor && page) keep.set(DRAFT(page.source, page.path), dirty() ? { text: editor.text(), sha: editor.base() } : null); }
    function draftOf() {
      const draft = page && keep.get(DRAFT(page.source, page.path));
      return draft && draft.text !== page.text ? draft : null;
    }

    async function openPage(source, path, at = {}) {
      stash();
      const turn = ++loading, step = window.history.state;
      // A document chosen from the list begins a new way: «Назад» there would lead somewhere he does not expect.
      if (step && step.bbDoc && !(step.bbDoc.project === projectId && same(step.bbDoc, { source, path }))) window.history.replaceState({ ...step, bbDoc: null, bbFrom: null }, '');
      if (!page || page.path !== path || page.source !== source) sheet.replaceChildren(el('p', { class: 'cx-muted' }, 'Открываю…'));
      root.classList.remove('is-shelves');
      try {
        const got = await api(projectId, `/documents/page?${ask({ source, path })}`);
        if (turn !== loading) return;
        stash(); // what he has typed while the answer was on its way
        page = got;
        mode = 'read';
        editor = null;
        keep.set(PLACE, { source: got.source, path: got.path });
        remember();
        paintPage();
        if (!find.value.trim()) paintShelves(); else shelves.querySelectorAll('.bk-doc').forEach(b => b.classList.toggle('is-open', b.title === got.path));
        if (at.edit) edit();
        else if (root.getClientRects().length) arrive(at);
        else waiting = at; // read before the page of the project is drawn: start() goes to the place
        return true;
      } catch (e) {
        if (turn !== loading) return;
        stash();
        page = editor = null;
        paintBar();
        paintContents();
        sheet.replaceChildren(el('header', { class: 'bk-head' }, el('div', { class: 'bk-head-t' }, backs[1], el('span', { class: 'bk-path' }, path))), el('p', { class: 'bk-bad' }, e.message));
      }
      return false;
    }

    function scroller() {
      let box = root.parentElement;
      while (box && !(box.scrollHeight > box.clientHeight && /auto|scroll/.test(getComputedStyle(box).overflowY))) box = box.parentElement;
      return box || document.scrollingElement;
    }
    let waiting = null;
    function arrive(at) {
      waiting = null;
      measure();
      const left = at.back && window.BBMarkdown.lineOf(sheet, at.back);
      if (at.line) window.BBMarkdown.reveal(sheet, at.line);
      else if (at.anchor) { if (!window.BBMarkdown.jump(sheet.querySelector('.md') || sheet, at.anchor)) lost(at.anchor); }
      else if (left) scroller().scrollBy({ top: left.getBoundingClientRect().top - (at.shift || 0), behavior: 'instant' }); // exactly as it stood
      else if (root.getBoundingClientRect().top < 0) root.scrollIntoView({ block: 'start' });
    }

    // A link leads on, «Назад» leads back to the line he was reading: the button here and the one of the browser or the
    // phone are the same step.
    function follow(source, path, anchor) {
      if (!isText(path)) { viewer(projectId, source, path); return; }
      if (page) {
        const under = Math.max(0, ...cover().map(n => n.getBoundingClientRect().bottom));
        const top = [...sheet.querySelectorAll('.md [data-line]')].find(n => n.getBoundingClientRect().bottom > under + 8);
        const step = to => ({ bbDoc: { project: projectId, ...to } });
        window.history.replaceState({ ...window.history.state, ...step({ source: page.source, path: page.path, back: top ? Number(top.dataset.line) : 1, shift: top ? Math.round(top.getBoundingClientRect().top) : 0 }) }, '');
        window.history.pushState({ ...step({ source, path, anchor }), bbFrom: page.title }, '');
      }
      openPage(source, path, { anchor });
    }
    function paintBar() {
      const was = window.history.state, from = was && was.bbFrom && was.bbDoc && was.bbDoc.project === projectId ? was.bbFrom : '';
      backs.forEach((b, n) => {
        b.hidden = !from;
        b.title = `Назад: ${from}`;
        b.setAttribute('aria-label', b.title);
        b.replaceChildren(el('span', { 'aria-hidden': 'true' }, '←'), el('span', { class: 'bk-back-t' }, n ? from : 'Назад')); // a phone has no room for the name
      });
    }
    function lost(anchor) {
      let name = anchor;
      try { name = decodeURIComponent(anchor); } catch (e) { /* as written */ }
      const said = el('p', { class: 'bk-warn', role: 'status' }, `Ссылка вела к месту «${name}», но в этом документе его нет.`);
      sheet.querySelectorAll('.bk-lost').forEach(n => n.remove());
      said.classList.add('bk-lost');
      sheet.querySelector('.bk-head').after(said);
      said.scrollIntoView({ block: 'center' });
    }

    // He comes back to the book: a page changed meanwhile (a task ticked, an agent at work) shows its present text.
    async function refreshPage() {
      if (!page || editor || mode !== 'read') return;
      const { source, path, sha256 } = page, turn = loading;
      try {
        const got = await api(projectId, `/documents/page?${ask({ source, path })}`);
        if (turn !== loading || editor || mode !== 'read' || got.sha256 === sha256) return;
        page = got;
        paintPage();
      } catch (e) { /* the page stands as it was read */ }
    }

    const draw = text => window.BBMarkdown.render(text, { path: page.path, known: p => page.source === 'product' && known.has(p), image: image(projectId, page.source),
      open: (path, anchor) => follow(page.source, path, anchor), href: (path, anchor) => (isText(path) ? address(projectId, page.source, path, anchor) : null), lost,
      section: page.editable && mode === 'read' && !draftOf() ? head => (/^#{1,6}\s+\S/.test(page.text.split('\n')[head.line - 1] || '')
        ? button('Править', 'bk-pen', () => editSection(head), 'Править этот раздел') : null) : null });

    function head() {
      const reading = mode === 'read';
      const doc = lib && lib.shelves.flatMap(s => s.docs).find(d => same(d, page));
      return el('header', { class: 'bk-head' },
        el('div', { class: 'bk-head-t' }, backs[1], el('span', { class: 'bk-path', title: page.path }, page.path), doc && doc.role ? el('span', { class: 'bk-role' }, doc.role) : null,
          el('span', { class: 'cx-muted' }, `изменён ${when(page.changed_at)}`)),
        el('div', { class: 'bk-acts' }, tocs[1].node,
          reading ? button('Править', 'primary', () => { stash(); edit(draftOf()); }) : null, // of an open section: its text goes on in the page
          reading ? button('История', 'secondary', showHistory, 'Прежние версии этого документа') : null,
          mode === 'history' ? button('Вернуться к чтению', 'secondary', () => { mode = 'read'; paintPage(); }) : null));
    }
    function warnings() {
      const draft = draftOf();
      return [
        page.why ? el('p', { class: 'bk-warn' }, page.why + '.') : null,
        page.made ? el('p', { class: 'bk-warn' }, 'Этот файл собирает программа: ваша правка пропадёт при следующей сборке.') : null,
        draft ? el('div', { class: 'bk-warn' }, el('span', {}, draft.sha && draft.sha !== page.sha256
          ? 'Здесь остался ваш несохранённый текст, а сам документ с тех пор изменился. При сохранении вы решите, какой текст оставить.' : 'Здесь остался ваш несохранённый текст.'),
          button('Продолжить правку', 'secondary', () => edit(draft)), button('Выбросить', 'secondary', () => { if (!window.confirm(SURE)) return; keep.set(DRAFT(page.source, page.path), null); paintPage(); })) : null];
    }
    function paintPage() {
      mode = 'read';
      editor = null;
      const text = draw(page.text);
      sheet.replaceChildren(head(), ...warnings().filter(Boolean), page.text.trim() ? text.node : el('p', { class: 'cx-muted' }, 'Страница пустая.'));
      const edit = sheet.querySelector('.bk-head .primary');
      if (edit && !page.editable) { edit.disabled = true; edit.title = page.why; }
      paintBar();
      paintContents(text);
      covers.disconnect();
      [bar, sheet.querySelector('.bk-head')].forEach(n => covers.observe(n));
    }
    // Beside the page where there is room, under one button of the bar where there is none.
    function paintContents(text) {
      const rows = () => (text ? window.BBMarkdown.contents(text.heads) : []), side = rows();
      root.classList.toggle('no-contents', !side.length);
      contents.replaceChildren(...(side.length ? [el('h4', {}, 'На этой странице'), ...side] : []));
      tocs.forEach(t => t.fill(rows()));
    }

    function sectionOf(heading) {
      const lines = page.text.split('\n');
      let end = lines.length, code = false;
      for (let n = heading.line; n < lines.length; n++) {
        if (/^\s*(```|~~~)/.test(lines[n])) code = !code;
        const h = code ? null : /^(#{1,6})\s+\S/.exec(lines[n]);
        const under = code || !lines[n].trim() || !/^\w|^[а-яё«"(*_[]/i.test(lines[n]) ? null : /^(=|-)\1+\s*$/.exec(lines[n + 1] || ''); // a heading underlined
        const depth = h ? h[1].length : under ? (under[1] === '=' ? 1 : 2) : 9;
        if (depth <= heading.depth) { end = n; break; }
      }
      while (end > heading.line && !lines[end - 1].trim()) end--;
      return { source: page.source, path: page.path, line: heading.line, kind: 'section', text: lines.slice(heading.line - 1, end).join('\n') };
    }
    function editSection(heading) {
      const block = sectionOf(heading);
      const last = heading.line + block.text.split('\n').length - 1;
      const nodes = [...sheet.querySelectorAll('.md > [data-line]')].filter(n => Number(n.dataset.line) >= heading.line && Number(n.dataset.line) <= last);
      const was = page, turn = loading;
      const { node: form, ...own } = blockEditor(projectId, block, { cancel: () => { editor = null; stash0(); paintPage(); },
        done: now => { if (written(was, turn)) openPage(was.source, was.path, { line: now.line }); changedHere(projectId); } });
      const whole = page.text.split('\n'), base = page.sha256;
      editor = { dirty: own.dirty, base: () => base,
        text: () => [...whole.slice(0, heading.line - 1), ...own.text().split('\n'), ...whole.slice(last)].join('\n') };
      form.addEventListener('input', () => { clearTimeout(pausing); pausing = setTimeout(stash, 350); });
      nodes[0].before(form);
      nodes.forEach(n => n.remove());
      sheet.querySelectorAll('.bk-pen').forEach(b => b.remove()); // one place at a time
      form.scrollIntoView({ block: 'nearest' });
    }
    // A text is written into the file. He may have gone on meanwhile: then only its draft goes, and the page he is at stays.
    function written(was, turn) {
      clearTimeout(pausing);
      keep.set(DRAFT(was.source, was.path), null);
      if (page === was) editor = null;
      return page === was && turn === loading;
    }

    let pausing = null;
    const stash0 = () => { clearTimeout(pausing); keep.set(DRAFT(page.source, page.path), null); }; // saved or thrown away

    // The whole page: the text on the left, how it will look on the right where the width allows.
    function edit(draft) {
      mode = 'edit';
      const area = el('textarea', { class: 'bk-area bk-whole', 'aria-label': `Текст документа ${page.path}`, spellcheck: 'true' });
      area.value = draft && draft.text ? draft.text : page.text;
      const look = el('div', { class: 'bk-look' });
      const note = el('div', { class: 'bk-note', role: 'status' });
      const save = button('Сохранить', 'primary', put);
      const state = el('span', { class: 'cx-muted' }, '');
      let base = (draft && draft.sha) || page.sha256, timer = null;
      editor = { area, text: () => area.value, base: () => base, dirty: () => area.value !== page.text };
      const repaint = () => { look.replaceChildren(draw(area.value).node); save.disabled = !dirty(); state.textContent = dirty() ? 'Есть несохранённые правки' : ''; };
      area.addEventListener('input', () => { save.disabled = !dirty(); clearTimeout(timer); timer = setTimeout(() => { if (editor && editor.area === area) { repaint(); stash(); } }, 350); });
      area.addEventListener('scroll', () => { const far = area.scrollHeight - area.clientHeight; look.scrollTop = far > 0 ? (area.scrollTop / far) * (look.scrollHeight - look.clientHeight) : 0; });
      const cancel = () => {
        if (dirty() && !window.confirm(SURE)) return;
        clearTimeout(timer);
        keep.set(DRAFT(page.source, page.path), null);
        paintPage();
      };
      async function put() {
        if (!dirty()) return;
        const was = page, turn = loading;
        save.disabled = true;
        try {
          const saved = await send(projectId, 'PUT', '/documents/page', { source: page.source, path: page.path, text: area.value, base_sha256: base });
          clearTimeout(timer);
          if (written(was, turn)) { page = saved; paintPage(); }
          readShelves();
          changedHere(projectId);
        } catch (e) {
          save.disabled = false;
          note.replaceChildren(el('p', { class: 'bk-bad' }, e.message));
          if (e.current) {
            note.append(el('div', { class: 'bk-acts' },
              button('Записать мой текст', 'secondary', () => { base = e.current.sha256; put(); }, 'Текст, который сейчас в файле, останется в истории'),
              button('Взять текст из файла', 'secondary', () => { keep.set(DRAFT(page.source, page.path), null); page = e.current; paintPage(); }, 'Ваши правки пропадут')));
          }
        }
      }
      sheet.replaceChildren(head(), note, pencils(area), el('div', { class: 'bk-pair' }, area, look),
        el('div', { class: 'bk-acts bk-savebar' }, save, button('Отмена', 'secondary', cancel), state));
      paintContents();
      savesByKeys(sheet.querySelector('.bk-pair'), put, null);
      repaint();
      area.focus({ preventScroll: true });
      area.setSelectionRange(0, 0);
    }

    // ---- history

    async function showHistory() {
      stash();
      editor = null;
      mode = 'history';
      const list = el('ol', { class: 'bk-versions' }, el('li', { class: 'cx-muted' }, 'Читаю историю…'));
      const shown = el('div', { class: 'bk-past' });
      sheet.replaceChildren(head(), el('div', { class: 'bk-history' }, list, shown));
      paintContents();
      const { source, path } = page;
      const pick = async (v, node) => {
        list.querySelectorAll('button').forEach(b => b.classList.toggle('is-open', b === node));
        try {
          const past = await api(projectId, `/documents/version?${ask({ source, path, version: v.id })}`);
          const whole = el('div', { hidden: true }, draw(past.text).node);
          const diff = past.changes.length ? el('div', { class: 'bk-diff' }, past.changes.map(l => (l.startsWith('@@') ? el('div', { class: 'bk-diff-gap' }, '…')
            : el('div', { class: l[0] === '+' ? 'is-new' : l[0] === '-' ? 'is-old' : null }, l.slice(1) || ' '))), past.cut ? el('p', { class: 'cx-muted' }, 'Показано начало: отличий больше.') : null)
            : el('p', { class: 'cx-muted' }, 'С тех пор документ не менялся.');
          const turn = button('Текст целиком', 'secondary', () => { whole.hidden = !whole.hidden; diff.hidden = !whole.hidden; turn.textContent = whole.hidden ? 'Текст целиком' : 'Что изменилось'; });
          shown.replaceChildren(el('div', { class: 'bk-acts' }, el('b', {}, 'Что изменилось с тех пор'), turn,
            page.editable && past.changes.length ? button('Вернуть этот текст', 'secondary', () => { if (!draftOf() || window.confirm('Здесь остался ваш несохранённый текст. Заменить его этой версией?')) edit({ text: past.text }); }, 'Откроется в правке; запишется, когда вы нажмёте «Сохранить»') : null), diff, whole);
        } catch (e) { shown.replaceChildren(el('p', { class: 'bk-bad' }, e.message)); }
      };
      try {
        const got = await api(projectId, `/documents/history?${ask({ source, path })}`);
        const all = [...got.kept, ...got.commits].sort((a, b) => b.at.localeCompare(a.at));
        if (mode !== 'history') return;
        list.replaceChildren(...(all.length ? all.map(v => {
          const b = el.action({}, el('span', {}, v.what), el('span', { class: 'cx-muted' }, `${when(v.at)}, ${v.who}`));
          b.addEventListener('click', () => pick(v, b));
          return el('li', {}, b);
        }) : [el('li', { class: 'cx-muted' }, 'Прежних версий пока нет. Они появятся после первой правки.')]));
        const first = list.querySelector('button');
        if (first) first.click();
      } catch (e) { list.replaceChildren(el('li', { class: 'bk-bad' }, e.message)); }
    }

    // ---- a new document

    const LATIN = { а: 'a', б: 'b', в: 'v', г: 'g', д: 'd', е: 'e', ё: 'e', ж: 'zh', з: 'z', и: 'i', й: 'y', к: 'k', л: 'l', м: 'm', н: 'n', о: 'o', п: 'p', р: 'r', с: 's', т: 't', у: 'u', ф: 'f', х: 'h', ц: 'c', ч: 'ch', ш: 'sh', щ: 'sch', ъ: '', ы: 'y', ь: '', э: 'e', ю: 'yu', я: 'ya' };
    const fileOf = title => [...title.toLowerCase()].map(c => (c in LATIN ? LATIN[c] : c)).join('').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60);
    function newPage() {
      stash();
      const title = el('input', { type: 'text', maxlength: '200', placeholder: 'Например: Правила боя' });
      const name = el('input', { type: 'text', maxlength: '100' });
      const folders = (lib && lib.folders) || [''];
      const folder = el('select', {}, folders.map(f => el.option({ value: f }, f || 'Папка проекта')));
      const here = page && page.path.split('/').slice(0, -1).join('/');
      folder.value = folders.includes(here) ? here : folders.includes('docs') ? 'docs' : folders[0];
      let own = false;
      title.addEventListener('input', () => { if (!own) name.value = title.value.trim() ? `${fileOf(title.value) || 'document'}.md` : ''; });
      name.addEventListener('input', () => { own = true; });
      const note = el('p', { class: 'bk-bad', role: 'status', hidden: true });
      const make = button('Создать', 'primary', async () => {
        if (!title.value.trim()) { window.BBControls.askFor(title, 'Сначала дайте документу название'); return; }
        make.disabled = true;
        try {
          const made = await send(projectId, 'POST', '/documents/new', { folder: folder.value, name: name.value.trim() || 'document.md', title: title.value });
          await readShelves();
          await openPage(made.source, made.path, { edit: true });
        } catch (e) { make.disabled = false; note.hidden = false; note.textContent = e.message; }
      });
      root.classList.remove('is-shelves');
      paintContents();
      const form = el('div', { class: 'bk-new' }, el('h3', {}, 'Новый документ'), el('label', { class: 'bk-field' }, el('span', {}, 'Название'), title),
        el('label', { class: 'bk-field' }, el('span', {}, 'Папка'), folder), el('label', { class: 'bk-field' }, el('span', {}, 'Имя файла'), name), note,
        el('div', { class: 'bk-acts' }, make, button('Отмена', 'secondary', () => (page ? paintPage() : root.classList.add('is-shelves')))));
      savesByKeys(form, () => make.click(), null);
      sheet.replaceChildren(form);
      title.focus();
    }

    // ---- opening

    let started = false;
    async function start() {
      if (started) {
        requestAnimationFrame(() => { // the page of the project is drawn anew: the list begins from its top again
          if (!root.getClientRects().length) return;
          if (!shelves.scrollTop) showOpen();
          if (page && waiting) arrive(waiting);
        });
        readShelves();
        await refreshPage();
        return;
      }
      started = true;
      sheet.replaceChildren(el('p', { class: 'cx-muted' }, 'Читаю документы проекта…'));
      await readShelves();
      if (page || loading || !lib) return;
      const last = keep.get(PLACE);
      const has = p => p && lib.shelves.some(s => s.docs.some(d => same(d, p)));
      const at = has(last) ? last : lib.start;
      if (at) { await openPage(at.source, at.path); if (!has(last)) root.classList.add('is-shelves'); }
      else sheet.replaceChildren(el('p', { class: 'cx-muted' }, 'Создайте первый документ кнопкой «Новый документ».'));
    }
    window.addEventListener('beforeunload', stash);
    return { node: root, start, openPage: (source, path, at) => { started = true; if (!lib) readShelves(); return openPage(source, path, at); } };
  }

  let changedHere = () => {}; // connected.js: the lists of the project may read differently now

  // «Назад» and «Вперёд» of the browser and of the phone, between the pages a link has led through.
  window.addEventListener('popstate', ev => {
    const to = ev.state && ev.state.bbDoc;
    if (to && to.project && to.path && window.BBViewer) window.BBViewer.close(); // or the page would turn unseen under the window of files
    if (to && to.project && to.path) open(to.project, to.source, to.path, { anchor: to.back ? '' : to.anchor, back: to.back, shift: to.shift });
  });
  // A Studio opened by the address of a page: the page is opened once, and a reload keeps the place he is in by then. Until it
  // has opened the address stays: signing in reloads the Studio (studio.js).
  try {
    const q = new URLSearchParams(window.location.search), doc = q.get('doc'), project = q.get('project');
    if (doc && project && isText(doc)) {
      panel(project).openPage(q.get('from') || 'product', doc, { anchor: q.get('at') || '' }).then(opened => {
        if (!opened) return;
        window.BBPlace.settle(project);
        ['project', 'tab', 'doc', 'from', 'at'].forEach(k => q.delete(k));
        window.history.replaceState(window.history.state, '', window.location.pathname + ([...q].length ? `?${q}` : ''));
      });
    }
  } catch (e) { /* no address to read */ }

  window.BBBook = { panel, open, item, address, bind: hooks => { leave = hooks.show; changedHere = hooks.changed; } };
})();
