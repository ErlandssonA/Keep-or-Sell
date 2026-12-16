"""Find every item in an inventory screenshot.

Same idea as RatEye (RatScanner's vision library): find the inventory grid
lines, then template-match item icons against tarkov.dev grid images.
Instead of scanning one item under the cursor, every grid cell is tried, and
the icon match itself decides each item's size.

The game's icon renders differ from tarkov.dev's (lighting, angles), so the
short name the game prints in each item's top right corner is read too. A
read name picks the item; the icon only has to tell same-named items apart.
"""

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np

S = 63  # slot size in pixels at 1920x1080 (and in tarkov.dev grid images)
FEAT = 6  # feature pixels per slot for the fast pre-filter
TOP_K = 3  # best pre-filter candidates kept per size
MARGIN = 4  # search window around the expected item position
MAX_SLOTS = 6  # largest item side we try (bigger items are rare loot)
VERIFY = 6  # shortlisted candidates per cell that get a full template match
EMPTY_GAP = 0.12  # an item must fit this much better than an empty cell
NAME_MIN = 0.15  # icon score still needed when the item's name was read
TEXT_MIN = 0.8  # OCR confidence below this counts as no text
STASH_COLS = 10  # the stash is the rightmost grid this wide
_POOL = ThreadPoolExecutor(4)  # OpenCV releases the GIL in matchTemplate


@dataclass
class Detection:
    item_id: str
    x: int  # screen pixels
    y: int
    w: int
    h: int
    score: float
    rotated: bool
    fir: bool | None = None  # found-in-raid checkmark; None = not sure
    by_name: bool = False  # its short name was read, not only the icon


def scale_for(width: int, height: int) -> float:
    """Inventory UI scale, as in RatEye: 1.0 at 1920x1080."""
    return min(width / 1920, height / 1080)


def _feature(img: np.ndarray, ws: int, hs: int) -> np.ndarray:
    f = cv2.resize(img, (ws * FEAT, hs * FEAT), interpolation=cv2.INTER_AREA)
    f = f.astype(np.float32).ravel()
    f -= f.mean()
    return f / (np.linalg.norm(f) + 1e-6)


# In-game item background tints (RGB), drawn at alpha 77 (values from RatStash)
BG_COLORS = {
    "default": (127, 127, 127),
    "blue": (28, 65, 86),
    "yellow": (104, 102, 40),
    "green": (21, 45, 0),
    "red": (109, 36, 24),
    "black": (0, 0, 0),
    "grey": (29, 29, 29),
    "violet": (76, 42, 85),
    "orange": (60, 25, 0),
}
GRID_BGR = (84, 81, 73)
_CELL = cv2.imread(
    str(Path(__file__).parent / "assets" / "cell.png"), cv2.IMREAD_UNCHANGED
)


