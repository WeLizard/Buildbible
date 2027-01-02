// The row over the workshop: which effect is in work, back and on, and where it goes from here. Its windows: the library, «Для движка».
import { button, el, icon, inside, number, relabel, segmented, setChildren, toast, when, windowOf } from '/static/kit/kit.mjs';
import { toThing } from '/static/kit/work.mjs';
import { partDoc, partsOf } from './aim.mjs';
import * as R from './rules.mjs';
import { thumbnails } from './thumbnails.mjs';

export function topRow(app) {
  const title = el.textBox({ 'aria-label': 'Название эффекта', maxlength: 80, spellcheck: 'false', on: { input: () => app.rename(title.value), keydown: ev => { if (ev.key === 'Enter') title.blur(); } } });
  const standing = el('small', { role: 'status' }), file = el.file({ accept: '.json,application/json', hidden: true });
  file.addEventListener('change', () => { if (file.files[0]) app.bring(file.files[0]); file.value = ''; });
  const back = button('', { class: 'is-sign', title: 'Отменить (Ctrl+Z)', 'aria-label': 'Отменить', on: () => app.step(false) }, 'undo'), on = button('', { class: 'is-sign', title: 'Вернуть (Ctrl+Shift+Z)', 'aria-label': 'Вернуть', on: () => app.step(true) }, 'redo');
  const save = button('Сохранить', { class: 'is-yes', title: 'Сохранить в библиотеку проекта (Ctrl+S)', on: () => app.save() }, 'save'), engine = button('Для движка', { class: 'ef-compact', 'aria-label': 'Для движка', title: 'Один файл с описанием и картинками', on: () => toEngine(app) }, 'cube');
  const out = button('В файл', { class: 'ef-compact', 'aria-label': 'В файл', title: 'Описание эффекта без картинок, .vfx.json', on: () => download() }, 'down');
  const film = button('Кадры и ролик', { class: 'ef-compact', 'aria-label': 'Кадры и ролик', title: 'Ролик с прозрачностью, обычный ролик или кадры PNG', on: () => app.film() }, 'film');
  const node = el('div', { class: 'ef-top' },
    el('div', { class: 'ef-title' }, title, button('', { class: 'is-sign', title: 'Мои эффекты и файлы проекта', 'aria-label': 'Открыть другой эффект', on: () => shelf(app) }, 'unfold')), standing,
    el('div', { class: 'ef-acts' }, el('span', { class: 'ef-pair' }, back, on), button('Новый', { class: 'ef-compact', 'aria-label': 'Новый эффект', title: 'Новый эффект', on: () => app.fresh() }, 'plus'), button('Из файла', { class: 'ef-compact', 'aria-label': 'Открыть из файла', title: 'Открыть из файла', on: () => file.click() }, 'folder'), file, out, engine, save));

  function download() {
    const effect = app.asFile(), url = URL.createObjectURL(new Blob([`${JSON.stringify(effect, null, 1)}\n`], { type: 'application/json' }));
    el('a', { href: url, download: `${effect.name}.vfx.json` }).click(); setTimeout(() => URL.revokeObjectURL(url), 60000);
  }

  return { node, controls: { title, standing, back, on, save, out, engine, film }, paint() {
    const doc = app.work, seen = app.now(), empty = !seen.effect.layers.length;
    if (document.activeElement !== title || title.value !== doc.title) title.value = app.trial && (app.trial.part || !app.locked()) ? app.trial.title : doc.title;
    title.disabled = app.locked();
    standing.textContent = app.trial?.part ? 'часть выстрела' : app.trial && !app.locked() ? 'рецепт' : R.standing(doc, app.dirty);
    back.disabled = Boolean(app.trial) || !app.steps.canBack; on.disabled = Boolean(app.trial) || !app.steps.canOn;
    out.disabled = engine.disabled = film.disabled = empty;
    save.disabled = app.saving || Boolean(app.trial?.part) || (doc.id && !app.dirty && !app.trial) || (empty && !app.dirty);
  } };
}

/** The window «Эффекты проекта»: what was made here, version by version, and the files that lie in the project. */
function shelf(app) {
  const panel = savedEffects(app, () => dialog.close());
  const dialog = windowOf('Эффекты проекта', [panel.node]);
  dialog.addEventListener('close', () => panel.dispose());
  panel.paint();
}

