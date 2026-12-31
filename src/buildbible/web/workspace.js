// Shared workspace view ("Производство"): areas, pipeline stages, search, resource card,
// 3D model + clip pairing + A->B blend preview, and draft capture out of temporary storage.
import { Stage3D, THREE, disposeHierarchy, loadModel } from '/static/viewer3d.js';
import { besideOf } from '/static/beside.js';

const RU = 'ru-RU';
const intFmt = n => (n === null || n === undefined ? '—' : Number(n).toLocaleString(RU));
const numFmt = (n, d = 2) => Number(n).toLocaleString(RU, { minimumFractionDigits: d, maximumFractionDigits: d });

function fmtBytes(n) {
  if (n === null || n === undefined) return '—';
  if (n < 1024) return `${n} Б`;
  if (n < 1024 * 1024) return `${numFmt(n / 1024, 1)} КБ`;
  if (n < 1024 ** 3) return `${numFmt(n / 1024 / 1024, 1)} МБ`;
  return `${numFmt(n / 1024 ** 3, 2)} ГБ`;
}

const el = globalThis.BBControls.shell;

async function apiJson(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : (res.statusText || 'Ошибка запроса'));
  return body;
}

function fileUrl(projectId, root, path) {
  return `/api/connected/${encodeURIComponent(projectId)}/file?root=${encodeURIComponent(root)}&path=${encodeURIComponent(path)}`;
}

// The first bytes of a text file and the size of the whole of it.
async function beginning(url, last) {
  const res = await fetch(url, { headers: { Range: `bytes=0-${last}` } });
  if (!res.ok && res.status !== 416) throw new Error(`ошибка ${res.status}`); // 416: the file is empty
  return { all: Number((res.headers.get('Content-Range') || '').split('/')[1]) || 0,
    words: (res.ok ? await res.text() : '').replace(/\r\n?/g, '\n') };
}

const PAGE = 120;

// A small picture of the row; a file without one shows its ending.
function thumb(projectId, item) {
  const box = el('span', { class: 'ws-thumb', 'aria-hidden': 'true' }, (item.ext || '').slice(1, 6).toUpperCase());
  if (item.kind === 'image' && item.viewable) {
    const img = el('img', { src: `${fileUrl(projectId, item.viewer_root, item.viewer_path)}&small=96`, alt: '', loading: 'lazy', decoding: 'async' });
    img.addEventListener('error', () => img.remove());
    box.append(img);
  }
  return box;
}

const day = seconds => new Date(seconds * 1000).toLocaleDateString(RU, { day: 'numeric', month: 'short' });

function stageLabel(id) {
  return ({ raw: 'Сырьё', intermediate: 'Промежуточное', ready: 'Готовое', unsorted: 'Неразобранное' })[id] || id;
}

function bindClipToRoot(rawClip, root, label) {
  const boneNames = new Set();
  root.traverse(obj => {
    if (!obj.name) return;
    boneNames.add(obj.name);
    boneNames.add(THREE.PropertyBinding.sanitizeNodeName(obj.name));
  });
  const kept = [];
  for (const track of (rawClip.tracks || [])) {
    const parsed = THREE.PropertyBinding.parseTrackName(track.name);
    if (!parsed.nodeName || parsed.nodeName === 'clip_fx') continue;
    if (!boneNames.has(parsed.nodeName)) continue;
    kept.push(track.clone());
  }
  if (!kept.length) return { clip: rawClip.clone(), matched: 0 };
  return {
    clip: new THREE.AnimationClip(label || rawClip.name || 'clip', rawClip.duration, kept),
    matched: kept.length,
  };
}

function hasRenderableMesh(root) {
  let found = false;
  root.traverse(obj => {
    if (obj.isMesh || obj.isSkinnedMesh) found = true;
  });
  return found;
}

