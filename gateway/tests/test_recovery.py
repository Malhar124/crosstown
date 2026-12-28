"""One test for each row of the recovery table, plus the breaker and stream details."""

import asyncio
import json
import threading
from contextlib import aclosing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import litellm
import pytest
from crosstown.app import make_model
from crosstown.breaker import Breaker
from crosstown.config import Config
from crosstown.models import FakeModel, LiteLLMModel, NotAuthorized, RateLimited, parse_retry_after
from crosstown.recovery import Backend, run
from crosstown.router import Target
from litellm.exceptions import (
    BadRequestError,
    InternalServerError,
    MidStreamFallbackError,
    NotFoundError,
    RateLimitError,
)

ASK = [{"role": "user", "content": "hello"}]


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def make(api: FakeModel, local: FakeModel | None = None, limit=0.05):
    clock = Clock()
    backends: dict[Target, Backend] = {
        "medium": Backend(api, Breaker(clock=clock), limit),
        "local": Backend(local or FakeModel("local"), Breaker(clock=clock), limit),
    }
    return backends, clock


async def ask(backends, order=("medium", "local")):
    return [attempt async for kind, attempt, _ in run(backends, list(order), ASK) if kind == "end"]


def outcomes(attempts):
    return [(a.target, a.outcome) for a in attempts]


async def test_no_first_token_before_the_limit_starts_the_fallback():
    api = FakeModel(wait=10)
    backends, _ = make(api)
    attempts = await ask(backends)
    assert outcomes(attempts) == [("medium", "failed"), ("local", "ok")]
    assert attempts[0].error == "did not answer in 0.05 s"
    assert api.closed == 1  # the slow call was cancelled


async def test_error_before_the_first_token_starts_the_fallback():
    backends, _ = make(FakeModel(error=ConnectionError()))
    attempts = await ask(backends)
    assert outcomes(attempts) == [("medium", "failed"), ("local", "ok")]
    assert attempts[0].text == ""


async def test_error_after_some_tokens_keeps_the_partial_text():
    backends, _ = make(FakeModel(text="a b c d", error=ConnectionError(), error_after=2))
    attempts = await ask(backends)
    assert outcomes(attempts) == [("medium", "interrupted"), ("local", "ok")]
    assert attempts[0].text == "a b"
    assert attempts[0].estimated and attempts[0].output_tokens > 0


async def test_silent_connection_loss_during_an_answer_is_an_interruption():
    backends, _ = make(FakeModel(text="a b c d", hang_after=2))
    assert outcomes(await ask(backends)) == [("medium", "interrupted"), ("local", "ok")]


async def test_429_uses_the_local_model_until_retry_after():
    api = FakeModel(error=RateLimited(12))
    backends, clock = make(api)
    assert outcomes(await ask(backends)) == [("medium", "failed"), ("local", "ok")]
    api.error = None
    clock.now += 11
    assert outcomes(await ask(backends)) == [("medium", "skipped"), ("local", "ok")]
    assert api.calls == 1
    clock.now += 2
    assert outcomes(await ask(backends)) == [("medium", "ok")]


async def test_three_failures_open_the_breaker_for_30_s_then_one_test_request():
    api = FakeModel(error=ConnectionError())
    backends, clock = make(api)
    for _ in range(3):
        await ask(backends)
    assert outcomes(await ask(backends)) == [("medium", "skipped"), ("local", "ok")]
    assert api.calls == 3

    clock.now += 31
    assert outcomes(await ask(backends)) == [("medium", "failed"), ("local", "ok")]
    assert api.calls == 4
    assert backends["medium"].breaker.blocked()  # the test request failed, so it opened again

    clock.now += 31
    api.error = None
    assert outcomes(await ask(backends)) == [("medium", "ok")]
    assert backends["medium"].breaker.blocked() is None


def test_wait_is_the_time_until_the_next_call():
    clock = Clock()
    breaker = Breaker(clock=clock)
    breaker.failure()
    assert breaker.wait() == 0  # one failure does not stop the calls
    breaker.failure()
    breaker.failure()
    clock.now += 10
    assert breaker.wait() == 20
    breaker.rate_limited(45)
    assert breaker.wait() == 45
    clock.now += 60
    assert breaker.wait() == 0


async def test_only_one_test_request_at_a_time():
    api = FakeModel(error=ConnectionError())
    backends, clock = make(api)
    for _ in range(3):
        await ask(backends)
    clock.now += 31
    api.error, api.token_delay = None, 0.01
    first, second = await asyncio.gather(ask(backends), ask(backends))
    assert outcomes(first) == [("medium", "ok")]
    assert outcomes(second) == [("medium", "skipped"), ("local", "ok")]


