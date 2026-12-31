// How the camera of a film goes over a performance: how large the figure is, on what floor it stands and what the frame holds.
// What lies between two hard cuts is a take of its own. It is framed, smoothed and stood on the floor by itself: a wide plan of a
// walk is not made small by a jump that comes a minute later, and the camera does not slide through a cut. A film without cuts is
// one take. No scene: three.js comes from the caller.
const TALL = 1.8;       // the figure is staged so large, in metres
const FACE_WIDE = 1.9;  // the camera of a face takes in so many of its sizes across: the whole head with its hair
const SUNK = 0.04;      // shares of the figure: so far a foot of another take may have gone through the floor. Higher than that it is a jump
export const FOV = 33;  // degrees
const FULL = 3.5;       // metres: from here a standing figure fills the frame

/** How the figure stands in every take. `look(i)` → { box, head, face } in output frame i, in the measures of the file. Out: `scale` and
 *  `shift` that put the figure on the stage, how large its `face` is there, and the takes { from, to, drop, all, smoothed }: `drop` — so
 *  much lower than `shift` puts it does the figure stand in this one. `face` — the size of the face in the file, 0 for one without. */
export function wayOf(T, clock, look, face = 0) {
  const vec = (...args) => new T.Vector3(...args), step = Math.max(1, Math.ceil(clock.count / 640), Math.floor(clock.count / (clock.duration * 10)));
  const takes = clock.takes.map(({ from, to }) => {
    const path = [];
    for (let i = from; ; i = Math.min(to, i + step)) {
      path.push({ i, ...look(i) });
      if (i === to) break;
    }
    return { from, to, path };
  });
  const every = takes.flatMap(t => t.path), all = new T.Box3();
  for (const k of every) all.union(k.box);
  const height = Math.max(...every.map(k => Math.max(...k.box.getSize(vec()).toArray())));
  const scale = TALL / height, shift = all.getCenter(vec()).setY(all.min.y).multiplyScalar(-scale);
  const staged = new T.Matrix4().makeTranslation(shift.x, shift.y, shift.z).scale(vec(scale, scale, scale)), size = all.getSize(vec());
  if (Math.max(size.x, size.z) * scale > 8) throw Error('Персонаж выходит за пределы сцены. Выберите более короткий отрезок или движение на месте.');
  return { scale, shift, step, face: face * scale, takes: takes.map(({ from, to, path }) => {
    const own = new T.Box3();
    for (const k of path) for (const x of [k.box, k.head, k.face]) x.applyMatrix4(staged);
    for (const k of path) own.union(k.box);
    const drop = own.min.y < SUNK * TALL ? own.min.y : 0, down = vec(0, -drop, 0);
    own.translate(down);
    for (const k of path) { k.box.translate(down); k.head.add(down); k.face.add(down); }
    // Smooth the centre, but keep the surrounding range for framing rapid kicks and arm swings.
    const smoothed = path.map((k, j) => {
      const whole = new T.Box3(), body = vec(), head = vec(), at = vec();
      let sum = 0;
      for (let i = Math.max(0, j - 2); i <= Math.min(j + 2, path.length - 1); i++) {
        const weight = 3 - Math.abs(j - i);
        whole.union(path[i].box);
        head.addScaledVector(path[i].head, weight);
        at.addScaledVector(path[i].face, weight);
        body.addScaledVector(path[i].box.getCenter(vec()), weight);
        sum += weight;
      }
      return { i: k.i, whole, body: body.divideScalar(sum), head: head.divideScalar(sum), face: at.divideScalar(sum) };
    });
    return { from, to, drop, all: own, smoothed };
  }) };
}

/** Where the camera stands to see a figure from the front, by its shoulders as they are now: { heading, facing } round the vertical, in radians, and
 *  whether there are shoulders at all. A small tilt of them is part of a dance, so a near-frontal camera is left straight. */
export function lookedAt(T, bones, rig) {
  const of = side => (bones[rig.limbs[`arm${side}`]?.upper] || bones.find(b => new RegExp(`^shoulder[_.]?${side}$`, 'i').test(b.name)))?.getWorldPosition(new T.Vector3()), left = of('L'), right = of('R');
  if (!left || !right) return { heading: 0, facing: 0, found: false };
  const front = left.sub(right).cross(new T.Vector3(0, 1, 0)), heading = Math.atan2(front.x, front.z), nearest = Math.round(heading * 2 / Math.PI) * Math.PI / 2;
  return { heading, facing: Math.abs(heading - nearest) < .44 ? nearest : heading, found: true };
}

