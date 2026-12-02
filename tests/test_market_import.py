import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from ai_data_memory.database import Database
from ai_data_memory.market_import import sync_files
from ai_data_memory.models import ROOT


class MarketImportTests(unittest.TestCase):
    def test_snapshots_versions_exclusions_and_raw_recovery(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.test-runtime') as directory:
            base = Path(directory)
            source = base / 'source'
            source.mkdir()
            (source / 'prices.json').write_text(json.dumps({'prices': list(range(3000))}), encoding='utf-8')
            (source / 'config.json').write_text('{"api_key":"do-not-store"}', encoding='utf-8')
            (source / '.env').write_text('private', encoding='utf-8')
            (source / '.venv').mkdir()
            (source / '.venv' / 'dependency.py').write_text('excluded', encoding='utf-8')
            storage = base / 'snapshots'
            with Database(':memory:') as db:
                _, first = sync_files(db, [('fixture', source)], storage=storage)
                self.assertEqual(first['files'], 1)
                self.assertEqual(first['counts']['imported'], 1)
                self.assertEqual(len(first['skipped']), 2)
                self.assertTrue(first['entries'][0]['partial'])
                blob = ROOT / first['entries'][0]['snapshot_path']
                self.assertEqual(blob.read_bytes(), (source / 'prices.json').read_bytes())
                self.assertEqual(hashlib.sha256(blob.read_bytes()).hexdigest(), first['entries'][0]['sha256'])
                _, second = sync_files(db, [('fixture', source)], storage=storage)
                self.assertEqual(second['counts']['imported'], 0)
                self.assertEqual(second['counts']['unchanged'], 1)
                (source / 'prices.json').write_text('{"prices":[99]}', encoding='utf-8')
                sync_files(db, [('fixture', source)], storage=storage)
                self.assertEqual(db.conn.execute('SELECT count(*) FROM source_versions').fetchone()[0], 2)
                self.assertEqual(db.conn.execute('SELECT count(*) FROM knowledge_records').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
