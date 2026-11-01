from __future__ import annotations

import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Final

from paper_agent.history import EDGE_RELATIONS, EDGE_STATUSES, NODE_KINDS
from paper_agent.models import JsonObject, scrub_sensitive_text
from paper_agent.storage import utc_now
from paper_agent.structure_common import node_list, string_value

SPINE_VERSION: Final = 1
SPINE_CLAIM_SECONDS: Final = 15 * 60
SPINE_RETRY_DELAYS_SECONDS: Final = (0, 30, 2 * 60)
SPINE_RETRY_WINDOW_SECONDS: Final = 30 * 60
MAX_SPINE_CARDS: Final = 24
MAX_CARD_SUMMARY_CHARS: Final = 1200
MAX_CARD_EVIDENCE_IDS: Final = 16
MAX_CARD_ARTIFACT_IDS: Final = 8
MAX_CARD_UNRESOLVED: Final = 8
MAX_CARD_LINKS: Final = 8
MAX_LINK_RELATION_CHARS: Final = 120
MAX_CARD_LABEL_CHARS: Final = 120
MAX_CARD_ALIASES: Final = 8
MAX_UNRESOLVED_CHARS: Final = 240
MAX_SPINE_BYTES: Final = 64 * 1024
SPINE_KEY_RE: Final = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
EVIDENCE_ID_RE: Final = re.compile(r"^(doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}$")
ARTIFACT_KINDS: Final = frozenset({"equation", "table", "figure", "caption"})
SPINE_ERROR_RE: Final = re.compile(r"^[a-z][a-z0-9_]{0,79}$")
RETRYABLE_SPINE_ERRORS: Final = frozenset({
    "semantic_spine_generation_failed",
    "semantic_spine_process_failed",
    "semantic_spine_rejected",
    "semantic_spine_reviewer_failed",
    "semantic_spine_submission_failed",
    "semantic_spine_submission_interrupted",
    "semantic_spine_submission_missing",
    "semantic_spine_timeout",
    "semantic_spine_transport_failed",
    "semantic_spine_worker_failed",
})
LEGACY_CARD_KEYS: Final = frozenset({"key", "summary", "evidence_ids", "artifact_ids", "unresolved", "links"})
ENRICHED_CARD_KEYS: Final = frozenset({*LEGACY_CARD_KEYS, "label", "kind", "aliases"})
LEGACY_LINK_KEYS: Final = frozenset({"target", "relation"})
ENRICHED_LINK_KEYS: Final = frozenset({*LEGACY_LINK_KEYS, "status", "evidence_ids"})


class SpineError(ValueError):
    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def pending_spine_job(source_id: str, source_fingerprint: str, artifact_generation: str) -> JsonObject:
    return {
        "version": SPINE_VERSION,
        "source_id": source_id,
        "source_fingerprint": source_fingerprint,
        "artifact_generation": artifact_generation,
        "status": "pending",
        "attempt_count": 0,
        "updated_at": utc_now(),
    }


def recover_claimed_spine_job(job: JsonObject | None) -> JsonObject | None:
    if not isinstance(job, dict) or job.get("status") != "claimed":
        return None
    source_id = string_value(job.get("source_id"))
    source_fingerprint = string_value(job.get("source_fingerprint"))
    artifact_generation = string_value(job.get("artifact_generation"))
    if not source_id or not source_fingerprint or not artifact_generation:
        return None
    recovered = pending_spine_job(source_id, source_fingerprint, artifact_generation)
    recovered["attempt_count"] = max(0, integer_value(job.get("attempt_count"), 1) - 1)
    first_failure_at = timestamp_value(job.get("first_failure_at"))
    if first_failure_at:
        recovered["first_failure_at"] = first_failure_at
    if isinstance(job.get("recovery"), dict):
        recovered["recovery"] = job["recovery"]
    return recovered


