// The figure as a picture without a window: triangles go into plain arrays, nearest first. For every pixel it keeps the
// material, the light on it and the place in the picture of the skin; colours are put in later (take_sheet.py).
import { deflateRawSync } from 'node:zlib';
import { boneRows, goWith, skinBase } from './ui/bench/skin.mjs';

/** What is drawn: the meshes of these models with their materials; of a bare skeleton there are none. `roots`: the figure
 *  first, then the things — each may hang inside of the figure. A material knows by `of` whose it is: 0 — the figure. */
export function drawn(roots) {
  const meshes = [], materials = [], things = roots.slice(1);
  const number = (m, of) => { let i = materials.findIndex(x => x.m === m && x.of === of); if (i < 0) { i = materials.length; materials.push({ m, of }); } return i; };
  const take = (root, of) => root.traverse(o => {
    if (!o.isMesh || !o.geometry?.attributes.position) return;
    for (let p = o; p; p = p.parent) if (!p.visible || (!of && things.includes(p))) return;
    const { index, attributes, attributes: { position }, groups } = o.geometry, count = index ? index.count : position.count, list = Array.isArray(o.material) ? o.material : [o.material];
    const corners = Uint32Array.from({ length: count }, (_, i) => (index ? index.getX(i) : i)), skin = new Uint8Array(count / 3);
    for (const g of groups.length && Array.isArray(o.material) ? groups : [{ start: 0, count, materialIndex: 0 }]) skin.fill(number(list[g.materialIndex || 0], of), g.start / 3, Math.min(count, g.start + g.count) / 3);
    const uvs = new Map(list.filter(Boolean).map(m => [number(m, of), attributes[place(m)]]));
    const own = o.isSkinnedMesh ? together(o) : null, n = own ? own.from.length : position.count;
    meshes.push({ mesh: o, corners, faces: own ? corners.map(i => own.place[i]) : corners, own, skin, uvs, at: new Float32Array(n * 3), normal: new Float32Array(n * 3) });
  });
  roots.forEach((root, of) => { root.updateMatrixWorld(true); take(root, of); });
  return { meshes, materials: materials.map(({ m, of }) => ({ of, name: m.name || '', ...(Number.isInteger(m.userData?.number_in_file) ? { number: m.userData.number_in_file } : {}), colour: m.color ? m.color.clone().convertLinearToSRGB().toArray() : [0.78, 0.8, 0.82], ...skinFile(m.map) })) };
}

/** By which places of a mesh the picture of this material lies: a file may keep several sets of them. */
const place = m => { const set = (m.map || m.emissiveMap)?.channel; return set ? `uv${set}` : 'uv'; };

/** The points of a skinned surface that are one place of it are counted once: a file often keeps a point anew for every
 *  triangle. A fold of cloth, whose sides look apart, stays two, and so does an eyelid that lies folded until the face shuts it. `from`: the point a place is read from, `place`: the place of every point. */
function together(mesh) {
  const { position, normal, skinIndex, skinWeight } = mesh.geometry.attributes, n = position.count, place = new Uint32Array(n), from = [], seen = new Map(), moves = mesh.geometry.morphAttributes.position || [];
  const alike = (k, i) => moves.every(a => Math.abs(a.getX(k) - a.getX(i)) + Math.abs(a.getY(k) - a.getY(i)) + Math.abs(a.getZ(k) - a.getZ(i)) < 1e-6);      // every shape of the face takes both the same way
  for (let i = 0; i < n; i += 1) {
    const key = `${position.getX(i)},${position.getY(i)},${position.getZ(i)}`, list = seen.get(key) || [], same = list.find(k => (!normal || normal.getX(k) * normal.getX(i) + normal.getY(k) * normal.getY(i) + normal.getZ(k) * normal.getZ(i) > 0.3) && alike(k, i));
    if (same === undefined) { place[i] = from.length; from.push(i); seen.set(key, [...list, i]); } else place[i] = place[same];
  }
  const four = (attribute, Kind) => ({ itemSize: 4, array: Kind.from({ length: from.length * 4 }, (_, k) => attribute.getComponent(from[k >> 2], k & 3)) });
  return { from, place, skin: four(skinIndex, Uint16Array), weight: four(skinWeight, Float32Array), base: new Float32Array(from.length * 3), rows: new Float32Array(mesh.skeleton.bones.length * 12), said: null };
}

/** The picture of the skin that lies beside the model (an FBX keeps only its name), and whether it is read from below. */
function skinFile(map) {
  const [, name] = /^data:,(.+)$/.exec(map?.image?.url || '') || [];
  return name ? { picture: decodeURIComponent(name), from_below: Boolean(map.flipY) } : {};
}

/** Where every point of the surface is in the pose the figure stands in, and where the surface looks there. */
export function shape(T, { meshes }) {
  const p = new T.Vector3(), M = new T.Matrix4();
  for (const one of meshes) {
    const { mesh, faces, own, at, normal } = one;
    if (own) {
      goWith(boneRows(mesh, M, own.rows), skinBase(T, mesh, own), own.skin, own.weight, at);
      M.multiplyMatrices(mesh.matrixWorld, mesh.bindMatrixInverse);  // nothing, as long as the surface goes with its bones alone
      if (M.elements.some((x, i) => Math.abs(x - (i % 5 ? 0 : 1)) > 1e-6)) for (let i = 0; i < at.length; i += 3) p.fromArray(at, i).applyMatrix4(M).toArray(at, i);
    } else for (let i = 0; i < at.length / 3; i += 1) mesh.getVertexPosition(i, p).applyMatrix4(mesh.matrixWorld).toArray(at, i * 3);
    normal.fill(0);
    for (let f = 0; f < faces.length; f += 3) {
      const [a, b, c] = [faces[f] * 3, faces[f + 1] * 3, faces[f + 2] * 3];
      const ux = at[b] - at[a], uy = at[b + 1] - at[a + 1], uz = at[b + 2] - at[a + 2], vx = at[c] - at[a], vy = at[c + 1] - at[a + 1], vz = at[c + 2] - at[a + 2];
      const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
      normal[a] += nx; normal[a + 1] += ny; normal[a + 2] += nz; normal[b] += nx; normal[b + 1] += ny; normal[b + 2] += nz; normal[c] += nx; normal[c + 1] += ny; normal[c + 2] += nz;
    }
    for (let i = 0; i < normal.length; i += 3) { const l = Math.hypot(normal[i], normal[i + 1], normal[i + 2]) || 1; normal[i] /= l; normal[i + 1] /= l; normal[i + 2] /= l; }
  }
}

