/**
 * The capture page lives inside BuildBible (the tool «Лицо из видео», tab «Живой захват»): BuildBible serves
 * the page and its files and runs its actions; the page has no server of its own and makes no external
 * requests. Frames for Faceit, the model files of GNM/GLR v4 and the take saved into the project all go
 * through BuildBible.
 */

export const TOOL_ID = 'face-capture';
export const BASE_URL: string = (import.meta as { env?: { BASE_URL?: string } }).env?.BASE_URL || '/';

export function projectId(): string {
  try {
    return new URLSearchParams(window.location.search).get('project') || '';
  } catch {
    return '';
  }
}

async function readJson(response: Response): Promise<any> {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body?.detail === 'string' ? body.detail : `HTTP ${response.status}`;
    throw new Error(detail);
  }
  return body;
}

/** An action of the BuildBible tool «face-capture» (see extensions/workbench/face_capture.py). */
export async function bridgeAction<T = any>(action: string, payload: Record<string, unknown>, timeoutMs = 10000): Promise<T> {
  const response = await fetch(`/api/workbench/tools/${TOOL_ID}/action`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, payload }),
    signal: AbortSignal.timeout(timeoutMs),
  });
  return readJson(response);
}

/** Store a file made on this page as a new asset of the project (the same route as the Studio's uploads). */
export async function saveAsset(asset: string, name: string, text: string): Promise<{ asset: string }> {
  const project = projectId();
  if (!project) throw new Error('Страница открыта не из проекта: откройте «Лицо из видео» в проекте BuildBible');
  const bytes = new TextEncoder().encode(text);
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  const response = await fetch(`/api/connected/${encodeURIComponent(project)}/assets/upload`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ asset, name, data_base64: btoa(binary) }),
  });
  return readJson(response);
}

/** The project's assets, to pick a free name for a new take. */
export async function projectAssets(): Promise<string[]> {
  const project = projectId();
  if (!project) return [];
  const response = await fetch(`/api/connected/${encodeURIComponent(project)}/workbench`);
  const body = await readJson(response);
  return Array.isArray(body?.assets) ? body.assets.map((a: { asset: string }) => a.asset) : [];
}
