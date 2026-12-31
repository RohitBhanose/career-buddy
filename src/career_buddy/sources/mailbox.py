"""Job-alert emails, read straight from my mailbox.

This is how posts from sites that programs may not read reach the app: I ask the site for alerts, and it sends
them to me. The mailbox is opened read-only, only mails from the senders below are fetched, and nothing is
marked, moved, deleted or saved to disk. The address and the app password stay in `.env`.
"""

from __future__ import annotations

import contextlib
import imaplib
import re
import ssl
from collections.abc import Callable
from datetime import datetime, timedelta
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parseaddr
from typing import Any

from career_buddy import config

SENDERS = (
    "internshala.com", "unstop.com", "linkedin.com", "naukri.com", "indeed.com", "glassdoor.com",
    "foundit.in", "instahyre.com", "cutshort.io", "wellfound.com", "hirist.tech", "iimjobs.com",
)  # fmt: skip
DAYS_BACK = 14  # read again every day, so that better rules also find what they missed before
MOST_PER_SENDER = 60
MOST_BYTES = 2_000_000
SERVERS = {
    "gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com",
    "yahoo.com": "imap.mail.yahoo.com", "yahoo.in": "imap.mail.yahoo.com", "yahoo.co.in": "imap.mail.yahoo.com",
    "icloud.com": "imap.mail.me.com", "zoho.com": "imap.zoho.com", "zohomail.in": "imap.zoho.in",
}  # fmt: skip
# Microsoft takes no app passwords for these, only a sign-in that this app does not offer.
NOT_POSSIBLE = ("outlook.com", "hotmail.com", "live.com", "msn.com")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class MailboxError(Exception):
    """A message for people. It never holds the password or the words of the server."""


def is_on() -> bool:
    return bool(config.secret("MAIL_ADDRESS") and config.secret("MAIL_PASSWORD"))


def server_for(address: str, typed: str = "") -> str:
    """The mail server of an address. Raises ValueError with a message for the person who typed it."""
    domain = address.rpartition("@")[2].lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", address, re.IGNORECASE):
        raise ValueError("This is not a complete email address.")
    if domain in NOT_POSSIBLE:
        raise ValueError(
            "Outlook and Hotmail do not allow this way of reading mail. Let the job sites write to a Gmail address."
        )
    server = typed.strip().lower() or SERVERS.get(domain, "")
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", server):
        raise ValueError("Fill in the mail server (IMAP) of your provider, for example imap.gmail.com.")
    return server


def _open(address: str, password: str, server: str, connect: Callable[..., Any]) -> Any:
    try:
        box = connect(server, ssl_context=ssl.create_default_context(), timeout=30)
    except (OSError, imaplib.IMAP4.error):
        raise MailboxError("The mail server did not answer.") from None
    try:
        box.login(address, password)
        answer, _ = box.select("INBOX", readonly=True)
    except imaplib.IMAP4.error:  # its text can repeat what was typed
        _close(box)
        raise MailboxError("The mailbox did not accept this address and app password.") from None
    except OSError:
        raise MailboxError("The connection to the mail server broke.") from None
    if answer != "OK":
        _close(box)
        raise MailboxError("The inbox could not be opened.")
    return box


def _close(box: Any) -> None:
    with contextlib.suppress(OSError, imaplib.IMAP4.error):
        box.logout()


def check(address: str, password: str, server: str, connect: Callable[..., Any] = imaplib.IMAP4_SSL) -> None:
    """Sign in once and leave again. Raises MailboxError when that does not work."""
    _close(_open(address, password, server, connect))


def _from(message: EmailMessage) -> str | None:
    """The sender's site when it is one of ours. "linkedin.com.example.org" is not LinkedIn."""
    domain = parseaddr(str(message.get("From", "")))[1].rpartition("@")[2].lower()
    return next((site for site in SENDERS if domain == site or domain.endswith(f".{site}")), None)


def messages(now: datetime, connect: Callable[..., Any] = imaplib.IMAP4_SSL) -> list[EmailMessage]:
    """The job alerts of the last two weeks."""
    address, password = config.secret("MAIL_ADDRESS"), config.secret("MAIL_PASSWORD")
    server = server_for(address, config.settings().get("mailbox", {}).get("server") or "")
    since = now - timedelta(days=DAYS_BACK)
    day = f"{since.day:02}-{_MONTHS[since.month - 1]}-{since.year}"  # always English, whatever the computer speaks
    box = _open(address, password, server, connect)
    found: list[EmailMessage] = []
    try:
        for site in SENDERS:
            answer, numbers = box.search(None, "SINCE", day, "FROM", f'"{site}"', "SMALLER", str(MOST_BYTES))
            if answer != "OK" or not numbers or not numbers[0]:
                continue
            for number in numbers[0].split()[-MOST_PER_SENDER:]:
                answer, parts = box.fetch(number, "(BODY.PEEK[])")  # PEEK leaves the mail unread
                body = next((part[1] for part in parts or [] if isinstance(part, tuple)), None)
                if answer != "OK" or not body:
                    continue
                message = BytesParser(policy=policy.default).parsebytes(body)
                if _from(message):
                    found.append(message)
    except (OSError, imaplib.IMAP4.error):
        raise MailboxError("The connection to the mailbox broke while the alerts were read.") from None
    finally:
        _close(box)
    return found
