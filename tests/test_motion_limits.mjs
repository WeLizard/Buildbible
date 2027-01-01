// How far the joints of a figure go: as its model has told, as of people for the rest, by the ways of its own palm and sole.
import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, figure, laid } from './motion_man.mjs';
import { PEOPLE, between, limitsFrom, saysLimits, upTo } from '../src/buildbible/extensions/motion_studio/ui/bench/limits.mjs';
import { againstOf, bendOf, collarOf, easeWrist, endOf, hingeOf, neckChain, palmAxes, posture, straightOf, swingOf } from '../src/buildbible/extensions/motion_studio/ui/bench/anatomy.mjs';
import { correctAnatomy } from '../src/buildbible/extensions/motion_studio/ui/bench/joint-limits.mjs';
import { describeRig } from '../src/buildbible/extensions/motion_studio/ui/bench/rig.mjs';
import { ALL_UPRIGHT, readStance, straighten } from '../src/buildbible/extensions/motion_studio/ui/bench/stance.mjs';

const RAD = Math.PI / 180, near = (a, b, by = 0.6) => assert.ok(Math.abs(a - b) <= by, `${a} is not ${b}`);
const turned = (axis, degrees) => new T.Quaternion().setFromAxisAngle(axis.clone().normalize(), degrees * RAD);
/** Turns a bone from its rest by `q` given in the axes of the scene, as its parent sees it. */
const turn = (perf, i, q) => { const home = perf.restTurn[i]; perf.bones[i].quaternion.copy(perf.rest[i].q).multiply(home.clone().invert().multiply(q).multiply(home)); perf.bones[i].updateMatrixWorld(true); };
const said = perf => posture(T, perf).map(m => m.text);

test('what a model tells is taken as it is, one number for a joint only draws in what people have', () => {
  const own = limitsFrom({ elbow: { bend: 150, back: 0 }, wrist: { max: 75, turn: 85 }, ankle: { up: 70 } });
  assert.deepEqual(own.elbow, { bend: 150, back: 0 });
  assert.deepEqual(own.wrist, { palm: 75, back: 75, thumb: 40, little: 50, turn: 85 }, 'a thumb goes less far than the number, so it stays');
  assert.deepEqual([own.ankle.up, own.ankle.down, own.knee], [70, PEOPLE.ankle.down, PEOPLE.knee]);
  assert.deepEqual([own.own.wrist.palm, own.own.wrist.thumb, own.own.ankle.up, own.own.ankle.down, own.own.knee.bend], [true, false, true, false, false]);
  assert.deepEqual({ ...limitsFrom(null), own: 0 }, { ...PEOPLE, own: 0 });
  const beast = limitsFrom({ knee: { bend: 120 } }, false);
  assert.deepEqual([beast.knee, beast.elbow, beast.wrist.palm], [{ bend: 120, back: 12 }, { bend: Infinity, back: 12 }, Infinity], 'nobody has measured a beast');
  assert.deepEqual(saysLimits(own)[0], { joint: 'Локоть', own: true, text: 'сгиб 150°, назад 0°' });
  assert.deepEqual(saysLimits(beast).map(r => r.text), ['назад 12°', 'сгиб 120°, назад 12°']);
  const none = limitsFrom({ wrist: { palm: 0 }, elbow: { bend: NaN } });
  assert.match(saysLimits(none).find(r => r.joint === 'Кисть').text, /^к ладони 0°/);
  assert.ok(between(1, 1, [none.wrist.palm, 90], [40, 50]) > 0, 'a way a joint does not go at all is no hole between the others');
  assert.deepEqual([none.elbow.bend, none.own.elbow.bend], [PEOPLE.elbow.bend, false], 'what is no number has told nothing');
  assert.deepEqual([upTo(own, 'wrist', 'palm'), upTo(own, 'wrist', 'little', 60)], ['у этой модели до 75°', 'у людей наискосок до 60°']);
});

