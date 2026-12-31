const VERTEX_LIMIT = 24;
const FACE_AREA_LIMIT = 4;
const EPSILON = 1e-6;

const textNumber = value => Number.isFinite(value) ? Number(value.toFixed(5)) : null;

export function vertexSamples(perf) {
  const meshes = [];
  perf.root.traverse(node => {
    const position = node.isSkinnedMesh && node.geometry?.attributes?.position;
    if (position?.count) meshes.push({ mesh: node, count: position.count });
  });
  if (!meshes.length) return [];
  // Cover separate parts when possible, then spend the remaining budget on
  // the largest gaps. Small accessories must not crowd out the body.
  const parts = meshes.sort((a, b) => b.count - a.count).slice(0, VERTEX_LIMIT);
  for (const part of parts) part.n = 1;
  for (let i = parts.length; i < VERTEX_LIMIT; i += 1) {
    const next = parts.reduce((best, part) => part.n < part.count &&
      (!best || part.count / part.n > best.count / best.n) ? part : best, null);
    if (!next) break;
    next.n++;
  }
  return parts.flatMap(({ mesh, count, n }) => Array.from({ length: n },
    (_, i) => ({ mesh, index: Math.floor((i + 0.5) * count / n) })));
}

function evaluatedSamples(perf, samples) {
  perf.root.updateMatrixWorld(true);
  return samples.map(({ mesh, index }) => {
    const position = mesh.getVertexPosition(index, new perf.T.Vector3()).applyMatrix4(mesh.matrixWorld);
    const skin = mesh.geometry.attributes.skinWeight;
    const weights = skin ? Array.from({ length: skin.itemSize }, (_, i) => skin.getComponent(index, i)) : [];
    const sum = weights.reduce((total, value) => total + value, 0);
    return { position: position.toArray(), weighted: weights.length > 0 && sum > EPSILON,
      invalidWeight: weights.some(value => !Number.isFinite(value) || value < 0), offSum: weights.length > 0 && sum > EPSILON && Math.abs(sum - 1) > 0.001 };
  });
}

function vertexDelta(before, after) {
  let changed = 0, maximum = 0, weighted = 0, invalidWeights = 0, offSum = 0;
  for (let i = 0; i < before.length; i += 1) {
    const a = before[i], b = after[i];
    if (a.weighted || b.weighted) weighted += 1;
    if (a.invalidWeight || b.invalidWeight) invalidWeights += 1;
    if (a.offSum || b.offSum) offSum += 1;
    const distance = Math.hypot(...a.position.map((value, axis) => value - b.position[axis]));
    if (distance > EPSILON) changed += 1;
    maximum = Math.max(maximum, distance);
  }
  return { sampled: before.length, weighted, changed, maximum: textNumber(maximum), invalidWeights, offSum };
}

function handleDelta(before, after) {
  const old = new Map(before.map(handle => [handle.id, handle]));
  let changed = 0;
  for (const handle of after) {
    const prior = old.get(handle.id);
    if (!prior) continue;
    const moved = prior.actualPosition?.some((value, i) => Math.abs(value - handle.actualPosition[i]) > EPSILON);
    const turned = prior.actualRotation?.some((value, i) => Math.abs(value - handle.actualRotation[i]) > EPSILON);
    const morphed = Number.isFinite(prior.value) && Number.isFinite(handle.value) && Math.abs(prior.value - handle.value) > EPSILON;
    if (moved || turned || morphed) changed += 1;
  }
  return changed;
}

