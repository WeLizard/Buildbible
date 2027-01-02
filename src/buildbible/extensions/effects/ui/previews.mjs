// The little pictures of the layers and of their groups.
import { askedWidth, showThumbnail, thumbnailPainter } from './thumbnails.mjs';

const CLOUDS = new Set(['burst3d', 'mesh3d']);
const PREVIEW_DELAY = 160, KEPT = 160;

/** The pictures of the layers, wherever they stand: in the list and on the line of time. Only those that are seen are painted, one at a time, after edits
 *  have settled; the same layer in two places is painted once. */
export function layerPreviews(app) {
  const watched = new Map(), visible = new Set(), ready = new Map();
  let view = null, timer = null, busy = false, disposed = false, graphicsError = false, notBefore = 0;
  const observer = new IntersectionObserver(entries => {
    for (const { target, isIntersecting, intersectionRatio } of entries) {
      if (!watched.has(target)) continue;
      if (isIntersecting && intersectionRatio > 0) visible.add(target);
      else visible.delete(target);
    }
    schedule();
  }, { threshold: [0, 0.01] });

  function schedule(edited = false) {
    if (edited) {
      notBefore = performance.now() + PREVIEW_DELAY;
      if (timer !== null) { clearTimeout(timer); timer = null; }
    }
    if (disposed || busy || timer !== null || !visible.size) return;
    if (![...visible].some(canvas => {
      const row = watched.get(canvas);
      return row && row.done !== row.key;
    })) return;
    timer = setTimeout(() => { timer = null; void render(); }, Math.max(0, notBefore - performance.now()));
  }

  async function render() {
    const canvas = [...visible].find(target => {
      const row = watched.get(target);
      return row && row.done !== row.key;
    });
    if (!canvas || disposed) return;
    if (document.querySelector('.ef-layer-settings input[type="range"]:active')) { schedule(true); return; }
    const row = watched.get(canvas), { key, layers, kin, duration, urls, light, alone, frame, at: best } = row;
    const wanted = () => !disposed && visible.has(canvas) && watched.get(canvas) === row && row.key === key;
    busy = true;
    try {
      if (!view && !graphicsError) {
        try { view = thumbnailPainter(); }
        catch { graphicsError = true; }
      }
      const effect = { duration, layers: structuredClone(layers), ...(light ? { stage: { light } } : {}) };
      if (!effect.layers.some(l => l.visible)) for (const l of effect.layers) l.visible = true;
      effect.layers.push(...kin.map(l => ({ ...structuredClone(l), visible: false })));
      const result = view ? await view.render(effect, best, path => urls[path] || '', wanted, alone, frame) : { message: 'Контекст 3D недоступен' };
      if (wanted() && result) {
        ready.delete(key); ready.set(key, result); if (ready.size > KEPT) ready.delete(ready.keys().next().value);
        for (const [other, its] of watched) if (its.key === key && its.done !== key) { showThumbnail(other, result); its.done = key; its.after?.(); }
      }
    } catch (error) {
      if (wanted()) { showThumbnail(canvas, { message: error.message || 'Слой не отрисовался' }); row.done = key; }
    } finally {
      busy = false;
      schedule();
    }
  }

  return {
    add(canvas) {
      watched.set(canvas, { key: null, done: null });
      showThumbnail(canvas, null);
      observer.observe(canvas);
    },
    /** ``layers`` — one of them or a whole group: then it stands as it is seen on the scene, in its light and without what is hidden.
     *  ``at`` — the second it is to be seen at, in its light too; ``view`` — in this frame; ``done`` — once it has been drawn. */
    set(canvas, layers, { duration, stage, layers: all }, home, { at = null, view: frame = null, done = null } = {}) {
      const row = watched.get(canvas), alone = layers.length === 1 && at === null;
      if (!row) return false;
      const urls = Object.fromEntries(layers.filter(l => l.asset).map(l => { const picture = app.picture(l.asset, home); return [l.asset, picture ? app.url(picture, askedWidth(layers, l.asset)) : '']; }));
      const kin = bornOf(layers, all), shapes = [...layers, ...kin].map(({ id, name, visible: shown, phase, z, kit, ...shape }, i) => (alone ? shape : [shape, shown, i])), light = alone ? null : stage?.light;
      const key = JSON.stringify([duration, urls, shapes, light, at]);
      row.layers = layers; row.kin = kin;
      if (row.key === key) return false;
      const moments = layers.map(l => { const length = l.end - l.start; return l.start + (CLOUDS.has(l.renderMode) && !kin.length ? Math.min(length, l.emissionDuration + l.particleLife) : length) * 0.45; }).sort((a, b) => a - b);   // of a group the moment that suits the most of it
      Object.assign(row, { key, duration, urls, light, alone, frame, after: done, at: at ?? moments[(moments.length - 1) >> 1] });
      if (ready.has(key)) { showThumbnail(canvas, ready.get(key)); row.done = key; return false; }
      return visible.has(canvas);
    },
    remove(canvas) { observer.unobserve(canvas); watched.delete(canvas); visible.delete(canvas); },
    schedule,
    dispose() {
      disposed = true;
      if (timer !== null) clearTimeout(timer);
      observer.disconnect();
      watched.clear(); visible.clear(); ready.clear();
      view?.dispose();
      view = null;
    },
  };
}

/** The layers that are not among ``some`` and whose particles theirs are born of: without them there is nothing to see. */
function bornOf(some, all) {
  const kin = [];
  for (const l of [...some]) for (let at = l; at;) { const { layer = '' } = at.flow?.nodes.find(n => n.type === 'born')?.params || {}; at = layer && ![...some, ...kin].some(x => x.id === layer) && all.find(x => x.id === layer); if (at) kin.push(at); }
  return kin;
}
