from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from paper_agent.models import JsonObject, JsonValue, scrub_sensitive_text
from paper_agent.storage import atomic_write_bytes, validate_source_id

HISTORY_BATCH_SCHEMA: Final = 2
MAX_HISTORY_BATCH_JOBS: Final = 512
MAX_HISTORY_BATCH_TERMINAL: Final = 100
MAX_HISTORY_BATCH_SUBMISSIONS: Final = 8
MAX_USER_VISIBLE_SPINE_BURST: Final = 2
_SHA256_RE: Final = re.compile(r"^[0-9a-f]{64}$")
_SUBMISSION_ID_RE: Final = re.compile(r"^[0-9a-f]{32}$")
_ERROR_RE: Final = re.compile(r"^[a-z][a-z0-9_]{0,79}$")
_JOB_ID_RE: Final = re.compile(r"^hb-[0-9a-f]{24}$")
_GENERATION_RE: Final = re.compile(r"^[A-Za-z0-9._:-]{1,160}$")
_TIMESTAMP_RE: Final = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_JOB_FIELDS: Final = {
    "job_id", "source_id", "source_fingerprint", "name", "deduplicated", "status",
    "attempt_count", "created_at", "updated_at", "artifact_generation", "error_code",
    "resume_status", "submission_ids", "user_visible", "spine_claim_count",
}
_WRITE_LOCK: Final = threading.RLock()


@dataclass(frozen=True, slots=True)
class HistoryBatchInput:
    source_id: str
    source_fingerprint: str
    name: str
    deduplicated: bool
    submission_id: str = ""


@dataclass(frozen=True, slots=True)
class HistoryBatchError(ValueError):
    code: str

    def __str__(self) -> str:
        return self.code


