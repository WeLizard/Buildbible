// A recording from this page: sound is kept as a real file; the face is read in this page by the same reader as Motion Studio.
const FPS = 30, CAMERA = { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } };
const FACE_READER = '/api/workbench/ui/motion-studio/bench/facelive.mjs';
const AUDIO_TYPES = ['audio/webm;codecs=opus', 'audio/mp4'];
const pickType = Recorder => AUDIO_TYPES.find(type => Recorder?.isTypeSupported?.(type)) || '';
const stamp = () => new Date().toISOString();
let faceCorePromise = null;
const loadFaceCore = () => (faceCorePromise ||= import(FACE_READER).catch(error => { faceCorePromise = null; throw error; }));

/** Convert a decoded AudioBuffer to ordinary little-endian PCM WAV. Kept pure for the test and fallback path. */
export function wavFromAudioBuffer(buffer) {
  if (!buffer || !Number.isInteger(buffer.numberOfChannels) || buffer.numberOfChannels < 1 || !Number.isFinite(buffer.sampleRate) || buffer.length < 1) throw new TypeError('Нет декодированного звука');
  const channels = Array.from({ length: buffer.numberOfChannels }, (_, i) => buffer.getChannelData(i));
  const count = buffer.length, bytes = 44 + count * channels.length * 2, data = new ArrayBuffer(bytes), view = new DataView(data);
  const text = (at, value) => { for (let i = 0; i < value.length; i += 1) view.setUint8(at + i, value.charCodeAt(i)); };
  text(0, 'RIFF'); view.setUint32(4, bytes - 8, true); text(8, 'WAVE'); text(12, 'fmt '); view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); view.setUint16(22, channels.length, true); view.setUint32(24, buffer.sampleRate, true);
  view.setUint32(28, buffer.sampleRate * channels.length * 2, true); view.setUint16(32, channels.length * 2, true); view.setUint16(34, 16, true);
  text(36, 'data'); view.setUint32(40, bytes - 44, true);
  let at = 44;
  for (let frame = 0; frame < count; frame += 1) for (const channel of channels) {
    const sample = Math.max(-1, Math.min(1, channel[frame] || 0));
    view.setInt16(at, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true); at += 2;
  }
  return new Blob([data], { type: 'audio/wav' });
}

/** Build the same flat face-track shape consumed by Motion Studio's face player. `rows` are camera readings in seconds. */
export function faceTrackFromRows(rows, channels, calm, length, fps = FPS, faceCore) {
  if (!faceCore?.evenly || !faceCore?.readFace) return null;
  if (!Array.isArray(channels) || channels.length !== 52 || !calm || !Array.isArray(rows) || !rows.some(row => row.ok)) return null;
  const frames = faceCore.evenly(rows, fps, length), interpreted = frames.map(row => row.ok ? faceCore.readFace(row, calm, channels) : null), n = frames.length;
  const moves = interpreted.find(Boolean)?.moves?.names || [];
  const data = interpreted.flatMap(face => channels.map(name => face?.at[name] ?? 0));
  const head = interpreted.flatMap(face => face?.head || [0, 0, 0]);
  const moveData = interpreted.flatMap(face => moves.map((_, i) => face?.moves.data[i] ?? 0));
  const rest = interpreted.find(Boolean)?.moves?.rest || moves.map(() => 0);
  const unseen = []; let start = null;
  for (let i = 0; i <= n; i += 1) {
    const missing = i < n && !frames[i].ok;
    if (missing && start === null) start = i;
    if (!missing && start !== null) { unseen.push([start, i]); start = null; }
  }
  return { source: 'camera', fps, n, channels: [...channels], data, head, moves: { names: [...moves], data: moveData, rest: [...rest] },
    face_found: n ? frames.filter(frame => frame.ok).length / n : 0, unseen };
}

