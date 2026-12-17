from __future__ import annotations
# noqa: SIZE_OK — one stdlib durable-queue boundary owns validation and atomic persistence.

import hashlib
import json
import re
import secrets
import threading
from copy import deepcopy
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final, Literal

from paper_agent.models import JsonObject, JsonValue, scrub_sensitive_text
from paper_agent.storage import atomic_write_bytes, validate_source_id

JobKind = Literal["source_baseline", "evidence_interaction", "source_coverage", "relation_reconcile"]

HISTORY_JOB_SCHEMA: Final = 1
HISTORY_JOB_LEASE_SECONDS: Final = 2 * 60
HISTORY_JOB_LEASE_RENEW_SECONDS: Final = HISTORY_JOB_LEASE_SECONDS // 2
MAX_HISTORY_JOB_ATTEMPTS: Final = 3
HISTORY_RETRY_BACKOFF_SECONDS: Final = (5, 30)
MAX_HISTORY_JOBS: Final = 2_048
MAX_TERMINAL_JOBS: Final = 512
MAX_BASELINE_RECEIPTS: Final = 500
MAX_RECONCILIATION_RECEIPTS: Final = 500
MAX_DISCOVERY_CONTEXT: Final = 2_000
MAX_JOB_EVIDENCE_IDS: Final = 192
MAX_RELATION_REVIEW_NODES: Final = 8
MAX_RELATION_PROPOSALS: Final = 32
MAX_RELATION_FRONTIER_PEERS: Final = 8
MAX_RELATION_EXHAUSTIVE_PEERS: Final = 500
MAX_CONSECUTIVE_FRONTIER_CLAIMS: Final = 4
MAX_COVERAGE_UNITS: Final = 4_096
TRANSIENT_WORKER_ERRORS: Final = frozenset({
    "history_worker_lease_expired",
    "pi_child_provider_unavailable",
    "pi_child_submission_missing",
})
TRANSIENT_COVERAGE_ERRORS: Final = TRANSIENT_WORKER_ERRORS | frozenset({
    "history_authority_transition_invalid",
    "history_database_locked",
    "history_evidence_incomplete",
    "history_graph_unavailable",
    "history_knowledge_node_unknown",
    "history_lens_stale",
    "history_projection_stale",
})
TRANSIENT_RECONCILIATION_ERRORS: Final = TRANSIENT_WORKER_ERRORS | frozenset({
    "history_authority_transition_invalid",
    "history_checkpoint_claim_invalid",
    "history_checkpoint_commit_conflict",
    "history_database_locked",
    "history_database_unavailable",
    "history_graph_unavailable",
    "history_job_generation_stale",
    "history_lens_stale",
    "history_projection_stale",
})
_ID_RE: Final = re.compile(r"^[A-Za-z0-9._:-]{1,160}$")
_SHA256_RE: Final = re.compile(r"^[0-9a-f]{64}$")
_EVIDENCE_ID_RE: Final = re.compile(
    r"^(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}$",
    re.IGNORECASE,
)
_ERROR_RE: Final = re.compile(r"^[a-z][a-z0-9_]{0,79}$")
_JOB_ID_RE: Final = re.compile(r"^hj-[0-9a-f]{24}$")
_PROPOSAL_ID_RE: Final = re.compile(r"^hr-[0-9a-f]{24}$")
_NODE_ID_RE: Final = re.compile(r"^kg-[0-9a-f]{16}$")
_SCOUT_CURSOR_RE: Final = re.compile(r"^kg-[0-9a-f]{16}\|kg-[0-9a-f]{16}$")
_CLAIM_ID_RE: Final = re.compile(r"^[0-9a-f]{32}$")
_TIMESTAMP_RE: Final = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_JOB_FIELDS: Final = frozenset({
    "job_id", "kind", "source_id", "source_fingerprint", "artifact_generation",
    "parser_version", "shard", "request_id", "discovery_context", "evidence_ids", "node_ids",
    "status", "attempt_count", "failure_count", "created_at", "updated_at",
    "claim_id", "worker", "lease_expires_at", "last_error_code", "error_code", "receipt",
    "relation_progress", "relation_restart_requested", "fairness_slice",
    "relation_input_epoch", "relation_universe_digest", "relation_peer_count",
    "relation_priority_at",
    "coverage_plan_digest", "coverage_total_units",
})
_RECEIPT_FIELDS: Final = frozenset({
    "duration_ms", "node_count", "edge_count", "candidate_count", "merge_count",
    "baseline_complete", "compile_mode", "relation_proposal",
    "represented_count", "redundant_count", "irrelevant_count", "unresolved_count",
})
_RECEIPT_COUNTER_FIELDS: Final = frozenset({
    "duration_ms", "node_count", "edge_count", "candidate_count", "merge_count",
    "represented_count", "redundant_count", "irrelevant_count", "unresolved_count",
})
_RELATION_OUTCOME_FIELDS: Final = frozenset({
    "candidate_count", "proposed_relation_count", "already_supported_count",
    "existing_relation_count", "same_entity_count", "confirmed_distinct_count",
    "evidence_gap_count", "reviewer_rejected_count", "recovery_attempt_count",
    "recovery_selected_count",
})
_RELATION_ACTION_STATES: Final = frozenset({
    "awaiting_user", "applying", "applied", "rejected", "stale",
})
_RELATION_OUTCOME_STATES: Final = frozenset({
    "already_linked", "same_entity", "confirmed_distinct", "evidence_gap",
    "review_rejected", "no_candidates",
})
_RELATION_PROGRESS_FIELDS: Final = frozenset({
    "peer_cursor", "peer_source_id", "scout_cursor",
    "frontier_peer_ids", "frontier_index", "peer_phase",
    "frontier_exhaustive",
    "graph_revision", "duration_ms", "candidate_count", "merge_count", "edge_count",
    "completed_peer_count",
})
_EXACT_RELATION_FIELDS: Final = frozenset({
    "relation_input_epoch", "relation_universe_digest", "relation_peer_count",
})
_MAX_PERSISTED_COUNTER: Final = 1_000_000_000
_WRITE_LOCK: Final = threading.RLock()


@dataclass(frozen=True, slots=True)
class HistoryJobInput:
    source_id: str
    source_fingerprint: str
    artifact_generation: str
    parser_version: str
    kind: JobKind
    shard: int
    request_id: str = ""
    discovery_context: str = ""
    evidence_ids: tuple[str, ...] = ()
    node_ids: tuple[str, ...] = ()
    relation_input_epoch: int | None = None
    relation_universe_digest: str = ""
    relation_peer_count: int | None = None
    relation_priority_at: str = ""
    relation_peer_source_ids: tuple[str, ...] = ()
    relation_changed_peer_source_ids: tuple[str, ...] = ()
    relation_trigger_changed: bool = False
    coverage_plan_digest: str = ""
    coverage_total_units: int | None = None


@dataclass(frozen=True, slots=True)
class HistoryJobError(ValueError):
    code: str

    def __str__(self) -> str:
        return self.code


