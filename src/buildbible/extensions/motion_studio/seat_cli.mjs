// «Посадить модель на эталон» without a window: node seat_cli.mjs request.json. The skeleton of the standard goes into the model
// (ui/bench/seat.mjs), the file is read again and looked over, and a model that came out otherwise than it went in is not given.
// Request: { model, standard, rules: { model, standard } — what is told of their joints (character_rules.joints_of), out }.
import { readFileSync, writeFileSync } from 'node:fs';
import { basename, extname, join } from 'node:path';

const { T, loadModel, round, say, working } = await import('./bench_node.mjs');
const { Performer } = await import('./ui/bench/performer.mjs'), { lookOver, numbered, seatRig } = await import('./ui/bench/seat.mjs');

const MOST_MM = 1, MOST_DEG = 1;

async function figure(buffer, rules = null) {
  const { root, clips } = await loadModel(`data:application/octet-stream;base64,${Buffer.from(numbered(buffer)).toString('base64')}`, '.glb', rel => `data:,${encodeURIComponent(rel)}`);
  const perf = new Performer(T, root);
  if (rules) perf.setJoints(rules);
  return { buffer, clips, perf, rules };
}

async function read(path, rules, what) {
  if (!['.glb', '.vrm'].includes(extname(path).toLowerCase())) throw new Error(`${what} ${basename(path)}: нужен GLB`);
  const bytes = readFileSync(path), it = await figure(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length), rules);
  if (!it.perf.skinned && what === 'модель') throw new Error(`модель ${basename(path)}: в файле нет сетки, привязанной к костям`);
  if (!Object.keys(it.perf.rig.limbs).length) throw new Error(`${what} ${basename(path)}: рук и ног в скелете не видно; назовите кости в «Правке»`);
  return { ...it, title: basename(path, extname(path)) };
}

working(async () => {
  const ask = JSON.parse(readFileSync(process.argv[2], 'utf8'));
  say(0.1, 'Читаю эталон и модель');
  const standard = await read(ask.standard, ask.rules?.standard, 'эталон'), model = await read(ask.model, ask.rules?.model, 'модель');
  say(0.4, 'Ставлю скелет эталона');
  const { buffer, apart, report } = seatRig(T, standard, model);
  say(0.7, 'Сверяю кожу, клипы и позы');
  const seen = lookOver(T, standard, model, { ...await figure(buffer), apart }), bad = Math.max(seen.rest_mm, seen.clips_mm) * (1 / Math.max(0.1, model.perf.height));
  if (!(bad < MOST_MM * 2)) throw new Error(`кожа сошла с места: в покое на ${round(seen.rest_mm, 2)} мм, в клипах на ${round(seen.clips_mm, 2)} мм. Файл не отдан`);
  if (!(seen.pose_deg < MOST_DEG)) throw new Error(`поза эталона не сошлась: ${seen.pose_at} на ${round(seen.pose_deg, 1)}°. Файл не отдан`);
  writeFileSync(join(ask.out, 'seated.glb'), Buffer.from(buffer));
  writeFileSync(join(ask.out, 'report.json'), JSON.stringify({
    standard: basename(ask.standard), model: basename(ask.model), known: { standard: standard.perf.known.by, model: model.perf.known.by, guessed: standard.perf.known.guessed || model.perf.known.guessed },
    ...report, check: { rest_mm: round(seen.rest_mm), clips_mm: round(seen.clips_mm), pose_deg: round(seen.pose_deg, 2) } }, null, 1));
});
