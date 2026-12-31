import { along, twistOf } from './anatomy.mjs';
import { capsuleOf } from './girth.mjs';
import { countCrossings, triangleOf } from './rig-diagnostics-intersections.mjs';

const SURFACE_FACES = 8192;
const COLLISION_FACES = 512;
const WEIGHT_TOLERANCE = 0.001;
const number = (n, digits = 1) => n.toLocaleString('ru-RU', { maximumFractionDigits: digits });
const subset = (list, limit) => list.length <= limit ? list : Array.from({ length: limit }, (_, i) => list[Math.floor((i + 0.5) * list.length / limit)]);
const areaOf = ([a, b, c]) => b.clone().sub(a).cross(c.clone().sub(a)).length() / 2;

function skinAt(mesh, id, index, perf) {
  if (!mesh.isSkinnedMesh) {
    let node = mesh.parent;
    while (node && !index.has(node)) node = node.parent;
    return { owner: index.get(node) ?? -1 };
  }
  const { skinIndex, skinWeight } = mesh.geometry.attributes;
  if (!mesh.skeleton || !skinIndex || !skinWeight || skinIndex.itemSize !== 4 || skinWeight.itemSize !== 4) {
    return { owner: -1, invalid: true, skinned: true };
  }
  let invalid = id >= skinIndex.count || id >= skinWeight.count;
  const weights = new Map();
  let sum = 0;
  for (let k = 0; k < 4; k++) {
    const w = skinWeight.getComponent(id, k);
    if (w === 0) continue;
    const j = skinIndex.getComponent(id, k);
    const bone = mesh.skeleton.bones[j];
    if (!bone || !mesh.skeleton.boneInverses[j] || !Number.isFinite(w) || w < 0) invalid = true;
    else {
      const i = index.get(bone) ?? -1;
      weights.set(i, (weights.get(i) ?? 0) + w);
      sum += w;
    }
  }
  const affected = [...weights.keys()].filter(i => i >= 0);
  const owner = [...weights].sort((a, b) => b[1] - a[1])[0]?.[0] ?? -1;
  const parts = perf.rig.partOf;
  const across = affected.some(a => parts?.[a] && affected.some(b => parts[b] && parts[a] !== parts[b]
    && perf.parentOf[a] !== b && perf.parentOf[b] !== a));
  return { owner, invalid, unbound: !sum && !invalid, offSum: sum > 0 && Math.abs(sum - 1) > WEIGHT_TOLERANCE, across, skinned: true };
}

function updateWorld(T, root) {
  root.parent?.updateWorldMatrix(true, false);
  // SkinnedMesh updates its attached inverse bind matrix in updateMatrixWorld.
  root.updateMatrixWorld(true);
  return new T.Matrix4().copy(root.matrixWorld).invert();
}

function boneFrame(T, bone, fromWorld) {
  const origin = new T.Vector3(), rotation = new T.Quaternion(), scale = new T.Vector3();
  new T.Matrix4().multiplyMatrices(fromWorld, bone.matrixWorld).decompose(origin, rotation, scale);
  // Keep the posed scale in the measured skin. Remove only translation and rotation.
  return { origin, back: rotation.invert() };
}

function surfacesOf(T, perf, fromWorld) {
  let total = 0;
  const ranges = [], triangles = [], vertices = [];
  const index = new Map(perf.bones.map((b, i) => [b, i]));
  perf.root.traverse(mesh => {
    if (!mesh.isMesh || mesh.isInstancedMesh || mesh.isBatchedMesh) return;
    const position = mesh.geometry.attributes.position;
    if (!position) return;
    const indices = mesh.geometry.index;
    const count = indices ? indices.count : position.count;
    const { start, count: drawn } = mesh.geometry.drawRange;
    const faces = Math.floor(Math.min(drawn, count - start) / 3);
    if (faces <= 0) return;
    ranges.push({ mesh, first: total, start, faces, indices, points: new Map(), toRoot: fromWorld.clone().multiply(mesh.matrixWorld) });
    total += faces;
  });

  const sampled = Math.min(total, SURFACE_FACES);
  let part = 0;
  for (let id = 0; id < sampled; id++) {
    const face = Math.floor((id + 0.5) * total / sampled);
    while (face >= ranges[part].first + ranges[part].faces) part++;
    const { mesh, first, start, indices, points, toRoot } = ranges[part];
    const offset = (face - first) * 3 + start;
    const corners = [];
    for (let j = offset; j < offset + 3; j++) {
      const k = indices ? indices.getX(j) : j;
      if (!points.has(k)) {
        const weight = skinAt(mesh, k, index, perf);
        const rest = new T.Vector3();
        if (!weight.invalid && !weight.unbound) mesh.getVertexPosition(k, rest).applyMatrix4(toRoot);
        const point = { mesh, k, weight, rest, now: new T.Vector3() };
        points.set(k, point);
        vertices.push(point);
      }
      corners.push(points.get(k));
    }
    if (corners.some(p => p.weight.invalid || p.weight.unbound)) continue;
    triangles.push({ id, mesh, points: corners });
  }
  return { total, sampled, triangles, vertices };
}

