"""Validate History review and citation bindings independently from optional display metadata."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from bisect import bisect_right

from paper_agent.storage import validate_generation, validate_source_id
from scripts.answer_layout import normalized_presentation_fields, valid_presentation
from scripts.credential_boundary import contains_auth_credential

MAX_ANSWER_BYTES = 64 * 1024
MAX_BLOCKS = 64
MAX_SOURCES = 8
MAX_IDS_PER_SOURCE = 16
MAX_SAFE_INTEGER = 2**53 - 1
MAX_DURATION_MS = 24 * 60 * 60 * 1000

_RECORD_KEYS = frozenset({
    "version", "body_sha256", "draft_sha256", "delivery_status", "source_generations", "blocks", "review",
})
_BLOCK_KEYS = frozenset({"start", "end", "kind", "text_sha256", "references"})
_TRACE_KEYS = frozenset({
    "mode", "graph_revision", "node_ids", "source_ids", "citation_map", "citation_ids", "sufficiency",
    "semantic_review", "answer_record", "delivery_status",
})
_REVIEW_FLAGS = (
    "request_fulfilled", "requested_evidence_available", "evidence_supported",
    "scope_proportionate", "explanation_complete",
)
_QUALITY_BY_STATUS = {
    "reviewed_complete": "useful_complete", "reviewed_limited": "useful_limited", "scope_response": "scope_response",
}
_HASH_RE = re.compile(r"[0-9a-f]{64}")
_EVIDENCE_PATTERN = r"(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-[0-9]{4,8}-[0-9a-f]{8}"
_EVIDENCE_RE = re.compile(_EVIDENCE_PATTERN, re.IGNORECASE | re.ASCII)
_MARKER_RE = re.compile(r"\[" + _EVIDENCE_PATTERN + r"\]", re.IGNORECASE | re.ASCII)
_NODE_RE = re.compile(r"(?:kg|src)-[0-9a-f]{16}")
_PRIVATE_RE = re.compile(
    r"data:image|file://|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|[A-Za-z]:\\|"
    r"(?:^|[^A-Za-z0-9_])/(?:Users|home|private|tmp|var|etc|Applications|Volumes)(?:/|[\s)\"'\]}]|$)",
    re.IGNORECASE,
)
_JS_WHITESPACE = "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"


def _keys(value: object, keys: frozenset[str] | set[str]) -> bool:
    return isinstance(value, dict) and set(value) == keys


def _integer(value: object, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _hash(value: object) -> bool:
    return isinstance(value, str) and _HASH_RE.fullmatch(value) is not None


def _source(value: object) -> None:
    if not isinstance(value, str):
        raise ValueError("history_answer_source_invalid")
    validate_source_id(value)


def _evidence(value: object) -> None:
    if not isinstance(value, str) or _EVIDENCE_RE.fullmatch(value) is None:
        raise ValueError("history_answer_evidence_invalid")


def _body_bytes(value: str) -> bytes:
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("history_answer_unicode_invalid") from None
    if len(encoded) > MAX_ANSWER_BYTES or _PRIVATE_RE.search(value) or contains_auth_credential(value):
        raise ValueError("history_answer_body_invalid")
    return encoded


def validate_history_answer_record(
    answer: str | None,
    record: object,
    citation_map: object,
    citation_ids: object,
) -> dict[str, object]:
    """Return an independent normalized record, or raise ValueError.

    None checks structure only, never a delivery body. Final callers must supply
    the exact answer. Generation freshness and semantic approval belong to the
    host; a pruned draft's original hash cannot be recomputed from retained text.
    """
    if not isinstance(record, dict) or type(record.get("version")) is not int:
        raise ValueError("history_answer_record_invalid")
    has_layout_contract = record["version"] == 3
    if ((not has_layout_contract and (record["version"] != 2 or not _keys(record, _RECORD_KEYS)))
            or (has_layout_contract and set(record) - {"answer_presentation"} != _RECORD_KEYS)):
        raise ValueError("history_answer_record_invalid")
    if not _hash(record["body_sha256"]) or not _hash(record["draft_sha256"]):
        raise ValueError("history_answer_hash_invalid")
    status = record["delivery_status"]
    if not isinstance(status, str) or status not in _QUALITY_BY_STATUS:
        raise ValueError("history_answer_delivery_invalid")
    blocks = record["blocks"]
    if not isinstance(blocks, list) or not 1 <= len(blocks) <= MAX_BLOCKS:
        raise ValueError("history_answer_blocks_invalid")

    review = record["review"]
    if not _keys(review, {"quality", "retained_indices", "original_block_count"}):
        raise ValueError("history_answer_review_invalid")
    indices, count = review["retained_indices"], review["original_block_count"]
    if (
        review["quality"] != _QUALITY_BY_STATUS[status]
        or not _integer(count, len(blocks), MAX_BLOCKS)
        or not isinstance(indices, list) or len(indices) != len(blocks)
        or any(not _integer(index, 0, count - 1) for index in indices)
        or any(left >= right for left, right in zip(indices, indices[1:]))
        or (status == "reviewed_complete" and indices != list(range(count)))
    ):
        raise ValueError("history_answer_review_invalid")

    if not isinstance(citation_map, list) or len(citation_map) > MAX_SOURCES:
        raise ValueError("history_answer_citation_map_invalid")
    mapped: set[tuple[str, str]] = set()
    sources: set[str] = set()
    flattened: list[str] = []
    for row in citation_map:
        if not _keys(row, {"source_id", "evidence_ids"}):
            raise ValueError("history_answer_citation_map_invalid")
        source, ids = row["source_id"], row["evidence_ids"]
        _source(source)
        if source in sources or not isinstance(ids, list) or not 1 <= len(ids) <= MAX_IDS_PER_SOURCE:
            raise ValueError("history_answer_citation_map_invalid")
        sources.add(source)
        seen_ids: set[str] = set()
        for evidence_id in ids:
            _evidence(evidence_id)
            if evidence_id in seen_ids:
                raise ValueError("history_answer_citation_map_invalid")
            seen_ids.add(evidence_id)
            # Marker ids are a unique projection; block references retain exact source identity.
            if evidence_id not in flattened:
                flattened.append(evidence_id)
            mapped.add((source, evidence_id))
    if not isinstance(citation_ids, list) or citation_ids != flattened:
        raise ValueError("history_answer_citation_ids_invalid")

    generations = record["source_generations"]
    if not isinstance(generations, dict) or set(generations) != sources:
        raise ValueError("history_answer_generations_invalid")
    for generation in generations.values():
        if not isinstance(generation, str):
            raise ValueError("history_answer_generation_invalid")
        validate_generation(generation)

    if answer is not None:
        if not isinstance(answer, str) or not answer:
            raise ValueError("history_answer_body_invalid")
        if hashlib.sha256(_body_bytes(answer)).hexdigest() != record["body_sha256"]:
            raise ValueError("history_answer_body_mismatch")

    cursor = 0
    observed: set[tuple[str, str]] = set()
    rendered: list[str] = []
    texts: list[str] = []
    utf16_ranges: list[tuple[int, int]] = []
    utf16_cursor = 0
    factual = False
    for position, block in enumerate(blocks):
        if not _keys(block, _BLOCK_KEYS):
            raise ValueError("history_answer_block_invalid")
        start, end, kind = block["start"], block["end"], block["kind"]
        if (
            not _integer(start, 0, MAX_ANSWER_BYTES) or not _integer(end, 1, MAX_ANSWER_BYTES)
            or start != cursor or not 0 < end - start <= 16000
            or not isinstance(kind, str) or kind not in {"source", "deduction", "boundary"}
            or not _hash(block["text_sha256"])
        ):
            raise ValueError("history_answer_block_range_invalid")
        refs = block["references"]
        if not isinstance(refs, list) or len(refs) > MAX_SOURCES * MAX_IDS_PER_SOURCE:
            raise ValueError("history_answer_references_invalid")
        block_refs: set[tuple[str, str]] = set()
        markers: list[str] = []
        for ref in refs:
            if not _keys(ref, {"source_id", "evidence_id"}):
                raise ValueError("history_answer_reference_invalid")
            _source(ref["source_id"])
            _evidence(ref["evidence_id"])
            pair = (ref["source_id"], ref["evidence_id"])
            if pair in block_refs or pair not in mapped:
                raise ValueError("history_answer_reference_mismatch")
            block_refs.add(pair)
            markers.append(f"[{ref['evidence_id']}]")
        observed.update(block_refs)
        factual |= kind != "boundary"
        if (kind != "boundary" and not refs) or (status == "scope_response" and (kind != "boundary" or refs)):
            raise ValueError("history_answer_block_citations_invalid")
        suffix = " " + " ".join(markers) if markers else ""
        cursor = end + len(suffix) + (2 if position < len(blocks) - 1 else 0)
        if cursor > MAX_ANSWER_BYTES:
            raise ValueError("history_answer_body_invalid")
        if answer is not None:
            text = answer[start:end]
            if (
                end > len(answer) or not text.strip(_JS_WHITESPACE)
                or len(text.encode("utf-16-le")) // 2 > 16000
                or _MARKER_RE.search(text)
                or hashlib.sha256(text.encode("utf-8")).hexdigest() != block["text_sha256"]
            ):
                raise ValueError("history_answer_text_mismatch")
            texts.append(text)
            rendered.append(text + suffix)
            if has_layout_contract:
                # Existing block/citation ranges count code points. Only layout offsets use UTF-16.
                limit = utf16_cursor + len(text.encode("utf-16-le")) // 2
                utf16_ranges.append((utf16_cursor, limit))
                utf16_cursor = limit + len(suffix) + 2
    if observed != mapped or (status != "scope_response" and not factual):
        raise ValueError("history_answer_reference_union_invalid")
    if answer is not None:
        if "\n\n".join(rendered) != answer:
            raise ValueError("history_answer_reconstruction_mismatch")
        if indices == list(range(count)) and hashlib.sha256("\n\n".join(texts).encode("utf-8")).hexdigest() != record["draft_sha256"]:
            raise ValueError("history_answer_draft_mismatch")
    normalized = copy.deepcopy({key: value for key, value in record.items() if key != "answer_presentation"})
    if has_layout_contract:
        envelope = record.get("answer_presentation")
        valid = valid_presentation(envelope, answer) and envelope["body_sha256"] == record["body_sha256"]
        if valid and answer is not None:
            # Layout never gains authority over a block's host-owned suffix or the gap between blocks.
            layout = envelope["layout"]
            ranges = [(item["start"], item["end"]) for item in (*layout["tables"], *layout["spans"])]
            ranges.extend((offset, offset + 2) for offset in layout["escapes"])
            starts = [low for low, _ in utf16_ranges]
            for start, end in ranges:
                index = bisect_right(starts, start) - 1
                if index < 0 or end > utf16_ranges[index][1]:
                    valid = False
                    break
        # Record v3 establishes the v2 contract, but cannot upgrade an explicit unsupported discriminator.
        normalized["answer_presentation"] = copy.deepcopy(envelope) if valid else normalized_presentation_fields(
            {"answer_presentation_version": 2, "answer_presentation": envelope}, None)["answer_presentation"]
    return normalized


def validate_history_answer_trace(value: object, answer: str | None = None) -> dict[str, object]:
    """Validate only v2 trace bindings; callers validate optional runtime metrics.

    No graph membership, generation freshness, or semantic verdict is inferred.
    Supplying None is structural validation, not final body validation.
    """
    if (
        not isinstance(value, dict) or set(value) - {"runtime_metrics", "citation_explanations"} != _TRACE_KEYS
        or value["mode"] != "history" or not _integer(value["graph_revision"], 0, MAX_SAFE_INTEGER)
    ):
        raise ValueError("history_answer_trace_invalid")
    record = validate_history_answer_record(answer, value["answer_record"], value["citation_map"], value["citation_ids"])
    status = record["delivery_status"]
    if value["delivery_status"] != status or value["sufficiency"] != ("sufficient" if status == "reviewed_complete" else "insufficient"):
        raise ValueError("history_answer_trace_delivery_invalid")
    nodes, sources = value["node_ids"], value["source_ids"]
    if (
        not isinstance(nodes, list) or not (0 if status == "scope_response" else 1) <= len(nodes) <= 32
        or any(not isinstance(node, str) or _NODE_RE.fullmatch(node) is None for node in nodes)
        or len(set(nodes)) != len(nodes)
        or not isinstance(sources, list) or sources != [row["source_id"] for row in value["citation_map"]]
    ):
        raise ValueError("history_answer_trace_sources_invalid")
    review = value["semantic_review"]
    if (
        not _keys(review, {"performed", "accepted", *_REVIEW_FLAGS, "reviewer_generation", "duration_ms"})
        or any(review[key] is not True for key in ("performed", "accepted", "evidence_supported"))
        or any(type(review[key]) is not bool for key in _REVIEW_FLAGS)
        or not _integer(review["reviewer_generation"], 0, MAX_SAFE_INTEGER)
        or not _integer(review["duration_ms"], 0, MAX_DURATION_MS)
        or (status == "reviewed_complete" and not all(review[key] for key in _REVIEW_FLAGS))
        or (status == "scope_response" and review["requested_evidence_available"])
    ):
        raise ValueError("history_answer_trace_review_invalid")
    normalized = {key: record if key == "answer_record" else copy.deepcopy(item)
                  for key, item in value.items() if key != "citation_explanations"}
    presentation = _citation_explanations(value.get("citation_explanations"), record, answer)
    if presentation is not None:
        normalized["citation_explanations"] = presentation
    return normalized


def _citation_explanations(value: object, record: dict, answer: str | None) -> dict | None:
    """Optional display metadata cannot change answer acceptance or citation authority."""
    if not _keys(value, {"version", "body_sha256", "items"}):
        return None
    try:
        if (type(value["version"]) is not int or value["version"] != 1
                or value["body_sha256"] != record["body_sha256"]
                or not isinstance(value["items"], list) or not 1 <= len(value["items"]) <= 32
                or len(json.dumps(value, ensure_ascii=False).encode("utf-8")) > 48 * 1024):
            return None
    except (TypeError, ValueError, UnicodeError):
        return None
    occurrences = [(block, ref) for block in record["blocks"] for ref in block["references"]]
    seen, items = set(), []
    for item in value["items"]:
        if not _keys(item, {"occurrence", "source_id", "generation", "evidence_id", "source_text_sha256", "uses"}):
            continue
        occurrence = item["occurrence"]
        if not _integer(occurrence, 0, len(occurrences) - 1) or occurrence in seen:
            continue
        block, ref = occurrences[occurrence]
        if (item["source_id"] != ref["source_id"] or item["evidence_id"] != ref["evidence_id"]
                or item["generation"] != record["source_generations"][ref["source_id"]]
                or not _hash(item["source_text_sha256"])
                or not isinstance(item["uses"], list) or not 1 <= len(item["uses"]) <= 4):
            continue
        uses = []
        for use in item["uses"]:
            if not _keys(use, {"kind", "quote", "reason", "assertion_range"}):
                continue
            span = use["assertion_range"]
            if (use["kind"] not in ("direct_fact", "derivation_premise")
                    or not isinstance(span, list) or len(span) != 2
                    or not _integer(span[0], block["start"], block["end"] - 1)
                    or not _integer(span[1], 1, 1200) or sum(span) > block["end"]
                    or any(not isinstance(use[name], str) or not use[name].strip()
                           or len(use[name]) > limit for name, limit in (("quote", 1600), ("reason", 240)))):
                continue
            try:
                _body_bytes(use["quote"])
                _body_bytes(use["reason"])
            except ValueError:
                continue
            if answer is not None and not answer[span[0]:sum(span)].strip():
                continue
            if use not in uses:
                uses.append(copy.deepcopy(use))
        if uses:
            seen.add(occurrence)
            items.append({**item, "uses": uses})
    return {"version": 1, "body_sha256": value["body_sha256"], "items": items} if items else None