test('between two ways a joint goes as far as the round line between them', () => {
  near(between(1, 0, [100, 90], [40, 50]), 100); near(between(-1, 0, [100, 90], [40, 50]), 90); near(between(0, 1, [100, 90], [40, 50]), 40); near(between(0, -2, [100, 90], [40, 50]), 50);
  const aslant = between(1, 1, [100, 90], [40, 50]);
  assert.ok(aslant > 40 && aslant < 100);
  assert.equal(between(1, 1, [Infinity, Infinity], [Infinity, Infinity]), Infinity);
});

test('the ways of a hand are those of its palm, however it is wound round with the forearm', async () => {
  const perf = await figure();
  for (const side of ['L', 'R']) {
    const limb = perf.rig.limbs[`arm${side}`], { turn: straight, axes: [length, back, little] } = straightOf(T, perf, limb), out = back.clone().negate(), across = little.clone().negate();
    const put = own => turn(perf, limb.end, own.multiply(straight));  // from a hand in line with its forearm, not from rest
    for (const [way, to, limit] of [['palm', out, 100], ['back', out.clone().negate(), 95], ['thumb', across, 40], ['little', across.clone().negate(), 50]]) {
      for (const wound of [0, 70, -70]) {
        // the hand goes `to` in its own axes, then all of it is wound round with the forearm
        put(turned(length, wound).multiply(turned(length.clone().cross(to), 35)));
        const end = endOf(T, perf, limb);
        assert.equal(end.way, way, `${side} ${way} ${wound}`);
        near(end.angle, 35); near(end.limit, limit); near(end.turn, wound);
      }
    }
    put(turned(length.clone().cross(across), 60));
    assert.deepEqual(said(perf).map(s => s.replace(/\d+/g, '#')), [`${side === 'L' ? 'Левая' : 'Правая'} кисть отклонена к большому пальцу на #°, у людей до #°`]);
    put(turned(length.clone().cross(out), 80));
    assert.deepEqual(said(perf), [], 'to the palm it goes that far');
  }
});

test('a foot goes down further than up and hardly goes outwards', async () => {
  const perf = await figure(), left = new T.Vector3(0, 1, 0).cross(perf.front);
  for (const side of ['L', 'R']) {
    const limb = perf.rig.limbs[`leg${side}`], toe = perf.restWorld[limb.toe].clone().sub(perf.restWorld[limb.end]).setY(0).normalize(), across = toe.clone().cross(new T.Vector3(0, 1, 0)).negate();
    const inward = side === 'L' ? 1 : -1;  // round the way of the toes: the left sole goes to look to the right foot
    for (const [way, axis, degrees, limit] of [['down', across, 60, 85], ['up', across, -40, 55], ['in', toe, -40 * inward, 50], ['out', toe, 20 * inward, 25]]) {
      turn(perf, limb.end, turned(axis, degrees));
      const end = endOf(T, perf, limb);
      assert.equal(end.way, way, side); near(end.angle, Math.abs(degrees)); near(end.limit, limit, 1.5);
      assert.deepEqual(said(perf), [], `${side} ${way}`);
      turn(perf, limb.end, turned(axis, degrees * 1.6));
      assert.equal(said(perf).length, 1, `${side} ${way} too far`);
    }
    turn(perf, limb.end, turned(new T.Vector3(0, 1, 0), 62));
    assert.match(said(perf).join(), /стопа повёрнута относительно голени на 62°, у людей до 50°/);
    turn(perf, limb.end, new T.Quaternion());
  }
  assert.ok(left.length() > 0.99);
});

