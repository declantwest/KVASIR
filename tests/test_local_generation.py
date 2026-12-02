import hashlib,json,tempfile,threading,time,unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import Mock,patch
from ai_data_memory.local_generation import GenerationManager,GenerationUnavailable,GenerationCancelled
from ai_data_memory.models import ROOT
class Handler(BaseHTTPRequestHandler):
 protocol_version='HTTP/1.1'
 def log_message(self,*args):pass
 def do_POST(self):
  self.server.received=json.loads(self.rfile.read(int(self.headers['Content-Length'])));self.server.auth=self.headers.get('Authorization');self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Connection','close');self.end_headers();self.server.started.set()
  try:
   for line in self.server.lines:
    if line is None:self.server.release.wait(3);continue
    self.wfile.write(line);self.wfile.flush()
  except OSError:pass
  self.close_connection=True
class LocalGenerationTests(unittest.TestCase):
 def setUp(self):
  (ROOT/'.test-runtime').mkdir(exist_ok=True);self.temp=tempfile.TemporaryDirectory(dir=ROOT/'.test-runtime');self.root=Path(self.temp.name);self.m=GenerationManager(root=self.root,startup_timeout=.2,request_timeout=2)
 def tearDown(self):self.m.close();self.temp.cleanup()
 def server(self,lines):
  s=ThreadingHTTPServer(('127.0.0.1',0),Handler);s.daemon_threads=True;s.lines=lines;s.started=threading.Event();s.release=threading.Event();threading.Thread(target=s.serve_forever,daemon=True).start();self.addCleanup(s.server_close);self.addCleanup(s.shutdown);self.addCleanup(s.release.set);self.m._port=s.server_port;self.m._key='test-secret';self.m.ensure_ready=Mock();return s
 def test_lazy_status_missing_manifest(self):
  with patch('ai_data_memory.local_generation.subprocess.Popen') as p:
   self.assertFalse(self.m.status()['installed']);self.assertFalse(self.m.status()['running'])
   with self.assertRaises(GenerationUnavailable):self.m.ensure_ready()
   p.assert_not_called()
 def test_escape_and_changed_hash_rejected(self):
  with self.assertRaises(GenerationUnavailable):self.m._path('../outside')
  p=self.root/'payload';p.write_bytes(b'payload')
  with self.assertRaises(GenerationUnavailable):self.m._verify(p,'0'*64,None)
  sha=hashlib.sha256(b'payload').hexdigest();self.m._verify(p,sha,None);p.write_bytes(b'changed')
  with self.assertRaises(GenerationUnavailable):self.m._verify(p,sha,None)
 def test_unicode_usage_and_auth(self):
  event={'choices':[{'delta':{'content':'Hello café 😀'}}]};s=self.server([b'data: '+json.dumps(event).encode()+b'\n\n',b'data: {"choices":[],"usage":{"completion_tokens":2}}\n\n',b'data: [DONE]\n\n']);self.assertEqual(''.join(self.m.stream([{'role':'user','content':'Question'}])),'Hello café 😀');self.assertEqual(self.m.last_usage['completion_tokens'],2);self.assertEqual(s.auth,'Bearer test-secret');self.assertFalse(s.received['chat_template_kwargs']['enable_thinking'])
 def test_malformed_and_truncated_stream_fail(self):
  for lines in ([b'data: invalid\n\n'],[b'data: {"choices":[]}\n\n']):
   self.server(lines)
   with self.assertRaises(GenerationUnavailable):list(self.m.stream([{'role':'user','content':'q'}]))
 def test_cancel_stalled_detached_socket_bounded(self):
  s=self.server([None]);c=threading.Event();errors=[]
  def run():
   try:list(self.m.stream([{'role':'user','content':'q'}],cancel_event=c))
   except Exception as e:errors.append(e)
  t=threading.Thread(target=run,daemon=True);t.start();self.assertTrue(s.started.wait(1));start=time.monotonic();c.set();t.join(1);self.assertFalse(t.is_alive());self.assertLess(time.monotonic()-start,1);self.assertIsInstance(errors[0],GenerationCancelled)
 def test_invalid_messages_and_output(self):
  for messages in ([],[{'role':'tool','content':'x'}],[{'role':'user','content':'x'*40001}]):
   with self.assertRaises(ValueError):list(self.m.stream(messages))
  with self.assertRaises(ValueError):list(self.m.stream([{'role':'user','content':'x'}],max_tokens=99999))
 def test_unload_only_owned_handle(self):
  p=Mock();p.poll.return_value=None;self.m._process=p;self.m.unload();p.terminate.assert_called_once();p.wait.assert_called_once_with(timeout=3);self.assertFalse(self.m._closed.is_set());self.assertFalse(self.m.status()['running']);self.m.close();self.assertTrue(self.m._closed.is_set())
 def test_abandoned_partial_stream_terminates_owned_server(self):
  self.server([b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n',None]);p=Mock();p.poll.return_value=None;self.m._process=p;it=self.m.stream([{'role':'user','content':'q'}]);self.assertEqual(next(it),'partial');it.close();p.terminate.assert_called_once()
 def test_concurrent_preload_and_ask_start_one_process(self):
  startup_entered=threading.Event()
  permit_startup=threading.Event()
  process=Mock()
  process.poll.return_value=None
  answers=[]
  errors=[]
  def start(*args):
   startup_entered.set()
   if not permit_startup.wait(2):raise AssertionError('Startup did not get released')
   self.m._process=process
   self.m._state='ready'
  def wait_ready():
   try:answers.append(self.m.ensure_ready())
   except Exception as exc:errors.append(exc)
  with patch.object(self.m,'_config',return_value=({'backends':{'cpu':{}}},{})), patch.object(self.m,'_runtime'), patch.object(self.m,'_start',side_effect=start) as started:
   preload=threading.Thread(target=wait_ready)
   ask=threading.Thread(target=wait_ready)
   preload.start()
   try:
    self.assertTrue(startup_entered.wait(1))
    ask.start()
   finally:
    permit_startup.set()
    preload.join(2)
    if ask.ident is not None:ask.join(2)
   started.assert_called_once()
   self.assertEqual(errors,[])
   self.assertEqual([item['status'] for item in answers],['ready','ready'])

 def test_cancel_while_waiting_for_preload_keeps_owned_server(self):
  self.m._startup_lock.acquire()
  process=Mock()
  process.poll.return_value=None
  self.m._process=process
  cancelled=threading.Event()
  cancelled.set()
  try:
   with self.assertRaises(GenerationCancelled):
    list(self.m.stream([{'role':'user','content':'question'}],cancel_event=cancelled))
   process.terminate.assert_not_called()
  finally:
   self.m._startup_lock.release()

 def test_close_prevents_late_start(self):
  self.m._closed.set();model={'_path':self.root/'model','context_size':8192}
  with patch('ai_data_memory.local_generation.subprocess.Popen') as p:
   with self.assertRaises(GenerationCancelled):self.m._start(self.root/'server.exe','cpu',model,None)
   p.assert_not_called()
class RuntimePolicyTests(unittest.TestCase):
 def setUp(self):
  (ROOT/'.test-runtime').mkdir(exist_ok=True)
  self.temp=tempfile.TemporaryDirectory(dir=ROOT/'.test-runtime');self.root=Path(self.temp.name)
  self.manager=GenerationManager(root=self.root,startup_timeout=.2)
 def tearDown(self):self.manager.close();self.temp.cleanup()
 def test_known_block_survives_restart_without_launch(self):
  from ai_data_memory.local_generation import GenerationPolicyBlocked
  info={'server':'runtime/server.exe','sha256':{'ggml.dll':'a'*64}}
  self.manager._record_policy_block(info)
  other=GenerationManager(root=self.root)
  try:
   with patch('ai_data_memory.local_generation.subprocess.Popen') as launch:
    with self.assertRaises(GenerationPolicyBlocked):other._runtime(info,None)
    launch.assert_not_called()
   changed={**info,'sha256':{'ggml.dll':'b'*64}}
   with self.assertRaises(GenerationUnavailable) as caught:other._runtime(changed,None)
   self.assertNotIsInstance(caught.exception,GenerationPolicyBlocked)
  finally:other.close()
 def test_security_refusal_stops_fallback_and_records_block(self):
  from ai_data_memory.local_generation import GenerationPolicyBlocked,POLICY_BLOCK_MESSAGE
  runtime={'backends':{'vulkan':{'server':'vulkan'},'cpu':{'server':'cpu'}}}
  with patch.object(self.manager,'_config',return_value=(runtime,{'backend':'vulkan'})),patch.object(self.manager,'_runtime',return_value=self.root/'server'),patch.object(self.manager,'_start',side_effect=GenerationPolicyBlocked(POLICY_BLOCK_MESSAGE)) as launch:
   with self.assertRaises(GenerationPolicyBlocked):self.manager.ensure_ready()
   self.assertEqual(launch.call_count,1)
   self.assertEqual(self.manager.status()['status'],'unavailable')
   self.assertTrue(self.manager._policy_blocks())
 def test_loader_exit_code_is_actionable(self):
  from ai_data_memory.local_generation import GenerationPolicyBlocked
  process=Mock();process.poll.return_value=0xc0e90002
  with patch('ai_data_memory.local_generation._spawn_without_loader_dialog',return_value=process):
   with self.assertRaises(GenerationPolicyBlocked):self.manager._start(self.root/'server.exe','cpu',{'_path':self.root/'model'},None)

if __name__=='__main__':unittest.main()
