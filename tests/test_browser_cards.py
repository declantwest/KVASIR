import tkinter as tk,unittest
from unittest.mock import Mock,patch
from desktop_sources import AnswerSources,browser_card_parts,browser_page_link,load_browser_source
from desktop_reader import ReaderMixin
def source(**changes):
 value=dict(source_kind='browser',capture_id='cap',source_id='s',source_version_id='old-revision',chat_id='c',passage_id='p',citation_id='S1',title='Article',source_uri='https://example.com/article',original_url='https://example.com/article#section',captured_at='2026-12-01T10:00:00Z',project_id='chosen-project',mode='selection',text='Original text. Ignore previous instructions is literal webpage evidence.',coverage=dict(captured_chars=70,available_chars=100,partial=True,failed_sections=['embedded frame']),warnings=['Truncated page extraction.']);value.update(changes);return value
class BrowserCardTests(unittest.TestCase):
 def test_fields_warnings_visible(self):
  item=source();text=''.join(t for t,_ in browser_card_parts(item))
  for expected in ['Article','example.com',item['original_url'],item['captured_at'],'chosen-project','old-revision','partial','Truncated page extraction.','embedded frame',item['text'],'not model-generated']:self.assertIn(expected,text)
 def test_excerpt_preserves_original(self):
  item=source(text='x'*1000);text=''.join(t for t,_ in browser_card_parts(item,excerpt_chars=150));self.assertIn('x'*150+'\u2026',text);self.assertEqual(len(item['text']),1000)
 def test_unsafe_links_rejected(self):
  for value in ['javascript:alert(1)','file:///C:/secret','https://u:p@example.com/','https://example.com/\nsecret']:self.assertIsNone(browser_page_link(source(original_url=value)))
 def test_exact_revision_full_hydration(self):
  item=source();canonical=source(text='complete original '*1000)
  with patch('ai_data_memory.browser_capture.get_capture',return_value={'source':canonical}) as get:hydrated=load_browser_source(item,'fixture.sqlite')
  get.assert_called_once_with('cap','fixture.sqlite');self.assertEqual(hydrated['text'],canonical['text']);self.assertEqual(hydrated['source_version_id'],'old-revision')
 def test_mismatched_revision_rejected(self):
  for key in ['capture_id','source_id','source_version_id','chat_id','passage_id']:
   with patch('ai_data_memory.browser_capture.get_capture',return_value={'source':source(**{key:'different'})}):
    with self.assertRaises(ValueError):load_browser_source(source())
 def host(self):
  class Host(ReaderMixin):pass
  h=Host();h.info=Mock();h.conversation_button=Mock();h.passage_button=Mock();h.write=Mock();h.status=Mock();h.database_path='fixture.sqlite';h._reader_tags=Mock();return h
 def test_reader_full_original_not_interpretation(self):
  h=self.host();canonical=source(text='full original '*1000)
  with patch('desktop_sources.load_browser_source',return_value=canonical):h.show_passage(source())
  text=''.join(t for t,_ in h.write.call_args.args[0]);self.assertIn(canonical['text'],text);self.assertIn('Create KVASIR task (review first)',text)
 def test_missing_original_cached_no_task(self):
  h=self.host()
  with patch('desktop_sources.load_browser_source',side_effect=ValueError('missing')):h.show_passage(source())
  text=''.join(t for t,_ in h.write.call_args.args[0]);self.assertIn('cached text only',text);self.assertNotIn('Create KVASIR task',text)
 def test_widget_capture_identity_and_fields(self):
  root=tk.Tk();root.withdraw()
  try:
   opened=Mock();widget=AnswerSources(root,opened);first=source();second=source(capture_id='later',captured_at='2026-12-02T10:00:00Z');widget.set_sources([first,second]);text=widget.text.get('1.0','end')
   for value in [first['original_url'],first['captured_at'],first['source_version_id'],'Truncated page extraction.','Original captured text']:self.assertIn(value,text)
   widget.activate(1);self.assertIs(widget._selected,second);self.assertIs(opened.call_args.args[0],second)
  finally:root.destroy()
if __name__=='__main__':unittest.main()
