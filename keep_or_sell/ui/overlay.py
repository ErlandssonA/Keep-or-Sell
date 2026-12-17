"""The transparent, click-through window that labels items over the game.

It is a borderless topmost window covering the screen. One color is made
fully transparent, and the window passes all mouse input on to the game.
It only draws; it never reads from or writes to the game.
"""

import tkinter as tk

from .. import vision
from ..advisor import Action, Advice, label
from ..vision import Detection
from ..win32 import WIN, click_through
from .theme import ACTION_COLORS, BG, FONT

TRANSPARENT = "#010203"  # a color nothing else uses: drawn as see-through


class Overlay:
    def __init__(self, root: tk.Tk):
        self.window = tk.Toplevel(root)
        self.window.overrideredirect(True)  # no title bar or border
        self.window.attributes("-topmost", True)
        self.window.configure(bg=TRANSPARENT)
        if WIN:
            self.window.attributes("-transparentcolor", TRANSPARENT)
        self.canvas = tk.Canvas(self.window, bg=TRANSPARENT, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.window.withdraw()
        self.window.update_idletasks()  # the native window must exist first
        click_through(self.window)
        self.visible = False

    def show(
        self, width: int, height: int, dets: list[Detection], advice: list[Advice]
    ):
        """Outline and label every item, over a screen of width x height."""
        c = self.canvas
        c.delete("all")
        self.window.geometry(f"{width}x{height}+0+0")
        font = (FONT, max(7, round(7 * vision.scale_for(width, height))), "bold")
        for d, a in zip(dets, advice):
            if a.action == Action.MONEY:
                continue
            color = ACTION_COLORS[a.action]
            c.create_rectangle(
                d.x + 1, d.y + 1, d.x + d.w - 1, d.y + d.h - 1, outline=color, width=2
            )
            first, second = label(a)
            text = f"{first}\n{second[:14]}" if second else first
            t = c.create_text(
                d.x + 4, d.y + d.h - 3, text=text, anchor="sw", fill=color, font=font
            )
            # a dark plate behind the text keeps it readable on any icon
            x0, y0, x1, y1 = c.bbox(t)
            plate = c.create_rectangle(
                x0 - 2, y0 - 1, x1 + 2, y1 + 1, fill=BG, outline=""
            )
            c.tag_lower(plate, t)
        self.window.deiconify()
        self.window.lift()
        self.visible = True

    def hide(self):
        self.window.withdraw()
        self.visible = False