def spine_job_is_current(job: JsonObject | None, source_id: str, source_fingerprint: str, artifact_generation: str) -> bool:
    return bool(
        isinstance(job, dict)
        and job.get("source_id") == source_id
        and job.get("source_fingerprint") == source_fingerprint
        and job.get("artifact_generation") == artifact_generation
    )


def current_spine_artifact(
    artifact: JsonObject | None,
    *,
    source_id: str,
    source_fingerprint: str,
    artifact_generation: str,
) -> JsonObject | None:
    if not isinstance(artifact, dict):
        return None
    if (
        artifact.get("version") != SPINE_VERSION
        or artifact.get("source_id") != source_id
        or artifact.get("source_fingerprint") != source_fingerprint
        or artifact.get("artifact_generation") != artifact_generation
    ):
        return None
    spine = artifact.get("spine")
    if not isinstance(spine, dict):
        return None
    try:
        validate_review(spine, {str(card.get("key") or "") for card in object_list(spine.get("cards"))})
    except SpineError:
        return None
    return artifact


def public_spine(artifact: JsonObject) -> JsonObject:
    spine = artifact.get("spine")
    return {
        "version": SPINE_VERSION,
        "source_id": string_value(artifact.get("source_id")),
        "artifact_generation": string_value(artifact.get("artifact_generation")),
        "cards": object_list(spine.get("cards")) if isinstance(spine, dict) else [],
        "review": spine.get("review") if isinstance(spine, dict) and isinstance(spine.get("review"), dict) else {},
        "created_at": string_value(artifact.get("created_at")),
    }


def spine_knowledge_patch(
    spine: object,
    *,
    source_id: str,
    artifact_generation: str,
) -> JsonObject | None:
    """Translate one fully reviewed enriched Spine without another semantic pass."""
    if not isinstance(spine, dict):
        return None
    cards = object_list(spine.get("cards"))
    if not cards or any(set(card) != ENRICHED_CARD_KEYS for card in cards):
        return None
    keys = {string_value(card.get("key")) for card in cards}
    if len(keys) != len(cards) or "" in keys:
        return None
    nodes: list[JsonObject] = []
    edges: list[JsonObject] = []
    for card in cards:
        key = string_value(card.get("key"))
        evidence_ids = [item for item in card.get("evidence_ids", []) if isinstance(item, str)]
        nodes.append({
            "key": key,
            "label": string_value(card.get("label")),
            "kind": string_value(card.get("kind")),
            "summary": string_value(card.get("summary")),
            "aliases": [item for item in card.get("aliases", []) if isinstance(item, str)],
            "evidence_ids": evidence_ids,
        })
        for link in object_list(card.get("links")):
            if set(link) != ENRICHED_LINK_KEYS or string_value(link.get("target")) not in keys:
                return None
            edges.append({
                "source": key,
                "target": string_value(link.get("target")),
                "relation": string_value(link.get("relation")),
                "status": string_value(link.get("status")),
                "evidence_ids": [item for item in link.get("evidence_ids", []) if isinstance(item, str)],
            })
    return {
        "version": 1,
        "source_id": source_id,
        "artifact_generation": artifact_generation,
        "nodes": nodes,
        "edges": edges,
    }


def spine_status(
    job: JsonObject | None,
    artifact: JsonObject | None,
    *,
    source_id: str,
    source_fingerprint: str,
    artifact_generation: str,
) -> tuple[str, JsonObject | None]:
    current = current_spine_artifact(
        artifact,
        source_id=source_id,
        source_fingerprint=source_fingerprint,
        artifact_generation=artifact_generation,
    )
    if current is not None:
        return "ready", public_spine(current)
    if not spine_job_is_current(job, source_id, source_fingerprint, artifact_generation):
        return "pending", None
    status = string_value(job.get("status"))
    if status == "claimed" and (claim_expired(job) or job.get("foreground_paused") is True):
        return "pending", None
    if status == "deferred":
        return "pending", None
    return status if status in {"pending", "claimed", "failed"} else "pending", None


