import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

from .router import THRESHOLD

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Config:
    db: str = str(ROOT / "crosstown.db")
    # Each size has a different provider, so that one free limit does not stop the others.
    # A model without a key is not used, and "none" removes a model.
    small_model: str = "gemini/gemini-3.5-flash-lite"
    medium_model: str = "groq/openai/gpt-oss-120b"
    large_model: str = "openrouter/z-ai/glm-5.3:free"
    local_model: str = "ollama_chat/llama3.2:3b"
    ollama_url: str = "http://127.0.0.1:11434"
    web_origin: str = "http://localhost:3000"
    # Public mode: each visitor has their own chats, and the limits below apply.
    # A visitor is a cookie, so a person can delete it and start again. `address_day` stops them. It is higher
    # than `visitor_day`, because the people in one office or home can share an address.
    public: bool = False
    visitor_minute: int = 6
    visitor_day: int = 40
    address_day: int = 100
    total_day: int = 400
    max_question: int = 8000  # characters
    max_prompt_tokens: int = 6000  # a longer chat uses the free limits too quickly
    keep_days: int = 30  # after the last question
    # Login with Google, for public mode. It stays hidden until both values are set. Without a login on the
    # site, `guest_days` has no effect: nobody could save a chat.
    google_client_id: str = ""
    google_client_secret: str = field(default="", repr=False)
    guest_days: int = 1  # for chats without a login
    local_context: int = 4096
    local_output: int = 1024
    cloud_output: int = 4096
    local_limit_s: float = 60
    cloud_limit_s: float = 10  # Gemini sometimes needs more than 5 s for its first word
    large_limit_s: float = 20
    threshold: float = THRESHOLD
    dev: bool = False
    fallback: bool = True


def yes_or_no(name: str, raw: str) -> bool:
    """A wrong word must not become "no": without public mode, all visitors share all chats."""
    word = raw.strip().lower()
    if word not in ("1", "true", "yes", "on", "0", "false", "no", "off"):
        raise SystemExit(f"{name} must be true or false.")
    return word in ("1", "true", "yes", "on")


def check(config: Config) -> None:
    """Stops the start if the settings are not safe together."""
    site = urlsplit(config.web_origin)
    local = site.hostname in ("localhost", "127.0.0.1")
    if site.scheme not in ("http", "https") or not site.hostname:
        raise SystemExit("CROSSTOWN_WEB_ORIGIN must be an address, for example https://example.com")
    if not local and not (config.public and site.scheme == "https"):
        raise SystemExit(
            "CROSSTOWN_WEB_ORIGIN is a public address. It needs https and CROSSTOWN_PUBLIC=true."
        )
    if config.public and config.dev:
        raise SystemExit("Public mode does not permit CROSSTOWN_DEV: a visitor could disconnect the cloud.")


def load() -> Config:
    """Each field can be set in `.env` or the environment as CROSSTOWN_<FIELD>."""
    load_dotenv(ROOT / ".env")
    for name in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY"):
        if not os.environ.get(name):
            os.environ.pop(name, None)  # `.env.example` has empty keys: treat them as missing
    values = {}
    for name, kind in Config.__annotations__.items():
        variable = f"CROSSTOWN_{name.upper()}"
        raw = os.environ.get(variable)
        if raw:
            try:
                values[name] = yes_or_no(variable, raw) if kind is bool else kind(raw)
            except ValueError:
                raise SystemExit(f"{variable} must be a number.") from None
    return Config(**values)
