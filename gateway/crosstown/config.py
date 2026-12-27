import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from .router import THRESHOLD

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Config:
    db: str = str(ROOT / "crosstown.db")
    local_model: str = "ollama_chat/llama3.2:3b"
    api_model: str = "groq/openai/gpt-oss-120b"
    ollama_url: str = "http://127.0.0.1:11434"
    web_origin: str = "http://localhost:3000"
    local_context: int = 4096
    local_output: int = 1024
    api_output: int = 4096
    local_limit_s: float = 60
    api_limit_s: float = 5
    threshold: float = THRESHOLD
    dev: bool = False
    fallback: bool = True


def load() -> Config:
    """Each field can be set in `.env` or the environment as CROSSTOWN_<FIELD>."""
    load_dotenv(ROOT / ".env")
    for name in ("GROQ_API_KEY", "GEMINI_API_KEY"):
        if not os.environ.get(name):
            os.environ.pop(name, None)  # `.env.example` has empty keys: treat them as missing
    values = {}
    for name, kind in Config.__annotations__.items():
        raw = os.environ.get(f"CROSSTOWN_{name.upper()}")
        if raw:
            values[name] = raw.lower() in ("1", "true") if kind is bool else kind(raw)
    return Config(**values)
