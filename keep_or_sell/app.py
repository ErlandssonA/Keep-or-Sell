"""The main window and the work behind it.

Tk may only be used from its own thread, while loading data, scanning and
updating take seconds. Those run on worker threads and report back as
events on a queue, which the Tk thread polls and applies.
"""

import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk

import numpy as np
from PIL import ImageGrab

from . import __version__, advisor, gamedata, storage, tracker, update, vision
from .ui import theme
from .ui.overlay import Overlay
from .ui.results import Results
from .ui.settings_form import SettingsForm
from .win32 import WIN, Hotkey, dark_title_bar, setup_process

REFRESH_MS = 15 * 60 * 1000  # tarkov.dev updates flea prices about this often
POLL_MS = 50
SCAN_DELAY_MS = 3000  # time to switch to the game after clicking Scan
OVERLAY_HIDE_MS = 120  # lets the old overlay vanish before the screenshot
ASSETS = Path(__file__).parent / "assets"
AUTHOR_URL = "https://github.com/ErlandssonA"

log = logging.getLogger(__name__)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = storage.load_settings()
        self.events: queue.Queue = queue.Queue()
        # set together once loading finished, replaced on every reload
        self.game = self.index = self.progress = self.advisor = None
        self.busy = False  # loading or scanning; one at a time
        self.hotkey: Hotkey | None = None
        self.last_scan = None  # (screenshot, detections, advice), for debug saves

        dev = __version__ == "dev"  # run from source, or a test build
        root.title("Keep or Sell" if dev else f"Keep or Sell {__version__}")
        if WIN:  # the .ico has crisp small sizes for the title bar and taskbar
            root.iconbitmap(default=str(ASSETS / "icon.ico"))
        else:
            root.iconphoto(True, tk.PhotoImage(file=ASSETS / "icon.png"))
        root.geometry("980x620")
        root.minsize(760, 420)
        theme.apply(root)
        dark_title_bar(root, theme.BG)

        self.form = SettingsForm(root, self.settings, self._save_settings)
        self.form.pack(fill="x")
        self._build_toolbar()
        self.status = tk.StringVar(value="Starting...")
        ttk.Label(
            root, textvariable=self.status, style="Muted.TLabel", padding=(12, 0)
        ).pack(fill="x")
        self._build_credit()  # packed before the table, which takes the rest
        self.results = Results(root)
        self.overlay = Overlay(root)

        self._start_hotkey()
        self._load(force=False)
        root.after(POLL_MS, self._poll)
        root.after(REFRESH_MS, self._auto_refresh)
        threading.Thread(target=self._check_update, daemon=True).start()

    def _build_toolbar(self):
        bar = ttk.Frame(self.root, padding=(12, 6))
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
        button("Hide overlay", lambda: self.overlay.hide(), padx=6)
        button("Refresh prices", lambda: self._load(force=True))
        button("Save debug image", self._save_debug, padx=6)
        # packed on the right only once a newer release is found
        self.update_button = ttk.Button(bar, style="Accent.TButton")

    def _build_credit(self):
        link = ttk.Label(
            self.root,
            text="Made by Erlandsson",
            style="Link.TLabel",
            cursor="hand2",
            padding=(12, 0, 12, 6),
        )
        link.pack(side="bottom", anchor="e")
        link.bind("<Button-1>", lambda _: webbrowser.open(AUTHOR_URL))
        link.bind("<Enter>", lambda _: link.configure(foreground=theme.TEXT))
        link.bind("<Leave>", lambda _: link.configure(foreground=theme.MUTED))

    def _say(self, message: str):
        """Show a status message; safe from any thread."""
        self.events.put(("status", message))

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
        if old["hotkey"] != self.settings["hotkey"]:
            self._start_hotkey()
        if any(old[k] != self.settings[k] for k in ("mode", "tracker_token")):
            self._load(force=False)  # other prices or other progress
        elif self.game:
            self.advisor = advisor.Advisor(self.game, self.progress, self.settings)
            self.status.set("Settings saved.")

    def _start_hotkey(self):
        if self.hotkey:
            self.hotkey.stop()
            self.hotkey = None
        if not WIN:
            return
        key = self.settings["hotkey"]
        try:
            hotkey = Hotkey(key, lambda: self.events.put(("hotkey",)))
        except ValueError as e:
            self.status.set(f"Hotkey: {e}")
            return
        hotkey.start()
        hotkey.ready.wait(2)
        if hotkey.failed:
            self.status.set(f"Hotkey {key} is used by another app. Pick another.")
        else:
            self.hotkey = hotkey

    # loading ------------------------------------------------------------

    def _load(self, force: bool):
        """Load game data, prices and progress in the background.

        force skips the price cache. The first load also prepares the item
        icons, which takes a while; later loads only refresh prices.
        """
        if self.busy:
            return
        self.busy = True
        threading.Thread(target=self._load_worker, args=(force,), daemon=True).start()

    def _load_worker(self, force: bool):
        s = self.settings
        try:
            self._say("Loading prices, quests and hideout from tarkov.dev...")
            game = gamedata.GameData(s["mode"], force=force)
            if self.index is None:
                index = self._build_index(game)
            else:
                index = self.index
                index.set_prices(game.items)
            progress = self._load_progress(s["tracker_token"])
            adv = advisor.Advisor(game, progress, s)
            self.events.put(("loaded", game, index, progress, adv))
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

    def _load_progress(self, token: str) -> dict | None:
        """TarkovTracker progress, or None to count every quest as open."""
        if not token:
            return None
        self._say("Loading your TarkovTracker progress...")
        try:
            return tracker.fetch_progress(token)
        except Exception as e:
            log.exception("TarkovTracker failed")
            self._say(f"TarkovTracker failed ({e}); using all quests.")
            time.sleep(2)  # long enough to read before the next status
            return None

    def _auto_refresh(self):
        self._load(force=False)
        self.root.after(REFRESH_MS, self._auto_refresh)

    # scanning -----------------------------------------------------------

    def on_hotkey(self):
        """The hotkey toggles: scan, or hide the overlay if it is showing."""
        if self.overlay.visible:
            self.overlay.hide()
        else:
            self.scan()

    def scan(self):
        if not self.advisor or self.busy:
            self.status.set("Still loading, try again in a moment.")
            return
        self.busy = True
        self.overlay.hide()
        self.status.set("Scanning...")
        self.root.after(OVERLAY_HIDE_MS, self._grab)

    def _grab(self):
        try:
            shot = np.array(ImageGrab.grab())[:, :, ::-1].copy()  # RGB -> BGR
        except Exception as e:
            log.exception("Screenshot failed")
            self.events.put(("error", f"Screenshot failed: {e}"))
            return
        threading.Thread(target=self._scan_worker, args=(shot,), daemon=True).start()

    def _scan_worker(self, shot: np.ndarray):
        try:
            started = time.time()
            dets = vision.scan(shot, self.index)
            advice = self.advisor.advise([(d.item_id, d.fir) for d in dets])
            self._learn(shot, dets)
            self.events.put(("scanned", shot, dets, advice, time.time() - started))
        except Exception as e:
            log.exception("Scan failed")
            self.events.put(("error", f"Scan failed: {e}"))

    def _learn(self, shot, dets):
        """Remember how items identified by name look in the player's game.

        A trader's Sell screen shows no names, so there the app relies on
        these captures to tell items apart.
        """
        for item_id, icon in vision.learn_from(shot, dets):
            self.index.learn(item_id, icon)
            storage.save_learned_icon(item_id, icon)

    def _show_scan(self, shot, dets, advice, seconds):
        self.last_scan = (shot, dets, advice)
        h, w = shot.shape[:2]
        self.overlay.show(w, h, dets, advice)
        self.results.show(advice)
        priced = sum(a.action != advisor.Action.NONE for a in advice)
        hint = ""
        if not self.index.learned and not any(d.by_name for d in dets):
            hint = (
                " Tip: scan your stash once on the Character screen too, so the"
                " app learns how your items look on trader screens."
            )
        self.status.set(
            f"Found {len(dets)} items ({priced} priced) in {seconds:.1f}s."
            f" {self.settings['hotkey']} hides the overlay.{hint}"
        )

    def _save_debug(self):
        if not self.last_scan:
            self.status.set("Scan first.")
            return
        folder = storage.save_debug_images(*self.last_scan)
        self.status.set(f"Saved to {folder}")
        if WIN:
            os.startfile(folder)

    # updates ------------------------------------------------------------

    def _check_update(self):
        try:
            found = update.check()
        except Exception:
            log.exception("Update check failed")
            return
        if found:
            self.events.put(("update_found", *found))

    def _install_update(self, asset: dict):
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

    # events -------------------------------------------------------------

    def _poll(self):
        """Apply queued events on the Tk thread, then poll again."""
        try:
            while True:
                kind, *args = self.events.get_nowait()
                if kind == "quit":
                    self.root.destroy()  # the updater starts the new version
                    return
                self._handle(kind, *args)
        except queue.Empty:
            pass
        self.root.after(POLL_MS, self._poll)

    def _handle(self, kind: str, *args):
        if kind == "status":
            self.status.set(args[0])
        elif kind == "error":
            self.busy = False
            self.status.set(args[0])
        elif kind == "loaded":
            self.game, self.index, self.progress, self.advisor = args
            self.busy = False
            who = " with your TarkovTracker progress" if self.progress else ""
            self.status.set(
                f"Ready{who}. Open your stash and press {self.settings['hotkey']}."
            )
        elif kind == "scanned":
            self.busy = False
            self._show_scan(*args)
        elif kind == "hotkey":
            self.on_hotkey()
        elif kind == "update_found":
            tag, asset = args
            self.update_button.configure(
                text=f"Update to {tag}", command=lambda: self._install_update(asset)
            )
            self.update_button.pack(side="right")
        elif kind == "update_failed":
            self.update_button.state(["!disabled"])
            self.status.set(args[0])


def selftest() -> bool:
    """True if the parts a build can leave out load: Tk, the assets and OCR.

    The release workflow runs the built exe with --selftest. It never raises,
    because the windowed exe would show an error dialog and hang the build.
    """
    try:
        root = tk.Tk()
        if WIN:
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
    App(root)
    root.mainloop()
