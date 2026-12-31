// The model unfolded anew by the seams on the screen: a copy of its file, where the mesh, the bones and the movements stay as they were and only the
// islands and the pictures that lie on them are new. The file of the project is not touched: what comes out is shown first.
import { family, imageBytes, openGlb, pictures, writeGlb } from './uv/glb-uv.js';
import { writeImage } from './uv/pixels.js';
import { createMover, turns } from './uv/texture-move.js';

const LIMIT = 1.4;   // how far a face may be drawn out on the unfolding before its piece is cut further
const MIRRORED = 33648, KINDS = { normal: 'normal', basecolor: 'color', emission: 'color' };

/** The person has stopped it: nothing went wrong. */
export class Stopped extends Error { constructor() { super('Остановлено.'); this.name = 'Stopped'; } }

/** Which primitives of the file are unfolded together: those of the materials that were cut, and of every material that shares a picture with them.
 *  ``parts`` — pieces of the model on the screen, ``place`` — ``[mesh, primitive]`` of the file; → ``[{materials, parts: [{part, seam}]}]``. */
export function tasksOf(json, parts) {
  const key = ([m, p]) => `${m}/${p}`, at = new Map(), out = [], taken = new Set(), used = new Set((json.nodes || []).map(n => n.mesh).filter(Number.isInteger));
  for (const part of parts) { if (!part.place) throw Error('Кусок модели не нашёлся в файле.'); const k = key(part.place); if (at.has(k)) at.get(k).push(part); else at.set(k, [part]); }
  const all = json.meshes.flatMap((mesh, m) => (used.has(m) ? mesh.primitives.map((primitive, p) => ({ k: `${m}/${p}`, name: mesh.name || `сетка ${m + 1}`, material: primitive.material, mode: primitive.mode ?? 4 })) : []));
  for (const one of all) {
    if (taken.has(one.k) || !at.get(one.k)?.some(p => p.own.includes(1) || p.gone.includes(1))) continue;
    const kin = one.material === undefined ? null : family(json, one.material), mine = all.filter(x => (kin ? kin.has(x.material) : x.material === undefined) && !taken.has(x.k));
    out.push({ materials: kin || new Set(), parts: mine.map(x => {
      taken.add(x.k);
      if (x.mode !== 4) throw Error(`Сетка «${x.name}» записана не треугольниками: здесь её не разрезать.`);
      const here = at.get(x.k);
      if (!here) throw Error(`Сетка «${x.name}» делит картинку с разрезанной, но в окне её нет.`);
      return { part: here[0], seam: together(here, x.name) };
    }) });
  }
  return out;
}
/** One mesh may stand in the model several times, and be cut on any of its copies. */
function together([first, ...copies], name) {
  const seam = first.seam.slice();
  for (const c of copies) {
    if (!c.own.includes(1) && !c.gone.includes(1)) continue;
    const to = edgesAs(c, first);
    if (c.G.ne !== first.G.ne) throw Error(`Сетка «${name}» стоит в модели несколько раз и растянута по-разному: проведите швы на одной из копий.`);
    for (let e = 0; e < seam.length; e += 1) if (c.own[e]) seam[to[e]] = 1; else if (c.gone[e] && !c.G.hard[e] && !first.own[to[e]]) seam[to[e]] = 0;
  }
  return seam;
}

/** The edges of a mesh have other numbers on its mirrored copy: → for each edge of ``from`` the same one of ``to``. */
export function edgesAs(from, to) {
  const out = new Int32Array(from.G.ne), other = from.mirrored !== to.mirrored;
  for (let f = 0; f < from.G.nf; f += 1) for (let k = 0; k < 3; k += 1) out[from.G.fe[f * 3 + k]] = to.G.fe[f * 3 + (other ? 2 - k : k)];
  return out;
}

/** Faces of a mirrored piece are turned on the screen the way they are seen; in the file they go back. */
export function asInFile({ mirrored }, index) {
  if (!mirrored) return index;
  const out = index.slice();
  for (let i = 0; i < out.length; i += 3) [out[i + 1], out[i + 2]] = [out[i + 2], out[i + 1]];
  return out;
}
/** Whether a picture is laid on the model more than once: on the new unfolding it lies once and gets coarser. */
export const tiled = ({ uv }) => { if (uv) for (const v of uv) if (v < -.02 || v > 1.02) return true; return false; };

const to64 = buffer => { const b = new Uint8Array(buffer), out = []; for (let i = 0; i < b.length; i += 32768) out.push(String.fromCharCode(...b.subarray(i, i + 32768))); return btoa(out.join('')); };
const from64 = text => Uint8Array.from(atob(text), c => c.charCodeAt(0)).buffer;
const breathe = () => new Promise(ok => setTimeout(ok));
const bitmap = async (blob, name) => { try { return await createImageBitmap(blob, { premultiplyAlpha: 'none', colorSpaceConversion: 'none' }); } catch { throw Error(`Картинка ${name} не открылась: перенести её на новую развёртку нельзя.`); } };

