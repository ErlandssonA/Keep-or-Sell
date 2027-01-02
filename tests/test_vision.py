"""Scan a synthetic stash built the same way the game draws one."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from keep_or_sell import vision
from keep_or_sell.vision import S, scanner
from keep_or_sell.vision import stash as stash_module
from keep_or_sell.vision import text as text_module
from keep_or_sell.vision.text import (
    NAME_BOX,
    items_named,
    other_name,
    read_labels,
    read_stacks,
)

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

    def test_items_found_by_price_at_every_loyalty_level_and_in_euros(self):
        index = vision.IconIndex.__new__(vision.IconIndex)
        levels = [(1, 1, 1), (2, 12, 0.46 / 0.44), (4, 40, 0.5 / 0.44)]
        sp6 = {"price": 763, "priceRUB": 763, "rates": levels}
        bp = {"price": 887, "priceRUB": 887, "rates": levels}
        vest = {"price": 50, "priceRUB": 6355, "rates": levels}
        index.set_prices(
            {
                k: {"sellToTrader": [o]}
                for k, o in {"sp6": sp6, "bp": bp, "vest": vest}.items()
            }
        )
        self.assertEqual(index.priced(763), {"sp6"})
        self.assertEqual(index.priced(867), {"sp6", "bp"})  # the icon decides
        self.assertEqual(index.priced(1008), {"bp"})
        self.assertEqual(index.priced(57), {"vest"})
        self.assertEqual(index.priced(6355), set())

    def test_scale_for_resolutions(self):
        self.assertEqual(vision.scale_for(1920, 1080), 1)
        self.assertAlmostEqual(vision.scale_for(2560, 1440), 4 / 3)
        self.assertEqual(vision.scale_for(3440, 1440), 4 / 3)  # ultrawide: height wins


# (item, text on its top row, text at the bottom right, found in raid, stack size)
STASH = [
    ("PS", "PS", "60", False, 60),
    ("PS", "PS", "7", True, 7),
    ("PS", "PS", "", True, 1),
    ("PS", "PS", "80", False, 80),  # the game can stack more than tarkov.dev says
    ("PS", "PS", "99", False, 1),  # but not this much more: a wrong read
    ("PS", "PS", "45", False, 45),
    ("GPCOIN", "GPcoin", "250", False, 250),
    ("MAG", "MAG", "30", False, 1),  # rounds in a magazine
    ("MEDKIT", "Medkit", "45/45", False, 1),  # uses left
    ("ROUBLES", "Roubles", "500", False, 1),  # might be the end of 250500
]
SELL = [
    ("PS", "5760", "60", False, 60),
    ("PS", "96", "", False, 1),
    ("MAG", "2400", "30", False, 1),
]


class Stacks(unittest.TestCase):
    """Stack sizes, drawn on the items at the sizes the game has them."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        most = {"PS": 60, "GPCOIN": 500, "MAG": 1, "MEDKIT": 1, "ROUBLES": 1_000_000}
        prices = {"PS": 96, "MAG": 2400}
        self.items, self.icons = {}, {}
        for n, (k, size) in enumerate(most.items()):
            self.icons[k] = make_icon(n + 20, 1, 1)
            self.icons[k][45:, 30:] = 0  # rounds lie diagonally, off the number
            cv2.imwrite(f"{folder.name}/{k}.png", self.icons[k])
            self.items[k] = {"types": [], "shortName": k, "stackMaxSize": size}
            if k in prices:
                self.items[k]["sellToTrader"] = [{"priceRUB": prices[k]}]
        self.index = vision.IconIndex(self.folder, self.items)

    def draw(self, cells, scale):
        """A grid of 10 x 2 cells at scale, holding the items of cells."""
        empty = np.zeros((S + 1, S + 1, 4), np.uint8)
        img = np.full((2 * S + 41, 10 * S + 41, 3), 12, np.uint8)
        check = Path(vision.__file__).parents[1] / "assets" / "check.png"
        check = cv2.imread(str(check), cv2.IMREAD_GRAYSCALE)
        for n in range(20):
            x, y = 20 + n % 10 * S, 20 + n // 10 * S
            k, _, number, fir, _ = cells[n] if n < len(cells) else (None,) * 5
            tile = vision.compose_icon(self.icons.get(k, empty), "blue" if k else "")
            if fir:  # the mark moves up for a stack size
                h, w = check.shape
                bottom = S - (16 if number else 2)
                tile[bottom - h : bottom, S - 2 - w : S - 2] = check[..., None]
            img[y : y + S + 1, x : x + S + 1] = tile
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
        picture = Image.fromarray(img)
        pen = ImageDraw.Draw(picture)
        pen.fontmode = "L"
        style = {
            "font": ImageFont.load_default(round(12 * scale)),
            "fill": (225, 225, 225),
            "stroke_width": round(scale),
            "stroke_fill": (0, 0, 0),
        }
        for n, (_, top, number, _, _) in enumerate(cells):
            x, y = 20 + (n % 10 + 1) * S - 3, 20 + n // 10 * S
            pen.text((x * scale, (y + 2) * scale), top, anchor="rt", **style)
            bottom = (x * scale, (y + S - 2) * scale)
            pen.text(bottom, number, anchor="rb", **style)
        return np.array(picture)

    def test_only_certain_stack_sizes_count_on_every_screen(self):
        for name, cells in (("stash", STASH), ("sell", SELL)):
            for scale in (1, 4 / 3, 2):
                with self.subTest(name, scale=scale):
                    dets = vision.scan(self.draw(cells, scale), self.index, scale)
                    dets.sort(key=lambda d: d.x)
                    self.assertEqual(
                        [(d.item_id, d.count) for d in dets],
                        [(k, count) for k, *_, count in cells],
                    )
                    if name == "stash":
                        marks = [fir for *_, fir, _ in cells[:3]]
                        self.assertEqual([d.fir for d in dets[:3]], marks)

    def test_a_fitting_price_does_not_beat_a_far_better_icon(self):
        twin = self.icons["MAG"].copy()
        noise = np.random.default_rng(1).normal(0, 60, twin.shape[:2])
        twin[..., :3] = np.clip(twin[..., :3] + noise[..., None], 0, 255)
        cv2.imwrite(str(self.folder / "TWIN.png"), twin)
        self.items["TWIN"] = {"types": [], "shortName": "TWIN"}
        self.items["TWIN"]["sellToTrader"] = [{"priceRUB": 1500}]
        index = vision.IconIndex(self.folder, self.items)
        img = self.draw([*SELL[:2], ("MAG", "1500", "", False, 1)], 1)  # worn
        spot = img[20 : 21 + S, 20 + 2 * S : 21 + 3 * S]
        twin = index.imgs[1, 1][index.ids[1, 1].index("TWIN")]
        score = vision.matcher.match(spot, 0, 0, 1, 1, twin, False)
        self.assertGreater(score, vision.scanner.PRICE_MIN)  # good enough alone
        found = {d.item_id for d in vision.scan(img, index, 1)}
        self.assertEqual(found, {"PS", "MAG"})

    def test_items_the_trader_does_not_buy_are_skipped(self):
        for scale in (1, 4 / 3, 2):
            with self.subTest(scale=scale):
                cells = [*SELL, ("MEDKIT", "", "", False, 1)]
                img = self.draw(cells, scale)
                found = {d.item_id for d in vision.scan(img, self.index, scale)}
                self.assertIn("MEDKIT", found)  # bright, so its price was not read
                x = round((20 + 3 * S) * scale)
                img[:, x:] = (img[:, x:] * 0.38).astype(np.uint8)  # as the game does
                found = {d.item_id for d in vision.scan(img, self.index, scale)}
                self.assertEqual(found, {"PS", "MAG"})

    def test_an_unknown_name_rules_out_all_but_dogtags(self):
        dogtag = self.items["MEDKIT"]
        dogtag["categories"] = [vision.icons.DOGTAGS]
        small = np.zeros_like(self.icons["MAG"])  # almost an empty cell
        cv2.circle(small, (30, 30), 5, (40, 40, 40, 255), -1)
        cv2.imwrite(str(self.folder / "M1A.png"), small)
        self.items["M1A"] = {"types": [], "shortName": "M1A"}
        index = vision.IconIndex(self.folder, self.items)
        cells = [
            ("MAG", "Somebody", "", False, 1),  # not a magazine, whatever it is
            ("PS", "", "", False, 1),  # no name read: the icon decides
            ("GPCOIN", "GPcojm", "", False, 1),  # misread
            ("MEDKIT", "Somebody", "", False, 1),
            (None, "M1A", "", False, 1),  # the end of a big modded weapon
        ]
        for learned in (False, True):
            if learned:  # a coin that once looked like the dogtag
                shot = self.draw([("MEDKIT", "", "", False, 1)], 1)
                index.learn("GPCOIN", shot[20 : 21 + S, 20 : 21 + S])
            for scale in (1, 4 / 3, 2):
                with self.subTest(learned=learned, scale=scale):
                    dets = vision.scan(self.draw(cells, scale), index, scale)
                    self.assertEqual(
                        sorted(
                            (d.item_id, round((d.x / scale - 20) / S)) for d in dets
                        ),
                        [("GPCOIN", 2), ("MEDKIT", 3), ("PS", 1)],
                    )

    def test_other_name(self):
        for text, name, wide, other in (
            ("TG12", "xTG-12", False, False),  # the first letter not read
            ("RU1E1", "Roler", False, False),
            ("G0SHANRE", "Goshan reg. office", False, False),  # cut
            ("SHAD0W", "Death Shadow", True, False),  # its end, in the last cell
            ("SHAD0W", "Death Shadow", False, True),
            ("S0MEB0DY", "Malboro", False, True),
            ("TG12", "P22", False, True),
            ("K4", "Relay", False, False),  # too short to tell
        ):
            with self.subTest(text=text, name=name, wide=wide):
                self.assertIs(other_name(text, vision.norm_name(name), wide), other)

    def test_the_games_own_digits(self):
        """From the screenshot in the README, where labels hide some numbers."""
        sizes = {
            0: {0: 21, 1: 40, 3: 49, 4: 80, 5: 77, 6: 80, 7: 80, 8: 61},
            1: {2: 45, 3: 10, 6: 40, 7: 20, 8: 50, 9: 30},
        }
        img = cv2.imread(str(Path(__file__).parents[1] / "docs" / "overlay.png"))
        scale = 4 / 3
        cols, rows = grid(65 / scale, 53 / scale, 10, 2)
        for r, c in np.ndindex(2, 10):  # paint over the labels' dark plates
            x, y = 65 + 84 * c, 53 + 84 * r
            beside = img[y + 60 : y + 83, x + 61]
            img[y + 60 : y + 83, x + 40 : x + 61] = np.median(beside, axis=0)
        cells = {(r, c): n for r, row in sizes.items() for c, n in row.items()}
        self.assertEqual(read_stacks(img, cols, rows, scale, cells), cells)


