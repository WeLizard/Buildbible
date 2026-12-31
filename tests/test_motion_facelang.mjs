// The languages of a face: common shapes, sounds, muscles, feelings; what sets itself; the folds; the files for an engine.
import test from 'node:test';
import assert from 'node:assert/strict';
import { inflateRawSync, inflateSync } from 'node:zlib';
import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';
import { ARKIT, FEELINGS, UNITS, VISEMES, asVisemes, codeOf, fromCode, spoken, unitsAt, visemesIn } from '../src/buildbible/extensions/motion_studio/ui/bench/facelang.mjs';
import { readNames, rows, shareOfWay } from '../src/buildbible/extensions/motion_studio/ui/bench/correctives.mjs';
import { feelsOf, goodPreset, layFeel, newFeel, overWords, presetOf, speaksIn } from '../src/buildbible/extensions/motion_studio/ui/bench/facefeel.mjs';
import { evenly, readAt, readFace, stands } from '../src/buildbible/extensions/motion_studio/ui/bench/facelive.mjs';
import { OF_LIPS, joined } from '../src/buildbible/extensions/motion_studio/ui/bench/faces.mjs';
import { topOf } from '../src/buildbible/extensions/motion_studio/ui/bench/facefit.mjs';
import { crc32, png, zip } from '../src/buildbible/extensions/motion_studio/ui/bench/files.mjs';
import { foldFiles, paint, rulesOf } from '../src/buildbible/extensions/motion_studio/ui/bench/foldout.mjs';
import { FOLDS_CODE, FOLDS_SHADER } from '../src/buildbible/extensions/motion_studio/ui/bench/unityfolds.mjs';
import { ZONES, drive, skinOf } from '../src/buildbible/extensions/motion_studio/ui/bench/wrinkles.mjs';
import { describeRig } from '../src/buildbible/extensions/motion_studio/ui/bench/rig.mjs';
import { evalCurve, newDoc } from '../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';

const near = (a, b, e = 1e-4) => assert.ok(Math.abs(a - b) <= e, `${a} is not ${b}`), reads = shapes => n => shapes[n] || 0;

/** A head of one bone with shapes; `moves`: name → the way of its three points at full strength. */
function headWith(moves) {
  const names = Object.keys(moves), root = new THREE.Group(), bone = new THREE.Bone(), geometry = new THREE.BufferGeometry();
  bone.name = 'Head'; root.add(bone);
  geometry.setAttribute('position', new THREE.Float32BufferAttribute([0, 0, 0, 1, 0, 0, 0, 1, 0], 3));
  geometry.morphTargetsRelative = true;
  geometry.morphAttributes.position = names.map(n => { const a = new THREE.Float32BufferAttribute(moves[n], 3); a.name = n; return a; });
  const mesh = new THREE.Mesh(geometry);
  mesh.updateMorphTargets(); root.add(mesh);
  return { p: new Performer(THREE, root), mesh, names };
}

test('a face written in muscles is read back the same', () => {
  const face = fromCode('1C+4B+L12D+26C');
  assert.equal(codeOf(reads(face)), '1C+4B+L12D+26C');
  assert.equal(face.mouthSmileRight || 0, 0);
  assert.throws(() => fromCode('99C'), /99C/);
  assert.equal(codeOf(() => 0), '');
  near(unitsAt(reads({ jawOpen: 1 })).get(27).v, 1);
  assert.equal(unitsAt(reads({ jawOpen: 1 })).get(26).v, 0);
});

test('every ready feeling and sound is made of the common shapes and no two feelings are one face', () => {
  for (const { id, shapes } of [...FEELINGS, ...VISEMES]) for (const [n, v] of Object.entries(shapes)) assert.ok(ARKIT.includes(n) && v >= 0 && v <= 1, `${id}: ${n} ${v}`);
  for (const u of UNITS) for (const n of Object.keys(u.shapes)) assert.ok(ARKIT.includes(n), `${u.au}: ${n}`);
  assert.equal(new Set(FEELINGS.map(f => JSON.stringify(f.shapes))).size, FEELINGS.length);
  assert.equal(new Set(VISEMES.map(v => v.id)).size, VISEMES.length);
});

