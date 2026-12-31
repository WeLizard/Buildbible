// The face on the bench: strengths of the shapes that make this very character look like the video, what the reader of
// the video sees on the character, and where the face is in the picture.
import test from 'node:test';
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { FACE_SHAPES, TOP, believable, fitFace, lidsMeet, measureShapes } from '../src/buildbible/extensions/motion_studio/ui/bench/facefit.mjs';
import { poses, seenShapes } from '../src/buildbible/extensions/motion_studio/ui/bench/facecards.mjs';
import { eachPicture, faceInside, faceItem, facePlace, frameAt, goodTrack, shapeTitle } from '../src/buildbible/extensions/motion_studio/ui/bench/faces.mjs';
import { moments } from '../src/buildbible/extensions/motion_studio/ui/bench/sheet.mjs';

const near = (a, b, e = 1e-3) => assert.ok(Math.abs(a - b) <= e, `${a} is not ${b}`);
const MOVES = ['brow_in_l', 'brow_in_r', 'brow_out_l', 'brow_out_r', 'lip_up', 'corner_l', 'corner_r', 'chin', 'curve', 'gap', 'wide'];

/** A face of single points: its places, and what the shapes do with them. The left of the character is +x. */
const POINTS = { lidL: [.4, 0, 0], lidR: [-.4, 0, 0], browInL: [.15, .3, 0], browInR: [-.15, .3, 0], browOutL: [.5, .25, 0], browOutR: [-.5, .25, 0], upper: [0, -.5, 0], lower: [0, -.55, 0], cornerL: [.3, -.52, 0], cornerR: [-.3, -.52, 0], chin: [0, -1, 0] };
const names = Object.keys(POINTS), position = Float32Array.from(names.flatMap(n => POINTS[n]));
const shape = moved => Float32Array.from(names.flatMap(n => moved[n] || [0, 0, 0]));
const pair = (name, l, r) => [[`${name}Left`, shape(l)], [`${name}Right`, shape(r)]];
const softFace = () => new Map([
  ['jawOpen', shape({ chin: [0, -.3, 0], lower: [0, -.25, 0] })],
  ['browInnerUp', shape({ browInL: [0, .1, 0], browInR: [0, .1, 0] })],
  ...pair('eyeBlink', { lidL: [0, -.05, 0] }, { lidR: [0, -.05, 0] }),
  ...pair('browDown', { browInL: [0, -.05, 0], browOutL: [0, -.02, 0] }, { browInR: [0, -.05, 0], browOutR: [0, -.02, 0] }),
  ...pair('browOuterUp', { browOutL: [0, .08, 0] }, { browOutR: [0, .08, 0] }),
  ...pair('mouthSmile', { cornerL: [.05, .1, 0] }, { cornerR: [-.05, .1, 0] }),
  ...pair('mouthFrown', { cornerL: [0, -.1, 0] }, { cornerR: [0, -.1, 0] }),
  ...pair('mouthUpperUp', { upper: [0, .05, 0] }, { upper: [0, .05, 0] }),
  ...pair('mouthLowerDown', { lower: [0, -.05, 0] }, { lower: [0, -.05, 0] }),
]);
const trackOf = (moves, scores = {}) => ({ fps: 24, n: 1, channels: FACE_SHAPES, data: FACE_SHAPES.map(c => scores[c] || 0), moves: { names: MOVES, data: MOVES.map(m => moves[m] || 0) } });
const of = (track, c) => track.data[track.channels.indexOf(c)];

test('the surface of a face tells itself where its brows and lips are', () => {
  const m = measureShapes(position, softFace());
  near(m.scale, .8); near(m.width, .6);
  near(m.change.get('browDownLeft').brow_in_l, -.05 / .8); near(m.change.get('browDownLeft').brow_in_r, 0);
  near(m.change.get('jawOpen').gap, .25 / .8); near(m.change.get('jawOpen').chin, -.3 / .8);
  near(m.change.get('mouthSmileLeft').wide, .05 / .8);
  const few = softFace(); few.delete('mouthFrownLeft');
  assert.equal(measureShapes(position, few), null);
});

