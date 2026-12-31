// The large screen of one model: it stands in the middle, on the left — what is in the hand, on the right — what is shown and what has been said of
// it, in the corner — its unfolding. The window with the model is the inspector's own; it comes here and goes back.
import { backButton, button, el, fromStudio, icon, inside, number, redraw, saveToThing, setChildren } from '/static/kit/kit.mjs';
import { zipOf } from '/static/kit/zip.mjs';
import { islands } from './uv/seams.js';
import { faceColors, islandColor } from './uv/uv-measure.js';
import { GONE, SEAMS, facesCount, onSheet, placeOn, seamColours, seamLength, unfolding } from './geometry.mjs';
import { Surface, TONES } from './surface.mjs';
import { SIDES, cubeOf } from './cube.mjs';
import { mapOf } from './map.mjs';
import { marksOf } from './marks.mjs';
import { seamworkOf } from './seamwork.mjs';
import { Stopped, cutterOf } from './cutting.mjs';
import * as R from './rules.mjs';

const TINTS = [['', 'Как есть', 'Материалы самой модели'], ['islands', 'Острова', 'У каждого куска развёртки свой цвет, в углу — такой же'], ['stretch', 'Растяжение', 'Чем краснее, тем сильнее грань вытянута на развёртке: рисунок там потянется'],
  ['density', 'Плотность', 'Красное — точек картинки меньше среднего, синее — больше'], ['overlap', 'Наложения', 'Красные места лежат на развёртке друг на друге: рисунок у них общий'],
  ['pieces', 'По новым швам', 'На какие куски делят модель ваши швы. Развёртка в углу пока прежняя']];
const OPEN_EDGE = [.62, .7, .74], SIZES = [512, 1024, 2048, 4096, 8192];
const percent = v => `${number(v * 100, v < .1 && v > 0 ? 1 : 0)} %`, times = v => `${number(v, v < 10 ? 1 : 0)}×`;
const typing = node => node?.closest?.('input:not([type="range"], [type="checkbox"]), textarea, select, dialog');

/** ``window`` — the inspector, whose window with the model comes here, ``shut()`` — the page comes back, ``act(name, payload)`` asks the server, ``said(look)`` — what was
 *  said of a model has changed, ``project`` — its id. */