/** A picture of w × h points: four numbers a point — material + 1 (0: nothing), light 0…1, u, v. The camera looks along
 *  `way` (a level unit vector) at `middle` and sees `half` up and down from it; `right` goes to the right of the picture.
 *  `near`: what lies closer to the camera than this many metres before `middle` is not drawn. */
export function picture({ meshes }, { middle, way, right, up, half, near = Infinity }, w, h) {
  const out = new Float32Array(w * h * 4), depth = new Float32Array(w * h).fill(Infinity), scale = h / 2 / half;
  for (const { corners, faces, skin, uvs, at, normal } of meshes) {
    const n = at.length / 3, x = new Float32Array(n), y = new Float32Array(n), z = new Float32Array(n), light = new Float32Array(n);
    for (let i = 0; i < n; i += 1) {
      const dx = at[i * 3] - middle.x, dy = at[i * 3 + 1] - middle.y, dz = at[i * 3 + 2] - middle.z, nx = normal[i * 3], ny = normal[i * 3 + 1], nz = normal[i * 3 + 2];
      x[i] = w / 2 + (dx * right.x + dy * right.y + dz * right.z) * scale; y[i] = h / 2 - (dx * up.x + dy * up.y + dz * up.z) * scale; z[i] = dx * way.x + dy * way.y + dz * way.z;
      // light from above, a little to the side of the camera; a surface seen from behind is lit as from the front
      const facing = -(nx * way.x + ny * way.y + nz * way.z), s = facing < 0 ? -1 : 1, side = nx * right.x + ny * right.y + nz * right.z, top = nx * up.x + ny * up.y + nz * up.z;
      light[i] = Math.min(1, 0.42 + 0.58 * Math.max(0, s * (0.7 * facing + 0.25 * side + 0.55 * top)));
    }
    for (let f = 0; f < faces.length; f += 3) {
      const a = faces[f], b = faces[f + 1], c = faces[f + 2], area = (x[b] - x[a]) * (y[c] - y[a]) - (x[c] - x[a]) * (y[b] - y[a]), uv = uvs.get(skin[f / 3]);
      if (Math.abs(area) < 1e-9) continue;
      const x0 = Math.max(0, Math.ceil(Math.min(x[a], x[b], x[c]) - 0.5)), x1 = Math.min(w - 1, Math.floor(Math.max(x[a], x[b], x[c]) - 0.5));
      const y0 = Math.max(0, Math.ceil(Math.min(y[a], y[b], y[c]) - 0.5)), y1 = Math.min(h - 1, Math.floor(Math.max(y[a], y[b], y[c]) - 0.5));
      for (let py = y0; py <= y1; py += 1) for (let px = x0; px <= x1; px += 1) {
        const qx = px + 0.5, qy = py + 0.5;
        const wb = ((qx - x[a]) * (y[c] - y[a]) - (x[c] - x[a]) * (qy - y[a])) / area, wc = ((x[b] - x[a]) * (qy - y[a]) - (qx - x[a]) * (y[b] - y[a])) / area, wa = 1 - wb - wc;
        if (wa < 0 || wb < 0 || wc < 0) continue;
        const d = wa * z[a] + wb * z[b] + wc * z[c], k = py * w + px;
        if (d >= depth[k] || d < -near) continue;
        depth[k] = d;
        out[k * 4] = skin[f / 3] + 1; out[k * 4 + 1] = wa * light[a] + wb * light[b] + wc * light[c];
        if (uv) { const i = corners[f], j = corners[f + 1], m = corners[f + 2]; out[k * 4 + 2] = wa * uv.getX(i) + wb * uv.getX(j) + wc * uv.getX(m); out[k * 4 + 3] = wa * uv.getY(i) + wb * uv.getY(j) + wc * uv.getY(m); }
      }
    }
  }
  return out;
}

/** A picture made small for a film of hundreds of them: which material is where, pressed, then the light and the place in
 *  the picture of the skin of only those points where something is. `take_sheet.py` (`Reel`) reads it. */
export function packed(points) {
  const n = points.length / 4, number = new Uint8Array(n), there = [];
  for (let i = 0; i < n; i += 1) if ((number[i] = points[i * 4])) there.push(i);
  const what = deflateRawSync(number, { level: 1 }), head = Buffer.alloc(8), light = new Uint8Array(there.length), place = new Uint16Array(there.length * 2), part = x => Math.round((x - Math.floor(x)) * 65535);
  there.forEach((i, k) => { light[k] = Math.round(points[i * 4 + 1] * 255); place[k * 2] = part(points[i * 4 + 2]); place[k * 2 + 1] = part(points[i * 4 + 3]); });
  head.writeUInt32LE(what.length, 0); head.writeUInt32LE(there.length, 4);
  return Buffer.concat([head, what, light, Buffer.from(place.buffer)]);
}
