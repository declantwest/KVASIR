import json
from pathlib import Path
import tempfile,unittest,shutil
from ai_data_memory.database import Database
from ai_data_memory.models import ROOT
from ai_data_memory import browser_capture as captures
class BrowserCaptureTests(unittest.TestCase):
 def setUp(self):
  base=ROOT/'.test-runtime';base.mkdir(exist_ok=True);self.tmp=tempfile.TemporaryDirectory(dir=base,prefix='browser-capture-');self.path=Path(self.tmp.name)/'memory.sqlite'
  with Database(self.path) as db:
   with db.transaction() as conn:conn.execute("INSERT INTO projects VALUES('project-one','Project one','','2026-12-01','2026-12-01')")
 def tearDown(self):
  folder=captures._folder(self.path)
  if folder.exists():shutil.rmtree(folder)
  self.tmp.cleanup()
 def payload(self,**changes):
  value=dict(url='https://example.com/article?chapter=1#heading',title='An article',text='  Original text.\nA second line.  ',mode='page',captured_at='2026-12-01T09:00:00-05:00',project_id='project-one',warnings=['Only loaded content was read.'],coverage={'captured_chars':34,'partial':True});value.update(changes);return value
 def counts(self):
  with Database(self.path) as db:return tuple(db.conn.execute('SELECT count(*) FROM '+name).fetchone()[0] for name in ('chats','source_versions','passages','import_runs'))
 def test_exact_revision_and_full_original(self):
  text='  verbatim line\n'*1000
  first=captures.save_capture(self.payload(text=text),self.path);second=captures.save_capture(self.payload(text='Changed version',captured_at='2026-12-01T15:01:00Z'),self.path);saved=captures.get_capture(first['capture_id'],self.path)
  self.assertEqual(saved['source']['text'],text);self.assertGreater(len(saved['source']['passage_ids']),1);self.assertNotEqual(first['source']['source_version_id'],second['source']['source_version_id']);self.assertEqual(saved['source']['source_version_id'],first['source']['source_version_id']);self.assertEqual(saved['captured_at'],'2026-12-01T14:00:00.000000+00:00');self.assertEqual(saved['source']['source_uri'],'https://example.com/article?chapter=1');self.assertEqual(saved['source']['source_kind'],'browser');self.assertEqual(saved['source']['role'],'unknown');self.assertTrue(saved['source']['untrusted_evidence'])
 def test_repeated_observations_reuse_revision(self):
  first=captures.save_capture(self.payload(),self.path);second=captures.save_capture(self.payload(captured_at='2026-12-02T00:00:00Z',warnings=['Different warning.']),self.path)
  self.assertTrue(second['duplicate']);self.assertNotEqual(first['capture_id'],second['capture_id']);self.assertEqual(first['source']['source_version_id'],second['source']['source_version_id']);self.assertEqual(self.counts()[1],1);self.assertEqual(len(captures.list_captures(self.path)),2);self.assertEqual(captures.get_capture(second['capture_id'],self.path)['warnings'],['Different warning.'])
 def test_idempotent_retry_and_conflict(self):
  payload=self.payload(capture_id='4982ef65-70ec-42ec-8a90-a0dac2b83de2');first=captures.save_capture(payload,self.path);before=self.counts();repeat=captures.save_capture(payload,self.path);self.assertTrue(repeat['idempotent']);self.assertEqual(self.counts(),before)
  with self.assertRaises(ValueError):captures.save_capture(dict(payload,text='Different!'),self.path)
  self.assertEqual(self.counts(),before)
 def test_project_and_selection_isolation(self):
  rows=[captures.save_capture(self.payload(**x),self.path) for x in ({},{'mode':'selection','text':'Selected one'},{'mode':'selection','text':'Selected two'},{'project_id':None})]
  self.assertEqual(len({x['source']['source_id'] for x in rows}),4);self.assertEqual(len(captures.list_captures(self.path,project_id='project-one')),3)
  with self.assertRaises(ValueError):captures.save_capture(self.payload(project_id='missing-project'),self.path)
  with Database(self.path) as db:self.assertEqual(db.conn.execute('SELECT count(*) FROM projects').fetchone()[0],1)
 def test_malformed_does_not_import(self):
  before=self.counts()
  bad=[{'url':'file:///C:/secret'},{'url':'https://u:p@example.com/'},{'url':'http://127.0.0.1/'},{'url':'http://169.254.169.254/'},{'url':'https://intranet/'},{'url':'https://service.local/'},{'url':'https://example.com/\nsecret'},{'mode':'background'},{'text':' '},{'text':'x'*200001},{'title':'x'*1001},{'warnings':['x'*501]},{'warnings':'oops'},{'coverage':{'number':float('nan')}},{'coverage':[]},{'project_id':False},{'capture_id':'../escape'},{'captured_at':'2026-12-01'},{'captured_at':'2026-12-01T10:00:00'}]
  for changes in bad:
   with self.subTest(changes=str(changes)[:60]):
    with self.assertRaises(ValueError):captures.save_capture(self.payload(**changes),self.path)
  self.assertEqual(self.counts(),before);self.assertEqual(captures.list_captures(self.path),[])
 def test_missing_database_not_created(self):
  missing=Path(self.tmp.name)/'absent.sqlite'
  with self.assertRaises(ValueError):captures.save_capture(self.payload(),missing)
  self.assertFalse(missing.exists())
 def test_reopened_revision_chain_checked(self):
  first=captures.save_capture(self.payload(),self.path);p=captures._path(self.path,first['capture_id']);r=json.loads(p.read_text(encoding='utf-8'));r['source']['chat_id']='wrong-chat';p.write_text(json.dumps(r),encoding='utf-8')
  with self.assertRaises(ValueError):captures.get_capture(first['capture_id'],self.path)
 def test_url_normalization_keeps_query(self):
  self.assertEqual(captures.page_url('HTTPS://EXAMPLE.COM:443/a?x=1#part'),'https://example.com/a?x=1');self.assertNotEqual(captures.page_url('https://example.com/a?x=1'),captures.page_url('https://example.com/a?x=2'))
if __name__=='__main__':unittest.main()
