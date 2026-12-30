"""Career Buddy as a Windows app: a Start menu entry that opens the dashboard in its own window.

The entry runs this module without a console. It starts the dashboard, shows it in an Edge or Chrome
window without tabs or an address bar, and stops the dashboard again when that window is closed, so
nothing is left running. A second start brings the open window to the front.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

from career_buddy import config

NAME = "Career Buddy"
PORT = 8517  # always the same when it is free, because the browser keeps its settings per address
START_LIMIT = 120  # seconds; the first start after a restart reads everything from a cold disk
DRAW_LIMIT = 60  # seconds until the first page should be drawn; after that the window is shown as it is
WINDOWS = sys.platform == "win32"
_HIDDEN = {"creationflags": 0x08000000} if WINDOWS else {}  # CREATE_NO_WINDOW


class CannotOpen(Exception):
    """The app could not start. The message is for the person looking at the screen."""


# --- The Start menu entry ------------------------------------------------------------------------


def shortcut_path() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs" / f"{NAME}.lnk"


def _pythonw() -> Path:
    """The Python of this project that opens no console window."""
    return Path(sys.executable).with_name("pythonw.exe")


def install() -> Path:
    """Write the Start menu entry, which is what Windows search looks through."""
    if not WINDOWS:
        raise CannotOpen("The Start menu entry is for Windows. Use `buddy app open` here.")
    link = shortcut_path()
    link.parent.mkdir(parents=True, exist_ok=True)
    # The values travel as environment variables, so no path is ever read as PowerShell code.
    values = {
        "BUDDY_LINK": str(link),
        "BUDDY_TARGET": str(_pythonw()),
        "BUDDY_FOLDER": str(config.home()),
        "BUDDY_ICON": str(config.home() / "dashboard" / "assets" / "career-buddy.ico"),
    }
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:BUDDY_LINK); "
        "$s.TargetPath = $env:BUDDY_TARGET; $s.Arguments = '-m career_buddy.desktop'; "
        "$s.WorkingDirectory = $env:BUDDY_FOLDER; $s.IconLocation = $env:BUDDY_ICON; "
        "$s.Description = 'Jobs you can apply for, your resume and your plan'; $s.Save()"
    )
    subprocess.run(  # noqa: S603 - fixed command, no shell
        ["powershell", "-NoProfile", "-Command", script],  # noqa: S607
        env=os.environ | values, check=True, capture_output=True, timeout=60, **_HIDDEN,
    )  # fmt: skip
    return link


def remove() -> bool:
    """Take the entry out of the Start menu. Returns whether there was one."""
    link = shortcut_path()
    found = link.exists()
    link.unlink(missing_ok=True)
    return found


# --- The dashboard process -----------------------------------------------------------------------


def _folder() -> Path:
    path = config.cache_dir() / "app"
    path.mkdir(parents=True, exist_ok=True)
    return path


def free_port(wanted: int = PORT) -> int:
    for port in (wanted, 0):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return probe.getsockname()[1]
    raise CannotOpen("No free network port was found on this computer.")


def server_command(port: int) -> list[str]:
    return [
        str(Path(sys.executable).with_name("python.exe")) if WINDOWS else sys.executable,
        "-m", "streamlit", "run", str(config.home() / "dashboard" / "app.py"),
        "--server.port", str(port), "--server.headless", "true", "--server.fileWatcherType", "none",
    ]  # fmt: skip


def start_server(port: int) -> subprocess.Popen:
    with (_folder() / "server.log").open("wb") as log:
        return subprocess.Popen(  # noqa: S603 - our own app, no shell
            server_command(port),
            cwd=config.home(),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            **_HIDDEN,
        )


def is_up(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://localhost:{port}/_stcore/health", timeout=1) as answer:
            return answer.status == 200
    except (urllib.error.URLError, OSError):
        return False


def wait_until_up(server: subprocess.Popen, port: int, tick=lambda: time.sleep(0.1)) -> None:
    """`tick` runs between two looks, so that the waiting window can stay alive."""
    limit = time.monotonic() + START_LIMIT
    while not is_up(port):
        if server.poll() is not None or time.monotonic() > limit:
            raise CannotOpen(f"The dashboard did not start. The reason is in {_folder() / 'server.log'}")
        tick()


def stop_with_me(process: subprocess.Popen) -> Any:
    """Tie the dashboard to this process, so that it also stops when this one is ended by force.

    Windows ends everything in a job when its last handle closes. Processes the dashboard starts stay
    out of the job: the helper that fills in an application form must outlive this window.
    """
    if not WINDOWS:
        return None
    from ctypes import wintypes

    class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = (
            ("times", ctypes.c_int64 * 2),
            ("flags", wintypes.DWORD),
            ("sizes", ctypes.c_size_t * 2),
            ("processes", wintypes.DWORD),
            ("affinity", ctypes.c_size_t),
            ("classes", wintypes.DWORD * 2),
            ("io", ctypes.c_uint64 * 6),
            ("memory", ctypes.c_size_t * 4),
        )

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    job = kernel.CreateJobObjectW(None, None)
    limits = Limits(flags=0x2000 | 0x1000)  # kill on close, children break away silently
    kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    kernel.AssignProcessToJobObject(job, int(process._handle))
    return job


# --- The window ----------------------------------------------------------------------------------


def find_browser() -> str | None:
    """Edge comes with Windows; Chrome works the same way."""
    if WINDOWS:
        roots = [os.environ.get(name) for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        for tail in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
            for root in filter(None, roots):
                if (Path(root) / tail).exists():
                    return str(Path(root) / tail)
    names = ("microsoft-edge", "google-chrome", "chromium")
    return next((found for name in names if (found := shutil.which(name))), None)


def window_command(browser: str, port: int) -> list[str]:
    """Its own browser profile keeps this window apart from my normal browser."""
    return [
        browser, f"--app=http://localhost:{port}", f"--user-data-dir={_folder() / 'window'}",
        "--window-size=1440,920", "--no-first-run", "--no-default-browser-check", "--disable-background-mode",
        "--disable-extensions", "--disable-sync",
    ]  # fmt: skip


def windows_of(pid: int) -> list[int]:
    """The visible top windows of one process."""
    from ctypes import wintypes

    user, found = ctypes.WinDLL("user32"), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window: int, _: int) -> bool:
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(wintypes.HWND(window)):
            found.append(window)
        return True

    user.EnumWindows(look, 0)
    return found


def page_is_drawn(pid: int) -> bool:
    """The window is empty at first. It gets the name of the app when the first page starts to appear."""
    from ctypes import wintypes

    user, text = ctypes.WinDLL("user32"), ctypes.create_unicode_buffer(200)
    for window in windows_of(pid):
        user.GetWindowTextW(wintypes.HWND(window), text, len(text))
        if NAME in text.value:
            return True
    return False


def show_open_window() -> bool:
    """Bring the window of a running copy to the front."""
    try:
        pid = json.loads((_folder() / "running.json").read_text(encoding="utf-8"))["window"]
    except (OSError, ValueError, KeyError):
        return False
    from ctypes import wintypes

    user = ctypes.WinDLL("user32")
    for window in windows_of(pid):
        if user.IsIconic(wintypes.HWND(window)):
            user.ShowWindow(wintypes.HWND(window), 9)  # restore
        user.SetForegroundWindow(wintypes.HWND(window))
        return True
    return False


def only_copy() -> Any:
    """A lock that Windows drops when this process ends. None when another copy holds it."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    lock = kernel.CreateMutexW(None, False, "CareerBuddyApp")
    return None if ctypes.get_last_error() == 183 else lock  # ERROR_ALREADY_EXISTS


