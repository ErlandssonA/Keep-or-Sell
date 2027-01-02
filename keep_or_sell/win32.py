"""The few Windows APIs the app needs, through ctypes.

All of it is ordinary desktop-app behavior: a global hotkey registered with
RegisterHotKey (the same mechanism Discord and OBS use), a window style
that lets mouse clicks pass through the overlay, which monitor has the focused
window, and DPI awareness. Nothing here touches the game's process, memory,
files or input.
"""

import ctypes
import os
import threading
import tkinter as tk

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
VK_F1 = 0x70
WM_QUIT, WM_HOTKEY = 0x0012, 0x0312
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x20  # clicks go to the window below
WS_EX_TOOLWINDOW = 0x80  # no taskbar button
WS_EX_LAYERED = 0x80000  # required for WS_EX_TRANSPARENT to take effect
WS_EX_NOACTIVATE = 0x8000000  # never takes focus from the game
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19  # Windows 10 before 20H1
DWMWA_CAPTION_COLOR = 35  # Windows 11 only


def parse_hotkey(text: str) -> tuple[int, int]:
    """'Ctrl+Shift+F8' -> (modifier flags, virtual key code).

    Raises ValueError with a message fit for the user.
    """
    mods, vk = 0, 0
    for part in text.replace(" ", "").upper().split("+"):
        if part in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif part == "ALT":
            mods |= MOD_ALT
        elif part == "SHIFT":
            mods |= MOD_SHIFT
        elif part.startswith("F") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            vk = VK_F1 + int(part[1:]) - 1
        elif len(part) == 1 and part.isalnum():
            vk = ord(part)  # letters and digits are their own key codes
        else:
            raise ValueError(f"unknown key: {part}")
    if not vk:
        raise ValueError("no key given")
    return mods, vk


class Hotkey(threading.Thread):
    """A global hotkey that also works while the game has focus.

    RegisterHotKey posts WM_HOTKEY to the registering thread, so this thread
    runs its own message loop. on_press runs on this thread, not Tk's.
    """

    def __init__(self, text: str, on_press):
        super().__init__(daemon=True)
        self.mods, self.vk = parse_hotkey(text)
        self.on_press = on_press
        self.thread_id = 0
        self.ready = threading.Event()  # set once registration was tried
        self.failed = False  # another app holds the key

    def run(self):
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, 1, self.mods | MOD_NOREPEAT, self.vk):
            self.failed = True
            self.ready.set()
            return
        self.ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                self.on_press()
        user32.UnregisterHotKey(None, 1)

    def stop(self):
        if self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)


def _frame(win: tk.Misc) -> int:
    """The native window Tk wraps around a toplevel's client area."""
    get_parent = ctypes.windll.user32.GetParent
    get_parent.argtypes = [ctypes.c_void_p]
    get_parent.restype = ctypes.c_void_p
    win.update_idletasks()  # the native window must exist first
    return get_parent(win.winfo_id())


def click_through(win: tk.Toplevel):
    """Make a window ignore the mouse and focus, so the game keeps both."""
    user32 = ctypes.windll.user32
    hwnd = _frame(win)
    # The pointer-sized variants only exist in 64-bit user32.
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        get_style, set_style = user32.GetWindowLongPtrW, user32.SetWindowLongPtrW
        long_ptr = ctypes.c_ssize_t
    else:
        get_style, set_style = user32.GetWindowLongW, user32.SetWindowLongW
        long_ptr = ctypes.c_int
    get_style.argtypes = [ctypes.c_void_p, ctypes.c_int]
    get_style.restype = long_ptr
    set_style.argtypes = [ctypes.c_void_p, ctypes.c_int, long_ptr]
    set_style.restype = long_ptr
    style = get_style(hwnd, GWL_EXSTYLE)
    style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    set_style(hwnd, GWL_EXSTYLE, style)


def dark_title_bar(win: tk.Misc, color: str):
    """Give a window a dark title bar, in color where Windows 11 allows it.

    Versions without these attributes ignore them and keep the light bar.
    """
    hwnd = _frame(win)
    set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
    set_attribute.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_uint,
    ]
    set_attribute.restype = ctypes.c_long  # HRESULT; unknown attributes just fail

    def set_int(attribute: int, value: int) -> bool:
        v = ctypes.c_int(value)
        return set_attribute(hwnd, attribute, ctypes.byref(v), ctypes.sizeof(v)) == 0

    if not set_int(DWMWA_USE_IMMERSIVE_DARK_MODE, 1):
        set_int(DWMWA_USE_IMMERSIVE_DARK_MODE_OLD, 1)
    r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    set_int(DWMWA_CAPTION_COLOR, b << 16 | g << 8 | r)  # COLORREF is 0x00BBGGRR


Rect = tuple[int, int, int, int]  # left, top, right, bottom in screen pixels


def pick_monitor(monitors: list[Rect], focused: int, ours: bool) -> Rect:
    """The monitor to scan: the one with the focused window, normally the game.

    monitors has the main one first, focused is an index in it. ours means
    the app itself has the focus, as after clicking its scan button. The game
    is then on another monitor, if there is one.
    """
    if ours and len(monitors) > 1:
        # shortcut: with 3 or more this can be the wrong one; focusing the
        # game always works. Remember its monitor if people run into this.
        return next(m for i, m in enumerate(monitors) if i != focused)
    return monitors[focused]


def game_monitor() -> Rect:
    """pick_monitor for the windows and monitors as they are now."""
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR

    found: list[tuple[int, Rect]] = []

    @ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )
    def add(handle, _dc, rect, _data):
        r = rect.contents
        found.append((handle, (r.left, r.top, r.right, r.bottom)))
        return True

    user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.LPARAM,
    ]
    if not user32.EnumDisplayMonitors(None, None, add, 0) or not found:
        raise OSError("Windows lists no monitors")
    found.sort(key=lambda m: m[1][:2] != (0, 0))  # the main one is at 0, 0

    window = user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
    main_if_none = 1  # MONITOR_DEFAULTTOPRIMARY
    handle = user32.MonitorFromWindow(window, main_if_none)
    focused = next((i for i, m in enumerate(found) if m[0] == handle), 0)
    return pick_monitor([m[1] for m in found], focused, pid.value == os.getpid())


def setup_process():
    """Own taskbar identity and real-pixel DPI; call before creating windows.

    Without DPI awareness, Windows scales the screenshot and the overlay on
    high-DPI screens and both stop lining up with the game.
    """
    # own taskbar entry and icon, also when run as pythonw from source
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KeepOrSell")
    try:
        per_monitor = 2
        if ctypes.windll.shcore.SetProcessDpiAwareness(per_monitor) != 0:
            ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):  # Windows before 8.1 has no shcore
        ctypes.windll.user32.SetProcessDPIAware()
