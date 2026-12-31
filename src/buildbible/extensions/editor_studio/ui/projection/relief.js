// «Краска по рельефу» на всей модели: где краска съехала с детали на соседнюю, она возвращается к кромке.
//   Модель снимается с разных сторон. В каждом кадре relief_fit.py сверяет ступени рельефа с границами цвета и отвечает,
//   откуда взять цвет. Сдвиги разных кадров складываются на поверхности, и точки текстуры берут цвет со своего нового места
//   в полном разрешении. Где ничего не съехало, точки остаются прежними до последнего бита (JPEG при записи сжимается заново).
//   Найденное — проба: она видна только на экране. Настоящая краска меняется по кнопке «Применить».
import { openGlb, pictures, imageBytes, writeGlb } from './glb-uv.js';
import { bytesOf, writeImage } from './pixels.js';

const N = 1536, FLOATS = 'highp float; precision highp int; precision highp sampler2D';
const SEE = { vert: `out vec3 vP; out vec3 vN; out vec2 vT; out float vZ;
void main(){ vT = uv; vec4 w = modelMatrix * vec4(position, 1.); vP = w.xyz; vN = normalize(mat3(modelMatrix) * normal); vec4 e = viewMatrix * w; vZ = -e.z; gl_Position = projectionMatrix * e; }`,
  frag: `precision ${FLOATS}; in vec3 vP; in vec3 vN; in vec2 vT; in float vZ; uniform sampler2D tPaint; uniform vec4 uClip; uniform float uUseClip, uCut;
layout(location=0) out vec4 oPlace; layout(location=1) out vec4 oTurn; layout(location=2) out vec4 oPaint; layout(location=3) out vec4 oNormal;
void main(){ if (uUseClip > .5 && dot(uClip.xyz, vP) + uClip.w < 0.) discard; vec3 n = normalize(mat3(viewMatrix) * vN); if (n.z < 0.) n = -n; vec4 turn = vec4(dFdx(vT), dFdy(vT)), paint = texture(tPaint, vT); if (paint.a < uCut) discard;
  oPlace = vec4(vT, vZ, 1.); oTurn = turn; oPaint = vec4(paint.rgb, 1.); oNormal = vec4(n * .5 + .5, 1.); }` };
// общее для двух проходов по развёртке: точка поверхности → пиксель кадра и насколько прямо её видно
const PLACE = `precision ${FLOATS}; in vec3 vP; in vec3 vN; in vec2 vT; uniform sampler2D tPlace, tPaint; uniform mat4 uView; uniform float uSpan; uniform float uN; uniform vec4 uClip; uniform float uUseClip, uCut;
vec3 onFrame(vec3 p){ vec4 e = uView * vec4(p, 1.); return vec3((e.xy / uSpan + .5) * uN, -e.z); }
float facing(vec3 q){ if (uUseClip > .5 && dot(uClip.xyz, vP) + uClip.w < 0. || texelFetch(tPaint, ivec2(gl_FragCoord.xy), 0).a < uCut) return 0.;      // прозрачную точку в кадре не видно: сквозь неё видна дальняя стенка
  if (q.x < 2. || q.y < 2. || q.x > uN - 2. || q.y > uN - 2.) return 0.; float c = abs((mat3(uView) * normalize(vN)).z), slope = sqrt(1. - c * c) / max(c, .1), px = uSpan / uN;
  vec4 g = texelFetch(tPlace, ivec2(q.xy), 0); if (g.a < .5 || q.z > g.z + px * (1.5 + 1.5 * slope)) return 0.; float w = smoothstep(.35, .95, c); return w * w * w + .0002 * step(.2, c); }
`;
const ATLAS = `out vec3 vP; out vec3 vN; out vec2 vT; void main(){ vT = uv; vec4 w = modelMatrix * vec4(position, 1.); vP = w.xyz; vN = normalize(mat3(modelMatrix) * normal); gl_Position = vec4(uv * 2. - 1., 0., 1.); }`;
const SUM = PLACE + `uniform highp isampler2D tShift; uniform sampler2D tTrust; uniform mat4 uBack; layout(location=0) out vec4 oMove; layout(location=1) out vec4 oAll;
void main(){ vec3 q = onFrame(vP); float w = facing(q); ivec2 raw = texelFetch(tShift, ivec2(q.xy) % textureSize(tShift, 0), 0).rg; vec2 s = vec2(raw) / 64.; oMove = vec4(0.); oAll = vec4(0.); if (w <= 0. || raw.x == -32768) return; w *= texelFetch(tTrust, ivec2(q.xy) % textureSize(tTrust, 0), 0).r; oAll = vec4(w, 0., 0., 0.);
  if (length(s) < .02) return;
  vec2 to = q.xy + s; vec4 g = texelFetch(tPlace, ivec2(to), 0); if (g.a < .5) return;
  vec3 p = (uBack * vec4((to / uN - .5) * uSpan, -g.z, 1.)).xyz; oMove = vec4((p - vP) / UNIT, 1.) * w; }`;
const FROM = PLACE + `uniform sampler2D tMove, tTurn, tCount; uniform float uSize, uLeast; layout(location=0) out vec4 oFrom;
void main(){ ivec2 at = ivec2(gl_FragCoord.xy); vec4 m = texelFetch(tMove, at, 0); if (m.a < .5 || length(m.xyz) * UNIT < uLeast || texelFetch(tCount, at, 0).r * 255. > 1.5) discard;
  float w = facing(onFrame(vP)); if (w <= 0.) discard; vec3 to = vP + m.xyz * UNIT, q = onFrame(to);
  if (q.x < 1. || q.y < 1. || q.x > uN - 1. || q.y > uN - 1.) discard; ivec2 i = ivec2(q.xy); vec4 g = texelFetch(tPlace, i, 0); if (g.a < .5 || abs(g.z - q.z) > uSpan / uN * 8.) discard;
  vec4 t = texelFetch(tTurn, i, 0); vec2 d = q.xy - (vec2(i) + .5), uv = g.xy + t.xy * d.x + t.zw * d.y; float far = length((uv - vT) * uSize);
  if (far < .35) discard; oFrom = vec4(uv, 1., far); gl_FragDepth = 1. - w * .9; }`;
