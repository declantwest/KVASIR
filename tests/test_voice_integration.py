import queue,tkinter as tk,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from desktop_ask import AskPanel
from tests.test_desktop_ask import panel
class VoiceIntegrationTests(unittest.TestCase):
    def build(self):
        a=panel();a._voice_input_active=False;a.speech_controls=Mock()
        a.microphone_controls=SimpleNamespace(active=False,set_busy=Mock(),cancel=Mock(),close=Mock())
        a.ask_button=Mock();a.stop_button=Mock();a.unload_button=Mock();a.transcript.tag_names.return_value=[]
        return a
    def test_transcript_appends_without_send(self):
        a=self.build();a.prompt.set('Existing draft');a.submit=Mock();a._voice_transcript('spoken words')
        self.assertEqual(a.prompt.get(),'Existing draft spoken words');a.submit.assert_not_called();a.entry.focus_set.assert_called_once()
    def test_long_transcript_preserved(self):
        a=self.build();a.prompt.set('');a._voice_transcript('x'*1001)
        self.assertEqual(len(a.prompt.get()),1001);self.assertIn('1,000',a.model_status.get())
    def test_input_blocks_submit(self):
        a=self.build();a._voice_active_changed(True);a.ask_button.configure.assert_called_with(state='disabled')
        with patch('desktop_ask.threading.Thread') as worker:self.assertEqual(a.submit(),'break')
        worker.assert_not_called();self.assertEqual(a.prompt.get(),'What changed?')
        a._voice_active_changed(False);a.speech_controls.suspend.assert_called_with(False);a.ask_button.configure.assert_called_with(state='normal')
    def test_generation_disables_mic(self):
        a=self.build();AskPanel._busy(a,True)
        a.microphone_controls.set_busy.assert_called_with(True);a.speech_controls.set_busy.assert_called_with(True);a.ask_button.configure.assert_called_with(state='disabled')
    def test_submit_clears_prior_audio(self):
        a=self.build()
        with patch('desktop_ask.threading.Thread'):a.submit()
        a.speech_controls.reset.assert_called_once()
    def test_done_routes_success(self):
        a=self.build();a.answer_start='1.0';a.question='q';a._handle(dict(type='done',answer='Answer [S1]',sources=[],warnings=[]))
        a.speech_controls.answer_ready.assert_called_once_with('Answer [S1]',success=True);self.assertEqual(a.answer,'Answer [S1]')
    def test_failed_not_spoken(self):
        for flags in ({'cancelled':True},{'error':'offline'}):
            a=self.build();a.answer_start='1.0';a._handle(dict(type='done',answer='Partial',sources=[],warnings=[],**flags))
            a.speech_controls.answer_ready.assert_called_once_with('Partial',success=False)
    def test_stop_without_generation(self):
        a=self.build();a.microphone_controls.active=True;a.stop()
        a.microphone_controls.cancel.assert_called_once();a.speech_controls.stop.assert_called_once()
    def test_new_chat_cancels(self):
        a=self.build();a.microphone_controls.active=True;a.new_conversation()
        a.microphone_controls.cancel.assert_called_once();a.speech_controls.reset.assert_called_once();self.assertEqual(a.answer,'')
    def test_close_both(self):
        a=self.build();a.close();a.microphone_controls.close.assert_called_once();a.speech_controls.close.assert_called_once()
class SpeechBackend:
    def __init__(self):
        self.events=queue.Queue();self.counter=0;self.speak=Mock(side_effect=self._speak);self.stop=Mock();self.close=Mock()
    def _speak(self,text):self.counter+=1;return self.counter
    def available(self):return True
class InputBackend:
    def __init__(self):
        self.events=queue.Queue();self.start=Mock(return_value=1);self.finish=Mock();self.cancel=Mock();self.close=Mock()
class TkVoiceIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk();self.root.withdraw();self.speech=SpeechBackend();self.input=InputBackend()
        h=SimpleNamespace(project=tk.StringVar(self.root,value='A'),mode=tk.StringVar(self.root,value='Chats'),date_from=tk.StringVar(self.root),date_to=tk.StringVar(self.root),selected_project_id=lambda:'p',detail_token=0,show_passage=Mock(),status=tk.StringVar(self.root))
        self.a=AskPanel(self.root,h,speech_backend=self.speech,input_backend=self.input);self.a.pack(fill='both',expand=True)
    def tearDown(self):self.a.close();self.root.destroy()
    def test_real_widgets_draft_review(self):
        a=self.a;a.prompt.set('Draft:');a.microphone_controls.toggle();self.assertEqual(a.ask_button.cget('state'),'disabled');self.speech.stop.assert_called_once()
        a.microphone_controls._handle_event(dict(type='transcript',token=1,text='what is next'))
        self.assertEqual(a.prompt.get(),'Draft: what is next');self.assertEqual(a.ask_button.cget('state'),'normal');self.assertFalse(a.busy);self.assertEqual(a.history,[])
    def test_real_done_replay(self):
        a=self.a;del a._saved_turns;a.question='q';a.answer_start=a.transcript.index('end-1c');a._handle(dict(type='done',answer='The answer remains on screen.',sources=[],warnings=[]))
        self.speech.speak.assert_called_once_with('The answer remains on screen.');self.assertIn('The answer remains on screen.',a.transcript.get('1.0','end'))
        a.speech_controls.enabled.set(False);a.speech_controls._toggle_enabled();a.speech_controls.replay();self.assertEqual(self.speech.speak.call_count,2)
if __name__=='__main__':unittest.main()
