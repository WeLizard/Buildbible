import assert from 'node:assert/strict';
import test from 'node:test';
import * as T from '../src/buildbible/web/vendor/three/three.module.js';
import { heightOnRay, projectPoint } from '../src/buildbible/extensions/motion_studio/ui/bench/rig-gizmos.mjs';

const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-8, `${a} differs from ${b}`);

test('the pelvis arrow ignores horizontal drags and recovers vertical distance in scene units', () => {
  const axis = new T.Vector3(1, .9, -.25), from = new T.Vector3(-3, 0, 4);
  const direction = new T.Vector3(.9, -.3, -.4).normalize();
  // The added offset is perpendicular to both the vertical axis and the ray.
  const across = new T.Vector3(0, 1, 0).cross(direction).normalize();
  for (const drift of [-.4, 0, .4]) {
    const point = axis.clone().setY(1.43).addScaledVector(across, drift);
    const ray = new T.Ray(point.clone().addScaledVector(direction, -4), direction);
    near(heightOnRay(ray, axis), .53);
  }
  assert.equal(heightOnRay(new T.Ray(from, new T.Vector3(0, -1, 0)), axis), null);
});

test('projections share the viewport coordinates and exclude points behind the camera', () => {
  const camera = new T.OrthographicCamera(-2, 2, 1, -1, .1, 10);
  camera.position.z = 2;
  camera.updateMatrixWorld();
  assert.deepEqual(projectPoint(new T.Vector3(), camera, 800, 400), { x: 400, y: 200 });
  assert.deepEqual(projectPoint(new T.Vector3(1, .5, 0), camera, 800, 400), { x: 600, y: 100 });
  assert.deepEqual(projectPoint(new T.Vector3(1, .5, 0), camera, 400, 200), { x: 300, y: 50 });
  assert.equal(projectPoint(new T.Vector3(0, 0, 3), camera, 800, 400), null);
});
