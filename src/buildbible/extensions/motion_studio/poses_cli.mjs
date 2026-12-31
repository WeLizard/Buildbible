// A rigged character is put through a set of poses, and what the skin does in each is told (V-143): node poses_cli.mjs request.json
// The request: { model, out, tile: [wide, high] }. Written: report.json — the poses with their findings and what is wrong with the skeleton
// itself; poses.json — how every bone stands in each pose, so that a page may put the same model into it by any part of its strength;
// pictures.bin — each pose from half a turn and from the side, for take_sheet.py to colour.
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { T, open, round, say, working } from './bench_node.mjs';
import { drawn, picture, shape } from './raster.mjs';
import { Deform } from './ui/bench/deform.mjs';
import { Performer } from './ui/bench/performer.mjs';
import { createRigPose } from './ui/bench/rig-pose.mjs';

const SHARP = 2;
export const BAD = 2.6;                    // so many times over its limit the skin is torn. Rigs accepted in a finished game reach 2.57 when they sit: under that it is worth a look
const UP = new T.Vector3(0, 1, 0), TURNED = 35;
const UNEVEN = 0.15;                // left and right limbs of one body differ by less

/** The poses, each with what puts the figure into it; the answer false: this body has nothing to do it with. */
export function posesOf(perf, rig) {
  const at = i => perf.bones[i].getWorldPosition(new T.Vector3()), side = perf.front.clone().cross(UP).negate().normalize();
  const limb = id => rig.profile.chains.find(c => c.id === id && c.mode === 'ik'), pair = kind => ['L', 'R'].map(s => limb(kind + s)).filter(Boolean);
  const reach = c => c.limits.lengths[0] + c.limits.lengths[1], out = c => Math.sign(perf.restWorld[c.indices[0]].clone().sub(perf.restWorld[perf.rig.hips]).dot(side)) || 1;
  // the hand goes on along its forearm: left as it hung at rest, it would be broken at the wrist
  const along = c => { const i = c.indices[1]; return perf.bones[i].getWorldQuaternion(new T.Quaternion()).multiply(perf.restTurn[i].clone().invert()).multiply(perf.restTurn[c.bone]).toArray(); };
  const arms = way => () => {
    const list = perf.onFour ? [] : pair('arm');
    for (const c of list) { rig.move(c.id, at(c.indices[0]).addScaledVector(way(c).normalize(), reach(c) * 0.985).toArray()); rig.rotate(c.id, along(c)); }
    return list.length > 0;
  };
  const spin = (bones, axis, degrees) => { for (const i of bones) { const b = perf.bones[i], q = b.parent.getWorldQuaternion(new T.Quaternion()); b.quaternion.premultiply(q.clone().invert().multiply(new T.Quaternion().setFromAxisAngle(axis, degrees / bones.length * Math.PI / 180)).multiply(q)); b.updateMatrixWorld(true); } return bones.length > 0; };
  const torso = new Set(perf.rig.parts.find(p => p.id === 'torso')?.bones || []), spine = [];
  for (let i = perf.parentOf[perf.headChain[0]] ?? -1; i >= 0; i = perf.parentOf[i]) if (torso.has(i)) spine.unshift(i);
  const tail = perf.rig.parts.find(p => p.id === 'tail')?.bones || [];
  const preset = (...ids) => () => ids.filter(id => rig.profile.presets.some(p => p.id === id)).map(id => rig.preset(id)).length > 0;
  return [
    ['rest', 'Покой', () => true],
    ['arms-up', 'Руки вверх', arms(c => UP.clone().addScaledVector(side, out(c) * 0.18))],
    ['arms-forward', 'Руки вперёд', arms(() => perf.front.clone())],
    ['step', 'Шаг', preset('stepL')],
    ['squat', 'Присесть', preset('squat')],
    ['sit', 'Сесть', () => {
      const legs = pair('leg').filter(c => c.stands), hips = perf.rig.hips;
      if (perf.onFour || legs.length < 2 || !rig.profile.chains.some(c => c.id === 'hips')) return false;
      const [thigh, shin] = legs[0].limits.lengths, drop = perf.restWorld[legs[0].indices[0]].y - perf.restWorld[legs[0].bone].y - shin;
      rig.move('hips', at(hips).addScaledVector(UP, -drop).toArray());
      for (const c of legs) { rig.move(c.id, at(c.indices[0]).addScaledVector(perf.front, thigh).addScaledVector(UP, -shin * 0.99).toArray()); rig.rotate(c.id, perf.restTurn[c.bone].toArray()); }
      return true;
    }],
    ['twist', 'Поворот', () => spin(spine, UP, 45)],
    ['head', 'Голова вбок', () => spin(perf.headChain, UP, 60)],
    ['fists', 'Кулаки', preset('gripL', 'gripR')],
    ['tail', 'Хвост', () => spin(tail, UP, 70)],
  ];
}