function createView({ projectId, projectName, sources, back }) {
  const state = {
    projectId,
    projectName: projectName || '',
    sources: Array.isArray(sources) ? sources : [],
    overview: null,
    areaId: 'all',
    stage: 'all',
    sourceId: 'all',
    groupId: null,
    groupPath: '',
    areaData: null,
    searchMode: false,
    searchQuery: '',
    searchKind: 'all',
    searchResults: null,
    selectedId: null,
    cardData: null,
    stage3d: null,
    blendRaf: 0,
    previewSeq: 0,
    carrierSelected: '',
    loadSeq: 0,
  };

  const dom = {};
  dom.status = el('p', { class: 'cx-muted ws-status', role: 'status' }, '');
  dom.searchInput = el('input', { type: 'text', 'aria-label': 'Найти файл', placeholder: 'Найти файл' });
  const select = (label, all) => el('select', { 'aria-label': label }, el.option({ value: 'all' }, all));
  dom.areaFilter = select('Область', 'Все области');
  dom.stageFilter = select('Стадия', 'Все стадии');
  dom.sourceFilter = select('Где лежит', 'Все папки');
  dom.searchKind = el('select', { 'aria-label': 'Что это' },
    el.option({ value: 'all' }, 'Все виды'),
    el.option({ value: 'model' }, 'Модели и движения'),
    el.option({ value: 'image' }, 'Картинки'),
    el.option({ value: 'video' }, 'Видео'),
    el.option({ value: 'audio' }, 'Звуки'),
    el.option({ value: 'text' }, 'Тексты и код'));
  dom.refreshBtn = el.action({ class: 'secondary small ws-again', title: 'Прочитать папки проекта заново', 'aria-label': 'Прочитать папки проекта заново' }, '↻');

  const topbar = el('div', { class: 'ws-topbar' },
    back ? el.action({ class: 'secondary small ws-back', on: { click: back } }, '← К вещам') : null,
    dom.searchInput, dom.areaFilter, dom.searchKind, dom.stageFilter, dom.sourceFilter, dom.refreshBtn);

  dom.areaHeader = el('div', { class: 'cx-muted' }, '');
  dom.materialsHost = el('div', {}, el('p', { class: 'cx-muted' }, 'Читаю папки проекта…'));
  dom.recipesHost = el('div', {});
  dom.toolsHost = el('div', {});
  dom.recentHost = el('div', {});
  dom.inspectorHost = el('aside', { class: 'ws-inspector', 'aria-label': 'Карточка файла' },
    el('section', { class: 'cx-block ws-card' },
      el('h3', {}, 'Карточка файла'),
      el('p', { class: 'cx-muted' }, 'Выберите файл в списке: здесь он откроется целиком.')));

  const blocksCol = el('div', { class: 'ws-blocks' },
    el('section', { class: 'cx-block ws-block', 'data-ws-block': 'materials' },
      el('h3', {}, el('span', {}, 'Файлы'), dom.areaHeader), dom.materialsHost),
    el('section', { class: 'cx-block ws-block', 'data-ws-block': 'recipes' },
      el('h3', {}, 'Заготовки и рецепты'), dom.recipesHost),
    el('section', { class: 'cx-block ws-block', 'data-ws-block': 'tools' },
      el('h3', {}, 'Инструменты'), dom.toolsHost),
    el('section', { class: 'cx-block ws-block', 'data-ws-block': 'recent' },
      el('h3', {}, 'Последняя работа'), dom.recentHost));

  const root = el('div', { class: 'ws-root is-search', 'data-workspace-root': projectId },
    topbar, dom.status,
    el('div', { class: 'ws-split' }, blocksCol, dom.inspectorHost));

  function stop3d() {
    if (state.blendRaf) { cancelAnimationFrame(state.blendRaf); state.blendRaf = 0; }
    if (state.stage3d) { state.stage3d.dispose(); state.stage3d = null; }
  }

  // What is chosen above the list; a source or an area that is gone falls back to «all».
  function renderFilters() {
    const ov = state.overview;
    if (!ov) return;
    const fill = (node, rows, value) => {
      node.replaceChildren(node.options[0], ...rows.map(r => el.option({ value: r.id }, r.count === undefined ? r.name || r.title || r.id : `${r.title} (${intFmt(r.count)})`)));
      node.value = rows.some(r => r.id === value) ? value : 'all';
      return node.value;
    };
    const srcs = ov.sources || state.sources || [];
    state.areaId = fill(dom.areaFilter, ov.areas || [], state.areaId);
    state.stage = fill(dom.stageFilter, ov.stages || [], state.stage);
    state.sourceId = fill(dom.sourceFilter, srcs.map(s => ({ id: s.id, name: `${s.name || s.id}${s.is_temp ? ' (черновики)' : ''}` })), state.sourceId);
    dom.sourceFilter.hidden = srcs.length < 2;
  }

  // An area is shown by its folders; words or a kind of file look through everything that is chosen.
  function show() {
    dom.areaFilter.value = state.areaId;
    dom.stageFilter.value = state.stage;
    return state.areaId === 'all' || dom.searchInput.value.trim() || dom.searchKind.value !== 'all' ? runSearch() : loadArea(state.areaId);
  }

  async function captureDraft(item, btn) {
    if (btn) btn.disabled = true;
    dom.status.textContent = `Фиксация ${item.name} в спутнике…`;
    try {
      const done = await apiJson(`/api/connected/${encodeURIComponent(projectId)}/workspace/capture`, {
        method: 'POST',
        body: JSON.stringify({ source_id: item.source_id, rel_path: item.rel_path }),
      });
      dom.status.textContent = done.already_captured
        ? `Уже зафиксировано как ${done.resource_id}`
        : `Зафиксировано в спутнике: ${done.resource_id}`;
      await refreshOverview();
      await openResource(done.resource_id);
    } catch (e) {
      dom.status.textContent = e.message;
      if (btn) btn.disabled = false;
    }
  }

  function makeItemRow(item) {
    const canCapture = item.is_temp_draft && !item.captured;
    const row = el('li', {
      class: 'ws-row ws-row-click' + (state.selectedId === item.id ? ' is-selected' : ''),
      'data-ws-resource': item.id,
      on: { click: () => openResource(item.id) },
    },
    thumb(projectId, item),
    el('div', { class: 'ws-row-main' },
      el('span', { class: 'ws-row-title' }, item.name),
      el('div', { class: 'ws-row-meta' },
        el('span', { class: 'ws-where', title: `${item.source_name}: ${item.rel_path}` }, item.made_by || item.dir_path || item.source_name),
        item.captured ? el('span', { class: 'ws-badge status-installed' }, 'В спутнике') : null)),
    el('div', { class: 'ws-row-acts' },
      el('span', { class: `ws-badge stage-${item.stage}` }, stageLabel(item.stage)),
      el('small', {}, `${fmtBytes(item.size)}, ${day(item.mtime)}`),
      canCapture ? el('button', {
        type: 'button', class: 'primary small',
        on: { click: ev => { ev.stopPropagation(); captureDraft(item, ev.currentTarget); } },
      }, 'Зафиксировать') : null));
    return row;
  }

  // What is not on the page yet is said and can be opened: a list that ends silently reads as «there is nothing more».
  function moreRow(shown, total, load) {
    if (shown >= total) return null;
    const left = total - shown;
    return el('div', { class: 'ws-more' },
      el('span', { class: 'cx-muted' }, `Показано ${intFmt(shown)} из ${intFmt(total)}`),
      el.action({ class: 'secondary small', on: { click: ev => { ev.currentTarget.disabled = true; load(); } } },
        `Показать ещё ${intFmt(Math.min(PAGE, left))}`));
  }

  function renderMaterials() {
    if (state.searchMode) {
      const res = state.searchResults;
      if (!res) return;
      dom.areaHeader.textContent = `${state.searchQuery ? `Поиск «${state.searchQuery}»` : 'Все файлы'}: ${intFmt(res.total)}`;
      if (!res.items.length) {
        const narrowed = [state.areaId, state.stage, state.sourceId, state.searchKind].some(v => v !== 'all');
        dom.materialsHost.replaceChildren(el('p', { class: 'cx-muted' }, narrowed ? 'Среди выбранного такого нет.' : 'Такого файла в проекте нет.'), ...(narrowed ? [el.action({ class: 'secondary small', on: { click: () => {
          Object.assign(state, { areaId: 'all', stage: 'all', sourceId: 'all' }); dom.sourceFilter.value = dom.searchKind.value = 'all'; show(); } } }, 'Искать во всём проекте')] : []));
        return;
      }
      dom.materialsHost.replaceChildren(el('ul', { class: 'ws-list' }, ...res.items.map(makeItemRow)),
        ...[moreRow(res.items.length, res.total, () => runSearch(true))].filter(Boolean));
      return;
    }

    const data = state.areaData;
    if (!data) {
      dom.materialsHost.replaceChildren(el('p', { class: 'cx-muted' }, 'Загрузка области…'));
      return;
    }
    const mat = data.materials || {};
    dom.areaHeader.textContent = `${data.area.title}: ${intFmt(data.counts.matched)} из ${intFmt(data.counts.total)}`;

    const nodes = [];
    if (mat.group_id) {
      nodes.push(el('div', { class: 'ws-group-banner' },
        el('span', {}, `${state.groupPath || 'Папка'} · файлов: ${intFmt(mat.group_total)}`),
        el('button', {
          type: 'button', class: 'secondary small',
          on: { click: () => { state.groupId = null; loadArea(state.areaId); } },
        }, '← Назад к списку')));
      const list = el('ul', { class: 'ws-list' }, ...(mat.group_items || []).map(makeItemRow));
      nodes.push(list);
      const more = moreRow((mat.group_items || []).length, mat.group_total, () => loadArea(state.areaId, true));
      if (more) nodes.push(more);
      dom.materialsHost.replaceChildren(...nodes);
      return;
    }

    const list = el('ul', { class: 'ws-list' });
    (mat.groups || []).forEach(g => {
      list.appendChild(el('li', { class: 'ws-row ws-row-click', 'data-ws-group': g.group_id,
        on: { click: () => { state.groupId = g.group_id; state.groupPath = g.dir_path || g.source_name; loadArea(state.areaId); } } },
      thumb(projectId, (g.sample_items || []).find(x => x.kind === 'image' && x.viewable) || (g.sample_items || [])[0] || {}),
      el('div', { class: 'ws-row-main' },
        el('span', { class: 'ws-row-title' }, `${g.title}/`),
        el('div', { class: 'ws-row-meta' },
          el('span', { class: 'ws-where', title: `${g.source_name}: ${g.dir_path || '/'}` }, g.dir_path || g.source_name))),
      el('div', { class: 'ws-row-acts' },
        el('span', { class: `ws-badge stage-${g.stage}` }, stageLabel(g.stage)),
        el('small', {}, day(g.mtime)),
        el.action({ class: 'secondary small' }, `Открыть ${intFmt(g.count)}`))));
    });
    (mat.items || []).forEach(item => list.appendChild(makeItemRow(item)));

    if (!list.children.length) {
      dom.materialsHost.replaceChildren(el('p', { class: 'cx-muted' }, 'По выбранному фильтру материалов нет.'));
    } else {
      const shown = (mat.groups || []).length + (mat.items || []).length;
      dom.materialsHost.replaceChildren(list, ...[moreRow(shown, data.counts.rows, () => loadArea(state.areaId, true))].filter(Boolean));
    }
  }

  function renderRecipes() {
    const rows = (state.areaData || {}).recipes || [];
    if (!rows.length) {
      dom.recipesHost.replaceChildren(el('p', { class: 'cx-muted' }, 'Для этой области заготовки не заданы.'));
      return;
    }
    dom.recipesHost.replaceChildren(el('ul', { class: 'ws-list' }, ...rows.map(r => el('li', { class: 'ws-row' },
      el('div', { class: 'ws-row-main' },
        el('span', { class: 'ws-row-title' }, r.title),
        el('div', { class: 'ws-row-meta' }, r.summary))))));
  }

  function renderTools() {
    const rows = (state.areaData || {}).tools || [];
    if (!rows.length) {
      dom.toolsHost.replaceChildren(el('p', { class: 'cx-muted' }, 'Инструменты для этой области не подключены.'));
      return;
    }
    dom.toolsHost.replaceChildren(el('ul', { class: 'ws-list' }, ...rows.map(t => el('li', { class: 'ws-row' },
      el('div', { class: 'ws-row-main' },
        el('span', { class: 'ws-row-title' }, t.title),
        t.detail ? el('div', { class: 'ws-row-meta' }, t.detail) : null),
      el('span', { class: `ws-badge status-${t.status}` }, t.status_label || t.status)))));
  }

  function renderRecent() {
    const rows = (state.areaData || {}).recent_work || [];
    if (!rows.length) {
      dom.recentHost.replaceChildren(el('p', { class: 'cx-muted' }, 'Недавних заданий и черновиков пока нет.'));
      return;
    }
    dom.recentHost.replaceChildren(el('ul', { class: 'ws-list' }, ...rows.map(r => {
      const isDraft = r.kind === 'temp_draft';
      const clickHandler = isDraft ? () => openResource(r.id) : null;
      return el('li', {
        class: 'ws-row' + (clickHandler ? ' ws-row-click' : ''),
        on: clickHandler ? { click: clickHandler } : {},
      },
      el('div', { class: 'ws-row-main' },
        el('span', { class: 'ws-row-title' }, r.title || r.name),
        el('div', { class: 'ws-row-meta' },
          isDraft ? el('span', {}, `${r.source_name}: ${r.rel_path}`) : null,
          r.by ? el('span', {}, r.by) : null,
          r.at ? el('span', {}, window.BBWords.when(r.at)) : null)),
      el('div', { class: 'ws-row-acts' },
        el('span', { class: `ws-badge ${isDraft ? 'stage-raw' : ''}` }, r.status || r.kind),
        r.can_capture ? el('button', {
          type: 'button', class: 'primary small',
          on: { click: ev => { ev.stopPropagation(); captureDraft(r, ev.currentTarget); } },
        }, 'Зафиксировать') : null));
    })));
  }

  // Models a clip without a body can be put on: those of the area the file lies in.
  async function carriersFor(item) {
    const area = (item.areas || [])[0];
    const shown = state.areaData && state.areaData.area.id === area ? state.areaData : area
      ? await apiJson(`/api/connected/${encodeURIComponent(projectId)}/workspace/areas/${encodeURIComponent(area)}?limit=1`).catch(() => null) : null;
    return ((shown || {}).materials || {}).carrier_models || [];
  }

  async function mountModelPreview(container, item, inspect) {
    const seq = ++state.previewSeq;
    stop3d();
    const canvasHost = el('div', { class: 'ws-3d-canvas' });
    const statusLine = el('div', { class: 'ws-3d-bar' }, el('span', { class: 'cx-muted' }, 'Загрузка 3D-модели…'));
    const blendRow = el('div', { class: 'ws-blend-row', hidden: true });
    container.replaceChildren(canvasHost, statusLine, blendRow);

    let stage;
    try {
      stage = new Stage3D(canvasHost);
      state.stage3d = stage;
    } catch (e) {
      statusLine.replaceChildren(el('span', { class: 'cx-muted' }, `3D-сцена недоступна: ${e.message}`));
      return;
    }

    const carriers = await carriersFor(item);
    if (seq !== state.previewSeq) return;
    const ext = (item.ext || '').toLowerCase();
    const beside = m => besideOf(m.viewer_path, path => fileUrl(projectId, m.viewer_root, path));

    try {
      const mainGltf = await loadModel(fileUrl(projectId, item.viewer_root, item.viewer_path), ext, beside(item));
      if (seq !== state.previewSeq) {
        disposeHierarchy(mainGltf.root);
        return;
      }

      const selfHasMesh = hasRenderableMesh(mainGltf.root);
      let activeRoot = mainGltf.root;
      let activeClips = [...(mainGltf.clips || [])];
      let pairingNote = '';

      let chosenCarrier = state.carrierSelected;
      if (!selfHasMesh && carriers.length && (!chosenCarrier || chosenCarrier === 'self')) {
        chosenCarrier = carriers[0].id;
        state.carrierSelected = chosenCarrier;
      }

      if (chosenCarrier && chosenCarrier !== 'self') {
        const carrier = carriers.find(c => c.id === chosenCarrier);
        if (carrier) {
          const carExt = carrier.viewer_path.slice(carrier.viewer_path.lastIndexOf('.')).toLowerCase();
          const carGltf = await loadModel(fileUrl(projectId, carrier.viewer_root, carrier.viewer_path), carExt, beside(carrier));
          if (seq !== state.previewSeq) {
            disposeHierarchy(mainGltf.root);
            disposeHierarchy(carGltf.root);
            return;
          }
          disposeHierarchy(mainGltf.root);
          activeRoot = carGltf.root;
          const bound = [];
          (mainGltf.clips || []).forEach(c => {
            const res = bindClipToRoot(c, activeRoot, c.name || item.name);
            bound.push(res.clip);
          });
          (carGltf.clips || []).forEach(c => {
            if (!bound.some(b => b.name === c.name)) bound.push(c);
          });
          activeClips = bound;
          pairingNote = `Носитель: ${carrier.name}`;
        }
      }

      stage.put(0, { root: activeRoot, clips: activeClips });
      stage.setTurntable(false);

      const controls = [];
      if (carriers.length && (ext === '.glb' || ext === '.gltf')) {
        const selCar = el('select', { 'aria-label': 'Модель-носитель',
          on: { change: ev => { state.carrierSelected = ev.target.value; mountModelPreview(container, item, inspect); } } },
        selfHasMesh ? el.option({ value: 'self' }, 'Сама модель') : null,
        ...carriers.map(c => el.option({ value: c.id }, c.name)));
        selCar.value = chosenCarrier || (selfHasMesh ? 'self' : carriers[0].id);
        controls.push(el('label', {}, 'Модель ', selCar));
      }

      const names = stage.clipNames();
      if (names.length) {
        const clipSel = el('select', { 'aria-label': 'Клип анимации',
          on: { change: ev => stage.setClip(ev.target.value) } },
        ...names.map(n => el.option({ value: n }, n)));
        stage.setClip(names[0]);
        clipSel.value = names[0];
        const playBtn = el.action({ class: 'secondary small',
          on: { click: ev => { stage.playing = !stage.playing; ev.currentTarget.textContent = stage.playing ? 'Пауза' : 'Играть'; } } }, 'Пауза');
        controls.push(el('label', {}, 'Клип ', clipSel), playBtn);
      }

      const skelBtn = el.action({ class: 'secondary small',
        on: { click: ev => { stage.skeleton = !stage.skeleton; ev.currentTarget.textContent = stage.skeleton ? 'Скрыть кости' : 'Скелет'; } } }, 'Скелет');
      controls.push(skelBtn);
      if (pairingNote) controls.push(el('span', { class: 'cx-muted' }, pairingNote));
      statusLine.replaceChildren(...controls);

      // Blend tester (A -> B): uses embedded clips and/or another GLB clip from the active area.
      const areaMat = (state.areaData || {}).materials || {};
      const peerGlbs = [
        ...(areaMat.items || []),
        ...((areaMat.groups || []).flatMap(g => g.sample_items || [])),
        ...(areaMat.group_items || []),
      ].filter((x, idx, arr) => x && x.id !== item.id
        && ['.glb', '.gltf'].includes((x.ext || '').toLowerCase())
        && arr.findIndex(y => y.id === x.id) === idx).slice(0, 20);

      const slot = stage.slots[0];
      if (slot && slot.mixer && (names.length >= 2 || (names.length >= 1 && peerGlbs.length >= 1))) {
        blendRow.hidden = false;
        const selA = el('select', { 'aria-label': 'Клип A' }, ...names.map(n => el.option({ value: n }, n)));
        const selB = el('select', { 'aria-label': 'Клип B' },
          ...names.map(n => el.option({ value: `self:${n}` }, n)),
          ...peerGlbs.map(g => el.option({ value: `file:${g.id}` }, `${g.name} (${g.source_name})`)));
        selA.value = names[0];
        if (names.length >= 2) selB.value = `self:${names[1]}`;
        else if (peerGlbs.length) selB.value = `file:${peerGlbs[0].id}`;

        const weightSlider = el.range({ min: '0', max: '1', step: '0.01', value: '0', 'aria-label': 'Вес перетекания A→B' });
        const weightLabel = el('span', {}, '0.00');
        const extActions = new Map();

        const resolveActionB = async val => {
          if (val.startsWith('self:')) return slot.actions.get(val.slice(5)) || null;
          if (!val.startsWith('file:')) return null;
          if (extActions.has(val)) return extActions.get(val);
          const peer = peerGlbs.find(g => `file:${g.id}` === val);
          if (!peer) return null;
          const pExt = (peer.ext || '.glb').toLowerCase();
          const pGltf = await loadModel(fileUrl(projectId, peer.viewer_root, peer.viewer_path), pExt, beside(peer));
          const firstClip = (pGltf.clips || [])[0];
          disposeHierarchy(pGltf.root);
          if (!firstClip) return null;
          const bound = bindClipToRoot(firstClip, activeRoot, `blendB:${peer.name}`);
          const act = slot.mixer.clipAction(bound.clip);
          extActions.set(val, act);
          return act;
        };

        const applyBlend = async () => {
          const w = parseFloat(weightSlider.value) || 0;
          weightLabel.textContent = w.toFixed(2);
          const actA = slot.actions.get(selA.value);
          const actB = await resolveActionB(selB.value);
          if (seq !== state.previewSeq) return;
          slot.actions.forEach((act, key) => {
            if (key !== selA.value && !(`self:${key}` === selB.value)) act.stop();
          });
          extActions.forEach((act, key) => { if (key !== selB.value) act.stop(); });
          if (actA) { actA.enabled = true; if (!actA.isRunning()) actA.play(); actA.setEffectiveWeight(1 - w); }
          if (actB) { actB.enabled = true; if (!actB.isRunning()) actB.play(); actB.setEffectiveWeight(w); }
          stage.playing = true;
        };

        weightSlider.addEventListener('input', () => { applyBlend(); });
        selA.addEventListener('change', () => { applyBlend(); });
        selB.addEventListener('change', () => { applyBlend(); });
        const fadeBtn = el.action({ class: 'secondary small', on: { click: async () => {
          if (state.blendRaf) cancelAnimationFrame(state.blendRaf);
          await resolveActionB(selB.value);
          if (seq !== state.previewSeq) return;
          const start = performance.now();
          const tick = now => {
            const p = Math.min(1, (now - start) / 250);
            weightSlider.value = String(p);
            applyBlend();
            if (p < 1) state.blendRaf = requestAnimationFrame(tick);
            else state.blendRaf = 0;
          };
          state.blendRaf = requestAnimationFrame(tick);
        } } }, 'Переход 0.25 с');
        blendRow.replaceChildren(
          el('span', {}, 'Blend A → B:'), selA, selB, weightSlider, weightLabel, fadeBtn);
      }
    } catch (e) {
      if (seq === state.previewSeq) {
        statusLine.replaceChildren(el('span', { class: 'cx-muted' }, `Не удалось показать 3D: ${e.message}`));
      }
    }
  }

  // A document reads right in the card; the whole of it, with its links and versions, is in the book.
  async function previewPage(box, item, url) {
    const open = (path, anchor) => (item.viewer_root === 'companion' || !window.BBBook ? window.BBViewer && window.BBViewer.open({ projectId, projectName: state.projectName, root: item.viewer_root, path, anchor,
      sources: (state.overview || {}).sources || state.sources }) : window.BBBook.open(projectId, item.viewer_root, path, { anchor }));
    const page = el('div', { class: 'ws-page' }, el('p', { class: 'cx-muted' }, 'Читаю документ…'));
    box.classList.add('is-page');
    box.append(page, el.action({ class: 'secondary small', on: { click: () => open(item.viewer_path) } }, 'Читать документ'));
    try {
      const { all, words } = await beginning(url, 262143);
      page.replaceChildren(window.BBMarkdown.render(words, { path: item.viewer_path, open, lines: false,
        image: path => fileUrl(projectId, item.viewer_root, path) }).node, all > 262144 ? el('p', { class: 'cx-muted' }, 'Здесь начало документа, целиком он открывается кнопкой ниже.') : '');
    } catch (e) { page.replaceChildren(el('p', { class: 'cx-muted' }, `Документ не прочитан: ${e.message}`)); }
  }

  // Code, notes and data are read in the card as they are.
  async function previewText(box, url) {
    const text = el('pre', { class: 'ws-text' }, 'Читаю файл…');
    box.append(text);
    try {
      const { all, words } = await beginning(url, 65535);
      text.textContent = words || 'Файл пустой.';
      if (all > 65536) box.append(el('p', { class: 'cx-muted ws-text-more' }, 'Здесь начало файла, целиком он открывается кнопкой выше.'));
    } catch (e) { text.textContent = `Файл не прочитан: ${e.message}`; }
  }

  function renderCard() {
    const data = state.cardData;
    if (!data || !data.resource) return;
    const item = data.resource;
    const insp = data.inspect || {};

    const areasTags = el('div', { class: 'ws-card-areas' }, ...(item.area_badges || []).map(a => el('button', {
      type: 'button', class: 'ws-area-tag',
      on: { click: () => { state.areaId = a.id; state.groupId = null; dom.searchInput.value = ''; dom.searchKind.value = 'all'; show(); } },
    }, a.title)));

    const canCapture = item.is_temp_draft && !item.captured;
    const actButtons = [
      canCapture ? el('button', {
        type: 'button', class: 'primary small',
        on: { click: ev => captureDraft(item, ev.currentTarget) },
      }, 'Зафиксировать в спутнике') : null,
      item.captured_asset && item.id !== item.captured_asset.resource_id ? el('button', {
        type: 'button', class: 'secondary small',
        on: { click: () => openResource(item.captured_asset.resource_id) },
      }, 'Открыть копию в спутнике') : null,
      item.viewable && window.BBViewer ? el('button', {
        type: 'button', class: 'secondary small',
        on: { click: () => window.BBViewer.open({
          projectId, projectName: state.projectName, root: item.viewer_root, path: item.viewer_path,
          sources: (state.overview || {}).sources || state.sources,
        }) },
      }, 'Полное окно просмотра') : null,
    ].filter(Boolean);

    const previewBox = el('div', { class: 'ws-preview-box' });
    const url = fileUrl(projectId, item.viewer_root, item.viewer_path);
    const ext = (item.ext || '').toLowerCase();

    if (['.glb', '.gltf', '.obj'].includes(ext)) {
      mountModelPreview(previewBox, item, insp);
    } else if (item.kind === 'image' && ['.png', '.jpg', '.jpeg', '.webp', '.svg', '.gif', '.bmp'].includes(ext)) {
      stop3d();
      previewBox.appendChild(el('img', { class: 'ws-media-el', src: url, alt: item.name }));
    } else if (item.kind === 'audio') {
      stop3d();
      previewBox.appendChild(el('audio', { class: 'ws-media-el', controls: true, src: url }));
    } else if (item.kind === 'video') {
      stop3d();
      previewBox.appendChild(el('video', { class: 'ws-media-el', controls: true, src: url }));
    } else if (window.BBMarkdown && window.BBMarkdown.isPage(item.viewer_path)) {
      stop3d();
      previewPage(previewBox, item, url);
    } else {
      stop3d();
      if (item.kind === 'text') previewText(previewBox, url);
      else previewBox.appendChild(el('p', { class: 'cx-muted', style: 'padding:12px;margin:0;' }, `Формат ${item.ext || item.kind} открывается внешним редактором или через инспектор фактов ниже.`));
    }

    const factRows = [
      ...(item.made_by ? [['Сделано инструментом', item.made_by]] : []),
      ['Стадия', stageLabel(item.stage)],
      ['Размер', fmtBytes(item.size)],
      ['Изменён', new Date(item.mtime * 1000).toLocaleString(RU, { dateStyle: 'long', timeStyle: 'short' })],
      ['Имя для агента', item.id],
    ];
    if (insp.model) {
      const m = insp.model;
      factRows.push(['Треугольники / вершины', `${intFmt(m.triangles)} / ${intFmt(m.vertices)}`]);
      if (m.meshes !== undefined) factRows.push(['Меши / кости', `${intFmt(m.meshes)} / ${intFmt(m.bones || 0)}`]);
      if (m.animation_count) factRows.push(['Клипы в файле', m.animations.map(a => `${a.name} (${numFmt(a.duration_s, 2)} с)`).join(', ')]);
      if (m.bounds) factRows.push(['Габарит', m.bounds.size.map(v => numFmt(v, 3)).join(' × ') + ' м']);
    }
    if (insp.image && insp.image.width) {
      factRows.push(['Пиксели', `${intFmt(insp.image.width)} × ${intFmt(insp.image.height)}`]);
    }

    const factsTable = el('table', { class: 'ws-facts' },
      el('tbody', {}, ...factRows.map(([k, v]) => el('tr', {}, el('th', {}, k), el('td', {}, String(v))))));

    const linksBlock = (data.links || []).length
      ? el('div', { style: 'margin-top:12px;' },
        el('h4', { style: 'margin:10px 0 6px;font-size:.9rem;color:var(--graphite);' }, 'Связанные файлы'),
        el('ul', { class: 'ws-list' }, ...data.links.map(l => el('li', {
          class: 'ws-row ws-row-click',
          on: { click: () => openResource(l.id) },
        }, el('div', { class: 'ws-row-main' },
          el('span', { class: 'ws-row-title' }, l.name),
          el('div', { class: 'ws-row-meta' }, el('span', { class: 'ws-where', title: `${l.source_name}: ${l.rel_path}` }, l.made_by || l.rel_path.split('/').slice(0, -1).join('/') || l.source_name)))))))
      : null;

    dom.inspectorHost.replaceChildren(el('section', { class: 'cx-block ws-card', 'data-ws-card': item.id },
      el('h3', {}, item.name),
      el('div', { class: 'ws-card-ids' }, `${item.source_name}: ${item.rel_path}`),
      areasTags,
      el('div', { class: 'ws-card-acts' }, ...actButtons),
      previewBox,
      factsTable,
      linksBlock));
  }

  async function openResource(resourceId) {
    state.selectedId = resourceId;
    state.carrierSelected = '';
    root.querySelectorAll('.ws-row[data-ws-resource]').forEach(node => {
      node.classList.toggle('is-selected', node.dataset.wsResource === resourceId);
    });
    try {
      const card = await apiJson(`/api/connected/${encodeURIComponent(projectId)}/workspace/resources/${encodeURIComponent(resourceId)}`);
      state.cardData = card;
      renderCard();
      // One column: the card stands above the list, and a chosen file is brought into sight.
      const { top } = dom.inspectorHost.getBoundingClientRect();
      if (getComputedStyle(dom.inspectorHost).position === 'static' && (top < 60 || top > innerHeight / 2)) dom.inspectorHost.scrollIntoView({ block: 'start', behavior: 'smooth' });
    } catch (e) {
      dom.status.textContent = e.message;
    }
  }

  // ``more``: the next page of the same list is put after what is already shown.
  async function loadArea(areaId, more = false) {
    const seq = ++state.loadSeq;
    const had = more ? state.areaData.materials : null;
    state.searchMode = false;
    root.classList.remove('is-search');
    state.areaId = areaId;
    const params = new URLSearchParams({
      stage: state.stage,
      source_id: state.sourceId,
      limit: String(PAGE),
      offset: String(had ? (state.groupId ? had.group_items.length : had.groups.length + had.items.length) : 0),
    });
    if (state.groupId) params.set('group_id', state.groupId);
    try {
      const data = await apiJson(`/api/connected/${encodeURIComponent(projectId)}/workspace/areas/${encodeURIComponent(areaId)}?${params}`);
      if (seq !== state.loadSeq) return;
      if (had) for (const part of ['groups', 'items', 'group_items']) data.materials[part] = [...had[part], ...data.materials[part]];
      state.areaData = data;
      renderMaterials();
      renderRecipes();
      renderTools();
      renderRecent();
    } catch (e) {
      if (seq === state.loadSeq) dom.status.textContent = e.message;
    }
  }

  async function runSearch(more = false) {
    const seq = ++state.loadSeq;
    const had = more ? state.searchResults.items : [];
    state.searchMode = true;
    root.classList.add('is-search');
    state.searchQuery = dom.searchInput.value.trim();
    state.searchKind = dom.searchKind.value;
    const params = new URLSearchParams({
      q: state.searchQuery,
      area_id: state.areaId,
      stage: state.stage,
      source_id: state.sourceId,
      kind: state.searchKind,
      limit: String(PAGE),
      offset: String(had.length),
    });
    try {
      const res = await apiJson(`/api/connected/${encodeURIComponent(projectId)}/workspace/search?${params}`);
      if (seq !== state.loadSeq) return;
      state.searchResults = { ...res, items: [...had, ...res.items] };
      renderMaterials();
    } catch (e) {
      if (seq === state.loadSeq) dom.status.textContent = e.message;
    }
  }

  async function refreshOverview(force = false) {
    dom.status.textContent = force ? 'Сканирование источников…' : '';
    try {
      const ov = await apiJson(`/api/connected/${encodeURIComponent(projectId)}/workspace${force ? '?refresh=true' : ''}`);
      state.overview = ov;
      const cut = (ov.sources || []).filter(s => (ov.truncated_sources || []).includes(s.id)).map(s => `«${s.name || s.id}»`);
      dom.status.textContent = ov.enabled
        ? cut.length ? `Показаны не все файлы: ${cut.join(', ')} — слишком большая папка, чтение остановлено` : ''
        : 'У проекта нет активного трека с рабочим пространством.';
      renderFilters();
      await show();
    } catch (e) {
      dom.status.textContent = e.message;
    }
  }

  const again = () => { state.groupId = null; clearTimeout(state.typing); show(); };
  dom.searchInput.addEventListener('input', () => { clearTimeout(state.typing); state.typing = setTimeout(again, 350); });
  dom.searchInput.addEventListener('keydown', ev => { if (ev.key === 'Enter') again(); });
  dom.searchKind.addEventListener('change', again);
  [[dom.areaFilter, 'areaId'], [dom.stageFilter, 'stage'], [dom.sourceFilter, 'sourceId']].forEach(([node, key]) => node.addEventListener('change', () => { state[key] = node.value; again(); }));
  dom.refreshBtn.addEventListener('click', () => refreshOverview(true));

  root._wsControl = {
    // ``q``: what the person was looking for among the things; the same words are looked for among the files.
    open: async q => {
      if (q) { dom.searchInput.value = q; dom.searchKind.value = 'all'; Object.assign(state, { stage: 'all', areaId: 'all', sourceId: 'all', groupId: null }); }
      if (!state.overview) await refreshOverview(false);
      else if (q) show();
    },
    hide: () => stop3d(),
  };
  return root;
}

window.BBWorkspace = {
  create: createView,
  open(node, q = '') { node?._wsControl?.open(q); },
  hide(node) { node?._wsControl?.hide(); },
};
window.dispatchEvent(new CustomEvent('bb-workspace-ready'));
