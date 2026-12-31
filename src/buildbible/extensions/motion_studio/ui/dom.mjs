// Small helpers every part of the workshop's page uses.

// Standalone Node tests use the same file as Studio's static route.
await import(import.meta.url.startsWith('file:') ? '../../../web/kit/controls.js' : '/static/kit/controls.js');
export const { el, setChildren } = globalThis.BBControls;

const notify = globalThis.BBControls.toastFor(4500);
export const toast = (text, kind = 'info') => notify(text, kind === 'bad');

export async function apiJson(url, options = {}) {
  const res = await fetch(url, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } });
  const body = await res.json().catch(() => ({}));
  if (res.ok) return body;
  const first = Array.isArray(body.detail) ? body.detail[0] : null, field = Array.isArray(first?.loc) ? first.loc.filter(p => p !== 'body').join('.') : '';
  const said = typeof body.detail === 'string' ? body.detail : first ? [field, first.msg].filter(Boolean).join(': ') : '';
  throw Object.assign(new Error(said || res.statusText || `Ошибка HTTP ${res.status}`), { status: res.status, body });
}

const LATIN = {
  а: 'a', б: 'b', в: 'v', г: 'g', д: 'd', е: 'e', ё: 'yo', ж: 'zh', з: 'z', и: 'i', й: 'y', к: 'k', л: 'l', м: 'm', н: 'n', о: 'o', п: 'p',
  р: 'r', с: 's', т: 't', у: 'u', ф: 'f', х: 'kh', ц: 'ts', ч: 'ch', ш: 'sh', щ: 'shch', ъ: '', ы: 'y', ь: '', э: 'e', ю: 'yu', я: 'ya',
};

/** A name of a file or of an asset out of any words: Latin letters, digits, dots and dashes. */
export function stem(raw, fallback = 'asset') {
  const base = String(raw || '').split('/').pop().replace(/\.[^.]+$/, '').toLowerCase();
  return [...base].map(ch => LATIN[ch] ?? ch).join('').replace(/[^a-z0-9_.-]+/g, '-').replace(/^[._-]+|[._-]+$/g, '').slice(0, 62) || fallback;
}

export const fileName = path => String(path || '').split('/').pop();

export function toBase64(bytes) {
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

/** The name of a content; '' where the browser does not count it (a page opened without protection). */
export async function sha256Hex(buffer) {
  if (!globalThis.crypto?.subtle) return '';
  return [...new Uint8Array(await crypto.subtle.digest('SHA-256', buffer))].map(b => b.toString(16).padStart(2, '0')).join('');
}

/** A panel drawn anew under a person's hands keeps the field he types in, its caret and how far it was scrolled. */
export function keepFocus(panel, draw) {
  const was = document.activeElement, key = panel.contains(was) ? was.dataset?.focus : '', top = panel.scrollTop;
  const caret = key && was.selectionStart !== undefined ? [was.selectionStart, was.selectionEnd] : null;
  draw();
  panel.scrollTop = top;
  const next = key && [...panel.querySelectorAll('[data-focus]')].find(n => n.dataset.focus === key);
  if (next) { next.focus({ preventScroll: true }); if (caret && next.setSelectionRange) try { next.setSelectionRange(...caret); } catch (e) { /* a field without a caret */ } }
}
