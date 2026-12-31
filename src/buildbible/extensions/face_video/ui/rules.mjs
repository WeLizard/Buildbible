// What the page of «Лицо из видео» counts and says: rows of the line of time, where a face is lively, what it looks like, keys put by
// hand, which track of a video is opened. Plain functions: tested without a browser (tests/test_face_page.mjs).
import { groupOf, HEAD, inOrder, isStill, still, USUAL_SPREAD } from './edit.mjs';

/** The rows: [id, title, what is in it]. A face read off a video has no ears: the reader sees people. */
export const ROWS = [['brows', 'Брови', 'высота и наклон'], ['eyes', 'Глаза', 'моргание, прищур, взгляд'], ['mouth', 'Рот', 'форма и ширина'], ['cheeks', 'Нос и щёки', 'сморщен, надуты'], ['head', 'Голова', 'поворот и наклон']];
export const HEAD_TITLES = { headYaw: 'Поворот', headPitch: 'Вперёд и назад', headRoll: 'К плечу' };
export const HEAD_WHOLE = 30;   // degrees of the head that stand for a face at its full strength
const LIVELY = 0.15, REST = 0.12;

// ---- the courses ----

/** The values of a channel over the frames of a track; of the head — in degrees. */
export function courseOf(track, channel) {
  const head = HEAD.indexOf(channel), from = head < 0 ? track.data : track.head || [], width = head < 0 ? track.channels.length : 3, j = head < 0 ? track.channels.indexOf(channel) : head;
  return Float64Array.from({ length: track.n }, (_, i) => (j < 0 ? 0 : from[i * width + j] || 0));
}
export const channelsOf = (track, group) => (group === 'head' ? (track.head?.length ? HEAD : []) : track.channels.filter(c => groupOf(c) === group));

/** How strong a part of the face is at every frame, and which of its channels is the strongest there: {strength, top, channels}. */
export function lifeOf(track, group) {
  const channels = channelsOf(track, group), all = channels.map(c => courseOf(track, c)), whole = group === 'head' ? HEAD_WHOLE : 1, strength = new Float64Array(track.n), top = new Uint8Array(track.n);
  all.forEach((course, j) => { for (let i = 0; i < track.n; i += 1) { const v = Math.abs(course[i]) / whole; if (v > strength[i]) { strength[i] = v; top[i] = j; } } });
  return { strength, top, channels };
}

/** The stretches where something goes on: [[from, to]] in seconds. Two that stand closer than a blink are one. */
export function spansOf({ strength }, fps) {
  const out = [];
  let from = -1;
  for (let i = 0; i <= strength.length; i += 1) {
    const on = i < strength.length && strength[i] >= LIVELY;
    if (on && from < 0) from = i;
    if (!on && from >= 0) { const last = out.at(-1); if (last && from - last[1] <= REST * fps) last[1] = i; else out.push([from, i]); from = -1; }
  }
  return out.filter(([a, b]) => b - a >= 0.1 * fps).map(([a, b]) => [a / fps, b / fps]);
}

/** The moments a part of the face goes farthest: [{t, c, v}]. A top counts when the course falls from it, and has risen to it, by enough to be seen. */
export function topsOf({ strength, top, channels }, fps) {
  const out = [];
  let high = 0, low = Infinity, rising = true;
  const take = i => { if (strength[i] >= LIVELY) out.push({ t: i / fps, c: channels[top[i]], v: strength[i] }); };
  for (let i = 0; i < strength.length; i += 1) {
    const v = strength[i];
    if (rising) {
      if (v > strength[high]) high = i;
      else if (v < strength[high] - LIVELY) { take(high); rising = false; low = v; }
    } else if (v < low) low = v;
    else if (v > low + LIVELY) { rising = true; high = i; }
  }
  // a face that has not fallen back by the end: its top is told when it has risen to it here
  if (rising && strength.length && strength[high] - Math.min(low, strength[0]) >= LIVELY) take(high);
  return out;
}

