"""Validate source-bound independent scope reviews without making scientific judgments."""

SCOPE_REVIEW_VERSION = 1


def validate_prior_uses(prior_uses, packets):
    from paper_agent.history_foundations import _text

    by_id = {packet["id"]: packet for packet in packets}
    if not isinstance(prior_uses, dict) or not prior_uses.keys() <= by_id.keys():
        raise ValueError("foundation_prior_uses_invalid")
    for candidate, uses in prior_uses.items():
        if not isinstance(uses, list) or not 1 <= len(uses) <= 3:
            raise ValueError("foundation_prior_uses_invalid")
        packet = by_id[candidate]
        peers = {peer["id"] for peer in packet["dependencies"]}
        records = {(r["source_id"], r["generation"], r["evidence_id"]): r for r in packet["evidence"]}
        seen = set()
        for use in uses:
            if (not isinstance(use, dict)
                    or set(use) != {"node_id", "principle", "explanation", "status", "references"}
                    or use["status"] not in ("current", "unavailable", "stale")
                    or not isinstance(use["references"], list) or len(use["references"]) > 4
                    or (use["status"] != "current" and use["references"])):
                raise ValueError("foundation_prior_uses_invalid")
            node_id = _text(use["node_id"], 160)
            if node_id == candidate or node_id in seen:
                raise ValueError("foundation_prior_uses_invalid")
            seen.add(node_id)
            _text(use["principle"], 300)
            _text(use["explanation"], 500)
            covered = set()
            for ref in use["references"]:
                if not isinstance(ref, dict) or set(ref) != {"source_id", "generation", "evidence_id", "quote"}:
                    raise ValueError("foundation_prior_uses_invalid")
                key = tuple(_text(ref[field], 200) for field in ("source_id", "generation", "evidence_id"))
                _text(ref["quote"], 450)
                record = records.get(key)
                if record is None or ref["quote"] not in record["text"]:
                    raise ValueError("foundation_prior_uses_invalid")
                covered.update(record["node_ids"])
            if use["status"] == "current" and (node_id not in peers or not {candidate, node_id} <= covered):
                raise ValueError("foundation_prior_uses_invalid")
    return prior_uses


def validate_scope_comparison(scope_comparison, packets):
    if scope_comparison is None:
        return {}
    peers = {packet["id"]: {dep["id"] for dep in packet["dependencies"]} for packet in packets}
    if (not isinstance(scope_comparison, dict) or not scope_comparison
            or not scope_comparison.keys() <= peers.keys()):
        raise ValueError("foundation_scope_comparison_target_invalid")
    for candidate, pair in scope_comparison.items():
        if (not isinstance(pair, list) or len(pair) != 2 or pair[0] == pair[1]
                or any(not isinstance(node, str) or node not in peers[candidate] for node in pair)):
            raise ValueError("foundation_scope_comparison_target_invalid")
    return scope_comparison


def _scope_reviews(reviews, packets, proposal, prior_uses, scope_comparison, *, model_labels):
    from paper_agent.history_foundations import _record_spans, _text, validate_proposal

    validate_prior_uses(prior_uses, packets)
    validate_proposal(proposal, packets)
    requested = validate_scope_comparison(scope_comparison, packets)
    items = {item["candidate_id"]: item for item in proposal}
    by_id = {packet["id"]: (number, packet) for number, packet in enumerate(packets, 1)}
    if not isinstance(reviews, list) or len(reviews) != len(by_id):
        raise ValueError("foundation_review_incomplete")
    bound, bases = [], {}
    for review in reviews:
        if (not isinstance(review, dict) or set(review) != {"candidate_id", "approved", "reason", "review_basis"}
                or type(review["approved"]) is not bool or not isinstance(review["candidate_id"], str)):
            raise ValueError("foundation_review_invalid")
        candidate = review["candidate_id"]
        if candidate not in by_id or candidate in bases:
            raise ValueError("foundation_review_invalid")
        _text(review["reason"], 600)
        number, packet = by_id[candidate]
        item = items[candidate]
        authored = [dep["node_id"] for dep in item["dependencies"]]
        prior = prior_uses.get(candidate, [])
        current_prior = {use["node_id"] for use in prior if use["status"] == "current"}
        peers = {dep["id"] for dep in packet["dependencies"]}
        allowed = peers | {use["node_id"] for use in prior}
        basis = review["review_basis"]
        if (not isinstance(basis, dict) or set(basis) != {"assessment", "uses", "comparisons"}
                or not isinstance(basis["uses"], list) or len(basis["uses"]) > 6
                or not isinstance(basis["comparisons"], list) or len(basis["comparisons"]) > 15):
            raise ValueError("foundation_scope_basis_invalid")
        span_key = "label" if model_labels else "id"
        available = {span[span_key]: (record, span) for record in packet["evidence"]
                     for span in _record_spans(candidate, number, record)}
        clean_uses, bound_uses, supported = {}, [], set()
        for use in basis["uses"]:
            clean_use, bound_use = _bind_use(use, available, candidate, allowed)
            node_id = clean_use["node_id"]
            if node_id in clean_uses:
                raise ValueError("foundation_scope_use_invalid")
            if node_id in authored and not clean_use["references"]:
                raise ValueError("foundation_scope_reference_invalid")
            if clean_use["support"] == "supported":
                if node_id not in peers:
                    raise ValueError("foundation_scope_support_invalid")
                supported.add(node_id)
            clean_uses[node_id] = clean_use
            bound_uses.append(bound_use)
        requested_pair = frozenset(requested.get(candidate, ()))
        if not (set(authored) | current_prior | requested_pair) <= clean_uses.keys():
            raise ValueError("foundation_scope_use_missing")
        comparisons = {}
        for comparison in basis["comparisons"]:
            if (not isinstance(comparison, dict) or set(comparison) != {"left", "right", "outcome", "reason"}
                    or comparison["outcome"] not in ("same", "different", "insufficient")
                    or any(not isinstance(comparison[k], str) or comparison[k] not in clean_uses for k in ("left", "right"))
                    or comparison["left"] == comparison["right"]):
                raise ValueError("foundation_scope_comparison_invalid")
            pair = frozenset((comparison["left"], comparison["right"]))
            if pair in comparisons or (comparison["outcome"] != "insufficient" and not pair <= supported):
                raise ValueError("foundation_scope_comparison_invalid")
            comparisons[pair] = {**comparison, "reason": _text(comparison["reason"], 450)}
        if requested_pair and requested_pair not in comparisons:
            raise ValueError("foundation_scope_comparison_missing")
        order = [*(use["node_id"] for use in prior), *authored, *clean_uses]
        anchor = next((node_id for node_id in order if node_id in supported), None)
        if anchor is not None and any(frozenset((anchor, other)) not in comparisons
                                      for other in supported | current_prior if other != anchor):
            raise ValueError("foundation_scope_comparison_missing")
        assessment = basis["assessment"]
        if not _valid_decision(assessment, review["approved"], item, set(authored), supported, anchor, comparisons):
            raise ValueError("foundation_scope_decision_invalid")
        bases[candidate] = {"version": SCOPE_REVIEW_VERSION, "assessment": assessment, "uses": list(clean_uses.values()),
                            "comparisons": list(comparisons.values())}
        bound.append({**review, "review_basis": {**basis, "uses": bound_uses}})
    return bound, bases


