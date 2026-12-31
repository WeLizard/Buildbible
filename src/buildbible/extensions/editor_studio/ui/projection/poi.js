// Редактор точек интереса (окно по типу субъекта). Работает на черновике:
// правки живут в черновике и попадают в состояние и общую историю только по «Применить».
// Карта = живой орто-контур модели (неоновый розовый) + светящиеся маркеры в проекциях точек интереса.

const N = 512;                       // разрешение карты силуэта
const HUMAN_ROWS = [
  ['BODY', 'Всё тело'], ['HEAD', 'Голова'], ['FACE', 'Лицо'], ['NECK', 'Шея'],
  ['CHEST', 'Грудь'], ['TORSO', 'Торс'], ['BELLY', 'Живот'], ['PELVIS', 'Таз'],
  ['THIGH_L', 'Бедро (Л)'], ['THIGH_R', 'Бедро (П)'], ['KNEE_L', 'Колено (Л)'], ['KNEE_R', 'Колено (П)'],
  ['SHIN_L', 'Голень (Л)'], ['SHIN_R', 'Голень (П)'], ['FOOT_L', 'Стопа (Л)'], ['FOOT_R', 'Стопа (П)'],
  ['HAND_L', 'Кисть (Л)'], ['HAND_R', 'Кисть (П)'], ['ELBOW_L', 'Локоть (Л)'], ['ELBOW_R', 'Локоть (П)'],
];
const PRESETS = [
  ['auto', 'Авто-объём'], ['furniture', 'Мебель'], ['tech', 'Техника'], ['transport', 'Транспорт'],
  ['weapon', 'Оружие'], ['prop', 'Пропс / Декор'], ['arch', 'Архитектура'], ['custom', 'Кастом'],
];
const MODES = [['faces', 'Опорные грани'], ['corners', 'Углы (8)'], ['grid', 'Сетка 3×3×3'], ['free', 'Свободный']];
const VIEW_BTNS = [['FRONT', 'Спереди'], ['BACK', 'Сзади'], ['LEFT', 'Слева'], ['RIGHT', 'Справа'], ['FL', '3/4 (Л)'], ['FR', '3/4 (П)'], ['TOP', 'Сверху'], ['BOTTOM', 'Снизу']];
const FACE_NAMES = ['Низ', 'Верх', 'Лево', 'Право', 'Зад', 'Перед'];

const clone = (o) => JSON.parse(JSON.stringify(o));

