"""A window nobody sees, so that OBS can record the engineer's voice on a track of its own.

OBS records the sound of one program by finding a window of that program, and it only takes ordinary, visible ones. StintRadio has no
window. This gives it one: a single fully see-through pixel far outside every screen, that never takes the focus or the mouse and has no
button in the taskbar.
"""
from __future__ import annotations

import ctypes
import sys
import threading
from ctypes import wintypes

CLASS, TITLE = "KerbApexVoice", "KerbApex engineer"
WS_POPUP, WS_VISIBLE = 0x80000000, 0x10000000
EX_LAYERED, EX_TRANSPARENT, EX_NOACTIVATE = 0x00080000, 0x00000020, 0x08000000
OFF_SCREEN = -32000
_started = threading.Event()


def ex_style() -> int:
    """Never a "tool window": OBS skips those."""
    return EX_LAYERED | EX_TRANSPARENT | EX_NOACTIVATE


def _run() -> None:
    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32")
    result = ctypes.c_ssize_t
    proc_type = ctypes.WINFUNCTYPE(result, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WndClass(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("proc", proc_type), ("cls_extra", ctypes.c_int), ("wnd_extra", ctypes.c_int), ("instance", wintypes.HINSTANCE),
                    ("icon", wintypes.HICON), ("cursor", wintypes.HANDLE), ("background", wintypes.HBRUSH), ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]

    u.DefWindowProcW.argtypes, u.DefWindowProcW.restype = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], result
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    u.CreateWindowExW.restype = wintypes.HWND
    u.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
    k.GetModuleHandleW.argtypes, k.GetModuleHandleW.restype = [wintypes.LPCWSTR], wintypes.HMODULE
    proc = proc_type(lambda h, m, w, l: u.DefWindowProcW(h, m, w, l))
    inst = k.GetModuleHandleW(None)
    u.RegisterClassW(ctypes.byref(WndClass(0, proc, 0, 0, inst, None, None, None, None, CLASS)))
    owner = u.CreateWindowExW(0, CLASS, "", WS_POPUP, 0, 0, 0, 0, None, None, inst, None)          # hidden; a window with an owner has no taskbar button
    hwnd = u.CreateWindowExW(ex_style(), CLASS, TITLE, WS_POPUP | WS_VISIBLE, OFF_SCREEN, OFF_SCREEN, 1, 1, owner, None, inst, None)
    if hwnd:
        u.SetLayeredWindowAttributes(hwnd, 0, 0, 2)                                                   # fully see-through
        _started.set()
    msg = wintypes.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        u.TranslateMessage(ctypes.byref(msg))
        u.DispatchMessageW(ctypes.byref(msg))


def start(wait: float = 0.0) -> bool:
    """Open it in the background. Never an error: without it only the separate track is missing."""
    if sys.platform != "win32":
        return False

    def go() -> None:
        try:
            _run()
        except Exception:                                         # noqa: BLE001
            pass
    if not _started.is_set():
        threading.Thread(target=go, daemon=True, name="voice-window").start()
    return _started.wait(wait) if wait else True


def is_open() -> bool:
    """A StintRadio with this window is running."""
    if sys.platform != "win32":
        return False
    u = ctypes.WinDLL("user32")
    u.FindWindowW.argtypes, u.FindWindowW.restype = [wintypes.LPCWSTR, wintypes.LPCWSTR], wintypes.HWND
    return bool(u.FindWindowW(CLASS, TITLE))
