// A page to compare by: a frame of the video and the character at the same moment, from the front and from the side,
// at one scale. It answers «is this the same movement?» at one glance, for a person and for an agent that sees only
// pictures. The figure is taken from the stage for one synchronous pass and put back, so the stage never blinks.
// three.js comes from the caller.
import { drawFace, facePlace, frameAt } from './faces.mjs';

const heard = (video, name) => new Promise((ok, bad) => {
  video.addEventListener(name, ok, { once: true });
  video.addEventListener('error', () => bad(new Error('ролик не читается')), { once: true });
});

/** Moments spread over the clip, both ends included. */
export const moments = (duration, count) => Array.from({ length: count }, (_, i) => duration * i / Math.max(1, count - 1));

/** Frames of a video at the moments, as pictures `height` tall; `also(video, number)` takes what else it needs of each. */
export async function framesOf(url, times, height, also = null) {
  const video = document.createElement('video');
  video.muted = true; video.preload = 'auto'; video.src = url;
  await heard(video, 'loadeddata');
  const out = [], { frameAt } = await import('/static/kit/frame-at.mjs');
  try {
    for (const t of times) {
      if (!await frameAt(video, Math.min(Math.max(0, t), Math.max(0, video.duration - 0.02)), { longest: 20000 })) throw new Error('ролик не читается');
      const c = document.createElement('canvas');
      c.height = height; c.width = Math.round(height * video.videoWidth / video.videoHeight);
      c.getContext('2d').drawImage(video, 0, 0, c.width, c.height);
      out.push(c);
      also?.(video, out.length - 1);
    }
  } finally { video.removeAttribute('src'); video.load(); }
  return out;
}

/** A plain light room for pictures of the figure: it is taken from the stage for one synchronous pass. `done` puts it back. */
export function studio(T, root, width, height) {
  const renderer = new T.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.setSize(width, height, false);
  const scene = new T.Scene(), home = root.parent, kept = new Map(), plains = new Map(), key = new T.DirectionalLight('#ffffff', 2);
  scene.background = new T.Color('#e4e7ea');
  scene.add(new T.HemisphereLight('#ffffff', '#b9bec3', 2.4), key, key.target);
  const plain = m => { // light that hides nothing: only the picture of the skin and its colour
    if (!plains.has(m)) plains.set(m, new T.MeshLambertMaterial({ map: m.map || null, color: m.color || '#c8ccd0', side: T.DoubleSide, transparent: m.transparent, opacity: m.opacity ?? 1, alphaTest: m.alphaTest || 0 }));
    return plains.get(m);
  };
  scene.add(root);
  root.traverse(o => { if (o.isMesh) { kept.set(o, o.material); o.material = Array.isArray(o.material) ? o.material.map(plain) : plain(o.material); } });
  return { renderer, scene, key, done() {
    for (const [o, m] of kept) o.material = m;
    if (home) home.add(root); else root.removeFromParent();
    for (const m of plains.values()) m.dispose();
    renderer.dispose(); renderer.forceContextLoss();
  } };
}

/** A camera that sees the whole face from the front, and the light over it. */
export function atFace(T, camera, key, at, size, front, height, share = 1.05, turn = new T.Quaternion()) {
  camera.position.copy(front).applyQuaternion(turn).multiplyScalar(size * share / Math.tan(camera.fov * Math.PI / 360)).add(at);
  camera.up.set(0, 1, 0).applyQuaternion(turn); camera.lookAt(at);
  key.position.copy(camera.position).add(new T.Vector3(0, height, 0)); key.target.position.copy(at);
}

/**
 * @param figure {root, height, front, pose(t), middle()} the character of the stage; `pose` puts it at a moment,
 *               `middle` tells where its hips are,
 *               `ahead(times)` the way it looks in this movement, when it is not `front`, the way the model does
 *               `face` (when it has one): {track, size, at(), turn()} — the size of the face, where it is now and how
 *               the camera before it is turned
 * @param video  url of the source video, or ''; `moment(t)` — its second at second `t` of the clip
 * @returns canvas
 */