export function standOf({ window: inspector, shut, act, said, project }) {
  const D = { open: false, found: null, surface: null, run: 0, tool: 'turn', space: false, drawing: null, press: null, seams: true, net: false, turned: false, tint: '', size: 0, facts: null, turn: 0, flight: null, note: '', hit: null, path: '', seen: '', still: 0, busy: '', going: null, after: '', trial: null };
  const cutter = cutterOf(async mesh => (await act('flatten', { mesh })).flat);
  let view = null;

  // ---- the parts that stand still ----
  const title = el('h2', { tabindex: '-1' }), chip = el('span', { class: 'mc-badge ms-chip' }), rail = el.panel({ class: 'ms-rail', role: 'toolbar', 'aria-label': 'Что в руке', 'aria-orientation': 'vertical' });
  const place = el.panel({ class: 'ms-scene' }), panel = el('aside', { class: 'k-panel ms-panel', 'aria-label': 'Инспектор' }), foot = el.panel({ class: 'ms-foot' });
  const node = el('section', { class: 'ms', 'aria-label': 'Осмотр модели', hidden: true }, el('div', { class: 'ms-head' }, backButton('К списку', { class: 'ms-back', on: () => close() }), title, chip), rail, place, panel, foot);
  const shows = el('section', { class: 'ms-part', 'aria-label': 'Показывать' }), sheet = el('section', { class: 'ms-part', 'aria-label': 'Развёртка в числах' });
  const hint = el('p', { class: 'ms-hint' }), acts = el('div', { class: 'ms-acts' });
  setChildren(foot, hint, acts);
  const wait = el('p', { class: 'ms-wait', role: 'status', hidden: true }), ring = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  ring.setAttribute('class', 'ms-draw');
  const camera = el.dropdown({ 'aria-label': 'Камера', on: { change: () => { look(camera.value); camera.value = ''; } } }, el.option({ value: '' }, 'Камера'), SIDES.map(([id, words]) => el.option({ value: id }, words)), el.option({ value: 'corner' }, 'С угла'), el.option({ value: 'head' }, 'Голова'));
  const busy = el('p', { role: 'status' }), busyBox = el('div', { class: 'ms-busy', hidden: true }, busy, button('Остановить', { class: 'is-small', on: () => stop() }, 'close'));
  const cube = cubeOf(side => look(side)), map = mapOf({ over: hit => paintPlace(hit), go: hit => { fly(hit); choose(hit); } });
  map.node.addEventListener('sheet', () => { count(); paintSheet(); });
  const common = { get busy() { return Boolean(D.busy); }, get path() { return D.path; }, get stamp() { return D.stamp; }, project, get surface() { return D.surface; }, get view() { return view; }, act: (name, payload) => act(name, { path: D.path, ...payload }), foot: () => { D.note = ''; paintFoot(); }, tell: words => { D.note = words; paintFoot(); }, told: look_ => said(look_) };
  const seams = seamworkOf(Object.defineProperties({ propose, lines: () => D.surface && paintLines(), cut: () => { paintShows(); if (D.tint === 'pieces') paintTint(); } }, Object.getOwnPropertyDescriptors(common)));
  const marks = marksOf(Object.defineProperties({ paint: () => D.surface && paintMarks(), focus: () => title.focus({ preventScroll: true }), see: eye => { if (view?.scene) sail(eye.position, eye.target); } }, Object.getOwnPropertyDescriptors(common)));
  const result = el('section', { class: 'ms-part', 'aria-label': 'Новая развёртка', hidden: true });
  setChildren(panel, result, shows, marks.node, seams.node, sheet); ring.append(...marks.drawn, ...seams.drawn);

  // ---- what is in the hand ----
  /** ``down``, ``move``, ``up`` draw on the model, ``hover`` follows the mouse over it; a hand without ``down`` turns the model, and its click looks at a face. */
  const hands = [{ id: 'turn', words: 'Вращать', sign: 'turn', key: 'KeyV', letter: 'V', hint: 'Тяните — модель поворачивается, колесо приближает. Щёлкните по грани, чтобы узнать о ней.' }, ...marks.hands, ...seams.hands];
  const handOf = () => hands.find(h => h.id === D.tool);
  /** While the model is being cut, and on a trial, it can only be turned. */
  const locked = () => Boolean(D.busy || D.trial);
  function take(id) {
    if (!hands.some(h => h.id === id)) return;
    if (id !== 'turn' && locked()) { tell(D.trial ? 'Это проба: пометки и швы ставятся на самой модели. Вернитесь к ней.' : 'Дождитесь новой развёртки или остановите её.'); return; }
    if (D.tool !== id) handOf().leave?.();
    D.tool = id; if (D.hit) choose(null); D.note = ''; handOf().enter?.(); buttons(); paintRail(); paintFoot();
  }
  function paintRail() {
    redraw(rail, () => setChildren(rail, hands.map(h => el.action({ class: 'ms-tool', 'data-id': h.id, 'aria-pressed': String(h.id === D.tool), title: `${h.words} — ${h.letter}`, 'aria-disabled': h.id !== 'turn' && locked() ? 'true' : null, on: () => take(h.id) }, icon(h.sign, 22), el('span', {}, h.words)))));
  }
  function tell(words) { D.note = words; paintFoot(); }
  function paintFoot() {
    setChildren(hint, D.surface ? D.note || (D.trial ? 'Это проба, файл проекта прежний. Осмотрите её и заберите или вернитесь к модели.' : handOf().hint) : D.note || 'Модель открывается…');
    redraw(acts, () => setChildren(acts, !D.surface ? [] : D.trial ? ends() : [...marks.acts(D.tool), ...seams.acts(D.tool), ...steps()]));
  }
  /** What can be done with the model as it is now. */
  function steps() {
    const drawn = seams.any() || seams.waits, fix = marks.list.some(m => m.state === 'fix');
    return [button('Разрезать по швам', { class: drawn ? 'is-go' : '', 'aria-disabled': D.busy || !drawn ? 'true' : null, title: 'Модель развернётся заново по этим швам, рисунок ляжет на новую развёртку. Сначала она покажется здесь, файл проекта не изменится', on: cut }, 'scissors'),
      inside() ? button('Отдать агенту', { 'aria-disabled': D.busy || !drawn && !fix ? 'true' : null, title: 'Откроется поручение: в нём ваши пометки и швы', on: () => { if (D.busy) return; if (seams.waits) take('turn'); if (!drawn && !fix) { tell('Сначала поставьте пометку или проведите шов: иначе агенту нечего делать.'); return; } parent.postMessage({ type: 'bb-ask-agent', project, note: R.errandOf({ path: D.path, marks: marks.list, seams: seams.told }) }, location.origin); } }, 'next') : null];
  }
  /** With a tool in the hand the left button draws, so the right one turns the model. */
  function buttons() {
    const scene = view?.scene;
    if (!scene) return;
    const { MOUSE } = scene.lib.THREE, c = scene.stage.controls;
    c.mouseButtons = D.open && D.tool !== 'turn' ? { LEFT: MOUSE.ROTATE, MIDDLE: MOUSE.PAN, RIGHT: MOUSE.ROTATE } : { LEFT: MOUSE.ROTATE, MIDDLE: MOUSE.DOLLY, RIGHT: MOUSE.PAN };
    scene.stage.host.style.cursor = D.open && D.tool !== 'turn' && !D.space ? 'crosshair' : '';
  }

  // ---- the model taken apart ----
  function drop() {
    stop();
    if (D.surface && !D.trial?.shown) { marks.leave(D.path); seams.leave(); }
    D.run += 1; D.surface?.dispose(); Object.assign(D, { surface: null, facts: null, hit: null, drawing: null, press: null, flight: null });
    map.show(null);
  }
  /** The window has another model in it, the same one written anew, or none. */
  async function read() {
    drop();
    const mine = D.run, m = D.found?.model, scene = view?.scene;
    Object.assign(D, { note: '', path: m?.path || '', stamp: m?.stamp }); wait.hidden = true; paint();
    if (!scene || !m) { if (!inspector.opening) { D.note = 'Модели в окне нет.'; paintFoot(); } return; }
    const { stage } = scene, seen = stage.seenFrom('front'), root = stage.slots[0].model, me = m.measure?.state === 'measured' ? m.measure : null;
    D.turn = seen ? Math.atan2(seen.position.x - seen.target.x, seen.position.z - seen.target.z) : 0;
    stage.beforeDraw = () => D.surface?.frame(); stage.onFrame = frame; buttons();
    wait.textContent = 'Разбираю сетку…'; wait.hidden = false;
    const surface = new Surface(scene, { gltf: ['glb', 'gltf'].includes(D.found.file.format), quads: me?.faces && typeof me.quads === 'number' ? me.quads / me.faces : null });
    let whole = false, look_ = null, bad = '';
    const told = D.trial ? null : Promise.all([seams.settled(), marks.settled()]).then(() => act('look', { path: D.path })).then(r => { look_ = r; }, e => { bad = e.message; });
    try { whole = await surface.build(root, () => mine === D.run); } catch (e) { D.note = `Сетка не разобралась: ${e.message}`; }
    if (mine !== D.run) { surface.dispose(); return; }
    wait.hidden = true;
    if (!whole || !surface.parts.length) { surface.dispose(); D.note ||= whole ? 'Сеток в этом файле нет: смотреть на швы и грани не на чем.' : 'В модели больше миллиона треугольников. Её можно покрутить, но швы и пометки на такой не ставятся.'; paint(); return; }
    D.surface = surface;
    for (const part of surface.parts) { part.islands = islands(part.G, part.found); part.colours = seamColours(part.G, part.found); }
    D.length = seamLength(surface.parts); D.wrong = surface.parts.reduce((n, p) => n + p.count, 0);
    if (D.trial) D.trial.shown = true; else seams.begin(surface.parts, D.path);
    map.show(surface); D.size = 0; if (D.trial) map.turnTo(D.trial.sheet); count();
    if (D.trial && D.tint === 'pieces') D.tint = 'islands';
    paint(); paintModel(); paintTint();
    if (D.trial) return;
    await told;
    if (mine !== D.run) return;
    if (look_) { marks.take(look_); seams.come(look_); marks.come(D.path); paintMarks(); } else { seams.failed(bad); D.note = `Пометки и швы не прочитались: ${bad.replace(/[.\s]+$/, '')}. Вернитесь к списку и откройте модель ещё раз.`; paintFoot(); }
    if (D.after) { tell(D.after); D.after = ''; }
  }

  // ---- cut anew ----
  /** Something long is worked out for this model; what comes when another one stands here is thrown away. */
  async function work(words, go) {
    if (D.busy) return null;
    take('turn');
    const mine = D.going = { on: true };
    going(words);
    try { const got = await go(step => { if (mine.on) sayBusy(step); }, () => { if (!mine.on) throw new Stopped(); }); return mine.on ? got : null; } catch (e) { if (mine.on) D.note = `Не вышло: ${e.message}`; return null; } finally { if (mine.on) { D.going = null; going(''); } }
  }
  function sayBusy(now) { D.busy = now; busy.textContent = now ? `${now}…` : ''; busyBox.hidden = !now; }
  function going(now) { sayBusy(now); paintRail(); paintFoot(); seams.paint(); }
  /** At once, whatever it was busy with: what still comes of it is thrown away. */
  function stop() { if (!D.going) return; D.going.on = false; D.going = null; cutter.stop(); going(''); }
  async function propose() {
    const { parts } = D.surface, found = await work('Ищу, где резать', say => cutter.propose(parts, say));
    if (found) { D.tint = 'pieces'; seams.put(found); }
  }
  async function cut() {
    const { file } = inspector.source || {};
    if (D.busy || !file) return;
    take('turn');   // a line that was waiting is taken
    if (!seams.any()) { tell('Сначала проведите шов «Карандашом» или нажмите «Предложить швы».'); return; }
    if (file.format !== 'glb') { tell(`Здесь режется только GLB, а это ${file.format.toUpperCase()}. Швы сохранены: отдайте модель агенту, он разрежет её по ним.`); return; }
    const { surface } = D, get = async (address, as) => { const r = await fetch(address); if (!r.ok) throw Error(`файл не прочитан (${r.status})`); return r[as](); };
    let left = [];
    const made = await work('Читаю модель', async (say, still) => {
      await inspector.dressed;   // the maps beside the model are known when it wears them
      still();
      const { url, worn } = inspector.source;
      ({ left } = inspector.source);
      const bytes = await get(url, 'arrayBuffer'), files = worn ? await Promise.all(worn.files.map(async ([role, f]) => [role, { name: f.name, blob: await get(f.url, 'blob') }])) : [];
      still();   // it may have been stopped while the files were read
      if ((await act('look', { path: file.path })).stamp !== file.stamp) throw Error('файл модели с тех пор записан заново. Вернитесь к списку, обновите его и откройте модель снова.');
      still();
      return cutter.cut({ bytes, name: R.fileOf(file.path), parts: surface.parts, sizes: part => Math.max(0, ...[...new Set(part.sheet)].map(i => surface.sheets[i]?.size || 0)), worn: worn && { down: worn.down, files: Object.fromEntries(files) } }, say);
    });
    if (!made) return;
    const sheet_ = made.cut[0].sheet[0], wrong = made.cut.reduce((n, p) => n + p.count, 0), was = unfolding(onSheet(surface.parts, sheet_)), long = D.length;
    drop(); D.trial = { ...made, sheet: sheet_, was, long, wrong, left: was ? left : [] }; paint(); tell('Показываю новую развёртку…');
    try { await inspector.tryOn(made); } catch (e) { D.after = `Не вышло: ${e.message}`; back(); }
  }
  /** From the trial to the model of the project. */
  function back() { drop(); D.trial = null; paint(); inspector.again(); }
  function ends() {
    const { model, worn } = D.trial, files = [model, ...Object.values(worn)];
    const save = async () => {
      const blob = files.length === 1 ? model : zipOf(await Promise.all(files.map(async f => ({ name: f.name, data: new Uint8Array(await f.arrayBuffer()) })))), url = URL.createObjectURL(blob);
      el('a', { href: url, download: files.length === 1 ? model.name : model.name.replace(/\.\w+$/, '.zip') }).click(); setTimeout(() => URL.revokeObjectURL(url), 10_000);
    };
    return [inside() ? button('В карточку вещи', { class: 'is-go', title: 'Модель с новой развёрткой станет новой версией в карточке. Файл проекта останется прежним', on: () => saveToThing(project, [], '', { files: files.map(file => ({ file, role: '', made_from: [`product:${D.path}`] })) }) }, 'dossier') : null,
      button('Скачать', { on: save }, 'save'), backButton('Вернуться к модели', { on: back })];
  }
  fromStudio({ 'bb-saved-to-thing': ({ result }) => { if (result && D.open && D.trial) tell(`В карточке: ${result.name}, версия ${result.version}. Файл проекта прежний.`); } });
  function paintResult() {
    const t = D.trial, now = D.facts, row = (name, say) => el('tr', {}, el('th', { scope: 'row' }, name), el('td', {}, t.was ? say(t.was) : '—'), el('td', {}, now ? say(now) : '…'));
    result.hidden = !t; for (const part of [marks.node, seams.node]) part.classList.toggle('is-away', Boolean(t));
    if (!t) return;
    setChildren(result, el('h3', {}, 'Новая развёртка'), el('table', { class: 'ms-change' }, el('thead', {}, el('tr', {}, el('td'), el('th', { scope: 'col' }, 'Было'), el('th', { scope: 'col' }, 'Стало'))),
      el('tbody', {}, row('Островов', f => number(f.islands, 0)), row('Занято картинки', f => percent(f.fill)), row('Растяжение', f => `до ${times(f.worst)}`), row('Друг на друге', f => percent(f.overlap)), el('tr', {}, el('th', { scope: 'row' }, 'Длина швов'), el('td', {}, t.long ? R.metres(t.long) : '—'), el('td', {}, D.surface ? R.metres(D.length) : '…')))),
    t.more > 0 ? el.note({}, `Добавлены надрезы, всего ${R.metres(t.more)}: без них кусок не ложился на плоскость.${t.wrong ? ' Вывернутые грани легли отдельными островами, их лучше сначала исправить.' : ''}`) : null,
    t.left.length ? el.note({}, `Карты рядом с моделью не перенесены: ${t.left.join(', ')}. Они подходят только к прежней развёртке.`) : null,
    t.tiled ? el.note({}, 'Прежняя картинка повторялась по модели. На новой развёртке она лежит один раз, поэтому рисунок стал менее чётким.') : null);
  }
  const pieces = () => onSheet(D.surface.parts, map.sheet);
  function count() { D.facts = D.surface ? unfolding(pieces()) : null; }

  // ---- what lies over it ----
  function paintModel() {
    const { surface } = D;
    if (!surface) return;
    paintLines(); surface.net(D.net); paintMarks();
  }
  function paintLines() {
    const { surface } = D, rows = [];
    if (D.seams) for (const part of surface.parts) for (let e = 0; e < part.G.ne; e += 1) { const c = part.colours[e]; if (c >= 0 && part.uv) rows.push(part.gone?.[e] ? [part, e, GONE, .55] : [part, e, SEAMS[c]]); else if (c === -2 && !part.G.flat[Math.max(part.G.ef[e * 2], 0)]) rows.push([part, e, OPEN_EDGE, .6]); }
    surface.draw('seams', rows); surface.draw('own', seams.own()); surface.draw('live', seams.live()); map.draw(seams.onMap()); paintDots();
  }
  function paintMarks() {
    const list = marks.tones();
    if (D.turned) list.unshift([new Map(D.surface.parts.map(p => [p, p.turned.reduce((all, v, f) => (v ? all.push(f) : 0, all), [])])), TONES.turned]);
    if (D.hit) list.push([new Map([[D.hit.part, [D.hit.face]]]), TONES.chosen]);
    D.surface.mark(list);
  }
  function paintTint() {
    const { surface, tint } = D;
    if (!surface) return;
    const parts = surface.parts, colours = tint === 'pieces' ? piecesTint() : tint ? faceColors(parts, parts.map(p => ({ index: p.index, uv: p.uv || new Float32Array(p.pos.length / 3 * 2) })), parts.map(p => p.islands.id), tint) : null;
    if (colours) parts.forEach((p, i) => { if (!p.uv) for (let k = 0; k < colours[i].length; k += 1) colours[i][k] = .45; });   // a part without an unfolding has nothing to show
    surface.tint(colours); map.tint(colours);
  }
  /** The pieces of the model as the seams drawn now divide it; the unfolding in the corner is still the former one. */
  function piecesTint() {
    let base = 0;
    return D.surface.parts.map((p, i) => { const id = seams.pieces?.[i] || p.islands.id, out = new Float32Array(p.G.nf * 3); let top = 0; for (let f = 0; f < p.G.nf; f += 1) { out.set(islandColor(base + id[f]), f * 3); top = Math.max(top, id[f]); } base += top + 1; return out; });
  }
  let spotted = null;
  function paintPlace(hit) { spotted = hit; if (D.surface) paintDots(); }
  function paintDots() { D.surface.point([...seams.dots(), ...(spotted ? [[spotted.at, [.43, .83, .86], 13]] : [])]); }

  // ---- the camera ----
  function look(side) { if (side && view?.scene) { D.flight = null; view.look(side); } }
  /** The camera comes to a place and looks at it from its outer side. */
  function fly(hit) {
    const scene = view?.scene;
    if (!scene || !D.surface) return;
    const { stage, lib } = scene, V = lib.THREE.Vector3, at = new V().fromArray(hit.at), from = stage.camera.position.clone(), out = from.clone().sub(at).normalize().addScaledVector(new V().fromArray(hit.normal || [0, 0, 0]), 1.4);
    if (out.lengthSq() < .01) out.fromArray(hit.normal);
    out.setY(Math.min(Math.max(out.y, -out.length() * .8), out.length() * .8)).normalize();
    sail(at.clone().addScaledVector(out, Math.min(from.distanceTo(at), D.surface.span * .55)).toArray(), hit.at);
  }
  function sail(position, target) {
    const { stage, lib } = view.scene, V = lib.THREE.Vector3;
    D.flight = { from: stage.camera.position.clone(), to: new V().fromArray(position), target: stage.controls.target.clone(), at: new V().fromArray(target), start: performance.now(), long: matchMedia('(prefers-reduced-motion: reduce)').matches ? 1 : 320 };
  }
  function flying(stage) {
    const f = D.flight, t = Math.min(1, (performance.now() - f.start) / f.long), k = t * t * (3 - 2 * t);
    stage.camera.position.lerpVectors(f.from, f.to, k); stage.controls.target.lerpVectors(f.target, f.at, k);
    if (t >= 1) D.flight = null;
  }
  function frame() {
    if (!view?.scene) return;   // another model is being opened
    const { stage } = view.scene;
    if (D.flight) flying(stage);
    cube.frame(stage.camera, D.turn);
    if (!D.surface) return;
    const key = `${stage.camera.matrixWorld.elements.join()} ${stage.host.clientWidth} ${stage.host.clientHeight}`;
    if (key !== D.seen) { D.seen = key; D.still = performance.now() + 140; marks.follow(); seams.follow(); } else if (D.still && performance.now() > D.still) { D.still = 0; marks.still(); }
  }

  // ---- the hand over the model ----
  const spot = ev => { const r = view.scene.stage.host.getBoundingClientRect(); return [ev.clientX - r.left, ev.clientY - r.top]; };
  const onModel = ev => D.open && D.surface && view.scene && ev.target.closest?.('.k-model-canvas');
  function down(ev) {
    if (!onModel(ev) || D.drawing) return;
    D.flight = null;
    if (ev.button !== 0) return;
    const at = spot(ev), hand = D.space ? hands[0] : handOf();
    if (!hand.down) { D.press = { at, id: ev.pointerId }; return; }
    const hit = D.surface.pick(...at);
    if (!hit && !hand.anywhere) return;   // beside the model the left button turns it as ever
    ev.stopPropagation(); ev.preventDefault(); view.over.setPointerCapture(ev.pointerId);
    title.focus({ preventScroll: true });   // Enter and Esc are of the drawing now, not of the button that was pressed before
    D.drawing = { hand, id: ev.pointerId }; hand.down({ at, hit, ev });
  }
  let asked = 0;
  function move(ev) {
    if (D.drawing) { if (ev.pointerId === D.drawing.id) { ev.stopPropagation(); D.drawing.hand.move?.({ at: spot(ev), ev }); } return; }
    if (D.press && Math.hypot(...spot(ev).map((v, i) => v - D.press.at[i])) > 4) D.press = null;
    if (!onModel(ev) || ev.buttons) return;
    const at = spot(ev);
    cancelAnimationFrame(asked); asked = requestAnimationFrame(() => { if (!D.surface || !view?.scene) return; const hit = D.surface.pick(...at); map.point(hit); handOf().hover?.({ at, hit }); });
  }
  function up(ev) {
    if (D.drawing?.id === ev.pointerId) { const { hand } = D.drawing; D.drawing = null; ev.stopPropagation(); (ev.type === 'pointercancel' ? hand.cancel : hand.up)?.({ at: spot(ev), ev }); return; }
    if (D.press?.id === ev.pointerId && ev.type === 'pointerup' && onModel(ev)) { const hit = D.surface.pick(...D.press.at); choose(hit); map.point(hit, true); }
    D.press = null;
  }
  /** A face is told about in the line under the window. */
  function choose(hit) {
    D.hit = hit; D.note = '';
    if (hit) {
      const { part, face } = hit, on = placeOn(part, face, hit.at), many = D.surface.parts.length > 1;
      D.note = [`Грань ${number(face, 0)}${many && part.name ? ` сетки «${part.name}»` : ''}`, on ? `остров ${part.islands.id[face] + 1} из ${part.islands.count}` : 'развёртки нет', part.turned[face] ? 'вывернута внутрь' : ''].filter(Boolean).join(', ');
    }
    if (D.surface) paintMarks();
    paintFoot();
  }
  addEventListener('keydown', ev => {
    if (!D.open || typing(ev.target) || document.querySelector('dialog[open]')) return;
    if (ev.code === 'Space' && !ev.target.closest?.('button, [type="checkbox"], summary')) { ev.preventDefault(); if (!D.space) { D.space = true; buttons(); } return; }
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && D.surface && !locked() && ['KeyZ', 'KeyY'].includes(ev.code)) { ev.preventDefault(); if (ev.shiftKey || ev.code === 'KeyY') seams.redo(); else seams.undo(); return; }
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (ev.key === 'Escape') { if (D.busy) stop(); else if (map.big) map.wide(false); else if (!seams.escape() && !marks.escape() && D.hit) choose(null); return; }
    if (ev.key === 'Enter' && D.surface && !ev.target.closest?.('button, summary, a') && (seams.enter() || marks.enter())) { ev.preventDefault(); return; }
    const hand = hands.find(h => h.key === ev.code);
    if (hand) { ev.preventDefault(); take(hand.id); }
  });
  addEventListener('keyup', ev => { if (ev.code === 'Space' && D.space) { D.space = false; buttons(); } });
  addEventListener('blur', () => { if (D.space) { D.space = false; buttons(); } });

  // ---- the words beside it ----
  function paint() {
    const { found } = D;
    if (!found) return;
    const { object, model: m } = found, unit = R.unitOf(found.data);
    title.textContent = R.fileOf(m.path); title.title = `${object.name} • ${m.path}`;
    const counted = R.countOf(m, unit) || (D.surface ? `${number(D.surface.parts.reduce((n, p) => n + facesCount(p.G, p.inner), 0), 0)} полигонов` : '');
    chip.textContent = [counted, D.surface ? (D.surface.parts.some(p => p.uv) ? 'развёртка есть' : 'развёртки нет') : ''].filter(Boolean).join(' • '); chip.hidden = !chip.textContent;
    paintRail(); paintFoot(); paintResult(); paintShows(); paintSheet();
  }
  const check = (id, words, on, set, hintOf) => el.toggle({ title: hintOf }, el.check({ 'data-id': id, checked: on, disabled: !D.surface, on: { change: ev => { set(ev.target.checked); paintModel(); } } }), words);
  function paintShows() {
    if (D.tint === 'pieces' && !seams.any()) { D.tint = ''; paintTint(); }
    const has = D.surface?.parts.some(p => p.uv), tint = TINTS.find(t => t[0] === D.tint);
    redraw(shows, () => setChildren(shows, el('h3', {}, 'Показывать'),
      check('seams', `Швы развёртки${has ? ` (${R.metres(D.length)})` : ''}`, D.seams, on => { D.seams = on; }, 'У каждого шва свой цвет, на развёртке такой же. Серым — открытые края сетки'),
      check('net', 'Сетка полигонов', D.net, on => { D.net = on; }, 'Линии граней поверх материалов'),
      D.surface && !D.wrong ? el('p', { class: 'ms-good' }, icon('tick', 14), 'Вывернутых граней нет') : check('turned', `Вывернутые грани${D.surface ? ` (${number(D.wrong, 0)})` : ''}`, D.turned, on => { D.turned = on; }, 'Грани, которые смотрят внутрь: в игре на их месте дыра'),
      has || seams.any() ? el('div', { class: 'k-seg is-free ms-tints', role: 'group', 'aria-label': 'Цвет граней' }, TINTS.filter(([id]) => (id === 'pieces' ? seams.any() : has || !id)).map(([id, words, about]) => el.action({ 'data-id': id || 'none', title: about, 'aria-pressed': String(D.tint === id), on: () => { D.tint = id; paintShows(); paintTint(); } }, words))) : null,
      D.tint ? el.note({}, tint[2]) : null));
  }
  function paintSheet() {
    const f = D.facts, own = D.surface?.sheets[map.sheet]?.size || 0, size = D.size || own || 2048, choices = [...new Set([...SIZES, own, size].filter(Boolean))].sort((a, b) => a - b);
    sheet.hidden = !D.surface;
    if (!D.surface) return;
    redraw(sheet, () => setChildren(sheet, el('h3', {}, 'Развёртка'), !f ? el.note({}, 'У модели нет развёртки: картинка на неё не ляжет. Её можно сделать по швам.') : [
      el('dl', { class: 'ms-facts' }, [['Островов', number(f.islands, 0)], ['Растяжение', `до ${times(f.worst)}`, 'У 95 % площади. 1× — форма сохранена'], ['Друг на друге', percent(f.overlap), 'Какая доля занятого места лежит на развёртке поверх другого. У зеркальных половин так и задумано']].map(([name, value, about]) => [el('dt', { title: about }, name), el('dd', { title: about }, value)])),
      el('div', { class: 'ms-fill', role: 'img', 'aria-label': `Занято ${percent(f.fill)} картинки` }, el('span', {}, 'Занято картинки'), el('b', {}, percent(f.fill)), el('div', { class: 'mc-gauge' }, el('i', { style: `width:${Math.round(f.fill * 100)}%` }))),
      el('label', { class: 'ms-size' }, el('span', {}, 'Размер картинки'), el.dropdown({ 'aria-label': 'Размер картинки', on: { change: ev => { D.size = Number(ev.target.value); paintSheet(); } } }, choices.map(v => el.option({ value: v, selected: v === size }, `${v} × ${v}${v === own ? ' — у модели' : ''}`)))),
      el.note({}, `На метр поверхности приходится ${number(f.scale * size, 0)} точек.`)]));
  }

  // ---- coming and going ----
  function close() { if (D.open) { const tried = D.trial; D.open = false; leave(); D.trial = null; shut(); if (tried) inspector.again(); } }
  function leave() {
    handOf().leave?.(); drop(); wait.hidden = true;
    const scene = view?.scene;
    if (scene) { scene.stage.beforeDraw = null; scene.stage.onFrame = null; buttons(); }
    for (const part of [map.node, cube.node, ring, wait, busyBox, camera, ...marks.over, ...seams.over]) part.remove();
    node.hidden = true; view = null;
  }
  const listen = (host, on) => { for (const [what, go] of [['pointerdown', down], ['pointermove', move], ['pointerup', up], ['pointercancel', up]]) host[on ? 'addEventListener' : 'removeEventListener'](what, go, true); };
  return {
    node, close,
    get opened() { return D.open; },
    focus: () => title.focus({ preventScroll: true }),
    open(found) {
      if (D.open) return;
      D.found = found; D.open = true; node.hidden = false;
      view = inspector.lend(place, going_ => { if (going_) { drop(); wait.hidden = true; } else read(); });
      if (!D.heard) { listen(view.over, true); view.over.addEventListener('pointerleave', () => { cancelAnimationFrame(asked); map.point(null); handOf().hover?.({ at: null, hit: null }); }); D.heard = true; }
      view.over.append(ring, map.node, marks.over[0], cube.node, wait, busyBox, marks.over[1], ...seams.over); view.tools.prepend(camera);
      paint(); read(); this.focus();
    },
    /** The list has been read anew: the same model with fresh numbers, or another one in its place. */
    show(found) { if (!D.open) return; D.found = found; if (found.model.path !== D.path && !D.trial) read(); else paint(); },
  };
}
