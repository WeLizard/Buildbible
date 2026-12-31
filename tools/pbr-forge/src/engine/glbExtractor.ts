import * as THREE from 'three';
import type { EmbeddedTextureSet, MaterialSlotInfo, MeshBundle, MeshPartData } from '../types/studio';
import { registerCanvasAsset } from './textureRegistry';
import { unwrapMeshBundle } from './uvUnwrapper';
import { computeTopologyHash } from './uvValidator';

export type TextureChannelExtract = 'rgba' | 'r' | 'g' | 'b';

/**
 * Normalizes UV coordinates for glTF 2.0 assets:
 * glTF stores V=0 at top-left (paired with flipY=false), whereas Three.js CanvasTexture
 * and our 2D compositor use V=1 at top-left (flipY=true). Flipping V on import guarantees
 * pixel-exact alignment with embedded textures and lossless round-trip on GLB export.
 */
export function normalizeGltfUvCoordinates(uvs: Float32Array, isGltf: boolean): Float32Array {
  const out = new Float32Array(uvs.length);
  for (let i = 0; i < uvs.length; i += 2) {
    out[i] = uvs[i];
    out[i + 1] = isGltf ? 1 - uvs[i + 1] : uvs[i + 1];
  }
  return out;
}

/**
 * Extracts a single channel (R/G/B as grayscale) or full RGBA image from a raw pixel array.
 * Pure function suitable for unit testing and glTF metallicRoughness / occlusion channel splitting.
 */
export function extractChannelPixels(
  srcRgba: Uint8ClampedArray,
  channel: TextureChannelExtract,
): Uint8ClampedArray {
  if (channel === 'rgba') {
    return new Uint8ClampedArray(srcRgba);
  }
  const offset = channel === 'r' ? 0 : channel === 'g' ? 1 : 2;
  const out = new Uint8ClampedArray(srcRgba.length);
  for (let i = 0; i < srcRgba.length; i += 4) {
    const val = srcRgba[i + offset];
    out[i] = val;
    out[i + 1] = val;
    out[i + 2] = val;
    out[i + 3] = 255;
  }
  return out;
}

const MAX_EMBEDDED_TEXTURE_RES = 4096;

function textureImageToAsset(
  texture: THREE.Texture | null | undefined,
  channel: TextureChannelExtract,
  sourceCache: Map<string, { url: string; res: number }>,
  maxRes = MAX_EMBEDDED_TEXTURE_RES,
): { url: string; res: number } | undefined {
  if (!texture || typeof document === 'undefined') return undefined;
  const srcKey = `${texture.source?.uuid ?? texture.uuid}:${channel}`;
  const cached = sourceCache.get(srcKey);
  if (cached) return cached;

  const img = texture.image as
    | HTMLImageElement
    | HTMLCanvasElement
    | ImageBitmap
    | { width?: number; height?: number; data?: Uint8Array | Uint8ClampedArray }
    | undefined;
  if (!img) return undefined;

  const srcW = Number(img.width || 0);
  const srcH = Number(img.height || 0);
  if (srcW <= 0 || srcH <= 0) return undefined;

  // Preserve native 2K / 4K dimensions without downscaling (clamped only above 4096)
  const scale = Math.min(1, maxRes / Math.max(srcW, srcH));
  const targetW = Math.max(1, Math.round(srcW * scale));
  const targetH = Math.max(1, Math.round(srcH * scale));

  const canvas = document.createElement('canvas');
  canvas.width = targetW;
  canvas.height = targetH;
  const ctx = canvas.getContext('2d', { willReadFrequently: channel !== 'rgba' });
  if (!ctx) return undefined;

  if ('data' in img && img.data && img.data.length >= srcW * srcH * 4) {
    const tmp = document.createElement('canvas');
    tmp.width = srcW;
    tmp.height = srcH;
    const tctx = tmp.getContext('2d');
    if (!tctx) return undefined;
    const idata = tctx.createImageData(srcW, srcH);
    idata.data.set(img.data.subarray(0, srcW * srcH * 4));
    tctx.putImageData(idata, 0, 0);
    ctx.drawImage(tmp, 0, 0, targetW, targetH);
  } else {
    try {
      ctx.drawImage(img as CanvasImageSource, 0, 0, targetW, targetH);
    } catch {
      return undefined;
    }
  }

  if (channel !== 'rgba') {
    const imgData = ctx.getImageData(0, 0, targetW, targetH);
    const extracted = extractChannelPixels(imgData.data, channel);
    imgData.data.set(extracted);
    ctx.putImageData(imgData, 0, 0);
  }

  // Zero-copy in-memory 4K canvas asset (instant upload, zero PNG re-encode lag, zero loss!)
  const result = {
    url: registerCanvasAsset(canvas),
    res: Math.max(targetW, targetH),
  };
  sourceCache.set(srcKey, result);
  return result;
}

