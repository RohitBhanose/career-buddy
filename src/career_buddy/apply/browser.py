"""Fill in one approved application in a browser window I can see.

What it may do on its own: open the posting I approved, fill in my approved answers, attach my approved
resume, and press the send button. The last step happens only on that posting's own form, and only when
nothing required is left open.

What it never does: solve or avoid a "not a robot" check, sign in, create an account, accept an
agreement I did not accept, overwrite something I typed, or fill in a form on another site before I say
so. In all those cases it says what is waiting and leaves the window to me.

It calls an application sent only when the site itself says so.
"""

from __future__ import annotations

import logging
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from career_buddy import clock
from career_buddy.apply import forms, package
from career_buddy.me import vault
from career_buddy.me.pdf import BROWSERS, NO_BROWSER, PrintingFailed
from career_buddy.text import fold

log = logging.getLogger(__name__)
LIMIT_MINUTES = 45
CONFIRM_SECONDS = 25
FIELDS_JS = Path(__file__).with_name("fields.js").read_text(encoding="utf-8")

_THANKS = re.compile(
    r"(?i)thank(?:s| you)[^.\n]{0,40}\bfor (?:your application|applying|submitting your application)|"
    r"\bapplication (?:has been |was |is )?(?:successfully )?(?:submitted|received|sent)\b|"
    r"\bwe(?:'ve| have|’ve) received your application|\bsuccessfully (?:applied|submitted your application)"
)
# Playwright hands this one to JavaScript, which has no "(?i)", so the flag is given separately.
_SEND = re.compile(
    r"^\s*(?:submit|send)(?: my| your)?(?: application)?\s*$|^\s*apply(?: now)?\s*$", re.IGNORECASE
)
_ROBOT_CHECK = re.compile(
    r"(?i)hcaptcha\.com|/recaptcha/|recaptcha\.net|challenges\.cloudflare\.com|arkoselabs"
)


@dataclass
class Outcome:
    """What one pass over a form left behind."""

    filled: list[str]
    left: list[str]  # required questions that are still empty
    unplaced: list[str]  # my approved answers that found no field
    unseen: list[str]  # answers now in the form that were not on the page I approved


def read_fields(frame: Any) -> list[dict[str, Any]]:
    try:
        return frame.evaluate(FIELDS_JS)
    except Exception:  # the frame navigated away or belongs to a page that is still loading
        return []


def looks_like_application(fields: list[dict[str, Any]]) -> bool:
    """An email box and a place for a file or a name, and no password box (that would be a sign-in page)."""
    if any(f.get("password") for f in fields):
        return False
    labels = [forms.normalise(f["label"]) for f in fields]
    has_email = any("email" in label.replace("-", "") for label in labels)
    has_file = any(f["kind"] == "file" for f in fields)
    has_name = any("name" in label for label in labels)
    return has_email and has_name and (has_file or len(fields) >= 5)