def grid(x, y, cols, rows):
    return (
        [(x + i * S, x + (i + 1) * S) for i in range(cols)],
        [(y + i * S, y + (i + 1) * S) for i in range(rows)],
    )


class Reads(unittest.TestCase):
    """Which cells are read: reading is the slowest part of a scan."""

    def read(self, texts, x, y, outlined, seen):
        """read_labels of a 2 x 2 grid at x, y, and the cells read for names."""
        read = []

        def read_cells(screen, cols, rows, scale, box, only=None, **_):
            if box == NAME_BOX:
                read.append(set(only))
            return [
                [texts[r][c] if only is None or (r, c) in only else "" for c in (0, 1)]
                for r in (0, 1)
            ]

        with mock.patch.object(text_module, "read_cells", read_cells):
            names, prices, _ = read_labels(
                None, *grid(x, y, 2, 2), 1, set(outlined), seen
            )
        return names, prices, read

    @mock.patch.object(text_module, "ENOUGH_TEXTS", 1)
    def test_the_same_label_is_read_once(self):
        seen = {}
        texts = [["GPU", ""], ["Bolts", "inner"]]
        outlined = [(0, 0), (0, 1), (1, 0)]
        names, prices, read = self.read(texts, 100, 50, outlined, seen)
        self.assertEqual(names, [["GPU", ""], ["B01TS", ""]])
        self.assertIsNone(prices)
        self.assertEqual(read, [set(outlined)])
        # the same grid found again, a row down and a few pixels off
        cut = [["Bolls", "new"], ["", ""]]
        names, _, read = self.read(cut, 101, 50 + S - 6, [(0, 0), (0, 1)], seen)
        self.assertEqual((names[0], read), (["B01TS", "NEW"], [{(0, 1)}]))
        # one that could not be read there is tried again
        names, _, read = self.read(cut, 100, 50, [(0, 1)], {(100 + S, 50): ""})
        self.assertEqual((names[0], read), (["", "NEW"], [{(0, 1)}]))
        # a container over the stash, off by more, is read itself
        names, _, read = self.read(texts, 100, 70, [(0, 0)], seen)
        self.assertEqual((names[0], read), (["GPU", ""], [{(0, 0)}]))

    def test_a_grid_without_text_next_to_names_is_no_sell_screen(self):
        blank = [["", ""], ["", ""]]
        _, prices, read = self.read(blank, 0, 0, [(0, 0)], {(500, 0): "GPU"})
        self.assertIsNone(prices)
        self.assertEqual(read, [{(0, 0)}])

    def test_every_price_is_read_on_a_sell_screen(self):
        texts = [["5760", "96"], ["2400", ""]]
        seen = {}
        names, prices, read = self.read(texts, 0, 0, [(0, 0)], seen)
        self.assertEqual(prices, [[5760, 96], [2400, 0]])
        self.assertEqual(names, [["", ""], ["", ""]])
        self.assertEqual(read, [{(0, 0)}, {(0, 1), (1, 0), (1, 1)}])
        self.assertEqual(seen, {})

    def test_one_text_does_not_hide_the_prices_of_a_sell_screen(self):
        texts = [["D105K", "5760"], ["2400", ""]]  # 100K and up don't read as a price
        _, prices, _ = self.read(texts, 0, 0, [(0, 0)], {})
        self.assertEqual(prices, [[0, 5760], [2400, 0]])

    def test_text_is_still_read_if_its_threads_can_not_be_limited(self):
        recognizer = mock.Mock()
        rapidocr = mock.Mock()
        rapidocr.RapidOCR.return_value._load_rec_model.return_value = recognizer
        with (
            mock.patch.dict("sys.modules", rapidocr=rapidocr),
            mock.patch.object(text_module, "_recognizer", None),
            mock.patch.object(text_module, "_save_cpu", side_effect=AttributeError),
            self.assertLogs(text_module.log),
        ):
            self.assertIs(text_module.load_reader(), recognizer)

    def test_a_read_name_needs_no_icon_matching(self):
        with tempfile.TemporaryDirectory() as folder:
            img, items, _ = make_stash(Path(folder))
            items["a"]["shortName"] = "Bolts"
            index = vision.IconIndex(Path(folder), items)
        names = [[""] * 10 for _ in range(6)]
        names[0][0] = "B01TS"
        labels = mock.patch.object(
            scanner, "read_labels", lambda *_: (names, None, None)
        )
        stacks = mock.patch.object(scanner, "read_stacks", lambda *_: {})
        tried = []

        def matched(img, x, y, cand, index):
            tried.append((x, y))
            return match_candidate(img, x, y, cand, index)

        match_candidate = scanner.match_candidate
        with labels, stacks, mock.patch.object(scanner, "match_candidate", matched):
            dets = vision.scan(img, index, 1)
        self.assertEqual([d.item_id for d in dets if d.by_name], ["a"])
        self.assertEqual(tried.count((40, 30)), 1)


