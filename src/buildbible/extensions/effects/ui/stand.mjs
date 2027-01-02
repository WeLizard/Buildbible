// What an effect is tried on: a floor, a wall, a corner, a figure. It is only for the eye: nothing of it goes into the file of the effect.
import { SOLID } from './bend-look.mjs';

export const STANDS = [['none', 'Без окружения'], ['floor', 'Пол'], ['wall', 'Стена'], ['corner', 'Угол'], ['character', 'Персонаж']];
export const ANCHORS = [['auto', 'Сама найдёт место'], ['head', 'Над головой'], ['mouth', 'Пасть, рот'], ['body', 'Тело'], ['feet', 'Стопы, пол']];
export const PLACES = [['auto', 'Как обычно'], ['effect', 'Вместе с эффектом'], ['surface', 'На поверхности стенда']];
export const FACES = [['viewer', 'На зрителя'], ['right', 'Вправо'], ['left', 'Влево'], ['target', 'На цель выстрела']];
const TALL = 2.35;   // of a figure, in the units of a scene that is nine high

/** Where an effect belongs on a figure when nobody has said it: signs and stars over the head, a bite at the mouth, the rest at the body. */
export function anchorOf(effect) {
  const layers = effect.layers;
  if (layers.some(l => l.renderMode === 'orbit3d' || (l.renderMode === 'symbol3d' && l.symbolShape !== 'bite'))) return 'head';
  return layers.some(l => l.renderMode === 'symbol3d' && l.symbolShape === 'bite') ? 'mouth' : 'body';
}

export class Stand {
  constructor(THREE, scene) {
    Object.assign(this, { THREE, kind: 'none', size: 1, anchor: 'auto', snap: true, turn: 0, shift: [0, 0, 0], where: new Map(), effect: { layers: [] }, model: null, marks: null });
    this.spot = new THREE.Group();      // the effect hangs here
    this.surface = new THREE.Group();   // and its stains here
    this.group = new THREE.Group();
    this.figure = new THREE.Group();
    this.axes = new THREE.AxesHelper(0.22);
    this.group.add(this.figure);
    scene.add(this.group, this.surface, this.spot, this.axes);
    const grey = new THREE.MeshLambertMaterial({ color: 0x536574 }), warm = new THREE.MeshLambertMaterial({ color: 0xb98850 });
    const add = (geometry, material = grey) => { const m = new THREE.Mesh(geometry, material); this.group.add(m); return m; };
    this.floor = add(new THREE.BoxGeometry(7, 0.08, 6)); this.wall = add(new THREE.BoxGeometry(7, 4, 0.08)); this.side = add(new THREE.BoxGeometry(0.08, 4, 6));
    this.dummy = [add(new THREE.SphereGeometry(0.55, 24, 16)), add(new THREE.SphereGeometry(0.45, 24, 16)), add(new THREE.SphereGeometry(0.09, 12, 8), warm)];
    this.set({});
  }

