"""Select a city district and a building from the subject of a question. Pure, except `ask_model`."""

import json
import re
from dataclasses import dataclass

import httpx

from .config import Config

# Regular expressions that select each building. The last building of a district is its default.
# The web app draws these names: web/lib/skyline.ts. A test compares the two lists.
WORDS: dict[str, dict[str, str]] = {
    "beach": {
        "lighthouse": "sea|ocean|island|islands|coast|sunset|snorkeling|scuba|lighthouse",
        "shop": "pack|packing|luggage|suitcase|souvenir|souvenirs|sunscreen",
        "hotel": "beach|beaches|travel|traveling|trip|trips|vacation|holiday|holidays|weekend|hotel|hotels|"
        "flight|flights|airport|tourist|tourists|itinerary|sightseeing|visa|goa|kerala|bali|tour",
    },
    "tech": {
        "server": "server|servers|database|databases|sql|system design|rate limiter|network|deploy|docker|"
        "kubernetes|cloud|backend|api|apis|http|tcp|udp|cache|linux|distributed system|circuit breaker",
        "lab": "bug|bugs|debug|debugging|error|errors|exception|traceback|unit test|unit tests|ai|llm|"
        "machine learning|neural network|neural networks",
        "factory": "python|javascript|typescript|java|rust|golang|code|coding|program|programming|function|"
        "script|algorithm|algorithms|regex|css|html|react|software|website|app|git|recursion|binary|json|csv|"
        "compiler|technical debt|computer|computers",
    },
    "campus": {
        "observatory": "planet|planets|star|stars|galaxy|moon|physics|gravity|quantum|probability|prove|"
        "prime|primes|proof|theorem|science|experiment",
        "library": "history|war|wars|world war|essay|novel|poem|poet|literature|philosophy|author|century|"
        "revolution|empire|king|queen|capital of|grammar|language|languages",
        "school": "solve|equation|equations|integral|derivative|mathematics|math|maths|algebra|geometry|"
        "exam|exams|homework|student|students|teacher|school|university|chemistry|biology|average|percent|"
        "remainder|factorial|sum of|multiply|divided by|divisible|triangle|rectangle|water cycle|"
        r"\d+\s*[+*/^×÷=]\s*\d+",
    },
    "finance": {
        "exchange": "invest|investing|investment|investments|stock|stocks|shares|mutual fund|mutual funds|"
        "index fund|index funds|crypto|bitcoin|trading",
        "clock": "budget|salary|save money|savings|retirement|pension|monthly expenses",
        "bank": "bank|banks|loan|loans|mortgage|interest rate|compound interest|tax|taxes|insurance|money|"
        "inflation|debt|credit card|finance|renting",
    },
    "food": {
        "bakery": "bakery|bake|baking|bread|cake|cakes|cookies|breakfast|coffee|tea|desserts?|pastry|dough",
        "restaurant": "dinner|dinners|recipe|recipes|cook|cooking|curry|pasta|pizza|biryani|paneer|soup|"
        "sauce|chicken|restaurant|restaurants",
        "stalls": "food|foods|lunch|lunches|meal|meals|snack|snacks|eat|vegetable|vegetables|fruit|fruits|"
        "groceries|vegetarian|kitchen",
    },
    "town": {
        "hall": "letter|email|emails|speech|toast|interview|meeting|meetings|resume|manager|colleague|"
        "wedding|government|election",
        "house": "home|house|apartment|garden|furniture|laundry|pet|pets|cat|cats|dog|dogs",
    },
}
PATTERNS = {
    (district, building): re.compile(rf"\b(?:{words})\b", re.IGNORECASE)
    for district, buildings in WORDS.items()
    for building, words in buildings.items()
}


@dataclass(frozen=True)
class Place:
    """`district` is None if no word agrees. `words` are the reason for the selection."""

    district: str | None
    building: str
    words: tuple[str, ...] = ()


def default_building(district: str | None) -> str:
    return list(WORDS[district or "town"])[-1]


def find_place(text: str) -> Place:
    """The district with the most different words. If two are equal, the longer words win."""
    # shortcut: only the start, so that a long pasted text stays fast. The subject is usually there.
    text = text[:2000]
    found: dict[str, dict[str, list[str]]] = {}
    for (district, building), pattern in PATTERNS.items():
        if words := list(dict.fromkeys(m.group().lower() for m in pattern.finditer(text))):
            found.setdefault(district, {})[building] = words

    def strength(words: list[str]) -> tuple[int, int]:
        return len(words), sum(map(len, words))

    if not found:
        return Place(None, default_building(None))
    district = max(found, key=lambda d: strength([w for words in found[d].values() for w in words]))
    buildings = found[district]
    building = max(buildings, key=lambda b: strength(buildings[b]))
    return Place(district, building, tuple(w for words in buildings.values() for w in words))


def place_in_chat(text: str, district: str | None) -> Place:
    """A chat stays in its district. A question without a subject gets the usual building of that district."""
    place = find_place(text)
    district = district or place.district
    return Place(district, place.building if place.words else default_building(district), place.words)


ASK = """Select the subject of the question.
beach: travel and holidays. tech: computers and software. campus: school, science, history, and language.
food: food and cooking. finance: money and business. town: all other subjects.

Question: """


async def ask_model(question: str, config: Config) -> str | None:
    """Ask the local model, so that the question stays on this computer. None if there is no good reply."""
    body = {
        "model": config.local_model.split("/", 1)[-1],
        "messages": [{"role": "user", "content": ASK + question[:500]}],
        "stream": False,
        "think": False,
        "keep_alive": "30m",
        # The same context size as for the answers: a different one makes Ollama load the model again.
        "options": {"num_ctx": config.local_context, "num_predict": 30, "temperature": 0},
        "format": {
            "type": "object",
            "properties": {"district": {"type": "string", "enum": list(WORDS)}},
            "required": ["district"],
        },
    }
    try:
        async with httpx.AsyncClient(timeout=config.local_limit_s) as client:
            response = await client.post(f"{config.ollama_url}/api/chat", json=body)
            district = json.loads(response.raise_for_status().json()["message"]["content"])["district"]
            return district if district in WORDS else None
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None
