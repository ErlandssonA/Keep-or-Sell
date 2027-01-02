"""Colors and ttk styles: a dark theme that sits well next to the game."""

import tkinter as tk
from tkinter import font, ttk

from ..advisor import Action

BG = "#0b0b0c"
CARD = "#161617"
LINE = "#262628"
TEXT = "#ececec"
MUTED = "#8a8a8e"
ACCENT = "#3b5bd6"
ACCENT_HOVER = "#4a6ae0"
LINK = "#8fa6ff"  # the accent, light enough for text
FONT = "Segoe UI"

WARNING = "#f2a516"
FIR = "#ef4444"  # keep, for a need that asks for found in raid

ACTION_COLORS = {
    Action.KEEP: "#f2a516",
    Action.FLEA: "#3b82f6",
    Action.TRADER: "#22c55e",
    Action.NONE: MUTED,
    Action.MONEY: MUTED,
}


def apply(root: tk.Tk):
    """Style every widget of the app. Extra styles: Muted.TLabel, Hint.TLabel,
    Heading.TLabel, Warning.TLabel, Total.TLabel, Link.TLabel, Accent.TButton
    and Outline.TButton."""
    st = ttk.Style(root)
    st.theme_use("clam")  # the one built-in theme that honors these colors
    root.configure(bg=BG)
    st.configure(
        ".",
        background=BG,
        foreground=TEXT,
        fieldbackground=CARD,
        bordercolor=LINE,
        lightcolor=LINE,
        darkcolor=LINE,
        troughcolor=BG,
        insertcolor=TEXT,
        arrowcolor=TEXT,
        selectbackground=LINE,
        selectforeground=TEXT,
        font=(FONT, 10),
    )
    # clam's state colors are light gray; every widget inherits these instead
    st.map(
        ".",
        background=[("disabled", BG), ("active", LINE)],
        selectbackground=[("!focus", LINE)],
        foreground=[("disabled", MUTED)],
    )
    st.configure("Muted.TLabel", foreground=MUTED)
    st.configure("Hint.TLabel", foreground=MUTED, font=(FONT, 9))
    st.configure("Heading.TLabel", font=(f"{FONT} Semibold", 10))
    st.configure("Warning.TLabel", foreground=WARNING)
    st.configure("Link.TLabel", foreground=MUTED, font=(FONT, 9))
    st.configure("Total.TLabel", font=(FONT, 11, "bold"))

    st.configure("TButton", background=CARD, padding=("7p", "3p"))
    pressed = [("pressed", LINE)]
    st.map(
        "TButton", background=[("active", LINE)], lightcolor=pressed, darkcolor=pressed
    )
    st.configure("Accent.TButton", background=ACCENT)
    st.map("Accent.TButton", background=[("active", ACCENT_HOVER)])
    st.configure(
        "Outline.TButton",
        foreground=LINK,
        bordercolor=ACCENT,
        lightcolor=CARD,
        darkcolor=CARD,
    )

    focus = [("focus", ACCENT)]
    for field in ("TEntry", "TCombobox", "TSpinbox"):
        st.configure(field, padding=("3p", 1))
    st.map("TEntry", bordercolor=focus, lightcolor=focus)
    st.configure("TCombobox", background=CARD)  # the arrow button
    st.map(
        "TCombobox",
        background=[("active", LINE), ("pressed", LINE)],
        fieldbackground=[("readonly", CARD)],
        foreground=[("readonly", TEXT)],
        bordercolor=focus,
    )
    st.configure("TCheckbutton", indicatorbackground=CARD, indicatorforeground=TEXT)
    st.map(
        "TCheckbutton",
        background=[],
        indicatorbackground=[("selected", ACCENT), ("active", LINE)],
    )
    st.configure("TMenubutton", background=CARD, padding=("3p", 0))
    st.configure("TSpinbox", background=CARD)
    st.map("TSpinbox", background=[("active", LINE)], bordercolor=focus)
    st.configure("Vertical.TScrollbar", background=CARD, arrowcolor=MUTED)

    line = font.Font(root, (FONT, 10)).metrics("linespace")
    st.configure(
        "Treeview",
        background=CARD,
        fieldbackground=CARD,
        rowheight=line + root.winfo_pixels("5p"),
        borderwidth=0,
    )
    st.configure("Treeview.Heading", background=BG, foreground=MUTED, relief="flat")
    st.map(
        "Treeview.Heading", background=[("active", LINE)], foreground=[("active", TEXT)]
    )
    st.map("Treeview", background=[("selected", LINE)], foreground=[("selected", TEXT)])

    # Widget options rather than style options, so they go through the
    # option database. A combobox's dropdown is a classic Tk listbox.
    root.option_add("*TButton.cursor", "hand2")
    root.option_add("*TCombobox.cursor", "hand2")
    for option, value in (
        ("background", CARD),
        ("foreground", TEXT),
        ("selectBackground", LINE),
        ("selectForeground", TEXT),
        ("font", f"{{{FONT}}} 10"),
        ("borderWidth", 0),
    ):
        root.option_add(f"*TCombobox*Listbox.{option}", value)


def wrap(label: ttk.Label):
    """Break the label's text at its own width, which must follow the window."""
    label.bind("<Configure>", lambda e: label.configure(wraplength=e.width))
