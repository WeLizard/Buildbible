// «Склад»: everything that can be put on the map, once each, with a picture of its model. One list for all the modes; every mode has its own shelf of it, with its own search.
import { el, icon, segmented, setChildren, slides } from '/static/kit/kit.mjs';
import { pictureMaker } from '/api/workbench/ui/models/pictures.mjs';
import { n2 } from './geometry.mjs';

const PORTION = 60, HERE = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);   // pictures are taken where the files lie: over the network every model would have to come whole
const SIGNS = { furniture: 'sofa', light: 'lamp', plant: 'tree', outdoor: 'fence', food: 'cup', build: 'bricks' };

export function store(app) {
  const maker = HERE ? pictureMaker(app.project, 'models', () => 'product') : null, shelves = [];
  let rows = [], byId = new Map(), of = '', busy = false, wrong = '', round_ = 0;
  const told = { families: [], kinds: {}, roles: [], rooms: {} }, inner = () => app.modes.get('house');
  /** What the list is of: the map as it was read, and the house with the names of its rooms. */
  const key = () => JSON.stringify([app.map, app.data?.analysis.source, inner()?.house || '', inner()?.plan?.areas.map(a => [a.id, a.name])]);

  async function read() {
    const now = key(), mine = round_ += 1; if (!app.data) return;
    of = now; busy = true; wrong = '';
    try {
      const house = inner()?.house, got = await app.act('stock', house ? { house, changes: app.work.changes } : {});
      if (mine !== round_) return;
      rows = got.things; byId = new Map(rows.map(r => [r.id, r])); Object.assign(told, { families: got.families, kinds: got.kinds, roles: got.roles, rooms: got.rooms });
    } catch (e) { if (mine !== round_) return; wrong = e.message; rows = []; byId = new Map(); }
    busy = false; for (const s of shelves) s.renew(); app.show(); app.draw();
  }
  const seen = new IntersectionObserver(met => {
    for (const { target, isIntersecting } of met) { const file = byId.get(target.dataset.id)?.pic; if (!file || !maker) continue; if (isIntersecting) maker.want(file, taken); else maker.drop(file); }
  }, { rootMargin: '80px' });
  function taken(pic) { for (const r of rows) if (r.pic?.pic === pic) { r.pic.has = true; for (const s of shelves) s.face(r); } }

  /** ``pick(row)`` — a tile was pressed. */
  function shelf({ label, pick }) {
    let q = '', family = '', shown = [], drawn = 0, on = new Set();
    const grid = el('ul', { class: 'wp-goods' }), end = el('i', { class: 'wp-goods-end' }), stock = el('div', { class: 'wp-stock' }, grid, end), title = el('h2', {}, label), kinds = el('div', {}), search = el.search({ class: 'k-input', placeholder: 'Диван, дерево, фонарь…', 'aria-label': 'Найти на складе', on: { input: () => { q = search.value; list(); } } });
    const picture = r => { const file = r.pic, sign = () => icon(SIGNS[r.family] || 'cube', 30); return file?.has ? el('img', { src: app.project.url('companion', `models/pictures/${file.pic}`), alt: '', loading: 'lazy', decoding: 'async', on: { error: ev => ev.target.replaceWith(sign()) } }) : sign(); };
    const tile = r => {
      const node = el.action({ class: 'wp-good', 'data-id': r.id, 'aria-pressed': String(on.has(r.id)), title: `${r.name}\n${n2(r.size[0])} × ${n2(r.size[2])} м, высота ${n2(r.size[1])}${r.in_scene ? `\nв сцене: ${r.in_scene}` : ''}`, on: () => pick(r) },
        el('span', { class: 'wp-pic' }, picture(r)), el('span', { class: 'wp-good-name' }, r.title || r.name, r.title ? el('small', {}, r.name) : null));
      seen.observe(node);
      return el('li', {}, node);
    };
    const grow = () => { if (drawn < shown.length) { grid.append(...shown.slice(drawn, drawn += PORTION).map(tile)); more.unobserve(end); more.observe(end); } };
    const more = new IntersectionObserver(met => { if (met.some(m => m.isIntersecting)) grow(); }, { rootMargin: '500px' });
    function list() {
      const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
      shown = rows.filter(r => (!family || r.family === family) && words.every(w => `${r.title} ${r.name} ${r.id}`.toLowerCase().includes(w)));
      for (const node of grid.querySelectorAll('.wp-good')) seen.unobserve(node);
      setChildren(grid, null); drawn = 0; stock.scrollTop = 0; grow();
      if (!shown.length) setChildren(grid, el('li', { class: 'wp-goods-none' }, wrong ? el('p', { class: 'k-bad' }, wrong) : el.note({}, busy ? 'Собираю склад…' : rows.length ? 'Такой вещи на складе нет.' : 'Склад пуст: набор вещей приходит из сцены движка вместе с выгрузкой.')));
    }
    function renew() {
      if (family && !told.families.some(([id]) => id === family)) family = '';
      setChildren(title, label, rows.length ? el('small', {}, String(rows.length)) : null);
      setChildren(kinds, told.families.length > 1 ? slides(segmented('Какие вещи показать', [['', 'Все'], ...told.families.map(([id, words]) => [id, words, SIGNS[id] || ''])], family, id => { family = id; list(); }, { class: 'is-free' }), 'Виды вещей') : null);
      list();
    }
    const node = el('section', { class: 'wp-chosen wp-shelf', 'aria-label': label }, title, search, kinds, stock);
    renew();
    const it = {
      renew,
      face(r) { const spot = [...grid.querySelectorAll('.wp-good')].find(n => n.dataset.id === r.id)?.querySelector('.wp-pic'); if (spot) setChildren(spot, picture(r)); },
      /** The shelf with these ones chosen. */
      view(...ids) {
        if (app.data && of !== key()) read();
        on = new Set(ids.flat().filter(Boolean)); for (const n of grid.querySelectorAll('.wp-good')) n.setAttribute('aria-pressed', String(on.has(n.dataset.id)));
        const top = stock.scrollTop; queueMicrotask(() => { if (stock.scrollTop !== top) stock.scrollTop = top; });   // a list put into the page anew stays where it was
        return node;
      },
    };
    shelves.push(it);
    return it;
  }
  return { shelf, find: id => byId.get(id) || null, sameKind: kind => rows.filter(r => kind && r.kind === kind), told, get busy() { return busy; }, get rows() { return rows; } };
}
