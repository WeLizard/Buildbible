declare module 'bb-viewer' {
  import type {Object3D, Texture, WebGLRenderer} from 'three';
  export function loadModel(url: string, extension: string, resource: (path: string) => string):
    Promise<{root: Object3D; ready?: Promise<void>}>;
  export function disposeHierarchy(node: Object3D): void;
  export function roomEnvironment(renderer: WebGLRenderer): Texture;
  export { OrbitControls } from 'three/addons/controls/OrbitControls.js';
}
