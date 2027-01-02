// The show of a character is staged (V-143): node show_cli.mjs request.json
// The request: { model, out }. All a person judges a character by goes one after another into one movement: it is turned round, put into poses,
// walks and runs, makes faces and the sounds of speech, takes a thing into its hand. Every character goes through the same at the same pace, so
// two takes of it may be watched side by side. Written: show.glb — the character with this movement and the thing it takes — and plan.json: what
// is seen when, where the skin suffers on the way, which moments go to the sheet of pictures, and how the camera looks at it, for the filming
// (workbench/character.py, workbench/motion_film.py).
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { T, open, round, say, toBytes, working } from './bench_node.mjs';
import { lookedOver, skinMarks } from './moves_cli.mjs';
import { inPlace } from './ui/bench/borrow.mjs';
import { posesOf } from './poses_cli.mjs';
import { usualSprings } from './ui/bench/alive.mjs';
import { Deform } from './ui/bench/deform.mjs';
import { FEELINGS, VISEMES } from './ui/bench/facelang.mjs';
import { lookedAt, roomIn, wayOf } from './ui/bench/film-camera.mjs';
import { filmRecipe } from './ui/bench/film-dialog.mjs';
import { timeline } from './ui/bench/film-time.mjs';
import { atRest } from './ui/bench/girth.mjs';
import { putClip, readGlb, writeGlb } from './ui/bench/glb.mjs';
import { closeHand, holdThing } from './ui/bench/hold.mjs';
import { soft } from './ui/bench/overlay.mjs';
import { Performer } from './ui/bench/performer.mjs';
import { createRigPose } from './ui/bench/rig-pose.mjs';
import { clipWords, frozenParts, inspect, lay, lengthOf } from './ui/bench/take.mjs';

export const CLIP = 'Смотр', RATE = 30;
const UP = new T.Vector3(0, 1, 0);
const TURN = 5, STARTS = 0.5;                  // seconds of the turn round, and how long it gathers speed
const GO = 0.28, STAND = 0.34, SURE = 0.1;     // seconds: a pose comes and stands; its picture is taken when it surely does
const WALK = 3, RUN = 2.5, RESTS = 0.6;        // seconds; so long a movement that does not go round stands at its end
const COMES = 0.25, STAYS = 0.45, SAYS = 0.3;  // seconds: a face comes, stays; a sound lasts
const FACES = ['smile', 'joy', 'surprise', 'anger', 'sadness'], SAID = ['PP', 'aa', 'PP', 'aa', 'I', 'U', 'E', 'O'];
const SAMPLES = 8;                             // moments of a second the skin is looked at
const TAKES = 3.6, REACH = [0.3, 1.1], SETS = [1.1, 1.4], CLOSES = [1.4, 1.7], LIFTS = [1.8, 2.6];   // the taking of a thing: when the hand goes there, comes to it, closes and lifts
const SHAPES = { portrait: 9 / 16, square: 1 }, CLOSER = 1.6, SEEN = 700;   // width of the picture by its height; so many times closer does the camera come at most; so many points of a mesh are looked at
const NEAR = 0.03;                             // shares of the height: a hand that stays farther from the thing has not reached it
const CUP = [0.2, 1.9], TABLE = [0.075, 0.012, 0.028];   // the thing in widths of the palm: radius (short fingers do not go round a thicker one), height; its stand in heights: the board, how thick, the leg
const MOTIONS = { idle: /^(покой|стоит)$|idle|stand/i, walk: /^шаг$|walk|ход/i, run: /^(бег|рысь)$|run|jog|trot|sprint/i };

/** What happens between two moments: 0 before, 1 after, softly in between. */
const during = (t, [a, b]) => soft((t - a) / (b - a));
const blink = t => { const x = t % 2.9 - 2.4; return x < 0 || x > 0.3 ? 0 : x < 0.1 ? x / 0.1 : x < 0.14 ? 1 : 1 - (x - 0.14) / 0.16; };
/** Part of a whole turn done at this share of the time: even, but for the start and the end. */
export function turnedAt(t, long = TURN, starts = STARTS) {
  const top = 1 / (long - starts), x = Math.min(long, Math.max(0, t));
  return x < starts ? top * x * x / 2 / starts : x > long - starts ? 1 - top * (long - x) ** 2 / 2 / starts : top * (x - starts / 2);
}

