// The editor's shell uses the existing panels and commands. The effect canvas stays where the renderer mounted it.
import { storyboardWindow } from './storyboard-window.mjs';
import { button, el, inside, relabel } from '/static/kit/kit.mjs';
import { savedEffects } from './top.mjs';

const sections = { recipes: 'Рецепты', own: 'Мои', sprites: 'Спрайты' };
const line = (classes, ...contents) => el('div', { class: classes }, contents);

function menu(label, commands) {
  const panel = line('ef-layout-menu-panel', commands);
  const content = el('details', { class: 'ef-layout-menu' }, el('summary', { class: 'k-btn' }, label), panel);
  panel.addEventListener('click', event => {
    if (!event.target.closest('button:not(:disabled)')) return;
    const focused = panel.contains(document.activeElement);
    content.open = false;
    if (focused) content.firstElementChild.focus();
  });
  return content;
}

function heading(top) {
  const { title, standing, back, on, save, out, engine } = top.controls;
  const acts = save.parentElement;
  const fileActions = [...acts.children].filter(item => item !== save && item !== out && item !== engine && item !== back.parentElement);
  const file = menu('Файл', fileActions);
  const present = menu('Экспорт', [out, engine]);
  const name = title.parentElement;
  const shelf = name.querySelector('button');
  if (shelf) {
    relabel(shelf, 'Открыть другой эффект', 'folder');
    shelf.classList.remove('is-sign');
    file.lastElementChild.prepend(shelf);
  }
  // one row for the whole workshop: the effect, what is open beside the scene, and where the work goes. The bar of the Studio names
  // the tool already; a window of its own has no such bar.
  const modes = line('ef-modes');
  top.node.replaceChildren(...[
    inside() ? null : el('h1', { class: 'ef-layout-name' }, 'Эффекты'),
    line('ef-layout-work', line('ef-layout-doc', name, standing), back.parentElement), modes,
    line('ef-layout-actions', file, present, save)].filter(Boolean));

  function closeMenus(event) {
    for (const item of [file, present]) {
      if (item.open && (event.type === 'keydown' || !item.contains(event.target))) item.open = false;
    }
  }
  top.node.addEventListener('keydown', event => {
    if (event.key === 'Escape' && (file.open || present.open)) {
      const current = [file, present].find(item => item.open && item.contains(event.target));
      closeMenus(event);
      current?.querySelector('summary')?.focus();
      event.stopPropagation();
    }
  });
  document.addEventListener('pointerdown', closeMenus);
  return modes;
}

function preview(app, scene) {
  const { stage, play, speed, back, look, stand, more, guides, tuning } = scene.controls;
  const oldLines = [...scene.node.querySelectorAll(':scope > .ef-line')];
  const oldHead = scene.node.querySelector(':scope > .ef-head');
  const first = oldLines[0], replay = first.querySelector('button'), loop = first.querySelector('.k-check');
  relabel(replay, '', 'refresh');
  replay.setAttribute('aria-label', 'Сыграть заново');
  replay.classList.add('is-sign');
  play.setAttribute('aria-label', 'Воспроизвести или поставить на паузу');
  play.classList.add('is-sign');
  const fit = stage.querySelector('.ef-whole');
  fit.classList.add('ef-layout-fit');

  let showGrid = app.kept.effectGrid !== false;
  const grid = button('Сетка', { class: 'is-small', 'aria-pressed': String(showGrid), on: () => {
    showGrid = !showGrid;
    app.keep('effectGrid', showGrid);
    setGrid();
  } });
  function setGrid() {
    scene.node.classList.toggle('has-effect-grid', showGrid);
    grid.setAttribute('aria-pressed', String(showGrid));
  }
  setGrid();

  const handles = button('Ручки', { class:'is-small', title:'Путь и ручки слоя', on: () => {
    const off = stage.classList.toggle('without-guides');
    handles.setAttribute('aria-pressed', String(!off));
    app.keep('effectHandles', !off);
  } });
  handles.setAttribute('aria-pressed', String(app.kept.effectHandles !== false));
  stage.classList.toggle('without-guides', app.kept.effectHandles === false);

  const advanced = el('details', { class: 'ef-layout-scene-options' }, el('summary', { class: 'k-btn is-small' }, 'Настройки сцены'),
    line('ef-line ef-layout-stand', stand, more, guides), tuning);
  const commands = line('ef-line ef-layout-preview-tools',
    line('ef-layout-play', replay, play, speed, loop),
    line('ef-layout-camera', grid, handles, back, look, fit), advanced);
  oldHead?.remove();
  stage.before(commands);
  for (const old of oldLines) old.remove();
}

