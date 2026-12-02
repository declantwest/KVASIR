import json
import unittest
from unittest.mock import patch
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.working_memory import extract_source, list_working_memory, maintain_working_memory

class FakeModel:
    def __init__(self, body): self.body=body
    def stream(self,*args,**kwargs): yield json.dumps(self.body)

class WorkingMemoryTests(unittest.TestCase):
    def setUp(self):
        self.ingestion_patch=patch('ai_data_memory.working_memory_runtime.ingest_source',return_value={})
        self.ingestion_patch.start()
        self.db=Database(':memory:')
        self.messages=[{'role':'user','text':'I prefer copper connectors. Never use glue. We still need to test the boat.','created_at':'2026-11-01T10:00:00Z'},
                       {'role':'assistant','text':'I suggest brass connectors. Implemented the adapter.','created_at':'2026-11-01T10:01:00Z'}]
        self.imported=import_chat(self.db,ChatInput('wm-test','Choices',self.messages,project_id='fixture'))
        self.version=self.imported['source_version_id']
        self.p=list(self.db.conn.execute('SELECT * FROM passages WHERE source_version_id=? ORDER BY ordinal',(self.version,)))
    def tearDown(self):
        self.db.close()
        self.ingestion_patch.stop()
    def test_rules_meaning_and_no_adoption(self):
        result=extract_source(self.db,self.version)
        self.assertEqual(result['status'],'complete')
        rows=list_working_memory(self.db)
        self.assertEqual({r['kind'] for r in rows},{'preference','constraint','unfinished_work','outcome'})
        report=next(r for r in rows if r['speaker']=='assistant')
        self.assertEqual(report['authority'],'assistant_report')
        self.assertTrue(all(r['verification']=='unverified' for r in rows))
        self.assertEqual(extract_source(self.db,self.version)['records_saved'],result['records_saved'])
        self.assertTrue(extract_source(self.db,self.version)['unchanged'])
        self.assertEqual(maintain_working_memory(self.db)['sources_processed'],0)
    def test_semantic_grounding_metadata_and_invalid_evidence(self):
        model=FakeModel({'memories':[
            {'passage_id':self.p[1]['id'],'kind':'decision','quote':'I suggest brass connectors.','authority':'user_decision','verification':'fact_checked','project_id':'other','supersedes_id':'invented','subject':'connector','value':'brass'},
            {'passage_id':self.p[0]['id'],'kind':'decision','quote':'We decided to use gold.'}]})
        result=extract_source(self.db,self.version,mode='semantic',generator=model)
        self.assertEqual(result['rejected'],1)
        self.assertEqual(result['status'],'partial_rejected')
        row=list_working_memory(self.db)[0]
        self.assertEqual(row['authority'],'assistant_suggestion')
        self.assertEqual(row['verification'],'unverified')
        self.assertEqual(row['project_id'],self.imported['project_id'])
        self.assertIsNone(row['supersedes_id'])
        self.assertEqual(row['quote'],'I suggest brass connectors.')
    def test_failure_is_degraded_and_does_not_starve_new_sources(self):
        result=extract_source(self.db,self.version,mode='semantic')
        self.assertEqual(result['status'],'degraded_rules')
        self.assertIn('No local semantic',result['error'])
        result=maintain_working_memory(self.db,mode='semantic')
        self.assertEqual(result['sources_processed'],0)
        fresh=import_chat(self.db,ChatInput('wm-new','Fresh',[{'role':'user','text':'I prefer steel connectors.'}],project_id='fixture'))
        self.assertEqual(maintain_working_memory(self.db,mode='semantic')['sources_processed'],1)
    def test_old_source_excluded_and_history_preserved(self):
        extract_source(self.db,self.version)
        import_chat(self.db,ChatInput('wm-test','Choices',[{'role':'user','text':'I prefer steel connectors.'}],project_id='fixture'))
        self.assertEqual(list_working_memory(self.db),[])
        self.assertGreater(len(list_working_memory(self.db,include_history=True)),0)
        self.assertEqual(extract_source(self.db,self.version)['status'],'historical_or_empty')
    def test_semantic_model_not_run_inside_import_transaction(self):
        with self.db.transaction():
            with self.assertRaises(ValueError): extract_source(self.db,self.version,mode='semantic',generator=FakeModel({'memories':[]}))
    def test_bounds_reported_and_foreign_project_isolated(self):
        result=extract_source(self.db,self.version,max_passages=1)
        self.assertTrue(result['bounded'])
        self.assertEqual(result['passages_considered'],1)
        self.assertEqual(list_working_memory(self.db,project_id='other'),[])
    def test_empty_semantic_output_valid_and_not_rule_success(self):
        result=extract_source(self.db,self.version,mode='semantic',generator=FakeModel({'memories':[]}))
        self.assertEqual(result['records_saved'],0)
        self.assertEqual(result['extractor'],'working-memory-v2:semantic')
        self.assertEqual(result['status'],'complete')

    def test_bounded_batches_resume_to_full_coverage(self):
        first=extract_source(self.db,self.version,max_passages=1)
        self.assertEqual(first['next_offset'],1)
        self.assertEqual(first['status'],'bounded')
        second=extract_source(self.db,self.version,max_passages=1)
        self.assertEqual(second['passage_offset'],1)
        self.assertEqual(second['status'],'complete')
        self.assertEqual(len(list_working_memory(self.db)),4)
    def test_extract_then_resolve_explicit_correction(self):
        from ai_data_memory.working_memory_resolution import resolve_working_memory
        imported=import_chat(self.db,ChatInput('wm-correction','Correction',[
            {'role':'user','text':'Use copper for connector.','created_at':'2026-11-02T10:00:00Z'},
            {'role':'user','text':'Change connector from copper to brass.','created_at':'2026-11-02T10:01:00Z'}],project_id='fixture'))
        extract_source(self.db,imported['source_version_id'])
        rows=[r for r in list_working_memory(self.db) if r['source_version_id']==imported['source_version_id']]
        resolved=resolve_working_memory(rows)
        self.assertEqual(len(resolved['links']),1)
        self.assertEqual(len(resolved['current']),1)
        self.assertEqual(resolved['current'][0]['value'],'brass')
    def test_semantic_enriches_rule_card_without_promoting_authority(self):
        extract_source(self.db,self.version)
        quote='I prefer copper connectors.'
        model=FakeModel({'memories':[dict(passage_id=self.p[0]['id'],kind='preference',quote=quote,subject='connectors',predicate='choice',value='copper')]})
        result=extract_source(self.db,self.version,mode='semantic',generator=model)
        self.assertEqual(result['records_saved'],0)
        row=next(r for r in list_working_memory(self.db) if r['quote']==quote)
        self.assertEqual(row['subject'],'connectors')
        self.assertEqual(row['value'],'copper')
        self.assertEqual(row['authority'],'user_statement')
        self.assertEqual(row['verification'],'unverified')
        self.assertTrue(row['extractor'].endswith(':semantic'))

    def test_generic_speaker_subject_cannot_merge_unrelated_decisions(self):
        model=FakeModel({'memories':[dict(passage_id=self.p[0]['id'],kind='preference',quote='I prefer copper connectors.',subject='user',predicate='preference',value='copper')]})
        extract_source(self.db,self.version,mode='semantic',generator=model)
        row=list_working_memory(self.db)[0]
        self.assertIsNone(row['subject'])
        self.assertEqual(row['predicate'],'choice')
        self.assertEqual(row['verification'],'unverified')

if __name__=='__main__': unittest.main()
