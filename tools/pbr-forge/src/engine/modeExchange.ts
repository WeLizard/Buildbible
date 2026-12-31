import type { TextureLayer, MeshPartData } from '../types/studio';
import type { CompositedPBRMaps } from './layerCompositor';
import { createBlankLayer } from './presets';
import { registerCanvasAsset } from './textureRegistry';

export interface ModePacket {
  maps: Record<string, File>;
  model?: File;
  material?: number;
  uvEdited?: boolean;
}

interface ModeExchange {
  capture(targetId: string, mode: string, previous?: ModePacket): Promise<ModePacket | undefined>;
  receive(packet: ModePacket, mode: string): Promise<void>;
  pause(hidden: boolean): void;
}

declare global {
  interface Window { BBModeExchange?: ModeExchange; }
}

export const channels = {
  basecolor: { canvas: 'baseColor', source: 'imageDataUrl', enabled: 'affectBaseColor', factors: ['color', 'secondaryColor'] },
  normal: { canvas: 'normal', source: 'normalDataUrl', enabled: 'affectNormal', factors: ['normalStrength', 'color', 'secondaryColor'] },
  roughness: { canvas: 'roughness', source: 'roughnessDataUrl', enabled: 'affectRoughness', factors: ['roughness'] },
  metallic: { canvas: 'metallic', source: 'metallicDataUrl', enabled: 'affectMetallic', factors: ['metallic'] },
  ao: { canvas: 'ao', source: 'aoDataUrl', enabled: null, factors: [] },
  emissive: { canvas: 'emission', source: 'emissionDataUrl', enabled: 'affectEmission', factors: ['emissionColor', 'emissionIntensity'] },
} as const satisfies Record<string, {
  canvas: keyof CompositedPBRMaps;
  source: keyof TextureLayer;
  enabled: keyof TextureLayer | null;
  factors: readonly (keyof TextureLayer)[];
}>;
export type MapChannel = keyof typeof channels;
export const mapChannels = Object.keys(channels) as MapChannel[];

export function isFile(value: unknown): value is File {
  return Object.prototype.toString.call(value) === '[object File]';
}

export async function decodeMap(file: File): Promise<HTMLCanvasElement> {
  const bitmap = await createImageBitmap(file);
  try {
    const canvas = document.createElement('canvas');
    canvas.width = bitmap.width;
    canvas.height = bitmap.height;
    canvas.getContext('2d')!.drawImage(bitmap, 0, 0);
    return canvas;
  } finally { bitmap.close(); }
}

export function encodeMap(canvas: HTMLCanvasElement, channel: MapChannel): Promise<File> {
  return new Promise((resolve, reject) => canvas.toBlob(blob => {
    if (blob) resolve(new File([blob], `${channel}.png`, { type: 'image/png' }));
    else reject(new Error(`Не удалось передать карту ${channel}.`));
  }, 'image/png'));
}

export function withSharedMaps(layers: TextureLayer[], shared: TextureLayer | null): TextureLayer[] {
  if (!shared) return layers;
  const isBase = (layer: TextureLayer) => layer.type === 'glb-embedded' ||
    layer.id === 'layer-neutral-base' || layer.id === 'layer-smart-edge-wear';
  const afterBase = layers.reduce((after, layer, index) => isBase(layer) ? index + 1 : after, 0);
  return [...layers.slice(0, afterBase), shared, ...layers.slice(afterBase)];
}

export function sharedLayer(previous: TextureLayer | null, incoming: [MapChannel, HTMLCanvasElement][]): TextureLayer {
  const layer: TextureLayer = {
    ...createBlankLayer('fill'), ...previous, id: 'forge-shared-maps', type: 'glb-embedded',
    name: 'Карты из Студии', affectBaseColor: false, affectNormal: false,
    affectRoughness: false, affectMetallic: false, affectEmission: false,
  };
  for (const [channel, canvas] of incoming) layer[channels[channel].source] = registerCanvasAsset(canvas);
  for (const channel of mapChannels) {
    const { source, enabled } = channels[channel];
    if (enabled) layer[enabled] = Boolean(layer[source]);
  }
  return layer;
}

export function mapMark(layers: TextureLayer[], channel: MapChannel): string {
  const { source, enabled, factors } = channels[channel];
  return JSON.stringify(layers.flatMap(layer => {
    if (!layer.visible || !layer.opacity || (enabled ? !layer[enabled] : !layer[source])) return [];
    const tintMask = channel === 'roughness' || channel === 'metallic' || channel === 'emissive';
    const image = layer[source] ?? (layer.type === 'paint' && tintMask ? layer.imageDataUrl : undefined);
    if (layer.type === 'paint' && !image) return [];
    return [[layer.type, layer.opacity, layer.blendMode, image, layer.pattern,
      layer.patternScale, layer.smartMask, layer.maskThreshold, layer.maskContrast,
      layer.targetPartIndex, ...factors.map(key => layer[key])]];
  }));
}

export function changedUvs(original: MeshPartData[] | undefined, current: MeshPartData[] | undefined): boolean {
  if (!original || !current || original === current) return false;
  return original.length !== current.length || original.some(({ uvs, indices }, i) => {
    const part = current[i];
    return uvs.length !== part.uvs.length || indices.length !== part.indices.length ||
      uvs.some((value, j) => value !== part.uvs[j]) || indices.some((value, j) => value !== part.indices[j]);
  });
}
