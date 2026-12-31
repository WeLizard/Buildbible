// An FBX file says which axis looks up and how long its unit is. The loader does not read the first and nobody used the
// second: a file with Z up opened lying on its back, and one in centimetres a hundred times too large.
import test from 'node:test';
import assert from 'node:assert/strict';

class NoPicture extends EventTarget { style = {}; }
globalThis.document ??= { createElementNS: () => new NoPicture() };
globalThis.self ??= globalThis; globalThis.window ??= globalThis;
globalThis.ProgressEvent ??= class { constructor(type, more) { Object.assign(this, { type }, more); } };
const { THREE, loadModel } = await import('../src/buildbible/web/viewer3d.js');
const { readAxes, upright } = await import('../src/buildbible/web/fbx-rest.js');

const P = (name, value, kind = 'int') => `\t\tP: "${name}", "${kind}", "", "",${value}`;
const settings = said => `GlobalSettings:  {\n\tVersion: 1000\n\tProperties70:  {\n${Object.entries(said).map(([k, v]) => P(k, v, k === 'UnitScaleFactor' ? 'double' : 'int')).join('\n')}\n\t}\n}\n`;
const bone = (id, name, x, y, z) => `\tModel: ${id}, "Model::${name}", "LimbNode" {\n\t\tVersion: 232\n\t\tProperties70:  {\n\t\t\tP: "Lcl Translation", "Lcl Translation", "", "A",${x},${y},${z}\n\t\t}\n\t}`;
const text = (said, head) => `; FBX 7.4.0 project file\nFBXHeaderExtension:  {\n\tFBXVersion: 7400\n}\n${settings(said)}Objects:  {\n${bone(10, 'Hips', 0, 0, 0)}\n${bone(11, 'Head', ...head)}\n}\nConnections:  {\n\tC: "OO",10,0\n\tC: "OO",11,10\n}\n`;
const Z_UP = { UpAxis: 2, UpAxisSign: 1, FrontAxis: 1, FrontAxisSign: -1, CoordAxis: 0, CoordAxisSign: 1 }, Y_UP = { UpAxis: 1, UpAxisSign: 1, FrontAxis: 2, FrontAxisSign: 1, CoordAxis: 0, CoordAxisSign: 1 };
const headOf = async file => {
  const { root } = await loadModel(`data:application/octet-stream;base64,${Buffer.from(file).toString('base64')}`, '.fbx', () => 'data:,');
  root.updateMatrixWorld(true);
  return { root, at: root.getObjectByName('Head').getWorldPosition(new THREE.Vector3()).toArray().map(v => Math.round(v * 1e6) / 1e6 + 0) };
};

test('a figure made with Z up and in centimetres stands, faces the viewer and is as tall as a person', async () => {
  // the head is 160 up, 5 ahead (the front of this file looks along -Y) and 3 to the side
  const { root, at } = await headOf(text({ ...Z_UP, UnitScaleFactor: 1 }, [3, -5, 160]));
  assert.deepEqual(at, [0.03, 1.6, 0.05]);
  assert.deepEqual([root.position.toArray(), root.scale.toArray()], [[0, 0, 0], [1, 1, 1]]);  // the window may move the root as it likes
});

test('a file in metres with Y up is left as it is, and so is one that says nothing', async () => {
  for (const said of [{ ...Y_UP, UnitScaleFactor: 100 }, {}]) {
    const { root, at } = await headOf(text(said, [0.03, 1.6, 0.05]));
    assert.deepEqual(at, [0.03, 1.6, 0.05]);
    assert.notEqual(root.name, 'file');
  }
});

/** The same settings as the binary kind of the file keeps them. */
function packed(said) {
  const join = list => { const out = new Uint8Array(list.reduce((s, a) => s + a.length, 0)); let at = 0; for (const a of list) { out.set(a, at); at += a.length; } return out; };
  const u32 = v => new Uint8Array(new Uint32Array([v]).buffer), ascii = s => new TextEncoder().encode(s);
  const word = s => join([ascii('S'), u32(s.length), ascii(s)]), whole = v => join([ascii('I'), new Uint8Array(new Int32Array([v]).buffer)]), real = v => join([ascii('D'), new Uint8Array(new Float64Array([v]).buffer)]);
  const record = (at, name, props, kids) => {
    const body = join(props), start = at + 13 + name.length + body.length, inner = [];
    let to = start;
    for (const k of kids) { const r = k(to); inner.push(r); to += r.length; }
    if (kids.length) { inner.push(new Uint8Array(13)); to += 13; }
    return join([u32(to), u32(props.length), u32(body.length), new Uint8Array([name.length]), ascii(name), body, ...inner]);
  };
  const list = Object.entries(said).map(([k, v]) => at => record(at, 'P', [word(k), word(k === 'UnitScaleFactor' ? 'double' : 'int'), word('Number'), word(''), k === 'UnitScaleFactor' ? real(v) : whole(v)], []));
  const head = join([ascii('Kaydara FBX Binary  '), new Uint8Array([0, 0x1a, 0]), u32(7400)]);
  return join([head, record(head.length, 'GlobalSettings', [], [at => record(at, 'Properties70', [], list)]), new Uint8Array(13)]).buffer;
}

test('both kinds of the file say the same', () => {
  const said = { ...Z_UP, UnitScaleFactor: 2.54 }, want = { up: [2, 1], front: [1, -1], metres: 0.0254 };
  assert.deepEqual(readAxes(packed(said)), want);
  assert.deepEqual(readAxes(new TextEncoder().encode(text(said, [0, 0, 1])).buffer), want);
});

test('whatever the axes are, the figure is turned and never mirrored', () => {
  for (const up of [0, 1, 2]) for (const front of [0, 1, 2]) for (const a of [1, -1]) for (const b of [1, -1]) {
    const m = upright({ up: [up, a], front: [front, b], metres: 1 });
    if (up === front) { assert.equal(m, null); continue; }  // such a file contradicts itself
    const turn = new THREE.Matrix4().fromArray(m || new THREE.Matrix4().toArray()), of = (axis, sign) => new THREE.Vector3().setComponent(axis, sign).applyMatrix4(turn).toArray().map(v => Math.round(v) + 0);
    assert.equal(Math.round(turn.determinant()), 1);
    assert.deepEqual([of(up, a), of(front, b)], [[0, 1, 0], [0, 0, 1]]);
  }
});
