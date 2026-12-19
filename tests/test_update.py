"""The updater's version compare and its folder swap."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from keep_or_sell import update


def make_app(d: Path, version: str):
    (d / "_internal").mkdir(parents=True)
    (d / "_internal" / "lib.txt").write_text(version)
    (d / update.EXE).write_text(version)


class UpdateTest(unittest.TestCase):
    def test_version_order(self):
        self.assertGreater(update._ver("v0.2.10"), update._ver("0.2.9"))
        self.assertEqual(update._ver("v0.3.0"), update._ver("0.3.0"))

    def test_apply_swaps_in_the_new_version(self):
        with tempfile.TemporaryDirectory() as t:
            app, new = Path(t) / "app", Path(t) / "app/_update/KeepOrSell"
            make_app(app, "old")
            (app / "_internal" / "gone.txt").write_text("old only")
            make_app(new, "new")
            with (
                mock.patch.object(update.sys, "executable", str(new / update.EXE)),
                mock.patch.object(update.subprocess, "Popen") as popen,
                mock.patch.object(update, "_wait", return_value=True),
            ):
                update.apply(0, app)
            self.assertEqual((app / update.EXE).read_text(), "new")
            self.assertEqual((app / "_internal" / "lib.txt").read_text(), "new")
            self.assertFalse((app / "_internal" / "gone.txt").exists())
            popen.assert_called_once_with([str(app / update.EXE)])

    def test_apply_keeps_the_old_version_on_failure(self):
        with tempfile.TemporaryDirectory() as t:
            app, new = Path(t) / "app", Path(t) / "new"
            make_app(app, "old")
            new.mkdir()  # nothing to copy: the swap fails halfway
            with (
                mock.patch.object(update.sys, "executable", str(new / update.EXE)),
                mock.patch.object(update.subprocess, "Popen") as popen,
                mock.patch.object(update, "_wait", return_value=True),
                self.assertLogs(update.log),
            ):
                update.apply(0, app)
            self.assertEqual((app / "_internal" / "lib.txt").read_text(), "old")
            self.assertEqual((app / update.EXE).read_text(), "old")
            popen.assert_called_once_with([str(app / update.EXE)])


if __name__ == "__main__":
    unittest.main()
