"""Screen reading: find every item in a screenshot of the stash.

grid finds the inventory grids, text reads the labels the game prints on
items, icons and matcher compare icons, and scanner ties them together.
stash tells which part of the stash a screenshot shows.
"""

from .grid import S, find_grids, scale_for, stash_only
from .icons import IconIndex, compose_icon
from .scanner import Detection, learn_from, scan
from .stash import Stash, read_stash
from .text import load_reader, norm_name

__all__ = [
    "Detection",
    "IconIndex",
    "S",
    "Stash",
    "compose_icon",
    "find_grids",
    "learn_from",
    "load_reader",
    "norm_name",
    "read_stash",
    "scale_for",
    "scan",
    "stash_only",
]
