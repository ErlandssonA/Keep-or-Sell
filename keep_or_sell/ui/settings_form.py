"""The settings panel on the left of the window."""

import tkinter as tk
from tkinter import ttk

from ..advisor import MAX_LEVEL
from ..win32 import parse_hotkey
from .theme import CARD, LINE, TEXT

# Keep ammo choices, as stored in the settings -> as shown (see advisor.ammo)
AMMO_LABELS = {"best": "Best", "good": "Good", "most": "Most", "off": "Off"}
MODE_LABELS = {"regular": "PvP", "pve": "PvE", "pvp-season": "PvP Seasonal"}
FIELD_WIDTH = 13  # characters
HINT_WIDTH = "172p"  # points, which grow with Windows' display scaling


class SettingsForm(ttk.Frame):
    def __init__(self, parent, settings: dict, on_save):
        super().__init__(parent, padding="12p")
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

        self.unsaved = tk.StringVar()  # says so while there is something to save
        self.saved_state = self._state()
        for var in (*self._texts(), self.intel, self.remember):
            var.trace_add("write", lambda *_: self._show_unsaved())

        self.columnconfigure(0, weight=1)
        self._heading("Game", first=True)
        self._field("Mode", self._choice(self.mode, MODE_LABELS))
        self._field("Level", self._number(self.level, 1, MAX_LEVEL))
        self._field("Token", ttk.Entry(self, textvariable=self.token, show="*"))
        self._hint("From TarkovTracker: your level, quests and hideout")
        self._field("Hotkey", ttk.Entry(self, textvariable=self.hotkey))

        self._heading("Selling")
        gain = self._number(self.flea_gain, 0, 1_000_000, increment=1000)
        self._field("Flea gain", gain)
        self._hint("Flea only if it pays this many ₽ more")
        self.trader_button = ttk.Menubutton(self)
        self._field("Never sell to", self.trader_button)
        self._check("Intel Center 3", self.intel)

        self._heading("Keeping")
        self._field("Quests up to", self._number(self.quest_level, 1, MAX_LEVEL))
        self._hint("Keep items for quests up to this level")
        self._field("Ammo", self._choice(self.ammo, AMMO_LABELS))
        self._check("Remember earlier scans", self.remember)
        self._hint(
            "Experimental. Can be wrong: check your other copies before you sell.",
            shrink=10,  # a warning, so it stays longer than the other hints
        )

        self._add(
            ttk.Label(self, textvariable=self.unsaved, style="Warning.TLabel"),
            pady=("6p", "3p"),
        )
        self._add(
            ttk.Button(
                self, text="Save settings", command=on_save, style="Accent.TButton"
            )
        )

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

    # Every field asks for the same width, whatever it holds.

    def _choice(self, var: tk.Variable, labels: dict[str, str]) -> ttk.Combobox:
        return ttk.Combobox(
            self, textvariable=var, values=list(labels.values()), state="readonly"
        )

    def _number(self, var: tk.Variable, low: int, high: int, **more) -> ttk.Spinbox:
        return ttk.Spinbox(self, from_=low, to=high, textvariable=var, **more)

    def _add(self, widget: tk.Widget, shrink=0, **options):
        """Put widget on a new row, over the full width.

        On a screen too low for the panel, the rows with the highest shrink
        give up their height first, so every field and Save stay in view.
        """
        row = self.grid_size()[1]
        self.rowconfigure(row, weight=shrink)
        widget.grid(row=row, column=0, columnspan=2, sticky="ew", **options)

    def _heading(self, text: str, first=False):
        label = ttk.Label(self, text=text, style="Heading.TLabel")
        self._add(label, shrink=1, pady=(0 if first else "12p", "3p"))

    def _field(self, text: str, widget: tk.Widget):
        row = self.grid_size()[1]
        ttk.Label(self, text=text, style="Muted.TLabel").grid(
            row=row, column=0, sticky="w", padx=(0, "9p")
        )
        widget.configure(width=FIELD_WIDTH)
        widget.grid(row=row, column=1, sticky="ew", pady="2p")

    def _check(self, text: str, var: tk.BooleanVar):
        self._add(ttk.Checkbutton(self, text=text, variable=var), pady="3p")

    def _hint(self, text: str, shrink=100):
        """Explain the field above."""
        label = ttk.Label(self, text=text, style="Hint.TLabel", wraplength=HINT_WIDTH)
        self._add(label, shrink=shrink, pady=(0, "3p"))

    def _texts(self) -> tuple[tk.Variable, ...]:
        numbers = (self.level, self.flea_gain, self.quest_level)
        return (self.mode, self.token, self.hotkey, self.ammo, *numbers)

    def _state(self) -> list:
        """What the fields hold now, also while a number is half-typed."""
        # not get(): an IntVar raises on text that is no number
        texts = [str(self.getvar(str(var))).strip() for var in self._texts()]
        return [*texts, self.intel.get(), self.remember.get(), self._excluded()]

    def mark_saved(self):
        """The fields as they are now are the saved settings."""
        self.saved_state = self._state()
        self._show_unsaved()

    def _show_unsaved(self):
        changed = self._state() != self.saved_state
        self.unsaved.set("Unsaved changes" if changed else "")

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
        text = names[0] if len(names) == 1 else f"{len(names)} traders"
        self.trader_button.configure(text=text if names else "Nobody")
        self._show_unsaved()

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
