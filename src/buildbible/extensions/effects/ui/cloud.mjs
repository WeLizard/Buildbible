// The particles of a layer: one body for all of them, drawn at once by the video card. Two thousand cost it as much as two did before.
import { AIR, bendFragment } from './bend-look.mjs';
import { compileFlow, dyed, PAINT } from './flow.mjs';
import { boltOf, FORK, PARTS } from './bolt.mjs';
import { BLOCKY, BOLT_FRAGMENT, fragment, INKED, LOOKS, NOISE, paintKey, paintOf, PAINTED, SHARED, strengthOf, THREAD_FRAGMENT, THREAD_VERTEX, TUMBLING, UPRIGHT, VERTEX } from './looks.mjs';
import { lampAt, LAMPS, stepOf, together } from './lamps.mjs';
import { motionFor, sheetOf } from './motion.mjs';
import { particleAt, sourceAt, wayBack } from './particles.mjs';
import { flatBody, shellBody, SHELLS, solidBody } from './shapes.mjs';
import { crowded, Swarm } from './swarm.mjs';
import { FORMAT } from './format.mjs';
import { blockOf, VOLUME } from './volume.mjs';

const RAD = Math.PI / 180, LIVING = new Set(LOOKS), LINKS = 5, BOLTS = 64, SOME = 240, OPEN = new Set(['crescent', 'surge']);
/** What the picture of a particle is, in the words of looks.mjs. */
const lookOf = l => (l.renderMode === 'mesh3d' ? (l.meshShape === 'mist' ? 'mist' : SHELLS.has(l.meshShape) ? 'shell' : 'body') : l.asset ? 'picture' : LIVING.has(l.burstShape) ? l.burstShape : 'body');
/** What a cloud is built of: while these words are the same, it only moves. */
export const cloudOf = l => {
  const plan = l.flow ? compileFlow(l.flow) : null;
  return [l.particleCount, crowded(l), Boolean(l.asset), l.renderMode === 'mesh3d' ? l.meshShape : l.burstShape, Boolean(plan?.ink), Boolean(plan?.glow?.params.halo), Boolean(plan?.tail), Boolean(plan?.web), Boolean(plan?.flat), plan?.bolt ? plan.bolt.params.forks : -1, paintKey(plan?.paint || [])].join('|');
};

