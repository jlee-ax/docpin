"""Bounded public transport for presentation metadata, never citation authority."""
from bisect import bisect_right
from hashlib import sha256
import json
import re


FIELDS = frozenset(("answer_presentation_version", "answer_presentation"))
_LIMIT = 65536
_DIGEST = re.compile(r"[0-9a-f]{64}")
_DELIMS = {"inline_math": ("\\(", "\\)"), "display_math": ("\\[", "\\]"), "inline_code": ("`", "`")}
_BAD_BODY = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff]")
_NEWLINE = re.compile("[\r\n\u2028\u2029]")
_BAD_MATH = re.compile(r"\\(?:href|url|includegraphics|htmlClass|htmlId|htmlStyle|htmlData)\b|\[redacted\]|\t", re.ASCII)
# JS String.trim uses ECMAScript whitespace, including BOM but not zero-width space.
_TRIM = "\t\n\v\f\r \xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"


def has_answer_body(value: object) -> bool:
    """Check presence only. Never trim the bytes bound to a review or citation."""
    return isinstance(value, str) and re.search(r"[^\s\ufeff\u200b]", value) is not None


def _record(obj, *keys):
    return type(obj) is dict and len(obj) == len(keys) and all(key in obj for key in keys)


def _array(obj, low, high):
    return type(obj) is list and low <= len(obj) <= high


def _integer(n, limit):
    # JSON.parse in JS does not distinguish 2, 2e0 and 2.0; booleans are not numbers.
    return (type(n) is int or type(n) is float and n.is_integer()) and 0 <= n <= limit


def _canonical_value(value):
    # Only called after validation of the entire closed, bounded JSON schema.
    if type(value) is dict:
        return {k: _canonical_value(v) for k, v in value.items()}
    if type(value) is list:
        return [_canonical_value(v) for v in value]
    return int(value) if type(value) is float else value


