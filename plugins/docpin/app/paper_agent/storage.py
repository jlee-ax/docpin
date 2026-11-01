from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Final

from paper_agent.models import MAX_PDF_PAGES, Chunk, JobRecord, JsonObject, JsonValue, PaperUnderstanding, SourceRef

JOB_DIR: Final = "paper-agent"
GENERATION_DIR: Final = ".generations"
SOURCE_ID_RE: Final = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
GENERATION_RE: Final = re.compile(r"^[A-Za-z0-9._:-]{1,160}$")
MAX_VISUAL_RECEIPT_BYTES: Final = 1024


@dataclass(frozen=True, slots=True)
class PaperAgentStore:
    sources_dir: Path

    @property
    def root(self) -> Path:
        return self.sources_dir / JOB_DIR

    def path_for(self, source_id: str) -> Path:
        validate_source_id(source_id)
        return self.root / f"{source_id}.json"

    def structure_path_for(self, source_id: str) -> Path:
        validate_source_id(source_id)
        return self.root / f"{source_id}.structure.json"

    def inventory_path_for(self, source_id: str) -> Path:
        validate_source_id(source_id)
        return self.root / f"{source_id}.inventory.json"

    def spine_job_path_for(self, source_id: str) -> Path:
        validate_source_id(source_id)
        return self.root / f"{source_id}.spine.job.json"

    def spine_path_for(self, source_id: str) -> Path:
        validate_source_id(source_id)
        return self.root / f"{source_id}.spine.json"

    def experience_path_for(self, source_id: str) -> Path:
        validate_source_id(source_id)
        return self.root / f"{source_id}.experience.json"

    def generation_root_for(self, source_id: str, generation: str) -> Path:
        validate_source_id(source_id)
        validate_generation(generation)
        return self.root / GENERATION_DIR / source_id / generation

    def generation_path_for(self, source_id: str, generation: str, artifact: str) -> Path:
        if artifact not in {"record", "structure", "inventory", "spine"}:
            raise ValueError("generation artifact is invalid")
        return self.generation_root_for(source_id, generation) / f"{artifact}.json"

    def visual_page_path_for(self, source_id: str, page: int, scale: float | None = None) -> Path:
        validate_source_id(source_id)
        if type(page) is not int or page < 1 or page > MAX_PDF_PAGES:
            raise ValueError("page is invalid")
        root = self.root / f"{source_id}.visual"
        suffix = ""
        if scale is not None:
            if not isinstance(scale, int | float) or isinstance(scale, bool) or not 0.5 <= scale <= 2.0:
                raise ValueError("visual scale is invalid")
            suffix = f"-scale-{scale:.17g}"
        return root / f"page-{page:04d}{suffix}.png"

    def read(self, source_id: str) -> JobRecord | None:
        path = self.path_for(source_id)
        if not path.exists():
            return None
        with path.open(encoding="utf-8") as file:
            raw = json.load(file)
        if not isinstance(raw, dict):
            return None
        return job_from_json(raw)

    def read_generation(self, source_id: str, generation: str) -> JobRecord | None:
        archived = self.generation_path_for(source_id, generation, "record")
        raw = self.read_json_artifact(archived)
        record = job_from_json(raw) if isinstance(raw, dict) else None
        if record is not None and record.artifact_generation == generation:
            return record
        current = self.read(source_id)
        if current is not None and current.artifact_generation == generation:
            return current
        return None

    def write(self, record: JobRecord) -> None:
        body = json.dumps(record.to_json(include_chunk_text=True), ensure_ascii=False, indent=2).encode("utf-8")
        atomic_write_bytes(self.path_for(record.source_id), body)

    def read_structure(self, source_id: str) -> JsonObject | None:
        return self.read_json_artifact(self.structure_path_for(source_id))

    def read_generation_structure(self, source_id: str, generation: str) -> JsonObject | None:
        archived = self.generation_path_for(source_id, generation, "structure")
        if archived.is_file():
            return self.read_json_artifact(archived)
        current = self.read(source_id)
        path = (
            self.structure_path_for(source_id)
            if current is not None and current.artifact_generation == generation
            else archived
        )
        return self.read_json_artifact(path)

    def write_structure(self, source_id: str, data: JsonObject) -> None:
        self.write_json_artifact(self.structure_path_for(source_id), data)

    def read_inventory(self, source_id: str) -> JsonObject | None:
        return self.read_json_artifact(self.inventory_path_for(source_id))

    def read_generation_inventory(self, source_id: str, generation: str) -> JsonObject | None:
        archived = self.generation_path_for(source_id, generation, "inventory")
        if archived.is_file():
            return self.read_json_artifact(archived)
        current = self.read(source_id)
        path = (
            self.inventory_path_for(source_id)
            if current is not None and current.artifact_generation == generation
            else archived
        )
        return self.read_json_artifact(path)

    def write_inventory(self, source_id: str, data: JsonObject) -> None:
        self.write_json_artifact(self.inventory_path_for(source_id), data)

    def read_spine_job(self, source_id: str) -> JsonObject | None:
        return self.read_json_artifact(self.spine_job_path_for(source_id))

    def write_spine_job(self, source_id: str, data: JsonObject) -> None:
        self.write_json_artifact(self.spine_job_path_for(source_id), data)

    def read_spine(self, source_id: str) -> JsonObject | None:
        return self.read_json_artifact(self.spine_path_for(source_id))

    def read_generation_spine(self, source_id: str, generation: str) -> JsonObject | None:
        archived = self.generation_path_for(source_id, generation, "spine")
        if archived.is_file():
            return self.read_json_artifact(archived)
        current = self.read(source_id)
        path = (
            self.spine_path_for(source_id)
            if current is not None and current.artifact_generation == generation
            else archived
        )
        return self.read_json_artifact(path)

    def write_spine(self, source_id: str, data: JsonObject) -> None:
        self.write_json_artifact(self.spine_path_for(source_id), data)

    def read_experience(self, source_id: str) -> JsonObject | None:
        return self.read_json_artifact(self.experience_path_for(source_id))

    def read_visual_page(self, source_id: str, page: int, max_bytes: int, scale: float | None = None) -> bytes | None:
        path = self.visual_page_path_for(source_id, page, scale)
        if not path.exists() or not path.is_file():
            return None
        with path.open("rb") as file:
            return file.read(max_bytes + 1)

    def write_visual_page(self, source_id: str, page: int, body: bytes, scale: float | None = None) -> None:
        atomic_write_bytes(self.visual_page_path_for(source_id, page, scale), body)

    def visual_fallback_receipt_path_for(self, source_id: str, page: int, generation: str) -> Path:
        validate_generation(generation)
        path = self.visual_page_path_for(source_id, page, 2.0)
        return path.parent / GENERATION_DIR / generation / path.with_suffix(".json").name

    def read_visual_fallback(self, source_id: str, page: int, generation: str, fingerprint: str, max_bytes: int) -> bytes | None:
        path = self.visual_fallback_receipt_path_for(source_id, page, generation)
        try:
            if re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None or path.is_symlink():
                return None
            with path.open("rb") as file:
                raw = file.read(MAX_VISUAL_RECEIPT_BYTES + 1)
            if len(raw) > MAX_VISUAL_RECEIPT_BYTES:
                return None
            receipt = json.loads(raw)
            expected = {"version": 1, "source_id": source_id, "page": page,
                        "artifact_generation": generation, "source_fingerprint": fingerprint,
                        "requested_scale": 2.0, "pixel_scale": 1.5}
            if (not isinstance(receipt, dict) or set(receipt) != {*expected, "png_sha256"}
                    or any(type(receipt[key]) is not type(value) or receipt[key] != value
                           for key, value in expected.items())
                    or not isinstance(receipt["png_sha256"], str)
                    or re.fullmatch(r"[0-9a-f]{64}", receipt["png_sha256"]) is None):
                return None
            image_path = path.parent / f"page-{page:04d}-scale-1.5-{receipt['png_sha256']}.png"
            if image_path.is_symlink():
                return None
            with image_path.open("rb") as file:
                image = file.read(max_bytes + 1)
            return image if 0 < len(image) <= max_bytes and sha256(image).hexdigest() == receipt["png_sha256"] else None
        except (OSError, ValueError, UnicodeError):
            return None

    def write_visual_fallback(self, source_id: str, page: int, generation: str, fingerprint: str, body: bytes) -> None:
        if re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None:
            raise ValueError("visual fingerprint is invalid")
        path = self.visual_fallback_receipt_path_for(source_id, page, generation)
        digest = sha256(body).hexdigest()
        receipt = {"version": 1, "source_id": source_id, "page": page,
                   "artifact_generation": generation, "source_fingerprint": fingerprint,
                   "requested_scale": 2.0, "pixel_scale": 1.5, "png_sha256": digest}
        encoded = json.dumps(receipt, separators=(",", ":")).encode("utf-8")
        if len(encoded) > MAX_VISUAL_RECEIPT_BYTES:
            raise ValueError("visual receipt is too large")
        atomic_write_bytes(path.parent / f"page-{page:04d}-scale-1.5-{digest}.png", body)
        atomic_write_bytes(path, encoded)

    def read_json_artifact(self, path: Path) -> JsonObject | None:
        if not path.exists():
            return None
        with path.open(encoding="utf-8") as file:
            raw = json.load(file)
        return raw if isinstance(raw, dict) else None

    def write_json_artifact(self, path: Path, data: JsonObject) -> None:
        body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        atomic_write_bytes(path, body)

    def archive_current_generation(self, record: JobRecord) -> None:
        """Preserve the current structured generation before any in-place replacement."""
        validate_source_id(record.source_id)
        validate_generation(record.artifact_generation)
        required = {
            "record": self.path_for(record.source_id),
            "structure": self.structure_path_for(record.source_id),
            "inventory": self.inventory_path_for(record.source_id),
        }
        if any(not path.is_file() or path.is_symlink() for path in required.values()):
            raise OSError("structured generation is incomplete")
        destination = self.generation_root_for(record.source_id, record.artifact_generation)
        if destination.exists():
            archived_raw = self.read_json_artifact(destination / "record.json")
            archived = job_from_json(archived_raw) if isinstance(archived_raw, dict) else None
            if (
                archived is None
                or archived.text_fingerprint != record.text_fingerprint
                or any(not self.generation_path_for(record.source_id, record.artifact_generation, name).is_file()
                       for name in ("structure", "inventory"))
            ):
                raise OSError("structured generation archive conflicts")
            return
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=f".{record.artifact_generation}.", dir=destination.parent))
        try:
            for name, source in required.items():
                os.link(source, temporary / f"{name}.json")
            spine = self.spine_path_for(record.source_id)
            spine_value = self.read_spine(record.source_id)
            if (
                spine.is_file()
                and not spine.is_symlink()
                and isinstance(spine_value, dict)
                and spine_value.get("artifact_generation") == record.artifact_generation
            ):
                os.link(spine, temporary / "spine.json")
            temporary.replace(destination)
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)


