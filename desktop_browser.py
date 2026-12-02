"""General Chrome pairing, diagnostics and deliberate saved-page selection."""
import queue,threading,time,tkinter as tk
from tkinter import messagebox
from ai_data_memory.models import ROOT
BG='#142329';FG='#f0e9dc';MUTED='#b7c8cc';SURFACE='#233940';BODY=('Segoe UI',10)
def connection_text(status):
    capture=status.get('last_successful_capture') or {}
    if not isinstance(capture,dict):capture={}
    lines=['Connector: '+str(status.get('connector_name') or 'KVASIR Browser Connector')+' | App '+str(status.get('app_version') or 'unknown')+' | Extension '+str(status.get('extension_version') or 'not verified')+' | Protocol '+str(status.get('protocol_version') or 'not verified'),'Instance: '+str(status.get('instance_id') or 'not verified'),'Local bridge: '+('running' if status.get('running') else 'unavailable')+' · 127.0.0.1:'+str(status.get('port',43128)),'Chrome paired: '+('yes' if status.get('paired') else 'no'),'Extension responding: '+('yes' if status.get('extension_responding') else 'not recently'),'Last browser contact: '+str(status.get('last_browser_contact') or 'none'),'Last successful capture: '+str(capture.get('captured_at') or 'none')]
    for key,label in [('title','Page'),('url','URL'),('source_version_id','Saved revision')]:
        if capture.get(key):lines.append(label+': '+str(capture[key]))
    if status.get('last_error'):lines.append('Last issue: '+str(status['last_error']))
    for stage,details in (status.get('connection_stages') or {}).items():lines.append(stage.replace('_',' ')+': '+str(details))
    lines.extend(str(item) for item in status.get('recovery',[]) if item)
    return '\n'.join(lines)
