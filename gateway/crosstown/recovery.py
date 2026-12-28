"""Call the selected model. If it fails, call each of its replacements one time only."""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from typing import Literal

import litellm
from litellm.exceptions import NotFoundError, Timeout

from .breaker import Breaker
from .models import Messages, Model, NotAuthorized, RateLimited
from .router import Target

log = logging.getLogger("crosstown")

Outcome = Literal["running", "ok", "skipped", "failed", "interrupted", "stopped"]


@dataclass
class Attempt:
    target: Target
    model: str
    start_ms: int
    outcome: Outcome = "running"
    text: str = ""
    error: str | None = None
    first_token_ms: int | None = None
    end_ms: int | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    estimated: bool = False
    finish: str | None = None
    cost_usd: float = 0.0


@dataclass
class Backend:
    model: Model
    breaker: Breaker
    # Seconds to wait for the first token, and then for each next token. A lost network gives no error,
    # so without the second use a disconnected answer would wait forever.
    limit: float


class EmptyAnswer(Exception):
    pass


def explain(error: Exception, limit: float) -> str:
    if isinstance(error, TimeoutError | Timeout):
        return f"did not answer in {limit:g} s"
    if isinstance(error, RateLimited):
        return "is at its rate limit"
    if isinstance(error, NotAuthorized):
        return "needs a valid API key"
    if isinstance(error, EmptyAnswer):
        return "gave an empty answer"
    if isinstance(error, NotFoundError):
        return "is not available from its provider"
    status = getattr(error, "status_code", None) or 0
    if 400 <= status < 500:
        return f"refused the question (error {status})"
    # LiteLLM reports a lost network as 500, so these two look the same.
    return "lost its connection"


def count_tokens(attempt: Attempt, messages: Messages) -> None:
    """The provider sends usage in the last chunk. A cut stream has none, so estimate it."""
    if attempt.input_tokens or attempt.first_token_ms is None:
        return
    attempt.estimated = True
    attempt.input_tokens = litellm.token_counter(model="", messages=messages)
    attempt.output_tokens = litellm.token_counter(model="", text=attempt.text)


async def run(
    backends: Mapping[Target, Backend], order: Sequence[Target], messages: Messages
) -> AsyncGenerator[tuple[Literal["start", "delta", "end"], Attempt, str]]:
    """`order` has the selected model and, if permitted, its replacements."""
    began = time.monotonic()

    def now() -> int:
        return round((time.monotonic() - began) * 1000)

    for target in order:
        backend = backends[target]
        breaker = backend.breaker
        attempt = Attempt(target, backend.model.name, now())
        if why := breaker.blocked():
            attempt.outcome, attempt.error, attempt.end_ms = "skipped", why, now()
            yield "end", attempt, ""
            continue
        breaker.start()
        try:
            yield "start", attempt, ""
            async with aclosing(backend.model.stream(messages)) as chunks:
                while True:
                    async with asyncio.timeout(backend.limit):
                        chunk = await anext(chunks, None)
                    if chunk is None:
                        break
                    attempt.input_tokens = chunk.input_tokens or attempt.input_tokens
                    attempt.output_tokens = chunk.output_tokens or attempt.output_tokens
                    attempt.finish = chunk.finish or attempt.finish
                    if chunk.text:
                        if attempt.first_token_ms is None:
                            attempt.first_token_ms = now()
                        attempt.text += chunk.text
                        yield "delta", attempt, chunk.text
            if not attempt.text.strip():
                raise EmptyAnswer
            attempt.outcome = "ok"
            breaker.success()
        except Exception as error:
            # Log the type and the status only. The message can contain the prompt.
            status = getattr(error, "status_code", None)
            log.warning("%s failed: %s %s", backend.model.name, type(error).__name__, status or "")
            attempt.outcome = "failed" if attempt.first_token_ms is None else "interrupted"
            attempt.error = explain(error, backend.limit)
            if isinstance(error, RateLimited):
                breaker.rate_limited(error.retry_after)
            else:
                breaker.failure()
        finally:
            if attempt.outcome == "running":  # the user stopped the request or closed the page
                attempt.outcome = "stopped"
                breaker.cancelled()
            attempt.end_ms = now()
            count_tokens(attempt, messages)
        yield "end", attempt, ""
        if attempt.outcome == "ok":
            return
