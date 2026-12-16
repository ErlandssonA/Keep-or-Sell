# Tarkov Inventory Helper

Scans your whole Escape from Tarkov stash or inventory from a screenshot and
tells you, per item:

- **Keep** - a quest or hideout upgrade still needs it (with what and how many)
- **Sell to a trader** - which trader pays the most
- **Sell on the flea** - when the flea pays clearly more after the listing fee

It works like [RatScanner](https://github.com/RatScanner/RatScanner)'s icon
scan, but for every item on screen at once instead of the one under the cursor,
and it also reads each item's short name. Only the stash (the right side of the
Character or Trader screen) is scanned, not your gear or a trader's showcase.
Results show as a click-through overlay on top of the game plus a sortable list
with totals per trader.

## Does not touch the game

The app never opens, reads, writes or injects into the game process, never
reads game files or memory, and never sends keys or clicks to the game. It
only:

- takes a normal screenshot of your screen (like Print Screen),
- registers a global hotkey (like Discord or OBS do),
- draws its own separate, click-through window on top (like RatScanner's
  tooltip or the Discord overlay).

That is the same approach as RatScanner. No third-party tool can be promised
100% safe by anyone but Battlestate Games, but this one stays outside the game.

## Setup (Windows 11)

1. Download `TarkovInvHelper-windows.zip` from the latest
   [release](https://github.com/ErlandssonA/Tarkov-Inv-Helper/releases/latest).
2. Extract it somewhere permanent (e.g. `C:\Games\TarkovInvHelper`) and run
   `TarkovInvHelper.exe`. Windows may warn about an unknown app because the exe
   is not signed: click **More info**, then **Run anyway**.
3. The first start downloads prices and item icons from tarkov.dev (about
   60 MB, once).
4. In Tarkov, set **Display mode: Borderless** (the overlay can not draw over
   exclusive fullscreen).

To update, download the new release and replace the folder. Settings and the
icon cache live in `%LOCALAPPDATA%\TarkovInvHelper` and are kept.

Running from source instead: install Python 3.11 or newer from
[python.org](https://www.python.org/downloads/) (tick **Add python.exe to
PATH**) and double-click `run.bat`.

## Use

1. Open your stash on the **Character** screen or on a trader's **Sell**
   screen. Scan the Character screen once first: there the game shows item
   names, and the app saves how each found item looks in your game. Trader
   screens show prices instead of names, and the app uses those saved icons
   plus the price to recognize items there.
2. Press **F8**. After 1-3 seconds every recognized item gets a colored frame:
   - amber: keep, with the quest or hideout level that needs it, or the level
     at which you can sell it on the flea
   - green: sell to the trader shown
   - blue: sell on the flea market
   - gray: nobody buys it
3. Press **F8** again to hide the overlay. Scroll the stash and repeat.

The app window lists the same items grouped, with value each, total, value per
slot and what needs them. The line above the list shows how much you get per
trader.

## Settings

- **Mode**: PvP or PvE prices and quests. Pick the mode you play.
- **TarkovTracker token** (recommended): with a token the app knows which
  quests and hideout levels you already finished, your level and faction, so
  "keep" only shows what you still need. Create a token on
  [tarkovtracker.org](https://tarkovtracker.org) under Settings with permission
  to read your progress. Use the token for the game mode you play. Without a
  token, every quest and hideout level counts as still open.
- **Hotkey**: e.g. `F8`, `Ctrl+F9`, `Alt+Shift+S`.
- **Level**: your level when no token is set. Flea opens at 15.
- **Keep ammo**: which rounds (and ammo packs of them) are always kept. Ammo is
  judged within its own caliber, since a good pistol round has far less
  penetration than a good rifle round. A round is kept when its penetration is
  at least a share of the best round of its caliber: **Best** 80%, **Good**
  65% (default), **Most** 50%. Anything with penetration 50 or more (beats
  class 5 armor) is kept in every caliber; flares and grenades never count.
  **Off** turns it off. With Good: 9x19 keeps PBP and AP 6.3, 5.45 keeps PPBS,
  BS, BP and 7N40, 5.56 keeps SSA AP, M995, M855A1 and M856A1.
- **Flea only if it pays ₽ more**: the flea must beat the best trader by this
  much (and by at least 10%), since listing takes time.
- **Keep for quests up to level**: quests that unlock above this level (by
  their own level or any quest before them) are ignored, so items only they
  need are sold like anything else. 79 (default) keeps items for every quest.
  The endgame quests: **Collector** (Fence, Kappa, 44 rare found-in-raid
  items) and Ragman's Textile, Old Patterns, Special Offer and Antique
  Enthusiast unlock at 42; Skier's Fair Price at 45; Skier's Get a Foothold,
  Profit Retention, Safety Guarantee, A Life Lesson, Never Too Late To Learn,
  Profitable Venture and Fence's The Choice at 50. Set 41 to sell items for
  all of these, 49 to keep Collector items but sell for the level 50 quests.
  Hideout needs are always kept.

Prices refresh every 15 minutes, or with **Refresh prices**.

## How it decides

- Quest needs come from hand-over and plant objectives on tarkov.dev. "Hand
  over any of these 10 items" objectives never block a sale.
- Good ammo (see **Keep ammo**) is kept even when no quest needs it. The
  overlay shows its penetration and rank in its caliber, e.g. `Pen 30 #2/9`.
  Penetration comes from tarkov.dev.
- Each copy on screen fills one open need. If a quest needs 2 and you have 3,
  the third one is marked to sell.
- Found in raid: the app looks for the game's FIR checkmark. A copy that is
  clearly not FIR is not kept for needs that require FIR. When it is not sure,
  it keeps the item.
- Flea value = lowest current listing minus the listing fee (tarkov.dev's
  formula). Flea-banned items are never sent to the flea.
- Flea level: the flea opens at level 15 and many items need a higher level
  (20, 25, 30, 35 or 40, from tarkov.dev). If you reach an item's level within
  3 levels and the flea then pays more than the best trader by **Flea only if
  it pays ₽ more** for every level still to go (default: 5k for 1 level, 10k
  for 2, 15k for 3), the item is kept with `KEEP Flea`, `Lvl 25` and the price.
  Otherwise it goes to the trader now. Your level comes from TarkovTracker
  (keep it up to date there), or from **Level** without a token.

## Limits

- Values are per item. Ammo and other stacks show the price of one round.
- Assembled weapons usually are not recognized (their icon depends on the
  attachments). Unknown items are left unmarked.
- Items with the same short name and a similar icon (for example magazine
  variants) can be mixed up.
- On a trader's Sell screen, items the app has not seen on the Character
  screen yet are found only by price and a close icon match, so some are left
  unmarked until you scan the Character screen once.
- The game must be in English and on the main monitor.
- Only items on screen count. If a quest needs 2 and you have 2 more further
  down the stash, the scan still says keep for the ones it sees.

If a scan looks wrong, press **Save debug image**: it saves the screenshot and
what was detected to `%LOCALAPPDATA%\TarkovInvHelper\debug`. Logs are in
`%LOCALAPPDATA%\TarkovInvHelper\log.txt`.

## How it works

1. Screenshot of the main monitor, scaled to 1920x1080 inventory size.
2. Find inventory grids: grid lines are 1-2 px ridges at a 63 px pitch.
3. Keep only the stash: the rightmost grid that is 10 cells wide, plus
   containers opened on top of it.
4. Read the short name in each cell's top strip with an offline text reader
   ([RapidOCR](https://github.com/RapidAI/RapidOCR)). A name marks an item's
   top right cell.
5. Items cover the grid lines inside them, so missing lines give each item's
   size. For every free cell, items whose name was read there are compared by
   icon (template matching against tarkov.dev icons drawn like the game draws
   them) to pick the right variant. Without a name, only a strong icon match
   that also beats an empty cell counts.
6. Items found by name are cut out of the screenshot and saved to
   `%LOCALAPPDATA%\TarkovInvHelper\learned`, so later scans compare against
   your game's own icons.
7. On a trader's Sell screen the top left of each item shows the trader's price
   and the bottom right the stack size. Price divided by stack size is matched
   against tarkov.dev's trader prices (within 3%) to shortlist items, and the
   icon decides between them.
8. Prices, quests and hideout data come from the same tarkov.dev JSON API
   RatScanner uses; progress from the TarkovTracker API.

## Development

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt   # .venv\Scripts\pip on Windows
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m tarkov_inv_helper
```

On Linux the app runs for testing, but the global hotkey, click-through
overlay and transparency are Windows only.

### Releases

Push a version tag and GitHub Actions tests and builds the Windows app, then
publishes `TarkovInvHelper-windows.zip` as a release:

```
git tag v0.2.0
git push origin v0.2.0
```

The build is in `.github/workflows/release.yml` (PyInstaller, one folder).

## Credits

- Approach based on [RatScanner](https://github.com/RatScanner/RatScanner) and
  its vision library [RatEye](https://github.com/RatScanner/RatEye) (Elastic
  License 2.0). `tarkov_inv_helper/assets/cell.png` (grid cell texture) comes
  from RatEye, and the item background colors from
  [RatStash](https://github.com/RatScanner/RatStash).
- Item data, prices and icons: [tarkov.dev](https://tarkov.dev).
- Progress: [TarkovTracker](https://tarkovtracker.org).
