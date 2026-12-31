import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  base: './', publicDir: false,
  plugins: [react(), tailwindcss()],
  build: {
    outDir: '../../src/buildbible/extensions/texture_workbench/ui/forge',
    emptyOutDir: true,
    rollupOptions: {
      external: ['three', 'bb-viewer'],
      output: {
        paths: {three: '/static/vendor/three/three.module.js', 'bb-viewer': '/static/viewer3d.js'},
      },
    },
  },
});
