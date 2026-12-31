// Упаковка идёт в отдельном потоке: окно программы в это время не замирает.
import { packIslands } from './uv-pack.js';
self.onmessage = ({ data }) => { try { self.postMessage({ done: packIslands(data.islands, data.options) }); } catch (e) { self.postMessage({ error: e.message }); } };
