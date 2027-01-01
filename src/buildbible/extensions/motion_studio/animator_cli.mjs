// «Проверить аниматор игры» without a window and without the engine: node animator_cli.mjs request.json. The animator (its
// graph is read by engine_graph.py) is played on the character case by case (ui/bench/cases.mjs, trial.mjs) with its blends,
// helper bones and correctives. It leaves report.json — the places where a passage or the shape breaks, the worst first —
// clip.glb with a clip of every place, and the pictures of the worst ones for the sheet and the film (take_sheet.py).
import { readFileSync, writeFileSync } from 'node:fs';
import { basename, extname, join } from 'node:path';

const { T, clipOf, open, round, say, toBytes, told, working } = await import('./bench_node.mjs');
const { Performer } = await import('./ui/bench/performer.mjs'), { Deform } = await import('./ui/bench/deform.mjs');
const { bake, guessRate, lay } = await import('./ui/bench/take.mjs'), { putClip, skeletonGlb } = await import('./ui/bench/glb.mjs');
const { graphOfSet } = await import('./ui/bench/states.mjs');
const { clipsOf: playedBy } = await import('./ui/bench/graph.mjs'), { anySources, bonds, casesOf, ownCase, stood, takesFeet } = await import('./ui/bench/cases.mjs'), { FPS, Trial, Unheard, grave, oneAfterAnother } = await import('./ui/bench/trial.mjs');
const { pictures, reel } = await import('./take_pictures.mjs');

const KEPT = 60, SHOWN = 12, TOLD = 6;  // places in the file of clips, places in the pictures, findings told of one place
const KINDS = { arrow: 'переходы по стрелкам', blend: 'середины смешений', call: 'переходы, которые зовёт код', layer: 'слои поверх движения', script: 'свой сценарий' };
const NOT_COVERED = ['физика волос, хвоста и одежды', 'подгонка надетых вещей', 'дотягивание рук и стоп до предметов и земли (IK), наклон корпуса кодом игры', 'клипы и маски, о которых сказано в notes'];

/** The clips of the animator, every file read once. What cannot be read is told by its name, and the states that need it are left out. */
async function clipsOf(graph, paths) {
  const files = new Map(), found = new Map(), lost = [], list = Object.entries(graph.clips);
  for (const [n, [key, c]] of list.entries()) {
    if (n % 10 === 0) say(round(0.05 + 0.1 * n / list.length), `Читаю клипы: ${n} из ${list.length}`);
    const path = paths[key];
    if (c.gone) continue;  // told in the notes of the reader
    try {
      if (!path) throw new Error('файла нет');
      if (!files.has(path)) files.set(path, await open(path));
      const file = files.get(path);
      if (c.number && file.clips.length > 1) throw new Error(`в файле ${file.clips.length} клипов, а какой из них нужен, движок хранит в своём виде`);
      let clip = clipOf(file, c.clip && file.clips.some(x => x.name === c.clip) ? c.clip : c.clip && file.clips.length > 1 ? c.clip : '');
      if (c.frames) { const fps = guessRate(clip), [from, to] = c.frames; if (to > from && (from > 0.5 || to < clip.duration * fps - 0.5)) clip = T.AnimationUtils.subclip(clip, clip.name, Math.round(from), Math.round(to) + 1, fps); }
      found.set(key, { file, clip });
    } catch (e) { lost.push(`${key}: ${e.message}`); }
  }
  return { found, lost };
}

/** The animator without the states none of whose clips is here; an arrow to nowhere goes with its state. A tree that has lost only some of
 *  its clips stays: there is a lot in it to look at beside them. */