export class Cloud {
  /** ``lamps`` — what lights the effect from within (lamps.mjs), for all its bodies. */
  constructor(THREE, l, lamps = null) {
    Object.assign(this, { THREE, look: lookOf(l), many: crowded(l) ? l.particleCount : Math.min(l.particleCount, FORMAT.large.particles), solid: l.renderMode === 'mesh3d', round: l.meshShape === 'dome' || l.meshShape === 'globe', node: new THREE.Group(), materials: [], own: [], alive: 0, lamps });
    const plan = l.flow ? compileFlow(l.flow) : null; this.lies = Boolean(plan?.flat);
    const relief = plan?.paint.some(n => n.type === 'stream' && n.params.relief), form = this.look === 'shell' ? shellBody(THREE, l.meshShape, ...(relief ? [96, 56] : [])) : this.solid ? solidBody(THREE, l.meshShape) : this.look === 'body' ? flatBody(THREE, l.burstShape) : new THREE.PlaneGeometry(1, 1);
    this.colours = new Map(); this.list = Array.from({ length: this.many }, () => null);
    this.turn = new THREE.Quaternion(); this.about = new THREE.Quaternion(); this.euler = new THREE.Euler(); this.axis = new THREE.Vector3(); this.back = new THREE.Vector3(); this.about3 = new THREE.Vector3(); this.up = new THREE.Vector3(0, 1, 0);
    if (crowded(l)) { this.swarm = new Swarm(THREE, l, { look: this.look, solid: this.solid, open: OPEN.has(l.meshShape), upright: UPRIGHT.has(this.look), tumbling: TUMBLING.has(this.look), volume: VOLUME.has(this.look), paints: PAINT }); this.own.push(this.swarm); }
    this.order = new Uint32Array(this.swarm ? 0 : this.many);
    this.each = this.swarm ? {} : Object.fromEntries([['iPlace', 3], ['iTurn', 4], ['iSize', 3], ['iTint', 4], ['iLife', 4]].map(([name, n]) => {
      const a = new THREE.InstancedBufferAttribute(new Float32Array(this.many * n), n); a.setUsage(THREE.DynamicDrawUsage); return [name, a];
    }));
    this.paint = plan?.paint.length ? paintOf(plan.paint) : null; this.haze = plan?.dyes.length ? paintOf(plan.paint, 'tinge') : null;   // the haze around a body is dyed as the body is
    this.more = Math.min(3, Math.ceil((plan?.paint.length || 0) / 4));
    if (!this.swarm) for (let i = 0; i < this.more; i += 1) { const a = new THREE.InstancedBufferAttribute(new Float32Array(this.many * 4), 4); a.setUsage(THREE.DynamicDrawUsage); this.each[`iMore${i}`] = a; }
    const sides = this.solid && this.look !== 'shell' ? THREE.FrontSide : THREE.DoubleSide;
    if (plan?.ink && INKED.has(this.look)) this.outline = this.#add(this.look, form, { side: this.solid ? THREE.BackSide : THREE.DoubleSide }, true);
    if (plan?.glow?.params.halo) { const square = new THREE.PlaneGeometry(1, 1); this.#add('halo', square, { blending: THREE.AdditiveBlending }); square.dispose(); }
    if (plan?.tail) this.tail = this.#threads(this.many * (this.parts = this.many > 600 ? 5 : this.many > 200 ? 8 : 14), this.many);
    if (plan?.bolt) { const n = Math.min(this.many, BOLTS), { forks } = plan.bolt.params; this.bolt = this.#threads(n * (PARTS + Math.round(forks) * FORK), n * (1 + Math.round(forks)), BOLT_FRAGMENT); }
    if (plan?.web) this.web = this.#threads(Math.min(this.many * LINKS, 6000), Math.min(this.many * LINKS, 6000));
    this.main = this.#add(this.look, form, { side: sides });
    if (plan?.bend) { const square = new THREE.PlaneGeometry(1, 1), i = plan.paint.indexOf(plan.bend); this.air = this.#add('bend', square, { side: THREE.DoubleSide, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, fragmentShader: bendFragment(plan.bend.params.kind, strengthOf(i), SHARED, NOISE) }); this.air.layers.set(AIR); square.dispose(); }
    if (this.look === 'shell') this.main.material.forceSinglePass = false;   // its far wall first, then the near one
    if (this.look === 'shell') { form.computeBoundingBox(); const { min, max } = form.boundingBox; this.box = { wide: Math.max(-min.x, max.x, -min.z, max.z), high: (max.y - min.y) / 2, middle: (max.y + min.y) / 2 }; }   // what it fills when it turns about the upright axis
    form.dispose();
  }

  #add(look, form, how, outline = false) {
    const { THREE } = this, g = new THREE.InstancedBufferGeometry();
    g.setIndex(form.index);
    for (const name of ['position', 'normal', 'uv', 'color']) { const a = form.getAttribute(name); if (a) g.setAttribute(name, name === 'color' && a.itemSize === 3 ? four(THREE, a) : a); }
    const points = g.getAttribute('position').count;
    if (!g.getAttribute('uv')) g.setAttribute('uv', new THREE.Float32BufferAttribute(Array.from({ length: points }, (_, i) => [g.getAttribute('position').getX(i) + 0.5, g.getAttribute('position').getY(i) + 0.5]).flat(), 2));
    if (!g.getAttribute('normal')) g.setAttribute('normal', new THREE.Float32BufferAttribute(Array.from({ length: points }, () => [0, 0, 1]).flat(), 3));
    for (const [name, a] of Object.entries(this.each)) g.setAttribute(name, a);
    g.instanceCount = 0;
    const bend = look === 'bend', paint = bend ? null : look === 'halo' ? this.haze : this.paint, material = new THREE.ShaderMaterial({ transparent: true, depthTest: true, depthWrite: false, vertexShader: VERTEX, ...(bend ? {} : { fragmentShader: fragment(look, outline, paint) }),
      defines: { MORE: this.more, ...(bend ? { BEND: '', ...(this.lies ? { BEND_LIES: '' } : {}) } : {}), ...(this.lamps && look !== 'halo' && !bend && !outline ? { LAMPS, ...((this.solid && look !== 'mist') || this.lies ? { FIRM: '' } : {}) } : {}), ...(this.swarm ? { CROWD: 5 + this.more } : {}), ...(this.paint?.block ? { ROUND: Number(this.round) } : {}), ...(g.getAttribute('color') ? { BODY_COLOURS: '' } : {}), ...(look === 'halo' ? { HALO: '' } : {}), ...(look === 'shell' && this.paint?.relief >= 0 ? Object.fromEntries([['RELIEF', 'relief'], ['RELIEF_SCALE', 'scale'], ['RELIEF_FLOW', 'flow']].map(([name, key]) => [name, `p${this.paint.relief}_${key}`])) : {}) },
      uniforms: { ...(this.swarm ? this.swarm.seenBy() : {}), ...(this.lamps ? { ...this.lamps.uniforms, lampOwn: { value: -1 } } : {}), grow: { value: 0 }, grain: { value: 2.4 }, soft: { value: 0.12 }, ink: { value: 0 }, shadeBy: { value: 0.3 }, inkColour: { value: new THREE.Color(0) }, map: { value: null }, motion: { value: null }, hdr: { value: 0 }, ...(BLOCKY.has(look) || (this.paint?.block && look !== 'halo' && !bend) ? { block: { value: blockOf(THREE) } } : {}), ...(bend ? { bendPower: { value: 1 }, bendScale: { value: 1 }, bendFlow: { value: 1 } } : {}), ...(paint ? Object.fromEntries(Object.entries(paint.values).map(([name]) => [name, { value: null }])) : {}) }, ...how });
    const mesh = new THREE.Mesh(g, material);
    mesh.frustumCulled = false; mesh.userData.look = look;
    if (this.swarm) { g.instanceCount = this.many; mesh.onBeforeRender = renderer => this.swarm.run(renderer); }
    mesh.raycast = (ray, out) => this.#hit(mesh, ray, out);
    mesh.userData.around = (matrix, box) => this.around(matrix, box);
    this.node.add(mesh); this.materials.push(material); this.own.push(g);
    return mesh;
  }

  /** A net of thin strips turned to the viewer: ``links`` four-sided pieces, ``ways`` lines they make. */
  #threads(links, ways, look = THREAD_FRAGMENT) {
    const { THREE } = this, points = (links + ways) * 2, g = new THREE.BufferGeometry();
    const put = (name, n) => { const a = new THREE.BufferAttribute(new Float32Array(points * n), n); a.setUsage(THREE.DynamicDrawUsage); g.setAttribute(name, a); return a; };
    put('position', 3); put('tone', 4); put('across', 1); put('heat', 1);
    g.setIndex(new THREE.BufferAttribute(new Uint32Array(links * 6), 1)); g.setDrawRange(0, 0);
    const material = new THREE.ShaderMaterial({ transparent: true, depthTest: true, depthWrite: false, side: THREE.DoubleSide, vertexShader: THREAD_VERTEX, fragmentShader: look, uniforms: { hdr: { value: 0 } } }), mesh = new THREE.Mesh(g, material);
    mesh.frustumCulled = false; mesh.raycast = () => {}; mesh.userData.around = () => {};
    this.node.add(mesh); this.materials.push(material); this.own.push(g);
    return mesh;
  }

  #colour(hex) {
    let c = this.colours.get(hex);
    if (!c) { const k = new this.THREE.Color(hex); this.colours.set(hex, c = [k.r, k.g, k.b]); if (this.colours.size > 64) this.colours.delete(this.colours.keys().next().value); }
    return c;
  }

