import { MAX_PIXELS, MAX_SHEETS, MAX_TOTAL_PIXELS, outline, resetHistory } from './objects-engine.mjs';

export const SCHEMA = 'buildbible.font-objects/1';
const MAX_PROJECT_BYTES = 90 * 1024 * 1024;
const MAX_INPUT_BYTES = 25 * 1024 * 1024;
const RASTER_EXT = /\.(png|jpe?g|webp|bmp|gif|avif)$/i;
const RASTER_DATA = /^data:image\/(?:png|jpeg|webp|bmp|gif|avif);base64,[a-z0-9+/=]+$/i;
const number = Number.isSafeInteger;

export async function makeRaster(file) {
  if (!RASTER_EXT.test(file.name)) throw new Error('Поддерживаются PNG, JPG, WebP, BMP, GIF и AVIF.');
  if (file.size > MAX_INPUT_BYTES) throw new Error('Файл листа больше 25 МБ.');
  const bitmap = await createImageBitmap(file);
  try {
    if (bitmap.width * bitmap.height > MAX_PIXELS) throw new Error('Лист больше 8,5 Мп. Загрузи лист меньшего размера.');
    const canvas = document.createElement('canvas');
    canvas.width = bitmap.width;
    canvas.height = bitmap.height;
    const context = canvas.getContext('2d', { willReadFrequently: true });
    context.drawImage(bitmap, 0, 0);
    return { pixels: context.getImageData(0, 0, canvas.width, canvas.height), source: canvas.toDataURL('image/png') };
  } finally { bitmap.close(); }
}

export function projectJSON(sheets) {
  const sheetsToSave = sheets.map(({name, width, height, source, objects, nextId, light}) => ({
    name, width, height, source, nextId, light,
    objects: objects.map(({id, parts, excluded, reviewed}) => ({ id, parts, excluded, reviewed }))
  }));
  return JSON.stringify({ schema: SCHEMA, sheets: sheetsToSave });
}

function restoreObject(record, width, height) {
  if (!record || !number(record.id) || record.id < 1 || !Array.isArray(record.parts) || !record.parts.length) {
    throw new Error('Неверные данные объекта.');
  }
  let x0 = width, y0 = height, x1 = 0, y1 = 0, pixels = 0;
  for (const part of record.parts) {
    if (!Array.isArray(part) || !part.length || part.length % 2 !== 0) throw new Error('Неверные строки объекта.');
    let last = 0;
    for (let i = 0; i < part.length; i += 2) {
      const start = part[i], count = part[i + 1], x = start % width, y = Math.floor(start / width);
      if (!number(start) || !number(count) || start < last || y >= height || count < 1 || x + count > width) {
        throw new Error('Координаты объекта выходят за границы листа.');
      }
      last = start + count;
      x0 = Math.min(x0, x); x1 = Math.max(x1, x + count);
      y0 = Math.min(y0, y); y1 = Math.max(y1, y + 1);
      pixels += count;
      if (pixels > width * height) throw new Error('Слишком много пикселей объекта.');
    }
  }
  return { id: record.id, parts: record.parts, bbox: [x0, y0, x1 - x0, y1 - y0], pixels,
    reviewed: record.reviewed === true, excluded: record.excluded === true };
}

export async function loadProject(file) {
  if (file.size > MAX_PROJECT_BYTES) throw new Error('Файл разметки больше 90 МБ.');
  const data = JSON.parse(await file.text());
  if (data?.schema !== SCHEMA || !Array.isArray(data.sheets) || !data.sheets.length || data.sheets.length > MAX_SHEETS) {
    throw new Error('Этот файл не является разметкой объектов BuildBible.');
  }
  const total = data.sheets.reduce((sum, sheet) => sum + (sheet?.width || 0) * (sheet?.height || 0), 0);
  if (!Number.isFinite(total) || total > MAX_TOTAL_PIXELS) throw new Error('Листы превышают допустимый размер.');
  return await Promise.all(data.sheets.map(async record => {
    const { name, width, height, source, objects: records, nextId } = record || {};
    if (typeof name !== 'string' || name.length > 255 || typeof source !== 'string' || !RASTER_DATA.test(source) ||
        !number(width) || !number(height) || width < 1 || height < 1 || width * height > MAX_PIXELS ||
        !Array.isArray(records) || records.length > 20_000 || !number(nextId) || nextId < 1) {
      throw new Error('Неверные сведения о листе.');
    }
    const ids = new Set(), occupied = new Uint8Array(width * height);
    const objects = records.map(raw => {
      const item = restoreObject(raw, width, height);
      if (item.id >= nextId || ids.has(item.id)) throw new Error('Дублируется номер объекта.');
      ids.add(item.id);
      for (const runs of item.parts) for (let i = 0; i < runs.length; i += 2) {
        for (let p = runs[i]; p < runs[i] + runs[i + 1]; p++) {
          if (occupied[p]) throw new Error('Разметка содержит пересекающиеся объекты.');
          occupied[p] = 1;
        }
      }
      return item;
    });
    const image = new Image();
    image.src = source;
    await image.decode();
    if (image.naturalWidth !== width || image.naturalHeight !== height) throw new Error('Размер изображения не совпадает с разметкой.');
    const sheet = { name, width, height, source, image, nextId, objects, light: record.light === true };
    resetHistory(sheet);
    return sheet;
  }));
}

