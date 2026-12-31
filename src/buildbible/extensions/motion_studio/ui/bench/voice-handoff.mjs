// One pinned GLB, one audio take and one playable face track on the timeline.
import { ARKIT } from './facelang.mjs';

export const VOICE_FILE = 'voice-to-motion.json';
const SCHEMA = 'buildbible.voice-to-motion/1';
const SHA = /^[a-f0-9]{64}$/;
const THING = /^(?:t-[a-f0-9]{8}|d-[a-f0-9]{24})$/;
const REV = /^[a-z0-9][a-z0-9_-]{0,95}$/;
const CHANNELS = new Set(ARKIT);
const AUDIO = /^data:audio\/(?:wav|wave|x-wav|webm|ogg|mpeg|mp4|flac);base64,[A-Za-z0-9+/]+={0,2}$/i;
const MAX_TRACK_SECONDS = 600;
const finite = n => Number.isFinite(n);

export const voicePath = (root, path) => root === 'companion' && typeof path === 'string' &&
  /^assets\/[a-z0-9][a-z0-9_-]{0,95}\/revs\/[a-f0-9]{64}\/voice-to-motion\.json$/.test(path);

export const voiceScenePath = path => typeof path === 'string' &&
  /^assets\/voice-scene-[a-z0-9._-]{1,68}\/revs\/[a-f0-9]{64}\/voice-scene-[\p{L}\p{N}._-]+\.json$/u.test(path);

function cleanPath(path) {
  return typeof path === 'string' && /\.glb$/i.test(path) && path.split('/').every(part =>
    !!part && part !== '.' && part !== '..' && !/[\\:\u0000-\u001f]/.test(part));
}

export function characterKey(character) {
  return JSON.stringify([character.thing, character.root + ':' + character.path, character.sha]);
}

function pinnedCharacter(character) {
  return character && THING.test(character.thing || '') && /^[a-z0-9][a-z0-9_-]*$/.test(character.root || '') &&
    cleanPath(character.path) && SHA.test(character.sha || '');
}

export function dossierCharacters(catalog) {
  if (catalog?.schema !== 'buildbible.resources/1' || !Array.isArray(catalog.resources)) {
    throw new Error('В Досье не прочитались версии персонажей.');
  }
  const found = new Map(), states = ['approved', 'source', 'waiting', 'candidate'];
  for (const card of catalog.resources) {
    if (card.kind !== 'character' || card.temporary || card.missing) continue;
    const inputs = [
      ...states.flatMap(state => (card.roles?.rig?.[state] || []).map(file => ({ state, role: 'rig', file }))),
      ...(card.roles?.mesh?.source || []).map(file => ({ state: 'source', role: 'mesh', file })),
    ];
    for (const { state, role, file } of inputs) {
      if (typeof file.path !== 'string') continue;
      const split = file.path.indexOf(':');
      const character = { thing: card.thing, root: file.path.slice(0, split), path: file.path.slice(split + 1),
        sha: file.sha || file.sha256 || '', title: card.name, file: file.label || file.file, state, role };
      const canPin = state === 'source' && character.root === 'product' && pinnedCharacter({ ...character, sha: '0'.repeat(64) });
      if (split < 1 || (!pinnedCharacter(character) && !canPin)) continue;
      const key = characterKey(character);
      if (!found.has(key)) found.set(key, { ...character, key });
    }
  }
  return [...found.values()];
}

export function pinDossierSource(catalog, character, expected = '') {
  const sources = catalog?.thing === character.thing && catalog.template?.kind === 'character' && !catalog.missing && !catalog.temporary
    ? (catalog.sources || []).filter(file => file.path === character.root + ':' + character.path && file.role === character.role &&
      file.state === 'source') : [];
  const file = sources.length === 1 ? sources[0] : null, sha = file?.sha || file?.sha256 || '';
  if (!SHA.test(sha) || (expected && sha !== expected)) throw new Error('Исходник рига изменился или больше не связан с карточкой.');
  const result = { ...character, sha };
  return { ...result, key: characterKey(result) };
}

export const hasVoiceHandoff = track => track?.buildbible_voice?.schema === SCHEMA;

