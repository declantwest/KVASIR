"""Project tools UI. File connections require an explicit folder choice."""
import json,queue,threading,tkinter as tk
from tkinter import ttk,filedialog
from desktop_widgets import PillButton,BG,TEXT

class ProjectTools(tk.Toplevel):
 def __init__(self,panel):
  super().__init__(panel);self.panel=panel;self.project_id=panel.host.selected_project_id()
  self.title('KVASIR · Project tools');scale=getattr(panel.host,'ui_scale',1);self.geometry(f'{min(int(900*scale),int(self.winfo_screenwidth()*.94))}x{min(int(650*scale),int(self.winfo_screenheight()*.9))}');self.configure(bg=BG)
  style=ttk.Style(self);style.configure('Project.TEntry',fieldbackground='#263941',foreground=TEXT,insertcolor=TEXT);style.configure('Project.Treeview',background='#19272e',fieldbackground='#19272e',foreground=TEXT,rowheight=int(24*scale));style.map('Project.Treeview',background=[('selected','#354b54')],foreground=[('selected',TEXT)])
  self.jobs=queue.Queue();self.closed=False;self.busy=False
  self.protocol('WM_DELETE_WINDOW',self.close)
  if not self.project_id:
   tk.Label(self,text='Select a project in KVASIR before opening Project tools.',bg=BG,fg=TEXT).pack(padx=20,pady=30);return
  from ai_data_memory.project_tasks import TaskStore
  from ai_data_memory.project_files import ProjectFiles
  self.tasks=TaskStore();self.files=ProjectFiles();self.task_rows={};self.file_rows={}
  tk.Label(self,text='Project: '+str(panel.host.project.get()),bg=BG,fg=TEXT,anchor='w').pack(fill='x',padx=12,pady=8)
  actions=tk.Frame(self,bg=BG);actions.pack(fill='x',padx=12)
  PillButton(actions,text='Project status',command=lambda:self.ask('Where are we on this project?')).pack(side='left')
  PillButton(actions,text='Review and draft tasks',command=lambda:self.ask('Review this project, identify unfinished work, and draft tomorrow’s task list.')).pack(side='left',padx=8)
  PillButton(actions,text='Reopen saved status',command=lambda:self.ask('/status latest')).pack(side='left')
  self.notice=tk.StringVar(value='Ready');tk.Label(self,textvariable=self.notice,bg=BG,fg=TEXT,anchor='w').pack(fill='x',padx=12,pady=8)
  book=ttk.Notebook(self);book.pack(fill='both',expand=True,padx=12,pady=8)
  tasks=ttk.Frame(book);files=ttk.Frame(book);book.add(tasks,text='Tasks');book.add(files,text='Files and drafts')
  self.task_tree=ttk.Treeview(tasks,style='Project.Treeview',columns=('state','title'),show='headings',height=6);self.task_tree.heading('state',text='State');self.task_tree.heading('title',text='Task');self.task_tree.column('state',width=110);self.task_tree.column('title',width=600);self.task_tree.pack(fill='x');self.task_tree.bind('<<TreeviewSelect>>',self.select_task)
  self.task_title=tk.StringVar();self.task_description=tk.StringVar();self.task_status=tk.StringVar(value='pending');self.task_due=tk.StringVar()
  for label,var in [('Title',self.task_title),('Description',self.task_description),('Due date (YYYY-MM-DD, optional)',self.task_due)]:
   ttk.Label(tasks,text=label).pack(anchor='w');ttk.Entry(tasks,style='Project.TEntry',textvariable=var).pack(fill='x')
  ttk.Combobox(tasks,textvariable=self.task_status,values=('pending','in_progress','completed'),state='readonly').pack(anchor='w',pady=4)
  bar=ttk.Frame(tasks);bar.pack(fill='x',pady=8)
  ttk.Button(bar,text='Create task',command=self.create_task).pack(side='left');ttk.Button(bar,text='Update selected',command=self.update_task).pack(side='left',padx=6);ttk.Button(bar,text='Complete selected',command=self.complete_task).pack(side='left');ttk.Button(bar,text='Refresh',command=self.refresh_tasks).pack(side='left',padx=6)
  ttk.Label(tasks,text='New tasks link to the current answer’s sources when they belong to this project.').pack(anchor='w')
  self.query=tk.StringVar();fbar=ttk.Frame(files);fbar.pack(fill='x',pady=4)
  ttk.Button(fbar,text='Connect folder…',command=self.connect_folder).pack(side='left');ttk.Entry(fbar,style='Project.TEntry',textvariable=self.query).pack(side='left',fill='x',expand=True,padx=6);ttk.Button(fbar,text='Find files',command=self.find_files).pack(side='left')
  self.file_tree=ttk.Treeview(files,style='Project.Treeview',columns=('path',),show='headings',height=4);self.file_tree.heading('path',text='Connected project files');self.file_tree.pack(fill='x');self.file_tree.bind('<Double-1>',lambda e:self.read_file())
  ttk.Button(files,text='Read selected file',command=self.read_file).pack(anchor='w')
  self.draft_title=tk.StringVar(value='Project draft');ttk.Entry(files,style='Project.TEntry',textvariable=self.draft_title).pack(fill='x',pady=4)
  self.editor=tk.Text(files,bg='#19272e',fg=TEXT,insertbackground=TEXT,wrap='word',height=7);self.editor.pack(fill='both',expand=True);ttk.Button(files,text='Save draft and verify',command=self.save_draft).pack(anchor='w',pady=5)
  self.output=tk.Text(self,bg='#19272e',fg=TEXT,height=5,wrap='word',state='disabled');self.output.pack(fill='x',padx=12,pady=(0,10))
  self.after(75,self.poll);self.refresh_tasks()
 def close(self):self.closed=True;self.destroy()
 def show(self,value):
  self.output.configure(state='normal');self.output.delete('1.0','end');self.output.insert('end',value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,indent=2,default=str));self.output.configure(state='disabled')
 def run(self,label,work,callback=None):
  if self.busy:self.notice.set('Please wait for the current operation.');return
  self.busy=True;self.notice.set(label+'…')
  def worker():
   try:self.jobs.put((True,work(),callback))
   except Exception as e:self.jobs.put((False,str(e),None))
  threading.Thread(target=worker,daemon=True).start()
 def poll(self):
  if self.closed:return
  try:
   ok,value,callback=self.jobs.get_nowait();self.busy=False;self.notice.set('Completed and verified' if ok else 'Could not complete');self.show(value)
   if ok and callback:callback(value)
  except queue.Empty:pass
  self.after(75,self.poll)
 def refs(self):return [dict(s) for s in self.panel.sources if s.get('project_id')==self.project_id and s.get('passage_id') and s.get('source_version_id')]
 def ask(self,text):
  if self.panel.host.selected_project_id()!=self.project_id:self.notice.set('Project selection changed. Reopen Project tools for that project.');return
  if self.panel.busy:self.notice.set('Stop or finish the active answer first.');return
  self.panel.prompt.set(text);self.panel.submit();self.close()
 def render_tasks(self,values):
  self.task_rows={x['id']:x for x in values};self.task_tree.delete(*self.task_tree.get_children())
  for x in values:self.task_tree.insert('', 'end',iid=x['id'],values=(x['status'],x['title']))
 def refresh_tasks(self):self.run('Loading tasks',lambda:self.tasks.list(self.project_id),self.render_tasks)
 def select_task(self,event=None):
  selected=self.task_tree.selection()
  if not selected:return
  x=self.task_rows[selected[0]];self.task_title.set(x['title']);self.task_description.set(x.get('description',''));self.task_status.set(x['status']);self.task_due.set(x.get('due_date') or '')
 def selected(self):
  ids=self.task_tree.selection()
  if not ids:self.notice.set('Select a task first.');return None
  return self.task_rows[ids[0]]
 def changed(self,value):self.run('Refreshing tasks',lambda:self.tasks.list(self.project_id),self.render_tasks)
 def create_task(self):
  title=self.task_title.get();description=self.task_description.get();due=self.task_due.get() or None;refs=self.refs()
  self.run('Creating task',lambda:self.tasks.create(self.project_id,title,description=description,sources=refs,due_date=due),self.changed)
 def update_task(self):
  old=self.selected()
  if not old:return
  fields=dict(title=self.task_title.get(),description=self.task_description.get(),status=self.task_status.get(),due_date=self.task_due.get(),expected_revision=old['revision'])
  self.run('Updating task',lambda:self.tasks.update(self.project_id,old['id'],**fields),self.changed)
 def complete_task(self):
  old=self.selected()
  if old:self.run('Completing task',lambda:self.tasks.complete(self.project_id,old['id'],expected_revision=old['revision']),self.changed)
 def connect_folder(self):
  if self.busy:return
  folder=filedialog.askdirectory(parent=self,title='Choose a folder KVASIR may read')
  if folder:self.run('Connecting chosen folder',lambda:self.files.connect(self.project_id,folder))
 def find_files(self):
  q=self.query.get()
  def render(values):
   self.file_rows={str(n):x for n,x in enumerate(values)};self.file_tree.delete(*self.file_tree.get_children())
   for key,x in self.file_rows.items():self.file_tree.insert('','end',iid=key,values=(x['path'],))
  self.run('Finding project files',lambda:self.files.find(self.project_id,q),render)
 def read_file(self):
  ids=self.file_tree.selection()
  if not ids:self.notice.set('Select a file first.');return
  path=self.file_rows[ids[0]]['path']
  def display(value):self.editor.delete('1.0','end');self.editor.insert('end',value['text'])
  self.run('Reading project file',lambda:self.files.read(self.project_id,path),display)
 def save_draft(self):
  title=self.draft_title.get();content=self.editor.get('1.0','end-1c');refs=self.refs()
  self.run('Saving draft',lambda:self.files.save_draft(self.project_id,title,content,sources=refs))
