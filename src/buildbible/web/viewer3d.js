// The 3D part of the common viewer (U1.4), shared with the legacy «3D Инспектор».
// One renderer, one camera and one orbit control for one or two models: in a comparison the
// canvas is split in two halves that are drawn with the same camera, so turning one turns both.
// Models stay in their own metres and at their own origin: the grid shows the floor, the origin
// and the scale, which is what has to be right before a model goes to another program.
import * as THREE from './vendor/three/three.module.js';
import { OrbitControls } from './vendor/three/controls/OrbitControls.js';
import { TransformControls } from './vendor/three/controls/TransformControls.js';
import { GLTFLoader } from './vendor/three/loaders/GLTFLoader.js';
import { FBXLoader } from './vendor/three/loaders/FBXLoader.js';
import { unzlibSync } from './vendor/three/libs/fflate.module.js';
import { readAxes, readBindPose, upright } from './fbx-rest.js';
import { Backdrop, FloorLines, LIGHTS, StudioLight, lightOf } from './studio-light.js';
import { Looks } from './kit/looks.mjs';

export { THREE, OrbitControls, TransformControls, LIGHTS }; // tools that build clips or cameras of their own use the same copy

const INK_BG = 0x111a21;      // --ink-bg
const LINE = 0x354954;        // --line
const LINE_SOFT = 0x1b3043;
const PAPER = 0xe8eff3;       // --paper
const SIGNAL = 0xf0b24a;      // --signal

// ---- shared with the legacy inspector -----------------------------------------------------------
const materials = {};
/** One shared material per look: clay, wire, normals. Never disposed; reused by every model. */
export function shadingMaterial(mode) {
  if (!materials[mode]) {
    if (mode === 'clay') materials[mode] = new THREE.MeshStandardMaterial({ color: 0xc9c6bf, roughness: 0.62, metalness: 0.02 });
    else if (mode === 'wire') materials[mode] = new THREE.MeshBasicMaterial({ color: PAPER, wireframe: true });
    else if (mode === 'overlay') {
      materials[mode] = new THREE.MeshBasicMaterial({ color: 0x6fd3dc, wireframe: true, transparent: true, opacity: 0.55,
        depthFunc: THREE.LessEqualDepth });
    } else if (mode === 'normals') materials[mode] = new THREE.MeshNormalMaterial();
  }
  return materials[mode] || null;
}

export function disposeHierarchy(node) {
  const shared = new Set(Object.values(materials));
  node.traverse(child => {
    if (!child.isMesh && !child.isLine && !child.isPoints) return;
    if (child.geometry) child.geometry.dispose();
    const list = Array.isArray(child.material) ? child.material : [child.material];
    list.forEach(m => {
      if (!m || shared.has(m)) return;
      Object.values(m).forEach(v => { if (v && v.isTexture) v.dispose(); });
      m.dispose();
    });
  });
}

// ---- loading ------------------------------------------------------------------------------------
// Minimal OBJ reader: positions, normals, texture coordinates, polygons as fans. Materials are not read.
export function parseObj(text) {
  const v = [], vn = [], vt = [];
  const pos = [], nrm = [], uv = [];
  let hasN = true, hasT = true;
  const at = (list, idx, n) => {
    const i = parseInt(idx, 10);
    return i < 0 ? list.length / n + i : i - 1;
  };
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    if (line.startsWith('v ')) { const p = line.split(/\s+/); v.push(+p[1], +p[2], +p[3]); }
    else if (line.startsWith('vn ')) { const p = line.split(/\s+/); vn.push(+p[1], +p[2], +p[3]); }
    else if (line.startsWith('vt ')) { const p = line.split(/\s+/); vt.push(+p[1], +(p[2] || 0)); }
    else if (line.startsWith('f ')) {
      const corners = line.split(/\s+/).slice(1).map(c => c.split('/'));
      for (let k = 1; k + 1 < corners.length; k++) {
        for (const c of [corners[0], corners[k], corners[k + 1]]) {
          const vi = at(v, c[0], 3);
          pos.push(v[vi * 3], v[vi * 3 + 1], v[vi * 3 + 2]);
          if (c[1]) { const ti = at(vt, c[1], 2); uv.push(vt[ti * 2], vt[ti * 2 + 1]); } else hasT = false;
          if (c[2]) { const ni = at(vn, c[2], 3); nrm.push(vn[ni * 3], vn[ni * 3 + 1], vn[ni * 3 + 2]); } else hasN = false;
        }
      }
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  if (hasT && uv.length) geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  if (hasN && nrm.length) geometry.setAttribute('normal', new THREE.Float32BufferAttribute(nrm, 3));
  else geometry.computeVertexNormals();
  const group = new THREE.Group();
  group.add(new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color: 0xb8b4ac, roughness: 0.7 })));
  return group;
}

/** A texture that names a set of texture coordinates the mesh does not have (the renderer reads four sets;
 *  a model may map a texture to its fifth or eighth) would stop the whole material from compiling and the
 *  mesh from being drawn: such a texture reads the first set instead. */
export function usableUvs(root) {
  root.traverse(o => {
    if (!o.isMesh || !o.geometry) return;
    (Array.isArray(o.material) ? o.material : [o.material]).forEach(m => {
      if (!m) return;
      Object.values(m).forEach(t => {
        if (t && t.isTexture && t.channel && !o.geometry.getAttribute(`uv${t.channel}`)) t.channel = 0;
      });
    });
  });
}

/** A mesh saved without normals is lit by its own material (the loader makes that one flat), but clay has nothing to be lit by
 *  and comes out black: the normals are worked out from the triangles. */
