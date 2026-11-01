"""Bounded, non-citable conversational explanation, separate from Evidence."""
from __future__ import annotations

import hashlib
import json
import re

if __package__:
    from .credential_boundary import contains_auth_credential
else:
    from credential_boundary import contains_auth_credential

_WINDOWS_LOCAL_PATH_RE = re.compile(
    r"""\b[A-Za-z]:\\(?:(?:Users|Documents and Settings|ProgramData|Program Files(?: \(x86\))?|Windows|Temp)(?:\\|$)|(?:[^\\{}\r\n:\"]{1,120}\\)*[^\\{}\r\n:\"]{1,120}\.[A-Za-z0-9]{1,12}(?=$|[\s)\"'\]}]))""",
    re.I,
)


def normalize_additional_context(value: object, answer: str, trace: object = None) -> dict[str, object] | None:
    if not isinstance(value, dict) or set(value) != {"version", "items", "review_receipt"} or type(value["version"]) is not int or value["version"] != 1:
        return None
    items = value["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= 2 or not isinstance(answer, str) or not answer:
        return None
    for item in items:
        if not isinstance(item, dict) or set(item) != {"request_unit", "obligation_ids", "text"}:
            return None
        unit, ids, text = item["request_unit"], item["obligation_ids"], item["text"]
        if type(unit) is not int or not 0 <= unit < 12 or not isinstance(ids, list) or not 1 <= len(ids) <= 8:
            return None
        if any(not isinstance(key, str) or not re.fullmatch(rf"unit-{unit}-obligation-[0-7]", key) for key in ids) or len(set(ids)) != len(ids):
            return None
        if not isinstance(text, str) or not text.strip() or len(text) > 1200 or contains_auth_credential(text):
            return None
        if _WINDOWS_LOCAL_PATH_RE.search(text) or re.search(r"https?://|file://|data:image|/(?:Users|home|private|tmp|var|etc|Applications|Volumes)/|\b(?:web-[0-9a-f]{12}|(?:doc|pg|sec|txt|eq|fig|tbl|cap|ref|unk)-\d{4,8}-[0-9a-f]{8})\b|</?[a-z][^>]*>|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text, re.I):
            return None
    try:
        encoded = json.dumps({"answer_receipt": hashlib.sha256(answer.encode("utf-8")).hexdigest(), "items": items},
                             ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    except (UnicodeError, ValueError):
        return None
    if value["review_receipt"] != hashlib.sha256(encoded).hexdigest():
        return None
    if trace is not None:
        if not isinstance(trace, dict) or trace.get("finalization_observed") is not True:
            return None
        closures = trace.get("closure_attempts")
        if not isinstance(closures, list) or not closures or not isinstance(closures[-1], dict) or closures[-1].get("accepted") is not True:
            return None
        units = closures[-1].get("units")
        if not isinstance(units, list) or any(not any(isinstance(unit, dict) and type(unit.get("request_unit")) is int and unit["request_unit"] == item["request_unit"]
            and unit.get("state") in ("open", "contested") and unit.get("issue") == "none" and unit.get("recovery_action") == "none"
            and isinstance(unit.get("unresolved_obligation_ids"), list)
            and all(key in unit["unresolved_obligation_ids"] for key in item["obligation_ids"]) for unit in units) for item in items):
            return None
    return {"version": 1, "items": items, "review_receipt": value["review_receipt"]}


def context_references(value: object) -> list[dict[str, str]]:
    if not isinstance(value, list) or len(value) > 2:
        return []
    result = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"request_id", "document_context", "request_text", "text"}:
            return []
        if (not isinstance(item["request_id"], str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", item["request_id"])
            or not isinstance(item["document_context"], str) or item["document_context"] not in {"current", "other"}
            or not isinstance(item["request_text"], str) or not 1 <= len(item["request_text"]) <= 800
            or not isinstance(item["text"], str) or not 1 <= len(item["text"]) <= 2402
            or contains_auth_credential(item["text"]) or contains_auth_credential(item["request_text"])):
            return []
        result.append(dict(item))
    return result
