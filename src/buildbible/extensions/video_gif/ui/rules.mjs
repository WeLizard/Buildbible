// «Видео и GIF»: what the page counts by itself — sizes in words, what an order asks for and why it cannot be given yet.
export const TOOL = 'video-gif', OPS = { squeeze: 'video-compress', frames: 'film-frames', gif: 'gif-make' };
export const FILMS = ['.mp4', '.webm', '.m4v', '.mov', '.mkv', '.avi', '.ts', '.flv', '.ogv'], TAKES = [...FILMS, '.gif', '.apng', '.png', '.zip'];
export const MOST = 600, OFTEN = 50;   // pictures in one work and in a second of an animation, as the server allows
export const START = {
  squeeze: { by: 'quality', crf: 23, limit: 10, height: 0, fps: 0, sound: true },
  frames: { height: 0, fps: 0 },
  gif: { of: 'range', height: 480, fps: 12, loop: 0, colors: 256, dither: 'smooth', kind: 'gif' },
};
const HEIGHTS = [2160, 1440, 1080, 720, 480, 360, 240], RATES = [60, 30, 24, 15, 12, 10, 8, 5, 2, 1];
const CODECS = { h264: 'H.264', hevc: 'H.265', av1: 'AV1', vp9: 'VP9', vp8: 'VP8', mpeg4: 'MPEG-4', prores: 'ProRes', gif: 'GIF', apng: 'APNG', mjpeg: 'MJPEG' };
const say = (x, digits = 1) => Number(x).toLocaleString('ru-RU', { maximumFractionDigits: digits });

export const fits = name => TAKES.some(end => name.toLowerCase().endsWith(end));
/** Whether a PNG moves: it says so before its first picture. */
export async function moves(file) {
  const head = new TextDecoder('latin1').decode(await file.slice(0, 262144).arrayBuffer()), at = head.indexOf('IDAT');
  return at < 0 || head.slice(0, at).includes('acTL');
}
export const weight = bytes => (bytes >= 104858 ? `${say(bytes / 1048576, bytes < 10485760 ? 2 : 1)} МБ` : `${say(Math.max(1, bytes / 1024), 0)} КБ`);
/** «0:01,2» — a moment of a film as exact as a person needs to cut it. */
export function moment(seconds) {
  const tenths = Math.round(Math.max(0, seconds || 0) * 10), rest = tenths % 600;
  return `${Math.floor(tenths / 600)}:${String(Math.floor(rest / 10)).padStart(2, '0')},${rest % 10}`;
}
export const codec = name => CODECS[name] || String(name || '').toUpperCase();
/** What stands beside the name of the source. */
export function factsOf(f) {
  return [weight(f.bytes), f.seconds ? moment(f.seconds) : '', `${f.width}×${f.height}`, f.kind === 'film' && f.fps ? (f.uneven ? `в среднем ${say(f.fps)} кадр/с` : `${say(f.fps, 2)} кадр/с`) : '', f.kind !== 'film' && f.count ? `кадров ${f.count}` : '',
    codec(f.codec), f.kind === 'film' ? (f.sound ? 'со звуком' : 'без звука') : ''].filter(Boolean);
}

/** [0, «как есть»] and the usual values below what the source has; the one that is ``chosen`` is always among them, or it would be asked for unseen. */
const among = (usual, chosen, right) => [...new Set([...usual, ...(chosen && right(chosen) ? [chosen] : [])])].sort((a, b) => b - a).map(v => [v, String(v)]);
export const heights = (f, chosen = 0) => { const right = h => !f || h < f.height; return [[0, f ? `Как есть, ${f.height}` : 'Как есть'], ...among(HEIGHTS.filter(right).slice(0, 4), chosen, right)]; };
export function rates(f, mode, chosen = 0) {
  const own = f?.kind === 'film' && f.fps ? f.fps : 0, right = r => (own ? r < own - .01 : r <= 30), usual = RATES.filter(r => right(r) && (mode === 'squeeze' ? r >= 10 : r <= 24)).slice(0, mode === 'squeeze' ? 4 : 7);
  const all = mode === 'squeeze' ? 'Как есть' : 'Каждый кадр', fast = mode === 'gif' && own > OFTEN + .01;
  return [[0, fast ? `Как можно чаще, ${OFTEN}` : own && !f.uneven ? `${all}, ${say(own, 2)}` : all], ...among(usual, chosen, right)];
}
/** How many pictures in a second an animation is really asked for: a faster film gives as many as an animation can show. */
export const paceOf = (mode, fps, f) => (mode === 'gif' && f?.kind === 'film' && (fps || f.fps) > OFTEN ? OFTEN : fps);

/** The whole of a source is asked without its ends: rounded, they would cut its last picture off. */
export const stretchOf = ({ from, to }, long) => ({ from_s: from > .0005 ? Number(from.toFixed(3)) : 0, to_s: long && to < long - .0005 ? Number(to.toFixed(3)) : 0 });
/** How many pictures come out of a stretch. ``delays`` — how long each picture stands, when it is known: of a GIF, of an archive, of a film
 *  whose pictures come at uneven moments. null: not known. */
export function countOf(f, { from, to }, fps, delays = null) {
  const film = f.kind === 'film', every = !fps || (film && f.fps && fps >= f.fps - .01);
  if (!every || (film && !delays)) { const rate = every ? f.fps : fps; return rate && to > from ? Math.max(1, Math.round((to - from) * rate)) : null; }
  if (!delays) return from <= 0 && to >= f.seconds - .001 ? f.count : null;
  let at = 0, n = 0;
  for (const ms of delays) { if (at + ms / 1000 > from + .0005 && at < to - .0005) n += 1; at += ms / 1000; }
  return n;
}

