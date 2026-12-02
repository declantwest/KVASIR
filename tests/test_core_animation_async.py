import threading,time,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
import tkinter as tk
from PIL import Image
from desktop_core_animation import FrameLoader,ASSETS
from desktop_command_center import CoreCanvas

def wait_for(fn,timeout=2):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        value=fn()
        if value:return value
        time.sleep(.003)
    raise AssertionError('worker timeout')
class LoaderTests(unittest.TestCase):
    def test_latest_request_coalesces(self):
        loader=FrameLoader();entered=threading.Event();release=threading.Event();loads=[]
        def load(index,size):
            loads.append((index,size))
            if index==0:entered.set();release.wait(2)
            return Image.new('RGB',(size,size))
        loader._load=load
        try:
            loader.request(0,96);self.assertTrue(entered.wait(1))
            for index in range(1,10):loader.request(index,128)
            self.assertEqual(loader._pending,(9,128));release.set()
            result=wait_for(loader.poll)
            if result[:2]!=(9,128):result=wait_for(loader.poll)
            self.assertEqual(result[:2],(9,128));self.assertEqual(loads,[(0,96),(9,128)])
        finally:release.set();loader.close();loader._thread.join(1)
    def test_close_discards_inflight_work(self):
        loader=FrameLoader();entered=threading.Event();release=threading.Event()
        def load(index,size):entered.set();release.wait(2);return Image.new('RGB',(size,size))
        loader._load=load
        try:
            loader.request(1,96);self.assertTrue(entered.wait(1));loader.close();loader.request(2,128);release.set();loader._thread.join(1)
            self.assertFalse(loader._thread.is_alive());self.assertIsNone(loader.poll());self.assertIsNone(loader._pending)
        finally:release.set();loader.close()
    def test_worker_thread_and_bounded_cache(self):
        calls=[];main=threading.get_ident()
        def fallback(*args):calls.append(threading.get_ident());return Image.new('RGB',(96,96))
        loader=FrameLoader(assets=ASSETS/'missing-fixture',fallback=fallback)
        try:
            for index in range(20):
                loader.request(index,96);self.assertEqual(wait_for(loader.poll)[:2],(index,96))
            self.assertTrue(all(identity!=main for identity in calls));self.assertEqual(len(calls),20);self.assertLessEqual(len(loader._cache),16)
        finally:loader.close();loader._thread.join(1)
class CanvasTests(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk();self.root.withdraw();self.loader=SimpleNamespace(poll=Mock(return_value=None),request=Mock(),close=Mock())
        self.panel=SimpleNamespace(speech_controls=SimpleNamespace(speaking=False,_active=False),microphone_controls=SimpleNamespace(active=False,_state='ready'),busy=False)
        with patch('desktop_core_animation.FrameLoader',return_value=self.loader):self.core=CoreCanvas(self.root,self.panel)
        self.patches=[patch.object(self.core,'winfo_ismapped',return_value=True),patch.object(self.core,'winfo_width',return_value=700),patch.object(self.core,'winfo_height',return_value=600)]
        for p in self.patches:p.start()
    def tearDown(self):
        self.core.close()
        for p in reversed(self.patches):p.stop()
        self.root.destroy()
    def animate(self):
        if self.core._after:self.core.after_cancel(self.core._after)
        self.core._after=None;self.core._animate()
    def test_stale_size_and_main_thread_upload(self):
        from desktop_command_center import ImageTk
        photo=ImageTk.PhotoImage;threads=[];main=threading.get_ident();items=self.core.find_all()
        def upload(*args,**kwargs):threads.append(threading.get_ident());return photo(*args,**kwargs)
        size=round(min(700*1.05,600*.82)/16)*16
        with patch('desktop_command_center.ImageTk.PhotoImage',side_effect=upload):
            self.loader.poll.return_value=(1,96,Image.new('RGB',(96,96)));self.animate();self.assertEqual(threads,[])
            self.loader.poll.return_value=(2,size,Image.new('RGB',(size,size)));self.animate();self.assertEqual(threads,[main]);self.assertEqual(self.core._display_key,(2,size));self.assertEqual(self.core.find_all(),items)
    def test_stall_keeps_heartbeat_and_speech_state_responsive(self):
        ticks=[];frames=[];end=time.monotonic()+.35
        self.loader.poll.side_effect=lambda:(frames.append(time.monotonic()),None)[1]
        def beat():
            ticks.append(time.monotonic())
            if time.monotonic()<end:self.root.after(10,beat)
        with patch('desktop_command_center.render_core',side_effect=AssertionError('mesh on Tk')):
            self.root.after(0,beat)
            while time.monotonic()<end:self.root.update();time.sleep(.001)
            self.assertGreater(len(ticks),15);self.assertGreater(len(frames),5);self.assertLess(max(b-a for a,b in zip(ticks,ticks[1:])),.1)
            self.panel.speech_controls.speaking=True;self.animate();self.assertEqual(self.core.state,'SPEAKING')
            self.panel.speech_controls.speaking=False;self.animate();self.assertEqual(self.core.state,'READY')
        self.assertIsNone(self.core._photo)
    def test_close_prevents_upload(self):
        self.core.close();self.loader.poll.reset_mock();self.core._animate();self.loader.poll.assert_not_called();self.loader.close.assert_called_once();self.assertIsNone(self.core._after)
if __name__=='__main__':unittest.main()
