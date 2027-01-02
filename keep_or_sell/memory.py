"""Remembers what earlier scans saw, so needs count across the whole stash.

A scan shows about 14 rows. It is lined up with the remembered ones by items
found in both: the same item in the same column, all moved by the same number
of rows. The scrollbar is only a rough hint. It rules out wrong matches and
tells parts that can't overlap, but never places a scan.

Telling a player to sell something they need is the costly mistake, so a
remembered item only counts against others while that is certain: it was
identified by its name, was kept for a need, and was there when its place was
last on screen. In all other cases the advice is that of a single scan.
"""

from dataclasses import dataclass, field
from math import ceil, floor

MAX_AGE = 30 * 60  # seconds after which an item is forgotten
MIN_MATCHES = 3  # different items that must line up
CONFLICT_SHARE = 0.5  # conflicts allowed per item that lines up
CONFLICTS = 4  # with at least this many and no match, the stash was rearranged
# The scrollbar says a little too few rows: 8% in a stash of 72, less in
# smaller ones. Moving d rows by it means d to d * STRETCH, give or take SLACK.
STRETCH, SLACK = 1.25, 1.5
SAME_SCREEN = 3  # pixels the stash may shift or its scrollbar grow


@dataclass
class _Item:
    item_id: str
    row: int
    col: int
    w: int
    h: int
    named: bool  # identified by its name; others can be wrong
    seen: float
    fir: bool | None = None
    kept: tuple[int, int] = (0, 0)  # see Advice.filled
    there: bool = True  # False if not found again, or if only a name was seen

    @property
    def counts(self) -> bool:
        return self.there and self.named

    def same(self, other: "_Item", offset: int) -> bool:
        """Whether this is the other item, once that is moved down offset rows."""
        return (self.item_id, self.row, self.col, self.w, self.h) == (
            other.item_id,
            other.row + offset,
            other.col,
            other.w,
            other.h,
        )

    def overlaps(self, other: "_Item", offset: int) -> bool:
        row = other.row + offset
        return (
            self.row < row + other.h
            and row < self.row + self.h
            and self.col < other.col + other.w
            and other.col < self.col + self.w
        )

    def within(self, first: float, last: float) -> bool:
        """Whether any of it is between these rows."""
        return self.row < last and self.row + self.h > first


@dataclass
class _Part:
    """Scans that line up. How its rows relate to another part's is unknown."""

    items: list[_Item] = field(default_factory=list)
    # row the top of a scan was at -> what the scrollbar said
    views: dict[float, float] = field(default_factory=dict)

    def window(self, stash) -> tuple[float, float]:
        """The lowest and highest row the top of the screen can be at."""
        row, moved = min(
            ((row, stash.scroll - scroll) for row, scroll in self.views.items()),
            key=lambda view: abs(view[1]),
        )
        moves = moved, moved * STRETCH
        return row + min(moves) - SLACK, row + max(moves) + SLACK


