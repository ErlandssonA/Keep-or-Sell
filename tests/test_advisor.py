import unittest
from types import SimpleNamespace

from keep_or_sell import advisor
from keep_or_sell.advisor import Advisor, flea_fee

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


class IntelligenceCenter(unittest.TestCase):
    def setUp(self):
        self.game = game()
        levels = [{"id": "ic-2", "level": 2, "bonuses": [{"type": "Other"}]}]
        cut = {"type": "RagfairCommission", "value": -0.3}
        levels.append({"id": "ic-3", "level": 3, "bonuses": [cut]})
        self.game.stations["ic"] = {"name": "Any language", "levels": levels}

    def test_progress_decides_when_there_is_some(self):
        def cut(*modules, setting=False):
            rows = [{"id": i, "complete": done} for i, done in modules]
            progress = {**PROGRESS, "hideoutModulesProgress": rows}
            return Advisor(self.game, progress, {"intel_center_3": setting}).intel3

        self.assertTrue(cut(("ic-2", True), ("ic-3", True)))
        self.assertFalse(cut(("ic-2", True), ("ic-3", False), setting=True))
        self.assertFalse(cut(("ic-2", True), setting=True))

    def test_setting_decides_without_progress(self):
        adv = Advisor(self.game, None, {"intel_center_3": True})
        self.assertTrue(adv.intel3)
        self.assertFalse(Advisor(self.game, None, {}).intel3)
        bolts = self.game.items["bolts"]
        fees = [30000 - a.price(bolts)[2] for a in (Advisor(self.game), adv)]
        self.assertAlmostEqual(fees[1], fees[0] * 0.7, delta=1)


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

    def test_quests_above_level_cutoff_are_skipped(self):
        g = game()
        g.tasks["t-open"]["minPlayerLevel"] = 10
        g.tasks["t-done"]["taskRequirements"] = [{"task": "t-open"}]
        g.tasks["t-open"]["taskRequirements"] = [{"task": "t-done"}]  # a loop
        self.assertEqual(advisor.unlock_levels(g.tasks)["t-done"], 10)
        needs = advisor.collect_needs(g, None, 9)
        self.assertNotIn("bolts", needs)
        self.assertNotIn("nuts", needs)  # unlocks after t-open
        self.assertIn("ledx", needs)  # hideout needs stay
        self.assertIn("bolts", advisor.collect_needs(g, None, 10))


