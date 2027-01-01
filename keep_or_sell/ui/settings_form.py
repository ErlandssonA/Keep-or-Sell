"""The settings fields at the top of the window."""

import tkinter as tk
from tkinter import ttk

from ..advisor import MAX_LEVEL
from ..win32 import parse_hotkey
from .theme import CARD, LINE, TEXT

# Keep ammo choices, as stored in the settings -> as shown (see advisor.ammo)
AMMO_LABELS = {"best": "Best", "good": "Good", "most": "Most", "off": "Off"}
MODE_LABELS = {"regular": "PvP", "pve": "PvE", "pvp-season": "PvP Seasonal"}


class SettingsForm(ttk.Frame):
    def __init__(self, parent, settings: dict, on_save):
        super().__init__(parent, padding=(12, 10, 12, 4))
        s = settings
        self.mode = tk.StringVar(value=MODE_LABELS.get(s["mode"], "PvP"))
        self.token = tk.StringVar(value=s["tracker_token"])
        self.hotkey = tk.StringVar(value=s["hotkey"])
        self.quest_level = tk.IntVar(value=s["quest_max_level"])
        self.level = tk.IntVar(value=s["player_level"])
        self.flea_gain = tk.IntVar(value=s["flea_min_gain"])
        self.ammo = tk.StringVar(value=AMMO_LABELS.get(s["ammo_keep"], "Good"))
        self.intel = tk.BooleanVar(value=bool(s["intel_center_3"]))
        self.remember = tk.BooleanVar(value=bool(s["remember_scans"]))
        # by trader name, which the game data gives once it is loaded
        self.excluded = {
            name: tk.BooleanVar(value=True) for name in s["excluded_traders"]
        }

        def readonly_choice(var, values, width):
            return ttk.Combobox(
                self, textvariable=var, values=values, width=width, state="readonly"
            )

        def level_box(var, parent=self):
            return ttk.Spinbox(parent, from_=1, to=MAX_LEVEL, textvariable=var, width=4)

        self._field(
            0, 0, "Mode", readonly_choice(self.mode, list(MODE_LABELS.values()), 12)
        )
        self._field(
            0,
            2,
            "TarkovTracker token",
            ttk.Entry(self, textvariable=self.token, show="*", width=12),
        )
        self._field(0, 4, "Hotkey", ttk.Entry(self, textvariable=self.hotkey, width=10))
        self._field(1, 0, "Level", level_box(self.level))
        gain = ttk.Spinbox(
            self,
            from_=0,
            to=1_000_000,
            increment=1000,
            textvariable=self.flea_gain,
            width=9,
        )
        self._field(1, 2, "Flea only if it pays ₽ more", gain)
        self._field(
            1, 4, "Keep ammo", readonly_choice(self.ammo, list(AMMO_LABELS.values()), 6)
        )
        ttk.Checkbutton(self, text="Intel Center 3", variable=self.intel).grid(
            row=1, column=6, sticky="w"
        )
        row = ttk.Frame(self)
        row.grid(row=2, column=0, columnspan=6, sticky="w")
        ttk.Label(row, text="Never sell to", style="Muted.TLabel").pack(side="left")
        self.trader_button = ttk.Menubutton(row, width=22)
        self.trader_button.pack(side="left", padx=(4, 16))
        ttk.Label(row, text="Keep for quests up to level", style="Muted.TLabel").pack(
            side="left"
        )
        level_box(self.quest_level, row).pack(side="left", padx=(4, 0))
        self.trader_menu = tk.Menu(
            self.trader_button,
            tearoff=False,
            background=CARD,
            foreground=TEXT,
            activebackground=LINE,
            activeforeground=TEXT,
            selectcolor=TEXT,
        )
        self.trader_button.configure(menu=self.trader_menu)
        self._fill_traders(set())
        ttk.Button(self, text="Save settings", command=on_save).grid(
            row=2, column=6, sticky="w", pady=3
        )
        row = ttk.Frame(self)
        row.grid(row=3, column=0, columnspan=7, sticky="w", pady=3)
        ttk.Checkbutton(
            row, text="Remember earlier scans (experimental)", variable=self.remember
        ).pack(side="left")
        ttk.Label(
            row,
            text="Can be wrong: check your other copies before you sell.",
            style="Muted.TLabel",
        ).pack(side="left", padx=(8, 0))

    def _field(self, row: int, col: int, text: str, widget: tk.Widget):
        ttk.Label(self, text=text, style="Muted.TLabel").grid(
            row=row, column=col, sticky="w", padx=(0, 4), pady=3
        )
        widget.grid(row=row, column=col + 1, sticky="w", padx=(0, 16), pady=3)

    def set_traders(self, game):
        """Offer the traders that buy items in game, the loaded game data."""
        self._fill_traders(
            {
                game.traders[offer["trader"]]
                for item in game.items.values()
                for offer in item.get("sellToTrader") or []
                if offer["trader"] in game.traders
            }
        )

    def _fill_traders(self, names: set[str]):
        """List names, and the excluded traders this mode doesn't have."""
        shown = sorted(names | set(self._excluded()))
        if shown != self._listed():  # else leave it be, it may be open
            self.trader_menu.delete(0, "end")
            for name in shown:
                self.trader_menu.add_checkbutton(
                    label=name,
                    variable=self.excluded.setdefault(name, tk.BooleanVar(self)),
                    command=self._name_excluded,
                )
        self._name_excluded()

    def _listed(self) -> list[str]:
        last = self.trader_menu.index("end")
        if last is None:
            return []
        return [self.trader_menu.entrycget(i, "label") for i in range(last + 1)]

    def _excluded(self) -> list[str]:
        return sorted(name for name, var in self.excluded.items() if var.get())

    def _name_excluded(self):
        names = self._excluded()
        text = ", ".join(names) if len(names) <= 2 else f"{len(names)} traders"
        self.trader_button.configure(text=text or "Nobody excluded")

    def values(self) -> dict:
        """The fields as settings. Raises ValueError with a message for the user."""
        hotkey = self.hotkey.get().strip()
        try:
            parse_hotkey(hotkey)
        except ValueError as e:
            raise ValueError(f"Hotkey: {e}") from None
        try:
            numbers = {
                "player_level": int(self.level.get()),
                "flea_min_gain": int(self.flea_gain.get()),
                "quest_max_level": int(self.quest_level.get()),
            }
        except (tk.TclError, ValueError):
            raise ValueError("Level and price fields need whole numbers.") from None
        return {
            "mode": {v: k for k, v in MODE_LABELS.items()}[self.mode.get()],
            "tracker_token": self.token.get().strip(),
            "hotkey": hotkey,
            "ammo_keep": {v: k for k, v in AMMO_LABELS.items()}[self.ammo.get()],
            "excluded_traders": self._excluded(),
            "intel_center_3": self.intel.get(),
            "remember_scans": self.remember.get(),
            **numbers,
        }
