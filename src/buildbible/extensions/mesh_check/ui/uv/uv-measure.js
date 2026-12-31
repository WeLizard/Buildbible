// Замеры и картинки развёртки: чистые функции, ничего на экране не меняют.
//   uvDiagnostics — подробный разбор по частям (для осмотра модели и агента); coverage — занятое место и наложения;
//   faceColors — цвет каждой грани в выбранном показе; drawLayout — та же раскраска на плоскости: остров на модели и в развёртке одного цвета.
// ---------------------------------------------------------------- диагностика
export function uvDiagnostics(meshes, res, opts = {}) {
  const W = res * res;
  const grid = opts.overlapGrid || 1024;
  const out = { res, meshes: [] };
  for (const m of meshes) {
    const g = m.geometry;
    const pos = g.attributes.position, uv = g.attributes.uv;
    const idx = g.index;
    const tris = idx ? idx.count / 3 : pos.count / 3;
    const r = { name: m.name || '(без имени)', hasUV: !!uv, uvSets: ['uv', 'uv1', 'uv2'].filter((k) => g.attributes[k]).length, tris, degenerate3D: 0, degenerateUV: 0, flippedUV: 0, rhoMin: Infinity, rhoMax: 0, rhoMean: 0, anisoMax: 0, anisoMean: 0, overlapAreaRatio: 0, mirrorOverlapRatio: 0, chartCount: 0 };
    if (!uv) { r.rhoMin = 0; out.meshes.push(r); continue; }
    let rhoSum = 0, rhoW = 0, anSum = 0, anN = 0;
    const P = [0, 1, 2].map(() => [0, 0, 0]), U = [0, 1, 2].map(() => [0, 0]);
    const triUV = new Array(tris);
    const evidence = opts.issueLimit ? { degenerate3D: [], degenerateUV: [], flippedUV: [], stretch: [], overlap: [] } : null;
    for (let t = 0; t < tris; t++) {
      for (let k = 0; k < 3; k++) {
        const i = idx ? idx.getX(t * 3 + k) : t * 3 + k;
        P[k][0] = pos.getX(i); P[k][1] = pos.getY(i); P[k][2] = pos.getZ(i);
        U[k][0] = uv.getX(i); U[k][1] = uv.getY(i);
      }
      triUV[t] = [U[0][0], U[0][1], U[1][0], U[1][1], U[2][0], U[2][1]];
      const e1 = [P[1][0] - P[0][0], P[1][1] - P[0][1], P[1][2] - P[0][2]];
      const e2 = [P[2][0] - P[0][0], P[2][1] - P[0][1], P[2][2] - P[0][2]];
      const cr = [e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0]];
      const a3 = Math.hypot(cr[0], cr[1], cr[2]) / 2;
      const d1 = [U[1][0] - U[0][0], U[1][1] - U[0][1]], d2 = [U[2][0] - U[0][0], U[2][1] - U[0][1]];
      const auv = (d1[0] * d2[1] - d1[1] * d2[0]) / 2;
      if (a3 < 1e-12) { r.degenerate3D++; evidence?.degenerate3D.push({triangle:t}); continue; }
      if (auv === 0) { r.degenerateUV++; evidence?.degenerateUV.push({triangle:t}); continue; }
      const rho = Math.sqrt(Math.abs(auv) * W / a3);
      r.rhoMin = Math.min(r.rhoMin, rho); r.rhoMax = Math.max(r.rhoMax, rho);
      rhoSum += rho * a3; rhoW += a3;
      const l1 = Math.hypot(e1[0], e1[1], e1[2]);
      const u1 = e1.map((v) => v / l1);
      const dot = e2[0] * u1[0] + e2[1] * u1[1] + e2[2] * u1[2];
      const p2 = [e2[0] - dot * u1[0], e2[1] - dot * u1[1], e2[2] - dot * u1[2]];
      const l2 = Math.hypot(p2[0], p2[1], p2[2]);
      if (l2 < 1e-12) continue;
      const c1 = [d1[0] / l1, d1[1] / l1];
      const c2 = [(d2[0] - dot * c1[0]) / l2, (d2[1] - dot * c1[1]) / l2];
      const a = c1[0] * c1[0] + c2[0] * c2[0], b = c1[0] * c1[1] + c2[0] * c2[1], c = c1[1] * c1[1] + c2[1] * c2[1];
      const tr = a + c, det = a * c - b * b;
      const disc = Math.sqrt(Math.max(0, tr * tr / 4 - det));
      const s1 = Math.sqrt(Math.max(0, tr / 2 + disc)), s2 = Math.sqrt(Math.max(0, tr / 2 - disc));
      if (s2 > 1e-9) {
        const an = s1 / s2;
        r.anisoMax = Math.max(r.anisoMax, an); anSum += an; anN++;
        if(evidence && an >= 4)evidence.stretch.push({triangle:t,anisotropy:an});
      }
    }
    if (!r.rhoMax) r.rhoMin = 0;
    r.rhoMean = rhoW ? rhoSum / rhoW : 0;
    r.anisoMean = anN ? anSum / anN : 0;
    const ov = overlapCoverage(triUV, grid, evidence?.overlap);
    r.overlapAreaRatio = ov.overlap; r.mirrorOverlapRatio = ov.mirror;
    const labels = chartLabels(triUV);
    r.chartCount = countChartLabels(labels);
    r.flippedUV = flippedInCharts(triUV, labels, evidence?.flippedUV);
    if(evidence){
      evidence.stretch.sort((a,b)=>b.anisotropy-a.anisotropy||a.triangle-b.triangle);
      evidence.overlap.sort((a,b)=>b.overlapSamples-a.overlapSamples||a.triangle-b.triangle);
      const chartFirst=new Map();
      for(let t=0;t<labels.length;t++)if(labels[t]>=0&&!chartFirst.has(labels[t]))chartFirst.set(labels[t],t);
      r.issues=Object.fromEntries(Object.entries(evidence).map(([kind,rows])=>[kind,{
        total:rows.length,
        examples:rows.slice(0,opts.issueLimit).map(row=>triangleEvidence(row, m, triUV, labels, chartFirst)),
      }]));
    }
    for (const k of ['rhoMin', 'rhoMax', 'rhoMean', 'anisoMax', 'anisoMean', 'overlapAreaRatio', 'mirrorOverlapRatio']) r[k] = +r[k].toFixed(4);
    out.meshes.push(r);
  }
  return out;
}

