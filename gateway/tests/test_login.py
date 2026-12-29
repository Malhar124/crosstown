"""Login with Google, against a fake Google that follows the same rules. A login is never necessary."""

import asyncio
import base64
import hashlib
import json
import sqlite3
import time
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx
import pytest
from crosstown.app import create_app
from crosstown.config import Config
from crosstown.models import FakeModel, Model
from crosstown.router import Target
from fastapi.testclient import TestClient

SITE = "https://localhost"
PRIVATE = "a value that only the gateway and Google know"
DAY = 86400


def part(value: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()


class FakeGoogle(httpx.MockTransport):
    """Gives each code one time, and only for the correct secret, address, and PKCE value."""

    def __init__(self):
        super().__init__(self.token)
        self.codes: dict[str, dict[str, str]] = {}
        self.change: dict[str, object] = {}
        self.calls = 0

    def allow(self, address: str, person: str) -> str:
        """The person selects an account. Gives the address to which Google sends the browser."""
        url = urlsplit(address)
        asked = dict(parse_qsl(url.query))
        assert (url.scheme, url.netloc) == ("https", "accounts.google.com")
        assert asked["response_type"] == "code"
        assert asked["scope"] == "openid email"  # no name, no picture
        assert asked["code_challenge_method"] == "S256"
        code = f"code/{len(self.codes)}"
        self.codes[code] = {**asked, "person": person}
        return str(httpx.URL(asked["redirect_uri"], params={"code": code, "state": asked["state"]}))

    def token(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        assert str(request.url) == "https://oauth2.googleapis.com/token"
        sent = {name: value for name, (value,) in parse_qs(request.content.decode()).items()}
        asked = self.codes.pop(sent["code"], None)
        verifier = hashlib.sha256(sent["code_verifier"].encode()).digest()
        challenge = base64.urlsafe_b64encode(verifier).rstrip(b"=").decode()
        if (
            not asked
            or sent["client_secret"] != PRIVATE
            or sent["grant_type"] != "authorization_code"
            or (sent["client_id"], sent["redirect_uri"]) != (asked["client_id"], asked["redirect_uri"])
            or asked["code_challenge"] != challenge
        ):
            return httpx.Response(400, json={"error": "invalid_grant"})
        claims = {
            "iss": "https://accounts.google.com",
            "aud": asked["client_id"],
            "sub": f"id-of-{asked['person']}",
            "email": f"{asked['person']}@example.com",
            "nonce": asked["nonce"],
            "exp": int(time.time()) + 3600,
            **self.change,
        }
        return httpx.Response(200, json={"id_token": f"{part({'alg': 'RS256'})}.{part(claims)}.signature"})


@pytest.fixture
def google():
    return FakeGoogle()


@pytest.fixture
def site(tmp_path, google):
    """Gives a function that makes a new browser. All browsers use one gateway."""

    def build(slow=False, **change):
        delay = 0.3 if slow else 0.0
        models: dict[Target, Model] = {"medium": FakeModel("fake-medium", wait=delay, token_delay=delay)}
        values = {
            "public": True,
            "visitor_minute": 100,
            "web_origin": SITE,
            "google_client_id": "the-id",
            "google_client_secret": PRIVATE,
            **change,
        }
        app = create_app(
            Config(db=str(tmp_path / "test.db"), **values), models, tmp_path / "results.json", google
        )
        return lambda: TestClient(
            app, base_url=SITE, follow_redirects=False, headers={"origin": values["web_origin"]}
        )

    return build


def send(client, chat="c1", message="m1", text="Hello"):
    body = {"id": chat, "message": {"id": message, "role": "user", "parts": [{"type": "text", "text": text}]}}
    return client.post("/chat", json=body)


def start(client) -> str:
    response = client.get("/login")
    assert response.status_code == 303
    return response.headers["location"]


def come_back(client, address: str) -> str:
    """The browser follows the reply of Google. The web app removes "/api" from the address."""
    assert address.startswith(f"{SITE}/api/login/callback?")
    response = client.get(address.replace("/api/", "/"))
    assert response.status_code == 303
    return response.headers["location"]


def log_in(client, google, person="ann") -> str:
    return come_back(client, google.allow(start(client), person))


def chats(client) -> list[str]:
    return [chat["id"] for chat in client.get("/chats").json()["chats"]]


def email(client) -> str | None:
    return client.get("/profile").json()["email"]


def test_a_login_keeps_the_chats_and_shows_them_on_a_different_device(site, google):
    browser = site()
    laptop, phone = browser(), browser()
    send(laptop, "a")
    assert email(laptop) is None
    assert log_in(laptop, google) == f"{SITE}/profile"
    assert (email(laptop), chats(laptop)) == ("ann@example.com", ["a"])
    send(phone, "b")
    log_in(phone, google)
    assert chats(phone) == ["b", "a"]
    assert len(phone.get("/chats/a").json()) == 2
    assert send(phone, "a", "m2").status_code == 200


def test_the_account_number_is_the_person_and_not_the_email(site, google):
    browser = site()
    first, second, other = browser(), browser(), browser()
    log_in(first, google)
    send(first, "a")
    google.change = {"email": "new@example.com"}
    log_in(second, google)
    assert (email(second), chats(second)) == ("new@example.com", ["a"])
    google.change = {"email": "new@example.com", "sub": "a different person"}
    log_in(other, google)
    assert chats(other) == []


def test_an_account_cannot_use_the_chats_of_a_different_account(site, google):
    browser = site()
    ann, ben = browser(), browser()
    send(ann, "a", text="my secret")
    log_in(ann, google, "ann")
    send(ben, "b")
    log_in(ben, google, "ben")
    assert (chats(ann), chats(ben)) == (["a"], ["b"])
    assert ben.get("/chats/a").json() == []
    assert ben.get("/chats", params={"q": "secret"}).json()["chats"] == []
    assert [row["chat_id"] for row in ben.get("/requests").json()["requests"]] == ["b"]
    assert send(ben, "a", "m2").status_code == 404
    ben.delete("/chats/a")
    ben.delete("/chats")
    ben.delete("/account")
    assert (chats(ann), len(ann.get("/chats/a").json())) == (["a"], 2)
    assert email(ann) == "ann@example.com"


def test_the_login_gives_a_new_cookie_and_the_old_one_opens_nothing(site, google, tmp_path):
    client = site()()
    send(client, "a")
    old = client.cookies["__Host-crosstown"]
    address = google.allow(start(client), "ann")
    response = client.get(address.replace("/api/", "/"))
    cookie = next(c for c in response.headers.get_list("set-cookie") if c.startswith("__Host-crosstown="))
    assert all(word in cookie.lower() for word in ("httponly", "secure", "samesite=lax", "path=/"))
    new = client.cookies["__Host-crosstown"]
    assert new != old
    thief = site()()
    thief.cookies.set("__Host-crosstown", old)
    assert (chats(thief), email(thief)) == ([], None)
    for file in tmp_path.glob("test.db*"):
        assert new.encode() not in file.read_bytes()


def test_a_second_login_with_a_different_account_moves_no_chats(site, google):
    client = site()()
    log_in(client, google, "ann")
    send(client, "a")
    ann = client.cookies["__Host-crosstown"]
    log_in(client, google, "ben")
    assert (email(client), chats(client)) == ("ben@example.com", [])
    left = site()()
    left.cookies.set("__Host-crosstown", ann)
    assert email(left) is None  # the first login ended


def test_log_out_ends_the_login_on_the_server(site, google):
    browser = site()
    client, copy = browser(), browser()
    log_in(client, google)
    send(client, "a")
    copy.cookies.set("__Host-crosstown", client.cookies["__Host-crosstown"])
    assert email(copy) == "ann@example.com"
    assert client.post("/logout").status_code == 204
    assert "__Host-crosstown" not in client.cookies
    for each in (client, copy):
        assert (email(each), chats(each)) == (None, [])
    log_in(client, google)
    assert chats(client) == ["a"]


def changed(address: str, **change: str) -> str:
    return str(httpx.URL(address).copy_merge_params(change))


def test_a_reply_that_this_browser_did_not_ask_for_is_refused(site, google):
    browser = site()
    ann, attacker = browser(), browser()
    reply = google.allow(start(attacker), "attacker")
    failed, no_cookie = (f"{SITE}/profile?sign-in={why}" for why in ("failed", "no-cookie"))
    assert come_back(ann, reply) == no_cookie  # no login was started here, or the browser blocks cookies
    mine = google.allow(start(ann), "ann")
    assert come_back(ann, reply) == failed  # this one has the state of a different browser
    assert come_back(ann, mine) == no_cookie  # a refused reply ends the login
    assert come_back(ann, changed(google.allow(start(ann), "ann"), state="")) == failed
    assert (email(ann), google.calls) == (None, 0)


def test_a_reply_works_one_time(site, google):
    client = site()()
    send(client, "a")
    address = google.allow(start(client), "ann")
    cookie = client.cookies["__Host-crosstown-login"]
    assert come_back(client, address) == f"{SITE}/profile"
    assert "__Host-crosstown-login" not in client.cookies
    assert come_back(client, address) == f"{SITE}/profile?sign-in=no-cookie"
    copy = site()()
    copy.cookies.set("__Host-crosstown-login", cookie)
    assert come_back(copy, address) == f"{SITE}/profile?sign-in=failed"
    assert (email(copy), email(client)) == (None, "ann@example.com")


def test_an_old_reply_is_refused(site, google, monkeypatch):
    browser = site()
    client, slow = browser(), browser()
    address = google.allow(start(client), "ann")
    cookie = client.cookies["__Host-crosstown-login"]
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 601)
    slow.cookies.set(
        "__Host-crosstown-login", cookie
    )  # a browser deletes it after 600 s, but a program can keep it
    assert come_back(slow, address) == f"{SITE}/profile?sign-in=failed"
    monkeypatch.undo()
    address = google.allow(start(client), "ann")
    started, secret = client.cookies["__Host-crosstown-login"].split(".")
    client.cookies.clear()
    client.cookies.set("__Host-crosstown-login", f"{int(started) + 500}.{secret}")  # a changed time
    assert come_back(client, address) == f"{SITE}/profile?sign-in=failed"
    assert google.calls == 0


@pytest.mark.parametrize(
    "change",
    [
        {"iss": "https://evil.example"},
        {"aud": "a different site"},
        {"nonce": "a different login"},
        {"exp": 1},
        {"exp": "tomorrow"},
        {"sub": ""},
        {"sub": 7},
        {"email": None},
    ],
)
def test_a_wrong_identity_is_refused(site, google, change):
    client = site()()
    google.change = change
    assert log_in(client, google) == f"{SITE}/profile?sign-in=failed"
    assert email(client) is None


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(500, text="broken"),
        httpx.Response(200, text="no JSON"),
        httpx.Response(200, json=["a list"]),
        httpx.Response(200, json={"id_token": "x"}),
        httpx.Response(200, json={"id_token": "a.%%%.c"}),
        httpx.Response(200, json={"id_token": f"a.{base64.b64encode(b'[1]').decode()}.c"}),
        httpx.ConnectTimeout("slow"),
    ],
    ids=["error", "text", "list", "short", "not base64", "no claims", "timeout"],
)
def test_a_broken_answer_of_google_is_not_a_login(site, google, answer):
    def reply(_: httpx.Request) -> httpx.Response:
        if isinstance(answer, Exception):
            raise answer
        return answer

    google.handler = reply
    client = site()()
    send(client, "a")
    assert log_in(client, google) == f"{SITE}/profile?sign-in=failed"
    assert chats(client) == ["a"]


