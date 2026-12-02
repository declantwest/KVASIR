"""Offline coverage checks, not live Chrome acceptance."""
import copy,threading,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from ai_data_memory import browser_page_reports as reports
ID='4982ef65-70ec-42ec-8a90-a0dac2b83de2'
def record(text='Original evidence',project='p'):
 return dict(capture_id=ID,title='Example',project_id=project,captured_at='2026-12-01T10:00:00Z',original_url='https://example.com/#part',warnings=['Extraction failed for one section.'],coverage=dict(captured_characters=len(text),available_characters=len(text)+10,partial=True,failed_sections=['frame']),source=dict(passage_id='p1',source_version_id='v1',source_id='s1',chat_id='c1',source_kind='browser',source_uri='https://example.com/',title='Example',text=text,project_id=project,captured_at='2026-12-01T10:00:00Z',citation_id='S1',role='unknown'))
class BrowserPageReportTests(unittest.TestCase):
 def setUp(self):
  self.engine=SimpleNamespace(database_path='unused',_manager=Mock());self.manager=self.engine._manager.return_value;self.manager.stream.return_value=iter(['Supported answer [S1]']);self.capture=record()
  self.get=patch.object(reports,'get_capture',side_effect=lambda *args:copy.deepcopy(self.capture));self.get.start();self.save=patch.object(reports,'write_json');self.write=self.save.start();self.addCleanup(self.get.stop);self.addCleanup(self.save.stop)
 def run_report(self,action='ask',**kw):return list(reports.stream(self.engine,'/browser '+action+' '+ID+' Explain this',**kw))[-1]
 def test_completed_retains_warnings(self):
  done=self.run_report(project_id='p');self.assertTrue(done['generated_summary']);self.assertIn('Extraction failed for one section.',done['warnings']);self.assertTrue(any('Partial' in w for w in done['warnings']));self.assertIn('2026-12-01T10:00:00Z',done['answer']);self.assertIn('supplied to summary model: 17 characters',done['answer']);self.assertEqual(done['sources'][0]['source_version_id'],'v1');self.assertEqual(done['browser_context']['capture_ids'],[ID]);self.assertEqual(self.write.call_args.args[1]['warnings'],done['warnings'])
 def test_truncated_summary_full_original_retained(self):
  self.capture=record('x'*(reports.LIMIT+10));done=self.run_report();self.assertTrue(any('truncated' in w for w in done['warnings']));self.assertEqual(len(done['sources'][0]['text']),reports.LIMIT+10);self.assertIn('untrusted evidence',self.manager.stream.call_args.args[0][0]['content']);self.assertIn('16000 characters',done['answer'])
 def test_model_failure_original_fallback(self):
  self.manager.stream.side_effect=RuntimeError('model unavailable');done=self.run_report();self.assertFalse(done['generated_summary']);self.assertIn('Original captured text excerpt',done['answer']);self.assertTrue(any('Summary unavailable' in w for w in done['warnings']));self.assertIn('Extraction failed for one section.',done['warnings'])
 def test_cancel_no_false_summary(self):
  cancel=threading.Event()
  def parts(*args,**kw):cancel.set();yield 'unfinished'
  self.manager.stream.side_effect=parts;done=self.run_report(cancel_event=cancel);self.assertTrue(done['cancelled']);self.assertFalse(done['generated_summary']);self.assertNotIn('unfinished',done['answer']);self.assertIn('Extraction failed for one section.',done['warnings']);self.write.assert_not_called()
 def test_project_mismatch_no_model(self):
  done=self.run_report(project_id='other');self.assertTrue(done['clarification']);self.assertEqual(done['error'],'project_scope');self.engine._manager.assert_not_called();self.assertEqual(done['sources'],[])
 def test_details_no_model(self):
  done=self.run_report('details');self.assertIn('Original captured text',done['answer']);self.assertIn('Original evidence',done['answer']);self.engine._manager.assert_not_called()
 def test_list_order_and_capture_ids(self):
  with patch.object(reports,'list_captures',return_value=[self.capture]):done=list(reports.stream(self.engine,'/browser list',project_id='p'))[-1]
  self.assertEqual(done['capture_ids'],[ID]);self.assertEqual(done['sources'][0]['citation_id'],'S1');self.assertIn(ID,done['answer'])
 def test_unreadable_not_empty(self):
  self.capture['coverage']['unreadable']=True;done=self.run_report();self.engine._manager.assert_not_called();self.assertIn('does not establish that the page is empty',done['answer']);self.assertTrue(any('not fully readable' in w for w in done['warnings']))
 def test_report_save_failure_keeps_warnings(self):
  self.write.side_effect=OSError('disk');done=self.run_report('details');self.assertEqual(done['error'],'report_save_failed');self.assertIn('Extraction failed for one section.',done['warnings'])
 def test_missing_capture_clarifies(self):
  done=list(reports.stream(self.engine,'/browser ask'))[-1];self.assertTrue(done['clarification']);self.engine._manager.assert_not_called()
 def test_general_routes_only(self):
  self.assertEqual(reports.request_question('/browser status'),'/browser status');self.assertEqual(reports.request_question('Read this page'),'/browser read');self.assertIsNone(reports.request_question('/timetree report today'));self.assertIsNone(reports.request_question('What is my schedule tomorrow?'))
if __name__=='__main__':unittest.main()
