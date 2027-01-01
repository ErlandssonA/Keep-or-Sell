"""Short texts for the overlay and the results table."""

from .advice import Action, Advice
from .needs import Need


def short_rub(v: int) -> str:
    """Compact roubles: 950, 9950, 12k, 1.2M."""
    if v >= 1e6:
        return f"{v / 1e6:.1f}M"
    return f"{v / 1e3:.0f}k" if v >= 1e4 else str(v)


def rub(v: int) -> str:
    """Full roubles grouped by spaces, as the game writes them: 1 234 567."""
    return f"{v:,}".replace(",", " ")


def need_summary(needs: list[Need]) -> str:
    """One line per source, e.g. "2x Grenadier; 1x Medstation 2 (FIR)".

    Needs from the same source and FIR requirement are added up; quests
    come first.
    """
    merged: dict[tuple[str, bool], int] = {}
    for n in sorted(needs, key=lambda n: n.kind):
        merged[(n.source, n.fir)] = merged.get((n.source, n.fir), 0) + n.count
    return "; ".join(
        f"{count}x {source}{' (FIR)' if fir else ''}"
        for (source, fir), count in merged.items()
    )


def label(a: Advice) -> tuple[str, ...]:
    """Short lines to print on the item in the overlay, the last one optional."""
    if a.flea_level:
        return "KEEP Flea", f"Lvl {a.flea_level} {short_rub(a.price)} ₽"
    if a.action == Action.KEEP and not a.needs:
        return "KEEP Ammo", f"Pen {a.pen} {a.ammo_rank}"
    if a.action == Action.KEEP:
        # the need this copy fills, not one with another FIR requirement
        first = next((n for n in a.needs if n.fir == a.requires_fir), a.needs[0])
        kind = "Hideout" if first.kind == "hideout" else "Quest"
        return f"KEEP {kind}", first.source
    if a.action in (Action.FLEA, Action.TRADER):
        lines = f"{short_rub(a.price)} ₽", a.where
        return (*lines, f"{a.elsewhere} elsewhere") if a.elsewhere else lines
    if a.action == Action.MONEY:
        return "Money", ""
    return "No buyer", ""
