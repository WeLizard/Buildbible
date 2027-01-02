// The camera of an effect: a lens with perspective that looks at a point from its own side and distance, all of it told by keys. The same
// one stands behind the window «Из камеры» and behind a film.
import { CAMERA, valueAt } from './keys.mjs';

export const ID = '*camera';   // how the camera is chosen where a layer would be: no layer has such a name
const RAD = Math.PI / 180, half = lens => Math.tan(lens * RAD / 2);

/** What the camera is like at a second. */
export const cameraAt = (effect, t) => Object.fromEntries(Object.entries(CAMERA).map(([channel, [, , , rest]]) => [channel, valueAt(effect.camera?.keys, channel, t, rest)]));
/** How a shaken hand has thrown the picture at a second: shares of its height aside and up, degrees of roll. The same second always gives the same. */
export function thrown(power, t) {
  if (!power) return { x: 0, y: 0, roll: 0 };
  const go = k => Math.sin(t * 33.3 + k * 1.7) * 0.5 + Math.sin(t * 54.7 + k * 4.1) * 0.32 + Math.sin(t * 82.3 + k * 2.3) * 0.18;
  return { x: go(1) * power * 0.055, y: go(2) * power * 0.07, roll: go(3) * power * 2.6 };
}
/** The place of a picture so many times wider than high in a window: in the middle of what is free of it, as large as it goes. */
export function frameIn(width, height, taken, shape) {
  const free = width - taken, h = Math.min(height, free / shape), w = h * shape;
  return { x: taken + (free - w) / 2, y: (height - h) / 2, w, h };
}
/** The pose a person sees in the flat window, told for a camera: it begins where they have been looking. ``away`` — from the point to the eye, ``high`` — how much is seen. */
export function poseFrom(target, back, high) {
  const long = Math.hypot(back.x, back.y, back.z) || 1, r = v => Number(v.toFixed(3)), lens = CAMERA.lens[3];
  return { x: r(target.x), y: r(target.y), z: r(target.z), away: r(high / 2 / half(lens)), around: r(Math.atan2(back.x, back.z) / RAD), rise: r(Math.max(-89, Math.min(89, Math.asin(back.y / long) / RAD))) };
}

export class Eye {
  constructor(THREE) { this.THREE = THREE; this.cam = new THREE.PerspectiveCamera(36, 1, 0.05, 3000); this.turn = new THREE.Quaternion(); this.axis = new THREE.Vector3(); }
  /** Puts the lens where the pose tells. ``shape`` — of the picture, width by height; ``window`` — {width, height, taken} when the picture is a part of one. */
  put(pose, t, shape, window = null) {
    const { cam, THREE } = this, shake = thrown(pose.shake, t), high = 2 * half(pose.lens) * pose.away;
    this.#look(pose, shake.roll); this.frame = window && frameIn(window.width, window.height, window.taken, shape);
    cam.position.set(shake.x * high, shake.y * high, pose.away).applyQuaternion(cam.quaternion); cam.position.x += pose.x; cam.position.y += pose.y; cam.position.z += pose.z;
    cam.fov = Math.min(170, 2 * Math.atan(half(pose.lens) * (window ? window.height / this.frame.h : 1)) / RAD); cam.aspect = window ? window.width / window.height : shape;
    if (window) cam.setViewOffset(window.width, window.height, -window.taken / 2, 0, window.width, window.height); else cam.clearViewOffset();
    cam.updateProjectionMatrix(); cam.updateMatrixWorld();
    return cam;
  }
  #look(pose, more = 0) {
    const q = this.cam.quaternion, turn = (x, y, z, degrees) => q.multiply(this.turn.setFromAxisAngle(this.axis.set(x, y, z), degrees * RAD));
    q.identity(); turn(0, 1, 0, pose.around); turn(1, 0, 0, -pose.rise); turn(0, 0, 1, pose.roll + more);
  }
  /** The move of the point looked at when the picture is pulled by so many pixels of a window so high. */
  pulled(pose, dx, dy, height) {
    this.#look(pose); const by = 2 * half(pose.lens) * pose.away / (this.frame?.h || height), v = new this.THREE.Vector3(-dx * by, dy * by, 0).applyQuaternion(this.cam.quaternion);
    return { x: v.x, y: v.y, z: v.z };
  }
  /** Where it has to stand, turned as it is, to have all the points in a picture of this shape. */
  around(pose, points, shape) {
    this.#look(pose); const { THREE } = this, back = this.cam.quaternion.clone().invert(), tall = half(pose.lens), wide = tall * shape, seen = points.map(p => p.clone().applyQuaternion(back)), box = new THREE.Box3().setFromPoints(seen), c = box.getCenter(new THREE.Vector3());
    const away = Math.max(0.5, ...seen.map(p => p.z - c.z + Math.max(Math.abs(p.x - c.x) / wide, Math.abs(p.y - c.y) / tall))) * 1.06; c.applyQuaternion(this.cam.quaternion);
    return { x: c.x, y: c.y, z: c.z, away };
  }
}

