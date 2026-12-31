// How many times a video shows its figure. On a plain ground the columns of a picture that differ from its border are
// figures; two of a like height side by side are one figure from the front and from the side. The same rule as `figures`
// in video_points.py, which does the capture: what this page promises is what the program then finds.
const PLAIN = 12, OTHER = 28;

/** Spans of the figures, left to right: [[from, to, high], …] in pixels of the picture. `data` is RGBA. */
export function figures(data, width, height) {
  const at = (x, y, c) => data[(y * width + x) * 4 + c], rim = Math.max(2, Math.round(width / 100)), border = [];
  for (let y = 0; y < height; y += 1) for (let x = 0; x < width; x += 1) if (y < rim * 1.5 || x < rim || x >= width - rim) border.push(y * width + x);
  const middle = list => list.sort((a, b) => a - b)[list.length >> 1];
  const ground = [0, 1, 2].map(c => middle(border.map(i => data[i * 4 + c])));
  if (middle(border.flatMap(i => [0, 1, 2].map(c => Math.abs(data[i * 4 + c] - ground[c])))) > PLAIN) return [];
  const other = (x, y) => [0, 1, 2].some(c => Math.abs(at(x, y, c) - ground[c]) > OTHER);
  const spans = [];
  let start = -1;
  for (let x = 0; x <= width; x += 1) {
    let count = 0;
    if (x < width) for (let y = 0; y < height; y += 1) if (other(x, y)) count += 1;
    if (count > Math.max(1, height / 250)) { if (start < 0) start = x; continue; }
    if (start < 0) continue;
    if (spans.length && start - spans.at(-1)[1] < width * 0.012) spans.at(-1)[1] = x; else spans.push([start, x]);
    start = -1;
  }
  return spans.map(([a, b]) => {
    let top = height, low = 0, much = 0;
    for (let y = 0; y < height; y += 1) for (let x = a; x < b; x += 1) if (other(x, y)) { much += 1; top = Math.min(top, y); low = Math.max(low, y); }
    return { from: a, to: b, top, low, high: low - top + 1, much };
  });
}

/** The two views of one figure, left to right, or null. A prop or a shadow beside a figure is not one. */
export function bothViews(data, width, height) {
  const found = figures(data, width, height), most = Math.max(0, ...found.map(f => f.much));
  const whole = found.filter(f => f.much > most * 0.3).sort((a, b) => b.much - a.much).slice(0, 2);
  return whole.length === 2 && Math.min(whole[0].high, whole[1].high) > 0.6 * Math.max(whole[0].high, whole[1].high) ? whole.sort((a, b) => a.from - b.from) : null;
}
export const twoViews = (data, width, height) => Boolean(bothViews(data, width, height));

/** The part of the picture a view is ever in, [x, y, wide, high] in shares of it, with some room around. */
export function roomOf(list, width, height) {
  const low = Math.min(...list.map(f => f.from)), high = Math.max(...list.map(f => f.to)), top = Math.min(...list.map(f => f.top)), foot = Math.max(...list.map(f => f.low)), pad = 0.15 * (foot - top);
  const x = Math.max(0, low - pad), y = Math.max(0, top - pad);
  return [x / width, y / height, (Math.min(width, high + pad) - x) / width, (Math.min(height, foot + pad) - y) / height];
}

/** The length of an open video. One written by a browser (a camera) does not name it until it is wound to its end. */
export function lengthOf(v) {
  if (Number.isFinite(v.duration)) return Promise.resolve(v.duration);
  return new Promise((done, fail) => {
    const wait = setTimeout(() => end(null), 8000), was = v.onseeked;
    const end = s => { clearTimeout(wait); v.removeEventListener('durationchange', see); v.onseeked = s ? was : null; if (s) done(s); else fail(new Error('ролик не говорит своей длины')); };
    let there = false;  // the word of this winding must not be taken for that of the next one
    const see = () => { if (there && Number.isFinite(v.duration)) end(v.duration); };
    v.onseeked = () => { there = true; see(); };
    v.addEventListener('durationchange', see);
    v.currentTime = 1e7;
  });
}

/** Length of a video, whether it shows its figure twice (looked at in several places, most of them have to agree) and, if
 *  so, where each of the views is, left to right (`roomOf`). */
export function readVideo(url, doc = document, places = [0.02, 0.35, 0.7]) {
  return new Promise((done, fail) => {
    const v = doc.createElement('video'), c = doc.createElement('canvas');
    const end = r => { v.removeAttribute('src'); v.load(); done(r); };
    let k = 0, whole = 0;
    const both = [];
    v.preload = 'auto'; v.muted = true;
    const lost = e => { v.onerror = v.onseeked = null; v.removeAttribute('src'); v.load(); fail(e); };
    v.onerror = () => lost(new Error('ролик не читается'));
    v.onloadeddata = () => { c.width = 288; c.height = Math.max(1, Math.round(288 * v.videoHeight / Math.max(1, v.videoWidth))); lengthOf(v).then(s => { whole = s; v.currentTime = whole * places[0]; }, lost); };
    v.onseeked = () => {
      const g = c.getContext('2d', { willReadFrequently: true });
      g.drawImage(v, 0, 0, c.width, c.height);
      const seen = bothViews(g.getImageData(0, 0, c.width, c.height).data, c.width, c.height);
      if (seen) both.push(seen);
      k += 1;
      if (k < places.length) { v.currentTime = whole * places[k]; return; }
      const two = both.length > places.length / 2;
      end({ seconds: whole, two, views: two ? [0, 1].map(i => roomOf(both.map(b => b[i]), c.width, c.height)) : null });
    };
    v.src = url;
  });
}
