(() => {
  'use strict';

  let currentProjectId = null;
  let allProjects = [];
  let allKits = [];
  let discoveredTools = [];
  let currentTasks = [];
  let activeTaskFilter = 'all';
  let taskSearchQuery = '';
  let activeDetailTask = null;

  let currentObjects = [];
  let activeDetailObject = null;

  let currentDocuments = [];
  let currentDoc = null; // { path, content, sha256, bytes, eol, bom }
  let currentDraftText = '';
  let isDocDirty = false;
  let docMode = 'read'; // 'read' | 'edit'
  let docSearchQuery = '';
  let draftSaveTimeout = null;
  let livePreviewTimeout = null;

  const $ = id => document.getElementById(id);

  // Persists the owner's current place across page reloads: the selected project or a menu screen.
  // An app (a tool, a workshop, a built-in screen) is not reopened after a reload, only the project it was
  // opened for: the owner may not want that app again (his wish 09.12.2026). An app opened outside a project
  // leaves the place as it was. Places of an app saved earlier are read the same way.
  const PLACE_KEY = 'bb_studio_place_v1', PROJECT_KEY = 'bb_studio_project_v1';
  const APP_KINDS = ['tool', 'builtin', 'shop'];
  const asPlace = place => {
    if (!place || typeof place !== 'object' || typeof place.kind !== 'string') return null;
    if (!APP_KINDS.includes(place.kind)) return place;
    return typeof place.project === 'string' && place.project ? { kind: 'project', projectId: place.project } : null;
  };
  const readPlace = () => {
    try {
      const raw = window.localStorage.getItem(PLACE_KEY);
      return asPlace(raw ? JSON.parse(raw) : null);
    } catch (e) { return null; }
  };
  let placeRestoring = 0;
  const placeFromUrl = () => {
    try {
      const q = new URLSearchParams(window.location.search);
      const project = q.get('project');
      if (project) return { kind: 'project', projectId: project, tab: q.get('tab') || '' };
      const view = q.get('view');
      if (view) return { kind: 'view', view };
    } catch (e) { /* no URL support */ }
    return null;
  };
  const initialPlace = placeFromUrl() || readPlace();
  // Where he worked in each project last, for «Продолжить» on the main page (home.js): { project: { at, place: { kind, title, at, … } } }.
  const BEEN_KEY = 'bb_studio_been_v1';
  const readBeen = () => { try { return JSON.parse(window.localStorage.getItem(BEEN_KEY)) || {}; } catch (e) { return {}; } };
  window.BBPlace = {
    initial: initialPlace,
    read: readPlace,
    been: readBeen,
    /** He is in this project now, and in this place of it when one is named. */
    remember(project, place) {
      if (placeRestoring > 0 || !project) return;
      const been = readBeen(), now = Date.now();
      been[project] = { place: null, ...been[project], at: now, ...(place && place.title ? { place: { ...place, at: now } } : {}) };
      try { window.localStorage.setItem(BEEN_KEY, JSON.stringify(been)); } catch (e) { /* private mode */ }
    },
    write(place) {
      if (place && APP_KINDS.includes(place.kind)) this.remember(place.project, place);
      else if (place && place.kind === 'project') this.remember(place.projectId);
      place = asPlace(place);
      if (place && place.kind === 'project') try { window.localStorage.setItem(PROJECT_KEY, place.projectId); } catch (e) { /* private mode */ }
      if (placeRestoring > 0 || !place) return;
      // a screen of the menu is opened over a project or over none: a reload keeps that too
      if (place.kind !== 'project') place = { ...place, project: (window.BBConnected && window.BBConnected.current()) || null };
      try { window.localStorage.setItem(PLACE_KEY, JSON.stringify(place)); } catch (e) { /* private mode */ }
    },
    /** The project of an address that is cleared once it has led there (book.js): a reload stays in it. */
    settle(project) {
      try {
        window.localStorage.setItem(PROJECT_KEY, project);
        window.localStorage.setItem(PLACE_KEY, JSON.stringify({ kind: 'project', projectId: project }));
      } catch (e) { /* private mode */ }
    },
    /** The project he worked with last: the place itself may be a screen of the menu since. */
    project() { try { return window.localStorage.getItem(PROJECT_KEY); } catch (e) { return null; } },
    async withRestore(fn) {
      placeRestoring++;
      try { return await fn(); } finally { placeRestoring--; }
    },
  };

  let projectLoadGeneration = 0;

  const LEGACY_PROJECT_VIEWS = ['tasks', 'objects', 'docs', 'graph', 'tools', 'inspector3d', 'kits', 'questions', 'canon'];

  function updateLegacyProjectContext() {
    const project = allProjects.find(item => item.id === currentProjectId);
    const label = project ? `Проект старых экранов: ${project.name}` : 'Проект старых экранов не выбран';
    for (const view of LEGACY_PROJECT_VIEWS) {
      const section = $(`view-${view}`);
      const title = section && section.querySelector('.section-title');
      if (!title) continue;
      let context = section.querySelector('.legacy-project-context');
      if (!context) {
        context = document.createElement('span');
        context.className = 'legacy-project-context';
        context.setAttribute('role', 'status');
      }
      let row = title.parentElement;
      if (!row.classList.contains('legacy-title-row')) {
        const next = document.createElement('div');
        next.className = 'legacy-title-row';
        row.insertBefore(next, title);
        next.append(title);
        row = next;
      }
      row.append(context);
      context.textContent = label;
    }
  }

  // Mermaid is a large, optional renderer. Keep it off the initial page load.
  let mermaidLoadPromise = null;
  let mermaidInitialized = false;

  function initializeMermaid() {
    if (!window.mermaid) throw new Error('Библиотека Mermaid не запустилась.');
    if (!mermaidInitialized) {
      window.mermaid.initialize({
        startOnLoad: false,
        theme: 'dark',
        securityLevel: 'strict',
        fontFamily: 'inherit'
      });
      mermaidInitialized = true;
    }
    return window.mermaid;
  }

  function loadMermaid() {
    if (window.mermaid) {
      try {
        return Promise.resolve(initializeMermaid());
      } catch (err) {
        return Promise.reject(err);
      }
    }
    if (mermaidLoadPromise) return mermaidLoadPromise;

    mermaidLoadPromise = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = '/static/vendor/mermaid.min.js';
      script.async = true;
      script.addEventListener('load', () => {
        try {
          resolve(initializeMermaid());
        } catch (err) {
          mermaidLoadPromise = null;
          script.remove();
          reject(err);
        }
      }, { once: true });
      script.addEventListener('error', () => {
        script.remove();
        mermaidLoadPromise = null;
        reject(new Error('Не удалось загрузить библиотеку Mermaid.'));
      }, { once: true });
      document.head.appendChild(script);
    });

    return mermaidLoadPromise;
  }

  // Initialize Marked (BB-03: strict security mode)
  if (window.marked) {
    marked.setOptions({
      gfm: true,
      breaks: true
    });
  }

  // HTML sanitizer for rendered Markdown (BB-03).
  // Allowlist, not blocklist: unknown elements are unwrapped to their text,
  // dangerous containers are dropped, and URLs must use a safe scheme.
  // DOMParser builds an inert document: nothing loads or runs while we clean it.
  const SANITIZE_ALLOWED_TAGS = new Set([
    'a', 'abbr', 'b', 'blockquote', 'br', 'code', 'del', 'details', 'div', 'em',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'i', 'img', 'input', 'kbd', 'li',
    'mark', 'ol', 'p', 'pre', 's', 'span', 'strong', 'sub', 'summary', 'sup',
    'table', 'tbody', 'td', 'tfoot', 'th', 'thead', 'tr', 'u', 'ul'
  ]);
  const SANITIZE_DROP_TAGS = new Set([
    'script', 'style', 'iframe', 'frame', 'frameset', 'object', 'embed', 'applet',
    'template', 'noscript', 'svg', 'math', 'link', 'meta', 'base', 'form',
    'textarea', 'select', 'button', 'video', 'audio', 'source', 'track'
  ]);
  const SANITIZE_ALLOWED_ATTRS = {
    '*': new Set(['class', 'id', 'title', 'align']),
    a: new Set(['href']),
    img: new Set(['src', 'alt', 'width', 'height']),
    input: new Set(['type', 'checked', 'disabled']),
    td: new Set(['colspan', 'rowspan']),
    th: new Set(['colspan', 'rowspan'])
  };

  function isSafeUrl(value, forImage) {
    const v = (value || '').trim();
    if (!v) return false;
    if (forImage && /^data:image\/(png|jpe?g|gif|webp);base64,/i.test(v)) return true;
    let url;
    try { url = new URL(v, window.location.href); } catch (e) { return false; }
    const allowed = forImage ? ['http:', 'https:'] : ['http:', 'https:', 'mailto:'];
    return allowed.includes(url.protocol);
  }

  function sanitizeHtml(rawHtml) {
    if (!rawHtml) return '';
    const doc = new DOMParser().parseFromString(`<div>${rawHtml}</div>`, 'text/html');
    const root = doc.body.firstElementChild;
    if (!root) return '';

    const walk = (node) => {
      for (const child of Array.from(node.childNodes)) {
        if (child.nodeType === Node.COMMENT_NODE) { child.remove(); continue; }
        if (child.nodeType !== Node.ELEMENT_NODE) continue;
        const tag = child.tagName.toLowerCase();
        if (SANITIZE_DROP_TAGS.has(tag)) { child.remove(); continue; }
        if (!SANITIZE_ALLOWED_TAGS.has(tag)) {
          walk(child);
          child.replaceWith(...Array.from(child.childNodes));
          continue;
        }
        const allowed = SANITIZE_ALLOWED_ATTRS[tag] || new Set();
        for (const attr of Array.from(child.attributes)) {
          const name = attr.name.toLowerCase();
          const keep = SANITIZE_ALLOWED_ATTRS['*'].has(name) || allowed.has(name);
          if (!keep) { child.removeAttribute(attr.name); continue; }
          if ((name === 'href' && !isSafeUrl(attr.value, false)) ||
              (name === 'src' && !isSafeUrl(attr.value, true))) {
            child.removeAttribute(attr.name);
          }
        }
        if (tag === 'input' && (child.getAttribute('type') || '').toLowerCase() !== 'checkbox') {
          child.remove();
          continue;
        }
        if (tag === 'input') child.setAttribute('disabled', '');
        if (tag === 'a') child.setAttribute('rel', 'noopener noreferrer');
        walk(child);
      }
    };
    walk(root);
    return root.innerHTML;
  }

  async function api(path, options = {}) {
    options.headers = options.headers || {};
    if (!options.headers['Content-Type'] && !(options.body instanceof FormData)) {
      options.headers['Content-Type'] = 'application/json';
    }
    // The owner session is an HttpOnly cookie set by /auth/bootstrap; it is
    // sent automatically on same-origin requests and is never readable here.
    const res = await fetch(path, options);
    if (res.status === 401) signInAgain();
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      const detailMsg = typeof err.detail === 'object' ? (err.detail.message || JSON.stringify(err.detail)) : (err.detail || 'Ошибка API');
      const errorObj = new Error(detailMsg);
      errorObj.status = res.status;
      errorObj.payload = err;
      throw errorObj;
    }
    return res.json();
  }

  function showSignInRequired() {
    if (document.documentElement.dataset.mobileDevice === 'true') {
      location.replace('/pair');
      return;
    }
    if (document.getElementById('signin-required-banner')) return;
    const banner = document.createElement('div');
    banner.id = 'signin-required-banner';
    banner.setAttribute('role', 'alert');
    banner.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:10000;padding:14px 18px;' +
      'background:#7f1d1d;color:#fff;font-size:0.95rem;text-align:center;';
    banner.textContent = 'Вход не выполнен. Запустите BuildBible ещё раз тем ярлыком, которым обычно запускаете, — ' +
      'он выполнит вход; работающая Студия при этом не перезапустится.';
    document.body.appendChild(banner);
  }

  // The session ended while the page was open (the Studio was restarted): sign in again by itself
  // where the owner allowed it, and only then ask for the shortcut.
  let signingIn = null;
  function signInAgain() {
    if (!signingIn) {
      signingIn = (async () => {
        let sess = null;
        try { sess = await (await fetch('/api/session')).json(); } catch (e) { /* the Studio is not there */ }
        if (!(await signInLocally(sess))) showSignInRequired();
      })();
    }
    return signingIn;
  }

  // The owner may allow signing in from this computer without the launcher (buildbible local-signin on).
  // Then the page signs itself in and reloads; the time of the last try stops a reload loop, and a
  // later restart of the Studio may sign the same tab in again.
  async function signInLocally(sess) {
    if (!sess || !sess.local_signin) return false;
    const last = Number(sessionStorage.getItem('bb-local-signin-tried') || 0);
    if (Date.now() - last < 20000) return false;
    sessionStorage.setItem('bb-local-signin-tried', String(Date.now()));
    try {
      const res = await fetch('/auth/local', { method: 'POST' });
      if (res.status !== 204) return false;
      location.reload();
      return true;
    } catch (e) { return false; }
  }

  async function init() {
    setupNav();  // before the first wait: the main page is opened at once (connected.js)
    const shown = () => document.querySelector('.view-section.active'), first = shown();
    try {
      const sess = await api('/api/session');
      if (!sess || (!sess.is_owner && !sess.mobile)) {
        if (!(await signInLocally(sess))) showSignInRequired();
        return;
      }
      if (sess.public_gateway) document.documentElement.dataset.publicGateway = 'true';
      if (sess.mobile) {
        document.documentElement.dataset.mobileDevice = 'true';
        ['btn-snip', 'btn-duty'].forEach(id => {
          const control = $(id);
          if (control) control.hidden = true;
        });
      }
      sessionStorage.removeItem('bb-local-signin-tried');
    } catch (e) {
      console.warn('Session initialization warning:', e);
    }

    setupTaskControls();
    setupObjectControls();
    setupRigDiagnosticControls();
    setupQuestionControls();
    setupCanonView();
    setupECCControls();
    setupDocControls();
    setupModals();
    setupGlobalShortcuts();
    const saved = window.BBPlace && window.BBPlace.initial;
    const item = saved && saved.kind === 'view' && saved.view && saved.view !== 'connected' && saved.view !== 'tool'
      ? document.querySelector(`.nav-item[data-view="${CSS.escape(saved.view)}"]`) : null;
    const reopen = () => window.BBPlace.withRestore(() => item.click());
    const legacy = item && item.closest('.nav-legacy');  // an old screen needs the old list of projects, any other does not wait for it
    if (item && !legacy && shown() === first) reopen();  // what he has opened himself meanwhile stays
    await loadProjects();
    await loadKits();
    await loadInstalledTools();
    if (legacy && shown() === first) reopen();
  }

  // ---------------------------------------------------------------------------
  // Global Navigation & Projects
  // ---------------------------------------------------------------------------
  function setupNav() {
    const nav = $('studio-nav');
    const toggle = $('nav-toggle');
    const projectSelect = $('project-select');
    const actions = $('header-controls');
    const content = document.querySelector('main.studio-content');
    const narrow = window.matchMedia('(max-width: 600px)');
    const setMenu = open => {
      nav.classList.toggle('nav-open', open);
      toggle.setAttribute('aria-expanded', String(open));
      content.inert = open;
    };
    const placeActions = () => {
      setMenu(false);
      if (narrow.matches) $('nav-actions').append(actions);
      else toggle.before(actions);
    };
    placeActions();
    narrow.addEventListener('change', placeActions);
    toggle.addEventListener('click', () => setMenu(!nav.classList.contains('nav-open')));
    $('project-switch').addEventListener('beforetoggle', e => { if (e.newState === 'open') setMenu(false); });  // one list at a time
    // On a phone long explanations are cut to a line or two (studio.css); a tap on one shows it in full.
    document.addEventListener('click', e => {
      if (!narrow.matches || e.target.closest('a, button, input, select, textarea, label')) return;
      const text = e.target.closest('.section-desc, .pj-source, .mt-summary, .push-state, .wb-about, .wb-note');
      if (text && (text.scrollHeight > text.clientHeight + 1 || text.classList.contains('is-unclamped'))) {
        text.classList.toggle('is-unclamped');
      }
    });
    nav.addEventListener('click', e => {
      if (e.isTrusted && narrow.matches &&
          e.target.closest('.nav-project, .nav-item, .nav-tool')) setMenu(false);
    });
    document.addEventListener('keydown', e => {
      if (e.defaultPrevented || e.key !== 'Escape' || !nav.classList.contains('nav-open')) return;
      if (document.querySelector('dialog:modal')) return;
      e.preventDefault();
      setMenu(false);
      toggle.focus();
    });

    const navItems = document.querySelectorAll('.nav-item[data-view]'); // the others open a window over the screen
    navItems.forEach(item => {
      item.addEventListener('click', () => {
        navItems.forEach(n => n.classList.remove('active'));
        item.classList.add('active');
        const viewName = item.dataset.view;
        showView(viewName);
      });
    });

    projectSelect.addEventListener('change', e => selectProject(e.target.value));

    $('btn-refresh').addEventListener('click', async () => {
      await loadProjects();
      await loadKits();
      await loadInstalledTools();
      if (window.BBTools && window.BBTools.refresh) await window.BBTools.refresh();
      document.dispatchEvent(new CustomEvent('bb:soft-refresh'));
    });

    const btnRefreshObjects = $('btn-refresh-objects');
    if (btnRefreshObjects) {
      btnRefreshObjects.addEventListener('click', () => {
        if (currentProjectId) loadObjects(currentProjectId);
      });
    }

    const btnDetectTools = $('btn-detect-tools');
    if (btnDetectTools) {
      btnDetectTools.addEventListener('click', async () => {
        btnDetectTools.disabled = true;
        btnDetectTools.textContent = '⏳ Сканирование...';
        try {
          discoveredTools = await api('/api/tools/detect', { method: 'POST' });
          renderInstalledTools();
        } catch (err) {
          alert('Ошибка сканирования ПК: ' + err.message);
        } finally {
          btnDetectTools.disabled = false;
          btnDetectTools.textContent = '↻ Пересканировать ПК';
        }
      });
    }

    const btnRefreshGraph = $('btn-refresh-graph');
    if (btnRefreshGraph) {
      btnRefreshGraph.addEventListener('click', () => {
        if (currentProjectId) loadGraph(currentProjectId);
      });
    }
  }

  function showView(viewName) {
    document.querySelectorAll('.view-section').forEach(s => s.classList.remove('active'));
    const target = $(`view-${viewName}`);
    if (target) target.classList.add('active');

    // External embeds load only when their view is opened.
    if (target) {
      target.querySelectorAll('iframe[data-src]').forEach(frame => {
        if (!frame.getAttribute('src')) frame.setAttribute('src', frame.dataset.src);
      });
    }

    document.querySelectorAll('.nav-item').forEach(n => {
      n.classList.toggle('active', n.dataset.view === viewName);
    });

    if (viewName && viewName !== 'tool' && viewName !== 'connected' && window.BBPlace) {
      window.BBPlace.write({ kind: 'view', view: viewName });
    }

    if (viewName === 'feedback' && window.BBFeedback) {
      window.BBFeedback.render(api);
    } else if (viewName === 'start' && window.BBFirstSteps) {
      window.BBFirstSteps.render();
    } else if (viewName === 'ecc') {
      loadECCView();
    } else {
      loadLegacy(viewName);
    }
  }

  /** What one of the old screens shows of the old project. Read when that screen is open: a browser keeps six requests at a
   * time, and five long ones nobody looks at held up the list of projects and the main page. */
  function loadLegacy(viewName) {
    if (viewName === 'projects') renderProjectsList();
    else if (viewName === 'kits') renderKitsList();
    else if (viewName === 'inspector3d') window.dispatchEvent(new CustomEvent('buildbible-view-3d', { detail: { projectId: currentProjectId } }));
    else if (!currentProjectId) return;
    else if (viewName === 'tasks') loadTasks(currentProjectId);
    else if (viewName === 'objects') loadObjects(currentProjectId);
    else if (viewName === 'docs') loadDocs(currentProjectId);
    else if (viewName === 'graph') { loadTasks(currentProjectId); loadGraph(currentProjectId); }  // a press on the graph opens a task
    else if (viewName === 'tools') loadToolsAssembler(currentProjectId);
    else if (viewName === 'questions') loadQuestionsView(currentProjectId);
    else if (viewName === 'canon') loadCanonView(currentProjectId);
  }


  function switchNavView(viewName) {
    document.querySelectorAll('.nav-item').forEach(n => {
      n.classList.toggle('active', n.dataset.view === viewName);
    });

    if (viewName && viewName !== 'tool' && viewName !== 'connected' && window.BBPlace) {
      window.BBPlace.write({ kind: 'view', view: viewName });
    }
    showView(viewName);
  }

  function selectProject(projectId) {
    if (!projectId) return;
    if (projectId === currentProjectId) return;
    // BB-07: Save dirty draft before switching project context
    if (currentDoc && isDocDirty) {
      saveDraftToStorage();
    }
    currentProjectId = projectId;
    currentDoc = null;
    currentDraftText = '';
    isDocDirty = false;
    const select = $('project-select');
    if (select.value !== projectId) {
      select.value = projectId;
    }
    onProjectChanged();
  }

  async function loadProjects() {
    try {
      allProjects = await api('/api/projects');
      const select = $('project-select');
      select.innerHTML = '';

      if (allProjects.length === 0) {
        select.innerHTML = '<option value="">Нет проектов</option>';
        currentProjectId = null;
        updateLegacyProjectContext();
        renderProjectsList();
        return;
      }

      allProjects.forEach(p => {
        const opt = document.createElement('option');
        opt.value = p.id;
        opt.textContent = p.name;
        select.appendChild(opt);
      });

      if (!currentProjectId || !allProjects.some(p => p.id === currentProjectId)) {
        currentProjectId = allProjects[0].id;
      }
      select.value = currentProjectId;
      onProjectChanged();
    } catch (err) {
      console.error('Failed to load projects', err);
    }
  }

  function onProjectChanged() {
    ++projectLoadGeneration;
    updateLegacyProjectContext();
    renderProjectsList();
    renderKitsList();
    const open = document.querySelector('.view-section.active');
    if (open) loadLegacy(open.id.replace('view-', ''));
  }

  function renderProjectsList() {
    const grid = $('projects-grid');
    if (!grid) return;
    grid.innerHTML = '';
    if (allProjects.length === 0) {
      grid.innerHTML = '<p style="color: var(--text-muted)">Создайте первый проект, чтобы начать работу.</p>';
      return;
    }

    allProjects.forEach(p => {
      const isSelected = p.id === currentProjectId;
      const card = document.createElement('div');
      card.className = `card clickable ${isSelected ? 'selected' : ''}`;
      
      card.innerHTML = `
        <div class="card-header">
          <h4 class="card-title">${escapeHtml(p.name)}</h4>
          <span class="brand-badge">${escapeHtml(p.kind)}</span>
        </div>
        <div class="card-meta">Корень: ${escapeHtml(p.root_path)}</div>
        <div class="card-body">${escapeHtml(p.description || 'Без описания')}</div>
        <div class="card-meta">Комплекты: ${p.kits.join(', ') || 'базовый'}</div>
        <div class="card-acts" style="display: flex; gap: 8px; margin-top: 6px;">
          <button class="secondary btn-card-tasks" style="font-size: 0.8rem; padding: 4px 10px;">Задачи →</button>
          <button class="secondary btn-card-docs" style="font-size: 0.8rem; padding: 4px 10px;">Документы →</button>
          <button class="secondary btn-card-graph" style="font-size: 0.8rem; padding: 4px 10px;">Граф →</button>
        </div>
      `;

      card.addEventListener('click', (e) => {
        selectProject(p.id);
        if (e.target.classList.contains('btn-card-tasks')) {
          switchNavView('tasks');
        } else if (e.target.classList.contains('btn-card-docs')) {
          switchNavView('docs');
        } else if (e.target.classList.contains('btn-card-graph')) {
          switchNavView('graph');
        }
      });

      grid.appendChild(card);
    });
  }

  // ---------------------------------------------------------------------------
  // Tasks & Progress (Interactive Queue & Verifiable Stages)
  // ---------------------------------------------------------------------------
  function setupTaskControls() {
    const pills = document.querySelectorAll('#tasks-filter-pills .filter-pill');
    pills.forEach(pill => {
      pill.addEventListener('click', () => {
        pills.forEach(p => p.classList.remove('active'));
        pill.classList.add('active');
        activeTaskFilter = pill.dataset.filter || 'all';
        renderTasks();
      });
    });

    const searchInput = $('tasks-search');
    if (searchInput) {
      searchInput.addEventListener('input', (e) => {
        taskSearchQuery = e.target.value.trim().toLowerCase();
        renderTasks();
      });
    }

    const btnRefreshTasks = $('btn-refresh-tasks');
    if (btnRefreshTasks) {
      btnRefreshTasks.addEventListener('click', () => {
        if (currentProjectId) loadTasks(currentProjectId);
      });
    }

    // Task Detail modal close
    const btnCloseDetail = $('btn-close-task-detail');
    if (btnCloseDetail) {
      btnCloseDetail.addEventListener('click', () => {
        $('modal-task-detail').classList.remove('open');
        activeDetailTask = null;
      });
    }

    // Status dropdown in detail modal
    const statusSelect = $('detail-task-status-select');
    if (statusSelect) {
      statusSelect.addEventListener('change', async (e) => {
        if (!activeDetailTask || !currentProjectId) return;
        const newStatus = e.target.value;
        try {
          await api(`/api/projects/${currentProjectId}/tasks/${activeDetailTask.id}`, {
            method: 'PUT',
            body: JSON.stringify({ status: newStatus })
          });
          activeDetailTask.status = newStatus;
          $('detail-task-badge').className = `task-badge ${newStatus}`;
          $('detail-task-badge').textContent = newStatus;
          await loadTasks(currentProjectId);
        } catch (err) {
          alert('Ошибка обновления статуса: ' + err.message);
        }
      });
    }

    // Add stage inline
    const btnAddStage = $('btn-add-stage');
    if (btnAddStage) {
      btnAddStage.addEventListener('click', async () => {
        if (!activeDetailTask || !currentProjectId) return;
        const nameInput = $('input-new-stage-name');
        const criteriaInput = $('input-new-stage-criteria');
        const name = nameInput.value.trim();
        const criteria = criteriaInput.value.trim();
        if (!name) {
          alert('Укажите название этапа.');
          return;
        }

        try {
          await api(`/api/projects/${currentProjectId}/tasks/${activeDetailTask.id}/stages`, {
            method: 'POST',
            body: JSON.stringify({ name, criteria })
          });
          nameInput.value = '';
          criteriaInput.value = '';
          await refreshActiveDetailTask();
          await loadTasks(currentProjectId);
        } catch (err) {
          alert('Ошибка добавления этапа: ' + err.message);
        }
      });
    }

    // Move task up / down
    const btnMoveUp = $('btn-task-move-up');
    const btnMoveDown = $('btn-task-move-down');
    if (btnMoveUp) {
      btnMoveUp.addEventListener('click', () => moveTask(activeDetailTask?.id, 'up'));
    }
    if (btnMoveDown) {
      btnMoveDown.addEventListener('click', () => moveTask(activeDetailTask?.id, 'down'));
    }

    // Open Note Modal
    const btnTaskNoteOpen = $('btn-task-note-open');
    if (btnTaskNoteOpen) {
      btnTaskNoteOpen.addEventListener('click', () => {
        if (!activeDetailTask) return;
        $('modal-task-note').classList.add('open');
        $('task-note-text').focus();
      });
    }

    // Cancel Note Modal
    const btnCancelNote = $('btn-cancel-task-note');
    if (btnCancelNote) {
      btnCancelNote.addEventListener('click', () => {
        $('modal-task-note').classList.remove('open');
      });
    }

    // Submit Note Form
    const formTaskNote = $('form-task-note');
    if (formTaskNote) {
      formTaskNote.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (!activeDetailTask || !currentProjectId) return;
        const text = $('task-note-text').value.trim();
        if (!text) return;

        try {
          await api(`/api/projects/${currentProjectId}/tasks/${activeDetailTask.id}/notes`, {
            method: 'POST',
            body: JSON.stringify({ note: text, text: text, author: 'Владелец', actor_id: 'owner' })
          });
          $('modal-task-note').classList.remove('open');
          $('form-task-note').reset();
          await refreshActiveDetailTask();
          await loadTasks(currentProjectId);
        } catch (err) {
          alert('Ошибка записи заметки: ' + err.message);
        }
      });
    }
  }

  async function loadTasks(projectId, gen = projectLoadGeneration) {
    const list = $('tasks-list');
    if (!list) return;
    try {
      const data = await api(`/api/projects/${projectId}/tasks`);
      if (gen !== projectLoadGeneration) return;
      currentTasks = data;
      renderTasks();
    } catch (err) {
      if (gen !== projectLoadGeneration) return;
      list.innerHTML = `<p style="color: var(--status-blocked)">Ошибка загрузки задач: ${escapeHtml(err.message)}</p>`;
    }
  }

  function renderTasks() {
    const list = $('tasks-list');
    if (!list) return;

    // Update filter counter pills
    const counts = { all: currentTasks.length, in_progress: 0, backlog: 0, review: 0, blocked: 0, done: 0 };
    currentTasks.forEach(t => {
      if (counts[t.status] !== undefined) counts[t.status]++;
    });

    $('cnt-all').textContent = counts.all;
    $('cnt-progress').textContent = counts.in_progress;
    $('cnt-backlog').textContent = counts.backlog;
    $('cnt-review').textContent = counts.review;
    $('cnt-blocked').textContent = counts.blocked;
    $('cnt-done').textContent = counts.done;

    // Filter tasks
    const filtered = currentTasks.filter(t => {
      const matchFilter = activeTaskFilter === 'all' || t.status === activeTaskFilter;
      const fullText = `${t.title} ${t.intent || ''} ${t.acceptance_criteria || ''}`.toLowerCase();
      const matchQuery = !taskSearchQuery || fullText.includes(taskSearchQuery);
      return matchFilter && matchQuery;
    });

    list.innerHTML = '';
    if (filtered.length === 0) {
      list.innerHTML = `<p style="color: var(--text-muted); padding: 16px;">${
        taskSearchQuery || activeTaskFilter !== 'all' ? 'Нет задач, соответствующих фильтру.' : 'В этом проекте пока нет задач.'
      }</p>`;
      return;
    }

    filtered.forEach(t => {
      const entry = document.createElement('article');
      entry.className = `task-entry ${t.status === 'review' ? 'waits-owner' : ''}`;
      
      const totalStages = t.stages ? t.stages.length : 0;
      const completedStages = totalStages > 0 ? t.stages.filter(s => s.is_completed).length : 0;
      const pct = totalStages > 0 ? Math.round((completedStages / totalStages) * 100) : (t.status === 'done' ? 100 : 0);

      const statusLabels = {
        backlog: 'Не начато',
        in_progress: 'В работе',
        review: 'На приёмке',
        blocked: 'Заблокировано',
        done: 'Выполнено'
      };

      entry.innerHTML = `
        <button type="button" class="task-main">
          <span class="task-status s-${t.status}">${statusLabels[t.status] || t.status}</span>
          <div class="task-info">
            <span class="task-title">${escapeHtml(t.title)}</span>
            <span class="task-desc">${escapeHtml(t.acceptance_criteria || t.intent || 'Без описания')}</span>
          </div>
          <div class="task-progress-mini">
            <span class="task-progress-text">${totalStages > 0 ? `${completedStages}/${totalStages}` : `${pct}%`}</span>
            <div class="progress-bar-container" style="width: 80px;">
              <div class="progress-bar-fill" style="width: ${pct}%;"></div>
            </div>
          </div>
        </button>
        <div class="task-actions">
          <button type="button" class="icon-btn btn-task-up" title="Выше в очереди">↑</button>
          <button type="button" class="icon-btn btn-task-down" title="Ниже в очереди">↓</button>
        </div>
      `;

      // Open task detail
      entry.querySelector('.task-main').addEventListener('click', () => {
        openTaskDetail(t);
      });

      // Move Up / Down
      entry.querySelector('.btn-task-up').addEventListener('click', (e) => {
        e.stopPropagation();
        moveTask(t.id, 'up');
      });
      entry.querySelector('.btn-task-down').addEventListener('click', (e) => {
        e.stopPropagation();
        moveTask(t.id, 'down');
      });

      list.appendChild(entry);
    });
  }

  async function moveTask(taskId, direction) {
    if (!currentProjectId || !taskId) return;
    try {
      await api(`/api/projects/${currentProjectId}/tasks/${taskId}/move`, {
        method: 'POST',
        body: JSON.stringify({ direction })
      });
      await loadTasks(currentProjectId);
    } catch (err) {
      alert('Ошибка перемещения задачи: ' + err.message);
    }
  }

  function openTaskDetail(task) {
    activeDetailTask = task;
    $('detail-task-title').textContent = task.title;
    $('detail-task-badge').className = `task-badge ${task.status}`;
    $('detail-task-badge').textContent = task.status;
    $('detail-task-status-select').value = task.status;
    $('detail-task-acceptance').textContent = task.acceptance_criteria || task.intent || 'Критерии не указаны.';

    renderDetailStages(task);
    $('modal-task-detail').classList.add('open');
  }

  async function refreshActiveDetailTask() {
    if (!activeDetailTask || !currentProjectId) return;
    try {
      const tasks = await api(`/api/projects/${currentProjectId}/tasks`);
      currentTasks = tasks;
      const found = tasks.find(t => t.id === activeDetailTask.id);
      if (found) {
        activeDetailTask = found;
        renderDetailStages(found);
      }
    } catch (err) {
      console.error('Failed to refresh detail task', err);
    }
  }

  function renderDetailStages(task) {
    const list = $('detail-stages-list');
    list.innerHTML = '';

    const stages = task.stages || [];
    const total = stages.length;
    const completed = stages.filter(s => s.is_completed).length;
    const pct = total > 0 ? Math.round((completed / total) * 100) : (task.status === 'done' ? 100 : 0);

    $('detail-task-progress-pct').textContent = `${pct}% (${completed}/${total})`;
    $('detail-progress-bar-fill').style.width = `${pct}%`;

    if (stages.length === 0) {
      list.innerHTML = '<p style="color: var(--text-muted); font-size: 0.82rem; padding: 6px;">У этой задачи пока нет разбивки на этапы.</p>';
      return;
    }

    stages.forEach(st => {
      const stageTitle = st.title || st.name || st.stage_id;
      const stageCriteria = st.evidence_summary || st.criteria || st.verification_criteria || '';

      const row = document.createElement('div');
      row.className = `stage-row ${st.is_completed ? 'completed' : ''}`;
      row.innerHTML = `
        <input type="checkbox" ${st.is_completed ? 'checked' : ''} aria-label="Этап ${escapeHtml(stageTitle)}">
        <div class="stage-info">
          <span class="stage-name">${escapeHtml(stageTitle)}</span>
          ${stageCriteria ? `<span class="stage-criteria">${escapeHtml(stageCriteria)}</span>` : ''}
        </div>
      `;

      const chk = row.querySelector('input[type="checkbox"]');
      chk.addEventListener('change', async () => {
        try {
          await api(`/api/projects/${currentProjectId}/tasks/${task.id}/stages/${st.stage_id}`, {
            method: 'PUT',
            body: JSON.stringify({ is_completed: chk.checked })
          });
          st.is_completed = chk.checked;
          row.classList.toggle('completed', chk.checked);
          await refreshActiveDetailTask();
          renderTasks();
        } catch (err) {
          chk.checked = !chk.checked;
          alert('Ошибка обновления этапа: ' + err.message);
        }
      });

      list.appendChild(row);
    });
  }

  // ---------------------------------------------------------------------------
  // Objects, Revisions & Annotations (Package 4)
  // ---------------------------------------------------------------------------
  async function loadObjects(projectId, gen = projectLoadGeneration) {
    try {
      const data = await api(`/api/projects/${projectId}/objects`);
      if (gen !== projectLoadGeneration) return;
      currentObjects = data;
      renderObjectsList();
    } catch (err) {
      if (gen !== projectLoadGeneration) return;
      console.error('Failed to load objects', err);
    }
  }

  function renderObjectsList() {
    const grid = $('objects-grid');
    if (!grid) return;
    grid.innerHTML = '';

    if (!currentObjects || currentObjects.length === 0) {
      grid.innerHTML = '<p style="color: var(--text-muted); padding: 12px;">В этом проекте пока нет зарегистрированных объектов. Нажмите «＋ Создать объект».</p>';
      return;
    }

    currentObjects.forEach(obj => {
      const card = document.createElement('div');
      card.className = 'card clickable';

      const icon = obj.kind === 'asset_3d' ? '🎮' :
                   obj.kind === 'source_blend' ? '🎨' :
                   obj.kind === 'cad_part' ? '⚙️' :
                   obj.kind === 'screen_ui' ? '🖥️' : '📄';

      const revCount = (obj.revisions || []).length;
      const latestRev = (obj.revisions || [])[revCount - 1];
      const revBadge = latestRev ? `v${latestRev.version_number} (${latestRev.revision_id})` : 'нет ревизий';
      const checksumText = latestRev && latestRev.checksum_sha256 ? latestRev.checksum_sha256 : '—';
      const sizeKb = latestRev && latestRev.metadata && latestRev.metadata.size_bytes ? Math.round(latestRev.metadata.size_bytes / 1024) + ' KB' : '—';

      card.innerHTML = `
        <div class="card-header">
          <h4 class="card-title">${icon} ${escapeHtml(obj.name)}</h4>
          <span class="detail-badge">${escapeHtml(obj.kind)}</span>
        </div>
        <div class="card-body">${escapeHtml(obj.description || 'Без описания')}</div>
        <div class="card-meta">${latestRev ? 'Версия ' + escapeHtml(String(latestRev.version_number)) : 'Нет версий'} · ${sizeKb}</div>
        <details class="object-ids">
          <summary>Идентификаторы и контрольная сумма</summary>
          <div>ID <code>${escapeHtml(obj.object_id)}</code></div>
          <div>Ревизия <code>${escapeHtml(revBadge)}</code></div>
          <div>SHA <code>${escapeHtml(checksumText)}</code></div>
        </details>
        <div style="display: flex; gap: 8px; margin-top: 10px;">
          <button class="secondary btn-obj-detail" style="font-size: 0.8rem; padding: 4px 10px;">Детали и ревизии ↗</button>
          ${obj.kind === 'asset_3d' ? '<button class="primary btn-obj-3d" style="font-size: 0.8rem; padding: 4px 10px;">3D Инспектор 🎮</button>' : ''}
        </div>
      `;

      card.querySelector('.object-ids').addEventListener('click', e => e.stopPropagation());
      card.querySelector('.btn-obj-detail')?.addEventListener('click', (e) => {
        e.stopPropagation();
        openObjectDetail(obj);
      });

      card.querySelector('.btn-obj-3d')?.addEventListener('click', (e) => {
        e.stopPropagation();
        switchNavView('inspector3d');
        window.dispatchEvent(new CustomEvent('buildbible-view-3d', {
          detail: {
            projectId: currentProjectId,
            objectId: obj.object_id,
            revisionId: latestRev ? latestRev.revision_id : null,
            filePath: latestRev ? latestRev.source_path : null
          }
        }));
      });

      card.addEventListener('click', () => {
        openObjectDetail(obj);
      });

      grid.appendChild(card);
    });
  }

  async function openObjectDetail(obj) {
    activeDetailObject = obj;
    $('detail-object-kind').textContent = obj.kind;
    $('detail-object-name').textContent = obj.name;
    $('detail-object-desc').textContent = obj.description || 'Назначение и требования к объекту.';

    // Populate revisions timeline
    renderRevisionsTimeline(obj);

    // Populate diff dropdowns
    const selA = $('diff-select-reva');
    const selB = $('diff-select-revb');
    if (selA && selB) {
      selA.innerHTML = '';
      selB.innerHTML = '';
      (obj.revisions || []).forEach(r => {
        const optA = document.createElement('option');
        optA.value = r.revision_id;
        optA.textContent = `v${r.version_number} (${r.revision_id})`;
        const optB = optA.cloneNode(true);
        selA.appendChild(optA);
        selB.appendChild(optB);
      });
      if ((obj.revisions || []).length >= 2) {
        selA.selectedIndex = 0;
        selB.selectedIndex = obj.revisions.length - 1;
      }
    }

    // Load annotations
    await loadObjectAnnotations(obj.object_id);

    // Show modal
    setObjTab('revisions');
    $('modal-object-detail').classList.add('open');
  }

  function renderRevisionsTimeline(obj) {
    const list = $('object-revisions-list');
    if (!list) return;
    list.innerHTML = '';

    const revisions = obj.revisions || [];
    if (revisions.length === 0) {
      list.innerHTML = '<p style="color: var(--text-muted); font-size: 0.82rem;">Ревизий ещё нет.</p>';
      return;
    }

    revisions.forEach(rev => {
      const item = document.createElement('div');
      item.className = 'stage-row';
      const sizeKb = rev.metadata && rev.metadata.size_bytes ? Math.round(rev.metadata.size_bytes / 1024) + ' KB' : '—';
      const createdStr = rev.created_at ? new Date(rev.created_at).toLocaleString() : '—';

      item.innerHTML = `
        <div style="font-weight: 700; color: var(--brand); font-size: 0.9rem; min-width: 48px;">v${rev.version_number}</div>
        <div class="stage-info" style="flex: 1;">
          <div style="font-size: 0.85rem; font-weight: 600;">${escapeHtml(rev.revision_id)} — <code>${escapeHtml(rev.source_path)}</code></div>
          <div style="font-size: 0.75rem; color: var(--text-muted); margin-top: 2px;">
            SHA: <code>${escapeHtml(rev.checksum_sha256)}</code> | ${sizeKb} | ${createdStr}
          </div>
          ${rev.metadata && rev.metadata.notes ? `<div style="font-size: 0.78rem; color: var(--text-main); margin-top: 4px;">📝 ${escapeHtml(rev.metadata.notes)}</div>` : ''}
        </div>
      `;
      list.appendChild(item);
    });
  }

  async function loadObjectAnnotations(objectId) {
    const list = $('object-annotations-list');
    if (!list) return;
    list.innerHTML = '<p style="color: var(--text-muted); font-size: 0.82rem;">Загрузка аннотаций...</p>';

    try {
      const annots = await api(`/api/projects/${currentProjectId}/objects/${objectId}/annotations`);
      list.innerHTML = '';
      if (!annots || annots.length === 0) {
        list.innerHTML = '<p style="color: var(--text-muted); font-size: 0.82rem;">Аннотаций и замечаний пока нет. Оставьте комментарий ниже.</p>';
        return;
      }

      annots.forEach(ann => {
        const item = document.createElement('div');
        item.className = 'stage-row';
        const dateStr = ann.created_at ? new Date(ann.created_at).toLocaleTimeString() : '';
        const coordsStr = ann.coordinates ? ` [${JSON.stringify(ann.coordinates)}]` : '';

        item.innerHTML = `
          <div style="font-size: 1.1rem; line-height: 1;">💬</div>
          <div class="stage-info" style="flex: 1;">
            <div style="font-size: 0.82rem; color: var(--text-muted);">
              <b>${escapeHtml(ann.author)}</b> (${escapeHtml(ann.target_type)}${escapeHtml(coordsStr)}) · ${dateStr}
            </div>
            <div style="font-size: 0.85rem; color: var(--text-main); margin-top: 2px;">${escapeHtml(ann.content)}</div>
          </div>
          <span class="task-badge ${ann.status === 'resolved' ? 'done' : 'in_progress'}">${escapeHtml(ann.status)}</span>
        `;
        list.appendChild(item);
      });
    } catch (err) {
      list.innerHTML = `<p style="color: var(--color-error); font-size: 0.82rem;">Ошибка загрузки: ${escapeHtml(err.message)}</p>`;
    }
  }

  function setObjTab(tabName) {
    ['revisions', 'diff', 'annotations'].forEach(t => {
      const btn = $(`tab-obj-${t}`);
      const pane = $(`pane-obj-${t}`);
      if (btn) btn.classList.toggle('active', t === tabName);
      if (pane) pane.style.display = (t === tabName) ? 'block' : 'none';
    });
  }

  function setupObjectControls() {
    $('tab-obj-revisions')?.addEventListener('click', () => setObjTab('revisions'));
    $('tab-obj-diff')?.addEventListener('click', () => setObjTab('diff'));
    $('tab-obj-annotations')?.addEventListener('click', () => setObjTab('annotations'));

    $('btn-close-object-detail')?.addEventListener('click', () => {
      $('modal-object-detail').classList.remove('open');
      activeDetailObject = null;
    });

    $('btn-calc-diff')?.addEventListener('click', async () => {
      if (!activeDetailObject || !currentProjectId) return;
      const revA = $('diff-select-reva')?.value;
      const revB = $('diff-select-revb')?.value;
      const resultBox = $('object-diff-result');
      if (!revA || !revB) return;

      resultBox.textContent = 'Вычисление различий...';
      try {
        const diff = await api(`/api/projects/${currentProjectId}/objects/${activeDetailObject.object_id}/diff?rev_a=${revA}&rev_b=${revB}`);
        resultBox.textContent = JSON.stringify(diff, null, 2);
      } catch (err) {
        resultBox.textContent = 'Ошибка вычисления различий: ' + err.message;
      }
    });

    $('form-add-annotation')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!activeDetailObject || !currentProjectId) return;
      const input = $('input-annotation-text');
      const content = input.value.trim();
      if (!content) return;

      try {
        await api(`/api/projects/${currentProjectId}/objects/${activeDetailObject.object_id}/annotations`, {
          method: 'POST',
          body: JSON.stringify({
            content,
            revision_id: activeDetailObject.current_revision_id,
            author: 'owner',
            target_type: 'general'
          })
        });
        input.value = '';
        await loadObjectAnnotations(activeDetailObject.object_id);
      } catch (err) {
        alert('Ошибка добавления аннотации: ' + err.message);
      }
    });

    $('btn-add-revision')?.addEventListener('click', async () => {
      if (!activeDetailObject || !currentProjectId) return;
      const sourcePath = prompt('Укажите относительный путь к обновленному файлу на диске:', activeDetailObject.revisions?.[0]?.source_path || '');
      if (!sourcePath) return;

      const notes = prompt('Краткое примечание к ревизии (например: исправление сетки плеча):', 'Ручное обновление ассета');

      try {
        await api(`/api/projects/${currentProjectId}/objects/${activeDetailObject.object_id}/revisions`, {
          method: 'POST',
          body: JSON.stringify({
            source_path: sourcePath,
            metadata: { notes: notes || '' }
          })
        });
        const updated = await api(`/api/projects/${currentProjectId}/objects/${activeDetailObject.object_id}`);
        activeDetailObject = updated;
        renderRevisionsTimeline(updated);
        await loadObjects(currentProjectId);
        alert('Новая неизменяемая ревизия успешно зарегистрирована!');
      } catch (err) {
        alert('Ошибка создания ревизии: ' + err.message);
      }
    });

    $('btn-add-review-pkg')?.addEventListener('click', async () => {
      if (!activeDetailObject || !currentProjectId) return;
      const title = prompt('Название пакета приёмки (Review Package):', `Приёмка объекта ${activeDetailObject.name}`);
      if (!title) return;

      try {
        const pkg = await api(`/api/projects/${currentProjectId}/objects/${activeDetailObject.object_id}/reviews`, {
          method: 'POST',
          body: JSON.stringify({
            revision_id: activeDetailObject.current_revision_id || 'rev_1',
            title,
            summary: 'Формальный пакет приёмки для проверки владельцем',
            checks: [{ check_id: 'auto_lint', passed: true }]
          })
        });
        alert(`Пакет приёмки "${pkg.title}" (ID: ${pkg.package_id}) успешно создан в статусе "pending"!`);
      } catch (err) {
        alert('Ошибка создания пакета приёмки: ' + err.message);
      }
    });

    // New Object Modal
    $('btn-new-object')?.addEventListener('click', () => {
      if (!currentProjectId) {
        alert('Сначала выберите проект.');
        return;
      }
      $('modal-new-object').classList.add('open');
      $('new-obj-id').focus();
    });

    $('btn-cancel-new-object')?.addEventListener('click', () => {
      $('modal-new-object').classList.remove('open');
    });

    $('form-new-object')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const object_id = $('new-obj-id').value.trim();
      const name = $('new-obj-name').value.trim();
      const kind = $('new-obj-kind').value;
      const description = $('new-obj-desc').value.trim();

      try {
        await api(`/api/projects/${currentProjectId}/objects`, {
          method: 'POST',
          body: JSON.stringify({ object_id, name, kind, description })
        });
        $('modal-new-object').classList.remove('open');
        $('form-new-object').reset();
        await loadObjects(currentProjectId);
      } catch (err) {
        alert('Ошибка создания объекта: ' + err.message);
      }
    });
  }

  // ---------------------------------------------------------------------------
  // 3D Rig Diagnostic & Character Rig Gate (Package 5)
  // ---------------------------------------------------------------------------
  function setupRigDiagnosticControls() {
    const btnDiag = $('btn-run-shoulder-diag');
    const modal = $('modal-rig-diagnostic');
    const btnClose = $('btn-close-rig-diag');

    if (btnClose && modal) {
      btnClose.addEventListener('click', () => modal.classList.remove('open'));
    }

    ['shoulder', 'profile', 'subset'].forEach(t => {
      $(`tab-diag-${t}`)?.addEventListener('click', () => {
        ['shoulder', 'profile', 'subset'].forEach(other => {
          $(`tab-diag-${other}`)?.classList.toggle('active', other === t);
          const pane = $(`pane-diag-${other}`);
          if (pane) pane.style.display = (other === t) ? 'block' : 'none';
        });
      });
    });

    if (btnDiag && modal) {
      btnDiag.addEventListener('click', async () => {
        if (!currentProjectId) {
          alert('Сначала выберите проект.');
          return;
        }
        modal.classList.add('open');
        const contentBox = $('diag-shoulder-content');
        const profBox = $('diag-profile-content');
        contentBox.textContent = 'Выполнение проверки скелета и деформации плечевого пояса...';

        try {
          const diag = await api(`/api/projects/${currentProjectId}/characters/diagnose`);
          const badge = $('diag-badge-risk');
          if (badge) {
            badge.textContent = `РИСК: ${diag.shoulder_deformation_risk}`;
            badge.className = `detail-badge ${diag.shoulder_deformation_risk === 'LOW' ? 'done' : diag.shoulder_deformation_risk === 'MEDIUM' ? 'in_progress' : 'blocked'}`;
          }

          let reasonsHtml = (diag.risk_reasons || []).map(r => `<li>${escapeHtml(r)}</li>`).join('');
          contentBox.innerHTML = `
            <div style="margin-bottom: 8px;"><b>Персонаж:</b> ${escapeHtml(diag.character_name)} (<code>${escapeHtml(diag.model_path)}</code>)</div>
            <div style="margin-bottom: 8px;"><b>Костей в скелете:</b> ${diag.total_bones} | <b>Измеренный рост:</b> ${diag.measured_height_m} м</div>
            <div style="margin-bottom: 8px;"><b>Симметрия плеч:</b> ${diag.symmetry_verified ? '✓ Подтверждена' : '✗ Асимметрия'}</div>
            <div style="margin-bottom: 8px;"><b>Ключица слева:</b> <code>${escapeHtml(diag.clavicle_left || 'нет')}</code> | <b>справа:</b> <code>${escapeHtml(diag.clavicle_right || 'нет')}</code></div>
            <div style="margin-bottom: 8px;"><b>Сохранение мастер-рига:</b> ${diag.master_rig_preserved ? '✓ Полный риг защищён от потерь' : '✗ Урезано'}</div>
            <div style="margin-top: 12px; font-weight: 600;">Выводы проверки деформаций:</div>
            <ul style="margin: 6px 0 0 20px;">${reasonsHtml}</ul>
          `;

          const prof = await api(`/api/projects/${currentProjectId}/characters/rig-profile`);
          profBox.textContent = JSON.stringify(prof, null, 2);
        } catch (err) {
          contentBox.textContent = 'Ошибка выполнения диагностики: ' + err.message;
        }
      });
    }

    $('btn-run-subset-closure')?.addEventListener('click', async () => {
      if (!currentProjectId) return;
      const input = $('diag-subset-input');
      const resultBox = $('diag-subset-result');
      const raw = input.value.split(',').map(s => s.trim()).filter(Boolean);
      if (raw.length === 0) return;

      resultBox.textContent = 'Замыкание предков...';
      try {
        const res = await api(`/api/projects/${currentProjectId}/characters/subset`, {
          method: 'POST',
          body: JSON.stringify({ selected_bones: raw })
        });
        resultBox.textContent = JSON.stringify(res, null, 2);
      } catch (err) {
        resultBox.textContent = 'Ошибка замыкания: ' + err.message;
      }
    });
  }

  // ---------------------------------------------------------------------------
  // Documents & Markdown Editor
  // ---------------------------------------------------------------------------
  function setupDocControls() {
    // Reading vs Editing mode buttons
    $('btn-doc-read-mode').addEventListener('click', () => setDocMode('read'));
    $('btn-doc-edit-mode').addEventListener('click', () => setDocMode('edit'));

    // Save button
    $('btn-doc-save').addEventListener('click', saveCurrentDoc);

    // Diff button
    $('btn-doc-diff').addEventListener('click', openDiffModal);
    $('btn-close-diff').addEventListener('click', () => $('modal-diff').classList.remove('open'));

    // Catalog search
    $('doc-search').addEventListener('input', (e) => {
      docSearchQuery = e.target.value.trim().toLowerCase();
      renderDocCatalog();
    });

    // Refresh docs
    $('btn-refresh-docs').addEventListener('click', () => {
      if (currentProjectId) loadDocs(currentProjectId);
    });

    // New doc modal
    $('btn-new-doc').addEventListener('click', () => {
      if (!currentProjectId) {
        alert('Сначала выберите проект.');
        return;
      }
      $('modal-new-doc').classList.add('open');
      $('new-doc-path').focus();
    });
    $('btn-cancel-new-doc').addEventListener('click', () => {
      $('modal-new-doc').classList.remove('open');
    });
    $('form-new-doc').addEventListener('submit', async (e) => {
      e.preventDefault();
      const path = $('new-doc-path').value.trim();
      const title = $('new-doc-title').value.trim();
      if (!path) return;

      try {
        await api(`/api/projects/${currentProjectId}/documents`, {
          method: 'POST',
          body: JSON.stringify({
            path,
            title: title || path.split('/').pop().replace('.md', ''),
            content: `# ${title || path}\n\nДокумент создан в BuildBible Studio.\n`
          })
        });
        $('modal-new-doc').classList.remove('open');
        $('form-new-doc').reset();
        await loadDocs(currentProjectId);
        await loadDocument(currentProjectId, path);
        setDocMode('edit');
      } catch (err) {
        alert('Ошибка создания документа: ' + err.message);
      }
    });

    // Textarea editing & auto-backup to localStorage
    const sourceArea = $('source');
    sourceArea.addEventListener('input', () => {
      currentDraftText = sourceArea.value;
      const isDirty = currentDoc && currentDraftText !== currentDoc.content;
      setDocDirty(isDirty);
      updateTableOfContents(currentDraftText);

      clearTimeout(draftSaveTimeout);
      draftSaveTimeout = setTimeout(() => {
        saveDraftToStorage();
      }, 300);

      clearTimeout(livePreviewTimeout);
      livePreviewTimeout = setTimeout(() => {
        if (docMode === 'edit') {
          renderDocContent(currentDraftText);
        }
      }, 150);
    });

    // Format toolbar buttons
    document.querySelectorAll('.format-toolbar button[data-format]').forEach(btn => {
      btn.addEventListener('click', () => {
        const fmt = btn.dataset.format;
        applyMarkdownFormat(fmt);
      });
    });

    setupPaneResizers();
  }

  function setupPaneResizers() {
    const fileNav = $('file-nav');
    const notesPanel = $('notes-panel');
    const resizerLeft = $('resizer-left');
    const resizerRight = $('resizer-right');
    const btnToggleToc = $('btn-toggle-toc');
    const btnToggleTocPanel = $('btn-toggle-toc-panel');

    // Restore saved widths
    const savedLeftWidth = localStorage.getItem('buildbible_file_nav_width');
    if (savedLeftWidth && fileNav) {
      fileNav.style.width = `${savedLeftWidth}px`;
    }

    const savedRightWidth = localStorage.getItem('buildbible_notes_panel_width');
    if (savedRightWidth && notesPanel) {
      notesPanel.style.width = `${savedRightWidth}px`;
    }

    const savedCollapsed = localStorage.getItem('buildbible_notes_panel_collapsed') === '1';
    if (savedCollapsed) {
      setNotesPanelCollapsed(true);
    }

    function setNotesPanelCollapsed(collapsed) {
      if (!notesPanel) return;
      notesPanel.classList.toggle('collapsed', collapsed);
      if (resizerRight) resizerRight.style.display = collapsed ? 'none' : 'block';
      if (btnToggleTocPanel) {
        btnToggleTocPanel.classList.toggle('active', !collapsed);
        btnToggleTocPanel.textContent = collapsed ? '📑 Оглавление' : '📑 Оглавление ✓';
      }
      localStorage.setItem('buildbible_notes_panel_collapsed', collapsed ? '1' : '0');
    }

    if (btnToggleToc) {
      btnToggleToc.addEventListener('click', () => setNotesPanelCollapsed(true));
    }
    if (btnToggleTocPanel) {
      btnToggleTocPanel.addEventListener('click', () => {
        const isCollapsed = notesPanel.classList.contains('collapsed');
        setNotesPanelCollapsed(!isCollapsed);
      });
    }

    // Left resizer drag
    if (resizerLeft && fileNav) {
      let isDragging = false;
      let startX = 0;
      let startWidth = 0;

      resizerLeft.addEventListener('mousedown', (e) => {
        isDragging = true;
        startX = e.clientX;
        startWidth = fileNav.getBoundingClientRect().width;
        resizerLeft.classList.add('resizing');
        document.body.style.cursor = 'col-resize';
        document.body.style.userSelect = 'none';
      });

      window.addEventListener('mousemove', (e) => {
        if (!isDragging) return;
        const dx = e.clientX - startX;
        const newWidth = Math.max(160, Math.min(600, startWidth + dx));
        fileNav.style.width = `${newWidth}px`;
      });

      window.addEventListener('mouseup', () => {
        if (!isDragging) return;
        isDragging = false;
        resizerLeft.classList.remove('resizing');
        document.body.style.cursor = '';
        document.body.style.userSelect = '';
        localStorage.setItem('buildbible_file_nav_width', Math.round(fileNav.getBoundingClientRect().width));
      });
    }

    // Right resizer drag
    if (resizerRight && notesPanel) {
      let isDragging = false;
      let startX = 0;
      let startWidth = 0;

      resizerRight.addEventListener('mousedown', (e) => {
        isDragging = true;
        startX = e.clientX;
        startWidth = notesPanel.getBoundingClientRect().width;
        resizerRight.classList.add('resizing');
        document.body.style.cursor = 'col-resize';
        document.body.style.userSelect = 'none';
      });

      window.addEventListener('mousemove', (e) => {
        if (!isDragging) return;
        const dx = startX - e.clientX;
        const newWidth = Math.max(180, Math.min(750, startWidth + dx));
        notesPanel.style.width = `${newWidth}px`;
      });

      window.addEventListener('mouseup', () => {
        if (!isDragging) return;
        isDragging = false;
        resizerRight.classList.remove('resizing');
        document.body.style.cursor = '';
        document.body.style.userSelect = '';
        localStorage.setItem('buildbible_notes_panel_width', Math.round(notesPanel.getBoundingClientRect().width));
      });
    }

    // Editor / Preview Split resizer drag
    const resizerSplit = $('resizer-split');
    const sourcePanel = $('source-panel');
    const docBody = $('document-body');

    const savedSplitWidth = localStorage.getItem('buildbible_editor_split_width');
    if (savedSplitWidth && sourcePanel) {
      sourcePanel.style.width = `${savedSplitWidth}px`;
    }

    if (resizerSplit && sourcePanel && docBody) {
      let isDragging = false;
      let startX = 0;
      let startWidth = 0;

      resizerSplit.addEventListener('mousedown', (e) => {
        isDragging = true;
        startX = e.clientX;
        startWidth = sourcePanel.getBoundingClientRect().width;
        resizerSplit.classList.add('resizing');
        document.body.style.cursor = 'col-resize';
        document.body.style.userSelect = 'none';
      });

      window.addEventListener('mousemove', (e) => {
        if (!isDragging) return;
        const dx = e.clientX - startX;
        const totalWidth = docBody.clientWidth;
        const newWidth = Math.max(220, Math.min(totalWidth - 220, startWidth + dx));
        sourcePanel.style.width = `${newWidth}px`;
      });

      window.addEventListener('mouseup', () => {
        if (!isDragging) return;
        isDragging = false;
        resizerSplit.classList.remove('resizing');
        document.body.style.cursor = '';
        document.body.style.userSelect = '';
        localStorage.setItem('buildbible_editor_split_width', Math.round(sourcePanel.getBoundingClientRect().width));
      });
    }
  }

  function setDocMode(mode) {
    docMode = mode;
    const btnRead = $('btn-doc-read-mode');
    const btnEdit = $('btn-doc-edit-mode');
    const sourcePanel = $('source-panel');
    const readingPane = $('reading-pane');
    const resizerSplit = $('resizer-split');
    const previewHeader = $('preview-header-bar');

    if (mode === 'read') {
      btnRead.classList.add('active');
      btnEdit.classList.remove('active');
      sourcePanel.style.display = 'none';
      if (resizerSplit) resizerSplit.style.display = 'none';
      if (previewHeader) previewHeader.style.display = 'none';
      readingPane.style.display = 'flex';
      renderDocContent(currentDraftText);
    } else {
      btnRead.classList.remove('active');
      btnEdit.classList.add('active');
      sourcePanel.style.display = 'flex';
      if (resizerSplit) resizerSplit.style.display = 'block';
      if (previewHeader) previewHeader.style.display = 'flex';
      readingPane.style.display = 'flex';
      $('source').value = currentDraftText;
      renderDocContent(currentDraftText);
      $('source').focus();
    }
  }

  function setDocDirty(dirty) {
    isDocDirty = dirty;
    const stateEl = $('doc-state');
    const btnSave = $('btn-doc-save');
    if (dirty) {
      stateEl.textContent = '● Есть несохранённые изменения';
      stateEl.classList.add('dirty');
      btnSave.disabled = false;
    } else {
      stateEl.textContent = '✓ Файл на диске';
      stateEl.classList.remove('dirty');
      btnSave.disabled = true;
    }
  }

  function getDraftKey(projectId, filePath) {
    return `buildbible-draft:${projectId}:${filePath}`;
  }

  function saveDraftToStorage() {
    if (!currentProjectId || !currentDoc) return;
    const key = getDraftKey(currentProjectId, currentDoc.path);
    try {
      if (isDocDirty) {
        localStorage.setItem(key, JSON.stringify({
          content: currentDraftText,
          savedAt: new Date().toISOString()
        }));
      } else {
        localStorage.removeItem(key);
      }
    } catch (e) {
      console.warn('LocalStorage draft backup failed', e);
    }
  }

  function applyMarkdownFormat(format) {
    setDocMode('edit');
    const area = $('source');
    const start = area.selectionStart;
    const end = area.selectionEnd;
    const selected = area.value.substring(start, end);

    let prefix = '', suffix = '', placeholder = '';

    switch (format) {
      case 'h2':
        prefix = '\n## ';
        suffix = '\n';
        placeholder = 'Заголовок 2';
        break;
      case 'h3':
        prefix = '\n### ';
        suffix = '\n';
        placeholder = 'Заголовок 3';
        break;
      case 'bold':
        prefix = '**';
        suffix = '**';
        placeholder = 'жирный текст';
        break;
      case 'italic':
        prefix = '*';
        suffix = '*';
        placeholder = 'курсив';
        break;
      case 'list':
        prefix = '\n- ';
        suffix = '\n';
        placeholder = 'Пункт списка';
        break;
      case 'table':
        prefix = '\n| Колонка 1 | Колонка 2 |\n|---|---|\n| Данные 1 | Данные 2 |\n';
        suffix = '';
        placeholder = '';
        break;
      case 'link': {
        const url = prompt('Введите URL или относительный путь:', '');
        if (!url) return;
        prefix = '[';
        suffix = `](${url})`;
        placeholder = 'текст ссылки';
        break;
      }
      case 'code':
        prefix = '\n```\n';
        suffix = '\n```\n';
        placeholder = 'код';
        break;
      case 'mermaid':
        prefix = '\n```mermaid\ngraph TD\n  A[Старт] --> B[В процессе]\n  B --> C[Финиш]\n```\n';
        suffix = '';
        placeholder = '';
        break;
      default:
        return;
    }

    const replacement = prefix + (selected || placeholder) + suffix;
    area.setRangeText(replacement, start, end, 'select');
    area.dispatchEvent(new Event('input'));
    area.focus();
  }

  async function loadDocs(projectId, gen = projectLoadGeneration) {
    const list = $('doc-list');
    list.innerHTML = '<p style="color: var(--text-muted); font-size: 0.85rem; padding: 12px;">Загрузка документов...</p>';

    try {
      // Query canonical documents (excluding raw binary, build artifacts)
      const data = await api(`/api/projects/${projectId}/documents?mode=canonical`);
      if (gen !== projectLoadGeneration) return;
      currentDocuments = data;
      renderDocCatalog();

      // Automatically open the first document if none opened or not in list
      if (currentDocuments.length > 0) {
        const docToOpen = currentDoc && currentDocuments.some(d => d.path === currentDoc.path)
          ? currentDoc.path
          : (currentDocuments.find(d => d.path.toUpperCase().includes('README'))?.path || currentDocuments[0].path);
        
        await loadDocument(projectId, docToOpen);
      }
    } catch (err) {
      if (gen !== projectLoadGeneration) return;
      list.innerHTML = `<p style="color: var(--status-blocked); padding: 12px;">Ошибка: ${escapeHtml(err.message)}</p>`;
    }
  }

  function getDocCategory(path) {
    if (!path.includes('/')) return 'Библия: канон и основы';
    const parts = path.split('/');
    if (parts[0] === 'docs' && parts.length === 2) return 'Библия: канон и основы';
    if (parts.some(p => p === 'art')) return 'Графика и 3D (Art)';
    if (parts.some(p => p === 'workbench')) return 'Рабочая среда (Workbench)';
    if (parts.some(p => p === 'process' || p === 'systems' || p === 'architecture')) return 'Процесс и Архитектура';
    return 'Прочие документы';
  }

  function renderDocCatalog() {
    const list = $('doc-list');
    list.innerHTML = '';

    if (currentDocuments.length === 0) {
      list.innerHTML = '<p style="color: var(--text-muted); font-size: 0.85rem; padding: 12px;">В проекте нет Markdown документов.</p>';
      return;
    }

    const filtered = currentDocuments.filter(d => {
      if (!docSearchQuery) return true;
      return (d.path + ' ' + (d.title || '')).toLowerCase().includes(docSearchQuery);
    });

    if (filtered.length === 0) {
      list.innerHTML = '<p style="color: var(--text-muted); font-size: 0.85rem; padding: 12px;">Под фильтр ничего не попало.</p>';
      return;
    }

    // Group documents
    const groups = {};
    filtered.forEach(d => {
      const cat = getDocCategory(d.path);
      if (!groups[cat]) groups[cat] = [];
      groups[cat].push(d);
    });

    for (const [groupName, docs] of Object.entries(groups)) {
      const groupEl = document.createElement('div');
      groupEl.className = 'doc-group';
      groupEl.textContent = groupName;
      list.appendChild(groupEl);

      docs.forEach(d => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = `doc-link ${currentDoc && currentDoc.path === d.path ? 'active' : ''}`;
        btn.innerHTML = `
          <span>${escapeHtml(d.title || d.path.split('/').pop())}</span>
          <small>${escapeHtml(d.path)}</small>
        `;

        btn.addEventListener('click', () => {
          document.querySelectorAll('.doc-link').forEach(l => l.classList.remove('active'));
          btn.classList.add('active');
          loadDocument(currentProjectId, d.path);
        });

        list.appendChild(btn);
      });
    }
  }

  async function loadDocument(projectId, filePath) {
    if (isDocDirty) {
      if (!confirm('В документе есть несохранённые изменения. Перейти к другому файлу?')) {
        return;
      }
    }

    const preview = $('preview');
    preview.innerHTML = '<p style="color: var(--text-muted)">Загрузка документа...</p>';

    try {
      const data = await api(`/api/projects/${projectId}/files/content?path=${encodeURIComponent(filePath)}`);
      currentDoc = {
        projectId: projectId,
        path: filePath,
        content: data.content,
        sha256: data.sha256 || '0000000000',
        bytes: data.bytes || data.content.length,
        eol: data.eol || 'LF',
        bom: data.bom || false
      };

      currentDraftText = currentDoc.content;
      $('source').value = currentDraftText;
      setDocDirty(false);

      // Check for unsaved local draft in localStorage
      const draftKey = getDraftKey(projectId, filePath);
      try {
        const savedDraft = JSON.parse(localStorage.getItem(draftKey) || 'null');
        if (savedDraft && savedDraft.content && savedDraft.content !== currentDoc.content) {
          if (confirm('Для этого документа найден несохранённый локальный черновик. Восстановить его в редакторе?')) {
            currentDraftText = savedDraft.content;
            $('source').value = currentDraftText;
            setDocDirty(true);
            setDocMode('edit');
          }
        }
      } catch (e) {}

      // Update footer metadata
      $('source-path').textContent = filePath;
      $('source-meta').textContent = `${currentDoc.eol} · ${(currentDoc.bytes / 1024).toFixed(1)} КБ · SHA ${currentDoc.sha256.slice(0, 10)}`;

      if (docMode === 'read') {
        renderDocContent(currentDraftText);
      }
      updateTableOfContents(currentDraftText);
      renderDocCatalog();
    } catch (err) {
      preview.innerHTML = `<p style="color: var(--status-blocked)">Ошибка загрузки: ${escapeHtml(err.message)}</p>`;
    }
  }

  function renderDocContent(content) {
    const preview = $('preview');
    if (!preview) return;

    if (!content) {
      preview.innerHTML = '<p style="color: var(--text-muted)">Документ пуст.</p>';
      updateTableOfContents('');
      return;
    }

    if (window.marked) {
      preview.innerHTML = sanitizeHtml(marked.parse(content));
      if ($('view-docs')?.classList.contains('active')
          && preview.querySelector('pre code.language-mermaid, pre code.lang-mermaid')) {
        processInlineMermaid(preview);
      }
      updateTableOfContents(content);
    } else {
      preview.innerHTML = `<pre><code>${escapeHtml(content)}</code></pre>`;
      updateTableOfContents(content);
    }
  }

  function updateTableOfContents(text) {
    const tocBox = $('toc');
    if (!tocBox) return;
    tocBox.innerHTML = '';

    if (!text) {
      tocBox.innerHTML = '<p style="color: var(--text-muted); font-size: 0.8rem;">Оглавление пусто</p>';
      return;
    }

    const lines = text.split('\n');
    const headings = [];
    lines.forEach((line, idx) => {
      const match = line.match(/^(#{1,4})\s+(.+)$/);
      if (match) {
        headings.push({
          level: match[1].length,
          title: match[2].trim().replace(/[*_`]/g, ''),
          lineIdx: idx
        });
      }
    });

    if (headings.length === 0) {
      tocBox.innerHTML = '<p style="color: var(--text-muted); font-size: 0.8rem;">В документе нет заголовков (H1-H4)</p>';
      return;
    }

    headings.forEach((h, i) => {
      const link = document.createElement('a');
      link.href = `#heading-${i}`;
      link.innerHTML = `<span style="opacity: 0.45; font-size: 0.72rem; margin-right: 5px; font-weight: 700;">H${h.level}</span><span>${escapeHtml(h.title)}</span>`;
      link.style.paddingLeft = `${(h.level - 1) * 12 + 6}px`;
      if (h.level === 1) link.style.fontWeight = '700';

      link.addEventListener('click', (e) => {
        e.preventDefault();
        tocBox.querySelectorAll('a').forEach(a => a.classList.remove('active'));
        link.classList.add('active');

        if (docMode === 'read') {
          const domHeadings = $('preview').querySelectorAll('h1, h2, h3, h4');
          if (domHeadings[i]) {
            domHeadings[i].scrollIntoView({ behavior: 'smooth', block: 'start' });
          }
        } else {
          const area = $('source');
          const lineHeight = 21;
          area.scrollTop = Math.max(0, h.lineIdx * lineHeight - 60);

          let charIndex = 0;
          for (let l = 0; l < h.lineIdx; l++) {
            charIndex += lines[l].length + 1;
          }
          area.setSelectionRange(charIndex, charIndex + lines[h.lineIdx].length);
          area.focus();
        }
      });

      tocBox.appendChild(link);
    });
  }

  async function processInlineMermaid(container) {
    const codeBlocks = container.querySelectorAll('pre code.language-mermaid, pre code.lang-mermaid');
    if (!codeBlocks.length) return;

    let renderer;
    try {
      renderer = await loadMermaid();
    } catch (err) {
      for (const codeEl of codeBlocks) {
        if (!codeEl.isConnected) continue;
        const preEl = codeEl.closest('pre');
        const error = document.createElement('p');
        error.className = 'cx-muted';
        error.textContent = err.message;
        preEl.parentNode.insertBefore(error, preEl);
      }
      return;
    }

    let counter = 0;

    for (const codeEl of codeBlocks) {
      if (!codeEl.isConnected) continue;
      const mermaidCode = codeEl.textContent.trim();
      const preEl = codeEl.closest('pre');
      const box = document.createElement('div');
      box.className = 'mermaid-rendered-block';
      box.style.margin = '16px 0';
      box.style.padding = '12px';
      box.style.background = 'var(--bg-surface)';
      box.style.borderRadius = '6px';
      box.style.display = 'flex';
      box.style.justifyContent = 'center';
      box.style.overflow = 'auto';

      preEl.parentNode.replaceChild(box, preEl);

      try {
        const renderId = `inlineMermaid_${Date.now()}_${counter++}`;
        const { svg } = await renderer.render(renderId, mermaidCode);
        box.innerHTML = svg;
      } catch (err) {
        box.innerHTML = `<pre style="color: var(--status-blocked); font-size: 0.8rem;">Ошибка Mermaid: ${escapeHtml(err.message || String(err))}\n${escapeHtml(mermaidCode)}</pre>`;
      }
    }
  }

  async function saveCurrentDoc() {
    if (!currentDoc || !currentDoc.projectId) return;
    const saveProjectId = currentDoc.projectId;
    const savePath = currentDoc.path;
    const textSnapshot = currentDraftText;
    const expectedSha256 = currentDoc.sha256;

    const btnSave = $('btn-doc-save');
    if (btnSave) {
      btnSave.disabled = true;
      btnSave.textContent = 'Сохранение...';
    }

    try {
      const updated = await api(`/api/projects/${saveProjectId}/files/content`, {
        method: 'PUT',
        body: JSON.stringify({
          path: savePath,
          content: textSnapshot,
          expected_sha256: expectedSha256
        })
      });

      if (currentDoc && currentDoc.projectId === saveProjectId && currentDoc.path === savePath) {
        currentDoc.content = textSnapshot;
        if (updated.sha256) currentDoc.sha256 = updated.sha256;
        if (updated.bytes !== undefined) currentDoc.bytes = updated.bytes;
        if (updated.eol) currentDoc.eol = updated.eol;
        if (updated.bom !== undefined) currentDoc.bom = updated.bom;

        setDocDirty(false);
        localStorage.removeItem(getDraftKey(saveProjectId, savePath));

        $('source-meta').textContent = `${currentDoc.eol} · ${(currentDoc.bytes / 1024).toFixed(1)} КБ · SHA ${currentDoc.sha256.slice(0, 10)}`;
      }

      if (btnSave) {
        btnSave.disabled = false;
        btnSave.textContent = '✓ Сохранено!';
        setTimeout(() => {
          btnSave.textContent = '💾 Сохранить Ctrl S';
        }, 1500);
      }
    } catch (err) {
      if (err.status === 409 || (err.message && err.message.includes('409'))) {
        alert(`Конфликт параллельного редактирования (409 Conflict)!\nФайл на диске был изменён другим процессом.\n${err.message}\nОбновите документ или сравните изменения.`);
      } else {
        alert('Ошибка сохранения документа: ' + err.message);
      }
      if (btnSave) {
        btnSave.disabled = false;
        btnSave.textContent = '💾 Сохранить Ctrl S';
      }
    }
  }

  function openDiffModal() {
    if (!currentDoc) {
      alert('Документ не выбран.');
      return;
    }
    $('diff-disk-content').textContent = currentDoc.content || '(Файл пуст на диске)';
    $('diff-draft-content').textContent = currentDraftText || '(Текст отсутствует)';
    $('modal-diff').classList.add('open');
  }

  function setupGlobalShortcuts() {
    window.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault();
        if (currentDoc && isDocDirty) {
          saveCurrentDoc();
        }
      } else if (e.key === 'Escape') {
        const openModals = document.querySelectorAll('.modal-backdrop.open');
        if (openModals.length > 0) {
          e.preventDefault();
          openModals.forEach(m => m.classList.remove('open'));
          activeDetailTask = null;
        }
      }
    });
  }

  // ---------------------------------------------------------------------------
  // Graph View (Interactive Task DAG & Pipeline Nodes)
  // ---------------------------------------------------------------------------
  let pipelineGraph = null;
  let isPipelineGraphEventsBound = false;
  let currentGraphMermaid = null;
  let graphLoadGeneration = 0;
  let graphRenderGeneration = 0;

  function isMermaidModeActive() {
    return $('view-graph')?.classList.contains('active')
      && $('btn-graph-mode-mermaid')?.classList.contains('active');
  }

  async function renderProjectMermaid(graph) {
    const generation = ++graphRenderGeneration;
    const mermaidContainer = $('graph-mermaid-output');
    if (!mermaidContainer || !graph || graph.projectId !== currentProjectId || !isMermaidModeActive()) return;
    mermaidContainer.textContent = 'Построение схемы Mermaid…';

    try {
      const renderer = await loadMermaid();
      if (generation !== graphRenderGeneration || currentGraphMermaid !== graph
          || graph.projectId !== currentProjectId || !isMermaidModeActive()) {
        if (generation === graphRenderGeneration && currentGraphMermaid === graph
            && mermaidContainer.textContent === 'Построение схемы Mermaid…') {
          mermaidContainer.replaceChildren();
        }
        return;
      }
      const renderId = `projectPipelineGraph_${Date.now()}`;
      const { svg } = await renderer.render(renderId, graph.source);
      if (generation === graphRenderGeneration && currentGraphMermaid === graph
          && graph.projectId === currentProjectId && isMermaidModeActive()) {
        mermaidContainer.innerHTML = svg;
      }
    } catch (err) {
      if (generation !== graphRenderGeneration || currentGraphMermaid !== graph
          || graph.projectId !== currentProjectId || !isMermaidModeActive()) {
        if (generation === graphRenderGeneration && currentGraphMermaid === graph
            && mermaidContainer.textContent === 'Построение схемы Mermaid…') {
          mermaidContainer.replaceChildren();
        }
        return;
      }
      mermaidContainer.innerHTML = `<pre>${escapeHtml(graph.source)}</pre>`;
      mermaidContainer.insertAdjacentHTML('afterbegin',
        `<p class="cx-muted">Не удалось построить схему Mermaid: ${escapeHtml(err.message || String(err))}</p>`);
    }
  }

  async function loadGraph(projectId) {
    const generation = ++graphLoadGeneration;
    const mermaidContainer = $('graph-mermaid-output');
    const nodesContainer = $('pipeline-node-canvas-container');
    if (!mermaidContainer || !nodesContainer) return;

    if (currentGraphMermaid?.projectId !== projectId) {
      currentGraphMermaid = null;
      mermaidContainer.replaceChildren();
      if (isMermaidModeActive()) mermaidContainer.textContent = 'Загрузка схемы…';
    }

    if (!pipelineGraph && window.NodeGraphEngine) {
      pipelineGraph = new NodeGraphEngine({
        container: nodesContainer,
        svg: $('pipeline-graph-svg'),
        layer: $('pipeline-graph-layer'),
        onEvaluation: () => {}
      });
    }

    if (!isPipelineGraphEventsBound) {
      setupPipelineGraphEvents();
      isPipelineGraphEventsBound = true;
    }

    try {
      const data = await api(`/api/projects/${projectId}/graph`);
      if (generation !== graphLoadGeneration || projectId !== currentProjectId) return;
      currentGraphMermaid = typeof data.mermaid === 'string'
        ? { projectId, source: data.mermaid }
        : null;

      // 1. Render Interactive Nodes DAG
      if (pipelineGraph && data.dag && data.dag.nodes) {
        pipelineGraph.clear();

        data.dag.nodes.forEach(n => {
          if (n.type === 'project') {
            pipelineGraph.addNode({
              id: n.id,
              type: 'project',
              title: `📦 ${n.title}`,
              x: n.x || 40,
              y: n.y || 120,
              outputs: [
                { name: 'kits', label: 'Комплекты' },
                { name: 'tasks', label: 'Очередь задач' }
              ],
              bodyHtml: `
                <div style="font-size: 0.7rem; color: #94a3b8; margin-bottom: 4px;">Тип: <b>${escapeHtml(n.kind)}</b></div>
                <div style="font-size: 0.68rem; color: #64748b; word-break: break-all;">${escapeHtml(n.root_path || '')}</div>
              `
            });
          } else if (n.type === 'kit') {
            pipelineGraph.addNode({
              id: n.id,
              type: 'kit',
              title: `🧩 ${n.title}`,
              x: n.x || 280,
              y: n.y || 80,
              inputs: [{ name: 'project', label: 'Проект' }],
              outputs: [{ name: 'pipeline', label: 'Пайплайн' }],
              bodyHtml: `
                <div style="font-size: 0.7rem; color: #cbd5e1;">Комплект активирован</div>
              `
            });
          } else if (n.type === 'task') {
            const statusMap = {
              in_progress: 'В работе',
              done: 'Выполнено',
              review: 'На приёмке',
              blocked: 'Заблокировано',
              backlog: 'В очереди'
            };
            const pct = n.stages_count > 0 ? Math.round((n.stages_completed / n.stages_count) * 100) : (n.status === 'done' ? 100 : 0);

            pipelineGraph.addNode({
              id: n.id,
              type: `task status-${n.status}`,
              title: n.title,
              icon: '✓',
              x: n.x || 520,
              y: n.y || 80,
              inputs: [{ name: 'requires', label: 'Вход' }],
              outputs: [{ name: 'unlocks', label: 'Открывает' }],
              bodyHtml: `
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px;">
                  <span class="task-status s-${n.status}" style="font-size: 0.65rem; padding: 1px 6px;">${statusMap[n.status] || n.status}</span>
                  <span style="font-size: 0.68rem; color: #94a3b8;">${n.stages_count > 0 ? `${n.stages_completed}/${n.stages_count}` : `${pct}%`}</span>
                </div>
                <div class="progress-bar-container" style="height: 3px; margin-bottom: 6px;">
                  <div class="progress-bar-fill" style="width: ${pct}%;"></div>
                </div>
                <div style="font-size: 0.68rem; color: #94a3b8; line-height: 1.3; max-height: 36px; overflow: hidden; text-overflow: ellipsis;">
                  ${escapeHtml(n.acceptance_criteria || n.intent || '')}
                </div>
                <button type="button" class="node-open-task-btn" data-task-id="${n.task_id}">Открыть задачу ↗</button>
              `,
              onInit: (rec, el) => {
                const btn = el.querySelector('.node-open-task-btn');
                if (btn) {
                  btn.addEventListener('click', (e) => {
                    e.stopPropagation();
                    const task = currentTasks.find(t => t.id === n.task_id);
                    if (task) {
                      openTaskDetail(task);
                    }
                  });
                }
                el.addEventListener('dblclick', () => {
                  const task = currentTasks.find(t => t.id === n.task_id);
                  if (task) {
                    openTaskDetail(task);
                  }
                });
              }
            });
          }
        });

        if (data.dag.edges) {
          data.dag.edges.forEach(edge => {
            pipelineGraph.connect(edge.from, edge.from_socket, edge.to, edge.to_socket);
          });
        }
        pipelineGraph.updateWires();
      }

      // 2. Render Mermaid fallback in parallel
      if (data.mermaid && $('btn-graph-mode-mermaid')?.classList.contains('active')) {
        await renderProjectMermaid(currentGraphMermaid);
      }
    } catch (err) {
      if (generation !== graphLoadGeneration || projectId !== currentProjectId) return;
      mermaidContainer.innerHTML = `<p style="color: var(--status-blocked)">Ошибка построения графа: ${escapeHtml(err.message)}</p>`;
    }
  }

  function setupPipelineGraphEvents() {
    const btnNodes = $('btn-graph-mode-nodes');
    const btnMermaid = $('btn-graph-mode-mermaid');
    const nodesCanvas = $('pipeline-node-canvas-container');
    const mermaidBox = $('graph-mermaid-output');
    const btnCenter = $('btn-center-pipeline-graph');
    const btnRefresh = $('btn-refresh-graph');

    if (btnNodes && btnMermaid && nodesCanvas && mermaidBox) {
      btnNodes.addEventListener('click', () => {
        btnNodes.classList.add('active');
        btnMermaid.classList.remove('active');
        nodesCanvas.style.display = 'block';
        mermaidBox.style.display = 'none';
        if (pipelineGraph) pipelineGraph.updateTransform();
      });

      btnMermaid.addEventListener('click', () => {
        btnMermaid.classList.add('active');
        btnNodes.classList.remove('active');
        nodesCanvas.style.display = 'none';
        mermaidBox.style.display = 'block';
        if (currentGraphMermaid) renderProjectMermaid(currentGraphMermaid);
      });
    }

    if (btnCenter && pipelineGraph) {
      btnCenter.addEventListener('click', () => {
        pipelineGraph.centerView();
      });
    }

    if (btnRefresh) {
      btnRefresh.addEventListener('click', () => {
        if (currentProjectId) loadGraph(currentProjectId);
      });
    }
  }

  // ---------------------------------------------------------------------------
  // Tool & Dataflow Assembler
  // ---------------------------------------------------------------------------
  let toolsGraph = null;
  let isToolsEventsBound = false;
  let toolNodeCounter = 100;

  function loadToolsAssembler(projectId) {
    const container = $('tools-canvas-container');
    const svg = $('tools-graph-svg');
    const layer = $('tools-graph-layer');
    if (!container || !svg || !layer) return;

    if (!toolsGraph && window.NodeGraphEngine) {
      toolsGraph = new NodeGraphEngine({
        container,
        svg,
        layer,
        onEvaluation: () => {}
      });
    }

    if (!isToolsEventsBound) {
      setupToolsAssemblerEvents();
      isToolsEventsBound = true;
    }

    // Initialize default preset if empty
    if (toolsGraph && toolsGraph.nodes.size === 0) {
      buildDefaultToolsPipeline();
    }
  }

  function buildDefaultToolsPipeline() {
    if (!toolsGraph) return;
    toolsGraph.clear();

    // 1. Source 3D Asset
    toolsGraph.addNode({
      id: 'node_tool_src_3d',
      type: 'source',
      title: '📥 3D Ассет (character_test.glb)',
      icon: '🎮',
      x: 30,
      y: 40,
      outputs: [{ name: 'mesh_data', label: 'Данные меша' }],
      bodyHtml: `
        <div style="font-size: 0.68rem; color: #94a3b8; margin-bottom: 4px;">Файл: <code>assets/models/character_test.glb</code></div>
        <div style="font-size: 0.68rem; color: #64748b;">Формат: GLTF Binary (GLB)</div>
      `
    });

    // 2. 3D Polybudget Validator
    toolsGraph.addNode({
      id: 'node_tool_val_3d',
      type: 'validator',
      title: '⚙ 3D Валидатор полибюджета',
      icon: '📐',
      x: 270,
      y: 40,
      inputs: [{ name: 'mesh_in', label: 'Входной меш' }],
      outputs: [{ name: 'passed_mesh', label: 'Валидный ассет' }],
      bodyHtml: `
        <div style="font-size: 0.68rem; color: #94a3b8; margin-bottom: 4px;">Лимит: <b>50,000 tris</b></div>
        <div style="font-size: 0.68rem; color: #10b981;">✓ Проверка полигонов и костей</div>
      `
    });

    // 3. Document / Spec Source
    toolsGraph.addNode({
      id: 'node_tool_src_doc',
      type: 'source',
      title: '📄 Спецификация пайплайна',
      icon: '📑',
      x: 30,
      y: 190,
      outputs: [{ name: 'doc_spec', label: 'ТЗ и правила' }],
      bodyHtml: `
        <div style="font-size: 0.68rem; color: #94a3b8; margin-bottom: 4px;">Документ: <code>docs/art/CHARACTER_PIPELINE.md</code></div>
        <div style="font-size: 0.68rem; color: #64748b;">Канон проекта</div>
      `
    });

    // 4. Spec & Doc Linter
    toolsGraph.addNode({
      id: 'node_tool_linter',
      type: 'linter',
      title: '⚙ Док-линтер спецификаций',
      icon: '🔍',
      x: 270,
      y: 190,
      inputs: [{ name: 'doc_in', label: 'Входной документ' }],
      outputs: [{ name: 'valid_spec', label: 'Проверенное ТЗ' }],
      bodyHtml: `
        <div style="font-size: 0.68rem; color: #94a3b8; margin-bottom: 4px;">Правила: <b>AGENTS.md & TASKS.md</b></div>
        <div style="font-size: 0.68rem; color: #10b981;">✓ Проверка структуры и критериев</div>
      `
    });

    // 5. Evidence Sink & Stage Verifier
    toolsGraph.addNode({
      id: 'node_tool_sink_evidence',
      type: 'sink',
      title: '🎯 Evidence Sink & Верификатор',
      icon: '🏁',
      x: 520,
      y: 100,
      inputs: [
        { name: 'asset_report', label: 'Отчёт ассета' },
        { name: 'spec_report', label: 'Отчёт ТЗ' }
      ],
      outputs: [{ name: 'done_signal', label: 'Приёмка' }],
      bodyHtml: `
        <div style="font-size: 0.68rem; color: #94a3b8; margin-bottom: 4px;">Назначение: <b>Фиксация доказательств</b></div>
        <div style="font-size: 0.68rem; color: #60a5fa;">Запись отчёта в реестр задачи</div>
      `
    });

    // Wire default nodes
    toolsGraph.connect('node_tool_src_3d', 'mesh_data', 'node_tool_val_3d', 'mesh_in');
    toolsGraph.connect('node_tool_src_doc', 'doc_spec', 'node_tool_linter', 'doc_in');
    toolsGraph.connect('node_tool_val_3d', 'passed_mesh', 'node_tool_sink_evidence', 'asset_report');
    toolsGraph.connect('node_tool_linter', 'valid_spec', 'node_tool_sink_evidence', 'spec_report');

    toolsGraph.updateWires();
  }

  function setupToolsAssemblerEvents() {
    const btnRun = $('btn-run-dataflow');
    const btnCenter = $('btn-center-tools-graph');
    const btnReset = $('btn-reset-tools-graph');
    const btnClearLog = $('btn-clear-tools-log');
    const logBox = $('tools-log-content');

    if (btnCenter && toolsGraph) {
      btnCenter.addEventListener('click', () => toolsGraph.centerView());
    }

    if (btnReset) {
      btnReset.addEventListener('click', () => {
        buildDefaultToolsPipeline();
        if (toolsGraph) toolsGraph.centerView();
      });
    }

    if (btnClearLog && logBox) {
      btnClearLog.addEventListener('click', () => {
        logBox.textContent = 'Лог очищен.\n';
      });
    }

    // Palette node additions
    $('btn-add-tool-model')?.addEventListener('click', () => {
      if (!toolsGraph) return;
      const id = `node_src_3d_${Date.now()}`;
      toolsGraph.addNode({
        id,
        type: 'source',
        title: `📥 3D Ассет #${++toolNodeCounter}`,
        x: 40,
        y: 60 + (toolNodeCounter % 4) * 40,
        outputs: [{ name: 'mesh_data', label: 'Меш' }],
        bodyHtml: '<div style="font-size: 0.68rem; color: #94a3b8;">Поток 3D модели</div>'
      });
    });

    $('btn-add-tool-doc')?.addEventListener('click', () => {
      if (!toolsGraph) return;
      const id = `node_src_doc_${Date.now()}`;
      toolsGraph.addNode({
        id,
        type: 'source',
        title: `📄 Документ #${++toolNodeCounter}`,
        x: 40,
        y: 120 + (toolNodeCounter % 4) * 40,
        outputs: [{ name: 'doc_spec', label: 'Текст' }],
        bodyHtml: '<div style="font-size: 0.68rem; color: #94a3b8;">Поток спецификации</div>'
      });
    });

    $('btn-add-tool-validator')?.addEventListener('click', () => {
      if (!toolsGraph) return;
      const id = `node_val_${Date.now()}`;
      toolsGraph.addNode({
        id,
        type: 'validator',
        title: `⚙ 3D Валидатор #${++toolNodeCounter}`,
        x: 280,
        y: 80,
        inputs: [{ name: 'mesh_in', label: 'Меш' }],
        outputs: [{ name: 'passed_mesh', label: 'Проверен' }],
        bodyHtml: '<div style="font-size: 0.68rem; color: #94a3b8;">Контроль полигонажа</div>'
      });
    });

    $('btn-add-tool-linter')?.addEventListener('click', () => {
      if (!toolsGraph) return;
      const id = `node_lint_${Date.now()}`;
      toolsGraph.addNode({
        id,
        type: 'linter',
        title: `⚙ Док-линтер #${++toolNodeCounter}`,
        x: 280,
        y: 160,
        inputs: [{ name: 'doc_in', label: 'Текст' }],
        outputs: [{ name: 'valid_spec', label: 'Проверен' }],
        bodyHtml: '<div style="font-size: 0.68rem; color: #94a3b8;">Контроль разделов</div>'
      });
    });

    $('btn-add-tool-tests')?.addEventListener('click', () => {
      if (!toolsGraph) return;
      const id = `node_runner_${Date.now()}`;
      toolsGraph.addNode({
        id,
        type: 'runner',
        title: `⚙ Тест-раннер #${++toolNodeCounter}`,
        x: 280,
        y: 240,
        inputs: [{ name: 'trigger_in', label: 'Запуск' }],
        outputs: [{ name: 'tests_out', label: 'Тесты OK' }],
        bodyHtml: '<div style="font-size: 0.68rem; color: #94a3b8;">Pytest / Smoke Runner</div>'
      });
    });

    $('btn-add-tool-sink')?.addEventListener('click', () => {
      if (!toolsGraph) return;
      const id = `node_sink_${Date.now()}`;
      toolsGraph.addNode({
        id,
        type: 'sink',
        title: `🎯 Evidence Sink #${++toolNodeCounter}`,
        x: 520,
        y: 120,
        inputs: [
          { name: 'in_1', label: 'Отчёт 1' },
          { name: 'in_2', label: 'Отчёт 2' }
        ],
        outputs: [{ name: 'done_sig', label: 'Приёмка' }],
        bodyHtml: '<div style="font-size: 0.68rem; color: #94a3b8;">Фиксация доказательств</div>'
      });
    });

    // Execute Dataflow Pipeline
    if (btnRun) {
      btnRun.addEventListener('click', async () => {
        if (!currentProjectId) {
          alert('Сначала выберите проект.');
          return;
        }

        btnRun.disabled = true;
        btnRun.textContent = '⏳ Выполнение...';

        // Animate wires
        const wires = document.querySelectorAll('#tools-graph-svg .graph-wire');
        wires.forEach(w => w.classList.add('active-wire'));

        const now = new Date().toLocaleTimeString();
        if (logBox) {
          logBox.textContent = `[${now}] ▶ Запуск Dataflow-пайплайна...\n[${now}] Сборка графа узлов и отправка в исполняемый контур...\n`;
        }

        try {
          const res = await api(`/api/projects/${currentProjectId}/pipeline/execute`, {
            method: 'POST',
            body: JSON.stringify(toolsGraph ? toolsGraph.getGraphData() : {})
          });

          if (res.logs && logBox) {
            logBox.textContent = res.logs.join('\n') + '\n\n' + JSON.stringify(res.evidence, null, 2);
          }

          // Highlight sink nodes
          toolsGraph?.nodes.forEach(n => {
            if (n.type.includes('sink')) {
              toolsGraph.setNodeActive(n.id, true);
            }
          });

          // Refresh tasks in background in case notes/stages changed
          loadTasks(currentProjectId);
        } catch (err) {
          if (logBox) logBox.textContent += `\n[ОШИБКА]: ${err.message}\n`;
        } finally {
          btnRun.disabled = false;
          btnRun.textContent = '▶ Запустить конвейер';
          setTimeout(() => {
            wires.forEach(w => w.classList.remove('active-wire'));
          }, 1800);
        }
      });
    }
  }

  // ---------------------------------------------------------------------------
  // Kits Catalog
  // ---------------------------------------------------------------------------
  async function loadKits() {
    try {
      allKits = await api('/api/kits');
      renderKitsList();
    } catch (err) {
      console.error('Failed to load kits', err);
    }
  }

  function renderKitsList() {
    const grid = $('kits-grid');
    if (!grid) return;
    grid.innerHTML = '';

    const current = allProjects.find(p => p.id === currentProjectId);
    const installedKits = current ? current.kits : [];

    allKits.forEach(k => {
      const isInstalled = installedKits.includes(k.kit_id);
      const card = document.createElement('div');
      card.className = 'card';
      
      const badge = isInstalled 
        ? '<span class="task-badge done">Установлен</span>' 
        : '<span class="task-badge backlog">Доступен</span>';

      const actionBtn = isInstalled
        ? '<button class="secondary" disabled style="opacity: 0.6;">✓ Уже подключён</button>'
        : `<button class="primary btn-apply-kit" data-kit="${k.kit_id}">+ Подключить к проекту</button>`;

      card.innerHTML = `
        <div class="card-header">
          <h4 class="card-title">${escapeHtml(k.name)}</h4>
          ${badge}
        </div>
        <div class="card-meta">ID: <code>${escapeHtml(k.kit_id)}</code> v${k.version}</div>
        <div class="card-body">${escapeHtml(k.description)}</div>
        <div class="card-meta">Каталоги: <code>${k.standard_directories.join(', ')}</code></div>
        <div class="card-meta">Файлы: <code>${k.template_files.join(', ') || 'нет'}</code></div>
        <div style="margin-top: 8px;">
          ${actionBtn}
        </div>
      `;

      const btn = card.querySelector('.btn-apply-kit');
      if (btn) {
        btn.addEventListener('click', async () => {
          if (!currentProjectId) {
            alert('Сначала выберите проект.');
            return;
          }
          btn.disabled = true;
          btn.textContent = 'Подключение...';
          try {
            await api(`/api/projects/${currentProjectId}/kits`, {
              method: 'POST',
              body: JSON.stringify({ kit_id: k.kit_id })
            });
            await loadProjects();
            await loadKits();
            alert(`Комплект "${k.name}" успешно подключён к проекту!`);
          } catch (err) {
            alert('Ошибка подключения комплекта: ' + err.message);
            btn.disabled = false;
            btn.textContent = '+ Подключить к проекту';
          }
        });
      }

      grid.appendChild(card);
    });
  }

  // ---------------------------------------------------------------------------
  // Installed PC Tools & Runtimes
  // ---------------------------------------------------------------------------
  async function loadInstalledTools() {
    try {
      discoveredTools = await api('/api/tools');
      renderInstalledTools();
    } catch (err) {
      console.error('Failed to load discovered tools', err);
    }
  }

  function renderInstalledTools() {
    const grid = $('installed-tools-grid');
    if (!grid) return;
    grid.innerHTML = '';

    if (!discoveredTools || discoveredTools.length === 0) {
      grid.innerHTML = '<p style="color: var(--text-muted)">Инструменты не обнаружены.</p>';
      return;
    }

    discoveredTools.forEach(tool => {
      const card = document.createElement('div');
      card.className = 'card';

      const badge = tool.is_available
        ? '<span class="task-badge done">✓ Обнаружен</span>'
        : '<span class="task-badge blocked">✗ Не найден</span>';

      const icon = tool.category === '3d' ? '🎨' : tool.category === 'vcs' ? '🌿' : tool.category === 'runtime' ? '⚡' : '🎬';
      const versionText = tool.version ? escapeHtml(tool.version) : (tool.is_available ? 'Доступен' : '—');
      const pathText = tool.executable_path ? escapeHtml(tool.executable_path) : 'Не задан / не найден в PATH';
      const caps = (tool.capabilities || []).map(c => `<code>${escapeHtml(c)}</code>`).join(' ');

      card.innerHTML = `
        <div class="card-header">
          <h4 class="card-title">${icon} ${escapeHtml(tool.name)}</h4>
          ${badge}
        </div>
        <div class="card-meta">Бинарник: <code>${escapeHtml(tool.binary_name)}</code> | Категория: <code>${escapeHtml(tool.category)}</code></div>
        <div class="card-body" style="font-size: 0.8rem; margin: 6px 0;">${escapeHtml(tool.description)}</div>
        <div class="card-meta" style="margin-top: 4px;">Версия: <span style="color: var(--brand); font-weight: 600;">${versionText}</span></div>
        <div class="card-meta" style="font-size: 0.73rem; word-break: break-all; margin-top: 4px;">Путь: <code>${pathText}</code></div>
        <div class="card-meta" style="margin-top: 6px;">Возможности: ${caps || '—'}</div>
      `;

      grid.appendChild(card);
    });
  }

  // ---------------------------------------------------------------------------
  // Modals Setup (New Task)
  // ---------------------------------------------------------------------------
  function setupModals() {
    $('btn-new-task').addEventListener('click', () => {
      if (!currentProjectId) {
        alert('Сначала выберите или создайте проект.');
        return;
      }
      $('modal-new-task').classList.add('open');
    });
    $('btn-cancel-task').addEventListener('click', () => {
      $('modal-new-task').classList.remove('open');
    });

    $('form-new-task').addEventListener('submit', async (e) => {
      e.preventDefault();
      const title = $('task-title').value.trim();
      const acceptance_criteria = $('task-acceptance').value.trim();

      try {
        await api(`/api/projects/${currentProjectId}/tasks`, {
          method: 'POST',
          body: JSON.stringify({ title, acceptance_criteria })
        });
        $('modal-new-task').classList.remove('open');
        $('form-new-task').reset();
        await loadTasks(currentProjectId);
      } catch (err) {
        alert('Ошибка добавления задачи: ' + err.message);
      }
    });

    // Backdrop click closes any modal when clicking outside the window
    document.querySelectorAll('.modal-backdrop').forEach(backdrop => {
      backdrop.addEventListener('click', (e) => {
        if (e.target === backdrop) {
          backdrop.classList.remove('open');
          if (backdrop.id === 'modal-task-detail') {
            activeDetailTask = null;
          }
          if (backdrop.id === 'modal-object-detail') {
            activeDetailObject = null;
          }
        }
      });
    });
  }

  // ---------------------------------------------------------------------------
  // Questions, Issues & Decisions
  // ---------------------------------------------------------------------------
  let currentQuestionsFilter = 'all';

  function setupQuestionControls() {
    const filterPills = document.querySelectorAll('#questions-filter-pills .filter-pill');
    filterPills.forEach(pill => {
      pill.addEventListener('click', () => {
        filterPills.forEach(p => p.classList.remove('active'));
        pill.classList.add('active');
        currentQuestionsFilter = pill.dataset.qfilter;
        if (currentProjectId) loadQuestionsView(currentProjectId);
      });
    });

    const btnRefresh = $('btn-refresh-questions');
    if (btnRefresh) {
      btnRefresh.addEventListener('click', () => {
        if (currentProjectId) loadQuestionsView(currentProjectId);
      });
    }

    const btnNewQ = $('btn-new-question');
    if (btnNewQ) {
      btnNewQ.addEventListener('click', () => {
        if (!currentProjectId) {
          alert('Сначала выберите проект.');
          return;
        }
        $('modal-new-question').classList.add('open');
      });
    }

    const btnCloseNewQ = $('btn-close-new-q');
    if (btnCloseNewQ) {
      btnCloseNewQ.addEventListener('click', () => $('modal-new-question').classList.remove('open'));
    }
    const btnCancelNewQ = $('btn-cancel-new-q');
    if (btnCancelNewQ) {
      btnCancelNewQ.addEventListener('click', () => $('modal-new-question').classList.remove('open'));
    }

    const formNewQ = $('form-new-question');
    if (formNewQ) {
      formNewQ.addEventListener('submit', async (e) => {
        e.preventDefault();
        const id = $('q-id').value.trim();
        const kind = $('q-kind').value;
        const title = $('q-title').value.trim();
        const domain = $('q-domain').value.trim() || 'general';
        const description = $('q-desc').value.trim();
        const source_quote = $('q-quote').value.trim() || null;
        const source_path = $('q-source-path').value.trim() || null;

        try {
          await api(`/api/projects/${currentProjectId}/questions`, {
            method: 'POST',
            body: JSON.stringify({ id, kind, title, domain, description, source_quote, source_path })
          });
          $('modal-new-question').classList.remove('open');
          formNewQ.reset();
          loadQuestionsView(currentProjectId);
        } catch (err) {
          alert('Ошибка создания записи: ' + err.message);
        }
      });
    }

    // Answer modal
    const btnCloseAnswer = $('btn-close-answer-q');
    if (btnCloseAnswer) btnCloseAnswer.addEventListener('click', () => $('modal-answer-question').classList.remove('open'));
    const btnCancelAnswer = $('btn-cancel-answer-q');
    if (btnCancelAnswer) btnCancelAnswer.addEventListener('click', () => $('modal-answer-question').classList.remove('open'));

    const formAnswer = $('form-answer-question');
    if (formAnswer) {
      formAnswer.addEventListener('submit', async (e) => {
        e.preventDefault();
        const qId = $('answer-q-id').value;
        const answer = $('answer-q-text').value.trim();
        try {
          await api(`/api/projects/${currentProjectId}/questions/${qId}/answer`, {
            method: 'POST',
            body: JSON.stringify({ answer, actor_id: 'owner' })
          });
          $('modal-answer-question').classList.remove('open');
          formAnswer.reset();
          loadQuestionsView(currentProjectId);
        } catch (err) {
          alert('Ошибка утверждения ответа: ' + err.message);
        }
      });
    }

    // Apply modal
    const btnCloseApply = $('btn-close-apply-q');
    if (btnCloseApply) btnCloseApply.addEventListener('click', () => $('modal-apply-question').classList.remove('open'));
    const btnCancelApply = $('btn-cancel-apply-q');
    if (btnCancelApply) btnCancelApply.addEventListener('click', () => $('modal-apply-question').classList.remove('open'));

    const formApply = $('form-apply-question');
    if (formApply) {
      formApply.addEventListener('submit', async (e) => {
        e.preventDefault();
        const qId = $('apply-q-id').value;
        const filesStr = $('apply-q-files').value.trim();
        const applied_files = filesStr.split(',').map(s => s.trim()).filter(Boolean);
        try {
          await api(`/api/projects/${currentProjectId}/questions/${qId}/apply`, {
            method: 'POST',
            body: JSON.stringify({ applied_files, actor_id: 'agent' })
          });
          $('modal-apply-question').classList.remove('open');
          formApply.reset();
          loadQuestionsView(currentProjectId);
        } catch (err) {
          alert('Ошибка фиксации применения: ' + err.message);
        }
      });
    }
  }

  async function loadQuestionsView(projectId) {
    const grid = $('questions-cards-grid');
    if (!grid) return;
    grid.innerHTML = '<p style="color: var(--text-muted);">Загрузка записей...</p>';

    try {
      const questions = await api(`/api/projects/${projectId}/questions`);
      const decisions = await api(`/api/projects/${projectId}/decisions`);

      let items = [];

      if (currentQuestionsFilter === 'decision') {
        items = decisions.map(d => ({ ...d, is_decision: true }));
      } else {
        items = questions.filter(q => {
          if (currentQuestionsFilter === 'all') return true;
          return q.kind === currentQuestionsFilter;
        });
        if (currentQuestionsFilter === 'all') {
          items = [...items, ...decisions.map(d => ({ ...d, is_decision: true }))];
        }
      }

      if (items.length === 0) {
        grid.innerHTML = '<p style="color: var(--text-muted); font-size: 0.9rem; grid-column: 1 / -1;">Записей в этой категории не найдено. Нажмите «＋ Задать вопрос / замечание» для создания.</p>';
        return;
      }

      grid.innerHTML = '';
      items.forEach(item => {
        const card = document.createElement('div');
        card.className = 'project-card';
        card.style.cursor = 'default';

        if (item.is_decision) {
          card.innerHTML = `
            <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 8px;">
              <span class="detail-badge" style="background: #8b5cf6;">ADR РЕШЕНИЕ</span>
              <span style="font-size: 0.75rem; color: var(--text-muted);">${item.date || ''}</span>
            </div>
            <h4 style="margin: 0 0 6px 0; font-size: 1rem; color: var(--text-main);">${escapeHtml(item.id)}: ${escapeHtml(item.title)}</h4>
            <div style="font-size: 0.82rem; color: var(--text-muted); margin-bottom: 8px;"><strong>Контекст:</strong> ${escapeHtml(item.context || '—')}</div>
            <div style="background: rgba(139, 92, 246, 0.08); border-left: 3px solid #8b5cf6; padding: 8px; font-size: 0.85rem; color: var(--text-main); margin-bottom: 6px;">
              <strong>Решение:</strong> ${escapeHtml(item.decision)}
            </div>
            ${item.consequences ? `<div style="font-size: 0.8rem; color: #94a3b8;"><strong>Последствия:</strong> ${escapeHtml(item.consequences)}</div>` : ''}
          `;
        } else {
          const kindLabels = {
            question: { label: '❓ ВОПРОС', bg: '#3b82f6' },
            issue: { label: '⚠️ ЗАМЕЧАНИЕ', bg: '#ef4444' },
            comment: { label: '💬 КОММЕНТАРИЙ', bg: '#06b6d4' }
          };
          const statusLabels = {
            open: { label: 'ОТКРЫТО', color: '#eab308' },
            answered: { label: 'ОТВЕЧЕНО', color: '#3b82f6' },
            applied: { label: 'ПРИМЕНЕНО', color: '#10b981' }
          };
          const kInfo = kindLabels[item.kind] || kindLabels.question;
          const sInfo = statusLabels[item.status] || { label: item.status, color: '#94a3b8' };

          card.innerHTML = `
            <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 8px;">
              <span class="detail-badge" style="background: ${kInfo.bg};">${kInfo.label}</span>
              <span style="font-size: 0.75rem; font-weight: 700; color: ${sInfo.color};">${sInfo.label}</span>
            </div>
            <h4 style="margin: 0 0 6px 0; font-size: 1rem; color: var(--text-main);">${escapeHtml(item.id)}: ${escapeHtml(item.title)}</h4>
            <div style="font-size: 0.8rem; color: var(--text-muted); margin-bottom: 6px;">Область: <code>${escapeHtml(item.domain)}</code></div>
            ${item.description ? `<p style="font-size: 0.85rem; color: #cbd5e1; margin-bottom: 8px;">${escapeHtml(item.description)}</p>` : ''}
            ${item.source_quote ? `
              <div style="background: rgba(59, 130, 246, 0.08); border-left: 3px solid #3b82f6; padding: 6px 10px; margin-bottom: 8px; font-size: 0.8rem; font-style: italic;">
                "${escapeHtml(item.source_quote)}"
                <div style="margin-top: 4px; font-size: 0.72rem; color: var(--text-muted); font-style: normal;">
                  Файл: <code>${escapeHtml(item.source_path || '')}</code>
                  <button type="button" class="btn-check-anchor secondary" data-qid="${item.id}" style="padding: 1px 6px; font-size: 0.7rem; margin-left: 6px;">Проверить привязку</button>
                  <span class="anchor-status-span" data-qid="${item.id}" style="margin-left: 6px; font-weight: 600;"></span>
                </div>
              </div>
            ` : ''}
            ${item.answer ? `
              <div style="background: rgba(16, 185, 129, 0.08); border-left: 3px solid #10b981; padding: 8px; font-size: 0.85rem; margin-bottom: 8px;">
                <strong>Ответ владельца:</strong> ${escapeHtml(item.answer)}
                <div style="font-size: 0.72rem; color: var(--text-muted); margin-top: 4px;">Автор: ${escapeHtml(item.answered_by || 'owner')}</div>
              </div>
            ` : ''}
            ${item.applied_files && item.applied_files.length > 0 ? `
              <div style="font-size: 0.78rem; color: #10b981; margin-bottom: 8px;">
                ✓ Применено в файлах: ${item.applied_files.map(f => `<code>${escapeHtml(f)}</code>`).join(', ')}
              </div>
            ` : ''}
            <div style="display: flex; gap: 8px; margin-top: 10px;">
              ${item.status === 'open' && item.kind !== 'comment' ? `
                <button type="button" class="btn-open-answer primary" data-qid="${item.id}" data-title="${escapeHtml(item.title)}" data-quote="${escapeHtml(item.source_quote || '')}" style="padding: 4px 10px; font-size: 0.8rem;">✍ Ответить (Директор)</button>
              ` : ''}
              ${item.status === 'answered' ? `
                <button type="button" class="btn-open-apply secondary" data-qid="${item.id}" data-title="${escapeHtml(item.title)}" data-answer="${escapeHtml(item.answer || '')}" style="padding: 4px 10px; font-size: 0.8rem;">⚙ Применить решение</button>
              ` : ''}
            </div>
          `;

          // Anchor button listener
          const btnAnchor = card.querySelector('.btn-check-anchor');
          if (btnAnchor) {
            btnAnchor.addEventListener('click', async () => {
              const span = card.querySelector(`.anchor-status-span[data-qid="${item.id}"]`);
              if (span) span.textContent = '⏳';
              try {
                const res = await api(`/api/projects/${projectId}/questions/${item.id}/anchor`);
                if (span) {
                  if (res.status === 'EXACT_MATCH') span.innerHTML = '<span style="color:#10b981;">✓ Точное совпадение</span>';
                  else if (res.status === 'CANDIDATE_FOUND') span.innerHTML = '<span style="color:#eab308;">⚠ Смещение строки</span>';
                  else if (res.status === 'ANCHOR_LOST') span.innerHTML = '<span style="color:#ef4444;">✗ Цитата не найдена</span>';
                  else span.textContent = res.status;
                }
              } catch (err) {
                if (span) span.textContent = 'Ошибка проверки';
              }
            });
          }

          // Open answer modal listener
          const btnAns = card.querySelector('.btn-open-answer');
          if (btnAns) {
            btnAns.addEventListener('click', () => {
              $('answer-q-id').value = item.id;
              $('answer-q-title').textContent = `${item.id}: ${item.title}`;
              const qBox = $('answer-q-quote-box');
              if (item.source_quote) {
                qBox.style.display = 'block';
                qBox.textContent = `"${item.source_quote}"`;
              } else {
                qBox.style.display = 'none';
              }
              $('modal-answer-question').classList.add('open');
            });
          }

          // Open apply modal listener
          const btnApp = card.querySelector('.btn-open-apply');
          if (btnApp) {
            btnApp.addEventListener('click', () => {
              $('apply-q-id').value = item.id;
              $('apply-q-title').textContent = `${item.id}: ${item.title}`;
              $('apply-q-answer-box').textContent = item.answer || '';
              $('modal-apply-question').classList.add('open');
            });
          }
        }

        grid.appendChild(card);
      });
    } catch (err) {
      grid.innerHTML = `<p style="color: #ef4444;">Ошибка загрузки вопросов: ${err.message}</p>`;
    }
  }

  // ---------------------------------------------------------------------------
  // Canon Sync Dashboard
  // ---------------------------------------------------------------------------
  function setupCanonView() {
    const btnRun = $('btn-run-canon-sync');
    if (btnRun) {
      btnRun.addEventListener('click', () => {
        if (currentProjectId) loadCanonView(currentProjectId);
      });
    }
  }

  async function loadCanonView(projectId) {
    const btnRun = $('btn-run-canon-sync');
    if (btnRun) {
      btnRun.disabled = true;
      btnRun.textContent = '⏳ Сканирование канона...';
    }

    try {
      const rep = await api(`/api/projects/${projectId}/canon-sync`);
      $('canon-stat-status').innerHTML = rep.is_healthy
        ? '<span class="detail-badge" style="background: #10b981;">HEALTHY</span>'
        : '<span class="detail-badge" style="background: #ef4444;">DRIFT_DETECTED</span>';
      $('canon-stat-docs').textContent = rep.scanned_documents_count;
      $('canon-stat-links').textContent = rep.total_links_verified;
      $('canon-stat-broken').textContent = rep.broken_links_count;

      const display = $('canon-evidence-display');
      if (display) {
        display.innerHTML = sanitizeHtml(marked.parse(rep.evidence_markdown || ''));
      }
    } catch (err) {
      alert('Ошибка проверки Canon Sync: ' + err.message);
    } finally {
      if (btnRun) {
        btnRun.disabled = false;
        btnRun.textContent = '▶ Запустить проверку Canon Sync';
      }
    }
  }

  // ---------------------------------------------------------------------------
  // ECC Skills & Tool Synthesizer
  // ---------------------------------------------------------------------------
  function setupECCControls() {
    const btnSearch = $('btn-ecc-search');
    const input = $('ecc-query-input');
    if (btnSearch && input) {
      btnSearch.addEventListener('click', () => runECCSearch(input.value.trim()));
      input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') runECCSearch(input.value.trim());
      });
    }
  }

  async function loadECCView() {
    runECCSearch('blender rig orca slicer stage gate');
    loadECCCandidates();
  }

  async function runECCSearch(query) {
    const container = $('ecc-skills-results');
    if (!container) return;
    if (!query) {
      container.innerHTML = '<p style="color: var(--text-muted); font-size: 0.85rem;">Введите запрос для ранжирования навыков...</p>';
      return;
    }

    try {
      const data = await api('/api/ecc/rank-skills', {
        method: 'POST',
        body: JSON.stringify({ query, top_k: 5 })
      });

      if (!data.matches || data.matches.length === 0) {
        container.innerHTML = '<p style="color: var(--text-muted); font-size: 0.85rem;">Подходящих навыков не найдено.</p>';
        return;
      }

      container.innerHTML = '';
      data.matches.forEach(m => {
        const sk = m.skill;
        const card = document.createElement('div');
        card.className = 'project-card';
        card.style.cursor = 'default';
        card.innerHTML = `
          <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 4px;">
            <span class="detail-badge" style="background: #3b82f6;">${escapeHtml(sk.domain)}</span>
            <span style="font-weight: 700; color: #10b981; font-size: 0.78rem;">BM25F: ${m.score}</span>
          </div>
          <h4 style="margin: 0 0 4px 0; font-size: 0.95rem;">${escapeHtml(sk.name)}</h4>
          <p style="font-size: 0.82rem; color: #94a3b8; margin-bottom: 6px;">${escapeHtml(sk.description)}</p>
          <div style="font-size: 0.72rem; color: var(--text-muted);">
            Ключевые слова: ${sk.keywords.map(k => `<code>${escapeHtml(k)}</code>`).join(' ')}
          </div>
        `;
        container.appendChild(card);
      });
    } catch (err) {
      container.innerHTML = `<p style="color: #ef4444;">Ошибка: ${err.message}</p>`;
    }
  }

  async function loadECCCandidates() {
    const container = $('ecc-candidates-results');
    if (!container) return;

    try {
      const candidates = await api('/api/ecc/synthesized-tools');
      if (!candidates || candidates.length === 0) {
        container.innerHTML = '<p style="color: var(--text-muted); font-size: 0.85rem;">Нет повторяющихся вызовов. Выполните одинаковые команды раннера для генерации кандидата в инструмент.</p>';
        return;
      }

      container.innerHTML = '';
      candidates.forEach(c => {
        const card = document.createElement('div');
        card.className = 'project-card';
        card.style.cursor = 'default';
        card.innerHTML = `
          <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 4px;">
            <span class="detail-badge" style="background: #eab308;">КАНДИДАТ</span>
            <span style="font-size: 0.75rem; color: var(--text-muted);">${c.occurrences} повторений</span>
          </div>
          <h4 style="margin: 0 0 4px 0; font-size: 0.95rem;"><code>${escapeHtml(c.proposed_function_name)}</code></h4>
          <pre style="background: #090b0e; border: 1px solid var(--border-color); padding: 6px; font-size: 0.75rem; border-radius: 4px; margin: 4px 0;">${escapeHtml(c.pattern)}</pre>
          <div style="font-size: 0.72rem; color: #10b981;">Уверенность синтезатора: ${Math.round(c.confidence_score * 100)}%</div>
        `;
        container.appendChild(card);
      });
    } catch (err) {
      container.innerHTML = `<p style="color: #ef4444;">Ошибка: ${err.message}</p>`;
    }
  }

  function escapeHtml(str) {
    if (!str) return '';
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
  }

  document.addEventListener('DOMContentLoaded', init);
})();
