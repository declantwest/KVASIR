import json
from pathlib import Path
import tempfile
import unittest

from ai_data_memory.capture_acceptance import verify_capture
from ai_data_memory.capture_health import journal_event
from ai_data_memory.database import Database
from ai_data_memory.hooks import handle_event, PROJECT_ROOT
from ai_data_memory.models import ROOT


class CaptureAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / '.build')
        self.folder = Path(self.temp.name)
        self.db = Database(self.folder / 'test.sqlite')
        self.db.__enter__()
        self.journal = self.folder / 'journal'
        self.event = dict(cwd=str(PROJECT_ROOT), session_id='synthetic-acceptance', turn_id='t1')
        handle_event(self.db, dict(self.event, hook_event_name='UserPromptSubmit', prompt='Synthetic exact prompt.'))
        self.request = dict(session_id=self.event['session_id'], project_id=self.db.conn.execute('SELECT project_id FROM hook_session_projects').fetchone()[0], prompt='Synthetic exact prompt.', reply='Synthetic completed reply.', started_after='2026-01-01T00:00:00+00:00')

    def tearDown(self):
        self.db.__exit__(None, None, None)
        self.temp.cleanup()

    def verify(self, **extra):
        return verify_capture(self.db.conn, dict(self.request, **extra), journal_dir=self.journal)

    def reply(self):
        handle_event(self.db, dict(self.event, hook_event_name='Stop', last_assistant_message=self.request['reply']))

    def test_exact_current_pair_and_fresh_attestation_required(self):
        self.reply()
        count = self.db.conn.total_changes
        result = self.verify()
        self.assertEqual(result['status'], 'observed_pair_verified')
        self.assertEqual(result['fresh_chat_acceptance'], 'pending')
        self.assertEqual(self.verify(fresh_chat_user_attested=True)['fresh_chat_acceptance'], 'passed')
        self.assertEqual(self.db.conn.total_changes, count)
        self.assertNotIn(self.request['prompt'], json.dumps(result))
        self.assertEqual(result['answer_quality_improvement'], 'not_measured')

    def test_wrong_project_and_old_session_fail(self):
        self.reply()
        self.assertFalse(self.verify(project_id='wrong')['checks']['correct_project_binding'])
        self.assertFalse(self.verify(started_after='2999-01-01T00:00:00+00:00')['checks']['session_started_after_boundary'])

    def test_missing_reply_and_later_turn_cannot_pass(self):
        self.assertFalse(self.verify()['checks']['exact_prompt_reply_pair'])
        handle_event(self.db, dict(self.event, hook_event_name='UserPromptSubmit', turn_id='t2', prompt='Another user turn.'))
        handle_event(self.db, dict(self.event, hook_event_name='Stop', turn_id='t2', last_assistant_message=self.request['reply']))
        self.assertFalse(self.verify()['checks']['exact_prompt_reply_pair'])

    def test_current_source_or_index_missing_fails(self):
        self.reply()
        self.db.conn.execute("UPDATE passages SET locator='{}' WHERE role='assistant'")
        self.assertFalse(self.verify()['checks']['both_roles_indexed'])

    def test_missed_intervening_prompt_cannot_pair_different_turn_reply(self):
        # A later Stop can arrive even when its UserPromptSubmit was missed.
        handle_event(self.db, dict(self.event, hook_event_name='Stop', turn_id='t2',
                                  last_assistant_message=self.request['reply']))
        result = self.verify(fresh_chat_user_attested=True, turn_id='t1')
        self.assertFalse(result['checks']['exact_prompt_reply_pair'])
        self.assertEqual(result['fresh_chat_acceptance'], 'pending')

    def test_session_transport_failures_not_hidden_by_recent_global_traffic(self):
        self.reply()
        journal_event(dict(self.event, hook_event_name='Stop'), 'failed', attempts=3, error_type='OperationalError', journal_dir=self.journal)
        for i in range(25):
            journal_event(dict(self.event, hook_event_name='Stop', session_id='other-' + str(i)), 'ok', journal_dir=self.journal)
        result = self.verify()
        self.assertEqual(len(result['transport']['failures']), 1)
        self.assertEqual(len(result['transport']['retries']), 1)


if __name__ == '__main__':
    unittest.main()
