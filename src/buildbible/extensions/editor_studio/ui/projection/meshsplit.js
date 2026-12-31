// Разбиение единого меша на части: сначала группы материалов, иначе несвязные геометрические оболочки.
// Буферы вершин общие с исходной геометрией — у каждой части свой только индекс, поэтому память почти не растёт.
// Семантической сегментации непрерывной сетки здесь нет: части определяются только тем, что задано геометрией.

const MAX_SHELLS = 24;      // зубы и мелочь дают десятки оболочек: список частей не должен взрываться

export function splitMeshParts(THREE, src, matNames = []) {
  const g = src.geometry, pos = g.attributes.position;
  if (!pos) return { items: [], note: 'нет вершин' };
  if (src.isSkinnedMesh) return { items: [], note: 'скин: части не разделяются' };
  if (Object.keys(g.morphAttributes || {}).some((k) => g.morphAttributes[k].length)) return { items: [], note: 'морфы: части не разделяются' };
  const I = g.index ? g.index.array : null, n = I ? I.length : pos.count;
  const vi = (t) => (I ? I[t] : t);
  const groups = (g.groups || []).filter((x) => x.count > 0);
  const mi = [...new Set(groups.map((x) => x.materialIndex || 0))].sort((a, b) => a - b);
  if (mi.length > 1) {
    const items = [];
    for (const m of mi) {
      const idx = [], triangleOffsets = [];
      let preservesTriangles = true;
      for (const gr of groups) {
        if ((gr.materialIndex || 0) !== m) continue;
        preservesTriangles = preservesTriangles && gr.start % 3 === 0 && gr.count % 3 === 0;
        for (let i = gr.start; i < gr.start + gr.count; i++) idx.push(vi(i));
        for (let i = gr.start; i + 2 < gr.start + gr.count; i += 3) triangleOffsets.push(i);
      }
      if (idx.length) items.push({ geometry: subGeometry(THREE, g, pos, idx), sourceTriangles: preservesTriangles ? sourceTriangles(triangleOffsets) : new Uint32Array(), suffix: 'm' + m, label: matNames[m] || 'материал ' + (m + 1), matName: matNames[m] || '', tris: idx.length / 3 });
    }
    if (items.length > 1) return { items, note: '' };
    items.forEach((it) => it.geometry.dispose());
  }
  const shells = connectedShells(g, pos, n, vi);
  if (shells.length > MAX_SHELLS) return { items: [], note: `оболочек ${shells.length} — не разбиваю (лимит ${MAX_SHELLS})` };
  if (shells.length < 2) return { items: [], note: 'частей нет: одна непрерывная сетка, материал один' };
  const items = shells.map((tris, i) => {
    const idx = [];
    for (const t of tris) idx.push(vi(t), vi(t + 1), vi(t + 2));
    return { geometry: subGeometry(THREE, g, pos, idx), sourceTriangles: sourceTriangles(tris), suffix: 's' + i, label: 'оболочка ' + (i + 1), matName: matNames[0] || '', tris: tris.length };
  });
  return { items, note: '' };
}

function sourceTriangles(offsets) {
  return Uint32Array.from(offsets, offset => offset / 3);
}

export function inspectMeshShells(THREE, mesh) {
  const geometry = mesh.geometry, position = geometry.attributes.position;
  const index = geometry.index;
  const vertexAt = offset => index ? index.getX(offset) : offset;
  const count = index ? index.count : position.count;
  const shells = connectedShells(geometry, position, count, vertexAt);
  const byTriangle = new Int32Array(Math.floor(count / 3));
  for (const [id, offsets] of shells.entries())
    for (const offset of offsets) byTriangle[offset / 3] = id;
  const records = new Map();
  return triangle => {
    if (!Number.isInteger(triangle) || triangle < 0 || triangle >= byTriangle.length) return null;
    const id = byTriangle[triangle];
    if (records.has(id)) return records.get(id);
    const offsets = shells[id];
    const bounds = new THREE.Box3(), point = new THREE.Vector3();
    for (const offset of offsets) for (let j = 0; j < 3; j++)
      bounds.expandByPoint(point.fromBufferAttribute(position, vertexAt(offset + j)).applyMatrix4(mesh.matrixWorld));
    const record = {
      firstTriangle: offsets[0] / 3, triangleCount: offsets.length,
      boundsWorld: { min: bounds.min.toArray(), max: bounds.max.toArray() },
      triangles: offsets.length <= 512 ? offsets.map(offset => offset / 3) : null,
    };
    records.set(id, record);
    return record;
  };
}

function subGeometry(THREE, g, pos, idx) {
  const sub = new THREE.BufferGeometry();
  for (const k of Object.keys(g.attributes)) sub.setAttribute(k, g.attributes[k]);
  const Arr = pos.count > 65535 ? Uint32Array : Uint16Array;
  sub.setIndex(new THREE.BufferAttribute(new Arr(idx), 1));
  // общие атрибуты описывают весь исходный меш: границы части считаем по её индексу, иначе центр и габарит части были бы как у всего меша
  const box = new THREE.Box3(), v = new THREE.Vector3();
  for (const i of idx) box.expandByPoint(v.fromBufferAttribute(pos, i));
  sub.boundingBox = box;
  sub.boundingSphere = new THREE.Sphere(); box.getBoundingSphere(sub.boundingSphere);
  return sub;
}

function connectedShells(g, pos, n, vi) {
  // жёсткие кромки дублируют вершины на каждый фейс (нормали и UV разные): связность считаем по сваренным позициям,
  // иначе куб или кресло рассыпаются на сотни отдельных граней и упираются в лимит оболочек
  if (!g.boundingBox) g.computeBoundingBox();
  const bb = g.boundingBox;
  const eps = Math.max(1e-9, Math.max(bb.max.x - bb.min.x, bb.max.y - bb.min.y, bb.max.z - bb.min.z) * 1e-5);
  const rep = new Int32Array(pos.count), weld = new Map(), arr = pos.array;
  for (let i = 0; i < pos.count; i++) {
    const key = Math.round(arr[i * 3] / eps) + ',' + Math.round(arr[i * 3 + 1] / eps) + ',' + Math.round(arr[i * 3 + 2] / eps);
    const w = weld.get(key);
    if (w === undefined) { weld.set(key, i); rep[i] = i; } else rep[i] = w;
  }
  const parent = new Int32Array(pos.count);
  for (let i = 0; i < pos.count; i++) parent[i] = i;
  const find = (x) => { let r = x; while (parent[r] !== r) r = parent[r]; while (parent[x] !== r) { const nx = parent[x]; parent[x] = r; x = nx; } return r; };
  const union = (a, b) => { const ra = find(a), rb = find(b); if (ra !== rb) parent[Math.max(ra, rb)] = Math.min(ra, rb); };
  for (let t = 0; t + 2 < n; t += 3) { union(rep[vi(t)], rep[vi(t + 1)]); union(rep[vi(t)], rep[vi(t + 2)]); }
  const map = new Map();
  for (let t = 0; t + 2 < n; t += 3) { const r = find(rep[vi(t)]); let a = map.get(r); if (!a) { a = []; map.set(r, a); } a.push(t); }
  return [...map.values()];      // порядок по первому треугольнику оболочки: результат воспроизводим
}
