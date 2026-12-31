// Intercept and correctly route Emscripten WASM stderr logs (e.g. TensorFlow Lite INFO)
const originalConsoleError = console.error;
console.error = (...args: unknown[]) => {
  const firstArg = typeof args[0] === 'string' ? args[0] : '';
  // Route harmless informational messages from TFLite / Emscripten WASM to console.info
  if (
    firstArg.startsWith('INFO:') ||
    firstArg.includes('Created TensorFlow Lite') ||
    firstArg.includes('XNNPACK delegate') ||
    firstArg.includes('Logging before InitGoogleLogging')
  ) {
    console.info(...args);
    return;
  }
  // Route Vite dev server connection/HMR messages to console.debug
  if (firstArg.startsWith('[vite]')) {
    console.debug(...args);
    return;
  }
  // Ignore harmless play() interruption AbortError during camera lifecycle switches
  if (
    firstArg.includes('The play() request was interrupted by a new load request') ||
    (args[0] instanceof DOMException && args[0].name === 'AbortError') ||
    (args[1] instanceof DOMException && args[1].name === 'AbortError')
  ) {
    console.debug(...args);
    return;
  }
  originalConsoleError.apply(console, args);
};

import {StrictMode} from 'react';
import {createRoot} from 'react-dom/client';
import App from './App.tsx';
import './index.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
