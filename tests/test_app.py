"""Loading, scanning and changing settings at the same time.

Threads only start when a test says so, and no window is opened.
"""

import queue
import tempfile
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from keep_or_sell import app as app_module
from keep_or_sell import gamedata, tracker
from keep_or_sell.app import App
from keep_or_sell.storage import DEFAULTS

SHOT = np.zeros((1080, 1920, 3), np.uint8)


class Races(unittest.TestCase):
    def setUp(self):
        self.threads = []  # started, but not run yet
        self.loads = []  # (mode, force) of every GameData
        self.broken = set()  # modes that fail to load
        self.game_warning = ""
        self.needs = {"bolts": 2}

        def game_data(mode, force):
            self.loads.append((mode, force))
            if mode in self.broken:
                raise gamedata.NoSeason if mode == "pvp-season" else OSError("offline")
            return SimpleNamespace(
                mode=mode, items={"bolts": mode}, warning=self.game_warning
            )

        def make_advisor(game, progress, settings):
            return SimpleNamespace(
                game=game,
                progress=progress,
                level=settings["player_level"],
                needs=self.needs,
                advise=lambda scanned, counts, *_: [
                    (game.mode, i, n) for (i, _), n in zip(scanned, counts)
                ],
            )

        for target, name, new in (
            (app_module.threading, "Thread", self.thread),
            (app_module.gamedata, "GameData", game_data),
            (app_module.advisor, "Advisor", make_advisor),
            (app_module.storage, "save_settings", mock.Mock()),
            (app_module, "game_monitor", lambda: (-1920, 60, 0, 1140)),
            (app_module.ImageGrab, "grab", self.grab),
            (app_module.vision, "scan", self.scan),
            (app_module.vision, "read_stash", lambda *_: None),
            (app_module.vision, "learn_from", lambda *_: []),
        ):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

        a = self.app = App.__new__(App)
        a.root = mock.Mock()
        a.events = queue.Queue()
        a.settings = dict(DEFAULTS)
        a.game = a.progress = a.advisor = a.source = a.index = a.reload = None
        a.loading = a.scanning = a.updating = False
        a.loaded = None
        a.hotkey, a.hotkey_problem = mock.Mock(), ""
        a.status, a.form = mock.Mock(), mock.Mock()
        a.overlay = mock.Mock(visible=False, hidden_at=0)
        a.memory, a.remembered = app_module.Memory(), mock.Mock()
        a.memory_bar = mock.Mock()
        a._show_scan = mock.Mock()
        self.warnings = []
        a.warnings = []
        a._warn = lambda warnings: setattr(self, "warnings", warnings)
        a._build_index = mock.Mock(side_effect=lambda game: mock.Mock())

    def thread(self, target, args=(), daemon=None):
        return SimpleNamespace(start=lambda: self.threads.append((target, args)))

    def grab(self, bbox, all_screens):
        self.assertEqual((bbox, all_screens), ((-1920, 60, 0, 1140), True))
        return SHOT

    def scan(self, shot, index):
        return [
            SimpleNamespace(item_id=i, fir=None, count=n)
            for i, n in (("bolts", 7), ("new item", 1))
        ]

    def run_thread(self):
        """Run the oldest waiting thread, then apply its events."""
        target, args = self.threads.pop(0)
        target(*args)
        self.app._poll()

    def settle(self):
        while self.threads:
            self.run_thread()
        self.assertFalse(self.app.busy)

    def save(self, **changes):
        self.app.form.values.return_value = changes
        self.app._save_settings()

    def status(self):
        return self.app.status.set.call_args.args[0]

    def start_scan(self):
        self.app.scan()
        return self.app.root.after.call_args.args[1:]  # the delayed screenshot

    def ready(self):
        self.app._load(force=False)
        self.settle()
        self.loads.clear()

    def test_mode_change_during_a_load_loads_again(self):
        self.app._load(force=True)
        self.save(mode="pve")
        self.run_thread()
        self.assertIsNone(self.app.game)  # the PvP result is not used
        self.settle()
        self.assertEqual(self.app.game.mode, "pve")
        self.assertEqual(self.loads, [("regular", True), ("pve", True)])
        self.app._build_index.assert_called_once()  # icons are kept

    def test_any_other_setting_changed_during_a_load_counts(self):
        self.app._load(force=False)
        self.save(player_level=40)
        self.settle()
        self.assertEqual(self.app.advisor.level, 40)

    def test_only_a_successful_save_marks_the_form_saved(self):
        self.ready()
        form = self.app.form
        form.values.side_effect = ValueError("whole numbers")
        self.app._save_settings()
        form.mark_saved.assert_not_called()
        form.values.side_effect = None
        self.save(player_level=40)
        form.mark_saved.assert_called_once_with()

    def test_refresh_during_a_load_is_not_lost(self):
        self.app._load(force=False)
        self.app._load(force=True)
        self.app._load(force=False)
        self.settle()
        self.assertEqual(self.loads, [("regular", False), ("regular", True)])

    def test_every_timed_refresh_downloads_prices(self):
        self.ready()
        self.app._auto_refresh()
        self.settle()
        self.assertEqual(self.loads, [("regular", True)])
        self.app.root.after.assert_any_call(15 * 60 * 1000, self.app._auto_refresh)

    def test_scans_work_during_a_refresh(self):
        for first in ("load", "scan"):
            with self.subTest(finishes_first=first):
                self.ready()
                a = self.app
                old = a.advisor
                a._show_scan.reset_mock()
                a._load(force=True)
                grab, *args = self.start_scan()
                grab(*args)
                if first == "scan":
                    self.threads.reverse()
                self.run_thread()
                self.assertIs(a.advisor, old)  # not swapped during the scan
                self.assertTrue(a.busy)
                self.settle()
                a._show_scan.assert_called_once()
                self.assertIsNot(a.advisor, old)

    def test_failed_scan_during_a_refresh_still_uses_the_new_data(self):
        self.ready()
        old = self.app.advisor
        self.app._load(force=True)
        grab, *args = self.start_scan()
        with (
            mock.patch.object(app_module.ImageGrab, "grab", side_effect=OSError),
            self.assertLogs(app_module.log),
        ):
            self.run_thread()
            grab(*args)
        self.app._poll()
        self.assertFalse(self.app.busy)
        self.assertIsNot(self.app.advisor, old)

    def test_stale_or_failed_load_leaves_the_index_alone(self):
        self.ready()
        index = self.app.index
        index.set_prices.reset_mock()
        self.broken = {"pve"}
        with self.assertLogs(app_module.log):
            self.save(mode="pve")
            self.settle()
        self.app._load(force=False)
        self.save(mode="regular")
        self.run_thread()
        index.set_prices.assert_not_called()
        self.settle()
        index.set_prices.assert_called_once_with({"bolts": "regular"})

    def test_mode_change_keeps_the_icons_and_changes_the_prices(self):
        self.ready()
        self.save(mode="pve")
        self.settle()
        self.app._build_index.assert_called_once()
        self.app.index.set_prices.assert_called_with({"bolts": "pve"})

    def test_failed_mode_blocks_scanning_until_refresh_works(self):
        self.ready()
        self.broken = {"pve"}
        with self.assertLogs(app_module.log):
            self.save(mode="pve")
            self.settle()
        self.app.scan()
        self.assertIn("Press Refresh prices", self.status())
        self.assertFalse(self.app.busy)
        self.broken = set()
        self.app._load(force=True)
        self.settle()
        self.start_scan()
        self.assertEqual(self.status(), "Scanning...")

    def test_failed_first_load_says_so(self):
        self.broken = {"regular"}
        with self.assertLogs(app_module.log):
            self.app._load(force=False)
            self.settle()
        self.app.scan()
        self.assertIn("Press Refresh prices", self.status())

    def test_scan_is_shown_without_items_the_data_does_not_know(self):
        self.ready()
        grab, *args = self.start_scan()
        grab(*args)
        self.settle()
        _, corner, dets, advice, _ = self.app._show_scan.call_args.args
        self.assertEqual(corner, (-1920, 60))
        self.assertEqual([d.item_id for d in dets], ["bolts"])
        self.assertEqual(advice, [("regular", "bolts", 7)])

    def test_scans_go_through_the_memory_until_it_is_cleared(self):
        self.ready()
        a = self.app
        seen = mock.Mock(__len__=lambda _: 3, lined_up=True)
        seen.advise.return_value = ["advice"]
        a.memory = seen
        grab, *args = self.start_scan()
        grab(*args)
        self.assertEqual(self.threads[0][1][-1], seen)
        a._clear_memory()  # during the scan
        self.assertEqual(len(a.memory), 0)
        a.remembered.set.assert_called_with("Nothing remembered")
        self.settle()
        self.assertEqual(a._show_scan.call_args.args[3], ["advice"])
        seen.advise.assert_called_once()
        self.assertIsNot(a.memory, seen)

    def test_scans_are_only_remembered_if_the_user_wants_that(self):
        self.assertFalse(DEFAULTS["remember_scans"])
        self.ready()
        a = self.app
        a.memory = mock.Mock(__len__=lambda _: 3, lined_up=True)
        with mock.patch.object(app_module.vision, "read_stash") as read_stash:
            for on in (False, True):
                self.save(remember_scans=on)
                seen = a.memory = mock.Mock(__len__=lambda _: 3, lined_up=True)
                self.settle()
                grab, *args = self.start_scan()
                grab(*args)
                self.settle()
                stash = seen.advise.call_args.args[2]
                self.assertIs(stash, read_stash.return_value if on else None)
                if on:
                    self.assertEqual(a.memory_bar.method_calls[-1][0], "pack")
        self.save(remember_scans=False)
        self.assertIsNot(a.memory, seen)  # cleared
        self.assertEqual(a.memory_bar.method_calls[-1][0], "pack_forget")

    def test_a_bug_report_is_filled_in_once_the_user_agrees(self):
        a, opened = self.app, []
        a.settings |= {"mode": "pve", "tracker_token": "PVP_secret"}
        for agrees, scan in ((False, None), (True, None), (True, (SHOT, [], []))):
            a.last_scan = scan
            a.root.winfo_screenwidth.return_value = 2560
            a.root.winfo_screenheight.return_value = 1440
            with (
                mock.patch.object(app_module.messagebox, "askokcancel") as ask,
                mock.patch.object(app_module.webbrowser, "open", opened.append),
                mock.patch.object(app_module.os, "startfile", create=True) as show,
                mock.patch.object(app_module.storage, "save_report") as save,
            ):
                ask.return_value = agrees
                a._report_bug()
            self.assertEqual(show.called, agrees)
            self.assertEqual(save.called, agrees)
            self.assertEqual("player names" in ask.call_args.args[1], bool(scan))
        self.assertEqual(len(opened), 2)
        self.assertIn("template=bug_report.yml&version=dev&mode=PvE&", opened[0])
        self.assertIn("2560x1440", opened[0])
        self.assertNotIn("secret", "".join(opened))

    def test_scan_says_how_many_items_are_remembered_if_that_is_on(self):
        a = self.app
        a.results, a.index = mock.Mock(), mock.Mock(learned=True)
        a.memory = mock.Mock(__len__=lambda _: 3, lined_up=True)
        for on in (False, True):
            a.settings["remember_scans"] = on
            App._show_scan(a, SHOT, (0, 0), [], [], 0.5)
            self.assertEqual("3 items remembered." in self.status(), on)

    def test_mode_and_token_changes_clear_the_memory_but_refreshes_do_not(self):
        self.ready()
        before = self.app.memory
        self.app._load(force=True)
        self.save(player_level=40)
        self.settle()
        self.assertIs(self.app.memory, before)
        self.save(mode="pve")
        self.settle()
        self.assertIsNot(self.app.memory, before)

    def test_handing_in_items_clears_the_memory(self):
        self.ready()
        before = self.app.memory
        self.needs = {"bolts": 1}
        self.app._load(force=True)
        self.settle()
        self.assertIsNot(self.app.memory, before)

    def test_scan_is_dropped_after_a_mode_change(self):
        for when in ("before the screenshot", "while scanning"):
            with self.subTest(when):
                self.app.settings = dict(DEFAULTS)
                self.ready()
                grab, *args = self.start_scan()
                if when == "before the screenshot":
                    self.save(mode="pve")
                grab(*args)
                if when == "while scanning":
                    self.save(mode="pve")
                self.settle()
                self.app._show_scan.assert_not_called()
                self.assertEqual(self.app.game.mode, "pve")
                self.assertIn("Ready", self.status())

    def test_scanning_sign_is_up_from_the_screenshot_to_the_result(self):
        self.ready()
        a = self.app
        sign = a.overlay.show_scanning
        sign.side_effect = lambda *_: setattr(a.overlay, "visible", True)

        def start():
            a.overlay.reset_mock()
            a.overlay.visible = False
            grab, *args = self.start_scan()
            sign.assert_not_called()  # it would be in the screenshot
            grab(*args)
            sign.assert_called_once_with(1920, 1080, (-1920, 60))
            a.overlay.reset_mock()
            a.on_hotkey()  # neither hides the sign nor starts another scan
            self.assertEqual((a.overlay.mock_calls, len(self.threads)), ([], 1))

        start()
        self.settle()
        a._show_scan.assert_called_once()
        with (
            mock.patch.object(app_module.vision, "scan", side_effect=OSError),
            self.assertLogs(app_module.log),
        ):
            start()
            self.settle()
        a.overlay.hide.assert_called_once()
        start()
        self.save(mode="pve")
        self.run_thread()
        a.overlay.hide.assert_called_once()
        a._show_scan.assert_called_once()

    def test_labels_replace_the_sign_and_finding_nothing_removes_it(self):
        self.ready()
        a = self.app
        a.results, a.index.learned = mock.Mock(), True
        show = partial(App._show_scan, a, SHOT, (0, 0))
        det, advice = SimpleNamespace(by_name=True), SimpleNamespace(action=None)
        show([det], [advice], 1)
        a.overlay.show.assert_called_once()
        a.overlay.hide.assert_not_called()
        self.assertIn("F8 hides the overlay", self.status())
        a.overlay.reset_mock()
        show([], [], 1)
        a.overlay.hide.assert_called_once()
        a.overlay.show.assert_not_called()
        self.assertNotIn("hides the overlay", self.status())

    def test_screenshot_only_waits_for_an_overlay_that_was_just_hidden(self):
        self.ready()
        a = self.app
        for ago, wait in ((1000, 0), (0.1, 20), (0, 120)):
            with (
                self.subTest(ago),
                mock.patch.object(app_module.time, "monotonic", return_value=5000),
            ):
                a.scanning = False
                a.overlay.hidden_at = 5000 - ago
                self.start_scan()
                self.assertEqual(a.root.after.call_args.args[0], wait)

    def test_failed_scan_or_screenshot_still_runs_the_reload(self):
        for broken in (
            (app_module.ImageGrab, "grab"),
            (app_module.vision, "scan"),
        ):
            with self.subTest(broken[1]), self.assertLogs(app_module.log):
                self.app.settings = dict(DEFAULTS)
                self.ready()
                grab, *args = self.start_scan()
                self.save(mode="pve")
                with mock.patch.object(*broken, side_effect=OSError("no")):
                    grab(*args)
                    self.app._poll()
                    self.settle()
                self.assertEqual(self.app.game.mode, "pve")

    def test_error_while_showing_a_result_does_not_stop_the_app(self):
        self.ready()
        self.app._show_scan.side_effect = ValueError("bug")
        grab, *args = self.start_scan()
        self.app.root.after.reset_mock()
        with self.assertLogs(app_module.log):
            grab(*args)
            self.settle()
        self.app.root.after.assert_called_with(app_module.POLL_MS, self.app._poll)

    def test_hotkey_change_during_a_load_does_not_load_again(self):
        self.app._start_hotkey = mock.Mock()
        self.app._load(force=False)
        self.save(hotkey="F9")
        self.settle()
        self.assertEqual(len(self.loads), 1)
        self.assertIn("press F9", self.status())

    def test_warnings_stay_until_a_load_without_them(self):
        self.game_warning = "no list"
        self.app.settings["tracker_token"] = "PVE_secret"
        with self.assertLogs(app_module.log) as logs:
            self.app._load(force=False)
            self.settle()
        self.assertIn("Ready.", self.status())
        self.assertEqual(self.warnings[0], "no list")
        self.assertIn("This is a PvE token, but the mode is PvP.", self.warnings[1])
        self.assertNotIn("secret", "".join([*logs.output, *self.warnings]))
        self.game_warning = ""
        with mock.patch.object(tracker, "get_json") as get:
            get.return_value = {"data": {"tasksProgress": []}}
            self.save(mode="pve")
            self.settle()
        self.assertEqual(self.warnings, [])
        self.assertIn("with your TarkovTracker progress", self.status())

    def test_warnings_return_with_the_mode_after_a_failed_switch(self):
        self.game_warning = "no list"
        self.ready()
        self.broken = {"pve"}
        with self.assertLogs(app_module.log):
            self.save(mode="pve")
            self.settle()
        self.assertEqual(self.warnings, [])
        self.save(mode="regular")
        self.assertEqual(self.warnings, ["no list"])
        self.assertEqual(self.threads, [])  # the loaded data still fits

    def test_season_that_is_over_warns_and_lets_the_user_switch_back(self):
        self.save(mode="pvp-season")
        self.settle()
        self.assertEqual(self.app.game.mode, "pvp-season")
        self.broken = {"pvp-season"}
        with self.assertLogs(app_module.log):
            self.app._load(force=False)  # the automatic refresh
            self.settle()
        self.assertIn("season may be over. Pick another mode", self.warnings[0])
        self.app.scan()
        self.assertIn("Can't scan", self.status())  # not with the old prices
        self.save(mode="regular")
        self.settle()
        self.assertEqual(self.warnings, [])
        self.start_scan()
        self.assertEqual(self.status(), "Scanning...")

    def test_unexpected_tracker_error_neither_stops_loading_nor_leaks(self):
        self.app.settings["tracker_token"] = "secret"
        with (
            mock.patch.object(tracker, "get_json", side_effect=KeyError("secret")),
            self.assertLogs(app_module.log) as logs,
        ):
            self.app._load(force=False)
            self.settle()
        self.assertIn("Ready.", self.status())
        self.assertIn("counts as open", self.warnings[0])
        self.assertNotIn("secret", "".join([*logs.output, *self.warnings]))

    def test_hotkey_warning_stays_next_to_the_load_warnings_until_solved(self):
        a = self.app
        del a._warn  # the real one
        a.warning, a.status_line, a.shown_warnings = mock.Mock(), None, []
        taken = {"F8", "F9"}

        def hotkey(key, on_press):
            if key == "F99":
                raise ValueError("unknown key: F99")
            return mock.Mock(failed=key in taken)

        def shown():
            text = a.warning.configure.call_args.kwargs["text"]
            last = a.warning.method_calls[-1][0]
            self.assertEqual(last, "pack" if text else "pack_forget")
            return text.split("\n") if text else []

        def shows(*starts):
            lines = shown()
            self.assertEqual(len(lines), len(starts), lines)
            for line, start in zip(lines, starts):
                self.assertTrue(line.startswith(start), line)

        with mock.patch.object(app_module, "Hotkey", hotkey):
            a._start_hotkey()
            shows("Hotkey F8 is used")
            self.game_warning = "no list"
            self.ready()
            shows("Hotkey F8 is used", "no list")
            self.save(player_level=20)
            self.assertEqual(self.status(), "Settings saved.")
            shows("Hotkey F8 is used", "no list")
            self.save(hotkey="F99")
            shows("The hotkey F99 does not work", "no list")
            self.save(hotkey="F9")
            shows("Hotkey F9 is used", "no list")
            self.game_warning = ""
            self.save(mode="pve")
            shows("Hotkey F9 is used")  # the old mode's warning is gone
            self.settle()
            shows("Hotkey F9 is used")
            taken.clear()
            self.save()  # the same key, free by now
            shows()
            self.game_warning = "no list"
            a._load(force=True)
            self.settle()
            shows("no list")
            taken.add("F7")
            self.save(hotkey="F7")
            shows("Hotkey F7 is used", "no list")
            self.save(hotkey="F6")
            shows("no list")

    def test_updates_are_checked_regularly_and_offered_on_one_button(self):
        a, asset = self.app, {"name": "zip"}
        button = a.update_button = mock.MagicMock()
        with mock.patch.object(app_module.update, "check") as check:
            check.return_value = ("v9", asset)
            for _ in range(2):
                a._check_updates()
                a.root.after.assert_called_with(
                    app_module.UPDATE_CHECK_MS, a._check_updates
                )
                self.settle()
            texts = {c.kwargs["text"] for c in button.configure.mock_calls}
            self.assertEqual(texts, {"Update to v9"})
            button.reset_mock()
            a.status.reset_mock()
            check.side_effect = OSError("offline")
            with self.assertLogs(app_module.log):
                a._check_updates()
                self.settle()
            self.assertEqual((button.mock_calls, a.status.mock_calls), ([], []))

    def test_no_update_check_while_installing(self):
        a = self.app
        a.update_button = mock.MagicMock()
        a._check_updates()  # still running when the user clicks the button
        a._install_update({"name": "zip"})
        a.update_button.reset_mock()
        a._check_updates()
        self.assertEqual(len(self.threads), 2)
        with mock.patch.object(app_module.update, "check", return_value=("v9", {})):
            self.run_thread()
        a.update_button.configure.assert_not_called()
        failed = mock.patch.object(app_module.update, "install", side_effect=OSError)
        with failed, self.assertLogs(app_module.log):
            self.run_thread()
        a._check_updates()
        self.assertEqual(len(self.threads), 1)


class Start(unittest.TestCase):
    def test_only_a_start_by_the_failed_updater_tells_about_it(self):
        for args, told in (([app_module.update.FAILED], True), ([], False)):
            with (
                self.subTest(args),
                tempfile.TemporaryDirectory() as folder,
                mock.patch.object(app_module.sys, "argv", ["app", *args]),
                mock.patch.object(app_module.storage, "data_dir") as data_dir,
                mock.patch.object(app_module.logging, "basicConfig"),
                mock.patch.object(app_module, "setup_process"),
                mock.patch.object(app_module.tk, "Tk") as tk,
                mock.patch.object(app_module, "App") as app,
            ):
                data_dir.return_value = Path(folder)
                app_module.main()
                tell = mock.call(500, app.return_value.tell_update_failed)
                self.assertEqual(tell in tk.return_value.after.mock_calls, told)


if __name__ == "__main__":
    unittest.main()
