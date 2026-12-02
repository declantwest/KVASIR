import copy,unittest
from unittest.mock import patch
from ai_data_memory.evidence_selection import support_details,scope_candidates
from ai_data_memory.relevance import rank_results
from desktop_search import search_desktop
def item(identity,text,**extra):return dict(passage_id=identity,source_version_id='v'+identity,project_id='p',role='assistant',source_kind='chat',title='Memory',text=text,**extra)
class EvidenceSelectionTests(unittest.TestCase):
    def test_single_word_neighbors_rejected(self):
        rows,_=rank_results('Explain Lumen theorem',[item('a','The course has immaculate lumen greens.'),item('b','The kinetic energy theorem relates work to speed.'),item('c','Lumen theorem relates the two boundary quantities.')]);self.assertEqual({r['passage_id']:r['answer_eligible'] for r in rows},{'a':False,'b':False,'c':True});self.assertEqual(rows[0]['passage_id'],'c')
    def test_title_only_not_support(self):
        candidate=item('a','No substantive passage about this topic.');candidate['title']='Lumen theorem';self.assertFalse(support_details('Lumen theorem',candidate)['answer_eligible'])
    def test_strong_semantic_paraphrase(self):
        support=support_details('recurring schedule',item('a','Run it each morning.',vector_score=.70));self.assertTrue(support['answer_eligible']);self.assertEqual(support['support_kind'],'semantic_candidate')
    def test_partial_semantic_neighbor_rejected(self):self.assertFalse(support_details('cylindrical coordinates',item('a','Spherical coordinates describe a volume.',vector_score=.70))['answer_eligible'])
    def test_archive_lookup_and_design_references_keep_the_topic(self):
        lead = item('a','Dust-shedding glazing was proposed.')
        result = support_details('What glazing did we come up with for one of our designs?', lead)
        self.assertEqual(result['support_topics'], ['glazing'])
        self.assertTrue(result['answer_eligible'])
        result = support_details('What glazing did we come up with for our greenhouse design?', lead)
        self.assertEqual(result['support_topics'], ['glazing', 'greenhouse', 'design'])
        self.assertFalse(result['answer_eligible'])
    def test_request_words_removed(self):
        support=support_details('What voice options did we try before settling on the current one?',item('a','Use that voice now.'));self.assertEqual(support['support_topics'],['voice']);self.assertTrue(support['answer_eligible'])
    def test_body_not_limited_to_first32_tokens(self):
        text=' '.join('word'+str(i) for i in range(40))+' Lumen theorem establishes the boundary relation.';self.assertTrue(support_details('Lumen theorem',item('a',text))['answer_eligible'])
    def test_sparse_reference_provisional(self):
        candidate=item('a','Use that one.',vector_score=.60);candidate['role']='user';support=support_details('Which marker did I choose?',candidate);self.assertTrue(support['answer_eligible']);self.assertTrue(support['requires_selection_context'])
    def test_existing_rejection_not_promoted(self):self.assertFalse(support_details('Lumen theorem',item('a','Lumen theorem',answer_eligible=False,vector_score=.90))['answer_eligible'])
    def test_exact_attachment_name_remains_part_of_original_support(self):
        candidate=item('a','# Files mentioned by the user:\n## pump_pressure_log.pdf: C:/files/pump_pressure_log.pdf\n## My request: Add this to the archive.')
        candidate['role']='user'
        support=support_details('Which pump pressure PDF did I ask to archive?',candidate)
        self.assertTrue(support['answer_eligible'])
        self.assertEqual(support['support_kind'],'attachment_match')

    def test_spoken_and_symbolic_math_can_match_original(self):
        candidate=item('a','The field is 7 xy plus x squared minus z squared.')
        candidate['role']='user'
        self.assertEqual(support_details('What did I paste for 7xy+x²−z²?',candidate)['support_kind'],'formula_match')
        self.assertFalse(support_details('What did I paste for 7xy+x²−y²?',candidate)['answer_eligible'])

    def test_hard_scope_and_missing_dates(self):
        rows=[item('a','Marker',created_at='2026-11-01T12:00:00Z'),item('b','Marker',created_at='2026-11-02T00:00:00Z'),item('c','Marker'),item('d','Marker',created_at='2026-11-01T12:00:00Z')];rows[-1]['project_id']='other';before=copy.deepcopy(rows);scoped=scope_candidates(rows,'p','2026-11-01T00:00:00+00:00','2026-11-02T00:00:00+00:00');self.assertEqual([x['passage_id'] for x in scoped],['a']);self.assertEqual(rows,before)
    def test_update_date_not_message_date(self):self.assertEqual(scope_candidates([item('a','Marker',source_updated_at='2026-11-01T12:00:00Z')],'p','2026-11-01T00:00:00Z',None),[])
    def test_different_dates_not_deduped(self):self.assertEqual(len(rank_results('copper',[item('a','Choose copper.',created_at='2026-11-01T12:00:00Z'),item('b','Choose copper.',created_at='2026-11-03T12:00:00Z')])[0]),2)
    def test_different_verification_not_deduped(self):
        a=item('a','Choose copper.',verification='unverified');self.assertEqual(len(rank_results('copper',[a,dict(a,passage_id='b',verification='source_checked')])[0]),2)
    def test_exact_copies_group(self):
        a=item('a','Choose copper.',created_at='2026-11-01T12:00:00Z');rows,stats=rank_results('copper',[a,dict(a,passage_id='b')]);self.assertEqual(len(rows),1);self.assertEqual(stats['duplicates_grouped'],1)
    def test_upstream_wrong_project_defended(self):
        wrong=item('a','Copper marker');wrong['project_id']='other'
        with patch('desktop_search.search_local',return_value={'results':[wrong]}):packet=search_desktop('copper','unused',project_id='p')
        self.assertEqual(packet['results'],[])
