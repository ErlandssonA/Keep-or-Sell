"""Window, overlay and hotkey. Press the hotkey with your stash open."""

import ctypes
import json
import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import cv2
import numpy as np
from PIL import ImageGrab

from . import advisor, data, update, vision

WIN = sys.platform == "win32"
DEFAULTS = {
    "mode": "regular",
    "tracker_token": "",
    "hotkey": "F8",
    "player_level": 15,
    "flea_min_gain": 5000,
    "ammo_keep": "good",
    "quest_max_level": advisor.MAX_LEVEL,
}
COLORS = {
    "KEEP": "#f2a516",
    "FLEA": "#3b82f6",
    "TRADER": "#22c55e",
    "NONE": "#8a8a8e",
    "MONEY": "#8a8a8e",
}
TRANSPARENT = "#010203"
# Keep ammo setting: share of its caliber's best penetration, see advisor
AMMO_LABELS = {"best": "Best", "good": "Good", "most": "Most", "off": "Off"}
REFRESH_MS = 15 * 60 * 1000
LEARNED = data.data_dir() / "learned"  # item icons cut from the user's game
log = logging.getLogger("tih")


def load_settings() -> dict:
    f = data.data_dir() / "config.json"
    s = dict(DEFAULTS)
    if f.exists():
        try:
            s.update(json.loads(f.read_text("utf-8")))
        except ValueError:
            log.exception("bad config.json, using defaults")
    return s


def save_settings(s: dict):
    (data.data_dir() / "config.json").write_text(json.dumps(s, indent=2), "utf-8")


# --- Windows helpers --------------------------------------------------------


def parse_hotkey(text: str) -> tuple[int, int]:
    """'Ctrl+Shift+F8' -> (modifiers, virtual key code)."""
    mods, vk = 0, 0
    for part in text.replace(" ", "").upper().split("+"):
        if part in ("CTRL", "CONTROL"):
            mods |= 0x2
        elif part == "ALT":
            mods |= 0x1
        elif part == "SHIFT":
            mods |= 0x4
        elif part.startswith("F") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            vk = 0x6F + int(part[1:])
        elif len(part) == 1 and part.isalnum():
            vk = ord(part)
        else:
            raise ValueError(f"unknown key: {part}")
    if not vk:
        raise ValueError("no key given")
    return mods, vk


class Hotkey(threading.Thread):
    """Global hotkey through RegisterHotKey; works while the game has focus."""

    def __init__(self, text: str, on_press):
        super().__init__(daemon=True)
        self.mods, self.vk = parse_hotkey(text)
        self.on_press = on_press
        self.tid = 0
        self.ok = threading.Event()
        self.failed = False

    def run(self):
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, 1, self.mods | 0x4000, self.vk):
            self.failed = True
            self.ok.set()
            return
        self.ok.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                self.on_press()
        user32.UnregisterHotKey(None, 1)

    def stop(self):
        if self.tid:
            ctypes.windll.user32.PostThreadMessageW(self.tid, 0x0012, 0, 0)  # WM_QUIT


def click_through(win: tk.Toplevel):
    """Let mouse clicks pass through the overlay to the game."""
    if not WIN:
        return
    user32 = ctypes.windll.user32
    get_parent = user32.GetParent
    get_parent.argtypes = [ctypes.c_void_p]
    get_parent.restype = ctypes.c_void_p
    hwnd = get_parent(win.winfo_id())
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        get_style = user32.GetWindowLongPtrW
        set_style = user32.SetWindowLongPtrW
        long_ptr = ctypes.c_ssize_t
    else:
        get_style = user32.GetWindowLongW
        set_style = user32.SetWindowLongW
        long_ptr = ctypes.c_int
    get_style.argtypes = [ctypes.c_void_p, ctypes.c_int]
    get_style.restype = long_ptr
    set_style.argtypes = [ctypes.c_void_p, ctypes.c_int, long_ptr]
    set_style.restype = long_ptr
    style = get_style(hwnd, -20)
    # WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    style |= 0x80000 | 0x20 | 0x80 | 0x8000000
    set_style(hwnd, -20, style)


