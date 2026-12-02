"""Optional, source-bound theoretical assessments; never graph/answer authority."""
from collections import OrderedDict
import hashlib
import json
import re
from pathlib import Path
import threading
import time
import uuid

from paper_agent.history import HistoryStoreError
from paper_agent.history_sqlite_lenses import SQLiteHistoryLenses

POLICY = "source-reviewed-foundations-v2"
BATCH = 3
COHORT_LIMIT = 12
CATALOG_LIMIT = 600
CATALOG_CHARS = 140000
DISCOVERY_POLICY = "foundations-navigation-v1"
TRANSPORT_RETRY_DELAYS = (15, 30)
_BOOT = uuid.uuid4().hex
_LEGACY_INPUT_REVISION = "0a2e6231b4a646c04bec073724588535be3dc850884080006a0dd7879ff1879d"


def _input_revision():
    host = Path(__file__).resolve()
    worker = host.parents[1] / "scripts/pi_history_foundations.py"
    runtime = hashlib.sha256(host.read_bytes() + worker.read_bytes()).hexdigest()
    # This release changes recovery, not the inputs or meaning of a reviewed
    # assessment. Only the exact qualified pair may reuse those fingerprints.
    try:
        binding = json.loads(host.with_name("foundation_input_revision.json").read_bytes())
    except (OSError, ValueError):
        return runtime
    if binding == {"qualified_runtime_sha256": runtime, "source_review_revision": _LEGACY_INPUT_REVISION}:
        return _LEGACY_INPUT_REVISION
    return runtime


_REVISION = _input_revision()
_LOCK = threading.RLock()
_CACHE = OrderedDict()
KINDS = {"concept", "claim", "equation", "method", "result", "finding"}
ROLES = {"formal_prerequisite", "explanatory_principle", "not_foundational"}
AUTHOR_INVALID_RULES = frozenset({"json", "fields", "text", "item_count", "candidate", "role",
                                 "scope", "dependency", "reference", "quote", "endpoint", "private_text",
                                 "unknown_span", "duplicate_span"})


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":")).encode()).hexdigest()


def graph_snapshot(canonical_path, lens_path, expected=""):
    reader = SQLiteHistoryLenses(canonical_path, lens_path)
    canonical, lens, meta = reader._open()
    try:
        if expected and expected != meta["canonical_digest"]:
            raise HistoryStoreError("history_lens_stale")
        key = (str(Path(canonical_path).resolve()), digest(meta))
        with _LOCK:
            result = _CACHE.get(key)
            if result is None:
                nodes = {n["id"]: n for row in lens.execute("SELECT payload_json FROM lens_nodes")
                         for n in [json.loads(row[0])]}
                sources = {s["source_id"]: s for row in lens.execute("SELECT payload_json FROM lens_sources")
                           for s in [json.loads(row[0])] if not s.get("archived")}
                edges = [json.loads(row[0]) for row in lens.execute("SELECT payload_json FROM lens_edges")]

                def refs(item):
                    return [r for r in item.get("source_refs", []) if r.get("status", "supported") == "supported"
                            and r.get("evidence_ids") and r.get("source_id") in sources
                            and r.get("generation") == sources[r["source_id"]].get("artifact_generation")]

                valid = {i: {**n, "source_refs": refs(n)} for i, n in nodes.items()}
                node_hashes = {i: digest(n) for i, n in valid.items()}
                adjacency = {i: [] for i in valid}
                edge_hashes = {}
                for edge in edges:
                    a, b = edge.get("source"), edge.get("target")
                    if (edge.get("status") == "supported" and a != b and a in valid and b in valid
                            and valid[a]["source_refs"] and valid[b]["source_refs"] and refs(edge)):
                        clean = {**edge, "source_refs": refs(edge)}
                        edge_hashes[edge["id"]] = digest(clean)
                        adjacency[a].append(clean)
                        adjacency[b].append(clean)
                candidates = {}
                for node_id, node in valid.items():
                    if node.get("kind") not in KINDS or not adjacency[node_id]:
                        continue
                    links = sorted(adjacency[node_id], key=lambda e: e["id"])
                    peer_ids = sorted({e["target"] if e["source"] == node_id else e["source"] for e in links})
                    peers = [valid[i] for i in peer_ids]
                    # Hash every direct dependency, including context omitted from bounded packets.
                    payload = {"node": node, "peers": peers, "edges": links, "policy": POLICY, "implementation": _REVISION}
                    fingerprint = digest([POLICY, _REVISION, node_hashes[node_id],
                        [(i, node_hashes[i]) for i in peer_ids], [(e["id"], edge_hashes[e["id"]]) for e in links]])
                    candidates[node_id] = {**payload, "input": fingerprint}
                result = {"meta": meta, "nodes": valid, "edges": edges, "sources": sources,
                          "candidates": candidates, "cohort": digest({i: v["input"] for i, v in candidates.items()})}
                _CACHE[key] = result
                while len(_CACHE) > 2:
                    _CACHE.popitem(last=False)
            reader._fresh(canonical, meta)
            return result
    finally:
        canonical.close()
        lens.close()


