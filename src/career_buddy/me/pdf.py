"""Print a resume to PDF with the browser that is already on this computer.

One column of real text in a common font, because the programs that sort applications read text, not
layout. The browser runs in its own process: Streamlit's threads cannot host one safely on Windows.
"""

from __future__ import annotations

import base64
import contextlib
import html
import io
import json
import re
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import pypdf

from career_buddy import config
from career_buddy.me.resume import Resume

TIMEOUT_SECONDS = 90
BROWSERS = ("msedge", "chrome", "chromium")
NO_BROWSER = "No Microsoft Edge or Google Chrome was found on this computer. Install one of them first."
_CSS = """
@page { size: A4; margin: 13mm 15mm; }
* { box-sizing: border-box; }
body { margin: 0; font: 10pt/1.38 Calibri, Carlito, "Segoe UI", Arial, sans-serif; color: #111; font-variant-ligatures: none; }
@media screen { body { width: 210mm; min-height: 297mm; padding: 13mm 15mm; background: #fff; } }
h1 { margin: 0; font-size: 20pt; line-height: 1.15; font-weight: 700; }
.contact { margin: 1.5mm 0 0; color: #333; overflow: hidden; }
/* Every detail has a line before it. The first on each row is moved out of sight, however the row wraps. */
.contact div { margin-left: -5mm; }
.contact span { display: inline-block; }
.contact span::before { content: "|"; display: inline-block; width: 5mm; text-align: center; color: #888; }
h2 { margin: 4mm 0 1.2mm; padding-bottom: .6mm; border-bottom: .3mm solid #444; font-size: 11.5pt; font-weight: 700; break-after: avoid; }
.entry { margin-top: 1.6mm; break-inside: avoid; }
.head { display: flex; justify-content: space-between; gap: 6mm; }
.head b { font-size: 10.5pt; }
.dates { white-space: nowrap; color: #333; }
p { margin: 0; }
ul { margin: .4mm 0 0; padding-left: 4.5mm; }
li { margin: .3mm 0; }
a { color: inherit; text-decoration: none; }
.link { color: #333; }
"""


@dataclass(frozen=True)
class Printed:
    pdf: bytes
    picture: bytes  # what the pages look like, for the preview
    pages: int
    version: int  # which of the given versions was used


class PrintingFailed(RuntimeError):
    """The browser could not print. The message says what to do."""


def launch(playwright: Any, **options: Any) -> Any:
    """Start the installed Edge or Chrome. It is never disguised as anything else."""
    for channel in BROWSERS:
        try:
            return playwright.chromium.launch(channel=channel, **options)
        except Exception as exc:  # not installed under this name, so try the next
            last = exc
    raise PrintingFailed(NO_BROWSER) from last


def _bold_label(line: str) -> str:
    """'Languages: Python, SQL' with the label in bold."""
    label, colon, rest = line.partition(":")
    if colon and len(label) <= 40 and rest.strip() and "//" not in line[: len(label) + 3]:
        return f"<b>{html.escape(label)}:</b>{html.escape(rest)}"
    return html.escape(line)


def _linked(text: str) -> str:
    """Contact details, clickable when they are an address."""
    shown = html.escape(re.sub(r"(?i)^https?://(?:www\.)?", "", text))
    if re.fullmatch(r"(?i)[\w.+-]+@[\w-]+\.[\w.-]+", text):
        return f'<a href="mailto:{html.escape(text)}">{shown}</a>'
    if re.fullmatch(r"(?i)(?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s\"'<>]*)?", text):
        address = text if text.lower().startswith("http") else f"https://{text}"
        return f'<a href="{html.escape(address)}">{shown}</a>'
    return shown


