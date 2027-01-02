// The drawing of a map in three dimensions: the same picture laid over its heights. The hand turns it, the wheel brings it nearer.
import * as THREE from '/static/vendor/three/three.module.js';
import { OrbitControls } from '/static/vendor/three/controls/OrbitControls.js';
import { el } from '/static/kit/kit.mjs';
import { SIDE, whole } from './heat.mjs';

/** ``show(d, picture)``: the heights of the drawing and the canvas with its picture. */
export function reliefView() {
  const canvas = el('canvas', { class: 'wp-relief-pic', role: 'img', 'aria-label': 'Объёмный вид рисунка' }), said = el('p', { class: 'wp-note', hidden: true }), node = el('div', { class: 'wp-relief' }, canvas, said);
  let renderer = null, hands = null, asked = 0, last = null, broken = false;
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(34, 1, .01, 20), paint = el('canvas', { width: 1024, height: 1024 }), map = new THREE.CanvasTexture(paint), ground = new THREE.PlaneGeometry(1, 1, SIDE - 1, SIDE - 1), sides = new THREE.BufferGeometry();
  map.colorSpace = THREE.SRGBColorSpace; map.anisotropy = 4;
  const edge = 4 * SIDE, body = new Float32Array(edge * 2 * 3), faces = []; for (let k = 0; k < edge; k++) { if (k % SIDE === SIDE - 1) continue; const a = k * 2; faces.push(a, a + 1, a + 2, a + 2, a + 1, a + 3); }
  sides.setAttribute('position', new THREE.BufferAttribute(body, 3)); sides.setIndex(faces);
  scene.add(new THREE.Mesh(ground, new THREE.MeshLambertMaterial({ map })), new THREE.Mesh(sides, new THREE.MeshBasicMaterial({ color: 0x5b4a3c, side: THREE.DoubleSide })), new THREE.HemisphereLight(0xffffff, 0x8d8a80, 2.1));
  const sun = new THREE.DirectionalLight(0xfff3dc, 1.6); sun.position.set(-1, 1.4, -.9); scene.add(sun); camera.position.set(.8, 1.04, 1.5);

  function start() {
    if (renderer || broken) return Boolean(renderer);
    try { renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'low-power' }); } catch { broken = true; said.textContent = 'Объёмный вид в этом браузере не открылся.'; said.hidden = false; canvas.hidden = true; return false; }
    hands = new OrbitControls(camera, canvas); hands.enablePan = false; hands.minDistance = .7; hands.maxDistance = 3; hands.maxPolarAngle = 1.5; hands.target.set(0, .03, 0); hands.addEventListener('change', again); hands.update();
    return true;
  }
  function render() {
    asked = 0;
    if (!canvas.isConnected || !canvas.clientWidth || !start()) return;
    const w = canvas.clientWidth, h = canvas.clientHeight, ratio = Math.min(2, devicePixelRatio || 1);
    if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) { renderer.setPixelRatio(ratio); renderer.setSize(w, h, false); camera.aspect = w / h; camera.fov = 2 * Math.atan(Math.tan(.297) * Math.max(1, 1.12 / camera.aspect)) * 180 / Math.PI; camera.updateProjectionMatrix(); }      // a narrow window sees as wide as a square one
    renderer.render(scene, camera);
  }
  function again() { if (!asked) asked = requestAnimationFrame(render); }
  new ResizeObserver(again).observe(canvas);

  return { node, again, show(d, picture) {
    last = d;
    const rows = whole(d), at = ground.attributes.position, low = Math.min(...rows), lift = (i, j) => (rows[j * SIDE + i] - low) / d.size, out = n => n / (SIDE - 1) - .5;
    for (let j = 0; j < SIDE; j++) for (let i = 0; i < SIDE; i++) at.setXYZ((SIDE - 1 - j) * SIDE + i, out(i), lift(i, j), -out(j));
    at.needsUpdate = true; ground.computeVertexNormals();
    let k = 0; for (let side = 0; side < 4; side++) for (let n = 0; n < SIDE; n++) { const [i, j] = [[n, 0], [SIDE - 1, n], [SIDE - 1 - n, SIDE - 1], [0, SIDE - 1 - n]][side]; for (const y of [lift(i, j), -.045]) { body[k++] = out(i); body[k++] = y; body[k++] = -out(j); } }
    sides.attributes.position.needsUpdate = true; sides.computeBoundingSphere(); ground.computeBoundingSphere();
    paint.getContext('2d').drawImage(picture, 0, 0, 1024, 1024); map.needsUpdate = true; again();
  }, get shown() { return last; } };
}
