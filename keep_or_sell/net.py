"""HTTP for the three services the app talks to: tarkov.dev,
TarkovTracker and GitHub Releases."""

import requests

from . import __version__

HEADERS = {"User-Agent": f"Keep-or-Sell/{__version__}"}


def get_json(url: str, token: str | None = None, timeout: float = 60) -> dict:
    """GET url and parse its JSON body; raises on HTTP errors."""
    headers = dict(HEADERS)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = requests.get(url, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r.json()
