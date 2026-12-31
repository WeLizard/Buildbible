// The edits of a map as the page holds them: what is changed, the steps back and what has been saved.
// Two lists go together: ``edits`` go to the engine (place, move, remove, road, platform, ramp), ``changes`` are the owner's
// changes of the plan of a house (rooms, doors, windows, paths) over the measured one. Nothing here touches the page.
import { boxOf, footprint, flatBox, n1, n2, pairs, round, turned, whole } from './geometry.mjs';

export const LINES = ['road', 'platform', 'ramp'];
const ROADS = { road: 'Дорога', sidewalk: 'Тротуар', path: 'Дорожка' };
const copy = value => JSON.parse(JSON.stringify(value));

export class Work {
  constructor({ edits = [], sha = '', changes = {}, changesSha = '' } = {}) {
    this.edits = copy(edits); this.changes = copy(changes);
    this.sha = sha; this.changesSha = changesSha;
    this.back = []; this.forward = [];
    this.kept();
  }
  shot() { return JSON.stringify([this.edits, this.changes]); }
  /** What is on the page now is what lies in the files. */
  kept() { this.saved = this.shot(); }
  get dirty() { return this.shot() !== this.saved; }
  /** How many things differ from what is saved. */
  get unsaved() {
    const [edits, changes] = JSON.parse(this.saved), differs = (a, b) => JSON.stringify(a) !== JSON.stringify(b);
    const was = new Map(edits.map(e => [e.id, e])), now = new Map(this.edits.map(e => [e.id, e]));
    let n = [...new Set([...was.keys(), ...now.keys()])].filter(id => differs(was.get(id), now.get(id))).length;
    for (const kind of new Set([...Object.keys(changes), ...Object.keys(this.changes)])) {
      const a = changes[kind] || {}, b = this.changes[kind] || {};
      n += [...new Set([...Object.keys(a), ...Object.keys(b)])].filter(id => differs(a[id], b[id])).length;
    }
    return n || (this.dirty ? 1 : 0);
  }
  /** The plan of another house is on the page: its changes come with it, the edits of the map and their steps stay. */
  open(changes = {}, sha = '') {
    const now = copy(changes), with_ = shot => JSON.stringify([JSON.parse(shot)[0], now]), one = list => list.map(with_).filter((v, i, all) => !i || v !== all[i - 1]);
    this.changes = copy(changes); this.changesSha = sha; this.saved = with_(this.saved); this.back = one(this.back); this.forward = one(this.forward);
    if (this.back.at(-1) === this.shot()) this.back.pop();
  }
  /** Somebody else has saved meanwhile: what is changed here goes over what lies in the files now, record by record. The steps back were of the old files.
   *  What both have made anew under one id are two things: mine takes a free one. ``measured`` — the ids of the plan under the changes, by lists. Returns the ids mine have now. */
  rebase({ edits = [], sha = '', changes = {}, changesSha = '', measured = {} }) {
    const now = this.#apart(edits, changes, measured);
    const [wasEdits, wasChanges] = JSON.parse(this.saved), mine = this.changes, same = (a, b) => JSON.stringify(a) === JSON.stringify(b), ids = (...all) => new Set(all.flatMap(o => Object.keys(o || {})));
    const by = list => Object.fromEntries(list.map(e => [e.id, e])), over = (was, own, theirs) => { const out = { ...theirs }; for (const id of ids(was, own)) if (!same(was[id], own[id])) { if (own[id] === undefined) delete out[id]; else out[id] = own[id]; } return out; };
    this.saved = JSON.stringify([edits, changes]); this.sha = sha; this.changesSha = changesSha; this.back = []; this.forward = [];
    this.edits = copy(Object.values(over(by(wasEdits), by(this.edits), by(edits)))); this.changes = {};
    for (const kind of ids(wasChanges, mine, changes)) { const rows = over(wasChanges[kind] || {}, mine[kind] || {}, changes[kind] || {}); if (Object.keys(rows).length) this.changes[kind] = copy(rows); }
    return now;
  }
  #apart(edits, changes, measured) {
    const [wasEdits, wasChanges] = JSON.parse(this.saved), same = (a, b) => JSON.stringify(a) === JSON.stringify(b), now = { edits: {} };
    const free = (id, taken) => { const [, start] = /^(.*?)\d*$/.exec(id); let n = 1; while (taken.has(`${start}${n}`)) n++; taken.add(`${start}${n}`); return `${start}${n}`; };
    const had = new Set(wasEdits.map(e => e.id)), theirs = new Map(edits.map(e => [e.id, e])), taken = new Set([...had, ...theirs.keys(), ...this.edits.map(e => e.id)]);
    for (const e of this.edits) if (!had.has(e.id) && theirs.has(e.id) && !same(e, theirs.get(e.id))) { const id = free(e.id, taken); now.edits[e.id] = id; e.id = id; }
    for (const [kind, rows] of Object.entries(this.changes)) {
      const old = wasChanges[kind] || {}, other = changes[kind] || {}, used = new Set([...(measured[kind] || []), ...Object.keys(old), ...Object.keys(other), ...Object.keys(rows)]);
      for (const id of Object.keys(rows)) if (rows[id] && !(id in old) && other[id] && !(measured[kind] || []).includes(id) && !same(rows[id], other[id])) { const to = free(id, used); (now[kind] ||= {})[id] = to; rows[to] = rows[id]; delete rows[id]; }
    }
    const { levels = {}, areas = {} } = now, over = (map, id) => map[id] || id;       // mine speak of each other by these
    for (const [kind, rows] of Object.entries(this.changes)) for (const [id, r] of Object.entries(rows)) {
      if (!r || same(r, wasChanges[kind]?.[id])) continue;
      if (r.level) r.level = over(levels, r.level);
      if (r.levels) r.levels = r.levels.map(v => over(levels, v));
      if (r.area) r.area = over(areas, r.area);
      if (r.between) r.between = r.between.map(v => over(areas, v));
    }
    return now;
  }
  get editsDirty() { return JSON.stringify(this.edits) !== JSON.stringify(JSON.parse(this.saved)[0]); }
  get changesDirty() { return JSON.stringify(this.changes) !== JSON.stringify(JSON.parse(this.saved)[1]); }

  /** A step that can be taken back. While the hand holds a thing, ``hold`` is called once and the changes after it are one step. */
  hold() { this.back.push(this.shot()); if (this.back.length > 200) this.back.shift(); this.forward = []; }
  change(how) { this.hold(); how(this); if (this.back.at(-1) === this.shot()) this.back.pop(); }
  /** The hand let go where it took it: no step was made. */
  settle() { if (this.back.at(-1) === this.shot()) this.back.pop(); }
  #go(from, to) { if (!from.length) return false; to.push(this.shot()); [this.edits, this.changes] = JSON.parse(from.pop()); return true; }
  undo() { return this.#go(this.back, this.forward); }
  redo() { return this.#go(this.forward, this.back); }
  revert() { this.change(() => { [this.edits, this.changes] = JSON.parse(this.saved); }); }

  find(id) { return this.edits.find(e => e.id === id) || null; }
  moveOf(target) { return this.edits.find(e => e.op === 'move' && e.target === target) || null; }
  removed(target) { return this.edits.some(e => e.op === 'remove' && e.target === target); }
  newId(kind) { let n = 1; while (this.find(`${kind}-${n}`)) n++; return `${kind}-${n}`; }
  add(edit) { const made = { id: this.newId(edit.op === 'road' ? edit.kind : edit.op), ...edit }; this.edits.push(made); return made; }
  drop(id) { this.edits = this.edits.filter(e => e.id !== id); }
  dropFor(target) { this.edits = this.edits.filter(e => e.target !== target); }
  /** The thing of the scene stands elsewhere now. Back at its own place there is nothing to tell the engine. */
  move(target, was, pose) {
    const at = { x: round(pose.x), z: round(pose.z), yaw: round(whole(pose.yaw), 1), ground: Boolean(pose.ground) };
    if (!at.ground) at.y = round(pose.y, 3);
    const old = this.moveOf(target);
    const home = Math.abs(at.x - was.x) < .005 && Math.abs(at.z - was.z) < .005 && Math.abs(whole(at.yaw - was.yaw + 180) - 180) < .05 && (at.ground || Math.abs(at.y - was.y) < .005);
    if (home) { if (old) this.drop(old.id); return null; }
    if (!old) return this.add({ op: 'move', target, ...at });
    if (at.ground) delete old.y;
    delete old.ground_y;
    return Object.assign(old, at);
  }
  remove(target) { if (!this.removed(target)) { this.dropFor(target); this.add({ op: 'remove', target }); } }

  /** One of the plan: ``null`` — it is not there any more. */
  put(kind, id, value) { (this.changes[kind] ||= {})[id] = value; }
  forget(kind, id) { if (!this.changes[kind]) return; delete this.changes[kind][id]; if (!Object.keys(this.changes[kind]).length) delete this.changes[kind]; }
}

// ---- things of the scene -----------------------------------------------------------------------------------

/** Where a thing of the scene stands by the scene itself: about its own pivot. */
export function poseOf(thing) {
  const b = thing.bounds || thing.b, p = thing.pos;
  return { x: p ? p[0] : (b[0] + b[3]) / 2, y: p ? p[1] : b[1], z: p ? p[2] : (b[2] + b[5]) / 2, yaw: thing.yaw || 0 };
}
/** Its outline at another place: the box it had, turned about the pivot. */
export function outlineAt(thing, pose) {
  const was = poseOf(thing), [x0, z0, x1, z1] = flatBox(thing.bounds || thing.b);
  return [[x0, z0], [x1, z0], [x1, z1], [x0, z1]].map(([x, z]) => {
    const [dx, dz] = turned([x - was.x, z - was.z], pose.yaw - was.yaw);
    return [pose.x + dx, pose.z + dz];
  });
}

export const sizeOf = (edit, sample) => { const s = edit.stub || sample?.size || edit.size || [1, 1, 1], k = edit.scale || 1; return s.map(v => v * k); };
/** The points of an edit on the plan. */
export function pointsOf(edit, thing, sample) {
  if (edit.points) return pairs(edit.points);
  if (edit.op === 'place') { const [w, , d] = sizeOf(edit, sample); return footprint(edit.x, edit.z, w, d, edit.yaw); }
  if (!thing) return [[edit.x ?? 0, edit.z ?? 0]];
  return edit.op === 'move' ? outlineAt(thing, edit) : outlineAt(thing, poseOf(thing));
}
export const boxOfEdit = (...told) => boxOf(pointsOf(...told));

/** What an edit does, in words. */
export function titleOf(edit, name = '') {
  const at = `(${n1(edit.x)}; ${n1(edit.z)})`, who = name || edit.name || String(edit.prefab || edit.target || '').split('/').pop();
  if (edit.op === 'place') return `${edit.stub ? 'Заглушка' : 'Поставить'} «${who}» в ${at}`;
  if (edit.op === 'move') return `Сдвинуть «${who}» в ${at}`;
  if (edit.op === 'remove') return `Убрать «${who}»`;
  if (edit.op === 'road') return `${ROADS[edit.kind] || 'Дорога'} шириной ${n1(edit.width)} м`;
  if (edit.op === 'platform') return `Площадка, верх на ${n2(edit.top)} м`;
  if (edit.op === 'ramp') return `Пандус, подъём ${n2(edit.y_from)} → ${n2(edit.y_to)} м`;
  return edit.op;
}
