"""Sending: what goes to Gmail, over what kind of connection, and what happens when it fails.

No mail is sent here. `smtplib.SMTP_SSL` is replaced by a recorder, and the
conftest refuses the real one to every test.
"""
import pathlib
import re
import ssl

import pytest

import market_recap as m

ROOT = pathlib.Path(__file__).resolve().parents[1]


class Recorder:
    """Stands in for smtplib.SMTP_SSL and writes down what it was asked to do."""

    calls: list = []
    fail_first = 0

    def __init__(self, host, port, timeout=None, context=None):
        type(self).calls.append(("connect", host, port, timeout, context))
        if len([c for c in type(self).calls if c[0] == "connect"]) <= type(self).fail_first:
            raise OSError("connection refused")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, user, password):
        type(self).calls.append(("login", user, password))

    def sendmail(self, sender, to, text):
        type(self).calls.append(("sendmail", sender, tuple(to), text))


@pytest.fixture
def recorder(monkeypatch):
    Recorder.calls, Recorder.fail_first = [], 0
    monkeypatch.setattr(m.smtplib, "SMTP_SSL", Recorder)
    monkeypatch.setenv("GMAIL_ADDRESS", "bot@example.test")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "not-a-real-password")
    monkeypatch.setenv("RECIPIENTS", "one@example.test, two@example.test")
    import time
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    return Recorder


def test_the_login_goes_over_a_connection_that_checks_the_server(recorder):
    """smtplib.SMTP_SSL with no `context` checks neither the certificate nor the name on it
    (Python gives it an unverified one). The Gmail address and app password went out over that."""
    m.send_email("subject", "text body", "<p>html body</p>")
    connect, login, sendmail = recorder.calls
    assert connect[:4] == ("connect", "smtp.gmail.com", 465, 30)
    context = connect[4]
    assert isinstance(context, ssl.SSLContext)
    assert context.check_hostname is True and context.verify_mode == ssl.CERT_REQUIRED
    assert login == ("login", "bot@example.test", "not-a-real-password")
    assert sendmail[1:3] == ("bot@example.test", ("one@example.test", "two@example.test"))
    assert "Subject: subject" in sendmail[3] and "To: one@example.test, two@example.test" in sendmail[3]


def test_what_python_does_without_a_context():
    """The reason for the test above, checked against this Python and not taken on trust."""
    unverified = ssl._create_stdlib_context()
    assert unverified.check_hostname is False and unverified.verify_mode == ssl.CERT_NONE
    import inspect
    import smtplib
    source = inspect.getsource(smtplib)                 # (the conftest has replaced the class itself)
    body = source[source.index("class SMTP_SSL("):source.index("class LMTP(")]
    assert "context = ssl._create_stdlib_context(" in body


def test_a_failed_send_is_tried_three_times_and_then_stops_the_run(recorder, capsys):
    recorder.fail_first = 2
    m.send_email("s", "t", "<p>h</p>")
    assert [c[0] for c in recorder.calls] == ["connect", "connect", "connect", "login", "sendmail"]
    recorder.calls, recorder.fail_first = [], 99
    with pytest.raises(SystemExit, match="Email send failed after retries"):
        m.send_email("s", "t", "<p>h</p>")
    assert [c[0] for c in recorder.calls] == ["connect"] * 3


def test_without_a_login_nothing_is_attempted(recorder, monkeypatch):
    monkeypatch.delenv("GMAIL_APP_PASSWORD")
    with pytest.raises(SystemExit, match="GMAIL_ADDRESS and GMAIL_APP_PASSWORD"):
        m.send_email("s", "t", "<p>h</p>")
    assert recorder.calls == []


def test_every_gmail_login_in_the_repository_checks_the_server():
    """The workflow's failure alert and the two Mac scripts log in to Gmail on their own."""
    logins = {}
    for path in [ROOT / "market_recap.py", ROOT / ".github" / "workflows" / "recap.yml",
                 ROOT / "mac" / "run_due.sh", ROOT / "mac" / "install.sh"]:
        text = path.read_text(encoding="utf-8")
        calls = re.findall(r"smtplib\.SMTP_SSL\((?:[^()]|\([^()]*\))*\)", text)
        logins[path.name] = calls
        assert calls, path
        for call in calls:
            assert "context=" in call, (path.name, call)
    assert {name: len(calls) for name, calls in logins.items()} == {
        "market_recap.py": 1, "recap.yml": 1, "run_due.sh": 1, "install.sh": 1}
    # the alert in the workflow is plain Python in a YAML string: it has to import what it uses
    assert "import os, smtplib, ssl" in (ROOT / ".github" / "workflows" / "recap.yml").read_text(encoding="utf-8")


def test_the_python_inside_the_scripts_and_the_workflow_still_compiles():
    """These snippets send mail, so they are never run here. They can at least be compiled."""
    import textwrap

    found = 0
    for name in ("run_due.sh", "install.sh"):
        text = (ROOT / "mac" / name).read_text(encoding="utf-8")
        for snippet in re.findall(r"<<'PYEOF'[^\n]*\n(.*?)\nPYEOF", text, re.S):
            compile(snippet, f"{name} (embedded)", "exec")
            found += 1
    workflow = (ROOT / ".github" / "workflows" / "recap.yml").read_text(encoding="utf-8")
    for snippet in re.findall(r"<<'PY'\n(.*?)\n[ ]*PY\n", workflow, re.S):   # indented: it sits in a YAML block
        compile(textwrap.dedent(snippet), "recap.yml (embedded)", "exec")
        found += 1
    assert found >= 5
