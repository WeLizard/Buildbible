/// <reference lib="webworker" />
import { runProPBRPipeline } from './engine/proPbrPainter';

self.onmessage = async ({ data }: MessageEvent<Parameters<typeof runProPBRPipeline>>) => {
  try {
    const previews: Promise<string>[] = [];
    const result = runProPBRPipeline(data[0], data[1], data[2], data[3], data[4], data[5], data[6], data[7], data[8], data[9], (rgb, size) => {
      const canvas = new OffscreenCanvas(size, size);
      const ctx = canvas.getContext('2d')!;
      const image = ctx.createImageData(size, size);
      for (let i = 0; i < size * size; ++i) {
        image.data[4*i] = rgb[3*i];
        image.data[4*i+1] = rgb[3*i+1];
        image.data[4*i+2] = rgb[3*i+2];
        image.data[4*i+3] = 255;
      }
      ctx.putImageData(image, 0, 0);
      return String(previews.push(canvas.convertToBlob({type: 'image/webp', quality: 0.86})
        .then(blob => new FileReaderSync().readAsDataURL(blob))) - 1);
    });
    const urls = await Promise.all(previews);
    for (const view of result.report.views) {
      view.clayDataUrl = urls[Number(view.clayDataUrl)];
      view.paintedDataUrl = urls[Number(view.paintedDataUrl)];
    }
    const buffers = new Set<ArrayBuffer>();
    for (const value of [...Object.values(result), ...Object.values(result.uvGeo)]) {
      if (ArrayBuffer.isView(value) && value.buffer instanceof ArrayBuffer) buffers.add(value.buffer);
    }
    self.postMessage({ result }, { transfer: [...buffers] });
  } catch (error) {
    self.postMessage({ error: String(error) });
  }
};
