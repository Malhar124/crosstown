import asyncio
import json
import sqlite3
import threading
import time

import httpx
import pytest
import uvicorn
from crosstown.app import create_app, set_up_models
from crosstown.config import Config
from crosstown.models import FakeModel, Model, RateLimited
from crosstown.router import Target
from fastapi.testclient import TestClient

# A browser sends this with each change.
BROWSER = {"origin": "http://localhost:3000"}


@pytest.fixture
def make(tmp_path):
    clients = []

    def build(api=None, local=None, more: dict[Target, Model] | None = None, **config):
        settings = Config(db=str(tmp_path / "test.db"), cloud_limit_s=0.2, local_limit_s=0.2, **config)
        models: dict[Target, Model] = {
            "medium": api or FakeModel("fake-medium"),
            "local": local or FakeModel("fake-local"),
            **(more or {}),
        }
        client = TestClient(
            create_app(settings, models, tmp_path / "results.json"),
            base_url="http://localhost",
            headers=BROWSER,
        )
        clients.append(client)
        return client

    yield build
    for client in clients:
        client.close()


def question(text="Hello there", mode="auto", message="m1", chat="c1"):
    return {
        "id": chat,
        "mode": mode,
        "message": {"id": message, "role": "user", "parts": [{"type": "text", "text": text}]},
    }


def ask(client, **kwargs):
    response = client.post("/chat", json=question(**kwargs))
    assert response.status_code == 200, response.text
    lines = [line.removeprefix("data: ") for line in response.text.split("\n\n") if line]
    assert lines[-1] == "[DONE]"
    return response, [json.loads(line) for line in lines[:-1]]


def data(parts, kind):
    return [p["data"] for p in parts if p["type"] == f"data-{kind}"]


def test_stream_follows_the_ai_sdk_protocol(make):
    response, parts = ask(make())
    assert response.headers["x-vercel-ai-ui-message-stream"] == "v1"
    kinds = [p["type"] for p in parts]
    assert kinds[:3] == ["start", "data-route", "text-start"]
    assert kinds[-3:] == ["text-end", "data-usage", "finish"]
    assert "".join(p["delta"] for p in parts if p["type"] == "text-delta") == FakeModel().text


def test_reload_gives_the_same_messages(make):
    client = make()
    _, parts = ask(client)
    user, assistant = client.get("/chats/c1").json()
    assert user["parts"] == [{"type": "text", "text": "Hello there"}]
    assert assistant["id"] == parts[0]["messageId"]
    assert [p["type"] for p in assistant["parts"]] == ["data-route", "text", "data-usage"]
    assert client.get("/chats/latest").json() == {"id": "c1"}


def test_cost_is_the_same_in_the_stream_in_sqlite_and_by_hand(make, tmp_path):
    client = make()
    _, parts = ask(client, mode="medium")
    usage = data(parts, "usage")[0]
    by_hand = 10 * 0.33 / 1_000_000 + len(FakeModel().text.split()) * 0.71 / 1_000_000
    row = (
        sqlite3.connect(tmp_path / "test.db")
        .execute("SELECT cost_usd, price_version FROM requests")
        .fetchone()
    )
    assert usage["costUsd"] == pytest.approx(by_hand, abs=1e-12)
    assert row == (usage["costUsd"], usage["priceVersion"])
    assert client.get("/costs").json()["days"][0]["cost_usd"] == usage["costUsd"]


def test_local_answer_is_free(make):
    client = make()
    _, parts = ask(client, mode="local")
    assert data(parts, "usage")[0]["costUsd"] == 0
    day = client.get("/costs").json()["days"][0]
    assert day["largest_usd"] > day["cost_usd"] == 0


def test_interrupted_answer_keeps_both_texts_and_the_model_sees_only_the_last(make):
    client = make(api=FakeModel("fake-medium", text="one two three", error=ConnectionError(), error_after=2))
    _, parts = ask(client, mode="medium")
    assert [r["target"] for r in data(parts, "route")] == ["medium", "local"]
    assert data(parts, "notice")[0]["kind"] == "interrupted"
    saved = client.get("/chats/c1").json()[1]["parts"]
    assert [p["text"] for p in saved if p["type"] == "text"] == ["one two", FakeModel().text]
    month = client.get("/requests").json()["month"]
    assert (month["answered"], month["changed"], month["total"]) == ({"local": 1}, 1, 1)


