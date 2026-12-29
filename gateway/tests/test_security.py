"""Attacks that must not work. The numbers are the findings of the audit: see SECURITY.md."""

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


def test_a_limit_that_is_not_a_number_stops_the_start(monkeypatch):
    monkeypatch.setenv("CROSSTOWN_TOTAL_DAY", "many")
    with pytest.raises(SystemExit, match="CROSSTOWN_TOTAL_DAY"):
        settings.load()


def test_a_site_without_a_model_does_not_start(tmp_path, monkeypatch):
    for key in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(SystemExit, match="No model is set up"):
        create_app(Config(db=str(tmp_path / "test.db"), local_model="none"))
