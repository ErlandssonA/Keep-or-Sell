"""The settings fields at the top of the window."""

import tkinter as tk
from tkinter import ttk

from ..advisor import MAX_LEVEL
from ..win32 import parse_hotkey

# Keep ammo choices, as stored in the settings -> as shown (see advisor.ammo)
AMMO_LABELS = {"best": "Best", "good": "Good", "most": "Most", "off": "Off"}
MODE_LABELS = {"regular": "PvP", "pve": "PvE"}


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

        def readonly_choice(var, values, width):
            return ttk.Combobox(
                self, textvariable=var, values=values, width=width, state="readonly"
            )

        def level_box(var):
            return ttk.Spinbox(self, from_=1, to=MAX_LEVEL, textvariable=var, width=4)

        self._field(
            0, 0, "Mode", readonly_choice(self.mode, list(MODE_LABELS.values()), 5)
        )
        self._field(
            0,
            2,
            "TarkovTracker token",
            ttk.Entry(self, textvariable=self.token, show="*", width=26),
        )
        self._field(0, 4, "Hotkey", ttk.Entry(self, textvariable=self.hotkey, width=10))
        self._field(0, 6, "Keep for quests up to level", level_box(self.quest_level))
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
        ttk.Checkbutton(
            self, text="Intelligence Center level 3", variable=self.intel
        ).grid(row=1, column=6, columnspan=2, sticky="w")
        ttk.Button(self, text="Save settings", command=on_save).grid(
            row=2, column=6, sticky="w", pady=3
        )

    def _field(self, row: int, col: int, text: str, widget: tk.Widget):
        ttk.Label(self, text=text, style="Muted.TLabel").grid(
            row=row, column=col, sticky="w", padx=(0, 4), pady=3
        )
        widget.grid(row=row, column=col + 1, sticky="w", padx=(0, 16), pady=3)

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
            "intel_center_3": self.intel.get(),
            **numbers,
        }
