// The model that is looked at: the window with its box, its count on the line of the budget, its size against the card and its maps.
import { besideOf, backButton, button, el, icon, inside, openFile, redraw, setChildren } from '/static/kit/kit.mjs';
import { modelView } from '/static/kit/model.mjs';
import * as R from './rules.mjs';

const HERE = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
const OWN = 0x6fd3dc, CARD = 0xf0b24a;

/** ``show(found, data, busy)`` — a model with its object, or null; ``busy(on)`` — a measurement goes on; ``measure(path)``, ``back()``, ``enlarge()`` — what the page does.
 *  ``lend(place, changed)`` gives the window with the model to a larger place, ``changed`` hears of every other model in it, and before it — ``changed(true)``: the one that
 *  stands there is about to go; ``takeBack()`` returns it. */
export function inspectorOf(project, { measure, back, enlarge }) {
  const V = { found: null, data: null, busy: false, file: null, key: '', about: null, forced: '', failed: false, near: null, card: null, wait: 0, note: '', sized: true, facts: false, others: false, lent: null, opening: false, dressed: null, worn: null, tried: null, tries: 0 };
  const view = modelView({ empty: 'Выберите модель', channelled: () => paintMaps() });

  // ---- the box round the model ----
  const tag = el('div', { class: 'mc-size', hidden: true }), sizes = button('Габарит', { class: 'is-small', title: 'Рамка по габариту модели', 'aria-pressed': 'true', hidden: true, on: () => { V.sized = !V.sized; sizes.setAttribute('aria-pressed', String(V.sized)); paintBox(); } }, 'cube');
  view.over.append(tag); view.extra.append(sizes);
  let boxes = null;
  function dropBox() {
    boxes?.traverse(o => { o.geometry?.dispose(); o.material?.dispose(); });
    if (boxes && view.scene) view.scene.stage.onFrame = null;
    boxes?.removeFromParent(); boxes = null; tag.hidden = true;
  }
  function paintBox() {
    dropBox();
    const scene = view.scene, m = V.found?.model;
    sizes.hidden = !scene || Boolean(V.lent);
    if (!scene || !m || !V.sized || V.lent) return;
    const { stage, lib } = scene, T = lib.THREE, box = stage.bounds(0);
    if (box.isEmpty()) return;
    const size = box.getSize(new T.Vector3()).max(new T.Vector3(1e-4, 1e-4, 1e-4)), mid = box.getCenter(new T.Vector3()), card = R.cardBox(m), span = Math.max(size.x, size.y, size.z);
    const edges = (k, material) => {
      const solid = new T.BoxGeometry(size.x * k, size.y * k, size.z * k), lines = new T.LineSegments(new T.EdgesGeometry(solid), material);
      solid.dispose(); lines.position.set(mid.x, box.min.y + size.y * k / 2, mid.z);
      return lines;
    };
    boxes = new T.Group();
    const sides = new T.Mesh(new T.BoxGeometry(size.x, size.y, size.z), new T.MeshBasicMaterial({ color: OWN, transparent: true, opacity: .045, side: T.DoubleSide, depthWrite: false }));
    sides.position.copy(mid);
    boxes.add(sides, edges(1, new T.LineBasicMaterial({ color: OWN, transparent: true, opacity: .85 })));
    if (card) boxes.add(edges(card, new T.LineDashedMaterial({ color: CARD, dashSize: span * card / 26, gapSize: span * card / 40, depthTest: false })).computeLineDistances());
    stage.slots[0].helpers.add(boxes);
    const me = m.measure?.dimensions, own = me && V.file === m ? me : [size.x, size.z, size.y];
    setChildren(tag, el('span', {}, R.sizeWords(own)), m.scale?.off ? el('span', { class: 'is-card' }, `по карточке ${R.metres(m.scale.card_m)}`) : null);
    tag.title = 'Ширина × глубина × высота'; tag.hidden = false;
    // the words stand to the right of the box at its foot, whichever way it is turned
    const corners = [0, 1, 2, 3, 4, 5, 6, 7].map(i => new T.Vector3(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z)), at = new T.Vector3();
    stage.onFrame = () => {
      const w = view.over.clientWidth, h = view.over.clientHeight;
      let x = -Infinity, y = -Infinity;
      for (const c of corners) { at.copy(c).project(stage.camera); x = Math.max(x, (at.x + 1) / 2 * w); y = Math.max(y, (1 - at.y) / 2 * h); }
      tag.style.transform = `translate(${Math.round(Math.max(8, Math.min(x + 8, w - tag.offsetWidth - 8)))}px, ${Math.round(Math.max(46, Math.min(y - tag.offsetHeight, h - tag.offsetHeight - 8)))}px)`;
    };
  }
  /** The box of the card may be larger than the model: the camera steps back until both are in the window. The card may also come later, with the measurement. */
  function stepBack() {
    const k = V.found && R.cardBox(V.found.model), scene = view.scene;
    if (!scene || k === V.card) return;
    V.card = k;
    const { stage, lib } = scene, box = stage.bounds(0), target = stage.controls.target, far = k > 1 ? k * 1.12 : 1;
    V.near ||= { away: stage.camera.position.clone().sub(target), target: target.clone() };   // how the scene itself has framed the model
    target.copy(V.near.target);
    if (far > 1) target.setY(box.min.y + box.getSize(new lib.THREE.Vector3()).y * k / 2);
    stage.camera.position.copy(target).addScaledVector(V.near.away, far); stage.controls.update();
    stage.home = { position: stage.camera.position.clone(), target: target.clone() };
  }

  // ---- the model in the window ----
  const said = (words, act) => el('span', { class: 'mc-window' }, words, act || null);
  function stand() {
    if (V.tried) return;   // another model is tried on: this one waits for ``again``
    const { object, model } = V.found, file = R.twinOf(object, model), key = file ? R.standsAs(file, model) : `- ${model.path}`;
    V.file = file;
    if (key === V.key && !V.failed) { stepBack(); paintBox(); return; }   // what did not open is tried again
    clearTimeout(V.wait); dropBox(); Object.assign(V, { key, about: null, failed: false, near: null, card: null, note: '', worn: null, opening: false, dressed: null }); sizes.hidden = true;
    V.lent?.(true);
    const say = words => { view.clear(words); V.lent?.(); };
    if (!file) { say(said(`Окно не открывает .${model.format}. Сохраните рядом GLB или FBX с таким же именем, и модель появится здесь.`)); return; }
    if (file.bytes > R.HEAVY && V.forced !== key) {
      say(said(`${R.fileOf(file.path)} весит ${R.megabytes(file.bytes)}. `, button('Показать модель', { class: 'is-small', on: () => { V.forced = key; V.key = ''; stand(); title.focus({ preventScroll: true }); } })));
      return;
    }
    V.opening = true; say('Открываю модель…');
    V.wait = setTimeout(() => open(file, key), 160);   // whoever runs over the list with the arrows does not load every model on the way
  }
  async function open(file, key) {
    const about = await view.show({ url: project.url('product', file.path, `&v=${file.stamp}`), ext: `.${file.format}`, resource: besideOf(file.path, path => project.url('product', path, `&v=${file.stamp}`)) });
    if (key !== V.key) return;
    V.opening = false;
    if (!about) { V.failed = true; V.lent?.(); return; }
    V.about = about; V.dressed = about.dressed.then(async () => { if (key === V.key && view.maps) { await dress(key); paintMaps(); } });
    stepBack(); paintBox(); V.lent?.();
  }
  const own = () => (view.maps ? Object.assign({}, ...view.maps.materials.map(m => view.maps.own(m))) : {});
  /** A model without maps of its own wears the files that lie beside it: so it is seen the way it is meant. */
  async function dress(key) {
    const { files, down } = R.wornOf(V.found.model), any = Object.keys(files).length > 0;
    if (Object.keys(own()).length) return;
    if (!any) { V.note = 'Карт нет: на модели ровный цвет.'; return; }
    if (!view.maps.unfolds) { V.note = 'У модели нет развёртки: карты на неё не лягут.'; return; }
    if (view.maps.materials.length > 1) { V.note = 'Материалов у модели несколько, и к какому относятся карты, по именам не видно. Поэтому здесь ровный цвет.'; return; }
    try {
      const on = await view.maps.wear(Object.fromEntries(Object.entries(files).map(([slot, path]) => [slot, project.url('product', path, `&v=${R.stampOf(V.found.model, path)}${HERE ? '' : '&small=1024'}`)])), { down });
      if (on && key === V.key) { V.note = 'На модели — карты из файлов рядом.'; V.worn = { files, down }; }
    } catch (e) { if (key === V.key) V.note = `Карты из файлов рядом не надеты: ${e.message}`; }
  }

  // ---- the words about it ----
  const title = el('h2', { tabindex: '-1' }), where = el('p', { class: 'mc-where' }), note = el.note({ class: 'mc-note', hidden: true });
  const budget = el('div', { class: 'mc-budget' }), maps = el('section', { class: 'mc-maps', 'aria-label': 'Карты материала' }), numbers = el('div'), acts = el('div', { class: 'mc-acts' });
  const home = el('div', { class: 'mc-scene' }, view.node), inner = el('div', { class: 'mc-in' }, home, note, budget, maps, numbers), node = el('aside', { class: 'k-panel mc-look', 'aria-label': 'Выбранная модель' },
    el('div', { class: 'mc-head' }, backButton('К списку', { class: 'mc-back', on: back }), title, where), inner, acts);

  function paintBudget() {
    const { object, model: m } = V.found, unit = R.unitOf(V.data), v = m.verdict, [words, sign, hint] = R.stateWords(m), line = R.gauge(v), [state, size] = R.scaleWords(object, m), status = R.statusWords(V.data.rules.status);
    const count = R.countOf(m, unit), me = m.measure?.state === 'measured' ? m.measure : null;
    redraw(budget, () => setChildren(budget,
      el('div', { class: 'mc-sum' }, el('b', {}, line ? `${count.slice(0, -unit.length)}/ ${v.max.toLocaleString('ru-RU')} ${unit}` : count || 'Полигоны не посчитаны'),
        el('span', { class: 'mc-badge', 'data-state': R.stateOf(m), title: hint }, sign ? icon(sign, 13) : null, words)),
      line ? el('div', { class: 'mc-gauge', 'data-state': v.state, role: 'img', 'aria-label': `${count}: ${words}. ${R.tierWords(m.tier, unit)}` }, el('i', { style: `width:${line.fill}%` }), line.min === null ? null : el('s', { style: `left:${line.min}%`, title: 'минимум' }), line.max === null ? null : el('s', { style: `left:${line.max}%`, title: 'предел' })) : null,
      el.note({}, R.tierWords(m.tier || object.tier, unit)),
      el('div', { class: 'mc-tags' }, el('span', { class: 'mc-badge', 'data-state': { ok: 'ok', off: 'under' }[state] || '' }, state ? icon(state === 'ok' ? 'tick' : 'warn', 13) : null, size),
        status ? el('span', { class: 'mc-badge' }, status) : null, me ? el('span', { class: 'mc-badge' }, `сеток: ${me.meshes}`) : null, el('span', { class: 'mc-badge' }, `${m.format.toUpperCase()}, ${R.megabytes(m.bytes)}`)),
      R.remarksOf(object, m).map(x => el('p', { class: 'mc-remark' }, icon('warn', 14), el('span', {}, x)))));
  }

  function mapTile(x) {
    const channel = R.channelOf(x.id), there = Boolean(x.path || x.inside), on = view.maps?.wearing().includes(channel) || false, wearer = x.inside && view.maps.materials.find(m => view.maps.own(m)[channel]);
    const src = wearer ? view.maps.picture(wearer, channel, 128) : x.path ? project.url('product', x.path, `&small=128&v=${R.stampOf(V.found.model, x.path)}`) : '';
    const press = on ? () => view.channel(view.shown === channel ? '' : channel) : x.path && inside() ? () => openFile(project.id, x.path) : null;
    const from = R.placeOf(x, V.file === V.found.model ? undefined : `в ${R.fileOf(V.file?.path)}`);
    return el('li', {}, el(press ? 'button' : 'span', { ...(press ? { type: 'button', on: press, 'aria-pressed': on ? String(view.shown === channel) : null } : {}), class: `mc-map${there ? '' : ' is-none'}`, 'data-id': x.id,
      title: `${x.hint}${x.path ? `. ${x.path}` : ''}${press ? `. ${on ? 'Нажмите, и карта покажется на модели' : 'Нажмите, и файл откроется'}` : ''}` },
    el('span', { class: 'mc-map-pic' }, src ? el('img', { src, alt: '', loading: 'lazy', decoding: 'async' }) : null), el('span', { class: 'mc-map-words' }, el('b', {}, x.label), el('small', {}, from)), there ? icon('tick', 14) : null));
  }
  function paintMaps() {
    if (!V.found) return;
    const m = V.found.model, same = V.file === m, all = R.mapsOf(m, V.data.slots, own()), others = R.otherFiles(m, V.data.slots), twin = V.file && !same ? `В окне ${R.fileOf(V.file.path)}: .${m.format} окно не открывает.` : '';
    note.textContent = [twin, V.note].filter(Boolean).join(' '); note.hidden = !note.textContent;
    redraw(maps, () => setChildren(maps, el('h3', {}, 'Карты материала ', el('small', {}, `${all.filter(x => x.path || x.inside).length} из ${all.length}`)), el('ul', {}, all.map(mapTile)),
      others.length ? el('details', { class: 'mc-more-files', open: V.others, on: { toggle: ev => { V.others = ev.currentTarget.open; } } }, el('summary', {}, `Другие картинки рядом: ${others.length}`), el('ul', {}, others.map(([name, words]) => el('li', {}, el('b', {}, name), el('small', {}, words))))) : null));
  }
  function paintNumbers() {
    const facts = R.factsOf(V.found.object, V.found.model);
    redraw(numbers, () => setChildren(numbers, facts.length ? el('details', { class: 'mc-numbers', open: V.facts, on: { toggle: ev => { V.facts = ev.currentTarget.open; } } }, el('summary', {}, 'Все числа замера'), el('dl', {}, facts.map(([name, value]) => [el('dt', {}, name), el('dd', {}, value)]))) : null));
  }
  function paintActs() {
    const m = V.found.model;
    redraw(acts, () => setChildren(acts, button(V.busy ? 'Идёт замер' : m.measure ? 'Замерить заново' : 'Замерить', { 'aria-disabled': V.busy ? 'true' : null, 'aria-label': 'Замерить эту модель', title: 'Программа Blender откроет только эту модель', on: () => measure(m.path) }, 'refresh'),
      inside() ? button('Открыть в просмотре', { title: 'Просмотр файла: движения, кости, другие файлы рядом', on: () => openFile(project.id, m.path) }, 'away') : null,
      V.file ? button('Осмотреть и пометить', { class: 'mc-open', title: 'Большой вид: швы, развёртка, пометки прямо на модели', on: enlarge }, 'full') : null));
  }

  return {
    node,
    focus: () => title.focus({ preventScroll: true }),
    get file() { return V.file; },
    lend(place, changed) { dropBox(); V.lent = changed; sizes.hidden = true; place.append(view.node); return view; },
    /** A model is on its way into the window. */
    get opening() { return V.opening; },
    /** The promise that the model has put on its pictures. */
    get dressed() { return V.dressed; },
    /** What stands in the window, for the one who makes another model out of it: the file, the maps beside it that it wears and the names of those it does not. */
    get source() { const { file, worn } = V, on = Object.values(worn?.files || {}); return file && { left: Object.values(R.wornOf(V.found.model).files).filter(path => !on.includes(path)).map(R.fileOf), file, url: project.url('product', file.path, `&v=${file.stamp}`), worn: worn && { down: worn.down, files: Object.entries(worn.files).map(([role, path]) => [role, { name: R.fileOf(path), url: project.url('product', path, `&v=${R.stampOf(V.found.model, path)}`) }]) } }; },
    /** A model that is not in the project yet stands in the window in the place of its own, seen from the same side: ``{model, worn: {role: File}, down}``. */
    async tryOn({ model, worn, down }) {
      const files = [model, ...Object.values(worn)].map(f => URL.createObjectURL(f)), key = `tried ${V.tries += 1}`, before = view.scene?.stage, eye = before && [before.camera.position.toArray(), before.controls.target.toArray()];
      V.tried?.forEach(url => URL.revokeObjectURL(url)); Object.assign(V, { key, tried: files }); dropBox();
      const about = await view.show({ url: files[0], ext: '.glb' });
      if (key !== V.key) return false;
      if (!about) throw Error('новая модель не открылась');
      await about.dressed;
      if (key !== V.key) return false;
      const { stage } = view.scene, roles = Object.keys(worn);
      if (eye) { stage.camera.position.fromArray(eye[0]); stage.controls.target.fromArray(eye[1]); stage.controls.update(); }
      if (roles.length && view.maps) await view.maps.wear(Object.fromEntries(roles.map((role, i) => [role, files[i + 1]])), { down });
      if (key !== V.key) return false;
      V.lent?.();
      return true;
    },
    /** The model of the project comes back. */
    again() { if (!V.tried) return; V.tried.forEach(url => URL.revokeObjectURL(url)); Object.assign(V, { tried: null, key: '' }); if (V.found) stand(); },
    takeBack() { V.lent = null; home.append(view.node); paintBox(); },
    busy(on) { V.busy = on; if (V.found) paintActs(); },
    show(found, data, busy) {
      const other = found?.model.path !== V.found?.model.path;
      Object.assign(V, { found, data, busy });
      node.hidden = !found;
      if (!found) { clearTimeout(V.wait); V.key = ''; dropBox(); view.clear(); return; }
      title.textContent = R.fileOf(found.model.path); title.title = title.textContent; where.textContent = `${found.object.name} • ${found.model.path}`;
      if (other) node.scrollTop = inner.scrollTop = 0;
      stand(); paintBudget(); paintMaps(); paintNumbers(); paintActs();
    },
  };
}