class HistoryEnrichmentQueue:
    """Persist one serialized, restart-safe History enrichment stream."""

    __slots__ = ("path", "_cached_signature", "_cached_state")

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._cached_signature: tuple[int, int, int, int] | None = None
        self._cached_state: JsonObject | None = None

    def enqueue(
        self,
        value: HistoryJobInput,
        *,
        reactivate_terminal_baseline: bool = False,
        reactivate_terminal_reconciliation: bool = False,
        reactivate_transient_coverage: bool = False,
        reactivate_transient_reconciliation: bool = False,
    ) -> str:
        return self.enqueue_many(
            [value],
            reactivate_terminal_baseline=reactivate_terminal_baseline,
            reactivate_terminal_reconciliation=reactivate_terminal_reconciliation,
            reactivate_transient_coverage=reactivate_transient_coverage,
            reactivate_transient_reconciliation=reactivate_transient_reconciliation,
        )[0]

    def enqueue_many(
        self,
        values: list[HistoryJobInput],
        *,
        reactivate_terminal_baseline: bool = False,
        reactivate_terminal_reconciliation: bool = False,
        reactivate_transient_coverage: bool = False,
        reactivate_transient_reconciliation: bool = False,
    ) -> list[str]:
        checked_values = [_checked_input(value) for value in values]
        if not checked_values:
            return []
        with _WRITE_LOCK:
            state = self._load()
            jobs = _jobs(state)
            result: list[str] = []
            changed = False
            for checked in checked_values:
                exact_source_jobs: list[JsonObject] = []
                changed = bool(_stale_relation_proposals(
                    jobs,
                    checked.source_id,
                    keep_generation=checked.artifact_generation,
                )) or changed
                if _exact_input(checked):
                    for item in jobs:
                        if (
                            item.get("kind") == "relation_reconcile"
                            and not item.get("request_id")
                            and not _exact_job(item)
                            and item.get("source_id") == checked.source_id
                            and item.get("artifact_generation") == checked.artifact_generation
                            and item.get("status") in {"pending", "claimed", "paused", "failed"}
                        ):
                            _supersede_exact(item)
                            changed = True
                    exact_source_jobs = [
                        item for item in jobs
                        if _exact_job(item) and item.get("source_id") == checked.source_id
                    ]
                    if exact_source_jobs:
                        latest_epoch = max(int(item["relation_input_epoch"]) for item in exact_source_jobs)
                        if latest_epoch > int(checked.relation_input_epoch):
                            latest = max(
                                (item for item in exact_source_jobs if item["relation_input_epoch"] == latest_epoch),
                                key=lambda item: (str(item.get("updated_at") or ""), str(item["job_id"])),
                            )
                            result.append(str(latest["job_id"]))
                            continue
                        same_epoch = [
                            item for item in exact_source_jobs
                            if item["relation_input_epoch"] == checked.relation_input_epoch
                        ]
                        if any(
                            item.get("relation_universe_digest") != checked.relation_universe_digest
                            or item.get("relation_peer_count") != checked.relation_peer_count
                            or item.get("source_fingerprint") != checked.source_fingerprint
                            or item.get("artifact_generation") != checked.artifact_generation
                            or item.get("parser_version") != checked.parser_version
                            for item in same_epoch
                        ):
                            raise HistoryJobError("history_relation_identity_conflict")
                job_id = _job_id(checked)
                result.append(job_id)
                existing = next((item for item in jobs if item.get("job_id") == job_id), None)
                if existing is not None:
                    if (
                        _exact_input(checked)
                        and checked.relation_priority_at
                        and existing.get("relation_priority_at") != checked.relation_priority_at
                    ):
                        existing["relation_priority_at"] = checked.relation_priority_at
                        changed = True
                    if (
                        reactivate_terminal_baseline
                        and checked.kind == "source_baseline"
                        and existing.get("status") in {"failed", "superseded"}
                    ):
                        _release(existing)
                        existing["failure_count"] = 0
                        existing.pop("last_error_code", None)
                        existing.pop("error_code", None)
                        existing.pop("receipt", None)
                        changed = True
                    elif (
                        reactivate_transient_coverage
                        and checked.kind == "source_coverage"
                        and existing.get("status") == "failed"
                        and {
                            existing.get("error_code"),
                            existing.get("last_error_code"),
                        } & TRANSIENT_COVERAGE_ERRORS
                    ):
                        _release(existing)
                        existing["failure_count"] = 0
                        existing.pop("last_error_code", None)
                        existing.pop("error_code", None)
                        existing.pop("receipt", None)
                        changed = True
                    elif (
                        reactivate_transient_reconciliation
                        and checked.kind == "relation_reconcile"
                        and not checked.request_id
                        and existing.get("status") == "failed"
                        and {
                            existing.get("error_code"),
                            existing.get("last_error_code"),
                        } & TRANSIENT_RECONCILIATION_ERRORS
                    ):
                        _release(existing)
                        existing["failure_count"] = 0
                        existing.pop("last_error_code", None)
                        existing.pop("error_code", None)
                        existing.pop("receipt", None)
                        changed = True
                    elif (
                        reactivate_terminal_reconciliation
                        and checked.kind == "relation_reconcile"
                        and not checked.request_id
                    ):
                        if _exact_input(checked):
                            if existing.get("status") == "failed":
                                _release(existing)
                                existing["failure_count"] = 0
                                existing.pop("last_error_code", None)
                                existing.pop("error_code", None)
                                changed = True
                        else:
                            existing["relation_restart_requested"] = True
                            existing["updated_at"] = _timestamp()
                            if existing.get("status") != "claimed":
                                _release(existing)
                            changed = True
                    continue
                carried_progress = (
                    _carried_exact_progress(checked, exact_source_jobs)
                    if _exact_input(checked) else None
                )
                if _exact_input(checked):
                    for item in jobs:
                        if (
                            _exact_job(item)
                            and item.get("source_id") == checked.source_id
                            and item.get("job_id") != job_id
                            and item.get("status") in {"pending", "claimed", "paused", "failed"}
                        ):
                            _supersede_exact(item)
                            changed = True
                if checked.kind == "relation_reconcile" and not checked.request_id:
                    for item in jobs:
                        if (
                            item.get("kind") == "relation_reconcile"
                            and not item.get("request_id")
                            and item.get("source_id") == checked.source_id
                            and item.get("artifact_generation") == checked.artifact_generation
                            and isinstance(item.get("shard"), int)
                            and int(item["shard"]) < checked.shard
                            and item.get("status") in {"pending", "claimed", "paused"}
                            and not _exact_input(checked)
                        ):
                            _settle(item, "superseded")
                            changed = True
                now = _timestamp()
                persisted: JsonObject = {
                    "job_id": job_id,
                    "kind": checked.kind,
                    "source_id": checked.source_id,
                    "source_fingerprint": checked.source_fingerprint,
                    "artifact_generation": checked.artifact_generation,
                    "parser_version": checked.parser_version,
                    "shard": checked.shard,
                    "request_id": checked.request_id,
                    "discovery_context": scrub_sensitive_text(checked.discovery_context)[:MAX_DISCOVERY_CONTEXT],
                    "evidence_ids": list(checked.evidence_ids),
                    "node_ids": list(checked.node_ids),
                    "status": "pending",
                    "attempt_count": 0,
                    "failure_count": 0,
                    "created_at": now,
                    "updated_at": now,
                }
                if checked.kind == "source_coverage":
                    persisted.update({
                        "coverage_plan_digest": checked.coverage_plan_digest,
                        "coverage_total_units": checked.coverage_total_units,
                    })
                if _exact_input(checked):
                    persisted.update({
                        "relation_input_epoch": checked.relation_input_epoch,
                        "relation_universe_digest": checked.relation_universe_digest,
                        "relation_peer_count": checked.relation_peer_count,
                        "relation_priority_at": checked.relation_priority_at,
                    })
                    if carried_progress is not None:
                        persisted["relation_progress"] = carried_progress
                jobs.append(persisted)
                changed = True
            before_trim = len(jobs)
            _trim(jobs)
            if changed or len(jobs) != before_trim:
                self._commit(state)
        return result

    def baseline_status(self, source_id: str, artifact_generation: str) -> str:
        validate_source_id(source_id)
        if not _ID_RE.fullmatch(artifact_generation):
            raise HistoryJobError("history_job_input_invalid")
        matched = [
            str(item.get("status") or "")
            for item in _jobs(self._load())
            if item.get("kind") == "source_baseline"
            and item.get("source_id") == source_id
            and item.get("artifact_generation") == artifact_generation
        ]
        for status in ("claimed", "pending", "paused", "failed", "complete", "superseded"):
            if status in matched:
                return status
        return ""

    def baseline_outcomes(self) -> dict[tuple[str, str], tuple[str, str]]:
        statuses: dict[tuple[str, str], set[str]] = {}
        failures: dict[tuple[str, str], str] = {}
        for item in _jobs(self._load()):
            if item.get("kind") != "source_baseline":
                continue
            key = (str(item["source_id"]), str(item["artifact_generation"]))
            status = str(item.get("status") or "")
            statuses.setdefault(key, set()).add(status)
            error_code = item.get("error_code")
            if status == "failed" and isinstance(error_code, str) and _ERROR_RE.fullmatch(error_code):
                failures[key] = error_code
        priority = ("claimed", "pending", "paused", "failed", "complete", "superseded")
        return {
            key: (next((status for status in priority if status in matched), ""), failures.get(key, ""))
            for key, matched in statuses.items()
        }

    def pending_baselines(self) -> list[tuple[str, str]]:
        state = self._load_shared()
        jobs = _jobs(state)
        pending = sorted(
            (
                item for item in jobs
                if item.get("kind") == "source_baseline" and item.get("status") == "pending"
            ),
            key=lambda item: (
                _effective_job_rank(item, jobs),
                int(item.get("shard") or 0),
                str(item.get("created_at") or ""),
                str(item.get("job_id") or ""),
            ),
        )
        return list(dict.fromkeys(
            (str(item["source_id"]), str(item["artifact_generation"]))
            for item in pending
        ))

    def has_urgent_work(
        self,
        eligible: Callable[[JsonObject], bool] | None = None,
    ) -> bool:
        """Keep answer-derived and source-registration work ahead of optional memory consolidation."""
        return any(
            item.get("status") in {"pending", "claimed"}
            and (
                item.get("kind") in {"evidence_interaction", "source_baseline"}
                or bool(item.get("request_id"))
            )
            and (eligible is None or eligible(dict(item)))
            for item in _jobs(self._load())
        )

    def _dispatch_snapshot(self, instant: datetime) -> JsonObject:
        with _WRITE_LOCK:
            state = self._load_shared()
            jobs = state["jobs"]
            if any(item["status"] == "claimed" and _lease_expired(item, instant) for item in jobs):
                state = deepcopy(state)
                for item in state["jobs"]:
                    if item["status"] == "claimed" and _lease_expired(item, instant):
                        _expire_claim(item, now=instant)
                self._commit(state)
            # Published cache snapshots are immutable. All writes operate on a copy.
            return state

    def ready_items(self, *, now: datetime | None = None) -> list[JsonObject]:
        instant = _utc(now)
        state = self._dispatch_snapshot(instant)
        return [deepcopy(item) for item in state["jobs"] if _dispatchable(item, instant, state)]

    def dispatch_status(
        self,
        eligible: Callable[[JsonObject], bool],
        *,
        now: datetime | None = None,
    ) -> JsonObject:
        """Check source eligibility outside the queue lock to preserve lock order."""
        instant = _utc(now)
        state = self._dispatch_snapshot(instant)
        jobs = state["jobs"]
        active = next((item for item in jobs if item["status"] == "claimed"), None)
        ready = {"urgent": False, "routine": False}
        for item in jobs:
            lane = "routine" if _background_job(item) else "urgent"
            if not ready[lane] and _dispatchable(item, instant, state) and eligible(deepcopy(item)):
                ready[lane] = True
                if all(ready.values()):
                    break
        return {
            **ready,
            "active": active is not None,
            "provider_active": _provider_active(state, active),
            "cooperative_routine": _cooperative_routine(state, active),
            "last_owner_turn": state.get("last_owner_turn", ""),
        }

    def has_live_claim(self, *, now: datetime | None = None) -> bool:
        """Read-only restart check. Recovery and retry accounting belong to the queue."""
        instant = _utc(now)
        with _WRITE_LOCK:
            return any(item["status"] == "claimed" and not _lease_expired(item, instant)
                       for item in self._load_shared()["jobs"])

    def provider_active(self, *, now: datetime | None = None) -> bool:
        """Check only the live provider reservation when claiming foreground work."""
        instant = _utc(now)
        with _WRITE_LOCK:
            state = self._load_shared()
            active = next((item for item in state["jobs"]
                           if item.get("status") == "claimed" and not _lease_expired(item, instant)), None)
            return _provider_active(state, active)

    def provider_guarded(self, job_id: str, claim_id: str, *, now: datetime | None = None) -> bool:
        with _WRITE_LOCK:
            state = self._load_shared()
            job = _claimed_job(state, job_id, claim_id, _utc(now))
            return _provider_guarded(state, job)

    def cooperative_routine_active(self, *, now: datetime | None = None) -> bool:
        state = self._dispatch_snapshot(_utc(now))
        active = next((item for item in state["jobs"] if item["status"] == "claimed"), None)
        return _cooperative_routine(state, active)

    def relation_provider_matches(
        self, job_id: str, claim_id: str, checkpoint_id: str, *, now: datetime | None = None,
    ) -> bool:
        """Check the live reservation before accepting new bytes for this checkpoint."""
        with _WRITE_LOCK:
            state = self._load_shared()
            _claimed_job(state, job_id, claim_id, _utc(now))
            provider = state.get("relation_provider")
            return bool(isinstance(checkpoint_id, str) and _SHA256_RE.fullmatch(checkpoint_id)
                        and isinstance(provider, dict) and provider.get("job_id") == job_id
                        and provider.get("claim_id") == claim_id and provider.get("checkpoint_id") == checkpoint_id)

    def admit_provider_stream(
        self, job_id: str, claim_id: str, call_id: str, ordinal: int, *,
        allow_first: bool, allow_next: bool, owner_turn: str | None = None,
        now: datetime | None = None,
    ) -> str:
        """Admit each successive provider stream once. Replays cannot release a live slot."""
        if (type(ordinal) is not int or not 1 <= ordinal <= _MAX_PERSISTED_COUNTER
                or not isinstance(call_id, str) or not _SHA256_RE.fullmatch(call_id)
                or (owner_turn is not None and not _valid_owner_turn(owner_turn))):
            return "invalid"
        with _WRITE_LOCK:
            state = self._load_shared()
            job = _claimed_job(state, job_id, claim_id, _utc(now))
            if not _provider_guarded(state, job):
                return "invalid"
            record = state.get("relation_provider")
            if not isinstance(record, dict) or (record["job_id"], record["claim_id"]) != (job_id, claim_id):
                record = {"job_id": job_id, "claim_id": claim_id, "served": 0,
                          "checkpoint_id": "", "last_ack": ""}
            current = record["checkpoint_id"] or record.get("paused_id")
            if ((current and current != call_id)
                    or call_id == record["last_ack"] or call_id in record.get("closed", [])
                    or ordinal != (record.get("ordinal", 0) + 1 if current else 1)):
                return "invalid"
            grant = ((allow_next if record["served"] else allow_first) is True
                     and not (state.get("background_paused") is True and _background_job(job)))
            if not grant and record.get("paused_id") == call_id:
                return "wait"
            state = deepcopy(state)
            updated = dict(record)
            if grant:
                updated.pop("paused_id", None)
                updated.update(checkpoint_id=call_id, ordinal=ordinal, served=record["served"] + 1)
                if owner_turn is not None and _background_job(job):
                    state["last_owner_turn"] = owner_turn
            else:
                # The prior stream has returned. Persist the next stream's
                # identity while releasing capacity for other work.
                updated.update(checkpoint_id="", paused_id=call_id, ordinal=ordinal - 1)
            state["relation_provider"] = updated
            self._commit(state)
            return "granted" if grant else "wait"

    def end_relation_provider(
        self, job_id: str, claim_id: str, checkpoint_id: str, *, now: datetime | None = None,
    ) -> bool:
        """Only the matching acknowledged result can release this call."""
        if not isinstance(checkpoint_id, str) or not _SHA256_RE.fullmatch(checkpoint_id):
            raise HistoryJobError("history_checkpoint_request_invalid")
        with _WRITE_LOCK:
            state = self._load()
            _claimed_job(state, job_id, claim_id, _utc(now))
            provider = state.get("relation_provider")
            if not isinstance(provider, dict) or (provider["job_id"], provider["claim_id"]) != (job_id, claim_id):
                return False
            if checkpoint_id == provider["last_ack"] or checkpoint_id in provider.get("closed", []):
                return True
            if checkpoint_id not in {provider["checkpoint_id"], provider.get("paused_id")}:
                return False
            if "ordinal" in provider:
                provider.setdefault("closed", []).append(checkpoint_id)
            provider.pop("paused_id", None)
            provider.update(checkpoint_id="", last_ack=checkpoint_id)
            self._commit(state)
            return True

    def claim(
        self,
        worker: str,
        eligible: Callable[[JsonObject], bool],
        *,
        now: datetime | None = None,
        owner_turn: str | None = None,
        provider_protocol: bool = False,
    ) -> JsonObject | None:
        if owner_turn is not None and not _valid_owner_turn(owner_turn):
            raise HistoryJobError("history_job_owner_turn_invalid")
        if not _ID_RE.fullmatch(worker) or scrub_sensitive_text(worker) != worker:
            raise HistoryJobError("history_job_worker_invalid")
        instant = _utc(now)
        with _WRITE_LOCK:
            state = self._load()
            jobs = _jobs(state)
            expired_claim = False
            for item in jobs:
                if item.get("status") == "claimed" and _lease_expired(item, instant):
                    _expire_claim(item, now=instant)
                    expired_claim = True
            if any(item.get("status") == "claimed" for item in jobs):
                if expired_claim:
                    self._commit(state)
                return None
            candidates = [
                item for item in jobs
                if _dispatchable(item, instant, state) and eligible(dict(item))
            ]
            if not candidates:
                if expired_claim:
                    self._commit(state)
                return None
            interactions = [item for item in candidates if item.get("kind") == "evidence_interaction"]
            baselines = [item for item in candidates if item.get("kind") == "source_baseline"]
            if (
                interactions
                and baselines
                and state.get("last_urgent_kind") == "evidence_interaction"
            ):
                item = min(baselines, key=_oldest_job_key)
            else:
                item = None
            rank = min(_effective_job_rank(item, jobs) for item in candidates)
            priority = rank[0]
            priority_candidates = [
                item for item in candidates if _effective_job_rank(item, jobs) == rank
            ]
            fairness_slice = False
            if item is not None:
                pass
            elif priority == 2:
                manual = [item for item in priority_candidates if item.get("request_id")]
                automatic = [item for item in priority_candidates if not item.get("request_id")]
                background = [item for item in candidates if _job_priority(item) in {3, 4}]
                if manual:
                    item = min(manual, key=_oldest_job_key)
                elif background and int(state.get("frontier_streak") or 0) >= MAX_CONSECUTIVE_FRONTIER_CLAIMS:
                    item = min(background, key=lambda candidate: (_job_priority(candidate), *_oldest_job_key(candidate)))
                    fairness_slice = True
                else:
                    item = max(
                        automatic,
                        key=lambda candidate: (
                            int(candidate.get("failure_count") or 0) > 0,
                            str(candidate.get("created_at") or ""),
                            str(candidate.get("job_id") or ""),
                        ),
                    )
            elif priority == 3:
                item = min(priority_candidates, key=_oldest_job_key)
            else:
                item = min(
                    priority_candidates,
                    key=lambda candidate: (
                        int(candidate.get("shard") or 0),
                        str(candidate.get("created_at") or ""),
                        str(candidate.get("job_id") or ""),
                    ),
                )
            if fairness_slice or item.get("kind") == "source_coverage":
                state["frontier_streak"] = 0
            elif item.get("kind") == "relation_reconcile" and not item.get("request_id"):
                if _job_priority(item) == 4:
                    state["frontier_streak"] = 0
                else:
                    state["frontier_streak"] = min(
                        MAX_CONSECUTIVE_FRONTIER_CLAIMS,
                        int(state.get("frontier_streak") or 0) + 1,
                    )
            if item.get("kind") in {"evidence_interaction", "source_baseline"}:
                state["last_urgent_kind"] = item["kind"]
            claim_id = secrets.token_hex(16)
            item.update({
                "status": "claimed",
                "claim_id": claim_id,
                "worker": worker,
                "attempt_count": int(item.get("attempt_count") or 0) + 1,
                "lease_expires_at": _timestamp(instant + timedelta(seconds=HISTORY_JOB_LEASE_SECONDS)),
                "updated_at": _timestamp(instant),
            })
            if fairness_slice:
                item["fairness_slice"] = True
            if provider_protocol is True:
                state["provider_protocol"] = {"claim_id": claim_id, "job_id": item["job_id"]}
            elif owner_turn is not None and _background_job(item):
                state["last_owner_turn"] = owner_turn
            self._commit(state)
            return dict(item)

    def heartbeat(self, job_id: str, claim_id: str, *, now: datetime | None = None) -> None:
        instant = _utc(now)
        with _WRITE_LOCK:
            state = self._load_shared()
            item = _claimed_job(state, job_id, claim_id, instant)
            expires = _lease_deadline(item)
            if expires is not None and expires - instant > timedelta(
                seconds=HISTORY_JOB_LEASE_RENEW_SECONDS
            ):
                return
            state = deepcopy(state)
            item = _claimed_job(state, job_id, claim_id, instant)
            item["lease_expires_at"] = _timestamp(instant + timedelta(seconds=HISTORY_JOB_LEASE_SECONDS))
            item["updated_at"] = _timestamp(instant)
            self._commit(state)

    def heartbeat_snapshot(
        self,
        job_id: str,
        claim_id: str,
        *,
        now: datetime | None = None,
    ) -> tuple[JsonObject, set[tuple[str, str]], list[JsonObject]]:
        """Renew one claim and return the queue facts needed for its yield decision."""
        instant = _utc(now)
        with _WRITE_LOCK:
            state = self._load_shared()
            current = _claimed_job(state, job_id, claim_id, instant)
            expires = _lease_deadline(current)
            if expires is None or expires - instant <= timedelta(seconds=HISTORY_JOB_LEASE_RENEW_SECONDS):
                state = deepcopy(state)
                current = _claimed_job(state, job_id, claim_id, instant)
                current["lease_expires_at"] = _timestamp(instant + timedelta(seconds=HISTORY_JOB_LEASE_SECONDS))
                current["updated_at"] = _timestamp(instant)
                self._commit(state)
            jobs = _jobs(state)
            completed = {
                (str(item["source_id"]), str(item["artifact_generation"]))
                for item in jobs
                if item.get("kind") == "source_baseline"
                and item.get("status") == "complete"
                and isinstance(item.get("receipt"), dict)
                and item["receipt"].get("baseline_complete") is True
            }
            return (
                dict(current),
                completed,
                [dict(item) for item in _yield_candidates(current, jobs, instant)],
            )

    def should_yield(
        self,
        job_id: str,
        claim_id: str,
        eligible: Callable[[JsonObject], bool],
    ) -> bool:
        with _WRITE_LOCK:
            state = self._load()
            current = _claimed_job(state, job_id, claim_id, datetime.now(tz=UTC))
            jobs = _jobs(state)
            return any(
                eligible(dict(item))
                for item in _yield_candidates(current, jobs, datetime.now(tz=UTC))
            )

    def claimed(self, job_id: str, claim_id: str, *, now: datetime | None = None) -> JsonObject:
        with _WRITE_LOCK:
            return dict(_claimed_job(self._load(), job_id, claim_id, _utc(now)))

    def advance_reconciliation(
        self,
        job_id: str,
        claim_id: str,
        *,
        peer_source_id: str,
        next_scout_cursor: str | None,
        graph_revision: int,
        phase: Literal["frontier", "residual"] = "residual",
        restart_peer: bool = False,
        receipt: JsonObject | None = None,
    ) -> None:
        try:
            validate_source_id(peer_source_id)
        except ValueError:
            raise HistoryJobError("history_reconciliation_progress_invalid") from None
        if (
            isinstance(graph_revision, bool)
            or not isinstance(graph_revision, int)
            or not 0 <= graph_revision <= _MAX_PERSISTED_COUNTER
            or phase not in {"frontier", "residual"}
            or not isinstance(restart_peer, bool)
            or (restart_peer and next_scout_cursor is None)
            or next_scout_cursor is not None and (
                not isinstance(next_scout_cursor, str)
                or (not next_scout_cursor and not restart_peer)
                or (next_scout_cursor and _SCOUT_CURSOR_RE.fullmatch(next_scout_cursor) is None)
            )
        ):
            raise HistoryJobError("history_reconciliation_progress_invalid")
        with _WRITE_LOCK:
            state = self._load()
            item = _claimed_job(state, job_id, claim_id, datetime.now(tz=UTC), allow_expired=True)
            if item.get("relation_restart_requested") is True:
                _release(item)
                self._commit(state)
                return
            progress = _relation_progress(item.get("relation_progress"))
            frontier_ids = progress.get("frontier_peer_ids")
            has_frontier = isinstance(frontier_ids, list)
            frontier_exhaustive = progress.get("frontier_exhaustive") is True
            frontier_position = frontier_ids.index(peer_source_id) if has_frontier and peer_source_id in frontier_ids else -1
            if (
                item.get("kind") != "relation_reconcile"
                or item.get("request_id")
                or peer_source_id == item.get("source_id")
                or (has_frontier and phase == "frontier" and frontier_position < int(progress["frontier_index"]))
                or (
                    _exact_job(item)
                    and has_frontier
                    and phase == "frontier"
                    and frontier_position != int(progress["frontier_index"])
                )
                or (has_frontier and phase == "residual" and peer_source_id in frontier_ids)
                or (frontier_exhaustive and phase != "frontier")
                or (phase == "residual" and peer_source_id <= progress["peer_cursor"])
                or (not has_frontier and phase != "residual")
                or (
                    progress.get("peer_source_id")
                    and progress["peer_source_id"] != peer_source_id
                )
                or (
                    progress.get("peer_source_id")
                    and progress.get("peer_phase", "residual") != phase
                )
                or (
                    not restart_peer
                    and next_scout_cursor is not None
                    and progress.get("peer_source_id") == peer_source_id
                    and next_scout_cursor <= progress["scout_cursor"]
                )
            ):
                raise HistoryJobError("history_reconciliation_progress_invalid")
            _add_relation_receipt(progress, receipt)
            progress["graph_revision"] = graph_revision
            if next_scout_cursor is None:
                if _exact_job(item):
                    completed = int(progress.get("completed_peer_count") or 0) + 1
                    if completed > int(item["relation_peer_count"]):
                        raise HistoryJobError("history_reconciliation_progress_invalid")
                    progress["completed_peer_count"] = completed
                if has_frontier and phase == "frontier":
                    progress["frontier_index"] = frontier_position + 1
                else:
                    progress["peer_cursor"] = peer_source_id
                    if has_frontier:
                        progress["frontier_index"] = len(frontier_ids)
                progress.pop("peer_source_id", None)
                progress.pop("peer_phase", None)
                progress["scout_cursor"] = ""
            else:
                progress["peer_source_id"] = peer_source_id
                if has_frontier:
                    progress["peer_phase"] = phase
                progress["scout_cursor"] = next_scout_cursor
            item["relation_progress"] = progress
            _release(item)
            self._commit(state)

    def initialize_reconciliation_frontier(
        self,
        job_id: str,
        claim_id: str,
        *,
        peer_source_ids: list[str],
        graph_revision: int,
        exhaustive: bool = False,
        receipt: JsonObject | None = None,
    ) -> None:
        if (
            not isinstance(peer_source_ids, list)
            or len(peer_source_ids) > MAX_RELATION_EXHAUSTIVE_PEERS
            or any(not isinstance(source_id, str) for source_id in peer_source_ids)
            or len(set(peer_source_ids)) != len(peer_source_ids)
            or not isinstance(exhaustive, bool)
            or isinstance(graph_revision, bool)
            or not isinstance(graph_revision, int)
            or not 0 <= graph_revision <= _MAX_PERSISTED_COUNTER
        ):
            raise HistoryJobError("history_reconciliation_frontier_invalid")
        try:
            for source_id in peer_source_ids:
                validate_source_id(source_id)
        except (TypeError, ValueError):
            raise HistoryJobError("history_reconciliation_frontier_invalid") from None
        with _WRITE_LOCK:
            state = self._load()
            item = _claimed_job(state, job_id, claim_id, datetime.now(tz=UTC), allow_expired=True)
            if item.get("relation_restart_requested") is True:
                _release(item)
                self._commit(state)
                return
            if (
                item.get("kind") != "relation_reconcile"
                or item.get("request_id")
                or item.get("source_id") in peer_source_ids
                or (exhaustive and not _exact_job(item))
                or (not exhaustive and len(peer_source_ids) > MAX_RELATION_FRONTIER_PEERS)
            ):
                raise HistoryJobError("history_reconciliation_frontier_invalid")
            progress = _relation_progress(item.get("relation_progress"))
            _add_relation_receipt(progress, receipt)
            progress.update({
                "peer_cursor": "",
                "scout_cursor": "",
                "frontier_peer_ids": list(peer_source_ids),
                "frontier_index": 0,
                "graph_revision": graph_revision,
            })
            if _exact_job(item):
                if len(peer_source_ids) > int(item["relation_peer_count"]):
                    raise HistoryJobError("history_reconciliation_frontier_invalid")
                progress["completed_peer_count"] = (
                    int(item["relation_peer_count"]) - len(peer_source_ids)
                    if exhaustive else 0
                )
            if exhaustive:
                progress["frontier_exhaustive"] = True
            else:
                progress.pop("frontier_exhaustive", None)
            progress.pop("peer_source_id", None)
            progress.pop("peer_phase", None)
            item["relation_progress"] = progress
            _release(item)
            self._commit(state)

    def recover_claims(self) -> int:
        """Release work owned by the previous server process after restart."""
        with _WRITE_LOCK:
            state = self._load()
            claimed = [item for item in _jobs(state) if item.get("status") == "claimed"]
            for item in claimed:
                _release(item)
            if claimed:
                self._commit(state)
            return len(claimed)

    def incomplete_exact_fingerprints(self, before_epoch: int) -> set[str]:
        if isinstance(before_epoch, bool) or not isinstance(before_epoch, int) or before_epoch < 0:
            raise HistoryJobError("history_relation_identity_invalid")
        exact = [
            item for item in _jobs(self._load())
            if _exact_job(item) and int(item["relation_input_epoch"]) < before_epoch
        ]
        if not exact:
            return set()
        latest = max(int(item["relation_input_epoch"]) for item in exact)
        return {
            str(item["source_fingerprint"])
            for item in exact
            if int(item["relation_input_epoch"]) == latest and not _exact_job_complete(item)
        }

    def supersede_exact_scope(self, relation_input_epoch: int, source_ids: set[str]) -> int:
        if (
            isinstance(relation_input_epoch, bool)
            or not isinstance(relation_input_epoch, int)
            or relation_input_epoch < 0
        ):
            raise HistoryJobError("history_relation_identity_invalid")
        for source_id in source_ids:
            validate_source_id(source_id)
        with _WRITE_LOCK:
            state = self._load()
            changed = 0
            for item in _jobs(state):
                if not _exact_job(item) or item.get("status") == "superseded":
                    continue
                epoch = int(item["relation_input_epoch"])
                stale = epoch < relation_input_epoch and item.get("status") != "complete"
                outside = epoch == relation_input_epoch and item.get("source_id") not in source_ids
                if stale or outside:
                    _supersede_exact(item)
                    changed += 1
            if changed:
                _trim(_jobs(state))
                self._commit(state)
            return changed

    def supersede_request(self, request_id: str) -> int:
        if not _ID_RE.fullmatch(request_id):
            raise HistoryJobError("history_job_input_invalid")
        with _WRITE_LOCK:
            state = self._load()
            active = [item for item in _jobs(state) if item.get("request_id") == request_id
                      and item.get("kind") == "evidence_interaction" and item.get("status") != "complete"]
            for item in active:
                _settle(item, "superseded")
            if active:
                self._commit(state)
            return len(active)

    def supersede_source(self, source_id: str) -> int:
        validate_source_id(source_id)
        with _WRITE_LOCK:
            state = self._load()
            active = [
                item for item in _jobs(state)
                if item.get("source_id") == source_id and item.get("status") in {"pending", "claimed", "paused"}
            ]
            for item in active:
                _settle(item, "superseded")
            stale = _stale_relation_proposals(_jobs(state), source_id)
            if active or stale:
                _trim(_jobs(state))
                self._commit(state)
            return len(active)

    def restore_source_registration(self, source_id: str, artifact_generation: str) -> int:
        """Resume only source-registration work paused by an explicit archive."""
        validate_source_id(source_id)
        if not _ID_RE.fullmatch(artifact_generation):
            raise HistoryJobError("history_job_input_invalid")
        with _WRITE_LOCK:
            state = self._load()
            matched = [
                item for item in _jobs(state)
                if item.get("source_id") == source_id
                and item.get("artifact_generation") == artifact_generation
                and item.get("kind") in {"source_baseline", "source_coverage"}
                and item.get("status") == "superseded"
            ]
            for item in matched:
                _release(item)
                item["failure_count"] = 0
                for key in ("last_error_code", "error_code", "receipt"):
                    item.pop(key, None)
            if matched:
                self._commit(state)
            return len(matched)

    def supersede_source_generations(self, source_id: str, keep_generation: str) -> int:
        validate_source_id(source_id)
        if not _ID_RE.fullmatch(keep_generation):
            raise HistoryJobError("history_job_input_invalid")
        with _WRITE_LOCK:
            state = self._load()
            active = [
                item for item in _jobs(state)
                if item.get("source_id") == source_id
                and item.get("artifact_generation") != keep_generation
                and item.get("status") in {"pending", "claimed", "paused", "failed"}
            ]
            for item in active:
                _settle(item, "superseded")
            if active:
                _trim(_jobs(state))
                self._commit(state)
            return len(active)

    def pause_baseline(self, source_id: str, artifact_generation: str) -> bool:
        return self._transition_baseline(
            source_id,
            artifact_generation,
            {"pending", "claimed"},
            "paused",
        )

    def resume_baseline(self, source_id: str, artifact_generation: str) -> bool:
        return self._transition_baseline(source_id, artifact_generation, {"paused"}, "pending")

    def supersede_baseline(self, source_id: str, artifact_generation: str) -> bool:
        return self._transition_baseline(
            source_id,
            artifact_generation,
            {"pending", "claimed", "paused"},
            "superseded",
        )

    def baseline_complete(self, source_id: str, artifact_generation: str) -> bool:
        return (source_id, artifact_generation) in self.completed_baselines()

    def completed_baselines(self) -> set[tuple[str, str]]:
        return {
            (str(item["source_id"]), str(item["artifact_generation"]))
            for item in _jobs(self._load_shared())
            if item.get("kind") == "source_baseline"
            and item.get("status") == "complete"
            and isinstance(item.get("receipt"), dict)
            and item["receipt"].get("baseline_complete") is True
        }

    def baseline_failure(self, source_id: str, artifact_generation: str) -> str:
        jobs = _jobs(self._load())
        item = next((
            item for item in reversed(jobs)
            if item.get("kind") == "source_baseline"
            and item.get("source_id") == source_id
            and item.get("artifact_generation") == artifact_generation
            and item.get("status") == "failed"
        ), None)
        error_code = item.get("error_code") if isinstance(item, dict) else None
        return error_code if isinstance(error_code, str) and _ERROR_RE.fullmatch(error_code) else ""

    def fail_pending_baseline(self, source_id: str, artifact_generation: str, error_code: str) -> bool:
        validate_source_id(source_id)
        if not _ID_RE.fullmatch(artifact_generation):
            raise HistoryJobError("history_job_input_invalid")
        code = error_code if _ERROR_RE.fullmatch(error_code) else "history_enrichment_failed"
        with _WRITE_LOCK:
            state = self._load()
            matched = [
                item for item in _jobs(state)
                if item.get("kind") == "source_baseline"
                and item.get("source_id") == source_id
                and item.get("artifact_generation") == artifact_generation
                and item.get("status") == "pending"
            ]
            for item in matched:
                _settle(item, "failed")
                item["failure_count"] = MAX_HISTORY_JOB_ATTEMPTS
                item["error_code"] = code
                item.pop("last_error_code", None)
            if matched:
                self._commit(state)
            return bool(matched)

    def reconciliation_complete(self, source_id: str, artifact_generation: str) -> bool:
        jobs = _jobs(self._load())
        matched = [
            item for item in jobs
            if item.get("kind") == "relation_reconcile"
            and item.get("source_id") == source_id
            and item.get("artifact_generation") == artifact_generation
            and not item.get("request_id")
        ]
        if not matched:
            return False
        exact = [item for item in matched if _exact_job(item) and item.get("status") != "superseded"]
        if exact:
            latest_epoch = max(int(item["relation_input_epoch"]) for item in exact)
            current = [item for item in exact if item.get("relation_input_epoch") == latest_epoch]
            return bool(current) and all(_exact_job_complete(item) for item in current)
        latest_shard = max(int(item.get("shard") or 0) for item in matched)
        return any(
            item.get("kind") == "relation_reconcile"
            and item.get("source_id") == source_id
            and item.get("artifact_generation") == artifact_generation
            and not item.get("request_id")
            and item.get("shard") == latest_shard
            and item.get("status") == "complete"
            for item in matched
        )

    def public_relation_proposals(self) -> list[JsonObject]:
        result: list[JsonObject] = []
        for item in reversed(_jobs(self._load_shared())):
            receipt = item.get("receipt")
            proposal = receipt.get("relation_proposal") if isinstance(receipt, dict) else None
            if not isinstance(proposal, dict) or not _relation_proposal_valid(proposal):
                continue
            if proposal.get("state") in {"applied", "rejected"}:
                continue
            result.append({
                key: value
                for key, value in proposal.items()
                if key != "reconciliation_patch"
            } | {
                "created_at": str(item.get("created_at") or ""),
                "updated_at": str(item.get("updated_at") or ""),
            })
            if len(result) >= MAX_RELATION_PROPOSALS:
                break
        return result

    def relation_review_state(self, proposal_id: str) -> str:
        if _PROPOSAL_ID_RE.fullmatch(proposal_id) is None:
            raise HistoryJobError("history_relation_proposal_missing")
        item = next(
            (item for item in _jobs(self._load()) if item.get("request_id") == proposal_id),
            None,
        )
        if not isinstance(item, dict):
            return ""
        if item.get("status") in {"pending", "claimed"}:
            return "queued"
        if item.get("status") == "failed":
            return "failed"
        receipt = item.get("receipt")
        proposal = receipt.get("relation_proposal") if isinstance(receipt, dict) else None
        return str(proposal.get("state") or "") if isinstance(proposal, dict) else ""

    def reserve_relation_proposal(self, proposal_id: str, decision: str) -> JsonObject:
        if _PROPOSAL_ID_RE.fullmatch(proposal_id) is None or decision not in {"approve", "reject"}:
            raise HistoryJobError("history_relation_decision_invalid")
        with _WRITE_LOCK:
            state = self._load()
            item, proposal = _relation_proposal(state, proposal_id)
            current = proposal.get("state")
            if decision == "reject":
                if current == "rejected":
                    return dict(proposal)
                if current != "awaiting_user":
                    raise HistoryJobError("history_relation_decision_stale")
                proposal["state"] = "rejected"
            else:
                if current == "applied":
                    return dict(proposal)
                if current not in {"awaiting_user", "applying"}:
                    raise HistoryJobError("history_relation_decision_stale")
                proposal["state"] = "applying"
            item["updated_at"] = _timestamp()
            self._commit(state)
            return dict(proposal)

    def set_relation_proposal_state(self, proposal_id: str, status: str) -> None:
        if _PROPOSAL_ID_RE.fullmatch(proposal_id) is None or status not in {"applied", "stale"}:
            raise HistoryJobError("history_relation_decision_invalid")
        with _WRITE_LOCK:
            state = self._load()
            item, proposal = _relation_proposal(state, proposal_id)
            if proposal.get("state") == status:
                return
            if proposal.get("state") not in {"awaiting_user", "applying"}:
                raise HistoryJobError("history_relation_decision_stale")
            proposal["state"] = status
            item["updated_at"] = _timestamp()
            self._commit(state)

    def active_source_ids(self) -> set[str]:
        return {
            source_id
            for item in _jobs(self._load())
            if item.get("status") in {"pending", "claimed"}
            and isinstance(source_id := item.get("source_id"), str)
        }

    def active_relation_job_ids(self) -> set[str]:
        return {
            job_id
            for item in _jobs(self._load())
            if item.get("kind") == "relation_reconcile"
            and item.get("status") in {"pending", "claimed"}
            and isinstance(job_id := item.get("job_id"), str)
        }

    def finish(
        self,
        job_id: str,
        claim_id: str,
        status: Literal["complete", "deferred", "failed"],
        *,
        receipt: JsonObject | None = None,
        error_code: str = "",
        now: datetime | None = None,
    ) -> str:
        instant = _utc(now)
        with _WRITE_LOCK:
            state = self._load()
            item = _claimed_job(state, job_id, claim_id, instant, allow_expired=True)
            if item.get("relation_restart_requested") is True:
                _release(item, now=instant)
                _trim(_jobs(state))
                self._commit(state)
                return str(item["status"])
            match status:
                case "complete":
                    if _exact_job(item) and not _exact_progress_complete(item):
                        raise HistoryJobError("history_relation_coverage_incomplete")
                    _settle(item, "complete")
                    checked_receipt = _receipt(receipt)
                    progress = item.get("relation_progress")
                    if isinstance(progress, dict):
                        _add_relation_receipt(checked_receipt, progress)
                    item["receipt"] = checked_receipt
                    item.pop("last_error_code", None)
                    item.pop("error_code", None)
                    item.pop("discovery_context", None)
                    item.pop("evidence_ids", None)
                    if not _exact_job(item):
                        item.pop("relation_progress", None)
                case "deferred":
                    _release(item, now=instant)
                case "failed":
                    code = error_code if _ERROR_RE.fullmatch(error_code) else "history_enrichment_failed"
                    failure_count = int(item.get("failure_count") or 0) + 1
                    item["failure_count"] = failure_count
                    if failure_count < MAX_HISTORY_JOB_ATTEMPTS:
                        _release(item, now=instant)
                        item["last_error_code"] = code
                    else:
                        _settle(item, "failed", now=instant)
                        item["error_code"] = code
                case unreachable:
                    raise HistoryJobError("history_job_status_invalid") from None
            _trim(_jobs(state))
            self._commit(state)
            return str(item["status"])

    def public_status(self) -> JsonObject:
        jobs = _jobs(self._load_shared())
        return {
            "pending": sum(item.get("status") == "pending" for item in jobs),
            "active": sum(item.get("status") == "claimed" for item in jobs),
            "failed": sum(item.get("status") == "failed" for item in jobs),
            "complete": sum(item.get("status") == "complete" for item in jobs),
        }

    def public_background_status(self) -> JsonObject:
        state = self._load_shared()
        all_jobs = _jobs(state)
        jobs = [item for item in all_jobs if _background_job(item)]
        coverage = [
            item for item in jobs
            if item.get("kind") == "source_coverage"
            and item.get("status") in {"pending", "claimed", "failed"}
        ]
        return {
            "paused": state.get("background_paused") is True,
            "pending": sum(item.get("status") == "pending" for item in jobs),
            "active": sum(item.get("status") == "claimed" for item in jobs),
            "active_kind": next((item["kind"] for item in all_jobs if item.get("status") == "claimed"), ""),
            "retrying": sum(
                item.get("status") == "pending" and int(item.get("failure_count") or 0) > 0
                for item in jobs
            ),
            "failed": sum(item.get("status") == "failed" for item in jobs),
            "retryable": sum(
                item.get("status") == "failed" and _background_failure_retryable(item)
                for item in jobs
            ),
            "coverage_sources": len({str(item["source_id"]) for item in coverage}),
            "coverage_remaining": sum(
                int(item["coverage_total_units"]) - int(item["shard"])
                for item in coverage
            ),
            "relation_pending": sum(
                item.get("kind") == "relation_reconcile" and item.get("status") == "pending"
                for item in jobs
            ),
        }

    def retry_failed_transient(self) -> int:
        with _WRITE_LOCK:
            state = self._load()
            matched = [
                item for item in _jobs(state)
                if item.get("status") == "failed" and _history_failure_retryable(item)
            ]
            for item in matched:
                _release(item)
                item["failure_count"] = 0
                for key in ("last_error_code", "error_code", "receipt"):
                    item.pop(key, None)
            if matched:
                self._commit(state)
            return len(matched)

    def set_background_paused(self, paused: bool) -> JsonObject:
        if not isinstance(paused, bool):
            raise HistoryJobError("history_job_status_invalid")
        with _WRITE_LOCK:
            state = self._load()
            if (state.get("background_paused") is True) != paused:
                state["background_paused"] = paused
                self._commit(state)
        return self.public_background_status()

    def background_paused(self) -> bool:
        return self._load_shared().get("background_paused") is True

    @staticmethod
    def is_background_job(item: JsonObject) -> bool:
        return _background_job(item)

    def public_relation_coverage(self) -> JsonObject | None:
        exact = [
            item for item in _jobs(self._load_shared())
            if _exact_job(item) and item.get("status") != "superseded"
        ]
        if not exact:
            return None
        generation = max(int(item["relation_input_epoch"]) for item in exact)
        current = [item for item in exact if item.get("relation_input_epoch") == generation]
        total = sum(int(item["relation_peer_count"]) for item in current)
        completed = sum(_completed_peer_count(item) for item in current)
        completed = min(total, completed)
        return {
            "generation": generation,
            "complete": bool(current) and all(_exact_job_complete(item) for item in current),
            "residual_total": total,
            "residual_complete": completed,
            "residual_pending": total - completed,
        }

    def exact_relation_batch_status(self, job_ids: list[str]) -> str:
        expected = set(job_ids)
        if len(expected) != len(job_ids) or any(_JOB_ID_RE.fullmatch(item) is None for item in expected):
            raise HistoryJobError("history_job_input_invalid")
        if not expected:
            return "complete"
        matched = [item for item in _jobs(self._load()) if item.get("job_id") in expected]
        if len(matched) != len(expected) or any(not _exact_job(item) for item in matched):
            return "active"
        if all(_exact_job_complete(item) for item in matched):
            return "complete"
        if any(item.get("status") == "failed" for item in matched):
            return "failed"
        if any(item.get("status") == "superseded" for item in matched):
            return "stale"
        return "active"

    def public_source_status(self) -> dict[str, JsonObject]:
        grouped: dict[str, dict[str, list[str]]] = {}
        for item in _jobs(self._load_shared()):
            source_id = item.get("source_id")
            kind = item.get("kind")
            status = item.get("status")
            if (
                not isinstance(source_id, str)
                or kind not in {"source_baseline", "evidence_interaction", "source_coverage", "relation_reconcile"}
                or status not in {"pending", "claimed", "paused", "failed", "complete"}
            ):
                continue
            lanes = grouped.setdefault(source_id, {
                "source_baseline": [],
                "evidence_interaction": [],
                "source_coverage": [],
                "relation_reconcile": [],
            })
            lanes[kind].append(status)
        return {
            source_id: {
                "status": _public_lane_status([
                    *lanes["source_baseline"],
                    *lanes["evidence_interaction"],
                    *lanes["source_coverage"],
                    *lanes["relation_reconcile"],
                ]),
                "baseline": _public_lane_status(lanes["source_baseline"]),
                "interaction": _public_lane_status(lanes["evidence_interaction"]),
                "coverage": _public_lane_status(lanes["source_coverage"]),
                "reconciliation": _public_lane_status(lanes["relation_reconcile"]),
            }
            for source_id, lanes in sorted(grouped.items())
        }

    def public_lifecycle_identity(self) -> str:
        """Return the public job lifecycle identity without lease-only fields."""
        state = self._load_shared()
        lifecycle = sorted(
            (
                str(item.get("job_id") or ""),
                str(item.get("source_id") or ""),
                str(item.get("artifact_generation") or ""),
                str(item.get("kind") or ""),
                str(item.get("status") or ""),
                str(item.get("error_code") or ""),
                str(
                    item.get("receipt", {}).get("relation_proposal", {}).get("state") or ""
                    if isinstance(item.get("receipt"), dict)
                    and isinstance(item["receipt"].get("relation_proposal"), dict)
                    else ""
                ),
            )
            for item in _jobs(state)
        )
        return json.dumps({
            "background_paused": state.get("background_paused") is True,
            "jobs": lifecycle,
        }, ensure_ascii=True, separators=(",", ":"))

    def _transition_baseline(
        self,
        source_id: str,
        artifact_generation: str,
        allowed: set[str],
        status: str,
    ) -> bool:
        validate_source_id(source_id)
        if not _ID_RE.fullmatch(artifact_generation):
            raise HistoryJobError("history_job_input_invalid")
        with _WRITE_LOCK:
            state = self._load()
            matched = [
                item for item in _jobs(state)
                if item.get("kind") == "source_baseline"
                and item.get("source_id") == source_id
                and item.get("artifact_generation") == artifact_generation
                and item.get("status") in allowed
            ]
            for item in matched:
                match status:
                    case "pending":
                        _release(item)
                    case "paused" | "superseded":
                        _settle(item, status)
                    case _:
                        raise HistoryJobError("history_job_status_invalid")
            if matched:
                self._commit(state)
            return bool(matched)

    def _load(self) -> JsonObject:
        return deepcopy(self._load_shared())

    def _load_shared(self) -> JsonObject:
        with _WRITE_LOCK:
            if not self.path.exists():
                self._cached_signature = None
                self._cached_state = None
                return {
                    "version": HISTORY_JOB_SCHEMA,
                    "jobs": [],
                    "frontier_streak": 0,
                    "last_urgent_kind": "",
                    "background_paused": False,
                }
            try:
                stat = self.path.stat()
            except OSError:
                raise HistoryJobError("history_job_artifact_invalid") from None
            signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
            if signature == self._cached_signature and self._cached_state is not None:
                return self._cached_state
            try:
                value: JsonValue = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                raise HistoryJobError("history_job_artifact_invalid") from None
            if not isinstance(value, dict) or value.get("version") != HISTORY_JOB_SCHEMA:
                raise HistoryJobError("history_job_artifact_invalid")
            frontier_streak = value.get("frontier_streak", 0)
            if not _persisted_counter_valid(frontier_streak, maximum=MAX_CONSECUTIVE_FRONTIER_CLAIMS):
                raise HistoryJobError("history_job_artifact_invalid")
            value["frontier_streak"] = frontier_streak
            last_urgent_kind = value.get("last_urgent_kind", "")
            if last_urgent_kind not in {"", "evidence_interaction", "source_baseline"}:
                raise HistoryJobError("history_job_artifact_invalid")
            value["last_urgent_kind"] = last_urgent_kind
            background_paused = value.get("background_paused", False)
            if not isinstance(background_paused, bool):
                raise HistoryJobError("history_job_artifact_invalid")
            value["background_paused"] = background_paused
            if not _valid_owner_turn(value.get("last_owner_turn", "")):
                raise HistoryJobError("history_job_artifact_invalid")
            if "provider_protocol" in value and not _valid_provider_protocol(value["provider_protocol"]):
                raise HistoryJobError("history_job_artifact_invalid")
            if "relation_provider" in value and not _valid_relation_provider(value["relation_provider"]):
                raise HistoryJobError("history_job_artifact_invalid")
            raw_jobs = value.get("jobs")
            if not isinstance(raw_jobs, list) or len(raw_jobs) > MAX_HISTORY_JOBS:
                raise HistoryJobError("history_job_artifact_invalid")
            jobs: list[JsonObject] = []
            seen: set[str] = set()
            for item in raw_jobs:
                if not isinstance(item, dict) or not _persisted_job_valid(item):
                    continue
                job_id = str(item["job_id"])
                if job_id in seen:
                    continue
                seen.add(job_id)
                jobs.append(item)
            if len(jobs) != len(raw_jobs):
                value["jobs"] = jobs
                self._commit(value)
                if self._cached_state is None:
                    raise HistoryJobError("history_job_artifact_invalid")
                return self._cached_state
            _jobs(value)
            self._cached_signature = signature
            self._cached_state = deepcopy(value)
            return self._cached_state

    def _commit(self, state: JsonObject) -> None:
        # Scheduling metadata stays outside the job so older releases can still
        # read and recover every job. All exit paths invalidate the old lease.
        for key in ("provider_protocol", "relation_provider"):
            provider = state.get(key)
            if isinstance(provider, dict) and not any(
                item.get("status") == "claimed" and item.get("claim_id") == provider["claim_id"]
                and item.get("job_id") == provider["job_id"] for item in state["jobs"]
            ):
                state.pop(key)
        body = json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
        try:
            atomic_write_bytes(self.path, body)
            stat = self.path.stat()
        except OSError:
            self._cached_signature = None
            self._cached_state = None
            raise HistoryJobError("history_job_write_failed") from None
        self._cached_signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        self._cached_state = deepcopy(state)


