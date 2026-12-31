// A glTF weights channel belongs to a node and covers every primitive of its mesh.
function volumeError(detail) {
  throw new Error(`Объём кожи: ${detail}`);
}

function sameValues(a, b) {
  return a.length === b.length && a.every((value, i) => value === b[i]);
}

function namesOfNodes(nodes) {
  const named = new Map();
  nodes.forEach((v, i) => {
    if (typeof v.name !== 'string' || !v.name.trim() || v.mesh === undefined) return;
    if (!named.has(v.name)) named.set(v.name, []);
    named.get(v.name).push(i);
  });
  return named;
}

function weightsOf(data, count) {
  if (!(data instanceof Float32Array) || data.length !== count || !data.every(Number.isFinite)) {
    volumeError('неверное число или значение весов на кадрах');
  }
  return data;
}

function defaultWeights(values, count) {
  if (values === undefined) return Array(count).fill(0);
  if (!Array.isArray(values) || values.length !== count || !values.every(Number.isFinite)) {
    volumeError('в исходной модели число весов не совпадает с числом морфов');
  }
  return values;
}

// Native weights and times are FLOAT SCALAR accessors. Sparse values override the underlying view.
function readScalars(json, bin, index) {
  const accessor = json.accessors[index];
  if (accessor?.type !== 'SCALAR' || accessor.componentType !== 5126 || accessor.normalized ||
      !Number.isInteger(accessor.count) || accessor.count < 1) {
    volumeError('не удалось прочитать исходный канал весов GLB');
  }
  const viewOf = i => {
    const view = json.bufferViews[i], offset = view?.byteOffset ?? 0;
    if (view?.buffer !== 0 || view.extensions?.EXT_meshopt_compression || offset < 0 ||
        view.byteLength < 1 || offset + view.byteLength > bin.byteLength) {
      volumeError('исходные веса используют несовместимый буфер GLB');
    }
    return new DataView(bin.buffer, bin.byteOffset + offset, view.byteLength);
  };
  const out = new Float32Array(accessor.count);
  if (accessor.bufferView !== undefined) {
    const view = viewOf(accessor.bufferView), offset = accessor.byteOffset ?? 0;
    const stride = json.bufferViews[accessor.bufferView].byteStride ?? 4;
    for (let i = 0; i < out.length; i += 1) out[i] = view.getFloat32(offset + i * stride, true);
  }
  if (accessor.sparse) {
    const { indices, values, count } = accessor.sparse;
    const types = { 5121: ['getUint8', 1], 5123: ['getUint16', 2], 5125: ['getUint32', 4] };
    const type = types[indices.componentType];
    if (!type || count > out.length) volumeError('неверные разреженные данные исходных весов');
    const [read, bytes] = type, ids = viewOf(indices.bufferView), data = viewOf(values.bufferView);
    for (let i = 0; i < count; i += 1) {
      const row = ids[read]((indices.byteOffset ?? 0) + i * bytes, true);
      if (row >= out.length) volumeError('неверный индекс исходного веса');
      out[row] = data.getFloat32((values.byteOffset ?? 0) + 4 * i, true);
    }
  }
  return weightsOf(out, out.length);
}

function linearRows(times, weights, width) {
  let left = 0;
  return (time, out, offset) => {
    while (left + 1 < times.length && time >= times[left + 1]) left += 1;
    const a = left * width;
    if (left + 1 === times.length || time <= times[left]) {
      out.set(weights.subarray(a, a + width), offset);
      return;
    }
    const alpha = (time - times[left]) / (times[left + 1] - times[left]);
    for (let j = 0; j < width; j += 1) out[offset + j] = weights[a + j] * (1 - alpha) + weights[a + width + j] * alpha;
  };
}

function constantNative({ times, values, interpolation }, width) {
  if (interpolation !== 'CUBICSPLINE') return values.every((v, i) => v === values[i % width]);
  if (times.length === 1) return true;
  return values.every((v, i) => {
    const row = Math.floor(i / width);
    if (row === 0 || row === times.length * 3 - 1) return true;
    return row % 3 === 1 ? v === values[width + (i % width)] : v === 0;
  });
}