class Memory:
    def __init__(self):
        self.parts: list[_Part] = []
        self.screen: tuple[int, int] | None = None  # see Stash.left
        self.lined_up = True  # False if the last stash scan could not be used

    def __len__(self) -> int:
        """How many items count for other scans."""
        return sum(i.counts for p in self.parts for i in p.items)

    def advise(self, advisor, dets: list, stash, now: float) -> list:
        """The advisor's advice for a scan, which is then remembered.

        stash is the part of the stash on screen, None if that is uncertain.
        now is a clock in seconds.
        """
        scanned, counts = [(d.item_id, d.fir) for d in dets], [d.count for d in dets]
        items = self._add(dets, stash, now) if stash else None
        self.lined_up = not stash or items is not None
        if items is None:
            return advisor.advise(scanned, counts)
        on_screen = {id(i) for i in items}
        elsewhere: dict[str, tuple[int, int]] = {}
        for i in (i for p in self.parts for i in p.items):
            if i.counts and id(i) not in on_screen:
                fir, other = elsewhere.get(i.item_id, (0, 0))
                # one that may not be found in raid doesn't fill that need
                fir += i.kept[0] if i.fir else 0
                elsewhere[i.item_id] = fir, other + i.kept[1]
        advice = advisor.advise(scanned, counts, [i.kept for i in items], elsewhere)
        for i, a in zip(items, advice):
            i.kept = a.filled
        return advice

    def _add(self, dets: list, stash, now: float) -> list[_Item] | None:
        """Remember a scan and return its items, or None if it can't be used."""
        for p in self.parts:
            p.items = [i for i in p.items if now - i.seen <= MAX_AGE]
        self.parts = [p for p in self.parts if p.items]
        screen = stash.left, stash.thumb
        if self.screen and any(
            abs(a - b) > SAME_SCREEN for a, b in zip(screen, self.screen)
        ):
            self.parts = []
        if not self.parts:
            self.screen = screen

        def cells(pixels: float) -> int:
            return round(pixels / stash.cell)

        items = [
            _Item(
                d.item_id,
                cells(d.y - stash.first),
                cells(d.x - stash.left),
                cells(d.w),
                cells(d.h),
                d.by_name,
                now,
                d.fir,
            )
            for d in dets
        ]
        names = [
            _Item(item_id, stash.rows, col, w, h, True, now, there=False)
            for item_id, col, w, h in stash.cut
        ]

        placed = []  # (part, the row in it that the scan's row 0 is)
        unsure = []  # items that may be on screen, in parts it doesn't line up with
        for p in self.parts:
            low, high = p.window(stash)
            near = [i for i in p.items if i.within(low, high + stash.height)]
            if not near:
                continue  # too far apart to share a row
            offsets = range(ceil(low - stash.above), floor(high - stash.above) + 1)
            offset, rearranged = _line_up(items, names, near, offsets)
            if rearranged:
                self.parts, placed, unsure = [], [], []
                break
            if offset is None:
                unsure += near
            else:
                placed.append((p, offset))
        for i in unsure:
            i.there = False  # it could be counted twice, or be gone
        if unsure and not placed:
            return None
        part, offset = placed[0] if placed else (_Part(), 0)
        if not placed:
            self.parts.append(part)
        for p, its_offset in placed[1:]:  # the scan shows how these connect
            move = offset - its_offset
            for i in p.items:
                i.row += move
            part.items += [
                i for i in p.items if not any(i.overlaps(o, 0) for o in part.items)
            ]
            part.views |= {row + move: scroll for row, scroll in p.views.items()}
            self.parts.remove(p)

        for i in (*items, *names):
            i.row += offset
        rest = []
        for old in part.items:
            new = next((i for i in items if i.same(old, 0)), None)
            if new:
                new.kept = old.kept
            elif not any(i.overlaps(old, 0) for i in items):
                if old.row >= offset and old.row + old.h <= offset + stash.rows:
                    old.there = False  # sold or moved, or just not recognized
                rest.append(old)
        names = [i for i in names if not any(i.overlaps(o, 0) for o in rest)]
        part.items = [*rest, *items, *names]
        part.views[offset + stash.above] = stash.scroll
        return items


def _line_up(
    items: list[_Item], names: list[_Item], known: list[_Item], offsets: range
) -> tuple[int | None, bool]:
    """The one offset that puts a scan on known items, or None.

    Also whether the scan shows that the known items were rearranged.
    """
    items = [i for i in items if i.named]
    known = [i for i in known if i.named]
    found = []  # (different items that line up, all that do, conflicts, offset)
    for offset in offsets:
        cells, ids, conflicts = set(), set(), 0
        for new in (*items, *names):
            over = [old for old in known if old.overlaps(new, offset)]
            if any(old.same(new, offset) for old in over):
                # a name in the cut off row can stand for several items
                cells.add((new.row, new.col + new.w))
                ids.add(new.item_id)
            elif new.there and over:
                conflicts += 1
        found.append((min(len(ids), len(cells)), len(cells), conflicts, offset))
    rearranged = all(
        conflicts >= CONFLICTS and conflicts > cells for _, cells, conflicts, _ in found
    )
    found.sort(reverse=True)
    score, cells, conflicts, offset = found[0]
    rivals = [f[0] for f in found[1:] if f[1] >= f[2]]
    if (
        score < MIN_MATCHES
        or conflicts > cells * CONFLICT_SHARE
        or any(rival * 2 > score for rival in rivals)
    ):
        return None, rearranged
    return offset, False
