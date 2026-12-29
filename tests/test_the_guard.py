"""The guard itself: what tests/conftest.py says cannot happen, tried.

An independent review got past the first version of the guard four ways (the price library, a
module loaded again, `connect_ex` and UDP, a name lookup). Each is tried here against this machine
only, or against a name that is never resolved, and has to be stopped.
"""
import importlib
import os
import pathlib
import socket
import urllib.request

import pytest

import market_recap as m
from conftest import LeftTheMachine

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_the_price_library_cannot_be_reached():
    """yfinance talks to Yahoo through libcurl, which never touches Python's sockets."""
    pytest.importorskip("yfinance")
    with pytest.raises(LeftTheMachine):
        m.fetch_bars("^GSPC", retries=1)
    with pytest.raises(LeftTheMachine):
        m.fetch_bars_batch(["^GSPC", "^DJI"])
    with pytest.raises(LeftTheMachine):
        m.fetch_all_bars(["^GSPC"])
    with pytest.raises(LeftTheMachine):
        m.fetch_crypto_quotes()


def test_the_library_under_the_price_library_cannot_be_reached():
    curl_cffi = pytest.importorskip("curl_cffi")
    import curl_cffi.requests
    with pytest.raises(LeftTheMachine):
        curl_cffi.requests.Session().get("https://finance.example.test/quote")


def test_the_feeds_and_the_data_sources_cannot_be_reached():
    with pytest.raises(LeftTheMachine):
        m._get_json("https://api.example.test/v1", tries=1)
    with pytest.raises(LeftTheMachine):
        urllib.request.urlopen("https://feeds.example.test/rss")
    m._FEED_CACHE.pop("https://feeds.example.test/rss", None)
    with pytest.raises(LeftTheMachine):
        m._parse_feed("https://feeds.example.test/rss")
    assert "https://feeds.example.test/rss" not in m._FEED_CACHE


def test_a_socket_cannot_leave_by_any_door():
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))                                # this machine only
    listener.listen(1)
    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for attempt in (lambda: client.connect(listener.getsockname()),
                        lambda: client.connect_ex(listener.getsockname()),
                        lambda: udp.sendto(b"left", listener.getsockname()),
                        lambda: socket.create_connection(listener.getsockname(), 1)):
            with pytest.raises(LeftTheMachine):
                attempt()
    finally:
        client.close(), udp.close(), listener.close()


def test_no_name_is_looked_up():
    for lookup in (lambda: socket.gethostbyname("smtp.example.test"), lambda: socket.gethostbyname_ex("smtp.example.test"),
                   lambda: socket.getaddrinfo("smtp.example.test", 465), lambda: socket.gethostbyaddr("192.0.2.1")):
        with pytest.raises(LeftTheMachine):
            lookup()


def test_the_real_mail_classes_are_out_of_reach():
    import smtplib
    with pytest.raises(LeftTheMachine):
        smtplib.SMTP_SSL("smtp.gmail.com", 465)
    with pytest.raises(LeftTheMachine):
        smtplib.SMTP("smtp.gmail.com", 587)


def test_a_module_loaded_again_still_points_away_from_the_real_records(tmp_path):
    """Loading the module again runs its top level again, which undoes what a test had set by name.
    (It is how one would test CRYPTO_MARKET=0, which is read when the module is loaded.)"""
    assert str(tmp_path) in m.LAST_SENT_PATH and str(tmp_path) in m.STATE_PATH
    importlib.reload(m)
    for path in (m.LAST_SENT_PATH, m.STATE_PATH):
        assert os.path.dirname(path) == os.environ["MARKET_RECAP_STATE_DIR"]
        assert pathlib.Path(path).resolve().parent != ROOT
    assert os.path.basename(m.LAST_SENT_PATH) == ".last_sent.json" and os.path.basename(m.STATE_PATH) == ".sent_news.json"
    m.save_last_sent({"sent": {}, "attempts": {}})                 # a write lands in the temporary folder
    assert os.path.exists(os.path.join(os.environ["MARKET_RECAP_STATE_DIR"], ".last_sent.json"))
    os.unlink(m.LAST_SENT_PATH)


def test_the_records_sit_next_to_the_script_unless_a_folder_is_named(monkeypatch, tmp_path):
    monkeypatch.delenv("MARKET_RECAP_STATE_DIR")
    fresh = importlib.util.module_from_spec(importlib.util.spec_from_file_location("recap_default", ROOT / "market_recap.py"))
    fresh.__spec__.loader.exec_module(fresh)
    assert (fresh.STATE_PATH, fresh.LAST_SENT_PATH) == (str(ROOT / ".sent_news.json"), str(ROOT / ".last_sent.json"))
    monkeypatch.setenv("MARKET_RECAP_STATE_DIR", str(tmp_path))
    fresh.__spec__.loader.exec_module(fresh)
    assert (fresh.STATE_PATH, fresh.LAST_SENT_PATH) == (str(tmp_path / ".sent_news.json"), str(tmp_path / ".last_sent.json"))


def test_the_mail_settings_are_not_in_the_environment():
    for name in ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "RECIPIENTS", "FRED_API_KEY"):
        assert name not in os.environ
    with pytest.raises(SystemExit, match="GMAIL_ADDRESS and GMAIL_APP_PASSWORD"):
        m.send_email("s", "t", "<p>h</p>")