class Helper:
    def __init__(self, context: Any, approval: dict[str, Any], resume: bytes, pause: float = 1.0):
        self.context, self.approval, self.resume, self.pause = context, approval, resume, pause
        self.job_id = approval["job_id"]
        self.place = forms.destination(_job(approval))
        self.questions = [forms.from_dict(row) for row in approval["questions"]]
        # What I approved for this job goes before what is stored about me, also where I emptied a box.
        approved = {k: v for k, v in approval["answers"].items() if k in forms.DETAIL_FIELDS}
        self.mine, self.saved = forms.details() | approved, forms.saved_answers()
        self.done: set[str] = set()  # addresses of the forms already filled in
        self.thanked: dict[Any, str] = {}  # pages that said "thank you" before anything was sent
        self.pressed_at: float | None = None
        self.state, self.message, self.more = "", "", {}
        self.beat = 0.0

    # --- Telling the dashboard ---

    def say(self, state: str, message: str, **more: Any) -> None:
        changed = (state, message, more) != (self.state, self.message, self.more)
        if changed or time.time() - self.beat > package.SILENT_SECONDS / 4:
            package.report(self.job_id, state, message, **more)
            self.beat = time.time()
        self.state, self.message, self.more = state, message, more

    # --- The run ---

    def run(self) -> str:
        page = self.context.pages[0] if self.context.pages else self.context.new_page()
        self.say("opening", "Opening the application page.")
        try:
            page.goto(self.approval["form_url"], wait_until="domcontentloaded", timeout=45_000)
        except Exception as exc:
            log.warning("could not open the page: %s", type(exc).__name__)
            self.say("your_turn", "The page did not finish loading. Reload it in the window, or close it.")
        end = time.time() + LIMIT_MINUTES * 60
        while time.time() < end:
            pages = [p for p in self.context.pages if not p.is_closed()]
            if not pages:
                self.say("closed", "The window was closed before the site confirmed the application.")
                return self.state
            try:
                if self.step(pages):
                    return self.state
                pages[0].wait_for_timeout(self.pause * 1000)
            except Exception as exc:  # a page closed or changed while it was being read
                log.warning("skipped a turn: %s", type(exc).__name__)
                time.sleep(self.pause)
        self.say("timed_out", f"Nothing was confirmed within {LIMIT_MINUTES} minutes, so the helper stopped.")
        return self.state

    def step(self, pages: list[Any]) -> bool:
        """Look at every open page once. True when the run is over."""
        if self.confirmed(pages):
            return True
        order = package.take_command(self.job_id)
        if order and order["action"] == "stop":
            self.say("closed", "You stopped this application. Nothing more was filled in or sent.")
            return True
        if self.robot_check(pages):
            self.say(
                "your_turn", "The site asks whether you are a robot. Only you can answer that, in the window."
            )
            return False
        for page in pages:
            for frame in page.frames:
                if frame.url in self.done:
                    continue
                if self.place.is_form(frame.url):
                    fields = read_fields(frame)
                    if looks_like_application(fields):
                        self.own_form(page, frame)
                        return False
                elif order and order["action"] == "fill" and order["url"] == frame.url:
                    self.other_form(frame)
                    return False
        if self.pressed_at:
            if time.time() - self.pressed_at > CONFIRM_SECONDS:
                self.say(
                    "your_turn",
                    "The send button was pressed, but the site has not confirmed it. Look at the window: it may "
                    "show a check or a mistake to correct.",
                )
            else:
                self.say(self.state, self.message, **self.more)
            return False
        self.look_around(pages)
        return False

    # --- Reading pages ---

    def confirmed(self, pages: list[Any]) -> bool:
        """The site itself says the application arrived. Only counts after a form was filled in here."""
        for page in pages:
            found = None
            for frame in page.frames:
                try:
                    found = found or _THANKS.search(
                        frame.evaluate("document.body ? document.body.innerText : ''")
                    )
                except Exception:  # noqa: S112 - a frame that is loading has no text yet
                    continue
            if page not in self.thanked:  # what the page said when it was first seen does not count
                self.thanked[page] = page.url if found else ""
                if found:
                    continue
            if found and self.done and self.thanked[page] != page.url:
                self.finish(" ".join(found.group().split()), page.url)
                return True
        return False

    def finish(self, words: str, url: str) -> None:
        record_applied(self.approval)
        self.say(
            "sent",
            "The site confirmed your application.",
            confirmation=words, page=url, at=clock.utcnow().isoformat(),
        )  # fmt: skip

    def robot_check(self, pages: list[Any]) -> bool:
        """A challenge that is open on screen. The small badge or box these services always show is not one."""
        for page in pages:
            for frame in page.frames:
                if not _ROBOT_CHECK.search(frame.url):
                    continue
                try:
                    element = frame.frame_element()
                    box = element.bounding_box() if element.is_visible() else None
                except Exception:  # noqa: S112 - the frame went away while being measured
                    continue
                if box and box["width"] > 250 and box["height"] > 250 and box["y"] > -100:
                    return True
        return False

    def look_around(self, pages: list[Any]) -> None:
        """No form of our own is waiting: say what is on screen and offer to fill in another site's form."""
        for page in reversed(pages):
            if forms.host_matches(page.url, forms.HANDS_OFF):
                self.say(
                    "your_turn", "This site does not allow helpers, so apply there yourself in the window."
                )
                return
            for frame in page.frames:
                fields = [] if frame.url in self.done else read_fields(frame)
                if any(f.get("password") for f in fields):
                    self.say(
                        "your_turn", "This site wants you to sign in. Do that in the window, then carry on."
                    )
                    return
                if looks_like_application(fields):
                    self.say(
                        "form_found",
                        "An application form is open. Check that it is the right company, then have it filled in.",
                        url=frame.url,
                    )
                    return
        if self.done:
            self.say(self.state, self.message, **self.more)
        else:
            self.say(
                "your_turn",
                "Go to the application form in the window. The helper offers to fill it in as soon as it is open.",
            )

    # --- Filling in ---

    def own_form(self, page: Any, frame: Any) -> None:
        """The approved posting's own form: fill it in, and send it when nothing is left open."""
        self.say("filling", "Filling in your answers.")
        page.wait_for_timeout(1500 * min(self.pause, 1))  # the form's own scripts have to be ready
        result = self.fill(frame, self.approval["answers"])
        self.done.add(frame.url)
        if result.left or result.unplaced or result.unseen:
            self.hand_over(result)
            return
        if not self.place.can_send:
            self.hand_over(result)
            return
        button = send_button(frame)
        if button is None:
            self.say(
                "your_turn", "Everything is filled in, but no send button was found. Send it in the window."
            )
            return
        self.say("sending", "Everything you approved is filled in. Sending it now.")
        self.pressed_at = time.time()
        button.click(timeout=10_000)

    def other_form(self, frame: Any) -> None:
        """A form on another site, filled in because I asked for it. I press send there myself."""
        self.say("filling", "Filling in what you have answered before.")
        self.hand_over(self.fill(frame, {}))
        self.done.add(frame.url)

    def hand_over(self, result: Outcome) -> None:
        if result.left or result.unplaced:
            message = "Some questions need you. Answer them in the window, check the rest, and send it there."
        elif result.unseen:
            message = (
                "Some answers in the form were not on the page you approved. Check them, then send it there."
            )
        else:
            message = "The form is filled in. Check it in the window and send it there."
        self.say(
            "your_turn", message,
            filled=result.filled, left=result.left, unplaced=result.unplaced, unseen=result.unseen,
        )  # fmt: skip

    def answer_for(self, field: dict[str, Any], approved: dict[str, str]) -> tuple[str, str | None]:
        """(my answer, the key of the approved question it belongs to)."""
        names = {str(field.get(k) or "").removesuffix("[]") for k in ("key", "id")} - {""}
        asked = forms.normalise(field["label"])
        for question in self.questions:
            if question.key.removesuffix("[]") in names or forms.normalise(question.label) == asked:
                if approved.get(question.key):
                    return approved[question.key], question.key
                if self.place.system == "greenhouse" and approved:
                    return "", None  # I saw this question and left it empty on purpose
        detail = forms.detail_asked(asked)
        key = "name" if detail in ("first_name", "last_name") else detail
        if key in approved:  # the same detail under another label, such as "GitHub URL"
            return forms.detail_answer(detail, approved), key if approved[key] else None
        question = forms.Question(
            field["key"] or "", field["label"], field["kind"], field["required"], tuple(field["options"])
        )
        return forms.known_answer(question, self.mine, self.saved), None

    def fill(self, frame: Any, approved: dict[str, str]) -> Outcome:
        filled, placed, mine = [], set(), set()  # `mine`: the fields that hold an approved answer
        attached = False
        for field in read_fields(frame):
            label = _short(field["label"])
            if field["kind"] == "file":
                words = f"{field['key']} {field.get('id')} {field['label']}"
                if not re.search(r"(?i)resume|résumé|\bcv\b|cover", words):  # "Attach" says too little
                    words = field.get("near", "")
                wanted_here = re.search(r"(?i)resume|résumé|\bcv\b", words)
                if not attached and not field["value"] and wanted_here and self.attach(frame, field):
                    attached = True
                    filled.append("Resume")
                continue
            if field["key"] == "location" and self.place.system == "lever" and not field["required"]:
                continue  # it only accepts a place picked from Lever's own search, so it stays empty
            answer, key = self.answer_for(field, approved)
            if field["value"]:  # already there: mine, or the site read it from the resume
                if key and _same(field["value"], answer):
                    placed.add(key)
                    mine.add((field["key"], field["label"]))
                    continue
                if not key or field["kind"] in ("choice", "choices"):
                    continue
            if answer and put(frame, field, answer):
                filled.append(label)
                if key:
                    placed.add(key)
                    mine.add((field["key"], field["label"]))
        after = read_fields(frame)
        left = [
            _short(f["label"])
            for f in after
            if f["required"] and not f["value"] and not (f["kind"] == "file" and attached)
        ]
        wanted = {q.key: q.label for q in self.questions if approved.get(q.key) and q.kind != "file"}
        # A full name is approved as one answer, but a form may ask for it in two boxes, or the reverse.
        unplaced = [
            _short(label)
            for key, label in wanted.items()
            if key not in placed and self.place.system == "greenhouse"
        ]
        if not attached:
            left.append("Resume")
        # An answer from an earlier form, or one the site read from the resume, or a box ticked beforehand.
        # The country beside a phone number is the one thing the forms set themselves.
        unseen = [
            _short(f["label"])
            for f in after
            if f["value"] and f["kind"] != "file" and (f["key"], f["label"]) not in mine
            and not re.fullmatch(r"(?:phone )?country(?: code)?", forms.normalise(f["label"]))
        ]  # fmt: skip
        return Outcome(filled, list(dict.fromkeys(left)), unplaced, list(dict.fromkeys(unseen)))

    def attach(self, frame: Any, field: dict[str, Any]) -> bool:
        file = {"name": self.approval["file_name"], "mimeType": "application/pdf", "buffer": self.resume}
        try:
            _at(frame, field["ref"]).set_input_files(file, timeout=10_000)
            frame.wait_for_timeout(1500 * min(self.pause, 1))
        except Exception as exc:
            log.warning("could not attach the resume: %s", type(exc).__name__)
            return False
        # The page either keeps the file in its box or shows the file's name once it has taken it.
        kept = any(file["name"] in f["value"] for f in read_fields(frame) if f["kind"] == "file")
        return kept or file["name"] in frame.evaluate("document.body.innerText")