  /** Puts the particles where they are at the second ``t``; ``facing`` — how the viewer is turned in the place of the layer, ``find(id)`` — another layer. */
  put(l, t, { seen, scale, aspect, map, blending, order, facing, find, hdr = false, rough = false }) {
    const { THREE, list, each } = this, plan = l.flow ? compileFlow(l.flow) : null, sheet = plan?.sheet ? sheetOf(plan.sheet.params) : null, wide = sheet ? aspect * sheet.rows / sheet.columns : aspect, back = this.back.set(0, 0, 1).applyQuaternion(facing), [bx, by, bz] = [back.x, back.y, back.z];
    const flat = plan?.flat?.params, face = plan?.face?.params, { x: mx, y: my } = sourceAt(l, t);
    const dyes = plan?.dyes.length && (plan.tail || plan.bolt || plan.web) ? plan.dyes.map(([params, i]) => [params, i, ['a', 'b', 'c', 'd'].map(k => this.#colour(params[k]))]) : null;   // lines are drawn by a program of their own: they are dyed here
    if (this.swarm) { this.#crowd(l, t, { seen, scale, wide, blending, facing, find, back, plan, middle: [mx, my] }); this.#dress(l, plan, sheet, { order, seen, map, blending, hdr, rough }); return; }
    let n = 0;
    const apart = Math.max(1, Math.ceil(l.particleCount / this.many));   // where the card cannot count, only some of a crowd is shown
    for (let i = 0; i < l.particleCount; i += apart) { const p = particleAt(l, i, t, find); if (p.alive && p.size > 0) { p.index = i; p.deep = p.x * bx + p.y * by + p.z * bz; list[n++] = p; } }
    this.alive = n;
    const sorted = this.order.subarray(0, n); for (let i = 0; i < n; i += 1) sorted[i] = i;
    if (blending === THREE.NormalBlending) sorted.sort((a, b) => list[a].deep - list[b].deep || list[a].index - list[b].index);   // the farthest first; light adds up in any order
    const [place, turn, size, tint, life] = ['iPlace', 'iTurn', 'iSize', 'iTint', 'iLife'].map(k => each[k].array), plain = this.#colour(l.tint);
    const right = [1 - 2 * (facing.y ** 2 + facing.z ** 2), 2 * (facing.x * facing.y + facing.w * facing.z), 2 * (facing.x * facing.z - facing.w * facing.y)];
    const above = [2 * (facing.x * facing.y - facing.w * facing.z), 1 - 2 * (facing.x ** 2 + facing.z ** 2), 2 * (facing.y * facing.z + facing.w * facing.x)];
    for (let k = 0; k < n; k += 1) {
      const p = list[sorted[k]], s = p.size * scale, fast = p.stretch > 0 ? Math.min(p.most, Math.hypot(p.vx, p.vy, p.vz) * p.stretch) : 0, long = 1 + fast + (p.always || 0);
      let c = plain;
      if (p.gradient) { const steps = p.gradient.length - 1, at = Math.max(0, Math.min(0.99999, p.mix)) * steps, i = Math.floor(at), a = this.#colour(p.gradient[i]), b = this.#colour(p.gradient[i + 1]), f = at - i; c = [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f]; }
      p.colour = dyes ? dyes.reduce((now, [params, i, four_]) => dyed(now, params, four_, p.paint?.[i] ?? 1), c) : c; p.shown = p.alpha * seen; p.wide = s;
      place[k * 3] = p.x; place[k * 3 + 1] = p.y; place[k * 3 + 2] = p.z;
      if (sheet && plan.sheet.params.lift) { const up = plan.sheet.params.lift * s; place[k * 3] += above[0] * up; place[k * 3 + 1] += above[1] * up; place[k * 3 + 2] += above[2] * up; }   // what stands on the ground is held by its foot
      size[k * 3] = s * (this.look === 'picture' ? wide : 1); size[k * 3 + 1] = s * long * (this.solid && l.meshShape === 'droplet' && long === 1 ? 1.5 : 1); size[k * 3 + 2] = s;
      tint[k * 4] = c[0]; tint[k * 4 + 1] = c[1]; tint[k * 4 + 2] = c[2]; tint[k * 4 + 3] = p.shown;
      life[k * 4] = p.random; life[k * 4 + 1] = p.age / p.life; life[k * 4 + 2] = p.erode || 0; life[k * 4 + 3] = p.glow || 0;
      if (p.paint) for (let i = 0; i < p.paint.length && i < PAINTED; i += 1) each[`iMore${i >> 2}`].array[k * 4 + (i & 3)] = p.paint[i];
      const q = this.turn;
      if (face) {
        const to = face.by === 'way' ? this.axis.set(p.vx, p.vy, p.vz) : face.by === 'out' ? this.axis.set(p.x - mx, p.y - my, p.z) : this.axis.set(0, 1, 0);
        if (to.lengthSq() < 1e-8) to.set(0, 1, 0);
        to.normalize(); if (face.rise) { to.lerp(this.up, face.rise); if (to.lengthSq() < 1e-8) to.set(0, 1, 0); to.normalize(); }
        const own = (face.roll + p.age * l.spin) * RAD, plate = face.how === 'plate';
        if (plate) q.setFromUnitVectors(this.about3.set(0, 0, 1), to).multiply(this.about.setFromAxisAngle(this.about3, own));
        else if (this.solid) q.setFromUnitVectors(this.up, to).multiply(this.about.setFromAxisAngle(this.up, own + p.random * 6.2832));
        else { q.copy(facing).multiply(this.about.setFromAxisAngle(this.about3.set(0, 0, 1), Math.atan2(to.x * above[0] + to.y * above[1] + to.z * above[2], to.x * right[0] + to.y * right[1] + to.z * right[2]) - Math.PI / 2 + own)); }
      } else if (this.look === 'shell') q.setFromEuler(this.euler.set(l.tiltX * RAD, l.tiltY * RAD, l.rotationStart * RAD, 'XYZ')).multiply(this.about.setFromAxisAngle(this.up, p.random * (l.meshShape === 'crescent' || l.meshShape === 'surge' ? 0 : 6.2832) + p.age * l.spin * RAD));
      else if (flat) q.setFromEuler(this.euler.set(flat.x * RAD, flat.y * RAD, (UPRIGHT.has(this.look) ? l.rotationStart + p.age * l.spin : p.spin) * RAD));
      else if (fast > 0.02 && this.solid) q.setFromUnitVectors(this.up, this.axis.set(p.vx, p.vy, p.vz).normalize());
      else if (fast > 0.02) q.copy(facing).multiply(this.about.setFromAxisAngle(this.axis.set(0, 0, 1), Math.atan2(p.vx * above[0] + p.vy * above[1] + p.vz * above[2], p.vx * right[0] + p.vy * right[1] + p.vz * right[2]) - Math.PI / 2));
      else if (this.solid || TUMBLING.has(this.look)) q.setFromEuler(this.euler.set(p.spin * RAD, p.spinY * RAD, p.spin * 0.37 * RAD));
      else if (VOLUME.has(this.look)) q.copy(facing);   // its lamp stays above, whatever its number
      else q.copy(facing).multiply(this.about.setFromAxisAngle(this.axis.set(0, 0, 1), ((sheet && plan.sheet.params.take !== 'own') || UPRIGHT.has(this.look) ? l.rotationStart + p.age * l.spin : p.spin) * RAD));
      turn[k * 4] = q.x; turn[k * 4 + 1] = q.y; turn[k * 4 + 2] = q.z; turn[k * 4 + 3] = q.w;
    }
    for (const a of Object.values(each)) { a.clearUpdateRanges(); a.addUpdateRange(0, n * a.itemSize); a.needsUpdate = true; }
    for (const g of this.own) if (g.isInstancedBufferGeometry) g.instanceCount = n;
    this.#dress(l, plan, sheet, { order, seen, map, blending, hdr, rough });
    if (this.tail) this.#tails(l, t, plan.tail.params, back, find);
    if (this.bolt) this.#bolts(l, t, plan.bolt.params, back);
    if (this.web) this.#webs(plan.web.params, back);
  }

  /** What the bodies of the particles are told before they are drawn. */
  #dress(l, plan, sheet, { order, seen, map, blending, hdr, rough }) {
    const { THREE } = this;
    const ink = plan?.ink?.params, erode = plan?.erode?.params;
    for (const mesh of this.node.children) {
      const m = mesh.material, u = m.uniforms, look = mesh.userData.look;
      mesh.renderOrder = order; m.opacity = seen;
      if (look === 'bend') { const { power, scale, flow, size } = plan.bend.params; u.bendPower.value = power; u.bendScale.value = scale; u.bendFlow.value = flow; u.grow.value = size; continue; }
      mesh.visible = !plan?.bend || plan.bend.params.body > 0;   // what only bends the air is not drawn itself
      if (look !== 'halo' && mesh !== this.outline) m.blending = blending;
      if (look === 'shell') m.depthWrite = this.paint?.relief >= 0 && blending === THREE.NormalBlending;   // heaps of smoke cut into each other as solid bodies do
      u.hdr.value = Number(hdr);
      if (!look) continue;
      u.map.value = map; if (!rough && sheet && map && look === 'picture' && plan.sheet.params.take !== 'own') u.motion.value = motionFor(THREE, map, sheet); u.grain.value = erode?.grain ?? 2.4; u.soft.value = erode?.soft ?? 0.12; u.ink.value = mesh === this.outline ? ink.width * 2 : 0; u.shadeBy.value = ink?.shade ?? 0.3;
      const paint = look === 'halo' ? this.haze : this.paint;
      if (paint) for (const [name, [i, key]] of Object.entries(paint.values)) { const v = plan.paint[i].params[key]; u[name].value = typeof v === 'string' ? new THREE.Vector3(...this.#colour(v)) : v; }
      if (ink) u.inkColour.value.set(ink.color);
      u.grow.value = mesh === this.outline ? ink.width * 2 : look === 'halo' ? 1.6 + 5 * plan.glow.params.halo : 0;
    }
  }

  /** A crowd is counted by the video card. The processor follows only some of it: enough to know where the layer is and whether the pointer is on it. */
  #crowd(l, t, { seen, scale, wide, blending, facing, find, back, plan, middle }) {
    const right = [1 - 2 * (facing.y ** 2 + facing.z ** 2), 2 * (facing.x * facing.y + facing.w * facing.z), 2 * (facing.x * facing.z - facing.w * facing.y)];
    const above = [2 * (facing.x * facing.y - facing.w * facing.z), 1 - 2 * (facing.x ** 2 + facing.z ** 2), 2 * (facing.y * facing.z + facing.w * facing.x)];
    this.swarm.put(l, t, { seen, scale, across: this.look === 'picture' ? wide : 1, tall: this.solid && l.meshShape === 'droplet' ? 1.5 : 1, sorted: blending === this.THREE.NormalBlending, facing, above, right, back, source: middle, find, colour: hex => this.#colour(hex) });
    this.some = () => {   // counted when somebody asks
      let n = 0;
      for (let i = 0; i < this.many; i += Math.max(1, Math.floor(this.many / SOME))) { const p = particleAt(l, i, t, find); if (!p.alive) continue; p.shown = p.alpha * seen; p.wide = p.size * scale; this.list[n++] = p; }
      this.alive = n; this.some = null;
    };
  }

  /** A strip behind every particle along the way it has come: wide and bright at the head, nothing at the end. */
  #tails(l, t, { time, width }, back, find) {
    const g = this.tail.geometry, at = g.getAttribute('position').array, tone = g.getAttribute('tone').array, across = g.getAttribute('across').array, heat = g.getAttribute('heat').array, index = g.index.array;
    let v = 0, f = 0;
    for (let k = 0; k < this.alive; k += 1) {
      const p = this.list[k], way = wayBack(l, p.index, t, time, this.parts, find), points = way.length / 3, hot = p.glow || 0;
      for (let i = 0; i < points; i += 1) {
        const a = Math.max(0, i - 1) * 3, b = Math.min(points - 1, i + 1) * 3, left = 1 - i / (points - 1), half = p.wide * width * 0.5 * Math.sqrt(left);
        v = strip(at, tone, across, heat, v, way, i * 3, way[a] - way[b], way[a + 1] - way[b + 1], way[a + 2] - way[b + 2], back, half, p.colour, hot, p.shown * left * left);
        if (i) f = piece(index, f, v);
      }
    }
    sent(g, v, f);
  }

  /** A lightning from every particle: to a point, to the middle of the source or to the next particle; it is broken anew so many times a second. */
  #bolts(l, t, { to, x, y, z, jag, forks, width, rate }, back) {
    const g = this.bolt.geometry, at = g.getAttribute('position').array, tone = g.getAttribute('tone').array, across = g.getAttribute('across').array, heat = g.getAttribute('heat').array, index = g.index.array;
    const line = this.list.slice(0, this.alive).sort((a, b) => a.index - b.index), view = [back.x, back.y, back.z], source = sourceAt(l, t), middle = [source.x, source.y, source.z];
    let v = 0, f = 0; this.struck = [];
    for (let k = 0; k < line.length && k < BOLTS; k += 1) {
      const p = line[k], next = to === 'near' ? nearest(line, k) : line[(k + 1) % line.length], led = to === 'next' || to === 'near', grown = Math.min(1, p.bolt ?? 1);   // a spring goes past one: there are no points beyond the end
      if (grown <= 0.001 || (led && (!next || next === p))) continue;
      const end = led ? [next.x, next.y, next.z] : to === 'middle' ? middle : to === 'axis' ? [middle[0] + x, p.y + y, z] : [x, y, z]; this.struck.push(end);
      for (const { points, thick } of boltOf([p.x, p.y, p.z], end, { jag, forks: Math.round(forks), seed: p.index * 7.31 + Math.floor((t - l.start) * rate) * 1.77 + l.seed, back: view })) {
        const n = points.length / 3, shown = thick === 1 ? Math.max(1, Math.round((n - 1) * grown)) : grown >= 0.98 ? n - 1 : 0;
        for (let i = 0; i <= shown && shown; i += 1) {
          const a = Math.max(0, i - 1) * 3, b = Math.min(n - 1, i + 1) * 3, left = thick === 1 ? 1 : 1 - i / (n - 1);
          v = strip(at, tone, across, heat, v, points, i * 3, points[b] - points[a], points[b + 1] - points[a + 1], points[b + 2] - points[a + 2], back, width * 2.6 * thick * (0.35 + 0.65 * left), p.colour, p.glow || 0, p.shown * (thick === 1 ? 1 : 0.35 + 0.65 * left));
          if (i) f = piece(index, f, v);
        }
      }
    }
    sent(g, v, f);
  }

  /** Threads between particles that are near each other: the nearer, the brighter. */
  #webs({ reach, width, bright }, back) {
    const g = this.web.geometry, at = g.getAttribute('position').array, tone = g.getAttribute('tone').array, across = g.getAttribute('across').array, heat = g.getAttribute('heat').array, index = g.index.array, { list, alive } = this;
    const cells = new Map(), cell = p => [Math.floor(p.x / reach), Math.floor(p.y / reach), Math.floor(p.z / reach)], most = index.length / 6, ends = [0, 0, 0, 0, 0, 0], links = new Uint8Array(alive);
    let v = 0, f = 0;
    for (let i = 0; i < alive && f / 6 < most; i += 1) {
      const p = list[i], [cx, cy, cz] = cell(p);
      for (let x = -1; x < 2; x += 1) for (let y = -1; y < 2; y += 1) for (let z = -1; z < 2; z += 1) for (const j of cells.get(`${cx + x},${cy + y},${cz + z}`) || []) {
        const o = list[j], far = Math.hypot(p.x - o.x, p.y - o.y, p.z - o.z);
        if (far >= reach || links[i] >= LINKS || links[j] >= LINKS || f / 6 >= most) continue;
        links[i] += 1; links[j] += 1;
        ends[0] = p.x; ends[1] = p.y; ends[2] = p.z; ends[3] = o.x; ends[4] = o.y; ends[5] = o.z;
        const near = bright * (1 - (far / reach) ** 2), hot = ((p.glow || 0) + (o.glow || 0)) / 2;
        for (const [k, one] of [[0, p], [3, o]]) v = strip(at, tone, across, heat, v, ends, k, p.x - o.x, p.y - o.y, p.z - o.z, back, width / 2, one.colour, hot, Math.min(1, one.shown * 1.5) * near);
        f = piece(index, f, v);
      }
      const key = `${cx},${cy},${cz}`; if (cells.has(key)) cells.get(key).push(i); else cells.set(key, [i]);
    }
    sent(g, v, f);
  }

  #hit(mesh, ray, out) {
    if (mesh !== this.main) return;
    const { Vector3, Sphere } = this.THREE, ball = new Sphere(), point = new Vector3(), big = mesh.getWorldScale(new Vector3()).x;
    let best = null; this.some?.();
    for (let i = 0; i < this.alive; i += 1) {
      const p = this.list[i];
      ball.center.set(p.x, p.y, p.z).applyMatrix4(mesh.matrixWorld); ball.radius = p.wide * big / 2;
      if (!ray.ray.intersectSphere(ball, point)) continue;
      const distance = ray.ray.origin.distanceTo(point);
      if (!best || distance < best.distance) best = { distance, point: point.clone(), object: mesh };
    }
    if (best) out.push(best);
  }

  /** What the layer shines round itself at this moment, in its own numbers; null — it has no lamp or nothing of it is seen. */
  lamp(l, t, find, seen) {
    const plan = l.flow ? compileFlow(l.flow) : null; if (!plan?.lamp) return null;
    const list = [], { color, power, reach } = plan.lamp.params; let many = this.many;
    if (this.swarm) for (let i = 0, by = stepOf(many), asked = many; i < asked; i += by) { const p = particleAt(l, i, t, find); if (p.alive) { p.shown = p.alpha * seen; list.push(p); } many = Math.ceil(asked / by); }
    else list.push(...this.list.slice(0, this.alive));
    for (const p of list) p.lamp = lampAt(plan, p);
    const one = together(list, many, this.bolt ? this.struck : []); if (!one) return null;
    const colour = plan.dyes.reduce((now, [params]) => dyed(now, params, ['a', 'b', 'c', 'd'].map(k => this.#colour(params[k]))), this.#colour(color));
    return { ...one, colour, power: power * one.strength, reach };
  }
  /** Which of the lamps is its own; what gives light itself takes none. */
  lit(own, takes) { for (const { uniforms: u } of this.materials) if (u.lampOwn) u.lampOwn.value = takes ? own : -2; }

  /** The size of the largest particle that is seen now. */
  largest() { let most = 0; this.some?.(); for (let i = 0; i < this.alive; i += 1) if (this.list[i].shown > 0.02) most = Math.max(most, this.list[i].wide); return most; }

  /** Adds the place the particles take now to a box, as ``matrix`` shows it: a lightning is as long as the way to what it strikes. */
  around(matrix, box) {
    const big = matrix.getMaxScaleOnAxis(), v = this.axis; this.some?.();
    for (let i = 0; i < this.alive; i += 1) { const p = this.list[i], r = p.wide * big / 2; if (p.shown < 0.02) continue; v.set(p.x, p.y, p.z).applyMatrix4(matrix); box.min.min(v.addScalar(-r)); box.max.max(v.addScalar(2 * r)); }
    for (const end of this.bolt && this.alive ? this.struck || [] : []) box.expandByPoint(v.fromArray(end).applyMatrix4(matrix));
  }
}

/** The nearest of the others; null when that one is led here already, for two lines over each other are one. */
function nearest(list, k) {
  const closest = i => { let best = -1, least = Infinity; for (let j = 0; j < list.length; j += 1) { const d = j === i ? Infinity : (list[j].x - list[i].x) ** 2 + (list[j].y - list[i].y) ** 2 + (list[j].z - list[i].z) ** 2; if (d < least) { least = d; best = j; } } return best; };
  const j = closest(k);
  return j < 0 || (j < k && closest(j) === k) ? null : list[j];
}
/** How far beyond its place a particle is drawn, and where else its layer draws: what a camera is fitted to. */
export function beyond(l, p, scale = 1) {
  const plan = l.flow ? compileFlow(l.flow) : null, bolt = plan?.bolt?.params, half = p.size * scale * (1 + (p.always || 0)) * 0.5;
  return { half, lift: (plan?.sheet?.params.lift || 0) * p.size * scale, ends: bolt?.to === 'point' ? [{ x: bolt.x, y: bolt.y, z: bolt.z }] : [] };
}
const four = (THREE, a) => new THREE.Float32BufferAttribute(Array.from({ length: a.count }, (_, i) => [a.getX(i), a.getY(i), a.getZ(i), 1]).flat(), 4);
/** Two points of a strip, aside of its way and turned to the viewer. */
function strip(at, tone, across, heat, v, from, i, dx, dy, dz, back, half, colour, hot, alpha) {
  let x = dy * back.z - dz * back.y, y = dz * back.x - dx * back.z, z = dx * back.y - dy * back.x;
  const long = Math.hypot(x, y, z), k = long > 1e-9 ? half / long : 0;
  x *= k; y *= k; z *= k;
  for (const side of [1, -1]) {
    at[v * 3] = from[i] + x * side; at[v * 3 + 1] = from[i + 1] + y * side; at[v * 3 + 2] = from[i + 2] + z * side;
    tone[v * 4] = colour[0]; tone[v * 4 + 1] = colour[1]; tone[v * 4 + 2] = colour[2]; heat[v] = hot; tone[v * 4 + 3] = alpha; across[v] = side; v += 1;
  }
  return v;
}
function piece(index, f, v) { index.set([v - 4, v - 3, v - 2, v - 3, v - 1, v - 2], f); return f + 6; }
function sent(g, v, f) {
  for (const a of Object.values(g.attributes)) { a.clearUpdateRanges(); a.addUpdateRange(0, v * a.itemSize); a.needsUpdate = true; }
  g.index.clearUpdateRanges(); g.index.addUpdateRange(0, f); g.index.needsUpdate = true; g.setDrawRange(0, f);
}
