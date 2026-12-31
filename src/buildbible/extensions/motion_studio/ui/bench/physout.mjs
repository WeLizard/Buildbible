// Physics that goes to an engine as physics: a settings file for Unity (unity.mjs plays it) and the open standard
// VRMC_springBone 1.0 inside the character's GLB (no DOM; three.js comes from the performer).
import { Rope, physicsOn } from './springs.mjs';
import { fewFor } from './bodyfit.mjs';
import { readGlb, writeGlb } from './glb.mjs';

export const SCHEMA = 'spring-chains/v2';
const r5 = v => Math.round(v * 1e5) / 1e5;
const xyz = v => ({ x: r5(v.x ?? v[0]), y: r5(v.y ?? v[1]), z: r5(v.z ?? v[2]) });

/** Everything an engine needs, in the figure's space at rest: metres, Y up, right-handed. */
export function forEngine(perf, physics, title = '') {
  if (!physicsOn(physics) && !physics?.colliders?.length) throw new Error('ни одна часть не двигается сама, и капсул нет');
  const T = perf.T, rope = new Rope(perf, physics), cloth = new Set(fewFor(T, perf, rope.colliders.map(c => c.c)));
  const hit = new Set([...rope.joints, ...rope.ties].flatMap(j => j.hits.map(h => h.c))), used = rope.colliders.filter(c => hit.has(c) || cloth.has(c.c)), number = new Map(used.map((c, i) => [c, i]));
  // most bodies are met in full thickness by the whole bone: only those that are not are written out
  const hits = (list, radius) => {
    const whole = [], odd = [];
    list.forEach(h => { if (h.line !== false && h.r >= radius) whole.push(number.get(h.c)); else odd.push({ n: number.get(h.c), r: r5(h.r), line: h.line !== false }); });
    return { whole, odd };
  };
  // bones that tell how the figure lies in another program: spread over the body, those the clip never bends apart
  const rest = perf.names.map((bone, i) => ({ bone, at: xyz(perf.restWorld[i]), part: perf.rig.partOf[i] })).filter(b => !['fingersL', 'fingersR', 'face'].includes(b.part)).slice(0, 80).map(({ part, ...b }) => b);
  return {
    schema: SCHEMA, title, height: r5(perf.height), hips: perf.names[perf.rig.hips] || '', rest,
    joints: rope.joints.map(j => {
      const right = new T.Vector3(1, 0, 0).applyQuaternion(perf.restTurn[j.i].clone().multiply(j.frame));
      return { bone: perf.names[j.i], chain: j.chain, limit: j.limit, tip: xyz(j.rest), right: xyz(right), stiffness: r5(j.stiffness), drag: r5(j.drag), gravity: r5(j.gravity),
        still: r5(j.still), radius: r5(j.radius), pitch: r5(j.pitch), yaw: r5(j.yaw), row: rope.rows.findIndex(r => r.joints.includes(j)), late: j.late, ...hits(j.hits, j.radius) };
    }),
    ties: rope.ties.map(t => ({ a: rope.joints.indexOf(t.a), b: rope.joints.indexOf(t.b), at: r5(t.at), length: r5(t.length), radius: r5(t.radius), ...hits(t.hits, t.radius) })),
    cloth: used.map((c, i) => (cloth.has(c.c) ? i : -1)).filter(i => i >= 0),
    colliders: used.map(({ c }) => ({ name: c.name, bone: c.bone || '', shape: c.shape, from: xyz(c.from), to: xyz(c.shape === 'sphere' ? c.from : c.to), radius: r5(c.radius || 0), inside: Boolean(c.inside) })),
  };
}

/** The character's GLB with its chains written as VRMC_springBone; clips and meshes stay as they are. The standard knows
 *  only the ends of bones: what the bench meets with the whole bone or with cloth between chains is met there by the end. */
