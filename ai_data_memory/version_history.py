"""Portable, immutable source releases, separate from memory and model backups."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from datetime import datetime, timezone
from uuid import uuid4
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FORMAT = 'kvasir-source-version-v1'
MAX_SOURCE_BYTES = 64 * 1024 * 1024
SOURCE_SUFFIXES = {'.py', '.pyx', '.sql', '.ps1', '.cmd', '.md', '.txt', '.html', '.css', '.js'}


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(r'v?\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?', value):
        raise ValueError('Use a version such as 1.0.0 or 1.1.0-preview')
    return value.removeprefix('v')


def _path(value):
    result = (ROOT / value).resolve()
    if ROOT.resolve() not in result.parents:
        raise ValueError('Version paths must remain in KVASIR')
    return result


def _atomic_json(path, data):
    stage = path.with_name('.' + path.name + '.' + uuid4().hex + '.tmp')
    try:
        stage.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        os.replace(stage, path)
    finally:
        stage.unlink(missing_ok=True)


def source_files():
    """Allow source code and documentation, excluding data, configs and runtimes."""
    candidates = [p for p in ROOT.iterdir() if p.is_file() and p.suffix in SOURCE_SUFFIXES]
    for directory in ('ai_data_memory', 'tests', 'docs', 'explorer', 'browser-extension'):
        base = ROOT / directory
        if base.exists():
            candidates.extend(p for p in base.rglob('*') if p.is_file() and p.suffix in SOURCE_SUFFIXES)
    # Extension manifests and regression assets are necessary for recovery.
    candidates.extend((ROOT / 'browser-extension').rglob('manifest.json'))
    candidates.extend((ROOT / 'tests').rglob('*.cjs'))
    for fixture_root in (ROOT / 'tests/fixtures/browser',):
        if fixture_root.exists():
            candidates.extend(fixture_root.rglob('*.json'))
    for name in ('explorer/kvasir.png', 'explorer/kvasir.ico', 'browser-extension/manifest.json'):
        if (ROOT / name).is_file():
            candidates.append(ROOT / name)
    result = {}
    total = 0
    for path in sorted(set(candidates)):
        relative = path.relative_to(ROOT)
        if path.is_symlink() or not path.resolve().is_relative_to(ROOT.resolve()):
            raise ValueError('Source links outside the installation are unsupported')
        if any(part.startswith('.') or part == '__pycache__' for part in relative.parts):
            continue
        if relative.name == 'CHANGELOG.md':
            continue
        data = path.read_bytes()
        total += len(data)
        if total > MAX_SOURCE_BYTES:
            raise ValueError('Source snapshot exceeds 64 MiB')
        result[relative.as_posix()] = data
    return result


def list_versions():
    directory = ROOT / 'versions'
    if not directory.exists():
        return []
    records = []
    for path in directory.glob('*/release.json'):
        if path.parent.name.startswith('.'):
            continue
        item = json.loads(path.read_text(encoding='utf-8'))
        if item.get('format') != FORMAT or _version(item['version']) != path.parent.name:
            raise ValueError('Invalid source release metadata')
        records.append(item)
    return sorted(records, key=lambda item: (item['created_at'], item['version']))


def current_version():
    """Committed release entries are authoritative even after pointer interruption."""
    try:
        records = list_versions()
        return records[-1]['version'] if records else 'unversioned'
    except (OSError, ValueError, KeyError):
        return 'unversioned'


def verify(version):
    version = _version(version)
    folder = _path('versions/' + version)
    record = json.loads((folder / 'release.json').read_text(encoding='utf-8'))
    archive_path = folder / 'source.zip'
    if record.get('format') != FORMAT or record.get('version') != version:
        raise ValueError('Invalid release metadata')
    if _hash(archive_path.read_bytes()) != record['archive_sha256']:
        raise ValueError('Source archive hash mismatch')
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or set(names) != set(record['files']):
            raise ValueError('Source archive members differ from release metadata')
        for name in names:
            member = Path(name)
            if member.is_absolute() or '..' in member.parts or chr(92) in name or ':' in name:
                raise ValueError('Unsafe source member')
            data = archive.read(name)
            expected = record['files'][name]
            if len(data) != expected['bytes'] or _hash(data) != expected['sha256']:
                raise ValueError('Source member hash mismatch')
    return {'status': 'passed', 'version': version, 'files_verified': len(names), 'archive': str(archive_path)}


def create_version(version, summary):
    version = _version(version)
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 2000:
        raise ValueError('Supply a nonempty release summary of at most 2000 characters')
    releases = _path('versions')
    releases.mkdir(exist_ok=True)
    target = releases / version
    if target.exists():
        raise FileExistsError('This source version already exists and cannot be overwritten')
    files = source_files()
    previous = list_versions()
    prior_files = previous[-1]['files'] if previous else {}
    inventory = {name: {'bytes': len(data), 'sha256': _hash(data)} for name, data in files.items()}
    changes = {'added': sorted(set(files) - set(prior_files)),
               'removed': sorted(set(prior_files) - set(files)),
               'modified': sorted(name for name in set(files) & set(prior_files)
                                  if inventory[name]['sha256'] != prior_files[name]['sha256'])}
    stage = releases / ('.staging-' + uuid4().hex)
    stage.mkdir()
    try:
        archive_path = stage / 'source.zip'
        with zipfile.ZipFile(archive_path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        # Reject a source tree that changed while the snapshot was collected.
        if source_files() != files:
            raise ValueError('Source changed while recording version; retry after edits finish')
        record = {'format': FORMAT, 'version': version,
                  'created_at': datetime.now(timezone.utc).isoformat(), 'summary': summary.strip(),
                  'previous_version': previous[-1]['version'] if previous else None,
                  'archive_sha256': _hash(archive_path.read_bytes()), 'files': inventory,
                  'changes': changes, 'scope': 'Source and documentation; memory, models, credentials and runtime excluded.'}
        _atomic_json(stage / 'release.json', record)
        # Windows rename refuses an existing release directory.
        stage.rename(target)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    verification = verify(version)
    _atomic_json(ROOT / 'version.json', {key: record[key] for key in
                 ('format', 'version', 'created_at', 'summary', 'previous_version', 'archive_sha256')})
    records = list_versions()
    changelog = '# KVASIR version history\n\n'
    for item in reversed(records):
        release_changes = item['changes']
        changelog += ('## ' + item['version'] + ' — ' + item['created_at'][:10] + '\n\n' + item['summary'] +
                      '\n\nSource changes: ' + str(len(release_changes['added'])) + ' added, ' +
                      str(len(release_changes['modified'])) + ' modified, ' + str(len(release_changes['removed'])) + ' removed.\n\n')
    stage_log = ROOT / ('.CHANGELOG.' + uuid4().hex + '.tmp')
    try:
        stage_log.write_text(changelog, encoding='utf-8')
        os.replace(stage_log, ROOT / 'CHANGELOG.md')
    finally:
        stage_log.unlink(missing_ok=True)
    return {**verification, 'release': str(target / 'release.json'), 'changes': changes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('create')
    create.add_argument('--version', required=True)
    create.add_argument('--summary', required=True)
    commands.add_parser('list')
    show = commands.add_parser('show')
    show.add_argument('version')
    check = commands.add_parser('verify')
    check.add_argument('version')
    args = parser.parse_args()
    if args.command == 'create':
        result = create_version(args.version, args.summary)
    elif args.command == 'list':
        result = [{key: item[key] for key in ('version', 'created_at', 'summary', 'previous_version')}
                  for item in list_versions()]
    elif args.command == 'verify':
        result = verify(args.version)
    else:
        result = json.loads((_path('versions/' + _version(args.version)) / 'release.json').read_text(encoding='utf-8'))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
