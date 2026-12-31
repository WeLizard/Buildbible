"""A real Studio for a browser check: on its own free port, with its own state, and the owner's page opened in it."""
from __future__ import annotations

import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import uvicorn
from playwright.sync_api import Page

from buildbible.server.app import create_app

SIZES = [(1600, 950), (1440, 900), (1000, 850), (820, 900), (600, 900), (400, 850)]  # windows the owner keeps the Studio in


# The frame around what is chosen is drawn outside of it: a box that scrolls and has no room at its side cuts it off.
_CUT_FRAMES = """() => {
  const cut = [], was = document.activeElement, calm = new CSSStyleSheet();
  const stood = [...document.querySelectorAll('*')].filter(n => n.scrollHeight > n.clientHeight || n.scrollWidth > n.clientWidth).map(n => [n, n.scrollLeft, n.scrollTop]);
  calm.replaceSync('* { transition: none !important; scroll-behavior: auto !important; }');   // measured at rest, not on its way
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, calm];
  for (const n of document.querySelectorAll('button, input:not([type=hidden]), select, textarea, a[href], summary, [tabindex="0"]')) {
    if (n.disabled || !n.checkVisibility({ visibilityProperty: true, opacityProperty: true })) continue;
    n.focus({ focusVisible: true });
    if (document.activeElement !== n) continue;
    const look = getComputedStyle(n), glow = /0px 0px 0px (\\d+(?:\\.\\d+)?)px/.exec(look.boxShadow);
    const line = look.outlineStyle === 'none' ? 0 : Math.max(parseFloat(look.outlineWidth), look.outlineStyle === 'auto' ? 2 : 0) + parseFloat(look.outlineOffset);
    const ring = Math.max(line, glow && glow[1] < 20 && !look.boxShadow.includes('inset') ? parseFloat(glow[1]) : 0);   // a shadow of thousands is the dark around a cut-out
    if (ring <= 0) continue;
    const at = n.getBoundingClientRect();
    for (let box = n.parentElement; box && box !== document.body; box = box.parentElement) {
      const style = getComputedStyle(box), whole = box.getBoundingClientRect();
      const left = whole.left + box.clientLeft, top = whole.top + box.clientTop, right = left + box.clientWidth, bottom = top + box.clientHeight;
      const short = {   // a side counts only where nothing more can be scrolled to
        left: style.overflowX !== 'visible' && box.scrollLeft < 1 && at.left >= left - 1 ? left - (at.left - ring) : 0,
        right: style.overflowX !== 'visible' && box.scrollLeft + box.clientWidth > box.scrollWidth - 1 && at.right <= right + 1 ? at.right + ring - right : 0,
        top: style.overflowY !== 'visible' && box.scrollTop < 1 && at.top >= top - 1 ? top - (at.top - ring) : 0,
        bottom: style.overflowY !== 'visible' && box.scrollTop + box.clientHeight > box.scrollHeight - 1 && at.bottom <= bottom + 1 ? at.bottom + ring - bottom : 0,
      };
      const sides = Object.entries(short).filter(([, by]) => by > .9).map(([side, by]) => `${side} ${by.toFixed(1)}`);
      if (sides.length) { cut.push(`${n.tagName.toLowerCase()}.${n.className} «${(n.getAttribute('aria-label') || n.textContent || n.placeholder || '').trim().slice(0, 30)}» in ${box.tagName.toLowerCase()}${box.id && '#' + box.id}.${box.className}: ${sides.join(', ')}`); break; }
    }
  }
  document.adoptedStyleSheets = document.adoptedStyleSheets.filter(sheet => sheet !== calm);
  if (was && was !== document.body) was.focus({ preventScroll: true }); else document.activeElement?.blur();
  for (const [n, left, top] of stood) n.scrollTo({ left, top, behavior: 'instant' });   // everything is left as it was found
  return cut;
}"""


def cut_frames(place) -> list:
    """Controls of a page (or of a frame) whose frame of the chosen one does not fit into a box around them, and by how many pixels."""
    return place.evaluate(_CUT_FRAMES)


