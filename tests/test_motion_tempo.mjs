// The tempo of a stretch: the clip that goes out is faster or slower there, everything else of the movement stays as it was.
import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, figure, laid, walker } from './motion_man.mjs';
import { badTempo, offVideo, onVideo, outTime, paceAt, setPace, videoTimes } from '../src/buildbible/extensions/motion_studio/ui/bench/tempo.mjs';
const { bake, inVideo, inspect, lengthOf } = await import('../src/buildbible/extensions/motion_studio/ui/bench/take.mjs');

const near = (a, b, e = 1e-3) => assert.ok(Math.abs(a - b) <= e, `${a} is not ${b}`);

test('with no word of the tempo the clip goes as it was made', () => {
  const time = outTime({}, 0.5, 3);
  near(time.long, 2.5); near(time.at(1), 1.5); near(time.at(9), 3);
  assert.equal(paceAt({ tempo: [] }, 1, [0, 3]), 1);
});

test('a stretch twice as fast takes half its time but for its soft edges, and the time never goes back or jumps', () => {
  const doc = {};
  setPace(doc, 1, 3, 2);
  const time = outTime(doc, 0, 4);
  assert.ok(time.long > 3 && time.long < 3.25, `${time.long}`);
  assert.deepEqual([0.5, 2, 3.5].map(t => paceAt(doc, t, [0, 4])), [1, 2, 1]);
  let was = 0, pace = 1;
  for (let u = 1 / FPS; u <= time.long; u += 1 / FPS) {
    const t = time.at(u), now = (t - was) * FPS;
    assert.ok(now > 0.95 && now < 2.05 && Math.abs(now - pace) < 0.4, `${u}: the pace ${pace} → ${now}`);
    was = t; pace = now;
  }
  near(time.at(time.long), 4);
});

test('a stretch that begins or ends with the clip has its pace from the very first frame', () => {
  const doc = { tempo: [{ from: 0, to: 1, rate: 2 }] };
  assert.equal(paceAt(doc, 0, [0, 3]), 2);
  assert.equal(paceAt(doc, 0.5, [0.5, 3]), 2);
  assert.ok(paceAt(doc, 0.999, [0, 3]) < 1.01);
  near(outTime({ tempo: [{ from: 0, to: 3, rate: 1.5 }] }, 0, 3).long, 2);
});

test('the last word about a stretch counts, the rest of the older one stays', () => {
  const doc = {};
  setPace(doc, 0, 3, 2); setPace(doc, 1, 2, 0.5);
  assert.deepEqual(doc.tempo, [{ from: 0, to: 1, rate: 2 }, { from: 1, to: 2, rate: 0.5 }, { from: 2, to: 3, rate: 2 }]);
  setPace(doc, 0, 2, 1);
  assert.deepEqual(doc.tempo, [{ from: 2, to: 3, rate: 2 }]);
  setPace(doc, 2, 3, 1);
  assert.deepEqual(doc.tempo, []);
});

test('a tempo written by hand is told what is wrong with it', () => {
  assert.equal(badTempo([{ from: 0, to: 1, rate: 1.5 }], 3), '');
  assert.match(badTempo({}, 3), /список отрезков/);
  assert.match(badTempo([{ from: 2, to: 1, rate: 1.5 }], 3), /не лежит в движении/);
  assert.match(badTempo([{ from: 0, to: 1, rate: 0 }], 3), /rate 0/);
});

test('a walk made faster in its middle goes out shorter by the same places, frame after frame', async () => {
  const it = await walker({}), long = lengthOf(it), hips = it.perf.names[it.perf.rig.hips], where = made => made.baked.tracks.find(t => t.name === hips).translation;
  const was = bake(it), before = where(was), high = it.perf.rest[it.perf.rig.hips].p.length();  // in the units of his own file
  it.doc.tempo = [{ from: 1, to: 3, rate: 1.6 }];
  const made = bake(it), after = where(made), time = outTime(it.doc, 0, long);
  assert.equal(made.baked.times.length, Math.round(time.long * FPS) + 1);
  assert.ok(made.baked.times.length < was.baked.times.length - 15);
  assert.equal(made.keepFrom, null, 'the clip of the file is not handed out untouched');
  for (const f of [0, 20, 45, made.baked.times.length - 1]) {
    const t = time.at(f / FPS), a = Math.min(before.length / 3 - 1, Math.floor(t * FPS)), b = Math.min(before.length / 3 - 1, a + 1), x = t * FPS - a;
    for (let c = 0; c < 3; c += 1) near(after[f * 3 + c], before[a * 3 + c] * (1 - x) + before[b * 3 + c] * x, 0.002 * high);
  }
});

/** A man who stands and turns his forearm by `angle` degrees in `frames` frames, a second and a half from the start. */
async function turning(angle, frames) {
  const perf = await figure(), long = 3, times = Array.from({ length: long * FPS + 1 }, (_, f) => f / FPS), arm = perf.rig.limbs.armR.lower, bend = new T.Quaternion();
  const share = f => Math.min(1, Math.max(0, (f - 1.5 * FPS) / frames)), axis = new T.Vector3(0, 0, 1);
  return laid(perf, long, perf.bones.map((b, i) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, times,
    times.flatMap((_, f) => (i === arm ? perf.rest[i].q.clone().multiply(bend.setFromAxisAngle(axis, share(f) * angle * Math.PI / 180)) : perf.rest[i].q).toArray()))));
}
const jerks = it => inspect(it).filter(m => m.kind === 'jump');

