import test from 'node:test';
import assert from 'node:assert/strict';
import { makeSection } from '../src/buildbible/extensions/motion_studio/ui/bench/psd-volume.mjs';

const segments = 24;
const radius = 0.05;
const halfWidth = 0.099;

function tube({ offset = 0, open = false, rings = [-0.2, 0, 0.2], seamShift = -0.4e-6 } = {}) {
  const pos = [], faces = [];
  for (const z of rings) {
    for (let i = 0; i <= segments; i++) {
      const angle = 2 * Math.PI * (i % segments) / segments;
      pos.push(offset + radius * Math.cos(angle) + (i === segments ? seamShift : 0), radius * Math.sin(angle), z);
    }
  }
  for (let row = 0; row + 1 < rings.length; row++) {
    for (let i = 0; i < segments - (open ? 1 : 0); i++) {
      const a = row * (segments + 1) + i, b = a + 1;
      const c = a + segments + 1, d = c + 1;
      faces.push(a, b, d, a, d, c);
    }
  }
  return { pos, faces };
}

function section({ pos, faces }, center = [0, 0, 0], axis = [0, 0, 1]) {
  return makeSection(Float32Array.from(pos), Uint32Array.from(faces), center, axis, halfWidth, radius);
}

const area = segments * radius ** 2 * Math.sin(2 * Math.PI / segments) / 2;
const expected = area * 2 * halfWidth;

function close(actual, reference, relativeTolerance = 2e-6) {
  assert.ok(Math.abs(actual - reference) <= Math.abs(reference) * relativeTolerance, `${actual} ≈ ${reference}`);
}

test('closes both cut planes of a seam-split cylinder and exposes every source index', () => {
  const mesh = tube({ rings: [-0.25, 0.25] });
  const result = section(mesh);
  assert.ok(result);
  close(result.rest, expected);
  close(result.volume(Float32Array.from(mesh.pos)), expected);
  assert.deepEqual(result.ids, Array.from({ length: mesh.pos.length / 3 }, (_, i) => i));
});

test('separates nearby limbs that are connected outside the cut', () => {
  const leg = tube();
  const other = tube({ offset: 0.135 });
  const firstCount = leg.pos.length / 3;
  const mesh = { pos: [...leg.pos, ...other.pos], faces: [...leg.faces, ...other.faces.map(i => i + firstCount)] };
  const top = 2 * (segments + 1), otherTop = firstCount + top;
  mesh.faces.push(top, top + 1, otherTop, top + 1, otherTop + 1, otherTop);
  const result = section(mesh);
  assert.ok(result);
  close(result.rest, expected);
  assert.deepEqual(result.ids, Array.from({ length: firstCount }, (_, i) => i));

  const pose = Float32Array.from(mesh.pos);
  for (let i = leg.pos.length; i < pose.length; i++) pose[i] *= 3;
  close(result.volume(pose), expected);
});

test('tracks a bent section and fixed material bounds through translation and scale', () => {
  const mesh = tube();
  const result = section(mesh);
  assert.ok(result);
  const pose = Float32Array.from(mesh.pos);
  for (let i = 0; i < pose.length; i += 3) {
    // Piecewise shear across the middle ring bends the centerline and preserves volume.
    const z = pose[i + 2];
    pose[i] += 0.9 * Math.max(z, 0);
  }
  close(result.volume(pose), expected);
  const scale = 1.7;
  for (let i = 0; i < pose.length; i++) pose[i] = scale * pose[i] + [4, -3, 5][i % 3];
  close(result.volume(pose), expected * scale ** 3);
});

test('uses the supplied axis and handles reversed winding and vertices on a cut', () => {
  // 0.125 and 0.25 are exactly representable in Float32.
  const mesh = tube({ rings: [-0.25, -0.125, 0.125, 0.25] });
  for (let i = 0; i < mesh.pos.length; i += 3) {
    [mesh.pos[i], mesh.pos[i + 2]] = [mesh.pos[i + 2], mesh.pos[i]];
  }
  const result = makeSection(Float32Array.from(mesh.pos), Uint32Array.from(mesh.faces),
    [0, 0, 0], [1, 0, 0], 0.125, radius);
  assert.ok(result);
  close(result.rest, area * 0.25);
  assert.equal(result.ids.length, 2 * (segments + 1));
});

test('rejects a lateral hole, a non-manifold edge, and a mesh outside the search radius', () => {
  assert.equal(section(tube({ open: true })), null);
  const mesh = tube();
  mesh.faces.push(...mesh.faces.slice(0, 3));
  assert.equal(section(mesh), null);
  assert.equal(section(tube({ offset: 1 })), null);
});