/** Mount the local capture control. Permission prompts happen only after the person presses «Включить запись». */
export function mountRecorder(host, { projectId, onTake, onFrame } = {}) {
  if (!host?.replaceChildren || typeof onTake !== 'function') throw new TypeError('Нужны область записи и обработчик результата');
  const Recorder = globalThis.MediaRecorder;
  const S = { active: false, disposed: false, phase: 'idle', generation: 0, audioOnly: false, audio: null, camera: null, recorder: null, parts: [], faceCore: null, reader: null, calm: null, first: [], channels: null, rows: [], frame: 0, startedAt: '', since: 0, cameraSince: 0, audioUrl: '' };
  const box = document.createElement('section'); box.className = 'sn-capture'; box.setAttribute('aria-label', 'Запись голоса и лица');
  const video = document.createElement('video'); video.className = 'sn-capture-preview'; video.autoplay = true; video.muted = true; video.playsInline = true; video.hidden = true;
  const status = document.createElement('p'); status.className = 'sn-capture-status'; status.setAttribute('aria-live', 'polite');
  const preview = document.createElement('audio'); preview.controls = true; preview.hidden = true;
  const controls = document.createElement('div'); controls.className = 'sn-capture-controls';
  const button = document.createElement('button'); button.type = 'button'; button.className = 'k-btn is-main';
  const disconnect = document.createElement('button'); disconnect.type = 'button'; disconnect.className = 'k-btn'; disconnect.textContent = 'Отключить устройства'; disconnect.disabled = true;
  const audioOnlyLabel = document.createElement('label'); audioOnlyLabel.className = 'sn-capture-audio-only';
  const audioOnly = document.createElement('input'); audioOnly.type = 'checkbox';
  audioOnlyLabel.append(audioOnly, document.createTextNode('Только звук, без камеры'));
  controls.append(button, disconnect, audioOnlyLabel); box.append(video, status, preview, controls); host.replaceChildren(box);

  function say(message) { status.textContent = message; }
  function releaseStream(stream) { stream?.getTracks?.().forEach(track => track.stop()); }
  function releaseCaptureStreams() { releaseStream(S.camera); releaseStream(S.audio); S.camera = null; S.audio = null; video.srcObject = null; video.hidden = true; }
  function revoke(name) { if (S[name]) URL.revokeObjectURL(S[name]); S[name] = ''; }
  function stopFrames() { if (S.frame && video.cancelVideoFrameCallback) video.cancelVideoFrameCallback(S.frame); else if (S.frame) cancelAnimationFrame(S.frame); S.frame = 0; }
  function cleanupDevices() {
    stopFrames();
    if (S.recorder && S.recorder.state !== 'inactive') { S.recorder.ondataavailable = null; S.recorder.onstop = null; S.recorder.onerror = null; try { S.recorder.stop(); } catch {} }
    releaseCaptureStreams();
    Object.assign(S, { audio: null, camera: null, recorder: null, faceCore: null, reader: null, calm: null, first: [], channels: null, rows: [] });
    disconnect.disabled = true;
  }
  function watch() {
    const next = (_now, meta) => {
      if (!S.camera || S.disposed) return;
      try {
        if (video.readyState >= 2 && video.videoWidth) {
          const t = (meta?.captureTime ?? performance.now()) / 1000, look = S.reader.look(video, performance.now());
          if (look) {
            S.channels = look.channels;
            if (!S.calm) {
              S.first.push({ t, ...look.row });
              const last = S.first.filter(row => row.t > t - 0.9);
              if (last.length < S.first.length && (S.faceCore.stands(last) || t - S.cameraSince > 8)) {
                S.calm = S.faceCore.calmOf(last);
                if (S.phase === 'ready') say('Спокойное лицо снято. Можно начинать запись.');
              }
              S.first = S.first.filter(row => row.t > t - 1.8);
            }
            if (S.phase === 'recording') {
              S.rows.push({ t: t - S.since, ...look.row });
              if (S.calm && typeof onFrame === 'function') {
                const frame = S.faceCore.readFace(look.row, S.calm, S.channels);
                try { const sent = onFrame(frame.at, frame.head); sent?.catch?.(() => {}); } catch { /* a rig preview cannot interrupt capture */ }
              }
            }
          } else if (S.active) S.rows.push({ t: (performance.now() / 1000) - S.since, ok: 0 });
        }
      } catch (error) { S.reader = null; stopFrames(); say(`Распознавание лица остановилось: ${error.message || error}. Запись звука можно закончить.`); }
      if (S.reader && S.camera) {
        if (video.requestVideoFrameCallback) S.frame = video.requestVideoFrameCallback(next); else S.frame = requestAnimationFrame(() => next(performance.now(), null));
      }
    };
    next(performance.now(), null);
  }
  async function activate(generation) {
    if (S.disposed || generation !== S.generation) return;
    S.phase = 'opening'; S.active = true; button.disabled = true; disconnect.disabled = false; say('Запрашиваю доступ к микрофону…');
    let audioStream = null, cameraStream = null;
    try {
      if (!navigator.mediaDevices?.getUserMedia || !Recorder) throw new Error('В этом браузере нет записи с микрофона');
      audioStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false }, video: false });
      if (S.disposed || generation !== S.generation) { releaseStream(audioStream); return; }
      S.audio = audioStream;
      if (!S.audioOnly) {
        try {
          cameraStream = await navigator.mediaDevices.getUserMedia({ audio: false, video: CAMERA });
          if (S.disposed || generation !== S.generation) { releaseStream(cameraStream); releaseStream(audioStream); return; }
          S.camera = cameraStream; video.srcObject = cameraStream; video.hidden = false; await video.play();
          if (S.disposed || generation !== S.generation) { releaseStream(cameraStream); releaseStream(audioStream); return; }
          const faceCore = await loadFaceCore();
          if (S.disposed || generation !== S.generation) { releaseStream(cameraStream); releaseStream(audioStream); return; }
          S.faceCore = faceCore;
          const reader = await S.faceCore.openReader();
          if (S.disposed || generation !== S.generation) { releaseStream(cameraStream); releaseStream(audioStream); return; }
          S.reader = reader; S.cameraSince = performance.now() / 1000; watch();
        } catch (cameraError) {
          if (S.disposed || generation !== S.generation) { releaseStream(cameraStream); releaseStream(audioStream); return; }
          releaseStream(cameraStream); S.camera = null; video.srcObject = null; video.hidden = true;
          say(`Микрофон включён. Камера недоступна: ${cameraError.message || cameraError}. Можно записать только звук.`);
        }
      }
      if (S.disposed || generation !== S.generation) { cleanupDevices(); return; }
      S.phase = 'ready'; button.textContent = 'Записать'; button.disabled = false;
      if (!S.camera && !S.audioOnly) return;
      if (S.camera) say(S.calm ? 'Спокойное лицо снято. Можно начинать запись.' : 'Можно начинать и без найденного лица. Если лицо будет видно, дорожка появится в результате.');
      else say('Микрофон включён. Можно начинать запись звука.');
    } catch (error) {
      if (S.disposed || generation !== S.generation) { releaseStream(cameraStream); releaseStream(audioStream); return; }
      cleanupDevices(); S.phase = 'idle'; S.active = false; button.disabled = false; button.textContent = 'Включить устройства'; say(`Не удалось включить микрофон: ${error.message || error}`);
    }
  }
  async function stop() {
    if (S.phase === 'idle') { cleanupDevices(); return null; }
    if (S.phase === 'opening' || S.phase === 'ready') {
      S.generation += 1; cleanupDevices(); S.phase = 'idle'; S.active = false; button.disabled = false; button.textContent = 'Включить устройства'; say('Устройства отключены, запись не создавалась.'); return null;
    }
    if (S.phase !== 'recording' || !S.recorder || S.recorder.state === 'inactive') return null;
    S.phase = 'finishing'; S.active = true; button.disabled = true; disconnect.disabled = true; say('Собираю запись и дорожку лица…');
    const recorder = S.recorder, length = Math.max(0, performance.now() / 1000 - S.since), sourceType = recorder.mimeType || 'audio/webm';
    const recordedRows = S.rows, channels = S.channels, calm = S.calm;
    let encoded;
    try {
      encoded = await new Promise((resolve, reject) => {
        recorder.onstop = () => resolve(new Blob(S.parts, { type: sourceType.split(';')[0] }));
        recorder.onerror = event => reject(event.error || new Error('Ошибка записи'));
        if (recorder.state === 'inactive') resolve(new Blob(S.parts, { type: sourceType.split(';')[0] })); else recorder.stop();
      });
      const faceTrack = channels && calm ? faceTrackFromRows(recordedRows, channels, calm, length, FPS, S.faceCore) : null;
      cleanupDevices();
      let audio = encoded;
      const AudioContext = globalThis.AudioContext || globalThis.webkitAudioContext;
      if (AudioContext && encoded.size) {
        let context;
        try { context = new AudioContext(); const decoded = await context.decodeAudioData(await encoded.arrayBuffer()); audio = wavFromAudioBuffer(decoded); }
        catch { audio = encoded; }
        finally { await context?.close?.(); }
      }
      const ext = audio.type === 'audio/wav' ? 'wav' : audio.type === 'audio/mp4' ? 'm4a' : 'webm';
      const file = new File([audio], `recording.${ext}`, { type: audio.type || sourceType.split(';')[0] });
      revoke('audioUrl'); S.audioUrl = URL.createObjectURL(file); preview.src = S.audioUrl; preview.hidden = false;
      S.phase = 'delivering'; S.active = true; say(faceTrack ? 'Запись готова: звук и дорожка лица.' : 'Запись готова: звук. Дорожка лица не собрана.');
      await onTake({ projectId, startedAt: S.startedAt, duration: length, audio: file, faceTrack });
      if (!S.disposed) { button.textContent = 'Записать ещё'; button.disabled = false; }
      return { projectId, startedAt: S.startedAt, duration: length, audio: file, faceTrack };
    } catch (error) {
      cleanupDevices();
      if (!S.disposed) { button.disabled = false; button.textContent = 'Включить устройства'; say(`Не удалось собрать запись: ${error.message || error}`); }
      return null;
    } finally { S.phase = 'idle'; S.active = false; disconnect.disabled = true; }
  }
  function begin() {
    const type = pickType(Recorder), options = type ? { mimeType: type, audioBitsPerSecond: 128000 } : undefined;
    S.recorder = new Recorder(S.audio, options); S.parts = []; S.rows = [];
    S.recorder.ondataavailable = event => { if (event.data?.size) S.parts.push(event.data); };
    S.recorder.onerror = event => { const message = event.error?.message || 'браузер не смог записать звук'; cleanupDevices(); S.phase = 'idle'; S.active = false; button.textContent = 'Включить устройства'; button.disabled = false; say(`Ошибка записи: ${message}`); };
    const mine = S.generation;
    S.recorder.onstart = () => { if (mine !== S.generation || S.disposed) return; S.phase = 'recording'; S.active = true; S.since = performance.now() / 1000; S.startedAt = stamp(); button.textContent = 'Закончить запись'; button.disabled = false; say(S.camera ? 'Запись идёт: звук и лицо.' : 'Запись звука идёт.'); };
    S.recorder.start(500);
  }
  function click() {
    if (S.phase === 'recording') { stop(); return; }
    if (S.phase === 'opening' || S.phase === 'finishing' || S.phase === 'delivering') return;
    if (S.phase === 'ready' && S.audio) {
      try { begin(); } catch (error) {
        cleanupDevices(); S.phase = 'idle'; S.active = false;
        button.textContent = 'Включить устройства'; button.disabled = false;
        say('Запись не началась. ' + error.message);
      }
      return;
    }
    preview.hidden = true; preview.removeAttribute('src');
    revoke('audioUrl'); S.audioOnly = audioOnly.checked; S.calm = null; S.first = []; S.channels = null; S.rows = [];
    const generation = ++S.generation; button.disabled = true; button.textContent = 'Подключаю…'; activate(generation);
  }
  function disconnectNow() { void stop(); }
  function hidden() { if (document.visibilityState === 'hidden') void stop(); }
  button.textContent = 'Включить устройства'; button.addEventListener('click', click); disconnect.addEventListener('click', disconnectNow);
  audioOnly.addEventListener('change', () => { if (S.phase !== 'idle') audioOnly.checked = S.audioOnly; else S.audioOnly = audioOnly.checked; });
  document.addEventListener('visibilitychange', hidden);
  say('Микрофон и камера · Видео остаётся в браузере.');
  return {
    async stop() { return stop(); },
    dispose() {
      if (S.disposed) return;
      if (['opening', 'ready', 'recording'].includes(S.phase)) {
        S.generation += 1; cleanupDevices(); S.phase = 'idle'; S.active = false;
      } else if (S.phase === 'finishing') { stopFrames(); releaseCaptureStreams(); }
      // Finishing keeps its stop handler until MediaRecorder flushes. Delivery has no device handles.
      S.disposed = true; document.removeEventListener('visibilitychange', hidden);
      button.removeEventListener('click', click); disconnect.removeEventListener('click', disconnectNow); revoke('audioUrl'); host.replaceChildren();
    },
    get active() { return S.active; },
  };
}
