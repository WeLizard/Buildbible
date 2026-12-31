import { common } from './facelang.mjs';

// The face of a movement: a track of shape values over time. It comes from a file of its own (a face video) or lies in
// the clip together with the body (`extras.face` of the scene: a video that was read whole). No page and no scene here.

/** A track that can be played, or null. */
export function goodTrack(track) {
  if (!track || !Array.isArray(track.channels) || !track.channels.length || !Array.isArray(track.data)) return null;
  const n = Math.floor(track.data.length / track.channels.length);
  return n > 0 && track.fps > 0 ? { ...track, n } : null;
}

/** The face that came with the body in one clip. */
export const faceInside = root => goodTrack(root?.userData?.face);

/** How the doc names the face it plays. `inside`: the track lies in the clip file itself. */
export const faceItem = (src, track, duration, at = 0) => ({ src, at, len: Math.min(duration - at, track.n / track.fps), from: 0, fadeIn: src.inside ? 0 : 0.1, fadeOut: src.inside ? 0 : 0.1,
  head: /^camera|\+ camera/.test(track.source || '') ? 1 : 0 });  // a face played before a camera brings its head along; a video of the whole body has it in the body

export const OF_LIPS = /^(mouth|jaw|tongue|cheekPuff)/;
/**
 * One face out of two: the lips, the jaw and the voice of `lips`, the brows, the eyes and the turn of the head of `upper`.
 * A voice tells the lips better than a camera, a camera tells the rest better than a voice. `shift`: `upper` begins so
 * many seconds later than `lips`.
 */
export function joined(lips, upper, shift = 0) {
  const { n, fps } = lips, channels = [...new Set([...lips.channels, ...upper.channels])], at = (track, f) => { const x = Math.min(track.n - 1, Math.max(0, (f / fps - (track === upper ? shift : 0)) * track.fps)), a = Math.floor(x); return [a, Math.min(track.n - 1, a + 1), x - a]; };
  const read = (track, list, width, j, f) => { const [a, b, k] = at(track, f); return j < 0 ? 0 : list[a * width + j] * (1 - k) + list[b * width + j] * k; }, round = v => Math.round(v * 1e4) / 1e4, frames = Array.from({ length: n }, (_, f) => f);
  const from = c => (OF_LIPS.test(c) ? lips : upper), data = frames.flatMap(f => channels.map(c => { const t = from(c); return round(read(t, t.data, t.channels.length, t.channels.indexOf(c), f)); }));
  const names = lips.moves?.names, brows = upper.moves?.names, of = (list, key) => names.map((name, i) => (name.startsWith('brow') ? brows.indexOf(name) : i)).map((j, i) => [names[i].startsWith('brow') ? upper : lips, j]);
  const moves = names && brows ? { ...lips.moves, data: frames.flatMap(f => of(names).map(([t, j]) => round(read(t, t.moves.data, t.moves.names.length, j, f)))) } : lips.moves;
  const head = upper.head?.length >= upper.n * 3 ? frames.flatMap(f => [0, 1, 2].map(c => round(read(upper, upper.head, 3, c, f)))) : lips.head;
  // what is put by hand goes with the half of the face it was put on
  const put = [lips, upper].flatMap(t => (t.hand?.names || []).map((c, j) => [c, t, j])).filter(([c, t]) => from(c) === t), { hand: _, ...rest } = lips;
  const hand = put.length ? { hand: { names: put.map(([c]) => c), data: frames.flatMap(f => put.map(([, t, j]) => round(read(t, t.hand.data, t.hand.names.length, j, f)))) } } : {};
  return { ...rest, ...hand, source: `${lips.source} + ${upper.source}`, channels, data, moves, head, face_found: upper.face_found ?? lips.face_found };
}
/** Were the lips of the track taken off a voice, not off a picture? */
export const byVoice = track => track?.moves?.by === 'surface';

/** Where the face is in the picture of the video at a frame: [middle x, middle y, side], shares of the picture's width.
 *  A face that is not seen there stays where it was seen last. */
