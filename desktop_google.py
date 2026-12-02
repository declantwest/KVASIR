"""Google setup controls; sign-in stays in the user's browser."""
import queue,threading,tkinter as tk
from tkinter import filedialog,messagebox,ttk
def open_google(parent):
    from ai_data_memory.google_connection import status,configure,authorize
    win=tk.Toplevel(parent);win.title('KVASIR · Google connection');win.geometry('580x430')
    win.transient(parent.winfo_toplevel())
    text=tk.StringVar();events=queue.Queue();cancel=threading.Event();busy=[False]
    ttk.Label(win,text='Gmail + primary Google Calendar',font=('Segoe UI',15,'bold')).pack(anchor='w',padx=18,pady=18)
    ttk.Label(win,text='Read-only access. Reports refresh when requested.\nCreate a Google Desktop OAuth client with Gmail and Calendar APIs enabled,\nthen choose its downloaded JSON file. Credentials stay protected locally.',justify='left',wraplength=540).pack(anchor='w',padx=18)
    ttk.Label(win,textvariable=text,wraplength=530,justify='left').pack(fill='x',padx=18,pady=18)
    def refresh():
        try:
            s=status();text.set('Account: '+s.get('account','not signed in')+'\nClient configured: '+str(s['configured'])+'\nAuthorized: '+str(s['authorized'])+'\nLast refresh: '+s.get('last_refresh','none'))
        except Exception:text.set('Could not read local Google setup status.')
    def choose():
        if busy[0]:return
        path=filedialog.askopenfilename(parent=win,title='Choose Google Desktop OAuth client JSON',filetypes=[('JSON','*.json')])
        if path:
            try:configure(path);refresh()
            except Exception as exc:messagebox.showerror('Google setup',str(exc),parent=win)
    def login():
        if busy[0]:return
        busy[0]=True;cancel.clear();text.set('Complete Google sign-in and approve Gmail and Calendar read access in your browser.')
        choose_button.configure(state='disabled');login_button.configure(state='disabled')
        def work():
            try:events.put(('done',authorize(cancel)))
            except Exception as exc:events.put(('error',str(exc)))
        threading.Thread(target=work,daemon=True,name='KVASIR Google sign-in').start()
    def poll():
        try:
            kind,value=events.get_nowait();busy[0]=False
            choose_button.configure(state='normal');login_button.configure(state='normal')
            if kind=='error':text.set(value)
            else:refresh()
        except queue.Empty:pass
        if win.winfo_exists():win.after(100,poll)
    buttons=ttk.Frame(win);buttons.pack(fill='x',padx=18,pady=8)
    choose_button=ttk.Button(buttons,text='Choose OAuth JSON',command=choose);choose_button.pack(side='left')
    login_button=ttk.Button(buttons,text='Sign in with Google',command=login);login_button.pack(side='left',padx=8)
    ttk.Button(buttons,text='Stop sign-in',command=cancel.set).pack(side='left')
    ttk.Label(win,text='After signing in, ask:\n/google report What do I need to do this week?\n/google report Summarize emails about ENGR\n/google status\n\nUse All projects for account reports. Date filters set the calendar window;\nmail includes the preceding 30 days for context.',justify='left',wraplength=530).pack(anchor='w',padx=18,pady=14)
    def close():cancel.set();win.destroy()
    win.protocol('WM_DELETE_WINDOW',close);refresh();poll()
