"""Attacks that must not work. The numbers are the findings of the audit: see SECURITY.md."""

import logging
import time

import pytest
from crosstown import config as settings
from crosstown.app import create_app
from crosstown.config import Config
from crosstown.models import FakeModel
from crosstown.router import route
from fastapi.testclient import TestClient

SITE = "https://localhost"
COOKIE = "__Host-crosstown"


@pytest.fixture
def site(tmp_path):
    """Gives a function that makes a new browser at an address. All browsers use one gateway."""

    def build(**change):
        values = {"public": True, "web_origin": SITE, "visitor_minute": 100, **change}
        app = create_app(Config(db=str(tmp_path / "test.db"), **values), {"medium": FakeModel()})

        def browser(address: str | None = "203.0.113.1", **headers):
            sent = {"origin": SITE, **({"x-real-ip": address} if address else {}), **headers}
            return TestClient(app, base_url=SITE, headers=sent, raise_server_exceptions=False)

        return browser

    return build


def question(chat="c1", message="m1", text="Hello"):
    return {"id": chat, "message": {"id": message, "role": "user", "parts": [{"type": "text", "text": text}]}}


def send(client, *args, **kwargs):
    return client.post("/chat", json=question(*args, **kwargs))


# --- S1: one person cannot use the limit of all visitors -------------------------------------------


@pytest.mark.parametrize(
    "addresses",
    [
        ["203.0.113.1"] * 3,
        ["2001:db8:1:2::1", "2001:db8:1:2:ffff::9", "2001:db8:1:2::3"],  # one customer has all of these
        ["203.0.113.1", "::ffff:203.0.113.1", "::ffff:cb00:7101"],
        [None, "not an address", ""],  # without an address, all share one limit
    ],
)
def test_a_person_without_a_cookie_does_not_start_again(site, addresses):
    browser = site(address_day=2)
    assert [send(browser(a), chat=f"c{i}").status_code for i, a in enumerate(addresses)] == [200, 200, 429]
    assert send(browser("198.51.100.7"), chat="other").status_code == 200


def test_the_address_is_not_saved_and_not_logged(site, tmp_path, caplog):
    caplog.set_level(logging.INFO)
    client = site(address_day=1)("203.0.113.77")
    assert [send(client, chat=chat).status_code for chat in ("a", "b")] == [200, 429]
    assert "203.0.113.77" not in caplog.text
    for file in tmp_path.glob("test.db*"):
        assert b"203.0.113.77" not in file.read_bytes()


# --- S3: a question cannot stop the gateway for the other visitors -----------------------------------


@pytest.mark.parametrize("text", ["x" + "\n" * 20_000 + "x", "x" + "\t\n" * 10_000 + "x", "a" * 20_000])
def test_the_router_is_fast_for_each_text(text):
    start = time.perf_counter()
    route(text, prompt_tokens=10)
    assert time.perf_counter() - start < 0.3  # before: 1 to 7 s


# --- S5: a wrong setting stops the start, and never opens the chats -----------------------------------


@pytest.mark.parametrize("value", ["ture", "2", "public"])
def test_an_unknown_value_stops_the_start(monkeypatch, value):
    monkeypatch.setenv("CROSSTOWN_PUBLIC", value)
    with pytest.raises(SystemExit, match="CROSSTOWN_PUBLIC"):
        settings.load()


@pytest.mark.parametrize(("value", "public"), [("yes", True), (" TRUE ", True), ("on", True), ("0", False)])
def test_the_usual_words_for_yes_and_no(monkeypatch, value, public):
    monkeypatch.setenv("CROSSTOWN_PUBLIC", value)
    assert settings.load().public is public


@pytest.mark.parametrize(
    "change",
    [
        {"public": False, "web_origin": "https://site.example"},  # all visitors would share all chats
        {"public": True, "web_origin": "http://site.example"},  # the browser would not keep the cookie
        {"public": True, "web_origin": "site.example"},
    ],
)
def test_an_unsafe_address_stops_the_start(site, change):
    with pytest.raises(SystemExit, match="CROSSTOWN_WEB_ORIGIN"):
        site(**change)


# --- S7: each address has a limit for all requests ----------------------------------------------------


def test_an_address_has_a_limit_for_all_requests(site, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: 1_800_000_000.0)
    browser = site()
    client = browser()
    codes = [client.get("/chats", params={"q": "a"}).status_code for _ in range(301)]
    assert (set(codes[:300]), codes[300]) == ({200}, 429)
    assert browser("198.51.100.7").get("/chats").status_code == 200
    monkeypatch.setattr(time, "time", lambda: 1_800_000_060.0)
    assert client.get("/chats").status_code == 200


def test_a_limit_that_is_not_a_number_stops_the_start(monkeypatch):
    monkeypatch.setenv("CROSSTOWN_TOTAL_DAY", "many")
    with pytest.raises(SystemExit, match="CROSSTOWN_TOTAL_DAY"):
        settings.load()


def test_a_site_without_a_model_does_not_start(tmp_path, monkeypatch):
    for key in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(SystemExit, match="No model is set up"):
        create_app(Config(db=str(tmp_path / "test.db"), local_model="none"))
