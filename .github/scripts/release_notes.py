"""Write the player-facing changelog of a release from its pull requests.

Usage: python release_notes.py v1.2.3 notes.md

Appends to the notes file. Needs the gh CLI, GH_TOKEN and GITHUB_REPOSITORY.
"""

import html
import json
import os
import re
import subprocess
import sys

GROUPS = {
    "feat": "New features",
    "fix": "Fixes",
    "hotfix": "Fixes",
    "perf": "Fixes",
}
OTHER = "Other changes"
TITLE = re.compile(r"(\w+)(?:\([^)]*\))?!?:\s*(.+)")
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
FENCE = re.compile(r"^ {0,3}(```|~~~).*?(?:^ {0,3}\1|\Z)", re.MULTILINE | re.DOTALL)
# CodeGoblin, the pull request summary bot, writes these markers.
GOBLIN = re.compile(
    r"<!-- codegoblin:start -->(.*?)(?:<!-- codegoblin:end -->|\Z)", re.DOTALL
)
GOBLIN_NOTES = re.compile(
    r"<!-- release-notes:start -->(.*?)<!-- release-notes:end -->", re.DOTALL
)
WHATS_NEW = re.compile(
    r"^##[ \t]+what['\u2019]s new[ \t]*$(.*?)(?=^##?[ \t]|\Z)",
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)
BULLET = re.compile(r"\s*(?:[-*+]|\d+[.)])\s+(.*)")
MAX_BULLETS, MAX_CHARS = 10, 200


def api(path: str) -> list:
    """Every page of a GitHub API answer."""
    out = subprocess.run(
        ["gh", "api", "--paginate", "--slurp", path],
        check=True,
        stdout=subprocess.PIPE,
        encoding="utf-8",
        timeout=120,
    ).stdout
    return json.loads(out)


def version(tag: str) -> tuple[int, ...] | None:
    m = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag)
    return tuple(map(int, m.groups())) if m else None


def previous_tag(repo: str, tag: str) -> str | None:
    """The newest published release before `tag`; None for the first one."""
    tags = [
        r["tag_name"]
        for page in api(f"repos/{repo}/releases?per_page=100")
        for r in page
        if not r["draft"] and not r["prerelease"] and version(r["tag_name"])
    ]
    older = [t for t in tags if version(t) < version(tag)]
    return max(older, key=version, default=None)


def merged_pulls(repo: str, prev: str | None, ref: str) -> list[dict]:
    """Pull requests merged after `prev`, up to `ref`, oldest first.

    Asks GitHub per commit, so squash, rebase and merge commits all work.
    Direct pushes have no pull request and are left to the compare link.
    """
    if prev:
        pages = api(f"repos/{repo}/compare/{prev}...{ref}?per_page=100")
        commits = [c for page in pages for c in page["commits"]]
    else:
        pages = api(f"repos/{repo}/commits?sha={ref}&per_page=100")
        commits = [c for page in pages for c in page]
    pulls = {}
    for commit in commits:
        for page in api(f"repos/{repo}/commits/{commit['sha']}/pulls"):
            for pr in page:
                base = pr["base"]
                if pr["merged_at"] and base["ref"] == base["repo"]["default_branch"]:
                    pulls[pr["number"]] = pr
    return sorted(pulls.values(), key=lambda pr: pr["merged_at"])


def clean(text: str) -> str:
    """Untrusted Markdown as one short line of plain text."""
    text = " ".join(html.unescape(text).split())
    text = "".join(c for c in text if c.isprintable())
    text = re.sub(r"!\[[^\]]*\](?:\([^)]*\)|\[[^\]]*\])?", "", text)  # images
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # links
    text = re.sub(r"</?[a-zA-Z][^>]*>", "", text)
    text = text.replace("`", "").replace("**", "")
    # Mentions before URLs: a removed "@" must not leave a new URL behind.
    text = re.sub(r"@+(?=\w)", "", text)
    text = re.sub(r"(?:https?://|www\.)\S*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^\s*(?:[-+*#>=]+(?:\s+|$))+", "", text)
    text = " ".join(text.split())
    if len(text) > MAX_CHARS:
        text = text[: MAX_CHARS - 3].rsplit(" ", 1)[0] + "..."
    return re.sub(r"([\\*_\[\]<>&~|])", r"\\\1", text)


def bullets(text: str) -> list[str]:
    """The list items and paragraphs of a section, without its headings."""
    items, new = [], True
    for line in text.splitlines():
        if not line.strip() or re.match(r" {0,3}#+\s", line):
            new = True
            continue
        m = BULLET.match(line)
        if m or new:
            items.append(m[1] if m else line)
        else:  # a wrapped line
            items[-1] += " " + line
        new = False
    return [t for t in map(clean, items) if t][:MAX_BULLETS]


def pull_notes(pr: dict) -> tuple[str, list[str]]:
    """(group, bullets) of one pull request; no bullets leaves it out."""
    m = TITLE.fullmatch(pr["title"].strip())
    kind = m[1].lower() if m else ""
    group = GROUPS.get(kind, OTHER)
    body = (pr["body"] or "").replace("\r\n", "\n")

    authored = FENCE.sub("", COMMENT.sub("", GOBLIN.sub("", body, count=1)))
    if (section := WHATS_NEW.search(authored)) and (items := bullets(section[1])):
        none = [i.lower().rstrip(".") for i in items] in (["none"], ["n/a"])
        return group, [] if none else items

    goblin = GOBLIN.search(body)
    if goblin and (block := GOBLIN_NOTES.search(goblin[1])):
        if block[1].strip() == "<!-- none -->":
            return group, []
        if items := bullets(COMMENT.sub("", block[1])):
            return group, items

    title = clean(m[2]) if kind in GROUPS else ""
    return group, [title[0].upper() + title[1:]] if title else []


def render(repo: str, prev: str | None, tag: str, pulls: list[dict]) -> str:
    groups = {name: [] for name in [*GROUPS.values(), OTHER]}
    for pr in pulls:
        if pr["user"]["login"] == "dependabot[bot]":
            continue
        group, items = pull_notes(pr)
        link = f"([#{pr['number']}](https://github.com/{repo}/pull/{pr['number']}))"
        groups[group] += [f"- {item} {link}" for item in items]
    parts = ["## What's new"]
    parts += [f"### {n}\n\n" + "\n".join(lines) for n, lines in groups.items() if lines]
    if len(parts) == 1:
        parts.append("Nothing in this version changes how the app works for you.")
    path = f"compare/{prev}...{tag}" if prev else f"commits/{tag}"
    parts.append(f"**Full Changelog**: https://github.com/{repo}/{path}")
    return "\n\n".join(parts) + "\n"


def main(tag: str, notes_file: str):
    repo = os.environ["GITHUB_REPOSITORY"]
    prev = previous_tag(repo, tag)
    notes = render(repo, prev, tag, merged_pulls(repo, prev, tag))
    with open(notes_file, "a", encoding="utf-8") as f:
        f.write("\n" + notes)


if __name__ == "__main__":
    main(*sys.argv[1:])
