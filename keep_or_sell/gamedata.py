"""Items, prices, traders, quests and hideout from tarkov.dev.

Uses the same static JSON API as RatScanner. Every file is cached on disk
and refetched once it is older than its time to live; when tarkov.dev can't
be reached, the last copy is used, however old.
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from .net import HEADERS, get_json
from .storage import data_dir

API = "https://json.tarkov.dev"
PRICES_TTL = 15 * 60  # flea prices move all day
TASKS_TTL = 6 * 3600
TRADERS_TTL = 24 * 3600


def _cached(name: str, url: str, ttl: float) -> dict:
    """url's JSON, from the disk cache while fresh, else downloaded."""
    f = data_dir() / f"{name}.json"

    def read():
        try:
            return json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            return None  # missing, or cut short by a crash

    if f.exists() and time.time() - f.stat().st_mtime < ttl:
        cached = read()
        if cached is not None:
            return cached
    try:
        data = get_json(url)
    except (requests.RequestException, ValueError):
        cached = read()
        if cached is None:
            raise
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


class GameData:
    """Everything the advice needs, with English names filled in.

    mode is "regular" (PvP) or "pve"; the two have separate prices and
    progression. force skips the price cache.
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
        self.tasks: dict[str, dict] = tasks["tasks"]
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
