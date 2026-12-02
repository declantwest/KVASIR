"""Versioned local float32 vectors and durable per-configuration indexing jobs."""
import hashlib
import json
import math
import struct
import time

from .models import stable_id, utc_now


def register_config(db, model_id, model_revision, dimensions, preparation_version, options=None):
    if any(not isinstance(v, str) or not v.strip() for v in (model_id, model_revision, preparation_version)):
        raise ValueError('Model ID, immutable revision and preparation version required')
    if type(dimensions) is not int or not 1 <= dimensions <= 65536:
        raise ValueError('Invalid embedding dimensions')
    encoded = json.dumps({'vector_normalization': 'l2-float32-v1', **(options or {})}, sort_keys=True, separators=(',', ':'), allow_nan=False)
    config_id = stable_id('embedding_config', model_id, model_revision, str(dimensions), preparation_version, encoded)
    with db.transaction() as conn:
        conn.execute('INSERT OR IGNORE INTO embedding_configs VALUES(?,?,?,?,?,?,?)',
                     (config_id, model_id, model_revision, dimensions, preparation_version, encoded, utc_now()))
    return get_config(db, config_id)


def get_config(db, config_id=None):
    if config_id is None:
        row = db.conn.execute('SELECT active_config_id FROM embedding_settings WHERE singleton=1').fetchone()
        config_id = row[0] if row else None
    row = db.conn.execute('SELECT * FROM embedding_configs WHERE id=?', (config_id,)).fetchone()
    return dict(row) if row else None


def activate_config(db, config_id, mode='hybrid'):
    if not get_config(db, config_id) or mode not in ('keyword', 'vector', 'hybrid'):
        raise ValueError('Known configuration and valid search mode required')
    with db.transaction() as conn:
        conn.execute('UPDATE embedding_settings SET active_config_id=?,search_mode=?,updated_at=? WHERE singleton=1',
                     (config_id, mode, utc_now()))