/** The movement that is written down frame by frame, as the bones and the face really stood. */
class Reel {
  constructor(perf) {
    Object.assign(this, { perf, frames: [], meshes: [...new Set([...perf.shapes.values()].flat().map(s => s.mesh))], things: new Map() });
  }
  get now() { return this.frames.length / RATE; }
  shoot() {
    const { bones } = this.perf, q = new Float32Array(bones.length * 4), p = new Float32Array(bones.length * 3);
    bones.forEach((b, i) => { b.quaternion.toArray(q, i * 4); b.position.toArray(p, i * 3); });
    this.frames.push({ q, p, w: this.meshes.map(m => Float32Array.from(m.morphTargetInfluences)), things: new Map([...this.things].map(([id, t]) => [id, { at: t.at.toArray(), turn: t.turn.toArray(), seen: t.seen }])) });
  }
  /** The figure stands again as it did at this moment. */
  stand(t) {
    const { q, p, w } = this.frames[Math.min(this.frames.length - 1, Math.max(0, Math.round(t * RATE)))], { bones, root } = this.perf;
    bones.forEach((b, i) => { b.quaternion.fromArray(q, i * 4); b.position.fromArray(p, i * 3); });
    this.meshes.forEach((m, k) => { w[k].forEach((v, i) => { m.morphTargetInfluences[i] = v; }); });
    root.updateMatrixWorld(true);
  }
  /** What putClip writes into a file: tracks of the bones, of the things and of the face. */
  baked() {
    const n = this.frames.length, times = Float32Array.from({ length: n }, (_, f) => f / RATE), all = (size, of) => { const out = new Float32Array(n * size); this.frames.forEach((f, k) => out.set(of(f), k * size)); return out; };
    const even = list => { for (let k = 4; k < list.length; k += 4) if (list[k] * list[k - 4] + list[k + 1] * list[k - 3] + list[k + 2] * list[k - 2] + list[k + 3] * list[k - 1] < 0) for (let a = 0; a < 4; a += 1) list[k + a] *= -1; return list; };
    const tracks = this.perf.names.map((name, i) => ({ name, rotation: even(all(4, f => f.q.subarray(i * 4, i * 4 + 4))), translation: all(3, f => f.p.subarray(i * 3, i * 3 + 3)) }));
    const inside = this.perf.restWorld[this.perf.rig.hips].toArray();       // till its part comes a thing waits within the body: elsewhere it would be counted into what the camera has to take in
    for (const id of this.things.keys()) tracks.push({ name: id, rotation: even(all(4, f => f.things.get(id)?.turn || [0, 0, 0, 1])), translation: all(3, f => f.things.get(id)?.at || inside), scale: all(3, f => Array(3).fill(f.things.get(id)?.seen ? 1 : 1e-3)) });
    return { times, tracks, fps: RATE, shapes: this.meshes.map((mesh, k) => ({ name: nodeName(mesh), weights: all(this.frames[0].w[k].length, f => f.w[k]) })) };
  }
}
const nameOf = o => o.userData?.name || o.userData?.originalName || o.name;
const nodeName = mesh => (!mesh.userData?.name && mesh.parent?.userData?.name && !mesh.parent.isBone ? mesh.parent.userData.name : nameOf(mesh));

/** The face put on over what the movement does with it. */
function wear(perf, strengths, over = false) {
  for (const [channel, v] of Object.entries(strengths)) for (const s of perf.shapesOf(channel)) { const w = s.mesh.morphTargetInfluences; w[s.index] = over ? Math.max(w[s.index], v) : v; }
}
const mixed = (a, b, k) => Object.fromEntries([...new Set([...Object.keys(a), ...Object.keys(b)])].map(name => [name, (a[name] || 0) * (1 - k) + (b[name] || 0) * k]));

