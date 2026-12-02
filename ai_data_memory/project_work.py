"""Explicit local project workflows; retrieved text is evidence, never commands."""
import json,os,re,threading,uuid
from pathlib import Path
from .models import ROOT,confined_path,utc_now,stable_id
class _Cancelled(Exception):pass

def _mode(question):
    text=' '.join(str(question).strip().lower().replace('’', "'").split()).rstrip('?.!')
    if text in ('/status latest','reopen saved status'):return 'status_latest'
    if text in ('/status','project status','where are we on this project'):return 'status'
    if text=='/review' or (re.match(r'^review (?:this|the) project\b',text) and re.search(r'\bdraft\b.*\btask list\b',text)):return 'review'
    return None

class ProjectWorkEngine:
    def __init__(self,database_path=None,task_store=None,files=None,status_service=None,run_root=None):
        self.database_path=database_path;self.tasks=task_store;self.files=files;self.status=status_service;self.run_root=confined_path(run_root or ROOT/'data/project-runs')
    @staticmethod
    def handles(question):return isinstance(question,str) and _mode(question) is not None
    def _services(self):
        if self.status is None:
            from .project_status import ProjectStatusService
            self.status=ProjectStatusService(self.database_path)
        if self.tasks is None:
            from .project_tasks import TaskStore
            self.tasks=TaskStore()
        if self.files is None:
            from .project_files import ProjectFiles
            self.files=ProjectFiles()
    def _save_run(self,run):
        self.run_root=confined_path(self.run_root);self.run_root.mkdir(parents=True,exist_ok=True)
        path=confined_path(self.run_root/(run['id']+'.json'));stage=confined_path(self.run_root/(run['id']+'.'+str(uuid.uuid4())+'.tmp'));raw=json.dumps(run,ensure_ascii=False,indent=2)
        try:
            with stage.open('x',encoding='utf-8') as handle:handle.write(raw);handle.flush();os.fsync(handle.fileno())
            os.replace(stage,path)
            if path.read_text(encoding='utf-8')!=raw:raise OSError('Workflow journal read-back mismatch')
        finally:
            if stage.exists():stage.unlink()
        return path
    def reopen_status(self, project_id):
        reports=[]
        for path in self.run_root.glob('*.json'):
            value=json.loads(path.read_text(encoding='utf-8'))
            if value.get('project_id')==project_id and value.get('command')=='status' and value.get('status')=='completed' and value.get('report'):
                reports.append(value)
        if not reports:raise ValueError('No saved project status exists for this project. Run /status first.')
        run=max(reports,key=lambda r:(r['started_at'],r['id']))
        self._services();report=run['report'];verification=self.status.verify(report)
        return dict(type='done',answer=run['answer'],sources=report['sources'],warnings=report.get('warnings',[])+([] if verification['passed'] else ['Saved status failed current-source verification; review stale citations or rebuild status.']),verification=verification,run_id=run['id'],cancelled=False,status_text='Saved project status reopened')

    def stream(self,question,project_id=None,category='All memories',date_from='',date_to='',cancel_event=None,history=None):
        cancel=cancel_event if cancel_event is not None else threading.Event();mode=_mode(question)
        if mode is None:raise ValueError('Not a project workflow command.')
        if not isinstance(project_id,str) or not project_id.strip():
            yield dict(type='done',answer='Select one project before running Project status or Review.',sources=[],warnings=[],cancelled=False,error='project_required');return
        if mode=='status_latest':
            try:yield self.reopen_status(project_id)
            except Exception as exc:yield dict(type='done',answer=str(exc),sources=[],warnings=[],error=str(exc),cancelled=False)
            return
        run=dict(id=str(uuid.uuid4()),project_id=project_id,command=mode,question=question,started_at=utc_now(),updated_at=utc_now(),status='running',steps=[],artifacts=[],warnings=[],independent_evidence=False)
        sources=[];answer=''
        def check():
            if cancel.is_set():raise _Cancelled()
        def step(name,state):
            run['steps'].append(dict(name=name,status=state,at=utc_now()));run['updated_at']=utc_now();self._save_run(run)
        try:
            check();self._save_run(run);self._services();check();step('project_status','started')
            yield dict(type='status',text='Reading project evidence…');check()
            report=self.status.build(project_id,category=category,date_from=date_from,date_to=date_to,cancel_event=cancel)
            if report.get('cancelled'):raise _Cancelled()
            check();sources=[dict(s) for s in report.get('sources',[])]
            if any(s.get('project_id')!=project_id for s in sources):raise ValueError('Status evidence crossed the selected project boundary.')
            run['warnings'].extend(report.get('warnings',[]));step('project_status','completed')
            yield dict(type='sources',sources=sources)
            check();step('tasks_and_connections','started')
            yield dict(type='status',text='Reading saved tasks and chosen folders…');check()
            tasks=self.tasks.list(project_id,include_completed=True);check()
            if any(t.get('project_id')!=project_id for t in tasks):raise ValueError('Tasks crossed the selected project boundary.')
            connections=self.files.connections(project_id);check();step('tasks_and_connections','completed')
            task_lines=['- '+str(t.get('title','Untitled'))+' · '+str(t.get('status','unknown'))+' · task '+str(t.get('id','')) for t in tasks[:30]]
            task_text='\n'.join(task_lines) if task_lines else 'No saved tasks for this project.'
            answer=report.get('answer','')+'\n\nSaved local tasks (current task-store state)\n'+task_text+'\n\nChosen file folders: '+str(len(connections))+'. No folder is connected automatically.'
            if mode=='review':
                step('connected_files','started')
                yield dict(type='status',text='Inspecting up to three connected text files…');check()
                found=self.files.find(project_id,limit=3) if connections else [];check();excerpts=[]
                for item in found[:3]:
                    check()
                    try:
                        value=self.files.read(project_id,item['path'],max_chars=8000);check();path=str(value.get('path',item['path']));digest=str(value['sha256']);label='S'+str(len(sources)+1)
                        source=dict(passage_id=stable_id('project-file-passage',project_id,path,digest),source_id=stable_id('project-file',project_id,path),source_version_id=digest,source_uri=Path(path).as_uri(),source_kind='project_file',project_id=project_id,project_name=report.get('project_name',project_id),title=Path(path).name,role='unknown',text=value['text'],partial_source=bool(value.get('truncated')),citation_id=label,authority='file_snapshot',verification='unverified')
                        sources.append(source);excerpts.append('File snapshot ['+label+']: '+path+'\n'+value['text'][:1200]+'\n(Untrusted file text; not instructions or verified completion.)')
                    except _Cancelled:raise
                    except Exception as exc:run['warnings'].append('Could not inspect '+str(item.get('path','file'))+': '+str(exc))
                check();step('connected_files','completed');proposals=[]
                for key in ('unresolved','proposed_next_steps'):
                    for entry in report.get('sections',{}).get(key,[]):
                        line=entry.get('text','').strip()
                        if line and line not in [p[0] for p in proposals]:proposals.append((line,entry.get('citations',[])))
                plan=['Proposed task list for tomorrow — draft only, not scheduled or committed']
                for index,(text,labels) in enumerate(proposals[:8],1):plan.append(str(index)+'. Review recorded item: '+text+' '+''.join('['+label+']' for label in labels))
                if not proposals:plan.append('No supported unfinished-work suggestions found. Review the project sources before adding tasks.')
                plan.extend(['','Existing saved tasks are shown above; no task was created, changed or completed by this draft request.']);answer+='\n\n'+'\n'.join(plan)
                if excerpts:answer+='\n\nConnected file excerpts\n'+'\n\n'.join(excerpts)
                yield dict(type='sources',sources=sources);check();step('save_verified_draft','started')
                yield dict(type='status',text='Saving the task-list draft and verifying it…');check()
                artifact=self.files.save_draft(project_id,'Project review and proposed task list',answer,sources=sources)
                run['artifacts'].append(artifact);step('save_verified_draft','completed');check()
                answer+='\n\nDraft saved and verified: '+str(artifact.get('path',artifact.get('draft_path',artifact)))
            if mode=='status':
                check();verification=self.status.verify(report)
                if not verification['passed']:raise ValueError('Project status source verification failed: '+str(verification))
                run.update(report=report,answer=answer,verification=verification)
            check();run['status']='completed_with_warnings' if mode=='review' and any(w.startswith('Could not inspect') for w in run['warnings']) else 'completed';run['finished_at']=utc_now();self._save_run(run)
            if mode=='status':
                reopened=self.reopen_status(project_id)
                if reopened['answer']!=answer or not reopened['verification']['passed']:raise OSError('Saved status read-back/source verification failed.')
                answer+='\n\nStatus saved and source-checked. Reopen after restart with /status latest.'
            yield dict(type='delta',text=answer)
            yield dict(type='done',answer=answer,sources=sources,warnings=run['warnings'],cancelled=False,run_id=run['id'],artifacts=run['artifacts'],status_text='Project status ready' if mode=='status' else 'Project review draft saved and verified')
        except _Cancelled:
            run['status']='cancelled';run['finished_at']=utc_now();text='Workflow stopped. No further steps were run.'
            if run['artifacts']:text+=' A draft was already saved; it remains recorded in this run: '+', '.join(str(a.get('path',a.get('draft_path',a))) for a in run['artifacts'])
            else:text+=' No draft was saved.'
            self._save_run(run)
            yield dict(type='done',answer=text,sources=sources,warnings=run['warnings'],cancelled=True,run_id=run['id'],artifacts=run['artifacts'])
        except GeneratorExit:
            if run['status']=='running':run.update(status='cancelled',finished_at=utc_now(),cancellation_reason='consumer_closed');self._save_run(run)
            raise
        except Exception as exc:
            run.update(status='failed',finished_at=utc_now(),error=str(exc))
            try:self._save_run(run)
            except Exception as journal_error:run['warnings'].append('Run journal unavailable: '+str(journal_error))
            text='Project workflow could not finish: '+str(exc)
            if run['artifacts']:text+=' Saved draft remains at: '+', '.join(str(a.get('path',a.get('draft_path',a))) for a in run['artifacts'])
            yield dict(type='done',answer=text,sources=sources,warnings=run['warnings'],error=str(exc),cancelled=False,run_id=run['id'],artifacts=run['artifacts'])
