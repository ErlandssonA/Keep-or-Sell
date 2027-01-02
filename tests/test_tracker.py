"""Which TarkovTracker tokens are used, and what the user is told if not."""

import unittest
from unittest import mock

import requests

from keep_or_sell import tracker

DATA = {"playerLevel": 20, "tasksProgress": [{"id": "t1", "complete": True}]}
ANSWER = {"success": True, "data": DATA, "meta": {"self": "user"}}


def http_error(status):
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(f"{status} error", response=response)


class Progress(unittest.TestCase):
    def fetch(self, token, mode="regular", answer=ANSWER):
        """(progress or the error's text, whether the token was sent)."""
        with mock.patch.object(tracker, "get_json", side_effect=[answer]) as get:
            try:
                out = tracker.fetch_progress(token, mode)
            except tracker.TrackerError as e:
                out = str(e)
                self.assertNotIn(token, out)
        return out, get.called

    def test_no_token(self):
        self.assertEqual(self.fetch(""), (None, False))

    def test_token_for_the_mode_is_used(self):
        self.assertEqual(self.fetch("PVP_secret"), (DATA, True))
        self.assertEqual(self.fetch("PVE_secret", "pve"), (DATA, True))
        self.assertEqual(self.fetch("SZN_secret", "pvp-season"), (DATA, True))

    def test_token_for_another_mode_is_never_sent(self):
        text, sent = self.fetch("PVE_secret")
        self.assertIn("This is a PvE token, but the mode is PvP.", text)
        self.assertIn("Change the mode to PvE", text)
        self.assertFalse(sent)
        text, sent = self.fetch("PVP_secret", "pve")
        self.assertIn("This is a PvP token, but the mode is PvE.", text)
        self.assertFalse(sent)
        for mode, name in (("regular", "PvP"), ("pve", "PvE")):
            text, sent = self.fetch("SZN_secret", mode)
            self.assertIn(
                f"This is a PvP Seasonal token, but the mode is {name}. Change the"
                " mode to PvP Seasonal",
                text,
            )
            self.assertFalse(sent)
            token = "PVP_secret" if mode == "regular" else "PVE_secret"
            text, sent = self.fetch(token, "pvp-season")
            self.assertIn(f"This is a {name} token, but the mode is PvP Seas", text)
            self.assertFalse(sent)

    def test_server_decides_about_an_unknown_prefix(self):
        for token in ("tt_secret", "secret", "pvp_secret"):
            self.assertEqual(self.fetch(token), (DATA, True))
            text, _ = self.fetch(token, answer=http_error(401))
            self.assertIn("does not accept this token. Create a new PvP", text)

    def test_mode_in_the_answer_counts_too(self):
        def answer(mode):
            return {**ANSWER, "meta": {"gameMode": mode}}

        self.assertEqual(self.fetch("secret", "pve", answer("pve")), (DATA, True))
        text, _ = self.fetch("secret", "pve", answer("pvp"))
        self.assertIn("This is a PvP token, but the mode is PvE.", text)
        seasonal = answer("seasonal")
        self.assertEqual(self.fetch("secret", "pvp-season", seasonal), (DATA, True))
        text, _ = self.fetch("secret", "pve", seasonal)
        self.assertIn("This is a PvP Seasonal token, but the mode is PvE.", text)
        for other in ("arena", ["pve"]):
            text, _ = self.fetch("secret", "pve", answer(other))
            self.assertIn("does not support", text)

    def test_other_failures(self):
        for answer, expected in (
            (http_error(403), "does not accept"),
            (http_error(503), "error 503"),
            (requests.ConnectionError("x"), "ConnectionError"),
            (requests.JSONDecodeError("x", "<html>", 0), "JSONDecodeError"),
        ):
            with self.subTest(answer=answer):
                self.assertIn(expected, self.fetch("PVP_secret", answer=answer)[0])

    def test_answer_in_an_unknown_format(self):
        for answer in (
            None,
            [],
            {},
            {"data": None},
            {"data": {}},
            {"data": {"tasksProgress": "x"}},
            {"data": {"tasksProgress": [{"complete": True}]}},
            {"data": {**DATA, "hideoutPartsProgress": [{"id": "a", "count": "2"}]}},
            {"data": {**DATA, "playerLevel": "high"}},
            {"data": {**DATA, "tradersProgress": 5}},
            {"data": {**DATA, "tradersProgress": True}},
            {"data": {**DATA, "tradersProgress": [{"id": [], "level": 2}]}},
        ):
            with self.subTest(answer=answer):
                text, _ = self.fetch("PVP_secret", answer=answer)
                self.assertIn("can't read", text)

    def test_token_that_fits_no_header_stays_secret(self):
        # requests puts the whole header in its error for the first of these
        for token in ("PVP_line\nbreak", "PVP_\u2014dash"):
            with self.assertRaises(tracker.TrackerError) as e:
                tracker.fetch_progress(token, "regular")
            self.assertIn("does not accept", str(e.exception))
            self.assertNotIn(token[4:], str(e.exception))


if __name__ == "__main__":
    unittest.main()
