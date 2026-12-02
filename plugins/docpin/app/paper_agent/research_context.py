from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import sqlite3
import threading
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

from paper_agent.models import JsonObject, JsonValue, scrub_sensitive_text


SCHEMA_VERSION: Final = 1
MAX_TURN_CHARS: Final = 2_000
MAX_CARD_CHARS: Final = 480
MAX_CLAIM_TURNS: Final = 4
MAX_ACTIONS: Final = 12
MAX_CONTEXT_CARDS: Final = 6
MAX_CONTEXT_CHARS: Final = 2_000
MAX_ATTEMPTS: Final = 3
CLAIM_LEASE_SECONDS: Final = 600
CARD_TYPES: Final = frozenset({"goal", "constraint", "decision", "open_question", "hypothesis"})
CARD_STATUSES: Final = frozenset({"active", "superseded", "resolved", "dismissed"})
ACTION_TYPES: Final = frozenset({"upsert", "resolve", "dismiss"})
CHAT_MODES: Final = frozenset({"quick", "evidence", "history"})
SCOPE_ID_RE: Final = re.compile(r"^[0-9a-f]{32}$")
REQUEST_ID_RE: Final = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
CLAIM_ID_RE: Final = re.compile(r"^[0-9a-f]{32}$")
CARD_ID_RE: Final = re.compile(r"^rc-[0-9a-f]{24}$")
ERROR_RE: Final = re.compile(r"^[a-z][a-z0-9_]{0,79}$")
TOKEN_RE: Final = re.compile(r"[0-9A-Za-z가-힣]{2,}")
PRIVATE_RE: Final = re.compile(
    r"data:image|authorization:\s*bearer|(?:api|app)[_-]?token|"
    r"file://|/(?:Users|home|private|tmp)/|[A-Za-z]:\\",
    re.IGNORECASE,
)
_WRITE_LOCK = threading.RLock()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS context_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS context_turns (
    turn_order INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL UNIQUE,
    research_scope_id TEXT NOT NULL CHECK (length(research_scope_id) = 32),
    chat_mode TEXT NOT NULL CHECK (chat_mode IN ('quick','evidence','history')),
    request_text TEXT NOT NULL CHECK (length(request_text) <= 2000),
    request_sha256 TEXT NOT NULL CHECK (length(request_sha256) = 64),
    status TEXT NOT NULL CHECK (status IN ('pending','claimed','complete','failed')),
    claim_id TEXT,
    worker TEXT,
    lease_expires_at TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    failure_count INTEGER NOT NULL DEFAULT 0 CHECK (failure_count BETWEEN 0 AND 3),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK ((status = 'claimed') = (claim_id IS NOT NULL)),
    CHECK ((status = 'claimed') = (worker IS NOT NULL)),
    CHECK ((status = 'claimed') = (lease_expires_at IS NOT NULL))
) STRICT;
CREATE INDEX IF NOT EXISTS context_turns_pending
    ON context_turns(status, research_scope_id, turn_order);
