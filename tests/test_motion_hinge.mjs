// The axis an elbow and a knee bend round when the end of the limb is brought to a place: that of the rig, wherever the limb has been turned.
import test from 'node:test';
import assert from 'node:assert/strict';
import { figure, T } from './motion_man.mjs';
import { hingeOf } from '../src/buildbible/extensions/motion_studio/ui/bench/anatomy.mjs';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';

const DEG = 180 / Math.PI, V = (...v) => new T.Vector3(...v), about = (axis, degrees) => new T.Quaternion().setFromAxisAngle(axis.clone().normalize(), degrees / DEG), AIM = [[0.3, 0.2, 0.25], [0.42, -0.1, 0.1], [0.15, 0.3, 0.2], [0.5, 0.05, 0.2]];
/** The axis of his left elbow, in the scene: it leans along the arm by six degrees, as of a rig made by hand. */
const ELBOW = V(Math.sin(6 / DEG), -Math.cos(6 / DEG) * Math.cos(0.7), Math.cos(6 / DEG) * Math.sin(0.7)), KNEE = V(1, 0, 0), RIGHT = V(ELBOW.x, -ELBOW.y, -ELBOW.z);

/** A man of bones alone, his arms aside and bent a little at rest, each arm with two bones along it that share out its twist (`shares`). `told` — the file of his rig tells the axes. */
function built({ shares = true, told = true } = {}) {
  const root = new T.Group(), make = (name, parent, ...at) => { const b = new T.Bone(); b.name = name; b.position.set(...at); parent.add(b); return b; };
  const hips = make('Hips', root, 0, 1, 0), spine = make('Spine', hips, 0, 0.2, 0);
  for (const [side, k] of [['Left', 1], ['Right', -1]]) {
    make(`${side}ToeBase`, make(`${side}Foot`, make(`${side}Leg`, make(`${side}UpLeg`, hips, k * 0.1, 0, 0), 0, -0.45, 0.01), 0, -0.45, -0.02), 0, -0.08, 0.15);
    const arm = make(`${side}Arm`, spine, k * 0.2, 0.2, 0), fore = V(0.3, 0, 0).applyQuaternion(about(ELBOW, 8));
    if (shares) { make(`${side}ArmTwist1`, arm, k * 0.1, 0, 0); make(`${side}ArmTwist2`, arm, k * 0.2, 0, 0); }
    make(`${side}Hand`, make(`${side}ForeArm`, arm, k * 0.3, 0, 0), k * fore.x, fore.y, fore.z);
  }
  root.updateMatrixWorld(true);
  const perf = new Performer(T, root), file = v => [v.x, -v.z, v.y];
  if (told) perf.setJoints({ reference: { title: 'Мастерская', hinges: { leftLowerArm: file(ELBOW), rightLowerArm: file(RIGHT), leftLowerLeg: file(KNEE) } } });
  const at = i => perf.bones[i].getWorldPosition(V()), bone = name => perf.names.indexOf(name);
  /** The bones turned in the scene, from rest; those that hang on them go along. */
  const pose = turns => {
    perf.bones.forEach((b, i) => b.quaternion.copy(perf.rest[i].q)); root.updateMatrixWorld(true);
    for (const [name, q] of Object.entries(turns)) { const b = perf.bones[bone(name)]; b.quaternion.copy(b.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(q)); b.updateMatrixWorld(true); }
  };
  /** What the lower bone has been turned by since `was`, seen from the upper one. */
  const joint = l => perf.turnOf(l.upper).invert().multiply(perf.turnOf(l.lower));
  return { perf, at, pose, joint, ...perf.rig.limbs };
}
/** How much of a turn goes past an axis, degrees. */
const past = (q, axis) => { const v = V(q.x, q.y, q.z); return 2 * Math.asin(Math.min(1, v.addScaledVector(axis, -v.dot(axis)).length())) * DEG; };
const near = (a, b, by, what) => assert.ok(a.angleTo(b) * DEG < by, `${what}: ${(a.angleTo(b) * DEG).toFixed(2)}°`);

