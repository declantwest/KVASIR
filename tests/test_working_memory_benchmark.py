import unittest
from ai_data_memory.working_memory_benchmark import score_packet, evidence_rows, load_cases

class WorkingMemoryBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.case = {'id':'decision','category':'decision','project_id':'p','expected_status':'supported',
            'evidence':[{'passage_id':'gold','role':'user'}], 'required_terms':['automatic']}
    def test_repeated_answer_without_original_source_fails(self):
        result=score_packet(self.case, {'evidence':[{'passage_id':'summary','text':'automatic','role':'assistant'}]})
        self.assertFalse(result['source_hit'])
        self.assertFalse(result['required_content_delivered'])
    def test_original_source_without_required_content_is_not_coverage(self):
        result=score_packet(self.case, {'evidence':[{'passage_id':'gold','text':'unrelated','role':'user'}]})
        self.assertTrue(result['source_hit'])
        self.assertFalse(result['required_content_delivered'])
    def test_wrong_role_is_reported_without_promoting_suggestion(self):
        result=score_packet(self.case, {'evidence':[{'passage_id':'gold','text':'automatic','role':'assistant'}]})
        self.assertTrue(result['required_content_delivered'])
        self.assertFalse(result['source_roles_preserved'])
    def test_cross_project_leak_is_reported(self):
        result=score_packet(self.case, {'context':[{'passage_id':'other','text':'automatic','project_id':'different'}]})
        self.assertEqual(result['wrong_project_passage_ids'], ['other'])
    def test_unknown_related_candidates_are_not_marked_correct_answers(self):
        case=dict(self.case, expected_status='insufficient_evidence', evidence=[])
        result=score_packet(case, {'evidence':[{'passage_id':'nearby','text':'related'}]})
        self.assertIsNone(result['source_hit'])
        self.assertTrue(result['unknown_requires_answerability_review'])
        self.assertEqual(result['generated_answer_accuracy'], 'not_measured')
    def test_nested_task_context_preserves_passage(self):
        self.assertEqual(evidence_rows({'brief':{'decisions':[{'passage_id':'gold','text':'automatic'}]}})[0]['passage_id'], 'gold')
    def test_actual_chat_fixture_covers_required_categories(self):
        fixture=load_cases()
        self.assertTrue({'decision','change','resume','rejection','unknown'}.issubset({c['category'] for c in fixture['cases']}))
        self.assertTrue(all(e.get('source_date') and e.get('source_version_id') for c in fixture['cases'] for e in c.get('evidence',[])))

    def test_equivalent_original_requires_same_chat_role_and_exact_quote(self):
        case=dict(self.case,evidence=[dict(passage_id='gold',role='user',source_uri='codex-thread:original',quote='automatic')])
        row=dict(passage_id='connector-copy',role='user',source_uri='codex-thread:original',text='automatic',project_id='p')
        result=score_packet(case,{'evidence':[row]})
        self.assertFalse(result['source_hit'])
        self.assertTrue(result['source_equivalent_hit'])
        self.assertFalse(score_packet(case,{'evidence':[dict(row,role='assistant')]})['source_equivalent_hit'])
        self.assertFalse(score_packet(case,{'evidence':[dict(row,source_uri='codex-thread:other')]})['source_equivalent_hit'])


if __name__ == '__main__':
    unittest.main()
