"""Context of the moment of the shot: window, process, monitor, time; plus adapters kept as data.

The core does not know products. ``catalog/snip_adapters.json`` (and an optional file in the state
directory) lists, by process name, which generic method adds what: read the address bar of a window,
or cut named fields out of the window title. Every provider is injectable, so tests need no display.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

BUILTIN_ADAPTERS = Path(__file__).resolve().parents[3] / "catalog" / "snip_adapters.json"
USER_ADAPTERS = "snip_adapters.json"
ADDRESS_TIMEOUT = 4.0

Provider = Callable[[], Dict[str, Any]]


def load_adapters(state_dir: Optional[Path] = None, extra: Iterable[Path] = ()) -> List[Dict[str, Any]]:
    """Adapters from the built-in file, the state directory and extra files. A broken file is skipped
    (a shot must never fail because of context); a repeated id in a later file replaces the earlier one,
    and ``enabled: false`` switches an adapter off."""
    paths = [BUILTIN_ADAPTERS]
    if state_dir:
        paths.append(Path(state_dir) / USER_ADAPTERS)
    paths += [Path(p) for p in extra]
    adapters: Dict[str, Dict[str, Any]] = {}
    for path in paths:
        try:
            rows = json.loads(path.read_text(encoding="utf-8")).get("adapters", [])
        except (OSError, ValueError, AttributeError):
            continue
        for row in rows if isinstance(rows, list) else []:
            if not (isinstance(row, dict) and isinstance(row.get("id"), str)):
                continue
            if row.get("enabled", True) is False:
                adapters.pop(row["id"], None)
            elif isinstance(row.get("processes"), list):
                adapters[row["id"]] = row
    return list(adapters.values())


def adapter_for(adapters: Iterable[Dict[str, Any]], process: Optional[str]) -> Optional[Dict[str, Any]]:
    name = (process or "").lower()
    for adapter in adapters:
        if name and name in [str(p).lower() for p in adapter["processes"]]:
            return adapter
    return None


def title_fields(adapter: Dict[str, Any], title: str) -> Dict[str, Any]:
    """The ``title_regex`` method: named groups of the pattern become fields."""
    try:
        match = re.search(adapter["regex"], title or "")
    except (re.error, KeyError, TypeError):
        return {}
    return {k: v for k, v in (match.groupdict() if match else {}).items() if v}


def normalize_url(value: str) -> Optional[str]:
    """What an address bar shows (often without the scheme) as an address, or None if it is not one."""
    value = (value or "").strip()
    if not value or " " in value or len(value) > 2048:
        return None
    if re.match(r"^[a-z][a-z0-9+.-]*://", value, re.IGNORECASE):
        return value
    if re.match(r"^(localhost|\d{1,3}(\.\d{1,3}){3}|[\w-]+(\.[\w-]+)+)(:\d+)?([/?#].*)?$", value, re.IGNORECASE):
        return ("http://" if value.lower().startswith(("localhost", "127.")) else "https://") + value
    return None


_ADDRESS_SCRIPT = """
Add-Type -AssemblyName UIAutomationClient
$el = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]%d)
$cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)
[Console]::OutputEncoding = [Text.Encoding]::UTF8
foreach ($e in $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)) {
  try { $v = $e.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value } catch { continue }
  if ($v) { Write-Output $v }
}
"""


def address_bar_url(hwnd: int, timeout: float = ADDRESS_TIMEOUT) -> Optional[str]:
    """The ``address_bar`` method: UI Automation lists the text fields of the window and the first one
    that holds an address wins. No browser extension is needed; where it fails the title is the fallback."""
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _ADDRESS_SCRIPT % int(hwnd)],
                              capture_output=True, timeout=timeout, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        return None
    for line in done.stdout.decode("utf-8", errors="replace").splitlines():
        url = normalize_url(line)
        if url:
            return url
    return None


def adapter_context(adapter: Dict[str, Any], window: Dict[str, Any],
                    address_reader: Callable[[int], Optional[str]] = address_bar_url) -> Dict[str, Any]:
    method = adapter.get("method")
    if method == "address_bar":
        url = address_reader(window.get("hwnd") or 0)
        return {adapter.get("field", "url"): url} if url else {}
    if method == "title_regex":
        return title_fields(adapter, window.get("title", ""))
    return {}


class ContextCapture:
    """Takes the instant context at once (the helper's own overlay must not become the active window)
    and finishes the slow adapter part in the background while the person drags a region."""

    def __init__(self, window: Provider, monitors: Optional[Callable[[], list]] = None,
                 adapters: Optional[List[Dict[str, Any]]] = None,
                 address_reader: Callable[[int], Optional[str]] = address_bar_url,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.at = now().astimezone().isoformat(timespec="seconds")
        try:
            self.window = dict(window() or {})
        except Exception:  # a failing provider leaves the general context, never blocks the shot
            self.window = {}
        self.monitors = monitors() if monitors else []
        self.adapter = adapter_for(adapters or [], self.window.get("process"))
        self._future: Optional[Future] = None
        self._pool: Optional[ThreadPoolExecutor] = None
        if self.adapter:
            self._pool = ThreadPoolExecutor(max_workers=1)
            self._future = self._pool.submit(adapter_context, self.adapter, self.window, address_reader)

    def finish(self, region: Optional[tuple] = None, monitor: Optional[dict] = None, wait: float = 6.0) -> Dict[str, Any]:
        extra: Dict[str, Any] = {}
        if self._future is not None:
            try:
                extra = self._future.result(timeout=wait)
            except Exception:
                extra = {}
        if self._pool:
            self._pool.shutdown(wait=False)
        context: Dict[str, Any] = {"at": self.at}
        for key in ("process", "exe", "title"):
            if self.window.get(key):
                context[key] = self.window[key]
        if self.window.get("rect"):
            x, y, w, h = self.window["rect"]
            context["window"] = {"x": x, "y": y, "w": w, "h": h}
        if region:
            context["region"] = dict(zip(("x", "y", "w", "h"), (int(v) for v in region)))
        if monitor:
            context["monitor"] = monitor.get("index")
            context["scale"] = monitor.get("scale")
        if extra and self.adapter:
            context["adapters"] = {self.adapter["id"]: extra}
        elif self.adapter and self.adapter.get("method") == "address_bar" and self.window.get("title"):
            context["adapters"] = {self.adapter["id"]: {"title": self.window["title"]}}  # the fallback
        return context
