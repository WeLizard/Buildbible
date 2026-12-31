import {createRoot} from 'react-dom/client';
import App from './App.tsx';
import './index.css';

if (window.parent !== window) document.documentElement.classList.add('is-inside');
createRoot(document.getElementById('root')!).render(<App />);