/** Run bounded, portable checks using only this profile's supported poses and face channels. */
export function autoCheckRig(pose, perf) {
  if (!pose?.profile || typeof pose.snapshot !== 'function' || typeof pose.restore !== 'function' ||
      typeof pose.preset !== 'function' || typeof pose.handles !== 'function' || !perf?.root || !Array.isArray(perf.bones)) {
    return { status: 'unavailable', summary: 'Автопроверка профиля недоступна.', lines: ['Нет полного интерфейса профиля позы или загруженного персонажа.'], checks: [] };
  }

  const base = pose.snapshot(), beforeUndo = pose.canUndo, beforeRedo = pose.canRedo;
  const samples = vertexSamples(perf), checks = [], lines = [];
  const supported = new Set((pose.profile.presets || []).map(item => item.id));
  const presetLabels = new Map((pose.profile.presets || []).map(item => [item.id, item.label || item.id]));
  const bodyPresets = ['support', 'squat', 'stepL', 'stepR', 'split', 'long-split'].filter(id => supported.has(id));
  const faces = (pose.profile.face || []).filter(channel => channel.mode === 'morph' &&
    Number.isFinite(channel.min) && Number.isFinite(channel.max) && channel.max - channel.min > EPSILON);
  const faceAreas = new Set();
  const faceChannels = faces.filter(channel => {
    const area = channel.area || channel.id;
    if (faceAreas.has(area) || faceAreas.size >= FACE_AREA_LIMIT) return false;
    faceAreas.add(area);
    return true;
  });

  pose.begin();
  try {
    for (const id of bodyPresets) {
      const restored = pose.restore(base);
      if (!restored.ok) { checks.push({ id, status: 'unavailable', reason: restored.reason }); continue; }
      const before = evaluatedSamples(perf, samples), handlesBefore = pose.handles();
      const outcome = pose.preset(id);
      if (!outcome.ok) { checks.push({ id, status: 'unavailable', reason: outcome.reason }); continue; }
      const after = evaluatedSamples(perf, samples), handlesAfter = pose.handles();
      const vertices = vertexDelta(before, after), controls = handleDelta(handlesBefore, handlesAfter);
      const residuals = handlesAfter.filter(handle => handle.mode === 'ik' && handle.targetPosition)
        .map(handle => ({ id: handle.id, reached: handle.residual?.reached ?? null,
          position: textNumber(handle.residual?.position), orientation: textNumber(handle.residual?.orientation) }));
      const check = { id, status: 'checked', controlsChanged: controls, vertices, residuals };
      checks.push(check);
      lines.push(`${presetLabels.get(id) || id}: изменилось контроллеров ${controls}, вершин ${vertices.changed} из ${vertices.sampled}.`);
      const unreachable = residuals.filter(item => item.reached === false).length;
      if (unreachable) lines.push(`${presetLabels.get(id) || id}: недостижимых целей ${unreachable}.`);
      if (vertices.invalidWeights || vertices.offSum) lines.push(`Проблемы весов: ошибок ${vertices.invalidWeights}, сумм вне допуска ${vertices.offSum}.`);
    }

    for (const channel of faceChannels) {
      const restored = pose.restore(base);
      if (!restored.ok) { checks.push({ id: channel.id, status: 'unavailable', reason: restored.reason }); continue; }
      const before = evaluatedSamples(perf, samples), handlesBefore = pose.handles();
      const target = Math.abs(channel.max - channel.rest) >= Math.abs(channel.min - channel.rest) ? channel.max : channel.min;
      const outcome = pose.morph(channel.id, target);
      if (!outcome.ok) { checks.push({ id: channel.id, status: 'unavailable', reason: outcome.reason }); continue; }
      const after = evaluatedSamples(perf, samples), handlesAfter = pose.handles();
      const vertices = vertexDelta(before, after), controls = handleDelta(handlesBefore, handlesAfter);
      checks.push({ id: channel.id, area: channel.area || '', status: 'checked', controlsChanged: controls, vertices });
      lines.push(`${channel.label || channel.id}: изменилось контроллеров ${controls}, вершин ${vertices.changed} из ${vertices.sampled}.`);
      if (vertices.invalidWeights || vertices.offSum) lines.push(`Проблемы весов: ошибок ${vertices.invalidWeights}, сумм вне допуска ${vertices.offSum}.`);
    }
  } catch (error) {
    checks.push({ status: 'error', reason: String(error?.message || error) });
    lines.push('Проверка остановилась из-за ошибки.');
  } finally {
    const restored = pose.restore(base);
    pose.end();
    if (!restored.ok) checks.push({ status: 'restore-failed', reason: restored.reason });
  }

  if (!bodyPresets.length) lines.push('Тело: профиль не объявляет безопасные опорные или пробные позы.');
  if (!faceChannels.length) lines.push('Лицо: поддерживаемых морф-каналов для безопасной пробы нет.');
  const unsupportedFace = (pose.profile.face || []).filter(channel => channel.mode !== 'morph').length;
  if (unsupportedFace) lines.push(`Лицевые кости не проверялись: нет безопасных пробных углов (${unsupportedFace}).`);
  if (!samples.length) lines.push('Деформация: у модели нет доступных точек поверхности с костями.');
  else if (checks.some(c => c.controlsChanged && !c.vertices.changed)) {
    lines.unshift('Если в выборке нет движения, проверь эту область на модели. Контроллер мог изменить другие вершины.');
  }

  const exactState = JSON.stringify(pose.snapshot()) === JSON.stringify(base);
  const historySame = pose.canUndo === beforeUndo && pose.canRedo === beforeRedo;
  if (!exactState || !historySame) lines.push('Не удалось подтвердить восстановление позы и истории действий.');
  const hasWeightProblems = checks.some(item => item.vertices && (item.vertices.invalidWeights || item.vertices.offSum));
  const hasUnreachable = checks.some(item => item.residuals?.some(residual => residual.reached === false));
  const failed = checks.some(item => item.status === 'error' || item.status === 'restore-failed');
  const warning = failed || !exactState || !historySame || hasWeightProblems || hasUnreachable;
  const profile = { kind: pose.profile.kind || 'по цепям модели', family: pose.profile.family || 'не указан', fingerprint: pose.profile.fingerprint || '' };
  const tried = checks.filter(item => item.status === 'checked').length;
  const status = warning || (tried && !samples.length) ? 'warning' : tried ? 'checked' : 'unavailable';
  return { status,
    summary: tried ? `Автопроверка · ${tried} проб` : 'Автопроверка без доступных проб', lines, checks, profile,
    sampledVertices: samples.length, restored: exactState && historySame };
}
