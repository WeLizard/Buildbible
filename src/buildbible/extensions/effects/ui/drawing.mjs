// An effect in a scene of three.js: a body for every layer, put where the layer is at a moment of time. No page here: whoever wants to show
// an effect gives the library, the way to a picture and a camera.
import { beyond, Cloud, cloudOf } from './cloud.mjs';
import { clamp, instances, isDrawn } from './effect.mjs';
import { brought, carriedAt, keyed, poseAt, wayOf, wholeAt } from './keys.mjs';
import { matterOf } from './admix.mjs';
import { compileFlow, judged, onlyAir } from './flow.mjs';
import { Lamps } from './lamps.mjs';
import { looped, swapped } from './loop.mjs';
import { motionCome, sheetOf } from './motion.mjs';
import { orbitPoint, particleAt, stainEdge, stainRadius, swayAt, tilted, trailPoint, trailWindow } from './particles.mjs';
import { flatBody } from './shapes.mjs';

const RAD = Math.PI / 180;
const tube = l => l.renderMode === 'trail3d' && l.trailPath && l.trailPath !== 'arc';
const SIDES = 8, SEGMENTS = 96;
const RIBBON = 32, EDGE = 48, MANY = 60, SAMPLE = 400, CLOUD = new Set(['burst3d', 'mesh3d']), BARE = new Set(['mesh3d', 'trail3d', 'symbol3d']);   // BARE: a picture has no place on such a body

export const placeAt = (l, t) => { const { x, y, z } = poseAt(l, t); return { x, y, z }; };
/** How much of a layer is seen at a moment: its own opacity, its coming and its going. */
export function seenAt(l, t, { seen } = poseAt(l, t)) {
  if (l.fadeIn > 0) seen *= clamp((t - l.start) / l.fadeIn, 0, 1);
  if (l.fadeOut > 0) seen *= clamp((l.end - t) / l.fadeOut, 0, 1);
  if (l.swap) seen *= swapped(l.swap, t);
  return clamp(seen, 0, 1);
}
/** The box of a shell as the layer is tilted, for a size of one: where its middle is and how far it goes each way. */
function tiltedBox(box, l) {
  if (!box) return null;
  const corners = []; for (const x of [-box.wide, box.wide]) for (const y of [box.middle - box.high, box.middle + box.high]) for (const z of [-box.wide, box.wide]) corners.push(tilted({ x, y, z }, l.tiltX, l.tiltY, l.rotationStart));
  const ends = ['x', 'y', 'z'].map(axis => { const all = corners.map(c => c[axis]); return [Math.min(...all), Math.max(...all)]; });
  return { at: ends.map(([a, b]) => (a + b) / 2), half: ends.map(([a, b]) => (b - a) / 2) };
}
/** What a body is built of: while these words are the same, the layer only moves. */
const bodyOf = l => [l.renderMode, Boolean(tube(l)), ...(CLOUD.has(l.renderMode) ? [cloudOf(l)] : isDrawn(l) ? [Boolean(l.asset), l.symbolShape] : l.renderMode === 'orbit3d' ? [l.orbitCount] : [])].join('|');

export class Drawing {
  /** ``address(path)`` — where the picture of a layer is read from, '' when there is none; ``again`` is told when a picture has come.
   *  ``hdr`` — it is drawn for light.mjs, which shows what is brighter than the screen can; ``warms`` — somebody builds the programs before a body is shown,
   *  ``rough`` — the frames of a sheet only melt one into another: for a picture as small as a stamp. */
  constructor(THREE, address, again = () => {}) {
    Object.assign(this, { THREE, address, again, hdr: false, warms: false, rough: false, moves: Promise.resolve(), root: new THREE.Group(), bodies: new Map(), pictures: new Map(), layers: [], said: [], whole: {}, carriers: new Map() });
    this.plane = new THREE.PlaneGeometry(1, 1); this.lamps = new Lamps(THREE);
    this.local = { quaternion: new THREE.Quaternion() }; this.own = new THREE.Quaternion(); this.upright = new THREE.Vector3(0, 0, 1);
    this.find = id => this.layers.find(l => l.id === id) || null;
  }

