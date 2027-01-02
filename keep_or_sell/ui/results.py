"""The results table, and the totals line above it."""

import tkinter as tk
from tkinter import ttk

from ..advisor import Action, Advice, need_summary, rub
from .theme import ACTION_COLORS, wrap

# (column, heading, least width in points); the item name is the tree column "#0"
COLUMNS = [
    ("qty", "Qty", 32),
    ("action", "Do", 42),
    ("fir", "Needs FIR", 60),
    ("where", "Sell to", 66),
    ("each", "₽ each", 60),
    ("total", "₽ total", 62),
    ("slot", "₽ / slot", 60),
    ("needs", "Needed for", 150),
]
NUMERIC = {"qty", "each", "total", "slot"}
ACTION_ORDER = [Action.KEEP, Action.FLEA, Action.TRADER, Action.NONE, Action.MONEY]


class Results:
    """One row per item, action, reason and FIR need. Qty counts every unit in a stack.

    Clicking a heading sorts by that column, clicking it again reverses.
    """

    def __init__(self, root: tk.Misc):
        self.sorted_by = ""  # a column, or empty for the default order
        self.reverse = False
        self.rows: list[str] = []  # the table's rows in the default order
        self.totals = tk.StringVar()
        totals = ttk.Label(root, textvariable=self.totals, style="Total.TLabel")
        wrap(totals)
        totals.pack(fill="x", pady="6p")
        frame = ttk.Frame(root)
        frame.pack(fill="both", expand=True)
        self.table = ttk.Treeview(
            frame, columns=[c for c, _, _ in COLUMNS], show="tree headings"
        )
        self.table.heading("#0", anchor="w")
        self.table.column("#0", width=root.winfo_pixels("112p"))
        for col, _, width in COLUMNS:
            anchor = "e" if col in NUMERIC else "w"
            self.table.heading(col, anchor=anchor)
            self.table.column(
                col,
                width=root.winfo_pixels(f"{width}p"),
                anchor=anchor,
                stretch=col == "needs",
            )
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")  # first: it keeps its place
        self.table.pack(side="left", fill="both", expand=True)
        for action, color in ACTION_COLORS.items():
            self.table.tag_configure(action, foreground=color)
        self._name_headings()

    def show(self, advice: list[Advice]):
        self._fill_table(advice)
        self._sort()
        self._sum_up(advice)

    def _name_headings(self):
        for col, text in [("#0", "Item"), *((c, h) for c, h, _ in COLUMNS)]:
            if col == self.sorted_by:
                text += " ▼" if self.reverse else " ▲"
            self.table.heading(col, text=text, command=lambda c=col: self._sort_by(c))

    def _sort_by(self, col: str):
        self.reverse = col == self.sorted_by and not self.reverse
        self.sorted_by = col
        self._name_headings()
        self._sort()

    def _sort(self):
        """Put the rows in the order of the clicked heading, if any."""
        t, col = self.table, self.sorted_by
        if not col:
            return

        def key(row: str):
            if col == "#0":
                return t.item(row, "text").casefold()
            text = str(t.set(row, col))
            return int(text.replace(" ", "")) if col in NUMERIC else text.casefold()

        for i, row in enumerate(sorted(self.rows, key=key, reverse=self.reverse)):
            t.move(row, "", i)

    def _fill_table(self, advice: list[Advice]):
        """Keeps first, then sales, each by name."""
        t = self.table
        t.delete(*t.get_children())
        groups: dict[tuple, list[Advice]] = {}
        for a in advice:
            key = (a.item_id, a.action, a.requires_fir, a.where, a.elsewhere)
            groups.setdefault(key, []).append(a)
        rank = {action: i for i, action in enumerate(ACTION_ORDER)}
        for group in sorted(
            groups.values(),
            key=lambda g: (rank[g[0].action], g[0].name.casefold(), g[0].item_id),
        ):
            a, qty = group[0], sum(a.count for a in group)
            spare = sum(a.spare for a in group)
            selling = a.action in (Action.FLEA, Action.TRADER)
            why_kept = a.where if a.action == Action.KEEP else ""
            needed_for = need_summary(a.needs) or why_kept
            if a.elsewhere:
                needed_for = f"{a.elsewhere} seen elsewhere, for {needed_for}"
            if spare:
                needed_for += f" ({spare} to spare)"
            t.insert(
                "",
                "end",
                text=a.name,
                values=(
                    qty,
                    a.action.title(),
                    "Yes" if a.requires_fir else "No",
                    a.where if selling else "",
                    rub(a.price // a.count),
                    rub(a.price // a.count * qty),
                    rub(a.per_slot * qty // a.count // len(group)),
                    needed_for,
                ),
                tags=(a.action,),
            )
        self.rows = list(t.get_children())

    def _sum_up(self, advice: list[Advice]):
        """E.g. "Sell 61 for 350 625 ₽   (Mechanic 145 498, Flea 101 663)   Keep 31".

        A stack counts as one item, with its full value.
        """
        by_buyer: dict[str, list[int]] = {}  # buyer -> [items, roubles]
        for a in advice:
            if a.action in (Action.FLEA, Action.TRADER):
                total = by_buyer.setdefault(a.where, [0, 0])
                total[0] += 1
                total[1] += a.price
        buyers = [
            f"{buyer} {rub(value)}"
            for buyer, (_, value) in sorted(by_buyer.items(), key=lambda kv: -kv[1][1])
        ]
        n_sell = sum(n for n, _ in by_buyer.values())
        value = sum(v for _, v in by_buyer.values())
        n_keep = sum(a.action == Action.KEEP for a in advice)
        self.totals.set(
            f"Sell {n_sell} for {rub(value)} ₽"
            + (f"   ({', '.join(buyers)})" if buyers else "")
            + f"      Keep {n_keep}"
        )