def _job(approval: dict[str, Any]) -> dict[str, Any]:
    """Enough of the posting to recognise its form again from the approved address."""
    return {"url": approval["form_url"] if approval["form_url"] else approval["posting_url"]}


def _short(text: str) -> str:
    return " ".join(text.replace("*", " ").replace("✱", " ").split())[:140]


def _same(values: list[str], answer: str) -> bool:
    return fold("; ".join(values)) == fold(answer)


def _at(frame: Any, ref: int) -> Any:
    return frame.locator(f'[data-buddy="{int(ref)}"]')


def put(frame: Any, field: dict[str, Any], answer: str) -> bool:
    """Put one answer into one field. A choice is made only when the option says exactly my answer."""
    try:
        if field.get("list"):
            return _pick_from_list(frame, field, answer)
        if field["box"]:
            wanted = {fold(part) for part in ([answer] if field["kind"] == "choice" else answer.split("; "))}
            hits = [
                ref
                for ref, option in zip(field["refs"], field["options"], strict=True)
                if fold(option) in wanted
            ]
            for ref in hits:
                _at(frame, ref).check(force=True, timeout=5_000)
            return len(hits) == len(wanted)
        if field["kind"] == "choice":
            option = next((o for o in field["options"] if fold(o) == fold(answer)), None)
            if option is None:
                return False
            _at(frame, field["ref"]).select_option(label=option, timeout=5_000)
            return True
        _at(frame, field["ref"]).fill(answer, timeout=5_000)
        return True
    except Exception as exc:
        log.warning("could not fill in a field: %s", type(exc).__name__)
        return False


