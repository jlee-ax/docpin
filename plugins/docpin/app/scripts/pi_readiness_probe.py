from __future__ import annotations

from pi_docpin_client import get_json, post_json
from pi_errors import DocPinTransportError


def first_inventory_id(inventory_payload: dict[str, object]) -> str:
    inventory = inventory_payload.get("inventory")
    if not isinstance(inventory, dict):
        return ""
    for group in ("sections", "tables", "figures", "captions", "equations", "texts"):
        items = inventory.get(group)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]:
                return item["id"]
    return ""


def evidence_readiness_probe(base_url: str, claim: dict[str, object], token: str | None) -> dict[str, object]:
    source_id = claim.get("source_id") if isinstance(claim.get("source_id"), str) else ""
    probe: dict[str, object] = {
        "base_url": base_url.rstrip("/"),
        "source_id": source_id,
        "status_checked": False,
        "inventory_ok": False,
        "evidence_probe_ok": False,
        "ready": False,
    }
    if not source_id:
        probe["error"] = "missing_source_id"
        return probe

    try:
        status_payload = get_json(base_url, f"/api/paper-agent/status?source_id={source_id}", token)
    except DocPinTransportError as error:
        probe["status_error"] = str(error)
        return probe
    probe["status_checked"] = True
    paper_agent = status_payload.get("paper_agent")
    if isinstance(paper_agent, dict):
        probe["status"] = paper_agent.get("status") if isinstance(paper_agent.get("status"), str) else ""
        probe["ready_level"] = paper_agent.get("ready_level") if isinstance(paper_agent.get("ready_level"), str) else ""
        probe["readiness_state"] = paper_agent.get("readiness_state") if isinstance(paper_agent.get("readiness_state"), str) else ""
        capabilities = paper_agent.get("capabilities")
        if isinstance(capabilities, dict):
            probe["inventory_capable"] = capabilities.get("inventory_context") is True
            probe["evidence_capable"] = capabilities.get("evidence_resolver") is True

    try:
        inventory_payload = get_json(base_url, f"/api/paper-agent/inventory?source_id={source_id}", token)
        probe["inventory_ok"] = True
        evidence_id = first_inventory_id(inventory_payload)
        if evidence_id:
            probe["probe_evidence_id"] = evidence_id
            evidence_payload = post_json(base_url, "/api/paper-agent/evidence", {"source_id": source_id, "ids": [evidence_id]}, token)
            selected = evidence_payload.get("selected_details")
            fallback = evidence_payload.get("evidence")
            probe["evidence_probe_ok"] = (isinstance(selected, list) and bool(selected)) or (isinstance(fallback, list) and bool(fallback))
        else:
            probe["evidence_probe_error"] = "inventory_has_no_ids"
    except DocPinTransportError as error:
        probe["inventory_error"] = str(error)

    probe["ready"] = (
        probe.get("status") == "ready"
        and probe.get("inventory_ok") is True
        and probe.get("evidence_probe_ok") is True
    )
    return probe
