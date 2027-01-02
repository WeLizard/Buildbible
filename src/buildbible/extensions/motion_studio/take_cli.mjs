// «Перенести движение и проверить» without a window: node take_cli.mjs request.json. The movement goes through the same
// code as on the screen (ui/bench/take.mjs), so an agent gets the clip and the findings the owner would see there.
// Beside the clip it leaves report.json and the pictures of the figure for the sheet (take_sheet.py puts them together).
// With `look` in the request it only looks a clip over, as it is, and leaves the report (checks.py asks so). With `piece`
// a stretch of the movement is made anew by words (workbench/motion_piece.py): asked to `give`, it writes the movement
// around the stretch for the engine; the next time it takes what the engine made and leaves the piece beside the clip.
// Clothes counted as cloth (workbench/motion_cloth.py) go the same way: a piece of the kind `cloth`.
import { readFileSync, writeFileSync } from 'node:fs';
import { basename, extname, join } from 'node:path';

const { T, clipOf, open, read, round, say, toBytes, told, working } = await import('./bench_node.mjs');
const { Performer } = await import('./ui/bench/performer.mjs'), { Deform } = await import('./ui/bench/deform.mjs');
const { bake, bear, crooked, fileOf, guessRate, holdFeet, inMetres, inVideo, inspect, lay, lengthOf, livelyDoc, looseWeight, putUpright, rateOf, setApart, settleWeight, sourceOf, stillClip, stretch, takePart, wearFace } = await import('./ui/bench/take.mjs');
const { poses, seenShapes } = await import('./ui/bench/facecards.mjs');
const { likeness } = await import('./ui/bench/match.mjs'), { saysStance } = await import('./ui/bench/stance.mjs'), { saysBody } = await import('./ui/bench/mechanics.mjs'), { goodTrack } = await import('./ui/bench/faces.mjs');
const { FEELINGS, fromCode, shapeKey } = await import('./ui/bench/facelang.mjs'), { layFeel, newFeel, speaksIn } = await import('./ui/bench/facefeel.mjs');
const { activeLayers, newLayer } = await import('./ui/bench/doc.mjs'), { badTempo, outTime } = await import('./ui/bench/tempo.mjs'), { autosFor } = await import('./ui/bench/autos.mjs');
const { floorUnder, MOST, setSpeed } = await import('./ui/bench/floor.mjs');
const { smoothArc } = await import('./ui/bench/arc.mjs');
const { blendMotion } = await import('./ui/bench/motion-blend.mjs');
const { correctAnatomy } = await import('./ui/bench/joint-limits.mjs');
const { autoBalance } = await import('./ui/bench/auto-balance.mjs');
const { addVolume, restoreVolumeSettings } = await import('./ui/bench/volume.mjs');
const { handle } = await import('./ui/bench/hands.mjs'), { stepAndStand } = await import('./ui/bench/steps.mjs'), { layPiece } = await import('./ui/bench/piece.mjs'), { around, giveOut, makePiece, takeIn, windowOf } = await import('./piece_make.mjs'), { giveCloth, takeCloth } = await import('./cloth_make.mjs');
const { pictures, reel } = await import('./take_pictures.mjs'), { followedThing, giveThing } = await import('./take_thing.mjs');

/** What the body does and when: each of these is judged by its own law. */
const does = it => saysBody(it.laws, rateOf(it)).map(s => ({ what: s.says, from_frame: Math.round(s.from * rateOf(it)), to_frame: Math.round(s.to * rateOf(it)), judged: s.law }));

/** How fast the clip goes, what its own feet say and how far they leave their marks at that speed. */
function paces(it, from, to) {
  const u = floorUnder(it, { from, to });
  return u?.slips.length && Math.max(u.speed, u.tells) > 0.05 ? { speed: { m_s: round(u.speed, 2), by_feet: round(u.tells, 2), in_place: u.stays, foot_off_mark_cm: round(100 * u.worst, 1), allowed_cm: round(100 * u.limit, 1), metres_in_clip: round(u.lap, 2) } } : {};
}

/** The physics of a character as the screen saves it. */
function springsOf(path) {
  const set = JSON.parse(readFileSync(path, 'utf8')).bench;
  if (!set || typeof set.chains !== 'object') throw new Error(`${basename(path)} — не физика персонажа: нужен файл .physics.json, который сохраняет экран`);
  return set;
}

