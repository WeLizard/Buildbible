// Work asked for the clip in the scene that comes back as a piece laid over it: a stretch made anew (anew.mjs), clothes
// counted as cloth (cloth.mjs). The movement as it stands goes to an operation; a job outlives the page, so what came while
// the clip was closed waits here until it is opened again.
import { layPiece, movementFile, pieceNote, together } from './piece.mjs';

const POLL = 3000;
const mark = text => { let h = 5381; for (const c of text) h = ((h * 33) ^ c.codePointAt(0)) >>> 0; return h.toString(36); };

/** Jobs are found again by the clip they were asked for: the character, the file and the clip in it. */
export const clipMark = doc => mark(['character', 'base'].map(k => `${doc[k]?.root}:${doc[k]?.path}`).join('|') + `#${doc.base?.clip || ''}`);
export const orderKey = (kind, doc, now = Date.now()) => `${kind}:${clipMark(doc)}:${now.toString(36)}`;

/** What the body does in this assembly, as a mark: other than the one a piece was made over — the movement has changed since. */
export function movementMark(doc) {
  const { strips, layers, pins, seam, range, floor, long, stance, face } = doc, turns = face?.head && face.on !== false ? ['src', 'at', 'from', 'len', 'fadeIn', 'fadeOut', 'head'].map(k => face[k]) : 0;  // the head goes after the face track
  const bare = ({ id, piece, made, job, says, ...rest }) => rest;
  return mark(JSON.stringify([clipMark(doc), strips.filter(s => s.on !== false && !s.cloth).map(bare), layers.filter(l => l.on !== false && (Object.keys(l.bones).length || l.solo)).map(({ bones, weight, solo }) => [bones, weight, solo]), pins.map(bare), seam && range ? range : seam, floor, long || 0, stance || 0, turns]));
}

/** kind — how the keys of these jobs begin; seen — where the page keeps what is done with; what — how one is called in a
 *  message; made(job, note) — what a strip of the laid piece remembers; laid(strips, at) — after it is in its place. */
export function mountOrders(ctx, { operation, kind, seen: SEEN, what, made, laid }) {
  const { env, toast, bench: B } = ctx, A = { jobs: new Map(), begun: new Set(), kept: new Map(), timer: 0, busy: false, starting: false };
  const working = j => !j.finished, isFor = (job, doc) => (job.key || '').startsWith(`${kind}:${clipMark(doc)}:`);
  const seen = () => { try { return JSON.parse(localStorage.getItem(SEEN) || '[]'); } catch (e) { return []; } };
  const see = id => { try { localStorage.setItem(SEEN, JSON.stringify([...seen().filter(x => x !== id), id].slice(-200))); } catch (e) { /* no storage: it is offered once more */ } };
  const mine = () => (B.sources.base ? [...A.jobs.values()].filter(j => isFor(j, B.doc)) : []);
  /** In «Правка» with nothing on its way to the scene: only there a piece is laid by itself. */
  const here = () => B.ws === 'edit' && !B.opening && !B.waiting && !B.draftWaits && !B.watch && Boolean(B.sources.base);

  async function sync() {
    clearTimeout(A.timer);
    const pid = env.pid();
    if (!pid || !env.engines(operation).length) return;
    let list = [];
    try { list = await env.jobs.list(60); } catch (e) { A.timer = setTimeout(sync, POLL * 2); return; }
    if (pid !== env.pid()) return;
    const done = new Set(seen());
    for (const job of list) if (job.operation === operation && (job.key || '').startsWith(`${kind}:`) && !done.has(job.id)) A.jobs.set(job.id, { ...A.jobs.get(job.id), ...job });
    await arrive();
    ctx.repaint();
    if ([...A.jobs.values()].some(working)) A.timer = setTimeout(sync, POLL);
  }

  /** What was begun on this page and is ready goes to its place at once. */
  async function arrive() {
    for (const job of [...A.jobs.values()]) {
      if (!A.begun.has(job.id) || job.status !== 'preview' || job.trouble) continue;
      if (here() && isFor(job, B.doc)) { await put(job); continue; }
      A.begun.delete(job.id);  // the owner is at something else: it waits for him
      toast(`${what(job)}: ждёт в «Правке» этого клипа.`);
    }
  }

  async function put(job) {
    if (A.busy) return;
    A.busy = true;
    const { doc: { base }, perf } = B;
    try {
      if (!A.kept.has(job.id)) A.kept.set(job.id, (await env.jobs.keep(job.id, 'piece_glb', `piece-${env.stem(B.doc.title || base.clip || 'clip')}`)).file);
      const file = await ctx.readFile('companion', A.kept.get(job.id));
      if (B.perf !== perf || B.doc.base?.path !== base.path || B.doc.base?.clip !== base.clip) return;  // another clip is open by now: it waits for its own
      const at = layPiece(ctx.three, B, file, job.instead), strips = together(B.doc, B.doc.strips.find(s => s.piece === at.id).id);
      strips.forEach(s => Object.assign(s, { job: job.id, made: made(job, pieceNote(file)) }));
      see(job.id); A.jobs.delete(job.id); A.begun.delete(job.id);
      laid(strips, at);
    } catch (e) { job.trouble = e.message || String(e); } finally { A.busy = false; }
  }

  /** Ask for a piece; `instead` — the piece it is another try of: the movement goes out without it; `tail` — what the key of
   *  the job has to remember, for a page that is opened after it. */
  async function order(params, { instead = '', tail = '' } = {}) {
    const pid = env.pid(), perf = B.perf;
    A.starting = true; ctx.repaint();
    try {
      const file = new File([movementFile(B, instead)], 'movement.glb', { type: 'model/gltf-binary' }), key = orderKey(kind, B.doc) + (tail && `:${tail}`), who = B.file;
      const inputs = { motion: await env.uploadRef(file, 'piece-from'), ...(who.skinned ? { character: await ctx.rigRef({ root: who.place, path: who.path }) } : {}) };
      if (env.pid() !== pid) throw new Error('пока готовилось движение, вы открыли другой проект');
      const job = await env.jobs.start(operation, inputs, params, key);
      A.jobs.set(job.id, { ...job, key, instead }); A.begun.add(job.id);
      clearTimeout(A.timer); A.timer = setTimeout(sync, 1000);
    } catch (e) { toast(`Не заказано: ${e.message}`, 'bad'); } finally { A.starting = false; if (perf === B.perf) ctx.repaint(); }
  }

  const drop = job => { see(job.id); A.jobs.delete(job.id); A.begun.delete(job.id); };
  return { state: A, sync, order, mine, working, drop,
    put: async job => { await put(job); ctx.repaint(); },
    leave: job => { drop(job); ctx.repaint(); },
    stop: job => env.jobs.cancel(job.id).then(sync, e => toast(e.message, 'bad')),
    hurry: job => env.jobs.hurry(job.id).then(sync, e => toast(e.message, 'bad')),
    busy: () => A.starting || mine().some(working),
    forget() { clearTimeout(A.timer); A.jobs.clear(); A.begun.clear(); A.kept.clear(); A.starting = false; } };
}
