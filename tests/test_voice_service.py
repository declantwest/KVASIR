import threading,unittest
from unittest.mock import Mock,patch
from ai_data_memory.voice_service import VoiceService,spoken_text
class VoiceServiceTests(unittest.TestCase):
    def test_readable_prose(self):
        tick=chr(96)
        text=spoken_text('## **Decision** [ S1 , S2 ]\nUse [the note](https://example.com).\n'+tick*3+'python\nprint("danger")\n'+tick*3+'\nhttps://example.com/private')
        self.assertIn('Decision',text);self.assertIn('the note',text)
        for hidden in ('S1','https://','print(',tick*3,'**'):self.assertNotIn(hidden,text)
    def test_multiple_citations_inline_code(self):
        self.assertEqual(spoken_text('Use '+chr(96)+'local'+chr(96)+' files [S1, S2].'),'Use local files .')
    def test_long_text_discloses_remainder(self):
        text=spoken_text('word '*4000);self.assertTrue(text.endswith('The remaining text is on screen.'));self.assertLess(len(text),12100)
    def test_constructor_is_lazy(self):
        with patch('ai_data_memory.voice_service.subprocess.Popen') as launch:
            service=VoiceService();self.assertIsNone(service.worker_pid);launch.assert_not_called()
    def test_stop_invalidates_keeps_idle_model(self):
        service=VoiceService();process=Mock();service._process=process;service.request_id=4
        with patch.object(service,'_silence'):self.assertEqual(service.stop(),5)
        self.assertTrue(service._cancel.is_set());self.assertIs(service._process,process);process.terminate.assert_not_called()
    def test_stop_cancels_rendering_model(self):
        service=VoiceService();process=Mock();service._process=process;service._rendering=True
        with patch.object(service,'_silence'),patch('ai_data_memory.voice_service.threading.Thread'):service.stop()
        self.assertIsNone(service._process);process.terminate.assert_called_once();self.assertFalse(service._rendering)
    def test_speak_sanitizes_and_replaces(self):
        service=VoiceService()
        with patch.object(service,'_silence'),patch('ai_data_memory.voice_service.threading.Thread') as thread:
            first=service.speak('**Hello** [S1]');second=service.speak('Next')
        self.assertGreater(second,first);self.assertEqual(thread.call_args_list[0].kwargs['args'][1],'Hello')
        self.assertFalse(service._current(first,thread.call_args_list[0].kwargs['args'][2]))
    def test_closed_service_rejects(self):
        service=VoiceService()
        with patch.object(service,'_silence'):service.close()
        with self.assertRaises(RuntimeError):service.speak('Hello')
    def test_missing_assets_error(self):
        service=VoiceService();service.request_id=1;cancel=threading.Event()
        with patch.object(service,'available',return_value=False):service._run(1,'Hello',cancel)
        event=service.events.get_nowait();self.assertEqual(event['type'],'error');self.assertIn('missing',event['text'])
    def test_worker_reused(self):
        service=VoiceService();process=Mock();process.poll.return_value=None;service._process=process
        with patch('ai_data_memory.voice_service.subprocess.Popen') as launch:
            self.assertIs(service._get_process(0,service._cancel),process);self.assertIs(service._get_process(0,service._cancel),process);launch.assert_not_called()
if __name__=='__main__':unittest.main()
