// Puts an assembly (doc.mjs) on a real skeleton: base clip → parts from other clips → corrections → held feet
// and hands. three.js comes from the caller, so node tests run the same code as the bench.
import { hasVoiceHandoff } from './voice-handoff.mjs';
import { spoken, standOnFour } from './rig.mjs';
import { bonesOf, knowRig } from './build.mjs';
import { applyVolume, resetVolume, volumeOf, volumeTrack } from './volume.mjs';
import { activeLayers, correct, envelope, freed, heldAt, evalCurve } from './doc.mjs';
import { settle, swingAt } from './springs.mjs';
import { compile } from './autos.mjs';
import { girthOf, skinPoints } from './girth.mjs';
import { headOf, hingeOf, isHuman, offHinge, posture, postureMarks, sideOf } from './anatomy.mjs';
import { askewStands, NEAR, standsOf } from './ground.mjs';
import { readThrough, solids } from './through.mjs';
import { gauge, readMechanics } from './mechanics.mjs';
import { readLife, watchLife } from './stiff.mjs';
import { standOf } from './stand.mjs';
import { readWeight, scales } from './weight.mjs';
import { FACE_SHAPES, believable, fitFace, measureShapes } from './facefit.mjs';
import { asVisemes, byKeys, shapeKey, visemesIn } from './facelang.mjs';
import { faceSpotOf } from './facespot.mjs';
import { correctives } from './correctives.mjs';
import { boneLaws } from './bonelaws.mjs';
import { limitsFrom } from './limits.mjs';
import { referenceOf } from './reference.mjs';
import { Wrinkles } from './wrinkles.mjs';
import { outTime, paceAt } from './tempo.mjs';

const DEG = 180 / Math.PI;
const nameOf = o => o.userData?.name || o.userData?.originalName || o.name;
/** The node of the file a mesh belongs to: a mesh of several materials is read as a group with a nameless piece for each. */
const nodeOf = mesh => (!mesh.userData?.name && mesh.parent?.userData?.name && !mesh.parent.isBone ? mesh.parent.userData.name : nameOf(mesh));

export class Performer {
  constructor(THREE, root) {
    this.T = THREE;
    this.root = root;
    root.updateMatrixWorld(true);
    const bones = [];
    root.traverse(o => { if (o.isBone) bones.push(o); });
    this.bones = bones;
    const index = new Map(bones.map((b, i) => [b, i]));
    const parent = b => { for (let p = b.parent; p; p = p.parent) if (index.has(p)) return index.get(p); return -1; };
    this.names = bones.map(nameOf);
    this.byName = new Map(this.names.map((n, i) => [n, i]));
    this.byNode = new Map(bones.map((b, i) => [b.name, i]));
    this.parentOf = bones.map(parent);
    this.skinned = false;
    root.traverse(o => { if (o.isSkinnedMesh) this.skinned = true; });
    this._stand();
    this.rest = bones.map(b => ({ p: b.position.clone(), q: b.quaternion.clone(), s: b.scale.clone() }));
    this.shapes = new Map();  // name → [{ mesh, index }]
    root.traverse(o => {
      if (!o.morphTargetDictionary || !o.morphTargetInfluences) return;
      for (const [name, i] of Object.entries(o.morphTargetDictionary)) {
        if (!this.shapes.has(name)) this.shapes.set(name, []);
        this.shapes.get(name).push({ mesh: o, index: i, rest: o.userData.glbRestWeights?.[i] ?? 0 });
      }
    });
    this.shapeByKey = byKeys(this.shapes.keys());  // key of a shape → [names]: `facelang.mjs`
    const said = this.shapeByKey.has('jawopen') ? new Map() : visemesIn(this.shapes.keys());
    this.speaks = said.size > 0;  // the mouth of this figure is made of visemes and nothing else
    for (const [id, name] of said) this.shapeByKey.set(shapeKey(`viseme_${id}`), [name]);
    this.restWorld = bones.map(b => b.getWorldPosition(new THREE.Vector3()));
    this.restTurn = bones.map(b => b.getWorldQuaternion(new THREE.Quaternion()));
    this.springs = null;  // own movement of ears, a tail, hair, clothes: filled by `enliven`
    this.autos = null;    // swaying, blinking, breathing: the same
    this.cyclic = false;  // the clip repeats: its last frame is its first one
    const ys = this.restWorld.map(p => p.y);
    this.height = Math.max(0.05, Math.max(...ys) - Math.min(...ys, 0));
    this._know();
    this._q = new THREE.Quaternion();
    this._p = new THREE.Vector3();
    this._s = new THREE.Quaternion();
    this._s2 = new THREE.Quaternion();
    this._met = new WeakMap();  // clip → how pieces made anew meet the movement around them
    this.setCorrectives(null);
    this.setJoints(null);
  }

  /** Which bone is what (`build.mjs`), and all that follows from it. `told`: { name in the standard VRM: name of the bone }, from the file of the rig. */
  _know(told = null) {
    const key = JSON.stringify(told || {});
    if (key === this._told) return;
    this._told = key;
    const T = this.T, bones = this.bones, where = new Map(Object.entries(told || {}).map(([slot, name]) => [this.names.indexOf(name), slot]).filter(([i]) => i >= 0));
    const { rig, called, by, guessed } = knowRig(bonesOf(this), where);
    Object.assign(this, { rig, called, known: { by, guessed } });
    // Bones whose parents never move may be shifted in metres of the scene: the pelvis and the root.
    this.toLocal = bones.map((b, i) => (this.parentOf[i] < 0 || this.rig.partOf[i] === 'root' ? new T.Matrix3().setFromMatrix4(b.parent.matrixWorld).invert() : null));
    this.partBones = Object.fromEntries(this.rig.parts.map(p => [p.id, p.bones.map(i => this.names[i])]));
    this.limbBones = Object.fromEntries(Object.entries(this.rig.limbs).map(([id, l]) => [id, [l.upper, l.lower, l.end].map(i => this.names[i])]));
    this.onFour = standOnFour(this.rig, i => this.restWorld[i].y, this.height);
    this.front = this._front();
    // one on four is longer than he is tall, and his hips are his end: he is shown by the middle of his back and by his length
    const head = this.onFour ? this.rig.parts.find(p => p.id === 'head')?.bones || [] : [];
    this.withers = head.find(i => !head.includes(this.parentOf[i])) ?? -1;
    const mid = this.withers < 0 ? null : this.middle();
    this.long = mid ? 2 * Math.max(...this.restWorld.map(p => Math.hypot(p.x - mid.x, p.z - mid.z))) : 0;
    this.fingerAxes = this._fingerAxes();
  }

  /** A bare skeleton of an FBX file is read in the pose of its first frame: put it in the rest pose the file keeps. */
  _stand() {
    if (!this.bones.some(b => b.userData?.restWorld) || this.bones.some(b => !b.userData?.restWorld && this.bones.some(k => k.parent === b))) return;
    const T = this.T, own = new T.Matrix4();
    this.bones.forEach(b => {  // parents come first
      if (!b.userData.restWorld) return;
      own.copy(b.parent.matrixWorld).invert().multiply(new T.Matrix4().fromArray(b.userData.restWorld));
      own.decompose(b.position, b.quaternion, b.scale);
      b.updateMatrixWorld(true);
    });
  }

  /** Where the figure looks over the floor: the way its toes point, without them — so that its left side is on the left. The paws of one
   *  on four hang down from the heel and point nowhere: it looks from the hips to the head. */
  _front() {
    const T = this.T, to = new T.Vector3(), hips = this.restWorld[this.rig.hips];
    if (this.onFour && hips) {
      const neck = this.rig.parts.find(p => p.id === 'head')?.bones || [];
      const ahead = neck.map(i => this.restWorld[i].clone().sub(hips).setY(0)).sort((a, b) => b.length() - a.length())[0];
      if (ahead && ahead.length() > 0.2 * this.height) return ahead.normalize();
    }
    for (const l of Object.values(this.rig.limbs)) if (l.toe >= 0) to.add(this.restWorld[l.toe]).sub(this.restWorld[l.end]);
    to.y = 0;
    for (const id of ['arm', 'leg']) {
      const l = this.rig.limbs[`${id}L`], r = this.rig.limbs[`${id}R`];
      if (to.length() <= 1e-4 && l && r) to.subVectors(this.restWorld[l.upper], this.restWorld[r.upper]).cross(new T.Vector3(0, 1, 0));
    }
    return to.length() > 1e-4 ? to.normalize() : new T.Vector3(0, 0, 1);
  }

  /** What the camera goes after in the pose of now: the hips, and the middle of the back of one on four. */
  middle() {
    const at = i => this.bones[i].getWorldPosition(new this.T.Vector3());
    return this.rig.hips < 0 || !this.bones[this.rig.hips] ? null : this.withers < 0 ? at(this.rig.hips) : at(this.rig.hips).lerp(at(this.withers), 0.5);
  }

  /** Where it looks over the floor in the pose it is in now. */
  facing() {
    const hips = this.bones[this.rig.hips];
    if (!hips) return this.front.clone();
    const v = this.front.clone().applyQuaternion(this.turnOf(this.rig.hips));
    v.y = 0;
    return v.length() > 0.2 ? v.normalize() : this.front.clone();
  }

