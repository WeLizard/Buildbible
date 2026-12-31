"""Hidden driver for a manual check of the real overlay and editor without a person at the mouse.

``buildbible-snip --no-tray --selftest X,Y,W,H [--editor-shot out.png]`` takes a shot, drags the region
with synthetic mouse events, draws some markup, saves a picture of the editor window and sends.
Used once by the developer; it needs a display and a running Studio, and is not part of the daily use.
"""
from __future__ import annotations

from .geometry import to_image


def drive(helper, args) -> None:
    x, y, w, h = (int(v) for v in args.selftest.split(","))
    state = {"step": "start", "tries": 0}

    def event(widget, name, px, py):
        widget.event_generate(name, x=px, y=py)

    def step():
        state["tries"] += 1
        if state["tries"] > 400:
            print("selftest: gave up", flush=True)
            helper.root.quit()
            return
        overlay = getattr(helper, "overlay", None)
        editor = helper.editor
        if state["step"] == "start":
            state["step"] = "wait-overlay"
            helper.snap()
        elif state["step"] == "wait-overlay" and overlay is not None and not overlay.finished:
            origin = overlay.origin
            c = overlay.canvas
            x0, y0 = to_image((x, y, w, h), origin)[:2]
            event(c, "<Motion>", x0 + 5, y0 + 5)
            event(c, "<ButtonPress-1>", x0, y0)
            event(c, "<B1-Motion>", x0 + w // 2, y0 + h // 2)
            event(c, "<B1-Motion>", x0 + w, y0 + h)
            event(c, "<ButtonRelease-1>", x0 + w, y0 + h)
            state["step"] = "wait-editor"
        elif state["step"] == "wait-editor" and editor is not None:
            state["step"] = "draw"
            state["at"] = state["tries"] + 10
        elif state["step"] == "draw" and editor is not None and state["tries"] >= state["at"]:
            iw, ih = editor.image.size
            c = editor.canvas
            editor.tool.set("rect")  # one shape through real mouse events
            at = lambda fx, fy: tuple(int(v) for v in editor.to_canvas((iw * fx, ih * fy)))
            event(c, "<ButtonPress-1>", *at(0.1, 0.2))
            event(c, "<B1-Motion>", *at(0.4, 0.5))
            event(c, "<ButtonRelease-1>", *at(0.4, 0.5))
            editor._add({"type": "arrow", "x1": int(iw * 0.8), "y1": int(ih * 0.8), "x2": int(iw * 0.45), "y2": int(ih * 0.5)})
            editor._add({"type": "marker", "x": int(iw * 0.55), "y": int(ih * 0.1), "w": int(iw * 0.3), "h": int(ih * 0.12)})
            editor._add({"type": "text", "x": int(iw * 0.1), "y": int(ih * 0.6), "text": "тут съехал размер"})
            editor.note.insert(0, args.note)
            if args.project:
                names = [p["name"] for p in editor.projects]
                if args.project in names:
                    editor.project.current(names.index(args.project))
            state["step"] = "shot"
            state["at"] = state["tries"] + 10
        elif state["step"] == "shot" and editor is not None and state["tries"] >= state["at"]:
            if args.editor_shot:
                from PIL import ImageGrab
                win = editor.win
                win.update_idletasks()
                box = (win.winfo_rootx(), win.winfo_rooty(), win.winfo_rootx() + win.winfo_width(),
                       win.winfo_rooty() + win.winfo_height())
                ImageGrab.grab(bbox=box, all_screens=True).save(args.editor_shot)
                print(f"selftest: editor picture saved: {args.editor_shot}", flush=True)
            editor.win.event_generate("<Return>")
            state["step"] = "wait-close"
        elif state["step"] == "wait-close" and editor is None:
            print("selftest: sent", flush=True)
            helper.root.after(500, helper.root.quit)
            return
        elif state["step"] == "wait-close" and editor is not None and "Не отправлено" in str(editor.status.cget("text")):
            print("selftest:", editor.status.cget("text"), flush=True)
            helper.root.quit()
            return
        helper.root.after(100, step)

    helper.root.after(300, step)
