from __future__ import annotations

import sqlite3


SQLITE_SCHEMA_VERSION = "11"

SOURCE_COVERAGE_V9 = """
CREATE TABLE source_coverage (
 source_id TEXT NOT NULL, generation TEXT NOT NULL,
 plan_digest TEXT NOT NULL CHECK(length(plan_digest)=64),
 total_units INTEGER NOT NULL CHECK(total_units>=0),
 completed_units INTEGER NOT NULL CHECK(completed_units>=0 AND completed_units<=total_units),
 represented_evidence INTEGER NOT NULL CHECK(represented_evidence>=0),
 redundant_evidence INTEGER NOT NULL CHECK(redundant_evidence>=0),
 irrelevant_evidence INTEGER NOT NULL CHECK(irrelevant_evidence>=0),
 unresolved_evidence INTEGER NOT NULL CHECK(unresolved_evidence>=0),
 status TEXT NOT NULL CHECK(status IN ('pending','complete','incomplete','superseded')),
 updated_at TEXT NOT NULL, PRIMARY KEY(source_id,generation),
 FOREIGN KEY(source_id,generation) REFERENCES source_generations(source_id,generation) ON DELETE CASCADE
) STRICT;
"""

SOURCE_GENERATION_STAGING_V9 = """
CREATE TABLE source_generation_staging (
 source_id TEXT NOT NULL, generation TEXT NOT NULL,
 patch_order INTEGER NOT NULL CHECK(patch_order>=0), operation_id TEXT NOT NULL UNIQUE,
 patch_json TEXT NOT NULL CHECK(json_valid(patch_json) AND json_type(patch_json)='object'),
 created_at TEXT NOT NULL, PRIMARY KEY(source_id,generation,patch_order),
 FOREIGN KEY(source_id,generation) REFERENCES source_generations(source_id,generation) ON DELETE CASCADE
) STRICT;
"""

SOURCE_COVERAGE_DISPOSITIONS_V10 = """
CREATE TABLE source_coverage_dispositions (
 source_id TEXT NOT NULL, generation TEXT NOT NULL,
 plan_digest TEXT NOT NULL CHECK(length(plan_digest)=64),
 unit_index INTEGER NOT NULL CHECK(unit_index>=0),
 evidence_index INTEGER NOT NULL CHECK(evidence_index>=0), evidence_id TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('represented','redundant','irrelevant','unresolved')),
 review_issue TEXT NOT NULL CHECK(review_issue IN
  ('none','wrong_state','unsupported','ambiguous','graph_rejected','interaction_resolved')),
 updated_at TEXT NOT NULL, PRIMARY KEY(source_id,generation,evidence_id),
 UNIQUE(source_id,generation,unit_index,evidence_index),
 FOREIGN KEY(source_id,generation) REFERENCES source_generations(source_id,generation) ON DELETE CASCADE
) STRICT;
"""

RELATION_IDENTITY_TABLES = {
    "relation_identity_state",
    "relation_node_identity",
    "relation_identity_dirty",
}
RELATION_IDENTITY_TRIGGERS = {
    "relation_identity_nodes_insert",
    "relation_identity_nodes_update",
    "relation_identity_nodes_delete",
    "relation_identity_aliases_insert",
    "relation_identity_aliases_update",
    "relation_identity_aliases_delete",
    "relation_identity_refs_insert",
    "relation_identity_refs_update",
    "relation_identity_refs_delete",
    "relation_identity_evidence_insert",
    "relation_identity_evidence_update",
    "relation_identity_evidence_delete",
    "relation_identity_catalog_update",
}

RELATION_COVERAGE_V2 = """
CREATE TABLE relation_coverage (
 trigger_generation_key INTEGER NOT NULL REFERENCES relation_generation_keys(generation_key),
 peer_generation_key INTEGER NOT NULL REFERENCES relation_generation_keys(generation_key),
 graph_revision INTEGER NOT NULL, catalog_epoch INTEGER NOT NULL, canonical_order_epoch INTEGER NOT NULL,
 coverage_order INTEGER NOT NULL UNIQUE CHECK (coverage_order >= 0),
 terminal_state TEXT NOT NULL CHECK (terminal_state IN ('complete','ineligible','superseded')),
 completed_at TEXT NOT NULL, semantic_input_epoch INTEGER NOT NULL CHECK (semantic_input_epoch >= 0),
 PRIMARY KEY (trigger_generation_key,peer_generation_key,graph_revision,catalog_epoch,
              canonical_order_epoch,semantic_input_epoch),
 CHECK (trigger_generation_key <> peer_generation_key)
) STRICT;
"""

