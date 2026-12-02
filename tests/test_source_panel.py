import tkinter as tk,unittest
from unittest.mock import Mock,patch
from desktop_sources import AnswerSources
from desktop_reader import ReaderMixin
from tests.test_desktop_ask import panel
def source(label='S1',revision='v1'):
    return dict(citation_id=label,passage_id='p'+label,source_version_id=revision,title='Unique source '+label,project_name='Unit project',role='user',created_at='2026-11-08',text='Unique excerpt for '+label)
class TranscriptSourceTests(unittest.TestCase):
    def build(self):
        a=panel();a.host.set_answer_sources=Mock();a._link_inline=Mock();a.transcript.tag_names.return_value=[];return a
    def test_done_only_source_panel(self):
        a=self.build();s=source();a.question='question';a.answer_start='1.0';a._handle(dict(type='done',answer='The answer [S1]',sources=[s],warnings=[]))
        a.host.set_answer_sources.assert_called_once_with([s],question='question')
        written=''.join(call.args[0] for call in a._append.call_args_list)
        self.assertNotIn(s['title'],written);self.assertNotIn(s['text'],written);self.assertNotIn('source memories',written);a._link_inline.assert_called_once_with(s,'1.0','2.0')
    def test_streaming_keeps_original(self):
        a=self.build();a._handle(dict(type='sources',sources=[source()]));a._handle(dict(type='delta',text='A partial answer'));a.host.set_answer_sources.assert_not_called()
    def test_new_chat_clears(self):
        a=self.build();a.new_conversation();a.host.set_answer_sources.assert_called_once_with([],question='')
    def test_resume_latest_sources_only(self):
        a=self.build();one=source();two=source('S2');saved=dict(id='saved',turns=[dict(question='one',answer='First [S1]',sources=[one]),dict(question='two',answer='Second [S2]',sources=[two])])
        with patch('ai_data_memory.conversations.latest',return_value=saved):a.resume_saved()
        a.host.set_answer_sources.assert_called_with([two],question='two')
        written=''.join(call.args[0] for call in a._append.call_args_list)
        self.assertNotIn(one['title'],written);self.assertNotIn(two['text'],written);self.assertIn('First [S1]',written);self.assertIn('Second [S2]',written)
class SourceWidgetTests(unittest.TestCase):
    def setUp(self):self.root=tk.Tk();self.root.withdraw();self.open=Mock();self.widget=AnswerSources(self.root,self.open)
    def tearDown(self):self.root.destroy()
    def test_metadata_without_auto_open(self):
        s=source();self.widget.set_sources([s],question='excerpt');text=self.widget.text.get('1.0','end')
        for part in ('[S1]',s['title'],'Unit project','You','Unique excerpt'):self.assertIn(part,text)
        self.open.assert_not_called();self.assertEqual(int(self.widget.text.cget('height')),5)
    def test_exact_revision(self):
        one=source();two=source(revision='v2');self.widget.set_sources([one,two]);self.widget.activate(1)
        self.assertIs(self.open.call_args.args[0],two);self.assertEqual(self.widget._selected['source_version_id'],'v2')
    def test_selection_refresh(self):
        old=source();self.widget.set_sources([old]);self.widget.select_source(old)
        refreshed=dict(old,title='Updated display only');self.widget.set_sources([refreshed]);self.assertIs(self.widget._selected,refreshed)
    def test_clear(self):
        self.widget.set_sources([source()]);self.widget.activate(0);self.widget.set_sources([])
        self.assertEqual(self.widget.text.get('1.0','end').strip(),'');self.assertIsNone(self.widget._selected)
class ReaderHost(ReaderMixin):pass
class ReaderSourceTests(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk();self.root.withdraw();self.h=ReaderHost();self.h.ask_panel='ask';self.h.search_tabs=Mock();self.h.search_tabs.select.return_value='ask'
        self.h.reader_tools=tk.Frame(self.root);self.h.reader_tools.pack();self.h.answer_sources=AnswerSources(self.root,Mock());self.h.active_passage=None;self.h.clear_reader_selection=Mock();self.h.write=Mock()
    def tearDown(self):self.root.destroy()
    def test_list_reader(self):
        self.h.set_answer_sources([source()]);self.assertEqual(self.h.answer_sources.winfo_manager(),'pack');self.h.clear_reader_selection.assert_called_once();self.h.write.assert_called_once()
    def test_preserve_matching_original(self):
        item=source();self.h.active_passage=item;self.h.set_answer_sources([dict(item)]);self.h.write.assert_not_called();self.h.clear_reader_selection.assert_not_called()
    def test_preserve_archive(self):
        self.h.search_tabs.select.return_value='archive';self.h.set_answer_sources([source()]);self.h.write.assert_not_called();self.h.clear_reader_selection.assert_not_called();self.assertEqual(self.h.answer_sources.winfo_manager(),'')
if __name__=='__main__':unittest.main()