test('sounds are found under the usual names, and a face that has only them speaks by them', () => {
  const names = ['viseme_sil', 'viseme_aa', 'viseme_PP', 'viseme_O'];
  assert.deepEqual([...visemesIn(names).keys()].sort(), ['O', 'PP', 'aa', 'sil'].sort());
  assert.equal(spoken(ARKIT).arkit, 52);
  assert.deepEqual(spoken(ARKIT.filter(n => n !== 'tongueOut')).missing, ['tongueOut']);
  const open = VISEMES.find(v => v.id === 'aa').shapes, channels = Object.keys(open), track = asVisemes({ fps: 30, n: 1, channels, data: channels.map(c => open[c]) });
  const best = track.channels.reduce((a, c, i) => (track.data[i] > track.data[track.channels.indexOf(a)] ? c : a));
  assert.match(best, /aa/i);
});

test('a shape on the way is told by itself: a lid that stands there, or an addition to the way', () => {
  const full = [0, -1, 0, 0, -1, 0, 0, 0, 0], part = k => full.map(v => v * k), aside = [0, 0, 0.1, 0, 0, 0.1, 0, 0, 0];
  const whole = headWith({ Blink_L: full, Blink_L_25: part(0.24), Blink_L_50: part(0.5), Blink_L_75: part(0.77), browUp: aside });
  near(shareOfWay(whole.mesh, 2, 0), 0.5);
  // where the lid is on the way: the sum of all shapes, as an engine draws them
  const height = ({ p, mesh, names }, moves, v) => { p.showShapes({ Blink_L: v }); return names.reduce((s, n, i) => s + mesh.morphTargetInfluences[i] * moves[n][1], 0); };
  const at = v => height(whole, { Blink_L: full, Blink_L_25: part(0.24), Blink_L_50: part(0.5), Blink_L_75: part(0.77), browUp: aside }, v);
  near(at(0.25), -0.24); near(at(0.5), -0.5); near(at(0.75), -0.77); near(at(1), -1);
  let was = 0;
  for (let v = 0; v <= 1.0001; v += 0.05) { const h = at(v); assert.ok(h <= was + 1e-6, `the lid goes back at ${v}`); was = h; }
  whole.p.showShapes({ Blink_L: 0.5 });
  near(whole.p.shapeNow('Blink_L'), 0.5);  // the slider shows what was asked, not what is left of it

  const added = headWith({ Blink_L: full, Blink_L_50: aside });
  added.p.showShapes({ Blink_L: 0.5 });
  assert.deepEqual([...added.mesh.morphTargetInfluences], [0.5, 1]);
});

test('a clip that has the shapes of the way in it is not corrected twice', () => {
  const full = [0, -1, 0, 0, -1, 0, 0, 0, 0], { p, mesh } = headWith({ Blink_L: full, Blink_L_50: full.map(v => v / 2) });
  p.showShapes({ Blink_L: 0.5 });
  const made = [...mesh.morphTargetInfluences];
  p.fixes.apply();
  assert.deepEqual([...mesh.morphTargetInfluences], made);
  near(p.shapeNow('Blink_L'), 0.5);
});

test('names tell what a shape corrects; what they do not tell is not guessed', () => {
  const { rules, unknown } = readNames(['jawOpen', 'mouthFunnel', 'mouthSmileLeft', 'CORR_jawOpen_mouthFunnel', 'Corr_Knee_90_L', 'Corr_Mystery', 'eyeBlinkLeft', 'eyeBlinkLeft_50']);
  assert.deepEqual(rules.map(r => [r.name, r.kind]), [['CORR_jawOpen_mouthFunnel', 'both'], ['Corr_Knee_90_L', 'joint'], ['eyeBlinkLeft_50', 'way']]);
  assert.deepEqual(unknown, ['Corr_Mystery']);
  assert.deepEqual(rows(rules).find(r => r.kind === 'way').x, [0, 0.5, 1]);
});

test('two shapes together call their corrective by the product, on a stepped back shape too', () => {
  const some = [0, 0.1, 0, 0, 0, 0, 0, 0, 0], { p, mesh, names } = headWith({ jawOpen: some, mouthFunnel: some, CORR_jawOpen_mouthFunnel: some });
  p.showShapes({ jawOpen: 0.5, mouthFunnel: 0.8 });
  near(mesh.morphTargetInfluences[names.indexOf('CORR_jawOpen_mouthFunnel')], 0.4);
});

