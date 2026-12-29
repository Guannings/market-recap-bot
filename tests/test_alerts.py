"""The three pieces of Python that log in to Gmail outside the bot, run against the mail stand-in.

The failure alert in `mac/run_due.sh`, the failure alert in the workflow and the delivery test in
`mac/install.sh` are Python written inside a shell script or a YAML file. The scripts around them
are not run here (see tests/test_jobs.py for `run_due.sh` with a stand-in for Python): only this
Python is, with `smtplib.SMTP_SSL` replaced by the recorder of the conftest and a login made of
example values. Until an independent review they were only compiled.
"""
import builtins
import email
import pathlib
import re
import ssl
import sys
import textwrap

import pytest

import market_recap as m

ROOT = pathlib.Path(__file__).resolve().parents[1]


def embedded(name, which=0):
    """The Python between <<'PYEOF' and PYEOF in a Mac script."""
    return re.findall(r"<<'PYEOF'[^\n]*\n(.*?)\nPYEOF", (ROOT / "mac" / name).read_text(encoding="utf-8"), re.S)[which]


def workflow_alert():
    text = (ROOT / ".github" / "workflows" / "recap.yml").read_text(encoding="utf-8")
    (found,) = re.findall(r"<<'PY'\n(.*?)\n[ ]*PY\n", text, re.S)
    return textwrap.dedent(found)


def run(snippet, monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["-", *argv])
    exec(compile(snippet, "embedded", "exec"), {"__name__": "__embedded__"})


def the_message(recorder):
    connect, login, sendmail = recorder.calls
    msg = email.message_from_string(sendmail[3])
    body = msg.get_payload(decode=True).decode("utf-8")
    subject = str(email.header.make_header(email.header.decode_header(msg["Subject"])))
    return connect, login, sendmail, subject, " ".join(body.split())


def checks_the_server(connect):
    assert connect[:3] == ("connect", "smtp.gmail.com", 465)
    assert isinstance(connect[4], ssl.SSLContext) and connect[4].check_hostname is True
    assert connect[4].verify_mode == ssl.CERT_REQUIRED


# ----------------------------- mac/run_due.sh: the alert ---------------------


@pytest.mark.parametrize("why, said, not_said", [
    ("send", ["The us market recap could not be sent from", "after 3 attempts", "It will be tried again in about 30 minutes."],
     ["12 hours"]),
    ("norecord", ["The us market recap was NOT sent from", "cannot write its record", "It looks again in 12 hours."],
     ["after 3 attempts", "WAS sent"]),
    ("unrecorded", ["The us market recap WAS sent from", "could not record that", "sends nothing for the next 12 hours"],
     ["after 3 attempts", "was NOT sent"]),
])
def test_the_macs_alert_says_what_went_wrong(why, said, not_said, monkeypatch, recorder, capsys):
    run(embedded("run_due.sh"), monkeypatch, "us", why)
    connect, login, sendmail, subject, body = the_message(recorder)
    checks_the_server(connect)
    assert login == ("login", "bot@example.test", "not-a-real-password")
    assert sendmail[1:3] == ("bot@example.test", ("one@example.test", "two@example.test"))
    assert subject == "⚠️ Market Recap FAILED — check the Mac"
    for words in said + ["Details are in ~/Library/Logs/market-recap-bot.log on that Mac."]:
        assert words in body, words
    for words in not_said:
        assert words not in body, words
    assert capsys.readouterr().out == ""


def test_the_macs_alert_says_when_a_slot_has_had_its_last_try(monkeypatch, recorder):
    slot = m.latest_slot("us", m._utcnow())
    m.save_last_sent({"sent": {}, "attempts": {"us": (slot, m.MAX_ATTEMPTS_PER_SLOT)}})
    run(embedded("run_due.sh"), monkeypatch, "us", "send")
    assert "That was the last try for this recap; the next one is unaffected." in the_message(recorder)[4]
    recorder.calls.clear()
    m.save_last_sent({"sent": {}, "attempts": {"us": (slot, m.MAX_ATTEMPTS_PER_SLOT - 1)}})
    run(embedded("run_due.sh"), monkeypatch, "us", "send")
    assert "It will be tried again in about 30 minutes." in the_message(recorder)[4]


def test_the_macs_alert_goes_out_when_the_bot_itself_cannot_be_loaded(monkeypatch, recorder):
    """The alert is for a failure, and the failure may be the bot's own file."""
    real_import = builtins.__import__

    def broken(name, *args, **kwargs):
        if name == "market_recap":
            raise SyntaxError("market_recap.py is broken")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", broken)
    run(embedded("run_due.sh"), monkeypatch, "europe", "send")
    connect, _, sendmail, _, body = the_message(recorder)
    checks_the_server(connect)
    assert "The europe market recap could not be sent" in body and "tried again in about 30 minutes" in body


