// What stands on the left: the video with the points the reader has seen on the face. A track that has no video here (played before a
// camera, made of a voice) goes by a clock of its own, with the sound it carries. Both tell the page the second that is on the screen.
import { eachPicture } from '/api/workbench/ui/motion-studio/bench/faces.mjs';
import { film, framesAway } from '/static/kit/film.mjs';
import { el, icon } from '/static/kit/kit.mjs';
import { pictureRect } from './rules.mjs';

/** The label over the picture: what the face looks like now. */
function feelLabel() {
  const words = el('span', {}), signs = [icon('face', 16), icon('unseen', 16)], node = el('p', { class: 'fv-feel', hidden: true }, signs, words);
  return { node, say(text, lost = false) {
    node.hidden = !text; node.toggleAttribute('data-lost', lost); node.title = lost ? 'Программа не нашла лицо на этом кадре' : 'На что лицо похоже в этом кадре';
    signs.forEach((sign, i) => { sign.style.display = Boolean(i) === lost ? '' : 'none'; });
    if (words.textContent !== text) words.textContent = text;
  } };
}

/** ``at(t)`` hears the second of the picture that is shown, ``sized(width, height)`` — what the picture is like, once it is known. */
export function videoOf(url, label, { at, sized }) {
  const node = film(url, { label }), { media } = node, box = node.querySelector('.k-film-box'), canvas = el('canvas', { class: 'fv-points', 'aria-hidden': 'true' }), feel = feelLabel();
  let points = null, shown = true, second = 0;
  box.append(canvas, feel.node);
  function draw() {
    const w = box.clientWidth, h = box.clientHeight, dense = devicePixelRatio || 1, flat = points && shown && points.frames[Math.min(points.frames.length - 1, Math.floor(second * points.fps + .1))];
    canvas.hidden = !flat;
    if (!flat || !w || !media.videoWidth) return;
    if (canvas.width !== Math.round(w * dense) || canvas.height !== Math.round(h * dense)) { canvas.width = Math.round(w * dense); canvas.height = Math.round(h * dense); }
    const g = canvas.getContext('2d'), { x, y, width } = pictureRect(w, h, media.videoWidth, media.videoHeight), px = i => x + flat[i * 2] / 1e4 * width, py = i => y + flat[i * 2 + 1] / 1e4 * width;
    g.setTransform(dense, 0, 0, dense, 0, 0); g.clearRect(0, 0, w, h);
    g.lineWidth = Math.max(1, width / 900); g.strokeStyle = 'rgba(111, 211, 220, .75)'; g.fillStyle = '#8ff0f6';
    let from = 0;
    for (const [, count, closed] of points.parts) {
      g.beginPath();
      for (let i = from; i < from + count; i += 1) g[i === from ? 'moveTo' : 'lineTo'](px(i), py(i));
      if (closed) g.closePath();
      g.stroke();
      const r = Math.max(1.4, width / 420);
      for (let i = from; i < from + count; i += 1) { g.beginPath(); g.arc(px(i), py(i), r, 0, 7); g.fill(); }
      from += count;
    }
  }
  eachPicture(media, t => { second = t; draw(); if (!media.seeking) at(t); });
  media.addEventListener('loadedmetadata', () => sized(media.videoWidth, media.videoHeight));
  const size = new ResizeObserver(draw); size.observe(box);
  return {
    node, media, feel: feel.say,
    /** What the reader has seen on every frame, or null; and whether it is shown. */
    points(found) { points = found; draw(); }, show(on) { shown = on; draw(); },
    frame(seconds) { node.frame = seconds; }, toggle: () => node.toggle(), step: n => node.step(n),
    go(t) { node.go(t); }, drop() { size.disconnect(); node.drop(); },
  };
}

/** A recording without a sound: the player needs something to play, and its clock is the clock of the track. */
export function silence(seconds, rate = 3000) {
  const n = Math.max(1, Math.round(seconds * rate)), bytes = new Uint8Array(44 + n).fill(128), view = new DataView(bytes.buffer), text = (at, s) => { for (let i = 0; i < s.length; i += 1) bytes[at + i] = s.charCodeAt(i); };
  text(0, 'RIFF'); view.setUint32(4, 36 + n, true); text(8, 'WAVEfmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true); view.setUint32(24, rate, true); view.setUint32(28, rate, true); view.setUint16(32, 1, true); view.setUint16(34, 8, true); text(36, 'data'); view.setUint32(40, n, true);
  return new Blob([bytes], { type: 'audio/wav' });
}

/** The clock of a track without a video. */
export async function clockOf(track, label, { at }) {
  const heard = track.sound ? await fetch(track.sound).then(r => r.blob()).catch(() => null) : null, url = URL.createObjectURL(heard || silence(track.n / track.fps));
  const node = film(url, { label, sound: true }), { media } = node, feel = feelLabel(), long = track.n / track.fps;
  node.classList.add('fv-clock'); node.toggleAttribute('data-silent', !heard);
  node.querySelector('.k-film-box').append(el('div', { class: 'fv-no-film' }, icon('face', 44), el('p', {}, heard ? 'Ролика к этой дорожке нет, есть звук.' : 'Ролика к этой дорожке нет.')), feel.node);
  let frame = 1 / track.fps;
  const run = () => { at(media.currentTime); if (!media.paused && node.isConnected) requestAnimationFrame(run); };
  media.addEventListener('play', run); media.addEventListener('seeked', () => at(media.currentTime));
  return {
    node, media, feel: feel.say, points() {}, show() {}, frame(seconds) { frame = seconds; }, toggle: () => node.toggle(),
    step(n) { media.pause(); node.go(framesAway(media.currentTime, n, long, frame)); }, go: t => node.go(t),
    drop() { node.drop(); URL.revokeObjectURL(url); },
  };
}
