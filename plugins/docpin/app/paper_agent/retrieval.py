from __future__ import annotations

from paper_agent.models import JobRecord, JsonObject


def empty_budget() -> JsonObject:
    return {
        "max_evidence": 0,
        "max_excerpt_chars": 0,
        "max_evidence_packet_chars": 0,
        "max_estimated_tokens": 0,
        "evidence_count": 0,
        "excerpt_chars": 0,
        "estimated_tokens": 0,
    }


def question_context(record: JobRecord, _question: str) -> JsonObject:
    if record.status != "ready" or not record.has_structured_evidence:
        return {
            "status": "not_ready",
            "context_source": "paper_agent",
            "context_mode": "degraded",
            "verifier_status": "not_ready",
            "readiness_state": record.readiness_state,
            "readiness": record.readiness_json(),
            "answer_modes": record.answer_modes(),
            "evidence": [],
            "evidence_ids": [],
            "budget": empty_budget(),
            "limitations": ["not_ready", "context_only"],
        }
    return {
        "status": "ready",
        "context_source": "paper_agent_inventory",
        "context_mode": "inventory_first",
        "verifier_status": "awaiting_evidence_selection",
        "readiness_state": record.readiness_state,
        "readiness": record.readiness_json(),
        "answer_modes": record.answer_modes(),
        "evidence": [],
        "evidence_ids": [],
        "budget": empty_budget(),
        "next": {
            "inventory": "/api/paper-agent/inventory",
            "evidence": "/api/paper-agent/evidence",
        },
        "limitations": ["context_only", "no_python_question_routing", "inventory_evidence_required"],
    }


def retrieval_result(record: JobRecord, question: str) -> JsonObject:
    return question_context(record, question)
