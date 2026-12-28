"""The model client. Each model gives the same stream of `Chunk` objects."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Protocol

import anyio
import litellm
from litellm.exceptions import (
    AuthenticationError,
    MidStreamFallbackError,
    PermissionDeniedError,
    RateLimitError,
)

litellm.suppress_debug_info = True
logging.getLogger("LiteLLM").setLevel(logging.WARNING)

DEFAULT_RETRY_AFTER = 30.0
Messages = list[dict[str, str]]


@dataclass(frozen=True)
class Chunk:
    text: str = ""
    input_tokens: int | None = None
    output_tokens: int | None = None
    finish: str | None = None


class RateLimited(Exception):
    def __init__(self, retry_after: float):
        super().__init__(f"rate limit, retry after {retry_after} s")
        self.retry_after = retry_after


class NotAuthorized(Exception):
    pass


class Model(Protocol):
    @property
    def name(self) -> str: ...

    def stream(self, messages: Messages) -> AsyncGenerator[Chunk]: ...


def has_key(name: str) -> bool:
    """True if the environment has the key of the provider, or if the model needs none."""
    return (
        name == "fake" or name.startswith("ollama") or not litellm.validate_environment(name)["missing_keys"]
    )


def parse_retry_after(value: str | None) -> float:
    """RFC 9110 permits a number of seconds or an HTTP date."""
    if not value:
        return DEFAULT_RETRY_AFTER
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except ValueError:
        return DEFAULT_RETRY_AFTER
    return max(0.0, (when.replace(tzinfo=when.tzinfo or UTC) - datetime.now(UTC)).total_seconds())


@dataclass
class LiteLLMModel:
    name: str
    options: dict[str, Any] = field(default_factory=dict)

    async def stream(self, messages: Messages) -> AsyncGenerator[Chunk]:
        if not has_key(self.name):
            raise NotAuthorized
        response: Any = None
        try:
            response = await litellm.acompletion(
                model=self.name,
                messages=messages,
                stream=True,
                stream_options={"include_usage": True},
                num_retries=0,
                max_retries=0,
                **self.options,
            )
            async for part in response:
                usage = getattr(part, "usage", None)
                choice = part.choices[0] if part.choices else None
                yield Chunk(
                    text=(choice and choice.delta.content) or "",
                    input_tokens=usage and usage.prompt_tokens,
                    output_tokens=usage and usage.completion_tokens,
                    finish=choice and choice.finish_reason,
                )
            # LiteLLM adds a normal end when Ollama stops in the middle. This value is only from Ollama.
            if self.name.startswith("ollama") and response.received_finish_reason is None:
                raise ConnectionError("The answer ended without a finish reason.")
        except RateLimitError as error:
            headers = getattr(getattr(error, "response", None), "headers", None) or {}
            raise RateLimited(parse_retry_after(headers.get("retry-after"))) from error
        except MidStreamFallbackError as error:
            # Gemini reports a 429 here. LiteLLM does not keep its retry-after value.
            if isinstance(error.original_exception, RateLimitError):
                raise RateLimited(DEFAULT_RETRY_AFTER) from error
            raise
        except (AuthenticationError, PermissionDeniedError) as error:
            raise NotAuthorized from error
        finally:
            # A closed connection is what makes Ollama stop. It must close during a cancellation too.
            if response is not None:
                with anyio.move_on_after(1, shield=True):
                    await response.aclose()


@dataclass
class FakeModel:
    """For tests and for development without a key. It can wait, fail, return 429, or stop."""

    name: str = "fake"
    text: str = "This is a test answer from the fake model. It has no real knowledge."
    wait: float = 0
    token_delay: float = 0
    error: Exception | None = None
    error_after: int = 0
    hang_after: int | None = None
    calls: int = 0
    closed: int = 0

    async def stream(self, messages: Messages) -> AsyncGenerator[Chunk]:
        self.calls += 1
        try:
            await asyncio.sleep(self.wait)
            words = self.text.split(" ")
            for i, word in enumerate(words):
                if self.error and i == self.error_after:
                    raise self.error
                if i == self.hang_after:
                    await asyncio.sleep(3600)
                await asyncio.sleep(self.token_delay)
                yield Chunk(text=word if i == 0 else f" {word}")
            yield Chunk(input_tokens=10, output_tokens=len(words), finish="stop")
        finally:
            self.closed += 1


@dataclass
class Switchable:
    """Development only: lets the UI disconnect the cloud, also during an answer."""

    model: Model
    connected: bool = True

    @property
    def name(self) -> str:
        return self.model.name

    async def stream(self, messages: Messages) -> AsyncGenerator[Chunk]:
        self._check()
        async with aclosing(self.model.stream(messages)) as chunks:
            async for chunk in chunks:
                self._check()
                yield chunk

    def _check(self) -> None:
        if not self.connected:
            raise ConnectionError("disconnected by the development switch")
