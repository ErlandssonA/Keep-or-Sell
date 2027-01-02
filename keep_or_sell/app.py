"""The main window and the work behind it.

Tk may only be used from its own thread, while loading data, scanning and
updating take seconds. Those run on worker threads and report back as
events on a queue, which the Tk thread polls and applies.
"""

import logging
import os
import platform
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk
from urllib.parse import urlencode

import numpy as np
from PIL import ImageGrab

from . import __version__, advisor, gamedata, storage, tracker, update, vision
from .memory import Memory
from .ui import theme
from .ui.overlay import Overlay
from .ui.results import Results
from .ui.settings_form import MODE_LABELS, SettingsForm
from .win32 import Hotkey, dark_title_bar, game_monitor, setup_process

REFRESH_MS = 15 * 60 * 1000  # tarkov.dev updates flea prices about this often
UPDATE_CHECK_MS = 4 * 3600 * 1000  # GitHub allows 60 requests an hour
POLL_MS = 50
SCAN_DELAY_MS = 3000  # time to switch to the game after clicking Scan
OVERLAY_HIDE_MS = 120  # lets the old overlay vanish before the screenshot
ASSETS = Path(__file__).parent / "assets"
ISSUE_URL = "https://github.com/ErlandssonA/Keep-or-Sell/issues/new"
AUTHOR_URL = "https://github.com/ErlandssonA"

