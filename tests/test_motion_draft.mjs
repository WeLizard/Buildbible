// The draft of a video on the character: points of a body as the reader gives them become his pose. The points are taken
// off a figure that moves in a known way, so where every limb has to go is known.
import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, figure, man, walker } from './motion_man.mjs';
import { Depth, Draft, drawBones, known, lacking } from '../src/buildbible/extensions/motion_studio/ui/bench/draft.mjs';
import { watchedWhole } from '../src/buildbible/extensions/motion_studio/ui/bench/record.mjs';

const W = 1280, H = 720, PX = 300;  // pixels in a metre of the made picture
const at = (perf, i) => perf.bones[i].getWorldPosition(new T.Vector3());
const DEG = 180 / Math.PI;

/** What the reader would give of this pose: x to the right of the picture, y down, z away from the camera, from the hips. */
function points(perf) {
  const { armL, armR, legL, legR } = perf.rig.limbs, p = Array.from({ length: 33 }, () => new T.Vector3()), head = perf.names.findIndex(n => /Head$/.test(n));
  const turned = perf.turnOf(head), skull = at(perf, head), of = (x, y, z) => skull.clone().add(new T.Vector3(x, y, z).applyQuaternion(turned));
  const put = (i, v) => { p[i] = v; };
  put(0, of(0, 0.08, 0.12)); [[2, 0.03], [5, -0.03]].forEach(([i, x]) => put(i, of(x, 0.1, 0.1))); [[7, 0.08], [8, -0.08]].forEach(([i, x]) => put(i, of(x, 0.1, 0)));
  [1, 3, 4, 6, 9, 10].forEach(i => put(i, p[0].clone()));
  [[armL, legL, 'L', 0], [armR, legR, 'R', 1]].forEach(([arm, leg, S, s]) => {
    put(11 + s, at(perf, arm.upper)); put(13 + s, at(perf, arm.lower)); put(15 + s, at(perf, arm.end));
    const f = perf.rig.fingers[S]; put(17 + s, at(perf, f.pinky[0])); put(19 + s, at(perf, f.index[0])); put(21 + s, at(perf, f.thumb[0]));
    put(23 + s, at(perf, leg.upper)); put(25 + s, at(perf, leg.lower)); put(27 + s, at(perf, leg.end));
    const sole = perf.restWorld[leg.toe].clone().sub(perf.restWorld[leg.end]).setY(0).applyQuaternion(perf.turnOf(leg.end));
    put(29 + s, at(perf, leg.end).add(new T.Vector3(0, -0.06, 0))); put(31 + s, p[29 + s].clone().add(sole));
  });
  const hips = p[23].clone().add(p[24]).multiplyScalar(0.5);
  return { w: W, h: H, sure: p.map(() => 1), world: p.map(v => v.clone().sub(hips)).map(v => [v.x, -v.y, -v.z]), flat: p.map(v => [W / 2 + v.x * PX, H - 40 - v.y * PX]) };
}
/** The angle between the ways of one limb of two figures, degrees. */
function apart(a, b, name) {
  const way = perf => { const l = perf.rig.limbs[name]; return [[l.upper, l.lower], [l.lower, l.end]].map(([x, y]) => at(perf, y).sub(at(perf, x)).normalize()); }, [u, v] = [way(a), way(b)];
  return Math.max(...u.map((x, k) => x.angleTo(v[k]) * DEG));
}
const settle = (draft, seen, t = 0) => { for (let k = 0; k < 30; k += 1) draft.put(seen, t + k / 30); };

test('the limbs of the character go where those of the video go', async () => {
  const it = await man(1, () => [0, 0, 0], { RightArm: () => -0.9, RightForeArm: () => -0.8, LeftUpLeg: () => -0.7, LeftLeg: () => 0.9, Spine: () => 0.2 }), hero = await figure();
  it.perf.pose(0.5, it.doc, it.sources, false);
  settle(new Draft(hero), points(it.perf));
  for (const limb of ['armL', 'armR', 'legL', 'legR']) assert.ok(apart(it.perf, hero, limb) < 3, `${limb}: ${apart(it.perf, hero, limb).toFixed(1)}°`);
  for (const [a, b] of [['legL', 'legR']]) assert.ok(Math.abs(at(hero, hero.rig.limbs[a].end).y - at(it.perf, it.perf.rig.limbs[a].end).y - (at(hero, hero.rig.limbs[b].end).y - at(it.perf, it.perf.rig.limbs[b].end).y)) < 0.03);
});

