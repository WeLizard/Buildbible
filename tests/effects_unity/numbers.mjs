// The player for Unity counts particles by itself. Here its numbers are laid against those of the very same code that draws in the Studio:
// every layer of particles of both shelves of recipes and layers made up by chance out of all the nodes of the format.
//   node tests/effects_unity/numbers.mjs [folder for the built checker]
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { Cloud } from '../../src/buildbible/extensions/effects/ui/cloud.mjs';
import { layersFrom, readEffect } from '../../src/buildbible/extensions/effects/ui/effect.mjs';
import { seenAt } from '../../src/buildbible/extensions/effects/ui/drawing.mjs';
import { chain, compileFlow, spec } from '../../src/buildbible/extensions/effects/ui/flow.mjs';
import { FORMAT } from '../../src/buildbible/extensions/effects/ui/format.mjs';
import { carriedAt, wayOf, wholeAt } from '../../src/buildbible/extensions/effects/ui/keys.mjs';
import { looped } from '../../src/buildbible/extensions/effects/ui/loop.mjs';
import { motionOf } from '../../src/buildbible/extensions/effects/ui/motion.mjs';
import { swayAt } from '../../src/buildbible/extensions/effects/ui/particles.mjs';
import { shellBody } from '../../src/buildbible/extensions/effects/ui/shapes.mjs';
import { blockOf } from '../../src/buildbible/extensions/effects/ui/volume.mjs';
import * as THREE from '../../src/buildbible/web/vendor/three/three.module.js';

const HERE = dirname(fileURLToPath(import.meta.url)), ROOT = join(HERE, '../..'), SIZE = 32;   // numbers of a particle
const json = path => JSON.parse(readFileSync(join(ROOT, path), 'utf8'));

// ---- the cases ----

