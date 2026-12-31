// A place on a picture that a person points at with a click or a stroke: what is kept of it and the picture an agent
// gets — the whole view with the place outlined and the place itself close up. Shared by the review board and the bench.
// A stretch of a video is told by several of its frames with their seconds.

export const TONES = { fix: '#f0b24a', drop: '#f0705c', keep: '#57d490' };

/** Where the picture of a <video> or an <img> lies inside its box (object-fit: contain), in the pixels of the window. */
export function pictureRect(node) {
  const r = node.getBoundingClientRect(), own = [node.videoWidth || node.naturalWidth || r.width, node.videoHeight || node.naturalHeight || r.height], k = Math.min(r.width / own[0], r.height / own[1]);
  const width = own[0] * k, height = own[1] * k;
  return { left: r.left + (r.width - width) / 2, top: r.top + (r.height - height) / 2, width, height };
}

export const inside = (r, x, y) => x >= r.left && y >= r.top && x <= r.left + r.width && y <= r.top + r.height;

/** A stroke in pixels of the window as shares of the picture, without needless points; a press without a way is one point. */
export function strokeOf(points, rect, most = 48) {
  const share = p => [Math.min(1, Math.max(0, (p[0] - rect.left) / rect.width)), Math.min(1, Math.max(0, (p[1] - rect.top) / rect.height))].map(v => Math.round(v * 1e4) / 1e4);
  const way = points.slice(1).reduce((s, p, i) => s + Math.hypot(p[0] - points[i][0], p[1] - points[i][1]), 0);
  if (way < 8) return [share(points[0])];
  let kept = points, step = 2;
  do { kept = thin(points, step); step *= 1.5; } while (kept.length > most);
  return kept.map(share);
}

/** Points nearer than `off` pixels to the line between their neighbours are left out (Douglas–Peucker). */
function thin(points, off) {
  if (points.length < 3) return points;
  const [a, b] = [points[0], points[points.length - 1]], dx = b[0] - a[0], dy = b[1] - a[1], long = Math.hypot(dx, dy);
  let far = 0, at = 0;
  points.forEach((p, i) => { const d = long < 1e-6 ? Math.hypot(p[0] - a[0], p[1] - a[1]) : Math.abs(dx * (a[1] - p[1]) - dy * (a[0] - p[0])) / long; if (d > far) { far = d; at = i; } });
  if (far <= off) return [a, b];
  return [...thin(points.slice(0, at + 1), off).slice(0, -1), ...thin(points.slice(at), off)];
}

export function boundsOf(line) {
  const xs = line.map(p => p[0]), ys = line.map(p => p[1]);
  return { x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys) };
}

/** Is it a ring round a place? Then its ends are joined. */
export const closed = line => line.length > 4 && Math.hypot(line[0][0] - line[line.length - 1][0], line[0][1] - line[line.length - 1][1]) < 0.35 * Math.max(boundsOf(line).w, boundsOf(line).h);

/** A stroke round the whole picture: what is said of a frame and of no place on it. */
export const WHOLE = [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]];
export const isWhole = line => line.length > 2 && boundsOf(line).w > 0.98 && boundsOf(line).h > 0.98;

/** Separate strokes of a single remark. Older places have just the first one. */
export const linesOf = spot => [spot.line, ...(spot.extra_lines || [])];

/** The outline of a place for an SVG path; ``points`` in pixels, a click is a ring round its point. */
export const pathOf = (points, ring) => (points.length === 1 ? `M${points[0][0] - 11},${points[0][1]}a11,11 0 1 0 22,0a11,11 0 1 0 -22,0`
  : `M${points.map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join('L')}${ring ? 'Z' : ''}`);
/** Where the number of a place stands: by its upper right side. */
export const pinAt = points => (points.length === 1 ? [points[0][0] + 11, points[0][1] - 11] : points.reduce((a, p) => (p[0] - p[1] > a[0] - a[1] ? p : a)));

function outline(g, line, place, width, colour) {
  const path = () => {
    g.beginPath();
    if (line.length === 1) { const [x, y] = place(line[0]); g.arc(x, y, width * 7, 0, 7); return; }
    line.forEach((p, i) => { const [x, y] = place(p); if (i) g.lineTo(x, y); else g.moveTo(x, y); });
    if (closed(line)) g.closePath();
  };
  g.lineJoin = g.lineCap = 'round';
  path(); g.lineWidth = width * 2.4; g.strokeStyle = 'rgba(8, 14, 18, .75)'; g.stroke();
  path(); g.lineWidth = width; g.strokeStyle = colour; g.stroke();
}

/** The same JPEG in no more than `most` letters, smaller if need be. */
export async function lighter(data, most) {
  if (data.length <= most) return data;
  const picture = await createImageBitmap(new Blob([Uint8Array.from(atob(data.split(',')[1]), c => c.charCodeAt(0))], { type: 'image/jpeg' }));
  const canvas = document.createElement('canvas');
  for (let k = Math.sqrt(most / data.length); k > 0.1; k *= 0.8) {
    canvas.width = Math.round(picture.width * k); canvas.height = Math.round(picture.height * k);
    canvas.getContext('2d').drawImage(picture, 0, 0, canvas.width, canvas.height);
    const out = canvas.toDataURL('image/jpeg', 0.8);
    if (out.length <= most) return out;
  }
  return null;
}

/**
 * The picture for an agent as a JPEG data URL. `source` is a video or a canvas, `cut` the part of it that was the view
 * (its own pixels), `line` the stroke in shares of that part. A place that fills the view needs no second picture.
 */