def _public_lane_status(statuses: list[str]) -> str:
    for status in ("claimed", "pending", "paused", "failed", "complete"):
        if status in statuses:
            return "active" if status == "claimed" else status
    return "idle"


def _exact_input(value: HistoryJobInput) -> bool:
    return value.relation_input_epoch is not None


def _exact_job(item: JsonObject) -> bool:
    return _EXACT_RELATION_FIELDS <= set(item)


def _completed_peer_count(item: JsonObject) -> int:
    progress = item.get("relation_progress")
    value = progress.get("completed_peer_count") if isinstance(progress, dict) else 0
    return int(value) if _persisted_counter_valid(value) else 0


def _exact_progress_complete(item: JsonObject) -> bool:
    if not _exact_job(item):
        return False
    progress = item.get("relation_progress")
    frontier = progress.get("frontier_peer_ids") if isinstance(progress, dict) else None
    return bool(
        isinstance(progress, dict)
        and isinstance(frontier, list)
        and progress.get("frontier_index") == len(frontier)
        and not progress.get("peer_source_id")
        and not progress.get("scout_cursor")
        and _completed_peer_count(item) == int(item["relation_peer_count"])
    )


def _exact_exhaustive_progress_valid(progress: JsonObject, peer_count: int) -> bool:
    if progress.get("frontier_exhaustive") is not True:
        return "frontier_exhaustive" not in progress
    frontier = progress.get("frontier_peer_ids")
    frontier_index = progress.get("frontier_index")
    return bool(
        isinstance(frontier, list)
        and len(frontier) <= peer_count
        and isinstance(frontier_index, int)
        and progress.get("peer_cursor") == ""
        and progress.get("peer_phase") in {None, "frontier"}
        and int(progress.get("completed_peer_count") or 0)
        == peer_count - len(frontier) + frontier_index
    )


