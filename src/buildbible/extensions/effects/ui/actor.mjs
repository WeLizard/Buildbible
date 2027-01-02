// The figure on the stand comes alive: a movement of its own, of a ready figure or of a file is played in time with the effect, and any place of
// its body says where it is now. The skeleton is read and movements are carried from one body to another by the bench of «Анимация»: this page has
// no second way of its own.
import { disposeHierarchy, loadModel, THREE } from '/static/viewer3d.js';

const FIGURES = new URL('../motion-studio/', import.meta.url);
let bench = null;
const learn = () => (bench ||= Promise.all(['performer', 'carry', 'borrow', 'take', 'doc'].map(name => import(`../motion-studio/bench/${name}.mjs`))).then(all => Object.assign({}, ...all)).catch(e => { bench = null; throw e; }));

/** The ready figures of «Анимация»: {id, title, group, url}. */
export async function readyFigures() {
  const got = await fetch(new URL('figures/figures.json', FIGURES)); if (!got.ok) throw new Error(`готовые фигуры не прочитались (${got.status})`);
  return (await got.json()).figures.map(f => ({ id: f.id, title: f.title, group: f.group, url: new URL(f.file, FIGURES).href }));
}
const lends = new Map();   // a ready figure is read once for all who borrow from it
function lender(id) {
  if (!lends.has(id)) lends.set(id, loadModel(new URL(`figures/${id}.glb`, FIGURES).href, '.glb', () => 'data:,').catch(e => { lends.delete(id); throw e; }));
  return lends.get(id);
}

const PAIR = { R: ['Правая', 'правая'], L: ['Левая', 'левая'] };
/** The places of a body an effect is usually put on: {id, words, bone, at} — ``at`` in the numbers of the bone. */
function placesOf(perf, joints) {
  const j = joints(perf), list = [], world = i => perf.restWorld[i].clone(), there = i => Number.isInteger(i) && i >= 0;
  const add = (id, words, i, point = null) => { if (there(i)) list.push({ id, words, bone: i, at: perf.bones[i].worldToLocal(point || world(i)) }); };
  const between = (a, b, t) => (there(b) ? world(a).lerp(world(b), t) : world(a));
  for (const s of ['R', 'L']) if (there(j[`hand${s}`])) add(`hand${s}`, perf.onFour ? `Передняя ${PAIR[s][1]} лапа` : `${PAIR[s][0]} кисть`, j[`hand${s}`], between(j[`hand${s}`], j[`middle${s}`]?.[0] ?? j[`index${s}`]?.[0], 0.7));
  if (there(j.head)) {
    const top = new THREE.Box3().setFromObject(perf.root, true).max.y, head = world(j.head);
    add('crown', 'Макушка', j.head, head.clone().setY(Math.min(top, head.y + perf.height * 0.3))); add('head', 'Голова', j.head);
  }
  add('chest', 'Грудь', j.spine?.at(-1)); add('hips', 'Таз', j.hips);
  for (const s of ['R', 'L']) if (there(j[`foot${s}`])) add(`foot${s}`, perf.onFour ? `Задняя ${PAIR[s][1]} лапа` : `${PAIR[s][0]} стопа`, j[`foot${s}`], between(j[`foot${s}`], j[`toe${s}`], 0.6));
  add('tail', 'Кончик хвоста', perf.rig.parts.find(p => p.id === 'tail')?.bones.at(-1));
  return list;
}

