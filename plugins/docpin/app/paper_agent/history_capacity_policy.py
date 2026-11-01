from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Final, Never, Protocol

from paper_agent.models import JsonObject


DEFAULT_NODE_LIMIT: Final = 5_000
DEFAULT_EDGE_LIMIT: Final = 15_000
FROZEN_CANDIDATE_NODE_LIMIT: Final = 20_000
FROZEN_CANDIDATE_EDGE_LIMIT: Final = 60_000
FROZEN_MANIFEST_SHA256: Final = "43acf5f0fa987ff3cc4ddb57fe7b2d4e7b20015b9849af78b40c91595898d4cb"
FROZEN_RECEIPT_SHA256: Final = "757971b8f36c94037905d8a1e79192567c8cef9711519c1bb1196e88d5a4913c"


def _reject() -> Never:
    from paper_agent.history import HistoryStoreError

    raise HistoryStoreError("history_capacity_manifest_invalid")


class HistoryCapacityPolicy(Protocol):
    mode: str
    node_limit: int
    edge_limit: int
    manifest_sha256: str
    receipt_sha256: str

    def permits(
        self,
        node_count: int,
        edge_count: int,
        *,
        accepted_nodes: int = 0,
        accepted_edges: int = 0,
    ) -> bool: ...


def _read_json(path: Path) -> tuple[JsonObject, bytes]:
    target = Path(path)
    if not target.is_file() or target.is_symlink():
        _reject()
    try:
        encoded = target.read_bytes()
        value = json.loads(encoded)
    except (OSError, UnicodeError, json.JSONDecodeError):
        _reject()
    if not isinstance(value, dict):
        _reject()
    return value, encoded


def _validate_candidate_receipt(manifest_path: Path, receipt_path: Path) -> None:
    manifest, manifest_bytes = _read_json(manifest_path)
    receipt, receipt_bytes = _read_json(receipt_path)
    manifest_digest = hashlib.sha256(manifest_bytes).hexdigest()
    receipt_digest = hashlib.sha256(receipt_bytes).hexdigest()
    identity = manifest.get("identity")
    scale = manifest.get("scale")
    boundary = manifest.get("product_boundary")
    capacity = receipt.get("capacity")
    if not all(isinstance(value, dict) for value in (identity, scale, boundary, capacity)):
        _reject()
    assert isinstance(identity, dict) and isinstance(scale, dict)
    assert isinstance(boundary, dict) and isinstance(capacity, dict)
    digests = identity.get("digests")
    if not isinstance(digests, dict):
        _reject()
    expected_capacity = {
        "nodes": FROZEN_CANDIDATE_NODE_LIMIT,
        "edges": FROZEN_CANDIDATE_EDGE_LIMIT,
        "sha256": digests.get("capacity_fixture"),
    }
    if (
        manifest.get("schema") != 3
        or manifest.get("status") != "frozen"
        or manifest_digest != FROZEN_MANIFEST_SHA256
        or receipt_digest != FROZEN_RECEIPT_SHA256
        or receipt.get("schema") != 2
        or receipt.get("status") != "frozen"
        or receipt.get("contract_sha256") != manifest_digest
        or receipt.get("runtime_manifest_sha256") != digests.get("runtime_manifest")
        or receipt.get("task1_head") != manifest.get("task1_head")
        or receipt.get("candidate_imports") != 0
        or receipt.get("candidate_adapter_calls") != 0
        or capacity != expected_capacity
        or scale.get("nodes") != FROZEN_CANDIDATE_NODE_LIMIT
        or scale.get("edges") != FROZEN_CANDIDATE_EDGE_LIMIT
        or boundary.get("automatic_activation") is not False
        or boundary.get("reject_above_500") is not False
        or boundary.get("pi_semantic_kernel_changes_allowed") is not False
    ):
        _reject()


