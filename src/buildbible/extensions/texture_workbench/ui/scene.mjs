// The 3D window of «Текстуры»: a room of four metres where a texture is tried on in its real size, and a ball, a cube and a piece
// of a wall that show a material under a light led by the mouse. There is one such window for the whole page: it is moved to
// where it is needed. It draws only when something has changed. Every surface has its coordinates in metres, so one repeat of a
// texture is told in metres too.
import { el } from '/static/kit/kit.mjs';
import { DEFAULTS } from './maps.mjs';

export const SHAPES = [['ball', 'Шар'], ['cube', 'Куб'], ['slab', 'Кусок стены'], ['room', 'Комната']];
const ROOM = 4, TALL = 2.6, DEPTH = 0.02;  // metres; how deep a relief of 100 % is, against the shorter side of a repeat (maps.mjs)
const PLAIN = { wall: 0xcbc3b6, floor: 0x927a60, soft: 0xb7a58f, item: 0x8b929a, decor: 0xffffff };
const LINK = 0x6fd3dc, INK = 0x111a21;
/** Where the camera stands when a view opens: [the way to it, how far, what it looks at]. */
const VIEWS = { room: [[1, .86, 1.12], 11.6, [0, 1.02, 0]], decor: [[.42, .16, 1], 6.4, [-.5, 1.42, -1.7]], ball: [[.2, .22, 1], 2.5], cube: [[.75, .55, 1], 3.1], slab: [[.62, .17, 1], 3.5, [.02, -.07, 0]] };
const SLAB = [2.2, 1.5, .46], GAP = .0075;  // the piece of a wall in metres, and how close its points stand

