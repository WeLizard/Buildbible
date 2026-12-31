import assert from 'node:assert/strict';
import test from 'node:test';

import { faceTrackFromRows, wavFromAudioBuffer } from '../src/buildbible/extensions/sound_studio/ui/record.mjs';
import * as faceCore from '../src/buildbible/extensions/motion_studio/ui/bench/facelive.mjs';

class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.listeners = {}; this.hidden = false; this.disabled = false; this.checked = false; this.textContent = ''; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute() {}
  removeAttribute() {}
  addEventListener(name, fn) { this.listeners[name] = fn; }
  removeEventListener(name) { delete this.listeners[name]; }
  fire(name) { this.listeners[name]?.({ target: this }); }
  play() { return Promise.resolve(); }
}
const flush = async () => { for (let i = 0; i < 8; i += 1) await Promise.resolve(); };
function globals(getUserMedia) {
  const prior = ['document', 'navigator', 'MediaRecorder'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]);
  const listeners = {};
  globalThis.document = { visibilityState: 'visible', createElement: tag => new Element(tag), createTextNode: text => ({ text }), addEventListener: (name, fn) => { listeners[name] = fn; }, removeEventListener: name => { delete listeners[name]; } };
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { mediaDevices: { getUserMedia } } });
  class Recorder {
    static isTypeSupported() { return false; }
    constructor() { this.state = 'inactive'; this.mimeType = 'audio/webm'; }
    start() { this.state = 'recording'; queueMicrotask(() => this.onstart?.()); }
    stop() { this.state = 'inactive'; queueMicrotask(() => this.onstop?.()); }
  }
  globalThis.MediaRecorder = Recorder;
  return { listeners, restore() { for (const [key, descriptor] of prior) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key]; } } };
}
const streamWith = track => ({ getTracks: () => [track] });

test('a decoded mono capture becomes a valid 16-bit PCM WAV', async () => {
  const wav = wavFromAudioBuffer({ numberOfChannels: 1, sampleRate: 16000, length: 3, getChannelData: () => new Float32Array([-1, 0, 1]) });
  assert.equal(wav.type, 'audio/wav');
  const bytes = new DataView(await wav.arrayBuffer());
  assert.equal(String.fromCharCode(...new Uint8Array(await wav.arrayBuffer()).slice(0, 4)), 'RIFF');
  assert.equal(bytes.getUint32(24, true), 16000);
  assert.equal(bytes.getUint16(22, true), 1);
  assert.equal(bytes.getInt16(44, true), -32768);
  assert.equal(bytes.getInt16(46, true), 0);
  assert.equal(bytes.getInt16(48, true), 32767);
});

test('a camera capture produces the flat 52-channel face track used by Motion Studio', () => {
  const channels = Array.from({ length: 52 }, (_, i) => `shape${i}`);
  const row = { ok: 1, s: Array(52).fill(0), h: [0, 0, 0], g: [1, 1, 1, 0, 1, 0], p: Array(40).fill(0), at: [0.5, 0.5, 0.7] };
  const rows = Array.from({ length: 31 }, (_, i) => ({ t: i / 30, ...row }));
  const calm = { s: [...row.s], h: [...row.h], g: [...row.g], p: [...row.p] };
  const track = faceTrackFromRows(rows, channels, calm, 1, 30, faceCore);
  assert.equal(track.fps, 30);
  assert.equal(track.n, 30);
  assert.equal(track.channels.length, 52);
  assert.equal(track.data.length, 30 * 52);
  assert.equal(track.head.length, 30 * 3);
  assert.equal(track.moves.names.length, 11);
  assert.equal(track.moves.data.length, 30 * 11);
  assert.equal(track.face_found, 1);
  assert.deepEqual(track.unseen, []);
});

test('a missing face is represented as a gap and an unusable neutral track is omitted', () => {
  const channels = Array.from({ length: 52 }, (_, i) => `shape${i}`);
  assert.equal(faceTrackFromRows([], channels, null, 1, 30, faceCore), null);
  const row = { ok: 1, s: Array(52).fill(0), h: [0, 0, 0], g: [1, 1, 1, 0, 1, 0], p: Array(40).fill(0), at: [0.5, 0.5, 0.7] };
  const calm = { s: [...row.s], h: [...row.h], g: [...row.g], p: [...row.p] };
  const track = faceTrackFromRows([{ t: 0, ...row }, { t: 1, ok: 0 }], channels, calm, 1, 30, faceCore);
  assert.ok(track.face_found < 1);
  assert.ok(track.unseen.length > 0);
});

