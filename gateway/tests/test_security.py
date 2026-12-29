"""Attacks that must not work. The numbers are the findings of the audit: see SECURITY.md."""

import json
import logging
import stat
import time

import pytest
from crosstown import config as settings
from crosstown.app import create_app, get_visitor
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


@pytest.mark.parametrize(
    "text",
    [
        "x" + "\n" * 20_000 + "x",
        "x" + "\t\n" * 10_000 + "x",
        "a" * 20_000,
        " " * 20_000 + "x",
        "why" + " " * 20_000 + "x",
    ],
)
def test_the_router_is_fast_for_each_text(text):
    start = time.perf_counter()
    route(text, prompt_tokens=10, before="large")  # `before` starts the check for a follow-up
    assert time.perf_counter() - start < 0.3  # before: 1 to 7 s


# --- S4: bad input gives a refusal, and an error does not touch the next visitor ---------------------


def test_a_question_cannot_have_the_id_of_an_answer(site):
    client = site()()
    send(client)
    saved = client.get("/chats/c1").json()
    assert send(client, message=saved[1]["id"]).status_code == 422
    assert client.get("/chats/c1").json() == saved


def test_text_that_is_not_unicode_is_refused(site):
    client = site()()
    body = '{"id":"c1","message":{"id":"m1","role":"user","parts":[{"type":"text","text":"\\ud800"}]}}'
    response = client.post("/chat", content=body, headers={"content-type": "application/json"})
    assert (response.status_code, client.get("/chats").json()["chats"]) == (422, [])


def test_a_refusal_does_not_repeat_the_input(site):
    response = site()().post("/chat", json=question() | {"mode": "<b>my text</b>"})
    assert (response.status_code, "my text" in response.text) == (422, False)
    assert isinstance(response.json()["detail"], str)


def test_an_error_shows_no_details_and_closes_its_connection(site, monkeypatch):
    client = site()()

    def broken(*_):
        raise RuntimeError("SELECT secret")

    monkeypatch.setattr(client.app.state.store, "latest_chat", broken)
    response = client.get("/chats/latest")
    assert (response.status_code, "SELECT" in response.text) == (500, False)
    # uvicorn closes it. Without the header, the web app uses it again for the next visitor.
    assert response.headers["connection"] == "close"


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


# --- S8: only a cookie of this site opens chats --------------------------------------------------------


@pytest.mark.parametrize("value", ["a", "1800000000.guess", "x" * 5000])
def test_a_cookie_from_somewhere_else_is_replaced(site, value):
    browser = site()
    victim, attacker = browser(), browser(cookie=f"{COOKIE}={value}")
    victim.cookies.set(COOKIE, value)
    assert send(victim, text="my secret").status_code == 200
    assert attacker.get("/chats").json()["chats"] == []
    assert attacker.get("/chats/c1").json() == []


# --- S9: a change needs the address of the site ---------------------------------------------------------


@pytest.mark.parametrize("public", [True, False])
@pytest.mark.parametrize("origin", ["", "null", "https://evil.example", "https://localhost.evil.example"])
@pytest.mark.parametrize(
    ("method", "path"),
    [("POST", "/chat"), ("POST", "/logout"), ("DELETE", "/chats"), ("DELETE", "/chats/c1")],
)
def test_a_change_from_a_different_site_is_refused(site, public, origin, method, path):
    client = site(public=public)()
    client.headers["origin"] = origin
    if not origin:
        del client.headers["origin"]
    body = question() if path == "/chat" else None
    assert client.request(method, path, json=body).status_code == 403


# --- S10: no other program keeps a reply -----------------------------------------------------------------


def test_each_reply_is_private(site):
    client = site()()
    replies = [send(client), client.get("/chats"), client.get("/chats?limit=0"), client.get("/nothing")]
    assert [r.status_code for r in replies] == [200, 200, 422, 404]
    for reply in replies:
        assert "no-store" in reply.headers["cache-control"]
        assert reply.headers["x-content-type-options"] == "nosniff"


# --- S11: unknown fields -----------------------------------------------------------------------------------


@pytest.mark.parametrize("place", ["request", "message", "part"])
def test_an_unknown_field_is_refused(site, place):
    body = question()
    target = {"request": body, "message": body["message"], "part": body["message"]["parts"][0]}[place]
    target["visitor"] = "somebody"
    assert site()().post("/chat", json=body).status_code == 422


# --- S12: a refusal is in the log, without personal data ------------------------------------------------


