// A character is tried in movement before it goes to a game (V-143): node moves_cli.mjs request.json
// The request: { model, out, glb, lend: 'auto' | 'none' | a set, sets: {id: {title, path, clips: [[name in the file, name for a game, words]]}},
// motions: [path], tile: [wide, high] }. Movements of a ready figure and of files the person gave are carried onto this skeleton, their feet
// are held, one that walks away is made to go in place, and they are written into ``glb`` beside those the character has. Everything it can do
// then is looked over: do its feet stand, does its skin hold, what swings by itself. Written: report.json and the pictures for a sheet.
import { copyFileSync, readFileSync, writeFileSync } from 'node:fs';
import { basename, extname, join } from 'node:path';
import { T, open, round, say, toBytes, working } from './bench_node.mjs';
import { BAD, album, keep, viewAt, writeAlbum } from './poses_cli.mjs';
import { drawn } from './raster.mjs';
import { usualSprings } from './ui/bench/alive.mjs';
import { Deform } from './ui/bench/deform.mjs';
import { putClip } from './ui/bench/glb.mjs';
import { Performer } from './ui/bench/performer.mjs';
import { CLIP_WORDS, bake, clipTitle, clipWords, frozenParts, holdFeet, inspect, lay, lengthOf, rateOf } from './ui/bench/take.mjs';

const SAMPLES = 24;        // moments of a movement the skin is looked at
const PHASES = 6;          // pictures of one movement
const FEW = 6;             // movements that go into the sheet and whose skin is looked over: a character of a game may have dozens
const AWAY = 0.4;          // parts of the height: a cycle that goes further has a road of its own
const OFF = 0.06;          // parts of the height: so far a foot slides or sinks in movements of a finished game
const JERK = 45;           // degrees in one frame: a quick arm of a finished game turns as much

/** How many bones a clip moves: a nod stirs two of them, a walk nearly all. */
const stirred = clip => new Set(clip.tracks.filter(t => { const n = t.getValueSize(); return t.values.some((v, i) => i >= n && Math.abs(v - t.values[i % n]) > 1e-3); }).map(t => t.name.replace(/\.\w+$/, ''))).size;

/** The same clip without its road: an engine moves a character itself, and a page keeps it before the eyes. */
export function inPlace(perf, clip) {
  const { hips } = perf.rig, name = perf.bones[hips]?.name, track = clip.tracks.find(t => t.name === `${name}.position`);
  if (!track || clip.duration < 0.2) return clip;
  const from = track.values.slice(0, 3), to = track.values.slice(-3), local = perf.toLocal[hips], way = new T.Vector3(...to.map((v, k) => v - from[k]));
  if (local) way.applyMatrix3(local.clone().invert());
  way.y = 0;
  if (way.length() < AWAY * perf.height) return clip;
  if (local) way.applyMatrix3(local);
  const out = clip.clone(), own = out.tracks.find(t => t.name === track.name), last = own.times[own.times.length - 1];
  own.values = own.values.slice();
  own.times.forEach((t, k) => way.toArray().forEach((v, a) => { own.values[k * 3 + a] -= v * t / last; }));
  return out;
}

/** The set of movements for a body: four legs, a beast on two or a person. '' — it has nothing to walk with. */
export function setFor(perf) {
  if (perf.onFour) return 'dog';
  const { legL, legR } = perf.rig.limbs;
  return !legL || !legR ? '' : perf.rig.parts.some(p => p.id === 'tail' && p.bones.length) ? 'fox' : 'man';
}

/** One clip laid on the figure: a lent one is put upright and its feet are held; ``round_`` — it goes round, so its end is brought to its beginning. */
function laid(it, file, clip, round_) {
  const own = file === it.file;
  lay(T, it, file, own ? clip : inPlace(file.perf ||= new Performer(T, file.root), clip));
  if (own) return inspect(it);
  if (round_) { it.doc.seam = true; it.perf.cyclic = true; }
  return holdFeet(it).found;
}

/** The findings a person should look at, each with its moment. In the walk and the run of characters accepted in a finished game the skin of an
 *  armpit or a knee is pressed as far as here, so a press is told of only when it is over ``BAD``, and what is torn is what is stretched. How a
 *  movement of the character itself was made is not judged anew: only a foot that goes far off is told of. */
export async function lookedOver(it, deform, found, { source, title }, skin) {
  const lent = source !== 'own', h = perf => perf.height * 100, near = m => m.kind === 'through' && m.into === m.limb, far = m => m.value > (lent ? 0 : OFF * h(it.perf));
  const marks = found.filter(m => (m.kind === 'slide' || m.kind === 'sink' ? far(m) : lent && !near(m) && (m.kind === 'through' || (m.kind === 'jump' && m.unit === '°' && m.value > JERK))))
    .map(m => ({ kind: m.kind === 'slide' || m.kind === 'sink' ? 'feet' : 'joint', text: m.text, title: m.kind === 'jump' ? `Рывок: ${partOf(it.perf, m.part).toLowerCase()}` : m.text, part: m.part || m.limb || '', at: round(m.when ?? (m.from + m.to) / 2), over: round(m.value / m.limit, 2), mood: 'warn' }));
  return skin ? [...marks, ...await skinMarks(it.perf, deform, t => it.perf.pose(t, it.doc, it.sources), lengthOf(it), SAMPLES)] : marks;
}