/** The camera itself seen from aside: its cone down to what it looks at and the way it goes. */
export class Ghost {
  constructor(THREE, scene) {
    const line = (color, opacity) => new THREE.LineBasicMaterial({ color, transparent: true, opacity, depthTest: false, depthWrite: false });
    this.cone = new THREE.LineSegments(new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(new Float32Array(20 * 3), 3)), line(0xf0b24a, 0.85));
    this.way = new THREE.Line(new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(new Float32Array(97 * 3), 3)), line(0x6fd3dc, 0.7));
    this.root = new THREE.Group(); this.root.add(this.cone, this.way); this.root.visible = false; scene.add(this.root);
    for (const n of this.root.children) { n.frustumCulled = false; n.renderOrder = 1e6; }
    Object.assign(this, { THREE, eye: new Eye(THREE) });
  }
  show(effect, t, shape) {
    const pose = cameraAt(effect, t), v = new this.THREE.Vector3(), cam = this.eye.put(pose, t, shape), at = this.cone.geometry.attributes.position, high = half(pose.lens), o = cam.position;
    const corner = (x, y, far) => v.set(x * high * shape * far, y * high * far, -far).applyQuaternion(cam.quaternion).add(o).toArray(), body = Math.min(0.9, pose.away * 0.2);
    const far = [[-1, -1], [1, -1], [1, 1], [-1, 1]], points = [...far.flatMap((c, i) => [o.toArray(), corner(...c, pose.away), corner(...c, pose.away), corner(...far[(i + 1) % 4], pose.away)]), corner(-0.5, 1, body), corner(0, 1.7, body), corner(0, 1.7, body), corner(0.5, 1, body)];
    at.array.set(points.flat()); at.needsUpdate = true;
    const way = this.way.geometry.attributes.position, keys = effect.camera.keys || [], first = keys[0]?.at || 0, long = (keys.at(-1)?.at || 0) - first;
    this.way.visible = keys.length > 1;
    if (this.way.visible) { for (let i = 0; i <= 96; i += 1) way.array.set(this.eye.put({ ...cameraAt(effect, first + long * i / 96), shake: 0 }, 0, shape).position.toArray(), i * 3); way.needsUpdate = true; }
    this.root.visible = true;
  }
  /** Where it stands through its way: a window that shows it from aside has room for these. */
  stands(effect) { const keys = effect.camera.keys || [], last = keys.at(-1)?.at || 0; return Array.from({ length: 17 }, (_, i) => this.eye.put({ ...cameraAt(effect, last * i / 16), shake: 0 }, 0, 1).position.clone()); }
  hide() { this.root.visible = false; }
  dispose() { for (const n of this.root.children) { n.geometry.dispose(); n.material.dispose(); } }
}