RELATION_CURSORS_V2 = """
CREATE TABLE relation_cursors (
 cursor_id TEXT PRIMARY KEY, cursor_order INTEGER NOT NULL UNIQUE CHECK (cursor_order >= 0),
 trigger_generation_key INTEGER NOT NULL REFERENCES relation_generation_keys(generation_key),
 peer_generation_key INTEGER NOT NULL REFERENCES relation_generation_keys(generation_key),
 graph_revision INTEGER NOT NULL, catalog_epoch INTEGER NOT NULL, canonical_order_epoch INTEGER NOT NULL,
 current_shard INTEGER NOT NULL CHECK (current_shard >= 0), peer_shard INTEGER NOT NULL CHECK (peer_shard >= 0),
 scout_index INTEGER NOT NULL CHECK (scout_index >= 0),
 cursor_state TEXT NOT NULL CHECK (cursor_state IN ('frontier','residual')), updated_at TEXT NOT NULL,
 semantic_input_epoch INTEGER NOT NULL CHECK (semantic_input_epoch >= 0),
 UNIQUE (trigger_generation_key,peer_generation_key,graph_revision,catalog_epoch,
         canonical_order_epoch,semantic_input_epoch,cursor_state),
 CHECK (trigger_generation_key <> peer_generation_key)
) STRICT;
"""

RELATION_COVERAGE_V3 = """
CREATE TABLE relation_coverage (
 trigger_generation_key INTEGER NOT NULL REFERENCES relation_generation_keys(generation_key),
 peer_generation_key INTEGER NOT NULL REFERENCES relation_generation_keys(generation_key),
 graph_revision INTEGER NOT NULL, catalog_epoch INTEGER NOT NULL, canonical_order_epoch INTEGER NOT NULL,
 coverage_order INTEGER NOT NULL UNIQUE CHECK (coverage_order >= 0),
 terminal_state TEXT NOT NULL CHECK (terminal_state IN ('complete','ineligible','superseded')),
 completed_at TEXT NOT NULL, semantic_input_epoch INTEGER NOT NULL CHECK (semantic_input_epoch >= 0),
 relation_input_epoch INTEGER NOT NULL CHECK (relation_input_epoch >= 0),
 relation_universe_digest BLOB NOT NULL
  CHECK (typeof(relation_universe_digest)='blob' AND length(relation_universe_digest)=32),
 PRIMARY KEY (trigger_generation_key,peer_generation_key,relation_input_epoch),
 CHECK (trigger_generation_key <> peer_generation_key)
) STRICT;
"""

RELATION_CURSORS_V3 = """
CREATE TABLE relation_cursors (
 cursor_id TEXT PRIMARY KEY, cursor_order INTEGER NOT NULL UNIQUE CHECK (cursor_order >= 0),
 trigger_generation_key INTEGER NOT NULL REFERENCES relation_generation_keys(generation_key),
 peer_generation_key INTEGER NOT NULL REFERENCES relation_generation_keys(generation_key),
 graph_revision INTEGER NOT NULL, catalog_epoch INTEGER NOT NULL, canonical_order_epoch INTEGER NOT NULL,
 current_shard INTEGER NOT NULL CHECK (current_shard >= 0), peer_shard INTEGER NOT NULL CHECK (peer_shard >= 0),
 scout_index INTEGER NOT NULL CHECK (scout_index >= 0),
 cursor_state TEXT NOT NULL CHECK (cursor_state IN ('frontier','residual')), updated_at TEXT NOT NULL,
 semantic_input_epoch INTEGER NOT NULL CHECK (semantic_input_epoch >= 0),
 relation_input_epoch INTEGER NOT NULL CHECK (relation_input_epoch >= 0),
 relation_universe_digest BLOB NOT NULL
  CHECK (typeof(relation_universe_digest)='blob' AND length(relation_universe_digest)=32),
 UNIQUE (trigger_generation_key,peer_generation_key,relation_input_epoch,cursor_state),
 CHECK (trigger_generation_key <> peer_generation_key)
) STRICT;
"""