function without(graph, found) {
  const gone = [], half = [], out = structuredClone(graph);
  for (const l of out.layers) {
    const lost = s => playedBy(s.motion).filter(k => !found.has(k)), lame = new Set(l.states.filter(s => lost(s).length && lost(s).length === playedBy(s.motion).length).map(s => s.id));
    gone.push(...l.states.filter(s => lame.has(s.id)).map(s => s.name));
    half.push(...l.states.filter(s => !lame.has(s.id) && lost(s).length).map(s => `${s.name} (${lost(s).join(', ')})`));
    l.states = l.states.filter(s => !lame.has(s.id));
    l.states.forEach(s => { s.to = s.to.filter(t => !lame.has(t.to)); });
    l.any = l.any.filter(t => !lame.has(t.to));
    if (lame.has(l.first)) l.first = l.states[0]?.id ?? null;
  }
  out.layers = out.layers.filter((l, n) => !n || l.states.length);
  return { graph: out, gone, half };
}

/** Cases with one and the same trouble are one place: one passage from several moments, passages into one state that break the same way,
 *  wherever they come from, and blends that one clip spoils. The worst of them is shown, of the others it is told where they are. What the
 *  animator does by itself goes first: whether the code of the game calls a state from there nobody but the game knows. */
function placesOf(runs) {
  const by = new Map();
  for (const r of runs) {
    if (!r.found.length) continue;
    const [worst] = r.found, k = r.root ? `root ${r.root}` : [r.layer, r.kind === 'arrow' || r.kind === 'call' ? `→ ${r.states[1]}` : `${r.kind} ${r.title}`, worst.kind].join('|');
    if (!by.has(k)) by.set(k, []);
    by.get(k).push(r);
  }
  return [...by.values()].map(list => { list.sort((a, b) => grave(b.found[0]) - grave(a.found[0])); return { ...list[0], others: list.slice(1) }; })
    .sort((a, b) => (a.kind === 'call') - (b.kind === 'call') || grave(b.found[0]) - grave(a.found[0]));
}
/** The other passages of a place, one line for each: its name and how far over the limit it is at the worst. */
function alsoOf(p) {
  const by = new Map();
  for (const o of p.others) if (!by.has(o.title)) by.set(o.title, { title: o.title, where: o.where, times_over: round(grave(o.found[0]), 2) });
  return [...by.values()].filter(o => o.title !== p.title || p.others.length < 4);
}