function mergeWeights(bakeTimes, group, native, nativeWidth) {
  const volumeWidth = group.names.length, width = nativeWidth + volumeWidth;
  const interpolation = native?.interpolation ?? 'LINEAR';
  if (!native?.times) {
    const weights = new Float32Array(bakeTimes.length * width);
    for (let f = 0; f < bakeTimes.length; f += 1) {
      weights.set(native.values?.subarray(f * nativeWidth, (f + 1) * nativeWidth) ?? native.defaults, f * width);
      weights.set(group.weights.subarray(f * volumeWidth, (f + 1) * volumeWidth), f * width + nativeWidth);
    }
    return { times: bakeTimes, weights, interpolation };
  }

  if (interpolation !== 'LINEAR') {
    // When the new weights are constant, the original interpolation can describe both tracks.
    if (!group.weights.every((v, i) => v === group.weights[i % volumeWidth])) {
      if (constantNative(native, nativeWidth)) {
        const start = interpolation === 'CUBICSPLINE' ? nativeWidth : 0;
        const values = Float32Array.from({ length: native.times.length * nativeWidth }, (_, i) =>
          native.values[start + (i % nativeWidth)]);
        return mergeWeights(bakeTimes, group, { ...native, values, interpolation: 'LINEAR' }, nativeWidth);
      }
      volumeError(`меняющиеся веса коррекции нельзя объединить с исходной интерполяцией ${interpolation}. Отключи коррекцию объёма для экспорта этого клипа`);
    }
    const tail = bakeTimes[bakeTimes.length - 1], last = native.times.length - 1;
    const extend = tail > native.times[last];
    const times = extend ? Float32Array.from([...native.times, tail]) : native.times;
    const rows = interpolation === 'CUBICSPLINE' ? 3 : 1;
    const weights = new Float32Array(times.length * width * rows);
    for (let i = 0; i < times.length; i += 1) {
      for (let row = 0; row < rows; row += 1) {
        const value = rows === 1 || row === 1, out = (i * rows + row) * width;
        const inRange = i <= last && !(extend && i === last && row === 2);
        if (inRange || value) {
          const start = (Math.min(i, last) * rows + row) * nativeWidth;
          weights.set(native.values.subarray(start, start + nativeWidth), out);
        }
        if (value) weights.set(group.weights.subarray(0, volumeWidth), out + nativeWidth);
      }
    }
    return { times, weights, interpolation };
  }

  // Extra keys preserve slope changes in either curve, even between bake frames.
  const times = sameValues(bakeTimes, native.times) ? bakeTimes :
    Float32Array.from([...new Set([...bakeTimes, ...native.times])].sort((a, b) => a - b));
  const weights = new Float32Array(times.length * width);
  const sampleNative = linearRows(native.times, native.values, nativeWidth);
  const sampleVolume = linearRows(bakeTimes, group.weights, volumeWidth);
  times.forEach((time, i) => {
    sampleNative(time, weights, i * width);
    sampleVolume(time, weights, i * width + nativeWidth);
  });
  return { times, weights, interpolation };
}


