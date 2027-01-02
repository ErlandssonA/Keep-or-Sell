"""The script that makes the list of removed quests, without the network."""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

from keep_or_sell import gamedata

SCRIPT = Path(__file__).parent.parent / ".github" / "scripts" / "removed_quests.py"
spec = importlib.util.spec_from_file_location("removed_quests", SCRIPT)
rq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rq)

MARK = [{"ns": 10, "title": "Template:Historical content"}]


def tasks(count=500):
    return {
        f"t{n}": {"id": f"t{n}", "wikiLink": f"{rq.WIKI}/wiki/Quest_{n}"}
        for n in range(count)
    }


def answer(*pages, **query):
    return {"batchcomplete": True, "query": {"pages": list(pages), **query}}


class Titles(unittest.TestCase):
    def test_links(self):
        for link, title in {
            "/wiki/First_in_Line": "First in Line",
            "/wiki/Is_This_a_Reference%3F": "Is This a Reference?",
            "/wiki/Hindsight_20%2F20": "Hindsight 20/20",
            "/wiki/What%E2%80%99s_on_the_Flash_Drive%3F": (
                "What\u2019s on the Flash Drive?"
            ),
            "/wiki/Drip-Out_-_Part_1#Guide": "Drip-Out - Part 1",
            "/wiki/": None,
            "/f/p/123": None,
        }.items():
            with self.subTest(link):
                self.assertEqual(rq.page_title(rq.WIKI + link), title)
        self.assertIsNone(rq.page_title(None))
        self.assertIsNone(rq.page_title("https://example.com/wiki/Debut"))


class WikiAnswers(unittest.TestCase):
    def test_only_the_template_counts(self):
        found = rq.read_pages(
            answer(
                {"title": "Gone", "templates": MARK},
                {"title": "Historical content"},
                {"title": "No page", "missing": True},
            ),
            ["Gone", "Historical content", "No page"],
        )
        expected = {"Gone": True, "Historical content": False, "No page": None}
        self.assertEqual(found, expected)

    def test_follows_normalized_titles_and_redirects(self):
        found = rq.read_pages(
            answer(
                {"title": "New name", "templates": MARK},
                normalized=[{"from": "old name", "to": "Old name"}],
                redirects=[
                    {"from": "Old name", "to": "Newer name"},
                    {"from": "Newer name", "to": "New name"},
                ],
            ),
            ["old name", "New name"],
        )
        self.assertEqual(found, {"old name": True, "New name": True})

    def test_refuses_incomplete_answers(self):
        page = {"title": "A"}
        circle = [{"from": "A", "to": "B"}, {"from": "B", "to": "A"}]
        for name, bad in {
            "error": {"error": {"code": "toomanyvalues"}},
            "more to come": {**answer(page), "continue": {"tlcontinue": "1"}},
            "batch not complete": {"query": {"pages": [page]}},
            "title left out": answer({"title": "B"}),
            "redirects in a circle": answer(redirects=circle),
            "empty": {},
        }.items():
            with self.subTest(name), self.assertRaises(ValueError):
                rq.read_pages(bad, ["A"])


class Update(unittest.TestCase):
    """A whole run, with tarkov.dev and the wiki replaced."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "removed-quests.json"
        self.modes = {"regular": tasks(), "pve": tasks(520)}
        self.removed = {"Quest 2", "Quest 10", "Quest 510"}
        self.missing = set()
        patch = mock.patch.object(rq, "get", self.get)
        patch.start()
        self.addCleanup(patch.stop)

    def get(self, url):
        if "/api.php?" not in url:
            return {"data": {"tasks": self.modes[url.split("/")[-2]]}}
        query = urllib.parse.parse_qs(url.split("?", 1)[1])
        titles = query["titles"][0].split("|")
        self.assertLessEqual(len(titles), 50)
        return answer(
            *(
                {"title": t, "missing": True}
                if t in self.missing
                else {"title": t, "templates": MARK}
                if t in self.removed
                else {"title": t}
                for t in titles
            )
        )

    def run_script(self, allow=False):
        with contextlib.redirect_stdout(io.StringIO()):
            rq.update(self.file, allow)
        return json.loads(self.file.read_text("utf-8"))

    def refuses(self, message):
        before = self.file.read_bytes() if self.file.exists() else None
        with self.assertRaisesRegex(ValueError, message):
            self.run_script()
        after = self.file.read_bytes() if self.file.exists() else None
        self.assertEqual(before, after)

    def test_writes_a_list_the_app_accepts(self):
        data = self.run_script()
        names = [q["name"] for q in data["removed"]]
        self.assertEqual(names, ["Quest 10", "Quest 2", "Quest 510"])
        for mode, ids in {
            "regular": {"t2", "t10"},
            "pve": {"t2", "t10", "t510"},
        }.items():
            self.assertEqual(gamedata._removed_ids(data, self.modes[mode]), ids)
        self.assertEqual(rq.MAX_REMOVED_SHARE, gamedata.MAX_REMOVED_SHARE)
        self.assertTrue(gamedata.QUESTS.endswith("/data/removed-quests.json"))

    def test_quests_sharing_a_page_are_all_removed(self):
        self.modes["regular"]["twin"] = {"wikiLink": f"{rq.WIKI}/wiki/Quest_2"}
        self.assertIn("twin", [q["id"] for q in self.run_script()["removed"]])

    def test_a_few_quests_without_a_page_stay_in_the_game(self):
        self.missing = {"Quest 0"}
        del self.modes["regular"]["t1"]["wikiLink"]
        ids = {q["id"] for q in self.run_script()["removed"]}
        self.assertEqual(ids, {"t2", "t10", "t510"})

    def test_refuses_what_looks_wrong(self):
        self.run_script()
        self.missing = {f"Quest {n}" for n in range(20, 60)}
        self.refuses("no wiki page")
        self.missing = set()
        self.removed = set()
        self.refuses("no regular quest")
        self.removed = {f"Quest {n}" for n in range(100)}
        self.refuses("100 of 500")
        self.modes["pve"] = tasks(50)
        self.removed = {"Quest 2"}
        self.refuses("only 50 pve")
        self.modes["pve"] = None
        self.refuses("no pve quests")

    def test_large_change_needs_permission(self):
        self.run_script()
        self.removed = {f"Quest {n}" for n in range(20, 28)}  # 8 new, 3 dropped
        self.refuses("11 quests changed")
        self.assertEqual(len(self.run_script(allow=True)["removed"]), 8)

    def test_quests_tarkov_dev_dropped_are_no_change(self):
        self.removed = {f"Quest {n}" for n in range(20)}
        self.run_script()
        for mode in self.modes.values():
            for n in range(1, 20):
                del mode[f"t{n}"]
        self.assertEqual(len(self.run_script()["removed"]), 1)

    def test_broken_published_list_is_not_replaced(self):
        for text in ("{", "[]", "{}", '{"removed": [{}]}'):
            with self.subTest(text):
                self.file.write_text(text)
                self.refuses("published list")


class Download(unittest.TestCase):
    def test_failures_are_value_errors(self):
        for result in (
            {"side_effect": urllib.error.URLError("offline")},
            {"side_effect": TimeoutError("slow")},
            {"return_value": io.BytesIO(b"<html>")},
            {"return_value": io.BytesIO(b"[]")},
        ):
            with (
                self.subTest(result),
                mock.patch.object(rq.urllib.request, "urlopen", **result),
                self.assertRaises(ValueError),
            ):
                rq.get("https://example.com")


if __name__ == "__main__":
    unittest.main()