  /** The side a movement is looked at «from the front»: a clip may be made for another way than the model rests. It is where the figure
   *  looks at the first moment it stands upright, or the most upright one; a little turn of the hips is no other side. `pose(t)` puts it at a moment. */
  frontIn(pose, times) {
    const up = new this.T.Vector3(0, 1, 0), quarter = Math.PI / 2;
    let most = -2, yaw = 0;
    if (this.rig.hips >= 0) for (const t of times) {
      pose(t);
      const tall = up.clone().applyQuaternion(this.turnOf(this.rig.hips)).y, now = this.facing();
      if (tall > most) { most = tall; yaw = Math.atan2(this.front.clone().cross(now).y, this.front.dot(now)); }
      if (tall > 0.85) break;
    }
    const side = Math.round(yaw / quarter) * quarter;
    return this.front.clone().applyAxisAngle(up, Math.abs(yaw - side) < 0.44 ? side : yaw);
  }

  /** The outermost points of the skin on every bone, [bone, place in it]: how much room the figure takes on a screen. */
  outline() {
    if (this._outline) return this._outline;
    const p = new this.T.Vector3(), far = new Map(), order = new Map(this.bones.map((b, i) => [b, i]));
    this.root.updateMatrixWorld(true);
    this.root.traverse(mesh => {
      const { position, skinIndex, skinWeight } = mesh.isSkinnedMesh ? mesh.geometry.attributes : {};
      if (!skinIndex) return;
      const own = mesh.skeleton.bones.map(b => order.get(b));
      for (let i = 0; i < position.count; i += 2) {
        let best = 0;
        for (let k = 1; k < 4; k += 1) if (skinWeight.getComponent(i, k) > skinWeight.getComponent(i, best)) best = k;
        const bone = own[skinIndex.getComponent(i, best)];
        if (bone === undefined) continue;
        this.bones[bone].worldToLocal(mesh.getVertexPosition(i, p).applyMatrix4(mesh.matrixWorld));
        if (!far.has(bone)) far.set(bone, Array.from({ length: 6 }, () => p.clone()));
        const ends = far.get(bone);
        ['x', 'y', 'z'].forEach((a, k) => { if (p[a] < ends[k * 2][a]) ends[k * 2].copy(p); if (p[a] > ends[k * 2 + 1][a]) ends[k * 2 + 1].copy(p); });
      }
    });
    this._outline = [...far].flatMap(([bone, ends]) => ends.map(at => [bone, at]));
    return this._outline;
  }

  /** How far a bone is turned from its rest, in the world. */
  turnOf(bone) {
    return this.bones[bone].getWorldQuaternion(new this.T.Quaternion()).multiply(this.restTurn[bone].clone().invert());
  }

  /** The turn a camera before the face makes from where the video looks: none while the face can be seen from there, the
   *  turn of the head when it looks up or away — else the camera of a figure that lies stands inside its body. */
  lookTurn(bone) {
    const turn = this.turnOf(bone), T = this.T, away = this.front.clone().applyQuaternion(turn).angleTo(this.front);
    return new T.Quaternion().slerp(turn, T.MathUtils.smoothstep(away, 1.1, 1.6));
  }

  // ---- movement sources ------------------------------------------------------------------------------

