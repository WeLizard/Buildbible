// An effect in a scene of three.js: a body for every layer, put where the layer is at a moment of time. No page here: whoever wants to show
// an effect gives the library, the way to a picture and a camera.
import { clamp, instances, isDrawn } from './effect.mjs';
import { orbitPoint, particleAt, stainEdge, stainRadius, trailPoint, trailWindow } from './particles.mjs';
import { flatBody, solidBody } from './shapes.mjs';

const RAD = Math.PI / 180, mix = (a, b, t) => a + (b - a) * t;
const EASE = {
  linear: t => t, smooth: t => t * t * (3 - 2 * t), easeOut: t => 1 - (1 - t) ** 3,
  outBack: t => 1 + 2.70158 * (t - 1) ** 3 + 1.70158 * (t - 1) ** 2,
};
const tube = l => l.renderMode === 'trail3d' && l.trailPath && l.trailPath !== 'arc';
const SIDES = 8, SEGMENTS = 96;
const RIBBON = 32, EDGE = 48, MANY = 60, CLOUD = new Set(['burst3d', 'mesh3d']), BARE = new Set(['mesh3d', 'trail3d', 'symbol3d']);   // BARE: a picture has no place on such a body

/** How far a layer is on its way at a moment, from 0 to 1; one that jumps over its end goes a little beyond. */
export const wayOf = (l, t) => EASE[l.easing](clamp((t - l.start) / Math.max(0.0001, l.end - l.start), 0, 1));
export const placeAt = (l, t) => { const p = wayOf(l, t); return { x: mix(l.xStart, l.xEnd, p), y: mix(l.yStart, l.yEnd, p) }; };
/** How much of a layer is seen at a moment: its own opacity, its coming and its going. */
export function seenAt(l, t, p = wayOf(l, t)) {
  let seen = mix(l.opacityStart, l.opacityEnd, p);
  if (l.fadeIn > 0) seen *= clamp((t - l.start) / l.fadeIn, 0, 1);
  if (l.fadeOut > 0) seen *= clamp((l.end - t) / l.fadeOut, 0, 1);
  return clamp(seen, 0, 1);
}
/** What a body is built of: while these words are the same, the layer only moves. */
const bodyOf = l => [l.renderMode, Boolean(tube(l)), ...(isDrawn(l) ? [Boolean(l.asset), l.particleCount, l.renderMode === 'mesh3d' ? l.meshShape : l.renderMode === 'symbol3d' ? l.symbolShape : l.burstShape] : l.renderMode === 'orbit3d' ? [l.orbitCount] : [])].join('|');

export class Drawing {
  /** ``address(path)`` — where the picture of a layer is read from, '' when there is none; ``again`` is told when a picture has come. */
  constructor(THREE, address, again = () => {}) {
    Object.assign(this, { THREE, address, again, root: new THREE.Group(), bodies: new Map(), pictures: new Map(), layers: [] });
    this.plane = new THREE.PlaneGeometry(1, 1);
    this.local = { quaternion: new THREE.Quaternion() };
    this.tint = new THREE.Color();
  }

