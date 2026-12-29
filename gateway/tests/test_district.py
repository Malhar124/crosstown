"""The subject of a question selects its district and its building."""

import json
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from crosstown.app import create_app
from crosstown.config import Config
from crosstown.district import WORDS, default_building, find_place
from crosstown.models import FakeModel, Model
from crosstown.router import Target
from crosstown.store import Store
from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    ("question", "district", "building"),
    [
        ("Plan a weekend in Goa", "beach", "hotel"),
        ("What should I pack for the trip?", "beach", "shop"),
        ("Write a Python function that removes duplicates from a list.", "tech", "factory"),
        ("Debug my SQL query, it has an error", "tech", "lab"),
        ("Prove that there are infinitely many primes", "campus", "observatory"),
        ("What is 17 * 24?", "campus", "school"),
        ("Explain how compound interest works.", "finance", "bank"),
        ("Plan three simple dinners for this week.", "food", "restaurant"),
        ("HOW DO I BAKE BREAD?", "food", "bakery"),
        ("Write a short toast for a wedding", "town", "hall"),
        ("Explain technical debt", "tech", "factory"),  # "debt" alone is finance
        ("Tell me a joke", None, "house"),
        ("The appetizers were at the seaside", None, "house"),  # parts of words do not count
        ("", None, "house"),
    ],
)
def test_words_select_the_place(question, district, building):
    place = find_place(question)
    assert (place.district, place.building) == (district, building)
    assert bool(place.words) == bool(district)


def test_a_long_question_is_fast():
    start = time.perf_counter()
    find_place("a trip to goa " * 7000)
    assert time.perf_counter() - start < 0.1


def test_building_names_are_different():
    names = [name for buildings in WORDS.values() for name in buildings]
    assert len(names) == len(set(names))
    assert default_building(None) == "house"


@pytest.fixture
def ollama():
    """A small Ollama server. `reply` is the text of its answer, or None for an error."""
    state = {"reply": '{"district": "food"}', "bodies": [], "delay": 0.0}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            state["bodies"].append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            time.sleep(state["delay"])
            self.send_response(200 if state["reply"] else 500)
            self.end_headers()
            try:
                self.wfile.write(json.dumps({"message": {"content": state["reply"]}}).encode())
            except BrokenPipeError:
                pass  # the gateway stopped the call

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()
    server.server_close()


@pytest.fixture
def city(tmp_path, ollama):
    """A client whose event loop stays open, so that work after an answer can complete."""
    clients = []

    def build(local="ollama_chat/m", **settings):
        models: dict[Target, Model] = {"medium": FakeModel("fake-medium"), "local": FakeModel(local)}
        config = Config(db=str(tmp_path / "test.db"), ollama_url=ollama["url"], local_limit_s=2, **settings)
        client = TestClient(
            create_app(config, models),
            base_url="http://localhost",
            headers={"origin": config.web_origin},
        )
        client.__enter__()
        clients.append(client)
        return client

    yield build
    for client in clients:
        client.__exit__(None, None, None)


def ask(client, text, message="m1", chat="c1"):
    body = {"id": chat, "message": {"id": message, "role": "user", "parts": [{"type": "text", "text": text}]}}
    response = client.post("/chat", json=body)
    assert response.status_code == 200, response.text
    lines = [line.removeprefix("data: ") for line in response.text.split("\n\n") if line]
    parts = [json.loads(line) for line in lines if line != "[DONE]"]
    return next(p["data"]["place"] for p in parts if p["type"] == "data-route")


def places(client):
    """The newest request first."""
    return [(r["chat_id"], r["district"], r["building"]) for r in client.get("/requests").json()["requests"]]


def wait_for_places(client, expected):
    end = time.monotonic() + 3
    while places(client) != expected and time.monotonic() < end:
        time.sleep(0.02)
    assert places(client) == expected


def test_the_stream_has_the_place_before_the_first_token(city):
    place = ask(city(), "Plan a weekend in Goa")
    assert place == {"district": "beach", "building": "hotel", "words": ["weekend", "goa"]}


def test_a_chat_stays_in_its_district_and_the_building_shows_the_new_subject(city, ollama):
    client = city()
    ask(client, "Plan a weekend in Goa")
    assert ask(client, "Write a Python script", "m2")["district"] == "beach"
    ask(client, "Make it shorter", "m3")
    ask(client, "Write a Python script", chat="c2")
    assert places(client) == [
        ("c2", "tech", "factory"),
        ("c1", "beach", "hotel"),
        ("c1", "beach", "factory"),
        ("c1", "beach", "hotel"),
    ]
    assert ollama["bodies"] == []