test('a model that stands on its toes at rest is measured from a flat foot', async () => {
  const perf = await figure({ tiptoe: 35 }), side = new T.Vector3(0, 1, 0).cross(perf.front), flat = await figure();
  for (const id of ['legL', 'legR']) {
    const limb = perf.rig.limbs[id], home = endOf(T, perf, limb), other = endOf(T, flat, flat.rig.limbs[id]);
    assert.equal(home.way, 'down'); near(home.angle, 35, 11); near(other.angle, 0);  // how high its ankle is over the ball is not the same in every foot
    // put flat on the floor, with the shin leaning over it as it may: nothing is wrong
    const put = degrees => turn(perf, limb.end, turned(side, degrees));
    put(-35 - 40);
    assert.equal(endOf(T, perf, limb).way, 'up'); assert.deepEqual(said(perf), []);
    put(-35 - 70);
    assert.match(said(perf).join(), /стопа поднята носком вверх на \d\d°, у людей до 55°/);
    put(0);
  }
  // what is over comes back to a flat foot, not to its toes
  const { legL } = perf.rig.limbs;
  turn(perf, legL.end, turned(side, -125));
  const bent = perf.bones[legL.end].quaternion.toArray(), it = laid(perf, 1, perf.bones.map((b, i) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, [0, 0.5, 1], [0, 1, 2].flatMap(() => (i === legL.end ? bent : perf.rest[i].q.toArray())))));
  correctAnatomy(it); perf.pose(0.5, it.doc, it.sources);
  const now = endOf(T, perf, legL);
  assert.equal(now.way, 'up'); assert.ok(now.angle <= 55.01 && now.angle > 45, String(now.angle));
});

/** Both elbows and knees bent by so many degrees over the whole second. */
async function folded(elbow, knee) {
  const perf = await figure(), times = [0, 0.5, 1];
  const tracks = Object.values(perf.rig.limbs).map(l => {
    const i = l.lower, axis = hingeOf(T, perf, l).applyQuaternion(perf.restTurn[i].clone().invert()), want = l.kind === 'leg' ? knee : elbow;
    // a limb is a little bent at rest, and not just round its axis: of a slight bend its share round the axis counts, of a big one what has come out
    const home = bendOf(T, perf, l);
    let by = want - home.angle * Math.cos(home.back / 180 * Math.PI);
    if (want > 30) for (let k = 0; k < 4; k += 1) { perf.bones[i].quaternion.copy(perf.rest[i].q).multiply(turned(axis, by)); by += want - bendOf(T, perf, l).angle; }
    return new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, times, times.flatMap(() => perf.rest[i].q.clone().multiply(turned(axis, by)).toArray()));
  });
  const it = laid(perf, 1, tracks);
  perf.pose(0.5, it.doc, it.sources);
  return it;
}

test('the limits of the model are checked and kept: an elbow of 156° is right for people and too much for a rig made for 150°', async () => {
  const it = await folded(156, 40), { perf } = it, { armL, armR } = perf.rig.limbs, angle = l => bendOf(T, perf, l).angle;
  near(angle(armL), 156, 1.5);
  assert.deepEqual(said(perf), []);
  assert.equal(correctAnatomy(it).layer, null);
  perf.setLimits({ elbow: { bend: 150, back: 0 } });
  assert.deepEqual(said(perf).map(s => s.replace(/на \d+/, 'на #')), ['Левый локоть сложен на #°, у этой модели до 150°', 'Правый локоть сложен на #°, у этой модели до 150°']);
  const { layer, before, after } = correctAnatomy(it);
  assert.ok(layer && before > 0 && after === 0);
  for (const t of [0, 0.3, 1]) { perf.pose(t, it.doc, it.sources); assert.ok([armL, armR].every(l => angle(l) <= 150 && angle(l) > 145), String(angle(armL))); }
  perf.setLimits(null);
  assert.equal(perf.limits.elbow.bend, PEOPLE.elbow.bend);
});

test('a limb bent back less than people can is still wrong for a rig that does not bend back', async () => {
  const { perf } = await folded(20, -10);
  assert.deepEqual(said(perf), []);
  perf.setLimits({ knee: { back: 0 } });
  assert.deepEqual(said(perf).map(s => s.replace(/\d+/g, '#')), ['Левое колено согнуто в обратную сторону на #°', 'Правое колено согнуто в обратную сторону на #°']);
});

test('a limb as good as straight is not bent back, and a few degrees back are seen when the model does not go back at all', async () => {
  for (const [by, seen] of [[-1, 0], [-5, 2], [5, 0]]) {
    const { perf } = await folded(20, by);
    perf.setLimits({ knee: { back: 0 } });
    assert.equal(said(perf).length, seen, `${by}`);
  }
});