test('pending permission is cancelled safely; audio-only starts without a face and stays active through onTake', async () => {
  let grant;
  const pendingTrack = { stopped: false, stop() { this.stopped = true; } };
  const env = globals(() => new Promise(resolve => { grant = resolve; }));
  try {
    const host = new Element('host'), recorder = (await import('../src/buildbible/extensions/sound_studio/ui/record.mjs')).mountRecorder(host, { projectId: 'project-a', onTake: async () => {} });
    const box = host.children[0], controls = box.children[3], main = controls.children[0], disconnect = controls.children[1], audioOnly = controls.children[2].children[0];
    main.fire('click');
    assert.equal(recorder.active, true, 'opening a permission prompt counts as active work');
    await recorder.stop();
    assert.equal(recorder.active, false);
    const newTrack = { stopped: false, stop() { this.stopped = true; } };
    globalThis.navigator.mediaDevices.getUserMedia = async () => streamWith(newTrack);
    audioOnly.checked = true; audioOnly.fire('change'); main.fire('click'); await flush();
    assert.equal(recorder.active, true, 'a new permission attempt can start before the old prompt returns');
    grant(streamWith(pendingTrack)); await flush();
    assert.equal(pendingTrack.stopped, true, 'a stream granted after cancel is immediately stopped');
    assert.equal(newTrack.stopped, false, 'a stale permission response does not release the newer stream');
    disconnect.fire('click');
    assert.equal(newTrack.stopped, true, 'the separate disconnect control releases a ready microphone');
    recorder.dispose();

    let takeStarted, finishTake;
    const delivered = new Promise(resolve => { takeStarted = resolve; });
    const gate = new Promise(resolve => { finishTake = resolve; });
    const audioTrack = { stopped: false, stop() { this.stopped = true; } };
    globalThis.navigator.mediaDevices.getUserMedia = async () => streamWith(audioTrack);
    const host2 = new Element('host'), second = (await import('../src/buildbible/extensions/sound_studio/ui/record.mjs')).mountRecorder(host2, { projectId: 'project-b', onTake: async result => { assert.equal(result.projectId, 'project-b'); takeStarted(); await gate; } });
    const controls2 = host2.children[0].children[3], main2 = controls2.children[0], audioOnly2 = controls2.children[2].children[0];
    audioOnly2.checked = true; audioOnly2.fire('change'); main2.fire('click'); await flush();
    assert.equal(audioTrack.stopped, false);
    main2.fire('click'); await flush();
    assert.equal(second.active, true, 'recording may start without a camera or detected face');
    const stopping = second.stop(); await delivered;
    assert.equal(second.active, true, 'preparation and the onTake callback remain active');
    finishTake(); await stopping;
    assert.equal(second.active, false);
    assert.equal(audioTrack.stopped, true);
    second.dispose();

    let visibleTrack;
    globalThis.navigator.mediaDevices.getUserMedia = async () => { visibleTrack = { stopped: false, stop() { this.stopped = true; } }; return streamWith(visibleTrack); };
    const host3 = new Element('host'), third = (await import('../src/buildbible/extensions/sound_studio/ui/record.mjs')).mountRecorder(host3, { projectId: 'project-c', onTake: async () => {} });
    const controls3 = host3.children[0].children[3], main3 = controls3.children[0], audioOnly3 = controls3.children[2].children[0];
    audioOnly3.checked = true; audioOnly3.fire('change'); main3.fire('click'); await flush();
    assert.equal(third.active, true);
    globalThis.document.visibilityState = 'hidden'; env.listeners.visibilitychange();
    assert.equal(third.active, false);
    assert.equal(visibleTrack.stopped, true, 'hiding before recording releases acquired devices');
    third.dispose();

    let resolveDisposed;
    const disposedTrack = { stopped: false, stop() { this.stopped = true; } };
    globalThis.navigator.mediaDevices.getUserMedia = () => new Promise(resolve => { resolveDisposed = resolve; });
    const host4 = new Element('host'), fourth = (await import('../src/buildbible/extensions/sound_studio/ui/record.mjs')).mountRecorder(host4, { projectId: 'project-d', onTake: async () => {} });
    const controls4 = host4.children[0].children[3], main4 = controls4.children[0], audioOnly4 = controls4.children[2].children[0];
    audioOnly4.checked = true; audioOnly4.fire('change'); main4.fire('click');
    assert.equal(fourth.active, true);
    fourth.dispose(); assert.equal(fourth.active, false);
    resolveDisposed(streamWith(disposedTrack)); await flush();
    assert.equal(disposedTrack.stopped, true, 'a permission granted after dispose is immediately stopped');
  } finally { env.restore(); }
});
