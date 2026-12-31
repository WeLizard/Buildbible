// Exposes NodeGraphEngine to studio.js. Kept as a file, not an inline script,
// so the Content-Security-Policy can forbid inline scripts.
import { NodeGraphEngine } from '/static/nodegraph.js';
window.NodeGraphEngine = NodeGraphEngine;
