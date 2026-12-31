// Насколько место на виду: 0 — спрятано, 1 — открыто и смотрит на зрителя. По этой карте швы уходят туда, где их не видно.
// Модель снимается глубиной с 26 сторон; вид спереди и с боков весит больше, чем сзади, сверху и снизу. Перёд модели — +Z.
const N = 384;

export function openness({ THREE, renderer }, parts) {
  const scene = new THREE.Scene(), mat = new THREE.ShaderMaterial({ side: THREE.DoubleSide, vertexShader: 'varying float vZ; void main(){ vec4 e = modelViewMatrix * vec4(position, 1.); vZ = -e.z; gl_Position = projectionMatrix * e; }', fragmentShader: 'varying float vZ; void main(){ gl_FragColor = vec4(vZ); }' });
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const { G } of parts) { const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(Float32Array.from(G.P), 3)); g.setIndex(new THREE.BufferAttribute(Uint32Array.from(G.F), 1)); const m = new THREE.Mesh(g, mat); m.frustumCulled = false; scene.add(m); for (let i = 0; i < G.P.length; i++) { const k = i % 3; if (G.P[i] < lo[k]) lo[k] = G.P[i]; if (G.P[i] > hi[k]) hi[k] = G.P[i]; } }
  const c = lo.map((x, k) => (x + hi[k]) / 2), R = Math.hypot(...lo.map((x, k) => hi[k] - x)) / 2 || 1, cam = new THREE.OrthographicCamera(-R, R, R, -R, 0, R * 4), target = new THREE.WebGLRenderTarget(N, N, { type: THREE.FloatType, format: THREE.RGBAFormat, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter });
  const saved = { target: renderer.getRenderTarget(), color: renderer.getClearColor(new THREE.Color()).clone(), alpha: renderer.getClearAlpha(), auto: renderer.autoClear, clip: renderer.clippingPlanes }, px = new Float32Array(N * N * 4), sum = parts.map(({ G }) => new Float64Array(G.ne)); let whole = 0;
  // точка ребра чуть приподнята над поверхностью, иначе она закрывает сама себя
  const at = parts.map(({ G }) => { const out = new Float32Array(G.ne * 6); for (let e = 0; e < G.ne; e++) { const f = G.ef[e * 2], g = G.ef[e * 2 + 1], near = [f, g].filter((q) => q >= 0), a = G.ev[e * 2], b = G.ev[e * 2 + 1]; let n = [0, 1, 2].map((k) => near.reduce((s, q) => s + G.N[q * 3 + k], 0)); const l = Math.hypot(...n) || 1; n = n.map((x) => x / l); for (let k = 0; k < 3; k++) { out[e * 6 + k] = (G.P[a * 3 + k] + G.P[b * 3 + k]) / 2 + n[k] * R * 0.004; out[e * 6 + 3 + k] = n[k]; } } return out; });
  try {
    renderer.setRenderTarget(target); renderer.autoClear = true; renderer.clippingPlanes = []; renderer.setClearColor(0xffffff, 1);
    for (let x = -1; x <= 1; x++) for (let y = -1; y <= 1; y++) for (let z = -1; z <= 1; z++) {
      if (!x && !y && !z) continue; const l = Math.hypot(x, y, z), d = [x / l, y / l, z / l], w = (d[2] > 0.5 ? 1 : d[2] > -0.1 ? 0.75 : 0.4) * (d[1] < -0.5 ? 0.3 : d[1] > 0.9 ? 0.5 : 1); whole += w;
      cam.position.set(...c.map((v, k) => v + d[k] * R * 2)); cam.up.set(0, Math.abs(d[1]) > 0.9 ? 0 : 1, Math.abs(d[1]) > 0.9 ? 1 : 0); cam.lookAt(...c); cam.updateMatrixWorld(true); cam.updateProjectionMatrix(); renderer.render(scene, cam); renderer.readRenderTargetPixels(target, 0, 0, N, N, px);
      const m = cam.matrixWorldInverse.elements;
      at.forEach((A, i) => { for (let e = 0; e < A.length / 6; e++) { const o = e * 6, face = A[o + 3] * d[0] + A[o + 4] * d[1] + A[o + 5] * d[2]; if (face <= 0.05) continue; const [px0, py0, pz0] = [A[o], A[o + 1], A[o + 2]], sx = m[0] * px0 + m[4] * py0 + m[8] * pz0 + m[12], sy = m[1] * px0 + m[5] * py0 + m[9] * pz0 + m[13], sz = -(m[2] * px0 + m[6] * py0 + m[10] * pz0 + m[14]), u = Math.floor((sx / R + 1) / 2 * N), v = Math.floor((sy / R + 1) / 2 * N); if (u < 0 || v < 0 || u >= N || v >= N) continue; const q = (v * N + u) * 4, depth = px[q + 3] === 1 && px[q] === 1 ? Infinity : px[q]; if (sz <= depth + R * 0.004) sum[i][e] += w * face; } });
    }
  } finally { renderer.setRenderTarget(saved.target); renderer.autoClear = saved.auto; renderer.clippingPlanes = saved.clip; renderer.setClearColor(saved.color, saved.alpha); target.dispose(); mat.dispose(); scene.children.forEach((m) => m.geometry.dispose()); }
  return sum.map((s) => Float32Array.from(s, (v) => Math.min(1, v / (whole * 0.22))));      // 0,22 — столько набирает открытое место на груди: выше этого уже «на виду»
}