def test_a_person_can_stop_at_google(site):
    client = site()()
    start(client)
    assert come_back(client, f"{SITE}/api/login/callback?error=access_denied") == f"{SITE}/profile"
    assert "__Host-crosstown-login" not in client.cookies


@pytest.mark.parametrize(
    "change", [{"google_client_id": ""}, {"google_client_secret": ""}, {"public": False}]
)
def test_the_login_is_hidden_until_it_is_set_up(site, change):
    client = site(**change)()
    paths = ("/login", "/login/callback")
    assert [client.get(path).status_code for path in paths] == [404, 404]
    public = client.get("/status").json()["public"]
    assert public is None or (public["login"], public["guest_days"]) == (False, public["keep_days"])


def test_the_status_tells_if_a_login_is_possible(site, google):
    client = site()()
    before = client.get("/status").json()["public"]
    assert before == {
        "max_question": 8000,
        "keep_days": 30,
        "guest_days": 1,
        "login": True,
        "signed_in": False,
    }
    log_in(client, google)
    assert client.get("/status").json()["public"] == {**before, "signed_in": True}


def test_the_client_secret_is_not_in_the_text_of_the_settings():
    assert PRIVATE not in repr(Config(google_client_secret=PRIVATE))


def test_the_profile_counts_the_questions_and_the_chats(site, google):
    client = site(visitor_day=3)()
    assert client.get("/profile").json() == {"email": None, "questions": 0, "limit": 3, "chats": 0}
    send(client, "a")
    send(client, "a", "m2")
    log_in(client, google)
    assert client.get("/profile").json() == {
        "email": "ann@example.com",
        "questions": 2,
        "limit": 3,
        "chats": 1,
    }