test('a soft face is pushed as far as the brows of the video went, and not farther than a face bears', () => {
  const m = measureShapes(position, softFace());
  const { track, short } = fitFace(trackOf({ brow_in_l: -.1, brow_in_r: -.1, brow_out_l: -.04, brow_out_r: -.04 }, { browDownLeft: 1, browDownRight: 1 }), m);
  near(of(track, 'browDownLeft'), 1.6, .15);  // at its full strength the shape goes .0625 of the way
  assert.ok((short.get('brow_in_l') || 0) < .15);
  const far = fitFace(trackOf({ brow_in_l: -.5, brow_in_r: -.5, brow_out_l: -.2, brow_out_r: -.2 }), m);
  assert.ok(of(far.track, 'browDownLeft') <= TOP + 1e-6);
  assert.ok(far.short.get('brow_in_l') > .5);  // and it is told that the character cannot
});

test('teeth bared over a shut jaw stay shut, an open mouth opens', () => {
  const m = measureShapes(position, softFace());
  const bared = fitFace(trackOf({ gap: .12, curve: -.02 }, { mouthUpperUpLeft: .8, mouthUpperUpRight: .8 }), m).track;
  assert.ok(of(bared, 'jawOpen') < .15 && of(bared, 'mouthUpperUpLeft') + of(bared, 'mouthLowerDownLeft') > .5);
  const open = fitFace(trackOf({ gap: .3, chin: -.36 }, { jawOpen: .3 }), m).track;
  assert.ok(of(open, 'jawOpen') > .8);
});

test('lips that touch in the video touch on the character, even where the reader sees no slit', () => {
  const surface = measureShapes(position, softFace());
  // to the reader the raised upper lip only bends the mouth: it does not see that the lips have parted
  const seen = { change: new Map([...surface.change].map(([c, m]) => [c, c.startsWith('mouthUpperUp') ? { ...m, gap: 0, curve: -.04 } : m])) };
  const slit = track => [...surface.change].reduce((s, [c, m]) => s + (of(track, c) || 0) * m.slit, 0), grim = { curve: -.12, corner_l: -.05, corner_r: -.05 };
  const before = fitFace(trackOf(grim), seen).track, after = fitFace(trackOf(grim), seen, surface).track;
  assert.ok(slit(before) > .02, `щель ${slit(before)}`); assert.ok(slit(after) < 1e-3, `щель ${slit(after)}`);
  assert.ok(of(after, 'mouthFrownLeft') >= of(before, 'mouthFrownLeft'));  // and the mouth is bent by what can bend it shut
  // the chin of the video went down a little under lips that touch: they touch here too
  const low = [trackOf({ ...grim, chin: -.1 }, { jawOpen: .2 }), seen], ajar = fitFace(...low, surface).track;
  const jaw = track => of(track, 'jawOpen') * surface.change.get('jawOpen').slit;  // the part of the slit that is the jaw's own
  assert.ok(jaw(fitFace(...low).track) > 5e-3, `щель от челюсти ${jaw(fitFace(...low).track)}`); assert.ok(slit(ajar) < 1e-3, `щель ${slit(ajar)}`);
  // a mouth that is open in the video is not touched
  const wide = { gap: .12, curve: -.02 };
  assert.deepEqual(fitFace(trackOf(wide), seen, surface).track.data, fitFace(trackOf(wide), seen).track.data);
});

