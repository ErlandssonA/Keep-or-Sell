"""Find every item in the stash of a screenshot.

Each grid is walked cell by cell, top left to bottom right. A free cell is
taken as the top left corner of an item, and candidates for that item come
from three sources:

- icons: the icons that look most similar, for every footprint that fits;
- names: icons whose short name was read in the item's top right cell;
- prices: on a trader's Sell screen, items the trader buys for the price
  shown on it.

All candidates get a full template match, and the evidence decides: a read
name wins, and a name that fits no item rules out all but dogtags, which show
a player's name. Then comes a fitting price or an icon learned from the
player's game, and only then a strong icon match alone. The chosen item's cells
are marked taken, so the cells it covers are not tried again.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .grid import S, Span, cell_edges, find_grids, line_masks, scale_for, stash_only
from .icons import IconIndex
from .matcher import (
    Candidate,
    empty_cells,
    match,
    match_candidate,
    orientations,
    shortlist,
    similarity,
    turned,
)
from .text import items_named, other_name, read_labels, read_stacks

MAX_SLOTS = 6  # largest item side tried; bigger items are rare loot
VERIFY = 6  # candidates per source that get a full template match
ICON_MIN = 0.75  # needed by an icon match with no other evidence
NAME_MIN = 0.15  # needed when the item's name was read; the name is the proof
PRICE_MIN = 0.55  # needed when the trader's price fits the item
LEARNED_MIN = 0.6  # needed against an icon learned from the player's game
PRICE_TIE = 0.15  # a fitting price outweighs an icon match better by up to this
EMPTY_GAP = 0.12  # an item must match this much better than empty cells
# tarkov.dev's largest stack can be behind the game: 70 for 9x39, which has 80
STACK_SLACK = 1.5
LABEL_H = 16  # height of the row with an item's name or price
TEXT_MIN = 150  # text is lighter; dimmed items reached 99
EDGE_DRAWN = 0.85  # a cell side at least this drawn is a grid line
EDGE_MISSING = 0.15  # one at most this drawn is covered by an item

# OpenCV releases the GIL in matchTemplate, so threads give real parallelism. Its
# own threads only get in the way: a single match is too small to split up.
_pool = ThreadPoolExecutor(4)
cv2.setNumThreads(1)
_checkmark = cv2.imread(
    str(Path(__file__).parents[1] / "assets" / "check.png"), cv2.IMREAD_GRAYSCALE
)


@dataclass
class Detection:
    item_id: str
    x: int  # screen pixels
    y: int
    w: int
    h: int
    score: float
    rotated: bool
    fir: bool | None = None  # found-in-raid checkmark; None if unsure
    by_name: bool = False  # identified by its name, not only its icon
    count: int = 1  # stack size; 1 if it can't be read for certain


@dataclass
class _Grid:
    """One grid being scanned: its cells and what was read in each.

    All arrays are indexed [row, col]. Labels give items away: a known short
    name sits in an item's top right cell, a price in its top left one.
    """

    cols: list[Span]
    rows: list[Span]
    names: list[list[str]]
    prices: list[list[int]] | None  # only on a trader's Sell screen
    counts: list[list[int]] | None  # stack sizes, likewise
    labelled: np.ndarray  # a known short name was read here
    priced: np.ndarray  # a price was read here
    tops: np.ndarray  # see cell_edges
    lefts: np.ndarray
    taken: np.ndarray  # covered by an item already found

    @classmethod
    def read(cls, screen, scale, cols, rows, masks, index: IconIndex, seen) -> "_Grid":
        tops, lefts = cell_edges(*masks, cols, rows)
        # a name's cell is the top right one of its item: fits needs both sides
        corners = (tops[:-1] >= EDGE_MISSING) & (lefts[:, 1:] >= EDGE_MISSING)
        outlined = set(zip(*np.nonzero(corners)))
        names, prices, counts = read_labels(screen, cols, rows, scale, outlined, seen)
        labelled = np.array([[n in index.by_name for n in row] for row in names])
        priced = np.array(prices, bool) if prices else np.zeros_like(labelled)
        taken = np.zeros((len(rows), len(cols)), bool)
        return cls(
            cols, rows, names, prices, counts, labelled, priced, tops, lefts, taken
        )

    @property
    def sell_screen(self) -> bool:
        return self.prices is not None

    def fits(self, r: int, c: int, ws: int, hs: int) -> bool:
        """Whether a ws x hs item can start at cell (r, c).

        It must be free and inside the grid, hold no other item's label, hide
        the grid lines inside it and, where outlines are visible, be outlined
        all around.
        """
        n_rows, n_cols = self.taken.shape
        if r < 0 or c < 0 or ws < 1 or hs < 1 or r + hs > n_rows or c + ws > n_cols:
            return False
        if self.taken[r : r + hs, c : c + ws].any():
            return False
        # only the top right cell may hold this item's name
        if (
            self.labelled[r + 1 : r + hs, c : c + ws].any()
            or self.labelled[r, c : c + ws - 1].any()
        ):
            return False
        # only the top left cell may hold its price
        if self.priced[r : r + hs, c : c + ws].sum() > self.priced[r, c]:
            return False
        inner_lines = (self.tops[r + 1 : r + hs, c : c + ws] > EDGE_DRAWN).any() or (
            self.lefts[r : r + hs, c + 1 : c + ws] > EDGE_DRAWN
        ).any()
        if inner_lines:
            return False
        if self.sell_screen:  # outlines are too faint there to rely on
            return True
        open_sides = (self.tops[[r, r + hs], c : c + ws] < EDGE_MISSING).any() or (
            self.lefts[r : r + hs, [c, c + ws]] < EDGE_MISSING
        ).any()
        return not open_sides


def scan(
    screen: np.ndarray,
    index: IconIndex,
    scale: float | None = None,
    threshold: float = ICON_MIN,
) -> list[Detection]:
    """Detect all items in the stash of a BGR screenshot.

    scale is the inventory UI scale, derived from the screen size if None.
    Detections are in screen pixels.
    """
    if scale is None:
        scale = scale_for(screen.shape[1], screen.shape[0])
    img = screen
    if abs(scale - 1) > 0.01:
        img = cv2.resize(
            screen, None, fx=1 / scale, fy=1 / scale, interpolation=cv2.INTER_AREA
        )
    # footprints with icons, in either orientation
    sizes = set(index.feats) | {(h, w) for w, h in index.feats}
    masks = line_masks(img)
    found = []
    seen = {}  # names read so far, see read_labels
    for cols, rows in stash_only(find_grids(img, masks)):
        grid = _Grid.read(screen, scale, cols, rows, masks, index, seen)
        stacks = {}  # items that stack, by their bottom right cell
        for r in range(len(rows)):
            for c in range(len(cols)):
                if grid.taken[r, c]:
                    continue
                pick = _identify(img, grid, r, c, index, sizes, threshold)
                if pick is None:
                    continue
                score, cand, by_name = pick
                grid.taken[r : r + cand.hs, c : c + cand.ws] = True
                x, y = cols[c][0], rows[r][0]
                w, h = cand.ws * S + 1, cand.hs * S + 1
                # a price proves that this is a Sell screen, not one without text
                if grid.sell_screen and grid.priced.any() and _grayed_out(img, x, y, w):
                    continue
                item = Detection(
                    index.ids[cand.size][cand.pos],
                    round(x * scale),
                    round(y * scale),
                    round(w * scale),
                    round(h * scale),
                    score,
                    cand.rotated,
                    _found_in_raid(img, x, y, w, h),
                    by_name,
                )
                found.append(item)
                if item.item_id in index.max_stack:
                    stacks[r + cand.hs - 1, c + cand.ws - 1] = item
        # only these: a magazine's rounds or an item's uses look like a stack size
        for cell, n in read_stacks(screen, cols, rows, scale, stacks).items():
            if n <= index.max_stack[stacks[cell].item_id] * STACK_SLACK:
                stacks[cell].count = n
    return _dedupe(found)


def _identify(img, grid: _Grid, r, c, index, sizes, threshold):
    """(score, candidate, identified by name) for the item at (r, c), or None."""
    x, y = grid.cols[c][0], grid.rows[r][0]
    by_icon, by_name = _icon_and_name_candidates(img, grid, r, c, index, sizes)

    def scores(tried) -> list[tuple[float, Candidate]]:
        found = _pool.map(lambda cand: match_candidate(img, x, y, cand, index), tried)
        return list(zip(found, tried))

    def empty_score(cand: Candidate) -> float:
        return match(img, x, y, cand.ws, cand.hs, empty_cells(cand.ws, cand.hs), False)

    named = scores(by_name)  # first, for the others are not needed if one fits
    if named and max(named)[0] >= NAME_MIN:
        score, cand = max(named)
        # a modded weapon can leave its name over a cell that looks empty
        return (score, cand, True) if score > empty_score(cand) else None

    price = grid.prices[r][c] if grid.prices else 0
    by_price = _price_candidates(img, grid, r, c, price, index)
    best = {cand for _, cand in sorted(by_icon, reverse=True)[:VERIFY]}
    scored = named + scores((best | by_price) - by_name)

    def wrong_name(cand: Candidate) -> bool:
        item_id = index.ids[cand.size][cand.pos]
        text = grid.names[r][c + cand.ws - 1]
        return item_id not in index.dogtags and other_name(
            text, index.names[item_id], cand.ws > 1
        )

    scored = [s for s in scored if not wrong_name(s[1])]
    if not scored:
        return None

    def name_elsewhere(cand: Candidate) -> bool:
        # a known name in this candidate's top right cell that did not match
        # it means the icon is wrong
        return grid.labelled[r, c + cand.ws - 1]

    # many items cost about the same, and a worn item's price fits others
    floor = max(PRICE_MIN, max(scored)[0] - PRICE_TIE)
    supported = [s for s in scored if s[1] in by_price and s[0] >= floor]
    # an unpriced item on a Sell screen is not for sale: trust learned icons
    # only where a price or a name screen backs them up
    if price or not grid.sell_screen:
        supported += [
            s
            for s in scored
            if index.is_learned(s[1].size, s[1].pos) and s[0] >= LEARNED_MIN
        ]
    if supported:
        score, cand = max(
            supported, key=lambda s: s[0] + PRICE_TIE * (s[1] in by_price)
        )
        return None if name_elsewhere(cand) else (score, cand, False)

    score, cand = max(scored)
    if score < threshold or name_elsewhere(cand):
        return None
    # small, mostly transparent icons match empty cells well too
    if score - empty_score(cand) < EMPTY_GAP:
        return None
    return score, cand, False


def _icon_and_name_candidates(img, grid: _Grid, r, c, index, sizes):
    """Feature-ranked icons for every footprint that fits at (r, c), and the
    icons whose short name was read in the matching top right cell."""
    x, y = grid.cols[c][0], grid.rows[r][0]
    n_rows, n_cols = grid.taken.shape
    by_icon: list[tuple[float, Candidate]] = []
    by_name: set[Candidate] = set()
    for ws in range(1, min(MAX_SLOTS, n_cols - c) + 1):
        if grid.taken[r, c + ws - 1]:
            break  # an item to the right: nothing wider fits
        for hs in range(1, min(MAX_SLOTS, n_rows - r) + 1):
            if (ws, hs) in sizes and grid.fits(r, c, ws, hs):
                by_icon += shortlist(img, x, y, ws, hs, index)
        # an item ws wide prints its name in cell c + ws - 1
        for size, pos in items_named(index, grid.names[r][c + ws - 1], ws > 1):
            for rotated in orientations(size):
                w, hs = size[::-1] if rotated else size
                if w == ws and r + hs <= n_rows and grid.fits(r, c, ws, hs):
                    by_name.add(Candidate(ws, hs, size, pos, rotated))
    return by_icon, by_name


def _price_candidates(img, grid: _Grid, r, c, price, index) -> set[Candidate]:
    """Items a trader buys for the price shown on the item starting at (r, c).

    The price is for the whole stack, whose size is printed in the item's
    bottom right cell. That cell is unknown until the item is, so every
    stack size printed nearby is tried.
    """
    if not price:
        return set()
    n_rows, n_cols = len(grid.counts), len(grid.counts[0])
    stacks = {
        grid.counts[rr][cc]
        for rr in range(r, min(r + MAX_SLOTS, n_rows))
        for cc in range(c, min(c + MAX_SLOTS, n_cols))
    }
    out = set()
    for stack in stacks:
        for item_id in index.priced(price / stack):
            for size, pos in index.entries.get(item_id, ()):
                for rotated in orientations(size):
                    ws, hs = size[::-1] if rotated else size
                    if (
                        r + hs <= n_rows
                        and c + ws <= n_cols
                        and grid.counts[r + hs - 1][c + ws - 1] == stack
                        and grid.fits(r, c, ws, hs)
                    ):
                        out.add(Candidate(ws, hs, size, pos, rotated))
    if len(out) > VERIFY:  # cheap prices fit many items: keep the look-alikes
        x, y = grid.cols[c][0], grid.rows[r][0]
        out = set(
            sorted(out, key=lambda cand: -similarity(img, x, y, cand, index))[:VERIFY]
        )
    return out


def _grayed_out(img, x, y, w) -> bool:
    """Whether the trader of this Sell screen does not buy the item at (x, y).

    Such an item is dimmed and has no price, so its label row has no light text.
    That is certain even where a price can't be read.
    """
    return img[y + 1 : y + LABEL_H, x + 1 : x + w - 1].max() <= TEXT_MIN


def _found_in_raid(img, x, y, w, h) -> bool | None:
    """Whether the found-in-raid checkmark is in the item's bottom right.

    It moves up when the item shows a stack count, so the search window is
    tall. White icons behind it lower the score, so a middle band of scores
    means unsure.
    """
    corner = img[max(0, y + h - 40) : y + h, max(0, x + w - 22) : x + w]
    if corner.shape[0] < _checkmark.shape[0] or corner.shape[1] < _checkmark.shape[1]:
        return None
    gray = cv2.cvtColor(corner, cv2.COLOR_BGR2GRAY)
    score = cv2.matchTemplate(gray, _checkmark, cv2.TM_CCOEFF_NORMED).max()
    if score >= 0.6:
        return True
    return False if score < 0.45 else None


def _dedupe(dets: list[Detection]) -> list[Detection]:
    """Keep the best match where overlapping grids found an item twice."""
    keep: list[Detection] = []
    for d in sorted(dets, key=lambda d: -d.score):
        if all(
            min(d.x + d.w, k.x + k.w) - max(d.x, k.x) < min(d.w, k.w) / 2
            or min(d.y + d.h, k.y + k.h) - max(d.y, k.y) < min(d.h, k.h) / 2
            for k in keep
        ):
            keep.append(d)
    return keep


def learn_from(
    screen: np.ndarray, dets: list[Detection], scale: float | None = None
) -> list:
    """(item id, icon) for every item identified by name, cut from screen.

    Icons are upright and at base scale, ready for IconIndex.learn.
    """
    if scale is None:
        scale = scale_for(screen.shape[1], screen.shape[0])
    out = []
    for d in dets:
        if not d.by_name:
            continue
        ws, hs = round((d.w / scale - 1) / S), round((d.h / scale - 1) / S)
        if d.rotated:
            ws, hs = hs, ws
        crop = turned(screen[d.y : d.y + d.h, d.x : d.x + d.w], d.rotated)
        icon = cv2.resize(crop, (ws * S + 1, hs * S + 1), interpolation=cv2.INTER_AREA)
        out.append((d.item_id, icon))
    return out
