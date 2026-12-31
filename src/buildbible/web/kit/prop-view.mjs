import { checkedResourceBytes } from './resource-input.mjs';

const sides = new Set(['front', 'side', 'top', 'corner']);
const copyGrip = grip => ({
  ...grip,
  point: [...grip.point], axis: [...grip.axis], flat: [...grip.flat],
  fingers: [...(grip.fingers || [])],
});

/** A checked GLB with an editable grip point. The host is owned by the caller. */
export function mountGrip(host, { url, sha, bounds, grip, onChange = () => {}, onReady = () => {}, onError = () => {} }) {
  if (!(host instanceof HTMLElement)) throw new TypeError('Для просмотра нужна область модели.');
  let current = copyGrip(grip), stage = null, live = true, sequence = 0, ring = null, marker = null;
  const abort = new AbortController();
  const low = [...bounds[0]], high = [...bounds[1]];
  let point = [...current.point], pointer = null, dragPlane = null, offset = null;

  const clamp = p => p.map((v, i) => Math.max(low[i], Math.min(high[i], v)));
  const tell = message => { if (live) onError(String(message || 'Модель не удалось открыть.')); };
  const makeGripLine = THREE => {
    const axis = new THREE.Vector3(...current.axis).normalize();
    let across = new THREE.Vector3(...current.flat).addScaledVector(axis, -new THREE.Vector3(...current.flat).dot(axis));
    if (across.lengthSq() < 1e-10) across = new THREE.Vector3(1, 0, 0).addScaledVector(axis, -axis.x);
    across.normalize();
    const deep = new THREE.Vector3().crossVectors(axis, across).normalize();
    const center = new THREE.Vector3(...point), vertices = [];
    for (let i = 0; i < 80; i++) {
      const a = i * Math.PI * 2 / 80;
      vertices.push(center.clone().addScaledVector(across, Math.cos(a) * current.width / 2)
        .addScaledVector(deep, Math.sin(a) * current.depth / 2));
    }
    const geometry = new THREE.BufferGeometry().setFromPoints(vertices);
    const material = new THREE.LineBasicMaterial({ color: 0x32d4c2, transparent: true, opacity: .94, depthTest: false });
    ring = new THREE.LineLoop(geometry, material);
    ring.renderOrder = 20;
    stage.guests.add(ring);
  };

  const placeMarker = () => {
    if (!stage || !ring || !marker || !live) return;
    const canvas = stage.renderer.domElement, rect = canvas.getBoundingClientRect();
    const projected = new stage.lib.THREE.Vector3(...point).project(stage.camera);
    marker.hidden = projected.z < -1 || projected.z > 1 || projected.x < -1.2 || projected.x > 1.2 || projected.y < -1.2 || projected.y > 1.2;
    marker.style.left = `${rect.left - host.getBoundingClientRect().left + (projected.x + 1) * rect.width / 2}px`;
    marker.style.top = `${rect.top - host.getBoundingClientRect().top + (1 - projected.y) * rect.height / 2}px`;
  };

  const syncRing = () => {
    if (!ring) return;
    const old = ring;
    stage.guests.remove(old);
    old.geometry.dispose(); old.material.dispose(); ring = null;
    makeGripLine(stage.lib.THREE);
  };

  const ray = event => {
    const rect = stage.renderer.domElement.getBoundingClientRect();
    const ndc = new stage.lib.THREE.Vector2((event.clientX - rect.left) / rect.width * 2 - 1,
      1 - (event.clientY - rect.top) / rect.height * 2);
    const caster = new stage.lib.THREE.Raycaster();
    caster.setFromCamera(ndc, stage.camera);
    return caster;
  };

  const down = event => {
    if (!stage || pointer !== null || event.button !== 0) return;
    event.preventDefault(); event.stopPropagation();
    const THREE = stage.lib.THREE;
    const n = new THREE.Vector3().subVectors(stage.camera.position, stage.controls.target).normalize();
    dragPlane = new THREE.Plane().setFromNormalAndCoplanarPoint(n, new THREE.Vector3(...point));
    const hit = ray(event).ray.intersectPlane(dragPlane, new THREE.Vector3());
    if (!hit) return;
    offset = new THREE.Vector3(...point).sub(hit);
    pointer = event.pointerId; stage.controls.enabled = false;
    marker.setPointerCapture(event.pointerId);
  };
  const move = event => {
    if (pointer !== event.pointerId || !stage) return;
    const hit = ray(event).ray.intersectPlane(dragPlane, new stage.lib.THREE.Vector3());
    if (!hit) return;
    point = clamp(hit.add(offset).toArray());
    current.point = [...point];
    onChange([...point]);
    syncRing(); placeMarker();
  };
  const up = event => {
    if (pointer !== event.pointerId) return;
    pointer = null; dragPlane = null;
    if (stage) stage.controls.enabled = true;
    if (marker?.hasPointerCapture?.(event.pointerId)) marker.releasePointerCapture(event.pointerId);
  };

  marker = document.createElement('button');
  marker.hidden = true;
  marker.type = 'button'; marker.className = 'pv-pin'; marker.setAttribute('aria-label', 'Переместить хват');
  marker.style.position = 'absolute'; marker.style.zIndex = '4'; marker.style.touchAction = 'none';
  marker.addEventListener('pointerdown', down);
  marker.addEventListener('pointermove', move);
  marker.addEventListener('pointerup', up);
  marker.addEventListener('pointercancel', up);
  marker.addEventListener('lostpointercapture', up);
  host.append(marker);

  const token = ++sequence;
  (async () => {
    try {
      const target = new URL(url, location.href);
      if (target.origin !== location.origin) throw new Error('Модель должна загружаться из BuildBible.');
      const [{ Stage3D, loadModel, THREE }, { buffer }] = await Promise.all([
        import('../viewer3d.js'), checkedResourceBytes({ url: target.href, sha }, {
          fetcher: (address, options = {}) => fetch(address, { ...options, signal: abort.signal }),
        }),
      ]);
      if (!live || token !== sequence) return;
      stage = new Stage3D(host);
      stage.lib = { THREE };
      stage.near = .77;
      const model = await loadModel(target.href, '.glb', () => { throw new Error('GLB не должен загружать внешние файлы.'); }, buffer);
      if (!live || token !== sequence) {
        model.root.traverse(o => {
          o.geometry?.dispose();
          for (const material of (Array.isArray(o.material) ? o.material : [o.material])) {
            if (!material) continue;
            for (const value of Object.values(material)) if (value?.isTexture) value.dispose();
            material.dispose();
          }
        });
        return;
      }
      const authored = { position: model.root.position.clone(), quaternion: model.root.quaternion.clone(), scale: model.root.scale.clone() };
      stage.put(0, model);
      model.root.position.copy(authored.position); model.root.quaternion.copy(authored.quaternion); model.root.scale.copy(authored.scale);
      model.root.updateMatrixWorld(true);
      stage.frameModels();
      await model.ready;
      if (!live || token !== sequence) return;
      makeGripLine(THREE);
      stage.onFrame = placeMarker;
      stage.camera.updateMatrixWorld();
      onReady();
      placeMarker();
    } catch (error) { tell(error?.message || error); }
  })();

  return {
    dispose() {
      if (!live) return;
      live = false; sequence++;
      abort.abort();
      marker.removeEventListener('pointerdown', down); marker.removeEventListener('pointermove', move);
      marker.removeEventListener('pointerup', up); marker.removeEventListener('pointercancel', up);
      marker.removeEventListener('lostpointercapture', up);
      marker.remove();
      if (stage) { stage.onFrame = null; stage.dispose(); stage = null; }
    },
    look(side) {
      if (!stage || !sides.has(side)) return;
      if (side === 'corner') stage.resetView();
      else stage.lookFrom(side);
      stage.camera.updateMatrixWorld();
      placeMarker();
    },
    setGrip(next) {
      current = copyGrip(next); point = clamp(current.point); current.point = [...point];
      if (stage && ring) syncRing();
      placeMarker();
    },
    resetView() { stage?.resetView(); placeMarker(); },
  };
}
