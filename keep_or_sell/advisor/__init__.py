"""What to do with each item: keep it, or sell it to a trader or on the flea.

needs collects what quests and the hideout still ask for, ammo ranks rounds
within their caliber, fees prices the flea, rules decides, and labels turns
a decision into short text.
"""

from .advice import Action, Advice
from .fees import flea_fee
from .labels import label, need_summary, rub, short_rub
from .needs import MAX_LEVEL, Need, collect_needs, unlock_levels
from .rules import FLEA_WAIT_LEVELS, Advisor

__all__ = [
    "FLEA_WAIT_LEVELS",
    "MAX_LEVEL",
    "Action",
    "Advice",
    "Advisor",
    "Need",
    "collect_needs",
    "flea_fee",
    "label",
    "need_summary",
    "rub",
    "short_rub",
    "unlock_levels",
]
