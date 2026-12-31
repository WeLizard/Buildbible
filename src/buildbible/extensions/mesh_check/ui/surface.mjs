// The model in the window as something that can be touched: its faces and edges, what lies under the cursor, and what is drawn over it — seams,
// the lines of the polygons, colours of faces, the faces of a remark. The model itself stays as it is.
//
// What is under a point is not searched for in the mesh: the faces are drawn once into a hidden picture, each by its number, and the number is read
// back. So a ring takes exactly the faces a person sees inside it, and a heavy model answers as fast as a light one.
import { meshGraph, seamsFromUV, seamCost } from './uv/seams.js';
import { diagonals, inwards } from './geometry.mjs';

/** A denser model is only looked at: its edges are not counted. */
export const MOST = 1_000_000;

// The colours are written to the screen as they are named, the same as on the picture of the unfolding.
// A line lies a little nearer to the eye than the model, by a measure of the model itself: a share of the depth would show through thin walls.
const LIFT = `uniform float uLift; vec4 lifted(vec3 p){ vec4 e = modelViewMatrix * vec4(p, 1.); e.xyz += projectionMatrix[3][3] > .5 ? vec3(0., 0., uLift) : -normalize(e.xyz) * uLift; return e; }
`;
const LINE_V = `${LIFT}attribute vec3 aA; attribute vec3 aB; attribute vec4 aColor; attribute vec2 aWay; uniform vec2 uSize; uniform float uWide; varying vec4 vColor; varying float vWay;
void main(){ vec4 a = projectionMatrix * lifted(aA), b = projectionMatrix * lifted(aB); vec2 d = (b.xy / b.w - a.xy / a.w) * uSize; float l = length(d); d = l > 1e-4 ? d / l : vec2(1., 0.);
  float w = uWide * aColor.a; vec2 o = (vec2(-d.y, d.x) * position.y + d * (position.x * 2. - 1.) * .5) * w; gl_Position = position.x > .5 ? b : a; gl_Position.xy += o / uSize * gl_Position.w; vColor = aColor; vWay = mix(aWay.x, aWay.y, position.x); }`;
const LINE_F = `uniform float uDash; varying vec4 vColor; varying float vWay; void main(){ if (vWay >= 0. && fract(vWay / uDash) > .58) discard; gl_FragColor = vec4(vColor.rgb, 1.);}`;
const NET_V = `${LIFT}void main(){ gl_Position = projectionMatrix * lifted(position); }`;
const NET_F = `uniform vec3 uColor; void main(){ gl_FragColor = vec4(uColor, .5);}`;
const TINT_V = `${LIFT}attribute vec3 aColor; varying vec3 vColor; varying vec3 vEye; void main(){ vColor = aColor; vec4 e = lifted(position); vEye = e.xyz; gl_Position = projectionMatrix * e; }`;
const TINT_F = `varying vec3 vColor; varying vec3 vEye; void main(){ vec3 n = normalize(cross(dFdx(vEye), dFdy(vEye))); float s = .5 + .5 * abs(n.z) + .1 * n.y; gl_FragColor = vec4(vColor * s, 1.);}`;
const MARK_V = `${LIFT}attribute float aMark; varying float vMark; void main(){ vMark = aMark; gl_Position = projectionMatrix * lifted(position); }`;
const MARK_F = `uniform vec3 uTones[6]; varying float vMark; void main(){ int i = int(vMark + .5); if (i < 1) discard; vec3 c = i == 1 ? uTones[1] : i == 2 ? uTones[2] : i == 3 ? uTones[3] : i == 4 ? uTones[4] : uTones[5]; gl_FragColor = vec4(c, .46);}`;
const PICK_V = 'attribute vec4 aId; varying vec4 vId; void main(){ vId = aId; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }';
const PICK_F = 'varying vec4 vId; void main(){ gl_FragColor = vId; }';
const DOT_V = `${LIFT}attribute vec4 aDot; uniform float uScale; varying vec3 vC; void main(){ vC = aDot.rgb; gl_Position = projectionMatrix * lifted(position); gl_PointSize = aDot.a * uScale; }`;
const DOT_F = `varying vec3 vC; void main(){ float r = length(gl_PointCoord - .5); if (r > .5) discard; gl_FragColor = vec4(r > .34 ? vec3(1.) : vC, 1.);}`;

