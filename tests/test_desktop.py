"""The Windows app: its Start menu entry, the dashboard it starts and the window it opens."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from career_buddy import desktop

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="the Start menu is a Windows thing")


class Stopped:
    """A dashboard process that ended before it answered."""

    def poll(self) -> int:
        return 1


class Running:
    def poll(self) -> None:
        return None


def test_the_usual_port_is_used_when_it_is_free_and_another_one_when_it_is_not():
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        port = taken.getsockname()[1]
        assert desktop.free_port(port) != port
    assert desktop.free_port(port) == port


def test_the_dashboard_command_starts_this_projects_dashboard_without_a_browser(buddy_home):
    command = desktop.server_command(8517)
    assert str(buddy_home / "dashboard" / "app.py") in command
    assert command[command.index("--server.port") + 1] == "8517"
    assert command[command.index("--server.headless") + 1] == "true"


def test_the_window_has_no_tabs_and_its_own_browser_profile(buddy_home):
    command = desktop.window_command("browser.exe", 9000)
    assert command[:2] == ["browser.exe", "--app=http://localhost:9000"]
    assert f"--user-data-dir={buddy_home / '.cache' / 'app' / 'window'}" in command


def test_waiting_ends_as_soon_as_the_dashboard_answers(buddy_home, monkeypatch):
    answers = iter([False, False, True])
    monkeypatch.setattr(desktop, "is_up", lambda port: next(answers))
    ticks = []
    desktop.wait_until_up(Running(), 9000, lambda: ticks.append(1))
    assert len(ticks) == 2


def test_a_dashboard_that_stops_early_is_reported_with_the_place_of_its_log(buddy_home, monkeypatch):
    monkeypatch.setattr(desktop, "is_up", lambda port: False)
    with pytest.raises(desktop.CannotOpen, match=r"server\.log"):
        desktop.wait_until_up(Stopped(), 9000)


def test_a_dashboard_that_never_answers_is_given_up_on(buddy_home, monkeypatch):
    monkeypatch.setattr(desktop, "is_up", lambda port: False)
    monkeypatch.setattr(desktop, "START_LIMIT", -1)
    with pytest.raises(desktop.CannotOpen):
        desktop.wait_until_up(Running(), 9000)


def test_a_note_about_a_window_that_is_gone_opens_nothing(buddy_home):
    assert desktop.show_open_window() is False
    note = buddy_home / ".cache" / "app" / "running.json"
    note.write_text("not json", encoding="utf-8")
    assert desktop.show_open_window() is False
    if sys.platform == "win32":
        note.write_text(json.dumps({"window": 0}), encoding="utf-8")
        assert desktop.show_open_window() is False


def test_the_start_menu_entry_is_refused_kindly_outside_windows(monkeypatch):
    monkeypatch.setattr(desktop, "WINDOWS", False)
    with pytest.raises(desktop.CannotOpen, match="for Windows"):
        desktop.install()


@windows_only
def test_the_window_counts_as_drawn_only_when_it_carries_the_name_of_the_app():
    import tkinter

    window = tkinter.Tk()
    try:
        window.title("localhost_/")
        window.update()
        assert desktop.page_is_drawn(os.getpid()) is False
        window.title(desktop.NAME)
        window.update()
        assert desktop.page_is_drawn(os.getpid()) is True
    finally:
        window.destroy()


@windows_only
def test_the_start_menu_entry_points_at_this_project_and_can_be_removed(buddy_home, monkeypatch, tmp_path):
    folder = tmp_path / "it's $(here)"  # a path must never be read as a command
    monkeypatch.setenv("APPDATA", str(folder))
    link = desktop.install()
    assert link == desktop.shortcut_path() and link.is_relative_to(folder)
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:BUDDY_LINK); "
        "$s.TargetPath; $s.Arguments; $s.WorkingDirectory"
    )
    read = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        env=os.environ | {"BUDDY_LINK": str(link)}, capture_output=True, text=True, timeout=60, check=True,
    )  # fmt: skip
    target, arguments, start_in = read.stdout.split("\n")[:3]
    assert Path(target.strip()).name == "pythonw.exe"
    assert arguments.strip() == "-m career_buddy.desktop"
    assert Path(start_in.strip()).name == buddy_home.name
    assert desktop.remove() is True and not link.exists()
    assert desktop.remove() is False


@windows_only
def test_the_dashboard_ends_with_the_app_even_when_the_app_is_ended_by_force():
    sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
    app = (
        "import subprocess, sys; from career_buddy import desktop; "
        f"p = subprocess.Popen({sleeper!r}); job = desktop.stop_with_me(p); print(p.pid, flush=True); "
        "sys.stdin.read()"
    )
    parent = subprocess.Popen([sys.executable, "-c", app], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    child = int(parent.stdout.readline())
    handle = _open(child)
    parent.kill()
    parent.wait(10)
    assert _ended(handle), "the dashboard was left running"


def _open(pid: int) -> int:
    import ctypes

    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    assert handle
    return handle


def _ended(handle: int) -> bool:
    import ctypes

    return ctypes.WinDLL("kernel32").WaitForSingleObject(ctypes.c_void_p(handle), 10_000) == 0
