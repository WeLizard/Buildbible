import {materialLayerImage} from './material-project.js';

/** Preview and commit a source-pinned PBR revision. */
export function wireMaterialRebuild({$, getWork, applyLayer, canApply}) {
  const dialog = $('#materialRebuildDialog');
  const form = $('#materialRebuildForm');
  const preset = $('#materialRebuildPreset');
  const describe = $('#materialRebuildScope');
  const status = $('#materialRebuildStatus');
  const result = $('#materialRebuildResult');
  const button = $('#materialRebuildPreview');
  const channel = $('#materialRebuildChannel');
  const image = $('#materialRebuildImage');
  const candidate = $('#materialRebuildDownload');
  const receipt = $('#materialRebuildReceipt');
  const compare = $('#materialRebuild3d');
  const comparison = $('#materialRebuildComparison');
  const canvas = $('#materialRebuildCanvas');
  const view = $('#materialRebuildView');
  const light = $('#materialRebuildLight');
  const apply = $('#materialApplyLayer');
  let scope, source, run, request;
  let viewer, saved, committing, channelUrl, selectionRequest, canCommitSaved;
  const urls = [];

  function objectUrl(blob) {
    const url = URL.createObjectURL(blob);
    urls.push(url);
    return url;
  }

  async function showChannel() {
    const selected = channel.value;
    const token = selectionRequest = {};
    if (saved) {
      try {
        const blob = await materialLayerImage(saved, selected);
        if (token !== selectionRequest) return;
        if (channelUrl) URL.revokeObjectURL(channelUrl);
        channelUrl = URL.createObjectURL(blob);
        image.src = channelUrl;
      } catch (error) {
        if (token === selectionRequest) status.textContent = 'Не удалось открыть карту слоя. ' + error.message;
        return;
      }
    } else if (run) image.src = run.directory + '/' + selected + '.png';
    image.hidden = false;
    comparison.hidden = true;
  }

  function closeResult() {
    result.hidden = true;
    image.removeAttribute('src');
    run = null;
    saved = null;
    canCommitSaved = null;
    selectionRequest = null;
    if (channelUrl) URL.revokeObjectURL(channelUrl);
    channelUrl = null;
    for (const url of urls.splice(0)) URL.revokeObjectURL(url);
    viewer?.dispose();
    viewer = null;
    comparison.hidden = true;
    compare.disabled = false;
    apply.hidden = true;
  }

  function open(selected) {
    scope = selected;
    source = getWork();
    form.reset();
    closeResult();
    form.hidden = false;
    preset.hidden = !scope;
    describe.textContent = scope
      ? `${scope.name} · ${scope.triangles.length} граней. Материал наносится на всю деталь, включая скрытые стороны.`
      : 'Загрузите рецепт для исходного GLB, открытого в студии.';
    status.textContent = source ? '' : 'Сначала загрузите исходный GLB.';
    button.disabled = !source;
    dialog.showModal();
  }

  function openSaved(layer, before, checkDraft = null) {
    closeResult();
    source = {bytes:before};
    saved = layer;
    canCommitSaved = checkDraft;
    form.hidden = true;
    describe.textContent = checkDraft ? 'Черновик проекции поверх PBR' : 'Сохранённый материальный слой';
    status.textContent = `Материал ${layer.receipt.materialIndex + 1} · ${layer.receipt.targetTexels} текселей`;
    candidate.href = objectUrl(layer.candidate);
    receipt.href = objectUrl(new Blob([JSON.stringify(layer.receipt, null, 2)], {type:'application/json'}));
    result.hidden = false;
    apply.hidden = !checkDraft || !canApply;
    dialog.showModal();
    void showChannel();
  }

  function rgb(hex) {
    return [1, 3, 5].map(start => Number.parseInt(hex.slice(start, start + 2), 16));
  }

  async function readRecipe() {
    const file = form.elements.recipe.files[0];
    if (file) {
      const json = JSON.parse((await file.text()).replace(/^\uFEFF/, ''));
      if (json.operation === 'materialRebuild') {
        const {operation, glb, output, ...recipe} = json;
        return recipe;
      }
      return json;
    }
    if (!scope) throw Error('Выберите JSON-рецепт.');
    const {mesh, primitive, triangles, assetSha256} = scope;
    const e = form.elements;
    return {
      sourceSha256: source.sha || assetSha256,
      regions: [{mesh, primitive, triangles, material: {
        baseColorSrgb: rgb(e.color.value), emissionSrgb: rgb(e.emission.value),
        roughness: e.roughness.valueAsNumber, metallic: e.metallic.valueAsNumber,
        mapping: e.mapping.value, frequency: e.frequency.valueAsNumber,
        strength: e.strength.valueAsNumber, seed: e.seed.valueAsNumber,
      }}],
    };
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!source || request || committing) return;
    if (getWork()?.bytes !== source.bytes) {
      status.textContent = 'Модель или UV изменились. Откройте пересборку заново.';
      return;
    }
    const controller = new AbortController();
    request = controller;
    button.disabled = true;
    closeResult();
    status.textContent = 'Рассчитываю материал и проверяю границы UV…';
    try {
      const json = new TextEncoder().encode(JSON.stringify(await readRecipe()));
      const header = new DataView(new ArrayBuffer(4));
      header.setUint32(0, json.byteLength, true);
      const body = new Blob([header, json, source.bytes], {type:'application/octet-stream'});
      const response = await fetch(`/api/editor/projection/material-rebuild?project=${encodeURIComponent(new URLSearchParams(location.search).get('project') || '')}`, {method:'POST', body, signal:controller.signal});
      const data = await response.json();
      if (request !== controller) return;
      if (!response.ok) throw Error(data.error);
      if (source.bytes !== getWork()?.bytes) throw Error('Исходная модель или UV изменились за время пересборки.');
      run = data;
      candidate.href = run.directory + '/candidate.glb';
      receipt.href = run.directory + '/receipt.json';
      status.textContent = `Черновик · ${run.targetTexels} текселей выделения · ${run.protectedTexels} защищённых текселей`;
      result.hidden = false;
      apply.hidden = !canApply;
      void showChannel();
    } catch (error) {
      if (request === controller) status.textContent = error.message;
    } finally {
      if (request === controller) {
        request = null;
        button.disabled = false;
      }
    }
  });
  apply.addEventListener('click', async () => {
    if ((!run && !canCommitSaved) || request || committing) return;
    const current = run || saved;
    const base = source;
    committing = true;
    apply.disabled = button.disabled = true;
    const fetchFile = async name => {
      const response = await fetch(current.directory + '/' + name);
      if (!response.ok) throw Error('Не удалось загрузить ' + name);
      return response;
    };
    try {
      let layer = saved;
      if (run) {
        const [glb, maskFile, report] = await Promise.all([
          fetchFile('candidate.glb'), fetchFile('mask.png'), fetchFile('receipt.json'),
        ]);
        layer = {candidate:await glb.blob(), mask:await maskFile.blob(), receipt:await report.json()};
      } else if (!canCommitSaved()) {
        throw Error('Слои проекции изменились. Постройте черновик заново.');
      }
      if ((run || saved) !== current) return;
      await applyLayer(layer, base);
      dialog.close();
    } catch (error) {
      if (current === (run || saved)) status.textContent = error.message;
    } finally {
      committing = false;
      apply.disabled = button.disabled = false;
    }
  });
  channel.addEventListener('change', () => void showChannel());
  const showComparison = () => viewer?.show(view.value, light.value);
  compare.addEventListener('click', async () => {
    if (!run && !saved) return;
    const selectedRun = run || saved;
    compare.disabled = true;
    try {
      if (!viewer) {
        const {createMaterialPreview} = await import('./material-preview.js');
        if ((run || saved) !== selectedRun) return;
        const bytes = source.bytes instanceof Blob ? await source.bytes.arrayBuffer() : source.bytes;
        const preview = await createMaterialPreview(canvas, bytes, candidate.href);
        if ((run || saved) !== selectedRun) {
          preview.dispose();
          return;
        }
        viewer = preview;
      }
      showComparison();
      comparison.hidden = false;
      image.hidden = true;
    } catch (error) {
      if ((run || saved) === selectedRun) status.textContent = 'Сравнение на модели не открылось. ' + error.message;
    } finally {
      if ((run || saved) === selectedRun) compare.disabled = false;
    }
  });
  view.addEventListener('change', showComparison);
  light.addEventListener('change', showComparison);
  dialog.addEventListener('close', () => {
    request?.abort();
    request = null;
    closeResult();
    source = scope = null;
  });
  $('#materialRecipeOpen').addEventListener('click', () => open(null));
  return {open, openSaved};
}
