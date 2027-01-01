// Recipe previews use the scene's Drawing, on a separate shared renderer that draws only queued stills.
import * as THREE from '/static/vendor/three/three.module.js';
import { Drawing } from './drawing.mjs';
import { readEffect } from './effect.mjs';
import { lightOf, shine } from './light.mjs';

const SIZE = 108, CACHE_SIZE = 120, BACKGROUND = 0x101820;
const CLOUD = new Set(['burst3d', 'mesh3d']);

export function samples(effect, at) {
  const preferred = Number.isFinite(at) ? Math.min(effect.duration, Math.max(at, 0)) : effect.duration * 0.25;
  const alternatives = effect.layers.filter(l => l.visible).map(l => {
    const length = l.end - l.start;
    const window = CLOUD.has(l.renderMode) ? Math.min(length, l.emissionDuration + l.particleLife) : length;
    return l.start + window * 0.45;
  }).sort((a, b) => Math.abs(a - preferred) - Math.abs(b - preferred));
  return [...new Set([preferred, ...alternatives])].slice(0, 6);
}

/** Fit to the rendered bodies at this instant. Hidden particles don't inflate the view. */
export function frameBounds(root, rotation = new THREE.Quaternion()) {
  root.updateMatrixWorld(true);
  const box = new THREE.Box3(), body = new THREE.Box3(), point = new THREE.Vector3(), scale = new THREE.Vector3();
  const intoView = rotation.clone().invert();
  const viewMatrix = new THREE.Matrix4().makeRotationFromQuaternion(intoView), local = new THREE.Matrix4();
  const measured = new Set();
  root.traverseVisible(node => {
    const shape = node.geometry;
    if (!shape || node.material?.opacity <= 0.002) return;
    if (node.userData.around) {
      body.makeEmpty(); node.userData.around(local.multiplyMatrices(viewMatrix, node.matrixWorld), body);
    } else if (node.isSprite) {
      // The sprite rotates in the camera plane, independently of its world matrix.
      const turn = node.material.rotation, s = Math.abs(Math.sin(turn)), c = Math.abs(Math.cos(turn));
      point.setFromMatrixPosition(node.matrixWorld).applyQuaternion(intoView);
      scale.setFromMatrixScale(node.matrixWorld);
      const x = (scale.x * c + scale.y * s) / 2, y = (scale.x * s + scale.y * c) / 2;
      body.min.set(point.x - x, point.y - y, point.z);
      body.max.set(point.x + x, point.y + y, point.z);
    } else {
      if (!measured.has(shape)) {
        shape.computeBoundingBox();
        measured.add(shape);
      }
      body.copy(shape.boundingBox).applyMatrix4(local.multiplyMatrices(viewMatrix, node.matrixWorld));
    }
    if ([body.min.x, body.min.y, body.min.z, body.max.x, body.max.y, body.max.z].every(Number.isFinite)) box.union(body);
  });
  return box;
}

export { painter as thumbnailPainter, show as showThumbnail };

function painter() {
  const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.setSize(SIZE, SIZE, false);
  renderer.setClearColor(BACKGROUND);
  const buffer = document.createElement('canvas');
  buffer.width = buffer.height = SIZE;
  const copying = buffer.getContext('2d', { willReadFrequently: true });
  const scene = new THREE.Scene(), camera = new THREE.OrthographicCamera();
  let active = null, disposed = false; const kept = {}, ground = new THREE.Color(BACKGROUND);

  async function render(effect, at, address, wanted) {
    const drawing = new Drawing(THREE, address), light = lightOf(effect);
    drawing.hdr = Boolean(light);
    active = drawing;
    scene.add(drawing.root);
    try {
      await drawing.take(effect);
      if (disposed || !wanted()) return null;
      let box, chosen;
      camera.quaternion.identity();
      for (const time of samples(effect, at)) {
        drawing.draw(time, camera);
        box = frameBounds(drawing.root);
        if (!box.isEmpty()) { chosen = time; break; }
      }
      if (!box || box.isEmpty()) return { message: drawing.lost.length ? 'Спрайты рецепта не открылись' : 'Нет видимых слоёв' };
      if (renderer.getContext().isContextLost()) return { message: 'Контекст 3D недоступен' };
      const size = box.getSize(new THREE.Vector3());
      if (size.z > 0.04 && Math.min(size.x, size.y) < size.z * 0.1) {
        // Look along the painted face if the front view sees only its edge.
        if (size.y < size.x) camera.rotation.set(-Math.PI / 4, 0, 0);
        else camera.rotation.set(0, Math.PI / 4, 0);
        drawing.draw(chosen, camera);
        box = frameBounds(drawing.root, camera.quaternion);
        if (box.isEmpty()) return { message: 'Нет видимых слоёв' };
        box.getSize(size);
      }
      const center = box.getCenter(new THREE.Vector3());
      const half = Math.max(size.x, size.y, 0.04) * 0.62;
      Object.assign(camera, { left: -half, right: half, top: half, bottom: -half, near: 0.01, far: size.z + 12 });
      camera.position.set(center.x, center.y, box.max.z + 5).applyQuaternion(camera.quaternion);
      camera.updateProjectionMatrix();
      shine(THREE, renderer, scene, camera, light, kept, light && ground);
      copying.drawImage(renderer.domElement, 0, 0);
      return {
        pixels: copying.getImageData(0, 0, SIZE, SIZE),
        message: drawing.lost.length ? `Не открылись спрайты: ${drawing.lost.join(', ')}` : '',
      };
    } finally {
      if (active === drawing) { drawing.dispose(); active = null; }
    }
  }

  return { render, dispose() {
    disposed = true;
    active?.dispose();
    active = null;
    kept.light?.dispose();
    renderer.dispose();
    renderer.forceContextLoss();
    buffer.width = buffer.height = 0;
  } };
}