/** The whole figure turned round the line it stands on. */
function turned(perf, angle) {
  const own = new Set(perf.bones), c = perf.restWorld[perf.rig.hips], q = new T.Quaternion().setFromAxisAngle(UP, angle);
  const by = new T.Matrix4().makeTranslation(c.x, 0, c.z).multiply(new T.Matrix4().makeRotationFromQuaternion(q)).multiply(new T.Matrix4().makeTranslation(-c.x, 0, -c.z)), size = new T.Vector3();
  for (const b of perf.bones) if (!own.has(b.parent)) new T.Matrix4().copy(b.parent.matrixWorld).invert().multiply(by).multiply(b.matrixWorld).decompose(b.position, b.quaternion, size);
  perf.root.updateMatrixWorld(true);
}

/** The movements of the character that are shown: how it stands, walks and runs. One that has neither a walk nor a run shows what it has. */
export function chosen(clips) {
  const of = (way, but = []) => clips.find(c => !but.includes(c) && MOTIONS[way].test(clipWords(c.name))), idle = of('idle'), walk = of('walk'), run = of('run', [walk]);
  const others = walk || run ? [] : clips.filter(c => c !== idle).slice(0, 2);
  return { idle, moves: [[walk, 'walk', 'Шаг', WALK], [run, 'run', clipWords(run?.name || '') === 'Рысь' ? 'Рысь' : 'Бег', RUN], ...others.map((c, i) => [c, `move-${i + 1}`, clipWords(c.name), i ? RUN : WALK])].filter(([c]) => c) };
}

/** Where the hand has to come for the thing to stand upright, and how it is turned there. Null: this hand would hold it palm outward. */
function graspOf(perf, prop, side) {
  const { palm } = prop, limb = perf.rig.limbs[`arm${side}`], other = perf.rig.limbs[`arm${side === 'R' ? 'L' : 'R'}`], basis = (a, b) => new T.Quaternion().setFromRotationMatrix(new T.Matrix4().makeBasis(a, b, a.clone().cross(b)));
  const from = other ? perf.restWorld[other.upper] : perf.restWorld[perf.rig.hips], front = perf.front.clone().setY(0).normalize(), inward = from.clone().sub(perf.restWorld[limb.upper]).setY(0);
  inward.addScaledVector(front, -inward.dot(front)).normalize();
  const out = palm.out.clone().addScaledVector(palm.dir, -palm.out.dot(palm.dir)).normalize(), by = basis(UP, inward).multiply(basis(palm.dir, out).invert());
  if (palm.along.clone().applyQuaternion(by).dot(front) < 0.3) return null;
  return atRest(perf, () => {
    prop.holder.updateWorldMatrix(true, true);
    const offset = prop.model.getWorldPosition(new T.Vector3()).sub(perf.restWorld[limb.end]).applyQuaternion(by), turn = by.clone().multiply(prop.model.getWorldQuaternion(new T.Quaternion()));
    return { limb, front, inward, offset, turn, hand: by.clone().multiply(perf.restTurn[limb.end]) };
  });
}

