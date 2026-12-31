// «Где искать» on the page of ready-made tools: a direction, a piece of work, what people do it with and what to
// take instead, then outside places opened on the right words. The map comes from /api/catalog?where=1; the page
// only builds links, it asks nothing from the outside itself. Drawn by catalog.js.
(function () {
  'use strict';
  const el = globalThis.BBControls.shell;
  const STATE = { here: ['есть на компьютере', 'is-ok'], unfit: ['не хватит компьютера', 'is-stop'], declined: ['вы отказались', 'is-quiet'] };
  const st = { topic: '', need: '', words: '' }; // kept while the Studio is open

  const cap = text => text.charAt(0).toUpperCase() + text.slice(1);
  const link = (href, text, cls) => el('a', { class: cls, href, target: '_blank', rel: 'noopener noreferrer' }, text);
  const address = (place, words) => words && place.search ? place.search.replace('{q}', encodeURIComponent(words).replace(/%20/g, '+')) : place.url;

  function mount(host, { data, chip, license, open }) {
    const topicOf = id => data.topics.find(t => t.id === id) || data.topics[0];
    const needOf = topic => topic.needs.find(n => n.id === st.need) || topic.needs[0];

    function choose(topic, need) {
      st.topic = topic;
      st.need = need || topicOf(topic).needs[0].id;
      st.words = needOf(topicOf(topic)).words;
      draw();
    }

    function option(o) {
      const id = o.ref.startsWith('candidate:') ? o.ref.slice(10) : '';
      const [text, look] = STATE[o.state] || [];
      const lic = o.license ? license(o.license) : null;
      return el('li', { class: `wl-tool is-${o.state}` },
        el('span', { class: 'wl-tool-name' }, id && open.has(id) ? el.action({ class: 'wl-open', on: { click: () => open(id) } }, o.title)
          : o.site ? link(o.site, o.title, 'wl-open') : o.title),
        el('span', { class: 'cat-chips' }, text ? chip(o.state === 'unfit' ? o.why : text, look) : null,
          o.vram_unknown ? chip('сколько нужно видеопамяти, автор не назвал', 'is-quiet') : null,
          lic ? chip(lic.short, `is-lic lic-${lic.cls}`, o.license) : null),
        o.about ? el('span', { class: 'wl-about' }, o.about) : null);
    }

    function picker(label, items, value, change) {
      const box = el('select', { 'aria-label': label, on: { change: ev => change(ev.target.value) } }, ...items.map(i => el.option({ value: i.id }, cap(i.title))));
      box.value = value;
      return el('label', { class: 'wl-pick' }, label, box);
    }

    function draw() {
      const topic = topicOf(st.topic), need = needOf(topic);
      st.topic = topic.id; st.need = need.id;
      if (!st.words) st.words = need.words;
      const list = el('ul', { class: 'wl-places' });
      const fill = () => list.replaceChildren(...topic.places.map(id => data.places[id]).map(p => el('li', {},
        link(address(p, st.words.trim()), p.title, 'wl-place'),
        el('span', { class: 'wl-about' }, p.about, p.login ? ' Нужен вход.' : ''))));
      const words = el.search({ class: 'wl-words', id: 'wl-words', on: { input: ev => { st.words = ev.target.value; fill(); } } });
      words.value = st.words;
      fill();
      const at = document.activeElement && host.contains(document.activeElement) ? document.activeElement.dataset.key : '';
      host.replaceChildren(el('div', { class: 'wl' },
        el('div', { class: 'wl-topics', role: 'group', 'aria-label': 'Направление' }, ...data.topics.map(t => el.action({ class: 'cat-f', 'data-key': `t:${t.id}`,
          'aria-pressed': String(t === topic), on: { click: () => choose(t.id) } }, t.title))),
        el('div', { class: 'wl-picks' }, picker('Направление', data.topics, topic.id, v => choose(v)), picker('Работа', topic.needs, need.id, v => choose(topic.id, v))),
        el('div', { class: 'wl-split' },
          el('ul', { class: 'wl-needs', 'aria-label': 'Работа' }, ...topic.needs.map(n => el('li', {}, el.action({ class: 'wl-need', 'data-key': `n:${n.id}`,
            'aria-pressed': String(n === need), on: { click: () => choose(topic.id, n.id) } },
          el('span', {}, cap(n.title)), el('span', { class: 'wl-n', title: 'Сколько инструментов известно' }, n.options.length ? String(n.options.length) : 'нет'))))),
          el('div', { class: 'wl-work' },
            el('h3', {}, cap(need.title)), need.why ? el('p', { class: 'wl-why' }, `${cap(need.why)}.`) : null,
            el('div', { class: 'wl-sides' }, el('section', { 'aria-label': 'Чем это делают' }, el('h4', {}, 'Чем это делают', need.options.length > 1 ? el('small', {}, 'сверху то, с чего начать, ниже замены') : null),
              need.options.length ? el('ul', { class: 'wl-tools' }, ...need.options.map(option)) : el('p', { class: 'wl-about' }, 'Готового мы пока не нашли. Поищите ниже.')),
            el('section', { 'aria-label': 'Где искать новое' }, el('h4', {}, 'Где искать новое'),
              el('label', { class: 'wl-field', for: 'wl-words' }, 'Слова для поиска', words),
              el('p', { class: 'wl-about' }, 'По-английски находится больше. Каждая ссылка откроет площадку сразу с этими словами.'),
              list,
              el('p', { class: 'wl-share' }, 'Нашли стоящее? ', link(data.discuss, 'Вынесите на обсуждение', 'wl-place'), ', чтобы другие проверили и добавили в каталог.')))))));
      if (at) host.querySelector(`[data-key="${CSS.escape(at)}"]`)?.focus({ preventScroll: true });
    }
    draw();
  }

  globalThis.BBWhere = { mount };
})();
