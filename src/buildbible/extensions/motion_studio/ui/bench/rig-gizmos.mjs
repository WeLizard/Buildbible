const SVG = 'http://www.w3.org/2000/svg';
const UP = [0, 1, 0];
const SIDE = [1, 0, 0];
const number = new Intl.NumberFormat('ru', { maximumSignificantDigits: 4 });
const degrees = value => `${number.format(value * 180 / Math.PI)}°`;
const units = value => `${number.format(value)} ед. модели`;
const pixel = v => `${v.x.toFixed(1)} ${v.y.toFixed(1)}`;

/** Closest coordinate on the world-Y translation axis to a pointer ray. */
export function heightOnRay(ray, origin) {
  const { direction } = ray, across = 1 - direction.y ** 2;
  if (across < 1e-4) return null;
  const offset = ray.origin.clone().sub(origin);
  return (offset.y - offset.dot(direction) * direction.y) / across;
}

export function projectPoint(world, camera, width, height) {
  const p = world.clone().project(camera);
  if (!Number.isFinite(p.x + p.y + p.z) || Math.abs(p.z) > 1) return null;
  return { x: (1 + p.x) * width / 2, y: (1 - p.y) * height / 2 };
}

function polyline(points, closed = false) {
  if (points.some(p => !p)) return '';
  return `M${points.map(pixel).join('L')}${closed ? 'Z' : ''}`;
}

function arrow(from, to) {
  if (!from || !to) return '';
  const dx = to.x - from.x, dy = to.y - from.y, length = Math.hypot(dx, dy);
  if (length < 4) return '';
  const head = Math.min(8, length / 3), x = dx / length, y = dy / length;
  const wing = sign => ({ x: to.x - head * (x + sign * .55 * y), y: to.y - head * (y - sign * .55 * x) });
  return `M${pixel(from)}L${pixel(to)}M${pixel(wing(1))}L${pixel(to)}L${pixel(wing(-1))}`;
}

// Keep arrows for off-screen goals legible without moving the actual control.
function clipEnd(from, to, w, h) {
  const origin = { x: Math.max(10, Math.min(w - 10, from.x)), y: Math.max(10, Math.min(h - 10, from.y)) };
  const dx = to.x - origin.x, dy = to.y - origin.y;
  const scale = Math.min(1, dx > 0 ? (w - 10 - origin.x) / dx : dx < 0 ? (10 - origin.x) / dx : Infinity,
    dy > 0 ? (h - 10 - origin.y) / dy : dy < 0 ? (10 - origin.y) / dy : Infinity);
  return { x: origin.x + scale * dx, y: origin.y + scale * dy };
}

function ring(T, point, normal, radius, project) {
  const side = new T.Vector3().fromArray(Math.abs(normal.y) > .9 ? SIDE : UP).cross(normal).normalize();
  const along = normal.clone().cross(side);
  return polyline(Array.from({ length: 28 }, (_, i) => {
    const angle = 2 * Math.PI * i / 28;
    return project(point.clone().addScaledVector(side, radius * Math.cos(angle)).addScaledVector(along, radius * Math.sin(angle)));
  }), true);
}

function faceArc(center, tangent, span, bow) {
  const { x, y } = tangent;
  const start = { x: center.x - x * span - y * bow, y: center.y - y * span + x * bow };
  const end = { x: center.x + x * span - y * bow, y: center.y + y * span + x * bow };
  const bend = { x: center.x + y * bow, y: center.y - x * bow };
  return `M${pixel(start)}Q${pixel(bend)} ${pixel(end)}`;
}

