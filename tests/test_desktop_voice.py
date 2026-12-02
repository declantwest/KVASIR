import queue,tkinter as tk,unittest
from unittest.mock import Mock
from desktop_voice import SpeechControls
class Backend:
    def __init__(self):
        self.events=queue.Queue();self.next_id=0
        self.speak=Mock(side_effect=self._speak);self.stop=Mock();self.close=Mock();self.available=Mock(return_value=True)
    def _speak(self,text):self.next_id+=1;return self.next_id
class SpeechControlsTests(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk();self.root.withdraw();self.backend=Backend();self.controls=SpeechControls(self.root,backend=self.backend);self.controls.pack(fill='x')
    def tearDown(self):self.controls.close();self.root.destroy()
    def test_only_success_auto_speaks(self):
        self.controls.answer_ready('partial',success=False);self.backend.speak.assert_not_called()
        self.controls.answer_ready('Final [S1]');self.backend.speak.assert_called_once_with('Final [S1]')
    def test_toggle_and_replay(self):
        self.controls.answer_ready('Final');self.controls.enabled.set(False);self.controls._toggle_enabled();self.backend.stop.assert_called_once()
        self.controls.answer_ready('Another');self.assertEqual(self.backend.speak.call_count,1)
        self.controls.replay();self.assertEqual(self.backend.speak.call_count,2)
    def test_stop_rejects_late_events(self):
        self.controls.answer_ready('Final');old=self.controls._request_id;self.controls.stop()
        self.controls._handle_event({'type':'speaking','request_id':old,'text':'old playback'})
        self.assertEqual(self.controls.status.get(),'Speech stopped');self.assertEqual(self.controls.stop_button.cget('state'),'disabled')
    def test_replaced_request_rejects_old_error(self):
        self.controls.answer_ready('One');old=self.controls._request_id;self.controls.answer_ready('Two')
        self.controls._handle_event({'type':'error','request_id':old,'text':'stale error'});self.assertEqual(self.controls.status.get(),'Preparing speech…')
    def test_busy_and_suspension(self):
        self.controls.answer_ready('First');self.controls.set_busy(True);self.controls.replay();self.assertEqual(self.backend.speak.call_count,1)
        self.controls.before_recording();self.controls.answer_ready('During recording');self.assertEqual(self.backend.speak.call_count,1);self.assertEqual(self.controls.replay_button.cget('state'),'disabled')
        self.controls.suspend(False);self.controls.replay();self.assertEqual(self.backend.speak.call_count,2)
    def test_error_not_erased(self):
        self.controls.answer_ready('Final');request=self.controls._request_id
        self.controls._handle_event({'type':'error','request_id':request,'text':'No audio device'})
        self.controls._handle_event({'type':'done','request_id':request,'text':'Ready'});self.controls.stop();self.assertEqual(self.controls.status.get(),'No audio device')
    def test_backend_exception_contained(self):
        self.backend.speak.side_effect=RuntimeError('missing runtime');self.controls.answer_ready('Final')
        self.assertIn('missing runtime',self.controls.status.get());self.assertEqual(self.controls.stop_button.cget('state'),'disabled')
    def test_missing_backend(self):
        other=SpeechControls(self.root,backend_factory=Mock(side_effect=ImportError('not installed')))
        self.assertIn('not installed',other.status.get());other.answer_ready('Final');self.assertIn('typed chat remains available',other.status.get());other.close();other.destroy()
    def test_reset_close(self):
        self.controls.answer_ready('Final');self.controls.reset();self.assertEqual(self.controls.answer,'');self.assertEqual(self.controls.replay_button.cget('state'),'disabled')
        self.controls.close();self.controls.close();self.backend.close.assert_called_once()
    def test_500_pixel_layout(self):
        self.root.deiconify();self.root.geometry('500x160');self.root.update_idletasks()
        for widget in (self.controls.speak_replies,self.controls.replay_button,self.controls.stop_button):self.assertLessEqual(widget.winfo_x()+widget.winfo_width(),500)
    def test_bounded_poll(self):
        self.controls.answer_ready('Final');request=self.controls._request_id
        for _ in range(150):self.backend.events.put({'type':'status','request_id':request,'text':'Working'})
        self.controls._poll();self.assertEqual(self.backend.events.qsize(),50)
if __name__=='__main__':unittest.main()
