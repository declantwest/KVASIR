"""Editable browser-evidence task preview; only explicit Create saves a task."""
import queue,threading,tkinter as tk
from tkinter import ttk
from ai_data_memory.browser_tasks import preview,create_task
BG='#142329';FG='#f0e9dc';SURFACE='#233940'
def open_task_preview(parent,source,database_path=None):
 draft=preview(source,database_path);win=tk.Toplevel(parent);win.title('KVASIR · Create task from saved page');win.configure(bg=BG);win.geometry('620x640');win.minsize(500,560);win.transient(parent.winfo_toplevel())
 body=tk.Frame(win,bg=BG);body.pack(fill='both',expand=True,padx=16,pady=14)
 def label(text):tk.Label(body,text=text,bg=BG,fg=FG,anchor='w',justify='left',wraplength=570).pack(fill='x',pady=(5,3))
 label('Review this task before saving. A webpage can describe someone else’s work; ownership and due dates are not inferred.')
 source=draft['source'];details=tk.Text(body,height=6,wrap='word',bg=SURFACE,fg=FG,relief='flat',font=('Segoe UI',9));details.insert('1.0','Original page: '+str(source.get('title',''))+'\n'+str(source.get('original_url') or source.get('source_uri',''))+'\nCaptured: '+str(source.get('captured_at',''))+'\nRevision: '+source['source_version_id']+'\nPassage: '+source['passage_id']);details.configure(state='disabled');details.pack(fill='x')
 label('Project (choose explicitly)');choices=['Choose a project…']+[p['name']+' · '+p['id'][:8] for p in draft['projects']];project=ttk.Combobox(body,state='readonly',values=choices);project.current(0);project.pack(fill='x')
 title=tk.StringVar(master=win,value=draft['title']);due=tk.StringVar(master=win,value='');confirmed=tk.BooleanVar(master=win,value=False)
 label('Task title');title_entry=tk.Entry(body,textvariable=title,font=('Segoe UI',10));title_entry.pack(fill='x');label('Due date (optional, YYYY-MM-DD)');due_entry=tk.Entry(body,textvariable=due,font=('Segoe UI',10));due_entry.pack(fill='x')
 label('Description (optional)');description=tk.Text(body,height=4,wrap='word',bg=SURFACE,fg=FG,font=('Segoe UI',10));description.pack(fill='both',expand=True)
 tk.Checkbutton(body,text='I want to create this as my task.',variable=confirmed,bg=BG,fg=FG,selectcolor=SURFACE,activebackground=BG,activeforeground=FG).pack(anchor='w',pady=8)
 status=tk.StringVar(master=win,value='Nothing has been saved. The original citation will be preserved.');tk.Label(body,textvariable=status,bg=BG,fg=FG,wraplength=570,justify='left').pack(fill='x',pady=5)
 row=tk.Frame(body,bg=BG);row.pack(fill='x');pending=queue.Queue();state={'busy':False,'closed':False,'poll':None}
 def close():
  if state['busy']:status.set('The save is in progress. Wait for confirmation; closing cannot undo a task already saved.');return
  state['closed']=True
  if state['poll'] is not None:win.after_cancel(state['poll'])
  win.destroy()
 def save():
  if state['busy']:return
  index=project.current()-1
  if not confirmed.get():status.set('Confirm that you want this as your task before creating it.');return
  if not 0<=index<len(draft['projects']):status.set('Choose a project before creating the task.');return
  args=dict(project_id=draft['projects'][index]['id'],title=title.get(),due_date=due.get(),description=description.get('1.0','end-1c'),database_path=database_path);state['busy']=True;create.configure(state='disabled');status.set('Saving task with its exact browser citation…')
  def work():
   try:pending.put((create_task(source,**args),None))
   except Exception as exc:pending.put((None,str(exc)))
  threading.Thread(target=work,daemon=True,name='KVASIR browser task save').start()
 create=tk.Button(row,text='Create KVASIR task',command=save,bg=SURFACE,fg=FG);create.pack(side='left');tk.Button(row,text='Cancel / Close',command=close,bg=SURFACE,fg=FG).pack(side='right')
 def poll():
  if state['closed']:return
  try:
   result,error=pending.get_nowait();state['busy']=False
   if error:status.set(error);create.configure(state='normal')
   else:status.set(('Matching task already exists: ' if result['duplicate'] else 'Task created: ')+result['task']['title']);win.browser_task_result=result
  except queue.Empty:pass
  state['poll']=win.after(100,poll)
 def destroyed(event):
  if event.widget is not win:return
  state['closed']=True
  if state['poll'] is not None:
   try:win.after_cancel(state['poll'])
   except tk.TclError:pass
 win.protocol('WM_DELETE_WINDOW',close);win.bind('<Destroy>',destroyed,add='+')
 win.browser_task_save=save;win.browser_task_close=close;win.browser_task_project=project;win.browser_task_title=title;win.browser_task_due=due;win.browser_task_confirmed=confirmed;win.browser_task_status=status;win.browser_task_draft=draft
 poll();return win
