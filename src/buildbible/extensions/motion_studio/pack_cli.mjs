// A character made ready for a game, its part that needs the code of the bench (V-143): node pack_cli.mjs request.json
// { do: 'springs', model, out } — parts that can move by themselves (a tail, ears, hair, clothes on bones of their own) are written into the
// file as springs of the open standard, pressed by capsules of the body. { do: 'look', model, out } — the finished file is read as a program
// that shows it reads it, and its springs are pushed: they must go and come to rest again. { do: 'twin', model, other, out } — the same
// character in another format: bones, skin, shapes and movements are read by its own loader and compared. out: a report in JSON; springs also
// write out.glb.
import { readFileSync, writeFileSync } from 'node:fs';
import { T, open, round, say, working } from './bench_node.mjs';
import { usualSprings } from './ui/bench/alive.mjs';
import { readGlb } from './ui/bench/glb.mjs';
import { Performer } from './ui/bench/performer.mjs';
import { putSprings } from './ui/bench/physout.mjs';

const RATE = 60, SETTLE = 3, CALM = 5;      // seconds: it hangs down first, then it is pushed and left alone
const bytesOf = path => { const b = readFileSync(path); return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength); };

/** The springs of a file played by the letter of the standard, from the file alone: nothing here is shared with what has written them. */
export function played(json, push) {
  const spec = json.extensions?.VRMC_springBone, up = new Map();
  if (!spec) return [];
  json.nodes.forEach((n, i) => (n.children || []).forEach(k => up.set(k, i)));
  const local = json.nodes.map(n => { const p = new T.Vector3(), q = new T.Quaternion(), s = new T.Vector3(1, 1, 1); if (n.matrix) new T.Matrix4().fromArray(n.matrix).decompose(p, q, s); else { p.set(...(n.translation || [0, 0, 0])); q.set(...(n.rotation || [0, 0, 0, 1])); s.set(...(n.scale || [1, 1, 1])); } return { p, q, s, rest: q.clone() }; });
  const matrix = i => { const { p, q, s } = local[i], m = new T.Matrix4().compose(p, q, s); return up.has(i) ? matrix(up.get(i)).multiply(m) : m; };
  const place = i => new T.Vector3().setFromMatrixPosition(matrix(i)), turn = i => new T.Quaternion().setFromRotationMatrix(new T.Matrix4().extractRotation(matrix(i)));
  const chains = spec.springs.map(s => ({ name: s.name || '', hits: (s.colliderGroups || []).flatMap(g => spec.colliderGroups[g].colliders).map(c => spec.colliders[c]),
    joints: s.joints.slice(0, -1).map((j, k) => { const next = s.joints[k + 1].node, at = place(next); return { ...j, next, axis: local[next].p.clone().normalize(), length: at.distanceTo(place(j.node)), at, was: at.clone() }; }) }));
  // the bone everything that swings hangs on: a rig may have bones of its own that lead nothing
  const joints = new Set((json.skins || []).flatMap(s => s.joints)), top = i => (up.has(i) && joints.has(up.get(i)) ? top(up.get(i)) : i), mover = top(chains[0].joints[0].node), home = local[mover].p.clone();
  const step = dt => {
    for (const c of chains) for (const j of c.joints) {
      const head = place(j.node), above = up.has(j.node) ? turn(up.get(j.node)) : new T.Quaternion(), rest = above.clone().multiply(local[j.node].rest), way = j.axis.clone().applyQuaternion(rest);
      const next = j.at.clone().addScaledVector(j.at.clone().sub(j.was), 1 - j.dragForce).addScaledVector(way, dt * j.stiffness).addScaledVector(new T.Vector3(...(j.gravityDir || [0, -1, 0])), dt * j.gravityPower);
      const hold = () => next.sub(head).normalize().multiplyScalar(j.length).add(head);
      hold();
      for (const { node, shape } of c.hits) {
        const { sphere, capsule } = shape, m = matrix(node), a = new T.Vector3(...(sphere || capsule).offset).applyMatrix4(m), r = (sphere || capsule).radius + (j.hitRadius || 0);
        if (capsule) a.copy(new T.Line3(a, new T.Vector3(...capsule.tail).applyMatrix4(m)).closestPointToPoint(next, true, new T.Vector3()));
        const off = next.clone().sub(a), d = off.length();
        if (d > 1e-9 && d < r) { next.addScaledVector(off, (r - d) / d); hold(); }
      }
      j.was.copy(j.at); j.at.copy(next);
      local[j.node].q.copy(above.invert().multiply(new T.Quaternion().setFromUnitVectors(way, next.clone().sub(head).normalize())).multiply(rest));
    }
  };
  // where the tips are as the body sees them
  const tips = () => { const by = place(mover); return chains.map(c => c.joints[c.joints.length - 1].at.clone().sub(by)); };
  for (let k = 0; k < SETTLE * RATE; k += 1) step(1 / RATE);
  const still = tips(), gone = chains.map(() => 0);
  const aside = new T.Vector3(push, 0, 0);
  if (up.has(mover)) aside.applyMatrix3(new T.Matrix3().setFromMatrix4(matrix(up.get(mover))).invert());      // a node over the bones may have a scale
  for (let k = 0; k < CALM * RATE; k += 1) {
    local[mover].p.copy(home).addScaledVector(aside, Math.max(0, Math.sin(Math.PI * Math.min(1, k / 18))));
    step(1 / RATE);
    if (k < RATE) tips().forEach((p, i) => { gone[i] = Math.max(gone[i], p.distanceTo(still[i])); });
  }
  const end = tips();
  return chains.map((c, i) => { const long = c.joints.reduce((n, j) => n + j.length, 0); return { name: c.name, long, gone: gone[i] / long, left: end[i].distanceTo(still[i]) / long }; });
}

