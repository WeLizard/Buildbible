const HEX = /^[0-9a-f]{64}$/;
const MANIFEST = 'material_layers.json';
const MAX_LAYERS = 24;
const MAX_BYTES = 256 * 1024 ** 2;
const EDITABLE_FIELDS = new Set(['materials', 'images', 'textures', 'bufferViews', 'buffers']);

function projectionMaterialsMatch(before, after, index) {
  const fields = model => {
    const material = structuredClone(model.materials[index]);
    const {index: textureIndex, ...ref} = material.pbrMetallicRoughness.baseColorTexture;
    material.pbrMetallicRoughness.baseColorTexture = ref;
    const {source, ...sampler} = model.textures[textureIndex];
    return {material, sampler};
  };
  const newIndex = after.materials[index]?.pbrMetallicRoughness?.baseColorTexture?.index;
  if (!Number.isInteger(newIndex) || newIndex < before.textures.length || !after.textures[newIndex]) return false;
  return JSON.stringify(fields(before)) === JSON.stringify(fields(after));
}

async function digest(value) {
  const bytes = value instanceof Blob ? await value.arrayBuffer() : value;
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
    byte => byte.toString(16).padStart(2, '0')).join('');
}

export function embeddedGlb(buffer) {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  const header = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (header.byteLength < 28 || header.getUint32(0, true) !== 0x46546c67 ||
      header.getUint32(4, true) !== 2 || header.getUint32(8, true) !== header.byteLength ||
      header.getUint32(16, true) !== 0x4e4f534a)
    throw Error('Некорректный GLB материального слоя.');
  const end = 20 + header.getUint32(12, true);
  if (end + 8 > header.byteLength) throw Error('Неполный GLB материального слоя.');
  if (header.getUint32(end + 4, true) !== 0x004e4942 ||
      end + 8 + header.getUint32(end, true) !== bytes.length)
    throw Error('Некорректный встроенный буфер материального слоя.');
  const model = JSON.parse(new TextDecoder().decode(bytes.subarray(20, end)));
  if ([...(model.images || []), ...(model.buffers || [])].some(item => item.uri && !item.uri.startsWith('data:')))
    throw Error('Материальный слой с внешними ресурсами не поддерживается.');
  return {model, binOffset:end + 8, bin:bytes.subarray(end + 8)};
}

const sameBytes = (a, b) => a.length === b.length && a.every((value, i) => b[i] === value);
const sameJson = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// Содержимое куска буфера без его места: при пересборке поверх слоя ненужные картинки выбрасываются и куски съезжают.
function viewContent({model, bin}, index) {
  const {byteOffset = 0, ...layout} = model.bufferViews[index];
  return {layout, bytes:bin.subarray(byteOffset, byteOffset + layout.byteLength)};
}
function sameView(before, after, a, b) {
  const left = viewContent(before, a), right = viewContent(after, b);
  return sameJson(left.layout, right.layout) && sameBytes(left.bytes, right.bytes);
}

function sameTexture(before, after, a, b) {
  const {source:from, ...samplerA} = before.model.textures[a], {source:to, ...samplerB} = after.model.textures[b];
  if (!sameJson(samplerA, samplerB) || (from === undefined) !== (to === undefined)) return false;
  if (from === undefined) return true;
  const {bufferView:viewA, ...imageA} = before.model.images[from], {bufferView:viewB, ...imageB} = after.model.images[to];
  if (!sameJson(imageA, imageB) || (viewA === undefined) !== (viewB === undefined)) return false;
  return viewA === undefined || sameView(before, after, viewA, viewB);
}

// Материал тот же, если совпали все поля, а номера текстур ведут к тем же картинкам.
function sameMaterial(before, after, a, b, inSlot = false) {
  if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object') return a === b;
  const keys = Object.keys(a);
  if (Array.isArray(a) !== Array.isArray(b) || !sameJson(keys.sort(), Object.keys(b).sort())) return false;
  return keys.every(key => inSlot && key === 'index' && Number.isInteger(a[key]) && Number.isInteger(b[key])
    ? sameTexture(before, after, a[key], b[key])
    : sameMaterial(before, after, a[key], b[key], key.endsWith('Texture')));
}

