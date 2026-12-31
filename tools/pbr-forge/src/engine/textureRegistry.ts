/**
 * Zero-copy in-memory registry for full-resolution (up to 4K 4096x4096) HTMLCanvasElement textures
 * extracted from uploaded GLB/GLTF models or composited layers.
 * Avoids multi-second PNG base64 encode/decode stalls while preserving 100% native pixel fidelity.
 */

const CANVAS_REGISTRY = new Map<string, HTMLCanvasElement>();
let nextId = 1;

export const CANVAS_ASSET_PREFIX = 'canvas-asset://';

export function isCanvasAssetUrl(url: string | undefined | null): url is string {
  return typeof url === 'string' && url.startsWith(CANVAS_ASSET_PREFIX);
}

export function registerCanvasAsset(canvas: HTMLCanvasElement): string {
  const key = `${CANVAS_ASSET_PREFIX}${nextId++}`;
  CANVAS_REGISTRY.set(key, canvas);
  return key;
}

export function unregisterCanvasAsset(url: string | undefined | null): void {
  if (isCanvasAssetUrl(url)) {
    CANVAS_REGISTRY.delete(url);
  }
}

export function getRegisteredCanvas(url: string | undefined | null): HTMLCanvasElement | undefined {
  if (!isCanvasAssetUrl(url)) return undefined;
  return CANVAS_REGISTRY.get(url);
}

export function getTextureAssetDimensions(url: string | undefined | null): { width: number; height: number } | null {
  const c = getRegisteredCanvas(url);
  if (!c) return null;
  return { width: c.width, height: c.height };
}

export function clearUnusedCanvasAssets(keepUrls?: Set<string>): void {
  if (!keepUrls) {
    CANVAS_REGISTRY.clear();
    return;
  }
  for (const key of Array.from(CANVAS_REGISTRY.keys())) {
    if (!keepUrls.has(key)) {
      CANVAS_REGISTRY.delete(key);
    }
  }
}
