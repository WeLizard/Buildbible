// The window with an effect: the canvas, the camera, the hand of the person on a layer. What stands in it is drawing.mjs and stand.mjs.
import { frontOf, headOf, loadModel, disposeHierarchy, OrbitControls, THREE, wheelForThePage } from '/static/viewer3d.js';
import { actorOf } from './actor.mjs';
import { airOf } from './bend.mjs';
import { cameraAt, Eye, Ghost, poseFrom } from './camera.mjs';
import { Drawing, placeAt } from './drawing.mjs';
import { clamp } from './effect.mjs';
import { Around } from './lamps.mjs';
import { groundOfPage } from './ground.mjs';
import { groundOf, lightOf, shine } from './light.mjs';
import { Programs } from './programs.mjs';
import { Shot } from './shot.mjs';
import { Stand } from './stand.mjs';

export const HIGH = 9;   // how much of the scene fits into the height at the usual zoom, in its units
export const VIEWS = [['front', 'Спереди'], ['space', 'В пространстве'], ['side', 'Сбоку']];
const FROM = { front: [0, 0, 10], space: [7, 4, 12], side: [12, 2, 4] };

/** ``address(path)`` — where a picture of a layer is; ``grab(id)`` — a layer is taken by the hand (false keeps it still), ``drag(dx, dy)`` moves it from where
 *  it was, ``drop()`` lets it go; ``frame(seconds)`` comes before every picture and answers with what to draw: {time, held, stale}; ``turned`` — the person has turned the view;
 *  ``room()`` — how many pixels on the left are taken by something lying over the picture; ``lens`` — the camera of the effect: {shape() — of its picture, floor() — whether it is shown, chosen(),
 *  begin() → its pose or null when it may not be moved, move(values), done(lost)}. */