def test_the_profile_on_your_own_computer_has_no_limit(site):
    client = site(public=False, web_origin="http://localhost:3000")()
    send(client, "a")
    assert client.get("/profile").json() == {"email": None, "questions": 1, "limit": None, "chats": 1}
    client.delete("/chats")
    assert chats(client) == []


def test_delete_all_chats_keeps_the_limit(site, google, tmp_path):
    browser = site(visitor_day=2)
    client, other = browser(), browser()
    send(other, "b")
    log_in(client, google)
    send(client, "a1", text="my secret one")
    send(client, "a2", text="my secret two")
    assert client.delete("/chats").status_code == 204
    assert (chats(client), chats(other)) == ([], ["b"])
    assert client.get("/profile").json()["questions"] == 2
    assert send(client, "a3").status_code == 429
    assert email(client) == "ann@example.com"
    for file in tmp_path.glob("test.db*"):
        assert b"my secret" not in file.read_bytes()


def test_delete_the_account_removes_all_that_shows_the_person(site, google, tmp_path):
    browser = site()
    laptop, phone = browser(), browser()
    log_in(laptop, google)
    log_in(phone, google)
    send(laptop, "a", text="my secret")
    assert laptop.delete("/account").status_code == 204
    assert "__Host-crosstown" not in laptop.cookies
    assert (email(phone), chats(phone)) == (None, [])
    assert phone.get("/requests").json()["requests"] == []  # the login of this device ended too
    for file in tmp_path.glob("test.db*"):
        content = file.read_bytes()
        assert not [word for word in (b"ann@example.com", b"id-of-ann", b"my secret") if word in content]
    log_in(laptop, google)
    assert chats(laptop) == []


