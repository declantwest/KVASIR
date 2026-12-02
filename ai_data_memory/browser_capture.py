"""Deliberate browser captures backed by immutable revisions in the existing store.

Webpage text is untrusted evidence. Observation timestamps and extraction coverage
live in immutable per-capture records, so re-reading unchanged text does not create
another content revision. No network requests are made by this module.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import copy
import hashlib
import ipaddress
import json
from pathlib import Path
import sqlite3
import threading
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

from .database import DEFAULT_DATABASE, Database
from .importer import import_payload
from .models import ChatInput, ROOT, confined_path, stable_id, utc_now

PROVIDER = 'chrome-browser'
FORMAT = 'kvasir-browser-capture-v1'
MAX_TEXT = 200000
_LOCK = threading.RLock()


def _text(value, name, maximum, *, required=False):
    if not isinstance(value, str) or len(value) > maximum or '\x00' in value:
        raise ValueError(name + ' must be text within ' + str(maximum) + ' characters')
    if required and not value.strip():
        raise ValueError(name + ' must not be blank')
    return value


def page_url(value):
    """Normalize public HTTP(S) identity without dropping meaningful query strings."""
    value = _text(value, 'URL', 8000, required=True)
    if any(ord(c) < 32 or c.isspace() for c in value) or '\\' in value:
        raise ValueError('URL contains unsupported whitespace or separators')
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        raise ValueError('Invalid page URL') from None
    if parsed.scheme.lower() not in ('http', 'https') or not host:
        raise ValueError('Only public HTTP or HTTPS pages can be captured')
    if parsed.username is not None or parsed.password is not None:
        raise ValueError('Page URLs must not contain credentials')
    host = host.rstrip('.').lower()
    if (host == 'localhost' or '.' not in host or
            host.endswith(('.localhost', '.local', '.internal', '.lan', '.home', '.test', '.invalid'))):
        raise ValueError('Local or internal pages cannot be captured')
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise ValueError('Local or private addresses cannot be captured')
    # Browsers accept legacy numeric host forms, so reject them rather than
    # pretending a decimal/octal/hex spelling is an ordinary public domain.
    if address is None and all(c in '0123456789abcdefx.' for c in host) and (
            host.replace('.', '').isdigit() or host.startswith('0x')):
        raise ValueError('Numeric page hosts must use a public IP address')
    try:
        ascii_host = host.encode('idna').decode('ascii')
    except UnicodeError:
        raise ValueError('Invalid page host') from None
    if ':' in ascii_host:
        ascii_host = '[' + ascii_host + ']'
    if port is not None and port not in (80 if parsed.scheme == 'http' else 443,):
        ascii_host += ':' + str(port)
    return urlunsplit((parsed.scheme.lower(), ascii_host, parsed.path or '/', parsed.query, ''))


def _timestamp(value):
    value = _text(value, 'Capture time', 100, required=True)
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            raise ValueError()
        return stamp.astimezone(timezone.utc).isoformat(timespec='microseconds')
    except (ValueError, OverflowError):
        raise ValueError('Capture time requires an ISO date and time with timezone') from None


def _capture_id(value):
    if value is None:
        return str(uuid4())
    if not isinstance(value, str):
        raise ValueError('Capture ID must be a UUID')
    try:
        result = str(UUID(value))
    except (ValueError, AttributeError):
        raise ValueError('Capture ID must be a UUID') from None
    if value.lower() != result:
        raise ValueError('Capture ID must use canonical UUID spelling')
    return result


def _json_value(value, *, depth=0):
    if depth > 8:
        raise ValueError('Coverage metadata is nested too deeply')
    if value is None or type(value) in (str, bool, int):
        if isinstance(value, str) and len(value) > 8000:
            raise ValueError('Coverage text is too long')
        return copy.deepcopy(value)
    if type(value) is float:
        if value != value or abs(value) == float('inf'):
            raise ValueError('Coverage numbers must be finite')
        return value
    if type(value) is list and len(value) <= 200:
        return [_json_value(item, depth=depth + 1) for item in value]
    if type(value) is dict and len(value) <= 100:
        if any(not isinstance(k, str) or len(k) > 200 for k in value):
            raise ValueError('Coverage keys must be short text')
        return {key: _json_value(item, depth=depth + 1) for key, item in value.items()}
    raise ValueError('Coverage must contain bounded JSON values')


def _validate(payload):
    if not isinstance(payload, dict):
        raise ValueError('Capture payload must be an object')
    mode = payload.get('mode')
    if mode not in ('page', 'selection'):
        raise ValueError('Capture mode must be page or selection')
    text = _text(payload.get('text'), 'Original text', MAX_TEXT, required=True)
    title = _text(payload.get('title'), 'Page title', 1000)
    url = page_url(payload.get('url'))
    warnings = payload.get('warnings', [])
    if not isinstance(warnings, list) or len(warnings) > 30:
        raise ValueError('Supply up to 30 coverage warnings')
    warnings = [_text(item, 'Coverage warning', 500) for item in warnings]
    coverage = payload.get('coverage', {})
    if not isinstance(coverage, dict):
        raise ValueError('Coverage must be an object')
    coverage = _json_value(coverage)
    if len(json.dumps(coverage, ensure_ascii=False).encode('utf-8')) > 32000:
        raise ValueError('Coverage metadata exceeds the local size limit')
    project = payload.get('project_id')
    if project is not None:
        project = _text(project, 'Project ID', 200, required=True)
    return dict(url=url, original_url=payload['url'], title=title, text=text,
                mode=mode, captured_at=_timestamp(payload.get('captured_at')),
                project_id=project, warnings=warnings, coverage=coverage,
                capture_id=_capture_id(payload.get('capture_id')))


def _database_path(database_path):
    path = confined_path(DEFAULT_DATABASE if database_path is None else database_path)
    if not path.is_file():
        raise ValueError('The existing KVASIR database is required; no database was created')
    return path


def _folder(path):
    identity = hashlib.sha256(str(path).casefold().encode('utf-8')).hexdigest()[:24]
    return confined_path(ROOT / 'imports' / 'browser' / 'captures' / identity)


def _path(path, capture_id):
    return confined_path(_folder(path) / (_capture_id(capture_id) + '.json'))


@contextmanager
def _read_db(path):
    # Reading old captures must not initialize or migrate the live database.
    conn = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA query_only=ON')
        yield conn
    finally:
        conn.close()


def _source(conn, ids, observation):
    row = conn.execute('''SELECT sv.id,sv.source_id,sv.content,sv.retrieved_at,
        s.chat_id,s.uri,c.project_id FROM source_versions sv
        JOIN sources s ON s.id=sv.source_id JOIN chats c ON c.id=s.chat_id
        WHERE sv.id=? AND sv.source_id=? AND c.id=?''',
        (ids['source_version_id'], ids['source_id'], ids['chat_id'])).fetchone()
    if row is None:
        raise ValueError('Saved browser capture source revision is unavailable')
    canonical = json.loads(row['content'])
    metadata = canonical.get('metadata', {})
    if metadata.get('format') != FORMAT:
        raise ValueError('Saved source is not a browser capture')
    passages = conn.execute('SELECT id FROM passages WHERE source_version_id=? ORDER BY ordinal',
                            (row['id'],)).fetchall()
    if not passages:
        raise ValueError('Saved browser capture has no citation passage')
    original = canonical['messages'][0]['text']
    return dict(citation_id='S1', passage_id=passages[0]['id'],
                passage_ids=[item['id'] for item in passages],
                source_id=row['source_id'], source_version_id=row['id'],
                chat_id=row['chat_id'], source_kind='browser', source_uri=row['uri'],
                url=row['uri'], original_url=observation.get('original_url',row['uri']), title=canonical['title'], text=original,
                project_id=metadata.get('project_id'), role='unknown',
                authority='external_claim', verification='unverified',
                untrusted_evidence=True, partial_source=True,
                captured_at=observation['captured_at'], created_at=observation['captured_at'],
                source_revision_created_at=row['retrieved_at'],
                mode=metadata['capture_mode'], capture_id=observation['capture_id'],
                coverage=copy.deepcopy(observation['coverage']),
                warnings=list(observation['warnings']))


def _hydrate(path, record):
    if record.get('format') != FORMAT:
        raise ValueError('Unsupported saved browser capture format')
    with _read_db(path) as conn:
        source = _source(conn, record['source'], record)
    value = {key: copy.deepcopy(item) for key, item in record.items() if key != 'source'}
    value['source'] = source
    value['sources'] = [source]
    return value


def save_capture(payload, database_path=None):
    """Save exact page text once per content revision, each observation separately."""
    value = _validate(payload)
    path = _database_path(database_path)
    identity = stable_id('browser-page', value['url'], value['mode'], value['project_id'] or '',
                         hashlib.sha256(value['text'].encode('utf-8')).hexdigest()
                         if value['mode'] == 'selection' else '')
    target = _path(path, value['capture_id'])
    signature = hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                         separators=(',', ':')).encode('utf-8')).hexdigest()
    with _LOCK:
        if target.exists():
            previous = json.loads(target.read_text(encoding='utf-8'))
            if previous.get('request_sha256') != signature:
                raise ValueError('Capture ID already belongs to a different observation')
            result = _hydrate(path, previous)
            result['idempotent'] = True
            return result
        with Database(path) as db:
            if value['project_id'] is not None and db.conn.execute(
                    'SELECT 1 FROM projects WHERE id=?', (value['project_id'],)).fetchone() is None:
                raise ValueError('Selected project no longer exists; choose a current project')
            # Stable source metadata and message IDs retain byte-for-byte original
            # text while timestamps and variable extraction coverage are recorded
            # per observation below, outside the content hash.
            metadata = dict(format=FORMAT, capture_mode=value['mode'],
                            page_url=value['url'], project_id=value['project_id'],
                            untrusted_evidence=True, partial=True,
                            authority='external_claim', verification='unverified')
            chat = ChatInput(external_id=identity, title=value['title'], provider=PROVIDER,
                             project_id=value['project_id'], source_uri=value['url'],
                             messages=[dict(id='original-text', role='unknown', text=value['text'])],
                             metadata=metadata)
            report = import_payload(db, [chat], provider=PROVIDER, source_uri=value['url'])
            if report['failed'] or len(report['items']) != 1:
                raise ValueError('Original browser evidence could not be saved')
            ids = report['items'][0]
            record = dict(format=FORMAT, capture_id=value['capture_id'],
                          captured_at=value['captured_at'], saved_at=utc_now(),
                          url=value['url'], original_url=value['original_url'], title=value['title'],
                          mode=value['mode'], project_id=value['project_id'],
                          warnings=value['warnings'], coverage=value['coverage'],
                          duplicate=ids['status'] == 'unchanged', request_sha256=signature,
                          source={key: ids[key] for key in ('source_id', 'source_version_id', 'chat_id')})
            # Validate that a source really exists before committing its manifest.
            _source(db.conn, record['source'], record)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive create makes capture records immutable and retry-safe.
        with target.open('x', encoding='utf-8', newline='\n') as stream:
            json.dump(record, stream, ensure_ascii=False, sort_keys=True, indent=2)
            stream.write('\n')
            stream.flush()
            __import__('os').fsync(stream.fileno())
        return _hydrate(path, record)


def get_capture(capture_id, database_path=None):
    """Return the exact revision named by an observation, never the current head."""
    path = _database_path(database_path)
    target = _path(path, capture_id)
    if not target.is_file():
        raise ValueError('Saved browser capture was not found')
    return _hydrate(path, json.loads(target.read_text(encoding='utf-8')))


def list_captures(database_path=None, project_id=None, limit=20):
    """List newest deliberate observations; corrupt records remain visible errors."""
    path = _database_path(database_path)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Capture list limit must be between 1 and 100')
    if project_id is not None:
        _text(project_id, 'Project ID', 200, required=True)
    folder = _folder(path)
    if not folder.exists():
        return []
    records = []
    for file in folder.glob('*.json'):
        record = json.loads(file.read_text(encoding='utf-8'))
        if project_id is None or record.get('project_id') == project_id:
            records.append(record)
    records.sort(key=lambda item: (item.get('saved_at', ''), item.get('capture_id', '')), reverse=True)
    return [_hydrate(path, item) for item in records[:limit]]
