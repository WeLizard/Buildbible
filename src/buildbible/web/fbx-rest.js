// What FBXLoader leaves in an FBX file: the rest pose of a bare skeleton, the axis that looks up and the length of one
// unit. The loader builds the figure the way it stands on the first frame and uses the file's BindPose only for skinned
// meshes, so a captured movement loses the pose its turns are counted from. It does not read the axes at all: a file made
// with Z up opens lying on its back, and one made in centimetres opens a hundred times too large.

const MAGIC = 'Kaydara FBX Binary';

/** A binary FBX → a walk over its records and the readers of their values, or null when the file is text. */
function binary(buffer) {
  const bytes = new Uint8Array(buffer);
  if (String.fromCharCode(...bytes.subarray(0, MAGIC.length)) !== MAGIC) return null;
  const view = new DataView(buffer), wide = view.getUint32(23, true) >= 7500;
  const size = at => (wide ? view.getUint32(at, true) + view.getUint32(at + 4, true) * 2 ** 32 : view.getUint32(at, true));
  const word = wide ? 8 : 4, head = word * 3 + 1;
  function* records(from, to) {
    for (let at = from; at + head <= to;) {
      const end = size(at);
      if (!end || end > to) return;
      const name = String.fromCharCode(...bytes.subarray(at + head, at + head + bytes[at + word * 3]));
      const props = at + head + bytes[at + word * 3];
      yield { name, props, body: props + size(at + word * 2), end };
      at = end;
    }
  }
  return { bytes, view, records };
}

/** Which axis of the file looks up, which one looks at the viewer, and how many metres one unit is:
 *  `{ up: [axis, sign], front: [axis, sign], metres }`, null for what the file does not say. */
export function readAxes(buffer) {
  const said = new Map(), file = binary(buffer), WANTED = ['UpAxis', 'UpAxisSign', 'FrontAxis', 'FrontAxisSign', 'UnitScaleFactor'];
  if (file) {
    const { bytes, view, records } = file;
    const word = at => String.fromCharCode(...bytes.subarray(at + 5, at + 5 + view.getUint32(at + 1, true)));
    for (const top of records(27, bytes.length)) {
      if (top.name !== 'GlobalSettings') continue;
      for (const list of records(top.body, top.end)) for (const p of list.name === 'Properties70' ? records(list.body, list.end) : []) {
        const name = p.name === 'P' && bytes[p.props] === 0x53 ? word(p.props) : '';
        if (!WANTED.includes(name)) continue;
        let at = p.props;
        while (at < p.body && bytes[at] === 0x53) at += 5 + view.getUint32(at + 1, true);  // its name, kind and flags stand before the value
        if (at < p.body && bytes[at] === 0x49) said.set(name, view.getInt32(at + 1, true));
        if (at < p.body && bytes[at] === 0x44) said.set(name, view.getFloat64(at + 1, true));
      }
      break;
    }
  } else {
    const text = new TextDecoder().decode(buffer), from = text.indexOf('GlobalSettings:'), to = text.indexOf('\nObjects:', from);
    if (from >= 0) for (const [, name, value] of text.slice(from, to < 0 ? undefined : to).matchAll(/P:\s*"(\w+)"(?:\s*,\s*"[^"]*"){3}\s*,\s*(-?[\d.eE+-]+)/g)) if (WANTED.includes(name)) said.set(name, Number(value));
  }
  const axis = name => ([0, 1, 2].includes(said.get(name)) ? [said.get(name), said.get(`${name}Sign`) === -1 ? -1 : 1] : null);
  const unit = said.get('UnitScaleFactor');
  return { up: axis('UpAxis'), front: axis('FrontAxis'), metres: unit > 0 && Number.isFinite(unit) ? unit / 100 : null };
}

/** The axes of a file → the turn and the size that bring it to metres with Y up and Z towards the viewer: 16 numbers column by
 *  column, null when it stands that way already. Never a mirror: the third axis follows from the two. */
export function upright({ up, front, metres }) {
  const row = a => [0, 1, 2].map(i => (a && i === a[0] ? a[1] : 0)), known = up && front && up[0] !== front[0], k = metres ?? 1;
  const y = known ? row(up) : [0, 1, 0], z = known ? row(front) : [0, 0, 1];
  const x = [y[1] * z[2] - y[2] * z[1], y[2] * z[0] - y[0] * z[2], y[0] * z[1] - y[1] * z[0]];
  const m = [0, 1, 2].flatMap(c => [x[c] * k, y[c] * k, z[c] * k, 0]).concat(0, 0, 0, 1);
  return m.every((v, i) => Math.abs(v - (i % 5 ? 0 : 1)) < 1e-9) ? null : m;
}

/** ArrayBuffer of a binary FBX (`unzip` opens its packed arrays, viewer3d.js gives it) → Map(model id → 16 numbers, column by column), empty when there is no rest pose. */
export function readBindPose(buffer, unzip) {
  const out = new Map(), file = binary(buffer);
  if (!file) return out;
  const { bytes, view, records } = file;
  const long = at => view.getUint32(at, true) + view.getInt32(at + 4, true) * 2 ** 32;
  const numbers = at => {
    if (String.fromCharCode(bytes[at]) !== 'd') return null;
    const n = view.getUint32(at + 1, true), packed = view.getUint32(at + 5, true), length = view.getUint32(at + 9, true);
    const raw = bytes.slice(at + 13, at + 13 + (packed ? length : n * 8));
    const plain = packed ? unzip(raw) : raw, data = new DataView(plain.buffer, plain.byteOffset, plain.byteLength);
    return Array.from({ length: n }, (_, i) => data.getFloat64(i * 8, true));
  };

  for (const top of records(27, bytes.length)) {
    if (top.name !== 'Objects') continue;
    for (const pose of records(top.body, top.end)) {
      if (pose.name !== 'Pose') continue;
      for (const node of records(pose.body, pose.end)) {
        if (node.name !== 'PoseNode') continue;
        let id = null, matrix = null;
        for (const field of records(node.body, node.end)) {
          if (field.name === 'Node' && bytes[field.props] === 0x4c) id = long(field.props + 1);
          if (field.name === 'Matrix') matrix = numbers(field.props);
        }
        if (id !== null && matrix?.length === 16) out.set(id, matrix);
      }
    }
  }
  return out;
}
