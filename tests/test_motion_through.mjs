// What goes through what: a hand sunk into the belly is told, a hand laid on it is a touch. On the man of the workshop
// and on its beasts, because a body is known here by its own skin.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
class NoPicture extends EventTarget { style = {}; width = 1; height = 1; set src(url) { this.url = url; queueMicrotask(() => this.dispatchEvent(new Event('load'))); } get src() { return this.url; } }
globalThis.document ??= { createElementNS: () => new NoPicture() };
globalThis.self ??= globalThis;
globalThis.window ??= globalThis;
globalThis.ProgressEvent ??= class { constructor(type, more) { Object.assign(this, { type }, more); } };
const { THREE: T, loadModel } = await import('../src/buildbible/web/viewer3d.js');
const { Performer } = await import('../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs');
const { inspect, lay } = await import('../src/buildbible/extensions/motion_studio/ui/bench/take.mjs');
const { readThrough, solids } = await import('../src/buildbible/extensions/motion_studio/ui/bench/through.mjs');

const FPS = 30;
async function figure(name) {
  const data = readFileSync(new URL(`../src/buildbible/extensions/motion_studio/ui/figures/${name}.glb`, import.meta.url)).toString('base64');
  const { root, clips } = await loadModel(`data:application/octet-stream;base64,${data}`, '.glb', () => 'data:,');
  return { root, clips, perf: new Performer(T, root) };
}

/** Turn the bone of a joint so that the next joint of the limb looks at a place of the world. */
function aim(perf, i, next, to) {
  const b = perf.bones[i], from = b.getWorldPosition(new T.Vector3()), way = perf.bones[next].getWorldPosition(new T.Vector3()).sub(from).normalize();
  const q = new T.Quaternion().setFromUnitVectors(way, to.clone().sub(from).normalize()).multiply(b.getWorldQuaternion(new T.Quaternion()));
  b.quaternion.copy(b.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(q)); b.updateMatrixWorld(true);
}
/** The left hand goes to a place in front of the belly, `ahead` of its middle in shares of the height. */
function handTo(perf, ahead) {
  const { upper, lower, end } = perf.rig.limbs.armL, h = perf.height, belly = perf.restWorld[perf.rig.hips].clone().addScaledVector(perf.front, ahead * h).add(new T.Vector3(0, 0.05 * h, 0));
  aim(perf, upper, lower, perf.restWorld[upper].clone().add(new T.Vector3(0, -h, 0)).addScaledVector(perf.front, 0.1 * h));
  aim(perf, lower, end, belly);
}
const readings = async ahead => { const { perf } = await figure('man'), solid = solids(T, perf); handTo(perf, ahead); const row = solid.now(); return { perf, solid, row, deep: Math.max(...solid.probes.map((p, k) => (p.limb === 'armL' ? row[k].deep : 0))) / perf.height }; };

test('a hand in the belly is told with its name and its place, one word for the hand and its wrist', async () => {
  const { perf, solid, row, deep } = await readings(0), clear = row.map(() => ({ deep: 0, into: '' }));
  assert.ok(deep > 0.012, `${deep} of the height`);
  const marks = readThrough(perf, solid, [clear, clear, ...Array(9).fill(row), clear], FPS);
  assert.equal(marks.length, 1);
  assert.match(marks[0].text, /^Лев(ая кисть|ое предплечье) входит в туловище на \d+ см$/);
  assert.deepEqual([marks[0].kind, marks[0].limb, marks[0].from, marks[0].to], ['through', 'armL', 2 / FPS, 10 / FPS]);
  assert.equal(readThrough(perf, solid, [clear, row, clear], FPS).length, 0, 'one frame of a quick swing nobody sees');
});

test('a hand in front of the belly is not in it', async () => {
  assert.ok((await readings(0.14)).deep < 0.012);
});

test('the other leg is a body too, and it is named', async () => {
  const { perf } = await figure('man'), solid = solids(T, perf), l = perf.rig.limbs;
  aim(perf, l.legL.upper, l.legL.lower, perf.restWorld[l.legR.lower]);
  aim(perf, l.legL.lower, l.legL.end, perf.restWorld[l.legR.lower].clone().add(perf.restWorld[l.legR.end]).multiplyScalar(0.5));
  const row = solid.now(), marks = readThrough(perf, solid, Array(6).fill(row), FPS).filter(m => m.limb === 'legL');
  assert.match(marks[0].text, /^Левая (голень|стопа) входит в правую ногу на \d+ см$/);
});

test('the ready movements of every body go through nothing, and a bare skeleton is not asked', async () => {
  for (const name of ['dog', 'eagle', 'fox', 'cat', 'spider', 'wyvern']) {
    const { root, clips, perf } = await figure(name), file = { key: name, place: 'file', path: `${name}.glb`, name, stamp: '', root, clips }, it = { file, perf };
    for (const clip of clips) { lay(T, it, file, clip); assert.deepEqual(inspect(it).filter(m => m.kind === 'through').map(m => m.text), [], `${name}: ${clip.name}`); }
  }
  assert.equal(solids(T, { skinned: false }), null);
});