class HistoryBatchQueue:
    """Persist the small server-owned PDF-to-History preparation queue."""

    __slots__ = ("path",)

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def enqueue(self, value: HistoryBatchInput, *, reactivate_terminal: bool = True) -> str:
        checked = _checked_input(value)
        job_id = _job_id(checked.source_fingerprint)
        with _WRITE_LOCK:
            state = self._load()
            jobs = _jobs(state)
            existing = next((item for item in jobs if item.get("job_id") == job_id), None)
            if existing is None:
                now = _timestamp()
                item: JsonObject = {
                    "job_id": job_id,
                    "source_id": checked.source_id,
                    "source_fingerprint": checked.source_fingerprint,
                    "name": checked.name,
                    "deduplicated": checked.deduplicated,
                    "status": "pending",
                    "attempt_count": 0,
                    "created_at": now,
                    "updated_at": now,
                    "user_visible": bool(checked.submission_id),
                }
                if checked.submission_id:
                    item["submission_ids"] = [checked.submission_id]
                jobs.append(item)
            else:
                if not reactivate_terminal and existing.get("status") in {"failed", "superseded"}:
                    return job_id
                reactivating = existing.get("status") in {"failed", "superseded", "complete"}
                existing.update({
                    "source_id": checked.source_id,
                    "name": checked.name,
                })
                existing["deduplicated"] = existing.get("deduplicated") is True or checked.deduplicated
                if reactivating:
                    _settle(existing, "pending")
                    for key in ("error_code", "artifact_generation", "resume_status"):
                        existing.pop(key, None)
                    existing["user_visible"] = bool(checked.submission_id)
                elif checked.submission_id:
                    existing["user_visible"] = True
                elif "user_visible" not in existing:
                    existing["user_visible"] = False
                if checked.submission_id:
                    submission_ids = _submission_ids(existing)
                    if checked.submission_id not in submission_ids:
                        submission_ids.append(checked.submission_id)
                    existing["submission_ids"] = submission_ids[-MAX_HISTORY_BATCH_SUBMISSIONS:]
            _trim(jobs)
            self._commit(state)
        return job_id

    def require_capacity(self, source_fingerprint: str) -> None:
        if _SHA256_RE.fullmatch(source_fingerprint) is None:
            raise HistoryBatchError("history_batch_input_invalid")
        job_id = _job_id(source_fingerprint)
        with _WRITE_LOCK:
            jobs = _jobs(self._load())
            if any(item.get("job_id") == job_id for item in jobs):
                return
            prospective = [dict(item) for item in jobs]
            prospective.append({"job_id": job_id, "status": "pending", "updated_at": _timestamp()})
            _trim(prospective)

    def claim(self) -> JsonObject | None:
        with _WRITE_LOCK:
            state = self._load()
            jobs = _jobs(state)
            if state.get("paused") is True or any(item.get("status") == "claimed" for item in jobs):
                return None
            item = next((item for item in jobs if item.get("status") == "pending"), None)
            if item is None:
                return None
            item["status"] = "claimed"
            item["attempt_count"] = int(item.get("attempt_count") or 0) + 1
            item["updated_at"] = _timestamp()
            item.pop("error_code", None)
            self._commit(state)
            return dict(item)

    def recover_claims(self) -> int:
        with _WRITE_LOCK:
            state = self._load()
            claimed = [item for item in _jobs(state) if item.get("status") == "claimed"]
            for item in claimed:
                _settle(item, "pending")
            if claimed:
                self._commit(state)
            return len(claimed)

    def await_history(self, job_id: str, artifact_generation: str) -> None:
        if _GENERATION_RE.fullmatch(artifact_generation) is None:
            raise HistoryBatchError("history_batch_generation_invalid")
        self._transition(job_id, {"claimed", "pending"}, "history_pending", artifact_generation=artifact_generation)

    def prepared(self, job_id: str, artifact_generation: str) -> JsonObject:
        """Bind prepared artifacts while preserving a concurrent item control."""
        if _GENERATION_RE.fullmatch(artifact_generation) is None:
            raise HistoryBatchError("history_batch_generation_invalid")
        with _WRITE_LOCK:
            state = self._load()
            item = next((value for value in _jobs(state) if value.get("job_id") == job_id), None)
            if item is None:
                raise HistoryBatchError("history_batch_job_invalid")
            match item.get("status"):
                case "claimed" | "pending":
                    _settle(item, "history_pending")
                case "paused":
                    item["resume_status"] = "history_pending"
                    item["updated_at"] = _timestamp()
                case "superseded":
                    pass
                case _:
                    raise HistoryBatchError("history_batch_job_invalid")
            item["artifact_generation"] = artifact_generation
            self._commit(state)
            return dict(item)

    def complete(self, job_id: str) -> None:
        self._transition(job_id, {"pending", "claimed", "history_pending", "failed", "complete"}, "complete")

    def defer(self, job_id: str, error_code: str) -> None:
        self._transition(job_id, {"claimed"}, "pending", error_code=_checked_error(error_code))

    def fail(self, job_id: str, error_code: str) -> None:
        self._transition(
            job_id,
            {"claimed", "pending", "history_pending"},
            "failed",
            error_code=_checked_error(error_code),
        )

    def retry(self, job_id: str) -> None:
        self._transition(job_id, {"failed"}, "pending")

    def pause(self, job_id: str) -> JsonObject:
        with _WRITE_LOCK:
            state = self._load()
            item = next((value for value in _jobs(state) if value.get("job_id") == job_id), None)
            if item is None:
                raise HistoryBatchError("history_batch_job_invalid")
            match item.get("status"):
                case "pending" | "claimed":
                    item["resume_status"] = "pending"
                    _settle(item, "paused")
                case "history_pending":
                    item["resume_status"] = "history_pending"
                    _settle(item, "paused")
                case "paused":
                    pass
                case _:
                    raise HistoryBatchError("history_batch_job_invalid")
            self._commit(state)
            return dict(item)

    def resume_job(self, job_id: str) -> JsonObject:
        with _WRITE_LOCK:
            state = self._load()
            item = next((value for value in _jobs(state) if value.get("job_id") == job_id), None)
            if item is None:
                raise HistoryBatchError("history_batch_job_invalid")
            match item.get("status"):
                case "paused":
                    resume_status = item.get("resume_status")
                    _settle(item, "history_pending" if resume_status == "history_pending" else "pending")
                    item.pop("resume_status", None)
                case "failed":
                    _settle(item, "pending")
                    item.pop("error_code", None)
                case "pending" | "history_pending":
                    pass
                case _:
                    raise HistoryBatchError("history_batch_job_invalid")
            self._commit(state)
            return dict(item)

    def supersede(self, job_id: str) -> JsonObject:
        with _WRITE_LOCK:
            state = self._load()
            item = next((value for value in _jobs(state) if value.get("job_id") == job_id), None)
            if item is None:
                raise HistoryBatchError("history_batch_job_invalid")
            match item.get("status"):
                case "pending" | "claimed" | "history_pending" | "paused" | "failed":
                    _settle(item, "superseded")
                    item.pop("resume_status", None)
                case "superseded":
                    pass
                case _:
                    raise HistoryBatchError("history_batch_job_invalid")
            self._commit(state)
            return dict(item)

    def processing_allowed(self, job_id: str) -> bool:
        return any(
            item.get("job_id") == job_id and item.get("status") in {"pending", "claimed"}
            for item in _jobs(self._load())
        )

    def spine_allowed(self, source_id: str, artifact_generation: str, *, claiming: bool = False) -> bool:
        state = self._load()
        return not any(
            item.get("source_id") == source_id
            and item.get("artifact_generation") == artifact_generation
            and (item.get("status") in {"paused", "superseded"}
                 or (claiming and state.get("paused") is True and item.get("status") == "history_pending"))
            for item in _jobs(state)
        )

    def active_source_ids(self) -> set[str]:
        return {
            source_id
            for item in _jobs(self._load())
            if item.get("status") in {"pending", "claimed", "history_pending", "paused"}
            and isinstance((source_id := item.get("source_id")), str)
        }

    def supersede_source(self, source_id: str) -> int:
        validate_source_id(source_id)
        with _WRITE_LOCK:
            state = self._load()
            matched = [
                item for item in _jobs(state)
                if item.get("source_id") == source_id
                and item.get("status") in {"pending", "claimed", "history_pending", "paused", "failed"}
            ]
            for item in matched:
                _settle(item, "superseded")
            if matched:
                self._commit(state)
            return len(matched)

    def stop_after_current(self) -> None:
        self._set_paused(True)

    def resume(self) -> None:
        self._set_paused(False)

    def unfinished(self) -> bool:
        return any(item.get("status") in {"pending", "claimed", "history_pending", "paused"} for item in _jobs(self._load()))

    def history_pending(self) -> list[JsonObject]:
        return [dict(item) for item in _jobs(self._load()) if item.get("status") == "history_pending"]

    def spine_candidates(self) -> list[JsonObject]:
        """Prioritize current Batch uploads without starving repair work."""
        state = self._load()
        pending = [item for item in _jobs(state) if item.get("status") == "history_pending"]
        pending.sort(key=lambda item: int(item.get("spine_claim_count") or 0))
        visible = [dict(item) for item in pending if _user_visible(item)]
        background = [dict(item) for item in pending if not _user_visible(item)]
        if visible and background and int(state.get("spine_user_streak") or 0) >= MAX_USER_VISIBLE_SPINE_BURST:
            return [*background, *visible]
        return [*visible, *background]

    def record_spine_claim(self, source_id: str) -> None:
        validate_source_id(source_id)
        with _WRITE_LOCK:
            state = self._load()
            pending = [item for item in _jobs(state) if item.get("status") == "history_pending"]
            claimed = next((item for item in pending if item.get("source_id") == source_id), None)
            if claimed is None:
                return
            claimed["spine_claim_count"] = int(claimed.get("spine_claim_count") or 0) + 1
            background_waiting = any(not _user_visible(item) for item in pending if item is not claimed)
            state["spine_user_streak"] = (
                min(MAX_USER_VISIBLE_SPINE_BURST, int(state.get("spine_user_streak") or 0) + 1)
                if _user_visible(claimed) and background_waiting
                else 0
            )
            state["updated_at"] = _timestamp()
            self._commit(state)

    def public_status(self) -> JsonObject:
        return self._status(user_visible_only=True)

    def runtime_status(self) -> JsonObject:
        return self._status(user_visible_only=False)

    def _status(self, *, user_visible_only: bool) -> JsonObject:
        state = self._load()
        jobs = [
            item for item in _jobs(state)
            if not user_visible_only or _user_visible(item)
        ]
        public_jobs: list[JsonObject] = []
        for item in jobs:
            public: JsonObject = {
                "job_id": item["job_id"],
                "source_id": item["source_id"],
                "name": item["name"],
                "deduplicated": item.get("deduplicated") is True,
                "status": item["status"],
                "attempt_count": int(item.get("attempt_count") or 0),
                "created_at": item["created_at"],
                "updated_at": item["updated_at"],
            }
            if isinstance(item.get("error_code"), str):
                public["error_code"] = item["error_code"]
            submission_ids = _submission_ids(item)
            if submission_ids:
                public["submission_ids"] = submission_ids
            public_jobs.append(public)
        return {
            "paused": state.get("paused") is True,
            "active": any(item.get("status") == "claimed" for item in jobs),
            "unfinished": sum(item.get("status") in {"pending", "claimed", "history_pending", "paused"} for item in jobs),
            "jobs": public_jobs,
        }

    def _set_paused(self, paused: bool) -> None:
        with _WRITE_LOCK:
            state = self._load()
            state["paused"] = paused
            state["updated_at"] = _timestamp()
            self._commit(state)

    def _transition(
        self,
        job_id: str,
        allowed: set[str],
        status: str,
        *,
        artifact_generation: str = "",
        error_code: str = "",
    ) -> None:
        with _WRITE_LOCK:
            state = self._load()
            item = next((value for value in _jobs(state) if value.get("job_id") == job_id), None)
            if item is None or item.get("status") not in allowed:
                raise HistoryBatchError("history_batch_job_invalid")
            _settle(item, status)
            if artifact_generation:
                item["artifact_generation"] = artifact_generation
            if error_code:
                item["error_code"] = error_code
            else:
                item.pop("error_code", None)
            _trim(_jobs(state))
            self._commit(state)

    def _load(self) -> JsonObject:
        with _WRITE_LOCK:
            if not self.path.exists():
                return {"version": HISTORY_BATCH_SCHEMA, "paused": False, "jobs": []}
            try:
                value: JsonValue = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                raise HistoryBatchError("history_batch_artifact_invalid") from None
            if (
                not isinstance(value, dict)
                or set(value) - {"version", "paused", "jobs", "updated_at", "spine_user_streak"}
                or isinstance(value.get("version"), bool)
                or value.get("version") not in {1, HISTORY_BATCH_SCHEMA}
                or not isinstance(value.get("paused"), bool)
                or (
                    "updated_at" in value
                    and _TIMESTAMP_RE.fullmatch(str(value.get("updated_at") or "")) is None
                )
                or (
                    "spine_user_streak" in value
                    and (
                        isinstance(value.get("spine_user_streak"), bool)
                        or not isinstance(value.get("spine_user_streak"), int)
                        or not 0 <= value["spine_user_streak"] <= MAX_USER_VISIBLE_SPINE_BURST
                    )
                )
            ):
                raise HistoryBatchError("history_batch_artifact_invalid")
            raw_jobs = value.get("jobs")
            if not isinstance(raw_jobs, list) or len(raw_jobs) > MAX_HISTORY_BATCH_JOBS:
                raise HistoryBatchError("history_batch_artifact_invalid")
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
                value["updated_at"] = _timestamp()
                self._commit(value)
            _jobs(value)
            return value

    def _commit(self, state: JsonObject) -> None:
        state["version"] = HISTORY_BATCH_SCHEMA
        body = json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
        try:
            atomic_write_bytes(self.path, body)
        except OSError:
            raise HistoryBatchError("history_batch_write_failed") from None


