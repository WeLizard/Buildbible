const SHA = /^[a-f0-9]{64}$/;
const RESOURCE = /^(?:t-[a-f0-9]{8}|d-[a-f0-9]{24})$/;
const MODEL = /\.(?:glb|gltf|fbx)$/i;

const shaOf = row => row?.sha256 || row?.sha || '';
const pathOf = row => typeof row?.path === 'string' ? row.path : '';

/** Resolve only the exact, explicitly selected project source in both the card and fresh package response. */
export function sourceFileForCard(card, request, liveSources) {
  if (!card || !request || request.root !== 'product' || !RESOURCE.test(request.thing || '') ||
      card.thing !== request.thing || !['character', 'prop'].includes(card.kind) ||
      !['rig', 'mesh'].includes(request.role) || !request.path || !SHA.test(request.sha256 || '') ||
      !Array.isArray(liveSources)) return null;
  if ((card.kind === 'character' && request.role !== 'rig') || (card.kind === 'prop' && request.role !== 'mesh')) return null;
  const wanted = `product:${request.path}`;
  if (!MODEL.test(request.path) || request.path.startsWith('/') || request.path.includes('\\') ||
      request.path.split('/').some(part => !part || part === '.' || part === '..')) return null;
  const inCard = (card.roles?.[request.role]?.source || []).filter(row => row?.state === 'source' &&
    row.path === wanted && row.role === request.role && row.thing === request.thing && row.kind === 'model');
  const live = liveSources.filter(row => row?.state === 'source' && row.path === wanted && row.role === request.role &&
    row.thing === request.thing && row.kind === 'model' && shaOf(row) === request.sha256 && row.ref);
  if (inCard.length !== 1 || live.length !== 1 || (inCard[0].ref && inCard[0].ref !== live[0].ref) ||
      !new RegExp(`^card:${request.thing}/${request.sha256}/[a-f0-9]{16}$`).test(live[0].ref) ||
      (shaOf(inCard[0]) && shaOf(inCard[0]) !== live[0].sha256 && shaOf(inCard[0]) !== live[0].sha)) return null;
  return { root: 'product', path: request.path, sha256: request.sha256, ref: live[0].ref,
    role: request.role, thing: request.thing, kind: 'model', source: live[0].source || 'product', state: 'source',
    file: live[0].file || request.path.split('/').pop() };
}
