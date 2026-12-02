import queue,tkinter as tk,unittest
from unittest.mock import Mock
from desktop_voice_input import MicrophoneControls
class Backend:
    def __init__(self):
        self.events=queue.Queue();self.token=0
        self.start=Mock(side_effect=self._start);self.finish=Mock();self.cancel=Mock();self.close=Mock()
    def _start(self):self.token+=1;return self.token
class MicrophoneControlsTests(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk();self.root.withdraw();self.backend=Backend();self.transcript=Mock();self.before=Mock();self.active=Mock()
        self.controls=MicrophoneControls(self.root,self.transcript,before_recording=self.before,on_active=self.active,backend=self.backend);self.controls.pack(fill='x')
    def tearDown(self):self.controls.close();self.root.destroy()
    def event(self,kind,**kwargs):self.controls._handle_event(dict(type=kind,token=self.controls._token,**kwargs))
    def test_start_stops_speech_first(self):
        order=[];self.before.side_effect=lambda:order.append('stop');self.backend.start.side_effect=lambda:order.append('mic') or 1
        self.controls.toggle();self.assertEqual(order,['stop','mic']);self.assertTrue(self.controls.active);self.active.assert_called_with(True)
    def test_finish_review_without_send(self):
        self.controls.toggle();self.event('input_status',state='listening',text='Listening');self.assertEqual(self.controls.talk_button.cget('text'),'Finish recording')
        self.controls.toggle();self.backend.finish.assert_called_once();self.assertEqual(self.controls.talk_button.cget('state'),'disabled')
        self.event('transcript',text='What did I decide?');self.transcript.assert_called_once_with('What did I decide?');self.assertFalse(self.controls.active)
        self.event('input_status',state='ready',text='Ready');self.assertIn('review',self.controls.status.get());self.active.assert_called_with(False)
    def test_loading_click_cancels(self):
        self.controls.toggle();self.controls.toggle();self.backend.cancel.assert_called_once();self.backend.finish.assert_not_called();self.assertFalse(self.controls.active)
    def test_cancel_rejects_late_transcript(self):
        self.controls.toggle();token=self.controls._token;self.controls.cancel()
        self.controls._handle_event(dict(type='transcript',token=token,text='old'));self.transcript.assert_not_called()
    def test_old_token_ignored(self):
        self.controls.toggle();old=self.controls._token;self.controls.cancel();self.controls.toggle()
        self.controls._handle_event(dict(type='input_error',token=old,text='old error'));self.assertIn('Preparing',self.controls.status.get())
    def test_error_survives_ready(self):
        self.controls.toggle();token=self.controls._token;self.event('input_error',text='Permission denied');self.backend.cancel.assert_called_once()
        self.controls._handle_event(dict(type='input_status',token=token,state='ready',text='Ready'));self.assertEqual(self.controls.status.get(),'Permission denied');self.assertFalse(self.controls.active)
    def test_generation_disables_cancels(self):
        self.controls.toggle();self.controls.set_busy(True);self.backend.cancel.assert_called_once();self.controls.toggle()
        self.assertEqual(self.backend.start.call_count,1);self.assertEqual(self.controls.talk_button.cget('state'),'disabled')
        self.controls.set_busy(False);self.assertEqual(self.controls.talk_button.cget('state'),'normal')
    def test_start_failure_releases(self):
        self.backend.start.side_effect=RuntimeError('no input device');self.controls.toggle()
        self.assertIn('no input device',self.controls.status.get());self.active.assert_called_with(False);self.assertFalse(self.controls.active)
    def test_finish_failure_cancels(self):
        self.controls.toggle();self.event('input_status',state='listening',text='Listening');self.backend.finish.side_effect=RuntimeError('broken pipe')
        self.controls.toggle();self.backend.cancel.assert_called_once();self.assertIn('broken pipe',self.controls.status.get())
    def test_empty_transcript_preserves_draft(self):
        self.controls.toggle();self.event('transcript',text='  ');self.transcript.assert_not_called();self.assertIn('No speech',self.controls.status.get())
    def test_close_idempotent(self):
        self.controls.toggle();self.controls.close();self.controls.close();self.backend.close.assert_called_once();self.active.assert_called_with(False)
    def test_bounded_poll(self):
        self.controls.toggle();token=self.controls._token
        for _ in range(150):self.backend.events.put(dict(type='input_status',token=token,state='listening',text='Listening'))
        self.controls._poll();self.assertEqual(self.backend.events.qsize(),50)
    def test_missing_backend(self):
        other=MicrophoneControls(self.root,self.transcript,backend_factory=Mock(side_effect=ImportError('runtime missing')))
        self.assertIn('runtime missing',other.status.get());self.assertEqual(other.talk_button.cget('state'),'disabled');other.close();other.destroy()
    def test_500_pixel_layout(self):
        self.root.deiconify();self.root.geometry('500x160');self.root.update_idletasks()
        for widget in (self.controls.talk_button,self.controls.cancel_button):self.assertLessEqual(widget.winfo_x()+widget.winfo_width(),500)
if __name__=='__main__':unittest.main()
