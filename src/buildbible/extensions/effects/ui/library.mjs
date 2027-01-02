// The left side of the workshop: whole effects to begin with («Рецепты») and pictures a layer is made of («Картинки»).
import { button, count, el, redraw, setChildren, toast, windowOf } from '/static/kit/kit.mjs';
import { thumbnails } from './thumbnails.mjs';
import * as R from './rules.mjs';

const SHOWN = 60;   // pictures drawn at once

const chooser = (label, change) => el.dropdown({ 'aria-label': label, on: { change } });
const options = (select, list, value) => { setChildren(select, list.map(([id, words]) => el.option({ value: id }, words))); select.value = list.some(o => o[0] === value) ? value : ''; };

export function recipesPanel(app) {
  const by = { action: app.kept.action || '', material: app.kept.material || '', q: '' };
  const turned = () => { Object.assign(by, { action: action.value, material: material.value }); app.keep('action', by.action); app.keep('material', by.material); rows(); };
  const action = chooser('Действие', turned), material = chooser('Материал', turned), search = el.search({ class: 'k-input', placeholder: 'Найти', 'aria-label': 'Найти рецепт', on: { input: () => { by.q = search.value; rows(); } } });
  const quick = el('div', { class: 'ef-quick' }), list = el('ul', { class: 'ef-recipes', 'aria-live': 'polite' }), about = el.note({ class: 'ef-about' });
  const begin = button('Создать из рецепта', { class: 'ef-begin', on: () => app.begin() }, 'spark');
  const join = button('Добавить в мой эффект', { class: 'is-small', on: () => app.mix(app.trial.key) }, 'plus');
  const node = el('section', { class: 'k-panel ef-box is-recipes', 'aria-label': 'Рецепты эффектов' }, el('div', { class: 'ef-head' }, el('h2', {}, 'Рецепты'), search),
    el('div', { class: 'ef-in' }, quick, el('div', { class: 'ef-two' }, action, material), list, about, begin, join));
  options(action, [['', 'Действие']], '');
  options(material, [['', 'Материал']], '');
  let shown = null, seen = '';

  const previews = thumbnails(app, list);
  window.addEventListener('pagehide', event => { if (!event.persisted) previews.dispose(); });
  const row = r => el('li', {}, el.action({ 'data-id': r.key, 'aria-pressed': 'false', title: r.about, on: () => app.open(r.key, { trial: true }) },
    el('canvas', { class: 'ef-thumb', 'aria-hidden': 'true' }), el('span', {}, r.title)));
  function rows() {
    const found = app.data ? R.recipesBy(app.data.recipes, by) : [];
    const failed = !app.data && app.failed;
    action.disabled = material.disabled = search.disabled = !app.data;
    const message = failed ? `Рецепты не загрузились: ${app.failed}` : app.data ? 'Таких рецептов нет.' : 'Читаю рецепты…';
    redraw(list, () => setChildren(list, found.length ? found.map(row) : el('li', { class: failed ? 'k-bad' : 'k-note' }, message)));
    previews.refresh();
    mark();
  }
  function mark() {
    const at = app.coming || app.now().key, one = app.data?.recipes.find(r => r.key === at);
    for (const b of [...list.querySelectorAll('button'), ...quick.children]) b.setAttribute('aria-pressed', String(b.dataset.id === at));
    if (seen !== at) { seen = at; requestAnimationFrame(() => list.querySelector('[aria-pressed="true"]')?.parentElement.scrollIntoView({ block: 'nearest' })); }   // the words under the list have taken some of its height
    about.textContent = one?.about || ''; about.hidden = !one;
    begin.disabled = join.disabled = !app.trial || Boolean(app.coming);
    join.hidden = !app.trial || !app.work.effect.layers.length; join.title = `Слои рецепта встанут поверх слоёв «${app.work.title}»`;
  }
  return { node, paint() {
    if (shown !== app.data) {
      shown = app.data;
      const all = app.data?.recipes || [];
      setChildren(quick, R.QUICK.map(([id, words]) => { const r = all.find(x => x.id === id); return r && el.action({ class: 'k-btn is-small', 'data-id': r.key, title: r.title, on: () => app.open(r.key, { trial: true }) }, words); }));
      options(action, [['', 'Действие'], ...R.inUse(app.data?.actions || {}, all, r => [r.action])], by.action);
      options(material, [['', 'Материал'], ...R.inUse(app.data?.materials || {}, all, r => r.materials)], by.material);
      Object.assign(by, { action: action.value, material: material.value });
      rows();
    } else if (!shown) rows(); else mark();
  } };
}