/** Where the skin is torn or pressed while ``pose(t)`` puts the figure through ``long`` seconds: the worst of every part of the body. */
export async function skinMarks(perf, deform, pose, long, samples) {
  const worst = new Map();
  for (const m of await deform.scan(pose, long, samples / long, async () => true)) {
    const torn = (m.all.stretch?.over || 0) >= BAD, over = torn ? m.all.stretch.over : m.over;
    if (over < BAD || worst.get(m.part)?.torn > torn || (worst.get(m.part)?.torn === torn && worst.get(m.part).over >= over)) continue;
    worst.set(m.part, { ...m, torn, over, when: torn ? m.all.stretch.when : m.when });
  }
  return [...worst.values()].sort((a, b) => b.torn - a.torn || b.over - a.over).map(m => ({ kind: 'skin', text: m.text, title: `${partOf(perf, m.part)}: кожа ${m.torn ? 'растянута' : 'сминается'}`, part: m.part, at: round(m.when), over: round(m.over, 2), mood: m.torn ? 'bad' : 'warn' }));
}
const partOf = (perf, id) => perf.rig.parts.find(p => p.id === id)?.title || 'Тело';

/** A baked clip with only what moves in it: a bone that stays as it was made needs no track, and one that only turns no way. */
function lean(perf, baked) {
  const still = (list, size, rest, far) => { for (let f = 0; f < list.length; f += size) for (let k = 0; k < size; k += 1) if (Math.abs(list[f + k] - rest[k]) > far) return false; return true; };
  const turned = (list, rest) => { const q = new T.Quaternion(); for (let f = 0; f < list.length; f += 4) if (q.fromArray(list, f).angleTo(rest) > 1e-3) return true; return false; };
  return { ...baked, shapes: [], tracks: baked.tracks.flatMap(t => {
    const i = perf.byName.get(t.name), { p, q } = perf.rest[i], goes = !still(t.translation, 3, p.toArray(), 1e-5 * Math.max(1, p.length()));
    return goes || turned(t.rotation, q) ? [{ name: t.name, rotation: t.rotation, ...(goes ? { translation: t.translation } : {}) }] : [];
  }) };
}

const list = words => words.map((w, i) => (i ? w.toLowerCase() : w)).join(', '), within = title => (Object.values(CLIP_WORDS).includes(title) ? title.toLowerCase() : `«${title}»`);
/** What is told of it all, in the order a person looks. */
function rowsOf({ clips, swings, shapes, set, two }) {
  const row = (id, title, value, state = 'ok', note = '') => ({ id, title, value, state, note }), of = kind => clips.flatMap(c => c.marks.filter(m => m.kind === kind).map(m => ({ ...m, clip: within(c.title) })));
  const told = marks => { const by = new Map(); for (const m of marks) by.set(m.title, [...new Set([...(by.get(m.title) || []), m.clip])]); return [...by].slice(0, 3).map(([title, where]) => `${title} (${where.join(', ')})`).join('. '); };
  const feet = of('feet'), skin = of('skin'), joints = of('joint'), torn = skin.filter(m => m.mood === 'bad'), lent = clips.filter(c => c.source === 'lent');
  return [
    row('clips', 'Умеет', clips.length ? (clips.length > 6 ? `движений: ${clips.length}` : list(clips.map(c => c.title))) : 'только стоять', clips.length ? 'ok' : 'warn', lent.length ? `Взято у готовой фигуры «${set.title}» и переложено на этот скелет` : ''),
    ...(clips.length ? [row('feet', two ? 'Стопы' : 'Лапы', feet.length ? 'стоят нетвёрдо' : 'стоят твёрдо', feet.length ? 'warn' : 'ok', told(feet)),
      row('skin', 'Кожа в движении', torn.length ? 'рвётся' : skin.length ? 'местами сминается' : 'держится', torn.length ? 'bad' : skin.length ? 'warn' : 'ok', told(torn.length ? torn : skin)),
      ...(joints.length ? [row('joints', 'Руки и ноги', 'есть замечания', 'warn', told(joints))] : [])] : []),
    row('swings', 'Качается само', swings.length ? list(swings.map(s => s.title)) : 'нечему', 'ok', swings.length ? '' : 'Хвост, уши и волосы качаются, когда у них есть свои кости'),
    row('face', 'Лицо', shapes ? `${shapes} форм` : 'без мимики', shapes ? 'ok' : 'warn', shapes ? '' : 'Выражения показать нечем: сделайте шаг «Лицо»')];
}

