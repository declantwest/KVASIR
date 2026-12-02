import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from desktop_agent_registry import AgentLibraryWindow, checkpoint_arguments, resume_text

class AgentLibraryTests(unittest.TestCase):
    def test_checkpoint_references_are_structured(self):
        result=checkpoint_arguments({'objective':' Continue ','artifacts':'["docs/shared-ai-memory.md"]','source_refs':'[{"passage_id":"p","source_version_id":"v"}]'})
        self.assertEqual(result['objective'],'Continue');self.assertEqual(result['artifacts'],['docs/shared-ai-memory.md']);self.assertEqual(result['source_refs'][0]['source_version_id'],'v')
    def test_invalid_checkpoint_never_reaches_storage(self):
        for values in ({'objective':''},{'objective':'x','artifacts':'{}'},{'objective':'x','source_refs':'[{"passage_id":"p"}]'}):
            with self.assertRaises(ValueError):checkpoint_arguments(values)
    def test_resume_is_explicitly_reconstructed(self):
        text=resume_text({'continuation_mode':'reconstructed','profile':{'instructions':'keep citations'}})
        self.assertIn('does not restore a live host process',text);self.assertIn('keep citations',text)
    def test_review_uses_existing_persisted_preview(self):
        api=SimpleNamespace(prepare_handoff=Mock(return_value={'handoff_id':'ticket'}),execution_prompt=Mock(return_value='exact prompt'))
        callback=Mock();owner=SimpleNamespace(busy=False,execution_preview=callback)
        def call(fn,done):done(fn(api,'db'))
        owner.call=call
        view=SimpleNamespace(owner=owner,project_id='project',selected_run=lambda:{'id':'run','goal':'continue','connection_id':'connection'},status=Mock())
        AgentLibraryWindow.review_run(view)
        api.prepare_handoff.assert_called_once_with('db','run','project','continue',target_connection_id='connection',max_context_chars=6000)
        callback.assert_called_once_with(({'handoff_id':'ticket'},'exact prompt'))
    def test_review_does_not_bypass_busy_owner(self):
        owner=SimpleNamespace(busy=True,call=Mock());view=SimpleNamespace(owner=owner,selected_run=lambda:{'id':'run'},status=Mock())
        AgentLibraryWindow.review_run(view);owner.call.assert_not_called()
    def test_window_contains_history_and_checkpoint_controls(self):
        import tkinter as tk
        root=tk.Tk();root.withdraw()
        try:
            owner=SimpleNamespace(win=root,project_id='project')
            with patch.object(AgentLibraryWindow,'call'):view=AgentLibraryWindow(owner)
            self.assertEqual(view.profile_tree['columns'],('name','specialty','version','state'));self.assertEqual(view.run_tree['columns'],('goal','version','state'))
            def texts(widget):
                result=[]
                for child in widget.winfo_children():
                    try:result.append(child.cget('text'))
                    except tk.TclError:pass
                    result.extend(texts(child))
                return result
            labels=texts(view.win)
            for text in ('Prepare resume','Save checkpoint','Review and run','Include archived'):self.assertIn(text,labels)
            view.close()
        finally:root.destroy()

if __name__=='__main__':unittest.main()