test('a bent knee and a bent elbow turn with the limb and do not break', async () => {
  const it = await walker({ speed: 1.3 }), hero = await figure(), draft = new Draft(hero);
  let far = 0, back = 0;
  for (let f = 0; f < 60; f += 1) {
    it.perf.pose(f / FPS, it.doc, it.sources, false);
    draft.put(points(it.perf), f / FPS);
    if (f < 6) continue;
    for (const limb of ['armL', 'armR', 'legL', 'legR']) far = Math.max(far, apart(it.perf, hero, limb));
    for (const S of ['L', 'R']) {
      const l = hero.rig.limbs[`leg${S}`], a = at(hero, l.lower).sub(at(hero, l.upper)), b = at(hero, l.end).sub(at(hero, l.lower)), side = new T.Vector3(1, 0, 0).applyQuaternion(hero.turnOf(l.upper));
      if (a.angleTo(b) * DEG > 12) back = Math.max(back, a.clone().cross(b).normalize().angleTo(side) * DEG);
    }
  }
  assert.ok(far < 25, `he follows a walk with the calm of the points: ${far.toFixed(1)}°`);
  assert.ok(back < 40, `a knee bends forward: ${back.toFixed(1)}°`);
});

test('the lowest of the body stands on the floor, and he goes aside with the picture', async () => {
  const it = await walker({ speed: 0 }), hero = await figure(), draft = new Draft(hero);
  it.perf.pose(0, it.doc, it.sources, false);
  const seen = points(it.perf), aside = { ...seen, flat: seen.flat.map(([x, y]) => [x + 0.5 * PX, y]) };
  settle(draft, seen);
  const x = at(hero, hero.rig.hips).x, low = Math.min(...['legL', 'legR'].map(l => at(hero, hero.rig.limbs[l].toe).y - hero.restWorld[hero.rig.limbs[l].toe].y));
  assert.ok(Math.abs(low) < 0.02, `on the floor: ${low.toFixed(3)}`);
  settle(draft, aside, 1);
  assert.ok(Math.abs(at(hero, hero.rig.hips).x - x - 0.5) < 0.08, `half a metre aside: ${(at(hero, hero.rig.hips).x - x).toFixed(2)}`);
});

test('a leap leaves the floor and comes back to it', async () => {
  const it = await walker({ speed: 0 }), hero = await figure(), draft = new Draft(hero);
  it.perf.pose(0, it.doc, it.sources, false);
  const seen = points(it.perf), up = { ...seen, flat: seen.flat.map(([x, y]) => [x, y - 0.4 * PX]) }, high = () => at(hero, hero.rig.hips).y;
  settle(draft, seen); const stands = high();
  for (let k = 0; k < 6; k += 1) draft.put(up, 1 + k / 30);
  assert.ok(high() - stands > 0.15, `in the air: ${(high() - stands).toFixed(2)}`);
  for (let k = 0; k < 20; k += 1) draft.put(seen, 1.2 + k / 30);
  assert.ok(Math.abs(high() - stands) < 0.03, 'and down again');
});

test('what the picture does not show hangs and does not stick out as at rest', async () => {
  const it = await walker({ speed: 0 }), hero = await figure();
  it.perf.pose(0, it.doc, it.sources, false);
  const seen = points(it.perf), sure = seen.sure.map((v, i) => (i >= 13 && i <= 22 ? 0 : v));
  settle(new Draft(hero), { ...seen, sure });
  for (const S of ['L', 'R']) { const l = hero.rig.limbs[`arm${S}`], d = at(hero, l.lower).sub(at(hero, l.upper)).normalize(); assert.ok(d.y < -0.95, `the arm hangs: ${d.y.toFixed(2)}`); }
});

/** The same pose from his left: what is ahead of him goes to the right of the picture. `mixed` — the reader takes his left for his right. */
function beside(perf, mixed) {
  const seen = points(perf), pair = i => (i > 10 ? (i % 2 ? i + 1 : i - 1) : i), size = 0.8;
  const flat = seen.world.map(([, , z], i) => [900 - z * PX * size, seen.flat[i][1] * size]);
  return { ...seen, flat: flat.map((_, i) => flat[mixed ? pair(i) : i]) };
}

