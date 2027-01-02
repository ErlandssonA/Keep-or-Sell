# <img src="keep_or_sell/assets/icon.png" width="36" align="top" alt=""> Keep or Sell

Press one key and see, for every item in your Escape from Tarkov stash, what to
keep and where to sell the rest.

[![Latest release](https://img.shields.io/github/v/release/ErlandssonA/Keep-or-Sell)](https://github.com/ErlandssonA/Keep-or-Sell/releases/latest)
[![CI](https://github.com/ErlandssonA/Keep-or-Sell/actions/workflows/ci.yml/badge.svg)](https://github.com/ErlandssonA/Keep-or-Sell/actions/workflows/ci.yml)

- **Keep**: a quest or hideout upgrade still needs it (which one, how many,
  found in raid or not), it is good ammo for its caliber, or it is worth
  holding until your level unlocks it on the flea.
- **Sell to a trader**: which trader pays the most.
- **Sell on the flea**: only when the flea clearly pays more after its fee.

Every item on screen is marked at once, as a click-through overlay on top of
the game, plus a sortable list with totals per trader. It knows which quests you
finished through [TarkovTracker](https://tarkovtracker.org), and uses live
prices from [tarkov.dev](https://tarkov.dev). PvP, PvE and PvP Seasonal are
supported.

It only looks at your screen. It never touches the game: see
[Is it safe?](#is-it-safe) before you use it.

<p align="center">
  <img src="docs/overlay.png" width="460" alt="The overlay on a Tarkov stash: every item framed and labeled keep, trader or flea">
</p>

## Download

1. Download `KeepOrSell-windows.zip` from the
   [latest release](https://github.com/ErlandssonA/Keep-or-Sell/releases/latest).
2. Extract it to a folder that stays put (for example
   `C:\Games\KeepOrSell`) and run `KeepOrSell.exe`. The exe is not
   code-signed, so Windows SmartScreen may warn about an unknown publisher.
   [Check the download](#check-the-download) first.
3. The first start downloads prices and item icons from tarkov.dev (about
   60 MB, once).
4. In Tarkov, set **Settings > Graphics > Screen mode** to **Borderless**. An
   overlay can't draw over exclusive fullscreen.

Requirements: Windows (tested on Windows 11), the game in English.

**Updates:** when a newer release is out, an **Update to vX.Y.Z** button
shows up at the top right. The app looks for one at start and every 4 hours. Click it and the app downloads the new version,
checks it against the SHA-256 GitHub lists for the release, replaces itself
in the same folder and restarts. Your settings, token and learned icons are
kept: they live in `%LOCALAPPDATA%\KeepOrSell`, not in the app folder. If the new
version can't be put in place, for example because a file is in use, the old one
starts again, says so and offers the download page.
Versions before v0.2.4 have no updater, so update those by hand once.
The [Releases page](https://github.com/ErlandssonA/Keep-or-Sell/releases) lists
what changed in each version.

### Check the download

Every release is built by
[GitHub Actions](https://github.com/ErlandssonA/Keep-or-Sell/actions) straight
from the tagged code in this repository, with nothing added by hand. To check
that your zip is the file GitHub Actions built:

1. On the [release page](https://github.com/ErlandssonA/Keep-or-Sell/releases/latest),
   find the SHA-256 shown next to `KeepOrSell-windows.zip`.
2. In PowerShell, in the folder with the zip, run
   `Get-FileHash KeepOrSell-windows.zip`.
3. Both values must match (upper or lower case doesn't matter). If they
   don't, delete the zip and don't run it.

You can also skip the exe and [run from source](#run-from-source) at the
release's tag.

### If Windows or your antivirus blocks it

The app is built with PyInstaller, which packs Python and the app into one
program, and the exe is not code-signed. Some antivirus programs flag files
like that by mistake, because malware sometimes uses the same packer.

If Windows or your antivirus blocks or quarantines the download, stop there:
don't restore the file, don't add exclusions and don't turn your antivirus
off. Instead:

- Report it as a false positive through your antivirus vendor's official
  channel, for example
  [Microsoft's file submission page](https://www.microsoft.com/en-us/wdsi/filesubmission)
  for Windows Defender.
- Or [run from source](#run-from-source) at the release's tag, which needs no
  exe.

To update, download the new release and replace the folder. Settings and
caches live in `%LOCALAPPDATA%\KeepOrSell` and are kept. (Versions before
0.2.1 were called Tarkov Inventory Helper; their settings move over on the
first start.)

## Use

1. Open your stash on the **Character** screen and press **F8**. "Scanning..."
   shows at the top of the game at once. After 1-2 seconds every recognized item
   gets a colored frame and a short label:
   - **amber**: keep, with the quest, hideout level, ammo rank or flea level
     that is the reason
   - **red**: keep, for a quest or hideout level that needs it found in raid
   - **green**: sell to the trader shown
   - **blue**: sell on the flea market
   - **gray**: nobody buys it
2. Press **F8** again to hide the overlay. Scroll the stash and repeat.
3. When you sell, scan the trader's **Sell** screen the same way. Trader screens
   show prices instead of item names, so scan the Character screen once first:
   the app remembers how your items look and recognizes them on trader screens
   from then on.

Labels always stay inside their item: long ones shrink a little, then end in
`...`. The app window has the full text.

The app window lists the same items grouped, with the value of each, the total,
value per slot and what needs them. **Needs FIR** says **Yes** when those copies
are kept for a need that asks for found in raid. Keeps come first, then sales,
each by name. Click a column heading to sort by it, and again to reverse; the
order stays for the next scans. The line above the list shows how much you get
per trader. A stack of ammo counts with all its rounds: in **Qty**, in the values
and on the overlay. Only the number of items to sell or keep counts it as one.

### Counting across scans

Normally only the items on screen count. If a quest needs 2 and you have 2 at the
top and 2 more further down, all 4 are marked to keep.

**Remember earlier scans** in the settings changes that. It is off by default,
because it is experimental and can be wrong: check your other copies in the game
before you sell something you need.

With it on, the app remembers the items it saw in your stash. In the same example,
the first 2 you scan are kept and the others are marked to sell. The list then says
why, such as `2 seen elsewhere, for 2x Grenadier`, and so does the overlay if it
fits: `2 elsewhere`.

- Scans are lined up by the items they share, so scroll with about two rows of
  overlap. A scan far from the others is remembered too. If a scan can't be
  lined up, only the items on screen count and the app says so.
- **Scan again after you move, sell or hand in items.** A new scan replaces the
  rows it shows, but the app can't know what changed in rows you don't show it.
  An item you moved counts twice until its old place is scanned again. Before you
  sell something you need, check that the others are still there.
- Only items whose name was read count for other scans. Items that are hidden by
  a tooltip, or not recognized because a filter dims them, stop counting until a
  scan finds them again.
- Trader screens and open containers are never remembered: there only the items
  on screen count.
- After a scan the app says how many items are remembered, and so does the line
  below the list. Press **Clear** there to start over, for example after you
  sorted the stash. The memory also clears when you change the mode or token, when
  your needs change because you finished a quest or hideout level, when the app
  sees that the stash was sorted, and when you close the app. Items are forgotten
  30 minutes after they were last seen.

If something is missing, such as your TarkovTracker progress, or another app
uses your hotkey, an amber message above the list says what and what to do about
it, until it is solved.

<p align="center">
  <img src="docs/app.png" width="720" alt="The app window: settings, totals per trader and the item list">
</p>

## Settings

The settings are on the left of the window. Press **Save settings** to use what you
changed: until then it says **Unsaved changes** above the button.

| Setting | What it does |
| --- | --- |
| **Mode** | PvP, PvE or PvP Seasonal prices and quests. Pick the mode you play. See [PvP Seasonal](#pvp-seasonal). If the data for a new mode can't be loaded, scanning waits until **Refresh prices** works, so you never get advice for the wrong mode. |
| **Token** | Your TarkovTracker token. Recommended. With a token the app knows your finished quests and hideout levels, your level and faction, so "keep" only shows what you still need. Without one, every quest and hideout level counts as open. |
| **Hotkey** | `F8` by default. Combinations work too: `Ctrl+F9`, `Alt+Shift+S`. If another app uses the key, pick another, or close that app and press **Save settings** again. |
| **Level** | Your level when no token is set. The flea unlocks at 15, and at 1 in PvP Seasonal. |
| **Intel Center 3** | Check it if your Intelligence Center is level 3 and no token is set: it makes the flea fee 30% lower. With a token the app reads it from your hideout progress. |
| **Ammo** | Which rounds (and ammo packs) are always kept: **Best**, **Good** (default), **Most** or **Off**. See [Ammo](#ammo). |
| **Flea gain** | The flea must beat the best trader by this much, and by at least 10%, since listing takes time. Default 5000. |
| **Never sell to** | Traders you don't want to sell to. The advice then uses your best other trader, or the flea. The list shows the traders of the mode you play once its data is loaded. |
| **Quests up to** | Quests that unlock above this level are ignored, so items only they need get sell advice. 79 (default) keeps items for every quest. See [Endgame quests](#endgame-quests). |
| **Remember earlier scans** | Off by default and experimental. Counts copies you scanned elsewhere in your stash, so extra ones are marked to sell. It can be wrong. See [Counting across scans](#counting-across-scans). |

To get a token, sign in on [tarkovtracker.org](https://tarkovtracker.org), open
Settings and create a token that can read your progress. TarkovTracker keeps the
modes apart, so use the token for the mode you play: it starts with `PVP_`,
`PVE_` or `SZN_` (PvP Seasonal). A token for another mode is not used.
TarkovTracker no longer accepts old tokens that start with `tt_`; create a new
one. The app tells you when it can't use your token, and then counts every quest
as open. Prices refresh every 15 minutes, or with **Refresh prices**.

## How it decides

- **Quests and hideout**: hand-over and plant objectives from tarkov.dev, minus
  what TarkovTracker says you already did. Each copy on screen fills one open
  need: if a quest needs 2 and you have 3, the third is marked to sell. Copies on
  other screens only count if you turn that on, see
  [Counting across scans](#counting-across-scans).
  "Hand over any one of these 10 items" objectives never block a sale. A stack
  fills as many as it has, and is kept whole if only part of it is needed: the
  list then shows how many are left over, such as `40x Quest (20 to spare)`.
- **Removed quests**: tarkov.dev still lists some quests that are no longer in
  the game. The app skips those that the
  [Escape from Tarkov Wiki](https://escapefromtarkov.fandom.com) marks as
  removed, in every mode. A
  [daily job](.github/workflows/removed-quests.yml) in this repository turns
  the wiki's notices into
  [one small list](https://github.com/ErlandssonA/Keep-or-Sell/blob/data/removed-quests.json).
  The app checks that list every 6 hours and uses its last good copy when it
  can't be reached. Without any copy, or if the list looks wrong, all quests
  count and the app says so.
- **Found in raid**: the app looks for the game's FIR checkmark. A copy that is
  clearly not FIR is not kept for a need that requires FIR. When unsure, it
  keeps the item.
- **Trader value**: what the trader pays at your loyalty level, up to 25% more than
  at level 1. If TarkovTracker has any of your trader levels, the app uses those,
  and level 1 for the traders missing there. Otherwise it takes the highest level
  your player level allows.
- **Flea value**: the lowest current listing or the 24-hour average, whichever is
  lower, minus the listing fee. A single overpriced listing then doesn't count as
  the price. The fee is tarkov.dev's
  formula (30% lower with a level 3 Intelligence Center). Flea-banned items never go to the flea.
- **Flea level**: the flea unlocks at level 15 (1 in PvP Seasonal), and many
  items need a higher level (20, 25, 30, 35 or 40). If you are at most 3 levels
  away and the flea then pays more than the best trader by the **Flea gain**
  amount for every level still to go (5k for 1 level, 10k for 2, 15k for 3 by
  default), the item is kept and labeled `KEEP Flea`, `Lvl 25`. Otherwise it
  goes to the trader now. Your level comes from TarkovTracker, so keep it
  current there.

### Ammo

A 9x19 round never gets the penetration of a 7.62x51 round, so ammo is judged
within its own caliber. A round is kept when its penetration is at least a
share of the best round in that caliber: **Best** 80%, **Good** 65%, **Most**
50%. Rounds with penetration 50 or more (they beat class 5 armor) are kept in
every caliber; flares and grenades never count.

With **Good**, 9x19 keeps PBP and AP 6.3; 5.45x39 keeps PPBS, BS, BP and 7N40;
5.56x45 keeps SSA AP, M995, M855A1 and M856A1. The overlay shows the
penetration and the rank in its caliber, for example `Pen 30 #2/9`.

### Endgame quests

Some late quests tie up a lot of valuable items. **Quests up to**
lets you sell for them now. A quest's level counts the quests before it.

| Unlocks at | Quests |
| --- | --- |
| 42 | **Collector** (Fence, needed for Kappa, 44 rare found-in-raid items); Ragman's Textile Part 1 and 2, Old Patterns, Special Offer, Antique Enthusiast |
| 45 | Skier's Fair Price |
| 50 | Skier's Get a Foothold, Profit Retention, Safety Guarantee, A Life Lesson, Never Too Late To Learn, Profitable Venture; Fence's The Choice |

Set it to 41 to sell for all of these, or 49 to keep Collector items but not
those for the level 50 quests. Hideout upgrades are always kept.

### PvP Seasonal

Seasonal has its own quests, flea fee and flea prices. Its flea only takes
euros, so the app turns those prices into roubles at the euro's base price, the
same rate that traders who pay in euros are compared at.

tarkov.dev has a seasonal flea price for only a few hundred items so far, and
they can be days old. Items without one go to a trader, never to the flea at a
PvP price, so check valuable ones on the flea yourself. The app reminds you of
this while prices are missing for most items.

When a season ends and its data is gone, the app says so and doesn't scan until
you pick another mode.

## Limits

- A stack size that can't be read for certain counts as one, so its value is
  then too low. Stacks of money are not counted.
- Trader loyalty also needs reputation, which the app only knows if TarkovTracker
  has your trader levels, so save all of them there. Without any, a trader you have too little reputation
  with pays less than the app says: about 4% less per level, and up to 11% at Ref.
- Assembled weapons are usually not recognized, since their icon depends on
  the attachments. Unknown items are left unmarked rather than guessed.
- Items with the same short name and a similar icon (some magazine variants)
  can be mixed up.
- On a trader's Sell screen, only items that trader buys are marked. The grayed
  out ones are left out of the list too, as long as at least one price is in view.
- On a trader's Sell screen, items the app has not seen on the Character
  screen are matched by price and icon only, so some stay unmarked.
- With more than one monitor, the app scans the one you last clicked in, so click
  in the game before you press the hotkey. After **Scan in 3 s** without
  clicking in the game, it scans a monitor the app is not on.
- Items in containers only count while the container is open, and only for that
  scan. The app can't tell two of the same containers apart.
- Only items on screen count, unless you turn on **Remember earlier scans**. That
  can be wrong, see [Counting across scans](#counting-across-scans).

If a scan looks wrong, press **Save debug image**: it saves the screenshot and
what was detected to `%LOCALAPPDATA%\KeepOrSell\debug`. To report it, press
**Report a bug** right after the scan. That saves the same pictures and the log in
a folder of their own, and opens it next to a report in your browser with the app
version, mode, Windows version and screen size filled in. Drag the files into the
report. Nothing is sent until you submit it. Reports are public and the pictures can
show player names, so cover or leave out what others should not see. Never attach
`config.json`: it holds your TarkovTracker token.

## Is it safe?

**Short version:** the app works like
[RatScanner](https://github.com/RatScanner/RatScanner), which has been used by
over 1,000 players a day for more than 5 years with no proven ban. It never
touches the game. But only Battlestate Games can promise you won't be banned,
and their license agreement is written broadly enough to cover tools like this
one. Use it at your own risk.

### What the app does on your PC

- Takes one ordinary screenshot when you press the hotkey, like Print Screen or
  the Snipping Tool, and looks at the monitor the game is on. Nothing runs in
  the background between scans.
- Registers the hotkey with the standard Windows `RegisterHotKey` call, like
  Discord, OBS or ShareX. It does not hook or log your keyboard.
- Draws its own separate, transparent, click-through window on top of the game.
- Downloads public data: prices, quests and icons from tarkov.dev
  (`json.tarkov.dev` and `assets.tarkov.dev`), and the list of removed quests
  from this repository (`raw.githubusercontent.com`). If you set a token, it
  reads your progress from `api.tarkovtracker.org`. It looks for updates on
  GitHub. Nothing else is sent anywhere.

### What it never does

- Open, read, write or inject into the game process or its memory.
- Read or change game files, logs, settings or network traffic.
- Send keys or mouse clicks to the game, or automate anything. It never moves
  or sells items for you, and it never will: that would be a bot.
- Show anything you could not see on your own screen. It looks up public data
  about items you are already looking at.

Anti-cheat software looks for programs that read or change the game's memory,
inject code, or automate input. The app does none of those.

### What the rules say

The [Escape from Tarkov license agreement](https://www.escapefromtarkov.com/legal/license_agreement_en.html)
(version of October 30, 2026), clause 4.3.4, forbids "data retrieval": "use of
outside software that captures, collects, counts or otherwise 'retrieves'
information reproduced or stored by the Game Launcher Application or the
Game", while Battlestate Games "has the right, at its own exclusive and absolute
discretion, to permit use of certain outside user interfaces". Clause 4.2.10
forbids "automated scripts for collecting information". Read literally, that
covers anything that reads the game's screen, including RatScanner and other
price checkers. As far as we know, BSG has never enforced it against them,
and such tools are widely used.

When BSG has acted against a tool that only touched the screen, it blocked it
first: in 2023 the game refused to start while the DWM_lut screen filter was
installed, without bans, with a warning that similar tools would be banned in
the future. If BSG ever says tools like this one are not allowed, stop using
it.

This project is not affiliated with or endorsed by Battlestate Games.

## Privacy

Everything stays on your PC, in `%LOCALAPPDATA%\KeepOrSell`: settings,
cached prices, item icons and the item crops the app learns from. Your
TarkovTracker token is only sent to TarkovTracker to read your progress.
Screenshots are kept only in memory, unless you press **Save debug image** or
**Report a bug**. The
list of items seen in your stash is never saved.
At start and every 4 hours while it is open, the app asks GitHub for the latest
release number to offer updates; it sends nothing about you. There is no telemetry.

## How it works

1. Takes a screenshot and scales it to 1920x1080 inventory size.
2. Finds inventory grids: grid lines are 1-2 px ridges at a 63 px pitch.
3. Keeps only the stash: the rightmost grid that is 10 cells wide, plus
   containers opened on top of it. Gear, pockets and trader stock are ignored.
4. Reads the short name in each cell's top strip with an offline text reader
   ([RapidOCR](https://github.com/RapidAI/RapidOCR)). A name marks an item's
   top right cell, so cells without a line above and to the right are skipped.
5. Items hide the grid lines inside them, so the missing lines give each
   item's size. Items whose name was read are compared by icon (template
   matching against tarkov.dev icons drawn the way the game draws them) to
   pick the right variant. Without a name, only a strong icon match that also
   beats an empty cell counts. A name that fits no item leaves it unmarked,
   unless it looks like a dogtag: those show a player's name.
6. Items found by name are cut out of the screenshot and saved locally, so
   later scans compare against your game's own icons.
7. On a trader's Sell screen, each item shows the trader's price at its top
   left and the stack size at its bottom right. Price divided by stack size is
   matched against tarkov.dev's trader prices (within 3%) at every loyalty level,
   in euros for a trader who pays in euros, to shortlist items,
   and the icon decides between them. An item that looks clearly more alike wins
   even if its price doesn't fit: worn items sell for less. Items the trader doesn't buy are dimmed and
   have no price, so those are skipped.
8. Items that stack, such as ammo, get their stack size read at the bottom right
   on every screen. It must be certain and not far above tarkov.dev's maximum
   stack. Rounds in a magazine and uses left are never read as a stack.
9. With **Remember earlier scans** on, scans of the stash are lined up by items
   found in both, at the same distance in rows. At least three different items must
   fit, and no other distance may fit more than half as well. The scrollbar only
   rules out distances that can't be right.
10. Prices, quests and hideout data come from the tarkov.dev JSON API, the list of
    removed quests from this repository's `data` branch, and progress from the
    TarkovTracker API.

## Run from source

On Windows, install Python 3.11 or newer and double-click `run.bat`, or run
`python -m keep_or_sell` after `pip install -r requirements.txt`.

To run the exact code of a release, use its tag: download **Source code
(zip)** from that release's page, or run
`git clone --branch v0.2.6 https://github.com/ErlandssonA/Keep-or-Sell.git`
(replace `v0.2.6` with the release you want).

Where things live in `keep_or_sell/`:

| Path | What it does |
| --- | --- |
| `vision/` | Finds items in a screenshot: grid lines, text, icon matching |
| `advisor/` | Decides keep or sell: quest and hideout needs, ammo, flea fees |
| `memory.py` | Lines up scans and remembers what was seen |
| `gamedata.py`, `tracker.py` | tarkov.dev data, removed quests and TarkovTracker progress |
| `app.py`, `ui/` | The window, the overlay and the background work |
| `storage.py` | Settings and everything else kept on disk |
| `win32.py` | Hotkey, click-through overlay and DPI setup |
| `update.py` | One-click updates from GitHub Releases |

The list of removed quests is made outside the app, by
`.github/scripts/removed_quests.py`.

Run the tests with `python -m unittest discover -s tests`, and lint with
`ruff check .` and `ruff format --check .`. GitHub runs the same checks on
every pull request, and `main` only takes changes through a pull request
that passes them. Want to help? Read [CONTRIBUTING.md](CONTRIBUTING.md) first.

To release, push a tag like `v1.2.3` on `main`. The release workflow tests,
builds and self-tests the app (`KeepOrSell.exe --selftest`), then drafts the
release for you to [check and publish](CONTRIBUTING.md#releases).

## Bugs and ideas

Found a bug, a wrong mark or a crash? Press **Report a bug** in the app. Have an
idea, or does the app not start? Please
[open an issue](https://github.com/ErlandssonA/Keep-or-Sell/issues/new/choose). Check the
[open issues](https://github.com/ErlandssonA/Keep-or-Sell/issues) first, in
case someone already reported it.

Found a security problem? Please report it privately instead, as
[SECURITY.md](SECURITY.md) explains.

## Credits

- Inspired by [RatScanner](https://github.com/RatScanner/RatScanner); the item
  background colors follow [RatStash](https://github.com/RatScanner/RatStash).
- Item data, prices and icons: [tarkov.dev](https://tarkov.dev).
- Removed quests: the
  [Escape from Tarkov Wiki](https://escapefromtarkov.fandom.com) contributors,
  licensed [CC BY-NC-SA](https://www.fandom.com/licensing).
- Quest and hideout progress: [TarkovTracker](https://tarkovtracker.org).
- Offline text reading: [RapidOCR](https://github.com/RapidAI/RapidOCR).

Escape from Tarkov and its item images are trademarks and property of
Battlestate Games Limited.

## License

[MIT](LICENSE). Use, change and share it freely; it comes with no warranty.
