import unittest
import json
import tempfile
from pathlib import Path

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput, ROOT
from ai_data_memory.knowledge import save_knowledge, add_knowledge_link
from ai_data_memory.knowledge_evaluation import load_questions, score_candidates, _aggregate, seed_reviewed_records
from ai_data_memory.knowledge_search import search_knowledge


class KnowledgeEvaluationTests(unittest.TestCase):
    def test_gold_fixture_coverage_and_provenance(self):
        cases=load_questions()['cases']
        self.assertGreaterEqual(len(cases),20)
        self.assertGreaterEqual(len({c['project'] for c in cases}),3)
        for case in cases:
            if case['expected_status']=='supported':
                self.assertIn(case['expected_answer'],case['seed_record']['text'])
                self.assertEqual(case['seed_record']['verification'],'source_checked')

    def test_answer_requires_correct_source_not_matching_name_only(self):
        case={'id':'synthetic','expected_status':'supported','expected_answer':'copper',
              'expected_passage_ids':['gold'],'expected_authority':'user_decision'}
        packet={'results':[{'text':'copper','passage_id':'wrong'}]}
        self.assertFalse(score_candidates(case,packet,1)['answer_supported_in_candidates'])
        packet={'results':[{'text':'copper','authority':'assistant_suggestion',
                           'evidence_links':[{'passage_id':'gold'}]}]}
        scored=score_candidates(case,packet,1)
        self.assertTrue(scored['answer_supported_in_candidates'])
        self.assertFalse(scored['authority_preserved'])
        self.assertEqual(_aggregate([scored])['missed_information_count'],0)

    def test_related_hit_does_not_count_as_answer_to_unknown(self):
        case={'id':'unknown','expected_status':'insufficient_evidence',
              'expected_answer':None,'expected_passage_ids':[]}
        row=score_candidates(case,{'results':[{'text':'related topic','passage_id':'p'}]},0)
        self.assertTrue(row['requires_answerability_review'])
        self.assertFalse(row['no_candidate_for_unknown'])

    def test_review_date_correction_preserves_history_and_deduplicates(self):
        runtime=ROOT/'.test-runtime'
        runtime.mkdir(exist_ok=True)
        with Database(':memory:') as db, tempfile.TemporaryDirectory(dir=runtime) as folder:
            imported=import_chat(db,ChatInput('review-fixture','Synthetic review',[
                {'role':'user','text':'Use copper.'}]))
            pid=db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',
                                (imported['source_version_id'],)).fetchone()[0]
            args={'text':'Use copper.','kind':'decision','passage_id':pid,'authority':'user_decision',
                  'verification':'source_checked','evidence':'Synthetic review fixture',
                  'verified_at':'2020-01-01T00:00:00Z'}
            old=save_knowledge(db,**args)
            args['verified_at']='2020-01-02T00:00:00Z'
            path=Path(folder)/'questions.json'
            path.write_text(json.dumps({'cases':[{'id':'review','expected_status':'supported',
                'expected_answer':'copper','expected_passage_ids':[pid],'seed_record':args}]}),encoding='utf-8')
            first=seed_reviewed_records(db,path)['records'][0]
            second=seed_reviewed_records(db,path)['records'][0]
            self.assertEqual(first['id'],second['id'])
            self.assertEqual(first['supersedes_id'],old['id'])
            self.assertEqual(db.conn.execute('SELECT count(*) FROM knowledge_records').fetchone()[0],2)

    def test_synthetic_history_conflict_and_outdated_records(self):
        # These cases are synthetic and never appear as real project gold facts.
        with Database(':memory:') as db:
            result=import_chat(db,ChatInput('synthetic-evaluation','Synthetic fixture',[
                {'role':'user','text':'Use copper. Use brass. Use steel.'}],project_id='synthetic'))
            passage=db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',
                                   (result['source_version_id'],)).fetchone()[0]
            first=save_knowledge(db,'Use copper.','decision',passage,authority='user_decision')
            second=save_knowledge(db,'Use brass.','decision',passage,authority='user_decision',supersedes_id=first['id'])
            third=save_knowledge(db,'Use steel.','decision',passage,authority='user_decision',
                                 valid_until='2020-01-01T00:00:00Z')
            add_knowledge_link(db,second['id'],'contradicts',third['id'])
            current=search_knowledge(db,'copper',project_id='synthetic')
            self.assertFalse(any(r['id']==first['id'] for r in current['results']))
            historical=search_knowledge(db,'copper',include_history=True)
            self.assertTrue(any(r['id']==first['id'] and r['historical'] for r in historical['results']))
            steel=search_knowledge(db,'steel')['results'][0]
            self.assertTrue(steel['expired'])
            self.assertEqual(steel['reuse_policy'],'review_required')


if __name__=='__main__':
    unittest.main()
