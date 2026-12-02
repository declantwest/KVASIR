import unittest,tkinter as tk
from tkinter import ttk
from desktop_widgets import PillButton
class DropdownFocusTests(unittest.TestCase):
 def test_button_redraw_while_internal_combobox_has_focus(self):
  root=tk.Tk();root.withdraw()
  try:
   combo=ttk.Combobox(root,values=['one','two']);combo.pack()
   button=PillButton(root,text='Ask');button.pack();root.update_idletasks()
   pop=root.tk.call('ttk::combobox::PopdownWindow',str(combo))
   root.tk.call('focus',str(pop)+'.f.l')
   # Tkinter cannot map the internal popdown into Python widgets.
   button.focus_get=lambda: (_ for _ in ()).throw(KeyError('popdown'))
   button.configure(state='normal');button._paint()
  finally:root.destroy()