/** The part of the movement the clip is made of; a piece past the end would be a frozen figure. */
function pieceOf(it) {
  const range = it.doc.range, end = lengthOf(it);
  if (!range) return [0, end];
  const [from, to] = range;
  if (!(Array.isArray(range) && range.length === 2 && from >= 0 && to > from)) throw new Error('range в сборке — две секунды движения: начало и конец, конец позже начала');
  if (from >= end) throw new Error(`range в сборке начинается с ${from} с, а движение длится ${round(end)} с`);
  return (it.doc.range = [from, Math.min(to, end)]);
}

/** A face track of a file, if this character can play it. */
function faceFrom(it, path) {
  let track = null;
  try { track = goodTrack(JSON.parse(readFileSync(path, 'utf8'))); } catch (e) { if (!(e instanceof SyntaxError)) throw e; }
  if (!track) throw new Error(`${basename(path)} — не дорожка лица: нужен файл .face.json из «Губы по голосу», «Лицо из видео» или с экрана`);
  if (!it.perf.canPlay(track)) throw new Error(`у персонажа ${it.file.name} нет форм лица с именами этой дорожки: играть её нечем`);
  return track;
}

/** The face goes on the body; a body that repeats or stands goes on under a speech longer than it. Returns what is told of it. */
function wear(it, { path, at }) {
  if (at >= lengthOf(it) && !it.doc.base.still) throw new Error(`face_at_s: движение длится ${round(lengthOf(it))} с, раньше этого лицо и должно начаться`);
  const track = faceFrom(it, path), end = at + track.n / track.fps;
  wearFace(it, { root: 'file', path }, track, at);
  if (end > lengthOf(it) + 0.05) stretch(T, it, end);
  const fits = lengthOf(it), fps = rateOf(it);
  return { file: basename(path), from_frame: Math.round(at * fps), to_frame: Math.round(Math.min(end, fits) * fps), ...(end > fits + 0.05 ? { left_out_s: round(end - fits), why: 'движение короче речи и не повторяется: возьмите движение длиннее или цикл' } : {}) };
}

const UNNAMED = 'Правки';
/** A feeling an agent has only named, by its name, by the code of the face or by the common shapes, becomes keys. */
function feel(it, l) {
  const { id, code, at = 0, len = lengthOf(it) - at, words } = l.feel, known = FEELINGS.find(f => f.id === id), shapes = l.feel.shapes || (code ? fromCode(code) : known?.shapes);
  if (!shapes) throw new Error(`эмоции «${id ?? ''}» нет; есть: ${FEELINGS.map(f => `${f.id} — ${f.title.toLowerCase()}`).join(', ')}; или дайте код лица: "code": "6D+12E"`);
  if (!(at >= 0 && len > 0 && at < lengthOf(it))) throw new Error(`эмоция начинается с ${at} с и длится ${len} с, а движение — ${round(lengthOf(it))} с`);
  const made = newFeel({ id: known?.id || 'own', title: known?.title || code || 'Своя', shapes }, at, len, words ?? speaksIn(it.doc.face, it.sources.face, at, at + len));
  const named = n => (it.perf.shapes.has(n) ? [n] : it.perf.shapeByKey.get(shapeKey(n)) || []);
  Object.assign(l, layFeel({ ...l, name: l.name === UNNAMED ? made.name : l.name, feel: made.feel }, lengthOf(it), named));
  if (!Object.keys(l.shapes).length) throw new Error(`эмоция «${made.name}»: у персонажа нет ни одной из её форм лица`);
}

/** What the owner saved by hand on the screen over this movement goes with it. `files` — where the clips are that parts of
 *  the body and pieces take their movement from. */
