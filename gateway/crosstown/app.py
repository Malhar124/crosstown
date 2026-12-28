"""HTTP API. `POST /chat` sends the AI SDK UI message stream (version 1) over SSE."""

import asyncio
import json
import logging
import os
import time
import uuid
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing, asynccontextmanager
from dataclasses import asdict, replace
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from opentelemetry import trace
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import config as settings
from .breaker import Breaker
from .district import Place, ask_model, place_in_chat
from .models import FakeModel, LiteLLMModel, Messages, Model, Switchable
from .recovery import NAMES, Attempt, Backend, run
from .router import Mode, Route, Target, estimate_tokens, route
from .store import PRICE_VERSION, Price, Store
from .telemetry import Telemetry

log = logging.getLogger("crosstown")
RESULTS = settings.ROOT / "evals" / "results.json"
ID = r"^[A-Za-z0-9_-]{1,64}$"
ChatId = Annotated[str, PathParam(pattern=ID)]


class TextPart(BaseModel):
    type: Literal["text"]
    text: str = Field(max_length=100_000)


class UserMessage(BaseModel):
    id: str = Field(pattern=ID)
    role: Literal["user"]
    parts: list[TextPart] = Field(min_length=1, max_length=20)

    @property
    def text(self) -> str:
        return "\n".join(part.text for part in self.parts).strip()


class ChatRequest(BaseModel):
    id: str = Field(pattern=ID)
    message: UserMessage
    mode: Mode = "auto"


class CloudSwitch(BaseModel):
    connected: bool


class Live:
    """One running answer. It continues without a reader, and each reader gets all events from the start."""

    def __init__(self, events: AsyncGenerator[str]):
        self.events: list[str] = []
        self.changed = asyncio.Event()
        self.task = asyncio.create_task(self._collect(events))
        self.task.add_done_callback(lambda _: self._wake())

    async def _collect(self, events: AsyncGenerator[str]) -> None:
        async for event in events:
            self.events.append(event)
            self._wake()

    def _wake(self) -> None:
        self.changed.set()
        self.changed = asyncio.Event()

    async def read(self) -> AsyncGenerator[str]:
        sent = 0
        while True:
            while sent < len(self.events):
                sent += 1
                yield self.events[sent - 1]
            if self.task.done():
                self.task.result()  # an error must break the stream, not end it silently
                return
            await self.changed.wait()

    async def stop(self) -> None:
        self.task.cancel()
        await asyncio.wait([self.task])


def event_stream(live: Live) -> StreamingResponse:
    headers = {"x-vercel-ai-ui-message-stream": "v1", "cache-control": "no-cache"}
    return StreamingResponse(live.read(), media_type="text/event-stream", headers=headers)


def sse(part: dict[str, Any]) -> str:
    return f"data: {json.dumps(part, ensure_ascii=False)}\n\n"


def history(messages: list[dict[str, Any]]) -> Messages:
    """The model gets questions and the last text of each answer. Notices and cut answers stay out."""
    result = []
    for message in messages:
        texts = [part["text"] for part in message["parts"] if part["type"] == "text" and part["text"].strip()]
        if texts:
            result.append({"role": message["role"], "content": texts[-1]})
    return result


def used_api(messages: list[dict[str, Any]]) -> bool:
    """True if the last answer used the API model, or tried to. The last message is the new question."""
    parts = messages[-2]["parts"] if len(messages) > 1 else []
    return any(
        part["type"] in ("data-route", "data-notice") and part["data"]["target"] == "api" for part in parts
    )


def make_model(name: str, target: Target, config: settings.Config) -> Model:
    if name == "fake":
        fake_name = "fake-cloud" if target == "api" else "fake-local"
        return FakeModel(fake_name, wait=0.3, token_delay=0.05)
    if target == "local":
        options = {
            "api_base": config.ollama_url,
            "num_ctx": config.local_context,
            "max_tokens": config.local_output,
            "keep_alive": "30m",
            "think": False,  # some models use all their output tokens to think, and give an empty answer
        }
    else:
        options = {"max_tokens": config.api_output}
    return LiteLLMModel(name, options)


