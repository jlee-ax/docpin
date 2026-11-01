PRAGMA foreign_keys = ON;

CREATE TABLE schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;

CREATE TABLE canonical_sources (
    canonical_key TEXT PRIMARY KEY,
    source_fingerprint TEXT NOT NULL
) STRICT;

CREATE TABLE catalog_aliases (
    source_id TEXT PRIMARY KEY,
    canonical_key TEXT NOT NULL REFERENCES canonical_sources(canonical_key),
    alias_order INTEGER NOT NULL UNIQUE CHECK (alias_order >= 0),
    source_type TEXT NOT NULL CHECK (source_type IN ('pdf', 'html')),
    name TEXT NOT NULL,
    file_name TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_url_redacted INTEGER NOT NULL CHECK (source_url_redacted IN (0, 1)),
    archived INTEGER NOT NULL CHECK (archived IN (0, 1)),
    studied INTEGER NOT NULL CHECK (studied IN (0, 1)),
    studied_at TEXT NOT NULL,
    source_fingerprint TEXT NOT NULL,
    artifact_generation TEXT NOT NULL,
    paper_agent_json TEXT NOT NULL CHECK (json_valid(paper_agent_json)),
    updated_at TEXT NOT NULL
) STRICT;

CREATE TABLE source_generations (
    source_id TEXT NOT NULL REFERENCES catalog_aliases(source_id) ON DELETE CASCADE,
    generation TEXT NOT NULL,
    generation_order INTEGER NOT NULL CHECK (generation_order >= 0),
    source_fingerprint TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (source_id, generation),
    UNIQUE (source_id, generation_order),
    UNIQUE (source_id, generation, source_fingerprint)
) STRICT;

CREATE TABLE source_coverage (
    source_id TEXT NOT NULL,
    generation TEXT NOT NULL,
    plan_digest TEXT NOT NULL CHECK (length(plan_digest) = 64),
    total_units INTEGER NOT NULL CHECK (total_units >= 0),
    completed_units INTEGER NOT NULL CHECK (completed_units >= 0 AND completed_units <= total_units),
    represented_evidence INTEGER NOT NULL CHECK (represented_evidence >= 0),
    redundant_evidence INTEGER NOT NULL CHECK (redundant_evidence >= 0),
    irrelevant_evidence INTEGER NOT NULL CHECK (irrelevant_evidence >= 0),
    unresolved_evidence INTEGER NOT NULL CHECK (unresolved_evidence >= 0),
    status TEXT NOT NULL CHECK (status IN ('pending', 'complete', 'incomplete', 'superseded')),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (source_id, generation),
    FOREIGN KEY (source_id, generation) REFERENCES source_generations(source_id, generation) ON DELETE CASCADE
) STRICT;

CREATE TABLE source_coverage_dispositions (
    source_id TEXT NOT NULL,
    generation TEXT NOT NULL,
    plan_digest TEXT NOT NULL CHECK (length(plan_digest) = 64),
    unit_index INTEGER NOT NULL CHECK (unit_index >= 0),
    evidence_index INTEGER NOT NULL CHECK (evidence_index >= 0),
    evidence_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('represented', 'redundant', 'irrelevant', 'unresolved')),
    review_issue TEXT NOT NULL CHECK (
        review_issue IN (
            'none', 'wrong_state', 'unsupported', 'ambiguous', 'graph_rejected', 'interaction_resolved'
        )
    ),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (source_id, generation, evidence_id),
    UNIQUE (source_id, generation, unit_index, evidence_index),
    FOREIGN KEY (source_id, generation) REFERENCES source_generations(source_id, generation) ON DELETE CASCADE
) STRICT;

CREATE TABLE source_generation_staging (
    source_id TEXT NOT NULL,
    generation TEXT NOT NULL,
    patch_order INTEGER NOT NULL CHECK (patch_order >= 0),
    operation_id TEXT NOT NULL UNIQUE,
    patch_json TEXT NOT NULL CHECK (json_valid(patch_json) AND json_type(patch_json) = 'object'),
    created_at TEXT NOT NULL,
    node_bindings_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(node_bindings_json) AND json_type(node_bindings_json) = 'object'),
    PRIMARY KEY (source_id, generation, patch_order),
    FOREIGN KEY (source_id, generation) REFERENCES source_generations(source_id, generation) ON DELETE CASCADE
) STRICT;

