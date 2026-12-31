"""The look of the snapshot window: the Studio's drawing sheet (dark Prussian blue, tracing-paper text).

Colours mirror the tokens in ``web/studio.css``; the window should read as a piece of the Studio, not
as a default Tk dialog. ttk's «clam» theme is the base because it lets every colour be set.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

INK_DEEP = "#0b1722"
INK = "#0f1e2b"
SHEET = "#15283a"
SHEET_UP = "#1c3349"
HOVER = "#24405a"
LINE = "#2e4a62"
LINE_STRONG = "#5b7c98"
PAPER = "#e9eff4"
GRAPHITE = "#94aabd"
DIM = "#6f879b"
SIGNAL = "#f2a93b"
STOP = "#ea6a52"
LINK = "#8cc4ef"

UI = "Bahnschrift"
TEXT = "Segoe UI"

WARN, ERROR, QUIET = SIGNAL, STOP, GRAPHITE  # status line colours
_ICONS: list = []


def _camera_icon(size: int):
    """The helper's sign: a white camera on the Studio's blue rounded square, drawn at ``size`` pixels."""
    from PIL import Image, ImageDraw
    k = 4  # draw big, shrink smooth
    big = size * k
    u = big / 32
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((0, 0, big - 1, big - 1), radius=round(7 * u), fill="#3b82f6")
    white, line = "white", max(1, round(2.0 * u))
    d.rounded_rectangle((11.5 * u, 7.5 * u, 20.5 * u, 11.5 * u), radius=round(1.5 * u), fill=white)  # the top bump
    d.rounded_rectangle((5.5 * u, 10 * u, 26.5 * u, 24.5 * u), radius=round(3 * u), outline=white, width=line)
    d.ellipse((11 * u, 12 * u, 21 * u, 22 * u), outline=white, width=line)  # the lens
    d.ellipse((22 * u, 12.3 * u, 24.2 * u, 14.5 * u), fill=white)  # the flash
    return image.resize((size, size), Image.Resampling.LANCZOS)


def set_window_icon(root: tk.Tk) -> None:
    """Every window of the helper shows a camera instead of Tk's feather."""
    try:
        from PIL import ImageTk
        icons = [ImageTk.PhotoImage(_camera_icon(s), master=root) for s in (64, 32, 16)]
        root.iconphoto(True, *icons)
        _ICONS[:] = icons  # keep the pictures alive
    except Exception:  # an icon is decoration; the helper works without it
        pass