/** ``flatten(body)`` — the server lays pieces flat, base64 there and back. One work at a time. */
export function cutterOf(flatten) {
  let worker = null, fail = null, run = 0;
  const end = () => { worker?.terminate(); worker = fail = null; };
  function ask(job, say) {
    end();
    const mine = worker = new Worker(new URL('./cut-worker.mjs', import.meta.url), { type: 'module' });
    return new Promise((ok, no) => {
      const lost = e => { if (worker === mine) { end(); no(e); } };
      fail = lost;
      mine.onerror = e => lost(Error(e.message || 'расчёт не запустился'));
      mine.onmessage = ({ data }) => {
        if (worker !== mine) return;
        if (data.say) say(data.say);
        else if (data.ask) flatten(to64(data.body)).then(text => { if (worker === mine) { const body = from64(text); mine.postMessage({ answer: data.ask, body }, [body]); } }).catch(lost);
        else if (data.error) lost(Error(data.error));
        else { end(); ok(data.done); }
      };
      mine.postMessage(job);
    });
  }
  const bare = (part, seam = null) => ({ pos: part.pos, index: part.index, uv: part.uv, hand: part.hand, seam });

  return {
    stop() { run += 1; fail?.(new Stopped()); },
    /** Where to cut: seams for every part; copies of one mesh get the same. */
    async propose(parts, say) {
      run += 1;
      const first = [...new Map(parts.map(p => [`${p.mesh.geometry.uuid} ${p.G.ne}`, p])).values()], found = await ask({ job: 'propose', limit: LIMIT, parts: first.map(p => bare(p)) }, say);
      return parts.map(p => {
        const i = first.findIndex(q => q.mesh.geometry === p.mesh.geometry && q.G.ne === p.G.ne), to = edgesAs(p, first[i]);
        return Uint8Array.from(to, e => found[i][e]);
      });
    },
    /** ``bytes`` — the file, ``name`` — how it is called; ``sizes(part)`` — the side of the picture a part wears, ``worn`` — maps of files that lie beside the model:
     *  ``{files: {role: {name, blob}}, down}``. → ``{model, worn: {role: File}, down, cut: [part…], more, tiled}``. */
    async cut({ bytes, name, parts, sizes, worn }, say) {
      const mine = run += 1, still = async () => { await breathe(); if (mine !== run) throw new Stopped(); }, glb = openGlb(bytes), tasks = tasksOf(glb.json, parts), changes = [], moved = new Map(), dressed = {}, out = { cut: [], more: 0, tiled: false };
      let mover = null;
      try {
        for (const { materials, parts: list } of tasks) {
          const own = Math.max(...list.map(x => sizes(x.part))), size = own || 2048, pad = Math.max(2, Math.round(size / 512));
          const made = await ask({ job: 'cut', limit: LIMIT, size, pad, parts: list.map(x => bare(x.part, x.seam)) }, say);
          list.forEach(({ part, seam }, i) => {
            const [mesh, primitive] = part.place, next = made.parts[i];
            changes.push({ mesh, primitive, from: next.from, uv: next.uv, index: asInFile(part, next.index) }); out.cut.push(part);
            for (let e = 0; e < part.G.ne; e += 1) if (made.seams[i][e] && !seam[e] && !part.G.hard[e]) out.more += part.G.len[e];
          });
          if (!list.some(x => x.part.uv)) continue;   // nothing was laid on it before
          const laid = list.map(({ part }, i) => ({ pos: part.pos, index: part.index, uv: part.uv || new Float32Array(part.pos.length / 3 * 2), next: made.parts[i] })), over = list.some(x => tiled(x.part));
          const go = async (tris, blob, label, kind) => { const image = await bitmap(blob, label), side = Math.max(size, image.width, image.height); mover ||= createMover(); const data = mover.move(tris, image, { size: side, kind, pad: Math.ceil(pad * side / size) + 2 }); image.close(); return writeImage(data, blob.type === 'image/jpeg' && kind !== 'normal' ? 'image/jpeg' : 'image/png'); };
          const inner = pictures(glb, materials), beside = Object.entries(worn?.files || {});
          if (over && (inner.length || beside.length)) out.tiled = true;
          if (over && glb.json.samplers?.some(s => s.wrapS === MIRRORED || s.wrapT === MIRRORED)) throw Error('Картинка на модели повторяется зеркально: перенести её на новую развёртку нельзя.');
          for (const [i, p] of inner.entries()) {
            say(inner.length > 1 ? `Переношу картинки: ${i + 1} из ${inner.length}` : 'Переношу картинку'); await still();
            const { mime, bytes: was } = imageBytes(glb, p.image), blob = await go(turns(laid, p.turn), new Blob([was], { type: mime }), `${i + 1} из модели`, p.kind);
            moved.set(p.key, { bytes: new Uint8Array(await blob.arrayBuffer()), mime: blob.type });
          }
          for (const [i, [role, file]] of beside.entries()) {
            say(`Переношу карты рядом с моделью: ${i + 1} из ${beside.length}`); await still();
            const tris = turns(laid), kind = KINDS[role] || 'data';
            if (kind === 'normal' && worn.down) for (let k = 0; k < tris.length; k += 8) { tris[k + 5] *= -1; tris[k + 6] *= -1; }   // its green looks down: it turns the other way round
            const blob = await go(tris, file.blob, file.name, kind);
            dressed[role] = new File([blob], file.name.replace(/\.\w+$/, '') + (blob.type === 'image/jpeg' ? '.jpg' : '.png'), { type: blob.type });
          }
        }
        say('Записываю модель'); await still();
        return { ...out, model: new File([writeGlb(glb, new Set(tasks.flatMap(t => [...t.materials])), changes, moved)], name, { type: 'model/gltf-binary' }), worn: dressed, down: Boolean(worn?.down) };
      } finally { mover?.dispose(); }
    },
  };
}
