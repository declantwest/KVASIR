import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import ai_data_memory.version_history as vh
import ai_data_memory.recovery_maintenance as rm
REAL_ROOT = vh.ROOT

class VersionHistoryTests(unittest.TestCase):
    def setUp(self):
        (REAL_ROOT / '.test-runtime').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=REAL_ROOT / '.test-runtime')
        self.root = Path(self.temp.name)
        self.root_patch = patch.object(vh, 'ROOT', self.root)
        self.root_patch.start()
        (self.root / 'app.py').write_text('answer=1\n', encoding='utf-8')
        for name in ('data', 'models', 'runtime', 'cache', 'imports', 'logs', 'backups'):
            (self.root / name).mkdir()
            (self.root / name / 'excluded.py').write_text('excluded', encoding='utf-8')

    def tearDown(self):
        self.root_patch.stop()
        self.temp.cleanup()

    def test_roundtrip_and_source_scope(self):
        self.assertEqual(vh.create_version('1.0.0', 'Synthetic baseline')['status'], 'passed')
        self.assertEqual(vh.current_version(), '1.0.0')
        self.assertEqual(set(vh.list_versions()[0]['files']), {'app.py'})
        self.assertIn('Synthetic baseline', (self.root / 'CHANGELOG.md').read_text(encoding='utf-8'))

    def test_changes_and_immutable_previous_release(self):
        vh.create_version('1.0.0', 'Baseline')
        original = (self.root / 'versions/1.0.0/source.zip').read_bytes()
        (self.root / 'app.py').write_text('answer=2\n', encoding='utf-8')
        (self.root / 'extra.py').write_text('added=1\n', encoding='utf-8')
        result = vh.create_version('1.0.1', 'Synthetic fix')
        self.assertEqual(result['changes']['modified'], ['app.py'])
        self.assertEqual(result['changes']['added'], ['extra.py'])
        self.assertEqual((self.root / 'versions/1.0.0/source.zip').read_bytes(), original)
        self.assertEqual(vh.verify('1.0.0')['status'], 'passed')
        with self.assertRaises(FileExistsError):
            vh.create_version('1.0.0', 'Overwrite')

    def test_tampered_archive_rejected(self):
        vh.create_version('1.0.0', 'Baseline')
        path = self.root / 'versions/1.0.0/source.zip'
        path.write_bytes(path.read_bytes() + b'changed')
        with self.assertRaises(ValueError):
            vh.verify('1.0.0')

    def test_concurrent_source_mutation_refuses_publication(self):
        with patch.object(vh, 'source_files', side_effect=[{'app.py': b'first'}, {'app.py': b'second'}]):
            with self.assertRaises(ValueError):
                vh.create_version('1.0.0', 'Concurrent edit')
        self.assertFalse((self.root / 'versions/1.0.0').exists())

    def test_invalid_version_rejected(self):
        for value in ('../escape', '1', '1.0.0/../../escape'):
            with self.assertRaises(ValueError):
                vh.create_version(value, 'Invalid')

class RecoveryRotationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=REAL_ROOT / '.test-runtime')
        self.root = Path(self.temp.name)
        self.folder = self.root / 'recovery'
        self.folder.mkdir()
        self.patches = []
        for name, value in [('BUNDLE_DIRECTORY', self.folder), ('STAGING_DIRECTORY', self.root / 'staging'), ('REPORT_DIRECTORY', self.root / 'reports'), ('LOCK_PATH', self.root / 'lock')]:
            item = patch.object(rm, name, value)
            item.start()
            self.patches.append(item)
        self.old = []
        for day in range(1, 4):
            path = self.folder / f'recovery-2026110{day}.zip'
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('manifest.json', json.dumps({'format': 'ai-data-memory-recovery-v1', 'created_at': f'2026-11-0{day}T00:00:00+00:00'}))
            self.old.append(path)
        self.original = {str(path): path.read_bytes() for path in self.old}

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def create_candidate(self, database, destination, **kwargs):
        destination.write_bytes(b'New synthetic snapshot')
        return {'sha256': hashlib.sha256(destination.read_bytes()).hexdigest()}

    def check_candidate(self, path):
        self.assertTrue(all(old.exists() for old in self.old))
        return {'status': 'passed', 'bundle_sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'report_path': 'synthetic', 'files_verified': 1, 'checks': {'integrity': 'ok', 'foreign_keys': 'ok', 'fts': 'ok'}}

    def test_failed_drill_preserves_every_old_archive(self):
        with patch.object(rm, '_create_bundle', side_effect=self.create_candidate), patch.object(rm, 'drill', side_effect=ValueError('Failed restore')):
            with self.assertRaises(ValueError):
                rm.maintain_bundles('synthetic', keep=1)
        self.assertEqual({str(path): path.read_bytes() for path in self.old}, self.original)
        with rm._rotation_lock():
            pass

    def test_success_publishes_before_pruning(self):
        with patch.object(rm, '_create_bundle', side_effect=self.create_candidate), patch.object(rm, 'drill', side_effect=self.check_candidate):
            result = rm.maintain_bundles('synthetic', keep=1)
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(len(result['deleted']), 3)
        self.assertEqual(list(self.folder.glob('recovery-*.zip')), [Path(result['published_bundle'])])
        with rm._rotation_lock():
            pass

    def test_changed_old_archive_stops_pruning(self):
        def changed(database, destination, **kwargs):
            result = self.create_candidate(database, destination, **kwargs)
            self.old[-1].write_bytes(b'changed')
            return result
        with patch.object(rm, '_create_bundle', side_effect=changed), patch.object(rm, 'drill', side_effect=self.check_candidate):
            result = rm.maintain_bundles('synthetic', keep=1)
        self.assertEqual(result['status'], 'partial_cleanup')
        self.assertTrue(all(path.exists() for path in self.old))
        self.assertEqual(result['deleted'], [])

    def test_invalid_keep_and_original_create_cap(self):
        from ai_data_memory.recovery_bundle import create_bundle
        for value in (0, 9, True):
            with self.assertRaises(ValueError):
                rm.maintain_bundles('synthetic', keep=value)
        with patch('ai_data_memory.recovery_bundle.MAX_BUNDLES', 0):
            with self.assertRaisesRegex(ValueError, 'retention cap'):
                create_bundle('data/memory.sqlite', self.root / 'unused.zip')