test('a body nobody has measured is told of by what its model names, also when that is not the turn of its neck', async () => {
  const perf = await figure(), [neck] = neckChain(perf);
  perf.onFour = true; perf.setLimits({ neck: { forward: 30 } });
  turn(perf, neck, turned(new T.Vector3(0, 1, 0).cross(perf.front), 60));
  assert.deepEqual(said(perf), ['Голова опущена вперёд на 60° от оси плеч, у этой модели до 30°']);
  perf.setLimits(null);
  assert.deepEqual(said(perf), []);
});

/** What is left of a slow pass of one bone, `step` degrees a frame round `axis` of the scene up to `far`: the most its limb turns from one frame to the next. */
function passed(perf, i, axis, far, step = 1) {
  const n = far / step, times = Array.from({ length: n + 1 }, (_, f) => f / FPS), home = perf.restTurn[i], hips = perf.rig.hips, { limbs } = perf.rig;
  const list = times.flatMap((_, f) => perf.rest[i].q.clone().multiply(home.clone().invert().multiply(turned(axis, f * step)).multiply(home)).toArray());
  const high = perf.bones[hips].parent.worldToLocal(perf.restWorld[hips].clone().add(new T.Vector3(0, 0.6, 0))).toArray();  // in the air: a foot that stands is not turned
  const it = laid(perf, n / FPS, [new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, times, list), new T.VectorKeyframeTrack(`${perf.bones[hips].name}.position`, [0, n / FPS], [...high, ...high])]);
  const { before, after } = correctAnatomy(it), look = Object.values(limbs).find(l => [l.upper, l.lower, l.end].includes(i)), all = [look.upper, look.lower, look.end];
  let was = null, leap = 0;
  for (const t of times) {
    perf.pose(t, it.doc, it.sources);
    const now = all.map(k => perf.bones[k].getWorldQuaternion(new T.Quaternion()));
    if (was) leap = Math.max(leap, ...now.map((q, k) => q.angleTo(was[k]) / RAD));
    was = now;
  }
  return { before, after, leap };
}

test('a joint that goes slowly past its limit does not leap there, whoever has set the limit', async () => {
  const perf = await figure(), { legL, armL } = perf.rig.limbs, [up, toe, sole] = straightOf(T, perf, legL).axes, aside = (x, y) => up.clone().cross(toe.clone().multiplyScalar(x).addScaledVector(sole, y));
  const cases = { down: [legL.end, aside(-1, 0)], up: [legL.end, aside(1, 0)], in: [legL.end, aside(0, 1)], aslant: [legL.end, aside(-1, 0.6)], turn: [legL.end, up],
    knee: [legL.lower, hingeOf(T, perf, legL).negate(), 40], elbow: [armL.lower, hingeOf(T, perf, armL).negate(), 40] };
  for (const told of [null, { ankle: { max: 70, turn: 90 }, knee: { back: 0 }, elbow: { back: 3 } }]) {
    perf.setLimits(told);
    for (const [name, [i, axis, far = 150]] of Object.entries(cases)) {
      const { before, after, leap } = passed(perf, i, axis, far);
      assert.ok(before > 10 && after === 0, `${name}: ${before} → ${after}`);
      assert.ok(leap < 4, `${name} ${told ? 'own' : 'people'}: ${leap.toFixed(1)}° in a frame led by 1°`);
    }
  }
});

test('a hand that does not turn with its forearm comes back to it and not past it', async () => {
  const perf = await figure(), { armL } = perf.rig.limbs, { axes: [length] } = straightOf(T, perf, armL);
  for (const most of [0, 0.5, 1, 30]) for (const by of [0.3, 5, 20, 120]) {
    perf.setLimits({ wrist: { turn: most } });
    perf.bones[armL.end].quaternion.copy(perf.rest[armL.end].q);
    const at = () => endOf(T, perf, armL).turn, still = at();
    turn(perf, armL.end, turned(length, by));
    const was = at() - still;
    easeWrist(T, perf, armL, [0.9, 0.995], 0.99 * perf.limits.wrist.turn);
    const now = at();
    assert.ok(Math.abs(now) <= perf.limits.wrist.turn + 1e-3, `${most}: ${by} → ${now}`);
    assert.ok(now * was > -1e-6, `${most}: ${by} → ${now} is the other way`);
  }
});

