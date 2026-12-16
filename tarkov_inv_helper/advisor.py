"""Decide per item: keep (quest/hideout), sell to a trader, or sell on flea."""

import math
from collections import defaultdict
from dataclasses import dataclass, field

MONEY = {
    "5449016a4bdc2d6f028b456f",  # RUB
    "5696686a4bdc2da3298b456a",  # USD
    "569668774bdc2da2298b4568",  # EUR
}
# "Hand over any N of these" objectives list many items; they never block a sale
MAX_OPTIONS = 5
# Ammo at or above this penetration is kept: it beats class 4 armor and up
# (rule of thumb: about 10 penetration per armor class, as on eft-ammo.com)
AMMO_KEEP_PEN = 40


@dataclass
class Need:
    source: str  # task or hideout level name
    count: int
    fir: bool
    kind: str  # "quest" or "hideout"


@dataclass
class Advice:
    item_id: str
    name: str
    short: str
    action: str  # KEEP, FLEA, TRADER, NONE, MONEY
    where: str = ""  # trader name, "Flea" or need summary
    price: int = 0  # best net value for one item, RUB
    per_slot: int = 0
    trader: str = ""
    trader_price: int = 0
    flea_net: int = 0
    needs: list[Need] = field(default_factory=list)
    fir: bool | None = None
    pen: int = 0  # ammo penetration, 0 if not ammo


def flea_fee(price: int, base: int, ti: float, tr: float, intel3: bool = False) -> int:
    """Flea listing fee, same formula as tarkov.dev."""
    if price <= 0 or base <= 0:
        return 0
    p0, pr = math.log10(base / price), math.log10(price / base)
    if price < base:
        p0 = p0**1.08
    else:
        pr = pr**1.08
    fee = base * ti * 4**p0 + price * tr * 4**pr
    return round(fee * (0.7 if intel3 else 1))


def collect_needs(game, progress: dict | None) -> dict[str, list[Need]]:
    """Open quest and hideout item needs, minus TarkovTracker progress."""
    done_tasks, obj_done, obj_count = set(), set(), {}
    built, part_count = set(), {}
    faction = None
    if progress:
        for t in progress.get("tasksProgress") or []:
            if t.get("complete") or t.get("failed") or t.get("invalid"):
                done_tasks.add(t["id"])
        for o in progress.get("taskObjectivesProgress") or []:
            if o.get("complete"):
                obj_done.add(o["id"])
            obj_count[o["id"]] = o.get("count") or 0
        for m in progress.get("hideoutModulesProgress") or []:
            if m.get("complete"):
                built.add(m["id"])
        for p in progress.get("hideoutPartsProgress") or []:
            part_count[p["id"]] = (
                math.inf if p.get("complete") else (p.get("count") or 0)
            )
        faction = progress.get("pmcFaction")

    needs: dict[str, list[Need]] = defaultdict(list)
    for task in game.tasks.values():
        if task["id"] in done_tasks:
            continue
        side = task.get("factionName", "Any")
        if faction and side not in ("Any", faction):
            continue
        objs = [o for o in task["objectives"] if o.get("items")]
        give = {i for o in objs if o["type"] == "giveItem" for i in o["items"]}
        for o in objs:
            if o["type"] not in ("giveItem", "plantItem", "findItem"):
                continue
            if o["id"] in obj_done or len(o["items"]) > MAX_OPTIONS:
                continue
            ids = o["items"]
            if o["type"] == "findItem":
                # paired with a giveItem for the same items; count those once
                ids = [i for i in ids if i not in give]
            left = (o.get("count") or 1) - obj_count.get(o["id"], 0)
            if left <= 0:
                continue
            for i in ids:
                needs[i].append(
                    Need(task["name"], left, bool(o.get("foundInRaid")), "quest")
                )

    for st in game.stations.values():
        for lvl in st["levels"]:
            if lvl["id"] in built:
                continue
            for req in lvl.get("itemRequirements") or []:
                if req["item"] in MONEY:
                    continue
                left = req["count"] - part_count.get(req["id"], 0)
                if left <= 0:
                    continue
                fir = bool((req.get("attributes") or {}).get("foundInRaid"))
                src = f"{st['name']} {lvl['level']}"
                needs[req["item"]].append(Need(src, left, fir, "hideout"))
    return dict(needs)


def _k(v: int) -> str:
    return f"{v / 1e6:.1f}M" if v >= 1e6 else f"{v / 1e3:.0f}k" if v >= 1e4 else str(v)


def need_summary(needs: list[Need]) -> str:
    merged: dict[tuple, int] = {}
    for n in sorted(needs, key=lambda n: n.kind):
        merged[(n.source, n.fir)] = merged.get((n.source, n.fir), 0) + n.count
    return "; ".join(
        f"{c}x {src}{' (FIR)' if fir else ''}" for (src, fir), c in merged.items()
    )