def _pick_from_list(frame: Any, field: dict[str, Any], answer: str) -> bool:
    """A search-and-pick box. Lists of places add the region, so there the start is enough."""
    box = _at(frame, field["ref"])
    is_place = re.search(r"(?i)\b(?:location|city|country)\b", field["label"])
    for part in answer.split("; "):
        box.click(timeout=5_000)
        box.fill(part[:60], timeout=5_000)
        options = frame.get_by_role("option")
        try:
            options.first.wait_for(state="visible", timeout=5_000)
        except Exception:
            box.fill("")
            return False
        texts = [" ".join(t.split()) for t in options.all_inner_texts()]
        at = next((i for i, t in enumerate(texts) if fold(t) == fold(part)), None)
        if at is None and is_place:
            at = next(
                (i for i, t in enumerate(texts) if re.match(rf"{re.escape(fold(part))}\b", fold(t))), None
            )
        if at is None:
            box.fill("")
            box.press("Escape")
            return False
        options.nth(at).click(timeout=5_000)
    return True


def send_button(frame: Any) -> Any | None:
    """The form's one visible send button. Two candidates are as good as none."""
    found = [b for b in frame.get_by_role("button", name=_SEND).all() if b.is_visible() and b.is_enabled()]
    if len(found) > 1:
        found = [b for b in found if re.search(r"(?i)submit|send", b.inner_text())]
    return found[0] if len(found) == 1 else None


