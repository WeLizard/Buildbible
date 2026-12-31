"""What a tool's page consists of, as the browser gets it.

Pages of tools use BuildBible's own files too: the look, the icons, the shared kit, the 3D scene. The sources name
them ``/static/…``. On this computer that address and the page itself come from one place. From outside they do not:
the page is answered by the project's PC, while ``/static/…`` is answered by the shell on the home server, which may
be another version. A page newer than the kit it gets does not start at all and the owner sees an empty rectangle.
So a page is sent with the address of the kit lying next to it: ``/api/workbench/ui/studio-files/…``.

The page also names all its modules at once. Otherwise the browser learns of them one level after another, and each
level waits anew behind the Studio's own requests: a browser keeps six of them at a time."""
from __future__ import annotations

import re
from functools import lru_cache
from html import escape
from pathlib import Path
from posixpath import dirname, join, normpath
from typing import List, Optional, Tuple

from ..onboarding.jobs import SHARED_FILES, tool_ui_file
from ..storage.safe_io import is_inside, safe_resolve_path

WEB_DIR = Path(__file__).parent.parent / "web"
_TOOLS = "/api/workbench/ui/"
SHARED_URL = f"{_TOOLS}{SHARED_FILES}/"
_STATIC = "/static/"
_TEXTS = frozenset({".html", ".css", ".js", ".mjs"})
_NAMED = re.compile(rb"(?<=[\"'`(])/static/")  # an address in code, in an attribute or in url(…), not a word of a text
_ENTRY = re.compile(r"<script\b(?=[^>]*\btype=\"module\")[^>]*?\bsrc=\"([^\"]+)\"")
_IMPORT = re.compile(r"^\s*(?:import\s*|(?:import|export)\b[^'\";=()]*?\bfrom\s*)['\"]([^'\"\n]+)['\"]", re.M)


def shared_file(rel_path: str) -> Path:
    """A file of BuildBible's own screen by its path under ``/static/``."""
    target = safe_resolve_path(WEB_DIR, rel_path)
    if not target.is_file():
        raise FileNotFoundError(f"UI file not found: {rel_path}")
    return target


def page_bytes(path: Path) -> bytes:
    """The file as a tool's page gets it: BuildBible's files are named where the page itself came from."""
    data, suffix = path.read_bytes(), path.suffix.lower()
    if suffix == ".html":
        data = _with_modules(path, data)
    return _NAMED.sub(SHARED_URL.encode("ascii"), data) if suffix in _TEXTS else data


def _with_modules(page: Path, data: bytes) -> bytes:
    """The page with every module it will need named in its head; a page built by a bundler names them itself."""
    text = data.decode("utf-8", "replace")
    if "</head>" not in text or 'rel="modulepreload"' in text:
        return data
    root, entries = page.parent.resolve(), [normpath(name) for name in _ENTRY.findall(text)]
    found, wait = [], list(entries)
    while wait:
        at = wait.pop(0)
        for name in _imports(_on_disk(root, at)):
            full = name if name.startswith("/") else normpath(join(dirname(at), name))
            if full not in found and full not in entries and _on_disk(root, full) is not None:
                found.append(full)
                wait.append(full)
    links = "".join(f'<link rel="modulepreload" href="{escape(name if name.startswith("/") else "./" + name)}">\n' for name in found)
    return data.replace(b"</head>", links.encode("utf-8") + b"</head>", 1) if links else data


def _on_disk(root: Path, name: str) -> Optional[Path]:
    """The file behind a module's address on the page: BuildBible's own, one lying beside the page or one of another tool."""
    if name.startswith(_TOOLS):
        tool, _, rel = name[len(_TOOLS):].partition("/")
        try:
            return tool_ui_file(tool, rel)
        except (FileNotFoundError, KeyError, ValueError):
            return None
    base, rel = (WEB_DIR.resolve(), name[len(_STATIC):]) if name.startswith(_STATIC) else (root, name)
    if rel.startswith("/"):
        return None
    path = (base / rel).resolve()
    return path if path.is_file() and is_inside(path, base) else None


def _imports(path: Optional[Path]) -> List[str]:
    """Addresses that the module imports as it starts; what it asks for later, by ``import(…)``, is not needed at once."""
    return [] if path is None else list(_imports_of(str(path), path.stat().st_mtime_ns))


@lru_cache(maxsize=2048)
def _imports_of(path: str, _modified: int) -> Tuple[str, ...]:
    return tuple(name for name in _IMPORT.findall(Path(path).read_text(encoding="utf-8", errors="replace"))
                 if name.startswith(("./", "../", "/")))
