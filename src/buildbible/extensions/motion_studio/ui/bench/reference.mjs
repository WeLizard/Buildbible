// The rig a figure follows: a file beside the model, `rig_reference_<rig>.json`. A model itself tells badly how it is built: the slight
// bend of an arm at rest is as much chance as the axis of its elbow, a foot bound for a heel is no level foot, a helper bone stands
// where a joint does. The one who made the rig knows all of it, and with the file the bench bends the joints his way.
//
//   bones    what each bone is, by the names of the open standard VRM: { leftFoot: "foot.l" }
//   lengths  of the upper and the lower bones, metres: they tell a file of another rig from that of this one
//   hinges   the axis an elbow and a knee turn round at rest; a turn round it by the right hand bends the limb
//   zero     how a hand and a foot are turned from rest to where their angles are counted from: an axis by degrees
//   rolls    how an upper bone is turned round itself where other bones have the roll of the limb (`ownroll.mjs`): 0 — not at all; { round, to } — a side of it
//            looks at the point `to`, which goes round the point `round` with the elbow. Metres from the joint the bone begins at, at rest. `rest` — how the bone is
//            turned from its rest to the one this is told from, an axis by degrees, when they are two; alone it is the law 0 from there
//
// Vectors are in the axes of Blender (Z up, X to the left of the figure), as in `rig_laws_<rig>.json`; the scene has Y up.
// How far the joints go is told by `joint_limits_<rig>.json` (`limits.mjs`).
import { headOf } from './anatomy.mjs';
import { LIMB_SLOTS } from './build.mjs';
import { NO_ROLL } from './ownroll.mjs';

const ALIKE = 0.05;   // how much two bones may differ in their share of the body and still be of one rig
const SAID = { UpperArm: 'плечо', LowerArm: 'предплечье', UpperLeg: 'бедро', LowerLeg: 'голень' };

/** { limb, part, index } of a bone by its name in the standard, or null. */
function spot(perf, slot) {
  const [id, part] = LIMB_SLOTS[slot] || [], limb = perf.rig.limbs[id];
  return limb ? { limb, part, index: limb[part] } : null;
}

/** The bone the bench takes for the one of this name in the standard, -1 when it has none. */
export const boneOf = (perf, slot) => (slot === 'hips' ? perf.rig.hips : slot === 'head' ? headOf(perf) : spot(perf, slot)?.index ?? -1);

/** { other: why the file is not of this rig, in words, or '', size: how much larger this model is than that one }. One made larger or smaller is still of it. */
function sized(perf, lengths = {}) {
  const pairs = Object.entries(lengths).flatMap(([slot, told]) => {
    const at = spot(perf, slot), next = at && { upper: at.limb.lower, lower: at.limb.end }[at.part];
    return next >= 0 && told > 0 ? [{ part: slot.replace(/^left|^right/, ''), told, here: perf.restWorld[at.index].distanceTo(perf.restWorld[next]) }] : [];
  });
  if (!pairs.length) return { other: '', size: 1 };
  const size = pairs.map(p => p.here / p.told).sort((a, b) => a - b)[pairs.length >> 1];
  const worst = pairs.map(p => ({ ...p, off: Math.abs(p.here / p.told / size - 1) })).sort((a, b) => b.off - a.off)[0];
  return { size, other: worst.off > ALIKE ? `${SAID[worst.part]} там ${(worst.told * size * 100).toFixed(1)} см, здесь ${(worst.here * 100).toFixed(1)} см` : '' };
}

/** The file on this figure: { title, hinges: Map limb → axis in its upper bone, zero: Map bone → its turn from rest in the scene, rolls: Map upper bone → { law, from } (`ownroll.mjs`), other, lost },
 *  or null without a file. `other` — why it was not taken; `lost` — bones it names and the model has not. */
export function referenceOf(T, perf, file) {
  if (!file) return null;
  const hinges = new Map(), zero = new Map(), rolls = new Map(), { other, size } = sized(perf, file.lengths), told = { title: file.title || 'риг модели', other, hinges, zero, rolls, lost: [] };
  if (told.other) return told;
  const V = ([x, y, z]) => new T.Vector3(x, z, -y), turnBy = by => { const v = V(by), degrees = v.length(); return degrees > 1e-4 ? new T.Quaternion().setFromAxisAngle(v.normalize(), degrees / 180 * Math.PI) : new T.Quaternion(); };
  for (const [slot, turn] of Object.entries(file.zero || {})) {
    const i = boneOf(perf, slot);
    if (i >= 0) zero.set(i, turnBy(turn));
  }
  for (const [slot, axis] of Object.entries(file.hinges || {})) {
    const at = spot(perf, slot);
    if (at?.part === 'lower') hinges.set(at.limb, V(axis).normalize().applyQuaternion(perf.restTurn[at.limb.upper].clone().invert()));
  }
  for (const [slot, law] of Object.entries(file.rolls || {})) {
    const at = spot(perf, slot), over = at ? perf.parentOf[at.index] : -1;
    if (at?.part !== 'upper' || over < 0) continue;
    const long = perf.restWorld[at.index].distanceTo(perf.restWorld[at.limb.lower]), back = perf.restTurn[over].clone().invert(), own = v => V(v).multiplyScalar(size / long).applyQuaternion(back).toArray();
    rolls.set(at.index, { law: law.to ? { aim: [...own(law.round), ...own(law.to)] } : NO_ROLL, from: law.rest ? back.clone().multiply(turnBy(law.rest)).multiply(perf.restTurn[over]) : null });
  }
  told.lost = Object.values(file.bones || {}).filter(name => !perf.names.includes(name));
  return told;
}

/** What a person has to know of it: '' when there is no file or all of it is taken. */
export function saidReference(reference) {
  if (!reference) return '';
  if (reference.other) return `Эталон «${reference.title}» снят с другого рига и не взят: ${reference.other}.`;
  return reference.lost.length ? `В эталоне «${reference.title}» названы кости, которых у модели нет: ${reference.lost.slice(0, 6).join(', ')}.` : '';
}