def test_the_macs_alert_goes_to_the_sender_when_no_recipient_is_set(monkeypatch, recorder):
    monkeypatch.setenv("RECIPIENTS", "")
    run(embedded("run_due.sh"), monkeypatch, "us", "send")
    assert the_message(recorder)[2][2] == ("bot@example.test",)


def test_without_a_login_the_macs_alert_tries_nothing(monkeypatch, recorder):
    monkeypatch.delenv("GMAIL_APP_PASSWORD")
    with pytest.raises(SystemExit, match="no Gmail login in .env"):
        run(embedded("run_due.sh"), monkeypatch, "us", "send")
    assert recorder.calls == []


def test_a_refused_alert_names_the_kind_of_error_and_no_address(monkeypatch, recorder, capsys):
    import smtplib

    recorder.login_error = smtplib.SMTPAuthenticationError(535, b"5.7.8 bad login for bot@example.test")
    for snippet, argv in ((embedded("run_due.sh"), ("us", "send")), (workflow_alert(), ())):
        recorder.calls.clear()
        with pytest.raises(SystemExit) as stop:
            run(snippet, monkeypatch, *argv)
        assert str(stop.value).endswith("failure alert could not be sent: SMTPAuthenticationError")
        assert "@" not in str(stop.value) and "@" not in "".join(capsys.readouterr())


# ----------------------------- the workflow's alert --------------------------


def test_the_workflows_alert_is_sent_over_a_checked_connection(monkeypatch, recorder, capsys):
    run(workflow_alert(), monkeypatch)
    connect, login, sendmail, subject, body = the_message(recorder)
    checks_the_server(connect)
    assert sendmail[1:3] == ("bot@example.test", ("one@example.test", "two@example.test"))
    assert subject == "⚠️ Market Recap FAILED — check the run"
    assert "A run of your market recap workflow failed." in body and "/actions/runs/" in body
    assert "after 3 attempts" not in body                     # any step may have failed, not only the send
    assert capsys.readouterr().out == "Failure alert sent.\n"


def test_the_workflows_alert_goes_to_the_sender_when_the_recipients_secret_is_not_set(monkeypatch, recorder):
    monkeypatch.setenv("RECIPIENTS", "")                      # how a secret that is not set arrives
    run(workflow_alert(), monkeypatch)
    assert the_message(recorder)[2][2] == ("bot@example.test",)


# ----------------------------- mac/install.sh: the delivery test -------------


def test_the_installers_delivery_test_goes_to_the_recipients(monkeypatch, recorder, capsys):
    run(embedded("install.sh", 0), monkeypatch)
    connect, login, sendmail, subject, body = the_message(recorder)
    checks_the_server(connect)
    assert sendmail[1:3] == ("bot@example.test", ("one@example.test", "two@example.test"))
    assert subject.startswith("Delivery test from the recap bot (") and "This is the delivery test the installer sends" in body
    out = capsys.readouterr().out
    assert out == "Gmail login: OK\ndelivery test sent to: one@example.test, two@example.test (check that inbox)\n"
    recorder.calls.clear()
    monkeypatch.setenv("RECIPIENTS", " ")
    run(embedded("install.sh", 0), monkeypatch)
    assert the_message(recorder)[2][2] == ("bot@example.test",)


@pytest.mark.parametrize("kind, printed", [
    ("certificate", "This Mac could not check Gmail's certificate (nothing was sent to it): unable to get local issuer certificate\n"),
    ("login", "Gmail refused the login: check GMAIL_ADDRESS and GMAIL_APP_PASSWORD in .env\n"),
    ("other", "The delivery test failed: OSError no route to <address>\n"),
])
def test_the_installer_says_which_thing_went_wrong(kind, printed, monkeypatch, recorder, capsys):
    """It said "Gmail refused the login ... fixed in .env" for all three."""
    import smtplib

    if kind == "certificate":
        error = ssl.SSLCertVerificationError(1, "certificate verify failed")
        error.verify_message = "unable to get local issuer certificate"
        recorder.fail_first, recorder.connect_error = 1, error
    elif kind == "login":
        recorder.login_error = smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")
    else:
        recorder.fail_first, recorder.connect_error = 1, OSError("no route to one@example.test")
    with pytest.raises(SystemExit) as stop:
        run(embedded("install.sh", 0), monkeypatch)
    assert stop.value.code == 1 and capsys.readouterr().out == printed
    assert not [c for c in recorder.calls if c[0] == "sendmail"]


def test_which_embedded_python_is_which():
    """The installer's second piece writes the two background jobs' files: it is never run here."""
    assert "smtplib.SMTP_SSL" in embedded("install.sh", 0) and "delivery test" in embedded("install.sh", 0)
    assert "plistlib.dump" in embedded("install.sh", 1) and "smtplib" not in embedded("install.sh", 1)
    assert "next {session:6} recap" in embedded("install.sh", 2)
    assert "smtplib.SMTP_SSL" in embedded("run_due.sh") and "sys.argv[2]" in embedded("run_due.sh")
