// The window with a model on the page of a build: its sides, the drawing it was made from under a curtain, places the program points at,
// and a rigged figure in the poses of its proof. One window for all stages: every scene takes memory of the video card.
import { el, segmented, setChildren } from '/static/kit/kit.mjs';
import { modelView } from '/static/kit/model.mjs';
import * as R from './build-rules.mjs';

export const BENCH = '/api/workbench/ui/motion-studio/bench';
// «side» of the window looks at a figure that looks to the left: the drawing of the column «Слева»
const SIDES = [['front', 'Спереди'], ['side', 'Слева'], ['left', 'Справа'], ['back', 'Сзади'], ['head', 'Голова']];
const SKINS = [['', 'Цвет'], ['xray', 'Рентген', null, 'Тело прозрачное, видны кости'], ['weights', 'Веса', null, 'Какие кости ведут каждое место кожи'], ['strain', 'Растяжение', null, 'Рыжее растянуто, синее сжато'], ['clay', 'Глина'], ['wire', 'Сетка']];
const figures = new Map();

/** Where the figure stands in a drawing on an even ground: its box and the colour of the ground. ``null`` when the drawing does not open. */
export function figureIn(src) {
  if (!figures.has(src)) {
    figures.set(src, new Promise(done => {
      const img = new Image();
      img.onload = () => {
        const w = 220, h = Math.max(1, Math.round(w * img.naturalHeight / img.naturalWidth)), pen = Object.assign(document.createElement('canvas'), { width: w, height: h }).getContext('2d', { willReadFrequently: true });
        pen.drawImage(img, 0, 0, w, h);
        const box = R.boxOf(pen.getImageData(0, 0, w, h).data, w, h);
        done({ ...box, wide: img.naturalWidth, high: img.naturalHeight });
      };
      img.onerror = () => done(null);
      img.src = src;
    }));
  }
  return figures.get(src);
}

/** What of a model is seen: its ends and the middles of its rows, by its points and not by its box, or what is near would not count.
 *  ``put(v)`` takes a point of the scene to [x, y] of the picture, y goes down. */
export function outlineOf(model, lib, put) {
  const v = new lib.THREE.Vector3(), out = { left: Infinity, right: -Infinity, top: Infinity, bottom: -Infinity }, seen = [];
  model.updateMatrixWorld(true);
  model.traverse(o => {
    if (!o.isMesh) return;
    const n = o.geometry.attributes.position.count, step = Math.max(1, Math.floor(n / 6000));
    for (let i = 0; i < n; i += step) {
      const [x, y] = put(o.getVertexPosition(i, v).applyMatrix4(o.matrixWorld));
      seen.push([x, y]);
      out.left = Math.min(out.left, x); out.right = Math.max(out.right, x); out.top = Math.min(out.top, y); out.bottom = Math.max(out.bottom, y);
    }
  });
  return { ...out, middles: R.middlesOf(seen, out.top, out.bottom) };
}
/** The left edge of a drawing laid over a model: ``wide`` — how wide it is shown, ``flip`` — turned over like in a mirror. */
export function leftOf(model, figure, wide, flip = false) {
  const turned = x => (flip ? 1 - x : x) * wide, at = R.standAt(model.middles, figure.middles.map(x => (x === null ? null : turned(x))));
  return at ?? (model.left + model.right) / 2 - turned((figure.left + figure.right) / 2);
}

/** ``drawing(side)`` — the address of the drawing for the curtain at this side, '' for none; ``shown()`` is told when a model has come,
 *  ``stood(figure)`` when a rigged one stands ready for poses. */