export function litMeshes(root) {
  root.traverse(o => { if (o.isMesh && o.geometry?.getAttribute('position') && !o.geometry.getAttribute('normal')) o.geometry.computeVertexNormals(); });
}

/** FBXLoader makes a copy of every bone for every skinned mesh and hangs the copies one inside another. A figure of
 *  ten parts then has ten skeletons, and turning one bone by hand is not enough. One bone is left for all parts. */
export function singleBones(root) {
  const spare = new Set();
  const outer = bone => { while (bone.parent?.isBone && bone.parent.ID !== undefined && bone.parent.ID === bone.ID) { spare.add(bone); bone = bone.parent; } return bone; };
  root.traverse(o => { if (o.isSkinnedMesh) o.skeleton.bones = o.skeleton.bones.map(b => (b ? outer(b) : b)); });
  spare.forEach(bone => {
    const keep = outer(bone);
    [...bone.children].forEach(child => { if (!spare.has(child)) keep.add(child); });
  });
  spare.forEach(bone => bone.removeFromParent());
}

/** FBX describes surfaces the old way, without the light of the room: such a figure is darker than the same one in
 *  GLB. Its materials become the common ones, with the same textures. */
export function commonMaterials(root) {
  const made = new Map();
  const same = m => {
    if (!m || !(m.isMeshPhongMaterial || m.isMeshLambertMaterial)) return m;
    if (!made.has(m)) {
      const { name, color, map, normalMap, normalScale, alphaMap, aoMap, emissive, emissiveMap, emissiveIntensity, opacity, transparent, side, vertexColors } = m;
      // the picture of an FBX stands instead of the plain colour, as other programs read it; both together come out darker
      const n = new THREE.MeshStandardMaterial({ name, color: map ? 0xffffff : color, map, normalMap, alphaMap, aoMap, emissive, emissiveMap, emissiveIntensity, opacity, transparent, side, vertexColors, roughness: 0.75, metalness: 0 });
      if (normalScale) n.normalScale.copy(normalScale);
      made.set(m, n);
    }
    return made.get(m);
  };
  root.traverse(o => { if (o.isMesh) o.material = Array.isArray(o.material) ? o.material.map(same) : same(o.material); });
  made.forEach((_, old) => old.dispose());
}

const CLAY = 0x8b929a;
const PICTURES = ['map', 'normalMap', 'bumpMap', 'alphaMap', 'aoMap', 'lightMap', 'emissiveMap', 'roughnessMap', 'metalnessMap', 'specularMap', 'displacementMap'];
/** A picture is put on when it has come, and never if there is no such file: an empty one would be drawn as black, and
 *  as a map of normals it would turn the light of the whole surface inside out. Until then the figure is plain clay: the
 *  colour under a picture is usually white, and a white figure looks broken. */
export async function whenPicturesCome(root, waits) {
  const late = [], seen = new Set(), clay = [];
  root.traverse(o => [].concat(o.material || []).forEach(m => {
    if (seen.has(m)) return;
    seen.add(m);
    for (const slot of PICTURES) if (m[slot]?.isTexture && !m[slot].image) { late.push([m, slot, m[slot]]); m[slot] = null; if (slot === 'map' && m.color) { clay.push([m, m.color.clone()]); m.color.set(CLAY); } }
  }));
  await waits;
  for (const [m, own] of clay) m.color.copy(own);
  for (const [m, slot, picture] of late) if (picture.image) { m[slot] = picture; m.needsUpdate = true; }
}

/** Every mesh of a glTF knows which piece of its file it is: ``userData.place`` = [mesh, primitive]. It is written while the file is read, so the copies the file
 *  itself makes — a mesh of several nodes, one laid out many times — know it too. */
const placed = parser => ({ name: 'BB_place', async loadMesh(i) {
  const got = await parser.loadMesh(i);
  (got.isGroup ? got.children : [got]).forEach((mesh, p) => { mesh.userData.place = [i, p]; });
  return got;
} });

/** Load a model. ``url`` is the file; ``resource(rel)`` gives the URL of a file next to it. ``ready`` of the answer: its
 *  pictures have come as well (or will not come). */
