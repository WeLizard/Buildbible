"""The screenshot helper: tray icon, global hotkey, region overlay, markup editor, delivery (tkinter + Pillow).

One hotkey, drag a region, type what it is, Enter. The screen is frozen first, so menus and tooltips
stay in the shot; the context (active window, process, address of a browser page) is taken before the
overlay appears, otherwise the helper itself would be the active window.
"""
from __future__ import annotations

import argparse
import io
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Any, Callable, Dict, List, Optional

from . import client, theme, winapi
from .context import ContextCapture, load_adapters
from .geometry import (Monitor, clamp_point, clamp_rect, display_to_image, fit_scale, is_region, monitor_at,
                       monitor_for_rect, normalize_drag, shape_from_drag, to_image, union, window_at)
from .hotkey import DEFAULT_HOTKEY, parse_hotkey
from .render import COLOR, LINE_PX, TEXT_PX, arrow_head, flatten, png_bytes

TOOLS = (("rect", "Рамка", "F1"), ("arrow", "Стрелка", "F2"), ("marker", "Маркер", "F3"), ("text", "Подпись", "F4"))
EDITOR_LIMIT = (1180, 600)  # the biggest picture area; larger pictures are shown reduced, markup stays in picture pixels
EDITOR_AREA = (640, 340)  # the smallest drawing area: a small shot is shown larger and centred in it
EDITOR_ZOOM = 2.0  # how much a small shot may be enlarged on screen (the sent picture keeps its size)
EDITOR_MARGIN = 36  # free space around the picture: a frame or an arrow may start outside it
MENU_SNAP, MENU_3, MENU_5, MENU_10, MENU_AGAIN, MENU_QUIT = 1, 2, 3, 4, 5, 9


def _grab_desktop():
    from PIL import ImageGrab
    return ImageGrab.grab(all_screens=True)


def _photo(image):
    from PIL import ImageTk
    return ImageTk.PhotoImage(image)


# --------------------------------------------------------------------------- the region overlay