def to_html(resume: Resume) -> str:
    """The printed page. Everything from the resume is escaped."""
    out = [f"<h1>{html.escape(resume.name)}</h1>"]
    if resume.contacts:
        details = "".join(f"<span>{_linked(contact)}</span>" for contact in resume.contacts)
        out.append(f'<div class="contact"><div>{details}</div></div>')
    for section in resume.sections:
        if not section.lines and not section.entries:
            continue
        out.append(f"<h2>{html.escape(section.name)}</h2>")
        if section.lines:
            if section.kind in ("summary", "skills"):
                out += [
                    f"<p>{_bold_label(line) if section.kind == 'skills' else html.escape(line)}</p>"
                    for line in section.lines
                ]
            else:
                out.append(
                    "<ul>" + "".join(f"<li>{_bold_label(line)}</li>" for line in section.lines) + "</ul>"
                )
        for entry in section.entries:
            detail = f", {html.escape(entry.detail)}" if entry.detail else ""
            link = f' <span class="link">({_linked(entry.link)})</span>' if entry.link else ""
            out.append(
                f'<div class="entry"><div class="head"><span><b>{html.escape(entry.title)}</b>{detail}{link}</span>'
                f'<span class="dates">{html.escape(entry.dates)}</span></div>'
            )
            if entry.bullets:
                out.append(
                    "<ul>" + "".join(f"<li>{html.escape(bullet)}</li>" for bullet in entry.bullets) + "</ul>"
                )
            out.append("</div>")
    title = html.escape(f"{resume.name} resume")
    return (
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
        f"<style>{_CSS}</style></head><body>{''.join(out)}</body></html>"
    )


def print_first_that_fits(versions: Sequence[Resume]) -> Printed:
    """Print the first version that fits on one page, or the last one when none does."""
    printer = subprocess.Popen(
        [sys.executable, "-m", "career_buddy.me.pdf"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", cwd=config.home(),
    )  # fmt: skip
    too_long = threading.Timer(TIMEOUT_SECONDS, printer.kill)
    too_long.start()
    try:
        with contextlib.suppress(OSError):  # it ended early, so there is no answer to read either
            printer.stdin.write(json.dumps([to_html(version) for version in versions]))
            printer.stdin.close()
        answered = printer.stdout.readline()
    finally:
        too_long.cancel()
    # Edge sometimes needs half a minute to close. Nobody has to wait for that.
    threading.Thread(target=_let_it_close, args=(printer,), daemon=True).start()
    try:
        answer = json.loads(answered)
    except ValueError as exc:
        raise PrintingFailed("The PDF could not be made. Close the browser windows and try again.") from exc
    if "error" in answer:
        raise PrintingFailed(answer["error"])
    return Printed(
        base64.b64decode(answer["pdf"]),
        base64.b64decode(answer["picture"]),
        answer["pages"],
        answer["version"],
    )


def _let_it_close(printer: subprocess.Popen) -> None:
    try:
        printer.wait(TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        printer.kill()
    printer.stdout.close()


def _print(pages: list[str], answer: Callable[[dict[str, Any]], None]) -> None:
    """Print, hand over the result, and only then close the browser."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = launch(playwright, headless=True)
        # The page is our own text, so it needs no scripts and no network.
        context = browser.new_context(
            java_script_enabled=False,
            offline=True,
            viewport={"width": 794, "height": 1123},
            device_scale_factor=2,
        )
        page = context.new_page()
        version = -1
        count = 0
        while count != 1 and version + 1 < len(pages):
            version += 1
            page.set_content(pages[version])
            pdf = page.pdf(prefer_css_page_size=True, print_background=True)
            count = len(pypdf.PdfReader(io.BytesIO(pdf)).pages)
        picture = page.screenshot(full_page=True, type="png")
        answer({
            "pdf": base64.b64encode(pdf).decode(), "picture": base64.b64encode(picture).decode(),
            "pages": count, "version": version,
        })  # fmt: skip
        browser.close()


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8")
    try:
        _print(json.loads(sys.stdin.read()), _say)
    except PrintingFailed as exc:
        _say({"error": str(exc)})


def _say(answer: dict[str, Any]) -> None:
    print(json.dumps(answer), flush=True)


if __name__ == "__main__":
    main()
