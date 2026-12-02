import http.client
import json
import threading
import time
import unittest
from unittest.mock import patch
from ai_data_memory.chrome_bridge import Broker, BridgeError, MAX_BODY
IDENTITY='a'*32
ORIGIN='chrome-extension://'+IDENTITY
class ChromeBridgeTests(unittest.TestCase):
    def setUp(self):
        self.b=Broker(port=0,persist=False).start()
        self.addCleanup(self.b.close)
    def req(self,path,body=None,headers=None,method=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.b.port,timeout=3)
        data=None if body is None else json.dumps(body).encode()
        h={'Origin':ORIGIN,'Content-Type':'application/json'}
        h.update(headers or {})
        conn.request(method or ('GET' if body is None else 'POST'),path,data,h)
        response=conn.getresponse(); raw=response.read(); status=response.status; conn.close()
        return status,json.loads(raw) if raw else None
    def pair(self):
        status,value=self.req('/v1/pair',{'code':self.b.code(),'extension_id':IDENTITY,'connector_id':'kvasir.chrome','protocol_version':2,'extension_version':'0.2.0'})
        self.assertEqual(status,200)
        return {'Authorization':'Bearer '+value['token'],'X-KVASIR-Extension':IDENTITY}
    def test_pairing_one_use_and_authentication(self):
        code=self.b.code(); token=self.b.pair({'code':code,'extension_id':IDENTITY},ORIGIN)['token']
        with self.assertRaises(BridgeError): self.b.pair({'code':code,'extension_id':IDENTITY},ORIGIN)
        headers={'Origin':ORIGIN,'Authorization':'Bearer '+token,'X-KVASIR-Extension':IDENTITY}
        self.assertTrue(self.b.authenticated(headers))
        self.assertFalse(self.b.authenticated(dict(headers,Origin='https://example.com')))
        self.assertFalse(self.b.authenticated({k:v for k,v in headers.items() if k!='Origin'}))
        self.assertFalse(self.b.authenticated(dict(headers,Authorization='Bearer wrong')))
    def test_expired_code_and_origin(self):
        code=self.b.code(); self.b.pair_code=(code,time.monotonic()-1)
        with self.assertRaises(BridgeError): self.b.pair({'code':code,'extension_id':IDENTITY},ORIGIN)
        code=self.b.code()
        with self.assertRaises(BridgeError): self.b.pair({'code':code,'extension_id':IDENTITY},'https://example.com')
        self.assertIsNone(self.b.pairing)
    def test_http_rejects_web_origins_host_and_unknown_identity(self):
        h=self.pair()
        for override in ({'Origin':'https://example.com'},{'Host':'example.com'},{'X-KVASIR-Extension':'b'*32}):
            self.assertEqual(self.req('/v1/status',headers=dict(h,**override))[0],403)
        self.assertEqual(self.req('/v1/status',headers=h)[0],200)
        self.assertEqual(self.req('/v1/nope',headers=h)[0],404)
    def test_http_enforces_payload_size_and_object(self):
        h=self.pair()
        self.assertEqual(self.req('/v1/contact',[],h)[0],400)
        self.assertEqual(self.req('/v1/contact',{},dict(h,**{'Content-Type':'text/plain'}))[0],400)
        self.assertEqual(self.req('/v1/contact',{},dict(h,**{'Content-Length':str(MAX_BODY+1)}))[0],400)
    def test_challenge_requires_echo_and_reports_timeout(self):
        self.pair(); results=[]
        thread=threading.Thread(target=lambda:results.append(self.b.test_connection(.5))); thread.start()
        for _ in range(100):
            if self.b.probe: break
            time.sleep(.002)
        nonce=self.b.contact()['test_id']; self.assertIsNotNone(nonce)
        self.b.contact({'test_id':'wrong'}); self.assertFalse(self.b.probe['event'].is_set())
        self.b.contact({'test_id':nonce}); thread.join(1)
        self.assertTrue(results[0]['ok'])
        self.assertFalse(self.b.test_connection(.01)['ok'])
        self.assertIn('timed out',self.b.status()['last_error'])
    def test_close_does_not_count_as_successful_probe(self):
        self.pair(); results=[]
        thread=threading.Thread(target=lambda:results.append(self.b.test_connection(1))); thread.start()
        for _ in range(100):
            if self.b.probe: break
            time.sleep(.002)
        self.b.close(); thread.join(2)
        self.assertFalse(results[0]['ok'])
    def test_status_freshness_and_no_capture_on_contact(self):
        self.pair(); self.assertTrue(self.b.status()['extension_responding'])
        self.b.last_seen_clock=time.monotonic()-100
        self.assertFalse(self.b.status()['extension_responding'])
        self.b.contact(); self.assertTrue(self.b.status()['extension_responding'])
        self.assertIsNone(self.b.status()['last_successful_capture'])
    def test_capture_delegates_and_failure_does_not_replace_success(self):
        payload={'url':'https://example.com','title':'Example','text':'evidence'}
        result={'source':{'source_version_id':'revision-1'},'captured_at':'2026-12-01T00:00:00Z'}
        with patch('ai_data_memory.browser_capture.save_capture',return_value=result) as save:
            self.assertEqual(self.b.capture(payload),result)
            save.assert_called_once_with(payload,self.b.database_path)
        self.assertEqual(self.b.last_success['source_version_id'],'revision-1')
        previous=self.b.last_success
        with patch('ai_data_memory.browser_capture.save_capture',side_effect=ValueError('Unreadable page')):
            with self.assertRaises(ValueError): self.b.capture(payload)
        self.assertEqual(self.b.last_success,previous)
        self.assertEqual(self.b.status()['last_error'],'Unreadable page')
    def test_failed_pairing_storage_preserves_previous_token(self):
        self.pair(); previous=self.b.pairing
        with patch.object(self.b,'save_pairing',side_effect=OSError('disk')):
            with self.assertRaises(BridgeError): self.b.pair({'code':self.b.code(),'extension_id':IDENTITY,'connector_id':'kvasir.chrome','protocol_version':2,'extension_version':'0.2.0'},ORIGIN)
        self.assertEqual(self.b.pairing,previous)
    def test_persisted_pairing_and_capture_survive_restart(self):
        import tempfile
        from pathlib import Path
        from ai_data_memory.models import ROOT
        from ai_data_memory import chrome_bridge
        base=ROOT/'.test-runtime';base.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base,prefix='chrome-restart-') as folder,patch.object(chrome_bridge,'HOME',Path(folder)):
            first=Broker(port=0,persist=True)
            paired=first.pair({'code':first.code(),'extension_id':IDENTITY},ORIGIN)
            result={'source':{'source_version_id':'saved-revision'},'captured_at':'2026-12-01T12:00:00Z'}
            with patch('ai_data_memory.browser_capture.save_capture',return_value=result):first.capture({'url':'https://example.com/','title':'Example'})
            first.close();second=Broker(port=0,persist=True)
            self.assertTrue(second.authenticated({'Origin':ORIGIN,'Authorization':'Bearer '+paired['token'],'X-KVASIR-Extension':IDENTITY}))
            self.assertFalse(second.status()['extension_responding']);self.assertEqual(second.status()['last_successful_capture']['source_version_id'],'saved-revision')
            second.contact();self.assertTrue(second.status()['extension_responding']);second.close()
    def test_same_database_relative_absolute_singleton(self):
        from types import SimpleNamespace
        from ai_data_memory.models import ROOT
        from ai_data_memory import chrome_bridge
        existing=SimpleNamespace(database_path='data/memory.sqlite',server=object())
        with patch.object(chrome_bridge,'_singleton',existing):self.assertIs(chrome_bridge.get_chrome_bridge(ROOT/'data/memory.sqlite'),existing)
    def test_corrupt_pairing_can_be_replaced_without_losing_sources(self):
        import tempfile
        from pathlib import Path
        from ai_data_memory.models import ROOT
        from ai_data_memory import chrome_bridge
        base=ROOT/'.test-runtime';base.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base,prefix='chrome-corrupt-') as folder,patch.object(chrome_bridge,'HOME',Path(folder)):
            bad=Path(folder)/'pairing.dpapi';bad.write_bytes(b'invalid protected pairing')
            broker=Broker(port=0,persist=True)
            self.assertFalse(broker.status()['paired']);self.assertIn('new pairing code',broker.status()['last_error'])
            paired=broker.pair({'code':broker.code(),'extension_id':IDENTITY},ORIGIN)
            self.assertTrue(broker.status()['paired']);self.assertTrue(paired['token'])
            reloaded=Broker(port=0,persist=True);self.assertTrue(reloaded.status()['paired']);reloaded.close()

if __name__=='__main__': unittest.main()