let dice = 12345;
const chance = () => { dice = (Math.imul(dice, 1103515245) + 12345) >>> 0; return (dice >>> 8) / 16777216; }, pick = list => list[Math.floor(chance() * list.length)], within = ([a, b]) => a + (b - a) * chance();
const colour = () => '#' + Math.floor(chance() * 16777216).toString(16).padStart(6, '0');
const valueOf = (range, near) => (Array.isArray(range) ? (near ? range[2] + (within(range) - range[2]) * 0.3 : within(range)) : range.of ? pick(range.of) : range.layer ? '' : colour());
const paramsOf = (type, near = true) => Object.fromEntries(Object.entries(spec.params[type]).map(([key, range]) => { const v = valueOf(range, near); return [key, ['columns', 'rows', 'count', 'forks'].includes(key) && type !== 'shape' ? Math.max(range[0], Math.round(v)) : v]; }));
const QUIET = ['born'];
function layer(id, steps, more = {}) {
  const solid = chance() < 0.4, one = key => { const [a, b, , usual] = FORMAT.numbers[key]; return usual + (a + (b - a) * chance() - usual) * 0.3; };
  return {
    id, name: id, renderMode: solid ? 'mesh3d' : 'burst3d', ...(solid ? { meshShape: pick(FORMAT.choices.meshShape) } : { burstShape: pick(FORMAT.choices.burstShape) }), blend: pick(['normal', 'additive']), trailPath: pick(FORMAT.choices.trailPath), easing: pick(FORMAT.choices.easing), tint: colour(),
    start: 0.1 * chance(), end: 2, particleCount: Math.ceil(chance() * 40), seed: Math.floor(chance() * 100000), spin: Math.round(one('spin')), particleSpread: Math.round(chance() * 180), ...Object.fromEntries(['xStart', 'xEnd', 'yStart', 'yEnd', 'scaleStart', 'scaleEnd', 'rotationStart', 'opacityStart', 'opacityEnd', 'fadeIn', 'fadeOut', 'tiltX', 'tiltY', 'particleLife', 'emissionDuration', 'emitterRadius', 'particleSpeed', 'gravity', 'drag', 'particleSize', 'sizeEnd', 'strength', 'trailCurve'].map(key => [key, one(key)])),
    flow: chain(steps), ...more,
  };
}
const effect = (name, layers, more = {}) => ({ schema: 'buildbible.vfx/1.6', name, duration: 2, layers, ...more });
/** Keys at a few seconds, each telling some of the channels. */
const keysOf = (many = 2 + Math.floor(chance() * 4)) => Array.from({ length: many }, (_, i) => {
  const all = Object.entries(FORMAT.keys.layer), told = all.filter(() => chance() < 0.45); if (!told.length) told.push(pick(all));
  return { at: Math.round((i + chance() * 0.8) * 2000 / many) / 1000, ease: pick(FORMAT.keys.eases), ...Object.fromEntries(told.map(([name, r]) => { const v = r[3] + (r[0] + (r[1] - r[0]) * chance() - r[3]) * 0.3; return [name, Math.max(r[4], Math.min(r[5], v))]; })) };
});
const LAMP = () => ['lamp', paramsOf('lamp'), led()];
const led = () => (chance() < 0.5 ? pick(['one', 'life', 'random']) : [pick(spec.signals), null, pick(['life', 'random', 'one'])].map((v, i, all) => (i === 1 ? paramsOf(all[0]) : v)));
function cases() {
  const out = [];
  for (const path of ['catalog/effects.json', 'catalog/effects/recipes.json']) for (const r of json(path).recipes) out.push({ name: r.id, effect: r.effect });
  for (const [type, fields] of Object.entries(spec.params)) {   // every node alone, in every form it has
    if (spec.signals.includes(type) || QUIET.includes(type)) continue;
    const kind = Object.entries(fields).find(([, range]) => range.of), all = Object.entries(fields).filter(([, range]) => range.of).length > 1;
    for (const word of kind ? kind[1].of : ['']) for (let i = 0; i < (all ? 3 : 1); i += 1) out.push({ name: `${type} ${word}`, effect: effect(type, [layer('a', [[type, { ...paramsOf(type), ...(kind ? { [kind[0]]: word } : {}) }, led()]])]) });
  }
  for (const type of spec.signals) out.push({ name: type, effect: effect(type, [layer('a', [['floor', { level: -0.5 }], ['size', paramsOf('size'), [type, paramsOf(type), pick(['life', 'random'])]]])]) });
  for (const when of spec.params.born.when.of) out.push({ name: `born ${when}`, effect: effect(when, [layer('a', [['gravity', { g: 6 }], ['floor', { level: -0.5 }]]), layer('b', [['born', { layer: 'a', when, carry: 0.5 }], ['curl', {}]], { particleCount: 50 }), layer('c', [['born', { layer: 'b', when: 'along', carry: 0.2 }]], { particleCount: 70 })]) });
  const child = (when, more) => layer('b', [['born', { layer: 'a', when, carry: 0.5 }], ['gravity', { g: 2 }]], { particleCount: 50, ...more });
  for (let i = 0; i < 24; i += 1) {   // the whole cloud goes by its keys, or only its source does
    const behind = i % 2 ? { behind: true, ...(i % 4 === 1 ? { hold: chance() } : {}) } : {}, path = i % 3 ? [['gravity', { g: 3 }], ['curl', {}]] : [];
    out.push({ name: `keys ${i}`, effect: effect(`keys${i}`, [layer('a', [...path, LAMP()], { keys: keysOf(), ...behind, renderMode: pick(['burst3d', 'mesh3d']), meshShape: 'shard', burstShape: 'glow' }), child(pick(spec.params.born.when.of))], { keys: keysOf(), unity: { pivot: { x: 0.4, y: -0.3 } } }) });
  }
  for (let i = 0; i < 8; i += 1) out.push({ name: `swell ${i}`, effect: effect(`swell${i}`, [layer('a', [['turbulence', {}]], { swell: { by: 1 + chance() * 20, x: chance(), y: -chance() }, blow: i % 2 ? chance() * 8 : 0, ...(i % 3 ? {} : { keys: keysOf() }) }), child('along', { swell: { by: 3, x: 0.2, y: 0.1 }, blow: 3 })]) });
  const steady = { start: 0, end: 2, emissionDuration: 1.9, particleLife: 0.6, fadeIn: 0.2, fadeOut: 0.2 };
  for (const [name, layers] of [
    ['goes on', () => [layer('a', [['turbulence', {}], ['curl', {}]], steady), child('death', { ...steady, emissionDuration: 0.2 })]], ['ends late', () => [layer('a', [['waves', { count: 3, pause: 0.4 }]], { ...steady, emissionDuration: 0.3, particleLife: 1.5 })]],
    ['stands', () => [layer('a', [], { ...steady, particleCount: 1, emissionDuration: 0, particleLife: 2, particleSpeed: 0, gravity: 0, blend: 'normal' })]], ['stands in light', () => [layer('a', [['glow', {}], LAMP()], { ...steady, particleCount: 1, emissionDuration: 0, particleLife: 2, particleSpeed: 0, gravity: 0, blend: 'additive' })]],
    ['stands by frames', () => [layer('a', [['frames', { rate: 8 }]], { ...steady, particleCount: 2, emissionDuration: 0, particleLife: 2, particleSpeed: 0, gravity: 0 })]], ['is led', () => [layer('a', [['curl', {}]], { ...steady, keys: keysOf(), behind: true }), layer('c', [['gravity', { g: 4 }]], { start: 0.5, end: 1.2 })]],
  ]) out.push({ name: `round: ${name}`, effect: effect(name, layers(), { loop: true }) });
  for (const [name, path, more] of [['a crowd', [['curl', {}], ['size', {}, 'life']], { particleCount: 9000 }], ['a crowd in light', [['gravity', {}]], { particleCount: 30000, blend: 'additive' }], ['a crowd that goes on', [['wind', {}]], { ...steady, particleCount: 4000 }]]) out.push({ name, effect: effect(name, [layer('a', path, { renderMode: 'burst3d', burstShape: 'glow', blend: 'normal', ...more })], { loop: name.endsWith('on') }) });
  for (const to of spec.params.bolt.to.of) out.push({ name: `lamp of a lightning to ${to}`, effect: effect(to, [layer('a', [['bolt', { ...paramsOf('bolt'), to }], ['tinge', paramsOf('tinge')], LAMP()], { renderMode: 'burst3d', burstShape: 'glow' })]) });
  const types = Object.keys(spec.params).filter(t => !spec.signals.includes(t) && !QUIET.includes(t));
  for (let i = 0; i < 80; i += 1) out.push({ name: `chance ${i}`, effect: effect(`chance${i}`, [layer('a', Array.from({ length: 2 + Math.floor(chance() * 7) }, () => { const type = pick(types); return [type, paramsOf(type), led()]; }).slice(0, 11))]) });
  return out.map(({ name, effect: e }) => {
    const whole = readEffect(e), turn = new THREE.Quaternion().setFromEuler(new THREE.Euler((chance() - 0.5) * 1.2, (chance() - 0.5) * 2, (chance() - 0.5) * 0.3)), facing = chance() < 0.5 ? [0, 0, 0, 1] : turn.toArray();
    return { name, effect: whole, facing, times: [0.07, 0.31, 0.52, 0.86, 0.4, 1.33].map(k => k * whole.duration / 1.6) };   // once back as well
  });
}

