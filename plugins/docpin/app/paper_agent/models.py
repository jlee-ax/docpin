from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Final, Literal, TypeAlias, assert_never

from scripts.credential_boundary import redact_auth_credentials

JsonValue: TypeAlias = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]
JsonObject: TypeAlias = dict[str, JsonValue]
BBox: TypeAlias = tuple[float, float, float, float]

MAX_CHUNKS: Final = 200
MAX_PDF_PAGES: Final = 10_000
MAX_CHUNK_CHARS: Final = 1800
MAX_PREVIEW_CHARS: Final = 240
MAX_UNDERSTANDING_ITEMS: Final = 8
MAX_UNDERSTANDING_TEXT: Final = 360
PARSER_VERSION: Final = "pdfjs_cache_v1"
# Bump when normalized structure or inventory semantics change so stale artifacts are rebuilt.
EVAL_PROFILE_ID: Final = "extractive-evidence-v3"
SchemaVersion: TypeAlias = Literal[1]
SourceType: TypeAlias = Literal["pdf", "empty"]
JobStatus: TypeAlias = Literal["missing", "pending_parser_cache", "ready", "unsupported_source_type", "source_mismatch"]
PreparePhase: TypeAlias = Literal[
    "parser_submitted",
    "parser_running",
    "structure_normalized",
    "evidence_indexed",
    "artifacts_saved",
]

def scrub_sensitive_text(text: str) -> str:
    text = re.sub(r"[\ud800-\udfff]", "", text)
    text = re.sub(r"data:image/[A-Za-z0-9.+-]+;base64,[A-Za-z0-9+/=_-]+", "[image omitted]", text)
    text = re.sub(r"/(?:Users|tmp|private|var|home|etc|Applications|Volumes)(?:/[^\s\"']*)?", "[local-path]", text)
    text = re.sub(r"/data/uploads/[^\s\"']+", "[upload-path]", text)
    return redact_auth_credentials(text, "[secret]")


@dataclass(frozen=True, slots=True)
class SourceRef:
    source_id: str
    source_type: SourceType
    name: str


@dataclass(frozen=True, slots=True)
class PageText:
    page: int
    text: str
    text_truncated: bool


@dataclass(frozen=True, slots=True)
class Chunk:
    chunk_id: str
    page_start: int
    page_end: int
    char_count: int
    text_preview: str
    text: str = ""
    label: str = ""
    section_title: str = ""
    bbox: BBox = ()
    source_ref: str = ""


@dataclass(frozen=True, slots=True)
class DocumentBlock:
    label: str
    page: int
    text_preview: str
    text: str = ""
    bbox: BBox = ()
    self_ref: str = ""


@dataclass(frozen=True, slots=True)
class PaperUnderstanding:
    method: str
    title: str
    dates: tuple[str, ...]
    outline: tuple[str, ...]
    key_points: tuple[str, ...]
    limitations: tuple[str, ...]
    title_source: str = ""

    @classmethod
    def empty(cls) -> "PaperUnderstanding":
        return cls(method="not_prepared", title="", dates=(), outline=(), key_points=(), limitations=(), title_source="")

    @property
    def is_empty(self) -> bool:
        return not self.title and not self.dates and not self.outline and not self.key_points

    def to_json(self) -> JsonObject:
        return {
            "method": scrub_sensitive_text(self.method),
            "title": scrub_sensitive_text(self.title),
            "title_source": scrub_sensitive_text(self.title_source),
            "dates": [scrub_sensitive_text(date) for date in self.dates],
            "outline": [scrub_sensitive_text(item) for item in self.outline],
            "key_points": [scrub_sensitive_text(item) for item in self.key_points],
            "limitations": [scrub_sensitive_text(item) for item in self.limitations],
        }


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    parser: str
    pages: tuple[PageText, ...]
    document_text_truncated: bool
    blocks: tuple[DocumentBlock, ...] = ()
    full_structure: JsonObject | None = None