function supportOutline(T, perf, handle, project) {
  const forward = new T.Vector3().fromArray(handle.axes.at(-1))
    .applyQuaternion(new T.Quaternion().fromArray(handle.actualRotation)).setY(0);
  if (forward.lengthSq() < 1e-6) forward.copy(perf.facing());
  forward.normalize();
  const across = new T.Vector3(forward.z, 0, -forward.x), bounds = new T.Box3(), sample = new T.Vector3();
  const belongs = i => {
    while (i >= 0 && i !== handle.bone) i = perf.parentOf[i];
    return i === handle.bone;
  };
  for (const [i, local] of perf.outline()) if (belongs(i)) {
    const p = sample.copy(local).applyMatrix4(perf.bones[i].matrixWorld);
    bounds.expandByPoint(new T.Vector3(p.dot(across), p.y, p.dot(forward)));
  }
  if (bounds.isEmpty()) return '';
  const { min, max } = bounds, pad = Math.max(max.x - min.x, max.z - min.z) * .10;
  return polyline([[min.x - pad, min.z - pad], [max.x + pad, min.z - pad],
    [max.x + pad, max.z + pad], [min.x - pad, max.z + pad]].map(([x, z]) => {
    return project(new T.Vector3(0, min.y, 0).addScaledVector(across, x).addScaledVector(forward, z));
  }), true);
}

function lockIcon(x, y) {
  return `M${x - 3} ${y}v-2a3 3 0 0 1 6 0v2m-7 0h8v6h-8z`;
}

function placeReadout(readout, label, at, w, h, others, face) {
  readout.hidden = !label || !at || w < 90 || h < 70;
  if (readout.hidden) return '';
  if (readout.textContent !== label) readout.textContent = label;
  const gap = 16, edge = 8, width = readout.offsetWidth, height = readout.offsetHeight;
  const right = w - width - edge, bottom = h - height - edge;
  const left = Math.max(edge, Math.min(right, at.x - width / 2));
  const top = Math.max(edge, Math.min(bottom, at.y - height / 2));
  const candidates = [[at.x + gap, top], [at.x - width - gap, top], [left, at.y + gap], [left, at.y - height - gap],
    [edge, top], [right, top], [left, edge], [left, bottom], [edge, edge], [right, edge], [edge, bottom], [right, bottom]];
  if (face) {
    // Keep the text clear of the eyelid or corner of the mouth being moved.
    const side = at.x > w / 2 ? right : edge;
    if (at.x > side + width + gap || at.x < side - gap) candidates.unshift([side, top]);
  }
  const fits = ([x, y]) => x >= edge && y >= edge && x <= right && y <= bottom;
  const clear = ([x, y]) => others.every(({ x: px, y: py }) =>
    px + 9 < x || px - 9 > x + width || py + 9 < y || py - 9 > y + height);
  const [x, y] = candidates.find(p => fits(p) && clear(p)) ?? [left, top];
  readout.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
  if (!face) return '';
  const end = { x: Math.max(x, Math.min(x + width, at.x)), y: Math.max(y, Math.min(y + height, at.y)) };
  const length = Math.hypot(end.x - at.x, end.y - at.y);
  return length > 40 ? polyline([{ x: at.x + 14 * (end.x - at.x) / length, y: at.y + 14 * (end.y - at.y) / length }, end]) : '';
}

