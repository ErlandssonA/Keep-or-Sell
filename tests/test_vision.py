"""Scan a synthetic stash built the same way the game draws one."""

import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from keep_or_sell import vision
from keep_or_sell.vision import S
from keep_or_sell.vision.text import items_named

ICONS = {"a": (1, 1), "b": (1, 1), "c": (2, 1), "d": (1, 2), "e": (2, 2)}
# (item, col, row, rotated)
PLACED = [
    ("a", 0, 0, False),
    ("b", 3, 0, False),
    ("c", 5, 1, False),
    ("d", 0, 2, False),
    ("e", 2, 2, False),
    ("c", 7, 3, True),
    ("a", 9, 5, False),
]


def make_icon(seed, ws, hs):
    rng = np.random.default_rng(seed)
    w, h = ws * S + 1, hs * S + 1
    icon = np.zeros((h, w, 4), np.uint8)
    for _ in range(12):
        color = tuple(int(v) for v in rng.integers(40, 255, 3))
        cx, cy = int(rng.integers(8, w - 8)), int(rng.integers(14, h - 8))
        cv2.circle(icon, (cx, cy), int(rng.integers(4, 14)), (*color, 255), -1)
    return icon


def make_stash(index_dir):
    items = {}
    for n, (k, (ws, hs)) in enumerate(ICONS.items()):
        cv2.imwrite(str(index_dir / f"{k}.png"), make_icon(n, ws, hs))
        items[k] = {
            "types": [],
            "backgroundColor": ["blue", "violet", "green", "default", "yellow"][n],
        }
    cols, rows, x0, y0 = 10, 6, 40, 30
    img = np.full((y0 + rows * S + 40, x0 + cols * S + 40, 3), 12, np.uint8)
    empty = vision.compose_icon(np.zeros((S + 1, S + 1, 4), np.uint8), "")
    for r in range(rows):
        for c in range(cols):
            img[y0 + r * S : y0 + r * S + S + 1, x0 + c * S : x0 + c * S + S + 1] = (
                empty
            )
    for k, c, r, rot in PLACED:
        icon = cv2.imread(str(index_dir / f"{k}.png"), cv2.IMREAD_UNCHANGED)
        tile = vision.compose_icon(icon, items[k]["backgroundColor"])
        # the game draws no grid lines inside an item
        for i in range(1, ICONS[k][0]):
            tile[:, i * S] = tile[:, i * S + 1]
        for i in range(1, ICONS[k][1]):
            tile[i * S] = tile[i * S + 1]
        if rot:  # the game turns items clockwise
            tile = cv2.rotate(tile, cv2.ROTATE_90_CLOCKWISE)
        h, w = tile.shape[:2]
        img[y0 + r * S : y0 + r * S + h, x0 + c * S : x0 + c * S + w] = tile
    return img, items, (x0, y0)


class Scan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.img, items, cls.origin = make_stash(d)
        cls.index = vision.IconIndex(d, items)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def found(self, dets, scale):
        x0, y0 = self.origin
        return sorted(
            (
                d.item_id,
                round((d.x / scale - x0) / S),
                round((d.y / scale - y0) / S),
                d.rotated,
            )
            for d in dets
        )

    def test_finds_every_item_and_no_empty_cells(self):
        dets = vision.scan(self.img, self.index, scale=1.0)
        self.assertEqual(self.found(dets, 1.0), sorted(PLACED))

    def test_works_at_1440p_scale(self):
        sc = 2560 / 1920
        big = cv2.resize(self.img, None, fx=sc, fy=sc, interpolation=cv2.INTER_LINEAR)
        dets = vision.scan(big, self.index, scale=sc)
        self.assertEqual(self.found(dets, sc), sorted(PLACED))

    def test_learned_icons_replace_per_item(self):
        index = vision.IconIndex(Path(self.tmp.name), {})  # no tarkov.dev icons
        icon = self.img[30 : 30 + S + 1, 40 : 40 + S + 1].copy()
        index.learn("a", icon)
        index.learn("a", icon[::-1].copy())  # newer look replaces the old one
        index.learn("x", np.zeros((10, 10, 3), np.uint8))  # not a grid size
        self.assertEqual(index.ids[(1, 1)], ["a"])
        self.assertEqual(index.entries["a"], [((1, 1), 0)])
        self.assertTrue((index.imgs[(1, 1)][0] == icon[::-1]).all())

    def test_items_found_by_trader_price(self):
        index = vision.IconIndex.__new__(vision.IconIndex)
        index.set_prices(
            {
                "ps": {"sellToTrader": [{"priceRUB": 96}, {"priceRUB": 57}]},
                "bp": {"sellToTrader": [{"priceRUB": 444}]},
                "junk": {},
            }
        )
        self.assertEqual(index.priced(3840 / 40), {"ps"})
        self.assertEqual(index.priced(450), {"bp"})  # within 3%
        self.assertEqual(index.priced(200), set())

    def test_scale_for_resolutions(self):
        self.assertEqual(vision.scale_for(1920, 1080), 1)
        self.assertAlmostEqual(vision.scale_for(2560, 1440), 4 / 3)
        self.assertEqual(vision.scale_for(3440, 1440), 4 / 3)  # ultrawide: height wins


def grid(x, y, cols, rows):
    return (
        [(x + i * S, x + (i + 1) * S) for i in range(cols)],
        [(y + i * S, y + (i + 1) * S) for i in range(rows)],
    )


class Helpers(unittest.TestCase):
    def test_stash_only_drops_gear_and_trader_grids(self):
        showcase, stash = grid(0, 0, 10, 12), grid(1300, 80, 10, 13)
        rig, case = grid(650, 160, 2, 2), grid(1400, 200, 4, 4)
        quick_use = grid(1390, 960, 1, 1)
        grids = [showcase, rig, stash, case, quick_use]
        self.assertEqual(vision.stash_only(grids), [stash, case])
        self.assertEqual(vision.stash_only([rig]), [rig])  # no stash: keep all

    def test_names_match_cut_and_misread_text(self):
        items = {
            "mag": {"shortName": "BattleMag"},
            "mag6": {"shortName": "6L23"},
            "ps": {"shortName": "PS"},
            "pso": {"shortName": "PSO"},
        }
        index = vision.IconIndex.__new__(vision.IconIndex)
        index.by_name = {}
        for n, (k, it) in enumerate(items.items()):
            name = vision.norm_name(it["shortName"])
            index.by_name.setdefault(name, []).append(((1, 1), n))

        def hit(text, wide=False):
            return [n for _, n in items_named(index, vision.norm_name(text), wide)]

        self.assertEqual(hit("BattleMa"), [0])  # cut to the item width
        self.assertEqual(hit("6123"), [1])  # L read as 1
        self.assertEqual(hit("PS"), [2])  # exact only, not PSO
        self.assertEqual(hit("ttleMag", wide=True), [0])  # part of a wide name
        self.assertEqual(hit(""), [])


if __name__ == "__main__":
    unittest.main()