test('from rest a joint bends round the axis its rig tells, not round the slight bend the limb rests with', () => {
  const { perf, at, pose, joint, armL, armR, legL } = built();
  for (const [limb, axis, aims] of [[armL, ELBOW, AIM], [armR, RIGHT, AIM.map(([x, y, z]) => [-x, y, z])], [legL, KNEE, [[0.1, -0.5, 0.3], [0.05, -0.8, -0.1], [0, -0.4, 0]]]]) for (const aim of aims) {
    pose({});
    const was = joint(limb), goal = at(limb.upper).add(V(...aim));
    assert.ok(perf.solveLimb(limb, goal) < 1e-3, `it comes to ${aim}`);
    const by = joint(limb).multiply(was.invert());
    assert.ok(past(by, axis) < 0.05, `${past(by, axis).toFixed(2)}° past the axis on the way to ${aim}`);
    assert.ok(by.x * axis.x + by.y * axis.y + by.z * axis.z > 0 === by.w > 0, 'it bends the way the joint goes');
  }
});

test('an arm that shares its twist out is bent round the axis that has gone with the twist', () => {
  const { perf, at, pose, joint, armL } = built();
  for (const twist of [-65, 30, 70]) for (const bend of [12, 60]) for (const aim of AIM) {
    const go = about(V(1, 0, 0), twist), real = ELBOW.clone().applyQuaternion(go), aloft = about(V(0.3, 1, 0.2), 25), put = q => aloft.clone().multiply(q);
    pose({ LeftArm: aloft, LeftArmTwist1: put(about(V(1, 0, 0), twist / 2)), LeftArmTwist2: put(go), LeftForeArm: put(go.clone().multiply(about(ELBOW, bend))) });
    near(hingeOf(T, perf, armL), real.clone().applyQuaternion(aloft), 0.1, `the axis with a twist of ${twist}°`);
    const was = joint(armL);
    assert.ok(perf.solveLimb(armL, at(armL.upper).add(V(...aim).applyQuaternion(aloft))) < 1e-3);
    const by = past(joint(armL).multiply(was.invert()), real);
    assert.ok(by < 0.1, `a twist of ${twist}°, bent by ${bend}°: ${by.toFixed(2)}° past the axis`);
  }
});

test('an axis that is known only roughly still goes with the twist, however far the elbow is bent', () => {
  const { perf, pose, armL } = built(), rough = ELBOW.clone().applyQuaternion(about(V(1, 0, 0), 30)), aloft = about(V(0.3, 1, 0.2), 25), put = q => aloft.clone().multiply(q);
  perf.setJoints({ reference: { title: 'Мастерская', hinges: { leftLowerArm: [rough.x, -rough.z, rough.y] } } });
  for (const twist of [-65, 70]) for (const bend of [5, 60, 110]) {
    const go = about(V(1, 0, 0), twist);
    pose({ LeftArm: aloft, LeftArmTwist1: put(about(V(1, 0, 0), twist / 2)), LeftArmTwist2: put(go), LeftForeArm: put(go.clone().multiply(about(ELBOW, bend))) });
    near(hingeOf(T, perf, armL), rough.clone().applyQuaternion(go).applyQuaternion(aloft), 10, `the axis with a twist of ${twist}°, bent by ${bend}°`);
  }
});

test('a forearm that holds the turn of its palm does not take the axis of the elbow along', () => {
  for (const shares of [true, false]) {
    const { perf, at, pose, joint, armL } = built({ shares }), fore = perf.restWorld[armL.end].clone().sub(perf.restWorld[armL.lower]).normalize();
    for (const palm of [-80, 45, 90]) for (const bend of [20, 50, 81, 82, 83, 90, 120]) {
      pose({ LeftForeArm: about(ELBOW, bend).multiply(about(fore, palm)) });
      near(hingeOf(T, perf, armL), ELBOW, 0.1, `the palm turned by ${palm}°, bent by ${bend}°, the twist ${shares ? '' : 'not '}shared out`);
      const was = joint(armL);
      assert.ok(perf.solveLimb(armL, at(armL.upper).add(V(0.3, 0.1, 0.3))) < 1e-3);
      assert.ok(past(joint(armL).multiply(was.invert()), ELBOW) < 0.1);
    }
  }
});

