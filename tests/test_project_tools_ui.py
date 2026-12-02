import tkinter as tk,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from desktop_project_work import ProjectTools

class ProjectToolsTests(unittest.TestCase):
 def setUp(self):
  self.root=tk.Tk();self.root.withdraw();self.panel=tk.Frame(self.root)
  self.panel.host=SimpleNamespace(selected_project_id=lambda:'p',project=tk.StringVar(self.root,value='Example'))
  self.panel.sources=[dict(project_id='p',passage_id='passage',source_version_id='revision'),dict(project_id='other',passage_id='wrong',source_version_id='wrong')]
  self.panel.busy=False;self.panel.prompt=tk.StringVar(self.root);self.panel.submit=Mock()
  self.store=Mock();self.store.list.return_value=[];self.files=Mock()
  self.a=patch('ai_data_memory.project_tasks.TaskStore',return_value=self.store);self.a.start()
  self.b=patch('ai_data_memory.project_files.ProjectFiles',return_value=self.files);self.b.start()
  self.tools=ProjectTools(self.panel)
  self.tools.run=lambda label,work,callback=None:self.sync(work,callback)
 def sync(self,work,callback):
  value=work()
  if callback:callback(value)
  return value
 def tearDown(self):
  if self.tools.winfo_exists():self.tools.close()
  self.a.stop();self.b.stop();self.root.destroy()
 def test_create_links_only_current_project_sources(self):
  self.tools.task_title.set('Review project');self.tools.task_description.set('Check sources');self.tools.create_task()
  args,kw=self.store.create.call_args;self.assertEqual(args,('p','Review project'));self.assertEqual(kw['sources'],self.panel.sources[:1])
 def test_update_and_complete_carry_expected_revision(self):
  row=dict(id='t',title='Old',description='',status='pending',revision=4)
  self.tools.render_tasks([row]);self.tools.task_tree.selection_set('t');self.tools.select_task();self.tools.task_title.set('Updated');self.tools.update_task()
  self.assertEqual(self.store.update.call_args.kwargs['expected_revision'],4)
  self.tools.render_tasks([row]);self.tools.task_tree.selection_set('t');self.tools.complete_task();self.store.complete.assert_called_once_with('p','t',expected_revision=4)
 def test_folder_connect_requires_explicit_choice(self):
  self.tools.busy=False
  with patch('desktop_project_work.filedialog.askdirectory',return_value=''):self.tools.connect_folder()
  self.files.connect.assert_not_called()
  with patch('desktop_project_work.filedialog.askdirectory',return_value='chosen-folder'):self.tools.connect_folder()
  self.files.connect.assert_called_once_with('p','chosen-folder')
 def test_scope_change_blocks_wrong_project_command(self):
  self.panel.host.selected_project_id=lambda:'other';self.tools.ask('Where are we on this project?');self.panel.submit.assert_not_called()
 def test_status_command_dispatches_to_normal_conversation(self):
  self.tools.ask('Where are we on this project?');self.assertEqual(self.panel.prompt.get(),'Where are we on this project?');self.panel.submit.assert_called_once()