def test_an_answer_that_runs_belongs_to_the_new_login_and_stops_for_a_deletion(site, google):
    web = httpx.ASGITransport(site(slow=True)().app)

    async def steps() -> None:
        async with httpx.AsyncClient(transport=web, base_url=SITE, headers={"origin": SITE}) as client:

            async def ask(chat: str) -> asyncio.Task[httpx.Response]:
                """A different client: it gets the cookie only at the end of the answer, not as a browser."""
                text = {"id": "m1", "role": "user", "parts": [{"type": "text", "text": "Hello"}]}
                other = httpx.AsyncClient(
                    transport=web, base_url=SITE, cookies=dict(client.cookies), headers={"origin": SITE}
                )
                task = asyncio.create_task(other.post("/chat", json={"id": chat, "message": text}))
                await asyncio.sleep(0.1)
                assert chat in [c["id"] for c in (await client.get("/chats")).json()["chats"]]
                assert not task.done()
                return task

            async def ended(answer: asyncio.Task[httpx.Response]) -> bool:
                return (await asyncio.wait_for(answer, 0.5)).status_code == 200

            text = {"id": "m1", "role": "user", "parts": [{"type": "text", "text": "Hello"}]}
            await client.post("/chat", json={"id": "first", "message": text})  # gives the cookie of a guest
            answer = await ask("a")
            address = google.allow((await client.get("/login")).headers["location"], "ann")
            assert (await client.get(address.replace("/api/", "/"))).headers["location"] == f"{SITE}/profile"
            assert (await client.get("/profile")).json()["questions"] == 2  # one still runs
            await client.post("/chat/a/stop")
            assert await ended(answer)
            answer = await ask("b")
            assert (await client.delete("/chats")).status_code == 204
            assert await ended(answer)
            assert (await client.get("/profile")).json()["chats"] == 0
            answer = await ask("c")
            assert (await client.delete("/account")).status_code == 204
            assert await ended(answer)

    asyncio.run(steps())