/** ``wear(look)`` of a surface: {maps: {role: address or canvas}, size: [width, height] of one repeat, down, relief, roughness, metal}. */
export function materialScene() {
  const canvas = el('div', { class: 'tx-canvas' }), tag = el('span', { class: 'k-tag tx-scene-tag', hidden: true }), said = el('p', { class: 'k-model-said' }, 'Готовлю комнату…');
  const node = el('div', { class: 'tx-scene' }, canvas, tag, said);
  let L, T, renderer, camera, controls, scene, room, stage, lamp, sun, sky, bulb, opening = null, frame = 0, shape = '', at = 'wall', tall = 1;
  const surfaces = {}, walls = [], hung = [], rulers = {}, items = {}, pictures = new Map(), aim = { x: -.6, y: .52 }, borders = { value: 0 };
  let follows = true, asked = null, spins = false, heard = () => {};

  // ---- building -------------------------------------------------------------------------------------------------------------------

  const mesh = (geometry, material, x = 0, y = 0, z = 0, cast = true) => { const m = new T.Mesh(geometry, material); m.position.set(x, y, z); m.castShadow = cast; m.receiveShadow = true; return m; };
  const plain = (color, roughness = .8, metalness = 0) => new T.MeshStandardMaterial({ color, roughness, metalness });
  /** A surface that wears a picture: through its transparent places the bare surface is seen, not black. */
  function dressed(id) {
    const m = plain(PLAIN[id], id === 'wall' ? .92 : .8), bare = { value: new T.Color(PLAIN[id]) }, ink = { value: new T.Color(LINK) };
    if (id === 'decor') { Object.assign(m, { transparent: true, alphaTest: .02 }); return m; }
    m.onBeforeCompile = shader => {
      Object.assign(shader.uniforms, { bare, ink, borders });
      shader.fragmentShader = shader.fragmentShader.replace('#include <common>', '#include <common>\nuniform vec3 bare, ink;\nuniform float borders;')
        .replace('#include <opaque_fragment>', '#ifdef USE_MAP\n  vec2 far = abs( fract( vMapUv + .5 ) - .5 ) / max( fwidth( vMapUv ), vec2( 1e-6 ) );\n  outgoingLight = mix( outgoingLight, ink, borders * ( 1. - smoothstep( .7, 1.7, min( far.x, far.y ) ) ) );\n#endif\n#include <opaque_fragment>').replace('#include <map_fragment>', '#ifdef USE_MAP\n  vec4 worn = texture2D( map, vMapUv );\n  diffuseColor.rgb *= mix( bare, worn.rgb, worn.a );\n#endif');
    };
    return m;
  }
  function sheet(w, h, nx = 1, ny = 1) { const g = new T.PlaneGeometry(w, h, nx, ny), uv = g.attributes.uv; for (let i = 0; i < uv.count; i += 1) uv.setXY(i, uv.getX(i) * w, uv.getY(i) * h); return g; }
  /** A block with soft edges; a pattern lies on every side of it in its real size. */
  function block(w, h, d, r) {
    const n = 6, g = new T.BoxGeometry(w, h, d, n, n, n), p = g.attributes.position, uv = g.attributes.uv, normal = g.attributes.normal, v = new T.Vector3(), core = new T.Vector3(), face = new T.Vector3();
    const half = new T.Vector3(w / 2 - r, h / 2 - r, d / 2 - r);
    for (let i = 0; i < p.count; i += 1) {
      face.fromBufferAttribute(normal, i); v.fromBufferAttribute(p, i);
      uv.setXY(i, uv.getX(i) * (face.x ? d : w), uv.getY(i) * (face.y ? d : h));
      core.copy(v).clamp(half.clone().negate(), half); v.sub(core).normalize();
      normal.setXYZ(i, v.x, v.y, v.z); p.setXYZ(i, core.x + v.x * r, core.y + v.y * r, core.z + v.z * r);
    }
    return g;
  }
  function words(text) {
    const c = el('canvas', { width: 160, height: 64 }), x = c.getContext('2d');
    x.font = '600 40px Montserrat, Segoe UI, sans-serif'; x.textAlign = 'center'; x.textBaseline = 'middle'; x.lineWidth = 9; x.strokeStyle = 'rgba(12,19,25,.85)'; x.strokeText(text, 80, 34); x.fillStyle = '#e8eff3'; x.fillText(text, 80, 34);
    const sign = new T.Sprite(new T.SpriteMaterial({ map: new T.CanvasTexture(c), depthTest: false, toneMapped: false }));
    sign.scale.set(.5, .2, 1); sign.renderOrder = 9;
    return sign;
  }
  /** One metre with its ends marked. */
  function ruler() {
    const g = new T.Group(), ink = new T.MeshBasicMaterial({ color: LINK, toneMapped: false }), bar = (w, h, x) => { const m = new T.Mesh(new T.BoxGeometry(w, h, .012), ink); m.position.x = x; g.add(m); };
    bar(1, .016, 0); bar(.016, .13, -.5); bar(.016, .13, .5);
    const sign = words('1 м'); sign.position.set(0, .16, .02); g.add(sign);
    return g;
  }

  /** The lamp itself: a glowing ball in two orbits, with an arrow where it shines. */
  function lampSign() {
    const g = new T.Group(), solid = (color, opacity = 1) => new T.MeshBasicMaterial({ color, toneMapped: false, transparent: opacity < 1, opacity }), c = el('canvas', { width: 128, height: 128 }), x = c.getContext('2d'), glow = x.createRadialGradient(64, 64, 4, 64, 64, 64);
    glow.addColorStop(0, 'rgba(255,240,205,1)'); glow.addColorStop(.22, 'rgba(255,214,140,.55)'); glow.addColorStop(1, 'rgba(255,196,110,0)'); x.fillStyle = glow; x.fillRect(0, 0, 128, 128);
    const halo = new T.Sprite(new T.SpriteMaterial({ map: new T.CanvasTexture(c), blending: T.AdditiveBlending, depthWrite: false, toneMapped: false, opacity: .55 })); halo.scale.set(.34, .34, 1);
    g.add(halo, new T.Mesh(new T.SphereGeometry(.034, 24, 16), solid(0xfff6df)));
    for (const turn of [[1.15, .5, 0], [1.9, -.55, .3]]) { const ring = new T.Mesh(new T.TorusGeometry(.098, .0024, 8, 72), solid(0xdfe8ee, .7)); ring.rotation.set(...turn); g.add(ring); }
    const shaft = new T.Mesh(new T.CylinderGeometry(.0045, .0045, .13, 10), solid(0xffdf9e)), tip = new T.Mesh(new T.ConeGeometry(.017, .045, 16), solid(0xffdf9e));
    for (const m of [shaft, tip]) m.rotation.x = Math.PI / 2;  // a group looks along its Z
    shaft.position.z = .15; tip.position.z = .235; g.add(shaft, tip);
    return g;
  }
  /** A piece of a wall with its corners: the pattern goes on round them, and the relief is cut inwards, so the edges meet. */
  function corner([w, h, d], own) {
    const g = new T.Group(), side = (wide, tall, x, z, turn, from) => { const s = sheet(wide, tall, Math.round(wide / GAP), Math.round(tall / GAP)), uv = s.attributes.uv; for (let i = 0; i < uv.count; i += 1) uv.setX(i, uv.getX(i) + from); const m = mesh(s, own, x, 0, z); m.rotation.y = turn; g.add(m); };
    side(w, h, 0, d / 2, 0, 0); side(d, h, w / 2, 0, Math.PI / 2, w); side(w, h, 0, -d / 2, Math.PI, w + d); side(d, h, -w / 2, 0, -Math.PI / 2, 2 * w + d);
    const cut = plain(0x6f675e, .95), inside = .03;
    g.add(mesh(new T.BoxGeometry(w - .004, .004, d - .004), cut, 0, h / 2 - .003, 0), mesh(new T.BoxGeometry(w - .004, .004, d - .004), cut, 0, -h / 2 + .003, 0), mesh(new T.BoxGeometry(w - inside * 2, h - .01, d - inside * 2), plain(0x3b3632, 1), 0, 0, 0, false));
    return g;
  }

  function build() {
    scene = new T.Scene(); scene.background = new T.Color(INK); scene.environment = L.roomEnvironment(renderer);
    for (const id of Object.keys(PLAIN)) surfaces[id] = { material: dressed(id), look: null, run: 0 };
    sky = new T.HemisphereLight(0xffffff, 0x8d8172, .55); sun = new T.DirectionalLight(0xfff4e2, 2.1);
    lamp = new T.SpotLight(0xfff0da, 5, 0, 1.32, 1, 1);
    for (const light of [sun, lamp]) { light.castShadow = true; light.shadow.mapSize.set(2048, 2048); light.shadow.bias = -.0004; light.shadow.normalBias = .012; }
    Object.assign(sun.shadow.camera, { left: -3.6, right: 3.6, top: 3.6, bottom: -3.6, near: 1, far: 16 }); Object.assign(lamp.shadow.camera, { near: .3, far: 9 });
    bulb = lampSign();
    room = new T.Group(); stage = new T.Group();
    scene.add(sky, sun, sun.target, lamp, lamp.target, bulb, room, stage);

    // the room: a wall the camera looks at from behind leaves with everything that hangs on it
    const half = ROOM / 2, edge = plain(0x27363f, .9), white = plain(0xe9e6df, .55);
    const floor = mesh(sheet(ROOM, ROOM), surfaces.floor.material, 0, 0, 0, false); floor.rotation.x = -Math.PI / 2;
    room.add(floor, mesh(new T.BoxGeometry(ROOM + .16, .1, ROOM + .16), edge, 0, -.056, 0, false));
    for (const [turn, x, z] of [[0, 0, -half], [Math.PI / 2, -half, 0], [Math.PI, 0, half], [-Math.PI / 2, half, 0]]) {
      const g = new T.Group(); g.position.set(x, 0, z); g.rotation.y = turn;
      g.add(mesh(sheet(ROOM, TALL), surfaces.wall.material, 0, TALL / 2, 0, false), mesh(new T.BoxGeometry(ROOM + .16, TALL + .02, .08), edge, 0, TALL / 2, -.045, false), mesh(new T.BoxGeometry(ROOM, .09, .025), white, 0, .045, .0125, false));
      g.userData.inward = new T.Vector3(Math.sin(turn), 0, Math.cos(turn));
      const mark = ruler(); mark.position.set(.75, 1.85, .03); g.add(mark); g.userData.ruler = mark;
      const picture_ = mesh(new T.PlaneGeometry(1, 1), surfaces.decor.material, -.75, 1.5, .012, false); picture_.visible = false; g.add(picture_); hung.push(picture_);
      walls.push(g); room.add(g);
    }
    const door = new T.Group(); door.position.set(.7, 0, .01);
    door.add(mesh(new T.BoxGeometry(.86, 2.04, .03), plain(0xd8d2c6, .5), 0, 1.02, .01), mesh(new T.BoxGeometry(.09, 2.13, .07), white, -.475, 1.065, .02), mesh(new T.BoxGeometry(.09, 2.13, .07), white, .475, 1.065, .02), mesh(new T.BoxGeometry(1.04, .09, .07), white, 0, 2.085, .02), mesh(new T.SphereGeometry(.028, 16, 12), plain(0xc9a15a, .3, .9), .34, .98, .05));
    for (const y of [.55, 1.5]) door.add(mesh(new T.BoxGeometry(.6, y < 1 ? .62 : .78, .012), plain(0xc9c2b4, .55), 0, y, .03));
    walls[1].add(door);
    walls[1].userData.ruler.position.x = -.9;
    rulers.floor = ruler(); rulers.floor.rotation.x = -Math.PI / 2; rulers.floor.position.set(-.85, .012, 1.35); room.add(rulers.floor);

    const soft = surfaces.soft.material, wood = plain(0x5b4030, .55), chair = new T.Group();
    chair.add(mesh(block(.84, .2, .78, .05), soft, 0, .25, 0), mesh(block(.58, .15, .66, .06), soft, 0, .41, .05), mesh(block(.17, .5, .8, .06), soft, -.38, .39, 0), mesh(block(.17, .5, .8, .06), soft, .38, .39, 0));
    const back = mesh(block(.84, .72, .19, .07), soft, 0, .62, -.34); back.rotation.x = -.12; chair.add(back);
    for (const [x, z] of [[-.34, .3], [.34, .3], [-.34, -.3], [.34, -.3]]) chair.add(mesh(new T.CylinderGeometry(.022, .016, .15, 12), wood, x, .075, z));
    chair.position.set(.62, 0, -.95); chair.rotation.y = -.32;
    const table = new T.Group(); table.add(mesh(new T.CylinderGeometry(.23, .23, .03, 40), wood, 0, .5, 0), mesh(new T.CylinderGeometry(.02, .02, .49, 12), wood, 0, .25, 0), mesh(new T.CylinderGeometry(.15, .16, .02, 32), wood, 0, .01, 0),
      mesh(new T.CylinderGeometry(.05, .06, .03, 24), white, 0, .53, 0), mesh(new T.CylinderGeometry(.012, .012, .2, 12), white, 0, .64, 0), mesh(new T.CylinderGeometry(.075, .125, .17, 32, 1, true), new T.MeshStandardMaterial({ color: 0xffe2b0, emissive: 0xffc777, emissiveIntensity: .8, side: T.DoubleSide }), 0, .8, 0, false));
    const warm = new T.PointLight(0xffc98a, 1.1, 3, 2); warm.position.set(0, .8, 0); table.add(warm); table.position.set(1.38, 0, -1.15);
    const rug = mesh(new T.CylinderGeometry(.95, .95, .012, 64), plain(0x6d7b80, .98), .62, .006, .15, false);
    room.add(chair, table, rug);

    // the material by itself
    const own = surfaces.item.material;
    items.ball = mesh(new T.SphereGeometry(.5, 192, 128), own); items.cube = mesh(block(.86, .86, .86, .035), own);
    items.slab = corner(SLAB, own);
    const uv = items.ball.geometry.attributes.uv; for (let i = 0; i < uv.count; i += 1) uv.setXY(i, uv.getX(i) * Math.PI, uv.getY(i) * Math.PI / 2);
    stage.add(...Object.values(items));
  }

  // ---- the materials ----------------------------------------------------------------------------------------------------------------------

  const SLOT = { orm: ['roughnessMap', 'metalnessMap', 'aoMap'], basecolor: ['map'], normal: ['normalMap'], roughness: ['roughnessMap'], metallic: ['metalnessMap'], ao: ['aoMap'], emissive: ['emissiveMap'], height: ['displacementMap'] };
  const ALL = [...new Set(Object.values(SLOT).flat())];
  function picture(source) {
    if (typeof source !== 'string') { const t = new T.CanvasTexture(source); t.generateMipmaps = true; return t; }
    if (!pictures.has(source)) {
      pictures.set(source, new T.TextureLoader().loadAsync(source));
      pictures.get(source).catch(() => pictures.delete(source));  // it is asked for again next time
      if (pictures.size > 40) { const [first, old] = pictures.entries().next().value; pictures.delete(first); old.then(t => t.dispose(), () => {}); }
    }
    return pictures.get(source).then(t => t.clone());
  }
  /** How often a texture is laid along the surface: a ball has no visible border only when the number is whole. */
  const repeats = ([w, h], id = '') => (id === 'decor' ? [1, 1] : shape === 'ball' ? [Math.max(1, Math.round(Math.PI / w)) / Math.PI, Math.max(1, Math.round(Math.PI / 2 / h)) / (Math.PI / 2)] : [1 / w, 1 / h]);

  async function wear(id, look) {
    const s = surfaces[id], m = s.material;
    if (s.look === look) return true;
    s.look = look;
    const mine = s.run += 1, roles = Object.entries(look?.maps || {}).filter(([role, source]) => SLOT[role] && source);
    let came;
    try { came = await Promise.all(roles.map(async ([role, source]) => [role, await picture(source)])); } catch (e) { if (mine === s.run) { s.look = null; } return false; }
    if (mine !== s.run) { came.forEach(([, t]) => t.dispose()); return true; }
    for (const slot of ALL) { m[slot]?.dispose(); m[slot] = null; }
    for (const role of Object.keys(SLOT)) {
      const t = came.find(c => c[0] === role)?.[1];
      if (!t) continue;
      t.wrapS = t.wrapT = T.RepeatWrapping; t.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy()); t.colorSpace = role === 'basecolor' || role === 'emissive' ? T.SRGBColorSpace : T.NoColorSpace; t.repeat.set(...repeats(look.size, id));
      for (const slot of SLOT[role]) m[slot] = t;
    }
    m.color.set(m.map ? 0xffffff : PLAIN[id]);
    m.roughness = m.roughnessMap ? 1 : look?.roughness ?? (id === 'floor' ? .6 : .88); m.metalness = m.metalnessMap ? 1 : look?.metal ?? 0;
    m.emissive.set(m.emissiveMap ? 0xffffff : 0); m.normalScale.set(1, look?.down ? -1 : 1);
    deepen(id);
    if (id === 'decor') for (const p of hung) p.scale.set(...(look?.size || [1, 1]), 1);
    m.needsUpdate = true;
    ask();
    return true;
  }
  /** Only the ball and the piece of a wall are made of points close enough to rise and fall. */
  function deepen(id) {
    const { material: m, look } = surfaces[id], on = id === 'item' && shape !== 'cube' && look?.maps?.height, deep = on ? DEPTH * Math.min(...look.size) * (look.relief ?? DEFAULTS.relief) / 100 : 0;
    m.displacementScale = deep; m.displacementBias = shape === 'slab' ? -deep : -deep / 2;
  }

  // ---- drawing --------------------------------------------------------------------------------------------------------------------------------

  let paused = false;
  const ask = () => { if (!paused && !frame && renderer) frame = requestAnimationFrame(draw); };
  function draw() {
    frame = 0;
    if (!canvas.clientWidth || !canvas.clientHeight) return;
    const inRoom = shape === 'room', v = new T.Vector3();
    if (inRoom) {
      let facing = null, best = 0;
      for (const w of walls) {
        const look = v.copy(camera.position).sub(w.position).dot(w.userData.inward);
        w.visible = look > 0; w.userData.ruler.visible = false; hung[walls.indexOf(w)].visible = false;
        if (look > best) { best = look; facing = w; }
      }
      const upright = at === 'wall' || at === 'decor';
      if (facing) { facing.userData.ruler.visible = upright; hung[walls.indexOf(facing)].visible = Boolean(surfaces.decor.material.map); }
      rulers.floor.visible = !upright;
      // the sun goes round with the camera: whichever walls are seen, they are lit
      const turn = controls.getAzimuthalAngle() + .36; sun.position.set(Math.sin(turn) * 4.6, 6.2, Math.cos(turn) * 4.6);
    } else {
      // the lamp hangs exactly under the pointer, a metre nearer to the camera than the middle of the thing
      const near = camera.position.clone().sub(controls.target), far = near.length(); near.divideScalar(far); camera.updateMatrixWorld();
      v.set(aim.x, aim.y, .5).unproject(camera).sub(camera.position);
      lamp.position.copy(camera.position).addScaledVector(v, Math.max(.4, far - 1.05) / -v.dot(near)); bulb.scale.setScalar(Math.max(.4, far - 1.05) / 2.9 * tall);
      lamp.target.position.set(controls.target.x * .5, 0, 0); bulb.position.copy(lamp.position); bulb.lookAt(lamp.target.position);
      heard(lamp.position.clone().sub(lamp.target.position), near);
    }
    renderer.render(scene, camera);
    if (spins) { controls.update(); ask(); }
  }
  function fit() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!renderer || !w || !h) return;
    renderer.setSize(w, h); camera.aspect = w / h;
    // a narrow window sees as much from side to side as a square one
    const wide = shape === 'slab' ? 1.45 : 1.18; tall = Math.max(1, wide / camera.aspect); camera.zoom = 1 / tall; camera.updateProjectionMatrix(); ask();
  }
  function home() {
    const room_ = shape === 'room', [way, far, to = [0, 0, 0]] = VIEWS[room_ && at === 'decor' ? 'decor' : shape];
    controls.minDistance = room_ ? 2.6 : 1.2; controls.maxDistance = room_ ? 17 : 7; controls.maxPolarAngle = room_ ? 1.5 : 2.7; controls.minPolarAngle = .12;
    controls.target.set(...to); camera.position.copy(controls.target).addScaledVector(new T.Vector3(...way).normalize(), far); controls.update(); ask();
  }

  async function open() {
    if (renderer) return;
    L = await import('/static/viewer3d.js'); T = L.THREE;
    if (renderer) return;
    renderer = new T.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(Math.min(globalThis.devicePixelRatio || 1, 2)); renderer.outputColorSpace = T.SRGBColorSpace; renderer.toneMapping = T.NeutralToneMapping;  // the colour of the picture stays what it is
    renderer.shadowMap.enabled = true; renderer.shadowMap.type = T.PCFSoftShadowMap;
    renderer.domElement.setAttribute('aria-label', 'Примерка: потяните, чтобы повернуть; после нажатия колесо приближает'); renderer.domElement.setAttribute('role', 'img');
    canvas.append(renderer.domElement);
    camera = new T.PerspectiveCamera(28, 1, .05, 60); controls = new L.OrbitControls(camera, renderer.domElement); controls.enablePan = false; controls.autoRotateSpeed = 1.6;
    controls.addEventListener('change', ask);
    L.wheelForThePage(canvas);
    renderer.domElement.addEventListener('pointermove', ev => {
      if (shape === 'room' || !follows || ev.buttons || ev.pointerType === 'touch') return;
      const r = canvas.getBoundingClientRect(); aim.x = (ev.clientX - r.left) / r.width * 2 - 1; aim.y = 1 - (ev.clientY - r.top) / r.height * 2; ask();
    });
    build();
    new ResizeObserver(fit).observe(canvas);
  }

  return {
    node,
    pause(value) { paused = value; if (!paused) ask(); },
    /** What the window shows now: ``shape`` — one of SHAPES, ``dress`` — looks of the wall, the floor, the armchair, the picture on the wall and the thing by
     *  itself, ``place`` — where the ruler stands, ``tag`` — words in the corner. Answers false when a picture has not opened. */
    async show({ shape: want, dress = {}, place = 'wall', words: label = '' }) {
      const mine = asked = {};
      tag.hidden = !label; tag.textContent = label;
      try { opening ||= open(); await opening; } catch (e) { opening = null; said.hidden = false; said.textContent = 'Трёхмерное окно не открылось: браузер не дал видеокарту. Раскладка и расчёт карт работают без него.'; return true; }
      if (mine !== asked) return true;
      const near = place === 'decor' !== (at === 'decor');  // a picture on the wall is looked at from near
      said.hidden = true; at = place;
      if (shape === want && want === 'room' && near) home();
      if (shape !== want) {
        shape = want; const inRoom = want === 'room';
        room.visible = sun.visible = inRoom; stage.visible = lamp.visible = bulb.visible = !inRoom; sky.intensity = inRoom ? .55 : .14; scene.environmentIntensity = inRoom ? .5 : .3;
        for (const [id, item] of Object.entries(items)) item.visible = id === want;
        if (surfaces.item.look) for (const slot of ALL) surfaces.item.material[slot]?.repeat.set(...repeats(surfaces.item.look.size));
        deepen('item'); fit(); home();
      }
      const all = await Promise.all((shape === 'room' ? ['wall', 'floor', 'soft', 'decor'] : ['item']).map(id => wear(id, dress[id] || null)));
      ask();
      return all.every(Boolean);
    },
    home: () => { if (renderer) home(); },
    turn(angle) { if (!renderer) return; const from = camera.position.clone().sub(controls.target); from.applyAxisAngle(new T.Vector3(0, 1, 0), angle); camera.position.copy(controls.target).add(from); controls.update(); ask(); },
    zoom(k) { if (!renderer) return; const from = camera.position.clone().sub(controls.target), far = Math.max(controls.minDistance, Math.min(controls.maxDistance, from.length() * k)); camera.position.copy(controls.target).add(from.setLength(far)); controls.update(); ask(); },
    /** Whether the light goes after the mouse; it stays where it was left. */
    light(on) { follows = on; },
    /** Goes round by itself. */
    spin(on) { spins = on; if (controls) controls.autoRotate = on; ask(); },
    /** The borders of a repeat over the material. */
    grid(on) { borders.value = Number(on); ask(); },
    /** ``told(way)``: where the lamp stands now, [degrees to the right of straight on, degrees up]. */
    listen(told) {
      heard = (from, near) => {
        const deg = v => Math.round(v * 180 / Math.PI), side = Math.atan2(from.x, from.z) - Math.atan2(near.x, near.z);
        told(deg(Math.atan2(Math.sin(side), Math.cos(side))), deg(Math.atan2(from.y, Math.hypot(from.x, from.z))));
      };
    },
  };
}
