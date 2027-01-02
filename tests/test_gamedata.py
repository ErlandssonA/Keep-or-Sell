"""Leaving out removed quests, PvP Seasonal prices, and how both can fail."""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import requests

from keep_or_sell import gamedata, net
from keep_or_sell.advisor import Advisor, collect_needs, flea_fee

TASKS = {
    f"t{n}": {
        "id": f"t{n}",
        "name": f"t{n} name",
        "objectives": [
            {"id": f"o{n}", "type": "giveItem", "items": ["bolts"], "count": 1}
        ],
    }
    for n in range(20)
}


def quest_list(*removed):
    return {"schemaVersion": 1, "removed": [{"id": t, "name": t} for t in removed]}


GOOD = quest_list("t0", "gone-everywhere")
OLD = quest_list("t1")
BAD = {
    "not an object": [],
    "null": None,
    "empty": {},
    "other schema": {**GOOD, "schemaVersion": 2},
    "the list used before ours": {
        "schemaVersion": 2,
        "quests": [{"id": "t0", "removedFromGame": True}, {"id": "t1"}],
    },
    "no quests": {"schemaVersion": 1},
    "empty list": quest_list(),
    "quests not a list": {"schemaVersion": 1, "removed": {"t0": {}}},
    "quest not an object": {"schemaVersion": 1, "removed": ["t0"]},
    "quest without id": {"schemaVersion": 1, "removed": [{"name": "t0"}]},
    "removes too much": quest_list("t0", "t1", "t2", "t3"),
}
ERRORS = {
    "offline": requests.ConnectionError("offline"),
    "timeout": requests.Timeout("slow"),
    "http error": requests.HTTPError("503"),
    "not json": requests.JSONDecodeError("bad", "<html>", 0),
}


class TraderRates(unittest.TestCase):
    def test_pay_is_compared_to_level_1(self):
        def rates(*levels):
            return gamedata._trader_rates(
                {
                    "levels": [
                        {"level": n, "requiredPlayerLevel": need, "payRate": rate}
                        for n, need, rate in levels
                    ]
                }
            )

        self.assertEqual(
            rates((1, 1, 0.4), (2, 15, 0.45), (4, 35, 0.5)),
            [(1, 1, 1), (2, 15, 0.45 / 0.4), (4, 35, 0.5 / 0.4)],
        )
        fence = rates((0, 1, 0.25), (1, 1, 0.25), (2, 1, 0.25))
        self.assertEqual({rate for *_, rate in fence}, {1})
        self.assertEqual(rates(), [])
        self.assertEqual(rates((1, 1, 0)), [])  # buys nothing
        self.assertEqual(
            rates((1, 1, 0.4), (None, 9, 0.5), (2, None, 0.5), (3, 9, None)),
            [(1, 1, 1)],
        )
        self.assertEqual(gamedata._trader_rates({"levels": [{"level": 1}]}), [])


