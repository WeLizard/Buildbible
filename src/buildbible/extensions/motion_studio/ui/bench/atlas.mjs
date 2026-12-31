import { el as controls } from '../dom.mjs';
// The atlas of movements: the owner's own reference, read from its folders where they lie. One looks a movement up by its
// picture, sees when it is needed and what it is made of, and begins one like it.
import { openWindow } from './windows.mjs';

const AT_ONCE = 24;

/** Cards of a book that answer the words; without words — the cards of the section. The parts of a card are looked through too. */
export function lookUp(book, section, words) {
  const all = words.toLowerCase().split(/\s+/).filter(Boolean);
  if (!all.length) return (book.sections.find(s => s.id === section) || book.sections[0])?.cards || [];
  const has = c => all.every(w => `${c.title} ${c.about}`.toLowerCase().includes(w));
  return book.sections.flatMap(s => s.cards.flatMap(c => [...(has(c) ? [c] : []), ...c.parts.filter(has)]));
}

/** What a card says to a way of making a movement: its name and what happens, without how it is wired. */
export const wordsOf = card => (card.about && card.about.toLowerCase() !== card.title.toLowerCase() ? `${card.title}. ${card.about}` : card.title);

/** ctx: { host, env, el, press, setChildren, toast, begin(card), toSet(title) } */
export function mountAtlas(ctx) {
  const { env, el, press, toast } = ctx;
  const A = { pid: '', books: null, book: '', section: '', q: '', card: null, problem: '', shown: 0, pictures: new Map(), asked: new Set(), pick: null, win: null, eye: null, queue: new Set(), timer: 0, turn: 0 };
  const book = () => A.books?.find(b => b.id === A.book) || A.books?.[0] || null;
  const key = (id, size = '') => `${A.book}/${id}${size}`;

  async function read() {
    try { A.books = (await env.studio('atlas', {})).books; A.problem = ''; } catch (e) { A.problem = /неизвестное действие/i.test(e.message) ? 'Студия запущена до обновления и ещё не читает атлас. Он откроется после её перезапуска.' : `Атлас не прочитан: ${e.message}`; }
    if (A.books?.length && !book()) A.book = A.books[0].id;
    if (A.books?.length) { A.book = book().id; A.section = book().sections.some(s => s.id === A.section) ? A.section : book().sections[0]?.id || ''; }
    paint();
  }

  // ---- pictures come when they are about to be seen, several at once ---------------------------------------------------
  function want(id, img) {
    const has = A.pictures.get(key(id));
    if (has) { img.src = has; return; }
    img.dataset.card = id;
    A.eye.observe(img);
  }
  function send() {
    const ids = [...A.queue], { book: own } = A;
    A.queue.clear();
    while (ids.length) {
      const part = ids.splice(0, AT_ONCE);
      env.studio('atlas_pictures', { book: own, ids: part }).then(({ pictures }) => {
        Object.entries(pictures).forEach(([id, url]) => { A.pictures.set(`${own}/${id}`, url); if (own === A.book) A.win?.body.querySelectorAll(`img[data-card="${CSS.escape(id)}"]`).forEach(i => { i.src = url; }); });
      }, () => part.forEach(id => A.asked.delete(`${own}/${id}`)));
    }
  }
  function seen(entries) {
    entries.filter(e => e.isIntersecting).forEach(({ target }) => {
      A.eye.unobserve(target);
      const id = target.dataset.card;
      if (A.asked.has(key(id))) return;
      A.asked.add(key(id)); A.queue.add(id);
    });
    clearTimeout(A.timer);
    if (A.queue.size) A.timer = setTimeout(send, 60);
  }

  async function show(id) {
    const turn = A.turn += 1, own = A.book;
    try {
      const card = await env.studio('atlas_card', { book: own, id });
      if (turn !== A.turn) return;
      A.card = card; paint();
      A.win?.body.querySelector('.bn-atlas-card')?.scrollTo(0, 0);
      const wide = async (field, size, extra) => {
        if (!card[field] || A.pictures.has(key(id, size))) return;
        const { pictures } = await env.studio('atlas_pictures', { book: own, ids: [id], wide: true, ...extra });
        if (pictures[id]) A.pictures.set(`${own}/${id}${size}`, pictures[id]);
        if (turn === A.turn) paint();
      };
      await wide('picture', '#wide', {}); await wide('board', '#board', { board: true });
    } catch (e) { toast(`Карточка не открылась: ${e.message}`, 'bad'); }
  }

  const picture = c => { if (!c.picture) return null; const img = el('img', { alt: '', loading: 'lazy' }); want(c.id, img); return img; };
  const cell = c => el('button', { type: 'button', class: `bn-atlas-cell${c.picture ? '' : ' is-plain'}`, 'aria-current': A.card?.id === c.id ? 'true' : null, on: { click: () => show(c.id) } }, c.picture ? el('span', { class: 'bn-atlas-pic' }, picture(c)) : null, el('b', {}, c.title), c.picture && !c.parts?.length ? null : el('small', {}, c.parts?.length ? `Видов: ${c.parts.length}` : c.about || null));

  function detail(c) {
    const near = (title, list) => (list.length ? el('div', { class: 'bn-atlas-near' }, el('small', {}, title), list.map(x => press(x.title, () => show(x.id), { cls: 'is-low' }))) : null), wide = A.pictures.get(key(c.id, '#wide')) || A.pictures.get(key(c.id)), board = A.pictures.get(key(c.id, '#board'));
    const card = { title: c.title, about: c.about, picture: A.pictures.get(key(c.id)) || '', words: wordsOf(c) };
    return el('aside', { class: 'bn-atlas-card', 'aria-label': c.title },
      el('header', {}, el('div', {}, c.of ? press(c.of.title, () => show(c.of.id), { cls: 'is-low' }) : null, el('h3', {}, c.title)), press('Убрать', () => { A.turn += 1; A.card = null; paint(); }, { cls: 'is-low' })),
      c.picture ? el('div', { class: 'bn-atlas-wide' }, wide ? el('img', { src: wide, alt: c.title }) : null) : null,
      c.about ? el('p', {}, c.about) : null,
      el('div', { class: 'bn-acts' }, press(A.pick ? 'Взять это движение' : 'Начать такое движение', () => { const { pick } = A; A.win.close(); if (pick) pick(card); else ctx.begin(card); }, { cls: 'is-main', hint: 'Название и описание лягут в поля, останется выбрать способ' }),
        ctx.canSet() ? press('Состоянием в набор', () => ctx.toSet(c.title), { hint: 'Пустое состояние с этим именем в наборе для игры' }) : null),
      c.facts.length ? el('dl', {}, c.facts.map(([k, v]) => [el('dt', {}, k), el('dd', {}, v)])) : null,
      board ? el('div', { class: 'bn-atlas-wide' }, el('img', { src: board, alt: `Раскадровка: ${c.title}` })) : null,
      c.parts.length ? [el('h3', {}, 'Виды'), el('div', { class: 'bn-atlas-parts' }, c.parts.map(cell))] : null,
      near('Перед ним', c.prev), near('После него', c.next),
      c.clips.length ? el('details', { class: 'bn-more' }, el('summary', {}, `Клипы, названные в атласе: ${c.clips.length}`), el('p', { class: 'bn-muted' }, c.clips.join(', '))) : null);
  }

  function view() {
    if (A.problem) return el('p', { class: 'bn-warn' }, A.problem);
    if (!A.books) return el('p', { class: 'bn-muted' }, 'Читаю атлас…');
    if (!A.books.length) return [el('p', {}, 'Атлас движений ещё не подключён. Укажите папку, где лежит его файл и картинки: BuildBible читает их на месте и ничего туда не пишет.'), el('div', { class: 'bn-acts' }, press('Указать папку', () => { A.win.close(); env.openConnections('motion-atlas'); }, { cls: 'is-main' }))];
    const b = book(), list = lookUp(b, A.section, A.q);
    return el('div', { class: `bn-atlas${A.card ? ' has-card' : ''}` },
      el('nav', { class: 'bn-atlas-nav' },
        A.books.length > 1 ? el('div', { class: 'bn-atlas-books', role: 'group', 'aria-label': 'Атлас' }, A.books.map(x => el('button', { type: 'button', class: 'bn-chip', 'aria-pressed': String(x === b), on: { click: () => { Object.assign(A, { book: x.id, section: x.sections[0]?.id || '', card: null }); A.turn += 1; paint(); } } }, x.title, el('b', {}, String(x.count))))) : null,
        controls.search({ placeholder: 'Найти движение', 'aria-label': 'Найти движение в атласе', value: A.q, 'data-focus': 'atlas-find', on: { input: ev => { A.q = ev.target.value; clearTimeout(A.typing); A.typing = setTimeout(paint, 160); } } }),
        el('div', { class: 'bn-atlas-sections' }, b.sections.map(s => el('button', { type: 'button', 'aria-current': !A.q.trim() && s.id === A.section ? 'true' : null, title: s.about || null, on: { click: () => { Object.assign(A, { section: s.id, q: '' }); paint(); A.win.body.querySelector('.bn-atlas-grid').scrollTop = 0; } } }, el('span', {}, s.title), el('small', {}, String(s.cards.length)))))),
      el('div', { class: `bn-atlas-grid${list.some(c => c.picture) ? '' : ' is-plain'}` }, list.length ? list.slice(0, 400).map(cell) : el('p', { class: 'bn-muted' }, 'Такого движения в атласе нет.')),
      A.card ? detail(A.card) : null);
  }

  /** The lists are scrolled by themselves: a card opened from the middle must not throw them back. */
  function paint() {
    if (!A.win) return;
    const tops = ['.bn-atlas-grid', '.bn-atlas-sections', '.bn-atlas-card'].map(q => [q, A.win.body.querySelector(q)?.scrollTop || 0]);
    A.win.draw(view());
    tops.forEach(([q, top]) => { const n = A.win.body.querySelector(q); if (n) n.scrollTop = top; });
  }

  return {
    /** pick(card): somebody asks for a movement to be chosen; without it the card begins one. */
    open(pick = null) {
      A.win?.close();
      A.pick = pick;
      A.eye ||= new IntersectionObserver(seen, { rootMargin: '300px' });
      const mine = A.win = openWindow(ctx, { title: 'Атлас движений', cls: 'is-wide is-atlas', onClose: () => { if (A.win === mine) A.win = null; A.pick = null; A.eye.disconnect(); } });
      paint(); read();
    },
    forget() { A.win?.close(); },
  };
}
