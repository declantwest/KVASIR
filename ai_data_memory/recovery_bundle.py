"""Versioned recovery bundles and disposable restore drills; never activate hooks."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path, PurePosixPath
import sqlite3
import tempfile
import time
from types import SimpleNamespace
from uuid import uuid4
import zipfile

from .backup import create_backup, _validate_database, _install_new
from .models import ROOT, confined_path, utc_now

FORMAT = 'ai-data-memory-recovery-v1'
MAX_BYTES = 512 * 1024 * 1024
MAX_MEMBERS = 10000
MAX_BUNDLES = 8


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _name(value):
    path = PurePosixPath(value)
    if (not value or '\\' in value or ':' in value or path.is_absolute()
            or any(p in ('', '.', '..') or p.endswith(('.', ' '))
                   or p.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL',
                       *('COM' + str(n) for n in range(1, 10)),
                       *('LPT' + str(n) for n in range(1, 10))}
                   for p in value.split('/'))):
        raise ValueError('Unsafe bundle member')
    return path.as_posix()


def _bytes(path):
    if path.is_symlink():
        raise ValueError('Bundle inputs cannot be symlinks')
    path = confined_path(path)
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('Bundle input exceeds size limit')
    return path.read_bytes()


def _write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def create_bundle(database='data/memory.sqlite', destination=None, *, journal_dir=None, include_model=False):
    folder = confined_path('backups/recovery')
    if folder.exists() and len(list(folder.glob('recovery-*.zip'))) >= MAX_BUNDLES:
        raise ValueError('Recovery bundle retention cap reached; review existing bundles before creating more')
    return _create_bundle(database, destination, journal_dir=journal_dir, include_model=include_model)


def _create_bundle(database='data/memory.sqlite', destination=None, *, journal_dir=None, include_model=False):
    """Snapshot SQLite and copy bounded filesystem artifacts without live writes.

    Journals/config are individual read snapshots, not atomic with the SQLite
    commit. Missing journal directory is explicit, never silently fabricated.
    """
    if type(include_model) is not bool:
        raise ValueError('include_model must be a boolean')
    database = confined_path(database)
    if not database.is_file():
        raise ValueError('Existing database required')
    folder = confined_path('backups/recovery')
    folder.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().replace(':', '').replace('+', '_')
    target = confined_path(destination or folder / f'recovery-{stamp}-{uuid4().hex[:8]}.zip')
    if target.suffix.lower() != '.zip':
        raise ValueError('Bundle requires .zip suffix')
    if target.exists():
        raise FileExistsError('Bundle already exists')
    journals = confined_path(journal_dir or 'logs/capture-events')
    runtime = confined_path('.build/recovery')
    runtime.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=runtime) as temp:
        temp = Path(temp)
        snapshot = temp / 'memory.sqlite'
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as conn:
            backup = create_backup(SimpleNamespace(conn=conn, path=database), snapshot)
        files = {'data/memory.sqlite': _bytes(snapshot),
                 'data/memory.sqlite.manifest.json': _bytes(Path(backup['manifest_path']))}
        if journals.exists():
            for path in sorted(journals.rglob('*')):
                if path.is_symlink():
                    raise ValueError('Journal symlinks are not allowed')
                if path.is_file():
                    files['logs/capture-events/' + path.relative_to(journals).as_posix()] = _bytes(path)
        # Source and launcher copies permit recovery without a cloud dependency.
        for path in sorted((ROOT / 'ai_data_memory').rglob('*')):
            if path.is_file() and path.suffix in {'.py', '.sql', '.pyx'}:
                files['implementation/' + path.relative_to(ROOT).as_posix()] = _bytes(path)
        source_names = {'connections.json', 'AGENTS.md', 'README.md', 'installation.json',
                        'requirements-embeddings.lock.txt', 'VERSION', 'version.json', 'CHANGELOG.md'}
        for path in sorted(ROOT.iterdir()):
            if path.is_file() and (path.suffix in {'.py', '.ps1', '.cmd'} or path.name in source_names):
                files['implementation/' + path.name] = _bytes(path)
        for directory in ('docs', 'tests'):
            for path in sorted((ROOT / directory).rglob('*')):
                if path.is_file() and path.suffix in {'.py', '.md', '.json'}:
                    files['implementation/' + path.relative_to(ROOT).as_posix()] = _bytes(path)
        for path in sorted((ROOT / 'versions').glob('*/*')):
            if path.is_file() and path.suffix in {'.json', '.zip'}:
                files['implementation/' + path.relative_to(ROOT).as_posix()] = _bytes(path)
        for name in ('index.html', 'review.html', 'kvasir.ico', 'kvasir.png'):
            path = ROOT / 'explorer' / name
            if path.is_file():
                files['implementation/explorer/' + name] = _bytes(path)
        model_manifest = ROOT / 'models' / 'embedding-model.json'
        if model_manifest.is_file():
            files['implementation/models/embedding-model.json'] = _bytes(model_manifest)
            if include_model:
                model_info = json.loads(files['implementation/models/embedding-model.json'])
                model_directory = confined_path(model_info['relative_directory'])
                for name, expected in model_info['sha256'].items():
                    path = confined_path(model_directory / name)
                    data = _bytes(path)
                    if _digest(data) != expected:
                        raise ValueError('Model payload integrity mismatch')
                    files['implementation/' + path.relative_to(ROOT).as_posix()] = data
        for scope, base in (('memory-project', ROOT), ('parent-project', ROOT.parent)):
            for name in ('config.toml', 'hooks.json'):
                path = base / '.codex' / name
                if path.is_file():
                    # Parent config is read-only input; copy bytes, never execute it.
                    if path.is_symlink() or not path.resolve().is_relative_to(base.resolve()):
                        raise ValueError('Configuration escapes project')
                    files[f'configuration/{scope}/{name}'] = path.read_bytes()
        if len(files) > MAX_MEMBERS or sum(map(len, files.values())) > MAX_BYTES:
            raise ValueError('Recovery bundle exceeds bounded size/member limit')
        manifest = {'format': FORMAT, 'created_at': utc_now(), 'database_checks': {
            key: backup[key] for key in ('schema_version', 'integrity', 'foreign_keys', 'fts', 'counts')},
            'journals': {'directory_present': journals.is_dir(),
                         'files': sum(n.startswith('logs/') for n in files)},
            'consistency': 'SQLite is a committed snapshot; journals/config are individual filesystem copies.',
            'configuration_activation': 'Archived inert; inspect paths and enable manually after recovery.',
            'files': {name: {'sha256': _digest(data), 'size_bytes': len(data)} for name, data in files.items()}}
        stage = temp / 'bundle.zip'
        with zipfile.ZipFile(stage, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in files.items():
                archive.writestr(_name(name), data)
            archive.writestr('manifest.json', json.dumps(manifest, indent=2))
        # Validate completed archive before publishing it.
        inspect_bundle(stage)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Windows rename (or non-Windows no-clobber link) follows the existing
        # backup publication contract and supports OneDrive-backed directories.
        _install_new(stage, target)
    return {'bundle_path': str(target), 'sha256': _digest(target.read_bytes()), **manifest}


def inspect_bundle(path):
    """Validate metadata, paths, bounds and every payload before extraction."""
    path = confined_path(path)
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        names = [_name(entry.filename) for entry in entries]
        if len(names) != len({name.casefold() for name in names}) or len(names) > MAX_MEMBERS + 1:
            raise ValueError('Duplicate or excessive bundle members')
        if sum(entry.file_size for entry in entries) > MAX_BYTES + 4 * 1024 * 1024:
            raise ValueError('Expanded bundle exceeds size limit')
        if any((entry.external_attr >> 16) & 0o170000 == 0o120000 for entry in entries):
            raise ValueError('Bundle symlinks are not allowed')
        manifest = json.loads(archive.read('manifest.json'))
        if manifest.get('format') != FORMAT or not isinstance(manifest.get('files'), dict):
            raise ValueError('Unsupported recovery bundle')
        if set(names) != set(manifest['files']) | {'manifest.json'}:
            raise ValueError('Manifest members differ from archive')
        for name, info in manifest['files'].items():
            _name(name)
            if name not in {'data/memory.sqlite', 'data/memory.sqlite.manifest.json'} and not name.startswith(
                    ('logs/capture-events/', 'implementation/', 'configuration/')):
                raise ValueError('Unexpected recovery payload location')
            data = archive.read(name)
            if info.get('size_bytes') != len(data) or info.get('sha256') != _digest(data):
                raise ValueError('Bundle content hash or size mismatch')
        if not {'data/memory.sqlite', 'data/memory.sqlite.manifest.json'} <= set(names):
            raise ValueError('Missing database snapshot or manifest')
    return manifest


def restore_bundle(bundle, destination):
    """Verify first, then atomically publish an entirely new inert recovery tree."""
    bundle, target = confined_path(bundle), confined_path(destination)
    if target.exists():
        raise FileExistsError('Recovery destination must be new; production overwrite is unsupported')
    manifest = inspect_bundle(bundle)
    runtime = confined_path('.build/recovery')
    runtime.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=runtime) as temp:
        stage = Path(temp) / 'restored'
        stage.mkdir()
        with zipfile.ZipFile(bundle) as archive:
            for name in manifest['files']:
                path = stage / _name(name)
                path.parent.mkdir(parents=True, exist_ok=True)
                data = archive.read(name)
                info = manifest['files'][name]
                if len(data) != info['size_bytes'] or _digest(data) != info['sha256']:
                    raise ValueError('Bundle changed during restore')
                path.write_bytes(data)
        database = stage / 'data/memory.sqlite'
        db_manifest = json.loads((stage / 'data/memory.sqlite.manifest.json').read_text(encoding='utf-8'))
        checks = _validate_database(database)
        if (db_manifest.get('sha256') != _digest(database.read_bytes())
                or db_manifest.get('size_bytes') != database.stat().st_size
                or any(manifest['database_checks'].get(k) != v for k, v in checks.items())
                or db_manifest.get('counts') != checks['counts']):
            raise ValueError('Snapshot validation differs from bundle manifests')
        _write_json(stage / 'recovery-manifest.json', manifest)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Windows rename refuses existing destinations. A newly created target
        # on any supported platform is rejected rather than merged.
        if target.exists():
            raise FileExistsError('Recovery destination appeared during validation')
        for attempt in range(4):
            try:
                stage.rename(target)
                break
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.1 * (attempt + 1))
    return {'status': 'passed', 'restored_path': str(target), 'checks': checks,
            'files_verified': len(manifest['files']), 'configuration_activated': False}


def drill(bundle=None):
    """Restore the latest bundle temporarily; keep only a small dated report."""
    if bundle is None:
        bundles = sorted(confined_path('backups/recovery').glob('recovery-*.zip'))
        if not bundles:
            raise ValueError('No recovery bundle; create one first')
        bundle = bundles[-1]
    bundle = confined_path(bundle)
    manifest = inspect_bundle(bundle)
    runtime = confined_path('.build/recovery')
    runtime.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=runtime) as temp:
        restored = restore_bundle(bundle, Path(temp) / 'restore')
        with closing(sqlite3.connect((Path(restored['restored_path']) / 'data/memory.sqlite').as_uri() + '?mode=ro', uri=True)) as conn:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            counts = {name: conn.execute('SELECT count(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0] for name in tables}
        report = {'created_at': utc_now(), 'status': 'passed', 'bundle': str(bundle),
                  'bundle_created_at': manifest['created_at'], 'bundle_sha256': _digest(bundle.read_bytes()),
                  'files_verified': restored['files_verified'], 'checks': restored['checks'],
                  'all_table_counts': counts, 'journals': manifest['journals'],
                  'temporary_restore_removed': True, 'configuration_activated': False,
                  'scope': 'Tests this archived snapshot, not current database freshness or off-device disaster recovery.'}
    reports = confined_path('evaluations/recovery-drills')
    reports.mkdir(parents=True, exist_ok=True)
    path = reports / ('drill-' + utc_now().replace(':', '').replace('+', '_') + '.json')
    _write_json(path, report)
    return {'report_path': str(path), **report}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('create')
    create.add_argument('--database', default='data/memory.sqlite')
    create.add_argument('--output')
    restore = commands.add_parser('restore')
    restore.add_argument('bundle')
    restore.add_argument('destination')
    check = commands.add_parser('drill')
    check.add_argument('--bundle')
    maintain = commands.add_parser('maintain')
    maintain.add_argument('--database', default='data/memory.sqlite')
    maintain.add_argument('--keep', type=int, default=1)
    args = parser.parse_args()
    if args.command == 'create':
        result = create_bundle(args.database, args.output)
        result = {key: result[key] for key in ('bundle_path', 'sha256', 'created_at', 'journals', 'database_checks')}
    elif args.command == 'restore':
        result = restore_bundle(args.bundle, args.destination)
    elif args.command == 'maintain':
        from .recovery_maintenance import maintain_bundles
        result = maintain_bundles(args.database, keep=args.keep)
    else:
        result = drill(args.bundle)
    print(json.dumps(result, indent=2))
    if result.get('status') == 'partial_cleanup':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
