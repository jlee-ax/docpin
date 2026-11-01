from __future__ import annotations

import hashlib
import json
import secrets
import threading
from contextlib import AbstractContextManager, contextmanager, nullcontext
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from paper_agent.chunking import chunk_document
from paper_agent.full_structure import build_inventory, with_structure_metadata
from paper_agent.models import EVAL_PROFILE_ID, PARSER_VERSION, JobRecord, JsonObject, PaperUnderstanding, ParsedDocument, PreparePhase, SourceRef, normalized_text_fingerprint
from paper_agent.parsers.docling_adapter import DoclingAdapter, DoclingConfig
from paper_agent.parsers.pdfjs_cache import PdfJsCacheParser
from paper_agent.parsers.docling_windows import window_cache_key
from paper_agent.semantic_spine import pending_spine_job
from paper_agent.storage import PaperAgentStore, atomic_write_bytes, source_ref_from_state, utc_now, validate_source_id
from paper_agent.understanding import build_understanding

SourceStillActive = Callable[[str, str], bool]
ReserveStorage = Callable[[int], AbstractContextManager[None]]
PrepareProgress = Callable[[PreparePhase], None]
_PREPARING_SOURCES: set[tuple[Path, str]] = set()
_PREPARATION_LOCK = threading.Lock()


@dataclass(frozen=True, slots=True)
class PrepareOptions:
    cache_path: Path
    docling_config: DoclingConfig | None = None
    source_pdf_path: Path | None = None
    source_pdf_fingerprint: str = ""
    source_still_active: SourceStillActive | None = None
    reserve_storage: ReserveStorage | None = None
    progress: PrepareProgress | None = None


@dataclass(frozen=True, slots=True)
class PreparedRecord:
    record: JobRecord
    full_structure: JsonObject | None = None


@contextmanager
def source_preparation(sources_dir: Path, source_id: str) -> Iterator[bool]:
    key = (sources_dir.resolve(), source_id)
    # Docling releases its CPU slot before artifact publication is complete.
    with _PREPARATION_LOCK:
        owned = key not in _PREPARING_SOURCES
        if owned:
            _PREPARING_SOURCES.add(key)
    try:
        yield owned
    finally:
        if owned:
            with _PREPARATION_LOCK:
                _PREPARING_SOURCES.remove(key)


def prepare_source(sources_dir: Path, state: JsonObject, cache_path: Path | PrepareOptions) -> JobRecord:
    options = prepare_options(cache_path)
    source = source_ref_from_state(state)
    with source_preparation(sources_dir, source.source_id) as owned:
        if not owned:
            return empty_record(source.source_id, "pending_parser_cache", "docling_busy", source)
        return _prepare_source(sources_dir, source, options)


def _prepare_source(sources_dir: Path, source: SourceRef, options: PrepareOptions) -> JobRecord:
    store = PaperAgentStore(sources_dir)
    existing = store.read(source.source_id) if source.source_id else None
    if existing is not None and record_current_for_prepare(existing, options):
        if not is_structured_parser(existing.parser) or current_structured_artifacts(existing, store) is not None:
            report_prepare_progress(options, "artifacts_saved")
            return existing
    prepared = build_prepared_record(source, options)
    if prepared.record.error_code in {"docling_busy", "docling_source_stale"}:
        return prepared.record
    structure: JsonObject | None = None
    inventory: JsonObject | None = None
    if prepared.record.status == "ready" and prepared.full_structure is not None:
        structure = with_structure_metadata(
            prepared.full_structure,
            prepared.record.source_id,
            prepared.record.text_fingerprint,
            prepared.record.updated_at,
            prepared.record.artifact_generation,
        )
        inventory = build_inventory(structure)
        report_prepare_progress(options, "evidence_indexed")
    if (
        existing is not None
        and existing.artifact_generation
        and existing.artifact_generation != prepared.record.artifact_generation
        and current_structured_artifacts(existing, store) is not None
    ):
        store.archive_current_generation(existing)
    writes = prepare_writes(store, prepared.record, structure, inventory)
    with reserve_writes(writes, options):
        for path, body in writes:
            atomic_write_bytes(path, body)
    if prepared.record.status == "ready" and prepared.full_structure is not None:
        report_prepare_progress(options, "artifacts_saved")
    return prepared.record


