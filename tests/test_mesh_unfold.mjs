// From seams to the packed unfolding, with the real `flatten.py` laying the pieces (V-182). The code and this test come from the owner's own program for painting models.
//   BUILDBIBLE_PYTHON=<python with scipy> node --test tests/test_mesh_unfold.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import * as SM from '../src/buildbible/extensions/mesh_check/ui/uv/seams.js';
import * as UF from '../src/buildbible/extensions/mesh_check/ui/uv/unfold.js';
import { buildUV, makePart, score } from '../src/buildbible/extensions/mesh_check/ui/uv/uv-build.js';
import { packIslands } from '../src/buildbible/extensions/mesh_check/ui/uv/uv-pack.js';
import { coverage } from '../src/buildbible/extensions/mesh_check/ui/uv/uv-measure.js';

// раскладчик живёт, пока идут тесты: запуск Python на каждый вызов длился бы дольше самой работы
const HOST = `import sys; from http.server import *; from buildbible.extensions.mesh_check.flatten import serve
class H(BaseHTTPRequestHandler):
    def do_POST(s):
        d = serve(s.rfile.read(int(s.headers['Content-Length']))); s.send_response(200); s.send_header('Content-Length', str(len(d))); s.end_headers(); s.wfile.write(d)
    def log_message(s, *a): pass
h = HTTPServer(('127.0.0.1', 0), H); print(h.server_port, flush=True); h.serve_forever()`;
const child = spawn(process.env.BUILDBIBLE_PYTHON || 'python', ['-B', '-X', 'utf8', '-c', HOST], { cwd: `${import.meta.dirname}/../src`, stdio: ['ignore', 'pipe', 'inherit'], windowsHide: true }), port = new Promise((ok, no) => { child.stdout.once('data', (d) => ok(+d)); child.once('exit', () => no(Error('раскладчик не запустился'))); });
test.after(() => child.kill());
const flatten = async (body) => { const r = await fetch(`http://127.0.0.1:${await port}/`, { method: 'POST', body }); assert.ok(r.ok); return r.arrayBuffer(); };
function grid(nx, ny, at) { const pos = [], index = []; for (let j = 0; j <= ny; j++) for (let i = 0; i <= nx; i++) pos.push(...at(i / nx, j / ny)); for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) { const a = j * (nx + 1) + i, b = a + 1, c = a + nx + 1, d = c + 1; index.push(a, b, d, a, d, c); } return { pos, index }; }
function box(n = 5, shift = 0) {
  const pos = [], index = []; for (const [o, u, v] of [[[0, 0, 1], [1, 0, 0], [0, 1, 0]], [[1, 0, 0], [-1, 0, 0], [0, 1, 0]], [[1, 0, 1], [0, 0, -1], [0, 1, 0]], [[0, 0, 0], [0, 0, 1], [0, 1, 0]], [[0, 1, 1], [1, 0, 0], [0, 0, -1]], [[0, 0, 0], [1, 0, 0], [0, 0, 1]]]) { const g = grid(n, n, (i, j) => [0, 1, 2].map((k) => o[k] + u[k] * i + v[k] * j + (k ? 0 : shift))), base = pos.length / 3; pos.push(...g.pos); index.push(...g.index.map((x) => x + base)); }
  return { pos: Float32Array.from(pos), index: Uint32Array.from(index) };
}
const turn = (nx, ny, r) => { const g = grid(nx, ny, (u, v) => [r(v)[0] * Math.cos(u * 2 * Math.PI), r(v)[1], -r(v)[0] * Math.sin(u * 2 * Math.PI)]); return { pos: Float32Array.from(g.pos), index: Uint32Array.from(g.index) }; };
const tube = () => turn(24, 10, (v) => [1, v * 3]), ball = () => turn(24, 14, (v) => [Math.sin(v * Math.PI), -Math.cos(v * Math.PI)]);
const search = async (shape, opts) => { const G = SM.meshGraph(shape.pos, shape.index), seam = await UF.findSeams(G, SM.seamCost(G), flatten, { limit: 1.4, ...opts }), lay = await UF.layout(G, seam, flatten); return { G, seam, lay }; };

