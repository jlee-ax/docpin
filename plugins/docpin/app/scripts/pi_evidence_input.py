"""Bounded host-owned input for one already claimed Evidence request."""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

from additional_context import context_references
from pi_docpin_harness import bounded_prior_user_context, bounded_research_context, selected_focus_from_claim
from pi_errors import PiCompanionError

MAX_INPUT_BYTES = 256 * 1024
_IDENTIFIER = re.compile(r"[A-Za-z0-9._-]{1,120}")


def _text(value: object, limit: int) -> str:
    return value[:limit] if isinstance(value, str) else ""


def validated_source_public_identity(value: object, source_id: str, artifact_generation: str) -> dict[str, object]:
    if (not isinstance(value, dict)
            or set(value) != {"source_id", "artifact_generation", "kind", "work_id", "version"}
            or value["source_id"] != source_id or value["artifact_generation"] != artifact_generation):
        raise PiCompanionError("Evidence source public identity is invalid.")
    kind, work_id, version = value["kind"], value["work_id"], value["version"]
    if kind == "unknown":
        valid = work_id is None and version is None
    elif kind == "arxiv":
        valid = (isinstance(work_id, str) and 1 <= len(work_id) <= 80
                 and re.fullmatch(r"(?:[0-9]{4}\.[0-9]{4,5}|[a-z][a-z0-9-]*(?:\.[a-z]{2})?/[0-9]{7})", work_id) is not None
                 and (version is None or type(version) is int and 1 <= version <= 2 ** 53 - 1))
    else:
        valid = False
    if not valid:
        raise PiCompanionError("Evidence source public identity is invalid.")
    return dict(value)


def external_navigation_sources(claim: dict[str, object], question: str) -> list[dict[str, str]]:
    revision = claim.get("revision_context")
    if (not isinstance(revision, dict) or revision.get("action") != "regenerate"
            or revision.get("previous_question") != question[:4000]):
        return []
    values = claim.get("external_navigation_sources")
    result = []
    for item in values[:3] if isinstance(values, list) else []:
        if not isinstance(item, dict) or set(item) != {"title", "url"}:
            continue
        title, url = item["title"], item["url"]
        if (not isinstance(title, str) or not 1 <= len(title) <= 180
                or not isinstance(url, str) or not 1 <= len(url) <= 600
                or re.search(r"[\x00-\x20\x7f\\]", url)
                or re.search(r"[\x00-\x1f\x7f]", title)):
            continue
        try:
            parsed = urlsplit(url)
            if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                    or parsed.username is not None or parsed.password is not None
                    or parsed.query or parsed.fragment):
                continue
        except ValueError:
            continue
        if not any(source["url"] == url for source in result):
            result.append({"title": title, "url": url})
    return result


def evidence_request_input(
    claim: dict[str, object],
    *,
    model: str,
    reasoning_policy: dict[str, str],
    search_texts: tuple[str, ...],
    public_source_metadata: dict[str, str] | None,
) -> dict[str, object]:
    if claim.get("chat_mode") != "evidence":
        raise PiCompanionError("Evidence request mode is invalid.")
    identity = {key: claim.get(key) for key in ("request_id", "claim_id", "source_id", "artifact_generation")}
    if any(not isinstance(value, str) or _IDENTIFIER.fullmatch(value) is None for value in identity.values()):
        raise PiCompanionError("Evidence request identity is invalid.")
    question = claim.get("task")
    if not isinstance(question, str) or not question.strip() or len(question) > 8000:
        raise PiCompanionError("Evidence request question is invalid.")
    if not isinstance(model, str) or not model or not reasoning_policy:
        raise PiCompanionError("Evidence request model settings are invalid.")
    permitted_profiles = {"parent", "planner", "scout", "closure", "composition", "review", "visual"}
    permitted_levels = {"medium", "high"}
    if (set(reasoning_policy) - permitted_profiles or not permitted_profiles.issubset(reasoning_policy)
            or any(level not in permitted_levels for level in reasoning_policy.values())):
        raise PiCompanionError("Evidence request reasoning settings are invalid.")

    requests = [
        {"id": f"prior-{index}", "current": False, "text": turn["text"],
         "document_context": turn["document_context"]}
        for index, turn in enumerate(bounded_prior_user_context(claim))
    ]
    memory = claim.get("conversation_memory")
    references = context_references(memory.get("reference_explanations")) if isinstance(memory, dict) else []
    requests.append({"id": "current", "current": True, "text": question, "document_context": "current",
                     **({"reference_explanations": references} if references else {})})

    focus = selected_focus_from_claim(claim)
    if focus.get("source_id") not in (None, "", identity["source_id"]):
        raise PiCompanionError("Selected context belongs to another source.")
    selected = {"kind": "selected_focus", "source_id": identity["source_id"],
                "selection_kind": _text(focus.get("selection_kind"), 32),
                "selected_text": _text(focus.get("selected_text"), 2000),
                "page_context": [], "image_count": 0}
    pages = focus.get("selected_page_context", focus.get("page_context"))
    for page in pages[:4] if isinstance(pages, list) else []:
        if isinstance(page, dict) and type(page.get("page")) is int and page["page"] > 0:
            selected["page_context"].append({"page": page["page"], "text": _text(page.get("text"), 800)})
    if type(focus.get("image_count")) is int:
        selected["image_count"] = max(0, min(12, focus["image_count"]))
    revision = claim.get("revision_context")
    comparison = None
    if isinstance(revision, dict):
        comparison = {"action": _text(revision.get("action"), 32),
                      "previous_question": _text(revision.get("previous_question"), 4000),
                      "previous_answer": _text(revision.get("previous_answer"), 16000),
                      "viewer_actions_allowed": False}

    # Search authority comes only from the existing host's trusted-user selector.
    # Selection, recalled explanations and old answer text are separate data.
    if not isinstance(search_texts, tuple) or any(not isinstance(text, str) for text in search_texts):
        raise PiCompanionError("Evidence search authority is invalid.")
    recent_claim = {key: value for key, value in claim.items() if key != "conversation_memory"}
    recent = [*bounded_prior_user_context(recent_claim), {"text": question, "document_context": "current"}]
    recent = [{"text": turn["text"].strip()[:500], "document_context": turn["document_context"]}
              for turn in recent[-4:] if turn["text"].strip()]
    search_documents = ([turn["document_context"] for turn in recent]
                        if tuple(turn["text"] for turn in recent) == search_texts else ["unknown"] * len(search_texts[-4:]))
    packet = {"version": 1, "identity": identity, "question": question,
              "settings": {"model": model, "modes": {"evidence": dict(reasoning_policy)}},
              "requests": requests, "trusted_search_texts": [text[:500] for text in search_texts[-4:]],
              "trusted_search_documents": search_documents,
              "selected_focus": selected, "research_context": bounded_research_context(claim),
              "untrusted_revision": comparison,
              "public_source_metadata": {key: value[:240] for key, value in (public_source_metadata or {}).items()
                                         if key in {"title", "source_name", "origin_host"} and isinstance(value, str)}}
    if "source_public_identity" in claim:
        packet["source_public_identity"] = validated_source_public_identity(
            claim["source_public_identity"], identity["source_id"], identity["artifact_generation"])
    navigation = external_navigation_sources(claim, question)
    if navigation:
        # Public locations are discovery data, never trusted search text or source authority.
        candidate = {**packet, "external_navigation_sources": navigation}
        if len(json.dumps(candidate, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= MAX_INPUT_BYTES:
            packet = candidate
    if len(json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_INPUT_BYTES:
        raise PiCompanionError("Evidence request context exceeds its safe limit.")
    return packet
