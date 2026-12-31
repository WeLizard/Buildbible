"""BuildBible screenshot helper (I.5): a global hotkey, a region, markup, context, delivery to the local Studio.

The logic (region math, hotkey parsing, context, payload, markup rendering, delivery) is plain Python
and works without a display. Only ``app`` (the overlay and editor, tkinter) and ``winapi`` need Windows
and a screen. Install the one dependency with ``pip install buildbible[snip]`` (Pillow).
"""
