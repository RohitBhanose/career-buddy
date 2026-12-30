"""One application: the resume and answers I approved, and what has happened to it since.

Everything lives in `private/applications/<id>/`. The approval holds a fingerprint of the resume, the
answers and the address. If any of them changes afterwards, the approval no longer counts.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from career_buddy import clock, config
from career_buddy.apply import forms
from career_buddy.me import vault
from career_buddy.text import fold, short_hash

RESUME, APPROVAL, STATUS, COMMAND = "resume.pdf", "approval.json", "status.json", "command.json"
APPROVAL_HOURS = 12
SILENT_SECONDS = 25  # a running helper reports at least this often

# States that end a run. The others mean the helper is still at work or waiting for me.
FINAL = ("sent", "closed", "failed", "timed_out")


class NotApproved(ValueError):
    """There is no valid approval for exactly this resume, these answers and this address."""


def folder_name(job_id: str) -> str:
    return f"applications/{short_hash(job_id, length=12)}"


def path(job_id: str, name: str) -> Path:
    return vault.folder() / folder_name(job_id) / name


def resume_file_name(name: str, company: str) -> str:
    """'Asha_Testperson_Razorpay.pdf': what the employer sees as the file name."""
    words = "_".join(part for part in f"{fold(name)} {fold(company)}".title().split())
    kept = "".join(ch for ch in words if ch.isalnum() or ch in "_-")
    return f"{kept[:70] or 'Resume'}.pdf"


def _fingerprint(pdf: bytes, answers: dict[str, str], url: str) -> str:
    digest = hashlib.sha256(pdf)
    digest.update(json.dumps(answers, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    digest.update(url.encode("utf-8"))
    return digest.hexdigest()


def approve(
    job: dict[str, Any],
    pdf: bytes,
    resume_markdown: str,
    questions: list[forms.Question],
    answers: dict[str, str],
    applicant: str,
) -> dict[str, Any]:
    """Record that I approved exactly this resume and these answers for exactly this posting."""
    place = forms.destination(job)
    if place.system == "by_hand":
        raise NotApproved("This site has to be applied to by hand.")
    left = forms.unanswered(questions, answers)
    if left:
        raise NotApproved(f"Answer this first: {left[0].label}")
    if was_sent(job["job_id"]):
        raise NotApproved("This application was already sent.")
    if is_running():
        raise NotApproved("Another application is open. Finish or close that window first.")
    base = folder_name(job["job_id"])
    kept = {q.key: str(answers.get(q.key, "")).strip() for q in questions}
    file_name = resume_file_name(applicant, job["company_name"])
    vault.write_bytes(f"{base}/{RESUME}", pdf)
    vault.write_text(f"{base}/resume.md", resume_markdown)
    approval = {
        "job_id": job["job_id"],
        "company": job["company_name"],
        "title": job["title"],
        "posting_url": job["url"],
        "form_url": place.url,
        "file_name": file_name,
        "questions": [forms.to_dict(q) for q in questions],
        "answers": kept,
        "approved_at": clock.utcnow().isoformat(),
        "fingerprint": _fingerprint(pdf, kept, place.url),
    }
    vault.write_json(f"{base}/{APPROVAL}", approval)
    path(job["job_id"], COMMAND).unlink(missing_ok=True)
    return approval


def approved(job_id: str) -> dict[str, Any]:
    """The approval, after checking that nothing changed since. Raises `NotApproved` otherwise."""
    approval = vault.read_json(f"{folder_name(job_id)}/{APPROVAL}")
    resume = path(job_id, RESUME)
    if not approval or not resume.exists():
        raise NotApproved("This application was not approved.")
    if (
        _fingerprint(resume.read_bytes(), approval["answers"], approval["form_url"])
        != approval["fingerprint"]
    ):
        raise NotApproved("The resume, the answers or the address changed after the approval.")
    if clock.utcnow() - datetime.fromisoformat(approval["approved_at"]) > timedelta(hours=APPROVAL_HOURS):
        raise NotApproved(f"The approval is older than {APPROVAL_HOURS} hours. Approve it again.")
    return approval


# --- Status --------------------------------------------------------------------------------------


def report(job_id: str, state: str, message: str, **more: Any) -> None:
    """What the helper is doing. The dashboard reads this while the browser is open."""
    vault.write_json(
        f"{folder_name(job_id)}/{STATUS}",
        {"job_id": job_id, "state": state, "message": message, "beat": time.time()} | more,
    )


def status(job_id: str) -> dict[str, Any] | None:
    found = vault.read_json(f"{folder_name(job_id)}/{STATUS}")
    if found and found["state"] not in FINAL and time.time() - found["beat"] > SILENT_SECONDS:
        return found | {
            "state": "closed",
            "message": "The helper stopped before the application was confirmed.",
        }
    return found


def was_sent(job_id: str) -> bool:
    found = status(job_id)
    return bool(found and found["state"] == "sent")


def is_running() -> str | None:
    """The job whose browser window is open now. Only one runs at a time."""
    root = vault.folder() / "applications"
    for file in root.glob(f"*/{STATUS}") if root.exists() else ():
        try:
            job_id = json.loads(file.read_text(encoding="utf-8"))["job_id"]
        except (ValueError, KeyError, OSError):
            continue
        found = status(job_id)
        if found and found["state"] not in FINAL:
            return job_id
    return None


# --- Talking to the helper -----------------------------------------------------------------------


def start(job_id: str) -> None:
    """Open the helper in its own process, so the browser outlives a page refresh."""
    approved(job_id)
    report(job_id, "starting", "Opening the browser.")
    log = path(job_id, "helper.log")
    flags = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if sys.platform == "win32"
        else {"start_new_session": True}
    )
    with log.open("wb") as output:
        subprocess.Popen(  # noqa: S603 - our own module, no shell
            [sys.executable, "-m", "career_buddy.apply.browser", job_id],
            cwd=config.home(), stdin=subprocess.DEVNULL, stdout=output, stderr=output, **flags,
        )  # fmt: skip


def command(job_id: str, action: str, url: str = "") -> None:
    """Ask the running helper for something: `fill` the form now open at `url`, or `stop`."""
    vault.write_json(f"{folder_name(job_id)}/{COMMAND}", {"action": action, "url": url})


def take_command(job_id: str) -> dict[str, str] | None:
    """Read and remove the waiting command, so that it runs once."""
    found = vault.read_json(f"{folder_name(job_id)}/{COMMAND}")
    if found:
        path(job_id, COMMAND).unlink(missing_ok=True)
    return found