const svg = (box, content) => {
  const [,,width,height] = box;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="${box.join(' ')}" fill="#171c26" fill-rule="evenodd">${content}</svg>`;
};
const placement = (x, y, content) => `<g transform="translate(${x} ${y})">${content}</g>`;

export function vectorFiles(sheets, requireReview) {
  const files = new Map(), collection = [], separated = [], manifest = [];
  let rowY = 0, maxWidth = 0, gridX = 0, gridY = 0, rowHeight = 0, gridWidth = 0;
  const gap = 16;
  const active = sheets.map(sheet => sheet.objects.filter(item => !item.excluded));
  if (requireReview && active.some(items => items.some(item => !item.reviewed))) throw new Error('В разметке ещё есть непринятые объекты.');
  if (!active.some(items => items.length)) throw new Error('В разметке нет объектов для экспорта.');
  sheets.forEach(({ name, width, height }, position) => {
    const row = [], entries = [];
    for (const item of active[position]) {
      const id = `sheet-${position + 1}-object-${item.id}`;
      const path = `<g id="${id}"><path d="${outline(item, width)}"/></g>`;
      row.push(path);
      const [x,y,w,h] = item.bbox;
      const filename = `objects/${id}.svg`;
      files.set(filename, svg(item.bbox, path));
      entries.push({ id: item.id, file: filename, bounds: item.bbox, reviewed: item.reviewed });
      if (gridX && gridX + w > 1800) { gridX = 0; gridY += rowHeight + gap; rowHeight = 0; }
      separated.push(placement(gridX - x, gridY - y, path));
      gridWidth = Math.max(gridWidth, gridX + w);
      rowHeight = Math.max(rowHeight, h);
      gridX += w + gap;
    }
    manifest.push({ sheet: position + 1, name, size: [width, height], objects: entries });
    collection.push(placement(0, rowY, row.join('')));
    maxWidth = Math.max(maxWidth, width);
    rowY += height + gap;
  });
  return new Map([
    ['collection.svg', svg([0,0,maxWidth,rowY-gap],collection.join(''))],
    ['separated.svg', svg([0,0,gridWidth,gridY+rowHeight],separated.join(''))],
    ['objects.json', JSON.stringify({schema: SCHEMA, sheets: manifest}, null, 2)],
    ...files
  ]);
}

const encoder = new TextEncoder();
const CRC = Uint32Array.from({ length: 256 }, (_, value) => {
  for (let i = 0; i < 8; i++) value = (value >>> 1) ^ (value & 1 ? 0xedb88320 : 0);
  return value;
});
function crc32(bytes) {
  let total = 0xffffffff;
  for (const byte of bytes) total = (total >>> 8) ^ CRC[(total ^ byte) & 255];
  return (total ^ 0xffffffff) >>> 0;
}

export function zipFiles(files) {
  if (files.size > 65535) throw new Error('Слишком много объектов для одного архива.');
  const chunks = [], directory = [];
  let offset = 0, directoryLength = 0;
  for (const [filename, value] of files) {
    const name = encoder.encode(filename), bytes = encoder.encode(value), crc = crc32(bytes);
    const local = new DataView(new ArrayBuffer(30));
    const central = new DataView(new ArrayBuffer(46));
    const u16 = (view, fields) => fields.forEach(([key, n]) => view.setUint16(key, n, true));
    const u32 = (view, fields) => fields.forEach(([key, n]) => view.setUint32(key, n, true));
    u16(local, [[4,20],[6,0x800],[12,0x21],[26,name.length]]);
    u32(local, [[0,0x04034b50],[14,crc],[18,bytes.length],[22,bytes.length]]);
    u16(central, [[4,20],[6,20],[8,0x800],[14,0x21],[28,name.length]]);
    u32(central, [[0,0x02014b50],[16,crc],[20,bytes.length],[24,bytes.length],[42,offset]]);
    chunks.push(local.buffer, name, bytes);
    directory.push(central.buffer, name);
    offset += local.byteLength + name.length + bytes.length;
    directoryLength += central.byteLength + name.length;
    if (offset > 512 * 1024 * 1024) throw new Error('Архив слишком большой. Экспортируй меньше листов.');
  }
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, files.size, true);
  end.setUint16(10, files.size, true);
  end.setUint32(12, directoryLength, true);
  end.setUint32(16, offset, true);
  return new Blob([...chunks, ...directory, end.buffer], { type: 'application/zip' });
}