// ---- a throw and a shot of a gun: nobody has them ready, so the arm is led by the bench's own hand, in time with the effect ----
const ease = s => s * s * (3 - 2 * s), part = (t, a, b) => ease(Math.min(1, Math.max(0, (t - a) / Math.max(1e-4, b - a))));
/** Where the hand is to be, [ahead, up, aside] in lengths of the arm from the shoulder, how far the trunk is turned after it and how much of it all there is. */
const LEADS = {
  throw(t, { launch }) {
    const back = part(t, 0, launch * 0.6), go = part(t, launch * 0.78, launch), rest = part(t, launch + 0.3, launch + 0.95), mix = (a, b) => a + (b - a) * go;
    return { at: [mix(-0.3, 0.97), mix(0.42, 0.06), mix(0.5, -0.04)], twist: mix(-0.55, 0.4), lean: mix(-0.08, 0.16), share: back * (1 - rest) };
  },
  shoot(t, { launch, shots = 1, pause = 0 }) {
    let kick = 0; for (let i = 0; i < shots; i += 1) { const past = t - launch - i * pause; if (past >= 0) kick = Math.max(kick, Math.exp(-past * 16)); }
    return { at: [0.95 - kick * 0.16, 0.04 + kick * 0.1, -0.12], twist: 0.3 - kick * 0.12, lean: 0.05 - kick * 0.05, share: 1 };
  },
};
const LED = [['throw', 'Бросок рукой'], ['shoot', 'Стреляет с руки']];