/** Where on the surface a finding is: the middle of the worst pieces the blamed bone leads. */
function spot(deform, mark) {
  const worst = [];
  for (const s of deform.surfaces) for (let f = 0; f < s.m; f += 1) {
    if (s.owner[f] !== mark.i || s.thin[f]) continue;
    worst.push([mark.kind === 'squash' ? -s.s2[f] : mark.kind === 'fold' ? s.bent[f] : s.s1[f], s, f]);
  }
  worst.sort((a, b) => b[0] - a[0]);
  const list = worst.slice(0, Math.max(1, Math.ceil(worst.length * 0.05))), sum = new T.Vector3(), v = new T.Vector3();
  for (const [, s, f] of list) for (let k = 0; k < 3; k += 1) sum.add(v.fromArray(s.now, s.tri[f * 3 + k] * 3));
  return list.length ? sum.divideScalar(list.length * 3).toArray().map(x => round(x, 4)) : null;
}

/** What is wrong with the skeleton before anything moves. */
function skeletonOf(perf, rig) {
  const has = id => rig.profile.chains.some(c => c.id === id), wrong = [], limbs = rig.profile.chains.filter(c => c.mode === 'ik');
  if (!perf.skinned) wrong.push('Модель не привязана к костям: кости есть, кожа за ними не идёт');
  if (!has('head')) wrong.push('Не нашлась голова');
  for (const [id, words] of [['arm', 'руки'], ['leg', perf.onFour ? 'задние ноги' : 'ноги']]) {
    const [left, right] = ['L', 'R'].map(s => limbs.find(c => c.id === id + s));
    if (!left || !right) { wrong.push(`Не нашлись ${words}: ${!left && !right ? 'обе' : !left ? 'левая' : 'правая'}`); continue; }
    const [a, b] = [left, right].map(c => c.limits.lengths[0] + c.limits.lengths[1]);
    if (Math.abs(a - b) > UNEVEN * Math.max(a, b)) wrong.push(`${words[0].toUpperCase()}${words.slice(1)} разной длины: левая ${round(a / perf.height, 2)}, правая ${round(b / perf.height, 2)} роста`);
  }
  return { bones: perf.bones.length, kind: rig.profile.kind, on_four: perf.onFour, height: round(perf.height), wrong,
    layers: perf.rig.parts.filter(p => p.bones.length).map(p => ({ id: p.id, title: p.title, count: p.bones.length, bones: p.bones.map(i => perf.bones[i].name) })) };
}

/** Points of the skin no bone holds: they stay where they are when the figure goes. */
function loose(deform) {
  let n = 0, all = 0;
  for (const s of deform.surfaces) for (let i = 0; i < s.n; i += 1) { all += 1; let w = 0; for (let k = 0; k < 4; k += 1) w += s.weight.getComponent(i, k); if (w < 0.01) n += 1; }
  return { n, all };
}

