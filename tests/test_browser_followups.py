import unittest
from unittest.mock import patch
from ai_data_memory import browser_followups as followups
A='4982ef65-70ec-42ec-8a90-a0dac2b83de2';B='027dc3a2-c51e-4db0-bdc9-32ab5b910a71'
def history(ids=None,project=None):return [dict(role='assistant',content='Display text must not determine ordering',browser_context=dict(version=1,capture_ids=ids or [A,B],project_id=project))]
class BrowserFollowupTests(unittest.TestCase):
 def setUp(self):
  self.p=patch.object(followups,'get_capture',side_effect=lambda ident,path:dict(capture_id=ident,project_id='p',source=dict(source_version_id='immutable')));self.get=self.p.start();self.addCleanup(self.p.stop)
 def resolve(self,text,items=None,**kw):return followups.resolve(text,history=history() if items is None else items,**kw)
 def test_second_actual_order(self):
  done=self.resolve('Show details for the second event.');self.assertEqual(done['question'],'/browser details '+B);self.assertEqual([c.args[0] for c in self.get.call_args_list],[A,B])
 def test_single_asks_exact_capture(self):self.assertEqual(self.resolve('Summarize that',history([B]))['question'],'/browser ask '+B+' Summarize that')
 def test_ambiguous_that_clarifies(self):self.assertIn('Which',self.resolve('Summarize that')['clarification'])
 def test_out_of_bounds(self):self.assertIn('2 saved',self.resolve('Show details for the third page')['clarification'])
 def test_unrelated_assistant_resets(self):
  done=self.resolve('Summarize that',history()+[dict(role='assistant',content='Unrelated answer')]);self.assertIsNone(done['question']);self.get.assert_not_called()
 def test_scope_change(self):
  done=self.resolve('Show details for the first page',history(project='p'),project_id='other');self.assertIn('scope changed',done['clarification']);self.get.assert_not_called()
 def test_missing_capture(self):
  self.get.side_effect=ValueError('missing');self.assertIn('unavailable',self.resolve('Show details for second page')['clarification'])
 def test_invalid_references(self):
  self.assertIn('invalid',self.resolve('Show details for first page',history(['forged']))['clarification']);self.get.assert_not_called()
 def test_temporal_ownership_assignment_clarify(self):
  for text in ['What about tomorrow?','Who owns that task?','Which project should this page use?']:
   with self.subTest(text=text):self.assertTrue(self.resolve(text,history([A]))['clarification'])
 def test_commands_and_unrelated_pass_through(self):
  for text in ['/browser ask '+A+' Summarize','What is gravity?']:self.assertEqual(self.resolve(text),dict(question=None))
  self.get.assert_not_called()
 def test_duplicate_ids_preserve_order(self):
  done=self.resolve('Show details for the second page',history([B,B,A]));self.assertEqual(done['question'],'/browser details '+A);self.assertEqual(done['browser_context']['capture_ids'],[B,A])
 def test_new_chat_no_implicit_page(self):
  self.assertIn('Which saved',self.resolve('Show details for the second page',[])['clarification']);self.get.assert_not_called()
 def test_project_rechecked(self):
  self.get.return_value=dict(capture_id=A,project_id='other');self.get.side_effect=None;self.assertIn('unavailable',self.resolve('Summarize that',history([A],project='p'),project_id='p')['clarification'])
 def test_no_context_does_not_hijack_general_items(self):self.assertEqual(self.resolve('Show details for the second item',[dict(role='assistant',content='Other result')]),dict(question=None))
 def test_numbers_not_arithmetic_or_year_selector(self):
  self.assertEqual(self.resolve('What is 2+2?'),dict(question=None));self.assertEqual(self.resolve('What does that page say about 2026?',history([A]))['question'],'/browser ask '+A+' What does that page say about 2026?')
 def test_labeled_page_number(self):self.assertEqual(self.resolve('Show details for page 2')['question'],'/browser details '+B)

 def test_ordinal_factual_topics_do_not_hijack(self):
  for text in ['Explain the first law of thermodynamics','What caused the Second World War?','What is the 2nd law?']:
   with self.subTest(text=text):self.assertEqual(self.resolve(text),dict(question=None))
 def test_ordinal_topic_with_page_reference_is_not_result_index(self):
  text='What does that page say about the first law?'
  self.assertEqual(self.resolve(text,history([B]))['question'],'/browser ask '+B+' '+text)
 def test_elliptical_ordinal_details(self):
  self.assertEqual(self.resolve('Show details for the second')['question'],'/browser details '+B)

if __name__=='__main__':unittest.main()