/** What the face looks like at a frame, among the ready feelings: {id, title, share} or null when it is calm or looks like none of them. */
export function feelingAt(track, frame, feelings) {
  const width = track.channels.length, near = [-2, -1, 0, 1, 2].map(d => Math.min(track.n - 1, Math.max(0, frame + d))), now = new Map();
  track.channels.forEach((c, j) => { if (!/^eyeLook|^tongue/.test(c)) now.set(c, near.reduce((sum, i) => sum + track.data[i * width + j], 0) / near.length); });
  // a little of everything is the noise of the reader, not a feeling
  for (const [c, v] of now) now.set(c, Math.max(0, v - 0.06));
  const size = values => Math.sqrt(values.reduce((s, v) => s + v * v, 0)), mine = size([...now.values()]);
  if (mine < 0.35) return null;
  let best = null;
  for (const f of feelings) {
    const shapes = Object.entries(f.shapes).filter(([c]) => now.has(c)), share = shapes.reduce((s, [c, v]) => s + v * now.get(c), 0) / (mine * size(shapes.map(e => e[1])) || 1);
    if (share > (best?.share || 0.55)) best = { id: f.id, title: f.title, share };
  }
  return best;
}

/** What the face looks like at every frame: a list of ``feelingAt``. A look that is gone in a moment is not told: the words would only flicker. */
export function feelingsOf(track, feelings, least = 0.25) {
  const out = Array.from({ length: track.n }, (_, i) => feelingAt(track, i, feelings)), short = Math.round(least * track.fps), same = (a, b) => (a?.id || '') === (b?.id || '');
  for (let i = 0, from = 0; i <= out.length; i += 1) {
    if (i < out.length && same(out[i], out[from])) continue;
    if (out[from] && i - from < short) out.fill(from ? out[from - 1] : null, from, i);
    from = i;
  }
  return out;
}

/** The stretches where the reader has not seen the face: [[from, to]] in seconds. What the track says there is no more than a guess. */
export const unseenOf = track => (track?.unseen || []).map(([a, b]) => [a / track.fps, b / track.fps]);
export const isUnseen = (track, frame) => (track?.unseen || []).some(([a, b]) => frame >= a && frame < b);
/** {words, title} for the head of the video, or null when the face was seen all the time. */
export function unseenWords(track) {
  const spans = unseenOf(track), whole = spans.reduce((s, [a, b]) => s + b - a, 0), say = v => v.toLocaleString('ru-RU', { maximumFractionDigits: 1 });
  if (!spans.length) return null;
  return { words: `Не видно лица: ${say(whole)} с`, title: `${spans.map(([a, b]) => `${clock(a)}–${clock(b)}`).join(', ')}. Что делало лицо там, неизвестно: поставьте ключи руками или прочитайте другой ролик. Нажмите — следующий такой отрезок` };
}
/** The next stretch after a moment; after the last one comes the first. */
export const nextUnseen = (track, t) => { const spans = unseenOf(track); return (spans.find(([a]) => a > t + .5 / track.fps) || spans[0] || [null])[0]; };

// ---- channels and their sides ----

/** The channel that goes with this one on the other side of the face, or ''. Two eyes look one way: in with the one, out with the other. */
export function pairOf(channel) {
  if (/^(jaw|mouth)(Left|Right)$/.test(channel) || !/(Left|Right)$/.test(channel)) return '';
  const other = channel.replace(/(Left|Right)$/, s => (s === 'Left' ? 'Right' : 'Left'));
  return /^eyeLook(In|Out)/.test(channel) ? other.replace(/In|Out/, s => (s === 'In' ? 'Out' : 'In')) : other;
}
const LOOKS = { eyeLookInLeft: 'Взгляд вправо', eyeLookOutLeft: 'Взгляд влево' };

/** The channels of a part of the face as the list shows them, the liveliest first: [{c, pair, title, peak}]. ``both``: two sides are one line. */
export function linesOf(track, group, both, titleOf) {
  const channels = channelsOf(track, group), peak = c => courseOf(track, c).reduce((m, v) => Math.max(m, Math.abs(v)), 0), out = [];
  for (const c of channels) {
    const pair = both ? pairOf(c) : '', other = pair && channels.includes(pair) ? pair : '';
    if (other && !c.endsWith('Left')) continue;   // told with its left one
    out.push({ c, pair: other, title: HEAD_TITLES[c] || (other ? LOOKS[c] || titleOf(c.replace(/Left$/, '')) : titleOf(c)), peak: Math.max(peak(c), other ? peak(other) : 0) });
  }
  return out.sort((a, b) => b.peak - a.peak);
}
export const isHead = c => HEAD.includes(c);
/** «62 %», «−12°» */
export const valueWords = (c, v) => (isHead(c) ? `${Math.round(v)}°`.replace('-', '−') : `${Math.round(v * 100)} %`);

// ---- keys ----

