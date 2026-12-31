// Folder picker: the browser does not give full paths, so the Studio shows the owner's
// drives and folders itself. The server only reads (GET /api/fs/browse); nothing is
// created or changed. Text only through textContent.
//
//   BBFolderPicker.pick(initialPath) -> Promise<string|null>
//   <button data-browse="input-id" [data-browse-mode="append"]> — wired on load.
(function () {
  'use strict';

  let open = null; // one picker at a time

  const el = globalThis.BBControls.shell;

  async function browse(path) {
    const url = '/api/fs/browse' + (path ? '?path=' + encodeURIComponent(path) : '');
    const res = await fetch(url, { headers: { Accept: 'application/json' } });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Папку не удалось открыть');
    return body;
  }

  // "D:\projects\my-app" -> [["D:", "D:\"], ["projects", "D:\projects"], ["my-app", "D:\projects\my-app"]]
  function crumbs(path) {
    const unc = /^\\\\([^\\]+)\\([^\\]+)\\?(.*)$/.exec(path); // \\server\share\rest
    if (unc) {
      let acc = `\\\\${unc[1]}\\${unc[2]}\\`;
      const out = [[`\\\\${unc[1]}\\${unc[2]}`, acc]];
      unc[3].split(/[\\/]+/).filter(Boolean).forEach(p => { acc = acc.replace(/\\$/, '') + '\\' + p; out.push([p, acc]); });
      return out;
    }
    const sep = path.includes('\\') || /^[A-Za-z]:/.test(path) ? '\\' : '/';
    const parts = path.split(/[\\/]+/).filter(Boolean);
    const out = [];
    let acc = '';
    if (sep === '/') { out.push(['/', '/']); acc = ''; }
    parts.forEach((p, i) => {
      if (sep === '\\' && i === 0) { acc = p + '\\'; out.push([p, acc]); return; }
      acc = sep === '/' ? acc + '/' + p : acc.replace(/\\$/, '') + '\\' + p;
      out.push([p, acc]);
    });
    return out;
  }

  const sameRoot = (root, path) => !!path && path.toLowerCase().startsWith(root.toLowerCase().replace(/[\\/]$/, ''));

  function pick(initialPath) {
    if (open) open.close(null);
    return new Promise(resolve => {
      const opener = document.activeElement;
      let state = null;
      let busy = false;

      const title = el('h2', { id: 'fp-title' }, 'Выбор папки');
      const close = el('button', { class: 'fp-x', type: 'button', 'aria-label': 'Закрыть' }, '×');
      const drives = el('div', { class: 'fp-drives', role: 'group', 'aria-label': 'Диски' });
      const up = el('button', { class: 'fp-up', type: 'button', title: 'На уровень выше (Backspace)' }, 'Вверх');
      const trail = el('nav', { class: 'fp-crumbs', 'aria-label': 'Путь' });
      const note = el('p', { class: 'fp-note', role: 'status' });
      const list = el('div', { class: 'fp-list', role: 'list', 'aria-label': 'Папки', tabindex: '-1' });
      const current = el('span', { class: 'fp-current-path' });
      const cancel = el('button', { class: 'secondary', type: 'button' }, 'Отмена');
      const choose = el('button', { class: 'primary', type: 'button' }, 'Выбрать эту папку');
      const dialog = el('div', { class: 'fp', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'fp-title' },
        el('header', { class: 'fp-head' }, title,
          el('span', { class: 'fp-sub' }, 'Студия только читает папки — ничего не создаёт и не меняет'), close),
        el('div', { class: 'fp-bar' }, drives, el('div', { class: 'fp-path' }, up, trail)),
        note, list,
        el('footer', { class: 'fp-foot' },
          el('div', { class: 'fp-current' }, el('span', { class: 'fp-current-label' }, 'Будет выбрана'), current),
          el('div', { class: 'fp-actions' }, cancel, choose)));
      const backdrop = el('div', { class: 'fp-backdrop' }, dialog);

      function finish(value) {
        if (!open) return;
        open = null;
        document.removeEventListener('keydown', onKey, true);
        backdrop.remove();
        if (opener && typeof opener.focus === 'function' && document.contains(opener)) opener.focus();
        resolve(value);
      }

      function rows() { return [...list.querySelectorAll('.fp-open')]; }

      function render(data) {
        state = data;
        // Quick ways to the owner's folders of projects; one of them is simply "the folder with projects".
        const homes = data.places && data.places.length ? data.places : data.depot ? [{ path: data.depot }] : [];
        const home = homes.map(h => el('button', { class: 'fp-drive fp-home' + (data.path === h.path ? ' on' : ''),
          type: 'button', title: h.path, on: { click: () => go(h.path) } }, homes.length === 1 ? 'Папка с проектами' : h.name));
        const inDrive = r => sameRoot(r, data.path) && !homes.some(h => data.path === h.path);
        drives.replaceChildren(...home, ...data.roots.map(r => el('button', {
          class: 'fp-drive' + (inDrive(r) ? ' on' : ''), type: 'button',
          'aria-pressed': inDrive(r) ? 'true' : 'false', title: r,
          on: { click: () => go(r) } }, r.replace(/[\\/]$/, '') || r)));
        const parts = data.path ? crumbs(data.path) : [];
        trail.replaceChildren(data.path
          ? el('button', { class: 'fp-crumb', type: 'button', on: { click: () => go(null) } }, 'Диски')
          : el('span', { class: 'fp-crumb here', 'aria-current': 'location' }, 'Диски'),
          ...parts.flatMap(([name, path], i) => [el('span', { class: 'fp-sep', 'aria-hidden': 'true' }, '/'),
            i === parts.length - 1
              ? el('span', { class: 'fp-crumb here', 'aria-current': 'location' }, name)
              : el('button', { class: 'fp-crumb', type: 'button', on: { click: () => go(path) } }, name)]));
        up.disabled = !data.path;
        const items = data.folders.map(f => {
          const tags = [];
          // Fixed order, right-aligned: «проект» always stands next to its «Выбрать».
          if (f.shortcut) tags.push(el('span', { class: 'wz-tag fp-tag-link' }, 'ярлык'));
          if (f.git) tags.push(el('span', { class: 'wz-tag fp-tag-git' }, 'git'));
          if (f.project) tags.push(el('span', { class: 'wz-tag fp-tag-project' }, 'проект'));
          const glyph = !data.path ? 'drive' : (f.project ? 'project' : '') + (f.shortcut ? ' link' : '');
          const openBtn = el('button', { class: 'fp-open', type: 'button', title: f.path,
            on: { click: () => go(f.path) } },
            el('span', { class: 'fp-glyph ' + glyph, 'aria-hidden': 'true' }),
            el('span', { class: 'fp-name' }, el('span', {}, f.name),
              f.shortcut ? el('small', {}, '→ ' + f.path) : null),
            tags.length ? el('span', { class: 'fp-tags' }, ...tags) : null);
          return el('div', { class: 'fp-row' + (f.project ? ' is-project' : ''), role: 'listitem' }, openBtn,
            f.project ? el('button', { class: 'secondary small fp-pick', type: 'button', 'aria-label': 'Выбрать ' + f.name,
              on: { click: () => finish(f.path) } }, 'Выбрать') : el('span', { class: 'fp-pick-slot', 'aria-hidden': 'true' }));
        });
        list.replaceChildren(...items);
        if (!items.length) list.appendChild(el('p', { class: 'fp-empty' }, !data.path ? 'Диски не найдены.'
          : data.files ? `Других папок внутри нет, файлов здесь: ${data.files}.` : 'Папка пустая.'));
        note.textContent = data.truncated ? 'Показаны первые 1000 папок.' : '';
        note.classList.remove('bad', 'warn');
        current.replaceChildren(el('bdi', {}, data.path || 'папка не выбрана — откройте диск'));
        current.title = data.path || '';
        choose.disabled = !data.path;
        list.scrollTop = 0;
      }

      function focusFirst() { (rows()[0] || choose).focus(); }

      async function go(path) {
        if (busy) return;
        busy = true;
        list.setAttribute('aria-busy', 'true');
        try {
          render(await browse(path));
          focusFirst();
        } catch (e) {
          if (!state) { try { render(await browse(null)); } catch (_) { /* the note says enough */ } }
          note.textContent = e.message;
          note.classList.add('bad');
        } finally {
          busy = false;
          list.removeAttribute('aria-busy');
        }
      }

      // Start from the given folder (or its nearest existing parent), otherwise from the
      // folder with projects, otherwise from the drives.
      async function start() {
        const given = (initialPath || '').trim();
        if (given) {
          const tries = crumbs(given).map(([, p]) => p).reverse();
          for (const [i, path] of tries.entries()) {
            try {
              render(await browse(path));
              if (i) { note.textContent = `Папки «${given}» нет — открыта ближайшая существующая.`; note.classList.add('warn'); }
              focusFirst();
              return;
            } catch (e) {
              if (i === tries.length - 1 || !/не найдена/.test(e.message)) { await go(null); note.textContent = e.message; note.classList.add('bad'); return; }
            }
          }
        }
        try {
          const top = await browse(null);
          if (top.depot) { await go(top.depot); return; }
          render(top);
          focusFirst();
        } catch (e) { note.textContent = e.message; note.classList.add('bad'); }
      }

      function onKey(ev) {
        if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); finish(null); return; }
        if (ev.key === 'Tab') { // keep focus inside the dialog
          const items = [...dialog.querySelectorAll('button:not([disabled])')];
          if (!items.length) return;
          const first = items[0], last = items[items.length - 1];
          if (ev.shiftKey && document.activeElement === first) { ev.preventDefault(); last.focus(); }
          else if (!ev.shiftKey && document.activeElement === last) { ev.preventDefault(); first.focus(); }
          return;
        }
        const all = rows();
        const at = all.indexOf(document.activeElement);
        if (ev.key === 'Backspace' && state && state.path) { ev.preventDefault(); go(state.parent); return; }
        if (at < 0) return;
        const move = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1, PageDown: at + 10, PageUp: at - 10 }[ev.key];
        if (move === undefined) {
          if (ev.key === 'ArrowRight') { ev.preventDefault(); all[at].click(); }
          if (ev.key === 'ArrowLeft' && state && state.path) { ev.preventDefault(); go(state.parent); }
          return;
        }
        ev.preventDefault();
        all[Math.max(0, Math.min(all.length - 1, move))].focus();
      }

      close.addEventListener('click', () => finish(null));
      cancel.addEventListener('click', () => finish(null));
      choose.addEventListener('click', () => { if (state && state.path) finish(state.path); });
      up.addEventListener('click', () => { if (state && state.path) go(state.parent); });
      backdrop.addEventListener('mousedown', ev => { if (ev.target === backdrop) finish(null); });
      document.addEventListener('keydown', onKey, true);
      open = { close: finish };
      document.body.appendChild(backdrop);
      close.focus();
      start();
    });
  }

  // Declarative buttons: <button data-browse="input-id" data-browse-mode="append">
  function wire(root) {
    (root || document).querySelectorAll('button[data-browse]').forEach(btn => {
      if (btn.dataset.browseWired) return;
      btn.dataset.browseWired = '1';
      btn.addEventListener('click', async () => {
        const field = document.getElementById(btn.dataset.browse);
        if (!field) return;
        const append = btn.dataset.browseMode === 'append';
        const lines = field.value.split('\n').map(s => s.trim()).filter(Boolean);
        const chosen = await pick(append ? lines[lines.length - 1] || '' : field.value);
        if (!chosen) return;
        field.value = append ? (lines.includes(chosen) ? lines : [...lines, chosen]).join('\n') : chosen;
        field.dispatchEvent(new Event('input', { bubbles: true }));
      });
    });
  }

  window.BBFolderPicker = { pick, wire };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => wire()); else wire();
})();