/** A shoe that lies beside one leg and goes with the other: it is whole, so no pose tears it, and only the weights tell. A point counts when
 *  a limb holds the most of it while it lies by the same limb of the other side: between the two it is within a quarter of the way from there. */
export function crossed(perf, deform) {
  const wrong = [], v = new T.Vector3(), near = new T.Vector3(), line = new T.Line3(), ends = [new T.Vector3(), new T.Vector3()];
  for (const [id, words] of [['arm', 'рука'], ['leg', 'нога']]) {
    const [left, right] = ['L', 'R'].map(s => new Set(perf.rig.parts.filter(p => p.id === id + s || (id === 'arm' && p.id === `hand${s}`)).flatMap(p => p.bones)));
    if (!left.size || !right.size) continue;
    const got = [0, 0];
    for (const s of deform.surfaces) {
      const at = new Map(s.boneOf.map((b, k) => [b, new T.Vector3().setFromMatrixPosition(s.mesh.skeleton.boneInverses[k].clone().invert())]));
      const lines = [left, right].map(set => [...set].filter(i => at.has(i)).map(i => { const up = perf.bones.indexOf(perf.bones[i].parent); return [at.get(i), set.has(up) && at.get(up) || at.get(i)]; }));
      if (!lines[0].length || !lines[1].length) continue;
      const nearest = side => { let least = Infinity; for (const [a, b] of lines[side]) { line.set(a, b).closestPointToPoint(v, true, near); const d = near.distanceTo(v); if (d < least) { least = d; ends[side].copy(near); } } return ends[side]; };
      for (let i = 0; i < s.n; i += 1) {
        const held = [0, 0];
        for (let k = 0; k < 4; k += 1) { const bone = s.boneOf[s.skin.getComponent(i, k)], w = s.weight.getComponent(i, k); if (left.has(bone)) held[0] += w; else if (right.has(bone)) held[1] += w; }
        const by = held[0] > held[1] ? 0 : 1;
        if (held[by] < 0.4) continue;
        v.fromArray(s.base, i * 3);
        const own = nearest(by), other = nearest(1 - by), way = own.clone().sub(other);
        if (way.lengthSq() > 0 && v.sub(other).dot(way) < 0.25 * way.lengthSq()) got[by] += 1;
      }
    }
    const all = deform.surfaces.reduce((sum, s) => sum + s.n, 0);
    got.forEach((n, by) => { if (n > Math.max(12, all * 0.0005)) wrong.push(`${by ? 'Правая' : 'Левая'} ${words} тянет за собой кожу ${by ? 'левой' : 'правой'}: точек ${n}`); });
  }
  return wrong;
}

/** Where a picture is taken from: turned from the front by so many degrees. */
export function viewAt(perf, degrees) {
  const from = perf.front.clone().applyAxisAngle(UP, degrees * Math.PI / 180);
  return { way: from.clone().negate(), right: from.clone().cross(UP).negate() };
}
/** The surface as it stands now, for a picture taken later. */
export const keep = look => { shape(T, look); return look.meshes.map(m => [m.at.slice(), m.normal.slice()]); };

