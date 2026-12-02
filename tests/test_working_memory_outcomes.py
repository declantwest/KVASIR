import unittest
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.working_memory_outcomes import (capture_work_outcome,capture_source_outcomes,
    list_work_outcomes,classify_work_report,capture_app_turn)

class WorkOutcomeTests(unittest.TestCase):
    def setUp(self): self.db=Database(':memory:')
    def tearDown(self): self.db.close()
    def chat(self,key,texts,project='outcomes-p',metadata=None):
        messages=[dict(id=str(i),role=role,text=text,created_at='2026-11-20T10:%02d:00Z'%i) for i,(role,text) in enumerate(texts)]
        result=import_chat(self.db,ChatInput(key,key,messages,project_id=project,metadata=metadata or {}))
        passages=[dict(r) for r in self.db.conn.execute('SELECT * FROM passages WHERE source_version_id=? ORDER BY ordinal',(result['source_version_id'],))]
        return result,passages
    def test_checks_are_sourced_reports_not_fact_checks(self):
        result,p=self.chat('checks',[('assistant','All 42 tests passed.')])
        captured=capture_work_outcome(self.db,p[0]['id'])
        self.assertEqual(captured['category'],'reported_check')
        row=next(x for x in list_work_outcomes(self.db) if x['id']==captured['outcome_id'])
        self.assertEqual(row['authority'],'assistant_report')
        self.assertEqual(row['verification'],'unverified')
        self.assertFalse(row['independent_fact_check'])
        self.assertEqual(row['evidence'][0]['passage_id'],p[0]['id'])
    def test_proposals_negation_and_quoted_claims_do_not_complete_work(self):
        self.assertEqual(classify_work_report('I will implement the adapter.'),'proposed')
        self.assertEqual(classify_work_report('The adapter is not yet implemented.'),'open')
        self.assertIsNone(classify_work_report('For example, all 42 tests passed.'))
        self.assertIsNone(classify_work_report('Did all 42 tests pass?'))
        _,p=self.chat('proposal',[('assistant','I will implement the adapter.')])
        with self.assertRaises(ValueError):capture_work_outcome(self.db,p[0]['id'],category='completed')
    def test_unfounded_excerpt_and_missing_source_rejected(self):
        _,p=self.chat('exact',[('assistant','Implemented the adapter.')])
        with self.assertRaises(ValueError):capture_work_outcome(self.db,p[0]['id'],'Implemented a rocket.')
        with self.assertRaises(ValueError):capture_work_outcome(self.db,'missing')
    def test_duplicate_claim_retains_each_passage_within_task_source(self):
        _,p=self.chat('one',[('assistant','Implemented the adapter.'),('assistant','Implemented the adapter.')])
        first=capture_work_outcome(self.db,p[0]['id']);second=capture_work_outcome(self.db,p[1]['id'])
        self.assertEqual(first['outcome_id'],second['outcome_id'])
        capture_work_outcome(self.db,p[0]['id'])
        row=next(x for x in list_work_outcomes(self.db) if x['id']==first['outcome_id'])
        self.assertEqual({e['passage_id'] for e in row['evidence']},{p[0]['id'],p[1]['id']})
        self.assertEqual(row['task_scope'],'source')
    def test_same_words_from_separate_tasks_remain_separate_occurrences(self):
        _,a=self.chat('task-a',[('assistant','Implemented the adapter.')])
        _,b=self.chat('task-b',[('assistant','Implemented the adapter.')])
        ca=capture_work_outcome(self.db,a[0]['id']);cb=capture_work_outcome(self.db,b[0]['id'])
        self.assertNotEqual(ca['outcome_id'],cb['outcome_id'])
    def test_negated_checks_and_hypotheticals_are_not_successes(self):
        self.assertEqual(classify_work_report('Tests did not pass.'),'open')
        self.assertEqual(classify_work_report('The smoke tests have not run.'),'open')
        self.assertEqual(classify_work_report('No tests passed.'),'failed')
        self.assertEqual(classify_work_report('No tests failed.'),'reported_check')
        self.assertIsNone(classify_work_report('If tests passed, the adapter is completed.'))
        self.assertEqual(classify_work_report('The tests should pass.'),'proposed')
    def test_imported_note_role_does_not_establish_user_authority(self):
        imported,p=self.chat('note',[('user','Implemented the adapter.')])
        prior=capture_work_outcome(self.db,p[0]['id'])
        self.assertEqual(prior['authority'],'user_statement')
        with self.db.transaction() as conn:conn.execute("UPDATE sources SET kind='note' WHERE id=?",(imported['source_id'],))
        row=capture_work_outcome(self.db,p[0]['id'])
        self.assertEqual(row['authority'],'external_claim')
        memory=self.db.conn.execute('SELECT authority FROM working_memory_records WHERE passage_id=?',(p[0]['id'],)).fetchone()
        self.assertEqual(memory['authority'],'external_claim')
        outcome=self.db.conn.execute('SELECT authority FROM working_outcomes WHERE id=?',(row['outcome_id'],)).fetchone()
        self.assertEqual(outcome['authority'],'external_claim')
    def test_source_revision_excludes_old_claim_but_preserves_history(self):
        _,p=self.chat('revised',[('assistant','Implemented the adapter.')])
        first=capture_work_outcome(self.db,p[0]['id'])
        self.chat('revised',[('assistant','The adapter is not yet implemented.')])
        self.assertEqual(capture_work_outcome(self.db,p[0]['id'])['status'],'historical_source')
        self.assertNotIn(first['outcome_id'],{r['id'] for r in list_work_outcomes(self.db)})
        self.assertIn(first['outcome_id'],{r['id'] for r in list_work_outcomes(self.db,include_history=True)})
    def test_projects_do_not_share_outcomes(self):
        a,pa=self.chat('a',[('assistant','Implemented the adapter.')],project='one')
        b,pb=self.chat('b',[('assistant','Implemented the adapter.')],project='two')
        ca=capture_work_outcome(self.db,pa[0]['id']);cb=capture_work_outcome(self.db,pb[0]['id'])
        self.assertNotEqual(ca['outcome_id'],cb['outcome_id'])
        self.assertEqual({x['project_id'] for x in list_work_outcomes(self.db,project_id=a['project_id'])},{a['project_id']})
    def test_app_generated_reply_is_not_reimported_as_fact(self):
        fixture,_=self.chat('scope',[('user','I prefer copper connectors.')])
        result=capture_app_turn(self.db,'conversation-1',{'project_id':fixture['project_id']},'Please build the adapter.','Implemented the adapter.',turn_id='turn-1',created_at='2026-11-20T12:00:00Z')
        self.assertFalse(result['assistant_in_memory'])
        rows=self.db.conn.execute('SELECT role,text FROM passages WHERE source_version_id=?',(result['source_version_id'],)).fetchall()
        self.assertEqual([(r['role'],r['text']) for r in rows],[('user','Please build the adapter.')])
        _,p=self.chat('generated',[('assistant','Implemented the adapter.')],metadata={'generated_answer_not_independent':True})
        self.assertEqual(capture_work_outcome(self.db,p[0]['id'])['status'],'generated_answer_excluded')
    def test_old_run_version_is_rebuilt_with_scoped_identity(self):
        imported,p=self.chat('upgrade',[('assistant','Implemented the adapter.')])
        capture_source_outcomes(self.db,imported['source_version_id'])
        with self.db.transaction() as conn:
            conn.execute("UPDATE working_outcome_runs SET extractor='work-outcomes-v1' WHERE source_version_id=?",(imported['source_version_id'],))
        result=capture_source_outcomes(self.db,imported['source_version_id'])
        self.assertEqual(result['examined'],1)
        self.assertNotIn('unchanged',result)
    def test_bounded_task_end_scan_resumes(self):
        imported,p=self.chat('bounded',[('assistant','Implemented the adapter.'),('assistant','Tests failed on the boat.')])
        first=capture_source_outcomes(self.db,imported['source_version_id'],max_passages=1)
        second=capture_source_outcomes(self.db,imported['source_version_id'],max_passages=1)
        self.assertIn(first['status'],{'bounded','complete'})
        self.assertEqual(second['status'],'complete')
        self.assertGreaterEqual(len(list_work_outcomes(self.db)),2)

    def test_without_error_is_not_a_failed_check(self):
        self.assertEqual(classify_work_report('The tests passed without error.'),'reported_check')
        self.assertEqual(classify_work_report('Tests passed without error, but deployment failed.'),'failed')

if __name__=='__main__':unittest.main()