test('a feeling enters, stays and leaves; over speech it leaves the mouth to the words', () => {
  const f = FEELINGS.find(x => x.id === 'surprise'), l = layFeel(newFeel(f, 1, 2, false), 5, n => [n]), at = t => evalCurve(l.shapes.browInnerUp, t, 1)[0];
  near(at(0.9), 0); near(at(2), f.shapes.browInnerUp); near(at(3.1), 0);
  assert.ok(l.shapes.jawOpen);
  const said = layFeel(newFeel(f, 0, 5, true), 5, n => [n]);
  assert.equal(said.shapes.jawOpen, undefined);
  near(evalCurve(said.shapes.browInnerUp, 0, 1)[0], f.shapes.browInnerUp);  // at the edge of the clip it is there at once
  near(overWords({ mouthSmileLeft: 1 }).mouthSmileLeft, 0.7);
  assert.deepEqual(feelsOf({ layers: [l, { shapes: {} }] }), [l]);
  const talks = { fps: 10, n: 20, channels: ['jawOpen'], data: Array.from({ length: 20 }, (_, i) => (i > 10 ? (i % 2) * 0.5 : 0)) }, item = { at: 0, len: 2, from: 0 };
  assert.equal(speaksIn(item, talks, 0, 0.9), false);
  assert.equal(speaksIn(item, talks, 1.1, 1.9), true);
});

test('a face of one own is kept by the common names and a foreign file is no face', () => {
  const p = presetOf('Моё', reads({ mouthSmileLeft: 0.61234, jawOpen: 0.001 }));
  assert.deepEqual(p.shapes, { mouthSmileLeft: 0.612 });
  assert.ok(goodPreset(JSON.parse(JSON.stringify(p))));
  assert.equal(goodPreset({ title: 'x', shapes: { a: 'b' } }), null);
});

const row = (t, h = [0, 0, 0], g = [0.3, 0.3, 0.5, 0.01, 1, 0], more = {}) => ({ t, ok: 1, s: [0], h, g, p: [0], at: [0.5, 0.5, 0.4], ...more });
test('a calm face is one that stands still, looks at the camera and keeps the mouth shut', () => {
  const still = Array.from({ length: 20 }, (_, i) => row(i / 20));
  assert.equal(stands(still), true);
  assert.equal(stands(still.map((r, i) => (i === 9 ? { ...r, g: [0.05, 0.05, 0.5, 0.01, 1, 0] } : r))), true, 'a blink is no movement');
  assert.equal(stands(still.map((r, i) => ({ ...r, h: [i, 0, 0] }))), false);
  assert.equal(stands(still.map(r => ({ ...r, h: [28, 0, 0] }))), false, 'turned aside, however still');
  assert.equal(stands(still.map(r => ({ ...r, g: [0.3, 0.3, 0.5, 0.3, 1, 0] }))), false, 'an open mouth');
  assert.equal(stands(still.slice(0, 4)), false);
  assert.equal(stands([]), false);
});

test('a take comes out at even moments and says where the face was not seen', () => {
  const rowsAt = [row(0, [0, 0, 0]), row(0.1, [10, 0, 0]), row(0.9, [20, 0, 0])], out = evenly(rowsAt, 10, 1);
  assert.equal(out.length, 10);
  near(evenly([row(0, [0, 0, 0]), row(0.2, [10, 0, 0])], 10, 0.3)[1].h[0], 5);
  assert.equal(out[5].ok, 0);
  assert.equal(out[9].ok, 1);
  assert.deepEqual(readAt([...rowsAt, { t: .5, ok: 0 }, row(1.02, [0, 0, 0])], 10, 10), [0, 1, 9]);  // the others are drawn between them
});

