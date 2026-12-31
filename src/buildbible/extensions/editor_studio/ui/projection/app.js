import * as THREE from '/static/vendor/three/three.module.js';
import { OrbitControls } from '/static/vendor/three/controls/OrbitControls.js';
import { GLTFLoader } from '/static/vendor/three/loaders/GLTFLoader.js';
import { TransformControls } from '/static/vendor/three/controls/TransformControls.js';
import { Baker } from './bake.js';
import { initCaptureKit } from './gen.js';
import { createHistory, createRasterSnap, dirtyRectSnapshot } from './history.js';
import { initPOI } from './poi.js';
import { floatingWindow } from './floating.js';
import { initPictureTools } from './picture-tools.js';
import { initRelief } from './relief.js';
import { crc32, png16 } from './pixels.js';
import { initLanding } from './landing.js';
import * as NV from './next-view.js';
import { splitMeshParts, inspectMeshShells } from './meshsplit.js';
import { initUV } from './uv.js';
import { drawLayout, meshUV } from './uv-measure.js';
import { seamCut } from './seam.js';
import { createPaintover } from './paintover.js';
import { wirePaintoverRegistration } from './paintover-register.js';
import { bindSourcePrimitive, sourcePrimitive, sourcePrimitiveScope } from './surface-address.js';
import { wireMaterialRebuild } from './material-rebuild.js';
import { createMaterialProject, materialLayerImage, readMaterialProject } from './material-project.js';
import { projectOf } from '/static/kit/kit.mjs';
import { readProjectionResource } from '/static/kit/resource-input.mjs';
const ROUTE = new URLSearchParams(location.search);
const PROJECT_ID = ROUTE.get('project') || '';
const RESOURCE_PROJECT = PROJECT_ID ? projectOf(PROJECT_ID) : null;
const PROJECT_SCOPE = RESOURCE_PROJECT?.scope || 'standalone';
const scopedKey = key => `bb:projection:${encodeURIComponent(PROJECT_SCOPE)}:${key}`;
const scopedDb = key => `bb:projection:${encodeURIComponent(PROJECT_SCOPE)}:${key}`;
let PAINTOVER;
let materialSource = null;
let materialProject, materialDialog;
const MATERIAL_STATE_KEY = 'pbrMaterialLayers';
let donorBusy = false;

const $ = (s) => document.querySelector(s);
const canvas = $('#view');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
const modelScene = new THREE.Scene();
modelScene.background = new THREE.Color(0x232327);
const overlay = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(39.6, 1, 0.02, 60);       // 50 мм на сенсоре 36 мм
camera.position.set(0.8, 1.55, 1.7);
modelScene.add(camera);
const head = new THREE.DirectionalLight(0xffffff, 2.0);
head.position.set(0.5, 0.8, 1);
camera.add(head);
modelScene.add(new THREE.HemisphereLight(0xffffff, 0x555560, 1.7));
const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
controls.dampingFactor = 0.12;
controls.target.set(0, 1.4, 0);

// ---------------------------------------------------------------- состояние
const S = {
  mode: 'orbit',
  zone: { point: new THREE.Vector3(0, 1.5, 0), size: 0.30, rIn: 0.10, rOut: 0.18, fall: true, set: false },
  protect: false, holes: false, harmonize: false, symmetry: false, clip: { on: false, axis: 'view', pos: null, quat: null, flip: false, show: true }, paint: null, layers: [], sel: -1, nextId: 1, multi: new Set(), focal: 1000, lastView: '', lastViewAt: null,
  viewMode: 'result',
  // сведение: 'stack' — слои стопкой (верхний главнее, точка у одного слоя, на стыке смешивается только тон); 'average' — прежнее среднее по углу
  // стопка: верхний видящий слой красит точку (строго). S.stack.delta — прежнее «главенство», только для сценариев
  blend: 'stack', stack: { islands: true, tone: 24, seam: 2 }, ownerView: false, ownStats: null,
  paintOn: true,      // показывать докраску кистью (общий слой поверх всех)
  brush: { r: 40, hard: 0.35, strength: 0.9, color: '#d9a08c', edgeRound: 0.5, blur: 0.6, crossSeam: true },
  orthoLayers: true, flat: false, through: null, showLand: true, showCams: false,
  rev: 0,
};
const hist = createHistory();
const sliderSync = [];      // ползунки сообщают своё текущее значение, когда его меняет код (выбор слоя, синхронизация зоны)
const meshes = [];
const SRC_LAYER = 30;      // слой исходного меша, разбитого на части: камера и пекарь его не видят
const triCount = (g) => (g.index ? g.index.count : g.attributes.position.count) / 3;
let captureKit = null;
let POI = null;
let UV = null, RELIEF = null;
let baker = null;
let baseMat = null, flatMat = null;
const whiteTex = new THREE.DataTexture(new Uint8Array([255, 255, 255, 255]), 1, 1);
whiteTex.needsUpdate = true;
// Строка сообщений: на экране две строки, целиком — в подсказке. quiet — служебное (запекание, автосохранение): оно не
// затирает свежий итог действия, пока его читают
let statusHeld = 0;
const status = (t, quiet = false) => {
  const now = performance.now(); if (quiet && now < statusHeld) return;
  statusHeld = quiet || t.endsWith('…') ? 0 : now + 12000;
  const e = $('#status'); e.textContent = t; e.title = t;
};

async function openCardModel() {
  if (!RESOURCE_PROJECT) return;
  const resource = await readProjectionResource(RESOURCE_PROJECT);
  if (!resource) return;
  const file = new File([resource.buffer], resource.name, { type: 'model/gltf-binary' });
  const priorModel = await idbGet('model');
  const hasWork = S.layers.length || S.paint || materialProject?.active().length || priorModel;
  if (hasWork && !confirm(`Открыть принятую модель «${resource.name}»? Слои и докраска текущей сессии этой вещи заменятся.`)) {
    status('Прежняя сессия сохранена; принятую модель не открывала.'); return;
  }
  const loaded = await loadModelFile(file, { replacementConfirmed: true });
  if (loaded) status(`Открыта принятая модель «${resource.name}» из карточки вещи.`);
  else status(`Оставлена прежняя сессия; модель «${resource.name}» не открыта.`);
}

// ---------------------------------------------------------------- модель (любая) и точки интереса
// Модель не зашита: грузится любой GLB (кнопка, перетаскивание на окно, или сохранённая в браузере с прошлого раза).
// Точки интереса (кнопки «Лицо», «Кисть»…) строятся из костей, если они есть (имена Mixamo, Rigify, VRM, Unreal, Blender), иначе из объёмов модели:
// человек без костей определяется по габариту, предмет разбивается на области (k-means по вершинам). Свои точки можно запоминать, переименовывать и удалять.
S.subject = { name: 'model.glb', type: 'auto', resolved: 'object', fromFile: false, bones: 0, anchors: null, bbox: null, H: 1, ext: 1 };
S.pois = [];
let subjectRoot = null;
// первый запуск без сохранённой модели: пустая сцена и подсказка вместо шаблона; оверлей уходит, как только модель загружена
function syncDonorControls() {
  const donor=PAINTOVER?.currentDonor();
  $('#donorCapture').disabled=donorBusy||!meshes.length;
  $('#donorApply').disabled=donorBusy||!donor;
  $('#donorStatus').textContent=donor?'Донор снят. Выбери зону назначения.':'Выбери зону на доноре и запомни её. Затем выдели зону назначения.';
}
function syncEmptyState() {
  syncDonorControls();
  const empty = !meshes.length;
  $('#emptyState').style.display = empty ? 'flex' : 'none';
  if (empty) $('#subjInfo').textContent = 'модель не загружена';
}
function embeddedAlbedo(parser, material, materialIndex) {
  if (!material?.map) return null;
  const pbr = parser.json.materials?.[materialIndex]?.pbrMetallicRoughness;
  const ref = pbr?.baseColorTexture;
  const texture = parser.json.textures?.[ref?.index];
  const image = parser.json.images?.[texture?.source];
  if (!ref || ref.texCoord || ref.extensions || texture?.extensions || image?.bufferView === undefined ||
      pbr.baseColorFactor?.some(value => value !== 1) || !material.map.image) return null;
  const map = material.map;
  map.generateMipmaps = false;
  map.minFilter = THREE.LinearFilter;
  return map;
}

function setBaseAtlas(texture, name = '', file = null) {
  RELIEF?.baseChanged();
  const previous = baker.base;
  if (previous && previous !== texture && previous !== S.embeddedBase) previous.dispose();
  baker.base = texture;
  S.baseBlob = file;
  S.baseSaved = false;
  S.baseName = name;
  $('#baseName').textContent = name || 'нет';
}

function syncMaterialSelector() {
  const select = $('#editMaterial');
  select.replaceChildren();
  $('#materialScope').hidden = !S.materialScoped;
  if (!S.materialScoped) return;
  for (const [index, entry] of [...S.materialMaps].sort(([a],[b]) => a-b))
    select.add(new Option(entry.name, String(index)));
  select.value = String(S.activeMaterial);
}
function selectMaterial(index) {
  const entry = S.materialMaps.get(index);
  if (index === S.activeMaterial || !entry) return;
  // setBaseAtlas recognises the current embedded map and leaves it in the cache.
  setBaseAtlas(entry.map, 'Альбедо из GLB');
  S.activeMaterial = index;
  S.embeddedBase = entry.map;
  S.solo = S.partSel = S.partHover = null;
  $('#editMaterial').value = String(index);
  applyParts(true);
  scheduleBake(20);
}

async function loadModel(src, { quiet = false, replacing = false, slot } = {}) {
  const loader = new GLTFLoader();
  const gltf = typeof src === 'string' ? await loader.loadAsync(src) : await new Promise((res, rej) => loader.parse(src.buffer, '', res, rej));
  const storesResourcesInFile = [...(gltf.parser.json.buffers || []), ...(gltf.parser.json.images || [])]
    .every(resource => !resource.uri || resource.uri.startsWith('data:'));
  const assetSha256 = typeof src !== 'string' && storesResourcesInFile && crypto.subtle
    ? Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', src.buffer)), n => n.toString(16).padStart(2, '0')).join('')
    : null;
  if (replacing) {
    let found = false;
    gltf.scene.traverse(mesh => {
      if (mesh.isMesh && (slot == null || [mesh.material].flat().some(mat => gltf.parser.associations.get(mat)?.materials === slot))) found = true;
    });
    if (!found) throw Error('В модели нет подходящей поверхности для проекции.');
    disposeLayersForNewSubject(); S.pois = []; S.subject.type = 'auto';
  }
  materialSource = assetSha256 && /\.glb$/i.test(src.name) ? src.buffer : null;
  S.source = typeof src === 'string' ? null : { name: src.name || 'model.glb', buffer: src.buffer, sha: assetSha256 };      // из него собирается модель с новой развёрткой
  if (subjectRoot) {
    modelScene.remove(subjectRoot);
    subjectRoot.traverse((o) => { if (o.isMesh) { o.geometry.dispose(); } });
    subjectRoot = null;
  }
  meshes.length = 0;
  if (!baseMat) { baseMat = new THREE.MeshStandardMaterial({ roughness: 0.85, metalness: 0, side: THREE.DoubleSide }); flatMat = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }); }
  const seen = new Map();
  let textured = false;
  const srcMeshes = [];
  gltf.scene.traverse((o) => { if (o.isMesh) srcMeshes.push(o); });      // список до разбиения: traverse иначе обошёл бы и новые части
  const previousMaps = S.materialMaps;
  const previousEmbedded = S.embeddedBase;
  const materialCount = gltf.parser.json.materials?.length || 0;
  const editable = new Map();
  const unsupported = new Set();
  for (const mesh of srcMeshes) {
    const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    for (const material of materials) {
      const index = gltf.parser.associations.get(material)?.materials;
      if (!Number.isInteger(index)) continue;
      if (materials.length !== 1 || !mesh.geometry.attributes.uv) {
        unsupported.add(index);
        continue;
      }
      const map = embeddedAlbedo(gltf.parser, material, index);
      if (map) editable.set(index, {map, name: material.name || `Материал ${index + 1}`});
    }
  }
  for (const index of unsupported) editable.delete(index);
  const indexOfMesh = mesh => Array.isArray(mesh.material) ? null : gltf.parser.associations.get(mesh.material)?.materials ?? null;
  if (materialCount === 1 && srcMeshes.some(mesh => indexOfMesh(mesh) !== 0)) editable.clear();
  // Hiding a drawable parent also hides its children in Three.js. Keep this graph in legacy mode.
  const nestedMaterials = materialCount > 1 && srcMeshes.some(mesh => {
    for (let parent = mesh.parent; parent; parent = parent.parent)
      if (parent.isMesh && indexOfMesh(parent) !== indexOfMesh(mesh)) return true;
    return false;
  });
  // Automated jobs set their own isolation, including an explicitly selected material; ?materials asks for the same choice as in the window.
  const isolated = SANDBOX && !new URLSearchParams(location.search).has('materials');
  if (nestedMaterials && !isolated) editable.clear();
  S.materialMaps = materialCount > 1 && isolated ? new Map() : editable;
  S.activeMaterial = [...S.materialMaps.keys()].sort((a,b) => a-b)[0] ?? null;
  S.materialScoped = materialCount > 1 && S.activeMaterial !== null;
  const embedded = S.materialMaps.get(S.activeMaterial)?.map || null;
  for (const o of srcMeshes) {
    const identity = sourcePrimitive(gltf.parser, o, assetSha256);
    bindSourcePrimitive(o, identity);
    { const a = gltf.parser.associations.get(o); o.userData.primitive = a && Number.isInteger(a.meshes) ? { mesh: a.meshes, primitive: a.primitives ?? 0 } : null; }
    const mats = Array.isArray(o.material) ? o.material : [o.material];
    if (mats.some((mm) => mm && mm.map && mm.map.image)) textured = true;
    o.userData.sourceMaterialIndex = mats.length === 1 ? gltf.parser.associations.get(mats[0])?.materials ?? null : null;
    const matNames = mats.map((mm) => (mm && mm.name) || '');
    // материал «PART_<имя>» — деталь задана при выгрузке (выключатель части): меш целиком, имя детали = <имя>, без деления на оболочки
    const named = matNames.length === 1 && /^PART_/.test(matNames[0]) ? matNames[0].slice(5) : null;
    if (named) o.name = named;
    let k = o.name || 'part'; const c = (seen.get(k) || 0) + 1; seen.set(k, c); if (c > 1) k += '#' + c;
    o.userData.partKey = k; o.userData.matName = matNames[0] || ''; o.material = baseMat; o.frustumCulled = false;
    o.userData.tris = triCount(o.geometry);
    if (named) { o.userData.splitNote = 'деталь из выгрузки'; meshes.push(o); continue; }
    const sp = splitMeshParts(THREE, o, matNames);
    o.userData.splitNote = sp.note;
    if (!sp.items.length) { meshes.push(o); continue; }
    o.layers.set(SRC_LAYER);      // исходник остаётся в графе (матрица и дети), но не рисуется: рисуются его части
    for (const it of sp.items) {
      const sub = new THREE.Mesh(it.geometry, baseMat);
      sub.name = `${o.name || k} · ${it.label}`;
      sub.userData.partKey = `${k}/${it.suffix}`; sub.userData.matName = it.matName; sub.userData.srcMesh = o; sub.userData.sourceMaterialIndex = o.userData.sourceMaterialIndex; sub.userData.tris = it.tris;
      sub.frustumCulled = false;
      bindSourcePrimitive(sub, identity, it.sourceTriangles); sub.userData.sourceTriangles = it.sourceTriangles;
      o.add(sub); meshes.push(sub);
    }
  }
  if (!meshes.length) throw new Error('в файле нет мешей');
  subjectRoot = gltf.scene; modelScene.add(subjectRoot); modelScene.updateMatrixWorld(true);
  // см/мм-фикстуры (Tripo и подобные) ломают far камеры и depth-точность: габарит вне метрового диапазона приводим масштабом корня
  const uExt = Math.max(...new THREE.Box3().setFromObject(subjectRoot).getSize(new THREE.Vector3()).toArray());
  S.subject.unitScale = 1;
  if (uExt > 50 || uExt < 0.02) {
    const f = Math.pow(10, -Math.ceil(Math.log10(uExt)));
    subjectRoot.scale.multiplyScalar(f); modelScene.updateMatrixWorld(true);
    S.subject.unitScale = f;
  }
  const noUV = meshes.filter((m) => !m.geometry.attributes.uv);
  S.subject.name = typeof src === 'string' ? src : (src.name || 'model.glb'); S.subject.fromFile = typeof src !== 'string';
  S.subject.noUV = noUV.length;
  if (!baker) {
    baker = new Baker(renderer, modelScene, meshes);
    // потеря WebGL-контекста (бывает на слабых/программных драйверах) стирает содержимое буферов: покрытие и атлас нужно перестроить
    renderer.domElement.addEventListener('webglcontextrestored', () => { baker.covDone = false; scheduleBake(30); });
  } else { baker.covDone = false; }
  setBaseAtlas(embedded, embedded ? 'Альбедо из GLB' : '');
  S.embeddedBase = embedded;
  S.sourceUv = meshes.map(mesh => mesh.geometry.attributes.uv?.array.slice() || null);
  const nextMaps = new Set([...S.materialMaps.values()].map(entry => entry.map));
  const oldMaps = new Set([previousEmbedded, ...[...(previousMaps?.values() || [])].map(entry => entry.map)]);
  for (const map of oldMaps) if (map && !nextMaps.has(map)) map.dispose();
  syncMaterialSelector();
  S.parts = meshes.map((m) => ({ key: m.userData.partKey, name: m.name || m.userData.partKey, mat: m.userData.matName || '', materialIndex: m.userData.sourceMaterialIndex, tris: Math.round(m.userData.tris ?? triCount(m.geometry)), show: true, bake: true, note: m.userData.splitNote || '' }));
  S.solo = null; S.partSel = null; S.partHover = null;
  S.partsNote = S.parts.length === 1 ? [...new Set(srcMeshes.map((o) => o.userData.splitNote).filter(Boolean))].join('; ') : '';      // пояснение нужно только когда часть одна: иначе список уже показывает разбиение
  applyParts(true);
  computeSubject();
  const box = new THREE.Box3().setFromObject(subjectRoot), c = box.getCenter(new THREE.Vector3()), ext = Math.max(...box.getSize(new THREE.Vector3()).toArray());
  controls.target.copy(c); camera.position.set(c.x, c.y, c.z + (ext * 1.2) / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2))); controls.update();      // кадр по ТЕКУЩЕМУ fov камеры: S.focal ещё может быть не синхронизирован (первая загрузка), а при «Орто» прежние ext*1.4 давали пару сантиметров
  baker.fallback.set(...(S.subject.resolved === 'humanoid' ? [0.55, 0.38, 0.32] : [0.45, 0.45, 0.45]));
  renderPOIs();
  const tris = meshes.reduce((a, m) => a + (m.userData.tris ?? triCount(m.geometry)), 0);
  status(`Модель «${S.subject.name}»: ${meshes.length} частей, ${Math.round(tris)} треугольников, ${S.subject.resolved === 'humanoid' ? 'человек' : 'предмет'}${S.subject.bones ? `, костей ${S.subject.bones}` : ''}.` + (noUV.length ? ` ВНИМАНИЕ: у ${noUV.length} частей нет UV, их красить нельзя.` : '') + (S.partsNote ? ` Части модели: ${S.partsNote}.` : '') + (S.subject.unitScale !== 1 ? ` Единицы нормализованы ×${S.subject.unitScale}: габарит ${uExt.toFixed(1)} м → ${(uExt * S.subject.unitScale).toFixed(2)} м.` : ''));
  const loadWarns = [];
  if (nestedMaterials) loadWarns.push('Выбор атласа недоступен у вложенных мешей с разными материалами.');
  if (textured && !embedded) loadWarns.push('Встроенный материал требует ручного импорта атласа: сейчас автоматически поддерживается встроенное альбедо одного материала на UV0');
  if (noUV.length) loadWarns.push(`У ${noUV.length} из ${meshes.length} частей модели нет UV-развёртки: проекция на них невозможна`);
  if (S.subject.unitScale !== 1) loadWarns.push(`Единицы нормализованы ×${S.subject.unitScale}: габарит ${uExt.toFixed(1)} м → ${(uExt * S.subject.unitScale).toFixed(2)} м`);
  if (loadWarns.length && !quiet) appToast(loadWarns.join('. '), noUV.length ? 'warn' : 'info', 12000);
  SYM.key = ''; UV?.modelChanged(); RELIEF?.modelChanged();
  syncEmptyState(); warmSmooth();
}
// Та же модель с другой развёрткой: слои, точки, части, камера и история остаются на месте.
async function reloadModel({ buffer, name }) {
  const flags = new Map(S.parts.map((p) => [p.key, { show: p.show, bake: p.bake }])), keep = { material: S.activeMaterial, solo: S.solo, partSel: S.partSel, eye: camera.position.clone(), target: controls.target.clone(), flat: S.flat };
  await loadModel({ buffer, name }, { quiet: true });
  if (S.materialMaps.has(keep.material)) selectMaterial(keep.material);
  for (const p of S.parts) Object.assign(p, flags.get(p.key)); S.solo = keep.solo; S.partSel = keep.partSel; applyParts(true);
  camera.position.copy(keep.eye); controls.target.copy(keep.target); controls.update(); await idbPut('model', { name, buffer });
}
function disposeLayersForNewSubject() {
  S.layers.splice(0);
  S.sel = -1; S.multi = new Set(); S.paint = null; hist.clear(); stroke = null; S.through = null;
  materialProject?.clear();
  renderLayers();
}
const BONE_RE = { head: /head|голова/i, neck: /neck|шея/i, hips: /hips|pelvis|root_?hip|bip.*pelvis|таз/i, spine: /spine|chest|torso|spine2|spine1|грудь/i, chest: /chest|upper_?chest|грудь/i, hand: /hand|wrist|palm|кисть/i, foot: /foot|ankle|toe|stopa|стопа/i, elbow: /elbow|forearm|lower_?arm|локоть|предплеч/i, knee: /knee|колено/i, thigh: /thigh|up_?leg|upper_?leg|бедро/i, shin: /shin|calf|lower_?leg|голень/i };
// человек по форме, когда нет костей и подсказки в имени (костюм, скан, выгрузка Tripo): рост 0,3–2,6 м (модель бывает
// в уменьшенном масштабе сцены), глубина меньше 0,6 роста; на высоте голеней две ноги с пустым промежутком (считаются
// точки у средней глубины ног — хвост и шлейф сзади не мешают); верхние 3 % роста — узкая макушка по центру
// (руки в Т-позе ниже). Стул, стол, шкаф отсекаются макушкой: верх у них широкий.
// Сверено на костюме cybercat: сетка из Blender (рост 0,82) и GLB v9_1 с волосами (рост 1,05; середина между ногами 0 %,
// макушка 0,17 роста), и на модели стула (не человек).
function looksHuman(V, box) {
  const H = box.max.y - box.min.y, y0 = box.min.y, cx = (box.min.x + box.max.x) / 2;
  if (H < 0.3 || H > 2.6 || box.max.z - box.min.z > 0.6 * H) return false;
  const inBand = (p, a, b) => p.y >= y0 + a * H && p.y <= y0 + b * H;
  const legPts = V.filter((p) => inBand(p, 0.12, 0.28)); if (legPts.length < 50) return false;
  const zs = legPts.map((p) => p.z).sort((a, b) => a - b), zm = zs[zs.length >> 1];
  const leg = legPts.filter((p) => Math.abs(p.z - zm) < 0.08 * H).map((p) => p.x - cx); if (leg.length < 50) return false;
  const share = (f) => leg.filter(f).length / leg.length, gap = 0.008 * H;     // узко: у колен ноги почти смыкаются
  if (!(share((x) => Math.abs(x) < gap) < 0.02 && share((x) => x < -gap) > 0.3 && share((x) => x > gap) > 0.3)) return false;
  let lo = Infinity, hi = -Infinity, n = 0;
  for (const p of V) if (inBand(p, 0.97, 1.0)) { const x = p.x - cx; if (x < lo) lo = x; if (x > hi) hi = x; n++; }
  return n >= 10 && hi - lo < 0.3 * H && Math.abs((hi + lo) / 2) < 0.1 * H;
}
function computeSubject() {
  const V = [], v = new THREE.Vector3(), box = new THREE.Box3();
  const sampled = new Set();      // части одного меша делят буфер вершин: вершины выбираются один раз на исходный меш, иначе предмет перекошен в сторону разбитых частей
  for (const m of meshes) { const src = m.userData.srcMesh || m; if (sampled.has(src)) continue; sampled.add(src); const pos = m.geometry.attributes.position, step = Math.max(1, Math.floor(pos.count / 15000)); for (let i = 0; i < pos.count; i += step) { V.push(v.fromBufferAttribute(pos, i).applyMatrix4(m.matrixWorld).clone()); } }
  for (const p of V) box.expandByPoint(p);
  const size = box.getSize(new THREE.Vector3()), H = size.y, ext = Math.max(size.x, size.y, size.z), botY = box.min.y, topY = box.max.y, xmax = Math.max(Math.abs(box.min.x), Math.abs(box.max.x));
  const bones = []; subjectRoot.traverse((o) => { if (o.isBone) bones.push(o); });
  const boneNamed = (re) => bones.filter((b) => re.test(b.name));
  const hasHeadBone = boneNamed(BONE_RE.head).length > 0 && boneNamed(BONE_RE.hand).length > 0 && boneNamed(BONE_RE.foot).length > 0;
  const nameHint = meshes.some((m) => /body|head|man|woman|girl|boy|char|human|person|figure/i.test(m.name));
  // подсказка по имени — только для модели в человеческий рост: у вещи «HEADBAND», «body_strap» и т. п. точки тела ложатся мимо
  let resolved = S.subject.type === 'human' ? 'humanoid' : S.subject.type === 'object' ? 'object' : (hasHeadBone || (nameHint && H > 0.9) || looksHuman(V, box) ? 'humanoid' : 'object');
  Object.assign(S.subject, { resolved, bones: bones.length, bbox: { min: box.min.toArray(), max: box.max.toArray() }, H, ext });
  const nearest = (t) => { let b = null, bd = 1e18; for (const p of V) { const d = p.distanceToSquared(t); if (d < bd) { bd = d; b = p; } } return b.clone(); };
  const centroid = (f) => { const c = new THREE.Vector3(); let n = 0; for (const p of V) if (f(p)) { c.add(p); n++; } return n ? c.multiplyScalar(1 / n) : null; };
  const frontMax = (y0, y1) => { let b = null; for (const p of V) if (Math.abs(p.x) < 0.012 * ext && p.y >= y0 && p.y <= y1 && (!b || p.z > b.z)) b = p; return b ? b.clone() : null; };
  // слайдеры по размеру модели (метры): максимум кадра зависит от габарита
  const cap = Math.max(2.2, ext * 1.3);
  for (const id of ['#zSize', '#zIn', '#zOut']) $(id).max = String(id === '#zSize' ? cap : cap * 0.8);
  const pois = [];
  const add = (key, name, point, size, rIn, rOut, fall = true, dir = [0, 0, 1]) => pois.push({ id: key || ('p' + pois.length), key, name, point: point.toArray ? point.toArray() : point, size, rIn, rOut, fall, dir, user: false });
  if (resolved === 'humanoid') {
    const k = H / 1.7;                                               // размеры точек заданы для роста 1,7 м
    const bone = (re, side) => { const b = boneNamed(re).filter((x) => { const w = x.getWorldPosition(new THREE.Vector3()); return side == null || (side > 0 ? w.x > 0.02 * ext : w.x < -0.02 * ext); }); return b.length ? b[0].getWorldPosition(new THREE.Vector3()) : null; };
    const hb = bone(BONE_RE.head), hipb = bone(BONE_RE.hips), spb = bones.length ? bones.filter((b) => BONE_RE.spine.test(b.name)).map((b) => b.getWorldPosition(new THREE.Vector3())).sort((a, b) => b.y - a.y)[0] || null : null;
    const headY = hb ? hb.y : topY - 0.15 * k;
    const face = frontMax(headY - 0.02 * k, headY + 0.10 * k) || frontMax(topY - 0.20 * k, topY - 0.11 * k) || nearest(new THREE.Vector3(0, topY - 0.15 * k, 0.1 * k));
    const torso = frontMax(botY + 0.62 * H, botY + 0.74 * H) || (spb ? nearest(spb) : nearest(new THREE.Vector3(0, botY + 0.68 * H, 0)));
    const handR = bone(BONE_RE.hand, 1), handL = bone(BONE_RE.hand, -1), footR = bone(BONE_RE.foot, 1), footL = bone(BONE_RE.foot, -1);
    const pick = (b, f) => nearest(b || f);
    const hR = pick(handR, centroid((p) => p.x > xmax - 0.14 * k) || new THREE.Vector3(xmax, botY + 0.8 * H, 0)), hL = pick(handL, centroid((p) => p.x < -(xmax - 0.14 * k)) || new THREE.Vector3(-xmax, botY + 0.8 * H, 0));
    const fR = pick(footR, centroid((p) => p.y < botY + 0.07 * k && p.x > 0.02 * k) || new THREE.Vector3(0.1 * k, botY + 0.03, 0)), fL = pick(footL, centroid((p) => p.y < botY + 0.07 * k && p.x < -0.02 * k) || new THREE.Vector3(-0.1 * k, botY + 0.03, 0));
    add('FACE', 'Лицо', face, 0.30 * k, 0.10 * k, 0.18 * k);
    add('HEAD', 'Голова', face.clone().add(new THREE.Vector3(0, 0.04 * k, -0.08 * k)), 0.46 * k, 0.16 * k, 0.27 * k);
    add('HAND_R', 'Кисть →', hR, 0.26 * k, 0.08 * k, 0.14 * k); add('HAND_L', 'Кисть ←', hL, 0.26 * k, 0.08 * k, 0.14 * k);
    add('FOOT_R', 'Стопа →', fR, 0.34 * k, 0.10 * k, 0.18 * k); add('FOOT_L', 'Стопа ←', fL, 0.34 * k, 0.10 * k, 0.18 * k);
    add('TORSO', 'Торс', torso, 0.95 * k, 0.35 * k, 0.60 * k);
    add('BODY', 'Всё тело', new THREE.Vector3(0, (topY + botY) / 2, 0), Math.min(cap, Math.max(H, 2 * xmax) * 1.06), 9, 10, false);
    // дополнительные части для чек-листа редактора точек: кость, иначе пропорциональный ориентир на поверхности
    const neckB = bone(BONE_RE.neck), chestB = bone(BONE_RE.chest) || spb, hipB = hipb;
    const at = (y, x = 0) => frontMax(y - 0.03 * k, y + 0.03 * k) || nearest(new THREE.Vector3(x, y, 0.1 * k));
    const limb = (re, side, target, size) => { const b = bone(re, side); const pt = nearest(b || target); add(re === BONE_RE.elbow ? (side > 0 ? 'ELBOW_R' : 'ELBOW_L') : re === BONE_RE.knee ? (side > 0 ? 'KNEE_R' : 'KNEE_L') : re === BONE_RE.thigh ? (side > 0 ? 'THIGH_R' : 'THIGH_L') : (side > 0 ? 'SHIN_R' : 'SHIN_L'), (re === BONE_RE.elbow ? 'Локоть ' : re === BONE_RE.knee ? 'Колено ' : re === BONE_RE.thigh ? 'Бедро ' : 'Голень ') + (side > 0 ? '→' : '←'), pt, size * k, size * 0.33 * k, size * 0.6 * k); };
    add('NECK', 'Шея', neckB ? nearest(neckB) : at(topY - 0.22 * k), 0.24 * k, 0.08 * k, 0.14 * k);
    add('CHEST', 'Грудь', chestB ? nearest(chestB) : at(botY + 0.72 * H), 0.5 * k, 0.18 * k, 0.3 * k);
    add('BELLY', 'Живот', at(botY + 0.58 * H), 0.5 * k, 0.18 * k, 0.3 * k);
    add('PELVIS', 'Таз', hipB ? nearest(hipB) : at(botY + 0.50 * H), 0.55 * k, 0.2 * k, 0.33 * k);
    // без костей: руки в стороны (Т/А-поза, плечевой пояс шире 0,6 роста) — локоть на 0,6 пути от центра к кисти;
    // руки вниз — прежний ориентир у бока. Ноги — по середине сечения своей ноги на нужной высоте.
    let aLo = Infinity, aHi = -Infinity; for (const p of V) if (p.y > botY + 0.72 * H && p.y < botY + 0.9 * H) { if (p.x < aLo) aLo = p.x; if (p.x > aHi) aHi = p.x; }
    const armsOut = aHi - aLo > 0.6 * H;
    const legAt = (s, y) => { const c = centroid((p) => Math.abs(p.y - y) < 0.02 * H && s * p.x > 0.01 * H && Math.abs(p.x) < 0.25 * H); return new THREE.Vector3(c ? c.x : s * 0.10 * k, y, c ? c.z : 0); };
    for (const s of [1, -1]) {
      const hand = s > 0 ? hR : hL;
      limb(BONE_RE.elbow, s, armsOut ? new THREE.Vector3(hand.x * 0.6, hand.y, hand.z) : new THREE.Vector3(s * xmax * 0.8, botY + 0.62 * H, 0), 0.26);
      limb(BONE_RE.thigh, s, legAt(s, botY + 0.40 * H), 0.4);
      limb(BONE_RE.knee, s, legAt(s, botY + 0.28 * H), 0.3);
      limb(BONE_RE.shin, s, legAt(s, botY + 0.15 * H), 0.34);
    }
    S.subject.anchors = { face: face.toArray(), torso: torso.toArray(), handR: hR.toArray(), handL: hL.toArray(), footR: fR.toArray(), footL: fL.toArray(), botY, topY, H, xmax, k };
  } else {
    const ctr = box.getCenter(new THREE.Vector3());
    add('ALL', 'Всё', ctr, Math.min(cap, ext * 1.06), 9 * ext, 10 * ext, false);
    // детали вещи (группы материалов / PART_*): точка в центре детали, кадр по её габариту — деталь целиком в кадре
    if (meshes.length > 1 && meshes.length <= 24) for (const m of meshes) {
      const pb = new THREE.Box3(), pos = m.geometry.attributes.position, step = Math.max(1, Math.floor(pos.count / 4000));
      for (let i = 0; i < pos.count; i += step) pb.expandByPoint(v.fromBufferAttribute(pos, i).applyMatrix4(m.matrixWorld));
      if (pb.isEmpty()) continue;
      const pe = pb.getSize(new THREE.Vector3()), pm = Math.max(pe.x, pe.y, pe.z);
      add('PART_' + m.userData.partKey, m.name || m.userData.partKey, pb.getCenter(new THREE.Vector3()), Math.min(cap, Math.max(0.05, pm * 1.15)), 9 * pm, 10 * pm, false);
    }
    // области: k-means по вершинам (стартуем с самых дальних друг от друга точек)
    const K = Math.max(2, Math.min(8, Math.round(Math.cbrt(V.length / 400)) + 3)), cents = [V[0].clone()];
    while (cents.length < K) { let bi = 0, bd = -1; V.forEach((p, i) => { const d = Math.min(...cents.map((c) => c.distanceToSquared(p))); if (d > bd) { bd = d; bi = i; } }); cents.push(V[bi].clone()); }
    const asg = new Int32Array(V.length);
    for (let it = 0; it < 14; it++) {
      V.forEach((p, i) => { let bj = 0, bd = 1e18; cents.forEach((c, j) => { const d = c.distanceToSquared(p); if (d < bd) { bd = d; bj = j; } }); asg[i] = bj; });
      const sums = cents.map(() => ({ s: new THREE.Vector3(), n: 0 })); V.forEach((p, i) => { sums[asg[i]].s.add(p); sums[asg[i]].n++; });
      cents.forEach((c, j) => { if (sums[j].n) c.copy(sums[j].s).multiplyScalar(1 / sums[j].n); });
    }
    cents.forEach((c, j) => {
      const ds = []; V.forEach((p, i) => { if (asg[i] === j) ds.push(p.distanceTo(c)); }); if (ds.length < 20) return;
      ds.sort((a, b) => a - b); const r = ds[Math.floor(ds.length * 0.9)], size = Math.max(0.05, Math.min(cap, r * 2.3));
      const pt = nearest(c), up = c.y > ctr.y + 0.15 * size ? 'верх' : c.y < ctr.y - 0.15 * size ? 'низ' : 'середина';
      add(`R${j + 1}`, `Область ${j + 1} (${up})`, pt, size, size * 0.33, size * 0.6);
    });
    S.subject.anchors = null;
  }
  // сохранённые пользовательские точки (из прошлой сессии) добавляются после автоматических
  const keep = (S.pois || []).filter((p) => p.user);
  S.pois = pois.concat(keep);
  syncClipUI();
}
function applyPOI(p) {
  if (S.alignMode) { status('Вид заблокирован во время совмещения. Нажмите Esc или кнопку выхода.'); return; }
  Object.assign(S.zone, { size: p.size, rIn: p.rIn, rOut: p.rOut, fall: p.fall });
  // точка пользователя хранит вид камеры: положение относительно габарита модели (поэтому не уезжает, если модель заменили или масштабировали)
  let pt = p.point; const bb = S.subject.bbox;
  if (p.rel && bb) pt = [0, 1, 2].map((i) => bb.min[i] + p.rel[i] * (bb.max[i] - bb.min[i]));
  S.zone.point.set(...pt); S.zone.set = true;
  syncZoneUI(); updateZoneVisual();
  if (p.view) {
    if (p.view.focal && p.view.focal !== S.focal) setFocal(p.view.focal);
    flyTo(S.zone.point, p.view.dist, new THREE.Vector3(...p.view.dir));       // та же камера: направление, расстояние и фокусное, как были при запоминании
    leaveThrough();
    status(`${p.name}: вид камеры восстановлен (кадр ${S.zone.size.toFixed(2)} м).`);
    return;
  }
  const wholeFit = !p.fall && p.rIn > 5 * p.size ? 1 : FRAME_MARGIN;       // «Всё»: рамка уже подогнана под габарит, поле не добавляем
  flyTo(S.zone.point, distForFrame(S.zone.size * wholeFit), new THREE.Vector3(...(p.dir || [0, 0, 1])));
  leaveThrough();
  status(`${p.name}: рамка кадра ${S.zone.size.toFixed(2)} м. При необходимости уточните точку в режиме «Точка»; Пробел сохраняет ракурс.`);
}
function applyPreset(name) {      // совместимость со старым кодом и тестами: FACE, HEAD, TORSO, BODY, HAND, FOOT
  const key = name === 'HAND' ? 'HAND_L' : name === 'FOOT' ? 'FOOT_L' : name;
  const p = S.pois.find((x) => x.key === key) || S.pois.find((x) => x.key === name); if (p) applyPOI(p);
}
S.poiHidden = [];
S.poiPreset = 'auto'; S.poiMode = 'faces';
function renderPOIs() {
  const box = $('#poiBox'); if (!box) return; box.innerHTML = '';
  const hid = new Set(S.poiHidden);
  for (const p of S.pois) {
    if (hid.has(p.id)) continue;
    const g = document.createElement('span'); g.className = 'poi';
    const b = document.createElement('button'); b.textContent = p.name; b.dataset.poi = p.id; b.title = (p.user ? 'Своя точка (запоминает вид камеры)' : 'Автоматическая точка по ' + (S.subject.bones ? 'костям и объёмам' : 'объёму модели')) + ': клик перейти, двойной клик переименовать, × удалить';
    b.addEventListener('click', () => applyPOIUser(p));
    b.addEventListener('dblclick', () => { const n = prompt('Название точки', p.name); if (n) { p.name = n.slice(0, 40); renderPOIs(); markDirty(); } });
    if (p.user) b.style.borderColor = 'var(--ac)';
    const x = document.createElement('i'); x.className = 'px'; x.textContent = '×'; x.title = 'Удалить точку' + (p.user ? '' : ' (автоматические можно вернуть кнопкой «↺»)');
    x.addEventListener('click', (e) => {
      e.stopPropagation();
      const before = { pois: S.pois.slice(), hidden: S.poiHidden.slice() };
      if (p.user) S.pois = S.pois.filter((q) => q !== p); else S.poiHidden.push(p.id);
      const after = { pois: S.pois.slice(), hidden: S.poiHidden.slice() };
      const put = (s) => { S.pois = s.pois.slice(); S.poiHidden = s.hidden.slice(); renderPOIs(); markDirty(); };
      hist.push(`Точка удалена: ${p.name}`, () => put(before), () => put(after));
      renderPOIs(); markDirty();
    });
    g.append(b, x); box.appendChild(g);
  }
  const rb = $('#poiRestore'); if (rb) { rb.style.display = S.poiHidden.length ? '' : 'none'; rb.textContent = `↺ вернуть удалённые (${S.poiHidden.length})`; }
  $('#subjInfo').textContent = `${S.subject.name} · ${S.subject.resolved === 'humanoid' ? 'человек' : 'предмет'}${S.subject.bones ? ` · костей ${S.subject.bones}` : ''} · габарит ${S.subject.ext.toFixed(2)} м`;
  if (!meshes.length) $('#subjInfo').textContent = 'модель не загружена';
  $('#subjType').value = S.subject.type;
}
function rememberPOI() {
  // точка = то, на что сейчас смотрит камера: центр кадра, спроецированный на модель (первая поверхность на луче, иначе точка орбиты), плюс сам вид камеры
  const ray = new THREE.Raycaster(); ray.setFromCamera(new THREE.Vector2(0, 0), camera);
  const hit = ray.intersectObjects(meshes.filter((m) => m.visible), false)[0], pt = hit ? hit.point.clone() : controls.target.clone(), bb = S.subject.bbox;
  const dist = camera.position.distanceTo(controls.target), frame = 2 * dist * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2);
  const dir = camera.position.clone().sub(controls.target).normalize();
  const n = prompt('Название точки', 'Точка ' + (S.pois.filter((p) => p.user).length + 1)); if (!n) return;
  const z = S.zone.set && S.zone.fall ? { rIn: S.zone.rIn, rOut: S.zone.rOut, fall: true } : { rIn: frame * 0.22, rOut: frame * 0.5, fall: true };
  const np = { id: 'u' + Date.now().toString(36), key: null, name: n.slice(0, 40), point: pt.toArray(), rel: bb ? [0, 1, 2].map((i) => (pt.getComponent(i) - bb.min[i]) / Math.max(1e-9, bb.max[i] - bb.min[i])) : null,
    size: frame / FRAME_MARGIN, ...z, dir: dir.toArray(), view: { dir: dir.toArray(), dist, focal: S.focal }, user: true };
  S.pois.push(np);
  hist.push(`Точка добавлена: ${np.name}`, () => { S.pois = S.pois.filter((q) => q !== np); renderPOIs(); markDirty(); }, () => { S.pois.push(np); renderPOIs(); markDirty(); });
  renderPOIs(); markDirty(); status(`Точка «${n}» сохранена: вид камеры, центр кадра на модели и размер кадра ${frame.toFixed(2)} м.`);
}
async function loadModelFile(file, { replacementConfirmed = false, slot } = {}) {
  if (!/\.(?:glb|gltf)$/i.test(file.name)) throw Error('Проекция поддерживает модели GLB и glTF.');
  if (materialProject?.busy) throw Error('Дождитесь записи материального слоя.');
  if (!replacementConfirmed && (S.layers.length || S.paint || materialProject?.active().length) && !confirm(`Загрузить «${file.name}»? Текущие слои и докраска будут сброшены. Перед продолжением экспортируйте проект, если эти данные нужны.`)) return;
  // GLTFLoader checks instanceof ArrayBuffer in the receiving window.
  const buf = await new Blob([file]).arrayBuffer();
  const waiting = !S.source && !sharedPacket?.model && sharedPacket?.maps?.basecolor;
  await loadModel({ buffer: buf, name: file.name }, { replacing: true, slot });
  if (waiting) await importAtlasFile(waiting);
  setFocal(ORTHO_F); setView('FRONT'); bakeNow();
  await idbPut('model', { name: file.name, buffer: buf });
  await idbDel(MATERIAL_STATE_KEY);
  await idbDeleteFiles(); await idbPut('session', { t: Date.now() }); AS.last = ''; markDirty(300);
  return true;
}

// ---------------------------------------------------------------- сессия в браузере (IndexedDB): страница обновилась, а модель и слои остались
// Всё важное зеркалится сюда при записи (состояние, картинки слоёв, варианты изображений, ручная докраска, маски, загруженная модель).
// Сессия живёт, пока пользователь сам не нажмёт «Сбросить сессию»; папка проекта (если выбрана) остаётся дополнительным местом выгрузки.
const IDB = { db: null };
function idbOpen() {
  if (IDB.db) return Promise.resolve(IDB.db);
  return new Promise((res, rej) => { const r = indexedDB.open(scopedDb('fps2'), 1); r.onupgradeneeded = () => r.result.createObjectStore('kv'); r.onsuccess = () => { IDB.db = r.result; res(r.result); }; r.onerror = () => rej(r.error); });
}
// ?sandbox=<папка в каталоге вывода сервера>: копия сессии для проверки — грузится из /out/<папка>, ничего не пишет
// (ни в сессию браузера, ни в папки), автосохранение выключено. Сессию владельца в соседней вкладке не трогает.
const SANDBOX = false;
async function idbPut(k, v) { if (SANDBOX) return; try { const db = await idbOpen(); await new Promise((res, rej) => { const t = db.transaction('kv', 'readwrite').objectStore('kv').put(v, k); t.onsuccess = () => res(); t.onerror = () => rej(t.error); }); } catch (e) { console.warn('IDB put', k, e); } }
async function saveMaterialState(value) {
  const db = await idbOpen();
  await new Promise((resolve, reject) => {
    const tx = db.transaction('kv', 'readwrite');
    tx.oncomplete = resolve;
    tx.onabort = () => reject(tx.error || Error('Запись материального слоя прервана.'));
    tx.objectStore('kv').put(value, MATERIAL_STATE_KEY);
  });
}
async function idbGet(k) { try { const db = await idbOpen(); return await new Promise((res) => { const t = db.transaction('kv').objectStore('kv').get(k); t.onsuccess = () => res(t.result); t.onerror = () => res(null); }); } catch (_) { return null; } }
async function idbKeys(prefix) { try { const db = await idbOpen(); return await new Promise((res) => { const t = db.transaction('kv').objectStore('kv').getAllKeys(); t.onsuccess = () => res((t.result || []).filter((k) => String(k).startsWith(prefix))); t.onerror = () => res([]); }); } catch (_) { return []; } }
async function idbDel(k) { if (SANDBOX) return; try { const db = await idbOpen(); await new Promise((res) => { const t = db.transaction('kv', 'readwrite').objectStore('kv').delete(k); t.onsuccess = t.onerror = () => res(); }); } catch (_) {} }
async function idbDeleteFiles() { for (const k of await idbKeys('f/')) await idbDel(k); }
async function idbEntries() {      // сохранённые файлы как список «как из папки проекта»
  const out = [];
  for (const k of await idbKeys('f/')) { const b = await idbGet(k); if (b) out.push({ name: String(k).slice(2), file: new File([b], String(k).split('/').pop(), { type: b.type || '' }) }); }
  return out;
}
const MIRROR_RE = { test(path) {      // что зеркалится в сессию: состояние, докраска, маски, картинки слоёв и тексты вариантов; тяжёлые справочные кадры, атласы и комплекты нет
  const base = path.split('/').pop();
  if (/^(studio_state\.json|paint_atlas\.png|base_atlas\.png)$/.test(base) && !path.includes('/')) return true;
  if (path.includes('/kit/') || /^atlas_/i.test(base) || !path.includes('/')) return false;
  if (/^(color|flat|normal|depth|depth16|mask)\.(png|jpe?g|webp)$/i.test(base) || /^(ref|raw)_/i.test(base) || /_(color|flat|depth|depth16|normal|mask)\.[a-z0-9]+$/i.test(base)) return false;
  return /\.(png|jpe?g|webp)$/i.test(base) || /^gen_v\d+\.txt$/i.test(base);
} };
async function newSession() {
  if (!confirm('Сбросить сессию? Все слои, изображения, варианты и докраска в браузере будут удалены. Модель останется. Перед продолжением экспортируйте проект, если эти данные нужны.')) return;
  if (materialProject?.busy) throw Error('Дождитесь записи материального слоя.');
  disposeLayersForNewSubject(); await idbDel(MATERIAL_STATE_KEY); await idbDeleteFiles(); await idbPut('session', { t: Date.now() }); S.nextId = 1; AS.last = ''; AS.dirty = false; scheduleBake(10);
  status('Сессия сброшена: слои, картинки и докраска удалены.');
}

function applyAtlas(tex) {
  baseMat.map = tex; flatMat.map = tex;
  baseMat.needsUpdate = true; flatMat.needsUpdate = true;
  meshes.forEach((m) => { m.material = S.flat ? flatMat : baseMat; });
}

// ---------------------------------------------------------------- запекание
let bakeTimer = null;
// в режиме сопоставления (alignMode) атлас не пересчитывается: картинка видна поверх модели без запекания
function scheduleBake(ms = 90) { if (S.suspendBake || S.alignMode) return; clearTimeout(bakeTimer); bakeTimer = setTimeout(bakeNow, ms); }
function layerDescriptors() {
  const weightView = S.viewMode === 'weight';
  let list = S.layers.filter((l) => l.enabled);
  if (S.viewMode !== 'result') list = S.layers[S.sel] ? [S.layers[S.sel]] : [];
  return list.filter((l) => l.image || weightView).map(layerDesc);
}
function layerDesc(l) {
  return {
    id: l.id, paintoverAlpha: !!l.paintoverAlpha, pal: layerPal(l), m: l.m, ortho: l.ortho, scale: l.scale, fov: l.fov, dist: l.dist, image: l.image || whiteTex, mask: l.maskTex || null,
    // при сведении стопкой непрозрачности нет: слой красит или стёрт маской
    opacity: S.blend === 'stack' ? 1 : l.opacity, priority: l.priority, angleLimit: l.angleLimit, angleCore: l.angleCore, colorGain: l.colorGain || null, clip: l.clip || null, hidden: l.hidden || null, skip: l.skip || null, edgeFade: l.edgeFade ?? null, proj: l.proj || 'planar', cyl: l.cyl || null, alignX: l.alignX || 0, alignY: l.alignY || 0, alignRot: l.alignRot || 0, alignZoom: l.alignZoom || 1, occMargin: l.occMargin || 0, occGap: l.occGap ?? 0.01, sharp: l.sharp || 1,
    zone: l.zone && l.zone.use ? { point: l.zone.point, rIn: l.zone.rIn, rOut: l.zone.rOut, cyl: l.zone.cyl !== false } : null,
  };
}
// выравнивание яркости слоёв: каждое изображение чуть отличается по свету, из-за этого на стыках слоёв видны плиточные ступеньки.
// Считаем среднюю яркость модели в кадре каждого слоя и мягко (с ограничением) подтягиваем её к общей; оттенок слоя не трогаем.
const lin = (v) => Math.pow(v / 255, 2.2);
function layerMean(L) {      // средний линейный цвет модели в кадре слоя: [r, g, b] или null
  if (L._mean !== undefined && L._meanFor === L.image) return L._mean;
  let mean = null;
  try {
    const N = 128, c = document.createElement('canvas'); c.width = c.height = N;
    const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(L.image.image, 0, 0, N, N);
    const px = g.getImageData(0, 0, N, N).data, D = depthMaps(L, N); const s = [0, 0, 0]; let n = 0;
    for (let i = 0; i < N * N; i++) if (D.g16[i] > 0) { s[0] += lin(px[i * 4]); s[1] += lin(px[i * 4 + 1]); s[2] += lin(px[i * 4 + 2]); n++; }
    if (n > 200) mean = s.map((x) => x / n);
  } catch (_) {}
  L._mean = mean; L._meanFor = L.image; return mean;
}
function updateColorGains() {
  const ls = S.layers.filter((l) => l.enabled && l.image), means = ls.map(layerMean).filter((v) => v);
  if (!means.length) { S.layers.forEach((l) => { l.colorGain = null; }); return; }
  const lum = (m) => 0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2];
  const avgLum = means.reduce((a, m) => a + lum(m), 0) / means.length;
  for (const L of S.layers) {
    const m = L.image ? layerMean(L) : null;
    if (!m) { L.colorGain = null; continue; }
    const k = Math.min(1.15, Math.max(0.87, Math.pow(avgLum / lum(m), 0.75)));
    L.colorGain = [k, k, k];
  }
}
// цвет слоя для режима «кто где» и метки в списке: постоянный по номеру слоя, различимые тона
const LAYER_PAL = ['#ff5a5a', '#4fb3ff', '#ffd34d', '#5ee08a', '#c77dff', '#ff9a3d', '#3de0d0', '#ff6fb5', '#a8e05e', '#7d8cff', '#e0a37a', '#f2f2f2', '#b3263a', '#2a8a5c', '#8a6a1f', '#5a3fa0'];
const layerHex = (L) => LAYER_PAL[((L.id || 1) - 1) % LAYER_PAL.length];
function layerPal(L) { const c = new THREE.Color(layerHex(L)).convertSRGBToLinear(); return [c.r, c.g, c.b]; }
// Проба «Краски по рельефу» видна только на экране: файлы, автосохранение и снимки для правки берут настоящую краску.
let trialShown = null;
const realPaint = () => { if (trialShown) RELIEF.rest(); if (trialShown) bakeNow(); };
function bakeNow(forExport = false, forceResult = false) {
  if (!baker) return;
  const t0 = performance.now();
  if (S.harmonize) updateColorGains(); else S.layers.forEach((l) => { l.colorGain = null; });
  baker.paint = S.paint && S.paintOn !== false ? S.paint.tex : null;
  const viewMode = forceResult ? 'result' : S.viewMode;
  const descs = layerDescriptors(), stack = S.blend === 'stack' && viewMode === 'result';
  const own = baker.base; trialShown = forExport || forceResult ? null : RELIEF?.trial() || null; if (trialShown) baker.base = trialShown;
  let tex; try { tex = baker.bake(descs, viewMode === 'weight' ? 1 : 0, {
    protect: S.protect, holes: S.holes && !forExport,
    blend: stack ? 'stack' : 'average',
    stack: { ...S.stack, soft: true, ownerView: S.ownerView && !forExport && !forceResult, palette: descs.map((d) => d.pal) },      // soft: спад зоны и мягкая маска — плавно
  }); } finally { baker.base = own; }
  applyAtlas(tex);
  renderer.getContext().finish();
  const st = baker.lastStats;
  if (st && st.stack) {
    S.ownStats = new Map(descs.map((d, i) => [d.id, st.owned[i] || 0])); S.ownHoles = st.holes; S.ownIsl = st.islands;
    syncOwnLabels(); if (S.paint && !painting) updatePaintShare();
  } else S.ownStats = null;
  const extra = st && st.stack ? ` · стопкой${st.islands ? `, прядей целиком ${st.islands.whole} из ${st.islands.islands}` : ''}${st.holes > 0.001 ? `, без цвета ${(st.holes * 100).toFixed(1)}%` : ''}` : '';
  status(`Запечено ${baker.res}², слоёв ${descs.length}${extra}, ${(performance.now() - t0).toFixed(0)} мс`, true);
}
function syncBlendUI() {
  const stack = S.blend === 'stack', T = S.stack;
  if ($('#blendMode')) $('#blendMode').value = S.blend;
  if ($('#ownerView')) $('#ownerView').checked = !!S.ownerView;
  const setv = (id, v, dig) => { const el = $(id); if (!el) return; el.value = String(v); const vv = $(id + 'V'); if (vv) vv.textContent = (+v).toFixed(dig); };
  setv('#stTone', T.tone, 0); setv('#stSeam', T.seam, 1);
  if ($('#stIsl')) $('#stIsl').checked = !!T.islands;
  const box = $('#blendSet'); if (box) box.style.display = stack ? '' : 'none';
  // при сведении стопкой у слоя нет «приоритета» и «непрозрачности»: главнее тот, кто выше, слой либо красит, либо стёрт
  for (const id of ['#lPriority', '#lOpacity']) { const el = $(id); if (el && el.closest('.row')) el.closest('.row').style.display = stack ? 'none' : ''; }
  const sum = $('#blendSum');
  if (sum) sum.textContent = stack ? `стопкой · верхний видящий красит${T.islands ? ' · пряди целиком' : ''} · тон ${T.tone}px` : 'средним по углу (старый режим)';
}
// доля модели, которую слой забрал при сведении стопкой: подпись в строке слоя без перерисовки списка
function syncOwnLabels() {
  document.querySelectorAll('#layers .layer[data-lid]').forEach((d) => {
    const sp = d.querySelector('.own'); if (!sp) return;
    const L = S.layers.find((l) => String(l.id) === d.dataset.lid), f = S.ownStats && L ? S.ownStats.get(L.id) : undefined;
    sp.textContent = f === undefined ? '' : f < 0.0005 ? 'нигде не главный' : `главный на ${(f * 100).toFixed(f < 0.01 ? 1 : 0)}%`;
    sp.classList.toggle('zero', f !== undefined && f < 0.0005);
  });
}

// ---------------------------------------------------------------- точка интереса
const zoneGroup = new THREE.Group();
overlay.add(zoneGroup);
const zDot = new THREE.Mesh(new THREE.SphereGeometry(0.006, 12, 8), new THREE.MeshBasicMaterial({ color: 0xff3344, depthTest: false }));
zoneGroup.add(zDot);
zoneGroup.visible = false;
function subjectRadius() {      // половина диагонали габарита модели
  const b = S.subject.bbox; return b ? Math.hypot(...b.max.map((v, i) => v - b.min[i])) / 2 : 1;
}
function updateZoneVisual() {
  const z = S.zone;
  zoneGroup.visible = z.set;
  zoneGroup.position.copy(z.point);
  $('#zoneInfo').textContent = z.set ? `точка (${z.point.x.toFixed(3)}, ${z.point.y.toFixed(3)}, ${z.point.z.toFixed(3)})` : 'точка не выбрана: режим «Точка» и клик по модели';
}
let fly = null;
function flyTo(target, dist, dirOverride = null) {
  if (S.alignMode) return;       // вид заблокирован на время сопоставления
  const dir = dirOverride ? dirOverride.clone() : camera.position.clone().sub(controls.target).normalize();
  fly = { t0: performance.now(), from: controls.target.clone(), to: target.clone(), d0: camera.position.distanceTo(controls.target), d1: dist, dir };
}
function stepFly(now) {
  if (!fly) return;
  const k = Math.min((now - fly.t0) / 450, 1), e = k * k * (3 - 2 * k);
  controls.target.lerpVectors(fly.from, fly.to, e);
  const d = fly.d0 + (fly.d1 - fly.d0) * e;
  camera.position.copy(controls.target).addScaledVector(fly.dir, d);
  if (k >= 1) fly = null;
}
// ---- строгие виды и фокусное расстояние (сенсор 36 мм, кадр квадратный: так же считаются слои)
const ORTHO_F = 1000;                                   // «Орто» в окне = очень длинный объектив, камера отъезжает: перспективы нет
const fovFromFocal = (f) => THREE.MathUtils.radToDeg(2 * Math.atan(18 / f));
// расстояние камеры, при котором по высоте кадра помещается h метров при ТЕКУЩЕМ фокусном окна (раньше расстояние не зависело от фокусного,
// и при «Орто»/длинном объективе кнопки «Лицо/Голова» въезжали в упор: кадр получался в несколько сантиметров)
const FRAME_MARGIN = 1.6;      // кадр = размер зоны × 1.6: вокруг зоны остаётся запас
const distForFrame = (h) => h / (2 * Math.tan(THREE.MathUtils.degToRad(fovFromFocal(S.focal)) / 2));
const VIEWS = {   // направление ОТ цели К камере, three.js (фронт модели = +Z; «Справа/Слева» как у Blender: глазами зрителя)
  FRONT: ['Спереди', [0, 0, 1]], BACK: ['Сзади', [0, 0, -1]], RIGHT: ['Справа', [1, 0, 0]], LEFT: ['Слева', [-1, 0, 0]],
  TOP: ['Сверху', [0, 1, 0]], BOTTOM: ['Снизу', [0, -1, 0]],
  FR: ['Спереди-справа 45°', [1, 0, 1]], FL: ['Спереди-слева 45°', [-1, 0, 1]], BR: ['Сзади-справа 45°', [1, 0, -1]], BL: ['Сзади-слева 45°', [-1, 0, -1]],
};
function setFocal(f) {
  if (S.alignMode) { status('Вид заблокирован во время совмещения. Нажмите Esc или кнопку выхода.'); return; }
  leaveThrough();
  const d0 = camera.position.distanceTo(controls.target), H = 2 * d0 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2);
  S.focal = f; camera.fov = fovFromFocal(f); camera.updateProjectionMatrix();
  const d1 = H / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2)), dir = camera.position.clone().sub(controls.target).normalize();
  camera.position.copy(controls.target).addScaledVector(dir, d1); controls.update();
  $('#focal').value = String(f);
  S.orthoLayers = f === ORTHO_F; $('#orthoLayers').checked = S.orthoLayers;      // слой снимается той же камерой, что и окно: иначе в кадре получится не то, что на экране
}
function setView(name) {
  if (S.alignMode) { status('Вид заблокирован во время совмещения. Нажмите Esc или кнопку выхода.'); return; }
  leaveThrough();
  const [label, v] = VIEWS[name], dir = new THREE.Vector3(...v).normalize();
  const d = camera.position.distanceTo(controls.target);
  fly = null; camera.position.copy(controls.target).addScaledVector(dir, d); camera.up.set(0, 1, 0); controls.update();
  S.lastView = label.split(' ')[0].replace(/[^\wа-яА-ЯёЁ]/g, ''); S.lastViewAt = { az: viewAngles().az, el: viewAngles().el };
  status(`Вид «${label}», фокус ${S.focal === ORTHO_F ? 'орто' : S.focal + ' мм'}. Точка и кадр те же: можно снимать ракурс (Пробел).`);
}
// ---- снимки вида и зоны для истории: свободный облёт не пишется (иначе вытеснял бы правки), явный вид и зона пишутся
function finishViewAnim() {      // перелёт анимирован: снимок «после» обязан быть конечным состоянием, а не серединой полёта
  if (fly) stepFly(fly.t0 + 450);
  if (GZ.snap) stepSnap(GZ.snap.t0 + 250);
}
function cameraState() {
  return { p: camera.position.toArray(), q: camera.quaternion.toArray(), up: camera.up.toArray(), t: controls.target.toArray(), fov: camera.fov,
    focal: S.focal, ortho: S.orthoLayers, lastView: S.lastView, lastViewAt: S.lastViewAt ? { ...S.lastViewAt } : null, through: S.through ? S.through.id : null };
}
function putCameraState(s) {
  fly = null; GZ.snap = null;
  leaveThrough();
  camera.position.fromArray(s.p); camera.quaternion.fromArray(s.q); camera.up.fromArray(s.up); controls.target.fromArray(s.t);
  camera.fov = s.fov; camera.updateProjectionMatrix();
  S.focal = s.focal; S.orthoLayers = s.ortho; $('#focal').value = String(s.focal); $('#orthoLayers').checked = s.ortho;
  S.lastView = s.lastView; S.lastViewAt = s.lastViewAt ? { ...s.lastViewAt } : null;
  controls.update();
  if (s.through != null) { const L = S.layers.find((x) => x.id === s.through); if (L) viewThrough(L); }
}
function zoneState() { const z = S.zone; return { point: z.point.toArray(), set: z.set, size: z.size, rIn: z.rIn, rOut: z.rOut, fall: z.fall, cyl: z.cyl }; }
function putZoneState(s) {
  const z = S.zone;
  z.point.fromArray(s.point); z.set = s.set; z.size = s.size; z.rIn = s.rIn; z.rOut = s.rOut; z.fall = s.fall; z.cyl = s.cyl;
  syncZoneUI(); updateZoneVisual();
}
function recordViewZone(label, fn) {
  finishViewAnim();
  const before = { z: zoneState(), c: cameraState() };
  fn();
  finishViewAnim();
  const after = { z: zoneState(), c: cameraState() };
  if (JSON.stringify(before) === JSON.stringify(after)) return;
  const put = (s) => { putZoneState(s.z); putCameraState(s.c); };
  hist.push(label, () => put(before), () => put(after));
}
function setViewUser(name) { recordViewZone(`Вид: ${VIEWS[name][0]}`, () => setView(name)); }
function applyPOIUser(p) { recordViewZone(`Точка: ${p.name}`, () => applyPOI(p)); }
// ---- ViewCube: куб вида в углу окна. 6 граней, 12 рёбер и 8 углов = 26 видов; поворачивается вместе с камерой, клик плавно ставит камеру,
// повторный клик по активной ячейке = вид с противоположной стороны, перетаскивание куба = облёт.
const VCOL = { z: '#4f93ff', x: '#ff5470', y: '#7fe04a' };      // оси: синий спереди-сзади, красный лево-право, зелёный верх-низ
const GZ = { size: 176, s: 26, hover: null, hoverName: '', active: null, snap: null, drag: null };
const gz = $('#gizmo'), gzc = gz.getContext('2d');
// Ромбокубооктаэдр: 26 граней = 26 видов. 6 квадратов по осям (Перед, Зад, Верх, Низ, Лев, Прав), 12 наклонных квадратов (рёбра, виды 45°) и 8 треугольников (углы).
const PHI = 1 + Math.SQRT2;
const AXFACES = { '0,0,1': ['Перед', [0, 1, 0], 'z'], '0,0,-1': ['Зад', [0, 1, 0], 'z'], '1,0,0': ['Прав', [0, 1, 0], 'x'], '-1,0,0': ['Лев', [0, 1, 0], 'x'], '0,1,0': ['Верх', [0, 0, -1], 'y'], '0,-1,0': ['Низ', [0, 0, 1], 'y'] };
const POLY = (() => {
  const V = [];
  for (const sx of [-1, 1]) for (const sy of [-1, 1]) for (const sz of [-1, 1]) { V.push([sx, sy, sz * PHI], [sx, sy * PHI, sz], [sx * PHI, sy, sz]); }
  const faces = [];
  for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) for (let c = -1; c <= 1; c++) {
    if (!a && !b && !c) continue;
    const n = new THREE.Vector3(a, b, c).normalize(), dots = V.map((v) => n.x * v[0] + n.y * v[1] + n.z * v[2]), mx = Math.max(...dots);
    let verts = V.filter((v, i) => dots[i] > mx - 1e-6).map((v) => new THREE.Vector3(...v));
    const ctr = verts.reduce((s, v) => s.add(v), new THREE.Vector3()).multiplyScalar(1 / verts.length);
    const ref = Math.abs(n.y) > 0.9 ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(0, 1, 0), u = new THREE.Vector3().crossVectors(ref, n).normalize(), w = new THREE.Vector3().crossVectors(n, u);
    verts = verts.map((v) => ({ v, ang: Math.atan2(v.clone().sub(ctr).dot(w), v.clone().sub(ctr).dot(u)) })).sort((p, q) => p.ang - q.ang).map((o) => o.v);
    const key = `${a},${b},${c}`, ax = AXFACES[key], kind = Math.abs(a) + Math.abs(b) + Math.abs(c);
    const f = { key, n, verts, ctr, kind, dir: n.clone() };
    if (ax) { f.label = ax[0]; f.ax = ax[2]; f.up = new THREE.Vector3(...ax[1]); f.right = new THREE.Vector3().crossVectors(f.up, n); }
    faces.push(f);
  }
  return faces;
})();
function setupGizmo() {
  const dpr = Math.min(window.devicePixelRatio || 1, 2), r = gz.parentElement.getBoundingClientRect();
  GZ.size = r.width && Math.min(r.width, r.height) < 420 ? 112 : 176; GZ.s = GZ.size * 26 / 176;      // в маленьком окне куб меньше, чтобы не закрывал модель
  gz.parentElement.style.setProperty('--cube', GZ.size + 'px');
  gz.width = gz.height = GZ.size * dpr; gz.style.width = gz.style.height = GZ.size + 'px'; gzc.setTransform(dpr, 0, 0, dpr, 0, 0);
}
function dirName(d) {
  const p = [];
  if (d.y > 0.3) p.push('Верх'); else if (d.y < -0.3) p.push('Низ');
  if (d.z > 0.3) p.push('Перед'); else if (d.z < -0.3) p.push('Зад');
  if (d.x > 0.3) p.push('Прав'); else if (d.x < -0.3) p.push('Лев');
  return p.join('-');
}
function hexA(hex, a) { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; }
function cubeLayout() {      // грани, обращённые к зрителю, с экранными вершинами (ортографически), по глубине от дальних к ближним
  const c = GZ.size / 2, qi = camera.quaternion.clone().invert(), s = GZ.s, out = [];
  const proj = (v) => { const w = v.clone().applyQuaternion(qi); return { x: c + w.x * s, y: c - w.y * s, z: w.z }; };
  for (const f of POLY) {
    const nz = f.n.clone().applyQuaternion(qi).z; if (nz <= 0.02) continue;
    const pts = f.verts.map(proj), o = proj(f.ctr);
    out.push({ f, pts, o, z: o.z, nz });
  }
  return out.sort((a, b) => a.z - b.z);
}
function insetPts(pts, o, k) { return pts.map((p) => ({ x: o.x + (p.x - o.x) * k, y: o.y + (p.y - o.y) * k })); }
function drawGizmo() {
  const c = GZ.size / 2, L = cubeLayout(), cur = camera.position.clone().sub(controls.target).normalize(), dpr = Math.min(window.devicePixelRatio || 1, 2);
  gzc.setTransform(dpr, 0, 0, dpr, 0, 0); gzc.clearRect(0, 0, GZ.size, GZ.size);
  const g = gzc.createRadialGradient(c, c, 10, c, c, GZ.size / 2 - 2); g.addColorStop(0, 'rgba(22,22,30,.60)'); g.addColorStop(1, 'rgba(22,22,30,0)');
  gzc.fillStyle = g; gzc.beginPath(); gzc.arc(c, c, GZ.size / 2 - 2, 0, 7); gzc.fill();
  GZ.active = null;
  for (const fl of L) {
    const { f, o } = fl, shade = 0.5 + 0.5 * Math.min(1, fl.nz), P = insetPts(fl.pts, o, 0.93);
    const isHover = GZ.hover && GZ.hover.dot(f.dir) > 0.9999, isCur = cur.angleTo(f.dir) < THREE.MathUtils.degToRad(0.7);
    if (isCur) GZ.active = f.dir;
    gzc.beginPath(); gzc.moveTo(P[0].x, P[0].y); for (let i = 1; i < P.length; i++) gzc.lineTo(P[i].x, P[i].y); gzc.closePath();
    gzc.fillStyle = isHover ? 'rgba(255,106,136,.92)' : f.kind === 1 ? hexA(VCOL[f.ax], 0.32 * shade + 0.12) : f.kind === 2 ? `rgba(74,78,98,${0.58 * shade + 0.1})` : `rgba(46,48,62,${0.66 * shade + 0.1})`;
    gzc.fill();
    gzc.lineJoin = 'round'; gzc.lineWidth = isCur ? 1.9 : 0.8; gzc.strokeStyle = isCur ? '#ffffff' : isHover ? '#ffd0da' : f.kind === 1 ? hexA(VCOL[f.ax], 0.55) : 'rgba(210,214,230,.26)'; gzc.stroke();
    if (f.label) {      // подпись по плоскости грани
      const qi = camera.quaternion.clone().invert(), e1 = f.right.clone().applyQuaternion(qi), e2 = f.up.clone().applyQuaternion(qi);
      gzc.save(); gzc.translate(o.x, o.y); gzc.transform(e1.x * GZ.s / 100, -e1.y * GZ.s / 100, -e2.x * GZ.s / 100, e2.y * GZ.s / 100, 0, 0);
      gzc.fillStyle = `rgba(242,244,252,${0.55 + 0.4 * fl.nz})`; gzc.font = '600 40px "Segoe UI",system-ui,sans-serif'; gzc.textAlign = 'center'; gzc.textBaseline = 'middle'; gzc.fillText(f.label, 0, 3); gzc.restore();
    }
  }
  if (GZ.hoverName) { gzc.fillStyle = '#fff'; gzc.font = '11px "Segoe UI",sans-serif'; gzc.textAlign = 'center'; gzc.textBaseline = 'alphabetic'; gzc.fillText(GZ.hoverName, c, GZ.size - 4); }
}
function inPoly(x, y, pts) { let ins = false; for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) { const a = pts[i], b = pts[j]; if ((a.y > y) !== (b.y > y) && x < ((b.x - a.x) * (y - a.y)) / (b.y - a.y) + a.x) ins = !ins; } return ins; }
function gizmoPick(ev) {      // грань под курсором → мировое направление вида или null (сверху вниз по глубине)
  const r = gz.getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top, L = cubeLayout();
  for (let i = L.length - 1; i >= 0; i--) if (inPoly(x, y, insetPts(L[i].pts, L[i].o, 0.93))) return L[i].f.dir.clone();
  return null;
}
function snapToDir(d) {      // плавно (≈0.25 с) довернуть камеру к направлению d; клик по уже активному виду = противоположная сторона
  if (S.alignMode) { status('Вид заблокирован во время совмещения. Нажмите Esc или кнопку выхода.'); return; }
  const cur = camera.position.clone().sub(controls.target).normalize();
  const tgt = cur.angleTo(d) < THREE.MathUtils.degToRad(0.7) ? d.clone().negate() : d.clone();
  leaveThrough(); fly = null;
  GZ.snap = { t0: performance.now(), from: cur, to: tgt, dist: camera.position.distanceTo(controls.target), q: new THREE.Quaternion().setFromUnitVectors(cur, tgt) };
}
function stepSnap(now) {
  const s = GZ.snap; if (!s) return;
  const k = Math.min((now - s.t0) / 250, 1), e = k * k * (3 - 2 * k);
  const q = new THREE.Quaternion().slerpQuaternions(new THREE.Quaternion(), s.q, e), dir = s.from.clone().applyQuaternion(q).normalize();
  camera.position.copy(controls.target).addScaledVector(dir, s.dist); camera.up.set(0, 1, 0); controls.update();
  if (k >= 1) {
    GZ.snap = null;
    const d = s.to, name = dirName(d), a = viewAngles();
    camera.position.copy(controls.target).addScaledVector(d, s.dist); camera.up.set(0, 1, 0); controls.update();
    S.lastView = name.replace(/[^\wа-яА-ЯёЁ-]/g, ''); S.lastViewAt = { az: viewAngles().az, el: viewAngles().el };
    status(`Вид «${name}», фокус ${S.focal === ORTHO_F ? 'орто' : S.focal + ' мм'}. Точка и кадр те же: можно снимать ракурс (Пробел).`);
  }
}
function orbitBy(dx, dy) {      // перетаскивание куба = облёт вокруг цели
  if (S.alignMode) return; leaveThrough(); fly = null; GZ.snap = null;
  const v = camera.position.clone().sub(controls.target), r = v.length();
  let th = Math.atan2(v.x, v.z) - dx * 0.012, ph = Math.acos(THREE.MathUtils.clamp(v.y / r, -1, 1)) - dy * 0.012;
  ph = THREE.MathUtils.clamp(ph, 0.04, Math.PI - 0.04);
  camera.position.set(controls.target.x + r * Math.sin(ph) * Math.sin(th), controls.target.y + r * Math.cos(ph), controls.target.z + r * Math.sin(ph) * Math.cos(th));
  camera.up.set(0, 1, 0); controls.update();
}
function wireGizmo() {
  setupGizmo();
  gz.addEventListener('pointermove', (e) => {
    if (GZ.drag) { const dx = e.clientX - GZ.drag.x, dy = e.clientY - GZ.drag.y; if (Math.hypot(e.clientX - GZ.drag.x0, e.clientY - GZ.drag.y0) > 4) GZ.drag.moved = true; if (GZ.drag.moved) { orbitBy(dx, dy); GZ.drag.x = e.clientX; GZ.drag.y = e.clientY; } return; }
    GZ.hover = gizmoPick(e); GZ.hoverName = GZ.hover ? dirName(GZ.hover) : ''; gz.style.cursor = GZ.hover ? 'pointer' : 'default';
  });
  gz.addEventListener('pointerleave', () => { if (!GZ.drag) { GZ.hover = null; GZ.hoverName = ''; } });
  gz.addEventListener('pointerdown', (e) => { e.stopPropagation(); try { gz.setPointerCapture(e.pointerId); } catch (_) {} GZ.drag = { x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, moved: false, pick: gizmoPick(e) }; });
  gz.addEventListener('pointerup', (e) => { const d = GZ.drag; GZ.drag = null; if (d && !d.moved && d.pick) recordViewZone(`Вид: ${dirName(d.pick)}`, () => snapToDir(d.pick)); });
}
function updateCameraClip() {
  const d = camera.position.distanceTo(controls.target);
  const near = Math.max(0.02, d * 0.05), far = d * 3 + 10;
  if (Math.abs(camera.near - near) > 1e-4 || Math.abs(camera.far - far) > 1e-3) { camera.near = near; camera.far = far; camera.updateProjectionMatrix(); }
}
function viewAngles() {
  const v = camera.position.clone().sub(controls.target).normalize();
  return { az: Math.round(THREE.MathUtils.radToDeg(Math.atan2(v.x, v.z))), el: Math.round(THREE.MathUtils.radToDeg(Math.asin(THREE.MathUtils.clamp(v.y, -1, 1)))) };
}
// ---------------------------------------------------------------- слои
const C_Z2Y = new THREE.Matrix4().set(1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1);   // Blender Z-up -> glTF Y-up
function thumbFromCanvas() {
  const t = document.createElement('canvas'); t.width = t.height = 96;
  const w = canvas.width, h = canvas.height, s = Math.min(w, h);
  t.getContext('2d').drawImage(canvas, (w - s) / 2, (h - s) / 2, s, s, 0, 0, 96, 96);
  return t.toDataURL('image/jpeg', 0.7);
}
// ---- части модели (Material-Aware): у загруженной модели с комплектом вещей можно включать и выключать каждую часть.
// «видно»: часть показана в окне, и слои, снятые при этом, её не видят (она не загораживает и не красится ими). «красить»: часть участвует в запекании атласа.
// «только» (solo) — временный просмотр: постоянные «видно» и «красить» не меняются, выход возвращает прежний набор, включая ранее скрытое пользователем.
S.parts = []; S.partPage = 0; S.solo = null; S.partSel = null; S.partHover = null; S.partsNote = '';
const partByKey = (k) => (k ? S.parts.find((p) => p.key === k) || null : null);
const inMaterial = (p) => !S.materialScoped || p.materialIndex === S.activeMaterial;
const partShown = (p) => inMaterial(p) && (S.solo ? p.key === S.solo : p.show);
const meshOfPart = (k) => (k ? meshes.find((m) => m.userData.partKey === k) || null : null);
const partKeys = () => new Set(S.parts.filter((p) => !inMaterial(p) || !p.show).map((p) => p.key));      // захват слоя смотрит на постоянный набор: временное «только» слой не обедняет
function applyParts(silent = false) {
  if (!baker) { return; }
  for (const m of meshes) { const p = partByKey(m.userData.partKey); m.visible = p ? partShown(p) : true; }
  baker.noPaint = new Set(meshes.filter((m) => { const p = partByKey(m.userData.partKey); return p && (!inMaterial(p) || !p.bake); }));
  baker.covDone = false;
  if (!silent) { scheduleBake(20); markDirty(600); }
  renderParts(); syncPartHighlight(); syncDonorControls(); UV?.partsChanged();
}
function applySolo() {      // solo меняет только окно: атлас, запекание и захват слоёв остаются как были
  for (const m of meshes) { const p = partByKey(m.userData.partKey); m.visible = p ? partShown(p) : true; }
  renderParts(); syncPartHighlight(); UV?.partsChanged();
}
function setSolo(key) {
  if (key && !S.parts.some(p => p.key === key && inMaterial(p))) return;
  const before = S.solo;
  S.solo = S.solo === key ? null : (key || null);
  const after = S.solo;
  applySolo();
  if (before !== after) {
    const put = (v) => { S.solo = v; applySolo(); };
    hist.push(after ? `Только часть: ${(partByKey(after) || {}).name || after}` : 'Просмотр частей восстановлен', () => put(before), () => put(after));
  }
  const p = partByKey(S.solo);
  status(p ? `Только часть «${p.name}» — временный просмотр. Повторный клик или Alt+H вернёт прежний набор.` : 'Просмотр восстановлен: набор «видно» как до изоляции.');
}
function setPartFlags(changes, label, extra = {}) {      // одно действие истории на весь набор флагов и выход из «только»
  const snap = () => ({ flags: S.parts.map((p) => ({ key: p.key, show: p.show, bake: p.bake })), solo: S.solo });
  const before = snap();
  for (const c of changes) { const p = partByKey(c.key); if (!p || !inMaterial(p)) continue; if (c.show !== undefined) p.show = c.show; if (c.bake !== undefined) p.bake = c.bake; }
  if ('solo' in extra) S.solo = extra.solo;
  const after = snap();
  if (JSON.stringify(before) === JSON.stringify(after)) return false;
  const put = (s) => { for (const x of s.flags) { const p = partByKey(x.key); if (p) { p.show = x.show; p.bake = x.bake; } } S.solo = s.solo; applyParts(); };
  hist.push(label, () => put(before), () => put(after));
  applyParts();
  return true;
}
function hidePart(key) {
  const p = partByKey(key); if (!p) return false;
  return setPartFlags([{ key, show: false }], `Часть скрыта: ${p.name}`);
}
function isolatePart(key) {      // Shift+H: остальные скрыты постоянно (это не solo)
  const p = partByKey(key); if (!p || !inMaterial(p)) return false;
  return setPartFlags(S.parts.map((x) => ({ key: x.key, show: x.key === key })), `Скрыты все, кроме: ${p.name}`);
}
function showAllParts() {
  const wasSolo = S.solo;
  const changed = setPartFlags(S.parts.map((p) => ({ key: p.key, show: true })), 'Показаны все части', { solo: null });
  return changed || !!wasSolo;
}
function selectPart(key) { S.partSel = key || null; renderParts(); syncPartHighlight(); }
function setPartHover(key) { const k = key || null; if (S.partHover === k) return; S.partHover = k; syncPartHighlight(); }
const targetPart = () => partByKey(S.partHover) || partByKey(S.partSel);
function withLayerView(L, fn) {      // кадр слоя рисуется с теми частями, которые видел этот слой, независимо от того, что включено сейчас
  const hid = L && L.hidden && L.hidden.length ? new Set(L.hidden) : null, was = meshes.map((m) => m.visible);
  meshes.forEach((m) => { m.visible = (!S.materialScoped || m.userData.sourceMaterialIndex === S.activeMaterial) && !(hid && hid.has(m.userData.partKey)); });
  try { return fn(); } finally { meshes.forEach((m, i) => { m.visible = was[i]; }); }
}
function renderParts() {
  const box = $('#partsBox'); if (!box) return;
  const parts = S.parts.filter(inMaterial);
  const PS = 7, pages = Math.max(1, Math.ceil(parts.length / PS)); S.partPage = Math.min(Math.max(S.partPage, 0), pages - 1);
  const hiddenN = parts.filter((p) => !p.show).length, noBake = parts.filter((p) => !p.bake).length;
  $('#partsSum').textContent = `${parts.length} частей` + (hiddenN ? `, скрыто ${hiddenN}` : '') + (noBake ? `, не красить ${noBake}` : '') + (S.solo ? ', только одна (просмотр)' : '');
  const note = $('#partsNote'); if (note) { note.textContent = S.partsNote; note.style.display = S.partsNote ? '' : 'none'; }
  box.innerHTML = '';
  parts.forEach((p, i) => {
    if (i < S.partPage * PS || i >= (S.partPage + 1) * PS) return;
    const r = document.createElement('div'); r.className = 'prow'; r.dataset.key = p.key;
    r.innerHTML = `<label title="Показать часть в окне; слои, снятые при выключенной части, её не видят"><input type="checkbox" data-s ${p.show ? 'checked' : ''}> видно</label><label title="Красить эту часть при запекании атласа"><input type="checkbox" data-b ${p.bake ? 'checked' : ''}> красить</label><span class="pn"></span><button data-solo></button>`;
    const pn = r.querySelector('.pn');
    pn.textContent = p.name;      // имя части приходит из файла модели: только textContent, не HTML
    pn.title = `${p.name} · ${p.tris} треугольников${p.mat ? ' · материал: ' + p.mat : ''}${p.note ? ' · ' + p.note : ''}\nКлик — выбрать и подсветить. H — скрыть, Shift+H — скрыть остальные, Alt+H — показать все.`;
    pn.addEventListener('click', () => { selectPart(p.key); status(`Выбрана часть «${p.name}» · ${p.tris} треугольников. H — скрыть, Shift+H — скрыть остальные, Alt+H — показать все.`); });
    const sb = r.querySelector('[data-solo]');
    sb.textContent = S.solo === p.key ? 'вернуть' : 'только';
    sb.title = S.solo === p.key ? 'Выйти из просмотра только этой части: прежний набор «видно» и «красить» восстановится' : 'Временный просмотр: показать только эту часть. Набор «видно» и «красить» не меняется';
    sb.addEventListener('click', () => setSolo(p.key));
    r.querySelector('[data-s]').addEventListener('change', (e) => setPartFlags([{ key: p.key, show: e.target.checked }], `Часть «${p.name}»: ${e.target.checked ? 'показана' : 'скрыта'}`));
    r.querySelector('[data-b]').addEventListener('change', (e) => setPartFlags([{ key: p.key, bake: e.target.checked }], `Часть «${p.name}»: ${e.target.checked ? 'красить' : 'не красить'}`));
    box.appendChild(r);
  });
  if (pages > 1) { const pg = document.createElement('div'); pg.className = 'pager'; pg.innerHTML = `<button data-pg="-1" ${S.partPage === 0 ? 'disabled' : ''}>◀</button><span>стр. ${S.partPage + 1} из ${pages}</span><button data-pg="1" ${S.partPage >= pages - 1 ? 'disabled' : ''}>▶</button>`; pg.querySelectorAll('[data-pg]').forEach((b) => b.addEventListener('click', () => { S.partPage += parseInt(b.dataset.pg); renderParts(); syncPartHighlight(); })); box.appendChild(pg); }
  syncPartHighlight();
}
// ---- подсветка части: контур по силуэту (нормали выдавлены назад, задняя сторона) поверх кадра. Наведённая — голубая, выбранная — янтарная.
const HL_VS = `#include <clipping_planes_pars_vertex>
uniform float uThickness;
void main() {
  vec3 p = position + normal * uThickness;
  vec4 mvPosition = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mvPosition;
  #include <clipping_planes_vertex>
}`;
const HL_FS = `#include <clipping_planes_pars_fragment>
uniform vec3 uColor;
void main() {
  #include <clipping_planes_fragment>
  gl_FragColor = vec4(uColor, 1.0);
  #include <colorspace_fragment>      // без перевода в sRGB контур рисуется темнее цвета панели
}`;
function makeHighlight(color) {
  const outline = new THREE.ShaderMaterial({ uniforms: { uThickness: { value: 0.002 }, uColor: { value: new THREE.Color(color) } }, vertexShader: HL_VS, fragmentShader: HL_FS, side: THREE.BackSide, depthWrite: false, clipping: true });
  const tint = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.18, depthWrite: false, side: THREE.DoubleSide });      // запасной вариант для сетки без нормалей
  const o = new THREE.Mesh(new THREE.BufferGeometry(), outline);
  o.userData.outline = outline; o.userData.tint = tint;
  o.matrixAutoUpdate = false; o.frustumCulled = false; o.visible = false; o.renderOrder = 5;
  overlay.add(o);
  return o;
}
const hlHover = makeHighlight(0x8fe6ff), hlSel = makeHighlight(0xffc46b);
function placeHighlight(o, key) {
  const m = meshOfPart(key);
  if (!m || !m.visible) { o.visible = false; return; }
  o.geometry = m.geometry;
  o.material = m.geometry.attributes.normal ? o.userData.outline : o.userData.tint;
  o.userData.outline.uniforms.uThickness.value = Math.max(1e-4, (S.subject.ext || 1) * 0.0022);
  o.matrix.copy(m.matrixWorld); o.matrixWorldNeedsUpdate = true; o.visible = true;
}
function syncPartHighlight() {
  placeHighlight(hlSel, S.partSel);
  placeHighlight(hlHover, S.partHover === S.partSel ? null : S.partHover);
  document.querySelectorAll('#partsBox .prow').forEach((r) => { r.classList.toggle('hov', r.dataset.key === S.partHover); r.classList.toggle('sel', r.dataset.key === S.partSel); });
}
let hoverPt = null;
function pickPartAt(x, y) {
  const r = canvas.getBoundingClientRect();
  ndc.set(((x - r.left) / r.width) * 2 - 1, -((y - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(ndc, camera);
  const h = ray.intersectObjects(meshes.filter((m) => m.visible), false)[0];
  return h ? h.object.userData.partKey : null;
}
canvas.addEventListener('pointermove', (e) => { hoverPt = e.buttons ? null : { x: e.clientX, y: e.clientY }; });      // с зажатой кнопкой идёт облёт или мазок: часть не подсвечиваем
canvas.addEventListener('pointerleave', () => { hoverPt = null; setPartHover(null); });
// ---- сечение: плоскость, которой отсекается ненужное (как в CAD: плоскость стоит в сцене, её двигают и вращают мышью, стрелка показывает, какая сторона остаётся).
// Оставляется то, где dot(n, x) + c >= 0. Плоскость записывается в слой при съёмке (L.clip) и переносится на зеркальный слой.
function clipInit() {      // первое включение: плоскость ставится в точку интереса (или центр кадра) и смотрит по взгляду
  const k = S.clip; if (k.pos) return;
  k.pos = (S.zone.set ? S.zone.point : controls.target).toArray(); setClipOrient('view');
}
function setClipOrient(axis) {      // по взгляду (срезается ближнее: например рука, закрывающая торс) или по осям X, Y, Z модели
  const k = S.clip;
  if (axis === 'view') {
    camera.updateMatrixWorld(true);
    k.quat = camera.quaternion.clone().multiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), Math.PI)).normalize().toArray();
  } else {
    const n = new THREE.Vector3(axis === 'x' ? 1 : 0, axis === 'y' ? 1 : 0, axis === 'z' ? 1 : 0);
    k.quat = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), n).toArray();
  }
  k.axis = axis;
}
function clipPlaneNow() {
  const k = S.clip; if (!k.on || !k.pos) return null;
  const n = new THREE.Vector3(0, 0, 1).applyQuaternion(new THREE.Quaternion(...k.quat)); if (k.flip) n.negate();
  return { n: n.toArray().map((x) => +x.toFixed(6)), c: +(-n.dot(new THREE.Vector3(...k.pos))).toFixed(6) };
}
function clipOffsetValue() {
  const k = S.clip; if (!k.pos || !k.quat) return 0;
  const bb = S.subject.bbox, center = bb ? new THREE.Vector3(...bb.min).add(new THREE.Vector3(...bb.max)).multiplyScalar(0.5) : new THREE.Vector3();
  const n = new THREE.Vector3(0, 0, 1).applyQuaternion(new THREE.Quaternion(...k.quat)); if (k.flip) n.negate();
  return n.dot(new THREE.Vector3(...k.pos).sub(center));
}
function setClipOffset(value) {
  clipInit();
  const k = S.clip, bb = S.subject.bbox, center = bb ? new THREE.Vector3(...bb.min).add(new THREE.Vector3(...bb.max)).multiplyScalar(0.5) : new THREE.Vector3();
  const n = new THREE.Vector3(0, 0, 1).applyQuaternion(new THREE.Quaternion(...k.quat)); if (k.flip) n.negate();
  const pos = new THREE.Vector3(...k.pos), delta = value - n.dot(pos.clone().sub(center));
  pos.addScaledVector(n, delta); k.pos = pos.toArray(); k.on = true;
  syncClipUI(); markDirty();
}
const clipPlanes = (c) => (c ? [new THREE.Plane(new THREE.Vector3(...c.n), c.c)] : []);
const clipVis = new THREE.Group(), clipSurface = new THREE.Group(), clipArrow = new THREE.ArrowHelper(new THREE.Vector3(0, 0, 1), new THREE.Vector3(0, 0, 0), 0.32, 0x66ddff, 0.09, 0.05);
{ const g = new THREE.PlaneGeometry(1, 1);
  clipSurface.add(new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: 0x44ccff, transparent: true, opacity: 0.08, side: THREE.DoubleSide, depthTest: false, depthWrite: false })),
    new THREE.LineSegments(new THREE.EdgesGeometry(g), new THREE.LineBasicMaterial({ color: 0x66ddff, transparent: true, opacity: 0.9, depthTest: false })));
  clipArrow.traverse((o) => { if (o.material) { o.material.depthTest = false; o.material.transparent = true; } });
  clipVis.add(clipSurface, clipArrow); clipVis.visible = false; overlay.add(clipVis); }
const tc = new TransformControls(camera, canvas);        // ручки перемещения и вращения плоскости
tc.setSize(1.1); tc.setMode('translate'); overlay.add(tc.getHelper());
tc.addEventListener('dragging-changed', (e) => { controls.enabled = !e.value && !S.alignMode; if (!e.value) configControls(); });
tc.addEventListener('objectChange', () => { S.clip.pos = clipVis.position.toArray(); S.clip.quat = clipVis.quaternion.toArray(); S.clip.axis = 'free'; syncClipUI(); markDirty(); });
let clipPointerClaimed = false;
canvas.addEventListener('pointerdown', (e) => {
  if (e.button !== 0 || !S.clip.on || !S.clip.show || tc.object !== clipVis) return;
  const r = canvas.getBoundingClientRect();
  tc.pointerHover({ x: ((e.clientX - r.left) / r.width) * 2 - 1, y: -((e.clientY - r.top) / r.height) * 2 + 1, button: e.button });
  if (tc.axis !== null) { clipPointerClaimed = true; controls.enabled = false; }
}, true);      // раньше OrbitControls: если клик по ручке, камера не начинает орбиту
const releaseClipPointer = () => {
  if (!clipPointerClaimed) return;
  clipPointerClaimed = false;
  queueMicrotask(() => { if (!tc.dragging) { controls.enabled = !S.alignMode; if (!S.alignMode) configControls(); } });
};
canvas.addEventListener('pointerup', releaseClipPointer, true);
canvas.addEventListener('pointercancel', releaseClipPointer, true);
function updateClipVis() {
  const fitSurfaceToModel = () => {
    const bb = S.subject.bbox;
    if (!bb) { clipSurface.position.set(0, 0, 0); clipSurface.scale.setScalar(S.subject.ext || 1); return; }
    const inv = clipVis.quaternion.clone().invert(), origin = clipVis.position;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (let i = 0; i < 8; i++) {
      const p = new THREE.Vector3(i & 1 ? bb.max[0] : bb.min[0], i & 2 ? bb.max[1] : bb.min[1], i & 4 ? bb.max[2] : bb.min[2]).sub(origin).applyQuaternion(inv);
      minX = Math.min(minX, p.x); minY = Math.min(minY, p.y); maxX = Math.max(maxX, p.x); maxY = Math.max(maxY, p.y);
    }
    const w = Math.max(0.12, maxX - minX), h = Math.max(0.12, maxY - minY), margin = 1.08;
    clipSurface.position.set((minX + maxX) / 2, (minY + maxY) / 2, 0);
    clipSurface.scale.set(w * margin, h * margin, 1);
  };
  if (S.through) {      // смотрим камерой слоя: показываем плоскость этого слоя, без ручек
    tc.detach(); const c = S.through.clip; if (!c) { clipVis.visible = false; return null; }
    const n = new THREE.Vector3(...c.n); clipVis.visible = true; clipVis.position.copy(n).multiplyScalar(-c.c); clipVis.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), n); clipVis.scale.set(1, 1, 1); fitSurfaceToModel(); clipArrow.rotation.x = 0; return c;
  }
  const k = S.clip; if (!k.on || !k.pos) { tc.detach(); clipVis.visible = false; return null; }
  if (!tc.dragging) { clipVis.position.set(...k.pos); clipVis.quaternion.set(...k.quat); }
  clipVis.scale.set(1, 1, 1); fitSurfaceToModel(); clipVis.visible = k.show; clipArrow.rotation.x = k.flip ? Math.PI : 0;
  if (k.show && !S.alignMode) { if (tc.object !== clipVis) tc.attach(clipVis); } else tc.detach();
  return clipPlaneNow();
}
function setBuildTitle() {
  const title = 'Проекция — Студия BuildBible';
  document.title = title;
}
function updateClipSide() {      // в разрезе показываем и красим только лицевые полигоны: изнанка среза не видна и не ловит кисть
  const side = S.clip.on ? THREE.FrontSide : THREE.DoubleSide;
  if (baseMat) baseMat.side = side;
  if (flatMat) flatMat.side = side;
  if (SM.uvMat) { SM.uvMat.side = side; SM.flatMat.side = side; SM.guideMat.side = side; }
}
function syncClipUI() {
  updateClipSide();
  const k = S.clip; $('#tbClip').classList.toggle('on', k.on); $('#clipOn').checked = k.on; $('#clipAxis').value = ['view', 'x', 'y', 'z'].includes(k.axis) ? k.axis : 'free'; $('#clipShow').checked = k.show;
  $('#clipMove').classList.toggle('on', tc.mode === 'translate'); $('#clipRot').classList.toggle('on', tc.mode === 'rotate');
  $('#clipViewTools').style.display = k.on && !S.through ? 'flex' : 'none';
  $('#clipViewMove').classList.toggle('on', tc.mode === 'translate'); $('#clipViewRotate').classList.toggle('on', tc.mode === 'rotate');
  $('#clipViewMove').setAttribute('aria-pressed', String(tc.mode === 'translate')); $('#clipViewRotate').setAttribute('aria-pressed', String(tc.mode === 'rotate'));
  const extent = Math.max(S.subject.ext || 1, 0.1), offset = clipOffsetValue();
  $('#clipOffset').min = String(-extent); $('#clipOffset').max = String(extent); $('#clipOffset').step = String(Math.max(0.002, extent / 500));
  $('#clipOffset').value = String(THREE.MathUtils.clamp(offset, -extent, extent)); $('#clipOffsetV').textContent = offset.toFixed(2);
  $('#clipInfo').textContent = k.on ? 'Тащи стрелки (двигать) или кольца (вращать) прямо в окне. Голубая стрелка указывает на ту сторону, которая ОСТАЁТСЯ; «⇄ сторона» переворачивает.' : 'Сечение выключено.';
}
function draftLayerFromView() {      // параметры слоя из текущего вида окна, слой ещё не создан
  camera.updateMatrixWorld(true);
  let dist = camera.position.distanceTo(controls.target);
  const frameH = 2 * dist * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2);
  const z = S.zone, m = camera.matrixWorld.clone();
  if (S.orthoLayers) {      // у ортографического слоя камера встаёт на 3 м от цели: расстояние на кадр не влияет
    dist = 3; const back = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 2);
    m.setPosition(controls.target.clone().addScaledVector(back, dist));
  }
  return { m: m.toArray(), ortho: S.orthoLayers, scale: frameH, fov: camera.fov, target: controls.target.clone(), dist, clip: clipPlaneNow(), hidden: S.parts.some((p) => !inMaterial(p) || !p.show) ? [...partKeys()] : null,
    zone: z.set && z.fall ? { use: true, point: z.point.clone(), rIn: z.rIn, rOut: z.rOut, cyl: z.cyl !== false } : { use: false, point: z.point.clone(), rIn: z.rIn, rOut: z.rOut, cyl: z.cyl !== false } };
}
function findLayerForDraft(d, except) {      // такой же ракурс уже снят (камера, кадр, перспектива совпадают)
  return S.layers.find((l) => l !== except && l.ortho === d.ortho && Math.abs(l.scale - d.scale) / d.scale < 0.01 && l.m.length === d.m.length && l.m.every((v, i) => Math.abs(v - d.m[i]) < 2e-3)) || null;
}
// новый слой при сведении стопкой встаёт наверх (свежий ракурс перекрывает старые), при сведении средним — в конец списка;
// at — явное место (зеркало ложится сразу под свой исходник)
function commitLayer(d, customName = '', at = null) {
  renderer.render(modelScene, camera);
  const thumb = thumbFromCanvas();
  const va = viewAngles(), strict = S.lastViewAt && Math.abs(va.az - S.lastViewAt.az) < 1 && Math.abs(va.el - S.lastViewAt.el) < 1;
  const nm = strict ? S.lastView : (S.zone.set ? 'Зона' : 'Вид');       // имя вида только пока облёт не сдвинут
  const L = {
    id: S.nextId++, name: customName || `${nm}_${String(S.nextId - 1).padStart(2, '0')}`, ...d,
    image: null, imageName: '', maskCanvas: null, maskTex: null,
    opacity: 1, priority: 1, angleLimit: 80, angleCore: 35, enabled: true, thumb,
  };
  folderOf(L);
  const before = selectionState();
  const pos = at ?? (S.blend === 'stack' ? 0 : S.layers.length);
  insertLayer(L, pos);
  const after = selectionState();
  hist.push(`Слой добавлен: ${L.name}`, () => { detachLayer(L); putSelection(before); }, () => { insertLayer(L, pos); putSelection(after); });
  return L;
}
function selectionState() { return { sel: S.sel, multi: [...S.multi] }; }
function putSelection(s) {      // откат добавления/удаления слоя возвращает и выделение, а не «последний в списке»
  S.sel = Math.max(-1, Math.min(s.sel, S.layers.length - 1));
  S.multi = new Set(s.multi.filter((id) => S.layers.some((l) => l.id === id)));
  renderLayers();
}
function insertLayer(L, at = S.layers.length) {
  S.layers.splice(Math.max(0, Math.min(at, S.layers.length)), 0, L);
  S.sel = S.layers.indexOf(L); S.multi = new Set([L.id]);
  renderLayers(); scheduleBake(10);
}
function detachLayer(L) {
  const i = S.layers.indexOf(L); if (i < 0) return -1;
  S.layers.splice(i, 1); S.sel = Math.min(S.sel, S.layers.length - 1);
  renderLayers(); scheduleBake(10);
  return i;
}
function layerBytes(L) {      // удалённый слой живёт в замыкании истории: учитываем его растр и blob-ы честно
  let n = 0;
  const im = L.image && L.image.image; if (im && im.width) n += im.width * im.height * 4;
  if (L.maskCanvas) n += L.maskCanvas.width * L.maskCanvas.height * 4;
  if (L.userBlob) n += L.userBlob.size || 0;
  for (const v of L.variants || []) n += (v.blob && v.blob.size) || 0;
  return n;
}
function captureLayer() {
  const L = commitLayer(draftLayerFromView());
  status(`Слой «${L.name}» сохранён. Экспортируйте его через «Обмен изображениями» или добавьте изображение кнопкой «Картинка…».`);
}
// ---- поиск дыр: ярко-пурпурные тексели внутри островов, где ни один слой и ни одна кисть не дали цвета
function uvTo3D(u, v) {      // точка и нормаль на модели для UV-координаты (перебор треугольников: вызывается для нескольких точек)
  const bu = new THREE.Vector2(u, v), eps = -1e-6;
  for (const m of meshes) {
    const g = m.geometry, uvA = g.attributes.uv, pos = g.attributes.position, nrm = g.attributes.normal, idx = g.index;
    const tri = idx ? idx.count / 3 : pos.count / 3;
    for (let t = 0; t < tri; t++) {
      const i0 = idx ? idx.getX(t * 3) : t * 3, i1 = idx ? idx.getX(t * 3 + 1) : t * 3 + 1, i2 = idx ? idx.getX(t * 3 + 2) : t * 3 + 2;
      const ax = uvA.getX(i0), ay = uvA.getY(i0), bx = uvA.getX(i1), by = uvA.getY(i1), cx = uvA.getX(i2), cy = uvA.getY(i2);
      const d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy); if (Math.abs(d) < 1e-14) continue;
      const w0 = ((by - cy) * (bu.x - cx) + (cx - bx) * (bu.y - cy)) / d, w1 = ((cy - ay) * (bu.x - cx) + (ax - cx) * (bu.y - cy)) / d, w2 = 1 - w0 - w1;
      if (w0 < eps || w1 < eps || w2 < eps) continue;
      const P0 = new THREE.Vector3().fromBufferAttribute(pos, i0), P1 = new THREE.Vector3().fromBufferAttribute(pos, i1), P2 = new THREE.Vector3().fromBufferAttribute(pos, i2);
      const p = P0.multiplyScalar(w0).addScaledVector(P1, w1).addScaledVector(P2, w2).applyMatrix4(m.matrixWorld);
      const N0 = new THREE.Vector3().fromBufferAttribute(nrm, i0), N1 = new THREE.Vector3().fromBufferAttribute(nrm, i1), N2 = new THREE.Vector3().fromBufferAttribute(nrm, i2);
      const n = N0.multiplyScalar(w0).addScaledVector(N1, w1).addScaledVector(N2, w2).transformDirection(m.matrixWorld).normalize();
      return { point: p, normal: n, mesh: m.name };
    }
  }
  return null;
}
function holeMap() {      // атлас, где места без цвета помечены: hole(i) и cover(i) по номеру текселя
  const wasHoles = S.holes, wasMode = S.viewMode; S.holes = true; S.viewMode = 'result';
  bakeNow();
  const N = baker.res, px = baker.readPixels(), cv = new Uint8Array(N * N * 4);
  renderer.readRenderTargetPixels(baker.covRT, 0, 0, N, N, cv);
  S.holes = wasHoles; S.viewMode = wasMode; bakeNow();
  const cover = (i) => cv[i * 4] > 128;
  return { N, cover, hole: (i) => px[i * 4] > 250 && px[i * 4 + 1] < 6 && px[i * 4 + 2] > 250 && cover(i) };
}
function findHoles(top = 8) {
  const { N, cover, hole } = holeMap();
  const G = 64, cell = N / G, cnt = new Uint32Array(G * G);
  let holes = 0, covered = 0;
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
    const i = y * N + x;
    if (cover(i)) covered++;
    if (hole(i)) { holes++; cnt[Math.floor(y / cell) * G + Math.floor(x / cell)]++; }
  }
  const cells = [];
  for (let k = 0; k < cnt.length; k++) if (cnt[k] > 12) cells.push({ k, count: cnt[k] });
  cells.sort((a, b) => b.count - a.count);
  const clusters = cells.slice(0, top).map((c) => {
    const u = ((c.k % G) + 0.5) * cell / N, v = (Math.floor(c.k / G) + 0.5) * cell / N, h3 = uvTo3D(u, v);
    return { u: +u.toFixed(4), v: +v.toFixed(4), count: c.count, point: h3 ? h3.point.toArray() : null, normal: h3 ? h3.normal.toArray() : null, mesh: h3 ? h3.mesh : null };
  });
  const r = { holes, covered, pct: covered ? +(100 * holes / covered).toFixed(3) : 0, clusters };
  status(`Дыр: ${holes} текселей из ${covered} (${r.pct}%). Крупных скоплений: ${cells.length}. Включите «Дыры ярко», чтобы увидеть их на модели.`);
  return r;
}
// ракурс «в упор на точку вдоль нормали»: для добивки дыр дополнительными слоями
function viewAt(point, normal, frame = 0.3, opts = {}) {
  leaveThrough();
  const n = (normal instanceof THREE.Vector3 ? normal : new THREE.Vector3(...normal)).clone().normalize();
  const p = point instanceof THREE.Vector3 ? point : new THREE.Vector3(...point);
  S.zone.point.copy(p); S.zone.set = true; S.zone.size = frame;
  if (opts.fall !== undefined) { S.zone.fall = !!opts.fall; S.zone.rIn = opts.rIn ?? frame * 0.35; S.zone.rOut = opts.rOut ?? frame * 0.65; }
  controls.target.copy(p);
  camera.fov = fovFromFocal(S.focal); camera.updateProjectionMatrix();
  camera.position.copy(p).addScaledVector(n, distForFrame(frame));
  camera.up.set(0, Math.abs(n.y) > 0.95 ? 0 : 1, Math.abs(n.y) > 0.95 ? -1 : 0);
  controls.update(); S.lastViewAt = null;
  return draftLayerFromView();
}
// «Куда дальше?»: камера, которая закроет больше всего мест без цвета. Ракурсы подбираются по очереди: следующий считает
// прежние уже снятыми. everything — вся поверхность считается пустой (набор ракурсов для чистой модели).
let nextPlan = null;
function surfacePoints(count = 24000) {
  const list = meshes.filter((m) => !baker.noPaint.has(m)), total = list.reduce((n, m) => n + (m.geometry.index ? m.geometry.index.count : m.geometry.attributes.position.count), 0);
  const pos = new Float32Array(total * 3), nrm = new Float32Array(total * 3), uv = new Float32Array(total * 2), v = new THREE.Vector3(), nm = new THREE.Matrix3();
  let o = 0;
  for (const m of list) {
    const g = m.geometry, P0 = g.attributes.position, N0 = g.attributes.normal, U0 = g.attributes.uv, n = g.index ? g.index.count : P0.count;
    m.updateWorldMatrix(true, false); nm.getNormalMatrix(m.matrixWorld);
    for (let k = 0; k < n; k++, o++) {
      const i = g.index ? g.index.getX(k) : k;
      v.fromBufferAttribute(P0, i).applyMatrix4(m.matrixWorld).toArray(pos, o * 3);
      v.fromBufferAttribute(N0, i).applyMatrix3(nm).normalize().toArray(nrm, o * 3);
      if (U0) { uv[o * 2] = U0.getX(i); uv[o * 2 + 1] = U0.getY(i); }
    }
  }
  return NV.sampleSurface({ pos, nrm, uv }, count);
}
function startNextPlan(everything) {
  const pts = surfacePoints(), { N, hole } = everything ? { N: 1, hole: () => true } : holeMap(), weight = new Float32Array(pts.n), wrap = (t) => Math.min(N - 1, Math.max(0, Math.floor((t - Math.floor(t)) * N)));
  let open = 0;
  for (let i = 0; i < pts.n; i++) if (hole(wrap(pts.uv[i * 2 + 1]) * N + wrap(pts.uv[i * 2]))) { weight[i] = 1; open++; }
  const c = [0, 0, 0], r2 = []; for (let i = 0; i < pts.n; i++) for (let k = 0; k < 3; k++) c[k] += pts.p[i * 3 + k] / pts.n;
  for (let i = 0; i < pts.n; i++) r2.push(Math.hypot(pts.p[i * 3] - c[0], pts.p[i * 3 + 1] - c[1], pts.p[i * 3 + 2] - c[2]));
  return { pts, weight, open, center: c, radius: r2.reduce((a, b) => Math.max(a, b), 0), shown: 0 };
}
function nextViews(count = 1, { everything = false, plan = null, always = 0 } = {}) {      // always — сколько прямых видов взять в любом случае: перед, зад, бока
  const T = plan || startNextPlan(everything), out = [], N = 256, hidden = S.parts.some((p) => !inMaterial(p) || !p.show) ? [...partKeys()] : null, clip = clipPlaneNow();
  if (!T.open) return { holes: 0, views: out, plan: T };
  const look = (cam) => {      // глубина кадра и то, что он закроет
    const at = cam.center.map((v, k) => v + cam.z[k] * cam.dist), m = [...cam.x, 0, ...cam.y, 0, ...cam.z, 0, ...at, 1];
    const f = baker.renderDepthMap({ m, ortho: true, scale: cam.scale, dist: cam.dist, hidden, clip }, N), depth = new Float32Array(N * N);
    for (let i = 0; i < N * N; i++) depth[i] = f[i * 4];
    return NV.seen(T.pts, T.weight, cam, depth, N);
  };
  for (let k = 0; k < count; k++) {
    let best = null; const must = k < always;
    for (const [i, dir] of NV.directions().entries()) {
      if (must && i !== k) continue;
      const cam = { ...NV.axes(dir), center: T.center, scale: T.radius * 2.1, dist: T.radius * 2 }, see = look(cam), g = NV.gain(T.weight, see), rank = g * (i < 6 ? 1.1 : 1);      // прямой вид проще сравнивать
      if (!best || rank > best.rank) best = { g, rank, cam, see };
    }
    if (must && best.g < T.pts.n * 0.0015) continue;
    if (best.g < T.pts.n * 0.0015) { T.rest = NV.gain(T.weight, new Float32Array(T.pts.n).fill(1)) / T.pts.n; break; }      // остались места, которых снаружи не видно
    const cam = { ...best.cam, ...NV.tighten(T.pts, T.weight, best.see, best.cam) }, see = look(cam);
    out.push({ point: cam.center, direction: cam.z, span: cam.scale, closes: NV.gain(T.weight, see.map((v) => (v > 0.02 ? 1 : 0))) / T.open });
    for (let i = 0; i < T.pts.n; i++) T.weight[i] *= 1 - see[i];
  }
  return { holes: T.open / T.pts.n, views: out, rest: T.rest ?? null, plan: T };
}
function straightFrame(point, direction, span) {      // кадр без перспективы: камера снаружи модели смотрит на точку
  const a = NV.axes(direction), dist = subjectRadius() * 2.2; return { m: [...a.x, 0, ...a.y, 0, ...a.z, 0, ...point.map((x, k) => x + a.z[k] * dist), 1], ortho: true, scale: span, dist };
}
function lookAtNextHole() {
  const now = startNextPlan(false);      // пустые места изменились (новая картинка, кисть, другая модель) — подбор идёт заново
  if (!nextPlan || nextPlan.open !== now.open || nextPlan.pts.area !== now.pts.area) nextPlan = now;
  const { holes, views, rest } = nextViews(1, { plan: nextPlan }), pc = (v) => (v * 100).toFixed(v < 0.1 ? 1 : 0) + '%';
  if (!holes) { status('Мест без цвета нет: вся поверхность закрашена.'); return null; }
  if (!views.length) {
    status(nextPlan.shown ? `Полезных ракурсов больше нет. Без цвета осталось бы ${pc(rest)} поверхности — это складки и изнанка, снаружи их не видно: подойдёт «Залить дыры». Следующее нажатие начнёт сначала.` : `Без цвета ${pc(holes)} поверхности, но снаружи этого не видно: подойдёт «Залить дыры».`);
    nextPlan = null; return null;
  }
  const v = views[0]; nextPlan.shown++;
  viewAt(v.point, v.direction, v.span, { fall: S.zone.fall, rIn: v.span * 0.55, rOut: v.span * 0.8 }); syncZoneUI(); updateZoneVisual();
  status(`Ракурс ${nextPlan.shown}: закроет ${pc(v.closes)} пустых мест (сейчас без цвета ${pc(holes)} поверхности). Нажми «Снять ракурс», следующий ракурс — «Куда дальше?» ещё раз.`);
  return v;
}
// «Залить дыры»: дыры закрашиваются цветом ближайших закрашенных соседей и кладутся на слой ручной докраски (их можно потом поправить кистью или отменить)
function fillHolesToPaint() {
  const prevRes = baker.res, prevHoles = S.holes, prevMode = S.viewMode, N = 2048;
  S.viewMode = 'result'; baker.setSize(N, baker.zres);
  S.holes = true; bakeNow(); const hm = baker.readPixels();
  S.holes = false; bakeNow(true); const col = new Uint8Array(baker.readPixels());
  const known = new Uint8Array(N * N); let remaining = [];
  for (let i = 0; i < N * N; i++) { if (hm[i * 4] > 250 && hm[i * 4 + 1] < 8 && hm[i * 4 + 2] > 250) remaining.push(i); else known[i] = 1; }
  const total = remaining.length, filled = [];
  for (let it = 0; it < 500 && remaining.length; it++) {
    const next = [], fills = [];
    for (const i of remaining) {
      const x = i % N, y = (i - x) / N; let r = 0, g = 0, b = 0, n = 0;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        if (!dx && !dy) continue; const xx = x + dx, yy = y + dy; if (xx < 0 || yy < 0 || xx >= N || yy >= N) continue;
        const j = yy * N + xx; if (known[j]) { r += col[j * 4]; g += col[j * 4 + 1]; b += col[j * 4 + 2]; n++; }
      }
      if (n) fills.push([i, r / n, g / n, b / n]); else next.push(i);
    }
    if (!fills.length) break;
    for (const [i, r, g, b] of fills) { col[i * 4] = r; col[i * 4 + 1] = g; col[i * 4 + 2] = b; known[i] = 1; filled.push(i); }
    remaining = next;
  }
  const hadPaint = !!S.paint, P2 = ensurePaint(), pd = { kind: 'paint' }, before = canvasUndoBefore(pd);
  const g2 = P2.canvas.getContext('2d'), img = g2.getImageData(0, 0, N, N);
  for (const i of filled) { img.data[i * 4] = col[i * 4]; img.data[i * 4 + 1] = col[i * 4 + 1]; img.data[i * 4 + 2] = col[i * 4 + 2]; img.data[i * 4 + 3] = 255; }
  g2.putImageData(img, 0, 0); P2.tex.needsUpdate = true; P2.dirty = true;
  if (filled.length) canvasUndoAfter(pd, 'Залиты дыры', before, !hadPaint);
  else if (!hadPaint) dropTarget(pd);
  S.holes = prevHoles; S.viewMode = prevMode; if (prevRes !== N) baker.setSize(prevRes, baker.zres);
  scheduleBake(10); markDirty(1200);
  status(`Залито дыр: ${filled.length} из ${total} текселей${remaining.length ? ` (осталось недостижимых: ${remaining.length})` : ''}. Результат на слое кисти, отмена: Ctrl+Z.`);
  return { total, filled: filled.length, left: remaining.length };
}
// «Снять круг»: n видов вокруг точки интереса (или центра), рамка как сейчас в окне; новые слои выбираются, затем их можно выгрузить комплектом
function captureRing(n = 8, el = 0) {
  const target = S.zone.set ? S.zone.point.clone() : controls.target.clone();
  const dist = camera.position.distanceTo(controls.target), frame = 2 * dist * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2);
  const made = [];
  for (let k = 0; k < n; k++) {
    const az = Math.round(k * 360 / n), a = az * Math.PI / 180, e = el * Math.PI / 180;
    const d = viewAt(target, [Math.sin(a) * Math.cos(e), Math.sin(e), Math.cos(a) * Math.cos(e)], frame);
    let L = findLayerForDraft(d); if (!L) L = commitLayer(d, `круг_az${az}_el${el}`); made.push(L);
  }
  S.multi = new Set(made.map((l) => l.id)); S.sel = S.layers.indexOf(made[0]); renderLayers();
  status(`Снято слоёв: ${made.length}. Они выбраны. Выгрузите их кнопкой «Комплект: выбранные».`);
  return made;
}
// наборы камер для частей тела: вокруг точки интереса, рамка как в окне (Кисть, Стопа, Рука/нога, Голова: нажми кнопку точки, потом набор)
const CAM_SETS = {
  hand: { name: 'кисть', els: [0, 70, -70], azs: [0, 180] },
  foot: { name: 'стопа', els: [0, 60], azs: [0, 90, 180, -90] },
  limb: { name: 'рука/нога', els: [0], azs: [0, 90, 180, -90], extra: [[65, 0], [65, 180], [-65, 0], [-65, 180]] },
  head: { name: 'голова', els: [0], azs: [0, 30, -30, 60, -60, 90, -90, 135, -135, 180], extra: [[70, 0], [70, 180], [-35, 0], [-35, 180]] },
};
function captureSet(kind) {
  const def = CAM_SETS[kind]; if (!def) return [];
  const target = S.zone.set ? S.zone.point.clone() : controls.target.clone();
  const dist = camera.position.distanceTo(controls.target), frame = 2 * dist * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2);
  const combos = []; for (const el of def.els) for (const az of def.azs) combos.push([el, az]); for (const x of def.extra || []) combos.push(x);
  const made = [];
  for (const [el, az] of combos) {
    const a = az * Math.PI / 180, e = el * Math.PI / 180;
    const d = viewAt(target, [Math.sin(a) * Math.cos(e), Math.sin(e), Math.cos(a) * Math.cos(e)], frame);
    let L = findLayerForDraft(d); if (!L) L = commitLayer(d, `${def.name}_az${az}_el${el}`); made.push(L);
  }
  S.multi = new Set(made.map((l) => l.id)); S.sel = S.layers.indexOf(made[0]); renderLayers();
  status(`Набор «${def.name}»: снято слоёв ${made.length}. Они выбраны. Выгрузите их кнопкой «Комплект: выбранные».`);
  return made;
}
// Симметрия: слой с другой стороны тела получается зеркалом (камера отражается через плоскость X=0, картинка переворачивается по горизонтали).
// Работает, если модель симметрична по X. Повторное зеркалирование обновляет уже созданный зеркальный слой, а не плодит новые.
async function mirrorLayer(L, silent = false) {
  if (!L || !L.image) { if (!silent) status('У слоя нет картинки: зеркалить нечего'); return null; }
  const e = L.m, src = L.image.image, W = src.width || 1024, H = src.height || W;
  const c = document.createElement('canvas'); c.width = W; c.height = H; const g = c.getContext('2d'); g.translate(W, 0); g.scale(-1, 1); g.drawImage(src, 0, 0);
  const blob = await new Promise((r) => c.toBlob(r, 'image/png'));
  const m = [e[0], -e[1], -e[2], e[3], -e[4], e[5], e[6], e[7], -e[8], e[9], e[10], e[11], -e[12], e[13], e[14], e[15]];
  const d = { m, ortho: L.ortho, scale: L.scale, fov: L.fov, target: new THREE.Vector3(-L.target.x, L.target.y, L.target.z), dist: L.dist,
    proj: L.proj || 'planar', cyl: L.cyl ? { ...L.cyl, o: [-L.cyl.o[0], L.cyl.o[1], L.cyl.o[2]], a: [-L.cyl.a[0], L.cyl.a[1], L.cyl.a[2]], t1: [-L.cyl.t1[0], L.cyl.t1[1], L.cyl.t1[2]], t2: [-L.cyl.t2[0], L.cyl.t2[1], L.cyl.t2[2]], flip: !L.cyl.flip } : null,
    zone: { use: L.zone.use, point: new THREE.Vector3(-L.zone.point.x, L.zone.point.y, L.zone.point.z), rIn: L.zone.rIn, rOut: L.zone.rOut, cyl: L.zone.cyl !== false } };
  d.clip = L.clip ? { n: [-L.clip.n[0], L.clip.n[1], L.clip.n[2]], c: L.clip.c } : null;      // сечение зеркалится вместе с камерой
  const prevSelL = S.layers[S.sel] || null, prevMulti = new Set(S.multi);
  let M = S.layers.find((l) => l.id === L.mirrorId) || findLayerForDraft(d, L);   // источник исключаем: у симметричного ракурса зеркальная камера совпадает с его собственной
  if (!M) M = commitLayer(d, L.name.replace(/⇄$/, '') + '⇄', S.layers.indexOf(L) + 1);      // зеркало — сразу под исходником
  const file = new File([blob], 'mirror.png', { type: 'image/png' });
  await attachImage(M, file, 'mirror.png'); M.userBlob = file; M.userFor = M.imageName; M.userSavedFor = null;
  Object.assign(M, { opacity: L.opacity, priority: L.priority, angleLimit: L.angleLimit, angleCore: L.angleCore, edgeFade: L.edgeFade ?? null, proj: d.proj, cyl: d.cyl, alignX: -(L.alignX || 0), alignY: L.alignY || 0, alignRot: -(L.alignRot || 0), alignZoom: L.alignZoom || 1, mirrorOf: L.id, enabled: true, clip: d.clip, hidden: L.hidden || null });
  L.mirrorId = M.id;
  if (silent) { S.sel = prevSelL ? S.layers.indexOf(prevSelL) : S.sel; S.multi = prevMulti; }
  renderLayers(); scheduleBake(10); markDirty(500);
  if (!silent) status(`Зеркальный слой «${M.name}» создан и обновлён. Если рука с другой стороны не совпала, проверь, что модель симметрична по X.`);
  return M;
}
// ---- загрузка готового атласа обратно: «как основа» (под слоями: слои красят поверх, дыры закрыты основой) или «как докраска» (поверх всех слоёв, как рисунок кистью)
async function importAtlasFile(file, as = 'base') {
  if (!baker) return;
  if (as === 'paint') {
    const hadPaint = !!S.paint, bm = await createImageBitmap(file), P2 = ensurePaint(), pd = { kind: 'paint' }, before = canvasUndoBefore(pd);
    const g = P2.canvas.getContext('2d'); g.clearRect(0, 0, 2048, 2048); g.drawImage(bm, 0, 0, 2048, 2048); P2.tex.needsUpdate = true; P2.dirty = true;
    canvasUndoAfter(pd, `Атлас как докраска: ${file.name}`, before, !hadPaint);
    scheduleBake(10); markDirty(300); status(`Атлас «${file.name}» загружен как докраска поверх слоёв (${bm.width}×${bm.height} → 2048). Стереть: режим «Стереть кисть» или Ctrl+Z.`);
    return;
  }
  const t = await setBaseFile(file, file.name);
  scheduleBake(10); markDirty(300); status(`Атлас «${file.name}» загружен как основа под слоями (${t.image.width}×${t.image.height}). Слои красят поверх неё.`);
}
async function setBaseFile(file, name) {
  const url = URL.createObjectURL(file);
  const t = await new Promise((res, rej) => new THREE.TextureLoader().load(url, res, undefined, () => rej(new Error('не открылась картинка'))));
  t.colorSpace = THREE.SRGBColorSpace; t.flipY = false; t.generateMipmaps = false; t.minFilter = THREE.LinearFilter;
  URL.revokeObjectURL(url); setBaseAtlas(t, name, file); return t;
}
async function clearBaseAtlas() {
  if (baker) setBaseAtlas(S.embeddedBase || null, S.embeddedBase ? 'Альбедо из GLB' : '');
  await idbDel('f/base_atlas.png'); scheduleBake(10); markDirty(300, true);
}
// ---- симметрия атласа: левая половина модели переносится на правую и наоборот по координате X (зеркало через плоскость симметрии модели).
// Для каждого текселя находится тексель на зеркальной точке поверхности (по 3D-позиции), поэтому работает через швы, острова и любые инструменты.
// Результат кладётся на слой докраски (отмена Ctrl+Z); исходные слои не меняются.
const SYM = { key: '', mirror: null, side: null };
function buildMirrorMap() {
  const N = 2048, bb = S.subject.bbox, cx = (bb.min[0] + bb.max[0]) / 2, key = `${S.subject.name}|${meshes.length}|${cx.toFixed(4)}|${meshes.map((m) => (m.visible ? 1 : 0)).join('')}`;
  if (SYM.key === key && SYM.mirror) return SYM;
  const pm = baker.renderPositionMap(N), tot = N * N, H = 1 << 22, mask = H - 1, head = new Int32Array(H).fill(-1), next = new Int32Array(tot).fill(-1), cell = 0.003;
  const hsh = (ix, iy, iz) => ((ix * 73856093) ^ (iy * 19349663) ^ (iz * 83492791)) & mask;
  for (let i = 0; i < tot; i++) { if (pm[i * 4 + 3] < 0.5) continue; const h = hsh(Math.floor(pm[i * 4] / cell), Math.floor(pm[i * 4 + 1] / cell), Math.floor(pm[i * 4 + 2] / cell)); next[i] = head[h]; head[h] = i; }
  const mirror = new Int32Array(tot).fill(-1), side = new Int8Array(tot), tol2 = 0.0045 * 0.0045;
  for (let i = 0; i < tot; i++) {
    if (pm[i * 4 + 3] < 0.5) continue;
    const x = pm[i * 4], y = pm[i * 4 + 1], z = pm[i * 4 + 2], mx = 2 * cx - x; side[i] = x > cx + 1e-4 ? 1 : x < cx - 1e-4 ? -1 : 0;
    const ix = Math.floor(mx / cell), iy = Math.floor(y / cell), iz = Math.floor(z / cell); let best = -1, bd = tol2;
    for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) for (let c = -1; c <= 1; c++) {
      for (let j = head[hsh(ix + a, iy + b, iz + c)]; j >= 0; j = next[j]) { const ex = pm[j * 4] - mx, ey = pm[j * 4 + 1] - y, ez = pm[j * 4 + 2] - z, d = ex * ex + ey * ey + ez * ez; if (d < bd) { bd = d; best = j; } }
    }
    mirror[i] = best;
  }
  SYM.key = key; SYM.mirror = mirror; SYM.side = side; return SYM;
}
function readAtlasState() {      // текущий итог (цвет) и маска дыр в 2048
  const prevHoles = S.holes, prevMode = S.viewMode, prevRes = baker.res, N = 2048;
  S.viewMode = 'result'; baker.setSize(N, baker.zres);
  S.holes = true; bakeNow(); const hm = baker.readPixels();
  S.holes = false; bakeNow(true); const col = new Uint8Array(baker.readPixels());
  S.holes = prevHoles; S.viewMode = prevMode; if (prevRes !== N) baker.setSize(prevRes, baker.zres);
  const hole = new Uint8Array(N * N); for (let i = 0; i < N * N; i++) hole[i] = hm[i * 4] > 250 && hm[i * 4 + 1] < 8 && hm[i * 4 + 2] > 250 ? 1 : 0;
  return { col, hole };
}
async function symmetrizeAtlas(mode = 'neg2pos') {
  status('Строю карту симметрии (первый раз около секунды)…'); await sleep(30);
  const M = buildMirrorMap(), st = readAtlasState(), N = 2048, tot = N * N, hadPaint = !!S.paint, P2 = ensurePaint();
  const pd = { kind: 'paint' }, before = canvasUndoBefore(pd);
  const g = P2.canvas.getContext('2d'), img = g.getImageData(0, 0, N, N), d = img.data, tgt = mode === 'neg2pos' ? 1 : -1;
  let n = 0, pairs = 0;
  const put = (i, j) => { d[i * 4] = st.col[j * 4]; d[i * 4 + 1] = st.col[j * 4 + 1]; d[i * 4 + 2] = st.col[j * 4 + 2]; d[i * 4 + 3] = 255; n++; };
  for (let i = 0; i < tot; i++) {
    const j = M.mirror[i]; if (j < 0 || M.side[i] === 0) continue; pairs++;
    if (mode === 'avg') {
      if (j < i) continue;      // пара обрабатывается один раз
      if (!st.hole[i] && !st.hole[j]) { for (let c = 0; c < 3; c++) { const v = (st.col[i * 4 + c] + st.col[j * 4 + c]) >> 1; d[i * 4 + c] = v; d[j * 4 + c] = v; } d[i * 4 + 3] = 255; d[j * 4 + 3] = 255; n += 2; }
      else if (st.hole[i] && !st.hole[j]) put(i, j); else if (st.hole[j] && !st.hole[i]) put(j, i);
    } else if (mode === 'holes') { if (st.hole[i] && !st.hole[j]) put(i, j); }
    else if (M.side[i] === tgt && !st.hole[j]) put(i, j);
  }
  g.putImageData(img, 0, 0); P2.img = null; P2.tex.needsUpdate = true; P2.dirty = true; scheduleBake(10); markDirty(500);
  if (n) canvasUndoAfter(pd, 'Симметрия атласа', before, !hadPaint);
  else if (!hadPaint) dropTarget(pd);
  const label = { neg2pos: 'левая сторона (X−) → правая (X+)', pos2neg: 'правая сторона (X+) → левая (X−)', avg: 'обе стороны усреднены', holes: 'дыры заполнены с другой стороны' }[mode];
  status(`Симметрия: ${label}. Перенесено текселей: ${n}, найдено зеркальных пар: ${pairs}. Результат на слое докраски, отмена Ctrl+Z.`);
  return { n, pairs };
}
function weakLayers(th = 0.9) { return S.layers.filter((L) => { const v = L.variants && L.variants[L.activeVariant ?? L.variants.length - 1]; return v && Number.isFinite(v.iou) && v.iou < th; }); }
function moveLayer(i, dir) {
  const j = i + dir; if (j < 0 || j >= S.layers.length) return;
  setLayerIndex(i, j);
}
// слой с места i на место j (0 = верх стопки), одним действием истории
function setLayerIndex(i, j, label = '') {
  if (i === j || i < 0 || j < 0 || i >= S.layers.length || j >= S.layers.length) return;
  const L = S.layers[i], before = S.layers.slice(), selBefore = S.sel;
  S.layers.splice(i, 1); S.layers.splice(j, 0, L);
  S.sel = j; S.multi = new Set([L.id]);
  const after = S.layers.slice(), selAfter = S.sel;
  const put = (arr, sel) => { S.layers = arr.slice(); S.sel = Math.min(sel, S.layers.length - 1); S.multi = new Set([S.layers[S.sel] ? S.layers[S.sel].id : -1]); renderLayers(); scheduleBake(10); markDirty(); };
  hist.push(label || `Слой «${L.name}» на место ${j + 1} в стопке`, () => put(before, selBefore), () => put(after, selAfter));
  renderLayers(); scheduleBake(10); markDirty();
}
function attachImage(L, file, name) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    new THREE.TextureLoader().load(url, (tex) => {
      tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = renderer.capabilities.getMaxAnisotropy();
      L.image = tex; L.imageName = name || file.name;
      L.aspectWarn = Math.abs(tex.image.width / tex.image.height - 1) > 0.01 ? `${tex.image.width}×${tex.image.height}` : '';
      resolve(L);
    }, undefined, () => reject(new Error('не открылась картинка ' + (name || file.name))));
  });
}
function loadImage(L, file) { return replacePicture(L, file, `Картинка слоя «${L.name}»: ${file.name}`); }
// новая картинка слоя одной записью истории; reset — что ещё меняется вместе с ней (положение в кадре)
async function replacePicture(L, file, label, reset = {}) {
  const read = () => ({ image: L.image, imageName: L.imageName, aspectWarn: L.aspectWarn, userBlob: L.userBlob, userFor: L.userFor, userSavedFor: L.userSavedFor, ...Object.fromEntries(Object.keys(reset).map((k) => [k, L[k]])) });
  const prev = read();
  await attachImage(L, file);
  Object.assign(L, reset, { userBlob: file, userFor: L.imageName, userSavedFor: null });
  const next = read(), put = (s) => { Object.assign(L, s); renderLayers(); syncAlignUI(); scheduleBake(10); markDirty(400); };
  hist.push(label, () => put(prev), () => put(next), { raster: true, bytes: () => (file.size || 0) + (prev.image && prev.image.image ? prev.image.image.width * prev.image.image.height * 4 : 0) });
  renderLayers(); syncAlignUI(); scheduleBake(10); markDirty(400);
}

// ---- папка проекта: выбирается один раз и запоминается (IndexedDB); без выбора папки браузером работает папка сервера
const isImg = (n) => /\.(png|jpe?g|webp)$/i.test(n);
const safeName = (s) => s.replace(/[^\wа-яА-ЯёЁ.-]+/g, '_');
const round = (x, k = 6) => +x.toFixed(k);
const folderOf = (L) => (L.folder || (L.folder = `${String(L.id).padStart(2, '0')}_${safeName(L.name)}`));
const P = { handle: null, name: '' };
const kvOpen = () => new Promise((res, rej) => { const r = indexedDB.open(scopedDb('fps'), 1); r.onupgradeneeded = () => r.result.createObjectStore('kv'); r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
const kvGet = async (k) => { try { const db = await kvOpen(); return await new Promise((res) => { const t = db.transaction('kv').objectStore('kv').get(k); t.onsuccess = () => res(t.result); t.onerror = () => res(null); }); } catch (_) { return null; } };
const kvSet = async (k, v) => { try { const db = await kvOpen(); await new Promise((res) => { const t = db.transaction('kv', 'readwrite').objectStore('kv').put(v, k); t.onsuccess = t.onerror = () => res(); }); } catch (_) {} };
function projLabel() { $('#projName').textContent = P.handle ? `«${P.name}»` : 'не выбрана'; }
async function restoreProjectHandle() {
  const h = await kvGet('projectDir');
  if (h && h.kind === 'directory') { P.handle = h; P.name = h.name; projLabel(); }
}
async function chooseProjectDir() {
  if (!window.showDirectoryPicker) { P.handle = null; projLabel(); status('Открой ZIP проекта или выбери папку в браузере с поддержкой доступа к файлам.'); return false; }
  try {
    P.handle = await window.showDirectoryPicker({ mode: 'readwrite', id: 'fps-project' });
    P.name = P.handle.name; await kvSet('projectDir', P.handle); projLabel(); return true;
  } catch (e) {
    if (e.name === 'AbortError') return false;
    P.handle = null; projLabel(); status('Не удалось открыть папку проекта. Можно продолжить в браузерной сессии и экспортировать ZIP.'); return false;
  }
}
async function ensureProjectDir() {
  if (P.handle) {
    let perm = 'denied';
    try { perm = await P.handle.queryPermission({ mode: 'readwrite' }); if (perm !== 'granted') perm = await P.handle.requestPermission({ mode: 'readwrite' }); } catch (_) {}
    if (perm === 'granted') return true;
    P.handle = null;
  }
  return chooseProjectDir();
}
async function readDirEntries(dir, prefix = '') {      // файлы корня и подпапок первого уровня: [{name:'01_x/gen.png', file}]
  const out = [];
  for await (const h of dir.values()) {
    if (h.kind === 'file') out.push({ name: prefix + h.name, file: await h.getFile() });
    else if (prefix === '') out.push(...await readDirEntries(h, prefix + h.name + '/'));
  }
  return out;
}
async function restoreLayers(meta, entries) {
  S.layers = [];
  if (meta.nextId) S.nextId = Math.max(S.nextId, meta.nextId);
  for (const t of meta.layers) {
    let thumb = 'data:image/gif;base64,R0lGODlhAQABAAAAACw=';
    const ce = entries.find((e) => e.name === (t.files && t.files.color));
    if (ce) { try { const bm = await createImageBitmap(ce.file), c = document.createElement('canvas'); c.width = c.height = 96; c.getContext('2d').drawImage(bm, 0, 0, 96, 96); thumb = c.toDataURL('image/jpeg', 0.7); } catch (_) {} }
    const z = t.zone ? { use: true, point: new THREE.Vector3(...t.zone.point), rIn: t.zone.rIn, rOut: t.zone.rOut, cyl: t.zone.cyl !== false } : { use: false, point: new THREE.Vector3(), rIn: 0.1, rOut: 0.2 };
    const id = t.id ?? S.nextId;
    S.nextId = Math.max(S.nextId, id + 1);
    S.layers.push({ id, folder: t.folder, files: t.files || {}, depthInfo: t.depth || null, name: t.name, m: t.matrix, ortho: t.ortho, scale: t.scale, fov: t.fov,
      target: new THREE.Vector3(...(t.target || [0, 0, 0])), dist: t.dist || 2, zone: z, image: null, imageName: '', maskCanvas: null, maskTex: null,
      opacity: t.opacity ?? 1, priority: t.priority ?? 1, angleLimit: t.angleLimit ?? 80, angleCore: t.angleCore ?? 35, enabled: t.enabled ?? true, thumb,
      paintoverAlpha: !!t.paintoverAlpha, wantImage: t.image || null, wantMask: t.maskFile || null, edgeFade: t.edgeFade ?? null, clip: t.clip || null, hidden: t.hidden || null,
      proj: t.proj || 'planar', cyl: t.cyl || null,
      alignX: t.alignX || 0, alignY: t.alignY || 0, alignRot: t.alignRot || 0, alignZoom: t.alignZoom || 1 });
  }
  S.sel = S.layers.length ? 0 : -1; S.multi = new Set();
}
async function importEntries(entries, only = null) {
  for (const e of entries) if (MIRROR_RE.test(e.name)) await idbPut('f/' + e.name, e.file);          // всё, что подхватили, попадает и в сессию браузера
  await idbPut('session', { t: Date.now() });      // entries: [{name:'папка/файл' или 'файл', file}]
  const jf = entries.find((e) => e.name === STATE_FILE) || entries.find((e) => e.name === 'layers.json');   // автосохранение главнее выгрузки
  let restored = false;
  if (jf && !only) {
    const meta = JSON.parse(await jf.file.text());
    if (meta.materialIndex != null) {
      if (!S.materialScoped || !S.materialMaps.has(meta.materialIndex)) throw new Error('Материал проекта недоступен в текущей модели.');
      if (meta.materialIndex !== S.activeMaterial && (S.layers.length || S.paint || S.baseBlob))
        throw new Error('Проект относится к другому материалу. Откройте его как отдельный ZIP или загрузите исходную модель заново.');
      selectMaterial(meta.materialIndex);
    } else if (S.materialScoped && (meta.layers?.length || meta.paintFile || meta.baseFile)) {
      if (S.layers.length || S.paint || S.baseBlob)
        throw new Error('В старом проекте нет номера материала. Откройте его в новой сессии.');
      setBaseAtlas(null);
      S.activeMaterial = S.embeddedBase = null;
      S.materialScoped = false;
      syncMaterialSelector();
      applyParts(true);
    }
    if (meta.parts && S.parts.length) { S.parts.forEach((p) => { const s = meta.parts[p.key]; if (s) { p.show = s.show !== false; p.bake = s.bake !== false; } }); applyParts(true); }
    if (meta.subject && meta.subject.type && meta.subject.type !== S.subject.type) S.subject.type = meta.subject.type;
    if (Array.isArray(meta.pois)) S.pois = meta.pois.map((p) => ({ ...p, user: true }));
    if (Array.isArray(meta.poiHidden)) S.poiHidden = meta.poiHidden;
    if (typeof meta.poiPreset === 'string') S.poiPreset = meta.poiPreset;
    if (typeof meta.poiMode === 'string') S.poiMode = meta.poiMode;
    if (meta.subject || meta.pois) { if (meshes.length) computeSubject(); renderPOIs(); }
    if (typeof meta.protect === 'boolean') { S.protect = meta.protect; $('#protect').checked = S.protect; }
    if (meta.blend === 'stack' || meta.blend === 'average') S.blend = meta.blend;
    if (meta.stack && typeof meta.stack === 'object') { const { delta: _old, ...st } = meta.stack; Object.assign(S.stack, st); }      // «главенство» из старых сессий не восстанавливаем: правило стопки теперь одно
    if (typeof meta.ownerView === 'boolean') S.ownerView = meta.ownerView;
    if (typeof meta.paintOn === 'boolean') S.paintOn = meta.paintOn;
    syncBlendUI();
    if (typeof meta.harmonize === 'boolean') { S.harmonize = meta.harmonize; $('#harmonize').checked = S.harmonize; }
    if (meta.brushColor) { S.brush.color = meta.brushColor; $('#bColor').value = meta.brushColor; }
    const be = meta.baseFile && baker && !S.baseBlob && entries.find((x) => x.name === meta.baseFile);
    if (be) { try { await importAtlasFile(new File([be.file], meta.baseName || 'base_atlas.png', { type: 'image/png' }), 'base'); S.baseSaved = true; } catch (_) {} }
    const pe = meta.paintFile && !S.paint && entries.find((x) => x.name === meta.paintFile);
    if (pe) { try { const bm = await createImageBitmap(pe.file), P2 = ensurePaint(); P2.canvas.getContext('2d').drawImage(bm, 0, 0, 2048, 2048); P2.tex.needsUpdate = true; P2.saved = true; scheduleBake(10); } catch (_) {} }
    if (validProjectCamera(meta.camera)) {
      setFocal(meta.camera.focal);
      camera.position.fromArray(meta.camera.position);
      controls.target.fromArray(meta.camera.target);
      controls.update();
    }
    const same = S.layers.length === meta.layers.length && meta.layers.every((m, i) => S.layers[i].name === m.name);
    if (!same) { await restoreLayers(meta, entries); restored = true; }
    if (Number.isInteger(meta.selection?.sel) && Array.isArray(meta.selection.multi)) putSelection(meta.selection);
  }
  if (!S.layers.length && S.paint && !only) { bakeNow(); return {ok: 0, restored}; }
  if (!S.layers.length) { status('В папке нет layers.json и в окне нет слоёв. Сначала сохраните ракурсы и экспортируйте их.'); return null; }
  let ok = 0; const missing = [], warn = [], took = [];
  for (const L of (only ? [only] : S.layers)) {
    const f = folderOf(L);
    if (captureKit && !L.variants?.length) await captureKit.restoreVariants(L, entries, f);
    const want = L.wantImage && entries.find((x) => x.name === `${f}/${L.wantImage}`);          // та картинка, что была выбрана на слое
    const e = want || pickImage(entries, L);
    if (restored && L.wantMask) {
      const me = entries.find((x) => x.name === L.wantMask);
      if (me) { try { const bm = await createImageBitmap(me.file); ensureMask(L); const g = L.maskCanvas.getContext('2d'); g.clearRect(0, 0, 2048, 2048); g.drawImage(bm, 0, 0, 2048, 2048); L.maskTex.needsUpdate = true; L.maskSaved = true; } catch (_) {} }
    }
    if (!e) { missing.push(L.name); continue; }
    await attachImage(L, e.file, e.name); ok++; took.push(L.name);
    if (e.name.startsWith(f + '/')) { L.diskImage = e.name.slice(f.length + 1); L.diskImageFor = L.imageName; }
    const vi = (L.variants || []).findIndex((v) => v.name === L.diskImage);
    if (vi >= 0) { L.activeVariant = vi; L.imageName = L.variants[vi].name; L.genThumb = L.variants[vi].thumb; }
    L.wantImage = null;
    if (L.aspectWarn) warn.push(`${L.name} ${L.aspectWarn}`);
  }
  AS.ready = true; AS.last = '';
  renderLayers(); scheduleBake(10); markDirty(400);
  status(`Подхвачено: ${ok}${only ? '' : ' из ' + S.layers.length}${restored ? ' (слои восстановлены из layers.json)' : ''}.` +
    (missing.length ? ` Нет картинки у: ${missing.join(', ')} (они остались как были).` : '') + (warn.length ? ` Не квадрат (растянется): ${warn.join(', ')}.` : ''));
  return { ok, took, missing, warn };
}
async function importProject(only = null) {
  if (!(await ensureProjectDir())) return null;
  if (!P.handle) { status('Открой ZIP проекта или выбери папку проекта.'); return null; }
  const entries = await readDirEntries(P.handle);
  if (!entries.length) { AS.ready = true; status('В папке проекта нет файлов. Сначала нажмите «Выгрузить».'); if (AS.pending) { AS.pending = false; markDirty(300); } return null; }
  const r = await importEntries(entries, only);
  AS.ready = true;
  if (AS.pending) { AS.pending = false; markDirty(300); }
  return r;
}

function ensureMask(L) {
  if (L.maskCanvas) return;
  const c = document.createElement('canvas'); c.width = c.height = 2048;
  const g = c.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, 2048, 2048);
  const t = new THREE.CanvasTexture(c);
  t.flipY = false; t.colorSpace = THREE.NoColorSpace; t.generateMipmaps = false; t.minFilter = THREE.LinearFilter;
  L.maskCanvas = c; L.maskTex = t;
}
function clearMask(L) {
  const prev = { c: L.maskCanvas, t: L.maskTex, saved: L.maskSaved, dirty: L.maskDirty };
  if (!prev.c) return;
  const put = (s) => { L.maskCanvas = s.c; L.maskTex = s.t; L.maskSaved = s.saved; L.maskDirty = s.dirty; scheduleBake(10); renderLayers(); };
  const none = { c: null, t: null, saved: false, dirty: false };
  hist.push(`Маска слоя очищена: ${L.name}`, () => put(prev), () => put(none), { raster: true, bytes: () => prev.c.width * prev.c.height * 4 });
  put(none);
}
function removeLayer(i) {
  const L = S.layers[i]; if (!L) return;
  const before = selectionState();
  const at = detachLayer(L);
  const after = selectionState();
  hist.push(`Слой удалён: ${L.name}`, () => { insertLayer(L, at); putSelection(before); }, () => { detachLayer(L); putSelection(after); }, { raster: true, bytes: () => layerBytes(L) });
  if (!S.layers.length && AS.ready) { AS.last = ''; writeFile(STATE_FILE, new Blob([JSON.stringify({ app: 'BuildBible Projection', kind: 'autosave', nextId: S.nextId, layers: [] })], { type: 'application/json' })).catch(() => {}); } }
function viewThrough(L) {
  const m = new THREE.Matrix4().fromArray(L.m), p = new THREE.Vector3(), q = new THREE.Quaternion(), s = new THREE.Vector3();
  m.decompose(p, q, s);
  const dist = L.dist || 2;
  camera.fov = L.ortho ? THREE.MathUtils.radToDeg(2 * Math.atan(L.scale / (2 * dist))) : L.fov;
  camera.updateProjectionMatrix();
  camera.position.copy(p); camera.quaternion.copy(q);
  const fwd = new THREE.Vector3(0, 0, -1).applyQuaternion(q);
  controls.target.copy(p).addScaledVector(fwd, dist);
  controls.update();
  S.through = L; $('#frame').classList.add('through'); layoutFrame();
}
function leaveThrough() {
  if (S.alignMode) setAlignMode(false);
  if (S.through) { S.through = null; camera.fov = fovFromFocal(S.focal); camera.updateProjectionMatrix(); }
  $('#frame').classList.remove('through');
}
function layoutFrame() {
  const r = canvas.getBoundingClientRect(), s = Math.min(r.width, r.height), f = $('#frame').style;
  f.width = f.height = s + 'px'; f.left = (r.width - s) / 2 + 'px'; f.top = (r.height - s) / 2 + 'px';
}
// рамка будущего кадра: квадрат со стороной = высота окна; подпись с размером кадра у точки взгляда
let lastLabel = '';
function updateFrameLabel() {
  const dist = camera.position.distanceTo(controls.target);
  const h = 2 * dist * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2);
  const a = viewAngles(), foc = S.focal === ORTHO_F ? 'орто' : S.focal + ' мм';
  const txt = S.through ? `слой «${S.through.name}» · кадр ${h.toFixed(2)} м` : `снимется: кадр ${h.toFixed(2)} м · слой ${S.orthoLayers ? 'орто' : 'перспектива'} · окно ${foc} · азимут ${a.az}° высота ${a.el}°`;
  if (txt !== lastLabel) { $('#frameLabel').textContent = txt; lastLabel = txt; $('#leave').style.display = S.through || S.alignMode ? '' : 'none'; }
}
// эталон: рендер вида слоя с текущим атласом, плоский свет, нейтральный фон
function renderLayerColor(L, N, texture = null) {     // плоский свет; байты RGBA, строка 0 = низ
  if (!texture) realPaint();
  if (L.proj === 'cyl' && L.cyl) {
    if (texture) throw new Error('Снимок отдельной карты требует обычной камеры.');
    return baker.renderCyl(L, 'color', N);
  }
  const rt = new THREE.WebGLRenderTarget(N, N, { type: THREE.UnsignedByteType, format: THREE.RGBAFormat });
  rt.texture.colorSpace = THREE.SRGBColorSpace;
  const cam = baker._layerCamera(L);
  const old = modelScene.overrideMaterial, bg = modelScene.background;
  const mat = new THREE.MeshBasicMaterial({ map: texture || baker.displayRT.texture, side: THREE.DoubleSide });
  modelScene.overrideMaterial = mat;
  modelScene.background = new THREE.Color(0.5, 0.5, 0.5);
  withLayerView(L, () => { renderer.clippingPlanes = clipPlanes(L.clip); renderer.setRenderTarget(rt); renderer.render(modelScene, cam); renderer.setRenderTarget(null); renderer.clippingPlanes = []; });
  modelScene.overrideMaterial = old; modelScene.background = bg;
  const buf = new Uint8Array(N * N * 4);
  renderer.readRenderTargetPixels(rt, 0, 0, N, N, buf);
  rt.dispose(); mat.dispose();
  return buf;
}
function renderLayerShaded(L, N, clay = false) {     // освещённый кадр: «глина» с объёмом + текущий атлас; ключевой свет сверху-слева от камеры слоя
  if (!clay) realPaint();
  if (L.proj === 'cyl' && L.cyl) return baker.renderCyl(L, 'shaded', N);
  const rt = new THREE.WebGLRenderTarget(N, N, { type: THREE.UnsignedByteType, format: THREE.RGBAFormat });
  rt.texture.colorSpace = THREE.SRGBColorSpace;
  const cam = baker._layerCamera(L), m = cam.matrixWorld;
  const right = new THREE.Vector3().setFromMatrixColumn(m, 0), up = new THREE.Vector3().setFromMatrixColumn(m, 1), back = new THREE.Vector3().setFromMatrixColumn(m, 2);
  const tgt = cam.position.clone().addScaledVector(back, -(L.dist || 2));
  const key = new THREE.DirectionalLight(0xffffff, 2.6);
  key.position.copy(tgt).addScaledVector(right, -0.7).addScaledVector(up, 1.0).addScaledVector(back, 1.2);
  key.target.position.copy(tgt);
  const fill = new THREE.DirectionalLight(0xbfd0ff, 0.7);
  fill.position.copy(tgt).addScaledVector(right, 1.0).addScaledVector(up, -0.2).addScaledVector(back, 0.8);
  fill.target.position.copy(tgt);
  modelScene.add(key, key.target, fill, fill.target);
  head.visible = false;
  const old = modelScene.overrideMaterial, bg = modelScene.background;
  const mat = new THREE.MeshStandardMaterial({ map: clay ? null : baker.displayRT.texture, color: clay ? 0xb4b4b4 : 0xffffff, roughness: 0.85, metalness: 0, side: THREE.DoubleSide });
  modelScene.overrideMaterial = mat; modelScene.background = new THREE.Color(0.5, 0.5, 0.5);
  withLayerView(L, () => { renderer.clippingPlanes = clipPlanes(L.clip); renderer.setRenderTarget(rt); renderer.render(modelScene, cam); renderer.setRenderTarget(null); renderer.clippingPlanes = []; });
  modelScene.overrideMaterial = old; modelScene.background = bg; head.visible = true;
  modelScene.remove(key, key.target, fill, fill.target);
  const buf = new Uint8Array(N * N * 4);
  renderer.readRenderTargetPixels(rt, 0, 0, N, N, buf);
  rt.dispose(); mat.dispose(); key.dispose(); fill.dispose();
  return buf;
}
function renderLayerNormal(L, N) {     // нормали в пространстве камеры: R вправо, G вверх, B на зрителя; фон (128,128,255)
  if (L.proj === 'cyl' && L.cyl) return baker.renderCyl(L, 'normal', N);
  const rt = new THREE.WebGLRenderTarget(N, N, { type: THREE.UnsignedByteType, format: THREE.RGBAFormat });   // без sRGB: байты = значения
  const cam = baker._layerCamera(L);
  const old = modelScene.overrideMaterial, bg = modelScene.background;
  const mat = new THREE.MeshNormalMaterial({ side: THREE.DoubleSide });
  modelScene.overrideMaterial = mat; modelScene.background = new THREE.Color(0.5, 0.5, 1.0);
  withLayerView(L, () => { renderer.clippingPlanes = clipPlanes(L.clip); renderer.setRenderTarget(rt); renderer.render(modelScene, cam); renderer.setRenderTarget(null); renderer.clippingPlanes = []; });
  modelScene.overrideMaterial = old; modelScene.background = bg;
  const buf = new Uint8Array(N * N * 4);
  renderer.readRenderTargetPixels(rt, 0, 0, N, N, buf);
  rt.dispose(); mat.dispose();
  return buf;
}
async function exportReference(L) { await savePNG(renderLayerShaded(L, 2048), 2048, `ref_${L.name}.png`, true); }
// живой силуэт модели для карты редактора точек: орто-камера с направления dir, белый на чёрном; buf снизу вверх, cam для проекции маркеров
function renderMapView(dir, N) {
  const bb = S.subject.bbox; if (!bb) return null;
  const min = new THREE.Vector3(...bb.min), max = new THREE.Vector3(...bb.max), center = min.clone().add(max).multiplyScalar(0.5), size = max.clone().sub(min);
  const d = new THREE.Vector3(...dir).normalize();
  const up = Math.abs(d.y) > 0.95 ? new THREE.Vector3(0, 0, d.y > 0 ? -1 : 1) : new THREE.Vector3(0, 1, 0);
  const half = Math.max(size.x, size.y, size.z) * 0.62;
  const cam = new THREE.OrthographicCamera(-half, half, half, -half, 0.01, 10000);
  cam.position.copy(center).addScaledVector(d, Math.max(2, size.length() * 2)); cam.up.copy(up); cam.lookAt(center); cam.updateProjectionMatrix(); cam.updateMatrixWorld(true);
  const rt = new THREE.WebGLRenderTarget(N, N, { type: THREE.UnsignedByteType, format: THREE.RGBAFormat });
  const old = modelScene.overrideMaterial, bg = modelScene.background, headWas = head.visible;
  modelScene.overrideMaterial = new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide }); modelScene.background = new THREE.Color(0, 0, 0); head.visible = false;
  renderer.setRenderTarget(rt); renderer.render(modelScene, cam); renderer.setRenderTarget(null);
  const mat = modelScene.overrideMaterial; modelScene.overrideMaterial = old; modelScene.background = bg; head.visible = headWas;
  const buf = new Uint8Array(N * N * 4); renderer.readRenderTargetPixels(rt, 0, 0, N, N, buf);
  rt.dispose(); mat.dispose();
  return { buf, cam, center, half };
}

// ---- «Комплект для чата»: один ZIP на слой (или по папке на каждый выбранный слой): глина, нормали, глубина, [прошлый вариант], [референс персонажа],
// маска силуэта, prompt.txt и README. Тот же набор кладётся в папку слоя (kit/), чтобы можно было взять файлы оттуда.
function makeZip(entries) {      // без сжатия (PNG и так сжаты); entries: [{name, data: Uint8Array}]
  const enc = new TextEncoder(), parts = [], central = []; let off = 0;
  for (const e of entries) {
    const nm = enc.encode(e.name), crc = crc32(e.data), sz = e.data.length;
    const h = new DataView(new ArrayBuffer(30)); h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true); h.setUint16(6, 0x0800, true); h.setUint16(8, 0, true);
    h.setUint16(10, 0, true); h.setUint16(12, 0x21, true); h.setUint32(14, crc, true); h.setUint32(18, sz, true); h.setUint32(22, sz, true); h.setUint16(26, nm.length, true); h.setUint16(28, 0, true);
    parts.push(new Uint8Array(h.buffer), nm, e.data);
    const c = new DataView(new ArrayBuffer(46)); c.setUint32(0, 0x02014b50, true); c.setUint16(4, 20, true); c.setUint16(6, 20, true); c.setUint16(8, 0x0800, true); c.setUint16(10, 0, true);
    c.setUint16(12, 0, true); c.setUint16(14, 0x21, true); c.setUint32(16, crc, true); c.setUint32(20, sz, true); c.setUint32(24, sz, true); c.setUint16(28, nm.length, true); c.setUint32(42, off, true);
    central.push(new Uint8Array(c.buffer), nm); off += 30 + nm.length + sz;
  }
  const cdSize = central.reduce((a, b) => a + b.length, 0), end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true); end.setUint16(8, entries.length, true); end.setUint16(10, entries.length, true); end.setUint32(12, cdSize, true); end.setUint32(16, off, true);
  return new Blob([...parts, ...central, new Uint8Array(end.buffer)], { type: 'application/zip' });
}
function readStoredProjectZip(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const end = bytes.length - 22, invalid = () => new Error('Не удалось прочитать ZIP проекта Projection Studio.');
  if (end < 0 || view.getUint32(end, true) !== 0x06054b50) throw invalid();
  const central = view.getUint32(end + 16, true), count = view.getUint16(end + 10, true);
  if (!count || count > 1024 || central + view.getUint32(end + 12, true) !== end) throw invalid();
  const entries = new Map(), decode = new TextDecoder('utf-8', { fatal: true });
  let offset = 0;
  while (offset < central) {
    if (offset + 30 > central || view.getUint32(offset, true) !== 0x04034b50 ||
        view.getUint16(offset + 6, true) !== 0x0800 || view.getUint16(offset + 8, true) !== 0) throw invalid();
    const size = view.getUint32(offset + 18, true), crc = view.getUint32(offset + 14, true);
    const nameStart = offset + 30, nameEnd = nameStart + view.getUint16(offset + 26, true);
    const dataStart = nameEnd + view.getUint16(offset + 28, true), dataEnd = dataStart + size;
    if (dataEnd > central || size !== view.getUint32(offset + 22, true)) throw invalid();
    const name = decode.decode(bytes.subarray(nameStart, nameEnd));
    if (name.includes('\\') || name.includes(':') ||
        name.split('/').some(part => !part || part === '.' || part === '..') || entries.has(name)) throw invalid();
    const data = bytes.subarray(dataStart, dataEnd);
    if (crc32(data) !== crc) throw new Error('Повреждён файл проекта: ' + name);
    entries.set(name, data);
    if (entries.size > count) throw invalid();
    offset = dataEnd;
  }
  if (entries.size !== count) throw invalid();
  return entries;
}

function validProjectCamera(view) {
  const vec = value => Array.isArray(value) && value.length === 3 && value.every(Number.isFinite);
  return !!view && vec(view.position) && vec(view.target) && Number.isFinite(view.focal) && view.focal > 0;
}

function sourceUvMatches() {
  return S.sourceUv && S.sourceUv.length === meshes.length && S.sourceUv.every((source, i) => {
    const uv = meshes[i].geometry.attributes.uv?.array;
    return source ? !!uv && source.length === uv.length && source.every((value, index) => value === uv[index]) : !uv;
  });
}

async function exportPortableProject() {
  if (SANDBOX || !S.subject.fromFile || !sourceUvMatches())
    throw new Error('Для ZIP проекта нужен исходный GLB с текущей раскладкой UV.');
  if (AS.busy || materialProject?.busy) throw new Error('Дождитесь автосохранения и повторите экспорт.');
  const revision = S.rev;
  await autosave();
  if (AS.dirty || AS.err || S.rev !== revision) throw new Error('Состояние изменилось при сохранении. Повторите экспорт.');
  const source = await idbGet('model');
  if (!source?.buffer || source.name !== S.subject.name || !/\.glb$/i.test(source.name))
    throw new Error('Исходный GLB не найден в текущей сессии.');
  const meta = stateMeta();
  const enc = new TextEncoder();
  const entries = [
    {name:'project.json', data:enc.encode(JSON.stringify({format:'Projection Studio', version:1, model:source.name}))},
    {name:'source.glb', data:new Uint8Array(source.buffer)},
    {name:STATE_FILE, data:enc.encode(JSON.stringify(meta))},
  ];
  if (materialProject) entries.push(...await materialProject.bundle());
  for (const entry of await idbEntries()) {
    if (entry.name === STATE_FILE || (!entry.name.includes('/') && ![meta.paintFile, meta.baseFile].includes(entry.name))) continue;
    entries.push({name:entry.name, data:new Uint8Array(await entry.file.arrayBuffer())});
  }
  if (S.rev !== revision) throw new Error('Проект изменился во время выгрузки. Повторите экспорт.');
  if (entries.length > 1024 || entries.reduce((sum, entry) => sum + entry.data.byteLength, 0) > 511 * 1024 ** 2)
    throw new Error('ZIP проекта превышает предел 512 МБ или 1024 файлов.');
  const url = URL.createObjectURL(makeZip(entries));
  const link = document.createElement('a');
  link.href = url; link.download = source.name.replace(/\.glb$/i, '-project.zip');
  document.body.appendChild(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
  document.documentElement.dataset.unsaved = 'false';
  status('ZIP проекта сохранён.');
}

async function importPortableProject(file) {
  if (SANDBOX || AS.busy || materialProject?.busy) throw new Error('Импорт доступен в обычном окне после завершения сохранения.');
  if (file.size > 512 * 1024 ** 2) throw new Error('ZIP проекта превышает 512 МБ.');
  const entries = readStoredProjectZip(new Uint8Array(await file.arrayBuffer()));
  const decode = new TextDecoder('utf-8', { fatal: true });
  const read = name => JSON.parse(decode.decode(entries.get(name)));
  const manifest = read('project.json'), meta = read(STATE_FILE), source = entries.get('source.glb');
  if (manifest?.format !== 'Projection Studio' || manifest.version !== 1 ||
      typeof manifest.model !== 'string' || !/^[^\\/:]+\.glb$/i.test(manifest.model) ||
      !source || source.length < 20 || !Array.isArray(meta?.layers) || !validProjectCamera(meta.camera))
    throw new Error('Неподдерживаемый пакет проекта.');
  const required = [meta.baseFile, meta.paintFile, ...meta.layers.flatMap(layer => [
    layer.image && `${layer.folder}/${layer.image}`, layer.maskFile,
  ])].filter(Boolean);
  if (required.some(name => !entries.has(name) || !MIRROR_RE.test(name))) throw new Error('В ZIP отсутствуют данные слоя.');
  const materialLayers = await readMaterialProject(source, entries);
  const items = [...entries].filter(([name]) => MIRROR_RE.test(name)).map(([name,data]) =>
    ({name, file:new File([data], name.split('/').pop())}));
  if (meshes.length && !confirm('Открыть проект из ZIP и заменить текущую сессию?')) return;
  const loaded = await loadModelFile(new File([source], manifest.model, {type:'model/gltf-binary'}), {replacementConfirmed:true});
  if (!loaded) return;
  await importEntries(items);
  if (materialLayers.length) await materialProject.restore(materialLayers, {save:true, verified:true});
  AS.ready = true;
  if (meta.paintFile && !S.paint?.saved) throw new Error('Не удалось восстановить слой кисти.');
  if (meta.baseFile && !S.baseBlob) throw new Error('Не удалось восстановить внешнюю основу.');
  bakeNow();
  document.documentElement.dataset.unsaved = 'false';
  status('Проект открыт из ZIP.');
}

async function exportKit(all = false) {
  const list = all ? exportList() : [S.layers[S.sel]].filter(Boolean);
  if (!list.length) { status('Нет слоёв. Выберите слой или сохраните ракурс.'); return null; }
  const entries = [], enc = new TextEncoder(); let n = 0, lastPrompt = '';
  for (const L of list) {
    status(`Собираю комплект ${++n}/${list.length}: «${L.name}»…`); await sleep(15);
    const kit = await captureKit.makeKit(L), dir = list.length > 1 ? safeName(L.name) + '/' : '';
    if (!kit) { status(`Комплект «${L.name}» пропущен: маска пуста`); continue; }
    for (const f of kit.files) entries.push({ name: dir + f.name, data: new Uint8Array(await f.blob.arrayBuffer()) });
    entries.push({ name: dir + 'prompt.txt', data: enc.encode(kit.prompt + '\n') });
    entries.push({ name: dir + 'README.txt', data: enc.encode(kit.readme) });
    lastPrompt = kit.prompt;
    try { for (const f of kit.files) await writeFile(`${folderOf(L)}/kit/${f.name}`, f.blob); await writeFile(`${folderOf(L)}/kit/prompt.txt`, new Blob([kit.prompt + '\n'], { type: 'text/plain;charset=utf-8' })); } catch (_) {}
  }
  if (!entries.length) return null;
  const name = list.length > 1 ? `kit_${list.length}_слоёв.zip` : `kit_${safeName(list[0].name)}.zip`, blob = makeZip(entries);
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove();
  try { await navigator.clipboard.writeText(lastPrompt); } catch (_) {}
  status(`Комплект «${name}» скачан (${entries.length} файлов), промпт скопирован в буфер. Файлы также лежат в папке слоя, в подпапке kit/.`);
  appToast(`Комплект скачан: ${name}. Промпт скопирован в буфер обмена. Перетащите изображения в чат по номерам и вставьте текст.`, 'ok', 9000);
  return { name, files: entries.length };
}

// ---- совмещение картинки слоя с моделью. Нейросеть работает на сетке латента (8-16 пикселей), поэтому результат бывает сдвинут/чуть смещён
// относительно контуров модели на несколько пикселей; здесь это правится вручную (сдвиг, поворот, масштаб слоя) или автоматически:
// ищем сдвиг/поворот/масштаб, при которых контуры картинки лучше всего ложатся на контуры нормалей модели (корреляция карт градиентов).
function alignLabel(L) { return `сдвиг ${((L.alignX || 0) * 1024).toFixed(1)} / ${((L.alignY || 0) * 1024).toFixed(1)} px, поворот ${(L.alignRot || 0).toFixed(2)}°, масштаб ${(((L.alignZoom || 1) - 1) * 100).toFixed(2)}%`; }
function gradMagGray(px, N) {
  const g = new Float32Array(N * N), o = new Float32Array(N * N);
  for (let i = 0; i < N * N; i++) g[i] = 0.299 * px[i * 4] + 0.587 * px[i * 4 + 1] + 0.114 * px[i * 4 + 2];
  for (let y = 1; y < N - 1; y++) for (let x = 1; x < N - 1; x++) { const i = y * N + x, gx = g[i + 1] - g[i - 1], gy = g[i + N] - g[i - N]; o[i] = Math.sqrt(gx * gx + gy * gy); }
  return o;
}
function nccMasked(a, b, mask, N) {
  let sa = 0, sb = 0, n = 0;
  for (let i = 0; i < N * N; i++) if (mask[i]) { sa += a[i]; sb += b[i]; n++; }
  if (n < 100) return 0;
  const ma = sa / n, mb = sb / n; let saa = 0, sbb = 0, sab = 0;
  for (let i = 0; i < N * N; i++) if (mask[i]) { const da = a[i] - ma, db = b[i] - mb; saa += da * da; sbb += db * db; sab += da * db; }
  return sab / Math.sqrt(saa * sbb + 1e-9);
}
function autoAlignLayer(L) {
  if (!L.image) return null;
  const N = 256, nb = renderLayerNormal(L, N), D = depthMaps(L, N);
  const ref = new Uint8ClampedArray(N * N * 4);       // нормали в порядке строк «сверху вниз»
  for (let y = 0; y < N; y++) ref.set(nb.subarray((N - 1 - y) * N * 4, (N - y) * N * 4), y * N * 4);
  const gRef = gradMagGray(ref, N), mask = new Uint8Array(N * N);
  for (let i = 0; i < N * N; i++) mask[i] = D.g16[i] > 0 ? 1 : 0;
  // область для оценки: модель и узкая кайма вокруг
  const m2 = new Uint8Array(N * N);
  for (let y = 2; y < N - 2; y++) for (let x = 2; x < N - 2; x++) { let s = 0; for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) s |= mask[(y + dy) * N + x + dx]; m2[y * N + x] = s; }
  const c = document.createElement('canvas'); c.width = c.height = N; const g = c.getContext('2d', { willReadFrequently: true });
  const score = (dx, dy, rot, z) => {
    g.setTransform(1, 0, 0, 1, 0, 0); g.fillStyle = '#808080'; g.fillRect(0, 0, N, N);
    g.translate(N / 2 + dx * N, N / 2 - dy * N); g.rotate(-rot * Math.PI / 180); g.scale(z, z); g.translate(-N / 2, -N / 2);
    g.drawImage(L.image.image, 0, 0, N, N);
    return nccMasked(gradMagGray(g.getImageData(0, 0, N, N).data, N), gRef, m2, N);
  };
  const base = score(0, 0, 0, 1);
  let best = { dx: 0, dy: 0, rot: 0, z: 1, s: base };
  const px1 = 1 / N;
  for (let sy = -10; sy <= 10; sy++) for (let sx = -10; sx <= 10; sx++) {        // грубый перебор сдвигов до ±8% кадра
    const s = score(sx * 2 * px1, sy * 2 * px1, 0, 1); if (s > best.s) best = { dx: sx * 2 * px1, dy: sy * 2 * px1, rot: 0, z: 1, s };
  }
  const descend = () => {
    let steps = { dx: 1.5 * px1, dy: 1.5 * px1, rot: 0.5, z: 0.004 };
    for (let pass = 0; pass < 6; pass++) {                                           // покоординатный спуск с уменьшающимся шагом
      for (const k of ['dx', 'dy', 'rot', 'z']) for (const sg of [-1, 1]) {
        const t = { ...best }; t[k] += sg * steps[k];
        if (Math.abs(t.rot) > 5 || t.z < 0.94 || t.z > 1.06 || Math.abs(t.dx) > 0.12 || Math.abs(t.dy) > 0.12) continue;
        const s = score(t.dx, t.dy, t.rot, t.z); if (s > best.s) best = { ...t, s };
      }
      steps = { dx: steps.dx / 2, dy: steps.dy / 2, rot: steps.rot / 2, z: steps.z / 2 };
    }
  };
  descend();
  if (best.s < 0.62) {          // чистого сдвига мало: пробуем стартовать с разных поворотов и масштабов (редкий случай, дольше)
    for (const rot of [-3, -1.5, 0, 1.5, 3]) for (const z of [0.97, 0.985, 1, 1.015, 1.03]) for (let sy = -4; sy <= 4; sy++) for (let sx = -4; sx <= 4; sx++) {
      const dx = best.dx + sx * 4 * px1, dy = best.dy + sy * 4 * px1; if (Math.abs(dx) > 0.12 || Math.abs(dy) > 0.12) continue;
      const s = score(dx, dy, rot, z); if (s > best.s) best = { dx, dy, rot, z, s };
    }
    descend();
  }
  const gain = best.s - base;
  const res = { base: +base.toFixed(3), best: +best.s.toFixed(3), gain: +gain.toFixed(3), dxPx: +(best.dx * 1024).toFixed(1), dyPx: +(best.dy * 1024).toFixed(1), rot: +best.rot.toFixed(2), zoom: +best.z.toFixed(4), applied: false };
  if (gain >= 0.015) { L.alignX = best.dx; L.alignY = best.dy; L.alignRot = best.rot; L.alignZoom = best.z; res.applied = true; }
  else if (L.alignX || L.alignY || L.alignRot || (L.alignZoom && L.alignZoom !== 1)) { L.alignX = L.alignY = L.alignRot = 0; L.alignZoom = 1; res.applied = true; res.reset = true; }   // сбитое вручную возвращается в ноль: картинка и так ложится ровно
  return res;
}
async function autoAlignAll(onlySelected = false) {
  const list = onlySelected ? [S.layers[S.sel]].filter(Boolean) : S.layers.filter((l) => l.enabled && l.image);
  const out = []; let n = 0;
  for (const L of list) {
    n++; status(`Совмещаю ${n}/${list.length}: «${L.name}»…`); await sleep(15);
    const r = autoAlignLayer(L); if (r) out.push({ name: L.name, ...r });
  }
  renderLayers(); scheduleBake(10); markDirty();
  const ap = out.filter((x) => x.applied);
  status(`Совмещение: подправлено ${ap.length} из ${out.length} слоёв` + (ap[0] ? `, например «${ap[0].name}»: сдвиг ${ap[0].dxPx}/${ap[0].dyPx} px, поворот ${ap[0].rot}°, масштаб ${((ap[0].zoom - 1) * 100).toFixed(2)}%` : ''));
  return out;
}
function nudgeAlign(L, dx = 0, dy = 0, drot = 0, dzoom = 0) {
  if (!L) return;
  L.alignX = (L.alignX || 0) + dx; L.alignY = (L.alignY || 0) + dy; L.alignRot = (L.alignRot || 0) + drot; L.alignZoom = (L.alignZoom || 1) + dzoom;
  syncAlignUI(); scheduleBake(40); markDirty(1200); status('Совмещение слоя «' + L.name + '»: ' + alignLabel(L));
}
// ---- сопоставление в реальном времени: камера слоя, глиняная модель, поверх неё картинка слоя (полупрозрачная, сдвигается мгновенно)
// и красные контуры модели (по нормалям). Двигаешь ползунки, стрелки или Alt+стрелки и сразу видишь, ложатся ли брови и губы на контуры.
let edgeFor = null;
function drawEdges(L) {
  const N = 512, nb = renderLayerNormal(L, N), ref = new Uint8ClampedArray(N * N * 4);
  for (let y = 0; y < N; y++) ref.set(nb.subarray((N - 1 - y) * N * 4, (N - y) * N * 4), y * N * 4);
  const gm = gradMagGray(ref, N), c = $('#alEdge'), g = c.getContext('2d'); c.width = c.height = N;
  const im = g.createImageData(N, N);
  for (let i = 0; i < N * N; i++) if (gm[i] > 36) { im.data[i * 4] = 255; im.data[i * 4 + 1] = 40; im.data[i * 4 + 2] = 70; im.data[i * 4 + 3] = Math.min(255, 120 + gm[i]); }
  g.putImageData(im, 0, 0); edgeFor = L;
}
function updateAlignOverlay() {
  const L = S.layers[S.sel], ov = $('#alOv');
  if (!S.alignMode || !L || !L.image) { ov.style.display = 'none'; return; }
  ov.style.display = 'block';
  const cv = $('#alImg');
  if (cv._for !== L.image) { cv.width = cv.height = 1024; const g = cv.getContext('2d'); g.clearRect(0, 0, 1024, 1024); g.drawImage(L.image.image, 0, 0, 1024, 1024); cv._for = L.image; }
  if (edgeFor !== L) drawEdges(L);
  const S2 = $('#frame').clientWidth || 800;
  cv.style.transform = `scale(${L.alignZoom || 1}) rotate(${-(L.alignRot || 0)}deg) translate(${(L.alignX || 0) * S2}px, ${-(L.alignY || 0) * S2}px)`;
  cv.style.opacity = $('#alOp').value;
  $('#alEdge').style.display = $('#alEdgeOn').checked ? 'block' : 'none';
}
function setAlignMode(on) {
  if (on === !!S.alignMode) { updateAlignOverlay(); return; }
  S.alignMode = on;
  $('#alMode').classList.toggle('on', on);
  if (on) {
    const L = S.layers[S.sel]; if (!L || !L.image) { S.alignMode = false; $('#alMode').classList.remove('on'); status('Сначала выберите слой с изображением.'); return; }
    viewThrough(L); controls.enabled = false; canvas.style.cursor = 'move';        // вид заблокирован: двигается только картинка
    baseMat.map = null; flatMat.map = null; baseMat.needsUpdate = true; flatMat.needsUpdate = true;   // модель глиной: чтобы не путать с уже спроецированной текстурой
    status('Совмещение: перемещайте изображение мышью; колесо меняет масштаб, Shift+перетаскивание — поворот. Также доступны ползунки и Alt+стрелки. Вид и модель заблокированы; X скрывает изображение, Esc завершает режим.');
  } else {
    edgeFor = null; configControls(); canvas.style.cursor = BRUSH_MODES.has(S.mode) ? 'none' : ''; scheduleBake(10);
  }
  updateAlignOverlay();
}
function syncAlignUI() {
  updateAlignOverlay();
  const L = S.layers[S.sel]; if (!L) return;
  $('#alX').value = (L.alignX || 0) * 1024; $('#alY').value = (L.alignY || 0) * 1024; $('#alRot').value = L.alignRot || 0; $('#alZoom').value = ((L.alignZoom || 1) - 1) * 100;
  $('#alXV').textContent = ((L.alignX || 0) * 1024).toFixed(1); $('#alYV').textContent = ((L.alignY || 0) * 1024).toFixed(1);
  $('#alRotV').textContent = (L.alignRot || 0).toFixed(2); $('#alZoomV').textContent = (((L.alignZoom || 1) - 1) * 100).toFixed(2);
}

// ---- огибающая проекция: цилиндр вокруг оси слоя (тату/декали на конечностях)
function cylBasis(a) {
  const A = new THREE.Vector3(...a).normalize();
  const ref = Math.abs(A.y) < 0.9 ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(1, 0, 0);
  const t1 = new THREE.Vector3().crossVectors(ref, A).normalize();
  const t2 = new THREE.Vector3().crossVectors(A, t1).normalize();
  return { a: A.toArray(), t1: t1.toArray(), t2: t2.toArray() };
}
function cylAutoRadius(c) {
  // медианный радиус вершин в окне высоты: цилиндр по обхвату конечности, а не по кадру зоны
  const A = new THREE.Vector3(...c.a), O = new THREE.Vector3(...c.o), rs = [], v = new THREE.Vector3();
  for (const m of meshes) {
    const pos = m.geometry.attributes.position; if (!pos) continue;
    const step = Math.max(1, Math.floor(pos.count / 4000));
    for (let i = 0; i < pos.count; i += step) {
      v.fromBufferAttribute(pos, i).applyMatrix4(m.matrixWorld).sub(O);
      const h = v.dot(A); if (h < c.h0 || h > c.h0 + c.h) continue;
      rs.push(v.addScaledVector(A, -h).length());
    }
  }
  if (!rs.length) return c.r;
  rs.sort((x, y) => x - y);
  return rs[Math.floor(rs.length * 0.5)];
}
function cylFromZone(L, axis) {
  const p = S.zone.set ? S.zone.point.clone() : controls.target.clone();
  const dir = axis === 'view' ? camera.position.clone().sub(controls.target).normalize() : new THREE.Vector3(...(axis === 'x' ? [1, 0, 0] : axis === 'z' ? [0, 0, 1] : [0, 1, 0]));
  const h = Math.max(0.05, S.zone.size || 0.4);
  const c = { o: p.toArray(), ...cylBasis(dir.toArray()), r: 0.15, h0: -h * 0.6, h: h * 1.2, span: THREE.MathUtils.degToRad(270), ov: THREE.MathUtils.degToRad(15), flip: false };
  c.w = c.span + 2 * c.ov;
  c.r = cylAutoRadius(c);
  L.cyl = c; L.proj = 'cyl';
}
let cylShell = null;
function updateCylShell() {
  const L = S.layers[S.sel], on = !!(L && L.proj === 'cyl' && L.cyl);
  if (!on) { if (cylShell) cylShell.visible = false; return; }
  const c = L.cyl;
  if (!cylShell) {
    cylShell = new THREE.Mesh(new THREE.CylinderGeometry(1, 1, 1, 64, 1, true), new THREE.MeshBasicMaterial({ color: 0xff6a88, transparent: true, opacity: 0.14, side: THREE.DoubleSide, depthTest: false }));
    overlay.add(cylShell);
  }
  cylShell.geometry.dispose();
  cylShell.geometry = new THREE.CylinderGeometry(c.r, c.r, c.h, 64, 1, true, -c.w / 2, c.w);
  cylShell.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(new THREE.Vector3(...c.t2), new THREE.Vector3(...c.a), new THREE.Vector3(...c.t1)));
  cylShell.position.fromArray(c.o).addScaledVector(new THREE.Vector3(...c.a), c.h0 + c.h / 2);
  cylShell.visible = true;
}
function syncCylUI() {
  const L = S.layers[S.sel], on = !!(L && L.proj === 'cyl' && L.cyl);
  $('#cylRow').style.display = on ? '' : 'none';
  $('#lyProj').value = L && L.proj === 'cyl' ? 'cyl' : 'planar';
  if (on) {
    const c = L.cyl, deg = THREE.MathUtils.radToDeg;
    $('#lyCylR').value = c.r; $('#lyCylRV').textContent = c.r.toFixed(3);
    $('#lyCylSpan').value = deg(c.span); $('#lyCylSpanV').textContent = deg(c.span).toFixed(0);
    $('#lyCylOv').value = deg(c.ov); $('#lyCylOvV').textContent = deg(c.ov).toFixed(0);
    $('#lyCylH').value = c.h; $('#lyCylHV').textContent = c.h.toFixed(2);
    $('#lyCylC').value = c.h0 + c.h / 2; $('#lyCylCV').textContent = (c.h0 + c.h / 2).toFixed(2);
  }
  updateCylShell();
}

// ---- выгрузка всех кадров в папку: цвет, глубина (8 и 16 бит), данные камеры
async function rgbaToBlob(buf, N, flipY, keepAlpha = false) {
  const c = document.createElement('canvas'); c.width = c.height = N;
  const g = c.getContext('2d'), img = g.createImageData(N, N);
  if (flipY) { for (let y = 0; y < N; y++) img.data.set(buf.subarray((N - 1 - y) * N * 4, (N - y) * N * 4), y * N * 4); } else img.data.set(buf);
  if (!keepAlpha) for (let i = 3; i < img.data.length; i += 4) img.data[i] = 255;
  g.putImageData(img, 0, 0);
  return await new Promise((r) => c.toBlob(r, 'image/png'));
}
function depthMaps(L, N) {
  const f = baker.renderDepthMap(L, N);
  let dmin = Infinity, dmax = -Infinity;
  for (let i = 0; i < N * N; i++) { const d = f[i * 4]; if (d < 1e8) { if (d < dmin) dmin = d; if (d > dmax) dmax = d; } }
  const have = isFinite(dmin), span = Math.max(dmax - dmin, 1e-6);
  const g8 = new Uint8ClampedArray(N * N * 4), g16 = new Uint16Array(N * N);
  for (let y = 0; y < N; y++) {
    const sy = N - 1 - y;
    for (let x = 0; x < N; x++) {
      const d = f[(sy * N + x) * 4], o = y * N + x;
      g8[o * 4 + 3] = 255;
      if (have && d < 1e8) { const t = (d - dmin) / span, v = 255 - t * 235; g8[o * 4] = g8[o * 4 + 1] = g8[o * 4 + 2] = v; g16[o] = 65535 - t * 65000; }
    }
  }
  return { g8, g16, dmin: have ? dmin : null, dmax: have ? dmax : null };
}
// метрическая глубина вдоль оси камеры, снизу вверх (как renderLayerColor); 0 = фон
function depthMetric(L, N) {
  const f = baker.renderDepthMap(L, N), out = new Float32Array(N * N);
  for (let i = 0; i < N * N; i++) { const d = f[i * 4]; out[i] = d < 1e8 ? d : 0; }
  return out;
}
// мировая точка пикселя кадра слоя: u,v в долях (v снизу), depth — метры вдоль оси камеры
function unprojectPixel(L, N, u, v, depth) {
  const cam = baker._layerCamera(L), m = cam.matrixWorld;
  const right = new THREE.Vector3().setFromMatrixColumn(m, 0).normalize();
  const up = new THREE.Vector3().setFromMatrixColumn(m, 1).normalize();
  const back = new THREE.Vector3().setFromMatrixColumn(m, 2).normalize();
  const fwd = back.clone().negate();
  if (L.ortho) {
    const h = L.scale / 2;
    return cam.position.clone().addScaledVector(right, (u * 2 - 1) * h).addScaledVector(up, (v * 2 - 1) * h).addScaledVector(fwd, depth);
  }
  const tan = Math.tan(THREE.MathUtils.degToRad(cam.fov) / 2);
  const dir = fwd.clone().addScaledVector(right, (u * 2 - 1) * tan).addScaledVector(up, (v * 2 - 1) * tan).normalize();
  const cos = dir.dot(fwd);
  if (cos < 1e-6) return null;
  return cam.position.clone().addScaledVector(dir, depth / cos);
}
// расстояние до зоны так же, как в шейдере запекания: цилиндр вдоль оси взгляда или сфера
function distToZone(wp, z, cam) {
  const dv = wp.clone().sub(z.point);
  if (z.cyl !== false && cam) { const ax = new THREE.Vector3().setFromMatrixColumn(cam.matrixWorld, 2).normalize(); dv.addScaledVector(ax, -dv.dot(ax)); }
  return dv.length();
}
async function writeFile(path, blob) {      // path вида «01_имя/color.png»; в браузерную сессию (важное), в папку проекта или в папку сервера
  if (SANDBOX) return 'песочница:' + path;
  const mirrored = MIRROR_RE.test(path);
  if (mirrored) { await idbPut('f/' + path, blob); if (!writeFile.sess) { writeFile.sess = true; await idbPut('session', { t: Date.now() }); } }
  try {
    if (P.handle) {
      const parts = path.split('/'); let d = P.handle;
      for (let i = 0; i < parts.length - 1; i++) d = await d.getDirectoryHandle(parts[i], { create: true });
      const fh = await d.getFileHandle(parts[parts.length - 1], { create: true }), w = await fh.createWritable();
      await w.write(blob); await w.close(); return path;
    }
    return 'браузер:' + path;
  } catch (e) {
    if (mirrored) { if (!writeFile.warned) { writeFile.warned = true; appToast('Папка проекта недоступна: сохраняю только в браузере (сессия не потеряется при обновлении)', 'warn', 8000); } return 'браузер:' + path; }
    throw e;
  }
}
const README_TXT = `Папка проекта Focus Projection Studio.

Каждый слой это своя папка NN_имя:
  color.png    кадр с объёмом: по нему рисовать или генерировать
  normal.png   карта нормалей (R вправо, G вверх, B на зрителя)
  depth.png    глубина 8 бит, ближе = светлее
  depth16.png  глубина 16 бит, метры считаются по dmin/dmax из layers.json
  mask.png     силуэт
  flat.png     без света, только для точного переноса уже готовой текстуры
(какие файлы есть, зависит от галочек при выгрузке)

Поместите результат в папку слоя под именем gen.png (допускается и другое имя изображения, кроме стандартных выше).
Затем нажмите «Подхватить изображения»: будут обработаны только слои с изображениями.
Картинка должна совпадать по кадру с color.png (квадрат).

layers.json хранит параметры студии (камеры и зоны). Не удаляйте этот файл. layers_blender.json содержит те же камеры в координатах Blender.
`;
function layerMeta(L, N) {
  const Mt = new THREE.Matrix4().fromArray(L.m), Mb = C_Z2Y.clone().invert().multiply(Mt), e = Mb.elements;
  const rows = [0, 1, 2, 3].map((r) => [e[r], e[r + 4], e[r + 8], e[r + 12]].map((x) => round(x)));
  const sensor = 36, lens = sensor / (2 * Math.tan(THREE.MathUtils.degToRad(L.fov) / 2));
  const z = L.zone && L.zone.use ? { point: L.zone.point.toArray(), rIn: L.zone.rIn, rOut: L.zone.rOut, cyl: L.zone.cyl !== false } : null;
  const zb = z ? { point: [z.point[0], -z.point[2], z.point[1]].map((x) => round(x)), r_in: round(z.rIn), r_out: round(z.rOut) } : null;
  const files = L.files || {};
  return {
    three: { id: L.id, folder: folderOf(L), name: L.name, matrix: Mt.toArray(), ortho: L.ortho, scale: L.scale, fov: L.fov,
      target: L.target ? L.target.toArray() : null, dist: L.dist || 0, zone: z, size: N, files, depth: L.depthInfo || null,
      opacity: L.opacity, priority: L.priority, angleLimit: L.angleLimit, angleCore: L.angleCore, edgeFade: L.edgeFade ?? null, clip: L.clip || null, hidden: L.hidden || null, paintoverAlpha: !!L.paintoverAlpha,
      proj: L.proj || 'planar', cyl: L.cyl || null,
      alignX: L.alignX || 0, alignY: L.alignY || 0, alignRot: L.alignRot || 0, alignZoom: L.alignZoom || 1 },
    blender: { name: L.name, folder: folderOf(L), cam: { M: rows, ortho: L.ortho, ortho_scale: round(L.scale), lens: round(lens, 4), sensor, shift: [0, 0] }, image: files.color || '', zone: zb,
      opacity: L.opacity, priority: L.priority, angle_limit: L.angleLimit, angle_core: L.angleCore },
  };
}
async function writeMeta(N) {
  const m = S.layers.map((L) => layerMeta(L, N));
  await writeFile('layers.json', new Blob([JSON.stringify({ app: 'BuildBible Projection', coords: 'three.js, Y вверх; фронт модели = +Z', materialIndex: S.materialScoped ? S.activeMaterial : null, layers: m.map((x) => x.three) }, null, 1)], { type: 'application/json' }));
  await writeFile('layers_blender.json', new Blob([JSON.stringify({ coords: 'Blender, Z вверх; фронт = -Y', layers: m.map((x) => x.blender) }, null, 1)], { type: 'application/json' }));
  await writeFile('README.txt', new Blob([README_TXT], { type: 'text/plain;charset=utf-8' }));
}
function exportList() {
  if ($('#expScope').value === 'all') return S.layers.slice();
  const cur = S.layers[S.sel];
  return S.layers.filter((l) => S.multi.has(l.id) || l === cur);
}
async function exportProject() {
  if (!S.layers.length) { status('Нет сохранённых кадров. Для создания кадра нажмите Пробел.'); return null; }
  if (!(await ensureProjectDir())) { status('Папка проекта не выбрана'); return null; }
  AS.ready = true; if (AS.pending) { AS.pending = false; markDirty(300); }      // папка открыта осознанно: автосохранение можно включать
  const N = parseInt($('#expRes').value), list = exportList(), want = {};
  ['Color', 'Depth', 'Normal', 'Mask', 'Flat'].forEach((k) => { want[k] = $('#exp' + k).checked; });
  if (!Object.values(want).some(Boolean)) { status('Выберите данные для выгрузки: цвет, глубину, нормали, маску или плоский слой.'); return null; }
  let n = 0;
  for (const L of list) {
    const f = folderOf(L), files = L.files || (L.files = {});
    status(`Выгружаю ${++n}/${list.length}: ${L.name}…`); await sleep(15);
    if (want.Color) { await writeFile(`${f}/color.png`, await rgbaToBlob(renderLayerShaded(L, N), N, true)); files.color = `${f}/color.png`; }
    if (want.Flat) { await writeFile(`${f}/flat.png`, await rgbaToBlob(renderLayerColor(L, N), N, true)); files.flat = `${f}/flat.png`; }
    if (want.Normal) { await writeFile(`${f}/normal.png`, await rgbaToBlob(renderLayerNormal(L, N), N, true)); files.normal = `${f}/normal.png`; }
    if (want.Depth || want.Mask) {
      const D = depthMaps(L, N);
      if (want.Depth) {
        await writeFile(`${f}/depth.png`, await rgbaToBlob(D.g8, N, false)); await writeFile(`${f}/depth16.png`, await png16(N, N, D.g16));
        files.depth8 = `${f}/depth.png`; files.depth16 = `${f}/depth16.png`;
        L.depthInfo = { dmin: D.dmin && round(D.dmin), dmax: D.dmax && round(D.dmax), unit: 'метры вдоль оси камеры',
          map8: '255 - (d - dmin)/(dmax - dmin)*235, фон 0', map16: '65535 - (d - dmin)/(dmax - dmin)*65000, фон 0' };
      }
      if (want.Mask) {
        const mk = new Uint8ClampedArray(N * N * 4);
        for (let i = 0; i < N * N; i++) { const v = D.g16[i] > 0 ? 255 : 0; mk[i * 4] = mk[i * 4 + 1] = mk[i * 4 + 2] = v; }
        await writeFile(`${f}/mask.png`, await rgbaToBlob(mk, N, false)); files.mask = `${f}/mask.png`;
      }
    }
  }
  await writeMeta(N);
  const where = P.handle ? `в папку «${P.name}»` : 'в браузерную сессию';
  status(`Выгружено слоёв: ${list.length} из ${S.layers.length} ${where}. Добавьте изображение в папку слоя как gen.png и нажмите «Подхватить».`);
  return { exported: list.map((l) => folderOf(l)), where };
}

async function pixelsToBlob(buf, N, flipY) {
  const c = document.createElement('canvas'); c.width = c.height = N;
  const g = c.getContext('2d'), img = g.createImageData(N, N);
  if (flipY) { for (let y = 0; y < N; y++) img.data.set(buf.subarray((N - 1 - y) * N * 4, (N - y) * N * 4), y * N * 4); } else img.data.set(buf);
  for (let i = 3; i < img.data.length; i += 4) img.data[i] = 255;
  g.putImageData(img, 0, 0);
  return new Promise((r) => c.toBlob(r, 'image/png'));
}
async function savePNG(buf, N, name, flipY) {
  const blob = await pixelsToBlob(buf, N, flipY);
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove();
  return blob;
}
async function exportAtlas(res = 4096) {
  const prev = baker.res;
  status(`Запекаю ${res}²…`);
  await new Promise((r) => setTimeout(r, 30));
  baker.setSize(res, baker.zres);
  const old = S.viewMode; S.viewMode = 'result';
  try {
    bakeNow(true);
    await savePNG(baker.readPixels(), res, `atlas_${res}.png`, false);
    status(`Атлас ${res}² сохранён (atlas_${res}.png)`);
  } finally {
    S.viewMode = old;
    if (prev !== res) baker.setSize(prev, baker.zres);
    scheduleBake(10);
  }
}

// ---------------------------------------------------------------- автосохранение: состояние, картинки, атлас
// Всё, что ты сделала в студии (камеры, зоны, настройки слоёв, выбранная картинка, варианты изображений, маска), пишется в папку проекта
// файлом studio_state.json и картинками слоёв. Браузерная копия восстанавливается после обновления страницы.
document.documentElement.dataset.unsaved = 'false';
const AS = { ready: false, dirty: false, busy: false, again: false, timer: null, last: '', rev: 0, err: '', pending: false };
const STATE_FILE = 'studio_state.json';
function appToast(msg, cls = 'info', ms = 9000) {
  const t = $('#toast'); if (!t) return; t.textContent = msg; t.className = 'show ' + cls;
  clearTimeout(appToast.t); if (ms) appToast.t = setTimeout(() => { t.className = ''; }, ms);
}
function markDirty(ms = 900, force = false) {
  if (!force && !S.layers.length && !(S.paint && S.paint.dirty) && !(S.baseBlob && !S.baseSaved) && !S.pois.some((p) => p.user)) return;
  AS.dirty = true; document.documentElement.dataset.unsaved = 'true'; AS.rev++; S.rev++; clearTimeout(AS.timer); AS.timer = setTimeout(autosave, ms);
}
function diskImageOf(L) {      // имя файла в папке слоя, откуда эту картинку можно вернуть; null, если на диске её нет
  const v = (L.variants || []).find((x) => x.name === L.imageName && x.saved);
  if (v) return v.name;
  if (L.userSaved && L.userSavedFor === L.imageName) return L.userSaved;
  if (L.diskImage && L.diskImageFor === L.imageName) return L.diskImage;
  return null;
}
function stateMeta() {
  return { app: 'BuildBible Projection', kind: 'autosave', savedAt: new Date().toISOString(), coords: 'three.js, Y вверх; фронт модели = +Z', nextId: S.nextId, parts: Object.fromEntries(S.parts.filter((p) => !p.show || !p.bake).map((p) => [p.key, { show: p.show, bake: p.bake }])), subject: { type: S.subject.type }, pois: S.pois.filter((p) => p.user), poiHidden: S.poiHidden, poiPreset: S.poiPreset, poiMode: S.poiMode, protect: S.protect, blend: S.blend, stack: { ...S.stack }, paintOn: S.paintOn !== false, harmonize: S.harmonize, brushColor: S.brush.color,
    materialIndex: S.materialScoped ? S.activeMaterial : null, selection: selectionState(), camera: { position: camera.position.toArray(), target: controls.target.toArray(), focal: S.focal },
    paintFile: S.paint && S.paint.saved ? 'paint_atlas.png' : null, baseFile: S.baseBlob && S.baseSaved ? 'base_atlas.png' : null, baseName: S.baseName || '',
    layers: S.layers.map((L) => {
      const t = layerMeta(L, 2048).three;
      t.image = diskImageOf(L); t.enabled = L.enabled; t.maskFile = L.maskCanvas && L.maskSaved ? `${folderOf(L)}/mask_paint.png` : null;
      return t;
    }) };
}

function renderMaterialLayers() {
  const layers = materialProject?.active() || [];
  const box = $('#materialLayerList');
  if (!box) return;
  $('#materialLayersCount').textContent = layers.length;
  box.replaceChildren();
  layers.forEach(({receipt}, index) => {
    const entry = document.createElement('button');
    entry.type = 'button';
    const label = receipt.operation === 'materialProjection' ? 'Проекция' : 'Материал';
    entry.textContent = `${label} ${receipt.materialIndex + 1} · ${receipt.targetTexels.toLocaleString('ru-RU')} текс.`;
    entry.dataset.index = index;
    entry.addEventListener('click', () => {
      if (materialProject.active()[index] !== layers[index]) {
        renderMaterialLayers();
        appToast('Исходная UV изменилась. Верните прежнюю развёртку для просмотра слоёв.', 'err', 9000);
        return;
      }
      materialDialog.openSaved(layers[index], index ? layers[index - 1].candidate : materialSource);
    });
    box.append(entry);
  });
}
async function autosave() {
  clearTimeout(AS.timer);
  if (SANDBOX) { AS.dirty = false; return; }      // песочница ничего не сохраняет
  if (!AS.dirty && !S.layers.length && !(S.paint && S.paint.dirty) && !(S.baseBlob && !S.baseSaved) && !S.pois.some((p) => p.user)) return;
  if (!AS.ready) { AS.pending = true; return; }
  if (AS.busy) { AS.again = true; return; }
  AS.busy = true; const rev = AS.rev;
  try {
    for (const L of S.layers) {
      if (L.userBlob && L.userSavedFor !== L.imageName && L.userFor === L.imageName) {
        const nm = `user_${safeName(L.imageName)}`; await writeFile(`${folderOf(L)}/${nm}`, L.userBlob); L.userSaved = nm; L.userSavedFor = L.imageName;
      }
      if (L.maskCanvas && L.maskDirty) {
        const b = await new Promise((r) => L.maskCanvas.toBlob(r, 'image/png')); await writeFile(`${folderOf(L)}/mask_paint.png`, b); L.maskDirty = false; L.maskSaved = true;
      }
    }
    if (S.baseBlob && !S.baseSaved) { await writeFile('base_atlas.png', S.baseBlob); S.baseSaved = true; }
    if (S.paint && S.paint.dirty) {      // ручная докраска: один PNG на весь атлас
      const b = await new Promise((r) => S.paint.canvas.toBlob(r, 'image/png')); await writeFile('paint_atlas.png', b); S.paint.dirty = false; S.paint.saved = true;
    }
    const json = JSON.stringify(stateMeta(), (k, v) => (k === 'savedAt' ? undefined : v));
    if (json !== AS.last) {
      await writeFile(STATE_FILE, new Blob([JSON.stringify(stateMeta(), null, 1)], { type: 'application/json' }));
      AS.last = json;
    }
    AS.err = ''; if (AS.rev === rev) AS.dirty = false;
    status(`Автосохранено ${new Date().toLocaleTimeString('ru-RU')} → ${P.handle ? '«' + P.name + '»' : 'папка сервера exports/проект'}`, true);
  } catch (e) {
    AS.err = e.message || String(e);
    status('Автосохранение не удалось: ' + AS.err + ' Экспортируйте ZIP проекта после восстановления.');
    appToast('Автосохранение не удалось: ' + AS.err, 'err', 12000);
    AS.ready = false; AS.pending = true;
  } finally { AS.busy = false; if (AS.again) { AS.again = false; markDirty(300); } }
}
async function atlasBlobNow(res = 4096, flipY = false) {
  const prev = baker.res;
  if (prev !== res) baker.setSize(res, baker.zres);
  const old = S.viewMode; S.viewMode = 'result';
  bakeNow(true);
  const buf = baker.readPixels();
  S.viewMode = old;
  if (prev !== res) baker.setSize(prev, baker.zres);
  scheduleBake(10);
  return pixelsToBlob(buf, res, flipY);
}

async function composeMaterialProjection() {
  const button = $('#materialCompose');
  button.disabled = true;
  let texture;
  try {
    const base = materialProject.work();
    const revision = S.rev;
    const layers = S.layers.filter(layer => layer.enabled && layer.image);
    if (!base?.item || !layers.length || !baker)
      throw Error('Примените PBR-материал и включите хотя бы один слой проекции с изображением.');
    const {receipt, mask} = base.item;
    const materialIndex = receipt.materialIndex;
    if (!meshes.every(mesh => mesh.userData.sourceMaterialIndex === materialIndex))
      throw Error('Сведение в браузере требует одну назначенную карту материала на модели.');
    const current = () => S.rev === revision && materialProject.work()?.bytes === base.bytes;
    const atlas = await materialLayerImage(base.item, 'base');
    const url = URL.createObjectURL(atlas);
    try {
      texture = await new THREE.TextureLoader().loadAsync(url);
    } finally {
      URL.revokeObjectURL(url);
    }
    const {width, height} = texture.image;
    if (width !== height || width < 32 || width > 4096)
      throw Error('Для сведения нужна квадратная исходная карта до 4096 пикселей.');
    if (!current()) throw Error('Проект изменился. Запустите сведение заново.');
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.flipY = false;
    texture.generateMipmaps = false;
    texture.minFilter = THREE.LinearFilter;
    const previous = {base:baker.base, layers:S.layers, paint:S.paint};
    let before, after;
    try {
      baker.base = texture;
      S.paint = null;
      S.layers = [];
      before = atlasBlobNow(width, true);
      S.layers = layers;
      after = atlasBlobNow(width, true);
    } finally {
      baker.base = previous.base;
      S.layers = previous.layers;
      S.paint = previous.paint;
      scheduleBake(10);
    }
    const [beforePng, afterPng] = await Promise.all([before, after]);
    if (!current()) throw Error('Слои проекции изменились во время запекания.');
    const files = [base.bytes, beforePng, afterPng, mask];
    const header = new DataView(new ArrayBuffer(16));
    files.forEach((file, i) => header.setUint32(i * 4, file.size, true));
    const response = await fetch('/api/editor/projection/material-compose', {
      method:'POST',
      headers:{
        'Content-Type':'application/octet-stream',
        'X-Projection-Material':String(materialIndex),
        'X-Projection-Source':base.sha,
        'X-Projection-Mask':receipt.maskSha256,
      },
      body:new Blob([header, ...files]),
    });
    if (!response.ok) {
      const detail = await response.json().catch(() => null);
      throw Error(detail?.error || `Не удалось свести материал (HTTP ${response.status}).`);
    }
    const candidate = await response.blob();
    if (!current()) throw Error('Проект изменился до открытия черновика.');
    const proof = JSON.parse(response.headers.get('X-PBR-Receipt') || 'null');
    if (proof?.operation !== 'materialProjection' || proof.sourceSha256 !== base.sha ||
        proof.maskSha256 !== receipt.maskSha256 || proof.materialIndex !== materialIndex)
      throw Error('Сервер вернул квитанцию от другой ревизии материала.');
    materialDialog.openSaved({candidate, mask, receipt:proof}, base.bytes, current);
  } catch (error) {
    appToast(error.message, 'err', 10000);
    status(error.message);
  } finally {
    texture?.dispose();
    button.disabled = false;
  }
}

async function exportPaintedGlb() {
  const button = $('#saveGlb');
  button.disabled = true;
  try {
    const base = S.embeddedBase;
    const materialIndex = S.activeMaterial;
    if (!base || !S.subject.fromFile || !Number.isInteger(materialIndex))
      throw new Error('Выберите материал GLB со встроенным альбедо на UV0.');
    const res = base.image.width;
    if (res !== base.image.height || ![512, 1024, 2048, 4096].includes(res))
      throw new Error('Нужна квадратная исходная карта 512–4096 пикселей.');
    if (!sourceUvMatches()) throw new Error('UV изменилась. Экспорт в исходную геометрию сейчас невозможен.');
    const revision = S.rev;
    const source = await idbGet('model');
    if (!source?.buffer || !/\.glb$/i.test(source.name) || source.name !== S.subject.name || S.rev !== revision || S.embeddedBase !== base)
      throw new Error('Не удалось связать текущий проект с исходным GLB.');
    status('Запекаю и проверяю копию GLB…');
    const after = atlasBlobNow(res, true);
    const current = { layers: S.layers, paint: S.paint, base: baker.base };
    let before;
    try {
      S.layers = []; S.paint = null; baker.base = base;
      before = atlasBlobNow(res, true);
    } finally {
      S.layers = current.layers; S.paint = current.paint; baker.base = current.base;
    }
    const frames = await Promise.all([before, after]);
    if (S.rev !== revision || S.embeddedBase !== base) throw new Error('Во время экспорта проект изменился. Повторите сохранение.');
    const sizes = new DataView(new ArrayBuffer(12));
    [source.buffer.byteLength, ...frames.map(blob => blob.size)].forEach((size, i) => sizes.setUint32(i * 4, size, true));
    const body = new Blob([sizes.buffer, source.buffer, ...frames]);
    const response = await fetch('/api/editor/projection/export-glb', {
      method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Projection-Material': String(materialIndex) }, body,
    });
    if (!response.ok) {
      const report = await response.json().catch(() => null);
      throw new Error(report?.error || `Сервер вернул HTTP ${response.status}.`);
    }
    const blob = await response.blob(), url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url; link.download = source.name.replace(/\.glb$/i, '-painted.glb');
    document.body.appendChild(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    status(`GLB выгружен. Изменено текселей альбедо: ${response.headers.get('X-Changed-Texels')}.`);
  } catch (error) {
    appToast('GLB не выгружен: ' + error.message, 'err', 12000);
    status('GLB не выгружен: ' + error.message);
  } finally {
    button.disabled = false;
  }
}

// Увеличение готового альбедо на сервере BuildBible.
// Вход: текущий атлас с кистью, в половину целевого размера; результат сохраняется в папку проекта и скачивается.
async function upscaleAtlasUI() {
  const target = parseInt($('#upTarget').value), btn = $('#upRun');
  if (btn.disabled) return;
  btn.disabled = true;
  const t0 = performance.now(), tick = setInterval(() => status(`Апскейл ${target}²: идёт… ${Math.round((performance.now() - t0) / 1000)} с`), 700);
  try {
    const blob = await atlasBlobNow(target / 2);
    const r = await fetch(`/api/editor/projection/upscale?target=${target}`, { method: 'POST', body: blob });
    if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(j.error || ('код ' + r.status)); }
    const out = await r.blob(), name = `atlas_${target}_upscaled.png`;
    try { await writeFile(name, out); } catch (_) {}
    const a = document.createElement('a'); a.href = URL.createObjectURL(out); a.download = name; document.body.appendChild(a); a.click(); a.remove();
    status(`Готово: ${name} (${(out.size / 1048576).toFixed(0)} МБ), сохранён в папку проекта и скачан.`);
    appToast(`Апскейл готов: ${name}`, 'ok', 8000);
  } catch (e) { status('Апскейл не удался: ' + e.message); appToast('Апскейл не удался: ' + e.message, 'err', 12000); }
  finally { clearInterval(tick); btn.disabled = false; }
}
async function autoRestore() {
  const ie = await idbEntries();
  if (ie.some((e) => e.name === STATE_FILE)) {      // сессия из браузера главнее папок
    const r = await importEntries(ie).catch((e) => { status('Не удалось поднять сессию: ' + e.message); return null; });
    AS.ready = true; AS.last = '';
    if (r) { const m = `Сессия восстановлена из браузера: слоёв ${S.layers.length}, картинок ${r.ok}. Атлас запекается.`; status(m); appToast(m, 'ok', 9000); }
    return;
  }
  if (await idbGet('session')) { AS.ready = true; return; }      // сессия уже была и пуста (сброс или новая модель): старые папки сами не подхватываем
  let entries = null, from = '';
  if (P.handle) {
    let perm = 'denied'; try { perm = await P.handle.queryPermission({ mode: 'readwrite' }); } catch (_) {}
    if (perm !== 'granted') {
      AS.ready = false;
      const m = `Проект «${P.name}» найден, но браузеру нужен доступ к папке. Нажмите «Подхватить изображения», чтобы восстановить слои и изображения.`;
      status(m); appToast(m, 'warn', 0); return;
    }
    entries = await readDirEntries(P.handle); from = `«${P.name}»`;
  } else {
    entries = []; from = 'браузерной сессии';
  }
  const hasState = entries.some((e) => e.name === STATE_FILE || e.name === 'layers.json');
  if (!hasState) { AS.ready = true; return; }          // чистый проект: ничего терять, автосохранение включено
  const r = await importEntries(entries).catch((e) => { status('Не удалось поднять проект: ' + e.message); return null; });
  AS.ready = true; AS.last = '';
  if (r) { const m = `Слои восстановлены из ${from}: картинок подхвачено ${r.ok}. Атлас запекается.`; status(m); appToast(m, 'ok', 9000); }
}
window.addEventListener('beforeunload', (e) => {
  if (SANDBOX) return;      // песочница по замыслу ничего не сохраняет: вопрос «покинуть?» в ней только мешал закрыть вкладку
  if (AS.dirty || AS.busy || (!AS.ready && (S.layers.length || S.paint))) { e.preventDefault(); e.returnValue = 'Есть несохранённая работа.'; return e.returnValue; }
});
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden' && AS.dirty) autosave(); });

// ---------------------------------------------------------------- указатель
const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
function hitAt(e) {
  const r = canvas.getBoundingClientRect();
  ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(ndc, camera);
  return ray.intersectObjects(meshes.filter((m) => m.visible), false)[0] || null;
}
let down = null, painting = false, paintQueued = null;
// ручная докраска: цвет кладётся прямо в атлас (UV-канвас с альфой), поверх всех слоёв; «Стереть кисть» возвращает слои под ней
function ensurePaint() {
  if (S.paint) { return S.paint; }
  const c = document.createElement('canvas'); c.width = c.height = 2048;
  const t = new THREE.CanvasTexture(c);
  t.flipY = false; t.colorSpace = THREE.SRGBColorSpace; t.generateMipmaps = false; t.minFilter = THREE.LinearFilter; t.magFilter = THREE.LinearFilter;
  S.paint = { canvas: c, tex: t, dirty: false, saved: false };
  return S.paint;
}
// размер кисти в мм на модели (а не в пикселях атласа): радиус в пикселях считается по плотности текселей в точке касания,
// поэтому мазок одинаковый на руке, на лице и там, где развёртка растянута. Ползунок «Размер»: 1 ед. = 0.4 мм радиуса.
function brushRadiusPx(h) {
  try {
    const g = h.object.geometry, pos = g.attributes.position, uv = g.attributes.uv, a = h.face.a, b = h.face.b, c = h.face.c;
    const P0 = new THREE.Vector3().fromBufferAttribute(pos, a).applyMatrix4(h.object.matrixWorld), P1 = new THREE.Vector3().fromBufferAttribute(pos, b).applyMatrix4(h.object.matrixWorld), P2 = new THREE.Vector3().fromBufferAttribute(pos, c).applyMatrix4(h.object.matrixWorld);
    const areaW = new THREE.Vector3().subVectors(P1, P0).cross(new THREE.Vector3().subVectors(P2, P0)).length() / 2;
    const u0 = uv.getX(a), v0 = uv.getY(a), u1 = uv.getX(b), v1 = uv.getY(b), u2 = uv.getX(c), v2 = uv.getY(c);
    const areaUV = Math.abs((u1 - u0) * (v2 - v0) - (u2 - u0) * (v1 - v0)) / 2 * 2048 * 2048;
    if (areaW < 1e-10 || areaUV < 1e-6) return S.brush.r;
    return Math.min(300, Math.max(3, S.brush.r * 0.0004 * Math.sqrt(areaUV / areaW)));
  } catch (_) { return S.brush.r; }
}
// ---- история мазков: одна запись на весь мазок, снимок только задетой области (dirty-rect).
// Полный холст 2048² — 16 МБ на снимок, а кисть обычно задевает меньше десятой части. Поэтому «до» собирается
// из тайлов 128 px в момент первого касания (пока пиксели ещё прежние) и в конце мазка ужимается в один прямоугольник.
const STROKE_TILE = 128;
let stroke = null;
// Цель мазка — описание, а не сам холст: повтор более ранней записи пересоздаёт холст,
// и поздние записи обязаны писать в новый, а не в брошенный объект.
function strokeDescFor(cv) {
  if (S.paint && S.paint.canvas === cv) return { kind: 'paint' };
  const L = S.layers.find((l) => l.maskCanvas === cv);
  return L ? { kind: 'mask', layer: L } : null;
}
function targetOf(d) {
  if (!d) return null;
  if (d.kind === 'paint') return S.paint ? { canvas: S.paint.canvas, tex: S.paint.tex, mark: () => { S.paint.dirty = true; } } : null;
  const L = d.layer;
  return L && L.maskCanvas ? { canvas: L.maskCanvas, tex: L.maskTex, mark: () => { L.maskDirty = true; } } : null;
}
function makeTarget(d) { if (d.kind === 'paint') ensurePaint(); else ensureMask(d.layer); return targetOf(d); }
function dropTarget(d) {
  if (d.kind === 'paint') { if (S.paint) { S.paint.tex.dispose(); S.paint = null; } }
  else { const L = d.layer; if (L.maskTex) L.maskTex.dispose(); L.maskCanvas = null; L.maskTex = null; L.maskSaved = false; L.maskDirty = false; renderLayers(); }
  scheduleBake(10); markDirty(900, true);
}
const STROKE_LABEL = { paint: 'Мазок кистью', unpaint: 'Стирание кистью', erase: 'Ластик маски', restore: 'Возврат маски', smooth: 'Размытие поверхности' };
function strokeBegin() {
  if (S.paint) S.paint.img = null;
  stroke = { d: null, label: STROKE_LABEL[S.mode] || 'Мазок', tiles: new Map(), x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity,
    hadPaint: !!S.paint, hadMask: new Set(S.layers.filter((l) => l.maskCanvas).map((l) => l.id)) };
}
function strokeSave(cv, x, y, w, h) {      // вызывается ДО изменения пикселей: сохраняем прежние тайлы один раз за мазок
  if (!stroke) return;
  if (!stroke.d) stroke.d = strokeDescFor(cv);
  const t = targetOf(stroke.d);
  if (!t || t.canvas !== cv) return;
  const T = STROKE_TILE, W = cv.width, H = cv.height;
  const xa = Math.max(0, Math.floor(x)), ya = Math.max(0, Math.floor(y)), xb = Math.min(W, Math.ceil(x + w)), yb = Math.min(H, Math.ceil(y + h));
  if (xb <= xa || yb <= ya) return;
  const g = cv.getContext('2d');
  for (let ty = Math.floor(ya / T); ty * T < yb; ty++) for (let tx = Math.floor(xa / T); tx * T < xb; tx++) {
    const k = ty * 4096 + tx;
    if (stroke.tiles.has(k)) continue;
    const px = tx * T, py = ty * T, pw = Math.min(T, W - px), ph = Math.min(T, H - py);
    stroke.tiles.set(k, { x: px, y: py, data: g.getImageData(px, py, pw, ph) });
    stroke.x0 = Math.min(stroke.x0, px); stroke.y0 = Math.min(stroke.y0, py);
    stroke.x1 = Math.max(stroke.x1, px + pw); stroke.y1 = Math.max(stroke.y1, py + ph);
  }
}
function strokeRect(rec) {
  const w = rec.x1 - rec.x0, h = rec.y1 - rec.y0, out = new ImageData(w, h), dst = out.data;
  for (const t of rec.tiles.values()) {
    const tw = t.data.width, src = t.data.data;
    for (let row = 0; row < t.data.height; row++) dst.set(src.subarray(row * tw * 4, (row + 1) * tw * 4), ((t.y - rec.y0) + row) * w * 4 + (t.x - rec.x0) * 4);
  }
  return { x: rec.x0, y: rec.y0, w, h, data: out };
}
function pushRasterPair(d, label, before, after, created) {
  const sb = createRasterSnap(before), sa = createRasterSnap(after);
  const apply = async (s) => {
    const t = targetOf(d); if (!t) return;
    await s.apply(t.canvas); if (S.paint) S.paint.img = null; t.tex.needsUpdate = true; t.mark(); scheduleBake(20); markDirty(900);
  };
  // холст, появившийся этой правкой, откат убирает целиком: пустой холст докраски весит 16 МБ
  const undo = created ? async () => { dropTarget(d); } : () => apply(sb);
  const redo = created ? async () => { makeTarget(d); await apply(sa); } : () => apply(sa);
  return hist.push(label, undo, redo, { raster: true, bytes: () => sb.bytes + sa.bytes, compress: async () => { const a = await sb.pack(); const b = await sa.pack(); return a || b; } });
}
function strokeEnd() {
  const rec = stroke; stroke = null;
  if (!rec || !rec.tiles.size || !rec.d) return null;      // мазок не задел холст: записи нет
  const t = targetOf(rec.d); if (!t) return null;
  const before = strokeRect(rec), after = dirtyRectSnapshot(t.canvas, before.x, before.y, before.w, before.h);
  if (!after) return null;
  const created = rec.d.kind === 'paint' ? !rec.hadPaint : !rec.hadMask.has(rec.d.layer.id);
  return pushRasterPair(rec.d, rec.label, before, after, created);
}
function canvasUndoBefore(d) { const t = targetOf(d); return dirtyRectSnapshot(t.canvas, 0, 0, t.canvas.width, t.canvas.height); }
function canvasUndoAfter(d, label, before, created) {
  const after = canvasUndoBefore(d);
  if (S.paint) S.paint.img = null;
  return pushRasterPair(d, label, before, after, created);
}
// Ctrl+Z/Y идут в общую историю: мазки, слои, части, точки и замена изображения отменяются в одном порядке
function undoRedo(redo) {
  const p = redo ? hist.redo() : hist.undo();
  p.then((e) => { status(e ? `${redo ? 'Повторено' : 'Отменено'}: ${e.label}` : (redo ? 'Повторять нечего' : 'Отменять нечего')); },
    error => appToast(error.message, 'err', 9000));
  return p;
}
// Окно истории: список правок, переход кликом, отмена и повтор. Перерисовывается по подписке,
// а не по кадру: список из ста строк не должен мешать мазку.
function renderHist() {
  const win = $('#histWin'); if (!win || win.style.display === 'none') return;
  const box = $('#histList'), rows = hist.list();
  box.textContent = '';
  if (!rows.length) { const d = document.createElement('div'); d.className = 'histEmpty'; d.textContent = 'Правок пока нет: мазок, слой, часть или точка появится здесь.'; box.appendChild(d); }
  for (const r of rows) {
    const row = document.createElement('div');
    row.className = 'histRow' + (r.active ? ' on' : '') + (r.i === hist.at ? ' cur' : '');
    row.dataset.i = String(r.i);
    row.title = (r.active ? 'Выполнено. ' : 'Отменено. ') + 'Клик — перейти к этому состоянию.';
    const n = document.createElement('span'); n.className = 'histN'; n.textContent = String(r.i + 1);
    const t = document.createElement('span'); t.className = 'histT'; t.textContent = r.label + (r.packed ? ' · сжато' : '');
    const ts = document.createElement('span'); ts.className = 'histTs'; ts.textContent = new Date(r.ts).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    row.append(n, t, ts);
    row.addEventListener('click', () => { hist.jumpTo(r.i).then((e) => { status(e ? `Переход: ${e.label}` : 'Состояние не изменилось'); renderHist(); }); });
    box.appendChild(row);
  }
  const cur = box.querySelector('.cur');
  if (cur) { const cr = cur.getBoundingClientRect(), br = box.getBoundingClientRect(); if (cr.top < br.top || cr.bottom > br.bottom) box.scrollTop += cr.top - br.top - (br.height - cr.height) / 2; }
  const st = hist.stats();
  $('#histMem').textContent = `${(st.bytes / 1048576).toFixed(1)} МБ · горячих ${st.hot}/${st.hotLimit} · сжатых ${st.packed} · ${st.entries}/${st.cap}`;
  $('#histUndo').disabled = !hist.canUndo(); $('#histRedo').disabled = !hist.canRedo();
}
const histFloat = floatingWindow($('#histWin'), $('#histHead'));
function toggleHist(force) {
  const win = $('#histWin'), open = force === undefined ? win.style.display === 'none' : !!force;
  win.style.display = open ? 'flex' : 'none';
  $('#tbHist').classList.toggle('on', open);
  if (open) {
    renderHist();
    const r = canvas.getBoundingClientRect(); histFloat.place(r.right - win.offsetWidth - 16, r.top + 56);
  }
}
function wireHist() {
  $('#tbHist').addEventListener('click', () => toggleHist());
  $('#histClose').addEventListener('click', () => toggleHist(false));
  $('#histUndo').addEventListener('click', () => undoRedo(false));
  $('#histRedo').addEventListener('click', () => undoRedo(true));
  hist.subscribe(renderHist);
}
function pickColor(e) {      // пипетка: цвет с модели под курсором (Alt+клик в режиме кисти)
  const h = hitAt(e); if (!h || !h.uv) return;
  const N = baker.res, px = new Uint8Array(4);
  renderer.readRenderTargetPixels(baker.displayRT, Math.min(N - 1, Math.floor(h.uv.x * N)), Math.min(N - 1, Math.floor(h.uv.y * N)), 1, 1, px);
  const hex = '#' + [px[0], px[1], px[2]].map((v) => v.toString(16).padStart(2, '0')).join('');
  S.brush.color = hex; $('#bColor').value = hex; status('Цвет взят с модели: ' + hex);
}
function paintColorAt(uv, Rpx) {
  if (S.paint) S.paint.img = null;
  const P2 = ensurePaint(), g = P2.canvas.getContext('2d'), R = Rpx || S.brush.r, x = uv.x * 2048, y = uv.y * 2048;
  const hex = S.brush.color || '#d9a08c', rgb = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const unpaint = S.mode === 'unpaint';
  strokeSave(P2.canvas, x - R, y - R, R * 2, R * 2);
  g.globalCompositeOperation = unpaint ? 'destination-out' : 'source-over';
  const col = unpaint ? '0,0,0' : rgb.join(',');
  const gr = g.createRadialGradient(x, y, R * S.brush.hard, x, y, R);
  gr.addColorStop(0, `rgba(${col},${S.brush.strength})`); gr.addColorStop(1, `rgba(${col},0)`);
  g.fillStyle = gr; g.beginPath(); g.arc(x, y, R, 0, Math.PI * 2); g.fill();
  g.globalCompositeOperation = 'source-over';
  P2.tex.needsUpdate = true; P2.dirty = true; scheduleBake(40);
}
// Размытие сквозь все слои по ПОВЕРХНОСТИ модели, а не по развёртке: участок под кистью рисуется с текущей камеры (атлас со всеми слоями), размывается на экране,
// а результат переносится обратно в текстуру по карте UV того же кадра. Поэтому размытие идёт через швы и границы островов, как будто красишь саму модель.
// Результат ложится на слой докраски (мягкая маска кисти), исходные слои не меняются; Ctrl+Z отменяет мазок.
const SM = { uvMat: null, flatMat: null, guideMat: null, blurMat: null, stamp: null, id: 1, lastPoint: null, pending: null, raf: 0, rts: null, M: 384, warmed: false };
function brushScreenR() {      // радиус кисти в пикселях экрана (размер задан в мм на модели)
  const r = canvas.getBoundingClientRect(), dist = camera.position.distanceTo(controls.target), frameH = 2 * dist * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2);
  return Math.max(3, (S.brush.r * 0.0004) / frameH * r.height);
}
// Буферы кадрового тайла выделяются один раз и переиспользуются: раньше каждый даб создавал и уничтожал три RT.
function smoothRTs() {
  if (SM.rts) return SM.rts;
  const M = SM.M, opt = (type, cs, depth) => { const t = new THREE.WebGLRenderTarget(M, M, { type, format: THREE.RGBAFormat, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, depthBuffer: !!depth }); if (cs) t.texture.colorSpace = cs; return t; };
  SM.rts = { c: opt(THREE.UnsignedByteType, THREE.SRGBColorSpace, true), u: opt(THREE.FloatType, null, true), g: opt(THREE.FloatType, null, true), h: opt(THREE.UnsignedByteType), v: opt(THREE.UnsignedByteType) };
  return SM.rts;
}
const FS_SMOOTH = /* glsl */`
precision highp float;
varying vec2 vUv;
uniform sampler2D tCol; uniform sampler2D tGuide; uniform sampler2D tUv;
uniform vec2 uTexel; uniform float uRadius; uniform float uHorizontal; uniform float uIsFirst;
uniform float uRangeSigma; uniform float uNormalSigma; uniform float uEdgeRound; uniform float uEdgePreserve;
vec3 toSRGB(vec3 c){ return mix(12.92 * c, 1.055 * pow(max(c, vec3(0.0)), vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c)); }
void main(){
  vec4 cu = texture2D(tUv, vUv); vec4 cg = texture2D(tGuide, vUv); vec4 cc = texture2D(tCol, vUv);
  vec3 col0 = uIsFirst > 0.5 ? toSRGB(cc.rgb) : cc.rgb;
  if (cu.a < 0.5 || cc.a < 0.03 || !(cg.a > 0.0)) { gl_FragColor = vec4(col0, cc.a); return; }
  float z0 = cg.a; vec3 n0 = cg.rgb * 2.0 - 1.0;
  float stride = max(1.0, uRadius / 16.0);      // 33 выборки растягиваются на весь радиус: широкое ядро без сотни тапов
  float FR = uEdgeRound * uRadius;
  float rs = mix(10.0, uRangeSigma, uEdgePreserve);      // 0 = поперёк швов: цвет не бережём; геометрию (нормаль/глубину) бережём всегда, иначе смесь лезет через просвет на соседнюю ногу
  float ns = uNormalSigma;
  float ndMin = 0.55;
  float zTol = max(0.002, z0 * 0.012);
  float sw = 0.0, sa = 0.0, covSum = 0.0, covN = 0.0; vec3 sc = vec3(0.0);
  for (int o = -16; o <= 16; o++) {
    float off = float(o) * stride;
    vec2 uv = vUv + (uHorizontal > 0.5 ? vec2(off, 0.0) : vec2(0.0, off)) * uTexel;
    vec4 qu = texture2D(tUv, uv); vec4 qg = texture2D(tGuide, uv); vec4 qc = texture2D(tCol, uv);
    if (abs(off) <= FR) { covSum += qu.a; covN += 1.0; }
    if (qu.a < 0.5 || qc.a < 0.5 || !(qg.a > 0.0)) continue;      // полупрозрачная тёмная кромка силуэта не даёт цвет в смесь
    float dz = abs(qg.a - z0);
    if (dz > zTol) continue;
    float nd = dot(qg.rgb * 2.0 - 1.0, n0);
    if (nd < ndMin) continue;
    vec3 qcol = uIsFirst > 0.5 ? toSRGB(qc.rgb) : qc.rgb;
    vec3 dc = qcol - col0;
    float w = exp(-(off * off) / (2.0 * uRadius * uRadius)) * exp(-dot(dc, dc) / (2.0 * rs * rs))
            * exp(-dz / zTol) * exp(-(1.0 - nd) / ns) * qc.a;
    sw += w; sc += qcol * w; sa += qc.a * w;
  }
  vec3 outc = sw > 1e-6 ? sc / sw : col0;
  float outa = sw > 1e-6 ? sa / sw : cc.a;
  float feather = covN > 0.0 ? covSum / covN : cu.a;      // мягкий край: альфа стремится к локальному покрытию
  outa = mix(outa, outa * feather, uEdgeRound);
  gl_FragColor = vec4(outc, outa);
}`;
function smoothAtView(cam, cx, cy, rc, warm = false) {
  const R = brushScreenR(), M = SM.M, rt = smoothRTs();
  if (!SM.uvMat) {
    SM.uvMat = new THREE.ShaderMaterial({ side: THREE.DoubleSide, vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }', fragmentShader: 'varying vec2 vUv; void main(){ gl_FragColor = vec4(vUv, 1.0, 1.0); }' });
    SM.flatMat = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide });
    SM.guideMat = new THREE.ShaderMaterial({ side: THREE.DoubleSide,
      vertexShader: 'varying vec3 vViewPos; varying vec3 vViewNormal; void main(){ vec4 p = modelViewMatrix * vec4(position, 1.0); vViewPos = p.xyz; vViewNormal = normalize(normalMatrix * normal); gl_Position = projectionMatrix * p; }',
      fragmentShader: 'varying vec3 vViewPos; varying vec3 vViewNormal; void main(){ gl_FragColor = vec4(normalize(vViewNormal) * 0.5 + 0.5, -vViewPos.z); }' });
    SM.blurMat = new THREE.ShaderMaterial({ vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }', fragmentShader: FS_SMOOTH, depthTest: false, depthWrite: false,
      uniforms: { tCol: { value: null }, tGuide: { value: null }, tUv: { value: null }, uTexel: { value: new THREE.Vector2() }, uRadius: { value: 5 }, uHorizontal: { value: 1 }, uIsFirst: { value: 1 }, uRangeSigma: { value: 42 / 255 }, uNormalSigma: { value: 0.22 }, uEdgeRound: { value: 0.5 }, uEdgePreserve: { value: 0 } } });
  }
  updateClipSide();
  SM.flatMat.map = baker.displayRT.texture; SM.flatMat.needsUpdate = true;
  const ccol = renderer.getClearColor(new THREE.Color()).clone(), calpha = renderer.getClearAlpha(), oldMat = modelScene.overrideMaterial, bg = modelScene.background;
  const bufU = new Float32Array(M * M * 4), bl = new Uint8Array(M * M * 4);
  try {
    cam.setViewOffset(rc.width, rc.height, cx - R, cy - R, 2 * R, 2 * R);
    modelScene.background = null; renderer.setClearColor(0x000000, 0); renderer.clippingPlanes = clipPlanes(S.through ? S.through.clip : clipPlaneNow());
    head.visible = false;
    modelScene.overrideMaterial = SM.flatMat; renderer.setRenderTarget(rt.c); renderer.clear(true, true, true); renderer.render(modelScene, cam);
    modelScene.overrideMaterial = SM.uvMat; renderer.setRenderTarget(rt.u); renderer.clear(true, true, true); renderer.render(modelScene, cam);
    modelScene.overrideMaterial = SM.guideMat; renderer.setRenderTarget(rt.g); renderer.clear(true, true, true); renderer.render(modelScene, cam);
    // билатерал на GPU: два сепарабельных прохода; нормали/глубина/покрытие читаются шейдером, на CPU их не выгружаем
    const radius = Math.max(2, Math.min(48, Math.round((S.brush.blur ?? 0.6) * 48)));   // ширина полосы размытия в текселях тайла (до ~1/4 кисти)
    const u = SM.blurMat.uniforms;
    u.uTexel.value.set(1 / M, 1 / M); u.uRadius.value = radius; u.uEdgeRound.value = S.brush.edgeRound ?? 0.5;
    u.uEdgePreserve.value = S.brush.crossSeam ? 0 : 1;      // поперёк швов = не беречь цвет/нормали на стыке
    u.tGuide.value = rt.g.texture; u.tUv.value = rt.u.texture;
    u.tCol.value = rt.c.texture; u.uHorizontal.value = 1; u.uIsFirst.value = 1; baker._quad(SM.blurMat, rt.h);
    u.tCol.value = rt.h.texture; u.uHorizontal.value = 0; u.uIsFirst.value = 0; baker._quad(SM.blurMat, rt.v);
    if (warm) { renderer.getContext().finish(); return; }      // прогрев: компиляция шейдеров и RT без записи в атлас
    renderer.readRenderTargetPixels(rt.v, 0, 0, M, M, bl);
    renderer.readRenderTargetPixels(rt.u, 0, 0, M, M, bufU);
  } finally {
    cam.clearViewOffset(); cam.updateProjectionMatrix(); modelScene.overrideMaterial = oldMat; modelScene.background = bg; head.visible = true;
    renderer.clippingPlanes = []; renderer.setRenderTarget(null); renderer.setClearColor(ccol, calpha);
  }
  // перенос в текстуру
  const P2 = ensurePaint(), N2 = 2048;
  if (!P2.img || P2.imgFor !== P2.canvas) { P2.img = P2.canvas.getContext('2d').getImageData(0, 0, N2, N2); P2.imgFor = P2.canvas; }
  if (!SM.stamp) SM.stamp = new Int32Array(N2 * N2);
  const id = SM.id++, d = P2.img.data, T = 128, tiles = new Set(), Rm = M / 2; let wrote = 0;
  for (let y = 0; y < M; y++) for (let x = 0; x < M; x++) {
    const i = (y * M + x) * 4; if (bufU[i + 3] < 0.5) continue;                               // нет геометрии
    const dx = x + 0.5 - Rm, dy = (M - 1 - y) + 0.5 - Rm, rr = Math.hypot(dx, dy) / Rm; if (rr >= 1) continue;       // вне круга кисти
    const j = (y * M + x) * 4, ba = bl[j + 3]; if (ba < 8) continue;
    const uu = bufU[i], vv = bufU[i + 1], tx = Math.min(N2 - 1, Math.max(0, Math.floor(uu * N2))), ty = Math.min(N2 - 1, Math.max(0, Math.floor(vv * N2))), tk = ty * N2 + tx;
    if (SM.stamp[tk] === id) continue; SM.stamp[tk] = id;
    const h = S.brush.hard, f = rr <= h ? 1 : 1 - (rr - h) / Math.max(1e-6, 1 - h), a = S.brush.strength * Math.max(0, Math.min(1, f)) * (ba / 255);
    const o = tk * 4, pa = d[o + 3] / 255, na = a + pa * (1 - a);
    if (na < 1e-4) continue;
    d[o] = (bl[j] * a + d[o] * pa * (1 - a)) / na; d[o + 1] = (bl[j + 1] * a + d[o + 1] * pa * (1 - a)) / na; d[o + 2] = (bl[j + 2] * a + d[o + 2] * pa * (1 - a)) / na; d[o + 3] = na * 255;
    tiles.add(Math.floor(ty / T) * 100 + Math.floor(tx / T)); wrote++;
  }
  if (!wrote) return;
  for (const k of tiles) strokeSave(P2.canvas, (k % 100) * T, Math.floor(k / 100) * T, T, T);      // холст ещё прежний: перенос в текстуру ниже
  const g = P2.canvas.getContext('2d'); g.globalCompositeOperation = 'source-over';
  for (const k of tiles) { const ty = Math.floor(k / 100), tx = k % 100; g.putImageData(P2.img, 0, 0, tx * T, ty * T, T, T); }
  P2.tex.needsUpdate = true; P2.dirty = true; scheduleBake(60);
}
// ---- симметрия для любого инструмента кисти: тот же мазок ложится на зеркальное место модели (через плоскость X=0)
const mirrorRay = new THREE.Raycaster();
function mirrorHit(h) {
  const p = h.point.clone(); p.x = -p.x;
  const n = h.face.normal.clone().transformDirection(h.object.matrixWorld); n.x = -n.x;
  const sizeM = S.brush.r * 0.0004;
  if (Math.abs(h.point.x) * 2 < sizeM * 0.5) return null;                // на самой оси симметрии второй мазок не нужен
  mirrorRay.set(p.clone().addScaledVector(n, 0.05), n.clone().negate());
  return mirrorRay.intersectObjects(meshes.filter((m) => m.visible), false)[0] || null;
}
function mirrorCamera() {      // камера, отражённая через X=0 (правая ось переворачивается, чтобы остаться правосторонней): кадр зеркален, но карта UV та же
  camera.updateMatrixWorld(true); const m = camera.matrixWorld.elements, c2 = new THREE.PerspectiveCamera(camera.fov, camera.aspect, camera.near, camera.far);
  const M = new THREE.Matrix4().fromArray([m[0], -m[1], -m[2], 0, -m[4], m[5], m[6], 0, -m[8], m[9], m[10], 0, -m[12], m[13], m[14], 1]);
  M.decompose(c2.position, c2.quaternion, c2.scale); c2.updateMatrixWorld(true); return c2;
}
// Дабы копятся и разбираются не чаще одного раза за кадр: pointermove может сыпаться чаще развёртки,
// раньше каждый event запускал тяжёлый даб и они складывались в лаг. Интерполяция мазка сохраняется.
function smoothStrokeTo(point, rc) {
  const prev = SM.lastPoint, dx = prev ? point.x - prev.x : 0, dy = prev ? point.y - prev.y : 0;
  const distance = Math.hypot(dx, dy); if (prev && distance < 0.5) { SM.lastPoint = point; return; }
  const spacing = Math.max(1, brushScreenR() * 1.5), steps = prev ? Math.max(1, Math.ceil(distance / spacing)) : 1;
  for (let i = 1; i <= steps; i++) {
    const t = i / steps, x = prev ? prev.x + dx * t : point.x, y = prev ? prev.y + dy * t : point.y;
    smoothAtView(camera, x, y, rc);
    if (S.symmetry) {
      const h = hitAt({ clientX: rc.left + x, clientY: rc.top + y }), mh = h && mirrorHit(h);
      if (mh) { const c2 = mirrorCamera(), v = mh.point.clone().project(c2); smoothAtView(c2, (v.x * 0.5 + 0.5) * rc.width, (-v.y * 0.5 + 0.5) * rc.height, rc); }
    }
  }
  SM.lastPoint = point;
}
function drainSmooth() {
  SM.raf = 0;
  const point = SM.pending; SM.pending = null;
  if (!point) return;
  smoothStrokeTo(point, canvas.getBoundingClientRect());
  if (SM.pending) SM.raf = requestAnimationFrame(drainSmooth);
}
function smoothAtScreen(e) {
  const rc = canvas.getBoundingClientRect();
  SM.pending = { x: e.clientX - rc.left, y: e.clientY - rc.top };
  if (!SM.raf) SM.raf = requestAnimationFrame(drainSmooth);
}
function flushSmooth(e) {      // конец мазка: разобрать остаток синхронно, чтобы последний даб не потерялся
  if (SM.raf) { cancelAnimationFrame(SM.raf); SM.raf = 0; }
  if (e) { const rc = canvas.getBoundingClientRect(); SM.pending = { x: e.clientX - rc.left, y: e.clientY - rc.top }; }
  drainSmooth(); SM.lastPoint = null;
}
// Первый даб иначе платит компиляцию шейдеров и выделение RT (~сотни мс) прямо посреди мазка.
// Греем один раз заранее (при старте и при выборе инструмента), чтобы сам мазок шёл ровно.
function warmSmooth() {
  if (SM.warmed || !baker) return;
  SM.warmed = true;
  const rc = canvas.getBoundingClientRect();
  smoothAtView(camera, rc.width / 2, rc.height / 2, rc, true);
}
function dabAt(h) {      // один мазок кисти, ластика или «вернуть» в точке попадания h
  if (!h || !h.uv) return;
  if (S.mode === 'paint' || S.mode === 'unpaint') { paintColorAt(h.uv, brushRadiusPx(h)); return; }
  const L = S.layers[S.sel]; if (!L) return;
  ensureMask(L);
  const g = L.maskCanvas.getContext('2d'), R = brushRadiusPx(h), x = h.uv.x * 2048, y = h.uv.y * 2048;
  const col = S.mode === 'erase' ? '0,0,0' : '255,255,255';
  strokeSave(L.maskCanvas, x - R, y - R, R * 2, R * 2);
  const gr = g.createRadialGradient(x, y, R * S.brush.hard, x, y, R);
  gr.addColorStop(0, `rgba(${col},${S.brush.strength})`); gr.addColorStop(1, `rgba(${col},0)`);
  g.fillStyle = gr; g.beginPath(); g.arc(x, y, R, 0, Math.PI * 2); g.fill();
  L.maskTex.needsUpdate = true; scheduleBake(40);
}
function paintAt(e) {
  if (S.mode === 'smooth') { smoothAtScreen(e); return; }
  const h = hitAt(e); if (!h) return;
  dabAt(h);
  if (S.symmetry) { const m = mirrorHit(h); if (m) dabAt(m); }
}
let alDrag = null;
canvas.addEventListener('pointerdown', (e) => {
  if (tc.axis || tc.dragging) return;      // тянут ручку сечения
  if (e.button !== 0) return;      // правая и средняя кнопки остаются за камерой (облёт и сдвиг), даже когда выбрана кисть
  if (S.alignMode) { alDrag = { x: e.clientX, y: e.clientY }; try { canvas.setPointerCapture(e.pointerId); } catch (_) {} return; }
  down = { x: e.clientX, y: e.clientY };
  if ((S.mode === 'paint' || S.mode === 'unpaint') && e.altKey) { pickColor(e); return; }
  if (S.mode === 'erase' || S.mode === 'restore' || S.mode === 'paint' || S.mode === 'unpaint' || S.mode === 'smooth') {
    if (S.mode === 'smooth') realPaint(); strokeBegin();
    painting = true; if (S.mode === 'smooth') SM.lastPoint = null; try { canvas.setPointerCapture(e.pointerId); } catch (_) {} paintAt(e);
  }
});
canvas.addEventListener('pointermove', (e) => {
  if (alDrag && S.alignMode) {      // тащим картинку слоя; модель и вид стоят на месте. Shift + по горизонтали = поворот
    const L = S.layers[S.sel], W = $('#frame').clientWidth || 800, dx = e.clientX - alDrag.x, dy = e.clientY - alDrag.y; alDrag.x = e.clientX; alDrag.y = e.clientY;
    if (L) { if (e.shiftKey) L.alignRot = (L.alignRot || 0) + dx * 0.05; else { L.alignX = (L.alignX || 0) + dx / W; L.alignY = (L.alignY || 0) - dy / W; } syncAlignUI(); }
    return;
  }
  if (painting) paintAt(e);
});
// круг вокруг курсора показывает реальный размер кисти (в мм на модели); Ctrl+колесо меняет размер, [ и ] тоже
const BRUSH_MODES = new Set(['erase', 'restore', 'paint', 'unpaint', 'smooth']);
function updateBrushRing(e) {
  const ring = $('#brushRing'); if (!ring) return;
  if (!BRUSH_MODES.has(S.mode) || S.alignMode || !e) { ring.style.display = 'none'; return; }
  const rc = canvas.getBoundingClientRect(), R = brushScreenR(), h = Math.max(0, Math.min(0.95, S.brush.hard)) * R;
  ring.style.display = 'flex'; ring.style.left = (e.clientX - rc.left) + 'px'; ring.style.top = (e.clientY - rc.top) + 'px';
  ring.style.width = ring.style.height = (2 * R) + 'px';
  $('#brushRingIn').style.width = $('#brushRingIn').style.height = (2 * h) + 'px';
}
function setBrushSize(r) { S.brush.r = Math.max(6, Math.min(600, r)); $('#bR').value = S.brush.r; $('#bRV').textContent = Math.round(S.brush.r); }
canvas.addEventListener('pointermove', updateBrushRing);
canvas.addEventListener('pointerleave', () => { const r = $('#brushRing'); if (r) r.style.display = 'none'; });
canvas.addEventListener('wheel', (e) => {      // Ctrl+колесо в режиме кисти = размер кисти (обычное колесо = приближение камеры)
  if (!BRUSH_MODES.has(S.mode) || S.alignMode || !e.ctrlKey) return; e.preventDefault();
  setBrushSize(S.brush.r * Math.exp(-e.deltaY * 0.0012)); updateBrushRing(e);
}, { passive: false });
canvas.addEventListener('wheel', (e) => {      // колесо в режиме сопоставления = масштаб картинки (вид не двигается)
  if (!S.alignMode) return; e.preventDefault();
  const L = S.layers[S.sel]; if (!L) return; L.alignZoom = Math.min(1.5, Math.max(0.6, (L.alignZoom || 1) * Math.exp(-e.deltaY * 0.0002))); syncAlignUI();      // ≈2% за щелчок колеса
}, { passive: false });
canvas.addEventListener('contextmenu', (e) => e.preventDefault());
canvas.addEventListener('pointerup', (e) => {
  if (e.button !== 0) return;
  if (tc.axis) { down = null; return; }
  if (alDrag) { alDrag = null; markDirty(900); return; }
  if (painting) {
    if (S.mode === 'smooth') { flushSmooth(e); }
    painting = false;
    strokeEnd();
    if (S.mode === 'paint' || S.mode === 'unpaint' || S.mode === 'smooth') { if (S.paint) { S.paint.dirty = true; AS.dirty = true; AS.rev++; clearTimeout(AS.timer); AS.timer = setTimeout(autosave, 1200); } updatePaintShare(); return; }
    const Lp = S.layers[S.sel]; if (Lp && Lp.maskCanvas) { Lp.maskDirty = true; markDirty(1200); if (!/· маска/.test(($(`#layers .layer[data-lid="${Lp.id}"] .lt span`) || {}).textContent || '')) renderLayers(); } return;
  }
  if (S.mode === 'point' && down && Math.hypot(e.clientX - down.x, e.clientY - down.y) < 5) {
    const h = hitAt(e);
    if (h) {
      recordViewZone('Зона: точка на модели', () => {
        S.zone.point.copy(h.point); S.zone.set = true; updateZoneVisual();
        flyTo(h.point, distForFrame(S.zone.size * FRAME_MARGIN));
      });
      status(`Точка интереса: ${h.object.name}. Облёт: левая кнопка мыши, колесо: приближение, правая: сдвиг.`);
    }
  }
  if (S.mode === 'orbit' && down && Math.hypot(e.clientX - down.x, e.clientY - down.y) < 5) selectPart(pickPartAt(e.clientX, e.clientY));      // клик без облёта = выбрать часть
});

// ---------------------------------------------------------------- интерфейс
// В режимах кисти левая кнопка рисует: ПКМ вращает, СКМ двигает, обычное колесо приближает, Ctrl+колесо меняет размер кисти.
function configControls(m = S.mode) {
  const brush = BRUSH_MODES.has(m);
  controls.enabled = !S.alignMode;
  controls.mouseButtons = brush ? { LEFT: null, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.ROTATE } : { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN };
  controls.enableZoom = true;
}
window.addEventListener('keydown', (e) => { if (e.key === 'Control' && BRUSH_MODES.has(S.mode)) controls.enableZoom = false; });
window.addEventListener('keyup', (e) => { if (e.key === 'Control' && BRUSH_MODES.has(S.mode)) controls.enableZoom = true; });
// Разрез: зажатый Ctrl временно меняет режим ручек плоскости (двигать↔вращать), отпускание возвращает прежний.
let clipModeBeforeCtrl = null;
window.addEventListener('keydown', (e) => {
  if (e.key !== 'Control' || e.repeat || !S.clip.on || clipModeBeforeCtrl !== null) return;
  const t = e.target; if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
  clipModeBeforeCtrl = tc.mode; tc.setMode(tc.mode === 'rotate' ? 'translate' : 'rotate'); syncClipUI();
});
window.addEventListener('keyup', (e) => {
  if (e.key !== 'Control' || clipModeBeforeCtrl === null) return;
  tc.setMode(clipModeBeforeCtrl); clipModeBeforeCtrl = null; syncClipUI();
});
function setMode(m) {
  S.mode = m; if (m !== 'seams') UV?.leave();
  if (m === 'smooth') warmSmooth();
  document.querySelectorAll('[data-mode]').forEach((b) => b.classList.toggle('on', b.dataset.mode === m));
  configControls(m);
  canvas.style.cursor = m === 'point' || m === 'seams' ? 'crosshair' : BRUSH_MODES.has(m) ? 'none' : 'grab'; updateBrushRing(null);
  if (PAINT_MODES.has(m) && S.paintOn === false) { S.paintOn = true; renderLayers(); scheduleBake(10); status('Докраска была выключена — включила: кисть рисует в неё'); }
  syncToolTarget();
}
function syncZoneUI() {
  $('#zSize').value = S.zone.size; $('#zIn').value = S.zone.rIn; $('#zOut').value = S.zone.rOut; $('#zFall').checked = S.zone.fall;
  $('#zSizeV').textContent = S.zone.size.toFixed(2); $('#zInV').textContent = S.zone.rIn.toFixed(2); $('#zOutV').textContent = S.zone.rOut.toFixed(2);
  syncSliders();
}
function openLightbox(src, caption) {
  $('#lightboxImg').src = src;
  $('#lightboxCap').textContent = caption || '';
  $('#lightbox').style.display = 'flex';
}
function openLayerPreview(L) {
  const v = L.variants && L.variants.length ? L.variants[L.activeVariant ?? L.variants.length - 1] : null;
  const src = v && v.blob ? URL.createObjectURL(v.blob) : (L.image && L.image.image ? L.image.image.src : null);
  if (!src) { status(`У слоя «${L.name}» нет картинки`); return; }
  openLightbox(src, `«${L.name}» · ${v ? v.name : L.imageName || ''}`);
}
// ---- строка «Кисть» над слоями: слой докраски, который лежит поверх всех (кисть, «Размыть», «Стереть кисть», «Залить дыры»)
const PAINT_MODES = new Set(['paint', 'unpaint', 'smooth']);
function paintShare() {      // доля модели под докраской (альфа ≥ 50%), по карте покрытия 256² из последнего запекания стопкой
  if (!S.paint || !baker || !baker.cov256) return null;
  const c = document.createElement('canvas'); c.width = c.height = 256;      // ~2 мс: считается только при перерисовке списка
  const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(S.paint.canvas, 0, 0, 256, 256);
  const a = g.getImageData(0, 0, 256, 256).data; let cov = 0, n = 0;
  for (let p = 0; p < 256 * 256; p++) { if (!baker.cov256[p]) continue; cov++; if (a[p * 4 + 3] >= 128) n++; }
  return cov ? n / cov : 0;
}
function updatePaintShare() {      // подпись доли в строке «Кисть» без перерисовки списка
  const sp = $('#layers .paintRow .own'); if (!sp) return;
  const f = paintShare(); sp.textContent = !S.paint ? 'пусто' : f === null ? 'есть мазки' : f < 0.0005 ? 'пусто' : `на ${(f * 100).toFixed(f < 0.01 ? 1 : 0)}% модели`;
  const b = $('#layers .paintRow .pc'); if (b) b.disabled = !S.paint;
}
function clearPaintLayer() {
  if (!S.paint) { status('Докраски нет: кисть ничего не рисовала'); return; }
  const d = { kind: 'paint' }, before = canvasUndoBefore(d);
  S.paint.img = null; S.paint.canvas.getContext('2d').clearRect(0, 0, 2048, 2048); S.paint.tex.needsUpdate = true; S.paint.dirty = true;
  canvasUndoAfter(d, 'Докраска очищена', before, false);
  scheduleBake(10); markDirty(600); renderLayers(); status('Докраска кистью очищена целиком (Ctrl+Z вернёт)');
}
function renderPaintRow(box) {
  const d = document.createElement('div'), on = S.paintOn !== false, f = paintShare();
  d.className = 'layer paintRow' + (on ? '' : ' off') + (PAINT_MODES.has(S.mode) ? ' target' : '');
  d.title = 'Слой докраски лежит поверх всех слоёв. Сюда пишут «Кисть», «Размыть», «Стереть кисть» и «Залить дыры». Ластик и «Вернуть» сюда не пишут — они правят маску выбранного слоя.';
  d.innerHTML = `<span class="ln">✎</span><span class="sw" style="background:${S.brush.color || '#d9a08c'}"></span><div class="lt"><b>Кисть (докраска)</b><span>поверх всех слоёв</span>
    <span class="own">${!S.paint ? 'пусто' : f === null ? 'есть мазки' : f < 0.0005 ? 'пусто' : `на ${(f * 100).toFixed(f < 0.01 ? 1 : 0)}% модели`}</span></div>
    <label class="tg"><input type="checkbox" ${on ? 'checked' : ''}>вкл</label><button class="pc" ${S.paint ? '' : 'disabled'} title="Стереть всю докраску (Ctrl+Z вернёт)">очистить</button>`;
  const cb = d.querySelector('input');
  cb.addEventListener('click', (ev) => ev.stopPropagation());
  cb.addEventListener('change', (ev) => {
    const now = ev.target.checked, was = !now;
    const put = (v) => { S.paintOn = v; renderLayers(); scheduleBake(10); markDirty(); };
    put(now); hist.push(`Докраска ${now ? 'включена' : 'выключена'}`, () => put(was), () => put(now));
  });
  d.querySelector('.pc').addEventListener('click', (ev) => { ev.stopPropagation(); clearPaintLayer(); });
  d.addEventListener('click', () => { if (!PAINT_MODES.has(S.mode)) setMode('paint'); });
  box.appendChild(d);
}
// цель инструмента: подпись у курсора и на панели, рамка у строки-цели
function toolTarget(m = S.mode) {
  if (PAINT_MODES.has(m)) return { kind: 'paint', text: `${{ paint: 'кисть', unpaint: 'стереть кисть', smooth: 'размыть' }[m]} → докраска поверх всех`, hex: '#ffffff' };
  if (m === 'erase' || m === 'restore') {
    const L = S.layers[S.sel], v = m === 'erase' ? 'ластик' : 'вернуть';
    return L ? { kind: 'layer', L, text: `${v} → ${L.name}`, hex: layerHex(L) } : { kind: 'none', text: `${v} → слой не выбран`, hex: '#d28a5f' };
  }
  return null;
}
function syncToolTarget() {
  const t = toolTarget();
  const tag = $('#brushTag'); if (tag) { tag.textContent = t ? t.text : ''; tag.style.setProperty('--lc', t ? t.hex : '#fff'); }
  const tt = $('#toolTarget'); if (tt) { tt.style.display = t ? '' : 'none'; tt.textContent = t ? t.text : ''; tt.style.setProperty('--lc', t ? t.hex : '#fff'); }
  document.querySelectorAll('#layers .layer').forEach((row) => {
    const isPaint = row.classList.contains('paintRow');
    row.classList.toggle('target', !!t && (isPaint ? t.kind === 'paint' : t.kind === 'layer' && row.dataset.lid === String(t.L.id)));
  });
}
// «Авто-стык» (seam.js): в маску слоя L записывается, где ему уступить слоям под ним — шов идёт там, где картинка слоя
// и материал под ним ближе всего по цвету. Где под слоем никого нет — слой красит; где видит вскользь или у края кадра —
// уступает. Маска слоя считается заново (прежние мазки ластика по этому слою заменяются), отмена — Ctrl+Z.
// opts: { W (сетка расчёта, по умолчанию 512), dryRun (только посчитать), uYield, uCore, lambda, mu, kappa }
function autoSeam(L = S.layers[S.sel], opts = {}) {
  if (!L || !L.image) { status('Авто-стык: выбери слой с картинкой'); return null; }
  if (S.blend !== 'stack') { status('Авто-стык работает при сведении стопкой'); return null; }
  if (L.proj === 'cyl' && L.cyl) { status('Авто-стык пока только для плоской проекции'); return null; }
  const i = S.layers.indexOf(L), below = S.layers.slice(i + 1).filter((l) => l.enabled && l.image);
  if (!below.length) { status(`Под «${L.name}» нет включённых слоёв с картинкой: стыковать не с чем`); return null; }
  const t0 = performance.now(), W = opts.W || 512;
  if (S.harmonize) updateColorGains();
  const D = baker.seamInputs({ ...layerDesc(L), mask: null }, below.map(layerDesc), W, { islands: S.stack.islands, tone: S.stack.tone, seam: S.stack.seam });
  const { label, stats } = seamCut(D, opts);
  stats.ms = Math.round(performance.now() - t0); stats.layer = L.name; stats.below = below.map((l) => l.name);
  if (opts.dryRun) { scheduleBake(10); return stats; }
  // метки → маска 2048: уступить = чёрное; пустые тексели вне островов берут метку соседа, чтобы на краю острова не было каймы
  const c = document.createElement('canvas'); c.width = c.height = W;
  const g = c.getContext('2d'), im = g.createImageData(W, W), lab = new Uint8Array(label);
  for (let pass = 0; pass < 3; pass++) {
    const prev = new Uint8Array(lab);
    for (let p = 0; p < W * W; p++) {
      if (prev[p] || D.ids[p]) continue;
      const x = p % W; let v = 0;
      if (x > 0 && prev[p - 1]) v = prev[p - 1]; else if (x < W - 1 && prev[p + 1]) v = prev[p + 1]; else if (p >= W && prev[p - W]) v = prev[p - W]; else if (p + W < W * W && prev[p + W]) v = prev[p + W];
      lab[p] = v;
    }
  }
  for (let p = 0; p < W * W; p++) { const v = lab[p] === 2 ? 0 : 255; im.data[p * 4] = im.data[p * 4 + 1] = im.data[p * 4 + 2] = v; im.data[p * 4 + 3] = 255; }
  g.putImageData(im, 0, 0);
  const hadMask = !!L.maskCanvas; ensureMask(L);
  const d = { kind: 'mask', layer: L }, before = canvasUndoBefore(d), mg = L.maskCanvas.getContext('2d');
  mg.imageSmoothingEnabled = true; mg.imageSmoothingQuality = 'high'; mg.globalCompositeOperation = 'copy'; mg.drawImage(c, 0, 0, 2048, 2048); mg.globalCompositeOperation = 'source-over';
  L.maskTex.needsUpdate = true; L.maskDirty = true;
  canvasUndoAfter(d, `Авто-стык «${L.name}»`, before, !hadMask);
  scheduleBake(10); markDirty(900); renderLayers();
  const pc = (v) => (v * 100).toFixed(0) + '%';
  status(`Авто-стык «${L.name}»: красит ${pc(stats.kept)} своей области, уступает ${pc(stats.yielded)} нижним; разница цвета на стыке ${(stats.seamDiffBefore * 100).toFixed(1)} → ${(stats.seamDiff * 100).toFixed(1)} (в среднем по перекрытию ${(stats.overlapDiff * 100).toFixed(1)}) · ${stats.ms} мс. Поправить — ластик и «Вернуть», отменить — Ctrl+Z.`);
  return stats;
}
const LAND = initLanding({ S, $, renderer, overlay, camera, controls, baker: () => baker, layerDesc, draft: draftLayerFromView, sameView: findLayerForDraft, clip: () => clipPlaneNow(), radius: subjectRadius });
const PICTURE = initPictureTools({ S, THREE, baker: () => baker, layerDesc, bakeNow, renderLayerColor, renderLayerNormal, depthMetric, rgbaToBlob, replacePicture, status, toast: appToast });
function renderLayers() {
  const box = $('#layers'); box.innerHTML = '';
  renderPaintRow(box);
  // страницы вместо прокрутки: по 8 слоёв, выбранный слой всегда виден
  const PS = 8, pages = Math.max(1, Math.ceil(S.layers.length / PS));
  if (S._lastSel !== S.sel) { S._lastSel = S.sel; if (S.sel >= 0) S.layerPage = Math.floor(S.sel / PS); }
  S.layerPage = Math.min(Math.max(S.layerPage || 0, 0), pages - 1);
  S.layers.forEach((L, i) => {
    if (i < S.layerPage * PS || i >= (S.layerPage + 1) * PS) return;
    const d = document.createElement('div'); d.className = 'layer' + (i === S.sel ? ' sel' : S.multi.has(L.id) ? ' multi' : '') + (L.enabled ? '' : ' off');
    d.dataset.lid = String(L.id); d.draggable = true; d.style.setProperty('--lc', layerHex(L));
    d.innerHTML = `<span class="ln" title="место в стопке: 1 — главный (верхний)">${i + 1}</span><img src="${L.thumb}"><div class="lt"><b>${L.name}</b><span>${L.ortho ? 'орто' : 'перспектива'}${L.zone.use ? ' · зона' : ''}${L.clip ? ' · ✂ сечение' : ''}${L.maskCanvas ? ' · маска' : ''}</span>
      <span class="${L.image ? 'ok' : 'no'}">${L.image ? L.imageName : 'нет картинки'}${(() => { const v = L.variants && L.variants[L.activeVariant ?? L.variants.length - 1]; return v && Number.isFinite(v.iou) && v.iou < 0.9 ? ' · ⚠ силуэт ' + (v.iou * 100).toFixed(0) + '%' : ''; })()}</span>
      <span class="own"></span></div>
      ${L.genThumb ? `<img class="gt" title="Вариант изображения слоя" src="${L.genThumb}">` : ''}
      <label class="tg"><input type="checkbox" ${L.enabled ? 'checked' : ''}>вкл</label>
      <span class="mv"><button data-mv="-1" title="выше в стопке (главнее)">▲</button><button data-mv="1" title="ниже в стопке">▼</button></span>`;
    d.querySelectorAll('[data-mv]').forEach((b) => b.addEventListener('click', (ev) => { ev.stopPropagation(); moveLayer(i, parseInt(b.dataset.mv)); }));
    // перетаскивание строки = новое место в стопке (файл-картинку по-прежнему можно бросить на слой)
    d.addEventListener('dragstart', (ev) => { ev.dataTransfer.setData('text/x-layer', String(L.id)); ev.dataTransfer.effectAllowed = 'move'; d.classList.add('dragging'); });
    d.addEventListener('dragend', () => d.classList.remove('dragging'));
    // клик по миниатюре = превью, выделение не трогаем; двойной клик по строке определяем по времени, т.к. renderLayers пересоздаёт DOM
    d.querySelectorAll('img').forEach((im) => im.addEventListener('click', (ev) => { ev.stopPropagation(); openLayerPreview(L); }));
    d.addEventListener('click', (ev) => {
      const now = performance.now();
      const dbl = S._layerClick && S._layerClick.id === L.id && now - S._layerClick.t < 350;
      S._layerClick = { id: L.id, t: now };
      if (ev.ctrlKey || ev.metaKey) { if (S.multi.has(L.id)) S.multi.delete(L.id); else S.multi.add(L.id); S.sel = i; }
      else if (ev.shiftKey && S.sel >= 0) { const a = Math.min(S.sel, i), b = Math.max(S.sel, i); S.multi = new Set(S.layers.slice(a, b + 1).map((x) => x.id)); S.sel = i; }
      else { S.multi = new Set([L.id]); S.sel = i; }
      renderLayers(); if (S.viewMode !== 'result') scheduleBake(10);
      if (dbl) { S._layerClick = null; openLayerPreview(L); }
    });
    d.querySelector('input').addEventListener('click', (ev) => ev.stopPropagation());
    d.querySelector('input').addEventListener('change', (ev) => {
      const on = ev.target.checked, was = !on;
      const put = (v) => { L.enabled = v; renderLayers(); scheduleBake(10); markDirty(); };
      put(on);
      hist.push(`Слой ${on ? 'включён' : 'выключен'}: ${L.name}`, () => put(was), () => put(on));
    });
    d.addEventListener('dragover', (ev) => { ev.preventDefault(); d.classList.add('drop'); });
    d.addEventListener('dragleave', () => d.classList.remove('drop'));
    d.addEventListener('drop', (ev) => {
      ev.preventDefault(); ev.stopPropagation(); d.classList.remove('drop');
      const lid = ev.dataTransfer.getData('text/x-layer');
      if (lid) { const from = S.layers.findIndex((x) => String(x.id) === lid); if (from >= 0 && from !== i) setLayerIndex(from, i); return; }
      const f = ev.dataTransfer.files[0]; if (f) loadImage(L, f);
    });
    box.appendChild(d);
  });
  syncOwnLabels(); syncToolTarget();
  const hint = $('#stackHint');
  if (hint) hint.style.display = S.blend === 'stack' && S.layers.length > 1 ? '' : 'none';
  if (pages > 1) {
    const pg = document.createElement('div'); pg.className = 'pager';
    pg.innerHTML = `<button data-pg="-1" ${S.layerPage === 0 ? 'disabled' : ''}>◀</button><span>стр. ${S.layerPage + 1} из ${pages} · слоёв ${S.layers.length}</span><button data-pg="1" ${S.layerPage >= pages - 1 ? 'disabled' : ''}>▶</button>`;
    pg.querySelectorAll('[data-pg]').forEach((b) => b.addEventListener('click', () => { S.layerPage += parseInt(b.dataset.pg); renderLayers(); }));
    box.appendChild(pg);
  }
  const cur = S.layers[S.sel], selCount = S.layers.filter((l) => S.multi.has(l.id) || l === cur).length;
  const opt = $('#expSelOpt'); if (opt) opt.textContent = `Выбранные слои (${selCount})`;
  captureKit?.syncVariants();
  const L = S.layers[S.sel];
  $('#layerProps').style.display = L ? 'block' : 'none';
  if (L) {
    $('#lOpacity').value = L.opacity; $('#lPriority').value = L.priority; $('#lLimit').value = L.angleLimit; $('#lCore').value = L.angleCore;
    $('#lZoneUse').checked = L.zone.use;
    if (S.alignMode && L.image && S.through !== L) viewThrough(L);       // выбрал другой слой: камера и картинка переключаются сами
    $('#lOpacityV').textContent = L.opacity.toFixed(2); $('#lPriorityV').textContent = L.priority.toFixed(1);
    $('#lLimitV').textContent = L.angleLimit.toFixed(0); $('#lCoreV').textContent = L.angleCore.toFixed(0);
    syncAlignUI(); syncCylUI();
  }
  markDirty();
}
function syncSliders() { for (const f of sliderSync) f(); }
// Ползунок: значение меняется живо, но запись в истории одна на весь проход (от отжатия до отпускания).
function bindSlider(id, apply, histLabel = '') {
  const el = $(id), v = $(id + 'V');
  let prev = parseFloat(el.value), pass = null;
  sliderSync.push(() => { prev = parseFloat(el.value); pass = null; });
  const show = (x) => { if (v) v.textContent = x.toFixed(el.step.includes('.') ? (el.step.split('.')[1].length) : 0); };
  el.addEventListener('input', () => {
    const x = parseFloat(el.value); show(x);
    if (histLabel && pass === null) pass = prev;      // значение до прохода
    prev = x; apply(x);
  });
  if (!histLabel) return;
  el.addEventListener('change', () => {
    if (pass === null) return;
    const a = pass, b = parseFloat(el.value); pass = null;
    if (a === b) return;
    const put = (x) => { el.value = String(x); show(x); prev = x; apply(x); };
    hist.push(histLabel, () => put(a), () => put(b));
  });
}
function wire() {
  $('#lightbox').addEventListener('click', () => { $('#lightbox').style.display = 'none'; });
  window.addEventListener('keydown', (e) => { if (e.key === 'Escape') $('#lightbox').style.display = 'none'; });
  document.querySelectorAll('[data-mode]').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
  syncClipUI(); renderParts(); wireHist();
  $('#tbClip').addEventListener('click', () => { S.clip.on = !S.clip.on; if (S.clip.on) { clipInit(); tc.setMode('translate'); } syncClipUI(); if (S.clip.on) { showTab('cam'); status('Сечение включено. Перемещение выбрано; сдвиг по глубине доступен во вкладке «Камера».'); } markDirty(); });
  setBuildTitle();
  $('#partsAll').addEventListener('click', () => { setPartFlags(S.parts.map((p) => ({ key: p.key, show: true, bake: true })), 'Все части включены', { solo: null }); });
  $('#partsNone').addEventListener('click', () => { setPartFlags(S.parts.map((p) => ({ key: p.key, show: false })), 'Все части скрыты', { solo: null }); });
  $('#subjType').addEventListener('change', (e) => { S.subject.type = e.target.value; if (meshes.length) { computeSubject(); renderPOIs(); } markDirty(); });
  $('#poiAdd').addEventListener('click', rememberPOI);
  $('#modelPick').addEventListener('click', () => $('#modelFile').click());
  $('#emptyPick').addEventListener('click', () => $('#modelFile').click());
  $('#modelFile').addEventListener('change', (e) => { const f = e.target.files[0]; e.target.value = ''; if (f) loadModelFile(f).catch((er) => appToast('Не загрузилась модель: ' + er.message, 'err', 10000)); });
  $('#sessReset').addEventListener('click', () => newSession().catch(error => appToast(error.message, 'err', 9000)));
  bindSlider('#zSize', (x) => { S.zone.size = x; updateZoneVisual(); }, 'Зона: размер кадра');
  $('#zCyl').addEventListener('change', (e) => { const on = e.target.checked, was = S.zone.cyl !== false; const put = (v) => { S.zone.cyl = v; $('#zCyl').checked = v; updateZoneVisual(); }; put(on); hist.push(`Зона: цилиндр ${on ? 'включён' : 'выключен'}`, () => put(was), () => put(on)); });
  bindSlider('#zIn', (x) => { S.zone.rIn = x; updateZoneVisual(); }, 'Зона: внутренний радиус');
  bindSlider('#zOut', (x) => { S.zone.rOut = x; updateZoneVisual(); }, 'Зона: внешний радиус');
  $('#zFall').addEventListener('change', (e) => { const on = e.target.checked, was = !!S.zone.fall; const put = (v) => { S.zone.fall = v; $('#zFall').checked = v; updateZoneVisual(); }; put(on); hist.push(`Зона: спад ${on ? 'включён' : 'выключен'}`, () => put(was), () => put(on)); });
  $('#capture').addEventListener('click', captureLayer);
  // вкладки боковой панели: содержимое прокручивается внутри активной вкладки
  const tabButtons = [...document.querySelectorAll('[data-tabbtn]')];
  const showTab = (n) => {
    document.querySelectorAll('.tab').forEach((t) => {
      const active = t.dataset.tab === n;
      t.classList.toggle('active', active);
      t.setAttribute('aria-hidden', String(!active));
      if (active) t.scrollTop = 0;
    });
    tabButtons.forEach((b) => {
      const active = b.dataset.tabbtn === n;
      b.classList.toggle('on', active);
      b.setAttribute('aria-selected', String(active));
      b.tabIndex = active ? 0 : -1;
    });
    try { localStorage.setItem(scopedKey('fps.tab'), n); } catch (_) {}
  };
  tabButtons.forEach((b, i) => {
    b.addEventListener('click', () => showTab(b.dataset.tabbtn));
    b.addEventListener('keydown', (e) => {
      const next = e.key === 'ArrowRight' ? (i + 1) % tabButtons.length : e.key === 'ArrowLeft' ? (i + tabButtons.length - 1) % tabButtons.length : e.key === 'Home' ? 0 : e.key === 'End' ? tabButtons.length - 1 : -1;
      if (next < 0) return;
      e.preventDefault(); tabButtons[next].focus(); showTab(tabButtons[next].dataset.tabbtn);
    });
  });
  let t0 = 'cam'; try { t0 = localStorage.getItem(scopedKey('fps.tab')) || 'cam'; } catch (_) {}
  showTab(['cam', 'layers', 'gen', 'proj'].includes(t0) ? t0 : 'cam');
  window.showTab = showTab;
  { let tips = false; try { tips = localStorage.getItem(scopedKey('fps.tips')) === '1'; } catch (_) {}
    const apply = () => { document.body.classList.toggle('tips', tips); $('#tipsBtn').classList.toggle('on', tips); };
    apply(); $('#tipsBtn').addEventListener('click', () => { tips = !tips; try { localStorage.setItem(scopedKey('fps.tips'), tips ? '1' : '0'); } catch (_) {} apply(); }); }
  $('#paintSym').addEventListener('change', (e) => { S.symmetry = e.target.checked; });
  $('#holes').addEventListener('change', (e) => { S.holes = e.target.checked; scheduleBake(10); });
  $('#harmonize').addEventListener('change', (e) => { S.harmonize = e.target.checked; scheduleBake(10); markDirty(); });
  $('#qFill').addEventListener('click', () => { const r = fillHolesToPaint(); appToast(r.total ? `Залито дыр: ${r.filled} из ${r.total} текселей. Отмена: Ctrl+Z` : 'Дыр нет', r.total ? 'ok' : 'info', 8000); });
  $('#ring').addEventListener('click', () => { const k = $('#ringKind').value; if (CAM_SETS[k]) captureSet(k); else captureRing(parseInt($('#ringN').value), parseFloat(k.replace('ring', ''))); });
  $('#clipOn').addEventListener('change', (e) => { S.clip.on = e.target.checked; if (S.clip.on) { clipInit(); tc.setMode('translate'); } syncClipUI(); markDirty(); });
  $('#clipAxis').addEventListener('change', (e) => { if (e.target.value === 'free') return syncClipUI(); const wasOn = S.clip.on; clipInit(); setClipOrient(e.target.value); S.clip.on = true; if (!wasOn) tc.setMode('translate'); syncClipUI(); markDirty(); });
  $('#clipShow').addEventListener('change', (e) => { S.clip.show = e.target.checked; });
  $('#clipFlip').addEventListener('click', () => { const wasOn = S.clip.on; clipInit(); S.clip.flip = !S.clip.flip; S.clip.on = true; if (!wasOn) tc.setMode('translate'); syncClipUI(); });
  const setClipMode = (mode) => { tc.setMode(mode); syncClipUI(); };
  $('#clipMove').addEventListener('click', () => setClipMode('translate'));
  $('#clipRot').addEventListener('click', () => setClipMode('rotate'));
  $('#clipViewMove').addEventListener('click', () => setClipMode('translate'));
  $('#clipViewRotate').addEventListener('click', () => setClipMode('rotate'));
  $('#clipViewAlign').addEventListener('click', () => { clipInit(); setClipOrient('view'); S.clip.on = true; tc.setMode('translate'); syncClipUI(); markDirty(); });
  $('#clipOffset').addEventListener('input', (e) => setClipOffset(parseFloat(e.target.value)));
  $('#clipCenter').addEventListener('click', () => { const wasOn = S.clip.on; clipInit(); S.clip.pos = (S.zone.set ? S.zone.point : controls.target).toArray(); S.clip.on = true; if (!wasOn) tc.setMode('translate'); syncClipUI(); });
  $('#clipToLayer').addEventListener('click', () => { const c = clipPlaneNow(); const cur = S.layers[S.sel], list = S.layers.filter((l) => S.multi.has(l.id) || l === cur); if (!c) { status('Сначала включите сечение на вкладке «Камера».'); return; } list.forEach((l) => { l.clip = c; }); renderLayers(); scheduleBake(10); markDirty(); status(`Сечение задано слоям: ${list.length}. Оно действует при захвате и проекции.`); });
  $('#clipFromLayer').addEventListener('click', () => { const cur = S.layers[S.sel], list = S.layers.filter((l) => S.multi.has(l.id) || l === cur); list.forEach((l) => { l.clip = null; }); renderLayers(); scheduleBake(10); markDirty(); status('Сечение у слоёв убрано'); });
  $('#symApply').addEventListener('click', () => symmetrizeAtlas($('#symMode').value).then((r) => appToast(r.pairs ? `Симметрия применена: перенесено текселей ${r.n}` : 'Зеркальных пар не найдено: модель несимметрична по X или нет поверхности', r.pairs ? 'ok' : 'warn', 6000)).catch((e) => appToast('Симметрия не удалась: ' + e.message, 'err', 9000)));
  $('#mirrorBtn').addEventListener('click', async () => { const cur = S.layers[S.sel], list = S.layers.filter((l) => S.multi.has(l.id) || l === cur); let n = 0; for (const L of list) if (L.image && !L.mirrorOf) { await mirrorLayer(L, list.length > 1); n++; } status(n ? `Зеркальных слоёв создано или обновлено: ${n}` : 'Нечего зеркалить: выберите слой с изображением.'); });
  $('#weakOff').addEventListener('click', () => { const w = weakLayers(0.9); w.forEach((L) => { L.enabled = false; }); renderLayers(); scheduleBake(10); markDirty(); appToast(w.length ? `Отключено слабых слоёв: ${w.length}` : 'Слабых слоёв нет', w.length ? 'warn' : 'ok', 6000); });
  $('#qFind').addEventListener('click', () => { const r = findHoles(); appToast(`Дыр: ${r.holes} текселей (${r.pct}% поверхности). Скоплений: ${r.clusters.length}.`, r.holes ? 'warn' : 'ok', 9000); });
  $('#bColor').addEventListener('input', (e) => { S.brush.color = e.target.value; markDirty(1500); });
  // совмещение картинки слоя с моделью: ползунки, стрелки, авто
  const stepPx = () => parseFloat($('#alStep').value) / 1024;
  const sl = (id, set) => $(id).addEventListener('input', (e) => { const L = S.layers[S.sel]; if (!L) return; set(L, parseFloat(e.target.value)); syncAlignUI(); scheduleBake(40); markDirty(1200); });
  sl('#alX', (L, v) => { L.alignX = v / 1024; }); sl('#alY', (L, v) => { L.alignY = v / 1024; });
  sl('#alRot', (L, v) => { L.alignRot = v; }); sl('#alZoom', (L, v) => { L.alignZoom = 1 + v / 100; });
  $('#alL').addEventListener('click', () => nudgeAlign(S.layers[S.sel], -stepPx(), 0));
  $('#alR').addEventListener('click', () => nudgeAlign(S.layers[S.sel], stepPx(), 0));
  $('#alU').addEventListener('click', () => nudgeAlign(S.layers[S.sel], 0, stepPx()));
  $('#alD').addEventListener('click', () => nudgeAlign(S.layers[S.sel], 0, -stepPx()));
  $('#alMode').addEventListener('click', () => setAlignMode(!S.alignMode));
  $('#alOp').addEventListener('input', updateAlignOverlay); $('#alEdgeOn').addEventListener('change', updateAlignOverlay);
  window.addEventListener('keydown', (e) => { if (e.code === 'KeyX' && S.alignMode && !/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) $('#alOv').style.visibility = 'hidden'; });
  window.addEventListener('keyup', (e) => { if (e.code === 'KeyX') $('#alOv').style.visibility = 'visible'; });
  window.addEventListener('resize', () => setTimeout(updateAlignOverlay, 60));
  $('#alReset').addEventListener('click', () => { const L = S.layers[S.sel]; if (L) { L.alignX = L.alignY = L.alignRot = 0; L.alignZoom = 1; syncAlignUI(); scheduleBake(10); markDirty(); status('Совмещение сброшено'); } });
  $('#lyProj').addEventListener('change', (e) => { const L = S.layers[S.sel]; if (!L) return; if (e.target.value === 'cyl') { if (!L.cyl) cylFromZone(L, $('#lyCylAxis').value); else L.proj = 'cyl'; } else L.proj = 'planar'; syncCylUI(); scheduleBake(20); markDirty(); status(L.proj === 'cyl' ? `Слой «${L.name}»: огибающая проекция, охват ${THREE.MathUtils.radToDeg(L.cyl.span).toFixed(0)}°, радиус ${L.cyl.r.toFixed(3)} м.` : `Слой «${L.name}»: плоская проекция.`); });
  $('#lyCylFromZone').addEventListener('click', () => { const L = S.layers[S.sel]; if (!L) return; cylFromZone(L, $('#lyCylAxis').value); syncCylUI(); scheduleBake(20); markDirty(); status(`Цилиндр из зоны: радиус ${L.cyl.r.toFixed(3)} м, высота ${L.cyl.h.toFixed(2)} м.`); });
  $('#lyCylAxis').addEventListener('change', (e) => { const L = S.layers[S.sel]; if (!L || !L.cyl) return; const c = L.cyl; const dir = e.target.value === 'view' ? camera.position.clone().sub(controls.target).normalize().toArray() : (e.target.value === 'x' ? [1, 0, 0] : e.target.value === 'z' ? [0, 0, 1] : [0, 1, 0]); Object.assign(c, cylBasis(dir)); c.r = cylAutoRadius(c); syncCylUI(); scheduleBake(40); markDirty(1200); });
  const cl = (id, set) => $(id).addEventListener('input', (e) => { const L = S.layers[S.sel]; if (!L || !L.cyl) return; set(L.cyl, parseFloat(e.target.value)); L.cyl.w = L.cyl.span + 2 * L.cyl.ov; syncCylUI(); scheduleBake(40); markDirty(1200); });
  cl('#lyCylR', (c, v) => { c.r = v; });
  cl('#lyCylSpan', (c, v) => { c.span = THREE.MathUtils.degToRad(v); });
  cl('#lyCylOv', (c, v) => { c.ov = THREE.MathUtils.degToRad(v); });
  cl('#lyCylH', (c, v) => { const ctr = c.h0 + c.h / 2; c.h = v; c.h0 = ctr - v / 2; });
  cl('#lyCylC', (c, v) => { c.h0 = v - c.h / 2; });
  $('#alAuto').addEventListener('click', async () => { const r = await autoAlignAll(true); if (r[0]) appToast(r[0].applied ? `Совмещено: сдвиг ${r[0].dxPx} / ${r[0].dyPx} px, поворот ${r[0].rot}°, масштаб ${((r[0].zoom - 1) * 100).toFixed(2)}% (сходство контуров ${r[0].base} → ${r[0].best})` : `Уже совпадает (сходство контуров ${r[0].base}), ничего не менял`, r[0].applied ? 'ok' : 'info', 7000); });
  $('#alAutoAll').addEventListener('click', async () => { const r = await autoAlignAll(false); appToast(`Совмещение всех слоёв: подправлено ${r.filter((x) => x.applied).length} из ${r.length}`, 'ok', 7000); });
  $('#focal').addEventListener('change', (e) => setFocal(parseFloat(e.target.value)));
  $('#orthoLayers').addEventListener('change', (e) => { if (e.target.checked && S.focal !== ORTHO_F) setFocal(ORTHO_F); else if (!e.target.checked && S.focal === ORTHO_F) setFocal(50); S.orthoLayers = S.focal === ORTHO_F; e.target.checked = S.orthoLayers; });
  const showLand = (on) => { S.showLand = on; $('#tbLand').classList.toggle('on', on); $('#tbLand').setAttribute('aria-pressed', on); };
  $('#tbLand').addEventListener('click', () => showLand(!S.showLand)); showLand(S.showLand);
  for (const id of ['#capture']) { const b = $(id); if (b) { b.addEventListener('pointerenter', () => LAND.aim(true)); b.addEventListener('pointerleave', () => LAND.aim(false)); } }
  $('#showCams').addEventListener('change', (e) => { S.showCams = e.target.checked; });
  $('#flat').addEventListener('change', (e) => { S.flat = e.target.checked; meshes.forEach((m) => { m.material = S.flat ? flatMat : baseMat; }); });
  const file = $('#file');
  PICTURE.wire($('#fitPicture'), $('#reliefPicture'), $('#removeLight'), $('#lightPower')); bindSlider('#reliefReach', () => {}); bindSlider('#lightPower', () => {});
  $('#qNext').addEventListener('click', () => { const b = $('#qNext'); b.disabled = true; status('Ищу ракурс на места без цвета…'); setTimeout(() => { try { lookAtNextHole(); } catch (e) { appToast('Ракурс не нашёлся: ' + e.message, 'err'); console.error(e); } finally { b.disabled = false; } }, 30); });
  $('#pick').addEventListener('click', () => { if (S.layers[S.sel]) file.click(); });
  file.addEventListener('change', () => { const f = file.files[0]; if (f && S.layers[S.sel]) loadImage(S.layers[S.sel], f); file.value = ''; });
  $('#through').addEventListener('click', () => { if (S.layers[S.sel]) viewThrough(S.layers[S.sel]); });
  $('#leave').addEventListener('click', leaveThrough);
  $('#qMore').addEventListener('click', (e) => { const on = $('#quick').classList.toggle('open'); e.currentTarget.setAttribute('aria-expanded', on); e.currentTarget.textContent = on ? 'Меньше' : 'Ещё'; });
  const paintoverError = (e) => appToast(e.message, 'err', 9000);
  let paintoverUploadId = null;
  const withDonor = async (action, message) => {
    if(donorBusy)return;
    donorBusy=true;
    syncDonorControls();
    try {
      bakeNow(false,true);
      await action();
      status(message);
    } catch(e) { paintoverError(e); }
    finally {
      if(S.viewMode!=='result'||S.ownerView||RELIEF?.trial())scheduleBake(10);
      donorBusy=false;
      syncDonorControls();
    }
  };
  $('#donorCapture').addEventListener('click', () =>
    withDonor(() => PAINTOVER.rememberDonor(Number($('#donorSize').value)), 'Альбедо донора записано из текущего вида.'));
  $('#donorApply').addEventListener('click', () =>
    withDonor(() => PAINTOVER.transferDonor($('#donorMirror').checked), 'Альбедо перенесено отдельным слоем. Проверь края на других ракурсах.'));
  let probeFrame;
  wirePaintoverRegistration({$, getFrame:()=>probeFrame, getPaintover:()=>PAINTOVER, fail:paintoverError, status});
  let probeUrl, selectionFrame, selectedPart, previewUrl, uvUrl, previewVersion=0, drawingRect=false, firstCorner=null;
  const probeDialog = $('#paintoverProbe');
  const probeImage = $('#paintoverProbeImage');
  const probePoint = $('#paintoverProbePoint');
  const probeOutput = $('#paintoverProbeOutput');
  const selectPartButton = $('#paintoverSelectPart');
  const materialPartButton = $('#materialPartOpen');
  materialProject = createMaterialProject({
    history:hist, getOriginal: () => sourceUvMatches() ? materialSource : null,
    persist:saveMaterialState, changed:() => { renderMaterialLayers(); markDirty(300); },
  });
  materialDialog = wireMaterialRebuild({$, getWork:materialProject.work, applyLayer:materialProject.apply, canApply:!SANDBOX});
  $('#materialCompose').addEventListener('click', composeMaterialProjection);
  const rectButton = $('#paintoverSelectionRect');
  const selectionPanel = $('#paintoverSelectionPanel');
  const selectionUv = $('#paintoverSelectionUv');
  const selectionLayout = $('#paintoverSelectionLayout');
  const selectionStatus = $('#paintoverSelectionStatus');
  const coordX = probePoint.elements.namedItem('x'), coordY = probePoint.elements.namedItem('y');
  function clearPartPreview() {
    previewVersion++;
    if(previewUrl)URL.revokeObjectURL(previewUrl);
    if(uvUrl)URL.revokeObjectURL(uvUrl);
    previewUrl=uvUrl=null;
    selectionUv.removeAttribute('src');
    selectionPanel.hidden=true;
    selectionStatus.textContent='';
    if(probeUrl)probeImage.src=probeUrl;
  }
  const readProbe = () => {
    clearPartPreview();
    drawingRect=false;
    selectedPart=null;
    selectPartButton.disabled=true;
    rectButton.disabled=true;
    materialPartButton.disabled=true;
    try {
      const result = PAINTOVER.pick(selectionFrame.id, coordX.valueAsNumber, coordY.valueAsNumber, 6);
      if (!result) {
        probeOutput.textContent = 'По этому пикселю нет подтверждённого попадания.';
        return;
      }
      selectedPart=result.part;
      selectPartButton.disabled=false;
      rectButton.disabled=false;
      materialPartButton.disabled=!result.sourceAddress || !sourceUvMatches() || !materialSource;
      const format = (item, label) => label + ' · ' + item.part + ' · грань ' + item.triangle
        + (item.uv ? ' · UV ' + item.uv.map(value => value.toFixed(5)).join(', ') : '')
        + (item.depthDelta === undefined ? '' : ' · глубже на ' + item.depthDelta.toPrecision(4));
      probeOutput.textContent = selectionFrame.showRayDetails
        ? [format(result,'Передняя'),...result.behind.map(item=>format(item,'Под ней'))].join('\n')
        : 'Выбрана деталь «' + (partByKey(result.part)?.name || result.part) + '».';
    } catch(e) {
      probeOutput.textContent = e.message;
    }
  };
  function openPartProbe(frame) {
    selectionFrame=frame;
    coordX.max=coordY.max=frame.size-1;
    coordX.value=coordY.value=Math.floor(frame.size/2);
    probeUrl=URL.createObjectURL(frame.albedo);
    probeImage.src=probeUrl;
    probeDialog.showModal();
    readProbe();
  }
  $('#paintoverInspect').addEventListener('click', () => {
    if (!probeFrame || PAINTOVER.current()?.id !== probeFrame.id)
      return paintoverError(new Error('Сначала нажмите «Снять для правки».'));
    openPartProbe({...probeFrame,showRayDetails:true});
  });
  $('#paintoverPartPreview').addEventListener('click', async (event) => {
    const button=event.currentTarget;
    button.disabled=true;
    try {
      const size=512;
      const {id,files}=await PAINTOVER.capture({size,rect:[0,0,1,1],fromViewport:true,inspectionOnly:true});
      openPartProbe({id,size,albedo:files['02_clay.png']});
    } catch(e) { paintoverError(e); }
    finally { button.disabled=false; }
  });
  async function showPartPreview(polygon) {
    if(!selectedPart)return;
    clearPartPreview();
    const version=previewVersion;
    drawingRect=false;
    selectPartButton.disabled=true;
    rectButton.disabled=true;
    try {
      const {selection,files}=await PAINTOVER.previewPart(selectionFrame.id,selectedPart,polygon);
      if(version!==previewVersion)return;
      previewUrl=URL.createObjectURL(files['selection_view.png']);
      probeImage.src=previewUrl;
      if(files['selection_uv.png']){
        drawLayout(selectionLayout,meshUV(meshOfPart(selection.part)));
        uvUrl=URL.createObjectURL(files['selection_uv.png']);
        selectionUv.src=uvUrl;
        selectionPanel.hidden=false;
      }
      const uvStatus=selection.hasUv
        ? 'на UV: ' + selection.uvPixels + ' пикселей'
        : 'у детали нет UV';
      selectionStatus.textContent='В кадре: ' + selection.visiblePixels + ' пикселей · ' + uvStatus;
    } catch(e) { if(version===previewVersion)selectionStatus.textContent=e.message; }
    finally {
      if(version===previewVersion)selectPartButton.disabled=rectButton.disabled=false;
    }
  }
  selectPartButton.addEventListener('click', ()=>showPartPreview());
  materialPartButton.addEventListener('click', () => {
    const mesh = meshOfPart(selectedPart);
    const scope = mesh && sourcePrimitiveScope(mesh);
    if (!scope || !sourceUvMatches()) return;
    probeDialog.close();
    materialDialog.open({...scope, name:partByKey(selectedPart)?.name || selectedPart});
  });
  rectButton.addEventListener('click', ()=>{
    drawingRect=true;
    firstCorner=null;
    selectionStatus.textContent='Отметьте первый угол рамки на кадре.';
  });
  probeDialog.addEventListener('close', () => {
    clearPartPreview();
    probeImage.removeAttribute('src');
    URL.revokeObjectURL(probeUrl);
    probeUrl=null;
    selectionFrame=null;
  });
  probePoint.addEventListener('submit', event => {
    event.preventDefault();
    readProbe();
  });
  probeImage.addEventListener('click', event => {
    const rect = probeImage.getBoundingClientRect();
    const u=Math.max(0,Math.min(1,(event.clientX-rect.left)/rect.width));
    const v=Math.max(0,Math.min(1,(event.clientY-rect.top)/rect.height));
    if(drawingRect){
      if(!firstCorner){
        firstCorner=[u,v];
        selectionStatus.textContent='Отметьте противоположный угол рамки.';
        return;
      }
      const [x,y]=firstCorner;
      if(Math.min(Math.abs(u-x),Math.abs(v-y))*selectionFrame.size<2){
        selectionStatus.textContent='Сделайте рамку шире или выше.';
        return;
      }
      showPartPreview([[x,y],[u,y],[u,v],[x,v]]);
      return;
    }
    coordX.value = Math.min(selectionFrame.size-1,Math.floor(u*selectionFrame.size));
    coordY.value = Math.min(selectionFrame.size-1,Math.floor(v*selectionFrame.size));
    if (probePoint.checkValidity()) readProbe();
  });
  $('#paintoverCapture').addEventListener('click', async () => {
    try {
      const size = Number($('#paintoverSize').value);
      const {id,meta,files} = await PAINTOVER.capture({size});
      probeFrame = {id, size, albedo:files['01_albedo.png']};
      const entries = await Promise.all(Object.entries(files).map(async ([name, blob]) => ({name, data: new Uint8Array(await blob.arrayBuffer())})));
      const link = document.createElement('a');
      link.href = URL.createObjectURL(makeZip(entries));
      link.download = 'paintover_' + id + '.zip';
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      status('Захват «' + meta.viewName + '» · ' + id.slice(0,8) + ' готов. Сохраните композицию при редактировании.');
    } catch (e) { paintoverError(e); }
  });
  $('#paintoverImport').addEventListener('click', () => {
    const shot=PAINTOVER.current();
    if (!shot) return paintoverError(new Error('Сначала нажмите «Снять для правки».'));
    if (!confirm('Вернуть изображение в захват «' + shot.viewName + '» · ' + shot.id.slice(0,8) + '?')) return;
    paintoverUploadId=shot.id;
    $('#paintoverFile').click();
  });
  $('#paintoverFile').addEventListener('change', async (e) => {
    const file=e.target.files[0];
    e.target.value='';
    if(!file) return;
    try {
      await PAINTOVER.importImage(paintoverUploadId,file);
      status('Полученный кадр проецируется отдельным слоем. Проверьте посадку с двух сторон.');
    } catch (err) { paintoverError(err); }
  });
  $('#kit').addEventListener('click', () => exportKit(false).catch((e) => appToast('Не собрался комплект: ' + e.message, 'err', 9000)));
  $('#kitAll').addEventListener('click', () => exportKit(true).catch((e) => appToast('Не собрался комплект: ' + e.message, 'err', 9000)));
  $('#ref').addEventListener('click', () => { if (S.layers[S.sel]) exportReference(S.layers[S.sel]); });
  $('#del').addEventListener('click', () => { if (S.sel >= 0) removeLayer(S.sel); });
  $('#maskClear').addEventListener('click', () => { if (S.layers[S.sel]) clearMask(S.layers[S.sel]); });
  $('#autoSeam').addEventListener('click', () => {
    const L = S.layers[S.sel]; if (!L) return;
    const b = $('#autoSeam'); b.disabled = true; status(`Авто-стык «${L.name}»: считаю шов…`);
    setTimeout(() => { try { autoSeam(L); } catch (e) { appToast('Авто-стык не получился: ' + e.message, 'err', 9000); console.error(e); } finally { b.disabled = false; } }, 30);
  });
  const upd = (key) => (x) => { const L = S.layers[S.sel]; if (L) { L[key] = x; scheduleBake(60); markDirty(1200); } };
  bindSlider('#lOpacity', upd('opacity')); bindSlider('#lPriority', upd('priority'));
  bindSlider('#lLimit', upd('angleLimit')); bindSlider('#lCore', upd('angleCore'));
  $('#lZoneUse').addEventListener('change', (e) => { const L = S.layers[S.sel]; if (L) { L.zone.use = e.target.checked; renderLayers(); scheduleBake(30); } });
  $('#lZoneCopy').addEventListener('click', () => { const L = S.layers[S.sel]; if (L) { L.zone = { use: true, point: S.zone.point.clone(), rIn: S.zone.rIn, rOut: S.zone.rOut, cyl: S.zone.cyl !== false }; renderLayers(); scheduleBake(30); } });
  $('#viewMode').addEventListener('change', (e) => { S.viewMode = e.target.value; scheduleBake(10); });
  $('#protect').addEventListener('change', (e) => { S.protect = e.target.checked; scheduleBake(10); markDirty(); });
  // сведение слоёв: режим, «кто где», настройки стопки
  $('#blendMode').addEventListener('change', (e) => {
    const was = S.blend, now = e.target.value;
    const put = (v) => { S.blend = v; syncBlendUI(); renderLayers(); scheduleBake(10); markDirty(); };
    put(now); hist.push(`Сведение: ${now === 'stack' ? 'стопкой' : 'средним'}`, () => put(was), () => put(now));
  });
  $('#ownerView').addEventListener('change', (e) => { S.ownerView = e.target.checked; if (S.ownerView && S.blend !== 'stack') { S.blend = 'stack'; syncBlendUI(); renderLayers(); } scheduleBake(10); });
  const stUpd = (key) => (x) => { S.stack[key] = x; syncBlendUI(); scheduleBake(60); markDirty(1200); };
  bindSlider('#stTone', stUpd('tone'), 'Переход тона'); bindSlider('#stSeam', stUpd('seam'), 'Шов рисунка');
  $('#stIsl').addEventListener('change', (e) => { const was = !e.target.checked, now = e.target.checked; const put = (v) => { S.stack.islands = v; $('#stIsl').checked = v; scheduleBake(10); markDirty(); }; put(now); hist.push(`Пряди целиком: ${now ? 'вкл' : 'выкл'}`, () => put(was), () => put(now)); });
  syncBlendUI();
  $('#res').addEventListener('change', (e) => { baker.setSize(parseInt(e.target.value), baker.zres); scheduleBake(10); });
  bindSlider('#bR', (x) => { S.brush.r = x; }); bindSlider('#bH', (x) => { S.brush.hard = x; }); bindSlider('#bS', (x) => { S.brush.strength = x; }); bindSlider('#bB', (x) => { S.brush.blur = x; }); bindSlider('#bE', (x) => { S.brush.edgeRound = x; });
  $('#bX').addEventListener('change', (e) => { S.brush.crossSeam = e.target.checked; });
  const bf = $('#baseFile');
  $('#baseBtn').addEventListener('click', () => bf.click());
  bf.addEventListener('change', () => {
    const f = bf.files[0]; bf.value = ''; if (!f) return;
    importAtlasFile(f, $('#atlasAs').value).catch((e) => appToast('Атлас не загрузился: ' + e.message, 'err', 9000));
  });
  $('#baseClear').addEventListener('click', () => clearBaseAtlas());
  $('#projBtn').addEventListener('click', async () => { await chooseProjectDir(); });
  const portableError = error => appToast(error.message, 'err', 12000);
  $('#saveProjectZip').addEventListener('click', () => exportPortableProject().catch(portableError));
  $('#openProjectZip').addEventListener('click', () => $('#projectZipFile').click());
  $('#projectZipFile').addEventListener('change', event => {
    const file = event.target.files[0]; event.target.value = '';
    if (file) importPortableProject(file).catch(portableError);
  });
  $('#exportBtn').addEventListener('click', () => exportProject());
  $('#importBtn').addEventListener('click', () => importProject().catch(error => appToast(error.message, 'err')));
  $('#importOne').addEventListener('click', () => { if (S.layers[S.sel]) importProject(S.layers[S.sel]); });
  // запасной путь, если браузер не умеет выбирать папку: обычный диалог папки
  $('#dirInput').addEventListener('change', (e) => {
    const entries = [...e.target.files].map((f) => ({ name: (f.webkitRelativePath || f.name).split('/').slice(1).join('/') || f.name, file: f }));
    e.target.value = ''; if (entries.length) importEntries(entries);
  });
  // перетащить файлы на окно: один файл идёт в выбранный слой, несколько и layers.json разбираются по именам
  window.addEventListener('dragover', (e) => e.preventDefault());
  window.addEventListener('drop', (e) => {
    e.preventDefault();
    const fs = [...e.dataTransfer.files]; if (!fs.length) return;
    if (fs.length === 1 && /\.(glb|gltf)$/i.test(fs[0].name)) { loadModelFile(fs[0]).catch((er) => appToast('Не загрузилась модель: ' + er.message, 'err', 10000)); return; }
    if (fs.length === 1 && isImg(fs[0].name) && S.layers[S.sel]) { loadImage(S.layers[S.sel], fs[0]); return; }
    importEntries(fs.map((f) => ({ name: f.name, file: f })));
  });
  $('#upRun').addEventListener('click', upscaleAtlasUI);
  { const sr = $('#saveRes'); try { sr.value = localStorage.getItem(scopedKey('fps.saveRes')) || '4096'; } catch (_) {} sr.addEventListener('change', () => { try { localStorage.setItem(scopedKey('fps.saveRes'), sr.value); } catch (_) {} }); }
  $('#saveGlb').addEventListener('click', exportPaintedGlb);
  $('#editMaterial').addEventListener('change', (event) => {
    const index = Number(event.target.value);
    if (index === S.activeMaterial) return;
    if (S.layers.length || S.paint || S.baseBlob || stroke) {
      event.target.value = String(S.activeMaterial);
      const message = 'Закончите правку текущего материала. Сохраните ZIP проекта или GLB, затем откройте GLB для выбора другой карты.';
      appToast(message);
      status(message);
      return;
    }
    selectMaterial(index);
    hist.clear();
    markDirty(300, true);
  });
  $('#saveAtlas').addEventListener('click', () => exportAtlas(parseInt($('#saveRes').value)));
  $('#poiRestore').addEventListener('click', () => {
    const before = S.poiHidden.slice(); if (!before.length) return;
    const put = (h) => { S.poiHidden = h.slice(); renderPOIs(); markDirty(); };
    put([]);
    hist.push(`Возвращены удалённые точки: ${before.length}`, () => put(before), () => put([]));
  });
  window.addEventListener('keydown', (e) => {
    if (e.code === 'F9') { e.preventDefault(); toggleHist(); return; }      // до проверки текстовых полей: окно нужно и при фокусе в «Пожеланиях»
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT' || e.target.tagName === 'TEXTAREA' || e.target.isContentEditable) return;   // иначе пробел и буквы в «Пожеланиях» снимали слои и запускали режимы
    if ((e.ctrlKey || e.metaKey) && (e.code === 'KeyZ' || e.code === 'KeyY')) { e.preventDefault(); undoRedo(e.code === 'KeyY' || e.shiftKey); return; }
    if ((e.ctrlKey || e.metaKey) && !/^Numpad/.test(e.code)) return;
    if (e.altKey && !/^(Arrow|Bracket|Minus|Equal|KeyH)/.test(e.code)) return;
    if (e.code === 'KeyH') {      // раскладка не важна: Code один и тот же для «H» и «р»
      e.preventDefault();
      if (e.altKey) { showAllParts(); status('Показаны все части'); return; }
      const p = targetPart();
      if (!p) { status('Нет наведённой или выбранной части: наведи курсор на модель или кликни имя части в списке'); return; }
      if (e.shiftKey) { isolatePart(p.key); status(`Скрыты все части, кроме «${p.name}» (Alt+H — вернуть)`); }
      else { hidePart(p.key); status(`Часть «${p.name}» скрыта (Alt+H — показать все)`); }
      return;
    }
    if (e.code === 'Space') { e.preventDefault(); captureLayer(); }
    else if (e.code === 'Numpad1') setViewUser(e.ctrlKey ? 'BACK' : 'FRONT');
    else if (e.code === 'Numpad3') setViewUser(e.ctrlKey ? 'LEFT' : 'RIGHT');
    else if (e.code === 'Numpad7') setViewUser(e.ctrlKey ? 'BOTTOM' : 'TOP');
    else if (e.key === 'o') setMode('orbit'); else if (e.key === 'p') setMode('point');
    else if (e.altKey && /^Arrow/.test(e.code)) { e.preventDefault(); const st = (e.shiftKey ? 5 : 1) / 1024; nudgeAlign(S.layers[S.sel], e.code === 'ArrowLeft' ? -st : e.code === 'ArrowRight' ? st : 0, e.code === 'ArrowUp' ? st : e.code === 'ArrowDown' ? -st : 0); }
    else if (e.altKey && (e.code === 'BracketLeft' || e.code === 'BracketRight')) { e.preventDefault(); nudgeAlign(S.layers[S.sel], 0, 0, (e.code === 'BracketLeft' ? 1 : -1) * 0.05); }
    else if (e.altKey && (e.code === 'Minus' || e.code === 'Equal')) { e.preventDefault(); nudgeAlign(S.layers[S.sel], 0, 0, 0, (e.code === 'Equal' ? 1 : -1) * 0.001); }
    else if (e.key === '[' || e.key === 'х') { setBrushSize(S.brush.r / 1.15); }
    else if (e.key === ']' || e.key === 'ъ') { setBrushSize(S.brush.r * 1.15); }
    else if (e.key === 'e') setMode('erase'); else if (e.key === 'r') setMode('restore');
    else if (e.key === 'b') setMode('paint'); else if (e.key === 'n') setMode('unpaint'); else if (e.key === 'm') setMode('smooth');
    else if (e.key === 'Escape') leaveThrough();
    else if (e.key === 'Delete' && S.sel >= 0) removeLayer(S.sel);
  });
  window.addEventListener('resize', onResize);
  if (window.ResizeObserver) new ResizeObserver(() => onResize()).observe(canvas.parentElement);      // окно меняется и без resize (панели, скрытая вкладка)
}
function onResize() {
  const r = canvas.parentElement.getBoundingClientRect();
  renderer.setSize(r.width, r.height, false);
  camera.aspect = r.width / r.height; camera.updateProjectionMatrix();
  layoutFrame(); setupGizmo();      // рамка кадра всегда по текущему окну: иначе после смены размера она стоит не там, где снимается кадр
}

// ---------------------------------------------------------------- интерфейс с Blender (слои из job)
export async function loadBlenderLayers(url, base) {
  const data = await (await fetch(url)).json();
  const loader = new THREE.TextureLoader();
  for (const b of data.layers) {
    const Mb = new THREE.Matrix4().set(...b.cam.M.flat());
    const Mt = C_Z2Y.clone().multiply(Mb);
    const tex = await loader.loadAsync(base + b.image.split(/[\\/]/).pop());
    tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = renderer.capabilities.getMaxAnisotropy();
    const z = b.zone ? { use: true, point: new THREE.Vector3(b.zone.point[0], b.zone.point[2], -b.zone.point[1]), rIn: b.zone.r_in, rOut: b.zone.r_out } : { use: false, point: new THREE.Vector3(), rIn: 0.1, rOut: 0.2 };
    S.layers.push({ id: S.nextId++, name: b.name, m: Mt.toArray(), ortho: b.cam.ortho, scale: b.cam.ortho_scale,
      fov: THREE.MathUtils.radToDeg(2 * Math.atan(b.cam.sensor / (2 * b.cam.lens))), target: new THREE.Vector3(), dist: 3, zone: z,
      image: tex, imageName: b.image.split(/[\\/]/).pop(), maskCanvas: null, maskTex: null,
      opacity: b.opacity ?? 1, priority: b.priority ?? 1, angleLimit: b.angle_limit ?? 80, angleCore: b.angle_core ?? 35, enabled: true,
      thumb: 'data:image/gif;base64,R0lGODlhAQABAAAAACw=' });
  }
  S.sel = 0; renderLayers();
}

// ---------------------------------------------------------------- запуск
let renderFrame;
async function init() {
  onResize(); wire(); setMode('orbit'); syncZoneUI(); updateZoneVisual(); layoutFrame();
  const handleRestored = restoreProjectHandle().then(projLabel); wireGizmo();
  captureKit = initCaptureKit({ S, $, renderLayerShaded, renderLayerColor, renderLayerNormal, depthMaps, rgbaToBlob, bakeNow,
    folderOf, toast: appToast, depthMetric, bakerCamera: (L) => baker._layerCamera(L), unprojectPixel, distToZone,
    chooseVariant: (L, variant, index) => replacePicture(L, new File([variant.blob], variant.name, {type: variant.blob.type}),
      `Вариант слоя «${L.name}»: ${variant.name}`, {activeVariant: index, genThumb: variant.thumb}) });
  PAINTOVER = createPaintover({
    THREE, state:S, meshes, renderer, draft:draftLayerFromView, revision:()=>S.rev + ':' + AS.rev,
    camera:L=>baker._layerCamera(L),
    depth:depthMetric, color:renderLayerColor, normal:renderLayerNormal,
    clay:(L,N)=>renderLayerShaded(L,N,true), png:rgbaToBlob, commit:commitLayer,
    prepare:async file=>{
      const loaded=await attachImage({},file,file.name);
      return {...loaded,userBlob:file,userFor:file.name,userSavedFor:null};
    },
    changed:()=>{ renderLayers();scheduleBake(10);markDirty(300); }
  });
  POI = initPOI({ S, $, THREE, status, markDirty, hist, meshes, subjectRoot: () => subjectRoot, camera, controls, applyPOI, renderPOIs, computeSubject, renderMapView, flyTo, distForFrame, FRAME_MARGIN, setFocal, syncZoneUI, updateZoneVisual, VIEWS, parts: () => S.parts });
  { const sm = await idbGet('model'); if (sm && sm.buffer) await loadModel({ buffer: sm.buffer, name: sm.name }); }
  if (materialSource) {
    const prior = await idbGet(MATERIAL_STATE_KEY);
    if (prior?.length) await materialProject.restore(prior).catch(error => appToast(error.message, 'err', 10000));
  }
  syncEmptyState();
  setFocal(ORTHO_F);       // основной вид: ортографический, слой снимается той же камерой
  setView('FRONT');        // и строго спереди (без лишнего азимута и высоты)
  bakeNow();
  UV = initUV({ S, THREE, meshes, hist, status, appToast, overlay, canvas, camera, renderer, hitAt, setMode, bakeNow, markDirty, idbGet, idbPut, baker: () => baker, reload: reloadModel, setBase: setBaseFile, materialLayers: () => materialProject?.active().length || 0 });
  RELIEF = initRelief({ S, THREE, renderer, baker: () => baker, bakeNow, status, toast: appToast, clip: clipPlaneNow, radius: subjectRadius, exchange: (label, change) => UV.exchange(label, change), color: renderLayerColor, clay: (L, n) => renderLayerShaded(L, n, true), blob: rgbaToBlob, materialLayers: () => materialProject?.active().length || 0,
    look: (p, d, span) => viewAt(p, d, span, { fall: S.zone.fall, rIn: span * 0.3, rOut: span * 0.5 }),
    frame: straightFrame, area: () => surfacePoints().area, views: (n) => nextViews(n, { everything: true, always: 4 }).views.map((v) => ({ ...v, layer: straightFrame(v.point, v.direction, v.span) })) });
  warmSmooth();            // шейдеры кисти размытия компилируются заранее, не посреди первого мазка
  await handleRestored; await autoRestore().catch((e) => status('Автовосстановление: ' + e.message));
  await openCardModel().catch((e) => status('Модель из карточки не открылась: ' + e.message));
  renderFrame = (now) => {
    stepFly(now); stepSnap(now); controls.update(); updateCameraClip(); updateFrameLabel(); drawGizmo();
    const clipNow = updateClipVis();
    if (hoverPt) { const pt = hoverPt; hoverPt = null; setPartHover(S.mode === 'seams' ? null : pickPartAt(pt.x, pt.y)); }      // не чаще кадра: луч по всей сетке дорогой
    const cp = clipPlanes(clipNow);
    hlHover.material.clippingPlanes = cp; hlSel.material.clippingPlanes = cp;
    renderer.clippingPlanes = cp; renderer.autoClear = true; renderer.render(modelScene, camera); renderer.clippingPlanes = [];
    LAND.frame(); UV.frame();
    renderer.autoClear = false; renderer.render(overlay, camera); renderer.autoClear = true;
  };
  renderer.setAnimationLoop(renderFrame);
  window.BBModeExchange = exchange;
}

// A GLB remains the model of record. Only colour that actually changed in the
// other editor is drawn on top, so projection layers and eraser history survive.
let sharedSource, sharedPacket, sharedRevision, sharedLayer;
async function activeMaps(layer, maps) {
  let texture;
  const before = baker.base;
  try {
    if (layer) {
      for (const [channel, role] of [['normal','normal'], ['orm','orm'], ['emission','emissive'], ['base','basecolor']]) {
        const image = await materialLayerImage(layer, channel);
        maps[role] = new File([image], role + '.png', {type:image.type});
      }
      if (!S.layers.length && !S.paint && !S.baseBlob) return;
      if (!S.baseBlob) {
        const url = URL.createObjectURL(maps.basecolor);
        try { texture = await new THREE.TextureLoader().loadAsync(url); }
        finally { URL.revokeObjectURL(url); }
        texture.colorSpace = THREE.SRGBColorSpace;
        texture.flipY = false;
        texture.generateMipmaps = false;
        texture.minFilter = THREE.LinearFilter;
        baker.base = texture;
      }
    }
    if (S.layers.length || S.paint || S.baseBlob || S.embeddedBase || layer) {
      const png = await atlasBlobNow(Math.min(4096, Math.max(512, baker.res)), true);
      if (!png) throw Error('Не удалось получить карту цвета.');
      maps.basecolor = new File([png], 'basecolor.png', {type:'image/png'});
    } else delete maps.basecolor;
  } finally {
    baker.base = before;
    texture?.dispose();
  }
}
const revisionOfAtlas = () => [S.rev, AS.rev, S.activeMaterial].join('/');
async function applyColourEdit(file, beforeFile) {
  const image = await createImageBitmap(file);
  const c = document.createElement('canvas');
  c.width = image.width; c.height = image.height;
  const g = c.getContext('2d', { willReadFrequently: true });
  g.drawImage(image, 0, 0); image.close();
  if (beforeFile) {
    const after = g.getImageData(0, 0, c.width, c.height);
    const original = await createImageBitmap(beforeFile);
    g.clearRect(0, 0, c.width, c.height);
    g.drawImage(original, 0, 0, c.width, c.height); original.close();
    const before = g.getImageData(0, 0, c.width, c.height).data;
    let changed = false;
    for (let i = 0; i < before.length; i += 4) {
      if (before[i] === after.data[i] && before[i+1] === after.data[i+1] && before[i+2] === after.data[i+2]) after.data[i+3] = 0;
      else changed = true;
    }
    if (!changed) return;
    g.putImageData(after, 0, 0);
  }
  const had = !!S.paint, layer = ensurePaint(), dest = { kind: 'paint' }, undo = canvasUndoBefore(dest);
  layer.canvas.getContext('2d').drawImage(c, 0, 0, layer.canvas.width, layer.canvas.height);
  layer.tex.needsUpdate = true; layer.dirty = true;
  canvasUndoAfter(dest, 'Правка карты цвета', undo, !had);
  scheduleBake(10); markDirty(300);
}
const exchange = {
  pause(hidden) {
    renderer.setAnimationLoop(hidden ? null : renderFrame);
    if (!hidden) onResize();
  },
  async capture(target, mode, previous) {
    if (!S.source) return previous;
    if (!sourceUvMatches()) throw Error('Развёртка изменилась. Для передачи нужна модель с текущей UV.');
    if (materialProject?.busy || stroke) throw Error('Завершите текущую правку и повторите переход.');
    const work = materialProject?.work();
    const layer = work?.item;
    if (sharedSource === S.source && sharedLayer === layer && sharedRevision === revisionOfAtlas()) return sharedPacket;
    const same = sharedSource === S.source && sharedLayer === layer;
    const model = same ? sharedPacket.model : new File([work?.bytes || S.source.buffer], S.source.name, {type:'model/gltf-binary'});
    const material = S.activeMaterial ?? layer?.receipt.materialIndex;
    const maps = same && sharedPacket.material === material ? { ...sharedPacket.maps } : {};
    await activeMaps(layer?.receipt.materialIndex === material ? layer : null, maps);
    sharedSource = S.source;
    sharedLayer = layer;
    sharedRevision = revisionOfAtlas();
    return sharedPacket = { model, maps, material };
  },
  async receive(packet) {
    if (!packet) return;
    if (packet.uvEdited) throw Error('Развёртка изменилась. Для проекции нужна модель с текущей UV.');
    const file = packet.maps?.basecolor;
    const same = S.source && S.source === sharedSource && sharedPacket?.model === packet.model;
    if (packet.model && !same) {
      if (file) (await createImageBitmap(file)).close();
      if (!await loadModelFile(packet.model, { slot: packet.material })) throw Error('Замена модели отменена.');
    }
    if (!S.source) {
      sharedPacket = packet;
      if (file) status('Карта цвета принята. Выберите модель для проекции.');
      return;
    }
    if (S.materialScoped && packet.material != null && packet.material !== S.activeMaterial) {
      if (!S.materialMaps.has(packet.material)) throw Error('Для этого материала недоступна проекция на UV0.');
      selectMaterial(packet.material);
    }
    const before = same && sharedPacket.material === packet.material ? sharedPacket.maps?.basecolor : null;
    if (file && file !== before) {
      if (S.layers.length || S.paint || before) await applyColourEdit(file, before);
      else await importAtlasFile(file);
    }
    sharedSource = S.source;
    sharedLayer = materialProject?.work()?.item;
    sharedPacket = packet.model ? packet : { ...packet, model: new File([S.source.buffer], S.source.name), material: S.activeMaterial };
    sharedRevision = revisionOfAtlas();
  },
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
init().catch((e) => { console.error(e); status('ОШИБКА: ' + e.message); });