def _build_policy_factories():
    token = object()
    default = candidate = released = None

    class _VerifiedHistoryCapacityPolicy:
        __slots__ = ()

        def __new__(cls, *args: object):
            if args != (token,):
                _reject()
            return super().__new__(cls)

        def __init__(self, *args: object) -> None:
            if args != (token,):
                _reject()

        def _values(self) -> tuple[str, int, int, str, str]:
            if self is default:
                return "production-default", DEFAULT_NODE_LIMIT, DEFAULT_EDGE_LIMIT, "", ""
            if self is candidate:
                return (
                    "disposable-candidate",
                    FROZEN_CANDIDATE_NODE_LIMIT,
                    FROZEN_CANDIDATE_EDGE_LIMIT,
                    FROZEN_MANIFEST_SHA256,
                    FROZEN_RECEIPT_SHA256,
                )
            if self is released:
                return (
                    "production-scale",
                    FROZEN_CANDIDATE_NODE_LIMIT,
                    FROZEN_CANDIDATE_EDGE_LIMIT,
                    FROZEN_MANIFEST_SHA256,
                    FROZEN_RECEIPT_SHA256,
                )
            _reject()

        @property
        def mode(self) -> str:
            return self._values()[0]

        @property
        def node_limit(self) -> int:
            return self._values()[1]

        @property
        def edge_limit(self) -> int:
            return self._values()[2]

        @property
        def manifest_sha256(self) -> str:
            return self._values()[3]

        @property
        def receipt_sha256(self) -> str:
            return self._values()[4]

        def permits(
            self,
            node_count: int,
            edge_count: int,
            *,
            accepted_nodes: int = 0,
            accepted_edges: int = 0,
        ) -> bool:
            if any(
                isinstance(value, bool) or not isinstance(value, int) or value < 0
                for value in (node_count, edge_count, accepted_nodes, accepted_edges)
            ):
                return False
            if node_count > FROZEN_CANDIDATE_NODE_LIMIT or edge_count > FROZEN_CANDIDATE_EDGE_LIMIT:
                return False
            _mode, node_limit, edge_limit, _manifest, _receipt = self._values()
            return (node_count <= node_limit or node_count <= accepted_nodes) and (
                edge_count <= edge_limit or edge_count <= accepted_edges
            )

    default = _VerifiedHistoryCapacityPolicy(token)
    candidate = _VerifiedHistoryCapacityPolicy(token)
    released = _VerifiedHistoryCapacityPolicy(token)

    def default_history_capacity_policy() -> HistoryCapacityPolicy:
        return default

    def load_candidate_history_capacity_policy(
        manifest_path: Path,
        receipt_path: Path,
    ) -> HistoryCapacityPolicy:
        _validate_candidate_receipt(manifest_path, receipt_path)
        return candidate

    def load_released_history_capacity_policy(
        manifest_sha256: str,
        receipt_sha256: str,
    ) -> HistoryCapacityPolicy:
        if (
            manifest_sha256 != FROZEN_MANIFEST_SHA256
            or receipt_sha256 != FROZEN_RECEIPT_SHA256
        ):
            _reject()
        return released

    def require_history_capacity_policy(
        policy: HistoryCapacityPolicy | None,
    ) -> HistoryCapacityPolicy:
        if policy is None:
            return default
        if policy is not default and policy is not candidate and policy is not released:
            _reject()
        return policy

    return (
        default_history_capacity_policy,
        load_candidate_history_capacity_policy,
        load_released_history_capacity_policy,
        require_history_capacity_policy,
    )


(
    default_history_capacity_policy,
    load_candidate_history_capacity_policy,
    load_released_history_capacity_policy,
    require_history_capacity_policy,
) = _build_policy_factories()


def history_capacity_permits(
    policy: HistoryCapacityPolicy | None,
    node_count: int,
    edge_count: int,
    *,
    accepted_nodes: int = 0,
    accepted_edges: int = 0,
) -> bool:
    return require_history_capacity_policy(policy).permits(
        node_count,
        edge_count,
        accepted_nodes=accepted_nodes,
        accepted_edges=accepted_edges,
    )


__all__ = [
    "HistoryCapacityPolicy",
    "default_history_capacity_policy",
    "history_capacity_permits",
    "load_candidate_history_capacity_policy",
    "load_released_history_capacity_policy",
    "require_history_capacity_policy",
]

del _build_policy_factories
