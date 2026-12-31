// The unfolding is worked out beside the page: the window with the model stays alive, and «Остановить» ends the work at once.
// The page asks {job, parts, …}; what the worker cannot do itself — laying pieces flat — it asks back: {ask, body} → {answer, body}.
import { meshGraph, seamsFromUV } from './uv/seams.js';
import { findSeams } from './uv/unfold.js';
import { packIslands } from './uv/uv-pack.js';
import { coverage } from './uv/uv-measure.js';
import { buildUV } from './uv/uv-build.js';

const waits = new Map();
let count = 0;
const flatten = body => new Promise(ok => { count += 1; waits.set(count, ok); postMessage({ ask: count, body }, [body]); });
const say = words => postMessage({ say: words });

/** The same mesh as on the page: its edges get the same numbers there and here. ``hand`` — what a seam costs along each edge. */
function partOf({ pos, index, uv, seam, hand }) {
  const G = meshGraph(pos, index);
  return { pos, index, uv, G, seam, hand, cost: hand, found: uv ? seamsFromUV(G, uv, index) : Uint8Array.from(G.hard) };
}

const JOBS = {
  /** Where to cut a model so that every piece lies flat. */
  async propose({ parts, limit }) {
    const out = [];
    for (const one of parts) { const { G, cost } = partOf(one); out.push(await findSeams(G, cost, flatten, { limit, say })); }
    return out;
  },
  /** The islands by the seams that are given, laid flat and packed into one picture. */
  async cut({ parts, limit, size, pad }) {
    const { parts: laid, seams, score } = await buildUV(parts.map(partOf), 'mine', { flatten, say, pack: async (islands, options) => packIslands(islands, options) }, { limit, size, pad, overlap: uvs => coverage(uvs) });
    return { parts: laid, seams, score };
  },
};

onmessage = async ({ data }) => {
  if (data.answer) { waits.get(data.answer)(data.body); waits.delete(data.answer); return; }
  try { postMessage({ done: await JOBS[data.job](data) }); } catch (e) { postMessage({ error: e.message }); }
};
