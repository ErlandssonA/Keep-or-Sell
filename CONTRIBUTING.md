# Contributing

Thanks for helping out! For bugs and ideas, please
[open an issue](https://github.com/ErlandssonA/Keep-or-Sell/issues/new/choose).
This page is for code changes.

## Before you start

- For anything bigger than a small fix, open an issue first, so we can agree
  on the approach before you spend time on it.
- Keep one change per pull request. Small pull requests get reviewed faster.

## Set up

Keep or Sell runs on Windows only, like Escape from Tarkov itself: it uses
Windows APIs for the hotkey and the overlay. Install Python 3.11 or newer,
then install the same package versions that CI and the release build use:

```
pip install -r requirements.txt -c .github/build-constraints.txt ruff==0.17.7
python -m keep_or_sell
```

[How it works](README.md#how-it-works) explains the scan, and
[Run from source](README.md#run-from-source) shows where the code lives.

## Checks

Run these before you push:

```
ruff check .
ruff format --check .
python -m unittest discover -s tests
```

GitHub runs the same checks on Windows for every pull request, and only
merges a pull request that passes them. On your first pull request, the
checks start after a maintainer approves them.

Add a test when you change logic in `vision/` or `advisor/`. For changes to
scanning or the overlay, a screenshot or debug image from before and after
helps a lot.

## The list of removed quests

`.github/workflows/removed-quests.yml` runs every day and publishes
`removed-quests.json` to the `data` branch. Don't edit that branch by hand: if
a quest is wrong, fix the notice on its
[wiki](https://escapefromtarkov.fandom.com) page.

When something looks wrong the run fails and the old list stays. If it failed
because many quests changed, read the added and dropped quests in its log. If
they are right, start **Removed quests** by hand on `main` with **Publish even
if many quests changed** checked. Pull requests that change the script or the
workflow do a test run that publishes nothing.

## Pull requests

Pull requests are squash-merged, so the title becomes the commit on `main`
and decides where it goes in the release notes. Write it in
[Conventional Commits](https://www.conventionalcommits.org) form,
`type(scope): summary`, for example:

- `fix(vision): read stack sizes on 4K screens`
- `feat(advisor): keep items for the next hideout level`
- `docs: explain the debug image`

Types: `feat`, `fix`, `docs`, `refactor`, `perf`, `test`, `build`, `ci` and
`chore`.

The type also sets the label: `feat` gets `enhancement`, `fix` and `perf` get
`bug`, and `docs` gets `documentation`. Change the title and the label follows.
Pull requests from forks are not labeled automatically; a maintainer does that.

If players will notice your change, say how under **What's new** in the
description, in plain words and one short bullet per change. It goes into the
release notes as plain text, without links or images. Write "None" if they
won't notice anything. If you leave it empty, the notes use the summary from
CodeGoblin (the bot that describes pull requests) or else the title of a
`feat`, `fix` or `perf`.

Update the README in the same pull request when the app works differently
because of your change. Never include your TarkovTracker token or other
personal data in screenshots, logs or debug images.

## Releases

For maintainers:

1. Push a tag like `v1.2.3` on `main`. The release workflow tests, builds and
   self-tests the app, writes the release notes from the pull requests merged
   since the last published release, and saves it all as a draft.
2. Open the draft on the
   [Releases page](https://github.com/ErlandssonA/Keep-or-Sell/releases),
   read the notes and edit them where needed.
3. Click **Publish release**. Only then can players see it and does the app
   offer the update.

## Security

Found a security problem? Please don't open an issue. See
[SECURITY.md](SECURITY.md).