def test_both_models_fail_then_retry_keeps_the_question(make):
    api, local = FakeModel(error=ConnectionError()), FakeModel(error=ConnectionError())
    client = make(api, local)
    _, parts = ask(client)
    assert data(parts, "usage")[0]["outcome"] == "failed"
    assert parts[-1] == {"type": "finish", "finishReason": "error"}
    api.error = local.error = None
    ask(client)
    messages = client.get("/chats/c1").json()
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["parts"][-1]["data"]["outcome"] == "ok"


def test_long_chat_does_not_fall_back_to_a_model_that_cannot_read_it(make):
    local = FakeModel("fake-local")
    client = make(FakeModel(error=ConnectionError()), local)
    _, parts = ask(client, text="word " * 5000)
    assert data(parts, "usage")[0]["outcome"] == "failed"
    assert local.calls == 0
    assert data(parts, "notice")[0]["text"].endswith("too long for the local model. Start a new chat.")


def test_no_fallback_when_it_is_off(make):
    local = FakeModel("fake-local")
    ask(make(FakeModel(error=ConnectionError()), local, fallback=False), mode="medium")
    assert local.calls == 0


@pytest.mark.parametrize(
    "change",
    [
        {"mode": "other"},
        {"id": "../x"},
        {"message": {"id": "m", "role": "system", "parts": [{"type": "text", "text": "x"}]}},
        {"message": {"id": "m", "role": "user", "parts": [{"type": "text", "text": "  "}]}},
        {"message": {"id": "m", "role": "user", "parts": [{"type": "text", "text": "x" * 100_001}]}},
    ],
)
def test_bad_input_is_refused(make, change):
    assert make().post("/chat", json=question() | change).status_code == 422


def test_an_answer_that_stops_before_it_starts_still_ends_its_stream(make):
    app = make().app

    async def ask_all() -> list[int]:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://localhost", headers=BROWSER
        ) as web:
            message = {"role": "user", "parts": [{"type": "text", "text": "Hi"}]}
            tasks = [
                web.post("/chat", json={"id": "c1", "message": message | {"id": f"m{i}"}}) for i in range(4)
            ]
            return [response.status_code for response in await asyncio.gather(*tasks)]

    assert asyncio.run(ask_all()) == [200] * 4


def test_other_hosts_and_origins_are_refused(make):
    client = make()
    assert client.get("/status", headers={"host": "evil.example"}).status_code == 400
    response = client.get("/status", headers={"origin": "https://evil.example"})
    assert response.status_code == 403
    assert "access-control-allow-origin" not in response.headers


def test_cloud_switch_exists_only_in_development(make):
    assert make().post("/dev/cloud", json={"connected": False}).status_code == 404
    client = make(dev=True)
    client.post("/dev/cloud", json={"connected": False})
    _, parts = ask(client, mode="medium")
    assert data(parts, "route")[-1]["target"] == "local"


def test_evals_are_null_before_the_first_run(make):
    assert make().get("/evals").json() is None


def wait_for(condition, seconds):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "too slow"
        time.sleep(0.01)


@pytest.fixture
def slow(tmp_path):
    """A real server with a slow cloud model: a test client does not send a disconnect."""
    api = FakeModel("fake-medium", text="word " * 500, token_delay=0.01)
    app = create_app(Config(db=str(tmp_path / "test.db")), {"medium": api, "local": FakeModel("fake-local")})
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
    thread = threading.Thread(target=server.run)
    thread.start()

    def close():
        server.should_exit = True
        thread.join(5)

    try:
        wait_for(lambda: server.started, 5)
        port = server.servers[0].sockets[0].getsockname()[1]
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=BROWSER) as client:
            yield client, api, close
    finally:
        close()


def start_and_leave(client, **kwargs):
    with client.stream("POST", "/chat", json=question(mode="medium", **kwargs)) as response:
        next(line for line in response.iter_lines() if "text-delta" in line)


def test_answer_continues_when_the_page_closes_and_can_be_read_again(slow):
    client, api, _ = slow
    start_and_leave(client)
    time.sleep(0.2)
    assert api.closed == 0
    with client.stream("GET", "/chat/c1/stream") as response:
        assert response.headers["x-vercel-ai-ui-message-stream"] == "v1"
        lines = (line for line in response.iter_lines() if line)
        assert '"start"' in next(lines)
        assert '"data-route"' in next(lines)
    assert api.closed == 0


def test_stop_saves_the_partial_text_and_ends_the_stream(slow):
    client, api, _ = slow
    start_and_leave(client)
    with client.stream("GET", "/chat/c1/stream") as response:
        lines = response.iter_lines()
        next(lines)
        assert client.post("/chat/c1/stop").status_code == 204
        rest = [line for line in lines if line]
    assert '"outcome": "stopped"' in rest[-3]
    assert rest[-1] == "data: [DONE]"
    assert api.closed == 1
    parts = client.get("/chats/c1").json()[1]["parts"]
    assert parts[1]["text"].startswith("word")
    assert parts[-1]["data"]["outcome"] == "stopped"
    assert client.get("/requests").json()["requests"][0]["output_tokens"] > 0
    assert client.get("/chat/c1/stream").status_code == 204