test('the view from the side straightens a man the reader sees as stooping, whichever of his legs it calls left', async () => {
  for (const mixed of [false, true]) {
    const it = await walker({ speed: 1.3, ahead: 4 }), hero = await figure(), alone = await figure(), draft = new Draft(hero), guess = new Draft(alone), depth = new Depth();
    let far = 0, off = 0;
    for (let f = 0; f < 60; f += 1) {
      it.perf.pose(f / FPS, it.doc, it.sources, false);
      const seen = points(it.perf);  // the guess of one view: the trunk falls forward and the knees go with it
      const bent = { ...seen, world: seen.world.map(([x, y, z], i) => [x, y, z + (i <= 22 ? 0.45 * y : [25, 26].includes(i) ? -0.15 : 0)]) };
      draft.put(depth.next(bent, beside(it.perf, mixed)), f / FPS); guess.put(bent, f / FPS);
      if (f < 10) continue;
      for (const limb of ['armL', 'armR', 'legL', 'legR']) { far = Math.max(far, apart(it.perf, hero, limb)); off = Math.max(off, apart(it.perf, alone, limb)); }
    }
    const lean = perf => { const { armL, armR, legL, legR } = perf.rig.limbs, u = at(perf, armL.upper).add(at(perf, armR.upper)).sub(at(perf, legL.upper)).sub(at(perf, legR.upper)); return Math.atan2(u.dot(perf.front), u.y) * DEG; };
    assert.ok(Math.abs(lean(hero) - lean(it.perf)) < 4, `he is as straight as in the video: ${lean(hero).toFixed(1)}° and ${lean(it.perf).toFixed(1)}°`);
    assert.ok(lean(alone) - lean(it.perf) > 15, 'the guess alone stoops');
    assert.ok(far < 27 && far < off, `limbs with the view: ${far.toFixed(1)}°, without ${off.toFixed(1)}°`);
  }
});

test('without a view from the side the look stays as it was', async () => {
  const it = await walker({ speed: 0 });
  it.perf.pose(0, it.doc, it.sources, false);
  const seen = points(it.perf);
  assert.equal(new Depth().next(seen, null), seen);
  assert.equal(new Depth().next(null, seen), null);
});

test('a figure the reader does not know is told by limbs that breathe and hips that turn now here, now there', async () => {
  const it = await walker({ speed: 1.3 }), runs = change => [0, 0.6, 1.2].map(from => Array.from({ length: 10 }, (_, k) => { it.perf.pose(from + k / 12, it.doc, it.sources, false); return change(points(it.perf), k); }));
  assert.equal(known(runs(s => s)), true);
  const turned = (s, a) => ({ ...s, world: s.world.map(([x, y, z]) => [x * Math.cos(a) + z * Math.sin(a), y, z * Math.cos(a) - x * Math.sin(a)]) });
  assert.equal(known(runs((s, k) => turned(s, k * 0.5))), true, 'one who spins is a human all the same');
  const wild = (s, k) => turned({ ...s, world: s.world.map(([x, y, z], i) => [x, y * (1 + 0.5 * ((i * 7 + k * 5) % 4)), z]) }, k % 3 ? 0.2 : Math.PI);
  assert.equal(known(runs(wild)), false);
  assert.equal(known(runs((s, k) => (k % 2 ? s : null))), false, 'a figure lost every other time');
});

test('one who films himself is told what the picture lacks', async () => {
  const it = await walker({ speed: 0 });
  it.perf.pose(0, it.doc, it.sources, false);
  const seen = points(it.perf), without = list => ({ ...seen, sure: seen.sure.map((v, i) => (list.includes(i) ? 0.1 : v)) });
  assert.deepEqual(lacking(seen), []);
  assert.match(lacking(without([29, 30, 31, 32])).join(), /стоп/);
  assert.match(lacking({ ...seen, flat: seen.flat.map(([x, y]) => [x, y + 200]) }).join(), /стоп/);
  assert.match(lacking(null).join(), /Тела не видно/);
  assert.match(lacking({ ...seen, flat: seen.flat.map(([x, y]) => [W / 2 + (x - W / 2) * 0.2, H / 2 + (y - H / 2) * 0.2]) }).join(), /ближе/);
});

test('the bones over the picture: both sides differ, what is not seen is not drawn', () => {
  const inks = new Set(); let lines = 0;
  const g = { canvas: { width: W, height: H }, clearRect() {}, beginPath() {}, moveTo() {}, lineTo() { lines += 1; inks.add(g.strokeStyle); }, stroke() {}, arc() {}, fill() {} };
  const seen = { flat: Array.from({ length: 33 }, () => [1, 1]), sure: Array(33).fill(1) };
  drawBones(g, seen); assert.equal(inks.size, 3);
  lines = 0; drawBones(g, { ...seen, sure: Array(33).fill(0) }); assert.equal(lines, 0);
  drawBones(g, null); assert.equal(lines, 0);
});

test('that the whole body was in the picture is said only of a recording that was watched to its end', () => {
  assert.ok(watchedWhole(4.9, 5));
  assert.ok(!watchedWhole(0, 5), 'the reader had not come');
  assert.ok(!watchedWhole(3, 5), 'it came in the middle or broke off');
  assert.ok(!watchedWhole(0, 0));
});
