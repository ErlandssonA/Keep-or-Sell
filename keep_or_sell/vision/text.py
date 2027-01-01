"""Read the text the game prints on items: short names, prices, stack sizes.

The stash and Character screens print each item's short name in its top
right corner. A trader's Sell screen prints the price there instead (top
left) and the stack size bottom right. Recognition runs fully offline with
RapidOCR's text recognizer, batched over one small strip per cell.
"""

from __future__ import annotations

import logging
import re
import threading
from difflib import SequenceMatcher
from typing import TYPE_CHECKING

import numpy as np

from .grid import S

if TYPE_CHECKING:
    from .icons import IconIndex

MIN_CONFIDENCE = 0.8  # weaker reads are treated as no text at all
NAME_BOX = (1, 1, S, 16)  # (x0, y0, x1, y1) within a cell: the top label row
COUNT_BOX = (S - 30, S - 14, S - 1, S - 1)  # bottom right: the stack size
SAME_NAME = 0.5  # misread names were 0.6 alike or more, wrong items below 0.45
STACK_CONFIDENCE = 0.9  # a wrong stack size is worse than none
# The recognizer pads strips to this width. Stack sizes are short: padded less
# they read over twice as fast, and no worse.
WIDTH, STACK_WIDTH = 320, 160
_STACK = re.compile(r"[1-9][0-9]{0,2}")
# A trader price such as "₽3840"; the ruble sign often reads as a letter.
_PRICE = re.compile(r"\D{0,2}(\d{2,})")
_LOOKALIKES = str.maketrans("OIL", "011")  # the game font's ambiguous glyphs

log = logging.getLogger(__name__)
# Guards loading, and running: the ONNX session is not documented thread-safe,
# and a hotkey scan can start while an earlier one is still reading.
_lock = threading.Lock()
_recognizer = None  # None: not loaded yet, False: unavailable


def norm_name(s: str) -> str:
    """A short name reduced for comparison: no spaces or punctuation, and
    letters the OCR confuses with digits folded together."""
    return re.sub(r"[^0-9A-Z]", "", s.upper()).translate(_LOOKALIKES)


def load_reader():
    """The text recognizer, loaded once; False if OCR can not run here."""
    global _recognizer
    with _lock:
        if _recognizer is None:
            try:
                from rapidocr import RapidOCR

                # shortcut: a private loader, to batch-recognize strips without
                # text detection; rapidocr is pinned <4, recheck on upgrade
                engine = RapidOCR(params={"Global.log_level": "warning"})
                _recognizer = engine._load_rec_model()
            except Exception:
                log.exception("Text recognition unavailable; matching icons only")
                _recognizer = False
    return _recognizer


def _read_cells(
    screen,
    cols,
    rows,
    scale,
    box,
    only=None,
    confidence=MIN_CONFIDENCE,
    width=WIDTH,
) -> list[list[str]]:
    """Text in the same box of every cell, as texts[row][col]; "" if none.

    only limits it to these (row, col) cells.

    cols and rows are cell spans at base scale; screen is full resolution,
    so the text is read sharp rather than from the downscaled image.
    """
    from rapidocr.ch_ppocr_rec.typings import TextRecInput

    texts = [[""] * len(cols) for _ in rows]
    recognize = load_reader()
    if not recognize:
        return texts
    bx0, by0, bx1, by1 = box
    strips, cells = [], []
    for r, (y, _) in enumerate(rows):
        y0, y1 = round((y + by0) * scale), round((y + by1) * scale)
        for c, (x, _) in enumerate(cols):
            if only is not None and (r, c) not in only:
                continue
            x0, x1 = round((x + bx0) * scale), round((x + bx1) * scale)
            strip = screen[y0:y1, x0:x1]
            if strip.size and strip.max() > 150:  # game text is light; skip blanks
                strips.append(strip)
                cells.append((r, c))
    if strips:
        with _lock:
            recognize.rec_image_shape = [3, 48, width]
            out = recognize(TextRecInput(img=strips))
        for (r, c), text, score in zip(cells, out.txts, out.scores):
            if score >= confidence:
                texts[r][c] = text.replace(" ", "")
    return texts


def read_labels(screen: np.ndarray, cols, rows, scale: float):
    """(names, prices, counts) per cell, each indexed [row][col].

    Which screen this is follows from the top labels: mostly prices means a
    trader's Sell screen, which has no names; otherwise prices and counts
    are None. A count is 1 where no stack size is printed.
    """
    top = _read_cells(screen, cols, rows, scale, NAME_BOX)
    prices = [
        [int(m[1]) if (m := _PRICE.fullmatch(t)) else 0 for t in row] for row in top
    ]
    n_texts = sum(bool(t) for row in top for t in row)
    n_prices = sum(bool(p) for row in prices for p in row)
    if n_prices * 2 < n_texts:
        return [[norm_name(t) for t in row] for row in top], None, None
    names = [[""] * len(cols) for _ in rows]
    bottom = _read_cells(screen, cols, rows, scale, COUNT_BOX)
    counts = [[int(t) if t.isdigit() and int(t) else 1 for t in row] for row in bottom]
    return names, prices, counts


def read_stacks(screen: np.ndarray, cols, rows, scale: float, cells) -> dict:
    """Stack sizes by (row, col), for those of cells where one is certain."""
    texts = _read_cells(
        screen, cols, rows, scale, COUNT_BOX, cells, STACK_CONFIDENCE, STACK_WIDTH
    )
    return {(r, c): int(t) for r, c in cells if _STACK.fullmatch(t := texts[r][c])}


def items_named(index: IconIndex, text: str, wide: bool) -> list:
    """Icons, as (size, pos), whose short name matches a name read on screen.

    The game cuts a long name to the item's width, so a cut name is a prefix
    of the real one. On an item wider than one cell the name spans several
    cells and one cell may hold any part of it. Short fragments are ignored:
    they would match too many items.
    """
    if not text:
        return []
    exact = index.by_name.get(text)
    if exact is not None:
        return exact
    if len(text) < (3 if wide else 5):
        return []
    return [
        icon
        for name, icons in index.by_name.items()
        if (text in name if wide else name.startswith(text))
        for icon in icons
    ]


def other_name(text: str, name: str, wide: bool) -> bool:
    """Whether the text read on an item is too different to be its name.

    Like in items_named, the name can be cut, and a wide item's cell can hold
    any part of it. Short fragments say nothing.
    """
    if len(text) < 3 or not name:
        return False
    starts = range(max(1, len(name) - len(text) + 1)) if wide else (0,)
    return all(
        SequenceMatcher(None, text, name[i : i + len(text)]).ratio() < SAME_NAME
        for i in starts
    )