def save_prepared(db, item):
    text = item['embedded_text']
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Nonempty embedding input required')
    digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
    if digest != item['text_hash']:
        raise ValueError('Embedded text hash mismatch')
    if type(item['chunk_index']) is not int or item['chunk_index'] < 0:
        raise ValueError('Invalid chunk index')
    # Reject mismatched contextual provenance before persisting derived text.
    context_ids = item.get('context_passage_ids', [])
    for context_id in context_ids:
        row = db.conn.execute('SELECT source_version_id FROM passages WHERE id=?', (context_id,)).fetchone()
        if not row or row[0] != item['source_version_id']:
            raise ValueError('Context passage must belong to the same immutable source version')
    prepared_id = stable_id('embedding_prepared', item['passage_id'], item['preparation_version'],
                            str(item['chunk_index']), digest)
    original = db.conn.execute('SELECT text FROM passages WHERE id=?', (item['passage_id'],)).fetchone()
    start, end = item.get('start_char', 0), item.get('end_char', len(item['original_text']))
    if not original or original[0][start:end] != item['original_text']:
        raise ValueError('Original chunk offsets must match stored passage text')
    values = (prepared_id, item['passage_id'], item['source_version_id'], item['source_id'],
              item.get('project_id'), item['role'], item['chunk_index'], start, end, item['preparation_version'],
              item['original_text'], text, digest, json.dumps(context_ids), utc_now())
    with db.transaction() as conn:
        conn.execute('''INSERT OR IGNORE INTO embedding_prepared
            (id,passage_id,source_version_id,source_id,project_id,role,chunk_index,
             start_char,end_char,preparation_version,original_text,embedded_text,
             text_hash,context_passage_ids_json,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', values)
    return prepared_id


def encode_vector(vector, dimensions):
    values = [float(v) for v in vector]
    if len(values) != dimensions or not all(math.isfinite(v) for v in values):
        raise ValueError('Vector dimensions or finite values invalid')
    norm = math.sqrt(sum(v*v for v in values))
    if norm <= 1e-12:
        raise ValueError('Zero vector cannot be indexed')
    return struct.pack('<' + 'f'*dimensions, *(v/norm for v in values))


def decode_vector(blob, dimensions):
    if len(blob) != dimensions * 4:
        raise ValueError('Stored vector byte length mismatch')
    vector = list(struct.unpack('<' + 'f'*dimensions, blob))
    if not all(math.isfinite(v) for v in vector):
        raise ValueError('Stored vector contains nonfinite values')
    return vector


def store_vector(db, prepared_id, config_id, vector):
    config = get_config(db, config_id)
    if not config:
        raise ValueError('Unknown embedding configuration')
    blob = encode_vector(vector, config['dimensions'])
    with db.transaction() as conn:
        cursor = conn.execute('INSERT OR IGNORE INTO passage_embeddings VALUES(?,?,?,?,?,?,?)',
                              (prepared_id, config_id, config['dimensions'], blob, utc_now(), 'ready', None))
    return bool(cursor.rowcount)


def _eligibility(project_id, include_history):
    clauses, params = [], []
    if project_id is not None:
        clauses.append('(c.project_id=? OR pr.name=? COLLATE NOCASE)')
        params += [project_id, project_id]
    if not include_history:
        clauses.append('h.source_version_id=p.source_version_id')
    return (' AND ' + ' AND '.join(clauses) if clauses else ''), params


PASSAGE_FROM = '''FROM passages p JOIN source_versions v ON v.id=p.source_version_id
 JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id
 LEFT JOIN projects pr ON pr.id=c.project_id LEFT JOIN source_heads h ON h.source_id=s.id'''


def enqueue_jobs(db, config_id, project_id=None, include_history=True):
    if not get_config(db, config_id):
        raise ValueError('Unknown embedding configuration')
    where, params = _eligibility(project_id, include_history)
    now = utc_now()
    with db.transaction() as conn:
        before = conn.total_changes
        conn.execute('''INSERT OR IGNORE INTO embedding_jobs
          (passage_id,config_id,status,enqueued_at,updated_at)
          SELECT p.id,?,CASE WHEN p.role IN ('system','tool') OR length(trim(p.text))=0
          THEN 'excluded' ELSE 'pending' END,?,? ''' + PASSAGE_FROM + ' WHERE 1=1' + where,
                     [config_id, now, now, *params])
        return conn.total_changes-before


def claim_jobs(db, config_id, owner, limit=32, lease_seconds=300):
    if not isinstance(owner, str) or not owner or type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError('Owner and bounded batch limit required')
    if not 1 <= lease_seconds <= 86400:
        raise ValueError('Invalid lease duration')
    now = time.time()
    with db.transaction() as conn:
        rows = conn.execute('''SELECT * FROM embedding_jobs WHERE config_id=?
          AND ((status='pending' AND next_attempt_at<=?) OR (status='running' AND lease_until<=?))
          ORDER BY enqueued_at,passage_id LIMIT ?''', (config_id, now, now, limit)).fetchall()
        for row in rows:
            conn.execute('''UPDATE embedding_jobs SET status='running',attempts=attempts+1,
              lease_owner=?,lease_until=?,updated_at=? WHERE passage_id=? AND config_id=?''',
                         (owner, now+lease_seconds, utc_now(), row['passage_id'], config_id))
        return [dict(conn.execute('SELECT * FROM embedding_jobs WHERE passage_id=? AND config_id=?',
                                (r['passage_id'], config_id)).fetchone()) for r in rows]


def complete_job(db, passage_id, config_id, owner, status='ready'):
    if status not in ('ready', 'excluded'):
        raise ValueError('Invalid successful job status')
    with db.transaction() as conn:
        changed = conn.execute('''UPDATE embedding_jobs SET status=?,lease_owner=NULL,lease_until=NULL,
          error=NULL,updated_at=? WHERE passage_id=? AND config_id=? AND status='running' AND lease_owner=?''',
                              (status, utc_now(), passage_id, config_id, owner)).rowcount
        if not changed:
            raise ValueError('Embedding job lease no longer owned')


def fail_job(db, passage_id, config_id, owner, error, retry_delay=30, max_attempts=3):
    with db.transaction() as conn:
        changed = conn.execute('''UPDATE embedding_jobs SET
          status=CASE WHEN attempts>=? THEN 'failed' ELSE 'pending' END,
          lease_owner=NULL,lease_until=NULL,next_attempt_at=?,error=?,updated_at=?
          WHERE passage_id=? AND config_id=? AND status='running' AND lease_owner=?''',
                              (max_attempts, time.time()+retry_delay, str(error)[:2000], utc_now(),
                               passage_id, config_id, owner)).rowcount
        if not changed:
            raise ValueError('Embedding job lease no longer owned')


def retry_failed(db, config_id):
    with db.transaction() as conn:
        return conn.execute("UPDATE embedding_jobs SET status='pending',next_attempt_at=0,updated_at=? WHERE config_id=? AND status='failed'",
                            (utc_now(), config_id)).rowcount


def coverage(db, config_id, project_id=None, include_history=False):
    where, params = _eligibility(project_id, include_history)
    rows = db.conn.execute('''SELECT j.status,count(*) n ''' + PASSAGE_FROM + '''
      LEFT JOIN embedding_jobs j ON j.passage_id=p.id AND j.config_id=? WHERE 1=1''' + where +
                           ' GROUP BY j.status', [config_id, *params]).fetchall()
    result = {'indexed': 0, 'pending': 0, 'running': 0, 'failed': 0, 'excluded': 0, 'unqueued': 0}
    mapping = {'ready': 'indexed', None: 'unqueued'}
    for row in rows:
        result[mapping.get(row['status'], row['status'])] = row['n']
    result['total'] = sum(result.values())
    result['config_id'] = config_id
    result['include_history'] = bool(include_history)
    return result
