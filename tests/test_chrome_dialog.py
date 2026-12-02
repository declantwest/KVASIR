import gc,threading,time,tkinter as tk,unittest
from unittest.mock import MagicMock,patch
from desktop_browser import open_browser,connection_text
STATUS=dict(running=True,port=43128,paired=True,extension_responding=False,last_browser_contact='2026-12-01T10:00:00Z',last_successful_capture=dict(captured_at='2026-12-01T09:00:00Z',title='Saved example',url='https://example.com/',source_version_id='exact-revision'),last_error='Extension unavailable',recovery=['Open Chrome and retry.'])
class ChromeDiagnosticsTextTests(unittest.TestCase):
 def test_offline_keeps_capture_not_connection(self):
  text=connection_text(STATUS)
  for value in ['Extension responding: not recently','2026-12-01T09:00:00Z','exact-revision','Extension unavailable','Open Chrome and retry.']:self.assertIn(value,text)
 def test_missing_capture_not_success(self):
  text=connection_text(dict(running=False,paired=False))
  for value in ['Local bridge: unavailable','Chrome paired: no','Last successful capture: none']:self.assertIn(value,text)
class ChromeDiagnosticsUITests(unittest.TestCase):
 def setUp(self):
  self.root=tk.Tk();self.root.withdraw();self.bridge=MagicMock();self.bridge.status.return_value=dict(STATUS);self.bridge.code.return_value='fixture-code'
  self.pb=patch('ai_data_memory.chrome_bridge.get_chrome_bridge',return_value=self.bridge);self.pb.start();self.pl=patch('ai_data_memory.browser_capture.list_captures',return_value=[]);self.pl.start();self.win=open_browser(self.root);self.addCleanup(self.cleanup);self.drain()
 def cleanup(self):
  if self.win.winfo_exists():self.win.browser_close()
  self.root.destroy();self.pl.stop();self.pb.stop();gc.collect()
 def drain(self,seconds=.25):
  end=time.monotonic()+seconds
  while time.monotonic()<end:self.root.update();time.sleep(.005)
 def test_threaded_connection_and_close_safety(self):
  entered=threading.Event();release=threading.Event();finished=threading.Event();threads=[]
  def test(timeout):
   threads.append(threading.get_ident());entered.set();release.wait(2);finished.set();return dict(STATUS,ok=True,response_seconds=.1)
  self.bridge.test_connection.side_effect=test;self.win.test_button.invoke();self.assertTrue(entered.wait(.5));self.assertNotEqual(threads[0],threading.get_ident());flag=[];self.root.after(1,lambda:flag.append(True));self.drain(.03);self.assertTrue(flag);previous=self.win.browser_status.get();self.win.browser_close();release.set();self.assertTrue(finished.wait(.5));self.win.browser_poll();self.assertTrue(self.win.browser_state['closed']);self.assertEqual(previous,self.win.browser_status.get())
 def test_failed_not_verified(self):
  self.bridge.test_connection.return_value=dict(STATUS,ok=False,error='timeout');self.win.test_button.invoke();self.drain();self.assertIn('Connection not verified',self.win.browser_action.get())
 def test_generate_code(self):
  self.win.pair_button.invoke();self.bridge.code.assert_called_once();self.assertIn('KVASIR Browser Connector',self.win.browser_action.get())
if __name__=='__main__':unittest.main()
