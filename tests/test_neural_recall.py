"""Behavior checks for recorded associations, not a biological-brain claim."""
import sqlite3
import unittest
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.concepts import save_concept,assign_concept,review_concept_assignment
from ai_data_memory.service import save_memory
from ai_data_memory.neural_recall import recall_associations

class NeuralRecallTests(unittest.TestCase):
    def setUp(self):
        self.db=Database(':memory:')
        self.seed,self.seed_id=self.chat('calibration','Amber calibration uses torsion lattice panels.')
        self.target,self.target_id=self.chat('cells','Hexagonal cells survive vibration.',self.seed['project_id'])
        self.concept=save_concept(self.db,'torsion lattice','Engineering','panel geometry','A structural layout.')['id']
        self.seed_tag=self.tag(self.seed_id,'torsion lattice panels')
        self.target_tag=self.tag(self.target_id,'Hexagonal cells survive vibration.')
    def tearDown(self):self.db.close()
    def chat(self,key,text,project='Association fixture',role='user'):
        imported=import_chat(self.db,ChatInput(key,key,[dict(role=role,text=text,created_at='2026-11-01T10:00:00Z')],project_id=project))
        pid=self.db.conn.execute('SELECT id FROM passages WHERE source_version_id=? ORDER BY ordinal',(imported['source_version_id'],)).fetchone()[0]
        return imported,pid
    def tag(self,pid,quote):
        item=assign_concept(self.db,self.concept,pid,quote,origin='neural-fixture-review')
        review_concept_assignment(self.db,item['id'],'accepted','Exact source supports this shared structural concept.')
        return item['id']
    def recall(self,**kwargs):
        return recall_associations(self.db,'How do we improve amber calibration?',self.seed['project_id'],[self.seed_id],**kwargs)
    def test_association_recovers_missing_keyword_target_and_actual_path(self):
        packet=self.recall()
        target=next(x for x in packet['evidence'] if x['passage_id']==self.target_id)
        self.assertNotIn('amber',target['text'].lower())
        self.assertNotIn('calibration',target['text'].lower())
        self.assertEqual(target['role'],'user');self.assertEqual(target['source_version_id'],self.target['source_version_id'])
        path=next(x for x in packet['activation_trace'] if x['associated_passage_id']==self.target_id)['path']
        self.assertEqual([e['assignment_id'] for e in path],[self.seed_tag,self.target_tag])
        for edge in path:
            stored=self.db.conn.execute('SELECT quote FROM concept_assignments WHERE id=?',(edge['assignment_id'],)).fetchone()
            self.assertEqual(stored['quote'],edge['quote'])
        self.assertEqual(target['verification'],'unverified')
    def test_wrong_project_and_rejected_tags_do_not_propagate(self):
        other,pid=self.chat('foreign','Triangular cells are a different design.','Different project')
        self.tag(pid,'Triangular cells are a different design.')
        self.assertNotIn(pid,{x['passage_id'] for x in self.recall()['evidence']})
        review_concept_assignment(self.db,self.target_tag,'rejected','Incorrect association, do not recall through it.')
        self.assertNotIn(self.target_id,{x['passage_id'] for x in self.recall()['evidence']})
    def test_stale_source_and_expired_decision_are_excluded(self):
        save_memory(self.db,'Hexagonal cells survive vibration.',passage_id=self.target_id,origin='explicit',role='user',verification='source_checked',verified_at='2026-11-01T12:00:00Z',valid_until='2026-11-02T12:00:00Z',evidence='Exact source inspected for this fixture.')
        self.assertNotIn(self.target_id,{x['passage_id'] for x in self.recall()['evidence']})
        self.chat('cells','Octagonal cells are now under consideration.',self.seed['project_id'])
        self.assertNotIn(self.target_id,{x['passage_id'] for x in self.recall()['evidence']})
    def test_unrelated_seed_and_high_degree_hub_do_not_expand(self):
        self.assertEqual(recall_associations(self.db,'Quasar porcupine migration',self.seed['project_id'],[self.seed_id])['evidence'],[])
        for i in range(3):
            _,pid=self.chat('extra-'+str(i),'An additional independent shape specimen '+str(i)+'.',self.seed['project_id'])
            self.tag(pid,'An additional independent shape specimen '+str(i)+'.')
        packet=self.recall(max_degree=2)
        self.assertEqual(packet['evidence'],[])
        self.assertGreaterEqual(packet['coverage']['high_degree_concepts_skipped'],1)
    def test_source_kind_and_assistant_proposal_keep_original_authority(self):
        _,pid=self.chat('proposal','I suggest corrugated cells.',self.seed['project_id'],role='assistant')
        self.tag(pid,'I suggest corrugated cells.')
        item=next(x for x in self.recall()['evidence'] if x['passage_id']==pid)
        self.assertEqual(item['role'],'assistant');self.assertNotIn(item['authority'],{'user_statement','user_decision'})
        with self.db.transaction() as conn:conn.execute("UPDATE sources SET kind='note' WHERE id=?",(self.target['source_id'],))
        item=next(x for x in self.recall()['evidence'] if x['passage_id']==self.target_id)
        self.assertEqual(item['authority'],'external_claim')
    def test_read_only_and_missing_or_forged_seeds(self):
        before=self.db.conn.total_changes
        denied={sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_CREATE_INDEX,sqlite3.SQLITE_ALTER_TABLE}
        self.db.conn.set_authorizer(lambda action,*args:sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK)
        try:packet=self.recall()
        finally:self.db.conn.set_authorizer(None)
        self.assertTrue(packet['evidence']);self.assertEqual(self.db.conn.total_changes,before)
        self.assertEqual(recall_associations(self.db,'Amber calibration',None,['not-a-stored-passage'])['evidence'],[])
    def test_conflicting_current_choices_do_not_return_as_settled(self):
        _,pid=self.chat('choice','Use copper for torsion connector.',self.seed['project_id'])
        self.tag(pid,'Use copper for torsion connector.')
        self.chat('choice-conflict','Use brass for torsion connector.',self.seed['project_id'])
        packet=self.recall()
        self.assertNotIn(pid,{x['passage_id'] for x in packet['evidence']})

    def test_task_context_uses_associated_source_and_exposes_actual_path(self):
        from ai_data_memory.working_memory_context import build_task_context
        diagnostics={}
        packet=build_task_context(self.db,'How do we improve amber calibration?',self.seed['project_id'],max_context_chars=6000,diagnostics=diagnostics)
        target=next(e for e in packet['evidence'] if e['passage_id']==self.target_id)
        self.assertEqual(target['retrieval_origin'],'recorded_association')
        self.assertEqual(target['text'],'Hexagonal cells survive vibration.')
        trace=next(t for t in diagnostics['activation_trace'] if t['associated_passage_id']==self.target_id)
        self.assertEqual(trace['seed_source_uri'],self.seed.get('source_uri') or 'export:chat:calibration')
        self.assertTrue(trace['associated_source_uri'])
        import json
        self.assertLessEqual(len(json.dumps(packet,ensure_ascii=False)),6000)

if __name__=='__main__':unittest.main()
