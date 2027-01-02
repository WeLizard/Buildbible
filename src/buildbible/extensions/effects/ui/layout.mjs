// The editor's shell uses the existing panels and commands. The effect canvas stays where the renderer mounted it.
import { storyboardWindow } from './storyboard-window.mjs';
import { button, el, inside, relabel } from '/static/kit/kit.mjs';
import { menu } from './menu.mjs';
import { savedEffects } from './top.mjs';

const sections = { nodes: 'Ноды', elements: 'Элементы', recipes: 'Рецепты', own: 'Мои', sprites: 'Спрайты' };
const USUAL = ['elements', 'recipes', 'own', 'sprites'], BY_NODES = ['nodes', 'elements', 'sprites'];   // while the board of nodes is open there is what can be put on it
const line = (classes, ...contents) => el('div', { class: classes }, contents);

function heading(top) {
  const { title, standing, back, on, save, out, engine, film } = top.controls;
  const acts = save.parentElement;
  const fileActions = [...acts.children].filter(item => item !== save && item !== out && item !== engine && item !== back.parentElement);
  const name = title.parentElement;
  const shelf = name.querySelector('button');
  if (shelf) {
    relabel(shelf, 'Открыть другой эффект', 'folder');
    shelf.classList.remove('is-sign');
    fileActions.unshift(shelf);
  }
  const file = menu('Файл', fileActions), present = menu('Экспорт', [film, engine, out]);
  // one row for the whole workshop: the effect, what is open beside the scene, and where the work goes. The bar of the Studio names
  // the tool already; a window of its own has no such bar.
  const modes = line('ef-modes');
  top.node.replaceChildren(...[
    inside() ? null : el('h1', { class: 'ef-layout-name' }, 'Эффекты'),
    line('ef-layout-work', line('ef-layout-doc', name, standing), back.parentElement), modes,
    line('ef-layout-actions', file, present, save)].filter(Boolean));

  return modes;
}

export function layout(app, { root, top, elements, recipes, pictures, nodes }) {
  root.classList.add('ef-layout');
  const modes = heading(top);

  const remembered = app.kept.effectShelf || {};
  let tab = USUAL.includes(remembered.tab) ? remembered.tab : 'elements', beside = 'nodes', board = false;
  const open = () => (board ? beside : tab), shown = () => (board ? BY_NODES : USUAL);
  let folded = remembered.folded === true;
  const own = savedEffects(app);
  const panels = { nodes: nodes.node, elements: elements.node, recipes: recipes.node, own: own.node, sprites: pictures.node };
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
    line('ef-layout-library-head', title, fold), contents, line('ef-layout-new', button('Создать эффект', { class: 'is-yes', title: 'Новый эффект с чистого листа', on: () => app.fresh() }, 'plus'),
    button('Из раскадровки', { class: 'is-small', title: 'Вырезать эффекты из картинки, где они нарисованы по кадрам', on: () => storyboardWindow(app) }, 'film')));
  host.append(library);
  pictures.node.setAttribute('aria-label', 'Спрайты эффекта');

  function change(id, focus = false) {
    if (board) beside = id; else tab = id;
    setTabs();
    if (focus) controls.get(id).focus();
  }

  function setTabs() {
    contents.hidden = folded;
    library.querySelector('.ef-layout-new').hidden = folded || board;
    title.hidden = folded;
    root.classList.toggle('is-library-folded', folded);
    const words = folded ? 'Развернуть библиотеку' : 'Свернуть библиотеку';
    fold.setAttribute('aria-expanded', String(!folded));
    fold.setAttribute('aria-label', words);
    fold.title = words;
    relabel(fold, '', folded ? 'later' : 'earlier');
    for (const [id, element] of controls) {
      element.hidden = !shown().includes(id);
      element.setAttribute('aria-selected', String(id === open()));
      element.tabIndex = id === open() ? 0 : -1;
      contents.querySelector(`#ef-lib-${id}`).hidden = id !== open();
    }
    app.keep('effectShelf', { tab, folded });
    if (!folded && open() === 'own') own.paint();
    elements.seen(!folded && open() === 'elements'); nodes.seen(!folded && open() === 'nodes');
  }

  tabs.addEventListener('keydown', event => {
    const all = shown(), active = all.indexOf(open());
    const to = { ArrowLeft: (active + all.length - 1) % all.length, ArrowRight: (active + 1) % all.length, Home: 0, End: all.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    change(all[to], true);
  });
  setTabs();
  return { modes, tab: () => tab, byNodes(on) { if (board === on) return; board = on; setTabs(); }, paint() { if (!folded && open() === 'own') own.paint(); if (!folded && open() === 'nodes') nodes.paint(); } };
}