def terminal_spine_failure(
    job: JsonObject | None,
    *,
    source_id: str,
    source_fingerprint: str,
    artifact_generation: str,
) -> str:
    if (
        not spine_job_is_current(job, source_id, source_fingerprint, artifact_generation)
        or string_value(job.get("status")) != "failed"
    ):
        return ""
    error_code = string_value(job.get("error_code"))
    return error_code if SPINE_ERROR_RE.fullmatch(error_code) else "semantic_spine_worker_failed"


def claim_spine_job(
    job: JsonObject | None,
    artifact: JsonObject | None,
    *,
    source_id: str,
    source_fingerprint: str,
    artifact_generation: str,
    worker: str,
    now: datetime | None = None,
) -> tuple[JsonObject | None, JsonObject | None]:
    if not worker or len(worker.encode("utf-8")) > 128 or scrub_sensitive_text(worker) != worker:
        raise SpineError("paper_agent_spine_worker_invalid")
    current = current_spine_artifact(
        artifact,
        source_id=source_id,
        source_fingerprint=source_fingerprint,
        artifact_generation=artifact_generation,
    )
    if current is not None:
        return None, None
    instant = utc_datetime(now)
    if spine_job_is_current(job, source_id, source_fingerprint, artifact_generation):
        status = string_value(job.get("status"))
        if status == "claimed" and not claim_expired(job, now=instant):
            return None, None
        if status == "failed":
            return None, None
        if status == "deferred" and not retry_due(job, now=instant):
            return None, None
        attempt_count = integer_value(job.get("attempt_count"), 0)
    else:
        attempt_count = 0
    claim_id = secrets.token_hex(16)
    expires_at = instant + timedelta(seconds=SPINE_CLAIM_SECONDS)
    next_job: JsonObject = {
        "version": SPINE_VERSION,
        "source_id": source_id,
        "source_fingerprint": source_fingerprint,
        "artifact_generation": artifact_generation,
        "status": "claimed",
        "attempt_count": attempt_count + 1,
        "claim_id": claim_id,
        "worker": worker,
        "claimed_at": timestamp(instant),
        "lease_expires_at": expires_at.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "updated_at": utc_now(),
    }
    first_failure_at = timestamp_value(job.get("first_failure_at")) if isinstance(job, dict) else ""
    if first_failure_at:
        next_job["first_failure_at"] = first_failure_at
    if spine_job_is_current(job, source_id, source_fingerprint, artifact_generation) and isinstance(job.get("recovery"), dict):
        next_job["recovery"] = job["recovery"]
    claim: JsonObject = {
        "claim_id": claim_id,
        "source_id": source_id,
        "artifact_generation": artifact_generation,
        "lease_expires_at": next_job["lease_expires_at"],
    }
    return next_job, claim


def validate_claim(job: JsonObject | None, *, source_id: str, artifact_generation: str, claim_id: str) -> None:
    if (
        not isinstance(job, dict)
        or job.get("status") != "claimed"
        or job.get("source_id") != source_id
        or job.get("artifact_generation") != artifact_generation
        or job.get("claim_id") != claim_id
        or claim_expired(job)
    ):
        raise SpineError("paper_agent_spine_claim_invalid", 409)


def heartbeat_spine_job(
    job: JsonObject | None,
    *,
    source_id: str,
    artifact_generation: str,
    claim_id: str,
) -> JsonObject:
    validate_claim(job, source_id=source_id, artifact_generation=artifact_generation, claim_id=claim_id)
    renewed = dict(job or {})
    expires_at = datetime.now(tz=UTC) + timedelta(seconds=SPINE_CLAIM_SECONDS)
    renewed["lease_expires_at"] = expires_at.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    renewed["updated_at"] = utc_now()
    return renewed


