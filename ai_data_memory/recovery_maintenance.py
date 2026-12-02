"""Create and restore a new recovery bundle before pruning older archives."""
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4
import zipfile

from .backup import _install_new
from .models import confined_path, utc_now
from .recovery_bundle import MAX_BUNDLES, _create_bundle, drill

BUNDLE_DIRECTORY = "backups/recovery"
STAGING_DIRECTORY = ".build/recovery/candidates"
REPORT_DIRECTORY = "evaluations/recovery-maintenance"
LOCK_PATH = ".build/recovery/maintenance.lock"


def _sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _direct_bundle(path, folder):
    if path.is_symlink() or not path.is_file():
        raise ValueError('Rotation requires regular recovery archives')
    resolved = confined_path(path)
    if resolved.parent != folder or not resolved.name.startswith('recovery-') or resolved.suffix != '.zip':
        raise ValueError('Rotation only accepts direct-child recovery ZIPs')
    return resolved


def _archive_record(path, folder):
    path = _direct_bundle(path, folder)
    with zipfile.ZipFile(path) as archive:
        if archive.getinfo('manifest.json').file_size > 4 * 1024 * 1024:
            raise ValueError('Recovery metadata exceeds size bound')
        metadata = json.loads(archive.read('manifest.json'))
    if metadata.get('format') != 'ai-data-memory-recovery-v1':
        raise ValueError('Unknown recovery archive format')
    created = datetime.fromisoformat(metadata['created_at'].replace('Z', '+00:00'))
    if created.tzinfo is None:
        raise ValueError('Recovery date requires timezone')
    return {'path': str(path), 'created_at': created.isoformat(),
            'size_bytes': path.stat().st_size, 'sha256': _sha256(path)}


def _save_report(path, report):
    stage = path.with_name('.' + path.name + '.' + uuid4().hex + '.tmp')
    try:
        stage.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        os.replace(stage, path)
    finally:
        stage.unlink(missing_ok=True)


@contextmanager
def _rotation_lock():
    path = confined_path(LOCK_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open('a+b')
    acquired = False
    try:
        if path.stat().st_size == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        acquired = True
        yield
    finally:
        if acquired:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def maintain_bundles(database='data/memory.sqlite', *, keep=1, journal_dir=None):
    if type(keep) is not int or not 1 <= keep <= MAX_BUNDLES:
        raise ValueError('keep must be between 1 and ordinary recovery cap')
    folder = confined_path(BUNDLE_DIRECTORY)
    staging = confined_path(STAGING_DIRECTORY)
    reports = confined_path(REPORT_DIRECTORY)
    for directory in (folder, staging, reports):
        directory.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().replace(':', '').replace('+', '_') + '-' + uuid4().hex[:8]
    report_path = reports / ('maintenance-' + stamp + '.json')
    report = {'created_at': utc_now(), 'status': 'started', 'keep': keep,
              'previous': [], 'deleted': [], 'events': []}
    candidate = None
    with _rotation_lock():
        _save_report(report_path, report)
        try:
            previous = [_archive_record(path, folder) for path in folder.glob('recovery-*.zip')]
            previous.sort(key=lambda item: datetime.fromisoformat(item['created_at']), reverse=True)
            report['previous'] = previous
            candidate = staging / ('recovery-' + stamp + '.zip')
            created = _create_bundle(database, candidate, journal_dir=journal_dir)
            report['candidate'] = str(candidate)
            report['bundle_sha256'] = created['sha256']
            report['events'].append({'kind': 'candidate_created', 'at': utc_now()})
            _save_report(report_path, report)
            checked = drill(candidate)
            if checked.get('status') != 'passed' or checked.get('bundle_sha256') != created['sha256']:
                raise ValueError('Restoration did not verify exact created bundle')
            report['drill_report'] = checked['report_path']
            report['files_verified'] = checked['files_verified']
            report['checks'] = checked['checks']
            report['events'].append({'kind': 'candidate_restored', 'at': utc_now()})
            _save_report(report_path, report)
            if _sha256(candidate) != created['sha256']:
                raise ValueError('Candidate changed after restoration')
            published = folder / candidate.name
            _install_new(candidate, published)
            candidate.unlink(missing_ok=True)
            report['published_bundle'] = str(published)
            report['retained'] = [str(published)] + [item['path'] for item in previous[:keep - 1]]
            report['events'].append({'kind': 'verified_bundle_published', 'at': utc_now()})
            _save_report(report_path, report)
            for item in previous[keep - 1:]:
                path = _direct_bundle(Path(item['path']), folder)
                if path.stat().st_size != item['size_bytes'] or _sha256(path) != item['sha256']:
                    raise ValueError('Older bundle changed during rotation')
                report['pending_delete'] = item
                _save_report(report_path, report)
                path.unlink()
                report['deleted'].append({**item, 'deleted_at': utc_now()})
                report.pop('pending_delete', None)
                _save_report(report_path, report)
            report['status'] = 'passed'
            report['completed_at'] = utc_now()
            _save_report(report_path, report)
            return {'report_path': str(report_path), **report}
        except BaseException as exc:
            report['status'] = 'partial_cleanup' if report.get('published_bundle') else 'failed'
            report['error'] = str(exc)
            report['completed_at'] = utc_now()
            _save_report(report_path, report)
            if report.get('published_bundle'):
                return {'report_path': str(report_path), **report}
            raise
        finally:
            if candidate is not None:
                candidate.unlink(missing_ok=True)
