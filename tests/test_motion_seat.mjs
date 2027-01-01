// «Посадить на эталон»: the skeleton of one model in another one. The model looks and moves as it did, and the movements of the standard play on it.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { T } from './motion_man.mjs';
import { readGlb, writeGlb } from '../src/buildbible/extensions/motion_studio/ui/bench/glb.mjs';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { lookOver, numbered, seatRig } from '../src/buildbible/extensions/motion_studio/ui/bench/seat.mjs';
import { saysSeat } from '../src/buildbible/extensions/motion_studio/ui/bench/seats.mjs';
import { keyPart } from '../src/buildbible/extensions/motion_studio/ui/bench/things.mjs';
import { loadModel } from '../src/buildbible/web/viewer3d.js';

const bytesOf = name => { const b = readFileSync(new URL(`../src/buildbible/extensions/motion_studio/ui/figures/${name}.glb`, import.meta.url)); return b.buffer.slice(b.byteOffset, b.byteOffset + b.length); };
async function model(buffer) {
  const { root, clips } = await loadModel(`data:application/octet-stream;base64,${Buffer.from(numbered(buffer)).toString('base64')}`, '.glb', () => 'data:,');
  return { buffer, clips, perf: new Performer(T, root) };
}
/** The same file with bones called bone_0, bone_1 … */
function nameless(buffer) {
  const { json, bin } = readGlb(buffer);
  [...new Set(json.skins.flatMap(s => s.joints))].forEach((node, n) => { json.nodes[node].name = `bone_${n}`; });
  return writeGlb({ json, bin });
}
async function seated(standardBytes, modelBytes) {
  const standard = await model(standardBytes), own = await model(modelBytes), { buffer, apart, report } = seatRig(T, standard, own), made = { ...await model(buffer), apart };
  return { standard, own, made, report, seen: lookOver(T, standard, own, made) };
}

test('a model on the skeleton of another one looks and moves as it did, and takes the poses of the other', async () => {
  for (const [standard, own] of [['fox', 'man'], ['man', 'fox'], ['cat', 'dog'], ['dog', 'mouse']]) {
    const { made, seen, report, ...it } = await seated(bytesOf(standard), bytesOf(own)), what = `${own} on ${standard}`;
    assert.ok(seen.rest_mm < 0.05, `${what}: the skin has gone by ${seen.rest_mm} mm`);
    assert.ok(seen.clips_mm < 0.5, `${what}: in the clips it has gone by ${seen.clips_mm} mm`);
    assert.ok(seen.pose_deg < 0.5, `${what}: ${seen.pose_at} is off by ${seen.pose_deg}°`);
    const limbs = perf => Object.fromEntries(Object.entries(perf.rig.limbs).map(([id, l]) => [id, [l.upper, l.lower, l.end].map(i => perf.names[i])]));
    assert.deepEqual(limbs(made.perf), limbs(it.standard.perf), what);
    assert.deepEqual([report.clips, made.clips.map(c => c.name)], [it.own.clips.length, it.own.clips.map(c => c.name)], what);
    assert.equal(new Set(made.perf.names).size, made.perf.names.length, `${what}: two bones are called alike`);
  }
});

test('a clip of the standard plays on the seated model as it is, and its hands stay on their way', async () => {
  const { standard, made } = await seated(bytesOf('fox'), bytesOf('woman')), walk = standard.clips.find(c => c.name === 'Шаг');
  for (const part of [0.2, 0.6]) {
    const way = [standard.perf, made.perf].map(p => {
      const mixer = new T.AnimationMixer(p.root); mixer.clipAction(walk).play(); mixer.setTime(walk.duration * part); p.root.updateMatrixWorld(true);
      const at = name => p.bones[p.byName.get(name)].getWorldPosition(new T.Vector3()), { armL, legR } = standard.perf.rig.limbs;
      return [armL, legR].flatMap(l => [[l.upper, l.lower], [l.lower, l.end]]).map(([a, b]) => at(standard.perf.names[b]).sub(at(standard.perf.names[a])));
    });
    way[0].forEach((v, i) => assert.ok(v.angleTo(way[1][i]) * 180 / Math.PI < 1, `the bone ${i} at ${part}: ${v.angleTo(way[1][i]) * 180 / Math.PI}°`));
  }
});

test('a skeleton whose names tell nothing is a standard too, and gives its names', async () => {
  const { made, seen } = await seated(nameless(bytesOf('man')), bytesOf('fox'));
  assert.ok(seen.rest_mm < 0.05 && seen.pose_deg < 0.5, JSON.stringify(seen));
  assert.match(made.perf.names[made.perf.rig.limbs.armL.end], /^bone_\d+$/);
});

