import json
from pathlib import Path
import tempfile
import unittest

from ai_data_memory.backup import create_backup, restore_backup
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput, ROOT
from ai_data_memory.search import search_memory


class BackupTests(unittest.TestCase):
    def setUp(self):
        runtime = ROOT / ".test-runtime"
        runtime.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=runtime)
        self.root = Path(self.temp.name)
        self.db = Database(self.root / "live.sqlite")
        import_chat(self.db, ChatInput("backup-test", "Backup provenance", [
            {"role": "user", "text": "The synthetic connector uses copper."}]))

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_backup_restore_preserves_cited_search(self):
        expected = search_memory(self.db, "copper")
        backup = create_backup(self.db, self.root / "archive.sqlite")
        restored = restore_backup(backup["backup_path"], self.root / "restored.sqlite")
        with Database(restored["restored_path"]) as db:
            self.assertEqual(search_memory(db, "copper"), expected)
            self.assertEqual(db.integrity_check()["integrity"], "ok")
        with self.assertRaises(FileExistsError):
            restore_backup(backup["backup_path"], self.root / "restored.sqlite")

    def test_corruption_rejected_without_destination_writes(self):
        backup = create_backup(self.db, self.root / "archive.sqlite")
        archive = Path(backup["backup_path"])
        content = archive.read_bytes()
        archive.write_bytes(content[:-1] + bytes([content[-1] ^ 0xFF]))
        destination = self.root / "not-created" / "restored.sqlite"
        with self.assertRaises(ValueError):
            restore_backup(archive, destination)
        self.assertFalse(destination.parent.exists())
        archive.write_bytes(content)
        manifest = Path(backup["manifest_path"])
        payload = json.loads(manifest.read_text())
        payload["schema_version"] = 999
        manifest.write_text(json.dumps(payload))
        with self.assertRaises(ValueError):
            restore_backup(archive, destination)
        self.assertFalse(destination.parent.exists())

    def test_escape_non_database_and_active_transaction_rejected(self):
        with self.assertRaises(ValueError):
            create_backup(self.db, ROOT.parent / "escape.sqlite")
        with self.assertRaises(ValueError):
            create_backup(self.db, self.root / "source.py")
        with self.db.transaction():
            with self.assertRaises(ValueError):
                create_backup(self.db, self.root / "transaction.sqlite")
        self.assertFalse((self.root / "transaction.sqlite").exists())


if __name__ == "__main__":
    unittest.main()
