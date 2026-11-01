from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import unicodedata

from paper_agent.models import JsonObject
from paper_agent.structure_common import MAX_PREVIEW_CHARS, node_list, preview, string_value
from paper_agent.structure_inventory import bounded_provenance
from quick_document import literal_pattern

CURSOR_VERSION = 1
DEFAULT_LIMIT = 24
MAX_LIMIT = 60
MAX_CURSOR_BYTES = 4096
SCOPES = frozenset({"document", "kind", "page", "section"})
KINDS = frozenset({"document", "page", "section", "text", "table", "figure", "caption", "equation", "reference", "unknown"})


class CursorError(ValueError):
    def __init__(self, code: str, status: int) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


class StructureCursorCodec:
    def __init__(self, signing_key: bytes | None = None) -> None:
        self.signing_key = signing_key or os.urandom(32)
        if len(self.signing_key) < 32:
            raise ValueError("cursor signing key must be at least 32 bytes")

    def encode(
        self,
        *,
        source_id: str,
        structure_fingerprint: str,
        scope: str,
        kind: str,
        page: int,
        section_id: str,
        offset: int,
        limit: int,
        text_query: str = "",
    ) -> str:
        payload = {
            "v": CURSOR_VERSION,
            "source_id": source_id,
            "structure_fingerprint": structure_fingerprint,
            "scope": scope,
            "kind": kind,
            "page": page,
            "section_id": section_id,
            "offset": offset,
            "limit": limit,
        }
        if text_query:
            payload["text_query"] = text_query
        encoded = base64url(canonical_json(payload))
        signature = base64url(hmac.new(self.signing_key, encoded.encode("ascii"), hashlib.sha256).digest())
        token = f"{encoded}.{signature}"
        if len(token) > MAX_CURSOR_BYTES:
            raise CursorError("paper_agent_cursor_invalid", 400)
        return token

    def decode(
        self,
        token: str,
        *,
        source_id: str,
        structure_fingerprint: str,
        scope: str,
        kind: str,
        page: int,
        section_id: str,
    ) -> JsonObject:
        payload = self._verified_payload(token)
        if payload.get("source_id") != source_id:
            raise CursorError("paper_agent_cursor_source_mismatch", 409)
        if payload.get("structure_fingerprint") != structure_fingerprint:
            raise CursorError("paper_agent_cursor_stale", 409)
        filters = (payload.get("scope"), payload.get("kind"), payload.get("page"), payload.get("section_id"))
        if filters != (scope, kind, page, section_id):
            raise CursorError("paper_agent_cursor_invalid", 400)
        return payload

    def decode_continuation(
        self,
        token: str,
        *,
        source_id: str,
        structure_fingerprint: str,
    ) -> JsonObject:
        payload = self._verified_payload(token)
        if payload.get("source_id") != source_id:
            raise CursorError("paper_agent_cursor_source_mismatch", 409)
        if payload.get("structure_fingerprint") != structure_fingerprint:
            raise CursorError("paper_agent_cursor_stale", 409)
        scope = payload.get("scope")
        kind = payload.get("kind")
        page = payload.get("page")
        section_id = payload.get("section_id")
        limit = payload.get("limit")
        if not isinstance(scope, str) or not isinstance(kind, str) or not isinstance(page, int) or not isinstance(section_id, str) or not isinstance(limit, int):
            raise CursorError("paper_agent_cursor_invalid", 400)
        validate_filters(scope, kind, page, section_id, limit, "paper_agent_cursor_invalid")
        validate_text_query(payload.get("text_query", ""))
        return payload

    def _verified_payload(self, token: str) -> JsonObject:
        if not isinstance(token, str) or not token or len(token) > MAX_CURSOR_BYTES or token.count(".") != 1:
            raise CursorError("paper_agent_cursor_invalid", 400)
        encoded, supplied_signature = token.split(".", 1)
        expected_signature = base64url(hmac.new(self.signing_key, encoded.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(supplied_signature, expected_signature):
            raise CursorError("paper_agent_cursor_invalid", 400)
        try:
            decoded = base64.urlsafe_b64decode(padded_base64(encoded))
            payload = json.loads(decoded.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            raise CursorError("paper_agent_cursor_invalid", 400) from None
        if not isinstance(payload, dict) or payload.get("v") != CURSOR_VERSION:
            raise CursorError("paper_agent_cursor_invalid", 400)
        offset = payload.get("offset")
        limit = payload.get("limit")
        if not isinstance(offset, int) or offset < 0 or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
            raise CursorError("paper_agent_cursor_invalid", 400)
        return payload


DEFAULT_STRUCTURE_CURSOR_CODEC = StructureCursorCodec()


def paginate_structure(
    structure: JsonObject,
    *,
    source_id: str,
    cursor: str = "",
    scope: str = "document",
    kind: str = "",
    page: int = 0,
    section_id: str = "",
    limit: int = DEFAULT_LIMIT,
    codec: StructureCursorCodec = DEFAULT_STRUCTURE_CURSOR_CODEC,
    text_query: str = "",
) -> JsonObject:
    fingerprint = string_value(structure.get("source_fingerprint"))
    if not fingerprint:
        raise CursorError("paper_agent_cursor_stale", 409)
    offset = 0
    validate_text_query(text_query)
    if cursor:
        payload = codec.decode_continuation(
            cursor,
            source_id=source_id,
            structure_fingerprint=fingerprint,
        )
        scope = str(payload["scope"])
        kind = str(payload["kind"])
        page = int(payload["page"])
        section_id = str(payload["section_id"])
        offset = int(payload["offset"])
        limit = int(payload["limit"])
        text_query = str(payload.get("text_query", ""))
    else:
        validate_filters(scope, kind, page, section_id, limit)
    nodes = [node for node in node_list(structure) if node_matches(node, scope, kind, page, section_id)]
    if text_query:
        pattern = literal_pattern(text_query)
        nodes = [node for node in nodes if pattern.search(unicodedata.normalize("NFKC", str(node.get("text") or node.get("title") or node.get("preview") or "")))]
    selected = nodes[offset : offset + limit]
    next_offset = offset + len(selected)
    has_more = next_offset < len(nodes)
    next_cursor = (
        codec.encode(
            source_id=source_id,
            structure_fingerprint=fingerprint,
            scope=scope,
            kind=kind,
            page=page,
            section_id=section_id,
            offset=next_offset,
            limit=limit,
            text_query=text_query,
        )
        if has_more
        else None
    )
    return {
        "items": [navigation_item(node, text_query) for node in selected],
        "next_cursor": next_cursor,
        "has_more": has_more,
        "limit": limit,
        "scope": scope,
        "filter": {"kind": kind, "page": page, "section_id": section_id, **({"text_query": text_query} if text_query else {})},
        "total_count": len(nodes),
    }


def validate_text_query(value: str) -> None:
    if not isinstance(value, str) or len(value) > 160 or (value and not value.strip()):
        raise CursorError("paper_agent_navigation_invalid", 400)


def validate_filters(
    scope: str,
    kind: str,
    page: int,
    section_id: str,
    limit: int,
    error_code: str = "paper_agent_navigation_invalid",
) -> None:
    if scope not in SCOPES or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise CursorError(error_code, 400)
    if scope == "kind" and kind not in KINDS:
        raise CursorError(error_code, 400)
    if scope != "kind" and kind:
        raise CursorError(error_code, 400)
    if scope == "page" and page < 1:
        raise CursorError(error_code, 400)
    if scope != "page" and page:
        raise CursorError(error_code, 400)
    if scope == "section" and not section_id.startswith("sec-"):
        raise CursorError(error_code, 400)
    if scope != "section" and section_id:
        raise CursorError(error_code, 400)


def node_matches(node: JsonObject, scope: str, kind: str, page: int, section_id: str) -> bool:
    if scope == "document":
        return True
    if scope == "kind":
        return node.get("kind") == kind
    if scope == "page":
        pages = node.get("pages")
        return isinstance(pages, list) and page in pages
    return node.get("id") == section_id or node.get("section_id") == section_id


def navigation_item(node: JsonObject, text_query: str = "") -> JsonObject:
    kind = string_value(node.get("kind")) or "unknown"
    text = string_value(node.get("preview")) or string_value(node.get("title")) or string_value(node.get("text"))
    if text_query:
        full_text = unicodedata.normalize("NFKC", string_value(node.get("text") or node.get("title") or node.get("preview")))
        match = literal_pattern(text_query).search(full_text)
        if match:
            start = max(0, match.start() - 50)
            text = ("..." if start else "") + full_text[start:start + MAX_PREVIEW_CHARS - 3]
    if kind == "page" and not text:
        page = node.get("page")
        text = f"Page {page}" if isinstance(page, int) else "Page"
    item: JsonObject = {
        "id": string_value(node.get("id")),
        "kind": kind,
        "preview": preview(text)[:MAX_PREVIEW_CHARS],
        "pages": node.get("pages") if isinstance(node.get("pages"), list) else [],
        "bbox": node.get("bbox") if isinstance(node.get("bbox"), dict) else {},
        "label": string_value(node.get("label")),
        "section_id": string_value(node.get("section_id")),
        "parent_id": string_value(node.get("parent_id")),
        "provenance": bounded_provenance(node.get("provenance")),
        "visual_available": bool(node.get("visual_available")),
    }
    return item


def canonical_json(value: JsonObject) -> bytes:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")


def base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def padded_base64(value: str) -> str:
    return value + "=" * (-len(value) % 4)
