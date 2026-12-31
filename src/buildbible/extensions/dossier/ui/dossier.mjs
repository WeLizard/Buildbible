// «Досье» (V-170, шаг 8): a shelf of the things of the project and the dossier of one of them. The page keeps nothing of its own:
// the fields are the card, the stages are the conveyor, what is missing is counted from the files (dossier/kit.py).
import { bar, button, count, el, inside, projectOf, remembered, setChildren, toast } from '/static/kit/kit.mjs';
import { pageTakes } from '/static/kit/work.mjs';
import { buildPage } from './build.mjs';
import { dossierPage } from './page.mjs';
import * as R from './rules.mjs';
import { shelfPage } from './shelf.mjs';

const asked = new URLSearchParams(location.search), project = projectOf(asked.get('project') || ''), memory = remembered(`bb-dossier:${project.id}`), root = document.getElementById('app');
let tools = null;

const app = {
  project, kept: memory.value, shelves: [],
  keep(part, value) { app.kept[part] = value; memory.keep(app.kept); },
  act: (action, payload) => project.act(R.TOOL, action, payload),
  /** ``time`` — when the file was written: another file under the same name has an address of its own. */
  url: (path, small = 0, time = 0) => project.url(R.rootOf(path), R.pathOf(path), (small ? `&small=${small}` : '') + (time ? `&at=${time}` : '')),
  shelf: id => app.shelves.find(s => s.id === id) || null,
  renamed: name => app.keep('name', name),
  chip: found => tools?.chip(count(found, 'карточка', 'карточки', 'карточек')),
  /** A thing opened from elsewhere stands on its own shelf: «назад» leads there. One reached by a link leads back to where the link was. */
  at(kind) { if (page.trail.length || kind === shelf.kind || !app.shelf(kind)) return; shelf.stand(kind); app.stood = 0; tools.stand(kind); },
  /** ``from`` — the dossier the person came from: «назад» leads there; ``tab`` — the part of the new one to stand on. */
  open(name, from = null, tab = '') { if (!page.leave()) return; page.trail = from ? [...page.trail, from] : []; show(page); page.open(name, false, tab); },
  /** The board of its build stands in the place of the dossier; «назад» leads back to it. */
  build(name, at = {}) { page.pause(); show(build); return build.open(name, at); },
  closeBuild() { const name = app.kept.build?.name || app.kept.name; build.clear(); show(page); page.open(name); },
  back() {
    if (!page.leave()) return;
    const to = page.trail.pop();
    if (to) { page.open(to.name); return; }
    app.keep('name', ''); page.clear(); show(shelf); shelf.load(true);
  },
};
const shelf = shelfPage(app), page = dossierPage(app), build = buildPage(app);

function show(part) {
  if (root.firstChild === part.node) return;
  if (root.firstChild === shelf.node) app.stood = scrollY;
  if (root.firstChild === build.node) build.clear();
  setChildren(root, part.node);
  if (part !== shelf) scrollTo(0, 0); else requestAnimationFrame(() => scrollTo(0, app.stood || 0));
}

// a file dropped or a picture pasted anywhere on an open dossier goes into its card; the browser never opens it in place of the page
if (inside()) pageTakes(() => root.firstChild === page.node, (file, all) => page.take(all.map(f => ({ file: f }))), () => toast(root.firstChild === build.node ? 'Перетащите файл на ту часть, для которой он сделан' : 'Откройте вещь: файлы кладутся в её карточку', true));

async function start() {
  if (!project.id) { setChildren(root, el('p', { class: 'ds-none' }, 'Выберите проект: досье открывается для него.')); return; }
  setChildren(root, el('p', { class: 'ds-none' }, 'Читаю карточки…'));
  let was = null;   // the shelf as it was last time: it stands until it is read
  const begin = got => {
    if (!got.enabled) { setChildren(root, el('p', { class: 'ds-none' }, 'В этом проекте нет вещей с карточками: на его пути не выбраны ни игра, ни кино, ни другое дело с персонажами и предметами. Путь выбирают на странице проекта.')); return; }
    app.shelves = got.shelves;
    tools = bar({
      modes: got.shelves.map(s => [s.id, s.title]), active: got.kind, refresh: () => (root.firstChild === build.node ? build.read() : root.firstChild === page.node ? page.read() : shelf.load(true)),
      pick: kind => { if (!page.leave()) { tools.stand(shelf.kind); return; } page.trail = []; app.keep('name', ''); page.clear(); app.stood = 0; shelf.turn(kind); show(shelf); },
      again: () => { if (root.firstChild === shelf.node || !page.leave()) return; page.trail = []; app.keep('name', ''); page.clear(); show(shelf); shelf.load(true); },
    });
    shelf.took(got);
    const name = asked.get('card') || app.kept.name;   // the Studio may have opened the page for one thing
    const built = app.kept.build;
    if (built?.name && (!asked.get('card') || built.name === name)) app.build(built.name, built);   // the page was read anew over an open build
    else if (name) { show(page); page.open(name, true); } else show(shelf);
    was = got;
  };
  const renew = got => {
    app.shelves = got.shelves;
    tools.modes(got.shelves.map(s => [s.id, s.title]));
    shelf.renew(was, got);
  };
  try {
    await shelf.wait(project.lately(R.TOOL, 'shelf', { kind: app.kept.kind || '', q: app.kept.q || '', work: app.kept.work || '' },
      (got, { same }) => { if (!same) (was && got.enabled ? renew : begin)(got); }));
  } catch (e) {
    if (was) { toast(`Полка не обновилась: ${e.message}. Здесь то, что было прочитано раньше`, true); return; }
    setChildren(root, el('div', { class: 'ds-none' }, el('p', { class: 'k-bad' }, `Досье не открылись: ${e.message}`), button('Прочитать ещё раз', { on: start })));
  }
}

start();
