-- Additive extension: existing v1 knowledge ownership rules are unchanged.
CREATE TABLE IF NOT EXISTS concept_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS concepts(
 id TEXT PRIMARY KEY, name TEXT NOT NULL, topic TEXT NOT NULL, sense TEXT NOT NULL,
 definition TEXT NOT NULL, aliases_json TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS concept_identity ON concepts(name COLLATE NOCASE,topic COLLATE NOCASE,sense COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS concept_versions(
 sequence INTEGER PRIMARY KEY AUTOINCREMENT, concept_id TEXT NOT NULL REFERENCES concepts(id),
 payload_json TEXT NOT NULL, recorded_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS concept_edges(
 id TEXT PRIMARY KEY, from_id TEXT NOT NULL REFERENCES concepts(id),
 to_id TEXT NOT NULL REFERENCES concepts(id), explanation TEXT NOT NULL, created_at TEXT NOT NULL,
 CHECK(from_id<>to_id));
CREATE TABLE IF NOT EXISTS concept_assignments(
 id TEXT PRIMARY KEY, concept_id TEXT NOT NULL REFERENCES concepts(id),
 passage_id TEXT NOT NULL REFERENCES passages(id), quote TEXT NOT NULL,
 relation TEXT NOT NULL CHECK(relation IN ('mentions','explains','applies','analogy')),
 origin TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS concept_assignment_lookup ON concept_assignments(concept_id,passage_id);
CREATE TABLE IF NOT EXISTS concept_reviews(
 sequence INTEGER PRIMARY KEY AUTOINCREMENT, assignment_id TEXT NOT NULL REFERENCES concept_assignments(id),
 status TEXT NOT NULL CHECK(status IN ('accepted','rejected')), rationale TEXT NOT NULL, reviewed_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS concept_policy(
 project_id TEXT PRIMARY KEY REFERENCES projects(id), eligible_json TEXT NOT NULL,
 automatic INTEGER NOT NULL CHECK(automatic IN (0,1)), updated_at TEXT NOT NULL);
INSERT OR IGNORE INTO concept_migrations VALUES(1,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
CREATE TABLE IF NOT EXISTS concept_terms(
 term TEXT NOT NULL, concept_id TEXT NOT NULL REFERENCES concepts(id), PRIMARY KEY(term,concept_id));
CREATE TABLE IF NOT EXISTS automatic_concepts(
 concept_id TEXT PRIMARY KEY REFERENCES concepts(id), extractor_version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS automatic_memories(
 passage_id TEXT PRIMARY KEY REFERENCES passages(id), excerpt TEXT NOT NULL,
 concept_ids_json TEXT NOT NULL, source_role TEXT NOT NULL, extractor_version INTEGER NOT NULL,
 saved_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS automatic_memory_versions(
 sequence INTEGER PRIMARY KEY AUTOINCREMENT, passage_id TEXT NOT NULL REFERENCES passages(id),
 payload_json TEXT NOT NULL, saved_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS concept_discovery_policy(
 project_id TEXT PRIMARY KEY REFERENCES projects(id), automatic_projects INTEGER NOT NULL CHECK(automatic_projects IN (0,1)));
CREATE TABLE IF NOT EXISTS automatic_index_settings(
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), related_default INTEGER NOT NULL CHECK(related_default IN (0,1)));
INSERT OR IGNORE INTO automatic_index_settings VALUES(1,1);
CREATE TABLE IF NOT EXISTS automatic_index_runs(
 source_version_id TEXT PRIMARY KEY REFERENCES source_versions(id), extractor_version INTEGER NOT NULL, completed_at TEXT NOT NULL,
 catalog_epoch INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS concept_index_epoch(singleton INTEGER PRIMARY KEY CHECK(singleton=1), epoch INTEGER NOT NULL);
INSERT OR IGNORE INTO concept_index_epoch VALUES(1,0);
INSERT OR IGNORE INTO concept_migrations VALUES(2,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