async def load_local_model(config: settings.Config) -> None:
    """The first answer is slow if Ollama must load the model. A failure here is not fatal."""
    body = {
        "model": config.local_model.split("/", 1)[-1],
        "keep_alive": "30m",
        "options": {"num_ctx": config.local_context},
    }
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            (await client.post(f"{config.ollama_url}/api/generate", json=body)).raise_for_status()
    except httpx.HTTPError as error:
        log.warning("The local model did not load: %s", type(error).__name__)


def create_app(
    config: settings.Config | None = None,
    models: Mapping[Target, Model] | None = None,
    results: Path = RESULTS,
) -> FastAPI:
    config = config or settings.load()
    store = Store(config.db)
    store.place_old_requests()
    telemetry = Telemetry()
    local = models["local"] if models else make_model(config.local_model, "local", config)
    api = models["api"] if models else make_model(config.api_model, "api", config)
    switch = Switchable(api) if config.dev else None
    backends: dict[Target, Backend] = {
        "local": Backend(local, Breaker(), config.local_limit_s),
        "api": Backend(switch or api, Breaker(), config.api_limit_s),
    }
    api_price = store.price(api.name)
    if api_price is None:
        log.warning("No list price for %s. Its cost shows as 0. Add it in store.py.", api.name)
    prices: dict[Target, Price | None] = {"local": None, "api": api_price}

    running: dict[str, Live] = {}
    # The local model finds a district after the answer. A new question stops it, so it delays no answer.
    # The evaluation turns the fallback off, and it must measure only its own calls.
    can_ask = config.fallback and local.name.startswith("ollama")
    finding: set[asyncio.Task[None]] = set()
    closing = asyncio.Event()

    def place_question(chat_id: str, text: str, first: bool) -> Place:
        """The first question selects the district of the chat. Later questions select only their building."""
        place = place_in_chat(text, None if first else store.district(chat_id))
        return place if place.district or can_ask else replace(place, district="town")

    async def find_district(chat_id: str, text: str) -> None:
        store.move_chat(chat_id, await ask_model(text, config) or "town")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        warm = None
        if models is None and config.local_model.startswith("ollama"):
            warm = asyncio.create_task(load_local_model(config))
        yield
        for task in (warm, *finding):
            if task:
                task.cancel()
        closing.set()
        for live in list(running.values()):
            await live.stop()
        telemetry.close()
        store.close()

    app = FastAPI(title="Crosstown gateway", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[config.web_origin, config.web_origin.replace("localhost", "127.0.0.1")],
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["content-type"],
    )

    async def answer(
        chat: ChatRequest, decision: Route, messages: Messages, place: Place
    ) -> AsyncGenerator[str]:
        request_id = uuid.uuid4().hex
        created = time.time()
        root = telemetry.tracer.start_span(
            "chat", attributes={"crosstown.request_id": request_id, "crosstown.mode": chat.mode}
        )
        parent = trace.set_span_in_context(root)
        trace_id = format(root.get_span_context().trace_id, "032x")
        with telemetry.tracer.start_as_current_span("route", context=parent) as span:
            span.set_attributes({"crosstown.score": decision.score, "crosstown.selected": decision.target})

        other: Target = "local" if decision.target == "api" else "api"
        fits = other == "api" or prompt_size(messages) <= local_limit
        # The user selects the local model to keep a question on this computer, so the cloud is no substitute.
        can_change = config.fallback and fits and chat.mode != "local"
        order: list[Target] = [decision.target, other] if can_change else [decision.target]
        too_long = "" if fits else " The chat is too long for the local model. Start a new chat."
        parts: list[dict[str, Any]] = []
        attempts: list[Attempt] = []
        call_span = None

        def data(kind: str, value: dict[str, Any]) -> str:
            part = {"type": f"data-{kind}", "id": f"{kind}-{len(parts)}", "data": value}
            parts.append(part)
            return sse(part)

        def finish() -> dict[str, Any]:
            """Write the ledger. No `await` here: it must also complete during a cancellation."""
            for a in attempts:
                price = prices[a.target]
                a.cost_usd = price.cost(a.input_tokens, a.output_tokens) if price else 0.0
            last = attempts[-1]
            outcome = last.outcome if last.outcome in ("ok", "stopped") else "failed"
            answered = last.target if outcome == "ok" else None
            first = next((a.first_token_ms for a in attempts if a.first_token_ms is not None), None)
            row = {
                "id": request_id,
                "chat_id": chat.id,
                "message_id": f"msg_{request_id}",
                "created_at": created,
                "query": chat.message.text[:200],
                "mode": chat.mode,
                "score": decision.score,
                "reason": decision.reason,
                "selected": decision.target,
                "answered": answered,
                "outcome": outcome,
                "first_token_ms": first,
                "total_ms": last.end_ms or 0,
                "input_tokens": sum(a.input_tokens for a in attempts),
                "output_tokens": sum(a.output_tokens for a in attempts),
                "cost_usd": round(sum(a.cost_usd for a in attempts), 10),
                "price_version": api_price.version if api_price else PRICE_VERSION,
                "trace_id": trace_id,
            }
            data(
                "usage",
                {
                    "requestId": request_id,
                    "outcome": outcome,
                    "costUsd": row["cost_usd"],
                    "priceVersion": row["price_version"],
                    "firstTokenMs": first,
                    "totalMs": row["total_ms"],
                    "inputTokens": row["input_tokens"],
                    "outputTokens": row["output_tokens"],
                    "score": decision.score,
                    "cut": last.finish == "length",
                    "traceId": trace_id,
                },
            )
            store.save_answer(row, attempts, parts, place)

            labels = {"selected": decision.target, "answered": answered or "none", "outcome": outcome}
            telemetry.requests.add(1, labels)
            telemetry.cost.add(row["cost_usd"])
            for a in attempts:
                telemetry.tokens.add(a.input_tokens, {"target": a.target, "kind": "input"})
                telemetry.tokens.add(a.output_tokens, {"target": a.target, "kind": "output"})
                if a.first_token_ms is not None:
                    telemetry.first_token.record((a.first_token_ms - a.start_ms) / 1000, {"target": a.target})
            root.set_attributes({"crosstown.outcome": outcome, "crosstown.cost_usd": row["cost_usd"]})
            root.end()
            return parts[-1]

        try:
            yield sse({"type": "start", "messageId": f"msg_{request_id}"})
            async with aclosing(run(backends, order, messages)) as events:
                async for kind, attempt, text in events:
                    text_id = f"text-{len(attempts)}"
                    if kind == "start":
                        attempts.append(attempt)
                        call_span = telemetry.tracer.start_span(
                            "model.call",
                            context=parent,
                            attributes={"crosstown.target": attempt.target, "crosstown.model": attempt.model},
                        )
                        yield data(
                            "route",
                            {
                                "target": attempt.target,
                                "model": attempt.model,
                                "score": decision.score,
                                "reason": decision.reason
                                if attempt.target == decision.target
                                else f"The {NAMES[decision.target]} did not complete the answer.",
                                "place": asdict(place),
                            },
                        )
                    elif kind == "delta":
                        if attempt.text == text:
                            if call_span:
                                call_span.add_event("first token")
                            parts.append({"type": "text", "text": ""})
                            yield sse({"type": "text-start", "id": text_id})
                        parts[-1]["text"] += text
                        yield sse({"type": "text-delta", "id": text_id, "delta": text})
                    else:
                        if attempt.outcome == "skipped":
                            attempts.append(attempt)
                        if attempt.first_token_ms is not None:
                            yield sse({"type": "text-end", "id": text_id})
                        if call_span:
                            call_span.set_attribute("crosstown.outcome", attempt.outcome)
                            call_span.end()
                            call_span = None
                        if attempt.outcome != "ok":
                            if attempt.target == order[0] and len(order) > 1:
                                telemetry.fallbacks.add(1, {"from": attempt.target})
                                root.add_event("fallback", {"crosstown.from": attempt.target})
                            yield data(
                                "notice",
                                {
                                    "target": attempt.target,
                                    "kind": attempt.outcome,
                                    "tokens": attempt.output_tokens,
                                    "text": f"The {NAMES[attempt.target]} {attempt.error}." + too_long,
                                },
                            )
        except asyncio.CancelledError:
            pass  # a stop: save the partial text below, and send the usage to the readers
        finally:
            if call_span:
                call_span.set_attribute("crosstown.outcome", "stopped")
                call_span.end()
            if attempts:
                usage = finish()
            else:
                usage = None
                root.end()
        if usage:
            yield sse(usage)
            reason = "stop" if usage["data"]["outcome"] == "ok" else "error"
            yield sse({"type": "finish", "finishReason": "length" if usage["data"]["cut"] else reason})
            yield "data: [DONE]\n\n"

    local_limit = config.local_context - config.local_output

    def prompt_size(messages: Messages) -> int:
        return sum(estimate_tokens(m["content"]) for m in messages)

    @app.post("/chat")
    async def chat(body: ChatRequest) -> StreamingResponse:
        if not body.message.text:
            raise HTTPException(422, "The question is empty.")
        while live := running.get(body.id):
            await live.stop()
        for task in finding:
            task.cancel()
        store.save_question(body.id, body.message.id, body.message.text)
        saved = store.messages(body.id)
        messages = history(saved)
        decision = route(
            messages[-1]["content"],
            mode=body.mode,
            prompt_tokens=prompt_size(messages),
            local_limit=local_limit,
            threshold=config.threshold,
            after_api=used_api(saved),
        )
        place = place_question(body.id, body.message.text, first=len(saved) == 1)
        live = running[body.id] = Live(answer(body, decision, messages, place))

        def done(_: asyncio.Task[None]) -> None:
            running.pop(body.id)
            if place.district is None and not running and not closing.is_set():
                task = asyncio.create_task(find_district(body.id, messages[0]["content"]))
                finding.add(task)
                task.add_done_callback(finding.discard)

        live.task.add_done_callback(done)
        return event_stream(live)

    @app.get("/chat/{chat_id}/stream")
    async def resume_chat(chat_id: ChatId) -> Response:
        """The running answer from its start. 204 if no answer runs."""
        live = running.get(chat_id)
        return event_stream(live) if live else Response(status_code=204)

    @app.post("/chat/{chat_id}/stop", status_code=204)
    async def stop_chat(chat_id: ChatId) -> None:
        if live := running.get(chat_id):
            await live.stop()

    @app.get("/chats")
    async def get_chats(
        q: Annotated[str, Query(max_length=200)] = "", limit: Annotated[int, Query(ge=1, le=1000)] = 100
    ) -> dict[str, Any]:
        found = store.chats(q, limit + 1)
        return {"chats": found[:limit], "more": len(found) > limit}

    @app.delete("/chats/{chat_id}", status_code=204)
    async def delete_chat(chat_id: ChatId) -> None:
        if live := running.get(chat_id):
            await live.stop()
        store.delete_chat(chat_id)

    @app.get("/chats/latest")
    async def latest_chat() -> dict[str, str | None]:
        return {"id": store.latest_chat()}

    @app.get("/chats/{chat_id}")
    async def get_chat(chat_id: ChatId) -> list[dict[str, Any]]:
        return store.messages(chat_id)

    @app.get("/requests")
    async def get_requests(limit: Annotated[int, Query(ge=1, le=200)] = 50) -> dict[str, Any]:
        return {"month": store.month(), "requests": store.requests(limit)}

    @app.get("/costs")
    async def get_costs() -> dict[str, Any]:
        return {"model": api.name, "price": api_price, "days": store.costs(api_price)}

    @app.get("/evals")
    def get_evals() -> dict[str, Any] | None:
        return json.loads(results.read_text()) if results.exists() else None

    @app.get("/status")
    async def status() -> dict[str, Any]:
        return {
            "dev": config.dev,
            "traces": telemetry.exporting,
            "connected": switch.connected if switch else True,
            "available": {target: b.breaker.blocked() is None for target, b in backends.items()},
            "retry_s": {target: round(b.breaker.wait(), 1) for target, b in backends.items()},
        }

    if switch:

        @app.post("/dev/cloud")
        async def set_cloud(body: CloudSwitch) -> dict[str, bool]:
            switch.connected = body.connected
            if body.connected:
                backends["api"].breaker.success()
            return {"connected": switch.connected}

    return app


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    # Local use only: this API has no login.
    uvicorn.run(create_app(), host="127.0.0.1", port=int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
