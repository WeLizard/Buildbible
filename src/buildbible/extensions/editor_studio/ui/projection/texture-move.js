// Перенос картинок со старой развёртки на новую. Каждый треугольник новой развёртки берёт цвет из своего же места на старой.
//   Цвет — кубическая выборка без размытия и без тёмной каймы; рельеф — вместе с поворотом острова: иначе бугры смотрели бы не туда.
// tris — по 3 вершины на треугольник, на вершину 8 чисел: новая точка, старая точка, поворот рельефа (2×2). Готовит их turns().
const VERT = `#version 300 es
in vec2 aNew; in vec2 aOld; in vec4 aTurn; uniform float uOwn; out vec2 vOld; flat out vec4 vTurn;
void main(){ vOld = aOld; vTurn = aTurn; gl_Position = vec4((uOwn > .5 ? aOld : aNew) * 2. - 1., 0., 1.); }`;
const FRAG = `#version 300 es
precision highp float; in vec2 vOld; flat in vec4 vTurn; uniform sampler2D uImage; uniform int uKind; uniform float uOwn; layout(location=0) out vec4 oColor; layout(location=1) out vec4 oMask;
ivec2 size; vec4 sum; vec3 plain; float total;
void tap(ivec2 p, float w){ vec4 t = texelFetch(uImage, ((p % size) + size) % size, 0); sum += vec4(t.rgb * t.a, t.a) * w; plain += t.rgb * w; total += w; }
vec4 cubic(float x){ return vec4(((-.5*x+1.)*x-.5)*x, ((1.5*x-2.5)*x)*x+1., ((-1.5*x+2.)*x+.5)*x, ((.5*x-.5)*x)*x); }
void sampleAt(vec2 uv, bool sharp, float k){
  vec2 p = uv * vec2(size) - .5; ivec2 i = ivec2(floor(p)); vec2 f = fract(p);
  if (!sharp) { tap(i, (1.-f.x)*(1.-f.y)*k); tap(i+ivec2(1,0), f.x*(1.-f.y)*k); tap(i+ivec2(0,1), (1.-f.x)*f.y*k); tap(i+ivec2(1,1), f.x*f.y*k); return; }
  vec4 a = cubic(f.x), b = cubic(f.y); for (int y=0;y<4;y++) for (int x=0;x<4;x++) tap(i+ivec2(x-1,y-1), a[x]*b[y]*k);
}
void main(){
  oMask = vec4(1.); size = textureSize(uImage, 0); if (uOwn > .5) { oColor = texelFetch(uImage, ivec2(gl_FragCoord.xy), 0); return; }
  vec2 dx = dFdx(vOld), dy = dFdy(vOld); float step = max(length(dx * vec2(size)), length(dy * vec2(size))); sum = vec4(0.); plain = vec3(0.); total = 0.;
  if (step <= 1.3) sampleAt(vOld, true, 1.); else { int n = int(clamp(ceil(step), 2., 6.)); for (int y=0;y<n;y++) for (int x=0;x<n;x++) sampleAt(vOld + dx*((float(x)+.5)/float(n)-.5) + dy*((float(y)+.5)/float(n)-.5), false, 1.); }
  float a = clamp(sum.a / total, 0., 1.); vec3 c = clamp(a > .002 ? sum.rgb / sum.a : plain / total, 0., 1.);
  if (uKind == 1) { vec3 n = c * 2. - 1.; n.xy = mat2(vTurn.xy, vTurn.zw) * n.xy; c = normalize(n + vec3(0., 0., 1e-4)) * .5 + .5; }
  oColor = vec4(c, a);
}`;
const FULL = `#version 300 es
void main(){ gl_Position = vec4(vec2(gl_VertexID == 1 ? 3. : -1., gl_VertexID == 2 ? 3. : -1.), 0., 1.); }`;
const GROW = `#version 300 es
precision highp float; uniform sampler2D uImage; uniform sampler2D uMask; uniform vec4 uRest; uniform float uLast; layout(location=0) out vec4 oColor; layout(location=1) out vec4 oMask;
void main(){
  ivec2 p = ivec2(gl_FragCoord.xy), s = textureSize(uImage, 0); if (texelFetch(uMask, p, 0).r > .5) { oColor = texelFetch(uImage, p, 0); oMask = vec4(1.); return; }
  vec4 c = vec4(0.); vec3 q = vec3(0.); float n = 0.; for (int y=-1;y<=1;y++) for (int x=-1;x<=1;x++) { ivec2 o = p + ivec2(x,y); if (o.x<0||o.y<0||o.x>=s.x||o.y>=s.y||texelFetch(uMask,o,0).r<.5) continue; vec4 t = texelFetch(uImage,o,0); c += vec4(t.rgb*t.a, t.a); q += t.rgb; n += 1.; }
  if (n > 0.) { oColor = vec4(c.a > .002 ? c.rgb / c.a : q / n, c.a / n); oMask = vec4(1.); } else { oColor = uRest; oMask = vec4(uLast); }
}`;

