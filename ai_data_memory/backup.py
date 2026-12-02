"""Confined SQLite backups with corruption detection and atomic restore.

Manifests detect accidental corruption; their hashes are not authentication
against an attacker able to replace both database and manifest.
"""

from datetime import datetime, timezone
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from .database import SCHEMA_VERSION
from .models import confined_path, utc_now


def _db_path(path):
    result = confined_path(path)
    if result.suffix.lower() not in {".sqlite", ".sqlite3", ".db"}:
        raise ValueError("Database destinations require .sqlite, .sqlite3, or .db suffix")
    return result


def _manifest_path(path):
    return confined_path(str(path) + ".manifest.json")


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _install_new(stage, target):
    """Install without clobbering; Windows rename is atomic and refuses overwrite."""
    if os.name == "nt":
        os.rename(stage, target)
    else:
        os.link(stage, target)


def _validate_database(path):
    # Read-only disk access; FTS's integrity command runs only in a memory copy.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        source.execute("PRAGMA temp_store=MEMORY")
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.execute("PRAGMA temp_store=MEMORY")
            source.backup(conn)
            if [r[0] for r in conn.execute("PRAGMA integrity_check")] != ["ok"]:
                raise ValueError("Backup SQLite integrity check failed")
            if conn.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("Backup foreign key check failed")
            if conn.execute("SELECT version FROM schema_version").fetchall() != [(SCHEMA_VERSION,)]:
                raise ValueError("Unsupported backup schema")
            conn.execute("INSERT INTO passages_fts(passages_fts,rank) VALUES ('integrity-check',1)")
            counts = {name: conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
                      for name in ("projects", "chats", "sources", "source_versions", "passages", "decisions")}
    return {"schema_version": SCHEMA_VERSION, "integrity": "ok", "foreign_keys": "ok", "fts": "ok", "counts": counts}


def create_backup(db, destination=None):
    """Create a new snapshot and manifest; never overwrite an existing backup."""
    if db.conn.in_transaction:
        raise ValueError("Finish the current transaction before backing up")
    if destination is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        destination = f"backups/memory-{stamp}-{uuid4().hex[:8]}.sqlite"
    target = _db_path(destination)
    manifest = _manifest_path(target)
    if target.exists() or manifest.exists():
        raise FileExistsError("Backup or manifest already exists")
    if db.path is not None and target == db.path:
        raise ValueError("Backup destination cannot be the active database")
    target.parent.mkdir(parents=True, exist_ok=True)
    target = _db_path(target)
    stage = confined_path(target.with_name("." + target.name + "." + uuid4().hex + ".tmp"))
    manifest_stage = confined_path(str(stage) + ".json")
    installed = False
    try:
        with closing(sqlite3.connect(stage)) as conn:
            conn.execute("PRAGMA temp_store=MEMORY")
            db.conn.backup(conn)
        checks = _validate_database(stage)
        payload = {"format": "ai-data-memory-backup-v1", "created_at": utc_now(),
                   "sha256": _sha256(stage), "size_bytes": stage.stat().st_size, **checks}
        manifest_stage.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        _install_new(stage, target)
        installed = True
        _install_new(manifest_stage, manifest)
        return {"backup_path": str(target), "manifest_path": str(manifest), **payload}
    except BaseException:
        if installed:
            target.unlink(missing_ok=True)
        raise
    finally:
        stage.unlink(missing_ok=True)
        manifest_stage.unlink(missing_ok=True)


def restore_backup(backup_path, destination, overwrite=False):
    """Verify before any destination write; restore a closed database atomically."""
    if not isinstance(overwrite, bool):
        raise ValueError("overwrite must be a boolean")
    source, target = _db_path(backup_path), _db_path(destination)
    if source == target:
        raise ValueError("Restore destination cannot be the backup itself")
    manifest_path = _manifest_path(source)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("format") != "ai-data-memory-backup-v1":
            raise ValueError("Unsupported backup manifest")
        if manifest.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("Unsupported backup schema")
        if manifest.get("size_bytes") != source.stat().st_size or manifest.get("sha256") != _sha256(source):
            raise ValueError("Backup hash or size does not match manifest")
        checks = _validate_database(source)
        if manifest.get("counts") != checks["counts"]:
            raise ValueError("Backup counts do not match manifest")
    except (OSError, TypeError, AttributeError, json.JSONDecodeError, sqlite3.DatabaseError) as exc:
        raise ValueError(f"Invalid backup: {exc}") from exc
    if target.exists() and not overwrite:
        raise FileExistsError("Restore destination exists; use a new path")
    if any(Path(str(target) + suffix).exists() for suffix in ("-journal", "-wal", "-shm")):
        raise ValueError("Close all database connections and resolve journal sidecars before restoring")
    target.parent.mkdir(parents=True, exist_ok=True)
    target = _db_path(target)
    stage = confined_path(target.with_name("." + target.name + "." + uuid4().hex + ".tmp"))
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(stage)) as dest:
                dest.execute("PRAGMA temp_store=MEMORY")
                src.backup(dest)
        _validate_database(stage)
        if overwrite:
            os.replace(stage, target)
        else:
            _install_new(stage, target)
        return {"restored_path": str(target), "backup_path": str(source), "sha256": manifest["sha256"], **checks}
    finally:
        stage.unlink(missing_ok=True)