test('the joints of the seated model bend as the standard has told, and it carries that inside', async () => {
  const rules = { limits: { elbow: { bend: 120 } }, reference: { title: 'Fox', hinges: { leftLowerArm: [0.1, 0.2, -1], rightLowerLeg: [1, 0.1, 0] }, zero: { leftFoot: [-20, 5, 0], rightHand: [0, 12, 3] } } };
  const standard = await model(bytesOf('fox')), own = await model(bytesOf('man'));
  standard.perf.setJoints(rules);
  const { buffer, report } = seatRig(T, { ...standard, title: 'fox', rules }, own), made = await model(buffer), inside = readGlb(buffer).json.asset.extras.buildbible_rig;
  assert.equal(report.joints, true);
  assert.deepEqual([inside.limits, inside.reference.format, inside.reference.title], [{ joints: rules.limits }, 'rig-reference/1', 'Fox']);
  made.perf.setJoints({ limits: inside.limits.joints, reference: inside.reference });
  const [S, N] = [standard.perf, made.perf], near = (a, b) => a.angleTo(b) * 180 / Math.PI;
  assert.ok(N.reference && !N.reference.other && !N.reference.lost.length, JSON.stringify(N.reference));
  assert.equal(N.names[N.rig.limbs.armR.end], S.names[S.rig.limbs.armR.end]);
  for (const id of ['armL', 'legR']) assert.ok(near(S.reference.hinges.get(S.rig.limbs[id]), N.reference.hinges.get(N.rig.limbs[id])) < 0.01, `${id}: the axis in the bone is another`);
  for (const id of ['legL', 'armR']) {  // the level of a foot and the straight of a hand are the same turns of the same bones
    const level = p => p.reference.zero.get(p.rig.limbs[id].end).clone().multiply(p.restTurn[p.rig.limbs[id].end]);
    assert.ok(near(level(S), level(N)) < 0.05, `${id}: ${near(level(S), level(N))}°`);
  }
  const plain = seatRig(T, { ...(await model(bytesOf('fox'))), title: 'fox' }, own), said = readGlb(plain.buffer).json.asset.extras.buildbible_rig;
  assert.deepEqual([plain.report.joints, said.limits, said.reference.hinges, said.reference.title], [false, undefined, undefined, 'fox']);
});

/** The man with something else in his file: `change(json, add)`, where `add(values, type)` puts a row of numbers in and gives its number. */
function changed(change) {
  const { json, bin } = readGlb(bytesOf('man')), parts = [bin]; let size = bin.length;
  const add = (values, type) => {
    const row = new Uint8Array(Float32Array.from(values).buffer), wide = { SCALAR: 1, VEC3: 3, VEC4: 4 }[type], pad = new Uint8Array(-size & 3);
    json.bufferViews.push({ buffer: 0, byteOffset: size + pad.length, byteLength: row.length }); parts.push(pad, row); size += pad.length + row.length;
    return json.accessors.push({ bufferView: json.bufferViews.length - 1, componentType: 5126, count: values.length / wide, type, ...(type === 'SCALAR' ? { min: [Math.min(...values)], max: [Math.max(...values)] } : {}), ...(type === 'VEC3' ? { min: [-9, -9, -9], max: [9, 9, 9] } : {}) }) - 1;
  };
  change(json, add, name => json.nodes.findIndex(n => n.name === `mixamorig:${name}`));
  const whole = new Uint8Array(size); let to = 0; for (const p of parts) { whole.set(p, to); to += p.length; }
  json.buffers[0].byteLength = size;
  return writeGlb({ json, bin: whole });
}
const clip = (json, rows) => { json.animations = [{ name: 'one', samplers: rows.map(([input, output, interpolation = 'LINEAR']) => ({ input, output, interpolation })), channels: rows.map(([, , , node, path], sampler) => ({ sampler, target: { node, path } })) }]; };
const turned = (json, node, by) => { const n = json.nodes[node], q = new T.Quaternion().fromArray(n.rotation || [0, 0, 0, 1]); return q.multiply(new T.Quaternion().setFromAxisAngle(new T.Vector3(1, 0.3, 0).normalize(), by)).toArray(); };