def clone_structured_generation(
    sources_dir: Path,
    state: JsonObject,
    source_record: JobRecord,
    options: PrepareOptions,
) -> JobRecord:
    """Publish one byte-identical alias without rerunning the document parser."""
    source = source_ref_from_state(state)
    if source.source_type != "pdf" or not source.source_id or source.source_id == source_record.source_id:
        raise ValueError("structured alias source is invalid")
    with source_preparation(sources_dir, source.source_id) as owned:
        if not owned:
            return empty_record(source.source_id, "pending_parser_cache", "docling_busy", source)
        return _clone_structured_generation(sources_dir, source, source_record, options)


def _clone_structured_generation(
    sources_dir: Path, source: SourceRef, source_record: JobRecord, options: PrepareOptions,
) -> JobRecord:
    store = PaperAgentStore(sources_dir)
    existing = store.read(source.source_id)
    if (
        existing is not None
        and existing.parser == source_record.parser
        and existing.text_fingerprint == source_record.text_fingerprint
        and current_structured_artifacts(existing, store) is not None
    ):
        return existing
    artifacts = generation_structured_artifacts(source_record, store)
    if artifacts is None:
        raise ValueError("structured alias artifacts are invalid")
    now = utc_now()
    generation = secrets.token_hex(16)
    record = replace(
        source_record,
        source_id=source.source_id,
        source_name=source.name,
        updated_at=now,
        artifact_generation=generation,
    )
    structure = {
        **artifacts[0],
        "source_id": source.source_id,
        "created_at": now,
        "artifact_generation": generation,
    }
    document = artifacts[1].get("document")
    if not isinstance(document, dict):
        raise ValueError("structured alias inventory is invalid")
    inventory = {
        **artifacts[1],
        "document": {**document, "artifact_generation": generation},
    }
    if (
        existing is not None
        and existing.artifact_generation
        and existing.artifact_generation != generation
        and current_structured_artifacts(existing, store) is not None
    ):
        store.archive_current_generation(existing)
    writes = prepare_writes(store, record, structure, inventory)
    with reserve_writes(writes, options):
        for path, body in writes:
            atomic_write_bytes(path, body)
    return record


def status_for_source(sources_dir: Path, source_id: str, state: JsonObject, cache_path: Path | PrepareOptions | None = None) -> JobRecord:
    source = source_ref_from_state(state)
    store = PaperAgentStore(sources_dir)
    validate_source_id(source_id)
    if source.source_id and source.source_id != source_id:
        return empty_record(source_id, "source_mismatch", "source_mismatch")
    stored = store.read(source_id)
    if stored is not None:
        if cache_path is not None and stored.status == "ready" and not record_current_for_prepare(stored, prepare_options(cache_path)):
            return empty_record(source_id, "pending_parser_cache", "parser_profile_changed", source)
        if is_structured_parser(stored.parser) and current_structured_artifacts(stored, store) is None:
            return empty_record(source_id, "missing", "structured_artifacts_stale", source)
        return stored
    return empty_record(source_id, "missing", None)


def prepare_options(cache_path: Path | PrepareOptions) -> PrepareOptions:
    if isinstance(cache_path, PrepareOptions):
        return cache_path
    return PrepareOptions(cache_path=cache_path)


def build_record(source: SourceRef, options: PrepareOptions) -> JobRecord:
    return build_prepared_record(source, options).record


def build_prepared_record(source: SourceRef, options: PrepareOptions) -> PreparedRecord:
    if source.source_type != "pdf":
        return PreparedRecord(empty_record(source.source_id, "unsupported_source_type", "unsupported_source_type", source))
    if options.docling_config is not None:
        docling = parse_with_docling(source, options)
        return docling
    parsed = PdfJsCacheParser().parse(options.cache_path)
    if parsed is None:
        return PreparedRecord(empty_record(source.source_id, "pending_parser_cache", "pdfjs_cache_missing", source))
    return PreparedRecord(record_from_parsed(source, parsed), parsed.full_structure)


