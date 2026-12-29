"""HTTP API. `POST /chat` sends the AI SDK UI message stream (version 1) over SSE."""

import asyncio
import hashlib
import json
import logging
import os
import secrets
import time
import uuid
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing, asynccontextmanager
from dataclasses import asdict, replace
from itertools import takewhile
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import config as settings
from .breaker import Breaker
from .district import Place, ask_model, place_in_chat
from .limits import Limit, address_of
from .login import MAX_AGE, Google, LoginError
from .models import FakeModel, LiteLLMModel, Messages, Model, Switchable, has_key
from .recovery import Attempt, Backend, run
from .router import SIZES, Mode, Route, Target, estimate_tokens, route
from .store import LOCAL, PRICE_VERSION, Price, Store
from .telemetry import Telemetry

log = logging.getLogger("crosstown")
RESULTS = settings.ROOT / "evals" / "results.json"
ID = r"^[A-Za-z0-9_-]{1,64}$"
ChatId = Annotated[str, PathParam(pattern=ID)]
# "__Host-" refuses a cookie from a different subdomain.
COOKIE = "__Host-crosstown"
# From the start of a login to the reply of Google.
LOGIN_COOKIE = "__Host-crosstown-login"
MAX_BODY = 4_000_000  # bytes
LOGIN_DAYS = 90  # then a person signs in again, also if they ask a question each day


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TextPart(Strict):
    type: Literal["text"]
    text: str = Field(max_length=100_000)


class UserMessage(Strict):
    id: str = Field(pattern=ID)
    role: Literal["user"]
    parts: list[TextPart] = Field(min_length=1, max_length=20)

    @property
    def text(self) -> str:
        return "\n".join(part.text for part in self.parts).strip()


class ChatRequest(Strict):
    id: str = Field(pattern=ID)
    message: UserMessage
    mode: Mode = "auto"


class CloudSwitch(Strict):
    connected: bool


def new_token() -> str:
    """The time is for `LOGIN_DAYS`. Nobody can change it, because the database has the hash of all of it."""
    return f"{int(time.time())}.{secrets.token_urlsafe(32)}"


def visitor_of(token: str) -> str:
    """The database has only this hash, so a copy of it does not open the chats."""
    return hashlib.sha256(token.encode()).hexdigest()


def get_token(request: Request) -> str:
    return visitor_of(request.cookies.get(COOKIE, ""))


async def get_visitor(request: Request) -> str:
    """In public mode, the cookie is the only key to the chats. A login makes it a key to an account."""
    if not request.app.state.public:
        return LOCAL
    token = get_token(request)
    return request.app.state.store.account(token) or token


Visitor = Annotated[str, Depends(get_visitor)]


class BodyLimit:
    """Stops a very large request before it fills the memory."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        size = 0

        async def limited() -> Message:
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > MAX_BODY:
                raise HTTPException(413, "The request is too large.")
            return message

        await self.app(scope, limited, send)


class PrivateReplies:
    """No cache keeps a reply, and no browser opens one as a page."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def private(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("cache-control", "no-store")
                headers["x-content-type-options"] = "nosniff"
            await send(message)

        await self.app(scope, receive, private)


class Live:
    """One running answer. It continues without a reader, and each reader gets all events from the start."""

    def __init__(self, events: AsyncGenerator[str], visitor: str):
        self.visitor = visitor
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
                if not self.task.cancelled():  # a stop before the first event
                    self.task.result()  # an error must break the stream, not end it silently
                return
            await self.changed.wait()

    async def stop(self) -> None:
        self.task.cancel()
        await asyncio.wait([self.task])


def event_stream(live: Live) -> StreamingResponse:
    # "no-transform": the web server must not compress the stream, because that holds the words back.
    headers = {"x-vercel-ai-ui-message-stream": "v1", "cache-control": "no-store, no-transform"}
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


def selected_before(messages: list[dict[str, Any]]) -> Target | None:
    """The model that was selected for the last answer. The last message is the new question."""
    parts = messages[-2]["parts"] if len(messages) > 1 else []
    tried = (part["data"]["target"] for part in parts if part["type"] in ("data-route", "data-notice"))
    return next(tried, None)