// Растровая оценка: доля занятых пикселей, покрытых несколькими треугольниками.
// Зеркалирование (разное направление намотки перекрывающихся треугольников) — отдельная доля.
function overlapCoverage(triUV, G, examples) {
  const cov = new Uint16Array(G * G), pos = new Uint8Array(G * G), neg = new Uint8Array(G * G);
  for (const t of triUV) {
    if (!t) continue;
    const sign = (t[2] - t[0]) * (t[5] - t[1]) - (t[3] - t[1]) * (t[4] - t[0]);
    rasterTri(t[0], t[1], t[2], t[3], t[4], t[5], G, G, (x, y) => {
      const p = y * G + x; cov[p]++; if (sign >= 0) pos[p] = 1; else neg[p] = 1;
    });
  }
  let covered = 0, over = 0, mirror = 0;
  for (let p = 0; p < G * G; p++) {
    if (cov[p] > 0) covered++;
    if (cov[p] > 1) { over++; if (pos[p] && neg[p]) mirror++; }
  }
  if(examples && over)for(let triangle=0;triangle<triUV.length;triangle++){
    const q=triUV[triangle];
    if(!q)continue;
    let overlapSamples=0;
    rasterTri(...q,G,G,(x,y)=>{if(cov[y*G+x]>1)overlapSamples++;});
    if(overlapSamples)examples.push({triangle,overlapSamples});
  }
  return { overlap: covered ? over / covered : 0, mirror: covered ? mirror / covered : 0, covered };
}

// метки чартов = связные компоненты треугольников по общим UV-рёбрам (вершины сварены по UV), -1 для вырожденных.
function chartLabels(triUV) {
  const n = triUV.length;
  const labels = new Int32Array(n).fill(-1);
  if (!n) return labels;
  const key = (u, v) => Math.round(u * 1e5) + ':' + Math.round(v * 1e5);
  const edgeMap = new Map();
  const parent = new Int32Array(n); for (let i = 0; i < n; i++) parent[i] = i;
  const find = (a) => { while (parent[a] !== a) { parent[a] = parent[parent[a]]; a = parent[a]; } return a; };
  const union = (a, b) => { a = find(a); b = find(b); if (a !== b) parent[a] = b; };
  for (let t = 0; t < n; t++) {
    const q = triUV[t]; if (!q) continue;
    const k = [key(q[0], q[1]), key(q[2], q[3]), key(q[4], q[5])];
    for (let e = 0; e < 3; e++) {
      const a = k[e], b = k[(e + 1) % 3];
      const ek = a < b ? a + '|' + b : b + '|' + a;
      const prev = edgeMap.get(ek);
      if (prev !== undefined) union(t, prev); else edgeMap.set(ek, t);
    }
  }
  for (let t = 0; t < n; t++) if (triUV[t]) labels[t] = find(t);
  return labels;
}