def _carried_exact_progress(
    value: HistoryJobInput,
    prior_jobs: list[JsonObject],
) -> JsonObject | None:
    if value.relation_trigger_changed or not value.relation_peer_source_ids:
        return None
    candidates = [
        item for item in prior_jobs
        if _exact_job(item)
        and int(item["relation_input_epoch"]) < int(value.relation_input_epoch or 0)
        and item.get("source_fingerprint") == value.source_fingerprint
        and item.get("artifact_generation") == value.artifact_generation
        and item.get("parser_version") == value.parser_version
        and isinstance(item.get("relation_progress"), dict)
        and _relation_progress_valid(item["relation_progress"])
        and item["relation_progress"].get("frontier_exhaustive") is True
    ]
    if not candidates:
        return None
    prior = max(
        candidates,
        key=lambda item: (
            int(item["relation_input_epoch"]),
            str(item.get("updated_at") or ""),
            str(item.get("job_id") or ""),
        ),
    )
    progress = dict(prior["relation_progress"])
    frontier = progress.get("frontier_peer_ids")
    frontier_index = progress.get("frontier_index")
    if not isinstance(frontier, list) or not isinstance(frontier_index, int):
        return None
    current = set(value.relation_peer_source_ids)
    remaining = [source_id for source_id in frontier[frontier_index:] if source_id in current]
    for source_id in value.relation_changed_peer_source_ids:
        if source_id not in remaining:
            remaining.append(source_id)
    progress.update({
        "peer_cursor": "",
        "scout_cursor": "",
        "frontier_peer_ids": remaining,
        "frontier_index": 0,
        "frontier_exhaustive": True,
        "completed_peer_count": len(value.relation_peer_source_ids) - len(remaining),
    })
    progress.pop("peer_source_id", None)
    progress.pop("peer_phase", None)
    return progress if _relation_progress_valid(progress) else None