class WhereInTheStash(unittest.TestCase):
    TOP, LEFT, ROWS = 80, 1264, 13

    def setUp(self):
        self.index = SimpleNamespace(by_name={}, ids={})

    def stash(self, top, thumb=(200, 378)):
        """A 1080p screen whose first full row starts at top, and two items."""
        img = np.full((1080, 1920, 3), 12, np.uint8)
        end, right = self.TOP + 867, self.LEFT + 10 * S
        for x in range(self.LEFT, right + 1, S):
            img[self.TOP : end, x] = 84
        for y in range(top - S, end, S):
            if y >= self.TOP:
                img[y, self.LEFT : right + 1] = 84
        if thumb:
            img[thumb[0] : thumb[1], right + 4 : right + 9] = 200
        dets = [
            vision.Detection("a", self.LEFT, top, 64, 64, 1, False, by_name=True),
            vision.Detection("b", self.LEFT, top + S, 64, 64, 1, False, by_name=True),
        ]
        return img, dets

    def read(self, img, dets):
        return vision.read_stash(img, self.index, dets)

    def test_rows_and_scrollbar(self):
        for top, above in ((self.TOP, 0), (self.TOP + 30, -30 / S)):
            with self.subTest(top):
                stash = self.read(*self.stash(top))
                self.assertEqual((stash.left, stash.first), (self.LEFT, top))
                self.assertEqual(stash.rows, 13)
                self.assertAlmostEqual(stash.above, above, delta=0.03)
                self.assertAlmostEqual(stash.scroll, 120 / 178 * 867 / S, delta=0.3)

    def test_names_in_the_row_cut_off_at_the_bottom(self):
        self.index.by_name = {"1EDX": [((1, 1), 0)], "RAC": [((2, 1), 0)]}
        self.index.ids = {(1, 1): ["ledx"], (2, 1): ["rac"]}
        texts = ["LEDX", "", "", "RAC"] + [""] * 6
        with mock.patch.object(stash_module, "read_cells", return_value=[texts]):
            stash = self.read(*self.stash(self.TOP))
        # upright, its name is in its second column; turned, in its only one
        self.assertEqual(
            stash.cut, [("ledx", 0, 1, 1), ("rac", 2, 2, 1), ("rac", 3, 1, 2)]
        )

    def test_uncertain_screens_are_none(self):
        img, dets = self.stash(self.TOP)
        for d in dets:
            d.by_name = False  # as on a trader's Sell screen
        self.assertIsNone(self.read(img, dets))
        self.assertIsNone(self.read(*self.stash(self.TOP, thumb=None)))
        img, dets = self.stash(self.TOP)
        x, y = self.LEFT + 90, 300  # a container open over the stash
        img[y - 20 : y + 5 * S + 20, x - 20 : x + 5 * S + 20] = 12
        for n in range(6):
            img[y : y + 5 * S + 1, x + n * S] = 84
            img[y + n * S, x : x + 5 * S + 1] = 84
        self.assertIsNone(self.read(img, dets))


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