export function createMover() {
  const canvas = document.createElement('canvas'), gl = canvas.getContext('webgl2', { antialias: false, premultipliedAlpha: false }); if (!gl) throw Error('Перенос текстур: видеокарта недоступна.');
  const program = (v, f) => { const p = gl.createProgram(); for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) { const h = gl.createShader(t); gl.shaderSource(h, s); gl.compileShader(h); if (!gl.getShaderParameter(h, gl.COMPILE_STATUS)) throw Error('Перенос текстур: ' + gl.getShaderInfoLog(h)); gl.attachShader(p, h); } ['aNew', 'aOld', 'aTurn'].forEach((n, i) => gl.bindAttribLocation(p, i, n)); gl.linkProgram(p); return p; };
  const draw = program(VERT, FRAG), grow = program(FULL, GROW), buffer = gl.createBuffer(), at = (p, n) => gl.getUniformLocation(p, n);
  const texture = (w, h, data) => { const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST); if (data) gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, data); else gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, w, h); return t; };
  const target = (size) => { const color = texture(size, size), mask = texture(size, size), fb = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, fb); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, color, 0); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT1, gl.TEXTURE_2D, mask, 0); gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1]); return { color, mask, fb, size }; };
  const drop = (t) => { gl.deleteTexture(t.color); gl.deleteTexture(t.mask); gl.deleteFramebuffer(t.fb); };
  const use = (p, slot, name, t) => { gl.activeTexture(gl.TEXTURE0 + slot); gl.bindTexture(gl.TEXTURE_2D, t); gl.uniform1i(at(p, name), slot); };
  function cover(image, size, kind, own, count) {      // треугольники в развёртку: в новую или, для чистки краёв, в старую
    const t = target(size); gl.viewport(0, 0, size, size); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.useProgram(draw); use(draw, 0, 'uImage', image); gl.uniform1i(at(draw, 'uKind'), kind === 'normal' ? 1 : 0); gl.uniform1f(at(draw, 'uOwn'), own ? 1 : 0); gl.drawArrays(gl.TRIANGLES, 0, count); return t;
  }
  function spread(from, steps, rest) {      // поле вокруг островов: цвет края расходится наружу, остальное — ровный фон
    let a = from, b = target(from.size); gl.useProgram(grow); gl.viewport(0, 0, from.size, from.size); gl.uniform4fv(at(grow, 'uRest'), rest);
    for (let i = 0; i <= steps; i++) { gl.bindFramebuffer(gl.FRAMEBUFFER, b.fb); use(grow, 0, 'uImage', a.color); use(grow, 1, 'uMask', a.mask); gl.uniform1f(at(grow, 'uLast'), i === steps ? 1 : 0); gl.drawArrays(gl.TRIANGLES, 0, 3); [a, b] = [b, a]; } drop(b); return a;
  }
  // image — картинка или холст; rest — фон: 'mean' (средний цвет) или [r, g, b, a] 0…1
  function move(tris, image, { size, kind = 'color', pad = 8, rest = 'mean' } = {}) {
    canvas.width = canvas.height = 1; const w = image.width, h = image.height; if (Math.max(size, w, h) > gl.getParameter(gl.MAX_TEXTURE_SIZE)) throw Error(`Перенос текстур: ${Math.max(size, w, h)} точек видеокарта не вмещает.`);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false); gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE); gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false); gl.disable(gl.BLEND); gl.disable(gl.DEPTH_TEST); gl.disable(gl.CULL_FACE);
    const source = texture(w, h, image); gl.bindBuffer(gl.ARRAY_BUFFER, buffer); gl.bufferData(gl.ARRAY_BUFFER, tris, gl.STATIC_DRAW); [[0, 2, 0], [1, 2, 8], [2, 4, 16]].forEach(([i, n, o]) => { gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, n, gl.FLOAT, false, 32, o); });
    const count = tris.length / 8, full = rest === 'mean' ? null : rest; let clean = null;
    if (w === h) { const own = cover(source, w, kind, true, count); clean = spread(own, 3, [0, 0, 0, 0]); }      // за краем старого острова чужой цвет: выборка у края не должна его зацепить
    const got = cover(clean ? clean.color : source, size, kind, false, count), pixels = new Uint8Array(size * size * 4); let base = full;
    if (!base) { gl.readPixels(0, 0, size, size, gl.RGBA, gl.UNSIGNED_BYTE, pixels); let r = 0, g = 0, b = 0, n = 0; for (let i = 0; i < pixels.length; i += 4 * 7) if (pixels[i + 3]) { r += pixels[i]; g += pixels[i + 1]; b += pixels[i + 2]; n++; } base = kind === 'normal' ? [0.5, 0.5, 1, 1] : n ? [r / n / 255, g / n / 255, b / n / 255, 1] : [0, 0, 0, 1]; }
    const out = spread(got, pad, base); gl.bindFramebuffer(gl.FRAMEBUFFER, out.fb); gl.readBuffer(gl.COLOR_ATTACHMENT0); gl.readPixels(0, 0, size, size, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    const code = gl.getError(); drop(out); if (clean) drop(clean); gl.deleteTexture(source); gl.bindFramebuffer(gl.FRAMEBUFFER, null); if (code) throw Error('Перенос текстур: видеокарта вернула ошибку ' + code + '.');
    return new ImageData(new Uint8ClampedArray(pixels.buffer), size, size);
  }
  return { move, dispose() { gl.getExtension('WEBGL_lose_context')?.loseContext(); } };
}

