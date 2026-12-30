"""Ask Windows for normal speed while somebody is waiting.

Windows runs programs without a window in an "efficiency mode", which made sorting the first jobs
about six times slower. The priority stays normal, so other programs are not pushed aside.
"""

from __future__ import annotations

import ctypes
import sys


def normal_speed() -> bool:
    """Opt this process out of the efficiency mode. Does nothing on other systems."""
    if sys.platform != "win32":
        return False
    from ctypes import wintypes

    class Throttling(ctypes.Structure):  # PROCESS_POWER_THROTTLING_STATE
        _fields_ = (("version", wintypes.ULONG), ("control", wintypes.ULONG), ("state", wintypes.ULONG))

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.SetProcessInformation.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    wish = Throttling(1, 1, 0)  # version 1; I decide about the execution speed; do not slow it down
    return bool(kernel.SetProcessInformation(kernel.GetCurrentProcess(), 4, ctypes.byref(wish), 12))