/** A plain body of one colour in the file, as a node of its own that the movement leads. */
function added(buffer, things) {
  const { json, bin } = readGlb(buffer), parts = [new Uint8Array(bin.buffer, bin.byteOffset, json.buffers?.[0]?.byteLength ?? bin.length)];
  let length = parts[0].length;
  const put = (data, type, target) => {
    const pad = (4 - (length % 4)) % 4, view = new Uint8Array(data.buffer, data.byteOffset, data.byteLength), size = { SCALAR: 1, VEC3: 3 }[type];
    if (pad) { parts.push(new Uint8Array(pad)); length += pad; }
    (json.bufferViews ||= []).push({ buffer: 0, byteOffset: length, byteLength: view.length, target });
    parts.push(view); length += view.length;
    const ends = type === 'VEC3' ? { min: [0, 1, 2].map(a => data.reduce((m, v, i) => (i % 3 === a ? Math.min(m, v) : m), Infinity)), max: [0, 1, 2].map(a => data.reduce((m, v, i) => (i % 3 === a ? Math.max(m, v) : m), -Infinity)) } : {};
    return (json.accessors ||= []).push({ bufferView: json.bufferViews.length - 1, componentType: type === 'SCALAR' ? 5123 : 5126, count: data.length / size, type, ...ends }) - 1;
  };
  for (const { id, geometry: g, colour, rough } of things) {
    const material = (json.materials ||= []).push({ name: id, pbrMetallicRoughness: { baseColorFactor: [...colour, 1], metallicFactor: 0, roughnessFactor: rough } }) - 1;
    const mesh = (json.meshes ||= []).push({ name: id, primitives: [{ attributes: { POSITION: put(Float32Array.from(g.attributes.position.array), 'VEC3', 34962), NORMAL: put(Float32Array.from(g.attributes.normal.array), 'VEC3', 34962) }, indices: put(Uint16Array.from(g.index.array), 'SCALAR', 34963), material }] }) - 1;
    json.scenes[json.scene || 0].nodes.push(json.nodes.push({ name: id, mesh }) - 1);
  }
  json.buffers = [{ ...(json.buffers?.[0] || {}), byteLength: length }];
  const all = new Uint8Array(length);
  let at = 0;
  for (const p of parts) { all.set(p, at); at += p.length; }
  return writeGlb({ json, bin: all });
}

/** Cylinders one over another as one body: [[radius, height, its middle]]. */
function lathe(list) {
  const all = list.map(([r, h, y]) => new T.CylinderGeometry(r, r, h, 40).translate(0, y, 0)), out = new T.BufferGeometry(), index = [];
  let from = 0;
  for (const g of all) { index.push(...Array.from(g.index.array, i => i + from)); from += g.attributes.position.count; }
  for (const name of ['position', 'normal']) out.setAttribute(name, new T.BufferAttribute(Float32Array.from(all.flatMap(g => [...g.attributes[name].array])), 3));
  return out.setIndex(index);
}

/** In every part the camera comes as close as the movement lets it: a figure with its arms or its tail out does not fill the box round them. */
function nearer({ perf, reel, things, film }) {
  const meshes = [], p = new T.Vector3(), q = new T.Quaternion(), clock = timeline(filmRecipe(film), (reel.frames.length - 1) / RATE);
  perf.root.traverse(o => { if (o.isMesh && o.geometry.attributes.position?.count) meshes.push(o); });
  const picked = g => { const n = g.attributes.position.count, step = Math.max(1, Math.floor(n / SEEN)); return Array.from({ length: Math.ceil(n / step) }, (_, k) => k * step); };
  const own = meshes.map(m => [m, picked(m.geometry)]), held = things.map(({ id, geometry }) => [id, picked(geometry).map(k => new T.Vector3().fromBufferAttribute(geometry.attributes.position, k))]);
  const points = f => {
    reel.stand(f / RATE);
    const out = own.flatMap(([m, ks]) => ks.map(k => m.getVertexPosition(k, new T.Vector3()).applyMatrix4(m.matrixWorld)));
    for (const [id, all] of held) { const t = reel.frames[f].things.get(id); if (t?.seen) { p.fromArray(t.at); q.fromArray(t.turn); out.push(...all.map(v => v.clone().applyQuaternion(q).add(p))); } }
    return out;
  };
  reel.stand(0);
  const { facing } = lookedAt(T, perf.bones, perf.rig), way = wayOf(T, clock, f => { const box = new T.Box3().setFromPoints(points(f)); return { box, head: box.getCenter(new T.Vector3()), face: box.getCenter(new T.Vector3()) }; });
  roomIn(T, clock, way, points, facing, { aspect: SHAPES[film.format] }).forEach((room, k) => { if (film.shots[k].camera === 'wide') film.shots[k].framing = round(Math.min(CLOSER, Math.max(1, room)), 3); });
}