function countChartLabels(labels) {
  const roots = new Set(); for (let t = 0; t < labels.length; t++) if (labels[t] >= 0) roots.add(labels[t]);
  return roots.size;
}

// flipped = треугольники, чья намотка UV противоположна эталону их чарта (внутри чарта).
// Абсолютный знак не дефект: независимо параметризованные чарты легитимно имеют любую глобальную ориентацию
// (xatlas fixWinding выравнивает только первый чарт; остальные сохраняют свою намотку — mixedCharts=0 на практике).
function flippedInCharts(triUV, labels, examples) {
  const ref = new Map();
  let flipped = 0;
  for (let t = 0; t < triUV.length; t++) {
    const q = triUV[t]; if (!q) continue;
    const sign = (q[2] - q[0]) * (q[5] - q[1]) - (q[3] - q[1]) * (q[4] - q[0]);
    if (Math.abs(sign) < 1e-12) continue;
    const c = labels[t], s = sign > 0 ? 1 : -1;
    if (!ref.has(c)) ref.set(c, s);
    else if (s !== ref.get(c)) { flipped++; examples?.push({triangle:t}); }
  }
  return flipped;
}

function triangleEvidence(row, mesh, triUV, labels, chartFirst){
  const t=row.triangle, geometry=mesh.geometry, pos=geometry.attributes.position;
  const ids=[0,1,2].map(i=>geometry.index?geometry.index.getX(t*3+i):t*3+i);
  const matrix=mesh.matrixWorld?.elements;
  const points=ids.map(id=>{
    const x=pos.getX(id), y=pos.getY(id), z=pos.getZ(id);
    return matrix?[matrix[0]*x+matrix[4]*y+matrix[8]*z+matrix[12],
      matrix[1]*x+matrix[5]*y+matrix[9]*z+matrix[13],
      matrix[2]*x+matrix[6]*y+matrix[10]*z+matrix[14]]:[x,y,z];
  });
  const center=[0,1,2].map(i=>(points[0][i]+points[1][i]+points[2][i])/3);
  const a=points[1].map((x,i)=>x-points[0][i]), b=points[2].map((x,i)=>x-points[0][i]);
  const cross=[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
  const length=Math.hypot(...cross);
  return {...row,part:mesh.userData?.partKey??null,chartFirstTriangle:chartFirst.get(labels[t])??null,
    uvCorners:[[triUV[t][0],triUV[t][1]],[triUV[t][2],triUV[t][3]],[triUV[t][4],triUV[t][5]]],
    center,normal:length>0?cross.map(x=>x/length):null,surfaceArea:length/2};
}

//Rasterizer общего назначения: треугольник в нормализованных UV [0,1], сетка W×H, callback на пиксель.
function rasterTri(u0, v0, u1, v1, u2, v2, W, H, cb) {
  const x0 = u0 * W, y0 = v0 * H, x1 = u1 * W, y1 = v1 * H, x2 = u2 * W, y2 = v2 * H;
  const minX = Math.max(0, Math.floor(Math.min(x0, x1, x2))), maxX = Math.min(W - 1, Math.ceil(Math.max(x0, x1, x2)));
  const minY = Math.max(0, Math.floor(Math.min(y0, y1, y2))), maxY = Math.min(H - 1, Math.ceil(Math.max(y0, y1, y2)));
  const area = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0);
  if (Math.abs(area) < 1e-12) return;
  const inv = 1 / area;
  for (let y = minY; y <= maxY; y++) {
    for (let x = minX; x <= maxX; x++) {
      const px = x + 0.5, py = y + 0.5;
      const w0 = ((x1 - px) * (y2 - py) - (y1 - py) * (x2 - px)) * inv;
      const w1 = ((x2 - px) * (y0 - py) - (y2 - py) * (x0 - px)) * inv;
      const w2 = 1 - w0 - w1;
      if (w0 >= -1e-6 && w1 >= -1e-6 && w2 >= -1e-6) cb(x, y, w0, w1, w2);
    }
  }
}