def parse_with_docling(source: SourceRef, options: PrepareOptions) -> PreparedRecord:
    if options.source_pdf_path is None or not options.source_pdf_fingerprint:
        return PreparedRecord(empty_record(source.source_id, "pending_parser_cache", "docling_source_not_app_owned", source))
    page_count = 0
    try:
        metadata = json.loads(options.cache_path.read_bytes())
        if metadata.get("source_id") == source.source_id and type(metadata.get("page_count")) is int:
            page_count = metadata["page_count"]
    except (OSError, ValueError, AttributeError):
        pass
    checkpoint_dir = options.cache_path.parent / "paper-agent" / f"{source.source_id}.docling-parts" / window_cache_key(options.source_pdf_fingerprint, options.docling_config.parser_id, page_count)
    result = DoclingAdapter(options.docling_config).parse_pdf(
        options.source_pdf_path, source.source_id, options.progress,
        **({"page_count": page_count, "checkpoint_dir": checkpoint_dir,
            "still_current": lambda: not options.source_still_active or options.source_still_active(source.source_id, options.source_pdf_fingerprint),
            "reserve_storage": options.reserve_storage} if page_count > 200 else {}),
    )
    if result.document is None:
        return PreparedRecord(empty_record(source.source_id, "pending_parser_cache", result.error_code or "docling_unavailable", source))
    if options.source_still_active is not None and not options.source_still_active(source.source_id, options.source_pdf_fingerprint):
        return PreparedRecord(empty_record(source.source_id, "pending_parser_cache", "docling_source_stale", source))
    return PreparedRecord(record_from_parsed(source, result.document), result.document.full_structure)


def record_from_parsed(source: SourceRef, parsed: ParsedDocument) -> JobRecord:
    chunks = chunk_document(parsed.pages, parsed.blocks)
    text_fingerprint = normalized_text_fingerprint("\n".join(page.text for page in parsed.pages))
    page_count = max((page.page for page in parsed.pages), default=0)
    if parsed.full_structure is not None:
        page_count = max(page_count, max((int(page.get("page") or 0) for page in parsed.full_structure.get("pages", [])), default=0))
        page_count = max(page_count, int(parsed.full_structure.get("page_count") or 0))
    return JobRecord(
        version=1,
        source_id=source.source_id,
        source_type=source.source_type,
        source_name=source.name,
        status="ready",
        parser=parsed.parser,
        page_count=page_count,
        chunk_count=len(chunks),
        chunks=chunks,
        understanding=build_understanding(source.name, parsed.parser, parsed.pages, parsed.blocks),
        document_text_truncated=parsed.document_text_truncated,
        error_code=None,
        updated_at=utc_now(),
        text_fingerprint=text_fingerprint,
        parser_version=parser_version_for(parsed.parser),
        eval_profile_id=EVAL_PROFILE_ID,
        artifact_generation=secrets.token_hex(16),
    )


def file_fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parser_version_for(parser: str) -> str:
    if parser == "pdfjs_cache":
        return PARSER_VERSION
    return parser


def empty_record(
    source_id: str,
    status: str,
    error_code: str | None,
    source: SourceRef | None = None,
) -> JobRecord:
    source_type = source.source_type if source is not None else "empty"
    source_name = source.name if source is not None else ""
    return JobRecord(
        version=1,
        source_id=source_id,
        source_type=source_type,
        source_name=source_name,
        status=status,
        parser=None,
        page_count=0,
        chunk_count=0,
        chunks=(),
        understanding=build_understanding(source_name) if source_name else PaperUnderstanding.empty(),
        document_text_truncated=False,
        error_code=error_code,
        updated_at=utc_now(),
    )


def record_current_for_prepare(record: JobRecord, options: PrepareOptions) -> bool:
    if record.status != "ready" or record.understanding.is_empty or not record.has_full_chunks or not record.text_fingerprint:
        return False
    if record.parser_version != parser_version_for(record.parser or "") or record.eval_profile_id != EVAL_PROFILE_ID:
        return False
    if is_docling_parser(record.parser):
        if not record.artifact_generation:
            return False
        if record.understanding.method not in {"docling_structure_v1", "docling_text_v1"}:
            return False
        return options.docling_config is None or record.parser == options.docling_config.parser_id
    if record.parser == "pdfjs_cache":
        if record.understanding.method != "pdfjs_text_v1":
            return False
        if options.docling_config is not None:
            return False
        return not pdfjs_cache_changed(record, options.cache_path)
    return False


