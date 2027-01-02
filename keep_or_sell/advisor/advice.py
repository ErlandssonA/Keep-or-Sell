"""The verdict for one scanned item."""

from dataclasses import dataclass, field
from enum import StrEnum

from .needs import Need


class Action(StrEnum):
    KEEP = "KEEP"  # a quest, hideout upgrade, good ammo or a later flea sale
    FLEA = "FLEA"
    TRADER = "TRADER"
    NONE = "NONE"  # nobody buys it
    MONEY = "MONEY"  # roubles, dollars and euros


@dataclass
class Advice:
    item_id: str
    name: str
    short: str
    action: Action
    where: str = ""  # trader name, "Flea", or why the item is kept
    price: int = 0  # best value of the item or whole stack, in roubles after fees
    per_slot: int = 0
    trader: str = ""  # best trader
    trader_price: int = 0  # for the whole stack, like flea_net
    flea_net: int = 0  # 0 while the player can't use the flea for it
    # what the item is needed for; empty if this copy is kept for another reason
    needs: list[Need] = field(default_factory=list)
    fir: bool | None = None
    pen: int = 0  # penetration, for ammo
    ammo_rank: str = ""  # e.g. "#2/9" within its caliber
    flea_level: int = 0  # kept until this level unlocks it on the flea
    requires_fir: bool = False  # kept for a need that asks for found in raid
    count: int = 1  # stack size
    spare: int = 0  # how many of a stack kept for a need are more than it asks for
    # units that fill needs: those that ask for found in raid, and others
    filled: tuple[int, int] = (0, 0)
    # units kept in other parts of the stash, if those fill what this copy could
    elsewhere: int = 0
