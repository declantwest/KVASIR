"""Regression checks for clipped pairing controls at large display scaling."""
import tkinter as tk
import gc
import unittest
from unittest.mock import patch,MagicMock
from desktop_browser import open_browser
class BrowserDialogTests(unittest.TestCase):
    def check_scale(self,scale):
        root=tk.Tk();root.withdraw();root.tk.call('tk','scaling',scale)
        root.option_add('*Font','{Segoe UI} 30')
        bridge=MagicMock();bridge.status.return_value=dict(port=43127,paired=False,calendar_url=None,last_browser_contact=None)
        bridge.code.return_value='fixture-code'
        try:
            with patch('ai_data_memory.chrome_bridge.get_chrome_bridge',return_value=bridge), patch('ai_data_memory.browser_capture.list_captures',return_value=[]):
                win=open_browser(root);win.transient('');win.geometry('540x450');win.deiconify();root.update()
                button=win.pair_button
                self.assertGreater(button.winfo_height(),10)
                self.assertGreaterEqual(button.winfo_rooty(),win.winfo_rooty())
                self.assertLessEqual(button.winfo_rooty()+button.winfo_height(),win.winfo_rooty()+win.winfo_height())
                self.assertLessEqual(button.winfo_rootx()+button.winfo_width(),win.winfo_rootx()+win.winfo_width())
                button.invoke();root.update_idletasks();bridge.code.assert_called_once()
                canvas=win.browser_canvas
                self.assertGreater(canvas.bbox('all')[3],canvas.winfo_height())
                canvas.yview_moveto(1);root.update_idletasks()
                self.assertGreater(canvas.yview()[0],0)
        finally:root.destroy();gc.collect()
    def test_normal_scaling(self):self.check_scale(1.33)
    def test_large_scaling(self):self.check_scale(3.0)
if __name__=='__main__':unittest.main()
