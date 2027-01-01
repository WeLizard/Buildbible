// How far the joints of a figure go: as its model has told, as of people for the rest, by the ways of its own palm and sole.
import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, figure, laid } from './motion_man.mjs';
import { PEOPLE, between, limitsFrom, saysLimits, upTo } from '../src/buildbible/extensions/motion_studio/ui/bench/limits.mjs';
import { againstOf, bendOf, collarOf, easeArms, easeWrist, endOf, hingeOf, neckChain, palmAxes, posture, straightOf, swingOf } from '../src/buildbible/extensions/motion_studio/ui/bench/anatomy.mjs';
import { correctAnatomy } from '../src/buildbible/extensions/motion_studio/ui/bench/joint-limits.mjs';
import { describeRig } from '../src/buildbible/extensions/motion_studio/ui/bench/rig.mjs';
import { ALL_UPRIGHT, readStance, straighten } from '../src/buildbible/extensions/motion_studio/ui/bench/stance.mjs';
import { footing } from '../src/buildbible/extensions/motion_studio/ui/bench/stand.mjs';

const RAD = Math.PI / 180, near = (a, b, by = 0.6) => assert.ok(Math.abs(a - b) <= by, `${a} is not ${b}`);
const turned = (axis, degrees) => new T.Quaternion().setFromAxisAngle(axis.clone().normalize(), degrees * RAD);
/** Turns a bone from its rest by `q` given in the axes of the scene, as its parent sees it. */
const turn = (perf, i, q) => { const home = perf.restTurn[i]; perf.bones[i].quaternion.copy(perf.rest[i].q).multiply(home.clone().invert().multiply(q).multiply(home)); perf.bones[i].updateMatrixWorld(true); };
const said = perf => posture(T, perf).map(m => m.text);