/** How the faces of a remark or of a choice are coloured: chosen now, to be put right, waits for a look, done. */
export const TONES = { chosen: 1, fix: 2, check: 3, done: 4, turned: 5 };
const TONE_COLOURS = [[0, 0, 0], [.43, .83, .86], [.94, .7, .29], [.44, .62, 1], [.34, .83, .56], [1, .25, .2]];
/** The pictures of a material that lie by its unfolding: any of them tells which texture a face belongs to. */
const PICTURES = ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap', 'emissiveMap', 'alphaMap', 'bumpMap'];
const breathe = () => new Promise(ok => setTimeout(ok));

export class Surface {
  /** ``lib`` and ``stage`` are of the window (kit/model.mjs), ``gltf`` — its pictures begin at the upper corner. */
  constructor({ lib, stage }, { gltf = true, quads = null } = {}) {
    const T = lib.THREE;
    Object.assign(this, { T, stage, gltf, quads, parts: [], sheets: [], faces: 0, root: new T.Group(), size: new T.Vector2(), seen: null, key: '', span: 1 });
    this.line = { value: 0 }; this.tintLift = { value: 0 }; this.markLift = { value: 0 }; this.dash = { value: 1 };
    this.nets = []; this.tints = []; this.marks = [];
    this.pickScene = new T.Scene();
    this.pickMaterial = new T.ShaderMaterial({ vertexShader: PICK_V, fragmentShader: PICK_F, side: T.DoubleSide, blending: T.NoBlending });
    this.target = new T.WebGLRenderTarget(1, 1, { minFilter: T.NearestFilter, magFilter: T.NearestFilter, generateMipmaps: false });
    this.tintMaterial = new T.ShaderMaterial({ vertexShader: TINT_V, fragmentShader: TINT_F, side: T.DoubleSide, uniforms: { uLift: this.tintLift } });
    this.markMaterial = new T.ShaderMaterial({ vertexShader: MARK_V, fragmentShader: MARK_F, side: T.DoubleSide, transparent: true, depthWrite: false, uniforms: { uLift: this.markLift, uTones: { value: TONE_COLOURS.map(c => new T.Vector3(...c)) } } });
    this.netMaterial = new T.ShaderMaterial({ vertexShader: NET_V, fragmentShader: NET_F, transparent: true, depthWrite: false, uniforms: { uLift: this.markLift, uColor: { value: new T.Vector3(.62, .84, .88) } } });
    this.lines = { seams: this._lines(2.6, 7), own: this._lines(4.4, 8), live: this._lines(4.8, 9) };
    this.dots = new T.Points(new T.BufferGeometry(), new T.ShaderMaterial({ transparent: true, depthTest: false, uniforms: { uLift: this.line, uScale: { value: 1 } }, vertexShader: DOT_V, fragmentShader: DOT_F }));
    Object.assign(this.dots, { frustumCulled: false, renderOrder: 10, visible: false });
    this.root.add(this.dots);
    stage.slots[0].helpers.add(this.root);
  }

  _lines(wide, order) {
    const { T } = this, g = new T.InstancedBufferGeometry();
    g.setAttribute('position', new T.BufferAttribute(new Float32Array([0, -1, 0, 1, -1, 0, 1, 1, 0, 0, -1, 0, 1, 1, 0, 0, 1, 0]), 3)); g.instanceCount = 0;
    const m = new T.Mesh(g, new T.ShaderMaterial({ vertexShader: LINE_V, fragmentShader: LINE_F, side: T.DoubleSide, uniforms: { uSize: { value: this.size }, uWide: { value: wide }, uLift: this.line, uDash: this.dash } }));
    Object.assign(m, { frustumCulled: false, renderOrder: order, visible: false });
    this.root.add(m);
    return m;
  }