export class Actor {
  constructor(how, root, clips) {
    this.how = how; this.root = root; this.perf = new how.Performer(THREE, root); this.doc = how.newDoc(); this.now = null; this.last = null;
    this.places = placesOf(this.perf, how.joints);
    this.bones = this.perf.names.map((name, i) => ({ id: `bone:${i}`, words: name, bone: i, at: new THREE.Vector3() }));
    this.clips = clips.filter(c => c.duration > 0.05 && c.tracks.length).map((clip, i) => ({ id: `own:${i}`, words: how.clipWords(clip.name), clip, from: null }));
    this.lent = []; this.brought = [];
    this.led = ['R', 'L'].some(s => this.perf.rig.limbs[`arm${s}`] && !this.perf.rig.limbs[`arm${s}`].stands) && !this.perf.onFour ? LED.map(([id, words]) => ({ id, words })) : [];
    this.shot = { launch: 0.7 }; this.front = new THREE.Vector3(0, 0, 1); this.side = 'R';   // when it lets go, where it looks, by which hand
    root.traverse(o => { if (o.isSkinnedMesh) o.frustumCulled = false; });   // its box is that of the rest pose
  }
  /** Every movement it can be given. */
  get all() { return [...this.led, ...this.clips, ...this.lent, ...this.brought]; }
  place(id) { return this.places.find(p => p.id === id) || this.bones.find(p => p.id === id) || null; }
  /** The movements of a ready figure with such a body; a figure that can move by itself needs none. */
  async borrow() {
    const id = this.clips.length ? '' : this.how.setFor(this.perf);
    if (!id || this.lent.length) return;
    const got = await lender(id); got.perf ||= new this.how.Performer(THREE, got.root);
    this.lent = got.clips.map((clip, i) => ({ id: `lent:${i}`, words: this.how.clipWords(clip.name), clip, from: got.perf }));
  }
  /** The movements of a file a person has chosen. → the first of them. */
  async bring(url, ext, title) {
    const got = await loadModel(url, ext, () => 'data:,');
    if (!got.clips.length) { disposeHierarchy(got.root); throw new Error('в файле нет движения'); }
    const from = new this.how.Performer(THREE, got.root), first = this.brought.length;
    if (from.rig.hips < 0) { disposeHierarchy(got.root); throw new Error('у движения нет скелета с тазом'); }
    got.clips.forEach((clip, i) => { const said = this.how.clipWords(clip.name); this.brought.push({ id: `file:${first + i}`, words: got.clips.length > 1 && said !== 'Движение' ? `${title}: ${said}` : title, clip, from }); });
    return this.brought[first].id;
  }
  /** Begins to play; '' — it stands at rest. ``still`` — one that walks away goes in place. */
  play(id, still = true) {
    const { how, perf } = this, one = this.all.find(c => c.id === id);
    this.last = null; this.now = null; this.#rest();
    if (!one) return;
    if (LEADS[id]) {   // the body breathes as it stands, and the arm is led
      const calm = [...this.clips, ...this.lent].find(c => /поко|idle|стойк/i.test(c.words)); if (calm) this.play(calm.id);
      this.now = { ...this.now, id, lead: LEADS[id], goes: false }; this.last = null; return;
    }
    const key = `${id}`, known = (this.worn ||= new Map());
    if (!known.has(key)) {
      // the bench counts in the world of the file: for that moment the figure is taken off the stand
      const home = this.root.parent; home?.remove(this.root); this.root.updateMatrixWorld(true);
      try {
        const same = !one.from || how.sameRig(THREE, one.from, perf), clip = same ? one.clip : how.carryClip(THREE, one.from, one.clip, perf, how.guessRate(one.clip)), went = how.inPlace(perf, clip);
        const base = c => perf.source(c, same && one.from ? one.from.root : null);
        known.set(key, { on: base(clip), still: went === clip ? null : base(went), long: clip.duration });
      } finally { this.#rest(); home?.add(this.root); this.root.updateMatrixWorld(true); }
    }
    const got = known.get(key), sources = { base: (still && got.still) || got.on, strips: new Map() };
    this.now = { id, sources, long: got.long, goes: Boolean(got.still), round: perf.repeats({ base: got.still || got.on }, got.long) };
  }
  #rest() { this.perf.bones.forEach((b, i) => { const { p, q, s } = this.perf.rest[i]; b.position.copy(p); b.quaternion.copy(q); b.scale.copy(s); }); this.root.updateMatrixWorld(true); }
  /** Puts it as it is at a second of the effect: a movement that closes goes round, any other one stops at its end. */
  pose(t) {
    if (!this.now) return;
    const { sources, long, round, lead } = this.now, at = lead && !sources ? 0 : round ? t % long : Math.min(t, long), key = lead ? t : at;
    if (key === this.last) return;
    this.last = key;
    if (sources) this.perf.pose(at, this.doc, sources, false); else this.#rest();
    if (lead) this.#reach(lead(t, this.shot));
  }
  #reach({ at, twist, lean, share }) {
    const { perf, front, side } = this, { limbs } = perf.rig, arm = limbs[`arm${side}`] || limbs[`arm${side === 'R' ? 'L' : 'R'}`], up = new THREE.Vector3(0, 1, 0), spot = i => perf.bones[i].getWorldPosition(new THREE.Vector3());
    const other = Object.values(limbs).find(l => l.kind === arm.kind && l !== arm), right = front.clone().cross(up), hand = Math.sign(other ? spot(arm.upper).sub(spot(other.upper)).dot(right) : 1) || 1, spine = (this.how.joints(perf).spine || []).filter(i => i >= 0);
    for (const i of spine) perf._spin(perf.bones[i], new THREE.Quaternion().setFromAxisAngle(right, -lean * share / spine.length).multiply(new THREE.Quaternion().setFromAxisAngle(up, twist * hand * share / spine.length)));
    const from = spot(arm.upper), elbow = spot(arm.lower), end = spot(arm.end), long = from.distanceTo(elbow) + elbow.distanceTo(end), was = end.clone().sub(elbow).normalize();
    const to = from.clone().addScaledVector(front, at[0] * long).addScaledVector(up, at[1] * long).addScaledVector(right, at[2] * hand * long);
    perf.solveLimb(arm, to, null, share);
    perf._spin(perf.bones[arm.end], new THREE.Quaternion().setFromUnitVectors(was, spot(arm.end).sub(spot(arm.lower)).normalize()));   // the hand goes on where the forearm shows
  }
  /** Where a place of the body is in the scene now. */
  where(place) { const bone = this.perf.bones[place.bone]; bone.updateWorldMatrix(true, false); return bone.localToWorld(place.at.clone()); }
  dispose() { for (const one of new Set(this.brought.map(b => b.from.root))) disposeHierarchy(one); this.brought = []; }
}
/** null — there is no skeleton to be moved by. The figure is not on the stand yet. */
export async function actorOf(root, clips) {
  let bones = 0; root.traverse(o => { if (o.isBone) bones += 1; });
  return bones ? new Actor(await learn(), root, clips || []) : null;
}