RELATION_EPOCH_QUEUE_V2 = """
CREATE TABLE IF NOT EXISTS relation_epoch_queue (
 semantic_input_epoch INTEGER PRIMARY KEY CHECK (semantic_input_epoch >= 0),
 graph_revision INTEGER NOT NULL CHECK (graph_revision >= 0), catalog_epoch INTEGER NOT NULL CHECK (catalog_epoch >= 0),
 canonical_order_epoch INTEGER NOT NULL CHECK (canonical_order_epoch >= 1),
 queue_order INTEGER NOT NULL UNIQUE CHECK (queue_order >= 0),
 status TEXT NOT NULL CHECK (status IN ('pending','leased','retryable','committed','superseded')),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
) STRICT;
"""

RELATION_EPOCH_QUEUE_V3 = """
CREATE TABLE relation_epoch_queue (
 relation_input_epoch INTEGER PRIMARY KEY CHECK (relation_input_epoch >= 0),
 relation_universe_digest TEXT NOT NULL CHECK (length(relation_universe_digest) = 64),
 semantic_input_epoch INTEGER NOT NULL CHECK (semantic_input_epoch >= 0),
 graph_revision INTEGER NOT NULL CHECK (graph_revision >= 0), catalog_epoch INTEGER NOT NULL CHECK (catalog_epoch >= 0),
 canonical_order_epoch INTEGER NOT NULL CHECK (canonical_order_epoch >= 1),
 queue_order INTEGER NOT NULL UNIQUE CHECK (queue_order >= 0),
 status TEXT NOT NULL CHECK (status IN ('pending','leased','retryable','committed','superseded')),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
) STRICT;
"""

RELATION_CHECKPOINTS_V4 = """
CREATE TABLE IF NOT EXISTS relation_checkpoint_commits (
 commit_id TEXT PRIMARY KEY CHECK(length(commit_id)=64), job_id TEXT NOT NULL,
 relation_input_epoch INTEGER NOT NULL CHECK(relation_input_epoch>=0),
 relation_universe_digest BLOB NOT NULL CHECK(typeof(relation_universe_digest)='blob' AND length(relation_universe_digest)=32),
 authority_digest BLOB NOT NULL CHECK(typeof(authority_digest)='blob' AND length(authority_digest)=32),
 semantic_digest BLOB NOT NULL CHECK(typeof(semantic_digest)='blob' AND length(semantic_digest)=32),
 checkpoint_count INTEGER NOT NULL CHECK(checkpoint_count>0), committing_claim_id TEXT NOT NULL,
 lease_snapshot TEXT NOT NULL, committed_at TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS relation_child_checkpoints (
 checkpoint_id TEXT PRIMARY KEY CHECK(length(checkpoint_id)=64), identity_version INTEGER NOT NULL CHECK(identity_version=1),
 job_id TEXT NOT NULL, phase TEXT NOT NULL, peer_identity TEXT NOT NULL, cursor_identity TEXT NOT NULL,
 call_ordinal INTEGER NOT NULL CHECK(call_ordinal>=0), relation_input_epoch INTEGER NOT NULL CHECK(relation_input_epoch>=0),
 relation_universe_digest BLOB NOT NULL CHECK(typeof(relation_universe_digest)='blob' AND length(relation_universe_digest)=32),
 authority_digest BLOB NOT NULL CHECK(typeof(authority_digest)='blob' AND length(authority_digest)=32),
 runtime_digest BLOB NOT NULL CHECK(typeof(runtime_digest)='blob' AND length(runtime_digest)=32),
 kernel_digest BLOB NOT NULL CHECK(typeof(kernel_digest)='blob' AND length(kernel_digest)=32),
 validator_digest BLOB NOT NULL CHECK(typeof(validator_digest)='blob' AND length(validator_digest)=32),
 spec_digest BLOB NOT NULL CHECK(typeof(spec_digest)='blob' AND length(spec_digest)=32),
 system_prompt_digest BLOB NOT NULL CHECK(typeof(system_prompt_digest)='blob' AND length(system_prompt_digest)=32),
 system_prompt_length INTEGER NOT NULL CHECK(system_prompt_length>=0),
 prompt_digest BLOB NOT NULL CHECK(typeof(prompt_digest)='blob' AND length(prompt_digest)=32),
 prompt_length INTEGER NOT NULL CHECK(prompt_length>=0),
 schema_digest BLOB NOT NULL CHECK(typeof(schema_digest)='blob' AND length(schema_digest)=32),
 schema_length INTEGER NOT NULL CHECK(schema_length>=0), image_digests_json TEXT NOT NULL
  CHECK(json_valid(image_digests_json) AND json_type(image_digests_json)='array'),
 result_digest BLOB NOT NULL CHECK(typeof(result_digest)='blob' AND length(result_digest)=32),
 result_bytes BLOB NOT NULL CHECK(typeof(result_bytes)='blob' AND length(result_bytes)<=262144),
 result_length INTEGER NOT NULL CHECK(result_length=length(result_bytes) AND result_length<=262144),
 idempotency_key TEXT NOT NULL UNIQUE CHECK(length(idempotency_key)=128), acknowledging_claim_id TEXT NOT NULL,
 lease_snapshot TEXT NOT NULL, acknowledged_at TEXT NOT NULL, consumed INTEGER NOT NULL DEFAULT 0 CHECK(consumed IN (0,1)),
 consumed_by TEXT REFERENCES relation_checkpoint_commits(commit_id), consumed_at TEXT,
 CHECK((consumed=0 AND consumed_by IS NULL AND consumed_at IS NULL) OR
       (consumed=1 AND consumed_by IS NOT NULL AND consumed_at IS NOT NULL))
) STRICT;
CREATE INDEX IF NOT EXISTS relation_child_checkpoints_job_calls
 ON relation_child_checkpoints(job_id,phase,call_ordinal);
"""