const same = (k, c, t, fps) => k.c === c && Math.abs(k.t - t) < 0.5 / fps;
export const keyAt = (edit, c, t, fps) => edit.keys.find(k => same(k, c, t, fps)) || null;
/** A key at a moment: the one that stands there gets the new value. ``pair``: the other side gets it too. */
export function put(edit, { c, t, v, pair = '' }, fps) {
  const names = [c, pair].filter(Boolean), stand = Math.round(t * fps) / fps, spread = keyAt(edit, c, stand, fps)?.spread ?? USUAL_SPREAD;
  const rest = edit.keys.filter(k => !names.some(n => same(k, n, stand, fps)));
  return { ...edit, keys: inOrder([...rest, ...names.map(n => ({ c: n, t: Math.round(stand * 1e4) / 1e4, v: Math.round(v * 1e4) / 1e4, spread }))]) };
}
/** The keys of these channels at a moment go away. */
export const drop = (edit, names, t, fps) => ({ ...edit, keys: edit.keys.filter(k => !names.some(n => same(k, n, t, fps))) });
/** The keys of these channels at a moment get another place, value or reach. */
export function shift(edit, names, t, fps, { to = t, v = null, spread = null }) {
  const moved = edit.keys.filter(k => names.some(n => same(k, n, t, fps))), stand = Math.round(to * fps) / fps, taken = k => moved.some(m => same(k, m.c, stand, fps)) && !moved.includes(k);
  const round = x => Math.round(x * 1e4) / 1e4;
  return { ...edit, keys: inOrder([...edit.keys.filter(k => !moved.includes(k) && !taken(k)), ...moved.map(k => ({ c: k.c, t: round(stand), v: v === null ? k.v : round(v), spread: spread ?? k.spread }))]) };
}
/** A part of the face is made calm, or held from the sliders; the same once more takes it back. */
export const turned = (edit, kind, group) => ({ ...edit, [kind]: edit[kind].includes(group) ? edit[kind].filter(g => g !== group) : ROWS.map(r => r[0]).filter(g => g === group || edit[kind].includes(g)) });

/** The next frame that way where no key of these channels stands: moved by the arrows, a key goes round the others and does not wipe them. */
export function freeFrame(edit, names, t, way, fps, length) {
  for (let to = Math.round(t * fps) + way; to >= 0 && to <= Math.round(length * fps); to += way) if (!names.some(n => keyAt(edit, n, to / fps, fps))) return to / fps;
  return t;
}

/** The changes with the way back: ``put(edit, what)`` — moves of one slider that follow one another are one step, and so is one dragging
 *  («drag-…») however long he holds it. */
export function history(first, now = () => Date.now()) {
  let all = [first], at = 0, last = '', when = 0;
  return {
    get edit() { return all[at]; }, get back() { return at > 0; }, get forth() { return at < all.length - 1; },
    put(edit, what = '') {
      const joined = what && what === last && (what.startsWith('drag-') || now() - when < 1500) && at === all.length - 1 && at > 0;
      all = [...all.slice(0, joined ? at : at + 1), edit].slice(-200); at = all.length - 1; last = what; when = now();
    },
    undo() { if (at > 0) at -= 1; last = ''; }, redo() { if (at < all.length - 1) at += 1; last = ''; },
  };
}

// ---- videos and their tracks ----

/** The videos that stand in the row: the ones with a face read off them or brought here now, the latest work first. */
export function rowOf(videos, brought = []) {
  const at = v => [v.kept?.at || '', v.read?.at || ''].sort().at(-1), here = v => brought.indexOf(v.asset);
  return videos.filter(v => v.read || v.kept || here(v) >= 0).sort((a, b) => (at(b) || '9') < (at(a) || '9') ? -1 : (at(b) || '9') > (at(a) || '9') ? 1 : 0);
}

/** What is opened for a video: ``start`` — how the server is told of it, ``file`` — its track, ``of`` — the revision it was made over,
 *  ``edit`` — the changes it goes on with. A reading newer than the saved track goes on with the changes of the saved one. */
export function openedOf({ read = null, kept = null }) {
  const edit = kept?.edit ? { ...still(), ...Object.fromEntries(Object.entries(kept.edit).filter(([k]) => k !== 'of')) } : still();
  if (read && (!kept || read.at > kept.at)) return { start: `job:${read.job}`, file: read.track, edit, fresh: true };
  if (!kept) return null;
  const [asset, sha] = (kept.edit?.of || '').split('@'), name = kept.file.split('/').pop();
  return { start: `asset:${kept.asset}@${kept.sha}`, file: sha ? `assets/${asset}/revs/${sha}/${name}` : kept.file, last: kept.file, edit, fresh: false };
}

