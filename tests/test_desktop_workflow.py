"""Integration contracts for desktop search scheduling and reader state."""
import queue
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import kvasir_desktop as desktop

class Value:
    def __init__(self,value=''):self.value=value
    def get(self):return self.value
    def set(self,value):self.value=value

class Window:
    def __init__(self):self.jobs={};self.number=0
    def after(self,delay,callback):
        self.number+=1;self.jobs[self.number]=(delay,callback);return self.number
    def after_cancel(self,identity):self.jobs.pop(identity,None)

def app():
    a=desktop.App.__new__(desktop.App)
    a.window=Window();a.messages=queue.Queue();a.closed=threading.Event()
    a.search_token=4;a.detail_token=7;a.search_after=None
    a.query=Value('price formula');a.project=Value('All projects')
    a.mode=Value('Chats');a.retrieval=Value('Combined')
    a.date_from=Value('2026-11-01');a.date_to=Value('2026-11-05')
    a.search_worker_running=False;a.pending_search=None
    a.results=Mock();a.search_results=Mock();a.search_entry=Mock()
    a.results_heading=Value();a.result_feedback=Value();a.status=Value()
    a.data={'nodes':[{'id':'project:p','type':'project','project':'p','title':'Example','text':''},
                     {'id':'chat:c','type':'chat','project':'p','title':'Price formula','text':'Formula notes'}], 'edges':[]}
    a.group_path=[];a.positions={};a.breadcrumb=Value();a.selected=None
    a.search_tabs=Mock();a.search_tab=object()
    a.draw=Mock();a.fit=Mock();a.write=Mock();a.clear_reader_selection=Mock()
    return a

class DesktopWorkflowTests(unittest.TestCase):
    def test_search_uses_filter_snapshot_and_only_latest_pending_query(self):
        a=app();a.launch_search=Mock()
        a.start_search(4,'p')
        token,query,args=a.launch_search.call_args.args
        self.assertEqual((token,query,args['project_id'],args['category'],args['mode']),
                         (4,'price formula','p','Chats','hybrid'))
        self.assertEqual(args['date_to'],'2026-11-05')
        a.search_worker_running=True
        a.query.set('second');a.search_token=5;a.start_search(5,None)
        a.query.set('third');a.search_token=6;a.start_search(6,None)
        self.assertEqual(a.pending_search[1],'third')
        a.show_search=Mock()
        a.messages.put(('search',(4,{'results':[]})))
        a.process()
        a.show_search.assert_not_called()
        self.assertEqual(a.launch_search.call_count,2)
        self.assertEqual(a.launch_search.call_args.args[1],'third')

    def test_stale_reader_and_search_errors_cannot_replace_current_content(self):
        a=app();a.show_conversation=Mock();a.show_search=Mock()
        a.messages.put(('conversation',(6,{},[])))
        a.messages.put(('reader_error',(6,'old error')))
        a.messages.put(('search_error',(3,'old search error')))
        a.process()
        a.show_conversation.assert_not_called()
        self.assertEqual(a.status.get(),'')

    def test_current_search_error_has_feedback_and_recovers(self):
        a=app();a.show_search=Mock()
        a.messages.put(('search_error',(4,'Invalid date range')))
        a.process()
        self.assertEqual(a.results_heading.get(),'Search unavailable')
        self.assertIn('Invalid date range',a.result_feedback.get())
        self.assertFalse(a.search_worker_running)
        a.messages.put(('search',(4,{'results':[]})))
        a.process();a.show_search.assert_called_once()

    def test_new_query_clears_reader_and_invalidates_old_work(self):
        a=app();a.pending_search=(3,'obsolete',{})
        a.filter(reset=False)
        self.assertEqual(a.search_token,5)
        self.assertGreater(a.detail_token,7)
        self.assertIsNone(a.pending_search)
        a.clear_reader_selection.assert_called_once()
        self.assertEqual(a.results_heading.get(),'Searching…')
        self.assertIn(300,[delay for delay,callback in a.window.jobs.values()])

    def test_empty_query_browses_and_does_not_schedule_search(self):
        a=app();a.query.set('')
        a.filter(reset=False)
        self.assertEqual(a.results_heading.get(),'Browse memories')
        nodes,query=a.search_results.set_results.call_args.args
        self.assertEqual(len(nodes),1);self.assertEqual(query,'')
        self.assertEqual(nodes[0]['project_name'],'Example')
        self.assertFalse(a.window.jobs)

    def test_passive_refresh_preserves_reader_and_pending_context_token(self):
        a=app();previous={'id':'passage:old','title':'Reading'};a.selected=previous
        a.filter(reset=False,preserve_reader=True)
        self.assertEqual(a.detail_token,7)
        self.assertIs(a.selected,previous)
        a.clear_reader_selection.assert_not_called()
        a.write.assert_not_called()

    def test_no_matches_shows_broaden_scope_guidance(self):
        a=app();a.show_search({'results':[]})
        self.assertEqual(a.results_heading.get(),'0 matching passages')
        self.assertIn('All projects',a.result_feedback.get())
        self.assertIn('No matching passages',a.search_results.set_message.call_args.args[0])

    def test_result_payload_reaches_cards_without_losing_source(self):
        a=app()
        source={'passage_id':'x','chat_id':'c','text':'formula text','title':'A chat','project_id':'p'}
        a.show_search({'results':[source]})
        nodes,query=a.search_results.set_results.call_args.args
        self.assertIs(nodes[0]['search_result'],source)
        self.assertIn('chat:c',a.match_node_ids)
        self.assertEqual(query,'price formula')

    def test_enter_cancels_debounce_and_runs_immediately(self):
        a=app();a.start_search=Mock()
        self.assertEqual(a.submit_search(),'break')
        a.start_search.assert_called_once_with(5,None)
        self.assertIsNone(a.search_after)
        self.assertNotIn(300,[delay for delay,callback in a.window.jobs.values()])

if __name__=='__main__':unittest.main()