def _exact_job_complete(item: JsonObject) -> bool:
    return item.get("status") == "complete" and _exact_progress_complete(item)


def _checked_input(value: HistoryJobInput) -> HistoryJobInput:
    try:
        validate_source_id(value.source_id)
        for source_id in (*value.relation_peer_source_ids, *value.relation_changed_peer_source_ids):
            validate_source_id(source_id)
    except (TypeError, ValueError):
        raise HistoryJobError("history_job_input_invalid") from None
    exact_requested = (
        value.relation_input_epoch is not None
        or value.relation_universe_digest != ""
        or value.relation_peer_count is not None
        or value.relation_priority_at != ""
        or bool(value.relation_peer_source_ids)
        or bool(value.relation_changed_peer_source_ids)
        or value.relation_trigger_changed
    )
    coverage_requested = value.coverage_plan_digest != "" or value.coverage_total_units is not None
    exact_invalid = exact_requested and (
        value.kind != "relation_reconcile"
        or bool(value.request_id)
        or isinstance(value.relation_input_epoch, bool)
        or not isinstance(value.relation_input_epoch, int)
        or not 0 <= value.relation_input_epoch <= _MAX_PERSISTED_COUNTER
        or not isinstance(value.relation_universe_digest, str)
        or _SHA256_RE.fullmatch(value.relation_universe_digest) is None
        or isinstance(value.relation_peer_count, bool)
        or not isinstance(value.relation_peer_count, int)
        or not 0 <= value.relation_peer_count <= _MAX_PERSISTED_COUNTER
        or not isinstance(value.relation_priority_at, str)
        or bool(value.relation_priority_at) and not _timestamp_valid(value.relation_priority_at)
        or not isinstance(value.relation_trigger_changed, bool)
        or bool(value.relation_peer_source_ids) and len(value.relation_peer_source_ids) != value.relation_peer_count
        or len(set(value.relation_peer_source_ids)) != len(value.relation_peer_source_ids)
        or value.source_id in value.relation_peer_source_ids
        or not set(value.relation_changed_peer_source_ids).issubset(value.relation_peer_source_ids)
        or len(set(value.relation_changed_peer_source_ids)) != len(value.relation_changed_peer_source_ids)
    )
    coverage_invalid = coverage_requested and (
        value.kind != "source_coverage"
        or not isinstance(value.coverage_plan_digest, str)
        or _SHA256_RE.fullmatch(value.coverage_plan_digest) is None
        or isinstance(value.coverage_total_units, bool)
        or not isinstance(value.coverage_total_units, int)
        or not 1 <= value.coverage_total_units <= MAX_COVERAGE_UNITS
        or not 0 <= value.shard < value.coverage_total_units
    )
    if (
        _SHA256_RE.fullmatch(value.source_fingerprint) is None
        or not _ID_RE.fullmatch(value.artifact_generation)
        or not _ID_RE.fullmatch(value.parser_version)
        or value.kind not in {"source_baseline", "evidence_interaction", "source_coverage", "relation_reconcile"}
        or not 0 <= value.shard <= (MAX_COVERAGE_UNITS - 1 if value.kind == "source_coverage" else 63)
        or (value.request_id and _ID_RE.fullmatch(value.request_id) is None)
        or len(value.discovery_context) > MAX_DISCOVERY_CONTEXT
        or len(value.evidence_ids) > MAX_JOB_EVIDENCE_IDS
        or len(set(value.evidence_ids)) != len(value.evidence_ids)
        or any(_EVIDENCE_ID_RE.fullmatch(item) is None for item in value.evidence_ids)
        or len(value.node_ids) > MAX_RELATION_REVIEW_NODES
        or len(set(value.node_ids)) != len(value.node_ids)
        or any(_NODE_ID_RE.fullmatch(item) is None for item in value.node_ids)
        or exact_invalid
        or coverage_invalid
        or (value.kind != "source_coverage" and coverage_requested)
        or (value.kind == "source_baseline" and (value.request_id or value.discovery_context or value.evidence_ids or value.node_ids))
        or (
            value.kind == "relation_reconcile"
            and (
                (not value.request_id and (value.discovery_context or value.evidence_ids or value.node_ids))
                or (
                    value.request_id
                    and (
                        _PROPOSAL_ID_RE.fullmatch(value.request_id) is None
                        or not value.discovery_context
                        or value.evidence_ids
                        or not 2 <= len(value.node_ids) <= MAX_RELATION_REVIEW_NODES
                    )
                )
            )
        )
        or (value.kind == "evidence_interaction" and (not value.request_id or not value.discovery_context or not value.evidence_ids or value.node_ids))
        or (
            value.kind == "source_coverage"
            and (
                value.request_id
                or value.discovery_context
                or not 1 <= len(value.evidence_ids) <= 24
                or value.node_ids
                or not coverage_requested
            )
        )
    ):
        raise HistoryJobError("history_job_input_invalid")
    return value