async def test_both_models_fail_and_each_is_called_one_time_only():
    api, local = FakeModel(error=ConnectionError()), FakeModel(error=ConnectionError())
    backends, _ = make(api, local)
    assert outcomes(await ask(backends)) == [("medium", "failed"), ("local", "failed")]
    assert (api.calls, local.calls) == (1, 1)


async def test_closed_page_cancels_the_model_call_and_keeps_the_partial_text():
    api = FakeModel(text="a b c d", token_delay=0.01)
    backends, _ = make(api)
    async with aclosing(run(backends, ["medium", "local"], ASK)) as events:
        _, attempt, _ = await anext(events)
        await anext(events)  # the first token
    assert (attempt.outcome, attempt.text) == ("stopped", "a")
    assert api.closed == 1
    assert backends["medium"].breaker.failures == 0


async def test_missing_key_gives_a_clear_error_without_a_network_call(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(NotAuthorized):
        await anext(LiteLLMModel("groq/openai/gpt-oss-120b").stream(ASK))


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (NotFoundError("", "x", "gemini"), "is not available from its provider"),
        (BadRequestError("", "x", "gemini"), "refused the question (error 400)"),
        (InternalServerError("", "x", "groq"), "lost its connection"),
        (ConnectionError(), "lost its connection"),
    ],
)
async def test_error_message_tells_the_real_cause(error, message, caplog):
    backends, _ = make(FakeModel(error=error))
    assert (await ask(backends))[0].error == message
    assert str(getattr(error, "status_code", "")) in caplog.text


async def test_empty_answer_starts_the_fallback():
    backends, _ = make(FakeModel(text=""))
    assert outcomes(await ask(backends)) == [("medium", "failed"), ("local", "ok")]


async def test_cancelled_test_request_does_not_block_the_model():
    clock = Clock()
    breaker = Breaker(clock=clock)
    for _ in range(3):
        breaker.failure()
    clock.now += 31
    breaker.start()
    assert breaker.blocked()
    breaker.cancelled()
    assert breaker.blocked() is None


@pytest.mark.parametrize(
    ("value", "seconds"),
    [("7", 7), ("2.5", 2.5), (None, 30), ("nonsense", 30), ("Wed, 21 Oct 2015 07:28:00 GMT", 0)],
)
def test_retry_after_formats(value, seconds):
    assert parse_retry_after(value) == seconds


async def test_a_rate_limit_that_litellm_wraps_is_a_rate_limit(monkeypatch):
    """Gemini reports the 429 on the first read of the stream, inside another error."""
    limit = RateLimitError("429", "gemini", "judge")

    async def stream():
        raise MidStreamFallbackError("429", "judge", "gemini", original_exception=limit)
        yield

    async def completion(**_):
        return stream()

    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(litellm, "acompletion", completion)
    with pytest.raises(RateLimited):
        _ = [chunk async for chunk in LiteLLMModel("gemini/judge").stream(ASK)]


@pytest.fixture
def ollama():
    """A small Ollama server that sends the lines in `lines`, and then closes the connection."""
    lines = []
    bodies = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            bodies.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            self.send_response(200)
            self.end_headers()
            for line in lines:
                self.wfile.write(json.dumps({"model": "m", "created_at": "", **line}).encode() + b"\n")

        def do_GET(self):
            self.send_error(404)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever).start()
    config = Config(ollama_url=f"http://127.0.0.1:{server.server_port}")
    yield lines, bodies, make_model("ollama_chat/m", "local", config)
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("reason", ["stop", "length", None])
async def test_local_answer_that_ends_without_a_reason_is_not_complete(ollama, reason):
    lines, _, model = ollama
    lines.append({"message": {"role": "assistant", "content": "Half an ans"}, "done": False})
    if reason:
        end = {"done": True, "done_reason": reason, "prompt_eval_count": 3, "eval_count": 3}
        lines.append({"message": {"role": "assistant", "content": ""}, **end})
    text, finish = "", None
    try:
        async for chunk in model.stream(ASK):
            text += chunk.text
            finish = chunk.finish or finish
    except ConnectionError:
        finish = None
    assert (text, finish) == ("Half an ans", reason)


async def test_local_model_does_not_use_its_tokens_to_think(ollama):
    """`qwen3.5:4b` thinks by default, and then reaches the output limit before the answer starts."""
    lines, bodies, model = ollama
    lines.append({"message": {"role": "assistant", "content": "OK"}, "done": True, "done_reason": "stop"})
    assert "".join([chunk.text async for chunk in model.stream(ASK)]) == "OK"
    assert bodies[-1]["think"] is False
