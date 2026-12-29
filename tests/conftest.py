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
