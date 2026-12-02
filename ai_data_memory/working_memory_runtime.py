"""Connect sourced working memory to ingestion, task recall and idle enrichment.

The idle model is the app's existing manager. Hooks never call a model. All
classifications remain attributed and unverified; generated app answers are not
reimported as independent evidence.
"""
from contextlib import closing
import json
import sqlite3
import threading
from types import SimpleNamespace
from uuid import uuid4
from .models import ROOT, confined_path, utc_now

def normalize_source_authority(db,source_version_id):
    row=db.conn.execute('SELECT s.id,s.kind FROM sources s JOIN source_versions v ON v.source_id=s.id WHERE v.id=?',(source_version_id,)).fetchone()
    if not row or row['kind']=='chat':return
    with db.transaction() as conn:
        conn.execute("UPDATE working_memory_records SET authority='external_claim' WHERE source_id=? AND verification='unverified'",(row['id'],))
        conn.execute("UPDATE working_outcomes SET authority='external_claim' WHERE verification='unverified' AND id IN (SELECT outcome_id FROM working_outcome_evidence WHERE source_id=?)",(row['id'],))

def ingest_source(db,source_version_id):
    from .working_memory import extract_source
    from .working_memory_outcomes import capture_source_outcomes
    result=dict(memory=extract_source(db,source_version_id,max_passages=16),outcomes=capture_source_outcomes(db,source_version_id,max_passages=16))
    normalize_source_authority(db,source_version_id)
    return result

def task_start(db,packet,query,project_id,max_context_chars):
    exists=db.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='working_memory_records'").fetchone()
    if not exists:return packet
    sql='SELECT 1 FROM working_memory_records WHERE 1=1';args=[]
    if project_id is not None:
        sql+=' AND (project_id=? OR project_id IN (SELECT id FROM projects WHERE name=?))';args=[project_id,project_id]
    if not db.conn.execute(sql+' LIMIT 1',args).fetchone():return packet
    from .working_memory_context import attach_task_context
    live=bool(getattr(db,'path',None) and db.path.resolve()==(ROOT/'data/memory.sqlite').resolve())
    return attach_task_context(db,packet,query,project_id,max_context_chars=max_context_chars,record_activity=live,origin='codex')

def _enrich_desktop_packet(packet,question,database_path,scope):
    """Rehydrate original evidence with the same category/date/project SQL filters."""
    from .working_memory_context import build_task_context
    from .search import BASE_SELECT,_result
    from .search_filters import eligibility_filters
    from desktop_search import date_bounds
    path=confined_path(database_path)
    if not path.is_file():return packet
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as conn:
        conn.row_factory=sqlite3.Row;conn.execute('PRAGMA query_only=ON');conn.execute('PRAGMA temp_store=MEMORY');conn.execute('BEGIN')
        db=SimpleNamespace(conn=conn,path=path)
        recall_diagnostics={}
        context=build_task_context(db,question,scope.get('project_id'),max_context_chars=6000,archive_packet=packet,record_activity=False,origin='app',diagnostics=recall_diagnostics)
        lower,upper=date_bounds(scope.get('date_from',''),scope.get('date_to',''))
        filters,args=eligibility_filters(scope.get('category','All memories'),lower,upper)
        additions=[];seen={r.get('passage_id') for r in packet.get('results',[])}
        for evidence in context.get('evidence',[]):
            identity=evidence.get('passage_id')
            if not identity or identity in seen:continue
            clauses=['p.id=?'];params=[identity]
            if scope.get('project_id'):clauses.append('c.project_id=?');params.append(scope['project_id'])
            clauses+=filters;params+=args
            row=conn.execute(BASE_SELECT+' WHERE '+' AND '.join(clauses),params).fetchone()
            if row is not None:
                additions.append(_result(db,row));seen.add(identity)
        # Brief metadata never becomes answer evidence. Only original eligible
        # passages participate in existing assembly/citation/correction checks.
        normalized=[dict(r,authority='external_claim') if r.get('source_kind') and r.get('source_kind')!='chat' else r for r in additions+packet.get('results',[])]
        return dict(packet,results=normalized,working_memory_diagnostics=dict(
            candidates_added=len(additions),coverage=context.get('coverage'),conflicts=context.get('conflicts',[]),activation_trace=recall_diagnostics.get('activation_trace',[])))