test('the lips of a voice and the rest of a camera make one face', () => {
  const lips = { fps: 30, n: 3, channels: ['jawOpen', 'browInnerUp'], data: [0.5, 0, 0.5, 0, 0.5, 0], sound: 'data:audio/webm;base64,AA==', moves: null, source: 'voice' };
  const upper = { fps: 30, n: 3, channels: ['jawOpen', 'browInnerUp'], data: [0, 0.9, 0, 0.9, 0, 0.9], head: [1, 2, 3, 1, 2, 3, 1, 2, 3], moves: null, source: 'camera' };
  const all = joined(lips, upper), of = c => all.data[all.channels.length + all.channels.indexOf(c)];
  near(of('jawOpen'), 0.5); near(of('browInnerUp'), 0.9);
  assert.ok(all.sound && all.head.length === 9);
  assert.ok(OF_LIPS.test('jawOpen') && !OF_LIPS.test('browInnerUp'));
});

test('only what the camera is let to play is taken from it, the lips stay with the voice', () => {
  const some = [0, 0.1, 0, 0, 0, 0, 0, 0, 0], { p } = headWith({ jawOpen: some, browInnerUp: some }), track = (jaw, brow) => ({ fps: 30, n: 1, channels: ['jawOpen', 'browInnerUp'], data: [jaw, brow] });
  const doc = { ...newDoc(), face: { src: { root: 'product', path: 'a.face.json' }, at: 0, len: 5, from: 0, fadeIn: 0, fadeOut: 0, head: 0 } }, sources = { base: null, strips: new Map(), face: track(0.6, 0.1) };
  p.live = { track: track(0, 0.9), head: null, only: c => !OF_LIPS.test(c) };
  p.pose(1, doc, sources, false);
  near(p.shapeNow('jawOpen'), 0.6); near(p.shapeNow('browInnerUp'), 0.9);
  p.live = { track: track(0, 0.9), head: null };
  p.pose(1, doc, sources, false);
  near(p.shapeNow('jawOpen'), 0);
});

test('a jaw is not opened so far that the teeth come out', () => {
  assert.ok(topOf('jawOpen') < 1.3 && topOf('mouthLowerDownLeft') < topOf('browDownLeft'));
});

test('the bones of a full Rigify figure: the skin goes by DEF, the mechanism is no part of a body', () => {
  const bones = [['root', ''], ['hand_ik.L', 'root'], ['ORG-spine', 'root'], ['ORG-spine.001', 'ORG-spine'], ['ORG-spine.002', 'ORG-spine.001'], ['ORG-spine.003', 'ORG-spine.002'], ['ORG-spine.004', 'ORG-spine.003'], ['ORG-spine.005', 'ORG-spine.004'], ['ORG-spine.006', 'ORG-spine.005'],
    ['DEF-spine', 'ORG-spine'], ...[1, 2, 3, 4, 5, 6].map(n => [`DEF-spine.00${n}`, n > 1 ? `DEF-spine.00${n - 1}` : 'DEF-spine']), ['ORG-pelvis.L', 'ORG-spine'], ...['L', 'R'].flatMap(s => [[`ORG-shoulder.${s}`, 'ORG-spine.003'], [`DEF-upper_arm.${s}`, `ORG-shoulder.${s}`], [`DEF-upper_arm.${s}.001`, `DEF-upper_arm.${s}`], [`DEF-forearm.${s}`, `DEF-upper_arm.${s}.001`], [`DEF-forearm.${s}.001`, `DEF-forearm.${s}`], [`DEF-hand.${s}`, `DEF-forearm.${s}.001`],
      [`DEF-thigh.${s}`, 'ORG-spine'], [`DEF-thigh.${s}.001`, `DEF-thigh.${s}`], [`DEF-shin.${s}`, `DEF-thigh.${s}.001`], [`DEF-shin.${s}.001`, `DEF-shin.${s}`], [`DEF-foot.${s}`, `DEF-shin.${s}.001`]])];
  const names = bones.map(b => b[0]), rig = describeRig(bones.map(([name, up]) => ({ name, parent: names.indexOf(up) }))), partOf = n => rig.partOf[names.indexOf(n)], of = l => [l.upper, l.lower, l.end].map(i => names[i]);
  assert.deepEqual(['hand_ik.L', 'ORG-spine', 'DEF-spine.003', 'DEF-spine.004', 'DEF-spine.006'].map(partOf), ['other', 'root', 'torso', 'head', 'head']);
  assert.deepEqual(of(rig.limbs.armL), ['DEF-upper_arm.L', 'DEF-forearm.L', 'DEF-hand.L']);
  assert.deepEqual(of(rig.limbs.legR), ['DEF-thigh.R', 'DEF-shin.R', 'DEF-foot.R']);
});

