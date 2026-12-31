"""New jobs every day: the entry in the system's scheduler, and what it starts."""

from __future__ import annotations

import os
import plistlib
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

from career_buddy import background, clock, config, morning, runlog, schedule
from career_buddy.me import profile


@pytest.fixture
def system(monkeypatch):
    """A scheduler that only writes down what it was asked."""
    asked = []
    monkeypatch.setattr(schedule, "_system", lambda: (asked.append, lambda: asked.append("removed")))
    return asked


def test_a_choice_is_kept_and_sets_the_entry(buddy_home, system):
    config.choose_setting("daily", collect=None)
    schedule.choose(schedule.OFF, "09:00")
    assert system == []  # there is nothing to remove
    schedule.choose(schedule.ASK, "18:30")
    assert system == ["18:30"]
    assert schedule.chosen()["collect"] == schedule.ASK and schedule.chosen()["at"] == "18:30"
    schedule.choose(schedule.OFF, "18:30")
    assert system == ["18:30", "removed"] and schedule.chosen()["collect"] == schedule.OFF


def test_two_choices_in_one_tick_of_the_clock_are_both_seen(buddy_home, monkeypatch):
    """The files are read again when their time changes, and a coarse clock gives two writes the same time."""
    write, tick = Path.write_text, 1_800_000_000_000_000_000

    def in_the_same_tick(self, *given, **named):
        done = write(self, *given, **named)
        os.utime(self, ns=(tick, tick))
        return done

    monkeypatch.setattr(Path, "write_text", in_the_same_tick)
    for hours in (3, 5, 7):
        config.choose_setting("daily", collect="ask" if hours == 5 else "off")
        assert config.settings()["daily"]["collect"] == ("ask" if hours == 5 else "off")
        profile.save({"study_hours_per_week": hours})
        assert config.profile()["study_hours_per_week"] == hours


def test_a_refused_entry_is_not_kept_as_a_choice(buddy_home, monkeypatch):
    def refuse(_at):
        raise schedule.CannotSchedule("no")

    config.choose_setting("daily", collect=None)
    monkeypatch.setattr(schedule, "_system", lambda: (refuse, None))
    with pytest.raises(schedule.CannotSchedule):
        schedule.choose(schedule.AUTOMATIC, "09:00")
    assert schedule.chosen()["collect"] is None


@pytest.mark.parametrize("at", ["9", "24:00", "09:60", "09:00; calc"])
def test_only_a_time_is_accepted(buddy_home, system, at):
    with pytest.raises(ValueError, match="time"):
        schedule.choose(schedule.ASK, at)
    assert system == []


def test_two_copies_of_the_app_have_two_entries(buddy_home, monkeypatch, tmp_path_factory):
    config.choose_setting("daily", task=None)
    first = schedule.name()
    elsewhere = tmp_path_factory.mktemp("copy")
    (elsewhere / "config").mkdir()
    (elsewhere / "config" / "settings.yaml").write_text("daily: {}\n", encoding="utf-8")
    monkeypatch.setenv("BUDDY_HOME", str(elsewhere))
    assert schedule.name() != first


def test_the_windows_command_carries_no_path(buddy_home, monkeypatch):
    seen = {}
    monkeypatch.setattr(schedule, "_run", lambda *command, env, **_: seen.update(command=command, env=env))
    schedule._add_windows("07:15")
    assert str(buddy_home) not in seen["command"][-1] and seen["env"]["BUDDY_FOLDER"] == str(buddy_home)
    assert seen["env"]["BUDDY_AT"] == "07:15" and schedule.MODULE in seen["command"][-1]


def test_the_mac_and_linux_files(buddy_home):
    agent = plistlib.loads(schedule.agent_text("07:15"))
    assert agent["StartCalendarInterval"] == {"Hour": 7, "Minute": 15}
    assert agent["ProgramArguments"] == [sys.executable, "-m", schedule.MODULE]
    units = schedule.unit_texts("07:15")
    assert "OnCalendar=*-*-* 07:15:00" in units["timer"] and "Persistent=true" in units["timer"]
    assert schedule.MODULE in units["service"] and "KillMode=process" in units["service"]


# --- What the entry starts ------------------------------------------------------------------------


@pytest.fixture
def started(monkeypatch):
    done = []
    monkeypatch.setattr(background, "work", lambda kind: done.append(("work", kind)))

    class Window:
        def __init__(self):
            self.root = self

        def mainloop(self):
            done.append("window")

    monkeypatch.setattr(morning, "Window", Window)
    return done


@pytest.mark.parametrize(
    ("mode", "what"),
    [(None, []), ("off", []), ("ask", ["window"]), ("automatic", [("work", background.DAILY)])],
)
def test_the_choice_decides_what_happens(buddy_home, started, mode, what):
    config.choose_setting("daily", collect=mode)
    morning.main()
    assert started == what


def test_a_day_that_is_already_read_is_left_alone(buddy_home, store, started, monkeypatch):
    config.choose_setting("daily", collect="ask")
    # 20:00 UTC is already the next day in India.
    monkeypatch.setattr(clock, "utcnow", lambda: datetime(2027, 1, 4, 20, 0))
    with runlog.record("board:razorpay", store):
        pass
    assert background.last_read(store) == date(2027, 1, 5)
    assert morning.main(date(2027, 1, 5)) == "nothing to do" and started == []
    assert morning.main(date(2027, 1, 6)) == "asked"


def test_the_daily_command_and_the_app_never_work_at_once(buddy_home, monkeypatch):
    monkeypatch.setattr(background.subprocess, "Popen", lambda *_, **__: None)
    with background.alone() as free:
        assert free and background.is_running() and not background.start(background.DAILY)
        with background.alone() as second:
            assert not second
        assert background.is_running()
    assert not background.is_running() and background.state()["finished"]


def test_answers_changed_during_the_daily_command_are_sorted(buddy_home, monkeypatch):
    done = []
    monkeypatch.setattr(background.pipeline, "classify", lambda *_: done.append("classify"))
    monkeypatch.setattr(background, "rebuild", lambda: done.append("rebuild"))
    with background.alone():
        background.start(background.SORT)
    assert done == ["classify", "rebuild"]


def test_the_window_says_how_far_it_is(buddy_home):
    steps = [
        {"name": "Company job boards", "status": "ok", "needed": True},
        {"name": "Classify jobs", "status": "running", "needed": True},
        {"name": "News feeds", "status": "waiting", "needed": False},
    ]
    found = {"kind": "daily", "ready": False, "finished": False, "steps": steps}
    background._file("beat").touch()
    assert morning.words(found) == ("Reading the job boards", "Step 2 of 2")
    assert morning.words(found | {"ready": True})[0] == "Your list is up to date"
    failed = [step | {"status": "failed"} for step in steps]
    assert morning.words(found | {"ready": True, "steps": failed})[0] == "No jobs could be read"
    background._file("beat").unlink()
    assert "stopped" in morning.words(found)[0]