test('куб режется только по граням, труба остаётся одним куском с прямым разрезом', async () => {
  const c = await search(box()); for (let e = 0; e < c.G.ne; e++) if (c.seam[e]) assert.ok(Math.abs(c.G.bend[e]) > 1, 'шов посреди плоской стороны'); assert.ok(c.lay.charts.every((x) => UF.lies(x, 1.05)));
  const t = await search(tube()); assert.equal(t.lay.charts.length, 1); let cut = 0; for (let e = 0; e < t.G.ne; e++) if (t.seam[e] && !t.G.hard[e]) cut++; assert.equal(cut, 10);
});
test('шар делится на немного кусков, и каждый ложится без складок и наложений', async () => {
  const { lay } = await search(ball()), real = lay.charts.filter((c) => c.area > 0); assert.ok(real.length <= 8, `кусков ${real.length}`); for (const c of real) assert.ok(c.stretch < 1.6 && c.overlap < 0.001 && !c.flips, JSON.stringify(c));
});
test('швы человека остаются, а две грани спина к спине не ложатся друг на друга', async () => {
  const t = tube(), G = SM.meshGraph(t.pos, t.index), own = new Uint8Array(G.ne); for (let e = 0; e < G.ne; e++) if (Math.abs(G.P[G.ev[e * 2] * 3 + 1] - 1.5) < 1e-6 && Math.abs(G.P[G.ev[e * 2 + 1] * 3 + 1] - 1.5) < 1e-6) own[e] = 1;
  const seam = await UF.findSeams(G, SM.seamCost(G), flatten, { limit: 1.4, fixed: own, glue: false }); for (let e = 0; e < G.ne; e++) if (own[e]) assert.equal(seam[e], 1); assert.equal(SM.islands(G, seam).count, 2);
  const flat = { pos: Float32Array.from([0, 0, 0, 1, 0, 0, 0, 1, 0]), index: Uint32Array.from([0, 1, 2, 0, 2, 1]) }, two = await search(flat); assert.equal(two.lay.charts.length, 2);
});
test('упаковка: острова не касаются, не зеркалятся и лежат внутри квадрата', () => {
  let seed = 5; const R = () => (seed = seed * 16807 % 2147483647) / 2147483647, list = Array.from({ length: 60 }, (_, q) => { const n = 9, r = q < 4 ? 1 : 0.04 + 0.3 * R() ** 3, p = Array.from({ length: n }, (_, i) => { const a = i / n * 2 * Math.PI, k = r * (0.4 + 0.6 * R()); return [Math.cos(a) * k, Math.sin(a) * k * 0.6]; }); return Float64Array.from(p.flatMap((x, i) => [0, 0, ...x, ...p[(i + 1) % n]])); });
  const size = 1024, pad = 6, r = packIslands(list, { size, pad }), put = list.map((a, i) => { const { angle, x, y } = r.at[i], c = Math.cos(angle) * r.scale, s = Math.sin(angle) * r.scale, out = new Float64Array(a.length); for (let k = 0; k < a.length; k += 2) { out[k] = a[k] * c - a[k + 1] * s + x; out[k + 1] = a[k] * s + a[k + 1] * c + y; } return out; });
  assert.ok(put.every((a) => a.every((v) => v >= 0 && v <= 1))); const side = (a) => (a[2] - a[0]) * (a[5] - a[1]) - (a[3] - a[1]) * (a[4] - a[0]); put.forEach((a) => assert.ok(side(a) > 0));
  const far = (a, b) => { let d = Infinity; for (let i = 0; i < a.length; i += 6) for (let j = 0; j < b.length; j += 6) { const [px, py, ax, ay, bx, by] = [a[i + 2], a[i + 3], b[j + 2], b[j + 3], b[j + 4], b[j + 5]], l = (bx - ax) ** 2 + (by - ay) ** 2, t = Math.max(0, Math.min(1, ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / l)); d = Math.min(d, Math.hypot(ax + (bx - ax) * t - px, ay + (by - ay) * t - py)); } return d; };
  for (let i = 0; i < put.length; i++) for (let j = 0; j < put.length; j++) if (i !== j) assert.ok(far(put[i], put[j]) * size >= pad - 0.01, `между островами ${(far(put[i], put[j]) * size).toFixed(2)}`); assert.ok(coverage([{ index: Uint32Array.from({ length: 60 * 27 }, (_, i) => i), uv: Float32Array.from(put.flatMap((a) => [...a])) }], 1024).overlap === 0);
});
test('готовая развёртка держит порядок граней, место каждой вершины и одинаковую плотность', async () => {
  const parts = [makePart(box(4)), makePart(tube())], net = { flatten, pack: async (a, o) => packIslands(a, o) }, r = await buildUV(parts, 'auto', net, { size: 512, pad: 2, overlap: (u) => coverage(u) });
  r.parts.forEach((p, i) => { assert.equal(p.index.length, parts[i].index.length); p.index.forEach((v, k) => assert.equal(p.from[v], parts[i].index[k])); }); assert.ok(r.score.overlap < 1e-6 && r.score.stretch < 1.1 && r.score.fill > 0.5, JSON.stringify(r.score));
  const again = r.parts.map((p, i) => SM.seamsFromUV(parts[i].G, p.uv, p.index)); assert.deepEqual(again.map((s, i) => SM.islands(parts[i].G, s).count), r.seams.map((s, i) => SM.islands(parts[i].G, s).count)); assert.equal(score(parts, r.parts, again, (u) => coverage(u)).islands, r.score.islands);
});
