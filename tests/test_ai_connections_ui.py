import unittest
import tkinter as tk
from unittest.mock import Mock,patch
from desktop_ai_connections import ConnectionsWindow,workflow_rows,handoff_text
class ConnectionsUITests(unittest.TestCase):
 def setUp(self):
  self.root=tk.Tk();self.root.withdraw()
  with patch.object(ConnectionsWindow,'refresh'):
   self.ui=ConnectionsWindow(self.root,'p','Project')
 def tearDown(self):
  if not self.ui.closed:self.ui.close()
  self.root.destroy()
 def test_parent_first_and_orphans_visible(self):
  rows=workflow_rows([{'id':'c','parent_run_id':'a'},{'id':'a'},{'id':'o','parent_run_id':'missing'}])
  self.assertEqual([r[1]['id'] for r in rows],['a','o','c']);self.assertEqual(rows[-1][0],'a')
 def test_handoff_retains_source_authority(self):
  text=handoff_text({'memory':{'evidence':[{'passage_id':'original','role':'assistant','verification':'unverified'}]}})
  self.assertIn('original',text);self.assertIn('assistant',text);self.assertIn('unverified',text)
 def test_delegation_captures_tk_values_before_worker(self):
  self.ui.connection_ids={'Model':'conn'};self.ui.connection.set('Model');self.ui.goal.set('Review plan');self.ui.agent.set('reviewer')
  self.ui.tree.insert('','end',iid='parent');self.ui.tree.selection_set('parent');self.ui.call=Mock()
  self.ui.create(True);fn=self.ui.call.call_args.args[0];api=Mock()
  self.ui.agent.get=Mock(side_effect=AssertionError('Tk read from worker'))
  fn(api,'db');api.create_workflow.assert_called_once_with('db','p','Review plan','conn',agent_name='reviewer',parent_run_id='parent')
 def test_remote_preview_requires_consent_and_uses_stored_ticket(self):
  packet={'run_id':'r','project_id':'p','query':'Resume','handoff_id':'ticket','resume':{'revision':3},'target_connection':{'provider':'openai','model_id':'chosen','transport':'api','capabilities':{'model_execution':True}}}
  self.ui.call=Mock();self.ui.execution_preview((packet,'Exact preview'))
  windows=[w for w in self.ui.win.winfo_children() if isinstance(w,tk.Toplevel)];self.assertEqual(len(windows),1)
  def widgets(w):
   result=[]
   for child in w.winfo_children():result.append(child);result.extend(widgets(child))
   return result
  allwidgets=widgets(windows[0]);send=next(w for w in allwidgets if w.winfo_class()=='TButton' and w.cget('text')=='Send once')
  check=next(w for w in allwidgets if w.winfo_class()=='TCheckbutton')
  send.invoke();self.ui.call.assert_not_called();check.invoke();send.invoke()
  fn=self.ui.call.call_args.args[0];api=Mock();fn(api,'db')
  self.assertTrue(api.execute_workflow.call_args.kwargs['allow_remote']);self.assertEqual(api.execute_workflow.call_args.kwargs['prepared_handoff_id'],'ticket')
 def test_client_preview_only_prepares_copy(self):
  packet={'target_connection':{'provider':'openai','model_id':'Codex','transport':'mcp','capabilities':{'model_execution':False}}}
  self.ui.call=Mock();self.ui.execution_preview((packet,'preview'));self.ui.call.assert_not_called();self.assertEqual(self.ui.packet,packet)
if __name__=='__main__':unittest.main()