export function savedEffects(app, close = () => {}) {
  const search = el.search({ class: 'k-input', placeholder: 'Название', 'aria-label': 'Найти эффект' }), list = el('div', { class: 'ef-own' }), gone = new Map(), previews = thumbnails(app, list);
  const picture = () => el('canvas', { class: 'ef-thumb', 'aria-hidden': 'true' });
  window.addEventListener('pagehide', event => { if (!event.persisted) previews.dispose(); });
  const fits = e => !search.value.trim() || `${e.title} ${e.name || ''} ${e.file || ''}`.toLowerCase().includes(search.value.trim().toLowerCase());
  const go = (key, version) => { close(); app.openAside(key, version); };
  const mark = e => (app.work.key === e.key ? 'true' : null);
  function own(e) {
    if (gone.has(e.id)) return el('li', { class: 'k-row' }, el('span', { class: 'k-note' }, `«${e.title}» убран из библиотеки`), button('Вернуть', { class: 'is-small', on: () => put('restore', e) }, 'undo'));
    const versions = app.work.id === e.id && app.work.versions.length > 1 ? app.work.versions : null;
    return el('li', { class: 'k-row' }, el.action({ class: 'k-row-main', 'data-id': e.key, 'aria-current': mark(e), on: () => go(e.key) }, picture(), el('span', {}, e.title), el('small', {}, `версия ${e.version}, ${when(e.at)}${e.by === 'owner' ? '' : ', сохранил агент'}`)),
      versions ? el.dropdown({ class: 'ef-version', 'aria-label': 'Открыть версию', on: { change: ev => go(e.key, Number(ev.target.value)) } }, versions.map(v => el.option({ value: v.v, selected: v.v === app.work.version }, `версия ${v.v}, ${when(v.at)}`))) : null,
      button('', { class: 'is-small is-sign', title: 'Убрать из библиотеки', 'aria-label': `Убрать «${e.title}»`, on: () => put('remove', e) }, 'trash'));
  }
  async function put(action, e) {
    try {
      await app.act(action, { id: e.id });
      const doc = app.work, was = gone.get(e.id);
      // the one in work stays on the scene, only it is kept nowhere now; brought back, it is what it was
      if (action === 'remove') { const { id, key, versions, named, saved } = doc; gone.set(e.id, { ...e, doc: id === e.id && doc, held: { id, key, versions, named, saved } }); if (id === e.id) Object.assign(doc, { id: '', key: '', versions: [], named: true, saved: '' }); }
      else { gone.delete(e.id); if (was?.doc === doc && !doc.id) Object.assign(doc, was.held); }
      app.weigh(); await app.load(); draw();
    } catch (x) { toast(x.message, true); }
  }
  function draw() {
    const data = app.data, made = data ? [...data.own, ...[...gone.values()].filter(e => !data.own.some(o => o.id === e.id))].filter(fits) : [], files = data ? data.files.filter(fits) : [];
    setChildren(list, !data ? el('p', { class: 'k-bad' }, app.failed || 'Библиотека ещё читается') : null,
      made.length ? [el('h3', {}, 'Сделано здесь'), el('ul', { class: 'k-list' }, made.map(own))] : null,
      files.length ? [el('h3', {}, 'Файлы проекта'), el('ul', { class: 'k-list' }, files.map(f => el('li', { class: 'k-row' }, el.action({ class: 'k-row-main', 'data-id': f.key, 'aria-current': mark(f), on: () => go(f.key) }, picture(), el('span', {}, f.title), el('small', {}, `${f.file}, ${when(f.at)}`)))))] : null,
      data && !made.length && !files.length ? el.note({}, search.value.trim() ? 'С таким названием ничего нет.' : 'Своих эффектов пока нет. Возьмите рецепт слева и сохраните.') : null);
    previews.refresh();
  }
  search.addEventListener('input', draw);
  const node = el('div', { class: 'ef-layout-saved' }, search, list);
  let loaded, selection = '';
  return { node, dispose: () => previews.dispose(), paint() {
    const mark = JSON.stringify([app.work.key, app.work.version, app.work.versions.length, app.failed]);
    if (loaded === app.data && selection === mark) return;
    loaded = app.data;
    selection = mark;
    draw();
  } };
}

