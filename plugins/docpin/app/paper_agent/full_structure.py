from __future__ import annotations

from paper_agent.structure_inventory import build_inventory
from paper_agent.structure_normalize import normalize_docling_structure
from paper_agent.structure_resolver import resolve_structure_ids, visual_target_for_id
from paper_agent.structure_ids import with_structure_metadata
from paper_agent.structure_graph import NeighborhoodError, bounded_structure_neighbors

__all__ = [
    "build_inventory",
    "bounded_structure_neighbors",
    "NeighborhoodError",
    "normalize_docling_structure",
    "resolve_structure_ids",
    "visual_target_for_id",
    "with_structure_metadata",
]