def verified_spine_artifact(
    raw_spine: object,
    structure: JsonObject,
    *,
    source_id: str,
    source_fingerprint: str,
    artifact_generation: str,
) -> JsonObject:
    clean_cards = validated_spine_cards(raw_spine, structure)
    clean_review = validate_review(raw_spine, {str(card["key"]) for card in clean_cards})
    return {
        "version": SPINE_VERSION,
        "source_id": source_id,
        "source_fingerprint": source_fingerprint,
        "artifact_generation": artifact_generation,
        "created_at": utc_now(),
        "spine": {"cards": clean_cards, "review": clean_review},
    }


def validated_spine_cards(raw_spine: object, structure: JsonObject) -> list[JsonObject]:
    if not isinstance(raw_spine, dict):
        raise SpineError("paper_agent_spine_invalid")
    if len(json.dumps(raw_spine, ensure_ascii=False).encode("utf-8")) > MAX_SPINE_BYTES:
        raise SpineError("paper_agent_spine_invalid")
    nodes = node_list(structure)
    kind_by_id = {string_value(node.get("id")): string_value(node.get("kind")) for node in nodes}
    cards = object_list(raw_spine.get("cards"))
    if not 1 <= len(cards) <= MAX_SPINE_CARDS:
        raise SpineError("paper_agent_spine_invalid")
    keys: set[str] = set()
    clean_cards: list[JsonObject] = []
    enriched_cards: list[bool] = []
    for card in cards:
        card_keys = set(card)
        if card_keys not in {LEGACY_CARD_KEYS, ENRICHED_CARD_KEYS}:
            raise SpineError("paper_agent_spine_invalid")
        enriched = card_keys == ENRICHED_CARD_KEYS
        enriched_cards.append(enriched)
        key = plain_text(card.get("key"), 64)
        summary = plain_text(card.get("summary"), MAX_CARD_SUMMARY_CHARS)
        if SPINE_KEY_RE.fullmatch(key) is None or key in keys or not summary:
            raise SpineError("paper_agent_spine_invalid")
        evidence_ids = id_list(card.get("evidence_ids"), MAX_CARD_EVIDENCE_IDS, kind_by_id)
        artifact_ids = id_list(card.get("artifact_ids"), MAX_CARD_ARTIFACT_IDS, kind_by_id, allow_empty=True)
        if not evidence_ids or not set(artifact_ids).issubset(evidence_ids):
            raise SpineError("paper_agent_spine_invalid")
        if any(kind_by_id[node_id] not in ARTIFACT_KINDS for node_id in artifact_ids):
            raise SpineError("paper_agent_spine_invalid")
        unresolved = text_list(card.get("unresolved"), MAX_CARD_UNRESOLVED, MAX_UNRESOLVED_CHARS)
        raw_links = object_list(card.get("links"))
        if len(raw_links) > MAX_CARD_LINKS:
            raise SpineError("paper_agent_spine_invalid")
        links: list[JsonObject] = []
        for link in raw_links:
            expected_link_keys = ENRICHED_LINK_KEYS if enriched else LEGACY_LINK_KEYS
            if set(link) != expected_link_keys:
                raise SpineError("paper_agent_spine_invalid")
            target = plain_text(link.get("target"), 64)
            relation = plain_text(link.get("relation"), MAX_LINK_RELATION_CHARS)
            if SPINE_KEY_RE.fullmatch(target) is None or not relation:
                raise SpineError("paper_agent_spine_invalid")
            clean_link: JsonObject = {"target": target, "relation": relation}
            if enriched:
                status = plain_text(link.get("status"), 16)
                if relation not in EDGE_RELATIONS or status not in EDGE_STATUSES:
                    raise SpineError("paper_agent_spine_invalid")
                clean_link.update({
                    "status": status,
                    "evidence_ids": id_list(link.get("evidence_ids"), MAX_CARD_EVIDENCE_IDS, kind_by_id),
                })
            links.append(clean_link)
        keys.add(key)
        clean_card: JsonObject = {
            "key": key,
            "summary": summary,
            "evidence_ids": evidence_ids,
            "artifact_ids": artifact_ids,
            "unresolved": unresolved,
            "links": links,
        }
        if enriched:
            label = plain_text(card.get("label"), MAX_CARD_LABEL_CHARS)
            kind = plain_text(card.get("kind"), 16)
            aliases = text_list(card.get("aliases"), MAX_CARD_ALIASES, MAX_CARD_LABEL_CHARS)
            if kind not in NODE_KINDS or len({item.casefold() for item in aliases}) != len(aliases):
                raise SpineError("paper_agent_spine_invalid")
            clean_card.update({"label": label, "kind": kind, "aliases": aliases})
        clean_cards.append(clean_card)
    if any(enriched_cards) and not all(enriched_cards):
        raise SpineError("paper_agent_spine_invalid")
    if any(str(link.get("target") or "") not in keys for card in clean_cards for link in object_list(card.get("links"))):
        raise SpineError("paper_agent_spine_invalid")
    if all(enriched_cards):
        cards_by_key = {string_value(card.get("key")): card for card in clean_cards}
        seen_edges: set[tuple[str, str, str]] = set()
        for card in clean_cards:
            source_key = string_value(card.get("key"))
            for link in object_list(card.get("links")):
                target_key = string_value(link.get("target"))
                signature = (source_key, target_key, string_value(link.get("relation")))
                allowed_ids = {
                    *card.get("evidence_ids", []),
                    *cards_by_key[target_key].get("evidence_ids", []),
                }
                if (
                    source_key == target_key
                    or signature in seen_edges
                    or any(item not in allowed_ids for item in link.get("evidence_ids", []))
                ):
                    raise SpineError("paper_agent_spine_invalid")
                seen_edges.add(signature)
    return clean_cards


