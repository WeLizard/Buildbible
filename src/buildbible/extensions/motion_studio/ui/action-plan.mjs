const PLAN_SCHEMA = 'motion-action-plan/v1';
const ASSET = 'motion-action-plan';
export const CHANNELS = ['body', 'hands', 'face', 'object'];
const SHA = /^[0-9a-f]{64}$/;
const LABEL_SIZE = 2048;

function line(value) {
  return typeof value === 'string' ? value.trim().slice(0, LABEL_SIZE) : '';
}

function lines(value, limit = 32) {
  return Array.isArray(value) ? value.slice(0, limit).map(line).filter(Boolean) : [];
}

function fail(message) { throw new Error(message); }

export function blankPlan() {
  return { schema: PLAN_SCHEMA, actions: [], edges: [] };
}

export function readPlan(data) {
  if (
    data?.schema !== PLAN_SCHEMA ||
    !Array.isArray(data.actions) || data.actions.length > 1000 ||
    !Array.isArray(data.edges) || data.edges.length > 10000
  ) fail('Неподдерживаемый формат плана действий.');
  const ids = new Set();
  for (const action of data.actions) {
    if (
      !action || !line(action.id) || ids.has(action.id) || !line(action.title) ||
      !line(action.source?.library) || !line(action.source?.node) || !SHA.test(action.source?.sha || '') ||
      typeof action.start !== 'string' || typeof action.slot !== 'string' ||
      !['keys', 'exits', 'refs', 'channels'].every(k => Array.isArray(action[k]) && action[k].every(v => typeof v === 'string')) ||
      !('binding' in action)
    ) fail('В плане обнаружено некорректное действие.');
    ids.add(action.id);
  }
  if (data.edges.some(e => !ids.has(e?.from) || !ids.has(e?.to))) fail('У перехода нет выбранного действия.');
  return data;
}

export function importLibrary(data, origin) {
  if (!Array.isArray(data?.sections) || !line(origin?.id) || !SHA.test(origin.sha || '')) {
    fail('Нужен JSON дерева действий с разделами и проверяемой версией.');
  }
  const nodes = new Map();
  function visit(items, section, parent = null, depth = 1) {
    if (!Array.isArray(items) || depth > 12) fail('Некорректная структура дерева действий.');
    for (const node of items) {
      const id = line(node?.id);
      if (!id || !line(node.name) || nodes.has(id) || nodes.size >= 3000) fail('Некорректный или повторный узел дерева действий.');
      nodes.set(id, {
        id, parent, section, title: line(node.name), summary: line(node.short),
        hints: [...new Set([...lines(node.next, 128), ...lines(node.crossNext, 128)])],
      });
      if (Array.isArray(node.subnodes) && node.subnodes.length) visit(node.subnodes, section, id, depth + 1);
    }
  }
  for (const section of data.sections) visit(section?.nodes, line(section?.short || section?.title || section?.id));
  if (!nodes.size) fail('В библиотеке нет действий.');
  return { id: origin.id, sha: origin.sha, title: line(data.title || origin.id), nodes };
}

function actionId(library, node) { return JSON.stringify([library, node]); }

export function addActions(plan, library, selected) {
  readPlan(plan);
  if (!Array.isArray(selected) || selected.some(id => !library.nodes.has(id))) fail('Выбранного действия нет в текущей библиотеке.');
  const actions = [...plan.actions];
  const known = new Set(actions.map(a => a.id));
  const added = new Set();
  for (const node of new Set(selected)) {
    const id = actionId(library.id, node);
    if (known.has(id)) continue;
    const item = library.nodes.get(node);
    actions.push({
      id, title: item.title,
      source: { library: library.id, node, sha: library.sha, section: item.section, parent: item.parent },
      start: '', keys: [], exits: [], refs: [], channels: [], slot: '', binding: null,
    });
    known.add(id);
    added.add(id);
  }
  if (!added.size) return plan;
  const edges = [...plan.edges];
  // Some older rows point across sections. Treat all edges as hints, not engine transitions.
  // Infer hints only for pairs selected from this same exact library revision.
  const available = new Set(actions.filter(a => a.source.library === library.id && a.source.sha === library.sha).map(a => a.id));
  for (const action of actions) {
    if (!available.has(action.id)) continue;
    for (const node of library.nodes.get(action.source.node)?.hints || []) {
      const to = actionId(library.id, node);
      if (available.has(to) && (added.has(action.id) || added.has(to))) edges.push({ from: action.id, to });
    }
  }
  return readPlan({ ...plan, actions, edges });
}

export function saveAction(plan, actionId, changes) {
  if (!plan.actions.some(a => a.id === actionId)) fail('Действие больше не в проекте.');
  const title = line(changes.title);
  if (!title) fail('У действия должно быть название.');
  return readPlan({
    ...plan,
    actions: plan.actions.map(a => a.id !== actionId ? a : ({
      ...a, title, start: line(changes.start), keys: lines(changes.keys), exits: lines(changes.exits),
      refs: lines(changes.refs), channels: [...new Set(lines(changes.channels).filter(c => CHANNELS.includes(c)))],
      slot: line(changes.slot),
    })),
  });
}

export function removeAction(plan, id) {
  return readPlan({
    ...plan,
    actions: plan.actions.filter(a => a.id !== id),
    edges: plan.edges.filter(e => e.from !== id && e.to !== id),
  });
}

function utf8Base64(text) {
  const bytes = new TextEncoder().encode(text);
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

export function makePlanStore(pid, request, fileUrl) {
  if (!pid) fail('Сначала выберите проект.');
  const prefix = '/api/connected/' + encodeURIComponent(pid);
  const revision = row => {
    if (!SHA.test(row?.sha || '') || !Number.isInteger(row.generation)) fail('У плана нет версии для безопасного сохранения.');
    return { sha: row.sha, generation: row.generation };
  };
  return {
    async load() {
      const wb = await request(prefix + '/workbench');
      const current = wb.assets?.find(a => a.asset === ASSET);
      if (!current) return { plan: blankPlan(), base: null };
      const base = revision(current);
      const plan = readPlan(await request(fileUrl(pid, current.file)));
      // Files are expected to be content-addressed. The upload CAS here still protects against
      // any concurrent replacement after this read, even when the editor only has one panel.
      return { plan, base };
    },
    async save(plan, base) {
      const data = JSON.stringify(readPlan(plan), null, 2);
      if (new TextEncoder().encode(data).length > (1 << 20)) fail('План больше 1 МБ; сократите текст заметок.');
      const row = await request(prefix + '/assets/upload', {
        method: 'POST',
        body: JSON.stringify({
          asset: ASSET, name: ASSET + '.json', data_base64: utf8Base64(data),
          expected: base?.sha ?? null, generation: base?.generation ?? null,
        }),
      });
      return revision(row);
    },
  };
}