function measure(T, item, drag, project, w, h, perf) {
  const { h: handle, center } = item, { residual } = handle;
  const actual = new T.Vector3().fromArray(handle.actualPosition);
  let value = '', at = center, path = '', missed = '';
  if (drag && drag.id === handle.id) {
    const before = project(drag.actualOrigin);
    path = arrow(before, center);
    if (handle.mode === 'fk' || drag.turn) {
      const current = new T.Quaternion().fromArray(handle.actualRotation);
      value = `Поворот ${degrees(current.angleTo(new T.Quaternion().fromArray(drag.h.actualRotation)))}`;
    } else if (handle.mode !== 'morph') {
      value = drag.height !== null ? `ΔY ${units(actual.y - drag.actualOrigin.y)}` : `Смещение ${units(actual.distanceTo(drag.actualOrigin))}`;
    }
  } else if (handle.region === 'face' && handle.mode === 'fk') {
    const index = handle.bone;
    value = `Поворот от покоя ${degrees(perf.rest[index].q.angleTo(perf.bones[index].quaternion))}`;
  }
  if (!residual.reached) {
    const goal = handle.targetPosition && project(new T.Vector3().fromArray(handle.targetPosition));
    if (goal) {
      const end = clipEnd(center, goal, w, h);
      missed = arrow(center, end);
      if (Math.hypot(end.x - center.x, end.y - center.y) > 4) at = end;
    }
    const remaining = [residual.position > 0 && units(residual.position), residual.orientation > 1e-3 && degrees(residual.orientation)].filter(Boolean);
    if (remaining.length) value = [value, `Осталось ${remaining.join(' / ')}`].filter(Boolean).join(' · ');
  }
  if (handle.mode === 'morph') value = number.format(handle.value);
  return { path, missed, at, label: value && `${handle.label} · ${value}` };
}