def make_model(name: str, target: Target, config: settings.Config) -> Model:
    if name == "fake":
        return FakeModel(f"fake-{target}", wait=0.3, token_delay=0.05)
    if target == "local":
        options = {
            "api_base": config.ollama_url,
            "num_ctx": config.local_context,
            "max_tokens": config.local_output,
            "keep_alive": "30m",
            "think": False,  # some models use all their output tokens to think, and give an empty answer
        }
    else:
        options = {"max_tokens": config.cloud_output}
    return LiteLLMModel(name, options)


def set_up_models(config: settings.Config) -> dict[Target, Model]:
    """The models that can answer. A model without a key is not one of them."""
    names: dict[Target, str] = {size: getattr(config, f"{size}_model") for size in SIZES}
    return {
        size: make_model(name, size, config)
        for size, name in names.items()
        if name != "none" and has_key(name)
    }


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
    google: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    config = config or settings.load()
    settings.check(config)
    store = Store(config.db)
    store.place_old_requests()
    telemetry = Telemetry()
    ready = dict(models or set_up_models(config))
    if not ready:
        raise SystemExit("No model is set up. Add a key to .env, or set CROSSTOWN_LOCAL_MODEL.")
    largest = max(ready, key=SIZES.index)
    switches: dict[Target, Switchable] = {}
    if config.dev:
        switches = {target: Switchable(model) for target, model in ready.items() if target != "local"}
    limits = {"local": config.local_limit_s, "large": config.large_limit_s}
    backends: dict[Target, Backend] = {
        target: Backend(switches.get(target, model), Breaker(), limits.get(target, config.cloud_limit_s))
        for target, model in ready.items()
    }
    prices: dict[Target, Price | None] = {
        target: None if target == "local" else store.price(model.name) for target, model in ready.items()
    }
    for target, price in prices.items():
        if target != "local" and price is None:
            log.warning("No list price for %s. Its cost shows as 0. Add it in store.py.", ready[target].name)

    running: dict[str, Live] = {}
    # The local model finds a district after the answer. A new question stops it, so it delays no answer.
    # The evaluation turns the fallback off, and it must measure only its own calls.
    can_ask = config.fallback and "local" in ready and ready["local"].name.startswith("ollama")
    finding: set[asyncio.Task[None]] = set()
    closing = asyncio.Event()

    def place_question(chat_id: str, text: str, first: bool) -> Place:
        """The first question selects the district of the chat. Later questions, and a new answer to the same
        question, select only their building."""
        place = place_in_chat(text, None if first else store.district(chat_id))
        return place if place.district or can_ask else replace(place, district="town")

    async def find_district(chat_id: str, text: str) -> None:
        store.move_chat(chat_id, await ask_model(text, config) or "town")

    async def delete_old_chats() -> None:
        while True:
            store.delete_old(guest_days, config.keep_days)
            await asyncio.sleep(3600)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        cleaner = asyncio.create_task(delete_old_chats()) if config.public else None
        warm = None
        if models is None and "local" in ready and ready["local"].name.startswith("ollama"):
            warm = asyncio.create_task(load_local_model(config))
        yield
        for task in (cleaner, warm, *finding):
            if task:
                task.cancel()
        closing.set()
        for live in list(running.values()):
            await live.stop()
        telemetry.close()
        store.close()

    origin = config.web_origin.rstrip("/")
    origins = [origin, origin.replace("localhost", "127.0.0.1")]
    hosts = [address.split("://")[-1] for address in origins]
    login = None
    if config.public and config.google_client_id and config.google_client_secret:
        login = Google(config.google_client_id, config.google_client_secret, origin, google)
    guest_days = config.guest_days if login else config.keep_days

    questions_a_day = Limit(config.address_day, 86400)
    requests_a_minute = Limit(300, 60)  # a page needs up to four
    slow_a_minute = Limit(10, 60)  # requests that call Google or read all data

    async def only_our_site(request: Request) -> None:
        """The web app forwards the requests of the browser, so a different site must not use it."""
        # A browser sends the origin with each change, and not with each read.
        default = origins[0] if request.method in ("GET", "HEAD") else None
        if request.headers.get("origin", default) not in origins:
            raise HTTPException(403, "This site cannot use the gateway.")
        if request.headers.get("x-forwarded-host", hosts[0]) not in hosts:
            raise HTTPException(403, "This address is not permitted. Set CROSSTOWN_WEB_ORIGIN.")
        if config.public and not requests_a_minute.take(address_of(request)):
            raise HTTPException(429, "There are too many requests. Wait one minute, then try again.")

    async def not_often(request: Request) -> None:
        if config.public and not slow_a_minute.take(address_of(request)):
            raise HTTPException(429, "You did this many times. Wait one minute, then try again.")

    app = FastAPI(
        title="Crosstown gateway",
        lifespan=lifespan,
        dependencies=[Depends(only_our_site)],
        openapi_url=None if config.public else "/openapi.json",
    )
    app.state.public = config.public
    app.state.store = store
    app.add_middleware(BodyLimit)
    app.add_middleware(PrivateReplies)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.exception_handler(StarletteHTTPException)
    async def refuse(request: Request, error: StarletteHTTPException) -> Response:
        # The path of the route, because the real path can have the ID of a chat or a false log line.
        if error.status_code in (403, 404, 413, 429) and (found := request.scope.get("route")):
            log.warning(
                "Refused %s %s with %s: %s", request.method, found.path, error.status_code, error.detail
            )
        return await http_exception_handler(request, error)

    @app.exception_handler(RequestValidationError)
    async def refuse_input(_request: Request, _error: RequestValidationError) -> Response:
        """Does not repeat the input. Text that is not Unicode would break the reply."""
        return JSONResponse({"detail": "The request is not correct."}, 422)

    @app.exception_handler(Exception)
    async def fail(_request: Request, _error: Exception) -> Response:
        """uvicorn closes the connection after an error. Without the header, the web app uses it for the next
        visitor, who then gets an error too."""
        text = "The gateway had an error. Try it again."
        return JSONResponse({"detail": text}, 500, {"connection": "close"})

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

        order = decision.order if config.fallback else decision.order[:1]
        no_local = "local" in ready and "local" not in decision.order
        too_long = " The chat is too long for the local model. Start a new chat." if no_local else ""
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
                "price_version": price.version if (price := prices[last.target]) else PRICE_VERSION,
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
                                if len(attempts) == 1
                                else f"The {attempts[-2].target} model did not complete the answer.",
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
                            if attempt.target != order[-1]:
                                telemetry.fallbacks.add(1, {"from": attempt.target})
                                root.add_event("fallback", {"crosstown.from": attempt.target})
                            yield data(
                                "notice",
                                {
                                    "target": attempt.target,
                                    "kind": attempt.outcome,
                                    "tokens": attempt.output_tokens,
                                    "text": f"The {attempt.target} model {attempt.error}."
                                    + (too_long if attempt.target == order[-1] else ""),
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

    def questions(visitor: str) -> tuple[int, int, int]:
        """In the last minute and day, and of all visitors in the day. The ledger has no running answers."""
        minute, day, total = store.usage(visitor)
        own = sum(live.visitor == visitor for live in running.values())
        return minute + own, day + own, total + len(running)

    def check_limits(visitor: str, body: ChatRequest, address: str) -> None:
        """The free limits of the providers are for all visitors together."""
        if len(body.message.text) > config.max_question:
            raise HTTPException(
                413, f"The question is too long. The limit is {config.max_question:,} characters."
            )
        before = takewhile(lambda message: message["id"] != body.message.id, store.messages(body.id))
        size = prompt_size(history(list(before))) + estimate_tokens(body.message.text)
        if size > config.max_prompt_tokens:
            raise HTTPException(413, "This chat is too long. Start a new chat.")
        minute, day, total = questions(visitor)
        if minute >= config.visitor_minute:
            raise HTTPException(429, "You asked many questions. Wait one minute, then try again.")
        if day >= config.visitor_day:
            raise HTTPException(
                429, "You reached the limit for one day. Wait until tomorrow, then try again."
            )
        if total >= config.total_day:
            raise HTTPException(
                429, "All visitors together reached the limit for one day. Wait until tomorrow."
            )
        if not questions_a_day.take(address):
            raise HTTPException(429, "Your network reached the limit for one day. Wait until tomorrow.")

    def keep_cookie(response: Response, token: str) -> None:
        age = config.keep_days * 86400
        response.set_cookie(COOKIE, token, max_age=age, httponly=True, secure=True, samesite="lax")

    async def stop_answers(visitor: str) -> None:
        while live := next((live for live in running.values() if live.visitor == visitor), None):
            await live.stop()

    @app.post("/chat")
    async def chat(body: ChatRequest, request: Request, visitor: Visitor) -> StreamingResponse:
        if not body.message.text:
            raise HTTPException(422, "The question is empty.")
        if body.mode != "auto" and body.mode not in ready:
            raise HTTPException(422, f"The {body.mode} model is not set up.")
        token = request.cookies.get(COOKIE)
        if config.public and not (token and store.knows(visitor)):
            token = new_token()
            visitor = visitor_of(token)
        if store.owner(body.id) not in (None, visitor):
            raise HTTPException(404, "This chat does not exist.")
        while live := running.get(body.id):
            await live.stop()
        old = next((m for m in store.messages(body.id) if m["id"] == body.message.id), None)
        if old and old["role"] != "user":
            raise HTTPException(422, "This message is an answer, not a question.")
        same = bool(old) and old["parts"][0]["text"] == body.message.text
        if config.public:
            # No `await` from here to `running`, so parallel questions all count.
            check_limits(visitor, body, address_of(request))
        for task in finding:
            task.cancel()
        store.save_question(visitor, body.id, body.message.id, body.message.text)
        saved = store.messages(body.id)
        messages = history(saved)
        decision = route(
            messages[-1]["content"],
            mode=body.mode,
            prompt_tokens=prompt_size(messages),
            local_limit=local_limit,
            threshold=config.threshold,
            before=selected_before(saved),
            available=ready,
        )
        place = place_question(body.id, body.message.text, first=len(saved) == 1 and not same)
        live = running[body.id] = Live(answer(body, decision, messages, place), visitor)

        def done(_: asyncio.Task[None]) -> None:
            running.pop(body.id)
            if place.district is None and not running and not closing.is_set():
                task = asyncio.create_task(find_district(body.id, messages[0]["content"]))
                finding.add(task)
                task.add_done_callback(finding.discard)

        live.task.add_done_callback(done)
        response = event_stream(live)
        if config.public and token:
            keep_cookie(response, token)
            end = min(time.time() + config.keep_days * 86400, int(token.split(".")[0]) + LOGIN_DAYS * 86400)
            store.extend_login(visitor_of(token), end)
        return response

    @app.get("/chat/{chat_id}/stream")
    async def resume_chat(chat_id: ChatId, visitor: Visitor) -> Response:
        """The running answer from its start. 204 if no answer runs."""
        live = running.get(chat_id)
        return event_stream(live) if live and live.visitor == visitor else Response(status_code=204)

    @app.post("/chat/{chat_id}/stop", status_code=204)
    async def stop_chat(chat_id: ChatId, visitor: Visitor) -> None:
        if (live := running.get(chat_id)) and live.visitor == visitor:
            await live.stop()

    @app.get("/chats")
    async def get_chats(
        visitor: Visitor,
        q: Annotated[str, Query(max_length=200)] = "",
        district: Annotated[str, Query(max_length=20)] = "",
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    ) -> dict[str, Any]:
        found = store.chats(visitor, q, limit + 1, district)
        return {"chats": found[:limit], "more": len(found) > limit}

    @app.delete("/chats/{chat_id}", status_code=204)
    async def delete_chat(chat_id: ChatId, visitor: Visitor) -> None:
        if store.owner(chat_id) != visitor:
            return
        if live := running.get(chat_id):
            await live.stop()
        store.delete_chats([chat_id])

    @app.delete("/chats", status_code=204)
    async def delete_all_chats(visitor: Visitor) -> None:
        await stop_answers(visitor)
        store.delete_chats(store.chat_ids(visitor))

    @app.get("/chats/latest")
    async def latest_chat(visitor: Visitor) -> dict[str, str | None]:
        return {"id": store.latest_chat(visitor)}

    @app.get("/chats/{chat_id}")
    async def get_chat(chat_id: ChatId, visitor: Visitor) -> list[dict[str, Any]]:
        return store.messages(chat_id) if store.owner(chat_id) == visitor else []

    @app.get("/requests")
    async def get_requests(
        visitor: Visitor, limit: Annotated[int, Query(ge=1, le=200)] = 50
    ) -> dict[str, Any]:
        return {"month": store.month(visitor), "requests": store.requests(visitor, limit)}

    @app.get("/costs")
    async def get_costs(visitor: Visitor) -> dict[str, Any]:
        price, name = prices[largest], ready[largest].name
        return {
            "target": largest,
            "model": name,
            "price": price,
            "days": store.costs(visitor, largest, price),
        }

    @app.get("/evals")
    def get_evals() -> dict[str, Any] | None:
        return json.loads(results.read_text()) if results.exists() else None

    @app.get("/status")
    async def status(visitor: Visitor) -> dict[str, Any]:
        return {
            "dev": config.dev,
            "public": {
                "max_question": config.max_question,
                "keep_days": config.keep_days,
                "guest_days": guest_days,
                "login": login is not None,
                "signed_in": store.email(visitor) is not None,
            }
            if config.public
            else None,
            "traces": telemetry.exporting,
            "connected": all(switch.connected for switch in switches.values()),
            "models": {target: model.name for target, model in ready.items()},
            "available": {target: b.breaker.blocked() is None for target, b in backends.items()},
            "retry_s": {target: round(b.breaker.wait(), 1) for target, b in backends.items()},
        }

    @app.get("/profile")
    async def get_profile(visitor: Visitor) -> dict[str, Any]:
        return {
            "email": store.email(visitor),
            "questions": questions(visitor)[1],
            "limit": config.visitor_day if config.public else None,
            "chats": len(store.chat_ids(visitor)),
        }

    @app.get("/export", dependencies=[Depends(not_often)])
    async def export(visitor: Visitor, response: Response) -> dict[str, Any]:
        """All data of this visitor, as a file."""
        response.headers["content-disposition"] = 'attachment; filename="crosstown.json"'
        ids = store.chat_ids(visitor)
        return {
            "email": store.email(visitor),
            "chats": [{"id": chat_id, "messages": store.messages(chat_id)} for chat_id in ids],
            "requests": store.requests(visitor, -1),
        }

    @app.post("/logout", status_code=204)
    async def log_out(request: Request, response: Response) -> None:
        store.log_out(get_token(request))
        response.delete_cookie(COOKIE, httponly=True, secure=True, samesite="lax")

    @app.delete("/account", status_code=204)
    async def delete_account(visitor: Visitor, response: Response) -> None:
        if store.email(visitor) is None:
            raise HTTPException(404, "There is no login.")
        await stop_answers(visitor)
        store.delete_account(visitor)
        response.delete_cookie(COOKIE, httponly=True, secure=True, samesite="lax")

    if login:

        @app.get("/login")
        async def start_login() -> RedirectResponse:
            address, cookie = login.start()
            response = RedirectResponse(address, 303)
            response.set_cookie(
                LOGIN_COOKIE, cookie, max_age=MAX_AGE, httponly=True, secure=True, samesite="lax"
            )
            return response

        @app.get("/login/callback", dependencies=[Depends(not_often)])
        async def finish_login(
            request: Request, state: str = "", code: str = "", error: str = ""
        ) -> RedirectResponse:
            """Google sends the browser here. The chats from before the login move to the account."""
            response = RedirectResponse(f"{origin}/profile", 303)
            response.delete_cookie(LOGIN_COOKIE, httponly=True, secure=True, samesite="lax")
            if error == "access_denied":  # the person stopped at Google
                return response
            cookie = request.cookies.get(LOGIN_COOKIE, "")
            try:
                person = await login.finish(cookie, state, code)
            except LoginError as problem:
                log.warning("A login failed: %s", problem)
                why = "failed" if cookie else "no-cookie"  # a new try does not help if cookies are blocked
                response.headers["location"] = f"{origin}/profile?sign-in={why}"
                return response
            token = new_token()
            before = get_token(request)
            account = store.log_in(before, visitor_of(token), person.sub, person.email, config.keep_days)
            for live in running.values():
                if live.visitor == before:
                    live.visitor = account
            keep_cookie(response, token)
            return response

    if config.dev:

        @app.post("/dev/cloud")
        async def set_cloud(body: CloudSwitch) -> dict[str, bool]:
            for target, switch in switches.items():
                switch.connected = body.connected
                if body.connected:
                    backends[target].breaker.success()
            return {"connected": body.connected}

    return app


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    config = settings.load()
    # Only the web app on the same computer can reach this API.
    # A stop waits 5 s for the answers that run. Then it ends them and saves their text.
    # The addresses have the text of a search and the code of a login, so a public site does not log them.
    uvicorn.run(
        create_app(config),
        host="127.0.0.1",
        port=int(os.environ.get("PORT", "8000")),
        timeout_graceful_shutdown=5,
        # The web app uses a connection again at any time. If the gateway closes it first, that request fails.
        timeout_keep_alive=86400,
        access_log=not config.public,
    )


if __name__ == "__main__":
    main()