  /** The mesh is taken apart, piece by piece, so that the page stays alive. ``still()`` tells whether the model is still wanted. False — it is too dense. */
  async build(root, still = () => true) {
    const { T } = this, pieces = [];
    root.updateMatrixWorld(true);
    root.traverseVisible(o => {
      const count = o.isMesh && o.geometry?.attributes.position ? (o.geometry.index?.count ?? o.geometry.attributes.position.count) : 0;
      if (count < 3) return;
      for (let i = 0; i < (o.isInstancedMesh ? o.count : 1); i += 1) pieces.push({ mesh: o, place: o.isInstancedMesh ? instance(T, o, i) : o.matrixWorld, count });
    });
    const box = new T.Box3();
    if (pieces.reduce((n, p) => n + p.count / 3, 0) > MOST) return false;
    for (const { mesh, place } of pieces) {
      await breathe();
      if (!still()) return true;
      const part = this._part(mesh, place);
      if (!part) continue;
      part.first = this.faces; this.faces += part.G.nf; this.parts.push(part);
      box.expandByPoint(new T.Vector3(...part.low)).expandByPoint(new T.Vector3(...part.high));
      this._skins(part);
    }
    this.span = box.isEmpty() ? 1 : box.getSize(new T.Vector3()).length() || 1;
    this.line.value = this.span * .003; this.markLift.value = this.span * .0016; this.tintLift.value = this.span * .001;
    this.seen = null;
    return true;
  }