export async function loadModel(url, ext, resource, bytes = null) {
  const manager = new THREE.LoadingManager();
  let waits = null, came = null;
  manager.onStart = () => { waits ||= new Promise(ok => { came = ok; }); };
  manager.onLoad = () => came?.();
  // Relative references (textures, .bin) come back as "bbres:<path>" and go through the checked file route.
  manager.setURLModifier(u => (u.startsWith('bbres:') ? resource(u.slice(6)) : u));
  if (ext === '.glb' || ext === '.gltf') {
    const loader = new GLTFLoader(manager).setResourcePath('bbres:').register(placed);
    const gltf = bytes ? await loader.parseAsync(bytes, 'bbres:') : await loader.loadAsync(url);
    const root = gltf.scene || gltf.scenes[0];
    // Node names are optional and need not be unique. A multi-primitive mesh has
    // the association on its group. Preserve it for tools writing back to this file.
    root.traverse(o => {
      if (!o.isMesh) return;
      const refs = gltf.parser.associations;
      // Slot numbers in the file are independent of mesh traversal order.
      for (const mat of [o.material].flat()) {
        const index = refs.get(mat)?.materials;
        if (Number.isInteger(index)) mat.userData.glbMaterialIndex = index;
      }
      o.userData.glbNodeIndex = refs.get(o)?.nodes ?? refs.get(o.parent)?.nodes;
      if (o.morphTargetInfluences) o.userData.glbRestWeights = o.morphTargetInfluences.slice();
    });
    usableUvs(root);
    litMeshes(root);
    return { root, clips: gltf.animations || [], ready: whenPicturesCome(root, waits) };
  }
  if (ext === '.fbx') {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`файл не прочитан (${res.status})`);
    const data = await res.arrayBuffer(), group = new FBXLoader(manager).setResourcePath('bbres:').parse(data, '');
    singleBones(group);
    commonMaterials(group);
    const rest = readBindPose(data, unzlibSync);
    const way = upright(readAxes(data)), turn = way && new THREE.Matrix4().fromArray(way);
    group.traverse(o => { if (rest.has(o.ID)) o.userData.restWorld = way ? turn.clone().multiply(new THREE.Matrix4().fromArray(rest.get(o.ID))).toArray() : rest.get(o.ID); });
    let root = group;
    if (way) {  // the figure stands in a holder: its own top node may be moved by the clip, and the window may move the root
      const holder = new THREE.Group();
      turn.decompose(holder.position, holder.quaternion, holder.scale);
      holder.add(group);
      root = new THREE.Group();
      root.name = 'file';
      root.userData.way = { turn: holder.quaternion.toArray(), scale: holder.scale.x };
      root.add(holder);
      root.updateMatrixWorld(true);
    }
    return { root, clips: group.animations || [], ready: whenPicturesCome(root, waits) };
  }
  if (ext === '.obj') {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`файл не прочитан (${res.status})`);
    return { root: parseObj(await res.text()), clips: [] };
  }
  throw new Error('этот вид 3D-файла окно не открывает');
}

// A small lit room turned into an environment map, so materials (metal especially) read as they will.
export function roomEnvironment(renderer) {
  const room = new THREE.Scene();
  const box = new THREE.Mesh(new THREE.BoxGeometry(10, 6, 10), new THREE.MeshBasicMaterial({ color: 0x33414d, side: THREE.BackSide }));
  box.position.y = 2;
  room.add(box);
  const panel = (w, h, x, y, z, ry, k) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(k, k, k), side: THREE.DoubleSide }));
    m.position.set(x, y, z);
    m.rotation.y = ry;
    room.add(m);
  };
  panel(4, 2, 0, 4.8, -4.9, 0, 6);
  panel(3, 2, -4.9, 2.5, 0, Math.PI / 2, 3);
  panel(3, 2, 4.9, 2.0, 1, -Math.PI / 2, 2);
  const top = new THREE.Mesh(new THREE.PlaneGeometry(6, 6), new THREE.MeshBasicMaterial({ color: new THREE.Color(2.5, 2.5, 2.5) }));
  top.rotation.x = Math.PI / 2;
  top.position.y = 4.95;
  room.add(top);
  const pmrem = new THREE.PMREMGenerator(renderer);
  const texture = pmrem.fromScene(room, 0.04).texture;
  pmrem.dispose();
  disposeHierarchy(room);
  return texture;
}

// A round grid step (1, 2 or 5 times a power of ten) near the given length.
function niceStep(length) {
  const p = Math.pow(10, Math.floor(Math.log10(Math.max(length, 1e-6))));
  const m = length / p;
  return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * p;
}

/** Where a model looks over the floor: the way the toes of its skeleton point; +Z, the glTF front, when it has none. */
export function frontOf(root) {
  const to = new THREE.Vector3(), a = new THREE.Vector3(), b = new THREE.Vector3();
  root?.updateMatrixWorld(true);
  root?.traverse(o => {
    if (!/toe|(^|[_.:-])ball/i.test(o.userData?.name || o.name) || !/foot|ankle/i.test(o.parent?.userData?.name || o.parent?.name || '')) return;
    to.add(o.getWorldPosition(a).sub(o.parent.getWorldPosition(b)));
  });
  to.y = 0;
  return to.length() > 1e-4 ? to.normalize() : to.set(0, 0, 1);
}

/** The joint the head turns on, by the name of the bone; null when the skeleton has none. */
export function headOf(root) {
  let found = null;
  root?.traverse(o => { if (!found && o.isBone && /(^|[\s_.:|-])head([\s_.:|-]|\d|$)/i.test(o.userData?.name || o.name)) found = o; });
  return found && found.getWorldPosition(new THREE.Vector3());
}

/** How high the neck of a figure without a skeleton is: a clear narrowing over the place where the arms go apart, or that place itself
 *  when hair, ears or a collar hide it. ``widths`` — how wide the figure is in equal slices, from the top down; the answer is a share
 *  of the height from the top, 0 when there is no neck to see. (``throat`` of extensions/character/body.py sees the outline itself.) */
export function neckAt(widths) {
  const n = widths.length, first = Math.floor(n * .07), last = Math.floor(n * .6), most = Math.max(...widths.slice(0, last));
  const middle = list => { const s = [...list].sort((a, b) => a - b); return (s[(s.length - 1) >> 1] + s[s.length >> 1]) / 2; };
  let arms = widths.findIndex((w, i) => i >= first && i < last && w > most * .6 && w > middle(widths.slice(first >> 1, i)) * 1.4);
  if (arms < 0) arms = last;
  let best = 0, neck = 0;
  for (let i = first; i < arms; i += 1) {
    const clear = widths[i] ? Math.min(Math.max(...widths.slice(0, i)), Math.max(...widths.slice(i, i + Math.max(2, Math.floor(n * .2))))) / widths[i] : 0;
    if (clear > best) { best = clear; neck = i; }
  }
  return best > 1.38 ? (neck + .5) / n : arms < last ? arms / n : 0;
}

