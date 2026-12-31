// Project wizard: one page. The owner writes a phrase or ticks cards; tools and the route are put
// together beside them at once. The same page creates a new project, rebuilds the route of a connected
// one (what was found in its files, where it is now) and configures its kit.
// No HTML from data: text only through textContent.
(function () {
  'use strict';

  const { plural } = window.BBWords;
  const SIZES = [[1, 'Проба', 'самый короткий путь: проверить мысль'], [2, 'Для себя', 'довести до работающей вещи'],
    [3, 'Для людей', 'полный путь: выпуск, поддержка, приёмка']];
  const TYPING = 250; // ms after the last letter before the phrase is read

  const el = globalThis.BBControls.shell;

  // A button that keeps the focus when the page is drawn again: `key` names it.
  const press = (key, cls, on, ...children) => el.action({ class: cls, 'data-key': key, on: { click: on } }, ...children);
  const link = (key, text, on, label) => {
    const b = press(key, 'link wz-link', on, text);
    if (label) b.setAttribute('aria-label', label);
    return b;
  };

  async function api(path, body) {
    const res = await fetch(path, body === undefined ? {} : {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : (res.statusText || 'Ошибка'));
    return data;
  }

  const toast = globalThis.BBControls.toastFor(5000);

  // A long path keeps its start and its file name: "src/app/…/routes.py"; the full one is in the title.
  function shortPath(path, max) {
    const limit = max || 44;
    if (path.length <= limit) return path;
    const cut = path.lastIndexOf('/');
    const tail = cut >= 0 ? path.slice(cut) : path;
    if (tail.length >= limit - 6) return '…' + tail.slice(-(limit - 1));
    return path.slice(0, limit - tail.length - 1) + '…' + tail;
  }

  // «Стратегия» inside a sentence; names in Latin letters and «3D-печать» stay as they are.
  const lower = t => (/^[А-ЯЁ]([а-яё]|\s|$)/.test(t || '') ? t[0].toLowerCase() + t.slice(1) : t || '');
  const idsOf = a => (!a ? [] : a.option ? [a.option] : a.options || []);

  // opts: { mode: 'new' | 'existing', projectId, name, keepRoute, isCurrent, onDone(result), onClose() }
  function Wizard(host, opts) {
    const existing = opts.mode === 'existing';
    const keepRoute = existing && !!opts.keepRoute;
    const isCurrent = opts.isCurrent || (() => true);
    const base = existing ? `/api/connected/${encodeURIComponent(opts.projectId)}/wizard` : '/api/wizard';

    let given; // what the owner said himself; the server keeps no state
    let resourceNames = {}; // names entered for the current route templates
    let resourceOpen = {}; // keep each template's disclosure state across redraws
    let read; // the phrase the page on screen was made of
    let route, position, off, take, sections, wide, stage, edited, last;
    let asked = 0; // only the latest request is shown
    let busy = false;
    let place = null; // where the folder picker pointed; the project's own folder is named after it
    let dom = null;

    function reset(initial) {
      const from = initial || {};
      given = from.answers || {};
      resourceNames = {};
      resourceOpen = {};
      read = from.phrase || '';
      route = { size: null, cut: [], own: [], ...(from.route || {}) };
      position = from.position || null;
      off = new Set(from.off || []);
      take = new Set(from.take || []);
      sections = new Map(Object.entries(from.kit || {}));
      wide = new Set(); // groups shown with their rare options
      stage = null; // the stage whose things to do are open
      edited = false;
      last = null;
      place = null;
      dom = null;
    }

    const phraseNow = () => (dom ? dom.phrase.value : read);

    function payload(opened) {
      const phrase = phraseNow();
      return { answers: given, phrase, before: phrase === read ? null : read, route: { ...route, size: route.size || undefined },
        off: [...off], take: [...take], opened: !!opened,
        ...(existing ? { position, keep_route: keepRoute, edited_answers: edited } : {}) };
    }

    // The page opens with what is known about the computer; then the computer is looked over anew behind it.
    async function open() {
      const waiting = setTimeout(() => {
        if (!last && isCurrent()) host.replaceChildren(el('p', { class: 'wz-lead', role: 'status' }, 'Смотрю, какие инструменты есть на компьютере…'));
      }, 400);
      await go();
      clearTimeout(waiting);
      if (!last || !isCurrent()) return;
      const seen = asked;
      try { await api(`${base}/step`, payload(true)); } catch (e) { return; } // the page stays as it was
      if (seen === asked && isCurrent()) go();
    }

    async function go() {
      if (!isCurrent()) return;
      const mine = ++asked;
      const phrase = phraseNow();
      try {
        const state = await api(`${base}/step`, payload());
        if (mine !== asked || !isCurrent()) return;
        last = state;
        syncResourceNames(state.assembled.resources || []);
        given = state.given;
        read = phrase;
        route = state.route;
        render();
      } catch (e) {
        if (mine !== asked || !isCurrent()) return;
        if (dom) say(e.message, true); else host.replaceChildren(el('p', { class: 'cx-warn' }, e.message));
      }
    }

    // ------------------------------------------------------------ answers

    function answer(qid, value) {
      edited = true;
      given = { ...given, [qid]: value };
      mark(qid, value);
      go();
    }

    // A press is seen at once and the next one counts from it: on a busy computer the tools and the route come seconds later,
    // and a card that waited for them looked dead, while a second card pressed meanwhile took the first one off.
    function mark(qid, value) {
      const q = last.groups.find(g => g.id === qid);
      last.answers = { ...last.answers, [qid]: value };
      if (!q) return;
      const ids = idsOf(value), some = new Set(value.some || []), no = new Set(value.not || []);
      q.own = value.own || null;
      q.options.forEach(o => {
        if (ids.includes(o.id)) o.level = !q.mix ? 'on' : o.id === ids[0] ? 'base' : some.has(o.id) ? 'some' : 'equal';
        else if (!q.layered || no.has(o.id)) o.level = null; // a fact may also be ticked by another card
      });
      render();
    }

    // The picks of a question as they are on screen: the first one is the base.
    function mixOf(qid) {
      const a = last.answers[qid];
      return { ids: idsOf(a).slice(), some: new Set((a && a.some) || []) };
    }
    function setMix(q, ids, some) {
      if (!ids.length) { answer(q.id, { later: true }); return; } // cleared: the phrase does not tick it again
      answer(q.id, ids.length === 1 ? { option: ids[0] } : { options: ids, some: ids.slice(1).filter(i => some.has(i)) });
    }

    function toggle(q, id) {
      if (q.layered) {
        const mine = given[q.id] || {};
        const on = new Set(idsOf(mine));
        const no = new Set(mine.not || []);
        if (q.options.find(o => o.id === id).level) { on.delete(id); no.add(id); } else { on.add(id); no.delete(id); }
        answer(q.id, { options: [...on], not: [...no] });
        return;
      }
      const { ids, some } = mixOf(q.id);
      const at = ids.indexOf(id);
      if (at >= 0) ids.splice(at, 1);
      else if (!q.multi) ids.splice(0, ids.length, id);
      else {
        ids.push(id);
        if (q.mix === 'blend' && ids.length > 1) some.add(id);
      }
      setMix(q, ids, some);
    }

    // The owner removes an agent's question without answering: it is journalled and not asked again.
    async function dismiss(qid) {
      try {
        await api(`${base}/dismiss`, { question_id: qid });
        const { [qid]: gone, ...rest } = given;
        given = rest;
        go();
      } catch (e) { toast(e.message, true); }
    }

    // ------------------------------------------------------------ cards

    function foundNote(o) {
      return (o.found || []).length ? el('span', { class: 'wz-found', title: o.found.join('\n') },
        `найдено: ${o.found.slice(0, 2).map(f => shortPath(f, 34)).join(', ')}`) : null;
    }

    const ROLES = { base: 'основа', equal: 'наравне', some: 'элементы' };

    function card(q, o) {
      const role = o.level && q.mix ? (q.mix === 'parts' && o.level !== 'base' ? 'часть' : ROLES[o.level]) : null;
      const b = press(`${q.id}:${o.id}`, 'wz-card' + (o.level ? ` is-${o.level}` : ''), () => toggle(q, o.id),
        el('span', { class: 'n' }, o.title, role ? el('span', { class: 'wz-role' }, role) : null),
        o.note ? el('span', { class: 'd' }, o.note) : null, foundNote(o));
      b.setAttribute('aria-pressed', String(!!o.level));
      return b;
    }

    // Everything but the base: how much of it there is, and which one is the base after all.
    function mixRows(q) {
      const { ids, some } = mixOf(q.id);
      if (ids.length < 2) return null;
      return el('ul', { class: 'wz-mix' }, ...ids.slice(1).map(id => {
        const title = q.options.find(o => o.id === id).title;
        const levels = q.mix === 'blend' ? el('span', { class: 'wz-seg', role: 'group', 'aria-label': `Сколько: ${lower(title)}` },
          ...[[true, 'элементы'], [false, 'наравне']].map(([part, text]) => {
            const b = press(`${q.id}:${id}:${text}`, '', () => { if (part) some.add(id); else some.delete(id); setMix(q, ids, some); }, text);
            b.setAttribute('aria-pressed', String(some.has(id) === part));
            return b;
          })) : null;
        return el('li', {}, el('span', { class: 't' }, title), levels, link(`${q.id}:${id}:base`, 'сделать основой', () => {
          const old = ids[0];
          const level = some.has(id);
          some.delete(id);
          if (level) some.add(old);
          setMix(q, [id, old, ...ids.slice(1).filter(i => i !== id)], some);
        }, `Сделать основой: ${title}`));
      }));
    }

    function guessLine(q) {
      const g = last.guess;
      if (!g || g.question !== q.id) return null;
      const items = g.offers.map((o, i) => link(`guess:${i}`, o.title, () => answer(q.id, o.answer)));
      return el('p', { class: 'wz-like' }, 'По отмеченному похоже на: ',
        ...items.flatMap((b, i) => [i ? (i === items.length - 1 ? ' или ' : ', ') : '', b]));
    }

    function factCard(q, o) {
      const why = [o.adds.map(lower).join(', '), o.note].filter(Boolean).join('; ') || (o.helps ? 'подскажет, какой это проект' : '');
      const b = press(`${q.id}:${o.id}`, 'wz-fact', () => toggle(q, o.id), el('i', { 'aria-hidden': 'true' }),
        el('span', { class: 'n' }, o.title), why ? el('span', { class: 'd' }, why) : null, foundNote(o));
      b.setAttribute('aria-pressed', String(!!o.level));
      if (o.from) b.title = `Вместе с карточкой «${o.from}»`;
      return b;
    }

    function group(q) {
      const head = [el('h3', {}, q.text), q.why ? el('p', { class: 'wz-why' }, q.why) : null];
      if (!q.layered) {
        return el('section', { class: 'wz-group', 'aria-label': q.text }, ...head,
          el('div', { class: 'wz-cards' }, ...q.options.map(o => card(q, o))), guessLine(q), mixRows(q), ownRow(q));
      }
      const rare = q.options.filter(o => o.more && !wide.has(q.id));
      return el('section', { class: 'wz-group', 'aria-label': q.text }, ...head,
        el('div', { class: 'wz-cards' }, ...q.options.filter(o => !rare.includes(o)).map(o => factCard(q, o))),
        rare.length ? link(`${q.id}:more`, `Показать ещё ${rare.length}`, () => { wide.add(q.id); render(); }) : null, ownRow(q));
    }

    // An answer in the owner's own words, given in an earlier pass or to an agent.
    function ownRow(q) {
      return q.own ? el('p', { class: 'wz-own' }, `Вашими словами: ${q.own} `,
        link(`${q.id}:own`, 'убрать', () => answer(q.id, { later: true }), `Убрать свой ответ: ${q.text}`)) : null;
    }

    function chips(q) {
      return el('div', { class: 'wz-chips', role: 'group', 'aria-label': q.text }, ...q.options.map(o => {
        const b = press(`${q.id}:${o.id}`, 'wz-chip', () => toggle(q, o.id), o.title,
          o.here ? el('span', { class: 'wz-here' }, 'есть на компьютере') : null);
        b.setAttribute('aria-pressed', String(!!o.level));
        if ((o.found || []).length) b.title = `Найдено в проекте:\n${o.found.join('\n')}`;
        return b;
      }));
    }

    function details(list) {
      if (!list.length) return null;
      return el('section', { class: 'wz-group', 'aria-label': 'Уточнения' }, el('h3', {}, 'Уточнения'),
        el('p', { class: 'wz-why' }, 'Можно пропустить. С ними инструменты подберутся точнее.'),
        ...list.map(q => el('div', { class: 'wz-row' }, el('span', { class: 't', title: q.why }, q.text), chips(q), ownRow(q))));
    }

    function agentGroup(q) {
      const words = el('input', { type: 'text', maxlength: '500', 'data-key': `${q.id}:words`, placeholder: 'Своими словами, затем Enter',
        'aria-label': `Свой ответ: ${q.text}` });
      words.addEventListener('keydown', ev => { if (ev.key === 'Enter' && words.value.trim()) answer(q.id, { own: words.value.trim() }); });
      return el('section', { class: 'wz-group', 'aria-label': q.text },
        el('span', { class: 'wz-agent' }, `Вопрос от агента${q.agent ? ` ${q.agent}` : ''}`), el('h3', {}, q.text),
        q.why ? el('p', { class: 'wz-why' }, q.why) : null, chips(q),
        el('div', { class: 'wz-words' }, q.own ? null : words,
          existing ? link(`${q.id}:dismiss`, 'Отклонить вопрос', () => dismiss(q.id)) : null), ownRow(q));
    }

    // ------------------------------------------------------------ tools

    function toolRow(item) {
      const facts = [item.for.length ? item.tool : '', item.kind_title];
      if (item.license && item.how !== 'connect') facts.push(item.license);
      if (item.data_leaves_machine && item.data_leaves_machine !== 'no') facts.push('запросы уходят в интернет');
      const main = item.for.length ? item.for.join(', ') : item.tool;
      const words = [facts.filter(Boolean).join(', '), item.why].filter(Boolean).join(': ');
      return el('span', { title: item.about || null }, main, words ? el('span', { class: 'w' }, ` — ${words}`) : null,
        (item.others || []).length ? el('span', { class: 'w' }, `; замены: ${item.others.join(', ')}`) : null,
        item.unfit ? el('span', { class: 'w' }, `; этот компьютер не потянет: ${item.unfit}`) : null,
        item.connected ? el('span', { class: 'wz-here' }, ' ✓ подключено') : null);
    }

    const look = g => (g.look || []).length ? el('span', { class: 'gap-look' }, ' — поискать: ', ...g.look.flatMap((p, i) => [i ? ', ' : null,
      el('a', { href: p.url, target: '_blank', rel: 'noopener noreferrer' }, p.title)]).filter(Boolean)) : null;

    function shelf(cls, title, note, rows) {
      return rows.length ? el('div', { class: `wz-shelf is-${cls}` }, el('h4', {}, title, ' ', el('small', {}, note)), el('ul', {}, ...rows)) : null;
    }

    function tools() {
      const s = last.assembled.shelves;
      const handy = s.handy.map(item => {
        const box = el.check({ 'data-key': `take:${item.ref}` });
        box.checked = take.has(item.ref);
        box.addEventListener('change', () => { if (box.checked) take.add(item.ref); else take.delete(item.ref); });
        return el('li', {}, el('label', {}, box, toolRow(item)));
      });
      const all = [shelf('now', 'Нужно и уже есть', 'на этом компьютере', s.connect.map(i => el('li', {}, toolRow(i)))),
        shelf('get', 'Нужно поставить', '', s.get.map(i => el('li', {}, toolRow(i)))),
        shelf('may', 'Пригодится', 'отметьте, что взять', handy),
        shelf('none', 'Пока нечем', 'готового не нашлось', s.gaps.map(g => el('li', {}, g.need,
          g.declined ? el('span', { class: 'w' }, ` — от «${g.declined}» вы отказались`) : null, look(g))))].filter(Boolean);
      const parts = last.groups.find(g => g.mix === 'parts');
      dom.tools.replaceChildren(...(all.length ? all : [el('p', { class: 'wz-empty' },
        parts && parts.options.some(o => o.level) ? 'Отметьте вид или что будет в проекте: инструменты появятся здесь.'
          : 'Появятся, как только отметите, что делаете.')]));
    }

    // ------------------------------------------------------------ route

    const BASES = { files: 'по файлам', owner_word: 'с ваших слов', inferred: 'следов в файлах нет, но дальше работа видна' };

    function stageRow(s, only) {
      const open = stage === s.id;
      const extra = s.todo.filter(t => t.from).length;
      const name = press(`stage:${s.id}`, 'name', () => { stage = open ? null : s.id; drawRoute(); }, s.title);
      name.setAttribute('aria-expanded', String(open));
      const cut = only ? null : press(`cut:${s.id}`, 'x', () => { route = { ...route, cut: [...route.cut, s.id] }; go(); }, 'убрать');
      if (cut) cut.setAttribute('aria-label', `Убрать этап: ${s.title}`);
      const notes = [s.was ? `вместо «${s.was}»: ${lower(s.from)}` : s.from === 'ваш этап' ? s.from : s.from ? `из ответа: ${lower(s.from)}` : '',
        extra && !open ? `+${extra} ${plural(extra, 'дело', 'дела', 'дел')} из ваших ответов` : ''].filter(Boolean).join(' · ');
      return el('li', { class: ['st', s.side ? 'side' : '', s.terminal ? 'end' : '', s.place === 'here' ? 'here' : '', s.place === 'before' ? 'before' : '']
        .filter(Boolean).join(' ') }, el('span', { class: 'dot', 'aria-hidden': 'true' }),
      el('div', { class: 'head' }, name, cut),
      s.place === 'here' ? el('div', { class: 'now' }, `вы здесь, ${BASES[s.basis]}`) : s.place === 'before'
        ? el('div', { class: 'plain' }, `пройден: ${BASES[s.basis]}`) : null,
      notes ? el('div', { class: 'from' }, notes) : null,
      open ? (s.todo.length ? el('ul', {}, ...s.todo.map(t => el('li', { class: t.from ? 'new' : '' }, t.text,
        t.from ? el('i', {}, ` — ${lower(t.from)}`) : null))) : el('div', { class: 'plain' }, 'Что сделать, впишете сами.')) : null);
    }

    function drawRoute() {
      keepFocus(() => {
        const { route: stages, cut } = last.assembled;
        dom.count.textContent = stages.length ? `${stages.length} ${plural(stages.length, 'этап', 'этапа', 'этапов')}` : '';
        dom.size.hidden = dom.own.hidden = !stages.length;
        dom.size.replaceChildren(...SIZES.map(([n, text, about]) => {
          const b = press(`size:${n}`, '', () => { route = { ...route, size: n }; go(); }, text);
          b.title = about;
          b.setAttribute('aria-pressed', String(route.size === n));
          return b;
        }));
        dom.line.replaceChildren(...(stages.length ? stages.map(s => stageRow(s, stages.length === 1))
          : [el('li', { class: 'wz-empty' }, 'Появится, как только отметите, что делаете.')]));
        dom.cut.replaceChildren(...cut.map(s => link(`back:${s.id}`, `вернуть «${s.title}»`,
          () => { route = { ...route, cut: route.cut.filter(i => i !== s.id), own: route.own }; go(); })));
        drawPosition(stages);
      });
    }

    // Where a connected project is: BuildBible looked at the files and offers a stage; the owner confirms or picks.
    function drawPosition(stages) {
      if (!dom.position) return;
      const p = last.position_card;
      dom.position.hidden = !p;
      if (!p) return;
      const offered = p.stages.find(s => s.id === p.suggested);
      const now = !last.position_said ? (p.by_files ? 'auto' : 'later') : position === 'auto' ? 'auto' : last.position;
      const pick = el('select', { 'data-key': 'position', 'aria-label': 'Где проект сейчас' },
        p.by_files ? el.option({ value: 'auto' }, `По файлам: ${lower(offered.title)}`) : null,
        el.option({ value: 'later' }, p.by_files ? 'Пока не знаю' : 'Пока не знаю: в файлах следов нет'),
        el('optgroup', { label: 'Я точно знаю этап' }, ...stages.map(s => el.option({ value: s.id }, s.title))));
      pick.value = now;
      pick.addEventListener('change', () => { position = pick.value; go(); });
      const shown = p.stages.find(s => s.id === last.position) || offered;
      dom.position.replaceChildren(el('label', { class: 'wz-where' }, el('span', {}, 'Где проект сейчас'), pick),
        el('p', { class: 'wz-note' }, 'Этапы до него отметятся пройденными. Это не приёмка: каждый вы примете отдельно.'),
        el('details', { class: 'wz-more' }, el('summary', {}, `Что нашлось в файлах для этапа «${shown.title}»`), ...lookedLines(shown)));
    }

    // A few example files and the traces that were not found for the stage.
    function lookedLines(s) {
      if (!s.known) return [el('p', { class: 'wz-note' }, 'По файлам этот этап не определить.')];
      const files = g => g.files.slice(0, 2).map(f => shortPath(f, 40)).join(', ') + (g.files.length > 2 ? ` и ещё ${g.files.length - 2}` : '');
      const missing = s.looked.filter(g => !g.files.length);
      return [...s.looked.filter(g => g.files.length).map(g => el('p', { class: 'wz-note', title: g.files.join('\n') },
        el('b', {}, g.weak ? 'косвенно: ' : 'нашли: '), `${g.label} — ${files(g)}`)),
      missing.length ? el('p', { class: 'wz-note' }, el('b', {}, 'не нашли: '), missing.map(g => g.label).join('; ')) : null].filter(Boolean);
    }

    // ------------------------------------------------------------ sections of the project's page

    function sectionChoices() {
      return last.assembled.kit.map(m => ({
        ...m, on: sections.get(m.id) ?? ((existing && m.existing_default) || (m.on && m.recommended)),
      }));
    }

    function drawSections() {
      dom.sections.replaceChildren(...sectionChoices().map(m => {
        const box = el.check({ 'data-key': `section:${m.id}` });
        box.checked = m.on;
        box.addEventListener('change', () => sections.set(m.id, box.checked));
        return el('label', { class: 'wz-switch' }, box, el('span', { class: 'n' }, m.title), el('span', { class: 'd' }, m.hint));
      }));
    }

    function foundList() {
      const found = last.found || [];
      dom.found.hidden = !found.length;
      if (!found.length) return;
      dom.found.querySelector('summary').textContent = `Найдено в файлах проекта (${found.length})`;
      dom.found.querySelector('ul').replaceChildren(...found.map(c => {
        const ev = c.evidence[0];
        const where = ev ? (ev.line ? `${ev.path}:${ev.line}` : ev.path) : '';
        return el('li', {}, c.title, where ? el('span', { class: 'w', title: c.evidence.map(e => e.path).join('\n') }, ` — ${shortPath(where, 56)}`) : null);
      }));
    }

    // ------------------------------------------------------------ finish

    function finalPayload() {
      const excluded = new Set(off);
      for (const s of sectionChoices()) { if (s.on) excluded.delete(s.id); else excluded.add(s.id); }
      return { ...payload(), configure_kit: true, off: [...excluded],
        ...(existing ? {} : { resources: Object.fromEntries(Object.entries(resourceNames).filter(([, names]) => names.length)) }) };
    }

    // A click on the last button while the phrase is still being read: finish with what is on the page.
    async function finish(send) {
      if (busy || !last || !isCurrent()) return;
      busy = true;
      dom.done.disabled = true;
      dom.fail.hidden = true;
      try { await send(); } catch (e) {
        if (isCurrent() && dom) { dom.fail.hidden = false; dom.fail.textContent = e.message; } // right by the button that was pressed
      } finally {
        busy = false;
        if (dom) dom.done.disabled = false;
      }
    }

    function syncResourceNames(templates) {
      const allowed = new Set(templates.map(item => item.kind));
      for (const kind of Object.keys(resourceNames)) if (!allowed.has(kind)) { delete resourceNames[kind]; delete resourceOpen[kind]; }
      for (const item of templates) if (!Array.isArray(resourceNames[item.kind])) resourceNames[item.kind] = [];
    }

    function drawResourceTemplates() {
      const templates = last.assembled.resources || [];
      const rows = templates.map(item => {
        const names = resourceNames[item.kind] || [];
        const words = plural(names.length, 'имя', 'имени', 'имён');
        const count = el('small', { class: 'wz-resource-count', 'aria-label': names.length + ' ' + words },
          names.length + ' ' + words);
        const summary = el('summary', {}, item.title, count);
        const field = el('textarea', { rows: Math.min(5, Math.max(2, names.length + 1)), maxlength: '3900',
          'aria-label': 'Имена: ' + item.title, placeholder: 'По одному имени в строке. Можно оставить пустым.' },
          names.join('\n'));
        const details = el('details', { class: 'wz-resource-template' }, summary,
          el('p', { class: 'wz-resource-steps' }, 'Этапы: ' + item.steps.map(step => step.title).join(' · ')),
          el('p', { class: 'wz-resource-steps' }, 'Папка в проекте ', el('code', {}, 'resources/' + item.kind + '/')), field);
        details.open = resourceOpen[item.kind] === true;
        details.addEventListener('toggle', () => { resourceOpen[item.kind] = details.open; });
        field.addEventListener('input', () => {
          resourceNames[item.kind] = field.value.split(/\r?\n/).map(name => name.trim()).filter(Boolean);
          const n = resourceNames[item.kind].length;
          const label = n + ' ' + plural(n, 'имя', 'имени', 'имён');
          count.textContent = label;
          count.setAttribute('aria-label', label);
        });
        return details;
      });
      dom.resources.replaceChildren(...(templates.length ? [
        el('h2', {}, 'Шаблоны ресурсов'),
        el('p', { class: 'wz-resource-note' }, 'Можно сразу добавить имена. Для автоматического поиска положите файлы каждого ресурса в отдельную подпапку. Если карточка уже есть, назовите подпапку её ID.'),
        ...rows,
      ] : []));
      dom.resources.hidden = templates.length === 0;
    }
    function create(ev) {
      ev.preventDefault();
      const name = dom.name.value.trim();
      if (!name) { window.BBControls.askFor(dom.name, 'Сначала дайте проекту название'); return; }
      finish(async () => {
        const made = await api(`${base}/create`, { ...finalPayload(), name, folder: dom.folder.value.trim() || null });
        reset();
        host.replaceChildren(); // the cards of the project just made do not greet the next one: a press on them did nothing
        if (opts.onDone) opts.onDone({ ...made, name });
      });
    }

    function agree(ev) {
      ev.preventDefault();
      finish(async () => {
        const done = await api(`${base}/apply`, finalPayload());
        if (!isCurrent()) return;
        if (opts.onDone) opts.onDone(done);
      });
    }

    const failLine = () => el('p', { class: 'cx-warn', role: 'alert', hidden: true });

    function newForm() {
      const name = el('input', { type: 'text', maxlength: '120', required: true, placeholder: 'Например: Метеостанция', 'aria-label': 'Название проекта' });
      const folder = el('input', { id: 'wz-folder', type: 'text', maxlength: '1000', placeholder: 'новая папка в папке с проектами', 'aria-label': 'Папка проекта' });
      // The picker chooses where the project will lie; its own folder is named after the project.
      const placed = () => {
        if (!place) return;
        const sep = place.includes('\\') ? '\\' : '/';
        folder.value = place.replace(/[\\/]+$/, '') + sep + (name.value.trim() || 'Новый проект');
      };
      name.addEventListener('input', placed);
      folder.addEventListener('input', () => { place = null; });
      const browse = window.BBFolderPicker ? el('button', { class: 'secondary', type: 'button', on: { click: async () => {
        const chosen = await window.BBFolderPicker.pick(place || '');
        if (chosen && folder.isConnected) { place = chosen; placed(); }
      } } }, 'Обзор…') : null;
      const done = el('button', { class: 'primary wz-go', type: 'submit' }, 'Создать проект');
      const fail = failLine();
      const resources = el('div', { class: 'wz-resource-templates' });
      return { name, folder, done, fail, resources, form: el('form', { class: 'wz-box wz-form', novalidate: true, on: { submit: create } },
        el('h2', {}, 'Создать'),
        el('label', {}, el('span', {}, 'Название'), name),
        el('div', { class: 'wz-field' }, el('label', { for: 'wz-folder' }, 'Папка'), el('div', { class: 'fp-field' }, folder, browse)),
        el('p', { class: 'wz-note' }, 'BuildBible создаст пустую папку проекта, а свои записи положит рядом.'),
        resources, done, fail, el('button', { class: 'link wz-link', type: 'button',
          on: { click: () => document.querySelector('.nav-item[data-view="connected"]')?.click() } }, 'Проект уже есть — подключить папку')) };
    }

    function oldForm() {
      const done = el('button', { class: 'primary wz-go', type: 'submit' }, keepRoute ? 'Сохранить настройки' : 'Согласовать маршрут');
      const fail = failLine();
      return { done, fail, form: el('form', { class: 'wz-box wz-form', on: { submit: agree } },
        el('p', { class: 'wz-note' }, keepRoute ? 'Маршрут и отметки этапов не изменятся.'
          : 'Прежний маршрут заменится этим. Принятые этапы останутся принятыми.'),
        done, fail, opts.onClose ? el('button', { class: 'secondary', type: 'button', on: { click: opts.onClose } }, 'Отмена') : null) };
    }

    // ------------------------------------------------------------ the page

    function say(text, bad) {
      dom.heard.className = 'wz-heard' + (bad ? ' cx-warn' : '');
      dom.heard.replaceChildren(text);
    }

    function heard() {
      if (!read.trim()) { say(''); return; }
      if (!last.understood) { say('Знакомых слов нет. Фраза останется целью проекта, остальное отметьте карточками.'); return; }
      say('');
      dom.heard.append('Понято так: ', el('b', {}, last.understood), '. Поправить можно карточками.');
    }

    // The right column goes along with the page: a column longer than the window stops when its end is in view.
    function follow(side) {
      let box = side.parentElement;
      while (box && box !== document.body && !/auto|scroll/.test(getComputedStyle(box).overflowY)) box = box.parentElement;
      const place = () => { side.style.top = `${Math.min(16, (box || document.documentElement).clientHeight - side.offsetHeight - 24)}px`; };
      const watch = new ResizeObserver(place);
      watch.observe(side);
      if (box) watch.observe(box);
    }

    // An answer brings the next question under the cards, and in a small window that is below its edge: a press looked as if
    // it did nothing (V-33). The page is not moved from under the mouse, more cards may be pressed: a button says what
    // comes next and leads there.
    const next = existing ? null : el('button', { class: 'secondary wz-next', type: 'button' });
    const nextAt = next && el('div', { class: 'wz-next-at', hidden: true }, next);
    const EDGE = 130; // px: the foot with this button and one line over it; a question that shows less than that is not seen yet
    const heads = () => [...dom.groups.querySelectorAll('.wz-group > h3'), dom.form.querySelector('h2')];
    const below = () => {
      if (!dom || !last || !last.groups.some(g => g.place === 'what' && g.options.some(o => o.level))) return null;
      const head = heads().find(n => n.getBoundingClientRect().top > window.innerHeight - EDGE);
      return head ? head.parentElement : null;
    };
    const edge = next && new IntersectionObserver(() => {
      const to = below();
      nextAt.hidden = !to;
      if (to) next.textContent = `Дальше: ${to === dom.form ? 'название и папка' : to.getAttribute('aria-label')} ↓`;
    }, { rootMargin: `0px 0px -${EDGE}px 0px` });
    function watchNext() {
      if (!edge) return;
      edge.disconnect();
      heads().forEach(n => edge.observe(n));
    }
    if (next) next.addEventListener('click', () => {
      const to = below();
      if (to) to.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    });

    // Drawing replaces buttons: the one in focus gets it back, so the keyboard stays where it was.
    function keepFocus(draw) {
      const at = document.activeElement;
      const key = at && host.contains(at) ? at.dataset.key : null;
      draw();
      if (key && document.activeElement !== at) {
        const again = [...host.querySelectorAll('[data-key]')].find(n => n.dataset.key === key);
        if (again) again.focus({ preventScroll: true });
      }
    }

    function build() {
      const title = !existing ? 'Новый проект' : `${keepRoute ? 'Настройки проекта' : 'Маршрут проекта'}${opts.name ? ` «${opts.name}»` : ''}`;
      const phrase = el('input', { type: 'text', class: 'wz-phrase', maxlength: '400', 'aria-label': 'Проект одной фразой',
        placeholder: `Например: ${last.examples[0] || 'что вы хотите сделать'}` });
      phrase.value = read;
      let timer = null;
      phrase.addEventListener('input', () => { edited = true; clearTimeout(timer); timer = setTimeout(() => go(), TYPING); });
      const own = el('input', { type: 'text', maxlength: '120', placeholder: 'Свой этап', 'aria-label': 'Название своего этапа' });
      const finishBox = existing ? oldForm() : newForm();
      dom = { phrase, heard: el('p', { class: 'wz-heard', role: 'status' }), groups: el('div'), tools: el('div'), ...finishBox,
        sections: el('div'), found: el('details', { class: 'wz-more', hidden: true }, el('summary', {}), el('ul', { class: 'wz-found-list' })),
        count: el('span'), size: el('div', { class: 'wz-seg wz-size', role: 'group', 'aria-label': 'Размер проекта' }),
        line: el('ol', { class: 'wz-line' }), cut: el('div', { class: 'wz-cut' }),
        position: existing && !keepRoute ? el('div', { class: 'wz-position' }) : null,
        own: el('form', { class: 'wz-add', on: { submit: ev => {
          ev.preventDefault();
          const text = own.value.trim();
          if (!text) { window.BBControls.askFor(own, 'Сначала назовите этап'); return; }
          const n = Math.max(0, ...route.own.map(s => Number(s.id.split('_').pop()) || 0)) + 1;
          route = { ...route, own: [...route.own, { id: `own:stage_${n}`, title: text }] };
          own.value = '';
          go();
        } } }, own, el('button', { class: 'secondary', type: 'submit' }, 'Добавить')) };
      const examples = existing || !last.examples.length ? null : el('p', { class: 'wz-examples' }, 'Попробуйте: ',
        ...last.examples.map(t => el('button', { class: 'link wz-link', type: 'button', on: { click: () => { phrase.value = t; edited = true; go(); } } }, t)));
      let side;
      host.replaceChildren(el('div', { class: 'wz' + (existing ? ' wz-existing' : '') },
        el('header', { class: 'wz-head' }, el('h1', {}, title), opts.onClose ? el('button', { class: 'link wz-link', type: 'button',
          on: { click: opts.onClose } }, 'Вернуться к проекту') : null,
        el('p', { class: 'wz-lead' }, keepRoute ? 'Отметьте, что есть в проекте: инструменты подберутся сразу.'
          : 'Напишите, что делаете, или отметьте карточки. Инструменты и маршрут собираются сразу.')),
        el('div', { class: 'wz-cols' },
          el('div', { class: 'wz-main' }, phrase, examples, dom.heard, dom.groups,
            el('details', { class: 'wz-more wz-sections', open: keepRoute }, el('summary', {}, 'Разделы страницы проекта'), dom.sections,
              el('p', { class: 'wz-note' }, 'Меняется только вид страницы. Права и данные проекта остаются.')), dom.found),
          side = el('div', { class: 'wz-side' },
            el('aside', { class: 'wz-box', 'aria-label': 'Инструменты' }, el('h2', {}, 'Инструменты'), dom.tools),
            keepRoute ? null : el('aside', { class: 'wz-box', 'aria-label': 'Маршрут' }, el('h2', {}, 'Маршрут', dom.count),
              dom.size, dom.position, dom.line, dom.cut, dom.own),
            finishBox.form)),
        nextAt));
      follow(side);
    }

    function render() {
      if (!dom || !dom.phrase.isConnected) build();
      keepFocus(() => {
        heard();
        const of = name => last.groups.filter(g => g.place === name);
        dom.groups.replaceChildren(...[...of('what'), ...of('which'), ...of('facts')].map(group),
          ...of('agent').map(agentGroup), ...[details(of('details'))].filter(Boolean));
        tools();
        drawSections();
        if (!existing) drawResourceTemplates();
        foundList();
      });
      if (!keepRoute) drawRoute();
      watchNext();
    }

    return { host, open, start(initial) { reset(initial); return open(); } };
  }

  window.BBWizard = {
    ui: { el, api }, // shared with the page where the tools are connected (kit.js)
    open(host, opts) { const w = Wizard(host, opts || {}); w.start(opts && opts.initial); return w; },
  };

  function start() {
    if (!document.getElementById('view-wizard')) return;
    const fresh = Wizard(document.getElementById('wizard-body'), {
      mode: 'new',
      onDone: made => document.dispatchEvent(new CustomEvent('bb:open-kit', { detail: { id: made.project_id, name: made.name, folder: made.product } })),
    });
    let begun = false;
    document.querySelectorAll('.nav-item[data-view="wizard"]').forEach(n => n.addEventListener('click', () => {
      document.querySelectorAll('.nav-page.active').forEach(b => b.classList.remove('active'));
      if (begun) fresh.open(); else { begun = true; fresh.start(); } // coming back keeps what was filled in
    }));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