def load(path, scope):
    try:
        value = json.loads(Path(path).read_text())
    except (FileNotFoundError, ValueError, OSError):
        value = {}
    valid = (isinstance(value, dict) and value.get("policy") == POLICY and value.get("scope") == scope
             and isinstance(value.get("entries"), dict)
             and all(isinstance(e, dict) and isinstance(e.get("input"), str) for e in value["entries"].values())
             and isinstance(value.get("scheduled"), list)
             and all(isinstance(i, str) for i in value["scheduled"])
             and type(value.get("version")) is int and type(value.get("calls")) is int)
    job = value.get("job") if isinstance(value, dict) else None
    if job is not None:
        valid = valid and (isinstance(job, dict) and isinstance(job.get("inputs"), dict)
            and isinstance(job.get("spent"), dict) and isinstance(job.get("config"), dict)
            and isinstance(job.get("expires"), (int, float))
            and all(isinstance(job.get(k), str) for k in ("status", "boot", "lease_id", "scope_id", "input_hash")))
    discovery = value.get("discovery") if isinstance(value, dict) else None
    if discovery is not None:
        selected = discovery.get("selected") if isinstance(discovery, dict) else None
        valid = valid and (isinstance(discovery, dict) and isinstance(discovery.get("cohort"), str)
            and discovery.get("status") in {"pending", "complete", "failed", "obsolete"}
            and type(discovery.get("spent")) is int and 0 <= discovery["spent"] <= 2
            and isinstance(selected, list) and len(selected) <= COHORT_LIMIT
            and all(isinstance(i, str) for i in selected) and len(set(selected)) == len(selected))
    if not valid:
        value = {"policy": POLICY, "scope": scope, "entries": {}, "version": 0, "job": None,
                 "cohort": "", "scheduled": [], "calls": 0}
    return value


def active(path, scope):
    job = load(path, scope).get("job")
    return bool(job and job.get("boot") == _BOOT and job.get("expires", 0) > time.time()
                and job.get("status") == "active")


def retry_due(job, now=None):
    return not job or job.get("next_transport_at", 0) <= (time.time() if now is None else now)


def _current(entry, candidate):
    return bool(entry and entry.get("input") == candidate["input"])


def view(state, graph):
    candidates = graph["candidates"]
    valid = {i: e for i, e in state["entries"].items() if i in candidates and _current(e, candidates[i])}
    job = state.get("job")
    waiting = state.get("pending_legacy_author")
    queued_ids = set()
    for retry in (job, waiting):
        if (isinstance(retry, dict) and (retry.get("legacy_author_retry") or retry.get("owner_recovery"))
                and retry.get("status") in {"deferred", "active"}):
            for node_id, fingerprint in retry["inputs"].items():
                prior = valid.get(node_id, {})
                if prior.get("input") == fingerprint and prior.get("status") == "failed":
                    del valid[node_id]
                    if retry is waiting:
                        queued_ids.add(node_id)
    positive = []
    for node_id, entry in valid.items():
        item = entry.get("item")
        if entry.get("status") != "approved" or not item or item["role"] == "not_foundational":
            continue
        positive.append({"id": node_id, "label": candidates[node_id]["node"]["label"],
                         "kind": candidates[node_id]["node"]["kind"], **item})
    positive.sort(key=lambda n: (n["role"] != "formal_prerequisite", n["scope"] != "shared",
                                 n["label"].casefold(), n["id"]))
    for rank, row in enumerate(positive[:5], 1):
        row["rank"] = rank
    reviewed = sum(e.get("status") in {"approved", "rejected"} for e in valid.values())
    failed = sum(e.get("status") in {"unavailable", "failed"} for e in valid.values())
    discovery = state.get("discovery", {})
    discovery_current = discovery.get("cohort") == graph["cohort"]
    scheduled = set(state["scheduled"]) if state.get("cohort") == graph["cohort"] else set()
    if discovery_current and discovery.get("status") == "complete":
        queued_ids.update(i for i in discovery["selected"] if i in candidates and i not in valid and i not in scheduled)
        discovery_pending = 0
    else:
        discovery_pending = min(COHORT_LIMIT, len(candidates)) if not discovery_current or discovery.get("status") == "pending" else 0
    if job and job.get("kind") != "discovery" and job.get("status") in {"active", "deferred"}:
        queued_ids.update(i for i, token in job["inputs"].items()
                          if i in candidates and candidates[i]["input"] == token and i not in valid)
    # A scout's undiscovered candidates may include those already queued.
    pending = max(discovery_pending, len(queued_ids))
    phase = (job.get("dispatched") or "queued") if job and job.get("status") == "active" else "queued" if pending else "idle"
    return {"foundations": positive[:5], "foundation_count": len(positive), "foundation_policy": POLICY,
            "assessment_version": digest([state["version"], graph["cohort"]]),
            "assessment": {"candidates": len(candidates), "reviewed": reviewed, "unavailable": failed,
                           "pending": pending, "unassessed": max(0, len(candidates) - reviewed - failed),
                           "batch_limit": COHORT_LIMIT, "model_calls": state["calls"], "phase": phase,
                           "discovery_status": discovery.get("status", "pending") if discovery_current else "pending",
                           "catalog_nodes": discovery.get("catalog_nodes", 0) if discovery_current else 0,
                           "selected": len(discovery.get("selected", [])) if discovery_current else 0}}


def discovery_catalog(state, graph):
    """Compact untrusted navigation only; no document text or popularity scores."""
    changed = set(state.get("changed", []))

    def positive(node_id):
        entry = state["entries"].get(node_id, {})
        return entry.get("status") == "approved" and (entry.get("item") or {}).get("role") in ROLES - {"not_foundational"}

    required = [i for i in graph["candidates"] if positive(i)
                and not _current(state["entries"][i], graph["candidates"][i])]
    required.sort(key=lambda i: (digest(i), i))
    required = required[:COHORT_LIMIT]

    def priority(node_id):
        node = graph["candidates"][node_id]["node"]
        return (node_id not in required, not positive(node_id), node_id not in changed,
                node["kind"] not in {"concept", "equation"},
                digest(node_id), node_id)

    catalog = {"nodes": [], "total": len(graph["candidates"]), "truncated": True, "required_ids": required}
    size = len(json.dumps(catalog, ensure_ascii=False, separators=(",", ":"))) + 1
    for node_id in sorted(graph["candidates"], key=priority):
        candidate = graph["candidates"][node_id]
        node = candidate["node"]
        links = []
        for edge in candidate["edges"]:
            direction = "out" if edge["source"] == node_id else "in"
            peer = edge["target"] if direction == "out" else edge["source"]
            links.append({"direction": direction, "relation": edge["relation"], "node_id": peer})
        links.sort(key=lambda link: (link["direction"], link["relation"], link["node_id"]))
        # Preserve both directions when present without ranking by connectivity.
        bounded = [link for direction in ("out", "in")
                   for link in [next((v for v in links if v["direction"] == direction), None)] if link]
        bounded = (bounded + [link for link in links if link not in bounded])[:4]
        row = {"id": node_id, "label": node["label"][:200], "kind": node["kind"],
               "summary": node.get("summary", "")[:200], "relations": bounded}
        length = len(json.dumps(row, ensure_ascii=False, separators=(",", ":"))) + bool(catalog["nodes"])
        if len(catalog["nodes"]) >= CATALOG_LIMIT or size + length > CATALOG_CHARS:
            break
        catalog["nodes"].append(row)
        size += length
    catalog["truncated"] = len(catalog["nodes"]) < catalog["total"]
    return catalog