export function picturesPanel(app) {
  const by = { mode: '', q: '' };
  let many = SHOWN, shown = null;
  const again = () => { by.mode = mode.value; by.q = search.value; many = SHOWN; draw(); };
  const mode = chooser('Для чего картинки', again), search = el.search({ class: 'k-input', placeholder: 'Найти', 'aria-label': 'Найти картинку', on: { input: again } });
  options(mode, R.GOOD_FOR, '');
  const file = el.file({ accept: '.png,.webp,image/png,image/webp', multiple: true, hidden: true });
  file.addEventListener('change', () => { bring([...file.files]); file.value = ''; });
  const add = button('Добавить', { class: 'is-small', title: 'Картинки PNG или WebP с этого компьютера', on: () => file.click() });
  const grid = el('ul', { class: 'ef-pics' }), found = el('span', { role: 'status' }), reset = button('Сбросить', { class: 'is-small', on: () => { mode.value = ''; search.value = ''; again(); } });
  const node = el('section', { class: 'k-panel ef-box is-pics', 'aria-label': 'Картинки' },
    el('div', { class: 'ef-head' }, el('h2', {}, 'Картинки'), add, button('', { class: 'is-small is-sign', title: 'Где искать эффекты и картинки', 'aria-label': 'Где искать эффекты и картинки', on: () => places(app) }, 'folder'), file),
    el('div', { class: 'ef-in' }, el('div', { class: 'ef-two' }, mode, search), grid, el('div', { class: 'ef-found' }, found, reset)));

  const one = p => el('li', {}, el.action({ class: 'ef-pic', 'data-id': R.pictureKey(p.home, p.path), title: `${p.path}\nНажмите или перетащите на сцену: получится новый слой`, draggable: 'true',
    on: { click: () => app.addPicture(p), dragstart: ev => { ev.dataTransfer.setData('text/x-bb-picture', R.pictureKey(p.home, p.path)); ev.dataTransfer.effectAllowed = 'copy'; } } },
  el('img', { src: app.url(p, 160), alt: '', loading: 'lazy', draggable: 'false' }), el('span', {}, p.name)),
  p.asset ? button('', { class: 'is-small is-sign ef-off', title: 'Убрать из списка', 'aria-label': `Убрать «${p.name}» из списка`, on: () => drop(p) }, 'close') : null);
  function draw() {
    const all = app.data ? app.data.pictures.filter(p => !p.gone) : [], fit = R.picturesBy(all, by), seen = fit.slice(0, many), set = seen.filter(R.ofSet);   // the common set comes last
    redraw(grid, () => setChildren(grid, seen.filter(p => !R.ofSet(p)).map(one),
      app.data && all.every(R.ofSet) ? el('li', { class: 'k-note is-more' }, 'Картинок для слоёв в проекте нет. Добавьте свои: PNG или WebP с прозрачным фоном.') : null,
      set.length ? el('li', { class: 'is-more is-set' }, 'Общий набор') : null, set.map(one), fit.length > many ? el('li', { class: 'is-more' }, button('Показать ещё', { class: 'is-small', on: () => { many += SHOWN; draw(); } })) : null));
    found.textContent = fit.length === all.length ? count(all.length, 'картинка', 'картинки', 'картинок') : `${fit.length} из ${all.length}`;
    reset.hidden = !by.mode && !by.q;
  }
  async function bring(files) {
    if (!files.length) return;
    add.disabled = true;
    let last = null;
    try {
      for (const f of files) {
        if (!R.PICTURE.test(f.name)) { toast(`«${f.name}» не подходит: нужна картинка PNG или WebP`, true); continue; }
        last = await app.act('add_picture', { asset: (await app.project.upload(f)).split('@')[0], title: f.name.replace(R.PICTURE, '') });
      }
    } catch (e) { toast(e.message, true); }
    add.disabled = false;
    if (last) { mode.value = ''; search.value = ''; again(); grid.scrollTop = 0; await app.load(); }
  }
  async function drop(p) { try { await app.act('remove_picture', { asset: p.asset }); await app.load(); } catch (e) { toast(e.message, true); } }
  return { node, bring, paint() { if (shown === app.data && shown) return; shown = app.data; draw(); } };
}

/** Which folders of the project are looked through. */
function places(app) {
  const roots = app.data?.roots, area = el.textArea({ rows: 5, 'aria-label': 'Папки проекта, по одной в строке', placeholder: 'весь проект', spellcheck: 'false' }), told = el('p', { class: 'k-bad', role: 'status' });
  area.value = (roots || []).join('\n');
  const save = button('Искать здесь', { class: 'is-yes', on: async () => {
    const said = area.value.split('\n').map(s => s.trim()).filter(Boolean);
    save.disabled = true; told.textContent = '';
    try { await app.act('roots', { roots: said.length ? said : null }); dialog.close(); await app.load(); } catch (e) { told.textContent = e.message; save.disabled = false; }
  } }, 'find');
  const dialog = windowOf('Где искать эффекты и картинки', [el.note({}, 'Папки проекта, по одной в строке. Пустое поле — весь проект.'), area,
    app.data?.homes.length ? el.note({}, `Картинки берутся отсюда: ${app.data.homes.map(h => h.sprites).join(', ')}`) : null, told, el.actions(save)], { class: 'ef-places' });
}
