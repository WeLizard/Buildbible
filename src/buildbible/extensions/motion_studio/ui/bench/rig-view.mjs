import { heightOnRay, projectPoint, rigGizmos } from './rig-gizmos.mjs';

// A viewport of the bench's Stage3D. Screen drags use the camera plane through the actual handle.
export function rigView({ THREE: T, OrbitControls, el, stage, node, change, select, state }) {
  const view = { el: node, prepare };
  const handles = new Map(), ray = new T.Raycaster();
  const gizmos = rigGizmos({ T, node, begin });
  let orbit, half, fovAtFrame, drag, painted, hidden = false, aspectAtFrame = 1;
  function locked(handle, turn, points) {
    if (handle.mode === 'ik') return turn ? handle.pin.orientation : handle.pin.position;
    if (!handle.limb) return false;
    const pin = points.find(h => h.id === handle.limb)?.pin;
    return Boolean(pin?.position || pin?.orientation);
  }
  function useCamera(camera) {
    orbit?.dispose();
    view.camera = camera;
    orbit = new OrbitControls(camera, node);
    orbit.enableDamping = false;
    orbit.enabled = !hidden;
    fovAtFrame = camera.fov;
  }
  function prepare(ratio) {
    const c = view.camera;
    if (!orbit || !(ratio > 0) || !Number.isFinite(ratio)) return;
    const fit = Math.max(1, aspectAtFrame / ratio);
    if (c.isOrthographicCamera) {
      const height = half * fit;
      c.left = -height * ratio; c.right = height * ratio; c.top = height; c.bottom = -height;
    } else {
      c.aspect = ratio;
      c.fov = 360 / Math.PI * Math.atan(Math.tan(fovAtFrame * Math.PI / 360) * fit);
    }
    c.updateProjectionMatrix(); orbit.update(); c.updateMatrixWorld();
    if (hidden) return;
    const { perf, pose, selected, face, points, scope, turn } = state();
    if (!pose) return;
    const w = node.clientWidth, hgt = node.clientHeight;
    if (w < 2 || hgt < 2) return;
    const signature = [pose, points, selected, face, scope, turn, drag, w, hgt, ...c.projectionMatrix.elements, ...c.matrixWorld.elements];
    if (signature.every((value, i) => value === painted?.[i])) return;
    painted = signature;
    const present = new Set(), items = [];
    const group = h => h?.area || h?.limb || (h?.mode === 'ik' ? h.id : h?.kind);
    const area = group(points.find(h => h.id === selected) || pose.profile.face.find(h => h.id === selected));
    for (const h of points) {
      if ((h.region === 'face') !== face) continue;
      if (h.id !== selected) {
        if (scope === 'one' || (scope === 'area' && group(h) !== area)) continue;
        if (scope === 'all' && (!face && h.mode === 'fk' && h.id.startsWith('fk:') || h.mode === 'morph' && !h.drag)) continue;
      }
      if (!h.actualPosition || h.actualPosition.some(x => !Number.isFinite(x))) continue;
      const center = projectPoint(new T.Vector3().fromArray(h.actualPosition), c, w, hgt);
      if (!center || center.x < 0 || center.x > w || center.y < 0 || center.y > hgt) continue;
      present.add(h.id);
      if (!handles.has(h.id)) {
        const button = el('button', { type: 'button', class: 'rb-handle', 'data-control': h.id, 'aria-label': h.label,
          title: h.label, on: { pointerdown: e => begin(e, h.id), click: e => { if (!hidden && !e.detail) select(h.id); } } });
        handles.set(h.id, button); node.append(button);
      }
      const button = handles.get(h.id), held = h.pin.position || h.pin.orientation, active = h.id === selected;
      const blocked = locked(h, active && turn, points);
      button.style.left = `${center.x}px`; button.style.top = `${center.y}px`;
      button.setAttribute('aria-pressed', String(active));
      button.classList.toggle('is-held', held);
      button.classList.toggle('is-selected', active);
      button.classList.toggle('is-blocked', blocked);
      button.classList.toggle('is-short', !h.residual.reached);
      button.classList.toggle('is-face', face);
      items.push({ h, center, held, active, blocked });
    }
    for (const [id, b] of handles) if (!present.has(id)) { b.remove(); handles.delete(id); }
    gizmos.paint({ camera: c, perf, items, drag, w, h: hgt, face });
  }
  function frame(side = 'free') {
    const { perf, face, pose } = state();
    if (!perf || !pose) return;
    end();
    const c = side === 'free' ? new T.PerspectiveCamera(36) : new T.OrthographicCamera();
    const h = perf.height || 1, box = new T.Box3();
    const positions = pose.handles().filter(a => (a.region === 'face') === face && a.actualPosition)
      .map(a => new T.Vector3().fromArray(a.actualPosition));
    const spot = face && !positions.length && perf.faceSpot();
    if (spot) positions.push(perf.bones[spot.bone].localToWorld(spot.at.clone()));
    if (!face || !positions.length) {
      const outline = perf.outline();
      for (const [i, local] of outline) positions.push(local.clone().applyMatrix4(perf.bones[i].matrixWorld));
      if (!outline.length) positions.push(...perf.restWorld);
    }
    box.setFromPoints(positions);
    const at = box.getCenter(new T.Vector3());
    const aspect = Math.max(.1, node.clientWidth / Math.max(1, node.clientHeight));
    aspectAtFrame = aspect;
    const dir = perf.facing().normalize();
    if (side === 'top') { c.up.copy(dir).negate(); dir.set(0, 1, 0); }
    else if (side === 'side') dir.applyAxisAngle(new T.Vector3(0, 1, 0), Math.PI / 2);
    else if (side === 'free') { dir.applyAxisAngle(new T.Vector3(0, 1, 0), 0.32); dir.y += face ? 0.035 : 0.12; dir.normalize(); }
    const right = c.up.clone().cross(dir).normalize(), up = dir.clone().cross(right);
    let sideways = 0, vertical = 0, depth = 0;
    for (const position of positions) {
      const offset = position.clone().sub(at);
      sideways = Math.max(sideways, Math.abs(offset.dot(right)));
      vertical = Math.max(vertical, Math.abs(offset.dot(up)));
      depth = Math.max(depth, offset.dot(dir));
    }
    // The points framing the face lie on the brows and lips, not the silhouette.
    // Leave room for cheeks and chin, including on broad non-human heads.
    half = face ? Math.max(h * .105, spot?.size || 0, vertical * 1.68, sideways * 1.88 / aspect)
      : Math.max(h * .6, vertical * 1.14, sideways * 1.22 / aspect);
    c.near = h / 1000; c.far = h * 100;
    c.position.copy(at).addScaledVector(dir, c.isOrthographicCamera ? 4 * h : half / Math.tan(c.fov * Math.PI / 360) + depth);
    useCamera(c);
    orbit.target.copy(at); prepare(aspect);
  }
  function pointerRay(e) {
    const r = node.getBoundingClientRect();
    ray.setFromCamera(new T.Vector2((e.clientX - r.left) * 2 / r.width - 1, 1 - (e.clientY - r.top) * 2 / r.height), view.camera);
    return ray.ray;
  }
  function begin(e, id, axis) {
    if (e.button || drag || hidden) return;
    // Pointer capture prevents the browser's usual blur. Commit an unfinished
    // numeric edit before reading the handle position and drag basis.
    const active = node.ownerDocument.activeElement;
    if (active?.matches('.rb-axis input[type=number]')) active.blur();
    e.preventDefault(); e.stopPropagation();
    const { pose, selected, turn, points } = state(), h = points.find(a => a.id === id);
    if (!h) return;
    const turning = turn && id === selected && h.mode === 'ik';
    if (locked(h, turning, points)) { select(id); return; }
    const actualOrigin = new T.Vector3().fromArray(h.actualPosition);
    const origin = h.residual.reached ? new T.Vector3().fromArray(h.position) : actualOrigin;
    const plane = new T.Plane().setFromNormalAndCoplanarPoint(view.camera.getWorldDirection(new T.Vector3()), origin);
    const pointer = pointerRay(e), height = axis === 'y' ? heightOnRay(pointer, origin) : null;
    const start = pointer.intersectPlane(plane, new T.Vector3());
    if (!start || axis === 'y' && height === null) return;
    // Committing a different morph may replace the button in selection-only mode.
    // Keep the entire gesture on the stable viewport that owns move/end.
    node.setPointerCapture(e.pointerId);
    select(id); orbit.enabled = false; pose.begin();
    drag = { id, pose, h, start, origin, actualOrigin, plane, height, turn: turning, x: e.clientX, y: e.clientY, pointer: e.pointerId };
  }
  function move(e) {
    if (!drag || drag.pointer !== e.pointerId) return;
    const { pose, id, plane, start, origin, h, x, y, turn, height } = drag;
    const dx = (e.clientX - x) / node.clientWidth, dy = (y - e.clientY) / node.clientHeight;
    if (h.mode === 'fk' || turn) {
      // A full viewport spans half a turn. This is a pointer scale, not a joint law.
      const axis = new T.Vector3(-dy, dx, 0).normalize().applyQuaternion(view.camera.quaternion);
      const q = new T.Quaternion().setFromAxisAngle(axis, Math.PI * Math.hypot(dx, dy));
      change(pose.rotate(id, q.multiply(new T.Quaternion().fromArray(h.rotation)).toArray()), true);
    } else if (height !== null) {
      const next = heightOnRay(pointerRay(e), origin);
      if (next !== null) change(pose.move(id, [origin.x, origin.y + next - height, origin.z]), true);
    } else {
      const to = pointerRay(e).intersectPlane(plane, new T.Vector3());
      if (to) change(pose.move(id, to.sub(start).add(origin).toArray()), true);
    }
  }
  function end(e) {
    if (!drag || e && e.pointerId !== drag.pointer) return;
    const { pointer, pose } = drag;
    drag = null;
    if (node.hasPointerCapture(pointer)) node.releasePointerCapture(pointer);
    pose.end(); orbit.enabled = !hidden; change();
  }
  node.addEventListener('pointermove', move);
  node.addEventListener('pointerup', end);
  node.addEventListener('pointercancel', end);
  node.addEventListener('lostpointercapture', end);
  function snapshot() {
    const aspect = node.clientWidth / node.clientHeight;
    if (Number.isFinite(aspect) && aspect > 0) prepare(aspect);
    const c = view.camera;
    return { position: c.position.toArray(), quaternion: c.quaternion.toArray(), up: c.up.toArray(), target: orbit.target.toArray(),
      half: c.isOrthographicCamera ? c.top : half, flat: !!c.isOrthographicCamera, fov: c.fov ?? null,
      zoom: c.zoom, near: c.near, far: c.far, aspect };
  }
  function savedCamera(data) {
    const w = data.half * data.aspect;
    const c = data.flat ? new T.OrthographicCamera(-w, w, data.half, -data.half)
      : new T.PerspectiveCamera(data.fov, data.aspect);
    c.up.fromArray(data.up); c.position.fromArray(data.position); c.quaternion.fromArray(data.quaternion);
    c.zoom = data.zoom; c.near = data.near; c.far = data.far;
    c.updateProjectionMatrix(); c.updateMatrixWorld();
    return c;
  }
  function restore(data) {
    half = data.half; aspectAtFrame = data.aspect;
    useCamera(savedCamera(data));
    orbit.target.fromArray(data.target); prepare(data.aspect);
  }
  function capture(aspect) {
    const s = stage(), r = s.renderer, canvas = r.domElement, scale = r.getPixelRatio();
    const w = Math.min(1280, canvas.width, Math.floor(canvas.height * aspect)), h = Math.round(w / aspect);
    const copy = document.createElement('canvas');
    copy.width = w; copy.height = h;
    prepare(aspect);
    try {
      s.drawSlot(s.slots[0], 0, 0, w / scale, h / scale, view.camera);
      copy.getContext('2d').drawImage(canvas, 0, canvas.height - h, w, h, 0, 0, w, h);
      return copy.toDataURL('image/jpeg', .9);
    } finally { s.draw(); }
  }
  function clear() {
    end();
    orbit?.dispose(); orbit = null;
    for (const b of handles.values()) b.remove();
    handles.clear(); gizmos.clear(); painted = null;
  }
  return { view, frame, capture, snapshot, restore, savedCamera, clear, finish: () => end(),
    sync() { if (orbit && !hidden && node.clientHeight) prepare(node.clientWidth / node.clientHeight); },
    lock(on) { hidden = on; node.inert = on; if (on) end(); if (orbit) orbit.enabled = !on; },
    mount() {
      if (!orbit) {
        const c = new T.PerspectiveCamera(36);
        c.position.z = 3;
        useCamera(c);
      }
      stage().views = [view];
    },
  };
}
