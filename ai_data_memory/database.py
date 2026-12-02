"""Confined SQLite storage with transactional initialization and native FTS5."""

from contextlib import contextmanager
from pathlib import Path
import sqlite3
from uuid import uuid4

from .models import ROOT, confined_path

SCHEMA_VERSION = 1
DEFAULT_DATABASE = "data/memory.sqlite"

FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS passages_fts USING fts5(
    text, content='passages', content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS passages_fts_insert AFTER INSERT ON passages BEGIN
    INSERT INTO passages_fts(rowid,text) VALUES (new.rowid,new.text);
END;
CREATE TRIGGER IF NOT EXISTS passages_fts_delete AFTER DELETE ON passages BEGIN
    INSERT INTO passages_fts(passages_fts,rowid,text) VALUES ('delete',old.rowid,old.text);
END;
CREATE TRIGGER IF NOT EXISTS passages_fts_update AFTER UPDATE ON passages BEGIN
    INSERT INTO passages_fts(passages_fts,rowid,text) VALUES ('delete',old.rowid,old.text);
    INSERT INTO passages_fts(rowid,text) VALUES (new.rowid,new.text);
END;
"""


class Database:
    """Own a connection. Relative paths resolve beneath AI_Data_Memory.

    ``Database(':memory:')`` is available for isolated evaluations. Use
    ``with db.transaction() as conn`` for atomic writes; nested transactions
    use savepoints. Direct connection writes require an explicit transaction.
    ``with Database() as db`` closes the connection on exit.
    """

    def __init__(self, path: str | Path = DEFAULT_DATABASE, *, busy_timeout_ms=10000):
        if type(busy_timeout_ms) is not int or not 0 <= busy_timeout_ms <= 60000:
            raise ValueError('busy_timeout_ms must be between 0 and 60000')
        self.path = None if str(path) == ":memory:" else confined_path(path)
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Resolve again after creation, to reject existing directory links.
            self.path = confined_path(self.path)
        self.conn = sqlite3.connect(
            ":memory:" if self.path is None else str(self.path),
            timeout=busy_timeout_ms / 1000,
            isolation_level=None,
        )
        self.conn.row_factory = sqlite3.Row
        try:
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")
            self.conn.execute("PRAGMA temp_store=MEMORY")
            # DELETE keeps sidecar files alongside the database and makes
            # SQLite backup/restore straightforward without WAL dependencies.
            self.conn.execute("PRAGMA journal_mode=DELETE")
            self.conn.execute("PRAGMA synchronous=FULL")
            self._initialize()
        except BaseException:
            self.conn.close()
            raise

    def _initialize(self) -> None:
        has_version = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_version'"
        ).fetchone()
        if has_version:
            versions = [r[0] for r in self.conn.execute("SELECT version FROM schema_version")]
            if versions != [SCHEMA_VERSION]:
                raise RuntimeError(f"Unsupported memory schema: {versions!r}")
        if self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='concept_migrations'").fetchone():
            extensions = [r[0] for r in self.conn.execute('SELECT version FROM concept_migrations ORDER BY version')]
            if extensions not in ([1], [1, 2]):
                raise RuntimeError(f'Unsupported concept extension: {extensions!r}')
        has_fts = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='passages_fts'"
        ).fetchone()
        schema = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
        try:
            had_terms = self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='concept_terms'").fetchone()
            concepts = (Path(__file__).parent / "concepts.sql").read_text(encoding="utf-8")
            embeddings = (Path(__file__).parent / "embeddings.sql").read_text(encoding="utf-8")
            self.conn.executescript("BEGIN IMMEDIATE;\n" + schema + FTS_SCHEMA + concepts + embeddings)
            prepared_columns = {r[1] for r in self.conn.execute('PRAGMA table_info(embedding_prepared)')}
            # Early extension builds lacked slice offsets. Keep any old derived
            # rows intact with unknown offsets; new rows carry exact positions.
            for column in ('start_char', 'end_char'):
                if column not in prepared_columns:
                    self.conn.execute(f'ALTER TABLE embedding_prepared ADD COLUMN {column} INTEGER')
            self.conn.execute('INSERT OR IGNORE INTO embedding_migrations VALUES(2)')
            if 'catalog_epoch' not in {r[1] for r in self.conn.execute('PRAGMA table_info(automatic_index_runs)')}:
                self.conn.execute('ALTER TABLE automatic_index_runs ADD COLUMN catalog_epoch INTEGER NOT NULL DEFAULT 0')
            if not had_terms:
                import json
                from .concepts import _normal
                for row in self.conn.execute('SELECT id,name,aliases_json FROM concepts').fetchall():
                    self.conn.executemany('INSERT OR IGNORE INTO concept_terms VALUES(?,?)',
                        [(_normal(term),row['id']) for term in [row['name'],*json.loads(row['aliases_json'])]])
            if not has_fts:
                self.conn.execute("INSERT INTO passages_fts(passages_fts) VALUES ('rebuild')")
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    @contextmanager
    def transaction(self):
        nested = self.conn.in_transaction
        savepoint = "memory_" + uuid4().hex
        self.conn.execute(f"SAVEPOINT {savepoint}" if nested else "BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            if nested:
                self.conn.execute(f"ROLLBACK TO {savepoint}")
                self.conn.execute(f"RELEASE {savepoint}")
            else:
                self.conn.rollback()
            raise
        else:
            if nested:
                self.conn.execute(f"RELEASE {savepoint}")
            else:
                self.conn.commit()

    def integrity_check(self) -> dict:
        """Validate database and foreign keys; fail rather than hide corruption."""
        result = [r[0] for r in self.conn.execute("PRAGMA integrity_check")]
        foreign_keys = [tuple(r) for r in self.conn.execute("PRAGMA foreign_key_check")]
        if result != ["ok"] or foreign_keys:
            raise RuntimeError(f"Memory integrity failure: {result!r}; {foreign_keys!r}")
        self.conn.execute("INSERT INTO passages_fts(passages_fts,rank) VALUES ('integrity-check',1)")
        return {"integrity": "ok", "foreign_keys": "ok", "fts": "ok"}

    def close(self) -> None:
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def connect(path: str | Path = DEFAULT_DATABASE) -> Database:
    """Create an initialized Database; caller owns its lifetime."""
    return Database(path)
