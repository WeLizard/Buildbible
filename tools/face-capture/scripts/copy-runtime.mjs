// Before the build: the runtime files the page loads at run time, taken from the installed packages and
// the face model, are put into public/ (git keeps none of them; see .gitignore). Vite copies public/
// into the tool's ui/ folder; BuildBible serves them from there, so the page makes no external requests.
import { cpSync, existsSync, mkdirSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { headToPng } from './head-png.mjs';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const copyDir = (from, to, keep) => {
  mkdirSync(to, { recursive: true });
  for (const name of readdirSync(from)) if (keep(name)) cpSync(join(from, name), join(to, name));
};
copyDir(join(root, 'node_modules/@mediapipe/tasks-vision/wasm'), join(root, 'public/wasm'), (n) => /\.(js|wasm)$/.test(n));
// the library itself, whole: the bench of «Анимация персонажа» reads the face of its camera with it (ui/bench/facelive.mjs)
cpSync(join(root, 'node_modules/@mediapipe/tasks-vision/vision_bundle.mjs'), join(root, 'public/wasm/vision_bundle.mjs'));
copyDir(join(root, 'node_modules/@litertjs/core/wasm'), join(root, 'public/litert-wasm'), (n) => /\.(js|mjs|wasm)$/.test(n));
const model = join(root, 'public/models/face_landmarker.task');
if (!existsSync(model)) {
  console.error('Нет public/models/face_landmarker.task — положите файл модели MediaPipe Face Landmarker туда ' +
    '(он же указывается для «Лица из видео»: buildbible runtime set face model=...)');
  process.exit(1);
}
// The 3D head is optional (the page shows a message without it); its KTX2 texture becomes PNG.
const head = join(root, 'public/models/facecap.glb');
if (existsSync(head) && (await headToPng(head))) console.log('facecap.glb: текстура KTX2 → PNG');
