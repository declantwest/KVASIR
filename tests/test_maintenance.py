import unittest

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.knowledge import save_knowledge, add_knowledge_link
from ai_data_memory.maintenance import maintain_knowledge, review_knowledge, complete_knowledge_task
from ai_data_memory.models import ChatInput


class MaintenanceTests(unittest.TestCase):
    def passage(self,db,text,chat='fixture',role='assistant',project='maintenance'):
        result=import_chat(db,ChatInput(chat,'Synthetic maintenance fixture',[{'role':role,'text':text}],project_id=project))
        return db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',(result['source_version_id'],)).fetchone()[0]

    def test_incremental_proposals_never_promote_and_new_revision_scans(self):
        with Database(':memory:') as db:
            self.passage(db,'I prefer the synthetic prototype connector to be copper.',role='user')
            first=maintain_knowledge(db)
            self.assertEqual(first['scanned_count'],1)
            self.assertEqual(first['candidates'][0]['source_role'],'user')
            self.assertEqual(first['candidates'][0]['verification'],'unverified')
            self.assertNotIn('authority',first['candidates'][0])
            self.assertEqual(db.conn.execute('SELECT count(*) FROM knowledge_records').fetchone()[0],0)
            self.assertEqual(maintain_knowledge(db)['scanned_count'],0)
            self.passage(db,'I prefer the synthetic prototype connector to be brass.',role='user')
            self.assertEqual(maintain_knowledge(db)['scanned_count'],1)
            review=review_knowledge(db)
            self.assertEqual(len(review['pending_candidates']),2)
            self.assertEqual(sum(r['current'] for r in review['pending_candidates']),1)

    def test_deliberate_batch_atomic_and_existing_authorization(self):
        with Database(':memory:') as db:
            passage=self.passage(db,'A synthetic procedure requires checking the connector before assembly.')
            maintain_knowledge(db)
            args={'text':'checking the connector before assembly.','kind':'procedure','passage_id':passage}
            with self.assertRaises(PermissionError):
                complete_knowledge_task(db,[args])
            with self.assertRaises(ValueError):
                complete_knowledge_task(db,[args,{**args,'passage_id':'missing'}],authorized=True)
            self.assertEqual(db.conn.execute('SELECT count(*) FROM knowledge_records').fetchone()[0],0)
            self.assertEqual(db.conn.execute('SELECT status FROM knowledge_candidates').fetchone()[0],'pending')
            complete_knowledge_task(db,[args],authorized=True)
            self.assertEqual(db.conn.execute('SELECT status FROM knowledge_candidates').fetchone()[0],'reviewed')

    def test_review_flags_and_potential_conflicts(self):
        with Database(':memory:') as db:
            p1=self.passage(db,'Synthetic connector material is copper. Which enclosure should be used?',chat='one')
            p2=self.passage(db,'Synthetic connector material is brass.',chat='two')
            a=save_knowledge(db,'Synthetic connector material is copper.','fact',p1,
                subject='connector',predicate='material',valid_until='2020-01-01T00:00:00+00:00')
            b=save_knowledge(db,'Synthetic connector material is brass.','fact',p2,
                subject='connector',predicate='material',review_after='2020-01-01T00:00:00+00:00')
            question=save_knowledge(db,'Which enclosure should be used?','unresolved_question',p1)
            add_knowledge_link(db,a['id'],'contradicts',b['id'])
            review=review_knowledge(db)
            reasons={item['record_id']:item['reasons'] for item in review['review_items']}
            self.assertIn('expired',reasons[a['id']])
            self.assertIn('review_due',reasons[b['id']])
            self.assertIn('explicit_contradiction',reasons[a['id']])
            self.assertIn('unresolved_question',reasons[question['id']])
            self.assertEqual(len(review['potential_conflicts']),1)
            add_knowledge_link(db,b['id'],'answers',question['id'])
            reasons={item['record_id']:item['reasons'] for item in review_knowledge(db)['review_items']}
            self.assertNotIn('unresolved_question',reasons[question['id']])


if __name__=='__main__':
    unittest.main()