/** Files that are broken each in its own way: neither the Studio nor the player may take them. */
function broken() {
  const whole = () => effect('broken', [layer('a', [['gravity', {}], ['size', {}, ['wave', {}, 'life']], ['tones', {}]], { renderMode: 'burst3d', burstShape: 'glow' }), layer('b', [['born', { layer: 'a' }]])]), [A, B] = [0, 1];
  const ways = {
    'a signal that leads itself': e => { const n = e.layers[A].flow.nodes.find(o => o.type === 'wave'); n.drive = n.id; },
    'nodes in a circle': e => { const { nodes } = e.layers[A].flow; nodes[0].from = nodes.at(-1).id; },
    'an empty port': e => { e.layers[A].flow.nodes[0].from = 'nowhere'; },
    'particles for a number': e => { e.layers[A].flow.nodes.find(o => o.type === 'size').drive = 'source'; },
    'no way out': e => { e.layers[A].flow.output = 'life'; },
    'too many nodes': e => { e.layers[A].flow = chain(Array.from({ length: 65 }, () => ['size', {}])); },
    'two nodes of one name': e => { const { nodes } = e.layers[A].flow; nodes.push({ ...nodes[0] }); },
    'an unknown node': e => { e.layers[A].flow.nodes[0].type = 'gravitas'; },
    'a number out of its limits': e => { e.layers[A].flow.nodes[0].params.g = 1e9; },
    'a word for a number': e => { e.layers[A].flow.nodes[0].params.g = 'much'; },
    'a number is missing': e => { delete e.layers[A].flow.nodes[0].params.g; },
    'an unknown word': e => { e.layers[B].flow.nodes[0].params.when = 'never'; },
    'layers born in a circle': e => { e.layers[A].flow = chain([['born', { layer: 'b' }]]); },
    'born of a layer that is gone': e => { e.layers[B].flow.nodes[0].params.layer = 'c'; },
    'born of itself': e => { e.layers[B].flow.nodes[0].params.layer = 'b'; },
    'a life without end': e => { e.layers[A].particleLife = 1e12; },
    'no life at all': e => { e.layers[A].particleLife = 0; },
    'too many particles': e => { e.layers[A].particleCount = 200001; },
    'a crowd with tails': e => { e.layers[A].particleCount = 2001; e.layers[A].flow = chain([['tail', {}]]); },
    'half a particle': e => { e.layers[A].particleCount = 1.5; },
    'too many particles together': e => { for (let i = 0; i < 5; i += 1) e.layers.push(layer(`m${i}`, [], { particleCount: 200000 })); },
    'the end before the beginning': e => { e.layers[A].start = 1.5; e.layers[A].end = 1; },
    'longer than the effect': e => { e.layers[A].end = 9; },
    'an unknown form': e => { e.layers[A].burstShape = 'cube'; },
    'a colour by a word': e => { e.layers[A].tint = 'red'; },
    'an effect of an hour': e => { e.duration = 3600; },
  };
  Object.assign(ways, {
    'two keys at one second': e => { e.layers[A].keys = [{ at: 1, x: 1 }, { at: 1, x: 2 }]; },
    'a key that tells nothing': e => { e.keys = [{ at: 1 }]; },
    'a key of an unknown channel': e => { e.keys = [{ at: 1, fog: 1 }]; },
    'a key beyond its limits': e => { e.layers[A].keys = [{ at: 1, seen: 3 }]; },
    'an unknown ease': e => { e.layers[A].keys = [{ at: 1, x: 1, ease: 'jumpy' }]; },
    'a cloud of no size': e => { e.layers[A].swell = { by: 0, x: 0, y: 0 }; },
    'a storm': e => { e.layers[A].blow = 4000; },
  });
  return [['', () => {}], ...Object.entries(ways)].map(([name, how]) => { const e = whole(); how(e); return { name, effect: e }; });
}
function refusals(folder, wrong) {
  const all = broken(), input = join(folder, 'broken.json'); writeFileSync(input, JSON.stringify(all.map(c => JSON.stringify(c.effect))));
  const taken = JSON.parse(run([program(folder), '--refuse', input]));
  all.forEach(({ name, effect: e }, i) => { let here = true; try { readEffect(e); } catch { here = false; } if (here !== !name || !!taken[i] !== !name) wrong.set(name || 'a whole file', `the Studio ${here ? 'takes' : 'refuses'} it, the player ${taken[i] ? 'takes' : 'refuses'} it`); });
  return { broken: all.length - 1 };
}

