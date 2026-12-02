-- Schema v1. Execute with foreign_keys enabled. No runtime DB is shipped.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY);
INSERT OR IGNORE INTO schema_version VALUES (1);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    external_id TEXT NOT NULL,
    project_id TEXT REFERENCES projects(id),
    title TEXT NOT NULL,
    source_uri TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(provider, external_id)
);
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    chat_id TEXT REFERENCES chats(id),
    uri TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('chat','file','web','note')),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS source_versions (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(id),
    content_hash TEXT NOT NULL,
    content TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    source_updated_at TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(source_id, content_hash)
);
CREATE TRIGGER IF NOT EXISTS source_versions_immutable
BEFORE UPDATE ON source_versions BEGIN
    SELECT RAISE(ABORT, 'Source versions are immutable; insert a new version');
END;
-- A mutable observation pointer keeps A -> B -> A revisions correct while
-- content-addressed versions remain immutable and deduplicated.
CREATE TABLE IF NOT EXISTS source_heads (
    source_id TEXT PRIMARY KEY REFERENCES sources(id),
    source_version_id TEXT NOT NULL REFERENCES source_versions(id),
    observed_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS source_head_version_insert BEFORE INSERT ON source_heads
WHEN NOT EXISTS (SELECT 1 FROM source_versions WHERE id=NEW.source_version_id AND source_id=NEW.source_id)
BEGIN SELECT RAISE(ABORT, 'Source head must belong to its source'); END;
CREATE TRIGGER IF NOT EXISTS source_head_version_update BEFORE UPDATE ON source_heads
WHEN NOT EXISTS (SELECT 1 FROM source_versions WHERE id=NEW.source_version_id AND source_id=NEW.source_id)
BEGIN SELECT RAISE(ABORT, 'Source head must belong to its source'); END;
CREATE TABLE IF NOT EXISTS source_import_state (
    source_id TEXT PRIMARY KEY REFERENCES sources(id),
    source_updated_at TEXT
);
CREATE TABLE IF NOT EXISTS passages (
    id TEXT PRIMARY KEY,
    source_version_id TEXT NOT NULL REFERENCES source_versions(id),
    ordinal INTEGER NOT NULL CHECK(ordinal >= 0),
    role TEXT NOT NULL DEFAULT 'unknown' CHECK(role IN ('user','assistant','system','tool','unknown')),
    text TEXT NOT NULL,
    locator TEXT NOT NULL,
    created_at TEXT,
    UNIQUE(source_version_id, ordinal)
);
CREATE TABLE IF NOT EXISTS catalogs (
    source_version_id TEXT PRIMARY KEY REFERENCES source_versions(id),
    summary TEXT NOT NULL,
    method TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'inferred' CHECK(status IN ('inferred','reviewed'))
);
CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY,
    source_version_id TEXT NOT NULL REFERENCES source_versions(id),
    passage_id TEXT NOT NULL REFERENCES passages(id),
    project_id TEXT REFERENCES projects(id),
    text TEXT NOT NULL,
    origin TEXT NOT NULL CHECK(origin IN ('explicit','inferred')),
    verification TEXT NOT NULL DEFAULT 'unverified' CHECK(verification IN ('unverified','source_checked','fact_checked')),
    evidence TEXT,
    verified_at TEXT,
    valid_until TEXT,
    created_at TEXT NOT NULL,
    supersedes_id TEXT UNIQUE REFERENCES decisions(id),
    CHECK(id != supersedes_id),
    CHECK(verification = 'unverified' OR (evidence IS NOT NULL AND length(trim(evidence)) > 0 AND verified_at IS NOT NULL))
);
CREATE TRIGGER IF NOT EXISTS decision_passage_source
BEFORE INSERT ON decisions
WHEN NOT EXISTS (SELECT 1 FROM passages WHERE id=NEW.passage_id AND source_version_id=NEW.source_version_id)
BEGIN SELECT RAISE(ABORT, 'Decision passage must belong to its source version'); END;
CREATE TRIGGER IF NOT EXISTS decision_history_immutable
BEFORE UPDATE ON decisions BEGIN
    SELECT RAISE(ABORT, 'Decision history is immutable; insert a superseding decision');
