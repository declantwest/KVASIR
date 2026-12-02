import copy
import unittest
from ai_data_memory.chat_sync import normalize, sync_bundle, project_name
from ai_data_memory.database import Database

class ChatSyncTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')
        self.inventory = {'projects': [{'projectId': 'cp1', 'projectKind': 'chatgpt', 'label': 'Course'}], 'threads': []}
        self.record = {'listing': {'id': 'chat-1', 'kind': 'chatgpt', 'title': 'Text evidence', 'projectId': 'cp1'},
                       'thread': {'createdAt': 1700000000, 'updatedAt': 1700000010},
                       'messages': [{'id': 'u', 'role': 'user', 'text': 'Use SQLite for retained source evidence.',
                                     'created_at': 1700000000}],
                       'pagination_complete': True, 'pages_read': 1, 'error': None}
    def tearDown(self):
        self.db.close()
    def test_chatgpt_source_project_and_authority(self):
        c = normalize(self.db, self.record, self.inventory, [])
        self.assertEqual(c.source_uri, 'https://chatgpt.com/c/chat-1')
        self.assertEqual(self.db.conn.execute('SELECT name FROM projects WHERE id=?', (c.project_id,)).fetchone()[0], 'ChatGPT: Course')
        self.assertTrue(c.metadata['partial'])
        self.assertTrue(c.metadata['text_turn_pagination_complete'])
        self.assertEqual(c.messages[0]['text'], self.record['messages'][0]['text'])
        self.assertIn('+00:00', c.messages[0]['created_at'])
    def test_longest_explicit_project_root_wins(self):
        from ai_data_memory.models import ROOT
        listing = {'kind': 'codex', 'cwd': str(ROOT / 'tests')}
        registry = [{'root': str(ROOT), 'name': 'Parent'}, {'root': str(ROOT / 'tests'), 'name': 'Child'}]
        self.assertEqual(project_name(listing, self.inventory, registry), 'Child')
    def test_codex_uri_and_identity(self):
        self.record['listing'].update(kind='codex', projectId=None)
        c = normalize(self.db, self.record, self.inventory, [])
        self.assertEqual(c.source_uri, 'codex-thread:chat-1')
        self.assertEqual(c.provider, 'codex')
    def test_incomplete_snapshot_retains_gap(self):
        self.record.update(pagination_complete=False, error='oversized turn')
        c = normalize(self.db, self.record, self.inventory, [])
        self.assertFalse(c.metadata['text_turn_pagination_complete'])
        self.assertEqual(c.metadata['read_error'], 'oversized turn')
    def test_repeat_import_reuses_source_and_passages(self):
        from ai_data_memory.importer import import_payload
        c = normalize(self.db, self.record, self.inventory, [])
        first = import_payload(self.db, [c])
        second = import_payload(self.db, [normalize(self.db, self.record, self.inventory, [])])
        self.assertEqual(first['imported'], 1)
        self.assertEqual(second['unchanged'], 1)
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM source_versions').fetchone()[0], 1)
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM decisions').fetchone()[0], 0)
        self.db.integrity_check()
    def test_updates_preserve_versions_and_source_id(self):
        from ai_data_memory.importer import import_payload
        first = import_payload(self.db, [normalize(self.db, self.record, self.inventory, [])])
        self.record['messages'][0]['text'] = 'Updated source decision.'
        self.record['thread']['updatedAt'] += 10
        second = import_payload(self.db, [normalize(self.db, self.record, self.inventory, [])])
        self.assertEqual(first['items'][0]['source_id'], second['items'][0]['source_id'])
        self.assertNotEqual(first['items'][0]['source_version_id'], second['items'][0]['source_version_id'])
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM source_versions').fetchone()[0], 2)
    def test_existing_unfiled_routing_is_preserved(self):
        from ai_data_memory.importer import import_payload
        original = normalize(self.db, self.record, self.inventory, [])
        import_payload(self.db, [original])
        self.record['listing']['projectId'] = None
        updated = normalize(self.db, self.record, self.inventory, [])
        self.assertEqual(updated.project_id, original.project_id)
    def test_codex_and_chatgpt_same_external_id_remain_distinct(self):
        from ai_data_memory.importer import import_payload
        a = normalize(self.db, self.record, self.inventory, [])
        other = copy.deepcopy(self.record)
        other['listing'].update(kind='codex', projectId=None)
        b = normalize(self.db, other, self.inventory, [])
        import_payload(self.db, [a, b])
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM chats').fetchone()[0], 2)

    def test_equivalent_quoted_hook_commands(self):
        from ai_data_memory.chat_sync import equivalent_command
        self.assertTrue(equivalent_command('C:/Memory/python.exe -B "C:/Memory/run_hook.py"',
                                           '"C:/Memory/python.exe" -B "C:/Memory/run_hook.py"'))
        self.assertFalse(equivalent_command('C:/Other/python.exe -B "C:/Memory/run_hook.py"',
                                            '"C:/Memory/python.exe" -B "C:/Memory/run_hook.py"'))
    def test_full_snapshot_survives_incomplete_sync(self):
        import json
        import tempfile
        from pathlib import Path
        from ai_data_memory.models import ROOT
        bundle = {'inventory': self.inventory, 'records': [copy.deepcopy(self.record)]}
        bundle['records'][0]['messages'].append({'id': 'a', 'role': 'assistant', 'text': 'Keep earlier evidence.', 'created_at': 1700000001})
        with tempfile.TemporaryDirectory(dir=ROOT / '.test-runtime') as directory:
            path = str(Path(directory) / 'test.sqlite')
            first = sync_bundle(bundle, path, backup=False)
            self.assertEqual(first['result']['imported'], 1)
            bundle['records'][0].update(messages=[], pagination_complete=False, error='oversized turn')
            bundle['records'][0]['thread']['updatedAt'] += 10
            later = sync_bundle(bundle, path, backup=False)
            self.assertEqual(later['preserved_more_complete_sources'], ['chat-1'])
            with Database(path) as db:
                content = db.conn.execute('SELECT content FROM source_versions').fetchone()[0]
                self.assertEqual(len(json.loads(content)['messages']), 2)
