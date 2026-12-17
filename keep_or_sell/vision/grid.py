"""Find inventory grids in a screenshot from the lines between their cells.

Works on a screenshot scaled to 1920x1080 UI size, where every cell is S
pixels apart. A grid is a lattice of 1-2 px lines at that pitch, so lines
are found first and then grouped by their spacing. This is RatEye's
approach (RatScanner's vision library), applied to whole grids.
"""

from itertools import pairwise

import cv2
import numpy as np

S = 63  # slot pitch in pixels at 1920x1080, in screenshots and icons alike
STASH_COLS = 10  # the stash is the rightmost grid this many cells wide

Size = tuple[int, int]  # a footprint in slots: (width, height)
Span = tuple[int, int]  # one cell's (start, end) pixels along an axis


def scale_for(width: int, height: int) -> float:
    """Inventory UI scale for a screen size; 1.0 at 1920x1080.

    The UI scales with the smaller ratio, so ultrawide screens follow height.
    """
    return min(width / 1920, height / 1080)


def slots(width: int, height: int) -> Size | None:
    """Footprint of an image that is exactly grid sized, else None."""
    w, h = round((width - 1) / S), round((height - 1) / S)
    if w < 1 or h < 1 or (width, height) != (w * S + 1, h * S + 1):
        return None
    return w, h


def line_masks(img: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Masks of horizontal and vertical grid lines.

    A grid line is a thin ridge, brighter than the pixels on both sides.
    RatEye's color test is added because a few borders are not brighter than
    the item behind them. Morphology then keeps only long straight runs.
    """
    contrast = 10
    v = img.max(axis=2).astype(np.int16)
    p = np.pad(v, 2, mode="edge")
    center = p[2:-2, 2:-2]

    def ridge(a1, b1, a2, b2):
        # brighter than both neighbors at distance 1, or both at distance 2
        r = ((center - np.maximum(a1, b1)) > contrast) | (
            (center - np.maximum(a2, b2)) > contrast
        )
        return r.astype(np.uint8) * 255

    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV_FULL)
    line_color = cv2.inRange(hsv, (100, 15, 63), (146, 46, 96))
    horiz = ridge(p[1:-3, 2:-2], p[3:-1, 2:-2], p[:-4, 2:-2], p[4:, 2:-2]) | line_color
    vert = ridge(p[2:-2, 1:-3], p[2:-2, 3:-1], p[2:-2, :-4], p[2:-2, 4:]) | line_color

    def straight(mask, horizontal):
        def kernel(n):
            return np.ones((1, n) if horizontal else (n, 1), np.uint8)

        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel(5))  # bridge gaps
        return cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel(int(S * 0.6)))

    return straight(horiz, True), straight(vert, False)


def _line_positions(profile: np.ndarray, offset: int) -> list[tuple[int, float]]:
    """(position, strength) of lines in a projection profile.

    A 2 px line is counted once, at its stronger pixel.
    """
    groups: list[list[int]] = []
    for i in np.flatnonzero(profile >= S * 0.5):
        if groups and i - groups[-1][-1] <= 2:
            groups[-1].append(i)
        else:
            groups.append([i])
    return [
        (offset + g[int(np.argmax(profile[g]))], float(profile[g].max()))
        for g in groups
    ]


def _lattices(lines: list[tuple[int, float]]) -> list[list[Span]]:
    """Group lines into lattices of cells, strongest lattice first.

    Lines belong together when their spacing is a multiple of S. Small
    containers draw 64-65 px cells, so a few pixels of drift are allowed,
    and a gap of k cells is split evenly into k spans.
    """
    out = []
    left = sorted(lines)
    while len(left) >= 2:
        best, best_strength = [], 0.0
        for p, _ in left:
            group = [(q, w) for q, w in left if min((q - p) % S, (p - q) % S) <= 3]
            strength = sum(w for _, w in group)
            if strength > best_strength:
                best, best_strength = group, strength
        if len(best) < 2:
            break
        merged: list[tuple[int, float]] = []  # one line per near-duplicate
        for q, w in sorted(best):
            if merged and q - merged[-1][0] < S / 2:
                if w > merged[-1][1]:
                    merged[-1] = (q, w)
            else:
                merged.append((q, w))
        spans = []
        for a, b in pairwise(q for q, _ in merged):
            k = round((b - a) / S)
            spans += [
                (round(a + (b - a) * i / k), round(a + (b - a) * (i + 1) / k))
                for i in range(k)
            ]
        if spans:
            out.append(spans)
        left = [line for line in left if line not in best]
    return out


def find_grids(img: np.ndarray, masks=None) -> list[tuple[list[Span], list[Span]]]:
    """Every inventory grid as (column spans, row spans), at base scale.

    masks are line_masks(img), if the caller already has them.
    """
    h, v = masks or line_masks(img)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(h | v, connectivity=8)
    grids = []
    for i in range(1, n):
        x, y, w, hh, _ = stats[i]
        if w < S - 5 or hh < S - 5:
            continue  # too small to hold a cell
        part = labels[y : y + hh, x : x + w] == i
        col_profile = ((v[y : y + hh, x : x + w] > 0) & part).sum(0)
        row_profile = ((h[y : y + hh, x : x + w] > 0) & part).sum(1)
        cols = _lattices(_line_positions(col_profile, x))
        rows = _lattices(_line_positions(row_profile, y))
        grids += [(c, r) for c in cols for r in rows]
    return grids


def stash_only(grids: list) -> list:
    """Keep the stash and containers opened over it; drop gear and traders.

    The stash is the rightmost grid STASH_COLS cells wide. A trader's
    showcase is as wide but sits left of it. Without a stash, keep all.
    """
    wide = [g for g in grids if len(g[0]) >= STASH_COLS]
    if not wide:
        return grids
    cols, rows = max(wide, key=lambda g: g[0][0][0])
    x0, x1, y0, y1 = cols[0][0], cols[-1][1], rows[0][0], rows[-1][1]
    return [
        (c, r)
        for c, r in grids
        if x0 <= (c[0][0] + c[-1][1]) / 2 <= x1 and y0 <= (r[0][0] + r[-1][1]) / 2 <= y1
    ]


def cell_edges(h: np.ndarray, v: np.ndarray, cols: list[Span], rows: list[Span]):
    """How much of each cell side is a drawn line, from 0 to 1.

    An item covers the grid lines inside it, so a missing line means the
    same item continues into the next cell. tops[r][c] is the top side of
    cell (r, c), with r == len(rows) for the grid's bottom edge; lefts[r][c]
    is the left side, with c == len(cols) for the right edge.
    """
    ys = [a for a, _ in rows] + [rows[-1][1]]
    xs = [a for a, _ in cols] + [cols[-1][1]]

    def drawn(line: np.ndarray) -> float:
        return (line > 0).mean()

    # 2 px either side of the expected line, 4 px in from the corners
    tops = np.array(
        [
            [
                drawn(h[max(0, y - 2) : min(h.shape[0], y + 3), a + 4 : b - 4].max(0))
                for a, b in cols
            ]
            for y in ys
        ]
    )
    lefts = np.array(
        [
            [
                drawn(v[a + 4 : b - 4, max(0, x - 2) : min(v.shape[1], x + 3)].max(1))
                for x in xs
            ]
            for a, b in rows
        ]
    )
    return tops, lefts