// ---- the Studio ----

function studio({ effect: e, facing, times }, tell) {
  const all = looped(e), layers = all.filter(l => l.renderMode === 'burst3d' || l.renderMode === 'mesh3d'), find = id => all.find(l => l.id === id) || null, q = new THREE.Quaternion(...facing), clouds = layers.map(l => new Cloud(THREE, l));
  for (const t of times) { const to = carriedAt(e, t); tell(null, t, [to.x, to.y, to.z, to.turn, to.wide, to.tall, to.deep, wholeAt(e, t).seen]); layers.forEach((l, i) => {
    const seen = seenAt(l, t), scale = l.scaleStart + (l.scaleEnd - l.scaleStart) * wayOf(l, t), cloud = clouds[i], sway = swayAt(l, t) || { x: 0, y: 0, z: 0, turn: 0, wide: 1, tall: 1, deep: 1 };
    cloud.put(l, t, { seen, scale, aspect: 1, map: null, blending: l.blend === 'additive' ? THREE.AdditiveBlending : THREE.NormalBlending, order: 0, facing: q, find });
    const at = name => cloud.each[name]?.array, lines = [cloud.tail, cloud.bolt, cloud.web].filter(Boolean).map(({ geometry: g }) => ({ faces: Array.from(g.index.array.subarray(0, g.drawRange.count)), points: ['position', 'tone', 'across', 'heat'].map(name => g.getAttribute(name)) }));
    const lamp = cloud.lamp(l, t, find, seen), carried = [sway.x, sway.y, sway.z, sway.turn, sway.wide, sway.tall, sway.deep, Number(Boolean(lamp)), ...(lamp ? [lamp.x, lamp.y, lamp.z, lamp.power, lamp.reach, ...lamp.colour] : Array(8).fill(0))];
    tell(l, t, cloud, { alive: cloud.alive, carried, at, lines, paints: compileFlow(l.flow || { version: 1, nodes: [], output: 'source' }).paint.length });
  }); }
  for (const c of clouds) for (const one of [...c.materials, ...c.own]) one.dispose();
}

