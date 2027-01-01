// The result goes out as a GLB: the character's own file with one new clip in it (no DOM, no three.js).
// Materials, the skeleton and base geometry stay byte for byte. Untouched tracks keep their original keys.

import { addVolumeTargets, volumeDeltaWriter } from './volume-glb.mjs';

const MAGIC = 0x46546c67, JSON_CHUNK = 0x4e4f534a, BIN_CHUNK = 0x004e4942;

// Read just the first (JSON) chunk. The file may contain hundreds of megabytes
// of embedded textures and geometry, which only the selected rig needs.
export function glbSceneBytes(buffer) {
  const view = new DataView(buffer);
  if (view.byteLength < 20 || view.getUint32(0, true) !== MAGIC || view.getUint32(4, true) !== 2 ||
      view.getUint32(16, true) !== JSON_CHUNK) return 0;
  const length = view.getUint32(12, true);
  return length <= view.getUint32(8, true) - 20 ? length : 0;
}

export function hasWeightedMesh(scene) {
  if (!Array.isArray(scene?.nodes)) return false;
  return scene.nodes.some(node => {
    const skin = scene.skins?.[node.skin], mesh = scene.meshes?.[node.mesh];
    return skin?.joints?.length && mesh?.primitives?.some(p =>
      Number.isInteger(p.attributes?.JOINTS_0) && Number.isInteger(p.attributes?.WEIGHTS_0));
  });
}

/** Fewer joints than this are not a body: a skeleton that has less is not put into a model. */
export const FEWEST_JOINTS = 8;

/** Whether there may be a skeleton in the file at all. A file of movements alone has no skin, its bones are nodes that carry nothing;
 *  a figure of stiff parts has a mesh on every bone, and they are moved. A chair has neither. */
export function mayHaveSkeleton(scene) {
  const nodes = scene?.nodes || [], joints = new Set((scene?.skins || []).flatMap(s => s.joints || []));
  nodes.forEach((n, i) => { if (!('mesh' in n || 'camera' in n)) joints.add(i); });
  for (const { channels = [] } of scene?.animations || []) for (const { target } of channels) if (Number.isInteger(target?.node)) joints.add(target.node);
  return joints.size >= FEWEST_JOINTS;
}

export function readGlb(buffer) {
  const view = new DataView(buffer);
  if (view.getUint32(0, true) !== MAGIC) throw new Error('это не GLB');
  let at = 12, json = null, bin = new Uint8Array(0);
  while (at < view.getUint32(8, true)) {
    const size = view.getUint32(at, true), type = view.getUint32(at + 4, true);
    const body = new Uint8Array(buffer, at + 8, size);
    if (type === JSON_CHUNK) json = JSON.parse(new TextDecoder().decode(body));
    else if (type === BIN_CHUNK) bin = body;
    at += 8 + size;
  }
  if (!json) throw new Error('в GLB нет описания сцены');
  return { json, bin };
}

export function writeGlb({ json, bin }) {
  const text = new TextEncoder().encode(JSON.stringify(json));
  const a = Math.ceil(text.length / 4) * 4, b = Math.ceil(bin.length / 4) * 4;
  const out = new Uint8Array(12 + 8 + a + 8 + b);
  const view = new DataView(out.buffer);
  [MAGIC, 2, out.length, a, JSON_CHUNK].forEach((v, i) => view.setUint32(i * 4, v, true));
  out.fill(0x20, 20, 20 + a);
  out.set(text, 20);
  view.setUint32(20 + a, b, true);
  view.setUint32(24 + a, BIN_CHUNK, true);
  out.set(bin, 28 + a);
  return out.buffer;
}

/**
 * A file with nothing but the character's skeleton at rest: what a clip goes out in when the character itself is
 * not a GLB. nodes: [{ name, parent, p, q, s, bone }], parents come first.
 */
export function skeletonGlb(nodes, extras = null) {
  const json = { asset: { version: '2.0', generator: 'BuildBible' }, scene: 0, scenes: [{ nodes: [], ...(extras ? { extras } : {}) }], skins: [{ joints: [] }],
    nodes: nodes.map(n => ({ name: n.name, translation: n.p, rotation: n.q, scale: n.s })) };
  nodes.forEach((n, i) => {
    if (n.parent < 0) json.scenes[0].nodes.push(i); else (json.nodes[n.parent].children = json.nodes[n.parent].children || []).push(i);
    if (n.bone) json.skins[0].joints.push(i);
  });
  return writeGlb({ json, bin: new Uint8Array(0) });
}

/**
 * Put a baked clip into the character's file.
 * baked: { times, tracks: [{ name, rotation, translation?, scale? }], shapes: [{ name, weights }], volume? }.
 * volume: [{ node, nodeIndex?, primitive, names, positions, normals, weights }] in original glTF space.
 * keepFrom: name of the clip in the same file whose channels go out unchanged for bones outside `touched`
 * (null when the clip came from another file or was cut: then everything is written from `baked`).
 * notes: what the scene of the file tells of the clip; what is undefined there is taken out of it.
 * among: the clips that are in the file already stay in it.
 */
