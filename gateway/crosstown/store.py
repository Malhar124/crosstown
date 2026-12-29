"""SQLite storage for chats, requests, and prices. The calls are short, so they run on the event loop."""

import json
import sqlite3
import time
import uuid
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .district import Place, default_building, place_in_chat
from .recovery import Attempt
from .router import Target

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  id TEXT NOT NULL, chat_id TEXT NOT NULL, role TEXT NOT NULL,
  parts TEXT NOT NULL, created_at REAL NOT NULL,
  UNIQUE (chat_id, id)
);
CREATE TABLE IF NOT EXISTS prices (
  model TEXT NOT NULL, version TEXT NOT NULL,
  input_usd REAL NOT NULL, output_usd REAL NOT NULL,
  PRIMARY KEY (model, version)
);
CREATE TABLE IF NOT EXISTS requests (
  id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, message_id TEXT NOT NULL, created_at REAL NOT NULL,
  query TEXT NOT NULL, mode TEXT NOT NULL, score REAL NOT NULL, reason TEXT NOT NULL,
  selected TEXT NOT NULL, answered TEXT, outcome TEXT NOT NULL,
  first_token_ms INTEGER, total_ms INTEGER NOT NULL,
  input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
  cost_usd REAL NOT NULL, price_version TEXT NOT NULL, trace_id TEXT NOT NULL,
  attempts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS places (
  request_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL,
  district TEXT, building TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS owners (chat_id TEXT PRIMARY KEY, visitor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS accounts (
  id TEXT PRIMARY KEY, google_id TEXT NOT NULL UNIQUE, email TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS logins (
  token_hash TEXT PRIMARY KEY, account TEXT NOT NULL, expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS owners_visitor ON owners (visitor);
CREATE INDEX IF NOT EXISTS places_chat ON places (chat_id);
CREATE INDEX IF NOT EXISTS requests_created ON requests (created_at);
"""

# The visitor of the chats on your own computer. In public mode, no visitor has this name.
LOCAL = ""

# List prices in USD for one token. Add a new version when a price changes: old requests keep theirs.
PRICE_VERSION = "2026-12-28"
PRICES = {
    "gemini/gemini-3.5-flash-lite": (0.30e-6, 2.50e-6),
    "groq/openai/gpt-oss-120b": (0.33e-6, 0.71e-6),
    "openrouter/z-ai/glm-5.3:free": (0.45e-6, 2.00e-6),  # the price of the version that is not free
    "fake-small": (0.10e-6, 0.40e-6),
    "fake-medium": (0.33e-6, 0.71e-6),
    "fake-large": (0.45e-6, 2.00e-6),
}


@dataclass(frozen=True)
class Price:
    version: str
    input_usd: float
    output_usd: float

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return round(input_tokens * self.input_usd + output_tokens * self.output_usd, 10)


class Store:
    def __init__(self, path: str):
        Path(path).touch()
        Path(path).chmod(0o600)  # SQLite gives its other two files the same permissions
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA secure_delete = ON")  # a deleted chat must not stay in the file
        self.db.create_function("casefold", 1, str.casefold, deterministic=True)
        self.db.executescript(SCHEMA)
        with self.db:
            self.db.executemany(
                "INSERT OR IGNORE INTO prices VALUES (?, ?, ?, ?)",
                [(model, PRICE_VERSION, *usd) for model, usd in PRICES.items()],
            )
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version < 1:
                self._rename_api_to_medium()
            if version < 2:
                self.db.execute(
                    """INSERT OR IGNORE INTO owners SELECT chat_id, ? FROM messages
                    UNION SELECT chat_id, ? FROM requests""",
                    (LOCAL, LOCAL),
                )
                self.db.execute("PRAGMA user_version = 2")

    def _rename_api_to_medium(self) -> None:
        """The first version had one cloud model with the name "api". It is the medium model now."""
        self.db.execute(
            """UPDATE requests SET mode = replace(mode, 'api', 'medium'),
              selected = replace(selected, 'api', 'medium'), answered = replace(answered, 'api', 'medium')"""
        )
        for row in self.db.execute("SELECT id, attempts FROM requests").fetchall():
            attempts = json.loads(row["attempts"])
            for attempt in attempts:
                attempt["target"] = "medium" if attempt["target"] == "api" else attempt["target"]
            self.db.execute(
                "UPDATE requests SET attempts = ? WHERE id = ?", (json.dumps(attempts), row["id"])
            )
        for row in self.db.execute("SELECT seq, parts FROM messages WHERE role = 'assistant'").fetchall():
            parts = json.loads(row["parts"])
            for part in parts:
                if part["type"] in ("data-route", "data-notice") and part["data"]["target"] == "api":
                    part["data"]["target"] = "medium"
            self.db.execute("UPDATE messages SET parts = ? WHERE seq = ?", (json.dumps(parts), row["seq"]))

    def close(self) -> None:
        self.db.close()

    def price(self, model: str) -> Price | None:
        row = self.db.execute(
            "SELECT version, input_usd, output_usd FROM prices WHERE model = ? ORDER BY version DESC LIMIT 1",
            (model,),
        ).fetchone()
        return Price(**row) if row else None

    def owner(self, chat_id: str) -> str | None:
        """The visitor of a chat, also of a deleted one. None if the chat is new."""
        row = self.db.execute("SELECT visitor FROM owners WHERE chat_id = ?", (chat_id,)).fetchone()
        return row["visitor"] if row else None

    def knows(self, visitor: str) -> bool:
        """This site made the cookie: it has an account or asked a question before."""
        row = self.db.execute(
            "SELECT 1 FROM owners WHERE visitor = :visitor UNION SELECT 1 FROM accounts WHERE id = :visitor",
            {"visitor": visitor},
        ).fetchone()
        return row is not None

    def usage(self, visitor: str) -> tuple[int, int, int]:
        """Complete requests: of this visitor in the last minute and day, and of all visitors in the day."""
        row = self.db.execute(
            """SELECT count(*) FILTER (WHERE visitor = :visitor AND created_at > unixepoch() - 60),
              count(*) FILTER (WHERE visitor = :visitor), count(*)
            FROM requests JOIN owners USING (chat_id) WHERE created_at > unixepoch() - 86400""",
            {"visitor": visitor},
        ).fetchone()
        return tuple(row)

    def account(self, token_hash: str) -> str | None:
        """The account of a login. It is the visitor of all its chats."""
        row = self.db.execute(
            "SELECT account FROM logins WHERE token_hash = ? AND expires_at > ?", (token_hash, time.time())
        ).fetchone()
        return row["account"] if row else None

    def email(self, visitor: str) -> str | None:
        """None for a visitor without a login."""
        row = self.db.execute("SELECT email FROM accounts WHERE id = ?", (visitor,)).fetchone()
        return row["email"] if row else None

    def log_in(self, before: str, after: str, google_id: str, email: str, days: int) -> str:
        """`before` and `after` are the hashes of the old and the new cookie. The chats from before the login
        move to the account. The chats of a different account do not: their visitor is not a cookie."""
        with self.db:
            rows = self.db.execute(
                """INSERT INTO accounts VALUES (?, ?, ?)
                ON CONFLICT (google_id) DO UPDATE SET email = excluded.email RETURNING id""",
                (f"account-{uuid.uuid4().hex}", google_id, email),
            )
            account = rows.fetchall()[0]["id"]
            self.db.execute("UPDATE owners SET visitor = ? WHERE visitor = ?", (account, before))
            self.db.execute("DELETE FROM logins WHERE token_hash = ?", (before,))
            self.db.execute(
                "INSERT INTO logins VALUES (?, ?, ?)", (after, account, time.time() + days * 86400)
            )
        return account

    def extend_login(self, token_hash: str, expires_at: float) -> None:
        with self.db:
            self.db.execute(
                "UPDATE logins SET expires_at = ? WHERE token_hash = ? AND expires_at > ?",
                (expires_at, token_hash, time.time()),
            )

    def log_out(self, token_hash: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM logins WHERE token_hash = ?", (token_hash,))

    def delete_account(self, account: str) -> None:
        """The ledger keeps the time and the cost, but nothing shows whose they are."""
        with self.db:
            self.db.execute("DELETE FROM logins WHERE account = ?", (account,))
            self.db.execute("DELETE FROM accounts WHERE id = ?", (account,))
        self.delete_chats(self.chat_ids(account))

    def delete_old(self, guest_days: int, keep_days: int) -> None:
        """Delete the chats without a new message for some days, and then the accounts that nobody uses."""
        rows = self.db.execute(
            """SELECT chat_id FROM messages JOIN owners USING (chat_id) WHERE visitor != ?
            GROUP BY chat_id HAVING max(created_at)
              < unixepoch() - 86400 * iif(visitor IN (SELECT id FROM accounts), ?, ?)""",
            (LOCAL, keep_days, guest_days),
        )
        self.delete_chats([row["chat_id"] for row in rows])
        with self.db:
            self.db.execute("DELETE FROM logins WHERE expires_at <= ?", (time.time(),))
            self.db.execute(
                """DELETE FROM accounts WHERE id NOT IN (SELECT account FROM logins)
                AND id NOT IN (SELECT visitor FROM owners JOIN messages USING (chat_id))"""
            )
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def chat_ids(self, visitor: str) -> list[str]:
        rows = self.db.execute(
            "SELECT DISTINCT chat_id FROM messages JOIN owners USING (chat_id) WHERE visitor = ?", (visitor,)
        )
        return [row["chat_id"] for row in rows]

    def latest_chat(self, visitor: str) -> str | None:
        row = self.db.execute(
            """SELECT chat_id FROM messages JOIN owners USING (chat_id)
            WHERE visitor = ? ORDER BY seq DESC LIMIT 1""",
            (visitor,),
        ).fetchone()
        return row["chat_id"] if row else None

    def chats(self, visitor: str, search: str, limit: int, district: str = "") -> list[dict[str, Any]]:
        """The newest chats first. The search reads the text of questions and answers, not the metadata.
        A chat whose district is not known yet is in the town, as in the city of the web app."""
        rows = self.db.execute(
            """SELECT chat_id AS id, max(created_at) AS updated_at,
              count(*) FILTER (WHERE role = 'user') AS questions,
              coalesce((SELECT max(district) FROM places WHERE chat_id = m.chat_id), 'town') AS district,
              (SELECT substr(json_extract(parts, '$[0].text'), 1, 200) FROM messages
                WHERE chat_id = m.chat_id AND role = 'user' ORDER BY seq LIMIT 1) AS title
            FROM messages AS m JOIN owners USING (chat_id)
            WHERE visitor = :visitor AND (:search = '' OR chat_id IN (
              SELECT chat_id FROM messages JOIN owners USING (chat_id), json_each(parts) AS part
              WHERE visitor = :visitor AND json_extract(part.value, '$.type') = 'text'
                AND instr(casefold(json_extract(part.value, '$.text')), :search)))
              AND (:district = '' OR chat_id IN (
                SELECT chat_id FROM places WHERE coalesce(district, 'town') = :district))
            GROUP BY chat_id ORDER BY max(seq) DESC LIMIT :limit""",
            {"visitor": visitor, "search": search.strip().casefold(), "limit": limit, "district": district},
        )
        return [dict(r) for r in rows]

    def delete_chats(self, chat_ids: Iterable[str]) -> None:
        """Remove all text. The ledger keeps the time and the cost, so that the totals stay correct."""
        ids = [(chat_id,) for chat_id in chat_ids]
        with self.db:
            self.db.executemany("DELETE FROM messages WHERE chat_id = ?", ids)
            self.db.executemany("DELETE FROM places WHERE chat_id = ?", ids)  # it shows the subject
            self.db.executemany("UPDATE requests SET query = '' WHERE chat_id = ?", ids)
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def messages(self, chat_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT id, role, parts FROM messages WHERE chat_id = ? ORDER BY seq", (chat_id,)
        )
        return [{"id": r["id"], "role": r["role"], "parts": json.loads(r["parts"])} for r in rows]

    def save_question(self, visitor: str, chat_id: str, message_id: str, text: str) -> None:
        """A message ID that exists is a retry or an edit: remove the answers after it."""
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO owners VALUES (?, ?)", (chat_id, visitor))
            row = self.db.execute(
                "SELECT seq FROM messages WHERE chat_id = ? AND id = ? AND role = 'user'",
                (chat_id, message_id),
            ).fetchone()
            parts = [{"type": "text", "text": text}]
            if row:
                self.db.execute("DELETE FROM messages WHERE chat_id = ? AND seq > ?", (chat_id, row["seq"]))
                self.db.execute(
                    "UPDATE messages SET parts = ? WHERE seq = ?", (json.dumps(parts), row["seq"])
                )
            else:
                self._add(chat_id, message_id, "user", parts)

    def _add(self, chat_id: str, message_id: str, role: str, parts: list[dict[str, Any]]) -> None:
        self.db.execute(
            "INSERT INTO messages (id, chat_id, role, parts, created_at) VALUES (?, ?, ?, ?, ?)",
            (message_id, chat_id, role, json.dumps(parts), time.time()),
        )

    def save_answer(
        self, request: dict[str, Any], attempts: list[Attempt], parts: list[dict[str, Any]], place: Place
    ) -> None:
        """Save the answer and its ledger row together, so that they cannot disagree."""
        timings = [{k: v for k, v in asdict(a).items() if k != "text"} for a in attempts]
        row = {**request, "attempts": json.dumps(timings)}
        with self.db:
            self._add(request["chat_id"], request["message_id"], "assistant", parts)
            self.db.execute(
                """INSERT INTO requests VALUES (:id, :chat_id, :message_id, :created_at, :query, :mode,
                  :score, :reason, :selected, :answered, :outcome, :first_token_ms, :total_ms, :input_tokens,
                  :output_tokens, :cost_usd, :price_version, :trace_id, :attempts)""",
                row,
            )
            self._place(request["id"], request["chat_id"], place)

    def _place(self, request_id: str, chat_id: str, place: Place) -> None:
        self.db.execute(
            "INSERT INTO places VALUES (?, ?, ?, ?)", (request_id, chat_id, place.district, place.building)
        )
        if place.district:
            self._move(chat_id, place.district)

    def _move(self, chat_id: str, district: str) -> None:
        """All buildings of a chat are in one district. A building without a subject gets the usual shape."""
        self.db.execute(
            "UPDATE places SET building = iif(district IS NULL, ?, building), district = ? WHERE chat_id = ?",
            (default_building(district), district, chat_id),
        )

    def move_chat(self, chat_id: str, district: str) -> None:
        with self.db:
            self._move(chat_id, district)

    def district(self, chat_id: str) -> str | None:
        row = self.db.execute("SELECT max(district) FROM places WHERE chat_id = ?", (chat_id,)).fetchone()
        return row[0]

    def place_old_requests(self) -> None:
        """Requests from before the districts, or from a gateway that closed before it had the district."""
        rows = self.db.execute(
            """SELECT id, chat_id, query FROM requests
            WHERE query != '' AND id NOT IN (SELECT request_id FROM places) ORDER BY created_at"""
        ).fetchall()
        with self.db:
            for row in rows:
                place = place_in_chat(row["query"], self.district(row["chat_id"]))
                self._place(row["id"], row["chat_id"], place)
            for row in self.db.execute("SELECT chat_id FROM places WHERE district IS NULL").fetchall():
                self._move(row["chat_id"], "town")

    def requests(self, visitor: str, limit: int) -> list[dict[str, Any]]:
        """The newest first. `question_id` is None if the answer is not in its chat now: a newer answer
        replaced it, or the chat is deleted."""
        rows = self.db.execute(
            """SELECT r.*, p.district, p.building, q.id AS question_id, q.created_at AS asked_at
            FROM requests AS r
            JOIN owners AS o ON o.chat_id = r.chat_id LEFT JOIN places AS p ON p.request_id = r.id
            LEFT JOIN messages AS a ON a.chat_id = r.chat_id AND a.id = r.message_id
            LEFT JOIN messages AS q ON q.seq = (SELECT max(seq) FROM messages
              WHERE chat_id = a.chat_id AND role = 'user' AND seq < a.seq)
            WHERE o.visitor = ? ORDER BY r.created_at DESC LIMIT ?""",
            (visitor, limit),
        )
        return [{**dict(r), "attempts": json.loads(r["attempts"])} for r in rows]

    def month(self, visitor: str) -> dict[str, Any]:
        rows = self.db.execute(
            """SELECT answered, count(*) AS total,
              count(*) FILTER (WHERE outcome = 'ok' AND selected != answered) AS changed,
              count(*) FILTER (WHERE outcome != 'ok') AS unfinished, sum(cost_usd) AS cost_usd
            FROM requests JOIN owners USING (chat_id)
            WHERE visitor = ? AND strftime('%Y-%m', created_at, 'unixepoch', 'localtime')
              = strftime('%Y-%m', 'now', 'localtime') GROUP BY answered""",
            (visitor,),
        ).fetchall()
        totals = {name: sum(r[name] for r in rows) for name in ("total", "changed", "unfinished", "cost_usd")}
        return {**totals, "answered": {r["answered"]: r["total"] for r in rows if r["answered"]}}

    def costs(self, visitor: str, largest: Target, price: Price | None) -> list[dict[str, Any]]:
        """Cost for each of the last 30 days, and an estimate if the largest model answered every request."""
        rows = self.db.execute(
            """SELECT date(created_at, 'unixepoch', 'localtime') AS day, count(*) AS requests,
              sum(cost_usd) AS cost_usd,
              sum(CASE WHEN answered != :largest
                  THEN input_tokens * :input + output_tokens * :output ELSE cost_usd END) AS largest_usd
            FROM requests JOIN owners USING (chat_id)
            WHERE visitor = :visitor AND created_at > unixepoch('now', '-30 days')
            GROUP BY day ORDER BY day""",
            {
                "visitor": visitor,
                "largest": largest,
                "input": price.input_usd if price else 0,
                "output": price.output_usd if price else 0,
            },
        )
        return [dict(r) for r in rows]