export function shotOf(source, cut, line, colour = TONES.fix, extraLines = []) {
  const lines = [line, ...extraLines];
  const b = boundsOf(lines.flat()), W = 640, k = Math.min(W / cut.w, 620 / cut.h), w = Math.round(cut.w * k), h = Math.round(cut.h * k);
  const side = Math.max(0.16, Math.max(b.w, b.h * cut.h / cut.w) * 1.7), tall = side * cut.w / cut.h, near = side < 0.55;
  const size = near ? Math.min(h, 560) : 0;
  const canvas = document.createElement('canvas');
  canvas.width = w + (near ? size + 6 : 0); canvas.height = h;
  const g = canvas.getContext('2d');
  g.fillStyle = '#10181e'; g.fillRect(0, 0, canvas.width, canvas.height);
  g.imageSmoothingQuality = 'high';
  g.drawImage(source, cut.x, cut.y, cut.w, cut.h, 0, 0, w, h);
  for (const stroke of lines) outline(g, stroke, p => [p[0] * w, p[1] * h], 2.5, colour);
  if (near) {
    const keep = (at, part) => Math.min(Math.max(0, at - part / 2), Math.max(0, 1 - part)), x = keep(b.x + b.w / 2, side), y = keep(b.y + b.h / 2, tall);
    const pw = Math.min(1, side), ph = Math.min(1, tall), zoom = size / Math.max(pw * cut.w, ph * cut.h);
    g.save(); g.beginPath(); g.rect(w + 6, 0, size, size); g.clip();
    g.drawImage(source, cut.x + x * cut.w, cut.y + y * cut.h, pw * cut.w, ph * cut.h, w + 6, 0, pw * cut.w * zoom, ph * cut.h * zoom);
    for (const stroke of lines) outline(g, stroke, p => [w + 6 + (p[0] - x) * cut.w * zoom, (p[1] - y) * cut.h * zoom], 2, colour);
    g.restore();
  }
  return canvas.toDataURL('image/jpeg', 0.84);
}

/** A whole frame, no larger than an agent needs it. */
export function frameShot(source, w, h) {
  const k = Math.min(1, 960 / w, 960 / h), canvas = document.createElement('canvas');
  canvas.width = Math.round(w * k); canvas.height = Math.round(h * k);
  const g = canvas.getContext('2d');
  g.imageSmoothingQuality = 'high'; g.drawImage(source, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL('image/jpeg', 0.84);
}

/** ``n`` moments of a stretch, its ends among them; ``moment``, the one a place was shown at, takes the place of the nearest one, or stands
 *  before or after them all when it lies outside. */
export function momentsOf([from, to], n, moment = null) {
  const apart = moment !== null && (moment < from || moment > to), many = apart ? n - 1 : n;
  const all = Array.from({ length: many }, (_, i) => from + (to - from) * i / (many - 1));
  if (apart) return moment < from ? [moment, ...all] : [...all, moment];
  if (moment !== null) all[all.reduce((a, t, i) => (Math.abs(t - moment) < Math.abs(all[a] - moment) ? i : a), 0)] = moment;
  return all;
}

const come = (node, name, longest) => new Promise((yes, no) => {
  const wait = setTimeout(() => done(no)(new Error('no answer')), longest), done = act => what => { clearTimeout(wait); node.removeEventListener(name, good); node.removeEventListener('error', bad); act(what); }, good = done(yes), bad = done(no);
  node.addEventListener(name, good); node.addEventListener('error', bad);
});

/** Six frames of a stretch on one sheet, each with its second; the place, when there is one, is outlined on the frame it was shown on.
 *  The film is opened once more for it: the one before the person goes on playing. */
export async function stretchShot(url, stretch, { line = null, extraLines = [], moment = null, colour = TONES.fix, words = t => `${t.toFixed(2)} с`, longest = 6000 } = {}) {
  const video = Object.assign(document.createElement('video'), { muted: true, preload: 'auto', playsInline: true });
  try {
    const ready = come(video, 'loadeddata', longest);
    video.src = url; await ready;
    const { videoWidth: vw, videoHeight: vh } = video, wide = vw >= vh, across = wide ? 3 : 6, W = wide ? 420 : 240, k = Math.min(W / vw, 420 / vh), w = Math.round(vw * k), h = Math.round(vh * k), gap = 4;
    const canvas = document.createElement('canvas');
    canvas.width = across * (w + gap) - gap; canvas.height = 6 / across * (h + gap) - gap;
    const g = canvas.getContext('2d');
    g.fillStyle = '#10181e'; g.fillRect(0, 0, canvas.width, canvas.height); g.imageSmoothingQuality = 'high'; g.font = '600 15px sans-serif'; g.textBaseline = 'middle';
    for (const [i, t] of momentsOf(stretch, 6, line ? moment : null).entries()) {
      const at = Math.min(t, Math.max(0, video.duration - 0.03)), x = i % across * (w + gap), y = Math.floor(i / across) * (h + gap);
      if (Math.abs(video.currentTime - at) > 1e-3) { const there = come(video, 'seeked', longest); video.currentTime = at; await there; }
      g.drawImage(video, x, y, w, h);
      if (line && t === moment) {
        for (const stroke of [line, ...extraLines]) outline(g, stroke, p => [x + p[0] * w, y + p[1] * h], 2.5, colour);
      }
      const said = words(t), long = g.measureText(said).width + 14;
      g.fillStyle = 'rgba(8, 14, 18, .78)'; g.fillRect(x, y, long, 24); g.fillStyle = '#fff'; g.fillText(said, x + 7, y + 13);
    }
    return canvas.toDataURL('image/jpeg', 0.84);
  } finally { video.removeAttribute('src'); video.load(); }
}