  _part(mesh, place) {
    const { T } = this, g = mesh.geometry, at = g.attributes.position, p = new T.Vector3(), poses = mesh.isSkinnedMesh || Boolean(mesh.morphTargetInfluences?.some(Boolean)), pos = new Float32Array(at.count * 3), low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity];
    if (mesh.isSkinnedMesh) mesh.skeleton.update();
    for (let i = 0; i < at.count; i += 1) {
      if (poses) mesh.getVertexPosition(i, p); else p.fromBufferAttribute(at, i);
      p.applyMatrix4(place).toArray(pos, i * 3);
      for (let k = 0; k < 3; k += 1) { const v = pos[i * 3 + k]; if (v < low[k]) low[k] = v; if (v > high[k]) high[k] = v; }
    }
    const count = Math.floor((g.index?.count ?? at.count) / 3) * 3, index = new Uint32Array(count), mirrored = place.determinant() < 0;
    for (let i = 0; i < count; i += 1) index[i] = g.index ? g.index.getX(i) : i;
    if (mirrored) for (let i = 0; i < count; i += 3) [index[i + 1], index[i + 2]] = [index[i + 2], index[i + 1]];   // a mirrored piece: its faces look the way they are seen
    let uv = null;
    if (g.attributes.uv) { uv = new Float32Array(at.count * 2); for (let i = 0; i < at.count; i += 1) { uv[i * 2] = g.attributes.uv.getX(i); uv[i * 2 + 1] = this.gltf ? g.attributes.uv.getY(i) : 1 - g.attributes.uv.getY(i); } }
    const G = meshGraph(pos, index), found = uv ? seamsFromUV(G, uv, index) : Uint8Array.from(G.hard), inner = diagonals(G, this.quads), hand = seamCost(G);
    for (let e = 0; e < G.ne; e += 1) if (inner[e]) hand[e] *= 3;   // a person cuts along the lines he sees, not across a quad
    const sheet = new Uint16Array(G.nf), many = Array.isArray(mesh.material);
    for (const b of many ? g.groups : [{ start: 0, count: Infinity, materialIndex: 0 }]) { const material = many ? mesh.material[b.materialIndex] : mesh.material; if (material) sheet.fill(this._sheet(material), b.start / 3, Math.min(G.nf, (b.start + b.count) / 3)); }
    return { name: nameOf(mesh), mesh, place: mesh.userData.place || null, mirrored, sheet, pos, index, uv, G, found, seam: found.slice(), hand, inner, ...inwards(G), low, high };
  }

  /** Faces that share a picture share one unfolding; materials without pictures have each its own. */
  _sheet(material) {
    const picture = PICTURES.map(k => material[k]).find(Boolean), key = picture?.source?.uuid || material.uuid, at = this.sheets.findIndex(s => s.key === key);
    return at >= 0 ? at : this.sheets.push({ key, name: material.name || '', get size() { const image = PICTURES.map(k => material[k]).find(t => t?.image?.width)?.image; return image ? Math.max(image.width, image.height) : 0; } }) - 1;
  }

  /** The faces apart from each other: only so each can have a number and a colour of its own. */
  _skins(part) {
    const { T } = this, { G, first } = part, n = G.nf * 3, at = new Float32Array(n * 3), id = new Uint8Array(n * 4);
    for (let c = 0; c < n; c += 1) {
      const v = G.F[c] * 3, number = first + Math.floor(c / 3) + 1;
      at[c * 3] = G.P[v]; at[c * 3 + 1] = G.P[v + 1]; at[c * 3 + 2] = G.P[v + 2];
      id[c * 4] = number & 255; id[c * 4 + 1] = number >> 8 & 255; id[c * 4 + 2] = number >> 16 & 255; id[c * 4 + 3] = 255;
    }
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.BufferAttribute(at, 3));
    g.setAttribute('aId', new T.BufferAttribute(id, 4, true));
    g.setAttribute('aColor', new T.BufferAttribute(new Uint8Array(n * 3), 3, true));
    g.setAttribute('aMark', new T.BufferAttribute(new Uint8Array(n), 1));
    part.skin = g;
    const mesh = (material, order) => Object.assign(new T.Mesh(g, material), { frustumCulled: false, renderOrder: order, visible: false }), pick = mesh(this.pickMaterial, 0), tint = mesh(this.tintMaterial, 1), mark = mesh(this.markMaterial, 5);
    pick.visible = true; this.pickScene.add(pick); this.root.add(tint, mark); this.tints.push(tint); this.marks.push(mark);
  }

  // ---- what is under the cursor ----
  /** The hidden picture is as large as the window in its own pixels; drawn anew only when the camera has moved. */
  _look() {
    const { stage, target } = this, { camera, renderer: r } = stage, w = stage.host.clientWidth, h = stage.host.clientHeight;
    camera.updateMatrixWorld();
    const key = `${w} ${h} ${camera.matrixWorld.elements.join()} ${camera.projectionMatrix.elements.join()}`;
    if (this.seen && key === this.key) return this.seen;
    if (!w || !h) return null;
    const back = [r.getRenderTarget(), r.getClearColor(new this.T.Color()), r.getClearAlpha(), r.getScissorTest(), r.autoClear];
    target.setSize(w, h); r.setRenderTarget(target); r.setScissorTest(false); r.setClearColor(0, 0); r.autoClear = true;
    r.render(this.pickScene, camera);
    const seen = new Uint8Array(w * h * 4);
    r.readRenderTargetPixels(target, 0, 0, w, h, seen);
    r.setRenderTarget(back[0]); r.setClearColor(back[1], back[2]); r.setScissorTest(back[3]); r.autoClear = back[4];
    Object.assign(this, { key, seen: { w, h, id: new Uint32Array(seen.buffer) } });
    return this.seen;
  }
  _number(x, y) {
    const { w, h, id } = this.seen;
    return x < 0 || y < 0 || x >= w || y >= h ? 0 : id[(h - 1 - y) * w + x] & 0xffffff;
  }
  _face(number) {
    const n = number - 1, part = this.parts.findLast(p => p.first <= n);
    return { part, face: n - part.first };
  }
  /** The face under a point of the window — ``x`` and ``y`` in its pixels — with the place on it; ``near`` — how far from the point it may be. */
  pick(x, y, near = 5) {
    if (!this.parts.length || !this._look()) return null;
    const [cx, cy] = [Math.round(x), Math.round(y)];
    let number = this._number(cx, cy), far = Infinity, at = [x, y];
    if (!number) for (let j = -near; j <= near; j += 1) for (let i = -near; i <= near; i += 1) { const d = i * i + j * j, n = d < far && d <= near * near ? this._number(cx + i, cy + j) : 0; if (n) { number = n; far = d; at = [cx + i, cy + j]; } }
    if (!number) return null;
    const hit = this._face(number), { G } = hit.part;
    return { ...hit, at: this._onto(G, hit.face, at[0], at[1]), normal: [0, 1, 2].map(k => G.N[hit.face * 3 + k]) };
  }
  /** Where the look through a point of the window meets the plane of a face, never outside the face. */
  _onto(G, f, x, y) {
    const { T, stage } = this, { w, h } = this.seen, ray = new T.Raycaster(), tri = new T.Triangle(...[0, 1, 2].map(k => new T.Vector3().fromArray(G.P, G.F[f * 3 + k] * 3))), out = new T.Vector3();
    ray.setFromCamera(new T.Vector2(x / w * 2 - 1, 1 - y / h * 2), stage.camera);
    const met = ray.ray.intersectPlane(tri.getPlane(new T.Plane()), out) || tri.getMidpoint(out);
    return tri.closestPointToPoint(met, new T.Vector3()).toArray();
  }
  /** The faces seen inside an outline of the window: ``Map(part → Set of faces)``. */
  within(points) {
    const out = new Map();
    if (points.length < 3 || !this._look()) return out;
    const { w, h } = this.seen, xs = points.map(p => p[0]), ys = points.map(p => p[1]), numbers = new Set();
    for (let y = Math.max(0, Math.floor(Math.min(...ys))); y <= Math.min(h - 1, Math.ceil(Math.max(...ys))); y += 1) {
      const cuts = [];
      points.forEach((a, i) => { const b = points[(i + 1) % points.length]; if (a[1] > y !== b[1] > y) cuts.push(a[0] + (y - a[1]) / (b[1] - a[1]) * (b[0] - a[0])); });
      cuts.sort((a, b) => a - b);
      for (let i = 0; i + 1 < cuts.length; i += 2) for (let x = Math.max(0, Math.ceil(cuts[i])); x <= Math.min(w - 1, cuts[i + 1]); x += 1) { const n = this._number(x, y); if (n) numbers.add(n); }
    }
    return this._sorted(numbers, out);
  }
  /** The faces under a round brush. */
  under(x, y, radius) {
    const numbers = new Set();
    if (!this._look()) return new Map();
    for (let j = -radius; j <= radius; j += 1) for (let i = -radius; i <= radius; i += 1) if (i * i + j * j <= radius * radius) { const n = this._number(Math.round(x + i), Math.round(y + j)); if (n) numbers.add(n); }
    return this._sorted(numbers, new Map());
  }
  _sorted(numbers, out) {
    for (const n of numbers) { const { part, face } = this._face(n); if (!out.has(part)) out.set(part, new Set()); out.get(part).add(face); }
    return out;
  }
  /** A point of the model in the pixels of the window, and whether it is before the camera. */
  screen(p) {
    const v = (this._v ||= new this.T.Vector3()).fromArray(p).project(this.stage.camera), w = this.stage.host.clientWidth, h = this.stage.host.clientHeight;
    return { x: (v.x + 1) / 2 * w, y: (1 - v.y) / 2 * h, before: v.z < 1 };
  }
  /** Is a place on the surface seen, or does something stand before it? */
  open(p) {
    const s = this.screen(p);
    if (!s.before || !this._look()) return false;
    const hit = this.pick(s.x, s.y, 3), eye = this.stage.camera.position, far = q => Math.hypot(q[0] - eye.x, q[1] - eye.y, q[2] - eye.z);
    return !hit || far(hit.at) > far(p) - this.span * .012;
  }
  /** How large a pixel of the window is at a point of the model. */
  pixel(p) {
    const { camera, host } = this.stage;
    return 2 * camera.position.distanceTo((this._v ||= new this.T.Vector3()).fromArray(p)) * Math.tan(camera.fov * Math.PI / 360) / (host.clientHeight || 1);
  }

  // ---- what is drawn over it ----
  /** ``rows`` — ``[part, edge, colour, width, way]``: ``way`` — where along its line the edge begins; a line that knows it is dashed. */
  draw(name, rows) {
    const { T } = this, mesh = this.lines[name], n = rows.length, a = new Float32Array(n * 3), b = new Float32Array(n * 3), c = new Float32Array(n * 4), w = new Float32Array(n * 2), g = mesh.geometry;
    rows.forEach(([part, e, colour, wide = 1, way = null, back = false], i) => {
      const { P, ev, len } = part.G, [from, to] = back ? [ev[e * 2 + 1], ev[e * 2]] : [ev[e * 2], ev[e * 2 + 1]];
      for (let k = 0; k < 3; k += 1) { a[i * 3 + k] = P[from * 3 + k]; b[i * 3 + k] = P[to * 3 + k]; c[i * 4 + k] = colour[k]; }
      c[i * 4 + 3] = wide; w[i * 2] = way === null ? -1 : way; w[i * 2 + 1] = way === null ? -1 : way + len[e];
    });
    g.dispose();
    for (const [key, data, size] of [['aA', a, 3], ['aB', b, 3], ['aColor', c, 4], ['aWay', w, 2]]) g.setAttribute(key, new T.InstancedBufferAttribute(data, size));
    g.instanceCount = n; g._maxInstanceCount = n; mesh.visible = n > 0;
  }
  /** ``points`` — ``[place, colour, size]``. */
  point(points) {
    const { T, dots } = this;
    dots.geometry.dispose();
    dots.geometry.setAttribute('position', new T.BufferAttribute(new Float32Array(points.flatMap(p => p[0])), 3));
    dots.geometry.setAttribute('aDot', new T.BufferAttribute(new Float32Array(points.flatMap(p => [...p[1], p[2]])), 4));
    dots.visible = points.length > 0;
  }
  /** The lines of the polygons, quads as quads. */
  net(on) {
    const { T } = this;
    if (on && !this.nets.length) for (const { G, inner } of this.parts) {
      const at = [];
      for (let e = 0; e < G.ne; e += 1) if (!inner[e]) for (const v of [G.ev[e * 2], G.ev[e * 2 + 1]]) at.push(G.P[v * 3], G.P[v * 3 + 1], G.P[v * 3 + 2]);
      const g = new T.BufferGeometry();
      g.setAttribute('position', new T.BufferAttribute(new Float32Array(at), 3));
      const m = Object.assign(new T.LineSegments(g, this.netMaterial), { frustumCulled: false, renderOrder: 4 });
      this.nets.push(m); this.root.add(m);
    }
    for (const m of this.nets) m.visible = on;
  }
  /** Every face in a colour of its own, ``colours`` — by part, three shares of one for a face; null — the materials again. */
  tint(colours) {
    this.parts.forEach((part, i) => {
      this.tints[i].visible = Boolean(colours);
      if (!colours) return;
      const { array } = part.skin.attributes.aColor, own = colours[i];
      for (let f = 0; f < part.G.nf; f += 1) for (let k = 0; k < 3; k += 1) for (let c = 0; c < 3; c += 1) array[(f * 3 + c) * 3 + k] = Math.round(Math.min(1, Math.max(0, own[f * 3 + k])) * 255);
      part.skin.attributes.aColor.needsUpdate = true;
    });
  }
  /** The faces of remarks and of the present choice: ``[[Map(part → faces), tone]]``, the later over the earlier. */
  mark(list) {
    this.parts.forEach((part, i) => {
      const { array } = part.skin.attributes.aMark;
      let any = false;
      array.fill(0);
      for (const [where, tone] of list) for (const f of where.get(part) || []) { array.fill(tone, f * 3, f * 3 + 3); any = true; }
      part.skin.attributes.aMark.needsUpdate = true; this.marks[i].visible = any;
    });
  }
  /** Before every picture of the window: a line keeps its width in pixels, a dash its length. */
  frame() {
    const { stage } = this, r = stage.renderer;
    this.size.set(stage.host.clientWidth || 1, stage.host.clientHeight || 1);
    this.dots.material.uniforms.uScale.value = r.getPixelRatio();
    this.dash.value = this.pixel(stage.controls.target.toArray()) * 15;
  }

  dispose() {
    this.root.removeFromParent();
    for (const m of Object.values(this.lines)) { m.geometry.dispose(); m.material.dispose(); }
    for (const m of this.nets) m.geometry.dispose();
    for (const p of this.parts) p.skin?.dispose();
    this.dots.geometry.dispose(); this.dots.material.dispose(); this.target.dispose();
    for (const m of [this.pickMaterial, this.tintMaterial, this.markMaterial, this.netMaterial]) m.dispose();
    this.parts = []; this.seen = null;
  }
}

/** The mesh as its author calls it: a name the loader has made up is no name. */
function nameOf(mesh) { return mesh.name || mesh.parent?.name || ''; }
function instance(T, mesh, i) { const m = new T.Matrix4(); mesh.getMatrixAt(i, m); return m.premultiply(mesh.matrixWorld); }