# A control that is wider than the panel it lies in goes over the panel's own line.
_STUCK_OUT = """() => {
  const out = [], seen = style => ['Left', 'Right', 'Top', 'Bottom'].some(s => parseFloat(style[`border${s}Width`]) > 0 && !/, 0\\)$|transparent/.test(style[`border${s}Color`])) || !/, 0\\)$|transparent/.test(style.backgroundColor);
  for (const n of document.querySelectorAll('button, input:not([type=hidden]), select, textarea, a[href], summary, img, video, canvas')) {
    if (!n.checkVisibility({ visibilityProperty: true, opacityProperty: true })) continue;
    const at = n.getBoundingClientRect();
    if (at.width < 2 || at.height < 2) continue;
    const own = getComputedStyle(n);
    if (n.matches('button, a, summary') && own.display !== 'inline' && own.overflowX === 'visible') {
      const all = document.createRange(); all.selectNodeContents(n);   // what is seen in it: the room for a finger around a small sign is not
      const has = all.getBoundingClientRect(), by = Math.max(at.left - has.left, has.right - at.right);
      if (has.width && by > 1.5) out.push(`${n.tagName.toLowerCase()}.${n.className} «${n.textContent.trim().slice(0, 30)}»: what is in it goes out by ${by.toFixed(1)}`);
    }
    for (let inner = n, box; (box = inner.parentElement) && box !== document.body && !['absolute', 'fixed'].includes(getComputedStyle(inner).position); inner = box) {
      const style = getComputedStyle(box), whole = box.getBoundingClientRect();
      if (style.overflowX !== 'visible') break;   // from here on it is cut off or scrolled to, not lying over
      if (style.display === 'inline' || style.display === 'contents' || !seen(style)) continue;
      const by = { left: whole.left - at.left, right: at.right - whole.right, top: whole.top - at.top, bottom: at.bottom - whole.bottom };
      const sides = Object.entries(by).filter(([, px]) => px > 1.5).map(([side, px]) => `${side} ${px.toFixed(1)}`);
      if (sides.length) { out.push(`${n.tagName.toLowerCase()}.${n.className} «${(n.getAttribute('aria-label') || n.textContent || n.alt || '').trim().slice(0, 30)}» out of ${box.tagName.toLowerCase()}${box.id && '#' + box.id}.${box.className}: ${sides.join(', ')}`); break; }
    }
  }
  return out;
}"""


def stuck_out(place) -> list:
    """Controls and pictures of a page (or of a frame) that lie over the edge of the panel they are in, and by how many pixels."""
    return place.evaluate(_STUCK_OUT)


def edge_flaws(place) -> list:
    """What an edge spoils: a frame of the chosen control that is cut off, a button that lies over the line of its panel. A page is
    looked at with every page that is open inside of it."""
    places = [f for f in place.frames if f.parent_frame is None or f.frame_element().is_visible()] if isinstance(place, Page) else [place]
    return [flaw for one in places for flaw in cut_frames(one) + stuck_out(one)]


@contextmanager
def running(folder: Path):
    """The Studio with its state in ``folder``: (application, address)."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    app = create_app(folder / "buildbible.db")  # tools look for the list of projects by this name
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(.05)
    try:
        yield app, f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@contextmanager
def owner_page(browser, studio, product: Path, companion: Path, files: dict):
    """The owner's page with one project of these files connected: (page, id of the project). An error of a script fails the check."""
    app, base = studio
    for rel, data in files.items():
        (product / rel).parent.mkdir(parents=True, exist_ok=True)
        (product / rel).write_bytes(data)
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(f"{e}\n{e.stack or ''}"))
    page.goto(base + "/auth/bootstrap?code=" + app.state.session_mgr.issue_bootstrap_code())
    made = context.request.post(base + "/api/connected", data={"product": str(product), "companion": str(companion)}, headers={"Origin": base})
    assert made.ok, made.text()
    page.reload()
    yield page, made.json()["project_id"]
    context.close()
    assert not errors, "\n".join(errors)
