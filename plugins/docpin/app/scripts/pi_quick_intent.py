from __future__ import annotations

import json
import math
import re
from typing import Final


MAX_VIEWER_ACTIONS: Final = 4
MAX_VIEWER_QUERY_CHARS: Final = 160
MAX_VIEWER_PAGE: Final = 100_000
VIEWER_ACTION_TYPES: Final = frozenset({
    "clear_highlights",
    "go_to_page",
    "locate_text",
    "next_match",
    "previous_match",
    "zoom",
    "save_highlight", "save_underline", "highlight_ranges", "add_note", "edit_note", "color_annotation",
    "remove_annotation", "open_note", "close_note", "clear_annotations", "opacity_annotation", "convert_annotations",
})


class QuickIntentError(ValueError):
    pass


def _repair_latex_json(value: str) -> str:
    repaired: list[str] = []
    in_string = False
    math_closers: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == '"':
            in_string = not in_string
            math_closers.clear()
            repaired.append(char)
            index += 1
            continue
        if not in_string or char != "\\" or index + 1 >= len(value):
            repaired.append(char)
            index += 1
            continue
        following = value[index + 1]
        delimiter = value[index + 2:index + 3] if following == "\\" else following
        if delimiter in ("(", "["):
            math_closers.append(")" if delimiter == "(" else "]")
        elif math_closers and delimiter == math_closers[-1]:
            math_closers.pop()
        if following in {'"', "\\", "/"}:
            repaired.extend((char, following))
            index += 2
            continue
        if following in "bfnrt" and (
            not math_closers or not value[index + 2:index + 3].isalpha()
        ):
            repaired.extend((char, following))
            index += 2
            continue
        if math_closers or following in "()[]":
            repaired.append("\\\\")
            index += 1
            continue
        if following == "u" and len(value) >= index + 6 and all(
            digit in "0123456789abcdefABCDEF" for digit in value[index + 2:index + 6]
        ):
            repaired.extend(value[index:index + 6])
            index += 6
            continue
        repaired.append("\\\\")
        index += 1
    return "".join(repaired)


def _clean_query(value: object) -> str:
    if not isinstance(value, str):
        raise QuickIntentError("viewer query is invalid")
    query = " ".join(value.split()).strip()
    if not query or len(query) > MAX_VIEWER_QUERY_CHARS:
        raise QuickIntentError("viewer query is invalid")
    return query


def _clean_page(value: object, *, optional: bool = False) -> int | None:
    if optional and value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_VIEWER_PAGE:
        raise QuickIntentError("viewer page is invalid")
    return value


def _normalized_ranges(ranges: object) -> list[dict[str, str]]:
    if not isinstance(ranges, list) or not 1 <= len(ranges) <= 16:
        raise QuickIntentError("annotation ranges are invalid")
    for target in ranges:
        if isinstance(target, dict) and set(target) == {"anchor"} and isinstance(target["anchor"], str):
            match = re.fullmatch(r"p([1-9][0-9]{0,5})-([0-9a-f]{1,8})-a([0-9]{1,7})-([0-9]{1,7})", target["anchor"])
            if (match and int(match[1]) <= MAX_VIEWER_PAGE
                    and 0 < int(match[4]) - int(match[3]) <= 12000):
                continue
            raise QuickIntentError("annotation anchor is invalid")
        if (not isinstance(target, dict) or not {"start", "end"}.issubset(target)
                or set(target) - {"start", "end", "start_text", "end_text"}
                or any(not isinstance(target.get(key), str) or not re.fullmatch(r"p[1-9][0-9]{0,5}-[0-9a-f]{1,8}-u[1-9][0-9]{0,5}", target[key]) for key in ("start", "end"))
                or any(not isinstance(target[key], str) or not 1 <= len(target[key]) <= 600 for key in ("start_text", "end_text") if key in target)):
            raise QuickIntentError("annotation range is invalid")
    return [dict(target) for target in ranges]


