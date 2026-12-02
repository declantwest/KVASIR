import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ROOT, ChatInput
from ai_data_memory.semantic_retrieval import build_index, search_semantic


class SemanticRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')
        (ROOT / '.build').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / '.build')
        self.folder = self.temp.name + '/index'
        for project, text in [('alpha', 'Copper conductor supports calibration in 17 days.'),
                              ('beta', 'Copper conductor supports calibration in 99 days.')]:
            import_chat(self.db, ChatInput(project, project,
                [{'role': 'user', 'text': text}], project_id=project))

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_version_links_project_boundary_and_stale_fallback(self):
        build_index(self.db, self.folder, 'alpha', rank=2)
        packet = search_semantic(self.db, 'copper calibration', 'alpha', self.folder)
        self.assertEqual(len(packet['results']), 1)
        self.assertEqual(packet['results'][0]['project_name'], 'alpha')
        self.assertIn('17 days', packet['results'][0]['text'])
        self.assertTrue(packet['results'][0]['source_version_id'])
        with self.assertRaises(ValueError):
            search_semantic(self.db, 'copper', 'beta', self.folder)
        import_chat(self.db, ChatInput('alpha', 'alpha',
            [{'role': 'user', 'text': 'Copper calibration changed to 20 days.'}], project_id='alpha'))
        fresh = search_semantic(self.db, 'copper calibration', 'alpha', self.folder)
        self.assertTrue(fresh['fallback_used'])
        self.assertIn('20 days', fresh['results'][0]['text'])

    def test_keyword_available_without_optional_dependency_and_missing_index(self):
        with patch('ai_data_memory.semantic_retrieval._numpy', side_effect=RuntimeError('not installed')):
            packet = search_semantic(self.db, 'copper', 'alpha', self.folder)
        self.assertTrue(packet['fallback_used'])
        self.assertEqual(packet['retrieval'], 'fts5-literal-bm25')
        packet = search_semantic(self.db, 'copper', 'alpha', self.folder)
        self.assertTrue(packet['fallback_used'])

    def test_combined_keeps_exact_name_and_path_confinement(self):
        build_index(self.db, self.folder, 'alpha')
        packet = search_semantic(self.db, 'Copper', 'alpha', self.folder, mode='combined')
        self.assertTrue(packet['results'])
        self.assertTrue(all(r['project_name'] == 'alpha' for r in packet['results']))
        with self.assertRaises(ValueError):
            build_index(self.db, ROOT.parent / 'escaped-index', 'alpha')
        with self.assertRaises(ValueError):
            search_semantic(self.db, 'copper', '', self.folder)

    def test_corrupt_disposable_index_uses_keyword(self):
        build_index(self.db, self.folder, 'alpha')
        index = Path(self.folder) / 'index.json'
        original = index.read_text(encoding='utf-8')
        index.write_text('{broken', encoding='utf-8')
        self.assertTrue(search_semantic(self.db, 'copper', 'alpha', self.folder)['fallback_used'])
        index.write_text(original, encoding='utf-8')
        (Path(self.folder) / 'vectors.npz').write_bytes(b'broken disposable cache')
        self.assertTrue(search_semantic(self.db, 'copper', 'alpha', self.folder)['fallback_used'])


if __name__ == '__main__':
    unittest.main()
