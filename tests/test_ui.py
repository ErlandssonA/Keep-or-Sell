"""The settings, the results table and the overlay's labels, in real but hidden windows."""

import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from keep_or_sell.advisor import Action, Advice, Need
from keep_or_sell.storage import DEFAULTS
from keep_or_sell.ui import overlay as overlay_module
from keep_or_sell.ui import theme
from keep_or_sell.ui.overlay import Overlay
from keep_or_sell.ui.results import Results
from keep_or_sell.ui.settings_form import SettingsForm
from keep_or_sell.vision import Detection


def advice(name, action, price=0, **more):
    return Advice(name.lower(), name, name, action, price=price, **more)


class WindowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f"no display: {e}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)


def game(**traders):
    """Game data in which each of these traders, by id, buys something."""
    offers = [{"trader": tid, "priceRUB": 1} for tid in traders]
    names = {**traders, "idle": "Buys nothing"}
    items = {"x": {"sellToTrader": offers}, "y": {"sellToTrader": None}}
    return SimpleNamespace(traders=names, items=items)


class Traders(WindowTest):
    def form(self, *excluded):
        settings = {**DEFAULTS, "excluded_traders": list(excluded)}
        return SettingsForm(self.root, settings, None)

    def test_saved_exclusions_survive_until_and_after_the_game_data_loads(self):
        form = self.form("Ref", "Gone")
        self.assertEqual(form.values()["excluded_traders"], ["Gone", "Ref"])
        form.set_traders(game(r="Ref", p="Prapor"))
        self.assertEqual(form._listed(), ["Gone", "Prapor", "Ref"])
        self.assertEqual(form.values()["excluded_traders"], ["Gone", "Ref"])

    def test_choices_last_across_modes_and_refreshes(self):
        form = self.form()
        self.assertEqual(form.trader_button["text"], "Nobody")
        form.set_traders(game(r="Ref", p="Prapor"))
        form.trader_menu.invoke(form._listed().index("Ref"))
        self.assertEqual(form.trader_button["text"], "Ref")
        form.set_traders(game(p="Prapor", s="Skier"))  # another mode
        self.assertEqual(form._listed(), ["Prapor", "Ref", "Skier"])
        self.assertEqual(form.values()["excluded_traders"], ["Ref"])
        form.trader_menu.invoke(1)
        form.set_traders(game(p="Prapor", s="Skier"))
        self.assertEqual(form._listed(), ["Prapor", "Skier"])
        self.assertEqual(form.values()["excluded_traders"], [])

    def test_long_names_do_not_widen_the_panel(self):
        self.root.update_idletasks()
        widths = set()
        for names in ([], ["A trader with a very long name " * 3], ["Ref", "Skier"]):
            form = self.form(*names)
            form.update_idletasks()
            widths.add(form.winfo_reqwidth())
        self.assertEqual(len(widths), 1)
        self.assertEqual(form.trader_button["text"], "2 traders")


class Unsaved(WindowTest):
    def setUp(self):
        super().setUp()
        self.form = SettingsForm(self.root, dict(DEFAULTS), None)
        self.form.set_traders(game(r="Ref"))

    def says(self, text):
        self.assertEqual(self.form.unsaved.get(), text)

    def test_every_field_shows_until_it_is_reverted(self):
        form = self.form
        self.says("")
        for var, value in (
            (form.mode, "PvE"),
            (form.level, 40),
            (form.token, "PVP_x"),
            (form.hotkey, "F9"),
            (form.flea_gain, 1),
            (form.quest_level, 41),
            (form.ammo, "Best"),
            (form.intel, True),
            (form.remember, True),
        ):
            with self.subTest(value=value):
                old = var.get()
                var.set(value)
                self.says("Unsaved changes")
                var.set(old)
                self.says("")
        for shown in ("Unsaved changes", ""):
            form.trader_menu.invoke(0)
            self.says(shown)

    def test_half_typed_numbers_count_as_changes(self):
        for text in ("", "50x"):
            self.form.setvar(str(self.form.flea_gain), text)
            self.says("Unsaved changes")
        self.form.setvar(str(self.form.flea_gain), "5000")
        self.says("")

    def test_saving_makes_the_fields_the_new_start(self):
        self.form.remember.set(True)
        self.form.mark_saved()
        self.says("")
        self.form.remember.set(False)
        self.says("Unsaved changes")


