// The name at the top of the Studio is the choice of a project (the owner's word 24.12.2026): the open project instead of the
// name of the program, a press opens the list of all. The first line of the list is the Studio itself: no project, the main
// page (a project may be called BuildBible too). The list is drawn by connected.js (renderNav, filterNav); here it is opened, walked with the keys and closed, and the
// name of what is open is shown.
(function () {
  'use strict';

  const button = document.getElementById('project-button'), list = document.getElementById('project-switch');
  if (!button || !list || !list.showPopover) return;
  const pic = button.querySelector('.ps-pic'), name = button.querySelector('.ps-name'), search = document.getElementById('nav-search');
  const home = document.getElementById('ps-home'), waits = document.getElementById('ps-waits');
  const isOpen = () => list.matches(':popover-open');
  const lines = () => [...list.querySelectorAll('button')].filter(b => b.offsetParent);

  function paint(project) {
    pic.replaceChildren(project ? window.BBConnected.icon(project) : home.querySelector('.pj-icon').cloneNode(true));
    name.textContent = project ? project.name || project.id : 'BuildBible Studio';
    button.title = project ? `${name.textContent}. Нажмите, чтобы сменить проект` : 'Выбрать проект';
    home.classList.toggle('active', !project); home.ariaCurrent = project ? null : 'true';
  }
  // The list of projects may take the Studio seconds: until it comes the name is the one of the last time, not that of the program.
  const KEPT = 'bb_studio_header_v1';
  let kept = null;
  function now() {
    const id = window.BBConnected.current(), row = window.BBConnected.row(id);
    paint(id ? row || (kept && kept.id === id ? kept : { id }) : null);
    if (row) try { localStorage.setItem(KEPT, JSON.stringify({ id, name: row.name, appearance: row.appearance })); } catch (e) { /* private mode */ }
  }
  try {
    const place = window.BBPlace?.initial;
    kept = JSON.parse(localStorage.getItem(KEPT));
    if (kept && kept.id === (place?.projectId || place?.project)) paint(kept);
  } catch (e) { /* the name comes with the list */ }

  let early = false;  // opened before the projects had come: the keyboard goes to the search when they do
  function show() {
    if (!isOpen()) list.showPopover();
    early = search.hidden;
    // on a phone the field would raise the keyboard over the list
    const to = window.matchMedia('(pointer: coarse)').matches || search.hidden ? list.querySelector('.nav-project.active, .ps-home.active') || lines()[0] : search;
    to?.focus();
  }

  list.addEventListener('toggle', ev => {
    button.setAttribute('aria-expanded', String(ev.newState === 'open'));
    if (ev.newState === 'open') { show(); list.querySelector('.nav-project.active')?.scrollIntoView({ block: 'nearest' }); }
  });
  // What was looked for goes with the list at once: were it opened again before ``toggle`` comes, the old word would hide the projects.
  list.addEventListener('beforetoggle', ev => { if (ev.newState === 'closed' && search.value) { search.value = ''; search.dispatchEvent(new Event('input')); } });
  // Any choice of his closes the list; a group only folds. The Studio itself presses these lines too, when a page opens by itself.
  list.addEventListener('click', ev => { if (ev.isTrusted && ev.target.closest('.nav-project, .nav-item, .ps-home')) list.hidePopover(); });
  home.addEventListener('click', () => window.BBConnected.home());
  // A press inside a tool goes to its frame and never reaches this page.
  window.addEventListener('blur', () => { if (isOpen() && document.activeElement?.tagName === 'IFRAME') list.hidePopover(); });

  list.addEventListener('keydown', ev => {
    const all = lines(), at = all.indexOf(document.activeElement), to = { ArrowDown: at + 1, ArrowUp: at - 1 }[ev.key];
    if (to !== undefined) {
      ev.preventDefault();
      if (to < 0 && at >= 0 && !search.hidden) search.focus(); else all[(to + all.length) % all.length]?.focus();
    } else if (ev.key === 'Enter' && ev.target === search) {
      ev.preventDefault();
      const found = search.value.trim() && all.find(b => b.matches('.nav-project'));
      if (found) { list.hidePopover(); found.click(); }
    }
  });
  document.addEventListener('keydown', ev => {
    if (ev.key !== '/' || ev.ctrlKey || ev.metaKey || ev.altKey || document.querySelector('dialog:modal')) return;
    const at = document.activeElement;
    // the search of a list that has just closed keeps the keyboard for a moment more: he does not write there any longer
    if ((/^(INPUT|TEXTAREA|SELECT)$/.test(at.tagName) || at.isContentEditable) && at.checkVisibility()) return;
    ev.preventDefault();
    show();
  });

  document.addEventListener('bb:projects', ev => {
    const total = ev.detail.reduce((n, r) => n + (r.attention || 0), 0);
    waits.textContent = String(total); waits.hidden = !total;
    now();
    if (early && isOpen()) show();
  });
  document.addEventListener('bb:current-project', now);
})();
