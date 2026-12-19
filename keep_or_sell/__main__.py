import sys

# Before any import, so other systems get this message, not an import error.
if sys.platform != "win32":  # like the game: the hotkey and overlay need Windows
    sys.exit("Keep or Sell runs on Windows only, like Escape from Tarkov.")

from .app import main

main()