class Table(WindowTest):
    def setUp(self):
        super().setUp()
        self.results = Results(self.root)
        self.table = self.results.table

    def click(self, col):
        self.root.tk.call(self.table.heading(col, "command"))

    def column(self, col):
        rows = self.table.get_children()
        if col == "#0":
            return [self.table.item(r, "text") for r in rows]
        return [str(self.table.set(r, col)) for r in rows]

    def test_default_order_is_action_then_name(self):
        self.results.show(
            [
                advice("zinc", Action.KEEP, 9),
                advice("Roubles", Action.MONEY),
                advice("Bolts", Action.TRADER, 1),
                advice("apple", Action.TRADER, 2),
                advice("Junk", Action.NONE),
                advice("Wires", Action.FLEA, 5),
                advice("Cord", Action.KEEP, 1),
            ]
        )
        self.assertEqual(
            self.column("#0"),
            ["Cord", "zinc", "Wires", "apple", "Bolts", "Junk", "Roubles"],
        )

    def test_numbers_sort_by_value_and_a_second_click_reverses(self):
        items = [
            advice("a", Action.FLEA, 950, per_slot=950),
            advice("b", Action.FLEA, 1_200_000, per_slot=20),
            advice("c", Action.FLEA, 12_000, per_slot=3000),
        ] + [advice("d", Action.FLEA, 50, per_slot=50)] * 10
        self.results.show(items)
        for col, expected in {
            "qty": "abcd",
            "each": "dacb",
            "total": "dacb",  # 10 x 50, then 950
            "slot": "bdac",
        }.items():
            with self.subTest(col):
                self.click(col)
                self.assertEqual("".join(self.column("#0")), expected)
                self.assertTrue(self.table.heading(col, "text").endswith(" ▲"))
        self.click("slot")
        self.assertEqual("".join(self.column("#0")), "cadb")
        self.assertEqual(self.table.heading("slot", "text"), "₽ / slot ▼")
        self.assertEqual(self.table.heading("qty", "text"), "Qty")

    def test_names_sort_without_case_and_the_order_lasts_across_scans(self):
        items = [advice(n, Action.FLEA) for n in ("beta", "Alpha", "Gamma")]
        self.click("#0")
        self.click("#0")
        for scan in (items, items[::-1], [*items, advice("delta", Action.KEEP)]):
            self.results.show(scan)
            names = self.column("#0")
            self.assertEqual(names, sorted(names, key=str.lower, reverse=True))

    def test_rows_split_by_need_for_fir_not_by_checkmark(self):
        self.results.show(
            [
                advice("x", Action.KEEP, fir=True, requires_fir=True),
                advice("x", Action.KEEP, fir=None, requires_fir=True),
                advice("x", Action.KEEP, fir=True),
                advice("x", Action.KEEP, fir=False),
            ]
        )
        self.assertEqual(self.column("#0"), ["x", "x"])
        self.assertEqual(sorted(self.column("fir")), ["No", "Yes"])
        self.assertEqual(self.column("qty"), ["2", "2"])

    def test_needed_for_gives_each_copy_its_own_reason(self):
        quest = [Need("Grenadier", 1, False, "quest")]
        self.results.show(
            [
                advice("x", Action.KEEP, where="1x Grenadier", needs=quest),
                advice("x", Action.KEEP, where="Good ammo"),
                advice("x", Action.KEEP, where="Good ammo"),
            ]
        )
        self.assertEqual(self.column("needs"), ["1x Grenadier", "Good ammo"])
        self.assertEqual(self.column("qty"), ["1", "2"])

    def test_sale_because_of_copies_elsewhere_says_so(self):
        quest = [Need("Grenadier", 2, False, "quest")]
        self.results.show(
            [advice("x", Action.TRADER, where="Prapor", needs=quest, elsewhere=2)]
        )
        self.assertEqual(self.column("needs"), ["2 seen elsewhere, for 2x Grenadier"])

    def test_stacks_count_every_unit(self):
        def stack(n, action, **more):
            return advice(
                "PS", action, 90 * n, per_slot=90 * n, count=n, where="Prapor", **more
            )

        need = [Need("Ammo run", 40, False, "quest")]
        self.results.show(
            [
                stack(60, Action.TRADER),
                stack(20, Action.TRADER),
                stack(60, Action.KEEP, needs=need, spare=20),
            ]
        )
        for col, expected in {
            "qty": ["60", "80"],
            "each": ["90", "90"],
            "total": ["5 400", "7 200"],
            "slot": ["5 400", "3 600"],
            "needs": ["40x Ammo run (20 to spare)", ""],
        }.items():
            with self.subTest(col):
                self.assertEqual(self.column(col), expected)
        self.assertIn("Sell 2 for 7 200 ₽", self.results.totals.get())
        self.assertIn("Prapor 7 200", self.results.totals.get())


