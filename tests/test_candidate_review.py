import json
import sqlite3
import unittest

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.knowledge import save_knowledge, get_knowledge
from ai_data_memory.maintenance import maintain_knowledge
from ai_data_memory.models import ChatInput
from ai_data_memory.candidate_review import list_review_candidates, review_candidate


class CandidateReviewTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')

    def tearDown(self):
        self.db.close()

    def candidate(self, key='a', role='assistant', text='Copper connector is the proposed component for this prototype.', project='review'):
        imported = import_chat(self.db, ChatInput(key, 'Review fixture', [{'role': role, 'text': text}],
            project_id=project, metadata={'partial': True}))
        maintain_knowledge(self.db)
        return self.db.conn.execute('''SELECT q.* FROM knowledge_candidates q JOIN passages p ON p.id=q.passage_id
            WHERE p.source_version_id=?''', (imported['source_version_id'],)).fetchone()

    def test_bounded_context_and_defer_keeps_age_and_audit(self):
        first = self.candidate()
        self.candidate('b')
        packet = list_review_candidates(self.db, limit=1)
        self.assertEqual(packet['pending_count'], 2)
        self.assertTrue(packet['has_more'])
        self.assertEqual(len(packet['items']), 1)
        self.assertTrue(packet['items'][0]['partial_source'])
        self.assertIn('Copper connector', packet['items'][0]['source_excerpt'])
        review_candidate(self.db, first['id'], 'defer', reviewer='Synthetic reviewer', reason='Need more context', defer_until='2099-01-01T00:00:00+00:00')
        packet = list_review_candidates(self.db)
        self.assertEqual(packet['pending_count'], 2)
        self.assertEqual(packet['deferred_count'], 1)
        self.assertIsNotNone(packet['oldest_pending_age_days'])
        self.assertEqual(len(packet['items']), 1)
        self.assertEqual(len(list_review_candidates(self.db, include_deferred=True)['items']), 2)
        self.assertTrue(list_review_candidates(self.db, limit=1, include_deferred=True)['has_more'])

    def test_authority_and_no_automatic_truth_promotion(self):
        user = self.candidate(role='user', text='Maybe I prefer a copper connector, but I have not decided yet.')
        with self.assertRaises(ValueError):
            review_candidate(self.db, user['id'], 'accept', reviewer='Synthetic reviewer', record={'authority': 'user_decision'})
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM candidate_review_events').fetchone()[0], 0)
        assistant = self.candidate('b')
        with self.assertRaises(ValueError):
            review_candidate(self.db, assistant['id'], 'accept', reviewer='Synthetic reviewer', record={'authority': 'user_decision', 'user_intent_confirmed': True})
        with self.assertRaises(ValueError):
            review_candidate(self.db, assistant['id'], 'accept', reviewer='Synthetic reviewer', record={'authority': 'assistant_suggestion', 'verification': 'fact_checked'})
        result = review_candidate(self.db, assistant['id'], 'accept', reviewer='Synthetic reviewer', record={'authority': 'assistant_suggestion'})
        self.assertEqual(result['record']['verification'], 'unverified')
        self.assertEqual(result['record']['authority'], 'assistant_suggestion')
        with self.assertRaises(ValueError):
            review_candidate(self.db, assistant['id'], 'reject', reviewer='Synthetic reviewer', reason='Already reviewed')
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.conn.execute("UPDATE candidate_review_events SET reviewer='Changed'")

    def test_edit_supersede_and_answer_preserve_history(self):
        first = self.candidate()
        old = review_candidate(self.db, first['id'], 'accept', reviewer='Synthetic reviewer', record={'authority': 'assistant_suggestion'})['record']
        second = self.candidate('b', text='Brass connector is the proposed component for this prototype.')
        new = review_candidate(self.db, second['id'], 'supersede', reviewer='Synthetic reviewer', target_record_id=old['id'], record={'authority': 'assistant_suggestion'})['record']
        self.assertEqual(get_knowledge(self.db, old['id'])['superseded_by'], new['id'])
        third = self.candidate('c', text='Which connector should be selected for the prototype?')
        question = save_knowledge(self.db, third['text'], 'unresolved_question', third['passage_id'])
        fourth = self.candidate('d', text='Select the brass connector for the prototype because it is available.')
        answer = review_candidate(self.db, fourth['id'], 'answer', reviewer='Synthetic reviewer', target_record_id=question['id'], record={'authority': 'assistant_suggestion'})['record']
        self.assertTrue(any(r['relation'] == 'answers' for r in answer['relationships']))
        fifth = self.candidate('e')
        edited = review_candidate(self.db, fifth['id'], 'edit', reviewer='Synthetic reviewer', record={'authority': 'assistant_suggestion', 'text': 'Assistant proposed copper.'})
        self.assertEqual(edited['record']['text'], 'Assistant proposed copper.')

    def test_link_evidence_cross_project_rollback_and_reject(self):
        first = self.candidate()
        record = save_knowledge(self.db, first['text'], 'fact', first['passage_id'])
        second = self.candidate('b')
        linked = review_candidate(self.db, second['id'], 'link_evidence', reviewer='Synthetic reviewer', target_record_id=record['id'])
        self.assertEqual(len(linked['record']['evidence_links']), 2)
        other = self.candidate('c', project='other')
        with self.assertRaises(ValueError):
            review_candidate(self.db, other['id'], 'link_evidence', reviewer='Synthetic reviewer', target_record_id=record['id'])
        self.assertEqual(self.db.conn.execute('SELECT status FROM knowledge_candidates WHERE id=?', (other['id'],)).fetchone()[0], 'pending')
        rejected = review_candidate(self.db, other['id'], 'reject', reviewer='Synthetic reviewer', reason='No useful extraction')
        self.assertEqual(rejected['status'], 'dismissed')
        self.assertEqual(json.loads(rejected['event']['payload_json']), {})


if __name__ == '__main__':
    unittest.main()
