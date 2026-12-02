-- Additive local embedding extension. SQLite is the authoritative vector store.
CREATE TABLE IF NOT EXISTS embedding_migrations(version INTEGER PRIMARY KEY);
INSERT OR IGNORE INTO embedding_migrations VALUES(1);
CREATE TABLE IF NOT EXISTS embedding_configs (
 id TEXT PRIMARY KEY, model_id TEXT NOT NULL, model_revision TEXT NOT NULL,
 dimensions INTEGER NOT NULL CHECK(dimensions>0), preparation_version TEXT NOT NULL,
 options_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL,
 UNIQUE(model_id,model_revision,dimensions,preparation_version,options_json)
);
CREATE TRIGGER IF NOT EXISTS embedding_config_immutable BEFORE UPDATE ON embedding_configs
BEGIN SELECT RAISE(ABORT,'Embedding configurations are immutable'); END;
CREATE TABLE IF NOT EXISTS embedding_prepared (
 id TEXT PRIMARY KEY, passage_id TEXT NOT NULL REFERENCES passages(id) ON DELETE CASCADE,
 source_version_id TEXT NOT NULL REFERENCES source_versions(id),
 source_id TEXT NOT NULL REFERENCES sources(id), project_id TEXT REFERENCES projects(id),
 role TEXT NOT NULL, chunk_index INTEGER NOT NULL CHECK(chunk_index>=0),
 start_char INTEGER NOT NULL CHECK(start_char>=0), end_char INTEGER NOT NULL CHECK(end_char>=start_char),
 preparation_version TEXT NOT NULL, original_text TEXT NOT NULL,
 embedded_text TEXT NOT NULL, text_hash TEXT NOT NULL, context_passage_ids_json TEXT NOT NULL,
 created_at TEXT NOT NULL,
 UNIQUE(passage_id,preparation_version,chunk_index,text_hash)
);
CREATE TRIGGER IF NOT EXISTS embedding_prepared_provenance BEFORE INSERT ON embedding_prepared
WHEN NOT EXISTS(SELECT 1 FROM passages p JOIN source_versions v ON v.id=p.source_version_id
 JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id
 WHERE p.id=NEW.passage_id AND p.source_version_id=NEW.source_version_id
 AND v.source_id=NEW.source_id AND p.role=NEW.role AND c.project_id IS NEW.project_id)
BEGIN SELECT RAISE(ABORT,'Prepared embedding provenance mismatch'); END;
CREATE TRIGGER IF NOT EXISTS embedding_prepared_immutable BEFORE UPDATE ON embedding_prepared
BEGIN SELECT RAISE(ABORT,'Prepared embedding text is immutable'); END;
CREATE TABLE IF NOT EXISTS passage_embeddings (
 prepared_id TEXT NOT NULL REFERENCES embedding_prepared(id) ON DELETE CASCADE,
 config_id TEXT NOT NULL REFERENCES embedding_configs(id),
 dimensions INTEGER NOT NULL CHECK(dimensions>0), vector BLOB,
 generated_at TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('ready','failed')),
 error TEXT, PRIMARY KEY(prepared_id,config_id),
 CHECK(status!='ready' OR (vector IS NOT NULL AND length(vector)=dimensions*4))
);
CREATE TRIGGER IF NOT EXISTS embedding_vector_config BEFORE INSERT ON passage_embeddings
WHEN NOT EXISTS(SELECT 1 FROM embedding_configs c JOIN embedding_prepared p
 ON p.preparation_version=c.preparation_version WHERE c.id=NEW.config_id
 AND p.id=NEW.prepared_id AND c.dimensions=NEW.dimensions)
BEGIN SELECT RAISE(ABORT,'Incompatible embedding configuration'); END;
CREATE TRIGGER IF NOT EXISTS embedding_vector_immutable BEFORE UPDATE ON passage_embeddings
BEGIN SELECT RAISE(ABORT,'Embedding vectors are immutable; use a new configuration'); END;
CREATE INDEX IF NOT EXISTS embeddings_config ON passage_embeddings(config_id,status);
CREATE INDEX IF NOT EXISTS prepared_passage ON embedding_prepared(passage_id,preparation_version);
-- This trigger runs in the same ingestion transaction as each original passage.
CREATE TABLE IF NOT EXISTS passage_embedding_queue (
 passage_id TEXT PRIMARY KEY REFERENCES passages(id) ON DELETE CASCADE,
 source_version_id TEXT NOT NULL REFERENCES source_versions(id), enqueued_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS passage_embedding_enqueue AFTER INSERT ON passages BEGIN
 INSERT OR IGNORE INTO passage_embedding_queue VALUES(NEW.id,NEW.source_version_id,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
END;
CREATE TABLE IF NOT EXISTS embedding_jobs (
 passage_id TEXT NOT NULL REFERENCES passages(id) ON DELETE CASCADE,
 config_id TEXT NOT NULL REFERENCES embedding_configs(id),
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','running','ready','failed','excluded')),
 attempts INTEGER NOT NULL DEFAULT 0, lease_owner TEXT, lease_until REAL,
 next_attempt_at REAL NOT NULL DEFAULT 0, error TEXT,
 enqueued_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 PRIMARY KEY(passage_id,config_id)
);
CREATE INDEX IF NOT EXISTS embedding_jobs_pending ON embedding_jobs(config_id,status,next_attempt_at,lease_until);
CREATE TABLE IF NOT EXISTS embedding_settings (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), active_config_id TEXT REFERENCES embedding_configs(id),
 search_mode TEXT NOT NULL DEFAULT 'keyword' CHECK(search_mode IN ('keyword','vector','hybrid')),
 updated_at TEXT NOT NULL
);
INSERT OR IGNORE INTO embedding_settings VALUES(1,NULL,'keyword',strftime('%Y-%m-%dT%H:%M:%fZ','now'));
