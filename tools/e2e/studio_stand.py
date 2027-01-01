"""A real Studio for a browser check: on its own free port, with its own state, and the owner's page opened in it."""
from __future__ import annotations

import re
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import uvicorn
from playwright.sync_api import Page

from buildbible.server.app import create_app

SIZES = [(1600, 950), (1440, 900), (1000, 850), (820, 900), (600, 900), (400, 850)]  # windows the owner keeps the Studio in


# A point of what is in the picture stands where that is: the edge of the picture may be right there, and a near view leaves it outside.
_IN_PICTURE = """const inPicture = (n, look) => look.position === 'absolute' && n.style.transform.startsWith('translate') && getComputedStyle(n.parentElement).pointerEvents === 'none';"""

# The frame around what is chosen is drawn outside of it: a box that scrolls and has no room at its side cuts it off.
_CUT_FRAMES = """() => { """ + _IN_PICTURE + """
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
    if (inPicture(n, look)) continue;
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
  // What is seen in a control, from its left to its right: the signs in it and its words, but not the part of a word that a box in it has cut off with «…».
  const reach = n => {
    const ends = [Infinity, -Infinity], line = document.createRange();
    const add = (at, low, high) => { const left = Math.max(at.left, low), right = Math.min(at.right, high); if (right > left) { ends[0] = Math.min(ends[0], left); ends[1] = Math.max(ends[1], right); } };
    const walk = (node, low, high) => {
      for (const child of node.childNodes) {
        if (child.nodeType === Node.TEXT_NODE) { line.selectNodeContents(child); for (const at of line.getClientRects()) add(at, low, high); continue; }
        if (child.nodeType !== Node.ELEMENT_NODE) continue;
        const at = child.getBoundingClientRect(), style = getComputedStyle(child);
        if (node === n) add(at, low, high);
        if (style.overflowX === 'visible' || style.display === 'inline') walk(child, low, high);
        else walk(child, Math.max(low, at.left), Math.min(high, at.right));
      }
    };
    walk(n, -Infinity, Infinity);
    return ends;
  };
  for (const n of document.querySelectorAll('button, input:not([type=hidden]), select, textarea, a[href], summary, img, video, canvas')) {
    if (!n.checkVisibility({ visibilityProperty: true, opacityProperty: true })) continue;
    const at = n.getBoundingClientRect();
    if (at.width < 2 || at.height < 2) continue;
    const own = getComputedStyle(n);
    if (n.matches('button, a, summary') && own.display !== 'inline' && own.overflowX === 'visible') {
      const [left, right] = reach(n), by = Math.max(at.left - left, right - at.right);   // the room for a finger around a small sign is not seen
      if (by > 1.5) out.push(`${n.tagName.toLowerCase()}.${n.className} «${n.textContent.trim().slice(0, 30)}»: what is in it goes out by ${by.toFixed(1)}`);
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


# Words and controls that a box around them has cut off, at any side. A name shortened with «…» is whole for him when it is told in full on hover.
_CUT_OFF = """() => { """ + _IN_PICTURE + """
  const out = [], hides = flow => flow === 'hidden' || flow === 'clip', scrolls = flow => flow === 'auto' || flow === 'scroll';
  const name = n => `${n.tagName.toLowerCase()}${n.id && '#' + n.id}.${String(n.className.baseVal ?? n.className).trim()} «${(n.getAttribute('aria-label') || n.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 30)}»`;
  const root = document.documentElement, page = document.body, rolls = !hides(getComputedStyle(root).overflowY) && !(getComputedStyle(root).overflowY === 'visible' && hides(getComputedStyle(page).overflowY));
  const ACROSS = { from: 'left', to: 'right', flow: 'overflowX', line: 'clientLeft', gone: 'scrollLeft', room: 'clientWidth', all: 'scrollWidth', said: ['left of', 'right of'] };
  const DOWN = { from: 'top', to: 'bottom', flow: 'overflowY', line: 'clientTop', gone: 'scrollTop', room: 'clientHeight', all: 'scrollHeight', said: ['above', 'below'] };
  for (const n of document.querySelectorAll('body *')) {
    if (n.closest('svg, option, template') || !n.checkVisibility({ visibilityProperty: true, opacityProperty: true })) continue;
    const at = n.getBoundingClientRect(), style = getComputedStyle(n);
    if (at.width < 2 || at.height < 2) continue;
    if (hides(style.overflowX) && n.scrollWidth > n.clientWidth + 1 && style.webkitLineClamp === 'none' && !n.matches('input, textarea, select') && !(style.textOverflow === 'ellipsis' && n.closest('[title]'))
      && [...n.childNodes].some(c => c.nodeType === Node.TEXT_NODE && c.data.trim())) out.push(`${name(n)}: ${n.clientWidth} of ${n.scrollWidth} are seen`);
    if (!n.matches('button, input:not([type=hidden]), select, textarea, a[href], summary') || inPicture(n, style)) continue;
    // Where its beginning may stand: at one place, and in a box that scrolls anywhere between the two ends of the way. Every box around it is
    // to show it at one of those places at least: a list that scrolls is of no use where the list itself is cut off.
    const ways = [ACROSS, DOWN].map(side => ({ side, low: at[side.from], high: at[side.from], size: at[side.to] - at[side.from] }));
    const lost = (way, from, to, where) => {
      const before = from - way.high, after = Math.max(way.low + way.size - to, way.size - (to - from));
      if (Math.max(before, after) > 1.5) { out.push(`${name(n)} is hidden by ${Math.max(before, after).toFixed(0)} ${way.side.said[before > after ? 0 : 1]} ${where()}`); return true; }
      way.low = Math.max(way.low, from); way.high = Math.max(way.low, Math.min(way.high, to - way.size));
      return false;
    };
    let inner = n, held = null;
    while (ways.length) {
      held = getComputedStyle(inner).position;
      const box = held === 'fixed' ? null : held === 'absolute' ? inner.offsetParent : inner.parentElement;   // a box that does not hold it does not cut it either
      if (!box || box === page || box === root) break;
      if (box.matches('.node-canvas-container')) { ways.length = 0; break; }   // he moves the sheet it lies on
      const around = getComputedStyle(box), whole = box.getBoundingClientRect();
      for (const way of [...ways]) {
        const { side } = way;
        let from = whole[side.from], to = whole[side.to];
        if (around[side.flow] === 'visible') continue;
        if (scrolls(around[side.flow])) {
          from += box[side.line]; to = from + box[side.room];
          way.low -= box[side.all] - box[side.room] - box[side.gone]; way.high += box[side.gone];
          way.size = Math.min(way.size, Math.max(box[side.room], 40));   // what is larger than the box is read in parts, but not through a slit
        }
        if (lost(way, from, to, () => name(box))) ways.splice(ways.indexOf(way), 1);
      }
      inner = box;
    }
    for (const way of ways) {
      if (way.side === DOWN && rolls && held !== 'fixed') { way.low -= root.scrollHeight - innerHeight - scrollY; way.high += scrollY; way.size = Math.min(way.size, innerHeight); }
      lost(way, 0, way.side === DOWN ? innerHeight : innerWidth, () => 'the window');
    }
  }
  if (root.scrollWidth > innerWidth + 1) out.push(`the page is wider than the window: ${root.scrollWidth} of ${innerWidth}`);
  return out;
}"""


def cut_off(place) -> list:
    """Words and controls of a page (or of a frame) that are not seen whole."""
    return place.evaluate(_CUT_OFF)


def seen_pages(place) -> list:
    """A page with every page that is open inside of it."""
    return [f for f in place.frames if f.parent_frame is None or f.frame_element().is_visible()] if isinstance(place, Page) else [place]


# From a wide window down to a phone. The places between matter: a grid makes its cards wide and narrow in turn while the window
# grows, and a line gives up its parts one by one.
WIDTHS = [*range(1600, 400, -50), 400, 360]
LOW = [(width, 640) for width in (1600, 1000, 600, 400)]   # a part of the screen, a telephone: what is lost above and below shows in a low one


def drawn(places) -> None:
    """What follows the size of the window has followed it: it does so together with a frame, and a busy machine may be late with one by
    more than any pause by the clock. A size that changes smoothly (a button at the border between two layouts) is taken to its end: what is
    measured is how the page stands, not how it gets there."""
    for one in places:
        one.evaluate("""() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => {
            for (const move of document.getAnimations()) if (move instanceof CSSTransition) move.finish();
            requestAnimationFrame(done); })))""")


def flaws_at_every_width(page) -> dict:
    """What sticks out or is cut off while the window goes through ``WIDTHS`` and ``LOW``: the flaw without its numbers → how it looked first, and where."""
    found, height = {}, page.viewport_size["height"]
    places = seen_pages(page)
    sizes = [*((width, height) for width in WIDTHS), *LOW]
    for width, high in sizes:
        page.set_viewport_size({"width": width, "height": high})
        drawn(places)
        for flaw in (flaw for one in places for flaw in cut_off(one) + stuck_out(one)):
            found.setdefault(re.sub(r"-?\d+(\.\d+)?", "#", flaw), [flaw, []])[1].append(f"{width}x{high}")
    page.set_viewport_size({"width": WIDTHS[0], "height": height})
    drawn(places)  # what closes itself on the way from a phone to a wide window has done so before anything else is opened
    return {flaw: f"{widths[0]}…{widths[-1]}, {len(widths)} of {len(sizes)}" for flaw, widths in found.values()}


TOOLS = "[...document.querySelectorAll('#nav-daily .nav-tool')]"  # the lines of the tools in the menu
_SHOWN = """() => [...document.querySelectorAll('button, input, select, textarea, a[href], summary')].filter(n => n.checkVisibility()).length"""


def open_tool(page, name):
    """Opens the tool of the menu and waits until nothing more appears on its page (or on the Studio itself, for a tool without one)."""
    page.evaluate(f"name => {TOOLS}.find(n => n.textContent.trim() === name).click()", name)
    page.wait_for_timeout(600)
    before = -1
    for _ in range(20):
        frame = page.locator(".tv-shop-frame:visible")
        place = (frame.first.element_handle().content_frame() if frame.count() else None) or page
        now = place.evaluate(_SHOWN) if place.evaluate("document.readyState") == "complete" else -1
        if now > 0 and now == before:
            break
        before = now
        page.wait_for_timeout(600)


def tools_of_the_menu(page) -> list:
    page.wait_for_function(f"() => {TOOLS}.length > 8")   # the menu comes in parts
    page.wait_for_load_state("networkidle")
    return page.evaluate(f"() => {TOOLS}.map(n => n.textContent.trim())")


def edge_flaws(place) -> list:
    """What an edge spoils: a frame of the chosen control that is cut off, a button that lies over the line of its panel, words or a button
    that are not seen whole. A page is looked at with every page that is open inside of it."""
    places = seen_pages(place)
    drawn(places)
    held = [one.evaluate_handle("() => document.activeElement") for one in places]
    flaws = [flaw for one in places for flaw in cut_frames(one) + stuck_out(one) + cut_off(one)]
    for at in held:   # the measure goes through every control: an open menu inside of a frame is to have its focus back, or Esc does not reach it
        at.evaluate("n => { if (n && n !== document.body && n.tagName !== 'IFRAME') n.focus({ preventScroll: true }); }")
    return flaws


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
    page.unroute_all(behavior="ignoreErrors")  # a request the check has taken over may still be on its way: its end is not an error of the next check
    context.close()
    assert not errors, "\n".join(errors)
