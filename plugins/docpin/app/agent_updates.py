"""Persistent, disposable Pi update receipts; no credentials or research data."""
from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path


class PiUpdates:
    def __init__(self, path: Path, writer):
        self.path, self.writer = path, writer
        self.record = {}
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if (isinstance(value, dict) and set(value) == {"context", "version", "checked_at", "attempted_at", "failures"}
                    and isinstance(value["context"], str) and re.fullmatch(r"[0-9a-f]{64}", value["context"])
                    and isinstance(value["version"], str) and (not value["version"] or re.fullmatch(r"0\.87\.[0-9]{1,4}", value["version"]))
                    and type(value["failures"]) is int and 0 <= value["failures"] <= 5
                    and all(type(value[k]) in (int, float) and math.isfinite(value[k]) and value[k] >= 0 for k in ("checked_at", "attempted_at"))):
                self.record = value
        except (OSError, ValueError, UnicodeError):
            # A lost cache triggers verification again; it cannot prevent sign-in.
            self.record = {}

    def matching(self, context: str):
        return self.record if context and self.record.get("context") == context else {}

    def due(self, context: str) -> bool:
        if not context:
            return False
        record = self.matching(context)
        interval = min(3600, 300 * 2 ** (record["failures"] - 1)) if record.get("failures") else 86400
        elapsed = time.time() - record.get("attempted_at", 0)
        return not record or elapsed < 0 or elapsed >= interval

    def finish(self, context: str, version: str, failed: bool = False) -> None:
        previous = self.matching(context)
        now = time.time()
        record = {"context": context,
                  "version": previous.get("version", "") if failed else version,
                  "checked_at": previous.get("checked_at", 0) if failed else now,
                  "attempted_at": now,
                  "failures": min(5, previous.get("failures", 0) + 1) if failed else 0}
        self.record = record
        self.writer(self.path, record)
