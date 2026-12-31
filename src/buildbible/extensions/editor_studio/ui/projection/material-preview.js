import * as THREE from '/static/vendor/three/three.module.js';
import { GLTFLoader } from '/static/vendor/three/loaders/GLTFLoader.js';
import { createRig, disposeModel } from './lit-preview.js';

const VIEWS = {front:[0,.2,1], side:[1,.2,0], back:[0,.2,-1]};

export async function createMaterialPreview(canvas, original, draftUrl) {
  const loader = new GLTFLoader();
  const assets = await Promise.allSettled([loader.parseAsync(original, ''), loader.loadAsync(draftUrl)]);
  if (assets.some(item => item.status === 'rejected')) {
    for (const item of assets) if (item.status === 'fulfilled') disposeModel(item.value.scene);
    throw assets.find(item => item.status === 'rejected').reason;
  }
  const models = assets.map(item => item.value.scene);
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({antialias:true});
  } catch (error) {
    models.forEach(disposeModel);
    throw error;
  }
  const width = canvas.width / 2, height = canvas.height;
  renderer.setSize(width, height);
  renderer.setClearColor(0x232327);
  const {scene, center, span, aim} = createRig(models[0]);
  const heightSpan = span * height / width;
  const camera = new THREE.OrthographicCamera(-span, span, heightSpan, -heightSpan, span * .01, span * 12);
  const context = canvas.getContext('2d');
  return {
    show(view, lighting) {
      aim(lighting);
      camera.position.copy(center).addScaledVector(new THREE.Vector3(...VIEWS[view]).normalize(), span * 4);
      camera.lookAt(center);
      models.forEach((model, i) => {
        scene.add(model);
        renderer.render(scene, camera);
        scene.remove(model);
        context.drawImage(renderer.domElement, i * width, 0);
        context.font = '16px sans-serif';
        context.fillStyle = '#e9e9eb';
        context.fillText(i ? 'Черновик' : 'Исходник', i * width + 15, 25);
      });
    },
    dispose() {
      models.forEach(disposeModel);
      renderer.dispose();
      renderer.forceContextLoss();
    },
  };
}
