import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

// BuildBible serves the built page as the UI of the tool «face-capture» (extensions/face_capture).
export default defineConfig({
  base: '/api/workbench/ui/face-capture/',
  plugins: [react(), tailwindcss()],
  build: {
    outDir: '../../src/buildbible/extensions/face_capture/ui',
    emptyOutDir: true,
    copyPublicDir: true,
    chunkSizeWarningLimit: 2000,
    rollupOptions: {output: {manualChunks: {vision: ['@mediapipe/tasks-vision'], react: ['react', 'react-dom'],
      motion: ['motion/react'], three: ['three'], litert: ['@litertjs/core']}}},
  },
});
