import * as THREE from './vendor/three/three.module.js';
import { OrbitControls } from './vendor/three/controls/OrbitControls.js';
import { GLTFLoader } from './vendor/three/loaders/GLTFLoader.js';
import { NodeGraphEngine } from './nodegraph.js';
// Looks and clean-up are shared with the common viewer (viewer3d.js).
import { disposeHierarchy, shadingMaterial } from './viewer3d.js';

(() => {
  'use strict';

  let currentProjectId = null;
  let renderer, scene, camera, controls;
  let currentModel = null;
  let skeletonHelper = null;
  let gridHelper = null;
  let mixer = null;
  let animations = [];
  let clock = new THREE.Clock();

  // Motion Node Graph
  let motionGraph = null;
  const clipActions = new Map();
  let motionNodeCounter = 1;

  // Lighting groups
  const lightsPbr = new THREE.Group();
  const lightsClay = new THREE.Group();

  // Material caching for non-destructive shading mode switching
  const originalMaterials = new Map();
  const wireOverlays = new Map();

  let shadingMode = 'clay'; // 'clay' | 'wire' | 'normals' | 'pbr'
  let showWireOverlay = false;
  let showSkeleton = false;
  let isPlayingAnim = true;
  let isQuadView = false;
  let camFront = null;
  let camSide = null;
  let camTop = null;

  const $ = id => document.getElementById(id);

  function init() {
    const container = $('inspector-canvas-container');
    if (!container) return;

    // 1. Renderer setup
    renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: true,
      preserveDrawingBuffer: true,
      powerPreference: 'high-performance'
    });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setClearColor(0x090b0e, 1);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.1;

    container.appendChild(renderer.domElement);

    // 2. Scene & Camera setup
    scene = new THREE.Scene();
    camera = new THREE.PerspectiveCamera(45, container.clientWidth / (container.clientHeight || 1), 0.05, 100);
    camera.position.set(0, 1.2, 3.5);

    // Quad View fixed cameras
    camFront = new THREE.PerspectiveCamera(45, 1, 0.05, 100);
    camFront.position.set(0, 1.0, 3.6);
    camFront.lookAt(0, 1.0, 0);

    camSide = new THREE.PerspectiveCamera(45, 1, 0.05, 100);
    camSide.position.set(3.6, 1.0, 0);
    camSide.lookAt(0, 1.0, 0);

    camTop = new THREE.PerspectiveCamera(45, 1, 0.05, 100);
    camTop.position.set(0, 4.2, 0.001);
    camTop.lookAt(0, 1.0, 0);

    // 3. Controls setup
    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.minDistance = 0.3;
    controls.maxDistance = 25;
    controls.target.set(0, 0.6, 0);
    controls.autoRotate = true;
    controls.autoRotateSpeed = 1.0;

    controls.addEventListener('start', () => {
      const chkRotate = $('chk-autorotate');
      if (chkRotate) {
        chkRotate.checked = false;
        controls.autoRotate = false;
      }
    });

    // 4. Lights setup
    // Clay / Studio lighting
    lightsClay.add(new THREE.HemisphereLight(0xffffff, 0x1f242d, 1.2));
    const clayKey = new THREE.DirectionalLight(0xffffff, 1.2);
    clayKey.position.set(3, 5, 4);
    lightsClay.add(clayKey);
    const clayFill = new THREE.DirectionalLight(0xffffff, 0.4);
    clayFill.position.set(-4, 2, -3);
    lightsClay.add(clayFill);
    scene.add(lightsClay);

    // PBR lighting
    lightsPbr.add(new THREE.AmbientLight(0xffffff, 0.45));
    const pbrKey = new THREE.DirectionalLight(0xffffff, 1.3);
    pbrKey.position.set(4, 6, 5);
    lightsPbr.add(pbrKey);
    const pbrRim = new THREE.DirectionalLight(0x93c5fd, 0.6);
    pbrRim.position.set(-4, 3, -4);
    lightsPbr.add(pbrRim);
    scene.add(lightsPbr);

    // 5. Grid Helper
    gridHelper = new THREE.GridHelper(10, 20, 0x3b82f6, 0x222730);
    gridHelper.position.y = 0;
    scene.add(gridHelper);

    // 6. Motion Node Graph setup
    const graphContainer = $('node-canvas-container');
    const graphSvg = $('node-graph-svg');
    const graphLayer = $('node-graph-layer');
    if (graphContainer && graphSvg && graphLayer) {
      motionGraph = new NodeGraphEngine({
        container: graphContainer,
        svg: graphSvg,
        layer: graphLayer,
        onEvaluation: (data) => evaluateMotionGraph(data)
      });
    }

    // 7. Event listeners & UI bindings
    setupUI();
    setupDropZone();
    setupMotionGraphSplitter();
    setupMotionGraphToolbar();
    onResize();

    window.addEventListener('resize', onResize);
    window.addEventListener('buildbible-view-3d', (e) => {
      onResize();
      if (e.detail && e.detail.projectId) {
        currentProjectId = e.detail.projectId;
        if (e.detail.filePath) {
          loadModelFromProject(currentProjectId, e.detail.filePath);
        } else {
          loadProject3DAssets(currentProjectId);
        }
      }
    });

    // Start render loop
    animate();
  }

  function setupUI() {
    // Shading mode buttons
    document.querySelectorAll('.shading-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.shading-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        setShadingMode(btn.dataset.mode);
      });
    });

    // Checkboxes
    const chkWire = $('chk-wire-overlay');
    if (chkWire) chkWire.addEventListener('change', (e) => toggleWireOverlay(e.target.checked));

    const chkSkel = $('chk-skeleton');
    if (chkSkel) chkSkel.addEventListener('change', (e) => toggleSkeleton(e.target.checked));

    const chkGrid = $('chk-grid');
    if (chkGrid) chkGrid.addEventListener('change', (e) => {
      if (gridHelper) gridHelper.visible = e.target.checked;
    });

    const chkRotate = $('chk-autorotate');
    if (chkRotate) chkRotate.addEventListener('change', (e) => {
      if (controls) controls.autoRotate = e.target.checked;
    });

    // Asset select
    const selectAsset = $('inspector-asset-select');
    if (selectAsset) {
      selectAsset.addEventListener('change', (e) => {
        if (e.target.value && currentProjectId) {
          loadModelFromProject(currentProjectId, e.target.value);
        }
      });
    }

    // Upload button & hidden input
    const btnUpload = $('btn-inspector-upload');
    const fileInput = $('inspector-file-input');
    if (btnUpload && fileInput) {
      btnUpload.addEventListener('click', () => fileInput.click());
      fileInput.addEventListener('change', (e) => {
        const file = e.target.files[0];
        if (file) loadModelFromFile(file);
      });
    }

    // Snapshot button
    const btnSnapshot = $('btn-inspector-snapshot');
    if (btnSnapshot) {
      btnSnapshot.addEventListener('click', captureSnapshot);
    }

    // Animation play/pause & clip selection
    const btnAnimPlay = $('btn-anim-play');
    if (btnAnimPlay) {
      btnAnimPlay.addEventListener('click', () => {
        isPlayingAnim = !isPlayingAnim;
        btnAnimPlay.textContent = isPlayingAnim ? '⏸ Пауза' : '▶ Воспроизвести';
      });
    }

    const selectAnim = $('select-anim-clip');
    if (selectAnim) {
      selectAnim.addEventListener('change', (e) => {
        const clipName = e.target.value;
        if (motionGraph) {
          const targetNode = Array.from(motionGraph.nodes.values()).find(n => n.type === 'clip' && n.data.clipName === clipName);
          const outNode = Array.from(motionGraph.nodes.values()).find(n => n.type === 'output');
          if (targetNode && outNode) {
            motionGraph.connect(targetNode.id, 'pose', outNode.id, 'pose');
          }
        }
      });
    }

    // Quad View Toggle Button
    const btnQuad = $('btn-toggle-quad-view');
    if (btnQuad) {
      btnQuad.addEventListener('click', () => {
        isQuadView = !isQuadView;
        btnQuad.classList.toggle('active', isQuadView);
        const overlay = $('inspector-quad-overlay');
        if (overlay) {
          overlay.style.display = isQuadView ? 'grid' : 'none';
        }
      });
    }
  }

  function setupDropZone() {
    const container = $('inspector-canvas-container');
    const dropZone = $('inspector-drop-zone');
    if (!container) return;

    ['dragenter', 'dragover'].forEach(name => {
      container.addEventListener(name, (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (dropZone) dropZone.classList.add('drag-over');
      });
    });

    ['dragleave', 'drop'].forEach(name => {
      container.addEventListener(name, (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (dropZone) dropZone.classList.remove('drag-over');
      });
    });

    container.addEventListener('drop', (e) => {
      e.preventDefault();
      const file = e.dataTransfer && e.dataTransfer.files[0];
      if (file && (file.name.endsWith('.glb') || file.name.endsWith('.gltf'))) {
        loadModelFromFile(file);
      }
    });
  }

  async function loadProject3DAssets(projectId) {
    const select = $('inspector-asset-select');
    if (!select) return;
    select.innerHTML = '<option value="">(Поиск 3D моделей...)</option>';

    try {
      const res = await fetch(`/api/projects/${projectId}/assets/3d`);
      if (!res.ok) throw new Error('Failed to fetch 3d assets');
      const assets = await res.json();

      select.innerHTML = '';
      if (assets.length === 0) {
        select.innerHTML = '<option value="">(В проекте нет .glb моделей)</option>';
        return;
      }

      const defaultOpt = document.createElement('option');
      defaultOpt.value = '';
      defaultOpt.textContent = `— Выберите модель (${assets.length} найдено) —`;
      select.appendChild(defaultOpt);

      assets.forEach(a => {
        const opt = document.createElement('option');
        opt.value = a.path;
        opt.textContent = `${a.name} (${Math.round(a.size / 1024)} KB)`;
        select.appendChild(opt);
      });

      // Auto-load first asset
      if (assets.length > 0) {
        select.value = assets[0].path;
        loadModelFromProject(projectId, assets[0].path);
      }
    } catch (err) {
      select.innerHTML = '<option value="">(Ошибка загрузки ассетов)</option>';
      console.warn('Could not load 3d assets:', err);
    }
  }

  async function loadModelFromProject(projectId, filePath) {
    const dropZone = $('inspector-drop-zone');
    if (dropZone) dropZone.style.display = 'none';

    updateStatsDisplay('Загрузка модели из проекта...');
    const url = `/api/projects/${projectId}/files/raw?path=${encodeURIComponent(filePath)}`;

    const loader = new GLTFLoader();
    loader.load(
      url,
      (gltf) => onModelLoaded(gltf, filePath.split('/').pop()),
      undefined,
      (err) => {
        console.error('Failed to load GLTF model', err);
        updateStatsDisplay('Ошибка загрузки: ' + (err.message || 'Некорректный формат'));
      }
    );
  }

  function loadModelFromFile(file) {
    const dropZone = $('inspector-drop-zone');
    if (dropZone) dropZone.style.display = 'none';

    updateStatsDisplay(`Чтение файла ${file.name}...`);
    const objectUrl = URL.createObjectURL(file);

    const loader = new GLTFLoader();
    loader.load(
      objectUrl,
      (gltf) => {
        onModelLoaded(gltf, file.name);
        URL.revokeObjectURL(objectUrl);
      },
      undefined,
      (err) => {
        console.error('Failed to load local model', err);
        updateStatsDisplay('Ошибка загрузки файла');
        URL.revokeObjectURL(objectUrl);
      }
    );
  }

  function onModelLoaded(gltf, modelName) {
    // 1. Clean previous model
    if (currentModel) {
      scene.remove(currentModel);
      disposeHierarchy(currentModel);
      currentModel = null;
    }
    if (skeletonHelper) {
      scene.remove(skeletonHelper);
      skeletonHelper = null;
    }
    if (mixer) {
      mixer.stopAllAction();
      mixer = null;
    }
    originalMaterials.clear();
    wireOverlays.clear();

    const model = gltf.scene || gltf.scenes[0];
    currentModel = model;

    // 2. Normalization & Centering (standard 2-unit box)
    const bbox = new THREE.Box3().setFromObject(model);
    const size = new THREE.Vector3();
    const center = new THREE.Vector3();
    bbox.getSize(size);
    bbox.getCenter(center);

    const maxDim = Math.max(size.x, size.y, size.z);
    const scale = maxDim > 0 ? 2.0 / maxDim : 1.0;
    model.scale.setScalar(scale);

    // Center model at floor level (Y=0)
    model.position.x = -center.x * scale;
    model.position.y = -bbox.min.y * scale;
    model.position.z = -center.z * scale;

    // 3. Cache original materials and configure shadows
    let totalVerts = 0;
    let totalTris = 0;
    let meshCount = 0;

    model.traverse((node) => {
      if (node.isMesh) {
        meshCount++;
        node.castShadow = true;
        node.receiveShadow = true;

        if (node.geometry) {
          totalVerts += node.geometry.attributes.position ? node.geometry.attributes.position.count : 0;
          if (node.geometry.index) {
            totalTris += node.geometry.index.count / 3;
          } else if (node.geometry.attributes.position) {
            totalTris += node.geometry.attributes.position.count / 3;
          }
        }

        // Cache original materials
        originalMaterials.set(node, node.material);

        // Pre-build wireframe overlay
        if (node.geometry) {
          const wireGeo = new THREE.WireframeGeometry(node.geometry);
          const wireMat = new THREE.LineBasicMaterial({ color: 0x60a5fa, linewidth: 1, transparent: true, opacity: 0.65 });
          const wireLine = new THREE.LineSegments(wireGeo, wireMat);
          wireLine.visible = showWireOverlay;
          node.add(wireLine);
          wireOverlays.set(node, wireLine);
        }
      }
    });

    scene.add(model);

    // 4. Skeleton Helper
    skeletonHelper = new THREE.SkeletonHelper(model);
    skeletonHelper.material.linewidth = 2;
    skeletonHelper.material.color = new THREE.Color(0xef4444);
    skeletonHelper.visible = showSkeleton;
    scene.add(skeletonHelper);

    // 5. Animations setup & Motion Graph
    animations = gltf.animations || [];
    clipActions.clear();
    if (animations.length > 0) {
      mixer = new THREE.AnimationMixer(currentModel);
      animations.forEach(clip => {
        const action = mixer.clipAction(clip);
        action.play();
        action.setEffectiveWeight(0);
        clipActions.set(clip.name, action);
      });
    }
    setupAnimationControls(animations);
    buildInitialMotionGraph(animations);

    // 6. Apply current shading mode
    applyShadingMode();

    // 7. Update UI Stats
    updateStatsDisplay(`Треугольники: ${totalTris.toLocaleString()} | Вершины: ${totalVerts.toLocaleString()} | Модель: ${modelName}`);

    // Adjust camera view
    controls.target.set(0, 1.0, 0);
    camera.position.set(0, 1.2, 3.5);
    controls.update();
  }

  function setupAnimationControls(clips) {
    const animControls = $('anim-controls');
    const selectAnim = $('select-anim-clip');
    if (!animControls || !selectAnim) return;

    if (!clips || clips.length === 0) {
      animControls.style.display = 'none';
      return;
    }

    animControls.style.display = 'flex';
    selectAnim.innerHTML = '';

    clips.forEach((clip, idx) => {
      const opt = document.createElement('option');
      opt.value = clip.name || `clip_${idx}`;
      opt.textContent = `${clip.name || `Анимация ${idx + 1}`} (${clip.duration.toFixed(2)}s)`;
      selectAnim.appendChild(opt);
    });
  }

  function setupMotionGraphSplitter() {
    const resizer = $('resizer-motion-graph');
    const panel = $('motion-graph-panel');
    const wrapper = $('inspector-split-wrapper');
    const btnToggle = $('btn-toggle-motion-graph');

    if (btnToggle && panel) {
      btnToggle.addEventListener('click', () => {
        panel.classList.toggle('collapsed');
        const isCollapsed = panel.classList.contains('collapsed');
        btnToggle.classList.toggle('active', !isCollapsed);
        onResize();
        if (!isCollapsed && motionGraph) {
          motionGraph.updateTransform();
        }
      });
    }

    if (resizer && panel && wrapper) {
      let isResizing = false;

      resizer.addEventListener('mousedown', (e) => {
        e.preventDefault();
        isResizing = true;
        resizer.classList.add('resizing');
        document.body.style.cursor = 'col-resize';
      });

      window.addEventListener('mousemove', (e) => {
        if (!isResizing) return;
        const rect = wrapper.getBoundingClientRect();
        const newWidth = rect.right - e.clientX;
        if (newWidth >= 260 && newWidth <= rect.width - 260) {
          panel.style.width = `${newWidth}px`;
          onResize();
          if (motionGraph) motionGraph.updateTransform();
        }
      });

      window.addEventListener('mouseup', () => {
        if (isResizing) {
          isResizing = false;
          resizer.classList.remove('resizing');
          document.body.style.cursor = 'default';
        }
      });
    }
  }

  function setupMotionGraphToolbar() {
    const btnAddClip = $('btn-graph-add-clip');
    const btnAddBlend = $('btn-graph-add-blend');
    const btnAddTransition = $('btn-graph-add-transition');
    const btnCenter = $('btn-graph-center');
    const btnReset = $('btn-graph-reset');

    if (btnAddClip) {
      btnAddClip.addEventListener('click', () => {
        if (!animations || animations.length === 0) {
          alert('В загруженной модели отсутствуют анимации');
          return;
        }
        const clipIdx = (motionNodeCounter++) % animations.length;
        const clip = animations[clipIdx];
        const id = `clip_custom_${motionNodeCounter}`;
        createClipNode(clip, 40, 50 + (motionNodeCounter % 4) * 60, id);
      });
    }

    if (btnAddBlend) {
      btnAddBlend.addEventListener('click', () => {
        const id = `blend_${motionNodeCounter++}`;
        createBlendNode(id, `Blend Tree #${motionNodeCounter}`, 220, 90, 0.5);
      });
    }

    if (btnAddTransition) {
      btnAddTransition.addEventListener('click', () => {
        const id = `trans_${motionNodeCounter++}`;
        createTransitionNode(id, `Transition #${motionNodeCounter}`, 220, 130);
      });
    }

    if (btnCenter && motionGraph) {
      btnCenter.addEventListener('click', () => {
        motionGraph.centerView();
      });
    }

    if (btnReset) {
      btnReset.addEventListener('click', () => {
        buildInitialMotionGraph(animations);
      });
    }
  }

  function createClipNode(clip, x, y, customId) {
    if (!motionGraph) return null;
    const id = customId || `clip_${Date.now()}_${Math.floor(Math.random() * 1000)}`;
    const clipName = clip.name || 'animation';
    const dur = clip.duration || 0;

    return motionGraph.addNode({
      id,
      type: 'clip',
      title: clipName,
      icon: '🎬',
      x,
      y,
      params: {
        clipName,
        duration: dur,
        speed: 1.0
      },
      outputs: [{ name: 'pose', label: 'Поза' }],
      bodyHtml: `
        <div style="font-size: 0.7rem; color: #64748b; margin-bottom: 4px;">Длительность: ${dur.toFixed(2)}s</div>
        <div class="node-slider-row">
          <span style="font-size: 0.68rem; color: #94a3b8;">Скорость:</span>
          <input type="range" class="node-slider clip-speed" min="0.1" max="2.5" step="0.1" value="1.0">
          <span class="node-slider-val clip-speed-val">1.0x</span>
        </div>
      `,
      onInit: (nodeRecord, el) => {
        const slider = el.querySelector('.clip-speed');
        const valEl = el.querySelector('.clip-speed-val');
        if (slider && valEl) {
          slider.addEventListener('input', (e) => {
            const spd = parseFloat(e.target.value);
            valEl.textContent = `${spd.toFixed(1)}x`;
            nodeRecord.data.speed = spd;
            motionGraph.evaluate();
          });
        }
      }
    });
  }

  function createBlendNode(id, title, x, y, initialWeight = 0.0) {
    if (!motionGraph) return null;
    return motionGraph.addNode({
      id,
      type: 'blend',
      title: title || 'Blend Tree (Микшер)',
      icon: '🎛',
      x,
      y,
      params: {
        weight: initialWeight
      },
      inputs: [
        { name: 'pose_a', label: 'Клип A' },
        { name: 'pose_b', label: 'Клип B' }
      ],
      outputs: [{ name: 'pose', label: 'Смешанная поза' }],
      bodyHtml: `
        <div class="node-slider-row">
          <span style="font-size: 0.68rem; color: #94a3b8;">A</span>
          <input type="range" class="node-slider blend-weight" min="0" max="1" step="0.01" value="${initialWeight}">
          <span style="font-size: 0.68rem; color: #94a3b8;">B</span>
          <span class="node-slider-val blend-weight-val">${Math.round(initialWeight * 100)}% B</span>
        </div>
      `,
      onInit: (nodeRecord, el) => {
        const slider = el.querySelector('.blend-weight');
        const valEl = el.querySelector('.blend-weight-val');
        if (slider && valEl) {
          slider.addEventListener('input', (e) => {
            const w = parseFloat(e.target.value);
            valEl.textContent = `${Math.round(w * 100)}% B`;
            nodeRecord.data.weight = w;
            motionGraph.evaluate();
          });
        }
      }
    });
  }

  function createTransitionNode(id, title, x, y) {
    if (!motionGraph) return null;
    return motionGraph.addNode({
      id,
      type: 'transition',
      title: title || 'Transition (Переход)',
      icon: '🔀',
      x,
      y,
      params: {
        duration: 0.4,
        targetState: 'target'
      },
      inputs: [
        { name: 'pose_from', label: 'Состояние A' },
        { name: 'pose_to', label: 'Состояние B' }
      ],
      outputs: [{ name: 'pose', label: 'Выходная поза' }],
      bodyHtml: `
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
          <button type="button" class="node-play-btn btn-toggle-state" style="width: 100%; font-size: 0.7rem;">🔀 Переключить (A ⇄ B)</button>
        </div>
        <div class="node-slider-row">
          <span style="font-size: 0.68rem; color: #94a3b8;">Время:</span>
          <input type="range" class="node-slider trans-duration" min="0.1" max="2.0" step="0.1" value="0.4">
          <span class="node-slider-val trans-duration-val">0.4s</span>
        </div>
      `,
      onInit: (nodeRecord, el) => {
        const slider = el.querySelector('.trans-duration');
        const valEl = el.querySelector('.trans-duration-val');
        const btnToggle = el.querySelector('.btn-toggle-state');

        if (slider && valEl) {
          slider.addEventListener('input', (e) => {
            const dur = parseFloat(e.target.value);
            valEl.textContent = `${dur.toFixed(1)}s`;
            nodeRecord.data.duration = dur;
            motionGraph.evaluate();
          });
        }

        if (btnToggle) {
          btnToggle.addEventListener('click', () => {
            nodeRecord.data.targetState = nodeRecord.data.targetState === 'target' ? 'source' : 'target';
            btnToggle.textContent = nodeRecord.data.targetState === 'target' ? '🔀 Активно: Состояние B' : '🔀 Активно: Состояние A';
            motionGraph.evaluate();
          });
        }
      }
    });
  }

  function buildInitialMotionGraph(clips) {
    if (!motionGraph) return;
    motionGraph.clear();

    if (!clips || clips.length === 0) {
      motionGraph.addNode({
        id: 'node_output_character',
        type: 'output',
        title: 'Персонаж (Статика)',
        icon: '👤',
        x: 220,
        y: 80,
        inputs: [{ name: 'pose', label: 'Поза' }],
        bodyHtml: '<div style="color: var(--text-muted); font-size: 0.72rem;">Модель не имеет анимаций</div>'
      });
      const statusBar = $('motion-graph-status-text');
      if (statusBar) statusBar.textContent = 'В модели отсутствуют анимационные треки';
      return;
    }

    // 1. Output Node
    motionGraph.addNode({
      id: 'node_output_character',
      type: 'output',
      title: 'Персонаж (Скелет)',
      icon: '👤',
      x: 350,
      y: 70,
      inputs: [{ name: 'pose', label: 'Поза' }],
      bodyHtml: '<div id="node-output-status" style="color: var(--text-muted); font-size: 0.72rem;">Подключение к скелету...</div>'
    });

    // 2. Add Clip Nodes
    clips.forEach((clip, idx) => {
      createClipNode(clip, 25, 25 + idx * 115, `clip_${idx}`);
    });

    // 3. Connect Initial Setup
    if (clips.length >= 2) {
      createBlendNode('node_blend_main', 'Blend Tree (Микшер)', 180, 50, 0.0);
      motionGraph.connect('clip_0', 'pose', 'node_blend_main', 'pose_a');
      motionGraph.connect('clip_1', 'pose', 'node_blend_main', 'pose_b');
      motionGraph.connect('node_blend_main', 'pose', 'node_output_character', 'pose');
    } else if (clips.length === 1) {
      motionGraph.connect('clip_0', 'pose', 'node_output_character', 'pose');
    }

    motionGraph.updateWires();
    motionGraph.evaluate();
  }

  function evaluateMotionGraph(graphData) {
    if (!mixer || !animations.length) return;

    const statusBar = $('motion-graph-status-text');
    const outputStatus = $('node-output-status');

    const outputNode = graphData.nodes.find(n => n.type === 'output');
    if (!outputNode) {
      if (statusBar) statusBar.textContent = 'Нода выхода Персонаж не найдена';
      return;
    }

    const wireToOutput = graphData.wires.find(w => w.toNode === outputNode.id && w.toSocket === 'pose');

    // Reset node active highlight
    graphData.nodes.forEach(n => {
      motionGraph.setNodeActive(n.id, false);
    });

    if (!wireToOutput) {
      clipActions.forEach(action => {
        action.setEffectiveWeight(0);
      });
      if (outputStatus) outputStatus.innerHTML = '<span style="color: #ef4444;">⏸ Нет соединения</span>';
      if (statusBar) statusBar.textContent = 'Соедините клип или блендер с входом Персонаж';
      return;
    }

    motionGraph.setNodeActive(outputNode.id, true);

    function resolvePoseNode(nodeId, visited = new Set()) {
      if (!nodeId || visited.has(nodeId)) {
        console.warn('Cycle or duplicate detected in motion graph at node', nodeId);
        return null;
      }
      visited.add(nodeId);

      const node = graphData.nodes.find(n => n.id === nodeId);
      if (!node) return null;

      if (node.type === 'clip') {
        motionGraph.setNodeActive(node.id, true);
        return {
          type: 'clip',
          clipName: node.data.clipName || node.title,
          speed: node.data.speed !== undefined ? node.data.speed : 1.0
        };
      }

      if (node.type === 'blend') {
        motionGraph.setNodeActive(node.id, true);
        const weightB = node.data.weight !== undefined ? node.data.weight : 0.0;
        const weightA = 1.0 - weightB;

        const wireA = graphData.wires.find(w => w.toNode === node.id && w.toSocket === 'pose_a');
        const wireB = graphData.wires.find(w => w.toNode === node.id && w.toSocket === 'pose_b');

        const sourceA = wireA ? resolvePoseNode(wireA.fromNode, new Set(visited)) : null;
        const sourceB = wireB ? resolvePoseNode(wireB.fromNode, new Set(visited)) : null;

        return {
          type: 'blend',
          weightA,
          weightB,
          sourceA,
          sourceB
        };
      }

      if (node.type === 'transition') {
        motionGraph.setNodeActive(node.id, true);
        const duration = node.data.duration || 0.4;
        // BB-24: True temporal interpolation across duration
        const progress = node.data.progress !== undefined ?
          Math.max(0.0, Math.min(1.0, node.data.progress)) :
          (node.data.targetState === 'target' ? 1.0 : 0.0);

        const weightTarget = progress;
        const weightSource = 1.0 - progress;

        const wireFrom = graphData.wires.find(w => w.toNode === node.id && w.toSocket === 'pose_from');
        const wireTo = graphData.wires.find(w => w.toNode === node.id && w.toSocket === 'pose_to');

        const sourceFrom = wireFrom ? resolvePoseNode(wireFrom.fromNode, new Set(visited)) : null;
        const sourceTo = wireTo ? resolvePoseNode(wireTo.fromNode, new Set(visited)) : null;

        return {
          type: 'transition',
          duration,
          progress,
          weightSource,
          weightTarget,
          sourceFrom,
          sourceTo
        };
      }

      return null;
    }

    const finalWeights = new Map();

    function accumulateWeights(poseResult, currentMultiplier) {
      if (!poseResult) return;

      if (poseResult.type === 'clip') {
        const existing = finalWeights.get(poseResult.clipName) || { weight: 0, speed: poseResult.speed };
        existing.weight += currentMultiplier;
        existing.speed = poseResult.speed;
        finalWeights.set(poseResult.clipName, existing);
      } else if (poseResult.type === 'blend') {
        if (poseResult.sourceA) accumulateWeights(poseResult.sourceA, currentMultiplier * poseResult.weightA);
        if (poseResult.sourceB) accumulateWeights(poseResult.sourceB, currentMultiplier * poseResult.weightB);
      } else if (poseResult.type === 'transition') {
        // BB-24: Blend both source and target according to transition progress
        if (poseResult.sourceFrom && poseResult.weightSource > 0.001) {
          accumulateWeights(poseResult.sourceFrom, currentMultiplier * poseResult.weightSource);
        }
        if (poseResult.sourceTo && poseResult.weightTarget > 0.001) {
          accumulateWeights(poseResult.sourceTo, currentMultiplier * poseResult.weightTarget);
        }
      }
    }

    const rootPose = resolvePoseNode(wireToOutput.fromNode);
    accumulateWeights(rootPose, 1.0);

    const activeDescriptions = [];
    clipActions.forEach((action, clipName) => {
      const config = finalWeights.get(clipName);
      if (config && config.weight > 0.005) {
        if (!action.isRunning()) {
          action.play();
        }
        action.setEffectiveWeight(config.weight);
        action.setEffectiveTimeScale(config.speed || 1.0);
        activeDescriptions.push(`${clipName}: ${Math.round(config.weight * 100)}% (${(config.speed || 1).toFixed(1)}x)`);
      } else {
        action.setEffectiveWeight(0);
      }
    });

    if (activeDescriptions.length > 0) {
      const descText = activeDescriptions.join(', ');
      if (outputStatus) outputStatus.innerHTML = `<span style="color: #10b981;">▶ ${descText}</span>`;
      if (statusBar) statusBar.textContent = `Воспроизведение: ${descText}`;
    } else {
      if (outputStatus) outputStatus.innerHTML = '<span style="color: #eab308;">Входные клипы не подключены</span>';
      if (statusBar) statusBar.textContent = 'Подключите источник клипа к входу';
    }
  }

  function setShadingMode(mode) {
    shadingMode = mode;
    applyShadingMode();
  }

  function applyShadingMode() {
    if (!currentModel) return;

    const useClayLights = shadingMode === 'clay';
    lightsClay.visible = useClayLights;
    lightsPbr.visible = !useClayLights;

    currentModel.traverse((node) => {
      if (!node.isMesh) return;

      const orig = originalMaterials.get(node);
      if (!orig) return;

      node.material = shadingMode === 'pbr' ? orig : shadingMaterial(shadingMode);
    });
  }

  function toggleWireOverlay(show) {
    showWireOverlay = show;
    wireOverlays.forEach(line => {
      line.visible = show;
    });
  }

  function toggleSkeleton(show) {
    showSkeleton = show;
    if (skeletonHelper) {
      skeletonHelper.visible = show;
    }
  }

  function captureSnapshot() {
    if (!renderer) return;

    // Force high quality render
    renderer.render(scene, camera);
    const dataUrl = renderer.domElement.toDataURL('image/png');

    const link = document.createElement('a');
    link.download = `buildbible_3d_snapshot_${Date.now()}.png`;
    link.href = dataUrl;
    link.click();
  }

  function updateStatsDisplay(text) {
    const statsBox = $('inspector-stats-box');
    if (statsBox) statsBox.textContent = text;
  }

  function onResize() {
    const container = $('inspector-canvas-container');
    if (!container || !renderer || !camera) return;

    const width = container.clientWidth;
    const height = container.clientHeight;
    if (width === 0 || height === 0) return;

    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height);
  }

  function animate() {
    requestAnimationFrame(animate);

    const delta = clock.getDelta();
    if (mixer && isPlayingAnim) {
      mixer.update(delta);
    }

    if (controls) {
      controls.update();
    }

    if (renderer && scene && camera) {
      const container = $('inspector-canvas-container');
      const w = container ? container.clientWidth : 800;
      const h = container ? container.clientHeight : 600;

      if (isQuadView && camFront && camSide && camTop && w > 20 && h > 20) {
        const halfW = Math.floor(w / 2);
        const halfH = Math.floor(h / 2);
        const subAspect = halfW / (halfH || 1);

        camTop.aspect = subAspect;
        camTop.updateProjectionMatrix();

        camFront.aspect = subAspect;
        camFront.updateProjectionMatrix();

        camSide.aspect = subAspect;
        camSide.updateProjectionMatrix();

        camera.aspect = subAspect;
        camera.updateProjectionMatrix();

        renderer.setScissorTest(true);

        // Top-Left: Top view
        renderer.setViewport(0, halfH, halfW, halfH);
        renderer.setScissor(0, halfH, halfW, halfH);
        renderer.render(scene, camTop);

        // Top-Right: Perspective free camera
        renderer.setViewport(halfW, halfH, halfW, halfH);
        renderer.setScissor(halfW, halfH, halfW, halfH);
        renderer.render(scene, camera);

        // Bottom-Left: Front view
        renderer.setViewport(0, 0, halfW, halfH);
        renderer.setScissor(0, 0, halfW, halfH);
        renderer.render(scene, camFront);

        // Bottom-Right: Side view
        renderer.setViewport(halfW, 0, halfW, halfH);
        renderer.setScissor(halfW, 0, halfW, halfH);
        renderer.render(scene, camSide);
      } else {
        renderer.setScissorTest(false);
        renderer.setViewport(0, 0, w, h);
        renderer.render(scene, camera);
      }
    }
  }

  document.addEventListener('DOMContentLoaded', init);
})();
