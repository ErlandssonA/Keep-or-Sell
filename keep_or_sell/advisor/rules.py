"""Decide per item: keep it, sell it to a trader, or sell it on the flea.

For each item the first rule that applies wins:

1. Money is money.
2. Keep it if an open quest or hideout upgrade still needs it.
3. Keep good ammo for its caliber (see ammo.py).
4. Keep it if it unlocks on the flea within a few levels and the flea
   pays enough more to be worth the wait.
5. Sell on the flea if it pays clearly more than the best trader.
6. Otherwise sell to the best trader, or on the flea if no trader buys it.
"""

from collections import defaultdict

from .advice import Action, Advice
from .ammo import KEEP_SHARE, ammo_table, round_of, worth_keeping
from .fees import flea_fee
from .labels import need_summary, short_rub
from .needs import MAX_LEVEL, MONEY, collect_needs, has_fee_cut

FLEA_WAIT_LEVELS = 3  # hold an item for the flea if it unlocks this soon
FLEA_MIN_SHARE = 0.1  # the flea must also beat the trader by this share


class Advisor:
    """Advice for scanned items, given game data, progress and settings.

    progress is TarkovTracker's progress document, or None to treat every
    quest and hideout level as open. Its player level and hideout override
    the player_level and intel_center_3 settings. Loyalty levels come from it
    too, if it has any, or else are the highest the player's level allows.
    """

    def __init__(
        self, game, progress: dict | None = None, settings: dict | None = None
    ):
        s = settings or {}
        self.game = game
        self.needs = collect_needs(
            game, progress, int(s.get("quest_max_level", MAX_LEVEL))
        )
        self.level = int(
            (progress or {}).get("playerLevel") or s.get("player_level", 15)
        )
        self.trader_levels = {
            t["id"]: t["level"]
            for t in (progress or {}).get("tradersProgress") or []
            if isinstance(t.get("level"), int)
        }
        self.flea_min_gain = int(s.get("flea_min_gain", 5000))
        mode = s.get("ammo_keep")
        mode = mode if isinstance(mode, str) else "good"
        self.ammo_share = KEEP_SHARE.get(mode, KEEP_SHARE["good"])
        self.ammo = ammo_table(game.items)
        flea = game.flea
        self.flea_on = flea.get("enabled", True)
        self.flea_level = flea.get("minPlayerLevel", 15)
        self.offer_rate = flea.get("sellOfferFeeRate", 0.05)
        self.sale_rate = flea.get("sellRequirementFeeRate", 0.05)
        self.intel3 = (
            has_fee_cut(game.stations, progress)
            if progress
            else bool(s.get("intel_center_3", False))
        )
        excluded = set(s.get("excluded_traders", []))
        self.traders = {
            tid: name for tid, name in game.traders.items() if name not in excluded
        }

    def price(self, item: dict) -> tuple[str, int, int, int]:
        """(best trader, its price, flea price after fee, level the flea needs).

        Prices are for one unit; the fee grows evenly with the size of a stack.
        The flea price is given even while the player's level is too low,
        so the advice can weigh waiting for it.
        """
        trader, trader_price = "", 0
        for offer in item.get("sellToTrader") or []:
            name = self.traders.get(offer["trader"])
            pays = round(offer["priceRUB"] * self._rate(offer))
            if name and pays > trader_price:
                trader, trader_price = name, pays
        flea_net = 0
        # the lower one: with few offers, the cheapest left can ask far too much
        known = filter(None, (item.get("lastLowPrice"), item.get("avg24hPrice")))
        listing = min(known, default=0)
        if self.flea_on and listing and "noFlea" not in item["types"]:
            base = item.get("basePrice") or 0
            fee = flea_fee(listing, base, self.offer_rate, self.sale_rate, self.intel3)
            flea_net = listing - fee
        level = max(self.flea_level, item.get("minLevelForFlea") or 0)
        return trader, trader_price, flea_net, level

    def _rate(self, offer: dict) -> float:
        """What the trader pays this player, compared to loyalty level 1."""
        # TarkovTracker leaves out traders at level 1, once it has any
        known = self.trader_levels.get(offer["trader"], 1 if self.trader_levels else 0)
        return max(
            (
                rate
                for level, player_level, rate in offer.get("rates") or []
                if (level <= known if known else player_level <= self.level)
            ),
            default=1,
        )

    def advise(
        self,
        scanned: list[tuple[str, bool | None]],
        counts: list[int] | None = None,
        kept: list[tuple[int, int]] | None = None,
        elsewhere: dict[str, tuple[int, int]] | None = None,
    ) -> list[Advice]:
        """Advice per scanned (item id, found in raid), in scan order.

        counts has the stack sizes, 1 each if None. A stack is sold as a whole,
        so its full value decides. Each unit uses up one unit of an open need,
        so the third copy of an item a quest needs twice is free to sell. A
        stack that is only partly needed is kept. A copy that is surely not
        found in raid only fills needs that don't ask for found in raid, and
        one that may be is used after those that surely are.

        The rest is about earlier scans, in units like Advice.filled: kept has
        what each copy was kept for then, elsewhere what copies of an item that
        are not on screen are kept for. Those leave less for new copies, but a
        copy that was kept stays kept unless others on screen take its place.
        """
        kept = kept or [(0, 0)] * len(scanned)
        elsewhere = elsewhere or {}
        left_fir: dict[str, int] = defaultdict(int)
        left_any: dict[str, int] = defaultdict(int)
        for item_id, needs in self.needs.items():
            for n in needs:
                (left_fir if n.fir else left_any)[item_id] += n.count

        out: list[Advice | None] = [None] * len(scanned)
        # unsure copies last: one that surely is found in raid goes first
        for n in sorted(
            range(len(scanned)), key=lambda n: (scanned[n][1] is None, not any(kept[n]))
        ):
            item_id, fir = scanned[n]
            item = self.game.items[item_id]
            count = counts[n] if counts else 1
            trader, trader_price, flea_net, flea_level = self.price(item)
            trader_price, flea_net = trader_price * count, flea_net * count
            usable_flea = flea_net if self.level >= flea_level else 0
            best = max(trader_price, usable_flea)
            a = Advice(
                item_id,
                item["name"],
                item["shortName"],
                Action.NONE,
                price=best,
                per_slot=best // _slots(item),
                trader=trader,
                trader_price=trader_price,
                flea_net=usable_flea,
                needs=self.needs.get(item_id, []),
                fir=fir,
                count=count,
            )
            r = round_of(self.ammo, item)
            if r:
                a.pen, a.ammo_rank = r.pen, r.rank_text

            need_fir = left_fir[item_id] if fir is not False else 0
            need_any = left_any[item_id]
            other_fir, other_any = elsewhere.get(item_id, (0, 0))
            was_fir, was_any = kept[n]
            for_fir = min(count, max(need_fir - other_fir, min(was_fir, need_fir)))
            for_any = min(
                count - for_fir, max(need_any - other_any, min(was_any, need_any))
            )
            if (need_fir or need_any) and not (for_fir or for_any):
                a.elsewhere = other_any + (other_fir if fir is not False else 0)
            if item_id in MONEY:
                a.action = Action.MONEY
            elif for_fir or for_any:
                if fir:  # an unsure one may not count, so others are kept too
                    left_fir[item_id] -= for_fir
                left_any[item_id] -= for_any
                a.action, a.where = Action.KEEP, need_summary(a.needs)
                a.requires_fir = for_fir > 0
                a.spare = count - for_fir - for_any
                a.filled = (for_fir, for_any)
            elif r and worth_keeping(r, self.ammo_share):
                a.action = Action.KEEP
                a.needs = []  # other copies fill those
                a.where = (
                    f"Good ammo: pen {r.pen}, {r.rank_text} of {r.caliber}"
                    f" (best {r.best})"
                )
            elif self._worth_waiting(flea_net, usable_flea, flea_level, trader_price):
                a.action, a.price, a.flea_level = Action.KEEP, flea_net, flea_level
                a.per_slot = flea_net // _slots(item)
                a.needs = []
                a.where = (
                    f"Flea at level {flea_level}: {short_rub(flea_net)} ₽"
                    f" (+{short_rub(flea_net - trader_price)} vs {trader or 'no trader'})"
                )
            elif usable_flea > 0 and self._flea_pays(
                usable_flea - trader_price, trader_price, 1
            ):
                a.action, a.where, a.price = Action.FLEA, "Flea", usable_flea
            elif trader_price > 0:
                a.action, a.where, a.price = Action.TRADER, trader, trader_price
            elif usable_flea > 0:
                a.action, a.where, a.price = Action.FLEA, "Flea", usable_flea
            out[n] = a
        return out

    def _flea_pays(self, gain: int, trader_price: int, levels: int) -> bool:
        """Whether the flea's gain over the trader is worth it.

        Waiting must earn the minimum gain again for every level to go.
        """
        return gain >= max(self.flea_min_gain * levels, trader_price * FLEA_MIN_SHARE)

    def _worth_waiting(self, flea_net, usable_flea, flea_level, trader_price) -> bool:
        """Whether to hold an item until the player's level unlocks its flea sale."""
        if not flea_net or usable_flea:
            return False  # no flea price, or already sellable there
        levels = flea_level - self.level
        return 0 < levels <= FLEA_WAIT_LEVELS and self._flea_pays(
            flea_net - trader_price, trader_price, levels
        )


def _slots(item: dict) -> int:
    return (item.get("width") or 1) * (item.get("height") or 1)