const FEW = 400;       // corners of a mesh that are looked at in every state

/** One character in two files: how far they are apart at rest, bent, with every shape and in the middle of every movement, as a share of its height. */
export async function twins(a, b, json) {
  const clean = name => T.PropertyBinding.sanitizeNodeName(name), files = [await open(a), await open(b)], many = m => (m.geometry.index || m.geometry.attributes.position).count;
  const sides = files.map((file, n) => {
    const bones = new Map(), meshes = new Map();
    file.root.updateMatrixWorld(true);
    file.root.traverse(o => {
      if (o.isBone) bones.set(clean(o.name), o);
      if (!o.isMesh) return;
      const name = clean(n ? o.name : json.nodes[o.userData.glbNodeIndex]?.name || `node_${o.userData.glbNodeIndex}`);
      if (!meshes.has(name)) meshes.set(name, []);
      meshes.get(name).push(o);
    });
    return { file, bones, meshes };
  });
  const [one, two] = sides, gone = (x, y) => [...x.keys()].filter(k => !y.has(k)), p = new T.Vector3();
  const shapes = sides.map(s => new Set([...s.meshes.values()].flat().flatMap(m => Object.keys(m.morphTargetDictionary || {}))));
  const out = { bones: gone(one.bones, two.bones), meshes: gone(one.meshes, two.meshes), shapes: [...shapes[0]].filter(k => !shapes[1].has(k)), clips: gone(new Map(one.file.clips.map(c => [c.name, c])), new Map(two.file.clips.map(c => [c.name, c]))), off: {} };
  if (out.bones.length || out.meshes.length || out.shapes.length || out.clips.length) return out;
  const corners = (side, name) => {     // the corners of the faces in their order: how the points are numbered is the affair of a loader
    const list = [], all = side.meshes.get(name), total = all.reduce((n, m) => n + many(m), 0), step = Math.max(1, Math.floor(total / FEW));
    for (let k = 0, from = 0, i = 0; i < all.length; i += 1) for (from += i ? many(all[i - 1]) : 0; k < from + many(all[i]); k += step) list.push(all[i].getVertexPosition(all[i].geometry.index ? all[i].geometry.index.getX(k - from) : k - from, p).applyMatrix4(all[i].matrixWorld).clone());
    return { list, total };
  };
  const box = new T.Box3();
  for (const name of one.meshes.keys()) for (const at of corners(one, name).list) box.expandByPoint(at);
  const tall = box.max.y - box.min.y;
  const apart = (what, clip = false) => {
    let far = 0;
    sides.forEach(s => { s.file.root.updateMatrixWorld(true); s.meshes.forEach(list => list.forEach(m => m.skeleton?.update())); });
    // a bone is where it is and where it looks: the last ones of a chain turn without moving anything
    const at = bone => [[0, 0, 0], [1, 0, 0], [0, 1, 0]].map(v => { const to = new T.Vector3(...v), m = bone.matrixWorld; return to.lengthSq() ? to.transformDirection(m).multiplyScalar(tall * 0.1).add(p.setFromMatrixPosition(m)) : to.setFromMatrixPosition(m); });
    if (clip) for (const [name, bone] of one.bones) { const other = at(two.bones.get(name)); at(bone).forEach((v, k) => { far = Math.max(far, v.distanceTo(other[k])); }); }
    else for (const name of one.meshes.keys()) {
      const [x, y] = sides.map(s => corners(s, name));
      if (x.total !== y.total) far = Infinity; else x.list.forEach((at, k) => { far = Math.max(far, at.distanceTo(y.list[k])); });
    }
    out.off[what] = Math.max(out.off[what] || 0, far / tall);
  };
  apart('rest');
  const home = sides.map(s => [...s.bones.values()].map(b => [b, b.quaternion.clone(), b.position.clone(), b.scale.clone()])), back = () => home.flat().forEach(([b, q, at, s]) => { b.quaternion.copy(q); b.position.copy(at); b.scale.copy(s); });
  sides.forEach(s => [...one.bones.keys()].forEach((name, k) => s.bones.get(name).quaternion.multiply(new T.Quaternion().setFromEuler(new T.Euler(0.3 * Math.sin(k), 0.3 * Math.cos(k), 0.2 * Math.sin(3 * k))))));
  apart('bent'); back();
  for (const shape of shapes[0]) {
    const put = v => sides.forEach(s => [...s.meshes.values()].flat().forEach(m => { const k = m.morphTargetDictionary?.[shape]; if (k !== undefined) m.morphTargetInfluences[k] = v; }));
    put(1); apart('shapes'); put(0);
  }
  for (const clip of one.file.clips) {
    const both = [clip, two.file.clips.find(c => c.name === clip.name)], mixers = sides.map((s, k) => { const m = new T.AnimationMixer(s.file.root); m.clipAction(both[k]).play(); return m; });
    for (const part of [0, 0.31, 0.63, 0.97]) { mixers.forEach(m => m.setTime(part * clip.duration)); apart('clips', true); }
    mixers.forEach(m => m.stopAllAction()); back();
  }
  return out;
}

