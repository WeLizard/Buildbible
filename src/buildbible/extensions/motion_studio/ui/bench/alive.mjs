// What of a figure moves by itself with no word from a person: a tail, ears, hair and clothes on bones of their own get the usual
// springs. The file for a game (pack_cli.mjs), the look over the movements (moves_cli.mjs) and the page of a build swing them alike.
import { refit } from './bodyfit.mjs';
import { livelyParts, newPhysics, usualChain } from './springs.mjs';

/** The bones something is seen of: skin they lead or a thing that hangs on them. */
function seen(perf) {
  const index = new Map(perf.bones.map((b, i) => [b, i])), out = new Set();
  perf.root.traverse(o => {
    if (!o.isMesh) return;
    for (let p = o.parent; p; p = p.parent) if (index.has(p)) { out.add(index.get(p)); break; }
    const { skinIndex, skinWeight } = o.isSkinnedMesh ? o.geometry.attributes : {}, own = o.skeleton?.bones.map(b => index.get(b));
    if (skinIndex) for (let p = 0; p < skinIndex.count; p += 1) for (let k = 0; k < 4; k += 1) if (skinWeight.getComponent(p, k) > 0.01) out.add(own[skinIndex.getComponent(p, k)]);
  });
  return out;
}

/** ``{ physics, parts }``: the springs and the parts of the skeleton they are for; ``only`` — the names of the parts that need them. */
export function usualSprings(T, perf, only = null) {
  const held = seen(perf), parts = livelyParts(perf.rig).filter(p => p.bones.some(i => held.has(i)) && (!only || only.includes(p.id))), physics = newPhysics();
  for (const part of parts) physics.chains[part.id] = usualChain(perf, part);
  if (parts.length) refit(T, perf, physics, 'few');
  return { physics, parts };
}