def test_a_district_lists_all_its_chats_with_the_newest_first(city, ollama):
    ollama["delay"] = 1.0
    client = city()
    ask(client, "Write a Python script", chat="c1")
    ask(client, "Plan a weekend in Goa", chat="c2")
    ask(client, "Explain a Python function", chat="c3")
    ask(client, "Make it shorter", "m2", chat="c1")
    ask(client, "Something with noodles", chat="c4")  # the local model still looks for its district

    def chats(**query):
        return [c["id"] for c in client.get("/chats", params=query).json()["chats"]]

    assert chats(district="tech") == ["c1", "c3"]
    assert chats(district="beach") == ["c2"]
    assert chats(district="town") == ["c4"]  # the city shows it there too
    assert chats(district="tech", q="script") == ["c1"]
    assert chats(district="food") == chats(district="volcano") == []
    found = [(c["id"], c["district"]) for c in client.get("/chats").json()["chats"]]
    assert sorted(found) == [("c1", "tech"), ("c2", "beach"), ("c3", "tech"), ("c4", "town")]
    client.delete("/chats/c3")
    assert chats(district="tech") == ["c1"]


def test_the_local_model_finds_the_district_when_no_word_agrees(city, ollama):
    client = city()
    assert ask(client, "Something with noodles")["district"] is None
    wait_for_places(client, [("c1", "food", "stalls")])
    body = ollama["bodies"][0]
    assert body["options"]["num_ctx"] == Config().local_context
    assert body["format"]["properties"]["district"]["enum"] == list(WORDS)
    assert "Something with noodles" in body["messages"][0]["content"]


@pytest.mark.parametrize("reply", [None, "no JSON", '{"district": "volcano"}', "[]", '{"district": []}'])
def test_a_bad_reply_of_the_local_model_gives_the_town(city, ollama, reply):
    ollama["reply"] = reply
    client = city()
    ask(client, "Something with noodles")
    wait_for_places(client, [("c1", "town", "house")])


def test_a_new_question_stops_the_search_for_a_district(city, ollama):
    ollama["delay"] = 1.0
    client = city()
    ask(client, "Something with noodles")
    start = time.monotonic()
    ask(client, "Plan a weekend in Goa", "m2")
    assert time.monotonic() - start < 0.8
    # The first subject that is clear gives the district to all buildings of the chat.
    assert places(client) == [("c1", "beach", "hotel"), ("c1", "beach", "hotel")]


@pytest.mark.parametrize("settings", [{"local": "fake-local"}, {"fallback": False}])
def test_without_the_local_model_the_district_is_the_town(city, ollama, settings):
    client = city(**settings)
    assert ask(client, "Something with noodles")["district"] == "town"
    assert ollama["bodies"] == []


def test_an_edited_first_question_moves_the_chat(city):
    client = city()
    ask(client, "Plan a weekend in Goa")
    ask(client, "How do I bake bread?")
    assert places(client) == [("c1", "food", "bakery"), ("c1", "food", "hotel")]


def test_a_new_answer_belongs_to_the_same_question(city):
    client = city()
    ask(client, "Plan a weekend in Goa")
    ask(client, "Make it shorter", "m2")
    ask(client, "Explain a Python function", chat="c2")  # with the same message ID as in the first chat
    first = client.get("/requests").json()["requests"][1]
    ask(client, "Make it shorter", "m2")  # "Answer again"
    ledger = client.get("/requests").json()
    rows = ledger["requests"]
    assert [(r["chat_id"], r["question_id"]) for r in rows] == [
        ("c1", "m2"),
        ("c2", "m1"),
        ("c1", None),  # its answer is not in the chat now
        ("c1", "m1"),
    ]
    assert rows[0]["asked_at"] == first["asked_at"] < rows[1]["asked_at"]
    assert rows[2]["asked_at"] is None
    assert ledger["month"]["total"] == 4  # each answer has a cost
    assert [(c["id"], c["questions"]) for c in client.get("/chats").json()["chats"]] == [("c1", 2), ("c2", 1)]
    client.delete("/chats/c1")
    assert [r["question_id"] for r in client.get("/requests").json()["requests"]] == [None, "m1", None, None]


def test_the_same_question_again_stays_in_the_district_from_the_local_model(city, ollama):
    client = city()
    ask(client, "Something with noodles")
    wait_for_places(client, [("c1", "food", "stalls")])
    assert ask(client, "Something with noodles") == {"district": "food", "building": "stalls", "words": []}
    assert len(ollama["bodies"]) == 1


def test_a_deleted_chat_loses_its_place(city):
    client = city()
    ask(client, "Plan a weekend in Goa")
    client.delete("/chats/c1")
    assert places(client) == [("c1", None, None)]


def test_old_requests_get_a_place_at_the_start(city, tmp_path):
    client = city()
    ask(client, "Plan a weekend in Goa")
    ask(client, "Make it shorter", "m2")
    ask(client, "Tell me a joke", chat="c2")
    ask(client, "my secret trip", chat="c3")
    client.delete("/chats/c3")
    db = sqlite3.connect(tmp_path / "test.db")
    with db:
        db.execute("DROP TABLE places")  # a database from before the districts
    db.close()
    store = Store(str(tmp_path / "test.db"))
    for _ in range(2):
        store.place_old_requests()
        assert [(r["chat_id"], r["district"], r["building"]) for r in store.requests("", 9)] == [
            ("c3", None, None),
            ("c2", "town", "house"),
            ("c1", "beach", "hotel"),
            ("c1", "beach", "hotel"),
        ]
    store.close()


def test_status_has_the_time_until_the_next_try(city):
    assert city().get("/status").json()["retry_s"] == {"local": 0, "medium": 0}
