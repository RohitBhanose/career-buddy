"""What the daily entry of `schedule.py` starts: collect new jobs, or ask first in a small window.

The window has one question, **Start** or **Not today**. After Start it shows how far the work is. The work
itself runs in a process of its own, so closing the window does not stop it.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import date

from career_buddy import background, clock, config, desktop, schedule
from career_buddy.speed import normal_speed
from career_buddy.storage.store import Store

GREEN, SOFT, WHITE = "#12382d", "#a9c7bb", "#ffffff"
LOOK_AGAIN = 1000  # milliseconds


def words(found: dict | None) -> tuple[str, str]:
    """(title, line below it) for the state of the work."""
    if not found or (not background.is_running(found) and not found["ready"]):
        return "It stopped before it was done", "What was read is kept. Open Career Buddy to try again."
    if found["ready"]:
        read = [s for s in found["steps"] if s["name"] in background.JOB_SOURCES]
        if read and all(s["status"] in ("failed", "skipped") for s in read):
            return "No jobs could be read", "Check your internet connection, then try again in the app."
        return "Your list is up to date", "Company news is still being read. You can close this window."
    needed = [s for s in found["steps"] if s["needed"]]
    done = sum(s["status"] not in ("waiting", "running") for s in needed)
    return (
        "Reading the job boards",
        f"Step {min(done + 1, len(needed))} of {len(needed)}" if needed else "Starting",
    )


class Window:
    """Drawn with tkinter, which comes with Python, so nothing has to run before the answer."""

    def __init__(self) -> None:
        import tkinter

        self.root = root = tkinter.Tk()
        root.title(desktop.NAME)
        root.configure(bg=GREEN)
        root.resizable(False, False)
        width, height = 420, 250
        left, top = (root.winfo_screenwidth() - width) // 2, (root.winfo_screenheight() - height) // 2
        root.geometry(f"{width}x{height}+{left}+{top}")
        root.attributes("-topmost", True)  # it would open behind other windows otherwise
        self.icon = tkinter.PhotoImage(file=str(config.home() / "dashboard/assets/icon.png")).subsample(4)
        root.iconphoto(True, self.icon)
        self.title = tkinter.Label(root, bg=GREEN, fg=WHITE, font=("Segoe UI Semibold", 15))
        self.line = tkinter.Label(root, bg=GREEN, fg=SOFT, font=("Segoe UI", 10), wraplength=360)
        tkinter.Label(root, image=self.icon, bg=GREEN).pack(pady=(24, 6))
        self.title.pack()
        self.line.pack(pady=(6, 18))
        row = tkinter.Frame(root, bg=GREEN)
        row.pack()
        look = {"font": ("Segoe UI Semibold", 10), "relief": "flat", "padx": 18, "pady": 6, "cursor": "hand2"}
        self.main = tkinter.Button(row, bg=WHITE, fg=GREEN, activebackground=SOFT, **look)
        self.other = tkinter.Button(
            row, bg=GREEN, fg=WHITE, activebackground=GREEN, activeforeground=SOFT, **look
        )
        self.main.pack(side="left", padx=6)
        self.other.pack(side="left", padx=6)
        self.other.configure(command=root.destroy)
        root.bind("<Escape>", lambda _: root.destroy())
        self.ask()

    def ask(self) -> None:
        self.title.configure(text="Find today's new jobs?")
        self.line.configure(
            text="It reads the public job boards and takes a few minutes. You can keep working meanwhile."
        )
        self.main.configure(text="Start", command=self.start)
        self.other.configure(text="Not today")
        self.root.bind("<Return>", lambda _: self.start())
        self.main.focus_set()

    def start(self) -> None:
        self.root.unbind("<Return>")
        background.start(background.DAILY)
        self.main.configure(text="Open Career Buddy", command=self.open_app)
        self.other.configure(text="Close")
        self.root.attributes("-topmost", False)
        self.watch()

    def watch(self) -> None:
        found = background.state()
        title, line = words(found)
        self.title.configure(text=title)
        self.line.configure(text=line)
        if found and background.is_running(found) and not found["ready"]:
            self.root.after(LOOK_AGAIN, self.watch)

    def open_app(self) -> None:
        subprocess.Popen([sys.executable, "-m", "career_buddy.desktop"], cwd=config.home())
        self.root.destroy()


def main(today: date | None = None) -> str:
    """Returns what was done, for the tests. A day that is already collected is left alone."""
    today = today or clock.today_local()
    mode = schedule.chosen()["collect"]
    if mode not in (schedule.ASK, schedule.AUTOMATIC):
        return "off"
    if background.is_running() or background.last_read(Store()) == today:
        return "nothing to do"
    if mode == schedule.AUTOMATIC:
        if background.begin(background.DAILY):
            background.work(background.DAILY)
        return "collected"
    Window().root.mainloop()
    return "asked"


if __name__ == "__main__":
    normal_speed()  # Windows slows down a program without a window, and the window would come a minute late
    main()
