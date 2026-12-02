"""Loopback candidate review UI; mutations use existing audited review guards."""
import argparse
import hmac
import json
import secrets
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from ai_data_memory.candidate_review import list_review_candidates, review_candidate
from ai_data_memory.database import Database
from ai_data_memory.models import ROOT, confined_path

MAX_BODY = 32768


class Handler(BaseHTTPRequestHandler):
    def allowed(self, mutation=False):
        hosts = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
        host = self.headers.get('Host')
        if host not in hosts:
            return False
        if mutation:
            if self.headers.get('Origin') != 'http://' + host:
                return False
            if not hmac.compare_digest(self.headers.get('X-Review-Token', ''), self.server.review_token):
                return False
        return True

    def respond(self, status, value, mime='application/json; charset=utf-8'):
        body = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed():
            self.respond(403, {'error': 'Local host required'}); return
        url = urlparse(self.path)
        try:
            if url.path == '/':
                page = (ROOT / 'explorer' / 'review.html').read_text(encoding='utf-8')
                self.respond(200, page.replace('__REVIEW_TOKEN__', self.server.review_token).encode(), 'text/html; charset=utf-8')
            elif url.path == '/api/candidates':
                query = parse_qs(url.query)
                project = query.get('project', [None])[0] or None
                with Database(self.server.database) as db:
                    packet = list_review_candidates(db, project, limit=10)
                    packet['projects'] = [dict(r) for r in db.conn.execute('SELECT id,name FROM projects ORDER BY name')]
                self.respond(200, packet)
            else:
                self.respond(404, {'error': 'Not found'})
        except (ValueError, KeyError) as exc:
            self.respond(400, {'error': str(exc)})
        except sqlite3.Error:
            self.respond(503, {'error': 'Memory database temporarily unavailable; retry.'})

    def do_POST(self):
        # Drain small framed bodies before rejection so Windows can deliver the
        # HTTP error instead of resetting a connection with unread inbound data.
        raw_body = None
        try:
            framed_length = int(self.headers.get('Content-Length', '0'))
            if 0 < framed_length <= MAX_BODY * 2:
                self.connection.settimeout(2)
                raw_body = self.rfile.read(framed_length)
        except (ValueError, OSError):
            pass
        if not self.allowed(mutation=True):
            self.respond(403, {'error': 'Same-origin review token required'}); return
        if self.path != '/api/review':
            self.respond(404, {'error': 'Not found'}); return
        if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
            self.respond(415, {'error': 'JSON required'}); return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= MAX_BODY:
                self.respond(413, {'error': 'Review body must be 1–32768 bytes'}); return
            payload = json.loads(raw_body if raw_body is not None else self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError('Review must be an object')
            allowed = {'candidate_id', 'action', 'reviewer', 'reason', 'record', 'target_record_id'}
            if set(payload) - allowed:
                raise ValueError('Unsupported review arguments')
            if payload.get('action') not in {'accept', 'edit', 'reject', 'supersede'}:
                raise ValueError('Unsupported screen action')
            with Database(self.server.database) as db:
                if payload['action'] == 'accept':
                    row = db.conn.execute('SELECT text FROM knowledge_candidates WHERE id=?', (payload.get('candidate_id'),)).fetchone()
                    if row and isinstance(payload.get('record'), dict) and payload['record'].get('text', row['text']) != row['text']:
                        raise ValueError('Use edit for changed proposed text')
                result = review_candidate(db, **payload)
            self.respond(200, result)
        except (ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
            self.respond(400, {'error': str(exc)})
        except sqlite3.Error:
            self.respond(503, {'error': 'Memory database temporarily unavailable; refresh before retrying.'})

    def log_message(self, *args):
        pass


def make_server(database, port=8777):
    database = confined_path(database)
    if not database.is_file():
        raise ValueError('Existing memory database required')
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.database = database
    server.review_token = secrets.token_hex(32)
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8777)
    parser.add_argument('--db', default='data/memory.sqlite')
    args = parser.parse_args()
    server = make_server(args.db, args.port)
    print(f'K.V.A.S.I.R review: http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
