"""Select the local model or the API model for one query. Pure: no I/O and no state."""

import re
from dataclasses import dataclass
from typing import Literal

Target = Literal["local", "api"]
Mode = Literal["auto", "local", "api"]

# From `make eval-tune` on the 150 tuning queries. All values from 0.05 to 0.3 give the same result.
THRESHOLD = 0.25

CODE = re.compile(
    r"```|\b(?:python|javascript|typescript|java|rust|golang|sql|bash|regex|css|html|def|class|function|"
    r"algorithm|compile|refactor|debug|stack trace|traceback|exception|unit test|big-?o|index(?:es)?|query|"
    r"async|recursion|recursive|api|docker|kubernetes)\b|\w+\([^)]*\)|[{};]\s*$",
    re.IGNORECASE | re.MULTILINE,
)
MATH = re.compile(
    r"\d\s*[-+*/^×÷=]\s*\d|\b(?:solve|equation|integral|integrate|derivative|prove|proof|probability|"
    r"percent(?:age)?|average|remainder|factorial|prime|matrix|theorem|sum of|how many|how much|"
    r"square root|logarithm|modulo|ratio|per hour)\b|%",
    re.IGNORECASE,
)
# A small local model often gives the wrong keys or values, although the task looks easy.
DATA = re.compile(r"\b(?:extract|json|csv|xml|yaml)\b", re.IGNORECASE)
# The local model is much weaker at these two. It is also weaker at explanations and comparisons, but their
# long cloud answers cost so much that the saving would miss its target: see the README.
WRITING = re.compile(r"\b(?:write|draft|compose)\b", re.IGNORECASE)
ADVICE = re.compile(
    r"\b(?:suggest|propose|recommend|advice|advise|plan|how (?:do|can|should) (?:i|we|you|an?))\b",
    re.IGNORECASE,
)
SIGNS = {
    "code": CODE,
    "mathematics": MATH,
    "structured data": DATA,
    "writing": WRITING,
    "advice": ADVICE,
}
LIST_ITEM = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+", re.MULTILINE)
CLAUSE = re.compile(r"[.;?!]\s+|\b(?:and then|then|also|finally)\b", re.IGNORECASE)
# shortcut: words only. It misses a follow-up that has none of them: "Try the cloud" corrects that.
FOLLOW_UP = re.compile(
    r"\b(?:it|its|this|that|these|those|them|they|same|again|instead|above|previous|more)\b|"
    r"^\W*(?:and|but|or|so|now|then|also|why|what about|what if|continue|go on|explain|add|use|change|fix|"
    r"remove|rename|rewrite|shorten|yes|no)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Route:
    target: Target
    score: float
    reason: str


def estimate_tokens(text: str) -> int:
    """About 3 characters for each token. This is a high estimate, so a long prompt is not cut."""
    return len(text) // 3 + 1


def score_query(query: str) -> tuple[float, list[str]]:
    points = 0.0
    reasons = []
    for name, pattern in SIGNS.items():
        hits = len({m.group().strip().lower() for m in pattern.finditer(query)})
        if hits:
            points += min(0.6, 0.3 + 0.1 * (hits - 1))
            reasons.append(name)
    steps = len(LIST_ITEM.findall(query)) + len(CLAUSE.findall(query))
    if steps >= 3:
        points += min(0.3, 0.1 * (steps - 1))
        reasons.append("many instructions")
    words = len(query.split())
    if words >= 80:
        points += min(0.3, words / 1000 + 0.1)
        reasons.append("long input")
    return round(min(1.0, points), 2), reasons


def route(
    query: str,
    *,
    mode: Mode = "auto",
    prompt_tokens: int | None = None,
    local_limit: int = 3072,
    threshold: float = THRESHOLD,
    after_api: bool = False,
) -> Route:
    """`prompt_tokens` includes the chat history. Without it, only the query is measured.

    `after_api`: the last answer in the chat used the API model, or tried to.
    """
    score, reasons = score_query(query)
    too_long = (estimate_tokens(query) if prompt_tokens is None else prompt_tokens) > local_limit
    if mode == "local":
        note = " The chat is too long for it, so it can lose the start." if too_long else ""
        return Route("local", score, "You selected the local model." + note)
    if mode == "api":
        return Route("api", score, "You selected the cloud model.")
    if too_long:
        return Route("api", score, "The chat is too long for the local model.")
    signs = ", ".join(reasons) or "no difficult parts"
    if score >= threshold:
        return Route("api", score, f"Hard question: {signs}.")
    if after_api and FOLLOW_UP.search(query):
        return Route("api", score, "Follow-up to an answer from the cloud model.")
    return Route("local", score, f"Easy question: {signs}.")