  /** Takes the layers of an effect; the answer comes when every picture of theirs is there or is known to be lost. ``moves`` — when it is known how the frames of every sheet go over into each other. */
  async take(effect) {
    this.said = effect.layers; this.layers = looped(effect); this.whole = { keys: effect.keys, unity: effect.unity };
    const ids = new Set(this.layers.map(l => l.id));
    for (const [id, body] of this.bodies) if (!ids.has(id)) this.#remove(id, body);
    const comes = [], moves = [];
    for (const l of this.layers) {
      let body = this.bodies.get(l.id); const changed = body && body.what !== bodyOf(l);
      if (changed) { this.#remove(l.id, body); body = null; }
      if (!body) { body = this.#build(l); body.what = bodyOf(l); body.cold = this.warms && (changed ? 'changed' : 'new'); body.node.userData.layer = l.of || l.id; this.root.add(body.node); this.bodies.set(l.id, body); }
      const url = l.asset ? this.address(l.asset) || 'none' : '';
      if (body.url !== url) { body.url = url; body.map = null; body.lost = false; body.comes = url ? this.#dress(body, url) : null; if (url) comes.push(body.comes); }
      const sheet = !this.rough && body.comes && body.cloud && l.flow && compileFlow(l.flow).sheet?.params;
      if (sheet && sheet.take !== 'own') moves.push(body.comes.then(() => body.map && !body.gone && motionCome(this.THREE, body.map, sheetOf(sheet))).then(this.again));
    }
    this.#clear(); this.moves = Promise.all(moves);
    await Promise.all(comes);
  }

  async #dress(body, url) {
    const map = await this.#picture(url);
    if (body.url !== url || body.gone) return;
    body.map = map; body.lost = !map;
    this.again();
  }

  /** Bodies the card has no programs for yet. A new one is not seen until ``warmed``; while one that was there is made anew (``waits``) the scene is better left as it is. */
  get cold() { return [...this.bodies.values()].filter(b => b.cold); }
  get waits() { return this.cold.some(b => b.cold === 'changed'); }
  warmed(bodies) { for (const b of bodies) b.cold = ''; }
  /** Whether a layer bends the air before the camera, and whether it does now. */
  get bending() { return [...this.bodies.values()].some(({ cloud }) => cloud?.air); }
  get bends() { return [...this.bodies.values()].some(({ cloud, node }) => cloud?.air && node.visible && node.parent?.visible !== false); }

  /** The pictures of layers that are not to be found, as the layers name them. */
  get lost() { return [...new Set(this.layers.filter(l => l.asset && this.bodies.get(l.id)?.lost).map(l => l.asset))]; }

  /** A picture as a texture; null when it cannot be read. */
  #picture(url) {
    const { THREE } = this;
    if (url === 'none') return Promise.resolve(null);
    if (!this.pictures.has(url)) {
      this.pictures.set(url, new THREE.TextureLoader().loadAsync(url).then(map => {
        map.colorSpace = THREE.SRGBColorSpace; map.magFilter = THREE.LinearFilter; map.minFilter = THREE.LinearMipmapLinearFilter;
        return map;
      }).catch(() => { this.pictures.delete(url); return null; }));
    }
    return this.pictures.get(url);
  }

  /** Pictures of effects seen before leave the video card, the oldest first, once there are many. */
  #clear() {
    const used = new Set([...this.bodies.values()].map(b => b.url));
    for (const [url, come] of this.pictures) { if (this.pictures.size <= MANY) return; if (!used.has(url)) { this.pictures.delete(url); come.then(map => map?.dispose()); } }
  }

  #flat(material) { return new this.THREE.MeshBasicMaterial({ transparent: true, depthTest: true, depthWrite: false, side: this.THREE.DoubleSide, ...material }); }

