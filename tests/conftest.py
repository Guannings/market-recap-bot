"""Nothing a test does may leave this machine or touch the bot's own records.

The bot fetches prices and feeds, sends mail through Gmail and keeps two state
files next to itself. A test that reached any of them by accident would send a
real email or change what the next recap skips, so every test runs with the
network refused, the mail classes replaced, the state files pointed at a
temporary folder and the mail settings removed from the environment.
"""
import smtplib
import socket

import pytest

import market_recap as m


class LeftTheMachine(BaseException):
    """Not an Exception: the bot catches Exception in many places, and this must not be caught."""


def _refuse(*args, **kwargs):
    raise LeftTheMachine("a test tried to use the network or to send mail")


@pytest.fixture(autouse=True)
def nothing_leaves_this_machine(monkeypatch, tmp_path):
    monkeypatch.setattr(socket.socket, "connect", _refuse)
    monkeypatch.setattr(socket, "getaddrinfo", _refuse)
    monkeypatch.setattr(socket, "create_connection", _refuse)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _refuse)       # a test that sends brings its own recorder
    monkeypatch.setattr(smtplib, "SMTP", _refuse)
    monkeypatch.setattr(m, "STATE_PATH", str(tmp_path / "sent_news.json"))
    monkeypatch.setattr(m, "LAST_SENT_PATH", str(tmp_path / "last_sent.json"))
    for name in ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "RECIPIENTS", "FRED_API_KEY"):
        monkeypatch.delenv(name, raising=False)


class MailRecorder:
    """Stands in for smtplib.SMTP_SSL and writes down what it was asked to do."""

    calls: list = []
    fail_first = 0
    refuse: dict = {}           # what sendmail() answers: the recipients the server would not take
    quit_error = None           # raised by quit(), after the message has been taken
    quits = 0

    def __init__(self, host, port, timeout=None, context=None):
        type(self).calls.append(("connect", host, port, timeout, context))
        if len([c for c in type(self).calls if c[0] == "connect"]) <= type(self).fail_first:
            raise OSError("connection refused")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.quit()
        return False

    def login(self, user, password):
        type(self).calls.append(("login", user, password))

    def sendmail(self, sender, to, text):
        type(self).calls.append(("sendmail", sender, tuple(to), text))
        return dict(type(self).refuse)

    def quit(self):
        type(self).quits += 1
        if type(self).quit_error is not None:
            raise type(self).quit_error


@pytest.fixture
def recorder(monkeypatch):
    """A mail login made of example values and a recorder in place of Gmail."""
    import time

    MailRecorder.calls, MailRecorder.fail_first = [], 0
    MailRecorder.refuse, MailRecorder.quit_error, MailRecorder.quits = {}, None, 0
    monkeypatch.setattr(m.smtplib, "SMTP_SSL", MailRecorder)
    monkeypatch.setenv("GMAIL_ADDRESS", "bot@example.test")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "not-a-real-password")
    monkeypatch.setenv("RECIPIENTS", "one@example.test, two@example.test")
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    return MailRecorder