function extractEmbeddedTexturesFromMaterial(
  mat: THREE.Material | undefined,
  isGltf: boolean,
  sourceCache: Map<string, { url: string; res: number }>,
): EmbeddedTextureSet | undefined {
  if (!mat) return undefined;
  const std = mat as THREE.MeshStandardMaterial;

  const baseColor = textureImageToAsset(std.map, 'rgba', sourceCache);
  const normal = textureImageToAsset(std.normalMap, 'rgba', sourceCache);
  // glTF 2.0 spec: metallicRoughnessTexture encodes Roughness in Green (G) and Metallic in Blue (B);
  // occlusionTexture encodes AO in Red (R).
  const roughness = textureImageToAsset(std.roughnessMap, isGltf ? 'g' : 'r', sourceCache);
  const metallic = textureImageToAsset(std.metalnessMap, isGltf ? 'b' : 'r', sourceCache);
  const ao = textureImageToAsset(std.aoMap, 'r', sourceCache);
  const emission = textureImageToAsset(std.emissiveMap, 'rgba', sourceCache);

  const extractedChannels: string[] = [];
  if (baseColor) extractedChannels.push('BaseColor');
  if (normal) extractedChannels.push('Normal');
  if (roughness) extractedChannels.push('Roughness');
  if (metallic) extractedChannels.push('Metallic');
  if (ao) extractedChannels.push('AO');
  if (emission) extractedChannels.push('Emission');

  if (extractedChannels.length === 0) return undefined;

  const nativeResolution = Math.max(
    baseColor?.res ?? 0,
    normal?.res ?? 0,
    roughness?.res ?? 0,
    metallic?.res ?? 0,
    ao?.res ?? 0,
    emission?.res ?? 0,
  );

  return {
    baseColorDataUrl: baseColor?.url,
    normalDataUrl: normal?.url,
    roughnessDataUrl: roughness?.url,
    metallicDataUrl: metallic?.url,
    aoDataUrl: ao?.url,
    emissionDataUrl: emission?.url,
    sourceMaterialName: mat.name || undefined,
    nativeResolution: nativeResolution > 0 ? nativeResolution : undefined,
    extractedChannels,
  };
}

/**
 * Extracts a multi-part MeshBundle from any loaded GLB/GLTF/OBJ Object3D,
 * preserving authored UVs (aligned to CanvasTexture V orientation), splitting multi-material
 * primitives cleanly, and extracting per-material embedded PBR textures
 * (BaseColor, Normal, Roughness/Metallic/AO, Emission) for multi-atlas character GLBs.
 */
