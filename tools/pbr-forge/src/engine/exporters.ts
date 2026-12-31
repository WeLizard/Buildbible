import * as THREE from 'three';
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js';
import type {
  ExportImageFormat,
  ExportMapSelection,
  ExportResolution,
  MeshBundle,
} from '../types/studio';
import type { CompositedPBRMaps } from './layerCompositor';
import { packOrmCanvas } from './layerCompositor';
import { getRegisteredCanvas } from './textureRegistry';

/**
 * Encodes RGBA pixel data into an authentic uncompressed 32-bit Targa (.tga) binary buffer.
 * Origin is top-left (descriptor bit 5 = 0x20), channels stored in BGRA order per TGA 2.0 spec.
 */
export function encodeTGA(rgba: Uint8ClampedArray, width: number, height: number): Uint8Array {
  const headerSize = 18;
  const pixelBytes = width * height * 4;
  const out = new Uint8Array(headerSize + pixelBytes);

  out[2] = 2; // uncompressed true-color image
  out[12] = width & 0xff;
  out[13] = (width >> 8) & 0xff;
  out[14] = height & 0xff;
  out[15] = (height >> 8) & 0xff;
  out[16] = 32; // 32 bits per pixel (BGRA)
  out[17] = 0x28; // top-left origin + 8 alpha bits

  let dst = headerSize;
  for (let i = 0; i < rgba.length; i += 4) {
    out[dst++] = rgba[i + 2]; // B
    out[dst++] = rgba[i + 1]; // G
    out[dst++] = rgba[i];     // R
    out[dst++] = rgba[i + 3]; // A
  }
  return out;
}

/**
 * Encodes RGBA pixel data into a standard 24-bit Windows Bitmap (.bmp) binary buffer.
 */
export function encodeBMP(rgba: Uint8ClampedArray, width: number, height: number): Uint8Array {
  const rowStride = (width * 3 + 3) & ~3;
  const pixelDataSize = rowStride * height;
  const fileSize = 54 + pixelDataSize;
  const out = new Uint8Array(fileSize);
  const dv = new DataView(out.buffer);

  // BITMAPFILEHEADER (14 bytes)
  out[0] = 0x42; // 'B'
  out[1] = 0x4d; // 'M'
  dv.setUint32(2, fileSize, true);
  dv.setUint32(10, 54, true);

  // BITMAPINFOHEADER (40 bytes)
  dv.setUint32(14, 40, true);
  dv.setInt32(18, width, true);
  dv.setInt32(22, height, true); // positive = bottom-up
  dv.setUint16(26, 1, true);     // planes
  dv.setUint16(28, 24, true);    // bpp
  dv.setUint32(34, pixelDataSize, true);

  for (let y = 0; y < height; y++) {
    const srcY = height - 1 - y;
    const dstRow = 54 + y * rowStride;
    for (let x = 0; x < width; x++) {
      const s = (srcY * width + x) * 4;
      const d = dstRow + x * 3;
      out[d] = rgba[s + 2];     // B
      out[d + 1] = rgba[s + 1]; // G
      out[d + 2] = rgba[s];     // R
    }
  }
  return out;
}

// Standard IEEE 802.3 CRC32 table for ZIP archive integrity
const CRC32_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    table[i] = c >>> 0;
  }
  return table;
})();

