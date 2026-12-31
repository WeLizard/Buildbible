// «Свои инструменты»: folders with tools the owner made or was given. BuildBible reads them where they lie
// (/api/workbench/plugins); the list says what each folder gave and why it gave nothing. How to make one: docs/MAKE_A_TOOL.md.
(function () {
  'use strict';

  const el = globalThis.BBControls.shell;

  async function ask(path, options) {
    const res = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...options });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Студия не ответила. Попробуйте ещё раз.');
    return data;
  }

  /** ``changed``: called after the list of tools has changed, so that the page behind shows them. */
  function open(changed = () => {}) {
    if (document.querySelector('dialog.tp-dialog[open]')) return; // a closed one stays in the page until the next picture
    const list = el('div', { class: 'tp-folders' }, el('p', { class: 'cx-muted' }, 'Читаю…'));
    const says = el('span', { class: 'tg-says', role: 'status' });
    const add = el.action({ class: 'primary', 'data-act': 'add-folder', on: { click: choose } }, 'Добавить папку');
    const guide = el('a', { target: '_blank', rel: 'noopener noreferrer', hidden: true }, 'Как сделать свой инструмент ↗');
    const dialog = el('dialog', { class: 'mb-dialog tg-dialog tp-dialog', 'aria-labelledby': 'tp-tools-title' },
      el('h3', { id: 'tp-tools-title' }, 'Свои инструменты'),
      el('div', { class: 'tg-body' },
        el('p', { class: 'tg-lead' }, 'Укажите папку с инструментом, и он появится в меню. Файлы останутся на своём месте.'),
        el('p', { class: 'tp-care' }, 'Код из папки выполняется на этом компьютере с теми же правами, что и BuildBible. Добавляйте свой инструмент или тот, автору которого доверяете.'),
        list, guide),
      el('div', { class: 'mb-dlg-actions' }, says, add, el.action({ class: 'secondary', on: { click: () => dialog.close() } }, 'Закрыть')));

    function row(folder) {
      const names = folder.tools.map(t => el.action({ class: 'tp-tool', 'data-tool': t.id, on: { click: () => { dialog.close(); show(t.id); } } }, t.title));
      const away = el.action({ class: 'secondary small', 'aria-label': `Убрать из списка: ${folder.path}`,
        title: 'Инструмент уйдёт из меню. Папка и её файлы останутся', on: { click: () => change('Убираю…', 'Папка убрана из списка. Её файлы на месте.',
          () => ask(`/api/workbench/plugins?path=${encodeURIComponent(folder.path)}`, { method: 'DELETE' })) } }, 'Убрать');
      return el('div', { class: 'tp-folder' },
        el('div', { class: 'tp-folder-tx' }, names.length ? el('div', { class: 'tp-names' }, names) : null, el('span', { class: 'tp-path' }, folder.path),
          folder.problem ? el('p', { class: 'tp-problem', role: 'alert' }, `Не открылся. ${folder.problem}`) : null), away);
    }

    const paint = plugins => list.replaceChildren(...(plugins.length ? plugins.map(row) : [el('p', { class: 'cx-muted' }, 'Пока ни одной папки.')]));

    async function change(doing, done, work) {
      add.disabled = true;
      says.textContent = doing;
      try {
        const data = await work();
        paint(data.plugins);
        await window.BBTools.refresh();
        changed();
        says.textContent = typeof done === 'function' ? done(data) : done;
      } catch (e) { says.textContent = e.message; }
      add.disabled = false;
    }

    // The picker is a layer of the page: a modal window over it would hide it, so this one steps aside.
    async function choose() {
      dialog.close();
      const path = await window.BBFolderPicker.pick('');
      document.body.append(dialog);
      dialog.showModal();
      if (!path) { add.focus(); return; }
      await change('Добавляю…', data => {
        const mine = data.plugins.find(p => p.path.toLowerCase() === path.replace(/[\\/]+$/, '').toLowerCase());
        return mine && !mine.problem ? `Готово: «${mine.tools.map(t => t.title).join('», «')}» в меню.` : '';
      }, () => ask('/api/workbench/plugins', { method: 'POST', body: JSON.stringify({ path }) }));
    }

    function show(id) {
      const tool = window.BBTools.shops().find(t => t.id === id);
      if (tool) window.BBTools.openShop(tool);
    }

    dialog.addEventListener('close', () => dialog.remove());
    document.body.append(dialog);
    dialog.showModal();
    ask('/api/workbench/plugins').then(d => paint(d.plugins), e => list.replaceChildren(el('p', { class: 'cx-warn' }, e.message)));
    ask('/api/about').then(d => { guide.href = d.guides.tool; guide.hidden = false; }, () => {}); // without the address there is no link
  }

  window.BBOwnTools = { open };
})();
