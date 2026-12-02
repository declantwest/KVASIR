import unittest

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.embedding_preparation import prepare_passage, PREPARATION_VERSION
from ai_data_memory.embedding_store import register_config, activate_config, save_prepared, store_vector
from ai_data_memory.vector_search import search_vectors


class Provider:
    config = dict(model_id='test-model', model_revision='immutable-1', dimensions=3,
                  preparation_version=PREPARATION_VERSION, options={})

    def encode(self, texts):
        return [[1.0, 0, 0] for text in texts]


class VectorSearchTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')
        self.config = register_config(self.db, 'test-model', 'immutable-1', 3, PREPARATION_VERSION)
        activate_config(self.db, self.config['id'])

    def tearDown(self):
        self.db.close()

    def passage(self, ident, text, project='one', role='user', vector=(1,0,0)):
        imported = import_chat(self.db, ChatInput(ident, ident, [{'role':role, 'text':text}], project_id=project))
        passage_id = self.db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',
                                         (imported['source_version_id'],)).fetchone()[0]
        for item in prepare_passage(self.db, passage_id):
            store_vector(self.db, save_prepared(self.db, item), self.config['id'], vector)
        return passage_id

    def search(self, **kwargs):
        return search_vectors(self.db, 'A completely different formulation', provider=Provider(), **kwargs)

    def test_project_current_and_roles_filtered_before_limit(self):
        old = self.passage('changing', 'Old copper preference.')
        current = self.passage('changing', 'New silver preference.', vector=(.8,.6,0))
        other = self.passage('other', 'Wrong project exact score.', project='two')
        system = self.passage('system', 'Hidden system text.', role='system')
        result = self.search(project_id='one', limit=1)
        self.assertEqual([r['passage_id'] for r in result['results']], [current])
        self.assertEqual(result['eligible_vectors'], 1)
        history = self.search(project_id='one', include_history=True)
        self.assertEqual(history['results'][0]['passage_id'], old)
        self.assertNotIn(other, [r['passage_id'] for r in history['results']])
        self.assertNotIn(system, [r['passage_id'] for r in history['results']])

    def test_original_evidence_chunk_dedup_and_threshold(self):
        text = 'Original user evidence. '*70
        passage_id = self.passage('long', text)
        result = self.search(limit=10)
        ids = [r['passage_id'] for r in result['results']]
        self.assertEqual(len(ids), len(set(ids)))
        item = next(r for r in result['results'] if r['passage_id']==passage_id)
        original = self.db.conn.execute('SELECT text FROM passages WHERE id=?', (passage_id,)).fetchone()[0]
        self.assertEqual(item['text'], original)
        self.assertEqual(item['role'], 'user')
        self.assertEqual(item['match_basis'], 'vector')
        self.assertEqual(item['relationship_status'], 'suggested_semantic_similarity')
        self.passage('unrelated', 'Different topic.', vector=(0,1,0))
        self.assertNotIn('Different topic.', [r['text'] for r in self.search()['results']])

    def test_revision_incompatibility_and_verified_filter(self):
        self.passage('eligible', 'Original unverified evidence.')
        self.assertEqual(self.search(verified_only=True)['results'], [])
        provider = Provider()
        provider.config = {**provider.config, 'model_revision':'immutable-2'}
        with self.assertRaisesRegex(RuntimeError, 'mismatch'):
            search_vectors(self.db, 'query', provider=provider)
        config = register_config(self.db, 'test-model', 'immutable-2', 3, PREPARATION_VERSION)
        compatible = search_vectors(self.db, 'query', provider=provider, config_id=config['id'])
        self.assertEqual(compatible['results'], [])

    def test_dynamic_project_reassignment(self):
        pid = self.passage('moving', 'Moves projects.')
        self.passage('anchor', 'Other project.', project='two', vector=(0,1,0))
        project_id = self.db.conn.execute('SELECT id FROM projects WHERE name=?', ('two',)).fetchone()[0]
        with self.db.transaction() as conn:
            conn.execute('UPDATE chats SET project_id=? WHERE id=(SELECT s.chat_id FROM sources s JOIN source_versions v ON v.source_id=s.id JOIN passages p ON p.source_version_id=v.id WHERE p.id=?)', (project_id,pid))
        self.assertEqual(self.search(project_id='one')['results'], [])
        self.assertEqual(self.search(project_id='two')['results'][0]['passage_id'], pid)


if __name__ == '__main__':
    unittest.main()