// ---- both together ----

const UP = { 1: 'to the viewer by an angle', 2: 'to the viewer along a way' };
/** The turn of a particle in the Studio out of what the video card is told: an angle or a way is turned to the viewer there. */
function turnOf(kind, q, facing) {
  const own = new THREE.Quaternion(...q); if (!kind) return own;
  const view = new THREE.Quaternion(...facing), right = new THREE.Vector3(1, 0, 0).applyQuaternion(view), up = new THREE.Vector3(0, 1, 0).applyQuaternion(view), way = new THREE.Vector3(...q);
  const angle = kind === 1 ? q[3] : Math.atan2(way.dot(up), way.dot(right)) - Math.PI / 2 + q[3];
  return view.multiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), angle));
}
const run = args => { const r = spawnSync('dotnet', args, { encoding: 'utf8', env: { ...process.env, DOTNET_NOLOGO: '1', DOTNET_CLI_TELEMETRY_OPTOUT: '1' } }); if (r.status !== 0) throw new Error(`dotnet ${args[0]}: ${r.error?.message || r.stdout + r.stderr}`); return r.stdout; };
const program = folder => join(folder, 'bin/numbers/release/numbers.dll');
const PACKAGE = join(ROOT, 'src/buildbible/extensions/effects/unity/com.buildbible.effects');
export function compare(folder) {
  run(['build', join(HERE, 'numbers.csproj'), '-c', 'Release', '-v', 'q', '--artifacts-path', folder]);
  const all = cases(), input = join(folder, 'cases.json'), output = join(folder, 'numbers.bin');
  writeFileSync(input, JSON.stringify(all.map(c => ({ effect: JSON.stringify(c.effect), times: c.times, facing: c.facing })))); run([program(folder), input, output]);
  const bytes = readFileSync(output), view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length); let at = 0, particles = 0, points = 0, moments = 0, lamps = 0, carried = 0; const wrong = new Map(), int = () => { at += 4; return view.getInt32(at - 4, true); }, real = () => { at += 4; return view.getFloat32(at - 4, true); };
  for (const c of all) studio(c, (l, t, cloud, was) => {
    const say = words => { const key = `${c.name} / ${l?.of ? 'the round before of ' : ''}${l?.name || 'the whole'}`; if (!wrong.has(key)) wrong.set(key, `${words} (t=${t.toFixed(3)})`); }, near = (name, a, b, k, room = 1) => { if (!(Math.abs(a - b) <= 2e-4 * Math.max(room, Math.abs(b)))) say(`${name} of ${k}: ${a} instead of ${b}`); };
    if (!l) { cloud.forEach((v, k) => near('carried', real(), v, k)); return; }
    was.carried.forEach((v, k) => near(k < 7 ? 'sway' : 'lamp', k === 7 ? int() : real(), v, k < 7 ? k : k - 8));
    lamps += was.carried[7]; carried += Number(was.carried.slice(0, 3).some(Boolean));
    const alive = int(), lift = real(), rows = Array.from({ length: alive }, () => Array.from({ length: SIZE }, real)); moments += 1; particles += alive;
    if (alive !== was.alive) say(`${alive} live instead of ${was.alive}`);
    else for (let k = 0; k < alive; k += 1) {
      const r = rows[k], up = new THREE.Vector3(0, 1, 0).applyQuaternion(new THREE.Quaternion(...c.facing)).multiplyScalar(lift * r[10]).toArray();
      for (let j = 0; j < 3; j += 1) { near('place', r[j] + up[j], was.at('iPlace')[k * 3 + j], k); near('size', r[8 + j], was.at('iSize')[k * 3 + j], k); }
      for (let j = 0; j < 4; j += 1) { near('colour', r[12 + j], was.at('iTint')[k * 4 + j], k); near('life', r[16 + j], was.at('iLife')[k * 4 + j], k); }
      for (let j = 0; j < Math.min(12, was.paints); j += 1) near('paint', r[20 + j], was.at(`iMore${j >> 2}`)[k * 4 + (j & 3)], k);
      const a = turnOf(r[3], r.slice(4, 8), c.facing), b = new THREE.Quaternion().fromArray(was.at('iTurn'), k * 4); if (1 - Math.abs(a.dot(b)) > 1e-5) say(`turned ${UP[r[3]] || 'by itself'} to ${a.toArray().map(v => v.toFixed(3))} instead of ${b.toArray().map(v => v.toFixed(3))}`);
    }
    for (const line of was.lines) {
      const count = int(), faces = int(), mine = Array.from({ length: count }, () => Array.from({ length: 9 }, real)), net = Array.from({ length: faces }, int); points += count;
      if (faces !== line.faces.length) { say(`${faces} corners of lines instead of ${line.faces.length}`); continue; }
      if (net.some((v, i) => v !== line.faces[i])) say('lines are joined otherwise');
      mine.forEach((p, k) => { let j = 0; for (const a of line.points) for (let i = 0; i < a.itemSize; i += 1) { near('a line', p[j], a.array[k * a.itemSize + i], k); j += 1; } });
    }
  });
  if (at !== bytes.length) wrong.set('all', 'the checker has written more than was asked for');
  return { cases: all.length, moments, particles, points, lamps, carried, ...JSON.parse(run([program(folder), '--programs', input, PACKAGE])), ...forms(folder, wrong), ...refusals(folder, wrong), wrong };
}