// parts: [{pos, index — старые вершины; uv — старая развёртка; next: {index, uv}}], треугольники в том же порядке. turn — сдвиг картинки из файла.
export function turns(parts, turn = null) {
  let n = 0; for (const p of parts) n += p.index.length; const out = new Float32Array(n * 8), c = turn ? Math.cos(turn.rotation) : 1, s = turn ? Math.sin(turn.rotation) : 0; let o = 0;
  const old = (u, v) => { if (!turn) return [u, v]; const x = u * turn.scale[0], y = v * turn.scale[1]; return [c * x + s * y + turn.offset[0], -s * x + c * y + turn.offset[1]]; };
  for (const p of parts) for (let t = 0; t < p.index.length; t += 3) {
    const i = [0, 1, 2].map((k) => p.index[t + k]), j = [0, 1, 2].map((k) => p.next.index[t + k]), a = i.map((v) => old(p.uv[v * 2], p.uv[v * 2 + 1])), b = j.map((v) => [p.next.uv[v * 2], p.next.uv[v * 2 + 1]]);
    // направление «вправо по картинке» на самом треугольнике, до и после: из них поворот рельефа
    const P = i.map((v) => [p.pos[v * 3], p.pos[v * 3 + 1], p.pos[v * 3 + 2]]), e = [0, 1, 2].map((k) => P[1][k] - P[0][k]), f = [0, 1, 2].map((k) => P[2][k] - P[0][k]), l = Math.hypot(...e) || 1, x = (e[0] * f[0] + e[1] * f[1] + e[2] * f[2]) / l, N = [e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0]], y = Math.hypot(...N) / l || 1e-12;
    const right = (q) => { const du1 = q[1][0] - q[0][0], dv1 = q[1][1] - q[0][1], du2 = q[2][0] - q[0][0], dv2 = q[2][1] - q[0][1], det = du1 * dv2 - dv1 * du2, g = det < 0 ? -1 : 1, X = (l * dv2 - x * dv1) * g, Y = -y * dv1 * g, m = Math.hypot(X, Y); return m > 1e-20 ? [X / m, Y / m, det < 0 ? 1 : -1] : null; };
    const A = right(a), B = right(b); let m = [1, 0, 0, 1];
    if (A && B) { const co = A[0] * B[0] + A[1] * B[1], si = A[0] * B[1] - A[1] * B[0]; m = [co, -B[2] * si, A[2] * si, A[2] * B[2] * co]; }      // столбцы: образ оси X, образ оси Y
    for (let k = 0; k < 3; k++) { out.set([b[k][0], b[k][1], a[k][0], a[k][1], ...m], o); o += 8; }
  }
  return out;
}
