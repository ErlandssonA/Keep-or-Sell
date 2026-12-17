"""Which ammo is worth keeping.

Rounds are judged within their own caliber: a 9x19 round can't compete
with rifle rounds on penetration, but the best 9x19 rounds are still the
ones to keep for 9x19 guns.
"""

from collections import defaultdict
from dataclasses import dataclass

# Keep ammo setting: keep a round whose penetration is at least this share
# of the best round of its caliber.
KEEP_SHARE = {"off": 0, "best": 0.8, "good": 0.65, "most": 0.5}
ALWAYS_KEEP_PEN = 50  # beats class 5 armor and up, in any caliber
MIN_PEN = 15  # flares, grenades and junk rounds never count


@dataclass(frozen=True)
class Round:
    pen: int  # penetration power
    best: int  # best penetration in its caliber
    rank: int  # 1 for the best penetration in its caliber
    count: int  # distinct penetration values in its caliber
    caliber: str  # e.g. "762x51"

    @property
    def rank_text(self) -> str:
        return f"#{self.rank}/{self.count}"


def ammo_table(items: dict) -> dict[str, Round]:
    """Every round by item id, ranked within its caliber."""
    by_caliber: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for item in items.values():
        props = item.get("properties") or {}
        types = item.get("types") or []
        if "ammo" not in types or "ammoBox" in types or not props.get("caliber"):
            continue
        try:
            pen = int(props.get("penetrationPower") or 0)
        except (TypeError, ValueError):
            continue
        by_caliber[props["caliber"]].append((item["id"], pen))
    table = {}
    for caliber, rounds in by_caliber.items():
        pens = sorted({pen for _, pen in rounds}, reverse=True)
        rank = {pen: i for i, pen in enumerate(pens, start=1)}
        name = caliber.removeprefix("Caliber")
        for item_id, pen in rounds:
            table[item_id] = Round(pen, pens[0], rank[pen], len(pens), name)
    return table


def round_of(table: dict[str, Round], item: dict) -> Round | None:
    """The round an ammo item is, or the round an ammo pack holds."""
    if "ammoBox" in (item.get("types") or []):
        # the JSON API gives the contents as a plain item id
        inner = (item.get("containsItems") or [{}])[0].get("item")
        return table.get(inner)
    return table.get(item.get("id"))


def worth_keeping(r: Round, keep_share: float) -> bool:
    if not keep_share or r.pen < MIN_PEN:
        return False
    return r.pen >= ALWAYS_KEEP_PEN or r.pen >= keep_share * r.best