def utc_now() -> str:
    return datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def validate_source_id(source_id: str) -> None:
    if SOURCE_ID_RE.fullmatch(source_id) is None:
        raise ValueError("source_id is invalid")


def validate_generation(generation: str) -> None:
    if GENERATION_RE.fullmatch(generation) is None:
        raise ValueError("artifact generation is invalid")


def atomic_write_bytes(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("wb", delete=False, dir=str(path.parent)) as file:
        file.write(body)
        temp_name = file.name
    Path(temp_name).replace(path)


def source_ref_from_state(state: JsonObject) -> SourceRef:
    raw_type = state.get("source_type")
    match raw_type:
        case "pdf" | "empty":
            source_type = raw_type
        case _:
            source_type = "empty"
    return SourceRef(
        source_id=str(state.get("source_id") or ""),
        source_type=source_type,
        name=str(state.get("name") or ""),
    )


def job_from_json(raw: JsonObject) -> JobRecord | None:
    chunks_value = raw.get("chunks")
    chunks: list[Chunk] = []
    if isinstance(chunks_value, list):
        for item in chunks_value:
            if isinstance(item, dict):
                chunks.append(chunk_from_json(item))
    status = raw.get("status")
    if status not in {"missing", "pending_parser_cache", "ready", "unsupported_source_type", "source_mismatch"}:
        return None
    source_type = raw.get("source_type")
    if source_type not in {"pdf", "empty"}:
        return None
    return JobRecord(
        version=1,
        source_id=str(raw.get("source_id") or ""),
        source_type=source_type,
        source_name=str(raw.get("source_name") or ""),
        status=status,
        parser=string_or_none(raw.get("parser")),
        page_count=int_value(raw.get("page_count")),
        chunk_count=int_value(raw.get("chunk_count")),
        chunks=tuple(chunks),
        understanding=understanding_from_json(raw.get("understanding")),
        document_text_truncated=bool(raw.get("document_text_truncated")),
        error_code=string_or_none(raw.get("error_code")),
        updated_at=str(raw.get("updated_at") or utc_now()),
        text_fingerprint=str(raw.get("text_fingerprint") or ""),
        parser_version=str(raw.get("parser_version") or ""),
        eval_profile_id=str(raw.get("eval_profile_id") or ""),
        artifact_generation=str(raw.get("artifact_generation") or ""),
    )


def chunk_from_json(raw: dict[str, JsonValue]) -> Chunk:
    return Chunk(
        chunk_id=str(raw.get("chunk_id") or ""),
        page_start=int_value(raw.get("page_start")),
        page_end=int_value(raw.get("page_end")),
        char_count=int_value(raw.get("char_count")),
        text_preview=str(raw.get("text_preview") or ""),
        text=str(raw.get("text") or ""),
        label=str(raw.get("label") or ""),
        section_title=str(raw.get("section_title") or ""),
        bbox=bbox_from_json(raw.get("bbox")),
        source_ref=str(raw.get("source_ref") or ""),
    )


def understanding_from_json(value: JsonValue) -> PaperUnderstanding:
    if not isinstance(value, dict):
        return PaperUnderstanding.empty()
    return PaperUnderstanding(
        method=str(value.get("method") or ""),
        title=str(value.get("title") or ""),
        dates=string_tuple(value.get("dates")),
        outline=string_tuple(value.get("outline")),
        key_points=string_tuple(value.get("key_points")),
        limitations=string_tuple(value.get("limitations")),
        title_source=str(value.get("title_source") or ""),
    )


def string_tuple(value: JsonValue) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def int_tuple(value: JsonValue) -> tuple[int, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, int))


def string_or_none(value: JsonValue) -> str | None:
    return value if isinstance(value, str) else None


def int_value(value: JsonValue) -> int:
    return value if isinstance(value, int) else 0


def bbox_from_json(value: JsonValue) -> tuple[float, float, float, float]:
    if not isinstance(value, dict):
        return ()
    values: list[float] = []
    for key in ("l", "t", "r", "b"):
        item = value.get(key)
        if not isinstance(item, int | float):
            return ()
        values.append(float(item))
    return (values[0], values[1], values[2], values[3])
