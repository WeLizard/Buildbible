// «Инструменты машины» (V-80): everything BuildBible knows to exist on this computer, from the living
// registry of V-79 (GET /api/machine/tools). Filter by kind, status and project, search by words; each tool
// shows the projects that use it. A service that answers opens, a stopped one starts, a program found on the
// computer but not yet connected is connected to a project with one button. Project scripts are a separate
// list. Owner only (every /api route needs his session). Text is set with textContent only.
(function () {
  'use strict';

  const SHOW_STEP = 300;
  const LIVE = new Set(['responds', 'configured', 'on_pc', 'not_running']);
  const STATUS_CLASS = {
    responds: 'is-ok is-solid', configured: 'is-ok', on_pc: 'is-ok', not_running: 'is-signal',
    blocked: 'is-stop', missing: 'is-stop', not_found: 'is-quiet', no_search: 'is-quiet', not_installed: 'is-quiet',
    mockup: 'is-quiet', in_project: '',
  };
  const st = { kind: '', status: '', project: '', text: '', scripts: false, diverged: false, shown: SHOW_STEP };
  let data = null, scripts = null, ui = null, busy = false;
  // One base of the agents' skills (V-111, part 6): the copies of each skill, which is the main one.
  let skills = null;
  const openCopies = new Set();
  let confirm = null;  // {name, act: 'unify'|'restore', stamp}
  const skillName = r => (r.kind === 'skill' ? String(r.id).replace(/^skill:/, '') : '');

  const el = globalThis.BBControls.shell;

  async function api(path, options = {}) {
    const res = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : (res.statusText || 'Ошибка'));
    return body;
  }

  const clock = iso => {
    if (!iso) return '';
    const d = new Date(iso);
    return isNaN(d) ? '' : d.toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  };
  const { plural } = window.BBWords;

  function problem(text) {
    if (!ui) return;
    ui.problems.replaceChildren(el('div', { class: 'cx-warn', role: 'alert' }, text));
  }

  // ---- building the screen once ----------------------------------------------------------------------

  function build() {
    const body = document.getElementById('mt-body');
    ui = {};
    ui.built = el('span', { class: 'cat-count mt-built' });
    ui.rebuild = el('button', { class: 'secondary cat-small', type: 'button', on: { click: rebuild } }, 'Пересобрать');
    ui.summary = el('p', { class: 'cx-muted mt-summary' });
    ui.kinds = el('div', { class: 'cat-facet-opts', role: 'group', 'aria-label': 'Вид' });
    ui.status = el('select', { class: 'mt-select', 'aria-label': 'Статус', on: { change: e => { st.status = e.target.value; reset(); } } });
    ui.project = el('select', { class: 'mt-select', 'aria-label': 'Проект', on: { change: e => { st.project = e.target.value; reset(); } } });
    ui.search = el.search({ class: 'mt-search', placeholder: 'Поиск по названию, описанию, пути',
      'aria-label': 'Поиск', on: { input: e => { st.text = e.target.value; reset(); } } });
    ui.scripts = el('button', { class: 'cat-f cat-toggle', type: 'button', 'aria-pressed': 'false',
      on: { click: toggleScripts } }, 'Скрипты проектов');
    ui.diverged = el('button', { class: 'cat-f cat-toggle', type: 'button', 'aria-pressed': 'false', hidden: true,
      title: 'Навыки, у которых копии в папках агентов отличаются друг от друга',
      on: { click: () => { st.diverged = !st.diverged; if (st.diverged) st.scripts = false; reset(); } } });
    ui.count = el('span', { class: 'cat-count' });
    ui.problems = el('div', { class: 'mt-problems' });
    ui.list = el('ul', { class: 'mt-list', 'aria-live': 'polite' });
    ui.more = el('button', { class: 'secondary cat-small mt-more', type: 'button', hidden: true,
      on: { click: () => { st.shown += SHOW_STEP; draw(); } } });
    body.replaceChildren(
      el('div', { class: 'mt-top' }, ui.summary, ui.built, ui.rebuild),
      ui.problems,
      el('div', { class: 'mt-filters' },
        el('div', { class: 'cat-facet mt-kinds' }, el('span', { class: 'cat-facet-label' }, 'Вид'), ui.kinds),
        el('div', { class: 'mt-row-filters' }, ui.status, ui.project, ui.search, ui.scripts, ui.diverged, el('span', { class: 'cat-spacer' }), ui.count)),
      ui.list, ui.more);
  }

  function reset() { st.shown = SHOW_STEP; draw(); }

  // ---- filters ---------------------------------------------------------------------------------------

  function rowsNow() {
    const source = st.scripts ? (scripts || []) : data.tools;
    const words = st.text.toLowerCase().split(/\s+/).filter(Boolean);
    const diverged = !st.scripts && st.diverged && skills;
    return source.filter(r => (!diverged || (r.kind === 'skill' && skills[skillName(r)] && skills[skillName(r)].diverged))
      && (st.scripts || !st.kind || r.kind === st.kind)
      && (!st.status || r.status === st.status)
      && (!st.project || (r.projects || []).includes(st.project) || (r.fits || []).includes(st.project))
      && (!words.length || words.every(w => r._text.includes(w))));
  }

  function drawFilters() {
    const base = data.tools.filter(r => (!st.project || (r.projects || []).includes(st.project) || (r.fits || []).includes(st.project)));
    const byKind = {};
    base.forEach(r => { byKind[r.kind] = (byKind[r.kind] || 0) + 1; });
    const kindButton = (key, label, n) => el('button', {
      class: 'cat-f', type: 'button', 'aria-pressed': String(!st.scripts && st.kind === key), disabled: st.scripts || null,
      on: { click: () => { st.kind = key; reset(); } } }, label, el('span', { class: 'cat-f-n' }, String(n)));
    ui.kinds.replaceChildren(kindButton('', 'все', base.length),
      ...Object.entries(data.kinds).filter(([k]) => byKind[k]).map(([k, label]) => kindButton(k, label, byKind[k])));

    const byStatus = {};
    (st.scripts ? (scripts || []) : data.tools).forEach(r => { byStatus[r.status] = (byStatus[r.status] || 0) + 1; });
    ui.status.replaceChildren(el.option({ value: '' }, 'Все статусы'),
      ...Object.entries(data.statuses).filter(([k]) => byStatus[k])
        .map(([k, label]) => el.option({ value: k, selected: st.status === k || null }, `${label} — ${byStatus[k]}`)));
    if (st.status && !byStatus[st.status]) st.status = '';
    ui.project.replaceChildren(el.option({ value: '' }, 'Все проекты'),
      ...data.projects.map(p => el.option({ value: p.id, selected: st.project === p.id || null }, p.name)));
    ui.scripts.setAttribute('aria-pressed', String(st.scripts));
    ui.scripts.replaceChildren('Скрипты проектов', el('span', { class: 'cat-f-n' }, String(data.scripts.total)));
    const apart = skills ? Object.values(skills).filter(s => s.diverged).length : 0;
    ui.diverged.hidden = !apart && !st.diverged;
    ui.diverged.setAttribute('aria-pressed', String(st.diverged && !st.scripts));
    ui.diverged.replaceChildren('Копии навыков расходятся', el('span', { class: 'cat-f-n' }, String(apart)));
  }

  // ---- one tool ----------------------------------------------------------------------------------------

  function projectName(id) {
    const p = data.projects.find(x => x.id === id);
    return p ? p.name : id;
  }

  function chip(text, cls, title) {
    return el('span', { class: `cat-chip ${cls || ''}`, title: title || null }, text);
  }

  function projectChips(r) {
    const used = r.projects || [];
    const all = data.projects.length;
    if (!used.length) return [];
    if (all > 3 && used.length === all) return [chip('все проекты', 'is-quiet')];
    const shown = used.slice(0, 5).map(id => chip(projectName(id), '', 'Используется в проекте'));
    if (used.length > 5) shown.push(chip(`ещё ${used.length - 5}`, 'is-quiet', used.slice(5).map(projectName).join(', ')));
    return shown;
  }

  function actions(r) {
    const out = [];
    if (r.open_url && (r.status === 'responds' || r.kind === 'page')) {
      out.push(el('a', { class: 'mt-act mt-open', href: r.open_url, target: '_blank', rel: 'noopener' }, 'Открыть'));
    }
    const service = (r.service_ids || [])[0];
    if (r.status === 'not_running' && service && r.can_start) {
      out.push(el('button', { class: 'secondary cat-small', type: 'button', on: { click: e => startService(r, service, e.currentTarget) } }, 'Запустить'));
    }
    if ((r.kind === 'program') && r.status === 'on_pc' && !(r.service_ids || []).length && r.catalog_id && data.projects.length) {
      const pick = el('select', { class: 'mt-select mt-select-small', 'aria-label': `Проект для «${r.title}»` },
        ...data.projects.map(p => el.option({ value: p.id, selected: st.project === p.id || null }, p.name)));
      out.push(el('span', { class: 'mt-connect' }, pick,
        el('button', { class: 'secondary cat-small', type: 'button', on: { click: e => connect(r, pick.value, e.currentTarget) } }, 'Подключить')));
    }
    if ((r.kind === 'program') && (r.status === 'no_search' || r.status === 'missing') ) {
      out.push(el('span', { class: 'mt-hint' }, 'Если программа стоит в необычном месте, путь к ней может записать агент.'));
    }
    return out;
  }

  function row(r) {
    const label = data.statuses[r.status] || r.status;
    const fits = (r.fits || []).filter(id => !(r.projects || []).includes(id));
    return el('li', { class: `mt-item is-${r.status}`, 'data-id': r.id },
      el('div', { class: 'mt-main' },
        el('div', { class: 'mt-line' },
          el('span', { class: 'mt-title' }, r.title),
          el('span', { class: 'cat-kind' }, data.kinds[r.kind] || r.kind),
          chip(label, STATUS_CLASS[r.status] || '')),
        r.detail ? el('div', { class: 'mt-detail' }, r.detail) : null,
        r.where ? el('div', { class: 'mt-where', title: r.where }, r.where) : null,
        r.decision ? el('div', { class: 'mt-detail' }, `Решение владельца: ${r.decision === 'wanted' ? 'нужно' : 'не нужно'}${r.decision_reason ? ' — ' + r.decision_reason : ''}`) : null,
        r.kind === 'skill' ? skillCopies(skillName(r)) : null),
      el('div', { class: 'mt-side' },
        el('div', { class: 'cat-chips' }, ...projectChips(r), r.kind === 'skill' ? skillChip(skillName(r)) : null,
          ...fits.slice(0, 3).map(id => chip(`подходит: ${projectName(id)}`, 'is-quiet', 'Подходит проекту по его составу'))),
        el('div', { class: 'mt-actions' }, ...actions(r))));
  }

  function draw() {
    if (!data) return;
    drawFilters();
    const rows = rowsNow();
    const shown = rows.slice(0, st.shown);
    ui.list.replaceChildren(...(shown.length ? shown.map(row)
      : [el('li', { class: 'cx-muted cat-empty' }, st.scripts && scripts === null ? 'Загружаю скрипты…' : 'Ничего не подходит под выбранные условия.')]));
    ui.count.textContent = `${rows.length} ${plural(rows.length, 'запись', 'записи', 'записей')}`;
    ui.more.hidden = rows.length <= shown.length;
    ui.more.textContent = `Показать ещё ${Math.min(SHOW_STEP, rows.length - shown.length)} из ${rows.length - shown.length}`;
    const sum = data.summary;
    ui.summary.textContent = `${sum.total} ${plural(sum.total, 'запись', 'записи', 'записей')}, из них на этом компьютере ${sum.present}; `
      + `скриптов в папках проектов — ${data.scripts.total}. Ничего не устанавливается и не запускается без вашей кнопки.`;
    ui.built.textContent = data.built_at ? `собрано ${clock(data.built_at)}` : 'ещё не собрано';
  }

  // ---- copies of a skill (V-111, part 6) ---------------------------------------------------------------

  function skillChip(name) {
    const s = skills && skills[name];
    if (!s || s.copies.length < 2) return null;
    return s.diverged ? chip('копии расходятся', 'is-signal', 'Копии этого навыка в папках агентов отличаются')
      : chip(`копий: ${s.copies.length}, одинаковые`, 'is-quiet');
  }

  function copyState(s, c) {
    if (c.same_as) return chip(`ссылка на ${c.same_as}`, 'is-quiet', 'Та же папка: меняется вместе с ней');
    if (c.main) return chip('главная', 'is-ok is-solid');
    if (c.same) return chip('как главная', 'is-ok');
    return c.link ? chip('отличается, ссылка — не меняется', 'is-quiet', 'Эта копия — ссылка на другую папку: BuildBible её не переписывает')
      : chip('отличается', 'is-signal');
  }

  function skillCopies(name) {
    const s = skills && skills[name];
    if (!s || (s.copies.length < 2 && !s.backups.length)) return null;
    const busyNow = confirm && confirm.busy;
    const lines = s.copies.map(c => el('li', { class: 'mt-copy' },
      el('span', { class: 'mt-copy-where', title: c.where }, c.where),
      c.changed_at ? el('span', { class: 'mt-copy-when' }, `изменена ${clock(c.changed_at)}`) : null,
      copyState(s, c),
      !s.own && !c.main && !c.same_as ? el('button', { class: 'secondary cat-small', type: 'button', disabled: busyNow || null,
        on: { click: () => skillAct(name, 'main', { where: c.where }) } }, 'Сделать главной') : null));
    const parts = [el('ul', { class: 'mt-copy-list' }, ...lines)];
    if (s.own) parts.push(el('p', { class: 'mt-hint mt-copy-note' }, 'Это навык BuildBible: главная копия — его источник в BuildBible.'));
    else if (s.diverged && !s.chosen) parts.push(el('p', { class: 'mt-hint mt-copy-note' }, 'Главной предложена копия, изменённая последней. Можно выбрать другую.'));
    const differ = s.copies.filter(c => !c.same_as && !c.same && !c.link).length;
    if (s.copies.some(c => c.partial)) parts.push(el('p', { class: 'mt-hint mt-copy-note' }, 'Папка навыка очень большая: копии сравниваются только по SKILL.md.'));
    if (confirm && confirm.name === name) {
      const restoring = confirm.act === 'restore';
      const kept = restoring ? s.backups.find(b => b.stamp === confirm.stamp) : null;
      const text = restoring
        ? `Вернуть копии, какими они были до ${clock(kept && kept.at)}: ${(kept ? kept.copies : []).join(', ')}. Нынешние их файлы заменятся и тоже сохранятся.`
        : `${differ} ${plural(differ, 'копия заменится', 'копии заменятся', 'копий заменятся')} главной (${s.main === 'buildbible' ? 'источник BuildBible' : s.main}). Прежние сохранятся в BuildBible, их можно вернуть.`;
      parts.push(el('div', { class: 'mt-copy-confirm', role: 'group' },
        el('span', null, text),
        el('button', { class: 'cat-small', type: 'button', disabled: busyNow || null,
          on: { click: () => skillAct(name, confirm.act, restoring ? { stamp: confirm.stamp } : (s.own ? {} : { main: s.main })) } },
          busyNow ? 'Выполняю…' : (restoring ? 'Вернуть' : 'Свести')),
        el('button', { class: 'secondary cat-small', type: 'button', disabled: busyNow || null,
          on: { click: () => { confirm = null; draw(); } } }, 'Отмена')));
    } else {
      const acts = [];
      if (s.diverged && differ) acts.push(el('button', { class: 'secondary cat-small', type: 'button',
        on: { click: () => { confirm = { name, act: 'unify' }; draw(); } } }, 'Свести копии'));
      s.backups.forEach(b => acts.push(el('button', { class: 'secondary cat-small', type: 'button',
        title: `${b.why === 'restore' ? 'Сохранено перед возвратом' : 'Сохранено перед сведением'}: ${b.copies.join(', ')}`,
        on: { click: () => { confirm = { name, act: 'restore', stamp: b.stamp }; draw(); } } }, `Вернуть копии от ${clock(b.at)}`)));
      if (acts.length) parts.push(el('div', { class: 'mt-copy-acts' }, ...acts));
    }
    const box = el('details', { class: 'mt-copies', open: openCopies.has(name) || null,
      on: { toggle: e => { if (e.currentTarget.open) openCopies.add(name); else openCopies.delete(name); } } },
      el('summary', null, `Копии: ${s.copies.length}`), ...parts);
    return box;
  }

  async function skillAct(name, act, body) {
    if (confirm) confirm.busy = true;
    draw();
    try {
      const view = await api(`/api/machine/skills/${encodeURIComponent(name)}/${act}`, { method: 'POST', body: JSON.stringify(body) });
      skills[name] = view;
      confirm = null;
      if ((view.skipped || []).length) problem(`Не возвращены (места больше нет или там теперь ссылка): ${view.skipped.join(', ')}`);
    } catch (e) {
      problem(e.message);
      if (confirm) confirm.busy = false;
    }
    draw();
  }

  async function loadSkills() {
    try {
      const raw = await api('/api/machine/skills');
      skills = {};
      raw.skills.forEach(s => { skills[s.name] = s; });
    } catch (e) { problem(e.message); }
    draw();
  }

  // ---- actions -------------------------------------------------------------------------------------

  function prepare(rows) {
    rows.forEach(r => { r._text = [r.title, r.detail, r.where, r.id, r.kind].join(' ').toLowerCase(); });
    return rows;
  }

  async function load() {
    const body = document.getElementById('mt-body');
    if (!ui || !ui.list.isConnected) {
      ui = null;
      body.replaceChildren(el('p', { class: 'cx-muted', role: 'status' }, 'Собираю инструменты машины…'));
    }
    let raw;
    try { raw = await api('/api/machine/tools'); } catch (e) {
      if (ui) problem(e.message); else body.replaceChildren(el('div', { class: 'cx-warn', role: 'alert' }, e.message));
      return;
    }
    data = raw;
    prepare(data.tools);
    scripts = null;
    if (!ui) build();
    ui.problems.replaceChildren();
    if (st.scripts) loadScripts();
    loadSkills();
    draw();
  }

  async function loadScripts() {
    try {
      const raw = await api('/api/machine/tools?scripts=true');
      scripts = prepare(raw.tools);
    } catch (e) { problem(e.message); scripts = []; }
    draw();
  }

  function toggleScripts() {
    st.scripts = !st.scripts;
    st.status = '';
    if (st.scripts) st.diverged = false;
    if (st.scripts && scripts === null) loadScripts();
    reset();
  }

  async function rebuild() {
    if (busy) return;
    busy = true;
    ui.rebuild.disabled = true;
    ui.rebuild.textContent = 'Пересобираю…';
    try {
      await api('/api/machine/tools/rebuild', { method: 'POST' });
      await load();
    } catch (e) { problem(e.message); } finally {
      busy = false;
      ui.rebuild.disabled = false;
      ui.rebuild.textContent = 'Пересобрать';
    }
  }

  async function startService(r, service, button) {
    button.disabled = true;
    button.textContent = 'Запускается…';
    try {
      await window.BBHeavy.start(service);
      for (let i = 0; i < 45; i += 1) {
        await new Promise(res => setTimeout(res, 2000));
        const s = await api(`/api/services/${encodeURIComponent(service)}/status`);
        if (s.state === 'running') {
          r.status = 'responds';
          r.open_url = s.open_url || r.open_url;
          draw();
          return;
        }
        if (s.state === 'stopped' && s.exited) break;
      }
      problem(`«${r.title}» не ответила после запуска. Журнал программы — на странице проекта.`);
    } catch (e) { problem(e.message); }
    button.disabled = false;
    button.textContent = 'Запустить';
  }

  async function connect(r, project, button) {
    button.disabled = true;
    button.textContent = 'Подключаю…';
    try {
      await api('/api/services/from-catalog', { method: 'POST', body: JSON.stringify({ catalog: r.catalog_id, project }) });
      await api('/api/machine/tools/rebuild', { method: 'POST' });
      await load();
    } catch (e) {
      problem(e.message);
      button.disabled = false;
      button.textContent = 'Подключить';
    }
  }

  function start() {
    if (!document.getElementById('view-machine-tools')) return;
    document.querySelectorAll('.nav-item[data-view="machine-tools"]').forEach(n => n.addEventListener('click', load));
  }
  window.BBMachineTools = { load };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
