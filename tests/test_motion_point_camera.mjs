import test from 'node:test';
import assert from 'node:assert/strict';
import { projectPoint, videoCamera } from '../src/buildbible/extensions/motion_studio/ui/bench/point-camera.mjs';

function near(actual, expected, message = '') {
  assert.ok(Math.abs(actual - expected) < 1e-10, `${message}: ${actual} != ${expected}`);
}

test('changing scale and yaw keeps the pelvis attached to its selected video point', () => {
  const pelvis = { x: 0.31, y: 1.07, z: -0.42 };
  const target = { x: 0.63, y: 0.72 };
  for (const [scale, yaw, aspect] of [[0.25, 0, 16 / 9], [0.8, 90, 9 / 16], [1.4, -137, 1]]) {
    const camera = videoCamera(pelvis, { ...target, scale, yaw, aspect });
    const projected = projectPoint(camera, pelvis);
    near(projected.x, target.x, `pelvis X at scale ${scale}, yaw ${yaw}`);
    near(projected.y, target.y, `pelvis Y at scale ${scale}, yaw ${yaw}`);
  }
});

test('projected bone length in pixels respects each source aspect ratio', () => {
  const formats = [[1920, 1080], [1080, 1920], [1080, 1080]];
  const scale = 0.42;
  const bone = { x: 0.3, y: 0.4, z: 0 };
  const worldLength = Math.hypot(bone.x, bone.y, bone.z);

  for (const [width, height] of formats) {
    const camera = { right: [1, 0, 0], up: [0, 1, 0], cx: 0, cy: 0, scale, aspect: width / height };
    const projected = projectPoint(camera, bone);
    const pixelLength = Math.hypot(projected.x * width, projected.y * height);
    near(pixelLength, worldLength * scale * height, `${width}x${height}`);
  }
});

test('positive world Y projects upward in the video', () => {
  const camera = { right: [1, 0, 0], up: [0, 1, 0], cx: 0.5, cy: 0.5, scale: 0.4, aspect: 16 / 9 };
  const origin = projectPoint(camera, { x: 0, y: 0, z: 0 });
  const raised = projectPoint(camera, { x: 0, y: 1, z: 0 });
  near(raised.y, origin.y - camera.scale);
  assert.ok(raised.y < origin.y);
});

test('a 90 degree yaw makes world Z point left and world X depth-only', () => {
  const origin = { x: 0.2, y: 0.8, z: -0.3 };
  const camera = videoCamera(origin, { x: 0.55, y: 0.64, yaw: 90, scale: 0.6, aspect: 16 / 9 });
  const pelvis = projectPoint(camera, origin);
  const xStep = projectPoint(camera, { x: origin.x + 1, y: origin.y, z: origin.z });
  const zStep = projectPoint(camera, { x: origin.x, y: origin.y, z: origin.z + 1 });
  near(xStep.x, pelvis.x, 'world X is perpendicular to the image plane at 90 degrees');
  near(zStep.x, pelvis.x - camera.scale / camera.aspect, 'positive world Z points left at 90 degrees');
  near(zStep.y, pelvis.y);
});