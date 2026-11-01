from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from paper_agent.history import HistoryStoreError
from paper_agent.models import JsonObject, JsonValue

CHECKPOINT_IDENTITY_VERSION: Final = 1
MAX_CHECKPOINT_RESULT_BYTES: Final = 262_144
MAX_IDENTITY_BYTES: Final = 16_000_000
MAX_SQLITE_INTEGER: Final = 2**63 - 1
HEX_RE: Final = re.compile(r"^[0-9a-f]{64}$")
ID_RE: Final = re.compile(r"^[A-Za-z0-9._:@|/-]{1,320}$")
PHASE_RE: Final = re.compile(r"^[a-z][a-z0-9_:-]{0,79}$")
IDENTITY_KEYS: Final = {
    "version", "checkpoint_id", "job_id", "phase", "peer_identity", "cursor_identity",
    "call_ordinal", "relation_input_epoch", "relation_universe_digest", "authority_digest",
    "runtime_digest", "kernel_digest", "validator_digest", "spec_digest",
    "system_prompt_digest", "system_prompt_length", "prompt_digest", "prompt_length",
    "schema_digest", "schema_length", "image_digests",
}


def _encoded(value: JsonValue) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def _hex(value: JsonValue) -> str:
    if not isinstance(value, str) or HEX_RE.fullmatch(value) is None:
        raise HistoryStoreError("history_checkpoint_identity_invalid")
    return value


def _bounded_id(value: JsonValue, *, empty: bool = False) -> str:
    if not isinstance(value, str) or (not value and not empty) or len(value) > 320:
        raise HistoryStoreError("history_checkpoint_identity_invalid")
    if value and ID_RE.fullmatch(value) is None:
        raise HistoryStoreError("history_checkpoint_identity_invalid")
    return value


@dataclass(frozen=True, slots=True)
class CheckpointIdentity:
    checkpoint_id: str
    job_id: str
    phase: str
    peer_identity: str
    cursor_identity: str
    call_ordinal: int
    relation_input_epoch: int
    relation_universe_digest: str
    authority_digest: str
    runtime_digest: str
    kernel_digest: str
    validator_digest: str
    spec_digest: str
    system_prompt_digest: str
    system_prompt_length: int
    prompt_digest: str
    prompt_length: int
    schema_digest: str
    schema_length: int
    image_digests: tuple[str, ...]

    @classmethod
    def parse(cls, value: JsonObject) -> CheckpointIdentity:
        if set(value) != IDENTITY_KEYS or value.get("version") != CHECKPOINT_IDENTITY_VERSION:
            raise HistoryStoreError("history_checkpoint_identity_invalid")
        integers = tuple(value.get(key) for key in (
            "call_ordinal", "relation_input_epoch", "system_prompt_length", "prompt_length", "schema_length",
        ))
        images = value.get("image_digests")
        if (
            any(
                isinstance(item, bool) or not isinstance(item, int) or not 0 <= item <= MAX_SQLITE_INTEGER
                for item in integers
            )
            or any(int(item) > MAX_IDENTITY_BYTES for item in integers[2:])
            or not isinstance(images, list) or len(images) > 12
        ):
            raise HistoryStoreError("history_checkpoint_identity_invalid")
        parsed = cls(
            checkpoint_id=_hex(value.get("checkpoint_id")), job_id=_bounded_id(value.get("job_id")),
            phase=str(value.get("phase")), peer_identity=_bounded_id(value.get("peer_identity"), empty=True),
            cursor_identity=_bounded_id(value.get("cursor_identity"), empty=True),
            call_ordinal=int(integers[0]), relation_input_epoch=int(integers[1]),
            relation_universe_digest=_hex(value.get("relation_universe_digest")),
            authority_digest=_hex(value.get("authority_digest")),
            runtime_digest=_hex(value.get("runtime_digest")), kernel_digest=_hex(value.get("kernel_digest")),
            validator_digest=_hex(value.get("validator_digest")), spec_digest=_hex(value.get("spec_digest")),
            system_prompt_digest=_hex(value.get("system_prompt_digest")), system_prompt_length=int(integers[2]),
            prompt_digest=_hex(value.get("prompt_digest")), prompt_length=int(integers[3]),
            schema_digest=_hex(value.get("schema_digest")), schema_length=int(integers[4]),
            image_digests=tuple(_hex(item) for item in images),
        )
        if PHASE_RE.fullmatch(parsed.phase) is None or parsed.checkpoint_id != parsed.recomputed_id():
            raise HistoryStoreError("history_checkpoint_identity_invalid")
        return parsed

    def logical_payload(self) -> JsonValue:
        return [
            "docpin-history-relation-checkpoint", CHECKPOINT_IDENTITY_VERSION, self.job_id, self.phase,
            self.peer_identity, self.cursor_identity, self.call_ordinal, self.relation_input_epoch,
            self.relation_universe_digest, self.authority_digest, self.runtime_digest, self.kernel_digest,
            self.validator_digest, self.spec_digest, self.system_prompt_digest, self.system_prompt_length,
            self.prompt_digest, self.prompt_length, self.schema_digest, self.schema_length,
            list(self.image_digests),
        ]

    def recomputed_id(self) -> str:
        return hashlib.sha256(_encoded(self.logical_payload())).hexdigest()


