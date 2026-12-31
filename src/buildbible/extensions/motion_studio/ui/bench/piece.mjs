// A piece: a stretch of the movement made anew by words. It is a file of its own with the frames around the stretch in it
// and a note of where it goes; here it is laid over the movement as strips, one for every part of the body it moves.
// The frames around it are not touched, and at both ends it meets them (performer.mjs `_meet`). The bench and the command
// of an agent lay it the same way. three.js comes from the caller.
import { newId } from './doc.mjs';
import { putClip, skeletonGlb } from './glb.mjs';
import { lengthOf, rateOf, sourceOf } from './take.mjs';

/** Where a piece goes and what it was asked with: { at, len, from, rate, says, asked, engine, seed, parts }. Clothes counted as
 *  cloth are a piece too (`cloth`): it lies over the whole movement and has nothing to meet (`meet: false`). */
export const pieceNote = file => file.root.userData?.piece || null;

/** Lay the piece of this file over the movement; `instead` — the piece it is another try of. Returns { id, parts, at, to }. */
export function layPiece(T, it, file, instead = '') {
  const note = pieceNote(file), clip = file.clips[0], end = lengthOf(it);
  if (!note || !clip) throw new Error(`${file.name} — не догенерированный кусок`);
  if (note.at < -1e-3 || note.at + note.len > end + 0.05) throw new Error(`кусок стоит на ${note.at.toFixed(2)}–${(note.at + note.len).toFixed(2)} с, а движение длится ${end.toFixed(2)} с: он сделан для другого движения`);
  return putPiece(it, sourceOf(T, it, file, clip), note, { root: file.place, path: file.path, clip: clip.name }, instead);
}

/** The same with the movement of the piece already read for this figure; `from` — the file it is kept in. */
export function putPiece(it, src, note, from, instead = '') {
  const { perf, doc } = it, at = Math.max(0, note.at), to = Math.min(lengthOf(it), note.at + note.len);
  const parts = perf.rig.parts.map(p => p.id).filter(id => perf.partBones[id].some(n => src.tracks.has(perf.byName.get(n))));
  if (!parts.length) throw new Error('в куске нет движения костей этого персонажа');
  // cloth takes the place of cloth only: what the clothes were given by hand lies under it and shows again without it
  const id = newId('piece'), over = s => parts.includes(s.part) && (note.cloth ? s.cloth : s.at >= at - 1e-3 && s.at + s.len <= to + 1e-3);
  // a foot held by hand before is let go inside the piece: there it goes where the piece leads it
  const limbs = Object.keys(perf.rig.limbs).filter(l => parts.includes(l)), free = doc.pins.filter(p => limbs.includes(p.limb)).map(p => p.id);
  const strips = parts.map(part => ({ id: newId('strip'), piece: id, part, at, len: to - at, from: note.from, rate: note.rate, loop: false, fadeIn: 0, fadeOut: 0, meet: note.meet !== false, says: note.says || '', ...(note.cloth ? { cloth: true } : {}),
    ...(limbs.includes(part) && free.length ? { free } : {}), src: from }));
  strips.forEach(s => it.sources.strips.set(s.id, src));
  doc.strips = [...doc.strips.filter(s => !(instead && s.piece === instead) && !over(s)), ...strips];
  return { id, parts, at, to };
}

/** The movement as it stands, on the character's bare skeleton: what a piece of it is made from. Without what the bones do by
 *  themselves, or a tail would swing twice, and without the piece `instead` that is to be made once more. All of it goes
 *  out, not only the part the finished clip is cut to: a piece is placed by the time of the whole. */
export function movementFile(it, instead = '') {
  const { perf, sources } = it, { springs, autos } = perf, doc = { ...it.doc, strips: it.doc.strips.filter(s => !instead || s.piece !== instead) };
  perf.springs = perf.autos = null;
  try {
    const baked = perf.bake(doc, sources, 0, lengthOf(it), rateOf(it));
    return putClip(skeletonGlb(perf.skeleton()), { ...baked, shapes: [] }, { name: it.doc.title || 'movement', touched: new Set(perf.names) });
  } finally { Object.assign(perf, { springs, autos }); }
}

/** The strips a strip lives and moves with: the whole piece, or the strip alone. */
export const together = (doc, id) => { const s = doc.strips.find(x => x.id === id); return !s ? [] : s.piece ? doc.strips.filter(x => x.piece === s.piece) : [s]; };