export function initPOI(ctx) {
  const { S, $, THREE, status, markDirty, hist, meshes, renderMapView, renderPOIs, applyPOI, syncZoneUI, updateZoneVisual, VIEWS, parts } = ctx;
  const V3 = THREE.Vector3;
  let modal = null, draft = null, opened = false, tab = 'human';
  let mapDir = [0, 0, 1], mapArea = 1, mapCam = null, baseHalf = 1, mapCenter = null, silCanvas = null;
  let selId = null, drag = null, depthPrev = 0, uid = 0;
  const ray = new THREE.Raycaster();

  const ext = () => S.subject.ext || 1;
  const bbox = () => S.subject.bbox;
  const isObject = () => tab === 'object';
  const userPts = () => draft.pois.filter((p) => p.user);
  const sel = () => draft.pois.find((p) => p.id === selId) || null;
  const hidden = (id) => draft.poiHidden.includes(id);

  // ---------------------------------------------------------------- черновик
  function ensureDraft() {
    if (draft) return;
    draft = { pois: clone(S.pois), poiHidden: clone(S.poiHidden), poiPreset: S.poiPreset, poiMode: S.poiMode };
  }
  function syncRel(p) {
    const bb = bbox(); if (!bb || !p.rel) return;
    p.rel = [0, 1, 2].map((i) => (p.point[i] - bb.min[i]) / Math.max(1e-9, bb.max[i] - bb.min[i]));
  }

  // ---------------------------------------------------------------- геометрия предмета (только геометрические ориентиры, без семантики)
  function surfaceSamples(maxN) {
    // выборка по площади поверхности (не по числу вершин), детерминированный сид
    const tris = []; let total = 0, totalTri = 0;
    const a = new V3(), b = new V3(), c = new V3(), ab = new V3(), ac = new V3();
    for (const m of meshes) { if (!m.visible) continue; const pos = m.geometry.attributes.position, idx = m.geometry.index; totalTri += (idx ? idx.count : pos.count) / 3; }
    const step = Math.max(1, Math.floor(totalTri / 20000));
    for (const m of meshes) {
      if (!m.visible) continue;
      const pos = m.geometry.attributes.position, idx = m.geometry.index, n = idx ? idx.count : pos.count;
      for (let i = 0; i + 2 < n; i += 3 * step) {
        const i0 = idx ? idx.getX(i) : i, i1 = idx ? idx.getX(i + 1) : i + 1, i2 = idx ? idx.getX(i + 2) : i + 2;
        a.fromBufferAttribute(pos, i0).applyMatrix4(m.matrixWorld);
        b.fromBufferAttribute(pos, i1).applyMatrix4(m.matrixWorld);
        c.fromBufferAttribute(pos, i2).applyMatrix4(m.matrixWorld);
        const area = ab.subVectors(b, a).cross(ac.subVectors(c, a)).length() * 0.5;
        if (area <= 1e-12) continue;
        tris.push({ a: a.clone(), b: b.clone(), c: c.clone(), area }); total += area;
      }
    }
    if (!tris.length) return [];
    let seed = 123456789;
    const rnd = () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
    const pts = [], count = Math.min(maxN, 4000);
    for (let k = 0; k < count; k++) {
      let r = rnd() * total, ti = 0;
      while (ti < tris.length - 1 && r > tris[ti].area) { r -= tris[ti].area; ti++; }
      const t = tris[ti]; let u = rnd(), w = rnd(); if (u + w > 1) { u = 1 - u; w = 1 - w; }
      pts.push(t.a.clone().addScaledVector(new V3().subVectors(t.b, t.a), u).addScaledVector(new V3().subVectors(t.c, t.a), w));
    }
    return pts;
  }
  function kmeans(pts, K) {
    if (pts.length < K) return pts.slice();
    const cents = [pts[0].clone()];
    while (cents.length < K) { let bi = 0, bd = -1; pts.forEach((p, i) => { const d = Math.min(...cents.map((c) => c.distanceToSquared(p))); if (d > bd) { bd = d; bi = i; } }); cents.push(pts[bi].clone()); }
    const asg = new Int32Array(pts.length);
    for (let it = 0; it < 12; it++) {
      pts.forEach((p, i) => { let bj = 0, bd = 1e18; cents.forEach((c, j) => { const d = c.distanceToSquared(p); if (d < bd) { bd = d; bj = j; } }); asg[i] = bj; });
      const sums = cents.map(() => ({ s: new V3(), n: 0 }));
      pts.forEach((p, i) => { sums[asg[i]].s.add(p); sums[asg[i]].n++; });
      cents.forEach((c, j) => { if (sums[j].n) c.copy(sums[j].s).multiplyScalar(1 / sums[j].n); });
    }
    return cents.map((c) => { let b = pts[0], bd = 1e18; for (const p of pts) { const d = p.distanceToSquared(c); if (d < bd) { bd = d; b = p; } } return b.clone(); });
  }
  function partCenters() {
    const out = [];
    for (const p of parts() || []) {
      const m = meshes.find((x) => x.userData.partKey === p.key); if (!m) continue;
      const box = new THREE.Box3().setFromObject(m); if (box.isEmpty()) continue;
      out.push({ name: p.name, pt: box.getCenter(new V3()) });
    }
    return out;
  }
  function buildObjectAuto(preset, mode) {
    const bb = bbox(); if (!bb) return [];
    const min = new V3(...bb.min), max = new V3(...bb.max), ctr = min.clone().add(max).multiplyScalar(0.5), e = ext();
    const out = [];
    const push = (id, name, pt, size) => out.push({ id, key: null, name, point: pt.toArray(), size, rIn: size * 0.33, rOut: size * 0.6, fall: true, dir: [0, 0, 1], user: false });
    push('o_ctr', 'Центр', ctr, e * 0.5);
    if (preset === 'custom') return out;
    if (mode === 'corners') {
      let i = 0;
      for (const x of [min.x, max.x]) for (const y of [min.y, max.y]) for (const z of [min.z, max.z]) push('o_c' + i, 'Угол ' + (++i), new V3(x, y, z), e * 0.15);
    } else if (mode === 'faces') {
      const f = [
        new V3(ctr.x, min.y, ctr.z), new V3(ctr.x, max.y, ctr.z),
        new V3(min.x, ctr.y, ctr.z), new V3(max.x, ctr.y, ctr.z),
        new V3(ctr.x, ctr.y, min.z), new V3(ctr.x, ctr.y, max.z),
      ];
      f.forEach((p, i) => push('o_f' + i, FACE_NAMES[i], p, e * 0.3));
    } else if (mode === 'grid') {
      let i = 0; const fr = [0.2, 0.5, 0.8];
      for (const fx of fr) for (const fy of fr) for (const fz of fr) push('o_g' + i, 'Сетка ' + (++i), new V3(min.x + fx * (max.x - min.x), min.y + fy * (max.y - min.y), min.z + fz * (max.z - min.z)), e * 0.2);
    }
    if (preset === 'auto') {
      const pts = surfaceSamples(4000);
      kmeans(pts, 6).forEach((c, j) => push('o_r' + j, 'Область ' + (j + 1), c, e * 0.35));
    } else {
      partCenters().forEach((p, i) => push('o_p' + i, p.name, p.pt, e * 0.3));
    }
    return out;
  }
  function regenerateObject() {
    draft.pois = buildObjectAuto(draft.poiPreset, draft.poiMode).concat(userPts());
    if (selId && !draft.pois.some((p) => p.id === selId)) selId = null;
  }

  // ---------------------------------------------------------------- разметка окна
  function el(tag, cls, html) { const n = document.createElement(tag); if (cls) n.className = cls; if (html != null) n.innerHTML = html; return n; }
  function buildDOM() {
    if (modal) return;
    modal = el('div', '', ''); modal.id = 'poiModal'; modal.style.display = 'none';
    const panel = el('div', 'poiPanel'); panel.tabIndex = -1;
    panel.innerHTML =
      '<div class="poiHead"><b>Редактор точек</b><span id="poiSubj"></span><button id="poiClose" title="Закрыть (Отмена)">×</button></div>' +
      '<div class="poiTabs">' +
      '<button data-ptab="human">Персонаж</button><button data-ptab="object">Предмет</button><button data-ptab="custom">Свои точки</button>' +
      '</div>' +
      '<div class="poiBody">' +
      '<div class="poiLeft">' +
      '<div id="poiHuman"><h4>Части тела</h4><div id="poiCheck"></div></div>' +
      '<div id="poiObject"><h4>Пресеты точек</h4><div id="poiPresets"></div><h4>Режим точек</h4><div id="poiModes"></div></div>' +
      '<div id="poiCustom"><h4>Свои точки</h4><button id="poiCustomAdd">+ Добавить точку</button><div class="hint">Точки запоминаются как пользовательские и переживают пересчёт автоматики.</div></div>' +
      '<h4>Список точек</h4><div id="poiList"></div>' +
      '</div>' +
      '<div class="poiCenter"><canvas id="poiMap" width="' + N + '" height="' + N + '"></canvas>' +
      '<div class="poiToolbar"><button id="poiAddPt" title="Добавить точку в центр карты">+ точка</button><button id="poiDelPt" title="Удалить выбранную точку">удалить</button>' +
      '<label class="poiDepthL">Глубина<input id="poiDepth" type="range" min="-1" max="1" step="0.01" value="0"></label></div></div>' +
      '<div class="poiRight">' +
      '<h4>Ракурс карты</h4><div class="poiViews" id="poiViews"></div>' +
      '<h4>Фокус точки</h4>' +
      '<div class="row"><label>X</label><input id="poiFX" type="range"><span class="v" id="poiFXV"></span></div>' +
      '<div class="row"><label>Y</label><input id="poiFY" type="range"><span class="v" id="poiFYV"></span></div>' +
      '<div class="row"><label>Z</label><input id="poiFZ" type="range"><span class="v" id="poiFZV"></span></div>' +
      '<h4>Размер области в кадре</h4><div class="row"><input id="poiArea" type="range" min="0.4" max="2.5" step="0.05" value="1"><span class="v" id="poiAreaV">1.00</span></div>' +
      '<div class="poiActions"><button id="poiReset">Сброс</button><button id="poiCancel">Отмена</button><button id="poiApply" class="primary">Применить</button></div>' +
      '</div></div>';
    modal.appendChild(panel); document.body.appendChild(modal);

    $('#poiClose').addEventListener('click', close);
    $('#poiCancel').addEventListener('click', close);
    $('#poiApply').addEventListener('click', apply);
    $('#poiReset').addEventListener('click', () => { draft = null; ensureDraft(); if (S.subject.resolved === 'object') regenerateObject(); selId = null; resetViewUI(); buildLeft(); buildList(); refreshMap(); updateSelUI(); });
    panel.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } });
    modal.addEventListener('pointerdown', (e) => { if (e.target === modal) close(); });
    for (const b of panel.querySelectorAll('[data-ptab]')) b.addEventListener('click', () => setTab(b.dataset.ptab));
    $('#poiAddPt').addEventListener('click', () => { addAtCenter(); });
    $('#poiCustomAdd').addEventListener('click', () => { addAtCenter(); });
    $('#poiDelPt').addEventListener('click', () => { if (selId) remove(selId); });
    $('#poiDepth').addEventListener('input', (e) => {
      const p = sel(); if (!p || !mapCam) return;
      const val = parseFloat(e.target.value), d = val - depthPrev; depthPrev = val;
      const fwd = new V3().subVectors(mapCenter, mapCam.position).normalize();
      p.point = new V3(...p.point).addScaledVector(fwd, d).toArray(); syncRel(p); drawMap(); updateSelUI(false);
    });
    for (const [i, id] of ['poiFX', 'poiFY', 'poiFZ'].entries()) {
      $('#' + id).addEventListener('input', (e) => { const p = sel(); if (!p) return; p.point[i] = parseFloat(e.target.value); syncRel(p); drawMap(); updateSelUI(false); });
    }
    $('#poiArea').addEventListener('input', (e) => { mapArea = parseFloat(e.target.value); $('#poiAreaV').textContent = mapArea.toFixed(2); updateFrustum(); drawMap(); });
    const cv = $('#poiMap');
    cv.addEventListener('pointerdown', onDown);
    cv.addEventListener('pointermove', onMove);
    cv.addEventListener('pointerup', onUp);
    cv.addEventListener('pointercancel', onUp);
  }
  function setTab(t) {
    if (!modal) return;
    tab = t;
    for (const b of modal.querySelectorAll('[data-ptab]')) b.classList.toggle('on', b.dataset.ptab === t);
    $('#poiHuman').style.display = t === 'human' ? '' : 'none';
    $('#poiObject').style.display = t === 'object' ? '' : 'none';
    $('#poiCustom').style.display = t === 'custom' ? '' : 'none';
    buildLeft(); buildList(); drawMap();
  }
  function buildLeft() {
    const chk = $('#poiCheck'); chk.innerHTML = '';
    for (const [key, label] of HUMAN_ROWS) {
      const p = draft.pois.find((x) => x.key === key);
      const lab = el('label', 'poiChk'); const cb = el('input'); cb.type = 'checkbox';
      cb.checked = !!p && !hidden(p.id); cb.disabled = !p;
      cb.addEventListener('change', () => { if (!p) return; if (cb.checked) draft.poiHidden = draft.poiHidden.filter((x) => x !== p.id); else if (!hidden(p.id)) draft.poiHidden.push(p.id); buildList(); drawMap(); });
      lab.appendChild(cb); lab.appendChild(document.createTextNode(' ' + label)); chk.appendChild(lab);
    }
    const pr = $('#poiPresets'); pr.innerHTML = '';
    for (const [key, label] of PRESETS) {
      const b = el('button', 'poiOpt' + (draft.poiPreset === key ? ' on' : ''), label);
      b.addEventListener('click', () => setPreset(key));
      pr.appendChild(b);
    }
    const md = $('#poiModes'); md.innerHTML = '';
    for (const [key, label] of MODES) {
      const b = el('button', 'poiOpt' + (draft.poiMode === key ? ' on' : ''), label);
      b.addEventListener('click', () => { draft.poiMode = key; regenerateObject(); buildLeft(); buildList(); updateSelUI(); drawMap(); });
      md.appendChild(b);
    }
    const vw = $('#poiViews'); vw.innerHTML = '';
    for (const [key, label] of VIEW_BTNS) {
      const b = el('button', '', label); b.title = (VIEWS[key] || [label])[0];
      b.classList.toggle('on', mapDir.join() === (VIEWS[key] ? VIEWS[key][1].join() : ''));
      b.addEventListener('click', () => { mapDir = (VIEWS[key] ? VIEWS[key][1] : [0, 0, 1]).slice(); buildLeft(); refreshMap(); });
      vw.appendChild(b);
    }
  }
  function buildList() {
    const box = $('#poiList'); box.innerHTML = '';
    for (const p of draft.pois) {
      const row = el('div', 'poiRow' + (p.id === selId ? ' sel' : '') + (hidden(p.id) ? ' hid' : ''));
      const nm = el('button', 'poiName', ''); nm.textContent = p.name; nm.title = 'Выбрать точку';
      nm.addEventListener('click', () => { selId = p.id; buildList(); updateSelUI(); drawMap(); });
      const eye = el('button', 'poiEye', hidden(p.id) ? '–' : '●'); eye.title = hidden(p.id) ? 'Показать' : 'Скрыть';
      eye.addEventListener('click', () => { if (hidden(p.id)) draft.poiHidden = draft.poiHidden.filter((x) => x !== p.id); else draft.poiHidden.push(p.id); buildList(); buildLeft(); drawMap(); });
      const del = el('button', 'poiDel', '×'); del.title = 'Удалить';
      del.addEventListener('click', () => remove(p.id));
      row.append(nm, eye, del); box.appendChild(row);
    }
  }
  function resetViewUI() {
    mapDir = [0, 0, 1]; mapArea = 1; $('#poiArea').value = '1'; $('#poiAreaV').textContent = '1.00';
  }
  function updateSelUI(resetDepth = true) {
    const p = sel(), bb = bbox();
    for (const [i, id] of ['poiFX', 'poiFY', 'poiFZ'].entries()) {
      const s = $('#' + id), v = $('#' + id + 'V');
      const lo = bb ? bb.min[i] : -1, hi = bb ? bb.max[i] : 1;
      s.min = lo; s.max = hi; s.step = (hi - lo) / 200 || 0.01;
      s.disabled = !p; s.value = p ? p.point[i] : (lo + hi) / 2; v.textContent = p ? p.point[i].toFixed(2) : '–';
    }
    if (resetDepth) { depthPrev = 0; $('#poiDepth').value = '0'; }
    $('#poiDepth').disabled = !p;
    $('#poiDelPt').disabled = !p;
  }

  // ---------------------------------------------------------------- карта
  function updateFrustum() {
    if (!mapCam) return;
    const h = baseHalf * mapArea;
    mapCam.left = -h; mapCam.right = h; mapCam.top = h; mapCam.bottom = -h; mapCam.updateProjectionMatrix();
  }
  function refreshMap() {
    const mv = renderMapView(mapDir, N);
    if (!mv) { mapCam = null; silCanvas = null; drawMap(); return; }
    mapCam = mv.cam; baseHalf = mv.half; mapCenter = mv.center;
    updateFrustum();
    silCanvas = document.createElement('canvas'); silCanvas.width = silCanvas.height = N;
    drawContour(silCanvas.getContext('2d'), mv.buf, N);
    drawMap();
  }
  // граница силуэта → замкнутые ломаные → сглаженный неоновый контур (внутренность остаётся тёмной)
  function drawContour(g, buf, n) {
    const at = (x, y) => x >= 0 && y >= 0 && x < n && y < n && buf[((n - 1 - y) * n + x) * 4] > 127;   // буфер RGBA снизу вверх
    const segs = [];
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
      if (!at(x, y)) continue;
      if (!at(x, y - 1)) segs.push([x, y, x + 1, y]);
      if (!at(x, y + 1)) segs.push([x, y + 1, x + 1, y + 1]);
      if (!at(x - 1, y)) segs.push([x, y, x, y + 1]);
      if (!at(x + 1, y)) segs.push([x + 1, y, x + 1, y + 1]);
    }
    const adj = new Map();
    segs.forEach((s, i) => {
      for (const k of [s[0] + ',' + s[1], s[2] + ',' + s[3]]) { if (!adj.has(k)) adj.set(k, []); adj.get(k).push(i); }
    });
    const used = new Uint8Array(segs.length), loops = [];
    for (let i = 0; i < segs.length; i++) {
      if (used[i]) continue;
      used[i] = 1;
      const s = segs[i], startK = s[0] + ',' + s[1];
      const pts = [[s[0], s[1]]];
      let ptK = s[2] + ',' + s[3];
      pts.push([s[2], s[3]]);
      while (ptK !== startK) {
        const ni = (adj.get(ptK) || []).find((j) => !used[j]);
        if (ni === undefined) break;
        used[ni] = 1;
        const t = segs[ni], k0 = t[0] + ',' + t[1], k1 = t[2] + ',' + t[3];
        if (k0 === ptK) { pts.push([t[2], t[3]]); ptK = k1; } else { pts.push([t[0], t[1]]); ptK = k0; }
      }
      if (pts.length > 3) loops.push(pts);
    }
    const path = (pts) => {                     // квадратичные кривые через середины рёбер: мягкая «сплайновая» линия
      const m = pts.length;
      g.beginPath();
      g.moveTo((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2);
      for (let i = 1; i <= m; i++) {
        const p = pts[i % m], r = pts[(i + 1) % m];
        g.quadraticCurveTo(p[0], p[1], (p[0] + r[0]) / 2, (p[1] + r[1]) / 2);
      }
      g.closePath();
    };
    g.save();
    g.lineJoin = g.lineCap = 'round';
    g.shadowColor = '#ff2fd6'; g.shadowBlur = 10;
    g.strokeStyle = '#ff4fe0'; g.lineWidth = 2.2;
    for (const pts of loops) { path(pts); g.stroke(); }
    g.shadowBlur = 0; g.strokeStyle = '#ffb3ef'; g.lineWidth = 1;
    for (const pts of loops) { path(pts); g.stroke(); }
    g.restore();
  }
  function project(pt) {
    const v = new V3(...pt).project(mapCam);
    return [(v.x * 0.5 + 0.5) * N, N - (v.y * 0.5 + 0.5) * N];
  }
  function occluded(pt) {
    if (!mapCam || !mapCenter) return false;
    const fwd = new V3().subVectors(mapCenter, mapCam.position).normalize();
    const dist = mapCam.position.distanceTo(mapCenter);
    const origin = new V3(...pt).addScaledVector(fwd, -dist);   // луч из плоскости камеры вдоль взгляда (орто)
    ray.set(origin, fwd); ray.far = dist + ext();
    const hit = ray.intersectObjects(meshes.filter((m) => m.visible), false)[0];
    return !!hit && hit.distance < dist - Math.max(1e-4, ext() * 0.005);
  }
  function drawMap() {
    const cv = $('#poiMap'); if (!cv) return;
    const g = cv.getContext('2d');
    g.setTransform(1, 0, 0, 1, 0, 0); g.clearRect(0, 0, N, N);
    g.fillStyle = '#101014'; g.fillRect(0, 0, N, N);
    if (!mapCam) { g.fillStyle = '#9a9aa6'; g.font = '14px sans-serif'; g.fillText('нет модели', 20, 30); return; }
    if (silCanvas) { g.save(); g.translate(N / 2, N / 2); g.scale(1 / mapArea, 1 / mapArea); g.translate(-N / 2, -N / 2); g.drawImage(silCanvas, 0, 0); g.restore(); }
    if (isObject()) drawBBox(g);
    for (const p of draft.pois) {
      if (hidden(p.id)) continue;
      const [sx, sy] = project(p.point);
      const occ = occluded(p.point), selr = p.id === selId;
      g.save();
      g.globalAlpha = occ ? 0.45 : 1;
      g.shadowColor = 'rgba(255,106,136,.9)'; g.shadowBlur = occ ? 4 : 12;
      g.fillStyle = '#ff6a88'; g.beginPath(); g.arc(sx, sy, selr ? 7 : 5, 0, Math.PI * 2); g.fill();
      g.shadowBlur = 0;
      g.setLineDash(occ ? [3, 3] : []);
      g.strokeStyle = occ ? 'rgba(255,154,171,.7)' : '#ffd0da'; g.lineWidth = 1.5;
      g.beginPath(); g.arc(sx, sy, selr ? 10 : 8, 0, Math.PI * 2); g.stroke();
      g.restore();
    }
  }
  function drawBBox(g) {
    const bb = bbox(); if (!bb) return;
    const min = bb.min, max = bb.max, corners = [];
    for (let i = 0; i < 8; i++) corners.push(project([i & 1 ? max[0] : min[0], i & 2 ? max[1] : min[1], i & 4 ? max[2] : min[2]]));
    g.save(); g.strokeStyle = 'rgba(255,106,136,.55)'; g.lineWidth = 1; g.setLineDash([]);
    for (let i = 0; i < 8; i++) for (let j = i + 1; j < 8; j++) { const d = i ^ j; if (d === 1 || d === 2 || d === 4) { g.beginPath(); g.moveTo(corners[i][0], corners[i][1]); g.lineTo(corners[j][0], corners[j][1]); g.stroke(); } }
    g.setLineDash([2, 3]); g.strokeStyle = 'rgba(255,154,171,.5)';
    if (draft.poiMode === 'corners') for (const c of corners) { g.beginPath(); g.arc(c[0], c[1], 3, 0, Math.PI * 2); g.stroke(); }
    if (draft.poiMode === 'faces') {
      const ctr = [(min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2];
      const f = [[ctr[0], min[1], ctr[2]], [ctr[0], max[1], ctr[2]], [min[0], ctr[1], ctr[2]], [max[0], ctr[1], ctr[2]], [ctr[0], ctr[1], min[2]], [ctr[0], ctr[1], max[2]]];
      for (const pt of f) { const [x, y] = project(pt); g.beginPath(); g.moveTo(x - 4, y); g.lineTo(x + 4, y); g.moveTo(x, y - 4); g.lineTo(x, y + 4); g.stroke(); }
    }
    g.restore();
  }

  // ---------------------------------------------------------------- перетаскивание (глубина вдоль взгляда сохраняется)
  function canvasXY(e) { const r = $('#poiMap').getBoundingClientRect(); return [(e.clientX - r.left) * N / r.width, (e.clientY - r.top) * N / r.height]; }
  function onDown(e) {
    if (!mapCam) return;
    const [cx, cy] = canvasXY(e); let best = null, bd = 144;
    for (const p of draft.pois) { if (hidden(p.id)) continue; const [sx, sy] = project(p.point); const d = (sx - cx) ** 2 + (sy - cy) ** 2; if (d < bd) { bd = d; best = p; } }
    selId = best ? best.id : null;
    buildList(); updateSelUI(); drawMap();
    if (best) { drag = { id: best.id, x: cx, y: cy, orig: best.point.slice() }; try { $('#poiMap').setPointerCapture(e.pointerId); } catch (_) {} }
  }
  function onMove(e) {
    if (!drag || !mapCam) return;
    const p = draft.pois.find((x) => x.id === drag.id); if (!p) return;
    const [cx, cy] = canvasXY(e);
    const right = new V3(1, 0, 0).applyQuaternion(mapCam.quaternion), up = new V3(0, 1, 0).applyQuaternion(mapCam.quaternion);
    const s = 2 * baseHalf * mapArea / N;
    const np = new V3(...drag.orig).addScaledVector(right, (cx - drag.x) * s).addScaledVector(up, -(cy - drag.y) * s);
    p.point = np.toArray(); syncRel(p); drawMap(); updateSelUI(false);
  }
  function onUp(e) { if (drag) { try { $('#poiMap').releasePointerCapture(e.pointerId); } catch (_) {} drag = null; } }

  // ---------------------------------------------------------------- публичные действия
  function createUserPoint(name, pt) {
    const bb = bbox(), e = ext(), size = S.zone.size || e * 0.3;
    const p = { id: 'ue' + Date.now().toString(36) + (uid++), key: null, name, point: pt.toArray ? pt.toArray() : pt.slice(), size, rIn: size * 0.33, rOut: size * 0.6, fall: true, dir: mapDir.slice(), user: true };
    p.rel = bb ? [0, 1, 2].map((i) => (p.point[i] - bb.min[i]) / Math.max(1e-9, bb.max[i] - bb.min[i])) : null;
    return p;
  }
  function addAtCenter() {
    ensureDraft();
    const pt = mapCenter ? mapCenter.clone() : new V3(0, 0, 0);
    const p = createUserPoint('Точка ' + (userPts().length + 1), pt);
    draft.pois.push(p); selId = p.id; buildList(); updateSelUI(); drawMap();
    return p;
  }
  function setPreset(name) {
    buildDOM(); ensureDraft(); draft.poiPreset = name; setTab('object'); regenerateObject(); buildLeft(); buildList(); updateSelUI(); drawMap();
  }
  function add(pointObj) {
    ensureDraft();
    const p = createUserPoint(pointObj.name || 'Точка', pointObj.point || [0, 0, 0]);
    Object.assign(p, { size: pointObj.size ?? p.size, rIn: pointObj.rIn ?? p.rIn, rOut: pointObj.rOut ?? p.rOut, fall: pointObj.fall ?? p.fall, dir: pointObj.dir || p.dir });
    draft.pois.push(p); if (opened) { buildList(); drawMap(); }
    return p;
  }
  function remove(id) {
    ensureDraft();
    const p = draft.pois.find((x) => x.id === id); if (!p) return;
    if (p.user) draft.pois = draft.pois.filter((x) => x.id !== id); else if (!hidden(id)) draft.poiHidden.push(id);
    if (selId === id) selId = null;
    if (opened) { buildList(); buildLeft(); updateSelUI(); drawMap(); }
  }
  function apply() {
    ensureDraft();
    const before = { pois: clone(S.pois), poiHidden: clone(S.poiHidden), poiPreset: S.poiPreset, poiMode: S.poiMode };
    S.pois = clone(draft.pois); S.poiHidden = clone(draft.poiHidden); S.poiPreset = draft.poiPreset; S.poiMode = draft.poiMode;
    const after = { pois: clone(S.pois), poiHidden: clone(S.poiHidden), poiPreset: S.poiPreset, poiMode: S.poiMode };
    const restore = (snap) => { S.pois = clone(snap.pois); S.poiHidden = clone(snap.poiHidden); S.poiPreset = snap.poiPreset; S.poiMode = snap.poiMode; renderPOIs(); syncZoneUI(); updateZoneVisual(); markDirty(); };
    if (hist) hist.push('Редактор точек: применить', () => restore(before), () => restore(after), { raster: false });
    renderPOIs();
    const chosen = selId ? S.pois.find((p) => p.id === selId) : null;
    if (chosen) applyPOI(chosen); else { syncZoneUI(); updateZoneVisual(); }
    markDirty();
    status('Редактор точек: изменения применены.');
    draft = null; hide();
    return after.pois;
  }
  function list() { ensureDraft(); return clone(draft.pois); }

  // ---------------------------------------------------------------- открытие/закрытие
  function hide() { opened = false; if (modal) modal.style.display = 'none'; }
  function close() { draft = null; hide(); }
  function open() {
    if (!meshes.length) { status('Сначала загрузите модель: точки интереса строятся по её геометрии.'); return; }
    buildDOM(); ensureDraft();
    tab = S.subject.resolved === 'humanoid' ? 'human' : 'object';
    if (tab === 'object') regenerateObject();
    selId = null; resetViewUI();
    modal.style.display = 'flex'; opened = true;
    $('#poiSubj').textContent = (S.subject.name || '') + ' · ' + (S.subject.resolved === 'humanoid' ? 'человек' : 'предмет');
    setTab(tab); refreshMap(); updateSelUI();
    modal.querySelector('.poiPanel').focus();
  }
  function isOpen() { return opened; }

  const ob = $('#poiOpen'); if (ob) ob.addEventListener('click', open);
  return { open, close, setPreset, add, remove, apply, list, isOpen };
}