// The ready elements in their pictures: each rests on its best moment and is played when it is asked for. One small renderer draws them all in turn.
import * as THREE from '/static/vendor/three/three.module.js';
import { sample, settings } from './atlas.mjs';
import { airOf } from './bend.mjs';
import { Drawing } from './drawing.mjs';
import { emptyEffect } from './effect.mjs';
import { groundOf, lightOf, shine } from './light.mjs';
import { Programs } from './programs.mjs';
import { putStart, STARTS } from './starts.mjs';
import { keep, markOf, recall } from './stills.mjs';

export const SIDE = 168;
const TILT = 12 * Math.PI / 180, REST = 0.3, SHARE = 7, GROUND = 0x101820;
const still = matchMedia('(prefers-reduced-motion: reduce)').matches;

const marks = new Map(STARTS.map(s => [s.id, markOf(s)]));
/** Draws the best moment of an element that is known already. → whether there was one. */
export const known = (start, canvas) => recall(start.id, marks.get(start.id), canvas);

// ---- the pictures that go ------------------------------------------------------------------------------------------------------

/** As many pictures at a frame as fit in SHARE milliseconds. ``show`` — the element stands in this canvas, ``goes`` — and goes on by itself when it is one of those that go on;
 *  ``play`` — it is pointed at; ``drop`` — it is not wanted any more. */
export function gallery(app) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true }), ground = new THREE.Color(GROUND), rows = new Map(), kept = {}, programs = new Programs(THREE, renderer);
  renderer.setSize(SIDE, SIDE, false); renderer.setClearColor(GROUND);
  let gone = false, next = 0, ticking = false, line = Promise.resolve();
  const now = () => performance.now() / 1000, there = row => !gone && rows.get(row.start) === row;

  function paint(row, t) {
    const { effect, drawing, scene, camera, canvas } = row, pixel = settings(effect.stage), light = lightOf(effect);
    drawing.draw(t, camera); shine(THREE, renderer, scene, camera, light, kept, { ground: light && ground, air: airOf(THREE, renderer, drawing.bends, kept) });
    const ctx = canvas.getContext('2d');
    if (!pixel) { ctx.drawImage(renderer.domElement, 0, 0); return; }
    row.tile ??= Object.assign(document.createElement('canvas'), { width: 56, height: 56 });
    sample(renderer.domElement, row.tile, pixel); ctx.imageSmoothingEnabled = false; ctx.drawImage(row.tile, 0, 0, SIDE, SIDE);
  }
  function show(start, canvas, { goes = false } = {}) {
    if (rows.has(start)) return rows.get(start).ready;
    const effect = emptyEffect(); putStart(effect, start.id);
    const [half, y, x = 0] = start.view, camera = new THREE.OrthographicCamera(-half, half, half, -half, 0.01, 60), scene = new THREE.Scene(), row = { start, effect, scene, camera, canvas, done: false, goes: false, from: 0 };
    row.drawing = new Drawing(THREE, path => app.address(path), () => { if (row.done && there(row) && !row.goes) paint(row, start.seen); });
    row.drawing.hdr = Boolean(lightOf(effect)); scene.add(row.drawing.root);
    camera.position.set(x, y + Math.sin(TILT) * 20, Math.cos(TILT) * 20); camera.lookAt(x, y, 0); camera.updateMatrixWorld();
    rows.set(start, row);
    const taken = row.drawing.take(effect).catch(() => {});   // all are fetched at once and shown one by one, so that the page answers meanwhile
    row.ready = line = line.then(async () => {
      await taken; await new Promise(go => setTimeout(go));
      if (there(row)) await programs.build(scene, camera, groundOf(THREE, renderer, lightOf(effect), kept), () => there(row));
      if (!there(row)) return false;
      paint(row, start.seen); row.done = true; canvas.dataset.preview = 'ready'; keep(start.id, marks.get(start.id), canvas);
      if (goes && start.steady && !still) go(row, start.seen); else if (row.goes) go(row, 0);
      return true;
    }).catch(() => false);
    return row.ready;
  }
  function go(row, from) { row.goes = true; row.from = now() - from; if (row.done && !ticking) { ticking = true; requestAnimationFrame(tick); } }
  function tick() {
    const going = gone ? [] : [...rows.values()].filter(r => r.done && r.goes);
    if (!going.length) { ticking = false; return; }
    requestAnimationFrame(tick);
    for (let i = 0, from = performance.now(); i < going.length && performance.now() - from < SHARE; i += 1) { const row = going[next = (next + 1) % going.length]; paint(row, Math.min(row.effect.duration, (now() - row.from) % (row.effect.duration + (row.start.steady ? 0 : REST)))); }
  }
  function play(start, on) {
    const row = rows.get(start); if (!row || still) return;
    if (on) go(row, start.steady ? start.seen : 0); else { row.goes = false; if (row.done) paint(row, start.seen); }
  }
  function drop(start) { const row = rows.get(start); if (row) { rows.delete(start); row.drawing.dispose(); } }
  return { show, play, drop, stop() { gone = true; for (const r of rows.values()) r.drawing.dispose(); rows.clear(); kept.light?.dispose(); programs.dispose(); renderer.dispose(); renderer.forceContextLoss(); } };
}