def test_a_login_has_a_last_day(site, google, monkeypatch):
    client = site()()
    now = time.time()
    log_in(client, google)
    for day in (20, 40, 60, 80):
        monkeypatch.setattr(time, "time", lambda day=day: now + day * DAY)
        send(client, f"day{day}")
        assert email(client) == "ann@example.com"
    monkeypatch.setattr(time, "time", lambda: now + 91 * DAY)
    assert email(client) is None


def test_an_address_cannot_call_google_often(site, google, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: 1_800_000_000.0)
    client = site()()
    address = google.allow(start(client), "ann").replace("/api/", "/")
    cookie = f"__Host-crosstown-login={client.cookies['__Host-crosstown-login']}"
    codes = [client.get(address, headers={"cookie": cookie}).status_code for _ in range(12)]
    assert (codes, google.calls) == ([303] * 10 + [429] * 2, 10)


def test_only_an_account_can_be_deleted(site):
    client = site()()
    send(client, "a")
    assert client.delete("/account").status_code == 404
    assert chats(client) == ["a"]


@pytest.mark.parametrize(
    ("method", "path"), [("POST", "/logout"), ("DELETE", "/account"), ("DELETE", "/chats")]
)
def test_a_different_site_cannot_end_the_login_or_delete(site, google, method, path):
    client = site()()
    log_in(client, google)
    send(client, "a")
    assert client.request(method, path, headers={"origin": "https://evil.example"}).status_code == 403
    assert (email(client), chats(client)) == ("ann@example.com", ["a"])


def make_older(tmp_path, days: float, chat: str) -> None:
    db = sqlite3.connect(tmp_path / "test.db")
    db.execute("UPDATE messages SET created_at = ? WHERE chat_id = ?", (time.time() - days * DAY, chat))
    db.commit()
    db.close()


def test_a_chat_without_a_login_is_temporary(site, google, tmp_path):
    browser = site()
    guest, ann = browser(), browser()
    log_in(ann, google)
    for client, name in ((guest, "guest"), (ann, "ann")):
        send(client, f"{name}-new")
        send(client, f"{name}-old")
        send(client, f"{name}-older")
        make_older(tmp_path, 0.9, f"{name}-new")
        make_older(tmp_path, 1.1, f"{name}-old")
        make_older(tmp_path, 31, f"{name}-older")
    with guest:  # the gateway starts
        assert chats(guest) == ["guest-new"]
        assert chats(ann) == ["ann-old", "ann-new"]


def test_without_a_login_on_the_site_the_chats_stay_longer(site, tmp_path):
    client = site(google_client_id="")()
    send(client, "a")
    make_older(tmp_path, 29, "a")
    with client:
        assert chats(client) == ["a"]


def test_a_login_ends_after_the_last_question(site, google, tmp_path):
    client = site()()
    log_in(client, google)
    send(client, "a")
    db = sqlite3.connect(tmp_path / "test.db")
    db.execute("UPDATE logins SET expires_at = ?", (time.time() + 60,))
    db.commit()
    send(client, "a", "m2")  # a question makes the login longer
    days = db.execute("SELECT expires_at FROM logins").fetchone()[0] - time.time()
    assert 29 < days / DAY <= 30
    db.execute("UPDATE logins SET expires_at = ?", (time.time() - 1,))
    db.commit()
    assert (email(client), chats(client)) == (None, [])
    send(client, "b")  # a question does not start an ended login again
    assert (email(client), chats(client)) == (None, ["b"])
    make_older(tmp_path, 31, "a")
    with client:  # the gateway starts: no login and no chats, so the email goes too
        assert db.execute("SELECT count(*) FROM accounts").fetchone()[0] == 0
    db.close()