def open_browser(parent,database_path=None,on_capture=None):
    from ai_data_memory.chrome_bridge import get_chrome_bridge
    win=tk.Toplevel(parent);win.title('KVASIR · Browser connection');win.configure(bg=BG)
    height=max(450,min(720,win.winfo_screenheight()-110));width=max(540,min(780,win.winfo_screenwidth()-80))
    win.geometry(str(width)+'x'+str(height));win.minsize(500,min(450,height));win.resizable(True,True);win.transient(parent.winfo_toplevel())
    text=tk.StringVar(master=win,value='Checking the local browser bridge…');code=tk.StringVar(master=win);action=tk.StringVar(master=win,value='');code_info=tk.StringVar(master=win,value='Generate a KV2 code for this app instance.')
    pending=queue.Queue();state={'closed':False,'serial':0,'busy':False,'captures':[],'poll':None}
    footer=tk.Frame(win,bg=BG);footer.pack(side='bottom',fill='x',padx=16,pady=(8,14))
    tk.Label(footer,text='Pairing code (expires after five minutes)',font=BODY,bg=BG,fg=MUTED,anchor='w').pack(fill='x')
    entry=tk.Entry(footer,textvariable=code,state='readonly',font=('Consolas',10),readonlybackground=SURFACE,fg=FG,relief='flat');entry.pack(fill='x',pady=(5,8),ipady=5)
    tk.Label(footer,textvariable=code_info,font=BODY,bg=BG,fg=MUTED,anchor='w').pack(fill='x')
    def bridge():return get_chrome_bridge(database_path)
    def button(owner,label,command):
        return tk.Button(owner,text=label,command=command,font=BODY,bg=SURFACE,fg=FG,activebackground='#36505a',activeforeground=FG,relief='flat',padx=8,pady=6)
    def start(kind):
        if state['closed'] or state['busy']:return
        state['serial']+=1;serial=state['serial'];state['busy']=True;test_button.configure(state='disabled');refresh_button.configure(state='disabled')
        action.set('Testing extension response (up to 35 seconds)…' if kind=='test' else 'Refreshing connection and saved pages…')
        def work():
            try:
                local=bridge()
                if kind=='test':result=local.test_connection(timeout=35)
                elif kind=='reset':local.reset_pairing();result=dict(local.status(),reset=True)
                else:
                    result=local.status()
                    from ai_data_memory.browser_capture import list_captures
                    try:result=dict(result,captures=list_captures(database_path=database_path,limit=20))
                    except Exception as exc:result=dict(result,capture_list_error=str(exc))
                pending.put((serial,kind,result,None))
            except Exception as exc:pending.put((serial,kind,None,str(exc)))
        threading.Thread(target=work,daemon=True,name='KVASIR Chrome diagnostics').start()
    def refresh():start('refresh')
    def generate():
        try:code.set(bridge().code());state['bridge_ready']=True;action.set('Paste this KV2 code into KVASIR Browser Connector. Repeated Generate clicks keep the same valid code.')
        except Exception as exc:messagebox.showerror('Browser connection',str(exc),parent=win)
    def replace_code():
        try:
            code.set(bridge().code(replace=True));state['bridge_ready']=True;action.set('Code explicitly replaced. Earlier copied codes no longer work; copy this new code.')
        except Exception as exc:messagebox.showerror('Browser connection',str(exc),parent=win)
    def reset_pairing():
        if messagebox.askyesno('Reset browser pairing','Reset only browser credentials? Saved memory, projects, tasks and page captures will remain.',parent=win):start('reset')
    def copy():
        if code.get():win.clipboard_clear();win.clipboard_append(code.get())
    pair_button=button(footer,'Generate pairing code',generate);pair_button.pack(fill='x')
    row=tk.Frame(footer,bg=BG);row.pack(fill='x',pady=(6,0))
    for col in range(3):row.columnconfigure(col,weight=1)
    button(row,'Copy code',copy).grid(row=0,column=0,sticky='ew',padx=(0,3))
    refresh_button=button(row,'Refresh status',refresh);refresh_button.grid(row=0,column=1,sticky='ew',padx=3)
    test_button=button(row,'Test connection',lambda:start('test'));test_button.grid(row=0,column=2,sticky='ew',padx=(3,0))
    repair=tk.Frame(footer,bg=BG);repair.pack(fill='x',pady=(6,0))
    for col in range(3):repair.columnconfigure(col,weight=1)
    replace_button=button(repair,'Replace code',replace_code);replace_button.grid(row=0,column=0,sticky='ew',padx=(0,3))
    button(repair,'Reconnect',lambda:start('test')).grid(row=0,column=1,sticky='ew',padx=3)
    reset_button=button(repair,'Reset browser pairing',reset_pairing);reset_button.grid(row=0,column=2,sticky='ew',padx=(3,0))
    viewport=tk.Frame(win,bg=BG);viewport.pack(fill='both',expand=True,padx=12,pady=(12,0));scrollbar=tk.Scrollbar(viewport,orient='vertical');scrollbar.pack(side='right',fill='y')
    canvas=tk.Canvas(viewport,bg=BG,highlightthickness=0,yscrollcommand=scrollbar.set);canvas.pack(side='left',fill='both',expand=True);scrollbar.configure(command=canvas.yview)
    body=tk.Frame(canvas,bg=BG);item=canvas.create_window((0,0),window=body,anchor='nw');labels=[]
    def label(value=None,variable=None,heading=False):
        widget=tk.Label(body,text=value,textvariable=variable,font=('Segoe UI',14,'bold') if heading else BODY,bg=BG,fg=FG,anchor='w',justify='left',wraplength=width-65)
        widget.pack(fill='x',padx=8,pady=(8,10));labels.append(widget);return widget
    label('General Chrome connection',heading=True)
    label('Read a page or selected text deliberately from the KVASIR Browser Connector popup. The connector does not collect background tabs or browsing history. Your browser keeps your website logins.')
    label(variable=text);label(variable=action)
    label('Install the general extension:\n1. In Chrome, open Extensions → Manage Extensions. If permitted, enable Developer mode and choose Load unpacked.\n2. Select the folder below.\n3. Generate a code here and paste it into KVASIR Browser Connector.\n4. Open a webpage and invoke the connector to choose Read this page, Save selected text, or Ask about this page.')
    folder=tk.Entry(body,font=('Consolas',10),readonlybackground=SURFACE,fg=FG,relief='flat');folder.insert(0,str(ROOT/'browser-extension/kvasir'));folder.configure(state='readonly');folder.pack(fill='x',padx=8,pady=8,ipady=5)
    label('Recovery:\n• Extension unavailable: open Chrome, enable KVASIR Browser Connector and reopen its popup. Re-pair if needed.\n• Missing page permission: invoke the extension on the intended webpage again. Restricted Chrome pages cannot be captured.\n• Login expired: sign in to the website yourself, verify the page, and capture again. A login page is not the protected content.\n• Timeout: confirm KVASIR is running, reopen the connector popup, then retry Test connection.\nA connection test checks the extension only; it does not establish access to every website.')
    label('Use KVASIR Browser Connector. A popup asking for a calendar is the older TimeTree reader; disable it in Chrome if you no longer need it. The general connector does not use its pairing codes.')
    label('Recent saved pages',heading=True)
    captures=tk.Listbox(body,height=5,font=BODY,bg=SURFACE,fg=FG,selectmode='browse',exportselection=False,activestyle='dotbox');captures.pack(fill='x',padx=8,pady=5)
    def use_capture():
        selected=captures.curselection()
        if not selected or on_capture is None:return
        record=state['captures'][selected[0]]
        try:on_capture(record)
        except Exception as exc:messagebox.showerror('Saved browser page',str(exc),parent=win)
    open_button=button(body,'Use selected saved page',use_capture);open_button.pack(fill='x',padx=8,pady=5)
    if on_capture is None:open_button.configure(state='disabled')
    label('Saved pages are point-in-time observations. Open a saved page to inspect its capture time, original text, coverage warnings and exact revision. Refresh status to see new captures.')
    def poll():
        if state['closed']:return
        try:
            while True:
                serial,kind,result,error=pending.get_nowait()
                if serial!=state['serial']:continue
                state['busy']=False;test_button.configure(state='normal');refresh_button.configure(state='normal')
                if error:text.set('Browser connection unavailable: '+error);action.set('Open KVASIR and retry. If another instance owns the bridge, use that instance.');continue
                text.set(connection_text(result));state['bridge_ready']=True
                if kind=='reset':code.set('');code_info.set('Pairing reset. Generate a new code; saved evidence is preserved.')
                if kind=='test':action.set('Connection verified in '+str(result.get('response_seconds',0))+' seconds.' if result.get('ok') else 'Connection not verified. '+str(result.get('error') or 'Check the recovery instructions below.'))
                elif kind=='reset':action.set('Browser pairing reset. Memory and captures are preserved; clear old credentials in the extension if needed.')
                else:
                    action.set('Saved page list unavailable: '+result['capture_list_error'] if result.get('capture_list_error') else 'Connection status refreshed.')
                    state['captures']=result.get('captures',[]);captures.delete(0,'end')
                    for record in state['captures']:captures.insert('end',str(record.get('captured_at',''))+' · '+str(record.get('title') or record.get('url') or 'Saved page'))
        except queue.Empty:pass
        if state.get('bridge_ready') and time.monotonic()>=state.get('next_status',0):
            state['next_status']=time.monotonic()+1
            try:
                local=bridge();snapshot=local.status()
                if isinstance(snapshot,dict):text.set(connection_text(snapshot))
                details=local.pairing_code_status()
                if isinstance(details,dict):
                    remaining=details.get('remaining_seconds',0);code_info.set('Code '+str(details.get('state','unknown'))+' | '+str(remaining//60)+':'+str(remaining%60).zfill(2)+' remaining. Use Replace code only when needed.')
            except Exception as exc:code_info.set('Could not refresh code state: '+str(exc))
        state['poll']=win.after(100,poll)
    def close(event=None):
        if event is not None and event.widget is not win:return
        if state['closed']:return
        state['closed']=True;state['serial']+=1
        if state['poll'] is not None:
            try:win.after_cancel(state['poll'])
            except tk.TclError:pass
        if event is None:win.destroy()
    def resize(event):
        canvas.itemconfigure(item,width=event.width)
        for widget in labels:widget.configure(wraplength=max(160,event.width-20))
    canvas.bind('<Configure>',resize);body.bind('<Configure>',lambda event:canvas.configure(scrollregion=canvas.bbox('all')));win.bind('<MouseWheel>',lambda event:canvas.yview_scroll(-1 if event.delta>0 else 1,'units'))
    win.protocol('WM_DELETE_WINDOW',close);win.bind('<Destroy>',close,add='+')
    win.browser_canvas=canvas;win.pair_button=pair_button;win.test_button=test_button;win.browser_status=text;win.browser_action=action;win.browser_refresh=refresh;win.browser_state=state;win.browser_events=pending;win.browser_poll=poll;win.browser_close=close;win.replace_button=replace_button;win.reset_button=reset_button;win.browser_code_info=code_info
    poll();refresh();return win
