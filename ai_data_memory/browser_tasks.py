"""Explicit task creation from immutable browser evidence, never inferred ownership."""
from contextlib import closing
import copy,sqlite3
from .browser_capture import get_capture,_database_path
from .project_tasks import TaskStore
def projects(database_path=None):
 path=_database_path(database_path)
 with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as conn:return [dict(id=row[0],name=row[1]) for row in conn.execute('SELECT id,name FROM projects ORDER BY name,id')]
def original_source(source,database_path=None):
 if not isinstance(source,dict) or source.get('source_kind')!='browser' or not source.get('capture_id'):raise ValueError('Choose a saved browser capture before creating a task.')
 actual=get_capture(source['capture_id'],database_path)['source']
 for key in ('passage_id','source_version_id','source_id','chat_id'):
  if not source.get(key) or source[key]!=actual.get(key):raise ValueError('Browser task citation does not match its exact saved capture revision.')
 return actual
def preview(source,database_path=None):
 actual=original_source(source,database_path)
 return dict(source=actual,project_id=None,title=str(actual.get('title') or '')[:500],due_date=None,description='',ownership_confirmed=False,projects=projects(database_path))
def create_task(source,project_id,title,*,due_date=None,description='',database_path=None,task_store=None):
 actual=original_source(source,database_path);project=TaskStore._project(project_id)
 if project not in {row['id'] for row in projects(database_path)}:raise ValueError('Select an existing KVASIR project.')
 if actual.get('project_id') not in (None,project):raise ValueError('This capture belongs to another project. Choose its project or capture the page again under the intended project.')
 title=TaskStore._text(title,'Title',500,True);due=TaskStore._due(due_date);description=TaskStore._text(description,'Description',10000)
 provenance='Browser evidence capture: '+actual['capture_id']+'\nCaptured: '+str(actual.get('captured_at','unknown'))+'\nOriginal URL: '+str(actual.get('original_url') or actual.get('source_uri',''))+'\nOriginal source project: '+str(actual.get('project_id') or 'unassigned')
 description=(description+'\n\n' if description else '')+provenance;citation=TaskStore._sources([actual],project);store=task_store or TaskStore();key=(actual['source_id'],actual['source_version_id'],actual['passage_id']);normalized=' '.join(title.casefold().split())
 with store._locked('browser-import:'+project):
  for existing in store.list(project):
   refs={(s.get('source_id'),s.get('source_version_id'),s.get('passage_id')) for s in existing.get('sources',[])}
   if key in refs and ' '.join(existing.get('title','').casefold().split())==normalized and existing.get('due_date')==due:return dict(task=copy.deepcopy(existing),duplicate=True)
  task=store.create(project,title,description=description,sources=citation,due_date=due);return dict(task=task,duplicate=False)