/** What others read from a PNG written here: { width, height, channels, rows }. */
function picture(made) {
  const v = new DataView(made.buffer, made.byteOffset), width = v.getUint32(16), height = v.getUint32(20), channels = made[25] === 6 ? 4 : 3, line = width * channels, raw = inflateSync(made.subarray(41, 41 + v.getUint32(33))), rows = new Uint8Array(line * height);
  assert.equal(String.fromCharCode(...made.subarray(1, 4)), 'PNG');
  for (let y = 0; y < height; y += 1) for (let x = 0; x < line; x += 1) rows[y * line + x] = raw[y * (line + 1) + 1 + x] + (raw[y * (line + 1)] === 2 && y ? rows[(y - 1) * line + x] : 0);
  return { width, height, channels, rows };
}

/** The files of an archive written here: Map name → bytes. */
function unzip(box) {
  const z = new DataView(box.buffer, box.byteOffset, box.length), end = box.length - 22, got = new Map();
  assert.equal(z.getUint32(end, true), 0x06054b50);
  for (let i = 0, at = z.getUint32(end + 16, true); i < z.getUint16(end + 10, true); i += 1) {
    assert.equal(z.getUint32(at, true), 0x02014b50);
    const size = z.getUint32(at + 20, true), title = z.getUint16(at + 28, true), place = z.getUint32(at + 42, true), body = inflateRawSync(box.subarray(place + 30 + title, place + 30 + title + size));
    assert.equal(z.getUint32(at + 16, true), crc32(body));
    got.set(new TextDecoder().decode(box.subarray(at + 46, at + 46 + title)), body);
    at += 46 + title;
  }
  return got;
}

test('a picture and an archive written here are read by others', async () => {
  assert.equal(crc32(new TextEncoder().encode('123456789')), 0xcbf43926);
  const pixels = Uint8Array.from({ length: 2 * 2 * 4 }, (_, i) => i * 13);
  assert.deepEqual(picture(await png(pixels, 2, 2, 4)), { width: 2, height: 2, channels: 4, rows: pixels });
  const got = unzip(await zip([{ name: 'a.txt', body: 'раз' }, { name: 'папка/б.bin', body: Uint8Array.of(1, 2, 3) }]));
  assert.deepEqual([...got].map(([name, body]) => [name, body.toString('hex')]), [['a.txt', Buffer.from('раз').toString('hex')], ['папка/б.bin', '010203']]);
});

test('the maps of the folds lie as the pictures of the model do, even when it came without them', async () => {
  // one fold at v = 0.2 of the texture, by a face that takes the square 0.1…0.5 of it
  const from = 64, data = [new Float32Array(from * from * 4), new Float32Array(from * from * 4)], fold = Math.round(0.25 * (from - 9) + 4);
  for (let y = fold - 2; y <= fold + 2; y += 1) for (let x = 20; x < 44; x += 1) data[0][(y * from + x) * 4] = -1;
  const out = { data, side: new Int8Array(from * from), box: [0.1, 0.1, 0.5, 0.5], metric: 1, deep: 0.001, mirrored: false }, perf = { shapesOf: () => [], wrinkles: { ok: true, patched: [{ mesh: { name: 'Face' }, m: { name: 'Skin', map: null }, out }] } };
  for (const [file, where] of [['hero.glb', 0.2], ['hero.VRM', 0.2], ['hero.fbx', 0.8]]) {
    const [archive] = await foldFiles(perf, file, 'hero'), { width, height, channels, rows } = picture(unzip(new Uint8Array(await archive.arrayBuffer())).get('hero-folds-side.png'));
    let sum = 0, at = 0;
    for (let y = 0; y < height; y += 1) for (let x = 0; x < width; x += 1) { const deep = rows[(y * width + x) * channels + 1]; sum += deep; at += deep * (y + 0.5); }
    assert.ok(sum > 0, file); near(at / sum / height, where, 0.02);
  }
});