/** The widths for ``neckAt``: the points of the model in 50 slices, measured along ``across``. */
function slicesOf(root, box, across) {
  const from = Array(50).fill(Infinity), to = Array(50).fill(-Infinity), at = new THREE.Vector3(), tall = box.max.y - box.min.y;
  root.updateWorldMatrix(true, true);
  root.traverse(o => {
    const dots = o.isMesh && o.geometry?.attributes.position;
    if (!dots) return;
    for (let i = 0, step = Math.max(1, Math.floor(dots.count / 30000)); i < dots.count; i += step) {
      at.fromBufferAttribute(dots, i).applyMatrix4(o.matrixWorld);
      const k = Math.min(49, Math.max(0, Math.floor((box.max.y - at.y) / tall * 50))), x = at.dot(across);
      if (x < from[k]) from[k] = x;
      if (x > to[k]) to[k] = x;
    }
  });
  return from.map((a, k) => Math.max(0, to[k] - a));
}

export function cellLabel(m) {
  if (m >= 1) return `${+m.toFixed(2)} м`;
  if (m >= 0.01) return `${+(m * 100).toFixed(1)} см`;
  return `${+(m * 1000).toFixed(1)} мм`;
}

// ---- the wheel ----------------------------------------------------------------------------------
/** Whether a wheel over ``node`` has something to scroll: the page itself or a part of it the node lies in. */
export function scrollsUnder(node) {
  const root = document.scrollingElement || document.documentElement, how = at => getComputedStyle(at).overflowY;
  for (let at = node; at; at = at.parentElement) {
    if (at.scrollHeight - at.clientHeight < 2 || (at === document.body && at !== root)) continue;
    if (at === root ? ![document.documentElement, document.body].some(x => ['hidden', 'clip'].includes(how(x))) : ['auto', 'scroll'].includes(how(at))) return true;
  }
  return false;
}

let wheelKnown = false;  // he has taken a model by a press once: nothing more to explain on this page
/** Over a page that scrolls the wheel moves the page, not the camera, or nobody would get past a model as wide as the window.
 *  Once the person has pressed on the model the wheel is the camera's, until the pointer leaves it; with Ctrl it always is.
 *  Answers with what takes this off again. */
export function wheelForThePage(host) {
  const off = new AbortController(), on = (what, go, how = {}) => host.addEventListener(what, go, { signal: off.signal, ...how });
  let taken = false, hint = null, later = 0;
  const hush = () => { clearTimeout(later); hint?.remove(); hint = null; };
  on('pointerdown', () => { taken = wheelKnown = true; hush(); }, { capture: true });
  on('pointerleave', () => { taken = false; });
  on('wheel', ev => {
    if (taken || ev.ctrlKey || !scrollsUnder(host)) return;
    ev.stopPropagation();   // the controls hear nothing, the browser scrolls by itself
    if (wheelKnown) return;
    if (!hint) {
      if (getComputedStyle(host).position === 'static') host.style.position = 'relative';
      hint = Object.assign(document.createElement('div'), { className: 'vw-wheel-hint', textContent: 'Нажмите на модель, и колесо будет её приближать' });
      hint.style.cssText = 'position:absolute;left:50%;bottom:12px;transform:translateX(-50%);max-width:calc(100% - 24px);padding:6px 12px;border-radius:8px;background:rgba(8,14,18,.86);color:#e8e6df;font-size:.87rem;text-align:center;pointer-events:none';
      host.append(hint);
    }
    clearTimeout(later); later = setTimeout(hush, 1600);
  }, { capture: true, passive: true });
  return () => { off.abort(); hush(); };
}

// Milliseconds: how long a window draws every frame after a move of the hand and after a movement of its own, and how seldom at the least.
const LIVELY = 400, MOVING = 150, SLOW = 250;

// ---- the stage ----------------------------------------------------------------------------------
export class Stage3D {
  constructor(host) {
    this.host = host;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.0;
    this.renderer.setClearColor(INK_BG, 1);
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFShadowMap;
    this.renderer.shadowMap.autoUpdate = false;  // once a frame, however many views look at the figure
    this.renderer.domElement.className = 'vw-canvas';
    host.appendChild(this.renderer.domElement);
    this.camera = new THREE.PerspectiveCamera(40, 1, 0.01, 1000);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.09;
    this.controls.autoRotateSpeed = 2.0;
    this.controls.addEventListener('start', () => { if (this.onUserTurn) this.onUserTurn(); });
    this.freeWheel = wheelForThePage(host);
    this.environment = roomEnvironment(this.renderer);
    this.backdrop = new Backdrop(THREE);
    this.light = 'plain';
    this.lightTurn = 0;   // the owner turns the lamps round the figure, radians
    this.figureFront = 0; // which way the figure looks from +Z: the tool that knows its skeleton says it
    this.slots = [this.makeSlot(), this.makeSlot()];
    this.compare = false;
    this.shading = 'pbr';
    this.overlay = false;
    this.skeleton = false;
    this.playing = true;
    this.near = 1;        // below one the camera stands closer when a model is shown: for a small window of a page
    // A tool that poses the model itself (the animation bench) sets the pose here, right before every frame.
    this.beforeDraw = null;
    // Several looks at one model: [{ camera, el, prepare? }], each drawn where its element lies over the canvas.
    this.views = null;
    this.clip = null;
    this.clock = new THREE.Clock();
    this.resize = new ResizeObserver(() => this.fit());
    this.resize.observe(host);
    this.fit();
    // The picture stays on the canvas, so a window where nothing moves does not draw it sixty times a second: that only heats the computer. What changes
    // it is seen by `Looks`, a hand on the mouse or the keys means that something is about to change, and what neither tells comes with the next slow frame.
    const wiped = this.renderer.setSize.bind(this.renderer), hand = new AbortController(), busy = () => { this.stir(LIVELY); };
    this.renderer.setSize = (...size) => { this.seen.forget(); wiped(...size); };  // a new size wipes the picture
    for (const what of ['pointerdown', 'pointermove', 'pointerup', 'wheel', 'keydown', 'keyup', 'input', 'change', 'click']) window.addEventListener(what, busy, { capture: true, passive: true, signal: hand.signal });
    this.still = () => hand.abort();
    this.seen = new Looks(); this.lively = 0; this.painted = 0;
    const loop = () => {
      this.frame = requestAnimationFrame(loop);
      if (this.paused) { this.seen.forget(); return; }
      this.step();
      const now = performance.now();
      if (now < this.lively) { this.seen.forget(); this.paint(); }   // what moves is not looked over: that costs time in a large scene
      else {
        const other = this.changed();
        if (other) this.stir(MOVING);
        if (other !== false || now - this.painted > SLOW) this.paint();
      }
      if (this.onFrame) this.onFrame();
    };
    this.paused = false;  // a window that is not on the screen may rest
    loop();
  }

