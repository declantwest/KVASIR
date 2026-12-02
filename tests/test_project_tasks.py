import json,subprocess,sys,unittest
from uuid import uuid4
from ai_data_memory.models import ROOT
from ai_data_memory.project_tasks import TaskStore,RevisionConflict
class TaskTests(unittest.TestCase):
 def setUp(self):
  self.folder=ROOT/'.build'/('task-tests-'+uuid4().hex);self.store=TaskStore(self.folder);self.ref=dict(passage_id='p1',source_version_id='revision-1',project_id='p',source_uri='codex-thread:fixture',role='user')
 def test_persistence_sources_and_history(self):
  t=self.store.create('p','Draft report',description='Use original evidence',sources=[self.ref],due_date='2026-11-09');t=self.store.update('p',t['id'],status='in_progress',expected_revision=1);done=self.store.complete('p',t['id'],expected_revision=2)
  self.assertEqual(done['status'],'completed');self.assertEqual(done['revision'],3);self.assertEqual(len(done['history']),3);self.assertEqual(done['history'][0]['changes']['status'],'pending');self.assertEqual(done['sources'][0]['source_version_id'],'revision-1')
  r=subprocess.run([sys.executable,'-B','-c','import json,sys;from ai_data_memory.project_tasks import TaskStore;print(json.dumps(TaskStore(sys.argv[1]).list("p")))',str(self.folder)],cwd=ROOT,capture_output=True,text=True,check=True);self.assertEqual(json.loads(r.stdout)[0],done);self.assertEqual(self.store.list('p',include_completed=False),[])
 def test_revision_conflict_preserves_newer_update(self):
  t=self.store.create('p','Original');self.store.update('p',t['id'],title='Newer',expected_revision=1)
  with self.assertRaises(RevisionConflict):self.store.update('p',t['id'],description='Stale',expected_revision=1)
  self.assertEqual(self.store.list('p')[0]['title'],'Newer');self.assertEqual(self.store.list('p')[0]['description'],'')
 def test_project_boundaries_and_path_like_project_ids(self):
  t=self.store.create('p','Private');self.assertEqual(self.store.list('q'),[])
  with self.assertRaises(KeyError):self.store.complete('q',t['id'])
  with self.assertRaises(ValueError):self.store.create('q','Wrong source',sources=[self.ref])
  strange=self.store.create('../../escape','Scoped opaque name');self.assertEqual(self.store.list('../../escape')[0]['id'],strange['id']);self.assertTrue(all(p.parent==self.folder for p in self.folder.glob('*')))
  with self.assertRaises(ValueError):TaskStore(ROOT.parent/'outside-task-store')
 def test_validation_and_file_hash_references(self):
  for kw in [dict(title=' '),dict(title='valid',due_date='2026-02-31'),dict(title='valid',sources=[{'passage_id':'p1'}])]:
   with self.assertRaises(ValueError):self.store.create('p',**kw)
  t=self.store.create('p','File-backed',sources=[dict(passage_id='file-p',source_version_id='a'*64,source_uri='file:///fixture.txt',project_id='p')]);self.assertEqual(t['sources'][0]['source_version_id'],'a'*64)
  with self.assertRaises(ValueError):self.store.update('p',t['id'],status='deleted')
  with self.assertRaises(ValueError):self.store.update('p',t['id'],expected_revision=True)
 def test_noop_and_clear_due_date(self):
  t=self.store.create('p','Title',due_date='2026-11-09');same=self.store.update('p',t['id'],title='Title',expected_revision=1);self.assertEqual(same['revision'],1);self.assertEqual(same['last_change'],[]);cleared=self.store.update('p',t['id'],due_date='');self.assertIsNone(cleared['due_date']);self.assertEqual(cleared['revision'],2);cleared['history'].clear();self.assertEqual(len(self.store.list('p')[0]['history']),2)
 def test_cross_process_creates_do_not_lose_tasks(self):
  code='import sys;from ai_data_memory.project_tasks import TaskStore;s=TaskStore(sys.argv[1]);[s.create("p",sys.argv[2]+str(i)) for i in range(8)]'
  ps=[subprocess.Popen([sys.executable,'-B','-c',code,str(self.folder),str(n)+'-'],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for n in range(4)]
  for p in ps:
   out,err=p.communicate(timeout=30);self.assertEqual(p.returncode,0,err)
  ts=self.store.list('p');self.assertEqual(len(ts),32);self.assertEqual(len({t['id'] for t in ts}),32)
 def test_corrupt_data_is_not_overwritten(self):
  self.store.create('p','Saved');p=self.store._path('p');p.write_text('{broken',encoding='utf-8')
  with self.assertRaises(json.JSONDecodeError):self.store.create('p','Must not overwrite')
  self.assertEqual(p.read_text(encoding='utf-8'),'{broken')
 def test_wrong_project_binding_is_rejected(self):
  self.store.create('p','Saved');p=self.store._path('p');raw=json.loads(p.read_text(encoding='utf-8'));raw['project_id']='q';p.write_text(json.dumps(raw),encoding='utf-8')
  with self.assertRaises(ValueError):self.store.list('p')