@dataclass(frozen=True, slots=True)
class JobRecord:
    version: SchemaVersion
    source_id: str
    source_type: SourceType
    source_name: str
    status: JobStatus
    parser: str | None
    page_count: int
    chunk_count: int
    chunks: tuple[Chunk, ...]
    understanding: PaperUnderstanding
    document_text_truncated: bool
    error_code: str | None
    updated_at: str
    text_fingerprint: str = ""
    parser_version: str = PARSER_VERSION
    eval_profile_id: str = EVAL_PROFILE_ID
    artifact_generation: str = ""

    @property
    def ready_level(self) -> str:
        match self.status:
            case "ready":
                return "extractive_eval_ready" if self.has_structured_evidence else "text_ready"
            case "pending_parser_cache":
                return "text_missing"
            case "unsupported_source_type":
                return "unsupported_source_type"
            case "source_mismatch":
                return "source_mismatch"
            case "missing":
                return "missing"
            case unreachable:
                assert_never(unreachable)

    @property
    def readiness_state(self) -> str:
        match self.status:
            case "ready":
                return "extractive_eval_ready" if self.has_structured_evidence else "text_ready"
            case "unsupported_source_type":
                return "unsupported_source_type"
            case "missing" | "pending_parser_cache" | "source_mismatch":
                return "degraded"
            case unreachable:
                assert_never(unreachable)

    @property
    def has_full_chunks(self) -> bool:
        return bool(self.chunks) and all(chunk.text.strip() for chunk in self.chunks)

    @property
    def has_structured_evidence(self) -> bool:
        return self.parser not in (None, "pdfjs_cache") and self.has_full_chunks

    def readiness_json(self) -> JsonObject:
        text_ready = self.status == "ready" and self.page_count > 0
        index_ready = text_ready and self.has_structured_evidence
        return {
            "state": self.readiness_state,
            "text_ready": text_ready,
            "index_ready": index_ready,
            "extractive_eval_ready": index_ready,
            "degraded": self.readiness_state == "degraded" or self.document_text_truncated,
            "unsupported_source_type": self.status == "unsupported_source_type",
        }

    def answer_modes(self) -> list[str]:
        return []

    def capabilities_json(self) -> JsonObject:
        full_chunks = self.has_full_chunks
        structured_evidence = self.has_structured_evidence
        return {
            "full_chunks": full_chunks,
            "lexical_retrieval": False,
            "question_context": structured_evidence,
            "inventory_context": structured_evidence,
            "evidence_resolver": structured_evidence,
            "extractive_answer": False,
            "semantic_memory": False,
            "llm_answer": False,
        }

    def to_json(self, include_chunks: bool = True, include_chunk_text: bool = False) -> JsonObject:
        data: JsonObject = {
            "version": self.version,
            "source_id": self.source_id,
            "source_type": self.source_type,
            "source_name": scrub_sensitive_text(self.source_name),
            "status": self.status,
            "ready_level": self.ready_level,
            "readiness_state": self.readiness_state,
            "readiness": self.readiness_json(),
            "answer_modes": self.answer_modes(),
            "capabilities": self.capabilities_json(),
            "parser": self.parser,
            "page_count": self.page_count,
            "chunk_count": self.chunk_count,
            "understanding": self.understanding.to_json(),
            "document_text_truncated": self.document_text_truncated,
            "error_code": scrub_sensitive_text(self.error_code) if self.error_code else None,
            "updated_at": self.updated_at,
            "text_fingerprint": self.text_fingerprint,
            "parser_version": self.parser_version,
            "eval_profile_id": self.eval_profile_id,
            "artifact_generation": self.artifact_generation,
        }
        if include_chunks:
            chunks: list[JsonObject] = []
            for chunk in self.chunks:
                item: JsonObject = {
                    "chunk_id": chunk.chunk_id,
                    "page_start": chunk.page_start,
                    "page_end": chunk.page_end,
                    "char_count": chunk.char_count,
                    "evidence_id": evidence_id_for(self.text_fingerprint, chunk.chunk_id),
                    "text_preview": scrub_sensitive_text(chunk.text_preview),
                    "text_available": bool(chunk.text.strip()),
                }
                if chunk.label:
                    item["label"] = scrub_sensitive_text(chunk.label)
                if chunk.section_title:
                    item["section_title"] = scrub_sensitive_text(chunk.section_title)
                if chunk.bbox:
                    item["bbox"] = bbox_to_json(chunk.bbox)
                if chunk.source_ref:
                    item["source_ref"] = scrub_sensitive_text(chunk.source_ref)
                if include_chunk_text:
                    item["text"] = scrub_sensitive_text(chunk.text)
                chunks.append(item)
            data["chunks"] = chunks
        return data


def normalized_text_fingerprint(text: str) -> str:
    normalized = " ".join(text.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def evidence_id_for(text_fingerprint: str, chunk_id: str) -> str:
    fingerprint = text_fingerprint or "missing"
    digest = hashlib.sha256(f"{fingerprint}:{chunk_id}".encode("utf-8")).hexdigest()
    return f"ev-{digest[:16]}"


def bbox_to_json(bbox: BBox) -> JsonObject:
    left, top, right, bottom = bbox
    return {"l": left, "t": top, "r": right, "b": bottom}
