// «Авто-стык»: где верхнему слою уступить нижним — по близости цвета (минимальный разрез графа, как в сшивке панорам:
// Kwatra et al. 2003 «Graphcut Textures»; поиск потока — Boykov–Kolmogorov 2004).
// Работает в атласе (тексель = узел, соседи — только внутри своего острова UV), поэтому результат сразу ложится в маску слоя.
// Описание правил: docs/superpowers/specs/2026-11-15-projection-studio-layer-model.md, раздел «Авто-стык».

// D = { W, A, B, ids } из baker.seamInputs: A — слой сам по себе (rgb в гамме, a = пригодность u, 0..255),
// B — то, что под ним (rgb, a = пригодность владельца или 0, если там никого), ids — номер острова (0 — нет модели).
// Возвращает { label: Uint8Array W×W (0 — слой здесь не красит, 1 — красит, 2 — уступает), stats }.
export function seamCut(D, o = {}) {
  const { W, A, B, ids } = D, N = W * W;
  const uOwn = o.uOwn ?? 0.12;      // ниже этого слой и так не красит (правило стопки)
  const uYield = o.uYield ?? 0.3;   // скользящий угол или край кадра: обязан уступить, если под ним есть цвет
  const uCore = o.uCore ?? 0.97;    // слой видит точку почти в лоб: красит всегда
  // верхний слой уступает только у своих кромок: предпочтение ему (mu) больше, чем выигрыш от лучшего ракурса снизу (lam),
  // так шов сдвигается внутрь лишь там, где этим покупается заметно более близкий цвет. Проверено на копии сессии
  // (Низ-Зад_32 над 10 слоями): lam 0.05 / mu 0.01 отдавали нижним 29% слоя, 0.02 / 0.015 — 20%, шов короче и ближе по цвету.
  const lam = o.lambda ?? 0.02;     // вес качества ракурса против цены шва
  const mu = o.mu ?? 0.015;         // предпочтение верхнему слою
  const kap = o.kappa ?? 4;         // шов охотнее идёт по краям рисунка (граница пряди), там он незаметен
  const eps = o.eps ?? 0.002;
  const cls = new Uint8Array(N);    // 0 — не наш, 1 — обязан красить, 2 — обязан уступить, 3 — решает разрез
  let nOverlap = 0;
  for (let i = 0; i < N; i++) {
    if (!ids[i]) continue;
    const a = A[i * 4 + 3] / 255; if (a < uOwn) continue;
    if (!B[i * 4 + 3]) { cls[i] = 1; continue; }      // под слоем никого: слой обязан красить
    nOverlap++;
    cls[i] = a < uYield ? 2 : a >= uCore ? 1 : 3;
  }
  const diff = (i) => (Math.abs(A[i * 4] - B[i * 4]) + Math.abs(A[i * 4 + 1] - B[i * 4 + 1]) + Math.abs(A[i * 4 + 2] - B[i * 4 + 2])) / 765;
  const grad = (X, i, j) => (Math.abs(X[i * 4] - X[j * 4]) + Math.abs(X[i * 4 + 1] - X[j * 4 + 1]) + Math.abs(X[i * 4 + 2] - X[j * 4 + 2])) / 765;
  const bOwned = (i) => B[i * 4 + 3] > 0, aSees = (i) => A[i * 4 + 3] / 255 >= uOwn;
  // цена разреза между соседями i и j: чем больше разница двух картинок в этих точках, тем дороже; на краях рисунка дешевле
  const wEdge = (i, j) => {
    const di = bOwned(i) && aSees(i) ? diff(i) : null, dj = bOwned(j) && aSees(j) ? diff(j) : null;
    const d = (di ?? dj ?? 0) + (dj ?? di ?? 0);
    const g = (aSees(i) && aSees(j) ? grad(A, i, j) : 0) + (bOwned(i) && bOwned(j) ? grad(B, i, j) : 0);
    return d / (1 + kap * g) + eps;
  };
  const node = new Int32Array(N).fill(-1); let n = 0;
  for (let i = 0; i < N; i++) if (cls[i] === 3) node[i] = n++;
  const label = new Uint8Array(N);
  for (let i = 0; i < N; i++) label[i] = cls[i] === 0 ? 0 : cls[i] === 2 ? 2 : 1;
  if (n) {
    const tr = new Float64Array(n), head = new Int32Array(n).fill(-1);
    const cap0 = [], to0 = [], next0 = [];
    const addEdge = (p, q, w) => {      // неориентированное ребро: дуги p→q и q→p парой (a и a^1)
      const a = to0.length;
      to0.push(q, p); cap0.push(w, w); next0.push(head[p], head[q]); head[p] = a; head[q] = a + 1;
    };
    const NB = [1, -1, W, -W];
    for (let i = 0; i < N; i++) {
      const p = node[i]; if (p < 0) continue;
      const uA = A[i * 4 + 3] / 255, uB = B[i * 4 + 3] / 255;
      tr[p] += (lam * (1 - uB) + mu) - lam * (1 - uA);      // уступить стоит (1 − uB), красить — (1 − uA)
      const x = i % W;
      for (let k = 0; k < 4; k++) {
        if ((k === 0 && x === W - 1) || (k === 1 && x === 0)) continue;
        const j = i + NB[k]; if (j < 0 || j >= N || ids[j] !== ids[i]) continue;
        const c = cls[j];
        if (c === 3) { if (k === 0 || k === 2) addEdge(p, node[j], wEdge(i, j)); }
        else if (c === 1) tr[p] += wEdge(i, j);                       // сосед красится слоем: уступив, получим шов здесь
        else if (c === 2 || (c === 0 && bOwned(j))) tr[p] -= wEdge(i, j);   // сосед у нижних: красим — шов здесь
      }
    }
    const cut = maxflowBK(n, tr, head, Int32Array.from(next0), Int32Array.from(to0), Float64Array.from(cap0));
    for (let i = 0; i < N; i++) { const p = node[i]; if (p >= 0) label[i] = cut.src[p] ? 1 : 2; }
  }
  // счёт: доли и разница цветов на шве — до (слой красит всё, что видит: шов по краю его видимости) и после авто-стыка.
  // Разница считается только там, где есть обе картинки; шов — пары соседей одного острова, где цвет переходит от слоя к нижним.
  const both = (i) => bOwned(i) && aSees(i);
  const pairD = (i, j) => { const a = both(i) ? diff(i) : null, b = both(j) ? diff(j) : null; return a === null && b === null ? null : ((a ?? b) + (b ?? a)) / 2; };
  const lowerAt = (i, lab) => (lab[i] === 2 || (lab[i] === 0 && bOwned(i)));      // точку красят нижние
  const layerAt = (i, lab) => lab[i] === 1;
  const base = new Uint8Array(N); for (let i = 0; i < N; i++) base[i] = cls[i] ? 1 : 0;
  const seamStats = (lab) => {
    let sN = 0, sD = 0;
    for (let i = 0; i < N; i++) {
      if (!ids[i]) continue; const x = i % W;
      for (const j of [x < W - 1 ? i + 1 : -1, i + W < N ? i + W : -1]) {
        if (j < 0 || ids[j] !== ids[i]) continue;
        if (!((layerAt(i, lab) && lowerAt(j, lab)) || (layerAt(j, lab) && lowerAt(i, lab)))) continue;
        const d = pairD(i, j); if (d === null) continue; sN++; sD += d;
      }
    }
    return { n: sN, d: sN ? sD / sN : 0 };
  };
  let kept = 0, yielded = 0, ovD = 0, ovN = 0;
  for (let i = 0; i < N; i++) {
    if (!label[i]) continue;
    if (label[i] === 1) kept++; else yielded++;
    if (both(i)) { ovD += diff(i); ovN++; }
  }
  const s0 = seamStats(base), s1 = seamStats(label), tot = kept + yielded;
  return { label, stats: { W, texels: tot, overlap: nOverlap, free: n, kept: tot ? kept / tot : 0, yielded: tot ? yielded / tot : 0,
    seamBefore: s0.n, seamDiffBefore: s0.d, seamTexels: s1.n, seamDiff: s1.d, overlapDiff: ovN ? ovD / ovN : 0 } };
}