export function putSprings(buffer, perf, physics) {
  if (!physicsOn(physics)) throw new Error('ни одна часть не двигается сама');
  const T = perf.T, { json, bin } = readGlb(buffer), rope = new Rope(perf, physics);
  const nodes = json.nodes, nodeOf = new Map(nodes.map((n, i) => [n.name, i])), parent = new Map();
  nodes.forEach((n, i) => (n.children || []).forEach(k => parent.set(k, i)));
  const matrix = i => {
    const n = nodes[i], m = n.matrix ? new T.Matrix4().fromArray(n.matrix)
      : new T.Matrix4().compose(new T.Vector3(...(n.translation || [0, 0, 0])), new T.Quaternion(...(n.rotation || [0, 0, 0, 1])), new T.Vector3(...(n.scale || [1, 1, 1])));
    return parent.has(i) ? matrix(parent.get(i)).multiply(m) : m;
  };
  const node = i => { const n = nodeOf.get(perf.names[i]); if (n === undefined) throw new Error(`в файле нет кости ${perf.names[i]}`); return n; };
  const top = i => (parent.has(i) ? top(parent.get(i)) : i);
  const into = (n, v) => new T.Vector3(...v).applyMatrix4(matrix(n).invert()).toArray().map(r5);
  // The floor and the figure's own travel are counted from a node that stands still. In a file whose topmost node is
  // already a bone there is none, so one is put over it.
  let ground = top(node(rope.joints[0].i));
  if (perf.byName.has(nodes[ground].name)) {
    const under = ground;
    ground = nodes.push({ name: 'Figure', children: [under] }) - 1;
    parent.set(under, ground);
    (json.scenes || []).forEach(s => { s.nodes = (s.nodes || []).map(n => (n === under ? ground : n)); });
  }

  const colliders = [], indexOf = new Map(), extended = [], give = new Map();
  // a joint that lies inside of a capsule made thicker is not pushed out of it at rest; the standard has no word for that but a thinner capsule
  rope.joints.forEach(j => j.hits.forEach(h => { if (h.end < 0) give.set(h.c, Math.min(give.get(h.c) || 0, h.end)); }));
  for (const it of rope.colliders) {
    if (!rope.joints.some(j => j.hits.some(h => h.c === it))) continue;
    const { c } = it, n = c.bone ? nodeOf.get(c.bone) : ground;
    if (n === undefined) continue;
    const offset = into(n, c.from), row = { node: n }, radius = r5((c.radius || 0) + (give.get(it) || 0));
    if (c.shape === 'plane' || c.inside) {
      // an old reader sees a ball far under the floor, a new one sees the plane
      const normal = new T.Vector3(...c.to).sub(new T.Vector3(...c.from)).transformDirection(matrix(n).invert()).toArray().map(r5);
      row.shape = c.shape === 'plane' ? { sphere: { offset: into(n, new T.Vector3(...c.from).addScaledVector(new T.Vector3(...c.to).sub(new T.Vector3(...c.from)).normalize(), -100).toArray()), radius: 100 } } : { sphere: { offset, radius: 0 } };
      row.extensions = { VRMC_springBone_extended_collider: { specVersion: '1.0', shape: c.shape === 'plane' ? { plane: { offset, normal } }
        : c.shape === 'capsule' ? { capsule: { offset, tail: into(n, c.to), radius: r5(c.radius), inside: true } } : { sphere: { offset, radius: r5(c.radius), inside: true } } } };
      extended.push(row);
    } else row.shape = c.shape === 'capsule' ? { capsule: { offset, tail: into(n, c.to), radius } } : { sphere: { offset, radius } };
    indexOf.set(it, colliders.length);
    colliders.push(row);
  }
  const groups = colliders.map((_, i) => ({ name: rope.colliders.find(c => indexOf.get(c) === i).c.name, colliders: [i] }));

  let limited = false;
  const joint = j => {
    const n = node(j.i), out = { node: n, hitRadius: r5(Math.max(0, Math.min(j.radius, ...j.hits.map(h => h.end)))), stiffness: r5(j.stiffness), gravityPower: r5(j.gravity), gravityDir: [0, -1, 0], dragForce: r5(j.drag) };
    if (j.limit !== 'none') {
      limited = true;
      const rotation = new T.Quaternion().setFromUnitVectors(new T.Vector3(0, 1, 0), j.axis).invert().multiply(j.frame).normalize().toArray().map(r5);
      out.extensions = { VRMC_springBone_limit: { specVersion: '1.0', limit: j.limit === 'cone' ? { cone: { angle: r5(j.pitch), rotation } }
        : j.limit === 'hinge' ? { hinge: { angle: r5(j.pitch), rotation } } : { spherical: { pitch: r5(j.pitch), yaw: r5(j.yaw), rotation } } } };
    }
    return out;
  };
  // Every branch is a chain of its own; where the set of things it may hit changes, a new spring goes on from there.
  const springs = [], by = new Map(rope.joints.map(j => [j.i, j])), child = j => rope.joints.find(k => perf.parentOf[k.i] === j.i && k.head && k.rest && j.rest.distanceTo(perf.restWorld[k.i]) < 1e-3);
  const starts = rope.joints.filter(j => { const up = by.get(perf.parentOf[j.i]); return !up || child(up) !== j; });
  for (const start of starts) {
    let run = [], hits = '';
    const close = last => {
      if (!run.length) return;
      springs.push({ name: `${start.chain} ${springs.length + 1}`, colliderGroups: run[0].hits.filter(h => indexOf.has(h.c)).map(h => indexOf.get(h.c)), joints: [...run.map(joint), last],
        ...(run[0].still >= 0.5 ? { center: ground } : {}) });
    };
    for (let j = start; j; j = child(j)) {
      const key = j.hits.map(h => indexOf.get(h.c)).join();
      if (run.length && key !== hits) { close({ node: node(j.i) }); run = []; }
      hits = key; run.push(j);
      if (!child(j)) {
        const n = node(j.i), end = nodes.length;
        nodes.push({ name: `${perf.names[j.i]}_end`, translation: into(n, j.rest.toArray()) });
        (nodes[n].children = nodes[n].children || []).push(end);
        parent.set(end, n);
        close({ node: end });
      }
    }
  }
  json.extensions = { ...json.extensions, VRMC_springBone: { specVersion: '1.0', colliders, colliderGroups: groups, springs } };
  json.extensionsUsed = [...new Set([...(json.extensionsUsed || []), 'VRMC_springBone', ...(limited ? ['VRMC_springBone_limit'] : []), ...(extended.length ? ['VRMC_springBone_extended_collider'] : [])])];
  return writeGlb({ json, bin });
}