def _over(top: np.ndarray, bottom: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    a = alpha[..., None].astype(np.float32) / 255
    return top * a + bottom * (1 - a)


def compose_icon(icon: np.ndarray, bg: str) -> np.ndarray:
    """Render a transparent icon like the game draws it in a grid (as RatEye).

    An empty bg name means an empty cell, which has no tint.
    """
    h, w = icon.shape[:2]
    ws, hs = round((w - 1) / S), round((h - 1) / S)
    cell = np.tile(_CELL[:S, :S], (hs + 1, ws + 1, 1))[:h, :w]
    out = _over(cell[..., :3].astype(np.float32), 0, cell[..., 3])
    if bg:
        r, g, b = BG_COLORS.get(bg, BG_COLORS["default"])
        tint = np.full((h, w), 77, np.uint8)
        out = _over(np.array((b, g, r), np.float32), out, tint)
    cv2.rectangle(out, (0, 0), (w - 1, h - 1), GRID_BGR, 1)
    out = _over(icon[..., :3].astype(np.float32), out, icon[..., 3])
    return out.round().astype(np.uint8)


class IconIndex:
    """Item icons grouped by slot size, with features for fast lookup."""

    def __init__(self, icon_dir: Path, items: dict):
        groups: dict[tuple[int, int], list] = {}

        def load(f: Path):
            item = items.get(f.stem)
            if item is None or "preset" in item["types"]:
                return None
            icon = cv2.imread(str(f), cv2.IMREAD_UNCHANGED)
            if icon is None or icon.ndim != 3 or icon.shape[2] != 4:
                return None
            h, w = icon.shape[:2]
            ws, hs = round((w - 1) / S), round((h - 1) / S)
            if ws < 1 or hs < 1 or ws * S + 1 != w or hs * S + 1 != h:
                return None
            img = compose_icon(icon, item.get("backgroundColor", "default"))
            return (ws, hs), f.stem, img

        # map preserves the directory iteration order, keeping match tie
        # behavior the same while overlapping image decode and feature work.
        with ThreadPoolExecutor(4) as pool:
            for entry in pool.map(load, icon_dir.iterdir()):
                if entry is not None:
                    key, item_id, img = entry
                    groups.setdefault(key, []).append((item_id, img))
        self.ids = {k: [i for i, _ in v] for k, v in groups.items()}
        self.by_name: dict[str, list[tuple[tuple[int, int], int]]] = {}
        for k, ids in self.ids.items():
            for j, i in enumerate(ids):
                name = norm_name(items[i].get("shortName", ""))
                if name:
                    self.by_name.setdefault(name, []).append((k, j))
        self.imgs = {k: [m for _, m in v] for k, v in groups.items()}
        self.feats = {
            k: np.stack([_feature(m, *k) for m in v]) for k, v in self.imgs.items()
        }

    def __len__(self):
        return sum(len(v) for v in self.ids.values())


# --- item names ---------------------------------------------------------------

log = logging.getLogger(__name__)
_OCR_LOCK = threading.Lock()
_ocr = None
_CONFUSED = str.maketrans("OIL", "011")


def norm_name(s: str) -> str:
    """Compare names without spaces, punctuation and OCR look-alikes."""
    return re.sub(r"[^0-9A-Z]", "", s.upper()).translate(_CONFUSED)


def load_reader():
    """The text recognizer, loaded once; False if OCR can not run here."""
    global _ocr
    with _OCR_LOCK:
        if _ocr is None:
            try:
                from rapidocr import RapidOCR

                # shortcut: private loader to batch-recognize strips without
                # text detection; rapidocr is pinned <4, recheck on upgrade
                engine = RapidOCR(params={"Global.log_level": "warning"})
                _ocr = engine._load_rec_model()
            except Exception:
                log.exception("Text recognition unavailable; icons only")
                _ocr = False
    return _ocr


def read_names(screen, cols, rows, scale) -> list[list[str]]:
    """Normalized short name printed in each cell's top strip ("" if none)."""
    from rapidocr.ch_ppocr_rec.typings import TextRecInput

    names = [[""] * len(cols) for _ in rows]
    rec = load_reader()
    if not rec:
        return names
    crops, where = [], []
    for r, (y, _) in enumerate(rows):
        y0, y1 = round((y + 1) * scale), round((y + 13) * scale)
        for c, (x, _) in enumerate(cols):
            strip = screen[y0:y1, round((x + 1) * scale) : round((x + S) * scale)]
            if strip.size and strip.max() > 150:  # names are light text
                crops.append(strip)
                where.append((r, c))
    if crops:
        # A scan can be requested directly while another scan is running;
        # RapidOCR's ONNX recognizer is shared and not guaranteed thread-safe.
        with _OCR_LOCK:
            out = rec(TextRecInput(img=crops))
        for (r, c), text, conf in zip(where, out.txts, out.scores):
            if conf >= TEXT_MIN:
                names[r][c] = norm_name(text)
    return names


def _named(index: "IconIndex", text: str, wide: bool) -> list:
    """Index entries whose short name matches text read on an item.

    The game cuts long names to the item's width, so a cut name is a prefix
    of the real one; on wide items one cell may hold only part of it.
    """
    if not text:
        return []
    hits = index.by_name.get(text)
    if hits is not None:
        return hits
    if len(text) < (3 if wide else 5):
        return []
    return [
        e
        for n, es in index.by_name.items()
        if (text in n if wide else n.startswith(text))
        for e in es
    ]


# --- grid detection ---------------------------------------------------------


def _line_masks(img: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Horizontal and vertical grid line masks.

    A grid line is a 1-2px ridge brighter than both sides. The colour test
    from RatEye is added because some borders are not brighter than the
    item behind them.
    """
    t = 10
    v = img.max(axis=2).astype(np.int16)
    p = np.pad(v, 2, mode="edge")
    c = p[2:-2, 2:-2]

    def ridge(a1, b1, a2, b2):
        r = ((c - np.maximum(a1, b1)) > t) | ((c - np.maximum(a2, b2)) > t)
        return r.astype(np.uint8) * 255

    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV_FULL)
    color = cv2.inRange(hsv, (100, 15, 63), (146, 46, 96))
    hr = ridge(p[1:-3, 2:-2], p[3:-1, 2:-2], p[:-4, 2:-2], p[4:, 2:-2]) | color
    vr = ridge(p[2:-2, 1:-3], p[2:-2, 3:-1], p[2:-2, :-4], p[2:-2, 4:]) | color

    def lines(m, horiz):
        def k(n):
            return np.ones((1, n) if horiz else (n, 1), np.uint8)

        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k(5))
        return cv2.morphologyEx(m, cv2.MORPH_OPEN, k(int(S * 0.6)))

    return lines(hr, True), lines(vr, False)


def _line_positions(profile: np.ndarray, offset: int) -> list[tuple[int, float]]:
    """Positions of lines in a projection profile; 2px lines count once."""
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


def _lattices(lines: list[tuple[int, float]]) -> list[list[tuple[int, int]]]:
    """Group lines whose spacing is a multiple of S into cell intervals.

    Returns lists of (start, end) pixel spans, one list per lattice. Small
    grids use 64-65px cells, so a few pixels of drift are allowed.
    """
    out = []
    left = sorted(lines)
    while len(left) >= 2:
        best, best_w = [], 0.0
        for p, _ in left:
            grp = [(q, w) for q, w in left if min((q - p) % S, (p - q) % S) <= 3]
            w = sum(w for _, w in grp)
            if w > best_w:
                best, best_w = grp, w
        if len(best) < 2:
            break
        merged: list[tuple[int, float]] = []
        for q, w in sorted(best):
            if merged and q - merged[-1][0] < S / 2:
                if w > merged[-1][1]:
                    merged[-1] = (q, w)
            else:
                merged.append((q, w))
        spans = []
        pos = [q for q, _ in merged]
        for a, b in pairwise(pos):
            k = round((b - a) / S)
            spans += [
                (round(a + (b - a) * i / k), round(a + (b - a) * (i + 1) / k))
                for i in range(k)
            ]
        if spans:
            out.append(spans)
        left = [line for line in left if line not in best]
    return out


def find_grids(img: np.ndarray, masks=None) -> list[tuple[list, list]]:
    """Inventory grids as (column spans, row spans) at base scale."""
    h, v = masks or _line_masks(img)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(h | v, connectivity=8)
    grids = []
    for i in range(1, n):
        x, y, w, hh, _ = stats[i]
        if w < S - 5 or hh < S - 5:
            continue
        comp = lab[y : y + hh, x : x + w] == i
        vc = ((v[y : y + hh, x : x + w] > 0) & comp).sum(0)
        hc = ((h[y : y + hh, x : x + w] > 0) & comp).sum(1)
        cols = _lattices(_line_positions(vc, x))
        rows = _lattices(_line_positions(hc, y))
        grids += [(c, r) for c in cols for r in rows]
    return grids


def stash_only(grids: list) -> list:
    """Keep the stash and containers opened over it, not gear or traders.

    The stash is the rightmost grid that is STASH_COLS wide; a trader's
    showcase is as wide but sits left of it. Without one, keep all.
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


# --- matching ---------------------------------------------------------------


def _shortlist(img, x, y, ws, hs, index: IconIndex) -> list:
    """Cheap feature-match candidates for an item of ws x hs slots at x, y."""
    W, H = ws * S + 1, hs * S + 1
    if x < 0 or y < 0 or y + H > img.shape[0] or x + W > img.shape[1]:
        return []
    crop = img[y : y + H, x : x + W]
    out = []
    for rotated in (False, True) if ws != hs else (False,):
        key = (hs, ws) if rotated else (ws, hs)
        feats = index.feats.get(key)
        if feats is None:
            continue
        c = cv2.rotate(crop, cv2.ROTATE_90_COUNTERCLOCKWISE) if rotated else crop
        sims = feats @ _feature(c, *key)
        k = min(TOP_K, len(sims))
        for j in np.argpartition(-sims, k - 1)[:k]:
            out.append((float(sims[j]), ws, hs, key, int(j), rotated))
    return out


@lru_cache
def _mask(ws: int, hs: int, rotated: bool) -> np.ndarray:
    """Ignore what the game draws over icons: the name and the mod badge.

    Strip sizes were tuned on labelled screenshots.
    """
    m = np.full((hs * S + 1, ws * S + 1), 255, np.uint8)
    m[:12] = 0  # short name
    m[-18:, :18] = 0  # weapon mod badge
    return cv2.rotate(m, cv2.ROTATE_90_COUNTERCLOCKWISE) if rotated else m


@lru_cache
def _empty(ws: int, hs: int) -> np.ndarray:
    """What ws x hs empty grid cells look like."""
    return compose_icon(np.zeros((hs * S + 1, ws * S + 1, 4), np.uint8), "")


def _verify(img, x, y, ws, hs, tpl, rotated) -> float:
    """Full template match score in a small window around x, y."""
    W, H = ws * S + 1, hs * S + 1
    x0, y0 = max(0, x - MARGIN), max(0, y - MARGIN)
    win = img[y0 : y + H + MARGIN, x0 : x + W + MARGIN]
    if rotated:
        win = cv2.rotate(win, cv2.ROTATE_90_COUNTERCLOCKWISE)
    if tpl.shape[0] > win.shape[0] or tpl.shape[1] > win.shape[1]:
        return -1.0
    # CCOEFF beat SQDIFF and CCORR on labelled screenshots (fewer false hits)
    mask = _mask(ws, hs, rotated)
    res = cv2.matchTemplate(win, tpl, cv2.TM_CCOEFF_NORMED, mask=mask)
    return float(np.nan_to_num(res, nan=-1, posinf=-1, neginf=-1).max())


def _edges(h, v, cols, rows):
    """How much of each cell side is a drawn line (0-1).

    Items cover the grid lines inside them, so a missing line means the
    same item continues. tops[r][c] is the top of cell (r, c), r == len(rows)
    the bottom of the grid; lefts[r][c] likewise for left sides.
    """
    ys = [a for a, _ in rows] + [rows[-1][1]]
    xs = [a for a, _ in cols] + [cols[-1][1]]
    tops = np.array(
        [
            [
                (
                    h[max(0, y - 2) : min(h.shape[0], y + 3), a + 4 : b - 4].max(0) > 0
                ).mean()
                for a, b in cols
            ]
            for y in ys
        ]
    )
    lefts = np.array(
        [
            [
                (
                    v[a + 4 : b - 4, max(0, x - 2) : min(v.shape[1], x + 3)].max(1) > 0
                ).mean()
                for x in xs
            ]
            for a, b in rows
        ]
    )
    return tops, lefts


def _fits(grid, r, c, ws, hs) -> bool:
    """Free, outlined like one item, and no other item's name inside."""
    taken, labelled, tops, lefts = grid
    if (
        r < 0
        or c < 0
        or ws < 1
        or hs < 1
        or r + hs > taken.shape[0]
        or c + ws > taken.shape[1]
    ):
        return False
    return not (
        taken[r : r + hs, c : c + ws].any()
        or labelled[r + 1 : r + hs, c : c + ws].any()
        or labelled[r, c : c + ws - 1].any()
        or (tops[r + 1 : r + hs, c : c + ws] > 0.85).any()
        or (lefts[r : r + hs, c + 1 : c + ws] > 0.85).any()
        or (tops[[r, r + hs], c : c + ws] < 0.15).any()
        or (lefts[r : r + hs, [c, c + ws]] < 0.15).any()
    )


def scan(
    screen: np.ndarray,
    index: IconIndex,
    scale: float | None = None,
    threshold: float = 0.75,  # icon-only; current game renders differ
) -> list[Detection]:
    """Detect all items in the stash of a BGR screenshot."""
    if scale is None:
        scale = scale_for(screen.shape[1], screen.shape[0])
    img = screen
    if abs(scale - 1) > 0.01:
        img = cv2.resize(
            screen, None, fx=1 / scale, fy=1 / scale, interpolation=cv2.INTER_AREA
        )
    sizes = set(index.feats) | {(h, w) for w, h in index.feats}
    h_lines, v_lines = _line_masks(img)
    out = []
    for cols, rows in stash_only(find_grids(img, (h_lines, v_lines))):
        names = read_names(screen, cols, rows, scale)
        # a known name marks the top right cell of an item
        labelled = np.array([[n in index.by_name for n in row] for row in names])
        tops, lefts = _edges(h_lines, v_lines, cols, rows)
        taken = np.zeros((len(rows), len(cols)), bool)

        grid = (taken, labelled, tops, lefts)

        for r in range(len(rows)):
            for c in range(len(cols)):
                if taken[r, c]:
                    continue
                x, y = cols[c][0], rows[r][0]
                cands, named = [], set()
                for ws in range(1, min(MAX_SLOTS, len(cols) - c) + 1):
                    if taken[r, c + ws - 1]:
                        break
                    for hs in range(1, min(MAX_SLOTS, len(rows) - r) + 1):
                        if (ws, hs) in sizes and _fits(grid, r, c, ws, hs):
                            cands += _shortlist(img, x, y, ws, hs, index)
                    for key, j in _named(index, names[r][c + ws - 1], ws > 1):
                        turns = (False, True) if key[0] != key[1] else (False,)
                        for rotated in turns:
                            w_, hs = key[::-1] if rotated else key
                            if (
                                w_ == ws
                                and r + hs <= len(rows)
                                and _fits(grid, r, c, ws, hs)
                            ):
                                named.add((ws, hs, key, j, rotated))
                top = list(
                    {cd[1:] for cd in sorted(cands, reverse=True)[:VERIFY]} | named
                )
                scores = _POOL.map(
                    lambda cd, x=x, y=y: _verify(
                        img, x, y, cd[0], cd[1], index.imgs[cd[2]][cd[3]], cd[4]
                    ),
                    top,
                )
                scored = [(sc, *cd) for sc, cd in zip(scores, top)]
                if not scored:
                    continue
                by_name = [sc for sc in scored if sc[1:] in named]
                read = bool(by_name) and max(by_name)[0] >= NAME_MIN
                if read:
                    score, ws, hs, key, j, rotated = max(by_name)
                else:
                    score, ws, hs, key, j, rotated = max(scored)
                    # a known name on it that did not match: wrong icon
                    if score < threshold or labelled[r, c + ws - 1]:
                        continue
                    # Tiny, mostly transparent icons also fit empty cells well
                    empty = _verify(img, x, y, ws, hs, _empty(ws, hs), False)
                    if score - empty < EMPTY_GAP:
                        continue
                taken[r : r + hs, c : c + ws] = True
                out.append(
                    Detection(
                        index.ids[key][j],
                        round(x * scale),
                        round(y * scale),
                        round((ws * S + 1) * scale),
                        round((hs * S + 1) * scale),
                        score,
                        rotated,
                        _fir(img, x, y, ws * S + 1, hs * S + 1),
                        read,
                    )
                )
    return _dedupe(out)


_CHECK = cv2.imread(
    str(Path(__file__).parent / "assets" / "check.png"), cv2.IMREAD_GRAYSCALE
)


def _fir(img, x, y, w, h) -> bool | None:
    """Found-in-raid checkmark in the bottom right corner.

    It moves up when the item shows a count, so the window is tall. White
    icons behind it lower the score, so the middle band means "not sure".
    """
    corner = img[max(0, y + h - 40) : y + h, max(0, x + w - 22) : x + w]
    if corner.shape[0] < _CHECK.shape[0] or corner.shape[1] < _CHECK.shape[1]:
        return None
    gray = cv2.cvtColor(corner, cv2.COLOR_BGR2GRAY)
    s = cv2.matchTemplate(gray, _CHECK, cv2.TM_CCOEFF_NORMED).max()
    return True if s >= 0.6 else False if s < 0.45 else None


def _dedupe(dets: list[Detection]) -> list[Detection]:
    """Overlapping grids can find an item twice; keep the best match."""
    keep: list[Detection] = []
    for d in sorted(dets, key=lambda d: -d.score):
        if all(
            min(d.x + d.w, k.x + k.w) - max(d.x, k.x) < min(d.w, k.w) / 2
            or min(d.y + d.h, k.y + k.h) - max(d.y, k.y) < min(d.h, k.h) / 2
            for k in keep
        ):
            keep.append(d)
    return keep
