// Ready-made tools: candidates from the starter catalog with the machine check and the owner's decision.
// Uniform cards in a grid, filters and search above; a card opens its full text in a side pane on a
// wide screen and under its row on a narrow one. Text is set with textContent only; links are shown
// only for https sources.
(function () {
  'use strict';
  const KIND = { skills: 'навыки', mcp: 'MCP-сервер', program: 'программа', model: 'модель' };
  const KIND_MANY = { skills: 'навыки', mcp: 'MCP-серверы', program: 'программы', model: 'модели' };
  const REQUIRES = { tools: 'Программы на машине', min_vram_gb: 'Видеопамять, ГБ', min_ram_gb: 'Оперативная память, ГБ', min_disk_gb: 'Место на диске, ГБ',
    gpu_vendor: 'Видеокарта', os: 'Система' };
  const TIER = { gpu_large: ['мощная', 'видеокарта'], gpu_medium: ['средняя', 'видеокарта'], gpu_small: ['слабая', 'видеокарта'], cpu_only: ['без', 'мощной видеокарты'] };
  const DECISION = { wanted: 'Нужно', not_needed: 'Не нужно' };

  // Licence class from the free-text licence, in one place. Every recognised licence is listed in the
  // order it appears; the card's class is the strictest one found (a weight or a part with stricter terms
  // makes the whole candidate stricter). Order of strictness: free < copyleft < terms < noncommercial < none.
  const LICENSE_CLASS = {
    free: { label: 'свободная', hint: 'Можно использовать и в коммерческой работе; сохраняйте уведомление об авторах.' },
    copyleft: { label: 'копилефт', hint: 'Изменённый код этой программы раздаётся на тех же условиях; код в свой проект не копировать.' },
    terms: { label: 'с условиями', hint: 'Свои условия автора: бывают ограничения по странам, выручке или применению. Прочитайте их до продажи результата.' },
    noncommercial: { label: 'некоммерческая', hint: 'Есть части только для некоммерческого или исследовательского использования.' },
    none: { label: 'нет лицензии', hint: 'Лицензия не указана или все права защищены: пользоваться можно только с разрешения автора.' },
  };
  const LICENSE_RANK = ['free', 'copyleft', 'terms', 'noncommercial', 'none'];
  const LICENSE_KEYWORDS = [
    [/\bAGPL-\d[\d.]*(?:-or-later)?/g, 'copyleft'],
    [/\bLGPL-\d[\d.]*(?:-or-later)?/g, 'copyleft'],
    [/\bGPL-\d[\d.]*(?:-or-later)?/g, 'copyleft'],
    [/\bMPL-\d[\d.]*/g, 'copyleft'],
    [/\bEUPL-\d[\d.]*/g, 'copyleft'],
    [/\bCC-BY-NC[\w.-]*/g, 'noncommercial'],
    [/(?:Community|Open Model|Registration|\bSAM)\s+License(?:\s+\d[\d.]*)?|Open Model Agreement/g, 'terms', 'условия автора'],
    [/\bCC-BY-SA-\d[\d.]*/g, 'copyleft'],
    [/\bCC-BY-\d[\d.]*/g, 'free'],
    [/\bCC0[\w.-]*/g, 'free'],
    [/\bApache-\d[\d.]*/g, 'free'],
    [/\bBSD-\d-Clause/g, 'free'],
    [/\bMIT\b/g, 'free'],
    [/\bISC\b/g, 'free'],
    [/\bZlib\b/g, 'free'],
    [/\bUnlicense\b/g, 'free'],
    [/[\w&.-]*\s*R&D[\w ]*License|non-?commercial|некоммерческ\w*|только для исследован\w*/gi, 'noncommercial', 'некоммерч.'],
    [/все права защищены|all rights reserved|proprietary|проприетарн\w*/gi, 'none', '© все права'],
  ];

  function licenseOf(text) {
    const found = [];
    for (const [re, cls, short] of LICENSE_KEYWORDS) {
      re.lastIndex = 0;
      let m;
      while ((m = re.exec(text || '')) !== null) {
        // "GPL" inside "LGPL"/"AGPL" is already covered by their own patterns.
        if (cls === 'copyleft' && /^GPL/.test(m[0]) && /[AL]$/.test(text.slice(0, m.index))) continue;
        found.push({ at: m.index, raw: m[0], cls, name: short || m[0].replace(/-or-later$/, '+') });
      }
    }
    found.sort((a, b) => a.at - b.at);
    const names = [];
    found.forEach(f => { if (!names.includes(f.name)) names.push(f.name); });
    const cls = found.length ? found.reduce((w, f) => LICENSE_RANK.indexOf(f.cls) > LICENSE_RANK.indexOf(w) ? f.cls : w, 'free') : 'none';
    const short = names.length ? names.slice(0, 2).join(' + ') + (names.length > 2 ? ' …' : '') : 'нет лицензии';
    // An asterisk says the full text has conditions beyond the licence names.
    let rest = text || '';
    found.forEach(f => { rest = rest.split(f.raw).join(' '); });
    const extra = names.length > 0 && /[\p{L}\d]/u.test(rest);
    return { cls, short: short + (extra ? ' *' : '') };
  }

  // Filters: one value per facet ('' = all); facet values are computed per candidate once per load.
  const FACETS = [
    { key: 'kind', label: 'Вид', options: () => Object.keys(KIND).map(k => [k, KIND_MANY[k]]) },
    { key: 'lic', label: 'Лицензия', options: () => LICENSE_RANK.map(k => [k, LICENSE_CLASS[k].label]) },
    { key: 'fits', label: 'Эта машина', options: () => [['yes', 'подходит'], ['no', 'не подходит']] },
    { key: 'data', label: 'Данные', options: () => [['local', 'остаются на машине'], ['out', 'уходят наружу']] },
    { key: 'dec', label: 'Решение', options: () => [['open', 'не решено'], ['wanted', 'нужно'], ['not_needed', 'не нужно']] },
  ];
  const facetOf = {
    kind: c => c.kind,
    lic: c => c._lic.cls,
    fits: c => c.fits ? 'yes' : 'no',
    data: c => c.data_leaves_machine ? 'out' : 'local',
    dec: c => c.decision ? c.decision.decision : 'open',
    group: c => c.group,
  };
  let mode = 'tools'; // or 'where': the map of places (where-to-look.js)
  const st = { q: '', kind: '', lic: '', fits: '', data: '', dec: '', group: '', grouped: false, picked: null, focusReason: false };
  let data = null;
  let ui = null; // the page skeleton, built once per visit
  let wide = true;

  const el = globalThis.BBControls.shell;

  async function api(path, options = {}) {
    const res = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json' } });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : (res.statusText || 'Ошибка'));
    return body;
  }

  // ---------------------------------------------------------------- filtering
  function matches(c, skip) {
    for (const key of ['kind', 'lic', 'fits', 'data', 'dec', 'group']) {
      if (key !== skip && st[key] && facetOf[key](c) !== st[key]) return false;
    }
    if (st.q) {
      const words = st.q.toLowerCase().split(/\s+/).filter(Boolean);
      if (!words.every(w => c._text.includes(w))) return false;
    }
    return true;
  }
  const anyFilter = () => !!(st.q || st.kind || st.lic || st.fits || st.data || st.dec || st.group);
  const visible = () => data.candidates.filter(c => matches(c));
  const byId = id => data.candidates.find(c => c.id === id);

  // ---------------------------------------------------------------- pieces
  function chip(text, cls, title) {
    return el('span', { class: `cat-chip ${cls || ''}`, title: title || null }, text);
  }

  function sourceLink(c) {
    if (!/^https:\/\//.test(c.source || '')) return c.source ? el('span', { class: 'cat-src' }, c.source) : null;
    return el('a', { class: 'cat-src', href: `${c.source}/tree/${c.commit}`, target: '_blank', rel: 'noopener noreferrer',
      title: 'Источник на закреплённом коммите' },
    `${c.source.replace(/^https:\/\/github\.com\//, '')} @ ${(c.commit || '').slice(0, 7)}`);
  }

  function chipsFor(c, withGroup) {
    const lic = LICENSE_CLASS[c._lic.cls];
    return [
      c.fits && c.vram_unknown ? chip('видеопамять не названа', 'is-quiet', 'Автор не сказал, сколько видеопамяти нужно: на этой машине не проверено')
        : c.fits ? chip('подходит этой машине', 'is-ok')
        : chip('не подходит этой машине', 'is-stop', c.fit_reasons.join('; ') || null),
      c.data_leaves_machine ? chip('данные уходят наружу', 'is-signal') : null,
      chip(c._lic.short, `is-lic lic-${c._lic.cls}`, `${lic.label}: ${c.license}`),
      withGroup ? chip(c.group, 'is-quiet') : null,
    ];
  }

  function decisionChip(d) {
    if (!d) return null;
    return chip(DECISION[d.decision] || d.decision, d.decision === 'wanted' ? 'is-ok is-solid' : 'is-quiet is-solid',
      d.reason ? `Причина: ${d.reason}` : null);
  }

  function card(c) {
    const on = st.picked === c.id;
    const d = c.decision;
    const actions = d
      ? el('div', { class: 'cat-card-acts is-decided' }, decisionChip(d),
        d.reason ? el('span', { class: 'cat-card-reason', title: d.reason }, d.reason) : null,
        el.action({ class: 'secondary cat-small', on: { click: ev => { ev.stopPropagation(); pick(c.id); } } }, 'Изменить'))
      : el('div', { class: 'cat-card-acts' },
        el.action({ class: 'primary', on: { click: ev => { ev.stopPropagation(); decide(c.id, 'wanted', ''); } } }, 'Хочу подключить'),
        el.action({ class: 'secondary', on: { click: ev => { ev.stopPropagation(); st.focusReason = true; pick(c.id); } } }, 'Не нужно'));
    return el('li', { class: 'cat-card' + (on ? ' is-picked' : '') + (d ? ` is-${d.decision}` : ''), 'data-id': c.id },
      el.action({ class: 'cat-card-open', 'aria-expanded': String(on), 'aria-controls': 'cat-detail',
        on: { click: () => pick(on ? null : c.id) } },
      el('span', { class: 'cat-card-top' }, el('span', { class: `cat-kind kind-${c.kind}` }, KIND[c.kind] || c.kind),
        c.install ? el('span', { class: 'cat-ready', title: 'Что и откуда ставить, уже закреплено в каталоге: подключение пройдёт по этим данным' }, 'можно подключить') : null),
      el('span', { class: 'cat-card-name' }, c.name),
      el('span', { class: 'cat-card-gives' }, c.gives),
      el('span', { class: 'cat-chips' }, ...chipsFor(c, !st.grouped).filter(Boolean))),
      actions);
  }

  function installRows(install) {
    if (!install) return [el('p', { class: 'cx-muted' }, 'Данные подключения ещё не закреплены: подключать придётся вручную по источнику.')];
    const rows = [];
    if (install.skills) {
      rows.push(el('p', { class: 'cat-dd-lead' }, `Папки навыков (${install.skills.length}):`),
        el('ul', { class: 'cat-paths' }, ...install.skills.map(p => el('li', {}, el('code', {}, p)))));
    }
    if (install.mcp) {
      const m = install.mcp;
      rows.push(el('p', { class: 'cat-dd-lead' }, `MCP-сервер «${m.name}», команда запуска:`),
        el('pre', { class: 'cat-cmd' }, [m.command, ...(m.args || [])].join(' ')));
      if (m.env && Object.keys(m.env).length) rows.push(el('p', { class: 'cx-muted' }, `Переменные окружения: ${Object.keys(m.env).join(', ')}`));
    }
    Object.keys(install).filter(k => k !== 'skills' && k !== 'mcp').forEach(k =>
      rows.push(el('p', {}, `${k}: `, el('code', {}, JSON.stringify(install[k])))));
    return rows;
  }

  function requirementRows(c) {
    const req = c.requirements || {};
    const rows = Object.entries(req).map(([k, v]) => el('li', {}, `${REQUIRES[k] || k}: ${Array.isArray(v) ? v.join(', ') : String(v)}`));
    const out = [rows.length ? el('ul', { class: 'cat-list' }, ...rows) : el('p', {}, 'Особых требований нет.')];
    if (!c.fits && c.fit_reasons.length) out.push(el('p', { class: 'cat-bad' }, `Почему не подходит: ${c.fit_reasons.join('; ')}`));
    return out;
  }

  function detail(c) {
    const lic = LICENSE_CLASS[c._lic.cls];
    const reason = el('textarea', { id: 'cat-reason', rows: 3, placeholder: 'Почему не нужно — чтобы не предлагать снова (необязательно)' });
    if (c.decision && c.decision.decision === 'not_needed') reason.value = c.decision.reason || '';
    const section = (title, ...body) => el('section', { class: 'cat-dsec' }, el('h4', {}, title), ...body);
    const node = el('article', { class: 'cat-detail', id: 'cat-detail', 'aria-label': `Подробно: ${c.name}`, tabindex: '-1' },
      el('div', { class: 'cat-detail-head' },
        el('span', { class: `cat-kind kind-${c.kind}` }, KIND[c.kind] || c.kind),
        el('span', { class: 'cat-detail-group' }, c.group),
        el.action({ class: 'secondary cat-small cat-close', 'aria-label': 'Закрыть подробности',
          on: { click: () => pick(null) } }, 'Закрыть')),
      el('h3', { class: 'cat-detail-name' }, c.name),
      sourceLink(c),
      el('p', { class: 'cat-detail-gives' }, c.gives),
      el('div', { class: 'cat-chips' }, ...chipsFor(c, false).filter(Boolean)),
      el('div', { class: 'cat-decide' },
        el('div', { class: 'cat-decide-now' }, c.decision
          ? [el('span', {}, 'Ваше решение:'), decisionChip(c.decision), c.decision.reason ? el('span', { class: 'cx-muted' }, c.decision.reason) : null]
          : el('span', { class: 'cx-muted' }, 'Решение ещё не принято. Здесь ничего не устанавливается — только отметка.')),
        el('label', { class: 'cat-reason-label', for: 'cat-reason' }, 'Причина для «не нужно»'),
        reason,
        el('div', { class: 'cx-actions' },
          el.action({ class: 'primary', on: { click: () => decide(c.id, 'wanted', '') } }, 'Хочу подключить'),
          el.action({ class: 'secondary', on: { click: () => decide(c.id, 'not_needed', reason.value.trim()) } }, 'Не нужно'))),
      c.needs && c.needs.length ? section('Для каких задач', el('div', { class: 'cat-tags' }, ...c.needs.map(n => el('span', { class: 'cat-tag' }, n)))) : null,
      section('Запускает', el('p', {}, c.runs || '—')),
      section('Данные', el('p', {}, c.data_leaves_machine ? 'Уходят за пределы машины (облачный сервис или сеть).' : 'Остаются на этой машине.')),
      section('Требования', ...requirementRows(c)),
      c.clients && c.clients.length ? section('Работает с агентами', el('p', {}, c.clients.join(', '))) : null,
      section('Лицензия', el('p', {}, c.license || 'не указана'),
        el('p', { class: `cat-lic-class lic-${c._lic.cls}` }, el('strong', {}, lic.label), ` — ${lic.hint}`)),
      c.notes || c.checked_at ? section('Заметки', c.notes ? el('p', {}, c.notes) : null, c.checked_at ? el('p', { class: 'cx-muted' }, `Проверено ${c.checked_at}.`) : null) : null,
      section('Что будет установлено', ...installRows(c.install)));
    return node;
  }

  // ---------------------------------------------------------------- drawing
  function drawSummary() {
    const all = data.candidates;
    const wanted = all.filter(c => c.decision && c.decision.decision === 'wanted').length;
    const open = all.filter(c => !c.decision).length;
    const fact = (n, label, cls) => el('div', { class: `cx-fact ${cls || ''}` },
      el('span', { class: 'cx-fact-n' }, String(n)), el('span', { class: 'cx-fact-label' }, label));
    ui.summary.replaceChildren(
      fact(all.length, 'в каталоге'),
      fact(all.filter(c => c.fits).length, 'подходят этой машине'),
      fact(wanted, 'отмечены «нужно»', wanted ? 'attention' : ''),
      fact(open, 'ждут решения'),
      TIER[data.machine.tier] ? fact(...TIER[data.machine.tier]) : '');
    ui.problems.replaceChildren(...(data.problems || []).map(p => el('div', { class: 'cx-warn' }, `Каталог: ${p}`)));
  }

  function drawFilters() {
    ui.facets.forEach(({ key, buttons }) => {
      buttons.forEach(b => {
        const v = b.dataset.value;
        const n = data.candidates.filter(c => matches(c, key) && facetOf[key](c) === v).length;
        b.setAttribute('aria-pressed', String(st[key] === v));
        b.querySelector('.cat-f-n').textContent = String(n);
        b.disabled = n === 0 && st[key] !== v;
      });
    });
    const groups = [...new Set(data.candidates.map(c => c.group))];
    const inAll = data.candidates.filter(c => matches(c, 'group')).length;
    ui.group.replaceChildren(el.option({ value: '' }, `Все направления (${inAll})`),
      ...groups.map(g => {
        const n = data.candidates.filter(c => matches(c, 'group') && c.group === g).length;
        return el.option({ value: g, disabled: n === 0 && st.group !== g }, `${g} (${n})`);
      }));
    ui.group.value = st.group;
    ui.group.classList.toggle('is-on', !!st.group);
    ui.grouped.setAttribute('aria-pressed', String(st.grouped));
    ui.reset.hidden = !anyFilter();
    if (ui.search.value !== st.q) ui.search.value = st.q;
  }

  function placeInline(grid, picked) {
    // Narrow screen: the details open as a full-width row right after the row of the chosen card.
    const cards = [...grid.querySelectorAll('.cat-card')];
    const at = cards.findIndex(n => n.dataset.id === st.picked);
    if (at < 0) return;
    const top = cards[at].offsetTop;
    let last = cards[at];
    for (let i = at + 1; i < cards.length && cards[i].offsetTop === top; i++) last = cards[i];
    last.after(el('li', { class: 'cat-inline' }, picked));
  }

  function drawGrid() {
    const list = visible();
    if (st.picked && !list.some(c => c.id === st.picked)) st.picked = null;
    const lists = [];
    if (st.grouped) {
      const order = [...new Set(list.map(c => c.group))];
      order.forEach(g => {
        const items = list.filter(c => c.group === g);
        lists.push(el('section', { class: 'cat-group' },
          el('h3', { class: 'cat-group-name' }, g, el('span', { class: 'cat-group-n' }, String(items.length))),
          el('ul', { class: 'cat-grid' }, ...items.map(card))));
      });
    } else if (list.length) {
      lists.push(el('ul', { class: 'cat-grid' }, ...list.map(card)));
    }
    ui.cards.replaceChildren(...lists);
    ui.count.textContent = anyFilter() ? `Показано ${list.length} из ${data.candidates.length}` : `Все ${data.candidates.length}`;
    ui.empty.hidden = list.length > 0;
    const c = st.picked ? byId(st.picked) : null;
    const node = c ? detail(c) : null;
    ui.split.classList.toggle('is-open', !!node && wide);
    ui.pane.replaceChildren(...(node && wide ? [node] : []));
    ui.pane.hidden = !(node && wide);
    if (node && !wide) {
      const grid = ui.cards.querySelector(`.cat-card[data-id="${CSS.escape(c.id)}"]`)?.parentElement;
      if (grid) placeInline(grid, node);
    }
    if (node && st.focusReason) {
      st.focusReason = false;
      const r = node.querySelector('textarea');
      if (r) r.focus();
    }
  }

  function refresh() { drawFilters(); drawGrid(); }

  function pick(id, reveal) {
    st.picked = id;
    refresh();
    if (reveal) ui.cards.querySelector(`.cat-card[data-id="${CSS.escape(id)}"]`)?.scrollIntoView({ block: 'center' });
    const node = id && document.getElementById('cat-detail');
    if (!node) return;
    if (!wide) node.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    else ui.pane.scrollTop = 0;
  }

  function build() {
    const search = el.search({ class: 'cat-search', placeholder: 'Поиск: название, что даёт, заметки, задачи',
      'aria-label': 'Поиск по каталогу', on: { input: ev => { st.q = ev.target.value.trim(); refresh(); } } });
    const facets = FACETS.map(f => {
      // Nothing pressed means «все»; pressing the chosen value again clears it.
      const opts = f.options();
      const buttons = opts.map(([v, label]) => el.action({ class: 'cat-f', 'data-value': v,
        on: { click: () => { st[f.key] = st[f.key] === v ? '' : v; refresh(); } } },
      el('span', {}, label), el('span', { class: 'cat-f-n' }, '')));
      return { key: f.key, buttons, node: el('div', { class: 'cat-facet', role: 'group', 'aria-label': f.label },
        el('span', { class: 'cat-facet-label' }, f.label), el('div', { class: 'cat-facet-opts' }, ...buttons)) };
    });
    const group = el('select', { class: 'cat-group-select', 'aria-label': 'Направление',
      on: { change: ev => { st.group = ev.target.value; refresh(); } } });
    const grouped = el.action({ class: 'cat-f cat-toggle', title: 'Показать заголовки направлений над карточками',
      on: { click: () => { st.grouped = !st.grouped; refresh(); } } }, 'По направлениям');
    const reset = el.action({ class: 'secondary cat-small', hidden: true,
      on: { click: () => { Object.assign(st, { q: '', kind: '', lic: '', fits: '', data: '', dec: '', group: '' }); refresh(); } } },
    'Сбросить фильтры');
    const count = el('span', { class: 'cat-count', role: 'status' });
    const empty = el('p', { class: 'cx-muted cat-empty', hidden: true }, 'Под эти фильтры и поиск ничего не подходит.');
    const cards = el('div', { class: 'cat-cards' });
    const pane = el('aside', { class: 'cat-pane', hidden: true });
    const split = el('div', { class: 'cat-split' }, el('div', { class: 'cat-main' }, empty, cards), pane);
    ui = {
      summary: el('div', { class: 'cx-summary cat-summary' }),
      problems: el('div', { class: 'cat-problems' }),
      search, facets, group, grouped, reset, count, empty, cards, pane, split,
      checked: el('p', { class: 'cx-muted cat-checked' }),
    };
    const toolbar = el('div', { class: 'cat-toolbar' },
      el('div', { class: 'cat-toolbar-top' }, search,
        el('label', { class: 'cat-facet-label cat-group-label' }, 'Направление', group),
        grouped, el('span', { class: 'cat-spacer' }), count, reset),
      el('div', { class: 'cat-facets' }, ...facets.map(f => f.node)));
    const body = document.getElementById('cat-body');
    const modes = el('div', { class: 'segmented cat-modes', role: 'group', 'aria-label': 'Что показать' },
      ...[['tools', 'Инструменты'], ['where', 'Где искать']].map(([id, title]) => el.action({ 'data-mode': id, on: { click: () => show(id) } }, title)));
    const where = el('div', { class: 'cat-where' });
    const tools = el('div', { class: 'cat-tools' }, ui.summary, toolbar, split, ui.checked);
    Object.assign(ui, { modes, where, tools });
    body.replaceChildren(modes, ui.problems, tools, where);
    show(mode);
    if (window.ResizeObserver) {
      const watch = new ResizeObserver(() => {
        if (!split.isConnected) { watch.disconnect(); return; }
        const width = split.clientWidth;
        if (!width) return; // the section is hidden
        const next = width >= 1180;
        if (next !== wide) { wide = next; drawGrid(); }
      });
      watch.observe(split);
    }
    wide = (split.clientWidth || window.innerWidth) >= 1180;
  }

  async function show(next) {
    mode = next;
    ui.modes.querySelectorAll('button').forEach(b => {
      b.classList.toggle('active', b.dataset.mode === mode);
      b.setAttribute('aria-pressed', String(b.dataset.mode === mode));
    });
    ui.tools.hidden = mode !== 'tools';
    ui.where.hidden = mode !== 'where';
    if (mode !== 'where' || ui.where.dataset.ready) return;
    const host = ui.where;
    host.dataset.ready = 'yes';
    host.replaceChildren(el('p', { class: 'cx-muted cat-loading', role: 'status' }, 'Смотрю, что есть на компьютере…'));
    try {
      const { where } = await api('/api/catalog?where=1');
      const open = id => { Object.assign(st, { q: '', kind: '', lic: '', fits: '', data: '', dec: '', group: '' }); show('tools'); pick(id, true); };
      open.has = id => !!byId(id);
      globalThis.BBWhere.mount(host, { data: where, chip, license: licenseOf, open });
    } catch (e) {
      delete host.dataset.ready;
      host.replaceChildren(el('div', { class: 'cx-warn', role: 'alert' }, e.message));
    }
  }

  function prepare(raw) {
    raw.candidates.forEach(c => {
      c.fit_reasons = c.fit_reasons || [];
      c._lic = licenseOf(c.license);
      c._text = [c.name, c.gives, c.notes, c.runs, c.group, c.license, ...(c.needs || [])].join(' ').toLowerCase();
    });
    return raw;
  }

  async function decide(id, decision, reason) {
    try {
      await api(`/api/catalog/${encodeURIComponent(id)}/decision`, { method: 'POST', body: JSON.stringify({ decision, reason }) });
      await load();
    } catch (e) { alertBox(e.message); }
  }

  function alertBox(text) {
    const box = ui ? ui.problems : document.getElementById('cat-body');
    box.prepend(el('div', { class: 'cx-warn', role: 'alert' }, text));
  }

  async function load() {
    const body = document.getElementById('cat-body');
    // First visit: say that the list is coming. Later reads keep the list on screen until the new one is ready.
    if (!ui || !ui.split.isConnected) {
      ui = null;
      body.replaceChildren(el('p', { class: 'cx-muted cat-loading', role: 'status' }, 'Загружаю каталог…'));
    }
    let raw;
    try { raw = await api('/api/catalog'); } catch (e) {
      if (ui) alertBox(e.message); else body.replaceChildren(el('div', { class: 'cx-warn' }, e.message));
      return;
    }
    data = prepare(raw);
    if (!ui) build();
    drawSummary();
    ui.checked.textContent = `Коммиты и лицензии проверены ${data.checked_at}, у новых записей дата проверки стоит в карточке. Класс лицензии определяется по тексту лицензии — по самому строгому условию.`;
    refresh();
  }

  function start() {
    if (!document.getElementById('view-catalog')) return;
    document.querySelectorAll('.nav-item[data-view="catalog"]').forEach(n => n.addEventListener('click', load));
    document.addEventListener('keydown', ev => {
      if (ev.key !== 'Escape' || !st.picked || !ui || !ui.split.isConnected) return;
      const id = st.picked;
      pick(null);
      const back = ui.cards.querySelector(`.cat-card[data-id="${CSS.escape(id)}"] .cat-card-open`);
      if (back) back.focus();
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