def _checked_input(value: HistoryBatchInput) -> HistoryBatchInput:
    try:
        validate_source_id(value.source_id)
    except ValueError:
        raise HistoryBatchError("history_batch_input_invalid") from None
    name = scrub_sensitive_text(value.name).strip()[:180]
    if (
        _SHA256_RE.fullmatch(value.source_fingerprint) is None
        or not name
        or not isinstance(value.deduplicated, bool)
        or (value.submission_id and _SUBMISSION_ID_RE.fullmatch(value.submission_id) is None)
    ):
        raise HistoryBatchError("history_batch_input_invalid")
    return HistoryBatchInput(
        value.source_id,
        value.source_fingerprint,
        name,
        value.deduplicated,
        value.submission_id,
    )


def _checked_error(value: str) -> str:
    return value if _ERROR_RE.fullmatch(value) else "history_batch_failed"


def _job_id(fingerprint: str) -> str:
    return f"hb-{hashlib.sha256(fingerprint.encode()).hexdigest()[:24]}"


def _jobs(state: JsonObject) -> list[JsonObject]:
    jobs = state.get("jobs")
    if (
        not isinstance(jobs, list)
        or len(jobs) > MAX_HISTORY_BATCH_JOBS
        or any(not isinstance(item, dict) or not _persisted_job_valid(item) for item in jobs)
        or len({str(item["job_id"]) for item in jobs}) != len(jobs)
    ):
        raise HistoryBatchError("history_batch_artifact_invalid")
    return jobs


