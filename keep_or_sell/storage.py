"""Everything the app keeps on disk, all in one folder outside the app.

%LOCALAPPDATA%\\KeepOrSell: settings, the tarkov.dev cache, item icons,
icons learned from the player's game, debug images and the log. Keeping
it outside the app folder lets an update replace the app without touching
any of it.
"""

import json
import logging
import os
import time
from pathlib import Path

import cv2
import numpy as np

from .advisor import MAX_LEVEL

DEFAULTS = {
    "mode": "regular",  # "regular" (PvP), "pve" or "pvp-season"
    "tracker_token": "",
    "hotkey": "F8",
    "player_level": 15,  # used when TarkovTracker gives no level
    "flea_min_gain": 5000,
    "ammo_keep": "good",
    "quest_max_level": MAX_LEVEL,
    "excluded_traders": [],  # names of traders the advice never sells to
    "intel_center_3": False,  # used when there is no TarkovTracker progress
    "remember_scans": False,  # count needs across stash scans, see memory.py
}

LOG_LINES = 2000  # of the log go into a bug report; it is never cut itself

log = logging.getLogger(__name__)


def data_dir() -> Path:
    """The app's data folder, created on first use."""
    base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    d, old = base / "KeepOrSell", base / "TarkovInvHelper"
    if not d.exists() and old.exists():
        try:  # keep settings, token and learned icons from before the rename
            old.rename(d)
        except OSError:
            pass
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_settings() -> dict:
    """Saved settings over the defaults; defaults alone if the file is bad."""
    f = data_dir() / "config.json"
    settings = dict(DEFAULTS)
    if f.exists():
        try:
            settings.update(json.loads(f.read_text("utf-8")))
        except ValueError:
            log.exception("Unreadable config.json, using defaults")
    names = settings["excluded_traders"]  # not in the form before, so hand-made
    names = names if isinstance(names, list) else []
    settings["excluded_traders"] = [n for n in names if isinstance(n, str)]
    return settings


def save_settings(settings: dict):
    (data_dir() / "config.json").write_text(json.dumps(settings, indent=2), "utf-8")


def _learned_dir() -> Path:
    return data_dir() / "learned"


def load_learned_icons(items: dict):
    """Yield (item id, icon) for every saved icon of a known item."""
    for f in _learned_dir().glob("*.png"):
        if f.stem not in items:
            continue
        try:
            # imdecode(fromfile) instead of imread: it handles non-ASCII
            # paths, such as a Windows user folder with "ö" in its name
            icon = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR)
        except OSError:
            log.exception("Could not read learned icon %s", f)
            continue
        if icon is not None:
            yield f.stem, icon


def save_learned_icon(item_id: str, icon: np.ndarray):
    """Save an icon; a failure only costs the icon, so it is logged."""
    folder = _learned_dir()
    ok, png = cv2.imencode(".png", icon)
    if not ok:
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        png.tofile(folder / f"{item_id}.png")  # tofile for non-ASCII paths, as above
    except OSError:
        log.exception("Could not save learned icon for %s", item_id)


def save_report(scan: tuple | None) -> Path:
    """Save what a bug report needs in a folder of its own, and return that.

    It holds the images of scan, see save_debug_images, and the end of the log.
    The settings, with the player's token, are in another folder.
    """
    folder = data_dir() / "debug" / f"report-{time.strftime('%Y%m%d-%H%M%S')}"
    folder.mkdir(parents=True, exist_ok=True)
    if scan:
        save_debug_images(*scan, folder)
    text = (data_dir() / "log.txt").read_text(errors="replace")
    home = str(Path.home())  # has the user's name, often their real one
    for path in (home, home.replace("\\", "\\\\")):  # errors show it escaped
        text = text.replace(path, "~")
    lines = text.splitlines()[-LOG_LINES:]
    (folder / "log.txt").write_text("\n".join(lines), "utf-8")
    return folder


def save_debug_images(shot: np.ndarray, dets, advice, folder: Path | None = None):
    """Save a scan's screenshot and a copy marked with what was found.

    Returns their folder: the debug folder unless one is given.
    """
    folder = folder or data_dir() / "debug"
    folder.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    _write_png(folder / f"{stamp}-screen.png", shot)
    marked = shot.copy()
    for d, a in zip(dets, advice):
        cv2.rectangle(marked, (d.x, d.y), (d.x + d.w, d.y + d.h), (0, 255, 0), 2)
        stack = f" x{d.count}" if d.count > 1 else ""
        cv2.putText(
            marked,
            f"{a.short}{stack} {d.score:.2f}",
            (d.x + 3, d.y + d.h - 6),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.4,
            (0, 255, 255),
            1,
        )
    _write_png(folder / f"{stamp}-result.png", marked)
    return folder


def _write_png(file: Path, img: np.ndarray):
    cv2.imencode(".png", img)[1].tofile(file)  # tofile for non-ASCII paths