CREATE TABLE revisions (
    revision_id INTEGER PRIMARY KEY,
    graph_revision INTEGER NOT NULL UNIQUE CHECK (graph_revision >= 0),
    catalog_epoch INTEGER NOT NULL CHECK (catalog_epoch >= 0),
    canonical_order_epoch INTEGER NOT NULL CHECK (canonical_order_epoch >= 1),
    committed_at TEXT NOT NULL,
    semantic_input_epoch INTEGER NOT NULL DEFAULT 0 CHECK (semantic_input_epoch >= 0),
    relation_input_epoch INTEGER NOT NULL DEFAULT 0 CHECK (relation_input_epoch >= 0),
    relation_universe_digest TEXT NOT NULL DEFAULT ''
        CHECK (relation_universe_digest = '' OR length(relation_universe_digest) = 64)
) STRICT;

CREATE TABLE nodes (
    node_id TEXT PRIMARY KEY,
    node_order INTEGER NOT NULL UNIQUE CHECK (node_order >= 0),
    label TEXT NOT NULL,
    kind TEXT NOT NULL,
    summary TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;

CREATE TABLE node_aliases (
    node_id TEXT NOT NULL REFERENCES nodes(node_id) ON DELETE CASCADE,
    alias_order INTEGER NOT NULL CHECK (alias_order >= 0),
    alias TEXT NOT NULL,
    PRIMARY KEY (node_id, alias_order),
    UNIQUE (node_id, alias)
) STRICT;

CREATE TABLE node_refs (
    node_id TEXT NOT NULL REFERENCES nodes(node_id) ON DELETE CASCADE,
    ref_order INTEGER NOT NULL CHECK (ref_order >= 0),
    source_id TEXT NOT NULL,
    generation TEXT NOT NULL,
    PRIMARY KEY (node_id, ref_order),
    UNIQUE (node_id, source_id),
    FOREIGN KEY (source_id, generation) REFERENCES source_generations(source_id, generation)
) STRICT;

CREATE TABLE node_evidence_refs (
    node_id TEXT NOT NULL,
    ref_order INTEGER NOT NULL,
    evidence_order INTEGER NOT NULL CHECK (evidence_order >= 0),
    evidence_id TEXT NOT NULL,
    PRIMARY KEY (node_id, ref_order, evidence_order),
    UNIQUE (node_id, ref_order, evidence_id),
    FOREIGN KEY (node_id, ref_order) REFERENCES node_refs(node_id, ref_order) ON DELETE CASCADE
) STRICT;

CREATE INDEX node_refs_source_identity ON node_refs(source_id);

CREATE TABLE edges (
    edge_id TEXT PRIMARY KEY,
    edge_order INTEGER NOT NULL UNIQUE CHECK (edge_order >= 0),
    source_node_id TEXT NOT NULL REFERENCES nodes(node_id),
    target_node_id TEXT NOT NULL REFERENCES nodes(node_id),
    relation TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('supported', 'contested')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    revision_id INTEGER NOT NULL REFERENCES revisions(revision_id),
    CHECK (source_node_id <> target_node_id)
) STRICT;

CREATE TABLE edge_refs (
    edge_id TEXT NOT NULL REFERENCES edges(edge_id) ON DELETE CASCADE,
    ref_order INTEGER NOT NULL CHECK (ref_order >= 0),
    source_id TEXT NOT NULL,
    generation TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('supported', 'contested')),
    PRIMARY KEY (edge_id, ref_order),
    UNIQUE (edge_id, source_id),
    FOREIGN KEY (source_id, generation) REFERENCES source_generations(source_id, generation)
) STRICT;

CREATE TABLE edge_evidence_refs (
    edge_id TEXT NOT NULL,
    ref_order INTEGER NOT NULL,
    evidence_order INTEGER NOT NULL CHECK (evidence_order >= 0),
    evidence_id TEXT NOT NULL,
    PRIMARY KEY (edge_id, ref_order, evidence_order),
    UNIQUE (edge_id, ref_order, evidence_id),
    FOREIGN KEY (edge_id, ref_order) REFERENCES edge_refs(edge_id, ref_order) ON DELETE CASCADE
) STRICT;

CREATE TABLE operations (
    operation_id TEXT PRIMARY KEY,
    operation_order INTEGER NOT NULL UNIQUE CHECK (operation_order >= 0),
    updated_at TEXT NOT NULL
) STRICT;