/** How many times closer the camera may come in every take, and all of the figure is still seen: a wide plan takes in the box round the movement, and
 *  the figure hardly ever reaches its corners. `points(i)` → where it is in output frame i, in the measures of the file. */
export function roomIn(T, clock, way, points, facing, { aspect, fov = FOV, every = 3 }) {
  const camera = new T.PerspectiveCamera(fov, aspect, .015, 80), p = new T.Vector3();
  return way.takes.map(take => {
    let edge = 0;
    for (let i = take.from; i <= take.to; i += every) {
      fit(T, camera, clock, way, facing, i);
      for (const at of points(i)) {
        p.copy(at).multiplyScalar(way.scale).add(way.shift).setY(p.y - take.drop).project(camera);
        edge = Math.max(edge, Math.abs(p.x), Math.abs(p.y));
      }
    }
    return .88 / edge;
  });
}

/** Puts what stands in the scene as the file has it on the floor of the stage, as this take has it. */
export function putOn(group, way, take) {
  group.scale.setScalar(way.scale);
  group.position.copy(way.shift).setY(way.shift.y - take.drop);
  group.updateMatrixWorld(true);
}

export const takeAt = (way, i) => way.takes.find(t => i <= t.to) || way.takes.at(-1);

/** Puts the camera where it looks from in output frame i. Returns how far it is from what it looks at. */
export function fit(T, camera, clock, way, facing, i) {
  const vec = (...args) => new T.Vector3(...args), rad = T.MathUtils.degToRad, take = takeAt(way, i);
  const v = clock.view(i), az = facing + rad(v.yaw), el = rad(v.elevation);
  const dir = vec(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el));
  const right = vec(Math.cos(az), 0, -Math.sin(az)), vertical = dir.clone().cross(right);
  const f = Math.tan(rad(camera.fov) / 2);
  function frame(k, mode) {
    if (mode === 'face' && way.face) return { aim: k.face.clone(), distance: FACE_WIDE * way.face / 2 / f / Math.min(1, camera.aspect) };
    if (mode === 'close' || mode === 'face') {
      return { aim: k.head.clone().lerp(k.body, .18), distance: .45 / f / Math.min(1, camera.aspect * 1.55) };
    }
    const wide = mode === 'wide', box = wide ? take.all : k.whole;
    const aim = wide ? box.getCenter(vec()) : k.body;
    let distance = 0;
    for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
      const off = vec(x, y, z).sub(aim);
      distance = Math.max(distance, dir.dot(off) + Math.max(Math.abs(right.dot(off)) / camera.aspect, Math.abs(vertical.dot(off))) / (.88 * f));
    }
    return { aim: aim.clone(), distance };
  }
  // Anticipate a kick, then ease back. Never zoom closer than the pose permits.
  // Both ends use the current viewing angle so hard cuts and authored zooms stay exact.
  function planned(k, mode) {
    const view = frame(k, mode);
    if (mode === 'follow') {
      for (const other of take.smoothed) {
        const dt = Math.abs(clock.time(other.i) - clock.time(k.i));
        if (dt > 1.8 || other === k) continue;
        view.distance = Math.max(view.distance, frame(other, mode).distance * Math.exp(-.32 * dt * dt));
      }
    }
    return view;
  }
  const sample = k => {
    const a = planned(k, v.camera);
    if (!v.blend || v.next === v.camera) return a;
    const b = planned(k, v.next);
    return { aim: a.aim.lerp(b.aim, v.blend), distance: T.MathUtils.lerp(a.distance, b.distance, v.blend) };
  };
  const n = Math.max(0, Math.min(Math.floor((i - take.from) / way.step), take.smoothed.length - 2));
  const k = take.smoothed[n], next = take.smoothed[n + 1] || k, a = sample(k), b = sample(next);
  const t = next === k ? 0 : (i - k.i) / (next.i - k.i), aim = a.aim.lerp(b.aim, t), distance = T.MathUtils.lerp(a.distance, b.distance, t) / v.framing;
  camera.up.copy(vertical);
  camera.position.copy(aim).addScaledVector(dir, distance);
  camera.lookAt(aim);
  camera.updateMatrixWorld(true);
  return distance;
}

/** How thick the haze of a stage is, of what is set for a figure that fills the frame: it must not grow over one that is taken from afar. */
export const hazeAt = distance => Math.min(1, FULL / distance);
