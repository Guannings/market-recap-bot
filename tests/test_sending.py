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


def test_no_address_is_printed_by_a_send(recorder, capsys):
    """On GitHub the run's log is public, and only a text equal to a whole secret is hidden
    there: "a@x, b@y" printed with a space is not the secret "a@x,b@y"."""
    m.send_email("s", "t", "<p>h</p>")
    out = capsys.readouterr()
    assert out.out == "Sent to 2 recipients.\n"
    assert "@" not in out.out + out.err


def test_a_refusal_that_names_an_address_is_printed_without_it(recorder, capsys, monkeypatch):
    import smtplib

    def refuse(self, sender, to, text):
        raise smtplib.SMTPRecipientsRefused({"one@example.test": (550, b"5.1.1 no such user one@example.test")})

    monkeypatch.setattr(recorder, "sendmail", refuse)
    with pytest.raises(SystemExit) as stop:
        m.send_email("s", "t", "<p>h</p>")
    printed = capsys.readouterr().err + str(stop.value)
    assert "@" not in printed and "example.test" not in printed
    assert printed.count("<address>") >= 4 and "550" in printed          # what went wrong is still there
    assert m._no_addresses("to a.b+c@mail.example.co.uk and x_y@z.io now") == "to <address> and <address> now"


def test_a_message_gmail_has_taken_is_sent_whatever_the_goodbye_brings(recorder, capsys):
    """Leaving the `with` block sends QUIT, and a reply other than 221 raised: the send counted as
    failed and was made again. A stand-in that answered 421 took the message three times."""
    import smtplib

    recorder.quit_error = smtplib.SMTPResponseException(421, b"4.7.0 try again later")
    m.send_email("s", "t", "<p>h</p>")
    assert [c[0] for c in recorder.calls] == ["connect", "login", "sendmail"] and recorder.quits == 1
    assert capsys.readouterr().out == "Sent to 2 recipients.\n"


def test_the_connection_is_closed_after_a_failed_attempt_too(recorder, monkeypatch):
    def refuse_login(self, user, password):
        raise OSError("no")

    monkeypatch.setattr(recorder, "login", refuse_login)
    with pytest.raises(SystemExit, match="Email send failed after retries"):
        m.send_email("s", "t", "<p>h</p>")
    assert recorder.quits == 3


def test_recipients_the_server_would_not_take_are_counted_not_named(recorder, capsys):
    recorder.refuse = {"two@example.test": (550, b"5.1.1 no such user")}
    m.send_email("s", "t", "<p>h</p>")
    out = capsys.readouterr()
    assert out.out == "Sent to 1 recipient.\n" and out.err == "  ! 1 of 2 recipients were refused\n"
    assert "@" not in out.out + out.err


@pytest.mark.parametrize("address", [
    "one@example.test", "o'brien@example.org", '"john doe"@example.org', "user@[192.0.2.7]", "jörg@exämple.de",
    "someone@localhost", "a.b+c@mail.example.co.uk", "<x_y@z.io>",
])
def test_no_form_of_address_survives_in_a_printed_error(address):
    printed = m._no_addresses(f"550 5.1.1 mailbox {address} does not exist; relay for {address}, denied")
    assert "@" not in printed and "550 5.1.1 mailbox" in printed and "denied" in printed
    for piece in ("example", "localhost", "192.0.2.7", "exämple", "z.io"):
        assert piece not in printed


# ----------------------------- a Python with no certificate authorities ------


def empty_store(monkeypatch):
    """What `ssl.create_default_context()` gives on the python.org build for macOS before its
    "Install Certificates" command has been run: a context that checks, and knows no authority."""
    monkeypatch.setattr(ssl, "create_default_context", lambda *a, **k: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
    assert ssl.create_default_context().cert_store_stats()["x509_ca"] == 0


def test_a_python_without_certificate_authorities_gets_certifis(monkeypatch):
    """With an empty list every login was refused, the alert's too: silence. (On origin/main such a
    Python sent, unchecked.)"""
    empty_store(monkeypatch)
    context = m.gmail_tls()
    assert context.cert_store_stats()["x509_ca"] > 100              # certifi's list
    assert context.check_hostname is True and context.verify_mode == ssl.CERT_REQUIRED


def test_without_certifi_the_login_is_still_never_unchecked(monkeypatch):
    import builtins
    real_import = builtins.__import__

    def no_certifi(name, *args, **kwargs):
        if name == "certifi":
            raise ImportError("not installed")
        return real_import(name, *args, **kwargs)

    empty_store(monkeypatch)
    monkeypatch.setattr(builtins, "__import__", no_certifi)
    context = m.gmail_tls()
    assert context.cert_store_stats()["x509_ca"] == 0
    assert context.check_hostname is True and context.verify_mode == ssl.CERT_REQUIRED      # it fails; it does not skip


def test_a_python_with_its_own_authorities_keeps_them():
    default = ssl.create_default_context().cert_store_stats()
    if default["x509_ca"]:                                           # this machine's Python has a list of its own
        assert m.gmail_tls().cert_store_stats() == default


def test_the_feeds_and_the_data_sources_are_read_with_the_same_settings(monkeypatch):
    import urllib.request

    handlers = m._https_handlers()
    assert len(handlers) == 1 and isinstance(handlers[0], urllib.request.HTTPSHandler)
    assert handlers[0]._context.check_hostname is True and handlers[0]._context.verify_mode == ssl.CERT_REQUIRED
    seen = {}

    class Parser:                                                    # stands in for the feedparser module
        @staticmethod
        def parse(url, **kwargs):
            seen[url] = kwargs
            return "parsed"

    import sys
    monkeypatch.setitem(sys.modules, "feedparser", Parser)
    monkeypatch.setattr(m, "_FEED_CACHE", {})
    assert m._parse_feed("https://feeds.example.test/rss") == "parsed"
    assert m._parse_feed("https://feeds.example.test/rss") == "parsed" and len(seen) == 1       # read once a run
    (handler,) = seen["https://feeds.example.test/rss"]["handlers"]
    assert isinstance(handler, urllib.request.HTTPSHandler) and handler._context.verify_mode == ssl.CERT_REQUIRED


def test_a_json_request_goes_through_the_checking_opener(monkeypatch):
    import io
    import urllib.request

    asked = {}

    class Opener:
        def open(self, request, timeout=None):
            asked["url"], asked["timeout"], asked["agent"] = request.full_url, timeout, request.get_header("User-agent")
            return io.BytesIO(b'{"data": [1, 2]}')

    def build(*handlers):
        asked["handlers"] = handlers
        return Opener()

    monkeypatch.setattr(urllib.request, "build_opener", build)
    assert m._get_json("https://api.example.test/v1", {"a": "1,2", "b": "x y"}) == {"data": [1, 2]}
    assert asked["url"] == "https://api.example.test/v1?a=1,2&b=x+y" and asked["timeout"] == 12
    assert asked["agent"] == "market-recap-bot/1.0"
    (handler,) = asked["handlers"]
    assert isinstance(handler, urllib.request.HTTPSHandler) and handler._context.check_hostname is True