def test_new_question_stops_the_running_answer_and_keeps_the_order(slow):
    client, api, _ = slow
    start_and_leave(client)
    start_and_leave(client, message="m2")
    assert api.closed == 1
    client.post("/chat/c1/stop")
    assert [m["role"] for m in client.get("/chats/c1").json()] == ["user", "assistant"] * 2


def test_gateway_that_closes_saves_the_running_answer(slow, tmp_path):
    client, _, close = slow
    start_and_leave(client)
    close()
    rows = sqlite3.connect(tmp_path / "test.db").execute("SELECT outcome FROM requests").fetchall()
    assert rows == [("stopped",)]


def test_error_in_the_gateway_breaks_the_stream(make, monkeypatch):
    """A silent end would look like a complete answer."""

    def fail(*_):
        raise sqlite3.OperationalError

    monkeypatch.setattr("crosstown.app.Store.save_answer", fail)
    with pytest.raises(sqlite3.OperationalError):
        ask(make())


def test_follow_up_to_a_cloud_answer_uses_the_cloud(make):
    client = make()
    ask(client, text="Hello", mode="medium")
    _, parts = ask(client, text="Make it faster", message="m2")
    assert data(parts, "route")[0]["target"] == "medium"
    _, parts = ask(client, text="And shorter", message="m3")
    assert data(parts, "route")[0]["target"] == "medium"
    _, parts = ask(client, text="What is the capital of France?", message="m4")
    assert data(parts, "route")[0]["target"] == "local"
    _, parts = ask(client, text="Make it shorter", message="m5")
    assert data(parts, "route")[0]["target"] == "local"


def test_follow_up_still_tries_the_cloud_after_a_fallback(make):
    client = make(api=FakeModel(error=ConnectionError()))
    ask(client, mode="medium")
    _, parts = ask(client, text="Make it faster", message="m2")
    assert data(parts, "route")[0]["target"] == "medium"


def test_follow_up_goes_to_the_selected_model_and_not_to_its_replacement(make):
    failing = FakeModel("fake-small", error=ConnectionError())
    client = make(local=FakeModel(error=ConnectionError()), more={"small": failing, "large": FakeModel()})
    _, parts = ask(client, text="Name a river")
    assert data(parts, "route")[-1]["target"] == "medium"
    _, parts = ask(client, text="Make it shorter", message="m2")
    assert data(parts, "route")[0]["target"] == "small"


def test_history_lists_the_chats_with_the_newest_first(make):
    client = make()
    ask(client, text="What is a café?", chat="c1")
    ask(client, text="Second question", chat="c1", message="m2")
    ask(client, text="Name a river", chat="c2")
    assert client.get("/chats").json()["more"] is False
    chats = client.get("/chats").json()["chats"]
    assert [(c["id"], c["title"], c["questions"]) for c in chats] == [
        ("c2", "Name a river", 1),
        ("c1", "What is a café?", 2),
    ]


@pytest.mark.parametrize(
    ("text", "found"),
    [("CAFÉ", ["c1"]), ("fake model", ["c2", "c1"]), ("100%", []), ("data-route", []), ("  ", ["c2", "c1"])],
)
def test_history_search_reads_questions_and_answers(make, text, found):
    client = make()
    ask(client, text="What is a café?", chat="c1")
    ask(client, text="Name a river", chat="c2")
    assert [c["id"] for c in client.get("/chats", params={"q": text}).json()["chats"]] == found


def test_history_has_a_limit(make):
    client = make()
    for i in range(3):
        ask(client, chat=f"c{i}")
    result = client.get("/chats?limit=2").json()
    assert ([c["id"] for c in result["chats"]], result["more"]) == (["c2", "c1"], True)


def test_deleted_chat_keeps_only_the_cost(make, tmp_path):
    client = make()
    ask(client, text="my secret", mode="medium", chat="c1")
    ask(client, text="Name a river", chat="c2")
    cost = client.get("/requests").json()["month"]["cost_usd"]
    assert client.delete("/chats/c1").status_code == 204
    assert client.get("/chats/c1").json() == []
    assert [c["id"] for c in client.get("/chats").json()["chats"]] == ["c2"]
    ledger = client.get("/requests").json()
    assert [r["query"] for r in ledger["requests"]] == ["Name a river", ""]
    assert ledger["month"]["cost_usd"] == cost
    client.close()
    for file in tmp_path.glob("test.db*"):
        assert b"my secret" not in file.read_bytes()