function volumeEstimate(T, local, before, now, axis) {
  const old = [], current = [], temp = new T.Vector3();
  for (const point of local) {
    temp.copy(point.rest).sub(before.origin).applyQuaternion(before.back).toArray(old, old.length);
    temp.copy(point.now).sub(now.origin).applyQuaternion(now.back).toArray(current, current.length);
  }
  const zero = new T.Vector3();
  const prior = capsuleOf(T, old, zero, axis), posed = capsuleOf(T, current, zero, axis);
  return prior && prior.size > 0 && posed ? posed.size / prior.size : null;
}

function crossings(T, local, all) {
  const own = subset(local, COLLISION_FACES), others = subset(all, COLLISION_FACES), ready = new Set([...own, ...others]);
  for (const tri of ready) {
    tri.now = triangleOf(T, tri.points.map(p => p.now));
    if (tri.rest === undefined) tri.rest = triangleOf(T, tri.points.map(p => p.rest));
  }
  const left = own.filter(tri => tri.now), right = others.filter(tri => tri.now);
  const { newPairs, restPairs } = countCrossings(left, right);
  for (const tri of ready) tri.now = null;
  return `Пересечения · ${number(newPairs)} новых пар, ${number(restPairs)} уже в покое · ${number(left.length)} × ${number(right.length)} треугольников. Касания и совпадения в одной плоскости вне проверки.`;
}

/** Without writing to the model. Create while the GLB is in its initial pose with its initial morph values. */
export function createRigDiagnostics(T, performer) {
  let perf = performer;
  const fromWorld = updateWorld(T, perf.root);
  let surface = surfacesOf(T, perf, fromWorld);
  let frames = perf.bones.map(b => boneFrame(T, b, fromWorld));

  return {
    measure(i) {
      if (!perf) return [];
      const lines = ['Игровой GLB · вершины Three.js с весами и морфами. Ограничения и вычисления исходного рига здесь недоступны.'];
      if (!surface.sampled) return [...lines, 'Нет поверхности для измерения.'];
      const weighted = surface.vertices.filter(p => p.weight.skinned);
      if (weighted.length) {
        const count = key => number(weighted.filter(p => p.weight[key]).length);
        lines.push(`Веса · ${number(weighted.length)} вершин выборки · без веса ${count('unbound')} · с ошибкой ${count('invalid')} · сумма отличается от 1 ${count('offSum')} · несмежные кости разных частей ${count('across')}.`);
      }
      if (!perf.bones[i]) return [...lines, 'Выбери кость для замера области.'];
      lines.push(`Твист вокруг оси покоя · ${number(twistOf(T, perf, i))}°.`);
      const local = surface.vertices.filter(p => p.weight.owner === i && !p.weight.invalid && !p.weight.unbound);
      if (!local.length) return [...lines, 'В выборке нет вершин, где эта кость ведёт деформацию.'];

      const basis = updateWorld(T, perf.root), matrices = new Map();
      for (const point of surface.vertices) {
        const { mesh, weight, k, now } = point;
        if (weight.invalid || weight.unbound) continue;
        if (!matrices.has(mesh)) matrices.set(mesh, basis.clone().multiply(mesh.matrixWorld));
        mesh.getVertexPosition(k, now).applyMatrix4(matrices.get(mesh));
      }
      let sum = 0, max = 0;
      for (const point of local) {
        const moved = point.rest.distanceTo(point.now);
        sum += moved;
        max = Math.max(max, moved);
      }
      lines.push(`Смещение от покоя · среднее ${number(sum / local.length, 5)}, максимум ${number(max, 5)} ед. модели · ${number(local.length)} вершин.`);
      const faces = surface.triangles.filter(tri => tri.points.some(p => p.weight.owner === i));
      let oldArea = 0, newArea = 0;
      for (const tri of faces) {
        const area = areaOf(tri.points.map(p => p.rest));
        if (!area) continue;
        oldArea += area;
        newArea += areaOf(tri.points.map(p => p.now));
      }
      const volume = volumeEstimate(T, local, frames[i], boneFrame(T, perf.bones[i], basis), along(T, perf, i));
      lines.push(`Площадь области · ${oldArea ? `${number(100 * newArea / oldArea)}% от покоя` : 'нет оценки'}.`);
      lines.push(`Локальный объём по габаритам в осях кости · ${volume === null ? 'нет оценки' : `≈ ${number(100 * volume)}% от покоя`}.`);
      if (faces.length) lines.push(crossings(T, faces, surface.triangles));
      lines.push(`Покрытие поверхности · ${number(surface.sampled)} из ${number(surface.total)} треугольников модели.`);
      return lines;
    },
    dispose() {
      perf = surface = frames = null;
    },
  };
}