test('a knee bent back comes over while its foot stays where it goes over the floor', async () => {
  const perf = await figure(), { legL } = perf.rig.limbs, hips = perf.bones[perf.rig.hips], place = () => perf.bones[legL.end].getWorldPosition(new T.Vector3());
  for (const by of [14, 18, 22, 26]) {
    const home = perf.restTurn[legL.lower], q = perf.rest[legL.lower].q.clone().multiply(home.clone().invert().multiply(turned(hingeOf(T, perf, legL).negate(), by)).multiply(home)).toArray();
    const knee = new T.QuaternionKeyframeTrack(`${perf.bones[legL.lower].name}.quaternion`, [0, 1], [...q, ...q]);
    perf.pose(0.5, ...(({ doc, sources }) => [doc, sources])(laid(perf, 1, [knee])));
    // the foot slides a little over the floor, as where a step begins: one that stands is left as it is
    const low = perf.restWorld[legL.end].y - place().y + 0.01 * perf.height, goes = [-0.5, 0.5].flatMap(k => hips.parent.worldToLocal(perf.restWorld[perf.rig.hips].clone().addScaledVector(perf.front, k).add(new T.Vector3(0, low, 0))).toArray());
    const it = laid(perf, 1, [knee, new T.VectorKeyframeTrack(`${hips.name}.position`, [0, 1], goes)]);
    perf.pose(0.5, it.doc, it.sources);
    const was = place(), { before, after } = correctAnatomy(it);
    assert.ok(before > 10 && after === 0, `${by}: ${before} → ${after}`);
    perf.pose(0.5, it.doc, it.sources);
    assert.ok(againstOf(T, perf, legL) <= perf.limits.knee.back + 0.01, `${by}: ${againstOf(T, perf, legL)}`);
    assert.ok(place().distanceTo(was) < 5e-4 * perf.height, `${by}: the foot has moved ${(1000 * place().distanceTo(was)).toFixed(1)} mm`);
  }
});

test('a shoulder is lifted and comes down by the limit of its own collar bone', async () => {
  for (const [told, lifted] of [[null, false], [{ collar: { any: 20 } }, true]]) {
    const perf = await figure(), { armL } = perf.rig.limbs, i = collarOf(perf, armL);
    perf.setLimits(told);
    turn(perf, i, turned(perf.front, 26));
    const bent = perf.bones[i].quaternion.toArray(), it = laid(perf, 1, perf.bones.map((b, k) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, [0, 0.5, 1], [0, 1, 2].flatMap(() => (k === i ? bent : perf.rest[k].q.toArray())))));
    const fault = readStance(T, perf, it.sources.base, 1, FPS);
    assert.equal(fault.collar > 0, lifted);
    if (!lifted) continue;
    const done = straighten(T, perf, it.raw, it.raw.clip, fault, ALL_UPRIGHT, FPS);
    const [x, y, z, w] = done.tracks.find(t => t.name === `${perf.bones[i].name}.quaternion`).values;
    perf.bones[i].quaternion.set(x, y, z, w); perf.bones[i].updateMatrixWorld(true);
    assert.ok(swingOf(T, perf, i) < 20, String(swingOf(T, perf, i)));
  }
});

