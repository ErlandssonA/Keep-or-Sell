"""Colors and ttk styles: a dark theme that sits well next to the game."""

import tkinter as tk
from tkinter import ttk

from ..advisor import Action

BG = "#0b0b0c"
CARD = "#161617"
LINE = "#262628"
TEXT = "#ececec"
MUTED = "#8a8a8e"
ACCENT = "#3b5bd6"
ACCENT_HOVER = "#4a6ae0"
FONT = "Segoe UI"

ACTION_COLORS = {
    Action.KEEP: "#f2a516",
    Action.FLEA: "#3b82f6",
    Action.TRADER: "#22c55e",
    Action.NONE: MUTED,
    Action.MONEY: MUTED,
}


def apply(root: tk.Tk):
    """Style every ttk widget of the app. Extra styles: Muted.TLabel,
    Total.TLabel and Accent.TButton."""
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
        font=(FONT, 10),
    )
    st.configure("Muted.TLabel", foreground=MUTED)
    st.configure("Total.TLabel", font=(FONT, 11, "bold"))
    st.configure("TButton", background=CARD, padding=(10, 4))
    st.map("TButton", background=[("active", LINE)])
    st.configure("Accent.TButton", background=ACCENT)
    st.map("Accent.TButton", background=[("active", ACCENT_HOVER)])
    st.map(
        "TCombobox",
        fieldbackground=[("readonly", CARD)],
        foreground=[("readonly", TEXT)],
    )
    st.configure(
        "Treeview", background=CARD, fieldbackground=CARD, rowheight=24, borderwidth=0
    )
    st.configure("Treeview.Heading", background=BG, foreground=MUTED, relief="flat")
    st.map("Treeview", background=[("selected", LINE)], foreground=[("selected", TEXT)])
