"""Non-authoritative retained History content: never a reviewed answer."""
import copy
import hashlib
import re

from paper_agent.history_answer import _body_bytes, MAX_SAFE_INTEGER

KEYS = {'mode', 'graph_revision', 'node_ids', 'source_ids', 'citation_map', 'citation_ids',
        'sufficiency', 'delivery_status', 'retention', 'semantic_review'}
REASONS = {'unreviewed': 'review_protocol_incomplete', 'source_extract': 'bounded_explanation_incomplete',
           'navigation_summary': 'bounded_navigation_incomplete'}


def validate_history_retention(value, answer=None):
    if (not isinstance(value, dict) or set(value) not in (KEYS, KEYS | {'runtime_metrics'})
            or value['mode'] != 'history' or value['sufficiency'] != 'insufficient'
            or type(value['graph_revision']) is not int or not 0 <= value['graph_revision'] <= MAX_SAFE_INTEGER
            or not isinstance(value['delivery_status'], str) or value['delivery_status'] not in REASONS
            or any(value[key] != [] for key in ('node_ids', 'source_ids', 'citation_map', 'citation_ids'))
            or value['semantic_review'] != {'performed': False, 'accepted': False, 'evidence_supported': False}):
        raise ValueError('history_retention_invalid')
    receipt = value['retention']
    if (not isinstance(receipt, dict) or set(receipt) != {'version', 'body_sha256', 'reason'}
            or type(receipt['version']) is not int or receipt['version'] != 1
            or not isinstance(receipt['reason'], str)
            or not isinstance(receipt['body_sha256'], str)
            or not re.fullmatch(r'[0-9a-f]{64}', receipt['body_sha256'])
            or receipt['reason'] != REASONS[value['delivery_status']]):
        raise ValueError('history_retention_receipt_invalid')
    if answer is not None:
        if (not isinstance(answer, str) or not answer.strip()
                or hashlib.sha256(_body_bytes(answer)).hexdigest() != receipt['body_sha256']
                or re.search(r'\[(?:doc|pg|sec|txt|tbl|fig|cap|eq|ref|unk)-\d{4,8}-[0-9a-f]{8}\]', answer, re.I)):
            raise ValueError('history_retention_body_invalid')
    return copy.deepcopy(value)