CREATE TABLE relation_generation_keys (
    generation_key INTEGER PRIMARY KEY CHECK (generation_key >= 0),
    source_id TEXT NOT NULL,
    generation TEXT NOT NULL,
    source_fingerprint TEXT NOT NULL,
    UNIQUE (source_id, generation, source_fingerprint),
    FOREIGN KEY (source_id, generation, source_fingerprint)
        REFERENCES source_generations(source_id, generation, source_fingerprint)
) STRICT;

CREATE TABLE relation_coverage (
    trigger_generation_key INTEGER NOT NULL REFERENCES relation_generation_keys(generation_key),
    peer_generation_key INTEGER NOT NULL REFERENCES relation_generation_keys(generation_key),
    graph_revision INTEGER NOT NULL,
    catalog_epoch INTEGER NOT NULL,
    canonical_order_epoch INTEGER NOT NULL,
    coverage_order INTEGER NOT NULL UNIQUE CHECK (coverage_order >= 0),
    terminal_state TEXT NOT NULL CHECK (terminal_state IN ('complete', 'ineligible', 'superseded')),
    completed_at TEXT NOT NULL,
    semantic_input_epoch INTEGER NOT NULL CHECK (semantic_input_epoch >= 0),
    relation_input_epoch INTEGER NOT NULL CHECK (relation_input_epoch >= 0),
    relation_universe_digest BLOB NOT NULL
        CHECK (typeof(relation_universe_digest) = 'blob' AND length(relation_universe_digest) = 32),
    PRIMARY KEY (
        trigger_generation_key, peer_generation_key,
        relation_input_epoch
    ),
    CHECK (trigger_generation_key <> peer_generation_key)
) STRICT;

CREATE TABLE relation_cursors (
    cursor_id TEXT PRIMARY KEY,
    cursor_order INTEGER NOT NULL UNIQUE CHECK (cursor_order >= 0),
    trigger_generation_key INTEGER NOT NULL REFERENCES relation_generation_keys(generation_key),
    peer_generation_key INTEGER NOT NULL REFERENCES relation_generation_keys(generation_key),
    graph_revision INTEGER NOT NULL,
    catalog_epoch INTEGER NOT NULL,
    canonical_order_epoch INTEGER NOT NULL,
    current_shard INTEGER NOT NULL CHECK (current_shard >= 0),
    peer_shard INTEGER NOT NULL CHECK (peer_shard >= 0),
    scout_index INTEGER NOT NULL CHECK (scout_index >= 0),
    cursor_state TEXT NOT NULL CHECK (cursor_state IN ('frontier', 'residual')),
    updated_at TEXT NOT NULL,
    semantic_input_epoch INTEGER NOT NULL CHECK (semantic_input_epoch >= 0),
    relation_input_epoch INTEGER NOT NULL CHECK (relation_input_epoch >= 0),
    relation_universe_digest BLOB NOT NULL
        CHECK (typeof(relation_universe_digest) = 'blob' AND length(relation_universe_digest) = 32),
    UNIQUE (
        trigger_generation_key, peer_generation_key,
        relation_input_epoch, cursor_state
    ),
    CHECK (trigger_generation_key <> peer_generation_key)
) STRICT;

CREATE TABLE projection_metadata (
    projection_id INTEGER PRIMARY KEY CHECK (projection_id = 1),
    canonical_revision INTEGER NOT NULL CHECK (canonical_revision >= 0),
    catalog_epoch INTEGER NOT NULL CHECK (catalog_epoch >= 0),
    projection_revision INTEGER NOT NULL CHECK (projection_revision >= 0),
    status TEXT NOT NULL CHECK (status IN ('pending', 'ready', 'failed')),
    updated_at TEXT NOT NULL,
    semantic_input_epoch INTEGER NOT NULL DEFAULT 0 CHECK (semantic_input_epoch >= 0)
) STRICT;