  /** ``kind`` of the stand, ``size`` of the figure, the ``anchor`` on it, whether stains ``snap`` to the surface, its ``turn`` to the side, ``shift`` of the place by hand. */
  set(how) {
    Object.assign(this, how);
    const { THREE, kind, size, spot, surface, floor, wall, side } = this, tall = TALL * size, [body, head, nose] = this.dummy, real = kind === 'character' && Boolean(this.model);
    for (const g of [spot, surface]) { g.position.set(0, 0, 0); g.quaternion.identity(); }
    floor.visible = kind !== 'none'; wall.visible = kind === 'wall' || kind === 'corner'; side.visible = kind === 'corner';
    floor.position.set(0, -0.04, 0); wall.position.set(0, 2, -0.04); side.position.set(-0.04, 2, 3);
    for (const part of this.dummy) part.visible = kind === 'character' && !real;
    this.figure.visible = real; this.figure.rotation.y = this.turn;
    if (kind === 'wall') {   // what flies up flies out of the wall
      spot.position.y = 1; spot.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, 1));
      surface.position.copy(spot.position); surface.quaternion.copy(spot.quaternion);
    } else if (kind === 'corner') { wall.position.x = 3.5; floor.position.set(3.5, -0.04, 3); } else if (kind === 'character') {
      if (real) this.figure.scale.setScalar(tall / this.marks.tall); else {
        body.position.set(0, 0.66 * size, 0); head.position.set(0, 1.9 * size, 0); nose.position.set(Math.sin(this.turn) * 0.44 * size, 1.86 * size, Math.cos(this.turn) * 0.44 * size);
        body.scale.set(0.8 * size, 1.2 * size, 0.65 * size); head.scale.setScalar(size); nose.scale.setScalar(size);
      }
      spot.position.set(...this.#point(this.anchor === 'auto' ? anchorOf(this.effect) : this.anchor, tall));
    }
    spot.position.add(new THREE.Vector3(...this.shift));
    this.axes.visible = kind !== 'none'; this.axes.position.copy(spot.position); this.axes.quaternion.copy(spot.quaternion);
    for (const g of [spot, surface, this.group]) g.updateMatrixWorld(true);
    this.group.traverse(one => one.layers.enable(SOLID));   // the air behind them is not seen
  }

  /** The place on the figure; a model with a skeleton says itself where its head is: a beast has it at the front, not over the middle. */
  #point(anchor, tall) { return this.#turned(this.#ahead(anchor, tall)); }
  #turned([x, y, z]) { const c = Math.cos(this.turn), s = Math.sin(this.turn); return [x * c + z * s, y, z * c - x * s]; }
  #ahead(anchor, tall) {
    const head = this.model && this.marks.head, k = head ? tall / this.marks.tall : 0;
    if (anchor === 'feet') return [0, 0, 0];
    if (anchor === 'head') return [head ? head[0] * k : 0, tall + 0.06, head ? head[2] * k : 0];
    if (anchor === 'mouth') return head ? [head[0] * k, head[1] * k, head[2] * k + 0.17 * tall] : [0, tall * 0.78, 0.4 * this.size];
    return [0, tall * 0.53, 0];
  }

  take(effect) { this.effect = effect; for (const id of [...this.where.keys()]) if (!effect.layers.some(l => l.id === id)) this.where.delete(id); this.set({}); }
  place(id, where) { if (where === 'auto') this.where.delete(id); else this.where.set(id, where); }
  /** The group a layer hangs in. */
  frameOf(l) { const said = this.where.get(l?.id); return this.kind !== 'none' && (said === 'surface' || (said !== 'effect' && this.snap && l?.renderMode === 'surface3d')) ? this.surface : this.spot; }

  /** A model of the project in place of the dummy: on the floor, its middle at the middle, its face to the viewer. ``front`` — where it looks,
   *  ``head`` — the joint of its head in the world. null puts the dummy back. The one that stood here is given back to be cleared away. */
  put(model, { front, head } = {}) {
    const { THREE } = this, was = this.model;
    let marks = null, turned = null;
    if (model) {
      turned = new THREE.Group(); turned.add(model); turned.rotation.y = front ? -Math.atan2(front.x, front.z) : 0; turned.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(turned, true), tall = box.max.y - box.min.y;
      if (!Number.isFinite(tall) || tall < 1e-5) throw new Error('у модели нет высоты');
      const middle = new THREE.Vector3((box.min.x + box.max.x) / 2, box.min.y, (box.min.z + box.max.z) / 2);
      marks = { tall, head: head ? head.clone().applyMatrix4(turned.matrixWorld).sub(middle).toArray() : null };
      turned.position.sub(middle);
    }
    this.figure.clear(); if (turned) this.figure.add(turned);
    this.model = model; this.marks = marks;
    this.set({});
    return was;
  }

  /** What stands here as bodies particles can strike: {id, form, at, up, size, tall} in the numbers of the group ``frame``. */
  bodies(frame) {
    const { THREE, kind, size } = this, plane = (id, ...up) => ({ id, form: 'plane', at: [0, 0, 0], up }), list = kind === 'none' ? [] : [plane('floor', 0, 1, 0)];
    if (kind === 'wall' || kind === 'corner') list.push(plane('wall', 0, 0, 1));
    if (kind === 'corner') list.push(plane('side', 1, 0, 0));
    if (kind === 'character') list.push(...(this.model ? this.#turnedBack(() => this.#built()).map(b => ({ ...b, at: this.#turned(b.at) })) : [{ id: 'body', form: 'pillar', at: [0, 0.66 * size, 0], up: [0, 1, 0], size: 0.82 * size, tall: 1.4 * size }, { id: 'head', form: 'ball', at: [0, 1.9 * size, 0], up: [0, 1, 0], size: 0.9 * size }]));
    const back = frame.matrixWorld.clone().invert();
    return list.map(b => ({ ...b, at: new THREE.Vector3(...b.at).applyMatrix4(back).toArray(), up: new THREE.Vector3(...b.up).transformDirection(back).toArray() }));
  }
  #turnedBack(how) { const { figure, turn } = this, put = y => { figure.rotation.y = y; figure.updateMatrixWorld(true); }; put(0); try { return how(); } finally { put(turn); } }
  /** A model in a few bodies: one who stands upright is a pillar as thick as the trunk, whatever the arms do; a beast on four legs is a box. The head is a ball. */
  #built() {
    const { THREE, figure, marks } = this, tall = TALL * this.size, points = [], box = new THREE.Box3().setFromObject(figure), { x: wide, z: deep } = box.getSize(new THREE.Vector3()), head = marks.head?.map(v => v * tall / marks.tall);
    figure.traverse(one => {
      const at = one.isMesh && one.geometry.getAttribute('position'); if (!at) return;
      for (let i = 0, by = Math.max(1, Math.floor(at.count / 1500)); i < at.count; i += by) points.push(one.getVertexPosition(i, new THREE.Vector3()).applyMatrix4(one.matrixWorld));
    });
    const share = (list, part) => list.sort((a, b) => a - b)[Math.floor(list.length * part)] || 0, middle = list => share(list, 0.5);
    if (deep > tall * 0.8) return [{ id: 'body', form: 'box', at: [0, tall * 0.45, 0], up: [0, 1, 0], size: Math.min(wide, deep) * 0.9, tall: tall * 0.7 }, ...(head ? [{ id: 'head', form: 'ball', at: head, up: [0, 1, 0], size: tall * 0.45 }] : [])];
    const top = head ? head[1] - tall * 0.02 : tall * 0.85, trunk = points.filter(p => p.y > top * 0.35 && p.y < top * 0.85 && Math.abs(p.x) < tall * 0.2), x = middle(trunk.map(p => p.x)), z = middle(trunk.map(p => p.z));
    const thick = Math.max(tall * 0.12, share(trunk.map(p => Math.hypot(p.x - x, p.z - z)), 0.75) * 2), skull = Math.max(tall - top, thick * 0.75);
    return [{ id: 'body', form: 'pillar', at: [x, top / 2, z], up: [0, 1, 0], size: thick, tall: top }, { id: 'head', form: 'ball', at: [head?.[0] ?? x, tall - skull / 2, head?.[2] ?? z], up: [0, 1, 0], size: skull }];
  }

  /** The figure that stands here: the camera leaves room for it too. */
  bounds() {
    const box = new this.THREE.Box3();
    for (const o of [...this.dummy, this.figure]) if (o.visible) box.union(new this.THREE.Box3().setFromObject(o));
    return box;
  }
}
