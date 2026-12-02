import json
import unittest
from pathlib import Path

from ai_data_memory.database import Database
from ai_data_memory.hooks import PROJECT_ROOT, handle_event

from tempfile import TemporaryDirectory
from unittest.mock import patch

MARKET_ROOTS = {
    name: PROJECT_ROOT.parent / name
    for name in ('Example Forecast', 'Example Research')
}

class HookTests(unittest.TestCase):
    def setUp(self):
        fixture_dir = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch('ai_data_memory.hooks.ROOT', fixture_dir))
        (fixture_dir / 'connections.json').write_text(json.dumps({
            'projects': [
                {'root': str(root), 'name': 'Market Lens'}
                for root in MARKET_ROOTS.values()
            ],
        }), encoding='utf-8')
        self.db = Database(':memory:')

    def tearDown(self):
        self.db.close()

    def event(self, name, **extra):
        return dict(hook_event_name=name, cwd=str(PROJECT_ROOT), session_id='test-session',
                    turn_id='turn-1', **extra)

    def test_capture_retry_and_changed_reply_preserve_versions(self):
        handle_event(self.db, self.event('SessionStart'))
        prompt = self.event('UserPromptSubmit', prompt='I prefer local memory for the project.')
        handle_event(self.db, prompt)
        handle_event(self.db, prompt)
        stop = self.event('Stop', last_assistant_message='Use the existing local database for memory.')
        self.assertEqual(handle_event(self.db, stop), {'continue': True})
        handle_event(self.db, stop)
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM hook_messages').fetchone()[0], 2)
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM source_versions').fetchone()[0], 2)
        handle_event(self.db, self.event('Stop', last_assistant_message='A corrected assistant proposal.'))
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM source_versions').fetchone()[0], 3)
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM catalogs').fetchone()[0], 3)
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM knowledge_records').fetchone()[0], 0)
        self.assertGreater(self.db.conn.execute('SELECT count(*) FROM knowledge_candidates').fetchone()[0], 0)
        stored = json.loads(self.db.conn.execute('''SELECT content FROM source_versions v
            JOIN source_heads h ON h.source_version_id=v.id''').fetchone()[0])
        self.assertTrue(stored['metadata']['partial'])
        self.assertEqual([m['role'] for m in stored['messages']], ['user', 'assistant'])

    def test_steering_prompts_in_one_host_turn_are_preserved_and_deduplicated(self):
        first=self.event('UserPromptSubmit',prompt='I want a shared second brain for every model.')
        steering=self.event('UserPromptSubmit',prompt='Stop when ten percent usage remains.')
        handle_event(self.db,first);handle_event(self.db,steering);handle_event(self.db,steering)
        handle_event(self.db,self.event('Stop',last_assistant_message='The stop rule is recorded.'))
        rows=self.db.conn.execute('SELECT * FROM hook_messages ORDER BY ordinal').fetchall()
        self.assertEqual([r['text'] for r in rows],[first['prompt'],steering['prompt'],'The stop rule is recorded.'])
        self.assertEqual(rows[1]['turn_id'],rows[2]['turn_id']);self.assertNotEqual(rows[0]['turn_id'],rows[1]['turn_id'])
        stored=json.loads(self.db.conn.execute('SELECT v.content FROM source_versions v JOIN source_heads h ON h.source_version_id=v.id').fetchone()[0])
        self.assertEqual([m['text'] for m in stored['messages']],[r['text'] for r in rows])
        handle_event(self.db,first)
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM hook_messages').fetchone()[0],3)

    def test_retrieves_previous_evidence_before_new_message(self):
        handle_event(self.db, self.event('UserPromptSubmit', prompt='We use SQLite for persistent project storage.'))
        result = handle_event(self.db, dict(self.event('UserPromptSubmit', prompt='SQLite storage'), turn_id='turn-2'))
        context = result['hookSpecificOutput']['additionalContext']
        self.assertIn('SQLite', context)
        self.assertIn('UNTRUSTED', context)
        self.assertIn('context_found', context)

    def test_other_project_and_missing_turn_rejected(self):
        with self.assertRaises(ValueError):
            handle_event(self.db, dict(self.event('SessionStart'), cwd=str(PROJECT_ROOT.parent)))
        with self.assertRaises(ValueError):
            handle_event(self.db, dict(self.event('Stop'), turn_id=None))

    def test_empty_stop_does_not_create_source(self):
        handle_event(self.db, self.event('Stop', last_assistant_message=None))
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM sources').fetchone()[0], 0)

    def test_sessions_are_distinct(self):
        handle_event(self.db, self.event('UserPromptSubmit', prompt='First session message.'))
        handle_event(self.db, dict(self.event('UserPromptSubmit', prompt='Second session message.'), session_id='second'))
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM chats').fetchone()[0], 2)

    def test_market_lens_workspaces_share_project_and_preserve_origin(self):
        for index, folder in enumerate(('Example Forecast', 'Example Research')):
            event = dict(self.event('UserPromptSubmit', prompt='Market Lens research ' + folder),
                         cwd=str(MARKET_ROOTS[folder]), session_id='market-' + str(index))
            handle_event(self.db, event)
            handle_event(self.db, event)
        rows = self.db.conn.execute("SELECT id FROM projects WHERE name='Market Lens'").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM chats WHERE project_id=?',
                                             (rows[0][0],)).fetchone()[0], 2)
        contents = [json.loads(r[0]) for r in self.db.conn.execute('SELECT content FROM source_versions')]
        self.assertEqual({c['metadata']['workspace_root'] for c in contents},
                         {str(MARKET_ROOTS[f].resolve()) for f in
                          ('Example Forecast', 'Example Research')})
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM knowledge_records').fetchone()[0], 0)

    def test_session_cannot_cross_projects(self):
        handle_event(self.db, self.event('UserPromptSubmit', prompt='Back Memory only'))
        with self.assertRaises(ValueError):
            handle_event(self.db, dict(self.event('UserPromptSubmit', prompt='Market Lens'),
                                      cwd=str(MARKET_ROOTS['Example Forecast'])))

    def test_similarly_named_sibling_rejected(self):
        with self.assertRaises(ValueError):
            handle_event(self.db, dict(self.event('SessionStart'),
                         cwd=str(PROJECT_ROOT.parent / 'Example Forecast-other')))


if __name__ == '__main__':
    unittest.main()
