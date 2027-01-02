// Tools and programs in the Studio's menu. Three different things, in the owner's words:
//   * a TOOL is a part of BuildBible itself, with a page of its own. It opens here, in the working area, and needs no server of its own;
//   * a tool of the owner that runs as a program of its own (he marks such an entry or one of its pages with ``tool``
//     in his registry) is shown here in a frame; when the program forbids that, a click opens it in its own tab;
//   * a PROGRAM (a 3D editor, an image generator …) opens separately: the menu «Программы» starts it and gives a
//     link to its own window. A program of one project is on that project's page, not in these menus.
// places() puts all tools of a project in order, by what they are for: the menu and the project's page show the same list.
// Switching views keeps edits. Editors that request release are unloaded on explicit close.
// Data is shown as text only (el(), textContent). A frame gets only an address from the owner's registry
// that points at this computer, or BuildBible's own tool page.
(function () {
  'use strict';

  const POLL_MS = 1000;
  const NAV_MS = 30000;
  const SLOW_S = 45;       // after this the wait is called long, but it goes on: a heavy tool may load for minutes
  const SLOW_PAGE_MS = 20000;
  const LOOPBACK = /^http:\/\/(127\.0\.0\.1|localhost|\[::1\])(:\d+)?(\/|$)/;
  const PAGE = /^\/static\/tools\/[a-z0-9-]+\/[a-z0-9._-]+\.html$/;
  const GROUPS_KEY = 'bb_nav_groups_v1';
  const frames = {};       // key -> iframe, kept while the page lives
  const groupOpen = (() => {
    try {
      const saved = JSON.parse(window.localStorage.getItem(GROUPS_KEY) || '{}');
      return saved && typeof saved === 'object' ? saved : {};
    } catch (e) { return {}; }
  })();    // which groups of the menu the owner folded
  const persistGroups = () => {
    try { window.localStorage.setItem(GROUPS_KEY, JSON.stringify(groupOpen)); } catch (e) { /* private mode */ }
  };
  let tools = [];          // every registered entry, as /api/services gives it
  let projects = [];       // connected projects: id, name; the menu of projects reads them (connected.js) and says so
  let active = null;       // { id, project, page, key }
  let turn = 0;            // a later open() cancels the waiting of an earlier one
  let back = null;         // what was shown before the tool
  let stubData = null;     // the stubs of future tools (stubs.js), once read
  let shops = [];          // workbenches a project ships in its own package (/api/workbench/tools)
  let ownerBinDialog = null, ownerBinFrame = null;
  const bars = {};         // key of a tool -> what its page said of the bar over it: { chip, kind, modes: [{ id, title }], active }
  const things = {};       // key of a tool -> the thing of the project it was opened for from its card
  const embeds = {};       // id of a running program -> does it let its page be shown inside the Studio; asked once per run

  const { shell: el, repaint } = globalThis.BBControls;

  async function api(path, options = {}) {
    const res = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : (res.statusText || 'Ошибка'));
    return body;
  }

  const hasPage = t => !!t && ((t.kind === 'page' && PAGE.test(t.open_url || '')) || (t.kind === 'service' && LOOPBACK.test(t.open_url || '')));
  const isRemote = () => document.documentElement.dataset.publicGateway === 'true'
    || document.documentElement.dataset.mobileDevice === 'true';
  const mountedUrl = t => /^\/apps\/(?:registered\/)?[a-z0-9][a-z0-9_-]{0,63}\/$/.test(t?.public_url || '') ? t.public_url : null;
  const projectFor = (t, project) => project || (t && t.per_project && (t.projects || []).length === 1 ? t.projects[0] : null);
  const keyOf = (id, project, t, page) => (t && t.per_project && project ? `${id}@${project}` : id) + (page ? `#${page}` : '');
  const query = project => (project ? `?project=${encodeURIComponent(project)}` : '');
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const byTitle = (a, b) => a.title.localeCompare(b.title, 'ru');
  const pageOf = (t, page) => (page && t ? (t.pages || []).find(p => p.id === page && LOOPBACK.test(p.url)) : null) || null;
  const projectName = id => (projects.find(p => p.id === id) || {}).name || id;
  window.addEventListener('message', ev => {
    if (ev.origin !== window.location.origin || ev.source !== ownerBinFrame?.contentWindow || ev.data?.type !== 'bb:close-owner-bin') return;
    ownerBinDialog?.close();
  });
  // Shown inside the Studio: the owner's tool that waits to be built in, a page of BuildBible, or the program of
  // one project opened from that project's page. Any other program opens separately.
  const showsInside = (t, page) => !!t && ((isRemote() && !!mountedUrl(t)) || t.kind === 'page'
    || t.per_project || (page ? !!(pageOf(t, page) || {}).tool || t.tool : t.tool));

  const hasScreen = w => !!w.ui_url?.match(/^\/api\/workbench\/ui\/[a-z0-9._-]+\//);
  function sectionOf(w, excluded) {
    if (w.project || w.problem || !hasScreen(w)) return [];
    const group = window.BBToolCards.sections?.find(items => items.some(([id]) => id === w.id));
    if (!group || excluded?.has(group[0][0])) return [];
    const entries = group.map(([id, title]) => ({
      id: 'shop:' + id, title, shop: shops.find(item => !item.project && !item.problem && item.id === id && !excluded?.has(id) && hasScreen(item)),
    }));
    return entries[0].shop && entries.some((entry, i) => i && entry.shop) ? entries.filter(entry => entry.shop) : [];
  }

  const replacement = id => shops.find(w => !w.project && w.ui_url && w.replaces_services?.includes(id));

  // The menu stands as it was last time until it is read, which takes seconds on a busy computer. The folders of the projects are not kept in the browser.
  const LAST_MENU = 'bb-menu-last';
  function standAsLast() {
    try {
      const last = JSON.parse(localStorage.getItem(LAST_MENU));
      if (Array.isArray(last?.tools) && Array.isArray(last.shops)) ({ tools, shops } = last);
    } catch (e) { /* private mode, or another version of the Studio has written it */ }
  }
  function keepMenu() {
    const kept = { tools: tools.map(({ missing, ...t }) => t), shops: shops.map(({ product, products, ...w }) => w) };
    try { localStorage.setItem(LAST_MENU, JSON.stringify(kept)); } catch (e) { /* private mode */ }
  }

  async function readTools() {
    const read = (url, take) => api(url).then(take, () => { /* the menu keeps what it had */ });  // together: none waits for another
    let services = tools;
    await Promise.all([
      read('/api/services', r => { services = r.services || []; }),
      read('/api/workbench/tools', r => { shops = r.tools || []; })]);
    // Shipped replacements own both the menu entry and links saved under the former service ID. Until both lists are here the old one
    // stands: painted in between, a tool would be seen twice, as the former service and as what replaced it.
    tools = services.filter(t => !replacement(t.id));
    keepMenu();
    paintNav();
    askEmbeds();
    return tools;
  }

  async function embedOf(id) {
    if (embeds[id]) return embeds[id];
    const said = await api(`/api/services/${encodeURIComponent(id)}/embed`).catch(() => null);
    if (said && said.known !== false) embeds[id] = said; // the program itself has answered; before that it is asked again
    return said || { embeddable: true }; // not known: try to show it
  }

  // Known before the click, a program that forbids being shown inside opens in its own tab at once, with one click.
  async function askEmbeds() {
    if (isRemote()) return;
    tools.filter(t => t.state !== 'running').forEach(t => { delete embeds[t.id]; });
    const ask = tools.filter(t => t.state === 'running' && t.kind === 'service' && hasPage(t) && !embeds[t.id] && ownTools(t).length);
    const said = await Promise.all(ask.map(t => embedOf(t.id)));
    if (said.some(e => !e.embeddable)) paintNav();
  }

  // One entry only: the answer does not wait for the addresses of the other programs.
  async function statusOf(id, project) {
    return api(`/api/services/${encodeURIComponent(id)}/status${query(project)}`);
  }

  // ---- the menus ---------------------------------------------------------------------------------------

  const view = () => document.getElementById('view-tool');
  const isShown = () => { const v = view(); return !!v && v.classList.contains('active'); };
  const isActive = (id, page) => !!active && isShown() && active.id === id && (active.page || null) === (page || null);

  // Long lists stay folded until the owner opens them, so the rest of the menu is not pushed out of sight;
  // a group that holds what is open now is shown open. With ``icon`` its name is a row like the others: it stands among them.
  function group(title, rows, hint, folded, icon) {
    if (!rows.length) return null;
    const open = title in groupOpen ? groupOpen[title] : (!folded || rows.some(r => r.classList.contains('active')));
    const box = el('details', { class: `nav-tgroup${icon ? ' is-row' : ''}`, open },
      Object.assign(el('summary', { title: hint || null }, icon ? window.BBIcons.icon(icon) : null, title, el('span', { class: 'nav-tgroup-n' }, String(rows.length))), { known: 'title' }), rows);
    box.addEventListener('toggle', () => { groupOpen[title] = box.open; persistGroups(); });
    Object.assign(box, { known: `group ${title}`, rows: true });
    return box;
  }

  function row(cls, data, state, title, hint, click, icon) {
    const node = el.action({ class: `nav-tool ${cls}`.trim(), ...data, 'data-state': state, title: hint, on: { click: () => node.act() } },
      icon ? window.BBIcons.icon(icon) : el('span', { class: 'nav-tool-dot', 'aria-hidden': 'true' }), el('span', { class: 'nav-project-name' }, title));
    Object.assign(node, { act: click, known: `${cls.replace(/\bactive\b/, '').trim()} ${JSON.stringify(data)}` });   // which row it is, whatever its look is now
    return node;
  }

  // ---- the tools of a project, by what they are for ------------------------------------------------------

  const outside = t => !isRemote() && t.state === 'running' && !!embeds[t.id] && !embeds[t.id].embeddable;

  /** Its group in the menu, the icon of its row (``badge``) and, for a program of the owner, of its card (``icon``). */
  function standing(tool) {
    const { group, icon } = window.BBToolCards.place(tool);
    return { group, badge: icon, icon: tool.id ? tool.icon : icon };
  }

  /** The owner's tools in one entry of his registry: the entry itself when he marked it, and its marked pages. */
  function ownTools(t) {
    if (t.kind === 'page' || t.per_project || !hasPage(t)) return [];
    const [name, ...rest] = t.title.split(' — ');
    const state = t.state === 'running' ? '' : t.state === 'starting' ? ' — запускается' : t.missing || !t.can_start ? ' — выключен' : ' — выключен: запустится сам';
    const one = (item, page, title, about) => ({ ...standing({ id: '', group: item.group || t.group, icon: item.icon }), id: page ? `${t.id}#${page}` : t.id, title, about, from: page ? t.title : '', state: t.state, instead: item.instead || [],
      data: page ? { 'data-tool': t.id, 'data-page': page } : { 'data-tool': t.id }, active: isActive(t.id, page), outside: outside(t),
      hint: `${title}${about ? ` — ${about}` : ''}${page ? ` (${t.title})` : ''}${state}${outside(t) ? ' — откроется в новой вкладке' : ''}`,
      open: () => openOwn(t, page) });
    const pages = isRemote() ? [] : (t.pages || []).filter(p => (p.tool || t.tool) && LOOPBACK.test(p.url));
    return [...(t.tool && (!isRemote() || mountedUrl(t)) ? [one(t, null, name, t.about || rest.join(' — '))] : []),
      ...pages.map(p => one(p, p.id, p.title, p.about || ''))];
  }

  function openOwn(t, page) {
    if (outside(t)) window.open(page ? pageOf(t, page).url : t.open_url, '_blank', 'noopener,noreferrer');
    else open(t.id, null, page ? { page } : {});
  }

  const belongs = (t, projectId) => !projectId || !(t.projects || []).length || t.projects.includes(projectId);
  const pinnedTo = (t, projectId) => !!projectId && (t.projects || []).includes(projectId);

  /** Everything the project works with: { groups: [{ id, title, tools }], away }, shelf by shelf (tool-cards.js). ``away``: tools of BuildBible that gave their place to a better one of the owner (``instead`` in his registry).
   *  On Home (no projectId) every available tool is shown; inside a project, tools are filtered by its route tracks unless
   *  explicitly pinned to that project. */
  function places(projectId) {
    const C = window.BBToolCards;
    const tracks = projectId ? ((window.BBConnected && window.BBConnected.row(projectId)?.tracks) || []) : [];
    const mine = tools.filter(t => belongs(t, projectId)).flatMap(t => ownTools(t).map(item => ({ ...item, own: true, _pinned: pinnedTo(t, projectId) })));
    const gone = new Set(mine.flatMap(t => t.instead));
    const theirs = (item, more) => ({ ...item, ...standing(item), state: item.problem ? 'blocked' : 'ready',
      hint: item.problem ? `${item.title} — сейчас не запустить: ${item.problem}` : [item.title, C.line(item)].filter(Boolean).join(' — '), ...more });
    const visible = w => !w.project || w.project === projectId;
    const listed = w => {
      const section = sectionOf(w, gone);
      return !section.length || section[0].shop.id === w.id;
    };
    const selected = w => isActive(shopKey(w), null) ||
      sectionOf(w, gone).some(item => isActive(shopKey(item.shop), null));
    const all = [...mine,
      ...shops.filter(visible).filter(listed).map(w => theirs(w, { _pinned: !!projectId && w.project === projectId, data: { 'data-workbench': w.id }, active: selected(w),
        open: () => {
          if (selected(w) && active.project === (projectId || usual()) && active.shop?.id !== w.id) return;
          openShop(w, { thing: null, project: projectId || undefined });
        } })),
      ...tools.filter(t => t.kind === 'page' && belongs(t, projectId)).map(t => theirs(t, { _pinned: pinnedTo(t, projectId),
        data: { 'data-tool': t.id }, active: isActive(t.id, null), open: () => open(t.id, projectId) }))];
    const fitted = all.filter(t => !projectId || t._pinned || C.allows(tracks, t.group));
    const shown = fitted.filter(t => mine.some(m => m.id === t.id) || !gone.has(t.id));
    return { groups: C.shelves(shown), away: fitted.filter(t => !shown.includes(t)) };
  }

  const toolRow = (t, title = t.title) => row(t.active ? 'active' : '', t.data, t.state, t.outside ? `${title} ↗` : title, t.hint, t.open, t.badge);

  function paintNav() {
    const nav = document.getElementById('nav-tools');
    if (nav) {
      // The owner's tools of the other projects; on Home (hereNow() is null) every available tool stands at the top.
      const here = hereNow();
      const others = here ? [...tools].sort(byTitle).filter(t => !belongs(t, here)).flatMap(ownTools)
        .map(t => toolRow(t, t.from ? `${t.title} · ${t.from}` : t.title)) : [];
      // Future tools and features: a sketch of each screen with the cards that will build it (stubs.js).
      const shownStub = active && isShown() && active.id.startsWith('stub') ? active : null;
      const future = stubData ? [
        row(shownStub && shownStub.id === 'stubs:' ? 'active' : '', { 'data-stubs': '' }, 'stub', 'Все заглушки',
          `Всё, что BuildBible будет уметь: ${stubData.stubs.length} ${window.BBWords.plural(stubData.stubs.length, 'макет экрана', 'макета экранов', 'макетов экранов')}`, () => openStubs()),
        ...stubData.groups.map(g => {
          const n = stubData.stubs.filter(s => s.group === g).length;
          const mine = shownStub && (shownStub.id === `stubs:${g}` || shownStub.group === g);
          return row(mine ? 'active' : '', { 'data-stubs': g }, 'stub', g, `${g}: ${n} ${window.BBWords.plural(n, 'заглушка', 'заглушки', 'заглушек')}`, () => openStubs(g));
        })] : [];
      const groups = [group('Инструменты других проектов', others, 'Ваши инструменты, которые подключены не к открытому проекту', true, 'folder'),
        group('Будущие', future, 'Заглушки: что BuildBible будет уметь — макет экрана и карточки на реализацию', true, 'flask')].filter(Boolean);
      repaint(nav, groups);
      nav.hidden = !groups.length;
    }
    paintDaily();
    const list = document.getElementById('nav-programs');
    if (list) {
      const rows = tools.filter(t => t.kind !== 'page' && !t.tool && !t.per_project).sort(byTitle).map(t => row(isActive(t.id, null) ? 'active' : '',
        { 'data-program': t.id }, t.state, t.title, `${t.title} — программа: открывается отдельно`, () => open(t.id, null)));
      const box = group('Программы', rows, 'Открываются отдельно, своим окном', true, 'window');
      repaint(list, box ? [box] : []);
      list.hidden = !rows.length;
    }
  }

  // Under «Ждут меня» — everything the open project works with (docs/plan/STUDIO_MAP.md, rule 1; the owner's word
  // 24.12.2026: his tools were folded far below the list of projects): «Просмотр и оценка» first, then group by group.
  const usual = () => (window.BBConnected ? window.BBConnected.usual(projects) : (projects[0] || {}).id || null);
  const hereNow = () => (window.BBConnected && window.BBConnected.current()) || null;
  function paintDaily() {
    const box = document.getElementById('nav-daily');
    if (!box) return;
    const here = hereNow(), { groups } = places(here);
    // The name of the project stands at the top of the Studio (switcher.js); here is the way back from a tool to its page.
    const page = here ? row(`nav-page${window.BBConnected.onPage() ? ' active' : ''}`, {}, 'ready', 'Страница проекта', `${projectName(here)}: что сейчас, работа, документы`,
      () => document.dispatchEvent(new CustomEvent('bb:open-project', { detail: here })), 'stages') : null;
    repaint(box, groups.length ? [page || el('div', { class: 'nav-daily-title' }, 'Инструменты'),
      ...groups.flatMap(g => (g.title ? [group(g.title, g.tools.map(t => toolRow(t)))] : g.tools.map(t => toolRow(t))))] : []);
    box.hidden = !groups.length;
  }
  document.addEventListener('bb:current-project', () => paintNav());

  function showView() {
    if (!isShown()) back = { page: window.BBConnected.onPage(), project: hereNow(), item: document.querySelector('.nav-item.active') };
    const item = document.querySelector('.nav-item[data-view="tool"]');
    if (item) item.click(); // the Studio's own way of changing the view
  }

  function mayUnload(frame) {
    return frame?.contentDocument?.documentElement.dataset.unsaved !== 'true'
      || confirm('Закрыть редактор? Несохранённые изменения пропадут.');
  }

  function releaseEditors(keep = () => false) {
    const leaving = Object.entries(frames).filter(([key, frame]) => frame.dataset.releaseOnClose && !keep(key, frame));
    if (leaving.some(([, frame]) => frame.contentDocument?.documentElement.dataset.unsaved === 'true')
      && !confirm('Закрыть редактор? Несохранённые изменения во всех режимах пропадут.')) return false;
    for (const [key, frame] of leaving) {
      frame.remove();
      delete frames[key];
      delete bars[key];
      delete things[key];
      if (active?.key === key) { shopTabs = null; active = null; }
    }
    return true;
  }

  function close() {
    if (!releaseEditors()) return;
    ++turn;
    document.querySelectorAll('.nav-tool.active').forEach(b => b.classList.remove('active'));
    if (back.page) { document.dispatchEvent(new CustomEvent('bb:open-project', { detail: back.project })); return; }
    window.BBConnected.choose(back.project);
    (back.item || document.querySelector('.nav-item[data-view="attention"]')).click();
  }

  // ---- the view --------------------------------------------------------------------------------------

  function shell() {
    const root = document.getElementById('tool-view');
    if (!root.firstChild) {
      const style = el('link', { rel: 'stylesheet', href: '/static/toolview-layout.css' });
      style.addEventListener('load', fitBar, { once: true });
      document.head.append(style);
      root.append(el('div', { class: 'tv-bar' }), el('div', { class: 'tv-note', hidden: true }),
        el('div', { class: 'tv-native', hidden: true }),
        el('div', { class: 'tv-host' }, el('div', { class: 'tv-loading', role: 'status', hidden: true })));
      new ResizeObserver(fitBar).observe(root);
    }
    return { bar: root.querySelector('.tv-bar'), note: root.querySelector('.tv-note'), native: root.querySelector('.tv-native'),
      host: root.querySelector('.tv-host'), loading: root.querySelector('.tv-loading') };
  }

  const titleOf = t => { const p = pageOf(t, active && active.page); return t ? (p ? `${t.title} · ${p.title}` : t.title) : 'Инструмент'; };
  const urlOf = t => {
    if (isRemote() && t?.kind === 'service') return mountedUrl(t);
    const p = pageOf(t, active && active.page);
    return p ? p.url : (hasPage(t) ? t.open_url : null);
  };

  const barButton = (icon, text, attrs) => el.action({ ...attrs, class: `secondary small tv-act ${attrs.class || ''}`.trim(), 'aria-label': text },
    window.BBIcons.icon(icon, 17), el('span', { class: 'tv-act-text' }, text));

  /** The modes of a tool in the middle of its bar; ``steps`` — they follow one another. What does not go into the row stands
   *  under «Ещё», and the one of them that is open stands in its place. */
  const IN_ROW = 7;
  function modesBar({ kind, modes: all, active: now, pick }) {
    const own = all.filter(m => m.id !== OPS), cut = own.length > IN_ROW ? own.slice(IN_ROW - 1) : [], modes = all.filter(m => !cut.includes(m)), open = cut.find(m => m.id === now);
    return el('div', { class: `tv-modes${kind === 'steps' ? ' is-steps' : ''}`, role: 'group', 'aria-label': kind === 'steps' ? 'Шаги' : 'Режимы' },
      modes.map((m, i) => el.action({ class: 'tv-mode', 'data-mode': m.id, 'aria-pressed': String(m.id === now), on: { click: () => pick(m.id) } },
        kind === 'steps' && m.id !== OPS ? `${i + 1}. ${m.title}` : m.title)),
      cut.length ? window.BBConnected.moreMenu(cut.map(m => [m.title, () => pick(m.id)]), null, { words: `${open ? open.title : 'Ещё'} ▾`, name: open ? `${open.title}. Показать другие` : 'Показать другие', kind: 'tv-mode', floats: true, 'data-mode': 'more', 'aria-pressed': String(Boolean(open)) }) : null);
  }

  /** The bar over any tool: its name and what it works with, its modes, then what every tool has at the same place.
   *  ``modes`` — for modesBar; ``refresh`` — reads the tool anew; ``more`` — the rare actions, [words, what to do, hint]. */
  /** A tool in a window of its own, for a second screen. A page of the Studio has one such window for a project: asked for again,
   *  it is brought forward as it is and not read anew. ``fresh`` — what the tool has open is named in the address: another one is read,
   *  the same one is not. A program at another address gets no hold of the Studio. */
  const windows = new Map();
  function openApart({ url, key = '', fresh = false }) {
    const look = `popup,width=${Math.round(screen.availWidth * 0.85)},height=${Math.round(screen.availHeight * 0.85)}`;
    if (new URL(url, location.href).origin !== location.origin) { window.open(url, '_blank', `${look},noopener,noreferrer`); return; }
    const name = `bb ${key}`, known = windows.get(name);
    if (known && !known.opened.closed && (!fresh || known.url === url)) { known.opened.focus(); return; }
    const opened = window.open('', name, look);   // after the Studio was read anew its window is found by the name
    if (!opened) { alert('Браузер не дал открыть окно. Разрешите всплывающие окна для Студии и нажмите ещё раз.'); return; }
    windows.set(name, { opened, url });
    if (opened.location.href === 'about:blank' || (fresh && opened.location.href !== new URL(url, location.href).href)) opened.location.href = url;
    opened.focus();
  }

  function paintBar(t, state, { modes = null, refresh = null, more = [], act = null, apart = null } = {}) {
    const { bar } = shell(), url = urlOf(t), frame = active && frames[active.key];
    // the bar is drawn anew, the keyboard stays where it was
    const at = bar.contains(document.activeElement) ? document.activeElement.dataset : {}, same = at.mode ? 'mode' : at.act ? 'act' : '', stood = same && at[same];
    const reads = refresh || (frame && !frame.hidden ? () => { waitForPage(frame, t); frame.src = frame.getAttribute('src'); } : null);
    const alone = apart || (url && (t.kind === 'page' || t.state === 'running') ? () => ({ url, key: active?.key || url }) : null);
    const project = active?.project || hereNow() || '';
    const bin = !isRemote() ? [['Корзина проекта', () => openOwnerBin(project), 'Общие файлы и результаты проекта']] : [];
    const rare = [...bin, ...more];
    bar.replaceChildren(...[
      el('div', { class: 'tv-name' }, el('h2', { class: 'tv-title' }, titleOf(t)),
        state.text ? el('span', { class: 'tv-state', 'data-state': state.kind, role: 'status' }, state.text) : null),
      modes ? modesBar(modes) : null,
      el('div', { class: 'tv-actions' },
        act,
        reads ? barButton('refresh', 'Обновить', { 'data-act': 'refresh', title: 'Перечитать инструмент и показать его заново', on: { click: ev => reads(ev.currentTarget) } }) : null,
        active && active.memo && window.BBToolGuide ? window.BBToolGuide.button(active.memo) : null,
        alone ? barButton('away', 'В отдельном окне', { 'data-act': 'open-window', title: 'Открыть в отдельном окне, например на втором экране', on: { click: () => openApart(alone()) } }) : null,
        t && t.started_by_us ? el.action({ class: 'secondary small', 'data-act': 'stop', on: { click: () => stop(t) } }, 'Остановить') : null,
        rare.length ? window.BBConnected.moreMenu(rare) : null,
        barButton('close', 'Закрыть', { class: 'tv-close', 'data-act': 'close', title: active?.shop?.release_on_close ? 'Закрыть редактор и освободить память' : 'Вернуться; открытое продолжит работать', on: { click: close } }))].filter(Boolean));
    if (same) [...bar.querySelectorAll(`[data-${same}]`)].find(b => b.dataset[same] === stood)?.focus();
    fitBar();
  }

  /** Words on the actions while they fit beside the title and the modes, then their signs, then the modes right after the title
   *  instead of the middle, then on a line of their own, then no chip beside a title that is still cut, then the title in several
   *  lines, and the actions under it when beside them it would take more than three. */
  function fitBar() {
    const { bar } = shell(), name = bar.querySelector('.tv-name'), actions = bar.querySelector('.tv-actions'), modes = bar.querySelector('.tv-modes');
    // A card menu keeps its label. The narrow third column of is-near would overlap the modes.
    const compact = actions?.querySelector('.tv-thing') ? ['is-low'] : ['is-near', 'is-low'];
    const steps = ['is-tight', ...(modes ? compact : []), 'is-bare', 'is-stacked', 'is-tall'];
    bar.classList.remove('is-tight', 'is-near', 'is-low', 'is-bare', 'is-stacked', 'is-tall');
    if (!name || !actions || !bar.clientWidth) return;
    const gap = row => (parseFloat(getComputedStyle(row).columnGap) || 0) * (row.children.length - 1);
    const cut = name.firstElementChild, wide = n => n.scrollWidth > n.clientWidth;
    const lacks = () => cut.clientWidth < 1 || wide(cut) || cut.offsetHeight > 3 * parseFloat(getComputedStyle(cut).lineHeight) + 1 || (modes && !bar.classList.contains('is-low') &&
      (wide(modes) || modes.getBoundingClientRect().right > actions.firstElementChild.getBoundingClientRect().left)) ||
      [...actions.children].reduce((sum, c) => sum + c.offsetWidth, gap(actions)) > actions.clientWidth + 1;
    for (const less of steps) { if (!lacks()) break; bar.classList.add(less); if (less === 'is-low') bar.classList.remove('is-near'); }
    const now = modes?.querySelector('[aria-pressed="true"]');
    if (now) modes.scrollLeft = now.offsetLeft - modes.offsetLeft - (modes.clientWidth - now.offsetWidth) / 2;  // the one that is open is in sight
  }

  function only(part) {
    const { note, native, host } = shell();
    note.hidden = part !== 'note';
    native.hidden = part !== 'native';
    host.hidden = part !== 'host';
    if (part !== 'host') Object.values(frames).forEach(f => { f.hidden = true; });
  }

  function showNote(...content) {
    only('note');
    shell().note.replaceChildren(...content.flat().filter(Boolean));
  }

  // A heavy page (a node editor, a 3D workshop) loads for many seconds: the owner sees that it is loading,
  // not an empty rectangle.
  function waitForPage(frame, t) {
    const { loading } = shell();
    frame.dataset.loaded = '';
    const mark = String(Number(frame.dataset.wait || 0) + 1);
    frame.dataset.wait = mark;
    const paint = slow => {
      if (frame.dataset.wait !== mark || frame.hidden) return;
      loading.hidden = false;
      const lines = [el('p', {}, `Загружаю «${titleOf(t)}»…`)];
      if (slow) lines.push(el('p', { class: 'cx-muted' }, 'Страница грузится долго. Подождите ещё или откройте её кнопкой «В отдельном окне» сверху.'));
      loading.replaceChildren(...lines);
    };
    paint(false);
    setTimeout(() => { if (!frame.dataset.loaded) paint(true); }, SLOW_PAGE_MS);
    frame.addEventListener('load', () => {
      if (frame.dataset.wait !== mark) return;
      frame.dataset.loaded = '1';
      if (!frame.hidden) loading.hidden = true;
    }, { once: true });
  }

  // A page that came without one of its parts does not start and stays empty: the owner is told so and which part is missing.
  function tellIfEmpty(frame, title) {
    const own = read => { try { return read(frame.contentWindow, frame.contentDocument.body); } catch (e) { return null; } };  // another program's page is closed to us
    const empty = () => own((w, body) => !body.innerText.trim() && !body.querySelector('canvas, img, video, svg, button, input'));
    const lost = () => own(w => [...new Set(w.performance.getEntriesByType('resource').filter(r => r.responseStatus >= 400).map(r => decodeURIComponent(new URL(r.name).pathname.split('/').pop())))]) || [];
    let told = false;
    const look = mark => {
      if (!frame.isConnected || frame.dataset.wait !== mark) return;  // gone, or it is being read anew
      const { loading } = shell(), still = empty(), names = still ? lost() : [];
      if (!still) { if (told && !frame.hidden) loading.hidden = true; told = false; return; }
      if (!frame.hidden) {
        told = true;
        loading.hidden = false;
        loading.replaceChildren(el('p', {}, `«${title}» не запустился`),
          el('p', { class: 'cx-muted' }, `${names.length ? `Не пришла часть инструмента: ${names.join(', ')}.` : 'Страница пришла, но ничего не показала.'} Нажмите «Обновить» сверху.`));
      }
      setTimeout(look, 1500, mark);
    };
    frame.addEventListener('load', () => { if (empty()) setTimeout(look, 1500, frame.dataset.wait); });
  }

  function showFrame(t, url) {
    const { host, loading } = shell();
    only('host');
    let frame = frames[active.key];
    if (!frame) {
      frame = el('iframe', { class: 'tv-frame', title: titleOf(t), referrerpolicy: 'no-referrer',
        allow: 'fullscreen; clipboard-read; clipboard-write; camera; microphone' });
      frames[active.key] = frame;
      host.appendChild(frame);
      Object.entries(frames).forEach(([key, f]) => { f.hidden = key !== active.key; });
      waitForPage(frame, t);
      tellIfEmpty(frame, titleOf(t));
      frame.src = url;
    }
    Object.entries(frames).forEach(([key, f]) => { f.hidden = key !== active.key; });
    loading.hidden = !!frame.dataset.loaded;
    const state = { kind: 'running', text: t.kind === 'page' ? 'страница BuildBible' : (t.started_by_us ? 'работает · запущен из BuildBible' : 'работает') };
    paintBar(t, state);

  }

  async function logBox(t) {
    let lines = [];
    try { lines = (await api(`/api/services/${encodeURIComponent(t.id)}/log${query(active && active.project)}`)).lines || []; } catch (e) { /* no log */ }
    if (!lines.length) return el('p', { class: 'cx-muted' }, 'Программа ничего не написала в журнал.');
    return el('div', {}, el('p', { class: 'cx-muted' }, 'Что программа написала перед тем, как остановиться:'),
      el('pre', { class: 'tv-log' }, lines.join('\n')));
  }

  const failureDetails = content => el('details', {}, el('summary', {}, 'Подробнее'), content);

  const startButton = (t, text) => el.action({ class: 'primary', 'data-act': 'start', on: { click: () => start(t) } }, text);

  function cannotStart(t) {
    if (t.missing) {
      paintBar(t, { kind: 'stopped', text: 'не найдена на этом компьютере' });
      showNote(el('h3', {}, 'Программы нет на этом компьютере'), el('p', {}, 'В записи указан путь, которого нет на диске:'), el('p', { class: 'tv-path' }, t.missing));
      return true;
    }
    if (t.per_project && !active.project) {
      paintBar(t, { kind: 'stopped', text: 'не запущена' });
      showNote(el('h3', {}, 'Это программа проекта'),
        el('p', {}, 'Она записана для нескольких проектов. Откройте её со страницы нужного проекта: вкладка «Инструменты», раздел «Программы».'));
      return true;
    }
    return false;
  }

  async function showStopped(t, mine, failed = false, message = '') {
    if (cannotStart(t)) return;
    paintBar(t, { kind: 'stopped', text: failed ? 'не запустилась' : 'выключена' });
    const why = failed ? failureDetails(message ? el('p', {}, message) : await logBox(t)) : null;
    if (mine !== turn) return;
    showNote(el('h3', {}, failed ? `«${t.title}» не запустилась` : message ? `«${t.title}» не запущена` : `«${t.title}» выключена`),
      !failed && message ? el('p', {}, message) : null,
      failed ? el('p', {}, message ? 'BuildBible не смогла запустить программу.' : 'Программа остановилась до того, как стала доступна.') : null,
      why, t.can_start ? el('div', { class: 'tv-acts' }, startButton(t, failed ? 'Запустить ещё раз' : 'Запустить'))
        : el('p', { class: 'cx-muted' }, 'У записи нет команды запуска: запустите программу сами, BuildBible к ней подключится.'));
  }

  // A program opens separately: here is its state, the start button and — when it has a page — the link to
  // its own window. Nothing of it is shown inside the Studio.
  async function showProgram(t, mine, failed = false) {
    const running = t.state === 'running';
    if (!running && cannotStart(t)) return;
    const web = hasPage(t);
    const state = running ? (t.started_by_us ? 'работает · запущена из BuildBible' : 'работает') : t.state === 'starting' ? 'запускается…'
      : (failed ? 'не запустилась' : 'выключена');
    paintBar(t, { kind: running ? 'running' : (t.state === 'starting' ? 'starting' : 'stopped'), text: state });
    const why = failed ? failureDetails(await logBox(t)) : null;
    if (mine !== turn) return;
    const run = el.action({ class: 'primary', 'data-act': 'start' }, failed ? 'Запустить ещё раз' : 'Запустить');
    run.disabled = !t.can_start;
    run.addEventListener('click', async () => {
      const mine2 = ++turn;
      run.disabled = true;
      run.textContent = 'Запускаю…';
      try {
        await window.BBHeavy.start(t.id, active.project);
      } catch (e) {
        if (mine2 !== turn) return;
        run.disabled = false;
        run.textContent = 'Запустить';
        showNote(el('h3', {}, e.status === 409 ? `«${t.title}» не запущена` : `«${t.title}» не запустилась`), el('p', {}, e.message),
          el('div', { class: 'tv-acts' }, run));
        return;
      }
      for (let i = 0; i < 180; i++) { // a web program is ready when its address answers; an application at once
        await sleep(POLL_MS);
        if (mine2 !== turn) return;
        const now = await statusOf(t.id, active.project).catch(() => null);
        if (mine2 !== turn) return;
        if (now && now.state !== 'starting') { readTools(); return showProgram(now, mine2, now.state === 'stopped'); }
        run.textContent = `Запускаю… ${i + 1} с`;
      }
    });
    showNote(el('h3', {}, failed ? `«${t.title}» не запустилась` : t.title),
      el('p', {}, web ? 'Это программа со своим окном в браузере: она открывается отдельно, внутри Студии не показывается.'
        : 'Это отдельное приложение: у него своё окно, внутри Студии оно не показывается.'),
      failed ? el('p', {}, 'Программа остановилась до того, как стала доступна.') : null,
      why,
      el('div', { class: 'tv-acts' },
        running ? null : run,
        running && web ? el('a', { class: 'tv-out tv-out-big', href: urlOf(t), target: '_blank', rel: 'noopener noreferrer', 'data-act': 'open-window' }, 'Открыть в отдельном окне ↗') : null,
        running && !web ? el('span', { class: 'cx-muted' }, 'Окно приложения открыто на этом компьютере — переключитесь на него.') : null));
  }

  async function attach(t, mine) {
    if (isRemote() && mountedUrl(t)) return showFrame(t, mountedUrl(t));
    const embed = await embedOf(t.id);
    if (mine !== turn) return;
    if (!embed.embeddable) {
      // the click that asked for it is still fresh: its tab opens by itself; later a browser would block it
      const now = !!(navigator.userActivation && navigator.userActivation.isActive);
      if (now) window.open(urlOf(t), '_blank', 'noopener,noreferrer');
      paintBar(t, { kind: 'running', text: 'работает' });
      showNote(el('h3', {}, now ? `«${titleOf(t)}» открыт в новой вкладке` : `«${titleOf(t)}» открывается в своей вкладке`),
        el('p', {}, `Внутри Студии его не показать: ${embed.reason || 'так он настроен'}.`),
        el('div', { class: 'tv-acts' }, el('a', { class: 'tv-out tv-out-big', href: urlOf(t), target: '_blank', rel: 'noopener noreferrer' }, now ? 'Открыть ещё раз ↗' : 'Открыть ↗')));
      paintNav();
      return;
    }
    showFrame(t, urlOf(t));
  }

  async function start(t) {
    const mine = ++turn;
    paintBar(t, { kind: 'starting', text: 'запускается…' });
    showNote(el('h3', {}, `Запускаю «${t.title}»`), el('p', { class: 'cx-muted', 'data-wait': '' }, 'Жду, пока программа ответит по своему адресу.'));
    try {
      await window.BBHeavy.start(t.id, active.project);
    } catch (e) {
      if (mine !== turn) return;
      return showStopped(t, mine, e.status !== 409, e.message);
    }
    const began = Date.now();
    for (;;) {
      await sleep(POLL_MS);
      if (mine !== turn) return;
      let now = null;
      try { now = await statusOf(t.id, active.project); } catch (e) { continue; }
      if (mine !== turn) return;
      if (now.state === 'running') {
        readTools();
        return showsInside(now, active.page) ? attach(now, mine) : showProgram(now, mine);
      }
      if (now.state === 'stopped') { readTools(); return showStopped(now, mine, true); }
      const seconds = Math.round((Date.now() - began) / 1000);
      const wait = document.querySelector('#tool-view [data-wait]');
      if (wait) wait.textContent = seconds < SLOW_S ? `Жду, пока программа ответит по своему адресу: ${seconds} с.`
        : `Программа запускается уже ${seconds} с. Тяжёлые инструменты грузятся долго — жду дальше; остановить можно кнопкой сверху.`;
      if (seconds >= SLOW_S) paintBar(now, { kind: 'starting', text: 'запускается…' });
    }
  }

  async function stop(t) {
    const mine = ++turn;
    try {
      const r = await api(`/api/services/${encodeURIComponent(t.id)}/stop${query(active.project)}`, { method: 'POST' });
      if (r.result !== 'stopped') throw new Error(`«${t.title}» не остановилась — проверьте её вручную.`);
    } catch (e) {
      paintBar(t, { kind: 'running', text: e.message });
      return;
    }
    const base = keyOf(t.id, active.project, t, null); // every page of the stopped program goes with it
    Object.keys(frames).filter(key => key === base || key.startsWith(base + '#')).forEach(key => { frames[key].remove(); delete frames[key]; });
    readTools();
    const now = await statusOf(t.id, active.project).catch(() => null);
    if (mine !== turn) return;
    const after = now || { ...t, state: 'stopped', started_by_us: false };
    if (showsInside(after, active.page)) showStopped(after, mine); else showProgram(after, mine);
  }

  // open(id, project, { page, start: false }): ``page`` — a named page of the entry; ``start: false`` only
  // shows the current state. Explicit start ignores the previous exit. What opens inside is decided by
  // what the entry is, not by where the click came from.
  async function open(id, project, options = {}) {
    const native = replacement(id);
    if (native) return openShop(native, { ...options, project });
    if (!releaseEditors()) return;
    const mine = ++turn;
    showView();
    const known = tools.find(t => t.id === id) || null;
    const forProject = projectFor(known, project);
    if (forProject) window.BBConnected.choose(forProject);  // the name at the top says whose files are shown
    active = { id, project: forProject, page: options.page || null, key: keyOf(id, forProject, known, options.page) };
    if (window.BBPlace) window.BBPlace.write({ kind: 'tool', id, project: forProject, page: options.page || null, title: known ? known.title : '' });
    paintBar(known, { kind: 'starting', text: 'открываю…' });
    paintNav();
    if (hasPage(known) && showsInside(known, active.page) && (frames[active.key] || known.kind === 'page')) {
      showFrame(known, urlOf(known)); // already open, or a page of BuildBible itself: nothing to wait for
      if (known.kind === 'page') return;
    } else showNote(el('p', { class: 'cx-muted', role: 'status' }, 'Открываю…'));
    let t = null;
    try { t = await statusOf(id, active.project); } catch (e) {
      if (mine === turn) { paintBar(known, { kind: 'stopped', text: 'не прочитано' }); showNote(el('p', { class: 'cx-warn' }, e.message)); }
      return;
    }
    if (mine !== turn) return;
    active.project = projectFor(t, project);
    active.key = keyOf(id, active.project, t, active.page);
    if (isRemote() && t.kind === 'service' && hasPage(t) && !mountedUrl(t)) {
      paintBar(t, { kind: 'stopped', text: 'доступен на ПК' });
      showNote(el('p', { class: 'cx-warn' }, 'Этот инструмент ещё не подключён к внешней Студии.'));
      return;
    }
    if (!hasPage(t)) return showProgram(t, mine);
    if (!showsInside(t, active.page)) {
      if (options.start === true && t.state === 'stopped' && t.can_start && !t.missing) return start(t);
      return showProgram(t, mine);
    }
    if (t.kind === 'page') return showFrame(t, urlOf(t));
    if (t.state === 'running') return frames[active.key] ? showFrame(t, urlOf(t)) : attach(t, mine);
    if (frames[active.key]) { frames[active.key].remove(); delete frames[active.key]; } // it is gone: the old picture would lie
    if (t.state === 'starting') return start(t);
    if (options.start === false || (t.exited && options.start !== true) || !t.can_start || t.missing || (t.per_project && !active.project)) return showStopped(t, mine);
    return start(t);
  }

  // ---- built-in tools ----------------------------------------------------------------------------------

  /** Whose memo for agents the bar opens (toolguide.js): the tool and the project it is open for. */
  function memoOf(tool, projectId) {
    const id = projectId || usual();
    return id ? { tool: tool.id, title: tool.title, project: id, projectName: projectName(id) } : null;
  }

  /** A tool by its id, wherever it lives: a page of its own or a program of the owner. */
  async function openById(id, project = null, options = {}) {
    const known = () => shops.find(w => w.id === id && (!w.project || w.project === project));
    if (!known()) { const mine = turn; await readTools(); if (turn !== mine) return; }  // asked for before the list has come
    const shop = known();
    if (shop) openShop(shop, { thing: null, project: project || undefined, ...options });
    else open(id, project);
  }

  // Keep the current workshop and its unsaved screen state alive while the owner checks the shared bin.
  async function openOwnerBin(projectId = '') {
    if (isRemote()) return false;
    if (ownerBinDialog?.isConnected && ownerBinDialog.dataset.project === projectId) { ownerBinFrame?.contentWindow.focus(); return true; }
    ownerBinDialog?.close();
    const find = () => shops.find(w => w.id === 'review-board' && w.project === projectId)
      || shops.find(w => w.id === 'review-board' && !w.project);
    if (!find()) await readTools();
    const tool = find();
    if (!tool || !/^\/api\/workbench\/ui\/[a-z0-9._-]+\//.test(tool.ui_url)) {
      const unavailable = el('dialog', { class: 'mb-dialog', 'aria-label': 'Корзина проекта' },
        el('p', {}, 'Экран корзины недоступен. Проверьте подключение проекта и мастерской «Просмотр и оценка».'),
        el.action({ on: { click: () => unavailable.close() } }, 'Закрыть'));
      unavailable.addEventListener('close', () => unavailable.remove(), { once: true });
      document.body.appendChild(unavailable);
      unavailable.showModal();
      return false;
    }
    const frame = el('iframe', { class: 'tv-owner-bin-frame', title: 'Корзина проекта', src: `${tool.ui_url}?project=${encodeURIComponent(projectId)}&tool=${encodeURIComponent(tool.id)}&view=owner-bin&_r=${Date.now()}`, referrerpolicy: 'no-referrer', allow: 'fullscreen' });
    const dialog = el('dialog', { class: 'tv-owner-bin-dialog', 'aria-label': 'Корзина проекта' }, frame);
    dialog.dataset.project = projectId;
    dialog.addEventListener('close', () => {
      dialog.remove();
      if (ownerBinDialog === dialog) { ownerBinDialog = null; ownerBinFrame = null; }
    }, { once: true });
    ownerBinDialog = dialog;
    ownerBinFrame = frame;
    document.body.appendChild(dialog);
    dialog.showModal();
    return true;
  }

  // ---- workbenches of projects -------------------------------------------------------------------------

  const shopKey = w => `workbench:${w.id}@${w.project || ''}`;

  // The screen of one workbench: its custom UI (when the plugin ships one) and its operations panel
  // (workbench.js draws the form, jobs and results — the same contract agents use through MCP).
  let shopTabs = null;

  async function reloadPlugins(reopenTool) {
    const keepTab = shopTabs && shopTabs.currentTab ? shopTabs.currentTab() : 'ui';
    try {
      shops = (await api('/api/workbench/reload', { method: 'POST' })).tools || shops;
      if (!reopenTool) await readTools();
      else {
        readTools();  // the menu catches up behind the tool: its screen does not wait for the other programs
        const key = shopKey(reopenTool);
        if (frames[key]) { frames[key].remove(); delete frames[key]; if (bars[key]) bars[key].gone = true; }  // its modes are still offered
        const fresh = shops.find(s => s.id === reopenTool.id && (s.project || null) === (reopenTool.project || null))
          || shops.find(s => s.id === reopenTool.id);
        if (fresh) openShop(fresh, { tab: keepTab, reloadFrame: true });
      }
    } catch (e) { return e.message; } // the menu keeps what it had; the caller says why
    return '';
  }

  window.addEventListener('message', ev => {
    if (ev.origin !== window.location.origin) return;
    const msg = ev.data;
    if (!msg || typeof msg !== 'object') return;
    if (msg.type === 'bb-workbench-open-ops' && active && active.shop && shopTabs && typeof shopTabs.showOps === 'function') {
      // A tool page may name the operation and the assets to start from (the texture library: «Бесшовная плитка»).
      const inputs = msg.inputs && typeof msg.inputs === 'object' ? msg.inputs : null;
      shopTabs.showOps(typeof msg.operation === 'string' ? msg.operation : null, inputs);
    }
    // A tool page asks for an agent («Анимация персонажа»: переделать движение): the errand opens in the Studio's own
    // form, the owner reads and edits it there. Only the page of the open tool may ask.
    const mine = active && active.shop && frames[active.key] && ev.source === frames[active.key].contentWindow;
    if (msg.type === 'bb-ask-agent' && mine) askAgent(msg);
    if (msg.type === 'bb-open-resource' && mine && msg.project === active.project &&
        /^(?:t-[0-9a-f]{8}|d-[0-9a-f]{24})$/.test(msg.id)) window.BBPackages.openResource(msg.project, msg.id);
    if (msg.type === 'bb-thing-context' && mine && msg.project === active.project && shopTabs?.forThing) {
      const item = msg.thing;
      if (item === null) shopTabs.forThing(null);
      else if (/^(?:t-[0-9a-f]{8}|d-[0-9a-f]{24})$/.test(item?.id) && typeof item.name === 'string') {
        shopTabs.forThing({ id: item.id, source: short(item.source, 300), name: short(item.name, 300), kind: short(item.kind, 100),
          tools: Array.isArray(item.tools) ? item.tools.filter(id => typeof id === 'string') : [] });
      }
    }
    // …says what stands in the bar over it: its modes and a word on what it works with.
    if (msg.type === 'bb-tool-bar' && mine) { bars[active.key] = saidBar(msg); if (shopTabs) shopTabs.barCame(); }
    // …or puts its files into the card of a thing (packages.js): the window asks which thing, the page is told the outcome.
    // A page of one thing names it and gives the files dropped on it.
    if (msg.type === 'bb-save-to-thing' && mine && typeof msg.project === 'string' && Array.isArray(msg.sources)) {
      const selected = msg.project === active.project && active.thing;
      const dossier = selected?.id?.startsWith('d-') && selected.source
        ? { name: selected.source, title: selected.name, kind: selected.kind } : null;
      const card = msg.card && typeof msg.card === 'object' ? { name: short(msg.card.name, 300), title: short(msg.card.title, 120), kind: short(msg.card.kind, 40) } : dossier;
      window.BBPackages.save({ projectId: msg.project, sources: msg.sources, thing: (!card && (short(msg.thing, 40) || selected?.id)) || null, step: short(msg.step, 40) || null, card,
        files: (Array.isArray(msg.files) ? msg.files : []).filter(f => f && f.file instanceof File).map(f => ({ file: f.file, role: short(f.role, 60), worn: short(f.worn, 60), made_from: (Array.isArray(f.made_from) ? f.made_from : []).filter(r => typeof r === 'string' && r).slice(0, 20) })),
        have: (Array.isArray(msg.have) ? msg.have : []).filter(r => typeof r === 'string'), text: typeof msg.text === 'string' ? msg.text : '' })
        .then(result => ev.source.postMessage({ type: 'bb-saved-to-thing', result }, window.location.origin));
    }
    if (msg.type === 'bb-open-thing' && mine && typeof msg.project === 'string' && typeof msg.thing === 'string') {
      if (/^d-[0-9a-f]{24}$/.test(msg.thing)) openById('dossier', msg.project, { thing: null, card: msg.thing });
      else window.BBConnected.openThing(msg.project, msg.thing, typeof msg.step === 'string' && msg.step ? msg.step : undefined);
    }
    // …or shows a file in the viewer of the Studio («Досье»: a map, a drawing, a model beside another one).
    if (msg.type === 'bb-open-file' && mine && typeof msg.project === 'string' && typeof msg.path === 'string' && window.BBViewer) window.BBViewer.open({ projectId: msg.project, projectName: (window.BBConnected.row(msg.project) || {}).name, ...window.BBPackages.place(msg.path) });
    // …or leads to a neighbour: «Лицо из видео» out of the list of instruments of «Анимация персонажа».
    if (msg.type === 'bb-open-tool' && mine && typeof msg.tool === 'string') {
      const project = short(msg.project, 200) || null, open = typeof msg.open === 'string' ? msg.open : null;
      const card = short(msg.card, 300), input = active.cardInput;
      // A file shortcut can carry the selection only for the exact file this frame was opened with.
      if (input && project === active.project && open === input.open && (!card || card === input.card) &&
          input.card === active.thing?.id && active.thing.tools?.includes(msg.tool)) {
        openById(msg.tool, project, { ...input, thing: active.thing });
      } else openById(msg.tool, project, { open, card });
    }
  });

  const OPS = 'ops', short = (v, n) => (typeof v === 'string' ? v.trim().slice(0, n) : '');
  function saidBar(msg) {
    const modes = (Array.isArray(msg.modes) ? msg.modes : []).slice(0, 30).map(m => ({ id: short(m && m.id, 40), title: short(m && m.title, 40) })).filter(m => m.id && m.title && m.id !== OPS);
    return { reads: msg.reads === true, chip: short(msg.chip, 60), kind: msg.kind === 'steps' ? 'steps' : 'switch', modes, active: short(msg.active, 40) };
  }

  function askAgent(msg) {
    const note = typeof msg.note === 'string' ? msg.note.trim().slice(0, 8000) : '', projectId = typeof msg.project === 'string' ? msg.project : '';
    if (!note || !projectId || !window.BBRuns || document.querySelector('dialog.tv-errand[open]')) return;  // a double click asks twice
    const dialog = el('dialog', { class: 'mb-dialog tv-errand', 'aria-label': 'Поручить агенту' });
    dialog.addEventListener('close', () => dialog.remove());
    document.body.appendChild(dialog);
    dialog.showModal();
    // the form takes itself away when the owner cancels or the errand is given: the window goes with it
    window.BBRuns.assign(dialog, { projectId, kind: 'free', note, stay: true });
    new MutationObserver((_, seen) => { if (!dialog.firstElementChild) { seen.disconnect(); dialog.close(); } }).observe(dialog, { childList: true });
  }

  // ``options``: tab, operation and inputs to start from; card — the name of a thing the page opens on; thing — {id, name} of the project the work is for (left out:
  // as it was, null: none); open — a file for the tool's page (``companion:…`` or a path of the project).
  // Only the built-in tools explicitly grouped in the catalogue can exchange files.
  // Keep the source connected until the destination has decoded the whole packet.
  const packets = new WeakMap();
  const exchangeable = w => w && sectionOf(w).some(tab => tab.shop.id === w.id && tab.shop.ui_url === w.ui_url);
  const pageUrl = (w, project) => `${w.ui_url}?project=${encodeURIComponent(project || '')}&tool=${encodeURIComponent(w.id)}`;
  let moving = false;
  function shopFrame(w, project, src) {
    const frame = el('iframe', { class: 'tv-frame tv-shop-frame', title: w.title, src, referrerpolicy: 'no-referrer', allow: 'fullscreen; clipboard-write; camera; microphone' });
    frame.dataset.baseSrc = pageUrl(w, project);
    if (w.release_on_close || exchangeable(w)) {
      frame.dataset.releaseOnClose = '1';
      frame.dataset.project = project || '';
    }
    frame.addEventListener('pointerenter', () => {
      if (!document.querySelector(':popover-open') && !document.activeElement?.closest('input, textarea, select, [contenteditable], dialog, [role="menu"]')) frame.contentWindow.focus();
    });
    return frame;
  }
  async function adapter(frame) {
    for (let n = 0; n < 400 && frame.isConnected; ++n) {
      const offer = frame.contentWindow.BBModeExchange;
      if (offer) return offer;
      await sleep(50);
    }
    throw Error('Редактор не ответил. Обновите его и повторите переход.');
  }

  async function transfer(target, options) {
    if (moving) return;
    const source = frames[active.key], mine = turn, key = shopKey(target);
    const { project, mode = '' } = options;
    const { host, loading } = shell();
    const stays = () => mine === turn && source.isConnected && active?.project === project;
    let next = frames[key], staged = null, header;
    function observe(ev) {
      if (ev.origin === location.origin && ev.source === staged?.contentWindow && ev.data?.type === 'bb-tool-bar') header = saidBar(ev.data);
    }
    moving = true;
    source.inert = true;
    loading.replaceChildren(el('p', {}, 'Передаю модель и карты…'));
    loading.hidden = false;
    try {
      const from = await adapter(source);
      if (!stays()) return;
      const packet = await from.capture(target.id, mode, packets.get(source));
      if (!stays()) return;
      // A refused import must not lose the source editor’s newly captured revision.
      packets.set(source, packet);
      if (!next) {
        next = staged = shopFrame(target, project, pageUrl(target, project));
        next.style.visibility = 'hidden';
        next.inert = true;
        window.addEventListener('message', observe);
        host.appendChild(next);
      }
      const into = await adapter(next);
      if (!stays()) return;
      await into.receive(packet, mode);
      if (!stays()) return;
      packets.set(next, packet);
      if (source !== next) {
        from.pause?.(true);
        source.hidden = true;
        source.dataset.parked = '1';
        frames[key] = next;
        if (header) bars[key] = header;
        next.dataset.loaded = '1';
        next.style.visibility = '';
        staged = null;
        openShop(target, { ...options, mode: '', exchanging: true });
        next.inert = false;
        into.pause?.(false);
      }
    } catch (e) {
      if (stays()) alert('Переход отменён. Исходная работа открыта.\n' + e.message);
    } finally {
      window.removeEventListener('message', observe);
      staged?.remove();
      if (source.isConnected) source.inert = false;
      if (stays() || active?.key === key && next?.dataset.loaded) loading.hidden = true;
      moving = false;
    }
  }

  function openShop(w, options = {}) {
    if (options.thing?.id && !options.card) options = { ...options, card: options.thing.id };
    const project = options.project || w.project || usual();
    if (!options.exchanging && active?.shop && active.project === project && project && frames[active.key]
      && active.shop.id !== w.id && exchangeable(active.shop) && exchangeable(w)
      && !options.tab && !options.operation && !options.open && !options.card && !options.reloadFrame) {
      return transfer(w, { ...options, project });
    }
    if (!options.exchanging && !releaseEditors((key, frame) => key === shopKey(w) && frame.dataset.project === (project || '')
      && !options.open && !options.card && !options.reloadFrame && frame.dataset.opened !== '1')) return;
    ++turn;
    showView();
    if (project) window.BBConnected.choose(project);
    if (options.thing !== undefined) things[shopKey(w)] = { project, item: options.thing };
    const prior = things[shopKey(w)];
    let thing = prior?.project === project ? prior.item : null;
    const cardInput = thing?.id && thing.id === options.card && options.open && options.sha256 && options.role
      ? { card: thing.id, open: options.open, role: options.role, sha256: options.sha256 } : null;
    active = { id: shopKey(w), project, page: null, key: shopKey(w), shop: w, thing, cardInput, memo: memoOf(w, project) };
    paintNav();
    const hasUi = hasScreen(w);
    const excluded = new Set(tools.filter(t => belongs(t, project)).flatMap(ownTools).flatMap(t => t.instead));
    const section = sectionOf(w, excluded);
    const heading = section[0]?.shop.title || w.title;
    const baseUiSrc = hasUi ? pageUrl(w, project) : null;
    // one button: the tool is read anew from the disk and its open tab is shown again; if it cannot be read, the tab still is
    // …but a page that can read its data by itself keeps the place, the choice and the search of the person: it is only asked to
    const refresh = async button => {
      if (hasUi && shopTabs.currentTab() === 'ui' && (bars[active.key] || {}).reads) { frames[active.key].contentWindow.postMessage({ type: 'bb-tool-refresh' }, window.location.origin); return; }
      if (w.release_on_close && !mayUnload(frames[active.key])) return;
      button.disabled = true;
      const mine = turn;  // he may have opened something else meanwhile
      const failed = await reloadPlugins(w);
      button.disabled = false;
      if (!failed || turn !== mine) return;
      again(failed);
    };
    let again = failed => { openShop(w, { tab: 'ops' }); bar(OPS, failed); };
    const chip = () => w.project_name || (project && projectName(project)) || '';
    /** ``now`` — the open tab; ``failed`` — why the tool was not read anew. */
    const bar = (now, failed = '') => {
      const said = (hasUi && bars[active.key]) || { chip: '', kind: 'switch', modes: [], active: '' }, own = said.modes.length > 0;
      const hasOps = !w.release_on_close || !!w.operations?.length;
      const grouped = section.length > 0;
      const parentModes = grouped && w.id !== section[0].shop.id ? options.parentModes || [] : said.modes;
      const tabs = parentModes.length ? section.slice(1) : section;
      const list = parentModes.length ? [...parentModes.slice(0, 1), ...tabs, ...parentModes.slice(1)]
        : grouped ? [...tabs] : [{ id: 'ui', title: (w.ui_title !== w.title && w.ui_title) || 'Экран' }];
      if (now === OPS || (hasOps && !own && !grouped)) list.push({ id: OPS, title: 'Операции и задания' });
      const modes = !hasUi || (!hasOps && !own && !grouped) ? null : {
        kind: said.kind, active: now === OPS ? OPS : own ? said.active : grouped ? 'shop:' + w.id : 'ui',
        modes: list, pick(id) {
          const tab = tabs.find(item => item.id === id);
          if (id === OPS) { showOpsTab(); return; }
          const target = tab?.shop || section[0]?.shop;
          if (target && target.id !== w.id) {
            // Sibling modes share the resource selected for this group, never another card's file.
            const selectedFile = options.thing?.id && options.thing.id === thing?.id && options.sha256
              ? { open: options.open, role: options.role, sha256: options.sha256 } : {};
            openShop(target, { project, thing, parentModes, mode: tab ? '' : id, ...selectedFile });
            return;
          }
          if (now === OPS) showUiTab();
          if (own && grouped && project && id !== said.active && frames[active.key]?.contentWindow.BBModeExchange) {
            transfer(w, { project, mode: id });
            return;
          }
          if (own && (said.gone || !bars[active.key])) wanted = id;
          else if (own) askMode(id);
        },
      };
      const here = active, selected = thing;
      const act = thing?.name && thing.id ? window.BBPackages?.toolMenu?.(project, thing, w.id,
        () => active === here && selected === thing && !shell().bar.hidden)
        : window.BBPackages?.resourcePicker?.(project, w, () => active === here && !shell().bar.hidden);
      paintBar({ title: heading }, failed ? { kind: 'failed', text: `не перечиталось: ${failed}` } : { kind: 'chip', text: said.chip || chip() }, { modes, refresh, act,
        apart: hasUi ? () => ({ url: `${baseUiSrc}${frames[here.key]?.dataset.at || ''}`, key: `${w.id} ${project || ''}`, fresh: Boolean(frames[here.key]?.dataset.at) }) : null,
        more: hasUi && hasOps && (own || grouped) && now !== OPS ? [['Операции и задания', () => showOpsTab(), 'Все операции инструмента и что они сделали']] : [] });
    };

    if (!hasUi) {
      shopTabs = {
        currentTab: () => 'ops',
        refresh: () => openShop(w, { tab: 'ops' }),
        barCame() { /* no page of its own: nothing to say */ },
        named: () => bar(OPS),
      };
      if (window.BBPlace) window.BBPlace.write({ kind: 'shop', id: w.id, project, tab: 'ops', title: w.title });
      bar(OPS);
      only('native');
      const { native } = shell();
      if (!project || !window.BBWorkbench) {
        native.replaceChildren(el('p', { class: 'cx-warn' }, project ? 'Панель мастерской не загрузилась.' : 'Нет подключённых проектов.'));
        return;
      }
      const root = window.BBWorkbench.panel({ projectId: project, tool: w, operation: options.operation, inputs: options.inputs, thing });
      native.replaceChildren(el('div', { class: 'tv-shop' }, w.about ? el('p', { class: 'wb-about' }, w.about) : null, root));
      native.scrollTop = 0;
      window.BBWorkbench.open(root.dataset.key);
      return;
    }

    let currentTab = options.tab === 'ops' && (!w.release_on_close || w.operations?.length) ? 'ops' : 'ui', toOpen = options.open || null, ofCard = options.card || '', wanted = options.mode || '';  // wanted — a mode chosen while the page is read anew
    const askMode = id => { frames[active.key].contentWindow.postMessage({ type: 'bb-tool-mode', id }, window.location.origin); };
    again = failed => { if (currentTab === 'ui') showUiTab(true); else showOpsTab(); bar(currentTab, failed); };

    const showUiTab = (forceReload = false) => {
      currentTab = 'ui';
      if (window.BBPlace) window.BBPlace.write({ kind: 'shop', id: w.id, project, tab: 'ui', title: w.title });
      const { host, loading } = shell();
      // Parked modes keep local undo stacks. releaseEditors disposes them together when leaving the workbench.
      Object.keys(frames).filter(key => key !== active.key && !frames[key].dataset.parked && frames[key].classList.contains('tv-shop-frame')).forEach(key => { frames[key].remove(); delete frames[key]; delete bars[key]; });
      let frame = frames[active.key];
      // the file to open goes into the address of the page, for that once
      const file = toOpen && window.BBPackages.place(toOpen);
      const context = ofCard && thing?.id === ofCard ? Object.entries({
        resource_kind: thing.kind, resource_id: thing.resource_id || options.resource_id, sha256: file && options.sha256, role: file && options.role,
      }).filter(([, value]) => value).map(([key, value]) => `&${key}=${encodeURIComponent(value)}`).join('') : '';
      const at = `${file ? `&open=${encodeURIComponent(`${file.root}:${file.path}`)}` : ''}${ofCard ? `&card=${encodeURIComponent(ofCard)}` : ''}${context}`;
      const targetSrc = `${baseUiSrc}${at}${forceReload || at ? `&_r=${Date.now()}` : ''}`;
      toOpen = null; ofCard = '';
      if (!frame || frame.dataset.baseSrc !== baseUiSrc) {
        if (frame) frame.remove();
        delete bars[active.key];
        frame = shopFrame(w, project, targetSrc);
        frames[active.key] = frame;
        host.appendChild(frame);
        waitForPage(frame, { title: w.title });
        tellIfEmpty(frame, w.title);
      } else if (forceReload || at || (frame.dataset.opened && !options.exchanging)) {
        packets.delete(frame);
        waitForPage(frame, { title: w.title });
        frame.src = targetSrc;
      }
      delete frame.dataset.parked;
      frame.dataset.opened = at ? '1' : '';
      frame.dataset.at = at;   // the window of its own shows the same file
      only('host');
      Object.entries(frames).forEach(([key, f]) => { f.hidden = key !== active.key; });
      loading.hidden = !!frame.dataset.loaded;
      bar('ui');
    };

    const showOpsTab = (operation = null, inputs = null) => {
      currentTab = 'ops';
      if (window.BBPlace) window.BBPlace.write({ kind: 'shop', id: w.id, project, tab: 'ops', title: w.title });
      only('native');
      bar(OPS);
      const { native } = shell();
      if (!project || !window.BBWorkbench) {
        native.replaceChildren(el('p', { class: 'cx-warn' }, project ? 'Панель мастерской не загрузилась.' : 'Нет подключённых проектов.'));
        return;
      }
      const root = window.BBWorkbench.panel({ projectId: project, tool: w,
        operation: typeof operation === 'string' ? operation : null, inputs, thing });
      native.replaceChildren(el('div', { class: 'tv-shop' }, w.about ? el('p', { class: 'wb-about' }, w.about) : null, root));
      native.scrollTop = 0;
      window.BBWorkbench.open(root.dataset.key);
    };

    // Loading an editor can send several bar updates. Don't detach a menu under the pointer.
    let pendingMenu = null;
    shopTabs = {
      named: () => bar(currentTab),  // the name of the project came after the tool was open
      barCame() {
        if (wanted && wanted !== bars[active.key].active) askMode(wanted);
        wanted = '';
        const menu = shell().bar.querySelector('.tv-thing[aria-expanded="true"]');
        if (!menu) { bar(currentTab); return; }
        if (pendingMenu === menu) return;
        pendingMenu = menu;
        const here = active;
        const observer = new MutationObserver(() => {
          observer.disconnect();
          pendingMenu = null;
          if (active === here && menu.isConnected) bar(currentTab);
        });
        observer.observe(menu, { attributes: true, attributeFilter: ['aria-expanded'] });
      },
      forThing(item) {
        things[active.key] = { project, item };
        active.cardInput = null;
        active.thing = thing = item;
        bar(currentTab);
      },
      showUi: showUiTab,
      showOps: showOpsTab,
      currentTab: () => currentTab,
      refresh: () => (currentTab === 'ui' ? showUiTab(true) : showOpsTab()),
    };
    if (currentTab === 'ops') showOpsTab(options.operation, options.inputs); else showUiTab(Boolean(options.reloadFrame));
  }

  // ---- stubs of future tools ---------------------------------------------------------------------------

  async function readStubs() {
    if (!window.BBStubs) return null;
    try { stubData = await window.BBStubs.load(); } catch (e) { /* the menu goes on without them */ }
    paintNav();
    return stubData;
  }

  async function showStubPage(key, group, paint) {
    if (!releaseEditors()) return;
    const mine = ++turn;
    showView();
    active = { id: key, project: null, page: null, key, group };
    only('native');
    const { native } = shell();
    paintBar({ title: 'Заглушки' }, { kind: 'stub', text: 'читаю список…' });
    let data = null;
    try { data = await window.BBStubs.load(); stubData = data; } catch (e) {
      if (mine !== turn) return;
      paintBar({ title: 'Заглушки' }, { kind: 'stopped', text: 'не открылись' });
      native.replaceChildren(el('p', { class: 'cx-warn' }, e.message));
      return;
    }
    if (mine !== turn) return;
    paint(data, native);
    native.scrollTop = 0;
    paintNav();
  }

  function openStub(id) {
    if (window.BBPlace) window.BBPlace.write({ kind: 'stub', id });
    return showStubPage(`stub:${id}`, null, (data, native) => {
      const stub = window.BBStubs.byId(data, id);
      if (!stub) { native.replaceChildren(el('p', { class: 'cx-warn' }, 'Такой заглушки нет: возможно, инструмент уже построен.')); return; }
      active.group = stub.group;
      paintBar({ title: stub.title }, { kind: 'stub', text: 'заглушка' },
        { act: el.action({ class: 'secondary small', on: { click: () => openStubs(stub.group) } }, 'Все заглушки') });
      native.replaceChildren(window.BBStubs.sheet(stub, { data, open: openStub }));
    });
  }

  function openStubs(groupName) {
    if (window.BBPlace) window.BBPlace.write({ kind: 'stubs', group: groupName || '' });
    return showStubPage(`stubs:${groupName || ''}`, groupName || null, (data, native) => {
      paintBar({ title: 'Будущие инструменты и функции' }, { kind: 'stub', text: 'заглушки' });
      native.replaceChildren(window.BBStubs.overview(data, openStub, groupName));
    });
  }

  async function restoreSavedPlace() {
    const saved = window.BBPlace && window.BBPlace.initial;
    // An open app is not restored: BBPlace keeps only its project (studio.js). Stubs are screens of the menu.
    if (!saved) return;
    if (saved.kind === 'stub' || saved.kind === 'stubs') {
      await readStubs();
      if (saved.kind === 'stub' && saved.id) openStub(saved.id);
      else openStubs(saved.group || '');
    }
  }

  function init() {
    document.addEventListener('click', ev => {
      const hit = ev.target.closest('.nav-item, .nav-project');
      if (hit && hit.dataset.view !== 'tool') document.querySelectorAll('.nav-tool.active').forEach(b => b.classList.remove('active'));
    });
    document.addEventListener('bb:projects', ev => {
      const said = active?.project && projectName(active.project);
      projects = ev.detail.map(x => ({ id: x.id, name: x.name }));
      paintNav();
      if (active?.shop && shopTabs && said !== (active.project && projectName(active.project))) shopTabs.named();
    });
    document.addEventListener('bb:soft-refresh', () => {
      if (!isShown() || !active) return;
      if (active.shop?.release_on_close && !mayUnload(frames[active.key])) return;
      if (active.shop && shopTabs && typeof shopTabs.refresh === 'function') {
        shopTabs.refresh();
      } else if (frames[active.key] && !frames[active.key].hidden) {
        const f = frames[active.key];
        f.src = f.getAttribute('src');
      }
    });
    for (const row of document.querySelectorAll('#studio-nav [data-sign]')) row.prepend(window.BBIcons.icon(row.dataset.sign));
    standAsLast();
    paintNav();
    readTools().then(restoreSavedPlace);
    readStubs();
    setInterval(() => { if (!document.hidden) { readTools(); if (!stubData) readStubs(); } }, NAV_MS);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
  window.BBTools = { open, openShop, openOwnerBin, shops: () => shops, reloadPlugins, refresh: readTools, hasPage, openStub, openStubs,
    places, openById };
})();
