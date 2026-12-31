"""The mailbox for job alerts, against a made-up mail server. No real mailbox was ever used."""

from __future__ import annotations

import imaplib
from datetime import datetime
from email.message import EmailMessage

import pytest

from career_buddy import config
from career_buddy.sources import email_alerts, mailbox

NOW = datetime(2027, 1, 5, 6, 0)
PASSWORD = "zzmadeuppassword"


def mail(sender: str, body: str) -> bytes:
    message = EmailMessage()
    message["From"], message["Subject"] = sender, "New internships"
    message.set_content(body, subtype="html")
    return bytes(message)


INTERNSHALA = mail(
    "Internshala <alerts@mail.internshala.com>",
    '<a href="https://internshala.com/internship/detail/data-science-at-acme1">Data Science</a><div>Acme Labs</div><div>Pune</div>',
)
FORGED = mail(
    "LinkedIn <jobs@linkedin.com.example.org>", '<a href="https://x.example/1">ML Intern at Evil</a>'
)


class Server:
    """Behaves like `imaplib.IMAP4_SSL` and writes down what it was asked."""

    def __init__(self, mails: dict[str, list[bytes]] | None = None, refuse: bool = False):
        self.mails, self.refuse, self.calls = mails or {}, refuse, []

    def __call__(self, host, **_kwargs):
        self.calls.append(("connect", host))
        return self

    def login(self, address, password):
        if self.refuse:
            raise imaplib.IMAP4.error(f"bad login {address} {password}")

    def select(self, folder, readonly=False):
        self.calls.append(("select", folder, readonly))
        return "OK", [b"1"]

    def search(self, _charset, *words):
        self.calls.append(("search", *words))
        self.site = words[3].strip('"')
        numbers = range(1, len(self.mails.get(self.site, [])) + 1)
        return "OK", [b" ".join(str(n).encode() for n in numbers)]

    def fetch(self, number, what):
        self.calls.append(("fetch", what))
        return "OK", [(b"1 (BODY[] {9}", self.mails[self.site][int(number) - 1]), b")"]

    def logout(self):
        self.calls.append(("logout",))


@pytest.fixture
def connected(buddy_home):
    config.save_secret("MAIL_ADDRESS", "zz.person+jobs@gmail.com")
    config.save_secret("MAIL_PASSWORD", PASSWORD)


def test_only_known_senders_are_read_and_nothing_is_changed(connected):
    server = Server({"internshala.com": [INTERNSHALA], "linkedin.com": [FORGED]})
    (message,) = mailbox.messages(NOW, server)
    assert "internshala" in message["From"]
    assert ("connect", "imap.gmail.com") in server.calls and ("select", "INBOX", True) in server.calls
    assert all(call[1] == "(BODY.PEEK[])" for call in server.calls if call[0] == "fetch")
    searches = [call for call in server.calls if call[0] == "search"]
    assert len(searches) == len(mailbox.SENDERS) and all(call[2] == "22-Dec-2026" for call in searches)
    assert server.calls[-1] == ("logout",)


def test_a_refused_sign_in_never_shows_the_password(connected):
    with pytest.raises(mailbox.MailboxError) as problem:
        mailbox.messages(NOW, Server(refuse=True))
    assert PASSWORD not in str(problem.value) and "zz.person" not in str(problem.value)
    assert problem.value.__suppress_context__


def test_alerts_become_private_jobs(connected, store, monkeypatch):
    server = Server({"internshala.com": [INTERNSHALA]})
    real = mailbox.messages
    monkeypatch.setattr(mailbox, "messages", lambda now: real(now, server))
    email_alerts.collect(store, NOW)
    (job,) = store.read("jobs")
    assert (job["title"], job["company_name"], job["country"]) == ("Data Science", "Acme Labs", "IN")
    assert job["employment_type"] == "Internship" and job["private_only"]
    assert store.read("runs")[0]["status"] == "ok"


def test_mails_without_a_readable_job_are_reported(connected, store, monkeypatch):
    messages = mailbox.messages(NOW, Server({"naukri.com": [mail("a@naukri.com", "<p>Hello</p>")]}))
    monkeypatch.setattr(mailbox, "messages", lambda _now: messages)
    email_alerts.collect(store, NOW)
    (run,) = store.read("runs")
    assert run["status"] == "partial" and "no job found in 1 alert mails" in run["error"]


def test_a_broken_mailbox_is_a_failure(connected, store, monkeypatch):
    def broken(_now):
        raise mailbox.MailboxError("The mail server did not answer.")

    monkeypatch.setattr(mailbox, "messages", broken)
    email_alerts.collect(store, NOW)
    assert store.read("runs")[0]["status"] == "failed"


def test_servers():
    assert mailbox.server_for("a@gmail.com") == "imap.gmail.com"
    assert mailbox.server_for("a@college.edu", " imap.college.edu ") == "imap.college.edu"
    for address, typed in (
        ("nobody", ""),
        ("a@college.edu", ""),
        ("a@college.edu", "http://x"),
        ("a@outlook.com", ""),
    ):
        with pytest.raises(ValueError):
            mailbox.server_for(address, typed)