async function assemble(it, saved, files) {
  if (saved.face && saved.face.on !== false && !saved.face.src?.inside) it.sources.face = faceFrom(it, files[`${saved.face.src?.root}:${saved.face.src?.path}`]);
  const { character, base } = it.doc, { perf } = it;
  it.doc = { ...it.doc, ...saved, character, base };
  // written by an agent it may name only what it changes: the rest is as on the screen
  it.doc.layers = it.doc.layers.map(l => ({ ...newLayer(UNNAMED), ...l }));
  restoreVolumeSettings(it.doc.layers);
  const none = (names, has) => [...new Set(names)].filter(n => !has(n));
  const bones = none(it.doc.layers.flatMap(l => Object.keys(l.bones)), n => perf.names.includes(n));
  const shapes = none(it.doc.layers.flatMap(l => Object.keys(l.shapes)), n => perf.shapes.has(n));
  if (bones.length) throw new Error(`в сборке правки на кости, которых нет у персонажа: ${bones.join(', ')}; их имена — в отчёте проверки, character.bones`);
  if (shapes.length) throw new Error(`в сборке правки на формы лица, которых нет у персонажа: ${shapes.join(', ')}`);
  const can = autosFor(perf).map(a => a.id), autos = none(Object.keys(it.doc.autos || {}), n => can.includes(n));
  if (autos.length) throw new Error(`этот персонаж сам не умеет: ${autos.join(', ')}; умеет: ${can.join(', ') || 'ничего'}`);
  const wrong = it.doc.tempo && badTempo(it.doc.tempo, lengthOf(it));
  if (wrong) throw new Error(wrong);
  for (const l of it.doc.layers) if (l.feel && !Object.keys(l.shapes).length) feel(it, l);
  const read = new Map();
  for (const s of it.doc.strips.filter(x => x.on !== false && !it.sources.strips.has(x.id))) {
    const { root, path, clip } = s.src, key = `${root}:${path}`, whole = `${key}:${clip}`;
    if (!read.has(key)) read.set(key, await open(files[key]));
    if (!read.has(whole)) read.set(whole, sourceOf(T, it, read.get(key), clipOf(read.get(key), clip)));
    it.sources.strips.set(s.id, read.get(whole));
  }
}

/** Parts of the body that take their movement from another clip. */
async function borrow(it, ask) {
  const other = await open(ask.other), clip = clipOf(other, ask.otherClip), known = it.perf.rig.parts.map(p => p.id);
  const wrong = ask.otherParts.filter(p => !known.includes(p));
  if (wrong.length) throw new Error(`other_parts: у персонажа нет частей ${wrong.join(', ')}; есть: ${known.join(', ')}`);
  return ask.otherParts.map(part => { const s = takePart(T, it, part, other, clip); return { part, clip: clip.name, pace: round(s.rate, 2), begins_at_s: round(s.from), repeated: s.loop }; });
}

/** A stretch of the movement made anew. Returns what became of it, or null when the engine has yet to be asked. */
async function anew(it, ask) {
  const { at, to, kind, body, parts, dir, note } = ask, known = it.perf.rig.parts.map(p => p.id), wrong = parts.filter(p => !known.includes(p));
  if (kind === 'cloth') return drape(it, ask);
  if (wrong.length) throw new Error(`parts: у персонажа нет частей ${wrong.join(', ')}; есть: ${known.join(', ')}`);
  const w = windowOf(it, [at, to], ask), spec = body ? JSON.parse(readFileSync(body, 'utf8')) : null;
  if (ask.give) { giveOut(T, it, w, kind, spec, dir, parts); return null; }
  const was = { doc: structuredClone(it.doc), sources: { ...it.sources, strips: new Map(it.sources.strips) } };
  const { bytes, held } = makePiece(T, it, w, takeIn(T, it, w, kind, spec, dir, parts), { ...note, parts });
  const path = join(ask.out, 'piece.glb');
  writeFileSync(path, Buffer.from(await toBytes(bytes)));
  const laid = layPiece(T, it, await open(path)), fps = rateOf(it);
  return { from_frame: Math.round(laid.at * fps), to_frame: Math.round(laid.to * fps), at: round(laid.at), to: round(laid.to), says: note.says, asked: note.asked, engine: note.engine, seed: note.seed, parts: laid.parts,
    feet_held: held.map(p => p.limb), ...around(T, it, w, was) };
}

/** The clothes of the whole movement counted as cloth: the same two turns as for a stretch made anew. */
async function drape(it, ask) {
  if (ask.give) { giveCloth(T, it, ask, ask.dir); return null; }
  const { bytes } = takeCloth(T, it, ask, ask.dir), path = join(ask.out, 'piece.glb'), fps = rateOf(it);
  writeFileSync(path, Buffer.from(await toBytes(bytes)));
  const laid = layPiece(T, it, await open(path));
  return { from_frame: 0, to_frame: Math.round(laid.to * fps), at: round(laid.at), to: round(laid.to), says: ask.note.says, engine: ask.note.engine, parts: laid.parts };
}

