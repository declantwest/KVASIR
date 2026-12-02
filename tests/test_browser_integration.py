"""General browser integration tests; no live Chrome claims."""
import threading,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from ai_data_memory.answering import AnswerEngine
from ai_data_memory.models import ROOT
from desktop_ask import AskPanel,browser_turn_metadata
CID='11111111-1111-4111-8111-111111111111';STATE=dict(version=1,capture_ids=[CID],project_id=None)
class BrowserDispatchTests(unittest.TestCase):
 def setUp(self):self.engine=AnswerEngine(manager=Mock(),web_enabled=False)
 def run_browser(self,question,history=None,**options):
  result=dict(type='done',answer='Captured [S1]',sources=[],warnings=['Partial capture'],cancelled=False,route='browser_capture',browser_context=STATE)
  with patch('ai_data_memory.browser_page_reports.stream',return_value=iter([result])) as general,patch('ai_data_memory.browser_reports.stream') as legacy:
   events=list(self.engine.stream(question,history=history,**options));return events,general.call_args,legacy.called
 def test_general_before_timetree(self):
  for text in ['/browser status','/browser list','Read this page']:
   events,call,legacy=self.run_browser(text);self.assertFalse(legacy);self.assertEqual(events[-1]['route'],'browser_capture');self.assertEqual(events[-1]['warnings'],['Partial capture'])
 def test_raw_context_reaches_resolver(self):
  history=[dict(role='assistant',content='Saved pages',browser_context=STATE)]
  with patch('ai_data_memory.browser_followups.resolve',return_value=dict(question='/browser details '+CID)) as resolver:events,call,legacy=self.run_browser('Show details for the first page',history)
  self.assertIs(resolver.call_args.kwargs['history'],history);self.assertEqual(call.args[1],'/browser details '+CID);self.assertFalse(legacy)
 def test_missing_reference_no_generation(self):
  with patch('ai_data_memory.browser_followups.resolve',return_value=dict(question=None,clarification='Which saved page?')),patch('ai_data_memory.browser_page_reports.stream') as stream:events=list(self.engine.stream('Show details for the second page'))
  self.assertTrue(events[-1]['clarification']);stream.assert_not_called()
 def test_cancelled_no_read(self):
  cancel=threading.Event();cancel.set()
  with patch('ai_data_memory.browser_page_reports.stream') as stream:events=list(self.engine.stream('/browser list',cancel_event=cancel))
  self.assertTrue(events[-1]['cancelled']);stream.assert_not_called()
 def test_explicit_legacy_preserved(self):
  result=dict(type='done',answer='Legacy',sources=[],warnings=[],cancelled=False)
  with patch('ai_data_memory.browser_reports.stream',return_value=iter([result])) as legacy,patch('ai_data_memory.browser_page_reports.stream') as general:events=list(self.engine.stream('/timetree status'))
  legacy.assert_called_once();general.assert_not_called();self.assertEqual(events[-1]['route'],'timetree_report')
class BrowserMetadataTests(unittest.TestCase):
 def test_scope_validation(self):
  self.assertEqual(browser_turn_metadata(dict(browser_context=STATE),dict(project_id=None))['browser_context'],STATE);self.assertNotIn('browser_context',browser_turn_metadata(dict(browser_context=STATE),dict(project_id='other')))
 def test_invalid_ids_discarded(self):self.assertNotIn('browser_context',browser_turn_metadata(dict(browser_context=dict(STATE,capture_ids=['not-an-id'])),dict(project_id=None)))
 def test_copy_and_warning_retention(self):
  result=browser_turn_metadata(dict(browser_context=STATE,warnings=['Extraction failed']),dict(project_id=None));result['browser_context']['capture_ids'].append(CID);self.assertEqual(STATE['capture_ids'],[CID]);self.assertEqual(result['warnings'],['Extraction failed'])
class BrowserPanelTests(unittest.TestCase):
 def panel(self):
  a=AskPanel.__new__(AskPanel);a._closed=False;a.busy=False;a._engine=None;a._scope=dict(project_id=None);a.model_status=Mock();a.prompt=Mock();a.submit=Mock();a.host=SimpleNamespace(detail_token=0,show_passage=Mock(),status=Mock());return a
 def test_connection_callback_database(self):
  a=self.panel()
  with patch('desktop_browser.open_browser') as open_browser:a._open_browser_connection()
  self.assertEqual(open_browser.call_args.kwargs['database_path'],ROOT/'data/memory.sqlite');self.assertEqual(open_browser.call_args.kwargs['on_capture'],a._use_browser_capture)
 def test_capture_details_explicit(self):
  a=self.panel();record=dict(capture_id=CID,project_id=None)
  with patch('ai_data_memory.browser_capture.get_capture',return_value=record):a._use_browser_capture(record)
  a.prompt.set.assert_called_once_with('/browser details '+CID);a.submit.assert_called_once()
 def test_cross_project_requires_selection(self):
  a=self.panel();a._scope=dict(project_id='A');record=dict(capture_id=CID,project_id='B')
  with patch('ai_data_memory.browser_capture.get_capture',return_value=record):a._use_browser_capture(record)
  a.submit.assert_not_called();self.assertIn('All projects',a.model_status.set.call_args.args[0])
 def test_source_full_canonical(self):
  a=self.panel();source=dict(source_kind='browser',capture_id=CID,passage_id='p',source_version_id='v');original=dict(source,text='Full original capture',coverage=dict(partial=True),citation_id='S1')
  with patch('desktop_sources.load_browser_source',return_value=original) as load,patch('desktop_memory_dashboard.read_original_source') as legacy:a.open_source(source)
  load.assert_called_once_with(source,ROOT/'data/memory.sqlite');legacy.assert_not_called();a.host.show_passage.assert_called_once_with(original)
 def test_new_chat_resets(self):
  a=self.panel();a.history=[dict(role='assistant',content='Saved page',browser_context=STATE)];a._saved_turns=[dict(browser_context=STATE)];a._stop_audio=Mock();a._invalidate=Mock();a._publish_sources=Mock();a._transcript_changed=Mock();a.transcript=Mock();a.transcript.tag_names.return_value=[];a.new_conversation();self.assertEqual(a.history,[]);self.assertEqual(a._saved_turns,[]);self.assertIsNone(a._conversation_id)
if __name__=='__main__':unittest.main()