// Материальный слой вправе менять один материал и его картинки. Сетка и остальные материалы сверяются по содержимому.
export function sameStructure(before, after, materialIndex) {
  const loose = new Set([...EDITABLE_FIELDS, 'accessors']);
  const fixed = model => Object.fromEntries(Object.entries(model).filter(([key]) => !loose.has(key)));
  const buffers = model => model.buffers?.map(({byteLength, ...rest}) => rest);
  const old = before.model.materials, now = after.model.materials;
  if (!Number.isInteger(materialIndex) || materialIndex < 0 || !old?.[materialIndex] || now?.length !== old.length ||
      !sameJson(fixed(before.model), fixed(after.model)) || !sameJson(buffers(before.model), buffers(after.model)))
    return false;
  const from = before.model.accessors || [], to = after.model.accessors || [];
  if (from.length !== to.length) return false;
  const checked = new Set();                    // десятки частей сетки делят одни и те же куски буфера
  for (let i = 0; i < from.length; i++) {
    const {bufferView:a, ...left} = from[i], {bufferView:b, ...right} = to[i];
    if (!sameJson(left, right) || (a === undefined) !== (b === undefined)) return false;
    if (a === undefined || checked.has(a + ':' + b)) continue;
    if (!sameView(before, after, a, b)) return false;
    checked.add(a + ':' + b);
  }
  return old.every((material, i) => i === materialIndex || sameMaterial(before, after, material, now[i]));
}

export async function materialLayerImage(layer, channel) {
  if (channel === 'mask') return layer.mask;
  // The rebuild stores all exported texture slots in the candidate as embedded PNGs.
  const {model, binOffset} = embeddedGlb(await layer.candidate.arrayBuffer());
  const material = model.materials[layer.receipt.materialIndex];
  const refs = {
    base:material.pbrMetallicRoughness.baseColorTexture,
    orm:material.pbrMetallicRoughness.metallicRoughnessTexture,
    normal:material.normalTexture,
    emission:material.emissiveTexture,
  };
  const image = model.images[model.textures[refs[channel].index].source];
  const view = model.bufferViews[image.bufferView];
  const offset = binOffset + (view.byteOffset || 0);
  return layer.candidate.slice(offset, offset + view.byteLength, image.mimeType);
}

function checkBounds(items) {
  if (!Array.isArray(items) || items.length > MAX_LAYERS ||
      items.some(item => !(item?.candidate instanceof Blob) || !(item?.mask instanceof Blob)) ||
      items.reduce((total, item) => total + item.candidate.size + item.mask.size, 0) > MAX_BYTES)
    throw Error('Материальная история превышает предел 24 слоёв или 256 МиБ либо повреждена.');
}

async function verifyLayer(layer, expectedSource, baseBytes, parent) {
  const {receipt, candidate, mask} = layer;
  const rebuild = receipt?.operation === 'materialRebuild' &&
    receipt.recipe?.sourceSha256 === expectedSource && Array.isArray(receipt.recipe?.regions);
  const projection = receipt?.operation === 'materialProjection' && receipt.sourceSha256 === expectedSource &&
    parent?.materialIndex === receipt.materialIndex && parent?.maskSha256 === receipt.maskSha256 &&
    receipt.baselineScope === 'authorizedUVMask' && Number.isSafeInteger(receipt.atlasChangedTexels) &&
    receipt.atlasChangedTexels > 0 && receipt.targetTexels === receipt.atlasChangedTexels;
  if (receipt?.schemaVersion !== 1 || (!rebuild && !projection) ||
      !HEX.test(receipt.candidateSha256) || !HEX.test(receipt.maskSha256))
    throw Error('Квитанция материального слоя отсутствует или относится к другой ревизии.');
  const bytes = await candidate.arrayBuffer();
  if (await digest(bytes) !== receipt.candidateSha256 || await digest(mask) !== receipt.maskSha256)
    throw Error('Карты или GLB материального слоя не совпадают с квитанцией.');
  const before = embeddedGlb(baseBytes), after = embeddedGlb(bytes);
  if (!sameStructure(before, after, receipt.materialIndex) ||
      (projection && !projectionMaterialsMatch(before.model, after.model, receipt.materialIndex)))
    throw Error('Материальный слой изменил геометрию или защищённые данные GLB.');
  return bytes;
}

async function verifyChain(original, items) {
  checkBounds(items);
  if (!items.length) return;
  let revision = await digest(original);
  let base = original;
  let parent = null;
  for (const item of items) {
    base = await verifyLayer(item, revision, base, parent);
    revision = item.receipt.candidateSha256;
    parent = item.receipt;
  }
}

