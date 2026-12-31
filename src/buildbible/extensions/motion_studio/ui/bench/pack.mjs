// The game set as it is kept in the project (`motion-studio-pack`): whose it is, its states and the clip of each. The
// record holds more than this page knows about — what an agent or an earlier version wrote — and all of it stays: the
// functions here change the record they are given and never make it anew. No screen here, node tests run the same code.
import { splitKey } from './moves.mjs';

export const SCHEMA = 'motion-studio-pack/v1';
/** What belongs to one character's set and goes aside when another one is taken. */
const OWN = ['slots', 'riggedCharRef', 'sourceMeshRef', 'selectedSourceModel', 'exportOpts', 'lastExport', 'exportRun', 'play', 'animator'];

export const stateId = s => String(s || '').trim().toLowerCase().replace(/[^a-z0-9_-]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 64);
export const newState = s => ({ id: stateId(s.id || s.title), title: String(s.title || s.id), ...(s.prompt ? { prompt: s.prompt } : {}), candidates: [], accepted: null });

/** The record as it was read, with everything this page relies on in place. `first`: states of a set nobody has begun. */
export function readPack(data, first = []) {
  const pack = data && typeof data === 'object' && !Array.isArray(data) ? data : {};
  if (!Array.isArray(pack.slots) || !pack.slots.length) pack.slots = first.map(newState);
  pack.slots = pack.slots.filter(s => s && typeof s === 'object').map(s => ({ ...s, id: stateId(s.id || s.title) || `state_${Date.now()}`, title: String(s.title || s.id || 'Состояние'), candidates: Array.isArray(s.candidates) ? s.candidates : [], accepted: s.accepted || null }));
  return pack;
}

/** The clip of a state: { root, path, clip, from } or null. A record of the earlier version names only a file of the companion. */
export function clipOf(state) {
  const a = state.accepted, path = a && (a.path || a.file);
  return path ? { root: a.root || 'companion', path, clip: a.clipName || state.id, from: a.from || '' } : null;
}
export const keyOf = c => (c ? `${c.root}:${c.path}#${c.clip}` : '');

/** Something of this set would be lost: a clip is chosen or a variant is kept. */
const worked = pack => pack.slots.some(s => s.accepted || s.candidates.length);

/** Whose set it is: a group of movements, or '' for the set made before the groups were known. `groups`: [{ track, names }],
 *  `rig`: the name of the character's file the set was begun with, `now`: the group of the open movement. */
export function whose(pack, groups, rig = '', now = '') {
  if (typeof pack.setOf === 'string' && (!pack.setOf || groups.some(g => g.track === pack.setOf))) return pack.setOf;
  const low = rig.toLowerCase(), named = low && groups.find(g => g.names.some(n => low.includes(n.toLowerCase())));
  if (named) return named.track;
  return worked(pack) ? '' : now || groups[0]?.track || '';
}

/** Take the set of another character: the present one goes aside whole and comes back the same way. */
export function takeSet(pack, from, to, first = []) {
  if (from === to) return pack;
  const sets = { ...(pack.sets || {}) }, put = {};
  for (const k of OWN) { if (pack[k] !== undefined) put[k] = pack[k]; delete pack[k]; }
  sets[from] = put;
  const came = sets[to];
  delete sets[to];
  Object.assign(pack, came || {}, { sets, setOf: to });
  if (!Array.isArray(pack.slots)) pack.slots = first.map(newState);
  return pack;
}

/** The result of a movement that stands for it in the game: on the character before a bare capture, liked before new.
 *  { item, liked, stage } or null; what the owner declined is not offered. */
export function bestOf(m) {
  for (let i = m.steps.length - 1; i > 0; i -= 1) {
    const list = m.steps[i].filter(s => s.model && s.verdict !== 'dislike'), item = list.filter(s => s.verdict === 'like').at(-1) || list.at(-1);
    if (item) return { item, liked: item.verdict === 'like', stage: i };
  }
  return null;
}
export function clipFrom(m) {
  const best = bestOf(m);
  if (!best) return null;
  const [root, path] = splitKey(best.item.model);
  return { root, path, clip: m.code, from: m.code };
}