def _job_id(value: HistoryJobInput) -> str:
    if value.kind == "source_coverage":
        fields = [
            value.kind,
            value.source_id,
            value.source_fingerprint,
            value.artifact_generation,
            value.parser_version,
            str(value.shard),
            value.coverage_plan_digest,
            str(value.coverage_total_units),
        ]
    elif _exact_input(value):
        fields = [
            value.kind,
            value.source_id,
            value.source_fingerprint,
            value.artifact_generation,
            value.parser_version,
            value.request_id,
            str(value.relation_input_epoch),
            value.relation_universe_digest,
            str(value.relation_peer_count),
        ]
    else:
        fields = [
            value.kind,
            value.source_id,
            value.source_fingerprint,
            value.artifact_generation,
            value.parser_version,
            str(value.shard),
            value.request_id,
        ]
    key = "\0".join(fields).encode("utf-8")
    return f"hj-{hashlib.sha256(key).hexdigest()[:24]}"


def _jobs(state: JsonObject) -> list[JsonObject]:
    value = state.get("jobs")
    if (
        not isinstance(value, list)
        or len(value) > MAX_HISTORY_JOBS
        or any(not isinstance(item, dict) or not _persisted_job_valid(item) for item in value)
        or len({str(item["job_id"]) for item in value}) != len(value)
    ):
        raise HistoryJobError("history_job_artifact_invalid")
    return value


def _persisted_job_valid(item: JsonObject) -> bool:
    if set(item) - _JOB_FIELDS:
        return False
    source_id = item.get("source_id")
    if not isinstance(source_id, str):
        return False
    try:
        validate_source_id(source_id)
    except ValueError:
        return False
    match item.get("kind"):
        case "source_baseline" | "evidence_interaction" | "source_coverage" | "relation_reconcile" as kind:
            pass
        case _:
            return False
    match item.get("status"):
        case "pending" | "claimed" | "paused" | "failed" | "complete" | "superseded" as status:
            pass
        case _:
            return False
    fingerprint = item.get("source_fingerprint")
    generation = item.get("artifact_generation")
    parser_version = item.get("parser_version")
    shard = item.get("shard")
    request_id = item.get("request_id")
    exact_keys = _EXACT_RELATION_FIELDS.intersection(item)
    if exact_keys and exact_keys != _EXACT_RELATION_FIELDS:
        return False
    exact = bool(exact_keys)
    relation_input_epoch = item.get("relation_input_epoch")
    relation_universe_digest = item.get("relation_universe_digest")
    relation_peer_count = item.get("relation_peer_count")
    relation_priority_at = item.get("relation_priority_at", "")
    coverage_keys = {"coverage_plan_digest", "coverage_total_units"}.intersection(item)
    if coverage_keys and coverage_keys != {"coverage_plan_digest", "coverage_total_units"}:
        return False
    coverage = bool(coverage_keys)
    coverage_plan_digest = item.get("coverage_plan_digest")
    coverage_total_units = item.get("coverage_total_units")
    if (
        not isinstance(fingerprint, str)
        or _SHA256_RE.fullmatch(fingerprint) is None
        or not isinstance(generation, str)
        or _ID_RE.fullmatch(generation) is None
        or not isinstance(parser_version, str)
        or _ID_RE.fullmatch(parser_version) is None
        or isinstance(shard, bool)
        or not isinstance(shard, int)
        or not 0 <= shard <= (MAX_COVERAGE_UNITS - 1 if kind == "source_coverage" else 63)
        or not isinstance(request_id, str)
        or (request_id and _ID_RE.fullmatch(request_id) is None)
        or exact and (
            kind != "relation_reconcile"
            or bool(request_id)
            or not _persisted_counter_valid(relation_input_epoch)
            or not isinstance(relation_universe_digest, str)
            or _SHA256_RE.fullmatch(relation_universe_digest) is None
            or not _persisted_counter_valid(relation_peer_count)
            or not isinstance(relation_priority_at, str)
            or bool(relation_priority_at) and not _timestamp_valid(relation_priority_at)
        )
        or bool(relation_priority_at) and not exact
        or coverage != (kind == "source_coverage")
        or coverage and (
            not isinstance(coverage_plan_digest, str)
            or _SHA256_RE.fullmatch(coverage_plan_digest) is None
            or not _persisted_counter_valid(coverage_total_units, maximum=MAX_COVERAGE_UNITS)
            or int(coverage_total_units) < 1
            or shard >= int(coverage_total_units)
        )
    ):
        return False
    identity = HistoryJobInput(
        source_id=source_id,
        source_fingerprint=fingerprint,
        artifact_generation=generation,
        parser_version=parser_version,
        kind=kind,
        shard=shard,
        request_id=request_id,
        relation_input_epoch=relation_input_epoch if exact else None,
        relation_universe_digest=str(relation_universe_digest) if exact else "",
        relation_peer_count=relation_peer_count if exact else None,
        relation_priority_at=relation_priority_at if exact else "",
        coverage_plan_digest=str(coverage_plan_digest) if coverage else "",
        coverage_total_units=int(coverage_total_units) if coverage else None,
    )
    job_id = item.get("job_id")
    if not isinstance(job_id, str) or _JOB_ID_RE.fullmatch(job_id) is None or job_id != _job_id(identity):
        return False
    attempt_count = item.get("attempt_count")
    failure_count = item.get("failure_count")
    if (
        not _persisted_counter_valid(attempt_count)
        or not _persisted_counter_valid(failure_count, maximum=MAX_HISTORY_JOB_ATTEMPTS)
        or not _timestamp_valid(item.get("created_at"))
        or not _timestamp_valid(item.get("updated_at"))
    ):
        return False
    context = item.get("discovery_context", "")
    evidence = item.get("evidence_ids", [])
    node_ids = item.get("node_ids", [])
    if (
        not isinstance(context, str)
        or len(context) > MAX_DISCOVERY_CONTEXT
        or scrub_sensitive_text(context) != context
        or not isinstance(evidence, list)
        or len(evidence) > MAX_JOB_EVIDENCE_IDS
        or len(set(value for value in evidence if isinstance(value, str))) != len(evidence)
        or any(not isinstance(value, str) or _EVIDENCE_ID_RE.fullmatch(value) is None for value in evidence)
        or not isinstance(node_ids, list)
        or len(node_ids) > MAX_RELATION_REVIEW_NODES
        or len(set(value for value in node_ids if isinstance(value, str))) != len(node_ids)
        or any(not isinstance(value, str) or _NODE_ID_RE.fullmatch(value) is None for value in node_ids)
    ):
        return False
    if kind == "source_baseline":
        if request_id or context or evidence or node_ids:
            return False
    elif kind == "source_coverage":
        if request_id or context or node_ids or (status != "complete" and not 1 <= len(evidence) <= 24):
            return False
    elif kind == "relation_reconcile":
        if evidence:
            return False
        if request_id:
            if (
                _PROPOSAL_ID_RE.fullmatch(request_id) is None
                or not 2 <= len(node_ids) <= MAX_RELATION_REVIEW_NODES
                or (status != "complete" and not context)
            ):
                return False
        elif context or node_ids:
            return False
    elif node_ids or not request_id or (status != "complete" and (not context or not evidence)):
        return False
    claim_keys = {"claim_id", "worker", "lease_expires_at"}
    if status == "claimed":
        claim_id = item.get("claim_id")
        worker = item.get("worker")
        if (
            not isinstance(claim_id, str)
            or _CLAIM_ID_RE.fullmatch(claim_id) is None
            or not isinstance(worker, str)
            or _ID_RE.fullmatch(worker) is None
            or scrub_sensitive_text(worker) != worker
            or not _timestamp_valid(item.get("lease_expires_at"))
        ):
            return False
    elif any(key in item for key in claim_keys):
        return False
    error_code = item.get("error_code")
    if status == "failed":
        if (
            not isinstance(error_code, str)
            or _ERROR_RE.fullmatch(error_code) is None
            or failure_count != MAX_HISTORY_JOB_ATTEMPTS
        ):
            return False
    elif "error_code" in item:
        return False
    last_error = item.get("last_error_code")
    if "last_error_code" in item and (
        not isinstance(last_error, str) or _ERROR_RE.fullmatch(last_error) is None
    ):
        return False
    receipt = item.get("receipt")
    if status == "complete":
        if not isinstance(receipt, dict) or not _receipt_valid(receipt):
            return False
    elif "receipt" in item:
        return False
    progress = item.get("relation_progress")
    if progress is not None and (
        kind != "relation_reconcile"
        or request_id
        or status not in ({"pending", "claimed", "failed", "complete"} if exact else {"pending", "claimed"})
        or not isinstance(progress, dict)
        or not _relation_progress_valid(progress)
        or exact and (
            "completed_peer_count" not in progress
            or int(progress["completed_peer_count"]) > int(relation_peer_count)
            or not _exact_exhaustive_progress_valid(progress, int(relation_peer_count))
        )
        or not exact and (
            "completed_peer_count" in progress or "frontier_exhaustive" in progress
        )
    ):
        return False
    if exact and status == "complete" and not _exact_progress_complete(item):
        return False
    restart_requested = item.get("relation_restart_requested")
    if restart_requested is not None and (
        restart_requested is not True
        or kind != "relation_reconcile"
        or request_id
        or status != "claimed"
    ):
        return False
    fairness_slice = item.get("fairness_slice")
    if fairness_slice is not None and (
        fairness_slice is not True
        or status != "claimed"
        or not (
            kind == "source_coverage"
            or kind == "relation_reconcile" and not request_id and not _relation_frontier_pending(item)
        )
    ):
        return False
    return True