def normalized_quick_viewer_intent(value: object) -> dict[str, object] | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) not in ({"requested", "actions"}, {"requested", "actions", "coverage"}):
        raise QuickIntentError("viewer intent is invalid")
    requested = value.get("requested")
    actions = value.get("actions")
    if not isinstance(requested, bool) or not isinstance(actions, list) or len(actions) > MAX_VIEWER_ACTIONS:
        raise QuickIntentError("viewer intent is invalid")
    normalized: list[dict[str, object]] = []
    for item in actions:
        if not isinstance(item, dict) or not isinstance(item.get("type"), str) or item["type"] not in VIEWER_ACTION_TYPES:
            raise QuickIntentError("viewer action is invalid")
        action_type = str(item["type"])
        if "opacity" in item and (type(item["opacity"]) is not int or not 10 <= item["opacity"] <= 100):
            raise QuickIntentError("annotation opacity is invalid")
        if action_type in {"save_highlight", "save_underline", "highlight_ranges", "add_note"}:
            allowed = {"type", "target", "query", "page", "color", "ranges", "opacity"} | ({"text"} if action_type == "add_note" else set()) | ({"authorization"} if action_type == "save_highlight" else set())
            if (set(item) - allowed or item.get("target") not in ("selection", "text", "ranges")
                    or (action_type == "highlight_ranges" and item.get("target") != "ranges")
                    or item.get("color", "yellow") not in ("yellow", "green", "pink", "blue", "orange")):
                raise QuickIntentError("annotation action is invalid")
            clean = {"type": action_type, "target": item["target"], "color": item.get("color", "yellow")}
            if "authorization" in item:
                auth = item["authorization"]
                if (not isinstance(auth, dict) or set(auth) != {"kind", "quote"} or auth["kind"] not in ("color", "save")
                        or not isinstance(auth["quote"], str) or not auth["quote"].strip() or len(auth["quote"]) > 300):
                    raise QuickIntentError("annotation authorization is invalid")
                clean["authorization"] = dict(auth)
            if "opacity" in item:
                clean["opacity"] = item["opacity"]
            if item["target"] == "ranges":
                ranges = item.get("ranges")
                if "query" in item or "page" in item:
                    raise QuickIntentError("annotation ranges are invalid")
                clean["ranges"] = _normalized_ranges(ranges)
            elif "ranges" in item:
                raise QuickIntentError("annotation target is ambiguous")
            elif item["target"] == "text":
                clean.update(query=_clean_query(item.get("query")), page=_clean_page(item.get("page"), optional=True))
            elif "query" in item or "page" in item:
                raise QuickIntentError("annotation target is ambiguous")
            if action_type == "add_note":
                if not isinstance(item.get("text"), str) or not item["text"].strip() or len(item["text"]) > 4000:
                    raise QuickIntentError("annotation text is invalid")
                clean["text"] = item["text"]
            normalized.append(clean)
        elif action_type == "convert_annotations":
            ids = item.get("ids")
            if (set(item) != {"type", "ids"} or not isinstance(ids, list) or not 1 <= len(ids) <= 16
                    or any(not isinstance(key, str) or key == "selected" or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key) for key in ids)
                    or len(set(ids)) != len(ids)):
                raise QuickIntentError("annotation conversion targets are invalid")
            normalized.append({"type": action_type, "ids": list(ids)})
        elif action_type in {"edit_note", "color_annotation", "opacity_annotation", "remove_annotation", "open_note", "close_note"}:
            extra = {"text"} if action_type == "edit_note" else {"color"} if action_type == "color_annotation" else {"opacity"} if action_type == "opacity_annotation" else set()
            required = {"type", "id"} | extra
            if (not required.issubset(item) or set(item) - required - ({"before_text"} if action_type == "edit_note" else set()) or not isinstance(item.get("id"), str)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", item["id"])):
                raise QuickIntentError("annotation id is invalid")
            if extra == {"text"} and (not isinstance(item["text"], str) or len(item["text"]) > 4000):
                raise QuickIntentError("annotation text is invalid")
            if "before_text" in item and (not isinstance(item["before_text"], str) or len(item["before_text"]) > 4000):
                raise QuickIntentError("annotation original text is invalid")
            if extra == {"color"} and item["color"] not in ("yellow", "green", "pink", "blue", "orange"):
                raise QuickIntentError("annotation color is invalid")
            normalized.append(dict(item))
        elif action_type == "go_to_page":
            if set(item) != {"type", "page"}:
                raise QuickIntentError("viewer action is invalid")
            normalized.append({"type": action_type, "page": _clean_page(item.get("page"))})
        elif action_type == "locate_text":
            if set(item) - {"type", "query", "page", "highlight", "formula"} or "query" not in item:
                raise QuickIntentError("viewer action is invalid")
            page = _clean_page(item.get("page"), optional=True)
            normalized.append({
                "type": action_type,
                "query": _clean_query(item.get("query")),
                "page": page,
                "highlight": item.get("highlight") is not False,
                "formula": item.get("formula") is True,
            })
        elif action_type == "zoom":
            keys = set(item) - {"type"}
            if keys == {"direction"} and item.get("direction") in ("in", "out"):
                normalized.append(dict(item))
                continue
            if len(keys) != 1 or not keys <= {"percent", "delta_percent", "factor"}:
                raise QuickIntentError("viewer action is invalid")
            key = next(iter(keys))
            amount = item[key]
            if (isinstance(amount, bool) or not isinstance(amount, (int, float))
                    or (isinstance(amount, float) and not math.isfinite(amount))
                    or (key != "delta_percent" and amount <= 0)):
                raise QuickIntentError("viewer zoom is invalid")
            normalized.append(dict(item))
        else:
            if set(item) != {"type"}:
                raise QuickIntentError("viewer action is invalid")
            normalized.append({"type": action_type})
    if not requested and normalized:
        raise QuickIntentError("viewer intent is inconsistent")
    result = {"requested": requested, "actions": normalized}
    if "coverage" in value:
        coverage = value["coverage"]
        if not isinstance(coverage, list) or len(coverage) > 4:
            raise QuickIntentError("Quick coverage is invalid")
        labels = set()
        items = []
        for item in coverage:
            if (not isinstance(item, dict) or set(item) != {"label", "status", "ranges"}
                    or not isinstance(item["label"], str) or not item["label"].strip() or len(item["label"]) > 120
                    or item["label"] in labels or item["status"] not in ("selected", "unresolved")):
                raise QuickIntentError("Quick coverage item is invalid")
            labels.add(item["label"])
            ranges = _normalized_ranges(item["ranges"]) if item["status"] == "selected" else []
            if item["status"] == "unresolved" and item["ranges"] != []:
                raise QuickIntentError("Unresolved Quick coverage cannot claim a range")
            items.append({"label": item["label"], "status": item["status"], "ranges": ranges})
        result["coverage"] = items
    return result


def validate_quick_read_context(value: object, page_count: int) -> dict[str, object]:
    keys = {"units", "annotations", "document", "truncated", "annotation_count", "annotations_truncated", "matched_pages"}
    if not isinstance(value, dict) or set(value) != keys or len(json.dumps(value, ensure_ascii=False, separators=(",", ":"))) > 24000:
        raise QuickIntentError("Quick reading context is invalid")
    document = value["document"]
    if (not isinstance(document, dict) or set(document) != {"source_id", "research_scope_id", "fingerprint", "revision"}
            or any(not isinstance(document[k], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", document[k]) for k in ("source_id", "research_scope_id"))
            or not isinstance(document["fingerprint"], str) or not re.fullmatch(r"[0-9a-f]{64}", document["fingerprint"])
            or type(document["revision"]) is not int or document["revision"] < 0):
        raise QuickIntentError("Quick document snapshot is invalid")
    for key in ("truncated", "annotations_truncated"):
        if type(value[key]) is not bool:
            raise QuickIntentError("Quick reading status is invalid")
    if (type(value["annotation_count"]) is not int or not 0 <= value["annotation_count"] <= 2000
            or not isinstance(value["matched_pages"], list) or len(value["matched_pages"]) > 100
            or any(type(p) is not int or not 1 <= p <= page_count for p in value["matched_pages"])):
        raise QuickIntentError("Quick reading pages are invalid")
    if not isinstance(value["units"], list) or len(value["units"]) > 180 or not isinstance(value["annotations"], list) or len(value["annotations"]) > 16:
        raise QuickIntentError("Quick reading entries are invalid")
    for unit in value["units"]:
        if (not isinstance(unit, dict) or set(unit) != {"id", "page", "text"}
                or type(unit["page"]) is not int or not 1 <= unit["page"] <= page_count
                or not isinstance(unit["id"], str) or not re.fullmatch(r"p[1-9][0-9]{0,5}-[0-9a-f]{1,8}-u[1-9][0-9]{0,5}", unit["id"])
                or not isinstance(unit["text"], str) or not 1 <= len(unit["text"]) <= 600):
            raise QuickIntentError("Quick text unit is invalid")
    note_keys = {"id", "page", "kind", "color", "quote", "text"}
    for note in value["annotations"]:
        if (not isinstance(note, dict) or set(note) not in (note_keys, note_keys | {"opacity"}, note_keys | {"pages", "quote_truncated"}, note_keys | {"pages", "quote_truncated", "opacity"})
                or not isinstance(note["id"], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", note["id"])
                or type(note["page"]) is not int or not 1 <= note["page"] <= page_count
                or note["kind"] not in ("highlight", "underline", "note") or note["color"] not in ("yellow", "green", "pink", "blue", "orange")
                or any(not isinstance(note[key], str) or len(note[key]) > limit for key, limit in (("text", 4000), ("quote", 4000)))):
            raise QuickIntentError("Quick annotation context is invalid")
        if "opacity" in note and (type(note["opacity"]) is not int or not 10 <= note["opacity"] <= 100):
            raise QuickIntentError("Quick annotation opacity is invalid")
        if "pages" in note:
            if (not isinstance(note["pages"], list) or not 1 <= len(note["pages"]) <= 128
                    or any(type(p) is not int or not 1 <= p <= page_count for p in note["pages"])
                    or note["pages"] != sorted(set(note["pages"])) or note["page"] not in note["pages"]
                    or type(note["quote_truncated"]) is not bool
                    or (note["quote_truncated"] and not value["annotations_truncated"])):
                raise QuickIntentError("Quick annotation coverage is invalid")
    return value


def _quick_answer_text(answer: str) -> str:
    if not answer.startswith(("{", "[")):
        return answer
    try:
        # Preserve duplicate labels instead of silently losing earlier entries.
        prose = json.loads(answer, object_pairs_hook=tuple)
    except (json.JSONDecodeError, RecursionError):
        try:
            prose = json.loads(_repair_latex_json(answer), object_pairs_hook=tuple)
        except (json.JSONDecodeError, RecursionError):
            return answer
    if isinstance(prose, tuple) and prose and all(
        key.strip() and "\n" not in key and "\r" not in key and isinstance(text, str)
        for key, text in prose
    ):
        return "\n\n".join(f"**{key}**\n\n{text}" for key, text in prose)
    if isinstance(prose, list) and prose and all(isinstance(text, str) for text in prose):
        return "\n\n".join("- " + text.replace("\n", "\n  ") for text in prose)
    return answer


def parse_quick_answer(output: str) -> tuple[str, dict[str, object] | None]:
    stripped = output.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].strip().lower() in {"```json", "```"} and lines[-1].strip() == "```":
            stripped = "\n".join(lines[1:-1]).strip()
    try:
        value = json.loads(stripped)
    except json.JSONDecodeError:
        try:
            value = json.loads(_repair_latex_json(stripped))
        except json.JSONDecodeError:
            return output, None
    if not isinstance(value, dict) or set(value) != {"answer", "viewer_intent"}:
        return output, None
    answer = value.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        return output, None
    try:
        intent = normalized_quick_viewer_intent(value.get("viewer_intent"))
    except QuickIntentError:
        intent = None
    return _quick_answer_text(answer.strip()), intent
