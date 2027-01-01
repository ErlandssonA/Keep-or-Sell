"""Leaving out removed quests, and every way the list of them can fail."""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import requests

from keep_or_sell import gamedata, net
from keep_or_sell.advisor import collect_needs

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
    quests = [{"id": t, "name": t} for t in TASKS if t not in removed]
    quests += [{"id": t, "removedFromGame": True} for t in removed]
    return {"schemaVersion": 2, "quests": quests}


GOOD = quest_list("t0", "gone-everywhere")
OLD = quest_list("t1")
BAD = {
    "not an object": [],
    "null": None,
    "empty": {},
    "other schema": {**GOOD, "schemaVersion": 3},
    "no quests": {"schemaVersion": 2},
    "empty list": {"schemaVersion": 2, "quests": []},
    "quests not a list": {"schemaVersion": 2, "quests": {"t0": {}}},
    "quest not an object": {"schemaVersion": 2, "quests": ["t0"]},
    "quest without id": {"schemaVersion": 2, "quests": [{"removedFromGame": True}]},
    "flag not a bool": {
        "schemaVersion": 2,
        "quests": [{"id": "t0", "removedFromGame": "no"}],
    },
    "no flags at all": quest_list(),
    "removes too much": quest_list("t0", "t1", "t2", "t3"),
}
ERRORS = {
    "offline": requests.ConnectionError("offline"),
    "timeout": requests.Timeout("slow"),
    "http error": requests.HTTPError("503"),
    "not json": requests.JSONDecodeError("bad", "<html>", 0),
}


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
        for name, copy in {**BAD, "cut short": '{"schemaVersion": 2, "qu'}.items():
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


if __name__ == "__main__":
    unittest.main()