test('a turn that was smooth is a jerk when its stretch goes four times as fast, and is told where it is in the movement', async () => {
  const it = await turning(48, 4);
  assert.deepEqual(jerks(it), [], 'twelve degrees a frame, four frames long');
  it.doc.tempo = [{ from: 1, to: 2.2, rate: 4 }];
  const [jerk, ...more] = jerks(it);
  assert.equal(more.length, 0); assert.ok(jerk.value > 24, `${jerk.value}° in one frame of the clip`);
  assert.ok(jerk.from > 1.35 && jerk.to < 1.8, `at ${jerk.from}–${jerk.to} s of the movement`);
  it.doc.range = [2.3, 3];
  assert.deepEqual(jerks(it), [], 'the clip begins after it');
});

test('a jerk is gone when its stretch goes slowly enough', async () => {
  const it = await turning(30, 1);
  assert.equal(jerks(it).length, 1);
  it.doc.tempo = [{ from: 1, to: 2.2, rate: 0.25 }];
  assert.deepEqual(jerks(it), []);
});

/** The clip that goes out, laid on a man as a movement of its own. */
async function gone(it) {
  const out = outTime(it.doc, 0, lengthOf(it)), n = Math.round(out.long * FPS), times = Array.from({ length: n + 1 }, (_, f) => f / FPS), { perf } = it, hips = perf.bones[perf.rig.hips];
  const place = [], rows = perf.bones.map(() => []);
  for (const t of times) { perf.pose(out.at(t), it.doc, it.sources, false); place.push(...hips.position.toArray()); perf.bones.forEach((b, i) => rows[i].push(...b.quaternion.toArray())); }
  const next = await figure();
  return [out, laid(next, n / FPS, [new T.VectorKeyframeTrack(`${hips.name}.position`, times, place), ...next.bones.map((b, i) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, times, rows[i]))])];
}

test('jerks and slides are told of a movement with a new pace as they would be told of the clip made of it', async () => {
  let told = 0;
  for (const rate of [0.5, 1.3, 1.6, 2.5]) {
    const it = await walker({}); it.doc.tempo = [{ from: 1, to: 3, rate }];
    const own = list => list.filter(m => ['jump', 'slide', 'hang'].includes(m.kind)), here = own(inspect(it)), [out, clip] = await gone(it), there = own(inspect(clip));
    assert.deepEqual(here.map(m => `${m.kind} ${m.bone}`), there.map(m => `${m.kind} ${m.bone}`), `${rate} times as fast`);
    here.forEach((m, i) => { near(m.from, out.at(there[i].from), 0.05); near(m.value, there[i].value, 0.05 * there[i].value); });
    told += here.length;
  }
  assert.ok(told > 0, 'there was something to tell');
});

test('a clip that was cut and has another pace knows its video moment by moment', () => {
  const doc = { tempo: [{ from: 2, to: 3, rate: 2 }] }, out = outTime(doc, 1, 4), times = videoTimes(doc, 1, 4, t => t + 0.5);
  assert.deepEqual(times[0], [0, 1.5]); near(times.at(-1)[0], out.long); near(times.at(-1)[1], 4.5);
  assert.ok(times.length < 25, `${times.length} moments: only those where the pace changes`);
  for (let u = 0; u <= out.long; u += 0.05) {
    near(onVideo(times, u), out.at(u) + 0.5, 5e-3);
    near(onVideo(offVideo(times), onVideo(times, u)), u, 1e-6);
  }
  near(onVideo(times, -0.5), 1); near(onVideo(times, out.long + 1), 5.5);
  assert.deepEqual(videoTimes({}, 1, 4, t => t), [[0, 1], [3, 4]], 'cut only: a straight line');
  assert.equal(onVideo(null, 0.7), 0.7);
});

test('a finished clip leads to its video, and one made of it leads there too', async () => {
  const it = await walker({}), long = lengthOf(it);
  assert.equal(inVideo(it), null);
  assert.equal(bake(it).notes.video_times, undefined, 'a movement that came from no video says nothing of one');
  it.videoStart = 2;
  near(inVideo(it)(1), 3);
  it.doc.range = [0.5, long]; it.doc.tempo = [{ from: 1, to: 2, rate: 0.5 }];
  const out = outTime(it.doc, 0.5, long), made = bake(it), of = t => onVideo(made.notes.video_times, t);
  for (const u of [0, 0.7, 1.5, out.long]) near(of(u), out.at(u) + 2, 5e-3);
  // the second one is made of the first: cut once more
  const next = { doc: { range: [1, 2] }, videoTimes: made.notes.video_times, videoStart: null }, twice = videoTimes(next.doc, 1, 2, inVideo(next));
  near(onVideo(twice, 0), of(1), 5e-3); near(onVideo(twice, 1), of(2), 5e-3);
  next.doc.video = { offset: 0.25 };
  near(inVideo(next)(0), of(0) + 0.25, 1e-6);
});
