"""Validate partitioned review lineage, not mathematical or source judgments."""
from __future__ import annotations

import hashlib
import json
import math
import re


ROLE = "math_fidelity_reviewer"
TOOL = "docpin_submit_math_fidelity"
HASH = re.compile(r"^[0-9a-f]{64}$")


def _require(condition: object) -> None:
    if not condition:
        raise ValueError("math_partition_invalid")


def _sha(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


def _seal(value: object, field: str) -> dict:
    _require(isinstance(value, dict) and isinstance(value.get(field), str) and HASH.fullmatch(value[field]))
    rest = {key: item for key, item in value.items() if key != field}
    _require(_sha(rest) == value[field])
    return value


def _unique(value: object, limit: int) -> bool:
    return (isinstance(value, list) and len(value) <= limit
            and all(isinstance(item, str) and 0 < len(item) <= 256 for item in value)
            and len(set(value)) == len(value))


def _ownership(phase: dict) -> dict:
    keys = ("part_id", "phase_index", "kind", "claim_keys", "root_keys", "required_root_keys")
    return {key: phase[key] for key in (*keys, *(("owner_ids",) if "owner_ids" in phase else ()))}


def _events(value: object, generation: int) -> None:
    _require(isinstance(value, list) and 2 <= len(value) <= 32)
    opened, complete = False, False
    for index, event in enumerate(value):
        _require(isinstance(event, dict))
        start = event.get("event") == "tool_execution_start"
        keys = {"role", "generation", "sequence", "event", "tool"}
        _require(set(event) == (keys if start else keys | {"status"}) and event["role"] == ROLE
                 and type(event["generation"]) is int and event["generation"] == generation
                 and type(event["sequence"]) is int and event["sequence"] == index + 1 and event["tool"] == TOOL)
        if start:
            _require(not opened)
            opened = True
        else:
            _require(opened and event["event"] == "tool_execution_end" and event["status"] in {"complete", "error"})
            opened, complete = False, event["status"] == "complete"
    _require(not opened and complete)


def _owned(value: object, phase: dict) -> None:
    _require(isinstance(value, dict) and set(value) <= set(phase["root_keys"])
             and set(phase["required_root_keys"]) <= set(value))
    if phase["claim_keys"]:
        _require(isinstance(value.get("claims"), dict) and set(value["claims"]) == set(phase["claim_keys"]))
    else:
        _require("claims" not in value)


def _assemble(frame: dict, accepted: list[dict], *, correction: bool = True,
              repair_count: int | None = None) -> dict:
    count = len(frame["phases"])
    _require(len(accepted) >= count)
    replacements = accepted[count:(count + (repair_count if repair_count is not None else len(accepted))
                                    if frame["version"] >= 2 else count + 1)] if correction else []
    claims = {}
    for key in frame["claim_keys"]:
        replacement = next((item for item in reversed(replacements) if key in item["phase"]["claim_keys"]), None)
        receipt = replacement if replacement and key in replacement["phase"]["claim_keys"] else next(
            (item for item in accepted[:count] if key in item["phase"]["claim_keys"]), None)
        _require(receipt is not None and key in receipt["value"].get("claims", {}))
        claims[key] = receipt["value"]["claims"][key]
    global_value = next((item for item in reversed(replacements)
                         if any(key != "claims" for key in item["phase"]["root_keys"])), accepted[count - 1])["value"]
    return {key: claims if key == "claims" else global_value[key] for key in frame["root_keys"]
            if key == "claims" or key in global_value}


def _retention_parity(component: dict, state: dict) -> None:
    table = component["value"].get("retention_context")
    if not isinstance(table, dict) or not any(isinstance(needed, list) for needed in table.values()):
        return
    keys = state["frame"]["claim_keys"]
    _require(all(re.fullmatch(r"(0|[1-9]\d*):(0|[1-9]\d*)", key) for key in keys))
    ids = {int(key.split(":")[0]) for key in keys}
    _require(len(ids) <= 96 and all(0 <= key < 96 for key in ids))
    count = len(state["frame"]["phases"])
    global_receipt = next((item for item in reversed(state["accepted"][count:])
                           if any(key != "claims" for key in item["phase"]["root_keys"])),
                          state["accepted"][count - 1])
    rows = global_receipt["raw_value"].get("retention_context")
    _require(isinstance(rows, list) and len(rows) <= len(ids)
             and _sha(rows) == _sha(global_receipt["value"].get("retention_context"))
             and all(isinstance(row, dict) and set(row) == {"segment_id", "needed_segment_ids"}
                     and type(row["segment_id"]) is int and row["segment_id"] in ids for row in rows)
             and len({row["segment_id"] for row in rows}) == len(rows))
    decoded = {str(row["segment_id"]): row["needed_segment_ids"] for row in rows}
    _require(all(needed is None or isinstance(needed, list) and len(needed) < max(1, len(ids))
                 and all(type(key) is int and key in ids and str(key) != owner for key in needed)
                 and len(set(needed)) == len(needed) for context in (decoded, table)
                 for owner, needed in context.items())
             and decoded == table)


def validate_math_partition(component: dict, *, request_binding: dict | None = None,
                            committed: bool = True) -> None:
    """Require every native part and its exact owner; a last event pair is insufficient."""
    state = _seal(component.get("math_partition"), "manifest_sha256")
    _require(len(json.dumps(state, ensure_ascii=False).encode()) <= 2 * 1024 * 1024)
    frame = state.get("frame")
    _require(isinstance(frame, dict) and type(state.get("version")) is int and state["version"] in {1, 2, 3}
             and frame.get("version") == state["version"]
             and frame.get("role") == ROLE and frame.get("submit_name") == TOOL
             and _sha(frame) == state.get("frame_sha256"))
    _require(all(isinstance(frame.get(key), str) and HASH.fullmatch(frame[key]) for key in (
        "answer_sha256", "input_sha256", "review_context_sha256", "request_binding_sha256", "canonical_schema_sha256",
        "wire_schema_sha256", "system_prompt_sha256", "prompt_sha256", "wire_instruction_sha256", "model_context_sha256")))
    binding = frame.get("request_binding")
    _require(isinstance(binding, dict) and binding and _sha(binding) == frame["request_binding_sha256"]
             and binding == component.get("request_binding") and (request_binding is None or binding == request_binding)
             and type(frame.get("generation")) is int and frame["generation"] > 0
             and type(component.get("generation")) is int
             and all(component.get(key) == frame[key] for key in (
                 "answer_sha256", "input_sha256", "review_context_sha256", "generation")))
    claims, roots, required = (frame.get(key) for key in ("claim_keys", "root_keys", "required_root_keys"))
    _require(_unique(claims, 256) and len(claims) > 8 and _unique(roots, 32) and "claims" in roots
             and _unique(required, 32) and "claims" in required and set(required) <= set(roots))
    phases = frame.get("phases")
    _require(isinstance(phases, list) and len(phases) == math.ceil(len(claims) / 8) + 1)
    phase_keys = {"part_id", "phase_index", "kind", "claim_keys", "root_keys", "required_root_keys",
                  "schema_sha256", "ownership_sha256"}
    for index, phase in enumerate(phases):
        global_phase = index == len(phases) - 1
        _require(isinstance(phase, dict) and set(phase) == phase_keys
                 and phase["phase_index"] == index and type(phase["phase_index"]) is int
                 and phase["part_id"] == ("global" if global_phase else f"claims-{index:03d}")
                 and phase["kind"] == ("global" if global_phase else "claims")
                 and phase["claim_keys"] == ([] if global_phase else claims[index * 8:(index + 1) * 8])
                 and phase["root_keys"] == [key for key in roots if (key != "claims") == global_phase]
                 and phase["required_root_keys"] == [key for key in required if key in phase["root_keys"]]
                 and isinstance(phase["schema_sha256"], str) and HASH.fullmatch(phase["schema_sha256"])
                 and phase["ownership_sha256"] == _sha(_ownership(phase)))
    if state["version"] >= 2:
        _validate_bounded_state(component, state, frame, phase_keys, committed)
        if committed:
            _retention_parity(component, state)
        return
    correction, failure = state.get("correction"), state.get("assembly_failure")
    if correction is not None:
        _require(isinstance(correction, dict) and set(correction) == phase_keys
                 and isinstance(failure, dict) and isinstance(failure.get("path"), list) and len(failure["path"]) <= 32)
        path = failure["path"]
        claimed = len(path) > 0 and path[0] == "claims"
        owner = next((phase for phase in phases if len(path) > 1 and path[1] in phase["claim_keys"]), None)
        _require((not claimed or owner is not None) and correction["kind"] == "correction"
                 and correction["phase_index"] == len(phases)
                 and type(correction["phase_index"]) is int
                 and correction["claim_keys"] == (owner["claim_keys"] if claimed else [])
                 and correction["part_id"] == f"correction-{owner['part_id'] if claimed else 'global'}"
                 and correction["root_keys"] == [key for key in roots if key != "claims" or claimed]
                 and correction["required_root_keys"] == [key for key in required if key in correction["root_keys"]]
                 and correction["ownership_sha256"] == _sha(_ownership(correction))
                 and isinstance(correction["schema_sha256"], str) and HASH.fullmatch(correction["schema_sha256"]))
    dispatches, accepted = state.get("dispatches"), state.get("accepted")
    _require(isinstance(dispatches, list) and len(dispatches) <= len(phases) + 1
             and isinstance(accepted, list) and len(accepted) <= len(phases) + 1)
    initial = extra = 0
    for index, dispatch in enumerate(dispatches):
        _require(isinstance(dispatch, dict))
        phase = next((phase for phase in phases if phase["part_id"] == dispatch.get("part_id")), None)
        phase = phase or (correction if correction and correction["part_id"] == dispatch.get("part_id") else None)
        _require(phase is not None and dispatch.get("dispatch_index") == index + 1
                 and type(dispatch["dispatch_index"]) is int and dispatch.get("frame_sha256") == state["frame_sha256"]
                 and dispatch.get("request_binding_sha256") == frame["request_binding_sha256"]
                 and dispatch.get("schema_sha256") == phase["schema_sha256"]
                 and dispatch.get("ownership_sha256") == phase["ownership_sha256"]
                 and dispatch.get("reserved_by") in {"before_request", "correction"})
        if dispatch.get("kind") == "initial":
            _require(initial < len(phases) and dispatch["reserved_by"] == "before_request" and phase == phases[initial])
            initial += 1
        else:
            extra += 1
            _require(dispatch.get("kind") == "extra" and extra == 1
                     and (initial == len(phases) if phase == correction else initial > 0 and phase == phases[initial - 1]))
    base_count = min(len(accepted), len(phases))
    _require(base_count <= initial <= base_count + 1)
    previous = 0
    for index, receipt in enumerate(accepted):
        receipt = _seal(receipt, "receipt_sha256")
        phase = phases[index] if index < len(phases) else correction
        number = receipt.get("dispatch_index")
        _require(phase is not None and type(number) is int and previous < number <= len(dispatches))
        dispatch = dispatches[number - 1]
        _require(receipt.get("phase") == phase and receipt.get("frame_sha256") == state["frame_sha256"]
                 and receipt.get("request_binding_sha256") == frame["request_binding_sha256"]
                 and dispatch["part_id"] == phase["part_id"]
                 and dispatch == [item for item in dispatches if item["part_id"] == phase["part_id"]][-1]
                 and isinstance(receipt.get("usage"), dict)
                 and type(receipt.get("duration_ms")) in (int, float)
                 and math.isfinite(receipt["duration_ms"]) and receipt["duration_ms"] >= 0
                 and _sha(receipt.get("raw_value")) == receipt.get("native_submission_sha256")
                 and _sha(receipt.get("value")) == receipt.get("admitted_sha256"))
        previous = number
        _owned(receipt["raw_value"], phase)
        _owned(receipt["value"], phase)
        _events(receipt.get("events"), frame["generation"])
    _require(state.get("status") in {"pending", "assembly_failed", "committed"}
             and component.get("events") == (accepted[-1]["events"] if accepted else [])
             and type(component.get("duration_ms")) in (int, float)
             and component.get("duration_ms") == sum(item["duration_ms"] for item in accepted))
    if failure is not None:
        _require(isinstance(failure, dict) and _sha(_assemble(frame, accepted, correction=False))
                 == failure.get("raw_assembly_sha256"))
    if state["status"] == "committed":
        _require(len(accepted) == len(phases) + int(correction is not None)
                 and initial == len(phases) and state.get("terminal_part_id") == accepted[-1]["phase"]["part_id"]
                 and _sha(_assemble(frame, accepted)) == state.get("raw_assembly_sha256")
                 and isinstance(state.get("canonical_sha256"), str) and HASH.fullmatch(state["canonical_sha256"]))
    if committed:
        _require(state["status"] == "committed" and "admitted_submission_sha256" not in component
                 and isinstance(component.get("value"), dict) and _sha(component["value"]) == state["canonical_sha256"]
                 and isinstance(component["value"].get("claims"), dict) and set(component["value"]["claims"]) == set(claims))
        _retention_parity(component, state)
    elif state["status"] != "committed":
        _require(all(state.get(key) is None for key in ("raw_assembly_sha256", "canonical_sha256", "terminal_part_id")))


def _concurrent_order(state: dict) -> None:
    """Replay sealed event order; only one fixed two-claim wave may overlap."""
    frame = state["frame"]
    phases = frame["phases"] + [item["phase"] for item in state["repairs"]]
    active: dict[str, int] = {}
    finished: set[str] = set()
    started: set[str] = set()
    for rows in (state["dispatches"], state["accepted"]):
        _require(all(type(item.get("event_index")) is int
                     and item["event_index"] > (rows[index - 1]["event_index"] if index else 0)
                     for index, item in enumerate(rows)))
    events = [("dispatch", value) for value in state["dispatches"]] + [
        ("receipt", value) for value in state["accepted"]]
    _require(all(type(value.get("event_index")) is int for _, value in events))
    events.sort(key=lambda event: event[1]["event_index"])
    for index, (kind, value) in enumerate(events):
        _require(value["event_index"] == index + 1)
        identity = value["part_id"] if kind == "dispatch" else value["phase"]["part_id"]
        phase = next((item for item in phases if item["part_id"] == identity), None)
        _require(phase is not None and identity not in finished)
        if kind == "receipt":
            _require(active.get(identity) == value["dispatch_index"])
            del active[identity]
            finished.add(identity)
            continue
        if value["kind"] == "initial":
            _require(identity not in started and phase["kind"] != "correction")
            if phase["kind"] == "claims":
                wave_start = phase["phase_index"] // 2 * 2
                _require(len(active) < 2 and all(item["part_id"] in finished for item in frame["phases"][:wave_start]))
            else:
                _require(not active and all(item["part_id"] in finished for item in frame["phases"][:-1]))
            started.add(identity)
        elif phase["kind"] == "correction":
            _require(not active and all(item["part_id"] in finished for item in phases[:phase["phase_index"]]))
        else:
            _require(identity in active)
        active[identity] = value["dispatch_index"]


def _validate_bounded_state(component: dict, state: dict, frame: dict, phase_keys: set[str], committed: bool) -> None:
    phases = frame["phases"]
    count = len(phases)
    dispatches, accepted, repairs, failures = (state.get(key) for key in ("dispatches", "accepted", "repairs", "failures"))
    _require("correction" not in state and "assembly_failure" not in state
             and isinstance(dispatches, list) and len(dispatches) <= 2 * count
             and isinstance(accepted, list) and len(accepted) <= 2 * count
             and isinstance(repairs, list) and len(repairs) <= count and isinstance(failures, list)
             and len(repairs) <= len(failures) <= len(repairs) + 1
             and all(isinstance(item, dict) for item in dispatches))
    initial_ids = {phase["part_id"] for phase in phases}
    used = {item.get("part_id") for item in dispatches
            if item.get("kind") == "extra" and item.get("part_id") in initial_ids}
    for index, failure in enumerate(failures):
        _require(isinstance(failure, dict) and set(failure) == {"error", "path", "raw_assembly_sha256"}
                 and isinstance(failure["error"], str) and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", failure["error"])
                 and isinstance(failure["path"], list) and len(failure["path"]) <= 32
                 and all(isinstance(part, str) and len(part) <= 256
                         or type(part) is int and 0 <= part <= 9007199254740991 for part in failure["path"])
                 and len(accepted) >= count + index
                 and _sha(_assemble(frame, accepted, repair_count=index)) == failure["raw_assembly_sha256"])
        claimed = bool(failure["path"]) and failure["path"][0] == "claims"
        owner = next((phase for phase in phases if len(failure["path"]) > 1
                      and failure["path"][1] in phase["claim_keys"]), None) if claimed else phases[-1]
        _require(owner is not None)
        owner_id = owner["part_id"]
        if index == len(repairs):
            _require(owner_id in used)
            continue
        repair = repairs[index]
        _require(isinstance(repair, dict) and set(repair) == {"failure", "phase"} and repair["failure"] == failure)
        phase = repair["phase"]
        owner_ids = [owner_id] if owner_id == "global" or "global" in used else [owner_id, "global"]
        _require(isinstance(phase, dict) and set(phase) == phase_keys | {"owner_ids"}
                 and owner_id not in used and phase["owner_ids"] == owner_ids
                 and phase["kind"] == "correction" and type(phase["phase_index"]) is int
                 and phase["phase_index"] == count + index and phase["part_id"] == f"correction-{owner_id}"
                 and phase["claim_keys"] == owner["claim_keys"]
                 and phase["root_keys"] == [key for key in frame["root_keys"]
                                            if (bool(owner["claim_keys"]) if key == "claims" else "global" in owner_ids)]
                 and phase["required_root_keys"] == [key for key in frame["required_root_keys"] if key in phase["root_keys"]]
                 and isinstance(phase["schema_sha256"], str) and HASH.fullmatch(phase["schema_sha256"])
                 and phase["ownership_sha256"] == _sha(_ownership(phase)))
        used.update(owner_ids)
    all_phases = phases + [item["phase"] for item in repairs]
    initial = repaired = 0
    spent: set[str] = set()
    concurrent = state["version"] == 3
    started: set[str] = set()
    for index, dispatch in enumerate(dispatches):
        phase = next((item for item in all_phases if item["part_id"] == dispatch.get("part_id")), None)
        _require(phase is not None and type(dispatch.get("dispatch_index")) is int and dispatch["dispatch_index"] == index + 1
                 and dispatch.get("frame_sha256") == state["frame_sha256"]
                 and dispatch.get("request_binding_sha256") == frame["request_binding_sha256"]
                 and dispatch.get("schema_sha256") == phase["schema_sha256"]
                 and dispatch.get("ownership_sha256") == phase["ownership_sha256"]
                 and dispatch.get("reserved_by") in {"before_request", "correction"})
        if dispatch.get("kind") == "initial":
            _require(initial < count and dispatch["reserved_by"] == "before_request"
                     and (phase in phases and phase["part_id"] not in started if concurrent else phase == phases[initial]))
            initial += 1
            started.add(phase["part_id"])
        else:
            owners = phase["owner_ids"] if phase["kind"] == "correction" else [phase["part_id"]]
            _require(dispatch.get("kind") == "extra" and not spent.intersection(owners))
            if phase["kind"] == "correction":
                _require(initial == count and repaired < len(repairs) and phase == repairs[repaired]["phase"]
                         and dispatch["reserved_by"] == "before_request")
                repaired += 1
            else:
                _require(phase["part_id"] in started if concurrent else initial > 0 and phase == phases[initial - 1])
            spent.update(owners)
    _require(min(len(accepted), count) <= initial <= min(len(accepted), count) + (2 if concurrent else 1)
             and max(0, len(accepted) - count) <= repaired <= max(0, len(accepted) - count) + 1)
    previous = 0
    for index, receipt in enumerate(accepted):
        receipt = _seal(receipt, "receipt_sha256")
        _require(index < len(all_phases))
        phase = next((item for item in all_phases if item["part_id"] == receipt.get("phase", {}).get("part_id")), None) if concurrent else all_phases[index]
        number = receipt.get("dispatch_index")
        _require(phase is not None and type(number) is int and (0 if concurrent else previous) < number <= len(dispatches))
        dispatch = dispatches[number - 1]
        _require(receipt.get("phase") == phase and receipt.get("frame_sha256") == state["frame_sha256"]
                 and receipt.get("request_binding_sha256") == frame["request_binding_sha256"]
                 and dispatch["part_id"] == phase["part_id"]
                 and dispatch == [item for item in dispatches if item["part_id"] == phase["part_id"]][-1]
                 and isinstance(receipt.get("usage"), dict) and type(receipt.get("duration_ms")) in (int, float)
                 and math.isfinite(receipt["duration_ms"]) and receipt["duration_ms"] >= 0
                 and _sha(receipt.get("raw_value")) == receipt.get("native_submission_sha256")
                 and _sha(receipt.get("value")) == receipt.get("admitted_sha256"))
        if not concurrent and index + 1 < len(all_phases):
            next_dispatch = next((item for item in dispatches if item["part_id"] == all_phases[index + 1]["part_id"]), None)
            _require(next_dispatch is None or next_dispatch["dispatch_index"] > number)
        previous = number
        _owned(receipt["raw_value"], phase)
        _owned(receipt["value"], phase)
        _events(receipt.get("events"), frame["generation"])
    if concurrent:
        _concurrent_order(state)
    _require(state.get("status") in {"pending", "assembly_failed", "committed"}
             and component.get("events") == (accepted[-1]["events"] if accepted else [])
             and type(component.get("duration_ms")) in (int, float)
             and component["duration_ms"] == sum(item["duration_ms"] for item in accepted))
    if state["status"] == "pending":
        _require(not failures and not repairs)
    elif state["status"] == "assembly_failed":
        _require(bool(failures))
    if state["status"] == "committed":
        _require(len(accepted) == count + len(repairs) and len(failures) == len(repairs) and initial == count
                 and state.get("terminal_part_id") == accepted[-1]["phase"]["part_id"]
                 and _sha(_assemble(frame, accepted)) == state.get("raw_assembly_sha256")
                 and isinstance(state.get("canonical_sha256"), str) and HASH.fullmatch(state["canonical_sha256"]))
    else:
        _require(all(state.get(key) is None for key in ("raw_assembly_sha256", "canonical_sha256", "terminal_part_id")))
    if committed:
        _require(state["status"] == "committed" and "admitted_submission_sha256" not in component
                 and isinstance(component.get("value"), dict) and _sha(component["value"]) == state["canonical_sha256"]
                 and isinstance(component["value"].get("claims"), dict)
                 and set(component["value"]["claims"]) == set(frame["claim_keys"]))
