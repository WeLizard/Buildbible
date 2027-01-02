// Who makes what of the future tools. A thing is taken by an open report on GitHub («Беру: …»), so the list is there for
// everybody and nothing of ours runs for it. The Studio reads it through its server (/api/stubs/in-work), the page of future
// tools on the web asks GitHub itself: ``BBInWorkAt.read`` says how. What is taken is said on the card, on the sheet and on
// the board «Сейчас делают»; the buttons lead to the form and to the report, and a person sends everything there.
// A report nobody wrote in for two weeks (``quiet_days``) stays its author's, but the thing may be picked up by others.
(function () {
  'use strict';

  const el = globalThis.BBControls.shell, { plural } = window.BBWords;
  const DAY = 86400000, AGAIN = 60000, SHOWN = 6;
  const CARD = /github\.io\/[\w.-]+\/#([a-z0-9-]+)/i;   // the address of a card on the page of future tools
  const read = globalThis.BBInWorkAt?.read || (async asked => {
    const res = await fetch(`/api/stubs/in-work${asked ? '?asked=true' : ''}`);
    if (!res.ok) throw new Error(String(res.status));
    return res.json();
  });

  let data = { stubs: [] }, rules = null, claims = [], how = 'reading', at = 0, opener = null, left = false, whole = false;

  // ---- what GitHub says ------------------------------------------------------------------------------------

  // A report as GitHub gives it -> a claim, or null when it is about something else. The server does the same (onboarding/in_work.py).
  function claim(issue, known) {
    const prefix = known.prefix.trim(), title = String(issue.title || '');
    if (issue.pull_request || !(title.startsWith(prefix) || (issue.labels || []).some(label => label.name === known.label))) return null;
    return { number: issue.number, title: (title.startsWith(prefix) ? title.slice(prefix.length) : title).trim(), by: issue.user?.login || '', page: issue.html_url,
      since: issue.created_at, heard: issue.updated_at, text: String(issue.body || '').slice(0, 2000) };
  }
  function settle(list) {
    claims = list.map(one => {
      const id = one.text.match(CARD)?.[1]?.toLowerCase(), stub = data.stubs.find(s => s.id === id) || data.stubs.find(s => s.title.toLowerCase() === one.title.toLowerCase());
      const silent = Math.floor((Date.now() - Date.parse(one.heard)) / DAY);
      return { ...one, stub, silent, quiet: silent >= rules.quiet_days };
    }).sort((a, b) => a.quiet - b.quiet || Date.parse(a.since) - Date.parse(b.since));   // who came first has it, unless he is silent
    const same = (a, b) => (a.stub || b.stub ? a.stub === b.stub : a.title.toLowerCase() === b.title.toLowerCase());
    claims = claims.filter(one => !one.quiet || !claims.some(other => !other.quiet && same(one, other)));   // picked up already
  }
  async function ask(asked = false) {
    at = Date.now();
    try {
      const got = await read(asked);
      rules = got.rules; how = got.how;
      if (how === 'ok') settle(got.claims);
    } catch { how = 'silent'; }
    paint();
  }
  const of = stub => claims.find(one => one.stub === stub);

  // ---- words ------------------------------------------------------------------------------------------------

  const day = iso => {
    const date = new Date(iso), year = Date.now() - date > 300 * DAY ? ` ${date.getFullYear()}` : '';
    return `${date.getDate() === 2 ? 'со' : 'с'} ${date.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' })}${year}`;
  };
  const days = n => `${n} ${plural(n, 'день', 'дня', 'дней')}`;
  const state = one => (one.quiet ? `${one.by}: без вестей ${days(one.silent)}` : `Делает ${one.by} ${day(one.since)}`);

  // The form on GitHub with the thing already written in it.
  function form(title, lines) {
    return `${rules.repository}/issues/new?${new URLSearchParams({ template: rules.template, title: rules.prefix + title, what: lines.join('\n') })}`;
  }
  const taking = (stub, was) => form(stub.title, [stub.title, `${rules.future}#${stub.id}`, ...(was ? [`Прежняя заявка: ${was.page}`] : [])]);
  const again = one => (one.stub ? taking(one.stub, one) : form(one.title, [one.title, `Прежняя заявка: ${one.page}`]));
  const out = (style, href, title, label) => el('a', { class: `iw-go ${style}`, href, target: '_blank', rel: 'noopener noreferrer', 'aria-label': label ? `${title}: ${label}` : null, on: { click: () => { left = true; } } }, title);
  const action = (one, name, style = '') => (one.quiet ? out(style, again(one), 'Подхватить', name) : out(style, one.page, 'Написать автору', name));

  // ---- what stands on the page ------------------------------------------------------------------------------
  // Each place is a node with ``data-in-work``; it is filled when the answer comes and again when it changes.

  const FILL = {
    // One line: who makes it. Nothing while it is free.
    line: stub => { const one = of(stub); return one ? [state(one)] : []; },
    // The button of a card.
    act: stub => { const one = of(stub); return [one ? action(one, stub.title) : out('', taking(stub), 'Беру в работу', stub.title)]; },
    // The button of a sheet and what comes of it.
    talk: stub => {
      const one = of(stub), says = words => el('span', { class: 'iw-says' }, words);
      if (!one) return [out('', taking(stub), 'Беру в работу'), says('Откроется заполненная заявка на GitHub. Когда вы её отправите, все увидят, что дело занято.')];
      if (one.quiet) return [el('b', { class: 'iw-state is-quiet' }, state(one)), action(one), out('is-plain', one.page, 'Прежняя заявка'), says('Можно подхватить: откроется новая заявка со ссылкой на прежнюю.')];
      return [el('b', { class: 'iw-state' }, state(one)), action(one), says('Это вы? Закончили или передумали — закройте заявку, и дело снова свободно.')];
    },
    board: () => {
      const own = rules && out('', form('', []), 'Взять своё дело');
      const small = rules && el('div', { class: 'iw-foot iw-first' }, el('p', {}, 'Хотите помочь, но не знаете чем? Есть небольшие дела для первого раза. В каждом написано, что сделать и как проверить.'), out('', rules.first, 'Выбрать дело'));
      const head = n => el('h2', { class: 'iw-head' }, 'Сейчас делают', n ? el('span', { class: 'cx-muted' }, String(n)) : null);
      const button = title => el.action({ class: 'secondary', on: { click: ev => { ev.currentTarget.disabled = true; ask(true); } } }, title);
      if (how === 'reading') return [];
      if (how === 'off') return [head(), el('div', { class: 'iw-foot' }, el('p', {}, 'Вопросы к GitHub выключены вместе с проверкой новой версии.'), button('Узнать, кто что делает')), small];
      if (how === 'silent') return [head(), el('div', { class: 'iw-foot' }, el('p', {}, 'GitHub не ответил, поэтому не видно, кто что делает.'), button('Спросить ещё раз')), small];
      const shown = whole ? claims : claims.slice(0, SHOWN);
      return [head(claims.length), claims.length ? el('ul', { class: 'iw-list' }, shown.map(one => el('li', { class: one.quiet ? 'is-quiet' : '' },
        one.stub && opener ? el.action({ class: 'iw-name', 'aria-label': `Открыть: ${one.stub.title}`, on: { click: () => opener(one.stub.id) } }, one.stub.title) : el('b', { class: 'iw-name' }, one.title || `Заявка ${one.number}`),
        el('span', { class: 'iw-state' }, state(one)), action(one, one.stub ? one.stub.title : one.title)))) : null,
      claims.length > shown.length ? el.action({ class: 'secondary iw-more', on: { click: () => { whole = true; paint(); } } }, `Показать все ${claims.length}`) : null,
      el('div', { class: 'iw-foot' }, el('p', {}, claims.length ? 'Делаете то, чего здесь нет?' : 'Пока никто ничего не взял. Откройте карточку и нажмите «Беру в работу»: остальные увидят, что дело занято. Можно взять и то, чего в списке нет.'), own), small];
    },
  };
  function fill(node) {
    const look = node.dataset.look, stub = data.stubs.find(s => s.id === node.dataset.inWork);
    const known = look === 'board' || (how === 'ok' && stub);
    const inside = known ? FILL[look](stub).filter(Boolean) : [];
    node.hidden = !inside.length;
    node.classList.toggle('is-quiet', !!(known && stub && of(stub)?.quiet));
    node.classList.toggle('is-taken', !!(known && stub && of(stub)));
    if (!node.contains(document.activeElement) || !node.childNodes.length) { node.replaceChildren(...inside); return; }
    const where = [...node.querySelectorAll('a, button')].indexOf(document.activeElement);   // the hand stays where it was
    node.replaceChildren(...inside);
    const now = node.querySelectorAll('a, button');
    now[Math.min(where, now.length - 1)]?.focus({ preventScroll: true });
  }
  const place = (look, id = '', tag = 'div') => { const node = el(tag, { class: `iw iw-${look}`, 'data-in-work': id, 'data-look': look }); fill(node); return node; };
  const paint = (root = document) => root.querySelectorAll('[data-in-work]').forEach(fill);

  // Somebody who went to GitHub comes back to see it here; a page left open for long asks again when it is looked at.
  const inSight = () => [...document.querySelectorAll('[data-in-work]')].some(node => (node.hidden ? node.parentElement : node).checkVisibility());
  function back() {
    if (document.visibilityState !== 'visible' || how === 'reading' || how === 'off' || !inSight()) return;
    if (left || Date.now() - at > AGAIN * 10) { const now = left; left = false; ask(now); }
  }
  document.addEventListener('visibilitychange', back);
  addEventListener('focus', back);

  // ``list`` — the stubs, ``open`` — what opens one of them. To be called when a person opens the section of future tools: here GitHub is asked.
  function begin(list, open) {
    data = list; opener = open || opener;
    if (!at || (how === 'silent' && Date.now() - at > AGAIN)) ask(); else paint();
  }

  window.BBInWork = { begin, claim, of, place, state, taking };
})();