test('the axis goes from the one bone to the other without a jump', () => {
  const { perf, pose, armL } = built(), fore = perf.restWorld[armL.end].clone().sub(perf.restWorld[armL.lower]).normalize();
  let was = null;
  for (let palm = -40; palm <= 40; palm += 0.5) {
    pose({ LeftForeArm: about(ELBOW, 20).multiply(about(fore, palm)) });
    const now = hingeOf(T, perf, armL);
    if (was) near(now, was, 2, `at ${palm}°`);
    was = now;
  }
});

test('where the pieces have the roll, the palm turns without taking the elbow along', () => {
  const { perf, at, pose, armL } = built(), fore = perf.restWorld[armL.end].clone().sub(perf.restWorld[armL.lower]).normalize(), go = about(V(1, 0, 0), 60), real = ELBOW.clone().applyQuaternion(go);
  for (const bend of [3, 50]) {
    let was = null;
    for (let palm = -90; palm <= 90; palm += 1) {
      pose({ LeftArmTwist1: about(V(1, 0, 0), 30), LeftArmTwist2: go, LeftForeArm: go.clone().multiply(about(ELBOW, bend)).multiply(about(fore, palm)) });
      near(hingeOf(T, perf, armL), real, 9, `the palm at ${palm}°, the elbow bent by ${bend}°`);
      perf.solveLimb(armL, at(armL.end).lerp(at(armL.upper), 0.25));
      const now = at(armL.lower);
      assert.ok(!was || now.distanceTo(was) < 0.008, `at ${palm}° the elbow goes ${(1000 * now.distanceTo(was || now)).toFixed(1)} mm`);
      was = now;
    }
  }
});

test('a knee that is bent a little the wrong way does not leap aside, to whichever side it leans', async () => {
  for (const who of ['woman', 'man']) for (const id of ['legL', 'legR']) for (const aside of [-4, -2, -1, 0, 1, 2, 4]) {
    const { root } = await figure({ who }), perf = new Performer(T, root), at = i => perf.bones[i].getWorldPosition(V()), l = perf.rig.limbs[id];
    let was = null;
    for (let back = 0; back <= 12; back += 0.05) {
      perf.bones.forEach((b, i) => b.quaternion.copy(perf.rest[i].q)); root.updateMatrixWorld(true);
      const b = perf.bones[l.lower], q = about(V(1, 0, 0), -back).multiply(about(V(0, 0, 1), aside)).multiply(b.getWorldQuaternion(new T.Quaternion()));
      b.quaternion.copy(b.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(q)); b.updateMatrixWorld(true);
      perf.solveLimb(l, at(l.end).lerp(at(l.upper), 0.1));
      const now = at(l.lower);
      assert.ok(!was || now.distanceTo(was) < 0.05, `${who}, ${id}, ${aside}° aside, at ${back.toFixed(2)}° the knee leaps by ${(1000 * now.distanceTo(was || now)).toFixed(0)} mm`);
      was = now;
    }
  }
});