  makeSlot() {
    const scene = new THREE.Scene();
    const helpers = new THREE.Scene();
    return {
      scene,
      helpers,
      lamps: new StudioLight(THREE, scene),
      model: null,
      guests: null,
      mixer: null,
      clips: [],
      actions: new Map(),
      skeleton: null,
      jointsOnly: false,
      followBone: null,
      grid: null,
      axes: null,
    };
  }

  /** A set of light by its id (studio-light.js) for every scene of the window. */
  setLight(id, turn = this.lightTurn) {
    const o = lightOf(id);
    this.light = o.id; this.lightTurn = turn;
    this.renderer.toneMapping = { film: THREE.ACESFilmicToneMapping, true: THREE.NeutralToneMapping, none: THREE.NoToneMapping }[o.tone];
    this.renderer.toneMappingExposure = o.exposure;
    this.renderer.setClearColor(o.top, 1);
    this.backdrop.set(o);
    this.slots.forEach(s => { s.lamps.set(o.id); this.dressFloor(s); });
  }

  /** The lines of the floor fade into the backdrop of the light. */
  dressFloor(slot) {
    const o = lightOf(this.light);
    if (!slot.grid) return;
    const soft = o.grid < 1 || Boolean(slot.moves);  // a floor that goes has no middle: the brighter lines there would jump with it
    slot.grid.material.visible = !soft;
    slot.axes.visible = !soft;
    if (!soft) { slot.lines?.dispose(); slot.lines = null; return; }
    if (!slot.lines) slot.lines = new FloorLines(THREE);
    slot.lines.set(o, this.cell, this.span || 1);
    slot.grid.add(slot.lines.mesh);
  }

  /**
   * Where the floor of the first half is: x and z tell how far it went, `near` — the place it is seen at. Its lines go with x
   * and z and never jump, the floor itself is laid by whole blocks of five squares round `near`. `moves`: it goes under a
   * figure that stays, so the axes of the world are not drawn on it.
   */
  layFloor(x = 0, z = 0, near = [0, 0], moves = false) {
    const slot = this.slots[0], step = this.cell * 5;
    if (!slot.grid || !(step > 0)) return;
    if (Boolean(slot.moves) !== moves) { slot.moves = moves; this.dressFloor(slot); }
    slot.grid.position.set(x + Math.round((near[0] - x) / step) * step, 0, z + Math.round((near[1] - z) / step) * step);
    slot.lines?.goes(moves, near[0] - slot.grid.position.x, near[1] - slot.grid.position.z);
  }

  /** Lamps and the shadow go with the figure. */
  aimLamps(slot) {
    if (!slot.model) return;
    const at = this._lampAt || (this._lampAt = new THREE.Vector3());
    if (slot.followBone) slot.followBone.getWorldPosition(at); else at.copy(this.home?.target || at.set(0, 0, 0));
    slot.lamps.aim(at, this.span || 1, this.figureFront + this.lightTurn);
  }

  /** A place for what the page puts on the first model: it is seen, lit and photographed together with the model and goes away with it. */
  get guests() {
    const slot = this.slots[0];
    if (!slot.guests) slot.scene.add(slot.guests = new THREE.Group());
    return slot.guests;
  }

  clear(i) {
    const slot = this.slots[i];
    if (slot.model) {
      slot.scene.remove(slot.model);
      disposeHierarchy(slot.model);
    }
    if (slot.guests) {
      slot.scene.remove(slot.guests);
      disposeHierarchy(slot.guests);
    }
    if (slot.mixer) slot.mixer.stopAllAction();
    slot.lines?.dispose();
    slot.lines = null;
    slot.helpers.traverse(o => { o.geometry?.dispose(); [o.material].flat().forEach(m => m?.dispose()); });
    slot.helpers.clear();
    Object.assign(slot, {
      model: null,
      guests: null,
      mixer: null,
      clips: [],
      actions: new Map(),
      skeleton: null,
      jointsOnly: false,
      followBone: null,
      grid: null,
      axes: null,
    });
  }