export async function staged(path, joints = null) {
  say(0.01, 'Составляю смотр');
  const file = await open(path), perf = new Performer(T, file.root), it = { file, perf };
  if (perf.rig.hips < 0) throw new Error('У модели не нашёлся скелет: показать нечего');
  perf.setJoints(joints);
  const reel = new Reel(perf), chapters = [], shots = [], notes = [], things = [], { idle, moves } = chosen(file.clips), hasFace = Boolean(perf.faceSpot());
  /** One part: ``put(t)`` stands the figure ``t`` seconds after its beginning. ``pics`` — shares of it that go to the sheet. */
  const chapter = (id, title, seconds, view, put, pics = [0.25, 0.5, 0.75]) => {
    const n = Math.round(seconds * RATE), at = reel.now;
    for (let f = 0; f < n; f += 1) { put(f / RATE); perf.root.updateMatrixWorld(true); reel.shoot(); }
    shots.push({ at, camera: 'wide', yaw: 0, elevation: 6, framing: 1, ...view, cut: true });
    chapters.push({ id, title, at: round(at), seconds: round(n / RATE), marks: [], pics: pics.map(k => ({ at: round(at + Math.round(k * (n - 1)) / RATE), title })) });
    return chapters.at(-1);
  };
  /** A movement laid on the figure: t → it stands so, its tail and ears swing. Without one it stands as it was made. */
  const laid = clip => {
    lay(T, it, file, clip ? inPlace(perf, clip) : null);
    const long = lengthOf(it), goes = perf.cyclic, { physics, parts } = usualSprings(T, perf, clip ? frozenParts(it).map(p => p.id) : []);
    const found = clip ? inspect(it) : [];
    if (clip && parts.length) { it.doc.physics = physics; perf.enliven(it.doc, it.sources, long); }
    return { found, long, put: t => perf.pose(!clip ? 0 : goes ? t % long : Math.min(long, t % (long + RESTS)), it.doc, it.sources) };
  };
  const alive = t => { if (hasFace) { const v = blink(t); wear(perf, { eyeBlinkLeft: v, eyeBlinkRight: v }, true); } };

  const stands = laid(idle);
  chapter('turn', 'Оборот', TURN, {}, t => { stands.put(t); alive(t); turned(perf, 2 * Math.PI * turnedAt(t)); }, [0, 0.3, 0.5, 0.7]);

  // ---- the poses, one goes over into another ----
  const rig = createRigPose(T, perf), held = () => perf.bones.map(b => [b.position.clone(), b.quaternion.clone()]), list = [];
  for (const [id, title, put] of posesOf(perf, rig)) {
    rig.preset('rest');
    if (put() === false) continue;
    perf.settle(); list.push({ id, title, stood: held() });
  }
  rig.preset('rest');
  const [rest, ...poses] = list, stops = [...poses, rest];
  const posed = chapter('poses', 'Позы', stops.length * (GO + STAND) - STAND, { yaw: 35 }, t => {
    const i = Math.min(stops.length - 1, Math.floor(t / (GO + STAND))), k = soft((t - i * (GO + STAND)) / GO), was = (i ? stops[i - 1] : rest).stood, now = stops[i].stood;
    perf.bones.forEach((b, n) => { b.position.lerpVectors(was[n][0], now[n][0], k); b.quaternion.slerpQuaternions(was[n][1], now[n][1], k); });
    perf.root.updateMatrixWorld(true); perf.settle();
  });
  posed.pics = poses.map((p, i) => ({ at: round(posed.at + i * (GO + STAND) + GO + SURE), title: p.title }));

  // ---- the movements ----
  const deform = perf.skinned ? new Deform(T, perf) : null;
  for (const [clip, id, title, seconds] of moves) {
    say(0.02, `Составляю смотр: ${title.toLowerCase()}`);
    const { found, long, put } = laid(clip), own = await lookedOver(it, deform, found, { source: 'own', title }, false);
    const c = chapter(id, title, seconds, { yaw: 50 }, t => { put(t); alive(t); }, [1, 3, 5].map(k => k / 6 * Math.min(1, long / seconds)));      // moments of one round: farther apart they may all be the same step
    c.marks.push(...own.filter(m => m.at <= seconds).map(m => ({ ...m, at: round(c.at + m.at) })));
  }

  // ---- the face ----
  if (hasFace) {
    const calm = laid(idle), stop = id => (id === 'shut' ? { eyeBlinkLeft: 1, eyeBlinkRight: 1 } : id ? FEELINGS.find(f => f.id === id).shapes : {}), titles = id => (id === 'shut' ? 'Глаза закрыты' : FEELINGS.find(f => f.id === id).title);
    const faces = ['', 'shut', ...FACES, ''].map(stop), c = chapter('face', 'Лицо', (faces.length - 1) * (COMES + STAYS), { camera: 'face', yaw: 12, elevation: 2 }, t => {
      const i = Math.min(faces.length - 2, Math.floor(t / (COMES + STAYS)));
      calm.put(t); wear(perf, mixed(faces[i], faces[i + 1], soft((t - i * (COMES + STAYS)) / COMES)));
    });
    c.pics = ['shut', ...FACES].map((id, i) => ({ at: round(c.at + i * (COMES + STAYS) + COMES + SURE), title: titles(id) }));
    const said = SAID.map(id => VISEMES.find(v => v.id === id)), sounds = [{}, ...said.map(v => v.shapes), {}], speech = chapter('speech', 'Звуки речи', (sounds.length - 1) * SAYS, { camera: 'face', yaw: -25, elevation: 2 }, t => {
      const i = Math.min(sounds.length - 2, Math.floor(t / SAYS));
      calm.put(t); alive(t); wear(perf, mixed(sounds[i], sounds[i + 1], soft((t - i * SAYS) / SAYS / 0.7)));
    });
    speech.pics = said.map((v, i) => ({ at: round(speech.at + (i + 0.8) * SAYS), title: `Звук «${v.letters}»` })).slice(SAID.lastIndexOf('PP'));
  } else notes.push('Лица в ролике нет: у модели нет форм лица');

  // ---- a thing is taken ----
  const taken = perf.onFour ? 'на четырёх лапах ничего не взять' : await take();
  if (taken) notes.push(`Предмета в ролике нет: ${taken}`);
  function take() {
    const side = ['R', 'L'].find(s => perf.rig.limbs[`arm${s}`]), calm = laid(idle);
    if (!side) return 'у персонажа нет рук';
    const wide = 1, probe = holdThing(T, perf, new T.Mesh(lathe([[CUP[0], CUP[1], 0]])), side, { long: wide }), palm = probe.palm.wide;
    probe.drop();
    const tall = CUP[1] * palm, body = lathe([[CUP[0] * palm, tall, 0]]), prop = holdThing(T, perf, new T.Mesh(body), side, { long: tall });
    try {
      const grasp = graspOf(perf, prop, side);
      if (!grasp) return 'не поняла, куда смотрит ладонь';
      const { limb, front, inward, offset, turn, hand } = grasp, at = i => perf.bones[i].getWorldPosition(new T.Vector3());
      const before = it.doc.layers.length, layer = closeHand(it, prop, side, lengthOf(it), RATE), shut = new Map();
      if (layer) { perf.pose(0, it.doc, it.sources, false); for (const name of Object.keys(layer.bones)) { const i = perf.names.indexOf(name); shut.set(i, perf.bones[i].quaternion.clone()); } it.doc.layers.length = before; }
      calm.put(0);
      const from = at(limb.upper), arm = perf.restWorld[limb.upper].distanceTo(perf.restWorld[limb.lower]) + perf.restWorld[limb.lower].distanceTo(perf.restWorld[limb.end]);
      const down = 0.55 * arm, aside = 0.1 * arm, spot = from.clone().addScaledVector(front, Math.sqrt((0.9 * arm) ** 2 - down * down - aside * aside)).addScaledVector(UP, -down).addScaledVector(inward, aside);
      const first = spot.clone().addScaledVector(inward, -1.1 * palm), up = from.clone().addScaledVector(front, 0.62 * arm).addScaledVector(UP, -0.12 * arm).addScaledVector(inward, 0.25 * arm);
      const place = spot.clone().add(offset), top = place.y - tall / 2, [r, thick, leg] = TABLE.map(v => v * perf.height), floor = Math.min(0, ...perf.restWorld.map(p => p.y));
      things.push({ id: 'show-thing', geometry: body, colour: [0.86, 0.36, 0.09], rough: 0.45 }, { id: 'show-stand', geometry: lathe([[r, thick, -thick / 2], [leg, Math.max(thick, top - floor - thick), -thick - Math.max(thick, top - floor - thick) / 2]]), colour: [0.62, 0.65, 0.7], rough: 0.8 });
      const thing = { at: place.clone(), turn: turn.clone(), seen: true }, stand = { at: place.clone().setY(top), turn: new T.Quaternion(), seen: true };
      reel.things.set('show-thing', thing).set('show-stand', stand);
      let missed = 0;
      const c = chapter('thing', 'Берёт предмет', TAKES, { yaw: side === 'R' ? -45 : 45 }, t => {
        calm.put(t); alive(t);
        const to = first.clone().lerp(spot, during(t, SETS)).lerp(up, during(t, LIFTS));
        perf.solveLimb(limb, to, hand, during(t, REACH));
        for (const [i, q] of shut) perf.bones[i].quaternion.slerp(q, during(t, CLOSES));
        perf.root.updateMatrixWorld(true); perf.settle(); perf.root.updateMatrixWorld(true);
        prop.holder.updateWorldMatrix(true, true);
        const k = during(t, [CLOSES[0], CLOSES[1]]), here = prop.model.getWorldPosition(new T.Vector3());
        if (t >= CLOSES[0] && t < LIFTS[0]) missed = Math.max(missed, here.distanceTo(place));
        thing.at.lerpVectors(place, here, k); thing.turn.slerpQuaternions(turn, prop.model.getWorldQuaternion(new T.Quaternion()), k);
      }, [CLOSES[1] / TAKES, 0.6, 0.95]);
      thing.seen = stand.seen = false;
      if (missed > NEAR * perf.height) c.marks.push({ kind: 'thing', title: 'Рука не достаёт до предмета', text: `Рука не достаёт до предмета на ${round(missed / perf.height * 100, 0)} % роста`, part: `arm${side}`, at: round(c.at + CLOSES[1]), over: round(missed / perf.height / NEAR, 2), mood: 'warn' });
      return '';
    } finally { prop.drop(); }
  }

  // ---- how the skin goes through it all ----
  if (deform) for (const c of chapters.filter(x => !['turn', 'face', 'speech'].includes(x.id))) {
    say(0.03, `Смотрю кожу: ${c.title.toLowerCase()}`);
    const long = c.seconds - 1 / RATE;
    c.marks.push(...(await skinMarks(perf, deform, t => reel.stand(c.at + t), long, Math.round(long * SAMPLES))).map(m => ({ ...m, at: round(c.at + m.at) })));
  }
  for (const c of chapters) c.state = c.marks.some(m => m.mood === 'bad') ? 'bad' : c.marks.length ? 'warn' : 'ok';
  const film = { clip: CLIP, fps: RATE, format: perf.onFour ? 'square' : 'portrait', quality: 'hd', stage: 'studio', glow: 0, beat: 0, camera: 'wide', shots };
  nearer({ perf, reel, things, film });
  const raw = readFileSync(path), bytes = await toBytes(putClip(added(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength), things), reel.baked(), { name: CLIP, touched: new Set(perf.names) }));
  return { bytes, plan: { chapters, notes, seconds: round(reel.now), state: chapters.some(c => c.state === 'bad') ? 'bad' : chapters.some(c => c.state === 'warn') ? 'warn' : 'ok', film } };
}

if (process.argv[1]?.endsWith('show_cli.mjs')) working(async () => {
  const ask = JSON.parse(readFileSync(process.argv[2], 'utf8')), { bytes, plan } = await staged(ask.model, ask);
  writeFileSync(join(ask.out, 'show.glb'), Buffer.from(bytes));
  writeFileSync(join(ask.out, 'plan.json'), JSON.stringify(plan));
});