export function crc32(data: Uint8Array): number {
  let crc = 0xffffffff;
  for (let i = 0; i < data.length; i++) {
    crc = CRC32_TABLE[(crc ^ data[i]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

export interface ZipEntryInput {
  name: string;
  data: Uint8Array;
}

function encodeDosDateTime(date = new Date()): { dosTime: number; dosDate: number } {
  const year = Math.max(1980, Math.min(2107, date.getFullYear()));
  const month = date.getMonth() + 1;
  const day = date.getDate();
  const hours = date.getHours();
  const minutes = date.getMinutes();
  const seconds = Math.floor(date.getSeconds() / 2);
  const dosTime = ((hours & 0x1f) << 11) | ((minutes & 0x3f) << 5) | (seconds & 0x1f);
  const dosDate = (((year - 1980) & 0x7f) << 9) | ((month & 0x0f) << 5) | (day & 0x1f);
  return { dosTime, dosDate };
}

interface PreparedZipEntry {
  nameBytes: Uint8Array;
  compressed: Uint8Array;
  uncompressedSize: number;
  checksum: number;
  method: 0 | 8;
}

function assembleZipBytes(prepared: PreparedZipEntry[], timestamp = new Date()): Uint8Array {
  const { dosTime, dosDate } = encodeDosDateTime(timestamp);
  const localParts: Uint8Array[] = [];
  const centralParts: Uint8Array[] = [];
  let offset = 0;

  for (const item of prepared) {
    const { nameBytes, compressed, uncompressedSize, checksum, method } = item;

    // Local file header (30 bytes + name)
    const lh = new Uint8Array(30 + nameBytes.length);
    const ldv = new DataView(lh.buffer);
    ldv.setUint32(0, 0x04034b50, true);
    ldv.setUint16(4, 20, true); // version needed (2.0 supports Store & Deflate)
    ldv.setUint16(8, method, true);
    ldv.setUint16(10, dosTime, true);
    ldv.setUint16(12, dosDate, true);
    ldv.setUint32(14, checksum, true);
    ldv.setUint32(18, compressed.length, true);
    ldv.setUint32(22, uncompressedSize, true);
    ldv.setUint16(26, nameBytes.length, true);
    lh.set(nameBytes, 30);

    localParts.push(lh, compressed);

    // Central directory header (46 bytes + name)
    const ch = new Uint8Array(46 + nameBytes.length);
    const cdv = new DataView(ch.buffer);
    cdv.setUint32(0, 0x02014b50, true);
    cdv.setUint16(4, 20, true);
    cdv.setUint16(6, 20, true);
    cdv.setUint16(10, method, true);
    cdv.setUint16(12, dosTime, true);
    cdv.setUint16(14, dosDate, true);
    cdv.setUint32(16, checksum, true);
    cdv.setUint32(20, compressed.length, true);
    cdv.setUint32(24, uncompressedSize, true);
    cdv.setUint16(28, nameBytes.length, true);
    cdv.setUint32(42, offset, true);
    ch.set(nameBytes, 46);
    centralParts.push(ch);

    offset += lh.length + compressed.length;
  }

  const cdOffset = offset;
  let cdSize = 0;
  for (const cp of centralParts) cdSize += cp.length;

  // End of Central Directory (22 bytes)
  const eocd = new Uint8Array(22);
  const edv = new DataView(eocd.buffer);
  edv.setUint32(0, 0x06054b50, true);
  edv.setUint16(8, prepared.length, true);
  edv.setUint16(10, prepared.length, true);
  edv.setUint32(12, cdSize, true);
  edv.setUint32(16, cdOffset, true);

  const totalLen = cdOffset + cdSize + 22;
  const out = new Uint8Array(totalLen);
  let pos = 0;
  for (const p of localParts) {
    out.set(p, pos);
    pos += p.length;
  }
  for (const p of centralParts) {
    out.set(p, pos);
    pos += p.length;
  }
  out.set(eocd, pos);
  return out;
}

/**
 * Builds a compliant uncompressed (Store method 0) PKZIP (.zip) archive synchronously
 * with verified CRC32 checksums, current DOS timestamps, and Central Directory records.
 */
export function buildZipArchive(entries: ZipEntryInput[]): Uint8Array {
  const encoder = new TextEncoder();
  const prepared: PreparedZipEntry[] = entries.map((entry) => ({
    nameBytes: encoder.encode(entry.name),
    compressed: entry.data,
    uncompressedSize: entry.data.length,
    checksum: crc32(entry.data),
    method: 0,
  }));
  return assembleZipBytes(prepared);
}

async function deflateRawBytes(input: Uint8Array): Promise<Uint8Array | null> {
  if (typeof CompressionStream === 'undefined' || input.length < 64) return null;
  try {
    const cs = new CompressionStream('deflate-raw');
    const writer = cs.writable.getWriter();
    const copy = new Uint8Array(input.byteLength);
    copy.set(input);
    const writePromise = writer.write(copy).then(() => writer.close());
    const reader = cs.readable.getReader();
    const chunks: Uint8Array[] = [];
    let total = 0;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      if (value) {
        chunks.push(value);
        total += value.byteLength;
      }
    }
    await writePromise;
    const out = new Uint8Array(total);
    let pos = 0;
    for (const c of chunks) {
      out.set(c, pos);
      pos += c.byteLength;
    }
    return out;
  } catch {
    return null;
  }
}

/**
 * Builds a PKZIP (.zip) archive using native DEFLATE (method 8) whenever compression
 * shrinks the entry (e.g., TGA, BMP, JSON), automatically falling back to Store (method 0)
 * for already-compressed formats (PNG/JPEG/WebP) or environments without CompressionStream.
 */
export async function buildCompressedZipArchive(entries: ZipEntryInput[]): Promise<Uint8Array> {
  const encoder = new TextEncoder();
  const prepared: PreparedZipEntry[] = [];
  for (const entry of entries) {
    const nameBytes = encoder.encode(entry.name);
    const checksum = crc32(entry.data);
    const deflated = await deflateRawBytes(entry.data);
    if (deflated && deflated.length < entry.data.length) {
      prepared.push({
        nameBytes,
        compressed: deflated,
        uncompressedSize: entry.data.length,
        checksum,
        method: 8,
      });
    } else {
      prepared.push({
        nameBytes,
        compressed: entry.data,
        uncompressedSize: entry.data.length,
        checksum,
        method: 0,
      });
    }
  }
  return assembleZipBytes(prepared);
}

function resizeCanvas(src: HTMLCanvasElement, targetSize: number): HTMLCanvasElement {
  if (src.width === targetSize && src.height === targetSize) return src;
  const out = document.createElement('canvas');
  out.width = targetSize;
  out.height = targetSize;
  const ctx = out.getContext('2d')!;
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(src, 0, 0, targetSize, targetSize);
  return out;
}

export function renderUVWireframeCanvas(
  bundle: MeshBundle,
  size: number,
  partIndices?: number[],
): HTMLCanvasElement {
  const c = document.createElement('canvas');
  c.width = size;
  c.height = size;
  const ctx = c.getContext('2d')!;
  ctx.fillStyle = '#0f1115';
  ctx.fillRect(0, 0, size, size);

  ctx.strokeStyle = 'rgba(229, 160, 13, 0.65)';
  ctx.lineWidth = Math.max(0.75, size / 1024);

  const partList =
    partIndices && partIndices.length > 0
      ? partIndices.map((idx) => bundle.parts[idx]).filter(Boolean)
      : bundle.parts;

  for (const part of partList) {
    const uv = part.uvs;
    const idx = part.indices;
    ctx.beginPath();
    for (let t = 0; t < idx.length; t += 3) {
      const i0 = idx[t], i1 = idx[t + 1], i2 = idx[t + 2];
      const x0 = uv[i0 * 2] * size, y0 = (1 - uv[i0 * 2 + 1]) * size;
      const x1 = uv[i1 * 2] * size, y1 = (1 - uv[i1 * 2 + 1]) * size;
      const x2 = uv[i2 * 2] * size, y2 = (1 - uv[i2 * 2 + 1]) * size;
      ctx.moveTo(x0, y0);
      ctx.lineTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.closePath();
    }
    ctx.stroke();
  }
  return c;
}

export async function encodeCanvasToFormat(
  canvas: HTMLCanvasElement,
  format: ExportImageFormat,
  resolution: ExportResolution,
  jpegQuality = 0.94,
): Promise<{ bytes: Uint8Array; mime: string; ext: string }> {
  const scaled = resizeCanvas(canvas, resolution);
  if (format === 'tga') {
    const ctx = scaled.getContext('2d')!;
    const rgba = ctx.getImageData(0, 0, resolution, resolution).data;
    return { bytes: encodeTGA(rgba, resolution, resolution), mime: 'image/x-tga', ext: 'tga' };
  }
  if (format === 'bmp') {
    const ctx = scaled.getContext('2d')!;
    const rgba = ctx.getImageData(0, 0, resolution, resolution).data;
    return { bytes: encodeBMP(rgba, resolution, resolution), mime: 'image/bmp', ext: 'bmp' };
  }

  const mime = format === 'jpeg' ? 'image/jpeg' : format === 'webp' ? 'image/webp' : 'image/png';
  const ext = format === 'jpeg' ? 'jpg' : format;

  const blob = await new Promise<Blob>((resolve, reject) => {
    scaled.toBlob(
      (b) => (b ? resolve(b) : reject(new Error(`Не удалось закодировать ${format.toUpperCase()}`))),
      mime,
      format === 'png' ? undefined : jpegQuality,
    );
  });
  const buf = new Uint8Array(await blob.arrayBuffer());
  return { bytes: buf, mime, ext };
}

export function triggerBinaryDownload(bytes: Uint8Array, fileName: string, mime: string): void {
  const exactSlice = bytes.slice();
  const blob = new Blob([exactSlice.buffer], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

export async function exportPBRMaterialPackZip(
  bundle: MeshBundle,
  maps: CompositedPBRMaps,
  selection: ExportMapSelection,
  format: ExportImageFormat,
  resolution: ExportResolution,
  partIndices?: number[],
): Promise<{ fileName: string; fileCount: number; totalBytes: number }> {
  const safeBase = bundle.name.replace(/[^a-zA-Z0-9_-]+/g, '_').replace(/^_+|_+$/g, '') || 'PBR_Asset';
  const entries: ZipEntryInput[] = [];

  const mapList: [keyof ExportMapSelection, string, HTMLCanvasElement | null][] = [
    ['baseColor', 'BaseColor', maps.baseColor],
    ['normal', 'Normal', maps.normal],
    ['roughness', 'Roughness', maps.roughness],
    ['metallic', 'Metallic', maps.metallic],
    ['ao', 'AO', maps.ao],
    ['orm', 'ORM', maps.orm],
    ['emission', 'Emission', maps.emission],
    ['uvWireframe', 'UV_Layout', null],
  ];

  const includedMaps: string[] = [];

  for (const [key, suffix, canvas] of mapList) {
    if (!selection[key]) continue;
    const srcCanvas =
      key === 'uvWireframe'
        ? renderUVWireframeCanvas(bundle, resolution, partIndices)
        : key === 'orm'
          ? packOrmCanvas(maps.ao, maps.roughness, maps.metallic, resolution)
          : canvas!;
    const encoded = await encodeCanvasToFormat(srcCanvas, format, resolution);
    const fname = `${safeBase}_${suffix}_${resolution}.${encoded.ext}`;
    entries.push({ name: fname, data: encoded.bytes });
    includedMaps.push(fname);
  }

  const manifest = {
    asset: bundle.name,
    engine: 'PBR Forge Studio + ProPBRPainter v4.2',
    resolution,
    format: format.toUpperCase(),
    channelConvention: {
      baseColor: 'sRGB',
      normal: 'OpenGL Tangent-Space (+Y up)',
      orm: 'R=AmbientOcclusion, G=Roughness, B=Metallic (glTF 2.0)',
      roughness: 'Linear Grayscale',
      metallic: 'Linear Grayscale',
    },
    topologyHash: bundle.topologyHash,
    parts: bundle.parts.map((p) => ({ name: p.name, vertices: p.positions.length / 3, triangles: p.indices.length / 3 })),
    files: includedMaps,
    exportedAt: new Date().toISOString(),
  };

  entries.push({
    name: `${safeBase}_material_manifest.json`,
    data: new TextEncoder().encode(JSON.stringify(manifest, null, 2)),
  });

  const zipBytes = await buildCompressedZipArchive(entries);
  const zipName = `${safeBase}_PBR_${resolution}_${format.toUpperCase()}.zip`;
  triggerBinaryDownload(zipBytes, zipName, 'application/zip');
  return { fileName: zipName, fileCount: entries.length, totalBytes: zipBytes.byteLength };
}

function loadCanvasFromDataUrl(
  dataUrl: string,
  resolution: number,
): Promise<HTMLCanvasElement | null> {
  const regCanvas = getRegisteredCanvas(dataUrl);
  if (regCanvas) {
    const target = Math.min(resolution, Math.max(regCanvas.width, regCanvas.height));
    return Promise.resolve(resizeCanvas(regCanvas, target));
  }
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      const c = document.createElement('canvas');
      const w = Math.min(resolution, img.width || resolution);
      const h = Math.min(resolution, img.height || resolution);
      c.width = w;
      c.height = h;
      const ctx = c.getContext('2d')!;
      ctx.drawImage(img, 0, 0, w, h);
      resolve(c);
    };
    img.onerror = () => resolve(null);
    img.src = dataUrl;
  });
}

function makeSolidChannelCanvas(size: number, grayByte: number): HTMLCanvasElement {
  const c = document.createElement('canvas');
  c.width = size;
  c.height = size;
  const ctx = c.getContext('2d')!;
  ctx.fillStyle = `rgb(${grayByte},${grayByte},${grayByte})`;
  ctx.fillRect(0, 0, size, size);
  return c;
}

function hasNonBlackPixels(canvas: HTMLCanvasElement): boolean {
  const probeSize = Math.min(128, Math.max(16, canvas.width));
  const probe = resizeCanvas(canvas, probeSize);
  const ctx = probe.getContext('2d');
  if (!ctx) return false;
  const data = ctx.getImageData(0, 0, probeSize, probeSize).data;
  for (let i = 0; i < data.length; i += 4) {
    if (data[i] > 3 || data[i + 1] > 3 || data[i + 2] > 3) return true;
  }
  return false;
}

/**
 * Exports the multi-part 3D model with embedded PBR textures as binary .glb or JSON .gltf
 * using Three.js GLTFExporter (compatible with Blender, Unity, Unreal, Three.js).
 * Preserves per-slot embedded textures (with compliant packed ORM) and material colors for inactive slots.
 */
export async function exportModelGLTF(
  bundle: MeshBundle,
  maps: CompositedPBRMaps,
  binary: boolean,
  resolution: ExportResolution,
  activeMaterialSlotId?: string | null,
): Promise<{ fileName: string; totalBytes: number }> {
  const safeBase = bundle.name.replace(/[^a-zA-Z0-9_-]+/g, '_').replace(/^_+|_+$/g, '') || 'PBR_Model';

  const baseCanvas = resizeCanvas(maps.baseColor, resolution);
  const ormCanvas = packOrmCanvas(maps.ao, maps.roughness, maps.metallic, resolution);
  const normalCanvas = resizeCanvas(maps.normal, resolution);
  const hasEmission = hasNonBlackPixels(maps.emission);
  const emisCanvas = hasEmission ? resizeCanvas(maps.emission, resolution) : null;

  const baseTex = new THREE.CanvasTexture(baseCanvas);
  baseTex.colorSpace = THREE.SRGBColorSpace;
  baseTex.flipY = false;

  const ormTex = new THREE.CanvasTexture(ormCanvas);
  ormTex.flipY = false;

  const normalTex = new THREE.CanvasTexture(normalCanvas);
  normalTex.flipY = false;

  const emisTex = emisCanvas ? new THREE.CanvasTexture(emisCanvas) : null;
  if (emisTex) {
    emisTex.colorSpace = THREE.SRGBColorSpace;
    emisTex.flipY = false;
  }

  const exportScene = new THREE.Scene();
  exportScene.name = safeBase;

  const activeSlot =
    activeMaterialSlotId && bundle.materialSlots
      ? bundle.materialSlots.find((s) => s.id === activeMaterialSlotId) ?? null
      : null;

  const sharedMaterial = new THREE.MeshStandardMaterial({
    name: activeSlot ? `${activeSlot.name}_PBR` : `${safeBase}_PBR_Material`,
    color: 0xffffff,
    map: baseTex,
    roughnessMap: ormTex,
    metalnessMap: ormTex,
    aoMap: ormTex,
    aoMapIntensity: maps.hasExplicitAo ? 1.0 : 0.85,
    normalMap: normalTex,
    emissive: emisTex ? new THREE.Color(0xffffff) : new THREE.Color(0x000000),
    emissiveMap: emisTex ?? undefined,
    emissiveIntensity: emisTex ? 1.0 : 0.0,
    roughness: 1.0,
    metalness: 1.0,
    side: THREE.DoubleSide,
  });

  const extraMaterials: THREE.MeshStandardMaterial[] = [];
  const extraTextures: THREE.Texture[] = [];
  const partMaterialMap = new Map<number, THREE.MeshStandardMaterial>();

  if (bundle.materialSlots && bundle.materialSlots.length > 1 && activeSlot) {
    for (const slot of bundle.materialSlots) {
      if (slot.id === activeSlot.id) {
        for (const pIdx of slot.partIndices) partMaterialMap.set(pIdx, sharedMaterial);
        continue;
      }
      const emb = slot.embeddedTextures;
      const samplePart = bundle.parts[slot.partIndices[0]];
      const sBaseCanvas = emb?.baseColorDataUrl
        ? await loadCanvasFromDataUrl(emb.baseColorDataUrl, resolution)
        : null;
      const sNormalCanvas = emb?.normalDataUrl
        ? await loadCanvasFromDataUrl(emb.normalDataUrl, resolution)
        : null;
      const sRoughCanvas = emb?.roughnessDataUrl
        ? await loadCanvasFromDataUrl(emb.roughnessDataUrl, resolution)
        : null;
      const sMetalCanvas = emb?.metallicDataUrl
        ? await loadCanvasFromDataUrl(emb.metallicDataUrl, resolution)
        : null;
      const sAoCanvas = emb?.aoDataUrl
        ? await loadCanvasFromDataUrl(emb.aoDataUrl, resolution)
        : null;
      const sEmisCanvas = emb?.emissionDataUrl
        ? await loadCanvasFromDataUrl(emb.emissionDataUrl, resolution)
        : null;

      const sBase = sBaseCanvas ? new THREE.CanvasTexture(sBaseCanvas) : null;
      if (sBase) {
        sBase.colorSpace = THREE.SRGBColorSpace;
        sBase.flipY = false;
      }
      const sNormal = sNormalCanvas ? new THREE.CanvasTexture(sNormalCanvas) : null;
      if (sNormal) sNormal.flipY = false;

      const sEmis = sEmisCanvas && hasNonBlackPixels(sEmisCanvas)
        ? new THREE.CanvasTexture(sEmisCanvas)
        : null;
      if (sEmis) {
        sEmis.colorSpace = THREE.SRGBColorSpace;
        sEmis.flipY = false;
      }

      // Pack AO/Roughness/Metallic into one compliant glTF 2.0 ORM texture (R=AO, G=Roughness, B=Metallic)
      let sOrmTex: THREE.CanvasTexture | null = null;
      if (sAoCanvas || sRoughCanvas || sMetalCanvas) {
        const ormRes = Math.min(
          resolution,
          Math.max(
            sAoCanvas?.width ?? 0,
            sRoughCanvas?.width ?? 0,
            sMetalCanvas?.width ?? 0,
            256,
          ),
        );
        const aoSrc = sAoCanvas ?? makeSolidChannelCanvas(ormRes, 255);
        const roughByte = Math.round((samplePart?.defaultRoughness ?? 0.55) * 255);
        const metalByte = Math.round((samplePart?.defaultMetalness ?? 0.08) * 255);
        const roughSrc = sRoughCanvas ?? makeSolidChannelCanvas(ormRes, roughByte);
        const metalSrc = sMetalCanvas ?? makeSolidChannelCanvas(ormRes, metalByte);
        const packedOrm = packOrmCanvas(aoSrc, roughSrc, metalSrc, ormRes);
        sOrmTex = new THREE.CanvasTexture(packedOrm);
        sOrmTex.flipY = false;
      }

      for (const t of [sBase, sNormal, sOrmTex, sEmis]) {
        if (t) extraTextures.push(t);
      }

      const slotMat = new THREE.MeshStandardMaterial({
        name: slot.name,
        color: sBase ? 0xffffff : new THREE.Color(samplePart?.defaultColor ?? '#C4CBD8'),
        map: sBase ?? undefined,
        normalMap: sNormal ?? undefined,
        roughnessMap: sOrmTex ?? undefined,
        metalnessMap: sOrmTex ?? undefined,
        aoMap: sAoCanvas && sOrmTex ? sOrmTex : undefined,
        aoMapIntensity: sAoCanvas ? 1.0 : 0,
        emissive: sEmis ? new THREE.Color(0xffffff) : new THREE.Color(0x000000),
        emissiveMap: sEmis ?? undefined,
        emissiveIntensity: sEmis ? 1.0 : 0,
        roughness: sOrmTex ? 1.0 : (samplePart?.defaultRoughness ?? 0.55),
        metalness: sOrmTex ? 1.0 : (samplePart?.defaultMetalness ?? 0.08),
        side: THREE.DoubleSide,
      });
      extraMaterials.push(slotMat);
      for (const pIdx of slot.partIndices) partMaterialMap.set(pIdx, slotMat);
    }
  }

  const geometries: THREE.BufferGeometry[] = [];
  for (let pIdx = 0; pIdx < bundle.parts.length; pIdx++) {
    const part = bundle.parts[pIdx];
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(part.positions), 3));
    geo.setAttribute('normal', new THREE.BufferAttribute(new Float32Array(part.normals), 3));
    // Note: GLTFExporter uses standard glTF UV origin (top-left when flipY=false -> flip V here to match CanvasTexture flipY=false)
    const uvFlipped = new Float32Array(part.uvs.length);
    for (let i = 0; i < part.uvs.length; i += 2) {
      uvFlipped[i] = part.uvs[i];
      uvFlipped[i + 1] = 1 - part.uvs[i + 1];
    }
    geo.setAttribute('uv', new THREE.BufferAttribute(uvFlipped, 2));
    geo.setAttribute('uv2', new THREE.BufferAttribute(new Float32Array(uvFlipped), 2));
    geo.setIndex(new THREE.BufferAttribute(new Uint32Array(part.indices), 1));
    geometries.push(geo);

    const mesh = new THREE.Mesh(geo, partMaterialMap.get(pIdx) ?? sharedMaterial);
    mesh.name = part.name;
    exportScene.add(mesh);
  }

  const exporter = new GLTFExporter();
  const result = await new Promise<ArrayBuffer | Record<string, unknown>>((resolve, reject) => {
    exporter.parse(
      exportScene,
      (res) => resolve(res as ArrayBuffer | Record<string, unknown>),
      (err) => reject(err),
      { binary, embedImages: true },
    );
  });

  // Dispose temporary export resources
  for (const g of geometries) g.dispose();
  sharedMaterial.dispose();
  for (const m of extraMaterials) m.dispose();
  for (const t of extraTextures) t.dispose();
  baseTex.dispose();
  ormTex.dispose();
  normalTex.dispose();
  emisTex?.dispose();

  if (binary && result instanceof ArrayBuffer) {
    const bytes = new Uint8Array(result);
    const fileName = `${safeBase}_PBR_${resolution}.glb`;
    triggerBinaryDownload(bytes, fileName, 'model/gltf-binary');
    return { fileName, totalBytes: bytes.byteLength };
  }

  const jsonStr = JSON.stringify(result, null, 2);
  const bytes = new TextEncoder().encode(jsonStr);
  const fileName = `${safeBase}_PBR_${resolution}.gltf`;
  triggerBinaryDownload(bytes, fileName, 'model/gltf+json');
  return { fileName, totalBytes: bytes.byteLength };
}
