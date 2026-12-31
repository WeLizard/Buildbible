// The editor receives one local file. A URI in an uploaded model must never cause a Studio API request.
export function checkEmbedded(bytes: ArrayBuffer) {
  const view = new DataView(bytes);
  const binary = bytes.byteLength >= 4 && view.getUint32(0, true) === 0x46546c67;
  if (binary && (bytes.byteLength < 20 || view.getUint32(4, true) !== 2 ||
      view.getUint32(8, true) !== bytes.byteLength || view.getUint32(16, true) !== 0x4e4f534a))
    throw new Error('Повреждён заголовок GLB');
  const end = binary ? 20 + view.getUint32(12, true) : bytes.byteLength;
  if (end > bytes.byteLength || end > 32 * 1024 * 1024) throw new Error('Проверь размер описания glTF');
  for (let at = end; binary && at < bytes.byteLength;) {
    if (at + 8 > bytes.byteLength || view.getUint32(at + 4, true) !== 0x004e4942 ||
        at + 8 + view.getUint32(at, true) > bytes.byteLength) throw new Error('Повреждён блок GLB');
    at += 8 + view.getUint32(at, true);
  }
  const doc = JSON.parse(new TextDecoder().decode(bytes.slice(binary ? 20 : 0, end)));
  for (const entry of [...(doc.buffers ?? []), ...(doc.images ?? [])]) {
    if ('uri' in entry && (typeof entry.uri !== 'string' || !/^data:(?:application\/(?:octet-stream|gltf-buffer)|image\/(?:png|jpeg|webp|avif));base64,/i.test(entry.uri)))
      throw new Error('Внешние ссылки не загружаются. Упакуй текстуры и геометрию в один GLB.');
  }
}
