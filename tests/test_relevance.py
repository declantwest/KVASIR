import copy,unittest
from ai_data_memory.relevance import rank_results
from desktop_search import search_desktop
class RelevanceTests(unittest.TestCase):
 def item(self,id,text,**kw):return dict(passage_id=id,text=text,title='Memory',project_id='p',role='assistant',source_version_id='v'+id,**kw)
 def test_exact_duplicates_group_without_mutating_source(self):
  a=self.item('a','Choose copper.');b=self.item('b','Choose  copper.');before=copy.deepcopy([a,b]);rows,stats=rank_results('copper',[a,b]);self.assertEqual(len(rows),1);self.assertEqual(rows[0]['duplicate_count'],1);self.assertEqual(stats['duplicates_grouped'],1);self.assertEqual([a,b],before);self.assertEqual(rows[0]['source_version_id'],'va')
 def test_roles_projects_and_changed_status_never_merge(self):
  a=self.item('a','Choose copper.');b=dict(a,passage_id='b',role='user');c=dict(a,passage_id='c',project_id='other');d=dict(a,passage_id='d',has_superseded_decisions=True);self.assertEqual(len(rank_results('copper',[a,b,c,d])[0]),4)
 def test_negations_and_numbers_are_not_fuzzy_duplicates(self):
  rows,_=rank_results('copper',[self.item('a','Choose copper with limit 15.'),self.item('b','Do not choose copper with limit 15.'),self.item('c','Choose copper with limit 16.')]);self.assertEqual(len(rows),3)
 def test_specific_body_topic_ranks_above_generic_context(self):
  a=self.item('a','A volume uses spherical coordinates.');b=self.item('b','Cylindrical coordinates use a radius and height.');rows,_=rank_results('cylindrical coordinates',[a,b]);self.assertEqual(rows[0]['passage_id'],'b')
 def test_completed_state_beats_old_proposal(self):
  a=self.item('a','Proposed local generation model candidate; no implementation changes made.');b=self.item('b','Local answers installed. Default: Qwen model in GGUF format.');rows,_=rank_results('Which local generation model is installed?',[a,b]);self.assertEqual(rows[0]['passage_id'],'b')
 def test_weak_unrelated_match_is_not_answer_evidence(self):
  rows,_=rank_results('my bank password',[self.item('a','Local models preserve privacy.',vector_score=.41)]);self.assertFalse(rows[0]['answer_eligible']);self.assertEqual(rows[0]['match_quality'],'related')
 def test_strong_semantic_paraphrase_is_retained(self):
  rows,_=rank_results('recurring schedule',[self.item('a','Run it each morning.',vector_score=.7)]);self.assertTrue(rows[0]['answer_eligible'])
 def test_authority_and_claims_are_preserved(self):
  a=self.item('a','Copper was suggested.',verification='unverified',decisions=[{'text':'copper','active':False,'origin':'inferred'}]);row=rank_results('copper',[a])[0][0];self.assertEqual(row['verification'],'unverified');self.assertEqual(row['decisions'],a['decisions']);self.assertNotIn('verified',row)
 def test_desktop_limit_validation(self):
  for value in (0,51,True):
   with self.assertRaises(ValueError):search_desktop('copper','unused',limit=value)
if __name__=='__main__':unittest.main()
