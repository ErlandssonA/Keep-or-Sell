"""Items, prices, traders, quests and hideout from tarkov.dev.

Uses the same static JSON API as RatScanner. Every file is cached on disk
and refetched once it is older than its time to live; when tarkov.dev can't
be reached, the last copy is used, however old.

tarkov.dev still lists quests that were removed from the game. Those are
left out with the help of our own list, made from the wiki. It is optional:
without it every quest counts.
"""

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from .net import HEADERS, get_json, get_json_within
from .storage import data_dir

API = "https://json.tarkov.dev"
PRICES_TTL = 15 * 60  # flea prices move all day
TASKS_TTL = 6 * 3600
TRADERS_TTL = 24 * 3600

# Made every day by .github/workflows/removed-quests.yml.
QUESTS = "https://raw.githubusercontent.com/ErlandssonA/Keep-or-Sell/data/removed-quests.json"
QUESTS_TIMEOUT = 10  # seconds; loading must not wait long for an optional list
# About 6.5% of tarkov.dev's quests are removed ones (January 2027). A list
# that removes far more is broken, and would make players sell what they need.
MAX_REMOVED_SHARE = 0.15
NO_QUEST_LIST = (
    "The list of removed quests is not available, so quests that are no longer"
    " in the game may still show as needed. The app tries again with the next"
    " price refresh."
)

log = logging.getLogger(__name__)


def _cached(name: str, url: str, ttl: float, get=None, check=None) -> dict:
    """url's JSON, from the disk cache while fresh, else downloaded.

    get replaces get_json. check raises ValueError for data that can't be
    used: a bad download is then never saved, and a bad copy never returned.
    """
    f = data_dir() / f"{name}.json"

    def read():
        try:
            data = json.loads(f.read_text("utf-8"))
            if check:
                check(data)
            return data
        except (OSError, ValueError):
            return None  # missing, cut short by a crash, or not usable

    if f.exists() and time.time() - f.stat().st_mtime < ttl:
        cached = read()
        if cached is not None:
            return cached
    try:
        data = (get or get_json)(url)
        if check:
            check(data)
    except (requests.RequestException, ValueError) as e:
        cached = read()
        if cached is None:
            raise
        log.warning("Using the last copy of %s: %s", name, e)
        return cached
    tmp = f.with_suffix(".part")  # write, then rename: never a half file
    tmp.write_text(json.dumps(data), "utf-8")
    tmp.replace(f)
    return data


def _endpoint(mode: str, name: str, ttl: float) -> tuple[dict, dict]:
    """(data, English translations) of one endpoint for PvP or PvE."""
    data = _cached(f"{mode}_{name}", f"{API}/{mode}/{name}", ttl)["data"]
    english = _cached(f"{mode}_{name}_en", f"{API}/{mode}/{name}_en", ttl)["data"]
    return data, english


def _removed_ids(data, tasks: dict) -> set[str]:
    """Ids of the quests in tasks that are no longer in the game.

    Raises ValueError unless data is a complete and believable list.
    """
    if not isinstance(data, dict) or data.get("schemaVersion") != 1:
        raise ValueError("not a version 1 list of removed quests")
    quests = data.get("removed")
    if not isinstance(quests, list) or not all(
        isinstance(q, dict) and isinstance(q.get("id"), str) for q in quests
    ):
        raise ValueError("the list of removed quests has an unknown format")
    if not quests:
        raise ValueError("the list of removed quests is empty")
    flagged = {q["id"] for q in quests}
    removed = flagged & tasks.keys()
    if len(removed) > len(tasks) * MAX_REMOVED_SHARE:
        raise ValueError(f"the list removes {len(removed)} of {len(tasks)}")
    return removed


def _find_removed(tasks: dict) -> set[str] | None:
    """_removed_ids from the online list, or None if there is no usable one."""
    try:
        data = _cached(
            "removed_quests",
            QUESTS,
            TASKS_TTL,
            get=lambda url: get_json_within(url, QUESTS_TIMEOUT),
            check=lambda data: _removed_ids(data, tasks),
        )
        return _removed_ids(data, tasks)
    except Exception:  # optional: whatever is wrong, loading must go on
        log.exception("No list of removed quests, using all quests")
        return None


class GameData:
    """Everything the advice needs, with English names filled in.

    mode is "regular" (PvP) or "pve"; the two have separate prices and
    progression. force skips the price cache. warning is a message for the
    user about missing data, or empty.
    """

    def __init__(self, mode: str = "regular", force: bool = False):
        items, en = _endpoint(mode, "items", 0 if force else PRICES_TTL)
        self.flea: dict = items["fleaMarket"]  # fee rates and unlock level
        self.items: dict[str, dict] = items["items"]
        for i in self.items.values():
            i["name"] = en.get(f"{i['id']} Name", i["name"])
            i["shortName"] = en.get(f"{i['id']} ShortName", i["shortName"])

        traders, en = _endpoint(mode, "traders", TRADERS_TTL)
        self.traders: dict[str, str] = {
            tid: en.get(t["name"], t["normalizedName"]) for tid, t in traders.items()
        }

        tasks, en = _endpoint(mode, "tasks", TASKS_TTL)
        removed = _find_removed(tasks["tasks"])
        self.warning = NO_QUEST_LIST if removed is None else ""
        self.tasks: dict[str, dict] = {
            tid: t for tid, t in tasks["tasks"].items() if tid not in (removed or ())
        }
        for t in self.tasks.values():
            t["name"] = en.get(t["name"], t["name"])

        stations, en = _endpoint(mode, "hideout", TASKS_TTL)
        self.stations: dict[str, dict] = stations
        for s in self.stations.values():
            s["name"] = en.get(s["name"], s["name"])


def download_icons(items: dict, on_progress=None) -> Path:
    """Download missing item icons and return their folder.

    These are tarkov.dev's base images: transparent and sized to the item's
    grid footprint. A failed download is simply retried on the next start.
    on_progress(done, total) is called every 50 icons.
    """
    folder = data_dir() / "icons"
    folder.mkdir(exist_ok=True)
    todo = [
        i
        for i in items.values()
        if i.get("baseImageLink") and not (folder / f"{i['id']}.webp").exists()
    ]
    session = requests.Session()
    session.headers.update(HEADERS)

    def fetch(item):
        try:
            r = session.get(item["baseImageLink"], timeout=30)
        except requests.RequestException:
            return
        if r.ok:
            tmp = folder / f"{item['id']}.part"
            tmp.write_bytes(r.content)
            tmp.replace(folder / f"{item['id']}.webp")

    with ThreadPoolExecutor(16) as pool:
        for done, _ in enumerate(pool.map(fetch, todo), start=1):
            if on_progress and done % 50 == 0:
                on_progress(done, len(todo))
    return folder
