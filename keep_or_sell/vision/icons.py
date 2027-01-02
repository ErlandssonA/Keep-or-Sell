"""Item icons rendered the way the game draws them, indexed for matching.

tarkov.dev serves each item's icon as a transparent PNG sized to its grid
footprint: 63 px per slot plus a 1 px border, the same pixels the game uses
at 1920x1080. Painting the game's cell background and item tint under that
icon gives a template that can be compared with a screenshot directly.
"""

from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from .grid import Size, slots
from .text import norm_name

FEATURE_RES = 6  # feature pixels per slot side for the fast pre-filter
PRICE_TOLERANCE = 0.03  # trader prices drift a little with reputation

DOGTAGS = "6aa0113024680d57d406b661"  # tarkov.dev's category

# Background tint per item (RGB), drawn over the cell at alpha 77. From RatStash.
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
BG_ALPHA = 77
GRID_BGR = (84, 81, 73)  # the 1 px line around every cell
CELL_BGR = (22, 22, 21)  # an empty stash cell, measured in game screenshots


def feature(img: np.ndarray, size: Size) -> np.ndarray:
    """A tiny normalized thumbnail; its dot product ranks icon similarity.

    Comparing a few dozen pixels per slot is ~1000x cheaper than a full
    template match, which is then only run on the best few candidates.
    """
    w, h = size
    f = cv2.resize(
        img, (w * FEATURE_RES, h * FEATURE_RES), interpolation=cv2.INTER_AREA
    )
    f = f.astype(np.float32).ravel()
    f -= f.mean()
    return f / (np.linalg.norm(f) + 1e-6)


def _blend(top: np.ndarray, bottom: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    a = alpha[..., None].astype(np.float32) / 255
    return top * a + bottom * (1 - a)


def compose_icon(icon: np.ndarray, bg: str) -> np.ndarray:
    """Paint a BGRA icon over a grid cell, tinted with background color bg.

    An empty bg means an empty cell, which the game leaves untinted.
    """
    h, w = icon.shape[:2]
    out = np.full((h, w, 3), CELL_BGR, np.float32)
    if bg:
        r, g, b = BG_COLORS.get(bg, BG_COLORS["default"])
        tint = np.full((h, w), BG_ALPHA, np.uint8)
        out = _blend(np.array((b, g, r), np.float32), out, tint)
    cv2.rectangle(out, (0, 0), (w - 1, h - 1), GRID_BGR, 1)
    out = _blend(icon[..., :3].astype(np.float32), out, icon[..., 3])
    return out.round().astype(np.uint8)


class IconIndex:
    """Every item's template, grouped by footprint for fast lookup.

    An icon is addressed by its footprint and its position in that group:
    ids[size][pos] is the item id, imgs[size][pos] the template and
    feats[size][pos] its feature row. The other lookups map back to these.
    """

    def __init__(self, icon_dir: Path, items: dict):
        groups: dict[Size, list[tuple[str, np.ndarray]]] = {}

        def load(f: Path):
            item = items.get(f.stem)
            if item is None or "preset" in item["types"]:
                return None  # presets share their base weapon's icon
            icon = cv2.imread(str(f), cv2.IMREAD_UNCHANGED)
            if icon is None or icon.ndim != 3 or icon.shape[2] != 4:
                return None
            size = slots(icon.shape[1], icon.shape[0])
            if size is None:
                return None
            return (
                size,
                f.stem,
                compose_icon(icon, item.get("backgroundColor", "default")),
            )

        # pool.map keeps directory order, so ties between equal scores resolve
        # the same way on every start while decoding runs in parallel.
        with ThreadPoolExecutor(4) as pool:
            for loaded in pool.map(load, icon_dir.iterdir()):
                if loaded is not None:
                    size, item_id, img = loaded
                    groups.setdefault(size, []).append((item_id, img))

        self.ids = {size: [i for i, _ in g] for size, g in groups.items()}
        self.imgs = {size: [img for _, img in g] for size, g in groups.items()}
        self.feats = {
            size: np.stack([feature(img, size) for img in imgs])
            for size, imgs in self.imgs.items()
        }
        self.names = {i: norm_name(v.get("shortName", "")) for i, v in items.items()}
        # these show a player's name instead of their own
        self.dogtags = {
            i for i, v in items.items() if DOGTAGS in (v.get("categories") or [])
        }
        # normalized short name -> icons, for names read off the screen
        self.by_name: dict[str, list[tuple[Size, int]]] = {}
        # item id -> its icons (one per footprint, plus a learned one)
        self.entries: dict[str, list[tuple[Size, int]]] = {}
        for size, ids in self.ids.items():
            for pos, item_id in enumerate(ids):
                self.entries.setdefault(item_id, []).append((size, pos))
                if name := self.names[item_id]:
                    self.by_name.setdefault(name, []).append((size, pos))
        # item id -> the most of it in one cell; money has more digits than are read
        self.max_stack = {
            item_id: most
            for item_id, item in items.items()
            if 1 < (most := item.get("stackMaxSize") or 1) < 1000
        }
        # icons cut from the player's own screenshots: size -> {item id: pos}
        self.learned: dict[Size, dict[str, int]] = {}
        self.set_prices(items)

    def learn(self, item_id: str, img: np.ndarray):
        """Add, or replace, how an item really looks in the player's game.

        tarkov.dev renders differ from the game's in lighting and angle, and
        a trader's Sell screen shows no names, so there the icon must match on
        its own. A capture from the player's game matches far better.
        """
        size = slots(img.shape[1], img.shape[0])
        if size is None:
            return
        mine = self.learned.setdefault(size, {})
        feat = feature(img, size)
        if item_id in mine:
            pos = mine[item_id]
            self.imgs[size][pos] = img
            self.feats[size][pos] = feat
            return
        pos = mine[item_id] = len(self.ids.setdefault(size, []))
        self.entries.setdefault(item_id, []).append((size, pos))
        self.ids[size].append(item_id)
        self.imgs.setdefault(size, []).append(img)
        old = self.feats.get(size)
        self.feats[size] = feat[None] if old is None else np.vstack([old, feat])

    def is_learned(self, size: Size, pos: int) -> bool:
        return pos in self.learned.get(size, {}).values()

    def set_prices(self, items: dict):
        """Index what traders pay per unit, to find items by their price.

        The player's loyalty levels are not known here, so every level counts.
        Prices are in the trader's currency, as the Sell screen shows them.
        """
        self.by_price = sorted(
            {
                ((offer.get("price") or offer["priceRUB"]) * rate, item_id)
                for item_id, item in items.items()
                for offer in item.get("sellToTrader") or []
                for _, _, rate in offer.get("rates") or [(1, 0, 1)]
            }
        )

    def priced(self, unit_price: float) -> set[str]:
        """Items that some trader buys for about unit_price each."""
        slack = max(1, unit_price * PRICE_TOLERANCE)
        lo = bisect_left(self.by_price, (unit_price - slack,))
        hi = bisect_right(self.by_price, (unit_price + slack, "~"))  # "~" sorts last
        return {item_id for _, item_id in self.by_price[lo:hi]}

    def __len__(self):
        return sum(len(ids) for ids in self.ids.values())