export async function compareSheet(T, { figure, video = '', moment = t => t, duration, fps = 30, times = moments(duration, 8), row = 300, columns = 2 }) {
  const { face } = figure, small = Math.round(row / 2), faces = [];
  const shots = video ? await framesOf(video, times.map(moment), row, face?.track?.at && ((film, n) => {
    const place = facePlace(face.track, frameAt(face.track, times[n])), c = document.createElement('canvas');
    c.width = c.height = small;
    if (place) { const g = c.getContext('2d'); if (!place.seen) g.globalAlpha = 0.35; drawFace(g, film, place, 0, 0, small); }
    faces.push(c);
  })) : [];
  // the face stands over the face: the one of the video above, the one of the character under it
  const wide = shots[0]?.width || 0, one = Math.round(row * 0.95), gap = 8, faceWide = face ? small : 0, cell = wide + faceWide + one * 2;
  const canvas = document.createElement('canvas');
  canvas.width = cell * columns + gap * (columns - 1); canvas.height = Math.ceil(times.length / columns) * (row + gap) - gap;
  const g = canvas.getContext('2d');
  g.fillStyle = '#c6ced4'; g.fillRect(0, 0, canvas.width, canvas.height);

  const { root } = figure, room = studio(T, root, one, row), { renderer, scene, key } = room;
  const h = figure.height, half = h * 0.71, side = half * one / row, eye = h * 0.56;
  const cam = new T.OrthographicCamera(-side, side, half, -half, 0.01, h * 20);
  const near = new T.PerspectiveCamera(24, 1, h * 0.01, h * 20);
  const line = new T.Mesh(new T.PlaneGeometry(h * 8, h * 0.006), new T.MeshBasicMaterial({ color: '#8c969e' }));
  scene.add(line);
  const front = figure.front.clone().setY(0).normalize(), ahead = figure.ahead?.(times) || front, right = ahead.clone().cross(new T.Vector3(0, 1, 0)).normalize();
  try {
    for (const [n, t] of times.entries()) {
      const x = (n % columns) * (cell + gap), y = Math.floor(n / columns) * (row + gap);
      if (shots[n]) g.drawImage(shots[n], x, y);
      figure.pose(t);
      root.updateMatrixWorld(true);
      const middle = figure.middle();
      for (const [k, way] of [ahead, right].entries()) {
        cam.position.set(middle.x, eye, middle.z).addScaledVector(way, h * 8);
        cam.lookAt(middle.x, eye, middle.z);
        key.position.copy(cam.position).add(new T.Vector3(0, h * 5, 0)); key.target.position.set(middle.x, eye, middle.z);
        line.position.set(middle.x, 0, middle.z).addScaledVector(way, -h * 4); line.quaternion.copy(cam.quaternion);
        renderer.render(scene, cam);
        g.drawImage(renderer.domElement, x + wide + faceWide + one * k, y);
      }
      if (face) {
        atFace(T, near, key, face.at(), face.size, front, h, undefined, face.turn());
        line.visible = false; renderer.setSize(small, small, false); renderer.render(scene, near);
        if (faces[n]) g.drawImage(faces[n], x + wide, y);
        g.drawImage(renderer.domElement, 0, 0, small, small, x + wide, y + (faces[n] ? small : 0), small, small);
        renderer.setSize(one, row, false); line.visible = true;  // a new size wipes the picture
      }
      g.font = '600 14px system-ui, sans-serif';
      const label = String(Math.round(t * fps)), w = g.measureText(label).width + 14;
      g.fillStyle = 'rgba(18,28,34,.78)'; g.fillRect(x, y, w, 22); g.fillStyle = '#fff'; g.fillText(label, x + 7, y + 16);
    }
  } finally {
    line.geometry.dispose(); line.material.dispose();
    room.done();
  }
  return canvas;
}