def test_deleted_chat_does_not_come_back_from_a_running_answer(slow):
    client, _, _ = slow
    start_and_leave(client)
    assert client.delete("/chats/c1").status_code == 204
    assert client.get("/chats/c1").json() == []


def test_edited_question_replaces_the_text_and_the_answer(make):
    client = make()
    ask(client, text="Name a rivr")
    ask(client, text="Name a river")
    user, answer = client.get("/chats/c1").json()
    assert user["parts"][0]["text"] == "Name a river"
    assert answer["role"] == "assistant"


def test_local_selection_never_uses_the_cloud(make):
    api = FakeModel("fake-medium")
    client = make(api=api, local=FakeModel("fake-local", error=ConnectionError()))
    _, parts = ask(client, mode="local")
    assert data(parts, "usage")[0]["outcome"] == "failed"
    assert api.calls == 0
    ask(client, mode="auto", chat="c2")
    assert api.calls == 1


def test_each_size_answers_and_the_costs_compare_with_the_largest(make):
    client = make(more={"small": FakeModel("fake-small"), "large": FakeModel("fake-large")})
    assert set(client.get("/status").json()["models"]) == {"small", "medium", "large", "local"}
    for target in ("small", "medium", "large"):
        _, parts = ask(client, mode=target, chat=target)
        assert data(parts, "route")[0]["target"] == target
    _, parts = ask(client, text="Name a river", chat="auto")
    assert data(parts, "route")[0]["target"] == "small"
    assert client.get("/requests").json()["month"]["answered"] == {"small": 2, "medium": 1, "large": 1}
    costs = client.get("/costs").json()
    assert costs["model"] == "fake-large"
    words = len(FakeModel().text.split())
    assert costs["days"][0]["largest_usd"] == pytest.approx(4 * (10 * 0.45e-6 + words * 2.00e-6))


def test_a_limit_on_one_model_does_not_block_the_others(make):
    small = FakeModel("fake-small", error=RateLimited(3600))
    client = make(local=FakeModel("fake-local", error=ConnectionError()), more={"small": small})
    _, parts = ask(client, text="Name a river")
    assert [r["target"] for r in data(parts, "route")] == ["small", "local", "medium"]
    assert data(parts, "usage")[0]["outcome"] == "ok"
    status = client.get("/status").json()
    assert status["available"] == {"small": False, "medium": True, "local": True}
    _, parts = ask(client, text="Name a river", chat="c2", mode="medium")
    assert [r["target"] for r in data(parts, "route")] == ["medium"]


def test_local_selection_never_uses_any_provider(make):
    cloud: dict[Target, Model] = {"small": FakeModel("fake-small"), "large": FakeModel("fake-large")}
    _, parts = ask(make(local=FakeModel("fake-local", error=ConnectionError()), more=cloud), mode="local")
    assert [r["target"] for r in data(parts, "route")] == ["local"]
    assert [m.calls for m in cloud.values() if isinstance(m, FakeModel)] == [0, 0]


def test_a_model_that_is_not_set_up_cannot_be_selected(make):
    response = make().post("/chat", json=question(mode="large"))
    assert response.status_code == 422
    assert make().get("/chats/c1").json() == []


def test_models_without_a_key_are_not_used(monkeypatch):
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "x")
    assert set(set_up_models(Config())) == {"medium", "local"}
    assert set(set_up_models(Config(local_model="none"))) == {"medium"}


def test_old_chats_with_one_cloud_model_stay_readable(make, tmp_path):
    client = make()
    ask(client, text='The "target": "api" text stays', mode="medium")
    client.close()
    db = sqlite3.connect(tmp_path / "test.db")
    db.execute(
        """UPDATE requests SET mode = 'api', selected = 'api', answered = 'api',
          attempts = replace(attempts, 'medium', 'api')"""
    )
    db.execute("UPDATE messages SET parts = replace(parts, 'medium', 'api')")
    db.execute("PRAGMA user_version = 0")
    db.commit()
    db.close()
    client = make()
    row = client.get("/requests").json()["requests"][0]
    assert (row["mode"], row["selected"], row["answered"]) == ("medium", "medium", "medium")
    assert row["attempts"][0]["target"] == "medium"
    user, answer = client.get("/chats/c1").json()
    assert user["parts"][0]["text"] == 'The "target": "api" text stays'
    assert answer["parts"][0]["data"]["target"] == "medium"