// uvs — [{index, uv}] всех частей. fill — доля занятого места, overlap — доля занятого, где лежат два куска и больше.
export function coverage(uvs, grid = 1024, mark = null) {
  const seen = new Uint8Array(grid * grid); let fill = 0, over = 0; const each = (fn) => uvs.forEach(({ index, uv }, i) => { for (let f = 0; f < index.length / 3; f++) { const [a, b, c] = [0, 1, 2].map((k) => index[f * 3 + k] * 2); inside(uv[a], uv[a + 1], uv[b], uv[b + 1], uv[c], uv[c + 1], grid, fn, i, f); } });
  each((p) => { if (!seen[p]) { seen[p] = 1; fill++; } else if (seen[p] === 1) { seen[p] = 2; over++; } }); if (mark) each((p, i, f) => { if (seen[p] === 2) mark(i, f); });
  return { fill: fill / (grid * grid), overlap: fill ? over / fill : 0 };
}
// точки сетки строго внутри треугольника: общее ребро соседей наложением не считается
export function inside(u0, v0, u1, v1, u2, v2, N, fn, i, f) {
  const x0 = u0 * N - 0.5, y0 = v0 * N - 0.5, x1 = u1 * N - 0.5, y1 = v1 * N - 0.5, x2 = u2 * N - 0.5, y2 = v2 * N - 0.5, area = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0); if (Math.abs(area) < 1e-9) return; const s = area < 0 ? -1 : 1, e = 1e-4 * Math.abs(area);
  for (let y = Math.max(0, Math.ceil(Math.min(y0, y1, y2))); y <= Math.min(N - 1, Math.floor(Math.max(y0, y1, y2))); y++) for (let x = Math.max(0, Math.ceil(Math.min(x0, x1, x2))); x <= Math.min(N - 1, Math.floor(Math.max(x0, x1, x2))); x++)
    if (((x1 - x) * (y2 - y) - (y1 - y) * (x2 - x)) * s > e && ((x2 - x) * (y0 - y) - (y2 - y) * (x0 - x)) * s > e && ((x0 - x) * (y1 - y) - (y0 - y) * (x1 - x)) * s > e) fn(y * N + x, i, f);
}

