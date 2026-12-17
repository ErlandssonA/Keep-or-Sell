"""Updates from GitHub Releases: find a newer zip, unpack it and swap it in.

The running exe can't replace itself, so the new exe, started from the
_update folder, waits for the old one to exit and copies itself over it.
"""

import ctypes
import hashlib
import logging
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import requests

from . import __version__
from .net import HEADERS, get_json

LATEST = "https://api.github.com/repos/ErlandssonA/Keep-or-Sell/releases/latest"
ASSET = "KeepOrSell-windows.zip"
EXE = "KeepOrSell.exe"
log = logging.getLogger(__name__)


def _ver(tag: str) -> tuple[int, ...]:
    return tuple(int(p) for p in tag.lstrip("v").split("."))


def check() -> tuple[str, dict] | None:
    """(tag, zip asset) of the latest release if it is newer than this build."""
    if not getattr(sys, "frozen", False) or __version__ == "dev":
        return None  # from source, update with git pull; test builds don't
    rel = get_json(LATEST, timeout=15)
    asset = next((a for a in rel["assets"] if a["name"] == ASSET), None)
    if asset and _ver(rel["tag_name"]) > _ver(__version__):
        return rel["tag_name"], asset
    return None


def install(asset: dict, progress):
    """Download and unpack the new version, then start it to swap itself in."""
    app = Path(sys.executable).parent
    new = app / "_update"  # same drive as the app, so renames work
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir()
    zpath, sha = new / ASSET, hashlib.sha256()
    with requests.get(
        asset["browser_download_url"], headers=HEADERS, stream=True, timeout=60
    ) as r:
        r.raise_for_status()
        total, done = int(r.headers.get("content-length", 0)), 0
        with open(zpath, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
                sha.update(chunk)
                done += len(chunk)
                progress(done, total)
    # GitHub sets "sha256:..." on every uploaded asset
    if asset.get("digest") != "sha256:" + sha.hexdigest():
        raise ValueError("the download is damaged, try again")
    with zipfile.ZipFile(zpath) as z:
        z.extractall(new)
    zpath.unlink()
    exe = next(new.rglob(EXE))
    subprocess.Popen([str(exe), "--apply-update", str(os.getpid()), str(app)])


def _wait(pid: int) -> bool:
    """True once the old app has exited."""
    if sys.platform != "win32":
        return True
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not h:  # already gone
        return True
    done = k.WaitForSingleObject(h, 60_000) == 0  # WAIT_OBJECT_0
    k.CloseHandle(h)
    return done


def apply(pid: int, app: Path):
    """Run by the new exe: replace the app in `app` with itself, then start it."""
    src = Path(sys.executable).parent
    lib, old = app / "_internal", app / "_internal.old"
    if not _wait(pid):  # still open: leave it be, don't start a second copy
        log.error("Update skipped: the old app did not close")
        return
    try:
        shutil.rmtree(old, ignore_errors=True)
        lib.rename(old)
        try:
            shutil.copytree(src / "_internal", lib)
            shutil.copy2(src / EXE, app / (EXE + ".new"))
            os.replace(app / (EXE + ".new"), app / EXE)
        except OSError:  # put the old version back so the app still starts
            shutil.rmtree(lib, ignore_errors=True)
            old.rename(lib)
            raise
    except OSError:
        log.exception("Update failed")
    subprocess.Popen([str(app / EXE)])


def cleanup():
    """Remove what an earlier update left behind."""
    if getattr(sys, "frozen", False):
        app = Path(sys.executable).parent
        for d in (app / "_update", app / "_internal.old"):
            shutil.rmtree(d, ignore_errors=True)
