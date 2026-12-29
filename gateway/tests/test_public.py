"""Public mode: many visitors, no login. Each one has a random cookie."""

import asyncio
import sqlite3
import time

import httpx
import pytest
from crosstown.app import create_app
from crosstown.config import Config
from crosstown.models import FakeModel, Model
from crosstown.router import Target
from fastapi.testclient import TestClient


@pytest.fixture
def site(tmp_path):
    """Gives a function that makes a new browser. All browsers use one gateway."""
    apps = []

    def build(**config):
        models: dict[Target, Model] = {"medium": FakeModel("fake-medium")}
        settings = Config(db=str(tmp_path / "test.db"), **{"public": True, "visitor_minute": 100, **config})
        app = create_app(settings, models, tmp_path / "results.json")
        apps.append(app)
        return lambda: TestClient(
            app, base_url="https://localhost", headers={"origin": settings.web_origin.rstrip("/")}
        )

    return build


def send(client, text="Hello", chat="c1", message="m1"):
    body = {"id": chat, "message": {"id": message, "role": "user", "parts": [{"type": "text", "text": text}]}}
    return client.post("/chat", json=body)


def test_a_visitor_sees_only_their_own_chats(site):
    browser = site()
    ann, ben = browser(), browser()
    assert send(ann, "my secret", chat="a").status_code == 200
    assert send(ben, "a river", chat="b").status_code == 200
    for client, own, other in ((ann, "a", "b"), (ben, "b", "a")):
        assert [c["id"] for c in client.get("/chats").json()["chats"]] == [own]
        assert client.get("/chats/latest").json() == {"id": own}
        assert len(client.get(f"/chats/{own}").json()) == 2
        assert client.get(f"/chats/{other}").json() == []
        ledger = client.get("/requests").json()
        assert [r["chat_id"] for r in ledger["requests"]] == [own]
        assert ledger["month"]["total"] == 1
        assert client.get("/costs").json()["days"][0]["requests"] == 1
    assert ben.get("/chats", params={"q": "secret"}).json()["chats"] == []
    assert [c["id"] for c in ben.get("/chats", params={"district": "town"}).json()["chats"]] == ["b"]


def test_a_visitor_cannot_change_the_chat_of_a_different_visitor(site):
    browser = site()
    ann, ben = browser(), browser()
    send(ann, chat="a")
    send(ben, chat="b")
    assert send(ben, chat="a", message="m2").status_code == 404
    ben.delete("/chats/a")
    assert ben.post("/chat/a/stop").status_code == 204
    assert ben.get("/chat/a/stream").status_code == 204
    assert len(ann.get("/chats/a").json()) == 2


def test_a_new_visitor_has_no_chats_and_no_costs(site):
    client = site()()
    assert client.get("/chats").json() == {"chats": [], "more": False}
    assert client.get("/chats/latest").json() == {"id": None}
    assert client.get("/requests").json()["month"]["cost_usd"] == 0


def test_the_cookie_is_private_and_the_database_does_not_have_it(site, tmp_path):
    client = site()()
    cookie = send(client).headers["set-cookie"].lower()
    assert all(part in cookie for part in ("httponly", "secure", "samesite=lax", "path=/"))
    token = client.cookies["__Host-crosstown"]
    assert len(token) >= 32
    for file in tmp_path.glob("test.db*"):
        assert token.encode() not in file.read_bytes()


def test_chats_of_the_owner_are_not_public(site, tmp_path):
    settings = Config(db=str(tmp_path / "test.db"))
    owner = TestClient(
        create_app(settings, {"medium": FakeModel()}),
        base_url="http://localhost",
        headers={"origin": settings.web_origin},
    )
    assert "set-cookie" not in send(owner, "private", chat="mine").headers
    visitor = site()()
    assert send(visitor, chat="mine", message="m2").status_code == 404
    assert visitor.get("/chats").json()["chats"] == []
    assert [c["id"] for c in owner.get("/chats").json()["chats"]] == ["mine"]


@pytest.mark.parametrize("limit", ["visitor_minute", "visitor_day"])
def test_each_visitor_has_a_limit(site, limit):
    browser = site(**{limit: 2})
    ann, ben = browser(), browser()
    assert [send(ann, chat=f"a{i}").status_code for i in range(3)] == [200, 200, 429]
    assert "wait" in send(ann, chat="a4").json()["detail"].lower()
    assert ann.get("/chats/a4").json() == []
    assert send(ben, chat="b").status_code == 200


def test_questions_at_the_same_time_do_not_pass_the_limit(site):
    client = site(visitor_minute=3)()
    send(client)

    async def ask_all() -> list[int]:
        cookies = {"__Host-crosstown": client.cookies["__Host-crosstown"]}
        web = httpx.ASGITransport(client.app)
        async with httpx.AsyncClient(
            transport=web, base_url="https://localhost", cookies=cookies, headers=dict(client.headers)
        ) as many:
            text = {"id": "m1", "role": "user", "parts": [{"type": "text", "text": "Hi"}]}
            tasks = [many.post("/chat", json={"id": f"n{i}", "message": text}) for i in range(5)]
            return [response.status_code for response in await asyncio.gather(*tasks)]

    assert sorted(asyncio.run(ask_all())) == [200, 200, 429, 429, 429]


def test_all_visitors_together_have_a_limit(site):
    browser = site(total_day=2)
    assert [send(browser(), chat=f"c{i}").status_code for i in range(3)] == [200, 200, 429]


def test_long_text_is_refused_before_it_is_saved(site):
    client = site(max_question=50, max_prompt_tokens=40)()
    assert send(client, "x" * 51).status_code == 413
    assert client.get("/chats").json()["chats"] == []
    assert send(client, "x" * 50).status_code == 200
    response = send(client, "x" * 50, message="m2")
    assert (response.status_code, "new chat" in response.json()["detail"]) == (413, True)
    assert send(client, "y" * 50).status_code == 200  # an edit replaces the text, so it is not longer


def test_a_very_large_body_does_not_fill_the_memory(site):
    assert site()().post("/chat", content=b"x" * 5_000_000).status_code == 413


def test_old_chats_are_deleted(site, tmp_path):
    client = site()()
    send(client, chat="old")
    send(client, chat="new")
    db = sqlite3.connect(tmp_path / "test.db")
    db.execute("UPDATE messages SET created_at = ? WHERE chat_id = 'old'", (time.time() - 31 * 86400,))
    db.commit()
    with client:  # the gateway starts
        assert [c["id"] for c in client.get("/chats").json()["chats"]] == ["new"]
        assert client.get("/requests").json()["requests"][-1]["query"] == ""


def test_development_functions_are_not_public(site):
    with pytest.raises(SystemExit, match="CROSSTOWN_DEV"):
        site(dev=True)
    client = site()()
    assert [client.get(path).status_code for path in ("/docs", "/openapi.json", "/redoc")] == [404] * 3
    public = client.get("/status").json()["public"]
    assert (public["max_question"], public["keep_days"], public["login"]) == (8000, 30, False)


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"origin": "https://evil.example"}, 403),
        ({"x-forwarded-host": "evil.example"}, 403),
        ({"origin": "http://localhost:3000", "x-forwarded-host": "127.0.0.1:3000"}, 200),
    ],
)
@pytest.mark.parametrize("public", [True, False])
def test_a_different_site_cannot_use_the_gateway(site, headers, status, public):
    client = site(public=public, web_origin="http://localhost:3000/")()
    assert client.get("/chats", headers=headers).status_code == status