def _validate(layout, view):
    # view is exact well-formed UTF-16LE. None checks metadata without certifying a body.
    size = _LIMIT if view is None else len(view) // 2
    if (not _record(layout, "version", "unit", "spans", "tables", "escapes")
            or not _integer(layout["version"], 2) or layout["version"] != 2 or layout["unit"] != "utf16"
            or not _array(layout["spans"], 0, 896) or not _array(layout["tables"], 0, 12)
            or not _array(layout["escapes"], 0, size // 2)):
        return False

    def legal(n):
        return (_integer(n, size)
                and (view is None or n == size or view[2 * int(n) + 1] & 0xfc != 0xdc))

    def matches(at, literal):
        return view is None or view.startswith(literal.encode("utf-16-le"), 2 * at)

    tables, cells, spans = [], [], []
    previous = 0
    for table in layout["tables"]:
        if (not _record(table, "start", "end", "rows") or not legal(table["start"]) or not legal(table["end"])
                or not previous <= table["start"] < table["end"] or not _array(table["rows"], 2, 61)):
            return False
        rows = table["rows"]
        if not _array(rows[0], 2, 12):
            return False
        width = len(rows[0])
        if len(cells) + width * len(rows) > 512:
            return False
        start, end = int(table["start"]), int(table["end"])
        cursor = start
        for i, row in enumerate(rows):
            if not _array(row, width, width) or not matches(cursor, "| "):
                return False
            cursor += 2
            for j, cell in enumerate(row):
                if j:
                    if not matches(cursor, " | "):
                        return False
                    cursor += 3
                if (not _record(cell, "start", "end") or not legal(cell["start"]) or not legal(cell["end"])
                        or cell["start"] != cursor or not cursor <= cell["end"] <= end):
                    return False
                right = int(cell["end"])
                if not i and cursor == right:
                    return False
                if view is not None:
                    source = view[2 * cursor:2 * right].decode("utf-16-le")
                    if _NEWLINE.search(source) or not i and not source.strip(_TRIM):
                        return False
                cells.append((cursor, right))
                cursor = right
            suffix = " |" + ("\n" if i + 1 < len(rows) else "")
            if not i:
                suffix += "| " + " | ".join(["---"] * width) + " |\n"
            if not matches(cursor, suffix):
                return False
            cursor += len(suffix)
        if cursor != end:
            return False
        tables.append((start, end))
        previous = end

    # Sorted disjoint ranges: find the first end strictly after this start.
    # This skips zero-width cells and mirrors the JS containment/overlap test.
    def relation(ranges, ends, a, b):
        index = bisect_right(ends, a)
        if index == len(ranges):
            return False, False
        left, right = ranges[index]
        return left <= a and b <= right, left < b

    table_ends = [end for _, end in tables]
    cell_ends = [end for _, end in cells]
    previous = math_count = math_chars = code_count = 0
    for s in layout["spans"]:
        if (not _record(s, "type", "start", "end", "inner_start", "inner_end")
                or type(s["type"]) is not str or s["type"] not in _DELIMS
                or not all(legal(s[k]) for k in ("start", "end", "inner_start", "inner_end"))):
            return False
        kind = s["type"]
        left, right = _DELIMS[kind]
        start, end, a, b = (int(s[k]) for k in ("start", "end", "inner_start", "inner_end"))
        if (start < previous or a != start + len(left) or b <= a or end != b + len(right)
                or not matches(start, left) or not matches(b, right)):
            return False
        if kind == "inline_code":
            code_count += 1
            if code_count > 128 or b - a > 16000:
                return False
        else:
            math_count += 1
            math_chars += b - a
            if math_count > 768 or b - a > 4000 or math_chars > 16000:
                return False
        if view is not None:
            source = view[2 * a:2 * b].decode("utf-16-le")
            if ((kind != "display_math" and _NEWLINE.search(source))
                    or (kind != "inline_code" and (not source.strip(_TRIM) or _BAD_MATH.search(source)))):
                return False
        if relation(tables, table_ends, start, end)[1] and (
                kind == "display_math" or not relation(cells, cell_ends, start, end)[0]):
            return False
        spans.append((start, end))
        previous = end

    span_ends = [end for _, end in spans]
    previous = 0
    for n in layout["escapes"]:
        if not legal(n):
            return False
        pos = int(n)
        if (pos < previous or not matches(pos, "\\|") or not relation(cells, cell_ends, pos, pos + 2)[0]
                or relation(spans, span_ends, pos, pos + 2)[1]):
            return False
        previous = pos + 2
    return True


def valid_presentation(value, answer=None):
    if (not _record(value, "version", "body_sha256", "layout_sha256", "layout")
            or not _integer(value["version"], 2) or value["version"] != 2
            or any(type(value[k]) is not str or not _DIGEST.fullmatch(value[k])
                   for k in ("body_sha256", "layout_sha256"))):
        return False
    view = None
    if answer is not None:
        if type(answer) is not str or len(answer) > _LIMIT or _BAD_BODY.search(answer):
            return False
        body = answer.encode("utf-8")
        if len(body) > _LIMIT or sha256(body).hexdigest() != value["body_sha256"]:
            return False
        view = answer.encode("utf-16-le")
    layout = value["layout"]
    if not _validate(layout, view):
        return False
    canonical = json.dumps(_canonical_value(layout), sort_keys=True, separators=(",", ":")).encode("ascii")
    return sha256(canonical).hexdigest() == value["layout_sha256"]


def normalized_presentation_fields(trace, answer):
    if not FIELDS.intersection(trace):
        return {}
    marker = "answer_presentation_version"
    version = trace.get(marker)
    envelope = trace.get("answer_presentation")
    if _integer(version, 1) and version == 1 and "answer_presentation" not in trace:
        return {marker: 1}

    def v2(number):
        return _integer(number, 2) and number == 2

    # Do not erase an unsupported discriminator: a reviewed v2 fallback can
    # retain independently bound links; an unsupported format cannot.
    known = marker not in trace or v2(version)
    if envelope is not None:
        known = known and type(envelope) is dict and v2(envelope.get("version"))
        layout = envelope.get("layout") if known else None
        if type(layout) is dict and "version" in layout:
            known = v2(layout["version"])
    if known and answer is not None and valid_presentation(envelope, answer):
        return {marker: 2, "answer_presentation": envelope}
    public = 2 if known and marker in trace else 0
    return {marker: public, "answer_presentation": {"version": public, "unavailable": True}}