/** Add new targets and prepare a single interleaved weights channel for each affected node. */
export function addVolumeTargets(json, bin, baked, { kept, among, shapesTouched, addDelta }) {
  const nodes = json.nodes || [], named = namesOfNodes(nodes), groups = new Map();
  for (const entry of baked.volume) {
    const { names, primitive, positions, normals } = entry;
    const matches = named.get(entry.node) || [];
    const index = entry.nodeIndex === undefined && matches.length === 1 ? matches[0] : entry.nodeIndex;
    const node = nodes[index], mesh = json.meshes?.[node?.mesh];
    if (!Number.isInteger(index) || !mesh) volumeError(`не удалось однозначно определить узел «${entry.node || ''}»`);
    if (!Number.isInteger(primitive) || !mesh.primitives[primitive]) volumeError(`узел ${index}, неизвестный примитив ${primitive}`);
    if (!Array.isArray(names) || !names.length || !names.every(n => typeof n === 'string' && n.trim()) ||
        new Set(names).size !== names.length || !Array.isArray(positions) || positions.length !== names.length ||
        (normals != null && (!Array.isArray(normals) || normals.length !== names.length))) {
      volumeError(`узел ${index}, неверный набор морфов`);
    }
    const weights = weightsOf(entry.weights, baked.times.length * names.length);
    if (!groups.has(index)) groups.set(index, { names, weights, primitives: new Map() });
    const group = groups.get(index);
    if (group.primitives.has(primitive) || !sameValues(names, group.names) || !sameValues(weights, group.weights)) {
      volumeError(`узел ${index}, у примитивов расходятся морфы или веса`);
    }
    group.primitives.set(primitive, entry);
  }

  const affected = new Map();
  for (const [index, group] of groups) {
    const node = nodes[index], mesh = json.meshes[node.mesh];
    if (nodes.some((other, i) => i !== index && other.mesh === node.mesh)) {
      volumeError(`сетка узла ${index} используется несколькими узлами`);
    }
    const pathWeights = ({ target }) => target.node === index && target.path === 'weights';
    const pointerWeights = ({ target }) => {
      const pointer = target.extensions?.KHR_animation_pointer?.pointer;
      return typeof pointer === 'string' && [`/nodes/${index}/weights`, `/meshes/${node.mesh}/weights`]
        .some(path => pointer === path || pointer.startsWith(path + '/'));
    };
    if (kept?.channels.some(pointerWeights)) {
      volumeError(`клип управляет весами узла ${index} через KHR_animation_pointer`);
    }
    if (among && json.animations?.some(a => a.channels.some(c => pathWeights(c) || pointerWeights(c)))) {
      volumeError(`сохранённый клип уже содержит веса для узла ${index}`);
    }

    const count = mesh.primitives[0].targets?.length || 0;
    if (mesh.primitives.some(p => (p.targets?.length || 0) !== count)) {
      volumeError(`у примитивов узла ${index} разное число исходных морфов`);
    }
    const oldNames = mesh.extras?.targetNames ?? Array.from({ length: count }, (_, i) => String(i));
    if (!Array.isArray(oldNames) || oldNames.length !== count || oldNames.some(n => typeof n !== 'string')) {
      volumeError(`узел ${index}, имена исходных морфов не совпадают с их числом`);
    }
    if (group.names.some(n => oldNames.includes(n))) volumeError(`узел ${index}, имена новых и исходных морфов совпадают`);
    const meshWeights = defaultWeights(mesh.weights, count);
    const nodeWeights = node.weights === undefined ? meshWeights : defaultWeights(node.weights, count);

    const channel = kept?.channels.find(pathWeights);
    let native = { defaults: nodeWeights };
    if (channel && !shapesTouched) {
      const sampler = kept.samplers[channel.sampler];
      const interpolation = sampler.interpolation ?? 'LINEAR';
      if (!['LINEAR', 'STEP', 'CUBICSPLINE'].includes(interpolation)) {
        volumeError(`узел ${index}, неизвестная интерполяция исходных весов ${interpolation}`);
      }
      const times = readScalars(json, bin, sampler.input);
      if (times[0] < 0 || times.some((t, i) => i > 0 && t <= times[i - 1])) {
        volumeError(`узел ${index}, неверные времена исходных весов`);
      }
      const rows = interpolation === 'CUBICSPLINE' ? 3 : 1;
      const values = weightsOf(readScalars(json, bin, sampler.output), times.length * count * rows);
      native = { times, values, interpolation };
    } else if (!kept || shapesTouched) {
      for (const shape of baked.shapes) {
        if (shape.nodeIndex === undefined) {
          if (typeof node.name !== 'string' || !node.name.trim() || shape.name !== node.name) continue;
          if (named.get(shape.name)?.length !== 1) volumeError(`неоднозначное имя узла родных морфов «${shape.name}»`);
        } else if (shape.nodeIndex !== index) {
          continue;
        }
        const weights = weightsOf(shape.weights, baked.times.length * count);
        if (native.values && !sameValues(native.values, weights)) volumeError(`узел ${index}, веса исходных морфов отличаются у примитивов`);
        native.values = weights;
      }
      if (count && !native.values && channel) volumeError(`узел ${index}, отсутствуют запечённые веса исходного клипа`);
    }
    affected.set(index, mergeWeights(baked.times, group, native, count));

    mesh.extras = { ...mesh.extras, targetNames: [...oldNames, ...group.names] };
    const zeros = Array(group.names.length).fill(0);
    mesh.weights = [...meshWeights, ...zeros];
    if (node.weights !== undefined) node.weights = [...nodeWeights, ...zeros];
    mesh.primitives.forEach((p, i) => {
      const entry = group.primitives.get(i);
      const vertices = json.accessors[p.attributes?.POSITION]?.count;
      if (!Number.isInteger(vertices) || vertices < 1) volumeError(`узел ${index}, примитив ${i} без вершин`);
      if (entry?.normals && json.accessors[p.attributes.NORMAL]?.count !== vertices) {
        volumeError(`узел ${index}, примитив ${i} без совместимых нормалей`);
      }
      const old = p.targets || [];
      const hasNormal = entry?.normals || old.some(target => target.NORMAL !== undefined);
      const hasColor = old.some(target => target.COLOR_0 !== undefined);
      const colorType = hasColor ? json.accessors[p.attributes.COLOR_0]?.type : null;
      if (hasColor && colorType !== 'VEC3' && colorType !== 'VEC4') {
        volumeError(`узел ${index}, примитив ${i} без совместимого цвета вершин`);
      }
      // Three.js uses a base attribute for missing deltas, even when the targets are relative.
      const fill = target => {
        target.POSITION ??= addDelta(null, vertices, true);
        if (hasNormal) target.NORMAL ??= addDelta(null, vertices, false);
        if (hasColor) target.COLOR_0 ??= addDelta(null, vertices, false, colorType);
        return target;
      };
      const targets = group.names.map((_, t) => {
        const target = { POSITION: addDelta(entry ? entry.positions[t] : null, vertices, true) };
        if (entry?.normals) target.NORMAL = addDelta(entry.normals[t], vertices, false);
        return fill(target);
      });
      p.targets = [...old.map(fill), ...targets];
    });
  }
  return affected;
}

