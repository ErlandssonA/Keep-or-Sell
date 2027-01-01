"""Needs counted across scans of different parts of a made-up stash."""

import random
import unittest
from types import SimpleNamespace

from keep_or_sell.advisor import Advisor, Need
from keep_or_sell.memory import MAX_AGE, Memory
from keep_or_sell.vision import Detection, Stash

CELL, TOP, LEFT = 64, 80, 1300
VIEW = 10  # rows on screen
FILLER = [f"f{n}" for n in range(400)]  # every one only once in a stash


def game():
    ids = ["bolts", "ammo", "rub", "a", "b", "c", *FILLER]
    offers = [{"trader": "t", "priceRUB": 1000}]
    items = {
        i: {"name": i, "shortName": i, "types": [], "sellToTrader": offers} for i in ids
    }
    return SimpleNamespace(
        items=items, traders={"t": "Prapor"}, tasks={}, stations={}, flea={}
    )


def put(stash, row, col, item_id, fir=False, count=1, named=True):
    stash[row, col] = item_id, fir, count, named


def filled(rows=40, per_row=4):
    """A stash with different items in the first columns of every row."""
    names = iter(FILLER)
    return {
        (r, c): (next(names), False, 1, True)
        for r in range(rows)
        for c in range(per_row)
    }


