export const selectionColor = [31, 220, 244];

export function sameDepth(a, b) {
  return a > 0 && b > 0 && Math.abs(a - b) <= Math.max(2e-6, Math.abs(a) * 2e-6);
}

function coordinates(a, b, c) {
  const ab = [b[0] - a[0], b[1] - a[1]];
  const ac = [c[0] - a[0], c[1] - a[1]];
  const determinant = ab[0] * ac[1] - ab[1] * ac[0];
  if (Math.abs(determinant) < 1e-10) return null;
  return (x, y) => {
    const dx = x - a[0], dy = y - a[1];
    const v = (dx * ac[1] - dy * ac[0]) / determinant;
    const w = (dy * ab[0] - dx * ab[1]) / determinant;
    return [1 - v - w, v, w];
  };
}

export function uvSelectionPreview(THREE, mesh, camera, depth, mask, frameSize, size) {
  const { index, attributes: { position, uv } } = mesh.geometry;
  const rgba = new Uint8Array(size * size * 4);
  if (!uv) return { rgba, pixels: 0, outsideAtlasTriangles: 0, available: false };
  const worldToCamera = new THREE.Matrix4().multiplyMatrices(camera.matrixWorldInverse, mesh.matrixWorld);
  const point = new THREE.Vector3();
  const count = index?.count ?? position.count;
  let pixels = 0, outsideAtlasTriangles = 0;
  for (let i = 0; i + 2 < count; i += 3) {
    const indices = [i, i + 1, i + 2].map(vertex => index ? index.getX(vertex) : vertex);
    const atlas = indices.map(vertex => [uv.getX(vertex) * size, uv.getY(vertex) * size]);
    if (atlas.some(uv => uv.some(value => !Number.isFinite(value) || value < -1e-4 || value > size + 1e-4))) {
      outsideAtlasTriangles++;
      continue;
    }
    const inAtlas = coordinates(...atlas);
    if (!inAtlas) continue;
    const screen = indices.map(vertex => {
      point.fromBufferAttribute(position, vertex).applyMatrix4(worldToCamera);
      const z = -point.z;
      point.applyMatrix4(camera.projectionMatrix);
      return [(point.x * .5 + .5) * frameSize, (point.y * .5 + .5) * frameSize, z];
    });
    const inScreen = coordinates(...screen);
    if (!inScreen) continue;
    const min = axis => Math.max(0, Math.ceil(Math.min(...atlas.map(v => v[axis])) - .5));
    const max = axis => Math.min(size - 1, Math.floor(Math.max(...atlas.map(v => v[axis])) - .5));
    const left = min(0), right = max(0), bottom = min(1), top = max(1);
    for (let y = bottom; y <= top; y++) for (let x = left; x <= right; x++) {
      const texel = (y * size + x) * 4;
      if (rgba[texel + 3]) continue;
      const [u, v, w] = inAtlas(x + .5, y + .5);
      if (Math.min(u, v, w) < -1e-7) continue;
      const sx = Math.floor(u * screen[0][0] + v * screen[1][0] + w * screen[2][0]);
      const sy = Math.floor(u * screen[0][1] + v * screen[1][1] + w * screen[2][1]);
      if (sx < 0 || sx >= frameSize || sy < 0 || sy >= frameSize) continue;
      const sample = sy * frameSize + sx;
      if (!mask[sample]) continue;
      const [a, b, c] = inScreen(sx + .5, sy + .5);
      if (Math.min(a, b, c) < -1e-7 ||
          !sameDepth(depth[sample], a * screen[0][2] + b * screen[1][2] + c * screen[2][2])) continue;
      rgba.set(selectionColor, texel);
      rgba[texel + 3] = 255;
      pixels++;
    }
  }
  return { rgba, pixels, outsideAtlasTriangles, available: true };
}