def _persisted_job_valid(item: JsonObject) -> bool:
    attempt_count = item.get("attempt_count")
    submission_ids = item.get("submission_ids")
    name = item.get("name")
    source_id = item.get("source_id")
    fingerprint = item.get("source_fingerprint")
    if (
        set(item) - _JOB_FIELDS
        or not isinstance(source_id, str)
        or not isinstance(fingerprint, str)
        or _SHA256_RE.fullmatch(fingerprint) is None
        or not isinstance(item.get("job_id"), str)
        or _JOB_ID_RE.fullmatch(item["job_id"]) is None
        or item["job_id"] != _job_id(fingerprint)
        or not isinstance(name, str)
        or not name
        or len(name) > 180
        or scrub_sensitive_text(name).strip() != name
        or not isinstance(item.get("deduplicated"), bool)
        or (
            "user_visible" in item
            and not isinstance(item.get("user_visible"), bool)
        )
        or item.get("status") not in {
            "pending", "claimed", "history_pending", "paused", "complete", "failed", "superseded",
        }
        or isinstance(attempt_count, bool)
        or not isinstance(attempt_count, int)
        or attempt_count < 0
        or (
            "spine_claim_count" in item
            and (isinstance(item["spine_claim_count"], bool)
                 or not isinstance(item["spine_claim_count"], int)
                 or item["spine_claim_count"] < 0)
        )
        or _TIMESTAMP_RE.fullmatch(str(item.get("created_at") or "")) is None
        or _TIMESTAMP_RE.fullmatch(str(item.get("updated_at") or "")) is None
        or (
            "artifact_generation" in item
            and (
                not isinstance(item.get("artifact_generation"), str)
                or _GENERATION_RE.fullmatch(item["artifact_generation"]) is None
            )
        )
        or (
            "error_code" in item
            and _ERROR_RE.fullmatch(str(item.get("error_code") or "")) is None
        )
        or (
            "resume_status" in item
            and item.get("resume_status") not in {"pending", "history_pending"}
        )
        or (
            item.get("status") == "history_pending"
            and "artifact_generation" not in item
        )
        or (
            item.get("status") == "paused"
            and item.get("resume_status") == "history_pending"
            and "artifact_generation" not in item
        )
        or (
            "submission_ids" in item
            and (
                not isinstance(submission_ids, list)
                or len(submission_ids) > MAX_HISTORY_BATCH_SUBMISSIONS
                or any(
                    not isinstance(value, str) or _SUBMISSION_ID_RE.fullmatch(value) is None
                    for value in submission_ids
                )
                or len(set(submission_ids)) != len(submission_ids)
            )
        )
    ):
        return False
    try:
        validate_source_id(source_id)
    except ValueError:
        return False
    return True


def _submission_ids(item: JsonObject) -> list[str]:
    values = item.get("submission_ids")
    if not isinstance(values, list):
        return []
    return [value for value in values if isinstance(value, str) and _SUBMISSION_ID_RE.fullmatch(value)][
        -MAX_HISTORY_BATCH_SUBMISSIONS:
    ]


def _user_visible(item: JsonObject) -> bool:
    return item.get("user_visible") is True


def _settle(item: JsonObject, status: str) -> None:
    item["status"] = status
    item["updated_at"] = _timestamp()


def _trim(jobs: list[JsonObject]) -> None:
    if len(jobs) <= MAX_HISTORY_BATCH_JOBS:
        return
    terminal = [item for item in jobs if item.get("status") in {"complete", "failed", "superseded"}]
    terminal.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    keep = {str(item.get("job_id") or "") for item in terminal[:MAX_HISTORY_BATCH_TERMINAL]}
    jobs[:] = [
        item for item in jobs
        if item.get("status") not in {"complete", "failed", "superseded"}
        or str(item.get("job_id") or "") in keep
    ]
    if len(jobs) > MAX_HISTORY_BATCH_JOBS:
        raise HistoryBatchError("history_batch_queue_full")


def _timestamp() -> str:
    return datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