class Labels(WindowTest):
    def setUp(self):
        super().setUp()
        self.overlay = Overlay.__new__(Overlay)  # its window is Windows only
        self.overlay.window = mock.Mock()
        self.overlay.canvas = tk.Canvas(self.root)
        self.overlay.fonts = {}

    def draw(self, screen, size, advices):
        """Each item's (box, its texts, their boxes, plates, outline colors)."""
        w, h = size
        dets = [
            Detection("x", 10 + n * w, 10, w, h, 1, False) for n in range(len(advices))
        ]
        self.overlay.show(*screen, dets, advices)
        c = self.overlay.canvas
        texts = [i for i in c.find_all() if c.type(i) == "text"]
        frames = [i for i in c.find_all() if c.type(i) == "rectangle"]
        outlines = [c.itemcget(i, "outline") for i in frames]
        plates = [c.coords(i) for i in frames if not c.itemcget(i, "outline")]
        return dets, texts, plates, [o for o in outlines if o]

    def test_labels_stay_inside_their_item(self):
        def need(source):
            return [Need(source, 1, False, "hideout")]

        advices = [
            advice("a", Action.KEEP, needs=need("Nutrition Unit 3")),
            advice("b", Action.KEEP, needs=need("Gunsmith")),
            advice("c", Action.TRADER, 12_345_678, where="Peacekeeper"),
            advice("d", Action.NONE),
        ]
        c = self.overlay.canvas
        for scaling in (96, 144, 216):  # Windows display scaling 100-225%
            self.root.tk.call("tk", "scaling", scaling / 72)
            self.overlay.fonts = {}
            for screen, slot in {
                (1920, 1080): 64,
                (2560, 1440): 85,
                (3840, 2160): 128,
            }.items():
                for size in ((slot, slot), (slot * 2, slot), (slot, slot // 3)):
                    with self.subTest(scaling=scaling, screen=screen, size=size):
                        dets, texts, plates, _ = self.draw(screen, size, advices)
                        self.assertEqual(len(texts), len(dets))
                        for d, (x0, y0, x1, y1) in zip(dets, plates):
                            self.assertGreaterEqual(min(x0 - d.x, y0 - d.y), 0)
                            self.assertLessEqual(x1, d.x + d.w)
                            self.assertLessEqual(y1, d.y + d.h)
                        lines = c.itemcget(texts[0], "text").split("\n")
                        self.assertEqual(len(lines), 1 if size[1] < slot else 2)

    def test_long_text_is_cut_and_fonts_are_reused(self):
        source = "The Survivalist Path - Unprotected but Dangerous"
        item = advice("a", Action.KEEP, needs=[Need(source, 1, False, "quest")])
        _, texts, _, _ = self.draw((1920, 1080), (64, 64), [item])
        second = self.overlay.canvas.itemcget(texts[0], "text").split("\n")[1]
        self.assertTrue(second.endswith("..."))
        self.assertTrue(source.startswith(second[:-3]))
        fonts = dict(self.overlay.fonts)
        self.draw((1920, 1080), (64, 64), [item] * 50)
        self.assertEqual(self.overlay.fonts, fonts)

    def test_no_label_where_none_fits(self):
        _, texts, _, outlines = self.draw(
            (1920, 1080), (12, 12), [advice("a", Action.NONE)]
        )
        self.assertEqual((len(texts), len(outlines)), (0, 1))

    def test_labels_replace_the_scanning_sign(self):
        o, c = self.overlay, self.overlay.canvas
        o.show_scanning(2560, 1440, (-2560, 0))
        o.window.geometry.assert_called_once_with("2560x1440+-2560+0")
        plate, text = c.find_all()  # the text on top
        self.assertEqual(c.itemcget(text, "text"), "Scanning...")
        x0, y0, x1, y1 = c.bbox(text)
        left, top, right, bottom = c.coords(plate)
        self.assertTrue(left < x0 < 1280 < x1 < right and 0 < top < y0 < y1 < bottom)
        self.assertTrue(o.visible)
        _, texts, _, _ = self.draw((2560, 1440), (85, 85), [advice("a", Action.NONE)])
        self.assertNotIn("Scanning", "".join(c.itemcget(t, "text") for t in texts))

    def test_hiding_notes_when_the_overlay_left_the_screen(self):
        o = self.overlay
        o.hidden_at = 0
        o.show_scanning(1920, 1080)
        with mock.patch.object(overlay_module.time, "monotonic", side_effect=[7]):
            o.hide()
            o.hide()  # already gone: keeps the time
        self.assertEqual((o.visible, o.hidden_at), (False, 7))

    def test_only_items_kept_for_a_fir_need_are_red(self):
        advices = [
            advice("a", Action.KEEP, requires_fir=True, needs=[Need("Q", 1, True, "")]),
            advice("b", Action.KEEP, fir=True),
            advice("c", Action.TRADER, fir=True),
        ]
        expected = [
            theme.FIR,
            theme.ACTION_COLORS[Action.KEEP],
            theme.ACTION_COLORS[Action.TRADER],
        ]
        _, texts, _, outlines = self.draw((1920, 1080), (64, 64), advices)
        self.assertEqual(outlines, expected)
        c = self.overlay.canvas
        self.assertEqual([c.itemcget(t, "fill") for t in texts], expected)


if __name__ == "__main__":
    unittest.main()