  /** Takes the layers of an effect; the answer comes when every picture of theirs is there or is known to be lost. */
  async take(effect) {
    this.layers = effect.layers;
    const ids = new Set(this.layers.map(l => l.id));
    for (const [id, body] of this.bodies) if (!ids.has(id)) this.#remove(id, body);
    const comes = [];
    for (const l of this.layers) {
      let body = this.bodies.get(l.id);
      if (body && body.what !== bodyOf(l)) { this.#remove(l.id, body); body = null; }
      if (!body) { body = this.#build(l); body.what = bodyOf(l); body.node.userData.layer = l.id; this.root.add(body.node); this.bodies.set(l.id, body); }
      const url = l.asset ? this.address(l.asset) || 'none' : '';
      if (body.url !== url) { body.url = url; body.map = null; body.lost = false; if (url) comes.push(this.#dress(body, url)); }
    }
    this.#clear();
    await Promise.all(comes);
  }

  async #dress(body, url) {
    const map = await this.#picture(url);
    if (body.url !== url || body.gone) return;
    body.map = map; body.lost = !map;
    this.again();
  }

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
    const node = new THREE.Group();
    if (l.renderMode === 'orbit3d') {
      const material = new THREE.SpriteMaterial({ transparent: true, depthTest: true, depthWrite: false });
      for (let i = 0; i < l.orbitCount; i += 1) node.add(new THREE.Sprite(material));
      return { node, materials: [material], own: [] };
    }
    const own = [], materials = [], add = (geometry, how) => { const material = this.#flat(how), mesh = new THREE.Mesh(geometry, material); materials.push(material); node.add(mesh); return mesh; };
    if (l.renderMode === 'symbol3d') { own.push(flatBody(THREE, l.symbolShape)); add(own[0], { vertexColors: true }); } else if (CLOUD.has(l.renderMode)) {
      const hard = l.renderMode === 'mesh3d', bare = hard || !l.asset;
      own.push(hard ? solidBody(THREE, l.meshShape) : l.asset ? new THREE.PlaneGeometry(1, 1) : flatBody(THREE, l.burstShape));
      for (let i = 0; i < l.particleCount; i += 1) add(own[0], { vertexColors: bare, ...(hard ? { side: THREE.FrontSide } : {}) });
      if (hard && l.meshShape === 'mist') for (const m of materials) {
        // Attenuate at grazing angles on a real sphere, including in the side camera.
        m.vertexColors = false;
        m.onBeforeCompile = shader => {
          shader.vertexShader = 'varying vec3 mistNormal;\n' + shader.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nmistNormal = normalMatrix * normal;');
          shader.fragmentShader = 'varying vec3 mistNormal;\n' + shader.fragmentShader.replace('#include <opaque_fragment>', 'diffuseColor.a *= pow(abs(normalize(mistNormal).z), 5.0);\n#include <opaque_fragment>');
        };
      }
    } else own.push(add(this.#strip(l), { vertexColors: true, ...(tube(l) ? { side: THREE.FrontSide } : {}) }).geometry);
    for (const one of node.children) one.frustumCulled = CLOUD.has(l.renderMode) || l.renderMode === 'symbol3d';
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

  /** Puts every layer where it is at the second ``t``. ``frameOf(layer)`` — the group it hangs in, ``solid`` — there is something in the scene
   *  that may cover pictures, ``held`` — {id, end}: a layer whose first or last point is in the person's hand is seen whenever it lives. */
  draw(t, camera, { frameOf = () => this.root, solid = false, held = null } = {}) {
    for (const l of this.layers) {
      const body = this.bodies.get(l.id), frame = frameOf(l), hand = held?.id === l.id ? held.end : '';
      if (body?.what !== bodyOf(l)) continue;   // the layer has just been told to be something else, its new body comes with `take`
      if (body.node.parent !== frame) frame.add(body.node);
      if ((!hand && (!l.visible || t < l.start || t > l.end)) || (l.asset && !body.map && !BARE.has(l.renderMode))) { body.node.visible = false; continue; }
      this.local.quaternion.copy(frame.quaternion).invert().multiply(camera.quaternion);
      this.#put(l, body, hand && isDrawn(l) ? (hand === 'start' ? l.start + 0.05 : clamp(t, l.start, l.end)) : t, hand, solid);
    }
  }

  #put(l, body, t, hand, solid) {
    const { THREE } = this, { node } = body, p = hand && !isDrawn(l) ? Number(hand === 'end') : wayOf(l, t), way = clamp((t - l.start) / Math.max(0.0001, l.end - l.start), 0, 1);
    let seen = seenAt(l, t, p), scale = mix(l.scaleStart, l.scaleEnd, p);
    if (hand) { seen = Math.max(0.65, seen); scale = Math.max(0.3, scale); }
    node.visible = seen > 0.002;
    if (!node.visible) return;
    const x = mix(l.xStart, l.xEnd, p), y = mix(l.yStart, l.yEnd, p), turn = mix(l.rotationStart, l.rotationEnd, p), order = l.renderMode === 'orbit3d' ? 0 : l.z;
    const picture = body.map?.image, aspect = l.aspectMode === 'native' && picture?.width && picture?.height ? picture.width / picture.height : 1, sideX = l.flipX ? -1 : 1, sideY = l.flipY ? -1 : 1;
    const map = BARE.has(l.renderMode) ? null : body.map, blending = l.blend === 'additive' ? THREE.AdditiveBlending : THREE.NormalBlending;
    for (const m of body.materials) {
      if (m.map !== map) { m.map = map; m.needsUpdate = true; }
      m.blending = blending; m.opacity = seen;
      if (isDrawn(l)) m.color.set(l.tint);
    }
    if (l.renderMode === 'billboard' || l.renderMode === 'plane3d') {
      const [material] = body.materials;
      material.depthTest = solid;
      node.position.set(x, y, l.z * 0.001); node.renderOrder = order;
      node.scale.set(scale * aspect * sideX, scale * sideY, 1);
      if (l.renderMode === 'plane3d') node.rotation.set(l.tiltX * RAD, l.tiltY * RAD, turn * RAD, 'XYZ'); else material.rotation = turn * RAD;
    } else if (l.renderMode === 'orbit3d') {
      node.position.set(x, y, 0); node.scale.setScalar(scale);
      node.children.forEach((one, i) => { const o = orbitPoint(i, l.orbitCount, l.orbitRadius, turn, l.tiltX, l.tiltY); one.position.set(o.x, o.y, o.z); one.scale.set(l.orbitSize * aspect * sideX, l.orbitSize * sideY, 1); });
    } else if (l.renderMode === 'symbol3d') {
      const [one] = node.children;
      one.position.set(x, y, l.z * 0.003).applyQuaternion(this.local.quaternion); one.renderOrder = order;
      one.quaternion.copy(this.local.quaternion); one.rotateZ(mix(l.rotationStart, l.rotationEnd, way) * RAD);
      one.scale.set(scale * sideX, scale * sideY, scale);
    } else if (CLOUD.has(l.renderMode)) {
      node.children.forEach((one, i) => {
        const at = particleAt(l, i, t);
        one.visible = at.alive;
        if (!at.alive) return;
        if (at.gradient) one.material.color.set(at.gradient.start).lerp(this.tint.set(at.gradient.end), at.mix);
        one.position.set(at.x, at.y, at.z); one.scale.setScalar(at.size * scale); one.material.opacity = seen * at.alpha;
        if (l.renderMode === 'burst3d') { one.quaternion.copy(this.local.quaternion); one.rotateZ(at.spin * RAD); if (body.map) one.scale.x *= aspect; } else { one.rotation.set(at.spin * RAD, at.spinY * RAD, at.spin * 0.37 * RAD); if (l.meshShape === 'droplet') one.scale.y *= 1.5; }
      });
    } else if (l.renderMode === 'trail3d') this.#trail(l, node.children[0], t, scale);
    else this.#stain(l, node.children[0], t, scale, x, y);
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

  #stain(l, one, t, scale, x, y) {
    const { THREE } = this, at = one.geometry.getAttribute('position');
    one.visible = true;
    one.position.set(x, y, 0); one.rotation.set(l.tiltX * RAD, l.tiltY * RAD, l.rotationStart * RAD, 'XYZ');
    one.position.add(new THREE.Vector3(0, 0, -0.005).applyEuler(one.rotation));   // a hair away from the surface it lies on
    one.scale.setScalar(stainRadius(l, t) * scale * 2);
    if (l.asset) [[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]].forEach((p, i) => at.setXYZ(i, p[0], p[1], 0));
    else { at.setXYZ(0, 0, 0, 0); for (let i = 0; i <= EDGE; i += 1) { const p = stainEdge(l, i, EDGE); at.setXYZ(i + 1, p.x, p.y, 0); } }
    at.needsUpdate = true;
    one.geometry.computeBoundingSphere();
  }

  /** The layer under a ray, the nearest to the viewer; '' when there is none. */
  hit(ray) {
    const nodes = [...this.bodies.values()].map(b => b.node).filter(n => n.visible);
    let node = ray.intersectObjects(nodes).sort((a, b) => b.object.renderOrder - a.object.renderOrder || a.distance - b.distance)[0]?.object;
    while (node && !node.userData.layer) node = node.parent;
    return node?.userData.layer || '';
  }

  /** Every place the effect reaches through its whole life, as points of the world with room around them: what a camera is fitted to. */
  reach(frameOf = () => this.root) {
    const { THREE } = this, out = [], most = l => Math.max(l.scaleStart, l.scaleEnd);
    for (const l of this.layers) {
      if (!l.visible) continue;
      const frame = frameOf(l), put = (p, r) => { const v = frame.localToWorld(new THREE.Vector3(p.x, p.y, p.z || 0)); for (const dx of [-r, r]) for (const dy of [-r, r]) for (const dz of [-r, r]) out.push(v.clone().add(new THREE.Vector3(dx, dy, dz))); };
      if (isDrawn(l)) for (let k = 0; k <= 16; k += 1) {
        const t = l.start + (l.end - l.start) * k / 16;
        if (CLOUD.has(l.renderMode)) { for (let i = 0; i < instances(l); i += 1) { const p = particleAt(l, i, t); if (p.alive) put(p, p.size * most(l) * 0.75); } } else if (l.renderMode === 'trail3d') put(trailPoint(l, t), l.trailWidth);
        else if (l.renderMode === 'symbol3d') put(placeAt(l, t), most(l) * 0.75); else put(placeAt(l, t), l.surfaceRadius * most(l));
      } else {
        const picture = this.bodies.get(l.id)?.map?.image, aspect = l.aspectMode === 'native' && picture?.width ? picture.width / picture.height : 1, half = Math.hypot(aspect, 1) / 2;
        const r = Math.max(most(l), 0.1) * (l.renderMode === 'orbit3d' ? l.orbitRadius + l.orbitSize * half : half);
        for (const end of ['Start', 'End']) put({ x: l[`x${end}`], y: l[`y${end}`] }, r);
      }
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
    this.pictures.clear(); this.plane.dispose(); this.root.removeFromParent();
  }
}
