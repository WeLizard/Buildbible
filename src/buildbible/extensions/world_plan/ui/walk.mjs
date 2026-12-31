// «Глазами персонажа»: the plan in three dimensions, seen from the height of the one who walks. Things are shown as volumes of their real size:
// it is a look at the passages, not at the art.
import * as THREE from '/static/vendor/three/three.module.js';
import { el } from '/static/kit/kit.mjs';
import { placeOn, stepOf } from './passing.mjs';

const LOOK = { wall: 0x8fa3ae, floor: 0x3a4b55, ceiling: 0x24313a, step: 0x7d8f99, rail: 0xb98a5e, thing: 0x5f8ea6, item: 0xd9ab52, house: 0xa86b5c, fence: 0xb98a5e, tree: 0x4d8a55, vehicle: 0xb9503f, prop: 0x6f8894, pole: 0x8b98a1,
  road: 0x4c5862, sidewalk: 0x9a8f7d, path: 0xa5906c, green: 0x3f6b46, lot: 0x4b6a4c, water: 0x3d7ea6, marking: 0xdddddd };

/** ``moved(me)`` is told where the one who walks is now. */
export function walker({ moved }) {
  const canvas = el('canvas', { class: 'wp-eyes', tabindex: '0', 'aria-label': 'Глазами персонажа. Стрелки вверх и вниз — идти, влево и вправо — повернуться' });
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(72, 4 / 3, .02, 260), lamp = new THREE.PointLight(0xffe9c9, 1.7, 18, .35), holding = new Set();
  let renderer = null, world = null, bad = null, me = null, body = null, plan = null, masks = {}, way = [], far = 0, going = false, speed = 1, pitch = 0, last = 0, asked = 0, broken = '';
  scene.background = new THREE.Color(0x16222b); scene.fog = new THREE.Fog(0x16222b, 24, 120);
  scene.add(new THREE.HemisphereLight(0xd6e6ee, 0x6a7a85, 1.9), camera); camera.add(lamp);
  const sun = new THREE.DirectionalLight(0xffffff, .8); sun.position.set(.5, 1, .3); scene.add(sun);

  function start() {
    if (renderer || broken) return Boolean(renderer);
    try { renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'low-power' }); } catch { broken = 'Трёхмерный вид в этом браузере не открылся'; }
    return Boolean(renderer);
  }
  const free = node => node?.traverse(o => { o.geometry?.dispose(); o.material?.dispose(); });

  /** Boxes of one look are one draw, however many there are. */
  function boxes(rows, color, more = {}) {
    const mesh = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshLambertMaterial({ color, ...more }), rows.length), m = new THREE.Matrix4(), q = new THREE.Quaternion(), up = new THREE.Vector3(0, 1, 0);
    rows.forEach((b, i) => mesh.setMatrixAt(i, m.compose(new THREE.Vector3(b.at[0], b.at[1], -b.at[2]), q.setFromAxisAngle(up, -(b.yaw || 0) * Math.PI / 180), new THREE.Vector3(...b.size))));
    mesh.frustumCulled = false;
    return mesh;
  }
  function put(group) { if (world) { scene.remove(world); free(world); } world = group; scene.add(group); draw(); }

  function house(solids) {
    const group = new THREE.Group(), kinds = new Map();
    for (const b of solids) { if (!kinds.has(b.kind)) kinds.set(b.kind, []); kinds.get(b.kind).push(b); }
    for (const [kind, rows] of kinds) group.add(boxes(rows, LOOK[kind] || LOOK.thing));
    put(group);
  }

  /** A district: the ground as it is in the scene, what stands on it as the check has taken it, the trees by their crowns. */
  function district(solids, data) {
    const group = new THREE.Group(), kinds = new Map(), flats = new Map(), into = (map, key, value) => { if (!map.has(key)) map.set(key, []); map.get(key).push(value); };
    for (const b of solids) into(kinds, b.kind, b);
    for (const s of data.shapes) {
      if (!s.tris || !s.ty || s.layer === 'building') continue;
      const out = flats.get(s.layer) || flats.set(s.layer, []).get(s.layer); for (let k = 0; k * 2 + 1 < s.tris.length; k++) out.push(s.tris[k * 2], s.ty[k], -s.tris[k * 2 + 1]);
    }
    for (const p of data.analysis.points?.tree || []) {
      if (p.inside) continue;
      const tall = Math.max(.3, p.top - p.y), high = tall > 2.5;
      if (high) into(kinds, 'rail', { at: [p.x, p.y + tall * .2, p.z], size: [.25, tall * .4, .25] });
      into(kinds, 'tree', { at: [p.x, p.y + tall * (high ? .68 : .5), p.z], size: [p.r * 1.5, tall * (high ? .64 : 1), p.r * 1.5], yaw: 20 });
    }
    for (const [kind, rows] of kinds) group.add(boxes(rows, LOOK[kind] || LOOK.prop));
    for (const [kind, points] of flats) {
      const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(points, 3)); g.computeVertexNormals();
      group.add(new THREE.Mesh(g, new THREE.MeshLambertMaterial({ color: LOOK[kind] || LOOK.lot, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: kind === 'lot' || kind === 'green' ? 2 : 0 })));
    }
    put(group);
  }

  /** What the check has found stands red in its place. */
  function marks(rows) {
    if (bad) { scene.remove(bad); free(bad); }
    bad = rows.length ? boxes(rows, 0xff5a4a, { transparent: true, opacity: .38, depthWrite: false }) : null;
    if (bad) scene.add(bad);
    draw();
  }

  function render() {
    asked = 0;
    if (!me || !body || !canvas.isConnected || !start()) return;
    const w = canvas.clientWidth, h = canvas.clientHeight, ratio = Math.min(2, globalThis.devicePixelRatio || 1);
    if (!w || !h) return;
    if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) { renderer.setPixelRatio(ratio); renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); }
    const eyes = Math.max(.04, body.height * .93);
    camera.position.set(me.x, me.y + eyes, -me.z);
    camera.rotation.set(0, 0, 0); camera.rotateY(-me.yaw); camera.rotateX(pitch);
    renderer.render(scene, camera);
  }
  function draw() { if (!asked) asked = requestAnimationFrame(render); }

  function tick(now) {
    if (!going && !holding.size) { last = 0; return; }
    const dt = last ? Math.min(.1, (now - last) / 1000) : 0; last = now;
    if (going) {
      far += dt * body.speed * speed;
      const p = placeOn(way, far); if (!p) { going = false; return; }
      let turn = ((p.yaw - me.yaw + Math.PI * 3) % (Math.PI * 2)) - Math.PI;
      if (Math.abs(turn) > .004) turn *= Math.min(1, dt * 6 * Math.max(1, speed));
      me = { ...me, x: p.x, y: p.y, z: p.z, level: p.level, yaw: me.yaw + turn, on: null, stair: p.stair };
      if (p.done) going = false;
    } else {
      if (me.stair) me = { ...me, stair: '' };
      const turn = (holding.has('right') ? 1 : 0) - (holding.has('left') ? 1 : 0), on = (holding.has('on') ? 1 : 0) - (holding.has('back') ? 1 : 0);
      if (turn) me = { ...me, yaw: me.yaw + turn * dt * 2.2 };
      if (on) me = stepOf(me, on * dt * body.speed * speed, masks, plan);
    }
    render(); moved(me, going);
    requestAnimationFrame(tick);
  }
  const wake = () => { if (!last) { last = performance.now(); requestAnimationFrame(tick); } };

  const KEYS = { ArrowUp: 'on', KeyW: 'on', ArrowDown: 'back', KeyS: 'back', ArrowLeft: 'left', KeyA: 'left', ArrowRight: 'right', KeyD: 'right' };
  canvas.addEventListener('keydown', ev => { const k = KEYS[ev.code]; if (!k || !me || ev.ctrlKey || ev.metaKey) return; ev.preventDefault(); going = false; holding.add(k); wake(); });
  canvas.addEventListener('keyup', ev => { holding.delete(KEYS[ev.code]); });
  canvas.addEventListener('blur', () => holding.clear());
  let hand = null;
  canvas.addEventListener('pointerdown', ev => { hand = [ev.clientX, ev.clientY]; canvas.setPointerCapture(ev.pointerId); });
  canvas.addEventListener('pointermove', ev => { if (!hand || !me) return; me = { ...me, yaw: me.yaw - (ev.clientX - hand[0]) * .006 }; pitch = Math.max(-1.2, Math.min(1.2, pitch + (ev.clientY - hand[1]) * .005)); hand = [ev.clientX, ev.clientY]; draw(); moved(me, going); });
  for (const name of ['pointerup', 'pointercancel']) canvas.addEventListener(name, () => { hand = null; });
  for (const name of ['pointerup', 'pointercancel']) addEventListener(name, () => holding.clear());   // let go beside the button is let go too
  new ResizeObserver(draw).observe(canvas);

  return {
    canvas, house, district, marks, draw, look: render,
    get me() { return me; }, get going() { return going; }, get broken() { return broken; }, get far() { return far; },
    /** Who walks, over which squares and by which way. */
    be(who, over, inside, line) { body = who; masks = over; plan = inside; way = line; far = 0; going = false; },
    stand(place, yaw) { me = { on: null, stair: '', yaw: yaw ?? me?.yaw ?? 0, ...place }; pitch = 0; going = false; draw(); moved(me, false, true); },
    go() { if (!way.length) return; if (far >= way.at(-1).far) far = 0; if (!far) { const p = placeOn(way, .01); me = { x: p.x, y: p.y, z: p.z, level: p.level, yaw: p.yaw, on: null, stair: '' }; } pitch = 0; going = true; wake(); moved(me, true); },
    stop() { going = false; moved(me, false); },
    pace(v) { speed = v; },
    press(k, down) { if (!me) return; going = false; if (down) { holding.add(k); wake(); } else holding.delete(k); },
  };
}