  _pickFollowBone(root, skeletonHelper) {
    let pelvisHit = null;
    let rootHit = null;
    let skinnedBone = null;
    root.traverse(o => {
      if (!skinnedBone && o.isSkinnedMesh && o.skeleton?.bones?.length) {
        skinnedBone = o.skeleton.bones[0];
      }
      const nm = String(o.name || '').trim();
      if (!pelvisHit && /^(?:root\.x|hips|pelvis|mixamorig[:_]?hips|bip01[\s_]*pelvis)$/i.test(nm)) {
        pelvisHit = o;
      } else if (!rootHit && /^root$/i.test(nm)) {
        rootHit = o;
      }
    });
    return pelvisHit || skinnedBone || skeletonHelper?.bones?.[0] || rootHit || null;
  }

  /** Put a loaded model in a slot (0: main, 1: the one compared). */
  put(i, { root, clips }) {
    this.clear(i);
    const slot = this.slots[i];
    slot.model = root;
    slot.scene.add(root);
    root.traverse(o => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
    slot.clips = clips;
    if (clips.length) {
      slot.mixer = new THREE.AnimationMixer(root);
      clips.forEach(c => slot.actions.set(c.name, slot.mixer.clipAction(c)));
    }
    // A motion clip without a mesh (motion capture output, a clip for a game) is only bones or a tree of joint nodes:
    // draw them as its skeleton and aim the camera at them, or the scene stays empty while the clip plays.
    let drawable = false, bones = false;
    root.traverse(o => { if (o.isMesh || o.isLine || o.isPoints) drawable = true; if (o.isBone) bones = true; });
    slot.jointsOnly = !drawable;
    if (slot.jointsOnly && !bones) root.traverse(o => { if (o !== root && o.type === 'Object3D') { o.isBone = true; o.type = 'Bone'; } });
    slot.skeleton = new THREE.SkeletonHelper(root);
    slot.skeleton.material.color = new THREE.Color(SIGNAL);
    slot.skeleton.material.vertexColors = false;  // the helper's own blue and green would darken it
    slot.skeleton.material.depthTest = false;
    slot.helpers.add(slot.skeleton);
    if (!slot.skeleton.bones.length) slot.skeleton.visible = false;
    if (slot.jointsOnly && slot.mixer) {
      // Its rest pose often keeps the hips at the origin with the legs under the floor; the first frame of the
      // clip is where the figure really stands, so the camera is aimed there.
      // setClip below stops it again; stopping it here would put the rest pose back before the measuring.
      slot.actions.get(clips[0].name).play();
      slot.mixer.setTime(0);
    }
    slot.followBone = this._pickFollowBone(root, slot.skeleton);
    root.position.set(0, 0, 0);
    root.updateMatrixWorld(true);
    this.frameModels();
    this.setClip(this.clip);
  }

  /** The box round what is shown, or round the model of one half (0 or 1). */
  bounds(half = null) {
    const box = new THREE.Box3();
    this.slots.forEach((s, i) => {
      if (!s.model || (i === 1 && !this.compare) || (half !== null && i !== half)) return;
      s.model.updateMatrixWorld(true);
      s.model.traverse(o => { if (o.isSkinnedMesh) { o.skeleton.update(); o.computeBoundingBox(); } });
      box.union(new THREE.Box3().setFromObject(s.model));
      if (s.jointsOnly && s.skeleton) {
        const at = new THREE.Vector3();
        s.skeleton.bones.forEach(b => box.expandByPoint(b.getWorldPosition(at)));
      }
    });
    if (half === null && this.slots[0].guests) box.union(new THREE.Box3().setFromObject(this.slots[0].guests));
    return box;
  }

  /** Aim the camera at the models and lay a metric grid under them through the origin. */
  frameModels() {
    const box = this.bounds();
    if (box.isEmpty()) return;
    const size = box.getSize(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());
    const span = Math.max(size.x, size.y, size.z, 1e-3);
    const reach = Math.max(Math.abs(box.min.x), Math.abs(box.max.x), Math.abs(box.min.z), Math.abs(box.max.z), span / 2);
    const extent = Math.max(reach * 1.6, span * 4.5, 8.0);
    this.cell = niceStep(span / 8);
    this.span = span;
    const cells = Math.min(400, Math.ceil((extent * 2) / this.cell) * 2);
    this.slots.forEach(s => {
      s.helpers.children.filter(c => c.userData.grid).forEach(c => { s.helpers.remove(c); c.geometry.dispose(); c.material.dispose(); });
      const grid = new THREE.GridHelper(cells * this.cell, cells, LINE, LINE_SOFT);
      grid.userData.grid = true;
      const axes = new THREE.AxesHelper(this.cell * 2);
      axes.userData.grid = true;
      s.grid = grid;
      s.axes = axes;
      s.helpers.add(grid, axes);
      this.dressFloor(s);
    });
    const fov = THREE.MathUtils.degToRad(this.camera.fov);
    const distance = (span / 2) / Math.tan(fov / 2) * 1.9 * this.near;
    const front = frontOf(this.slots[0].model);
    const dir = new THREE.Vector3(0.9, 0.55, 1.4).normalize().applyAxisAngle(new THREE.Vector3(0, 1, 0), Math.atan2(front.x, front.z));
    this.camera.near = distance / 200;
    this.camera.far = distance * 200;
    this.camera.updateProjectionMatrix();
    this.camera.position.copy(center).addScaledVector(dir, distance);
    this.controls.target.copy(center);
    this.controls.update();
    this.home = { position: this.camera.position.clone(), target: center.clone() };
  }

  resetView() {
    if (!this.home) return;
    this.camera.position.copy(this.home.position);
    this.controls.target.copy(this.home.target);
    this.controls.update();
  }

  /** Where a camera stands to see the model from a side: ``front``, ``side``, ``back``, ``top``, ``corner`` — half from the side and a little from above, or ``head`` — the face close up.
   *  ``aspect`` — of the picture: the whole model fits into it. A place of one's own is given as ``{position, target}``. */
  seenFrom(side, aspect = this.camera.aspect) {
    if (side?.position) return side;
    const model = this.slots[0].model, box = this.bounds(side === 'head' ? 0 : null);
    if (!model || box.isEmpty()) return null;
    if (side === 'head' && this.slots[0].guests) {   // the head with what stands over it, whatever the hands hold
      const mid = box.getCenter(new THREE.Vector3());
      for (const on of this.slots[0].guests.children) { const its = new THREE.Box3().setFromObject(on); if (on.visible && its.containsPoint(mid.clone().setY((its.min.y + its.max.y) / 2))) box.max.y = Math.max(box.max.y, its.max.y); }
    }
    const up = new THREE.Vector3(0, 1, 0), size = box.getSize(new THREE.Vector3()), target = box.getCenter(new THREE.Vector3());
    const front = frontOf(model), turn = Math.atan2(front.x, front.z);
    const dir = new THREE.Vector3(...({ side: [1, .06, 0], left: [-1, .06, 0], back: [0, .06, -1], top: [0, 1, .001], under: [0, -1, .001], corner: [.62, .42, 1] }[side] || [0, .06, 1])).normalize().applyAxisAngle(up, turn);
    const over = side === 'top' || side === 'under';
    let tall = over ? size.z : size.y, wide = over ? size.x : 0;
    if (!over) {   // how wide the box stands across the look, whichever way the model faces
      const across = new THREE.Vector3().crossVectors(up, dir).normalize();
      wide = Math.abs(across.x) * size.x + Math.abs(across.z) * size.z;
      if (side === 'corner') tall = size.y * Math.hypot(dir.x, dir.z) + (Math.abs(dir.x) * size.x + Math.abs(dir.z) * size.z) * dir.y;
    }
    if (side === 'head') {
      const head = headOf(model), neck = head ? 0 : neckAt(slicesOf(model, box, new THREE.Vector3().crossVectors(up, front).normalize()));
      tall = wide = Math.max(size.y * (neck ? neck * 1.12 : .4), 1e-3);
      target.y = box.max.y - tall / 2;   // without a skeleton the head is what stands highest
      if (head && head.y < box.max.y) {
        tall = wide = Math.max(size.y * .2, (box.max.y - head.y) * 1.2);
        target.copy(head).setY((head.y + box.max.y) / 2);
      }
    }
    const far = Math.max(tall, wide / aspect, 1e-3) / 2 / Math.tan(THREE.MathUtils.degToRad(this.camera.fov) / 2) * 1.16;
    const depth = side === 'head' ? tall / 2 : over ? size.y / 2 : (Math.abs(dir.x) * size.x + Math.abs(dir.z) * size.z) / 2;
    return { target, position: target.clone().addScaledVector(dir, far + depth) };
  }

  /** The camera goes round to a side of the model; the person turns it on from there. */
  lookFrom(side) {
    const seen = this.seenFrom(side);
    if (!seen) return;
    this.camera.position.copy(seen.position);
    this.controls.target.copy(seen.target);
    this.controls.update();
  }

  /** Pictures of the model from these sides, as addresses of images. They are drawn in a corner of the canvas and copied from there
   *  before the screen shows it: no second scene in the memory of the video card. A canvas too small for them grows for that moment. */
  shots(sides, width = 240, height = 180, type = 'image/webp') {
    const slot = this.slots[0], r = this.renderer, pr = r.getPixelRatio(), canvas = r.domElement, grows = type === 'image/png' && slot.model && (canvas.width / pr < width || canvas.height / pr < height);
    if (grows) r.setSize(width, height, false);
    const h = Math.min(height, canvas.height / pr), w = Math.min(width, canvas.width / pr);
    if (!slot.model || !(w > 1 && h > 1)) return [];
    const held = [slot.grid?.visible, slot.axes?.visible, this.skeleton], floor = on => { if (slot.grid) { slot.grid.visible = on && held[0]; slot.axes.visible = on && held[1]; } };
    floor(false); this.skeleton = false;
    this.aimLamps(slot);
    const out = sides.map(side => {
      const seen = this.seenFrom(side, w / h), camera = new THREE.PerspectiveCamera(this.camera.fov, w / h, this.camera.near, this.camera.far);
      if (side === 'top') camera.up.set(0, 0, -1).applyAxisAngle(new THREE.Vector3(0, 1, 0), Math.atan2(frontOf(slot.model).x, frontOf(slot.model).z));
      camera.position.copy(seen.position);
      camera.lookAt(seen.target);
      r.shadowMap.needsUpdate = true;
      this.drawSlot(slot, 0, 0, w, h, camera);
      const copy = document.createElement('canvas');
      copy.width = Math.round(w * pr); copy.height = Math.round(h * pr);
      copy.getContext('2d').drawImage(canvas, 0, canvas.height - copy.height, copy.width, copy.height, 0, 0, copy.width, copy.height);
      return copy.toDataURL(type, .86);
    });
    if (grows) this.fit();
    floor(true); this.skeleton = held[2];
    this.draw();
    return out;
  }

  setCompare(on) {
    this.compare = on;
    if (!on) this.clear(1);
    this.fit();
  }

  setTurntable(on) { this.controls.autoRotate = on; }

  clipNames() {
    const names = [];
    this.slots.forEach((s, i) => (i === 0 || this.compare) && s.clips.forEach(c => { if (!names.includes(c.name)) names.push(c.name); }));
    return names;
  }

  duration() {
    return Math.max(0, ...this.slots.map(s => (s.actions.get(this.clip) ? s.actions.get(this.clip).getClip().duration : 0)));
  }

  /** Play the clip of that name in both models (a model without it stands in its rest pose). */
  setClip(name) {
    this.clip = name;
    this.slots.forEach(s => {
      if (!s.mixer) return;
      s.mixer.stopAllAction();
      const action = name ? s.actions.get(name) : null;
      if (action) action.reset().play();
      s.mixer.update(0);
    });
  }

  time() {
    const action = this.slots.map(s => s.actions.get(this.clip)).find(Boolean);
    return action ? action.time : 0;
  }

  seek(t) {
    this.slots.forEach(s => {
      const action = s.actions.get(this.clip);
      if (!action) return;
      action.time = Math.min(t, action.getClip().duration);
      s.mixer.update(0);
    });
  }

  fit() {
    const w = this.host.clientWidth, h = this.host.clientHeight;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = (this.compare ? w / 2 : w) / h;
    this.camera.updateProjectionMatrix();
  }

  drawSlot(slot, x, y, w, h, camera = this.camera) {
    const r = this.renderer;
    r.setViewport(x, y, w, h);
    r.setScissor(x, y, w, h);
    r.setScissorTest(true);
    r.autoClear = false;
    r.clear();
    const light = slot.lamps.preset;
    if (light.top !== light.floor) r.render(this.backdrop.scene, this.backdrop.camera);
    slot.scene.environment = this.shading === 'pbr' && light.room ? this.environment : null;
    slot.scene.environmentIntensity = light.room;
    slot.scene.overrideMaterial = this.shading === 'pbr' ? null : shadingMaterial(this.shading);
    slot.lamps.floor.visible = light.shadow > 0 && this.shading === 'pbr';  // a common material would paint the floor too
    r.render(slot.scene, camera);
    if (this.overlay && this.shading !== 'wire') {
      slot.scene.overrideMaterial = shadingMaterial('overlay');
      r.render(slot.scene, camera);
    }
    slot.scene.overrideMaterial = null;
    if (slot.skeleton) slot.skeleton.visible = (this.skeleton || slot.jointsOnly) && slot.skeleton.bones.length > 0;
    r.render(slot.helpers, camera);
  }

  /** Every view of the list: its element says where on the canvas it is drawn, so the page's layout rules. */
  drawViews(h) {
    const canvas = this.renderer.domElement.getBoundingClientRect();
    for (const view of this.views) {
      const box = view.el.getBoundingClientRect();
      const vw = Math.round(box.width), vh = Math.round(box.height);
      if (vw < 2 || vh < 2) continue;
      if (view.prepare) view.prepare(vw / vh);
      this.drawSlot(this.slots[0], Math.round(box.left - canvas.left), Math.round(h - (box.bottom - canvas.top)), vw, vh, view.camera);
    }
  }

  /** The picture at once, for who takes it off the canvas. */
  draw() {
    this.step();
    this.paint();
    this.seen.forget();  // it may have been drawn for a moment only, with another camera or size
    if (this.onFrame) this.onFrame();
  }

  step() {
    const delta = Math.min(this.clock.getDelta(), 0.1);
    if (this.beforeDraw) this.beforeDraw(delta);
    else if (this.playing) this.slots.forEach(s => s.mixer && s.mixer.update(delta));
    this.controls.update();
    this.slots.forEach(s => this.aimLamps(s));
  }

  /** Every frame is drawn for so many milliseconds from now. */
  stir(ms) { this.lively = Math.max(this.lively, performance.now() + ms); }

  /** Whether the picture would be another one than that on the canvas; null — it is not known. */
  changed() {
    const canvas = this.renderer.domElement, at = this.views && canvas.getBoundingClientRect();
    const places = (this.views || []).flatMap(v => { const b = v.el.getBoundingClientRect(); return [b.left - at.left, b.top - at.top, b.width, b.height]; });
    const roots = (this.compare && !this.views ? this.slots : [this.slots[0]]).flatMap(s => [s.scene, s.helpers]);
    return this.seen.changed(roots, this.views ? this.views.map(v => v.camera) : [this.camera],
      [canvas.width, canvas.height, this.renderer.toneMappingExposure, Number(this.overlay), Number(this.skeleton), [...this.shading].reduce((n, c) => n * 31 + c.charCodeAt(0), 0), ...places]);
  }

  paint() {
    this.painted = performance.now();
    const size = this.renderer.getDrawingBufferSize(new THREE.Vector2());
    const pr = this.renderer.getPixelRatio();
    const w = size.x / pr, h = size.y / pr;
    const r = this.renderer;
    r.setScissorTest(false);
    r.setViewport(0, 0, w, h);
    r.autoClear = false;
    r.clear();
    r.shadowMap.needsUpdate = true;
    if (this.views) {
      this.drawViews(h);
    } else if (this.compare) {
      const half = Math.floor(w / 2);
      this.drawSlot(this.slots[0], 0, 0, half - 1, h);
      r.shadowMap.needsUpdate = true;
      this.drawSlot(this.slots[1], half + 1, 0, w - half - 1, h);
    } else {
      this.drawSlot(this.slots[0], 0, 0, w, h);
    }
  }

  dispose() {
    cancelAnimationFrame(this.frame);
    this.still();
    this.resize.disconnect();
    this.clear(0);
    this.clear(1);
    this.freeWheel();
    this.controls.dispose();
    this.slots.forEach(s => s.lamps.dispose());
    this.backdrop.dispose();
    this.environment.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();   // a browser keeps only so many of them, and the oldest one that is still needed would go first
    this.renderer.domElement.remove();
  }
}
