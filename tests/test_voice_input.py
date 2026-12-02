import json,unittest
from unittest.mock import Mock,patch
from ai_data_memory.voice_input import VoiceInput
class VoiceInputTests(unittest.TestCase):
    def test_nonblocking_idempotent_start(self):
        service=VoiceInput()
        with patch('ai_data_memory.voice_input.threading.Thread') as thread:
            token=service.start();self.assertEqual(service.start(),token);thread.return_value.start.assert_called_once()
        self.assertTrue(service.active);self.assertEqual(service.events.get_nowait()['state'],'loading')
    def test_finish_before_process(self):
        service=VoiceInput()
        with patch('ai_data_memory.voice_input.threading.Thread'):token=service.start()
        service.finish();self.assertTrue(service._finish_requested);self.assertEqual(service.state,'transcribing')
        service._emit(token,{'type':'input_status','state':'listening'})
        self.assertEqual(service.state,'transcribing')
    def test_cancel_rejects_late_transcript(self):
        service=VoiceInput()
        with patch('ai_data_memory.voice_input.threading.Thread'):token=service.start()
        owned=Mock();service._process=owned;service.cancel();owned.terminate.assert_called_once()
        service._emit(token,{'type':'transcript','text':'late words'})
        events=[]
        while not service.events.empty():events.append(service.events.get_nowait())
        self.assertFalse(any(e['type']=='transcript' for e in events));self.assertFalse(service.active);self.assertEqual(events[-1]['state'],'ready')
    def test_close_prevents_restart(self):
        service=VoiceInput();service.close()
        with self.assertRaises(RuntimeError):service.start()
        service.close()
    def test_missing_model_error_ready(self):
        service=VoiceInput();service._active=True;service._token=1
        with patch('ai_data_memory.voice_input.Path.is_file',return_value=False):service._run(1)
        events=[service.events.get_nowait(),service.events.get_nowait()]
        self.assertEqual(events[0]['type'],'input_error');self.assertEqual(events[1]['state'],'ready');self.assertFalse(service.active)
    def test_transcript_then_ready(self):
        service=VoiceInput();service._active=True;service._token=7
        service._emit(7,{'type':'transcript','text':'hello'});self.assertTrue(service.active)
        service._emit(7,{'type':'input_status','state':'ready','text':'Ready'});self.assertFalse(service.active)
    def test_finish_owned_worker(self):
        service=VoiceInput();service._active=True;service._process=Mock();service.finish()
        self.assertEqual(json.loads(service._process.stdin.write.call_args.args[0]),{'command':'finish'});service._process.stdin.flush.assert_called_once()
if __name__=='__main__':unittest.main()
