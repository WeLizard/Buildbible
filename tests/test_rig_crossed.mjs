// A shoe that goes with the leg of the other side is told by its weights: it is whole, so no pose tears it (V-143).
import assert from 'node:assert/strict';
import test from 'node:test';
import * as T from '../src/buildbible/web/vendor/three/three.module.js';
import { crossed } from '../src/buildbible/extensions/motion_studio/poses_cli.mjs';
import { Deform } from '../src/buildbible/extensions/motion_studio/ui/bench/deform.mjs';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';

/** Two legs, two arms and a trunk, a ball of skin round every joint; ``held`` tells which bone holds the ball of a joint. */
function figure(held = {}, feet = 0.12) {
  const root = new T.Group(), bones = [], add = (name, p, parent) => { const b = new T.Bone(); b.name = name; b.position.set(...p); parent.add(b); bones.push(b); return b; };
  const hips = add('Hips', [0, 1, 0], root), spine = add('Spine', [0, .35, 0], hips), neck = add('Neck', [0, .2, 0], spine);
  add('Head', [0, .1, 0], neck);
  for (const [side, x] of [['Left', 1], ['Right', -1]]) {
    const thigh = add(`${side}UpLeg`, [feet * x, 0, 0], hips), calf = add(`${side}Leg`, [0, -.45, .03], thigh);
    add(`${side}Foot`, [0, -.45, -.03], calf);
    const arm = add(`${side}Arm`, [.2 * x, .15, 0], spine), low = add(`${side}ForeArm`, [.25 * x, 0, -.02], arm);
    add(`${side}Hand`, [.25 * x, 0, .02], low);
  }
  root.updateMatrixWorld(true);
  const at = [], skin = [], weight = [], index = [], v = new T.Vector3();
  bones.forEach((b, i) => {
    const ball = new T.SphereGeometry(.1, 8, 6), p = ball.attributes.position, first = at.length / 3, by = held[b.name] ? bones.findIndex(o => o.name === held[b.name]) : i;
    b.getWorldPosition(v);
    for (let k = 0; k < p.count; k += 1) { at.push(p.getX(k) + v.x, p.getY(k) + v.y, p.getZ(k) + v.z); skin.push(by, 0, 0, 0); weight.push(1, 0, 0, 0); }
    for (const k of ball.index.array) index.push(first + k);
  });
  const g = new T.BufferGeometry();
  g.setAttribute('position', new T.Float32BufferAttribute(at, 3));
  g.setAttribute('skinIndex', new T.Uint16BufferAttribute(skin, 4));
  g.setAttribute('skinWeight', new T.Float32BufferAttribute(weight, 4));
  g.setIndex(index);
  const mesh = new T.SkinnedMesh(g, new T.MeshBasicMaterial());
  root.add(mesh);
  mesh.bind(new T.Skeleton(bones));
  const perf = new Performer(T, root);
  return crossed(perf, new Deform(T, perf));
}

test('limbs that hold their own skin are clean, even when the feet stand close', () => {
  assert.deepEqual(figure(), []);
  assert.deepEqual(figure({}, .07), []);
});

test('a foot or a hand held by the other side is told with its side', () => {
  assert.match(figure({ LeftFoot: 'RightFoot' }).join(), /^Правая нога тянет за собой кожу левой: точек \d+$/);
  assert.match(figure({ RightHand: 'LeftHand' }).join(), /^Левая рука тянет за собой кожу правой: точек \d+$/);
});