export function buildScene({ url, drawing: drawn = () => '', shown: came = () => {}, stood = () => {} }) {
  const S = { plain: false, lit: true, side: 'front', cut: .5, pins: [], file: '', fig: null, skin: '', bones: true, pose: '', strength: 1, asked: 0, lit: -1, hidden: new Set() };
  const view = modelView({ empty: 'Модели пока нет', skeleton: false, turned: () => { S.side = ''; sides.set(''); curtain(); } });
  const sides = segmented('Сторона', SIDES, S.side, id => look(id), { class: 'bd-sides' }), skins = segmented('Что видно', SKINS, S.skin, id => dress(id), { class: 'bd-skins' });
  const bones = el.action({ class: 'k-btn is-small', 'aria-pressed': 'true', on: () => glows(!S.bones) }, 'Кости');
  const shades = view.tools.firstElementChild;
  view.tools.prepend(sides); skins.hidden = bones.hidden = true;
  shades.after(skins, bones);
  const drawing = el('img', { alt: '' }), half = el('div', { class: 'bd-cut-half' }, drawing), grip = el.range({ min: 0, max: 100, step: .5, value: 50, 'aria-label': 'Шторка: рисунок и модель' }), line = el('i', { class: 'bd-cut-line' });
  const tags = [el('span', { class: 'k-tag bd-cut-tag is-left' }, 'Рисунок'), el('span', { class: 'k-tag bd-cut-tag is-right' }, 'Модель')], cut = el('div', { class: 'bd-cut', hidden: true }, half, line, tags, grip), pins = el('div', { class: 'bd-pins' });
  grip.addEventListener('input', () => { S.cut = grip.value / 100; slide(); });
  view.over.append(cut, pins);
  view.node.classList.add('bd-scene');

  const slide = () => { half.style.clipPath = `inset(0 ${(1 - S.cut) * 100}% 0 0)`; line.style.left = `${S.cut * 100}%`; tags[0].hidden = S.cut < .12; tags[1].hidden = S.cut > .88; };

  /** The drawing is laid so that its figure stands where the model does and is as tall. */
  async function curtain() {
    const src = S.side && drawn(S.side), mine = S.asked += 1;
    const scene = view.scene, figure = src && scene ? await figureIn(src) : null;
    if (mine !== S.asked) return;
    cut.hidden = !figure || !view.scene;
    if (cut.hidden) return;
    const { stage, lib } = view.scene, model = outline(stage, lib), { top, bottom } = model, scale = (bottom - top) / ((figure.bottom - figure.top) * figure.high);
    if (drawing.getAttribute('src') !== src) drawing.src = src;
    Object.assign(drawing.style, { width: `${figure.wide * scale}px`, height: `${figure.high * scale}px`, left: `${leftOf(model, figure, figure.wide * scale)}px`, top: `${top - figure.top * figure.high * scale}px` });
    half.style.background = figure.ground || 'var(--ink-bg)';
    slide();
  }
  /** Where the model is seen now, in pixels of the window. */
  function outline(stage, lib) {
    const w = view.over.clientWidth, h = view.over.clientHeight;
    stage.camera.updateMatrixWorld();
    return outlineOf(stage.slots[0].model, lib, v => { v.project(stage.camera); return [(v.x + 1) / 2 * w, (1 - v.y) / 2 * h]; });
  }
  new ResizeObserver(() => { if (S.side && view.scene) look(S.side); }).observe(view.over);

  function look(side) { S.side = side; sides.set(side); view.look(side); S.placed?.(); curtain(); }

  // ---- places the program points at ----
  function point(list) {
    S.pins = list.filter(p => p.at).map(p => ({ ...p, node: el('div', { class: `bd-pin ${p.mood || ''}` }, el('i', {}), el('span', {}, p.words)) }));
    setChildren(pins, S.pins.map(p => p.node));
  }
  function follow() {
    if (view.scene && S.fig) S.tick?.();
    const scene = view.scene;
    if (!scene || !S.pins.length) return;
    const { stage, lib } = scene, v = follow.v || (follow.v = new lib.THREE.Vector3()), w = view.over.clientWidth, h = view.over.clientHeight;
    for (const p of S.pins) {
      v.fromArray(p.at).project(stage.camera);
      p.node.hidden = v.z > 1;
      Object.assign(p, { x: (v.x + 1) / 2 * w, y: (1 - v.y) / 2 * h, flip: v.x > .3 });
      p.node.style.transform = `translate(${p.x}px, ${p.y}px)`;
      p.node.classList.toggle('is-flip', p.flip);
    }
    R.spread(S.pins.filter(p => !p.node.hidden)).forEach(([p, down]) => p.node.style.setProperty('--down', `${down}px`));
  }
  /** The camera comes near to a place of the model, from the side it looks out of. */
  function near(at) {
    const scene = view.scene;
    if (!scene || !at) return;
    const { stage, lib } = scene, target = new lib.THREE.Vector3(...at), seen = close(stage, lib, target);
    S.side = ''; sides.set(''); cut.hidden = true;
    stage.setTurntable(false); stage.camera.position.copy(seen.position); stage.controls.target.copy(target); stage.controls.update();
  }
  function close(stage, lib, target, share = .55) {
    const box = stage.bounds(0), size = box.getSize(new lib.THREE.Vector3()), mid = box.getCenter(new lib.THREE.Vector3()), way = target.clone().sub(mid).setY(0), front = lib.frontOf(stage.slots[0].model);
    if (way.length() < size.y * .02) way.copy(front); else way.normalize().addScaledVector(front, .8);
    return { target, position: target.clone().addScaledVector(way.normalize().setY(.18).normalize(), size.y * share / Math.tan(stage.camera.fov * Math.PI / 360) / 2) };
  }

  // ---- a rigged figure ----
  function glows(on) { S.bones = on; bones.setAttribute('aria-pressed', String(on)); if (!S.fig) return; S.fig.glow.group.visible = on && !S.plain; if (on) S.fig.glow.follow(); }
  /** What may be seen of the figure besides its own colours: a page that is about the face alone (``plain``) shows nothing of the bones. */
  function seen() {
    skins.hidden = bones.hidden = !S.fig || S.plain; shades.hidden = Boolean(S.fig) && !S.plain;
    glows(S.bones);
    dress(S.plain ? '' : S.skin);
  }
  async function rise(mine) {
    const [{ Performer }, { GlowBones, hologram }, { Deform }, { ARKIT }] = await Promise.all(['performer', 'bones', 'deform', 'facelang'].map(m => import(`${BENCH}/${m}.mjs`)));
    const scene = view.scene;
    if (mine !== S.file || !scene) return;
    const T = scene.lib.THREE, perf = new Performer(T, scene.stage.slots[0].model);
    if (!perf.bones.length) { stood(null); return; }
    const glow = new GlowBones(T, perf), deform = new Deform(T, perf), meshes = [];
    perf.root.traverse(o => { if (o.isMesh) meshes.push([o, o.material]); });
    glow.hidden = S.hidden;
    scene.stage.guests.add(glow.group);
    S.fig = { perf, glow, deform, meshes, ghost: hologram(T, 0x7fc4e8), layers: perf.rig.parts.filter(p => p.bones.length) };
    S.fig.faces = new Map(ARKIT.map(k => [k, perf.shapesOf(k)]).filter(([, list]) => list.length));      // where each common shape is held in this model: name → [{mesh, index, rest}]
    seen();
    stand();
    stood(S.fig);
  }

  /** The face of the figure: strengths of the common shapes, the rest of them are out. */
  function face(strengths = {}) {
    for (const [k, list] of S.fig?.faces || []) for (const { mesh, index, rest } of list) mesh.morphTargetInfluences[index] = rest + (strengths[k] || 0);
  }

  /** What the skin of the figure shows; the shades of the window itself are used for clay and wire. */
  function dress(id) {
    const f = S.fig;
    S.skin = id; skins.set(id);
    if (!f) return;
    f.deform.show(''); f.meshes.forEach(([mesh, own]) => { mesh.material = own; });
    view.channel(id === 'clay' || id === 'wire' ? id : '');
    if (id === 'xray') f.meshes.forEach(([mesh]) => { mesh.material = f.ghost; });
    if (id === 'strain') { f.deform.show('strain'); f.deform.paint(); }
    if (id === 'weights') { f.deform.show('weights'); weights(); }
  }
  /** Every place takes the colours of the parts of the skeleton that lead it, by their share. */
  function weights() {
    const { deform, perf, layers } = S.fig, T = view.scene.lib.THREE, tones = new Array(perf.bones.length).fill(null), grey = new T.Color('#5a666e');
    layers.forEach((l, i) => { const c = new T.Color(R.layerColour(i)); l.bones.forEach(b => { tones[b] = S.hidden.has(b) ? grey : c; }); });
    for (const s of deform.surfaces) {
      const out = s.colour.array;
      for (let i = 0; i < s.n; i += 1) {
        let r = 0, g = 0, b = 0;
        for (let k = 0; k < s.skin.itemSize; k += 1) { const w = s.weight.getComponent(i, k); if (!w) continue; const c = tones[s.boneOf[s.skin.getComponent(i, k)]] || grey; r += c.r * w; g += c.g * w; b += c.b * w; }
        out[i * 3] = r; out[i * 3 + 1] = g; out[i * 3 + 2] = b;
      }
      s.colour.needsUpdate = true;
    }
  }

  /** The figure in a pose of its proof, by a part of its strength. ``moves``: {bone: {p, q}} of poses.json. */
  function stand() {
    const f = S.fig;
    if (!f) return;
    const T = view.scene.lib.THREE, moves = S.moves?.[S.pose] || {}, q = stand.q || (stand.q = new T.Quaternion()), p = stand.p || (stand.p = new T.Vector3());
    f.perf.bones.forEach((b, i) => {
      const rest = f.perf.rest[i], go = moves[b.name];
      b.position.copy(rest.p); b.quaternion.copy(rest.q);
      if (go?.p) b.position.lerp(p.fromArray(go.p), S.strength);
      if (go?.q) b.quaternion.slerp(q.fromArray(go.q), S.strength);
    });
    f.perf.settle(); f.perf.root.updateMatrixWorld(true);
    f.glow.follow();
    if (S.skin === 'strain') f.deform.paint();
  }

  const drop = () => { if (S.fig) { S.fig.deform.show(''); S.fig.meshes.forEach(([mesh, own]) => { mesh.material = own; }); S.fig.glow.dispose(); S.fig.deform.dispose(); S.fig.ghost.dispose(); } S.fig = null; skins.hidden = bones.hidden = true; shades.hidden = false; };

  return {
    view, node: view.node, look, near, point,
    get figure() { return S.fig; },
    get file() { return S.file; },
    /** A model of the companion; ``rigged``: it is stood into poses, ``lit``: with its bones shown. The same file is not opened twice. */
    async show(file, { rigged = false, plain = false, lit = true, side = '' } = {}) {
      const key = file ? `${file.sha || file.path}${rigged ? ':rig' : ''}` : '', other = plain !== S.plain || lit !== S.lit;
      S.plain = plain; S.lit = lit;
      if (other) { S.bones = lit; if (!lit || plain) S.skin = ''; }
      if (key === S.file) { if (other && S.fig) seen(); if (side && side !== S.side) look(side); return; }
      S.side = side || S.side; S.file = key; S.pose = 'rest'; drop(); point([]);
      cut.hidden = true;
      if (!file) return;
      const shown = await view.show({ url: url(file.path), ext: '.glb' });
      if (!shown || S.file !== key) return;
      view.scene.stage.onFrame = follow;
      look(S.side || 'front'); came();
      if (rigged) { await shown.dressed; if (S.file === key) await rise(key); }
    },
    /** No model stands here now: ``words`` are said instead, ``key`` tells whether they are others than before. */
    empty(key, words) { if (S.file === `:${key}`) return; S.file = `:${key}`; drop(); point([]); cut.hidden = true; view.clear(words); },
    face,
    /** The page has moved the bones by itself: what is drawn over the figure goes after them. */
    moved() { if (!S.fig) return; if (S.fig.glow.group.visible) S.fig.glow.follow(); if (S.skin === 'strain') S.fig.deform.paint(); },
    /** Small pictures of the head with each of these faces on, seen from ``from`` = {position, target}; the face stays as it was after. */
    faces(list, from, width = 96, height = 96, now = {}) {
      const scene = view.scene;
      if (!scene || !S.fig) return [];
      const out = list.map(one => { face(one); return scene.stage.shots([from], width, height)[0] || ''; });
      face(now); scene.stage.draw();
      return out;
    },
    /** ``fn`` is called before every frame that is shown, null — nothing. */
    set tick(fn) { S.tick = fn; },
    sides,
    /** ``fn`` is told when the camera has been put at a side of the figure as it was made. */
    set placed(fn) { S.placed = fn; },
    /** The camera stands where the page has put it, at none of the sides. */
    free() { S.side = ''; sides.set(''); cut.hidden = true; },
    /** Other drawings may be under the curtain by now. */
    curtain,
    get side() { return S.side; },
    /** The poses of the proof as they are kept in its file. */
    moves(all) { S.moves = all; stand(); },
    pose(id, strength = S.strength) { S.pose = id; S.strength = strength; stand(); },
    /** The light of a part of the skeleton goes on or out. */
    light(ids, on) { ids.forEach(i => (on ? S.hidden.delete(i) : S.hidden.add(i))); if (S.fig) { S.fig.glow.follow(); if (S.skin === 'weights') weights(); } },
    /** Small pictures of these places, each in the pose it is bad in: ``[{pose, at}]`` → addresses of images. */
    close(places, width = 150, height = 150) {
      const scene = view.scene;
      if (!scene || !S.fig || !places.length) return [];
      const was = [S.pose, S.strength], glow = S.fig.glow.group, seen = glow.visible, out = [];
      glow.visible = false;
      for (const p of places) {
        S.pose = p.pose; S.strength = 1; stand();
        out.push(p.at ? scene.stage.shots([close(scene.stage, scene.lib, new scene.lib.THREE.Vector3(...p.at), .34)], width, height)[0] || '' : '');
      }
      glow.visible = seen; [S.pose, S.strength] = was; stand();
      scene.stage.draw();
      return out;
    },
    shot: () => view.shots(['front'], 200, 150)[0] || '',
    clear() { S.file = ''; drop(); point([]); cut.hidden = true; view.clear(); },
  };
}
