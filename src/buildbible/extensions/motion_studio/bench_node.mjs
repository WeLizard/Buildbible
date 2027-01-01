// The code of the bench in Node, without a window: what every command of the studio needs of it (take_cli.mjs,
// animator_cli.mjs) — a page that is not there, models read from the disk, findings in words, how a command ends.
import { readFileSync } from 'node:fs';
import { basename, extname } from 'node:path';

// Pictures of the skin are not needed for the movement: instead of them stands an element that is loaded at once and
// is empty. A model waits for its pictures, so one that never loads would leave it unread. The element remembers which
// file it stands for: the sheet of frames puts the skin on (raster.mjs, take_sheet.py).
class NoPicture extends EventTarget { style = {}; width = 1; height = 1; set src(url) { this.url = url; queueMicrotask(() => { const done = new Event('load'); this.onload?.(done); this.dispatchEvent(done); }); } get src() { return this.url; } }
globalThis.document ??= { createElementNS: () => new NoPicture() };
globalThis.Image ??= NoPicture;  // by it the loader asks whether WebP pictures can be read
globalThis.self ??= globalThis;
globalThis.window ??= globalThis;
globalThis.ProgressEvent ??= class { constructor(type, more) { Object.assign(this, { type }, more); } };

export const { THREE: T, loadModel } = await import('../../web/viewer3d.js');
const { readGlb, writeGlb } = await import('./ui/bench/glb.mjs'), { asSkeleton } = await import('./ui/bench/rig.mjs'), { rateOf } = await import('./ui/bench/take.mjs');

export const say = (part, text) => console.log(`[progress] ${part} ${text}`);
export const round = (v, n = 3) => (Number.isFinite(v) ? Number(v.toFixed(n)) : v);

/** Every material of a GLB with its number in the file: two of them may have one name, and the sheet looks for the picture of each (take_sheet.py). */
function numbered(file) {
  const { json, bin } = readGlb(file.buffer.slice(file.byteOffset, file.byteOffset + file.length));
  (json.materials || []).forEach((m, i) => { m.extras = { ...m.extras, number_in_file: i }; });
  return Buffer.from(writeGlb({ json, bin }));
}

export async function read(path) {
  const ext = extname(path).toLowerCase();
  if (!['.glb', '.fbx'].includes(ext)) throw new Error(`файл ${basename(path)}: нужен GLB или FBX`);
  return loadModel(`data:application/octet-stream;base64,${(ext === '.glb' ? numbered(readFileSync(path)) : readFileSync(path)).toString('base64')}`, ext, rel => `data:,${encodeURIComponent(rel)}`);
}

export async function open(path) {
  const { root, clips } = await read(path);
  asSkeleton(root);
  let skinned = false;
  root.traverse(o => { if (o.isSkinnedMesh) skinned = true; });
  return { key: path, place: 'file', path, name: basename(path), stamp: '', root, clips, skinned };
}

/** A finding in words and numbers an agent can act on. */
export function told(m, it) {
  const fps = rateOf(it), frame = t => Math.round(t * fps);
  return { what: m.text, kind: m.kind, part: m.part || m.limb || '', bone: m.bone || '', from_frame: frame(m.from), to_frame: frame(m.to), worst_frame: frame(m.when ?? (m.from + m.to) / 2), ...(Number.isFinite(m.value) ? { value: round(m.value) } : {}), ...(Number.isFinite(m.limit) ? { limit: round(m.limit) } : {}) };
}

/** The clip that was named, or the first one. */
export function clipOf(file, name) {
  const clip = name ? file.clips.find(c => c.name === name) : file.clips[0];
  if (!clip) throw new Error(name ? `в файле ${file.name} нет клипа «${name}»; есть: ${file.clips.map(c => c.name).join(', ') || 'ни одного'}` : `в файле ${file.name} нет ни одного клипа`);
  return clip;
}

export const toBytes = async out => (out instanceof Blob ? out.arrayBuffer() : out);

/** Run a command. Until the work is done it counts as failed: a wait that nothing ends would close the program as if all went well. */
export function working(main) {
  process.exitCode = 1;
  main().then(() => { process.exitCode = 0; }, err => console.error(`ERROR: ${err?.message || err}`));
}