RELATION_IDENTITY_TABLES_V5 = (
    "CREATE TABLE relation_identity_state (identity_id INTEGER PRIMARY KEY CHECK(identity_id=1),"
    "digest_version INTEGER NOT NULL CHECK(digest_version>=1),node_count INTEGER NOT NULL CHECK(node_count>=0),"
    "node_accumulator BLOB NOT NULL CHECK(typeof(node_accumulator)='blob' AND length(node_accumulator)=32)) STRICT",
    "CREATE TABLE relation_node_identity (node_id TEXT PRIMARY KEY,contribution_digest BLOB NOT NULL "
    "CHECK(typeof(contribution_digest)='blob' AND length(contribution_digest)=32)) STRICT",
    "CREATE TABLE relation_identity_dirty (node_id TEXT PRIMARY KEY) STRICT",
)

RELATION_IDENTITY_TRIGGERS_V5 = (
    "CREATE TRIGGER relation_identity_nodes_insert AFTER INSERT ON nodes BEGIN "
    "INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING; END",
    "CREATE TRIGGER relation_identity_nodes_update AFTER UPDATE OF node_id,label,kind,summary,updated_at ON nodes "
    "BEGIN INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING; "
    "INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING; END",
    "CREATE TRIGGER relation_identity_nodes_delete AFTER DELETE ON nodes BEGIN "
    "INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING; END",
    "CREATE TRIGGER relation_identity_aliases_insert AFTER INSERT ON node_aliases BEGIN "
    "INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING; END",
    "CREATE TRIGGER relation_identity_aliases_update AFTER UPDATE ON node_aliases BEGIN "
    "INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING; "
    "INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING; END",
    "CREATE TRIGGER relation_identity_aliases_delete AFTER DELETE ON node_aliases BEGIN "
    "INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING; END",
    "CREATE TRIGGER relation_identity_refs_insert AFTER INSERT ON node_refs BEGIN "
    "INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING; END",
    "CREATE TRIGGER relation_identity_refs_update AFTER UPDATE ON node_refs BEGIN "
    "INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING; "
    "INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING; END",
    "CREATE TRIGGER relation_identity_refs_delete AFTER DELETE ON node_refs BEGIN "
    "INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING; END",
    "CREATE TRIGGER relation_identity_evidence_insert AFTER INSERT ON node_evidence_refs BEGIN "
    "INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING; END",
    "CREATE TRIGGER relation_identity_evidence_update AFTER UPDATE ON node_evidence_refs BEGIN "
    "INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING; "
    "INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING; END",
    "CREATE TRIGGER relation_identity_evidence_delete AFTER DELETE ON node_evidence_refs BEGIN "
    "INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING; END",
    "CREATE TRIGGER relation_identity_catalog_update AFTER UPDATE OF studied,archived,source_fingerprint,"
    "artifact_generation ON catalog_aliases WHEN OLD.studied IS NOT NEW.studied OR "
    "OLD.archived IS NOT NEW.archived OR OLD.source_fingerprint IS NOT NEW.source_fingerprint OR "
    "OLD.artifact_generation IS NOT NEW.artifact_generation BEGIN INSERT INTO relation_identity_dirty "
    "SELECT node_id FROM node_refs WHERE source_id=OLD.source_id AND true ON CONFLICT(node_id) DO NOTHING; "
    "INSERT INTO relation_identity_dirty SELECT node_id FROM node_refs WHERE source_id=NEW.source_id AND true "
    "ON CONFLICT(node_id) DO NOTHING; END",
)


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}