CREATE TABLE relation_epoch_queue (
    relation_input_epoch INTEGER PRIMARY KEY CHECK (relation_input_epoch >= 0),
    relation_universe_digest TEXT NOT NULL CHECK (length(relation_universe_digest) = 64),
    semantic_input_epoch INTEGER NOT NULL CHECK (semantic_input_epoch >= 0),
    graph_revision INTEGER NOT NULL CHECK (graph_revision >= 0),
    catalog_epoch INTEGER NOT NULL CHECK (catalog_epoch >= 0),
    canonical_order_epoch INTEGER NOT NULL CHECK (canonical_order_epoch >= 1),
    queue_order INTEGER NOT NULL UNIQUE CHECK (queue_order >= 0),
    status TEXT NOT NULL CHECK (status IN ('pending', 'leased', 'retryable', 'committed', 'superseded')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    trigger_fingerprints_json TEXT
        CHECK (
            trigger_fingerprints_json IS NULL OR (
                json_valid(trigger_fingerprints_json)
                AND json_type(trigger_fingerprints_json) = 'array'
            )
        ),
    carry_relation_progress INTEGER NOT NULL DEFAULT 0
        CHECK (carry_relation_progress IN (0, 1))
) STRICT;

CREATE TABLE relation_checkpoint_commits (
    commit_id TEXT PRIMARY KEY CHECK (length(commit_id) = 64),
    job_id TEXT NOT NULL,
    relation_input_epoch INTEGER NOT NULL CHECK (relation_input_epoch >= 0),
    relation_universe_digest BLOB NOT NULL
        CHECK (typeof(relation_universe_digest) = 'blob' AND length(relation_universe_digest) = 32),
    authority_digest BLOB NOT NULL
        CHECK (typeof(authority_digest) = 'blob' AND length(authority_digest) = 32),
    semantic_digest BLOB NOT NULL
        CHECK (typeof(semantic_digest) = 'blob' AND length(semantic_digest) = 32),
    checkpoint_count INTEGER NOT NULL CHECK (checkpoint_count > 0),
    committing_claim_id TEXT NOT NULL,
    lease_snapshot TEXT NOT NULL,
    committed_at TEXT NOT NULL
) STRICT;

CREATE TABLE relation_child_checkpoints (
    checkpoint_id TEXT PRIMARY KEY CHECK (length(checkpoint_id) = 64),
    identity_version INTEGER NOT NULL CHECK (identity_version = 1),
    job_id TEXT NOT NULL,
    phase TEXT NOT NULL,
    peer_identity TEXT NOT NULL,
    cursor_identity TEXT NOT NULL,
    call_ordinal INTEGER NOT NULL CHECK (call_ordinal >= 0),
    relation_input_epoch INTEGER NOT NULL CHECK (relation_input_epoch >= 0),
    relation_universe_digest BLOB NOT NULL
        CHECK (typeof(relation_universe_digest) = 'blob' AND length(relation_universe_digest) = 32),
    authority_digest BLOB NOT NULL
        CHECK (typeof(authority_digest) = 'blob' AND length(authority_digest) = 32),
    runtime_digest BLOB NOT NULL
        CHECK (typeof(runtime_digest) = 'blob' AND length(runtime_digest) = 32),
    kernel_digest BLOB NOT NULL
        CHECK (typeof(kernel_digest) = 'blob' AND length(kernel_digest) = 32),
    validator_digest BLOB NOT NULL
        CHECK (typeof(validator_digest) = 'blob' AND length(validator_digest) = 32),
    spec_digest BLOB NOT NULL
        CHECK (typeof(spec_digest) = 'blob' AND length(spec_digest) = 32),
    system_prompt_digest BLOB NOT NULL
        CHECK (typeof(system_prompt_digest) = 'blob' AND length(system_prompt_digest) = 32),
    system_prompt_length INTEGER NOT NULL CHECK (system_prompt_length >= 0),
    prompt_digest BLOB NOT NULL
        CHECK (typeof(prompt_digest) = 'blob' AND length(prompt_digest) = 32),
    prompt_length INTEGER NOT NULL CHECK (prompt_length >= 0),
    schema_digest BLOB NOT NULL
        CHECK (typeof(schema_digest) = 'blob' AND length(schema_digest) = 32),
    schema_length INTEGER NOT NULL CHECK (schema_length >= 0),
    image_digests_json TEXT NOT NULL
        CHECK (json_valid(image_digests_json) AND json_type(image_digests_json) = 'array'),
    result_digest BLOB NOT NULL
        CHECK (typeof(result_digest) = 'blob' AND length(result_digest) = 32),
    result_bytes BLOB NOT NULL
        CHECK (typeof(result_bytes) = 'blob' AND length(result_bytes) <= 262144),
    result_length INTEGER NOT NULL
        CHECK (result_length = length(result_bytes) AND result_length <= 262144),
    idempotency_key TEXT NOT NULL UNIQUE CHECK (length(idempotency_key) = 128),
    acknowledging_claim_id TEXT NOT NULL,
    lease_snapshot TEXT NOT NULL,
    acknowledged_at TEXT NOT NULL,
    consumed INTEGER NOT NULL DEFAULT 0 CHECK (consumed IN (0, 1)),
    consumed_by TEXT REFERENCES relation_checkpoint_commits(commit_id),
    consumed_at TEXT,
    CHECK (
        (consumed = 0 AND consumed_by IS NULL AND consumed_at IS NULL)
        OR (consumed = 1 AND consumed_by IS NOT NULL AND consumed_at IS NOT NULL)
    )
) STRICT;

CREATE INDEX relation_child_checkpoints_job_calls
    ON relation_child_checkpoints(job_id, phase, call_ordinal);

CREATE TABLE relation_identity_state (
    identity_id INTEGER PRIMARY KEY CHECK (identity_id = 1),
    digest_version INTEGER NOT NULL CHECK (digest_version >= 1),
    node_count INTEGER NOT NULL CHECK (node_count >= 0),
    node_accumulator BLOB NOT NULL
        CHECK (typeof(node_accumulator) = 'blob' AND length(node_accumulator) = 32)
) STRICT;

CREATE TABLE relation_node_identity (
    node_id TEXT PRIMARY KEY,
    contribution_digest BLOB NOT NULL
        CHECK (typeof(contribution_digest) = 'blob' AND length(contribution_digest) = 32)
) STRICT;

CREATE TABLE relation_identity_dirty (
    node_id TEXT PRIMARY KEY
) STRICT;

CREATE TRIGGER relation_identity_nodes_insert AFTER INSERT ON nodes BEGIN
    INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING;
END;
CREATE TRIGGER relation_identity_nodes_update
AFTER UPDATE OF node_id, label, kind, summary, updated_at ON nodes BEGIN
    INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING;
    INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING;
END;
CREATE TRIGGER relation_identity_nodes_delete AFTER DELETE ON nodes BEGIN
    INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING;
END;

CREATE TRIGGER relation_identity_aliases_insert AFTER INSERT ON node_aliases BEGIN
    INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING;
END;
CREATE TRIGGER relation_identity_aliases_update AFTER UPDATE ON node_aliases BEGIN
    INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING;
    INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING;
END;
CREATE TRIGGER relation_identity_aliases_delete AFTER DELETE ON node_aliases BEGIN
    INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING;
END;

CREATE TRIGGER relation_identity_refs_insert AFTER INSERT ON node_refs BEGIN
    INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING;
END;
CREATE TRIGGER relation_identity_refs_update AFTER UPDATE ON node_refs BEGIN
    INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING;
    INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING;
END;
CREATE TRIGGER relation_identity_refs_delete AFTER DELETE ON node_refs BEGIN
    INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING;
END;

CREATE TRIGGER relation_identity_evidence_insert AFTER INSERT ON node_evidence_refs BEGIN
    INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING;
END;
CREATE TRIGGER relation_identity_evidence_update AFTER UPDATE ON node_evidence_refs BEGIN
    INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING;
    INSERT INTO relation_identity_dirty VALUES(NEW.node_id) ON CONFLICT(node_id) DO NOTHING;
END;
CREATE TRIGGER relation_identity_evidence_delete AFTER DELETE ON node_evidence_refs BEGIN
    INSERT INTO relation_identity_dirty VALUES(OLD.node_id) ON CONFLICT(node_id) DO NOTHING;
END;

CREATE TRIGGER relation_identity_catalog_update
AFTER UPDATE OF studied, archived, source_fingerprint, artifact_generation ON catalog_aliases
WHEN OLD.studied IS NOT NEW.studied
  OR OLD.archived IS NOT NEW.archived
  OR OLD.source_fingerprint IS NOT NEW.source_fingerprint
  OR OLD.artifact_generation IS NOT NEW.artifact_generation
BEGIN
    INSERT INTO relation_identity_dirty
        SELECT node_id FROM node_refs WHERE source_id=OLD.source_id AND true
        ON CONFLICT(node_id) DO NOTHING;
    INSERT INTO relation_identity_dirty
        SELECT node_id FROM node_refs WHERE source_id=NEW.source_id AND true
        ON CONFLICT(node_id) DO NOTHING;
END;