def validated_spine_recovery(raw: object, structure: JsonObject) -> JsonObject:
    cards = validated_spine_cards(raw, structure)
    if set(raw) != {"cards", "review"} or any(set(card) != ENRICHED_CARD_KEYS for card in cards):
        raise SpineError("paper_agent_spine_invalid")
    review = raw.get("review")
    if not isinstance(review, dict) or review.get("accepted") is not False:
        raise SpineError("paper_agent_spine_invalid")
    keys = {str(card["key"]) for card in cards}
    audits = []
    for item in object_list(review.get("card_audits")):
        key = plain_text(item.get("key"), 64)
        issues = text_list(item.get("issues"), 16, 240)
        if key not in keys or type(item.get("accepted")) is not bool or (item["accepted"] and issues):
            raise SpineError("paper_agent_spine_invalid")
        audits.append({"key": key, "accepted": item["accepted"], "issues": issues})
    issues = text_list(review.get("issues"), 16, 240)
    if len(audits) != len(keys) or {str(item["key"]) for item in audits} != keys or (not issues and all(item["accepted"] for item in audits)):
        raise SpineError("paper_agent_spine_invalid")
    return {"cards": cards, "review": {"accepted": False, "card_audits": audits, "issues": issues}}


def validate_review(spine: JsonObject, keys: set[str]) -> JsonObject:
    review = spine.get("review")
    if not isinstance(review, dict) or review.get("accepted") is not True or text_list(review.get("issues"), 16, 240):
        raise SpineError("paper_agent_spine_invalid")
    audits = object_list(review.get("card_audits"))
    if len(audits) != len(keys):
        raise SpineError("paper_agent_spine_invalid")
    clean_audits: list[JsonObject] = []
    seen: set[str] = set()
    for audit in audits:
        key = plain_text(audit.get("key"), 64)
        issues = text_list(audit.get("issues"), 16, 240)
        if key not in keys or key in seen or audit.get("accepted") is not True or issues:
            raise SpineError("paper_agent_spine_invalid")
        seen.add(key)
        clean_audits.append({"key": key, "accepted": True, "issues": []})
    if seen != keys:
        raise SpineError("paper_agent_spine_invalid")
    return {"accepted": True, "card_audits": clean_audits, "issues": []}


