import gc,shutil,tempfile,threading,tkinter as tk,unittest
from pathlib import Path
from unittest.mock import patch
from ai_data_memory.models import ROOT
from ai_data_memory.database import Database
from ai_data_memory.browser_capture import save_capture,_folder
from ai_data_memory.project_tasks import TaskStore
from ai_data_memory import browser_tasks as tasks
class BrowserTaskTests(unittest.TestCase):
 def setUp(self):
  base=ROOT/'.test-runtime';base.mkdir(exist_ok=True);self.tmp=tempfile.TemporaryDirectory(dir=base,prefix='browser-tasks-');self.root=Path(self.tmp.name);self.db=self.root/'memory.sqlite';self.store=TaskStore(self.root/'tasks')
  with Database(self.db) as db:
   with db.transaction() as conn:
    for name in ['one','two']:conn.execute('INSERT INTO projects VALUES(?,?,?,?,?)',(name,name,'','2026-12-01','2026-12-01'))
  self.payload=dict(url='https://example.com/shared',title='Shared work',text='This page describes work; ownership is unknown.',mode='page',captured_at='2026-12-01T12:00:00Z',project_id=None,warnings=['Partial page'],coverage={'partial':True});self.source=save_capture(self.payload,self.db)['source']
 def tearDown(self):
  folder=_folder(self.db)
  if folder.exists():shutil.rmtree(folder)
  self.tmp.cleanup();gc.collect()
 def create(self,source=None,**changes):
  kwargs=dict(project_id='one',title='Review page',due_date=None,database_path=self.db,task_store=self.store);kwargs.update(changes);return tasks.create_task(source or self.source,**kwargs)
 def test_preview_blank_assignment_no_side_effect(self):
  with patch.object(tasks,'TaskStore') as store:draft=tasks.preview(self.source,self.db)
  store.assert_not_called();self.assertIsNone(draft['project_id']);self.assertIsNone(draft['due_date']);self.assertFalse(draft['ownership_confirmed']);self.assertEqual(self.store.list('one'),[])
 def test_citation_duplicate_survives_restart(self):
  first=self.create(due_date='2026-12-05');again=self.create(title='  REVIEW   PAGE ',due_date='2026-12-05',task_store=TaskStore(self.root/'tasks'));self.assertFalse(first['duplicate']);self.assertTrue(again['duplicate']);self.assertEqual(first['task']['id'],again['task']['id'])
  for key in ['passage_id','source_version_id','source_id','source_uri']:self.assertEqual(first['task']['sources'][0][key],self.source[key])
  self.assertIn(self.source['capture_id'],first['task']['description'])
 def test_recapture_reuses_task_selection_distinct(self):
  first=self.create();repeat=save_capture(dict(self.payload,captured_at='2026-12-02T00:00:00Z'),self.db)['source'];self.assertTrue(self.create(repeat)['duplicate']);selected=save_capture(dict(self.payload,mode='selection',text='Separate selection'),self.db)['source'];other=self.create(selected);self.assertFalse(other['duplicate']);self.assertNotEqual(first['task']['id'],other['task']['id'])
 def test_invalid_values_and_forged_revision_no_task(self):
  for changes in [{'project_id':'missing'},{'project_id':''},{'due_date':'12/5/26'},{'title':' '}]:
   with self.assertRaises(ValueError):self.create(**changes)
  with self.assertRaises(ValueError):self.create(dict(self.source,source_version_id='forged'))
  self.assertEqual(self.store.list('one'),[])
 def test_cross_project_requires_clarification(self):
  bound=save_capture(dict(self.payload,project_id='one'),self.db)['source']
  with self.assertRaisesRegex(ValueError,'another project'):self.create(bound,project_id='two')
  self.assertFalse(self.create(self.source,project_id='two')['duplicate'])
 def test_concurrent_double_click_once(self):
  results=[];errors=[]
  def work():
   try:results.append(self.create())
   except Exception as exc:errors.append(exc)
  workers=[threading.Thread(target=work) for _ in range(2)]
  for worker in workers:worker.start()
  for worker in workers:worker.join(5)
  self.assertFalse(errors);self.assertEqual(len(results),2);self.assertEqual(sum(not r['duplicate'] for r in results),1);self.assertEqual(len(self.store.list('one')),1)
 def test_cancel_preview_no_create(self):
  from desktop_browser_tasks import open_task_preview
  root=tk.Tk();root.withdraw()
  try:
   with patch('desktop_browser_tasks.create_task') as create:
    win=open_task_preview(root,self.source,self.db);root.update_idletasks();self.assertEqual(win.browser_task_project.current(),0);self.assertEqual(win.browser_task_due.get(),'');self.assertFalse(win.browser_task_confirmed.get());win.browser_task_save();self.assertIn('Confirm',win.browser_task_status.get());win.browser_task_close();create.assert_not_called()
  finally:root.destroy()
if __name__=='__main__':unittest.main()
