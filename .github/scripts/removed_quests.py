"""Write the list of quests that are no longer in the game, for the app.

tarkov.dev still lists removed quests. The Escape from Tarkov Wiki puts
Template:Historical content on their pages, so this takes every quest from
tarkov.dev and asks the wiki which of their pages carry that template.

A quest on the list by mistake makes players sell items they need. So when
anything looks wrong, this writes nothing and exits with an error, and the
published list stays as it is.

Usage: removed_quests.py FILE [--allow-large-change]
FILE is also read first: it is the published list to compare with.
"""

import argparse
import http.client
import json
import sys
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

TASKS = "https://json.tarkov.dev/{}/tasks"
# PvP Seasonal is left out: it can vanish, which would stop the whole list. All of
# its 33 removed quests are in the other modes too (January 2027).
MODES = ("regular", "pve")
WIKI = "https://escapefromtarkov.fandom.com"
TEMPLATE = "Template:Historical content"
HEADERS = {"User-Agent": "removed-quests-list/1.0"}
BATCH = 50  # the most titles the wiki takes in one request

MIN_TASKS = 400  # per mode; 506 (PvP) and 523 (PvE) in January 2027
MAX_REMOVED_SHARE = 0.15  # the app's own limit, see keep_or_sell/gamedata.py
MAX_MISSING_SHARE = 0.05  # quests without a wiki page; none in January 2027
MAX_CHANGES = 10  # quests added and dropped since the published list


