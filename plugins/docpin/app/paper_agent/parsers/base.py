from __future__ import annotations

from pathlib import Path
from typing import Protocol

from paper_agent.models import ParsedDocument


class Parser(Protocol):
    name: str

    def parse(self, cache_path: Path) -> ParsedDocument | None:
        ...
