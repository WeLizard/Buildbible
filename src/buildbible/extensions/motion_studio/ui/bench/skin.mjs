// Where the skin of a model is in the pose its bones stand in, counted the way the video card does it: for the look over the
// surface (deform.mjs) and for the pictures without a window (raster.mjs). No scene: three.js comes from the caller.

/** Current bind-space skin, including native morphs and the preview layer. The source
 * attribute can be swapped, or updated in place. Both invalidate the compact surface. */
export function skinBase(T, mesh, own) {
  const { position } = mesh.geometry.attributes, on = mesh.morphTargetInfluences || [];
  const said = `${mesh.bindMatrix.elements}|${on}|${position.version}`;
  if (own.position === position && own.said === said) return own.base;
  const p = new T.Vector3();
  for (let m = 0; m < own.base.length / 3; m++) {
    // Use Mesh's morph evaluation without SkinnedMesh's second, bone transformation.
    T.Mesh.prototype.getVertexPosition.call(mesh, own.from ? own.from[m] : m, p);
    p.applyMatrix4(mesh.bindMatrix).toArray(own.base, m * 3);
  }
  own.position = position;
  own.said = said;
  return own.base;
}

/** The matrices of the bones of a mesh now, twelve numbers a bone, by rows. */
export function boneRows(mesh, M, out) {
  const { bones, boneInverses } = mesh.skeleton;
  bones.forEach((b, j) => {
    const e = M.multiplyMatrices(b.matrixWorld, boneInverses[j]).elements;
    for (let r = 0; r < 3; r += 1) for (let c = 0; c < 4; c += 1) out[j * 12 + r * 4 + c] = e[c * 4 + r];
  });
  return out;
}

/** Every point goes with its bones: `base` — where the points are at rest, `list` — which of them (all without it). */
export function goWith(rows, base, skin, weight, out, list = null) {
  const si = skin.array, sw = weight.array, plain = skin.itemSize === 4 && !skin.isInterleavedBufferAttribute && !weight.isInterleavedBufferAttribute && !weight.normalized;
  for (let m = 0, n = list ? list.length : base.length / 3; m < n; m += 1) {
    const i = list ? list[m] : m, x = base[i * 3], y = base[i * 3 + 1], z = base[i * 3 + 2];
    let ox = 0, oy = 0, oz = 0;
    for (let k = 0; k < 4; k += 1) {
      const w = plain ? sw[i * 4 + k] : weight.getComponent(i, k);
      if (!w) continue;
      const o = (plain ? si[i * 4 + k] : skin.getComponent(i, k)) * 12;
      ox += w * (rows[o] * x + rows[o + 1] * y + rows[o + 2] * z + rows[o + 3]);
      oy += w * (rows[o + 4] * x + rows[o + 5] * y + rows[o + 6] * z + rows[o + 7]);
      oz += w * (rows[o + 8] * x + rows[o + 9] * y + rows[o + 10] * z + rows[o + 11]);
    }
    out[i * 3] = ox; out[i * 3 + 1] = oy; out[i * 3 + 2] = oz;
  }
  return out;
}