  /** A clip of any file with the same skeleton → something `pose` can read; says how well the skeletons agree. `own` — the
   *  file was made on this very skeleton (a piece): its units are known and not guessed. */
  source(clip, srcRoot = null, own = false) {
    const T = this.T;
    const tracks = new Map();
    const shapes = [];
    const lost = [];
    for (const track of clip.tracks) {
      const dot = track.name.lastIndexOf('.');
      const node = track.name.slice(0, dot).replace(/^.*\//, ''), prop = track.name.slice(dot + 1);
      if (prop === 'morphTargetInfluences') {
        const mesh = this.root.getObjectByName(node);
        // glTF cubic tracks store two tangents besides the value at each key.
        const width = track.getValueSize() / (track.createInterpolant.isInterpolantFactoryMethodGLTFCubicSpline ? 3 : 1);
        if (mesh?.morphTargetInfluences && width === mesh.morphTargetInfluences.length) {
          shapes.push({ mesh, at: track.createInterpolant(new Float32Array(width)) });
        }
        continue;
      }
      const i = this.byNode.get(node);
      if (i === undefined) { if (prop === 'quaternion') lost.push(node); continue; }
      const own = tracks.get(i) || {};
      own[prop] = interpolant(track);
      own.times = !own.times || track.times.length > own.times.length ? track.times : own.times;
      tracks.set(i, own);
    }
    // Another file of the same skeleton may be measured in other units: metres against centimetres.
    const unit = srcRoot && srcRoot !== this.root && !own ? this._unit(tracks) : 1;
    // The same bone names on another skeleton would twist the body: compare how bones sit on their parents.
    let off = 0, seen = 0;
    const a = new T.Vector3(), b = new T.Vector3();
    for (const [i, own] of tracks) {
      if (this.parentOf[i] < 0 || i === this.rig.hips || !own.position) continue;
      a.fromArray(own.position.evaluate(0)).multiplyScalar(unit); b.copy(this.rest[i].p);
      if (a.length() < 1e-6 || b.length() < 1e-6) continue;
      seen += 1;
      if (a.angleTo(b) > 0.12 || Math.abs(a.length() / b.length() - 1) > 0.05) off += 1;
    }
    // Two files of one character may stand differently over their armature (turned, in other units).
    const over = new Map();
    if (srcRoot && srcRoot !== this.root) {
      srcRoot.updateMatrixWorld(true);
      for (const i of tracks.keys()) {
        if (this.parentOf[i] >= 0) continue;
        const from = srcRoot.getObjectByName(this.bones[i].name);
        if (!from?.parent) continue;
        const m = new T.Matrix4().copy(this.bones[i].parent.matrixWorld).invert().multiply(from.parent.matrixWorld);
        const d = [new T.Vector3(), new T.Quaternion(), new T.Vector3()];
        m.decompose(...d);
        const same = d[0].length() < 1e-5 && Math.abs(d[1].w) > 0.99999 && Math.abs(d[2].x - 1) < 1e-4;
        if (!same) over.set(i, { m, q: d[1] });
      }
    }
    return { clip, tracks, shapes, over, unit, duration: clip.duration, matched: tracks.size, lost: lost.length, offAxes: seen ? off / seen : 0 };
  }

  /** How many of this figure's units are in one unit of the clip: told by the lengths of the body's bones. Those of clothes
   *  and of a face are moved about by the movement itself and say it only when there is nothing else. */
  _unit(tracks) {
    const at = new this.T.Vector3(), firm = new Set(this.rig.parts.filter(p => p.group === 'body' || p.group === 'hands').map(p => p.id)), body = [], rest = [];
    for (const [i, own] of tracks) {
      const len = this.rest[i].p.length();
      if (this.parentOf[i] < 0 || i === this.rig.hips || !own.position || len < 1e-6) continue;
      const there = at.fromArray(own.position.evaluate(0)).length();
      if (there > 1e-9) (firm.has(this.rig.partOf[i]) ? body : rest).push(len / there);
    }
    const all = body.length >= 3 ? body : [...body, ...rest];
    if (all.length < 3) return 1;
    const usual = all.sort((x, y) => x - y)[all.length >> 1];
    return Math.abs(usual - 1) < 0.02 ? 1 : usual;
  }

  _read(src, i, t, q, p) {
    const own = src?.tracks.get(i);
    q.copy(this.rest[i].q);
    p.copy(this.rest[i].p);
    if (!own) return false;
    t = lapTime(src, t);
    if (own.quaternion) q.fromArray(own.quaternion.evaluate(t));
    if (own.position) p.fromArray(own.position.evaluate(t));
    const over = src.over.get(i);
    if (over) { q.premultiply(over.q); p.applyMatrix4(over.m); } else if (own.position && src.unit > 0 && src.unit !== 1) p.multiplyScalar(src.unit);
    return true;
  }

  /** Local turn and shift of one bone under the layer `stop` (all layers when it is null). */
  local(i, t, doc, sources, stop = null, q = this._q, p = this._p) {
    this._read(sources.base, i, t, q, p);
    if (doc.seam) this._sew(sources.base, i, t, q, p, doc.range);
    const part = this.rig.partOf[i];
    for (const strip of doc.strips) {
      if (strip.part !== part) continue;
      const w = envelope(strip, t), src = sources.strips?.get(strip.id);
      if (!w || !src) continue;
      const q2 = new this.T.Quaternion(), p2 = new this.T.Vector3();
      if (!this._read(src, i, stripTime(strip, src, t), q2, p2)) continue;
      if (strip.meet) this._meet(strip, src, i, t, doc, sources, q2, p2);
      q.slerp(q2, w);
      p.lerp(p2, w);
    }
    for (const layer of activeLayers(doc)) {
      if (stop && layer.id === stop) break;
      this._offset(layer, i, t, q, p);
    }
    return { q, p };
  }

  /** A piece made anew comes out of the frame before it and goes into the frame after it: what it lacks there, in place
   *  and in speed, is given out over its length. Around it nothing changes, so the frames there stay what they were. */
  _meet(strip, src, i, t, doc, sources, q, p) {
    const e = this._edges(strip, src, i, doc, sources), d = new this.T.Vector3(), r = new this.T.Vector3();
    for (const [edge, past] of [[e.in, t - strip.at], [e.out, strip.at + strip.len - t]]) {
      if (!edge) continue;
      const [far, quick] = giveBack(past, strip.len), [turn] = giveBack(past, Math.min(TURN, strip.len));
      r.addScaledVector(edge.r, turn).addScaledVector(edge.rv, quick);
      d.addScaledVector(edge.p, far).addScaledVector(edge.pv, quick);
    }
    q.multiply(turnBy(this.T, r));
    p.add(d);
  }

  /** What a piece lacks at its two ends to be where the movement under it is, bone by bone: { in, out }, each { r, rv, p,
   *  pv } — a turn as an axis by its angle, a shift, and how fast both change towards the inside of the piece. */
  _edges(strip, src, i, doc, sources) {
    const part = this.rig.partOf[i], under = [];
    for (const s of doc.strips) { if (s === strip) break; if (s.part === part && sources.strips?.get(s.id)) under.push(s); }
    const key = `${[...under, strip].map(s => [s.id, s.on, s.at, s.len, s.from, s.rate, s.loop, s.fadeIn, s.fadeOut].join()).join(';')}|${doc.seam && (doc.range || true)}|${doc.fps}`;
    const base = sources.base || this, all = this._met.get(base) || new Map();  // a clip put upright and the same clip as it came are asked by turns
    const mine = all.get(strip.id) || new Map();  // and with all that lies under it or only with a part of that: both are kept, the old ones go
    let kept = mine.get(key);
    if (!kept || kept.src !== src) {
      if (mine.size > 3) mine.delete(mine.keys().next().value);
      mine.set(key, kept = { src, bones: new Map() });
      this._met.set(base, all.set(strip.id, mine));
    }
    if (kept.bones.has(i)) return kept.bones.get(i);
    const T = this.T, end = sources.base?.duration ?? 0, from = strip.at, to = strip.at + strip.len, step = 1 / (doc.fps || 30), below = { ...doc, strips: under, layers: [] };
    const lack = t => {
      const q = new T.Quaternion(), p = new T.Vector3(), q2 = new T.Quaternion(), p2 = new T.Vector3();
      this.local(i, t, below, sources, null, q, p);
      this._read(src, i, stripTime(strip, src, t), q2, p2);
      return { r: axisOf(T, q2.invert().multiply(q)), p: p.clone().sub(p2) };
    };
    const inside = t => { const x = (strip.from || 0) + (t - strip.at) * (strip.rate || 1); return x >= -1e-6 && x <= src.duration + 1e-6; };
    const side = (t, out) => {
      const now = lack(t), before = t + out * step, none = () => new T.Vector3();
      if (before < -1e-6 || before > end + 1e-6 || !inside(before)) return { ...now, rv: none(), pv: none() };
      const was = lack(before);
      sameWay(was.r, now.r);
      return { ...now, rv: now.r.clone().sub(was.r).divideScalar(step), pv: now.p.clone().sub(was.p).divideScalar(step) };
    };
    const edges = { in: from > step / 2 || this.cyclic ? side(from, -1) : null, out: to < end - step / 2 || this.cyclic ? side(to, 1) : null };
    kept.bones.set(i, edges);
    return edges;
  }

  _offset(layer, i, t, q, p) {
    const c = layer.bones[this.names[i]];
    if (!c) return;
    if (c.r?.length) q.multiply(this._turn(evalCurve(c.r, t, 3), layer.weight));
    if (c.p?.length && this.toLocal[i]) p.add(new this.T.Vector3(...evalCurve(c.p, t, 3)).multiplyScalar(layer.weight).applyMatrix3(this.toLocal[i]));
  }

  _turn(v, w = 1) {
    const q = new this.T.Quaternion().setFromEuler(new this.T.Euler(v[0] / DEG, v[1] / DEG, v[2] / DEG));
    return w === 1 ? q : new this.T.Quaternion().slerp(q, w);
  }

  // ---- the pose --------------------------------------------------------------------------------------

  /** Does the base clip end the way it begins? The way the figure has gone meanwhile does not matter. */
  repeats(sources, duration) {
    this.gap = null;
    if (!sources.base || duration < 0.2) return false;
    const T = this.T, p = new T.Vector3(), a = new T.Quaternion(), b = new T.Quaternion(), mid = new T.Quaternion();
    let moves = false, gap = null;
    for (let i = 0; i < this.bones.length; i += 1) {
      if (!this._read(sources.base, i, 0, a, p)) continue;
      this._read(sources.base, i, duration, b, p);
      const apart = a.angleTo(b) * DEG;
      let range = 0;
      for (const k of [0.15, 0.3, 0.45, 0.6, 0.75, 0.9]) { this._read(sources.base, i, duration * k, mid, p); range = Math.max(range, a.angleTo(mid) * DEG); }
      moves = moves || range > 1;
      // a seam drawn by hand rarely closes to a degree: small against the movement itself, it is still a cycle
      if (apart > 3 && (apart > 20 || apart > 0.35 * range)) return false;
      if (apart > (gap?.angle || 0)) gap = { i, angle: apart };
    }
    this.gap = moves && gap?.angle > 3 ? gap : null;
    return moves;
  }

  /** What each bone lacks at the end of the base clip — of its piece `range`, when only that goes out — to be where it
   *  began; the way the figure has gone stays. */
  seams(src, range = null) {
    const [from, to] = range || [0, src.duration], key = `${from}|${to}`;
    if (src.seams?.key === key) return src.seams.of;
    const T = this.T, out = new Map(), q0 = new T.Quaternion(), p0 = new T.Vector3(), q1 = new T.Quaternion(), p1 = new T.Vector3();
    src.seams = { key, of: out };
    for (const i of src.tracks.keys()) {
      this._read(src, i, from, q0, p0);
      this._read(src, i, to, q1, p1);
      const p = p0.clone().sub(p1);
      if (this.parentOf[i] < 0 || i === this.rig.hips) {
        const up = new T.Vector3(0, 1, 0), way = p.clone();
        if (this.toLocal[i]) { up.applyMatrix3(this.toLocal[i]); const m = this.toLocal[i].clone().invert(); way.applyMatrix3(m); }
        if (Math.hypot(way.x, way.z) > 0.1 * this.height) p.copy(up.multiplyScalar(way.y));
      }
      const q = q1.clone().invert().multiply(q0);  // its own for every bone
      if (q.w < 0) q.set(-q.x, -q.y, -q.z, -q.w);
      if (2 * Math.acos(Math.min(1, q.w)) * DEG > 0.05 || p.length() > 1e-6) out.set(i, { q, p });
    }
    return out;
  }

  /** The ends of the cycle meet: what is missing is given out evenly over the clip, or over the piece of it that goes out. */
  _sew(src, i, t, q, p, range = null) {
    const s = src && this.seams(src, range).get(i), done = range ? (t - range[0]) / (range[1] - range[0]) : lapTime(src, t) / (src.lap || src.duration), k = s ? Math.min(1, Math.max(0, done)) : 0;
    if (!k) return;
    q.multiply(new this.T.Quaternion().slerp(s.q, k));
    p.addScaledVector(s.p, k);
  }
  sewn(src, range = null) { return src ? [...this.seams(src, range).keys()].map(i => this.names[i]) : []; }

  /** Compute the parts that move by themselves; call it again after any change of the assembly. */
  enliven(doc, sources, duration) {
    this.springs = null;
    this.autos = compile(this, doc.autos, duration, this.cyclic);
    if (this.autos.empty) this.autos = null;
    this.springs = settle(this, doc, sources, duration, this.cyclic);
  }

  /** The skin around every bone at rest, read once. */
  get skin() { return this._skin || (this._skin = skinPoints(this.T, this)); }
  girth(i) { return this.skinned ? girthOf(this.T, this, this.skin, i) : 0; }

  /** What the bone does by itself at `t` after its own turn: small movements first, the swing over them. */
  _alone(i, t) {
    const a = this.autos?.turn(i, t, new this.T.Quaternion()), b = swingAt(this.springs, i, t, this._s, this._s2);
    return a && b ? a.multiply(b) : a || (b ? b.clone() : null);
  }

  /** What weighs the figure, null when it does not stand on feet. */
  get scales() { return this._scales === undefined ? (this._scales = scales(this.T, this)) : this._scales; }
  /** What tells how the figure bears itself, or null: `mechanics.mjs`. */
  get gauge() { return this._gauge === undefined ? (this._gauge = gauge(this.T, this)) : this._gauge; }

  /** The figure as a body with an inside, null for a bare skeleton. */
  get solid() { return this._solid === undefined ? (this._solid = solids(this.T, this)) : this._solid; }

  /** Set the whole skeleton to the moment `t` of the assembly. `sources`: { base, strips: Map, face }. `whole` false: the
   *  pose will be mixed with another one, and what is counted from a pose (`settle`) is counted from the mixture. */
  pose(t, doc, sources, lively = true, whole = true) {
    resetVolume(this, whole ? doc : null);
    this.bones.forEach((b, i) => {
      const { q, p } = this.local(i, t, doc, sources);
      b.quaternion.copy(q);
      const own = this.autos?.turn(i, t, this._s);
      if (own) b.quaternion.multiply(own);
      b.quaternion.normalize();
      b.position.copy(p);
    });
    this.root.updateMatrixWorld(true);
    for (const pin of doc.pins) {
      const { w: held, at: when, laps } = heldAt(pin, t), limb = this.rig.limbs[pin.limb], w = held && held * (1 - freed(doc, pin, t));
      if (!w || !limb) continue;
      const at = new this.T.Vector3(...pin.pos);  // in a clip made to play in place the floor goes under the figure, and the foot with it
      // (it comes to where it lands and leaves from where it takes off: before and after there is no ground to go with)
      if (pin.drift) at.addScaledVector(new this.T.Vector3(...pin.drift), Math.min(Math.max(when, pin.at + pin.fadeIn), pin.at + pin.len - pin.fadeOut) - pin.since);
      if (laps && pin.over) at.addScaledVector(new this.T.Vector3(...pin.over), -laps);
      if (pin.ground) {  // the point it stands on is held; how the foot rolls over that point stays from the clip
        const tip = limb.toe >= 0 ? limb.toe : limb.end, of = i => this.bones[i].getWorldPosition(new this.T.Vector3()), toe = of(tip);
        at.y = Math.max(toe.y, standOf(this).world[tip].y);
        at.sub(toe).add(of(limb.end));
        at.y = Math.max(at.y, standOf(this).world[limb.end].y);
      }
      this.solveLimb(limb, at, pin.quat ? new this.T.Quaternion(...pin.quat) : null, w);
    }
    if (doc.floor) this._keepAbove();
    this._nod(t, doc, sources);
    if (lively && this.springs) {
      for (const i of this.springs.byBone.keys()) this.bones[i].quaternion.multiply(swingAt(this.springs, i, t, this._s, this._s2)).normalize();
      this.root.updateMatrixWorld(true);
    }
    if (sources.helpers) {  // a joint the bench has turned takes the helper bones of the clip with it: from the clip as it came, before it was put upright
      const { before } = sources.base || {}, clip = before ? { ...sources, base: before } : sources, bare = { ...doc, layers: [] }, q = new this.T.Quaternion(), p = new this.T.Vector3();
      const of = i => (i === undefined || !doc.strips.length ? bare : { ...bare, strips: doc.strips.filter(s => s.part === this.rig.partOf[i] && sources.strips?.get(s.id)?.tracks.has(i)) });
      sources.helpers.follow((i, helper) => this.local(i, t, of(helper), clip, null, q, p).q.clone(), doc.strips.length > 0);
    }
    this._shapes(t, doc, sources);
    if (whole) this.settle(volumeOf(doc));
  }

  /** What follows from the pose by itself, in the order of a game: helper bones, then the shapes that go with the joints. */
  settle(volume = []) {
    resetVolume(this);
    this.laws?.apply();
    this.fixes.apply();
    this.wrinkles?.apply();
    applyVolume(this, volume);
  }

  /** The neck and the head: the bones over the chest up to the one that carries the face, from below; a figure that has no face yet has a head too. */
  get headChain() {
    if (this._chain) return this._chain;
    const own = i => this.rig.partOf[i] === 'head', chain = [];
    for (let i = this.faceSpot()?.bone ?? headOf(this); i >= 0; i = this.parentOf[i]) if (own(i)) chain.unshift(i); else if (chain.length) break;
    this._chain = chain;
    return chain;
  }

  /** How the head of the face track is turned at `t`: [yaw, pitch, roll] in degrees with the strength it counts by. */
  headAt(t, doc, sources) {
    if (this.live?.head) return this.live.head;
    const track = sources.face, k = doc.face && track?.head?.length >= track?.n * 3 ? (doc.face.head || 0) * envelope(doc.face, t) : 0;
    if (!k) return null;
    const x = Math.min(track.n - 1, Math.max(0, (t - doc.face.at + (doc.face.from || 0)) * track.fps)), a = Math.floor(x), b = Math.min(track.n - 1, a + 1);
    return [0, 1, 2].map(c => k * (track.head[a * 3 + c] * (1 - x + a) + track.head[b * 3 + c] * (x - a)));
  }

  /** The head goes with the face that was filmed apart from the body: over what the clip does with it, shared by the neck. */
  _nod(t, doc, sources) {
    this.turnHead(this.headAt(t, doc, sources));
  }

  /** Apply [yaw, pitch, roll] to the pose already put on the neck and head. */
  turnHead(turn) {
    if (!turn?.some(v => Math.abs(v) > 0.01)) return;
    const chain = this.headChain;
    if (!chain.length) return;
    const T = this.T, up = new T.Vector3(0, 1, 0), side = up.clone().cross(this.front), frame = new T.Quaternion().setFromRotationMatrix(new T.Matrix4().makeBasis(side, up, this.front)), below = this.parentOf[chain[0]];
    if (below >= 0) frame.premultiply(this.turnOf(below));
    const [yaw, pitch, roll] = turn.map(v => v / DEG), whole = new T.Quaternion().setFromEuler(new T.Euler(pitch, yaw, roll, 'YXZ')), part = frame.clone().multiply(new T.Quaternion().slerp(whole, 1 / chain.length)).multiply(frame.clone().invert());
    for (const i of chain) this._spin(this.bones[i], part);
  }

  /** Legs that go through the floor are bent until neither the ankle nor the toe is lower than when it stands. */
  _keepAbove() {
    for (const limb of Object.values(this.rig.limbs)) {
      if (!limb.stands) continue;
      const of = i => this.bones[i].getWorldPosition(new this.T.Vector3()), end = of(limb.end);
      const deep = Math.max(...[limb.end, limb.toe].filter(i => i >= 0).map(i => standOf(this).world[i].y - (i === limb.end ? end : of(i)).y));
      if (deep > 1e-5) this.solveLimb(limb, end.setY(end.y + deep));
    }
  }

  /** One moment of a face track on the shapes, with the strength `w`: `x` is the frame, `takes` — which channels. */
  _lay(face, x, w, takes = null) {
    const width = face.channels.length, a = Math.floor(Math.min(face.n - 1, Math.max(0, x))), b = Math.min(face.n - 1, a + 1), k = Math.min(1, Math.max(0, x - a));
    face.channels.forEach((channel, j) => {
      if (takes && !takes(channel)) return;
      const v = face.data[a * width + j] * (1 - k) + face.data[b * width + j] * k;
      for (const s of this.shapesOf(channel)) { const inf = s.mesh.morphTargetInfluences; inf[s.index] += (v - inf[s.index]) * w; }
    });
  }

  /** Where a shape of the common names is on this figure: [{ mesh, index }]. */
  shapesOf(channel) { return (this.shapeByKey.get(shapeKey(channel)) || []).flatMap(n => this.shapes.get(n)); }

  /** Shapes that set themselves by the others and by the joints (`correctives.mjs`): by their names, or by the rules of the
   *  model when it has them. `between`: what is set so and is no shape to pull by hand. With the rules come the laws of the
   *  bones no clip moves (`bonelaws.mjs`). */
  setCorrectives(rules) {
    this.laws = boneLaws(this.T, this, rules?.bones);
    this.fixes = correctives(this.T, this, rules?.rules ? rules : null);
    this.between = this.fixes.shapes;
  }

  /** How its joints bend: as the files beside the model tell. `limits` — how far they go, people's for what is not told; `reference` —
   *  the rig it follows: which bone is what, the axes of its elbows and knees and the zero of its hands and feet, read off its rest without the file. */
  setJoints(told) {
    this._know(told?.reference?.bones);
    this.reference = referenceOf(this.T, this, told?.reference);
    if (this.reference?.other) this._know(told.named);  // the names of another rig tell nothing of this one, those a person has given do
    this._hinge = this.reference?.hinges.size ? new Map(this.reference.hinges) : null;
    this._ends = this._stood = this._scales = this._gauge = this._shares = undefined;  // what has been told from the old zeros
    this.setLimits(told?.limits);
  }
  setLimits(told) { this.limits = limitsFrom(told, isHuman(this)); }

  /** How strong a shape of the model is on the face now, by its own name. */
  shapeNow(name) { const s = this.shapes.get(name)?.[0]; return s ? s.asked ?? s.mesh.morphTargetInfluences[s.index] : 0; }

  /** The folds of the skin (`wrinkles.mjs`), how strong: 0 takes them off. Returns whether this face can have them. */
  setWrinkles(amount) {
    if (!amount) { this.wrinkles?.dispose(); this.wrinkles = null; return true; }
    this.wrinkles ??= new Wrinkles(this.T, this);
    this.wrinkles.amount = amount;
    this.wrinkles.apply();
    return this.wrinkles.ok;
  }

  /** Where the face is: the surface its shapes move. { bone, at, size }: `at` in the space of the bone that carries it.
   *  Null for a figure without shapes of a face. */
  faceSpot() { return this._spot === undefined ? (this._spot = faceSpotOf(this.T, this.root, this.bones, key => this.shapesOf(key))) : this._spot; }

  /** The same track with the strengths the shapes of this face need to go as far as the face of the video. */
  faceTrack(track) {
    if (hasVoiceHandoff(track)) return track;
    this._fits ??= new WeakMap();
    if (!this._fits.has(track)) {
      const fit = fitFace(track, (track.moves?.by !== 'surface' && this.seenFace) || this._faceShapes(), this._faceShapes());
      this._fits.set(track, this.speaks ? { ...fit, track: asVisemes(fit.track) } : fit);
    }
    return this._fits.get(track).track;
  }

  /** One moment of a face that is played right now, by the same measure as a track. */
  fitLive(track) {
    if (this._liveFit?.of === track) return this._liveFit.track;
    const fit = fitFace(track, this.seenFace || this._faceShapes(), this._faceShapes()).track;
    this._liveFit = { of: track, track: this.speaks ? asVisemes(fit) : fit };
    return this._liveFit.track;
  }

  /** The shapes as the reader of the video sees them on this face (`facecards.mjs`): better than the surface tells, unless
   *  the reader does not make out this face. @returns whether it is gone by */
  setSeenFace(seen) {
    const surface = this._faceShapes();
    this.seenFace = seen && surface && !believable(seen, surface) ? null : seen; this._fits = undefined;
    return Boolean(this.seenFace);
  }

  /** Puts the shapes of the face at given strengths over the rest pose: for a picture. */
  showShapes(strengths) {
    this.bones.forEach((b, i) => { const { p, q, s } = this.rest[i]; b.position.copy(p); b.quaternion.copy(q); b.scale.copy(s); });
    for (const list of this.shapes.values()) for (const s of list) s.mesh.morphTargetInfluences[s.index] = 0;
    for (const [channel, v] of Object.entries(strengths)) for (const s of this.shapesOf(channel)) s.mesh.morphTargetInfluences[s.index] = v;
    this.root.updateMatrixWorld(true);
    this.fixes.apply();
    this.wrinkles?.apply();
  }

  /** What every shape does to the surface of the face, all the meshes of the face together. */
  _faceShapes() {
    if (this._measured !== undefined) return this._measured;
    const own = c => this.shapesOf(c), T = this.T, p = new T.Vector3(), q = new T.Vector3();
    const meshes = [...new Set(FACE_SHAPES.flatMap(c => own(c).map(s => s.mesh)))], starts = new Map();
    let count = 0;
    for (const m of meshes) { starts.set(m, count); count += m.geometry.attributes.position.count; }
    const position = new Float32Array(count * 3), moved = new Map(), place = m => (m.isSkinnedMesh ? m.bindMatrix : m.matrixWorld);
    for (const m of meshes) for (let i = 0, a = m.geometry.attributes.position; i < a.count; i += 1) p.fromBufferAttribute(a, i).applyMatrix4(place(m)).toArray(position, (starts.get(m) + i) * 3);
    for (const c of FACE_SHAPES) {
      const list = own(c), out = list.length ? new Float32Array(count * 3) : null;
      for (const { mesh, index } of list) {
        const a = mesh.geometry.morphAttributes.position?.[index], b = mesh.geometry.attributes.position, turn = new T.Matrix3().setFromMatrix4(place(mesh));
        for (let i = 0; a && i < a.count; i += 1) { p.fromBufferAttribute(a, i); if (!mesh.geometry.morphTargetsRelative) p.sub(q.fromBufferAttribute(b, i)); p.applyMatrix3(turn).toArray(out, (starts.get(mesh) + i) * 3); }
      }
      if (out) moved.set(c, out);
    }
    this._measured = measureShapes(position, moved);
    return this._measured;
  }

  /** How many channels of a face track this character has shapes for. */
  canPlay(track) { return track.channels.filter(c => this.shapeByKey.has(shapeKey(c)) || (this.speaks && /^(mouth|jaw|tongue)/.test(c))).length; }

  _shapes(t, doc, sources) {
    if (!this.shapes.size) return;
    for (const list of this.shapes.values()) for (const s of list) s.mesh.morphTargetInfluences[s.index] = s.rest ?? 0;
    for (const s of sources.base?.shapes || []) {
      const v = s.at.evaluate(lapTime(sources.base, t));
      for (let i = 0; i < v.length; i += 1) s.mesh.morphTargetInfluences[i] = v[i];
    }
    if ((doc.wrinkles || 0) !== (this._folded || 0)) { this._folded = doc.wrinkles || 0; this.setWrinkles(this._folded); }
    const { live } = this, face = doc.face && sources.face && this.faceTrack(sources.face), w = face ? envelope(doc.face, t) : 0;
    if (w && (!live || live.only)) this._lay(face, (t - doc.face.at + (doc.face.from || 0)) * face.fps, w);
    // the person before the camera, while there is one, plays instead of the track — or only what `live.only` lets him
    if (live?.track) this._lay(this.fitLive(live.track), 0, 1, live.only);
    for (const auto of this.autos?.shapes || []) {
      const v = auto.at(t);
      for (const s of this.shapes.get(auto.name) || []) s.mesh.morphTargetInfluences[s.index] = Math.max(s.mesh.morphTargetInfluences[s.index], v);
    }
    for (const layer of activeLayers(doc)) {
      for (const [name, keys] of Object.entries(layer.shapes)) {
        const v = evalCurve(keys, t, 1)[0] * layer.weight;
        for (const s of this.shapes.get(name) || []) s.mesh.morphTargetInfluences[s.index] += v;
      }
    }
    for (const auto of this.autos?.shapes || []) {
      const open = 1 - Math.min(1, auto.at(t));
      if (open < 1) for (const c of auto.yields) for (const s of this.shapesOf(c)) s.mesh.morphTargetInfluences[s.index] *= open;
    }
  }

  // ---- inverse kinematics ----------------------------------------------------------------------------

  _spin(bone, turn) {
    const T = this.T;
    const parent = bone.parent.getWorldQuaternion(new T.Quaternion());
    const world = bone.getWorldQuaternion(new T.Quaternion());
    bone.quaternion.copy(parent.invert().multiply(turn).multiply(world)).normalize();
    bone.updateMatrixWorld(true);
  }

  /** Bend a limb so that its end comes to `target` (metres of the scene); returns how far it could not reach. The lower bone turns round the axis
   *  the rig of the model tells for the joint; where none is told, or a movement has bent it otherwise, round that of the bend it has. */
  solveLimb(limb, target, turn = null, w = 1) {
    const T = this.T;
    const [upper, lower, end] = [this.bones[limb.upper], this.bones[limb.lower], this.bones[limb.end]];
    const at = o => o.getWorldPosition(new T.Vector3());
    const a = at(upper), b = at(lower), c = at(end);
    const endTurn = end.getWorldQuaternion(new T.Quaternion());
    const goal = c.clone().lerp(target, w);
    const ab = b.clone().sub(a), bc = c.clone().sub(b);
    const axis = ab.clone().cross(bc).normalize(), hinge = hingeOf(T, this, limb), bend = ab.angleTo(bc) * DEG, told = this.reference?.hinges.has(limb);
    // a straight limb does not say where it bends, one a little over-stretched says it wrong: the joint itself knows. It is
    // asked little by little: a limb that trembles about one bend would else turn over and back
    const less = (v, none, all) => Math.min(1, Math.max(0, (v - none) / (all - none))), along = ab.clone().normalize();
    const asked = told ? less(offHinge(this, limb, hinge, along, bc.clone().normalize()), 0.35, 0.15) : Math.max(less(bend, 1.2, 0.6), less(bend, 14, 6) * less(axis.dot(hinge), 0, -0.5));
    if (asked > 0) {
      const lies = told ? hinge.dot(along) : 0, own = hinge.addScaledVector(along, -hinge.dot(along)).normalize();
      let off = bend < 1e-4 ? 0 : Math.atan2(own.clone().cross(axis).dot(along), own.dot(axis));
      // one that is bent right back goes always the same way over, by the side it lies to at rest, or it would jump between the two; nearly straight it is
      // asked whole there, and goes the short way; a joint the rig tells of is asked whole there always
      const side = told || bend < 6 ? 0 : sideOf(this, limb);
      if (side * off < -Math.PI / 2) off += side * 2 * Math.PI;
      axis.copy(own).applyAxisAngle(along, off * (1 - asked)).multiplyScalar(Math.sqrt(Math.max(0, 1 - lies * lies))).addScaledVector(along, lies * asked).normalize();
      if (!told) {  // an axis that is guessed lies across the limb: it is laid straight first
        this._spin(lower, new T.Quaternion().setFromUnitVectors(bc.clone().normalize(), along));
        bc.copy(along.clone().multiplyScalar(bc.length()));
      }
    }
    // turned round the axis the end goes along a circle: how far from the root it is there, farthest and nearest
    const aside = axis.clone().multiplyScalar(bc.dot(axis)), flat = bc.clone().sub(aside), P = ab.dot(flat), Q = ab.dot(axis.clone().cross(flat));
    const swings = Math.hypot(P, Q) || 1e-12, middle = ab.lengthSq() + bc.lengthSq() + 2 * ab.dot(aside), far = Math.sqrt(middle + 2 * swings), near = Math.sqrt(Math.max(0, middle - 2 * swings));
    const reach = Math.min(far * 0.9995, Math.max(near * 1.001 + 1e-5, goal.distanceTo(a)));
    // from where it is straight it bends the way the joint goes
    this._spin(lower, new T.Quaternion().setFromAxisAngle(axis, Math.atan2(Q, P) + Math.acos(Math.min(1, Math.max(-1, (reach * reach - middle) / (2 * swings))))));
    this._spin(upper, new T.Quaternion().setFromUnitVectors(at(end).sub(a).normalize(), goal.clone().sub(a).normalize()));
    const parent = end.parent.getWorldQuaternion(new T.Quaternion());
    const world = turn ? endTurn.clone().slerp(turn, w) : endTurn;
    end.quaternion.copy(parent.invert().multiply(world)).normalize();
    end.updateMatrixWorld(true);
    return at(end).distanceTo(goal);
  }

  // ---- corrections by hand ---------------------------------------------------------------------------

  /** Turn of the bone in the active layer that gives its present pose, in degrees, near the previous key. */
  offsetNow(i, t, doc, sources, layer) {
    const under = this.local(i, t, doc, sources, layer.id, new this.T.Quaternion(), new this.T.Vector3());
    const over = new this.T.Quaternion();
    const all = activeLayers(doc);
    for (const l of all.slice(all.findIndex(l => l.id === layer.id) + 1)) this._offset(l, i, t, over, new this.T.Vector3());
    const own = this._alone(i, t);
    if (own) over.multiply(own);
    const d = under.q.clone().invert(), led = sources.helpers?.led.get(i);
    if (led) d.multiply(led);  // a helper bone has come this far after its joint: that is no correction of its own
    d.multiply(this.bones[i].quaternion);
    const eased = sources.helpers?.eased.get(i);
    if (eased) d.multiply(eased);  // nor is the roll its law has given an upper bone
    d.multiply(over.invert()).normalize();
    if (d.w < 0) d.set(-d.x, -d.y, -d.z, -d.w);
    const e = new this.T.Euler().setFromQuaternion(d);
    const near = evalCurve(layer.bones[this.names[i]]?.r, t, 3);
    const v = [e.x, e.y, e.z].map(x => x * DEG / Math.max(0.05, layer.weight));
    return v.map((x, k) => x - 360 * Math.round((x - near[k]) / 360));
  }

  /** A bone is turned to where a hand has it in the scene, and the layer keeps that at `t`. The turn a person gives is that of the limb: `eased` is what the law of the bone
   *  had rolled it by when the hand took it (`Helpers.eased`) — by what it is now, every move of the hand would count the roll of the one before once more. */
  turnTo(i, turn, eased, t, doc, sources, layer, spread, duration) {
    const bone = this.bones[i];
    bone.quaternion.copy(bone.parent.getWorldQuaternion(new this.T.Quaternion()).invert().multiply(turn));
    if (eased) bone.quaternion.multiply(eased);
    bone.quaternion.normalize();
    bone.updateMatrixWorld(true);
    sources.helpers?.eased.delete(i);
    this.keep([i], t, doc, sources, layer, spread, duration);
  }

  /** Write the present turns of these bones into the layer as keys at `t`. */
  keep(list, t, doc, sources, layer, spread, duration) {
    const values = list.map(i => this.offsetNow(i, t, doc, sources, layer));
    list.forEach((i, k) => correct(layer.bones, this.names[i], 'r', t, values[k], spread, duration, this.cyclic));
  }

  _fingerAxes() {
    const T = this.T, out = new Map();
    for (const side of ['L', 'R']) {
      const f = this.rig.fingers[side], limb = this.rig.limbs[`arm${side}`];
      const first = f.index || f.middle, last = f.pinky || f.ring;
      if (!limb || !first || !last || first === last) continue;
      const wrist = this.restWorld[limb.end];
      const knuckle = list => this.restWorld[list[0]];
      const along = knuckle(first).clone().add(knuckle(last)).multiplyScalar(0.5).sub(wrist).normalize();
      const across = knuckle(first).clone().sub(knuckle(last)).normalize();  // from the little finger to the index one
      const palm = along.clone().cross(across).multiplyScalar(side === 'L' ? 1 : -1).normalize();
      for (const [name, chain] of Object.entries(f)) {
        chain.forEach((i, k) => {
          const next = chain[k + 1];
          const dir = next !== undefined ? this.restWorld[next].clone().sub(this.restWorld[i])
            : k > 0 ? this.restWorld[i].clone().sub(this.restWorld[chain[k - 1]]) : along.clone();
          const to = name === 'thumb' ? across.clone().multiplyScalar(-0.8).add(palm.clone().multiplyScalar(0.6)) : palm;
          const inv = this.bones[i].getWorldQuaternion(new T.Quaternion()).invert();
          out.set(i, {
            curl: dir.clone().normalize().cross(to).normalize().applyQuaternion(inv),
            fan: palm.clone().applyQuaternion(inv), k, last: next === undefined && chain.length > 3, name,
          });
        });
      }
    }
    return out;
  }

  /** Bend (degrees at the middle joint) and spread the fingers of a hand from their present pose. */
  bendFingers(side, bend, fan, only = null) {
    const share = [0.75, 1, 0.7, 0], fanOf = { index: 1, middle: 0.2, ring: -0.6, pinky: -1.2 };
    const moved = [];
    for (const [name, chain] of Object.entries(this.rig.fingers[side])) {
      if (only && name !== only) continue;
      chain.forEach((i, k) => {
        const a = this.fingerAxes.get(i);
        if (!a || a.last || k > 2) return;
        const part = name === 'thumb' ? [0.3, 0.6, 0.8][k] : share[k];
        const bone = this.bones[i];
        if (bend) bone.quaternion.multiply(new this.T.Quaternion().setFromAxisAngle(a.curl, bend * part / DEG));
        if (fan && k === 0 && fanOf[name]) bone.quaternion.multiply(new this.T.Quaternion().setFromAxisAngle(a.fan, fan * fanOf[name] * (side === 'L' ? 1 : -1) / DEG));
        moved.push(i);
      });
    }
    this.root.updateMatrixWorld(true);
    return moved;
  }

  // ---- reading the result ----------------------------------------------------------------------------

  /** Turn of a bone from its rest over the whole clip, in degrees and without 360° leaps: [[x…], [y…], [z…]]. */
  curves(i, doc, sources, duration, fps, stop = null) {
    const n = Math.max(2, Math.round(duration * fps) + 1), out = [[], [], []];
    const rest = this.rest[i].q.clone().invert(), e = new this.T.Euler();
    for (let f = 0; f < n; f += 1) {
      const { q } = this.local(i, Math.min(duration, f / fps), doc, sources, stop);
      e.setFromQuaternion(rest.clone().multiply(q).normalize());
      [e.x, e.y, e.z].forEach((x, k) => {
        const v = x * DEG, prev = f ? out[k][f - 1] : v;
        out[k].push(v - 360 * Math.round((v - prev) / 360));
      });
    }
    return out;
  }

  trail(i, doc, sources, from, to, fps) {
    const points = [];
    for (let t = from; t <= to + 1e-6; t += 1 / fps) {
      this.pose(Math.min(t, to), doc, sources);
      points.push(this.bones[i].getWorldPosition(new this.T.Vector3()));
    }
    return points;
  }

  /** The bones at rest and everything they stand on, for a file of the skeleton alone (glb.mjs `skeletonGlb`). */
  skeleton() {
    const index = new Map(this.bones.map((b, i) => [b, i])), out = [], at = new Map();
    const holds = o => { let yes = false; o.traverse(x => { if (index.has(x)) yes = true; }); return yes; };
    const walk = (o, parent) => {
      if (!holds(o)) return;
      const i = index.get(o), rest = i === undefined ? { p: o.position, q: o.quaternion, s: o.scale } : this.rest[i];
      at.set(o, out.length);
      out.push({ name: i === undefined ? nameOf(o) || 'Figure' : this.names[i], parent, p: rest.p.toArray(), q: rest.q.toArray(), s: rest.s.toArray(), bone: i !== undefined });
      o.children.forEach(c => walk(c, at.get(o)));
    };
    walk(this.root, -1);
    return out;
  }

  /** Local turns and shifts of these bones on every outgoing frame. */
  bake(doc, sources, from, to, fps) {
    const time = outTime(doc, from, to), n = Math.max(2, Math.round(time.long * fps) + 1);
    const times = Float32Array.from({ length: n }, (_, f) => f / fps);
    const tracks = this.names.map(name => ({ name, rotation: new Float32Array(n * 4), translation: new Float32Array(n * 3) }));
    const shapes = [...new Set([...this.shapes.values()].flat().map(s => s.mesh))]
      .map(mesh => ({ mesh, name: nodeOf(mesh), nodeIndex: mesh.userData.glbNodeIndex, weights: new Float32Array(n * mesh.morphTargetInfluences.length) }));
    const capture = volumeTrack(this, doc, n, nodeOf);
    // Keep an exact final sample even when the source ends between two output
    // frames. Otherwise the skin can stay compressed as the bones reach rest.
    if (capture && time.long > 0) times[n - 1] = time.long;
    const prev = this.names.map(() => new this.T.Quaternion(0, 0, 0, 0));
    for (let f = 0; f < n; f += 1) {
      this.pose(time.at(capture && f === n - 1 ? time.long : f / fps), doc, sources);
      capture?.read(f);
      this.bones.forEach((b, i) => {
        const q = b.quaternion.clone();
        if (f && q.dot(prev[i]) < 0) q.set(-q.x, -q.y, -q.z, -q.w);
        prev[i].copy(q);
        q.toArray(tracks[i].rotation, f * 4);
        b.position.toArray(tracks[i].translation, f * 3);
      });
      shapes.forEach(s => s.weights.set(s.mesh.morphTargetInfluences, f * s.mesh.morphTargetInfluences.length));
    }
    const volume = capture?.finish();
    return { times, tracks, shapes, fps, ...(volume?.length ? { volume } : {}) };
  }

  /** The face of a baked clip as a track by the names of its shapes: for a clip that goes out without meshes. */
  faceOf({ times, shapes, fps }) {
    const n = times.length, rows = [];
    for (const [name, [{ mesh, index }]] of this.shapes) {
      const { weights } = shapes.find(s => s.mesh === mesh), width = weights.length / n;
      const row = Array.from({ length: n }, (_, f) => Number(weights[f * width + index].toFixed(4)));
      if (row.some(v => Math.abs(v) > 1e-3)) rows.push([name, row]);
    }
    return rows.length ? { source: 'BuildBible', fps, n, channels: rows.map(([name]) => name), data: Array.from({ length: n }, (_, f) => rows.map(([, row]) => row[f])).flat() } : null;
  }

  /**
   * Look at every frame of the result: feet that slide or sink while they stand, joints that jump or bend too far.
   * `brief`: only the weight and the laws of movement, for one who has yet to put the clip upright.
   * `at`: the moment of the movement shown at a second of what is looked at, for a clip whose pace is changed (take.mjs).
   * Returns marks { kind, part, bone, from, to, value, limit, unit, text } sorted by time, and apart from them `hints` of the
   * same form: where the movement is lifeless though nothing in it is wrong (stiff.mjs).
   */
  check(doc, sources, duration, fps, brief = false, at = null) {
    const T = this.T, n = Math.max(2, Math.round(duration * fps) + 1), marks = [], { world: stood, turn: stoodTurn } = standOf(this);
    const feet = Object.entries(this.rig.limbs).filter(([, l]) => l.stands).map(([id, l]) => ({ id, l, rows: [] }));
    const hips = [], turns = this.bones.map(() => []), stands = [], weigh = this.scales, weighed = [], bears = this.gauge, borne = [], solid = brief ? null : this.solid, inside = [], life = brief ? null : watchLife(this);
    for (let f = 0; f < n; f += 1) {
      const t = Math.min(duration, f / fps);
      this.pose(at ? at(t) : t, doc, sources);
      if (this.rig.hips >= 0) hips.push(this.bones[this.rig.hips].getWorldPosition(new T.Vector3()));
      feet.forEach(foot => {
        const ankle = this.bones[foot.l.end].getWorldPosition(new T.Vector3());
        const toe = foot.l.toe >= 0 ? this.bones[foot.l.toe].getWorldPosition(new T.Vector3()) : ankle;
        const lift = foot.l.toe >= 0 ? toe.y - stood[foot.l.toe].y : ankle.y - stood[foot.l.end].y;
        const turn = this.bones[foot.l.end].getWorldQuaternion(new T.Quaternion()).multiply(stoodTurn[foot.l.end].clone().invert()), home = stood[foot.l.end], tip = (foot.l.toe >= 0 ? stood[foot.l.toe].clone().sub(home) : this.front.clone().multiplyScalar(0.1 * this.height)), back = tip.clone().setY(0).multiplyScalar(-0.35).setY(tip.y);
        foot.rows.push({ point: toe, ankle, lift, heel: ankle.y - home.y, turn, low: Math.min(...[tip, back].map(v => ankle.y - home.y + v.clone().applyQuaternion(turn).y - v.y)),
          shin: (this.bones[foot.l.lower].getWorldPosition(new T.Vector3()).y - ankle.y) / this.restWorld[foot.l.lower].distanceTo(this.restWorld[foot.l.end]) });
      });
      if (!brief) { this.bones.forEach((b, i) => turns[i].push(b.quaternion.clone())); stands.push(posture(T, this)); }
        if (weigh) weighed.push(weigh.now());
        if (bears) borne.push(bears.now(weighed[f]));
        if (solid) inside.push(solid.now());
        if (life) life.now();
    }
    // how much of the figure moves at every frame, for the line of time
    if (!brief) {
      const moved = Array.from({ length: n }, (_, f) => turns.reduce((s, list, i) => s + (this.rig.partOf[i] && f ? Math.min(0.5, list[f].angleTo(list[f - 1])) : 0), 0));
      moved[0] = moved[1] || 0;
      const most = moved.slice().sort((a, b) => a - b)[Math.floor(n * 0.97)] || 1;
      this.wave = moved.map((_, f) => Math.min(1, ((moved[f - 1] ?? moved[f]) + moved[f] * 2 + (moved[f + 1] ?? moved[f])) / 4 / most));
    }
    const h = this.height, near = NEAR * h;
    // the speed a person has given the clip is of the clip that goes out: where its pace is changed the floor goes with it
    const clip = doc.range || [0, duration], told = doc.speed > 0 ? f => doc.speed / (at ? 1 : paceAt(doc, Math.min(duration, f / fps), clip)) : null;
    const { pace, made, over, grounds, speed, point } = standsOf(T, feet, hips, { height: h, fps, duration, cyclic: this.cyclic, told, travels: doc.layers.some(l => l.way), front: this.front });
    grounds.forEach(g => { const { rows } = feet.find(x => x.id === g.limb), f = (g.a + (g.b > g.a ? 1 : 0)) % rows.length, { ankle, point: toe } = rows[f]; g.sole = [ankle.x, ankle.z, toe.x, toe.z]; });
    // A foot counts as standing between its landing and its take-off, without those frames themselves. A slow
    // drift matters as much as a quick slip, so the speed limit is low and the way it went decides.
    const limit = 0.03 * h, far = 0.02 * h, sink = 0.012 * h;
    // The whole figure thrown to another place between two frames: its feet do not slide then, they went with it.
    const thrown = bursts(hips.map((p, f) => (f ? p.distanceTo(hips[f - 1]) / h : 0)), 3 / fps, 0.005, this.cyclic);
    thrown.forEach(({ from, to, most: way }) => marks.push({ kind: 'jump', part: this.rig.partOf[this.rig.hips], bone: this.names[this.rig.hips], from: from / fps, to: to / fps,
      value: way * h * 100, limit: 3 / fps * h * 100, unit: 'см', text: `Рывок: всё тело за кадр перескочило на ${Math.round(way * h * 100)} см` }));
    const run = (list, test, add) => {
      let from = -1, worst = 0;
      for (let f = 0; f <= list.length; f += 1) {
        const v = f < list.length ? test(list[f], f) : 0;
        if (v > 0) { if (from < 0) { from = f; worst = 0; } worst = Math.max(worst, v); } else if (from >= 0) { add(from, f - 1, worst); from = -1; }
      }
    };
    feet.forEach(({ id, l, rows }) => {
      const part = id, two = this.rig.limbs.legL && !this.onFour, foot = two ? `${l.side === 'L' ? 'Левая' : 'Правая'} стопа` : this.rig.parts.find(p => p.id === id)?.title || id;
      const own = grounds.filter(g => g.limb === id), under = f => { const g = own.find(x => f >= x.a && f <= x.b); return g ? new T.Vector3().fromArray(g.goes) : pace; };  // how the floor goes under it
      const slip = f => speed(rows, f).distanceTo(under(f));
      const slides = (test, least, says) => run(rows, (r, f) => (f && test(f) && slip(f) > limit ? slip(f) : 0), (a, b) => {
        const from = Math.max(0, a - 1);
        if (thrown.some(j => from >= j.from && b <= j.to)) return;
        const way = point(rows, b).sub(point(rows, from)).addScaledVector(under(b), (from - b) / fps).length();
        if (says !== 'скользит' && (b - from) / fps < DRAG) return;
        if (way >= least) marks.push({ kind: 'slide', drag: says !== 'скользит', part, limb: id, bone: this.names[l.end], from: from / fps, to: b / fps, value: way * 100, limit: least * 100, unit: 'см', text: `${foot} ${says} на ${(way * 100).toFixed(1).replace('.', ',')} см` });
      });
      if (two) askewStands(T, rows.map((r, f) => ({ ...r, slip: f ? slip(f) : slip(1) })), this.front, { height: h, fps }).forEach(({ kind, a, b, angle, limit: least }) => marks.push({ kind, part, limb: id, bone: this.names[l.end],
        from: a / fps, to: b / fps, value: angle, limit: least, unit: '°', text: `${foot} ${{ heel: 'стоит на пятке: носок поднят', toe: 'не достаёт пяткой до пола: она поднята', edge: 'стоит на краю подошвы: завалена набок' }[kind]} на ${Math.round(angle)}°` }));
      slides(f => rows[f].stands && rows[f - 1].stands && [f - 1, f, Math.min(rows.length - 1, f + 1)].every(k => rows[k].lift <= near), far, 'скользит');
      slides(f => !(rows[f].stands && rows[f - 1].stands) && rows[f].lift < near / 2 && rows[f - 1].lift < near / 2, 0.08 * h, 'волочится по полу');
      // the heel of a beast is high over the floor and comes down to it when it crouches: under the floor it is only below its toes
      const high = this.onFour && l.toe >= 0 ? this.restWorld[l.end].y - this.restWorld[l.toe].y : 0;
      run(rows, r => Math.max(0, -r.lift - sink, -r.heel - high - sink), (a, b, v) => marks.push({ kind: 'sink', part, limb: id, bone: this.names[l.end], from: a / fps, to: b / fps,
        value: (v + sink) * 100, limit: sink * 100, unit: 'см', text: `${foot} уходит в пол на ${((v + sink) * 100).toFixed(1).replace('.', ',')} см` }));
    });
    // A foot that meets the ground stops at once, and one that leaves it is thrown up: that is a step, not a jump.
    const lands = new Map(feet.flatMap(({ l, rows }) => [l.end, l.toe].filter(i => i >= 0).map(i => [i, rows])));
    const landing = (i, a, b) => lands.get(i)?.slice(Math.max(0, a - 1), b + 2).some(r => Math.min(r.lift, r.heel) < near);
    const leaps = turns.flatMap((list, i) => jumps(list, fps, this.cyclic).filter(j => !landing(i, j.from, j.to)).map(j => ({ ...j, i, part: this.rig.partOf[i] }))), laid = new Set(sources.helpers?.laid);
    // A helper bone the bench has laid goes as its joint does: where the joint leaps in those frames too, it is the joint that is told of. One limb is told of once
    const jerks = leaps.filter(j => !laid.has(j.i)), meets = (a, b) => a.from <= b.to && b.from <= a.to;
    for (const j of leaps.filter(x => laid.has(x.i)).sort((a, b) => b.angle - a.angle)) {
      // how far it goes in the worst of those frames, and how much farther than in the frames about them: a steady swing leaps nowhere
      const went = list => { const step = f => (f > 0 && f < list.length ? list[f].angleTo(list[f - 1]) * DEG : 0), angle = Math.max(...Array.from({ length: j.to - j.from }, (_, k) => step(j.from + 1 + k))); return { angle, over: angle - (step(j.from) + step(j.to + 1)) / 2 }; };
      const mine = went(turns[j.i]), lead = turns.reduce((best, list, i) => { const x = laid.has(i) || this.rig.partOf[i] !== j.part ? null : went(list); return x && x.angle > 720 / fps && x.over > best.over ? { ...j, i, ...x } : best; }, { over: 0 }), as = lead.over > 0.5 * mine.over ? lead : j;
      if (!jerks.some(x => meets(x, as) && (x.i === as.i || (as === j && x.part === j.part && laid.has(x.i)))) && !landing(as.i, as.from, as.to)) jerks.push(as);
    }
    jerks.forEach(({ i, from, to, angle }) => marks.push({ kind: 'jump', part: this.rig.partOf[i], bone: this.names[i],
      from: from / fps, to: to / fps, value: angle, limit: 720 / fps, unit: '°', text: `Рывок: ${spoken(this.names[i])} за кадр повернулась на ${Math.round(angle)}°` }));
    if (this.cyclic && this.gap && !doc.seam) marks.push({ kind: 'seam', part: this.rig.partOf[this.gap.i], bone: this.names[this.gap.i], from: duration - 1 / fps, to: duration, when: duration, value: this.gap.angle, limit: 3, unit: '°',
      text: `Шов цикла: ${spoken(this.names[this.gap.i])} в конце стоит на ${Math.round(this.gap.angle)}° не там, где в начале` });
    marks.push(...postureMarks(stands, fps));
    if (solid) marks.push(...readThrough(this, solid, inside, fps));
    const weight = weigh ? readWeight(this, weighed, fps, thrown) : null;
    if (weight) marks.push(...weight.marks);
    const laws = bears ? readMechanics(this, bears, borne, fps, { cyclic: this.cyclic, weight, pace: [pace.x, pace.z] }) : null;
    if (laws) marks.push(...laws.marks);
    return { weight, laws, marks: marks.sort((a, b) => a.from - b.from), hints: life ? readLife(this, life, turns, fps, this.cyclic, weight?.flights) : [], pace: pace.length(), made: made.length(), floor: pace.toArray(), route: hips.map(p => [p.x, p.z]), grounds, over: over.length() > 1e-3 ? over.toArray() : null, frames: n };
  }
}

/**
 * Jumps of a joint: one or two frames that turn it far while the frames around them hardly move it. A quick swing is
 * not a jump: its speed grows and falls over several frames.
 */
export function jumps(list, fps, cyclic = false) {
  const step = list.map((q, f) => (f ? 2 * Math.acos(Math.min(1, Math.abs(q.dot(list[f - 1])))) * DEG : 0));
  return bursts(step, 720 / fps, 2, cyclic).map(({ from, to, most }) => ({ from, to, angle: most }));
}

/** One or two steps far bigger than the ones around them; `step[f]` is the way from frame f-1 to f, `still` — a way that
 *  counts as no movement. */
function bursts(step, limit, still, cyclic) {
  const n = step.length, out = [];
  const near = f => (f >= 1 && f < n ? step[f] : cyclic ? step[f < 1 ? f + n - 1 : f - n + 1] : 0) || 0;
  for (let f = 1; f < n; f += 1) {
    for (const wide of [1, 2]) {
      if (wide === 2 && f + 1 >= n) continue;
      const least = wide === 1 ? step[f] : Math.min(step[f], step[f + 1]), around = Math.max(near(f - 1), near(f + wide), still);
      if (least < limit / (wide === 1 ? 1 : 1.5) || least < (wide === 1 ? 4 : 5) * around) continue;
      out.push({ from: f - 1, to: f - 1 + wide, most: Math.max(step[f], wide === 2 ? step[f + 1] : 0) });
      f += wide;
      break;
    }
  }
  return out;
}

/** The moment of the clip itself, where the movement is drawn out under a longer speech (`doc.long`, take.mjs). */
const lapTime = (src, t) => (!src.lap ? t : !src.round ? Math.min(t, src.lap) : t >= src.duration - 1e-6 ? src.lap : t % src.lap);

export const stripTime = (strip, src, t) => {
  const x = (strip.from || 0) + (t - strip.at) * (strip.rate || 1);
  return strip.loop && src.duration > 0 ? ((x % src.duration) + src.duration) % src.duration : Math.min(src.duration, Math.max(0, x));
};

const DRAG = 0.12;   // seconds: a healthy foot passes a centimetre or two over the floor in the middle of its step; one that drags goes on longer
const SETTLE = 0.3;  // seconds a difference in speed is given: longer, and it would carry the piece far off its way
const TURN = 0.5;  // seconds a difference in pose is given; a place is given over the whole piece, or the feet would slide
/** How much of what is lacking at an edge is still given `past` seconds inside a stretch `len` long: of the thing itself and
 *  of its speed. Both are gone at the end of the stretch and leave without a jerk. */
export function giveBack(past, len) {
  const x = Math.min(1, Math.max(0, past / len)), short = Math.min(SETTLE, len), y = Math.min(1, Math.max(0, past / short));
  return [(1 - x) * (1 - x) * (1 + 2 * x), short * y * (1 - y) * (1 - y)];
}

/** A turn as its axis by its angle, the short way round. */
function axisOf(T, q) {
  if (q.w < 0) q.set(-q.x, -q.y, -q.z, -q.w);
  const v = new T.Vector3(q.x, q.y, q.z), l = v.length();
  return l < 1e-9 ? v.multiplyScalar(2) : v.multiplyScalar(2 * Math.atan2(l, q.w) / l);
}
/** Near half a turn the short way round may be found on the other side a frame later: the same turn is then told the way
 *  its neighbour goes, or the two would seem a whole turn apart. */
function sameWay(r, near) {
  const l = r.length();
  if (l < 1e-6) return;
  const other = r.clone().multiplyScalar(1 - 2 * Math.PI / l);
  if (other.distanceToSquared(near) < r.distanceToSquared(near)) r.copy(other);
}
function turnBy(T, r) {
  const angle = r.length();
  return angle < 1e-9 ? new T.Quaternion() : new T.Quaternion().setFromAxisAngle(r.clone().divideScalar(angle), angle);
}

function interpolant(track) {
  return track.createInterpolant(new Float32Array(track.getValueSize()));
}