export async function tried(ask) {
  say(0.04, 'Открываю персонажа');
  const file = await open(ask.model), perf = new Performer(T, file.root), it = { file, perf }, deform = new Deform(T, perf), out = [], pages = [];
  if (perf.rig.hips < 0) throw new Error('У модели не нашёлся скелет: сначала сделайте шаг «Скелет»');
  perf.setJoints(ask);
  const own = file.clips.map(clip => ({ file, clip, name: clip.name, title: clipWords(clip.name), source: 'own' })), wanted = ask.lend === 'auto' ? (own.length ? 'none' : setFor(perf)) : ask.lend, set = ask.sets[wanted];
  if (ask.lend === 'auto' && !own.length && !wanted) say(0.05, 'У этого тела нет двух или четырёх ног: готовых движений для него нет');
  const todo = [...own], taken = new Set(own.map(c => c.name.toLowerCase())), notes = [];
  const add = one => { let name = one.name, n = 2; while (taken.has(name.toLowerCase())) name = `${one.name} ${n++}`; taken.add(name.toLowerCase()); todo.push({ ...one, name }); };
  if (set) {
    const from = await open(set.path);
    for (const [inside, name, title] of set.clips) if (taken.has(name)) notes.push(`«${title}» у персонажа уже есть: готовое не добавлено`); else add({ file: from, clip: from.clips.find(c => c.name === inside), name, title, source: 'lent' });
  }
  for (const path of ask.motions || []) {
    const from = await open(path), plain = basename(path, extname(path));
    if (!from.clips.length) throw new Error('В файле с движением нет ни одного движения: выберите другой');
    for (const clip of from.clips) { const name = /^(take ?0*1|mixamo\.com|animation|clip|armature(action)?)$/i.test(clipTitle(clip.name)) && from.clips.length === 1 ? 'motion' : clipTitle(clip.name) || plain; add({ file: from, clip, name, title: name === 'motion' ? 'Своё движение' : clipWords(name), source: 'given' }); }
  }
  let bytes = null;
  const look = drawn([perf.root]), view = viewAt(perf, 35), shown = [...todo.filter(c => c.source !== 'own'), ...own].slice(0, FEW);
  for (const [n, one] of todo.entries()) {
    say(round(0.08 + 0.72 * n / todo.length, 2), `${one.source === 'own' ? 'Смотрю' : 'Перекладываю'}: ${one.title.toLowerCase()}`);
    const found = laid(it, one.file, one.clip, one.source === 'lent'), near = shown.includes(one), marks = await lookedOver(it, deform, found, one, near), long = lengthOf(it);
    if (one.source !== 'own') {
      if (it.sources.base.matched < Math.min(8, Math.ceil(stirred(one.clip) / 2))) throw new Error(`Движение «${one.title}» не подошло к этому скелету: общих костей слишком мало`);
      bytes = await toBytes(putClip(bytes || bufferOf(ask.model), lean(perf, bake(it, one.name).baked), { name: one.name, touched: new Set(perf.names), among: true, shapesTouched: false, note: { ...(it.pace > 0.05 ? { speed_m_s: round(it.pace, 2) } : {}), ...(perf.cyclic ? { loop: true } : {}) } }));
    }
    out.push({ name: one.name, title: one.title, source: one.source, seconds: round(long, 2), fps: rateOf(it), repeats: Boolean(perf.cyclic), ...(it.pace > 0.05 ? { speed: round(it.pace, 2) } : {}), looked: near, marks });
    if (near) {
      const { physics, parts } = usualSprings(T, perf, frozenParts(it).map(p => p.id));
      if (parts.length) { it.doc.physics = physics; perf.enliven(it.doc, it.sources, long); }
      pages.push(Array.from({ length: PHASES }, (_, k) => { perf.pose(long * k / (perf.cyclic ? PHASES : PHASES - 1), it.doc, it.sources); return keep(look); }));
      Object.assign(perf, { springs: null });
    }
  }
  if (bytes) writeFileSync(ask.glb, Buffer.from(bytes)); else copyFileSync(ask.model, ask.glb);
  const { parts } = usualSprings(T, perf), swings = parts.map(p => ({ id: p.id, title: p.title, bones: p.bones.length }));
  const rows = rowsOf({ clips: out, swings, shapes: perf.shapes.size, set, two: !perf.onFour });
  const report = { on_four: perf.onFour, height: round(perf.height), lent: set ? wanted : '', set: set?.title || '', clips: out, swings, shapes: perf.shapes.size, notes, rows, state: rows.some(r => r.state === 'bad') ? 'bad' : rows.some(r => r.state === 'warn') ? 'warn' : 'ok' };
  if (!pages.length) { perf.bones.forEach((b, i) => { b.position.copy(perf.rest[i].p); b.quaternion.copy(perf.rest[i].q); }); perf.root.updateMatrixWorld(true); pages.push([keep(look)]); }
  return { report, look, pages, view, sheet: { columns: Math.max(...pages.map(p => p.length)), rows: pages.length, clips: shown.map(c => c.name) } };
}
const bufferOf = path => { const b = readFileSync(path); return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength); };

if (process.argv[1]?.endsWith('moves_cli.mjs')) working(async () => {
  const ask = JSON.parse(readFileSync(process.argv[2], 'utf8')), { report, look, pages, view, sheet } = await tried(ask);
  say(0.86, 'Снимаю движения');
  writeAlbum(ask.out, album(look, pages.flat(), [view], ask.tile), sheet);
  writeFileSync(join(ask.out, 'report.json'), JSON.stringify(report));
});