def record_applied(approval: dict[str, Any]) -> None:
    """Move the application to `applied` in the tracker. A problem there must not hide that it was sent."""
    from career_buddy.coach import applications
    from career_buddy.storage.store import Store

    store, today = Store(), clock.today_local()
    note = f"Sent with {approval['file_name']}"
    try:
        tracked = next(
            (row for row in applications.latest(store) if row["job_id"] == approval["job_id"]), None
        )
        if tracked:
            applications.update(store, tracked["app_id"], status="applied", today=today)
        else:
            applications.add(
                store, approval["job_id"], approval["company"], approval["title"], approval["posting_url"],
                "applied", note, None, today,
            )  # fmt: skip
    except Exception:
        log.exception("the application was sent, but the tracker could not be updated")


def open_window(playwright: Any) -> Any:
    """The installed Edge or Chrome with a profile of its own, so my sign-ins to job sites are kept there."""
    folder = vault.folder() / "browser"
    folder.mkdir(parents=True, exist_ok=True)
    for channel in BROWSERS:
        try:
            return playwright.chromium.launch_persistent_context(
                str(folder), channel=channel, headless=False, no_viewport=True
            )
        except Exception as exc:  # not installed under this name, so try the next
            last = exc
    raise PrintingFailed(NO_BROWSER) from last


def main(job_id: str) -> None:
    logging.basicConfig(level=logging.INFO)
    try:
        approval = package.approved(job_id)
        resume = package.path(job_id, package.RESUME).read_bytes()
    except package.NotApproved as exc:
        package.report(job_id, "failed", str(exc))
        return
    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as playwright:
            context = open_window(playwright)
            helper = Helper(context, approval, resume)
            if helper.run() == "sent" and context.pages:
                context.pages[0].wait_for_timeout(15_000)  # time to read the site's own confirmation
            context.close()
    except PrintingFailed as exc:
        package.report(job_id, "failed", str(exc))
    except Exception:
        log.exception("the helper stopped")
        if not package.was_sent(job_id):
            package.report(
                job_id, "failed", "The helper stopped unexpectedly. Nothing was confirmed as sent."
            )


if __name__ == "__main__":
    main(sys.argv[1])
