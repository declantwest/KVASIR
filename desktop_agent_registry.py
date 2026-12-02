"""Project-scoped agent library and explicit checkpoint continuations."""
import json
import queue
import threading
import tkinter as tk
from tkinter import ttk

def checkpoint_arguments(values):
    result={k:values.get(k,'').strip() for k in ('objective','completed','findings','unresolved','next_steps')}
    if not result['objective']:raise ValueError('Enter the checkpoint objective.')
    result['artifacts']=json.loads(values.get('artifacts','').strip() or '[]')
    result['source_refs']=json.loads(values.get('source_refs','').strip() or '[]')
    if not isinstance(result['artifacts'],list) or not all(isinstance(p,str) for p in result['artifacts']):raise ValueError('Artifacts must be a JSON list of installation-relative paths.')
    if not isinstance(result['source_refs'],list) or not all(isinstance(r,dict) and set(r)=={'passage_id','source_version_id'} and all(isinstance(v,str) and v for v in r.values()) for r in result['source_refs']):raise ValueError('Source references require passage_id and source_version_id strings.')
    return result

def resume_text(packet):
    return 'KVASIR reconstructed continuation\nThis does not restore a live host process.\n\n'+json.dumps(packet,ensure_ascii=False,indent=2,default=str)

class AgentLibraryWindow:
    def __init__(self,owner):
        self.owner=owner;self.project_id=owner.project_id;self.events=queue.Queue();self.busy=False;self.closed=False;self.after_id=None;self.profiles={};self.runs={};self.packet=None
        self.win=tk.Toplevel(owner.win);self.win.title('KVASIR · Agent library');self.win.geometry('1080x820');self.win.minsize(850,650);self.win.transient(owner.win)
        self.search=tk.StringVar(master=self.win);self.archived=tk.BooleanVar(master=self.win,value=False);self.status=tk.StringVar(master=self.win,value='Loading…')
        outer=ttk.Frame(self.win,padding=14);outer.pack(fill='both',expand=True)
        ttk.Label(outer,text='Agent library',font=('Segoe UI',17,'bold')).pack(anchor='w')
        ttk.Label(outer,text='Save reusable instructions and work checkpoints. Launch records queued work; reviewed execution is separate.',wraplength=1000).pack(anchor='w',pady=6)
        bar=ttk.Frame(outer);bar.pack(fill='x',pady=6)
        ttk.Entry(bar,textvariable=self.search).pack(side='left',fill='x',expand=True)
        ttk.Button(bar,text='Search',command=self.refresh).pack(side='left',padx=5)
        ttk.Checkbutton(bar,text='Include archived',variable=self.archived,command=self.refresh).pack(side='left')
        for label,fn in [('New profile',self.profile_dialog),('Edit',lambda:self.profile_dialog(True)),('Archive',self.archive)]:ttk.Button(bar,text=label,command=fn).pack(side='left',padx=4)
        panes=ttk.Panedwindow(outer,orient='vertical');panes.pack(fill='both',expand=True,pady=6)
        top=ttk.Frame(panes);panes.add(top,weight=1);self.profile_tree=self.tree(top,('name','specialty','version','state'),('Name','Specialty','Version','State'));self.profile_tree.bind('<<TreeviewSelect>>',self.select_profile)
        middle=ttk.Frame(panes);panes.add(middle,weight=1);self.run_tree=self.tree(middle,('goal','version','state'),('Previous runs / goal','Profile version','Recorded state'));self.run_tree.bind('<<TreeviewSelect>>',self.select_run)
        bottom=ttk.Frame(panes);panes.add(bottom,weight=2);self.detail=tk.Text(bottom,wrap='word',height=12,state='disabled',bg='#101d2e',fg='#f1f4f8');scroll=ttk.Scrollbar(bottom,command=self.detail.yview);self.detail.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');self.detail.pack(fill='both',expand=True)
        actions=ttk.Frame(outer);actions.pack(fill='x',pady=6)
        for label,fn in [('Launch recorded run',self.launch_dialog),('Save checkpoint',self.checkpoint_dialog),('Prepare resume',self.prepare_resume),('Copy resume',self.copy_resume),('Review and run',self.review_run)]:ttk.Button(actions,text=label,command=fn).pack(side='left',padx=(0,6))
        ttk.Label(outer,textvariable=self.status,wraplength=1000).pack(anchor='w',pady=5)
        self.win.protocol('WM_DELETE_WINDOW',self.close);self.poll();self.refresh()

    @staticmethod
    def tree(parent,columns,labels):
        tree=ttk.Treeview(parent,columns=columns,show='headings',selectmode='browse',height=5)
        for col,label in zip(columns,labels):tree.heading(col,text=label);tree.column(col,width=500 if col=='goal' else 150)
        scroll=ttk.Scrollbar(parent,command=tree.yview);tree.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');tree.pack(fill='both',expand=True);return tree

    def call(self,operation,done):
        if self.busy:self.status.set('Wait for the current operation.');return
        self.busy=True;self.status.set('Working with saved agent records…')
        def worker():
            try:
                from ai_data_memory.database import Database
                from ai_data_memory import agent_registry as api
                with Database() as db:result=operation(api,db)
                self.events.put((done,result,None))
            except Exception as exc:self.events.put((done,None,str(exc)))
        threading.Thread(target=worker,daemon=True,name='KVASIR agent library').start()

    def poll(self):
        if self.closed:return
        try:
            while True:
                done,result,error=self.events.get_nowait();self.busy=False
                if error:self.status.set(error)
                else:
                    try:done(result)
                    except Exception as exc:self.status.set(str(exc))
        except queue.Empty:pass
        self.after_id=self.win.after(100,self.poll)

    def show(self,value):
        self.detail.configure(state='normal');self.detail.delete('1.0','end');self.detail.insert('1.0',value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,indent=2,default=str));self.detail.configure(state='disabled')

    def selected_profile(self):
        selection=self.profile_tree.selection();return self.profiles.get(selection[0]) if selection else None
    def selected_run(self):
        selection=self.run_tree.selection();return self.runs.get(selection[0]) if selection else None

    def refresh(self):
        if not self.project_id:self.status.set('Select a project, then reopen Agent library.');return
        query,archived=self.search.get(),self.archived.get()
        self.call(lambda api,db:api.list_profiles(db,self.project_id,query=query,include_archived=archived),self.loaded_profiles)

    def loaded_profiles(self,rows):
        selected=self.selected_profile();selected_id=selected['id'] if selected else None
        self.profiles={r['id']:r for r in rows};self.profile_tree.delete(*self.profile_tree.get_children());self.run_tree.delete(*self.run_tree.get_children());self.runs={};self.packet=None
        for row in rows:self.profile_tree.insert('','end',iid=row['id'],values=(row['name'],row.get('specialty',''),row['version'],'archived' if row.get('archived') else 'active'))
        if selected_id in self.profiles:self.profile_tree.selection_set(selected_id)
        self.status.set(str(len(rows))+' profiles. Select one to inspect saved instructions and runs.')

    def select_profile(self,event=None):
        profile=self.selected_profile()
        if not profile:return
        self.packet=None;self.show(profile);profile_id=profile['id']
        self.run_tree.delete(*self.run_tree.get_children());self.runs={}
        self.call(lambda api,db:api.list_agent_runs(db,self.project_id,profile_id=profile_id),lambda rows:self.loaded_runs(rows,profile_id))

    def loaded_runs(self,rows,profile_id=None):
        selected=self.selected_profile()
        if profile_id is not None and (not selected or selected['id']!=profile_id):return
        self.runs={r['id']:r for r in rows};self.run_tree.delete(*self.run_tree.get_children())
        for row in rows:self.run_tree.insert('','end',iid=row['id'],values=(row['goal'],row.get('profile_version',''),row['status']))
        self.status.set(str(len(rows))+' saved runs. Archived profiles retain their history.')

    def select_run(self,event=None):
        run=self.selected_run()
        if not run:return
        self.packet=None;run_id=run['id']
        self.call(lambda api,db:{'run':api.get_agent_run(db,run_id,self.project_id),'checkpoints':api.list_checkpoints(db,run_id,self.project_id)},self.show_run_details)

    def show_run_details(self,result):
        run=result['run'];self.runs[run['id']]=run
        if self.run_tree.exists(run['id']):self.run_tree.item(run['id'],values=(run['goal'],run.get('profile_version',''),run['status']))
        self.show(result)

    def editor(self,title,fields,save):
        win=tk.Toplevel(self.win);win.title(title);win.geometry('760x720');win.transient(self.win)
        outer=ttk.Frame(win,padding=12);outer.pack(fill='both',expand=True)
        canvas=tk.Canvas(outer,highlightthickness=0);scroll=ttk.Scrollbar(outer,command=canvas.yview);canvas.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');canvas.pack(fill='both',expand=True)
        body=ttk.Frame(canvas);item=canvas.create_window((0,0),window=body,anchor='nw');widgets={}
        for key,label,value in fields:
            ttk.Label(body,text=label,wraplength=650).pack(anchor='w',pady=(8,2))
            text=tk.Text(body,height=7 if key=='instructions' else 3,wrap='word',bg='#101d2e',fg='#f1f4f8');text.insert('1.0',value);text.pack(fill='x');widgets[key]=text
        body.bind('<Configure>',lambda event:canvas.configure(scrollregion=canvas.bbox('all')));canvas.bind('<Configure>',lambda event:canvas.itemconfigure(item,width=event.width))
        notice=tk.StringVar(master=win);ttk.Label(win,textvariable=notice,wraplength=700).pack(fill='x',padx=12)
        def submit():
            try:save({key:widget.get('1.0','end-1c') for key,widget in widgets.items()},win)
            except (ValueError,TypeError) as exc:notice.set(str(exc))
        ttk.Button(win,text='Save',command=submit).pack(anchor='e',padx=12,pady=10)
        return win

    def profile_dialog(self,edit=False):
        if not self.project_id:self.status.set('Select a project, then reopen Agent library.');return
        profile=self.selected_profile() if edit else None
        if edit and not profile:self.status.set('Select a profile first.');return
        if profile and profile.get('archived'):self.status.set('Archived profiles are retained for inspection; create a new profile to reuse their instructions.');return
        current=profile or {}
        fields=[('name','Name',current.get('name','')),('specialty','Specialty',current.get('specialty','')),('instructions','Reusable instructions (do not enter credentials)',current.get('instructions','')),('permitted_tools','Permitted tool names (JSON list; this does not grant host permissions)',json.dumps(current.get('permitted_tools',[])))]
        def save(values,win):
            tools=json.loads(values.pop('permitted_tools') or '[]')
            if not isinstance(tools,list) or not all(isinstance(t,str) for t in tools):raise ValueError('Permitted tools must be a JSON list of names.')
            def operation(api,db):
                if profile:return api.update_profile(db,profile['id'],self.project_id,expected_version=profile['version'],permitted_tools=tools,**values)
                return api.create_profile(db,self.project_id,permitted_tools=tools,**values)
            self.call(operation,lambda result:(win.destroy(),self.refresh()))
        self.editor('Edit agent profile' if edit else 'New agent profile',fields,save)

    def archive(self):
        profile=self.selected_profile()
        if not profile:self.status.set('Select a profile first.');return
        self.call(lambda api,db:api.archive_profile(db,profile['id'],self.project_id,expected_version=profile['version']),lambda result:self.refresh())

    def launch_dialog(self):
        profile=self.selected_profile();connection_id=self.owner.selected_connection()
        if not profile or not connection_id:self.status.set('Select an active profile and a model/client in AI connections first.');return
        if profile.get('archived'):self.status.set('Archived profiles cannot launch new runs.');return
        def save(values,win):
            goal=values['goal'].strip()
            if not goal:raise ValueError('Enter the work goal.')
            self.call(lambda api,db:api.create_agent_run(db,profile['id'],self.project_id,goal,connection_id),lambda result:(win.destroy(),self.select_profile(),self.owner.refresh()))
        self.editor('Launch recorded agent run',[('goal','Goal — saves a queued run; no model request is sent yet','')],save)

    def checkpoint_dialog(self):
        run=self.selected_run()
        if not run:self.status.set('Select a saved run first.');return
        fields=[('objective','Objective',run.get('goal','')),('completed','Completed work',''),('findings','Findings and validation results (reported, unverified)',''),('unresolved','Unresolved issues / blockers',''),('next_steps','Next steps',''),('artifacts','Artifacts (JSON list of installation-relative file paths)','[]'),('source_refs','Source references (JSON list of {"passage_id":"…","source_version_id":"…"})','[]')]
        def save(values,win):
            arguments=checkpoint_arguments(values)
            self.call(lambda api,db:api.save_checkpoint(db,run['id'],self.project_id,expected_revision=run['revision'],**arguments),lambda result:(win.destroy(),self.select_run()))
        self.editor('Save agent checkpoint',fields,save)

    def prepare_resume(self):
        run=self.selected_run()
        if not run:self.status.set('Select a run with a saved checkpoint first.');return
        self.call(lambda api,db:api.prepare_resume(db,run['id'],self.project_id),self.show_resume)

    def show_resume(self,packet):
        self.packet=packet;self.show(resume_text(packet));self.status.set('Continuation prepared locally. Review validation warnings; nothing has been launched or sent.')

    def copy_resume(self):
        if self.packet is None:self.status.set('Prepare a resume packet first.');return
        self.win.clipboard_clear();self.win.clipboard_append(resume_text(self.packet));self.status.set('Continuation copied for your chosen client; no live process was restored.')

    def review_run(self):
        run=self.selected_run()
        if not run:self.status.set('Select a run first.');return
        if self.owner.busy:self.status.set('Wait for AI connections to finish its current operation.');return
        def prepare(api,db):
            packet=api.prepare_handoff(db,run['id'],self.project_id,run['goal'],target_connection_id=run['connection_id'],max_context_chars=6000)
            return packet,api.execution_prompt(packet)
        self.owner.call(prepare,self.owner.execution_preview);self.status.set('Preparing the existing request review. Manual clients receive a copyable handoff.')

    def close(self):
        self.closed=True
        if self.after_id is not None:
            try:self.win.after_cancel(self.after_id)
            except tk.TclError:pass
        self.win.destroy()

def open_agent_library(owner):
    return AgentLibraryWindow(owner)
