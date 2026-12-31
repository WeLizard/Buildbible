// Правки картинки слоя, которым нужна модель: «Подогнать к соседям», «К рельефу» и «Убрать свет».
// Здесь собираются кадры слоя, считает picture_tools.py на сервере, результат — новая картинка слоя с отменой.
const N = 1024;
const b64 = (blob) => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result.split(',')[1]); r.onerror = () => no(r.error); r.readAsDataURL(blob); });

export function initPictureTools({ S, THREE, baker, layerDesc, bakeNow, renderLayerColor, renderLayerNormal, depthMetric, rgbaToBlob, replacePicture, status, toast }) {
  const png = async (rgba) => b64(await rgbaToBlob(rgba, N, true));      // кадры слоя идут снизу вверх, картинка — сверху вниз
  const gray = (v) => { const out = new Uint8Array(N * N * 4); for (let i = 0; i < N * N; i++) { out[i * 4] = out[i * 4 + 1] = out[i * 4 + 2] = v(i); out[i * 4 + 3] = 255; } return out; };
  const align = (L) => [L.alignX || 0, L.alignY || 0, L.alignRot || 0, L.alignZoom || 1];
  async function pictureOf(L) {
    const im = L.image.image, c = document.createElement('canvas'); c.width = im.width; c.height = im.height; c.getContext('2d').drawImage(im, 0, 0);
    return b64(await new Promise((r) => c.toBlob(r, 'image/png')));
  }
  function check(L) {
    if (!L || !L.image) throw new Error('выбери слой с картинкой');
    if (L.proj === 'cyl' && L.cyl) throw new Error('для слоя-цилиндра этого пока нет: переключи проекцию на плоскую');
  }
  async function send(job) {
    const r = await fetch('/api/editor/projection/picture', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(job) });
    const out = await r.json().catch(() => ({ error: 'сервер ответил непонятно' })); if (!r.ok) throw new Error(out.error); return out;
  }
  async function put(L, out, mark, label, reset) {
    const base = (L.imageName || 'картинка.png').replace(/\.\w+$/, '').replace(` (${mark})`, ''), bytes = Uint8Array.from(atob(out.image), (c) => c.charCodeAt(0));
    await replacePicture(L, new File([bytes], `${base} (${mark}).png`, { type: 'image/png' }), `${label} «${L.name}»`, reset);
  }

  // рисунок слоя сдвигается так, чтобы продолжать то, что уже покрасили другие слои и старая текстура
  async function fitPicture(L = S.layers[S.sel]) {
    check(L);
    const others = S.layers.filter((x) => x !== L && x.enabled && x.image), base = !!baker().base;
    if (!others.length && !base) throw new Error('рядом нет ни других слоёв, ни старой текстуры');
    const cover = baker().genMask(layerDesc(L), others.map(layerDesc), N), was = { on: L.enabled, holes: S.holes };
    let reference;
    L.enabled = false; S.holes = false;
    try { bakeNow(true, true); reference = renderLayerColor(L, N); } finally { L.enabled = was.on; S.holes = was.holes; bakeNow(); }
    const weight = gray((i) => cover[i * 4 + 1] * (base ? 1 : Math.min(1, cover[i * 4 + 2] / 128)));      // видно прямо и уже покрашено
    const out = await send({ op: 'fit', picture: await pictureOf(L), align: align(L), reference: await png(reference), weight: await png(weight) });
    if (out.image) await put(L, out, 'подогнан', 'Рисунок подогнан к соседям', { alignX: 0, alignY: 0, alignRot: 0, alignZoom: 1 });      // положение уже внутри картинки
    return out.report;
  }

  // краска, съехавшая с детали на соседнюю, возвращается к кромке этой детали
  async function reliefPicture(L = S.layers[S.sel], reach) {
    check(L); const depth = depthMetric(L, N), down = new Float32Array(N * N);
    for (let y = 0; y < N; y++) down.set(depth.subarray((N - 1 - y) * N, (N - y) * N), y * N);
    const wide = L.ortho ? L.scale : 2 * Math.tan(THREE.MathUtils.degToRad(L.fov) / 2) * (L.dist || 2);      // ширина кадра там, где стоит модель
    const out = await send({ op: 'relief', reach, picture: await pictureOf(L), align: align(L), normals: await png(renderLayerNormal(L, N)), pixel: wide / N, depth: await b64(new Blob([down])) });
    if (out.image) await put(L, out, 'по рельефу', 'Краска возвращена к кромкам', {});
    return out.report;
  }

  // с картинки снимается свет, нарисованный генератором: на модели свет должен быть только настоящий
  async function removeLight(L = S.layers[S.sel], strength = 0.8) {
    check(L);
    const depth = depthMetric(L, N);
    const out = await send({ op: 'unlight', strength, picture: await pictureOf(L), align: align(L), normals: await png(renderLayerNormal(L, N)), mask: await png(gray((i) => (depth[i] ? 255 : 0))) });
    if (out.image) await put(L, out, 'без света', 'Снят свет', {});
    return out.report;
  }

  const px = (v) => (v * N).toFixed(1) + ' px';
  const say = {
    fit: (L, r) => (r.applied ? `«${L.name}» подогнан к соседям: рисунок сдвинут в среднем на ${px(r.shift)}, больше всего на ${px(r.largest)}; совпадение ${Math.round(r.before * 100)} → ${Math.round(r.after * 100)}%. Отмена — Ctrl+Z`
      : `«${L.name}» не тронут: ${r.why}`),
    relief: (L, r) => (r.applied ? `«${L.name}»: краска вернулась к кромкам деталей, мест — ${r.places}, больше всего на ${px(r.largest)}. Отмена — Ctrl+Z` : `«${L.name}» не тронут: ${r.why}`),
    light: (L, r) => (r.applied ? `«${L.name}»: снят свет ${r.light}, он менял яркость в ${r.contrast.toFixed(1)} раза. Падающие тени и блики остались — их убирает кисть или новый кадр. Отмена — Ctrl+Z`
      : `«${L.name}» не тронут: ${r.why}`),
  };
  // кнопка: все выделенные слои по очереди, снизу вверх — верхний подгоняется уже к подогнанным
  async function each(button, kind, work) {
    const list = S.layers.filter((l) => l.image && (S.multi.has(l.id) || l === S.layers[S.sel])).reverse(), said = [];
    if (!list.length) return toast('Выбери слой с картинкой.', 'err');
    button.disabled = true;
    try { for (const L of list) { status(`«${L.name}»: считаю…`); said.push(say[kind](L, await work(L))); } status(said.join(' · ')); }
    catch (e) { toast('Не получилось: ' + e.message, 'err'); } finally { button.disabled = false; }
  }
  return { fitPicture, reliefPicture, removeLight, wire(fit, relief, light, strength) { fit.addEventListener('click', () => each(fit, 'fit', fitPicture)); relief.addEventListener('click', () => each(relief, 'relief', (L) => reliefPicture(L))); light.addEventListener('click', () => each(light, 'light', (L) => removeLight(L, +strength.value))); } };
}
