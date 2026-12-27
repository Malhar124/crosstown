"""Check one answer against its expected result. Gives 0 or 100."""

import json
import math
import re
import subprocess
import sys
from typing import Any

# Model code is untrusted: no network, no file writes, no child processes, and 10 s at most.
SANDBOX = "(version 1)(allow default)(deny network*)(deny file-write*)(deny process-fork)"
NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def last_line_answer(text: str) -> str:
    found = re.findall(r"answer\s*:\s*(.+)", text, re.IGNORECASE)
    lines = text.strip().splitlines()
    return found[-1] if found else (lines[-1] if lines else "")


def is_number(text: str, value: float) -> bool:
    found = NUMBER.findall(last_line_answer(text).replace("\\", ""))
    return bool(found) and math.isclose(float(found[-1].replace(",", "")), value, rel_tol=1e-4, abs_tol=1e-4)


def has_text(text: str, options: list[str]) -> bool:
    answer = last_line_answer(text)
    return any(re.search(rf"(?<!\w){re.escape(o)}(?!\w)", answer, re.IGNORECASE) for o in options)


def fold(value: Any) -> Any:
    """Ignore upper and lower case in the text values: "Desk Lamp" is the same product as "desk lamp"."""
    if isinstance(value, str):
        return value.casefold()
    if isinstance(value, list):
        return [fold(item) for item in value]
    if isinstance(value, dict):
        return {key: fold(item) for key, item in value.items()}
    return value


def is_json(text: str, value: Any) -> bool:
    start, end = text.find("{"), text.rfind("}")
    try:
        return fold(json.loads(text[start : end + 1])) == fold(value)
    except ValueError:
        return False


def passes_tests(text: str, tests: str) -> bool:
    if sys.platform != "darwin":
        raise RuntimeError("Model code runs only in the macOS sandbox.")
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text, re.DOTALL)
    program = f"{blocks[0] if blocks else text}\n\n{tests}\nprint('all tests passed')"
    try:
        result = subprocess.run(
            ["/usr/bin/sandbox-exec", "-p", SANDBOX, sys.executable, "-I", "-c", program],
            capture_output=True,
            text=True,
            timeout=10,
            env={},
            cwd="/",
        )
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0 and result.stdout.endswith("all tests passed\n")


def score(check: dict[str, Any], text: str) -> float:
    match check["type"]:
        case "number":
            ok = is_number(text, check["value"])
        case "text":
            ok = has_text(text, check["any"])
        case "json":
            ok = is_json(text, check["value"])
        case "python":
            ok = passes_tests(text, check["tests"])
        case other:
            raise ValueError(f"No automatic check for {other}")
    return 100.0 if ok else 0.0
