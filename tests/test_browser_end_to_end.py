"""Offline local end-to-end acceptance, separate from live Chrome."""
import json,http.client,shutil,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from ai_data_memory.models import ROOT
from ai_data_memory.database import Database
from ai_data_memory.chrome_bridge import Broker
from ai_data_memory.browser_capture import _folder,get_capture
from ai_data_memory.browser_tasks import preview,create_task
from ai_data_memory.project_tasks import TaskStore
from ai_data_memory.answering import AnswerEngine
from ai_data_memory import browser_page_reports
IDENTITY='a'*32
class BrowserEndToEndTests(unittest.TestCase):
 def setUp(self):
  base=ROOT/'.test-runtime';base.mkdir(exist_ok=True);self.tmp=tempfile.TemporaryDirectory(dir=base,prefix='browser-e2e-');self.root=Path(self.tmp.name);self.db=self.root/'memory.sqlite'
  with Database(self.db) as db:
   with db.transaction() as conn:conn.execute("INSERT INTO projects VALUES('p','Fixture project','','2026-12-01','2026-12-01')")
  self.b=Broker(port=0,persist=False,database_path=self.db).start();self.headers={'Origin':'chrome-extension://'+IDENTITY,'Content-Type':'application/json'}
  result=self.call('/v1/pair',{'code':self.b.code(),'extension_id':IDENTITY,'connector_id':'kvasir.chrome','protocol_version':2,'extension_version':'0.2.0'})[1];self.headers.update(Authorization='Bearer '+result['token'],**{'X-KVASIR-Extension':IDENTITY})
  self.manager=Mock();self.manager.stream.return_value=iter(['The page states a deadline. [S1]']);self.engine=AnswerEngine(self.manager,self.db,web_enabled=False)
  self.pr=patch.object(browser_page_reports,'ROOT',self.root);self.pr.start()
 def tearDown(self):
  self.b.close();self.pr.stop();folder=_folder(self.db)
  if folder.exists():shutil.rmtree(folder)
  self.tmp.cleanup()
 def call(self,path,body=None):
  conn=http.client.HTTPConnection('127.0.0.1',self.b.port,timeout=3);conn.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body).encode(),self.headers);response=conn.getresponse();data=json.loads(response.read());conn.close();return response.status,data
 def capture(self,**changes):
  payload=dict(capture_id='11111111-1111-4111-8111-111111111111',url='https://example.com/evidence#part',title='Fixture deadline',text='Original shared evidence: deadline 9 AM EST.',mode='page',captured_at='2026-12-01T12:00:00Z',project_id='p',warnings=['A frame was not read.'],coverage={'partial':True,'excluded_frames':1});payload.update(changes)
  code,result=self.call('/v1/capture',payload);self.assertEqual(code,200,result);return result
 def test_transport_revision_report_followup_and_task_blend(self):
  self.assertEqual(self.call('/v1/projects')[1]['projects'][0]['id'],'p')
  first=self.capture();repeat=self.capture();self.assertTrue(repeat['idempotent'])
  second=self.capture(capture_id='22222222-2222-4222-8222-222222222222',text='New revision: deadline 10 AM EST.')
  self.assertNotEqual(first['source']['source_version_id'],second['source']['source_version_id'])
  listed=list(self.engine.stream('/browser list',project_id='p'))[-1];self.assertEqual(listed['capture_ids'],[second['capture_id'],first['capture_id']]);self.assertIn('A frame was not read.',listed['warnings'])
  history=[dict(role='assistant',content=listed['answer'],browser_context=listed['browser_context'])]
  details=list(self.engine.stream('Show details for the second page',history=history,project_id='p'))[-1]
  self.assertIn('9 AM EST',details['answer']);self.assertEqual(details['sources'][0]['source_version_id'],first['source']['source_version_id'])
  source=details['sources'][0];self.assertEqual(get_capture(first['capture_id'],self.db)['source']['text'],source['text'])
  draft=preview(source,self.db);self.assertIsNone(draft['project_id']);store=TaskStore(self.root/'tasks')
  task=create_task(source,'p','Review deadline',database_path=self.db,task_store=store,due_date='2026-12-05')
  again=create_task(source,'p','Review deadline',database_path=self.db,task_store=store,due_date='2026-12-05')
  self.assertTrue(again['duplicate']);self.assertEqual(task['task']['id'],again['task']['id']);self.assertEqual(task['task']['sources'][0]['source_version_id'],first['source']['source_version_id'])
  self.assertEqual(self.b.status()['last_successful_capture']['source_version_id'],second['source']['source_version_id'])
 def test_rejected_capture_not_false_success(self):
  code,value=self.call('/v1/capture',dict(url='file:///secret',text='Bad',title='Bad',mode='page',captured_at='2026-12-01T12:00:00Z'))
  self.assertEqual(code,400);self.assertIn('error',value);self.assertIsNone(self.b.status()['last_successful_capture'])
  with Database(self.db) as db:self.assertEqual(db.conn.execute('SELECT count(*) FROM sources').fetchone()[0],0)
 def test_cancelled_summary_keeps_saved_evidence_and_warnings(self):
  saved=self.capture();cancel=threading.Event()
  def parts(*args,**kw):cancel.set();yield 'unfinished'
  self.manager.stream.side_effect=parts;done=list(self.engine.stream('/browser ask '+saved['capture_id']+' Summarize',project_id='p',cancel_event=cancel))[-1]
  self.assertTrue(done['cancelled']);self.assertFalse(done['generated_summary']);self.assertIn('A frame was not read.',done['warnings']);self.assertIn('9 AM EST',get_capture(saved['capture_id'],self.db)['source']['text'])
if __name__=='__main__':unittest.main()
