import pytest
from crosstown.router import route, score_query

EASY = "What is the capital of France?"
HARD = "Write a Python function that parses a SQL query, then add a unit test."


def test_easy_query_uses_local_model():
    result = route(EASY)
    assert (result.target, result.score) == ("local", 0.0)
    assert result.reason == "Easy question: no difficult parts."


def test_hard_query_uses_api_and_gives_the_reason():
    result = route(HARD)
    assert result.target == "api"
    assert "code" in result.reason


@pytest.mark.parametrize("query", [EASY, HARD, "word " * 10_000])
@pytest.mark.parametrize("mode", ["local", "api"])
def test_manual_selection_always_wins(query, mode):
    assert route(query, mode=mode).target == mode


def test_manual_local_warns_when_the_chat_is_too_long():
    assert "too long" in route(EASY, mode="local", prompt_tokens=9000).reason


def test_prompt_longer_than_local_context_uses_api():
    assert route(EASY, prompt_tokens=3073).target == "api"
    assert route(EASY, prompt_tokens=3072).target == "local"


def test_long_query_uses_api_without_a_token_count():
    assert route("hello " * 3000).target == "api"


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
    assert route(HARD, threshold=score).target == "api"
    assert route(HARD, threshold=score + 0.01).target == "local"


@pytest.mark.parametrize(
    "query", ["make it faster", "Why?", "Now add comments", "Explain step 2", "continue"]
)
def test_follow_up_to_a_cloud_answer_uses_api(query):
    assert route(query).target == "local"
    result = route(query, after_api=True)
    assert result.target == "api"
    assert result.reason == "Follow-up to an answer from the cloud model."


@pytest.mark.parametrize("query", [EASY, "Who wrote Hamlet?", "Name three rivers in Asia."])
def test_new_subject_after_a_cloud_answer_uses_local_model(query):
    assert route(query, after_api=True).target == "local"


def test_data_extraction_uses_api():
    assert route('Extract the date from: "We meet on 14 March." Reply with JSON only.').target == "api"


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
    assert (result.target, result.reason) == ("api", f"Hard question: {reason}.")


@pytest.mark.parametrize(
    "query", ["Who wrote Hamlet?", "How do magnets work?", "Which planets have rings?", "Explain tides."]
)
def test_facts_and_explanations_use_the_local_model(query):
    assert route(query).target == "local"


def test_manual_local_wins_over_a_follow_up():
    assert route("make it faster", mode="local", after_api=True).target == "local"