test('a lowered brow has shut a part of the eye: the blink goes only the rest of the way', () => {
  const heavy = () => {
    const face = softFace();  // this brow brings the lid down with it, and a raised one holds it up
    for (const [c, d] of pair('browDown', { lidL: [0, -.01, 0], browInL: [0, -.05, 0] }, { lidR: [0, -.01, 0], browInR: [0, -.05, 0] })) face.set(c, d);
    for (const [c, d] of pair('browOuterUp', { lidL: [0, .01, 0], browOutL: [0, .08, 0] }, { lidR: [0, .01, 0], browOutR: [0, .08, 0] })) face.set(c, d);
    return measureShapes(position, face);
  };
  const m = heavy();
  near(m.change.get('eyeBlinkLeft').lid_l, 1); near(m.change.get('eyeBlinkLeft').lid_r, 0); near(m.change.get('browDownLeft').lid_l, .2);
  const calm = lidsMeet(m, () => 0);
  near(calm.eyeBlinkLeft, 1); near(calm.eyeBlinkRight, 1);
  const angry = lidsMeet(m, c => (c === 'browDownLeft' ? 1.5 : c.startsWith('eyeBlink') ? 1 : 0));  // the blink itself is not counted
  near(angry.eyeBlinkLeft, .7); near(angry.eyeBlinkRight, 1);
  near(lidsMeet(m, c => (c === 'browOuterUpLeft' ? .5 : 0)).eyeBlinkLeft, 1.1);
  near(lidsMeet(m, c => (c === 'browOuterUpLeft' ? 3 : 0)).eyeBlinkLeft, 1.15);  // a lid does not go past what it bears
  near(lidsMeet(m, c => (c === 'browDownLeft' ? 9 : 0)).eyeBlinkLeft, 0);
  // and so it is in a track: the lids of a furious face meet and do not go past one another
  const { track } = fitFace(trackOf({ brow_in_l: -.09, brow_in_r: -.09 }, { browDownLeft: 1, browDownRight: 1, eyeBlinkLeft: 1, eyeBlinkRight: 1 }), m, m);
  const down = ['Left', 'Right'].map(s => [...m.change].reduce((sum, [c, v]) => sum + (of(track, c) || 0) * v[s === 'Left' ? 'lid_l' : 'lid_r'], 0));
  assert.ok(of(track, 'browDownLeft') > 1 && of(track, 'eyeBlinkLeft') < .85, `моргание ${of(track, 'eyeBlinkLeft')}`);
  near(down[0], 1); near(down[1], 1);
});

test('a sad brow falls outside although no shape does that', () => {
  const m = measureShapes(position, softFace());
  const { track } = fitFace(trackOf({ brow_in_l: .06, brow_in_r: .06, brow_out_l: -.06, brow_out_r: -.06 }), m);
  assert.ok(of(track, 'browOuterUpLeft') < -.3 && of(track, 'browInnerUp') > .3);
});

test('a mouth turned down in the video is turned down on a character that smiles at rest', () => {
  const plain = measureShapes(position, softFace()), names = MOVES.indexOf('curve');
  const video = trackOf({ curve: -.06, corner_l: -.06, corner_r: -.06 }); video.moves.rest = MOVES.map((_, i) => (i === names ? .02 : 0));
  const kind = { ...plain, rest: Object.fromEntries(MOVES.map(m => [m, m === 'curve' ? .08 : 0])) };
  assert.ok(of(fitFace(video, kind).track, 'mouthFrownLeft') > of(fitFace(video, plain).track, 'mouthFrownLeft') + .1);
});

test('a wide mouth is not stretched by as much as a small one grew in the video', () => {
  const plain = measureShapes(position, softFace()), at = MOVES.indexOf('wide'), smile = face => of(face.track, 'mouthSmileLeft');
  const video = trackOf({ wide: .3 }); video.moves.rest = MOVES.map((_, i) => (i === at ? .5 : 0));
  const mouth = wide => ({ ...plain, rest: Object.fromEntries(MOVES.map(m => [m, m === 'wide' ? wide : 0])) });
  const like = smile(fitFace(video, mouth(.5))), wide = smile(fitFace(video, mouth(.8))), small = smile(fitFace(video, mouth(.3)));
  assert.ok(wide < like * .8, `широкий ${wide}, такой же ${like}`);
  assert.equal(small, like);  // and a smaller one is not torn wider than the video asks
});

test('what a person has put by hand is played as strong as it was put', () => {
  const m = measureShapes(position, softFace()), bare = trackOf({ gap: .3, chin: -.36 }, { jawOpen: .3 }), put = trackOf({ gap: .3, chin: -.36 }, { jawOpen: .3, browInnerUp: .4 });
  put.hand = { names: ['browInnerUp'], data: [.4] };
  const own = fitFace(bare, m).track, both = fitFace(put, m).track;
  near(of(both, 'browInnerUp'), of(own, 'browInnerUp') + .4); near(of(both, 'jawOpen'), of(own, 'jawOpen'));
});

test('a track without measurements plays as it is', () => {
  const track = { fps: 24, n: 1, channels: FACE_SHAPES, data: FACE_SHAPES.map(() => .5) };
  assert.equal(fitFace(track, measureShapes(position, softFace())).track, track);
  assert.equal(fitFace(trackOf({}), null).short.size, 0);
});

