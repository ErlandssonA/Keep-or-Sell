"""Compare one spot of a screenshot with item templates.

Matching is two-stage. Feature vectors rank every icon of a footprint in a
single matrix product; only the best few then get a full masked template
match, which is accurate but costs far more per icon.

All coordinates are at base scale (1920x1080 UI), where a w x h slot item
covers w * S + 1 by h * S + 1 pixels including its border.
"""

from functools import lru_cache
from typing import NamedTuple

import cv2
import numpy as np

from .grid import S, Size
from .icons import IconIndex, compose_icon, feature

TOP_K = 3  # best feature matches kept per footprint and orientation
MARGIN = 4  # pixels of slack around the expected item position


class Candidate(NamedTuple):
    """One icon placed at a cell, as the scanner considers it."""

    ws: int  # footprint on screen, in slots
    hs: int
    size: Size  # the icon's own footprint: (hs, ws) when rotated
    pos: int  # the icon is index.imgs[size][pos]
    rotated: bool


def turned(img: np.ndarray, rotated: bool) -> np.ndarray:
    """Undo the game's 90 degree turn of a rotated item, to compare it upright."""
    return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE) if rotated else img


def orientations(size: Size) -> tuple[bool, ...]:
    """A square item looks the same either way, so it is only tried upright."""
    return (False, True) if size[0] != size[1] else (False,)


def shortlist(
    img: np.ndarray, x: int, y: int, ws: int, hs: int, index: IconIndex
) -> list[tuple[float, Candidate]]:
    """The icons most similar by feature to a ws x hs item at x, y.

    Learned icons are ranked separately and get places of their own, so a
    capture from the player's game is never crowded out by stock icons.
    """
    w, h = ws * S + 1, hs * S + 1
    if x < 0 or y < 0 or y + h > img.shape[0] or x + w > img.shape[1]:
        return []
    crop = img[y : y + h, x : x + w]
    out = []
    for rotated in orientations((ws, hs)):
        size = (hs, ws) if rotated else (ws, hs)
        feats = index.feats.get(size)
        if feats is None:
            continue
        sims = feats @ feature(turned(crop, rotated), size)
        k = min(TOP_K, len(sims))
        best = set(np.argpartition(-sims, k - 1)[:k].tolist())
        learned = list(index.learned.get(size, {}).values())
        if learned:
            k = min(TOP_K, len(learned))
            best |= {learned[i] for i in np.argpartition(-sims[learned], k - 1)[:k]}
        for pos in best:
            out.append((float(sims[pos]), Candidate(ws, hs, size, int(pos), rotated)))
    return out


def similarity(
    img: np.ndarray, x: int, y: int, cand: Candidate, index: IconIndex
) -> float:
    """Feature similarity of a candidate at x, y; cheap, for ranking only."""
    crop = img[y : y + cand.hs * S + 1, x : x + cand.ws * S + 1]
    if crop.shape[:2] != (cand.hs * S + 1, cand.ws * S + 1):
        return -1.0
    return float(
        index.feats[cand.size][cand.pos]
        @ feature(turned(crop, cand.rotated), cand.size)
    )


@lru_cache
def _ignored(ws: int, hs: int, rotated: bool) -> np.ndarray:
    """Match mask that hides what the game draws over an icon.

    Strip sizes were tuned on labelled screenshots.
    """
    m = np.full((hs * S + 1, ws * S + 1), 255, np.uint8)
    m[:16] = 0  # the short name, or on Sell screens the price and its ruble sign
    m[-18:, :18] = 0  # weapon mod badge
    m[-14:, -24:] = 0  # stack count
    return turned(m, rotated)


@lru_cache
def empty_cells(ws: int, hs: int) -> np.ndarray:
    """What a ws x hs block of empty grid cells looks like."""
    return compose_icon(np.zeros((hs * S + 1, ws * S + 1, 4), np.uint8), "")


def match(
    img: np.ndarray,
    x: int,
    y: int,
    ws: int,
    hs: int,
    template: np.ndarray,
    rotated: bool,
) -> float:
    """Best masked template match score near x, y, from -1 to 1."""
    w, h = ws * S + 1, hs * S + 1
    x0, y0 = max(0, x - MARGIN), max(0, y - MARGIN)
    window = turned(img[y0 : y + h + MARGIN, x0 : x + w + MARGIN], rotated)
    if template.shape[0] > window.shape[0] or template.shape[1] > window.shape[1]:
        return -1.0
    # CCOEFF beat SQDIFF and CCORR on labelled screenshots (fewer false hits)
    scores = cv2.matchTemplate(
        window, template, cv2.TM_CCOEFF_NORMED, mask=_ignored(ws, hs, rotated)
    )
    return float(np.nan_to_num(scores, nan=-1, posinf=-1, neginf=-1).max())


def match_candidate(
    img: np.ndarray, x: int, y: int, cand: Candidate, index: IconIndex
) -> float:
    return match(
        img, x, y, cand.ws, cand.hs, index.imgs[cand.size][cand.pos], cand.rotated
    )