  #build(l) {
    const { THREE } = this;
    if (l.renderMode === 'billboard') { const material = new THREE.SpriteMaterial({ transparent: true, depthWrite: false }); return { node: new THREE.Sprite(material), materials: [material], own: [] }; }
    if (l.renderMode === 'plane3d') { const material = this.#flat(); return { node: new THREE.Mesh(this.plane, material), materials: [material], own: [] }; }
    if (CLOUD.has(l.renderMode)) { const cloud = new Cloud(THREE, l, this.lamps); return { node: cloud.node, materials: cloud.materials, own: cloud.own, cloud }; }
    const node = new THREE.Group();
    if (l.renderMode === 'orbit3d') {
      const material = new THREE.SpriteMaterial({ transparent: true, depthTest: true, depthWrite: false });
      for (let i = 0; i < l.orbitCount; i += 1) node.add(new THREE.Sprite(material));
      return { node, materials: [material], own: [] };
    }
    const own = [], materials = [], add = (geometry, how) => { const material = this.#flat(how), mesh = new THREE.Mesh(geometry, material); materials.push(material); node.add(mesh); return mesh; };
    if (l.renderMode === 'symbol3d') { own.push(flatBody(THREE, l.symbolShape)); add(own[0], { vertexColors: true }); }
    else own.push(add(this.#strip(l), { vertexColors: true, ...(tube(l) ? { side: THREE.FrontSide } : {}) }).geometry);
    for (const one of node.children) one.frustumCulled = l.renderMode === 'symbol3d';
    return { node, materials, own };
  }

  /** The net of a trail (two edges along its way) or of a stain (its picture, or a fan from the middle to the edge). */
  #strip(l) {
    const { THREE } = this, trail = l.renderMode === 'trail3d', points = tube(l) ? (SEGMENTS + 1) * SIDES : trail ? (RIBBON + 1) * 2 : l.asset ? 4 : EDGE + 2, g = new THREE.BufferGeometry(), faces = [];
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(points * 3), 3));
    g.setAttribute('color', new THREE.BufferAttribute(new Float32Array(points * 4).fill(1), 4));
    if (tube(l)) {
      for (let i = 0; i < SEGMENTS; i++) for (let j = 0; j < SIDES; j++) {
        const a = i * SIDES + j, b = i * SIDES + (j + 1) % SIDES;
        faces.push(a, b, a + SIDES, b, b + SIDES, a + SIDES);
      }
    } else if (trail) for (let i = 0; i < RIBBON; i += 1) faces.push(i * 2, i * 2 + 1, i * 2 + 2, i * 2 + 1, i * 2 + 3, i * 2 + 2);
    else if (l.asset) { faces.push(0, 1, 2, 0, 2, 3); g.setAttribute('uv', new THREE.Float32BufferAttribute([0, 0, 1, 0, 1, 1, 0, 1], 2)); } else for (let i = 1; i <= EDGE; i += 1) faces.push(0, i, i + 1);
    g.setIndex(faces);
    return g;
  }

  /** The group in a frame that carries the effect as a whole along its keys. */
  carrier(frame) {
    let one = this.carriers.get(frame);
    if (!one) { one = new this.THREE.Group(); this.carriers.set(frame, one); }
    if (one.parent !== frame) frame.add(one);
    return one;
  }

  /** Puts every layer where it is at the second ``t``. ``frameOf(layer)`` — the group it hangs in, ``solid`` — there is something in the scene
   *  that may cover pictures, ``held`` — {id, end}: a layer whose first or last point is in the person's hand is seen whenever it lives. */
  draw(t, camera, { frameOf = () => this.root, solid = false, held = null } = {}) {
    const whole = wholeAt(this.whole, t), to = carriedAt(this.whole, t);
    const home = l => frameOf(l.of ? this.find(l.of) : l);   // what is left of the last round hangs where its layer does
    for (const frame of new Set(this.layers.map(home))) {
      const one = this.carrier(frame);
      one.position.set(to.x, to.y, to.z); one.quaternion.setFromAxisAngle(this.upright, to.turn); one.scale.set(to.wide, to.tall, to.deep);
      one.visible = whole.seen > 0.002 && Math.abs(to.wide * to.tall * to.deep) > 1e-9;
    }
    for (const l of this.layers) {
      const body = this.bodies.get(l.id), hung = home(l), frame = this.carrier(hung), hand = held?.id === l.id ? held.end : '';
      if (body?.what !== bodyOf(l)) continue;   // the layer has just been told to be something else, its new body comes with `take`
      if (body.node.parent !== frame) frame.add(body.node);
      if ((!hand && (!l.visible || t < l.start || t > l.end)) || body.cold || (l.asset && !body.map && !BARE.has(l.renderMode))) { body.node.visible = false; continue; }
      this.local.quaternion.copy(hung.quaternion).multiply(frame.quaternion).invert().multiply(camera.quaternion);
      this.#put(l, body, hand && isDrawn(l) ? (hand === 'start' ? l.start + 0.05 : clamp(t, l.start, l.end)) : t, hand, solid, whole);
    }
    this.#shine(t, camera);
  }

