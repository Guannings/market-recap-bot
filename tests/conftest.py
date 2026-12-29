"""Nothing a test does may leave this machine or touch the bot's own records.

The bot fetches prices and feeds, sends mail through Gmail and keeps two record
files. A test that reached any of them by accident would send a real email or
change what the next recap skips. So, before every test:

  - Python's sockets refuse to connect, to send and to look a name up;
  - the price library is refused by name. yfinance talks to Yahoo through
    libcurl, which never touches Python's sockets: with the sockets alone
    refused, a test that forgot to replace the fetch read live prices, and the
    suite stayed green (shown by an independent review);
  - urllib's opener, which the feed parser and the bot's own requests use, is
    refused;
  - the two mail classes are refused (a test that sends brings a recorder);
  - the two record files are pointed at a temporary folder, twice over: by
    name for each test, and through MARKET_RECAP_STATE_DIR for the whole
    session, so that a test which loads the module again still cannot reach
    the real ones;
  - the mail settings are removed from the environment.

A refusal is raised as a BaseException: the bot catches Exception in many
places, and this must not be caught.
"""
import os
import shutil
import smtplib
import socket
import tempfile
import urllib.request

import pytest

# Before the bot is imported: it reads this when it is loaded (and loaded again).
_SESSION_STATE = tempfile.mkdtemp(prefix="market-recap-tests-")
os.environ["MARKET_RECAP_STATE_DIR"] = _SESSION_STATE

import market_recap as m  # noqa: E402


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_SESSION_STATE, ignore_errors=True)


class LeftTheMachine(BaseException):
    """Not an Exception: the bot catches Exception in many places, and this must not be caught."""


def _refuse(*args, **kwargs):
    raise LeftTheMachine("a test tried to use the network or to send mail")


@pytest.fixture(autouse=True)
def nothing_leaves_this_machine(monkeypatch, tmp_path):
    for name in ("connect", "connect_ex", "sendto", "sendmsg"):
        monkeypatch.setattr(socket.socket, name, _refuse)
    for name in ("getaddrinfo", "create_connection", "gethostbyname", "gethostbyname_ex", "gethostbyaddr", "getnameinfo"):
        monkeypatch.setattr(socket, name, _refuse)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", _refuse)
    try:                                                    # the price library and what it fetches with
        import yfinance
        monkeypatch.setattr(yfinance, "download", _refuse)
        monkeypatch.setattr(yfinance, "Ticker", _refuse)
    except ImportError:
        pass
    try:
        import curl_cffi
        import curl_cffi.requests
        monkeypatch.setattr(curl_cffi.Curl, "perform", _refuse)
        monkeypatch.setattr(curl_cffi.requests.Session, "request", _refuse)
    except (ImportError, AttributeError):
        pass
    monkeypatch.setattr(smtplib, "SMTP_SSL", _refuse)       # a test that sends brings its own recorder
    monkeypatch.setattr(smtplib, "SMTP", _refuse)
    monkeypatch.setattr(m, "STATE_PATH", str(tmp_path / "sent_news.json"))
    monkeypatch.setattr(m, "LAST_SENT_PATH", str(tmp_path / "last_sent.json"))
    for name in ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "RECIPIENTS", "FRED_API_KEY"):
        monkeypatch.delenv(name, raising=False)


class MailRecorder:
    """Stands in for smtplib.SMTP_SSL and writes down what it was asked to do."""

    calls: list = []
    fail_first = 0              # how many connections fail before one works
    connect_error = None        # what a failed connection raises (a refused connection when not set)
    login_error = None          # raised by login()
    refuse: dict = {}           # what sendmail() answers: the recipients the server would not take
    quit_error = None           # raised by quit(), after the message has been taken
    quits = 0

    def __init__(self, host, port, timeout=None, context=None):
        type(self).calls.append(("connect", host, port, timeout, context))
        if len([c for c in type(self).calls if c[0] == "connect"]) <= type(self).fail_first:
            raise type(self).connect_error or OSError("connection refused")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.quit()
        return False

    def login(self, user, password):
        type(self).calls.append(("login", user, password))
        if type(self).login_error is not None:
            raise type(self).login_error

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
    MailRecorder.connect_error = MailRecorder.login_error = None
    monkeypatch.setattr(m.smtplib, "SMTP_SSL", MailRecorder)
    monkeypatch.setenv("GMAIL_ADDRESS", "bot@example.test")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "not-a-real-password")
    monkeypatch.setenv("RECIPIENTS", "one@example.test, two@example.test")
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    return MailRecorder