// среднее по сторонам. Точки на ступенях не видны ни с одной стороны: им достаётся сдвиг ближайших
const MEAN = `precision ${FLOATS}; uniform sampler2D tMove, tAll; out vec4 oMove;
void main(){ ivec2 at = ivec2(gl_FragCoord.xy); float all = texelFetch(tAll, at, 0).r; oMove = all > 0. ? vec4(texelFetch(tMove, at, 0).xyz / all, 1.) : vec4(0.); }`;
const NEAR = `precision ${FLOATS}; uniform sampler2D tMove, tCount; out vec4 oMove;
void main(){ ivec2 p = ivec2(gl_FragCoord.xy), s = textureSize(tMove, 0); oMove = texelFetch(tMove, p, 0); if (oMove.a > .5 || texelFetch(tCount, p, 0).r <= 0.) return;
  vec3 d = vec3(0.); float n = 0.; for (int y=-1;y<=1;y++) for (int x=-1;x<=1;x++) { ivec2 o = p + ivec2(x,y); if (o.x<0||o.y<0||o.x>=s.x||o.y>=s.y) continue; vec4 t = texelFetch(tMove, o, 0); if (t.a > .5) { d += t.xyz; n += 1.; } } if (n > 0.) oMove = vec4(d / n, 1.); }`;
// одиночные выбросы: точка берёт тот сдвиг, вокруг которого сошлись соседи; дыра среди сдвинутых заполняется
const CALM = `precision ${FLOATS}; uniform sampler2D tFrom, tCount; uniform float uSize; out vec4 oFrom;
void main(){ ivec2 p = ivec2(gl_FragCoord.xy), s = textureSize(tFrom, 0); vec2 me = (vec2(p) + .5) / uSize; oFrom = texelFetch(tFrom, p, 0); if (texelFetch(tCount, p, 0).r * 255. < .5 || texelFetch(tCount, p, 0).r * 255. > 1.5) return;
  vec2 d[25]; int n = 0; bool some = false; for (int y=-2;y<=2;y++) for (int x=-2;x<=2;x++) { ivec2 o = p + ivec2(x,y); if (o.x<0||o.y<0||o.x>=s.x||o.y>=s.y||texelFetch(tCount, o, 0).r * 255. < .5) continue; vec4 t = texelFetch(tFrom, o, 0); d[n] = t.z > .5 ? (t.xy - (vec2(o) + .5) / uSize) * uSize : vec2(0.); some = some || t.z > .5; n++; }
  if (!some || n < 8) return; float best = 1e9; vec2 pick = vec2(0.); for (int i=0;i<n;i++) { float a = 0.; for (int j=0;j<n;j++) a += min(length(d[i] - d[j]), 12.); if (a < best) { best = a; pick = d[i]; } }
  vec2 mine = oFrom.z > .5 ? (oFrom.xy - me) * uSize : vec2(0.); if (length(mine - pick) < 1.5) return; float far = length(pick); oFrom = far < .35 ? vec4(0.) : vec4(me + pick / uSize, 1., far); }`;
// места, которые решено оставить как было: точка относится к ближайшему из найденных мест
const KEEP = `precision ${FLOATS}; in vec3 vP; in vec3 vN; in vec2 vT; uniform sampler2D tFrom, tSpots; out vec4 oFrom;
void main(){ oFrom = texelFetch(tFrom, ivec2(gl_FragCoord.xy), 0); if (oFrom.z < .5) return; float best = 1e30, off = 0.; int n = textureSize(tSpots, 0).x; for (int i=0;i<n;i++) { vec4 s = texelFetch(tSpots, ivec2(i, 0), 0); vec3 d = s.xyz - vP; float l = dot(d, d); if (l < best) { best = l; off = s.w; } } if (off > .5) oFrom = vec4(0.); }`;
// к какому из найденных мест относится точка: номер + 2; 1 — точка модели, которую не двигали
const OWNER = `precision ${FLOATS}; in vec3 vP; in vec3 vN; in vec2 vT; uniform sampler2D tFrom, tSpots; layout(location=0) out vec4 o;
void main(){ float who = 1.; if (texelFetch(tFrom, ivec2(gl_FragCoord.xy), 0).z > .5) { float best = 1e30; int n = textureSize(tSpots, 0).x; for (int i=0;i<n;i++) { vec4 s = texelFetch(tSpots, ivec2(i, 0), 0); vec3 d = s.xyz - vP; float l = dot(d, d); if (l < best) { best = l; who = s.w + 2.; } } } o = vec4(mod(who, 256.), floor(who / 256.), 0., 0.) / 255.; }`;
const QUAD = `void main(){ gl_Position = vec4(vec2(gl_VertexID == 1 ? 3. : -1., gl_VertexID == 2 ? 3. : -1.), 0., 1.); }`;
// карта блеска или свечения бывает другого размера, чем цвет: сдвиг берётся по месту на развёртке. uCut — прозрачнее этого точка пустая, её цвет не считается
const PAINT = `precision ${FLOATS}; uniform sampler2D tFrom, tImage, tCount; uniform float uShow, uCut; out vec4 oColor;
vec4 cubic(float x){ return vec4(((-.5*x+1.)*x-.5)*x, ((1.5*x-2.5)*x)*x+1., ((-1.5*x+2.)*x+.5)*x, ((.5*x-.5)*x)*x); }
void main(){ ivec2 at = ivec2(gl_FragCoord.xy), size = textureSize(tImage, 0), grid = textureSize(tFrom, 0); vec2 here = (vec2(at) + .5) / vec2(size); ivec2 cell = ivec2(here * vec2(grid)); vec4 f = texelFetch(tFrom, cell, 0); if (f.z < .5 || texelFetch(tImage, at, 0).a < uCut) { oColor = vec4(0., 0., 0., texelFetch(tCount, cell, 0).r * 255. > .5 ? .5 : 0.); return; }
  vec2 p = (f.xy + here - (vec2(cell) + .5) / vec2(grid)) * vec2(size) - .5; float all = 0.; ivec2 i = ivec2(floor(p)); vec2 k = fract(p); vec4 a = cubic(k.x), b = cubic(k.y); vec3 c = vec3(0.);
  for (int y=0;y<4;y++) for (int x=0;x<4;x++) { vec4 t = texelFetch(tImage, ((i + ivec2(x-1,y-1)) % size + size) % size, 0); if (t.a < uCut) continue; c += t.rgb * a[x] * b[y]; all += a[x] * b[y]; }
  if (uCut > 0.) { if (all < .25) { oColor = vec4(0., 0., 0., .5); return; } c /= all; }
  oColor = vec4(uShow > .5 ? vec3(min(1., f.w / uShow)) : clamp(c, 0., 1.), 1.); }`;
