"""The changelog built from pull requests at release time."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / ".github" / "scripts"))

import release_notes as rn

TEMPLATE = Path(__file__).parents[1] / ".github" / "pull_request_template.md"
NONE = "<!-- none -->"


def goblin(notes: str = "") -> str:
    """CodeGoblin's block; without notes, as when it could not write any."""
    if notes:
        notes = f"<!-- release-notes:start -->\n{notes}\n<!-- release-notes:end -->\n"
    return (
        "<!-- codegoblin:start -->\n## Summary\nInternals.\n"
        f"{notes}_head `abc`_\n<!-- codegoblin:end -->"
    )


def pull(title="feat(app): sort the list", body="", number=1, **extra) -> dict:
    return {
        "number": number,
        "title": title,
        "body": body,
        "user": {"login": "someone"},
        "merged_at": f"2027-01-01T00:00:{number:02}Z",
        "base": {"ref": "main", "repo": {"default_branch": "main"}},
        **extra,
    }


def items(title="feat(app): sort the list", body="") -> list[str]:
    return rn.pull_notes(pull(title, body))[1]


class SourceTest(unittest.TestCase):
    def test_author_wins_over_goblin_and_title(self):
        body = "## What's new\r\n\r\n- Mine\r\n\r\n## Tests\r\n\r\n- No\r\n\r\n"
        self.assertEqual(items(body=body + goblin("- Bot")), ["Mine"])

    def test_author_none_leaves_it_out(self):
        for text in ("None", "- none.", "N/A"):
            body = f"## What's new\n\n{text}\n\n" + goblin("- Bot")
            self.assertEqual(items(body=body), [], text)

    def test_untouched_template_counts_as_empty(self):
        template = TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("## What's new", template)
        self.assertEqual(items(body=template + goblin("- Bot")), ["Bot"])
        self.assertEqual(items(body=template), ["Sort the list"])

    def test_goblin_block(self):
        notes = "## What's new\n- One\n- Two"
        self.assertEqual(items("ci: x", goblin(notes)), ["One", "Two"])
        self.assertEqual(items(body=goblin(NONE)), [])

    def test_title_when_goblin_was_offline(self):
        self.assertEqual(items(body=goblin()), ["Sort the list"])
        self.assertEqual(items("perf!: faster scans", None), ["Faster scans"])
        for title in ("docs: x", "ci(release): x", "No type"):
            self.assertEqual(items(title), [], title)

    def test_goblin_markers_outside_its_block_are_ignored(self):
        fake = f"<!-- release-notes:start -->\n{NONE}\n<!-- release-notes:end -->"
        self.assertEqual(items(body=fake + "\n" + goblin()), ["Sort the list"])

    def test_example_in_a_code_block_is_ignored(self):
        body = "```\n## What's new\n- Example\n```\n"
        self.assertEqual(items(body=body), ["Sort the list"])

    def test_wrapped_lines_and_paragraphs(self):
        text = "- One\n  more\n* Two\n\nThree\nmore"
        self.assertEqual(rn.bullets(text), ["One more", "Two", "Three more"])


class CleanTest(unittest.TestCase):
    def test_untrusted_text_becomes_plain(self):
        for raw, want in {
            "<b>Bold</b> <img src=x onerror=y>text": "Bold text",
            "![pic](http://x/y.png) Hi **there** `code`": "Hi there code",
            "[Click](https://evil.example) here": "Click here",
            "Thanks @someone and &#64;@other": "Thanks someone and other",
            "See http@s://evil.example now": "See now",
            "# Heading": "Heading",
            "---": "",
            "level <15 &lt;b&gt;x": r"level \<15 x",
            "a\u202eb\u200b": "ab",
        }.items():
            self.assertEqual(rn.clean(raw), want, raw)

    def test_nested_tricks_leave_no_markup(self):
        for raw in ("<<b>script>x", "![a![b](c)](d)", "<!-<b>- x", "@<i>@</i>me"):
            self.assertNotRegex(rn.clean(raw), r"(?<!\\)[<\[]|@\w", raw)

    def test_long_text_is_cut(self):
        text = rn.clean("word " * 100)
        self.assertLessEqual(len(text), rn.MAX_CHARS)
        self.assertTrue(text.endswith("word..."))


class RenderTest(unittest.TestCase):
    def test_groups_links_and_compare(self):
        bot = {"login": "dependabot[bot]"}
        text = rn.render(
            "o/r",
            "v1.0.0",
            "v1.1.0",
            [
                pull("fix: a crash", number=1),
                pull("feat: a list", number=2),
                pull("feat: bump", number=3, user=bot),
            ],
        )
        self.assertEqual(
            text,
            "## What's new\n\n"
            "### New features\n\n- A list ([#2](https://github.com/o/r/pull/2))\n\n"
            "### Fixes\n\n- A crash ([#1](https://github.com/o/r/pull/1))\n\n"
            "**Full Changelog**: https://github.com/o/r/compare/v1.0.0...v1.1.0\n",
        )

    def test_nothing_to_report(self):
        text = rn.render("o/r", None, "v1.0.0", [pull("ci: x")])
        self.assertIn("Nothing in this version changes", text)
        self.assertNotIn("###", text)
        self.assertIn("https://github.com/o/r/commits/v1.0.0", text)


class RangeTest(unittest.TestCase):
    def test_previous_is_the_newest_older_published_release(self):
        releases = [
            {"tag_name": t, "draft": d, "prerelease": False}
            for t, d in [
                ("v0.2.9", False),
                ("v0.2.10", False),
                ("v0.2.11", True),
                ("v0.3.0", False),
                ("nightly", False),
            ]
        ]
        with mock.patch.object(rn, "api", return_value=[releases]):
            self.assertEqual(rn.previous_tag("o/r", "v0.3.0"), "v0.2.10")
            self.assertIsNone(rn.previous_tag("o/r", "v0.2.9"))

    def test_pulls_from_any_kind_of_commit(self):
        stacked = pull(number=3)
        stacked["base"] = {**stacked["base"], "ref": "feature"}
        by_commit = {
            "merge": [pull(number=2)],
            "branch": [pull(number=2), pull(number=4, merged_at=None)],
            "squash": [pull(number=1), stacked],
            "direct": [],
        }

        def api(path):
            if path.endswith("/pulls"):
                return [by_commit[path.split("/")[-2]]]
            shas = [{"sha": sha} for sha in by_commit]
            if "compare/v1.0.0...v1.1.0" in path:
                return [{"commits": shas[:2]}, {"commits": shas[2:]}]
            self.assertIn("commits?sha=v1.1.0", path)
            return [shas]

        with mock.patch.object(rn, "api", api):
            for prev in ("v1.0.0", None):
                got = rn.merged_pulls("o/r", prev, "v1.1.0")
                self.assertEqual([pr["number"] for pr in got], [1, 2])

    def test_main_keeps_what_is_in_the_file(self):
        with (
            tempfile.TemporaryDirectory() as d,
            mock.patch.dict(rn.os.environ, GITHUB_REPOSITORY="o/r"),
            mock.patch.object(rn, "previous_tag", return_value=None),
            mock.patch.object(rn, "merged_pulls", return_value=[pull()]),
        ):
            path = Path(d) / "notes.md"
            path.write_text("Download\n")
            rn.main("v1.0.0", str(path))
            text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("Download\n\n## What's new\n"))