CREATE TABLE IF NOT EXISTS context_cards (
    card_id TEXT PRIMARY KEY CHECK (length(card_id) = 27),
    research_scope_id TEXT NOT NULL CHECK (length(research_scope_id) = 32),
    card_type TEXT NOT NULL CHECK (card_type IN ('goal','constraint','decision','open_question','hypothesis')),
    authority TEXT NOT NULL CHECK (authority IN ('user_explicit','agent_reviewed')),
    content TEXT NOT NULL CHECK (length(content) BETWEEN 1 AND 480),
    status TEXT NOT NULL CHECK (status IN ('active','superseded','resolved','dismissed')),
    version INTEGER NOT NULL CHECK (version >= 1),
    last_turn_order INTEGER NOT NULL CHECK (last_turn_order >= 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS context_cards_active
    ON context_cards(research_scope_id, status, last_turn_order DESC);
CREATE TABLE IF NOT EXISTS context_events (
    event_order INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE CHECK (length(event_id) = 64),
    research_scope_id TEXT NOT NULL CHECK (length(research_scope_id) = 32),
    card_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('upsert','resolve','dismiss','stale')),
    turn_order INTEGER NOT NULL CHECK (turn_order >= 0),
    payload_sha256 TEXT NOT NULL CHECK (length(payload_sha256) = 64),
    created_at TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS context_commits (
    claim_id TEXT PRIMARY KEY CHECK (length(claim_id) = 32),
    result_sha256 TEXT NOT NULL CHECK (length(result_sha256) = 64),
    applied_count INTEGER NOT NULL CHECK (applied_count >= 0),
    stale_count INTEGER NOT NULL CHECK (stale_count >= 0),
    created_at TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS context_request_index (
    request_id TEXT PRIMARY KEY,
    research_scope_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    task TEXT NOT NULL,
    prior_users TEXT NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS context_request_scope
    ON context_request_index(research_scope_id, request_id);
CREATE TABLE IF NOT EXISTS context_retired_requests (
    request_id TEXT PRIMARY KEY,
    request_text TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS context_card_basis (
    card_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    PRIMARY KEY (card_id, request_id)
) STRICT;
"""


@dataclass(frozen=True, slots=True)
class ResearchContextError(ValueError):
    code: str

    def __str__(self) -> str:
        return self.code


class ResearchContextStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def recall_requests(self, *, archives: Path, research_scope_id: str,
                        before_request_id: str, query: str, source_id: str) -> JsonObject:
        """Recall original user requests, independently of asynchronous card extraction.

        The index is disposable: archives remain authoritative. Assistant answers,
        document material and activity are never indexed as user intent.
        """
        _scope(research_scope_id)
        paths = [path for path in archives.glob("*.json") if path.stem < before_request_id
                 and re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]+", path.stem) and not path.is_symlink()]
        if not paths and not self.path.is_file():
            return {"turns": [], "total_requests": 0, "not_citable": True}
        with _WRITE_LOCK, closing(_connect(self.path)) as connection:
            retired = dict(connection.execute("SELECT request_id,request_text FROM context_retired_requests"))
            retired_texts = set(retired.values())
            known = {row[0] for row in connection.execute(
                "SELECT request_id FROM context_request_index WHERE research_scope_id=?",
                (research_scope_id,),
            )}
            for path in paths:
                if path.stem in known or path.stem in retired:
                    continue
                try:
                    record = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, UnicodeError, ValueError):
                    continue
                if not isinstance(record, dict) or record.get("request_id") != path.stem:
                    continue
                if record.get("replaced_by"):
                    continue
                marker = record.get("research_context_outbox")
                scope = record.get("research_scope_id") or (
                    marker.get("research_scope_id") if isinstance(marker, dict) else None
                )
                # Legacy archives live inside the same four vault-swapped runtime roots.
                if scope and scope != research_scope_id:
                    continue
                payload = record.get("payload")
                if not isinstance(payload, dict) or not isinstance(payload.get("task"), str):
                    continue
                task = scrub_sensitive_text(payload["task"].strip())[:MAX_TURN_CHARS]
                if not task or PRIVATE_RE.search(task):
                    continue
                context = payload.get("conversation_context")
                prior = [scrub_sensitive_text(turn["text"].strip())[:MAX_TURN_CHARS]
                         for turn in context[-6:] if isinstance(turn, dict)
                         and turn.get("role") == "user" and isinstance(turn.get("text"), str)] if isinstance(context, list) else []
                prior = [text for text in prior if text and text not in retired_texts and not PRIVATE_RE.search(text)]
                connection.execute(
                    "INSERT OR IGNORE INTO context_request_index VALUES(?,?,?,?,?)",
                    (path.stem, research_scope_id, str(payload.get("source_id") or ""), task, _json(prior)),
                )
            connection.commit()
            rows = list(connection.execute(
                "SELECT * FROM context_request_index WHERE research_scope_id=? AND request_id<? "
                "AND request_id NOT IN (SELECT request_id FROM context_retired_requests) ORDER BY request_id",
                (research_scope_id, before_request_id),
            ))
        recent = rows[-8:]
        def terms(text: str) -> set[str]:
            return set(re.findall(r"[0-9a-z]{2,}", text.lower())) | {
                word[index:index + 2] for word in re.findall(r"[가-힣]+", text)
                for index in range(len(word) - 1)
            }

        unique = {(row["task"], row["source_id"]): row for row in rows}
        task_terms = {row["task"]: terms(row["task"]) for row in unique.values()}
        frequency = Counter(term for values in task_terms.values() for term in values)
        query_terms = terms(query)
        def score(row: sqlite3.Row) -> float:
            values = task_terms[row["task"]]
            return sum(math.log1p(len(task_terms) / (1 + frequency[term]))
                       for term in values & query_terms) / math.sqrt(max(1, len(values)))

        # ponytail: bounded local lexical recall; no extra model invocation per turn.
        recent_tasks = {(row["task"], row["source_id"]) for row in recent}
        ranked = sorted((row for key, row in unique.items() if key not in recent_tasks and score(row) > 0),
                        key=lambda row: (score(row), row["request_id"]), reverse=True)
        recalled = [row for row in ranked if source_id and row["source_id"] == source_id][:2]
        recalled += [row for row in ranked if row not in recalled][:4 - len(recalled)]
        selected = {row["request_id"]: row for row in [*recent, *recalled]}
        # A matching earlier question alone omits later refinements such as a proof request.
        for root in recalled:
            successors = [row for row in rows if row["source_id"] == root["source_id"]
                          and row["request_id"] > root["request_id"]][:2]
            selected.update((row["request_id"], row) for row in successors)
        turns: list[JsonObject] = []
        seen: set[tuple[str, str]] = set()
        # Retain original antecedents before their follow-ups; never splice answer text.
        for row in sorted(selected.values(), key=lambda row: row["request_id"]):
            prior_users = [text for text in json.loads(row["prior_users"]) if text not in retired_texts]
            for index, text in enumerate([*prior_users, row["task"]]):
                # Inline legacy context has no document provenance; only the archived task does.
                turn_source = row["source_id"] if index == len(prior_users) else ""
                if index != len(prior_users) and any(turn["text"] == text for turn in turns):
                    continue
                if (text, turn_source) in seen:
                    turns = [turn for turn in turns if (turn["text"], turn["source_id"]) != (text, turn_source)]
                if not text:
                    continue
                seen.add((text, turn_source))
                turns.append({"role": "user", "text": text, "source_id": turn_source, "request_id": row["request_id"]})
        selected_tasks = {row["task"] for row in selected.values()}
        priority = sorted(range(len(turns)), key=lambda index: (turns[index]["text"] in selected_tasks, index), reverse=True)
        retained: set[int] = set()
        size = 0
        for index in priority:
            length = len(turns[index]["text"])
            if len(retained) < 24 and size + length <= 12_000:
                retained.add(index)
                size += length
        turns = [turn for index, turn in enumerate(turns) if index in retained]
        retained_requests = {turn["request_id"] for turn in turns if turn["text"] == selected[turn["request_id"]]["task"]}
        reference_order = [row["request_id"] for row in sorted(selected.values(), key=lambda row: (score(row), row["request_id"]), reverse=True)
                           if row["request_id"] in retained_requests]
        return {"turns": turns, "reference_request_ids": reference_order, "total_requests": len(rows), "not_citable": True}

    def supersede_request(self, request_id: str, request_text: str = "") -> None:
        if REQUEST_ID_RE.fullmatch(request_id) is None:
            raise ResearchContextError("research_context_turn_invalid")
        with _WRITE_LOCK, closing(_connect(self.path)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT turn_order,request_text,claim_id FROM context_turns WHERE request_id=?", (request_id,)).fetchone()
            retired_text = scrub_sensitive_text(request_text)[:MAX_TURN_CHARS] or (str(row[1]) if row else "")
            connection.execute("INSERT OR IGNORE INTO context_retired_requests VALUES(?,?)", (request_id, retired_text if not PRIVATE_RE.search(retired_text) else ""))
            if row is not None and row[2]:
                connection.execute(
                    "UPDATE context_turns SET status='pending',claim_id=NULL,worker=NULL,lease_expires_at=NULL WHERE status='claimed' AND claim_id=?",
                    (row[2],),
                )
            connection.execute("DELETE FROM context_request_index WHERE request_id=?", (request_id,))
            connection.execute(
                "UPDATE context_cards SET status='superseded',version=version+1 WHERE authority!='user_explicit' AND status!='superseded' "
                "AND card_id IN (SELECT card_id FROM context_card_basis WHERE request_id=?)",
                (request_id,),
            )
            if row is not None:
                connection.execute(
                    "UPDATE context_cards SET status='superseded',version=version+1 WHERE authority!='user_explicit' AND status!='superseded' "
                    "AND last_turn_order>=? AND card_id NOT IN (SELECT card_id FROM context_card_basis)",
                    (row[0],),
                )
            connection.execute(
                "UPDATE context_turns SET status='failed',request_text='',claim_id=NULL,worker=NULL,lease_expires_at=NULL WHERE request_id=?",
                (request_id,),
            )
            connection.commit()

    def enqueue(self, *, research_scope_id: str, request_id: str, chat_mode: str, request_text: str) -> int:
        _scope(research_scope_id)
        if REQUEST_ID_RE.fullmatch(request_id) is None or chat_mode not in CHAT_MODES:
            raise ResearchContextError("research_context_turn_invalid")
        text = _text(request_text, MAX_TURN_CHARS, "research_context_turn_invalid")
        now = _timestamp()
        digest = _sha256(text)
        with _WRITE_LOCK, closing(_connect(self.path)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                if connection.execute("SELECT 1 FROM context_retired_requests WHERE request_id=?", (request_id,)).fetchone():
                    raise ResearchContextError("research_context_turn_superseded")
                connection.execute(
                    "INSERT OR IGNORE INTO context_turns "
                    "(request_id,research_scope_id,chat_mode,request_text,request_sha256,status,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,'pending',?,?)",
                    (request_id, research_scope_id, chat_mode, text, digest, now, now),
                )
                row = connection.execute(
                    "SELECT turn_order,research_scope_id,chat_mode,request_sha256 FROM context_turns WHERE request_id=?",
                    (request_id,),
                ).fetchone()
                if row is None or tuple(row[1:]) != (research_scope_id, chat_mode, digest):
                    raise ResearchContextError("research_context_turn_conflict")
                connection.commit()
                return int(row[0])
            except sqlite3.Error:
                connection.rollback()
                raise ResearchContextError("research_context_write_failed") from None

    def claim(self, *, research_scope_id: str, worker: str) -> JsonObject | None:
        _scope(research_scope_id)
        if REQUEST_ID_RE.fullmatch(worker) is None or scrub_sensitive_text(worker) != worker:
            raise ResearchContextError("research_context_worker_invalid")
        now = datetime.now(tz=UTC)
        with _WRITE_LOCK, closing(_connect(self.path)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                _recover_expired(connection, now)
                if connection.execute("SELECT 1 FROM context_turns WHERE status='claimed' LIMIT 1").fetchone():
                    connection.commit()
                    return None
                rows = list(connection.execute(
                    "SELECT * FROM context_turns WHERE status='pending' AND research_scope_id=? "
                    "ORDER BY turn_order LIMIT ?",
                    (research_scope_id, MAX_CLAIM_TURNS),
                ))
                if not rows:
                    connection.commit()
                    return None
                claim_id = secrets.token_hex(16)
                lease = _timestamp(now + timedelta(seconds=CLAIM_LEASE_SECONDS))
                marks = ",".join("?" for _ in rows)
                orders = [int(row["turn_order"]) for row in rows]
                connection.execute(
                    f"UPDATE context_turns SET status='claimed',claim_id=?,worker=?,lease_expires_at=?,"
                    f"attempt_count=attempt_count+1,updated_at=? WHERE turn_order IN ({marks})",
                    (claim_id, worker, lease, _timestamp(now), *orders),
                )
                cards = list(connection.execute(
                    "SELECT card_id,card_type,authority,content,status,version,last_turn_order,updated_at "
                    "FROM context_cards WHERE research_scope_id=? AND status='active' "
                    "ORDER BY last_turn_order DESC,card_id LIMIT 64",
                    (research_scope_id,),
                ))
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                raise ResearchContextError("research_context_claim_failed") from None
        return {
            "claim_id": claim_id,
            "research_scope_id": research_scope_id,
            "turns": [
                {
                    "request_id": str(row["request_id"]),
                    "turn_order": int(row["turn_order"]),
                    "chat_mode": str(row["chat_mode"]),
                    "request_text": str(row["request_text"]),
                }
                for row in rows
            ],
            "cards": [_public_card(row) for row in cards],
        }

    def heartbeat(self, claim_id: str) -> None:
        _claim_id(claim_id)
        now = datetime.now(tz=UTC)
        with _WRITE_LOCK, closing(_connect(self.path)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                rows = list(connection.execute(
                    "SELECT turn_order,lease_expires_at FROM context_turns WHERE status='claimed' AND claim_id=?",
                    (claim_id,),
                ))
                if not rows or any(_parse_time(str(row["lease_expires_at"])) <= now for row in rows):
                    raise ResearchContextError("research_context_claim_invalid")
                connection.execute(
                    "UPDATE context_turns SET lease_expires_at=?,updated_at=? WHERE status='claimed' AND claim_id=?",
                    (_timestamp(now + timedelta(seconds=CLAIM_LEASE_SECONDS)), _timestamp(now), claim_id),
                )
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                raise ResearchContextError("research_context_write_failed") from None

    def finish(self, claim_id: str, *, status: str, actions: list[JsonObject], error_code: str = "") -> JsonObject:
        _claim_id(claim_id)
        if status not in {"complete", "deferred", "failed"}:
            raise ResearchContextError("research_context_result_invalid")
        if status == "complete":
            checked_actions = _actions(actions)
            if error_code:
                raise ResearchContextError("research_context_result_invalid")
        else:
            checked_actions = []
            if actions or (status == "failed" and ERROR_RE.fullmatch(error_code) is None) or (status == "deferred" and error_code):
                raise ResearchContextError("research_context_result_invalid")
        now = datetime.now(tz=UTC)
        result_digest = _sha256(_json({"status": status, "actions": checked_actions, "error_code": error_code}))
        with _WRITE_LOCK, closing(_connect(self.path)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                prior = connection.execute(
                    "SELECT result_sha256,applied_count,stale_count FROM context_commits WHERE claim_id=?",
                    (claim_id,),
                ).fetchone()
                if prior is not None:
                    if str(prior[0]) != result_digest:
                        raise ResearchContextError("research_context_result_conflict")
                    connection.commit()
                    return {"applied_count": int(prior[1]), "stale_count": int(prior[2]), "idempotent": True}
                rows = list(connection.execute(
                    "SELECT * FROM context_turns WHERE status='claimed' AND claim_id=? ORDER BY turn_order",
                    (claim_id,),
                ))
                if not rows or any(_parse_time(str(row["lease_expires_at"])) <= now for row in rows):
                    raise ResearchContextError("research_context_claim_invalid")
                scope_ids = {str(row["research_scope_id"]) for row in rows}
                if len(scope_ids) != 1:
                    raise ResearchContextError("research_context_claim_invalid")
                scope_id = next(iter(scope_ids))
                request_ids = {str(row["request_id"]) for row in rows}
                turn_order = max(int(row["turn_order"]) for row in rows)
                applied = stale = 0
                if status == "complete":
                    for index, action in enumerate(checked_actions):
                        if not set(action["basis_request_ids"]).issubset(request_ids):
                            raise ResearchContextError("research_context_action_provenance_invalid")
                        changed = _apply_action(
                            connection,
                            scope_id,
                            turn_order,
                            claim_id,
                            index,
                            action,
                            now,
                        )
                        applied += int(changed)
                        stale += int(not changed)
                    terminal = "complete"
                elif status == "deferred":
                    connection.execute(
                        "UPDATE context_turns SET status='pending',claim_id=NULL,worker=NULL,lease_expires_at=NULL,updated_at=? "
                        "WHERE status='claimed' AND claim_id=?",
                        (_timestamp(now), claim_id),
                    )
                    connection.commit()
                    return {"applied_count": 0, "stale_count": 0, "deferred": True}
                else:
                    terminal = _fail_or_retry(connection, claim_id, error_code, now)
                if terminal == "complete":
                    connection.execute(
                        "UPDATE context_turns SET status='complete',request_text='',claim_id=NULL,worker=NULL,"
                        "lease_expires_at=NULL,updated_at=? WHERE status='claimed' AND claim_id=?",
                        (_timestamp(now), claim_id),
                    )
                connection.execute(
                    "INSERT INTO context_commits VALUES(?,?,?,?,?)",
                    (claim_id, result_digest, applied, stale, _timestamp(now)),
                )
                connection.commit()
                return {"applied_count": applied, "stale_count": stale, "retrying": terminal == "pending"}
            except sqlite3.Error:
                connection.rollback()
                raise ResearchContextError("research_context_write_failed") from None

    def context(self, *, research_scope_id: str, query: str, limit: int = MAX_CONTEXT_CARDS) -> JsonObject:
        _scope(research_scope_id)
        bounded_limit = max(1, min(MAX_CONTEXT_CARDS, int(limit)))
        query_text = scrub_sensitive_text(query or "")[:MAX_TURN_CHARS]
        if not self.path.exists():
            return {"cards": [], "total_active": 0, "pending": 0}
        with closing(_connect(self.path)) as connection:
            rows = list(connection.execute(
                "SELECT card_id,card_type,authority,content,status,version,last_turn_order,updated_at "
                "FROM context_cards WHERE research_scope_id=? AND status='active'",
                (research_scope_id,),
            ))
            pending = int(connection.execute(
                "SELECT COUNT(*) FROM context_turns WHERE research_scope_id=? AND status IN ('pending','claimed')",
                (research_scope_id,),
            ).fetchone()[0])
        query_tokens = _tokens(query_text)
        type_rank = {"constraint": 0, "decision": 1, "goal": 2, "open_question": 3, "hypothesis": 4}
        ranked = sorted(
            rows,
            key=lambda row: (
                -_relevance(query_text, query_tokens, str(row["content"])),
                type_rank[str(row["card_type"])],
                -int(row["last_turn_order"]),
                str(row["card_id"]),
            ),
        )
        cards: list[JsonObject] = []
        encoded_chars = 0
        for row in ranked:
            card = _public_card(row)
            size = len(str(card["content"]))
            if cards and encoded_chars + size > MAX_CONTEXT_CHARS:
                break
            cards.append(card)
            encoded_chars += size
            if len(cards) >= bounded_limit:
                break
        return {"cards": cards, "total_active": len(rows), "pending": pending}

    def apply_user_action(self, *, research_scope_id: str, action: JsonObject) -> JsonObject:
        _scope(research_scope_id)
        if not isinstance(action, dict) or set(action) != {"action", "target_card_id", "type", "content"}:
            raise ResearchContextError("research_context_actions_invalid")
        candidate = {**action, "basis_request_ids": ["manual-placeholder"]}
        checked = _actions([candidate])[0]
        now = datetime.now(tz=UTC)
        with _WRITE_LOCK, closing(_connect(self.path)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                turn_order = int(connection.execute("SELECT COALESCE(MAX(turn_order),0)+1 FROM context_turns").fetchone()[0])
                request_id = f"manual-{secrets.token_hex(12)}"
                digest = _sha256(_json(checked))
                connection.execute(
                    "INSERT INTO context_turns "
                    "(turn_order,request_id,research_scope_id,chat_mode,request_text,request_sha256,status,created_at,updated_at) "
                    "VALUES(?,?,?,'history','',?,'complete',?,?)",
                    (turn_order, request_id, research_scope_id, digest, _timestamp(now), _timestamp(now)),
                )
                checked["basis_request_ids"] = [request_id]
                changed = _apply_action(connection, research_scope_id, turn_order, secrets.token_hex(16), 0, checked, now, authority="user_explicit")
                connection.commit()
                return {"changed": changed, "context": self.context(research_scope_id=research_scope_id, query="")}
            except sqlite3.Error:
                connection.rollback()
                raise ResearchContextError("research_context_write_failed") from None

    def recover_claims(self) -> int:
        if not self.path.exists():
            return 0
        with _WRITE_LOCK, closing(_connect(self.path)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                count = _recover_expired(connection, datetime.now(tz=UTC), force=True)
                connection.commit()
                return count
            except sqlite3.Error:
                connection.rollback()
                raise ResearchContextError("research_context_write_failed") from None

    def has_claimed(self, *, live_only: bool = False) -> bool:
        if not self.path.exists():
            return False
        try:
            with closing(sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True, timeout=1.0)) as connection:
                return connection.execute(
                    "SELECT 1 FROM context_turns WHERE status='claimed' AND lease_expires_at>? LIMIT 1",
                    (_timestamp() if live_only else "",),
                ).fetchone() is not None
        except sqlite3.Error:
            raise ResearchContextError("research_context_write_failed") from None

    def has_pending(self, *, research_scope_id: str) -> bool:
        _scope(research_scope_id)
        if not self.path.exists():
            return False
        try:
            with closing(sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True, timeout=1.0)) as connection:
                return connection.execute(
                    "SELECT 1 FROM context_turns WHERE status='pending' AND research_scope_id=? LIMIT 1",
                    (research_scope_id,),
                ).fetchone() is not None
        except sqlite3.Error:
            raise ResearchContextError("research_context_write_failed") from None


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.executescript(_SCHEMA)
    version = connection.execute("SELECT value FROM context_meta WHERE key='schema_version'").fetchone()
    if version is None:
        connection.execute("INSERT INTO context_meta VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
        connection.commit()
    elif str(version[0]) != str(SCHEMA_VERSION):
        connection.close()
        raise ResearchContextError("research_context_schema_unsupported")
    return connection


def _recover_expired(connection: sqlite3.Connection, now: datetime, *, force: bool = False) -> int:
    rows = list(connection.execute("SELECT DISTINCT claim_id FROM context_turns WHERE status='claimed'"))
    recovered = 0
    for row in rows:
        claim_id = str(row[0])
        claimed = list(connection.execute("SELECT * FROM context_turns WHERE status='claimed' AND claim_id=?", (claim_id,)))
        if not claimed or (not force and all(_parse_time(str(item["lease_expires_at"])) > now for item in claimed)):
            continue
        failures = max(int(item["failure_count"]) for item in claimed) + 1
        terminal = failures >= MAX_ATTEMPTS
        connection.execute(
            "UPDATE context_turns SET status=?,request_text=CASE WHEN ? THEN '' ELSE request_text END,"
            "failure_count=?,claim_id=NULL,worker=NULL,lease_expires_at=NULL,updated_at=? "
            "WHERE status='claimed' AND claim_id=?",
            ("failed" if terminal else "pending", terminal, failures, _timestamp(now), claim_id),
        )
        recovered += len(claimed)
    return recovered


def _fail_or_retry(connection: sqlite3.Connection, claim_id: str, error_code: str, now: datetime) -> str:
    rows = list(connection.execute("SELECT failure_count FROM context_turns WHERE status='claimed' AND claim_id=?", (claim_id,)))
    failures = max(int(row[0]) for row in rows) + 1
    terminal = failures >= MAX_ATTEMPTS
    connection.execute(
        "UPDATE context_turns SET status=?,request_text=CASE WHEN ? THEN '' ELSE request_text END,"
        "failure_count=?,claim_id=NULL,worker=NULL,lease_expires_at=NULL,updated_at=? "
        "WHERE status='claimed' AND claim_id=?",
        ("failed" if terminal else "pending", terminal, failures, _timestamp(now), claim_id),
    )
    connection.execute("INSERT OR REPLACE INTO context_meta VALUES('last_error_code',?)", (error_code,))
    return "failed" if terminal else "pending"


def _apply_action(
    connection: sqlite3.Connection,
    scope_id: str,
    turn_order: int,
    claim_id: str,
    index: int,
    action: JsonObject,
    now: datetime,
    *,
    authority: str = "agent_reviewed",
) -> bool:
    operation = str(action["action"])
    target_id = str(action["target_card_id"])
    card_type = str(action["type"])
    content = str(action["content"])
    target = connection.execute(
        "SELECT * FROM context_cards WHERE card_id=? AND research_scope_id=?",
        (target_id, scope_id),
    ).fetchone() if target_id else None
    if target_id and target is None:
        raise ResearchContextError("research_context_action_target_invalid")
    if target is not None and turn_order < int(target["last_turn_order"]):
        _event(connection, scope_id, target_id, "stale", turn_order, claim_id, index, action, now)
        return False
    if operation in {"resolve", "dismiss"}:
        if target is None:
            raise ResearchContextError("research_context_action_target_invalid")
        status = "resolved" if operation == "resolve" else "dismissed"
        connection.execute(
            "UPDATE context_cards SET status=?,version=version+1,last_turn_order=?,updated_at=? WHERE card_id=?",
            (status, turn_order, _timestamp(now), target_id),
        )
        _event(connection, scope_id, target_id, operation, turn_order, claim_id, index, action, now)
        connection.executemany("INSERT OR IGNORE INTO context_card_basis VALUES(?,?)", ((target_id, request_id) for request_id in action["basis_request_ids"]))
        return True
    card_id = _card_id(scope_id, card_type, content)
    inherited_basis = [str(row[0]) for row in connection.execute("SELECT request_id FROM context_card_basis WHERE card_id=?", (target_id,))] if target is not None else []
    if target is not None and target_id != card_id:
        connection.execute(
            "UPDATE context_cards SET status='superseded',version=version+1,last_turn_order=?,updated_at=? WHERE card_id=?",
            (turn_order, _timestamp(now), target_id),
        )
    existing = connection.execute("SELECT * FROM context_cards WHERE card_id=?", (card_id,)).fetchone()
    if existing is None:
        connection.execute(
            "INSERT INTO context_cards VALUES(?,?,?,?,?,'active',1,?,?,?)",
            (card_id, scope_id, card_type, authority, content, turn_order, _timestamp(now), _timestamp(now)),
        )
    elif turn_order >= int(existing["last_turn_order"]):
        connection.execute(
            "UPDATE context_cards SET authority=?,status='active',version=version+1,last_turn_order=?,updated_at=? WHERE card_id=?",
            ("user_explicit" if authority == "user_explicit" else str(existing["authority"]), turn_order, _timestamp(now), card_id),
        )
    else:
        _event(connection, scope_id, card_id, "stale", turn_order, claim_id, index, action, now)
        return False
    _event(connection, scope_id, card_id, "upsert", turn_order, claim_id, index, action, now)
    connection.executemany(
        "INSERT OR IGNORE INTO context_card_basis VALUES(?,?)",
        ((card_id, request_id) for request_id in {*inherited_basis, *action["basis_request_ids"]}),
    )
    return True


def _event(connection: sqlite3.Connection, scope_id: str, card_id: str, action: str, turn_order: int, claim_id: str, index: int, payload: JsonObject, now: datetime) -> None:
    payload_digest = _sha256(_json(payload))
    event_id = _sha256(f"{claim_id}\0{index}\0{payload_digest}")
    connection.execute(
        "INSERT OR IGNORE INTO context_events "
        "(event_id,research_scope_id,card_id,action,turn_order,payload_sha256,created_at) VALUES(?,?,?,?,?,?,?)",
        (event_id, scope_id, card_id, action, turn_order, payload_digest, _timestamp(now)),
    )


def _actions(values: list[JsonObject]) -> list[JsonObject]:
    if not isinstance(values, list) or len(values) > MAX_ACTIONS:
        raise ResearchContextError("research_context_actions_invalid")
    checked: list[JsonObject] = []
    for value in values:
        if not isinstance(value, dict) or set(value) != {"action", "target_card_id", "type", "content", "basis_request_ids"}:
            raise ResearchContextError("research_context_actions_invalid")
        action = value.get("action")
        target = value.get("target_card_id")
        card_type = value.get("type")
        content = value.get("content")
        basis = value.get("basis_request_ids")
        if (
            action not in ACTION_TYPES
            or not isinstance(target, str)
            or (target and CARD_ID_RE.fullmatch(target) is None)
            or card_type not in CARD_TYPES
            or not isinstance(content, str)
            or not isinstance(basis, list)
            or not 1 <= len(basis) <= MAX_CLAIM_TURNS
            or len(set(basis)) != len(basis)
            or any(not isinstance(item, str) or REQUEST_ID_RE.fullmatch(item) is None for item in basis)
            or (action != "upsert" and not target)
        ):
            raise ResearchContextError("research_context_actions_invalid")
        normalized = _text(content, MAX_CARD_CHARS, "research_context_actions_invalid")
        checked.append({
            "action": action,
            "target_card_id": target,
            "type": card_type,
            "content": normalized,
            "basis_request_ids": list(basis),
        })
    return checked


def _public_card(row: sqlite3.Row) -> JsonObject:
    return {
        "card_id": str(row["card_id"]),
        "type": str(row["card_type"]),
        "authority": str(row["authority"]),
        "content": str(row["content"]),
        "status": str(row["status"]),
        "version": int(row["version"]),
        "updated_at": str(row["updated_at"]),
        "non_factual_context": True,
        "not_citable": True,
    }


def _relevance(query: str, query_tokens: set[str], content: str) -> int:
    lowered = content.casefold()
    score = 20 if query and query.casefold() in lowered else 0
    score += 4 * len(query_tokens.intersection(_tokens(content)))
    return score


def _tokens(value: str) -> set[str]:
    return {token.casefold() for token in TOKEN_RE.findall(value)}


def _card_id(scope_id: str, card_type: str, content: str) -> str:
    digest = _sha256("\0".join((scope_id, card_type, content)))
    return f"rc-{digest[:24]}"


def _text(value: str, maximum: int, code: str) -> str:
    if not isinstance(value, str):
        raise ResearchContextError(code)
    text = " ".join(scrub_sensitive_text(value).split()).strip()
    if not text or len(text) > maximum or PRIVATE_RE.search(text):
        raise ResearchContextError(code)
    return text


def _scope(value: str) -> None:
    if SCOPE_ID_RE.fullmatch(value) is None:
        raise ResearchContextError("research_context_scope_invalid")


def _claim_id(value: str) -> None:
    if CLAIM_ID_RE.fullmatch(value) is None:
        raise ResearchContextError("research_context_claim_invalid")


def _timestamp(value: datetime | None = None) -> str:
    instant = (value or datetime.now(tz=UTC)).astimezone(UTC).replace(microsecond=0)
    return instant.isoformat().replace("+00:00", "Z")


def _parse_time(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ResearchContextError("research_context_artifact_invalid") from None


def _json(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


__all__ = ["ResearchContextError", "ResearchContextStore"]
