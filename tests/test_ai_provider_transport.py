import io
import json
import os
import unittest
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError
from ai_data_memory.ai_provider_transport import generate,request_spec,availability,ProviderError

class ProviderTransportTests(unittest.TestCase):
    def test_remote_requires_explicit_send_before_credentials_or_network(self):
        with patch('ai_data_memory.ai_provider_transport.build_opener') as network:
            with self.assertRaises(ProviderError):generate({'provider':'openai','model_id':'chosen-model','transport':'api'},'private context')
            network.assert_not_called()
    def test_official_request_shapes_and_ephemeral_credentials(self):
        for provider,key,url in [('openai','OPENAI_API_KEY','api.openai.com/v1/responses'),
                                 ('anthropic','ANTHROPIC_API_KEY','api.anthropic.com/v1/messages'),
                                 ('google','GEMINI_API_KEY','generativelanguage.googleapis.com/v1beta/models/model:generateContent')]:
            with self.subTest(provider=provider),patch.dict(os.environ,{key:'test-secret'},clear=True):
                spec=request_spec({'provider':provider,'model_id':'model','transport':'api'},'task')
                self.assertIn(url,spec[0]);self.assertTrue(spec[3]);self.assertNotIn('test-secret',json.dumps(spec[2]))
                self.assertTrue(availability({'provider':provider,'transport':'api'})['can_execute'])
                if provider=='openai':self.assertFalse(spec[2]['store'])
    def test_no_credentials_external_and_bad_model(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertFalse(availability({'provider':'openai','transport':'api'})['can_execute'])
            with self.assertRaises(ProviderError):request_spec({'provider':'openai','model_id':'model','transport':'api'},'hi')
        with self.assertRaises(ValueError):request_spec({'provider':'ollama','model_id':'bad?path','transport':'local'},'hi')
        with self.assertRaises(ValueError):request_spec({'provider':'openai','model_id':'model','transport':'mcp'},'hi')
    def _reply(self,provider,payload):
        connection={'provider':provider,'model_id':'model','transport':'local' if provider=='ollama' else 'api'}
        response=MagicMock();response.read.return_value=json.dumps(payload).encode()
        opener=MagicMock();opener.open.return_value.__enter__.return_value=response
        with patch.dict(os.environ,{'OPENAI_API_KEY':'x','ANTHROPIC_API_KEY':'x','GEMINI_API_KEY':'x'}),patch('ai_data_memory.ai_provider_transport.build_opener',return_value=opener):
            return generate(connection,'scoped original evidence',allow_remote=True)
    def test_only_visible_output_no_hidden_reasoning(self):
        fixtures=[('openai',{'output':[{'type':'reasoning','summary':[{'text':'hidden'}]},{'type':'message','content':[{'type':'output_text','text':'answer'}]}]}),
                  ('anthropic',{'content':[{'type':'thinking','thinking':'hidden'},{'type':'text','text':'answer'}]}),
                  ('google',{'candidates':[{'content':{'parts':[{'text':'hidden','thought':True},{'text':'answer'}]}}]}),
                  ('ollama',{'message':{'content':'answer','thinking':'hidden'}})]
        for provider,payload in fixtures:
            with self.subTest(provider=provider):
                result=self._reply(provider,payload)
                self.assertEqual(result['text'],'answer');self.assertEqual(result['verification'],'unverified')
    def test_blocked_or_empty_does_not_fake_success(self):
        with self.assertRaises(ProviderError):self._reply('google',{'promptFeedback':{'blockReason':'SAFETY'}})
        with self.assertRaises(ProviderError):self._reply('openai',{'error':{'message':'secret'}})
    def test_http_error_body_not_exposed_and_no_retry(self):
        opener=MagicMock();opener.open.side_effect=HTTPError('url',401,'secret',{},io.BytesIO(b'secret'))
        with patch.dict(os.environ,{'OPENAI_API_KEY':'secret'}),patch('ai_data_memory.ai_provider_transport.build_opener',return_value=opener):
            with self.assertRaises(ProviderError) as caught:generate({'provider':'openai','model_id':'model','transport':'api'},'hi',allow_remote=True)
        self.assertNotIn('secret',str(caught.exception));self.assertEqual(opener.open.call_count,1)
    def test_loopback_nonstream_bounded_generation(self):
        url,headers,payload,remote=request_spec({'provider':'ollama','model_id':'my-model:latest','transport':'local'},'hi',max_output_tokens=256)
        self.assertEqual(url,'http://127.0.0.1:11434/api/chat');self.assertFalse(remote)
        self.assertFalse(payload['stream']);self.assertEqual(payload['options']['num_predict'],256)

if __name__=='__main__':unittest.main()