/** Spots that go over from one frame to the next, as grey pictures of 64 by 64. */
const spots = Array.from({ length: 5 }, (_, i) => Float32Array.from({ length: 4096 }, (_, p) => { const x = p % 64, y = p >> 6; return Math.fround(0.8 * Math.exp(-((x - 18 - i * 6) ** 2 + (y - 40 + i * 4) ** 2) / 60) + 0.6 * Math.exp(-((x - 44) ** 2 + (y - 20 - i * 3) ** 2) / 30)); }));
/** The canvas a page would read the frames from. */
const canvas = { getContext: () => ({ drawImage() {}, getImageData: (x, y, w, h) => { const data = new Float64Array(w * h * 4); spots.forEach((one, i) => one.forEach((v, p) => { const q = (((i / 3 | 0) * 64 + (p >> 6)) * w + (i % 3) * 64 + p % 64) * 4; data[q] = data[q + 1] = data[q + 2] = (v - 0.3) / 0.7 * 255; data[q + 3] = 255; })); return { data }; } }) };
function forms(folder, wrong) {
  const input = join(folder, 'frames.bin'), output = join(folder, 'forms.bin'); writeFileSync(input, Buffer.concat(spots.map(one => Buffer.from(one.buffer)))); run([program(folder), '--forms', input, output]);
  const bytes = readFileSync(output), mine = new Float32Array(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length)); let at = 0;
  const near = (name, list, room) => { let most = 0; for (let i = 0; i < list.length; i += 1) most = Math.max(most, Math.abs(mine[at + i] - list[i]) || (mine[at + i] === list[i] ? 0 : Infinity)); if (!(most <= room)) wrong.set(name, `differs by ${most}`); at += list.length; };
  for (const name of ['tube', 'funnel', 'dome', 'globe', 'ground', 'crescent', 'helix', 'surge', 'hoop']) for (const net of [[64, 20], [96, 56]]) { const g = shellBody(THREE, name, ...net); for (const key of ['position', 'normal', 'uv']) near(`${name} ${net} ${key}`, g.getAttribute(key).array, key === 'normal' ? 2e-3 : 1e-5); near(`${name} ${net} faces`, g.index.array, 0); }
  near('noise', Float32Array.from(blockOf(THREE).image.data, THREE.DataUtils.fromHalfFloat), 6e-4);
  globalThis.document = { createElement: () => canvas }; near('motion', Float32Array.from(motionOf(THREE, null, { columns: 3, rows: 2, count: 5 }).image.data, THREE.DataUtils.fromHalfFloat), 2e-3); delete globalThis.document;
  return { forms: mine.length };
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const own = !process.argv[2], folder = process.argv[2] || mkdtempSync(join(tmpdir(), 'effects-numbers-'));
  try {
    const { wrong, ...said } = compare(folder); console.log(JSON.stringify(said));
    for (const [name, words] of wrong) console.log(`${name}: ${words}`);
    if (wrong.size) process.exitCode = 1;
  } finally { if (own) rmSync(folder, { recursive: true, force: true }); }
}