def _persisted_counter_valid(value: JsonValue, *, maximum: int = _MAX_PERSISTED_COUNTER) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and 0 <= value <= maximum


def _timestamp_valid(value: JsonValue) -> bool:
    if not isinstance(value, str) or _TIMESTAMP_RE.fullmatch(value) is None:
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _receipt_valid(value: JsonObject) -> bool:
    if set(value) - _RECEIPT_FIELDS:
        return False
    if any(
        key in value and not _persisted_counter_valid(value[key])
        for key in _RECEIPT_COUNTER_FIELDS
    ):
        return False
    proposal = value.get("relation_proposal")
    return (
        ("baseline_complete" not in value or value["baseline_complete"] is True)
        and ("compile_mode" not in value or value["compile_mode"] in {"semantic_spine", "legacy", "coverage"})
        and (proposal is None or isinstance(proposal, dict) and _relation_proposal_valid(proposal))
    )


def _claimed_job(
    state: JsonObject,
    job_id: str,
    claim_id: str,
    now: datetime,
    *,
    allow_expired: bool = False,
) -> JsonObject:
    item = next((value for value in _jobs(state) if value.get("job_id") == job_id), None)
    if (
        item is None
        or item.get("status") != "claimed"
        or item.get("claim_id") != claim_id
        or (not allow_expired and _lease_expired(item, now))
    ):
        raise HistoryJobError("history_job_claim_invalid")
    return item


def _release(item: JsonObject, *, now: datetime | None = None) -> None:
    restart_requested = item.pop("relation_restart_requested", False) is True
    item["status"] = "pending"
    item["updated_at"] = _timestamp(now)
    for key in ("claim_id", "worker", "lease_expires_at", "fairness_slice"):
        item.pop(key, None)
    if restart_requested:
        item["created_at"] = item["updated_at"]
        item["failure_count"] = 0
        for key in ("last_error_code", "error_code", "receipt", "relation_progress"):
            item.pop(key, None)


def _expire_claim(item: JsonObject, *, now: datetime | None = None) -> None:
    if item.get("relation_restart_requested") is True:
        _release(item, now=now)
        return
    failure_count = int(item.get("failure_count") or 0) + 1
    item["failure_count"] = failure_count
    if failure_count < MAX_HISTORY_JOB_ATTEMPTS:
        _release(item, now=now)
        item["last_error_code"] = "history_worker_lease_expired"
        return
    _settle(item, "failed", now=now)
    item["error_code"] = "history_worker_lease_expired"


def _settle(item: JsonObject, status: str, *, now: datetime | None = None) -> None:
    item["status"] = status
    item["updated_at"] = _timestamp(now)
    for key in ("claim_id", "worker", "lease_expires_at", "fairness_slice"):
        item.pop(key, None)
    if status == "superseded":
        for key in (
            "last_error_code", "error_code", "receipt", "relation_progress",
            "relation_restart_requested",
        ):
            item.pop(key, None)


def _supersede_exact(item: JsonObject) -> None:
    _settle(item, "superseded")


def _oldest_job_key(item: JsonObject) -> tuple[str, str]:
    return str(item.get("created_at") or ""), str(item.get("job_id") or "")


def _lease_deadline(item: JsonObject) -> datetime | None:
    raw = item.get("lease_expires_at")
    if not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _lease_expired(item: JsonObject, now: datetime) -> bool:
    expires = _lease_deadline(item)
    return expires is None or expires <= now


def _receipt(value: JsonObject | None) -> JsonObject:
    source = value if isinstance(value, dict) else {}
    result: JsonObject = {}
    for key in (
        "duration_ms", "node_count", "edge_count", "candidate_count", "merge_count",
        "represented_count", "redundant_count", "irrelevant_count", "unresolved_count",
    ):
        item = source.get(key)
        if isinstance(item, int) and not isinstance(item, bool) and item >= 0:
            result[key] = item
    if source.get("baseline_complete") is True:
        result["baseline_complete"] = True
    if source.get("compile_mode") in {"semantic_spine", "legacy", "coverage"}:
        result["compile_mode"] = source["compile_mode"]
    proposal = source.get("relation_proposal")
    if isinstance(proposal, dict) and _relation_proposal_valid(proposal):
        result["relation_proposal"] = proposal
    return result


def _relation_progress(value: JsonValue) -> JsonObject:
    if isinstance(value, dict) and _relation_progress_valid(value):
        return dict(value)
    return {
        "peer_cursor": "",
        "scout_cursor": "",
        "graph_revision": 0,
        "duration_ms": 0,
        "candidate_count": 0,
        "merge_count": 0,
        "edge_count": 0,
    }


def _relation_progress_valid(value: JsonObject) -> bool:
    if set(value) - _RELATION_PROGRESS_FIELDS or set(value) < {
        "peer_cursor", "scout_cursor", "graph_revision",
        "duration_ms", "candidate_count", "merge_count", "edge_count",
    }:
        return False
    for key in ("peer_cursor", "peer_source_id"):
        source_id = value.get(key, "")
        if not isinstance(source_id, str):
            return False
        if source_id:
            try:
                validate_source_id(source_id)
            except ValueError:
                return False
    frontier_ids = value.get("frontier_peer_ids")
    frontier_index = value.get("frontier_index")
    frontier_exhaustive = value.get("frontier_exhaustive")
    if frontier_exhaustive is not None and frontier_exhaustive is not True:
        return False
    has_frontier = frontier_ids is not None or frontier_index is not None
    if has_frontier:
        if (
            not isinstance(frontier_ids, list)
            or len(frontier_ids) > (
                MAX_RELATION_EXHAUSTIVE_PEERS
                if frontier_exhaustive is True else MAX_RELATION_FRONTIER_PEERS
            )
            or len(set(item for item in frontier_ids if isinstance(item, str))) != len(frontier_ids)
            or not _persisted_counter_valid(frontier_index, maximum=len(frontier_ids))
        ):
            return False
        try:
            for source_id in frontier_ids:
                validate_source_id(source_id)
        except (TypeError, ValueError):
            return False
    peer_source_id = value.get("peer_source_id", "")
    peer_phase = value.get("peer_phase")
    if (
        (peer_phase is not None and peer_phase not in {"frontier", "residual"})
        or (peer_phase is not None and not peer_source_id)
        or (has_frontier and peer_source_id and peer_phase is None)
        or (has_frontier and peer_phase == "frontier" and peer_source_id not in frontier_ids)
        or (has_frontier and peer_phase == "residual" and peer_source_id in frontier_ids)
        or (frontier_exhaustive is True and peer_phase == "residual")
        or (not has_frontier and peer_phase is not None)
    ):
        return False
    scout_cursor = value.get("scout_cursor")
    return bool(
        isinstance(scout_cursor, str)
        and (not scout_cursor or _SCOUT_CURSOR_RE.fullmatch(scout_cursor) is not None)
        and (
            "completed_peer_count" not in value
            or _persisted_counter_valid(value["completed_peer_count"])
        )
        and all(
            _persisted_counter_valid(value[key])
            for key in ("graph_revision", "duration_ms", "candidate_count", "merge_count", "edge_count")
        )
    )


def _relation_frontier_pending(item: JsonObject) -> bool:
    if item.get("request_id"):
        return True
    if _exact_job(item):
        return True
    progress = item.get("relation_progress")
    if not isinstance(progress, dict) or "frontier_peer_ids" not in progress:
        return True
    frontier_ids = progress.get("frontier_peer_ids")
    frontier_index = progress.get("frontier_index")
    return bool(
        progress.get("peer_phase") == "frontier"
        or isinstance(frontier_ids, list)
        and isinstance(frontier_index, int)
        and frontier_index < len(frontier_ids)
    )


def _provider_guarded(state: JsonObject, job: JsonObject | None) -> bool:
    return bool(job and job.get("status") == "claimed" and state.get("provider_protocol") ==
                {"claim_id": job["claim_id"], "job_id": job["job_id"]})


def _cooperative_routine(state: JsonObject, active: JsonObject | None) -> bool:
    if not _provider_guarded(state, active) or not _background_job(active):
        return False
    if not _exact_job(active):
        return True
    provider = state.get("relation_provider")
    return bool(isinstance(provider, dict) and provider.get("claim_id") == active["claim_id"]
                and provider.get("paused_id"))


def _dispatchable(item: JsonObject, instant: datetime, state: JsonObject) -> bool:
    return (item["status"] == "pending" and _retry_ready(item, instant)
            and (state.get("background_paused") is not True or not _background_job(item)))


def _provider_active(state: JsonObject, active: JsonObject | None) -> bool:
    if active is None:
        return False
    # Older non-checkpointed relation and coverage workers can yield only at
    # their claim boundary. New workers advertise per-call scheduling.
    if (not _provider_guarded(state, active)
            and (active.get("kind") == "relation_reconcile" or _background_job(active))):
        return True
    provider = state.get("relation_provider")
    return bool(isinstance(provider, dict)
                and provider.get("job_id") == active["job_id"]
                and provider.get("claim_id") == active["claim_id"]
                and provider.get("checkpoint_id"))


def _valid_owner_turn(value: JsonValue) -> bool:
    return isinstance(value, str) and (not value or _ID_RE.fullmatch(value) is not None)


def _valid_provider_protocol(value: JsonValue) -> bool:
    return (isinstance(value, dict) and set(value) == {"job_id", "claim_id"}
            and isinstance(value["job_id"], str) and _JOB_ID_RE.fullmatch(value["job_id"]) is not None
            and isinstance(value["claim_id"], str) and _CLAIM_ID_RE.fullmatch(value["claim_id"]) is not None)


def _valid_relation_provider(value: JsonValue) -> bool:
    return (isinstance(value, dict)
            and set(value) - {"paused_id", "ordinal", "closed"} == {"job_id", "claim_id", "served", "checkpoint_id", "last_ack"}
            and ("ordinal" not in value or _persisted_counter_valid(value["ordinal"]))
            and ("closed" not in value or (isinstance(value["closed"], list)
                 and all(isinstance(key, str) and _SHA256_RE.fullmatch(key) for key in value["closed"])
                 and len(set(value["closed"])) == len(value["closed"])))
            and ("paused_id" not in value or (not value["checkpoint_id"]
                 and isinstance(value["paused_id"], str) and _SHA256_RE.fullmatch(value["paused_id"])))
            and isinstance(value["job_id"], str) and _JOB_ID_RE.fullmatch(value["job_id"]) is not None
            and isinstance(value["claim_id"], str) and _CLAIM_ID_RE.fullmatch(value["claim_id"]) is not None
            and _persisted_counter_valid(value["served"])
            and (value["served"] >= 1 or value.get("ordinal") == 0)
            and all(isinstance(value[key], str) and (not value[key] or _SHA256_RE.fullmatch(value[key]))
                    for key in ("checkpoint_id", "last_ack"))
            and bool(value["checkpoint_id"] or value["last_ack"] or value.get("paused_id")))


