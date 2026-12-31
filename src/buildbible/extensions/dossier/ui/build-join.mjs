// «Посадка» of a build: a head made apart on its body, seen from the front and from the side at once and without perspective, with a ruler
// and the drawing over it. What he moves is shown at once on the head that is there; the neck is sewn when the take is made anew.
import { button, el, icon, number, segmented, setChildren, slider } from '/static/kit/kit.mjs';
import * as R from './build-rules.mjs';
import { figureIn, leftOf, outlineOf } from './build-scene.mjs';

const VIEWS = [['front', 'Спереди'], ['side', 'Слева']], AIR = 1.08, PARTS = [['head', 'Голова'], ['body', 'Тело'], ['neck', 'Полоска на стыке']];

/** ``moved()`` is told when the head has been moved with the mouse or the keys; ``drawing(side)`` gives the
 *  drawing for this side: ``{src, flip}``, turned over like in a mirror when only the other side is drawn. */
export function joinView({ scene, drawing, moved }) {
  const { view } = scene, S = { on: false, free: false, near: false, paper: .3, nodes: null, asked: 0, hidden: new Set() };
  const halves = VIEWS.map(([side, words]) => {
    const ghost = el('img', { class: 'bd-join-paper', alt: '' }), marks = el('div', { class: 'bd-join-marks' }), grab = el('div', { class: 'bd-join-head', tabindex: 0, role: 'button', 'aria-label': `Голова ${side === 'front' ? 'спереди' : 'сбоку'}: тяните мышью или двигайте стрелками` });
    return { side, ghost, marks, grab, box: el('div', { class: 'bd-join-half', 'data-side': side }, ghost, marks, grab, el('span', { class: 'k-tag bd-join-tag' }, words)) };
  });
  const node = el('div', { class: 'bd-join', hidden: true }, halves.map(h => h.box));
  view.over.append(node);
  const how = segmented('Как смотреть', [['pair', 'Спереди и сбоку'], ['free', 'Со всех сторон', null, 'Модель можно вертеть мышью']], 'pair', id => { S.free = id === 'free'; stand(); }, { class: 'bd-join-how' });
  const frame = segmented('Что в кадре', [['whole', 'Фигура'], ['near', 'Голова']], 'whole', id => { S.near = id === 'near'; lay(); });
  const paper = slider('Рисунок', { min: 0, max: 100, step: 5, value: S.paper * 100, say: v => (v ? `${v} %` : 'спрятан'), change: v => { S.paper = v / 100; halves.forEach(h => { h.ghost.style.opacity = S.paper; }); }, title: 'Насколько виден рисунок поверх модели' });
  paper.classList.add('bd-join-mix'); how.hidden = frame.hidden = paper.hidden = true;
  view.tools.prepend(how, frame, paper);
  new ResizeObserver(() => lay()).observe(node);
  halves.forEach(h => hold(h));

  /** The parts of a joined file; a file of his own may be one piece, then there is nothing to move. */
  function partsOf() {
    const { stage, lib } = view.scene, T = lib.THREE, root = stage.slots[0].model, got = Object.fromEntries(PARTS.map(([name]) => [name, root.getObjectByName(name)]));
    if (!got.head || !got.body) return null;
    const kept = got.head.userData;       // where the file has put it: the same model is shown again after he has moved the head
    if (!kept.was) { got.head.updateMatrix(); kept.was = got.head.matrix.clone(); }
    got.head.matrixAutoUpdate = false; got.head.matrix.copy(kept.was); got.head.matrixWorldNeedsUpdate = true;
    root.updateMatrixWorld(true);
    // in units of the scene, to the right and down as the half looks at it
    const seen = { front: outlineOf(root, lib, v => [v.x, -v.y]), side: outlineOf(root, lib, v => [-v.z, -v.y]) };
    return { ...got, was: kept.was, seen, box: new T.Box3().setFromObject(got.head), whole: new T.Box3().setFromObject(root) };
  }

  /** Where the head is now by the sliders, over how the take was made. */
  function place() {
    if (!S.nodes || !S.report) return;
    const T = view.scene.lib.THREE, high = S.report.head_height / (S.base.size || 1), rows = form => new T.Matrix4().set(...R.handOf(form, S.report.pivot, high).flat());
    S.move = rows(S.form).multiply(rows(S.base).invert());
    S.nodes.head.matrix.copy(S.move).multiply(S.nodes.was); S.nodes.head.matrixWorldNeedsUpdate = true;
    S.same = Object.keys(S.base).every(k => S.base[k] === S.form[k]);
    if (S.nodes.neck) S.nodes.neck.visible = S.same && !S.hidden.has('neck');
    marks();
  }

  // ---- the two looks ----
  function stand() {
    const on = S.on && !S.free && Boolean(view.scene), stage = view.scene?.stage;
    view.tools.classList.toggle('is-flat', on);
    node.hidden = !on; how.hidden = !S.on; frame.hidden = paper.hidden = !on; scene.sides.hidden = on;
    if (!stage) return;
    stage.controls.enabled = !on;
    if (!on) { stage.views = null; return; }
    const T = view.scene.lib.THREE;
    halves.forEach(h => { if (!h.camera) h.camera = new T.OrthographicCamera(-1, 1, 1, -1, .001, 1000); });
    stage.views = halves.map(h => ({ camera: h.camera, el: h.box }));
    lay();
  }
  /** Both looks have one scale and one floor. */
  function lay() {
    if (node.hidden || !view.scene || !node.clientHeight) return;
    const T = view.scene.lib.THREE, all = S.nodes?.whole || view.scene.stage.bounds(0), box = S.near && S.nodes ? S.nodes.box.clone().applyMatrix4(S.move || new T.Matrix4()) : all, size = box.getSize(new T.Vector3()), mid = box.getCenter(new T.Vector3());
    const tall = Math.max(size.y * AIR, ...halves.map(h => (h.side === 'front' ? size.x : size.z) * AIR * h.box.clientHeight / Math.max(h.box.clientWidth, 1))) * (S.near ? 1.25 : 1), far = all.getSize(new T.Vector3()).length() * 2;
    for (const h of halves) {
      const c = h.camera, half = tall / 2, wide = half * h.box.clientWidth / h.box.clientHeight;
      Object.assign(c, { left: -wide, right: wide, top: half, bottom: -half, near: far / 100, far: far * 3 });
      c.position.copy(mid).add(h.side === 'front' ? new T.Vector3(0, 0, far) : new T.Vector3(far, 0, 0)); c.lookAt(mid); c.updateProjectionMatrix(); c.updateMatrixWorld();
      // a place of the scene → a pixel of this half; to the right in the side look is backwards
      h.scale = h.box.clientHeight / tall;
      h.across = x => h.box.clientWidth / 2 + (x - (h.side === 'front' ? mid.x : -mid.z)) * h.scale;
      h.x = v => h.across(h.side === 'front' ? v.x : -v.z);
      h.y = y => h.box.clientHeight / 2 + (mid.y - y) * h.scale;
    }
    papers(); marks();
  }

  /** The drawing is laid by its figure: from the floor to the top of the body it was made into. */
  async function papers() {
    const mine = S.asked += 1, { whole } = S.nodes || {};
    for (const h of halves) {
      const { src, flip = false } = drawing(h.side), figure = src ? await figureIn(src) : null;
      if (mine !== S.asked) return;
      h.ghost.hidden = !figure || !whole;
      if (h.ghost.hidden) continue;
      if (h.ghost.getAttribute('src') !== src) h.ghost.src = src;
      const foot = h.y(whole.min.y), k = (foot - h.y(whole.min.y + (S.report?.height || whole.max.y - whole.min.y))) / ((figure.bottom - figure.top) * figure.high);
      Object.assign(h.ghost.style, { width: `${figure.wide * k}px`, height: `${figure.high * k}px`, transform: flip ? 'scaleX(-1)' : '', left: `${h.across(leftOf(S.nodes.seen[h.side], figure, figure.wide * k / h.scale, flip))}px`, top: `${foot - figure.bottom * figure.high * k}px`, opacity: S.paper });
    }
  }

  /** The ruler, the lines and the frame round the head. */
  function marks() {
    if (node.hidden || !S.nodes || !halves[0].scale) return;
    const T = view.scene.lib.THREE, { whole } = S.nodes, head = S.nodes.box.clone().applyMatrix4(S.move || new T.Matrix4()), floor = whole.min.y, cm = y => (y - floor) * S.metres * 100, top = Math.max(head.max.y, S.nodes.whole.max.y - (S.nodes.box.max.y - head.max.y));
    const lines = [['Макушка', top], ...(S.report?.seam ? [['Шея', S.report.seam.height]] : [])];
    for (const h of halves) {
      const inside = y => h.y(y) > 4 && h.y(y) < h.box.clientHeight - 4;
      setChildren(h.marks, h.side === 'front' ? R.ruler(cm(top)).map(v => [v, floor + v / 100 / S.metres]).filter(([, y]) => inside(y)).map(([v, y]) => el('span', { class: 'bd-tick', style: `top:${h.y(y)}px` }, `${number(v, 1)} см`)) : null,
        lines.filter(([, y]) => inside(y)).map(([words, y]) => el('span', { class: `bd-level${h.y(y) < 30 ? ' is-low' : ''}`, style: `top:${h.y(y)}px` }, h.side === 'side' ? el('b', {}, `${words} ${number(cm(y), 1)} см`) : null)));
      const a = h.side === 'front' ? head.min : new T.Vector3(0, 0, head.max.z), b = h.side === 'front' ? head.max : new T.Vector3(0, 0, head.min.z);
      h.grab.hidden = !S.report || S.hidden.has('head');
      Object.assign(h.grab.style, { left: `${h.x(a)}px`, width: `${h.x(b) - h.x(a)}px`, top: `${h.y(head.max.y)}px`, height: `${(head.max.y - head.min.y) * h.scale}px` });
    }
  }

  /** The head goes with the mouse, or by the arrows. */
  function hold(h) {
    const go = (dx, dy) => {
      const high = S.report.head_height / (S.base.size || 1), fine = v => Math.max(-1, Math.min(1, Math.round(v * 500) / 500));
      if (h.side === 'front') S.form.side = fine(S.form.side + dx / h.scale / high); else S.form.forward = fine(S.form.forward - dx / h.scale / high);
      S.form.up = fine(S.form.up - dy / h.scale / high);
      place(); moved(S.form);
    };
    let held = null;
    h.grab.addEventListener('pointerdown', ev => { if (ev.button) return; ev.preventDefault(); h.grab.focus({ preventScroll: true }); h.grab.setPointerCapture(ev.pointerId); held = [ev.clientX, ev.clientY]; h.grab.classList.add('is-held'); });
    h.grab.addEventListener('pointermove', ev => { if (!held) return; const dx = ev.clientX - held[0], dy = ev.clientY - held[1]; if (Math.hypot(dx, dy) < 1) return; held = [ev.clientX, ev.clientY]; go(dx, dy); });
    for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) h.grab.addEventListener(name, () => { held = null; h.grab.classList.remove('is-held'); });
    h.grab.addEventListener('keydown', ev => { const way = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[ev.key]; if (way) { ev.preventDefault(); go(...way.map(v => v * (ev.shiftKey ? 8 : 1))); } });
  }

  return {
    /** The take that stands in the window: its report, what it was made with and what he has set since. */
    show({ report, base, form, metres: m }) { Object.assign(S, { on: true, report, base: { ...base }, form: { ...form }, metres: m || 1, nodes: view.scene ? partsOf() : null, move: null }); S.hidden.forEach(name => { if (S.nodes?.[name]) S.nodes[name].visible = false; }); place(); stand(); },
    set(form) { Object.assign(S.form, form); place(); lay(); },
    leave() { if (!S.on) return; S.on = false; S.nodes = null; stand(); },
    get movable() { return Boolean(S.on && S.nodes && S.report); },
    get on() { return S.on; },
    get metres() { return S.metres || 1; },
    /** The parts in the panel to the left, each may be put out. */
    parts() {
      if (!S.nodes) return null;
      const counts = S.report?.triangles || {};
      return PARTS.filter(([name]) => S.nodes[name]).map(([name, title]) => { const on = !S.hidden.has(name); return el.action({ class: 'bd-layer', 'data-id': name, 'aria-pressed': String(on), title: on ? 'Спрятать' : 'Показать', on: ev => { on ? S.hidden.add(name) : S.hidden.delete(name); S.nodes[name].visible = !on && (name !== 'neck' || S.same); marks(); ev.currentTarget.dispatchEvent(new CustomEvent('bd-parts', { bubbles: true })); } },
        icon(on ? 'eye' : 'unseen', 17), el('b', {}, title), counts[name === 'neck' ? 'band' : name] ? el('small', {}, `${number(counts[name === 'neck' ? 'band' : name], 0)} треуг.`) : null); });
    },
  };
}

/** The sliders of the head in the panel to the right; ``node.set(form)`` puts them where the mouse has moved it. */
export function joinSliders({ form, cm, change, reset, fields }) {
  const all = R.JOIN.filter(([f]) => fields[f]).map(([f, title, min, max, step, say]) => [f, slider(title, { min, max, step, value: form[f], zero: f === 'size' ? 1 : 0, say: v => say(v, cm), change: v => change({ [f]: v }) })]);
  const weld = fields.weld ? el.check({ checked: form.weld, on: { change: () => change({ weld: weld.checked }) } }) : null;
  const node = el('div', { class: 'bd-sliders' }, all.map(([, s]) => s), weld ? el.toggle({ title: 'Обе шеи режутся на одной высоте, края сводятся, щель закрывается' }, weld, 'Срастить шею') : null, button('Как нашла программа', { class: 'is-small', title: 'Вернуть размер и место, найденные программой', on: reset }, 'undo'));
  node.set = now => all.forEach(([f, s]) => s.set(now[f]));
  return node;
}