def is_docling_parser(parser: str | None) -> bool:
    return isinstance(parser, str) and parser.startswith("docling_")


def is_structured_parser(parser: str | None) -> bool:
    return isinstance(parser, str) and parser != "pdfjs_cache"


def current_structured_artifacts(record: JobRecord, store: PaperAgentStore) -> tuple[JsonObject, JsonObject] | None:
    if (
        record.status != "ready"
        or not record.has_structured_evidence
        or not record.parser
        or not record.text_fingerprint
        or not record.artifact_generation
    ):
        return None
    return validated_structured_artifacts(
        record,
        store.read_structure(record.source_id),
        store.read_inventory(record.source_id),
    )


def generation_structured_artifacts(record: JobRecord, store: PaperAgentStore) -> tuple[JsonObject, JsonObject] | None:
    if (
        record.status != "ready"
        or not record.has_structured_evidence
        or not record.parser
        or not record.text_fingerprint
        or not record.artifact_generation
    ):
        return None
    return validated_structured_artifacts(
        record,
        store.read_generation_structure(record.source_id, record.artifact_generation),
        store.read_generation_inventory(record.source_id, record.artifact_generation),
    )


def validated_structured_artifacts(
    record: JobRecord,
    structure: JsonObject | None,
    inventory: JsonObject | None,
) -> tuple[JsonObject, JsonObject] | None:
    if (
        record.status != "ready"
        or not record.has_structured_evidence
        or not record.parser
        or not record.text_fingerprint
        or not record.artifact_generation
    ):
        return None
    if not isinstance(structure, dict) or not isinstance(inventory, dict):
        return None
    document = inventory.get("document") if isinstance(inventory.get("document"), dict) else {}
    if (
        structure.get("source_id") != record.source_id
        or structure.get("parser") != record.parser
        or structure.get("source_fingerprint") != record.text_fingerprint
        or structure.get("artifact_generation") != record.artifact_generation
        or document.get("parser") != record.parser
        or document.get("source_fingerprint_prefix") != record.text_fingerprint[:12]
        or document.get("artifact_generation") != record.artifact_generation
    ):
        return None
    return structure, inventory


def pdfjs_cache_changed(record: JobRecord, cache_path: Path) -> bool:
    if not cache_path.exists():
        return False
    parsed = PdfJsCacheParser().parse(cache_path)
    if parsed is None:
        return False
    fingerprint = normalized_text_fingerprint("\n".join(page.text for page in parsed.pages))
    return fingerprint != record.text_fingerprint


def prepare_writes(store: PaperAgentStore, record: JobRecord, structure: JsonObject | None, inventory: JsonObject | None) -> list[tuple[Path, bytes]]:
    writes: list[tuple[Path, bytes]] = []
    if structure is not None and inventory is not None:
        writes.append((store.structure_path_for(record.source_id), json_bytes(structure)))
        writes.append((store.inventory_path_for(record.source_id), json_bytes(inventory)))
        writes.append(
            (
                store.spine_job_path_for(record.source_id),
                json_bytes(pending_spine_job(record.source_id, record.text_fingerprint, record.artifact_generation)),
            )
        )
    writes.append((store.path_for(record.source_id), json_bytes(record.to_json(include_chunk_text=True))))
    return writes


def json_bytes(data: JsonObject) -> bytes:
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")


def reserve_writes(writes: list[tuple[Path, bytes]], options: PrepareOptions) -> AbstractContextManager[None]:
    if options.reserve_storage is None:
        return nullcontext()
    delta = sum(path_delta(path, len(body)) for path, body in writes)
    return options.reserve_storage(delta)


def report_prepare_progress(options: PrepareOptions, phase: PreparePhase) -> None:
    if options.progress is not None:
        options.progress(phase)


def path_delta(path: Path, next_size: int) -> int:
    old_size = path.stat().st_size if path.exists() else 0
    return max(0, next_size - old_size)