// за краем острова текстура повторяет его край: там, где край изменился, меняется и кайма
const GROW = `precision ${FLOATS}; uniform sampler2D tImage; out vec4 oColor;
void main(){ ivec2 p = ivec2(gl_FragCoord.xy), s = textureSize(tImage, 0); vec4 me = texelFetch(tImage, p, 0); if (me.a > .25) { oColor = me; return; }
  vec3 c = vec3(0.); float n = 0., same = 0.; for (int y=-1;y<=1;y++) for (int x=-1;x<=1;x++) { ivec2 o = p + ivec2(x,y); if (o.x<0||o.y<0||o.x>=s.x||o.y>=s.y) continue; vec4 t = texelFetch(tImage, o, 0); if (t.a > .75) { c += t.rgb; n += 1.; } else if (t.a > .25) same += 1.; }
  oColor = n > same ? vec4(c / n, 1.) : vec4(0., 0., 0., same > 0. ? .5 : 0.); }`;
const pause = () => new Promise((r) => setTimeout(r, 0));

export function createRelief({ S, THREE, renderer, baker, views, clip, radius, area, frame: frameOf }) {
  const float = { type: THREE.FloatType, format: THREE.RGBAFormat, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, generateMipmaps: false };
  const target = (n, count, type, depth, h = n) => new THREE.WebGLRenderTarget(n, h, { ...float, type, count, depthBuffer: depth });
  const material = (v, f, extra = {}) => new THREE.ShaderMaterial({ glslVersion: THREE.GLSL3, vertexShader: v, fragmentShader: f, side: THREE.DoubleSide, blending: THREE.NoBlending, ...extra });
  const uniforms = (names) => Object.fromEntries(names.map((k) => [k, { value: null }])), flat = { depthTest: false, depthWrite: false };
  const quadScene = new THREE.Scene(), quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1), quad = new THREE.Mesh(new THREE.BufferGeometry()); quad.geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(9), 3)); quad.frustumCulled = false; quadScene.add(quad);
  const saved = () => ({ rt: renderer.getRenderTarget(), color: renderer.getClearColor(new THREE.Color()).clone(), alpha: renderer.getClearAlpha(), auto: renderer.autoClear, planes: renderer.clippingPlanes });
  const restore = (s) => { renderer.setRenderTarget(s.rt); renderer.setClearColor(s.color, s.alpha); renderer.autoClear = s.auto; renderer.clippingPlanes = s.planes; };
  const into = (rt, fn) => { const s = saved(); try { renderer.autoClear = false; renderer.clippingPlanes = []; renderer.setRenderTarget(rt); renderer.setClearColor(0, 0); fn(); } finally { restore(s); } };
  const picture = (image) => { const t = new THREE.Texture(image); t.colorSpace = THREE.NoColorSpace; t.flipY = false; t.premultiplyAlpha = false; t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = 8; t.needsUpdate = true; return t; };      // числа как в файле, с мип-уровнями
  function camera(v) {      // {point, direction, span} из подбора ракурсов → камера без перспективы
    const L = v.layer, cam = new THREE.OrthographicCamera(-L.scale / 2, L.scale / 2, L.scale / 2, -L.scale / 2, L.dist * 0.02, L.dist * 4), m = new THREE.Matrix4().fromArray(L.m); m.decompose(cam.position, cam.quaternion, cam.scale); cam.updateProjectionMatrix(); cam.updateMatrixWorld(true); return cam;
  }
  // снимок модели, в котором каждая точка знает своё место на развёртке, глубину, цвет и нормаль
  function eye(n, cut) {
    const plane = clip(), see = material(SEE.vert, SEE.frag, { uniforms: { tPaint: { value: null }, uClip: { value: new THREE.Vector4(...(plane ? [...plane.n, plane.c] : [0, 0, 0, 0])) }, uUseClip: { value: plane ? 1 : 0 }, uCut: { value: cut } } });
    const frame = new THREE.WebGLRenderTarget(n, n, { ...float, count: 4, depthBuffer: true }); [2, 3].forEach((i) => { frame.textures[i].type = THREE.UnsignedByteType; }); return { see, frame };
  }
  const shoot = (see, frame, cam) => into(frame, () => { renderer.clear(true, true, true); baker()._withBakeVis(() => baker()._withOverride(see, () => renderer.render(baker().scene, cam))); });
  const read = (frame, i) => { const n = frame.width, out = i < 2 ? new Float32Array(n * n * 4) : new Uint8Array(n * n * 4); renderer.readRenderTargetPixels(frame, 0, 0, n, n, out, undefined, i); return out; };
  // точка кадра — не крупнее полутора точек текстуры: большой кадр делится на куски
  function tiles(list, size) {
    const step = Math.sqrt(area() / 0.7) / size * 1.5; return list.flatMap((v) => { const L = v.layer, k = Math.min(3, Math.max(1, Math.ceil(L.scale / (N * step) - 0.15))), out = []; if (k === 1) return [v];
      const s = L.scale / (k - (k - 1) * 0.06), at = (i) => (i - (k - 1) / 2) * s * 0.94; for (let y = 0; y < k; y++) for (let x = 0; x < k; x++) { const m = L.m.slice(); for (let i = 0; i < 3; i++) m[12 + i] += L.m[i] * at(x) + L.m[4 + i] * at(y); out.push({ ...v, layer: { ...L, m, scale: s } }); } return out; });
  }
  async function ask(head, parts) {
    const text = new TextEncoder().encode(JSON.stringify(head)), r = await fetch('/api/editor/projection/relief', { method: 'POST', body: new Blob([new Uint32Array([text.length]), text, ...parts]) });
    if (!r.ok) throw Error((await r.json().catch(() => ({}))).error || `сервер ответил ${r.status}`);
    const back = await r.arrayBuffer(), size = new DataView(back).getUint32(0, true); return { ...JSON.parse(new TextDecoder().decode(new Uint8Array(back, 4, size))), body: back.slice(4 + size) };
  }
  // видеокарта работает по очереди, сервер — по нескольку кадров сразу
  // Кадр не вышел — остальные не начинаются, а начатые дожидаются: за ними освобождается память, которой они пользуются.
  async function each(list, alive, start) {
    const busy = new Set(); let failed = null; const stop = (e) => { failed ||= e; };
    for (const v of list) {
      let ask = null; try { alive(); ask = await start(v); } catch (e) { stop(e); } if (failed) break; if (!ask) continue;
      const job = ask().then((after) => { if (failed) return; alive(); after?.(); }).catch(stop).finally(() => busy.delete(job)); busy.add(job); if (busy.size >= 5) await Promise.race(busy); await pause();
    }
    await Promise.all(busy); if (failed) throw failed;
  }
  // у листвы, волос и сеток часть картинки прозрачная: там ни краски, ни рельефа
  function cutoff() { try { const m = openGlb(S.source.buffer).json.materials?.[S.activeMaterial ?? 0]; return m?.alphaMode === 'MASK' ? m.alphaCutoff ?? 0.5 : m?.alphaMode === 'BLEND' ? 0.5 : 0; } catch { return 0; } }      // не GLB: прозрачность неизвестна, картинка считается сплошной

  // Найти: снять модель и собрать сдвиги. Возвращает заготовку, из которой paint() делает новые картинки.
  async function find({ reach, sides = 16, say = () => {} } = {}) {
    let list; const base = baker().base?.image; if (!base) throw Error('у этого материала нет текстуры цвета, которую Студия может взять за основу');
    const mine = [baker().base, S.source, S.activeMaterial], alive = () => { if ([baker().base, S.source, S.activeMaterial].some((x, i) => x !== mine[i])) throw Error('модель, материал или краска сменились, поиск остановлен'); };
    const cut = cutoff(), paint = picture(base), size = Math.max(base.width, base.height), far = reach * radius() * 2, { see, frame } = eye(N, cut);
    if (base.width !== base.height) throw Error('текстура модели не квадратная'); list = tiles(views(sides), size); if (!list.length) throw Error('снаружи модели ничего не видно');
    see.uniforms.tPaint.value = paint;
    const sum = target(size, 2, THREE.HalfFloatType, false), count = target(size, 1, THREE.UnsignedByteType, false); let from = target(size, 1, THREE.FloatType, true);
    const add = { blending: THREE.CustomBlending, blendEquation: THREE.AddEquation, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneFactor, transparent: true, ...flat }, place = ['tPlace', 'tPaint', 'uView', 'uSpan', 'uN', 'uClip', 'uUseClip', 'uCut'];
    const unit = Math.max(...list.map((v) => v.layer.scale)), summing = material(ATLAS, SUM.replaceAll('UNIT', unit.toFixed(6)), { ...add, uniforms: uniforms([...place, 'tShift', 'tTrust', 'uBack']) }), choosing = material(ATLAS, FROM.replaceAll('UNIT', unit.toFixed(6)), { uniforms: uniforms([...place, 'tMove', 'tTurn', 'tCount', 'uSize', 'uLeast']) });
    const counting = material(ATLAS, `precision ${FLOATS}; out vec4 o; void main(){ o = vec4(1. / 255.); }`, add), tidy = [paint, see, frame, sum, summing, choosing, counting];
    const cover = (mat) => baker()._withBakeVis(() => baker()._withOverride(mat, () => renderer.render(baker().scene, quadCam)));
    const aim = (mat, v) => { const U = mat.uniforms; U.tPlace.value = frame.textures[0]; U.uView.value = v.cam.matrixWorldInverse; U.uSpan.value = v.layer.scale; U.uN.value = N; U.uClip.value = see.uniforms.uClip.value; for (const k of ['uUseClip', 'uCut', 'tPaint']) U[k].value = see.uniforms[k].value; if (U.uBack) U.uBack.value = v.cam.matrixWorld; };
    const grab = (v) => {      // кадр для расчёта: цвет, нормаль и глубина; пустой не нужен
      if (v.empty) return null; v.cam ||= camera(v); shoot(see, frame, v.cam); const [place, color, normal] = [0, 2, 3].map((i) => read(frame, i)), depth = new Float32Array(N * N); let filled = 0;
      for (let i = 0; i < N * N; i++) if (place[i * 4 + 3] > 0.5) { depth[i] = place[i * 4 + 2]; filled++; } v.head = { n: N, span: v.layer.scale, back: v.cam.matrixWorld.toArray() }; return filled < N * N * 0.004 ? null : [color, normal, depth];
    };
    try {
      into(count, () => { renderer.clear(); cover(counting); });
      // 1. каждая сторона сдаёт замеры: где граница краски и на сколько она не там
      const rows = list.map(() => new ArrayBuffer(0)); let done = 0;      // порядок мест не должен зависеть от того, кто ответил первым
      await each(list, alive, async (v) => {
        const data = grab(v); if (!data) { v.empty = true; done++; return null; }
        const mine = list.indexOf(v); return async () => { rows[mine] = (await ask({ op: 'look', reach: far, limit: Math.floor(1.4e6 / list.length), ...v.head, straight: v.direction.some((x) => Math.abs(x) > 0.999) }, data)).body; say(`Сверяю краску с рельефом: кадр ${++done} из ${list.length}`); };
      });
      list = list.filter((v) => !v.empty);
      // 2. одно решение на всю модель, а не своё у каждой стороны
      say('Сопоставляю стороны'); const agreed = await ask({ op: 'agree', reach: far }, rows); alive(); const places = agreed.places.map((p) => ({ point: p.at, points: p.points, directions: p.normals, direction: p.normal, length: p.length, shift: p.shift })); into(sum, () => renderer.clear()); done = 0;
      // 3. по нему — плавный сдвиг в каждом кадре; кадры складываются на поверхности, прямой взгляд важнее взгляда вскользь
      if (places.length) await each(list, alive, async (v) => {
        const data = grab(v); return async () => { const { body } = await ask({ op: 'field', reach: far, ...v.head }, [...data, agreed.body]); say(`Строю сдвиг: кадр ${++done} из ${list.length}`); return () => {
          const n = body.byteLength ? N : 1, t = new THREE.DataTexture(n > 1 ? new Int16Array(body, 0, N * N * 2) : new Int16Array(2), n, n, THREE.RGIntegerFormat, THREE.ShortType), c = new THREE.DataTexture(n > 1 ? new Uint8Array(body, N * N * 4) : new Uint8Array([255]), n, n, THREE.RedFormat); t.internalFormat = 'RG16I'; t.needsUpdate = c.needsUpdate = true; c.unpackAlignment = 1; shoot(see, frame, v.cam); summing.uniforms.tShift.value = t; summing.uniforms.tTrust.value = c; aim(summing, v); into(sum, () => cover(summing)); t.dispose(); c.dispose(); }; };
      });
      into(from, () => renderer.clear(true, true, true)); Object.assign(choosing.uniforms, { tCount: { value: count.texture }, tTurn: { value: frame.textures[1] }, uSize: { value: size }, uLeast: { value: Math.sqrt(area() / 0.7) / size * 0.35 } });
      let move = target(size, 1, THREE.HalfFloatType, false), next = target(size, 1, THREE.HalfFloatType, false); const full = (vert, frag, U, rt) => { const m = material(QUAD, frag, { ...flat, uniforms: U }); quad.material = m; into(rt, () => renderer.render(quadScene, quadCam)); m.dispose(); };
      full(QUAD, MEAN, { tMove: { value: sum.textures[0] }, tAll: { value: sum.textures[1] } }, move); for (let i = 0; i < 8; i++) { full(QUAD, NEAR, { tMove: { value: move.texture }, tCount: { value: count.texture } }, next); [move, next] = [next, move]; } tidy.push(move, next); choosing.uniforms.tMove.value = move.texture;
      for (const v of list) { shoot(see, frame, v.cam); aim(choosing, v); into(from, () => cover(choosing)); }
      for (let i = 0; i < 2; i++) { const calm = target(size, 1, THREE.FloatType, false); full(QUAD, CALM, { tFrom: { value: from.texture }, tCount: { value: count.texture }, uSize: { value: size } }, calm); from.dispose(); from = calm; }
      return { from, all: from, count, size, cut, places, base: baker().base, dispose() { this.all.dispose(); if (this.from !== this.all) this.from.dispose(); count.dispose(); } };
    } catch (e) { from.dispose(); count.dispose(); throw e; } finally { tidy.forEach((x) => x.dispose()); }
  }
  // Оставить часть мест как было. off — номера мест; пустой набор возвращает все исправления.
  function keep(job, off) {
    if (job.from !== job.all) job.from.dispose(); job.from = job.all; if (!off.size) return;
    job.from = bySpot(job, KEEP, THREE.FloatType, (i) => (off.has(i) ? 1 : 0));
  }
  function bySpot(job, frag, type, mark) {      // проход по развёртке, где точка знает ближайшее из найденных мест
    const spots = job.places.flatMap((p, i) => p.points.map((q) => [...q, mark(i)])), few = spots.filter((_, i) => i % Math.ceil(spots.length / 1500) === 0), t = new THREE.DataTexture(new Float32Array(few.flat()), few.length, 1, THREE.RGBAFormat, THREE.FloatType); t.needsUpdate = true;
    const mat = material(ATLAS, frag, { ...flat, uniforms: { tFrom: { value: job.all.texture }, tSpots: { value: t } } }), rt = target(job.size, 1, type, false);
    into(rt, () => { renderer.clear(); baker()._withBakeVis(() => baker()._withOverride(mat, () => renderer.render(baker().scene, quadCam))); }); mat.dispose(); t.dispose(); return rt;
  }
  // Верная правка переносит границу краски к ступени, а новых границ не добавляет. Каждое место снимается со своей стороны с прежней и с новой
  // картинкой, и по гладкой поверхности (без ступеней) складываются перепады цвета. Возвращает номера мест, где их стало заметно больше:
  // так бывает в глубоких щелях, где не всем точкам видно, откуда взять цвет, и рисунок рвётся.
  function harmed(job, before, after) {
    const n = 384, size = job.size, owner = bySpot(job, OWNER, THREE.UnsignedByteType, (i) => i), id = new Uint8Array(size * size * 4), { see, frame } = eye(n, job.cut); renderer.readRenderTargetPixels(owner, 0, 0, size, size, id); owner.dispose();
    const both = [before, after].map((d) => { const t = new THREE.DataTexture(d.data, d.width, d.height, THREE.RGBAFormat); Object.assign(t, { generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter, magFilter: THREE.LinearFilter, wrapS: THREE.RepeatWrapping, wrapT: THREE.RepeatWrapping, anisotropy: 8, needsUpdate: true }); return t; });
    const away = (a, b) => Math.hypot(...a.map((v, i) => v - b[i]));
    // перепады цвета в одном кадре: [с прежней картинкой, с новой]. Считаются только точки места own
    const count = (own, layer) => {
      const cam = camera({ layer }), pixel = layer.scale / n, sum = [0, 0]; let place, normal;
      const shots = both.map((t, i) => { see.uniforms.tPaint.value = t; shoot(see, frame, cam); if (!i) { place = read(frame, 0); normal = read(frame, 3); } return read(frame, 2); });
      const at = (k, i) => Math.min(size - 1, Math.floor(place[k + i] * size)), mine = (k) => { const c = (at(k, 1) * size + at(k, 0)) * 4; return id[c] + id[c + 1] * 256 === own + 2; };
      const turn = (k, i) => normal[k + i] / 127.5 - 1, tilt = (k) => Math.hypot(turn(k, 0), turn(k, 1)) / Math.max(Math.abs(turn(k, 2)), 0.08);
      const smooth = (a, b) => turn(a, 0) * turn(b, 0) + turn(a, 1) * turn(b, 1) + turn(a, 2) * turn(b, 2) > 0.85 && Math.abs(place[a + 2] - place[b + 2]) <= pixel * (2.5 + 2 * Math.min(tilt(a), tilt(b)));
      for (let y = 0; y < n - 1; y++) for (let x = 0; x < n - 1; x++) {
        const a = (y * n + x) * 4; if (place[a + 3] < 0.5) continue; const here = mine(a);
        for (const b of [a + 4, a + n * 4]) if (place[b + 3] > 0.5 && (here || mine(b)) && smooth(a, b)) shots.forEach((d, i) => { sum[i] += Math.max(0, Math.abs(d[a] - d[b]) + Math.abs(d[a + 1] - d[b + 1]) + Math.abs(d[a + 2] - d[b + 2]) - 9); });
      }
      return sum;
    };
    try {
      return job.places.flatMap((p, own) => {
        // длинное место осматривается по частям: в общем кадре порча слилась бы в ровный цвет
        const span = Math.min(Math.max(p.length * 1.6, radius() * 0.1), radius() * 0.4), looks = [];
        [[p.point, p.direction], ...p.points.map((q, i) => [q, p.directions[i]])].forEach(([q, to]) => { if (looks.length < 12 && looks.every((l) => away(l.q, q) > span * 0.4 || away(l.to, to) > 1)) looks.push({ q, to }); });
        const all = looks.map((l) => count(own, frameOf(l.q, l.to, span))), sum = (i) => all.reduce((s, v) => s + v[i], 0);
        return sum(1) > sum(0) * 1.25 + 1500 ? [own] : [];
      });
    } finally { [see, frame, ...both].forEach((x) => x.dispose()); }
  }
  // Новая картинка: сдвинутые точки взяты со своих мест, остальные — прежние байты. show — вместо цвета карта «где съехало».
  function paint(job, image, { show = 0 } = {}) {
    const { width: w, height: h } = image, src = picture(image), mat = material(QUAD, PAINT, { ...flat, uniforms: uniforms(['tFrom', 'tImage', 'tCount', 'uShow', 'uCut']) }), grow = material(QUAD, GROW, { ...flat, uniforms: uniforms(['tImage']) }); let a = target(w, 1, THREE.UnsignedByteType, false, h), b = target(w, 1, THREE.UnsignedByteType, false, h);
    const run = (m, rt) => { quad.material = m; into(rt, () => renderer.render(quadScene, quadCam)); };
    try {
      Object.assign(mat.uniforms, { tFrom: { value: job.from.texture }, tImage: { value: src }, tCount: { value: job.count.texture }, uShow: { value: show }, uCut: { value: job.cut } }); run(mat, a);
      for (let i = 0; i < 8; i++) { grow.uniforms.tImage.value = a.texture; run(grow, b); [a, b] = [b, a]; }
      const got = new Uint8Array(w * h * 4); renderer.readRenderTargetPixels(a, 0, 0, w, h, got); return got;
    } finally { [src, mat, grow, a, b].forEach((x) => x.dispose()); }
  }
  return { find, keep, paint, harmed };
}

