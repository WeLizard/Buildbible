// Manual capture packages and saved image variants. All files are assembled in the browser.

export function initCaptureKit({ S, $, renderLayerShaded, renderLayerColor, renderLayerNormal, depthMaps, rgbaToBlob, bakeNow, folderOf, toast, depthMetric, bakerCamera, unprojectPixel, distToZone, chooseVariant }) {
  let captureSeq = 0;
  const maskSource = () => $('#kitMaskSource').value;
  const updateMask = () => { $('#kitMaskRow').hidden = $('#kitMode').value !== 'mask'; };
  $('#kitMode').addEventListener('change', updateMask);
  updateMask();

  function buildPrompt(mode, files) {
    const task = {
      clay: 'Add flat material colour using the shape shown in Image 1.',
      edit: 'Edit the existing material shown in Image 1. Preserve every detail outside the requested changes.',
      mask: 'Edit Image 1 only inside the white area of Image 2. Keep the image outside that mask unchanged.',
    }[mode];
    const numbers = files.map(({name}) => /^(\d+)_(.+)\.[^.]+$/.exec(name)).filter(Boolean);
    const instructions = $('#kitNotes').value.trim();
    return [
      task,
      'Keep the camera, framing, proportions, silhouette and exact alignment of Image 1. Return a single square albedo image without baked lighting, text or watermarks.',
      'Input files in order: ' + numbers.map(([,number,role]) => `Image ${number}: ${role}`).join('; ') + '.',
      instructions,
    ].filter(Boolean).join('\n\n');
  }

  async function thumbOf(blob) {
    const image = await createImageBitmap(blob);
    try {
      const canvas = document.createElement('canvas');
      canvas.width = canvas.height = 96;
      canvas.getContext('2d').drawImage(image, 0, 0, 96, 96);
      return canvas.toDataURL('image/jpeg', 0.75);
    } finally { image.close(); }
  }

  async function makeKit(L) {
    const size = Number($('#kitSize').value) || 1024;
    const previous = $('#kitPrevious').checked && L.variants?.[L.activeVariant ?? L.variants.length - 1]?.blob;
    const references = [...$('#kitRefs').files];
    const inputs = { normal: true, depth: true, prev: Boolean(previous), ref: references.length > 0 };
    const mode = $('#kitMode').value, captureId = `kit_${++captureSeq}_${Date.now()}`;
    if (bakeNow) bakeNow();
    const files = [], add = (name, blob) => files.push({ name, blob });
    if (mode === 'clay') add('1_clay.png', await rgbaToBlob(renderLayerShaded(L, size), size, true));
    else add('1_albedo.png', await rgbaToBlob(renderLayerColor(L, size), size, true));
    let n = 1;
    if (mode === 'mask') {
      const mb = buildAllowedMask(L, size);
      if (!mb || !maskHasPixels(mb, size)) { toast('Маска пуста. Выдели область на слое.', 'warn'); return null; }
      n++; add(`${n}_mask.png`, await rgbaToBlob(mb, size, true));
    }
    n++; add(`${n}_normal.png`, await rgbaToBlob(renderLayerNormal(L, size), size, true));
    const D = depthMaps(L, size);
    n++; add(`${n}_depth.png`, await rgbaToBlob(D.g8, size, false));
    if (previous) add(`${++n}_previous.png`, previous);
    for (const file of references) {
      const ext = /\.(png|jpe?g|webp)$/i.exec(file.name)?.[1]?.toLowerCase();
      if (!ext) throw new Error('Для референса подходит PNG, JPEG или WebP.');
      add(`${++n}_reference.${ext}`, file);
    }
    const mk = new Uint8ClampedArray(size * size * 4); for (let i = 0; i < size * size; i++) { const v = D.g16[i] > 0 ? 255 : 0; mk[i * 4] = mk[i * 4 + 1] = mk[i * 4 + 2] = v; mk[i * 4 + 3] = 255; }
    add('silhouette_mask.png', await rgbaToBlob(mk, size, false));
    const cam = { note: 'Параметры камеры слоя (three.js, Y вверх, фронт модели = +Z) для проверки соответствия ракурса', name: L.name, ortho: !!L.ortho, frame_size_m: +L.scale.toFixed(5), fov_deg: +L.fov.toFixed(4), distance_m: +(L.dist || 0).toFixed(4), matrix_world_column_major: L.m.map((x) => +x.toFixed(7)), image_size_px: size, view_dir_to_camera: (() => { const e = L.m, b = [e[8], e[9], e[10]], n = Math.hypot(...b) || 1; return b.map((x) => +(x / n).toFixed(5)); })(), zone: L.zone && L.zone.use ? { point: L.zone.point.toArray().map((x) => +x.toFixed(5)), r_in_m: +L.zone.rIn.toFixed(4), r_out_m: +L.zone.rOut.toFixed(4), cylinder_along_view: L.zone.cyl !== false } : null, align: { x_px: +((L.alignX || 0) * 1024).toFixed(2), y_px: +((L.alignY || 0) * 1024).toFixed(2), rot_deg: +(L.alignRot || 0).toFixed(3), zoom: +(L.alignZoom || 1).toFixed(4) } };
    add('camera.json', new Blob([JSON.stringify(cam, null, 1)], { type: 'application/json' }));
    const manifest = { captureId, layerId: L.id, layerName: L.name, mode, maskSource: mode === 'mask' ? maskSource() : null, captureRev: S.rev || 0, imageSize: size, inputs, createdAt: new Date().toISOString(), note: 'Верни результат на указанный слой. Размер кадра и ракурс должны совпадать с исходным.' };
    add('manifest.json', new Blob([JSON.stringify(manifest, null, 1)], { type: 'application/json' }));
    const prompt = buildPrompt(mode, files);
    const readme = `Комплект для ручной правки (слой «${L.name}», режим ${mode}).\n\nПорядок работы:\n1. Прикрепите пронумерованные файлы по порядку номеров: в промпте они обозначены Image 1, Image 2 и т. д.\n2. Добавьте текст из prompt.txt.\n3. Сохраните готовое изображение как gen.png в папку слоя (${folderOf(L)}), затем выберите «Подхватить изображения» или перетащите файл на слой в списке.\nsilhouette_mask.png и camera.json предназначены для проверки: контур результата должен совпадать с маской, а camera.json описывает ракурс (орто или перспектива, размер кадра в метрах и направление).\nВ manifest.json записаны слой, режим и размер кадра.\nКадр квадратный ${size}×${size}; результат должен быть того же размера и ракурса.\n`;
    return { files, prompt, readme };
  }
  function buildAllowedMask(L, N) {
    // buf в порядке снизу вверх (как contextBuf из renderLayerColor); PNG отдаётся с flipY=true
    const src = maskSource(), buf = new Uint8Array(N * N * 4);
    const D = depthMetric(L, N);
    if (!D) return null;
    if (src === 'layer') {
      // видимость кодируется красным каналом (bake: wi *= mask.r): чёрное = стёрто = разрешено; alpha всегда 255
      if (L.maskCanvas) {
        const c = document.createElement('canvas'); c.width = c.height = N;
        const g = c.getContext('2d'); g.drawImage(L.maskCanvas, 0, 0, N, N);
        const px = g.getImageData(0, 0, N, N).data;
        for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) { const i = y * N + x, j = (N - 1 - y) * N + x; const v = px[j * 4] < 128 && D[i] > 0 ? 255 : 0; buf[i * 4] = buf[i * 4 + 1] = buf[i * 4 + 2] = v; buf[i * 4 + 3] = 255; }
      }
    } else if (L.zone && L.zone.use) {
      const cam = bakerCamera(L), z = L.zone;
      for (let py = 0; py < N; py++) for (let px = 0; px < N; px++) {
        const i = py * N + px;
        if (!(D[i] > 0)) continue;
        const wp = unprojectPixel(L, N, (px + 0.5) / N, (py + 0.5) / N, D[i]);
        if (!wp) continue;
        const d = distToZone(wp, z, cam);
        if (d <= z.rOut) { buf[i * 4] = buf[i * 4 + 1] = buf[i * 4 + 2] = 255; }
        buf[i * 4 + 3] = 255;
      }
    }
    // силуэтное отсечение: пиксели без модели всегда чёрные
    for (let i = 0; i < N * N; i++) { if (!(D[i] > 0)) { buf[i * 4] = buf[i * 4 + 1] = buf[i * 4 + 2] = 0; } buf[i * 4 + 3] = 255; }
    return buf;
  }
  function maskHasPixels(buf, N) { for (let i = 0; i < N * N; i++) if (buf[i * 4] > 0) return true; return false; }

  async function restoreVariants(L, entries, f) {
    const files = entries.filter((e) => e.name.startsWith(f + '/') && /^gen_v\d+\.png$/i.test(e.name.slice(f.length + 1))).sort((a, b) => a.name.localeCompare(b.name));
    if (!files.length) return;
    L.variants = [];
    for (const e of files) {
      const name = e.name.slice(f.length + 1); let iou = null;
      const te = entries.find((x) => x.name === e.name.replace(/\.png$/i, '.txt'));
      if (te) { try { const t = await te.file.text(); const value = t.match(/^silhouette_iou:\s*([\d.]+)/m); if (value) iou = Number(value[1]); } catch (_) {} }
      let thumb = ''; try { thumb = await thumbOf(e.file); } catch (_) {}
      L.variants.push({ name, blob: e.file, iou, thumb, saved: true });
    }
    L.activeVariant = L.variants.length - 1; L.genThumb = L.variants[L.activeVariant].thumb;
  }


  function syncVariants() {
    const layer = S.layers[S.sel], select = $('#genVariants'), box = $('#genVarBox');
    const variants = layer?.variants || [];
    box.hidden = !variants.length;
    const placeholder = new Option('Выбрать вариант', '');
    placeholder.disabled = true;
    select.replaceChildren(placeholder, ...variants.map((variant, index) => {
      const report = Number.isFinite(variant.iou) ? ` · силуэт ${(variant.iou * 100).toFixed(0)}%` : '';
      return new Option(variant.name + report, index);
    }));
    const current = variants.findIndex(variant => variant.name === layer?.imageName);
    select.value = current < 0 ? '' : String(current);
  }

  $('#genVariants').addEventListener('change', async event => {
    const layer = S.layers[S.sel], index = Number(event.currentTarget.value), variant = layer?.variants?.[index];
    if (!variant) return;
    try {
      await chooseVariant(layer, variant, index);
    } catch (error) {
      syncVariants();
      toast(error.message, 'err');
    }
  });

  return { makeKit, restoreVariants, syncVariants };
}
