import sqlite3
import unittest

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.knowledge import save_knowledge, get_knowledge, list_knowledge, add_knowledge_link


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')
        imported = import_chat(self.db,ChatInput('knowledge-test','Synthetic choices',[
            {'role':'user','text':'Use copper. Use brass. Which engine should we choose?'},
            {'role':'assistant','text':'Consider an aluminum connector.'}],project_id='fixture'))
        self.passages = list(self.db.conn.execute('SELECT * FROM passages WHERE source_version_id=? ORDER BY ordinal',(imported['source_version_id'],)))

    def tearDown(self):
        self.db.close()

    def save(self,text='Use copper.',**kwargs):
        return save_knowledge(self.db,text,'decision',self.passages[0]['id'],authority='user_decision',**kwargs)

    def test_compact_evidence_idempotence_and_expansion(self):
        first = self.save(aliases=['connector','copper choice'])
        self.assertEqual(first['id'], self.save(aliases=['copper choice','connector'])['id'])
        self.assertEqual(len(first['evidence_links']),1)
        self.assertNotIn('passage_text',first['evidence_links'][0])
        full = get_knowledge(self.db,first['id'],include_evidence=True)
        self.assertEqual(full['evidence_links'][0]['quote'],'Use copper.')
        self.assertTrue(first['current'])
        self.assertEqual(len(list_knowledge(self.db,project_id=first['project_id'])),1)

    def test_authority_and_quote_validation_atomic(self):
        for kwargs in ({'authority':'assistant_suggestion'}, {'authority':'external_claim'}):
            with self.assertRaises(ValueError):
                save_knowledge(self.db,'Use copper.','fact',self.passages[0]['id'],**kwargs)
        with self.assertRaises(ValueError):
            self.save('Invented fact')
        with self.assertRaises(ValueError):
            self.save(verification='fact_checked')
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM knowledge_records').fetchone()[0],0)
        paraphrase = self.save('The connector choice is copper.',evidence_quote='Use copper.')
        self.assertEqual(paraphrase['verification'],'unverified')

    def test_supersession_history_and_immutable_records(self):
        first = self.save()
        second = self.save('Use brass.',supersedes_id=first['id'])
        old = get_knowledge(self.db,first['id'])
        self.assertEqual(old['superseded_by'],second['id'])
        self.assertFalse(old['active'])
        self.assertEqual([r['id'] for r in list_knowledge(self.db)],[second['id']])
        with self.assertRaises(ValueError):
            self.save('Use brass.',title='branch',supersedes_id=first['id'])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.conn.execute('UPDATE knowledge_records SET text=? WHERE id=?',('rewrite',second['id']))

    def test_freshness_contradictions_and_source_revision(self):
        first = self.save(review_after='2020-01-01T00:00:00Z',valid_until='2020-01-02T00:00:00Z')
        second = self.save('Use brass.')
        add_knowledge_link(self.db,first['id'],'contradicts',second['id'],evidence_passage_id=self.passages[0]['id'])
        updated = get_knowledge(self.db,first['id'])
        self.assertTrue(updated['expired'])
        self.assertTrue(updated['review_due'])
        self.assertTrue(updated['contradictions'])
        import_chat(self.db,ChatInput('knowledge-test','Synthetic choices',[{'role':'user','text':'Use steel.'}],project_id='fixture'))
        self.assertFalse(get_knowledge(self.db,first['id'])['current'])
        self.assertEqual(list_knowledge(self.db),[])
        self.assertEqual(len(list_knowledge(self.db,include_history=True)),2)


if __name__ == '__main__':
    unittest.main()
