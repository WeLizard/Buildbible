// The window with an effect: the canvas, the camera, the hand of the person on a layer. What stands in it is drawing.mjs and stand.mjs.
import { frontOf, headOf, loadModel, disposeHierarchy, OrbitControls, THREE, wheelForThePage } from '/static/viewer3d.js';
import { Drawing, placeAt } from './drawing.mjs';
import { clamp } from './effect.mjs';
import { lightOf, shine } from './light.mjs';
import { Stand } from './stand.mjs';

export const HIGH = 9;   // how much of the scene fits into the height at the usual zoom, in its units
export const VIEWS = [['front', 'Спереди'], ['space', 'В пространстве'], ['side', 'Сбоку']];
const FROM = { front: [0, 0, 10], space: [7, 4, 12], side: [12, 2, 4] };

/** ``address(path)`` — where a picture of a layer is; ``grab(id)`` — a layer is taken by the hand (false keeps it still), ``drag(dx, dy)`` moves it from where
 *  it was, ``drop()`` lets it go; ``frame(seconds)`` comes before every picture and answers with what to draw: {time, held, stale}; ``turned`` — the person has turned the view;
 *  ``room()`` — how many pixels on the left are taken by something lying over the picture. */
export function effectView(host, { address, grab, drag, drop, frame, turned = () => {}, drawn = () => {}, room = () => 0 }) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, premultipliedAlpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.setClearColor(0x000000, 0);
  const canvas = renderer.domElement, scene = new THREE.Scene(), camera = new THREE.OrthographicCamera(-8, 8, HIGH / 2, -HIGH / 2, -50, 50), target = new THREE.Vector3();
  canvas.className = 'ef-canvas'; host.append(canvas);
  camera.position.set(...FROM.front);
  const lamp = new THREE.DirectionalLight(0xffffff, 2); lamp.position.set(-3, 4, 5);
  scene.add(new THREE.HemisphereLight(0xe4eefc, 0x202b36, 2), lamp);
  let stale = true, last = performance.now(), hand = null, going = 0, looks = 'front', gone = false, whole = false, taken = 0;   // whole — the camera stands as «fit» has put it
  const again = () => { stale = true; };
  const drawing = new Drawing(THREE, address, again), stand = new Stand(THREE, scene), ray = new THREE.Raycaster();
  stand.spot.add(drawing.root);
  const frameOf = l => stand.frameOf(l);

  // the lines through the middle and the floor under the effect
  const thin = new THREE.LineBasicMaterial({ color: 0x9aa5ad, transparent: true, opacity: 0.28, depthTest: false, depthWrite: false });
  const line = (...ends) => { const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints(ends.map(e => new THREE.Vector3(...e))), thin); l.renderOrder = -100000; return l; };
  const guides = new THREE.Group(), cross = new THREE.Group(), net = new THREE.GridHelper(16, 32, 0x39505d, 0x25343e);
  cross.add(line([-20, 0, 0], [20, 0, 0]), line([0, -20, 0], [0, 20, 0])); net.renderOrder = -100001; net.material.depthWrite = false; net.material.transparent = true;
  guides.add(cross, net); scene.add(guides); guides.visible = false;

  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = false; controls.minZoom = 0.1; controls.maxZoom = 8; controls.zoomSpeed = 1.4;
  controls.addEventListener('change', again);
  controls.addEventListener('start', () => { going = 1; whole = false; });
  controls.addEventListener('end', () => { going = 0; });
  controls.addEventListener('change', () => { if (going && looks !== 'free' && !straight()) { looks = 'free'; turned(); } dress(); });
  const straight = () => { const now = camera.position.clone().sub(controls.target).normalize(); return looks in FROM && now.dot(new THREE.Vector3(...FROM[looks]).normalize()) > 0.99999; };
  const freeWheel = wheelForThePage(host);

  function dress() { net.visible = stand.kind === 'none' && Math.abs(camera.position.y - controls.target.y) > 0.5; }
  function resize() {
    const w = Math.max(1, host.clientWidth), h = Math.max(1, host.clientHeight);
    camera.left = -HIGH * w / h / 2; camera.right = -camera.left;
    taken = Math.min(room(), w / 2); camera.setViewOffset(w, h, -taken / 2, 0, w, h);   // the middle of the picture is the middle of what is free
    renderer.setSize(w, h, false); canvas.style.width = `${w}px`; canvas.style.height = `${h}px`;
    stale = true;
    if (whole) fit();
  }
  const watch = new ResizeObserver(resize); watch.observe(host); resize();

  /** The whole of the effect in the window, through all its life. */
  function fit() {
    const points = drawing.reach(frameOf), figure = stand.bounds();
    if (!figure.isEmpty()) points.push(figure.min.clone(), figure.max.clone());
    if (!points.length) points.push(new THREE.Vector3(-4, -2, 0), new THREE.Vector3(4, 2, 0));
    const away = camera.position.clone().sub(controls.target);
    new THREE.Box3().setFromPoints(points).getCenter(target);
    controls.target.copy(target); camera.position.copy(target).add(away); camera.lookAt(target); camera.updateMatrixWorld();
    const back = camera.quaternion.clone().invert(), wide = new THREE.Box3().setFromPoints(points.map(p => p.clone().sub(target).applyQuaternion(back))).getSize(new THREE.Vector3());
    camera.zoom = clamp(Math.min((camera.right - camera.left) * (1 - taken / Math.max(1, host.clientWidth)) / Math.max(1, wide.x), HIGH / Math.max(1, wide.y)) / 1.2, 0.1, 8);
    camera.updateProjectionMatrix(); controls.update(); stale = whole = true;
  }

  function tick(now) {
    if (gone) return;
    requestAnimationFrame(tick);
    const dt = Math.min(0.05, (now - last) / 1000); last = now;
    const want = frame(dt);
    if (!want || !(want.stale || stale)) return;   // a still picture is not painted sixty times a second
    stale = false;
    paint(want.time, want.held);
  }
  let afterPaint, light = null; const kept = {};
  function paint(time, held = null) {
    camera.updateMatrixWorld();
    drawing.draw(time, camera, { frameOf, solid: stand.kind !== 'none', held });
    shine(THREE, renderer, scene, camera, light, kept);
    drawn(); afterPaint?.();
  }
  requestAnimationFrame(tick);

  // ---- the hand on a layer ----
  const pointOf = ev => { const r = canvas.getBoundingClientRect(); return new THREE.Vector2((ev.clientX - r.left) / r.width * 2 - 1, 1 - (ev.clientY - r.top) / r.height * 2); };
  /** The point of the plane of a layer under the pointer, in the numbers of the layer. */
  function under(ev, layer) {
    ray.setFromCamera(pointOf(ev), camera);
    const frame = frameOf(layer), plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0).applyMatrix4(frame.matrixWorld), hit = ray.ray.intersectPlane(plane, new THREE.Vector3());
    return hit && frame.worldToLocal(hit);
  }
  host.addEventListener('pointerdown', ev => {
    if (ev.button !== 0 || ev.target !== canvas || hand) return;
    ray.setFromCamera(pointOf(ev), camera);
    const id = drawing.hit(ray), layer = id && drawing.layers.find(l => l.id === id), from = layer && under(ev, layer);
    if (!from || grab(id) === false) return;
    controls.enabled = false;   // this press is for the layer, the view stays
    hand = { id: ev.pointerId, layer, from };
    canvas.setPointerCapture(ev.pointerId);
  }, true);
  canvas.addEventListener('pointermove', ev => { if (hand?.id !== ev.pointerId) return; const to = under(ev, hand.layer); if (to) drag(to.x - hand.from.x, to.y - hand.from.y); });
  const free = lost => ev => { if (hand?.id !== ev.pointerId) return; hand = null; controls.enabled = true; drop(lost); };
  canvas.addEventListener('pointerup', free(false)); canvas.addEventListener('pointercancel', free(true));

  let asked = 0;
  return {
    canvas, stand, again,
    set afterPaint(fn) { afterPaint = fn; },
    // Freeze the camera and assets, never draw the guide grid, reference video or test model.
    async capture(effect, consume) {
      if (stand.kind !== 'none') throw new Error('Для атласа выключите стенд, чтобы сохранить эффект без модели');
      const cam = camera.clone(), world = new THREE.Scene();
      const art = new Drawing(THREE, address, () => {});
      world.add(art.root, ...scene.children.filter(n => n.isLight).map(n => n.clone()));
      const pivot = new THREE.Vector3().project(cam);
      let output; const own = {}, glow = lightOf(effect); art.hdr = Boolean(glow);
      try {
        await art.take(effect);
        if (art.lost.length) throw new Error('Не найдены картинки: ' + art.lost.join(', '));
        output = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
        const scale = Math.min(1, 1536 / Math.max(canvas.width, canvas.height));
        output.setSize(Math.max(1, Math.round(canvas.width * scale)), Math.max(1, Math.round(canvas.height * scale)), false);
        return await consume(t => {
          art.draw(t, cam); shine(THREE, output, world, cam, glow, own);
          return output.domElement;
        }, { x: (1 + pivot.x) / 2, y: (1 - pivot.y) / 2 });
      } finally { art.dispose(); own.light?.dispose(); output?.dispose(); output?.forceContextLoss(); }
    },
    get looks() { return looks; },
    get lost() { return drawing.lost; },
    async take(effect) { light = lightOf(effect); drawing.hdr = Boolean(light); stand.take(effect); await drawing.take(effect); stale = true; },
    paint,
    guides(on) { guides.visible = on; dress(); stale = true; },
    dress,
    look(id) {
      if (!FROM[id]) return;
      looks = id;
      controls.target.copy(target); camera.position.set(...FROM[id]).add(target); controls.update(); dress(); stale = true;
    },
    fit, resize,
    /** A point of a layer on the screen, in the pixels of the window. */
    onScreen(layer, x, y, z = 0) {
      const p = frameOf(layer).localToWorld(new THREE.Vector3(x, y, z)).project(camera);
      return { x: (p.x + 1) / 2 * host.clientWidth, y: (1 - p.y) / 2 * host.clientHeight };
    },
    under, placeAt,
    /** A model of the project on the stand; null — the dummy. */
    async figure(url, ext, resource) {
      const mine = ++asked;
      const got = url ? await loadModel(url, ext, resource) : null;
      if (mine !== asked || gone) { if (got) disposeHierarchy(got.root); return false; }
      let was = null;
      try { was = got ? stand.put(got.root, { front: frontOf(got.root), head: headOf(got.root) }) : stand.put(null); } catch (e) { if (got) disposeHierarchy(got.root); throw e; }
      if (was) disposeHierarchy(was);
      got?.ready?.then(again); stale = true;
      return true;
    },
    dispose() { gone = true; watch.disconnect(); freeWheel(); controls.dispose(); drawing.dispose(); if (stand.model) disposeHierarchy(stand.model); kept.light?.dispose(); renderer.dispose(); canvas.remove(); },
  };
}