  /** The layers that light what is round them. */
  #shine(t, camera) {
    const { THREE, lamps } = this, found = [];
    for (const l of this.layers) {
      const { cloud, node } = this.bodies.get(l.id) || {}, one = cloud && node.visible ? cloud.lamp(l, t, this.find, node.userData.seen) : null; if (!one) continue;
      node.updateWorldMatrix(true, false);
      found.push({ id: l.id, at: new THREE.Vector3(one.x, one.y, one.z).applyMatrix4(node.matrixWorld), colour: one.colour, power: one.power, reach: one.reach * node.matrixWorld.getMaxScaleOnAxis() });
    }
    lamps.set(found, camera);
    for (const l of this.layers) this.bodies.get(l.id)?.cloud?.lit(lamps.of(l.id), l.blend !== 'additive');
  }

  #put(l, body, t, hand, solid, whole) {
    const { THREE } = this, { node } = body, p = hand && !isDrawn(l) ? Number(hand === 'end') : wayOf(l, t), pose = poseAt(l, t, p), { x, y, z, turn, wide, tall } = pose;
    let seen = seenAt(l, t, pose) * whole.seen, { scale } = pose;
    if (hand) { seen = Math.max(0.65, seen); scale = Math.max(0.3, scale); }
    node.visible = seen > 0.002 && Math.abs(scale * wide * tall) > 1e-6;
    if (!node.visible) return;
    const order = l.renderMode === 'orbit3d' ? 0 : l.z;
    const picture = body.map?.image, aspect = l.aspectMode === 'native' && picture?.width && picture?.height ? picture.width / picture.height : 1, sideX = l.flipX ? -1 : 1, sideY = l.flipY ? -1 : 1;
    const map = BARE.has(l.renderMode) ? null : body.map, blending = l.blend === 'additive' ? THREE.AdditiveBlending : THREE.NormalBlending;
    if (body.cloud) {
      const sway = swayAt(l, t), way = l.scaleStart + (l.scaleEnd - l.scaleStart) * p;
      node.position.set(sway?.x || 0, sway?.y || 0, sway?.z || 0); node.quaternion.setFromAxisAngle(this.upright, sway?.turn || 0); node.scale.set(sway?.wide ?? 1, sway?.tall ?? 1, sway?.deep ?? 1);
      node.userData.seen = seen;
      if (sway?.turn) this.local.quaternion.premultiply(this.own.copy(node.quaternion).invert());
      body.cloud.put(l, t, { seen, scale: hand ? Math.max(0.3, way) : way, aspect, map, blending, order: l.z * 1e-4, facing: this.local.quaternion, find: this.find, hdr: this.hdr, rough: this.rough });
      return;
    }
    for (const m of body.materials) {
      if (m.map !== map) { m.map = map; m.needsUpdate = true; }
      m.blending = blending; m.opacity = seen;
      if (isDrawn(l)) m.color.set(l.tint);
    }
    if (l.renderMode === 'billboard' || l.renderMode === 'plane3d') {
      const [material] = body.materials;
      material.depthTest = solid;
      node.position.set(x, y, z + l.z * 0.001); node.renderOrder = order;
      node.scale.set(scale * wide * aspect * sideX, scale * tall * sideY, 1);
      if (l.renderMode === 'plane3d') { node.rotation.set(l.tiltX * RAD, l.tiltY * RAD, turn * RAD, 'XYZ'); if (l.foot) node.position.add(new THREE.Vector3(0, scale * tall / 2, 0).applyEuler(node.rotation)); }
      else { material.rotation = (turn + whole.turn) * RAD; node.center.set(0.5, l.foot ? (sideY > 0 ? 0 : 1) : 0.5); }
    } else if (l.renderMode === 'orbit3d') {
      node.position.set(x, y, z); node.scale.set(scale * wide, scale * tall, scale); body.materials[0].rotation = whole.turn * RAD;
      node.children.forEach((one, i) => { const o = orbitPoint(i, l.orbitCount, l.orbitRadius, turn, l.tiltX, l.tiltY); one.position.set(o.x, o.y, o.z); one.scale.set(l.orbitSize * aspect * sideX, l.orbitSize * sideY, 1); });
    } else if (l.renderMode === 'symbol3d') {
      const [one] = node.children;
      one.position.set(x, y, z + l.z * 0.003).applyQuaternion(this.local.quaternion); one.renderOrder = order;
      one.quaternion.copy(this.local.quaternion); one.rotateZ((turn + whole.turn) * RAD);
      one.scale.set(scale * wide * sideX, scale * tall * sideY, scale);
      if (l.foot) one.position.add(new THREE.Vector3(0, scale * tall / 2, 0).applyQuaternion(one.quaternion));
    } else if (l.renderMode === 'trail3d') this.#trail(l, node.children[0], t, scale);
    else this.#stain(l, node.children[0], t, { ...pose, scale });
  }

  #trail(l, one, t, scale) {
    const { THREE } = this, [from, to] = trailWindow(l, t), at = one.geometry.getAttribute('position'), colour = one.geometry.getAttribute('color');
    one.visible = to > from;
    if (!one.visible) return;
    const axis = new THREE.Vector3(0, 0, 1).applyEuler(new THREE.Euler(l.tiltX * RAD, l.tiltY * RAD, 0)), along = new THREE.Vector3(), side = new THREE.Vector3();
    const round = tube(l), steps = round ? SEGMENTS : RIBBON, normal = new THREE.Vector3();
    for (let i = 0; i <= steps; i += 1) {
      const u = i / steps, when = from + (to - from) * u, p = trailPoint(l, when), a = trailPoint(l, when - 0.001), b = trailPoint(l, when + 0.001);
      along.set(b.x - a.x, b.y - a.y, b.z - a.z);
      if (along.lengthSq() < 1e-9) along.set(1, 0, 0);
      const radius = l.trailWidth * scale * 0.5 * Math.max(0, Math.sin(u * Math.PI)) ** 0.6;
      if (round) {
        along.normalize();
        // Transport the previous frame, avoiding sudden changes of orientation at bends.
        side.crossVectors(axis, along);
        if (side.lengthSq() < 1e-8) side.crossVectors(Math.abs(along.y) < 0.9 ? axis.set(0, 1, 0) : axis.set(1, 0, 0), along);
        side.normalize();
        axis.crossVectors(along, side);
        for (let j = 0; j < SIDES; j++) {
          const a = 2 * Math.PI * j / SIDES, k = i * SIDES + j;
          normal.copy(side).multiplyScalar(Math.cos(a)).addScaledVector(axis, Math.sin(a));
          at.setXYZ(k, p.x + radius * normal.x, p.y + radius * normal.y, p.z + radius * normal.z);
          colour.setXYZW(k, 1, 1, 1, Math.sqrt(u));
        }
        continue;
      }
      side.crossVectors(axis, along).normalize().multiplyScalar(radius);
      at.setXYZ(i * 2, p.x - side.x, p.y - side.y, p.z - side.z); at.setXYZ(i * 2 + 1, p.x + side.x, p.y + side.y, p.z + side.z);
      colour.setXYZW(i * 2, 1, 1, 1, u * u); colour.setXYZW(i * 2 + 1, 1, 1, 1, u * u);
    }
    at.needsUpdate = colour.needsUpdate = true;
    one.geometry.computeBoundingSphere();
  }

  #stain(l, one, t, { x, y, z, scale, wide, tall, turn }) {
    const { THREE } = this, at = one.geometry.getAttribute('position');
    one.visible = true;
    one.position.set(x, y, z); one.rotation.set(l.tiltX * RAD, l.tiltY * RAD, turn * RAD, 'XYZ');
    one.position.add(new THREE.Vector3(0, 0, -0.005).applyEuler(one.rotation));   // a hair away from the surface it lies on
    const side = stainRadius(l, t) * scale * 2;
    one.scale.set(side * wide, side * tall, side);
    if (l.asset) [[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]].forEach((p, i) => at.setXYZ(i, p[0], p[1], 0));
    else { at.setXYZ(0, 0, 0, 0); for (let i = 0; i <= EDGE; i += 1) { const p = stainEdge(l, i, EDGE); at.setXYZ(i + 1, p.x, p.y, 0); } }
    at.needsUpdate = true;
    one.geometry.computeBoundingSphere();
  }

  /** The layer under a ray, the nearest to the viewer; '' when there is none. What is mixed in gives way to what it was mixed into, the air to all. */
  hit(ray) { return this.#under(ray, 0) || this.#under(ray, 1) || this.#under(ray, 2); }
  #under(ray, rank) {
    const nodes = this.layers.filter(l => (onlyAir(l) ? 2 : matterOf(l.of || l.id) ? 1 : 0) === rank).map(l => this.bodies.get(l.id)?.node).filter(n => n?.visible);
    let node = ray.intersectObjects(nodes).sort((a, b) => b.object.renderOrder - a.object.renderOrder || a.distance - b.distance)[0]?.object;
    while (node && !node.userData.layer) node = node.parent;
    return node?.userData.layer || '';
  }

  /** Specks are drawn no smaller than ``least``, at most six times as large as they are: in a picture as small as a stamp nobody would see them. Whether any was. */
  embolden(least) {
    let any = false;
    for (const l of this.layers) {
      const body = this.bodies.get(l.id), most = (body?.cloud?.largest() || 0) * (body?.node.scale.x || 1), by = most > 0 ? Math.min(6, least / most) : 1;
      if (by > 1) { l.particleSize *= by; l.sizeEnd *= by; any = true; }
    }
    return any;
  }

  /** Every place the effect is seen at through its whole life, as corners of the boxes its layers fill: what a camera is fitted to. What has faded
   *  does not count, and neither do the few particles that have flown far from all the others. */
  reach(frameOf = () => this.root) {
    const { THREE } = this, out = [], led = Boolean(this.whole.keys);
    for (const l of judged(this.said.filter(one => one.visible))) {
      const frame = frameOf(l), ends = [[], [], []], starts = [[], [], []];
      let ways = [];   // what carries a point at this moment: the keys of its layer, then those of the whole
      const put = (p, ...h) => {
        let at = { x: p.x, y: p.y, z: p.z || 0 }, [x, y = x, z = x] = h;
        for (const s of ways) { at = brought(s, at); const c = Math.abs(s.cos), n = Math.abs(s.sin); [x, y, z] = [c * s.wide * x + n * s.tall * y, n * s.wide * x + c * s.tall * y, s.deep * z]; }
        [[at.x, x], [at.y, y], [at.z, z]].forEach(([middle, half], k) => { starts[k].push(middle - half); ends[k].push(middle + half); });
      };
      const moves = led || Boolean(l.keys), steps = isDrawn(l) || moves ? (moves ? 32 : 16) : 1, cloud = CLOUD.has(l.renderMode);
      for (let k = 0; k <= steps; k += 1) {
        const t = l.start + (l.end - l.start) * k / steps, pose = poseAt(l, t), seen = seenAt(l, t, pose) * (led ? wholeAt(this.whole, t).seen : 1), big = cloud || !l.keys ? Math.max(l.scaleStart, l.scaleEnd) : pose.scale * Math.max(pose.wide, pose.tall);
        if (moves && seen < 0.02) continue;
        ways = [cloud && swayAt(l, t), led && carriedAt(this.whole, t)].filter(Boolean);
        if (cloud) {
          const box = tiltedBox(this.bodies.get(l.id)?.cloud?.box, l), step = Math.max(1, Math.floor(instances(l) / SAMPLE));
          for (let i = 0; i < instances(l); i += step) {
            const p = particleAt(l, i, t, this.find);
            if (!p.alive || p.alpha * seen < 0.05) continue;
            const { half, lift, ends: more } = beyond(l, p, big), size = p.size * big;
            if (box) put({ x: p.x + box.at[0] * size, y: p.y + box.at[1] * size, z: p.z + box.at[2] * size }, ...box.half.map(h => h * size)); else put({ x: p.x, y: p.y + lift, z: p.z }, half);
            for (const end of more) put(end, half);
          }
        } else if (l.renderMode === 'trail3d') put(trailPoint(l, t), l.trailWidth * big / 2);
        else if (l.renderMode === 'symbol3d') put(pose, big * (l.foot ? 1.3 : 0.75)); else if (l.renderMode === 'surface3d') put(pose, l.surfaceRadius * big);
        else {
          const picture = this.bodies.get(l.id)?.map?.image, aspect = l.aspectMode === 'native' && picture?.width ? picture.width / picture.height : 1, half = Math.hypot(aspect, 1) / 2;
          const r = Math.max(big, 0.1) * (l.renderMode === 'orbit3d' ? l.orbitRadius + l.orbitSize * half : half) * (l.foot ? 2 : 1);
          put(pose, r);
        }
      }
      const many = starts[0].length, far = many > 200 ? Math.floor(many * 0.01) : 0, sort = list => list.sort((a, b) => a - b);
      if (!many) continue;
      const from = starts.map(list => sort(list)[far]), to = ends.map(list => sort(list)[many - 1 - far]);
      for (const x of [from[0], to[0]]) for (const y of [from[1], to[1]]) for (const z of [from[2], to[2]]) out.push(frame.localToWorld(new THREE.Vector3(x, y, z)));
    }
    return out;
  }

  #remove(id, body) {
    body.gone = true;
    body.node.removeFromParent();
    for (const one of [...body.own, ...body.materials]) one.dispose();
    this.bodies.delete(id);
  }

  dispose() {
    for (const [id, body] of [...this.bodies]) this.#remove(id, body);
    for (const come of this.pictures.values()) come.then(map => map?.dispose());
    for (const one of this.carriers.values()) one.removeFromParent();
    this.pictures.clear(); this.plane.dispose(); this.root.removeFromParent();
  }
}
