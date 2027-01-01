"""HTTP for the three services the app talks to: tarkov.dev, TarkovTracker and
GitHub (the list of removed quests, and releases)."""

import queue
import threading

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


def get_json_within(url: str, seconds: float) -> dict:
    """get_json that gives up after seconds in total.

    The timeout in requests counts per address and per read, so a blocked or
    very slow site could take minutes. An abandoned request ends by itself.
    """
    answer: queue.Queue = queue.Queue()

    def work():
        try:
            answer.put((get_json(url, timeout=seconds), None))
        except (requests.RequestException, ValueError) as e:
            answer.put((None, e))

    threading.Thread(target=work, daemon=True).start()
    try:
        data, error = answer.get(timeout=seconds)
    except queue.Empty:
        raise requests.Timeout(f"{url} took over {seconds} s") from None
    if error:
        raise error
    return data
