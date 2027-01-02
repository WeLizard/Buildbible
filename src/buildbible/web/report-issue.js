// «Сообщить об ошибке BuildBible»: the person says what happened, the server returns the whole text without anything
// personal (/api/about/draft), and the form on GitHub opens in the browser. Nothing leaves the computer before that click,
// and the report appears only when the person sends it there. The address and the questions are data (catalog/community.json).
(function () {
  'use strict';

  const el = globalThis.BBControls.shell;
  const typed = { kind: '', fields: {} }; // what was typed stays until the page is closed: a stray Esc loses nothing

  async function ask(path, body) {
    const res = await fetch(path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Студия не ответила. Попробуйте ещё раз.');
    return data;
  }

  async function open() {
    if (document.querySelector('dialog.tp-dialog[open]')) return; // a closed one stays in the page until the next picture
    const body = el('div', { class: 'tg-body' }, el('p', { class: 'cx-muted' }, 'Читаю…'));
    const heading = el('h3', { id: 'tp-report-title' }, 'Сообщить об ошибке BuildBible');
    const says = el('span', { class: 'tg-says', role: 'status' });
    const copy = el.action({ class: 'secondary', disabled: true, on: { click: () => copied('Текст скопирован.') } }, 'Скопировать текст');
    const go = el('a', { class: 'primary tp-go', role: 'link', 'aria-disabled': 'true', target: '_blank', rel: 'noopener noreferrer' }, 'Открыть форму на GitHub ↗');
    const dialog = el('dialog', { class: 'mb-dialog tg-dialog tp-dialog tp-report', 'aria-labelledby': 'tp-report-title' },
      heading, body,
      el('div', { class: 'mb-dlg-actions' }, says, go, copy, el.action({ class: 'secondary', on: { click: () => dialog.close() } }, 'Закрыть')));
    let draft = null, timer = 0, turn = 0;
    dialog.addEventListener('close', () => { clearTimeout(timer); dialog.remove(); });
    document.body.append(dialog);
    dialog.showModal();

    let about;
    try { about = await ask('/api/about'); } catch (e) { body.replaceChildren(el('p', { class: 'cx-warn' }, e.message)); return; }
    const kinds = about.kinds, seen = el('div', { class: 'tp-seen' }), form = el('div', { class: 'tp-form' });
    if (!kinds.some(k => k.id === typed.kind)) typed.kind = kinds[0].id;

    const text = () => `${draft.title}\n\n${draft.body}`;
    async function copied(words) {
      try { await navigator.clipboard.writeText(text()); says.textContent = words; } catch (e) { says.textContent = 'Скопировать не вышло: выделите текст и скопируйте его сами.'; }
    }
    go.addEventListener('click', ev => {
      if (!go.href) { ev.preventDefault(); return; }
      if (draft.by_hand) copied('Текст длинный, в ссылку он не поместился. Он скопирован: вставьте его в первое поле формы.');
      else says.textContent = 'Форма открыта в браузере. Заявка появится, когда вы отправите её там.';
    });

    // Until the text on the screen is the one that would leave, there is no address to open.
    function ready(on) {
      copy.disabled = !on;
      if (on) { go.href = draft.url; go.removeAttribute('aria-disabled'); } else { go.removeAttribute('href'); go.setAttribute('aria-disabled', 'true'); }
    }

    function paint() {
      ready(!draft.missing.length);
      globalThis.BBControls.setChildren(seen, el('h4', {}, 'Что уйдёт на GitHub'), draft.key ? el('p', { class: 'tp-key' }, draft.key) : null, el('p', { class: 'tp-care' }, draft.check),
        el('div', { class: 'tp-text', tabindex: '0', role: 'group', 'aria-label': 'Текст заявки' }, draft.title ? el('b', { class: 'tp-text-title' }, draft.title) : null,
          draft.parts.length ? draft.parts.map(p => el('div', {}, el('span', { class: 'tp-text-part' }, p.title), el('p', {}, p.text))) : el('p', { class: 'cx-muted' }, 'Здесь появится текст, когда вы его напишете.')),
        draft.replaced.length ? el('p', { class: 'tp-taken' }, `Убрано личное: ${draft.replaced.map(r => (r.count > 1 ? `${r.what} (${r.count})` : r.what)).join(', ')}.`) : null);
    }

    async function read() {
      const mine = ++turn;
      try {
        const got = await ask('/api/about/draft', { kind: typed.kind, fields: typed.fields[typed.kind] || {} });
        if (mine !== turn) return; // more was typed meanwhile
        draft = got;
        paint();
      } catch (e) { if (mine === turn) says.textContent = e.message; }
    }
    const later = () => { ready(false); says.textContent = ''; turn++; clearTimeout(timer); timer = setTimeout(read, 350); };

    function questions() {
      const kind = kinds.find(k => k.id === typed.kind), said = typed.fields[kind.id] || (typed.fields[kind.id] = {});
      form.replaceChildren(el('p', { class: 'cx-muted' }, kind.about), ...kind.fields.map((f, i) => {
        const area = el('textarea', { rows: i ? 2 : 3, placeholder: f.hint || '', maxlength: 6000, 'data-field': f.id, required: !!f.required, on: { input: () => { said[f.id] = area.value; later(); } } });
        area.value = said[f.id] || '';
        return el('div', { class: 'tg-field' }, el('label', {}, f.title, area));
      }));
    }

    const offer = el('input', { type: 'checkbox', checked: about.offer, on: { change: async () => {
      try { await ask('/api/about/sharing', { offer: offer.checked }); } catch (e) { offer.checked = !offer.checked; says.textContent = e.message; }
    } } });
    const ways = el('div', { class: 'segmented tp-kinds', role: 'group', 'aria-label': 'О чём сообщить' }, kinds.map(k => el.action({ 'data-kind': k.id, on: { click: () => choose(k.id) } }, k.title)));
    function choose(id) {
      typed.kind = id;
      heading.textContent = kinds.find(k => k.id === id).heading;
      ways.querySelectorAll('button').forEach(b => { b.classList.toggle('active', b.dataset.kind === id); b.setAttribute('aria-pressed', String(b.dataset.kind === id)); });
      questions();
      ready(false);
      read();
    }
    body.replaceChildren(
      el('p', { class: 'tg-lead' }, 'BuildBible сам ничего не отправляет. Он уберёт личное, покажет текст и откроет форму на GitHub, а отправите её вы. Заявку там увидят все, нужен вход на GitHub.'),
      ways, el('div', { class: 'tp-sides' }, form, seen),
      el('label', { class: 'up-auto tp-offer' }, offer, el('span', {}, 'Агент может один раз спросить, не поделиться ли со всеми удачной правкой, инструментом или навыком. Без вашего согласия ничего не уходит.')));
    choose(typed.kind);
    form.querySelector('textarea').focus();
  }

  document.getElementById('nav-report')?.addEventListener('click', open);
  window.BBReport = { open };
})();