if (process.argv[1]?.endsWith('pack_cli.mjs')) working(async () => {
  const ask = JSON.parse(readFileSync(process.argv[2], 'utf8'));
  if (ask.do === 'twin') {
    say(0.92, 'Сверяю второй файл с первым');
    writeFileSync(ask.out, JSON.stringify(await twins(ask.model, ask.other, readGlb(bytesOf(ask.model)).json), (_, v) => (v === Infinity ? 1e9 : v)));
    return;
  }
  say(ask.do === 'look' ? 0.75 : 0.35, ask.do === 'look' ? 'Открываю готовый файл заново' : 'Ищу хвост, уши, волосы и ткань');
  const file = await open(ask.model), perf = new Performer(T, file.root), report = {};
  if (ask.do === 'springs') {
    const had = Boolean(readGlb(bytesOf(ask.model)).json.extensions?.VRMC_springBone), { physics, parts } = usualSprings(T, perf);
    Object.assign(report, { had, parts: parts.map(p => ({ id: p.id, title: p.title, bones: p.bones.length })) });
    if (!had && parts.length) writeFileSync(ask.glb, Buffer.from(await new Blob([putSprings(bytesOf(ask.model), perf, physics)]).arrayBuffer()));
  } else {
    const { json } = readGlb(bytesOf(ask.model)), titles = new Map(perf.rig.parts.map(p => [p.id, p.title])), by = new Map();
    say(0.85, 'Толкаю хвост, уши и волосы');
    for (const s of played(json, perf.height * 0.08)) { const id = s.name.replace(/ \d+$/, ''); if (!by.has(id)) by.set(id, []); by.get(id).push(s); }
    Object.assign(report, { bones: perf.names, shapes: [...perf.shapes.keys()], clips: file.clips.length, height: round(perf.height, 4),
      springs: [...by].map(([id, list]) => ({ id, title: titles.get(id) || id, chains: list.length, gone: round(Math.max(...list.map(s => s.gone)), 3), left: round(Math.max(...list.map(s => s.left)), 3),
        state: list.every(s => Number.isFinite(s.gone) && s.left < 0.05) && list.some(s => s.gone > 0.01) ? 'ok' : 'bad' })) });
  }
  writeFileSync(ask.out, JSON.stringify(report));
});
