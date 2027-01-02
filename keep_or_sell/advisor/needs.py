"""What open quests and hideout upgrades still need, item by item.

Starts from everything tarkov.dev lists and subtracts the player's progress
from TarkovTracker, when there is a token: finished quests, handed-in
objective counts and built hideout levels.
"""

import math
from collections import defaultdict
from dataclasses import dataclass, field

MONEY = {
    "5449016a4bdc2d6f028b456f",  # roubles
    "5696686a4bdc2da3298b456a",  # dollars
    "569668774bdc2da2298b4568",  # euros
}
MAX_LEVEL = 79  # the level cap: a quest cutoff here keeps every quest
# "Hand over any N of these" objectives accept many items, so no single one
# of them is worth holding on to.
MAX_OPTIONS = 5
FEE_BONUS = "RagfairCommission"  # the game's name for a lower flea fee
ITEM_OBJECTIVES = ("giveItem", "plantItem", "findItem")


@dataclass
class Need:
    source: str  # quest name, or hideout station and level
    count: int  # still to hand in
    fir: bool  # must be found in raid
    kind: str  # "quest" or "hideout"


@dataclass
class _Progress:
    """The parts of a TarkovTracker progress document that matter here."""

    done_tasks: set[str] = field(default_factory=set)
    done_objectives: set[str] = field(default_factory=set)
    objective_counts: dict[str, int] = field(default_factory=dict)
    built_levels: set[str] = field(default_factory=set)
    part_counts: dict[str, float] = field(default_factory=dict)  # inf: complete
    faction: str | None = None

    @classmethod
    def parse(cls, progress: dict | None) -> "_Progress":
        p = cls()
        if not progress:
            return p
        for t in progress.get("tasksProgress") or []:
            # failed and invalid tasks can't be finished anymore either
            if t.get("complete") or t.get("failed") or t.get("invalid"):
                p.done_tasks.add(t["id"])
        for o in progress.get("taskObjectivesProgress") or []:
            if o.get("complete"):
                p.done_objectives.add(o["id"])
            p.objective_counts[o["id"]] = o.get("count") or 0
        for m in progress.get("hideoutModulesProgress") or []:
            if m.get("complete"):
                p.built_levels.add(m["id"])
        for part in progress.get("hideoutPartsProgress") or []:
            done = math.inf if part.get("complete") else part.get("count") or 0
            p.part_counts[part["id"]] = done
        p.faction = progress.get("pmcFaction")
        return p


def has_fee_cut(stations: dict, progress: dict) -> bool:
    """Whether the player built the hideout level that lowers the flea fee.

    That is Intelligence Center 3, found by its bonus: no name or id to keep.
    """
    built = _Progress.parse(progress).built_levels
    return any(
        level["id"] in built
        and any(b.get("type") == FEE_BONUS for b in level.get("bonuses") or [])
        for station in stations.values()
        for level in station["levels"]
    )


def unlock_levels(tasks: dict) -> dict[str, int]:
    """The player level each task unlocks at, counting its prerequisites."""
    out = {tid: task.get("minPlayerLevel") or 0 for tid, task in tasks.items()}
    # Raise every task to its prerequisites' levels until nothing changes.
    # Iterating to a fixed point needs no recursion, and a cycle in the data
    # simply ends with every task in it at the cycle's highest level.
    changed = True
    while changed:
        changed = False
        for tid, task in tasks.items():
            required = max(
                (
                    out[req["task"]]
                    for req in task.get("taskRequirements") or []
                    if req.get("task") in out
                ),
                default=0,
            )
            if required > out[tid]:
                out[tid] = required
                changed = True
    return out


def collect_needs(
    game, progress: dict | None, max_level: int = MAX_LEVEL
) -> dict[str, list[Need]]:
    """Open needs per item id.

    Quests that unlock above max_level are left out, so the player can sell
    items that only endgame quests ask for.
    """
    p = _Progress.parse(progress)
    needs: dict[str, list[Need]] = defaultdict(list)
    _add_quest_needs(needs, game.tasks, p, max_level)
    _add_hideout_needs(needs, game.stations, p)
    return dict(needs)


def _add_quest_needs(needs, tasks: dict, p: _Progress, max_level: int):
    unlock = unlock_levels(tasks) if max_level < MAX_LEVEL else {}
    for task in tasks.values():
        if task["id"] in p.done_tasks or unlock.get(task["id"], 0) > max_level:
            continue
        if p.faction and task.get("factionName", "Any") not in ("Any", p.faction):
            continue
        objectives = [o for o in task["objectives"] if o.get("items")]
        handed_in = {
            i for o in objectives if o["type"] == "giveItem" for i in o["items"]
        }
        for o in objectives:
            if o["type"] not in ITEM_OBJECTIVES:
                continue
            if o["id"] in p.done_objectives or len(o["items"]) > MAX_OPTIONS:
                continue
            ids = o["items"]
            if o["type"] == "findItem":
                # "find" comes paired with "hand over" for the same items;
                # those copies are counted once, by the hand-over
                ids = [i for i in ids if i not in handed_in]
            left = (o.get("count") or 1) - p.objective_counts.get(o["id"], 0)
            if left <= 0:
                continue
            for i in ids:
                needs[i].append(
                    Need(task["name"], left, bool(o.get("foundInRaid")), "quest")
                )


def _add_hideout_needs(needs, stations: dict, p: _Progress):
    for station in stations.values():
        for level in station["levels"]:
            if level["id"] in p.built_levels:
                continue
            for req in level.get("itemRequirements") or []:
                if req["item"] in MONEY:
                    continue
                left = req["count"] - p.part_counts.get(req["id"], 0)
                if left <= 0:
                    continue
                fir = bool((req.get("attributes") or {}).get("foundInRaid"))
                source = f"{station['name']} {level['level']}"
                needs[req["item"]].append(Need(source, left, fir, "hideout"))
