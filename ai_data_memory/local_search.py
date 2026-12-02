"""Confined singleton loopback search service used by the native explorer.

The service and memory tools call the same source-linked retrieval engine. It
keeps the embedding provider warm, while SQLite remains the authoritative store.
"""
from contextlib import closing
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import threading
from urllib.request import Request, urlopen
from urllib.error import URLError

from .database import Database, DEFAULT_DATABASE
from .embedding_worker import WorkerLock, ensure_worker, worker_status, _runtime_python
from .models import ROOT, confined_path, utc_now


def _state_path(database_path):
    database = confined_path(database_path)
    key = hashlib.sha256(os.path.normcase(str(database)).encode()).hexdigest()[:24]
    return database, confined_path('data/local-search') / (key + '.json')


def _state(database_path):
    database, path = _state_path(database_path)
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        if (value.get('database') == str(database) and type(value.get('port')) is int and
                0 < value['port'] < 65536 and isinstance(value.get('token'),str)):
            return value
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _request(state, path, payload=None, timeout=2):
    data = None if payload is None else json.dumps(payload).encode('utf-8')
    request = Request(f"http://127.0.0.1:{state['port']}{path}", data=data,
                      headers={'X-Memory-Token': state['token'], 'Content-Type': 'application/json'})
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def service_status(database_path=DEFAULT_DATABASE):
    state = _state(database_path)
    if state:
        try:
            return _request(state, '/status')
        except (OSError, ValueError, URLError):
            pass
    return {'status': 'stopped', 'running': False, 'database': str(confined_path(database_path))}


def ensure_search_service(database_path=DEFAULT_DATABASE):
    database, path = _state_path(database_path)
    if not database.is_file():
        return {'status': 'disabled', 'reason': 'database_missing', 'running': False}
    status = service_status(database)
    if status['running']:
        return status
    path.parent.mkdir(parents=True, exist_ok=True)
    log_path = path.with_suffix('.log')
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
    try:
        with log_path.open('ab') as log:
            process = subprocess.Popen([_runtime_python(), '-B', str(ROOT / 'run_local_search.py'), '--db', str(database)],
                cwd=str(ROOT), env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                creationflags=flags, close_fds=True)
        return {'status': 'starting', 'running': False, 'pid': process.pid, 'database': str(database)}
    except OSError as exc:
        return {'status': 'unavailable', 'running': False, 'error': str(exc), 'keyword_fallback': True}


def ensure_pipeline(database_path=DEFAULT_DATABASE):
    """Call outside ingestion transactions; failures leave keyword memory usable."""
    worker=ensure_worker(database_path)
    service=({'status':'disabled','running':False,'reason':'no_active_configuration'}
             if worker.get('reason') in ('no_active_configuration','database_missing')
             else ensure_search_service(database_path))
    return {'worker':worker,'search_service':service}


def indexing_status(db):
    from .embedding_store import get_config, coverage
    config = get_config(db)
    return {'config_id': config['id'] if config else None,
            'coverage': coverage(db, config['id']) if config else None,
            'worker': worker_status(db.path) if db.path else {'status': 'not_applicable'}}


def search_local(query, database_path=DEFAULT_DATABASE, **arguments):
    """Use the warm service, falling back to the identical local engine."""
    state = _state(database_path)
    if state:
        try:
            return _request(state, '/search', {'query': query, **arguments}, timeout=30)
        except (OSError, ValueError, URLError):
            pass
    from .search import search_memory
    with Database(database_path) as db:
        result = search_memory(db, query, **arguments)
        result['service_fallback'] = 'direct_local_engine'
        result['indexing_status'] = indexing_status(db)
        return result


class SearchServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, database_path, provider=None):
        self.database = confined_path(database_path)
        self.token = secrets.token_urlsafe(32)
        self.provider = provider
        self.provider_lock = threading.Lock()
        super().__init__(('127.0.0.1', 0), SearchHandler)


class SearchHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _authorized(self):
        return (self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}' and
                not self.headers.get('Origin') and
                secrets.compare_digest(self.headers.get('X-Memory-Token', ''), self.server.token))

    def _send(self, code, value):
        raw = json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if not self._authorized():
            return self._send(403, {'error': 'Local client token required'})
        if self.path != '/status':
            return self._send(404, {'error': 'Unknown endpoint'})
        with Database(self.server.database) as db:
            self._send(200, {'status': 'ready', 'running': True, 'pid': os.getpid(),
                            'database': str(self.server.database), **indexing_status(db)})

    def do_POST(self):
        raw_body = None
        try:
            framed_length = int(self.headers.get('Content-Length', '0'))
            if 0 < framed_length <= 50000:
                self.connection.settimeout(2)
                raw_body = self.rfile.read(framed_length)
        except (ValueError, OSError):
            pass
        if not self._authorized():
            return self._send(403, {'error': 'Local client token required'})
        if self.path != '/search':
            return self._send(404, {'error': 'Unknown endpoint'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 1 <= length <= 50000:
                raise ValueError('Bounded JSON request required')
            arguments = json.loads(raw_body if raw_body is not None else self.rfile.read(length))
            if not isinstance(arguments, dict) or set(arguments) - {
                    'query', 'project_id', 'limit', 'include_history', 'verified_only', 'mode', 'min_similarity',
                    'category', 'created_from', 'created_before'}:
                raise ValueError('Invalid search arguments')
            from .search import search_memory
            with self.server.provider_lock:
                with Database(self.server.database) as db:
                    mode = arguments.get('mode')
                    if mode is None:
                        row = db.conn.execute('SELECT search_mode FROM embedding_settings WHERE singleton=1').fetchone()
                        mode = row[0] if row else 'keyword'
                    if mode != 'keyword' and self.server.provider is None:
                        try:
                            from .local_embeddings import LocalEmbeddingProvider
                            self.server.provider = LocalEmbeddingProvider()
                        except (ImportError, OSError, RuntimeError):
                            pass
                    result = search_memory(db, provider=self.server.provider, **arguments)
                    result['indexing_status'] = indexing_status(db)
            self._send(200, result)
        except (ValueError, TypeError, KeyError, RuntimeError, sqlite3.Error) as exc:
            self._send(400, {'error': str(exc)})


def run_service(database_path=DEFAULT_DATABASE):
    database, state_path = _state_path(database_path)
    # A separate lock identity allows one search service and one index worker.
    lock = WorkerLock(str(database) + '.search-service')
    if not lock.acquire():
        return {'status': 'already_running'}
    try:
        with SearchServer(database) as server:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state = {'database': str(database), 'port': server.server_port, 'token': server.token,
                     'pid': os.getpid(), 'started_at': utc_now()}
            temporary = state_path.with_suffix('.tmp')
            temporary.write_text(json.dumps(state), encoding='utf-8')
            os.replace(temporary, state_path)
            server.serve_forever(poll_interval=.5)
    finally:
        lock.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', default=DEFAULT_DATABASE)
    parser.add_argument('--status', action='store_true')
    arguments = parser.parse_args(argv)
    if arguments.status:
        print(json.dumps(service_status(arguments.db)))
    else:
        run_service(arguments.db)