class Overlay:
    """Full-desktop frozen picture, dimmed; drag a region, click a window, F = this monitor, R = last region."""

    def __init__(self, root: tk.Tk, frozen, origin: tuple, windows: List[dict], monitors: List[Monitor],
                 last_region: Optional[tuple], done: Callable[[Optional[tuple], str], None]) -> None:
        self.frozen, self.origin, self.windows, self.monitors = frozen, origin, windows, monitors
        self.last_region, self.done = last_region, done
        self.start: Optional[tuple] = None
        self.finished = False
        w, h = frozen.size
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.geometry(f"{w}x{h}+{origin[0]}+{origin[1]}")
        self.canvas = tk.Canvas(self.win, width=w, height=h, highlightthickness=0, cursor="crosshair", bg="black")
        self.canvas.pack()
        self.photo = _photo(frozen)
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        self.dims = [self.canvas.create_rectangle(0, 0, 0, 0, fill="black", stipple="gray50", outline="") for _ in range(4)]
        self.hover = self.canvas.create_rectangle(0, 0, 0, 0, outline="#2d8cff", width=3, state="hidden")
        self.frame = self.canvas.create_rectangle(0, 0, 0, 0, outline="#ffffff", width=1, dash=(4, 3), state="hidden")
        self.label = self.canvas.create_text(0, 0, text="", fill="white", anchor="nw", font=("Segoe UI", 10, "bold"))
        self.label_bg = self.canvas.create_rectangle(0, 0, 0, 0, fill="#202020", outline="", state="hidden")
        self.canvas.tag_raise(self.label)
        self.loupe_item = self.canvas.create_image(0, 0, anchor="nw", state="hidden")
        self.loupe_frame = self.canvas.create_rectangle(0, 0, 0, 0, outline="white", width=2, state="hidden")
        self.loupe_photo = None
        self._dim((0, 0, w, h))
        self.hover_window: Optional[dict] = None
        c = self.canvas
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag)
        c.bind("<ButtonRelease-1>", self._release)
        c.bind("<Motion>", self._move)
        c.bind("<Button-3>", lambda e: self._finish(None, "cancel"))
        for widget in (self.win, c):
            widget.bind("<Escape>", lambda e: self._finish(None, "cancel"))
            widget.bind("<Return>", lambda e: self._enter())
            widget.bind("<KeyPress-f>", lambda e: self._monitor_here())
            widget.bind("<KeyPress-r>", lambda e: self._again())
        self.win.update_idletasks()
        self.win.focus_force()
        winapi.force_foreground(self.win.winfo_id())
        c.focus_set()

    # -- drawing
    def _dim(self, hole: tuple) -> None:
        w, h = self.frozen.size
        x, y, rw, rh = hole
        x2, y2 = x + rw, y + rh
        rects = [(0, 0, w, y), (0, y2, w, h), (0, y, x, y2), (x2, y, w, y2)]
        for item, rect in zip(self.dims, rects):
            self.canvas.coords(item, *rect)

    def _caption(self, text: str, at: tuple) -> None:
        self.canvas.itemconfigure(self.label, text=text)
        x, y = at[0], at[1] - 26 if at[1] > 30 else at[1] + 6
        self.canvas.coords(self.label, x + 6, y + 3)
        bbox = self.canvas.bbox(self.label)
        self.canvas.coords(self.label_bg, bbox[0] - 6, bbox[1] - 3, bbox[2] + 6, bbox[3] + 3)
        self.canvas.itemconfigure(self.label_bg, state="normal")
        self.canvas.tag_raise(self.label_bg)
        self.canvas.tag_raise(self.label)

    def _loupe(self, x: int, y: int) -> None:
        from PIL import Image, ImageDraw
        half, zoom = 8, 8
        w, h = self.frozen.size
        box = (x - half, y - half, x + half + 1, y + half + 1)
        crop = Image.new("RGB", (2 * half + 1, 2 * half + 1), (0, 0, 0))
        crop.paste(self.frozen.crop((max(box[0], 0), max(box[1], 0), min(box[2], w), min(box[3], h))),
                   (max(0, -box[0]), max(0, -box[1])))
        big = crop.resize((crop.width * zoom, crop.height * zoom), Image.NEAREST)
        d = ImageDraw.Draw(big)
        c0 = half * zoom
        d.rectangle([c0, c0, c0 + zoom - 1, c0 + zoom - 1], outline=(255, 0, 0))
        self.loupe_photo = _photo(big)
        px = x + 24 if x + 24 + big.width < w else x - 24 - big.width
        py = y + 24 if y + 24 + big.height + 24 < h else y - 24 - big.height - 24
        self.canvas.coords(self.loupe_item, px, py)
        self.canvas.itemconfigure(self.loupe_item, image=self.loupe_photo, state="normal")
        self.canvas.coords(self.loupe_frame, px, py, px + big.width, py + big.height)
        self.canvas.itemconfigure(self.loupe_frame, state="normal")
        self.canvas.tag_raise(self.loupe_item)
        self.canvas.tag_raise(self.loupe_frame)

    # -- mouse
    def _virtual(self, x: int, y: int) -> tuple:
        return (x + self.origin[0], y + self.origin[1])

    def _move(self, event) -> None:
        if self.start is not None:
            return
        self._loupe(event.x, event.y)
        win = window_at(self.windows, self._virtual(event.x, event.y))
        self.hover_window = win
        if win:
            x, y, w, h = to_image(win["rect"], self.origin)
            self.canvas.coords(self.hover, x, y, x + w, y + h)
            self.canvas.itemconfigure(self.hover, state="normal")
            self._caption(f"{win['title'][:60]}  ({win['rect'][2]} × {win['rect'][3]})", (x, y))
        else:
            self.canvas.itemconfigure(self.hover, state="hidden")
            self._caption(f"{event.x + self.origin[0]}, {event.y + self.origin[1]}", (event.x, event.y))

    def _press(self, event) -> None:
        self.start = (event.x, event.y)
        self.canvas.itemconfigure(self.hover, state="hidden")

    def _drag(self, event) -> None:
        if self.start is None:
            return
        x, y, w, h = clamp_rect(normalize_drag(self.start, (event.x, event.y)), (0, 0) + self.frozen.size)
        self._dim((x, y, w, h))
        self.canvas.coords(self.frame, x, y, x + w, y + h)
        self.canvas.itemconfigure(self.frame, state="normal")
        self._caption(f"{w} × {h}", (x, y))
        self._loupe(event.x, event.y)

    def _release(self, event) -> None:
        if self.start is None:
            return
        rect = clamp_rect(normalize_drag(self.start, (event.x, event.y)), (0, 0) + self.frozen.size)
        self.start = None
        if is_region(rect):
            self._finish(rect, "region")
        elif self.hover_window:  # a click, not a drag: the window under the cursor
            self._finish(clamp_rect(to_image(self.hover_window["rect"], self.origin), (0, 0) + self.frozen.size), "window")

    def _enter(self) -> None:
        if self.hover_window:
            self._finish(clamp_rect(to_image(self.hover_window["rect"], self.origin), (0, 0) + self.frozen.size), "window")
        else:
            self._monitor_here()

    def _monitor_here(self) -> None:
        px, py = self.win.winfo_pointerx(), self.win.winfo_pointery()
        mon = monitor_at(self.monitors, (px, py)) or (self.monitors[0] if self.monitors else None)
        if mon:
            self._finish(clamp_rect(to_image(mon.rect, self.origin), (0, 0) + self.frozen.size), "screen")
        else:
            self._finish((0, 0) + self.frozen.size, "screen")

    def _again(self) -> None:
        if self.last_region:
            self._finish(clamp_rect(to_image(self.last_region, self.origin), (0, 0) + self.frozen.size), "again")

    def _finish(self, rect: Optional[tuple], mode: str) -> None:
        if self.finished:
            return
        self.finished = True
        self.win.destroy()
        self.done(rect, mode)


