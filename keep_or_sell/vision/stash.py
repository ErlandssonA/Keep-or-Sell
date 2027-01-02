"""Where in the stash a screenshot is, so scans of different parts line up.

Measures the rows on screen and the scrollbar, and reads the names in the
row that the bottom edge cuts off: after a normal scroll that row is one of
the few that the next scan shows too.
"""

from dataclasses import dataclass
from statistics import median

import cv2
import numpy as np

from .grid import STASH_COLS, S, find_grids, line_masks, scale_for, stash_only
from .icons import IconIndex
from .matcher import orientations
from .scanner import Detection
from .text import NAME_BOX, items_named, norm_name, read_cells

CUT = 0.1  # a row with less than this share cut off counts as fully shown
BAR = (2, 12)  # the scrollbar is this far right of the stash
BAR_LIGHT = 130  # its thumb is lighter than this, all around it is darker
BAR_MIN = 40  # a shorter light spot is not the thumb


@dataclass
class Stash:
    """The part of the stash on screen. Rows are counted from its first full one."""

    left: float  # its left edge in screen pixels, like the next three
    thumb: float  # length of the scrollbar's thumb
    first: float  # top of the first full row
    cell: float  # cell size
    rows: int  # how many are fully shown
    above: float  # how far the view starts below the top of row 0, in rows
    height: float  # of the view, in rows
    scroll: float  # rows above the view by the scrollbar; up to 1/5 too low
    # (item id, column, width, height) in the row cut off at the bottom, which
    # is row number rows. Every item a name there fits is listed.
    cut: list[tuple[str, int, int, int]]


def read_stash(
    screen: np.ndarray, index: IconIndex, dets: list[Detection]
) -> Stash | None:
    """The stash part on a scanned BGR screenshot; dets are its items.

    None if it is not certain: no item names (a trader's Sell screen), no
    scrollbar, or a container open over the stash.
    """
    named = [d for d in dets if d.by_name]
    if not named:
        return None
    scale = scale_for(screen.shape[1], screen.shape[0])
    img = cv2.resize(
        screen, None, fx=1 / scale, fy=1 / scale, interpolation=cv2.INTER_AREA
    )
    masks = line_masks(img)
    grids = find_grids(img, masks)
    stash = [g for g in stash_only(grids) if len(g[0]) == STASH_COLS]
    if not stash:
        return None
    cols = stash[0][0]
    left, right = cols[0][0], cols[-1][1]
    top = min(rows[0][0] for _, rows in stash)
    bottom = max(rows[-1][1] for _, rows in stash)
    for c, r in grids:
        over = c[0][0] < right - 3 and c[-1][1] > left + 3
        over = over and r[0][0] < bottom and r[-1][1] > top
        if over and (len(c) != STASH_COLS or abs(c[0][0] - left) > 3):
            return None  # a container's grid

    # the left border runs along the whole view, also where rows are cut off
    for y0, y1 in _runs(masks[1][:, max(0, left - 3) : left + 4].max(1) > 0):
        if y0 < bottom and y1 > top:
            top, bottom = min(top, y0), max(bottom, y1)
    bar = img[top:bottom, right + BAR[0] : right + BAR[1]].max(2)
    if not bar.shape[1]:
        return None
    light = (bar > BAR_LIGHT).sum(1) >= 3
    thumbs = [(a, b) for a, b in _runs(light) if b - a >= BAR_MIN]
    if len(thumbs) != 1:
        return None
    thumb_top, thumb = thumbs[0][0], thumbs[0][1] - thumbs[0][0]

    # items can be off by a few pixels, so the rows are where most items are
    ys = [d.y / scale for d in named]
    near = median(ys)
    first = near + median((y - near + S / 2) % S - S / 2 for y in ys)
    first = top + (first - top + CUT * S) % S - CUT * S
    rows = int((bottom - first) / S + CUT)
    height = (bottom - top) / S
    return Stash(
        left * scale,
        thumb * scale,
        first * scale,
        S * scale,
        rows,
        (top - first) / S,
        height,
        thumb_top / thumb * height,
        _cut_names(screen, scale, cols, first + rows * S, bottom, index),
    )


def _cut_names(screen, scale, cols, y, bottom, index) -> list:
    """What the names in the row at y can stand for, if they are in view."""
    if bottom - y < NAME_BOX[3]:
        return []
    texts = read_cells(screen, cols, [(round(y), round(y) + S)], scale, NAME_BOX)[0]
    return sorted(
        {
            (index.ids[size][pos], c - w + 1, w, h)
            for c, text in enumerate(texts)
            for size, pos in items_named(index, norm_name(text), False)
            for w, h in (
                size[::-1] if turned else size for turned in orientations(size)
            )
            if c - w + 1 >= 0
        }
    )


def _runs(line: np.ndarray) -> list[tuple[int, int]]:
    """(start, end) of every stretch of true values."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], line.astype(np.int8), [0]))))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))
