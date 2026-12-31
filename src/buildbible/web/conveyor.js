// The things of a project (V-91, made plain in V-161): what it is made of and how far each thing went. The server
// computes where a thing stands from its steps (onboarding/conveyor.py); this screen groups that into the four
// answers the owner looks for — waits for you, going on, ready, not started — and sends his moves. A decision is
// made inside the thing, on the variant that is shown.
(function () {
  'use strict';

  // What the owner looks for, and the stations of the server each answer covers.
  const GROUPS = [
    { id: 'me', title: 'Ждут вас', hint: 'Нужно ваше решение: посмотреть и сказать «годится» или «переделать»', stations: ['review', 'product', 'stale'] },
    { id: 'going', title: 'Начаты', hint: 'Часть шагов пройдена, остальные впереди', stations: ['work', 'checks'] },
    { id: 'ready', title: 'Готовы', hint: 'Все шаги пройдены', stations: ['made', 'published'] },
    { id: 'new', title: 'Не начаты', hint: 'Ни одного шага ещё не сделано', stations: ['new'] },
  ];
  const groupOf = t => GROUPS.find(g => g.stations.includes(t.station)) || GROUPS[1];
  const STATE_WORD = { no: 'ещё не начат', work: 'в работе', chk: 'проверяется', chk_bad: 'не прошёл проверку',
    wait: 'ждёт вашего решения', redo: 'переделывается', ok: 'вы приняли', skip: 'не нужен', made: 'есть в файлах проекта' };
  const REDO_KINDS = ['техника', 'вкус', 'в продукте'];
  const ctxs = new WeakMap();

  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  // A thing kept from a row of a status table has the source «file.md#row» (or «file.md#group»): the document
  // opens, the row is told. A file whose own name has «#» stays a file (the same rule as ROW_SOURCE on the server).
  const rowSource = s => /^([^#]*\.[A-Za-z0-9]{1,8})#([^/]+)$/.exec(String(s || ''));
  const sourceFile = s => { const m = rowSource(s); return m ? m[1] : (s || ''); };
  const sourceRow = s => { const m = rowSource(s); return m ? m[2] : ''; };
  const who = by => by === 'owner' ? 'вы' : by === 'buildbible' ? 'найдено в файлах проекта'
    : String(by || '').replace(/^agent:/, '') || '—';
  const when = at => {
    if (!at) return '';
    const d = new Date(at);
    return isNaN(d) ? '' : d.toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  };
  const counted = (n, one, few, many) => `${n} ${window.BBWords.plural(n, one, few, many)}`;
  const toast = globalThis.BBControls.toastFor(3500);

  async function api(ctx, path, body, method) {
    const url = `/api/connected/${encodeURIComponent(ctx.projectId)}/conveyor${path}`;
    const options = body === undefined && !method ? {} : {
      method: method || 'POST', headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) };
    const response = await fetch(url, options);
    let data = null;
    try { data = await response.json(); } catch (e) { data = null; }
    if (!response.ok) {
      const detail = data && data.detail;
      const error = new Error(typeof detail === 'string' ? detail : `Сервер ответил ${response.status}`);
      error.status = response.status;
      throw error;
    }
    return data;
  }

  // ---------- what a thing looks like ----------

  const things = ctx => ctx.data.things || [];
  const findThing = (ctx, id) => things(ctx).find(t => t.id === id);
  // The take the step panel shows: the one picked in the strip of takes, else the latest.
  const shownTake = (ctx, s) => { const takes = s.takes || []; return takes.find(x => x.n === ctx.take) || takes[takes.length - 1]; };


  // One line about a thing: what it waits for. The step is named only when something is to be done with it.
  function line(t) {
    const s = t.steps[t.current];
    const st = esc(s.title);
    if (t.station === 'stale') return `<span class="cv-old">проверьте: изменилось то, на чём она сделана</span>`;
    if (t.station === 'product' || s.state === 'wait') return `<span class="cv-sig">ждёт вас: ${st}</span>`;
    if (s.state === 'redo') return `<span class="cv-stop">переделать: ${st}</span>`;
    if (s.state === 'chk_bad') return `<span class="cv-stop">не прошла проверку: ${st}</span>`;
    if (s.state === 'chk') return `<span class="cv-link">проверяется: ${st}</span>`;
    if (s.state === 'work') return `<span class="cv-link">${s.who === 'owner' ? 'делаете вы' : `делает ${esc(who(s.who))}`}: ${st}</span>`;
    if (groupOf(t).id === 'ready') return `<span class="cv-ok">готово${t.version ? `, версия ${t.version}` : ''}</span>`;
    if (t.station === 'new') return '<span class="cv-mut">не начато</span>';
    return `<span class="cv-mut">дальше: ${st}</span>`;
  }

  // The steps as a row of small marks: passed, waiting, being made, ahead.
  const marks = t => `<span class="cv-marks" title="Пройдено шагов: ${t.progress.done} из ${t.progress.total}">${t.steps.map(s => `<i class="${s.state}"></i>`).join('')}</span>`;

  const isTemp = t => t.temp || Boolean((t.package || {}).temporary);
  const badges = t => (t.ai || (t.package || {}).ai ? ' <span class="cv-ai" title="сделано ИИ">ИИ</span>' : '')
    + (isTemp(t) ? ' <span class="cv-tmp" title="временная вещь, заменится настоящей">врем.</span>' : '')
    + (t.source_gone ? ` <span class="cv-gone" title="${sourceRow(t.source) ? 'Записи этой вещи больше нет в документе' : 'Файла этой вещи больше нет в проекте'}. Убрать её или оставить — решаете вы.">${sourceRow(t.source) ? 'записи нет' : 'файла нет'}</span>` : '');

  // The card (V-111, part 4): a cover — the latest picture of the thing's takes, else the first letter of its kind —,
  // where it stands now and how many of its steps are behind it.
  const fileUrl = (ctx, path, small) => window.BBPackages.fileUrl(ctx.projectId, path, small);
  // A file of a package is named by itself: its folder is BuildBible's own. A file of the project keeps its path.
  const fileChip = f => { const own = window.BBPackages.place(f).root === 'product'; return `<button type="button" class="cv-file" data-act="file" data-path="${esc(f)}" title="${own ? 'Открыть в окне просмотра' : esc(f)}">${esc(own ? f : window.BBPackages.nameOf(f))}</button>`; };
  // The file route is not cached by the browser, and the conveyor redraws on every click: a cover is read once per
  // reading of the conveyor and kept as a blob until the next one.
  const coverCache = new Map(); // project id + path -> blob: URL
  const coverKey = (ctx, path) => `${ctx.projectId}\n${path}`;
  function forgetCovers(ctx) {
    for (const [key, url] of coverCache) if (key.startsWith(`${ctx.projectId}\n`)) { URL.revokeObjectURL(url); coverCache.delete(key); }
  }
  // Lists show small copies: a hundred full pictures of cards would be a hundred megabytes.
  const COVER_SIDE = 440;
  function fillCovers(node, ctx) {
    node.querySelectorAll('img.cv-cover:not([src])').forEach(img => {
      const key = coverKey(ctx, img.dataset.cover);
      const known = coverCache.get(key);
      if (known) { img.src = known; return; }
      fetch(fileUrl(ctx, img.dataset.cover, COVER_SIDE)).then(r => (r.ok ? r.blob() : Promise.reject(new Error(r.status)))).then(blob => {
        if (!coverCache.has(key)) coverCache.set(key, URL.createObjectURL(blob));
        node.querySelectorAll('img.cv-cover:not([src])').forEach(x => { if (x.dataset.cover === img.dataset.cover) x.src = coverCache.get(key); });
      }).catch(() => img.remove()); // the sign of the kind stays
    });
  }

  // The sign of a kind on a card without a picture; a kind of the owner's own keeps its first letter.
  const SIGN = { character: 'face', prop: 'cube', set: 'map', level: 'map', material: 'material', effect: 'spark', sound: 'note', music: 'note', voice: 'speaker',
    action: 'walk', scene: 'film', shot: 'film', event: 'dice', mechanic: 'flask', system: 'stages', ui: 'cursor', text: 'letters' };
  const signOf = t => (Object.hasOwn(SIGN, t.kind) && window.BBIcons ? window.BBIcons.icon(SIGN[t.kind], 34).outerHTML : esc((t.kind_title || '?')[0]));

  function card(ctx, t) {
    const known = t.cover && coverCache.get(coverKey(ctx, t.cover));
    const cover = t.cover ? `<img class="cv-cover" data-cover="${esc(t.cover)}"${known ? ` src="${esc(known)}"` : ''} alt="" decoding="async">` : '';
    return `<button type="button" class="cv-tc" data-act="thing" data-id="${esc(t.id)}">
      <span class="cv-th${cover ? ' has-cover' : ''}" aria-hidden="true">${cover}<span class="cv-th-l">${signOf(t)}</span></span>
      <span class="cv-tx"><span class="cv-n">${esc(t.name)}${badges(t)}</span><span class="cv-small">${line(t)}</span>${marks(t)}</span></button>`;
  }

  const SHORT = 6; // things of one kind shown before «Показать все»
  // A kind without a single picture is shown without empty frames.
  const cards = (ctx, list) => `<div class="cv-things${list.some(t => t.cover) ? '' : ' is-plain'}">${list.map(t => card(ctx, t)).join('')}</div>`;

  const head = (title, note, extra = '') =>
    `<div class="cv-sthead"><h3>${title}</h3><span class="cv-mut cv-small">${note}</span><span class="cv-grow"></span>${extra}</div>`;

  // ---------- the list ----------




  function addForm(ctx) {
    if (!ctx.adding) return '';
    const parts = ctx.data.parts.filter(p => !p.station);
    const options = parts.map(p => {
      const kinds = ctx.data.kinds.filter(k => k.part === p.id);
      return kinds.length ? `<optgroup label="${esc(p.title)}">${kinds.map(k =>
        `<option value="${esc(k.id)}"${ctx.addKind === k.id ? ' selected' : ''}>${esc(k.title)}</option>`).join('')}</optgroup>` : '';
    }).join('');
    const uses = things(ctx).map(t => `<option value="${esc(t.id)}">${esc(t.name)} (${esc(t.kind_title)})</option>`).join('');
    return `<form class="cv-add" data-form="add">
      <label>Вид <select name="kind" required>${options}</select></label>
      <label class="cv-wide">Название <input name="name" maxlength="120" required placeholder="Например: Главный герой, Меню паузы"></label>
      <label class="cv-wide">Замысел <textarea name="idea" maxlength="3900" placeholder="Необязательно: каким вещь должна стать — с этого начнётся её история"></textarea></label>
      ${uses ? `<label class="cv-wide">Опирается на <select name="uses" multiple size="3">${uses}</select>
        <span class="cv-small cv-mut">Когда у них выйдет новая версия, эта вещь вернётся на доделку. Несколько — с Ctrl.</span></label>` : ''}
      <label class="cv-check"><input type="checkbox" name="temp"> временная (заглушка)</label>
      <div class="cv-gate"><button type="submit" class="primary">Добавить</button><button type="button" class="secondary" data-act="add-cancel">Отмена</button></div>
    </form>`;
  }

  // V-114: the list is kept in step with the project's files. It is said once, under the list, and only what needs a
  // hand is named: a row the list could not take, with the way to that very row.
  const AT_LINE = /^(.+?\.[A-Za-z0-9]{1,8}), строка (\d+): (.+)$/;

  function sourceLine(ctx) {
    const k = ctx.keep;
    if (!k || !k.described) return '';
    const r = k.last;
    const did = r ? [[r.added, 'добавлено'], [r.taken_over, 'связано с файлами'], [r.renamed, 'переименовано'],
      [r.gone, 'файлов пропало'], [r.back, 'файлов вернулось'], [r.submitted, 'шагов найдено готовыми']]
      .filter(([n]) => n).map(([n, w]) => `${w}: ${n}`).concat(r.later ? [`ещё ${r.later} в следующий раз`] : []).join(', ') : '';
    const problems = [k.problem, ...((r && r.problems) || [])].filter(Boolean);
    const rows = problems.map(p => {
      const at = AT_LINE.exec(p);
      return `<li><span>${esc(at ? at[3] : p)}${at ? `<small>${esc(at[1])}, строка ${at[2]}</small>` : ''}</span>${at && window.BBBook
        ? `<button type="button" class="secondary cv-sm" data-act="doc" data-path="${esc(at[1])}" data-line="${at[2]}">Открыть эту строку</button>` : ''}</li>`;
    }).join('');
    return `<details class="cv-src"${ctx.srcOpen ? ' open' : ''}><summary>Список собран из файлов проекта${r ? `, проверено ${esc(when(r.at))}` : ''}${problems.length
      ? `. <b>${counted(problems.length, 'место', 'места', 'мест')} в документах стоит поправить</b>` : ''}</summary>
      <p class="cv-mut">Новый файл — новая вещь, готовый файл — пройденный шаг. Вести список руками не нужно.${did ? ` В последний раз — ${esc(did)}.` : ''}</p>
      ${rows ? `<ul class="cv-src-bad">${rows}</ul>` : ''}
      <div class="cv-gate"><button type="button" class="secondary" data-act="sync">Проверить файлы сейчас</button>
</div></details>`;
  }

  // V-140: cards the project keeps for things nobody works on yet. They are looked through here and taken into work
  // one by one: hundreds of cards in the list would hide what is really being made.
  function cardsLine(ctx) {
    const n = (ctx.free || {}).total;
    const files = ctx.openFiles ? `<div class="cv-more"><span>Модели, картинки, звуки, документы и код проекта лежат вместе в списке файлов.</span>
      <button type="button" class="secondary cv-sm" data-act="files">Все файлы</button></div>` : '';
    return (n ? `<div class="cv-more"><span>В файлах проекта есть ещё ${counted(n, 'карточка', 'карточки', 'карточек')}, которых нет в этом списке: по ним работа не ведётся.</span>
      <button type="button" class="secondary cv-sm" data-act="cards">Посмотреть карточки</button></div>` : '') + files;
  }

  // What is looked for among the things may be only a card or a file: both are counted for the same words, so an empty
  // list never means «the project does not have it».
  const typedQ = ctx => (ctx.q.trim().length > 1 ? ctx.q.trim() : '');
  function alsoLine(ctx) {
    const a = ctx.also;
    if (!a || a.q !== typedQ(ctx) || !(a.cards || a.files)) return '';
    return `<div class="cv-more cv-also"><span>Ещё по этим словам:</span>${a.cards ? `<button type="button" class="secondary cv-sm" data-act="cards">Карточки ${a.cards}</button>` : ''}${
      a.files ? `<button type="button" class="secondary cv-sm" data-act="files">Файлы ${a.files.toLocaleString('ru-RU')}</button>` : ''}</div>`;
  }

  async function readAlso(node) {
    const ctx = ctxs.get(node), q = typedQ(ctx), words = encodeURIComponent(q);
    if (!q) return;
    const files = ctx.openFiles ? fetch(`/api/connected/${encodeURIComponent(ctx.projectId)}/workspace/search?q=${words}&limit=1`).then(r => (r.ok ? r.json() : {})) : {};
    const [c, f] = await Promise.all([api(ctx, `/cards?q=${words}&limit=1`), files].map(p => Promise.resolve(p).catch(() => ({}))));
    if (typedQ(ctx) !== q) return;
    ctx.also = { q, cards: c.found || 0, files: f.total || 0 };
    if (!ctx.thing && !ctx.cardName && ctx.station === 'list') redrawList(node);
  }

  function cardsBody(ctx) {
    const f = ctx.free || { cards: [], kinds: [] };
    const chips = f.kinds.length > 1 || ctx.cardKind ? [{ id: '', title: 'Все', count: f.kinds.reduce((n, k) => n + k.count, 0) }, ...f.kinds].map(k =>
      `<button type="button" class="cv-chip${(ctx.cardKind || '') === k.id ? ' on' : ''}" data-act="card-kind" data-id="${esc(k.id)}">${esc(k.title)} ${k.count}</button>`).join('') : '';
    const list = f.cards.map(c => {
      const known = c.cover && coverCache.get(coverKey(ctx, c.cover));
      return `<button type="button" class="cv-tc" data-act="card" data-id="${esc(c.source)}">
        <span class="cv-th${c.cover ? ' has-cover' : ''}" aria-hidden="true">${c.cover ? `<img class="cv-cover" data-cover="${esc(c.cover)}"${known ? ` src="${esc(known)}"` : ''} alt="" decoding="async">` : ''}<span class="cv-th-l">${esc((c.kind_title || '?')[0])}</span></span>
        <span class="cv-tx"><span class="cv-n">${esc(c.name)}</span><span class="cv-small cv-mut">${esc(c.kind_title)}</span></span></button>`;
    }).join('');
    return backRow(ctx, 'К списку вещей') + head('Карточки, которых нет в работе', 'Откройте карточку, чтобы посмотреть её или взять вещь в работу.',
      `<input type="text" class="cv-q" data-input="cards-q" placeholder="Найти карточку" value="${esc(ctx.cardQ)}" aria-label="Найти карточку">`)
      + (chips ? `<div class="cv-chips">${chips}</div>` : '')
      + (ctx.freeError ? `<div class="cv-empty">Карточки не прочитались: ${esc(ctx.freeError)}</div>`
        : list ? `<div class="cv-things">${list}</div>` : `<div class="cv-empty">${ctx.free ? 'Таких карточек нет.' : 'Читаю карточки…'}</div>`)
      + (f.found > f.cards.length ? `<div class="cv-gate"><button type="button" class="secondary" data-act="cards-more">Показать ещё ${Math.min(60, f.found - f.cards.length)}</button></div>` : '');
  }

  async function readCards(node, more) {
    const ctx = ctxs.get(node);
    const turn = ctx.freeTurn = (ctx.freeTurn || 0) + 1;
    const was = more && ctx.free ? ctx.free.cards : [];
    try {
      const got = await api(ctx, `/cards?q=${encodeURIComponent(ctx.cardQ)}&kind=${encodeURIComponent(ctx.cardKind)}&offset=${was.length}`);
      if (turn !== ctx.freeTurn) return;
      ctx.free = { ...got, cards: [...was, ...got.cards] };
      ctx.freeError = null;
    } catch (e) {
      if (turn !== ctx.freeTurn) return;
      ctx.freeError = e.message;
    }
    if (!ctx.thing && !ctx.cardName && ctx.station !== 'release') redrawList(node);
  }

  // The list is drawn again under the hands of a person who types: the field keeps its focus and place.
  function redrawList(node) {
    const on = document.activeElement;
    const typed = on && node.contains(on) && on.dataset.input ? { input: on.dataset.input, at: on.selectionStart } : null;
    if (on && node.contains(on) && !typed && on.closest('form')) return;
    render(node);
    const again = typed && node.querySelector(`[data-input="${typed.input}"]`);
    if (again) { again.focus(); again.setSelectionRange(typed.at, typed.at); }
  }

  // The page of a card that is not a thing of the conveyor yet: the same card, without steps.
  function cardPage(ctx) {
    const d = ctx.card.name === ctx.cardName ? ctx.card.data : null;
    return `<div class="cv-thingpage">${backRow(ctx)}<div class="cv-tp-h"><h2>${esc(d ? d.name : 'Карточка')}</h2>
        <span class="cv-mut">${esc(d ? d.kind_title : '')}</span></div>
      ${d ? `<div class="cv-cardbar"><span class="cv-mut">Эта вещь описана в проекте, но в работу не взята: шагов у неё пока нет.</span>
        <button type="button" class="primary" data-act="card-take">Взять в работу</button></div>` : ''}
      <div class="cv-tp-grid"><div class="cv-tp-main"><div data-card="view"></div></div><div class="cv-tp-info"><div data-card="fields"></div>
        ${d ? `<aside class="cv-tp-side"><h5>Файлы карточки</h5>${d.files.map(f => `<div class="cv-row"><button type="button" class="cv-file" data-act="file" data-path="${esc(f)}" title="Открыть в окне просмотра">${esc(f)}</button></div>`).join('')}</aside>` : ''}</div></div></div>`;
  }

  // The way back is a button at the top left. From a thing opened by a link inside another there are two: to that
  // other one and to the list.
  function backRow(ctx, text) {
    const from = ctx.trail[ctx.trail.length - 1];
    const list = text || (ctx.station === 'cards' ? 'К карточкам' : 'К списку вещей');
    return `<div class="cv-backrow">${from ? `<button type="button" class="secondary" data-act="back">← Назад: ${esc(from.name)}</button>` : ''}
      <button type="button" class="secondary" data-act="home">${from ? '' : '← '}${esc(list)}</button></div>`;
  }

  // The parts of the card live between redraws of the page (thing-card.js): an open model stays open.
  function placeCard(node, ctx) {
    const name = ctx.thing || ctx.cardName;
    if (!name) { if (ctx.card) { ctx.card.close(); ctx.pack.close(); } return; }
    ['view', 'fields'].forEach(part => { const spot = node.querySelector(`[data-card="${part}"]`); if (spot) spot.replaceWith(ctx.card[part]); });
    if (ctx.card.name !== name) ctx.card.open(name);
    const spot = node.querySelector('[data-pack]');
    if (spot) { spot.replaceWith(ctx.pack.node); ctx.pack.open(name); fillPackage(node); } else ctx.pack.close();
    stick(ctx, node.querySelector('.cv-tp-main'));
  }

  // The fields of a character are longer than its picture and step: those stay in sight while the fields are read.
  // A column taller than the window sticks by its lower edge, so all of it can still be reached.
  function stick(ctx, column) {
    if (ctx.sticky) ctx.sticky.disconnect();
    if (!column) return;
    const room = column.closest('.view-section');
    ctx.sticky = new ResizeObserver(() => { column.style.top = `${Math.min(14, (room ? room.clientHeight : innerHeight) - column.offsetHeight - 14)}px`; });
    ctx.sticky.observe(column);
    if (room) ctx.sticky.observe(room);
  }

  function makeCard(node, ctx) {
    return window.BBThingCard.create({ projectId: ctx.projectId, say: toast,
      openFile: path => openFile(ctx, path),
      openCard: name => goTo(node, name),
      made: async thing => { await load(node); goTo(node, thing); },
      find: async q => (await api(ctx, `/cards?free=false&limit=8&q=${encodeURIComponent(q)}`)).cards.map(c => ({ ...c, id: c.thing || c.source })),
      onRead: () => { if (ctx.cardName && !ctx.thing && !ctx.card.editing) render(node); } });
  }

  function openFile(ctx, path) {
    if (window.BBViewer) window.BBViewer.open({ projectId: ctx.projectId, projectName: ctx.projectName, ...window.BBPackages.place(path), sources: ctx.sources });
  }

  function makePack(node, ctx) {
    return window.BBPackages.block({ projectId: ctx.projectId, openFile: path => openFile(ctx, path), openThing: id => goTo(node, id), onRead: () => fillPackage(node) });
  }

  // What the package says in the step panel: the tools that make this step, with its files already in their places, and
  // the remarks beside the decision. It is read after the page is drawn and does not redraw what is typed there.
  function fillPackage(node) {
    const ctx = ctxs.get(node), t = ctx.thing && findThing(ctx, ctx.thing);
    if (!t || ctx.pack.thing !== t.id) return;
    const host = node.querySelector('[data-makers]'), said = node.querySelector('[data-remarks]');
    if (host) {
      const found = window.BBPackages.makers(ctx.projectId, ctx.pack.data, host.dataset.makers, { id: t.id, name: t.name });
      host.hidden = !found.length;
      host.replaceChildren(...(found.length ? [Object.assign(document.createElement('span'), { textContent: 'Сделать инструментом' }), Object.assign(document.createElement('span'), { className: 'cv-acts' })] : []));
      for (const m of found) {
        const b = document.createElement('button');
        Object.assign(b, { type: 'button', className: 'secondary', textContent: m.title, title: `${m.tool}${m.with.length ? `. Возьмёт файлы вещи: ${m.with.join(', ').toLowerCase()}` : ''}` });
        b.addEventListener('click', ev => { ev.stopPropagation(); m.go(); });
        host.lastChild.append(b);
      }
    }
    if (said) said.innerHTML = ctx.pack.remarks(Number(said.dataset.remarks)).map(c => `<div class="pk-warn">${esc(c.text)}</div>`).join('');
  }

  // Files for a step of the thing: the window asks what they are and whose.
  async function giveFiles(node) {
    const ctx = ctxs.get(node), t = findThing(ctx, ctx.thing);
    const out = await window.BBPackages.save({ projectId: ctx.projectId, thing: t.id, step: t.steps[ctx.step == null ? t.current : ctx.step].id });
    if (!out) return;
    resetStep(ctx);
    ctx.step = null;
    if (out.thing !== ctx.thing) goTo(node, out.thing);
  }

  const here = ctx => {
    const t = ctx.thing && findThing(ctx, ctx.thing);
    return t ? { id: t.id, name: t.name } : ctx.cardName ? { id: ctx.cardName, name: (ctx.card.data || {}).name || 'Карточка' } : null;
  };

  const scroller = node => node.closest('.view-section') || document.scrollingElement;

  // From one card to another by a link; the way back is kept.
  function goTo(node, name, keep = true) {
    const ctx = ctxs.get(node);
    const from = here(ctx);
    if (!from) ctx.listAt = scroller(node).scrollTop;
    if (from && keep && from.id !== name) ctx.trail.push(from);
    openName(ctx, name);
    render(node);
    node.scrollIntoView({ block: 'start', behavior: 'smooth' });
  }

  function openName(ctx, name) {
    const isThing = /^t-[0-9a-f]{8}$/.test(name);
    ctx.thing = isThing ? name : null; ctx.cardName = isThing ? null : name;
    ctx.step = null; ctx.story = null; ctx.ideaOpen = false; ctx.done = null; resetStep(ctx);
  }

  function listBody(ctx) {
    const all = things(ctx), q = ctx.q.trim().toLowerCase();
    const kinds = ctx.data.kinds.filter(k => all.some(t => t.kind === k.id));
    if (ctx.group && !all.some(t => groupOf(t).id === ctx.group)) ctx.group = '';
    if (ctx.kind && !kinds.some(k => k.id === ctx.kind)) ctx.kind = '';
    const add = `<button type="button" class="${all.length ? 'secondary' : 'primary'}" data-act="add">+ Вещь</button>`;
    if (!all.length) {
      return head('Вещи проекта', '', add) + addForm(ctx) + cardsLine(ctx) + (ctx.adding ? '' : `<div class="cv-none"></div>`) + sourceLine(ctx);
    }
    const chip = (on, act, id, title, n, extra = '', hint = '') => `<button type="button" class="cv-chip${on ? ' on' : ''}${extra}" data-act="${act}" data-id="${esc(id)}" aria-pressed="${on}" title="${esc(hint)}">${esc(title)} <b>${n}</b></button>`;
    const groups = chip(!ctx.group, 'group', '', 'Все', all.length)
      + GROUPS.map(g => [g, all.filter(t => groupOf(t).id === g.id).length]).filter(([, n]) => n)
        .map(([g, n]) => chip(ctx.group === g.id, 'group', g.id, g.title, n, g.id === 'me' ? ' hot' : '', g.hint)).join('');
    const kindChips = kinds.length > 1 ? `<label class="cv-kindpick"><span class="cv-mut">Что показать</span><select data-input="kind"><option value="">Всё</option>${kinds.map(k =>
      `<option value="${esc(k.id)}"${ctx.kind === k.id ? ' selected' : ''}>${esc(k.title)} (${all.filter(t => t.kind === k.id).length})</option>`).join('')}</select></label>` : '';
    const list = all.filter(t => (!q || t.name.toLowerCase().includes(q)) && (!ctx.group || groupOf(t).id === ctx.group) && (!ctx.kind || t.kind === ctx.kind));
    const order = t => GROUPS.indexOf(groupOf(t));
    let out = head('Вещи проекта', 'Всё, из чего он состоит. Откройте вещь, чтобы посмотреть её и решить, что дальше.', add) + addForm(ctx)
      + `<div class="cv-filter"><div class="cv-chips" role="group" aria-label="Состояние">${groups}</div><span class="cv-grow"></span>${kindChips}
        <input type="text" class="cv-q" data-input="q" placeholder="Найти вещь" value="${esc(ctx.q)}" aria-label="Найти вещь"></div>${alsoLine(ctx)}`;
    // What waits for the owner comes first, whatever kind it is.
    const mine = ctx.group ? [] : list.filter(t => groupOf(t).id === 'me');
    if (mine.length) out += `<div class="cv-kindh cv-sig">Ждут вас</div>${cards(ctx, mine)}`;
    const rest = list.filter(t => !mine.includes(t));
    kinds.forEach(k => {
      const xs = rest.filter(t => t.kind === k.id).sort((a, b) => order(a) - order(b));
      if (!xs.length) return;
      const whole = q || ctx.kind || ctx.group || (ctx.wide || {})[k.id] || xs.length <= SHORT + 2;
      const ready = xs.filter(t => groupOf(t).id === 'ready').length;
      out += `<div class="cv-kindh">${esc(k.title)} <span class="cv-mut cv-small">${ctx.group ? xs.length : `готово ${ready} из ${xs.length}`}</span></div>${cards(ctx, whole ? xs : xs.slice(0, SHORT))}
        ${whole ? '' : `<button type="button" class="secondary cv-sm cv-whole" data-act="wide" data-id="${esc(k.id)}">Показать все ${xs.length}</button>`}`;
    });
    if (!list.length) out += '<div class="cv-empty">Среди вещей такого нет.</div>';
    if (ctx.data.unknown_kind) out += `<p class="cv-mut cv-small">Ещё ${ctx.data.unknown_kind} — вещи видов, которых нет в нынешнем пути проекта.</p>`;
    const versions = all.some(t => t.version) || (ctx.data.releases || []).length;
    return out + cardsLine(ctx) + (versions ? `<div class="cv-more"><span>Готовые вещи можно собрать в выпуск: он запомнит, какие версии в него вошли.</span>
      <button type="button" class="secondary cv-sm" data-act="release">Выпуски</button></div>` : '') + sourceLine(ctx);
  }

  // Before a release: what in it is a stand-in, and what came from outside and on which terms.
  function beforeRelease(ctx, published) {
    const link = t => `<button type="button" class="cv-linkbtn" data-act="thing" data-id="${esc(t.id)}">${esc(t.name)}</button>`;
    const temp = published.filter(isTemp), terms = new Map();
    for (const t of published) for (const l of (t.package || {}).licenses || []) { const key = `${l.license}\n${l.source}`; terms.set(key, [...(terms.get(key) || []), t]); }
    if (!published.length) return '';
    return `<div class="cv-panel cv-rel"><div class="cv-row"><b>Временное</b><span class="cv-grow">${temp.length ? `<span class="cv-old">${temp.length}:</span> ${temp.map(link).join(', ')}` : '<span class="cv-ok">нет</span>'}</span></div>
      <div class="cv-row"><b>Со стороны</b><span class="cv-grow">${terms.size ? '' : '<span class="cv-mut">файлов с чужими условиями нет</span>'}</span></div>
      ${[...terms].map(([key, ts]) => { const [license, source] = key.split('\n'); return `<div class="cv-small"><b>${esc(license)}</b> · ${esc(source)} — ${ts.map(link).join(', ')}</div>`; }).join('')}</div>`;
  }

  function releaseBody(ctx) {
    const rs = ctx.data.releases || [];
    const published = things(ctx).filter(t => t.version > 0);
    const next = `<div class="cv-panel cv-rel cv-next"><form class="cv-row" data-form="release">
        <b>Следующий выпуск</b><input name="version" maxlength="32" required placeholder="v0.1" aria-label="Версия выпуска">
        <input name="text" maxlength="4000" placeholder="Что в нём и куда уходит (необязательно)" aria-label="Что в выпуске" class="cv-grow">
        <span class="cv-mut cv-small">опубликованных вещей: ${published.length}</span>
        <button type="submit" class="primary"${published.length ? '' : ' disabled title="Выпускать нечего: ни одна вещь ещё не опубликована"'}>Собрать выпуск</button></form></div>`;
    const list = rs.length ? rs.map(r => `<div class="cv-panel cv-rel"><div class="cv-row"><b>${esc(r.version)}</b>
        <span class="cv-mut">${esc(when(r.at))} · ${counted(r.things.length, 'вещь', 'вещи', 'вещей')}</span></div>
        ${r.note ? `<div class="cv-small">${esc(r.note)}</div>` : ''}
        <div class="cv-small cv-mut">${r.things.map(t => `${esc(t.name)} v${t.version}`).join(', ')}</div></div>`).join('')
      : '<div class="cv-empty">Выпусков ещё не было.</div>';
    return backRow(ctx, 'К списку вещей') + head('Выпуски', 'Выпуск запоминает, какие версии вещей в него вошли.') + beforeRelease(ctx, published) + next + list;
  }


  // ---------- a thing and its step ----------

  const CLEARED = 'Файлы этого варианта убраны: хранятся принятый сейчас, прошлый и первый.';

  function takeView(ctx, t, s, take) {
    const files = take.files.length ? `<div class="cv-files">${take.files.map(fileChip).join('')}</div>` : take.cleared ? `<div class="cv-small cv-mut">${CLEARED}</div>` : '';
    const state = { old: ', заменён новым', acc: ', принят', rej: ', возвращён' }[take.state] || '';
    const many = s.takes.length > 1 ? `Вариант ${take.n} из ${s.takes.length}: ` : '';
    return `<div class="cv-take-now"><div class="cv-small cv-mut">${many}${take.by === 'owner' ? 'сдали вы' : take.by === 'buildbible' ? who(take.by) : `сделал ${esc(who(take.by))}`}, ${esc(when(take.at))}${state}${take.ai ? ' <span class="cv-ai">ИИ</span>' : ''}</div>
      ${take.note && take.by !== 'buildbible' ? `<div class="cv-note">${esc(take.note)}</div>` : ''}
      ${files}${take.comment ? `<div class="cv-wants">Вы вернули: ${esc(take.comment)}</div>` : ''}</div>`;
  }

  function redoBox(ctx, prompt) {
    return `<div class="cv-redo${ctx.redoOpen ? ' on' : ''}">
      <div class="cv-chips">${REDO_KINDS.map(k => `<button type="button" class="cv-chip${ctx.redoKind === k ? ' on' : ''}" data-act="redo-kind" data-id="${esc(k)}">${esc(k)}</button>`).join('')}</div>
      <textarea data-input="redo" maxlength="3900" placeholder="${esc(prompt)}" aria-label="Что исправить">${esc(ctx.redoText)}</textarea>
      <div class="cv-gate"><button type="button" class="cv-bad" data-act="redo-send">Вернуть на переделку</button></div></div>`;
  }

  // The step on the page: what there is, and the one decision that is wanted now. What is rarely needed lies under
  // «Другое»; the words of the maker and the files come before the buttons.
  function stepPanel(ctx, t, i) {
    const s = t.steps[i];
    const last = i === t.steps.length - 1;
    const takes = s.takes || [];
    const take = shownTake(ctx, s);
    const latest = takes[takes.length - 1];
    const inProduct = t.station === 'product' && last && s.state === 'no';
    const look = s.look ? `<div class="cv-look"><b>На что смотреть</b> ${esc(s.look)}</div>` : '';
    const parts = [];
    const redo = '<button type="button" class="cv-bad" data-act="redo-open">Переделать</button>';
    const variants = takes.length > 1 ? `<div class="cv-takes">${[...takes].sort((a, b) => a.n - b.n).map(x => `<button type="button" class="cv-tk${x === take ? ' on' : ''}${x.state === 'rej' ? ' rej' : ''}" data-act="take" data-id="${x.n}">вариант ${x.n}${x.state === 'rej' ? ' ✕' : x.state === 'acc' ? ' ✓' : ''}</button>`).join('')}</div>` : '';
    parts.push(`<div class="cv-hd"><div class="cv-ttl">${esc(s.title)}</div>
      <div class="cv-small ${s.state === 'wait' || inProduct ? 'cv-sig' : 'cv-mut'}">${esc(inProduct ? 'всё остальное готово, осталось посмотреть' : STATE_WORD[s.state] || s.state)}${s.who && s.state === 'work' ? `: ${esc(who(s.who))}` : ''}</div></div>`);

    if (inProduct) {
      parts.push(`<div class="cv-sec">${look}<div class="cv-gate"><button type="button" class="primary" data-act="accept">Годится</button>${redo}</div>${redoBox(ctx, 'Что не так')}</div>`);
    } else if (['wait', 'chk', 'chk_bad'].includes(s.state)) {
      const blocked = s.state === 'chk_bad', running = s.state === 'chk';
      parts.push(`<div class="cv-sec">${variants}${take ? takeView(ctx, t, s, take) : ''}${look}
        ${take === latest ? `${take && take.package ? `<div data-remarks="${take.package}"></div>` : ''}
          ${blocked ? `<div class="cv-small cv-stop">Проверка не прошла: ${esc(s.checks.text || 'без пояснения')}. Принять можно после исправления.</div>`
            : running ? '<div class="cv-small cv-link">Идёт проверка. Решать можно, когда она закончится.</div>'
              : s.checks ? `<div class="cv-small cv-ok">Проверка пройдена${s.checks.text ? `: ${esc(s.checks.text)}` : ''}</div>` : ''}
          ${take && take.aside ? '<div class="cv-small cv-mut">Здесь только то, что надето на персонажа. «Годится» примет эти файлы, а сам шаг останется как был.</div>' : ''}
          <div class="cv-gate"><button type="button" class="primary" data-act="accept"${blocked || running ? ' disabled' : ''}>Годится</button>${redo}</div>
          ${redoBox(ctx, 'Что исправить')}` : `<div class="cv-small cv-mut">Решают по последнему варианту.</div>`}</div>`);
    } else if (s.state === 'made') {
      parts.push(`<div class="cv-sec">${take ? takeView(ctx, t, s, take) : '<p class="cv-mut cv-flat">Отдельного файла этого шага нет, но следующий шаг уже сделан, значит, и этот пройден.</p>'}${look}
        <div class="cv-gate">${redo}<button type="button" class="secondary" data-act="accept" title="Записать, что вы сами посмотрели и приняли этот шаг">Посмотрел, годится</button></div>${redoBox(ctx, 'Что исправить')}</div>`);
    } else if (s.state === 'ok' || s.state === 'skip') {
      const d = s.decision || {};
      parts.push(`<div class="cv-sec">${variants}${take ? takeView(ctx, t, s, take) : ''}
        <div class="cv-done">${s.state === 'ok' ? 'Вы приняли' : 'Вы решили, что шаг не нужен'}${d.at ? `, ${esc(when(d.at))}` : ''}${d.text ? `: ${esc(d.text)}` : ''}</div>
        <div class="cv-gate"><button type="button" class="secondary" data-act="reopen"
          title="${t.version ? 'Когда примете снова, выйдет следующая версия вещи' : 'Шаг снова откроется для работы'}">Вернуться к этому шагу</button></div></div>`);
    } else {
      const rejected = [...takes].reverse().find(x => x.state === 'rej');
      const mine = s.state === 'work' && s.who === 'owner';
      parts.push(`<div class="cv-sec">${rejected ? takeView(ctx, t, s, rejected) : ''}${look}
        <div class="cv-gate">${window.BBRuns ? '<button type="button" class="primary" data-act="agent">Поручить агенту</button>' : ''}
          <button type="button" class="secondary" data-act="give" title="Выбрать готовые файлы на компьютере или в проекте">Принести готовые файлы</button></div>
        <div class="cv-agent-host"></div>
        <div class="cv-row cv-makers" data-makers="${esc(s.id)}" hidden></div>
        <details class="cv-other"${ctx.submitOpen ? ' open' : ''}><summary>Другое</summary><div class="cv-gate">
          ${mine ? '<span class="cv-link cv-small">этот шаг делаете вы</span>' : '<button type="button" class="secondary" data-act="start">Делаю сам</button>'}
          <button type="button" class="secondary" data-act="accept" title="Шаг уже сделан, показывать нечего">Уже сделано</button>
          <button type="button" class="secondary" data-act="submit-open">Описать словами</button>
          <button type="button" class="secondary" data-act="skip" title="Для этой вещи шаг пропускается">Этот шаг не нужен</button></div>
        ${ctx.submitOpen ? `<form class="cv-add" data-form="submit"><label class="cv-wide">Что сделано <textarea name="text" maxlength="3900" required placeholder="Коротко: что получилось, на что смотреть"></textarea></label>
          <label class="cv-wide">Файлы, если есть: по одному в строке, путь внутри папки проекта <textarea name="files" maxlength="10000"></textarea></label>
          <div class="cv-gate"><button type="submit" class="primary">Записать</button><button type="button" class="secondary" data-act="submit-cancel">Отмена</button></div></form>` : ''}</details></div>`);
    }

    if (take && take.by !== 'buildbible') {
      const comments = (s.comments || []).filter(c => !c.ref || c.ref === take.id);
      parts.push(`<details class="cv-sec cv-other"${comments.length ? ' open' : ''}><summary>${comments.length ? `Заметки: ${comments.length}` : 'Оставить заметку'}</summary>
        ${comments.map(c => `<div class="cv-cmt"><b>${esc(who(c.by))}</b> ${esc(c.text)}</div>`).join('')}
        <form class="cv-row" data-form="comment"><input name="text" maxlength="3900" placeholder="Заметка, решения не меняет" aria-label="Заметка" class="cv-grow" required>
          <button type="submit" class="secondary">Записать</button></form></details>`);
    }
    return `<div class="cv-step">${parts.join('')}</div>`;
  }

  // ---------- the whole thing on one card (V-111, part 7) ----------
  // From what the thing was meant to be to the owner's decision on every step: the chosen take, what was done,
  // how it was checked and how to look at it, what came back and why. Read only: decisions stay in the steps.

  const PICTURE = /\.(png|jpe?g|webp|gif|avif|svg)$/i;

  function storyStep(ctx, s, ix) {
    const takes = s.takes || [];
    const chosen = takes.find(x => x.state === 'acc') || takes[takes.length - 1];
    const row = (k, v) => `<div class="cv-st-row"><span class="cv-st-k">${k}</span><span class="cv-st-v">${v}</span></div>`;
    const rows = [];
    if (chosen) {
      const pic = (chosen.files || []).find(f => PICTURE.test(f));
      const known = pic && coverCache.get(coverKey(ctx, pic));
      const files = (chosen.files || []).length ? `<span class="cv-files">${chosen.files.map(fileChip).join('')}</span>` : chosen.cleared ? ` <span class="cv-mut">${CLEARED}</span>` : '';
      rows.push(row(chosen.state === 'acc' ? 'Выбран' : 'Последний', `${takes.length > 1 ? `вариант ${chosen.n} из ${takes.length}, ` : ''}${esc(who(chosen.by))}, ${esc(when(chosen.at))}${chosen.ai ? ' <span class="cv-ai">ИИ</span>' : ''}`));
      rows.push(row('Что сделано', `${chosen.note && chosen.by !== 'buildbible' ? esc(chosen.note) : ''}${files}`
        + (pic ? `<span class="cv-st-pic"><img class="cv-cover" data-cover="${esc(pic)}"${known ? ` src="${esc(known)}"` : ''} alt="${esc(pic)}" decoding="async"></span>` : '')));
    }
    if (s.checks) {
      const word = { run: 'идут', ok: 'пройдены', bad: 'не прошли' }[s.checks.result] || s.checks.result;
      rows.push(row('Как проверили', `${esc(s.checks.text || 'проверка')} — <span class="${s.checks.result === 'bad' ? 'cv-stop' : s.checks.result === 'ok' ? 'cv-ok' : 'cv-link'}">${esc(word)}</span>`));
    }
    if (s.look && s.state !== 'skip') rows.push(row(s.state === 'ok' ? 'Смотрели' : 'Как смотреть', esc(s.look)));
    takes.filter(x => x.state === 'rej').forEach(x => rows.push(row('Возвращали', `вариант ${x.n}${x.comment ? ` — ${esc(x.comment)}` : ''}`)));
    const d = s.decision || {};
    if (s.state === 'ok' || s.state === 'skip') {
      rows.push(row('Решение', `${s.state === 'ok' ? 'вы приняли' : 'шаг не нужен'}${d.at ? `, ${esc(when(d.at))}` : ''}${d.text ? ` — ${esc(d.text)}` : ''}`));
    }
    const state = s.state === 'work' && s.who ? `${STATE_WORD.work}: ${who(s.who)}` : (STATE_WORD[s.state] || s.state);
    return `<li class="cv-st-step ${esc(s.state)}"><div class="cv-st-h">
        <button type="button" class="cv-linkbtn" data-act="step" data-id="${ix}" title="Открыть шаг">${ix + 1}. ${esc(s.title)}</button>
        <span class="cv-small cv-mut">${esc(state)}</span></div>${rows.join('')}</li>`;
  }

  function storyPanel(ctx, t) {
    const p = t.progress || { done: 0, total: t.steps.length };
    const added = `${t.by === 'owner' ? 'Добавили вы' : t.by === 'buildbible' ? 'Найдена в файлах проекта' : `Добавил ${esc(who(t.by))}`}, ${esc(when(t.at))}`;
    const idea = ctx.ideaOpen
      ? `<form class="cv-add" data-form="idea"><label class="cv-wide">Каким вещь должна стать
          <textarea name="idea" maxlength="3900" placeholder="Коротко: что это, для чего, по чему поймёте, что получилось">${esc(t.idea || '')}</textarea></label>
          <div class="cv-gate"><button type="submit" class="primary">Сохранить</button><button type="button" class="secondary" data-act="idea-cancel">Отмена</button></div></form>`
      : `${t.idea ? `<div class="cv-note">${esc(t.idea)}</div>` : '<div class="cv-small cv-mut">Замысел не записан: каким вещь должна стать.</div>'}
        <div class="cv-row"><span class="cv-small cv-mut">${added}</span>
          <button type="button" class="secondary cv-sm" data-act="idea-open">${t.idea ? 'Изменить замысел' : 'Записать замысел'}</button></div>`;
    return `<div class="cv-step cv-story"><div class="cv-hd"><div class="cv-ttl">Вся история</div>
        <div class="cv-small cv-mut">Пройдено шагов: ${p.done} из ${p.total}${t.version ? `, готова версия ${t.version}` : ''}</div></div>
      <div class="cv-sec"><h5>Замысел</h5>${idea}</div>
      <div class="cv-sec"><ol class="cv-st-list">${t.steps.map((s, ix) => storyStep(ctx, s, ix)).join('')}</ol></div></div>`;
  }

  function staleBox(t) {
    if (t.station !== 'stale') return '';
    const newer = t.uses.filter(u => u.stale).map(u => `${esc(u.name)}: ${u.newer === 'package' ? `была версия файлов ${u.seen_package}, теперь ${u.package}` : `была версия ${u.seen}, теперь ${u.version}`}`).join('; ');
    return `<div class="cv-stalebox"><div><b>Изменилось то, на чём сделана эта вещь.</b> ${newer}. Посмотрите, всё ли с ней по-прежнему хорошо.</div>
      <div class="cv-gate"><button type="button" class="primary" data-act="recheck" data-id="recheck">Посмотрел, всё хорошо</button>
        <button type="button" class="cv-bad" data-act="reopen" title="Открыть выбранный шаг заново">Переделать</button>
        <button type="button" class="secondary" data-act="recheck" data-id="keep" title="Вещь останется сделанной на прежней версии">Оставить как есть</button></div></div>`;
  }

  const dossierTool = () => (window.BBTools ? window.BBTools.shops().find(w => w.id === 'dossier') : null);

  function thingPage(ctx, t) {
    const i = ctx.step == null ? t.current : Math.min(ctx.step, t.steps.length - 1);
    const ready = groupOf(t).id === 'ready';
    // A ready thing opens on its story: there is nothing left to do in a step.
    const story = ctx.story == null ? ready : ctx.story;
    const chain = t.steps.map((s, ix) => `<li class="${s.state}${!story && ix === i ? ' on' : ''}"><button type="button" data-act="step" data-id="${ix}"
      title="${esc(STATE_WORD[s.state])}"><i aria-hidden="true">${['ok', 'made'].includes(s.state) ? '✓' : s.state === 'skip' ? '–' : ix + 1}</i><span>${esc(s.title)}</span></button></li>`).join('');
    const done = ctx.done ? `<div class="cv-done-line"><span class="cv-ok">${esc(ctx.done.text)}</span>${ctx.done.next
      ? `<button type="button" class="secondary cv-sm" data-act="thing" data-id="${esc(ctx.done.next.id)}">Следующая ждёт вас: ${esc(ctx.done.next.name)}</button>`
      : '<span class="cv-mut">Больше ни одна вещь вас не ждёт.</span>'}</div>` : '';
    const uses = t.uses.map(u => `<div class="cv-row"><button type="button" class="cv-linkbtn" data-act="thing" data-id="${esc(u.id)}">${esc(u.name)}</button>
      ${u.stale ? '<span class="cv-old cv-small">изменилась после приёмки</span>' : ''}</div>`).join('');
    const release = (ctx.data.releases || []).find(r => r.things.some(x => x.id === t.id));
    const row = sourceRow(t.source);
    return `<div class="cv-thingpage">${backRow(ctx)}
      <div class="cv-tp-h"><h2>${esc(t.name)}${badges(t)}</h2><span class="cv-mut">${esc(t.kind_title)}</span><span>${line(t)}</span>${dossierTool()
        ? '<button type="button" class="secondary cv-sm cv-dossier" data-act="dossier" title="Вещь целиком: модель, комплект и всё, что о ней написано">Досье</button>' : ''}</div>
      ${done}${staleBox(t)}<ol class="cv-chain" aria-label="Шаги">${chain}</ol>
      <div class="cv-tp-grid"><div class="cv-tp-main"><div data-card="view"></div><div data-pack></div>${story ? storyPanel(ctx, t) : stepPanel(ctx, t, i)}
        <button type="button" class="secondary cv-sm cv-storybtn" data-act="${story ? 'step' : 'story'}" data-id="${i}">${story ? 'Показать шаг' : 'Вся история вещи'}</button></div>
        <div class="cv-tp-info"><div data-card="fields"></div>
        <details class="cv-tp-side"${ctx.sideOpen || t.source_gone ? ' open' : ''}><summary>О вещи: файл, название, удаление</summary>
          ${t.source ? `<div class="cv-row"><span class="cv-mut cv-small">${row ? 'Запись в документе' : 'Файл в проекте'}</span>
            <button type="button" class="cv-file" data-act="file" data-path="${esc(sourceFile(t.source))}" title="Открыть">${esc(sourceFile(t.source))}</button>${row && row !== t.name ? `<span class="cv-small">строка ${esc(row)}</span>` : ''}</div>
            ${t.source_gone ? `<div class="cv-row"><span class="cv-old cv-small">${row ? 'Этой записи больше нет в документе' : 'Этого файла больше нет в проекте'}. Убрать вещь или оставить — решаете вы.</span></div>` : ''}` : ''}
          ${uses ? `<h5>Сделана на основе</h5>${uses}` : ''}
          ${t.version ? `<h5>Версии</h5><div class="cv-small">Готова версия ${t.version}${t.published.length > 1 ? `, до неё ${t.published.slice(0, -1).map(p => p.version).join(', ')}` : ''}${release ? `. Вошла в выпуск ${esc(release.version)}` : ''}</div>` : ''}
          <h5>Название</h5>
          <form class="cv-row" data-form="rename"><input name="name" maxlength="120" value="${esc(t.name)}" aria-label="Название вещи" class="cv-grow" required>
            <button type="submit" class="secondary">Переименовать</button></form>
          <div class="cv-row"><label class="cv-check"><input type="checkbox" data-act="temp"${t.temp ? ' checked' : ''}> временная: потом заменю настоящей</label></div>
          <div class="cv-row"><button type="button" class="cv-bad cv-sm" data-act="remove">Убрать вещь из проекта</button></div>
        </details></div></div></div>`;
  }

  // ---------- drawing and moves ----------

  function render(node) {
    const ctx = ctxs.get(node);
    if (!ctx.data) { node.innerHTML = `<div class="cv-empty">${esc(ctx.error || 'Читаю вещи проекта…')}</div>`; return; }
    if (!ctx.data.enabled) {
      node.innerHTML = `<div class="cv-empty">${esc(ctx.data.reason)}<br><button type="button" class="secondary" data-act="path">Путь проекта</button></div>`;
      return;
    }
    const t = ctx.thing && findThing(ctx, ctx.thing);
    if (ctx.thing && !t) ctx.thing = null;
    if (!ctx.card && (t || ctx.cardName)) { ctx.card = makeCard(node, ctx); ctx.pack = makePack(node, ctx); }
    node.innerHTML = t ? thingPage(ctx, t) : ctx.cardName ? cardPage(ctx)
      : ctx.station === 'cards' ? cardsBody(ctx) : ctx.station === 'release' ? releaseBody(ctx) : listBody(ctx);
    const none = node.querySelector('.cv-none');
    if (none && window.BBStubs) {
      const first = ((ctx.data.kinds[0] || {}).title || 'вещь').toLowerCase();
      none.replaceWith(window.BBStubs.empty({ glyph: 'cards', title: 'Вещей пока нет',
        about: `Вещь — это часть проекта, которую делают по шагам: например, ${first}. Добавьте первую, и здесь будет видно, что с ней сделано и что дальше.` }));
    }
    if (ctx.journalWarned !== true && (ctx.data.journal_errors || []).length) {
      ctx.journalWarned = true;
      toast(`В журнале проекта есть нечитаемые строки: ${ctx.data.journal_errors.join(', ')}`, true);
    }
    placeCard(node, ctx);
    fillCovers(node, ctx);
    if (ctx.paintTab) ctx.paintTab(ctx.data.counts);
  }

  // The page of a project is drawn several times while it gathers itself: opening the list again joins the reading that is
  // going on, or takes what was read a moment ago. After a move the list is always read anew (``load``).
  const FRESH = 3000;
  function opened(node) {
    const ctx = ctxs.get(node);
    return ctx.reading || (performance.now() - ctx.readAt < FRESH ? Promise.resolve() : load(node));
  }

  function load(node) {
    const ctx = ctxs.get(node);
    const turn = read(node).finally(() => { if (ctx.reading === turn) { ctx.reading = null; ctx.readAt = ctx.error ? -FRESH : performance.now(); } });
    ctx.reading = turn;
    return turn;
  }

  async function read(node) {
    const ctx = ctxs.get(node);
    try {
      const [data, keep] = await Promise.all([api(ctx, ''), api(ctx, '/sources').catch(() => null)]);
      ctx.data = data;
      ctx.keep = keep;
      forgetCovers(ctx);
      ctx.error = null;
    } catch (e) {
      ctx.error = `Список вещей не прочитался: ${e.message}`;
    }
    const open = ctx.card && ctx.card.name;
    render(node);
    if (open && ctx.card.name === open && !ctx.card.editing) ctx.card.open(open);
    if (open && ctx.thing === open) ctx.pack.open(open, true);
    if (ctx.data && ctx.data.enabled) readCards(node);
    // Right after a start the pictures of the cards are still being read: they are asked for again while the list is in sight.
    clearTimeout(ctx.coversLater);
    if (ctx.data && ctx.data.covers_later) ctx.coversLater = setTimeout(() => laterCovers(node), 4000);
  }

  async function laterCovers(node) {
    const ctx = ctxs.get(node);
    if (!node.isConnected || !node.offsetParent) return; // the list is read anew when it is opened again
    const typing = node.contains(document.activeElement?.closest('form, input, textarea') || null) && !ctx.thing;
    const data = typing ? null : await api(ctx, '').catch(() => null);
    if (!data || data.covers_later) { ctx.coversLater = setTimeout(() => laterCovers(node), 4000); return; }
    const covers = new Map((data.things || []).map(t => [t.id, t.cover]));
    things(ctx).forEach(t => { t.cover = covers.get(t.id) || t.cover; });
    ctx.data.covers_later = false;
    if (!ctx.thing) render(node);
  }

  const resetStep = ctx => { ctx.take = null; ctx.redoOpen = false; ctx.redoText = ''; ctx.redoKind = ''; ctx.submitOpen = false; };

  function nextWaiting(ctx, exceptId) {
    const order = ['review', 'product', 'stale'];
    for (const st of order) {
      const t = things(ctx).find(x => x.station === st && x.id !== exceptId);
      if (t) return t;
    }
    return null;
  }

  async function move(node, action, extra = {}, doneText) {
    const ctx = ctxs.get(node);
    const t = findThing(ctx, ctx.thing);
    if (!t) return;
    const i = ctx.step == null ? t.current : ctx.step;
    const s = t.steps[i];
    const latest = (s.takes || [])[s.takes.length - 1];
    // What only lies in the files waits for his word too: the server asks which take the word is about.
    const pending = latest && latest.state === 'cur' && ['wait', 'chk', 'chk_bad', 'made'].includes(s.state);
    const body = { action, ...extra };
    if ((action === 'accept' || action === 'redo') && pending) body.ref = latest.id;
    if (action === 'comment') { const take = shownTake(ctx, s); if (take) body.ref = take.id; }
    if (ctx.busy) return;
    ctx.busy = true;
    node.querySelectorAll('button').forEach(b => { b.disabled = true; });
    try {
      await api(ctx, `/things/${encodeURIComponent(t.id)}/steps/${encodeURIComponent(s.id)}`, body);
      if (action !== 'comment') resetStep(ctx);
      await load(node);
      const fresh = findThing(ctx, t.id);
      if (fresh && ['accept', 'redo', 'skip'].includes(action)) {
        ctx.step = null;
        const next = nextWaiting(ctx, t.id);
        ctx.done = { text: doneText || 'Сделано.', next: next && { id: next.id, name: next.name } };
      }
      render(node);
    } catch (e) {
      toast(e.message, true);
      // Refused because the step moved on (a new take, a decision elsewhere): show it as it is now.
      if (e.status === 409 || e.status === 404) await load(node); else render(node);
    } finally {
      ctx.busy = false;
    }
  }

  // One request at a time per panel: a double click or a second Enter makes no second thing or release.
  async function thingCall(node, path, body, method) {
    const ctx = ctxs.get(node);
    if (ctx.busy) return null;
    ctx.busy = true;
    node.querySelectorAll('button').forEach(b => { b.disabled = true; });
    try {
      const out = await api(ctx, path, body, method);
      await load(node);
      return out;
    } catch (e) {
      toast(e.message, true);
      if (e.status === 409 || e.status === 404) await load(node); else render(node);
      return null;
    } finally {
      ctx.busy = false;
    }
  }

  function onClick(node, ev) {
    const target = ev.target.closest('[data-act]');
    if (!target || !node.contains(target) || target.tagName === 'INPUT') return;
    const ctx = ctxs.get(node);
    const act = target.dataset.act;
    const id = target.dataset.id;
    ev.preventDefault();
    if (act === 'group') { ctx.group = id; ctx.wide = {}; render(node); return; }
    if (act === 'wide') { ctx.wide = { ...ctx.wide, [id]: true }; render(node); return; }
    if (act === 'release') { ctx.station = 'release'; render(node); return; }
    if (act === 'doc') { window.BBBook.open(ctx.projectId, 'product', target.dataset.path, { line: Number(target.dataset.line) }); return; }
    if (act === 'cards') { ctx.station = 'cards'; ctx.cardQ = ctx.q; ctx.cardKind = ''; render(node); readCards(node); return; }
    if (act === 'card-kind') { ctx.cardKind = id; readCards(node); return; }
    if (act === 'cards-more') { target.disabled = true; readCards(node, true); return; }
    if (act === 'card') { goTo(node, id); return; }
    if (act === 'card-take') { thingCall(node, '/card/take', { name: ctx.cardName }).then(out => { if (out) { openName(ctx, out.thing); render(node); } }); return; }
    if (act === 'dossier') { window.BBTools.openShop(dossierTool(), { project: ctx.projectId, card: ctx.thing }); return; }
    if (act === 'thing') { goTo(node, id, !target.closest('.cv-done-line')); return; }
    if (act === 'back') { const from = ctx.trail.pop(); openName(ctx, from.id); render(node); return; }
    if (act === 'home') {
      if (!ctx.thing && !ctx.cardName) ctx.station = 'list';
      ctx.thing = null; ctx.cardName = null; ctx.trail = []; ctx.done = null;
      render(node);
      const room = scroller(node); // back to the card he left from, not to the top of a long list
      room.scrollTop = ctx.listAt || 0;
      return;
    }
    if (act === 'step') { ctx.step = Number(id); ctx.story = false; ctx.done = null; resetStep(ctx); render(node); return; }
    if (act === 'story') { ctx.story = true; ctx.done = null; resetStep(ctx); render(node); return; }
    if (act === 'idea-open') { ctx.ideaOpen = true; render(node); const a = node.querySelector('[data-form="idea"] textarea'); if (a) a.focus(); return; }
    if (act === 'idea-cancel') { ctx.ideaOpen = false; render(node); return; }
    if (act === 'take') { ctx.take = Number(id); render(node); return; }
    if (act === 'add') { ctx.adding = !ctx.adding; render(node); if (ctx.adding) { const f = node.querySelector('[data-form="add"] [name="name"]'); if (f) f.focus(); } return; }
    if (act === 'add-cancel') { ctx.adding = false; render(node); return; }
    if (act === 'path') { if (ctx.openPath) ctx.openPath(); return; }
    if (act === 'files') { if (ctx.openFiles) ctx.openFiles(typedQ(ctx)); return; }
    if (act === 'sync') { thingCall(node, '/sync', {}); return; }
    if (act === 'file') { openFile(ctx, target.dataset.path); return; }
    if (act === 'redo-open') { ctx.redoOpen = !ctx.redoOpen; render(node); const a = node.querySelector('[data-input="redo"]'); if (a) a.focus(); return; }
    if (act === 'redo-kind') { ctx.redoKind = ctx.redoKind === id ? '' : id; render(node); return; }
    if (act === 'redo-send') {
      const text = (ctx.redoText || '').trim();
      if (!text) { const a = node.querySelector('[data-input="redo"]'); if (a) a.focus(); toast('Напишите, что исправить', true); return; }
      move(node, 'redo', { text: ctx.redoKind ? `${ctx.redoKind}: ${text}` : text }, 'Вернули на переделку.');
      return;
    }
    if (act === 'accept') { move(node, 'accept', {}, 'Принято.'); return; }
    if (act === 'start') { move(node, 'start'); return; }
    if (act === 'skip') { move(node, 'skip', {}, 'Шаг отмечен ненужным.'); return; }
    if (act === 'reopen') { move(node, 'reopen'); return; }
    if (act === 'give') { giveFiles(node); return; }
    if (act === 'submit-open') { ctx.submitOpen = true; render(node); const a = node.querySelector('[data-form="submit"] textarea'); if (a) a.focus(); return; }
    if (act === 'submit-cancel') { ctx.submitOpen = false; render(node); return; }
    if (act === 'agent') {
      const t = findThing(ctx, ctx.thing);
      const s = t.steps[ctx.step == null ? t.current : ctx.step];
      const host = node.querySelector('.cv-agent-host');
      window.BBRuns.assign(host, { projectId: ctx.projectId, kind: 'free', title: `${t.name} · ${s.title}`,
        note: `Конвейер проекта: вещь «${t.name}» (${t.id}, вид «${t.kind_title}»), шаг «${s.title}» (${s.id}). `
          + `Сначала прочитай карточку вещи: thing_card("${t.id}"). `
          + 'Сделай этот шаг и сдай результат инструментом conveyor_step (action submit): что сделано и какие файлы смотреть.'
          + (s.look ? ` Как владелец будет смотреть: ${s.look}` : '') });
      return;
    }
    if (act === 'recheck') {
      thingCall(node, `/things/${encodeURIComponent(ctx.thing)}/recheck`, { mode: id });
      return;
    }
    if (act === 'remove') {
      const t = findThing(ctx, ctx.thing);
      if (!t || !window.confirm(`Убрать вещь «${t.name}» из проекта? Её история останется в журнале.`)) return;
      thingCall(node, `/things/${encodeURIComponent(t.id)}`, undefined, 'DELETE').then(out => { if (out) { ctx.thing = null; render(node); } });
    }
  }

  function onChange(node, ev) {
    const ctx = ctxs.get(node);
    const target = ev.target;
    if (target.dataset.input === 'kind') { ctx.kind = target.value; render(node); return; }
    if (target.dataset.act === 'temp') {
      thingCall(node, `/things/${encodeURIComponent(ctx.thing)}`, { temp: target.checked }, 'PATCH')
        .then(out => { if (!out) { target.checked = !target.checked; render(node); } });
    }
  }

  function onInput(node, ev) {
    const ctx = ctxs.get(node);
    const target = ev.target;
    if (target.dataset.input === 'q') {
      ctx.q = target.value;
      const at = target.selectionStart;
      render(node);
      const q = node.querySelector('[data-input="q"]');
      if (q) { q.focus(); q.setSelectionRange(at, at); }
      clearTimeout(ctx.alsoWait);
      ctx.alsoWait = setTimeout(() => readAlso(node), 300);
    } else if (target.dataset.input === 'cards-q') {
      ctx.cardQ = target.value;
      clearTimeout(ctx.cardWait);
      ctx.cardWait = setTimeout(() => readCards(node), 200);
    } else if (target.dataset.input === 'redo') {
      ctx.redoText = target.value;
    }
  }

  async function onSubmit(node, ev) {
    const form = ev.target.closest('form[data-form]');
    if (!form) return;
    ev.preventDefault();
    const ctx = ctxs.get(node);
    const kind = form.dataset.form;
    const value = name => (form.elements[name] ? form.elements[name].value : '').trim();
    if (kind === 'add') {
      const uses = form.elements.uses ? [...form.elements.uses.selectedOptions].map(o => o.value) : [];
      ctx.addKind = value('kind');
      const out = await thingCall(node, '/things', { kind: value('kind'), name: value('name'), uses, temp: form.elements.temp.checked,
        idea: value('idea') });
      if (out) { ctx.adding = false; render(node); }
    } else if (kind === 'release') {
      const out = await thingCall(node, '/releases', { version: value('version'), text: value('text') });
      if (out) toast(`Выпуск ${out.event.target} собран.`);
    } else if (kind === 'idea') {
      const out = await thingCall(node, `/things/${encodeURIComponent(ctx.thing)}`, { idea: value('idea') }, 'PATCH');
      if (out) { ctx.ideaOpen = false; render(node); }
    } else if (kind === 'rename') {
      await thingCall(node, `/things/${encodeURIComponent(ctx.thing)}`, { name: value('name') }, 'PATCH');
    } else if (kind === 'comment') {
      await move(node, 'comment', { text: value('text') });
    } else if (kind === 'submit') {
      const files = value('files').split(/\r?\n/).map(x => x.trim()).filter(Boolean);
      await move(node, 'submit', { text: value('text'), files, ai: false });
    }
  }

  function panel({ projectId, projectName, sources, openFiles, openPath, paintTab } = {}) {
    const node = document.createElement('div');
    node.className = 'cv';
    ctxs.set(node, { projectId, projectName, sources, openFiles, openPath, paintTab, data: null, error: null,
      station: 'list', thing: null, cardName: null, card: null, trail: [], free: null, cardQ: '', cardKind: '', step: null, story: null, ideaOpen: false, group: '', kind: '', wide: {}, listAt: 0, q: '', adding: false, addKind: '', done: null,
      take: null, redoOpen: false, redoText: '', redoKind: '', submitOpen: false, reading: null, readAt: -FRESH });
    node.addEventListener('click', ev => onClick(node, ev));
    // A fold the owner opened stays open when the page is drawn again after his move.
    node.addEventListener('toggle', ev => {
      const ctx = ctxs.get(node);
      if (ev.target.matches('.cv-src')) ctx.srcOpen = ev.target.open;
      if (ev.target.matches('.cv-tp-side')) ctx.sideOpen = ev.target.open;
    }, true);
    node.addEventListener('change', ev => onChange(node, ev));
    node.addEventListener('input', ev => onInput(node, ev));
    node.addEventListener('submit', ev => onSubmit(node, ev));
    // A cover that does not load (the file went away) leaves the letter of the kind beneath it.
    node.addEventListener('error', ev => { if (ev.target.classList && ev.target.classList.contains('cv-cover')) ev.target.remove(); }, true);
    // A full-height figure is known by its head and a sheet by its title: both are at the top. A square picture of a thing keeps its middle.
    node.addEventListener('load', ev => { const img = ev.target; if (!img.classList || !img.classList.contains('cv-cover')) return;
      const wide = img.naturalWidth / img.naturalHeight; img.classList.toggle('from-top', wide < .87 || wide > 1.3); }, true);
    render(node);
    return node;
  }

  // Opens the conveyor (and, when given, one thing at one step) and reads it afresh.
  async function open(node, { thing, step } = {}) {
    const ctx = ctxs.get(node);
    if (!ctx) return;
    if (thing) { ctx.thing = thing; ctx.cardName = null; ctx.trail = []; ctx.step = null; ctx.story = step ? false : null; ctx.ideaOpen = false; ctx.done = null; resetStep(ctx); }
    if (thing) render(node);
    await opened(node);
    if (thing && step) {
      const t = findThing(ctx, thing);
      const ix = t ? t.steps.findIndex(s => s.id === step) : -1;
      ctx.step = ix >= 0 ? ix : null;
      render(node);
    }
  }

  // The project page is drawn again when its registers arrive: the panel stays the same (the open thing, the
  // filter and drafts are kept), only its links to the new page are replaced.
  function rebind(node, options = {}) {
    const ctx = ctxs.get(node);
    if (ctx) Object.assign(ctx, options);
    return node;
  }

  // A package was saved from here or from any other section: the panel on the screen reads its things again.
  window.addEventListener('bb-package-saved', ev => document.querySelectorAll('.cv').forEach(node => {
    const ctx = ctxs.get(node);
    if (ctx && ctx.projectId === ev.detail.projectId && ctx.data) load(node);
  }));

  window.BBConveyor = { panel, open, rebind };
})();