class RemovedQuests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cache = Path(folder.name) / "removed_quests.json"
        self.answer = GOOD  # what the quest list's site sends, or raises
        self.fetched = 0

        def get_json(url, **_):
            if url == gamedata.QUESTS:
                self.fetched += 1
                if isinstance(self.answer, Exception):
                    raise self.answer
                return self.answer
            name = url.rsplit("/", 1)[1]
            data = {
                "items": {"fleaMarket": {}, "items": {}},
                "tasks": {"tasks": TASKS},
            }
            return {"data": data.get(name, {})}

        for patch in (
            mock.patch.object(gamedata, "data_dir", return_value=Path(folder.name)),
            mock.patch.object(gamedata, "get_json", get_json),
            mock.patch.object(net, "get_json", get_json),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def save(self, data, age=0):
        self.cache.write_text(data if isinstance(data, str) else json.dumps(data))
        when = self.cache.stat().st_mtime - age
        os.utime(self.cache, (when, when))

    def load(self, removed, warns, mode="regular"):
        """Load, and check which quests are left out and if the user is told."""
        game = gamedata.GameData(mode)
        self.assertEqual(TASKS.keys() - game.tasks.keys(), set(removed))
        self.assertEqual(game.warning, gamedata.NO_QUEST_LIST if warns else "")
        return game

    def test_removed_quests_need_nothing_in_both_modes(self):
        for mode in ("regular", "pve"):
            with self.subTest(mode):
                needs = collect_needs(self.load({"t0"}, False, mode), None)
                self.assertEqual(len(needs["bolts"]), len(TASKS) - 1)
        self.assertEqual(self.fetched, 1)  # shared, and cached for 6 hours

    def test_failure_without_a_copy_keeps_every_quest_and_warns(self):
        for name, answer in {**BAD, **ERRORS}.items():
            with self.subTest(name), self.assertLogs(gamedata.log):
                self.answer = answer
                self.load(set(), True)
                self.assertFalse(self.cache.exists())
        self.answer = GOOD
        self.load({"t0"}, False)  # recovers, and the warning goes away

    def test_failure_uses_the_old_copy_and_never_replaces_it(self):
        for name, answer in {**BAD, **ERRORS}.items():
            with self.subTest(name), self.assertLogs(gamedata.log):
                self.save(OLD, age=30 * 24 * 3600)
                self.answer = answer
                self.load({"t1"}, False)
                self.assertEqual(json.loads(self.cache.read_text()), OLD)

    def test_bad_copy_is_never_used_however_fresh(self):
        for name, copy in {**BAD, "cut short": '{"schemaVersion": 1, "re'}.items():
            with self.subTest(name):
                self.save(copy)
                self.answer = GOOD
                self.load({"t0"}, False)
                self.save(copy)
                self.answer = ERRORS["offline"]
                with self.assertLogs(gamedata.log):
                    self.load(set(), True)

    def test_unexpected_error_does_not_stop_loading(self):
        with (
            mock.patch.object(gamedata, "_removed_ids", side_effect=KeyError("bug")),
            self.assertLogs(gamedata.log),
        ):
            self.load(set(), True)

    def test_hanging_site_is_given_up_on(self):
        release = threading.Event()
        self.addCleanup(release.set)
        with (
            mock.patch.object(net, "get_json", lambda *_, **__: release.wait(30)),
            mock.patch.object(gamedata, "QUESTS_TIMEOUT", 0.05),
            self.assertLogs(gamedata.log),
        ):
            self.load(set(), True)


def season_data():
    """What tarkov.dev sends for PvP Seasonal, by endpoint."""
    items = {
        # the items endpoint gives the euros as if they were roubles
        "scope": {"basePrice": 20000, "lastLowPrice": 200, "avg24hPrice": 210},
        "unlisted": {"basePrice": 20000, "lastLowPrice": 90000, "avg24hPrice": 9},
        "euro": {"basePrice": 128},
        "dollar": {"basePrice": 123},
    }
    for item_id, item in items.items():
        item |= {"id": item_id, "name": item_id, "shortName": item_id, "types": []}
        item["sellToTrader"] = [{"trader": "t", "priceRUB": 9000}]
    rates = {"sellOfferFeeRate": 0.07, "sellRequirementFeeRate": 0.07}
    flea = {"allowedCurrencies": ["EUR"], "minPlayerLevel": 1, **rates}
    offers = {
        "EUR": {"lastLowPrice": 200, "avg24hPrice": 210},
        "USD": {"lastLowPrice": 1, "avg24hPrice": 1},  # not allowed on this flea
    }
    return {
        "items": {"items": items, "fleaMarket": flea},
        "traders": {"t": {"name": "t", "normalizedName": "t"}},
        "tasks": {"tasks": TASKS},
        "hideout": {"s": {"name": "s", "levels": []}},
        "prices": {
            "currencies": {"EUR": "euro", "USD": "dollar"},
            "prices": {"scope": offers},
        },
    }


class Season(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = season_data()  # an exception or whole answer is sent as it is

        def get_json(url, **_):
            if url == gamedata.QUESTS:
                return GOOD
            self.assertIn("/pvp-season/", url)  # never the prices of another mode
            name = url.rsplit("/", 1)[1]
            data = self.data.get(name, {"some": "text"})
            if isinstance(data, Exception):
                raise data
            return {"data": data}

        for patch in (
            mock.patch.object(gamedata, "data_dir", return_value=Path(folder.name)),
            mock.patch.object(gamedata, "get_json", get_json),
            mock.patch.object(net, "get_json", get_json),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def load(self):
        return gamedata.GameData("pvp-season", force=True)

    def test_flea_prices_are_euros_in_roubles_or_none(self):
        game = self.load()
        scope, unlisted = game.items["scope"], game.items["unlisted"]
        self.assertEqual((scope["lastLowPrice"], scope["avg24hPrice"]), (25600, 26880))
        self.assertEqual(
            (unlisted["lastLowPrice"], unlisted["avg24hPrice"]), (None,) * 2
        )
        self.assertNotIn("t0", game.tasks)  # removed quests are left out here too
        self.assertEqual(game.warning, gamedata.FEW_SEASON_PRICES)  # 1 of 4 items
        for name in ("unlisted", "euro"):
            self.data["prices"]["prices"][name] = {"EUR": {"lastLowPrice": 1}}
        self.assertEqual(self.load().warning, "")

    def test_advice_uses_the_seasons_fee_and_flea_level(self):
        advisor = Advisor(self.load(), None, {"player_level": 1})
        scope, unlisted = advisor.advise([("scope", None), ("unlisted", None)])
        net_price = 25600 - flea_fee(25600, 20000, 0.07, 0.07)
        self.assertEqual((scope.action, scope.price), ("FLEA", net_price))
        self.assertEqual((unlisted.action, unlisted.price), ("TRADER", 9000))

    def test_trader_prices_use_the_loyalty_levels_of_the_mode(self):
        self.data["traders"]["t"]["levels"] = [
            {"level": 1, "requiredPlayerLevel": 1, "payRate": 0.4},
            {"level": 2, "requiredPlayerLevel": 15, "payRate": 0.5},
        ]
        game = self.load()
        pays = [
            Advisor(game, None, {"player_level": n}).price(game.items["scope"])[1]
            for n in (14, 15)
        ]
        self.assertEqual(pays, [9000, 11250])

    def test_no_exchange_rate_stops_the_load(self):
        for currencies in ({}, {"EUR": "gone"}, {"EUR": "scope"}):
            with self.subTest(currencies):
                self.data["prices"]["currencies"] = currencies
                self.data["items"]["items"]["scope"]["basePrice"] = 0
                with self.assertRaisesRegex(ValueError, "exchange rate"):
                    self.load()

    def test_season_that_is_over_says_so_and_old_copies_are_not_used(self):
        self.load()
        gone = requests.Response()
        gone.status_code = 404
        good = self.data
        for name, empty in {
            "items": {"items": {}, "fleaMarket": {}},
            "prices": {"prices": {}, "currencies": {}},
            "tasks": {"tasks": {}},
            "hideout": {},
        }.items():
            for answer in (requests.HTTPError(response=gone), empty):
                with self.subTest(name, answer=answer):
                    self.data = {**good, name: answer}
                    with (
                        mock.patch.object(gamedata, "TASKS_TTL", 0),
                        self.assertRaisesRegex(gamedata.NoSeason, "Pick another mode"),
                    ):
                        self.load()

    def test_prices_that_fail_without_a_copy_stop_the_load(self):
        self.data["prices"] = requests.ConnectionError("offline")
        with self.assertRaises(requests.ConnectionError):
            self.load()


if __name__ == "__main__":
    unittest.main()