export function putClip(buffer, baked, { name, touched, keepFrom = null, shapesTouched = true, note = null, notes = null, among = false }) {
  const { json, bin } = readGlb(buffer);
  const parts = [bin.subarray(0, json.buffers?.[0]?.byteLength ?? bin.length)];
  let length = parts[0].length;
  json.bufferViews = json.bufferViews || [];
  json.accessors = json.accessors || [];
  const addView = data => {
    const pad = (4 - (length % 4)) % 4;
    if (pad) { parts.push(new Uint8Array(pad)); length += pad; }
    json.bufferViews.push({ buffer: 0, byteOffset: length, byteLength: data.byteLength });
    parts.push(new Uint8Array(data.buffer, data.byteOffset, data.byteLength));
    length += data.byteLength;
    return json.bufferViews.length - 1;
  };
  const add = (data, type, minmax = false) => {
    const bufferView = addView(data);
    const size = { SCALAR: 1, VEC3: 3, VEC4: 4 }[type];
    json.accessors.push({ bufferView, componentType: 5126, count: data.length / size, type,
      ...(minmax ? { min: [data[0]], max: [data[data.length - 1]] } : {}) });
    return json.accessors.length - 1;
  };
  const nodes = new Map((json.nodes || []).map((n, i) => [n.name, i]));
  const kept = keepFrom ? (json.animations || []).find(a => a.name === keepFrom) : null;
  if (baked.volume?.length && (json.buffers?.length > 1 || json.buffers?.[0]?.uri !== undefined)) {
    throw new Error('Объём кожи: для экспорта нужен один встроенный буфер GLB');
  }
  const volume = baked.volume?.length ? addVolumeTargets(json, parts[0], baked, { kept, among, shapesTouched, addDelta: volumeDeltaWriter(json, addView) }) : null;
  const anim = { name, samplers: [], channels: [] };
  if (note) anim.extras = note;
  const done = new Set();
  const copy = c => {
    anim.samplers.push({ ...kept.samplers[c.sampler] });
    anim.channels.push({ sampler: anim.samplers.length - 1, target: { ...c.target } });
    done.add(`${c.target.node}:${c.target.path}`);
  };
  if (kept) {
    for (const c of kept.channels) {
      const node = json.nodes[c.target.node];
      const ours = c.target.path === 'weights' ? shapesTouched || volume?.has(c.target.node) : c.target.path !== 'scale' && touched.has(node?.name);
      if (!ours) copy(c);
    }
  }
  const input = add(baked.times, 'SCALAR', true);
  const put = (node, path, data, type, timeInput = input, interpolation = 'LINEAR') => {
    if (node === undefined || done.has(`${node}:${path}`)) return;
    done.add(`${node}:${path}`);  // a mesh of several materials is several meshes on the screen and one in the file
    anim.samplers.push({ input: timeInput, output: add(data, type), interpolation });
    anim.channels.push({ sampler: anim.samplers.length - 1, target: { node, path } });
  };
  for (const t of baked.tracks) {
    if (kept && !touched.has(t.name)) continue;
    put(nodes.get(t.name), 'rotation', t.rotation, 'VEC4');
    if (t.translation) put(nodes.get(t.name), 'translation', t.translation, 'VEC3');
    if (t.scale) put(nodes.get(t.name), 'scale', t.scale, 'VEC3');
  }
  if (!kept || shapesTouched) {
    const faces = new Map((json.nodes || []).map((n, i) => [n.name, i]).filter(([, i]) => json.nodes[i].mesh !== undefined));
    for (const s of baked.shapes) {
      const index = volume ? s.nodeIndex ?? faces.get(s.name) : faces.get(s.name);
      if (!volume?.has(index)) put(index, 'weights', s.weights, 'SCALAR');
    }
  }
  if (volume) {
    for (const [node, { times, weights, interpolation }] of volume) {
      const timeInput = times === baked.times ? input : add(times, 'SCALAR', true);
      put(node, 'weights', weights, 'SCALAR', timeInput, interpolation);
    }
  }
  json.animations = [...(among ? json.animations || [] : []), anim];
  if (notes) {
    const scene = json.scenes?.[json.scene || 0];
    if (scene) scene.extras = { ...scene.extras, ...notes };
  }
  json.buffers = [{ ...(json.buffers?.[0] || {}), byteLength: length }];
  const all = new Uint8Array(length);
  let at = 0;
  for (const p of parts) { all.set(p, at); at += p.length; }
  return writeGlb({ json, bin: all });
}

/** The same file without its pictures and materials: a clip is read for its bones, and the skin it carries along for
 *  nothing would be unpacked in the browser once more with every clip of a set. */
export function withoutPictures(buffer) {
  const { json, bin } = readGlb(buffer);
  for (const k of ['images', 'textures', 'samplers', 'materials']) delete json[k];
  (json.meshes || []).forEach(m => m.primitives.forEach(p => { delete p.material; if (p.extensions) delete p.extensions.KHR_materials_variants; }));
  json.extensionsRequired = (json.extensionsRequired || []).filter(x => !/^(KHR_materials|KHR_texture|EXT_texture)/.test(x));
  if (!json.extensionsRequired.length) delete json.extensionsRequired;
  return writeGlb({ json, bin });
}