export function facePlace(track, frame) {
  if (!Array.isArray(track?.at)) return null;
  const last = Math.min(track.n - 1, Math.max(0, frame));
  for (let i = last; i >= 0; i -= 1) if (track.at[i * 3 + 2] > 0) return { x: track.at[i * 3], y: track.at[i * 3 + 1], side: track.at[i * 3 + 2], seen: i === last };
  return null;
}

/** The frame of a track at a second: the one that is shown then, not the nearest one. */
export const frameAt = (track, t) => Math.floor(t * track.fps + 0.1);  // some files keep whole milliseconds

/**
 * Calls `draw(second)` with the second of the picture that a video shows, once for every picture. `currentTime` is a
 * clock: it says the next frame while the last one is still on the screen, and a face cut out by it jumps.
 * @returns the same call for the picture that stands: to draw it anew
 */
export function eachPicture(video, draw) {
  let shown = null;
  if (!video.requestVideoFrameCallback) {  // a browser that does not tell: its clock is looked at all the time
    const now = () => { if (video.readyState > 1) { shown = video.currentTime; draw(shown); } };
    const look = () => { if (video.currentTime !== shown) now(); requestAnimationFrame(look); };
    look();
    return now;
  }
  const next = (now, { mediaTime }) => { shown = mediaTime; draw(shown); video.requestVideoFrameCallback(next); };
  video.addEventListener('emptied', () => { shown = null; });
  video.requestVideoFrameCallback(next);
  return () => { if (shown !== null && video.readyState > 1) draw(shown); };
}

/** Draws that piece of a video or of a picture into a square of a canvas. */
export function drawFace(g, source, place, x, y, size) {
  const w = source.videoWidth || source.width, side = place.side * w;
  g.drawImage(source, place.x * w - side / 2, place.y * w - side / 2, side, side, x, y, size, size);
}

// The common names of the shapes of a face (52 of them) in words; the name in the file stays beside for who knows it.
const SHAPES = { browDown: 'Бровь вниз', browInnerUp: 'Брови домиком', browOuterUp: 'Край брови вверх', cheekPuff: 'Щёки надуты', cheekSquint: 'Щека вверх',
  eyeBlink: 'Глаз закрыт', eyeLookDown: 'Взгляд вниз', eyeLookIn: 'Взгляд к носу', eyeLookOut: 'Взгляд от носа', eyeLookUp: 'Взгляд вверх', eyeSquint: 'Прищур', eyeWide: 'Глаз распахнут',
  jawForward: 'Челюсть вперёд', jawLeft: 'Челюсть влево', jawRight: 'Челюсть вправо', jawOpen: 'Рот открыт', mouthClose: 'Губы сомкнуты', mouthDimple: 'Ямочка', mouthFrown: 'Угол рта вниз',
  mouthFunnel: 'Губы раструбом', mouthLeft: 'Рот влево', mouthRight: 'Рот вправо', mouthLowerDown: 'Нижняя губа вниз', mouthPress: 'Губы сжаты', mouthPucker: 'Губы трубочкой',
  mouthRollLower: 'Нижняя губа внутрь', mouthRollUpper: 'Верхняя губа внутрь', mouthShrugLower: 'Нижняя губа вверх', mouthShrugUpper: 'Верхняя губа вверх', mouthSmile: 'Улыбка',
  mouthStretch: 'Рот растянут', mouthUpperUp: 'Верхняя губа поднята', noseSneer: 'Нос сморщен', tongueOut: 'Язык наружу' };
export function shapeTitle(name) {
  const own = common(name) || name;
  if (SHAPES[own]) return SHAPES[own];
  const [, base, side] = /^(.*?)(Left|Right)$/.exec(own) || [];
  return SHAPES[base] ? `${SHAPES[base]}, ${side === 'Left' ? 'лево' : 'право'}` : name;
}

export const faceTitle = face => (face.src.inside ? 'лицо из ролика' : face.src.path.split('/').pop());
