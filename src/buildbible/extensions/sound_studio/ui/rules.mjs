// «Звуки и музыка» without the document: what is sent to the operations and how their results are told.
// Tested by tests/test_sound_page.mjs.

export const GENERATE = 'sound-fx-generate', EDIT = 'sound-edit';
export const LENGTHS = { effect: { min: 1, max: 30, step: 0.5, start: 3 }, music: { min: 5, max: 120, step: 1, start: 30 } };
export const EDIT_START = { part: 'all', silence: false, hum: false, noise: 'keep', tone: 0, speed: 1, loudness: 'keep', gain: 0, fade_in: 0, fade_out: 0, format: 'wav', rate: 0, channels: 'keep' };
export const SOUND_FILE = /\.(wav|mp3|ogg|oga|opus|flac|m4a|aac|mp4|webm|mov|mkv)$/i;
const say = (x, n = 1) => Number(x).toLocaleString('ru-RU', { maximumFractionDigits: n }).replace('-', '−');

/** The request for takes: by the words alone, or the chosen piece of a recording made anew. */
export function takesOrder(form, piece, seconds) {
  const { min, max } = LENGTHS[form.kind];
  const params = { kind: form.kind, prompt: form.prompt.trim(), takes: form.takes, duration: Math.min(max, Math.max(min, form.duration)) };
  return piece ? { ...params, duration: Math.min(120, Math.max(1, Math.ceil(seconds))), part_from: piece.from, part_to: piece.to } : params;
}

/** Why the takes cannot be asked for yet, or ''. */
export function takesRefusal(form, piece) {
  if (form.prompt.trim().length < 3) return 'Опишите звук: хотя бы одно слово';
  if (piece && piece.to - piece.from < 0.05) return 'Кусок слишком короткий: растяните его';
  if (piece && piece.to - piece.from > 60) return 'Кусок длиннее минуты: сделайте его короче';
  return '';
}

/** The request for the processing: only what differs from «как есть», so that the job says what was asked. */
export function editOrder(form, piece) {
  const out = {};
  for (const [k, v] of Object.entries(EDIT_START)) if (form[k] !== undefined && form[k] !== v) out[k] = form[k];
  if (!piece) delete out.part;
  else if (out.part) Object.assign(out, { part_from: piece.from, part_to: piece.to });
  return out;
}

export function editRefusal(form, piece, seconds) {
  if (!Object.keys(editOrder(form, piece)).length) return 'Выберите, что сделать с записью';
  if (piece && form.part === 'remove' && piece.from < 0.02 && piece.to > seconds - 0.02) return 'Кусок закрывает всю запись: вырезать нечего оставить';
  return '';
}

const form = n => (n === 1 ? 'моно' : n === 2 ? 'стерео' : `каналов: ${n}`);
/** What changed in the recording: [name, before, after] — only the lines that differ. */
export function changes({ before, after }) {
  const rows = [
    ['Длина', `${say(before.seconds, 2)} с`, `${say(after.seconds, 2)} с`],
    ['На слух', before.lufs === null ? 'тише измеримого' : `${say(before.lufs)} LUFS`, after.lufs === null ? 'тише измеримого' : `${say(after.lufs)} LUFS`],
    ['Пик', before.peak === null ? 'тишина' : `${say(before.peak)} дБ`, after.peak === null ? 'тишина' : `${say(after.peak)} дБ`],
    ['Частота', `${say(before.rate, 0)} Гц`, `${say(after.rate, 0)} Гц`],
    ['Каналы', form(before.channels), form(after.channels)],
  ];
  return rows.filter(([, a, b]) => a !== b);
}

/** The recordings made here, newest first: [{job, output, sha, ref, path, at, title}]. ``all``: the jobs their sources are named from. */
export function madeSounds(jobs, all = jobs) {
  return jobs.filter(j => j.status === 'preview' && (j.operation === GENERATE || j.operation === EDIT)).flatMap(j => Object.entries(j.outputs || {}).filter(([, o]) => SOUND_FILE.test(o.file)).map(([output, o]) => ({
    job: j.id, output, sha: o.sha, ref: `job:${j.id}/${output}@${o.sha}`, path: `jobs/${j.id}/${o.file}`, at: j.at, title: titleOf(j, output, all) })));
}

export function titleOf(job, output, all = []) {
  const take = /^take(\d)$/.exec(output || '');
  return take ? `Дубль ${take[1]}: ${job.params.prompt}` : `${sourceOf(job, all) || 'Запись'}, обработка`;
}

/** What a processed recording was made of: a file in work by its name, a take by its description. */
export function sourceOf(job, all = []) {
  const from = (job.inputs && job.inputs.sound) || {}, made = from.job && all.find(j => j.id === from.job);
  if (!made) return from.asset || from.file || '';
  return made.operation === EDIT ? sourceOf(made, all.filter(j => j !== made)) : (made.params && made.params.prompt) || '';
}
