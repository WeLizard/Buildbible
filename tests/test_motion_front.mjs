// «From the front» on the sheets of a movement: the side the figure looks at in it, not the one its model rests to.
import test from 'node:test';
import assert from 'node:assert/strict';
import { T, figure } from './motion_man.mjs';

const perf = await figure(), { hips } = perf.rig, UP = new T.Vector3(0, 1, 0), LEFT = UP.clone().cross(perf.front), times = [0, 1, 2, 3];
/** Puts the hips as `way(t)` says: [yaw, pitch] in degrees from the rest; + pitch lays him face down. */
const posed = way => t => {
  const [yaw, pitch] = way(t).map(v => v / 180 * Math.PI), turn = new T.Quaternion().setFromAxisAngle(UP, yaw).multiply(new T.Quaternion().setFromAxisAngle(LEFT, pitch));
  const bone = perf.bones[hips], above = bone.parent.getWorldQuaternion(new T.Quaternion());
  bone.quaternion.copy(above.invert().multiply(turn).multiply(perf.restTurn[hips]));
  bone.updateMatrixWorld(true);
};
const yawOf = way => Math.round(Math.atan2(perf.front.clone().cross(perf.frontIn(posed(way), times)).y, perf.front.dot(perf.frontIn(posed(way), times))) / Math.PI * 180);

test('a figure that looks where its model does is seen from there, and so is one that stands a little turned', () => {
  assert.equal(yawOf(() => [0, 0]), 0);
  assert.equal(yawOf(() => [18, 10]), 0);
});
test('a movement made with his back to where the model looks is seen from his face', () => {
  assert.equal(Math.abs(yawOf(() => [180, 0])), 180);
  assert.equal(Math.abs(yawOf(() => [-170, 5])), 180);
  assert.equal(yawOf(() => [45, 0]), 45);
});
test('he turns on his way: the side is that of the beginning', () => assert.equal(yawOf(t => [t * 60, 0]), 0));
test('he gets up from the floor: the side is told by how he stands, not by how he lies', () => {
  assert.equal(yawOf(t => [90, [85, 60, 40, 5][t]]), 90);
  assert.equal(yawOf(t => [90, [5, 40, 60, 85][t]]), 90);
});
