// A project BuildBible already keeps, on «Добавить проекты»: carried over from another computer or disk, it is opened with its
// history instead of being connected anew. The server finds what is kept in the folder he shows and where its product lies now.
(function () {
  'use strict';

  const el = globalThis.BBControls.shell, { plural } = window.BBWords;
  const said = path => /^[a-z]:\//i.test(path) ? path.replaceAll('/', '\\') : path; // as it is written everywhere else on the screen
  let kept = null; // { folder, rows, cut, notes: { folder: text } } of the folder he has shown, while the page is open
  let looks = 0, opening = Promise.resolve(); // the last look at that folder; the last opening of a project, done or under way

  /** ``page``: what the list of projects lends: api, toast, show (open a project), refresh (read the side menu anew). */
  function block(page) {
    const host = el('section', { class: 'cx-block pl-ready' });
    const ask = (url, body) => page.api(url, { method: 'POST', body: JSON.stringify(body) });

    /** Puts one project in the list. What git cannot show only he can tell: the server makes the question, he is asked once. */
    async function open(row, product) {
      const body = { folder: row.folder, product: product || row.product };
      try { return await ask('/api/connected/open', body); }
      catch (e) {
        if (e.status !== 409) throw e;
        return window.confirm(e.message) ? ask('/api/connected/open', { ...body, same: true }) : null;
      }
    }

    /** The folder is gone: ask for it anew. Not while he opens a project out of it, and not over what he has been told of that. */
    async function forget(was) {
      for (let before = null; before !== opening;) { before = opening; await before; }
      if (kept !== was || Object.values(was.notes).some(Boolean)) return;
      kept = null;
      paint();
    }

    /** What is kept in the folder now: a project may have been taken off the list or put in it since he has shown it. */
    async function look(folder) {
      const mine = looks += 1;
      let answer, before;
      do {   // what was asked before a project was opened knows nothing of it, and would put its row back as it was
        before = opening;
        await before;
        answer = await ask('/api/connected/ready', { folder });
        if (mine !== looks) return;
      } while (before !== opening);
      const { projects, cut } = answer;
      kept = { folder, rows: projects, cut, notes: kept?.folder === folder ? kept.notes : {} };
      paint();
    }

    function openRow(list, row, product) {
      const id = putIn(list, row, product);
      opening = id;
      return id;
    }
    /** ``list``: the folder the row is of. By the time he has chosen where the project lies, or the answer comes, it may be off the screen. */
    async function putIn(list, row, product) {
      const { notes } = list;
      notes[row.folder] = '';
      try {
        const made = await open(row, product);
        if (!made) return null;
        const shown = kept?.rows.find(r => r.folder === row.folder); // the list may have been read anew while he was choosing
        for (const one of new Set([row, shown ?? row])) Object.assign(one, { state: 'connected', id: made.project_id, product: made.product });
        if (!made.lost.length) return made.project_id;
        notes[row.folder] = `Проект открыт, но эти его папки не нашлись: ${made.lost.map(said).join(', ')}. Их можно указать заново в настройках проекта.`;
        return null; // he reads it here first, «Перейти» is beside it
      } catch (e) { notes[row.folder] = e.message; return null; }
      finally { // what he is told stands beside the project, and where another folder is on the screen by now it is said aloud
        if (notes[row.folder] && kept?.notes !== notes) { if (kept) page.toast(notes[row.folder], true); else kept = list; }
      }
    }

    async function choose(button) {
      const folder = await window.BBFolderPicker.pick('');
      if (!folder) return;
      button.disabled = true;
      try { await look(folder); }
      catch (e) { button.disabled = false; page.toast(e.message, true); }
    }

    function line(row) {
      const list = kept;
      const act = (text, run) => el('button', { class: 'secondary', type: 'button', on: { click: async ev => {
        ev.currentTarget.disabled = true;
        const id = await run();
        if (id) { await page.refresh(); page.show(id); return; }
        if (row.state === 'connected') await page.refresh();
        paint();
      } } }, text);
      const where = row.state === 'taken' ? `уже подключён из ${row.from}` : row.state === 'broken' ? row.why
        : row.state === 'namesake' ? `в списке уже есть другой проект с тем же внутренним именем, его история в ${row.from}` : row.state === 'lost' ? `раньше лежал в ${said(row.was)}, здесь этой папки нет` : row.product;
      return el('li', { class: 'pl-ready-row', 'data-state': row.state }, el('span', { class: 'pl-place-text' },
        el('span', { class: 'pl-place-name', title: row.folder }, row.name), el('span', { class: 'pl-place-path' }, where),
        kept.notes[row.folder] ? el('span', { class: 'cx-warn' }, kept.notes[row.folder]) : null),
      row.state === 'ready' ? act('Открыть', () => openRow(list, row))
        : row.state === 'lost' ? act('Указать папку…', async () => { const to = await window.BBFolderPicker.pick(''); return to ? openRow(list, row, to) : null; })
          : row.state === 'connected' ? act('Перейти', async () => row.id) : null);
    }

    function paint() {
      const list = kept, rows = kept ? kept.rows : [], ready = rows.filter(r => r.state === 'ready');
      const pick = el('button', { class: 'pl-add', type: 'button', on: { click: ev => choose(ev.currentTarget) } }, kept ? 'Показать другую папку…' : 'Открыть готовый проект…');
      const all = ready.length < 2 ? null : el('button', { class: 'primary pl-ready-all', type: 'button', on: { click: async ev => {
        const button = ev.currentTarget;
        button.disabled = true;
        for (const [n, row] of ready.entries()) { button.textContent = `Открываю ${n + 1} из ${ready.length}…`; await openRow(list, row); }
        await page.refresh();
        paint();
      } } }, `Открыть все: ${ready.length}`);
      host.replaceChildren(el('h3', {}, 'Перенесли с другого компьютера или диска?'),
        kept ? el('p', { class: 'pl-ready-said' }, rows.length ? `В этой папке ${rows.length} ${plural(rows.length, 'готовый проект', 'готовых проекта', 'готовых проектов')}.`
          : 'Готовых проектов здесь нет. История проекта обычно лежит в папке _buildbible рядом с ним.',
        kept.cut ? ' Папок здесь слишком много, просмотрены не все. Покажите саму папку _buildbible.' : '')
          : el('p', { class: 'pl-ready-said' }, 'Проект откроется вместе с задачами, ответами, оценками и журналом. Выберите папку с его историей или всю папку _buildbible.'),
        ...(rows.length ? [el('ul', { class: 'pl-places' }, rows.map(line))] : []), ...(all ? [all] : []), pick);
    }
    paint();
    if (kept) { const was = kept; look(was.folder).catch(() => forget(was)); }
    return host;
  }

  window.BBReady = { block };
})();