export function rigGizmos({ T, node, begin }) {
  function svg(tag, cls, parent) {
    const item = node.ownerDocument.createElementNS(SVG, tag);
    if (cls) item.setAttribute('class', cls);
    parent?.append(item);
    return item;
  }
  const layer = svg('svg', 'rb-gizmos', node);
  layer.setAttribute('aria-hidden', 'true');
  const contours = svg('g', '', layer), guides = svg('g', '', layer);
  const trace = svg('path', 'rb-gizmo-trace', guides);
  const residual = svg('path', 'rb-gizmo-residual', guides);
  const leader = svg('path', 'rb-gizmo-leader', guides);
  const axisHit = svg('path', 'rb-gizmo-axis-hit', guides);
  const heightAxis = svg('path', 'rb-gizmo-axis', guides);
  heightAxis.dataset.control = 'hips';
  heightAxis.dataset.axis = 'y';
  for (const axis of [heightAxis, axisHit]) axis.addEventListener('pointerdown', e => begin(e, 'hips', 'y'));
  svg('title', '', heightAxis).textContent = 'Тянуть таз по оси Y';
  const readout = node.ownerDocument.createElement('span');
  readout.className = 'rb-gizmo-readout';
  readout.hidden = true;
  node.append(readout);
  const shapes = new Map();

  function shapeFor(id) {
    if (!shapes.has(id)) {
      const root = svg('g', 'rb-gizmo', contours);
      root.dataset.control = id;
      root.addEventListener('pointerdown', e => begin(e, id));
      shapes.set(id, { root, support: svg('path', 'rb-gizmo-support', root), ring: svg('path', 'rb-gizmo-ring', root),
        hit: svg('path', 'rb-gizmo-hit', root), lock: svg('path', 'rb-gizmo-lock', root), trail: svg('path', 'rb-gizmo-morph-trail', root) });
    }
    return shapes.get(id);
  }

  function paint({ camera, perf, items, drag, w, h, face }) {
    const project = p => projectPoint(p, camera, w, h);
    const active = items.find(item => drag ? item.h.id === drag.id : item.active);
    const missed = items.filter(item => !item.h.residual.reached);
    const inspected = drag || face || missed.includes(active) ? active : missed[0];
    const visible = new Set();
    layer.setAttribute('viewBox', `0 0 ${w} ${h}`);
    let vertical = '';
    for (const item of items) {
      const { h: handle, center, held } = item, { id } = handle;
      const world = new T.Vector3().fromArray(handle.actualPosition), shape = shapeFor(id);
      visible.add(id);
      shape.root.classList.toggle('is-held', held);
      shape.root.classList.toggle('is-selected', item === active);
      shape.root.classList.toggle('is-blocked', item.blocked);
      shape.root.classList.toggle('is-short', !handle.residual.reached);
      shape.root.classList.toggle('is-face', face);
      let contour, trail = '', support = '';
      if (face) {
        const range = handle.direction && new T.Vector3().fromArray(handle.direction);
        const from = range && project(world.clone().addScaledVector(range, handle.min - handle.value));
        const to = range && project(world.clone().addScaledVector(range, handle.max - handle.value));
        const dx = from && to ? to.x - from.x : 0, dy = from && to ? to.y - from.y : 0, span = Math.hypot(dx, dy);
        const sign = dy < 0 ? -1 : 1;
        const tangent = span > 3 ? { x: dy / span * sign, y: -dx / span * sign } : { x: 1, y: 0 };
        const bow = handle.area === 'lip' || handle.area === 'jaw' ? 5 : -5;
        const reach = Math.min(35, Math.max(16, span), w / 20);
        contour = faceArc(center, tangent, reach, bow);
        if (item === active && span > 5) trail = arrow(from, to);
      } else {
        const xyz = new T.Vector3().fromArray(UP);
        if (handle.mode === 'ik') xyz.copy(world).sub(perf.bones[handle.indices[1]].getWorldPosition(new T.Vector3())).normalize();
        else if (handle.mode === 'fk') xyz.fromArray(handle.axes[0]).applyQuaternion(new T.Quaternion().fromArray(handle.actualRotation));
        if (xyz.lengthSq() < 1e-8) xyz.fromArray(UP);
        // Give the pick ring a visible minor axis even when its limb is seen
        // exactly in profile. The bone, motion plane and contact are unchanged.
        const eye = camera.isOrthographicCamera ? camera.getWorldDirection(new T.Vector3()).negate()
          : camera.position.clone().sub(world).normalize();
        const dot = xyz.dot(eye);
        if (Math.abs(dot) < .3) xyz.addScaledVector(eye, (dot < 0 ? -.3 : .3) - dot).normalize();
        const radius = id === 'hips' ? Math.min(68, Math.max(28, w / 15))
          : handle.mode === 'ik' ? Math.min(24, w / 24) : 15;
        const scale = camera.isOrthographicCamera ? (camera.top - camera.bottom) / camera.zoom / h :
          2 * -world.clone().applyMatrix4(camera.matrixWorldInverse).z / camera.projectionMatrix.elements[5] / h;
        contour = ring(T, world, xyz, radius * scale, project);
        if (handle.stands && handle.pin.position) support = supportOutline(T, perf, handle, project);
        if (id === 'hips' && item === active && !drag) {
          const end = project(world.clone().addScaledVector(new T.Vector3().fromArray(UP), -66 * scale));
          if (end && Math.hypot(end.x - center.x, end.y - center.y) > 22) vertical = arrow(center, end);
        }
      }
      shape.ring.setAttribute('d', contour);
      shape.hit.setAttribute('d', contour);
      shape.trail.setAttribute('d', trail);
      shape.support.setAttribute('d', support);
      shape.lock.setAttribute('d', held ? lockIcon(center.x + (center.x > w - 40 ? -26 : 20), center.y - 14) : '');
    }
    for (const [id, shape] of shapes) if (!visible.has(id)) { shape.root.remove(); shapes.delete(id); }
    if (active) contours.append(shapeFor(active.h.id).root);
    const measured = inspected && measure(T, inspected, drag, project, w, h, perf);
    trace.setAttribute('d', measured?.path ?? '');
    residual.setAttribute('d', missed.map(item => (item === inspected ? measured : measure(T, item, drag, project, w, h, perf)).missed).join(''));
    heightAxis.setAttribute('d', vertical);
    axisHit.setAttribute('d', vertical);
    leader.setAttribute('d', placeReadout(readout, measured?.label, measured?.at, w, h,
      items.filter(item => item !== inspected).map(item => item.center), face));
  }

  return { paint, clear() {
    contours.replaceChildren(); shapes.clear();
    for (const path of [trace, residual, leader, heightAxis, axisHit]) path.removeAttribute('d');
    readout.hidden = true;
  } };
}