function show(canvas, result) {
  if (!result || canvas.width !== SIZE || canvas.height !== SIZE) canvas.width = canvas.height = SIZE;
  canvas.title = result?.message || '';
  canvas.dataset.preview = !result ? 'waiting' : !result.pixels ? 'error' : result.message ? 'partial' : 'ready';
  if (!result) return;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  if (result.pixels) {
    ctx.putImageData(result.pixels, 0, 0);
    return;
  }
  ctx.clearRect(0, 0, SIZE, SIZE);
  ctx.strokeStyle = '#8b9aaa';
  ctx.lineWidth = 2;
  ctx.lineCap = 'round';
  ctx.beginPath();
  ctx.moveTo(38, 54); ctx.lineTo(70, 54);
  ctx.moveTo(54, 38); ctx.lineTo(54, 70);
  ctx.moveTo(47, 47); ctx.lineTo(61, 61);
  ctx.moveTo(61, 47); ctx.lineTo(47, 61);
  ctx.stroke();
}

const browser = {
  observe: update => new IntersectionObserver(update, { threshold: [0, 0.01] }),
  schedule: task => requestAnimationFrame(task),
  cancel: id => cancelAnimationFrame(id),
  painter,
  show,
};

export function thumbnails(app, list, driver = browser) {
  let version = null, closed = false, busy = false, frame = null, view = null, graphicsError = false;
  const rows = new Map(), visible = new Set(), cache = new Map();
  const observe = driver.observe(entries => {
    for (const { target, isIntersecting, intersectionRatio } of entries) {
      if (!rows.has(target)) continue;
      if (isIntersecting && intersectionRatio > 0) visible.add(target);
      else visible.delete(target);
    }
    schedule();
  });

  /** One and the same picture stands for this: a version saved anew is drawn anew. */
  const markOf = recipe => `${recipe.key}|${recipe.version || ''}|${recipe.at || ''}`;
  function use(key, result = cache.get(key)) {
    if (!result) return null;
    cache.delete(key);
    cache.set(key, result);
    if (cache.size > CACHE_SIZE) cache.delete(cache.keys().next().value);
    return result;
  }

  function inView() {
    for (const canvas of visible) {
      const row = rows.get(canvas);
      if (!row || row.done) continue;
      const ready = use(markOf(row.recipe));
      if (!ready) return row.recipe;
      driver.show(canvas, ready);
      row.done = true;
    }
    return null;
  }

  function schedule() {
    if (closed || busy || frame !== null || !visible.size) return;
    frame = driver.schedule(() => {
      frame = null;
      const recipe = inView();
      if (recipe) void render(recipe);
    });
  }

  async function render(recipe) {
    const data = version, { key } = recipe, mark = markOf(recipe);
    const wanted = () => !closed && version === data && [...visible].some(canvas => rows.has(canvas) && markOf(rows.get(canvas).recipe) === mark);
    busy = true;
    try {
      let result;
      if (graphicsError) {
        result = { message: 'Контекст 3D недоступен' };
      } else {
        const opened = await app.act('open', { key });
        if (!wanted()) return;
        try {
          view ??= driver.painter();
        } catch {
          graphicsError = true;
          throw new Error('Контекст 3D недоступен');
        }
        const effect = readEffect(opened.effect), home = opened.home ?? recipe.home ?? '';
        const address = path => {
          const picture = app.picture(path, home), sheet = effect.layers.find(l => l.asset === path)?.flow?.nodes.find(n => n.type === 'sheet');
          return picture ? app.url(picture, sheet ? Math.min(1024, SIZE * 2 * Math.round(sheet.params.columns)) : SIZE * 2) : '';
        };
        result = await view.render(effect, opened.at ?? recipe.at, address, wanted);
      }
      if (result && !closed && version === data) use(mark, result);
    } catch (error) {
      if (!closed && version === data) use(mark, { message: error.message || 'Рецепт не открылся' });
    } finally {
      busy = false;
      schedule();
    }
  }

  function refresh() {
    if (closed) return;
    const changed = version !== app.data;
    if (changed) {
      version = app.data;
      cache.clear();
      graphicsError = false;
    }
    const recipes = new Map([...(version?.recipes || []), ...(version?.own || []), ...(version?.files || [])].map(recipe => [recipe.key, recipe]));
    const prior = new Map(rows);
    rows.clear();
    observe.takeRecords();
    observe.disconnect();
    for (const button of list.querySelectorAll('button[data-id]')) {
      const canvas = button.querySelector('canvas.ef-thumb'), recipe = recipes.get(button.dataset.id);
      if (!canvas || !recipe) continue;
      const same = !changed && prior.get(canvas)?.recipe.key === recipe.key;
      rows.set(canvas, { recipe, done: same && prior.get(canvas).done });
      if (!same) {
        visible.delete(canvas);
        canvas.setAttribute('aria-hidden', 'true');
        driver.show(canvas, null);
      }
      observe.observe(canvas);
    }
    for (const canvas of visible) if (!rows.has(canvas)) visible.delete(canvas);
    schedule();
  }

  return { refresh, dispose() {
    if (closed) return;
    closed = true;
    if (frame !== null) driver.cancel(frame);
    observe.disconnect();
    rows.clear(); visible.clear(); cache.clear();
    view?.dispose();
    view = null;
  } };
}
