import asyncio
import json
import socket
import sys

import pytest
import run
from crosstown.models import Chunk, RateLimited
from scoring import passes_tests, score


@pytest.mark.parametrize(
    ("check", "good", "bad"),
    [
        ({"type": "number", "value": 2315.25}, "So:\n**Answer: $2,315.25**", "Answer: 2315"),
        ({"type": "number", "value": 5}, "x = 5, y = 3\nAnswer: 5", "Answer: 50"),
        ({"type": "text", "any": ["C++"]}, "Answer: C++", "Answer: C"),
        ({"type": "text", "any": ["Au"]}, "Answer: Au", "Answer: Australia"),
        ({"type": "json", "value": {"a": 1}}, '```json\n{"a": 1}\n```', '{"a": 2}'),
        ({"type": "json", "value": {"a": 1}}, '{"a": 1}', "no JSON"),
        ({"type": "json", "value": {"a": ["desk lamp"]}}, '{"a": ["Desk Lamp"]}', '{"A": ["desk lamp"]}'),
    ],
)
def test_answers_are_checked(check, good, bad):
    assert score(check, good) == 100
    assert score(check, bad) == 0


@pytest.mark.skipif(sys.platform != "darwin", reason="uses the macOS sandbox")
def test_model_code_runs_in_a_sandbox(tmp_path):
    check = {"type": "python", "tests": "assert f(2) == 4"}
    assert score(check, "```python\ndef f(x):\n    return x * 2\n```") == 100
    assert score(check, "```python\ndef f(x):\n    return x\n```") == 0
    assert score(check, "```python\nraise SystemExit(0)\n```") == 0
    target = tmp_path / "written"
    write = f"```python\nopen({str(target)!r}, 'w')\ndef f(x): return 4\n```"
    with socket.create_server(
        ("127.0.0.1", 0)
    ) as server:  # it answers, so only the sandbox can stop the call
        address = server.getsockname()
        call = f"import socket\nsocket.create_connection({address!r}, 2)\ndef f(x): return 4"
        assert passes_tests(call, "assert f(2) == 4") is False
        with socket.create_connection(address, 2):
            pass
    assert score(check, write) == 0
    assert not target.exists()


def test_query_set_has_the_planned_size():
    rows = run.queries()
    tests = [q for q in rows if q["split"] == "test"]
    assert (len(rows), len(tests)) == (250, 100)
    assert len({q["prompt"] for q in rows}) == 250  # a test query must not be a tuning query
    assert sum(q["kind"] == "open" for q in tests) == 30


def test_judge_reply_must_have_ratings_in_range():
    assert run.parse_ratings('```json\n{"a": 7, "b": 9, "reason": "x"}\n```') == (7, 9, "x")
    with pytest.raises(ValueError, match="is not from 0 to 10"):
        run.parse_ratings('{"a": 11, "b": 9}')


def test_judge_can_rate_each_criterion():
    reply = '{"a": {"correctness": 8, "usefulness": 6, "clarity": 10}, "b": 9, "reason": "x"}'
    assert run.parse_ratings(reply) == (8, 9, "x")
    with pytest.raises(ValueError, match="is not from 0 to 10"):
        run.parse_ratings('{"a": {"correctness": 0, "usefulness": 0, "clarity": 30}, "b": 9}')
    with pytest.raises(ValueError, match="three criteria"):
        run.parse_ratings('{"a": {"correctness": 8}, "b": 9}')


class Replies:
    name = "judge"

    def __init__(self, *texts):
        self.texts = list(texts)

    async def stream(self, messages):
        text = self.texts.pop(0)
        if isinstance(text, Exception):
            raise text
        yield Chunk(text=text)


def test_judge_asks_again_after_an_invalid_reply():
    good = '{"a": 7, "b": 9, "reason": "x"}'
    model = Replies('{"a": 19, "b": 9}', "no JSON", good)
    assert asyncio.run(run.rate(model, "prompt")) == (7, 9, "x")
    with pytest.raises(ValueError, match="is not from 0 to 10"):
        asyncio.run(run.rate(Replies(*['{"a": 19, "b": 9}'] * 3, good), "prompt"))


def test_judge_waits_at_the_rate_limit():
    model = Replies(RateLimited(0), '{"a": 7, "b": 9, "reason": "x"}')
    assert asyncio.run(run.rate(model, "prompt")) == (7, 9, "x")
    with pytest.raises(RateLimited):
        asyncio.run(run.rate(Replies(*[RateLimited(0)] * 3), "prompt"))


@pytest.fixture
def saved(tmp_path, monkeypatch):
    """Invented answers: the medium model is always correct, and the local model is wrong on code."""
    rows = [
        {
            "id": f"{kind}-{i}",
            "split": split,
            "kind": kind,
            "prompt": prompt,
            "check": {"type": "text", "any": ["yes"]},
        }
        for split in ("tune", "test")
        for i in range(5)
        for kind, prompt in (("fact", f"Name a city {i}"), ("code", f"Write a Python function with SQL {i}"))
    ]
    monkeypatch.setattr(run, "queries", lambda: rows)
    for target in run.TARGETS:
        for row in rows[:10]:
            good = target == "medium" or row["kind"] == "fact"
            answer = {
                "id": row["id"],
                "model": target,
                "text": f"Answer: {'yes' if good else 'no'}",
                "cost_usd": 0.001 if target == "medium" else 0,
                "first_token_ms": 300,
            }
            run.append(tmp_path / f"{target}.jsonl", answer)
    return tmp_path


def test_check_passes_for_the_real_router(saved, capsys):
    run.check(saved)
    assert "PASS" in capsys.readouterr().out


def test_check_stops_a_deliberately_bad_router(saved):
    with pytest.raises(SystemExit, match="FAIL: The router loses 50.0 quality points"):
        run.check(saved, router=lambda prompt, threshold: "local")


def test_check_stops_when_answers_are_missing(tmp_path):
    with pytest.raises(SystemExit, match="no saved local answer"):
        run.check(tmp_path)


def test_tuning_selects_the_cheapest_threshold_with_a_small_loss(saved):
    best = run.tune(saved)
    assert run.current_router("Write a Python function with SQL 1", best) == "medium"
    assert run.current_router("Name a city 1", best) == "local"


def test_final_reports_cost_and_quality_and_runs_one_time(saved, tmp_path):
    output = tmp_path / "results.json"
    run.final(saved, output)
    results = json.loads(output.read_text())
    assert results["saving"] == pytest.approx(0.5)
    assert results["loss"]["points"] == 0
    assert results["policies"]["local"]["quality"] == 50
    with pytest.raises(SystemExit, match="one time only"):
        run.final(saved, output)
