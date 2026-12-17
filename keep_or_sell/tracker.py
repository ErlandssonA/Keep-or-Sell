"""The player's quest and hideout progress from TarkovTracker."""

from .net import get_json

API = "https://api.tarkovtracker.org"


def fetch_progress(token: str) -> dict | None:
    """Progress of the token's owner, or None without a token."""
    if not token:
        return None
    return get_json(f"{API}/progress", token)["data"]