def enrich_desktop_packet(packet,question,database_path,scope):
    if 'query' not in packet:return packet
    try:return _enrich_desktop_packet(packet,question,database_path,scope)
    except (sqlite3.Error,ValueError) as exc:
        return dict(packet,working_memory_diagnostics=dict(status='unavailable',error=type(exc).__name__+': '+str(exc)[:200]))

def run_idle_batch(db,manager,cancel_event):
    from .working_memory import maintain_working_memory
    from .working_memory_outcomes import maintain_work_outcomes
    if cancel_event.is_set():return dict(status='cancelled')
    rules=maintain_working_memory(db,limit=2)
    outcomes=maintain_work_outcomes(db,limit=2)
    if cancel_event.is_set():return dict(status='cancelled',rules=rules,outcomes=outcomes)
    semantic=maintain_working_memory(db,limit=1,mode='semantic',generator=manager,cancel_event=cancel_event)
    return dict(status='idle_batch_complete',rules=rules,outcomes=outcomes,semantic=semantic)

def _worker_status(status,**fields):
    path=confined_path('data/working-memory/worker-status.json');path.parent.mkdir(parents=True,exist_ok=True)
    stage=path.with_name('.worker-'+uuid4().hex+'.tmp')
    try:
        stage.write_text(json.dumps(dict(status=status,observed_at=utc_now(),**fields),ensure_ascii=False,default=str),encoding='utf-8')
        stage.replace(path)
    finally:
        if stage.exists():stage.unlink()

def install_panel_memory(panel):
    """Install after the native panel exists. GUI calls remain on the Tk thread."""
    if panel.__dict__.get('_working_memory_installed'):return
    panel._working_memory_installed=True
    state=dict(closed=False,after=None,thread=None,cancel=threading.Event(),captured=set(),session_id=str(uuid4()))
    old_busy=panel._busy;old_handle=panel._handle;old_close=panel.close;old_invalidate=panel._invalidate
    def busy(value):
        if value:state['cancel'].set()
        return old_busy(value)
    def handle(event):
        result=old_handle(event)
        if event.get('type')=='done' and not event.get('cancelled') and not event.get('error'):
            token=panel.token
            if token not in state['captured'] and panel.question:
                state['captured'].add(token)
                question=panel.question;scope=dict(panel._scope);capture_id=state['session_id']+':'+str(token)
                conversation=panel.__dict__.get('_conversation_id') or 'native-'+str(id(panel))
                def capture():
                    try:
                        from .database import Database
                        from .working_memory_outcomes import capture_app_turn
                        path=getattr(panel._engine,'database_path',ROOT/'data/memory.sqlite')
                        with Database(path) as db:capture_app_turn(db,conversation,scope,question,turn_id=capture_id)
                    except Exception as exc:_worker_status('capture_error',error=type(exc).__name__+': '+str(exc)[:250])
                threading.Thread(target=capture,name='KVASIR request capture',daemon=True).start()
        return result
    def invalidate():
        state['cancel'].set()
        return old_invalidate()
    def close():
        state['closed']=True;state['cancel'].set()
        if state['after']:
            try:panel.after_cancel(state['after'])
            except Exception:pass
        return old_close()
    def tick():
        if state['closed'] or panel._closed:return
        engine=panel._engine;manager=getattr(engine,'manager',None)
        running=state['thread'] is not None and state['thread'].is_alive()
        # Never start another manager or a model during startup, voice input,
        # an answer, a hidden window, or another idle job.
        eligible=(not running and not panel.busy and panel.winfo_ismapped() and
                  not getattr(panel,'_voice_input_active',False) and manager is not None and
                  manager.status().get('status')=='ready')
        if eligible and panel._engine_lock.acquire(blocking=False):
            state['cancel']=cancel=threading.Event()
            path=getattr(engine,'database_path',ROOT/'data/memory.sqlite')
            def work():
                try:
                    from .database import Database
                    _worker_status('enriching',mode='semantic',policy='App-owned local model; unverified source-backed classification')
                    with Database(path) as db:result=run_idle_batch(db,manager,cancel)
                    _worker_status('cancelled' if cancel.is_set() else 'idle',result=result)
                except Exception as exc:
                    _worker_status('cancelled' if cancel.is_set() else 'degraded',error=type(exc).__name__+': '+str(exc)[:350])
                finally:panel._engine_lock.release()
            state['thread']=threading.Thread(target=work,name='KVASIR idle memory',daemon=True);state['thread'].start()
        state['after']=panel.after(15000,tick)
    panel._busy=busy;panel._handle=handle;panel.close=close;panel._invalidate=invalidate
    state['after']=panel.after(20000,tick)