class Advise(unittest.TestCase):
    def setUp(self):
        self.adv = Advisor(game(), PROGRESS, {"flea_min_gain": 5000})

    def test_keeps_only_what_is_needed(self):
        out = self.adv.advise([("bolts", True), ("bolts", True)])
        self.assertEqual([a.action for a in out], ["KEEP", "FLEA"])

    def test_not_fir_copy_cannot_fill_fir_need(self):
        out = self.adv.advise([("bolts", False), ("bolts", None)])
        self.assertEqual([a.action for a in out], ["FLEA", "KEEP"])

    def test_every_unsure_copy_is_kept_until_a_sure_one_fills_the_fir_need(self):
        out = self.adv.advise([("bolts", None), ("bolts", None)])
        self.assertEqual([a.action for a in out], ["KEEP", "KEEP"])

    def test_sure_fir_copy_fills_a_fir_need_before_an_unsure_one(self):
        out = self.adv.advise([("bolts", None), ("nuts", None), ("bolts", True)])
        self.assertEqual([a.item_id for a in out], ["bolts", "nuts", "bolts"])
        self.assertEqual([a.action for a in out], ["FLEA", "TRADER", "KEEP"])
        self.assertEqual([a.requires_fir for a in out], [False, False, True])

    def test_copy_kept_for_a_fir_need_says_so_and_names_it(self):
        g = game()
        bolts = {"id": "r9", "item": "bolts", "count": 1, "attributes": {}}
        g.stations["s1"]["levels"][0]["itemRequirements"].append(bolts)
        g.tasks["t-done"]["objectives"][0]["items"] = ["bolts"]  # not FIR, listed first
        out = Advisor(g, {"taskObjectivesProgress": [{"id": "o1", "count": 4}]}).advise(
            [("bolts", True)] * 2 + [("bolts", False)] * 2 + [("bolts", True)]
        )
        self.assertEqual([a.action for a in out], ["KEEP"] * 4 + ["FLEA"])
        self.assertEqual([a.requires_fir for a in out], [True] * 2 + [False] * 3)
        self.assertEqual(
            [advisor.label(a)[1] for a in out[:4]],
            ["Open task"] * 2 + ["Done task"] * 2,
        )

    def test_flea_needs_to_beat_trader_by_the_margin(self):
        a = self.adv.advise([("nuts", None)])[0]
        self.assertEqual(a.action, "TRADER")  # flea net < 4000 + 5000
        self.assertEqual((a.where, a.price), ("Therapist", 4000))

    def test_trader_price_follows_the_loyalty_level(self):
        g = game()
        g.items["nuts"]["sellToTrader"][0]["rates"] = [
            (1, 1, 1),
            (2, 12, 0.46 / 0.44),
            (4, 40, 0.5 / 0.44),
        ]

        def pays(level, **progress):
            adv = Advisor(g, {"playerLevel": level, **progress})
            return adv.price(g.items["nuts"])[1]

        self.assertEqual(
            [pays(n) for n in (1, 11, 12, 39, 40)], [4000, 4000, 4182, 4182, 4545]
        )
        known = [{"id": "t1", "level": 2, "reputation": 0.6}]  # from TarkovTracker
        self.assertEqual(pays(60, tradersProgress=known), 4182)
        self.assertEqual(pays(1, tradersProgress=known), 4182)
        other = [{"id": "t2", "level": 3}]  # TarkovTracker leaves out level 1
        self.assertEqual(pays(60, tradersProgress=other), 4000)
        self.assertEqual(pays(60, tradersProgress=[]), 4545)

    def test_flea_value_is_the_lower_of_lowest_offer_and_average(self):
        g = game()
        adv, bolts = Advisor(g), g.items["bolts"]
        normal = adv.price(bolts)[2]
        for low, average, same in (
            (30000, None, True),
            (None, 30000, True),
            (30000, 90000, True),
            (300000, 30000, True),  # one offer left, far above what it sells for
            (None, None, False),
        ):
            with self.subTest(low=low, average=average):
                bolts.update(lastLowPrice=low, avg24hPrice=average)
                self.assertEqual(adv.price(bolts)[2], normal if same else 0)

    def test_excluded_traders_are_never_advised(self):
        adv = Advisor(game(), PROGRESS, {"excluded_traders": ["Therapist", "Gone"]})
        out = adv.advise([(i, False) for i in ("nuts", "cheap", "big", "junk")])
        self.assertEqual([a.action for a in out], ["FLEA", "NONE", "NONE", "NONE"])
        self.assertEqual({a.trader for a in out}, {""})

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

    def test_holds_for_flea_level_when_close_and_worth_it(self):
        g = game()
        g.items["bolts"]["minLevelForFlea"] = 25  # trader 5000, flea net ~28k

        def advise(level, iid="bolts"):
            done = [{"id": t, "complete": True} for t in ("t-open", "t-done")]
            progress = {"playerLevel": level, "tasksProgress": done}
            adv = Advisor(g, progress, {"flea_min_gain": 5000})
            return adv.advise([(iid, None)])[0]

        surplus = Advisor(g, {"playerLevel": 23}).advise([("bolts", True)] * 3)[2]
        self.assertEqual((surplus.flea_level, surplus.needs), (25, []))
        a = advise(23)
        self.assertEqual((a.action, a.flea_level, a.flea_net), ("KEEP", 25, 0))
        self.assertEqual(advisor.label(a)[0], "KEEP Flea")
        self.assertIn("level 25", a.where)
        self.assertEqual(advise(21).action, "TRADER")  # 4 levels: too far
        self.assertEqual(advise(25).action, "FLEA")
        # nuts: flea beats the trader by ~3.3k, under 5k per level to go
        self.assertEqual(advise(13, "nuts").action, "TRADER")

    def test_a_stack_has_the_value_of_all_its_units(self):
        a = self.adv.advise([("big", None)], [3])[0]
        self.assertEqual((a.action, a.price, a.per_slot), ("TRADER", 30000, 7500))
        # one unit gains about 3.3k on the flea, two gain more than the 5k margin
        one, two = self.adv.advise([("nuts", None)] * 2, [1, 2])
        self.assertEqual((one.action, one.price), ("TRADER", 4000))
        unit = 8000 - flea_fee(8000, 5000, 0.05, 0.05)
        self.assertEqual((two.action, two.price), ("FLEA", 2 * unit))
        self.assertAlmostEqual(
            flea_fee(8000 * 60, 5000 * 60, 0.05, 0.05), 60 * (8000 - unit), delta=60
        )

    def test_units_of_a_stack_fill_needs(self):
        def advise(*stacks):
            return Advisor(g, None).advise(
                [("cheap", fir) for fir, _ in stacks], [n for _, n in stacks]
            )

        g = game()
        need = g.tasks["t-open"]["objectives"][2]
        need |= {"items": ["cheap"], "count": 100}
        out = advise((False, 60), (False, 60), (False, 60))
        self.assertEqual([a.action for a in out], ["KEEP", "KEEP", "TRADER"])
        self.assertEqual([a.spare for a in out], [0, 20, 0])
        need["foundInRaid"] = True
        fir = {"id": "o9", "type": "giveItem", "items": ["cheap"], "count": 30}
        g.tasks["t-open"]["objectives"].append(fir)
        # 100 found in raid and 30 of any kind: a stack can fill both
        out = advise((False, 20), (True, 60), (True, 60))
        self.assertEqual([a.action for a in out], ["KEEP"] * 3)
        self.assertEqual([a.requires_fir for a in out], [False, True, True])
        self.assertEqual([a.spare for a in out], [0, 0, 10])

    def test_copies_elsewhere_leave_less_for_new_ones(self):
        def advise(fir, kept, elsewhere):
            (a,) = self.adv.advise([("bolts", fir)], [1], [kept], {"bolts": elsewhere})
            return str(a.action), a.elsewhere, a.filled

        # one more is needed, found in raid
        self.assertEqual(advise(True, (0, 0), (0, 0)), ("KEEP", 0, (1, 0)))
        self.assertEqual(advise(True, (0, 0), (1, 0)), ("FLEA", 1, (0, 0)))
        self.assertEqual(advise(None, (1, 0), (1, 0)), ("KEEP", 0, (1, 0)))
        self.assertEqual(advise(False, (0, 0), (1, 0)), ("FLEA", 0, (0, 0)))

    def test_labels(self):
        keep, flea = self.adv.advise([("bolts", True), ("bolts", True)])
        self.assertEqual(advisor.label(keep), ("KEEP Quest", "Open task"))
        self.assertEqual(advisor.label(flea)[1], "Flea")
        flea.elsewhere = 2
        self.assertEqual(advisor.label(flea)[1:], ("Flea", "2 elsewhere"))


