"""The transparent, click-through window that labels items over the game.

It is a borderless topmost window covering the screen. One color is made
fully transparent, and the window passes all mouse input on to the game.
It only draws; it never reads from or writes to the game.
"""

import time
import tkinter as tk
from tkinter import font as tkfont

from .. import vision
from ..advisor import Action, Advice, label
from ..vision import Detection
from ..win32 import click_through
from .theme import ACTION_COLORS, BG, FIR, FONT, TEXT

TRANSPARENT = "#010203"  # a color nothing else uses: drawn as see-through
# Label text height in pixels at 1920x1080: normally, and at its smallest to
# fit an item. Both grow with the game's inventory on bigger screens.
TEXT_PX, MIN_TEXT_PX = 9.33, 8
SIGN_PX = 20  # likewise, for the sign at the top of the screen


class Overlay:
    def __init__(self, root: tk.Tk):
        self.window = tk.Toplevel(root)
        self.window.overrideredirect(True)  # no title bar or border
        self.window.attributes("-topmost", True)
        self.window.configure(bg=TRANSPARENT)
        self.window.attributes("-transparentcolor", TRANSPARENT)
        self.canvas = tk.Canvas(self.window, bg=TRANSPARENT, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.window.withdraw()
        click_through(self.window)
        self.visible = False
        self.hidden_at = 0.0  # when it was last taken off the screen
        self.fonts: dict[int, tkfont.Font] = {}  # by pixel size, made once

    def _font(self, px: int) -> tkfont.Font:
        if px not in self.fonts:
            # a negative size is in pixels; points would grow with Windows'
            # display scaling, while the game's items do not
            self.fonts[px] = tkfont.Font(
                self.canvas, family=FONT, size=-px, weight="bold"
            )
        return self.fonts[px]

    def _fit(
        self, lines: list[str], width: int, height: int, scale: float
    ) -> tuple[tkfont.Font, str]:
        """The font and text that fit lines into width x height pixels.

        The text shrinks first. At its smallest, lines too many are dropped
        and long ones cut, so the text is empty if nothing fits.
        """
        smallest = max(MIN_TEXT_PX, round(MIN_TEXT_PX * scale))
        for px in range(max(smallest, round(TEXT_PX * scale)), smallest - 1, -1):
            font = self._font(px)
            rows = height // font.metrics("linespace")
            if rows >= len(lines) and max(map(font.measure, lines)) <= width:
                return font, "\n".join(lines)
        return font, "\n".join(_cut(line, font, width) for line in lines[:rows])

    def show(
        self,
        width: int,
        height: int,
        dets: list[Detection],
        advice: list[Advice],
        corner: tuple[int, int] = (0, 0),
    ):
        """Outline and label every item, over a monitor of width x height.

        corner is the monitor's top left; negative left of or above the main one.
        """
        c = self.canvas
        c.delete("all")
        scale = vision.scale_for(width, height)
        for d, a in zip(dets, advice):
            if a.action == Action.MONEY:
                continue
            color = FIR if a.requires_fir else ACTION_COLORS[a.action]
            c.create_rectangle(
                d.x + 1, d.y + 1, d.x + d.w - 1, d.y + d.h - 1, outline=color, width=2
            )
            lines = [line for line in label(a) if line]
            font, text = self._fit(lines, d.w - 8, d.h - 6, scale)
            if not text:
                continue
            t = c.create_text(
                d.x + 4, d.y + d.h - 3, text=text, anchor="sw", fill=color, font=font
            )
            self._plate(t, 2, 1)
        self._appear(width, height, corner)

    def show_scanning(self, width: int, height: int, corner: tuple[int, int] = (0, 0)):
        """Say at the top of a monitor that it is being scanned."""
        self.canvas.delete("all")
        scale = vision.scale_for(width, height)
        t = self.canvas.create_text(
            width // 2,
            round(60 * scale),  # below the game's tabs
            text="Scanning...",
            fill=TEXT,
            font=self._font(round(SIGN_PX * scale)),
        )
        self._plate(t, round(14 * scale), round(6 * scale))
        self._appear(width, height, corner)

    def _plate(self, text: int, dx: int, dy: int):
        """A dark plate behind a text keeps it readable on anything."""
        x0, y0, x1, y1 = self.canvas.bbox(text)
        plate = self.canvas.create_rectangle(
            x0 - dx, y0 - dy, x1 + dx, y1 + dy, fill=BG, outline=""
        )
        self.canvas.tag_lower(plate, text)

    def _appear(self, width: int, height: int, corner: tuple[int, int]):
        self.window.geometry(f"{width}x{height}+{corner[0]}+{corner[1]}")
        self.window.deiconify()
        self.window.lift()
        self.visible = True

    def hide(self):
        if self.visible:
            self.hidden_at = time.monotonic()
        self.window.withdraw()
        self.visible = False


def _cut(text: str, font: tkfont.Font, width: int) -> str:
    """text, or as much of it as fits in width pixels with "..." after it."""
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "...") > width:
        text = text[:-1].rstrip()
    return text and text + "..."
