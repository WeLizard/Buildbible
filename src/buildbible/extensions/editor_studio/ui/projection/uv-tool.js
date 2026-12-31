// Швы на самой модели: линии видны, их ведут и стирают щелчком. Линию между щелчками прокладывает seamPath: по складкам, без скачков.
import { seamPath, chains } from './seams.js';

const PINK = [1, 0.31, 0.72], AMBER = [1, 0.78, 0.25], RED = [1, 0.16, 0.16], NEAR = 14;      // NEAR — притяжение к готовому шву, точек экрана
// линия и раскраска лежат чуть ближе к глазу, чем модель. Запас — в мерах самой модели: доля глубины кадра просвечивала бы сквозь тонкие стенки
const LIFT = `uniform float uLift; vec4 lifted(vec3 p){ vec4 e = modelViewMatrix * vec4(p, 1.); e.xyz += projectionMatrix[3][3] > .5 ? vec3(0., 0., uLift) : -normalize(e.xyz) * uLift; return e; }
`;
const LINE_V = LIFT + `attribute vec3 aA; attribute vec3 aB; attribute vec4 aColor; uniform vec2 uSize; uniform float uWide; varying vec4 vColor;
void main(){ vec4 a = projectionMatrix * lifted(aA), b = projectionMatrix * lifted(aB); vec2 d = (b.xy / b.w - a.xy / a.w) * uSize; float l = length(d); d = l > 1e-4 ? d / l : vec2(1., 0.);
  float w = uWide * aColor.a; vec2 o = (vec2(-d.y, d.x) * position.y + d * (position.x * 2. - 1.) * .5) * w; gl_Position = position.x > .5 ? b : a; gl_Position.xy += o / uSize * 2. * gl_Position.w * .5; vColor = aColor; }`;
const LINE_F = `varying vec4 vColor; void main(){ gl_FragColor = vec4(vColor.rgb, 1.);
#include <colorspace_fragment>
}`;
const TINT_V = LIFT + `attribute vec3 aColor; attribute vec2 aUv; varying vec3 vColor; varying vec2 vUv; varying vec3 vEye; void main(){ vColor = aColor; vUv = aUv; vec4 e = lifted(position); vEye = e.xyz; gl_Position = projectionMatrix * e; }`;
const TINT_F = `uniform float uCheck; varying vec3 vColor; varying vec2 vUv; varying vec3 vEye; void main(){ vec3 n = normalize(cross(dFdx(vEye), dFdy(vEye))); float s = .5 + .5 * abs(n.z) + .1 * n.y; vec3 c = vColor;
  if (uCheck > .5) { vec2 g = floor(vUv * uCheck); float k = mod(g.x + g.y, 2.); vec2 q = floor(vUv * uCheck / 8.); vec3 big = .62 + .3 * cos(vec3(0., 2., 4.) + q.x * 1.7 + q.y * 2.9); c = mix(vec3(.93), big * .62, k); } gl_FragColor = vec4(c * s, 1.);
#include <colorspace_fragment>
}`;