def look(stash, top, hidden=()):
    """What a scan finds with row top at the top, and where it is.

    hidden cells are on screen, but not recognized.
    """
    dets = [
        Detection(
            i,
            LEFT + c * CELL,
            TOP + (r - top) * CELL,
            65,
            65,
            1,
            False,
            fir,
            by_name,
            n,
        )
        for (r, c), (i, fir, n, by_name) in sorted(stash.items())
        if top <= r < top + VIEW and (r, c) not in hidden
    ]
    # the real scrollbar says a little too few rows
    return dets, Stash(LEFT, 300, TOP, CELL, VIEW, 0, VIEW, top / 1.08, [])


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self.memory = Memory()
        self.now = 0.0
        self.advisor = Advisor(game())
        self.need(2)
        self.stash = filled()

    def need(self, count, fir=False, item_id="bolts"):
        self.advisor.needs[item_id] = [Need("Quest", count, fir, "quest")]

    def scan(self, top, item_id="bolts", **more):
        """{(row on screen, column): action} of an item after a scan."""
        dets, where = look(self.stash, top, **more)
        return self.show(dets, where, item_id)

    def show(self, dets, where, item_id="bolts"):
        self.now += 10
        self.advice = self.memory.advise(self.advisor, dets, where, self.now)
        return {
            ((d.y - TOP) // CELL, (d.x - LEFT) // CELL): str(a.action)
            for d, a in zip(dets, self.advice)
            if d.item_id == item_id
        }

    def bolts(self, *cells, **more):
        for row, col in cells:
            put(self.stash, row, col, "bolts", **more)

    def elsewhere(self):
        return {a.elsewhere for a in self.advice if a.item_id == "bolts"}


class LinesUp(MemoryTest):
    def test_later_copies_are_extra_and_say_why(self):
        self.bolts((1, 5), (2, 5), (15, 5), (16, 5))
        self.assertEqual(self.scan(0), {(1, 5): "KEEP", (2, 5): "KEEP"})
        self.assertEqual(self.scan(8), {(7, 5): "TRADER", (8, 5): "TRADER"})
        self.assertEqual(self.elsewhere(), {2})

    def test_a_copy_in_the_overlap_counts_once(self):
        self.need(3)
        self.bolts((8, 5), (9, 5), (12, 5))
        self.scan(0)
        self.assertEqual(self.scan(8), {(0, 5): "KEEP", (1, 5): "KEEP", (4, 5): "KEEP"})

    def test_advice_does_not_flip(self):
        self.bolts((1, 5), (2, 5), (8, 6), (15, 5))
        first = {(1, 5): "KEEP", (2, 5): "KEEP", (8, 6): "TRADER"}
        later = {(0, 6): "TRADER", (7, 5): "TRADER"}
        for _ in range(3):
            self.assertEqual(self.scan(0), first)
            self.assertEqual(self.scan(8), later)
            self.assertEqual(self.scan(8), later)

    def test_scrolling_up_keeps_what_was_found_first(self):
        self.bolts((2, 5), (15, 5), (16, 5))
        self.assertEqual(self.scan(12), {(3, 5): "KEEP", (4, 5): "KEEP"})
        self.assertEqual(self.scan(4), {})
        self.assertEqual(self.scan(0), {(2, 5): "TRADER"})
        self.assertEqual(self.scan(7), {(8, 5): "KEEP", (9, 5): "KEEP"})
        self.assertEqual(len(self.memory.parts), 1)

    def test_copies_found_first_go_first_on_one_screen_too(self):
        self.need(1)
        self.bolts((3, 5), (9, 5))
        self.assertEqual(self.scan(8), {(1, 5): "KEEP"})
        self.assertEqual(self.scan(2), {(1, 5): "TRADER", (7, 5): "KEEP"})

    def test_far_part_is_kept_apart_until_a_scan_connects_it(self):
        self.bolts((1, 5), (2, 5), (18, 5))
        self.scan(0)
        self.assertEqual(self.scan(16), {(2, 5): "TRADER"})
        self.assertEqual(len(self.memory.parts), 2)
        self.scan(8)
        self.assertEqual(len(self.memory.parts), 1)
        self.assertEqual(len(self.memory), 26 * 4 + 3)

    def test_near_without_a_match_counts_alone_and_is_not_remembered(self):
        self.stash = {k: v for k, v in self.stash.items() if k[0] < 8 or k[0] > 12}
        self.bolts((1, 5), (2, 5), (14, 5))
        self.scan(0)
        self.assertEqual(self.scan(9), {(5, 5): "KEEP"})
        self.assertFalse(self.memory.lined_up)
        self.assertEqual(len(self.memory.parts[0].views), 1)
        self.scan(1)
        self.assertTrue(self.memory.lined_up)

    def test_repeated_rows_never_match(self):
        row = ["a", "b", "c", "rub", "rub", "rub"]
        for per_row in (row, ["rub"] * 10):
            with self.subTest(per_row):
                self.memory = Memory()
                self.stash = {
                    (r, c): (i, False, 1, True)
                    for r in range(40)
                    for c, i in enumerate(per_row)
                }
                self.bolts((1, 9), (2, 9))
                self.scan(0)
                self.scan(3)
                self.assertFalse(self.memory.lined_up)

    def test_missed_and_wrong_detections_still_line_up(self):
        r = random.Random(1)
        self.bolts((1, 5), (2, 5), (15, 5))
        self.scan(0)
        missed = r.sample(sorted(self.stash), 60)
        dets, where = look(self.stash, 7, [c for c in missed if c != (15, 5)])
        for d in r.sample([d for d in dets if d.item_id != "bolts"], 5):
            d.item_id = "a"
        dogtag = next(d for d in dets if d.item_id.startswith("f"))
        dogtag.item_id, dogtag.by_name = "b", False
        self.assertEqual(self.show(dets, where), {(8, 5): "TRADER"})
        self.assertEqual(len(self.memory.parts), 1)

    def test_names_in_the_cut_off_row_help_to_line_up(self):
        self.bolts((1, 5), (2, 5), (15, 5))
        for names in ([], [(f"f{40 + c}", c, 1, 1) for c in range(4)]):
            self.memory = Memory()
            dets, where = look(self.stash, 0)
            where.cut = names
            self.show(dets, where)
            self.scan(10)
            self.assertEqual(self.memory.lined_up, bool(names))
            self.memory = Memory()
            self.scan(10)
            self.show(dets, where)
            self.assertEqual(self.memory.lined_up, bool(names))

    def test_two_shared_items_are_not_enough(self):
        for shared in (2, 3):
            self.memory = Memory()
            self.stash = {
                k: v for k, v in filled().items() if k[0] not in (8, 9) or k[1] < shared
            }
            del self.stash[9, 0], self.stash[9, 1]
            self.stash.pop((9, 2), None)
            self.scan(0)
            self.scan(8)
            self.assertEqual(self.memory.lined_up, shared == 3)


class Changes(MemoryTest):
    def test_sold_and_moved_items_disappear(self):
        self.bolts((1, 5), (2, 5), (15, 5))
        self.scan(0)
        del self.stash[1, 5]
        self.scan(0)
        self.assertEqual(self.scan(8), {(7, 5): "KEEP"})

    def test_another_item_in_its_place_replaces_it(self):
        self.bolts((1, 5), (2, 5), (15, 5))
        self.scan(0)
        put(self.stash, 1, 5, "a")
        self.scan(0)
        self.assertEqual(self.scan(8), {(7, 5): "KEEP"})

    def test_item_partly_out_of_view_is_replaced_too(self):
        self.need(1)
        self.bolts((7, 5), (25, 5))
        dets, where = look(self.stash, 0)
        next(d for d in dets if d.item_id == "bolts").h = 2 * CELL + 1
        self.show(dets, where)
        del self.stash[7, 5]
        put(self.stash, 8, 5, "a")
        self.scan(8)
        self.assertEqual(self.scan(16), {(9, 5): "KEEP"})

    def test_missed_copy_sells_nothing_and_keeps_its_place(self):
        self.bolts((1, 5), (2, 5), (15, 5))
        self.scan(0)
        self.assertEqual(self.scan(0, hidden=[(1, 5)]), {(2, 5): "KEEP"})
        self.assertEqual(self.scan(8), {(7, 5): "KEEP"})
        self.assertEqual(self.scan(0), {(1, 5): "KEEP", (2, 5): "KEEP"})

    def test_copy_told_to_sell_never_counts_for_others(self):
        self.bolts((1, 5), (2, 5), (15, 5), (16, 5))
        self.scan(0)
        self.scan(8)  # sells two, which the player then does
        self.scan(0, hidden=[(1, 5), (2, 5)])
        self.assertEqual(self.scan(0), {(1, 5): "KEEP", (2, 5): "KEEP"})

    def test_auto_sort_starts_over(self):
        self.bolts((1, 5), (2, 5))
        self.scan(0)
        self.scan(8)
        cells = list(self.stash)
        random.Random(2).shuffle(cells)
        self.stash = dict(zip(cells, self.stash.values()))
        places = [k for k, v in self.stash.items() if v[0] == "bolts"]
        for cell in places:
            del self.stash[cell]
        self.bolts((3, 6), (4, 6))
        self.assertEqual(self.scan(0), {(3, 6): "KEEP", (4, 6): "KEEP"})
        self.assertEqual(len(self.memory.parts[0].views), 1)

    def test_almost_empty_view_stops_counting_what_was_there(self):
        self.bolts((1, 5), (2, 5), (25, 5))
        self.scan(0)
        sold = {k: v for k, v in self.stash.items() if k[0] > 9 or k == (0, 0)}
        self.stash = sold
        self.scan(0)
        self.assertEqual(self.scan(20), {(5, 5): "KEEP"})

    def test_items_are_forgotten_after_half_an_hour(self):
        self.bolts((1, 5), (2, 5), (15, 5))
        self.scan(0)
        self.now += MAX_AGE - 30
        self.assertEqual(self.scan(8), {(7, 5): "TRADER"})
        self.now += 30
        self.assertEqual(self.scan(8), {(7, 5): "KEEP"})

    def test_uncertain_screens_neither_use_nor_change_it(self):
        self.bolts((1, 5), (2, 5), (15, 5))
        self.scan(0)
        n = len(self.memory)
        dets, _ = look(self.stash, 8)
        self.assertEqual(self.show(dets, None), {(7, 5): "KEEP"})
        self.assertEqual((len(self.memory), self.memory.lined_up), (n, True))

    def test_another_screen_starts_over(self):
        self.bolts((1, 5), (2, 5), (15, 5))
        self.scan(0)
        dets, where = look(self.stash, 8)
        where.thumb += 20
        self.assertEqual(self.show(dets, where), {(7, 5): "KEEP"})


class Units(MemoryTest):
    def test_found_in_raid(self):
        # (fir of the copy seen first, of the later one) -> advice for the later
        for first, later, expected in (
            (True, True, "TRADER"),
            (True, None, "TRADER"),
            (None, True, "KEEP"),  # the first may not be found in raid
            (None, None, "KEEP"),
            (False, True, "KEEP"),
            (True, False, "TRADER"),
        ):
            with self.subTest(first=first, later=later):
                self.memory, self.stash = Memory(), filled()
                self.need(1, fir=True)
                self.bolts((1, 5), fir=first)
                self.bolts((15, 5), fir=later)
                self.scan(0)
                self.assertEqual(self.scan(8), {(7, 5): expected})
                kept = "TRADER" if first is False else "KEEP"
                self.assertEqual(self.scan(0), {(1, 5): kept})

    def test_unsure_copies_are_last_on_one_screen(self):
        self.need(1, fir=True)
        self.bolts((9, 5), fir=None)
        self.bolts((10, 5), fir=True)
        self.assertEqual(self.scan(0), {(9, 5): "KEEP"})
        self.assertEqual(self.scan(8), {(1, 5): "TRADER", (2, 5): "KEEP"})

    def test_copies_known_by_their_icon_only_never_count(self):
        self.bolts((1, 5), (2, 5), named=False)
        self.bolts((15, 5))
        self.scan(0)
        self.assertEqual(self.scan(8), {(7, 5): "KEEP"})

    def test_stacks_fill_needs_by_the_unit(self):
        self.need(100, item_id="ammo")
        for row, n in ((1, 60), (15, 60), (25, 60)):
            put(self.stash, row, 5, "ammo", count=n)
        for _ in range(2):
            self.assertEqual(self.scan(0, "ammo"), {(1, 5): "KEEP"})
            self.assertEqual(self.scan(8, "ammo"), {(7, 5): "KEEP"})
            self.assertEqual([a.spare for a in self.advice if a.spare], [20])
            self.assertEqual(self.scan(16, "ammo"), {(9, 5): "TRADER"})


if __name__ == "__main__":
    unittest.main()
