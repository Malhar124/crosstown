from functools import partial

import pytest
from crosstown import router
from crosstown.router import model_order, score_query

ALL = ("small", "medium", "large", "local")
TWO = ("medium", "local")
route = partial(router.route, available=TWO)
EASY = "What is the capital of France?"
HARD = "Write a Python function that parses a SQL query, then add a unit test."


def test_easy_query_uses_local_model():
    result = route(EASY)
    assert (result.target, result.score) == ("local", 0.0)
    assert result.reason == "Easy question: no difficult parts."


def test_hard_query_uses_api_and_gives_the_reason():
    result = route(HARD)
    assert result.target == "medium"
    assert "code" in result.reason


@pytest.mark.parametrize("query", [EASY, HARD, "word " * 10_000])
@pytest.mark.parametrize("mode", ["local", "small", "medium", "large"])
def test_manual_selection_always_wins(query, mode):
    assert route(query, mode=mode, available=ALL).target == mode


def test_manual_local_warns_when_the_chat_is_too_long():
    assert "too long" in route(EASY, mode="local", prompt_tokens=9000).reason


def test_prompt_longer_than_local_context_uses_api():
    assert route(EASY, prompt_tokens=3073).target == "medium"
    assert route(EASY, prompt_tokens=3072).target == "local"


def test_long_query_uses_api_without_a_token_count():
    assert route("hello " * 3000).target == "medium"


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("Fix this traceback", "code"),
        ("Solve 3x = 12", "mathematics"),
        ("Extract the names from this email.", "structured data"),
        ("List the planets as JSON.", "structured data"),
        ("Pick a city. Name it. Describe it. Rate it.", "many instructions"),
        ("word " * 100, "long input"),
    ],
)
def test_each_difficult_part_adds_points(query, reason):
    score, reasons = score_query(query)
    assert score > 0
    assert reasons == [reason]


def test_score_stays_between_0_and_1():
    query = f"```python def class``` solve 1+1 prove integral matrix percent\n{'- do this then that. ' * 200}"
    assert score_query(query)[0] == 1.0


def test_score_at_the_threshold_uses_api():
    score = route(HARD).score
    assert route(HARD, threshold=score).target == "medium"
    assert route(HARD, threshold=score + 0.01).target == "local"


@pytest.mark.parametrize(
    "query", ["make it faster", "Why?", "Now add comments", "Explain step 2", "continue"]
)
def test_follow_up_to_a_cloud_answer_uses_api(query):
    assert route(query).target == "local"
    result = route(query, before="medium")
    assert result.target == "medium"
    assert result.reason == "Follow-up to an answer from the medium model."


@pytest.mark.parametrize("query", [EASY, "Who wrote Hamlet?", "Name three rivers in Asia."])
def test_new_subject_after_a_cloud_answer_uses_local_model(query):
    assert route(query, before="medium").target == "local"


def test_data_extraction_uses_api():
    assert route('Extract the date from: "We meet on 14 March." Reply with JSON only.').target == "medium"


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("Write a birthday message for my aunt.", "writing"),
        ("Draft a note to my neighbours about a party.", "writing"),
        ("Suggest a gift for a person who likes maps.", "advice"),
        ("How can I learn to swim as an adult?", "advice"),
        ("Give me advice about my first flat.", "advice"),
    ],
)
def test_writing_and_advice_use_api(query, reason):
    result = route(query)
    assert (result.target, result.reason) == ("medium", f"Hard question: {reason}.")


@pytest.mark.parametrize(
    "query", ["Who wrote Hamlet?", "How do magnets work?", "Which planets have rings?", "Explain tides."]
)
def test_facts_and_explanations_use_the_local_model(query):
    assert route(query).target == "local"


def test_manual_local_wins_over_a_follow_up():
    assert route("make it faster", mode="local", before="medium").target == "local"


@pytest.mark.parametrize(
    ("size", "available", "order"),
    [
        ("small", ALL, ["small", "local", "medium", "large"]),
        ("medium", ALL, ["medium", "large", "small", "local"]),
        ("large", ALL, ["large", "medium", "small", "local"]),
        ("local", ALL, ["local"]),
        ("small", TWO, ["local", "medium"]),
        ("large", TWO, ["medium", "local"]),
    ],
)
def test_a_model_that_fails_has_a_fixed_order_of_replacements(size, available, order):
    assert list(model_order(size, available)) == order


def test_size_follows_the_difficulty():
    many = (
        "```python\ndef f(x): return x```\nFind the bug. Then prove it. Then write a unit test. Also explain."
    )
    assert [route(q, available=ALL).target for q in (EASY, HARD, many)] == ["small", "medium", "large"]


def test_long_chat_skips_only_the_local_model():
    assert route(HARD, prompt_tokens=9000, available=ALL).order == ("medium", "large", "small")
    assert route(EASY, prompt_tokens=9000, available=ALL).target == "small"
    result = route(EASY, prompt_tokens=9000, available=TWO)
    assert (result.target, result.reason) == ("medium", "The chat is too long for the local model.")


def test_follow_up_keeps_the_larger_size():
    assert route("make it faster", before="large", available=ALL).target == "large"
    assert route("make it faster", before="small", available=ALL).target == "small"
    assert route(HARD, before="small", available=ALL).target == "medium"