test('what a model tells is taken as it is, one number for a joint only draws in what people have', () => {
  const own = limitsFrom({ elbow: { bend: 150, back: 0 }, wrist: { max: 75, turn_in: 85 }, ankle: { up: 70 } });
  assert.deepEqual(own.elbow, { bend: 150, back: 0 });
  assert.deepEqual(own.wrist, { palm: 75, back: 75, thumb: 40, little: 50, turn_in: 85, turn_out: PEOPLE.wrist.turn_out }, 'a thumb goes less far than the number, so it stays');
  assert.deepEqual([own.ankle.up, own.ankle.down, own.knee], [70, PEOPLE.ankle.down, PEOPLE.knee]);
  assert.deepEqual([own.own.wrist.palm, own.own.wrist.thumb, own.own.ankle.up, own.own.ankle.down, own.own.knee.bend], [true, false, true, false, false]);
  assert.deepEqual({ ...limitsFrom(null), own: 0 }, { ...PEOPLE, own: 0 });
  const stiff = limitsFrom({ ankle: { up: 30 } });
  assert.deepEqual([stiff.ankle.lift, stiff.own.ankle.lift, own.ankle.lift], [30, true, PEOPLE.ankle.lift], 'without weight a foot never goes further up than with it');
  const springy = limitsFrom({ ankle: { lift: 60 } }), both = limitsFrom({ ankle: { lift: 60, up: 50 } });
  assert.deepEqual([springy.ankle.up, springy.ankle.lift, springy.own.ankle.up, springy.own.ankle.lift], [60, 60, true, true], 'what is named stays, the other keeps to it');
  assert.deepEqual([both.ankle.up, both.ankle.lift], [50, 60], 'both named: as they are');
  const beast = limitsFrom({ knee: { bend: 120 } }, false);
  assert.deepEqual([beast.knee, beast.elbow, beast.wrist.palm], [{ bend: 120, back: 12 }, { bend: Infinity, back: 12 }, Infinity], 'nobody has measured a beast');
  assert.deepEqual(saysLimits(own)[0], { joint: 'Локоть', own: true, text: 'сгиб 150°, назад 0°' });
  assert.deepEqual(saysLimits(beast).map(r => r.text), ['назад 12°', 'сгиб 120°, назад 12°']);
  const none = limitsFrom({ wrist: { palm: 0 }, elbow: { bend: NaN } });
  assert.match(saysLimits(none).find(r => r.joint === 'Кисть').text, /^к ладони 0°/);
  assert.ok(between(1, 1, [none.wrist.palm, 90], [40, 50]) > 0, 'a way a joint does not go at all is no hole between the others');
  assert.deepEqual([none.elbow.bend, none.own.elbow.bend], [PEOPLE.elbow.bend, false], 'what is no number has told nothing');
  assert.deepEqual([upTo(own, 'wrist', 'palm'), upTo(own, 'wrist', 'little', 60), upTo(own, 'ankle', 'lift')], ['у этой модели до 75°', 'у людей наискосок до 60°', 'у людей в воздухе до 35°']);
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

test('a turn of the hand is told from where its thumb looks the way the elbow bends, however the model rests', async () => {
  const rests = {};
  for (const who of ['man', 'woman']) {
    const perf = await figure({ who });
    for (const side of ['L', 'R']) {
      const limb = perf.rig.limbs[`arm${side}`], inward = side === 'L' ? 1 : -1, rest = endOf(T, perf, limb), { turn: straight, axes: [length] } = straightOf(T, perf, limb);
      (rests[who] ||= []).push(rest.turn * inward);
      // the elbow bent square: in the middle the thumb is up; turned in, the palm is down; turned out, it is up
      const { across, out } = palmAxes(T, perf, side), hinge = hingeOf(T, perf, limb), lower = perf.bones[limb.lower];
      const seen = wound => {
        turn(perf, limb.lower, turned(hinge, 90));
        turn(perf, limb.end, turned(length, wound * inward).multiply(straight));
        const now = perf.bones[limb.end].getWorldQuaternion(new T.Quaternion()).multiply(perf.restTurn[limb.end].clone().invert()), end = endOf(T, perf, limb);
        near(end.turn, wound * inward); near(end.angle, 0);
        return [across, out].map(v => v.clone().applyQuaternion(now).y);
      };
      assert.ok(seen(0)[0] > 0.8, `${who} ${side}: the thumb is up`);
      assert.ok(seen(90)[1] < -0.8, `${who} ${side}: the palm is down`);
      assert.ok(seen(-90)[1] > 0.8, `${who} ${side}: the palm is up`);
      const text = wound => { seen(wound); return said(perf).join(); };
      assert.match(text(112), /кисть повёрнута внутрь на 112°, у людей до 105° вместе с предплечьем/);
      assert.equal(text(-112), '', 'out it goes further than in');
      assert.match(text(-128), /кисть повёрнута наружу на 128°, у людей до 120°/);
      lower.quaternion.copy(perf.rest[limb.lower].q); turn(perf, limb.end, new T.Quaternion());
    }
  }
  // one rests with its palms to its thighs, the other with its palms ahead
  rests.man.forEach(v => near(v, 38, 4)); rests.woman.forEach(v => near(v, -92, 4));
});

/** A figure of the workshop whose left forearm and hand are turned round their length for a second, degrees inwards: { it, perf, limb }. */
async function wound(who, fore, hand) {
  const perf = await figure({ who }), limb = perf.rig.limbs.armL, length = perf.restWorld[limb.end].clone().sub(perf.restWorld[limb.lower]).normalize();
  const track = (i, by) => { const q = perf.rest[i].q.clone().multiply(perf.restTurn[i].clone().invert().multiply(turned(length, by)).multiply(perf.restTurn[i])).toArray(); return new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, [0, 1], [...q, ...q]); };
  const it = laid(perf, 1, [track(limb.lower, fore), track(limb.end, hand)]);
  perf.pose(0.5, it.doc, it.sources);
  return { it, perf, limb };
}

test('a turn of the hand is counted together with that of its forearm, whichever bone it lies on', async () => {
  const rest = {};
  for (const who of ['man', 'woman']) rest[who] = endOf(T, ...Object.values(await wound(who, 0, 0)).slice(1)).turn;
  for (const [who, fore, hand] of [['man', 40, 10], ['man', -60, 20], ['woman', 90, -35], ['woman', 90, 60], ['woman', 150, 0]]) {
    const { it, perf, limb } = await wound(who, fore, hand);
    near(endOf(T, perf, limb).turn, rest[who] + fore + hand, 1);
    assert.deepEqual(said(perf), [], `${who} ${fore} ${hand}: a healthy hand`);
    const { layer, before } = correctAnatomy(it);
    assert.deepEqual([layer, before], [null, 0]);
  }
  // neither of the two bones is turned too far by itself
  const { it, perf, limb } = await wound('man', 50, 50);
  assert.match(said(perf).join(), /^Левая кисть повёрнута внутрь на 13\d°, у людей до 105° вместе с предплечьем$/);
  const { before, after } = correctAnatomy(it);
  assert.ok(before > 20 && after === 0);
  perf.pose(0.5, it.doc, it.sources);
  const left = endOf(T, perf, limb).turn;
  assert.ok(left > 75 && left <= PEOPLE.wrist.turn_in, `a hand 33° past its limit stops near it: ${left}`);
});

test('an elbow that bends aside of the axis of its model winds no hand: the thumb is told from the plane it bends in', async () => {
  for (const who of ['man', 'woman']) for (const side of ['L', 'R']) {
    const perf = await figure({ who }), limb = perf.rig.limbs[`arm${side}`], hinge = hingeOf(T, perf, limb), rest = endOf(T, perf, limb).turn, at = i => perf.restWorld[i], arm = at(limb.lower).clone().sub(at(limb.upper)).normalize();
    for (const aside of [-90, -60, -45, 45, 60, 90]) {
      let was = null;
      for (let bend = 0; bend <= 130; bend += 1) {
        const axis = hinge.clone().applyQuaternion(turned(arm, aside));
        turn(perf, limb.lower, turned(axis, bend));
        const now = endOf(T, perf, limb).turn, by = Math.abs((now - (was ?? now) + 540) % 360 - 180), q = perf.bones[limb.end].quaternion.clone();
        assert.ok(by < 5, `${who} ${side} ${aside}: ${was} → ${now} at ${bend}°`);
        // a usual arm bends round an axis of its own shoulder: there the turn stays as it is however far the elbow is folded
        if (bend > 60) near(Math.abs((now - was + 540) % 360 - 180), 0, 0.5);
        easeWrist(T, perf, limb, [0.9, 0.995], 0.99);
        if (Math.abs(now) < 0.98 * PEOPLE.wrist.turn_in) assert.deepEqual(perf.bones[limb.end].quaternion.toArray(), q.toArray(), `${who} ${side} ${aside}: a hand within its limit is left alone at ${bend}°`);
        perf.bones[limb.end].quaternion.copy(q); perf.bones[limb.end].updateMatrixWorld(true);
        was = now;
      }
      assert.ok(Math.abs((was - rest + 540) % 360 - 180) < Math.abs(aside) + 12, `${who} ${side} ${aside}: ${rest} → ${was}`);
      perf.bones[limb.lower].quaternion.copy(perf.rest[limb.lower].q); perf.bones[limb.lower].updateMatrixWorld(true);
    }
  }
});

test('a hand turned as its model rests is left so, also where that is near the limit of the model', async () => {
  const perf = await figure({ who: 'woman' }), own = () => perf.bones.map(b => b.quaternion.toArray()), rest = own();
  for (const told of [null, { wrist: { turn_out: 94 } }]) {
    perf.setLimits(told);
    easeArms(T, perf);
    own().forEach((q, i) => q.forEach((v, k) => near(v, rest[i][k], 1e-6)));
  }
});

test('a foot in the air goes less far up than one with the weight on it', async () => {
  const perf = await figure(), { legL } = perf.rig.limbs, hips = perf.bones[perf.rig.hips], side = new T.Vector3(0, 1, 0).cross(perf.front), still = perf.restWorld[perf.rig.hips];
  const put = (high, up) => { hips.position.copy(hips.parent.worldToLocal(still.clone().add(new T.Vector3(0, high, 0)))); hips.updateMatrixWorld(true); turn(perf, legL.end, turned(side, -up)); };
  put(0, 45);
  assert.deepEqual([said(perf), endOf(T, perf, legL).way], [[], 'up']);
  put(0.5, 45);
  assert.deepEqual([said(perf), endOf(T, perf, legL).way], [['Левая стопа поднята носком вверх на 45°, у людей в воздухе до 35°'], 'lift']);
  put(0.5, 30);
  assert.deepEqual(said(perf), []);
  // leaving the floor it does not lose all of it at once
  let was = 55;
  for (let cm = 0; cm <= 30; cm += 1) { put(cm / 100, 45); const { limit } = endOf(T, perf, legL); assert.ok(limit <= was + 1e-6 && was - limit < 4, `${cm} cm: ${was} → ${limit}`); was = limit; }
  near(was, 35);
  // on its toes it still bears
  put(0, -40);
  const risen = perf.restWorld[legL.toe].y - perf.bones[legL.toe].getWorldPosition(new T.Vector3()).y;
  put(risen, -40);
  assert.ok(risen > 0.05 && footing(perf, legL) > 0.99);
  perf.setLimits({ ankle: { lift: 20 } }); put(0.5, 28);
  assert.deepEqual(said(perf), ['Левая стопа поднята носком вверх на 28°, у этой модели в воздухе до 20°']);
  // a body nobody has measured tells of its foot in the air only: under weight it is free, and there is no edge between the two
  perf.onFour = true; perf.setLimits({ ankle: { lift: 20 } }); was = 0;
  for (let mm = 0; mm <= 300; mm += 2) { put(mm / 1000, 28); const share = 1 / endOf(T, perf, legL).limit; assert.ok(share >= was - 1e-9 && share - was < 0.002, `${mm} mm: ${was} → ${share}`); was = share; }
  near(1 / was, 20);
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
    assert.match(said(perf).join(), /стопа поднята носком вверх на \d\d°, у людей до 5\d°/);  // its heel is a little over the floor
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
  const perf = await figure(), { legL, armL } = perf.rig.limbs, [up, toe, sole] = straightOf(T, perf, legL).axes, aside = (x, y) => up.clone().cross(toe.clone().multiplyScalar(x).addScaledVector(sole, y)), [length] = straightOf(T, perf, armL).axes;
  const cases = { down: [legL.end, aside(-1, 0)], up: [legL.end, aside(1, 0)], in: [legL.end, aside(0, 1)], aslant: [legL.end, aside(-1, 0.6)], turn: [legL.end, up],
    knee: [legL.lower, hingeOf(T, perf, legL).negate(), 40], elbow: [armL.lower, hingeOf(T, perf, armL).negate(), 40], hand: [armL.end, length], forearm: [armL.lower, length] };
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
  const perf = await figure(), { armL } = perf.rig.limbs, { turn: straight, axes: [length] } = straightOf(T, perf, armL);
  for (const most of [0, 0.5, 1, 30]) for (const by of [0.3, 5, 20, 120]) {
    perf.setLimits({ wrist: { turn_in: most, turn_out: 2 * most } });
    for (const [way, to] of [['turn_in', by], ['turn_out', -by]]) {
      turn(perf, armL.end, turned(length, to).multiply(straight));
      easeWrist(T, perf, armL, [0.9, 0.995], 0.99);
      const now = endOf(T, perf, armL).turn;
      assert.ok(Math.abs(now) <= perf.limits.wrist[way] + 1e-3, `${way} ${most}: ${to} → ${now}`);
      assert.ok(now * to > -1e-6, `${way} ${most}: ${to} → ${now} is the other way`);
    }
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
