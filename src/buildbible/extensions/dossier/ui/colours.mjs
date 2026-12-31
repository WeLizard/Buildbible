// The colours a picture of a thing is painted with.
import * as R from './rules.mjs';

/** ``[[r, g, b]]``, the most used first; an empty list when the picture does not open. */
export function coloursOf(src) {
  return new Promise(done => {
    const img = new Image();
    img.onload = () => {
      const w = 192, h = Math.max(1, Math.round(w * img.naturalHeight / img.naturalWidth)), pen = Object.assign(document.createElement('canvas'), { width: w, height: h }).getContext('2d', { willReadFrequently: true });
      pen.drawImage(img, 0, 0, w, h);
      done(R.palette(pen.getImageData(0, 0, w, h).data, w, h));
    };
    img.onerror = () => done([]);
    img.src = src;
  });
}