/** The row over the page: videos with work or brought here now and tracks without a video, the latest first: [{key, name, kind, item}]. */
export function tabsOf(shelf, brought = []) {
  const all = rowOf(shelf.videos, brought).map(v => ({ key: v.asset, name: v.name, kind: 'video', item: v })), alone = shelf.tracks.map(t => ({ key: `track:${t.asset}`, name: t.asset, kind: 'track', item: { kept: t } }));
  const at = tab => (tab.kind === 'track' ? tab.item.kept.at : [tab.item.kept?.at || '', tab.item.read?.at || ''].sort().at(-1) || '9');
  return [...all, ...alone].map((tab, i) => [tab, i]).sort(([a, i], [b, j]) => (at(a) < at(b) ? 1 : at(a) > at(b) ? -1 : i - j)).map(([tab]) => tab);
}

/** Whether there is something to save: a reading that is not kept, or changes other than the saved ones. */
export const unsaved = (opened, edit) => Boolean(opened) && (opened.fresh || !sameEdit(edit, opened.edit));
const plain = e => ({ calm: e.calm, gain: e.gain, off: [...e.off].sort(), held: [...e.held].sort(), keys: inOrder(e.keys).map(k => [k.c, k.t, k.v, k.spread]) });
/** Whether two lists of changes do the same, in whatever order they were made. */
export const sameEdit = (a, b) => JSON.stringify(plain(a)) === JSON.stringify(plain(b));
export const untouched = edit => isStill(edit) && !edit.held.length;

// ---- characters and profiles ----

export const extOf = path => (/\.[a-z0-9]+$/i.exec(path)?.[0] || '').toLowerCase();
/** The characters a search leaves: by the name and by the folder. */
export function headsOf(faces, words) {
  const all = words.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return faces.filter(f => all.every(w => `${f.name} ${f.path}`.toLowerCase().includes(w)));
}
/** How much of a track this face can play: [words, 'ok' | 'some', hint]. */
export function playsWords(can, all) {
  if (can >= all * 0.9) return ['Сыграет всю мимику', 'ok', `У персонажа есть ${can} форм из ${all}`];
  return [`Сыграет ${can} форм из ${all}`, can < all * 0.6 ? 'some' : 'ok', 'Остальных форм у этого персонажа нет: в дорожке они сохранятся'];
}
export const profileTitle = asset => asset.replace(/^face-profile-?/, '') || asset;
/** Calibrations that are finished and not kept: the page was closed before they ended. The latest three. */
export function waitingProfiles(jobs, profiles) {
  const known = new Set(profiles.map(p => p.sha));
  return jobs.filter(j => j.operation === 'face-calibrate' && j.status === 'preview' && j.outputs?.profile && !known.has(j.outputs.profile.sha)).slice(0, 3);
}

// ---- words ----

/** «0:01,14» */
export function clock(seconds) {
  const s = Math.max(0, Number.isFinite(seconds) ? seconds : 0) + 1e-6, two = n => String(Math.floor(n)).padStart(2, '0');
  return `${Math.floor(s / 60)}:${two(s % 60)},${two((s % 1) * 100)}`;
}
/** Where a picture stands inside a box that shows the whole of it: {x, y, width, height}. */
export function pictureRect(w, h, width, height) {
  const k = Math.min(w / width, h / height);
  return { x: (w - width * k) / 2, y: (h - height * k) / 2, width: width * k, height: height * k };
}
/** «1080p, 24 к/с» */
export function pictureWords(width, height, fps) {
  const size = !width || !height ? '' : width >= height ? `${height}p` : `${width}×${height}`;
  return [size, fps ? `${Math.round(fps * 100) / 100} к/с`.replace('.', ',') : ''].filter(Boolean).join(', ');
}
/** The marks of an axis over the stretch that is seen: [seconds]. */
export function marksOf(from, to, most = 8) {
  const step = [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300].find(s => (to - from) / s <= most) || 600, out = [];
  for (let t = Math.max(0, Math.ceil(from / step - 1e-6)) * step; t <= to + 1e-6; t += step) out.push(Math.round(t * 1000) / 1000);
  return out;
}
/** The stretch of time that is seen, ``times`` closer round a moment that stays where it is. */
export function closer({ from, to }, length, times, about) {
  const wide = Math.min(length, Math.max(0.5, (to - from) / times)), share = (about - from) / ((to - from) || 1), start = Math.min(length - wide, Math.max(0, about - share * wide));
  return { from: start, to: start + wide };
}