class Splash:
    """A small window that says the app is on its way."""

    def __init__(self) -> None:
        import tkinter

        self.root = root = tkinter.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)  # stays above the window until that has something to show
        root.configure(bg="#12382d")
        left, top = (root.winfo_screenwidth() - 360) // 2, (root.winfo_screenheight() - 190) // 2
        root.geometry(f"360x190+{left}+{top}")
        self.icon = tkinter.PhotoImage(file=str(config.home() / "dashboard/assets/icon.png")).subsample(4)
        tkinter.Label(root, image=self.icon, bg="#12382d").pack(pady=(34, 8))
        tkinter.Label(root, text=NAME, bg="#12382d", fg="#ffffff", font=("Segoe UI Semibold", 15)).pack()
        tkinter.Label(
            root, text="Opening your jobs", bg="#12382d", fg="#a9c7bb", font=("Segoe UI", 10)
        ).pack()
        root.update()

    def tick(self) -> None:
        self.root.update()
        time.sleep(0.05)

    def close(self) -> None:
        self.root.destroy()


def run() -> None:
    """Open the app and stay until its window is closed."""
    lock = only_copy() if WINDOWS else True
    if lock is None:
        show_open_window()
        return
    splash = Splash() if WINDOWS else None
    port = free_port()
    server = start_server(port)
    job = stop_with_me(server)
    try:
        wait_until_up(server, port, *([splash.tick] if splash else []))
        browser = find_browser()
        if browser is None:
            webbrowser.open(f"http://localhost:{port}")
            server.wait()
            return
        window = subprocess.Popen(window_command(browser, port))  # noqa: S603 - fixed arguments
        (_folder() / "running.json").write_text(json.dumps({"window": window.pid}), encoding="utf-8")
        limit = time.monotonic() + DRAW_LIMIT
        while splash and not page_is_drawn(window.pid) and window.poll() is None and time.monotonic() < limit:
            splash.tick()
        if splash:
            splash.close()
            splash = None
        window.wait()
    finally:
        if splash:
            splash.close()
        (_folder() / "running.json").unlink(missing_ok=True)
        server.terminate()
        del job, lock


def main() -> None:
    """What the Start menu entry runs. There is no console, so a problem is shown in a box."""
    try:
        run()
    except Exception as exc:
        text = str(exc) if isinstance(exc, CannotOpen) else f"{type(exc).__name__}: {exc}"
        if not WINDOWS:
            raise
        ctypes.WinDLL("user32").MessageBoxW(None, f"Career Buddy could not open.\n\n{text}", NAME, 0x10)


if __name__ == "__main__":
    main()
