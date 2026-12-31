// A viewer part can be a slice of a GLB primitive. Retain the source identity
// without storing runtime IDs in the model or in its exported extras.
const bindings = new WeakMap();

function uvAttributes(geometry) {
  return Object.entries(geometry.attributes).filter(([name]) => /^uv\d*$/.test(name));
}

function attributeVersion(attribute) {
  return attribute?.isInterleavedBufferAttribute ? attribute.data.version : attribute?.version;
}

export function sourcePrimitive(parser, object, assetSha256) {
  if (!assetSha256 || object.isInstancedMesh || object.isSkinnedMesh || object.morphTargetInfluences?.length)
    return null;
  const association = parser.associations.get(object);
  if (!association) return null;
  const { meshes: mesh, primitives: primitive } = association;
  const mode = parser.json.meshes?.[mesh]?.primitives?.[primitive]?.mode ?? 4;
  if (!Number.isInteger(mesh) || !Number.isInteger(primitive) || mode !== 4) return null;
  for (let current = object; current; current = current.parent) {
    const node = parser.associations.get(current)?.nodes;
    if (Number.isInteger(node) && parser.json.nodes?.[node]?.mesh === mesh)
      return { assetSha256, node, mesh, primitive };
  }
  return null;
}

export function bindSourcePrimitive(object, identity, sourceTriangles = null) {
  if (!identity) return;
  bindings.set(object, { identity, sourceTriangles, snapshot: snapshotSurface(object.geometry) });
}

export function snapshotSurface(geometry) {
  const index = geometry.index;
  const position = geometry.getAttribute('position');
  return {
    geometry, index, position,
    indexVersion: attributeVersion(index), positionVersion: attributeVersion(position),
    uv: new Map(uvAttributes(geometry).map(([name, attribute]) => [name, { attribute, version: attributeVersion(attribute) }])),
  };
}

export function matchesSurface(geometry, snapshot) {
  const { index, position } = snapshot;
  if (geometry !== snapshot.geometry || geometry.index !== index || geometry.getAttribute('position') !== position ||
      attributeVersion(index) !== snapshot.indexVersion || attributeVersion(position) !== snapshot.positionVersion)
    return false;
  const uvs = uvAttributes(geometry);
  return uvs.length === snapshot.uv.size && uvs.every(([name, attribute]) => {
    const saved = snapshot.uv.get(name);
    return saved?.attribute === attribute && saved.version === attributeVersion(attribute);
  });
}

export function sourceSurfaceAddress(object, triangle, barycentric) {
  const binding = bindings.get(object);
  if (!binding || !barycentric || !Number.isInteger(triangle) || triangle < 0 ||
      !matchesSurface(object.geometry, binding.snapshot)) return null;
  const { index, position } = binding.snapshot;
  if (triangle * 3 + 2 >= (index?.count ?? position.count)) return null;
  const sourceTriangle = binding.sourceTriangles ? binding.sourceTriangles[triangle] : triangle;
  if (!Number.isInteger(sourceTriangle)) return null;
  return { ...binding.identity, triangle: sourceTriangle, barycentric };
}

export function sourcePrimitiveScope(object) {
  const binding = bindings.get(object);
  if (!binding || !matchesSurface(object.geometry, binding.snapshot)) return null;
  const { index, position } = binding.snapshot;
  return {
    ...binding.identity,
    triangles: binding.sourceTriangles ? Array.from(binding.sourceTriangles)
      : Array.from({length: (index?.count ?? position.count) / 3}, (_, i) => i),
  };
}
