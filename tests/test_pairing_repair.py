"""Pairing lifecycle and request compatibility checks; not real Chrome evidence."""
import json,threading,time,unittest
from unittest.mock import patch
from ai_data_memory.chrome_bridge import Broker,BridgeError
from tests import test_chrome_bridge as base
IDENTITY=base.IDENTITY
ORIGIN=base.ORIGIN
META={'connector_id':'kvasir.chrome','protocol_version':2,'extension_version':'0.2.0'}
class PairingLifecycleTests(unittest.TestCase):
 def setUp(self):self.b=Broker(port=0,persist=False)
 def pair(self,code=None):return self.b.pair(dict(META,extension_id=IDENTITY,code=code or self.b.code()),ORIGIN)
 def error(self,code,expected):
  with self.assertRaises(BridgeError) as caught:self.pair(code)
  self.assertEqual(caught.exception.code,expected)
 def test_generate_is_stable_and_replace_is_explicit(self):
  code=self.b.code();self.assertEqual(self.b.code(),code);self.assertGreater(self.b.pairing_code_status()['remaining_seconds'],290)
  next_code=self.b.code(replace=True);self.assertNotEqual(next_code,code);self.error(code,'code_replaced');self.pair(next_code)
 def test_expired_and_incorrect_are_distinct(self):
  code=self.b.code();self.error(code+'x','code_incorrect');self.b.pair_code=(code,time.monotonic()-1);self.error(code,'code_expired');self.assertNotEqual(self.b.code(),code)
 def test_used_code_keeps_existing_pairing(self):
  code=self.b.code();paired=self.pair(code);self.error(code,'code_used');self.assertEqual(self.b.pairing['token'],paired['token'])
 def test_wrong_instance_and_connector(self):
  self.error(Broker(port=0,persist=False).code(),'wrong_instance');self.error('a'*32,'wrong_connector')
 def test_missing_code(self):
  with self.assertRaises(BridgeError) as caught:self.b.validate_code('')
  self.assertEqual(caught.exception.code,'code_missing')
 def test_failed_credential_save_keeps_code_valid(self):
  code=self.b.code()
  with patch.object(self.b,'save_pairing',side_effect=OSError('disk')):
   self.error(code,'server_credentials_failed')
  self.assertEqual(self.b.code(),code);self.pair(code)
 def test_reset_preserves_capture_and_revokes_token(self):
  paired=self.pair();self.b.last_success={'source_version_id':'v'};self.b.reset_pairing();self.assertFalse(self.b.status()['paired']);self.assertEqual(self.b.last_success,{'source_version_id':'v'});self.assertFalse(self.b.authenticated({'Origin':ORIGIN,'Authorization':'Bearer '+paired['token'],'X-KVASIR-Extension':IDENTITY}))
 def test_failed_reset_preserves_pairing(self):
  self.pair();previous=self.b.pairing
  with patch.object(self.b,'save_pairing',side_effect=OSError('disk')):
   with self.assertRaises(BridgeError):self.b.reset_pairing()
  self.assertEqual(self.b.pairing,previous)
 def test_reset_persistence_reloads_cleanly(self):
  import tempfile
  from pathlib import Path
  from ai_data_memory.models import ROOT
  from ai_data_memory import chrome_bridge
  base=ROOT/'.test-runtime';base.mkdir(exist_ok=True)
  with tempfile.TemporaryDirectory(dir=base) as folder,patch.object(chrome_bridge,'HOME',Path(folder)):
   one=Broker(port=0,persist=True);one.pair({'code':one.code(),'extension_id':IDENTITY},ORIGIN);one.reset_pairing();two=Broker(port=0,persist=True);self.assertFalse(two.status()['paired']);self.assertIsNone(two.last_error)
 def test_protocol_validation_does_not_consume_code(self):
  code=self.b.code()
  for meta in [dict(META,protocol_version=1),dict(META,connector_id='calendar'),dict(META,instance_id='old')]:
   with self.assertRaises(BridgeError):self.b.validate_client(meta)
  self.assertEqual(self.b.code(),code)
 def test_stage_ack_is_not_inferred_from_pair_alone(self):
  self.pair();self.assertEqual(self.b.status()['connection_stages']['save_credentials'],'not_verified');self.b.contact(dict(META,credentials_saved=True));self.assertEqual(self.b.status()['connection_stages']['save_credentials'],'verified')

 def test_version_is_pinned_to_running_broker_and_old_extension_rejected(self):
  from ai_data_memory import browser_pairing
  original=self.b.hello()['app_version']
  with patch.object(browser_pairing,'release_version',return_value='9.9.9'):self.assertEqual(self.b.hello()['app_version'],original)
  with self.assertRaises(BridgeError) as caught:self.b.validate_client(dict(META,extension_version='0.1.0'))
  self.assertEqual(caught.exception.code,'extension_version_mismatch')

class PairingHttpTests(unittest.TestCase):
 setUp=base.ChromeBridgeTests.setUp
 req=base.ChromeBridgeTests.req
 pair=base.ChromeBridgeTests.pair
 def test_post_discovery_status_projects_and_reset(self):
  status,hello=self.req('/v1/hello',META);self.assertEqual(status,200);self.assertEqual(hello['protocol_version'],2);self.assertNotIn('paired_at',hello)
  headers=self.pair();body=dict(META,instance_id=self.b.instance_id,credentials_saved=True)
  self.assertEqual(self.req('/v1/status',body,headers)[0],200)
  with patch.object(self.b,'projects',return_value=[{'id':'p','name':'Project'}]):self.assertEqual(self.req('/v1/projects',body,headers)[1]['projects'][0]['id'],'p')
  self.assertTrue(self.req('/v1/unpair',body,headers)[1]['memory_preserved']);self.assertEqual(self.req('/v1/status',body,headers)[0],403)
 def test_project_failure_is_not_pairing_failure(self):
  h=self.pair()
  with patch.object(self.b,'projects',side_effect=OSError('database busy')):status,value=self.req('/v1/projects',META,h)
  self.assertEqual(status,400);self.assertEqual(value['error_code'],'projects_failed');self.assertTrue(self.b.status()['paired']);self.assertEqual(self.req('/v1/status',META,h)[0],200)
 def test_diagnostic_records_missing_get_origin_without_credentials(self):
  h=self.pair();token=self.b.pairing['token']
  self.assertEqual(self.req('/v1/status',headers=dict(h,Origin=''))[0],403)
  row=self.b.request_history[-1];self.assertFalse(row['origin_present']);self.assertEqual(row['error_code'],'origin_missing');self.assertNotIn(token,json.dumps(list(self.b.request_history)))
 def test_website_cannot_discover_or_reset(self):
  h=self.pair()
  for path in ['/v1/hello','/v1/unpair']:
   self.assertEqual(self.req(path,META,dict(h,Origin='https://example.com'))[0],403)
  self.assertTrue(self.b.status()['paired'])
 def test_wrong_protocol_does_not_consume_pairing_code(self):
  code=self.b.code();status,value=self.req('/v1/pair',dict(META,protocol_version=1,code=code,extension_id=IDENTITY));self.assertEqual(status,400);self.assertEqual(value['error_code'],'protocol_mismatch');self.assertEqual(code,self.b.code())
if __name__=='__main__':unittest.main()
