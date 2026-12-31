/** Load the exact GLB resource that BuildBible passed to Projection Studio. */
export async function readProjectionResource(project, { fetcher = globalThis.fetch, subtle = globalThis.crypto?.subtle } = {}) {
  const resource = await project.resourceInput('projection');
  if (!resource) return null;
  const path = String(resource.path || '');
  const name = String(resource.title || '');
  const acceptedPackage = resource.root === 'companion' && /^packages\/t-[0-9a-f]{8}\/v[1-9][0-9]*\/[^/\\:]+\.glb$/i.test(path);
  const sourceRef = /^card:((?:t-[0-9a-f]{8}|d-[0-9a-f]{24}))\/([0-9a-f]{64})\/([0-9a-f]{16})$/.exec(String(resource.ref || ''));
  const cardSource = resource.root === 'product' && resource.state === 'source' && !!sourceRef &&
    sourceRef[2] === resource.sha && /\.glb$/i.test(path) &&
    path.split('/').every(part => part && part !== '.' && part !== '..' && !/[\\:]/.test(part));
  if ((!acceptedPackage && !cardSource) || name !== path.split('/').pop() ||
      !/^[0-9a-f]{64}$/.test(resource.sha || '') || typeof resource.url !== 'string') {
    throw new Error('В карточке нет подходящего GLB. Откройте его заново из карточки вещи.');
  }
  const { buffer } = await checkedResourceBytes(resource, { fetcher, subtle });
  return { buffer, name, path, root: resource.root, role: resource.role || '', sha: resource.sha, ref: resource.ref || '' };
}

/** Consume this buffer directly. A second GET by path could return different bytes. */
export async function checkedResourceBytes(resource, { fetcher = globalThis.fetch, subtle = globalThis.crypto?.subtle } = {}) {
  if (typeof fetcher !== 'function' || !subtle) throw new Error('Браузер не умеет безопасно проверить SHA-256 этого файла.');
  const response = await fetcher(resource.url, { cache: 'no-store' });
  if (!response?.ok) throw new Error(`Файл не прочитался (${response?.status || 'нет ответа'}).`);
  const buffer = await response.arrayBuffer();
  const digest = Array.from(new Uint8Array(await subtle.digest('SHA-256', buffer)), n => n.toString(16).padStart(2, '0')).join('');
  if (digest !== resource.sha) throw new Error('Файл успел измениться после проверки карточки. Откройте его заново.');
  return { buffer, type: response.headers?.get('Content-Type') || '' };
}
