"""Read-only Market Lens ingestion; snapshots and manifests stay in memory root."""
import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .catalog import generate_catalog
from .importer import import_payload
from .models import ROOT, ChatInput, confined_path, stable_id, utc_now

PROJECT_ID = stable_id('project', 'market-lens')
EXCLUDED = {'.git', '.venv', 'venv', '__pycache__', 'node_modules', '.build-tools',
            'build', 'release', 'backups', '.codex', '.pytest_cache'}
TEXT = {'.py', '.pyw', '.md', '.txt', '.json', '.jsonl', '.csv', '.tsv', '.html',
        '.css', '.js', '.ts', '.sql', '.toml', '.yaml', '.yml', '.ps1', '.cmd', '.vbs', '.svg'}
SECRET_KEYS = {'api_key', 'api_secret', 'secret_key', 'access_token', 'refresh_token',
               'password', 'private_key', 'client_secret', 'alpaca_key', 'alpaca_secret'}


def has_json_secrets(value):
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).lower().replace('-', '_')
            if (normalized in SECRET_KEYS or normalized.endswith(('_api_key', '_api_secret', '_access_token'))) and isinstance(item, str) and item.strip():
                return True
            if has_json_secrets(item):
                return True
    elif isinstance(value, list):
        return any(has_json_secrets(item) for item in value)
    return False


def ensure_project(db):
    with db.transaction() as conn:
        conn.execute('INSERT OR IGNORE INTO projects VALUES (?,?,?,?,?)',
                     (PROJECT_ID, 'Market Lens', 'App and formula research shared memory', utc_now(), utc_now()))


def outline(value, depth=0):
    """Schema and boundary records aid discovery without claiming full indexing."""
    if depth > 3:
        return {'type': type(value).__name__, 'count': len(value)} if isinstance(value, (list, dict)) else value
    if isinstance(value, list):
        return {'count': len(value), 'first': outline(value[0], depth + 1) if value else None,
                'last': outline(value[-1], depth + 1) if value else None}
    if isinstance(value, dict):
        return {str(k): outline(v, depth + 1) for k, v in list(value.items())[:40]}
    return value if not isinstance(value, str) or len(value) < 300 else value[:300] + '[partial]'


def walk_files(root):
    for directory, folders, files in os.walk(root, followlinks=False):
        folders[:] = sorted(f for f in folders if f not in EXCLUDED and
                            not f.startswith(('tmp-', 'test-', 'delivery-')) and
                            not (Path(directory) / f).is_symlink())
        for name in sorted(files):
            path = Path(directory) / name
            if not path.is_symlink() and root in path.resolve().parents:
                yield path


def snapshot_file(path, label, storage):
    """Keep full bytes; large data receives an explicitly partial search preview."""
    before = path.stat()
    if path.name.startswith('.env') or path.suffix.lower() in {'.pem', '.key', '.pfx', '.lock', '.log', '.pyc'}:
        return None, 'excluded_sensitive_or_transient'
    raw = path.read_bytes()
    after = path.stat()
    if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
        return None, 'changed_during_read'
    digest = hashlib.sha256(raw).hexdigest()
    text = None
    parsed = None
    if path.suffix.lower() in TEXT:
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeError:
            pass
    if text is not None and path.suffix.lower() == '.json':
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            pass
        if parsed is not None and has_json_secrets(parsed):
            return None, 'excluded_credential_fields'
    blob = storage / 'objects' / digest[:2] / digest
    blob.parent.mkdir(parents=True, exist_ok=True)
    if not blob.exists():
        blob.write_bytes(raw)
    test = any(part.lower() in {'tests', 'validation'} or
               any(word in part.lower() for word in ('synthetic', 'demo', 'self-test')) for part in path.parts)
    data = path.suffix.lower() in {'.json', '.jsonl', '.csv', '.tsv', '.parquet', '.sqlite', '.db'}
    category = 'test_or_demo' if test else 'stored_data_or_report' if data else 'app_source_or_asset'
    metadata = {'format': 'local-file-snapshot-v1', 'workspace': label, 'original_path': str(path),
                'sha256': digest, 'bytes': len(raw), 'snapshot_path': str(blob.relative_to(ROOT)),
                'category': category, 'source_mtime_ns': after.st_mtime_ns,
                'verification': 'unverified', 'historical_snapshot': True}
    preview_limit = 4000 if data else 500000
    preview = text[:preview_limit] if text is not None else ''
    metadata['partial'] = text is None or len(text) > preview_limit
    descriptor = dict(metadata)
    if isinstance(parsed, dict):
        descriptor['top_level_keys'] = list(parsed)[:100]
        descriptor['list_lengths'] = {k: len(v) for k, v in parsed.items() if isinstance(v, list)}
    elif isinstance(parsed, list):
        descriptor['row_count'] = len(parsed)
    if parsed is not None:
        descriptor['structural_outline_partial'] = outline(parsed)
    if path.suffix.lower() in {'.csv', '.tsv', '.jsonl'} and text is not None:
        descriptor['line_count'] = len(text.splitlines())
    content = json.dumps(descriptor, ensure_ascii=False, sort_keys=True) + '\n'
    content += ('PARTIAL SEARCH PREVIEW; full bytes are in snapshot_path.\n' if metadata['partial'] else 'FULL TEXT SNAPSHOT\n')
    content += 'Stored file evidence is unverified; observations, forecasts and test data must not be conflated.\n' + preview
    updated = datetime.fromtimestamp(after.st_mtime, timezone.utc).isoformat()
    record = ChatInput(external_id=path.as_uri(), title=f'{label}: {path.name}',
                       provider='market-lens-file', project_id=PROJECT_ID,
                       source_uri=path.as_uri(), updated_at=updated, metadata=metadata,
                       messages=[{'role': 'unknown', 'text': content, 'created_at': updated}])
    return (record, metadata), None