test('a limb a movement has bent off its axis keeps to the way it is bent, and its end comes as far as the bones are long', () => {
  const { perf, at, pose, armL } = built({ shares: false });
  const other = V(0, -Math.cos(0.7 + 1.2), Math.sin(0.7 + 1.2));  // 69° round the arm from the axis of the elbow
  pose({ LeftForeArm: about(other, 60) });
  const plane = at(armL.lower).sub(at(armL.upper)).cross(at(armL.end).sub(at(armL.lower))).normalize(), root = at(armL.upper), way = at(armL.end).sub(root).normalize();
  for (const far of [0.3, 0.45, 0.599]) {
    pose({ LeftForeArm: about(other, 60) });
    assert.ok(perf.solveLimb(armL, root.clone().addScaledVector(way, far)) < 1e-3, `${far} m away`);
    near(at(armL.lower).sub(at(armL.upper)).cross(at(armL.end).sub(at(armL.lower))).normalize(), plane, 0.5, 'the plane of the bend');
  }
});

test('a joint that trembles about straight, or is bent ever farther round off its axis, does not turn the limb over', () => {
  const { perf, at, pose, armL } = built({ shares: false }), jump = (turn, from, to, step, most, what) => {
    let was = null;
    for (let x = from; x <= to; x += step) {
      pose({ LeftForeArm: turn(x) });
      perf.solveLimb(armL, at(armL.end).lerp(at(armL.upper), 0.3));
      const now = [armL.upper, armL.lower].map(i => perf.turnOf(i));
      if (was) now.forEach((q, k) => assert.ok(q.angleTo(was[k]) * DEG < most, `${what} ${x}°: ${(q.angleTo(was[k]) * DEG).toFixed(1)}°`));
      was = now;
    }
  };
  jump(x => about(ELBOW, x), -30, 30, 0.25, 1.5, 'bent by');
  const straight = about(ELBOW, -8), way = x => ELBOW.clone().projectOnPlane(V(1, 0, 0)).applyQuaternion(about(V(1, 0, 0), x));
  // bent right back by more it comes over to its own side within a few degrees: no movement has such a joint
  for (const [bend, most] of [[6, 180], [10, 180], [14.5, 180], [18, 180], [25, 180], [60, 150]]) jump(x => about(way(x), bend).multiply(straight), -most, most, 0.5, 6, `bent by ${bend}°, its axis turned by`);
});

test('without the file of a rig a limb bends round the bend it has, and a part of the way is a part of it', () => {
  for (const told of [false, true]) {
    const { perf, at, pose, armL } = built({ told }), bent = () => pose({ LeftForeArm: about(ELBOW, 40) });
    bent();
    const end = at(armL.end), goal = end.clone().lerp(at(armL.upper), 0.4), plane = at(armL.lower).sub(at(armL.upper)).cross(end.clone().sub(at(armL.lower))).normalize();
    for (const w of [0, 0.3, 1]) {
      bent();
      const was = perf.turnOf(armL.lower);
      assert.ok(perf.solveLimb(armL, goal, null, w) < 1e-3);
      assert.ok(at(armL.end).distanceTo(end.clone().lerp(goal, w)) < 1e-3, `${w} of the way`);
      if (!w) near(V(0, 0, 1).applyQuaternion(perf.turnOf(armL.lower)), V(0, 0, 1).applyQuaternion(was), 0.05, 'none of the way, and nothing has moved');
      if (!told) near(at(armL.lower).sub(at(armL.upper)).cross(at(armL.end).sub(at(armL.lower))).normalize(), plane, 0.1, 'the plane of the bend');
    }
  }
});

test('an axis that cannot be, and a goal nobody can reach, leave the figure whole', () => {
  const { perf, at, pose, armL } = built({ shares: false });
  for (const axis of [V(1, 0, 0), ELBOW]) for (const bend of [0, 40]) for (const goal of [at(armL.upper), at(armL.lower), at(armL.end), V(9, 9, 9)]) {
    perf.reference.hinges.set(armL, axis.clone()); perf._hinge.set(armL, axis.clone());
    pose({ LeftForeArm: about(ELBOW, bend) });
    const short = perf.solveLimb(armL, goal);
    assert.ok(Number.isFinite(short) && perf.bones.every(b => Math.abs(b.quaternion.length() - 1) < 1e-6), `${axis.toArray()} ${bend} ${goal.toArray()}`);
  }
});
