// The tools of a project and the «Подключить» button: what the wizard put together becomes usable (V-149).
// One request connects one tool, so each row shows its own answer as it comes. Nothing changes before the
// button is pressed, and every row says what will change. No HTML from data: text only through textContent.
(function () {
  'use strict';

  const { plural } = window.BBWords;
  const { el, api } = window.BBWizard.ui;
  const GROUPS = [['need', 'Нужно проекту', ''], ['handy', 'Пригодится', 'отметьте, что взять'],
    ['earlier', 'Подключено раньше', 'сейчас проекту не нужно']];
  const DOING = { connect: 'подключаю…', check: 'проверяю…', disconnect: 'отключаю…' };
  const tools = n => `${n} ${plural(n, 'инструмент', 'инструмента', 'инструментов')}`;
  const words = list => list.filter(Boolean).join(', ');
  const outside = (href, text) => (/^https?:\/\//.test(href || '')
    ? el('a', { href, target: '_blank', rel: 'noopener noreferrer' }, text) : null);

  // Pages whose tools are being changed, by project. Leaving such a page stops nothing: coming back shows how far it
  // has got, or what came of it.
  const running = new Map();

  // opts: { projectId, name, saved, offer, isCurrent, onClose(), onWizard() }
  function Kit(host, opts) {
    const base = `/api/connected/${encodeURIComponent(opts.projectId)}/kit`;
    const isCurrent = () => !opts.isCurrent || opts.isCurrent();
    let data = null;
    let loading = false; // the list is read again: nothing is pressed meanwhile
    let work = null; // { act, queue: [refs], at, done, ok, stop } while something is being changed
    let said = ''; // the last result, by the button
    let asking = false; // «Отключить всё?» is on the screen
    const picked = new Map(); // ref -> ticked by the owner on this page
    const failed = new Map(); // ref -> why the last press did not work
    const stays = new Map(); // ref -> what was left behind when it was disconnected
    const open = new Set(); // rows with their details shown

    const key = (name, cls, on, ...children) => el('button', { type: 'button', class: cls, 'data-key': name, on: { click: on } }, ...children);
    const link = (name, text, on, label) => {
      const b = key(name, 'link wz-link', on, text);
      b.disabled = locked();
      if (label) b.setAttribute('aria-label', label);
      return b;
    };
    const locked = () => !!work || loading;
    const bySite = i => i.how === 'site';
    const can = i => !i.on && !i.problem && !bySite(i);
    const isPicked = i => can(i) && (picked.has(i.ref) ? picked.get(i.ref) : i.ticked);
    const chosen = () => data.items.filter(isPicked);

    async function load(fresh) {
      loading = true;
      if (data) draw();
      const waiting = setTimeout(() => {
        if (!data && isCurrent()) host.replaceChildren(el('p', { class: 'wz-lead', role: 'status' }, 'Смотрю, какие инструменты нужны проекту…'));
      }, 400);
      try {
        const got = await api(`${base}${fresh ? '?fresh=true' : ''}`);
        if (!isCurrent()) return;
        loading = false;
        data = got;
        if (opts.offer && !data.items.some(i => can(i) || bySite(i))) { opts.onClose(); return; }
        draw();
      } catch (e) {
        if (!isCurrent()) return;
        loading = false;
        if (data) { said = e.message; draw(); return; }
        host.replaceChildren(el('p', { class: 'cx-warn', role: 'alert' }, e.message),
          el('button', { class: 'secondary', type: 'button', on: { click: opts.onClose } }, 'Открыть проект'));
      } finally { clearTimeout(waiting); }
    }

    // ------------------------------------------------------------ changes, one tool at a time

    function put(item, ref) {
      const at = data.items.findIndex(i => i.ref === ref);
      if (at < 0) return;
      if (item) data.items[at] = item; else data.items.splice(at, 1);
    }

    async function run(act, refs) {
      if (locked() || !refs.length) return;
      running.set(opts.projectId, page);
      work = { act, queue: [...refs], at: null, done: 0, all: refs.length, ok: 0, silent: 0, stop: false };
      said = '';
      asking = false;
      while (work.queue.length && !work.stop) {
        const ref = work.at = work.queue.shift();
        failed.delete(ref);
        stays.delete(ref);
        draw();
        try {
          const got = await api(`${base}/${act === 'disconnect' ? 'disconnect' : 'connect'}`, { ref });
          put(got.item, ref);
          if (got.left && got.left.length) stays.set(ref, got.left);
          work.ok += 1;
          if (act !== 'disconnect' && got.item.check && got.item.check.ok === false) work.silent += 1;
        } catch (e) { failed.set(ref, e.message); }
        work.done += 1;
      }
      said = result(work);
      work = null;
      draw();
      document.dispatchEvent(new CustomEvent('bb:kit-done', { detail: { id: opts.projectId, said } }));
    }

    function result({ act, done, all, ok, silent }) {
      if (act === 'check') return '';
      const bad = done - ok;
      return [act === 'connect' ? `Подключено: ${ok}` : `Отключено: ${ok}`, silent ? `не отвечают: ${silent}` : '',
        bad ? `не вышло: ${bad}, причина рядом с инструментом` : '', all > done ? `остановлено, осталось: ${all - done}` : ''].filter(Boolean).join(', ') + '.';
    }

    // ------------------------------------------------------------ one tool

    const AT = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });

    function state(item) {
      const busy = work && work.at === item.ref;
      if (busy) return ['busy', DOING[work.act]];
      if (work && work.queue.includes(item.ref)) return ['wait', 'ждёт очереди'];
      if (failed.has(item.ref)) return ['bad', failed.get(item.ref)];
      if (!item.on) return ['', item.problem && !bySite(item) ? item.problem : ''];
      const check = item.check || {};
      return [check.ok === true ? 'ok' : check.ok === false ? 'bad' : 'on', check.said || 'подключён'];
    }

    function details(item) {
      const lines = [item.about ? ['Что это', item.about] : null, ...(item.does || []).slice(2).map(t => ['', t]),
        item.runs ? ['Что будет запускаться', item.runs] : null, item.warning ? ['Обратите внимание', item.warning] : null,
        item.license && item.license !== 'none' ? ['Лицензия', item.license] : null,
        (item.scripts || []).length ? ['Программы внутри навыков, их может запустить агент', item.scripts.join(', ')] : null].filter(Boolean);
      const site = bySite(item) ? null : outside(item.site, 'Страница инструмента');
      if (!lines.length && !site) return null;
      const box = el('details', { class: 'kt-more', open: open.has(item.ref) }, el('summary', { 'data-key': `more:${item.ref}` }, 'Подробнее'),
        ...lines.map(([name, text]) => el('p', { class: 'wz-note' }, name ? el('b', {}, `${name}: `) : null, text)), site ? el('p', { class: 'wz-note' }, site) : null);
      box.addEventListener('toggle', () => { if (box.open) open.add(item.ref); else open.delete(item.ref); });
      return box;
    }

    function row(item) {
      const [look, text] = state(item);
      const need = (item.for || []).join(', ');
      const fact = [words([need ? item.tool : '', item.kind_title, item.leaves ? 'запросы уходят в интернет' : '']), item.why].filter(Boolean).join(': ');
      const does = item.on ? '' : bySite(item) ? 'ставится своим установщиком' : (item.does || []).slice(0, 2).join(', ');
      let mark;
      if (can(item)) {
        mark = el('input', { type: 'checkbox', 'data-key': `pick:${item.ref}`, id: `kt-${item.ref}`, disabled: locked() });
        mark.checked = isPicked(item);
        mark.addEventListener('change', () => { picked.set(item.ref, mark.checked); host.querySelector('.kt-foot').replaceWith(foot()); });
      } else mark = el('i', { class: 'kt-dot', 'aria-hidden': 'true' });
      const notes = [...(item.on ? item.notes || [] : []), ...(stays.get(item.ref) || []),
        item.lost && !item.on && !failed.has(item.ref) ? 'Был подключён, но его настройку убрали. Можно подключить снова.' : null].filter(Boolean);
      return el('li', { class: `kt-row${item.on ? ' is-on' : ''}`, 'data-look': look || null, 'data-ref': item.ref },
        mark,
        el('div', { class: 'kt-body' },
          el(can(item) ? 'label' : 'span', { class: 'kt-name', for: can(item) ? `kt-${item.ref}` : null }, need || item.tool),
          fact ? el('p', { class: 'kt-fact' }, fact) : null,
          !item.on && (item.others || []).length ? el('p', { class: 'kt-fact' }, `Замены: ${item.others.join(', ')}`) : null,
          !item.on && item.unfit ? el('p', { class: 'kt-fact' }, `Этот компьютер не потянет: ${item.unfit}`) : null, does ? el('p', { class: 'kt-does' }, does) : null,
          text ? el('p', { class: 'kt-state', title: item.on && item.check && item.check.at ? `Проверено ${AT.format(new Date(item.check.at))}` : null }, text) : null,
          ...notes.map(n => el('p', { class: 'wz-note' }, n)),
          details(item)),
        el('div', { class: 'kt-acts' },
          bySite(item) && !item.on ? outside(item.site, 'Открыть сайт') : null,
          item.on ? link(`check:${item.ref}`, 'Проверить', () => run('check', [item.ref]), `Проверить ещё раз: ${item.tool}`) : null,
          item.on || item.lost ? link(`off:${item.ref}`, item.changed ? 'Отключить' : 'Убрать', () => run('disconnect', [item.ref]),
            `${item.changed ? 'Отключить' : 'Убрать из списка'}: ${item.tool}`) : null));
    }

    // ------------------------------------------------------------ the page

    function group([id, title, note]) {
      const items = data.items.filter(i => i.group === id);
      return items.length ? el('section', { class: 'kt-group', 'aria-label': title }, el('h2', {}, title, note ? el('small', {}, note) : null),
        el('ul', { class: 'kt-list' }, ...items.map(row))) : null;
    }

    const look = g => (g.look || []).length ? el('span', { class: 'gap-look' }, ' Поискать: ', ...g.look.flatMap((p, i) => [i ? ', ' : null,
      el('a', { href: p.url, target: '_blank', rel: 'noopener noreferrer' }, p.title)]).filter(Boolean)) : null;

    function gaps() {
      return data.gaps.length ? el('section', { class: 'kt-group', 'aria-label': 'Пока нечем' },
        el('h2', {}, 'Пока нечем', el('small', {}, 'готового не нашлось')),
        el('ul', { class: 'kt-gaps' }, ...data.gaps.map(g => el('li', {}, g.need, g.declined ? ` — от «${g.declined}» вы отказались.` : '.', look(g))))) : null;
    }

    function foot() {
      const n = chosen().length;
      const on = data.items.filter(i => i.on);
      const again = data.items.some(i => bySite(i) || i.problem) || data.gaps.length;
      const parts = [];
      if (work) {
        const item = data.items.find(i => i.ref === work.at);
        const doing = work.act === 'check' ? 'Проверяю' : `${work.act === 'connect' ? 'Подключаю' : 'Отключаю'} ${work.done + 1} из ${work.all}`;
        parts.push(el('p', { class: 'kt-said', role: 'status' }, `${doing}: ${item ? item.tool : ''}. `,
          work.act === 'connect' && item && item.how === 'install' ? el('small', {}, 'Первый запуск бывает долгим: программа скачивается.') : null));
        if (work.queue.length) parts.push(key('stop', 'secondary', () => { work.stop = true; work.queue = []; draw(); }, 'Остановить'));
        parts.push(key('close', 'secondary', opts.onClose, 'Открыть проект'));
      } else if (loading) {
        parts.push(el('p', { class: 'kt-said', role: 'status' }, 'Смотрю, что есть на компьютере…'), key('close', 'secondary', opts.onClose, 'Открыть проект'));
      } else {
        const done = !n && on.length;
        if (n) parts.push(key('go', 'primary wz-go', () => run('connect', chosen().map(i => i.ref)), `Подключить ${tools(n)}`));
        parts.push(key('close', done ? 'primary wz-go' : 'secondary wz-go', opts.onClose, 'Открыть проект'));
        if (said) parts.push(el('p', { class: 'kt-said', role: 'status' }, said));
        if (asking) {
          parts.push(el('span', { class: 'kt-ask' }, 'Отключить всё, что подключено?', key('all-yes', 'secondary', () => run('disconnect', on.map(i => i.ref)), 'Да, отключить'),
            key('all-no', 'secondary', () => { asking = false; draw(); }, 'Нет')));
        } else {
          parts.push(el('span', { class: 'kt-rare' }, again ? link('again', 'Посмотреть компьютер заново', () => { said = ''; load(true); }) : null,
            opts.onWizard ? link('wizard', 'Изменить, что есть в проекте', opts.onWizard) : null,
            on.length > 1 ? link('all', 'Отключить всё', () => { asking = true; draw(); }) : null));
        }
      }
      return el('footer', { class: 'kt-foot' }, ...parts);
    }

    function draw() {
      if (!isCurrent()) return;
      if (!work) running.delete(opts.projectId); // the result has been seen
      const at = document.activeElement;
      const name = at && host.contains(at) ? at.dataset.key : null;
      const lead = !data.items.length && !data.gaps.length ? 'Инструменты ещё не подобраны: отметьте, что есть в проекте.'
        : `Отметьте, что подключить. Файлы проекта не меняются, всё можно отключить обратно.${data.agents ? ` Агенты проекта: ${data.agents}.` : ''}`;
      host.replaceChildren(el('div', { class: 'wz kt' },
        el('header', { class: 'wz-head' }, el('h1', {}, `Инструменты проекта${opts.name ? ` «${opts.name}»` : ''}`),
          el('p', { class: 'wz-lead' }, opts.saved ? `${opts.saved} ` : '', lead)),
        ...GROUPS.map(group), gaps(), foot()));
      if (!name) return;
      const again = [...host.querySelectorAll('[data-key]')].find(n => n.dataset.key === name && !n.disabled);
      // a pressed link that is gone leaves the keyboard at the row's buttons or at the end of the page
      (again || host.querySelector('.kt-foot button'))?.focus({ preventScroll: true });
    }

    const page = { load, busy: () => !!work, show(where, how) { host = where; opts = { ...how, offer: false }; draw(); } };
    return page;
  }

  window.BBKit = {
    open(host, opts) {
      const page = running.get(opts.projectId);
      if (page) page.show(host, opts); else Kit(host, opts).load();
    },
    busy: id => running.has(id) && running.get(id).busy(),
  };
})();
