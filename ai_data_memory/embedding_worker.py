"""One automatic local indexing worker per SQLite file, with restart recovery.

An operating-system lock is held for the worker's lifetime. Persisted heartbeat
and PID fields are diagnostics, never proof of ownership. A crashed process
releases its lock automatically, permitting immediate recovery of its jobs.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from uuid import uuid4

from .database import Database, DEFAULT_DATABASE
from .embedding_indexer import ensure_configuration, index_batch
from .embedding_store import coverage, enqueue_jobs, get_config
from .models import ROOT, confined_path, utc_now


def _paths(database_path):
    database = confined_path(database_path)
    key = hashlib.sha256(os.path.normcase(str(database)).encode('utf-8')).hexdigest()[:24]
    directory = confined_path('data/embedding-workers')
    return database, key, directory


class WorkerLock:
    """Cross-process singleton; byte-range locking on Windows, flock elsewhere."""
    def __init__(self, database_path=DEFAULT_DATABASE):
        self.database, self.key, directory = _paths(database_path)
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / (self.key + '.lock')
        self.stream = None

    def acquire(self):
        if self.stream is not None:
            return True
        stream = self.path.open('a+b')
        if stream.seek(0, 2) == 0:
            stream.write(b'\0')
            stream.flush()
        stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            stream.close()
            return False
        self.stream = stream
        return True

    def close(self):
        if self.stream is None:
            return
        stream, self.stream = self.stream, None
        try:
            stream.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()

    def __enter__(self):
        if not self.acquire():
            raise RuntimeError('An indexing worker already owns this database')
        return self

    def __exit__(self, *_):
        self.close()


def worker_status(database_path=DEFAULT_DATABASE):
    """Read persisted progress, then check the live OS lock without trusting PID."""
    database, key, directory = _paths(database_path)
    result = {'status': 'stopped', 'database': str(database), 'running': False}
    status_path = directory / (key + '.json')
    if status_path.exists():
        try:
            saved = json.loads(status_path.read_text(encoding='utf-8'))
            if isinstance(saved, dict) and saved.get('database') == str(database):
                result.update(saved)
        except (OSError, ValueError):
            result['status'] = 'status_unavailable'
    lock = WorkerLock(database)
    acquired = lock.acquire()
    lock.close()
    result['running'] = not acquired
    if acquired and result['status'] not in ('stopped', 'disabled', 'status_unavailable'):
        result['last_status'] = result['status']
        result['status'] = 'stopped'
    return result


def _write_status(db, key, owner, started_at, status, config_id=None, **details):
    now = utc_now()
    payload = {'status': status, 'database': str(db.path), 'owner': owner,
               'pid': os.getpid(), 'started_at': started_at, 'updated_at': now,
               'config_id': config_id, **details}
    with db.transaction() as conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS embedding_worker_state (
          database_key TEXT PRIMARY KEY,owner TEXT NOT NULL,pid INTEGER NOT NULL,
          started_at TEXT NOT NULL,heartbeat_at TEXT NOT NULL,status TEXT NOT NULL,
          config_id TEXT,last_error TEXT)''')
        conn.execute('''INSERT INTO embedding_worker_state VALUES(?,?,?,?,?,?,?,?)
          ON CONFLICT(database_key) DO UPDATE SET owner=excluded.owner,pid=excluded.pid,
          started_at=excluded.started_at,heartbeat_at=excluded.heartbeat_at,
          status=excluded.status,config_id=excluded.config_id,last_error=excluded.last_error''',
                     (key, owner, os.getpid(), started_at, now, status,
                      config_id, details.get('error')))
    directory = confined_path('data/embedding-workers')
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / (key + '.json')
    temporary = directory / (key + '.' + uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    os.replace(temporary, destination)
    return payload


def _runtime_python():
    # The provider can expose its confined interpreter without globally changing
    # PATH or importing dependencies into the host application interpreter.
    for relative in ('.venv-embeddings/Scripts/python.exe', '.venv/Scripts/python.exe',
                     'environments/embeddings/Scripts/python.exe', '.venv/bin/python'):
        candidate = confined_path(relative)
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def ensure_worker(database_path=DEFAULT_DATABASE):
    """Start a hidden worker if enabled; concurrent launchers remain harmless.

    No daemon is started for an unconfigured database. Call this after ingestion
    commits or from an application launcher. The worker itself wins the same OS
    lock before loading a model, so simultaneous callers cannot duplicate work.
    """
    database, _, _ = _paths(database_path)
    try:
        return _ensure_worker(database)
    except (OSError, sqlite3.Error) as exc:
        return {'status': 'unavailable', 'running': False, 'keyword_fallback': True,
                'database': str(database), 'error': type(exc).__name__ + ': ' + str(exc)[:1200]}


def _ensure_worker(database_path):
    database, key, directory = _paths(database_path)
    if not database.is_file():
        return {'status': 'disabled', 'reason': 'database_missing', 'running': False}
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=1)) as conn:
        row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='embedding_settings'").fetchone()
        config = conn.execute('SELECT active_config_id FROM embedding_settings WHERE singleton=1').fetchone() if row else None
    if not config or not config[0]:
        return {'status': 'disabled', 'reason': 'no_active_configuration', 'running': False}
    state = worker_status(database)
    if state['running']:
        return state
    directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / (key + '.log')
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', HF_HUB_OFFLINE='1',
               TRANSFORMERS_OFFLINE='1', HF_HOME=str(confined_path('caches/huggingface')),
               XDG_CACHE_HOME=str(confined_path('caches')),
               TEMP=str(confined_path('.build/embedding-worker')),
               TMP=str(confined_path('.build/embedding-worker')))
    Path(env['TEMP']).mkdir(parents=True, exist_ok=True)
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
    with log_path.open('ab') as log:
        process = subprocess.Popen([_runtime_python(), '-B', str(ROOT / 'run_embedding_worker.py'),
                                    '--db', str(database)], cwd=str(ROOT), env=env,
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                   creationflags=flags, close_fds=True)
    return {'status': 'starting', 'pid': process.pid, 'running': False,
            'database': str(database), 'log_path': str(log_path)}


def run_worker(database_path=DEFAULT_DATABASE, *, poll_seconds=2, batch_size=32,
               max_cycles=None, provider=None):
    """Poll durable jobs; keep keyword search usable if the model is unavailable."""
    if not isinstance(poll_seconds, (int, float)) or not 0 <= poll_seconds <= 60:
        raise ValueError('poll_seconds must be between 0 and 60')
    if max_cycles is not None and (type(max_cycles) is not int or max_cycles < 1):
        raise ValueError('max_cycles must be a positive integer')
    database, key, _ = _paths(database_path)
    lock = WorkerLock(database)
    if not lock.acquire():
        return {'status': 'already_running', 'database': str(database)}
    owner = 'worker-' + key + '-' + uuid4().hex
    started_at = utc_now()
    last = {'status': 'starting'}
    try:
        with Database(database) as db:
            # The OS lock proves a previous automatic worker for this DB is no
            # longer alive. Do not release unrelated manual indexer leases.
            with db.transaction() as conn:
                conn.execute('''UPDATE embedding_jobs SET status='pending',lease_owner=NULL,
                  lease_until=NULL,next_attempt_at=0,updated_at=? WHERE status='running'
                  AND lease_owner LIKE ?''', (utc_now(), 'worker-' + key + '-%'))
            cycles, loaded_config, model = 0, None, provider
            try:
                while max_cycles is None or cycles < max_cycles:
                    cycles += 1
                    config = get_config(db)
                    try:
                        if not config:
                            last = _write_status(db, key, owner, started_at, 'disabled',
                                                 reason='no_active_configuration')
                        else:
                            # Persist queued work before model loading. If model
                            # setup fails, pending jobs and keyword evidence remain.
                            added = enqueue_jobs(db, config['id'], include_history=True)
                            if loaded_config != config['id']:
                                _write_status(db, key, owner, started_at, 'loading_model',
                                              config['id'], coverage=coverage(db, config['id'], include_history=True))
                                if provider is None:
                                    from .local_embeddings import LocalEmbeddingProvider
                                    model = LocalEmbeddingProvider()
                                ensure_configuration(db, model, config['id'])
                                model.encode(['local memory worker readiness'])
                                loaded_config = config['id']
                            report = index_batch(db, model, config['id'], batch_size=batch_size,
                                                 owner=owner, lease_seconds=300)
                            state = 'indexing' if report['claimed'] else 'idle'
                            last = _write_status(db, key, owner, started_at, state, config['id'],
                                                 enqueued=added, last_batch=report,
                                                 coverage=coverage(db, config['id'], include_history=True))
                    except Exception as exc:
                        loaded_config = None
                        last = _write_status(db, key, owner, started_at, 'model_unavailable',
                                             config['id'] if config else None,
                                             error=type(exc).__name__ + ': ' + str(exc)[:1200],
                                             keyword_fallback=True,
                                             coverage=coverage(db, config['id'], include_history=True) if config else None)
                    if max_cycles is not None and cycles >= max_cycles:
                        break
                    # Process backlog continuously; idle/degraded polling stays
                    # bounded and does not create an external startup service.
                    if last.get('status') != 'indexing':
                        time.sleep(poll_seconds)
            finally:
                last = _write_status(db, key, owner, started_at, 'stopped',
                                     last.get('config_id'), last_status=last.get('status'),
                                     coverage=last.get('coverage'), error=last.get('error'))
    finally:
        lock.close()
    return last


def main(argv=None):
    parser = argparse.ArgumentParser(description='Automatic local memory indexing worker')
    parser.add_argument('--db', default=DEFAULT_DATABASE)
    parser.add_argument('--batch-size', type=int, default=32)
    parser.add_argument('--poll-seconds', type=float, default=2)
    parser.add_argument('--max-cycles', type=int)
    parser.add_argument('--status', action='store_true')
    args = parser.parse_args(argv)
    result = worker_status(args.db) if args.status else run_worker(
        args.db, batch_size=args.batch_size, poll_seconds=args.poll_seconds,
        max_cycles=args.max_cycles)
    print(json.dumps(result, ensure_ascii=False))
