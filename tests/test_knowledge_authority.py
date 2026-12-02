import unittest

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.knowledge import save_knowledge, get_knowledge


class KnowledgeAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')
        result = import_chat(self.db, ChatInput('authority-fixture', 'Synthetic authority', [
            {'role': 'assistant', 'text': 'Use copper. Consider brass.'},
            {'role': 'user', 'text': 'Use copper. Choose brass.'}], project_id='fixture'))
        self.passages = list(self.db.conn.execute(
            'SELECT id FROM passages WHERE source_version_id=? ORDER BY ordinal',
            (result['source_version_id'],)))

    def tearDown(self):
        self.db.close()

    def test_assistant_cannot_retire_user_decision_but_user_can_adopt_proposal(self):
        proposal = save_knowledge(self.db, 'Use copper.', 'decision', self.passages[0][0])
        adopted = save_knowledge(self.db, 'Use copper.', 'decision', self.passages[1][0],
                                 authority='user_decision', supersedes_id=proposal['id'])
        self.assertFalse(get_knowledge(self.db, proposal['id'])['active'])
        with self.assertRaisesRegex(ValueError, 'new user evidence'):
            save_knowledge(self.db, 'Consider brass.', 'decision', self.passages[0][0],
                           supersedes_id=adopted['id'])
        self.assertTrue(get_knowledge(self.db, adopted['id'])['active'])
        replacement = save_knowledge(self.db, 'Choose brass.', 'decision', self.passages[1][0],
                                      authority='user_decision', supersedes_id=adopted['id'])
        self.assertEqual(get_knowledge(self.db, adopted['id'])['superseded_by'], replacement['id'])

    def test_source_checked_does_not_become_fact_checked(self):
        checked = save_knowledge(self.db, 'Use copper.', 'decision', self.passages[0][0],
                                  verification='source_checked', evidence='Synthetic exact source excerpt',
                                  verified_at='2020-01-01T00:00:00Z')
        self.assertEqual(checked['authority'], 'assistant_suggestion')
        self.assertEqual(checked['verification'], 'source_checked')
        with self.assertRaisesRegex(ValueError, 'Checked records'):
            save_knowledge(self.db, 'Consider brass.', 'fact', self.passages[0][0], verification='fact_checked')

    def test_malformed_fields_and_impossible_dates_do_not_write(self):
        cases = [dict(kind=[]), dict(authority={}), dict(verification=[]),
                 dict(verified_at=4), dict(passage_id=[]), dict(supersedes_id=3),
                 dict(verification='source_checked', evidence='Checked source',
                      verified_at='2020-02-01T00:00:00Z', valid_until='2020-01-01T00:00:00Z')]
        base = dict(text='Use copper.', kind='decision', passage_id=self.passages[0][0])
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                save_knowledge(self.db, **{**base, **case})
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM knowledge_records').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