# --- app --------------------------------------------------------------------


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = load_settings()
        self.events: queue.Queue = queue.Queue()
        self.game = self.index = self.adv = self.progress = None
        self.busy = False
        self.hotkey = None
        self.last = None  # (screenshot, detections, advice) for debug saves
        self.overlay_on = False

        root.title("Keep or Sell")
        icons = Path(__file__).parent / "assets"
        if WIN:  # the .ico has crisp small sizes for the title bar and taskbar
            root.iconbitmap(default=str(icons / "icon.ico"))
        else:
            root.iconphoto(True, tk.PhotoImage(file=icons / "icon.png"))
        root.geometry("980x620")
        root.minsize(760, 420)
        self._build_ui()
        self._build_overlay()
        self._start_hotkey()
        self._load(force=False)
        root.after(100, self._poll)
        root.after(REFRESH_MS, self._auto_refresh)
        threading.Thread(target=self._check_update, daemon=True).start()

    # UI ---------------------------------------------------------------------

    def _style(self):
        bg, card, line, fg, muted = (
            "#0b0b0c",
            "#161617",
            "#262628",
            "#ececec",
            "#8a8a8e",
        )
        st = ttk.Style(self.root)
        st.theme_use("clam")
        self.root.configure(bg=bg)
        st.configure(
            ".",
            background=bg,
            foreground=fg,
            fieldbackground=card,
            bordercolor=line,
            lightcolor=line,
            darkcolor=line,
            troughcolor=bg,
            insertcolor=fg,
            font=("Segoe UI", 10),
        )
        st.configure("Muted.TLabel", foreground=muted)
        st.configure("Total.TLabel", font=("Segoe UI", 11, "bold"))
        st.configure("TButton", background=card, padding=(10, 4))
        st.map("TButton", background=[("active", line)])
        st.configure("Accent.TButton", background="#3b5bd6")
        st.map("Accent.TButton", background=[("active", "#4a6ae0")])
        st.map(
            "TCombobox",
            fieldbackground=[("readonly", card)],
            foreground=[("readonly", fg)],
        )
        st.configure(
            "Treeview",
            background=card,
            fieldbackground=card,
            rowheight=24,
            borderwidth=0,
        )
        st.configure("Treeview.Heading", background=bg, foreground=muted, relief="flat")
        st.map(
            "Treeview", background=[("selected", line)], foreground=[("selected", fg)]
        )

    def _build_ui(self):
        self._style()
        s = self.settings
        top = ttk.Frame(self.root, padding=(12, 10, 12, 4))
        top.pack(fill="x")
        self.v_mode = tk.StringVar(value="PvE" if s["mode"] == "pve" else "PvP")
        self.v_token = tk.StringVar(value=s["tracker_token"])
        self.v_hotkey = tk.StringVar(value=s["hotkey"])
        self.v_level = tk.IntVar(value=s["player_level"])
        self.v_gain = tk.IntVar(value=s["flea_min_gain"])
        self.v_ammo = tk.StringVar(value=AMMO_LABELS.get(s["ammo_keep"], "Good"))
        self.v_quests = tk.IntVar(value=s["quest_max_level"])

        def field(row, col, text, widget):
            ttk.Label(top, text=text, style="Muted.TLabel").grid(
                row=row, column=col, sticky="w", padx=(0, 4), pady=3
            )
            widget.grid(row=row, column=col + 1, sticky="w", padx=(0, 16), pady=3)

        field(
            0,
            0,
            "Mode",
            ttk.Combobox(
                top,
                textvariable=self.v_mode,
                values=["PvP", "PvE"],
                width=5,
                state="readonly",
            ),
        )
        field(
            0,
            2,
            "TarkovTracker token",
            ttk.Entry(top, textvariable=self.v_token, show="*", width=26),
        )
        field(0, 4, "Hotkey", ttk.Entry(top, textvariable=self.v_hotkey, width=10))
        field(
            0,
            6,
            "Keep for quests up to level",
            ttk.Spinbox(top, from_=1, to=79, textvariable=self.v_quests, width=4),
        )
        field(
            1,
            0,
            "Level",
            ttk.Spinbox(top, from_=1, to=79, textvariable=self.v_level, width=4),
        )
        field(
            1,
            2,
            "Flea only if it pays ₽ more",
            ttk.Spinbox(
                top,
                from_=0,
                to=1_000_000,
                increment=1000,
                textvariable=self.v_gain,
                width=9,
            ),
        )
        field(
            1,
            4,
            "Keep ammo",
            ttk.Combobox(
                top,
                textvariable=self.v_ammo,
                values=list(AMMO_LABELS.values()),
                width=6,
                state="readonly",
            ),
        )
        ttk.Button(top, text="Save settings", command=self._save).grid(
            row=1, column=6, sticky="w"
        )

        bar = ttk.Frame(self.root, padding=(12, 6))
        bar.pack(fill="x")
        ttk.Button(
            bar,
            text="Scan in 3 s",
            style="Accent.TButton",
            command=lambda: self.root.after(3000, self.scan),
        ).pack(side="left")
        ttk.Button(bar, text="Hide overlay", command=self.hide_overlay).pack(
            side="left", padx=6
        )
        ttk.Button(
            bar, text="Refresh prices", command=lambda: self._load(force=True)
        ).pack(side="left")
        ttk.Button(bar, text="Save debug image", command=self._save_debug).pack(
            side="left", padx=6
        )
        self.update_btn = ttk.Button(bar, style="Accent.TButton")  # shown if newer
        self.status = tk.StringVar(value="Starting...")
        ttk.Label(
            self.root, textvariable=self.status, style="Muted.TLabel", padding=(12, 0)
        ).pack(fill="x")

        self.totals = tk.StringVar()
        ttk.Label(
            self.root, textvariable=self.totals, style="Total.TLabel", padding=(12, 8)
        ).pack(fill="x")

        cols = ("qty", "action", "where", "each", "total", "slot", "needs")
        frame = ttk.Frame(self.root, padding=(12, 0, 12, 12))
        frame.pack(fill="both", expand=True)
        self.table = ttk.Treeview(frame, columns=cols, show="tree headings")
        self.table.heading("#0", text="Item", anchor="w")
        self.table.column("#0", width=250)
        for c, t, w in [
            ("qty", "Qty", 40),
            ("action", "Do", 60),
            ("where", "Sell to", 90),
            ("each", "₽ each", 75),
            ("total", "₽ total", 80),
            ("slot", "₽ / slot", 75),
            ("needs", "Needed for", 360),
        ]:
            right = c in ("qty", "each", "total", "slot")
            self.table.heading(c, text=t, anchor="e" if right else "w")
            self.table.column(
                c, width=w, anchor="e" if right else "w", stretch=c == "needs"
            )
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=sb.set)
        self.table.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        for a, c in COLORS.items():
            self.table.tag_configure(a, foreground=c)

    def _build_overlay(self):
        ov = tk.Toplevel(self.root)
        ov.overrideredirect(True)
        ov.attributes("-topmost", True)
        ov.configure(bg=TRANSPARENT)
        if WIN:
            ov.attributes("-transparentcolor", TRANSPARENT)
        self.canvas = tk.Canvas(ov, bg=TRANSPARENT, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        ov.withdraw()
        self.overlay = ov
        ov.update_idletasks()
        click_through(ov)

    def _save(self):
        try:
            parse_hotkey(self.v_hotkey.get())
        except ValueError as e:
            self.status.set(f"Hotkey: {e}")
            return
        old = dict(self.settings)
        self.settings.update(
            mode="pve" if self.v_mode.get() == "PvE" else "regular",
            tracker_token=self.v_token.get().strip(),
            hotkey=self.v_hotkey.get().strip(),
            player_level=int(self.v_level.get()),
            flea_min_gain=int(self.v_gain.get()),
            ammo_keep={v: k for k, v in AMMO_LABELS.items()}[self.v_ammo.get()],
            quest_max_level=int(self.v_quests.get()),
        )
        save_settings(self.settings)
        if old["hotkey"] != self.settings["hotkey"]:
            self._start_hotkey()
        reload_data = (
            old["mode"] != self.settings["mode"]
            or old["tracker_token"] != self.settings["tracker_token"]
        )
        if reload_data:
            self._load(force=False)
        elif self.game:
            self.adv = advisor.Advisor(self.game, self.progress, self.settings)
            self.status.set("Settings saved.")

    def _start_hotkey(self):
        if self.hotkey:
            self.hotkey.stop()
            self.hotkey = None
        if not WIN:
            return
        try:
            hk = Hotkey(self.settings["hotkey"], lambda: self.events.put(("hotkey",)))
        except ValueError as e:
            self.status.set(f"Hotkey: {e}")
            return
        hk.start()
        hk.ok.wait(2)
        if hk.failed:
            self.status.set(
                f"Hotkey {self.settings['hotkey']} is used by another app. Pick another."
            )
        else:
            self.hotkey = hk

    # loading ----------------------------------------------------------------

    def _load(self, force: bool):
        if self.busy:
            return
        self.busy = True
        threading.Thread(target=self._load_worker, args=(force,), daemon=True).start()

    def _load_worker(self, force: bool):
        say = lambda m: self.events.put(("status", m))
        try:
            s = self.settings
            say("Loading prices, quests and hideout from tarkov.dev...")
            game = data.GameData(s["mode"], force=force)
            if self.index is None:
                say("Downloading item icons (first start only)...")
                icons = data.download_icons(
                    game.items, lambda n, t: say(f"Downloading item icons {n}/{t}...")
                )
                say("Preparing icons...")
                index = vision.IconIndex(icons, game.items)
                for f in LEARNED.glob("*.png"):
                    try:
                        icon = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR)
                    except OSError:
                        log.exception("Could not read learned icon %s", f)
                        continue
                    if icon is not None and f.stem in game.items:
                        index.learn(f.stem, icon)
                say("Loading the item name reader...")
                vision.load_reader()
            else:
                index = self.index
                index.set_prices(game.items)
            progress = None
            if s["tracker_token"]:
                say("Loading your TarkovTracker progress...")
                try:
                    progress = data.fetch_tracker_progress(s["tracker_token"])
                except Exception as e:
                    log.exception("tracker")
                    say(f"TarkovTracker failed ({e}); using all quests.")
                    time.sleep(2)
            adv = advisor.Advisor(game, progress, s)
            self.events.put(("loaded", game, index, progress, adv))
        except Exception as e:
            log.exception("load")
            self.events.put(("error", f"Loading failed: {e}"))

    def _check_update(self):
        try:
            found = update.check()
        except Exception:
            log.exception("update check")
            return
        if found:
            self.events.put(("update", *found))

    def _install_update(self, asset: dict):
        self.update_btn.state(["disabled"])
        say = lambda m: self.events.put(("status", m))

        def work():
            try:
                update.install(
                    asset,
                    lambda n, t: say(f"Downloading update {n >> 20}/{t >> 20} MB..."),
                )
                self.events.put(("quit",))
            except Exception as e:
                log.exception("update")
                self.events.put(("update_failed", f"Update failed: {e}"))

        threading.Thread(target=work, daemon=True).start()

    def _auto_refresh(self):
        self._load(force=False)
        self.root.after(REFRESH_MS, self._auto_refresh)

    # scanning ---------------------------------------------------------------

    def on_hotkey(self):
        if self.overlay_on:
            self.hide_overlay()
        else:
            self.scan()

    def scan(self):
        if not self.adv or self.busy:
            self.status.set("Still loading, try again in a moment.")
            return
        self.busy = True
        self.hide_overlay()
        self.status.set("Scanning...")
        # let the overlay disappear before the screenshot
        self.root.after(120, self._grab)

    def _grab(self):
        try:
            shot = np.array(ImageGrab.grab())[:, :, ::-1].copy()  # RGB -> BGR
            threading.Thread(
                target=self._scan_worker, args=(shot,), daemon=True
            ).start()
        except Exception as e:
            log.exception("screenshot")
            self.events.put(("error", f"Screenshot failed: {e}"))

    def _scan_worker(self, shot):
        try:
            t = time.time()
            dets = vision.scan(shot, self.index)
            advice = self.adv.advise([(d.item_id, d.fir) for d in dets])
            self._learn(shot, dets)
            self.events.put(("scanned", shot, dets, advice, time.time() - t))
        except Exception as e:
            log.exception("scan")
            self.events.put(("error", f"Scan failed: {e}"))

    def _learn(self, shot, dets):
        """Remember how named items look in this game, for Sell screens."""
        try:
            LEARNED.mkdir(parents=True, exist_ok=True)
        except OSError:
            log.exception("Could not create learned icon directory %s", LEARNED)
            return
        for item_id, icon in vision.learn_from(shot, dets):
            self.index.learn(item_id, icon)
            ok, png = cv2.imencode(".png", icon)
            if ok:  # tofile copes with non-ASCII user folders on Windows
                try:
                    png.tofile(LEARNED / f"{item_id}.png")
                except OSError:
                    log.exception("Could not save learned icon for %s", item_id)

    def _show(self, shot, dets, advice, secs):
        self.last = (shot, dets, advice)
        h, w = shot.shape[:2]
        sc = vision.scale_for(w, h)
        c = self.canvas
        c.delete("all")
        self.overlay.geometry(f"{w}x{h}+0+0")
        font = ("Segoe UI", max(7, round(7 * sc)), "bold")
        for d, a in zip(dets, advice):
            if a.action == "MONEY":
                continue
            col = COLORS[a.action]
            c.create_rectangle(
                d.x + 1, d.y + 1, d.x + d.w - 1, d.y + d.h - 1, outline=col, width=2
            )
            l1, l2 = advisor.label(a)
            text = l1 if not l2 else f"{l1}\n{l2[:14]}"
            t = c.create_text(
                d.x + 4, d.y + d.h - 3, text=text, anchor="sw", fill=col, font=font
            )
            bx = c.bbox(t)
            bg = c.create_rectangle(
                bx[0] - 2, bx[1] - 1, bx[2] + 2, bx[3] + 1, fill="#0b0b0c", outline=""
            )
            c.tag_lower(bg, t)
        self.overlay.deiconify()
        self.overlay.lift()
        self.overlay_on = True
        self._fill_table(advice)
        known = sum(a.action != "NONE" for a in advice)
        key = self.settings["hotkey"]
        hint = ""
        if not self.index.learned and not any(d.by_name for d in dets):
            hint = (
                " Tip: scan your stash once on the Character screen too, so the"
                " app learns how your items look on trader screens."
            )
        self.status.set(
            f"Found {len(dets)} items ({known} priced) in {secs:.1f}s. {key} hides the overlay.{hint}"
        )

    def _fill_table(self, advice):
        t = self.table
        t.delete(*t.get_children())
        rows: dict[tuple, list] = {}
        for a in advice:
            rows.setdefault((a.item_id, a.action, a.fir), []).append(a)
        order = {"KEEP": 0, "FLEA": 1, "TRADER": 2, "NONE": 3, "MONEY": 4}

        def rub(v):
            return f"{v:,}".replace(",", " ")

        for group in sorted(
            rows.values(), key=lambda g: (order[g[0].action], -g[0].price * len(g))
        ):
            a = group[0]
            fir = {True: "  (FIR)", False: "  (not FIR)"}.get(a.fir, "")
            t.insert(
                "",
                "end",
                text=a.name + fir,
                values=(
                    len(group),
                    a.action.title(),
                    a.where if a.action in ("FLEA", "TRADER") else "",
                    rub(a.price),
                    rub(a.price * len(group)),
                    rub(a.per_slot),
                    advisor.need_summary(a.needs)
                    or (a.where if a.action == "KEEP" else ""),
                ),
                tags=(a.action,),
            )
        sums: dict[str, list] = {}
        for a in advice:
            if a.action in ("FLEA", "TRADER"):
                k = sums.setdefault(a.where, [0, 0])
                k[0] += 1
                k[1] += a.price
        parts = [
            f"{w} {rub(v)}"
            for w, (_, v) in sorted(sums.items(), key=lambda kv: -kv[1][1])
        ]
        n_sell = sum(n for n, _ in sums.values())
        keep = sum(a.action == "KEEP" for a in advice)
        self.totals.set(
            f"Sell {n_sell} for {rub(sum(v for _, v in sums.values()))} ₽"
            + (f"   ({', '.join(parts)})" if parts else "")
            + f"      Keep {keep}"
        )

    def hide_overlay(self):
        self.overlay.withdraw()
        self.overlay_on = False

    def _save_debug(self):
        if not self.last:
            self.status.set("Scan first.")
            return
        shot, dets, advice = self.last
        d = data.data_dir() / "debug"
        d.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        cv2.imwrite(str(d / f"{stamp}-screen.png"), shot)
        out = shot.copy()
        for det, a in zip(dets, advice):
            cv2.rectangle(
                out, (det.x, det.y), (det.x + det.w, det.y + det.h), (0, 255, 0), 2
            )
            cv2.putText(
                out,
                f"{a.short} {det.score:.2f}",
                (det.x + 3, det.y + det.h - 6),
                0,
                0.4,
                (0, 255, 255),
                1,
            )
        cv2.imwrite(str(d / f"{stamp}-result.png"), out)
        self.status.set(f"Saved to {d}")
        if WIN:
            os.startfile(d)

    # events -----------------------------------------------------------------

    def _poll(self):
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "status":
                    self.status.set(ev[1])
                elif kind == "error":
                    self.busy = False
                    self.status.set(ev[1])
                elif kind == "loaded":
                    _, self.game, self.index, self.progress, self.adv = ev
                    self.busy = False
                    who = " with your TarkovTracker progress" if self.progress else ""
                    self.status.set(
                        f"Ready{who}. Open your stash and press {self.settings['hotkey']}."
                    )
                elif kind == "scanned":
                    self.busy = False
                    self._show(*ev[1:])
                elif kind == "hotkey":
                    self.on_hotkey()
                elif kind == "update":
                    self.update_btn.configure(
                        text=f"Update to {ev[1]}",
                        command=lambda a=ev[2]: self._install_update(a),
                    )
                    self.update_btn.pack(side="right")
                elif kind == "update_failed":
                    self.update_btn.state(["!disabled"])
                    self.status.set(ev[1])
                elif kind == "quit":
                    self.root.destroy()  # the new version starts when this exits
                    return
        except queue.Empty:
            pass
        self.root.after(50, self._poll)


def main():
    logging.basicConfig(
        filename=data.data_dir() / "log.txt",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    if sys.argv[1:2] == ["--apply-update"]:  # started by install() as the new exe
        update.apply(int(sys.argv[2]), Path(sys.argv[3]))
        return
    update.cleanup()
    if WIN:
        # own taskbar entry and icon, also when started as pythonw from source
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KeepOrSell")
        try:
            result = ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels
            if result != 0:
                ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    App(root)
    root.mainloop()
