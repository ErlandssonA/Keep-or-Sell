import unittest
from types import SimpleNamespace

from tarkov_inv_helper import advisor
from tarkov_inv_helper.advisor import Advisor, flea_fee

FLEA = {
    "enabled": True,
    "minPlayerLevel": 15,
    "sellOfferFeeRate": 0.05,
    "sellRequirementFeeRate": 0.05,
}


def item(iid, trader=0, flea=0, base=1000, types=(), w=1, h=1):
    return {
        "id": iid,
        "name": iid.title(),
        "shortName": iid,
        "types": list(types),
        "width": w,
        "height": h,
        "basePrice": base,
        "lastLowPrice": flea,
        "sellToTrader": [{"trader": "t1", "priceRUB": trader}] if trader else [],
    }


def game():
    items = {
        i["id"]: i
        for i in [
            item("bolts", trader=5000, flea=30000, base=20000),
            item("nuts", trader=4000, flea=8000, base=5000),
            item("ledx", trader=400000, types=["noFlea"]),
            item("cheap", trader=100, flea=0),
            item("junk"),
            item("big", trader=10000, w=2, h=2),
        ]
    }
    tasks = {
        "t-done": {
            "id": "t-done",
            "name": "Done task",
            "objectives": [
                {"id": "o1", "type": "giveItem", "items": ["nuts"], "count": 5}
            ],
        },
        "t-open": {
            "id": "t-open",
            "name": "Open task",
            "objectives": [
                # find + give pair for the same item counts once
                {
                    "id": "o2",
                    "type": "findItem",
                    "items": ["bolts"],
                    "count": 2,
                    "foundInRaid": True,
                },
                {
                    "id": "o3",
                    "type": "giveItem",
                    "items": ["bolts"],
                    "count": 2,
                    "foundInRaid": True,
                },
                # "hand over any of many items" never blocks a sale
                {
                    "id": "o4",
                    "type": "giveItem",
                    "items": [f"x{i}" for i in range(9)] + ["cheap"],
                    "count": 1,
                },
            ],
        },
        "t-usec": {
            "id": "t-usec",
            "name": "USEC only",
            "factionName": "USEC",
            "objectives": [
                {"id": "o5", "type": "giveItem", "items": ["ledx"], "count": 1}
            ],
        },
    }
    stations = {
        "s1": {
            "name": "Medstation",
            "levels": [
                {
                    "id": "s1-1",
                    "level": 1,
                    "itemRequirements": [
                        {"id": "r1", "item": "ledx", "count": 1, "attributes": {}},
                        {
                            "id": "r2",
                            "item": "5449016a4bdc2d6f028b456f",
                            "count": 9,
                            "attributes": {},
                        },
                    ],
                }
            ],
        }
    }
    return SimpleNamespace(
        items=items,
        traders={"t1": "Therapist"},
        tasks=tasks,
        stations=stations,
        flea=FLEA,
    )


PROGRESS = {
    "playerLevel": 20,
    "pmcFaction": "BEAR",
    "tasksProgress": [{"id": "t-done", "complete": True}],
    "taskObjectivesProgress": [{"id": "o3", "count": 1}],
    "hideoutModulesProgress": [],
    "hideoutPartsProgress": [],
}


class FleaFee(unittest.TestCase):
    def test_at_base_price_fee_is_both_rates(self):
        self.assertEqual(flea_fee(10_000, 10_000, 0.05, 0.05), 1000)

    def test_fee_grows_with_price_and_intel_center_cuts_it(self):
        self.assertGreater(
            flea_fee(60_000, 10_000, 0.05, 0.05), flea_fee(30_000, 10_000, 0.05, 0.05)
        )
        self.assertEqual(flea_fee(10_000, 10_000, 0.05, 0.05, intel3=True), 700)


class Needs(unittest.TestCase):
    def test_progress_filters_done_tasks_objectives_faction_and_money(self):
        needs = advisor.collect_needs(game(), PROGRESS)
        self.assertNotIn("nuts", needs)  # task done
        self.assertEqual([n.count for n in needs["bolts"]], [1])  # 2 asked, 1 handed in
        self.assertNotIn("cheap", needs)  # one of many options
        self.assertEqual(
            [n.source for n in needs["ledx"]], ["Medstation 1"]
        )  # USEC task skipped
        self.assertNotIn("5449016a4bdc2d6f028b456f", needs)

    def test_without_progress_all_tasks_count(self):
        needs = advisor.collect_needs(game(), None)
        self.assertIn("nuts", needs)
        self.assertEqual(len(needs["ledx"]), 2)


