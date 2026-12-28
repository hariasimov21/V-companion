"""Conversation history and long-term memory, kept separately for each character.

`SqliteConversationStore` survives restarts (data/memory.sqlite3 by default);
`InMemoryConversationStore` is used when persistence is disabled and in tests.
"""

import itertools
import json
import sqlite3
from collections import defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol, cast

from app.ai.base import ChatMessage

Role = Literal["user", "assistant"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS messages_by_character ON messages (character_id, id);
CREATE TABLE IF NOT EXISTS app_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS long_term_memory (
    character_id TEXT PRIMARY KEY,
    facts TEXT NOT NULL,
    summary TEXT NOT NULL,
    covered_until INTEGER NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS memory_consolidations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL,
    first_message_id INTEGER NOT NULL,
    last_message_id INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('done', 'failed', 'stale')),
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS consolidations_by_character
    ON memory_consolidations (character_id, id);
"""

# Rows kept in memory_consolidations per character (it only holds ids and short errors).
CONSOLIDATION_LOG_LIMIT = 200
ConsolidationStatus = Literal["done", "failed", "stale"]


@dataclass(frozen=True)
class StoredMessage:
    id: int
    message: ChatMessage


@dataclass(frozen=True)
class LongTermMemory:
    """What a character remembers beyond the recent window."""

    facts: list[str] = field(default_factory=list)
    summary: str = ""
    # Id of the last message already folded into this memory.
    covered_until: int = 0

    @property
    def is_empty(self) -> bool:
        return not self.facts and not self.summary


@dataclass(frozen=True)
class ConsolidationRecord:
    """One attempt at folding messages first_id..last_id into long-term memory.

    Messages with id <= LongTermMemory.covered_until are consolidated; later ones are
    pending. This log only records what happened, the watermark is the source of truth."""

    first_id: int
    last_id: int
    status: ConsolidationStatus
    error: str = ""


class ConversationStore(Protocol):
    def recent(self, character_id: str, limit: int) -> list[ChatMessage]:
        """The last `limit` messages of that character, oldest first."""
        ...

    def add(self, character_id: str, messages: list[ChatMessage]) -> None: ...

    def recent_stored(self, character_id: str, limit: int) -> list[StoredMessage]:
        """Like `recent`, with the store ids."""
        ...

    def between(
        self,
        character_id: str,
        after_id: int,
        before_id: int | None,
        limit: int,
        newest: bool = False,
    ) -> list[StoredMessage]:
        """Messages with after_id < id < before_id (None: no upper bound), oldest first.
        At most `limit` of them: the oldest ones, or the newest ones if `newest`."""
        ...

    def get_long_term(self, character_id: str) -> LongTermMemory: ...

    def save_long_term(self, character_id: str, memory: LongTermMemory) -> None: ...

    def commit_consolidation(
        self, character_id: str, memory: LongTermMemory, expected_covered_until: int, first_id: int
    ) -> bool:
        """Saves `memory` only if the stored one still covers up to `expected_covered_until`
        (False otherwise: someone else updated or cleared it meanwhile). Logged either way."""
        ...

    def record_consolidation_failure(
        self, character_id: str, first_id: int, last_id: int, error: str
    ) -> None: ...

    def consolidation_log(self, character_id: str, limit: int) -> list[ConsolidationRecord]:
        """The latest attempts, oldest first."""
        ...

    def clear(self, character_id: str) -> None:
        """Forgets the conversation and the long-term memory of that character."""
        ...

    def get_active_character(self) -> str | None: ...

    def set_active_character(self, character_id: str) -> None: ...

    def get_preferred_model(self) -> str | None: ...

    def set_preferred_model(self, model: str) -> None: ...

    def get_voice_enabled(self) -> bool | None: ...

    def set_voice_enabled(self, enabled: bool) -> None: ...

    def get_initiative_enabled(self) -> bool | None: ...

    def set_initiative_enabled(self, enabled: bool) -> None: ...

    def get_initiative_log(self) -> str | None: ...

    def set_initiative_log(self, value: str) -> None: ...

    def last_user_message_at(self, character_id: str | None) -> datetime | None:
        """When the user last wrote to this character (None: to any of them)."""
        ...

    def close(self) -> None: ...


class InMemoryConversationStore:
    """Lost on restart. Each character keeps at most `max_messages`."""

    def __init__(self, max_messages: int = 500) -> None:
        self._messages: defaultdict[str, deque[StoredMessage]] = defaultdict(
            lambda: deque(maxlen=max_messages)
        )
        self._ids = itertools.count(1)
        self._long_term: dict[str, LongTermMemory] = {}
        self._app_values: dict[str, str] = {}
        self._last_user: dict[str, datetime] = {}
        self._log: defaultdict[str, deque[ConsolidationRecord]] = defaultdict(
            lambda: deque(maxlen=CONSOLIDATION_LOG_LIMIT)
        )

    def recent(self, character_id: str, limit: int) -> list[ChatMessage]:
        return [m.message for m in self.recent_stored(character_id, limit)]

    def recent_stored(self, character_id: str, limit: int) -> list[StoredMessage]:
        return list(self._messages[character_id])[-limit:] if limit > 0 else []

    def add(self, character_id: str, messages: list[ChatMessage]) -> None:
        self._messages[character_id].extend(StoredMessage(next(self._ids), m) for m in messages)
        if any(m.role == "user" for m in messages):
            self._last_user[character_id] = datetime.now(UTC)

    def between(
        self,
        character_id: str,
        after_id: int,
        before_id: int | None,
        limit: int,
        newest: bool = False,
    ) -> list[StoredMessage]:
        found = [
            m
            for m in self._messages[character_id]
            if m.id > after_id and (before_id is None or m.id < before_id)
        ]
        if limit <= 0:
            return []
        return found[-limit:] if newest else found[:limit]

    def get_long_term(self, character_id: str) -> LongTermMemory:
        return self._long_term.get(character_id, LongTermMemory())

    def save_long_term(self, character_id: str, memory: LongTermMemory) -> None:
        self._long_term[character_id] = memory

    def commit_consolidation(
        self, character_id: str, memory: LongTermMemory, expected_covered_until: int, first_id: int
    ) -> bool:
        current = self.get_long_term(character_id).covered_until
        ok = current == expected_covered_until
        if ok:
            self._long_term[character_id] = memory
        self._log[character_id].append(
            ConsolidationRecord(first_id, memory.covered_until, "done" if ok else "stale")
        )
        return ok

    def record_consolidation_failure(
        self, character_id: str, first_id: int, last_id: int, error: str
    ) -> None:
        self._log[character_id].append(
            ConsolidationRecord(first_id, last_id, "failed", error[:500])
        )

    def consolidation_log(self, character_id: str, limit: int) -> list[ConsolidationRecord]:
        return list(self._log[character_id])[-limit:]

    def clear(self, character_id: str) -> None:
        self._messages.pop(character_id, None)
        self._last_user.pop(character_id, None)
        self._long_term.pop(character_id, None)
        self._log.pop(character_id, None)

    def get_active_character(self) -> str | None:
        return self._app_values.get("active_character")

    def set_active_character(self, character_id: str) -> None:
        self._app_values["active_character"] = character_id

    def get_preferred_model(self) -> str | None:
        return self._app_values.get("ai_model")

    def set_preferred_model(self, model: str) -> None:
        self._app_values["ai_model"] = model

    def get_voice_enabled(self) -> bool | None:
        value = self._app_values.get("voice_enabled")
        return None if value is None else value == "1"

    def set_voice_enabled(self, enabled: bool) -> None:
        self._app_values["voice_enabled"] = "1" if enabled else "0"

    def get_initiative_enabled(self) -> bool | None:
        value = self._app_values.get("initiative_enabled")
        return None if value is None else value == "1"

    def set_initiative_enabled(self, enabled: bool) -> None:
        self._app_values["initiative_enabled"] = "1" if enabled else "0"

    def get_initiative_log(self) -> str | None:
        return self._app_values.get("initiative_log")

    def set_initiative_log(self, value: str) -> None:
        self._app_values["initiative_log"] = value

    def last_user_message_at(self, character_id: str | None) -> datetime | None:
        if character_id is not None:
            return self._last_user.get(character_id)
        return max(self._last_user.values(), default=None)

    def close(self) -> None:
        pass


class SqliteConversationStore:
    """One local file. Queries are tiny, so they run inline on the event loop."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)

    def recent(self, character_id: str, limit: int) -> list[ChatMessage]:
        return [m.message for m in self.recent_stored(character_id, limit)]

    def recent_stored(self, character_id: str, limit: int) -> list[StoredMessage]:
        rows = self._db.execute(
            "SELECT id, role, content FROM messages WHERE character_id = ? "
            "ORDER BY id DESC LIMIT ?",
            (character_id, limit),
        ).fetchall()
        return _stored(reversed(rows))

    def add(self, character_id: str, messages: list[ChatMessage]) -> None:
        with self._db:
            self._db.executemany(
                "INSERT INTO messages (character_id, role, content) VALUES (?, ?, ?)",
                [(character_id, m.role, m.content) for m in messages],
            )

    def between(
        self,
        character_id: str,
        after_id: int,
        before_id: int | None,
        limit: int,
        newest: bool = False,
    ) -> list[StoredMessage]:
        rows = self._db.execute(
            "SELECT id, role, content FROM messages "
            "WHERE character_id = ? AND id > ? AND (? IS NULL OR id < ?) "
            f"ORDER BY id {'DESC' if newest else 'ASC'} LIMIT ?",
            (character_id, after_id, before_id, before_id, limit),
        ).fetchall()
        return _stored(reversed(rows) if newest else rows)

    def get_long_term(self, character_id: str) -> LongTermMemory:
        row = self._db.execute(
            "SELECT facts, summary, covered_until FROM long_term_memory WHERE character_id = ?",
            (character_id,),
        ).fetchone()
        if row is None:
            return LongTermMemory()
        facts, summary, covered_until = row
        return LongTermMemory(json.loads(facts), summary, covered_until)

    def save_long_term(self, character_id: str, memory: LongTermMemory) -> None:
        with self._db:
            self._upsert_long_term(character_id, memory)

    def _upsert_long_term(self, character_id: str, memory: LongTermMemory) -> None:
        self._db.execute(
            "INSERT INTO long_term_memory (character_id, facts, summary, covered_until) "
            "VALUES (?, ?, ?, ?) ON CONFLICT (character_id) DO UPDATE SET "
            "facts = excluded.facts, summary = excluded.summary, "
            "covered_until = excluded.covered_until, updated_at = CURRENT_TIMESTAMP",
            (
                character_id,
                json.dumps(memory.facts, ensure_ascii=False),
                memory.summary,
                memory.covered_until,
            ),
        )

    def commit_consolidation(
        self, character_id: str, memory: LongTermMemory, expected_covered_until: int, first_id: int
    ) -> bool:
        # One transaction: the check, the write and the log line happen together or not at all.
        with self._db:
            row = self._db.execute(
                "SELECT covered_until FROM long_term_memory WHERE character_id = ?",
                (character_id,),
            ).fetchone()
            ok = (row[0] if row else 0) == expected_covered_until
            if ok:
                self._upsert_long_term(character_id, memory)
            self._log_consolidation(
                character_id, first_id, memory.covered_until, "done" if ok else "stale", ""
            )
        return ok

    def record_consolidation_failure(
        self, character_id: str, first_id: int, last_id: int, error: str
    ) -> None:
        with self._db:
            self._log_consolidation(character_id, first_id, last_id, "failed", error[:500])

    def consolidation_log(self, character_id: str, limit: int) -> list[ConsolidationRecord]:
        rows = self._db.execute(
            "SELECT first_message_id, last_message_id, status, error FROM memory_consolidations "
            "WHERE character_id = ? ORDER BY id DESC LIMIT ?",
            (character_id, limit),
        ).fetchall()
        return [
            ConsolidationRecord(first, last, cast(ConsolidationStatus, status), error)
            for first, last, status, error in reversed(rows)
        ]

    def _log_consolidation(
        self, character_id: str, first_id: int, last_id: int, status: str, error: str
    ) -> None:
        self._db.execute(
            "INSERT INTO memory_consolidations "
            "(character_id, first_message_id, last_message_id, status, error) "
            "VALUES (?, ?, ?, ?, ?)",
            (character_id, first_id, last_id, status, error),
        )
        self._db.execute(
            "DELETE FROM memory_consolidations WHERE character_id = ? AND id NOT IN ("
            "  SELECT id FROM memory_consolidations WHERE character_id = ? "
            "  ORDER BY id DESC LIMIT ?)",
            (character_id, character_id, CONSOLIDATION_LOG_LIMIT),
        )

    def clear(self, character_id: str) -> None:
        with self._db:
            self._db.execute("DELETE FROM messages WHERE character_id = ?", (character_id,))
            self._db.execute("DELETE FROM long_term_memory WHERE character_id = ?", (character_id,))
            self._db.execute(
                "DELETE FROM memory_consolidations WHERE character_id = ?", (character_id,)
            )

    def get_active_character(self) -> str | None:
        return self._get_value("active_character")

    def set_active_character(self, character_id: str) -> None:
        self._set_value("active_character", character_id)

    def get_preferred_model(self) -> str | None:
        return self._get_value("ai_model")

    def set_preferred_model(self, model: str) -> None:
        self._set_value("ai_model", model)

    def get_voice_enabled(self) -> bool | None:
        value = self._get_value("voice_enabled")
        return None if value is None else value == "1"

    def set_voice_enabled(self, enabled: bool) -> None:
        self._set_value("voice_enabled", "1" if enabled else "0")

    def get_initiative_enabled(self) -> bool | None:
        value = self._get_value("initiative_enabled")
        return None if value is None else value == "1"

    def set_initiative_enabled(self, enabled: bool) -> None:
        self._set_value("initiative_enabled", "1" if enabled else "0")

    def get_initiative_log(self) -> str | None:
        return self._get_value("initiative_log")

    def set_initiative_log(self, value: str) -> None:
        self._set_value("initiative_log", value)

    def last_user_message_at(self, character_id: str | None) -> datetime | None:
        row = self._db.execute(
            "SELECT created_at FROM messages WHERE role = 'user' "
            "AND (? IS NULL OR character_id = ?) ORDER BY id DESC LIMIT 1",
            (character_id, character_id),
        ).fetchone()
        # SQLite's CURRENT_TIMESTAMP is UTC without an offset.
        return datetime.fromisoformat(row[0]).replace(tzinfo=UTC) if row else None

    def _get_value(self, key: str) -> str | None:
        row = self._db.execute("SELECT value FROM app_state WHERE key = ?", (key,)).fetchone()
        return cast(str, row[0]) if row else None

    def _set_value(self, key: str, value: str) -> None:
        with self._db:
            self._db.execute(
                "INSERT INTO app_state (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def close(self) -> None:
        self._db.close()


def _stored(rows: Iterable[tuple[int, str, str]]) -> list[StoredMessage]:
    return [
        StoredMessage(id, ChatMessage(role=cast(Role, role), content=content))
        for id, role, content in rows
    ]