test('a grim mouth does not get a grin that pulls against it', () => {
  // numbers of a real face: its smile hardly bends the mouth in the eyes of the reader, so the fit used to mix both
  const both = (name, own) => [`${name}Left`, `${name}Right`].map(c => [c, own]);
  const change = new Map([['jawOpen', { chin: -.18, gap: .18, corner_l: -.12, corner_r: -.14, brow_in_l: 0, brow_in_r: 0, brow_out_l: 0, brow_out_r: 0, lip_up: .04, curve: 0, wide: -.02 }],
    ...both('mouthSmile', { corner_l: .055, corner_r: .05, lip_up: -.02, chin: .025, curve: 0, gap: 0, wide: -.045 }),
    ...both('mouthFrown', { corner_l: -.037, corner_r: -.043, lip_up: 0, chin: -.01, curve: -.03, gap: 0, wide: -.017 }),
    ...both('browDown', { brow_in_l: -.035, brow_in_r: -.035, brow_out_l: -.02, brow_out_r: -.015, curve: -.007 })]);
  const channels = [...change.keys()], own = c => (c.startsWith('mouthFrown') ? .77 : c.startsWith('browDown') ? 1 : 0);
  for (const [c, m] of change) change.set(c, Object.fromEntries(MOVES.map(n => [n, m[n] || 0])));
  const moves = { names: MOVES, data: MOVES.map(m => ({ brow_in_l: -.14, brow_in_r: -.14, brow_out_l: -.04, brow_out_r: -.045, lip_up: -.02, corner_l: .01, corner_r: .01, chin: .087, curve: -.08, wide: -.15 }[m] || 0)) };
  const out = fitFace({ channels, n: 1, fps: 24, data: channels.map(own), moves }, { change }).track, at = c => out.data[channels.indexOf(c)];
  assert.ok(at('mouthSmileLeft') < .25 && at('mouthSmileRight') < .25, `улыбка ${at('mouthSmileLeft')}`);
  assert.ok(at('mouthFrownLeft') > .6, `хмурость ${at('mouthFrownLeft')}`);
});

test('shapes of two sides are photographed together and told apart again', () => {
  const list = poses(c => c !== 'mouthPucker');
  assert.ok(!list.some(p => p.name === 'mouthPucker' || p.name.endsWith('Right')));
  const brow = list.find(p => p.name === 'browDownLeft');
  assert.deepEqual(brow.shapes, { browDownLeft: brow.v, browDownRight: brow.v });
  const row = (o = {}) => MOVES.map(m => o[m] || 0);
  const answer = { names: MOVES, rest: row({ curve: .07 }), change: { browDownLeft: row({ brow_in_l: -.09, brow_in_r: -.06 }), mouthFrownLeft: row({ corner_l: -.1, corner_r: -.1, curve: -.12 }), jawOpen: row({ gap: .1 }) } };
  const seen = seenShapes(answer, list);
  near(seen.change.get('browDownLeft').brow_in_l, -.09 / brow.v); assert.equal(seen.change.get('browDownLeft').brow_in_r, 0);
  near(seen.change.get('browDownRight').brow_in_r, -.06 / brow.v);
  near(seen.change.get('mouthFrownLeft').curve, -.06 / list.find(p => p.name === 'mouthFrownLeft').v);
  near(seen.change.get('jawOpen').gap, .1 / list.find(p => p.name === 'jawOpen').v);
  near(seen.rest.curve, .07);
  delete answer.change.jawOpen;
  assert.equal(seenShapes(answer, list), null);  // the reader does not see this face: the surface tells instead
});

test('a reader that takes something else for the mouth of this face is not believed', () => {
  const surface = measureShapes(position, softFace());
  const seen = (jaw, smile, frown) => ({ change: new Map([['jawOpen', jaw], ['mouthSmileLeft', smile], ['mouthSmileRight', smile], ['mouthFrownLeft', frown], ['mouthFrownRight', frown]]) });
  const dim = seen({ gap: .09, chin: -.1, wide: -.01 }, { curve: .012, corner_l: .03, wide: -.07 }, { curve: -.04, corner_l: -.07, wide: -.04 });
  assert.equal(believable(dim, surface), true);    // it sees a third of what there is, and a smile a little wrong
  const lost = seen({ gap: -.003, chin: -.09, wide: -.17, curve: -.08 }, { curve: -.013, corner_l: .03, wide: -.09 }, { curve: -.03, corner_l: -.07, gap: -.004 });
  assert.equal(believable(lost, surface), false);  // a jaw that opens and does not part the lips
  assert.equal(believable(seen({}, {}, {}), surface), false);
});

