"""Display-only theoretical assessments over the current active graph."""
from pathlib import Path

from paper_agent import history_foundations


def history_priorities(canonical_path: Path, lens_path: Path, *, canonical_digest="", scope_id="") -> dict:
    if canonical_digest and (len(canonical_digest) != 64 or
                             any(c not in "0123456789abcdef" for c in canonical_digest)):
        raise ValueError("history priorities query is invalid")
    graph = history_foundations.graph_snapshot(canonical_path, lens_path, canonical_digest)
    meta = graph["meta"]
    state = history_foundations.load(Path(canonical_path).with_name("history.foundations.json"), scope_id)
    linked = {e[side] for e in graph["edges"] for side in ("source", "target")}
    return {"authority": "display_only", "snapshot": graph["cohort"], "revision": meta["revision"],
            "canonical_digest": meta["canonical_digest"], "edge_count": meta["edge_count"],
            "main_node_id": meta["main_node_id"], "node_count": len(graph["nodes"]),
            "unlinked_count": sum(i not in linked for i in graph["nodes"]),
            **history_foundations.view(state, graph)}