def completed_spine_job(
    job: JsonObject,
    status: str,
    error_code: str = "",
    *,
    now: datetime | None = None,
) -> JsonObject:
    if status not in {"ready", "failed"}:
        raise SpineError("paper_agent_spine_invalid")
    instant = utc_datetime(now)
    result: JsonObject = {
        "version": SPINE_VERSION,
        "source_id": string_value(job.get("source_id")),
        "source_fingerprint": string_value(job.get("source_fingerprint")),
        "artifact_generation": string_value(job.get("artifact_generation")),
        "status": status,
        "attempt_count": integer_value(job.get("attempt_count"), 1),
        "updated_at": timestamp(instant),
    }
    if status == "failed":
        if isinstance(job.get("recovery"), dict):
            result["recovery"] = job["recovery"]
        code = error_code.strip() if isinstance(error_code, str) and SPINE_ERROR_RE.fullmatch(error_code.strip()) else "semantic_spine_worker_failed"
        attempt_count = integer_value(job.get("attempt_count"), 1)
        first_failure = parsed_timestamp(job.get("first_failure_at")) or parsed_timestamp(job.get("claimed_at")) or instant
        retry_index = attempt_count - 1
        within_window = instant - first_failure <= timedelta(seconds=SPINE_RETRY_WINDOW_SECONDS)
        if code in RETRYABLE_SPINE_ERRORS and within_window and 0 <= retry_index < len(SPINE_RETRY_DELAYS_SECONDS):
            result.update({
                "status": "deferred",
                "error_code": code,
                "first_failure_at": timestamp(first_failure),
                "next_attempt_at": timestamp(instant + timedelta(seconds=SPINE_RETRY_DELAYS_SECONDS[retry_index])),
            })
        else:
            result["error_code"] = code
    return result


def claim_expired(job: JsonObject, *, now: datetime | None = None) -> bool:
    raw = job.get("lease_expires_at")
    if not isinstance(raw, str):
        return True
    try:
        expires = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return True
    return expires <= utc_datetime(now)


def retry_due(job: JsonObject, *, now: datetime | None = None) -> bool:
    if string_value(job.get("status")) != "deferred":
        return True
    retry_at = parsed_timestamp(job.get("next_attempt_at"))
    return retry_at is not None and retry_at <= utc_datetime(now)


def parsed_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo is not None else None


def timestamp_value(value: object) -> str:
    parsed = parsed_timestamp(value)
    return timestamp(parsed) if parsed is not None else ""


def timestamp(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def utc_datetime(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(tz=UTC)
    if value.tzinfo is None:
        raise SpineError("paper_agent_spine_invalid")
    return value.astimezone(UTC)


def object_list(value: object) -> list[JsonObject]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def integer_value(value: object, default: int) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else default


def id_list(value: object, limit: int, kind_by_id: dict[str, str], *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or len(value) > limit:
        raise SpineError("paper_agent_spine_invalid")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or EVIDENCE_ID_RE.fullmatch(item) is None or item not in kind_by_id or item in result:
            raise SpineError("paper_agent_spine_invalid")
        result.append(item)
    if not result and not allow_empty:
        raise SpineError("paper_agent_spine_invalid")
    return result


def text_list(value: object, limit: int, char_limit: int) -> list[str]:
    if not isinstance(value, list) or len(value) > limit:
        raise SpineError("paper_agent_spine_invalid")
    return [plain_text(item, char_limit) for item in value]


def plain_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        raise SpineError("paper_agent_spine_invalid")
    text = value.strip()
    if not text or len(text) > limit or scrub_sensitive_text(text) != text or "#/" in text:
        raise SpineError("paper_agent_spine_invalid")
    return text
