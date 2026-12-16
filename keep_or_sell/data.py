"""Game data from tarkov.dev (same JSON API RatScanner uses) and TarkovTracker."""

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

API = "https://json.tarkov.dev"
TRACKER_API = "https://api.tarkovtracker.org"
UA = {"User-Agent": "Keep-or-Sell/0.2"}
PRICE_TTL = 15 * 60


def data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        d, old = base / "KeepOrSell", base / "TarkovInvHelper"
    else:
        base = Path.home() / ".cache"
        d, old = base / "keep-or-sell", base / "tarkov-inv-helper"
    if not d.exists() and old.exists():
        try:  # keep settings, token and learned icons from before the rename
            old.rename(d)
        except OSError:
            pass
    d.mkdir(parents=True, exist_ok=True)
    return d


def _get_json(url: str, token: str | None = None) -> dict:
    headers = dict(UA)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = requests.get(url, headers=headers, timeout=60)
    r.raise_for_status()
    return r.json()


def _cached(name: str, url: str, ttl: float) -> dict:
    """Fetch url, cache it on disk; fall back to a stale copy when offline."""
    f = data_dir() / f"{name}.json"

    def read():
        try:
            return json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            return None  # missing or half-written cache

    if f.exists() and time.time() - f.stat().st_mtime < ttl:
        cached = read()
        if cached is not None:
            return cached
    try:
        data = _get_json(url)
        tmp = f.with_suffix(".part")
        tmp.write_text(json.dumps(data), "utf-8")
        tmp.replace(f)
        return data
    except (requests.RequestException, ValueError):
        cached = read()
        if cached is None:
            raise
        return cached


def _endpoint(mode: str, name: str, ttl: float) -> dict:
    data = _cached(f"{mode}_{name}", f"{API}/{mode}/{name}", ttl)["data"]
    tr = _cached(f"{mode}_{name}_en", f"{API}/{mode}/{name}_en", ttl)["data"]
    return data, tr


class GameData:
    """Items, traders, tasks and hideout with English names applied."""

    def __init__(self, mode: str = "regular", force: bool = False):
        ttl = 0 if force else PRICE_TTL
        items, tr = _endpoint(mode, "items", ttl)
        self.flea = items["fleaMarket"]
        self.items = items["items"]
        for i in self.items.values():
            i["name"] = tr.get(f"{i['id']} Name", i["name"])
            i["shortName"] = tr.get(f"{i['id']} ShortName", i["shortName"])

        traders, tr = _endpoint(mode, "traders", 24 * 3600)
        self.traders = {
            k: tr.get(t["name"], t["normalizedName"]) for k, t in traders.items()
        }

        tasks, tr = _endpoint(mode, "tasks", 6 * 3600)
        self.tasks = tasks["tasks"]
        for t in self.tasks.values():
            t["name"] = tr.get(t["name"], t["name"])

        stations, tr = _endpoint(mode, "hideout", 6 * 3600)
        self.stations = stations
        for s in self.stations.values():
            s["name"] = tr.get(s["name"], s["name"])


def fetch_tracker_progress(token: str) -> dict | None:
    """TarkovTracker progress for the token's owner, or None if not set."""
    if not token:
        return None
    return _get_json(f"{TRACKER_API}/progress", token)["data"]


def download_icons(items: dict, on_progress=None) -> Path:
    """Download tarkov.dev base images (transparent icons, grid sized)."""
    d = data_dir() / "icons"
    d.mkdir(exist_ok=True)
    todo = [
        i
        for i in items.values()
        if i.get("baseImageLink") and not (d / f"{i['id']}.webp").exists()
    ]
    session = requests.Session()
    session.headers.update(UA)
    done = 0

    def get(item):
        try:
            r = session.get(item["baseImageLink"], timeout=30)
            if r.ok:
                tmp = d / f"{item['id']}.part"
                tmp.write_bytes(r.content)
                tmp.replace(d / f"{item['id']}.webp")
        except requests.RequestException:
            pass  # missing icons are retried next start

    with ThreadPoolExecutor(16) as pool:
        for _ in pool.map(get, todo):
            done += 1
            if on_progress and done % 50 == 0:
                on_progress(done, len(todo))
    return d