// Панель «Краска по рельефу»: найти, посмотреть «было — стало — где», применить одной отменой.
export function initRelief(ctx) {
  const { S, baker, toast, status } = ctx, $ = (id) => document.getElementById(id), api = {}; let tool = null, job = null, busy = false, shown = 'was', at = -1; const off = new Set();
  const say = (text) => { $('reliefStatus').textContent = text; };
  // прежняя картинка, в которой сдвинутые точки новые. Прозрачность остаётся. first — с какого канала менять: у карты блеска в красном лежит затенение, оно не съезжало
  const merged = (image, fresh, { tint = false, first = 0 } = {}) => { const d = bytesOf(image), p = d.data; for (let i = 0; i < p.length; i += 4) { if (tint) { const l = (p[i] * 0.3 + p[i + 1] * 0.6 + p[i + 2] * 0.1) * 0.55 + 30; p[i] = p[i + 1] = p[i + 2] = l; } if (fresh[i + 3] < 191) continue; if (tint) { const k = 0.35 + 0.65 * fresh[i] / 255; p[i] += (255 - p[i]) * k; p[i + 1] += (120 - p[i + 1]) * k; p[i + 2] += (30 - p[i + 2]) * k; } else for (let k = first; k < 3; k++) p[i + k] = fresh[i + k]; } return d; };
  const texture = (d) => { const T = ctx.THREE, t = new T.DataTexture(d.data, d.width, d.height, T.RGBAFormat); t.colorSpace = T.SRGBColorSpace; t.minFilter = t.magFilter = T.LinearFilter; t.needsUpdate = true; return t; };
  const share = (x) => { const r = x / (ctx.radius() * 2) * 100; return r.toFixed(r < 1 ? 2 : 1).replace('.', ',') + ' %'; };
  function refresh() { for (const id of ['reliefFind', 'reliefApply', 'reliefDrop', 'reliefNext']) $(id).disabled = busy; $('reliefResult').hidden = !job; const same = off.has(at); $('reliefKeep').disabled = busy || at < 0; $('reliefKeep').textContent = same ? 'Исправить и здесь' : 'Оставить как было'; $('reliefKeep').setAttribute('aria-pressed', String(same)); document.querySelectorAll('#reliefResult [data-show]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.show === shown))); }
  const run = async (fn) => { if (busy) return null; busy = true; refresh(); try { return await fn(); } catch (e) { say('Не получилось: ' + e.message); toast(e.message, 'err', 9000); return null; } finally { busy = false; refresh(); } };
  const look = (found, image, fresh = tool.paint(found, image)) => ({ fresh, after: texture(merged(image, fresh)), where: texture(merged(image, tool.paint(found, image, { show: Math.max(8, found.size / 256) }), { tint: true })) });
  api.trial = () => (!job || shown === 'was' ? null : shown === 'now' ? job.after : job.where);      // эту картинку bakeNow показывает на модели вместо настоящей краски
  api.show = (what) => { if (!job) return; shown = what; ctx.bakeNow(); refresh(); };
  const forget = () => { if (!job) return false; const seen = !!api.trial(); job.after.dispose(); job.where.dispose(); job.dispose(); job = null; shown = 'was'; at = -1; off.clear(); refresh(); return seen; };
  api.drop = () => { if (forget()) ctx.bakeNow(); };
  // снимок для генерации, выгрузка кадра и размытие берут то, что видно на модели: на это время показывается настоящая краска
  api.rest = () => { if (!api.trial()) return; api.show('was'); say('Модель показана как было: этому действию нужна настоящая краска, а проба ещё не применена. Проба на месте.'); };
  api.baseChanged = () => { if (!job) return; forget(); if (!busy) say('Краска или материал сменились: найденные места относились к прежней картинке.'); };
  api.find = (opts = {}) => run(async () => {
    api.drop(); tool ||= createRelief(ctx); const t0 = performance.now(), found = await tool.find({ reach: +$('reliefReach').value / 100, say, ...opts }), image = found.base.image, old = bytesOf(image); let fresh = tool.paint(found, image), moved = 0;
    const bad = found.places.length ? tool.harmed(found, old, merged(image, fresh)) : []; if (bad.length) { tool.keep(found, new Set(bad)); found.all.dispose(); found.all = found.from; found.places = found.places.filter((_, i) => !bad.includes(i)); fresh = tool.paint(found, image); }
    for (let i = 3; i < fresh.length; i += 4) if (fresh[i] > 191) moved++; const refused = bad.length ? ` Ещё в ${bad.length} местах правка порвала бы рисунок, там оставлено как было.` : '';
    if (!moved) { found.dispose(); say(bad.length ? 'Исправить нечего.' + refused.replace('Ещё в', 'В') : 'Съехавшей краски не нашлось: границы цвета лежат по рельефу.'); return { places: 0, moved: 0, refused: bad.length }; }
    job = Object.assign(found, look(found, image, fresh)); at = -1; off.clear(); api.show('now');
    const report = { places: found.places.length, refused: bad.length, moved: moved / (fresh.length / 4), largest: Math.max(0, ...found.places.map((p) => p.shift)) / (ctx.radius() * 2), seconds: (performance.now() - t0) / 1000, spots: found.places.slice(0, 24).map((p) => ({ point: p.point, direction: p.direction, length: p.length, shift: p.shift })) };
    say(`Краска съехала в ${report.places} местах, больше всего на ${share(Math.max(0, ...found.places.map((p) => p.shift)))} размера модели. Сейчас показано, как будет. Пока не применено.${refused}`); return report;
  });
  api.next = () => { if (!job?.places.length) return null; at = (at + 1) % job.places.length; const p = job.places[at]; ctx.look(p.point, p.direction, Math.max(p.length * 2.2, ctx.radius() * 0.16)); refresh(); say(where()); return p; };
  const where = () => `Место ${at + 1} из ${job.places.length}${off.has(at) ? ', здесь остаётся как было' : ''}.${off.size ? ` Всего оставлено как было: ${off.size}.` : ''}`;
  api.harmed = (after) => (job ? tool.harmed(job, bytesOf(job.base.image), after) : []);      // в каких местах эта картинка хуже прежней: в ней больше границ
  // Не каждое найденное место — ошибка: выбранное можно вернуть к прежнему виду, остальные исправятся.
  api.keep = (list = [at]) => { if (!job) return null; for (const i of list) { if (!Number.isInteger(i) || i < 0 || i >= job.places.length) throw Error(`места ${i + 1} нет: найдено ${job.places.length}`); if (off.has(i)) off.delete(i); else off.add(i); } const old = [job.after, job.where]; tool.keep(job, off); Object.assign(job, look(job, job.base.image)); api.show(shown); old.forEach((t) => t.dispose()); if (at >= 0) say(where()); return [...off]; };
  // Цвет, блеск и свечение нарисованы одним кадром и съезжают вместе. Рельеф и затенение сняты с самой формы: их не трогаем.
  api.apply = () => run(async () => {
    if (!job) throw Error('сначала найдите съехавшую краску'); if (off.size === job.places.length) throw Error('все места оставлены как было: исправлять нечего'); if (ctx.materialLayers()) throw Error('в проекте есть слои материалов: они лежат поверх старой текстуры. Сведите их в файл модели или удалите, потом чините краску.');
    const mine = job, same = () => { if (job !== mine) throw Error('модель, материал или краска сменились, ничего не записано'); };
    say('Записываю текстуры'); const change = {}, count = job.places.length - off.size, glb = openGlb(S.source.buffer), material = S.activeMaterial ?? 0, m = glb.json.materials?.[material], pbr = m?.pbrMetallicRoughness || {}, moved = new Map(), names = [], left = [];
    for (const p of m ? pictures(glb, [material]) : []) {
      const is = (ref) => !!ref && p.refs.includes(ref), color = is(pbr.baseColorTexture), glow = is(m.emissiveTexture), gloss = is(pbr.metallicRoughnessTexture), name = color ? 'цвет' : glow ? 'свечение' : gloss ? 'блеск' : ''; if (color && S.baseBlob) continue;      // цвет взят из отдельного файла: он ниже
      if (!name) { if (!is(m.normalTexture) && !is(m.occlusionTexture)) left.push('дополнительная карта материала'); continue; } if (p.turn) { left.push(`${name} (в файле у этой карты свой поворот или масштаб)`); continue; }
      const { mime, bytes } = imageBytes(glb, p.image), own = await createImageBitmap(new Blob([bytes], { type: mime }), { premultiplyAlpha: 'none', colorSpaceConversion: 'none' }); same();
      const blob = await writeImage(merged(own, tool.paint(job, own), { first: gloss && !color && !glow ? 1 : 0 }), mime), ready = new Uint8Array(await blob.arrayBuffer()); same(); moved.set(p.key, { bytes: ready, mime: blob.type }); names.push(name);
    }
    if (S.baseBlob) { change.base = { blob: await writeImage(merged(job.base.image, job.fresh)), name: S.baseName }; same(); names.unshift('цвет'); } if (!names.length) throw Error('в файле модели нет картинки, которую можно исправить'); if (moved.size) change.buffer = writeGlb(glb, [material], [], moved);
    api.drop(); await ctx.exchange('Краска по рельефу', change); say(`Готово: краска вернулась к кромкам в ${count} местах. Исправлено: ${names.join(', ')}.${left.length ? ` Не тронуто: ${left.join(', ')}.` : ''} Отмена вернёт прежнюю.`); return { places: count, maps: names, untouched: left };
  });
  // Картинки для проверки: самые заметные места, слева направо — было, стало, где, сама форма.
  api.pictures = async (count = 6, n = 512) => {
    const out = []; for (const p of (job?.places || []).slice(0, count)) {
      const layer = ctx.frame(p.point, p.direction, Math.max(p.length * 1.8, ctx.radius() * 0.14)), c = document.createElement('canvas'); c.width = n * 4; c.height = n; const g = c.getContext('2d');
      for (const [i, t] of [job.base, job.after, job.where].entries()) g.drawImage(await createImageBitmap(await ctx.blob(ctx.color(layer, n, t), n, true)), i * n, 0); g.drawImage(await createImageBitmap(await ctx.blob(ctx.clay(layer, n), n, true)), 3 * n, 0); out.push(c.toDataURL('image/png'));
    } return out;
  };
  api.state = () => ({ busy, shown, places: job?.places.length || 0, text: $('reliefStatus').textContent });
  api.modelChanged = () => { forget(); if (!busy) say(''); refresh(); };
  const on = (id, fn) => $(id).addEventListener('click', fn); on('reliefFind', () => api.find()); on('reliefApply', () => api.apply()); on('reliefDrop', () => { api.drop(); say('Отменено, модель прежняя.'); }); on('reliefNext', () => api.next()); on('reliefKeep', () => api.keep()); document.querySelectorAll('#reliefResult [data-show]').forEach((b) => b.addEventListener('click', () => api.show(b.dataset.show)));
  return api;
}
