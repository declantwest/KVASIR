import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.maintenance import maintain_knowledge
from ai_data_memory.models import ROOT, ChatInput
from run_review import make_server


class ReviewScreenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT / '.test-runtime')
        self.path = Path(self.tmp.name) / 'review.sqlite'
        with Database(self.path) as db:
            import_chat(db, ChatInput('screen', 'Screen fixture', [{'role': 'assistant', 'text': 'Copper is the proposed connector for this prototype.'}], project_id='review-screen'))
            maintain_knowledge(db)
        self.server = make_server(self.path, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host = f'127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
        self.tmp.cleanup()

    def request(self, method, path, data=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        body = json.dumps(data) if data is not None else None
        h = {'Host': self.host, 'Origin': 'http://' + self.host, 'Content-Type': 'application/json', 'X-Review-Token': self.server.review_token}
        h.update(headers or {})
        conn.request(method, path, body, h)
        response = conn.getresponse(); raw = response.read(); status = response.status
        conn.close()
        return status, raw

    def candidate(self):
        status, raw = self.request('GET', '/api/candidates')
        self.assertEqual(status, 200)
        return json.loads(raw)['items'][0]

    def test_evidence_page_and_queue_are_read_only_and_safe_text(self):
        status, raw = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn(self.server.review_token.encode(), raw)
        self.assertNotIn(b'innerHTML', raw)
        item = self.candidate()
        self.assertIn('Copper', item['source_excerpt'])
        self.assertEqual(item['role'], 'assistant')
        with Database(self.path) as db:
            self.assertEqual(db.conn.execute('SELECT count(*) FROM candidate_review_events').fetchone()[0], 0)

    def test_cross_origin_bad_host_and_missing_token_cannot_mutate(self):
        item = self.candidate()
        payload = {'candidate_id': item['id'], 'action': 'reject', 'reviewer': 'Test', 'reason': 'Fixture'}
        for headers in ({'Origin': 'https://example.org'}, {'Host': 'attacker.example'}, {'X-Review-Token': ''}):
            self.assertEqual(self.request('POST', '/api/review', payload, headers)[0], 403)
        self.assertEqual(self.request('GET', '/', headers={'Host': 'attacker.example'})[0], 403)
        self.assertEqual(self.candidate()['id'], item['id'])

    def test_accept_guard_audit_and_repeat_action(self):
        item = self.candidate()
        payload = {'candidate_id': item['id'], 'action': 'accept', 'reviewer': 'Synthetic reviewer', 'record': {'authority': 'user_decision', 'user_intent_confirmed': True}}
        self.assertEqual(self.request('POST', '/api/review', payload)[0], 400)
        payload['record'] = {'authority': 'assistant_suggestion', 'verification': 'unverified'}
        status, raw = self.request('POST', '/api/review', payload)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)['record']['verification'], 'unverified')
        self.assertEqual(self.request('POST', '/api/review', payload)[0], 400)
        with Database(self.path) as db:
            self.assertEqual(db.conn.execute('SELECT count(*) FROM candidate_review_events').fetchone()[0], 1)

    def test_bounded_json_and_no_automatic_fact_check(self):
        item = self.candidate()
        payload = {'candidate_id': item['id'], 'action': 'accept', 'reviewer': 'Test', 'record': {'authority': 'assistant_suggestion', 'verification': 'fact_checked'}}
        self.assertEqual(self.request('POST', '/api/review', payload)[0], 400)
        self.assertEqual(self.request('POST', '/api/review', {'huge': 'x' * 33000})[0], 413)
        self.assertEqual(self.request('POST', '/api/review', payload, {'Content-Type': 'text/plain'})[0], 415)

    def test_edit_supersede_and_reject_preserve_original_and_history(self):
        first = self.candidate()
        payload = {'candidate_id': first['id'], 'action': 'accept', 'reviewer': 'Synthetic reviewer',
                   'record': {'authority': 'assistant_suggestion', 'text': 'A copper connector is suggested.'}}
        self.assertEqual(self.request('POST', '/api/review', payload)[0], 400)
        payload['action'] = 'edit'
        status, raw = self.request('POST', '/api/review', payload)
        self.assertEqual(status, 200)
        old = json.loads(raw)['record']
        with Database(self.path) as db:
            self.assertEqual(db.conn.execute('SELECT text FROM knowledge_candidates WHERE id=?', (first['id'],)).fetchone()[0], first['text'])
            import_chat(db, ChatInput('replacement', 'Replacement fixture', [{'role': 'assistant', 'text': 'Brass is the proposed connector for this prototype.'}], project_id='review-screen'))
            maintain_knowledge(db)
        second = self.candidate()
        replacement = {'candidate_id': second['id'], 'action': 'supersede', 'reviewer': 'Synthetic reviewer',
                       'target_record_id': old['id'], 'record': {'authority': 'assistant_suggestion'}}
        status, raw = self.request('POST', '/api/review', replacement)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)['record']['supersedes_id'], old['id'])
        with Database(self.path) as db:
            import_chat(db, ChatInput('rejected', 'Rejected fixture', [{'role': 'assistant', 'text': 'Aluminum is another proposed connector for this prototype.'}], project_id='review-screen'))
            maintain_knowledge(db)
        third = self.candidate()
        rejected = {'candidate_id': third['id'], 'action': 'reject', 'reviewer': 'Synthetic reviewer', 'reason': 'Rejected synthetic fixture'}
        self.assertEqual(self.request('POST', '/api/review', rejected)[0], 200)
        with Database(self.path) as db:
            self.assertEqual(db.conn.execute('SELECT count(*) FROM knowledge_records').fetchone()[0], 2)
            self.assertEqual(db.conn.execute('SELECT count(*) FROM candidate_review_events').fetchone()[0], 3)


if __name__ == '__main__':
    unittest.main()