test('a clip of any kind is told anew as it was, at every moment', async () => {
  const cases = {
    'the node over the skeleton is carried about': (json, add, of) => {
      const arm = json.nodes.findIndex(n => n.children?.includes(of('Hips'))), put = v => (json.nodes[arm].translation || [0, 0, 0]).map((c, i) => c + v[i]);
      clip(json, [[add([0, 0.2, 0.3, 0.4, 1], 'SCALAR'), add([[0, 0, 0], [0, 0, 0], [0.4, 0, 1.8], [0, 0, 0], [0, 0, 0]].flatMap(put), 'VEC3'), 'LINEAR', arm, 'translation']]);
    },
    'a hand is hidden for a while': (json, add, of) => clip(json, [[add([0, 0.2, 0.35, 1], 'SCALAR'), add([1, 1, 1, 0, 0, 0, 1, 1, 1, 1, 1, 1], 'VEC3'), 'STEP', of('LeftHand'), 'scale'],
      [add([0, 1], 'SCALAR'), add([0, 0.5].flatMap(a => turned(json, of('LeftForeArm'), a)), 'VEC4'), 'LINEAR', of('LeftForeArm'), 'rotation']]),
    'an arm jumps from a key to a key': (json, add, of) => clip(json, [[add([0, 0.21, 0.37, 1], 'SCALAR'), add([0, 1.2, -0.4, 0.3].flatMap(a => turned(json, of('LeftForeArm'), a)), 'VEC4'), 'STEP', of('LeftForeArm'), 'rotation']]),
    'an arm goes along a curve': (json, add, of) => clip(json, [[add([0, 0.5, 1], 'SCALAR'), add([0, 1, 0].flatMap(a => [0, 0, 0, 0, ...turned(json, of('RightArm'), a), 0, 0, 0, 0]), 'VEC4'), 'CUBICSPLINE', of('RightArm'), 'rotation']]),
  };
  for (const [what, change] of Object.entries(cases)) {
    const { seen, made } = await seated(bytesOf('fox'), changed(change));
    assert.ok(seen.rest_mm < 0.05 && seen.clips_mm < 1, `${what}: ${JSON.stringify(seen)}`);
    assert.ok(made.clips[0].tracks.every(t => t.values.every(Number.isFinite) && t.times.every(Number.isFinite)), `${what}: not a number in the file`);
  }
});

test('a thing that is a joint itself stays where it is', async () => {
  const held = changed((json, add, of) => { json.meshes.push({ primitives: [{ attributes: { POSITION: add([0, 0, 0, 0.3, 0, 0, 0, 0.3, 0.05], 'VEC3') } }] }); json.nodes[of('RightHand')].mesh = json.meshes.length - 1; });
  const { seen, made } = await seated(bytesOf('fox'), held);
  assert.ok(seen.rest_mm < 0.05 && seen.clips_mm < 0.5, JSON.stringify(seen));
  assert.equal(made.apart.size, 1);
});

test('what has gone wrong is seen wherever in the clip it is', async () => {
  const own = changed((json, add, of) => clip(json, [[add([0, 0.2, 0.3, 0.4, 1], 'SCALAR'), add([0, 0, 1, 0, 0].flatMap(a => turned(json, of('LeftArm'), a)), 'VEC4'), 'LINEAR', of('LeftArm'), 'rotation']]));
  const { standard, own: it, made } = await seated(bytesOf('fox'), own);
  made.clips[0].tracks.forEach(t => { if (t.name.includes('upper_armL')) for (let i = 4; i < t.values.length; i += 1) t.values[i] = t.values[i % 4]; });
  assert.ok(lookOver(T, standard, it, made).clips_mm > 50);
});

test('a man is not put on a cat', async () => {
  const [cat, man] = [await model(bytesOf('cat')), await model(bytesOf('man'))];
  assert.throws(() => seatRig(T, cat, man), /эталон стоит на четырёх лапах/);
  assert.throws(() => seatRig(T, man, cat), /эталон стоит на двух ногах/);
});

test('what came of it is said in words', () => {
  globalThis.BBWords = { plural: (n, one, few, many) => (n % 10 === 1 && n % 100 !== 11 ? one : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? few : many) };
  const [done, look] = saysSeat({ bones: 52, added: 3, kept: 12, absent: [], clips: 1, known: { standard: 'names', model: 'names', guessed: false } });
  assert.equal(done, 'Общих костей 52, добавлено 3, своих осталось 12. Кожа не сдвинулась, поза эталона сошлась. Пересчитан 1 клип.');
  assert.equal(look, '');
  const [, warned] = saysSeat({ bones: 20, added: 9, kept: 0, absent: ['a', 'b', 'c', 'd', 'e'], clips: 0, known: { standard: 'names', model: 'build', guessed: true } });
  assert.match(warned, /a, b, c, d и ещё 1\..*Кости модели узнаны по строению.*перепутаны/);
});

test('a long name goes into the key of a job in whole letters', () => {
  const name = 'Очень длинное имя персонажа.glb', part = keyPart(name, 90);
  assert.ok(part.length <= 90 && name.startsWith(decodeURIComponent(part)));
  assert.equal(decodeURIComponent(keyPart('hero.glb', 90)), 'hero.glb');
});
