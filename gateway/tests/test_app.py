import json
import sqlite3
import threading
import time

import httpx
import pytest
import uvicorn
from crosstown.app import create_app
from crosstown.config import Config
from crosstown.models import FakeModel, Model
from crosstown.router import Target
from fastapi.testclient import TestClient


@pytest.fixture
def make(tmp_path):
    clients = []

    def build(api=None, local=None, **config):
        settings = Config(db=str(tmp_path / "test.db"), api_limit_s=0.2, local_limit_s=0.2, **config)
        models: dict[Target, Model] = {
            "api": api or FakeModel("fake-cloud"),
            "local": local or FakeModel("fake-local"),
        }
        client = TestClient(
            create_app(settings, models, tmp_path / "results.json"), base_url="http://localhost"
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
    _, parts = ask(client, mode="api")
    usage = data(parts, "usage")[0]
    by_hand = 10 * 0.15 / 1_000_000 + len(FakeModel().text.split()) * 0.60 / 1_000_000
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
    assert day["api_only_usd"] > day["cost_usd"] == 0


def test_interrupted_answer_keeps_both_texts_and_the_model_sees_only_the_last(make):
    client = make(api=FakeModel("fake-cloud", text="one two three", error=ConnectionError(), error_after=2))
    _, parts = ask(client, mode="api")
    assert [r["target"] for r in data(parts, "route")] == ["api", "local"]
    assert data(parts, "notice")[0]["kind"] == "interrupted"
    saved = client.get("/chats/c1").json()[1]["parts"]
    assert [p["text"] for p in saved if p["type"] == "text"] == ["one two", FakeModel().text]
    month = client.get("/requests").json()["month"]
    assert (month["api_local"], month["total"]) == (1, 1)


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
    ask(make(FakeModel(error=ConnectionError()), local, fallback=False), mode="api")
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


def test_other_hosts_and_origins_are_refused(make):
    client = make()
    assert client.get("/status", headers={"host": "evil.example"}).status_code == 400
    response = client.get("/status", headers={"origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers


def test_cloud_switch_exists_only_in_development(make):
    assert make().post("/dev/cloud", json={"connected": False}).status_code == 404
    client = make(dev=True)
    client.post("/dev/cloud", json={"connected": False})
    _, parts = ask(client, mode="api")
    assert data(parts, "route")[-1]["target"] == "local"


def test_evals_are_null_before_the_first_run(make):
    assert make().get("/evals").json() is None


def wait_for(condition, seconds):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "too slow"
        time.sleep(0.01)


def test_closed_page_stops_the_model_and_saves_the_partial_text(tmp_path):
    """Uses a real server: a test client does not send a disconnect."""
    api = FakeModel("fake-cloud", text="word " * 500, token_delay=0.01)
    app = create_app(Config(db=str(tmp_path / "test.db")), {"api": api, "local": FakeModel("fake-local")})
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        wait_for(lambda: server.started, 5)
        port = server.servers[0].sockets[0].getsockname()[1]
        with httpx.Client(base_url=f"http://127.0.0.1:{port}") as client:
            with client.stream("POST", "/chat", json=question(mode="api")) as response:
                next(line for line in response.iter_lines() if "text-delta" in line)
            wait_for(lambda: api.closed, 1)
            messages = client.get("/chats/c1").json()
            requests = client.get("/requests").json()["requests"]
    finally:
        server.should_exit = True
        thread.join(5)
    assert messages[1]["parts"][1]["text"].startswith("word")
    assert messages[1]["parts"][-1]["data"]["outcome"] == "stopped"
    assert requests[0]["output_tokens"] > 0