/** Fail closed for a different file/project, incomplete samples, or a take without sound. */
export function readVoiceHandoff(track, project) {
  const d = track?.buildbible_voice;
  if (d?.schema !== SCHEMA || !project || d.project !== project) throw new Error('Озвучка относится к другому проекту или имеет неизвестный формат.');
  if (!pinnedCharacter(d.character)) throw new Error('Нет точной версии рига из Досье.');
  if (!d.take || typeof d.take.id !== 'string' || !d.take.id.trim() || typeof d.take.ref !== 'string' ||
      !/@[a-f0-9]{64}$/.test(d.take.ref)) throw new Error('Сначала сохрани выбранный дубль как версию звука.');
  const { channels, data, fps, sound } = track;
  if (!Array.isArray(channels) || channels.length < 1 || channels.some(c => !CHANNELS.has(c)) ||
      new Set(channels).size !== channels.length || !Number.isInteger(fps) || fps < 1 || fps > 120 ||
      !Array.isArray(data) || !data.length || data.length % channels.length || data.length / channels.length / fps > MAX_TRACK_SECONDS ||
      data.some(v => !finite(v))) throw new Error('В дорожке нет полного ряда отсчётов ARKit.');
  if (typeof sound !== 'string' || !AUDIO.test(sound)) throw new Error('К дорожке нужно приложить звук выбранного дубля.');
  const n = data.length / channels.length, { at, from, len, cursor, matched } = d;
  if ((track.n !== undefined && track.n !== n) || ![at, from, len, cursor].every(finite) || at < 0 ||
      from < 0 || len <= 0 || cursor < 0 || cursor > MAX_TRACK_SECONDS ||
      at + len > MAX_TRACK_SECONDS || from + len > n / fps + 1e-6) throw new Error('Проверь положение и края дубля на шкале.');
  if (!Array.isArray(matched) || !matched.length || new Set(matched).size !== matched.length ||
      matched.some(channel => !channels.includes(channel))) throw new Error('Каналы дубля не связаны с выбранным ригом.');
  if (track.head !== undefined && (!Array.isArray(track.head) || track.head.length !== n * 3 || track.head.some(v => !finite(v)))) {
    throw new Error('Отсчёты поворота головы не совпадают с дорожкой.');
  }
  return { ...track, n };
}

export function makeVoiceHandoff(project, character, matching, { track, take, at, from, len, cursor }) {
  const { thing, root, path, sha, title } = character;
  const matched = (track?.channels || []).filter(c => matching.includes(c));
  return readVoiceHandoff({ ...track, buildbible_voice: { schema: SCHEMA, project,
    character: { thing, root, path, sha, title }, take, at, from, len, cursor, matched,
  } }, project);
}

export async function verifyVoiceAudio(track) {
  const subtle = globalThis.crypto?.subtle;
  if (!subtle) throw new Error('В этом браузере нельзя проверить точную версию звука.');
  const base64 = track.sound.slice(track.sound.indexOf(',') + 1);
  const bytes = Uint8Array.fromBase64 ? Uint8Array.fromBase64(base64) :
    Uint8Array.from(atob(base64), char => char.charCodeAt(0));
  const sum = Array.from(new Uint8Array(await subtle.digest('SHA-256', bytes)),
    byte => byte.toString(16).padStart(2, '0')).join('');
  if (sum !== track.buildbible_voice.take.ref.split('@').at(-1)) {
    throw new Error('Звук в дорожке отличается от сохранённой версии выбранного дубля.');
  }
}

export function voiceFits(track, performer) {
  const { matched } = track.buildbible_voice;
  const actual = track.channels.filter(c => performer.shapesOf(c).length);
  return matched.length === actual.length && matched.every(c => actual.includes(c));
}

export function voiceAddress(ref) {
  const [asset, sha, rest] = String(ref || '').split('@');
  if (rest !== undefined || !REV.test(asset) || !SHA.test(sha || '')) throw new Error('Не получена точная версия дорожки в проекте.');
  return 'assets/' + asset + '/revs/' + sha + '/' + VOICE_FILE;
}