class Ammo(unittest.TestCase):
    def setUp(self):
        g = game()

        def ammo(iid, caliber, pen):
            it = item(iid, trader=300, types=["ammo", "noFlea"])
            it["properties"] = {"caliber": caliber, "penetrationPower": pen}
            g.items[iid] = it

        ammo("pbp", "Caliber9x19PARA", 39)
        ammo("ap63", "Caliber9x19PARA", 30)
        ammo("pst", "Caliber9x19PARA", 20)
        ammo("m993", "Caliber762x51", 65)
        ammo("m61", "Caliber762x51", 60)
        ammo("bcp", "Caliber762x51", 37)
        ammo("flare", "Caliber26x75", 0)
        pack = item("pack", trader=9000, types=["ammo", "ammoBox", "noFlea"])
        pack["containsItems"] = [{"item": "ap63", "count": 50}]
        g.items["pack"] = pack
        self.g = g

    def actions(self, mode, ids):
        out = Advisor(self.g, None, {"ammo_keep": mode}).advise(
            [(i, None) for i in ids]
        )
        return [a.action for a in out]

    def test_judged_within_its_caliber(self):
        # 9x19 AP 6.3 (30) is kept, 7.62x51 BCP FMJ (37) is not: its caliber does better
        ids = ["pbp", "ap63", "pst", "m993", "m61", "bcp", "flare", "pack"]
        self.assertEqual(
            self.actions("good", ids),
            ["KEEP", "KEEP", "TRADER", "KEEP", "KEEP", "TRADER", "TRADER", "KEEP"],
        )

    def test_modes(self):
        ids = ["pbp", "ap63", "m61", "bcp"]
        self.assertEqual(
            self.actions("best", ids), ["KEEP", "TRADER", "KEEP", "TRADER"]
        )
        self.assertEqual(self.actions("most", ids), ["KEEP", "KEEP", "KEEP", "KEEP"])
        self.assertEqual(self.actions("off", ids), ["TRADER"] * 4)

    def test_label_shows_rank_in_caliber(self):
        a = Advisor(self.g).advise([("ap63", None)])[0]
        self.assertEqual(advisor.label(a), ("KEEP Ammo", "Pen 30 #2/3"))

    def test_surplus_is_kept_as_ammo_not_for_the_quest(self):
        self.g.tasks["t-done"]["objectives"][0].update(items=["pbp"], count=1)
        quest, ammo = Advisor(self.g).advise([("pbp", None)] * 2)
        self.assertEqual(advisor.label(quest), ("KEEP Quest", "Done task"))
        self.assertEqual(advisor.label(ammo), ("KEEP Ammo", "Pen 39 #1/3"))
        self.assertEqual(ammo.needs, [])
        self.assertIn("Good ammo", ammo.where)

    def test_unknown_pack_round_and_missing_penetration_do_not_keep(self):
        self.g.items["unknown-pack"] = item(
            "unknown-pack", trader=9000, types=["ammo", "ammoBox"]
        )
        self.g.items["unknown-pack"]["containsItems"] = [
            {"item": "missing-round", "count": 50}
        ]
        self.g.items["missing-pen"] = item("missing-pen", trader=300, types=["ammo"])
        self.g.items["missing-pen"]["properties"] = {
            "caliber": "Caliber9x19PARA",
            "penetrationPower": None,
        }
        self.assertEqual(
            self.actions("good", ["unknown-pack", "missing-pen"]), ["TRADER", "TRADER"]
        )


if __name__ == "__main__":
    unittest.main()
