"""User annotations, separate from parsed evidence and semantic knowledge."""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import re
import sqlite3
from pathlib import Path

COLORS = ("yellow", "green", "pink", "blue", "orange")
MAX_ANNOTATIONS = 2000
MAX_RECTS = 128
MAX_NOTE = 4000
ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")


class AnnotationError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def validate_annotation(value: object) -> dict:
    fields = {"id", "kind", "color", "text", "quote", "rects"}
    if not isinstance(value, dict) or set(value) not in (fields, fields | {"opacity"}):
        raise AnnotationError("Invalid annotation.")
    if "opacity" in value and (type(value["opacity"]) is not int or not 10 <= value["opacity"] <= 100):
        raise AnnotationError("Opacity must be an integer between 10 and 100.")
    if (not isinstance(value["id"], str) or not ID_RE.fullmatch(value["id"])
            or value["kind"] not in ("highlight", "underline", "note") or value["color"] not in COLORS
            or not isinstance(value["text"], str) or len(value["text"]) > MAX_NOTE
            or not isinstance(value["quote"], str) or len(value["quote"]) > 4000
            or (value["kind"] != "note" and value["text"])):
        raise AnnotationError("Invalid annotation content.")
    validate_rects(value["rects"])
    return value


def validate_rects(rects: object) -> None:
    if not isinstance(rects, list) or not 1 <= len(rects) <= MAX_RECTS:
        raise AnnotationError("Select a smaller region (up to 128 text fragments).")
    for rect in rects:
        if (not isinstance(rect, dict) or set(rect) != {"page", "box"}
                or type(rect["page"]) is not int or not 1 <= rect["page"] <= 100000
                or not isinstance(rect["box"], list) or len(rect["box"]) != 4
                or any(type(n) not in (float, int) or abs(n) > 100000 or not math.isfinite(n) for n in rect["box"])
                or rect["box"][0] >= rect["box"][2] or rect["box"][1] >= rect["box"][3]):
            raise AnnotationError("Invalid PDF annotation coordinates.")


def _encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