def test_refusals_are_logged_without_personal_data(site, caplog):
    browser = site(visitor_minute=1)
    ann, ben = browser(), browser()
    send(ann, chat="chat-of-ann")
    assert send(ben, chat="chat-of-ann", text="my text").status_code == 404
    assert send(ann, chat="b").status_code == 429
    assert ann.get("/chats", headers={"origin": "https://evil.example\\nfake line"}).status_code == 403
    assert ann.get("/chats/chat-of-ann", headers={"origin": "null"}).status_code == 403
    assert ann.get("/nothing%0Afake%20line").status_code == 404
    lines = [record.getMessage() for record in caplog.records if record.name == "crosstown"]
    refused = [line for line in lines if line.startswith("Refused")]
    assert [line.split(":")[0] for line in refused] == [
        "Refused POST /chat with 404",
        "Refused POST /chat with 429",
        "Refused GET /chats with 403",
        "Refused GET /chats/{chat_id} with 403",
    ]
    for private in ("chat-of-ann", "my text", "fake line", "evil.example", "203.0.113.1", "testclient"):
        assert private not in caplog.text


# --- S14: only you can read the file with the chats, and you can take your data with you -----------------


def test_only_the_owner_can_read_the_database(site, tmp_path):
    (tmp_path / "test.db").touch(mode=0o644)  # from before this rule
    send(site()())
    for file in tmp_path.glob("test.db*"):
        assert stat.S_IMODE(file.stat().st_mode) == 0o600, file.name


def test_the_export_has_all_data_of_one_visitor(site):
    browser = site()
    ann, ben = browser(), browser()
    send(ann, chat="a", text="the question of ann")
    send(ben, chat="b", text="the question of ben")
    reply = ann.get("/export")
    assert reply.headers["content-disposition"] == 'attachment; filename="crosstown.json"'
    saved = reply.json()
    assert saved["email"] is None
    assert [(chat["id"], chat["messages"]) for chat in saved["chats"]] == [("a", ann.get("/chats/a").json())]
    assert [row["query"] for row in saved["requests"]] == ["the question of ann"]
    assert "ben" not in reply.text
    assert browser().get("/export").json() == {"email": None, "chats": [], "requests": []}


# --- Rules for each route, also for a new one --------------------------------------------------------

# These routes need no visitor. Before you add one, read "Security rules" in CLAUDE.md.
# "POST /logout" ends only the login of its own cookie.
OPEN = {"GET /evals", "GET /login", "GET /login/callback", "POST /logout"}
LOGIN = {"google_client_id": "id", "google_client_secret": "test"}


def routes(client):
    return [(method, route) for route in client.app.routes for method in sorted(route.methods - {"HEAD"})]


def test_each_route_uses_the_visitor_or_is_on_the_open_list(site):
    without = set()
    for method, found in routes(site(**LOGIN)()):
        dependant = getattr(found, "dependant", None)
        if not dependant or get_visitor not in [part.call for part in dependant.dependencies]:
            without.add(f"{method} {found.path}")
    assert without == OPEN


def test_a_wrong_visitor_gets_the_same_reply_as_for_no_chat(site):
    browser = site()
    ann, ben = browser(), browser()
    send(ann, chat="ann", text="the secret of ann")
    send(ben, chat="ben")
    before = ann.get("/chats/ann").json()
    paths = [(method, found.path) for method, found in routes(ben) if "{chat_id}" in found.path]
    assert len(paths) >= 4
    for method, path in paths:
        real, missing = (ben.request(method, path.replace("{chat_id}", name)) for name in ("ann", "nothing"))
        assert (real.status_code, real.content) == (missing.status_code, missing.content), path
    assert ann.get("/chats/ann").json() == before


def test_a_person_without_a_login_has_no_data_and_no_account(site):
    browser = site(**LOGIN)
    send(browser(), chat="ann", text="the secret of ann")
    for method, found in routes(browser()):
        if method == "GET" and "stream" not in found.path:
            assert "secret of ann" not in browser().get(found.path.replace("{chat_id}", "ann")).text
    assert browser().delete("/account").status_code == 404


@pytest.mark.parametrize(
    ("content", "kind"),
    [
        ("{", "application/json"),
        ("null", "application/json"),
        ("[]", "application/json"),
        ('{"id": "c1"}', "application/json"),
        ('{"id": "../c1", "message": null}', "application/json"),
        (json.dumps(question()), "text/plain"),  # a form of a different site can send this type
        (json.dumps({**question(), "mode": "all"}), "application/json"),
        (json.dumps(question(message="x" * 1000)), "application/json"),
    ],
)
def test_wrong_input_is_refused(site, content, kind):
    client = site()()
    assert client.post("/chat", content=content, headers={"content-type": kind}).status_code == 422
    assert client.get("/chats").json()["chats"] == []


def test_a_limit_that_is_not_a_number_stops_the_start(monkeypatch):
    monkeypatch.setenv("CROSSTOWN_TOTAL_DAY", "many")
    with pytest.raises(SystemExit, match="CROSSTOWN_TOTAL_DAY"):
        settings.load()


def test_a_site_without_a_model_does_not_start(tmp_path, monkeypatch):
    for key in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(SystemExit, match="No model is set up"):
        create_app(Config(db=str(tmp_path / "test.db"), local_model="none"))
