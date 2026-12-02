"""Persistent project-scoped tasks; task state does not become memory evidence."""
from contextlib import contextmanager
from datetime import date
import copy,hashlib,json,os,time
from uuid import uuid4
from .models import ROOT,confined_path,utc_now
STATUSES={'pending','in_progress','completed'}
class RevisionConflict(ValueError):pass
class TaskStore:
    def __init__(self,root=None):
        self.root=confined_path(root or ROOT/'data/project-tasks');self.root.mkdir(parents=True,exist_ok=True)
    @staticmethod
    def _project(value):
        if not isinstance(value,str) or not value.strip() or len(value)>200:raise ValueError('Select one project before managing tasks')
        return value.strip()
    def _path(self,project):return confined_path(self.root/(hashlib.sha256(project.encode('utf-8')).hexdigest()+'.json'))
    @contextmanager
    def _locked(self,project):
        path=self._path(project).with_suffix('.lock')
        with path.open('a+b') as handle:
            handle.seek(0,2)
            if handle.tell()==0:handle.write(b'\0');handle.flush()
            deadline=time.monotonic()+15
            while True:
                try:
                    handle.seek(0)
                    if os.name=='nt':
                        import msvcrt
                        msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
                    else:
                        import fcntl
                        fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                    break
                except (OSError,BlockingIOError):
                    if time.monotonic()>=deadline:raise TimeoutError('Task store is busy; retry the operation')
                    time.sleep(.025)
            try:yield
            finally:
                handle.seek(0)
                if os.name=='nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(),fcntl.LOCK_UN)
    def _read(self,project):
        path=self._path(project)
        if not path.exists():return {'schema_version':1,'project_id':project,'tasks':[]}
        value=json.loads(path.read_text(encoding='utf-8'))
        if value.get('schema_version')!=1 or value.get('project_id')!=project or not isinstance(value.get('tasks'),list):raise ValueError('Task store project or schema mismatch; existing data was preserved')
        if any(not isinstance(t,dict) or t.get('project_id')!=project for t in value['tasks']):raise ValueError('Task store contains an invalid project binding')
        return value
    def _write(self,project,value):
        path=self._path(project);temp=path.with_name(path.name+'.'+uuid4().hex+'.tmp')
        try:
            with temp.open('x',encoding='utf-8',newline='\n') as handle:json.dump(value,handle,ensure_ascii=False,indent=2);handle.flush();os.fsync(handle.fileno())
            if json.loads(temp.read_text(encoding='utf-8'))!=value:raise OSError('Task write verification failed')
            os.replace(temp,path)
            if self._read(project)!=value:raise OSError('Task read-back verification failed')
        finally:
            if temp.exists():temp.unlink()
    @staticmethod
    def _text(value,label,maximum,required=False):
        if not isinstance(value,str) or len(value)>maximum or (required and not value.strip()):raise ValueError(label+' must be text'+(' and not blank' if required else '')+' within '+str(maximum)+' characters')
        return value.strip()
    @staticmethod
    def _due(value):
        if value is None or value=='':return None
        if not isinstance(value,str):raise ValueError('Due date must use YYYY-MM-DD')
        try:parsed=date.fromisoformat(value)
        except ValueError:raise ValueError('Due date must use YYYY-MM-DD') from None
        if parsed.isoformat()!=value:raise ValueError('Due date must use YYYY-MM-DD')
        return value
    @staticmethod
    def _sources(value,project):
        if value is None:return []
        if not isinstance(value,list) or len(value)>50:raise ValueError('Supply up to 50 source reference objects')
        refs=[];seen=set()
        for item in value:
            if not isinstance(item,dict):raise ValueError('Each source must be a reference object')
            for key in ('passage_id','source_version_id'):
                if not isinstance(item.get(key),str) or not item[key].strip() or len(item[key])>300:raise ValueError('Each source requires immutable passage_id and source_version_id')
            if item.get('project_id') not in (None,project):raise ValueError('Task source belongs to a different project')
            ref={}
            for key in ('passage_id','source_version_id','source_id','source_uri','source_kind','chat_id','title','created_at','role','project_id'):
                if key in item:
                    if item[key] is not None and (not isinstance(item[key],str) or len(item[key])>2000):raise ValueError('Invalid source reference '+key)
                    ref[key]=item[key]
            ref['project_id']=project;identity=(ref['passage_id'],ref['source_version_id'])
            if identity not in seen:refs.append(ref);seen.add(identity)
        return refs
    def create(self,project_id,title,*,description='',sources=None,due_date=None):
        project=self._project(project_id);title=self._text(title,'Title',500,True);description=self._text(description,'Description',12000);sources=self._sources(sources,project);due_date=self._due(due_date);now=utc_now()
        task=dict(id=str(uuid4()),project_id=project,title=title,description=description,status='pending',sources=sources,created_at=now,updated_at=now,revision=1,due_date=due_date,last_change=['created'])
        task['history']=[dict(revision=1,at=now,operation='created',changes={k:copy.deepcopy(v) for k,v in task.items() if k not in ('history','last_change')})]
        with self._locked(project):value=self._read(project);value['tasks'].append(task);self._write(project,value)
        return copy.deepcopy(task)
    def list(self,project_id,include_completed=True):
        project=self._project(project_id)
        if type(include_completed) is not bool:raise ValueError('include_completed must be a boolean')
        with self._locked(project):tasks=self._read(project)['tasks']
        return copy.deepcopy([t for t in tasks if include_completed or t['status']!='completed'])
    def update(self,project_id,task_id,*,title=None,description=None,status=None,due_date=None,sources=None,expected_revision=None):
        project=self._project(project_id)
        if not isinstance(task_id,str) or not task_id:raise ValueError('Task ID is required')
        if expected_revision is not None and (type(expected_revision) is not int or expected_revision<1):raise ValueError('Expected revision must be a positive integer')
        changes={}
        if title is not None:changes['title']=self._text(title,'Title',500,True)
        if description is not None:changes['description']=self._text(description,'Description',12000)
        if status is not None:
            if not isinstance(status,str) or status not in STATUSES:raise ValueError('Task status must be pending, in_progress, or completed')
            changes['status']=status
        if due_date is not None:changes['due_date']=self._due(due_date)
        if sources is not None:changes['sources']=self._sources(sources,project)
        with self._locked(project):
            value=self._read(project);task=next((t for t in value['tasks'] if t['id']==task_id),None)
            if task is None:raise KeyError('Task not found in the selected project')
            if expected_revision is not None and task['revision']!=expected_revision:raise RevisionConflict('Task changed; reload it before updating')
            changes={k:v for k,v in changes.items() if task[k]!=v}
            if not changes:return dict(copy.deepcopy(task),last_change=[])
            task.update(changes);task['revision']+=1;task['updated_at']=utc_now();task['last_change']=sorted(changes);task['history'].append(dict(revision=task['revision'],at=task['updated_at'],operation='updated',changes=copy.deepcopy(changes)));self._write(project,value);return copy.deepcopy(task)
    def complete(self,project_id,task_id,expected_revision=None):return self.update(project_id,task_id,status='completed',expected_revision=expected_revision)
