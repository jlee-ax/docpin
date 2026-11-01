from __future__ import annotations

import json
import re
import sqlite3
from contextlib import AbstractContextManager, closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from paper_agent.history import HistoryStoreError
from paper_agent.history_authority import checkpoint_sqlite_write
from paper_agent.history_capacity_policy import HistoryCapacityPolicy
from paper_agent.history_relation_checkpoint_types import (
    CHECKPOINT_IDENTITY_VERSION,
    MAX_CHECKPOINT_RESULT_BYTES,
    CheckpointIdentity,
    CheckpointResult,
    ClaimLease,
    checkpoint_commit_id,
)
from paper_agent.history_sqlite import connect_history_database
from paper_agent.models import JsonObject


class CommitAction(Protocol):
    def __call__(self, transaction: sqlite3.Connection, results: tuple[bytes, ...]) -> None: ...


class ClaimGuard(Protocol):
    def __call__(self, job_id: str, claim_id: str, now: datetime) -> AbstractContextManager[ClaimLease]: ...


def _deny_transaction_control(action: int, *_details: object) -> int:
    denied = (sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT, sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH)
    return sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK


class HistoryRelationCheckpoints:
    __slots__ = ("path", "claim_guard", "managed_authority", "capacity_policy")

    def __init__(
        self,
        path: Path,
        claim_guard: ClaimGuard | None,
        *,
        managed_authority: bool = True,
        capacity_policy: HistoryCapacityPolicy | None = None,
    ) -> None:
        self.path, self.claim_guard = Path(path), claim_guard
        self.managed_authority = managed_authority
        self.capacity_policy = capacity_policy

    def _claim(self, job_id: str, claim_id: str, now: datetime) -> AbstractContextManager[ClaimLease]:
        if self.claim_guard is None:
            raise HistoryStoreError("history_checkpoint_claim_invalid")
        return self.claim_guard(job_id, claim_id, now)

    def _initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with closing(connect_history_database(self.path)):
                pass
        except HistoryStoreError:
            raise
        except sqlite3.Error:
            raise HistoryStoreError("history_checkpoint_write_failed") from None

    def initialize(self) -> None:
        with checkpoint_sqlite_write(
            self.path,
            managed=self.managed_authority,
            capacity_policy=self.capacity_policy,
        ):
            self._initialize()

    @staticmethod
    def _validate_lease(identity: CheckpointIdentity, claim_id: str, now: datetime, lease: ClaimLease) -> None:
        if lease.job_id != identity.job_id or lease.claim_id != claim_id or now >= lease.expires_at:
            raise HistoryStoreError("history_checkpoint_claim_invalid")

    def read(self, identity: CheckpointIdentity, claim_id: str, *, now: datetime | None = None) -> CheckpointResult | None:
        instant = now or datetime.now(tz=UTC)
        with self._claim(identity.job_id, claim_id, instant) as lease:
            self._validate_lease(identity, claim_id, instant, lease)
            if not self.path.exists():
                return None
            with closing(connect_history_database(self.path, initialize=False)) as connection:
                try:
                    row = connection.execute(
                        "SELECT result_bytes,result_digest,result_length FROM relation_child_checkpoints WHERE checkpoint_id=?",
                        (identity.checkpoint_id,),
                    ).fetchone()
                except sqlite3.Error:
                    raise HistoryStoreError("history_checkpoint_read_failed") from None
        if row is None:
            return None
        return CheckpointResult.from_stored(bytes(row[0]), bytes(row[1]).hex(), expected_length=int(row[2]))

    def acknowledge(
        self, identity: CheckpointIdentity, claim_id: str, result: CheckpointResult, *, now: datetime | None = None,
    ) -> JsonObject:
        instant = now or datetime.now(tz=UTC)
        with self._claim(identity.job_id, claim_id, instant) as lease:
            self._validate_lease(identity, claim_id, instant, lease)
            with checkpoint_sqlite_write(
                self.path,
                managed=self.managed_authority,
                capacity_policy=self.capacity_policy,
            ):
                self._initialize()
                with closing(connect_history_database(self.path, initialize=False)) as connection:
                    try:
                        connection.execute("BEGIN IMMEDIATE")
                        existing = connection.execute(
                            "SELECT result_digest,acknowledging_claim_id "
                            "FROM relation_child_checkpoints WHERE checkpoint_id=?",
                            (identity.checkpoint_id,),
                        ).fetchone()
                        if existing is None:
                            self._insert(connection, identity, claim_id, lease, result, instant)
                            reused = False
                            acknowledging_claim_id = claim_id
                        elif bytes(existing[0]).hex() == result.result_digest:
                            reused = True
                            acknowledging_claim_id = str(existing[1])
                        else:
                            raise HistoryStoreError("history_checkpoint_result_conflict")
                        connection.commit()
                        return {"reused": reused, "acknowledging_claim_id": acknowledging_claim_id}
                    except HistoryStoreError:
                        connection.rollback()
                        raise
                    except sqlite3.Error:
                        connection.rollback()
                        raise HistoryStoreError("history_checkpoint_write_failed") from None

    def _insert(
        self, connection: sqlite3.Connection, identity: CheckpointIdentity, claim_id: str,
        lease: ClaimLease, result: CheckpointResult, instant: datetime,
    ) -> None:
        digests = tuple(bytes.fromhex(value) for value in (
            identity.relation_universe_digest, identity.authority_digest, identity.runtime_digest,
            identity.kernel_digest, identity.validator_digest, identity.spec_digest,
            identity.system_prompt_digest, identity.prompt_digest, identity.schema_digest,
        ))
        connection.execute(
            "INSERT INTO relation_child_checkpoints VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,NULL,NULL)",
            (
                identity.checkpoint_id, CHECKPOINT_IDENTITY_VERSION, identity.job_id, identity.phase,
                identity.peer_identity, identity.cursor_identity, identity.call_ordinal, identity.relation_input_epoch,
                *digests[:6], digests[6], identity.system_prompt_length, digests[7], identity.prompt_length,
                digests[8], identity.schema_length, json.dumps(identity.image_digests, separators=(",", ":")),
                bytes.fromhex(result.result_digest), result.result_bytes, result.result_length,
                identity.checkpoint_id + result.result_digest, claim_id, lease.snapshot,
                instant.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            ),
        )

    @staticmethod
    def _checked_job_ids(job_ids: set[str]) -> tuple[str, ...]:
        checked = tuple(sorted(job_ids))
        if any(re.fullmatch(r"[A-Za-z0-9._:@|/-]{1,320}", item) is None for item in checked):
            raise HistoryStoreError("history_checkpoint_job_invalid")
        return checked

    @staticmethod
    def _prune(connection: sqlite3.Connection, job_ids: tuple[str, ...]) -> JsonObject:
        if not job_ids:
            return {"checkpoint_count": 0, "commit_count": 0}
        checkpoint_count = sum(int(connection.execute(
            "SELECT COUNT(*) FROM relation_child_checkpoints WHERE job_id=?", (job_id,),
        ).fetchone()[0]) for job_id in job_ids)
        commit_count = sum(int(connection.execute(
            "SELECT COUNT(*) FROM relation_checkpoint_commits WHERE job_id=?", (job_id,),
        ).fetchone()[0]) for job_id in job_ids)
        connection.executemany(
            "DELETE FROM relation_child_checkpoints WHERE job_id=?",
            ((job_id,) for job_id in job_ids),
        )
        connection.executemany(
            "DELETE FROM relation_checkpoint_commits WHERE job_id=?",
            ((job_id,) for job_id in job_ids),
        )
        return {"checkpoint_count": checkpoint_count, "commit_count": commit_count}

    def prune_jobs(self, job_ids: set[str]) -> JsonObject:
        checked = self._checked_job_ids(job_ids)
        if not checked or not self.path.exists():
            return {"checkpoint_count": 0, "commit_count": 0}
        with checkpoint_sqlite_write(
            self.path,
            managed=self.managed_authority,
            capacity_policy=self.capacity_policy,
        ), closing(connect_history_database(self.path, initialize=False)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                result = self._prune(connection, checked)
                connection.commit()
                return result
            except sqlite3.Error:
                connection.rollback()
                raise HistoryStoreError("history_checkpoint_write_failed") from None

    def prune_inactive(self, active_job_ids: set[str]) -> JsonObject:
        active = set(self._checked_job_ids(active_job_ids))
        if not self.path.exists():
            return {"checkpoint_count": 0, "commit_count": 0}
        with checkpoint_sqlite_write(
            self.path,
            managed=self.managed_authority,
            capacity_policy=self.capacity_policy,
        ), closing(connect_history_database(self.path, initialize=False)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                stored = {
                    str(row[0])
                    for table in ("relation_child_checkpoints", "relation_checkpoint_commits")
                    for row in connection.execute(f"SELECT DISTINCT job_id FROM {table}")
                }
                result = self._prune(connection, tuple(sorted(stored - active)))
                connection.commit()
                return result
            except sqlite3.Error:
                connection.rollback()
                raise HistoryStoreError("history_checkpoint_write_failed") from None

    def commit(
        self, identity: CheckpointIdentity, checkpoint_ids: tuple[str, ...], semantic_digest: str,
        commit_id: str, claim_id: str, apply: CommitAction, *, now: datetime | None = None,
    ) -> JsonObject:
        expected = checkpoint_commit_id(identity, checkpoint_ids, semantic_digest)
        if commit_id != expected or identity.checkpoint_id not in checkpoint_ids:
            raise HistoryStoreError("history_checkpoint_commit_invalid")
        instant = now or datetime.now(tz=UTC)
        with self._claim(identity.job_id, claim_id, instant) as lease:
            self._validate_lease(identity, claim_id, instant, lease)
            with checkpoint_sqlite_write(
                self.path,
                managed=self.managed_authority,
                capacity_policy=self.capacity_policy,
            ), closing(
                connect_history_database(self.path, initialize=False),
            ) as connection:
                try:
                    connection.execute("BEGIN IMMEDIATE")
                    existing = connection.execute(
                        "SELECT semantic_digest,checkpoint_count FROM relation_checkpoint_commits WHERE commit_id=?",
                        (commit_id,),
                    ).fetchone()
                    if existing is not None:
                        if bytes(existing[0]).hex() != semantic_digest or int(existing[1]) != len(checkpoint_ids):
                            raise HistoryStoreError("history_checkpoint_commit_conflict")
                        revision = connection.execute(
                            "SELECT graph_revision FROM revisions WHERE revision_id=1"
                        ).fetchone()
                        connection.commit()
                        return {
                            "reused": True,
                            "commit_id": commit_id,
                            "graph_revision": int(revision[0]) if revision is not None else 0,
                        }
                    rows = [connection.execute(
                        "SELECT job_id,phase,peer_identity,cursor_identity,relation_input_epoch,"
                        "relation_universe_digest,authority_digest,kernel_digest,"
                        "result_bytes,result_digest,result_length,consumed "
                        "FROM relation_child_checkpoints WHERE checkpoint_id=?", (checkpoint_id,),
                    ).fetchone() for checkpoint_id in checkpoint_ids]
                    if any(
                        row is None
                        or row[0] != identity.job_id
                        or row[1] != identity.phase
                        or row[2] != identity.peer_identity
                        or row[3] != identity.cursor_identity
                        or int(row[4]) != identity.relation_input_epoch
                        or bytes(row[5]).hex() != identity.relation_universe_digest
                        or bytes(row[6]).hex() != identity.authority_digest
                        or bytes(row[7]).hex() != identity.kernel_digest
                        or int(row[11]) != 0
                        for row in rows
                    ):
                        raise HistoryStoreError("history_checkpoint_commit_conflict")
                    results = tuple(
                        CheckpointResult.from_stored(
                            bytes(row[8]), bytes(row[9]).hex(), expected_length=int(row[10])
                        ).result_bytes
                        for row in rows if row is not None
                    )
                    connection.set_authorizer(_deny_transaction_control)
                    try:
                        apply(connection, results)
                    finally:
                        connection.set_authorizer(None)
                    timestamp = instant.astimezone(UTC).isoformat().replace("+00:00", "Z")
                    connection.execute(
                        "INSERT INTO relation_checkpoint_commits VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (commit_id, identity.job_id, identity.relation_input_epoch,
                         bytes.fromhex(identity.relation_universe_digest), bytes.fromhex(identity.authority_digest),
                         bytes.fromhex(semantic_digest), len(checkpoint_ids), claim_id, lease.snapshot, timestamp),
                    )
                    for checkpoint_id in checkpoint_ids:
                        connection.execute(
                            "UPDATE relation_child_checkpoints SET consumed=1,consumed_by=?,consumed_at=? "
                            "WHERE checkpoint_id=? AND consumed=0", (commit_id, timestamp, checkpoint_id),
                        )
                    revision = connection.execute(
                        "SELECT graph_revision FROM revisions WHERE revision_id=1"
                    ).fetchone()
                    connection.commit()
                    return {
                        "reused": False,
                        "commit_id": commit_id,
                        "graph_revision": int(revision[0]) if revision is not None else 0,
                    }
                except HistoryStoreError:
                    connection.rollback()
                    raise
                except sqlite3.Error:
                    connection.rollback()
                    raise HistoryStoreError("history_checkpoint_write_failed") from None


__all__ = [
    "CheckpointIdentity", "CheckpointResult", "ClaimLease", "HistoryRelationCheckpoints",
    "MAX_CHECKPOINT_RESULT_BYTES", "checkpoint_commit_id",
]