def get(url: str) -> dict:
    """url's JSON object; raises ValueError for any failure."""
    try:
        request = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(request, timeout=60) as r:
            data = json.load(r)
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise ValueError(f"{url[:100]} failed: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"{url[:100]} sent no JSON object")  # noqa: TRY004
    return data


def page_title(link) -> str | None:
    """The wiki page title in a quest's wikiLink, or None if it has none."""
    if not isinstance(link, str) or not link.startswith(f"{WIKI}/wiki/"):
        return None
    path = urllib.parse.urlsplit(link).path.removeprefix("/wiki/")
    return urllib.parse.unquote(path).replace("_", " ").strip() or None


def read_pages(answer: dict, titles: list[str]) -> dict[str, bool | None]:
    """Whether each title's page carries the template; None without a page.

    Raises ValueError unless answer covers every title completely.
    """
    if "error" in answer or "continue" in answer or not answer.get("batchcomplete"):
        raise ValueError(f"the wiki's answer is incomplete: {str(answer)[:300]}")
    query = answer.get("query", {})
    moved = {
        m["from"]: m["to"]
        for kind in ("normalized", "redirects")
        for m in query.get(kind, [])
    }
    pages = {p["title"]: p for p in query.get("pages", [])}
    found = {}
    for title in titles:
        at, seen = title, set()
        while at in moved and at not in seen:  # redirects can go in circles
            seen.add(at)
            at = moved[at]
        if at not in pages:
            raise ValueError(f"the wiki's answer leaves out {title!r}")
        page = pages[at]
        if page.get("missing") or page.get("invalid"):
            found[title] = None
        else:
            found[title] = any(
                t["title"] == TEMPLATE for t in page.get("templates", [])
            )
    return found


def ask_wiki(titles: list[str]) -> dict[str, bool | None]:
    """read_pages for any number of titles."""
    found = {}
    for start in range(0, len(titles), BATCH):
        batch = titles[start : start + BATCH]
        query = {
            "action": "query",
            "format": "json",
            "formatversion": 2,
            "redirects": 1,
            "titles": "|".join(batch),
            "prop": "templates",
            "tltemplates": TEMPLATE,
            "tllimit": "max",
        }
        answer = get(f"{WIKI}/api.php?{urllib.parse.urlencode(query)}")
        found |= read_pages(answer, batch)
    return found


def find_removed(modes: dict[str, dict], pages: dict[str, bool | None]) -> list[dict]:
    """The removed quests of all modes, in a stable order.

    modes has each mode's quests by id, pages what ask_wiki found. Raises
    ValueError when the result is not believable.
    """
    removed = {}
    for mode, tasks in modes.items():
        if len(tasks) < MIN_TASKS:
            raise ValueError(f"tarkov.dev lists only {len(tasks)} {mode} quests")
        titles = {tid: page_title(t.get("wikiLink")) for tid, t in tasks.items()}
        missing = [tid for tid, title in titles.items() if pages.get(title) is None]
        if len(missing) > len(tasks) * MAX_MISSING_SHARE:
            raise ValueError(
                f"{len(missing)} of {len(tasks)} {mode} quests have no wiki page"
            )
        gone = [tid for tid, title in titles.items() if pages.get(title)]
        if not gone:
            raise ValueError(f"no {mode} quest is marked as removed")
        if len(gone) > len(tasks) * MAX_REMOVED_SHARE:
            raise ValueError(f"{len(gone)} of {len(tasks)} {mode} quests are removed")
        print(
            f"{mode}: {len(tasks)} quests, {len(gone)} removed, {len(missing)} unknown"
        )
        for tid in gone:
            link = tasks[tid]["wikiLink"]
            removed[tid] = {"id": tid, "name": titles[tid], "wikiLink": link}
    return sorted(removed.values(), key=lambda q: (q["name"], q["id"]))


def check_changes(old: dict, removed: list[dict], known: set[str], allow: bool):
    """Print what changed since the published list; raise if it is a lot.

    old is from read_published. known has every quest id on tarkov.dev: a
    removed quest that tarkov.dev dropped as well makes no difference to the
    app, so it doesn't count.
    """
    before = {i: name for i, name in old.items() if i in known}
    after = {q["id"]: q["name"] for q in removed}
    added = [after[i] for i in after.keys() - before.keys()]
    dropped = [before[i] for i in before.keys() - after.keys()]
    print("Added:", ", ".join(sorted(added)) or "none")
    print("Dropped:", ", ".join(sorted(dropped)) or "none")
    changes = len(added) + len(dropped)
    if changes > MAX_CHANGES and not allow:
        raise ValueError(
            f"{changes} quests changed, the limit is {MAX_CHANGES}. If the lists"
            " above are right, run the workflow by hand and allow a large change"
        )


def build(removed: list[dict], now: datetime) -> dict:
    """The published file. The app reads schemaVersion and removed[].id."""
    return {
        "schemaVersion": 1,
        "checkedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": f"Quest pages with {TEMPLATE} on the Escape from Tarkov Wiki, {WIKI}",
        "license": "Wiki content by the Escape from Tarkov Wiki contributors,"
        " CC BY-NC-SA, https://www.fandom.com/licensing",
        "removed": removed,
    }


def read_published(file: Path) -> dict[str, str]:
    """Quest names by id from the published list."""
    try:
        data = json.loads(file.read_text("utf-8"))
        return {q["id"]: q["name"] for q in data["removed"]}
    except (ValueError, KeyError, TypeError) as e:
        raise ValueError(f"the published list is broken: {e!r}") from e


def update(file: Path, allow: bool):
    old = read_published(file) if file.exists() else None
    modes = {}
    for mode in MODES:
        tasks = get(TASKS.format(mode)).get("data", {}).get("tasks")
        if not isinstance(tasks, dict):
            raise ValueError(f"tarkov.dev sent no {mode} quests")  # noqa: TRY004
        modes[mode] = tasks
    links = {t.get("wikiLink") for tasks in modes.values() for t in tasks.values()}
    titles = sorted({title for link in links if (title := page_title(link))})
    removed = find_removed(modes, ask_wiki(titles))
    if old is None:
        print("No published list to compare with")
    else:
        check_changes(old, removed, set().union(*modes.values()), allow)
    data = build(removed, datetime.now(UTC))
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    file.write_text(text, "utf-8", newline="\n")
    print(f"Wrote {len(removed)} removed quests to {file}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="List quests removed from the game.")
    parser.add_argument("file", type=Path)
    parser.add_argument("--allow-large-change", action="store_true")
    args = parser.parse_args()
    try:
        update(args.file, args.allow_large_change)
    except ValueError as e:
        sys.exit(f"Nothing written: {e}")
