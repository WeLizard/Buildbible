// «Куда ляжет картинка»: ответ прямо на модели, а не рамкой поверх окна.
//   Смотришь оттуда же, откуда снимешь: закрасится чистое, заштрихованное не закрасится.
//   Смотришь со стороны на выбранный слой: он светит на модель как проектор — видны сам снимок, луч и обведённое пятно света.
// Пятно считает тот же шейдер, что и запекание (Baker.landing), поэтому показ не расходится с результатом.
import * as THREE from '/static/vendor/three/three.module.js';
import { GLSL_ALIGN } from './bake.js';

const PINK = 0xff6a88, SLIDE = 0.26;      // снимок в «проекторе» меньше кадра: луч от него расходится до настоящего размера
const VS = `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;
const FS_SLIDE = `
precision highp float; varying vec2 vUv;
uniform sampler2D uImage; uniform float uHas; uniform float uFade;
${GLSL_ALIGN}
void main(){
  float e = min(min(vUv.x, 1.0 - vUv.x), min(vUv.y, 1.0 - vUv.y)), rim = 1.0 - step(0.008, e);
  vec4 t = vec4(0.0);
  if (uHas > 0.5) { t = texture2D(uImage, alignUv(vUv)); t.a *= 0.92; }
  t = mix(vec4(mix(vec3(0.16, 0.12, 0.14), t.rgb, t.a), 0.28 + 0.66 * t.a), vec4(1.0, 0.416, 0.533, 1.0), rim);
  gl_FragColor = vec4(t.rgb, t.a * uFade);
  #include <colorspace_fragment>
}`;

function slideMaterial() {
  return new THREE.ShaderMaterial({ vertexShader: VS, fragmentShader: FS_SLIDE, transparent: true, depthWrite: false, side: THREE.DoubleSide,
    uniforms: { uImage: { value: null }, uHas: { value: 0 }, uFade: { value: 1 }, uAlign: { value: new THREE.Vector4(0, 0, 0, 1) } } });
}

// оси, центр и полуширина кадра слоя на расстоянии along от точки съёмки (плюс — к камере)
export function frameAt(L, along) {
  const m = new THREE.Matrix4().fromArray(L.m), x = new THREE.Vector3(), y = new THREE.Vector3(), z = new THREE.Vector3(), eye = new THREE.Vector3().setFromMatrixPosition(m);
  m.extractBasis(x, y, z); x.normalize(); y.normalize(); z.normalize();
  const dist = L.dist || 2, center = eye.clone().addScaledVector(z, along - dist);
  const half = L.ortho ? L.scale / 2 : Math.tan(THREE.MathUtils.degToRad(L.fov) / 2) * Math.max(dist - along, 1e-3);
  return { x, y, z, eye, dist, center, half };
}

export function initLanding({ S, $, renderer, overlay, baker, camera, controls, layerDesc, draft, sameView, clip, radius }) {
  const root = new THREE.Group(), small = new THREE.Group(); overlay.add(root, small);
  const plane = new THREE.PlaneGeometry(2, 2), slide = new THREE.Mesh(plane, slideMaterial());
  const beamG = new THREE.BufferGeometry(), edgeG = new THREE.BufferGeometry();
  beamG.setAttribute('position', new THREE.BufferAttribute(new Float32Array(8 * 3), 3));
  beamG.setAttribute('color', new THREE.BufferAttribute(new Float32Array(8 * 4), 4));
  beamG.setIndex([0, 1, 5, 0, 5, 4, 1, 2, 6, 1, 6, 5, 2, 3, 7, 2, 7, 6, 3, 0, 4, 3, 4, 7]);
  edgeG.setAttribute('position', beamG.attributes.position); edgeG.setAttribute('color', new THREE.BufferAttribute(new Float32Array(8 * 4), 4)); edgeG.setIndex([0, 4, 1, 5, 2, 6, 3, 7]);
  const paint = (g, near, far) => { const c = new THREE.Color(PINK), a = g.attributes.color; for (let i = 0; i < 8; i++) a.setXYZW(i, c.r, c.g, c.b, i < 4 ? near : far); };
  paint(beamG, 0.3, 0.015); paint(edgeG, 0.95, 0.12);
  const beam = new THREE.Mesh(beamG, new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, side: THREE.DoubleSide }));
  const edges = new THREE.LineSegments(edgeG, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false }));
  slide.renderOrder = 6; beam.renderOrder = 4; edges.renderOrder = 5;
  for (const o of [slide, beam, edges]) { o.frustumCulled = false; root.add(o); }
  root.visible = false;
  let aim = false, shown = '';      // aim — курсор на кнопке съёмки или генерации: показать будущий кадр, даже если выбран слой

  function place(mesh, L, along, half) {
    const f = frameAt(L, along), k = half ?? f.half, U = mesh.material.uniforms;
    mesh.matrixAutoUpdate = false;
    mesh.matrix.makeBasis(f.x.clone().multiplyScalar(k), f.y.clone().multiplyScalar(k), f.z).setPosition(f.center); mesh.matrixWorldNeedsUpdate = true;
    U.uImage.value = L.image || null; U.uHas.value = L.image ? 1 : 0;
    U.uAlign.value.set(L.alignX || 0, L.alignY || 0, THREE.MathUtils.degToRad(L.alignRot || 0), L.alignZoom || 1);
    return f;
  }
  const corners = (f) => [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([a, b]) => f.center.clone().addScaledVector(f.x, a * f.half).addScaledVector(f.y, b * f.half));

  function projector(L) {
    // проектор стоит снаружи модели, но не дальше, чем видно в окне; внутри модели его не рисуем — остаётся обводка
    const R = radius(), f0 = frameAt(L, 0), high = 2 * camera.position.distanceTo(controls.target) * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2), along = Math.min(R * 1.2, high * Math.max(0.5, camera.aspect * 0.42));
    if (along < R * 0.6) return;
    const k = Math.min(f0.half, R) * SLIDE, f = place(slide, L, along, k), near = corners({ ...f, half: k }), far = corners(f0), p = beamG.attributes.position;
    near.concat(far).forEach((v, i) => p.setXYZ(i, v.x, v.y, v.z)); p.needsUpdate = true;
    // снимок не загораживает модель, когда смотришь почти вдоль луча
    const back = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 2), t = Math.min(1, Math.max(0, (0.97 - back.dot(f.z)) / 0.2)), fade = t * t * (3 - 2 * t);
    slide.material.uniforms.uFade.value = fade; beam.material.opacity = fade; edges.material.opacity = fade;
    root.visible = fade > 0.01;
  }
  // остальные слои — маленькие снимки вокруг модели, каждый на своей стороне
  function others(cur) {
    const list = S.showCams ? S.layers.filter((l) => l !== cur && !(l.proj === 'cyl' && l.cyl)) : [], R = radius();
    while (small.children.length < list.length) { const m = new THREE.Mesh(plane, slideMaterial()); m.renderOrder = 3; m.frustumCulled = false; small.add(m); }
    small.children.forEach((m, i) => { m.visible = i < list.length; if (m.visible) place(m, list[i], R * 1.6, R * 0.13); });
  }
  function target() {      // какой слой показывать и смотрим ли мы его же глазами
    if (!S.showLand || S.alignMode || S.viewMode === 'weight' || S.ownerView) return null;
    if (S.through) return { L: S.through, own: true, made: true };
    const d = draft(), sel = S.layers[S.sel];
    if (aim || !sel) return { L: d, own: true, made: false };
    return { L: sel, own: sameView(d) === sel, made: true };
  }
  function note(t) {
    const say = !t ? '' : t.own ? 'own' : `side ${t.L.name} ${t.L.image ? 1 : 0}`;
    if (say === shown) return; shown = say;
    const box = $('#landNote'), f = $('#frame');
    f.classList.toggle('aim', !!t && t.own && !t.made); f.classList.toggle('off', !t || !t.own);
    box.replaceChildren(); box.style.display = t ? '' : 'none';
    const add = (cls, text) => { const s = document.createElement('span'); if (cls) { const i = document.createElement('i'); i.className = cls; s.append(i); } s.append(text); box.append(s); };
    if (!t) return;
    if (t.own) { add('yes', 'закрасится'); add('weak', 'вскользь, бледнее'); add('no', 'не закрасится'); }
    else add('yes', `сюда светит слой «${t.L.name}»${t.L.image ? '' : ' (картинки ещё нет)'}`);
  }
  return {
    aim(on) { aim = on; },
    // после обычного кадра окна: пятно света по модели, затем снимок и луч уходят в общий слой поверх
    frame() {
      const t = baker() ? target() : null; note(t);
      root.visible = false; others(t && t.made ? t.L : null);
      if (!t) return;
      // готовый рисунок ничем не закрываем — только обводим; пустой кадр объясняем штриховкой или светом
      const plan = !t.L.image && (S.mode === 'orbit' || S.mode === 'point');
      baker().landing(layerDesc(t.L), camera, { miss: plan && t.own ? 1 : 0, tint: plan && !t.own ? 1 : 0, clip: clip(), size: renderer.getDrawingBufferSize(new THREE.Vector2()), ratio: renderer.getPixelRatio() });
      if (!t.own && !(t.L.proj === 'cyl' && t.L.cyl)) projector(t.L);
    },
  };
}