test('the collar bone of a raised arm is let higher than that of a hanging one, and neither past its limit', async () => {
  const left = async raised => {
    const perf = await figure(), { armL } = perf.rig.limbs, i = collarOf(perf, armL);
    turn(perf, i, turned(perf.front, 40));
    const way = perf.bones[armL.lower].getWorldPosition(new T.Vector3()).sub(perf.bones[armL.upper].getWorldPosition(new T.Vector3())).normalize();
    perf._spin(perf.bones[armL.upper], new T.Quaternion().setFromUnitVectors(way, new T.Vector3(0, raised ? 1 : -1, 0)));
    const now = perf.bones.map(b => b.quaternion.toArray()), it = laid(perf, 1, perf.bones.map((b, k) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, [0, 1], [...now[k], ...now[k]])));
    const done = straighten(T, perf, it.raw, it.raw.clip, readStance(T, perf, it.sources.base, 1, FPS), ALL_UPRIGHT, FPS);
    const [x, y, z, w] = done.tracks.find(t => t.name === `${perf.bones[i].name}.quaternion`).values;
    return new T.Quaternion(x, y, z, w).angleTo(perf.rest[i].q) / RAD;
  };
  const [up, down] = [await left(true), await left(false)];
  assert.ok(up > down + 2 && up > 29 && up < PEOPLE.collar.any, `${up.toFixed(1)} and ${down.toFixed(1)}`);
});

test('a hand and a foot past their limit keep the way they lean and stop inside it', async () => {
  const perf = await figure(), { armL, legR } = perf.rig.limbs, { along, across } = palmAxes(T, perf, 'L'), toe = perf.restWorld[legR.toe].clone().sub(perf.restWorld[legR.end]).setY(0).normalize();
  const track = (i, q) => { turn(perf, i, q); const v = perf.bones[i].quaternion.toArray(); perf.bones[i].quaternion.copy(perf.rest[i].q); return new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, [0, 1], [...v, ...v]); };
  // the leg hangs in the air, so its foot is free
  const up = track(legR.upper, turned(new T.Vector3(0, 1, 0).cross(perf.front), -70)), it = laid(perf, 1, [up, track(armL.end, turned(along.clone().cross(across), 62)), track(legR.end, turned(toe, -45))]);
  perf.pose(0.5, it.doc, it.sources);
  const ways = () => [armL, legR].map(l => { const { angle, limit, way } = endOf(T, perf, l); return { way, over: angle / limit }; }), before = ways();
  assert.deepEqual(before.map(w => w.way), ['thumb', 'out']);
  assert.ok(before.every(w => w.over > 1.4));
  const { after } = correctAnatomy(it);
  assert.equal(after, 0);
  for (let f = 0; f <= FPS; f += 5) { perf.pose(f / FPS, it.doc, it.sources); ways().forEach((w, k) => { assert.equal(w.way, before[k].way); assert.ok(w.over <= 1 && w.over > 0.85, String(w.over)); }); }
});

test('helpers of the ankle and the wrist beside the foot and the hand are not the end of the limb', () => {
  const bones = [['root.x', -1], ['thigh_twist.l', 0], ['leg_stretch.l', 1], ['c_ankle_in_01.l', 2], ['c_ankle_out_01.l', 2], ['foot.l', 2], ['c_toes_index1_base.l', 5], ['c_toes_middle1_base.l', 5],
    ['shoulder.l', 0], ['c_arm_twist_offset.l', 8], ['forearm_stretch.l', 9], ['c_wrist_in_01.l', 10], ['hand.l', 10], ['c_index1_base.l', 12]];
  const names = bones.map(b => b[0]), { legL, armL } = describeRig(bones.map(([name, parent]) => ({ name, parent }))).limbs;
  assert.deepEqual([legL.upper, legL.lower, legL.end].map(i => names[i]), ['thigh_twist.l', 'leg_stretch.l', 'foot.l']);
  assert.ok(names[legL.toe].startsWith('c_toes_'));
  assert.equal(names[armL.end], 'hand.l');
  const bare = describeRig([['pelvis', -1], ['thigh_l', 0], ['calf_l', 1], ['ankle_helper_x_l', 2], ['ankle_in_l', 2], ['foot_l', 2]].map(([name, parent]) => ({ name, parent })));
  assert.equal(bare.limbs.legL.end, 5, 'without toes the name tells');
});
