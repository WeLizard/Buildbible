// «Речь в текст» without the document: the words of a transcript cut into phrases, a phrase he mended given its times
// back, the word under the playing sound. Tested by tests/test_speech_page.mjs.

export const SLOT = 'speech-to-text', TOOL = 'speech-text';
export const MEDIA_FILE = /\.(wav|mp3|ogg|oga|opus|flac|m4a|aac|mp4|webm|mov|mkv)$/i;
const PAUSE = 0.8, LONGEST = 24, SHORTEST = 4;     // seconds of silence, words in a phrase
const ENDS = /[.!?…]["»”)]*$/;

/** The words in phrases: [{from, to, start, end}] — indexes of its words (``to`` past the last) and its time. A phrase ends
 *  where the engine put a line break, at a pause, at the end of a sentence that is not too short, or when it is long. */
export function phrasesOf(words) {
  const out = [];
  let first = 0;
  for (let i = 0; i < words.length; i += 1) {
    const w = words[i], next = words[i + 1], n = i + 1 - first;
    const ends = !next || Boolean(w.after) || next.start - w.end > PAUSE || (ENDS.test(w.word) && n >= SHORTEST) || n >= LONGEST;
    if (ends) { out.push({ from: first, to: i + 1, start: words[first].start, end: w.end }); first = i + 1; }
  }
  return out;
}

const plain = word => word.toLowerCase().replace(/ё/g, 'е').replace(/[^\p{L}\p{N}]+/gu, '');

/** The pairs of the longest common run of two lists of plain words: [[i in a, j in b]]. */
function common(a, b) {
  const n = a.length, m = b.length, len = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i -= 1) for (let j = m - 1; j >= 0; j -= 1) len[i][j] = a[i] && a[i] === b[j] ? len[i + 1][j + 1] + 1 : Math.max(len[i + 1][j], len[i][j + 1]);
  const pairs = [];
  for (let i = 0, j = 0; i < n && j < m;) {
    if (a[i] && a[i] === b[j]) { pairs.push([i, j]); i += 1; j += 1; } else if (len[i + 1][j] >= len[i][j + 1]) i += 1; else j += 1;
  }
  return pairs;
}

/** The words of a phrase after he wrote it anew as ``text``. A word that stayed keeps its time; new ones share the time of
 *  the words they took the place of (or of the gap between their neighbours) by their length. The break after the phrase stays. */
export function retime(old, text, room = null) {
  const said = String(text).split(/\s+/).filter(Boolean);
  if (!said.length || !old.length) return [];
  const start = room?.start ?? old[0].start, end = room?.end ?? old[old.length - 1].end;
  const pairs = common(old.map(w => plain(w.word)), said.map(plain));
  const out = new Array(said.length);
  for (const [i, j] of pairs) out[j] = { word: said[j], start: old[i].start, end: old[i].end };
  // the runs of new words between two kept ones (or the edges)
  const anchors = [[-1, -1], ...pairs, [old.length, said.length]];
  for (let k = 0; k + 1 < anchors.length; k += 1) {
    const [i0, j0] = anchors[k], [i1, j1] = anchors[k + 1];
    if (j1 - j0 <= 1) continue;
    const replaced = old.slice(i0 + 1, i1);
    let a = replaced.length ? replaced[0].start : i0 >= 0 ? old[i0].end : start;
    let b = replaced.length ? replaced[replaced.length - 1].end : i1 < old.length ? old[i1].start : end;
    if (b - a < 0.05 * (j1 - j0 - 1)) { a = i0 >= 0 ? old[i0].end : start; b = Math.max(a, i1 < old.length ? old[i1].start : end); }
    const run = said.slice(j0 + 1, j1), weight = run.reduce((s, w) => s + w.length + 1, 0);
    let at = a;
    run.forEach((w, n) => {
      const span = (b - a) * (w.length + 1) / weight;
      out[j0 + 1 + n] = { word: w, start: round(at), end: round(n === run.length - 1 ? b : at + span) };
      at += span;
    });
  }
  const after = old[old.length - 1].after;
  if (after) out[out.length - 1].after = after;
  return out;
}

const round = x => Math.round(x * 1000) / 1000;

/** The index of the word heard at ``at`` seconds: the last that has begun, -1 before the first. */
export function wordAt(words, at) {
  let lo = 0, hi = words.length - 1, found = -1;
  while (lo <= hi) { const mid = (lo + hi) >> 1; if (words[mid].start <= at + 1e-3) { found = mid; lo = mid + 1; } else hi = mid - 1; }
  return found;
}

/** The base of the names of the files a text is kept in: the recording's name without its ending. */
export const baseName = title => String(title || '').replace(/\.[^.]+$/, '').replace(/[^\p{L}\p{N}_.-]+/gu, '-').replace(/^[-.]+|[-.]+$/g, '').slice(0, 56) || 'speech';

/** The words of a report: only those with a word and times that go forward. */
export function wordsOf(report) {
  const out = [];
  for (const w of report?.words || []) {
    if (typeof w?.word !== 'string' || !w.word.trim() || !Number.isFinite(w.start) || !Number.isFinite(w.end)) continue;
    const one = { word: w.word.trim(), start: w.start, end: Math.max(w.start, w.end) };
    if (w.after === '\n' || w.after === '\n\n') one.after = w.after;
    if (!out.length || one.start >= out[out.length - 1].start) out.push(one);
  }
  return out;
}

/** The recognitions made here, newest first: [{job, title, at, engine, report}]. */
export function madeTexts(jobs) {
  return jobs.filter(j => j.operation === SLOT && j.status === 'preview' && j.outputs?.report).map(j => ({
    job: j.id, at: j.at, engine: j.params?.engine || '', title: j.inputs?.media?.asset || j.inputs?.media?.file || 'Запись',
    report: `jobs/${j.id}/${j.outputs.report.file}`, text: j.outputs.text ? `jobs/${j.id}/${j.outputs.text.file}` : '',
    subtitles: j.outputs.subtitles ? `jobs/${j.id}/${j.outputs.subtitles.file}` : '' }));
}

/** The texts he kept with «Сохранить в проекте», newest first: [{saved, name, at, file, text, subtitles}]. ``name`` is the base the
 *  three files share (``<name>-words``, ``-text``, ``-subtitles``); the words file says which recording it was made of. */
export function savedTexts(assets) {
  const by = new Map(assets.map(a => [a.asset, a]));
  return assets.filter(a => a.asset.endsWith('-words') && /\.json$/i.test(a.file) && by.has(`${a.asset.slice(0, -6)}-text`)).map(a => {
    const name = a.asset.slice(0, -6);
    return { saved: a.asset, name, at: a.log?.[a.log.length - 1]?.at || '', file: a.file,
      text: by.get(`${name}-text`)?.file || '', subtitles: by.get(`${name}-subtitles`)?.file || '' };
  }).sort((x, y) => (y.at > x.at ? 1 : y.at < x.at ? -1 : 0));
}

/** Seconds as the list shows them: 0:07, 12:03, 1:02:03. */
export function stamp(seconds) {
  const s = Math.max(0, Math.floor(seconds)), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, r = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${r}` : `${m}:${r}`;
}