export function effectView(host, { address, grab, drag, drop, frame, turned = () => {}, drawn = () => {}, room = () => 0, lens }) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, premultipliedAlpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.setClearColor(0x000000, 0);
  const canvas = renderer.domElement, scene = new THREE.Scene(), camera = new THREE.OrthographicCamera(-8, 8, HIGH / 2, -HIGH / 2, -50, 50), target = new THREE.Vector3();
  canvas.className = 'ef-canvas'; host.append(canvas);
  camera.position.set(...FROM.front);
  const lamp = new THREE.DirectionalLight(0xffffff, 2); lamp.position.set(-3, 4, 5);
  const sky = new THREE.HemisphereLight(0xe4eefc, 0x202b36, 2), around = new Around(THREE, scene);   // around — what the effect itself lights the stand with
  scene.add(sky, lamp);
  let stale = true, last = performance.now(), hand = null, going = 0, looks = 'front', gone = false, whole = false, taken = 0;   // whole — the camera stands as «fit» has put it
  const again = () => { stale = true; };
  const drawing = new Drawing(THREE, address, again), stand = new Stand(THREE, scene), ray = new THREE.Raycaster();
  stand.spot.add(drawing.root); drawing.warms = true;
  const frameOf = l => stand.frameOf(l);
  const eye = new Eye(THREE), ghost = new Ghost(THREE, scene); let effect = null;
  const through = () => looks === 'camera' && Boolean(effect?.camera), seen = () => (through() ? eye.cam : camera);   // what the window is looked at by

  // the lines through the middle and the floor under the effect
  const thin = new THREE.LineBasicMaterial({ color: 0x9aa5ad, transparent: true, opacity: 0.28, depthTest: false, depthWrite: false });
  const line = (...ends) => { const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints(ends.map(e => new THREE.Vector3(...e))), thin); l.renderOrder = -100000; return l; };
  const guides = new THREE.Group(), cross = new THREE.Group(), net = new THREE.GridHelper(16, 32, 0x39505d, 0x25343e);
  cross.add(line([-20, 0, 0], [20, 0, 0]), line([0, -20, 0], [0, 20, 0])); net.renderOrder = -100001; net.material.depthWrite = false; net.material.transparent = true;
  guides.add(cross); scene.add(guides, net); net.visible = false; guides.visible = false;

  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = false; controls.minZoom = 0.1; controls.maxZoom = 8; controls.zoomSpeed = 1.4;
  controls.addEventListener('change', again);
  controls.addEventListener('start', () => { going = 1; whole = false; });
  controls.addEventListener('end', () => { going = 0; });
  controls.addEventListener('change', () => { if (going && looks !== 'free' && !straight()) { looks = 'free'; turned(); } dress(); });
  const straight = () => { const now = camera.position.clone().sub(controls.target).normalize(); return looks in FROM && now.dot(new THREE.Vector3(...FROM[looks]).normalize()) > 0.99999; };
  const freeWheel = wheelForThePage(host);

  /** The floor is what depth is seen by: through the camera it takes the place of the flat net behind the picture. */
  function dress() { net.visible = stand.kind === 'none' && (through() ? lens.floor() : guides.visible && Math.abs(camera.position.y - controls.target.y) > 0.5); }
  function resize() {
    const w = Math.max(1, host.clientWidth), h = Math.max(1, host.clientHeight);
    camera.left = -HIGH * w / h / 2; camera.right = -camera.left;
    taken = Math.min(room(), w / 2); camera.setViewOffset(w, h, -taken / 2, 0, w, h);   // the middle of the picture is the middle of what is free
    renderer.setSize(w, h, false); canvas.style.width = `${w}px`; canvas.style.height = `${h}px`;
    stale = true;
    if (whole) fit();
  }
  const watch = new ResizeObserver(resize); watch.observe(host); resize();

  /** Puts a camera before the middle of ``points``, as near as all of them are seen; the way it looks from stays. → that middle.
   *  ``share`` — how much of the width is free. */
  function before(cam, points, share = 1) {
    if (!points.length) points.push(new THREE.Vector3(-4, -2, 0), new THREE.Vector3(4, 2, 0));
    const away = camera.position.clone().sub(controls.target), middle = new THREE.Box3().setFromPoints(points).getCenter(new THREE.Vector3());
    cam.position.copy(middle).add(away); cam.lookAt(middle); cam.updateMatrixWorld();
    const back = cam.quaternion.clone().invert(), wide = new THREE.Box3().setFromPoints(points.map(p => p.clone().sub(middle).applyQuaternion(back))).getSize(new THREE.Vector3());
    cam.zoom = clamp(Math.min((cam.right - cam.left) * share / Math.max(0.3, wide.x), HIGH / Math.max(0.3, wide.y)) / 1.1, 0.1, 8);
    cam.updateProjectionMatrix();
    return middle;
  }
  const free = () => 1 - taken / Math.max(1, host.clientWidth);
  /** The whole of the effect in the window, through all its life. */
  function fit() {
    const points = drawing.reach(frameOf), figure = stand.bounds();
    if (!figure.isEmpty()) points.push(figure.min.clone(), figure.max.clone());
    if (effect?.camera && lens.chosen()) points.push(...ghost.stands(effect));
    target.copy(before(camera, points, free())); controls.target.copy(target);
    controls.update(); stale = whole = true;
  }
  /** The effect by itself for a file (shot.mjs): without the stand, the lines and the video beside. */
  async function shot(effect) {
    const cam = camera.clone(), world = new THREE.Scene(), art = new Drawing(THREE, address, () => {});
    const hang = { spot: new THREE.Group(), surface: new THREE.Group() }, at = l => (stand.frameOf(l) === stand.surface ? hang.surface : hang.spot);
    for (const [id, group] of Object.entries(hang)) { stand[id].matrixWorld.decompose(group.position, group.quaternion, group.scale); world.add(group); }
    world.updateMatrixWorld(true);
    hang.spot.add(art.root); world.add(sky.clone(), lamp.clone());
    try {
      art.hdr = Boolean(lightOf(effect)); await art.take(effect); await art.moves;
      if (art.lost.length) throw new Error('Не найдены картинки: ' + art.lost.join(', '));
    } catch (e) { art.dispose(); throw e; }
    const made = new Shot(THREE, { art, world, cam, effect, frameOf: at }), own = new Eye(THREE);
    const stood = new Map();
    /** ``how`` — «all»: the whole effect in the picture; «scene»: what the window shows, whatever the shape of the picture is; «camera»: as the camera of the effect goes. */
    made.aim = (width, height, how) => {
      made.cam = how === 'camera' ? own.cam : cam; made.pose = how === 'camera' ? t => own.put(cameraAt(effect, t), t, width / height) : null;
      if (made.pose) { made.pose(0); made.size(width, height); return; }
      cam.copy(camera); cam.clearViewOffset(); cam.left = -HIGH * width / height / 2; cam.right = -cam.left;
      if (how === 'all') {
        // the reach counts the way of the last spark, seen or not: the effect is played once, small, and what is drawn is what fills the picture
        before(cam, art.reach(at));
        const shape = (width / height).toFixed(2);
        if (!stood.has(shape)) stood.set(shape, made.inked(width / height));
        const ink = stood.get(shape);
        if (ink) {
          const w = (cam.right - cam.left) / cam.zoom, h = HIGH / cam.zoom;
          cam.translateX(((ink.left + ink.right) / 2 - 0.5) * w); cam.translateY((0.5 - (ink.top + ink.bottom) / 2) * h);
          cam.zoom = clamp(cam.zoom / Math.max(ink.right - ink.left, ink.bottom - ink.top, 0.05) / 1.12, 0.1, 40); cam.updateProjectionMatrix(); cam.updateMatrixWorld();
        }
      }
      else { cam.zoom *= Math.min(1, width / height / (host.clientWidth * free() / Math.max(1, host.clientHeight))); cam.updateProjectionMatrix(); }
      made.size(width, height);
    };
    return made;
  }

  function tick(now) {
    if (gone) return;
    requestAnimationFrame(tick);
    const dt = Math.min(0.05, (now - last) / 1000); last = now;
    const want = frame(dt);
    if (!want || !(want.stale || stale)) return;   // a still picture is not painted sixty times a second
    if (drawing.waits) { stale = true; return; }
    stale = false;
    paint(want.time, want.held);
  }
  let afterPaint, light = null; const kept = {}, programs = new Programs(THREE, renderer), behind = groundOfPage(THREE, host);
  /** A new layer comes to the scene when the card is ready to draw it: the page and all that is there go on meanwhile. */
  async function warm() {
    const cold = drawing.cold; if (!cold.length) return;
    await programs.build(scene, seen(), groundOf(THREE, renderer, light, kept), () => !gone, airOf(THREE, renderer, drawing.bending, kept));
    drawing.warmed(cold); stale = true;
  }
  function paint(time, held = null) {
    if (stand.kind === 'character' && actor) { facing(); actor.pose(time); }
    camera.updateMatrixWorld();
    if (through()) eye.put(cameraAt(effect, time), time, lens.shape(), { width: host.clientWidth, height: host.clientHeight, taken });
    if (effect?.camera && !through() && lens.chosen()) ghost.show(effect, time, lens.shape()); else ghost.hide();
    drawing.draw(time, seen(), { frameOf, solid: stand.kind !== 'none', held }); around.set(drawing.lamps.list);
    const air = airOf(THREE, renderer, drawing.bends, kept, stand.kind !== 'none');
    shine(THREE, renderer, scene, seen(), light, kept, { air }); air?.page(behind.picture(canvas.width, canvas.height));
    drawn(); afterPaint?.();
  }
  requestAnimationFrame(tick);

  // ---- the hand on a layer ----
  let aimed = null, rolled = 0;
  const pointOf = ev => { const r = canvas.getBoundingClientRect(); return new THREE.Vector2((ev.clientX - r.left) / r.width * 2 - 1, 1 - (ev.clientY - r.top) / r.height * 2); };
  /** The group whose numbers are those of a layer: what the keys of the whole effect have moved is moved with it. */
  const placed = layer => (layer ? drawing.carrier(frameOf(layer)) : frameOf(null));
  /** The point of the plane of a layer under the pointer, in the numbers of the layer. */
  function under(ev, layer) {
    ray.setFromCamera(pointOf(ev), seen());
    const frame = placed(layer), plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0).applyMatrix4(frame.matrixWorld), hit = ray.ray.intersectPlane(plane, new THREE.Vector3());
    return hit && frame.worldToLocal(hit);
  }
  host.addEventListener('pointerdown', ev => {
    if (ev.target !== canvas || hand || aimed) return;
    ray.setFromCamera(pointOf(ev), seen());
    if (through() && (ev.button !== 0 || ev.shiftKey || lens.chosen() || !drawing.hit(ray))) {
      const pose = lens.begin();
      if (pose) { aimed = { id: ev.pointerId, x: ev.clientX, y: ev.clientY, pose, slides: ev.button !== 0 || ev.shiftKey, moved: false }; canvas.setPointerCapture(ev.pointerId); }
      return;
    }
    if (ev.button !== 0) return;
    const id = drawing.hit(ray), layer = id && drawing.layers.find(l => l.id === id), from = layer && under(ev, layer);
    if (!from || grab(id) === false) return;
    controls.enabled = false;   // this press is for the layer, the view stays
    hand = { id: ev.pointerId, layer, from };
    canvas.setPointerCapture(ev.pointerId);
  }, true);
  canvas.addEventListener('pointermove', ev => {
    if (aimed?.id === ev.pointerId) { aimTo(ev.clientX - aimed.x, ev.clientY - aimed.y); return; }
    if (hand?.id !== ev.pointerId) return;
    const to = under(ev, hand.layer); if (to) drag(to.x - hand.from.x, to.y - hand.from.y);
  });
  const loose = lost => ev => {
    if (aimed?.id === ev.pointerId) { const was = aimed; aimed = null; if (was.moved) lens.done(lost); return; }
    if (hand?.id !== ev.pointerId) return;
    hand = null; controls.enabled = !through(); drop(lost);
  };
  canvas.addEventListener('pointerup', loose(false)); canvas.addEventListener('pointercancel', loose(true));

  // ---- the hand on the camera: as in any window with a model, but what moves is the lens of the effect ----
  function aimTo(dx, dy) {
    if (!aimed.moved && Math.hypot(dx, dy) < 3) return;
    aimed.moved = true; const { pose } = aimed, by = 180 / Math.max(1, host.clientHeight);
    if (aimed.slides) { const go = eye.pulled(pose, dx, dy, host.clientHeight); lens.move({ x: pose.x + go.x, y: pose.y + go.y, z: pose.z + go.z }); }
    else lens.move({ around: pose.around - dx * by, rise: clamp(pose.rise + dy * by, -89, 89) });
  }
  canvas.addEventListener('wheel', ev => {
    if (!through()) return;
    ev.preventDefault(); const pose = !aimed && lens.begin(); if (!pose) return;
    lens.move({ away: clamp(pose.away * Math.exp(ev.deltaY * (ev.deltaMode ? 16 : 1) * 0.0011), 0.1, 2000) });
    clearTimeout(rolled); rolled = setTimeout(() => lens.done(false), 300);
  }, { passive: false });
  canvas.addEventListener('contextmenu', ev => { if (through()) ev.preventDefault(); });

  let asked = 0, actor = null;
  const facing = () => { if (actor) stand.figure.getWorldDirection(actor.front); };
  return {
    canvas, stand, again,
    /** The figure on the stand as one that can move; null — it has no skeleton, or the dummy stands there. */
    get actor() { return actor; },
    /** Where a place of its body is at every second asked for, in the numbers of the group a layer hangs in. */
    ways(place) { const now = { t: null, at: null }; facing(); return (t, l) => { if (now.t !== t) { actor.pose(t); now.t = t; now.at = actor.where(place); } return frameOf(l).worldToLocal(now.at.clone()); }; },
    set afterPaint(fn) { afterPaint = fn; },
    // Freeze the camera and assets, never draw the guide grid, reference video or test model.
    async capture(effect, consume) {
      if (stand.kind !== 'none') throw new Error('Для атласа выключите стенд, чтобы сохранить эффект без модели');
      const own = through(), width = own ? canvas.height * lens.shape() : canvas.width, scale = Math.min(1, 1536 / Math.max(width, canvas.height)), made = await shot(effect);
      try {
        const size = [width, canvas.height].map(n => Math.max(1, Math.round(n * scale)));
        if (own) made.aim(...size, 'camera'); else made.size(...size);
        const pivot = new THREE.Vector3().project(made.cam);
        return await consume(t => made.frame(t), { x: (1 + pivot.x) / 2, y: (1 - pivot.y) / 2 });
      } finally { made.dispose(); }
    },
    shot,
    get looks() { return looks; },
    /** The shape of the picture the window shows, width by height. */
    get shape() { return through() ? lens.shape() : canvas.width / canvas.height; },
    /** Where the picture of the camera lies in the window; null — the window is not looked at by it. */
    get frame() { return through() ? eye.frame : null; },
    /** What a camera has to be told to begin where the person looks from now, and to have the whole effect before it. */
    pose: () => poseFrom(controls.target, camera.position.clone().sub(controls.target), HIGH / camera.zoom),
    whole: pose => eye.around(pose, drawing.reach(frameOf), lens.shape()),
    get lost() { return drawing.lost; },
    async take(said) { effect = said; light = lightOf(effect); drawing.hdr = Boolean(light); stand.take(effect); const dressed = drawing.take(effect); await Promise.all([dressed, warm()]); stale = true; },
    paint,
    guides(on) { guides.visible = on; dress(); stale = true; },
    dress,
    /** How light it is where the stand is: 1 — by day, 0 — only what the effect itself throws. */
    day(much) { sky.intensity = lamp.intensity = 2 * much; stale = true; },
    look(id) {
      if (!FROM[id] && id !== 'camera') return;
      looks = id; controls.enabled = id !== 'camera'; stale = true;
      if (id === 'camera') { dress(); return; }
      controls.target.copy(target); camera.position.set(...FROM[id]).add(target); controls.update(); dress(); stale = true;
    },
    fit, resize,
    /** The hand has put something elsewhere: the view stays where it is, even when the window changes. */
    still() { whole = false; },
    /** A point of a layer on the screen, in the pixels of the window. */
    onScreen(layer, x, y, z = 0) {
      const p = placed(layer).localToWorld(new THREE.Vector3(x, y, z));
      if (through() && p.clone().applyMatrix4(eye.cam.matrixWorldInverse).z > -0.05) return { x: -9999, y: -9999 };   // it is behind the one who looks
      p.project(seen());
      return { x: (p.x + 1) / 2 * host.clientWidth, y: (1 - p.y) / 2 * host.clientHeight };
    },
    under, placeAt,
    /** Where the pointer is on the plane that looks at the viewer and goes through the point ``p``: from any side a thing is drawn where it is seen. */
    across(ev, layer, p) {
      ray.setFromCamera(pointOf(ev), seen());
      const frame = placed(layer), at = frame.localToWorld(new THREE.Vector3(p.x, p.y, p.z)), hit = ray.ray.intersectPlane(new THREE.Plane().setFromNormalAndCoplanarPoint(seen().getWorldDirection(new THREE.Vector3()), at), new THREE.Vector3());
      return hit && frame.worldToLocal(hit);
    },
    /** A model of the project on the stand; null — the dummy. */
    async figure(url, ext, resource) {
      const mine = ++asked;
      const got = url ? await loadModel(url, ext, resource) : null;
      if (mine !== asked || gone) { if (got) disposeHierarchy(got.root); return false; }
      let was = null, alive = null;
      try { alive = got && await actorOf(got.root, got.clips); } catch (e) { disposeHierarchy(got.root); throw e; }
      if (mine !== asked || gone) { if (got) disposeHierarchy(got.root); return false; }
      try { was = got ? stand.put(got.root, { front: frontOf(got.root), head: headOf(got.root) }) : stand.put(null); } catch (e) { if (got) disposeHierarchy(got.root); throw e; }
      if (was) disposeHierarchy(was);
      actor?.dispose(); actor = alive;
      got?.ready?.then(again); stale = true;
      return true;
    },
    dispose() { gone = true; watch.disconnect(); freeWheel(); controls.dispose(); clearTimeout(rolled); ghost.dispose(); drawing.dispose(); actor?.dispose(); if (stand.model) disposeHierarchy(stand.model); kept.light?.dispose(); kept.air?.dispose(); behind.dispose(); programs.dispose(); renderer.dispose(); canvas.remove(); },
  };
}