log = logging.getLogger(__name__)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = storage.load_settings()
        self.events: queue.Queue = queue.Queue()
        # set together once loading finished, replaced on every reload
        self.game = self.progress = self.advisor = None
        self.source = None  # the mode and token those were loaded for
        self.warnings: list[str] = []  # what is missing from those
        self.index = None  # the item icons, the same for every mode
        self.memory = Memory()  # what earlier scans saw; replaced to clear it
        self.loading = self.scanning = False
        # a load that finished during a scan, which still uses the old data
        self.loaded: tuple | None = None
        # the load to start when that is done: None, or its force argument
        self.reload: bool | None = None
        self.updating = False  # downloading and installing a new version
        self.hotkey: Hotkey | None = None
        self.hotkey_problem = ""  # why there is none
        self.last_scan = None  # (screenshot, detections, advice), for debug saves

        dev = __version__ == "dev"  # run from source, or a test build
        root.title("Keep or Sell" if dev else f"Keep or Sell {__version__}")
        # the .ico has crisp small sizes for the title bar and taskbar
        root.iconbitmap(default=str(ASSETS / "icon.ico"))
        theme.apply(root)
        dark_title_bar(root, theme.BG)

        self.form = SettingsForm(root, self.settings, self._save_settings)
        self.form.pack(side="left", anchor="n")
        tk.Frame(root, width=1, background=theme.LINE).pack(side="left", fill="y")
        self.main = ttk.Frame(root, padding="12p")
        self.main.pack(side="left", fill="both", expand=True)
        self._build_toolbar()
        self.status = tk.StringVar(value="Starting...")
        self.status_line = ttk.Label(
            self.main, textvariable=self.status, style="Muted.TLabel"
        )
        theme.wrap(self.status_line)
        self.status_line.pack(fill="x", pady=("9p", 0))
        # problems with the hotkey and the loaded data, until they are solved
        self.warning = ttk.Label(self.main, style="Warning.TLabel")
        theme.wrap(self.warning)
        footer = self._build_footer()  # packed before the table, which takes the rest
        self.results = Results(self.main)
        footer.lift()  # Tab follows the stacking order: the table comes first
        self._size_window()
        self.overlay = Overlay(root)

        self._warn([])
        self._start_hotkey()
        self._load(force=False)
        root.after(POLL_MS, self._poll)
        root.after(REFRESH_MS, self._auto_refresh)
        self._check_updates()

    def _size_window(self):
        """Never smaller than what it holds, unless the screen is."""
        root = self.root
        # not shown yet, but its place is kept: it can appear at any time
        self.update_button.pack(side="right")
        root.update_idletasks()
        least = root.winfo_reqwidth(), root.winfo_reqheight()
        self.update_button.pack_forget()
        # points, which grow with Windows' display scaling like the fonts do
        room = (
            root.winfo_screenwidth(),
            root.winfo_screenheight() - root.winfo_pixels("60p"),  # taskbar, title
        )
        usual = root.winfo_pixels("930p"), root.winfo_pixels("480p")
        least = [min(a, b) for a, b in zip(least, room)]
        w, h = (min(max(a, b), c) for a, b, c in zip(usual, least, room))
        root.minsize(*least)
        # placed by hand: Windows could put the bottom of it below the screen
        root.geometry(f"{w}x{h}+{(room[0] - w) // 2}+{(room[1] - h) // 2}")

    def _build_toolbar(self):
        bar = ttk.Frame(self.main)
        bar.pack(fill="x")

        def button(text, command, style="TButton", padx=0):
            ttk.Button(bar, text=text, command=command, style=style).pack(
                side="left", padx=padx
            )

        button(
            "Scan in 3 s",
            lambda: self.root.after(SCAN_DELAY_MS, self.scan),
            style="Accent.TButton",
        )
        button("Hide overlay", lambda: self.overlay.hide(), padx="6p")
        button("Refresh prices", lambda: self._load(force=True))
        button("Save debug image", self._save_debug, padx="6p")
        button("Report a bug", self._report_bug, style="Outline.TButton")
        # packed on the right only once a newer release is found
        self.update_button = ttk.Button(
            bar, text="Update to v00.00.00", style="Accent.TButton"
        )

    def _build_footer(self) -> ttk.Frame:
        bar = ttk.Frame(self.main)
        bar.pack(side="bottom", fill="x", pady=("9p", 0))
        # only packed while the app remembers scans
        self.memory_bar = ttk.Frame(bar)
        ttk.Button(self.memory_bar, text="Clear", command=self._clear_memory).pack(
            side="left"
        )
        self.remembered = tk.StringVar()
        ttk.Label(
            self.memory_bar,
            textvariable=self.remembered,
            style="Muted.TLabel",
            padding=("6p", 0),
        ).pack(side="left")
        self._show_memory()
        link = ttk.Label(
            bar, text="Made by Erlandsson", style="Link.TLabel", cursor="hand2"
        )
        link.pack(side="right")
        link.bind("<Button-1>", lambda _: webbrowser.open(AUTHOR_URL))
        link.bind("<Enter>", lambda _: link.configure(foreground=theme.TEXT))
        link.bind("<Leave>", lambda _: link.configure(foreground=theme.MUTED))
        version = "Test build" if __version__ == "dev" else f"Version {__version__}"
        ttk.Label(bar, text=version, style="Hint.TLabel").pack(
            side="right", padx=(0, "9p")
        )
        return bar

    def _say(self, message: str):
        """Show a status message; safe from any thread."""
        self.events.put(("status", message))

    def _warn(self, warnings: list[str]):
        """Show these warnings about the loaded data instead of the current
        ones, one per line. A problem with the hotkey stays above them."""
        self.shown_warnings = warnings
        lines = [w for w in (self.hotkey_problem, *warnings) if w]
        self.warning.configure(text="\n".join(lines))
        if lines:
            self.warning.pack(fill="x", pady=("3p", 0), after=self.status_line)
        else:
            self.warning.pack_forget()

    # settings -----------------------------------------------------------

    def _save_settings(self):
        try:
            changes = self.form.values()
        except ValueError as e:
            self.status.set(str(e))
            return
        old = dict(self.settings)
        self.settings.update(changes)
        storage.save_settings(self.settings)
        self.form.mark_saved()
        if old["remember_scans"] != self.settings["remember_scans"]:
            self._forget()
        # without one, try again: the other app may have let go of the key
        if old["hotkey"] != self.settings["hotkey"] or not self.hotkey:
            self._start_hotkey()
        if self.busy:
            reload = self._outdated(old)  # what is running used the old settings
        else:
            reload = self.source != _source(self.settings)
        if reload:
            self._load(force=False)
        elif self.game:
            self.advisor = advisor.Advisor(self.game, self.progress, self.settings)
            self._warn(self.warnings)  # a failed switch to another mode hid them
            self.status.set("Settings saved.")

    def _outdated(self, used: dict) -> bool:
        """Whether work done with the settings used no longer fits the current ones."""
        return {**used, "hotkey": ""} != {**self.settings, "hotkey": ""}

    def _start_hotkey(self):
        if self.hotkey:
            self.hotkey.stop()
            self.hotkey.join(2)  # frees the key, which the new one may be too
            self.hotkey = None
        key = self.settings["hotkey"]
        self.hotkey_problem = ""
        try:
            hotkey = Hotkey(key, lambda: self.events.put(("hotkey",)))
        except ValueError as e:
            self.hotkey_problem = (
                f"The hotkey {key} does not work: {e}. Pick another and save."
            )
        else:
            hotkey.start()
            hotkey.ready.wait(2)
            if hotkey.failed:
                self.hotkey_problem = (
                    f"Hotkey {key} is used by another app. Pick another and save."
                )
            else:
                self.hotkey = hotkey
        self._warn(self.shown_warnings)

    # loading ------------------------------------------------------------

    @property
    def busy(self) -> bool:
        return self.loading or self.scanning

    def _load(self, force: bool):
        """Load game data, prices and progress in the background.

        force skips the price cache. The first load also prepares the item
        icons, which takes a while; later loads only refresh prices. During
        other work the load waits until that is done.
        """
        if self.busy:
            self.reload = force or bool(self.reload)
            return
        self.loading = True
        self.reload = None
        if self.source != _source(self.settings):
            self._warn([])  # about a mode or token that is not used anymore
        args = (force, dict(self.settings))  # a copy: the user may change them
        threading.Thread(target=self._load_worker, args=args, daemon=True).start()

    def _load_worker(self, force: bool, s: dict):
        try:
            self._say("Loading prices, quests and hideout from tarkov.dev...")
            game = gamedata.GameData(s["mode"], force=force)
            if self.index is None:
                # Kept even if this load is outdated or fails. Modes have the
                # same items and icons; only the prices in the index differ,
                # and those are set once the load is used.
                self.events.put(("index", self._build_index(game)))
            progress, problem = self._load_progress(s["tracker_token"], s["mode"])
            adv = advisor.Advisor(game, progress, s)
            warnings = [w for w in (game.warning, problem) if w]
            self.events.put(("loaded", force, s, game, progress, adv, warnings))
        except gamedata.NoSeason as e:
            log.warning("%s", e)
            self.events.put(("no_season", str(e)))
        except Exception as e:
            log.exception("Loading failed")
            self.events.put(("error", f"Loading failed: {e}"))

    def _build_index(self, game) -> vision.IconIndex:
        self._say("Downloading item icons (first start only)...")
        icons = gamedata.download_icons(
            game.items,
            lambda n, total: self._say(f"Downloading item icons {n}/{total}..."),
        )
        self._say("Preparing icons...")
        index = vision.IconIndex(icons, game.items)
        for item_id, icon in storage.load_learned_icons(game.items):
            index.learn(item_id, icon)
        self._say("Loading the item name reader...")
        vision.load_reader()
        return index

    def _load_progress(self, token: str, mode: str) -> tuple[dict | None, str]:
        """TarkovTracker progress, or None to count every quest as open, and
        what the user should know about that."""
        if not token:
            return None, ""
        self._say("Loading your TarkovTracker progress...")
        try:
            return tracker.fetch_progress(token, mode), ""
        except tracker.TrackerError as e:
            problem = str(e)
        except Exception as e:  # noqa: BLE001 - its text could hold the token
            problem = f"TarkovTracker failed ({type(e).__name__})."
        log.warning("No TarkovTracker progress: %s", problem)
        return None, f"{problem} For now, every quest and hideout level counts as open."

    def _use(self, s: dict, game, progress, adv, warnings: list[str]):
        """Advise with a finished load from now on."""
        # Another stash, or items were handed in. Those would still count as seen
        # elsewhere, and a copy that is needed for something else be sold.
        if self.source != _source(s) or self.advisor.needs != adv.needs:
            self._forget()
        self.game, self.progress, self.advisor = game, progress, adv
        self.source = _source(s)
        self.index.set_prices(game.items)
        self.form.set_traders(game)
        self.warnings = warnings
        self._warn(warnings)
        who = " with your TarkovTracker progress" if progress else ""
        self.status.set(
            f"Ready{who}. Open your stash and press {self.settings['hotkey']}."
        )

    def _auto_refresh(self):
        # forced: the cached prices are a little younger than this timer, so
        # they would count as fresh until the next round
        self._load(force=True)
        self.root.after(REFRESH_MS, self._auto_refresh)

    # scanning -----------------------------------------------------------

    def on_hotkey(self):
        """The hotkey toggles: scan, or hide the overlay if it is showing.

        During a scan it does neither: only the sign that says so is up.
        """
        if self.overlay.visible and not self.scanning:
            self.overlay.hide()
        else:
            self.scan()

    def scan(self):
        usable = self.source == _source(self.settings)
        if self.scanning or (self.loading and not usable):
            self.status.set("Still loading, try again in a moment.")
            return
        if not usable:
            self.status.set(
                "Can't scan: the data for this mode and token did not load."
                " Press Refresh prices to try again."
            )
            return
        self.scanning = True
        self.overlay.hide()
        self.status.set("Scanning...")
        # what this scan uses, even if the user changes the settings meanwhile
        used = (self.advisor, dict(self.settings), self.memory)
        hidden_ms = round((time.monotonic() - self.overlay.hidden_at) * 1000)
        self.root.after(max(0, OVERLAY_HIDE_MS - hidden_ms), self._grab, *used)

    def _grab(self, adv: advisor.Advisor, s: dict, memory: Memory):
        try:
            monitor = game_monitor()
            image = ImageGrab.grab(monitor, all_screens=True)
            shot = np.array(image)[:, :, ::-1].copy()  # RGB -> BGR
        except Exception as e:
            log.exception("Screenshot failed")
            self.events.put(("scan_failed", f"Screenshot failed: {e}"))
            return
        args = (shot, monitor[:2], adv, s, memory)
        threading.Thread(target=self._scan_worker, args=args, daemon=True).start()
        h, w = shot.shape[:2]
        self.overlay.show_scanning(w, h, monitor[:2])  # not before the screenshot

    def _scan_worker(
        self,
        shot: np.ndarray,
        corner: tuple,
        adv: advisor.Advisor,
        s: dict,
        memory: Memory,
    ):
        try:
            started = time.time()
            # the index can know an item that newer or other game data doesn't
            dets = [
                d for d in vision.scan(shot, self.index) if d.item_id in adv.game.items
            ]
            # without the stash's position, only the items on screen count
            remember = s["remember_scans"]
            stash = vision.read_stash(shot, self.index, dets) if remember else None
            advice = memory.advise(adv, dets, stash, time.monotonic())
            self._learn(shot, dets)
            seconds = time.time() - started
            self.events.put(("scanned", s, shot, corner, dets, advice, seconds))
        except Exception as e:
            log.exception("Scan failed")
            self.events.put(("scan_failed", f"Scan failed: {e}"))

    def _learn(self, shot, dets):
        """Remember how items identified by name look in the player's game.

        A trader's Sell screen shows no names, so there the app relies on
        these captures to tell items apart.
        """
        for item_id, icon in vision.learn_from(shot, dets):
            self.index.learn(item_id, icon)
            storage.save_learned_icon(item_id, icon)

    def _show_scan(self, shot, corner, dets, advice, seconds):
        self.last_scan = (shot, dets, advice)
        h, w = shot.shape[:2]
        if dets:
            self.overlay.show(w, h, dets, advice, corner)
        else:
            self.overlay.hide()
        self.results.show(advice)
        self._show_memory()
        priced = sum(a.action != advisor.Action.NONE for a in advice)
        hint = ""
        if not self.memory.lined_up:
            hint = " Counted on its own: too few items match earlier scans."
        if not self.index.learned and not any(d.by_name for d in dets):
            hint = (
                " Tip: scan your stash once on the Character screen too, so the"
                " app learns how your items look on trader screens."
            )
        total = f" {self._remembered()}." if self.settings["remember_scans"] else ""
        hides = f" {self.settings['hotkey']} hides the overlay." if dets else ""
        self.status.set(
            f"Found {len(dets)} items ({priced} priced) in {seconds:.1f}s."
            f"{total}{hides}{hint}"
        )

    def _clear_memory(self):
        self._forget()
        self.status.set("Earlier scans are forgotten. The next one starts over.")

    def _forget(self):
        """A scan that is running keeps the old memory, so it can't fill the new."""
        self.memory = Memory()
        self._show_memory()

    def _show_memory(self):
        if self.settings["remember_scans"]:
            self.memory_bar.pack(side="left")
        else:
            self.memory_bar.pack_forget()
        self.remembered.set(self._remembered())

    def _remembered(self) -> str:
        n = len(self.memory)
        return f"{n} items remembered" if n else "Nothing remembered"

    def _save_debug(self):
        if not self.last_scan:
            self.status.set("Scan first.")
            return
        folder = storage.save_debug_images(*self.last_scan)
        self.status.set(f"Saved to {folder}")
        os.startfile(folder)

    def _report_bug(self):
        """Open a report with what the app knows filled in, and its files."""
        files = "the log and two pictures of your last scan" if self.last_scan else ""
        if not messagebox.askokcancel(
            "Report a bug",
            "This opens a report on GitHub, and a folder with"
            f" {files or 'the log'}. Drag those files into the report. Nothing is"
            " sent until you submit it yourself.\n\n"
            + (
                "Reports are public, and the pictures can show player names. Look"
                " at them first, and cover or leave out what others should not see."
                if files
                else "Reports are public. Is an item marked wrong? Then press Cancel,"
                " scan it, and press Report a bug right after."
            ),
            parent=self.root,
        ):
            return
        if self.last_scan:
            h, w = self.last_scan[0].shape[:2]
        else:
            w, h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        known = {
            "template": "bug_report.yml",  # the others are the ids of its fields
            "version": __version__,
            "mode": MODE_LABELS.get(self.settings["mode"], ""),
            "windows": f"Windows {platform.release()} ({platform.version()}), {w}x{h}",
        }
        try:
            os.startfile(storage.save_report(self.last_scan))
        except OSError as e:
            log.exception("Could not save the files for a bug report")
            self.status.set(f"Could not save the files for your report: {e}")
        else:
            self.status.set("Drag the files from the folder into your report.")
        webbrowser.open(f"{ISSUE_URL}?{urlencode(known)}")

    # updates ------------------------------------------------------------

    def _check_updates(self):
        """Look for a newer release now and every few hours from then on."""
        if not self.updating:
            threading.Thread(target=self._check_update, daemon=True).start()
        self.root.after(UPDATE_CHECK_MS, self._check_updates)

    def _check_update(self):
        try:
            found = update.check()
        except Exception:
            log.exception("Update check failed")
            return
        if found:
            self.events.put(("update_found", *found))

    def _install_update(self, asset: dict):
        self.updating = True
        self.update_button.state(["disabled"])

        def work():
            try:
                update.install(
                    asset,
                    lambda n, total: self._say(
                        f"Downloading update {n >> 20}/{total >> 20} MB..."
                    ),
                )
                self.events.put(("quit",))
            except Exception as e:
                log.exception("Update failed")
                self.events.put(("update_failed", f"Update failed: {e}"))

        threading.Thread(target=work, daemon=True).start()

    def tell_update_failed(self):
        """Say that the update did not work; main calls it once, right after."""
        if messagebox.askyesno(
            "Update failed",
            "The update could not be installed, so this is still the old version."
            " Your settings are kept.\n\nTo update by hand, download"
            f" {update.ASSET}, close Keep or Sell and replace its folder with the"
            " new one.\n\nOpen the download page?",
            icon="warning",
            parent=self.root,
        ):
            webbrowser.open(update.DOWNLOAD)

    # events -------------------------------------------------------------

    def _poll(self):
        """Apply queued events on the Tk thread, then poll again."""
        try:
            while True:
                kind, *args = self.events.get_nowait()
                if kind == "quit":
                    self.root.destroy()  # the updater starts the new version
                    return
                try:
                    self._handle(kind, *args)
                except Exception as e:  # must not end the polling
                    log.exception("Handling %s failed", kind)
                    self.status.set(f"Something went wrong: {e}")
                if not self.busy and self.reload is not None:
                    self._load(self.reload)
        except queue.Empty:
            pass
        self.root.after(POLL_MS, self._poll)

    def _handle(self, kind: str, *args):
        if kind == "status":
            self.status.set(args[0])
        elif kind == "error":
            self.loading = False
            self.status.set(args[0])
        elif kind == "scan_failed":
            self.overlay.hide()
            self._end_scan()
            self.status.set(args[0])
        elif kind == "no_season":
            self.loading = False
            self.source = None  # no scans with prices from a season that is over
            self._warn([args[0]])
            self.status.set("PvP Seasonal could not be loaded.")
        elif kind == "index":
            self.index = args[0]
        elif kind == "loaded" and self.scanning:
            self.loaded = args
        elif kind == "loaded":
            self.loading = False
            force, s, *result = args
            if self._outdated(s):
                self._load(force or bool(self.reload))
            else:
                self._use(s, *result)
        elif kind == "scanned":
            self._end_scan()
            s, *result = args
            if self._outdated(s):
                self.overlay.hide()
                self._load(bool(self.reload))
            else:
                self._show_scan(*result)
        elif kind == "hotkey":
            self.on_hotkey()
        elif kind == "update_found":
            if self.updating:
                return  # found by a check that started before the install
            tag, asset = args
            self.update_button.configure(
                text=f"Update to {tag}", command=lambda: self._install_update(asset)
            )
            # before the others: on a small screen those get squeezed, not this one
            first = self.update_button.master.pack_slaves()[0]
            self.update_button.pack(side="right", before=first)
        elif kind == "update_failed":
            self.updating = False
            self.update_button.state(["!disabled"])
            self.status.set(args[0])

    def _end_scan(self):
        self.scanning = False
        if self.loaded:
            args, self.loaded = self.loaded, None
            self._handle("loaded", *args)