/** What is asked of the operation of a mode. ``set``: the opened pictures {params, frames}, when the animation is made of the ticked ones. */
export function orderOf(mode, form, f, range, set = null) {
  const { height, fps } = form, part = { ...stretchOf(range, f.seconds), height: height < f.height ? height : 0, fps };
  if (mode === 'squeeze') return { ...part, sound: form.sound, ...(form.by === 'limit' ? { max_mib: form.limit } : { crf: form.crf }) };
  if (mode === 'frames') return part;
  const look = { loop: form.loop, kind: form.kind, ...(form.kind === 'gif' ? { colors: form.colors, dither: form.dither } : {}) };
  if (form.of !== 'picks' || !set) return { ...part, ...look };
  const { from_s = 0, to_s = 0, fps: own = 0 } = set.params;
  return { from_s, to_s, fps: own, height: part.height, ...look, picks: picksOf(set.frames) };
}
export const picksOf = frames => frames.flatMap((p, i) => (p.on ? [[i, p.ms]] : []));
/** The second of the source that what was made begins with: of ticked pictures — the moment of the first of them. ``set``: the opened pictures. */
export function beginsAt(params, f, set = null) {
  const from = params.from_s || 0, first = params.picks?.[0]?.[0] || 0;
  if (!first) return from;
  const same = set && ['from_s', 'to_s', 'fps'].every(k => (set.params[k] || 0) === (params[k] || 0));
  return same && set.frames[first] ? set.frames[first].t : from + first / (params.fps || f?.fps || 1);
}

/** Why the work cannot be ordered yet, or ''. */
export function refusalOf(mode, form, f, range, set = null, delays = null) {
  if (!f) return 'Выберите ролик, GIF или архив с кадрами';
  if (mode === 'squeeze') {
    if (f.kind === 'pictures') return 'Из архива с картинками собирается GIF, а не MP4';
    return form.by === 'limit' && !(form.limit >= 1) ? 'Напишите, сколько мегабайт можно' : '';
  }
  if (mode === 'gif' && form.of === 'picks') return !set ? 'Сначала разберите ролик на кадры' : picksOf(set.frames).length ? '' : 'Отметьте хотя бы один кадр';
  if (f.kind === 'film' && !f.seconds) return 'В файле не записано, сколько он длится: сначала сожмите его в MP4';
  const n = countOf(f, range, paceOf(mode, form.fps, f), delays);
  return n > MOST ? `Получится ${n} кадров, а можно до ${MOST}: возьмите отрезок короче или кадры реже` : '';
}

/** «меньше на 79 %», «больше в 1,4 раза» */
export function saving(before, after) {
  if (!before || !after) return '';
  const share = after / before;
  return share < .995 ? `меньше на ${Math.round((1 - share) * 100)} %` : share < 1.05 ? 'столько же' : share < 1.5 ? `больше на ${Math.round((share - 1) * 100)} %` : `больше в ${say(share, 1)} раза`;
}

// ---- the pictures ------------------------------------------------------------------------------------------------------------
export const DELAY = { min: 20, max: 60000 };
/** A delay a GIF can hold: hundredths of a second, and not so short that browsers would slow it down. */
export const delayOf = value => (Number.isFinite(Number(value)) && String(value).trim() ? Math.min(DELAY.max, Math.max(DELAY.min, Math.round(Number(value) / 10) * 10)) : null);
export const lengthOf = frames => frames.reduce((s, p) => s + (p.on ? p.ms : 0), 0) / 1000;
/** Another choice of pictures: 'all', 'none', 'second' (every second one of the ticked). */
export function ticked(frames, what) {
  let n = 0;
  return frames.map(p => ({ ...p, on: what === 'all' || (what === 'second' && p.on && (n += 1) % 2 === 1) }));
}
/** What goes into the archive beside the pictures; ``manifest.json`` lets the archive be opened here again, with the same delays. */
export function papersOf(frames, name, loop = 0) {
  const kept = frames.filter(p => p.on);
  let at = 0;
  const rows = kept.map(p => { const row = { file: `frames/${p.file.split('/').pop()}`, t: Number((at / 1000).toFixed(3)), duration_ms: p.ms }; at += p.ms; return row; });
  return {
    rows,
    manifest: `${JSON.stringify({ source: name, loop, count: rows.length, frames: rows }, null, 1)}\n`,
    timing: `${['file;start_s;duration_ms', ...rows.map(r => `${r.file};${r.t};${r.duration_ms}`)].join('\r\n')}\r\n`,
  };
}

// ---- what was made -----------------------------------------------------------------------------------------------------------------
const OUTPUT = { 'video-compress': 'mp4', 'gif-make': 'gif', 'film-frames': 'report' };
/** The finished works of this tool, the latest first: {job, mode, output, file, path, size, at, source, params, name}. ``source``: a file in
 *  work, or what another work has made. */
export function madeOf(jobs, names = {}) {
  const made_ = given => jobs.find(j => j.id === given.job)?.outputs?.[given.output]?.file.split('/').pop() || '';
  return jobs.flatMap(job => {
    const mode = Object.keys(OPS).find(m => OPS[m] === job.operation), output = OUTPUT[job.operation], made = job.outputs?.[output];
    if (!mode || job.status !== 'preview' || !made) return [];
    const given = job.inputs?.video || {}, source = given.asset ? `${given.asset}@${given.sha}` : given.job ? `job:${given.job}/${given.output}@${given.sha}` : '';
    return [{ job: job.id, mode, output, file: made.file.split('/').pop(), path: `jobs/${job.id}/${made.file}`, folder: `jobs/${job.id}/${made.file.split('/').slice(0, -1).join('/')}`, sha: made.sha, size: made.size || 0, at: job.receipt?.at || job.at, source, name: names[given.asset] || given.asset || made_(given), params: job.params || {} }];
  });
}
