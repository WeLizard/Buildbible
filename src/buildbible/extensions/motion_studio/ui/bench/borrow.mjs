// A movement borrowed from another figure: which figure a body can take its steps from, and the same movement without its road.
// three.js comes with the performer, so Node and the pages run the same code.
const AWAY = 0.4;          // parts of the height: a movement that goes further has a road of its own

/** The same clip without its road: an engine moves a character itself, and a page keeps it before the eyes. */
export function inPlace(perf, clip) {
  const { hips } = perf.rig, name = perf.bones[hips]?.name, track = clip.tracks.find(t => t.name === `${name}.position`);
  if (!track || clip.duration < 0.2) return clip;
  const from = track.values.slice(0, 3), to = track.values.slice(-3), local = perf.toLocal[hips], way = new perf.T.Vector3(...to.map((v, k) => v - from[k]));
  if (local) way.applyMatrix3(local.clone().invert());
  way.y = 0;
  if (way.length() < AWAY * perf.height) return clip;
  if (local) way.applyMatrix3(local);
  const out = clip.clone(), own = out.tracks.find(t => t.name === track.name), last = own.times[own.times.length - 1];
  own.values = own.values.slice();
  own.times.forEach((t, k) => way.toArray().forEach((v, a) => { own.values[k * 3 + a] -= v * t / last; }));
  return out;
}

/** The ready figure a body can take its movements from: four legs, a beast on two or a person. '' — it has nothing to walk with. */
export function setFor(perf) {
  if (perf.onFour) return 'dog';
  const { legL, legR } = perf.rig.limbs;
  return !legL || !legR ? '' : perf.rig.parts.some(p => p.id === 'tail' && p.bones.length) ? 'fox' : 'man';
}
