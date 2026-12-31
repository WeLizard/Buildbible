// GLB с новой развёрткой: сетка, кости, морфы и узлы остаются прежними, меняются только точки развёртки и картинки материала.
// Чистый разбор файла, без экрана (test_glb_uv.mjs).
const SIZE = { 5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4 }, WIDE = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4, MAT2: 4, MAT3: 9, MAT4: 16 };
const PACKED = { KHR_draco_mesh_compression: 'Draco', EXT_meshopt_compression: 'Meshopt', KHR_meshopt_compression: 'Meshopt' };

export function openGlb(buffer) {
  const v = new DataView(buffer), bad = (why) => Error(`Файл модели не подходит: ${why}.`);
  if (v.byteLength < 28 || v.getUint32(0, true) !== 0x46546c67 || v.getUint32(16, true) !== 0x4e4f534a) throw bad('нужен GLB второй версии');
  const end = 20 + v.getUint32(12, true), json = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 20, end - 20)));
  for (const [key, name] of Object.entries(PACKED)) if (json.extensionsUsed?.includes(key)) throw bad(`сетка сжата ${name}, сохраните её без сжатия`);
  if ((json.buffers || []).length > 1 || (json.buffers || []).some((b) => b.uri) || (json.images || []).some((i) => i.uri && !i.uri.startsWith('data:'))) throw bad('картинки или буферы лежат отдельными файлами');
  return { json, bin: end + 8 <= buffer.byteLength ? new Uint8Array(buffer, end + 8, v.getUint32(end, true)) : new Uint8Array(0) };
}

// значения аксессора подряд, без шага и без разреженной записи; байты каждого элемента — как в файле
function dense({ json, bin }, index) {
  const a = json.accessors[index], unit = SIZE[a.componentType], step = unit * WIDE[a.type], out = new Uint8Array(step * a.count);
  const read = (view, offset, count, size, put) => { const b = json.bufferViews[view], stride = b.byteStride || size, base = (b.byteOffset || 0) + (offset || 0); for (let i = 0; i < count; i++) put(i, bin.subarray(base + i * stride, base + i * stride + size)); };
  if (a.bufferView !== undefined) read(a.bufferView, a.byteOffset, a.count, step, (i, b) => out.set(b, i * step));
  if (a.sparse) {
    const { count, indices, values } = a.sparse, s = SIZE[indices.componentType], at = [];
    read(indices.bufferView, indices.byteOffset, count, s, (i, b) => at.push(b[0] | (s > 1 ? b[1] << 8 : 0) | (s > 2 ? (b[2] << 16) | (b[3] << 24) : 0)));
    read(values.bufferView, values.byteOffset, count, step, (i, b) => out.set(b, at[i] * step));
  }
  return { a, step, bytes: out };
}

// где в материале лежат картинки, привязанные к первой развёртке
export function slots(json, material) {
  const out = [], walk = (o) => { for (const [key, v] of Object.entries(o || {})) { if (!v || typeof v !== 'object') continue; if (/Texture$/.test(key) && Number.isInteger(v.index)) { const t = v.extensions?.KHR_texture_transform; if ((t?.texCoord ?? v.texCoord ?? 0) === 0) out.push({ ref: v, kind: /normal/i.test(key) ? 'normal' : /^(baseColor|emissive|diffuse|specularColor|sheenColor)Texture$/.test(key) ? 'color' : 'data', turn: t ? { offset: t.offset || [0, 0], rotation: t.rotation || 0, scale: t.scale || [1, 1] } : null }); } else walk(v); } };
  walk(json.materials?.[material]); return out;
}
const sourceOf = (t) => t.extensions?.EXT_texture_webp?.source ?? t.extensions?.EXT_texture_avif?.source ?? t.source;
// список картинок материалов: одна и та же картинка с тем же сдвигом переносится один раз
export function pictures(glb, materials) {
  const found = new Map();
  for (const m of materials) for (const s of slots(glb.json, m)) {
    const image = sourceOf(glb.json.textures[s.ref.index]); if (!Number.isInteger(image)) throw Error('Картинка материала сжата для видеокарты (KTX2): перенести её на новую развёртку нельзя.');
    const key = `${image}|${s.kind}|${JSON.stringify(s.turn)}`; if (!found.has(key)) found.set(key, { key, image, kind: s.kind, turn: s.turn, refs: [] }); found.get(key).refs.push(s.ref);
  }
  return [...found.values()];
}
export function imageBytes({ json, bin }, index) {
  const i = json.images[index]; if (i.uri) { const [head, body] = i.uri.split(','); return { mime: head.slice(5).split(';')[0], bytes: Uint8Array.from(atob(body), (c) => c.charCodeAt(0)) }; }
  const b = json.bufferViews[i.bufferView]; return { mime: i.mimeType, bytes: bin.slice(b.byteOffset || 0, (b.byteOffset || 0) + b.byteLength) };
}
// материалы, которые делят одну картинку, делят и развёртку: их раскладывают вместе
export function family(json, material) {
  const of = (m) => new Set(slots(json, m).map((s) => sourceOf(json.textures[s.ref.index]))), out = new Set([material]);
  for (let grown = true; grown;) { grown = false; const mine = new Set([...out].flatMap((m) => [...of(m)])); (json.materials || []).forEach((_, m) => { if (!out.has(m) && [...of(m)].some((i) => mine.has(i))) { out.add(m); grown = true; } }); }
  return out;
}

