// «Памятка агенту»: what any agent reads before it works with a tool — the text that comes with the tool and the
// owner's own words, for every project and for the open one (onboarding/tool_guides.py). The button stands in the bar
// of every tool (toolview.js); agents get the same memo through MCP (tool_help). Everything is shown as text.
(function () {
  'use strict';

  // a phone or a tablet of the owner reads; the server takes these words only from the computer and the owner's own entry
  const readOnly = () => document.documentElement.dataset.mobileDevice === 'true';

  const SCOPES = [
    ['everywhere', () => 'Для всех проектов', 'Как здесь принято работать, что брать за образец, чего не делать'],
    ['project', memo => `Только для проекта «${memo.projectName}»`, 'Имена, папки и договорённости этого проекта'],
  ];

  const el = globalThis.BBControls.shell;

  const urlOf = memo => `/api/connected/${encodeURIComponent(memo.project)}/tools/${encodeURIComponent(memo.tool)}/guide`;

  async function ask(memo, body) {
    const res = await fetch(urlOf(memo), body ? { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
    const data = await res.json().catch(() => ({}));
    if (res.ok) return data;
    throw Object.assign(new Error(typeof data.detail === 'string' ? data.detail : 'Студия не ответила. Попробуйте ещё раз.'), { status: res.status });
  }

  function known(data) {
    const list = (title, rows) => (rows.length ? [el('p', { class: 'ag-head' }, title), el('ul', {}, rows.map(r => el('li', {}, r)))] : []);
    const prose = text => (window.BBRuns && window.BBRuns.prose ? window.BBRuns.prose(text) : el('pre', {}, text));
    return el('details', { class: 'tg-known' }, el('summary', {}, 'Что агент уже знает'),
      el('p', {}, data.about), data.guide ? prose(data.guide) : el('p', { class: 'cx-muted' }, 'Готового текста у этого инструмента нет.'),
      el('div', { class: 'ag-prose' }, list('Операции', data.operations.map(o => `${o.title} (${o.id})`)), list('Действия', data.actions.map(a => `${a.name}: ${a.about}`))));
  }

  /** One text of the owner: what is on the disk, what is typed and what to do when it was changed meanwhile. */
  function field(memo, data, [scope, title, hint], changed) {
    const reads = readOnly(), blank = reads && !data.notes[scope].text;
    const area = el('textarea', { rows: blank ? 1 : scope === 'project' ? 4 : 7, maxlength: data.limit, placeholder: reads ? 'Пока пусто' : hint, spellcheck: 'true', readonly: reads, on: { input: changed } });
    const other = el('div', { class: 'tg-other', role: 'alert', hidden: true });
    let saved = data.notes[scope];
    area.value = saved.text;
    return {
      title: title(memo),
      node: el('div', { class: 'tg-field' }, el('label', {}, title(memo), area), other),
      dirty: () => area.value.trim() !== saved.text,
      async save() {
        try {
          saved = await ask(memo, { scope, text: area.value, sha: saved.sha });
          other.hidden = true;
        } catch (e) {
          if (e.status !== 409) throw e;
          saved = (await ask(memo)).notes[scope];
          other.replaceChildren(el('p', {}, 'Этот текст успели изменить в другом окне. Сейчас записано:'), el('pre', {}, saved.text || '(пусто)'),
            el('p', {}, 'Если нажать «Сохранить» ещё раз, останется ваш вариант.'));
          other.hidden = false;
          throw new Error('Не сохранено: текст изменился.');
        }
      },
    };
  }

  async function open(memo) {
    if (document.querySelector('dialog.tg-dialog[open]')) return;
    const body = el('div', { class: 'tg-body' }, el('p', { class: 'cx-muted' }, 'Читаю…'));
    const says = el('span', { class: 'tg-says', role: 'status' });
    const save = el.action({ class: 'primary', disabled: true, hidden: readOnly(), on: { click: store } }, 'Сохранить');
    const shut = el.action({ class: 'secondary', on: { click: () => leave() } }, 'Закрыть');
    const dialog = el('dialog', { class: 'mb-dialog tg-dialog', 'aria-labelledby': 'tg-title' },
      el('h3', { id: 'tg-title' }, `Памятка агенту: ${memo.title}`), body, el('div', { class: 'mb-dlg-actions' }, says, save, shut));
    let fields = [], warned = false;
    const dirty = () => fields.some(f => f.dirty());
    const paint = text => { save.disabled = !dirty(); shut.textContent = 'Закрыть'; warned = false; says.textContent = text || ''; };

    /** Typed words are not lost by a stray Esc: the first try to close says so, the second one closes. */
    function leave(ev) {
      if (!dirty() || warned) { if (!ev) dialog.close(); return; }
      if (ev) ev.preventDefault();
      warned = true;
      says.textContent = 'Слова не сохранены.';
      shut.textContent = 'Закрыть без сохранения';
    }

    async function store() {
      save.disabled = true;
      says.textContent = 'Сохраняю…';
      const done = [];
      try {
        for (const f of fields) if (f.dirty()) { await f.save(); done.push(f.title); }
        paint('Сохранено. Агенты прочтут это при следующей работе с инструментом.');
      } catch (e) { paint(done.length ? `«${done[0]}» сохранено. Второй текст — нет: ${e.message}` : e.message); }
    }

    dialog.addEventListener('cancel', leave);
    dialog.addEventListener('close', () => dialog.remove());
    document.body.appendChild(dialog);
    dialog.showModal();
    try {
      const data = await ask(memo);
      fields = SCOPES.map(s => field(memo, data, s, () => paint()));
      body.replaceChildren(el('p', { class: 'tg-lead' }, 'Любой агент читает это до того, как взяться за инструмент. Ваши слова для него важнее готового текста.' + (readOnly() ? ' Изменить их можно на компьютере.' : '')),
        ...fields.map(f => f.node), known(data));
    } catch (e) { body.replaceChildren(el('p', { class: 'cx-warn' }, e.message)); }
  }

  const button = memo => el.action({ class: 'secondary small', 'data-act': 'memo', 'data-agent-guide': urlOf(memo),
    title: 'Что агент должен знать об этом инструменте: готовый текст и ваши слова', 'aria-label': 'Памятка агенту', on: { click: () => open(memo) } },
    window.BBIcons ? window.BBIcons.icon('book', 17) : null, el('span', { class: 'tv-act-text' }, 'Памятка'));

  window.BBToolGuide = { button, open };
})();