export async function readMaterialProject(original, entries) {
  if (!entries.has(MANIFEST)) return [];
  const decode = new TextDecoder('utf-8', {fatal:true});
  const manifest = JSON.parse(decode.decode(entries.get(MANIFEST)));
  if (manifest?.version !== 1 || !Number.isInteger(manifest.count) || manifest.count < 1 || manifest.count > MAX_LAYERS)
    throw Error('Неподдерживаемая история материалов в ZIP.');
  const required = name => {
    const value = entries.get(name);
    if (!value?.length) throw Error('В ZIP отсутствуют данные материального слоя.');
    return value;
  };
  const items = Array.from({length:manifest.count}, (_, index) => {
    const dir = 'material_layers/' + index;
    return {
      receipt: JSON.parse(decode.decode(required(dir + '/receipt.json'))),
      candidate: new Blob([required(dir + '/candidate.glb')], {type:'model/gltf-binary'}),
      mask: new Blob([required(dir + '/mask.png')], {type:'image/png'}),
    };
  });
  await verifyChain(original, items);
  return items;
}

export function createMaterialProject({history, getOriginal, persist, changed}) {
  let items = [];
  let original = null;
  let busy = false;

  function active() {
    return getOriginal() === original ? items : [];
  }

  function work() {
    const item = active().at(-1);
    const model = getOriginal();
    return model ? {bytes:item?.candidate || model, sha:item?.receipt.candidateSha256, item} : null;
  }

  async function select(expected, next) {
    if (getOriginal() !== original || expected !== items)
      throw Error('Материальная история относится к другой ревизии проекта.');
    if (busy) throw Error('Дождитесь записи материального слоя.');
    busy = true;
    try {
      await persist(next);
      if (getOriginal() !== original || expected !== items)
        throw Error('Проект изменился во время сохранения слоя.');
      items = next;
      changed();
    } finally {
      busy = false;
    }
  }

  function addEntry(previous, next) {
    const {receipt} = next.at(-1);
    const label = receipt.operation === 'materialProjection' ? 'Проекция поверх PBR-материала ' : 'PBR-материал ';
    history.push(label + (receipt.materialIndex + 1),
      () => select(next, previous), () => select(previous, next));
  }

  async function apply(staged, base) {
    const model = getOriginal();
    const start = items;
    const current = work();
    if (!model || history.busy || current?.bytes !== base.bytes)
      throw Error('Черновик устарел. Постройте его заново.');
    if (!original && !items.length) original = model;
    const next = [...start, staged];
    checkBounds(next);
    const baseBytes = current.bytes instanceof Blob ? await current.bytes.arrayBuffer() : current.bytes;
    await verifyLayer(staged, current.sha || await digest(model), baseBytes, current.item?.receipt);
    if (model !== getOriginal() || start !== items || history.busy)
      throw Error('Проект изменился во время проверки черновика.');
    await select(start, next);
    addEntry(start, next);
  }

  async function restore(next, {save = false, verified = false} = {}) {
    const model = getOriginal();
    if (!verified) await verifyChain(model, next);
    if (getOriginal() !== model) throw Error('Исходная модель изменилась при восстановлении.');
    if (save) await persist(next);
    original = model;
    let previous = [];
    for (let i = 0; i < next.length; i++) {
      const chain = i === next.length - 1 ? next : next.slice(0, i + 1);
      addEntry(previous, chain);
      previous = chain;
    }
    items = next.length ? next : previous;
    changed();
  }

  async function bundle() {
    const current = active();
    if (!current.length) return [];
    const encoder = new TextEncoder();
    const entries = [{name:MANIFEST, data:encoder.encode(JSON.stringify({version:1, count:current.length}))}];
    for (const [index, item] of current.entries()) {
      const dir = 'material_layers/' + index;
      entries.push(
        {name:dir + '/receipt.json', data:encoder.encode(JSON.stringify(item.receipt))},
        {name:dir + '/candidate.glb', data:new Uint8Array(await item.candidate.arrayBuffer())},
        {name:dir + '/mask.png', data:new Uint8Array(await item.mask.arrayBuffer())},
      );
    }
    return entries;
  }

  function clear() {
    original = null;
    items = [];
    changed();
  }

  return {active, apply, restore, clear, work, bundle, get busy() { return busy; }};
}
