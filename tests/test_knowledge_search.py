import json
import sqlite3
import unittest

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.knowledge import save_knowledge, add_knowledge_link
from ai_data_memory.knowledge_search import search_knowledge, read_knowledge


class KnowledgeSearchTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')

    def tearDown(self):
        self.db.close()

    def record(self, key, text, project='game', aliases=None, **kw):
        imported = import_chat(self.db, ChatInput(key, 'Synthetic source',
            [{'role': 'user', 'text': text + ' Additional supporting context.'}], project_id=project,
            metadata={'partial': True}))
        passage = self.db.conn.execute('SELECT id FROM passages WHERE source_version_id=?', (imported['source_version_id'],)).fetchone()[0]
        return save_knowledge(self.db, text, 'fact', passage, authority='user_decision', aliases=aliases or [], **kw)

    def test_alias_keyword_and_project_isolation(self):
        a = self.record('a', 'Example Oracle is the story intelligence.', aliases=['AI name'])
        self.record('b', 'Sentinel is the story intelligence.', project='other', aliases=['AI name'])
        result = search_knowledge(self.db, 'What is the AI name?', project_id='game')
        self.assertEqual([r['id'] for r in result['results']], [a['id']])
        self.assertIn('explicit_alias', result['results'][0]['match_basis'])
        self.assertEqual(search_knowledge(self.db, 'AI name', project_id='game', use_aliases=False)['status'], 'no_match')
        self.assertEqual(search_knowledge(self.db, 'missing neutrino')['status'], 'no_match')
        self.assertEqual(search_knowledge(self.db, '" OR * ()')['status'], 'no_match')
        self.assertEqual(result['context_chars'], len(json.dumps(result, ensure_ascii=False)))

    def test_compact_does_not_load_evidence_bodies(self):
        a = self.record('a', 'Example Oracle is the story intelligence.')
        def authorize(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and (table, column) in {('passages', 'text'), ('source_versions', 'content')}:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self.db.conn.set_authorizer(authorize)
        try:
            result = search_knowledge(self.db, 'Example Oracle')
            compact = read_knowledge(self.db, a['id'])
            self.assertEqual(result['status'], 'found')
            self.assertNotIn('passage_text', compact['evidence_links'][0])
        finally:
            self.db.conn.set_authorizer(None)

    def test_progression_pagination_and_partial_coverage(self):
        a = self.record('a', 'Example Oracle is the story intelligence.')
        passage = read_knowledge(self.db, a['id'], level='passages')
        passage_items = json.loads(passage['content'])
        self.assertIn('Additional supporting context', passage_items[0]['text'])
        self.assertTrue(passage_items[0]['partial_source'])
        self.assertNotIn('content', passage_items[0])
        full = read_knowledge(self.db, a['id'], level='conversation')
        self.assertIn('messages', json.loads(full['content'])[0]['content'])
        parts, offset = [], 0
        while True:
            page = read_knowledge(self.db, a['id'], level='conversation', max_chars=37, offset=offset)
            parts.append(page['content'])
            if page['next_offset'] is None:
                break
            offset = page['next_offset']
        self.assertEqual(''.join(parts), full['content'])
        self.assertEqual(read_knowledge(self.db, 'unknown')['status'], 'not_found')
        with self.assertRaises(ValueError):
            read_knowledge(self.db, a['id'], level='file')

    def test_history_relationships_and_budget(self):
        a = self.record('a', 'Example Oracle is the story intelligence.')
        b = self.record('b', 'Nova is the story intelligence.', supersedes_id=a['id'])
        c = self.record('c', 'Jensen builds the machine.')
        add_knowledge_link(self.db, b['id'], 'related_to', c['id'])
        self.assertEqual(search_knowledge(self.db, 'Example Oracle')['status'], 'no_match')
        self.assertTrue(search_knowledge(self.db, 'Example Oracle', include_history=True)['results'][0]['historical'])
        self.assertEqual(search_knowledge(self.db, '', related_to=b['id'])['results'][0]['id'], c['id'])
        constrained = search_knowledge(self.db, 'story intelligence', max_context_chars=1000)
        self.assertLessEqual(len(json.dumps(constrained, ensure_ascii=False)), 1000)
        self.assertGreater(constrained['omitted_count'], 0)


if __name__ == '__main__':
    unittest.main()