def sync_files(db, roots, *, storage='imports/market_lens_files'):
    storage = confined_path(storage)
    storage.mkdir(parents=True, exist_ok=True)
    ensure_project(db)
    entries, skipped, failures, counts = [], [], [], Counter()
    pending = []
    def flush():
        if not pending:
            return
        result = import_payload(db, pending, provider='market-lens-file', source_uri='local:market-lens-files')
        counts.update({k: result[k] for k in ('imported', 'unchanged', 'failed')})
        failures.extend(result['errors'])
        for item in result['items']:
            with db.transaction() as conn:
                conn.execute("UPDATE sources SET kind='file' WHERE id=?", (item['source_id'],))
                from .automatic_index import index_source_automatically
                index_source_automatically(db,item['source_version_id'],force=True)
                from .working_memory_runtime import ingest_source
                ingest_source(db,item['source_version_id'])
            generate_catalog(db, item['source_version_id'])
        pending.clear()
    for label, directory in roots:
        root = Path(directory).resolve()
        if not root.is_dir():
            failures.append({'root': str(root), 'error': 'missing_root'})
            continue
        for path in walk_files(root):
            try:
                result, reason = snapshot_file(path, label, storage)
                if reason:
                    skipped.append({'path': str(path), 'reason': reason})
                    continue
                record, metadata = result
                entries.append(metadata)
                pending.append(record)
                if len(pending) >= 100:
                    flush()
            except (OSError, ValueError) as exc:
                failures.append({'path': str(path), 'error': type(exc).__name__})
    flush()
    report = {'created_at': utc_now(), 'project_id': PROJECT_ID, 'counts': dict(counts),
              'files': len(entries), 'categories': dict(Counter(e['category'] for e in entries)),
              'unique_objects': len({e['sha256'] for e in entries}),
              'source_bytes': sum(e['bytes'] for e in entries), 'entries': entries,
              'skipped': skipped, 'failures': failures,
              'limitations': ['Local historical snapshots, not fresh market quotes.',
                              'Large data and binary files are fully archived but only descriptors/previews are searched.',
                              'Excluded dependency/build/backup/transient directories; no private environment/key files.']}
    report_path = storage / ('manifest-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json')
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report_path, report


def main():
    import argparse
    from .database import Database

    parser = argparse.ArgumentParser(description='Index explicitly selected Market Lens source folders.')
    parser.add_argument('roots', nargs='+', type=Path)
    args = parser.parse_args()
    roots = [(path.name, path.resolve()) for path in args.roots]
    with Database() as db:
        path, report = sync_files(db, roots)
    print(json.dumps({'manifest': str(path), **{k: report[k] for k in
                     ('counts', 'files', 'categories', 'unique_objects', 'source_bytes')},
                     'skipped': len(report['skipped']), 'failures': len(report['failures'])}))


if __name__ == '__main__':
    main()
