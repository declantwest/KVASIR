import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ROOT, ChatInput
from ai_data_memory.recovery_bundle import create_bundle, inspect_bundle, restore_bundle, drill


class RecoveryBundleTests(unittest.TestCase):
    def setUp(self):
        runtime = ROOT / '.test-runtime'
        runtime.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=runtime)
        self.root = Path(self.temp.name)
        self.live = self.root / 'live.sqlite'
        with Database(self.live) as db:
            import_chat(db, ChatInput('bundle-test', 'Synthetic recovery', [
                {'role': 'user', 'text': 'The synthetic recovery marker is copper.'}]))
        self.journals = self.root / 'journals'
        self.journals.mkdir()
        (self.journals / 'event.json').write_text('{"synthetic":true}', encoding='utf-8')
        self.bundle = self.root / 'bundle.zip'

    def tearDown(self):
        self.temp.cleanup()

    def create(self, **kwargs):
        return create_bundle(self.live, self.bundle, journal_dir=self.journals, **kwargs)

    def test_roundtrip_preserves_database_journals_and_inert_config(self):
        result = self.create()
        self.assertEqual(result['journals']['files'], 1)
        destination = self.root / 'restored'
        restored = restore_bundle(self.bundle, destination)
        self.assertEqual(restored['checks']['integrity'], 'ok')
        self.assertEqual((destination / 'logs/capture-events/event.json').read_bytes(),
                         (self.journals / 'event.json').read_bytes())
        self.assertFalse((destination / '.codex').exists())
        self.assertTrue((destination / 'implementation/ai_data_memory/database.py').exists())
        self.assertEqual((destination / 'implementation/run_explorer.py').read_bytes(),
                         (ROOT / 'run_explorer.py').read_bytes())
        self.assertEqual((destination / 'implementation/explorer/review.html').read_bytes(),
                         (ROOT / 'explorer/review.html').read_bytes())
        self.assertEqual((destination / 'implementation/run_review.py').read_bytes(),
                         (ROOT / 'run_review.py').read_bytes())
        with self.assertRaises(FileExistsError):
            restore_bundle(self.bundle, destination)
        report = drill(self.bundle)
        self.assertEqual(report['status'], 'passed')
        self.assertTrue(report['temporary_restore_removed'])
        Path(report['report_path']).unlink()

    def test_tampering_rejected_before_destination_write(self):
        self.create()
        with zipfile.ZipFile(self.bundle) as source:
            members = {n: source.read(n) for n in source.namelist()}
        members['logs/capture-events/event.json'] = b'changed'
        with zipfile.ZipFile(self.bundle, 'w') as target:
            for name, data in members.items():
                target.writestr(name, data)
        destination = self.root / 'never-created' / 'restored'
        with self.assertRaises(ValueError):
            restore_bundle(self.bundle, destination)
        self.assertFalse(destination.parent.exists())

    def test_path_traversal_and_duplicate_names_rejected(self):
        self.create()
        with zipfile.ZipFile(self.bundle, 'a') as archive:
            archive.writestr('../escape.txt', 'bad')
        with self.assertRaises(ValueError):
            inspect_bundle(self.bundle)
        with self.assertRaises(ValueError):
            restore_bundle(self.bundle, ROOT.parent / 'outside')
        with zipfile.ZipFile(self.bundle, 'w') as archive:
            archive.writestr('A.txt', 'a')
            archive.writestr('a.txt', 'b')
        with self.assertRaises(ValueError):
            inspect_bundle(self.bundle)

    def test_missing_journals_explicit_and_retention_cap(self):
        result = create_bundle(self.live, self.bundle, journal_dir=self.root / 'absent')
        self.assertEqual(result['journals'], {'directory_present': False, 'files': 0})
        with patch('ai_data_memory.recovery_bundle.MAX_BUNDLES', 0):
            with self.assertRaisesRegex(ValueError, 'retention cap'):
                create_bundle(self.live, self.root / 'another.zip')
        self.assertFalse((self.root / 'another.zip').exists())

    def test_missing_declared_journal_rejected(self):
        self.create()
        with zipfile.ZipFile(self.bundle) as source:
            members = {n: source.read(n) for n in source.namelist()
                       if n != 'logs/capture-events/event.json'}
        with zipfile.ZipFile(self.bundle, 'w') as target:
            for name, data in members.items():
                target.writestr(name, data)
        with self.assertRaisesRegex(ValueError, 'Manifest members'):
            inspect_bundle(self.bundle)


if __name__ == '__main__':
    unittest.main()