async function main() {
  const ask = JSON.parse(readFileSync(process.argv[2], 'utf8')), late = () => process.uptime() > ask.until;
  say(0.02, 'Читаю персонажа');
  const who = await open(ask.character), perf = new Performer(T, who.root), it = { file: who, perf };
  if (perf.rig.hips < 0) throw new Error(`в файле ${who.name} не найден скелет`);
  if (ask.rules) perf.setCorrectives(ask.rules);
  perf.setJoints(ask.rules);
  const whole = ask.graph || graphOfSet(ask.set.slots, s => ({ clip: s.clip }), ask.set.play.fade ?? 0.2), { found, lost } = await clipsOf(whole, ask.files), { graph, gone, half } = without(whole, found);
  if (!found.size) throw new Error(`ни один клип аниматора не прочитан: ${lost.slice(0, 5).join('; ')}`);
  const ties = ask.ties ?? bonds(graph), trial = new Trial(T, it, graph, found, { ways: ask.ways || {}, speeds: ask.speeds || {}, ties, deform: ask.surface && who.skinned ? new Deform(T, perf) : null });
  say(0.15, 'Меряю шаг клипов');
  const haste = trial.gauge();
  const feet = Object.values(perf.rig.limbs).filter(l => l.stands).map(l => perf.names[l.end]), legged = graph.layers.filter((l, n) => n && l.states.some(s => s.motion) && takesFeet(l, feet));
  const all = ask.script ? [ownCase(graph, ask.script)] : casesOf(graph, (s, p) => trial.roundOf(s, p), { fade: ask.fade, ties, only: ask.only || [], feet });
  if (!all.length) throw new Error(`проверять нечего: ни одного состояния со словами ${(ask.only || []).join(', ')}; есть: ${graph.layers.flatMap(l => l.states.map(s => s.name)).join(', ')}`);
  // a case of each kind in turn: when the time runs out, no kind is left unseen
  const lines = Object.keys(KINDS).map(k => all.filter(c => c.kind === k)), order = lines.flatMap(l => l.map((c, n) => ({ c, at: n / l.length }))).sort((a, b) => a.at - b.at).map(x => x.c);
  const runs = [], done = {}, mute = new Map(), began = Date.now();
  for (const [n, c] of order.entries()) {
    if (runs.length && late()) break;
    if (n % 5 === 0) say(round(0.15 + 0.6 * n / order.length), `Проверяю: ${n} из ${order.length}`);
    let played;
    try { played = await trial.run(c); } catch (e) {
      if (!(e instanceof Unheard) || ask.script) throw e;
      mute.set(e.clip, (mute.get(e.clip) || 0) + 1);
      continue;
    }
    const { clip, ...r } = played;
    runs.push({ ...r, clip: r.found.length ? clip : null });
    done[c.kind] = (done[c.kind] || 0) + 1;
  }
  const unheard = [...mute.values()].reduce((a, b) => a + b, 0);
  if (!runs.length) throw new Error(`проверить нечего: в каждом случае звучат клипы, которых стенд сыграть не может: ${[...mute.keys()].join(', ')}`);
  const spent = (Date.now() - began) / 1000, places = placesOf(runs), frame = { doc: { fps: FPS } };
  say(0.78, 'Записываю места');
  const kept = places.slice(0, KEPT);
  let file = kept.length || ask.script ? skeletonGlb(perf.skeleton()) : null;
  const name = (p, n) => `${String(n + 1).padStart(2, '0')} ${p.title}`;
  for (const [n, p] of kept.entries()) {
    lay(T, it, who, p.clip);
    const made = bake(it, name(p, n));
    file = putClip(file, made.baked, { name: made.name, touched: made.touched, among: n > 0 });
  }
  if (ask.script && !kept.length) { lay(T, it, who, (await trial.play(all[0])).clip); const made = bake(it, all[0].title); file = putClip(file, made.baked, { name: made.name, touched: made.touched }); }
  if (file) writeFileSync(join(ask.out, 'clip.glb'), Buffer.from(await toBytes(file)));

  const report = {
    animator: graph.name, fps: FPS, character: { name: who.name, height: round(perf.height), skin: who.skinned, shapes: perf.shapes.size, helper_bones: perf.laws?.bones || 0, corrective_rules: ask.rules?.rules?.length || 0 },
    looked: { clips: trial.clips.size, cases: runs.length, by_kind: Object.fromEntries(Object.entries(done).map(([k, n]) => [KINDS[k], n])), seconds: round(spent, 1),
      ...(unheard ? { unheard: unheard } : {}),
      ...(order.length > runs.length + unheard ? { left_out: order.length - runs.length - unheard, why: `вышло время (${Math.round(ask.until / 60)} мин): сузь список параметром only или дай больше времени` } : {}) },
    assumed: [
      ...Object.entries(ties).map(([k, pair]) => `${k} — длина (${pair.join(', ')}); если в игре иначе, передай ties`),
      haste ? `персонажа по полу везёт код игры: ${haste.y ? `(${haste.x}, ${haste.y})` : haste.x} — метры в секунду, точки дерева совпали с шагом клипов` : 'по полу персонаж идёт со скоростью, которую задают стопы клипов',
      ...(runs.some(r => r.off === 'slope') ? ['на уклоне и лестнице стопы по полу не проверяются: пол там не ровный'] : []),
      ...(runs.some(r => r.off === 'air') ? ['в воздухе стопы по полу не проверяются: тело поднимает код игры'] : []),
      ...(done.call ? [`состояния без стрелок код игры зовёт переходом за ${ask.fade ?? 0.2} с`] : []),
      ...(done.layer ? ['верхние слои включены в полную силу'] : []),
      ...(!ask.script ? graph.layers.filter(l => l.any.length).map(l => `переход из «любого состояния» проверен не из всех, а из этих: ${anySources(l).map(s => s.name).join(', ')} (слой «${l.name}»)`) : []),
      ...[...new Set(graph.layers.flatMap(l => l.states).filter(s => stood(graph, s)).map(s => s.speedBy))].map(k => `${k} — скорость состояний, в аниматоре она начинается с нуля: взята 1`),
      ...(!ask.script && legged.length ? [`слои, которые закрывают и ноги, проверены на стоящем персонаже, а не на ходу: ${legged.map(l => l.name).join(', ')}`] : []),
      ...(ask.graph ? ['смешения, переходы и слои сосчитаны по правилам движка; с ним самим не сверено: записанных им поз нет'] : []),
    ],
    not_covered: NOT_COVERED, notes: [...(graph.notes || []), ...lost, ...(gone.length ? [`не проверены состояния без клипов: ${gone.join(', ')}`] : []),
      ...(half.length ? [`в деревьях не хватает клипов: ${half.join('; ')}`] : []), ...(unheard ? [`пропущено случаев, где звучат клипы, которых стенд сыграть не может: ${unheard} (${[...mute].map(([k, n]) => `${k} — ${n}`).join(', ')})`] : [])],
    clips: [...trial.clips.values()].filter(c => c.found.length).map(c => ({ clip: c.key, findings: c.found.sort((a, b) => grave(b) - grave(a)).slice(0, TOLD).map(m => told(m, { doc: { fps: guessRate(found.get(c.key).clip) } })) })),
    places: places.map((p, n) => ({ n: n + 1, title: p.title, where: p.where, kind: p.kind, layer: graph.layers[p.layer].name, states: p.states, parameters: p.params, clips: p.heard, ...(n < KEPT ? { clip: name(p, n) } : {}),
      ...(p.why ? { why: p.why } : {}), times_over: round(grave(p.found[0]), 2), findings: p.found.slice(0, TOLD).map(m => told(m, frame)), ...(p.found.length > TOLD ? { more: p.found.length - TOLD } : {}), ...(p.others.length ? { also: alsoOf(p), cases: p.others.length + 1 } : {}) })),
  };
  const shown = kept.slice(0, SHOWN);
  if (shown.length || ask.script) {
    say(0.84, 'Рисую худшие места');
    const clips = shown.length ? shown.map(p => p.clip) : [(await trial.play(all[0])).clip], line = oneAfterAnother(T, perf, clips), long = line.clip.duration;
    lay(T, it, who, line.clip);
    it.doc.fps = FPS;
    const worst = shown.map((p, n) => line.from[n] + Math.min(p.seconds, Math.max(0, p.found[0].when ?? (p.found[0].from + p.found[0].to) / 2)));
    report.pictures = pictures(T, it, { out: ask.out, moments: Math.max(2, shown.length || 6), row: 300, closeup: '', floor: true }, 0, long, [], worst);
    // on the sheet a moment is called by the number of its place, in the film by the place and the frame of it the findings name
    const called = (s, whole) => { const n = line.from.findLastIndex(x => Math.round(x * FPS) <= s.frame); if (shown.length) s.label = whole ? String(n + 1) : `${n + 1}:  ${s.frame - Math.round(line.from[n] * FPS)}`; };
    report.pictures.shots.forEach(s => called(s, true));
    shown.forEach((_, n) => { report.places[n].in_film = [Math.round(line.from[n] * FPS), Math.round((line.from[n] + clips[n].duration) * FPS)]; report.places[n].on_sheet = Math.round(worst[n] * FPS); });
    try { report.reel = reel(T, it, { out: ask.out, reel: ask.reel, cuts: line.from }, 0, long, [], part => { if (process.uptime() > ask.until + 240) throw new Error('на него не хватило времени'); say(round(0.86 + 0.06 * part), 'Рисую видео'); }); report.reel?.shots.forEach(s => called(s, false)); if (report.reel && shown.length) report.reel.note = 'в углу номер места и кадр в нём, как в замечаниях'; } catch (e) { report.reel = { failed: e.message }; }
  }
  writeFileSync(join(ask.out, 'report.json'), `${JSON.stringify(report, null, 1)}\n`);
  say(0.92, `Мест: ${places.length}`);
}

working(main);