/** Where the movement is lifeless, and what helps: a hint, not a finding. */
const toldHint = (m, it) => ({ ...told(m, it), helps: m.helps });

/** What is wrong with a clip as it is, on its own skeleton; frames are counted at the rate the asker counts them. */
function look(it, motion, clip, ask) {
  lay(T, it, motion, clip);
  if (ask.fps) it.doc.fps = ask.fps;
  const findings = inspect(it).map(m => told(m, it)), hints = it.hints.map(m => toldHint(m, it));
  return { clip: { name: it.doc.title, seconds: round(lengthOf(it)), fps: rateOf(it), repeats: Boolean(it.perf.cyclic) }, body: does(it), like_video: it.like ? round(likeness(it.like)) : null, findings, hints };
}

async function main() {
  const ask = JSON.parse(readFileSync(process.argv[2], 'utf8'));
  say(0.05, 'Читаю движение');
  const motion = await open(ask.motion), who = ask.character ? await open(ask.character) : motion, stands = ask.track && !motion.clips.length;
  const it = { file: who, perf: new Performer(T, who.root) }, { perf } = it;
  if (perf.rig.hips < 0) throw new Error(`в файле ${who.name} не найден скелет`);
  perf.setJoints(ask.limits || ask.reference ? ask : ask.rules);
  // who only speaks needs no movement: in place of it stands the character
  const clip = stands ? stillClip(T, perf, basename(who.name, extname(who.name)), 1) : clipOf(motion, ask.clip);
  if (ask.look) { writeFileSync(join(ask.out, 'report.json'), `${JSON.stringify(look(it, motion, clip, ask))}\n`); return; }
  const seen = ask.face && seenShapes(ask.face, poses(c => perf.canPlay({ channels: [c] })));
  if (seen) perf.setSeenFace(seen);
  if (ask.rules) perf.setCorrectives(ask.rules);
  say(0.2, ask.character ? 'Кладу движение на персонажа' : 'Разбираю движение');
  const springs = ask.physics ? springsOf(ask.physics) : null;
  lay(T, it, stands ? who : motion, clip, springs);
  if (stands) it.doc.base.still = 1;
  if (ask.video_start != null) Object.assign(it, { videoStart: ask.video_start, videoTimes: null });
  else if (ask.of_video && !inVideo(it)) it.videoStart = 0;
  const upright = () => { if (!ask.stance) it.doc.stance = null; bear(T, it); };  // how long the movement is, is known after it
  if (ask.assembly) await assemble(it, inMetres(T, JSON.parse(readFileSync(ask.assembly, 'utf8')), it.file.root), ask.files);
  upright();
  const worn = ask.track ? wear(it, ask.track) : null;
  const { hands = [], arcs = [], blends = [], limits = false, auto_balance = false, set_apart = false, volume = false, speed, ...edits } = ask.edits || {};
  if (typeof limits !== 'boolean') throw new Error('limits в правках — true или false');
  if (typeof auto_balance !== 'boolean') throw new Error('auto_balance в правках — true или false');
  if (typeof set_apart !== 'boolean') throw new Error('set_apart в правках — true или false');
  if (typeof volume !== 'boolean' && (!volume || typeof volume !== 'object' || Array.isArray(volume))) {
    throw new Error('volume в правках — true, false или объект с lift, compression, spread, zone и psd');
  }
  if (speed != null && !(Number.isFinite(speed) && speed >= 0 && speed <= MOST)) throw new Error(`speed в правках — скорость клипа, метров в секунду, от 0 до ${MOST}; 0 — как говорят стопы`);
  if (ask.edits) await assemble(it, { ...edits, layers: [...(ask.assembly ? it.doc.layers : []), ...(edits.layers || [])] }, ask.files);
  if (ask.video_start != null && it.doc.video) it.doc.video = { ...it.doc.video, offset: ask.video_start };  // said now, it goes before what is kept
  upright();
  if (springs) it.doc.physics = springs;  // given by name, they go before the ones kept in an assembly
  const borrowed = ask.other ? await borrow(it, ask) : [];
  const piece = ask.piece ? await anew(it, { ...ask.piece, out: ask.out }) : null;
  if (ask.piece && !piece) return;
  if (!Array.isArray(hands)) throw new Error('hands в правках — список: [{"do": "press", "side": "L", "from": 1, "to": 2}]');
  for (const h of hands) handle(it, h, lengthOf(it));  // one after another: each sees what the ones before it did
  if (ask.prop && !perf.skinned) throw new Error('предмет держит персонаж с поверхностью: дай его во вход character');
  const prop = ask.prop ? giveThing(T, it, (await read(ask.prop.path)).root, ask.prop, lengthOf(it), rateOf(it)) : null;  // before the check: it looks at the arms as they hold
  if (speed != null) setSpeed(it, speed);  // before the feet are held: they are held to the floor that goes so
  const [from, to] = pieceOf(it);
  if (ask.title) it.doc.title = ask.title;
  const lively = livelyDoc(it.doc), enliven = () => { if (lively) perf.enliven(it.doc, it.sources, lengthOf(it)); };
  enliven();
  say(0.45, 'Проверяю движение');
  const askew = ask.weight ? crooked(it, inspect(it)) : [];
  if (askew.length) putUpright(it, askew);
  const { found: seenNow, held: pins } = ask.feet ? holdFeet(it) : { found: inspect(it), held: [] }, heavy = ask.weight ? looseWeight(seenNow) : [];
  const settled = heavy.length ? settleWeight(it, heavy) : seenNow;
  const { made: steps, found: all, held: then } = ask.steps ? stepAndStand(it, settled, lengthOf(it), ask.feet) : { made: [], found: settled, held: [] };
  const standing = [...pins, ...then].filter(p => it.doc.pins.includes(p));
  enliven();  // a tail and hair hang from a body whose feet are held now
  if (!Array.isArray(arcs)) throw new Error('arcs в правках — список: [{"limb": "armL", "from": 1, "to": 2, "strength": 0.65}]');
  const arcEdits = [];
  for (const arc of arcs) {
    if (!arc || typeof arc !== 'object' || Array.isArray(arc)) throw new Error('каждая дуга в arcs должна быть объектом с limb, from и to');
    const { limb, from: arcFrom, to: arcTo, strength } = arc;
    if (!['armL', 'armR', 'legL', 'legR'].includes(limb)) throw new Error('limb в arcs — armL, armR, legL или legR');
    const duration = lengthOf(it);
    if (!Number.isFinite(arcFrom) || !Number.isFinite(arcTo) || arcFrom < 0 || arcTo <= arcFrom || arcTo > duration) {
      throw new Error(`отрезок дуги ${limb} должен быть внутри клипа от 0 до ${round(duration)} с, конец позже начала`);
    }
    if (strength != null && (!Number.isFinite(strength) || strength < 0.01 || strength > 1)) {
      throw new Error('strength в arcs — число от 0.01 до 1');
    }
    if (prop && limb.startsWith('arm') && (prop.both || limb === 'arm' + prop.side)) throw new Error(`дугу ${limb} нельзя сглаживать, пока эта рука держит предмет`);
    // Run after the existing support pass; smoothArc rejects any surviving hold on this limb and never removes pins.
    const result = smoothArc(it, limb, arcFrom, arcTo, rateOf(it), strength ?? 0.65);
    arcEdits.push({ limb, from: round(arcFrom), to: round(arcTo), strength: round(strength ?? 0.65, 2), miss: round(result.miss, 5) });
  }
  if (arcEdits.length) enliven();
  if (!Array.isArray(blends)) throw new Error('blends в правках — список объектов с file, base, donor, parts и weight');
  const blendEdits = [];
  for (const blend of blends) {
    if (!blend || typeof blend !== 'object' || Array.isArray(blend)) throw new Error('каждое смешивание в blends должно быть объектом');
    const { file: ref, base, donor, parts, weight } = blend;
    if (!ref || typeof ref !== 'object' || Array.isArray(ref) || typeof ref.root !== 'string' ||
        typeof ref.path !== 'string' || typeof ref.clip !== 'string' || !ref.clip) {
      throw new Error('file в blends должен содержать root, path и имя клипа clip');
    }
    const donorPath = ask.files?.[ref.root + ':' + ref.path];
    if (typeof donorPath !== 'string') throw new Error('файл донора «' + ref.path + '» не разрешён для сборки');
    const donorFile = await open(donorPath), donorClip = clipOf(donorFile, ref.clip);
    const source = sourceOf(T, it, donorFile, donorClip);
    const { layer } = blendMotion(it, { source, base, donor, parts, weight, fps: rateOf(it), duration: lengthOf(it), prop });
    layer.motionBlend = { version: 1, file: { root: ref.root, path: ref.path, clip: donorClip.name },
      base: [...base], donor: [...donor], weight, parts: [...parts], donorFps: guessRate(donorClip) };
    blendEdits.push({ file: basename(ref.path), clip: donorClip.name, base: base.map(t => round(t)),
      donor: donor.map(t => round(t)), weight, parts: [...parts] });
  }
  if (blendEdits.length) enliven();
  let limitEdits;
  if (limits) {
    const { layer, before, after, frames, changed } = correctAnatomy(it, prop);
    limitEdits = { before, after, frames, changed };
    if (layer) enliven();
  }
  let balanceEdits;
  if (auto_balance) {
    const { changed, before, after, peakBefore, peakAfter, reason } = autoBalance(it);
    balanceEdits = { changed, before, after, peakBefore, peakAfter, reason };
    if (changed) enliven();
  }
  let apart = null;
  if (set_apart) {
    inspect(it);
    const { done, kept } = setApart(it, it.hints), frame = t => Math.round(t * rateOf(it));
    apart = { laid: done.map(d => ({ frames: d.layer.spread.at.map(p => p.map(frame)), last_part_later_by: d.layer.spread.delay, ...(d.held.length ? { left_as_is: d.held } : {}) })),
      not_laid: kept.map(k => ({ from_frame: frame(k.hint.from), to_frame: frame(k.hint.to), why: k.why })) };
    if (done.length) enliven();
  }
  const volumeLayer = volume ? addVolume(it, volume === true ? {} : volume) : activeLayers(it.doc).find(l => l.volume);
  const volumeEdits = volumeLayer ? { settings: volumeLayer.volume } : null;
  const found = (arcEdits.length || blendEdits.length || limits || balanceEdits?.changed || apart?.laid.length ? inspect(it) : all).filter(m => m.to >= from && m.from <= to);
  say(0.6, 'Смотрю, как гнётся поверхность');
  const pose = t => perf.pose(t, it.doc, it.sources), skin = perf.skinned ? await new Deform(T, perf).scan(pose, lengthOf(it), rateOf(it), async () => true) : [];
  const long = outTime(it.doc, from, to).long;
  const thing = prop ? followedThing(T, it, prop, pose, [from, to], rateOf(it), ask.target ? (await read(ask.target.path)).root : null, ask.target) : null, roots = [...(thing ? [prop.model] : []), ...(thing?.target ? [thing.target.root] : [])];
  if (thing) found.push(...thing.marks.filter(m => m.to >= from && m.from <= to));
  const film = inVideo(it), face = it.sources.face, stance = it.doc.stance && it.stance ? saysStance(it.stance, it.doc.stance) : '';
  const report = {
    clip: { name: it.doc.title, seconds: round(long), fps: rateOf(it), frames: Math.round(long * rateOf(it)) + 1, ...(it.doc.tempo?.length ? { tempo: it.doc.tempo.map(s => ({ from_frame: Math.round(s.from * rateOf(it)), to_frame: Math.round(s.to * rateOf(it)), rate: s.rate })), made_seconds: round(to - from) } : {}), ...(it.doc.range ? { piece_of_movement: { from_frame: Math.round(from * rateOf(it)), to_frame: Math.round(to * rateOf(it)), whole_seconds: round(lengthOf(it)) } } : {}), repeats: Boolean(it.doc.range ? it.doc.seam : perf.cyclic), ...(film ? { video_start_s: round(film(0)) } : {}), ...(motion.clips.length > 1 ? { clips_of_the_motion_file: motion.clips.map(c => c.name) } : {}) },
    carried: Boolean(it.sources.base.carried),
    ...(paces(it, from, to)), body: does(it),
    like_video: it.like ? round(likeness(it.like)) : null,
    done: { stance, feet_held: standing.map(p => ({ limb: p.limb, from_frame: Math.round((p.at + p.fadeIn) * rateOf(it)), to_frame: Math.round((p.at + p.len - p.fadeOut) * rateOf(it)) })), ...(ask.steps ? { steps_made: steps.map(s => ({ limb: s.limb, from_frame: Math.round(s.from * rateOf(it)), to_frame: Math.round(s.to * rateOf(it)), high_cm: round(s.high * 100, 1) })) } : {}), ...(ask.weight ? { weight_set_right: [...askew, ...heavy].map(m => told(m, it)).map(m => ({ what: m.what, from_frame: m.from_frame, to_frame: m.to_frame })) } : {}), ...(arcEdits.length ? { arcs: arcEdits } : {}), ...(blendEdits.length ? { blends: blendEdits } : {}), ...(limitEdits ? { limits: limitEdits } : {}), ...(balanceEdits ? { auto_balance: balanceEdits } : {}), ...(apart ? { set_apart: apart } : {}), ...(volumeEdits ? { volume: volumeEdits } : {}), above_floor: Boolean(it.doc.floor), face_channels: face ? perf.canPlay(face) : 0, ...(worn ? { face: worn } : {}), ...(face ? { face_measured: seen ? 'как видит распознаватель, так же на экране' : 'по поверхности; точнее станет, когда персонажа с лицом один раз откроют на экране' } : {}), by_hand: Boolean(ask.assembly || ask.edits), ...(borrowed.length ? { from_other_clip: borrowed } : {}) },
    ...(piece ? { piece } : {}), ...(thing ? { prop: { file: basename(ask.prop.path), ...thing.report } } : {}), ...(thing?.target ? { target: { file: basename(ask.target.path), ...thing.target.report } } : {}),
    findings: found.map(m => told(m, it)), hints: it.hints.filter(m => m.to >= from && m.from <= to).map(m => toldHint(m, it)), ...(it.meant?.length ? { called_meant: it.meant.map(m => told(m, it)) } : {}), surface: skin.filter(m => m.to >= from && m.from <= to).map(m => told(m, it)),
    // last, for whoever writes corrections: the names of the bones by the parts of the body
    character: { name: who.name, height: round(perf.height), skin: perf.skinned, shapes: perf.shapes.size, by_itself: autosFor(perf).map(a => a.id), ...(perf.shapes.size ? { feelings: FEELINGS.map(f => f.id) } : {}), bones: Object.fromEntries(perf.rig.parts.map(p => [p.id, p.bones.map(i => perf.names[i]).join(' ')])) },
  };
  say(0.75, 'Записываю клип');
  const made = bake(it, ask.title || '');
  if (volumeEdits) volumeEdits.targets = [...new Set((made.baked.volume || []).flatMap(p => p.names))];
  const body = made.own ? readFileSync(who.path) : null;
  writeFileSync(join(ask.out, 'clip.glb'), Buffer.from(await toBytes(fileOf(made, body && body.buffer.slice(body.byteOffset, body.byteOffset + body.byteLength)))));
  report.touched_bones = made.touched.size;
  say(0.85, 'Рисую кадры');
  report.pictures = pictures(T, it, ask, ...(piece ? [Math.max(from, piece.at - 0.4), Math.min(to, piece.to + 0.4)] : [from, to]), roots, thing?.shown);  // a piece is looked at with its neighbours
  if (volumeEdits?.settings.psd === true) {
    volumeEdits.frames = report.pictures.shots.map(({ frame, time, volume }) => ({ frame, time, joints: volume || [] }));
  }
  if (ask.reel) try { report.reel = reel(T, it, ask, from, to, roots, done => { if (process.uptime() > ask.reel_until) throw new Error('клип длинный, на него не хватило времени'); say(0.86 + 0.06 * done, 'Рисую видео'); }); } catch (e) { report.reel = { failed: e.message }; }  // the clip is made: it is not lost for want of a film
  writeFileSync(join(ask.out, 'report.json'), `${JSON.stringify(report, null, 1)}\n`);
  say(0.92, `Замечаний: ${report.findings.length}`);
}

working(main);