/** A zero accessor has no view. Compact sparse views are used when they save bytes. */
export function volumeDeltaWriter(json, addView) {
  const zeroAccessors = new Map();
  return (data, count, position, type = 'VEC3') => {
    if (data !== null && (!(data instanceof Float32Array) || data.length !== count * 3)) {
      volumeError('число дельт не совпадает с числом вершин');
    }
    const accessor = { componentType: 5126, count, type };
    const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
    let changed = 0;
    if (data) {
      for (let offset = 0; offset < data.length; offset += 3) {
        let nonzero = false;
        for (let axis = 0; axis < 3; axis += 1) {
          const value = data[offset + axis];
          if (!Number.isFinite(value)) volumeError('дельты морфа содержат неопределённые значения');
          min[axis] = Math.min(min[axis], value);
          max[axis] = Math.max(max[axis], value);
          nonzero ||= value !== 0;
        }
        changed += Number(nonzero);
      }
    }
    if (position) {
      accessor.min = changed ? min : [0, 0, 0];
      accessor.max = changed ? max : [0, 0, 0];
    }
    const key = `${type}:${count}:${position}`;
    if (!changed && zeroAccessors.has(key)) return zeroAccessors.get(key);
    const Index = count <= 65536 ? Uint16Array : Uint32Array;
    if (changed && changed * (12 + Index.BYTES_PER_ELEMENT) + 32 < data.byteLength) {
      const indices = new Index(changed), values = new Float32Array(3 * changed);
      for (let vertex = 0, next = 0; vertex < count; vertex += 1) {
        const offset = vertex * 3;
        if (data[offset] || data[offset + 1] || data[offset + 2]) {
          indices[next] = vertex;
          values.set(data.subarray(offset, offset + 3), next * 3);
          next += 1;
        }
      }
      accessor.sparse = {
        count: changed,
        indices: { bufferView: addView(indices), componentType: Index === Uint16Array ? 5123 : 5125 },
        values: { bufferView: addView(values) },
      };
    } else if (changed) {
      accessor.bufferView = addView(data);
    }
    const index = json.accessors.push(accessor) - 1;
    if (!changed) zeroAccessors.set(key, index);
    return index;
  };
}
