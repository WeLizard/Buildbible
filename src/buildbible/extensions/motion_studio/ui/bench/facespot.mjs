// Where the face of a figure is, told by the shapes that move it: the bench looks there (performer.mjs) and the film takes it
// close (film-scene.mjs). No scene: three.js comes from the caller.

// shapes that together cover a face from the brows to the lower lip
const FACE_KEYS = ['browDownLeft', 'browDownRight', 'browOuterUpLeft', 'browOuterUpRight', 'eyeBlinkLeft', 'eyeBlinkRight', 'mouthSmileLeft', 'mouthSmileRight', 'mouthLowerDownLeft', 'mouthLowerDownRight'].map(s => s.toLowerCase());

/** The surface the shapes of a face move: { bone, at, size }: `at` in the space of the bone that carries it, `size` as the figure stands
 *  now. `shapesOf(key)` → the shapes of the figure under this name, [{ mesh, index }]. Null for a figure without shapes of a face. */
export function faceSpotOf(T, root, bones, shapesOf) {
  const box = new T.Box3(), p = new T.Vector3(), d = new T.Vector3(), votes = new Map();
  root.updateMatrixWorld(true);
  for (const key of FACE_KEYS) {
    // how far the shape goes is one measure for the whole figure: a body cut into pieces by its materials carries the
    // shapes of the face on its arms and legs too, where they move nothing but the rounding of numbers
    const pieces = shapesOf(key).map(({ mesh, index }) => {
      const { position, skinIndex } = mesh.geometry.attributes, moved = mesh.geometry.morphAttributes.position?.[index];
      if (!moved || !skinIndex || !mesh.isSkinnedMesh) return null;
      const far = Float32Array.from({ length: moved.count }, (_, i) => { d.fromBufferAttribute(moved, i); if (!mesh.geometry.morphTargetsRelative) d.sub(p.fromBufferAttribute(position, i)); return d.length(); });
      return { mesh, far };
    }).filter(Boolean);
    const most = pieces.reduce((m, { far }) => far.reduce((a, b) => Math.max(a, b), m), 0);
    if (!most) continue;
    for (const { mesh, far } of pieces) for (let i = 0; i < far.length; i += 1) {
      if (far[i] < most * 0.25) continue;
      const { skinIndex, skinWeight } = mesh.geometry.attributes;
      box.expandByPoint(mesh.getVertexPosition(i, p).applyMatrix4(mesh.matrixWorld));
      let best = 0;
      for (let k = 1; k < 4; k += 1) if (skinWeight.getComponent(i, k) > skinWeight.getComponent(i, best)) best = k;
      const bone = bones.indexOf(mesh.skeleton.bones[skinIndex.getComponent(i, best)]);
      votes.set(bone, (votes.get(bone) || 0) + 1);
    }
  }
  const bone = [...votes].sort((a, b) => b[1] - a[1])[0]?.[0] ?? -1;
  if (bone < 0) return null;
  const size = box.getSize(new T.Vector3());
  return { bone, at: bones[bone].worldToLocal(box.getCenter(new T.Vector3())), size: Math.max(size.x, size.y) };
}