@dataclass(frozen=True, slots=True)
class CheckpointResult:
    result_bytes: bytes
    result_digest: str

    @property
    def result_length(self) -> int:
        return len(self.result_bytes)

    @classmethod
    def parse(cls, value: JsonObject) -> CheckpointResult:
        if set(value) != {"result_bytes", "result_digest", "result_length"}:
            raise HistoryStoreError("history_checkpoint_result_invalid")
        encoded, length = value.get("result_bytes"), value.get("result_length")
        if not isinstance(encoded, str) or isinstance(length, bool) or not isinstance(length, int):
            raise HistoryStoreError("history_checkpoint_result_invalid")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise HistoryStoreError("history_checkpoint_result_invalid") from None
        if base64.b64encode(raw).decode() != encoded:
            raise HistoryStoreError("history_checkpoint_result_invalid")
        return cls.from_stored(raw, _hex(value.get("result_digest")), expected_length=length)

    @classmethod
    def from_stored(cls, raw: bytes, digest: str, *, expected_length: int | None = None) -> CheckpointResult:
        result = cls(raw, _hex(digest))
        if (
            (expected_length is not None and expected_length != result.result_length)
            or result.result_length > MAX_CHECKPOINT_RESULT_BYTES
            or hashlib.sha256(raw).hexdigest() != result.result_digest
        ):
            raise HistoryStoreError("history_checkpoint_result_invalid")
        try:
            parsed = json.loads(raw)
        except (UnicodeError, json.JSONDecodeError):
            raise HistoryStoreError("history_checkpoint_result_invalid") from None
        if not isinstance(parsed, dict):
            raise HistoryStoreError("history_checkpoint_result_invalid")
        return result

    def public(self) -> JsonObject:
        return {
            "result_bytes": base64.b64encode(self.result_bytes).decode(),
            "result_digest": self.result_digest,
            "result_length": self.result_length,
        }


@dataclass(frozen=True, slots=True)
class ClaimLease:
    job_id: str
    claim_id: str
    expires_at: datetime

    @property
    def snapshot(self) -> str:
        return self.expires_at.astimezone(UTC).isoformat().replace("+00:00", "Z")


def checkpoint_commit_id(identity: CheckpointIdentity, checkpoint_ids: tuple[str, ...], semantic_digest: str) -> str:
    if not checkpoint_ids or len(set(checkpoint_ids)) != len(checkpoint_ids):
        raise HistoryStoreError("history_checkpoint_commit_invalid")
    return hashlib.sha256(_encoded([
        "docpin-history-relation-commit", 1, identity.job_id, identity.relation_input_epoch,
        identity.relation_universe_digest, identity.authority_digest, list(checkpoint_ids), _hex(semantic_digest),
    ])).hexdigest()
