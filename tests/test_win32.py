import sys
import unittest

from keep_or_sell.win32 import game_monitor, pick_monitor

MAIN, LEFT = (0, 0, 2560, 1440), (-1920, 60, 0, 1140)


class Monitors(unittest.TestCase):
    def test_scans_where_the_game_has_the_focus(self):
        self.assertEqual(pick_monitor([MAIN, LEFT], 0, ours=False), MAIN)
        self.assertEqual(pick_monitor([MAIN, LEFT], 1, ours=False), LEFT)

    def test_scans_the_other_monitor_when_the_app_has_the_focus(self):
        self.assertEqual(pick_monitor([MAIN, LEFT], 0, ours=True), LEFT)
        self.assertEqual(pick_monitor([MAIN, LEFT], 1, ours=True), MAIN)
        self.assertEqual(pick_monitor([MAIN], 0, ours=True), MAIN)

    @unittest.skipUnless(sys.platform == "win32", "asks Windows")
    def test_windows_gives_a_monitor(self):
        left, top, right, bottom = game_monitor()
        self.assertGreater(right, left)
        self.assertGreater(bottom, top)


if __name__ == "__main__":
    unittest.main()