class Advise(unittest.TestCase):
    def setUp(self):
        self.adv = Advisor(game(), PROGRESS, {"flea_min_gain": 5000})

    def test_keeps_only_what_is_needed(self):
        out = self.adv.advise([("bolts", True), ("bolts", True)])
        self.assertEqual([a.action for a in out], ["KEEP", "FLEA"])

    def test_not_fir_copy_cannot_fill_fir_need(self):
        out = self.adv.advise([("bolts", False), ("bolts", None)])
        self.assertEqual([a.action for a in out], ["FLEA", "KEEP"])

    def test_flea_needs_to_beat_trader_by_the_margin(self):
        a = self.adv.advise([("nuts", None)])[0]
        self.assertEqual(a.action, "TRADER")  # flea net < 4000 + 5000
        self.assertEqual((a.where, a.price), ("Therapist", 4000))

    def test_no_flea_items_and_no_buyer(self):
        ledx, junk = (
            self.adv.advise([("ledx", None), ("ledx", None)])[1],
            self.adv.advise([("junk", None)])[0],
        )
        self.assertEqual((ledx.action, ledx.price), ("TRADER", 400000))
        self.assertEqual(junk.action, "NONE")

    def test_price_per_slot(self):
        self.assertEqual(self.adv.advise([("big", None)])[0].per_slot, 2500)

    def test_low_level_has_no_flea(self):
        adv = Advisor(game(), None, {"player_level": 10})
        self.assertEqual(adv.advise([("nuts", None)])[0].flea_net, 0)

    def test_labels(self):
        keep, flea = self.adv.advise([("bolts", True), ("bolts", True)])
        self.assertEqual(advisor.label(keep), ("KEEP Quest", "Open task"))
        self.assertEqual(advisor.label(flea)[1], "Flea")


class Ammo(unittest.TestCase):
    def setUp(self):
        g = game()

        def ammo(iid, pen):
            it = item(iid, trader=300, types=["ammo", "noFlea"])
            it["properties"] = {"penetrationPower": pen}
            return it

        g.items["ssa"] = ammo("ssa", 57)
        g.items["ps"] = ammo("ps", 28)
        pack = item("pack", trader=9000, types=["ammo", "ammoBox", "noFlea"])
        pack["containsItems"] = [{"item": {"id": "ssa"}, "count": 50}]
        g.items["pack"] = pack
        self.g = g

    def test_good_ammo_and_packs_of_it_are_kept(self):
        out = Advisor(self.g).advise([("ssa", None), ("ps", None), ("pack", None)])
        self.assertEqual([a.action for a in out], ["KEEP", "TRADER", "KEEP"])
        self.assertEqual(advisor.label(out[0]), ("KEEP Ammo", "Pen 57"))
        self.assertEqual(out[2].pen, 57)

    def test_cutoff_is_a_setting_and_zero_turns_it_off(self):
        out = Advisor(self.g, None, {"ammo_keep_pen": 0}).advise([("ssa", None)])
        self.assertEqual(out[0].action, "TRADER")
        out = Advisor(self.g, None, {"ammo_keep_pen": 25}).advise([("ps", None)])
        self.assertEqual(out[0].action, "KEEP")

    def test_unknown_pack_round_and_missing_penetration_do_not_keep(self):
        self.g.items["unknown-pack"] = item(
            "unknown-pack", trader=9000, types=["ammo", "ammoBox"]
        )
        self.g.items["unknown-pack"]["containsItems"] = [
            {"item": {"id": "missing-round"}, "count": 50}
        ]
        self.g.items["missing-pen"] = item("missing-pen", trader=300, types=["ammo"])
        self.g.items["missing-pen"]["properties"] = {"penetrationPower": None}
        out = Advisor(self.g).advise([("unknown-pack", None), ("missing-pen", None)])
        self.assertEqual([a.action for a in out], ["TRADER", "TRADER"])
        self.assertEqual([a.pen for a in out], [0, 0])

    def test_negative_cutoff_is_treated_as_off(self):
        out = Advisor(self.g, None, {"ammo_keep_pen": -1}).advise([("ssa", None)])
        self.assertEqual(out[0].action, "TRADER")


if __name__ == "__main__":
    unittest.main()
