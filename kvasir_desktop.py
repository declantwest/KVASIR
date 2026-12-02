"""Native Windows memory explorer with optional local conversational answers."""
from pathlib import Path
import ctypes
import json
import math
import queue
import threading
import traceback
import os
import hashlib
from collections import OrderedDict
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont
from datetime import datetime
from run_explorer import connect, graph, detail, ROOT
from PIL import ImageTk
from orb_renderer import render_orb
from graph_groups import grouped_view, edge_style
from desktop_reader import ReaderMixin
from desktop_ask import AskPanel
from desktop_widgets import RoundedFrame,PillButton,apply_theme
from ai_data_memory.version_history import current_version

BG='#0d1015'
PANEL='#191e25'
FG='#f1f4f8'
MUTED='#aab4c1'
COLORS={'project':'#b5dff4','knowledge':'#b68aff','chat':'#88acc9'}
ORB_CACHE_LIMIT=96
ORB_RADIUS_STEP=4

def enable_dpi_awareness():
    """Request native resolution before Tk creates any windows."""
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return 'per-monitor-v2'
    except (AttributeError,OSError): pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return 'per-monitor'
    except (AttributeError,OSError):
        ctypes.windll.user32.SetProcessDPIAware()
        return 'system'

def overlaps(box, other, gap=5):
    return not (box[2]+gap<other[0] or box[0]-gap>other[2] or box[3]+gap<other[1] or box[1]-gap>other[3])

def segment_visible(coords,width,height,margin=0):
    """Clip against the viewport, retaining lines with off-screen endpoints."""
    x,y,end_x,end_y=coords
    dx,dy=end_x-x,end_y-y
    low,high=0.,1.
    for p,q in ((-dx,x+margin),(dx,width+margin-x),(-dy,y+margin),(dy,height+margin-y)):
        if p==0:
            if q<0:return False
        else:
            ratio=q/p
            if p<0:low=max(low,ratio)
            else:high=min(high,ratio)
            if low>high:return False
    return True