/** Pictures of these shots from every view, all at one scale and each in the middle of its own. */
export function album(look, shots, views, tile, told = () => {}) {
  const [wide, high] = tile.map(x => x * SHARP), box = shots.map(meshes => views.map(v => { const r = [Infinity, -Infinity, Infinity, -Infinity]; for (const [a] of meshes) for (let i = 0; i < a.length; i += 3) { const x = a[i] * v.right.x + a[i + 2] * v.right.z, y = a[i + 1]; r[0] = Math.min(r[0], x); r[1] = Math.max(r[1], x); r[2] = Math.min(r[2], y); r[3] = Math.max(r[3], y); } return r; }));
  const half = 1.04 * Math.max(...box.flat().map(([a, b, c, d]) => Math.max((d - c) / 2, (b - a) / 2 * high / wide))), pictures = [];
  shots.forEach((meshes, n) => {
    look.meshes.forEach((m, i) => { m.at.set(meshes[i][0]); m.normal.set(meshes[i][1]); });
    told(n / shots.length);
    views.forEach((v, k) => { const [a, b, c, d] = box[n][k]; pictures.push(picture(look, { up: UP, ...v, middle: v.right.clone().multiplyScalar((a + b) / 2).setY((c + d) / 2), half }, wide, high)); });
  });
  return { wide, high, sharp: SHARP, materials: look.materials, pictures };
}
/** The pictures for take_sheet.py to colour, with where each of them stands in the sheet. */
export function writeAlbum(out, { pictures, ...how }, more) {
  writeFileSync(join(out, 'pictures.bin'), Buffer.concat(pictures.map(a => Buffer.from(a.buffer))));
  writeFileSync(join(out, 'sheet.json'), JSON.stringify({ ...how, ...more }));
}

export async function proof(file, tile) {
  const perf = new Performer(T, file.root), rig = createRigPose(T, perf), deform = new Deform(T, perf), skeleton = skeletonOf(perf, rig);
  const free = loose(deform), look = drawn([perf.root]), shots = [], poses = [];
  if (free.n > free.all * 0.001) skeleton.wrong.push(`Без костей осталось ${free.n} точек кожи из ${free.all}`);
  skeleton.wrong.push(...crossed(perf, deform));
  const views = [viewAt(perf, TURNED), viewAt(perf, 90)];
  const list = posesOf(perf, rig), rest = perf.bones.map(b => [b.position.clone(), b.quaternion.clone()]);
  for (const [n, [id, title, put]] of list.entries()) {
    say(round(0.1 + 0.6 * n / list.length, 2), `Поза: ${title.toLowerCase()}`);
    rig.preset('rest');
    if (put() === false) continue;
    perf.settle(); perf.root.updateMatrixWorld(true);
    const marks = id === 'rest' ? [] : await deform.scan(() => {}, 0, 1, async () => true);
    const found = marks.map(m => ({ text: m.text, part: m.part, bone: perf.bones[m.i].name, kind: m.kind, value: round(m.value, 2), over: round(m.over, 2), at: spot(deform, m) }));
    shots.push(keep(look));
    const moved = {};
    perf.bones.forEach((b, i) => {
      const [p, q] = rest[i], go = b.position.distanceTo(p) > 1e-6, turn = b.quaternion.angleTo(q) > 1e-4;
      if (go || turn) moved[b.name] = { ...(go ? { p: b.position.toArray().map(x => round(x, 5)) } : {}), ...(turn ? { q: b.quaternion.toArray().map(x => round(x, 5)) } : {}) };
    });
    poses.push({ id, title, state: found.some(m => m.over >= BAD) ? 'bad' : found.length ? 'warn' : 'ok', marks: found, moved });
  }
  return { report: { skeleton, poses: poses.map(({ moved, ...p }) => p), state: skeleton.wrong.length || poses.some(p => p.state === 'bad') ? 'bad' : poses.some(p => p.state === 'warn') ? 'warn' : 'ok' },
    moves: Object.fromEntries(poses.map(p => [p.id, p.moved])), pictures: album(look, shots, views, tile, part => say(round(0.7 + 0.2 * part, 2), 'Снимаю позы')), sheet: { rows: views.length, poses: poses.map(p => p.id) } };
}

if (process.argv[1]?.endsWith('poses_cli.mjs')) working(async () => {
  const ask = JSON.parse(readFileSync(process.argv[2], 'utf8'));
  say(0.05, 'Открываю персонажа');
  const file = await open(ask.model), { report, moves, sheet, pictures } = await proof(file, ask.tile);
  writeAlbum(ask.out, pictures, sheet);
  writeFileSync(join(ask.out, 'poses.json'), JSON.stringify(moves));
  writeFileSync(join(ask.out, 'report.json'), JSON.stringify(report));
});