END;
CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(id),
    relative_path TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    media_type TEXT,
    observed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS labels (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    dimension TEXT NOT NULL CHECK(dimension IN ('subject','information_type','keyword')),
    UNIQUE(name, dimension)
);
CREATE TABLE IF NOT EXISTS record_labels (
    record_kind TEXT NOT NULL,
    record_id TEXT NOT NULL,
    label_id TEXT NOT NULL REFERENCES labels(id),
    origin TEXT NOT NULL CHECK(origin IN ('explicit','inferred')),
    PRIMARY KEY(record_kind,record_id,label_id)
);
CREATE TABLE IF NOT EXISTS relationships (
    id TEXT PRIMARY KEY,
    from_kind TEXT NOT NULL,
    from_id TEXT NOT NULL,
    relation TEXT NOT NULL,
    to_kind TEXT NOT NULL,
    to_id TEXT NOT NULL,
    evidence_passage_id TEXT REFERENCES passages(id),
    origin TEXT NOT NULL CHECK(origin IN ('explicit','inferred')),
    created_at TEXT NOT NULL,
    UNIQUE(from_kind,from_id,relation,to_kind,to_id)
);
CREATE TABLE IF NOT EXISTS import_runs (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    source_uri TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    status TEXT NOT NULL CHECK(status IN ('running','success','partial','failed')),
    imported_count INTEGER NOT NULL DEFAULT 0,
    unchanged_count INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
CREATE TABLE IF NOT EXISTS import_items (
    run_id TEXT NOT NULL REFERENCES import_runs(id),
    external_id TEXT NOT NULL,
    source_version_id TEXT REFERENCES source_versions(id),
    status TEXT NOT NULL CHECK(status IN ('imported','unchanged','failed')),
    error TEXT,
    PRIMARY KEY(run_id,external_id)
);
CREATE INDEX IF NOT EXISTS chats_project ON chats(project_id);
CREATE INDEX IF NOT EXISTS versions_source ON source_versions(source_id,retrieved_at);
CREATE INDEX IF NOT EXISTS passages_version ON passages(source_version_id);
CREATE INDEX IF NOT EXISTS labels_record ON record_labels(record_id);
CREATE INDEX IF NOT EXISTS decisions_project ON decisions(project_id);

-- Additive knowledge layer; existing v1 databases retain all original tables.
CREATE TABLE IF NOT EXISTS knowledge_records (
 id TEXT PRIMARY KEY,
 project_id TEXT REFERENCES projects(id),
 kind TEXT NOT NULL CHECK(kind IN ('fact','decision','preference','procedure','unresolved_question')),
 title TEXT NOT NULL,
 text TEXT NOT NULL,
 authority TEXT NOT NULL CHECK(authority IN ('user_decision','assistant_suggestion','external_claim')),
 verification TEXT NOT NULL CHECK(verification IN ('unverified','source_checked','fact_checked')),
 evidence TEXT,
 verified_at TEXT,
 review_after TEXT,
 valid_until TEXT,
 created_at TEXT NOT NULL,
 supersedes_id TEXT UNIQUE REFERENCES knowledge_records(id),
 subject TEXT,
 predicate TEXT,
 CHECK(id != supersedes_id),
 CHECK(verification='unverified' OR (length(trim(evidence))>0 AND verified_at IS NOT NULL))
);
CREATE TRIGGER IF NOT EXISTS knowledge_immutable BEFORE UPDATE ON knowledge_records
BEGIN SELECT RAISE(ABORT,'Knowledge history is immutable; insert a superseding record'); END;
CREATE TABLE IF NOT EXISTS knowledge_evidence (
 record_id TEXT NOT NULL REFERENCES knowledge_records(id),
 passage_id TEXT NOT NULL REFERENCES passages(id),
 quote TEXT NOT NULL,
 PRIMARY KEY(record_id,passage_id)
);
CREATE TABLE IF NOT EXISTS knowledge_aliases (
 record_id TEXT NOT NULL REFERENCES knowledge_records(id),
 alias TEXT NOT NULL,
 PRIMARY KEY(record_id,alias)
);
CREATE TABLE IF NOT EXISTS knowledge_links (
 id TEXT PRIMARY KEY,
 from_id TEXT NOT NULL REFERENCES knowledge_records(id),
 relation TEXT NOT NULL,
 to_id TEXT NOT NULL REFERENCES knowledge_records(id),
 evidence_passage_id TEXT REFERENCES passages(id),
 created_at TEXT NOT NULL,
 CHECK(from_id != to_id),
 UNIQUE(from_id,relation,to_id)
);
CREATE INDEX IF NOT EXISTS knowledge_project ON knowledge_records(project_id);

-- Incremental passage checkpoints and unreviewed extraction proposals.
CREATE TABLE IF NOT EXISTS knowledge_scan (
 passage_id TEXT PRIMARY KEY REFERENCES passages(id),
 scanned_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_candidates (
 id TEXT PRIMARY KEY,
 passage_id TEXT NOT NULL UNIQUE REFERENCES passages(id),
 text TEXT NOT NULL,
 proposed_kind TEXT NOT NULL,
 source_role TEXT NOT NULL,
 created_at TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','reviewed','dismissed'))
);

-- Deliberate candidate decisions; never rewrite review history.
CREATE TABLE IF NOT EXISTS candidate_review_events (
 id TEXT PRIMARY KEY,
 candidate_id TEXT NOT NULL REFERENCES knowledge_candidates(id),
 action TEXT NOT NULL,
 reviewer TEXT NOT NULL,
 reason TEXT,
 payload_json TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS candidate_review_order ON candidate_review_events(candidate_id,created_at,id);
CREATE TRIGGER IF NOT EXISTS candidate_review_immutable BEFORE UPDATE ON candidate_review_events
BEGIN SELECT RAISE(ABORT,'Candidate review history is immutable'); END;
CREATE TRIGGER IF NOT EXISTS candidate_review_no_delete BEFORE DELETE ON candidate_review_events
BEGIN SELECT RAISE(ABORT,'Candidate review history is immutable'); END;