def _source(settings: dict) -> tuple[str, str]:
    """The settings that decide which game data and progress to load."""
    return settings["mode"], settings["tracker_token"]


def selftest() -> bool:
    """True if the parts a build can leave out load: Tk, the assets and OCR.

    The release workflow runs the built exe with --selftest. It never raises,
    because the windowed exe would show an error dialog and hang the build.
    """
    try:
        root = tk.Tk()
        root.iconbitmap(default=str(ASSETS / "icon.ico"))
        for name in ("icon.png", "check.png"):
            tk.PhotoImage(master=root, file=ASSETS / name)
        root.destroy()
    except Exception:
        log.exception("Self-test: Tk or the assets failed")
        return False
    if not vision.load_reader():
        log.error("Self-test: text recognition failed")
        return False
    log.info("Self-test passed")
    return True


def main():
    logging.basicConfig(
        filename=storage.data_dir() / "log.txt",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if sys.argv[1:2] == ["--apply-update"]:  # this is the new exe, see update.py
        update.apply(int(sys.argv[2]), Path(sys.argv[3]))
        return
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(0 if selftest() else 1)
    update.cleanup()
    setup_process()
    root = tk.Tk()
    app = App(root)
    if update.FAILED in sys.argv:  # only the updater's own start has this
        root.after(500, app.tell_update_failed)  # once the window is there
    root.mainloop()