const mix = (a, b, t) => a.map((v, k) => v + (b[k] - v) * t), CLAY = [0.86, 0.85, 0.83], COLD = [0.2, 0.42, 0.95], HOT = [0.96, 0.25, 0.2];
export function islandColor(n) { const h = 0.07 + ((n * 0.61803398875) % 1) * 0.72, s = 0.42 + 0.2 * ((n * 7) % 3) / 2, l = 0.62 + 0.12 * ((n * 5) % 3) / 2, f = (k) => { const x = (k + h * 12) % 12; return l - s * Math.min(l, 1 - l) * Math.max(-1, Math.min(x - 3, 9 - x, 1)); }; return [f(0), f(8), f(4)]; }
// mode: islands — остров своего цвета; stretch — синее сжато, красное растянуто; density — где краски меньше или больше среднего; overlap — красное лежит друг на друге
export function faceColors(parts, uvs, ids, mode) {
  const out = parts.map((p) => new Float32Array(p.G.nf * 3).fill(1)); if (mode === 'islands') { let base = 0; parts.forEach((p, i) => { let top = 0; for (let f = 0; f < p.G.nf; f++) { out[i].set(islandColor(base + ids[i][f]), f * 3); if (ids[i][f] > top) top = ids[i][f]; } base += top + 1; }); return out; }
  if (mode === 'overlap') { out.forEach((c) => { for (let k = 0; k < c.length; k++) c[k] = CLAY[k % 3]; }); coverage(uvs, 2048, (i, f) => out[i].set(HOT, f * 3)); return out; }
  let flat = 0, whole = 0; const rows = parts.map((p, i) => { const { index, uv } = uvs[i], row = new Float64Array(p.G.nf * 2); for (let f = 0; f < p.G.nf; f++) { const [a, b, c] = [0, 1, 2].map((k) => index[f * 3 + k] * 2), A = Math.abs((uv[b] - uv[a]) * (uv[c + 1] - uv[a + 1]) - (uv[b + 1] - uv[a + 1]) * (uv[c] - uv[a])) / 2; row[f * 2] = A; flat += A; whole += p.G.area[f]; if (mode === 'stretch') row[f * 2 + 1] = skew(p.G, f, index, uv); } return row; }), scale = flat / whole || 1;
  parts.forEach((p, i) => { for (let f = 0; f < p.G.nf; f++) { const d = Math.log2(rows[i][f * 2] / (p.G.area[f] * scale || 1e-12) || 1e-9) / 2; let c = CLAY; if (mode === 'density') c = mix(CLAY, d < 0 ? HOT : COLD, Math.min(1, Math.max(0, Math.abs(d) - 0.08))); else { const s = Math.min(1, Math.max(0, Math.log2(rows[i][f * 2 + 1]) - 0.15)); c = mix(CLAY, HOT, s); } out[i].set(c, f * 3); } });
  return out;
}
export function skew(G, f, index, uv) {      // во сколько раз грань вытянута на развёртке: 1 — форма сохранена
  const [a, b, c] = [0, 1, 2].map((k) => G.F[f * 3 + k] * 3), [p, q, r] = [0, 1, 2].map((k) => index[f * 3 + k] * 2), P = G.P, x = [0, 1, 2].map((k) => P[b + k] - P[a + k]), y = [0, 1, 2].map((k) => P[c + k] - P[a + k]), l = Math.hypot(...x) || 1e-12, t = (x[0] * y[0] + x[1] * y[1] + x[2] * y[2]) / l, h = 2 * G.area[f] / l; if (h < 1e-12) return 1;
  const u1 = (uv[q] - uv[p]) / l, v1 = (uv[q + 1] - uv[p + 1]) / l, u2 = (uv[r] - uv[p] - u1 * t) / h, v2 = (uv[r + 1] - uv[p + 1] - v1 * t) / h, m = (u1 * u1 + u2 * u2 + v1 * v1 + v2 * v2) / 2, det = Math.abs(u1 * v2 - u2 * v1), k = Math.sqrt(Math.max(0, m * m - det * det)); return Math.sqrt((m + k) / Math.max(m - k, 1e-12 * m, 1e-300));
}

export function meshUV(mesh) { const g = mesh.geometry, uv = g.attributes.uv, n = uv ? uv.count : 0, out = new Float32Array(n * 2); for (let i = 0; i < n; i++) { out[i * 2] = uv.getX(i); out[i * 2 + 1] = uv.getY(i); } return uv ? [{ index: g.index ? g.index.array : Uint32Array.from({ length: n }, (_, i) => i), uv: out }] : []; }
export function drawLayout(canvas, uvs, colors = null, { line = 'rgba(20,18,22,.8)' } = {}) {
  const N = canvas.width, g = canvas.getContext('2d'); g.fillStyle = '#141418'; g.fillRect(0, 0, N, N); const img = g.getImageData(0, 0, N, N), D = img.data;
  uvs.forEach(({ index, uv }, i) => { for (let f = 0; f < index.length / 3; f++) { const [a, b, c] = [0, 1, 2].map((k) => index[f * 3 + k] * 2), q = colors ? colors[i] : null, r = q ? q[f * 3] * 255 : 238, s = q ? q[f * 3 + 1] * 255 : 226, t = q ? q[f * 3 + 2] * 255 : 236; rasterTri(uv[a], uv[a + 1], uv[b], uv[b + 1], uv[c], uv[c + 1], N, N, (x, y) => { const p = (y * N + x) * 4; D[p] = r; D[p + 1] = s; D[p + 2] = t; D[p + 3] = 255; }); } });
  g.putImageData(img, 0, 0); g.strokeStyle = line; g.lineWidth = Math.max(1, N / 900); g.beginPath();
  uvs.forEach(({ index, uv }) => { const once = new Map(); for (let k = 0; k < index.length; k++) { const a = index[k], b = index[k % 3 === 2 ? k - 2 : k + 1], key = [a, b].map((v) => uv[v * 2].toFixed(5) + ',' + uv[v * 2 + 1].toFixed(5)).sort().join('|'); once.set(key, once.has(key) ? null : [a, b]); } for (const e of once.values()) if (e) { g.moveTo(uv[e[0] * 2] * N, uv[e[0] * 2 + 1] * N); g.lineTo(uv[e[1] * 2] * N, uv[e[1] * 2 + 1] * N); } });
  g.stroke(); return canvas;
}
