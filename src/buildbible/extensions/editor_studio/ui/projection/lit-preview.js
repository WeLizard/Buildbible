import * as THREE from '/static/vendor/three/three.module.js';
import { GLTFLoader } from '/static/vendor/three/loaders/GLTFLoader.js';

// One lighting rig for every lit check in the Studio: browser dialog, CLI and MCP frames.
export const LIGHTS = {key:[3,5,4], reverse:[-4,2,-5]};

export function disposeModel(model) {
  const textures = new Set();
  const materials = new Set();
  const geometry = new Set();
  model.traverse(object => {
    if (!object.isMesh) return;
    geometry.add(object.geometry);
    for (const material of Array.isArray(object.material) ? object.material : [object.material]) {
      materials.add(material);
      for (const value of Object.values(material)) if (value?.isTexture) textures.add(value);
    }
  });
  for (const item of [...textures, ...materials, ...geometry]) item.dispose();
}

export function createRig(model) {
  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0x54515c, 1.4));
  const light = new THREE.DirectionalLight(0xffffff, 2.4);
  scene.add(light);
  const bounds = new THREE.Box3().setFromObject(model);
  const center = bounds.getCenter(new THREE.Vector3());
  const span = Math.max(.001, bounds.getSize(new THREE.Vector3()).length() * .62);
  return {
    scene, center, span,
    aim(lighting) {
      if (!LIGHTS[lighting]) throw Error('Unknown light: ' + lighting);
      light.position.copy(center).addScaledVector(new THREE.Vector3(...LIGHTS[lighting]).normalize(), span * 4);
      light.target.position.copy(center);
      light.target.updateMatrixWorld();
    },
  };
}

/** Render a GLB with all of its PBR maps through any Studio camera. */
export async function createLitPreview(bytes, size) {
  const { scene: model } = await new GLTFLoader().parseAsync(bytes, '');
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({antialias:true, preserveDrawingBuffer:true});
  } catch (error) {
    disposeModel(model);
    throw error;
  }
  renderer.setPixelRatio(1);
  renderer.setSize(size, size, false);
  renderer.setClearColor(0x232327);
  const rig = createRig(model);
  rig.scene.add(model);
  return {
    async frame(camera, lighting) {
      rig.aim(lighting);
      renderer.render(rig.scene, camera);
      const blob = await new Promise(resolve => renderer.domElement.toBlob(resolve, 'image/png'));
      if (!blob) throw Error('The lit frame could not be encoded.');
      return blob;
    },
    dispose() {
      disposeModel(model);
      renderer.dispose();
      renderer.forceContextLoss();
    },
  };
}

/** Put two registered frames side by side and count the pixels that differ visibly. */
export async function compareFrames(before, after) {
  const images = await Promise.all([before, after].map(blob => createImageBitmap(blob)));
  const [{width, height}] = images;
  const canvas = document.createElement('canvas');
  canvas.width = width * 2;
  canvas.height = height;
  const context = canvas.getContext('2d', {willReadFrequently:true});
  images.forEach((image, i) => { context.drawImage(image, i * width, 0); image.close(); });
  const left = context.getImageData(0, 0, width, height).data;
  const right = context.getImageData(width, 0, width, height).data;
  let changedPixels = 0;
  for (let i = 0; i < left.length; i += 4)
    if (Math.abs(left[i] - right[i]) > 2 || Math.abs(left[i+1] - right[i+1]) > 2 || Math.abs(left[i+2] - right[i+2]) > 2)
      changedPixels++;
  context.font = Math.round(height / 36) + 'px sans-serif';
  context.fillStyle = '#e9e9eb';
  context.fillText('before', height / 50, height / 25);
  context.fillText('after', width + height / 50, height / 25);
  const image = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
  return {image, changedPixels};
}
