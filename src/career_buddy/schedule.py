"""New jobs every day: tell the computer when to start `career_buddy.morning`.

Each system has its own scheduler: Task Scheduler on Windows, launchd on macOS and systemd on Linux.
All three also start a run that was missed because the computer was asleep. What happens at that time,
collecting at once or asking first, is my choice in the settings, so changing it needs no new entry.
"""

from __future__ import annotations

import os
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

from career_buddy import config
from career_buddy.text import short_hash

ASK, AUTOMATIC, OFF = "ask", "automatic", "off"
MODES = (ASK, AUTOMATIC, OFF)
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
MODULE = "career_buddy.morning"
LIMIT_HOURS = 12  # the window may wait for me this long
_HIDDEN = {"creationflags": 0x08000000} if sys.platform == "win32" else {}  # CREATE_NO_WINDOW


class CannotSchedule(ValueError):
    """The system refused. The message is for the person who chose a time."""


def chosen() -> dict[str, str | None]:
    """`collect` (None until it was chosen) and `at`, the time of day."""
    return {"collect": None, "at": "09:00"} | (config.settings().get("daily") or {})


def name() -> str:
    """The entry's name. Two copies of the app in two folders must not replace each other's entry."""
    return chosen().get("task") or f"Career Buddy daily {short_hash(str(config.home()))[:6]}"


def choose(mode: str, at: str) -> None:
    """Set or remove the entry, and keep the choice only when that worked."""
    if mode not in MODES or not TIME.fullmatch(at):
        raise ValueError("Choose a time such as 09:00.")
    if mode == OFF:
        if chosen()["collect"] in (ASK, AUTOMATIC):
            _system()[1]()
    else:
        _system()[0](at)
    config.choose_setting("daily", collect=mode, at=at)


def _system():
    """(add, remove) for this computer."""
    if sys.platform == "win32":
        return _add_windows, _remove_windows
    if sys.platform == "darwin":
        return _add_mac, _remove_mac
    return _add_linux, _remove_linux


def _run(*command: str, env: dict[str, str] | None = None, must: bool = True) -> None:
    try:
        done = subprocess.run(  # noqa: S603 - fixed commands, no shell
            command, env=os.environ | (env or {}), capture_output=True, timeout=60, **_HIDDEN
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CannotSchedule(f"This computer did not accept the daily time ({type(exc).__name__}).") from None
    if must and done.returncode:
        raise CannotSchedule(
            "This computer did not accept the daily time. Choose “Only when I ask” to go on without it."
        )


# --- Windows --------------------------------------------------------------------------------------


def _add_windows(at: str) -> None:
    # The values travel as environment variables, so no path is ever read as PowerShell code.
    values = {
        "BUDDY_TASK": name(),
        "BUDDY_PYTHON": str(Path(sys.executable).with_name("pythonw.exe")),
        "BUDDY_FOLDER": str(config.home()),
        "BUDDY_AT": at,
    }
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$a = New-ScheduledTaskAction -Execute $env:BUDDY_PYTHON -Argument '-m {MODULE}' "
        "-WorkingDirectory $env:BUDDY_FOLDER; "
        "$t = New-ScheduledTaskTrigger -Daily -At $env:BUDDY_AT; "
        "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        f"-RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Hours {LIMIT_HOURS}); "
        "Register-ScheduledTask -TaskName $env:BUDDY_TASK -Action $a -Trigger $t -Settings $s -Force "
        "-Description 'Finds new jobs once a day. Change it on the Preferences page of Career Buddy.' | Out-Null"
    )
    _run("powershell", "-NoProfile", "-Command", script, env=values)


def _remove_windows() -> None:
    script = (
        "Unregister-ScheduledTask -TaskName $env:BUDDY_TASK -Confirm:$false -ErrorAction SilentlyContinue"
    )
    _run("powershell", "-NoProfile", "-Command", script, env={"BUDDY_TASK": name()}, must=False)


# --- macOS ----------------------------------------------------------------------------------------


def _label() -> str:
    return re.sub(r"[^a-z0-9]+", "-", name().lower())


def _agent() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{_label()}.plist"


def agent_text(at: str) -> bytes:
    hour, minute = map(int, at.split(":"))
    return plistlib.dumps({
        "Label": _label(),
        "ProgramArguments": [sys.executable, "-m", MODULE],
        "WorkingDirectory": str(config.home()),
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
        "AbandonProcessGroup": True,  # the work goes on after the window that started it is closed
    })  # fmt: skip


def _add_mac(at: str) -> None:
    path = _agent()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(agent_text(at))
    place = f"gui/{os.getuid()}"
    _run("launchctl", "bootout", f"{place}/{_label()}", must=False)  # an older time, if there was one
    _run("launchctl", "bootstrap", place, str(path))


def _remove_mac() -> None:
    _run("launchctl", "bootout", f"gui/{os.getuid()}/{_label()}", must=False)
    _agent().unlink(missing_ok=True)


# --- Linux ----------------------------------------------------------------------------------------


def _units() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"


def unit_texts(at: str) -> dict[str, str]:
    """The two files systemd wants. `%` starts a code there, so a path must have it doubled. `KillMode`
    lets the work go on after the window that started it is closed."""
    python, folder = (str(p).replace("%", "%%") for p in (sys.executable, config.home()))
    return {
        "service": "[Unit]\nDescription=Career Buddy: new jobs once a day\n\n"
        f'[Service]\nType=oneshot\nKillMode=process\nWorkingDirectory={folder}\nExecStart="{python}" -m {MODULE}\n',
        "timer": "[Unit]\nDescription=Career Buddy: new jobs once a day\n\n"
        f"[Timer]\nOnCalendar=*-*-* {at}:00\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n",
    }


def _add_linux(at: str) -> None:
    if not shutil.which("systemctl"):
        raise CannotSchedule(
            "This computer has no systemd, so the app cannot set a daily time. Choose “Only when I ask”, "
            f"or let your own scheduler run `{sys.executable} -m {MODULE}` in this folder."
        )
    folder = _units()
    folder.mkdir(parents=True, exist_ok=True)
    for kind, text in unit_texts(at).items():
        (folder / f"{_label()}.{kind}").write_text(text, encoding="utf-8")
    _run("systemctl", "--user", "daemon-reload")
    _run("systemctl", "--user", "enable", "--now", f"{_label()}.timer")


def _remove_linux() -> None:
    if shutil.which("systemctl"):
        _run("systemctl", "--user", "disable", "--now", f"{_label()}.timer", must=False)
    for kind in ("service", "timer"):
        (_units() / f"{_label()}.{kind}").unlink(missing_ok=True)
