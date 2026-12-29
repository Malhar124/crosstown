"""Select the size of the model for one query. Pure: no I/O and no state."""

import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

Target = Literal["local", "small", "medium", "large"]
Mode = Literal["auto", "local", "small", "medium", "large"]
SIZES: tuple[Target, ...] = ("local", "small", "medium", "large")
# The next model if one fails or is not set up. The local model has no limit for each day.
REPLACEMENTS: dict[Target, tuple[Target, ...]] = {
    "small": ("local", "medium", "large"),
    "medium": ("large", "small", "local"),
    "large": ("medium", "small", "local"),
    "local": (),  # the user selects it to keep a question on this computer
}

# From `make eval-tune` on the 150 tuning queries. All values from 0.05 to 0.3 give the same result.
THRESHOLD = 0.25
# shortcut: not measured. The signs below were selected for the weak local model. A small cloud model is
# stronger, so one sign alone (0.3) stays with it. Set it from the evaluation when that has the small model.
SMALL_THRESHOLD = 0.35
# shortcut: not measured. Only questions with many difficult parts get the highest score, because the free
# limit of the large model is small. Set it from the evaluation when there are answers of the large model.
LARGE_THRESHOLD = 1.0

CODE = re.compile(
    r"```|\b(?:python|javascript|typescript|java|rust|golang|sql|bash|regex|css|html|def|class|function|"
    r"algorithm|compile|refactor|debug|stack trace|traceback|exception|unit test|big-?o|index(?:es)?|query|"
    r"async|recursion|recursive|api|docker|kubernetes)\b|\b\w+\([^)]*\)|[{};]\s*$",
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
LIST_ITEM = re.compile(r"^[ \t]*(?:[-*]|\d+[.)])\s+", re.MULTILINE)
CLAUSE = re.compile(r"[.;?!]\s+|\b(?:and then|then|also|finally)\b", re.IGNORECASE)
# shortcut: words only. It misses a follow-up that has none of them: "Try Medium" corrects that.
FOLLOW_UP = re.compile(
    r"^\W*(?:(?:and|but|or|so|now|then|also|what about|what if|continue|go on|add|use|change|fix|"
    r"remove|rename|rewrite|shorten|yes|no|explain (?:step|line|part|point))\b|why(?: not)?\W*$)",
    re.IGNORECASE,
)
# In a long question, these words usually refer to a part of the same question.
REFERENCE = re.compile(
    r"\b(?:it|its|this|that|these|those|them|they|same|again|instead|above|previous|more)\b", re.IGNORECASE
)
REFERENCE_WORDS = 10


@dataclass(frozen=True)
class Route:
    order: tuple[Target, ...]  # the selected model, then its replacements
    score: float
    reason: str

    @property
    def target(self) -> Target:
        return self.order[0]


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


def is_follow_up(query: str) -> bool:
    short = len(query.split()) <= REFERENCE_WORDS
    return bool(FOLLOW_UP.search(query) or (short and REFERENCE.search(query)))


def model_order(size: Target, available: Collection[Target]) -> tuple[Target, ...]:
    """The models to try, in this order. The local model never gives a question to a provider."""
    return tuple(target for target in (size, *REPLACEMENTS[size]) if target in available)


def route(
    query: str,
    *,
    mode: Mode = "auto",
    prompt_tokens: int | None = None,
    local_limit: int = 3072,
    threshold: float = THRESHOLD,
    before: Target | None = None,
    available: Collection[Target] = SIZES,
) -> Route:
    """`prompt_tokens` includes the chat history. Without it, only the query is measured.

    `before`: the model that was selected for the last answer in the chat.
    `available`: the models that are set up.
    """
    score, reasons = score_query(query)
    too_long = (estimate_tokens(query) if prompt_tokens is None else prompt_tokens) > local_limit
    if mode == "local":
        note = " The chat is too long for it, so it can lose the start." if too_long else ""
        return Route(("local",), score, "You selected the local model." + note)
    size: Target
    if mode != "auto":
        size, reason = mode, f"You selected the {mode} model."
    else:
        hard = max(threshold, SMALL_THRESHOLD) if "small" in available else threshold
        size = "large" if score >= LARGE_THRESHOLD else "medium" if score >= hard else "small"
        reason = (
            f"{'Easy' if size == 'small' else 'Hard'} question: {', '.join(reasons) or 'no difficult parts'}."
        )
        if before and SIZES.index(before) > SIZES.index(size) and is_follow_up(query):
            size, reason = before, f"Follow-up to an answer from the {before} model."
    order = model_order(size, available)
    if score >= threshold and order[:1] == ("small",):  # too hard for the local model
        order = ("small", *model_order("medium", set(available) - {"small"}))
    if too_long and len(order) > 1 and "local" in order:
        if order[0] == "local":
            reason = "The chat is too long for the local model."
        order = model_order(size, set(available) - {"local"})
    return Route(order, score, reason)
