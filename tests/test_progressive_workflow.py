import json
import sqlite3
import unittest

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.knowledge import save_knowledge, add_knowledge_link
from ai_data_memory.knowledge_search import read_knowledge
from ai_data_memory.models import ChatInput
from ai_data_memory.workflow import begin_task


class ProgressiveWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')

    def tearDown(self):
        self.db.close()

    def record(self, key, text, **kwargs):
        imported = import_chat(self.db, ChatInput(key, 'Synthetic progressive source',
            [{'role': 'assistant', 'text': text + ' Supporting detail stays deferred.'}],
            project_id='progressive', metadata={'partial': True}))
        passage = self.db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',
                                      (imported['source_version_id'],)).fetchone()[0]
        return save_knowledge(self.db, text, 'fact', passage, **kwargs)

    def forbid_bodies(self):
        def authorize(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and (table, column) in {
                    ('passages', 'text'), ('source_versions', 'content')}:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self.db.conn.set_authorizer(authorize)

    def test_begin_defers_bodies_even_when_matching_record_exceeds_budget(self):
        self.record('a', 'Synthetic copper conductor.', evidence='Large review note ' + 'x' * 1800,
                    verification='source_checked', verified_at='2020-01-01T00:00:00+00:00')
        self.forbid_bodies()
        packet = begin_task(self.db, 'copper conductor', max_context_chars=2000)
        self.assertEqual(packet['status'], 'refine_query')
        self.assertEqual(packet['context_level'], 'knowledge_records')
        self.assertEqual(packet['results'], [])
        self.assertLessEqual(len(json.dumps(packet, ensure_ascii=False)), 2000)

    def test_begin_retains_conflict_freshness_and_authority(self):
        first = self.record('a', 'Synthetic copper conductor.', verification='source_checked',
                            evidence='Exact synthetic excerpt', verified_at='2020-01-01T00:00:00+00:00',
                            review_after='2021-01-01T00:00:00+00:00')
        other = self.record('b', 'Synthetic brass conductor.')
        add_knowledge_link(self.db, first['id'], 'contradicts', other['id'])
        self.forbid_bodies()
        packet = begin_task(self.db, 'copper', changing_topic=True)
        found = packet['results'][0]
        self.assertEqual(found['authority'], 'assistant_suggestion')
        self.assertEqual(found['verification'], 'source_checked')
        self.assertTrue({'review_due', 'conflicting_evidence', 'verification_missing_or_old',
                         'changing_topic_requires_current_verification'} <= set(found['review_reasons']))
        self.assertEqual(packet['context_chars'], len(json.dumps(packet, ensure_ascii=False)))

    def test_expansion_has_one_body_and_conversation_skips_passage_text(self):
        record = self.record('a', 'Synthetic copper conductor.')
        expanded = read_knowledge(self.db, record['id'], level='passages')
        self.assertIsNone(expanded['items'])
        self.assertIn('Supporting detail', json.loads(expanded['content'])[0]['text'])
        def authorize(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and (table, column) == ('passages', 'text'):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self.db.conn.set_authorizer(authorize)
        full = read_knowledge(self.db, record['id'], level='conversation')
        self.assertIsNone(full['items'])
        self.assertTrue(json.loads(full['content'])[0]['partial_source'])


if __name__ == '__main__':
    unittest.main()