class Advisor:
    def __init__(
        self, game, progress: dict | None = None, settings: dict | None = None
    ):
        s = settings or {}
        self.game = game
        self.needs = collect_needs(game, progress)
        level = (progress or {}).get("playerLevel") or s.get("player_level", 15)
        self.level = int(level)
        self.flea_min_gain = int(s.get("flea_min_gain", 5000))
        self.ammo_keep_pen = max(0, int(s.get("ammo_keep_pen", AMMO_KEEP_PEN)))
        flea = game.flea
        self.flea_ok = flea.get("enabled", True) and self.level >= flea.get(
            "minPlayerLevel", 15
        )
        self.ti = flea.get("sellOfferFeeRate", 0.05)
        self.tr = flea.get("sellRequirementFeeRate", 0.05)
        self.intel3 = bool(s.get("intel_center_3", False))
        excluded = set(s.get("excluded_traders", []))
        self.traders = {k: v for k, v in game.traders.items() if v not in excluded}

    def price(self, item: dict) -> tuple[str, int, int]:
        """(best trader name, its price, flea net after fee) for one item."""
        best_t, best_p = "", 0
        for s in item.get("sellToTrader") or []:
            name = self.traders.get(s["trader"])
            if name and s["priceRUB"] > best_p:
                best_t, best_p = name, s["priceRUB"]
        flea_net = 0
        listing = item.get("lastLowPrice") or item.get("avg24hPrice") or 0
        if (
            self.flea_ok
            and listing
            and "noFlea" not in item["types"]
            and self.level >= (item.get("minLevelForFlea") or 0)
        ):
            fee = flea_fee(
                listing, item.get("basePrice") or 0, self.ti, self.tr, self.intel3
            )
            flea_net = listing - fee
        return best_t, best_p, flea_net

    def pen(self, item: dict) -> int:
        """Penetration of a round, or of the rounds in an ammo pack."""
        if "ammoBox" in (item.get("types") or []):
            inner = (item.get("containsItems") or [{}])[0].get("item") or {}
            item = self.game.items.get(inner.get("id"), {})
        try:
            return int((item.get("properties") or {}).get("penetrationPower") or 0)
        except (TypeError, ValueError):
            return 0

    def advise(self, items: list[tuple[str, bool | None]]) -> list[Advice]:
        """Advice per scanned (item id, found in raid) in scan order.

        Each copy uses up one unit of an open need, so the 3rd copy of an
        item that a quest needs twice is free to sell. A copy that is surely
        not found in raid can only fill needs that do not ask for FIR.
        """
        left_fir: dict[str, int] = defaultdict(int)
        left_any: dict[str, int] = defaultdict(int)
        for i, ns in self.needs.items():
            for n in ns:
                (left_fir if n.fir else left_any)[i] += n.count
        out = []
        for iid, fir in items:
            item = self.game.items[iid]
            size = (item.get("width") or 1) * (item.get("height") or 1)
            trader, tp, fn = self.price(item)
            best = max(tp, fn)
            a = Advice(
                iid,
                item["name"],
                item["shortName"],
                "NONE",
                price=best,
                per_slot=best // size,
                trader=trader,
                trader_price=tp,
                flea_net=fn,
                needs=self.needs.get(iid, []),
                fir=fir,
                pen=self.pen(item) if "ammo" in (item.get("types") or []) else 0,
            )
            if iid in MONEY:
                a.action = "MONEY"
            elif fir is not False and left_fir[iid] > 0:
                left_fir[iid] -= 1
                a.action, a.where = "KEEP", need_summary(a.needs)
            elif left_any[iid] > 0:
                left_any[iid] -= 1
                a.action, a.where = "KEEP", need_summary(a.needs)
            elif self.ammo_keep_pen and a.pen >= self.ammo_keep_pen:
                cls = min(a.pen // 10, 6)
                a.action, a.where = "KEEP", f"Good ammo: pen {a.pen}, beats class {cls}"
            elif fn > 0 and fn - tp >= max(self.flea_min_gain, tp * 0.1):
                a.action, a.where, a.price = "FLEA", "Flea", fn
            elif tp > 0:
                a.action, a.where, a.price = "TRADER", trader, tp
            elif fn > 0:
                a.action, a.where, a.price = "FLEA", "Flea", fn
            out.append(a)
        return out


def label(a: Advice) -> tuple[str, str]:
    """Two short overlay lines for an advice."""
    if a.action == "KEEP" and not a.needs:
        return "KEEP Ammo", f"Pen {a.pen}"
    if a.action == "KEEP":
        first = a.needs[0] if a.needs else None
        kind = "Hideout" if first and first.kind == "hideout" else "Quest"
        return f"KEEP {kind}", (first.source if first else "")
    if a.action in ("FLEA", "TRADER"):
        return f"{_k(a.price)} ₽", a.where
    if a.action == "MONEY":
        return "Money", ""
    return "No buyer", ""