export function extractMeshBundleWithTextures(
  root: THREE.Object3D,
  fileName: string,
  isGltf: boolean,
): MeshBundle {
  root.updateMatrixWorld(true);

  interface RawExtracted {
    id: string;
    name: string;
    geometry: THREE.BufferGeometry;
    defaultColor: string;
    defaultRoughness: number;
    defaultMetalness: number;
    hasUv: boolean;
    materialKey: string;
    gltfMaterial?: number;
    materialName: string;
    embeddedTextures?: EmbeddedTextureSet;
  }

  const rawParts: RawExtracted[] = [];
  const extractedMatCache = new Map<THREE.Material, EmbeddedTextureSet | undefined>();
  const texSourceCache = new Map<string, { url: string; res: number }>();
  const matKeyMap = new Map<THREE.Material, string>();
  let bestEmbedded: EmbeddedTextureSet | undefined;
  let partIdx = 0;

  const getCachedTextures = (mat: THREE.Material | undefined): EmbeddedTextureSet | undefined => {
    if (!mat) return undefined;
    if (extractedMatCache.has(mat)) return extractedMatCache.get(mat);
    const ex = extractEmbeddedTexturesFromMaterial(mat, isGltf, texSourceCache);
    extractedMatCache.set(mat, ex);
    return ex;
  };

  const getMatProps = (mat: THREE.Material | undefined, fallbackIdx: number) => {
    let defaultColor = '#C8CED9';
    let defaultRoughness = 0.55;
    let defaultMetalness = 0.08;
    if (mat && 'color' in mat && mat.color instanceof THREE.Color) {
      defaultColor = `#${mat.color.getHexString()}`;
    }
    if (mat && 'roughness' in mat && typeof mat.roughness === 'number') {
      defaultRoughness = mat.roughness;
    }
    if (mat && 'metalness' in mat && typeof mat.metalness === 'number') {
      defaultMetalness = mat.metalness;
    }
    const extracted = getCachedTextures(mat);
    if (
      extracted &&
      (!bestEmbedded || extracted.extractedChannels.length > bestEmbedded.extractedChannels.length)
    ) {
      bestEmbedded = extracted;
    }
    const index = mat?.userData.glbMaterialIndex;
    const gltfMaterial = isGltf && Number.isInteger(index) && index >= 0 ? Number(index) : undefined;
    let materialKey = `default-${fallbackIdx}`;
    if (mat) {
      let existingKey = matKeyMap.get(mat);
      if (!existingKey) {
        // Because texSourceCache deduplicates by THREE.Texture source UUID, identical shared atlases
        // produce identical canvas-asset:// URLs while distinct atlases always have distinct URLs!
        const sig = extracted
          ? [
              extracted.baseColorDataUrl ?? '0',
              extracted.normalDataUrl ?? '0',
              extracted.roughnessDataUrl ?? '0',
              extracted.metallicDataUrl ?? '0',
              extracted.emissionDataUrl ?? '0',
            ].join('|')
          : '';
        existingKey = gltfMaterial !== undefined ? `gltf-${gltfMaterial}` : sig ? `tex-${sig}` : `mat-${mat.uuid}`;
        matKeyMap.set(mat, existingKey);
      }
      materialKey = existingKey;
    }
    const materialName = mat?.name || `Material ${fallbackIdx + 1}`;
    return { defaultColor, defaultRoughness, defaultMetalness, extracted, materialKey, gltfMaterial, materialName };
  };

  const pushSubGeo = (
    geo: THREE.BufferGeometry,
    baseName: string,
    mat: THREE.Material | undefined,
  ) => {
    const mp = getMatProps(mat, partIdx);
    rawParts.push({
      id: `mesh-${partIdx}`,
      name: baseName,
      geometry: geo,
      defaultColor: mp.defaultColor,
      defaultRoughness: mp.defaultRoughness,
      defaultMetalness: mp.defaultMetalness,
      hasUv: Boolean(geo.attributes.uv && geo.attributes.uv.count > 0),
      materialKey: mp.materialKey,
      gltfMaterial: mp.gltfMaterial,
      materialName: mp.materialName,
      embeddedTextures: mp.extracted,
    });
    partIdx++;
  };

  root.traverse((obj) => {
    if (!(obj as THREE.Mesh).isMesh) return;
    const mesh = obj as THREE.Mesh;
    const geo = mesh.geometry.clone();
    geo.applyMatrix4(mesh.matrixWorld);
    if (!geo.attributes.normal) {
      geo.computeVertexNormals();
    }

    if (Array.isArray(mesh.material) && geo.groups && geo.groups.length > 1) {
      // Split multi-material primitives by geometry.groups so each material retains its own atlas
      const idxAttr = geo.index;
      for (let gi = 0; gi < geo.groups.length; gi++) {
        const grp = geo.groups[gi];
        const mat = mesh.material[grp.materialIndex ?? 0];
        const subGeo = new THREE.BufferGeometry();
        subGeo.setAttribute('position', geo.attributes.position);
        subGeo.setAttribute('normal', geo.attributes.normal);
        if (geo.attributes.uv) subGeo.setAttribute('uv', geo.attributes.uv);

        const count = grp.count === Infinity
          ? (idxAttr ? idxAttr.count : geo.attributes.position.count) - grp.start
          : grp.count;
        if (count <= 0) continue;

        const subIdx = new Uint32Array(count);
        for (let k = 0; k < count; k++) {
          subIdx[k] = idxAttr ? idxAttr.getX(grp.start + k) : grp.start + k;
        }
        subGeo.setIndex(new THREE.BufferAttribute(subIdx, 1));
        pushSubGeo(
          subGeo,
          `${mesh.name || `Mesh ${partIdx + 1}`}${mat?.name ? ` (${mat.name})` : ` #${gi + 1}`}`,
          mat,
        );
      }
      geo.dispose();
    } else {
      const mat = Array.isArray(mesh.material) ? mesh.material[0] : mesh.material;
      pushSubGeo(geo, mesh.name || `Mesh Part ${partIdx + 1}`, mat);
    }
  });

  if (rawParts.length === 0) {
    throw new Error('В загруженном файле не найдено ни одного полигонального меша.');
  }

  const hasEmbeddedUvs = rawParts.every((p) => p.hasUv);

  const parts: MeshPartData[] = rawParts.map((spec, idx) => {
    const geo = spec.geometry;
    if (!geo.index) {
      const count = geo.attributes.position.count;
      const indices = new Uint32Array(count);
      for (let i = 0; i < count; i++) indices[i] = i;
      geo.setIndex(new THREE.BufferAttribute(indices, 1));
    }

    const posAttr = geo.attributes.position;
    const nrmAttr = geo.attributes.normal;
    const uvAttr = geo.attributes.uv;
    const idxAttr = geo.index!;

    // Compact referenced vertices when split from a shared multi-material vertex buffer
    const usedVertMap = new Map<number, number>();
    const compactOldIds: number[] = [];
    const indices = new Uint32Array(idxAttr.count);
    for (let i = 0; i < idxAttr.count; i++) {
      const oldV = idxAttr.getX(i);
      let newV = usedVertMap.get(oldV);
      if (newV === undefined) {
        newV = compactOldIds.length;
        usedVertMap.set(oldV, newV);
        compactOldIds.push(oldV);
      }
      indices[i] = newV;
    }

    const vCount = compactOldIds.length;
    const positions = new Float32Array(vCount * 3);
    const normals = new Float32Array(vCount * 3);
    const rawUvs = new Float32Array(vCount * 2);

    for (let i = 0; i < vCount; i++) {
      const oldI = compactOldIds[i];
      positions[i * 3] = posAttr.getX(oldI);
      positions[i * 3 + 1] = posAttr.getY(oldI);
      positions[i * 3 + 2] = posAttr.getZ(oldI);

      normals[i * 3] = nrmAttr.getX(oldI);
      normals[i * 3 + 1] = nrmAttr.getY(oldI);
      normals[i * 3 + 2] = nrmAttr.getZ(oldI);

      if (uvAttr) {
        rawUvs[i * 2] = uvAttr.getX(oldI);
        rawUvs[i * 2 + 1] = uvAttr.getY(oldI);
      } else {
        rawUvs[i * 2] = (positions[i * 3] + 1) * 0.5;
        rawUvs[i * 2 + 1] = (positions[i * 3 + 1] + 1) * 0.5;
      }
    }

    // Only flip V when importing glTF/GLB with authored UVs so embedded textures align pixel-exact
    const uvs = normalizeGltfUvCoordinates(rawUvs, isGltf && spec.hasUv);
    geo.dispose();

    return {
      id: spec.id,
      name: spec.name,
      partIndex: idx,
      positions,
      normals,
      uvs,
      originalUvs: new Float32Array(uvs),
      indices,
      defaultColor: spec.defaultColor,
      defaultRoughness: spec.defaultRoughness,
      defaultMetalness: spec.defaultMetalness,
      materialName: spec.materialName,
      embeddedTextures: spec.embeddedTextures,
    };
  });

  // Group parts into Material Slots (preserving distinct texture atlases like cybercat_suit + cybercat_hair)
  const slotMap = new Map<
    string,
    MaterialSlotInfo
  >();
  rawParts.forEach((spec, idx) => {
    const existing = slotMap.get(spec.materialKey);
    if (existing) {
      existing.partIndices.push(idx);
      if (
        spec.embeddedTextures &&
        (!existing.embeddedTextures ||
          spec.embeddedTextures.extractedChannels.length >
            existing.embeddedTextures.extractedChannels.length)
      ) {
        existing.embeddedTextures = spec.embeddedTextures;
      }
    } else {
      slotMap.set(spec.materialKey, {
        id: `slot-${slotMap.size}`,
        name: spec.materialName,
        gltfMaterial: spec.gltfMaterial,
        partIndices: [idx],
        embeddedTextures: spec.embeddedTextures,
      });
    }
  });
  const materialSlots = Array.from(slotMap.values());

  // Normalize physical size to ~1.65m max dimension and ground bottom at y = 0
  let minX = Infinity, minY = Infinity, minZ = Infinity;
  let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
  for (const part of parts) {
    const p = part.positions;
    for (let i = 0; i < p.length; i += 3) {
      if (p[i] < minX) minX = p[i];
      if (p[i] > maxX) maxX = p[i];
      if (p[i + 1] < minY) minY = p[i + 1];
      if (p[i + 1] > maxY) maxY = p[i + 1];
      if (p[i + 2] < minZ) minZ = p[i + 2];
      if (p[i + 2] > maxZ) maxZ = p[i + 2];
    }
  }

  const cx = (minX + maxX) * 0.5;
  const cz = (minZ + maxZ) * 0.5;
  const maxDim = Math.max(1e-4, maxX - minX, maxY - minY, maxZ - minZ);
  const scale = 1.65 / maxDim;

  for (const part of parts) {
    const p = part.positions;
    for (let i = 0; i < p.length; i += 3) {
      p[i] = (p[i] - cx) * scale;
      p[i + 1] = (p[i + 1] - minY) * scale;
      p[i + 2] = (p[i + 2] - cz) * scale;
    }
  }

  let totalVertices = 0;
  let totalTriangles = 0;
  for (const p of parts) {
    totalVertices += p.positions.length / 3;
    totalTriangles += p.indices.length / 3;
  }

  let bundle: MeshBundle = {
    id: `upload-${Date.now()}`,
    name: fileName,
    source: 'uploaded',
    parts,
    totalVertices,
    totalTriangles,
    boundsMin: [(minX - cx) * scale, 0, (minZ - cz) * scale],
    boundsMax: [(maxX - cx) * scale, (maxY - minY) * scale, (maxZ - cz) * scale],
    topologyHash: computeTopologyHash(parts),
    hasEmbeddedUvs,
    embeddedTextures: bestEmbedded,
    materialSlots,
  };

  // Only auto-unwrap if the uploaded mesh did NOT contain its own UV coordinates
  if (!hasEmbeddedUvs) {
    bundle = unwrapMeshBundle(bundle, {
      method: 'smart-angle',
      angleLimitDeg: 55,
      islandPaddingPx: 8,
      islandMarginPx: 8,
      paddingAtlasRes: 1024,
      lockOrientation: true,
      normalizeTexelDensity: true,
      canonicalMode: false,
    });
    for (const p of bundle.parts) {
      p.originalUvs = new Float32Array(p.uvs);
    }
    bundle = {
      ...bundle,
      originalPartsSnapshot: undefined,
      topologyHash: computeTopologyHash(bundle.parts),
      hasEmbeddedUvs: false,
    };
  }

  return bundle;
}

/**
 * Neutral studio Calibration Shader Ball (UV Sphere) for testing materials/shaders
 * only when explicitly requested by the user without uploading a GLB asset.
 */
export function createCalibrationSphereBundle(): MeshBundle {
  const sphereGeo = new THREE.SphereGeometry(0.68, 40, 28);
  sphereGeo.translate(0, 0.72, 0);
  const mesh = new THREE.Mesh(
    sphereGeo,
    new THREE.MeshStandardMaterial({ color: '#AEB6C4', roughness: 0.45, metalness: 0.15 }),
  );
  mesh.name = 'Calibration Shader Sphere';
  const group = new THREE.Group();
  group.add(mesh);

  const bundle = extractMeshBundleWithTextures(group, 'Calibration Shader Ball', false);
  sphereGeo.dispose();
  (mesh.material as THREE.Material).dispose();
  return {
    ...bundle,
    id: 'calibration-sphere',
    source: 'calibration',
    hasEmbeddedUvs: true,
  };
}
