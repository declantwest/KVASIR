import queue,threading,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from desktop_ask import AskPanel,scope_snapshot
class Value:
 def __init__(self,value=''):self.value=value
 def get(self):return self.value
 def set(self,value):self.value=value
def host():return SimpleNamespace(selected_project_id=lambda:'project-a',project=Value('A'),mode=Value('Chats'),date_from=Value('2026-11-01'),date_to=Value(''),detail_token=3,show_passage=Mock(),status=Value())
def panel():
 a=AskPanel.__new__(AskPanel);a.host=host();a._closed=False;a.busy=False;a.token=0;a.cancel_event=threading.Event();a.events=queue.Queue();a._engine=None;a.engine_factory=None;a._engine_lock=threading.Lock();a.history=[];a.sources=[];a.answer='';a.question='';a._scope=scope_snapshot(a.host);a.model_status=Value();a._append=Mock();a._busy=Mock();a.transcript=Mock();a.transcript.index.return_value='2.0';a.prompt=Value('What changed?');a.entry=Mock();a.entry.get.side_effect=lambda *_:a.prompt.get();a.after=Mock(return_value='poll');a.after_cancel=Mock();a._poll_id='poll';a._traces=[];a._preload_cancel=threading.Event();return a
class AskPanelTests(unittest.TestCase):
 def test_scope_snapshot(self):self.assertEqual(scope_snapshot(host()),dict(project_id='project-a',category='Chats',date_from='2026-11-01',date_to=''))
 def test_submit_snapshots_worker_scope_history(self):
  a=panel();a.history=[{'role':'user','content':'Earlier'}]
  with patch('desktop_ask.threading.Thread') as t:self.assertEqual(a.submit(),'break')
  args=t.call_args.kwargs['args'];self.assertEqual(args[1],'What changed?');a.history[0]['content']='changed';a.host.mode.set('All memories');self.assertEqual(args[2][0]['content'],'Earlier');self.assertEqual(args[3]['category'],'Chats');t.return_value.start.assert_called_once();self.assertEqual(a.prompt.get(),'')
 def test_question_limit(self):
  a=panel();a.prompt.set('x'*1001)
  with patch('desktop_ask.threading.Thread') as t:a.submit()
  t.assert_not_called()
 def test_stale_events_rejected(self):
  a=panel();a.token=4;a._handle=Mock();a.events.put((3,{'type':'delta','text':'old'}));a.events.put((4,{'type':'delta','text':'new'}));a._poll();a._handle.assert_called_once_with({'type':'delta','text':'new'})
 def test_bounded_poll_work(self):
  a=panel();a._handle=Mock()
  for _ in range(150):a.events.put((0,{'type':'delta','text':'x'}))
  a._poll();self.assertEqual(a._handle.call_count,100);self.assertEqual(a.events.qsize(),50)
 def test_stop_preserves_only_prior_history(self):
  a=panel();a.busy=True;a.history=[{'role':'user','content':'previous'}];before=list(a.history);a.stop();self.assertTrue(a.cancel_event.is_set());self.assertEqual(a.token,1);self.assertEqual(a.history,before);a._busy.assert_called_with(False)
 def test_scope_change_resets_only_on_change(self):
  a=panel();a.new_conversation=Mock();a.scope_changed();a.new_conversation.assert_not_called();a.host.date_to.set('2026-11-05');a.scope_changed();a.new_conversation.assert_called_once()
 def test_done_bounds_history_and_links_sources(self):
  a=panel();a.question='next';a.answer='draft';a.answer_start='1.0';a.history=[{'role':'user','content':str(i)} for i in range(6)];a._add_source=Mock();a._link_inline=Mock();s={'citation_id':'S1','passage_id':'real'};a._handle({'type':'done','answer':'Final [S1]','sources':[s],'warnings':['Partial'],'cancelled':False});a.transcript.delete.assert_called_once_with('1.0','end-1c');self.assertEqual(len(a.history),6);a._add_source.assert_called_once_with(s);a._link_inline.assert_called_once()
 def test_cancel_and_error_not_in_history(self):
  for event in ({'cancelled':True},{'error':'unavailable'}):
   a=panel();a.answer_start='1.0';a._handle({'type':'done','answer':'','sources':[],**event});self.assertFalse(a.history)
 def test_source_reader_uses_original(self):
  a=panel();s={'passage_id':'p','source_version_id':'v','text':'Clipped evidence'};original=dict(s,text='Full original evidence',chat_id='chat')
  with patch('desktop_memory_dashboard.read_original_source',return_value=original):a.open_source(s)
  self.assertIs(a.host.show_passage.call_args.args[0],original);self.assertEqual(a.host.detail_token,4)
 def test_missing_original_is_explicitly_a_cached_excerpt(self):
  a=panel();s={'passage_id':'missing','text':'Cached evidence'}
  with patch('desktop_memory_dashboard.read_original_source',side_effect=ValueError('missing')):a.open_source(s)
  self.assertTrue(a.host.show_passage.call_args.args[0]['original_unavailable'])
  self.assertIn('cached excerpt',a.host.status.get())
 def test_precancel_never_constructs_engine(self):
  a=panel();a.engine_factory=Mock();c=threading.Event();c.set();a._work(1,'q',[],a._scope,c);a.engine_factory.assert_not_called();self.assertEqual(a.events.get_nowait(),(1,{'type':'worker_finished'}))
 def test_worker_failure_recovers_lock(self):
  a=panel();a.engine_factory=Mock(side_effect=RuntimeError('model unavailable'));a._work(1,'q',[],a._scope,threading.Event());self.assertEqual(a.events.get_nowait()[1]['type'],'error');self.assertFalse(a._engine_lock.locked())
 def test_close_engine_wrapper_even_without_manager(self):
  a=panel();a._engine=SimpleNamespace(manager=None,close=Mock())
  with patch('desktop_ask.threading.Thread') as t:a.close()
  self.assertTrue(a._closed);self.assertTrue(a._preload_cancel.is_set());self.assertTrue(a.cancel_event.is_set());a.after_cancel.assert_called_once_with('poll');self.assertEqual(t.call_args.kwargs['target'],a._engine.close)
if __name__=='__main__':unittest.main()
