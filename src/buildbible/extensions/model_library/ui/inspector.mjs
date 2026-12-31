// The model that is looked at: the window with its movements, its versions, and what can be done with the file that is chosen.
import { api, besideOf, backButton, button, el, icon, inside, link, openFile, openThing, openTool, redraw, segmented, setChildren, toast } from '/static/kit/kit.mjs';
import { modelView } from '/static/kit/model.mjs';
import { question } from '/static/kit/work.mjs';
import * as R from './rules.mjs';

const HERE = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
const SIGNS = { 'motion-studio': 'walk', 'mesh-check': 'check', textures: 'tiles', 'image-3d': 'make', effects: 'spark' };
const VERDICTS = [
  ['like', 'Принять', 'tick', 'good'],
  ['rework', 'На доработку', 'warn', 'warm'],
  ['dislike', 'Отклонить', 'close', 'bad'],
];

/** ``show(card, root, path)`` — a card of the shelf and the file to begin with; ``tools`` — [{id, title, about, opens_kept}] that open a model;
 *  ``opened(promise)`` hears of a model being loaded; ``toCard(sources, text)``, ``back()``, ``getMark(key)`` and ``onMark(key, entry)`` — what the page does. */
export function inspectorOf(project, { opened, toCard, back, getMark = () => null, marksRead = () => null, onMark = () => {} }) {
  // ``path`` — the file he has chosen himself; '' — the best file of the current version, whichever it is when the list is read anew
  const V = { card: null, root: 'product', at: 0, path: '', key: '', open: false, pair: '', forced: '', beside: false, wait: 0, tools: [], programs: [], typed: new Map(), saving: '' };
  const view = modelView({ empty: 'Выберите модель', clips: true });
  const title = el('h2', { tabindex: '-1' }), where = el('p', { class: 'ml-where' }), forms = el('div', { class: 'ml-forms' }), note = el.note({ hidden: true });
  const history = el('section', { class: 'ml-box', 'aria-label': 'Версии' }), next = el('section', { class: 'ml-box', 'aria-label': 'Отправить в инструмент' }), acts = el('section', { class: 'ml-box', 'aria-label': 'Действия' });
  const review = el('section', { class: 'ml-box ml-review', 'aria-label': 'Оценка и доработка' });
  const inner = el('div', { class: 'ml-in' }, el('div', { class: 'ml-scene' }, view.node), forms, note, el('div', { class: 'ml-boxes' }, history, el('div', { class: 'ml-column' }, next, acts)), review);
  const node = el('aside', { class: 'k-panel ml-look', 'aria-label': 'Выбранная модель' }, el('div', { class: 'ml-head' }, backButton('К моделям', { class: 'ml-back', on: back }), title, where), inner);

  const version = () => V.card.versions[V.at], file = () => R.fileOf(version(), V.path);
  const url = (path, stamp) => project.url(V.root, path, `&v=${encodeURIComponent(stamp)}`);
  const from = f => `${V.root}:${f.path}`, inViewer = f => (V.root === 'companion' ? `companion:${f.path}` : f.path);
  const modelOf = f => ({ url: url(f.path, f.pic), ext: R.extOf(f.path), resource: besideOf(f.path, path => url(path, f.pic)) });

  // ---- the window ----
  function stand() {
    const mine = file(), shown = R.twinOf(version(), mine), key = shown ? `${V.root}:${shown.pic}:${shown.path}` : `- ${mine.path}`;
    if (key === V.key) { compare(); return; }
    clearTimeout(V.wait); Object.assign(V, { key, open: false, pair: '' });
    const said = (words, act) => el('span', { class: 'ml-window' }, words, act || null);
    if (!shown) { view.clear(said(`Окно не открывает ${R.extOf(mine.path)}. Положите рядом GLB или FBX с таким же именем, и модель появится здесь.`)); return; }
    if (shown.size > R.HEAVY && V.forced !== key) {
      view.clear(said(`${R.nameOf(shown.path)} весит ${R.sizeOf(shown.size)}. `, button('Показать модель', { class: 'is-small', on: () => { V.forced = key; V.key = ''; stand(); title.focus({ preventScroll: true }); } })));
      return;
    }
    view.clear('Открываю модель…');
    V.wait = setTimeout(() => {   // whoever runs over the cards with the arrows does not load every model on the way
      const coming = view.show(modelOf(shown));
      V.open = true;
      opened(coming);
      coming.then(about => { if (key === V.key && !about) V.key = ''; });   // what did not open is tried again
      compare();
    }, 160);
  }
  /** The fresh version beside the one that is looked at, once that one is in the window. What stands there already is not loaded again. */
  function compare() {
    const other = V.open && V.beside && V.at && R.twinOf(V.card.versions[0], R.fileOf(V.card.versions[0])), pair = other ? other.pic : '';
    if (pair === V.pair) return;
    V.pair = pair;
    view.beside(other ? modelOf(other) : null);
  }

  // ---- the versions ----
  function paintHistory() {
    const { card } = V, fresh = R.twinOf(card.versions[0], R.fileOf(card.versions[0]));
    redraw(history, () => setChildren(history, el('h3', {}, 'Версии ', el('small', {}, String(card.versions.length))),
      el('ul', {}, card.versions.map((v, i) => {
        const [name, said, look] = R.versionWords(card, i);
        return el('li', {}, el.action({ class: 'ml-version', 'data-id': `v${i}`, 'aria-pressed': String(i === V.at), title: v.files.map(f => f.path).join('\n'), on: () => choose(i) },
          el('i', { class: 'ml-dot', 'data-look': look || null }), el('span', { class: 'ml-version-name' }, name, said ? el('small', {}, said) : null), el('span', { class: 'ml-version-more' }, R.dayOf(v.time), el('small', {}, R.formsOf(v).join(' ')))));
      })),
      V.at && fresh ? button('Сравнить со свежей', { class: 'is-small', 'aria-pressed': String(V.beside), title: 'Обе встанут рядом под одной камерой, свежая — справа', on: () => { V.beside = !V.beside; paintHistory(); compare(); } }, 'layers') : null));
  }
  function choose(i) { V.at = i; V.path = i ? R.fileOf(version()).path : ''; if (!i) V.beside = false; paint(); }

  // ---- what can be done with it ----
  function paintNext() {
    const f = file(), t = V.card.thing, tools = R.toolsFor(V.tools, V.root, f.path);
    const paint = /\.(glb|gltf|obj)$/i.test(f.path);
    next.hidden = !inside() || !(tools.length || t || paint);
    redraw(next, () => setChildren(next, el('h3', {}, 'Открыть в инструменте'), el('div', { class: 'ml-acts' },
      paint ? button('UV и PBR', { class: 'is-small', 'data-id': 'textures', on: () => openTool('textures', project.id, { open: from(f) }) }, 'tools') : null,
      tools.map(x => button(x.title, { class: 'is-small', title: x.about, 'data-id': x.id, on: () => openTool(x.id, project.id, { open: from(f) }) }, SIGNS[x.id] || 'tools')),
      t ? button('Досье', { class: 'is-small', title: `Всё о «${t.name}» на одной странице`, on: () => openTool('dossier', project.id, { card: t.id || t.source }) }, 'dossier') : null)));
  }
  function paintActs() {
    const f = file(), t = V.card.thing, programs = HERE ? V.programs.map(p => [p, R.sourceOf(version(), f, p)]).filter(([, source]) => source) : [];
    redraw(acts, () => setChildren(acts, el('h3', {}, 'Файл'), el('div', { class: 'ml-acts' },
      programs.map(([p, source]) => button(`Открыть в ${p.title}`, { class: 'ml-main', title: `Откроется ${R.nameOf(source.path)}`, 'data-id': p.id, on: ev => outside(ev.currentTarget, source, p) }, 'cube')),
      HERE ? button('Показать в папке', { class: 'is-small', title: f.path, on: ev => outside(ev.currentTarget, f) }, 'folder') : null,
      inside() && R.opens(f.path) ? button('Большое окно', { class: 'is-small', title: 'Просмотр Студии: каркас поверх материалов, развёртка, сравнение с любым файлом', on: () => openFile(project.id, inViewer(f)) }, 'full') : null,
      el('a', { class: 'k-btn is-small', href: url(f.path, f.pic), download: R.nameOf(f.path) }, icon('down'), 'Скачать'),
      inside() ? button('В карточку вещи', { class: 'is-small', title: t ? `Сейчас файл у вещи «${t.name}»` : 'Положить файл в карточку вещи проекта', on: () => toCard([{ from: from(f), role: 'model', label: '' }], R.nameOf(f.path)) }, 'dossier') : null),
      t?.id && inside() ? link(`Карточка «${t.name}»`, () => openThing(project.id, t.id)) : null));
  }
  /** Opens the file in a program of this computer or in its folder. A busy computer is not an error: he is asked. */
  async function outside(press, f, program = null, anyway = false) {
    press.disabled = true;
    try {
      const done = await project.post('/open-outside', { root: V.root, path: f.path, ...(program ? { program: program.id, anyway } : {}) });
      if (program) toast(done.copy ? `${done.opened} запускается с копией файла: то, что хранит BuildBible, не меняется` : `${done.opened} запускается: окно появится на этом компьютере`);
    } catch (e) {
      if (e.status === 409 && program) {
        if (await question(`Открыть ${program.title} сейчас?`, e.message, [['yes', 'Всё равно открыть', 'is-go']])) await outside(press, f, program, true);
      } else toast(e.message, true);
    }
    press.disabled = false;
  }

  // ---- owner verdict and rework comment ----
  /** ``verdict`` null — the one there is. A mark may be given before the kept ones have come: a field he has not touched is not an empty comment. */
  async function saveReview(key, f, verdict, statusEl) {
    V.saving = key;
    if (statusEl) { statusEl.textContent = 'Сохраняю…'; statusEl.className = 'ml-review-status'; }
    try {
      await marksRead();
      const kept = getMark(key), text = (V.typed.get(key) ?? kept?.comment ?? '').trim();
      const { entry } = await project.act('review-board', 'save_verdict', {
        project_id: project.id,
        item_key: key,
        root: V.root,
        path: f.path,
        kind: 'model',
        verdict: verdict ?? kept?.verdict ?? '',
        comment: text,
        seen_modified: f.time,
      });
      V.typed.delete(key);
      onMark(key, entry);
      if (V.saving === key) V.saving = '';
      if (statusEl) { statusEl.textContent = 'Сохранено'; statusEl.className = 'ml-review-status is-ok'; }
      paintReview();
    } catch (e) {
      if (V.saving === key) V.saving = '';
      if (statusEl) { statusEl.textContent = `Не сохранилось: ${e.message}`; statusEl.className = 'ml-review-status is-bad'; }
      toast(`Не сохранилось: ${e.message}`, true);
    }
  }
  function paintReview() {
    const f = file(), key = from(f), saved = getMark(key);
    const chosen = saved?.verdict || '';
    const comment = el('textarea', {
      class: 'k-input ml-comment',
      rows: 2,
      maxlength: 2000,
      placeholder: 'Что доработать в этой модели…',
      'aria-label': `Комментарий для доработки: ${R.nameOf(f.path)}`,
      value: V.typed.get(key) ?? saved?.comment ?? '',
    });
    const status = el('span', { class: 'ml-review-status', role: 'status' }, saved?.updated_at ? `Обновлено ${R.dayOf(Date.parse(saved.updated_at) / 1000)}` : '');
    const saveBtn = button('Сохранить', { class: 'is-small is-go', on: () => saveReview(key, f, null, status) });
    const btns = VERDICTS.map(([vid, label, sign, look_]) => button(label, {
      class: 'ml-verdict',
      'data-id': vid,
      'data-look': look_,
      'aria-pressed': String(chosen === vid),
      on: () => saveReview(key, f, chosen === vid ? '' : vid, status),
    }, sign));
    comment.addEventListener('input', () => { V.typed.set(key, comment.value); if (status.classList.contains('is-ok')) { status.textContent = ''; status.className = 'ml-review-status'; } });
    comment.addEventListener('keydown', ev => { if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter' && !ev.isComposing) { ev.preventDefault(); saveReview(key, f, null, status); } });
    review.hidden = !project.id;
    redraw(review, () => setChildren(review,
      el('h3', {}, 'Оценка и доработка', saved?.comment || chosen ? el('small', {}, R.nameOf(f.path)) : null),
      el('div', { class: 'ml-verdicts', role: 'group', 'aria-label': 'Оценка модели' }, btns),
      comment,
      el('div', { class: 'ml-review-row' }, saveBtn, status, el('span', { class: 'ml-review-status' }, 'Ctrl+Enter — сохранить')),
    ));
  }

  function paint() {
    const v = version(), f = file(), all = R.formsOf(v), t = V.card.thing;
    title.textContent = R.nameOf(f.path); title.title = title.textContent;
    where.textContent = [t && [t.name, t.kind].filter(Boolean).join(', '), R.folderOf(f.path), R.sizeOf(f.size)].filter(Boolean).join(' • ');
    forms.hidden = v.files.length < 2;
    redraw(forms, () => setChildren(forms, v.files.length < 2 ? null : segmented('Какой файл этой версии', v.files.map(x => [x.path, all.length === v.files.length ? R.extOf(x.path).slice(1).toUpperCase() : R.nameOf(x.path), null, x.path]), f.path, path => { V.path = path; paint(); }, { class: 'is-free' })));
    const twin = R.twinOf(v, f);
    note.textContent = twin && twin !== f ? `В окне ${R.nameOf(twin.path)}: ${R.extOf(f.path)} окно не открывает.` : ''; note.hidden = !note.textContent;
    stand(); paintHistory(); paintNext(); paintActs(); paintReview();
  }

  if (HERE) api('/api/programs/openers').then(got => { V.programs = got.programs; if (V.card) paintActs(); }, () => { /* the button is not offered */ });
  return {
    node,
    focus: () => title.focus({ preventScroll: true }),
    tools(list) { V.tools = list; if (V.card) paintNext(); },
    refreshReview() { if (V.card) paintReview(); },
    show(card, root, path = '') {
      node.hidden = !card;
      if (!card) { clearTimeout(V.wait); Object.assign(V, { card, key: '', open: false, pair: '' }); view.clear(); return; }
      const asked = path || (root === V.root ? V.path : ''), at = card.versions.findIndex(v => v.files.some(f => f.path === asked));
      if (root !== V.root || at < 0 && card.key !== V.card?.key) inner.scrollTop = 0;
      Object.assign(V, { card, root, at: Math.max(at, 0), path: at < 0 ? '' : asked, beside: V.beside && at > 0 });
      paint();
    },
  };
}