class App(ReaderMixin):
    def __init__(self, window):
        self.window=window
        window.title('K.V.A.S.I.R')
        self.dpi=ctypes.windll.user32.GetDpiForWindow(window.winfo_id()) or 96
        window.tk.call('tk','scaling',self.dpi/72)
        self.ui_scale=self.dpi/96
        width=min(int(1480*self.ui_scale),int(window.winfo_screenwidth()*.9))
        height=min(int(920*self.ui_scale),int(window.winfo_screenheight()*.86))
        window.geometry(f'{width}x{height}')
        window.minsize(int(900*self.ui_scale),int(580*self.ui_scale))
        window.configure(bg=BG)
        icon_path=str(ROOT/'explorer/kvasir.ico')
        window.iconbitmap(default=icon_path)
        window.iconbitmap(icon_path)
        # Tk's outer Windows wrapper owns the taskbar button. Set both native
        # icon sizes there too, rather than leaving its inherited feather icon.
        window.update_idletasks()
        user32=ctypes.windll.user32
        user32.GetParent.argtypes=[ctypes.c_void_p]
        user32.GetParent.restype=ctypes.c_void_p
        user32.LoadImageW.argtypes=[ctypes.c_void_p,ctypes.c_wchar_p,ctypes.c_uint,ctypes.c_int,ctypes.c_int,ctypes.c_uint]
        user32.LoadImageW.restype=ctypes.c_void_p
        user32.SendMessageW.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_size_t,ctypes.c_ssize_t]
        user32.SendMessageW.restype=ctypes.c_ssize_t
        hwnd=user32.GetParent(window.winfo_id())
        self.native_icons=[]
        for kind,metric in ((0,49),(1,11)):
            size=user32.GetSystemMetrics(metric)
            icon=user32.LoadImageW(None,icon_path,1,size,size,0x10)
            if icon:
                self.native_icons.append(icon)
                user32.SendMessageW(hwnd,0x80,kind,icon)
        self.data={'nodes':[],'edges':[]}
        self.positions={}
        self.orb_images={}
        self.orb_cache=OrderedDict()
        self.canvas_items={}
        self.selected=None
        self.group_path=[]
        self.scale=1
        self.pan=[0,0]
        self.drag=None
        self.messages=queue.Queue()
        self.closed=threading.Event()
        self.loading=False
        self.revision=None
        self.detail_token=0
        self.search_token=0
        self.search_after=None
        self.draw_after=None
        self.labels_simplified=False
        self.label_idle_after=None
        self.search_status=''
        self.match_node_ids=set()
        self.text_size=12
        self.label_font=tkfont.Font(family='Trebuchet MS',size=10)
        self.label_bold=tkfont.Font(family='Trebuchet MS',size=10,weight='bold')
        style=ttk.Style()
        style.theme_use('clam')
        style.configure('.',background=PANEL,foreground=FG,font=('Trebuchet MS',11))
        style.configure('TButton',padding=8,background='#252c36',borderwidth=0)
        style.map('TButton',background=[('active','#49355e')])
        style.configure('TCombobox',fieldbackground='#252c36',background='#252c36',foreground=FG)
        style.map('TCombobox',fieldbackground=[('readonly','#252c36')],foreground=[('readonly',FG)])
        from desktop_results import SearchResults
        self.active_passage=None
        self.search_worker_running=False
        self.pending_search=None
        style.configure('TNotebook',background=BG,borderwidth=0)
        style.configure('TNotebook.Tab',padding=(16,8),background='#252c36',foreground=FG)
        style.map('TNotebook.Tab',background=[('selected','#49355e')])
        apply_theme(style)
        top=tk.Frame(window,bg=BG,padx=24,pady=14)
        top.pack(fill='x')
        brand=tk.Frame(top,bg=BG)
        brand.pack(fill='x',pady=(0,14))
        sigil=tk.Canvas(brand,width=34,height=38,bg=BG,highlightthickness=0)
        sigil.pack(side='left',padx=(0,12))
        sigil.create_line(9,4,9,34,fill='#b68aff',width=2)
        sigil.create_line(9,19,26,4,fill='#b68aff',width=2)
        sigil.create_line(9,19,26,34,fill='#b68aff',width=2)
        sigil.create_line(18,11,28,20,18,29,fill='#b5dff4',width=1)

        tk.Label(brand,text='KVASIR',font=('Bahnschrift',24,'bold'),bg=BG,fg='#f1f4f8').pack(side='left',padx=(0,20))
        tk.Label(brand,text='THE MEMORY ARCHIVE  ·  '+current_version(),font=('Trebuchet MS',9,'bold'),bg=BG,fg='#aab4c1').pack(side='left')
        PillButton(brand,text='A+',command=lambda:self.change_text(1)).pack(side='right',padx=(4,0))
        PillButton(brand,text='A−',command=lambda:self.change_text(-1)).pack(side='right')
        controls=tk.Frame(top,bg=BG)
        controls.pack(fill='x')
        self.query=tk.StringVar()
        self.search_controls=controls
        search_shell=RoundedFrame(controls,fill='#252c36',padding=8,radius=5)
        search_shell.pack(side='left',fill='x',expand=True,padx=(0,10))
        self.search_entry=search=tk.Entry(search_shell.body,textvariable=self.query,bg='#252c36',fg=FG,insertbackground=FG,relief='flat',bd=0,font=('Trebuchet MS',12),width=24,highlightthickness=0)
        search.pack(fill='x',expand=True,ipady=5,padx=4)
        self.search_placeholder=tk.Label(search_shell.body,text='Find a thought, a project, a conversation...',bg='#252c36',fg=MUTED,font=('Trebuchet MS',12),cursor='xterm')
        self.search_placeholder.bind('<Button-1>',lambda e:search.focus_set())
        def search_placeholder(*_):
            if self.query.get() or self.window.focus_get()==search:self.search_placeholder.place_forget()
            else:self.search_placeholder.place(in_=search,x=4,rely=.5,anchor='w')
        search.bind('<FocusIn>',search_placeholder)
        search.bind('<FocusOut>',lambda e:window.after_idle(search_placeholder))
        self.query.trace_add('write',search_placeholder)
        window.after_idle(search_placeholder)
        search.bind('<Return>',self.submit_search)
        PillButton(controls,text='Search',command=self.submit_search,primary=True).pack(side='left',padx=(0,8))
        PillButton(controls,text='Clear',command=self.clear_search).pack(side='left')
        self.search_hint=tk.Label(top,text='Search your archive                                      Ctrl+F to jump here',bg=BG,fg=MUTED,anchor='w',font=('Trebuchet MS',10))
        self.search_hint.pack(fill='x',pady=(5,10))
        filters=tk.Frame(top,bg=BG)
        self.filter_controls=filters
        filters.pack(fill='x')
        tk.Label(filters,text='Project',bg=BG,fg=MUTED).pack(side='left',padx=(0,6))
        self.project=tk.StringVar(value='All projects')
        self.project_box=ttk.Combobox(filters,textvariable=self.project,state='readonly',width=22,values=['All projects'])
        self.project_box.pack(side='left',padx=(0,14))
        tk.Label(filters,text='Type',bg=BG,fg=MUTED).pack(side='left',padx=(0,6))
        self.mode=tk.StringVar(value='All memories')
        ttk.Combobox(filters,textvariable=self.mode,state='readonly',width=20,values=['Saved knowledge','Chats','All memories']).pack(side='left')
        dates=tk.Frame(top,bg=BG)
        self.advanced_open=False
        def toggle_advanced():
            self.advanced_open=not self.advanced_open
            if self.advanced_open:dates.pack(fill='x',pady=(10,0))
            else:dates.pack_forget()
            self.advanced_button.configure(text='Dates & search settings  -' if self.advanced_open else 'Dates & search settings  +')
        self.advanced_button=PillButton(filters,text='Dates & search settings  +',command=toggle_advanced,font=('Trebuchet MS',9))
        self.advanced_button.pack(side='right')
        self.date_from=tk.StringVar()
        self.date_to=tk.StringVar()
        for label,var in [('From',self.date_from),('To',self.date_to)]:
            tk.Label(dates,text=label,bg=BG,fg=MUTED).pack(side='left',padx=(0,6))
            entry=tk.Entry(dates,textvariable=var,bg='#252c36',fg=FG,insertbackground=FG,relief='flat',width=12,font=('Trebuchet MS',11))
            entry.pack(side='left',ipady=5,padx=(0,10))
            entry.bind('<Return>',self.submit_search)
        tk.Label(dates,text='YYYY-MM-DD',bg=BG,fg=MUTED,font=('Trebuchet MS',9)).pack(side='left')
        self.retrieval=tk.StringVar(value='Automatic')
        ttk.Combobox(dates,textvariable=self.retrieval,state='readonly',width=12,values=['Automatic','Combined','Keyword','Vector']).pack(side='right')
        tk.Label(dates,text='Search mode',bg=BG,fg=MUTED,font=('Trebuchet MS',9)).pack(side='right',padx=(8,6))
        self.status=tk.StringVar(value='Loading local memories…')
        tk.Frame(window,bg='#35474c',height=1).pack(fill='x',padx=24)
        tk.Label(window,textvariable=self.status,bg=BG,fg=MUTED,anchor='w',padx=24,pady=8,font=('Trebuchet MS',9)).pack(side='bottom',fill='x')
        body=tk.PanedWindow(window,orient='horizontal',bg=BG,sashwidth=6,bd=0)
        body.pack(fill='both',expand=True,padx=24,pady=(12,4))
        left=tk.Frame(body,bg=BG)
        body.add(left,minsize=int(340*self.ui_scale),stretch='always')
        self.search_tabs=ttk.Notebook(left)
        self.search_tabs.pack(fill='both',expand=True)
        self.search_tab=tk.Frame(self.search_tabs,bg=BG)
        self.graph_tab=tk.Frame(self.search_tabs,bg=BG)
        self.search_tabs.add(self.search_tab,text='Archive')
        self.search_tabs.add(self.graph_tab,text='Connections')
        self.ask_panel=AskPanel(self.search_tabs,self)
        self.search_tabs.add(self.ask_panel,text='Conversation')
        self.search_tabs.bind('<<NotebookTabChanged>>',self.tab_changed)
        self.results_heading=tk.StringVar(value='Your memories')
        self.result_feedback=tk.StringVar(value='Search above, or select a memory to start reading.')
        tk.Label(self.search_tab,textvariable=self.results_heading,bg=BG,fg=FG,font=('Bahnschrift',20),anchor='w',padx=8,pady=12).pack(fill='x')
        feedback_label=tk.Label(self.search_tab,textvariable=self.result_feedback,bg=BG,fg=MUTED,font=('Trebuchet MS',10),anchor='w',justify='left',wraplength=420,padx=8,pady=4)
        feedback_label.pack(fill='x')
        feedback_label.bind('<Configure>',lambda e:feedback_label.configure(wraplength=max(100,e.width-16)))
        self.search_results=SearchResults(self.search_tab,self.choose)
        self.search_results.pack(fill='both',expand=True,pady=(6,0))
        self.search_results.set_message('Loading memories…')
        tools=tk.Frame(self.graph_tab,bg=BG)
        tools.pack(fill='x',pady=(8,8))
        self.breadcrumb=tk.StringVar(value='Projects')
        ttk.Button(tools,text='Back',command=self.back_group).pack(side='left',padx=(0,6))
        ttk.Button(tools,text='Overview',command=self.overview).pack(side='left',padx=(0,6))
        ttk.Button(tools,text='Fit graph',command=self.fit).pack(side='right')
        ttk.Button(tools,text='Refresh',command=self.refresh).pack(side='right',padx=6)
        tk.Label(self.graph_tab,textvariable=self.breadcrumb,bg=BG,fg=FG,anchor='w').pack(fill='x')
        self.canvas=tk.Canvas(self.graph_tab,bg=BG,highlightthickness=0)
        self.canvas.pack(fill='both',expand=True)
        self.hover_text=tk.StringVar(value='Click to inspect · Drag to move · Scroll to zoom')
        tk.Label(self.graph_tab,textvariable=self.hover_text,bg=BG,fg=FG,anchor='w',pady=6,font=('Trebuchet MS',9)).pack(fill='x')
        self.results=tk.Listbox(self.graph_tab,height=3,bg='#252c36',fg=FG,selectbackground='#49355e',relief='flat',font=('Trebuchet MS',11),activestyle='none',exportselection=False)
        self.results.pack(fill='x',pady=(0,4))
        self.results.bind('<<ListboxSelect>>',self.select_result)
        right_card=RoundedFrame(body,fill=PANEL,padding=22,radius=5,stretch=True)
        body.add(right_card,minsize=int(330*self.ui_scale),width=int(560*self.ui_scale),stretch='always')
        self.content_split=body;self.main_pane=left;self.source_pane=right_card
        self.sources_expanded=False
        self.sources_toggle=tk.Button(left,text='Show sources',command=self.toggle_sources,bg=PANEL,fg=FG,activebackground=PANEL,activeforeground=FG,relief='flat',anchor='w',padx=12,pady=6,font=('Trebuchet MS',9))
        right=right_card.body
        tk.Label(right,text='SOURCE / ORIGINAL RECORD',bg=PANEL,fg='#a9bdc3',font=('Trebuchet MS',9,'bold'),anchor='w').pack(fill='x')
        from desktop_sources import AnswerSources
        self.answer_sources=AnswerSources(right,self.ask_panel.open_source,background=PANEL)
        reader_tools=tk.Frame(right,bg=PANEL)
        self.reader_tools=reader_tools
        reader_tools.pack(fill='x',pady=(8,8))
        self.conversation_button=PillButton(reader_tools,text='Conversation',command=self.view_conversation,state='disabled',background=PANEL)
        self.conversation_button.pack(side='left',padx=(0,6))
        self.passage_button=PillButton(reader_tools,text='Back to passage',command=self.return_to_passage,state='disabled',background=PANEL)
        self.passage_button.pack(side='left')
        text_frame=tk.Frame(right,bg=PANEL)
        text_frame.pack(fill='both',expand=True)
        scroll=ttk.Scrollbar(text_frame)
        scroll.pack(side='right',fill='y')
        self.info=tk.Text(text_frame,bg=PANEL,fg='#e3ecec',insertbackground='#e3ecec',highlightthickness=0,bd=0,wrap='word',relief='flat',font=('Trebuchet MS',12),padx=4,pady=6,spacing1=3,spacing3=7,yscrollcommand=scroll.set)
        self.info.pack(fill='both',expand=True)
        scroll.configure(command=self.info.yview)
        self.info.tag_configure('title',font=('Bahnschrift',22),foreground='#b68aff',spacing3=18)
        self.info.tag_configure('heading',font=('Trebuchet MS',11,'bold'),foreground='#b68aff',spacing1=18,spacing3=6)
        self.info.tag_configure('meta',foreground='#a9bdc3',font=('Trebuchet MS',10),spacing3=7)
        self.write([('Find a memory\n','title'),('Search in your own words, then select a result to read the original passage here.\n\nUse project, type and optional dates to narrow your search.','')])
        self.query.trace_add('write',lambda *_: self.filter(reset=False))
        for v in [self.project,self.mode]: v.trace_add('write',lambda *_: self.overview())
        self.retrieval.trace_add('write',lambda *_: self.filter())
        self.canvas.bind('<Configure>',lambda e:self.request_draw())
        self.canvas.bind('<ButtonPress-1>',self.press)
        self.canvas.bind('<B1-Motion>',self.move)
        self.canvas.bind('<ButtonRelease-1>',self.release)
        self.canvas.bind('<MouseWheel>',self.zoom)
        self.canvas.bind('<Motion>',self.hover)
        window.bind('<Control-f>',self.focus_search)
        window.bind('<Escape>',lambda e:self.clear_search())
        window.protocol('WM_DELETE_WINDOW',self.close)
        window.report_callback_exception=self.callback_error
        from desktop_command_center import install
        install(self,top,brand,filters,dates)
        window.after(80,self.process)
        window.after(150,self.refresh)

    def tab_changed(self,event=None):
        if not hasattr(self,'ask_panel'):return
        asking=self.search_tabs.select()==str(self.ask_panel)
        listing=self.__dict__.get('answer_sources')
        if listing is not None:
            if asking and listing.sources:listing.pack(fill='x',before=self.reader_tools,pady=(8,0))
            else:listing.pack_forget()
        if hasattr(self,'content_split'):
            split=self.content_split
            expanded=self.__dict__.get('sources_expanded',False)
            visible=str(self.source_pane) in tuple(map(str,split.panes()))
            split.configure(orient='vertical' if asking else 'horizontal')
            if asking:
                self.sources_toggle.pack(side='bottom',fill='x',before=self.search_tabs,pady=(6,0))
                count=len(listing.sources) if listing is not None else 0
                self.sources_toggle.configure(text=('Hide sources' if expanded else 'Show sources')+' · '+str(count))
                if not expanded and visible:split.forget(self.source_pane)
                elif expanded and not visible:split.add(self.source_pane,stretch='always')
                split.paneconfigure(self.main_pane,minsize=int(240*self.ui_scale))
                if expanded:split.paneconfigure(self.source_pane,minsize=int(130*self.ui_scale),height=int(210*self.ui_scale))
            else:
                self.sources_toggle.pack_forget()
                if not visible:split.add(self.source_pane,stretch='always')
                split.paneconfigure(self.main_pane,minsize=int(340*self.ui_scale))
                split.paneconfigure(self.source_pane,minsize=int(330*self.ui_scale))
            def position_split():
                if not split.winfo_exists():return
                if (self.search_tabs.select()==str(self.ask_panel))!=asking:return
                if asking and expanded:
                    height=split.winfo_height()
                    split.sash_place(0,0,max(int(240*self.ui_scale),height-int(210*self.ui_scale)))
                elif not asking:
                    split.sash_place(0,max(int(340*self.ui_scale),split.winfo_width()-int(560*self.ui_scale)),0)
            if getattr(self,'_split_after',None):
                try:self.window.after_cancel(self._split_after)
                except tk.TclError:pass
            self._split_after=self.window.after_idle(position_split)
        if asking:
            self.search_controls.pack_forget();self.search_hint.pack_forget()
            if not self.active_passage:
                self.write([('Sources\n','title'),('Select a citation to read its source.',''),('','meta')])
        else:
            self.filter_controls.pack(fill='x')
            self.search_controls.pack(fill='x',before=self.filter_controls)
            self.search_hint.pack(fill='x',pady=(5,10),before=self.filter_controls)
        center=self.__dict__.get('command_center')
        if center is not None:center.navigation_changed(asking)
        if self.search_tabs.select()==str(self.graph_tab):self.window.after_idle(self.fit)

    def toggle_sources(self):
        self.sources_expanded=not self.sources_expanded
        self.tab_changed()

    def reveal_sources(self):
        if self.search_tabs.select()==str(self.ask_panel) and not self.sources_expanded:
            self.sources_expanded=True
            self.tab_changed()

    def focus_search(self,event=None):
        self.search_tabs.select(self.search_tab);self.window.after_idle(self.search_entry.focus_set)
        return 'break'

    def change_text(self,delta):
        self.text_size=max(10,min(20,self.text_size+delta))
        self.info.configure(font=('Trebuchet MS',self.text_size))
        self.results.configure(font=('Trebuchet MS',self.text_size-1))
        self.search_results.configure(font=('Trebuchet MS',self.text_size-1))
        if getattr(self,'ask_panel',None) is not None:self.ask_panel.change_text(self.text_size)
        self.label_font.configure(size=self.text_size-2)
        self.label_bold.configure(size=self.text_size-2)
        self.info.tag_configure('title',font=('Bahnschrift',self.text_size+7,'bold'))
        self.info.tag_configure('heading',font=('Trebuchet MS',self.text_size,'bold'))
        self.draw()

    def callback_error(self,*exc):
        (ROOT/'data/kvasir-desktop-error.log').write_text(''.join(traceback.format_exception(*exc)),encoding='utf-8')
        self.status.set('An error occurred. See data/kvasir-desktop-error.log')

    def write(self,parts):
        self.info.configure(state='normal')
        self.info.delete('1.0','end')
        for text,tag in parts:self.info.insert('end',text,tag)
        self.info.configure(state='disabled')

    def refresh(self):
        if self.loading:return
        self.loading=True
        previous=self.data
        def work():
            try:
                with connect(ROOT/'data/memory.sqlite') as db:
                    payload=graph(db,previous)
                    from types import SimpleNamespace
                    from ai_data_memory.local_search import indexing_status
                    payload['indexing_status']=indexing_status(SimpleNamespace(conn=db,path=ROOT/'data/memory.sqlite'))
                self.messages.put(('graph',payload))
            except Exception:self.messages.put(('error',traceback.format_exc()))
        threading.Thread(target=work,daemon=True).start()

    def process(self):
        try:
            while True:
                kind,payload=self.messages.get_nowait()
                if kind=='graph':
                    self.loading=False
                    changed=self.revision!=payload['revision']
                    self.data=payload
                    if changed:
                        first=self.revision is None
                        self.revision=payload['revision']
                        projects=['All projects']+sorted({n['title'] for n in payload['nodes'] if n['type']=='project'})
                        if tuple(self.project_box.cget('values'))!=tuple(projects):self.project_box.configure(values=projects)
                        self.filter(reset=first,preserve_reader=not first)
                    coverage=payload.get('indexing_status',{}).get('coverage') or {}
                    progress=(f" · {coverage.get('indexed',0)} indexed · {coverage.get('pending',0)+coverage.get('running',0)} pending · {coverage.get('failed',0)} failed" if coverage else ' · keyword memory')
                    self.status.set(self.search_status or f"● Local database connected · {len(payload['nodes'])} memories{progress}")
                    (ROOT/'data/kvasir-desktop-status.json').write_text(json.dumps({'pid':os.getpid(),'title':self.window.title(),'nodes':len(payload['nodes']),'visible_nodes':len(self.nodes),'window_state':self.window.state(),'dpi':self.dpi,'tk_scaling':float(self.window.tk.call('tk','scaling')),'version':'local-answers-2','ask_available':hasattr(self,'ask_panel'),'active_tab':self.search_tabs.tab(self.search_tabs.select(),'text'),'updated':datetime.now().isoformat(),'revision':payload['revision']}),encoding='utf-8')
                    self.window.after(5000,self.refresh)
                elif kind=='detail':
                    token,n,record=payload
                    if token==self.detail_token:self.show_detail(n,record)
                elif kind in ('search','search_error'):
                    token,value=payload
                    self.search_worker_running=False
                    if token==self.search_token:
                        if kind=='search':self.show_search(value)
                        else:
                            self.search_status='Search unavailable: '+str(value)
                            self.status.set(self.search_status)
                            self.results_heading.set('Search unavailable')
                            self.result_feedback.set(str(value))
                            self.search_results.set_message('Try again, or adjust your query and filters. Dates use YYYY-MM-DD.')
                    pending=getattr(self,'pending_search',None)
                    self.pending_search=None
                    if pending and pending[0]==self.search_token:self.launch_search(*pending)
                elif kind=='conversation':
                    token,result,passages=payload
                    if token==self.detail_token:self.show_conversation(result,passages)
                elif kind=='reader_error':
                    token,error=payload
                    if token==self.detail_token:
                        self.status.set('Could not open conversation: '+error)
                        if self.active_passage:self.conversation_button.configure(state='normal')
                else:
                    self.loading=False
                    self.status.set('Could not read local database. Retrying…')
                    (ROOT/'data/kvasir-desktop-error.log').write_text(payload,encoding='utf-8')
                    self.window.after(5000,self.refresh)
        except queue.Empty:pass
        if not self.closed.is_set():self.window.after(100,self.process)

    def submit_search(self,event=None):
        self.filter(reset=False)
        self.search_tabs.select(self.search_tab)
        if self.search_after:
            self.window.after_cancel(self.search_after)
            self.search_after=None
        if self.query.get().strip():
            project_id=self.selected_project_id()
            self.start_search(self.search_token,project_id)
        return 'break'

    def clear_search(self):
        self.date_from.set('')
        self.date_to.set('')
        self.query.set('')
        self.search_entry.focus_set()

    def selected_project_id(self):
        return next((n['project'] for n in self.data['nodes']
                     if n['type']=='project' and n['title']==self.project.get()),None)

    def filter(self,reset=True,preserve_reader=False):
        project_id=self.selected_project_id()
        wanted={'Saved knowledge':'knowledge','Chats':'chat'}.get(self.mode.get())
        self.nodes=[n for n in self.data['nodes'] if (not project_id or n.get('project')==project_id) and (not wanted or n['type'] in (wanted,'project'))]
        raw_nodes=self.nodes
        query=self.query.get().strip()
        scope=self.group_path[-1]['members'] if self.group_path else None
        if not query:
            self.nodes,unused=grouped_view(raw_nodes,self.data['edges'],scope)
        self.breadcrumb.set('Projects'+''.join(' › '+g['title'] for g in self.group_path))
        ids={n['id'] for n in self.nodes}
        self.edges=([e for e in self.data['edges'] if e['source'] in ids and e['target'] in ids] if query else grouped_view(raw_nodes,self.data['edges'],scope)[1])
        for i,n in enumerate(self.nodes):
            if n['id'] not in self.positions:
                r=90*math.sqrt(i); a=i*2.39996
                self.positions[n['id']]=[math.cos(a)*r,math.sin(a)*r]
        self.search_token+=1
        self.pending_search=None
        if not preserve_reader:
            self.detail_token+=1
            self.clear_reader_selection()
            self.selected=None
        self.matches=[n for n in raw_nodes if not query or query.casefold() in (n['title']+' '+n.get('text','')).casefold()]
        self.results.delete(0,'end')
        for n in self.matches:self.results.insert('end',n['title'].replace('\n',' ')[:100])
        if self.search_after:
            self.window.after_cancel(self.search_after)
            self.search_after=None
        if query:
            if not preserve_reader and self.search_tabs.select()!=str(getattr(self,'ask_panel','')):self.search_tabs.select(self.search_tab)
            self.results_heading.set('Searching…')
            self.result_feedback.set('Finding matching passages in your stored sources.')
            self.search_results.set_message('Searching…')
            if not preserve_reader:self.write([('Searching your memories\n','title'),('Choose a result to read the original passage.','meta')])
            self.search_status='Searching local memories…'
            self.status.set(self.search_status)
            token=self.search_token
            self.search_after=self.window.after(300,lambda:self.start_search(token,project_id))
        else:
            self.search_status=''
            self.match_node_ids=set()
            projects={n['project']:n['title'] for n in self.data['nodes'] if n['type']=='project'}
            browse=[dict(n,project_name=projects.get(n.get('project'),'Unassigned')) for n in raw_nodes if n['type']!='project'][:50]
            self.search_results.set_results(browse,'')
            self.results_heading.set('Browse memories')
            self.result_feedback.set('Type what you remember to search original passages. Showing up to 50 memories.')
            if not preserve_reader:
                if self.search_tabs.select()==str(getattr(self,'ask_panel','')):
                    self.write([('Sources\n','title'),('Select a citation to read its source.',''),('','meta')])
                else:self.write([('Pick up the thread.\n','title'),('A thought worth keeping. A conversation worth returning to.\n\nChoose a memory from the archive to read the original record here.',''),('\n\nEXPLORE THE ARCHIVE\n','heading'),('Archive   /   Browse and search your memories\nConnections   /   Follow related ideas\nConversation   /   Ask a question of your archive','meta')])
            self.status.set('Ready · Search stored conversations and saved knowledge')
        if reset:self.fit()
        else:self.draw()

    def start_search(self,token,project_id):
        self.search_after=None
        if token!=self.search_token:return
        query=self.query.get().strip()
        if not query:return
        mode={'Combined':'hybrid','Keyword':'keyword','Vector':'vector'}.get(self.retrieval.get())
        arguments=dict(project_id=project_id,mode=mode,category=self.mode.get(),
                       date_from=self.date_from.get().strip(),date_to=self.date_to.get().strip(),limit=50)
        request=(token,query,arguments)
        if getattr(self,'search_worker_running',False):
            self.pending_search=request
        else:self.launch_search(*request)

    def launch_search(self,token,query,arguments):
        self.search_worker_running=True
        def work():
            try:
                from desktop_search import search_desktop
                packet=search_desktop(query,ROOT/'data/memory.sqlite',**arguments)
                self.messages.put(('search',(token,packet)))
            except Exception as exc:self.messages.put(('search_error',(token,str(exc))))
        threading.Thread(target=work,daemon=True).start()

    def show_search(self,packet):
        self.matches=[]
        self.results.delete(0,'end')
        self.match_node_ids=set()
        for result in packet.get('results',[]):
            node={'id':'passage:'+result['passage_id'],'title':result.get('title') or 'Source passage',
                  'type':'passage','project':result.get('project_id'),'text':result['text'],'search_result':result}
            self.matches.append(node)
            self.match_node_ids.add('chat:'+str(result.get('chat_id')))
            self.results.insert('end',node['title'].replace(chr(10),' ')[:100])
        self.search_results.set_results(self.matches,self.query.get())
        count=len(self.matches)
        self.results_heading.set(f'{count} matching passages'+(' · first 50' if count==50 else ''))
        if count:
            missing=packet.get('ranking',{}).get('missing_query_terms',[])
            self.result_feedback.set(('No literal match for '+', '.join(missing[:3])+'. Related passages may not answer the question.') if missing else 'Select an excerpt to read its original source and conversation.')
        else:
            self.result_feedback.set('Try fewer words, a broader date range, or All projects.')
            self.search_results.set_message('No matching passages found in the selected scope.\nTry fewer words or broaden the filters.')
            self.write([('No matches in this search\n','title'),('A missing result does not establish that something was never discussed. Try broadening your search.','')])
        status=packet.get('indexing_status',{})
        coverage=status.get('coverage') or packet.get('indexing') or {}
        if 'coverage' in coverage:coverage=coverage['coverage'] or {}
        counts=f"{coverage.get('indexed',0)} indexed · {coverage.get('pending',0)+coverage.get('running',0)} pending · {coverage.get('failed',0)} failed"
        self.search_status=f"{count} source matches · {counts}"
        if packet.get('fallback'):self.search_status+=' · keyword fallback'
        self.status.set(self.search_status)
        self.draw()

    def fit(self):
        if not getattr(self,'nodes',[]):return
        points=[self.positions[n['id']] for n in self.nodes]
        lo_x=min(p[0] for p in points)-100; hi_x=max(p[0] for p in points)+100
        lo_y=min(p[1] for p in points)-70; hi_y=max(p[1] for p in points)+70
        w=max(500,self.canvas.winfo_width());h=max(400,self.canvas.winfo_height())
        self.scale=min(1.5,w/(hi_x-lo_x),h/(hi_y-lo_y))
        self.pan=[w/2-(lo_x+hi_x)/2*self.scale,h/2-(lo_y+hi_y)/2*self.scale]
        self.draw()

    def screen(self,identity):
        p=self.positions[identity]
        return p[0]*self.scale+self.pan[0],p[1]*self.scale+self.pan[1]

    def node_radius(self,n):
        radius=max(9*self.ui_scale,(44 if n.get('members') else 38 if n['type']=='project' else 28)*self.scale)
        # Share nearby zoom sizes; hit testing uses the same radius as the sprite.
        return max(8,round(radius/ORB_RADIUS_STEP)*ORB_RADIUS_STEP)

    def orb_image(self,key):
        """Bounded Tk sprite LRU, retained across zoom and selection changes."""
        image=self.orb_cache.pop(key,None)
        if image is None:
            image=ImageTk.PhotoImage(render_orb(*key),master=self.canvas)
        self.orb_cache[key]=image
        while len(self.orb_cache)>ORB_CACHE_LIMIT:
            self.orb_cache.popitem(last=False)
        return image

    def canvas_item(self,key,kind,coords,**options):
        """Retain canvas identities across frames, updating geometry and style."""
        item=self.canvas_items.get(key)
        if item is None:
            item=getattr(self.canvas,'create_'+kind)(*coords,**options)
            self.canvas_items[key]=item
        else:
            self.canvas.coords(item,*coords)
            self.canvas.itemconfigure(item,**options)
        return item

    def request_draw(self):
        """Coalesce event bursts; the frame reads the latest geometry."""
        if self.closed.is_set() or self.draw_after is not None:return
        self.draw_after=self.window.after(16,self.draw_frame)

    def draw_frame(self):
        self.draw_after=None
        if not self.closed.is_set():self.draw()

    def cancel_draw(self):
        if self.draw_after is not None:
            self.window.after_cancel(self.draw_after)
            self.draw_after=None

    def simplify_labels(self,zoom=False):
        """Avoid collision layout while input is active; restore after wheel idle."""
        self.labels_simplified=True
        if self.label_idle_after is not None:
            self.window.after_cancel(self.label_idle_after)
            self.label_idle_after=None
        if zoom:self.label_idle_after=self.window.after(150,self.restore_labels)

    def restore_labels(self):
        self.label_idle_after=None
        if self.closed.is_set():return
        if self.drag and self.drag[3]>0:return
        self.labels_simplified=False
        self.draw()

    def draw(self):
        # Explicit redraws supersede any queued interaction frame.
        self.cancel_draw()
        c=self.canvas
        if not hasattr(self,'nodes'):return
        view_width,view_height=c.winfo_width(),c.winfo_height()
        used=set()
        for index,e in enumerate(self.edges):
            active=self.selected and self.selected['id'] in (e['source'],e['target'])
            coords=(*self.screen(e['source']),*self.screen(e['target']))
            stroke,width=edge_style(e,active)
            if not segment_visible(coords,view_width,view_height,width*self.ui_scale/2):continue
            opts={'fill':stroke,'width':width*self.ui_scale,'tags':('connection',)}
            opts['dash']=(3,6) if e['kind']=='project' else ''
            key=('edge',e['source'],e['target'],e['kind'],index)
            used.add(key)
            self.canvas_item(key,'line',coords,**opts)
        c.tag_lower('connection')
        q=self.query.get().casefold().strip()
        labels=[]
        bubble_boxes=[]
        frame_images={}
        ordered=sorted(self.nodes,key=lambda n: (bool(self.selected and n['id']==self.selected['id']),n['type']=='project'))
        for n in ordered:
            x,y=self.screen(n['id']);r=self.node_radius(n)
            # Match render_orb's full sprite extent, including glow/particles.
            extent=r+max(6,round(r*.25))
            if x+extent<0 or x-extent>view_width or y+extent<0 or y-extent>view_height:continue
            selected=self.selected and n['id']==self.selected['id']
            match=q and (n['id'] in self.match_node_ids or q in (n['title']+' '+n.get('text','')).casefold())
            variant=hashlib.sha256(n['id'].encode()).digest()[0]%3
            key=(n['type'],round(r),variant,bool(selected or match))
            image=frame_images.get(key)
            if image is None:image=self.orb_image(key)
            frame_images[key]=image
            item_key=('orb',n['id'])
            used.add(item_key)
            item=self.canvas_item(item_key,'image',(round(x),round(y)),image=image,tags=('orb',n['id']))
            c.tag_raise(item)
            # Reserve the complete sprite, including its halo and surrounding particles.
            extent=image.width()/2
            bubble_boxes.append((x-extent,y-extent,x+extent,y+extent))
            if self.scale>.3 or selected or match or n['type']=='project':
                title=n['title'].replace('\n',' ')
                labels.append((bool(selected or match),n['type']=='project',x,y,extent,title,n['id']))
        self.orb_images=frame_images
        self.rendered_bubble_boxes=bubble_boxes
        boxes=[]
        if self.labels_simplified:
            # Keep label identities for the resting frame, without measuring text
            # or testing collision candidates during a drag or wheel burst.
            identities={key[1] for key in used if key[0]=='orb'}
            for key,item in self.canvas_items.items():
                if key[0] in ('label','halo') and key[1] in identities:
                    used.add(key)
                    c.itemconfigure(item,state='hidden')
            labels=[]
        for active,project,x,y,r,title,identity in sorted(labels,key=lambda p:(not p[0],not p[1])):
            if x<0 or x>c.winfo_width() or y<0 or y>c.winfo_height():continue
            max_width=int(180*self.ui_scale)
            font=self.label_bold if active or project else self.label_font
            shown=title
            while len(shown)>8 and font.measure(shown)>max_width:shown=shown[:-2]
            if shown!=title:shown=shown.rstrip()+'…'
            gap=9*self.ui_scale
            # Try several placements. Every label must clear every orb and every label,
            # including selected/search labels; priority never disables collision checks.
            candidates=[(x,y+r+gap,'n'),(x,y-r-gap,'s'),(x+r+gap,y,'w'),(x-r-gap,y,'e'),(x,y+r+gap*3,'n'),(x,y-r-gap*3,'s')]
            label_key=('label',identity)
            halo_key=('halo',identity)
            used.update((label_key,halo_key))
            halo=self.canvas_items.get(halo_key)
            if halo is not None:c.itemconfigure(halo,state='hidden')
            for lx,ly,anchor in candidates:
                item=self.canvas_item(label_key,'text',(round(lx),round(ly)),text=shown,anchor=anchor,fill=FG if active else '#aab4c1',font=font,tags=('node-label',),state='normal')
                box=c.bbox(item)
                padded=(box[0]-5,box[1]-3,box[2]+5,box[3]+3)
                outside=padded[0]<5 or padded[1]<5 or padded[2]>c.winfo_width()-5 or padded[3]>c.winfo_height()-5
                blocked=any(overlaps(padded,b,5*self.ui_scale) for b in bubble_boxes+boxes)
                if outside or blocked:
                    c.itemconfigure(item,state='hidden');continue
                boxes.append(padded)
                halo=self.canvas_item(halo_key,'rectangle',padded,fill=BG,outline='',tags=('label-halo',),state='normal')
                c.tag_raise(halo)
                c.tag_raise(item)
                c.tag_lower(halo,item)
                break
        for key in self.canvas_items.keys()-used:
            c.delete(self.canvas_items.pop(key))
        self.rendered_label_boxes=boxes

    def hit(self,x,y):
        for n in reversed(self.nodes):
            nx,ny=self.screen(n['id'])
            if math.hypot(x-nx,y-ny)<self.node_radius(n)+4:return n

    def hover(self,e):
        n=self.hit(e.x,e.y) if hasattr(self,'nodes') else None
        self.hover_text.set(n['title'].replace('\n',' ') if n else 'Click to inspect · Drag to move · Scroll to zoom')
        self.canvas.configure(cursor='hand2' if n else '')

    def press(self,e):self.drag=[self.hit(e.x,e.y),e.x,e.y,0]
    def move(self,e):
        if not self.drag:return
        n,x,y,total=self.drag;dx=e.x-x;dy=e.y-y
        if n:
            p=self.positions[n['id']];p[0]+=dx/self.scale;p[1]+=dy/self.scale
        else:self.pan[0]+=dx;self.pan[1]+=dy
        self.drag=[n,e.x,e.y,total+abs(dx)+abs(dy)]
        if dx or dy:self.simplify_labels()
        self.request_draw()
    def release(self,e):
        clicked=self.drag[0] if self.drag and self.drag[0] and self.drag[3]<6 else None
        self.drag=None
        if self.label_idle_after is not None:
            self.window.after_cancel(self.label_idle_after)
            self.label_idle_after=None
        restore=self.labels_simplified or self.draw_after is not None
        self.labels_simplified=False
        if restore:self.draw()
        if clicked:self.choose(clicked)
    def zoom(self,e):
        old=self.scale;self.scale=max(.12,min(4,old*(1.15 if e.delta>0 else 1/1.15)))
        self.pan=[e.x-(e.x-self.pan[0])*self.scale/old,e.y-(e.y-self.pan[1])*self.scale/old]
        self.simplify_labels(zoom=True)
        self.request_draw()
    def select_result(self,e):
        selection=self.results.curselection()
        if selection:self.choose(self.matches[selection[0]])
    def back_group(self):
        if self.group_path:self.group_path.pop()
        self.selected=None
        self.filter()

    def overview(self):
        self.group_path=[]
        self.selected=None
        self.filter()

    def choose(self,n):
        if n.get('members'):
            self.clear_reader_selection()
            self.detail_token+=1
            self.group_path.append(n)
            self.selected=None
            self.filter()
            self.write([(n['title']+'\n','title'),('RELATED MEMORIES\n','heading'),('Click a smaller group to go deeper, or an individual memory to read its original sources. Back returns to the previous level.\n\nGroups use project membership and existing shared-term similarities.','')])
            return
        if n.get('search_result'):
            self.selected=n
            self.detail_token+=1
            self.draw()
            self.show_passage(n['search_result'])
            return
        self.clear_reader_selection()
        self.selected=n;self.draw();self.detail_token+=1;token=self.detail_token
        def work():
            try:
                with connect(ROOT/'data/memory.sqlite') as db:record=detail(db,n['id'])
                self.messages.put(('detail',(token,n,record)))
            except Exception:self.messages.put(('error',traceback.format_exc()))
        threading.Thread(target=work,daemon=True).start()
    def show_detail(self,n,record):
        if not record:return
        same=getattr(self,'displayed_id',None)==n['id']
        scroll=self.info.yview()[0] if same else 0
        self.displayed_id=n['id']
        parts=[(n['title']+'\n','title'),(n['type'].upper()+'\n','meta')]
        for k in ['authority','verification','created_at','updated_at','verified_at','review_after','valid_until']:
            if record.get(k):parts.append((k.replace('_',' ')+': '+str(record[k])+'\n','meta'))
        parts.append(('\n'+(record.get('text') or record.get('description') or 'Read the conversation passages below.')+'\n',''))
        parts.append(('CONNECTIONS\n','heading'))
        lookup={x['id']:x for x in self.data['nodes']}
        for e in self.data['edges']:
            if n['id'] in (e['source'],e['target']):
                other=lookup.get(e['target'] if e['source']==n['id'] else e['source'])
                if other:parts.extend([(other['title']+'\n',''),(e['reason']+'\n','meta')])
        for title,key in [('SUPPORTING EVIDENCE','evidence'),('CONVERSATION PASSAGES','passages'),('RECORD HISTORY','history')]:
            if record.get(key):
                parts.append((title+'\n','heading'))
                for item in record[key]:
                    parts.append(((item.get('role') or item.get('kind') or '')+' · '+str(item.get('created_at',''))+'\n','meta'))
                    for k in ['text','quote','uri','source_version_id','current_source','verification','authority','supersedes_id']:
                        if item.get(k) is not None:parts.append((k+': '+str(item[k])+'\n\n',''))
        self.write(parts)
        self.info.yview_moveto(scroll)
    def close(self):
        if getattr(self,'_split_after',None):
            try:self.window.after_cancel(self._split_after)
            except tk.TclError:pass
            self._split_after=None
        if getattr(self,'ask_panel',None) is not None:self.ask_panel.close()
        self.closed.set()
        self.cancel_draw()
        if self.label_idle_after is not None:
            self.window.after_cancel(self.label_idle_after)
            self.label_idle_after=None
        if self.search_after is not None:
            self.window.after_cancel(self.search_after)
            self.search_after=None
        self.window.destroy()
        for icon in self.native_icons:
            ctypes.windll.user32.DestroyIcon(ctypes.c_void_p(icon))

def main(initial_tab='search'):
    enable_dpi_awareness()
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('BackMemory.KVASIR.Desktop')
    window=tk.Tk()
    app=App(window)
    if initial_tab=='ask':app.search_tabs.select(app.ask_panel)
    def reveal():
        if not app.closed.is_set():
            window.deiconify()
            window.state('normal')
            window.lift()
            window.focus_force()
            model_path=ROOT/'models/generation-model.json'
            model=json.loads(model_path.read_text(encoding='utf-8-sig')) if model_path.is_file() else {}
            record={'pid':os.getpid(),'version':'local-answers-2','entrypoint':str(ROOT/'launch_kvasir.py'),'ask_available':hasattr(app,'ask_panel'),'active_tab':app.search_tabs.tab(app.search_tabs.select(),'text'),'window_state':window.state(),'model':model.get('model_id'),'backend':model.get('backend'),'updated':datetime.now().astimezone().isoformat()}
            (ROOT/'data'/('kvasir-launch-'+str(os.getpid())+'.json')).write_text(json.dumps(record,indent=2),encoding='utf-8')
    window.after(100,reveal)
    window.mainloop()

if __name__=='__main__':main()