def _text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("foundation_text_invalid")
    from scripts.credential_boundary import contains_auth_credential
    if contains_auth_credential(value) or any(p in value for p in ("/Users/", "C:\\Users\\", "data:image")):
        raise ValueError("foundation_private_data")
    return value.strip()


# Detect sentence ends without splitting decimal points or touching source bytes.
# When a PDF has no sentence breaks, bound excerpts at whitespace or, as a last
# resort, at a Unicode code-point boundary.
_SENTENCE_END = re.compile(r"""(?:[.!?;]+[’”"'»)\]]*(?=\s|$)|[。！？；]+[」』”’）]*|\n+)""")


def _record_spans(candidate_id, packet_number, record):
    text = record["text"]
    # The visible number is easy to select, while a change of candidate,
    # document, generation, record, or text invalidates its original IDs.
    binding = digest([candidate_id, record["source_id"], record["generation"],
                      record["evidence_id"], text])[:16]
    spans = []
    start = 0
    # Tiny numbered bullets or punctuation runs must not explode the prompt.
    minimum = max(1, (len(text) + 47) // 48)
    while start < len(text):
        if text[start].isspace():
            start += 1
            continue
        limit = min(start + 450, len(text))
        end = next((match.end() for match in _SENTENCE_END.finditer(text, start, limit)
                    if match.end() - start >= minimum), None)
        if end is None:
            end = limit
            if limit < len(text):
                for at in range(limit - 1, start + 224, -1):
                    if text[at].isspace():
                        end = at
                        break
        quote = text[start:end].rstrip()
        label = f'{packet_number}.{record["index"] + 1}.{len(spans) + 1}'
        spans.append({"label": label, "id": f"{label}@{binding}", "text": quote})
        start = end
    return spans


def author_packets(packets):
    """Present the original wording once in numbered, contiguous excerpts."""
    visible = []
    for number, packet in enumerate(packets, 1):
        evidence = []
        for record in packet["evidence"]:
            spans = [{"id": span["label"], "text": span["text"]}
                     for span in _record_spans(packet["id"], number, record)]
            evidence.append({**{k: v for k, v in record.items() if k != "text"}, "spans": spans})
        visible.append({**packet, "evidence": evidence})
    return visible


def bind_source_assessment(job):
    job["quote_selection_version"] = 1
    job["input_hash"] = digest([POLICY, "source-spans-v1", job["scope_id"], job["config"],
                                job["packets"], job["inputs"]])


def validate_proposal(items, packets):
    return _checked_proposal(items, packets, "quote")[1]


def normalize_proposal(items, packets, *, select_spans):
    return _checked_proposal(items, packets, "bound_id" if select_spans else "quote")


def bind_author_selections(items, packets):
    """Turn short model-facing labels into exact packet-bound transport IDs."""
    return _checked_proposal(items, packets, "label")[0]


def _checked_proposal(items, packets, wire):
    by_id = {p["id"]: (number, p) for number, p in enumerate(packets, 1)}
    if not isinstance(items, list) or len(items) != len(by_id):
        raise ValueError("foundation_proposal_incomplete")
    canonical, output, seen = [], [], set()
    for item in items:
        if not isinstance(item, dict) or set(item) != {"candidate_id", "role", "scope", "principle", "reason", "dependencies"}:
            raise ValueError("foundation_proposal_invalid")
        candidate = item["candidate_id"]
        if not isinstance(candidate, str) or candidate not in by_id or candidate in seen:
            raise ValueError("foundation_identity_invalid")
        if not isinstance(item["role"], str) or item["role"] not in ROLES:
            raise ValueError("foundation_role_invalid")
        if not isinstance(item["scope"], str) or item["scope"] not in {"shared", "local"}:
            raise ValueError("foundation_scope_invalid")
        seen.add(candidate)
        number, packet = by_id[candidate]
        reason = _text(item["reason"], 600)
        if item["role"] == "not_foundational":
            if item["dependencies"] != [] or item["principle"] != "":
                raise ValueError("foundation_negative_support")
            canonical.append(item)
            output.append({**item, "reason": reason})
            continue
        principle = _text(item["principle"], 300)
        deps = item["dependencies"]
        if not isinstance(deps, list) or not 1 <= len(deps) <= 3:
            raise ValueError("foundation_dependencies_invalid")
        peers = {p["id"]: p for p in packet["dependencies"]}
        evidence = {p["index"]: p for p in packet["evidence"]}
        span_key = "label" if wire == "label" else "id"
        span_index = {span[span_key]: (record, span) for record in packet["evidence"]
                      for span in _record_spans(candidate, number, record)} if wire != "quote" else {}
        clean, author_deps, used = [], [], set()
        for dep in deps:
            if not isinstance(dep, dict) or set(dep) != {"node_id", "explanation", "references"}:
                raise ValueError("foundation_dependency_invalid")
            node_id = dep["node_id"]
            if not isinstance(node_id, str) or node_id not in peers or node_id in used:
                raise ValueError("foundation_dependency_unobserved")
            used.add(node_id)
            explanation = _text(dep["explanation"], 500)
            references = dep["references"]
            if not isinstance(references, list) or not 1 <= len(references) <= 4:
                raise ValueError("foundation_references_invalid")
            mapped, canonical_refs, covered, distinct = [], [], set(), set()
            for ref in references:
                if wire != "quote":
                    if not isinstance(ref, str):
                        raise ValueError("foundation_reference_invalid")
                    if ref not in span_index:
                        raise ValueError("foundation_unknown_span")
                    record, span = span_index[ref]
                    quote = span["text"]
                    if (record["index"], quote) in distinct:
                        raise ValueError("foundation_duplicate_span")
                else:
                    if not isinstance(ref, dict) or set(ref) != {"index", "quote"} or type(ref["index"]) is not int:
                        raise ValueError("foundation_reference_invalid")
                    record = evidence.get(ref["index"])
                    if not record:
                        raise ValueError("foundation_reference_invalid")
                    quote = ref["quote"]
                _text(quote, 450)
                if quote not in record["text"] or (record["index"], quote) in distinct:
                    raise ValueError("foundation_quote_unobserved")
                canonical_refs.append(span["id"] if wire == "label" else {"index": record["index"], "quote": quote})
                distinct.add((record["index"], quote))
                covered.update(record["node_ids"])
                mapped.append({k: record[k] for k in ("source_id", "generation", "evidence_id")} | {"quote": quote})
            if not {candidate, node_id} <= covered:
                raise ValueError("foundation_endpoint_missing")
            author_deps.append({**dep, "references": canonical_refs})
            clean.append({"node_id": node_id, "label": peers[node_id]["label"],
                          "explanation": explanation, "references": mapped})
        if item["scope"] == "shared" and len(clean) < 2:
            raise ValueError("foundation_shared_scope_invalid")
        canonical.append({**item, "dependencies": author_deps})
        output.append({**item, "principle": principle, "reason": reason, "dependencies": clean})
    return canonical, output


def make_packet(candidate, fetch):
    node = candidate["node"]
    relation_order = {"derives": 0, "defines": 0, "supports": 1, "implements": 2, "extends": 2}
    # Deterministic breadth, not a popularity ranking or a semantic verdict.
    def navigation_priority(peer):
        links = [e for e in candidate["edges"] if peer["id"] in (e["source"], e["target"])]
        return (min(relation_order.get(e["relation"], 3) for e in links), digest(peer["id"]))
    peers = sorted(candidate["peers"], key=navigation_priority)[:6]
    evidence, selected, chars = [], {}, 0
    all_nodes = [node, *peers]
    refs_by_node = {n["id"]: [(r["source_id"], r["generation"], eid)
                    for r in n["source_refs"] for eid in r["evidence_ids"]] for n in all_nodes}
    membership = {key: {i for i, keys in refs_by_node.items() if key in keys}
                  for keys in refs_by_node.values() for key in keys}
    for peer in peers:
        links = sorted((e for e in candidate["edges"] if peer["id"] in (e["source"], e["target"])),
                       key=lambda e: (relation_order.get(e["relation"], 3), e["id"]))
        relation_refs = []
        for edge in links:
            for ref in edge["source_refs"]:
                for eid in ref["evidence_ids"]:
                    key = (ref["source_id"], ref["generation"], eid)
                    relation_refs.append(key)
                    membership.setdefault(key, set()).update((node["id"], peer["id"]))
        # Keep a node's own premise plus exact relation witnesses, rather than only introductions.
        own = refs_by_node[peer["id"]]
        refs_by_node[peer["id"]] = list(dict.fromkeys([*relation_refs, *own]))
    # Fair interleaving ensures root evidence cannot consume the entire packet.
    for offset in range(3):
        for n in all_nodes:
            refs = refs_by_node[n["id"]]
            if offset >= len(refs):
                continue
            key = refs[offset]
            if key in selected:
                continue
            text = fetch(*key)
            if not isinstance(text, str) or not text.strip() or chars >= 16000:
                continue
            bounded = text[:min(3500, 16000 - chars)]
            members = sorted(membership[key])
            record = {"index": len(evidence), "source_id": key[0], "generation": key[1],
                      "evidence_id": key[2], "text": bounded, "node_ids": members}
            evidence.append(record)
            selected[key] = record
            chars += len(bounded)
    return {"id": node["id"], "label": node["label"], "kind": node["kind"],
            "summary": node.get("summary", "")[:600],
            "dependencies": [{"id": p["id"], "label": p["label"],
                              "relation": ", ".join(sorted({e["relation"] for e in candidate["edges"]
                                                 if p["id"] in (e["source"], e["target"])}))} for p in peers],
            "evidence": evidence, "truncated": len(candidate["peers"]) > len(peers)
                or any(len(r) > 3 for r in refs_by_node.values()) or chars >= 16000}


def _legacy_spend_keys(job):
    # A differently grouped batch or profile must not renew a candidate's budget.
    return [digest([node_id, fingerprint]) for node_id, fingerprint in job["inputs"].items()]


def _recoverable_legacy(job, state, candidates):
    """Recognize an unspent, unreviewed failure from the old private journal."""
    if (not isinstance(job, dict) or job.get("status") != "failed" or job.get("kind") == "discovery"
            or any(k in job for k in ("author_recovery_version", "legacy_author_retry",
                                      "author_recovery_rule", "proposal", "proposal_hash", "mapped", "completion_hash"))
            or job.get("dispatched") != "author" or job.get("spent") != {"author": 1}
            or type(job["spent"]["author"]) is not int or job.get("scope_id") != state["scope"]
            or not isinstance(state.get("legacy_author_spent", {}), dict)):
        return False
    inputs, packets, config = job.get("inputs"), job.get("packets"), job.get("config")
    if (not isinstance(inputs, dict) or not isinstance(packets, list)
            or not 1 <= len(packets) == len(inputs) <= BATCH
            or not isinstance(config, dict) or set(config) != {"model", "author", "review"}
            or any(not isinstance(v, str) or not v.strip() or len(v) > 100 for v in config.values())
            or any(not isinstance(p, dict) or not isinstance(p.get("id"), str) for p in packets)
            or {p["id"] for p in packets} != set(inputs)):
        return False
    return (all(i in candidates and candidates[i]["input"] == fingerprint
                and state["entries"].get(i) == {"input": fingerprint, "status": "failed"}
                for i, fingerprint in inputs.items())
            and digest([POLICY, state["scope"], config, packets, inputs]) == job.get("input_hash")
            and not any(k in state.get("legacy_author_spent", {}) for k in _legacy_spend_keys(job)))


def _old_quote_failure(job, scope):
    """Only the old verbatim-copy contract can qualify for a new source-span assessment."""
    if (not isinstance(job, dict) or job.get("status") != "failed"
            or job.get("scope_id") != scope or job.get("dispatched") != "author"
            or type(job.get("author_recovery_version")) is not int or job["author_recovery_version"] != 1
            or job.get("author_recovery_rule") != "quote" or "quote_selection_version" in job
            or job.get("spent") != {"author": 2} or type(job["spent"]["author"]) is not int
            or any(k in job for k in ("proposal", "mapped", "proposal_hash", "completion_hash", "kind", "owner_recovery"))):
        return False
    inputs, packets, config = job.get("inputs"), job.get("packets"), job.get("config")
    return (isinstance(inputs, dict) and isinstance(packets, list)
            and 1 <= len(inputs) == len(packets) <= BATCH
            and all(isinstance(p, dict) and isinstance(p.get("id"), str) for p in packets)
            and {p["id"] for p in packets} == set(inputs)
            and isinstance(config, dict) and set(config) == {"model", "author", "review"}
            and job.get("input_hash") == digest([POLICY, scope, config, packets, inputs]))


def _source_reassessment_packet(state, candidates, prior, target, config, fetch):
    if (not _old_quote_failure(prior, state["scope"]) or prior["config"] != config
            or target not in prior["inputs"] or target not in candidates):
        return None
    fingerprint = prior["inputs"][target]
    entry = {"input": fingerprint, "status": "failed", "author_recovery_version": 1, "author_invalid_rule": "quote"}
    if (state["entries"].get(target) != entry or candidates[target]["input"] != fingerprint
            or digest([target, fingerprint]) in state.get("source_reassessments", {})):
        return None
    packet = next(p for p in prior["packets"] if p["id"] == target)
    if make_packet(candidates[target], fetch) == packet:
        return packet
    return None


def _source_reassessment(prior, packet):
    target = packet["id"]
    job = {"scope_id": prior["scope_id"], "config": prior["config"], "packets": [packet],
           "inputs": {target: prior["inputs"][target]}, "spent": {}, "dispatched": None,
           "author_recovery_version": 1, "owner_recovery": True, "prior_input_hash": prior["input_hash"]}
    bind_source_assessment(job)
    return job


def live_job(job, now=None):
    now = time.time() if now is None else now
    return bool(job and job.get("status") == "active" and job.get("boot") == _BOOT
                and job.get("expires", 0) > now)


def ready_recovery(state, now=None):
    """Return a scheduling identity only. Claim still validates inputs, profile and spend."""
    job = state.get("job")
    if job and job.get("status") in {"active", "deferred"} and not retry_due(job, now):
        # The current assessment must resume before the reserved owner behind it.
        return None
    for candidate in (job, state.get("pending_legacy_author")):
        if (isinstance(candidate, dict) and isinstance(candidate.get("input_hash"), str)
                and candidate.get("status") in {"active", "deferred"}
                and (candidate.get("owner_recovery") or candidate.get("legacy_author_retry")
                     or candidate.get("author_recovery_rule")) and retry_due(candidate, now)):
            return candidate["input_hash"]
    return None


def operation(state, graph, data, *, eligible, fetch, now=None, recovery_config=None, legacy_snapshot=None, recovery_only=False):
    """Called under the app queue lock; caller durably writes before returning."""
    now = time.time() if now is None else now
    action = data.get("action")
    common = {"action", "lease_id", "scope_id", "input_hash"}
    fields = {"claim": {"action", "config"}, "check": common, "dispatch": common | {"phase"},
              "propose": common | {"items"}, "complete": common | {"proposal_hash", "reviews"},
              "select": common | {"candidate_ids"},
              "fail": common, "defer": common, "transport_error": common | {"phase"},
              "author_invalid": common | {"rule"},
              "retry_failed_author": {"action", "scope_id", "input_hash", "candidate_id"}}
    if action not in fields or set(data) != fields[action]:
        raise ValueError("foundation_operation_invalid")
    candidates = graph["candidates"]
    job = state.get("job")

    def finish_failed(status, rule=None):
        if job.get("kind") == "discovery":
            state["discovery"]["status"] = "failed"
        else:
            job["author_recovery_version"] = 1
            for i, fingerprint in job["inputs"].items():
                entry = {"input": fingerprint, "status": status, "author_recovery_version": 1}
                if rule is not None:
                    entry["author_invalid_rule"] = rule
                state["entries"][i] = entry
        job["status"] = "failed"
        state["version"] += 1

    def job_current():
        if job.get("kind") == "discovery" and job["cohort"] != graph["cohort"]:
            return False
        return all(i in candidates and candidates[i]["input"] == value for i, value in job["inputs"].items())

    def next_phase():
        return "scout" if job.get("kind") == "discovery" else "review" if job.get("proposal") else "author"

    def replace_job(replacement):
        # A discovery or another batch may take the single working slot before
        # the owner requests recovery. Retain at most the one old failed batch.
        previous = state.get("job")
        if previous is not replacement and _recoverable_legacy(previous, state, candidates):
            state["retained_legacy_author"] = previous
        if previous is not replacement and _old_quote_failure(previous, state["scope"]):
            state["retained_quote_failure"] = previous
        state["job"] = replacement

    if action == "retry_failed_author":
        target, bound_hash = data["candidate_id"], data["input_hash"]
        if (data["scope_id"] != state["scope"] or not isinstance(target, str)
                or state.get("pending_legacy_author") is not None):
            return {"ok": True, "accepted": False}
        for prior in (job, state.get("retained_quote_failure")):
            if not isinstance(prior, dict) or prior.get("input_hash") != bound_hash:
                continue
            if (prior is not job and job and job.get("kind") != "discovery"
                    and target in job.get("inputs", {}) and job.get("input_hash") != bound_hash):
                continue
            packet = _source_reassessment_packet(state, candidates, prior, target, recovery_config, fetch)
            if packet is None:
                continue
            # Queue an owner request, retaining the entire exhausted job for separate audit.
            # No provider work or new allowance is reserved until an eligible claim.
            state["retained_quote_failure"] = prior
            fresh = _source_reassessment(prior, packet)
            pending = {k: fresh[k] for k in ("owner_recovery", "scope_id", "input_hash", "prior_input_hash", "inputs")}
            state["pending_legacy_author"] = dict(pending, status="deferred")
            state["version"] += 1
            return {"ok": True, "accepted": True}
        sources = [job, state.get("retained_legacy_author")]
        imported = None
        if isinstance(legacy_snapshot, dict) and legacy_snapshot.get("scope") == state["scope"]:
            imported = legacy_snapshot.get("job")
            if isinstance(imported, dict) and isinstance(imported.get("inputs"), dict):
                old_entries = legacy_snapshot.get("entries", {})
                if isinstance(old_entries, dict) and all(
                    old_entries.get(i) == {"input": fingerprint, "status": "failed"}
                    for i, fingerprint in imported["inputs"].items()
                ):
                    sources.append(imported)
        for old in sources:
            if (not isinstance(old, dict) or old.get("input_hash") != bound_hash
                    or not _recoverable_legacy(old, state, candidates)
                    or target not in old["inputs"] or old["config"] != recovery_config):
                continue
            # A newer assessment of the same candidates owns their current state.
            if old is not job and job and job.get("kind") != "discovery" and any(
                job["inputs"].get(i) == fingerprint for i, fingerprint in old["inputs"].items()
            ):
                continue
            if old is imported and any(digest(make_packet(candidates[p["id"]], fetch)) != digest(p)
                                       for p in old["packets"]):
                continue
            scheduled = dict(old, status="deferred", legacy_author_retry=True)
            if old is job:
                state["job"] = scheduled
            else:
                state["pending_legacy_author"] = scheduled
            state["version"] += 1
            return {"ok": True, "accepted": True}
        return {"ok": True, "accepted": False}

    if action == "claim":
        if not eligible:
            return {"ok": True, "job": None}
        config = data["config"]
        if not isinstance(config, dict) or set(config) != {"model", "author", "review"}:
            raise ValueError("foundation_config_invalid")
        for val in config.values():
            _text(val, 100)
        if job and job["status"] in {"active", "deferred"}:
            if not job_current():
                job["status"] = "obsolete"
                state["version"] += 1
            elif job["config"] != config:
                if job.get("owner_recovery") and not job["spent"]:
                    # The configured model changed before this assessment made a call.
                    # Release the reservation; the owner may request the original profile again.
                    prior = state.get("retained_quote_failure")
                    if (_old_quote_failure(prior, state["scope"])
                            and prior["input_hash"] == job.get("prior_input_hash")):
                        state["job"] = prior
                        state["version"] += 1
                        return {"ok": True, "job": None}
                if job.get("legacy_author_retry") and job["spent"] == {"author": 1}:
                    # Settings changed after authorization, before any new call.
                    # Preserve the original failed record for an exact later request.
                    job.update(status="failed", dispatched="author")
                    del job["legacy_author_retry"]
                    state["version"] += 1
                    return {"ok": True, "job": None}
                finish_failed("failed")
            elif job["boot"] == _BOOT and job["status"] == "active" and job["expires"] > now:
                return {"ok": True, "job": None}
            elif not retry_due(job, now):
                return {"ok": True, "job": None}
            else:
                phase = next_phase()
                if job["spent"].get(phase, 0) >= 2:
                    finish_failed("failed")
                else:
                    job.pop("next_transport_at", None)
                    job.update(lease_id=uuid.uuid4().hex, boot=_BOOT, status="active", expires=now + 330,
                               dispatched=None)
                    return {"ok": True, "job": _job_payload(job)}
        # Finish any active/deferred owner above. An authorized restoration has
        # priority over starting a new discovery or unrelated batch.
        pending = state.pop("pending_legacy_author", None)
        if isinstance(pending, dict) and pending.get("owner_recovery") is True:
            state["version"] += 1
            prior = state.get("retained_quote_failure")
            inputs = pending.get("inputs")
            if (pending.get("scope_id") == state["scope"] and isinstance(inputs, dict) and len(inputs) == 1
                    and isinstance(prior, dict) and prior.get("input_hash") == pending.get("prior_input_hash")):
                target = next(iter(inputs))
                packet = _source_reassessment_packet(state, candidates, prior, target, config, fetch)
                if packet is not None and prior["inputs"][target] == inputs[target]:
                    fresh = _source_reassessment(prior, packet)
                    if fresh["input_hash"] != pending.get("input_hash"):
                        return {"ok": True, "job": None}
                    job = dict(fresh, lease_id=uuid.uuid4().hex, boot=_BOOT, status="active", expires=now + 330)
                    replace_job(job)
                    state["retained_quote_failure"] = prior
                    return {"ok": True, "job": _job_payload(job)}
        if isinstance(pending, dict) and pending.get("legacy_author_retry") is True and pending.get("status") == "deferred":
            old = dict(pending, status="failed")
            del old["legacy_author_retry"]
            state["version"] += 1
            if _recoverable_legacy(old, state, candidates):
                if pending["config"] != config:
                    if not _recoverable_legacy(state.get("retained_legacy_author"), state, candidates):
                        state["retained_legacy_author"] = old
                    return {"ok": True, "job": None}
                pending.update(lease_id=uuid.uuid4().hex, boot=_BOOT, status="active",
                               expires=now + 330, dispatched=None)
                replace_job(pending)
                return {"ok": True, "job": _job_payload(pending)}
        if recovery_only:
            # A stale or exhausted owner reservation cannot admit an unrelated
            # discovery on the turn reserved for that recovery.
            return {"ok": True, "job": None}
        if state.get("cohort") != graph["cohort"] or state.get("discovery", {}).get("cohort") != graph["cohort"]:
            known = state.get("known", {})
            changed = [i for i, candidate in candidates.items() if known.get(i) != candidate["input"]]
            state.update(cohort=graph["cohort"], scheduled=[], changed=changed,
                         known={i: candidate["input"] for i, candidate in candidates.items()})
            state["entries"] = {i: entry for i, entry in state["entries"].items() if i in candidates}
            state["discovery"] = {"cohort": graph["cohort"], "status": "pending", "selected": [], "spent": 0}
            state["version"] += 1
        discovery = state["discovery"]
        if discovery["status"] == "pending":
            catalog = discovery_catalog(state, graph)
            discovery["catalog_nodes"] = len(catalog["nodes"])
            if not catalog["nodes"]:
                discovery["status"] = "complete"
                state["version"] += 1
                return {"ok": True, "job": None}
            job = {"kind": "discovery", "cohort": graph["cohort"], "catalog": catalog,
                   "lease_id": uuid.uuid4().hex, "scope_id": state["scope"], "boot": _BOOT,
                   "status": "active", "expires": now + 330, "config": config,
                   "inputs": {row["id"]: candidates[row["id"]]["input"] for row in catalog["nodes"]},
                   "spent": {"scout": discovery["spent"]}, "dispatched": None}
            job["input_hash"] = digest([DISCOVERY_POLICY, state["scope"], config, graph["cohort"], catalog, job["inputs"]])
            replace_job(job)
            state["version"] += 1
            return {"ok": True, "job": _job_payload(job)}
        if discovery["status"] != "complete":
            return {"ok": True, "job": None}
        remaining = COHORT_LIMIT - len(state["scheduled"])
        if remaining <= 0:
            return {"ok": True, "job": None}
        pending = [i for i in discovery["selected"] if i in candidates and i not in state["scheduled"]
                   and not _current(state["entries"].get(i), candidates[i])]
        chosen = pending[:min(BATCH, remaining)]
        if not chosen:
            return {"ok": True, "job": None}
        packets = [make_packet(candidates[i], fetch) for i in chosen]
        state["scheduled"].extend(chosen)
        usable = []
        for packet in packets:
            if not packet["evidence"] or not any(packet["id"] in r["node_ids"] for r in packet["evidence"]):
                state["entries"][packet["id"]] = {"input": candidates[packet["id"]]["input"], "status": "unavailable"}
            else:
                usable.append(packet)
        state["version"] += 1
        if not usable:
            return {"ok": True, "job": None}
        job = {"lease_id": uuid.uuid4().hex, "scope_id": state["scope"], "boot": _BOOT,
               "status": "active", "expires": now + 330, "config": config, "packets": usable,
               "inputs": {p["id"]: candidates[p["id"]]["input"] for p in usable},
               "spent": {}, "dispatched": None, "author_recovery_version": 1}
        bind_source_assessment(job)
        replace_job(job)
        return {"ok": True, "job": _job_payload(job)}
    if (not job or any(data[k] != job[k] for k in ("lease_id", "scope_id", "input_hash"))
            or job["boot"] != _BOOT):
        return {"ok": True, "continue": False}
    # Identical completion deliveries are idempotent, but cannot re-author accepted bytes.
    terminal_action = "select" if job.get("kind") == "discovery" else "complete"
    if job["status"] == "complete" and action == terminal_action:
        return {"ok": True, "continue": False, "accepted": job.get("completion_hash") == digest(data)}
    if job["status"] != "active":
        return {"ok": True, "continue": False}
    if not job_current():
        job["status"] = "obsolete"
        state["version"] += 1
        return {"ok": True, "continue": False}
    if action == "transport_error":
        phase = data["phase"]
        if phase != next_phase():
            # An author's proposal may already be durable after a lost reply.
            # Hand it to a fresh reviewer without charging that review a failure.
            if phase == "author" and job.get("proposal") and job.get("dispatched") is None:
                job["status"] = "deferred"
                state["version"] += 1
            return {"ok": True, "continue": False}
        attempts = job.setdefault("transport_failures", {})
        attempts[phase] = attempts.get(phase, 0) + 1
        if job["spent"].get(phase, 0) >= 2 or attempts[phase] > len(TRANSPORT_RETRY_DELAYS):
            finish_failed("failed")
        else:
            job.update(status="deferred", next_transport_at=now + TRANSPORT_RETRY_DELAYS[attempts[phase] - 1])
            state["version"] += 1
        return {"ok": True, "continue": False}
    if action == "author_invalid" and job["expires"] > now:
        rule = data["rule"]
        if (not isinstance(rule, str) or rule not in AUTHOR_INVALID_RULES
                or job.get("kind") == "discovery" or job.get("dispatched") != "author"
                or job.get("proposal") or job["spent"] not in ({"author": 1}, {"author": 2})):
            raise ValueError("foundation_author_invalid_report")
        # Record the validation result even when foreground work pauses new
        # dispatch. Only a fresh eligible claim can start the next attempt.
        job.update(author_recovery_version=1, author_recovery_rule=rule)
        if job["spent"]["author"] == 2:
            finish_failed("failed", rule)
        else:
            job["status"] = "deferred"
            state["version"] += 1
        return {"ok": True, "continue": False, "accepted": True}
    if not eligible or job["expires"] <= now or action == "defer":
        job["status"] = "deferred"
        state["version"] += 1
        return {"ok": True, "continue": False}
    if action == "check":
        return {"ok": True, "continue": True}
    if action == "dispatch":
        phase = next_phase()
        if data["phase"] != phase or job["dispatched"] or job["spent"].get(phase, 0) >= 2:
            return {"ok": True, "continue": False}
        if phase == "author" and job.get("owner_recovery") and not job["spent"]:
            target, fingerprint = next(iter(job["inputs"].items()))
            key = digest([target, fingerprint])
            ledger = state.setdefault("source_reassessments", {})
            if key in ledger:
                return {"ok": True, "continue": False}
            ledger[key] = {"previous": job["prior_input_hash"], "assessment": job["input_hash"]}
        if phase == "author" and job.get("legacy_author_retry"):
            spent = state.setdefault("legacy_author_spent", {})
            keys = _legacy_spend_keys(job)
            if not isinstance(spent, dict) or job["spent"] != {"author": 1} or any(k in spent for k in keys):
                return {"ok": True, "continue": False}
            for key in keys:
                spent[key] = job["input_hash"]
            retained = state.get("retained_legacy_author")
            if retained and retained["input_hash"] == job["input_hash"]:
                del state["retained_legacy_author"]
        job["spent"][phase] = job["spent"].get(phase, 0) + 1
        if phase == "scout":
            state["discovery"]["spent"] = job["spent"][phase]
        state["calls"] += 1
        job["dispatched"] = phase
        job.setdefault("started", {})[phase] = now
        state["version"] += 1
    elif action == "select":
        if job.get("kind") != "discovery" or job["dispatched"] != "scout":
            raise ValueError("foundation_scout_not_dispatched")
        selected = data["candidate_ids"]
        if (not isinstance(selected, list) or len(selected) > COHORT_LIMIT
                or any(not isinstance(i, str) or i not in job["inputs"] for i in selected)
                or len(set(selected)) != len(selected)):
            raise ValueError("foundation_selection_invalid")
        selected = list(dict.fromkeys([*job["catalog"]["required_ids"], *selected]))[:COHORT_LIMIT]
        state["discovery"].update(status="complete", selected=selected,
            receipt=digest([job["input_hash"], selected]))
        job.update(status="complete", completion_hash=digest(data))
        job.pop("catalog", None)
        state["version"] += 1
        return {"ok": True, "continue": False, "accepted": True}
    elif action == "propose":
        if job.get("kind") == "discovery":
            raise ValueError("foundation_author_not_dispatched")
        version = job.get("quote_selection_version", 0)
        if type(version) is not int or version not in (0, 1):
            raise ValueError("foundation_author_version_invalid")
        proposal, mapped = normalize_proposal(data["items"], job["packets"], select_spans=version == 1)
        if job.get("proposal"):
            if proposal != job["proposal"]:
                raise ValueError("foundation_proposal_changed")
            return {"ok": True, "continue": True, "proposal": proposal, "proposal_hash": job["proposal_hash"]}
        elif job["dispatched"] != "author":
            raise ValueError("foundation_author_not_dispatched")
        job.update(proposal=proposal, mapped=mapped, proposal_hash=digest(proposal), dispatched=None)
        job.setdefault("seconds", {})["author"] = now - job.get("started", {}).get("author", now)
        state["version"] += 1
        return {"ok": True, "continue": True, "proposal": proposal, "proposal_hash": job["proposal_hash"]}
    elif action == "complete":
        if job.get("kind") == "discovery" or job["dispatched"] != "review" or data["proposal_hash"] != job.get("proposal_hash"):
            raise ValueError("foundation_review_binding_invalid")
        reviews = data["reviews"]
        proposals = {p["candidate_id"]: p for p in job["mapped"]}
        if not isinstance(reviews, list) or len(reviews) != len(proposals):
            raise ValueError("foundation_review_incomplete")
        seen = set()
        for review in reviews:
            if (not isinstance(review, dict) or set(review) != {"candidate_id", "approved", "reason"}
                    or review["candidate_id"] not in proposals or review["candidate_id"] in seen
                    or type(review["approved"]) is not bool):
                raise ValueError("foundation_review_invalid")
            _text(review["reason"], 600)
            seen.add(review["candidate_id"])
        for review in reviews:
            i = review["candidate_id"]
            state["entries"][i] = {"input": job["inputs"][i], "status": "approved" if review["approved"] else "rejected",
                "item": proposals[i] if review["approved"] else None,
                "review": review["reason"], "model": job["config"],
                "seconds": {**job.get("seconds", {}), "review": now - job.get("started", {}).get("review", now)},
                "receipt": digest([job["input_hash"], job["proposal_hash"], review])}
        job.update(status="complete", completion_hash=digest(data))
        job.pop("packets", None)
        job.pop("proposal", None)
        job.pop("mapped", None)
        state["version"] += 1
        return {"ok": True, "continue": False, "accepted": True}
    elif action == "fail":
        finish_failed("failed")
    return {"ok": True, "continue": action != "fail"}


def _job_payload(job):
    return {k: job[k] for k in ("kind", "cohort", "catalog", "lease_id", "scope_id", "input_hash", "packets", "config",
                                "proposal", "proposal_hash", "author_recovery_rule", "quote_selection_version")
            if k in job}