// Boykov–Kolmogorov: максимальный поток / минимальный разрез. tr[p] > 0 — дуга от истока (красить), < 0 — к стоку (уступить).
// Дуги парные: a и a^1 — встречные. Возвращает { flow, src: Uint8Array (1 — узел остался со стороны истока) }.
export function maxflowBK(n, tr, head, next, to, cap) {
  const NONE = -3, TERM = -1, ORPH = -2, EPS = 1e-12;
  const parent = new Int32Array(n).fill(NONE), sink = new Uint8Array(n), dist = new Int32Array(n), ts = new Int32Array(n), inQ = new Uint8Array(n);
  let q = [], qh = 0; const orph = [];
  const activate = (j) => { if (!inQ[j]) { q.push(j); inQ[j] = 1; } };
  for (let i = 0; i < n; i++) {
    if (tr[i] > EPS) { parent[i] = TERM; sink[i] = 0; dist[i] = 1; activate(i); }
    else if (tr[i] < -EPS) { parent[i] = TERM; sink[i] = 1; dist[i] = 1; activate(i); }
  }
  let TIME = 0, flow = 0;
  for (;;) {
    // рост деревьев
    let mid = -1;
    while (qh < q.length) {
      const i = q[qh];
      if (parent[i] === NONE) { qh++; inQ[i] = 0; continue; }
      const si = sink[i];
      for (let a = head[i]; a !== -1; a = next[a]) {
        if (!(si === 0 ? cap[a] > EPS : cap[a ^ 1] > EPS)) continue;
        const j = to[a];
        if (parent[j] === NONE) { parent[j] = a ^ 1; sink[j] = si; dist[j] = dist[i] + 1; ts[j] = ts[i]; activate(j); }
        else if (sink[j] !== si) { mid = si === 0 ? a : (a ^ 1); break; }
        else if (ts[j] <= ts[i] && dist[j] > dist[i] && parent[j] !== ORPH) { parent[j] = a ^ 1; ts[j] = ts[i]; dist[j] = dist[i] + 1; }
      }
      if (mid !== -1) break;
      qh++; inQ[i] = 0;
    }
    if (qh > 65536 && qh > q.length / 2) { q = q.slice(qh); qh = 0; }
    if (mid === -1) break;
    TIME++;
    // пропуск потока по найденному пути
    const u = to[mid ^ 1], v = to[mid];
    let b = cap[mid], x = u;
    while (parent[x] !== TERM) { b = Math.min(b, cap[parent[x] ^ 1]); x = to[parent[x]]; }
    b = Math.min(b, tr[x]);
    x = v;
    while (parent[x] !== TERM) { b = Math.min(b, cap[parent[x]]); x = to[parent[x]]; }
    b = Math.min(b, -tr[x]);
    cap[mid] -= b; cap[mid ^ 1] += b;
    for (x = u; ;) {
      const a = parent[x];
      if (a === TERM) { tr[x] -= b; if (tr[x] <= EPS) { tr[x] = 0; parent[x] = ORPH; orph.push(x); } break; }
      cap[a ^ 1] -= b; cap[a] += b; const nx = to[a];
      if (cap[a ^ 1] <= EPS) { parent[x] = ORPH; orph.push(x); }
      x = nx;
    }
    for (x = v; ;) {
      const a = parent[x];
      if (a === TERM) { tr[x] += b; if (tr[x] >= -EPS) { tr[x] = 0; parent[x] = ORPH; orph.push(x); } break; }
      cap[a] -= b; cap[a ^ 1] += b; const nx = to[a];
      if (cap[a] <= EPS) { parent[x] = ORPH; orph.push(x); }
      x = nx;
    }
    flow += b;
    // усыновление сирот
    while (orph.length) {
      const i = orph.pop(), si = sink[i];
      let best = -1, bestD = Infinity;
      for (let a = head[i]; a !== -1; a = next[a]) {
        if (!(si === 0 ? cap[a ^ 1] > EPS : cap[a] > EPS)) continue;
        const j = to[a];
        if (parent[j] === NONE || sink[j] !== si) continue;
        let d = 0, y = j, ok = false;
        for (;;) {
          if (ts[y] === TIME) { d += dist[y]; ok = true; break; }
          const p = parent[y]; d++;
          if (p === TERM) { ts[y] = TIME; dist[y] = 1; ok = true; break; }
          if (p === ORPH || p === NONE) break;
          y = to[p];
        }
        if (!ok) continue;
        if (d < bestD) { best = a; bestD = d; }
        for (let y2 = j; ts[y2] !== TIME; y2 = to[parent[y2]]) { ts[y2] = TIME; dist[y2] = d--; }
      }
      if (best !== -1) { parent[i] = best; ts[i] = TIME; dist[i] = bestD + 1; continue; }
      for (let a = head[i]; a !== -1; a = next[a]) {
        const j = to[a], p = parent[j];
        if (p === NONE || sink[j] !== si) continue;
        if (si === 0 ? cap[a ^ 1] > EPS : cap[a] > EPS) activate(j);
        if (p !== TERM && p !== ORPH && to[p] === i) { parent[j] = ORPH; orph.push(j); }
      }
      parent[i] = NONE;
    }
  }
  const src = new Uint8Array(n);
  for (let i = 0; i < n; i++) src[i] = parent[i] !== NONE && sink[i] === 0 ? 1 : 0;
  return { flow, src };
}