/** The window «Для движка»: the name the engine calls the effect by, the file, and the way of the file into the card of a thing. */
function toEngine(app) {
  const doc = () => app.now(), name = el.textBox({ value: R.engineName(doc()), placeholder: 'по названию', 'aria-label': 'Имя в движке', maxlength: 100, spellcheck: 'false', disabled: app.locked() });
  const told = el('div', { class: 'ef-told', role: 'status' }), engine = app.data?.engine;
  const go = button('Собрать файл', { class: 'is-yes', on: () => build() }, 'cube'), pack = doc().packed, shots = Object.keys(doc().effect.kits || {}).filter(id => doc().effect.kits[id].flight);
  let apart = false;
  const how = segmented('Что собрать', [['whole', 'Весь выстрел'], ['parts', 'Каст, полёт, попадание']], 'whole', v => { apart = v === 'parts'; relabel(go, apart ? 'Собрать файлы' : 'Собрать файл'); });
  windowOf('Для движка', [
    el.field('Имя в движке', name),
    el.note({}, 'Под этим именем эффект зовут код и сцена. Латинские буквы, цифры, точка, дефис и подчёркивание.'),
    doc().effect.layers.some(l => l.flow) ? el.note({}, 'В файле есть граф частиц flow/1. Для воспроизведения нужен движок с поддержкой этих нод. Для плоских кадров выбери «Атлас».') : null,
    pack && !app.dirty ? el.note({}, pack.same ? `В проекте уже лежит такая же сборка: ${pack.path}` : `В проекте уже лежит сборка ${pack.path}, но эффект в ней другой.`) : null,
    shots.length ? el.group('Что собрать', how, el.note({}, 'Снаряд в игре летит сам, по месту и цели. Для этого нужны три отдельных файла: каст играет один раз, полёт идёт по кругу, попадание играет там, куда снаряд попал.')) : null,
    told, el.actions(go)], { class: 'ef-engine' });
  const say = (...words) => setChildren(told, ...words);

  async function run(params) {
    const job = await app.project.watch((await app.project.start({ operation: R.ENGINE, inputs: {}, params })).id);
    if (job.status !== 'preview') throw new Error(job.error || 'Файл не собрался');
    return job;
  }
  /** A line for a file that is ready. */
  function made(job, title) {
    const made_ = app.project.made(job, 'bundle', title), file = job.outputs.bundle, called = made_.path.split('/').pop();
    return [el('p', { class: 'ef-made' }, icon('tick', 16), el('span', {}, `${called}${file.size ? `, ${number(file.size / 1024, 0)} КБ` : ''}`)),
      el('div', { class: 'ef-acts' }, el('a', { class: 'k-btn is-small', href: made_.url, download: called }, icon('down'), 'Скачать'),
        inside() ? button('В карточку вещи', { class: 'is-small', on: () => toThing(app.project, [{ root: 'companion', path: made_.path, role: 'effect', label: title }], title, words => told.append(el.note({}, words))) }, 'dossier') : null)];
  }
  async function build() {
    const want = name.value.trim(), now = doc();
    if (want && !R.NAME.test(want)) { say(el('p', { class: 'k-bad' }, 'В имени для движка — только латинские буквы, цифры, точка, дефис и подчёркивание.')); return; }
    go.disabled = true; say(el.note({}, 'Собираю…'));
    try {
      if (apart || now.part) {
        const name_ = want || R.engineName(now), parts = now.part ? [now] : shots.flatMap((id, i) => partsOf(now.effect, id).map(([part]) => partDoc({ ...now, name: shots.length > 1 ? `${name_}_${i + 1}` : name_, named: true }, id, part))), lines = [];
        for (const one of parts) { const { part, ...given } = { ...one, name: now.part ? name_ : one.name }; lines.push(made(await run({ given: { title: given.title, home: given.home || '', effect: { ...given.effect, name: given.name } } }), given.title)); }
        say(lines); return;
      }
      if (want !== R.engineName(now)) { if (app.trial && !app.locked()) app.adopt(); if (doc() === app.work) { Object.assign(app.work, { name: want, named: Boolean(want) }); app.weigh(); } }
      if (doc() === app.work && (app.dirty || !app.work.key) && !(await app.save())) { say(); return; }
      name.value = R.engineName(doc());
      const source = doc();
      say(made(await run({ effect: source.key, ...(source.id ? { version: source.version } : {}) }), source.title),
        engine && engine.family === 'buildbible' ? el.note({}, 'Это архив: внутри описание, слои и картинки. Готового загрузчика для движка в проекте не нашлось.') : null);
    } catch (e) { say(el('p', { class: 'k-bad' }, e.message)); } finally { go.disabled = false; }
  }
  name.addEventListener('keydown', ev => { if (ev.key === 'Enter') { ev.preventDefault(); build(); } });
}
