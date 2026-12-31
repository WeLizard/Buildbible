// Плавающее окно поверх программы: таскается за заголовок и никогда не уходит за край,
// в том числе когда само окно браузера стало уже. win — position:fixed, head — его заголовок.
export function floatingWindow(win, head) {
  const place = (left, top) => {
    win.style.left = Math.max(0, Math.min(window.innerWidth - win.offsetWidth, left)) + 'px';
    win.style.top = Math.max(0, Math.min(window.innerHeight - win.offsetHeight, top)) + 'px';
  };
  const keepInside = () => { if (win.offsetWidth) { const r = win.getBoundingClientRect(); place(r.left, r.top); } };
  head.addEventListener('pointerdown', (e) => {
    if (e.target.closest('button')) return;
    const r = win.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top, stop = new AbortController();
    head.setPointerCapture(e.pointerId);
    head.addEventListener('pointermove', (ev) => place(ev.clientX - dx, ev.clientY - dy), stop);
    for (const end of ['pointerup', 'pointercancel']) head.addEventListener(end, () => stop.abort(), stop);
    e.preventDefault();
  });
  window.addEventListener('resize', keepInside);
  new ResizeObserver(keepInside).observe(win);      // окно открылось или выросло от содержимого
  return { place, keepInside };
}