test('the face of a clip: a track that can be played, its place in the picture', () => {
  assert.equal(goodTrack({ channels: ['a'], data: [], fps: 24 }), null);
  assert.equal(goodTrack({ channels: ['a', 'b'], data: [1, 2, 3, 4], fps: 24 }).n, 2);
  assert.equal(faceInside({ userData: {} }), null);
  const track = goodTrack({ channels: ['a'], data: [0, 0, 0], fps: 24, at: [.2, .1, .1, .3, .1, .1, 0, 0, 0] });
  assert.deepEqual(facePlace(track, 1), { x: .3, y: .1, side: .1, seen: true });
  assert.deepEqual(facePlace(track, 2), { x: .3, y: .1, side: .1, seen: false });
  assert.equal(facePlace({ n: 3 }, 0), null);
  assert.equal(faceItem({ inside: true }, track, 10).len, 3 / 24);
});

test('the face is cut out of a video by the picture that is shown, once for each', () => {
  // the clock of a player is already at the next picture while the last one still stands
  const heard = {}, asked = [], video = { readyState: 4, currentTime: 0, addEventListener: (name, call) => { heard[name] = call; }, requestVideoFrameCallback: call => asked.push(call) };
  const track = { fps: 24 }, drawn = [], again = eachPicture(video, t => drawn.push(frameAt(track, t)));
  again();
  assert.deepEqual(drawn, []);  // nothing is shown yet
  for (const [picture, clock] of [[0, .035], [1, .081], [2, .13]]) { video.currentTime = clock; asked.shift()(0, { mediaTime: Math.round(picture / 24 * 1e6) / 1e6 }); }
  assert.deepEqual(drawn, [0, 1, 2]); assert.equal(asked.length, 1);
  again();
  assert.deepEqual(drawn, [0, 1, 2, 2]);  // the same picture anew, whatever the clock says
  heard.emptied(); again();
  assert.equal(drawn.length, 4);  // another video is being opened: the old moment is not of it
});

test('a browser that does not tell which picture it shows is looked at all the time', () => {
  const next = [], was = globalThis.requestAnimationFrame, old = { readyState: 1, currentTime: 0 }, drawn = [];
  globalThis.requestAnimationFrame = call => next.push(call);
  try {
    const again = eachPicture(old, t => drawn.push(t));
    assert.deepEqual(drawn, []);  // the video is not read yet
    Object.assign(old, { readyState: 4, currentTime: .5 }); next.shift()(); next.shift()();
    assert.deepEqual(drawn, [.5]);  // the same moment is not drawn twice
    old.currentTime = .6; next.shift()(); again();
    assert.deepEqual(drawn, [.5, .6, .6]);
  } finally { globalThis.requestAnimationFrame = was; }
});

test('times kept in whole milliseconds do not put the face one picture back', () => {
  for (const fps of [24, 25, 30, 50, 60]) for (let k = 0; k < 600; k += 1) assert.equal(frameAt({ fps }, Math.floor(k / fps * 1000) / 1000), k, `${fps} ${k}`);
});

test('the moments of a sheet go from the first frame to the last', () => {
  assert.deepEqual(moments(4, 5), [0, 1, 2, 3, 4]);
  assert.deepEqual(moments(4, 1), [0]);
});

test('the common shapes are named in words, the own ones of a character stay as the file calls them', () => {
  const face = readFileSync(new URL('../src/buildbible/extensions/media_workbench/face_track.py', import.meta.url), 'utf8');
  const common = [.../ARKIT = \[([\s\S]*?)\]/.exec(face)[1].matchAll(/"(\w+)"/g)].map(m => m[1]);
  assert.equal(common.length, 52);
  const titles = common.map(shapeTitle);
  titles.forEach((t, i) => assert.match(t, /^[А-Яё ,а-я]+$/, common[i]));
  assert.equal(new Set(titles).size, 52);
  assert.equal(shapeTitle('eyeBlink_L'), shapeTitle('eyeBlinkLeft'));
  assert.equal(shapeTitle('earFold_L'), 'earFold_L');
});
