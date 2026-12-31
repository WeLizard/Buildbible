// Pictures and drawings the project keeps of this house, beside its plan: those of the floor on the screen, then sections, details and papers.
import { button, el, fileName, icon, relabel, setChildren, windowOf } from '/static/kit/kit.mjs';
import { choice, part } from './parts.mjs';

export function materialsOf(app) {
  const drawn = new Map(); let last = null;
  const file = (m, more = '') => app.project.url('product', m.path, more);
  /** A drawing (SVG) comes as bytes and not as a picture: it may carry a script. It is shown through <img>, where none can run. */
  function drawing(m) {
    if (!drawn.has(m.path)) {
      const got = fetch(file(m)).then(r => { if (!r.ok) throw new Error(String(r.status)); return r.blob(); }).then(b => URL.createObjectURL(new Blob([b], { type: 'image/svg+xml' })));
      drawn.set(m.path, got); got.catch(() => drawn.delete(m.path));
    }
    return drawn.get(m.path);
  }
  /** The plan has been read anew: a drawing may have changed in the project since. */
  const forget = () => { for (const got of drawn.values()) got.then(URL.revokeObjectURL, () => {}); drawn.clear(); };
  function face(m, small = 0) {
    const img = el('img', { alt: m.title, loading: small ? 'lazy' : null, class: m.kind === 'drawing' ? 'is-ink' : null }), lost = () => img.replaceWith(el('p', { class: 'k-bad' }, 'Файл не открылся')); img.addEventListener('error', lost);
    if (m.kind === 'drawing') drawing(m).then(src => { img.src = src; }, lost); else img.src = file(m, small ? `&small=${small}` : '');
    return img;
  }
  function open(all, first) {
    let at = all.indexOf(first), full = false;
    const go = by => { at = (at + by + all.length) % all.length; paint(); }, sheet = el('div', { class: 'wp-paper-in', tabindex: 0 }), where = el.note({});
    const which = choice('Что показать', all.map((r, n) => [n, `${r.title} — ${fileName(r.path)}`]), at, v => { at = Number(v); paint(); }), large = button('', { class: 'is-small', 'aria-pressed': 'false', on: () => { full = !full; look(); } });
    const middle = () => { if (full) sheet.scrollTo((sheet.scrollWidth - sheet.clientWidth) / 2, (sheet.scrollHeight - sheet.clientHeight) / 2); };
    const look = () => { sheet.classList.toggle('is-full', full); middle(); large.setAttribute('aria-pressed', String(full)); relabel(large, full ? 'Вписать в окно' : 'Крупно', full ? 'full' : 'stretch'); };
    const paint = () => { which.value = String(at); const img = face(all[at]); img.addEventListener('load', middle); setChildren(sheet, img); setChildren(where, `Файл проекта: ${all[at].path}`); };
    const dialog = windowOf('Материалы плана', el('div', { class: 'wp-paper' }, el('div', { class: 'wp-paper-bar' }, button('', { class: 'is-small is-sign', 'aria-label': 'Предыдущий', on: () => go(-1) }, 'back'), which,
      button('', { class: 'is-small is-sign', 'aria-label': 'Следующий', on: () => go(1) }, 'next'), large), sheet, where), { class: 'is-paper' });
    dialog.addEventListener('keydown', ev => { if (!full && ev.target !== which && (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight')) go(ev.key === 'ArrowLeft' ? -1 : 1); });
    look(); paint();
  }
  /** The part of the panel. It is the same node until the floor or the house changes: its pictures are not asked for at every step of the work. */
  return function materialsPart(all, level) {
    if (!all?.length) return null;
    if (last?.all === all && last.level === level) return last.node;
    if (last && last.all !== all) forget();
    const seen = all.filter(m => m.kind !== 'paper'), here = seen.filter(m => m.level === level), common = seen.filter(m => !m.level), papers = all.filter(m => m.kind === 'paper');
    const tiles = rows => el('ul', { class: 'wp-goods wp-papers' }, rows.map(m => el('li', {}, el.action({ class: 'wp-good', title: fileName(m.path), 'data-path': m.path, on: () => open(seen, m) }, el('span', { class: 'wp-pic' }, face(m, 320)), el('span', { class: 'wp-good-name' }, m.level === level ? m.what : m.title)))));
    const node = part('Материалы плана', here.length + common.length + papers.length, [here.length ? tiles(here) : seen.some(m => m.level) ? el.note({}, 'Картинок этого этажа в проекте нет.') : null,
      common.length ? [el('h3', { class: 'wp-papers-of' }, 'Разрезы и узлы'), tiles(common)] : null,
      papers.length ? el('ul', { class: 'wp-list' }, papers.map(m => el('li', { class: 'wp-row' }, el('a', { class: 'wp-row-main', href: file(m, `&save=${encodeURIComponent(fileName(m.path))}`), download: fileName(m.path) }, icon('save', 16), el('span', {}, m.title, el('small', {}, 'PDF, скачать')))))) : null], { name: 'house-materials' });
    last = { all, level, node };
    return node;
  };
}
