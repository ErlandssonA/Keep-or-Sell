"""Loading settings saved by other versions, or edited by hand."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from keep_or_sell import storage


class Settings(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = mock.patch.dict(storage.os.environ, {"LOCALAPPDATA": folder.name})
        env.start()
        self.addCleanup(env.stop)
        self.file = Path(folder.name) / "KeepOrSell" / "config.json"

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