# --------------------------------------------------------------------------- the editor

class Editor:
    """The snapshot window: markup (frame, arrow, marker, label; undo), what it is, project, task, privacy."""

    def __init__(self, helper: "Helper", image, screen_rect: tuple, send: Callable[["Editor", Dict[str, Any]], None],
                 projects: List[Dict[str, str]], offline: bool, config: Dict[str, Any]) -> None:
        self.helper, self.image, self.send_cb = helper, image, send
        self.shapes: List[Dict[str, Any]] = []
        self.item_ids: List[List[int]] = []
        self.tool = tk.StringVar(value="rect")
        self.scale = fit_scale(image.size, EDITOR_LIMIT)
        if self.scale >= 1:  # a small shot: enlarge it so there is room to draw on it
            self.scale = max(1.0, min(EDITOR_ZOOM, EDITOR_AREA[0] / image.width, EDITOR_AREA[1] / image.height))
        self.sending = False
        self.text_entry: Optional[tk.Entry] = None
        self.preview_ids: List[int] = []
        self.drag_start: Optional[tuple] = None

        self.win = tk.Toplevel(helper.root)
        self.win.title("BuildBible — снимок")
        self.win.attributes("-topmost", True)
        self.win.protocol("WM_DELETE_WINDOW", self.cancel)
        self.win.configure(background=theme.INK)
        outer = ttk.Frame(self.win)
        outer.pack(fill="both", expand=True)

        # tool strip: the tools as one segmented row, undo beside them, picture size on the right
        bar = ttk.Frame(outer, style="Bar.TFrame", padding=(10, 6))
        bar.pack(fill="x")
        ttk.Frame(outer, style="Rule.TFrame", height=1).pack(fill="x")
        for key, label, hot in TOOLS:
            ttk.Radiobutton(bar, text=f"{label}  {hot}", value=key, variable=self.tool,
                            style="Tool.Toolbutton").pack(side="left", padx=(0, 2))
            self.win.bind(f"<{hot}>", lambda e, k=key: self.tool.set(k))
        ttk.Frame(bar, style="Rule.TFrame", width=1).pack(side="left", fill="y", padx=10, pady=4)
        ttk.Button(bar, text="Отменить  Ctrl+Z", style="Bar.TButton", command=self.undo).pack(side="left")
        self.win.bind("<Control-z>", lambda e: self.undo())
        self.size_label = ttk.Label(bar, text=f"{image.width} × {image.height} px", style="Bar.TLabel")
        self.size_label.pack(side="right")

        body = ttk.Frame(outer, padding=(14, 12, 14, 14))
        body.pack(fill="both", expand=True)
        width, height = round(image.width * self.scale), round(image.height * self.scale)
        shown = image.resize((width, height)) if self.scale != 1 else image
        self.photo = _photo(shown)
        area_w = max(width + 2 * EDITOR_MARGIN, EDITOR_AREA[0])
        area_h = max(height + 2 * EDITOR_MARGIN, EDITOR_AREA[1])
        self.offset = ((area_w - width) // 2, (area_h - height) // 2)
        self.canvas = tk.Canvas(body, width=area_w, height=area_h, highlightthickness=1,
                                highlightbackground=theme.LINE, highlightcolor=theme.LINE, background=theme.INK_DEEP,
                                borderwidth=0, cursor="crosshair")
        self.canvas.pack()
        ox, oy = self.offset
        self.canvas.create_rectangle(ox - 1, oy - 1, ox + width, oy + height, outline=theme.LINE_STRONG)
        self.canvas.create_image(ox, oy, image=self.photo, anchor="nw")
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)

        # what it is, where it goes: captions above the fields, as in the Studio's forms
        form = ttk.Frame(body)
        form.pack(fill="x", pady=(12, 0))
        form.columnconfigure(0, weight=1)
        ttk.Label(form, text="ЧТО ЭТО", style="Caption.TLabel").grid(row=0, column=0, columnspan=4, sticky="w")
        self.note = ttk.Entry(form, font=(theme.TEXT, 11))
        self.note.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(3, 10))
        ttk.Label(form, text="ПРОЕКТ", style="Caption.TLabel").grid(row=2, column=0, sticky="w")
        ttk.Label(form, text="ЗАДАЧА / ЭТАП", style="Caption.TLabel").grid(row=2, column=1, sticky="w", padx=(12, 0))
        self.projects = projects
        self.project = ttk.Combobox(form, state="readonly", values=[p["name"] for p in projects],
                                    font=(theme.TEXT, 10))
        self.project.grid(row=3, column=0, sticky="ew", pady=(3, 0))
        last = config.get("project")
        index = next((i for i, p in enumerate(projects) if p["id"] == last), 0)
        if projects:
            self.project.current(index)
        self.target = ttk.Entry(form, width=22, font=(theme.TEXT, 10))
        self.target.grid(row=3, column=1, sticky="w", padx=(12, 0), pady=(3, 0))
        self.private = tk.BooleanVar(value=False)
        ttk.Checkbutton(form, text="только для меня", variable=self.private).grid(row=3, column=2, sticky="w",
                                                                                padx=(16, 0), pady=(3, 0))

        foot = ttk.Frame(body)
        foot.pack(fill="x", pady=(14, 0))
        self.status = ttk.Label(foot, text="Студия не отвечает — снимок сохранится и уйдёт позже." if offline else "",
                                style="Status.TLabel", foreground=theme.WARN)
        self.status.pack(side="left")
        self.send_button = ttk.Button(foot, text="Отправить   Enter", style="Main.TButton", command=self.submit)
        self.send_button.pack(side="right")
        ttk.Button(foot, text="Отмена   Esc", command=self.cancel).pack(side="right", padx=(0, 8))

        self.win.bind("<Return>", lambda e: self.submit())
        self.win.bind("<KP_Enter>", lambda e: self.submit())
        self.win.bind("<Shift-Return>", lambda e: self.submit(quick=True))
        self.win.bind("<Escape>", lambda e: self.cancel())

        self.win.update_idletasks()
        sx, sy, sw, sh = screen_rect
        x = sx + max(0, (sw - self.win.winfo_reqwidth()) // 2)
        y = sy + max(0, (sh - self.win.winfo_reqheight()) // 3)
        self.win.geometry(f"+{x}+{y}")
        self.win.focus_force()
        winapi.dark_title_bar(self.win.winfo_id())
        winapi.force_foreground(self.win.winfo_id())
        self.note.focus_set()

    # -- markup
    def _p(self, event) -> tuple:
        """A point in picture pixels; a press in the margin lands on the nearest edge of the picture."""
        x, y = event.x - self.offset[0], event.y - self.offset[1]
        return clamp_point(display_to_image((x, y), self.scale), self.image.size)

    def to_canvas(self, point: tuple) -> tuple:
        return (self.offset[0] + point[0] * self.scale, self.offset[1] + point[1] * self.scale)

    def _s(self, v: float) -> float:
        return v * self.scale

    def draw(self, shape: Dict[str, Any], temp: bool = False) -> List[int]:
        c, s = self.canvas, self._s
        kind = shape["type"]
        if kind == "rect":
            ids = [c.create_rectangle(s(shape["x"]), s(shape["y"]), s(shape["x"] + shape["w"]), s(shape["y"] + shape["h"]),
                                      outline="#e53935", width=max(2, round(s(LINE_PX))))]
        elif kind == "marker":
            ids = [c.create_rectangle(s(shape["x"]), s(shape["y"]), s(shape["x"] + shape["w"]), s(shape["y"] + shape["h"]),
                                      fill="#ffd600", stipple="gray50", outline="")]
        elif kind == "arrow":
            ids = [c.create_line(s(shape["x1"]), s(shape["y1"]), s(shape["x2"]), s(shape["y2"]), fill="#e53935",
                                 width=max(2, round(s(LINE_PX))), arrow="last",
                                 arrowshape=(s(18), s(18), s(8)))]
        else:
            text = c.create_text(s(shape["x"]), s(shape["y"]), text=shape["text"], anchor="nw", fill="#e53935",
                                 font=("Segoe UI", -max(8, round(s(TEXT_PX)))))
            bbox = c.bbox(text)
            box = c.create_rectangle(bbox[0] - 3, bbox[1] - 3, bbox[2] + 3, bbox[3] + 3, fill="white", outline="#e53935")
            c.tag_lower(box, text)
            ids = [box, text]
        for item in ids:  # drawn at picture origin, then placed where the picture sits in the area
            c.move(item, *self.offset)
        return ids

    def _press(self, event) -> None:
        self._commit_text()
        self.drag_start = self._p(event)
        if self.tool.get() == "text":
            self._start_text(event)
            self.drag_start = None

    def _drag(self, event) -> None:
        if self.drag_start is None:
            return
        for item in self.preview_ids:
            self.canvas.delete(item)
        shape = shape_from_drag(self.tool.get(), self.drag_start, self._p(event))
        self.preview_ids = self.draw(shape, temp=True) if shape else []

    def _release(self, event) -> None:
        if self.drag_start is None:
            return
        for item in self.preview_ids:
            self.canvas.delete(item)
        self.preview_ids = []
        shape = shape_from_drag(self.tool.get(), self.drag_start, self._p(event))
        self.drag_start = None
        if shape:
            self._add(shape)

    def _add(self, shape: Dict[str, Any]) -> None:
        self.shapes.append(shape)
        self.item_ids.append(self.draw(shape))

    def undo(self) -> None:
        if self.text_entry is not None:
            self._cancel_text()
            return
        if self.shapes:
            self.shapes.pop()
            for item in self.item_ids.pop():
                self.canvas.delete(item)

    def _start_text(self, event) -> None:
        entry = tk.Entry(self.canvas, font=("Segoe UI", 12), fg="#e53935", bg="white", width=28, relief="flat",
                         highlightthickness=2, highlightcolor="#e53935", highlightbackground="#e53935",
                         insertbackground="#e53935", selectbackground="#ffcdd2", selectforeground="#b71c1c")
        self.text_at = self._p(event)
        self.text_window = self.canvas.create_window(*self.to_canvas(self.text_at), window=entry, anchor="nw")
        entry.bind("<Return>", lambda e: (self._commit_text(), "break")[1])
        entry.bind("<Escape>", lambda e: (self._cancel_text(), "break")[1])
        entry.bind("<Shift-Return>", lambda e: (self._commit_text(), "break")[1])
        entry.bind("<Control-z>", lambda e: (self._cancel_text(), "break")[1])
        self.text_entry = entry
        entry.focus_set()

    def _commit_text(self) -> None:
        entry = self.text_entry
        if entry is None:
            return
        text = entry.get().strip()
        self._cancel_text()
        if text:
            self._add({"type": "text", "x": self.text_at[0], "y": self.text_at[1], "text": text[:300]})
        self.note.focus_set()

    def _cancel_text(self) -> None:
        if self.text_entry is not None:
            self.canvas.delete(self.text_window)
            self.text_entry.destroy()
            self.text_entry = None
            self.note.focus_set()

    # -- finish
    def selected_project(self) -> Optional[str]:
        index = self.project.current()
        return self.projects[index]["id"] if self.projects and index >= 0 else None

    def submit(self, quick: bool = False) -> None:
        if self.sending:
            return
        self._commit_text()
        note = self.note.get().strip() or ("Снимок экрана" if quick else "")
        project = self.selected_project()
        if not note:
            self.status.configure(text="Напиши, что это — одной строкой.", foreground=theme.ERROR)
            self.note.focus_set()
            return
        if not project:
            self.status.configure(text="Нет проекта: подключи проект в Студии и запусти её.", foreground=theme.ERROR)
            return
        self.sending = True
        self.send_button.state(["disabled"])
        self.status.configure(text="Отправляю…", foreground=theme.QUIET)
        self.send_cb(self, {"note": note, "project": project, "target": self.target.get().strip() or None,
                            "private": bool(self.private.get()), "shapes": list(self.shapes)})

    def fail(self, message: str) -> None:
        self.sending = False
        self.send_button.state(["!disabled"])
        self.status.configure(text=message, foreground=theme.ERROR)

    def cancel(self) -> None:
        self.close()

    def close(self) -> None:
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        self.helper.editor = None


# --------------------------------------------------------------------------- the helper

class Helper:
    def __init__(self, args) -> None:
        self.args = args
        self.state_dir = Path(args.state_dir) if args.state_dir else client.default_state_dir()
        self.config = client.load_config(self.state_dir)
        self.url = client.check_loopback(args.url or self.config.get("url") or client.DEFAULT_URL)
        self.ui: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self.busy = False
        self.editor: Optional[Editor] = None
        self.tray: Optional[winapi.HotkeyTray] = None
        self.projects_future: Optional[threading.Thread] = None
        self.projects: List[Dict[str, str]] = list(self.config.get("projects") or [])
        self.offline = False
        winapi.set_dpi_aware()
        self.root = tk.Tk()
        self.root.withdraw()
        theme.apply(self.root)
        self.last_region: Optional[tuple] = None
        self.preselect: Optional[str] = None  # a project the Studio's button asked for

    # -- thread-safe calls into the GUI thread
    def post(self, func: Callable[[], None]) -> None:
        self.ui.put(func)

    def notify(self, title: str, text: str) -> None:
        if self.tray:
            self.tray.balloon(title, text)
        else:
            print(f"{title}: {text}")

    def token(self) -> Optional[str]:
        return client.read_token(self.state_dir)

    def refresh_projects(self) -> None:
        def work():
            token = self.token()
            try:
                if not token:
                    raise client.StudioUnavailable("no token")
                found = client.list_projects(self.url, token)
                self.offline = False
                self.projects = found
                self.config["projects"] = found
            except (client.StudioUnavailable, client.StudioRefused):
                self.offline = True
        self.projects_future = threading.Thread(target=work, daemon=True)
        self.projects_future.start()

    # -- one shot
    def snap(self, delay: int = 0, fixed_region: Optional[tuple] = None, settle_ms: int = 0) -> None:
        if self.busy:
            return
        self.busy = True
        self._started_once = True
        if delay or settle_ms:
            if delay:
                self.notify("BuildBible", f"Снимок через {delay} с")
            self.root.after(delay * 1000 + settle_ms, lambda: self._snap_now(fixed_region))
        else:
            self._snap_now(fixed_region)

    def _snap_now(self, fixed_region: Optional[tuple]) -> None:
        try:
            adapters = load_adapters(self.state_dir)
            capture = ContextCapture(winapi.foreground_window, winapi.list_monitors, adapters)
            windows = winapi.list_windows()
            frozen = _grab_desktop()
            origin = winapi.virtual_screen()[:2] if winapi.IS_WINDOWS else (0, 0)
            self.refresh_projects()
        except Exception as exc:  # the screen could not be read: say so, do not stay busy
            self.busy = False
            self.notify("BuildBible", f"Не удалось снять экран: {exc}")
            return
        monitors = capture.monitors or [Monitor(1, origin[0], origin[1], frozen.width, frozen.height)]
        if fixed_region:
            self._selected(capture, frozen, origin, monitors, clamp_rect(to_image(fixed_region, origin), (0, 0) + frozen.size), "region")
            return
        self.overlay = Overlay(self.root, frozen, origin, windows, monitors, self.last_region,
                               lambda rect, mode: self._selected(capture, frozen, origin, monitors, rect, mode))

    def _selected(self, capture, frozen, origin, monitors, rect, mode) -> None:
        if rect is None or not is_region(rect):
            self.busy = False
            return
        virtual = (rect[0] + origin[0], rect[1] + origin[1], rect[2], rect[3])
        self.last_region = virtual
        image = frozen.crop((rect[0], rect[1], rect[0] + rect[2], rect[1] + rect[3]))
        monitor = monitor_for_rect(monitors, virtual)
        winapi.copy_image_to_clipboard(image)
        if self.projects_future:
            self.projects_future.join(1.5)
        screen = monitor.rect if monitor else (0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        self.editor = Editor(self, image, screen, lambda ed, fields: self._send(ed, fields, capture, image, virtual, monitor),
                             self.projects, self.offline,
                             {**self.config, "project": self.preselect or self.config.get("project")})
        self.preselect = None
        self.editor.win.bind("<Destroy>", lambda e: self._editor_closed(e), add="+")

    def _editor_closed(self, event) -> None:
        if self.editor is None or event.widget is self.editor.win:
            self.busy = False

    def _send(self, editor: Editor, fields: Dict[str, Any], capture: ContextCapture, image, virtual, monitor) -> None:
        def work():
            try:
                context = capture.finish(virtual, {"index": monitor.index, "scale": monitor.scale} if monitor else None)
                preview = png_bytes(flatten(image, fields["shapes"]))
                original = png_bytes(image)
                payload = client.build_payload(note=fields["note"], original_png=original, preview_png=preview,
                                               shapes=fields["shapes"], context=context, target=fields["target"],
                                               private=fields["private"])
                token = self.token()
                name = next((p["name"] for p in self.projects if p["id"] == fields["project"]), fields["project"])
                try:
                    if not token:
                        raise client.StudioUnavailable("нет файла токена")
                    client.post_snapshot(self.url, token, fields["project"], payload)
                    result = ("sent", name)
                except client.StudioUnavailable:
                    client.save_outbox(self.state_dir, fields["project"], payload)
                    result = ("queued", name)
            except client.StudioRefused as exc:
                result = ("refused", exc.detail or str(exc.status))
            except Exception as exc:
                result = ("error", str(exc))
            self.post(lambda: self._sent(editor, fields, result))
        threading.Thread(target=work, daemon=True).start()

    def _sent(self, editor: Editor, fields: Dict[str, Any], result: tuple) -> None:
        kind, text = result
        if kind in ("sent", "queued"):
            self.config["project"] = fields["project"]
            self._save_config()
            editor.close()
            if kind == "sent":
                self.notify("Снимок отправлен", f"Проект: {text}")
                threading.Thread(target=self._flush, daemon=True).start()
            else:
                self.notify("Студия не запущена", "Снимок сохранён и уйдёт, когда Студия будет работать.")
        else:
            editor.fail(f"Не отправлено: {text}")

    def _save_config(self) -> None:
        try:
            client.save_config(self.state_dir, self.config)
        except OSError:
            pass

    def _flush(self) -> None:
        token = self.token()
        if token:
            client.flush_outbox(self.state_dir, lambda project, payload: client.post_snapshot(self.url, token, project, payload))

    def _poll_triggers(self) -> None:
        """Once a second: has the Studio's «Снимок» button asked for a shot? Loopback and the helper token only."""
        import time
        while True:
            token = self.token()
            if token:
                try:
                    trigger = client.next_trigger(self.url, token)
                    if trigger is not None:
                        self.post(lambda t=trigger: self._triggered(t))
                except (client.StudioUnavailable, client.StudioRefused):
                    pass
            time.sleep(1.0)

    def _triggered(self, trigger: Dict[str, Any]) -> None:
        if self.busy:
            return
        project = trigger.get("project_id")
        self.preselect = project if isinstance(project, str) else None
        self.snap(settle_ms=300)  # let the click and the menu settle before the screen freezes

    # -- main loop
    def run(self) -> int:
        if self.args.once or self.args.no_tray:
            self.root.after(50, lambda: self.snap(self.args.delay))
        else:
            hotkey = parse_hotkey(self.args.hotkey or self.config.get("hotkey") or DEFAULT_HOTKEY)
            menu = [(MENU_SNAP, "Снять область"), (MENU_3, "Снять через 3 с"), (MENU_5, "Снять через 5 с"),
                    (MENU_10, "Снять через 10 с"), (MENU_AGAIN, "Повторить прошлую область"), (MENU_QUIT, "Выйти")]
            self.tray = winapi.HotkeyTray(hotkey, menu)
            problem = self.tray.start()
            if problem:
                print(problem, file=sys.stderr)
                self.tray.balloon("BuildBible", problem)
                if "занято" in problem:
                    self.tray.stop()
                    return 2
            threading.Thread(target=self._flush, daemon=True).start()
            threading.Thread(target=self._poll_triggers, daemon=True).start()
            print(f"Помощник снимков запущен: {self.args.hotkey or self.config.get('hotkey') or DEFAULT_HOTKEY}. "
                  "Снимок можно сделать и без клавиш: кнопкой «Снимок» в Студии или щелчком по значку в трее. "
                  "Выход — меню значка в трее или Ctrl+C.", flush=True)
        self.tick()
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            pass
        finally:
            if self.tray:
                self.tray.stop()
        return 0

    def tick(self) -> None:
        while True:
            try:
                self.ui.get_nowait()()
            except queue.Empty:
                break
        if self.tray:
            while True:
                try:
                    kind, value = self.tray.events.get_nowait()
                except queue.Empty:
                    break
                if kind == "snap":
                    self.snap()
                elif kind == "menu":
                    if value in (MENU_3, MENU_5, MENU_10):
                        self.snap({MENU_3: 3, MENU_5: 5, MENU_10: 10}[value])
                    elif value == MENU_SNAP:
                        self.snap()
                    elif value == MENU_AGAIN and self.last_region:
                        self.snap(fixed_region=self.last_region)
                    elif value == MENU_QUIT:
                        self.root.quit()
                        return
        if self.args.once and not self.busy and getattr(self, "_started_once", False):
            self.root.quit()
            return
        self.root.after(40, self.tick)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="buildbible-snip", description="BuildBible: снимок экрана с разметкой и контекстом в локальную Студию",
                                epilog="Горячая клавиша необязательна: снимок делает и кнопка «Снимок» в Студии, и щелчок по значку в трее.")
    p.add_argument("--hotkey", help=f"сочетание клавиш (по умолчанию {DEFAULT_HOTKEY}; запоминается в snip.json)")
    p.add_argument("--url", help=f"адрес локальной Студии (по умолчанию {client.DEFAULT_URL})")
    p.add_argument("--state-dir", help="каталог данных BuildBible (там токен помощника и очередь отправки)")
    p.add_argument("--once", action="store_true", help="сделать один снимок сразу и выйти (без горячей клавиши и трея)")
    p.add_argument("--no-tray", action="store_true", help="не ставить значок и горячую клавишу")
    p.add_argument("--delay", type=int, default=0, help="задержка перед снимком в секундах (с --once)")
    p.add_argument("--selftest", metavar="X,Y,W,H", help=argparse.SUPPRESS)
    p.add_argument("--note", default="Проверка помощника", help=argparse.SUPPRESS)
    p.add_argument("--project", help=argparse.SUPPRESS)
    p.add_argument("--editor-shot", help=argparse.SUPPRESS)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.hotkey:
        try:
            parse_hotkey(args.hotkey)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 2
    try:
        helper = Helper(args)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    except tk.TclError as exc:
        print(f"Нет экрана для окна помощника: {exc}", file=sys.stderr)
        return 2
    if args.hotkey and not (args.once or args.no_tray):
        helper.config["hotkey"] = args.hotkey
        helper._save_config()
    if args.selftest:
        from .selftest import drive
        drive(helper, args)
    return helper.run()