def _background_job(item: JsonObject) -> bool:
    return bool(
        item.get("kind") == "source_coverage"
        or item.get("kind") == "relation_reconcile" and not item.get("request_id")
    )


def _background_failure_retryable(item: JsonObject) -> bool:
    errors = {item.get("error_code"), item.get("last_error_code")}
    return bool(
        item.get("kind") == "source_coverage" and errors & TRANSIENT_COVERAGE_ERRORS
        or item.get("kind") == "relation_reconcile"
        and not item.get("request_id")
        and errors & TRANSIENT_RECONCILIATION_ERRORS
    )


def _history_failure_retryable(item: JsonObject) -> bool:
    errors = {item.get("error_code"), item.get("last_error_code")}
    return bool(
        item.get("kind") in {"source_baseline", "evidence_interaction"}
        and errors & TRANSIENT_WORKER_ERRORS
        or _background_failure_retryable(item)
    )


def _job_priority(item: JsonObject) -> int:
    match item.get("kind"):
        case "evidence_interaction":
            return 0
        case "source_baseline":
            return 1
        case "source_coverage":
            return 3
        case "relation_reconcile":
            return 2 if _relation_frontier_pending(item) else 4
        case _:
            return 5


def _effective_job_rank(item: JsonObject, jobs: list[JsonObject]) -> tuple[int, int, int, int]:
    if item.get("kind") == "source_baseline" and any(
        candidate.get("kind") == "evidence_interaction"
        and candidate.get("status") == "pending"
        and all(candidate.get(key) == item.get(key) for key in (
            "source_id", "source_fingerprint", "artifact_generation", "parser_version",
        ))
        for candidate in jobs
    ):
        return 0, 1, 0, 0
    priority = _job_priority(item)
    if priority == 2:
        if item.get("request_id"):
            return priority, 0, 0, 0
        completed_at = str(item.get("relation_priority_at") or "") or max(
            (
                str(candidate.get("updated_at") or "")
                for candidate in jobs
                if candidate.get("kind") == "source_baseline"
                and candidate.get("status") == "complete"
                and candidate.get("source_id") == item.get("source_id")
                and candidate.get("artifact_generation") == item.get("artifact_generation")
            ),
            default=str(item.get("created_at") or ""),
        )
        completed_epoch = int(datetime.fromisoformat(completed_at.replace("Z", "+00:00")).timestamp())
        retry_rank = 0 if int(item.get("failure_count") or 0) > 0 else 1
        return priority, 1, retry_rank, -completed_epoch
    if priority == 3:
        return priority, 0, int(int(item.get("failure_count") or 0) == 0), 0
    if priority == 4:
        return priority, 0, int(int(item.get("failure_count") or 0) > 0), 0
    return priority, 0, 0, 0


def _yield_candidates(
    current: JsonObject,
    jobs: list[JsonObject],
    now: datetime | None = None,
) -> list[JsonObject]:
    instant = _utc(now)
    if current.get("fairness_slice") is True:
        return [
            item for item in jobs
            if item.get("status") == "pending"
            and _retry_ready(item, instant)
            and (
                _effective_job_rank(item, jobs)[0] < 2
                or (_job_priority(item) == 2 and bool(item.get("request_id")))
            )
        ]
    current_rank = _effective_job_rank(current, jobs)
    return [
        item for item in jobs
        if item.get("status") == "pending"
        and _retry_ready(item, instant)
        and _effective_job_rank(item, jobs) < current_rank
    ]


def _retry_ready(item: JsonObject, now: datetime) -> bool:
    failures = int(item.get("failure_count") or 0)
    if failures <= 0:
        return True
    delay_index = min(failures - 1, len(HISTORY_RETRY_BACKOFF_SECONDS) - 1)
    updated_at = datetime.fromisoformat(str(item["updated_at"]).replace("Z", "+00:00"))
    return now >= updated_at + timedelta(seconds=HISTORY_RETRY_BACKOFF_SECONDS[delay_index])


def _add_relation_receipt(target: JsonObject, value: JsonObject | None) -> None:
    source = _receipt(value)
    for key in ("duration_ms", "candidate_count", "merge_count", "edge_count"):
        target[key] = min(
            _MAX_PERSISTED_COUNTER,
            int(target.get(key) or 0) + int(source.get(key) or 0),
        )


def _relation_proposal(state: JsonObject, proposal_id: str) -> tuple[JsonObject, JsonObject]:
    for item in _jobs(state):
        receipt = item.get("receipt")
        proposal = receipt.get("relation_proposal") if isinstance(receipt, dict) else None
        if isinstance(proposal, dict) and proposal.get("proposal_id") == proposal_id:
            if not _relation_proposal_valid(proposal):
                break
            return item, proposal
    raise HistoryJobError("history_relation_proposal_missing")


def _stale_relation_proposals(
    jobs: list[JsonObject],
    source_id: str,
    *,
    keep_generation: str = "",
) -> int:
    changed = 0
    for item in jobs:
        receipt = item.get("receipt")
        proposal = receipt.get("relation_proposal") if isinstance(receipt, dict) else None
        if not isinstance(proposal, dict) or proposal.get("state") not in {"awaiting_user", "applying"}:
            continue
        relations = proposal.get("relations")
        refs = (
            ref
            for relation in relations if isinstance(relations, list) and isinstance(relation, dict)
            for ref in relation.get("support_refs", []) if isinstance(ref, dict)
        )
        if not any(
            ref.get("source_id") == source_id
            and (not keep_generation or ref.get("generation") != keep_generation)
            for ref in refs
        ):
            continue
        proposal["state"] = "stale"
        item["updated_at"] = _timestamp()
        changed += 1
    return changed


def _relation_proposal_valid(value: JsonObject) -> bool:
    version = value.get("version")
    expected_fields = {
        "version", "proposal_id", "state", "request_summary", "node_ids",
        "relations", "reconciliation_patch",
    } | ({"outcome"} if version == 2 else set())
    if version not in {1, 2} or set(value) != expected_fields:
        return False
    proposal_id = value.get("proposal_id")
    state = value.get("state")
    summary = value.get("request_summary")
    node_ids = value.get("node_ids")
    relations = value.get("relations")
    patch = value.get("reconciliation_patch")
    if (
        not isinstance(proposal_id, str)
        or _PROPOSAL_ID_RE.fullmatch(proposal_id) is None
        or state not in (
            _RELATION_ACTION_STATES | ({"no_relation"} if version == 1 else _RELATION_OUTCOME_STATES)
        )
        or not isinstance(summary, str)
        or not 1 <= len(summary) <= 500
        or scrub_sensitive_text(summary) != summary
        or not isinstance(node_ids, list)
        or not 2 <= len(node_ids) <= MAX_RELATION_REVIEW_NODES
        or len(set(node_ids)) != len(node_ids)
        or any(not isinstance(item, str) or _NODE_ID_RE.fullmatch(item) is None for item in node_ids)
        or not isinstance(relations, list)
        or len(relations) > MAX_RELATION_REVIEW_NODES
        or not isinstance(patch, dict)
        or len(json.dumps(value, ensure_ascii=False).encode("utf-8")) > 64 * 1024
    ):
        return False
    raw_edges = patch.get("edges")
    if (
        set(patch) != {"version", "graph_revision", "trigger_source_id", "trigger_generation", "merges", "edges"}
        or patch.get("version") != 1
        or not isinstance(patch.get("graph_revision"), int)
        or isinstance(patch.get("graph_revision"), bool)
        or not isinstance(patch.get("trigger_source_id"), str)
        or not isinstance(patch.get("trigger_generation"), str)
        or patch.get("merges") != []
        or not isinstance(raw_edges, list)
        or len(raw_edges) != len(relations)
        or ((state in _RELATION_ACTION_STATES) != (len(relations) > 0))
        or (
            version == 2
            and not _relation_outcome_valid(value.get("outcome"), len(relations))
        )
    ):
        return False
    for relation, edge in zip(relations, raw_edges, strict=True):
        if not _relation_item_valid(relation, edge):
            return False
    return True


def _relation_outcome_valid(value: JsonValue, relation_count: int) -> bool:
    if not isinstance(value, dict) or set(value) != _RELATION_OUTCOME_FIELDS:
        return False
    if any(not _persisted_counter_valid(item) for item in value.values()):
        return False
    candidate_count = int(value["candidate_count"])
    disposition_count = sum(int(value[key]) for key in (
        "proposed_relation_count", "already_supported_count", "same_entity_count",
        "confirmed_distinct_count", "evidence_gap_count", "reviewer_rejected_count",
    ))
    return bool(
        disposition_count == candidate_count
        and relation_count <= int(value["proposed_relation_count"])
        and (relation_count > 0) == (int(value["proposed_relation_count"]) > 0)
        and int(value["recovery_attempt_count"]) <= candidate_count
        and int(value["recovery_selected_count"]) <= candidate_count * 24
    )


def _relation_item_valid(item: JsonValue, edge: JsonValue) -> bool:
    if not isinstance(item, dict) or not isinstance(edge, dict):
        return False
    if set(item) != {
        "source", "source_label", "target", "target_label", "relation", "status", "support_refs",
    } or set(edge) != {"source", "target", "relation", "status", "support_refs"}:
        return False
    if any(item.get(key) != edge.get(key) for key in ("source", "target", "relation", "status", "support_refs")):
        return False
    if (
        _NODE_ID_RE.fullmatch(str(item.get("source") or "")) is None
        or _NODE_ID_RE.fullmatch(str(item.get("target") or "")) is None
        or item.get("source") == item.get("target")
        or item.get("relation") not in {
            "defines", "supports", "contradicts", "qualifies", "uses", "implements", "derives",
            "evaluates", "produces", "measures", "compares", "extends", "cites", "part_of", "related",
        }
        or item.get("status") not in {"supported", "contested"}
        or any(
            not isinstance(item.get(key), str)
            or not 1 <= len(item[key]) <= 120
            or scrub_sensitive_text(item[key]) != item[key]
            for key in ("source_label", "target_label")
        )
    ):
        return False
    refs = item.get("support_refs")
    if not isinstance(refs, list) or not 2 <= len(refs) <= 8:
        return False
    for ref in refs:
        if not isinstance(ref, dict) or set(ref) != {"source_id", "generation", "evidence_ids"}:
            return False
        evidence_ids = ref.get("evidence_ids")
        try:
            validate_source_id(str(ref.get("source_id") or ""))
        except ValueError:
            return False
        if (
            not isinstance(ref.get("generation"), str)
            or _ID_RE.fullmatch(ref["generation"]) is None
            or not isinstance(evidence_ids, list)
            or not 1 <= len(evidence_ids) <= 24
            or len(set(evidence_ids)) != len(evidence_ids)
            or any(not isinstance(evidence_id, str) or _EVIDENCE_ID_RE.fullmatch(evidence_id) is None for evidence_id in evidence_ids)
        ):
            return False
    return True


def _trim(jobs: list[JsonObject]) -> None:
    if len(jobs) <= MAX_HISTORY_JOBS:
        return
    terminal = [item for item in jobs if item.get("status") in {"complete", "failed", "superseded"}]
    terminal.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    baseline_receipts: list[JsonObject] = []
    reconciliation_receipts: list[JsonObject] = []
    seen_sources: set[str] = set()
    reconciled_sources: set[str] = set()
    for item in terminal:
        source_id = str(item.get("source_id") or "")
        receipt = item.get("receipt")
        if (
            len(baseline_receipts) < MAX_BASELINE_RECEIPTS
            and source_id not in seen_sources
            and item.get("kind") == "source_baseline"
            and isinstance(receipt, dict)
            and receipt.get("baseline_complete") is True
        ):
            baseline_receipts.append(item)
            seen_sources.add(source_id)
        if (
            len(reconciliation_receipts) < MAX_RECONCILIATION_RECEIPTS
            and source_id not in reconciled_sources
            and item.get("kind") == "relation_reconcile"
            and not item.get("request_id")
            and item.get("status") == "complete"
        ):
            reconciliation_receipts.append(item)
            reconciled_sources.add(source_id)
    keep_terminal = {
        str(item.get("job_id") or "")
        for item in [*baseline_receipts, *reconciliation_receipts, *terminal[:MAX_TERMINAL_JOBS]]
    }
    jobs[:] = [
        item for item in jobs
        if item.get("status") not in {"complete", "failed", "superseded"}
        or str(item.get("job_id") or "") in keep_terminal
    ]
    if len(jobs) > MAX_HISTORY_JOBS:
        raise HistoryJobError("history_job_queue_full")


def _utc(value: datetime | None) -> datetime:
    instant = value or datetime.now(tz=UTC)
    return instant.astimezone(UTC)


def _timestamp(value: datetime | None = None) -> str:
    return _utc(value).replace(microsecond=0).isoformat().replace("+00:00", "Z")
