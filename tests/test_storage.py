"""Loading settings saved by other versions, or edited by hand."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from keep_or_sell import storage


class Settings(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = mock.patch.dict(storage.os.environ, {"LOCALAPPDATA": folder.name})
        env.start()
        self.addCleanup(env.stop)
        self.file = Path(folder.name) / "KeepOrSell" / "config.json"

    def test_a_report_has_the_files_it_needs_and_nothing_private(self):
        folder = storage.data_dir()
        self.load({"tracker_token": "PVP_secret"})
        home = str(Path.home())
        line = f"ERROR No such file: '{home}/learned'\n"
        (folder / "log.txt").write_text("old\n" * storage.LOG_LINES + line)
        shot = np.zeros((20, 20, 3), np.uint8)
        for scan, pictures in ((None, 0), ((shot, [], []), 2)):
            with self.subTest(pictures=pictures):
                with mock.patch.object(storage.time, "strftime", return_value="\u00f6"):
                    report = storage.save_report(scan)
                names = sorted(f.name for f in report.iterdir())
                self.assertEqual(len([n for n in names if ".png" in n]), pictures)
                self.assertEqual(len(names), pictures + 1)
                text = (report / "log.txt").read_text("utf-8")
                self.assertEqual(len(text.splitlines()), storage.LOG_LINES)
                self.assertIn("'~/learned'", text)
                self.assertNotIn(home, text)

    def load(self, saved):
        storage.data_dir()
        self.file.write_text(json.dumps(saved), "utf-8")
        return storage.load_settings()

    def test_config_of_an_older_version_gets_the_new_defaults(self):
        settings = self.load({"mode": "pve", "hotkey": "F9"})
        self.assertEqual(settings, {**storage.DEFAULTS, "mode": "pve", "hotkey": "F9"})

    def test_excluded_traders_are_kept_and_cleaned(self):
        for saved, loaded in (
            (["Fence", "Gone"], ["Fence", "Gone"]),
            (["Fence", 1, None], ["Fence"]),
            ("Fence", []),
            (None, []),
        ):
            with self.subTest(saved):
                settings = self.load({"excluded_traders": saved})
                self.assertEqual(settings["excluded_traders"], loaded)
                storage.save_settings(settings)
                self.assertEqual(storage.load_settings(), settings)


if __name__ == "__main__":
    unittest.main()