def _valid_decision(assessment, approved, item, authored, supported, anchor, comparisons):
    if not isinstance(assessment, str) or approved != (assessment == "verified"):
        return False
    groups = {node: {node} for node in supported}
    for pair, row in comparisons.items():
        if row["outcome"] == "same":
            left, right = pair
            merged = groups[left] | groups[right]
            groups.update({node: merged for node in merged})
    different = {pair for pair, row in comparisons.items() if row["outcome"] == "different"}
    if any(pair <= groups[next(iter(pair))] for pair in different):
        return False
    local = item["scope"] == "local"
    if item["role"] == "not_foundational":
        if approved:
            return local and not supported
        return bool(supported) if assessment == "foundational_use" else assessment == "unsupported" and not supported
    if assessment == "unsupported":
        return not authored <= supported
    if not authored <= supported:
        return False

    distinct_authored = any(pair <= authored for pair in different)
    scope_conflict = (any(pair & authored for pair in different) if local
                      else authored <= groups[next(iter(authored))])
    if approved:
        if not local:
            return distinct_authored
        return not different and all(comparisons[frozenset((anchor, other))]["outcome"] == "same"
                                     for other in supported if other != anchor)
    if assessment == "scope_conflict":
        return scope_conflict
    if assessment == "scope_unresolved":
        return not scope_conflict and not distinct_authored and any(
            row["outcome"] == "insufficient" and pair <= supported and (pair & authored if local else pair <= authored)
            for pair, row in comparisons.items())
    return False


def _bind_use(use, available, candidate, allowed):
    from paper_agent.history_foundations import _text

    if (not isinstance(use, dict) or set(use) != {"node_id", "support", "explanation", "references"}
            or not isinstance(use["node_id"], str) or use["node_id"] not in allowed
            or use["support"] not in ("supported", "insufficient")
            or not isinstance(use["references"], list) or len(use["references"]) > 4):
        raise ValueError("foundation_scope_use_invalid")
    endpoints = {candidate, use["node_id"]}
    covered, distinct, refs, ids = set(), set(), [], []
    for ref in use["references"]:
        if not isinstance(ref, str) or ref not in available:
            raise ValueError("foundation_scope_reference_invalid")
        record, span = available[ref]
        key = (record["index"], span["text"])
        nodes = endpoints.intersection(record["node_ids"])
        if not nodes or key in distinct:
            raise ValueError("foundation_scope_reference_invalid")
        _text(span["text"], 450)
        covered.update(nodes)
        distinct.add(key)
        refs.append({k: record[k] for k in ("source_id", "generation", "evidence_id")} | {"span_id": span["id"]})
        ids.append(span["id"])
    if use["support"] == "supported" and covered != endpoints:
        raise ValueError("foundation_scope_support_invalid")
    return ({**use, "explanation": _text(use["explanation"], 500), "references": refs},
            {**use, "references": ids})


def bind_scope_review_selections(reviews, packets, proposal, prior_uses, scope_comparison=None):
    return _scope_reviews(reviews, packets, proposal, prior_uses, scope_comparison, model_labels=True)[0]


def validate_scope_reviews(reviews, packets, proposal, prior_uses, scope_comparison=None):
    return _scope_reviews(reviews, packets, proposal, prior_uses, scope_comparison, model_labels=False)[1]