// changes: [{mesh, primitive, from — старая вершина для каждой новой, uv — 0…1, index}]; moved: Map(ключ картинки → {bytes, mime})
export function writeGlb({ json: source, bin }, materials, changes, moved = new Map()) {
  const json = structuredClone(source), old = { json: source, bin }, parts = [], views = json.bufferViews || (json.bufferViews = []), uses = new Map();
  const count = (i) => { if (Number.isInteger(i)) uses.set(i, (uses.get(i) || 0) + 1); }, each = (p, fn) => { fn(p.indices); Object.values(p.attributes).forEach(fn); (p.targets || []).forEach((t) => Object.values(t).forEach(fn)); };
  json.meshes.forEach((m) => m.primitives.forEach((p) => each(p, count))); (json.skins || []).forEach((s) => count(s.inverseBindMatrices)); (json.animations || []).forEach((a) => a.samplers.forEach((s) => { count(s.input); count(s.output); })); (json.nodes || []).forEach((n) => Object.values(n.extensions?.EXT_mesh_gpu_instancing?.attributes || {}).forEach(count));
  const free = [], fresh = [], put = (bytes, extra) => { fresh.push(bytes); views.push({ buffer: 0, byteLength: bytes.byteLength, ...extra, fresh: fresh.length }); return views.length - 1; };
  const accessor = (a, bytes, extra) => { const { bufferView, byteOffset, sparse, ...rest } = a, item = { ...rest, bufferView: put(bytes, extra) }, i = free.length ? free.pop() : json.accessors.length; json.accessors[i] = item; return i; };
  for (const c of changes) { const p = json.meshes[c.mesh].primitives[c.primitive]; each(p, (i) => { if (Number.isInteger(i) && !(uses.set(i, uses.get(i) - 1).get(i))) free.push(i); }); }
  for (const c of changes) {
    const p = json.meshes[c.mesh].primitives[c.primitive], n = c.from.length;
    const pick = (i) => { const { a, step, bytes } = dense(old, i), wide = (step + 3) & ~3, out = new Uint8Array(wide * n); for (let v = 0; v < n; v++) out.set(bytes.subarray(c.from[v] * step, (c.from[v] + 1) * step), v * wide); return accessor({ ...a, count: n }, out, { target: 34962, ...(wide === step ? {} : { byteStride: wide }) }); };
    const attributes = {}; for (const [name, i] of Object.entries(p.attributes)) if (name !== 'TEXCOORD_0' && name !== 'TANGENT') attributes[name] = pick(i);      // касательные считаются от развёртки: старые к новой не подходят, программа построит свои
    attributes.TEXCOORD_0 = accessor({ componentType: 5126, type: 'VEC2', count: n }, new Uint8Array(Float32Array.from(c.uv).buffer), { target: 34962 });
    if (p.targets) p.targets = p.targets.map((t) => Object.fromEntries(Object.entries(t).filter(([name]) => name !== 'TANGENT').map(([name, i]) => [name, pick(i)])));
    const small = n < 65535, index = small ? Uint16Array.from(c.index) : Uint32Array.from(c.index); p.attributes = attributes; p.indices = accessor({ componentType: small ? 5123 : 5125, type: 'SCALAR', count: index.length }, new Uint8Array(index.buffer), { target: 34963 });
  }
  // картинки: новая встаёт на место старой, если старой больше никто не пользуется
  const list = pictures({ json }, materials).filter((p) => moved.has(p.key)), taken = new Set();
  for (const p of list) {
    const { bytes, mime } = moved.get(p.key), i = json.images.length; json.images.push({ name: json.images[p.image].name, mimeType: mime, bufferView: put(bytes) });
    const had = new Map(); for (const ref of p.refs) { if (!had.has(ref.index)) { const { extensions, ...rest } = json.textures[ref.index]; had.set(ref.index, json.textures.push({ ...rest, source: i }) - 1); } ref.index = had.get(ref.index); if (ref.extensions) { delete ref.extensions.KHR_texture_transform; if (!Object.keys(ref.extensions).length) delete ref.extensions; } }
    taken.add(p.image);
  }
  const refs = (o, fn) => { for (const [k, v] of Object.entries(o || {})) if (v && typeof v === 'object') { if (/Texture$/.test(k) && Number.isInteger(v.index)) fn(v); refs(v, fn); } };
  const renumber = (name, used, apply) => { const map = new Map(); json[name] = (json[name] || []).filter((_, i) => used.has(i) && map.set(i, map.size)); apply(map); };
  if (taken.size) {
    const inUse = new Set(); (json.materials || []).forEach((m) => refs(m, (r) => inUse.add(r.index))); renumber('textures', inUse, (map) => (json.materials || []).forEach((m) => refs(m, (r) => { r.index = map.get(r.index); })));
    const shown = new Set(json.textures.flatMap((t) => [t.source, ...Object.values(t.extensions || {}).map((e) => e.source)]).filter(Number.isInteger));
    renumber('images', shown, (map) => json.textures.forEach((t) => { if (Number.isInteger(t.source)) t.source = map.get(t.source); Object.values(t.extensions || {}).forEach((e) => { if (Number.isInteger(e.source)) e.source = map.get(e.source); }); }));
  }
  for (const i of free) json.accessors[i] = { componentType: 5126, type: 'SCALAR', count: 1 };      // место без данных: номера остальных аксессоров не сдвигаются
  // куски буфера: остаются только нужные, подряд
  const live = new Set(), views2 = (o, fn) => { for (const [k, v] of Object.entries(o || {})) if (k === 'bufferView' && Number.isInteger(v)) fn(o); else if (v && typeof v === 'object' && k !== 'bufferViews') views2(v, fn); };
  views2(json, (o) => live.add(o.bufferView)); let at = 0;
  const cut = views.map((v) => (v.fresh ? fresh[v.fresh - 1] : bin.subarray(v.byteOffset || 0, (v.byteOffset || 0) + v.byteLength)));
  renumber('bufferViews', live, (map) => { views2(json, (o) => { o.bufferView = map.get(o.bufferView); }); [...live].sort((a, b) => a - b).forEach((i) => { const v = json.bufferViews[map.get(i)]; delete v.fresh; v.byteOffset = at; parts.push([at, cut[i]]); at = (at + cut[i].byteLength + 3) & ~3; }); });
  json.buffers = [{ byteLength: at }]; if (json.extensionsUsed) { const text = JSON.stringify({ ...json, extensionsUsed: 0, extensionsRequired: 0 }), keep = (l) => l.filter((x) => !/^KHR_texture_transform$|^EXT_texture_(webp|avif)$/.test(x) || text.includes(`"${x}"`)); json.extensionsUsed = keep(json.extensionsUsed); if (json.extensionsRequired) json.extensionsRequired = keep(json.extensionsRequired); for (const k of ['extensionsUsed', 'extensionsRequired']) if (json[k] && !json[k].length) delete json[k]; }
  const head = new TextEncoder().encode(JSON.stringify(json)), pad = (4 - head.length % 4) % 4, total = 28 + head.length + pad + at, out = new Uint8Array(total), d = new DataView(out.buffer);
  [0x46546c67, 2, total, head.length + pad, 0x4e4f534a].forEach((x, i) => d.setUint32(i * 4, x, true)); out.set(head, 20); out.fill(32, 20 + head.length, 20 + head.length + pad); const b = 20 + head.length + pad; d.setUint32(b, at, true); d.setUint32(b + 4, 0x4e4942, true); for (const [o, bytes] of parts) out.set(bytes, b + 8 + o);
  return out.buffer;
}
