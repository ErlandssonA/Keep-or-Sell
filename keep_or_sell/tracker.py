"""The player's quest and hideout progress from TarkovTracker."""

import requests

from .net import get_json

API = "https://api.tarkovtracker.org"
# a token is for one game mode, which its first characters tell
PREFIXES = {"PVP_": "pvp", "PVE_": "pve", "SZN_": "seasonal"}
# the mode setting -> TarkovTracker's
MODES = {"regular": "pvp", "pve": "pve", "pvp-season": "seasonal"}
NAMES = {"pvp": "PvP", "pve": "PvE", "seasonal": "PvP Seasonal"}
LISTS = (
    "tasksProgress",
    "taskObjectivesProgress",
    "hideoutModulesProgress",
    "hideoutPartsProgress",
    "tradersProgress",
)


class TrackerError(Exception):
    """Progress can't be used. The message is for the user and the log, so it
    never contains the token."""


def fetch_progress(token: str, mode: str) -> dict | None:
    """Progress of the token's owner, or None without a token.

    Raises TrackerError if there is none to use for mode.
    """
    if not token:
        return None
    _check_mode(PREFIXES.get(token[:4]), mode)
    try:
        response = get_json(f"{API}/progress", token)
    except requests.HTTPError as e:
        status = e.response.status_code
        if status in (401, 403):
            raise TrackerError(_not_accepted(mode)) from None
        raise TrackerError(f"TarkovTracker answered with error {status}.") from None
    except (requests.exceptions.InvalidHeader, UnicodeEncodeError):
        # characters no token has; the error itself would show the token
        raise TrackerError(_not_accepted(mode)) from None
    except (requests.RequestException, ValueError) as e:
        raise TrackerError(
            f"TarkovTracker could not be read ({type(e).__name__})."
        ) from None
    if not isinstance(response, dict) or not _valid(response.get("data")):
        raise TrackerError("TarkovTracker sent an answer the app can't read.")
    meta = response.get("meta")
    if isinstance(meta, dict):
        _check_mode(meta.get("gameMode"), mode)  # not sent yet in January 2027
    return response["data"]


def _not_accepted(mode: str) -> str:
    return (
        "TarkovTracker does not accept this token. Create a new"
        f" {NAMES[MODES[mode]]} token that can read your progress in TarkovTracker"
        " Settings, and save it here."
    )


def _check_mode(token_mode, mode: str):
    """Raise if token_mode is known, and not the mode of the setting."""
    wanted = MODES[mode]
    if token_mode is None or token_mode == wanted:
        return
    for other, name in NAMES.items():
        if token_mode == other:
            raise TrackerError(
                f"This is a {name} token, but the mode is {NAMES[wanted]}. Change"
                f" the mode to {name}, or save a {NAMES[wanted]} token from"
                " TarkovTracker Settings."
            )
    raise TrackerError(
        "This token is for a game mode the app does not support. Save a"
        f" {NAMES[wanted]} token from TarkovTracker Settings."
    )


def _valid(data) -> bool:
    """Whether data is a progress document the advisor can read."""

    def rows_ok(rows) -> bool:
        return isinstance(rows, list) and all(
            isinstance(row, dict)
            and isinstance(row.get("id"), str)
            and isinstance(row.get("count") or 0, (int, float))
            for row in rows
        )

    return (
        isinstance(data, dict)
        and isinstance(data.get("playerLevel") or 0, (int, float))
        and "tasksProgress" in data
        and all(rows_ok(data.get(key) or []) for key in LISTS)
    )