test('where two folds meet, each place keeps its own', () => {
  // a line across (place 0) and one that comes up to it from below (place 1), a pixel and a half apart
  const from = 128, data = [new Float32Array(from * from * 4), new Float32Array(from * from * 4)];
  for (let x = 30; x < 98; x += 1) for (const y of [79, 80, 81]) data[0][(y * from + x) * 4] = -1;
  for (let y = 40; y < 78; y += 1) for (const x of [63, 64, 65]) data[0][(y * from + x) * 4 + 1] = -1;
  const { size, masks: [map] } = paint({ data, side: new Int8Array(from * from), box: [0, 0, 1, 1], metric: 1, deep: 0.001 }, from, true), of = (x, y, z) => map[(Math.round((y - 3.5) / (from - 9) * size) * size + Math.round((x - 3.5) / (from - 9) * size)) * 4 + z];
  assert.ok(of(40, 80, 0) > 200 && of(64, 55, 1) > 200, 'both are there');
  assert.equal(of(40, 80, 1), 0);
  for (const x of [60, 64, 68]) assert.ok(of(x, 81, 1) < 40, `the line across shows with the other at ${x}: ${of(x, 81, 1)}`);
  assert.ok(of(64, 70, 0) < 40, 'the one from below shows with the line across');
});

test('the folds stay on the skin: a hat of the same mesh gets none, a still forehead does', () => {
  // a strip of squares going up; from the sixth on it stands out at a right angle: the brim. The third has a seam of the texture
  const at = [], tris = [], put = p => at.push(p) - 1;
  let row = [put([0, 0, 0]), put([1, 0, 0])];
  for (let k = 1; k <= 8; k += 1) {
    if (k === 3) row = row.map(i => put([...at[i]]));
    const next = [0, 1].map(x => put(k <= 5 ? [x, k, 0] : [x, 5, k - 5]));
    tris.push([row[0], row[1], next[1], k], [row[0], next[1], next[0], k]); row = next;
  }
  const rowsOf = stirs => [...new Set(skinOf(tris, i => at[i], stirs).map(t => t[3]))];
  assert.deepEqual(rowsOf(i => at[i][1] === 0), [1, 2, 3, 4, 5]);
  assert.deepEqual(rowsOf(() => false), []);
});

test('the rules of the folds for an engine are those of the stage', () => {
  const rules = rulesOf(name => (ARKIT.includes(name) ? [name] : [])), face = fromCode('1E+2E+12E'), at = n => (ARKIT.includes(n) ? face[n] || 0 : undefined), here = drive(at);
  assert.equal(rules.length, ZONES.length);
  assert.deepEqual(new Set(rules.map(r => `${r.map}${r.channel}`)).size, 8);
  const smooth = v => { const s = Math.min(1, Math.max(0, (v - 0.08) / 0.92)); return s * s * (3 - 2 * s); };
  rules.forEach((r, z) => ['left', 'right'].forEach((side, k) => near(smooth(r[side].reduce((s, { shape, k: gain }) => s + at(shape) * gain, 0)), here[z][k], 1e-3)));
  for (const word of ['face-folds/v1', 'SkinnedMeshRenderer']) assert.ok(FOLDS_CODE.includes(word), word);
  assert.ok(FOLDS_SHADER.includes('Blend DstColor SrcColor'));
});

test('a head turned aside does not wink before a live camera either', () => {
  const channels = ['eyeBlinkLeft', 'eyeBlinkRight', 'eyeSquintLeft', 'eyeSquintRight'], p = Array.from({ length: 40 }, (_, i) => (i % 7) / 10);
  const row = (s, lids, yaw) => ({ ok: 1, s, g: [...lids, .9, 0, 1, 0], p, h: [yaw, 0, 0] }), calm = row([.05, .05, .05, .05], [.3, .3], 0);
  const lids = (s, gaps, yaw) => { const { at } = readFace(row(s, gaps, yaw), calm, channels); return [at.eyeBlinkLeft, at.eyeBlinkRight]; };
  const [left, right] = lids([.5, .05, .05, .05], [.12, .3], 0);
  assert.ok(left > .4 && right === 0, `${left} ${right}`);
  for (const yaw of [-33, 33]) {
    assert.deepEqual(lids([.5, .05, .05, .05], [.12, .3], yaw), [0, 0]);
    const [a, b] = lids([.8, .7, .05, .05], [.05, .08], yaw);
    assert.ok(a > .6 && a === b, `${a} ${b}`);
  }
});