export function createSeamTool({ THREE, overlay, canvas, camera, renderer, pick, changed, hint }) {
  const root = new THREE.Group(); root.visible = false; overlay.add(root); let tinted = false; const sync = () => { root.visible = on || tinted; };      // линии видны и без инструмента: вместе с раскраской
  const quad = new Float32Array([0, -1, 0, 1, -1, 0, 1, 1, 0, 0, -1, 0, 1, 1, 0, 0, 1, 0]), size = new THREE.Vector2(), lift = { line: { value: 0 }, tint: { value: 0 } };
  const lines = (wide) => { const g = new THREE.InstancedBufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(quad, 3)); g.instanceCount = 0; const m = new THREE.Mesh(g, new THREE.ShaderMaterial({ vertexShader: LINE_V, fragmentShader: LINE_F, side: THREE.DoubleSide, uniforms: { uSize: { value: size }, uWide: { value: wide }, uLift: lift.line } })); m.frustumCulled = false; root.add(m); return m; };
  const fill = (mesh, segments) => {      // segments: [ax, ay, az, bx, by, bz, r, g, b, толщина]
    const n = segments.length / 10, a = new Float32Array(n * 3), b = new Float32Array(n * 3), c = new Float32Array(n * 4); for (let i = 0; i < n; i++) { for (let k = 0; k < 3; k++) { a[i * 3 + k] = segments[i * 10 + k]; b[i * 3 + k] = segments[i * 10 + 3 + k]; } for (let k = 0; k < 4; k++) c[i * 4 + k] = segments[i * 10 + 6 + k]; }
    const g = mesh.geometry; g.dispose(); for (const [name, data, w] of [['aA', a, 3], ['aB', b, 3], ['aColor', c, 4]]) g.setAttribute(name, new THREE.InstancedBufferAttribute(data, w)); g.instanceCount = n; g._maxInstanceCount = n;
  };
  const seams = lines(2.6), live = lines(4.2), dots = new THREE.Points(new THREE.BufferGeometry(), new THREE.ShaderMaterial({ transparent: true, depthTest: false, uniforms: { uScale: { value: 1 } }, vertexShader: `attribute vec4 aDot; uniform float uScale; varying vec3 vC; void main(){ vC = aDot.rgb; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); gl_PointSize = aDot.a * uScale; }`, fragmentShader: `varying vec3 vC; void main(){ float r = length(gl_PointCoord - .5); if (r > .5) discard; gl_FragColor = vec4(r > .34 ? vec3(1.) : vC, 1.);
#include <colorspace_fragment>
}` }));
  dots.frustumCulled = false; dots.renderOrder = 9; seams.renderOrder = 7; live.renderOrder = 8; root.add(dots);
  const tint = new THREE.Group(); root.add(tint); const tintMat = new THREE.ShaderMaterial({ vertexShader: TINT_V, fragmentShader: TINT_F, side: THREE.DoubleSide, uniforms: { uCheck: { value: 0 }, uLift: lift.tint } });
  let parts = [], on = false, tool = 'draw', from = null, dir = null, path = null, chain = null, down = null, move = null, cache = null;
  const P = (part, v) => [part.G.P[v * 3], part.G.P[v * 3 + 1], part.G.P[v * 3 + 2]], seg = (part, e, color, wide) => [...P(part, part.G.ev[e * 2]), ...P(part, part.G.ev[e * 2 + 1]), ...color, wide];

  function drawSeams() { cache = null; const s = []; for (const p of parts) { const list = p.view || p.seam; for (let e = 0; e < p.G.ne; e++) if (list[e] && p.G.len[e] > 0 && (!p.shown || p.shown[p.G.ef[e * 2]] || p.shown[p.G.ef[e * 2 + 1]])) s.push(...seg(p, e, PINK, p.G.hard[e] ? 0.55 : 1)); } fill(seams, s); }
  function drawLive() {
    const s = [], d = []; if (path) for (const e of path.edges) s.push(...seg(path.part, e, AMBER, 1)); if (chain) for (const e of chain.edges) s.push(...seg(chain.part, e, RED, 1.2)); fill(live, s);
    if (from) d.push([P(from.part, from.v), AMBER, 12]); if (path?.to !== undefined && path.to !== null) d.push([P(path.part, path.to), path.snap ? PINK : AMBER, 12]);
    dots.geometry.dispose(); dots.geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(d.flatMap((x) => x[0])), 3)); dots.geometry.setAttribute('aDot', new THREE.BufferAttribute(new Float32Array(d.flatMap((x) => [...x[1], x[2]])), 4)); dots.visible = d.length > 0;
  }
  function paint(colors, uvs, check = 0) {      // раскраска граней поверх модели; colors и uvs — по частям, null — убрать
    for (const m of [...tint.children]) { m.geometry.dispose(); tint.remove(m); } tinted = !!colors; sync(); if (!colors) return; tintMat.uniforms.uCheck.value = check;
    parts.forEach((p, i) => { const faces = []; for (let f = 0; f < p.G.nf; f++) if (!p.shown || p.shown[f]) faces.push(f); const n = faces.length * 3, pos = new Float32Array(n * 3), col = new Float32Array(n * 3), uv = new Float32Array(n * 2); for (let i3 = 0; i3 < n; i3++) { const f = faces[Math.floor(i3 / 3)] * 3, c = f + i3 % 3; for (let k = 0; k < 3; k++) { pos[i3 * 3 + k] = p.G.P[p.G.F[c] * 3 + k]; col[i3 * 3 + k] = colors[i][f + k]; } const q = uvs[i].index[c] * 2; uv[i3 * 2] = uvs[i].uv[q]; uv[i3 * 2 + 1] = uvs[i].uv[q + 1]; } const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('aColor', new THREE.BufferAttribute(col, 3)); g.setAttribute('aUv', new THREE.BufferAttribute(uv, 2)); const m = new THREE.Mesh(g, tintMat); m.frustumCulled = false; m.renderOrder = 1; tint.add(m); });
  }

  const v3 = new THREE.Vector3(), onScreen = (part, v) => { const r = canvas.getBoundingClientRect(); v3.set(...P(part, v)).project(camera); return [(v3.x + 1) / 2 * r.width + r.left, (1 - v3.y) / 2 * r.height + r.top]; };
  function aim(e) {      // вершина под курсором; рядом с готовым швом — вершина шва
    const h = pick(e); if (!h) return null; const { part, face } = h, G = part.G, near = new Set([0, 1, 2].map((k) => G.F[face * 3 + k])), far = (v) => { const [x, y] = onScreen(part, v); return Math.hypot(x - e.clientX, y - e.clientY); };
    let best = -1, d = Infinity; for (const v of near) { const q = far(v); if (q < d) { d = q; best = v; } }
    let ring = [...near]; const seen = new Set(near); for (let step = 0; step < 4 && seen.size < 400; step++) { const next = []; for (const v of ring) for (let i = G.at[v]; i < G.at[v + 1]; i++) { const o = G.ev[G.ve[i] * 2] === v ? G.ev[G.ve[i] * 2 + 1] : G.ev[G.ve[i] * 2]; if (!seen.has(o)) { seen.add(o); next.push(o); } } ring = next; }
    let snap = -1, s = NEAR; for (const v of seen) { let own = false; for (let i = G.at[v]; i < G.at[v + 1] && !own; i++) own = !!part.seam[G.ve[i]]; if (own) { const q = far(v); if (q < s) { s = q; snap = v; } } }
    return snap >= 0 ? { part, v: snap, snap: true } : { part, v: best, snap: false };
  }
  function seamAt(e) {      // линия шва под курсором целиком
    const h = aim(e); if (!h?.snap) return null; const { part, v } = h, G = part.G; let best = -1, d = NEAR; for (let i = G.at[v]; i < G.at[v + 1]; i++) { const q = G.ve[i]; if (!part.seam[q] || G.hard[q]) continue; const [a, b] = [onScreen(part, G.ev[q * 2]), onScreen(part, G.ev[q * 2 + 1])], l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, t = Math.max(0, Math.min(1, ((e.clientX - a[0]) * (b[0] - a[0]) + (e.clientY - a[1]) * (b[1] - a[1])) / (l * l))), x = Math.hypot(a[0] + (b[0] - a[0]) * t - e.clientX, a[1] + (b[1] - a[1]) * t - e.clientY); if (x < d) { d = x; best = q; } }
    if (best < 0) return null; if (!cache) cache = new Map(); if (!cache.has(part)) { const at = new Map(); for (const c of chains(G, part.seam)) for (const q of c.edges) at.set(q, c.edges); cache.set(part, at); }
    return { part, edges: cache.get(part).get(best).filter((q) => !G.hard[q]) };
  }
  const heading = (part, edges, verts) => { if (!edges.length) return null; const a = P(part, verts.at(-2)), b = P(part, verts.at(-1)), l = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]) || 1; return b.map((x, k) => (x - a[k]) / l); };
  function look(e) {
    path = chain = null; if (tool === 'erase' || e.altKey) chain = seamAt(e);
    else { const h = aim(e); if (h && from && (h.part !== from.part || h.v === from.v)) path = { part: h.part, edges: [], verts: [], to: h.v, snap: h.snap };
      else if (h && from) { const p = seamPath(h.part.G, h.part.hand, from.v, h.v, { startDir: dir }); path = { part: h.part, edges: p ? p.edges : [], verts: p ? p.verts : [], to: h.v, snap: h.snap }; } else if (h) path = { part: h.part, edges: [], verts: [], to: h.v, snap: h.snap }; }
    drawLive(); return path || chain;
  }
  function stop() { from = dir = path = chain = null; drawLive(); say(); }
  function say() { hint(tool === 'erase' ? 'Наведите на шов и щёлкните: линия уберётся целиком.' : from ? 'Щёлкните, куда вести дальше. На готовом шве линия закончится сама; Esc — закончить здесь.' : 'Щёлкните, откуда вести шов. Дальше линия сама идёт по складкам и граням. С зажатым Alt щелчок стирает.'); }
  function click(e) {
    look(e); if (chain) { const c = chain; edit(c.part, (s) => { for (const q of c.edges) s[q] = 0; }, 'Шов убран'); chain = null; drawLive(); return; }
    if (!path || tool === 'erase') return; if (!from) { from = { part: path.part, v: path.to }; dir = null; path = null; drawLive(); say(); return; }
    if (path.part === from.part && path.to === from.v) return;
    if (path.part !== from.part || !path.edges.length) { from = { part: path.part, v: path.to }; dir = null; path = null; drawLive(); hint('Это отдельная деталь: до неё линию не довести. Шов начат здесь заново.'); return; }
    const p = path; edit(p.part, (s) => { for (const q of p.edges) s[q] = 1; }, 'Шов проведён');
    if (p.snap) stop(); else { from = { part: p.part, v: p.to }; dir = heading(p.part, p.edges, p.verts); path = null; drawLive(); }
  }
  function edit(part, fn, label) { const before = part.seam, after = before.slice(); fn(after); part.seam = after; changed(label, [[part, before, after]]); }
  // модель с раскраской и швами с разных сторон на одном листе: dirs — откуда смотреть. Рисуется в угол холста и сразу копируется
  function sheet(dirs, side = 640) {
    const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity]; for (const { G } of parts) for (let i = 0; i < G.P.length; i++) { const k = i % 3; if (G.P[i] < lo[k]) lo[k] = G.P[i]; if (G.P[i] > hi[k]) hi[k] = G.P[i]; }
    const mid = new THREE.Vector3(...lo.map((x, k) => (x + hi[k]) / 2)), span = Math.hypot(...hi.map((x, k) => x - lo[k])), r = Math.max(...hi.map((x, k) => x - lo[k])) * 0.53, cam = new THREE.OrthographicCamera(-r, r, r, -r, span * 0.1, span * 4), scene = new THREE.Scene(), out = document.createElement('canvas'), g = out.getContext('2d'), ratio = renderer.getPixelRatio(), box = renderer.domElement, px = Math.min(side, box.width, box.height), was = size.clone(), shown = root.visible; out.width = side * dirs.length; out.height = side;
    const port = renderer.getViewport(new THREE.Vector4()), auto = renderer.autoClear, target = renderer.getRenderTarget(); scene.background = new THREE.Color(0x202024); scene.add(root); root.visible = true; dots.visible = live.visible = false; size.set(px, px); renderer.autoClear = true; renderer.setRenderTarget(null); renderer.setViewport(0, 0, px / ratio, px / ratio);
    dirs.forEach((d, i) => { cam.position.copy(mid).addScaledVector(new THREE.Vector3(...d).normalize(), span * 2); cam.up.set(0, Math.abs(d[1]) > 0.95 ? 0 : 1, Math.abs(d[1]) > 0.95 ? -1 : 0); cam.lookAt(mid); cam.updateMatrixWorld(); renderer.render(scene, cam); g.drawImage(box, 0, box.height - px, px, px, i * side, 0, side, side); });
    overlay.add(root); root.visible = shown; live.visible = true; size.copy(was); renderer.setViewport(port); renderer.autoClear = auto; renderer.setRenderTarget(target); drawLive(); return out;
  }
  const busy = () => !on;
  canvas.addEventListener('pointerdown', (e) => { if (busy()) return; down = e.button === 0 ? { x: e.clientX, y: e.clientY } : null; move = null; });
  canvas.addEventListener('pointermove', (e) => { if (!busy() && !e.buttons) move = { clientX: e.clientX, clientY: e.clientY, altKey: e.altKey }; });
  canvas.addEventListener('pointerleave', () => { if (busy()) return; move = null; path = chain = null; drawLive(); });
  canvas.addEventListener('pointerup', (e) => { if (busy() || e.button !== 0 || !down || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return; down = null; click(e); });
  window.addEventListener('keydown', (e) => { if (busy() || e.key !== 'Escape' || !from) return; e.stopPropagation(); stop(); }, true);

  return {
    get on() { return on; }, get tool() { return tool; }, get drawing() { return !!from; },
    setParts(list) { parts = list; const s = Math.max(0, ...list.map((p) => p.G.size)); lift.line.value = s * 0.003; lift.tint.value = s * 0.001; stop(); drawSeams(); paint(null); },
    open(v) { if (on === v) return; on = v; sync(); if (!v) stop(); else { drawSeams(); say(); } },
    use(name) { tool = name; stop(); },
    redraw: drawSeams, paint, stop, look, click, sheet,
    frame() { if (!root.visible) return; renderer.getSize(size); if (!on) return; dots.material.uniforms.uScale.value = renderer.getPixelRatio(); if (move) { const e = move; move = null; look(e); } },      // не чаще кадра: поиск линии не дешёвый
  };
}