export function layout(app, { root, top, recipes, pictures, scene }) {
  root.classList.add('ef-layout');
  const modes = heading(top);
  preview(app, scene);

  const remembered = app.kept.effectLibrary || {};
  let tab = Object.hasOwn(sections, remembered.tab) ? remembered.tab : 'recipes';
  let folded = remembered.folded === true;
  const own = savedEffects(app);
  const panels = { recipes: recipes.node, own: own.node, sprites: pictures.node };
  const host = recipes.node.parentElement;
  const controls = new Map(Object.entries(sections).map(([id, name]) => [id, el.action({
    role: 'tab', id: `ef-lib-tab-${id}`, 'aria-controls': `ef-lib-${id}`, on: () => change(id),
  }, name)]));
  const tabs = el('div', { class: 'ef-layout-tabs', role: 'tablist', 'aria-label': 'Разделы библиотеки' }, [...controls.values()]);
  const fold = button('', { class: 'is-small is-sign', 'aria-controls': 'ef-library-body', on: () => {
    folded = !folded;
    setTabs();
  } }, 'earlier');
  const title = el('h2', {}, 'Библиотека');
  const contents = el('div', { id: 'ef-library-body', class: 'ef-layout-library-body' }, tabs, Object.entries(panels).map(([id, panel]) =>
    el('div', { class: 'ef-layout-library-page', id: `ef-lib-${id}`, role: 'tabpanel', 'aria-labelledby': `ef-lib-tab-${id}` }, panel)));
  const library = el('section', { class: 'k-panel ef-layout-library', 'aria-label': 'Библиотека эффектов' },
    line('ef-layout-library-head', title, fold), contents, button('Создать свой эффект', { class: 'is-small ef-layout-new', on: () => app.fresh() }, 'plus'),
    button('Из раскадровки', { class: 'is-small ef-layout-new', title: 'Вырезать эффекты из картинки, где они нарисованы по кадрам', on: () => storyboardWindow(app) }, 'film'));
  host.append(library);
  pictures.node.setAttribute('aria-label', 'Спрайты эффекта');

  function change(id, focus = false) {
    tab = id;
    setTabs();
    if (focus) controls.get(tab).focus();
  }

  function setTabs() {
    contents.hidden = folded;
    for (const one of library.querySelectorAll('.ef-layout-new')) one.hidden = folded;
    title.hidden = folded;
    root.classList.toggle('is-library-folded', folded);
    const words = folded ? 'Развернуть библиотеку' : 'Свернуть библиотеку';
    fold.setAttribute('aria-expanded', String(!folded));
    fold.setAttribute('aria-label', words);
    fold.title = words;
    relabel(fold, '', folded ? 'later' : 'earlier');
    for (const [id, element] of controls) {
      element.setAttribute('aria-selected', String(id === tab));
      element.tabIndex = id === tab ? 0 : -1;
      contents.querySelector(`#ef-lib-${id}`).hidden = id !== tab;
    }
    app.keep('effectLibrary', { tab, folded });
    if (!folded && tab === 'own') own.paint();
  }

  tabs.addEventListener('keydown', event => {
    const all = [...controls.keys()], active = all.indexOf(tab);
    const to = { ArrowLeft: (active + all.length - 1) % all.length, ArrowRight: (active + 1) % all.length, Home: 0, End: all.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    change(all[to], true);
  });
  setTabs();
  return { modes, paint() { if (!folded && tab === 'own') own.paint(); } };
}