def apply(root: tk.Misc) -> ttk.Style:
    """Style every ttk widget of the helper once, right after the Tk root is made."""
    if isinstance(root, tk.Tk):
        set_window_icon(root)
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        return style
    base = {"background": INK, "foreground": PAPER, "bordercolor": LINE, "lightcolor": INK, "darkcolor": INK,
            "troughcolor": INK_DEEP, "focuscolor": LINK, "font": (TEXT, 10)}
    style.configure(".", **base)
    style.configure("TFrame", background=INK)
    style.configure("Bar.TFrame", background=SHEET)
    style.configure("Rule.TFrame", background=LINE)
    style.configure("TLabel", background=INK, foreground=PAPER)
    style.configure("Bar.TLabel", background=SHEET, foreground=GRAPHITE, font=(UI, 9))
    style.configure("Caption.TLabel", background=INK, foreground=GRAPHITE, font=(UI, 9))
    style.configure("Status.TLabel", background=INK, foreground=GRAPHITE, font=(TEXT, 9))

    # tools: a flat segmented strip; the chosen one is lifted and underlined by its border
    style.configure("Tool.Toolbutton", background=SHEET, foreground=GRAPHITE, font=(UI, 10), padding=(12, 6),
                    borderwidth=1, bordercolor=SHEET, lightcolor=SHEET, darkcolor=SHEET, focuscolor=SHEET)
    style.map("Tool.Toolbutton",
              background=[("selected", SHEET_UP), ("active", HOVER)],
              foreground=[("selected", PAPER), ("active", PAPER)],
              bordercolor=[("selected", LINE_STRONG)],
              lightcolor=[("selected", SHEET_UP), ("active", HOVER)],
              darkcolor=[("selected", SHEET_UP), ("active", HOVER)])

    # buttons: ghost by default, the one main action is tracing paper on ink like the Studio's main button
    style.configure("TButton", background=INK, foreground=PAPER, font=(UI, 10), padding=(14, 6), borderwidth=1,
                    bordercolor=LINE, lightcolor=INK, darkcolor=INK, focuscolor=INK)
    style.map("TButton", background=[("disabled", INK), ("pressed", SHEET_UP), ("active", SHEET)],
              foreground=[("disabled", DIM)], bordercolor=[("active", LINE_STRONG)],
              lightcolor=[("active", SHEET)], darkcolor=[("active", SHEET)])
    style.configure("Bar.TButton", background=SHEET, bordercolor=SHEET, lightcolor=SHEET, darkcolor=SHEET,
                    foreground=GRAPHITE, padding=(10, 6), focuscolor=SHEET)
    style.map("Bar.TButton", background=[("pressed", SHEET_UP), ("active", HOVER)],
              foreground=[("active", PAPER)], bordercolor=[("active", HOVER)],
              lightcolor=[("active", HOVER)], darkcolor=[("active", HOVER)])
    style.configure("Main.TButton", background=PAPER, foreground=INK, bordercolor=PAPER, lightcolor=PAPER,
                    darkcolor=PAPER, focuscolor=PAPER, font=(UI, 10, "bold"), padding=(18, 6))
    style.map("Main.TButton", background=[("disabled", LINE), ("pressed", "#c3d1dd"), ("active", "#ffffff")],
              foreground=[("disabled", GRAPHITE)], bordercolor=[("disabled", LINE), ("active", "#ffffff")],
              lightcolor=[("active", "#ffffff")], darkcolor=[("active", "#ffffff")])

    # fields: deep ink wells with a drafting-line frame; the focused one gets the link colour
    field = {"fieldbackground": INK_DEEP, "foreground": PAPER, "insertcolor": PAPER, "bordercolor": LINE,
             "lightcolor": INK_DEEP, "darkcolor": INK_DEEP, "padding": (8, 5), "selectbackground": HOVER,
             "selectforeground": PAPER}
    style.configure("TEntry", **field)
    style.map("TEntry", bordercolor=[("focus", LINK)], lightcolor=[("focus", INK_DEEP)])
    style.configure("TCombobox", **field, background=INK_DEEP, arrowcolor=GRAPHITE, arrowsize=12)
    style.map("TCombobox", fieldbackground=[("readonly", INK_DEEP)], foreground=[("readonly", PAPER)],
              background=[("active", SHEET), ("readonly", INK_DEEP)], bordercolor=[("focus", LINK), ("active", LINE_STRONG)],
              arrowcolor=[("active", PAPER)], selectbackground=[("readonly", INK_DEEP)],
              selectforeground=[("readonly", PAPER)])
    root.option_add("*TCombobox*Listbox.background", SHEET)
    root.option_add("*TCombobox*Listbox.foreground", PAPER)
    root.option_add("*TCombobox*Listbox.selectBackground", SHEET_UP)
    root.option_add("*TCombobox*Listbox.selectForeground", PAPER)
    root.option_add("*TCombobox*Listbox.font", (TEXT, 10))
    root.option_add("*TCombobox*Listbox.borderWidth", 0)

    style.configure("TCheckbutton", background=INK, foreground=GRAPHITE, font=(TEXT, 10), focuscolor=INK,
                    indicatorbackground=INK_DEEP, indicatorforeground=PAPER, indicatormargin=(0, 0, 6, 0),
                    upperbordercolor=LINE_STRONG, lowerbordercolor=LINE_STRONG, indicatorsize=14)
    style.map("TCheckbutton", background=[("active", INK)], foreground=[("selected", PAPER), ("active", PAPER)],
              indicatorbackground=[("selected", INK_DEEP), ("active", SHEET)])
    return style
