import assert from 'node:assert/strict';
import test from 'node:test';

import {
  characterKey, dossierCharacters, makeVoiceHandoff, pinDossierSource, readVoiceHandoff, verifyVoiceAudio, voiceAddress, voiceFits, voicePath, voiceScenePath,
} from '../src/buildbible/extensions/motion_studio/ui/bench/voice-handoff.mjs';

const sha = 'a'.repeat(64), other = 'ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb', thing = 'd-' + 'd'.repeat(24);
const model = { thing, root: 'product', path: 'actors/rig.glb', sha, title: 'Герой', role: 'rig', state: 'source' };
const file = { path: 'product:actors/rig.glb', sha, state: 'source', role: 'rig' };
const card = { kind: 'character', thing, name: model.title, roles: { rig: { source: [file] } } };

const args = {
  take: { id: 'take-2', ref: 'voice@' + other, title: 'Второй дубль' },
  track: { channels: ['jawOpen', 'eyeBlinkLeft'], fps: 60, n: 60, data: Array.from({ length: 60 }, () => [.7, 0]).flat(),
    sound: 'data:audio/wav;base64,YQ==' },
  at: .2, from: .1, len: .75, cursor: .36,
};

test('a take retains its source seconds, sound and the compatible names', () => {
  const track = makeVoiceHandoff('test', model, ['jawOpen'], args), voice = track.buildbible_voice;
  assert.equal(voice.take.ref, args.take.ref);
  assert.equal(voice.character.sha, sha);
  assert.equal(voice.len, .75);
  assert.equal(voice.at, .2);
  assert.equal(voice.from, .1);
  assert.equal(voice.cursor, .36);
  assert.equal(track.sound, args.track.sound);
  assert.deepEqual(track.data, args.track.data);
  assert.deepEqual(voice.matched, ['jawOpen']);
  assert.ok(voiceFits(track, { shapesOf: c => c === 'jawOpen' ? [1] : [] }));
  assert.ok(!voiceFits(track, { shapesOf: () => [1] }));
  assert.throws(() => readVoiceHandoff(track, 'elsewhere'), /другому проекту/);
});

test('missing audio and mismatched channels or trim cannot be sent', () => {
  const send = edits => makeVoiceHandoff('test', model, ['jawOpen'], { ...args, ...edits });
  assert.throws(() => send({ len: 1 }), /края дубля/);
  assert.throws(() => send({ take: { id: 't2' } }), /сохрани/);
  assert.throws(() => send({ track: { ...args.track, sound: 'https://example.test/recording.wav' } }), /приложить звук/);
  assert.throws(() => send({ track: { ...args.track, data: [1, 0, 0] } }), /отсчётов ARKit/);
  assert.throws(() => send({ track: { ...args.track, channels: ['jawOpen', 'jawOpen'] } }), /отсчётов ARKit/);
});

test('only explicit live character files in Dossier are offered; pinned source differences block reopening', () => {
  const bare = { ...file, sha: '' };
  const draft = { ...card, roles: { rig: { source: [bare], outdated: [{ ...file, path: 'product:old.glb' }] } } };
  const choices = dossierCharacters({ schema: 'buildbible.resources/1', resources: [
    draft, { ...card, kind: 'prop' }, { ...card, missing: true }, { ...card, temporary: true },
  ] });
  assert.equal(choices.length, 1);
  assert.equal(choices[0].sha, '');
  const reply = { thing, template: { kind: 'character' }, sources: [file] };
  const pinned = pinDossierSource(reply, choices[0]);
  assert.equal(pinned.key, characterKey(model));
  assert.throws(() => pinDossierSource(reply, choices[0], other), /изменился/);
  assert.throws(() => pinDossierSource({ ...reply, thing: 't-abfc0110' }, choices[0]), /карточкой/);
});

test('the route consumes the project-local immutable file only', () => {
  const path = voiceAddress('a-voice@' + sha);
  assert.ok(voicePath('companion', path));
  assert.ok(!voicePath('product', path));
  assert.ok(!voicePath('companion', 'assets/../revs/' + sha + '/voice-to-motion.json'));
  assert.ok(!voicePath('companion', path.replace('voice-to-motion', 'arbitrary')));
  assert.throws(() => voiceAddress('asset@' + sha + '@extra'));
});


test('the sound bytes must be the exact revision of the selected take', async () => {
  const track = makeVoiceHandoff('test', model, ['jawOpen'], args);
  await verifyVoiceAudio(track);
  await assert.rejects(verifyVoiceAudio({ ...track, sound: 'data:audio/wav;base64,Yg==' }), /отличается/);
});

test('a saved scene can only be opened by its companion revision path', () => {
  const valid = 'assets/voice-scene-test/revs/' + sha + '/voice-scene-Реплика.json';
  assert.ok(voiceScenePath(valid));
  assert.ok(!voiceScenePath(valid.replace('assets/', 'product:assets/')));
  assert.ok(!voiceScenePath(valid.replace('voice-scene-test', 'voice-scene-../bad')));
  assert.ok(!voiceScenePath(valid.replace(sha, 'latest')));
  assert.ok(!voiceScenePath(valid + '?open=x'));
});