def _schema_version(connection: sqlite3.Connection) -> str:
    row = connection.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()
    return str(row[0]) if row is not None else ""


def require_supported_history_schema(connection: sqlite3.Connection) -> str:
    version = _schema_version(connection)
    if version not in {"", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", SQLITE_SCHEMA_VERSION}:
        raise sqlite3.DatabaseError("history_schema_version_unsupported")
    return version


def _add_semantic_epoch(connection: sqlite3.Connection) -> None:
    connection.execute(
        "ALTER TABLE revisions ADD COLUMN semantic_input_epoch INTEGER NOT NULL DEFAULT 0 "
        "CHECK (semantic_input_epoch >= 0)"
    )
    connection.execute(
        "ALTER TABLE projection_metadata ADD COLUMN semantic_input_epoch INTEGER NOT NULL DEFAULT 0 "
        "CHECK (semantic_input_epoch >= 0)"
    )
    connection.execute("ALTER TABLE relation_coverage RENAME TO relation_coverage_v1")
    connection.execute(RELATION_COVERAGE_V2)
    connection.execute(
        "INSERT INTO relation_coverage SELECT trigger_generation_key,peer_generation_key,graph_revision,"
        "catalog_epoch,canonical_order_epoch,coverage_order,terminal_state,completed_at,0 FROM relation_coverage_v1"
    )
    connection.execute("DROP TABLE relation_coverage_v1")
    connection.execute("ALTER TABLE relation_cursors RENAME TO relation_cursors_v1")
    connection.execute(RELATION_CURSORS_V2)
    connection.execute(
        "INSERT INTO relation_cursors SELECT cursor_id,cursor_order,trigger_generation_key,peer_generation_key,"
        "graph_revision,catalog_epoch,canonical_order_epoch,current_shard,peer_shard,scout_index,cursor_state,"
        "updated_at,0 FROM relation_cursors_v1"
    )
    connection.execute("DROP TABLE relation_cursors_v1")
    connection.execute(RELATION_EPOCH_QUEUE_V2)


def _add_relation_epoch(connection: sqlite3.Connection) -> None:
    connection.execute(
        "ALTER TABLE revisions ADD COLUMN relation_input_epoch INTEGER NOT NULL DEFAULT 0 "
        "CHECK (relation_input_epoch >= 0)"
    )
    connection.execute(
        "ALTER TABLE revisions ADD COLUMN relation_universe_digest TEXT NOT NULL DEFAULT '' "
        "CHECK (relation_universe_digest='' OR length(relation_universe_digest)=64)"
    )
    row = connection.execute("SELECT semantic_input_epoch FROM revisions WHERE revision_id=1").fetchone()
    digest, current_epoch = "0" * 64, 0
    if row is not None:
        from paper_agent.history_relation_input_epoch import relation_universe_digest

        current_epoch = int(row[0])
        digest = relation_universe_digest(connection)
        connection.execute(
            "UPDATE revisions SET relation_input_epoch=?,relation_universe_digest=? WHERE revision_id=1",
            (current_epoch, digest),
        )
    connection.execute("ALTER TABLE relation_coverage RENAME TO relation_coverage_v2")
    connection.execute(RELATION_COVERAGE_V3)
    connection.execute(
        "INSERT INTO relation_coverage SELECT trigger_generation_key,peer_generation_key,graph_revision,"
        "catalog_epoch,canonical_order_epoch,coverage_order,terminal_state,completed_at,semantic_input_epoch,"
        "semantic_input_epoch,? FROM relation_coverage_v2",
        (bytes.fromhex(digest),),
    )
    connection.execute("DROP TABLE relation_coverage_v2")
    connection.execute("ALTER TABLE relation_cursors RENAME TO relation_cursors_v2")
    connection.execute(RELATION_CURSORS_V3)
    # V2 cursor ids do not contain the V3 universe digest; restart them cleanly.
    connection.execute("DROP TABLE relation_cursors_v2")
    connection.execute("ALTER TABLE relation_epoch_queue RENAME TO relation_epoch_queue_v2")
    connection.execute(RELATION_EPOCH_QUEUE_V3)
    connection.execute(
        "INSERT INTO relation_epoch_queue SELECT semantic_input_epoch,?,semantic_input_epoch,graph_revision,"
        "catalog_epoch,canonical_order_epoch,queue_order,status,created_at,updated_at FROM relation_epoch_queue_v2",
        (digest,),
    )
    connection.execute("DROP TABLE relation_epoch_queue_v2")


def _add_relation_checkpoints(connection: sqlite3.Connection) -> None:
    for statement in RELATION_CHECKPOINTS_V4.split(";"):
        if statement.strip():
            connection.execute(statement)


def _add_relation_identity_cache(connection: sqlite3.Connection) -> None:
    connection.execute("CREATE INDEX IF NOT EXISTS node_refs_source_identity ON node_refs(source_id)")
    for statement in (*RELATION_IDENTITY_TABLES_V5, *RELATION_IDENTITY_TRIGGERS_V5):
        connection.execute(statement)
    connection.execute(
        "INSERT INTO relation_identity_state VALUES(1,2,0,?)",
        (bytes(32),),
    )
    connection.execute("INSERT INTO relation_identity_dirty SELECT node_id FROM nodes")


def _add_relation_trigger_scope(connection: sqlite3.Connection) -> None:
    connection.execute(
        "ALTER TABLE relation_epoch_queue ADD COLUMN trigger_fingerprints_json TEXT "
        "CHECK (trigger_fingerprints_json IS NULL OR (json_valid(trigger_fingerprints_json) "
        "AND json_type(trigger_fingerprints_json)='array'))"
    )


def _add_relation_progress_carry(connection: sqlite3.Connection) -> None:
    connection.execute(
        "ALTER TABLE relation_epoch_queue ADD COLUMN carry_relation_progress "
        "INTEGER NOT NULL DEFAULT 0 CHECK (carry_relation_progress IN (0,1))"
    )


def _archive_legacy_non_pdf_sources(connection: sqlite3.Connection) -> None:
    changed = connection.execute(
        "UPDATE catalog_aliases SET archived=1 WHERE source_type<>'pdf' AND archived=0"
    ).rowcount
    row = connection.execute(
        "SELECT graph_revision FROM revisions WHERE revision_id=1"
    ).fetchone()
    if not changed or row is None:
        return
    from paper_agent.history_semantic_epoch import commit_semantic_change

    commit_semantic_change(
        connection,
        min(2_147_483_647, int(row[0]) + 1),
        relation_inputs_changed=False,
    )


def _add_source_coverage(connection: sqlite3.Connection) -> None:
    connection.execute(SOURCE_COVERAGE_V9)
    connection.execute(SOURCE_GENERATION_STAGING_V9)


def _add_source_coverage_dispositions(connection: sqlite3.Connection) -> None:
    connection.execute(SOURCE_COVERAGE_DISPOSITIONS_V10)
    # V9 retained only aggregate counts. Restart private staging so V10 never
    # presents an unauditable aggregate as exact whole-document coverage.
    connection.execute("DELETE FROM source_generation_staging")
    connection.execute("DELETE FROM source_coverage")


def migrate_history_schema(connection: sqlite3.Connection) -> None:
    require_supported_history_schema(connection)
    current = _schema_version(connection)
    checkpoint_tables = {
        str(row[0]) for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
            "('relation_checkpoint_commits','relation_child_checkpoints')"
        )
    }
    expected_checkpoint_tables = {"relation_checkpoint_commits", "relation_child_checkpoints"}
    identity_tables = {
        str(row[0]) for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
            "('relation_identity_state','relation_node_identity','relation_identity_dirty')"
        )
    }
    identity_triggers = {
        str(row[0]) for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'relation_identity_%'"
        )
    }
    if current == SQLITE_SCHEMA_VERSION:
        if checkpoint_tables != expected_checkpoint_tables:
            raise sqlite3.DatabaseError("history_checkpoint_schema_incomplete")
        if identity_tables != RELATION_IDENTITY_TABLES or identity_triggers != RELATION_IDENTITY_TRIGGERS:
            raise sqlite3.DatabaseError("history_relation_identity_schema_incomplete")
        if "trigger_fingerprints_json" not in _columns(connection, "relation_epoch_queue"):
            raise sqlite3.DatabaseError("history_relation_trigger_schema_incomplete")
        if "carry_relation_progress" not in _columns(connection, "relation_epoch_queue"):
            raise sqlite3.DatabaseError("history_relation_progress_schema_incomplete")
        if not _columns(connection, "source_coverage") or not _columns(connection, "source_generation_staging"):
            raise sqlite3.DatabaseError("history_source_coverage_schema_incomplete")
        if not _columns(connection, "source_coverage_dispositions"):
            raise sqlite3.DatabaseError("history_source_coverage_disposition_schema_incomplete")
        if "node_bindings_json" not in _columns(connection, "source_generation_staging"):
            raise sqlite3.DatabaseError("history_staged_binding_schema_incomplete")
        return
    if checkpoint_tables and checkpoint_tables != expected_checkpoint_tables:
        raise sqlite3.DatabaseError("history_checkpoint_schema_incomplete")
    identity_ready = (
        identity_tables == RELATION_IDENTITY_TABLES
        and identity_triggers == RELATION_IDENTITY_TRIGGERS
    )
    if (identity_tables or identity_triggers) and not identity_ready:
        raise sqlite3.DatabaseError("history_relation_identity_schema_incomplete")
    connection.execute("BEGIN IMMEDIATE")
    try:
        if "semantic_input_epoch" not in _columns(connection, "revisions"):
            _add_semantic_epoch(connection)
        if "relation_input_epoch" not in _columns(connection, "revisions"):
            _add_relation_epoch(connection)
        if not checkpoint_tables:
            _add_relation_checkpoints(connection)
        if not identity_ready:
            _add_relation_identity_cache(connection)
        if "trigger_fingerprints_json" not in _columns(connection, "relation_epoch_queue"):
            _add_relation_trigger_scope(connection)
        if "carry_relation_progress" not in _columns(connection, "relation_epoch_queue"):
            _add_relation_progress_carry(connection)
        if not _columns(connection, "source_coverage") and not _columns(connection, "source_generation_staging"):
            _add_source_coverage(connection)
        elif not _columns(connection, "source_coverage") or not _columns(connection, "source_generation_staging"):
            raise sqlite3.DatabaseError("history_source_coverage_schema_incomplete")
        if not _columns(connection, "source_coverage_dispositions"):
            _add_source_coverage_dispositions(connection)
        if "node_bindings_json" not in _columns(connection, "source_generation_staging"):
            connection.execute(
                "ALTER TABLE source_generation_staging ADD COLUMN node_bindings_json TEXT NOT NULL "
                "DEFAULT '{}' CHECK(json_valid(node_bindings_json) AND json_type(node_bindings_json)='object')"
            )
        _archive_legacy_non_pdf_sources(connection)
        if connection.execute("SELECT 1 FROM revisions WHERE revision_id=1").fetchone() is not None:
            from paper_agent.history_relation_input_epoch import refresh_relation_identity

            refresh_relation_identity(connection)
        connection.execute(
            "INSERT INTO schema_meta(key,value) VALUES('schema_version',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (SQLITE_SCHEMA_VERSION,),
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise


__all__ = ["SQLITE_SCHEMA_VERSION", "migrate_history_schema", "require_supported_history_schema"]