@contextlib.contextmanager
def _database(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(path, timeout=3)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS documents (
                fingerprint TEXT PRIMARY KEY, revision INTEGER NOT NULL, undo TEXT);
            CREATE TABLE IF NOT EXISTS annotations (
                fingerprint TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL,
                PRIMARY KEY (fingerprint, id));
            CREATE TABLE IF NOT EXISTS operations (
                fingerprint TEXT NOT NULL, id TEXT NOT NULL, digest TEXT NOT NULL,
                revision INTEGER NOT NULL, PRIMARY KEY (fingerprint, id));
        """)
        yield db


def _read(db, fingerprint: str) -> dict:
    document = db.execute("SELECT revision,undo FROM documents WHERE fingerprint=?", (fingerprint,)).fetchone()
    rows = db.execute("SELECT data FROM annotations WHERE fingerprint=? ORDER BY rowid LIMIT ?",
                      (fingerprint, MAX_ANNOTATIONS + 1)).fetchall()
    if len(rows) > MAX_ANNOTATIONS:
        raise AnnotationError("Annotation storage exceeds the supported document size.", 409)
    return {"revision": document[0] if document else 0, "can_undo": bool(document and document[1]),
            "annotations": [validate_annotation(json.loads(row[0])) for row in rows]}


def read_annotations(path: Path, fingerprint: str) -> dict:
    if not path.exists():
        return {"revision": 0, "can_undo": False, "annotations": []}
    with _database(path) as db, db:
        db.execute("BEGIN")
        return _read(db, fingerprint)


def annotation_write_bytes(path: Path, fingerprint: str, change: object) -> int:
    incoming = 3 * len(_encode(change).encode()) if isinstance(change, dict) and change.get("type") == "batch" else 0
    if not path.exists() or not isinstance(change, dict) or change.get("type") not in ("clear", "undo", "batch"):
        return 256 * 1024 + incoming
    with _database(path) as db:
        size = db.execute("SELECT coalesce(sum(length(cast(data AS blob))),0) FROM annotations WHERE fingerprint=?", (fingerprint,)).fetchone()[0]
        undo = db.execute("SELECT coalesce(length(cast(undo AS blob)),0) FROM documents WHERE fingerprint=?", (fingerprint,)).fetchone()
        return 256 * 1024 + incoming + 3 * (size + (undo[0] if undo else 0))


def _record_operation(db, fingerprint, operation_id, digest, revision):
    db.execute("INSERT INTO operations VALUES (?,?,?,?)", (fingerprint, operation_id, digest, revision))
    db.execute("DELETE FROM operations WHERE fingerprint=? AND rowid NOT IN (SELECT rowid FROM operations WHERE fingerprint=? ORDER BY rowid DESC LIMIT 65)", (fingerprint, fingerprint))


def mutate_annotations(path: Path, fingerprint: str, revision: object, operation_id: object, change: object) -> dict:
    if (type(revision) is not int or revision < 0 or not isinstance(operation_id, str)
            or not ID_RE.fullmatch(operation_id) or not isinstance(change, dict)):
        raise AnnotationError("Invalid annotation operation.")
    kind = change.get("type")
    expected = {"type", "annotation"} if kind == "put" else {"type", "id"} if kind == "delete" else {"type", "changes"} if kind == "batch" else {"type"}
    if kind not in ("put", "delete", "clear", "undo", "batch") or set(change) != expected:
        raise AnnotationError("Invalid annotation operation.")
    changes = change.get("changes") if kind == "batch" else [change] if kind in ("put", "delete") else []
    if not isinstance(changes, list) or (kind == "batch" and not 1 <= len(changes) <= 16):
        raise AnnotationError("Invalid annotation batch.")
    ids = set()
    for item in changes:
        if not isinstance(item, dict):
            raise AnnotationError("Invalid annotation change.")
        if item.get("type") == "put" and set(item) == {"type", "annotation"}:
            item_id = validate_annotation(item["annotation"])["id"]
        elif item.get("type") == "delete" and set(item) == {"type", "id"} and isinstance(item["id"], str) and ID_RE.fullmatch(item["id"]):
            item_id = item["id"]
        else:
            raise AnnotationError("Invalid annotation change.")
        if item_id in ids:
            raise AnnotationError("An annotation appears twice in this batch.")
        ids.add(item_id)
    digest = hashlib.sha256(_encode(change).encode()).hexdigest()
    with _database(path) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old_op = db.execute("SELECT digest FROM operations WHERE fingerprint=? AND id=?", (fingerprint, operation_id)).fetchone()
        if old_op:
            if old_op[0] != digest:
                raise AnnotationError("This annotation operation was already used for a different change.", 409)
            return {**_read(db, fingerprint), "replayed": True}
        row = db.execute("SELECT revision,undo FROM documents WHERE fingerprint=?", (fingerprint,)).fetchone()
        if revision != (row[0] if row else 0):
            raise AnnotationError("Annotations changed in another action or tab. Reload annotations before trying again.", 409)
        undo = None
        if changes:
            undo = {"remove": [], "restore": []}
            for item in changes:
                item_id = item["annotation"]["id"] if item["type"] == "put" else item["id"]
                old = db.execute("SELECT data FROM annotations WHERE fingerprint=? AND id=?", (fingerprint, item_id)).fetchone()
                if item["type"] == "put" and old and "opacity" not in item["annotation"]:
                    previous = json.loads(old[0])
                    if "opacity" in previous:
                        item = {**item, "annotation": {**item["annotation"], "opacity": previous["opacity"]}}
                if item["type"] == "put" and old and old[0] == _encode(item["annotation"]):
                    continue
                undo["remove"].append(item_id)
                if old:
                    undo["restore"].append(json.loads(old[0]))
                if item["type"] == "put":
                    db.execute("INSERT INTO annotations VALUES (?,?,?) ON CONFLICT(fingerprint,id) DO UPDATE SET data=excluded.data",
                               (fingerprint, item_id, _encode(item["annotation"])))
                elif old:
                    db.execute("DELETE FROM annotations WHERE fingerprint=? AND id=?", (fingerprint, item_id))
                else:
                    raise AnnotationError("This annotation no longer exists.", 409)
            if not undo["remove"]:
                _record_operation(db, fingerprint, operation_id, digest, revision)
                return _read(db, fingerprint)
            if db.execute("SELECT count(*) FROM annotations WHERE fingerprint=?", (fingerprint,)).fetchone()[0] > MAX_ANNOTATIONS:
                raise AnnotationError("This PDF has reached 2,000 annotations. No existing annotations were removed.", 409)
        elif kind == "clear":
            undo = {"remove": [], "restore": _read(db, fingerprint)["annotations"]}
            db.execute("DELETE FROM annotations WHERE fingerprint=?", (fingerprint,))
        else:
            if not row or not row[1]:
                raise AnnotationError("There is no annotation change to undo.", 409)
            saved = json.loads(row[1])
            if (not isinstance(saved, dict) or set(saved) != {"remove", "restore"}
                    or not isinstance(saved["remove"], list) or not isinstance(saved["restore"], list)
                    or len(saved["remove"]) > MAX_ANNOTATIONS or len(saved["restore"]) > MAX_ANNOTATIONS
                    or any(not isinstance(n, str) or not ID_RE.fullmatch(n) for n in saved["remove"])):
                raise AnnotationError("Saved annotation undo data is invalid.", 409)
            for item_id in saved["remove"]:
                db.execute("DELETE FROM annotations WHERE fingerprint=? AND id=?", (fingerprint, item_id))
            for item in saved["restore"]:
                validate_annotation(item)
                db.execute("INSERT OR REPLACE INTO annotations VALUES (?,?,?)", (fingerprint, item["id"], _encode(item)))
        db.execute("INSERT INTO documents VALUES (?,?,?) ON CONFLICT(fingerprint) DO UPDATE SET revision=excluded.revision,undo=excluded.undo",
                   (fingerprint, revision + 1, _encode(undo) if undo else None))
        _record_operation(db, fingerprint, operation_id, digest, revision + 1)
        return _read(db, fingerprint)
